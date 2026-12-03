"""Depth preview engine: scrub / play a queued video or EXR sequence, auto-generate depth
around the playhead, or generate a full-clip depth preview.

Threads: one engine thread owns the frame source (decoding is not thread-safe) and runs the
fast preview model; a helper thread loads the model once. The interface talks to the engine through a lock-protected request state and a results queue.
"""

from __future__ import annotations

import queue
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Callable

import numpy as np
from PIL import Image

import seqio

PREVIEW_MODEL = "depthpro2-s"
PREVIEW_MAX_W, PREVIEW_MAX_H = 1280, 720  # preview inference fits in 720p (renders: full res)
DISPLAY_MAX_W = 1024  # cached preview images are downscaled to this width
HOVER_MAX_W = 512  # depth kept for the hover readout
CACHE_BYTES = 8 * 1024**3  # memory budget for cached preview frames (source + depth)
FULLRES_CACHE = 12  # full-resolution decoded frames kept by the engine
PLAN_DELAY_MS = 120  # wait for the playhead to settle before re-planning depth


def shrink(arr: np.ndarray, max_w: int = DISPLAY_MAX_W) -> np.ndarray:
    h, w = arr.shape[:2]
    if w <= max_w:
        return arr
    nh = max(1, round(h * max_w / w))
    if arr.dtype == np.uint8:
        return np.asarray(Image.fromarray(arr).resize((max_w, nh), Image.BILINEAR))
    return np.asarray(Image.fromarray(arr.astype(np.float32)).resize((max_w, nh), Image.NEAREST))


class ByteLRU(OrderedDict):
    """LRU dict evicting oldest entries once the byte budget is exceeded."""

    def __init__(self, budget):
        super().__init__()
        self.budget = budget
        self.used = 0

    @staticmethod
    def _size(value):
        if isinstance(value, np.ndarray):
            return value.nbytes
        if isinstance(value, tuple):
            return sum(v.nbytes for v in value if isinstance(v, np.ndarray))
        return 0

    def put(self, key, value):
        if key in self:
            self.used -= self._size(self.pop(key))
        self[key] = value
        self.used += self._size(value)
        while self.used > self.budget and len(self) > 1:
            _, old = self.popitem(last=False)
            self.used -= self._size(old)

    def clear(self):
        super().clear()
        self.used = 0


# --------------------------------------------------------------------------- sources
class VideoSource:
    """Frame-accurate random access to a video (seek to keyframe, decode forward)."""

    def __init__(self, path: Path):
        import av

        self.container = av.open(str(path))
        self.stream = self.container.streams.video[0]
        self.stream.thread_type = "AUTO"
        self.fps = float(self.stream.average_rate or 0) or None
        # Exact frame timestamps from a demux pass (no decoding, fast even for long clips).
        # Skip pre-roll packets before the stream start (edit lists): decoders drop them.
        start = self.stream.start_time or 0
        self.pts = sorted({p.pts for p in self.container.demux(self.stream)
                           if p.pts is not None and p.pts >= start})
        self.count = len(self.pts)
        self._last_index = None
        self._decoder = None

    def label(self, i: int) -> str:
        return f"{i:06d}"

    def get(self, i: int) -> np.ndarray:
        from depth_pro_2.utils import upright

        target = self.pts[i]
        # Short forward steps continue the current decoder instead of seeking.
        if self._decoder is not None and self._last_index is not None and \
                self._last_index < i <= self._last_index + 12:
            for frame in self._decoder:
                if frame.pts is not None and frame.pts >= target:
                    self._last_index = i
                    return upright(frame)
        self.container.seek(target, stream=self.stream, backward=True, any_frame=False)
        self._decoder = self.container.decode(self.stream)
        last = None
        for frame in self._decoder:
            last = frame
            if frame.pts is not None and frame.pts >= target:
                self._last_index = i
                return upright(frame)
        if last is None:
            raise RuntimeError(f"could not decode frame {i}")
        self._last_index = None
        return upright(last)

    def close(self):
        try:
            self.container.close()
        except Exception:
            pass


class ImageSource:
    """A single still image: one 'frame', upright per EXIF, with its EXIF focal length."""

    fps = None
    count = 1

    def __init__(self, path: Path):
        from depth_pro_2.utils import load_rgb

        self.rgb, self.f_px = load_rgb(path)

    def label(self, i: int) -> str:
        return "image"

    def get(self, i: int) -> np.ndarray:
        return self.rgb

    def close(self):
        pass


class ArrirawSource:
    def __init__(self, job):
        self.job = job
        self.fps = job.fps
        self.count = job.cam.frame_count

    def label(self, i: int) -> str:
        return f"{i:06d}"

    def get(self, i: int) -> np.ndarray:
        cam = self.job.cam
        return seqio.read_arriraw_rgb(self.job.path, cam.first_frame + i,
                                     self.job.colourspace or cam.colourspace)

    def close(self):
        pass  # The Nuke decoder is shared across jobs and workers.


class ExrSource:
    fps = None  # set from the EXR header when present; else the app's EXR fps setting

    def __init__(self, seq: seqio.ExrSequence, colourspace: Callable[[], str]):
        self.items = seq.paths()
        self.count = len(self.items)
        self.pad = seq.padding or 4
        self.colourspace = colourspace

    def label(self, i: int) -> str:
        return f"{self.items[i][0]:0{self.pad}d}"

    def get(self, i: int) -> np.ndarray:
        rgb, _ = seqio.read_exr_rgb(self.items[i][1])
        return seqio.to_display_uint8(rgb, self.colourspace())

    def close(self):
        pass


# --------------------------------------------------------------------------- engine
class FullCancelled(Exception):
    pass


class Engine(threading.Thread):
    """Decodes frames for display and computes depth (planned frames or the full clip)."""

    def __init__(self, results: queue.Queue):
        super().__init__(daemon=True)
        self.results = results
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.pending_open = None
        self.display_req = None
        self.plan: list = []  # [(key, job, idx, f_px)] in priority order
        self.full_req = None  # (job, keybase, f_px, window, overlap)
        self.full_cancel = threading.Event()
        self.paused = False
        self.job = None
        self.source = None
        self.full = OrderedDict()  # idx -> full-res rgb for the current job
        self.net = self.transform = self.dp_cli = None
        self.model_state = "none"  # none | loading | ready | failed

    # -- requests from the UI thread --
    def open(self, job):
        self.full_cancel.set()
        with self.lock:
            self.pending_open, self.display_req, self.plan = job, None, []
            self.full_req = None
        self.wake.set()

    def show(self, job, idx):
        with self.lock:
            self.display_req = (job, idx)
        self.wake.set()

    def set_plan(self, items):
        with self.lock:
            self.plan = list(items)
        if items:
            self._ensure_model()
        self.wake.set()

    def start_full(self, job, keybase, f_px, window, overlap):
        self.full_cancel.clear()
        with self.lock:
            self.full_req = (job, keybase, f_px, window, overlap)
            self.plan = []
        self._ensure_model()
        self.wake.set()

    def stop_full(self):
        self.full_cancel.set()
        with self.lock:
            self.full_req = None
        self.wake.set()

    def set_paused(self, paused: bool):
        self.paused = paused
        if paused:
            self.stop_full()
        self.wake.set()

    def invalidate(self):
        """Source pixels changed (e.g. colourspace): drop decoded frames."""
        with self.lock:
            self.full.clear()

    # -- model loading on a helper thread so decoding stays responsive --
    def _ensure_model(self):
        if self.model_state != "none":
            return
        self.model_state = "loading"

        def load():
            try:
                self.results.put(("status", "Loading preview model (S)..."))
                from depth_pro_2 import cli as dp_cli
                from depth_pro_2.model import create_model_and_transforms

                from depthpro2_core import local_model_config
                self.net, self.transform = create_model_and_transforms(local_model_config(PREVIEW_MODEL))
                self.dp_cli = dp_cli
                self.model_state = "ready"
                self.results.put(("status", "Preview model ready."))
            except Exception as exc:
                self.model_state = "failed"
                self.results.put(("status", f"Preview model failed to load: {exc}"))
            self.wake.set()

        threading.Thread(target=load, daemon=True).start()

    def _frame(self, idx):
        with self.lock:
            hit = self.full.get(idx)
        if hit is not None:
            return hit
        rgb = self.source.get(idx)
        if self.job.kind != "exr" and not isinstance(self.source, ArrirawSource):
            rgb = seqio.rgb8_to_display_uint8(rgb, self.job.colourspace)
        with self.lock:
            self.full[idx] = rgb
            while len(self.full) > FULLRES_CACHE:
                self.full.popitem(last=False)
        return rgb

    def _serve_display(self):
        """Answer the latest display request (also called between frames of a full run)."""
        with self.lock:
            disp, self.display_req = self.display_req, None
        if disp is None:
            return
        job, idx = disp
        if job is self.job and self.source is not None:
            rgb = self._frame(idx)
            self.results.put(("frame", job, idx, shrink(rgb), rgb.shape[:2]))

    def run(self):
        while True:
            self.wake.wait(0.25)
            self.wake.clear()
            while True:  # drain work until idle
                with self.lock:
                    job_to_open, self.pending_open = self.pending_open, None
                    has_disp = self.display_req is not None
                    full = self.full_req
                try:
                    if job_to_open is not None:
                        self._open(job_to_open)
                        continue
                    if has_disp:
                        self._serve_display()
                        continue
                    if self.paused or self.model_state != "ready":
                        break
                    if full is not None:
                        with self.lock:
                            self.full_req = None
                        self._run_full(*full)
                        continue
                    with self.lock:
                        item = self.plan.pop(0) if self.plan else None
                    if item is None:
                        break
                    self._depth(*item)
                except Exception as exc:
                    self.results.put(("status", f"Preview error: {exc}"))
                    break

    def _open(self, job):
        if self.source is not None:
            self.source.close()
        self.source = None
        with self.lock:
            self.full.clear()
        self.job = job
        if job.kind == "video":
            src = ArrirawSource(job) if job.cam is not None and job.cam.is_arriraw else VideoSource(job.path)
        elif job.kind == "image":
            src = ImageSource(job.path)
        else:
            src = ExrSource(job.seq, lambda j=job: j.colourspace)
            src.fps = getattr(job, "fps", None)
        self.source = src
        self.results.put(("opened", job, src.count, [src.label(i) for i in range(src.count)],
                          src.fps))

    @staticmethod
    def _preview_scale(w, h):
        """Scale that fits a frame inside 1280x720 (never upscales)."""
        return min(1.0, PREVIEW_MAX_W / w, PREVIEW_MAX_H / h)

    def _model_input(self, rgb, f_px):
        """Preview inference runs at 720p at most; the focal length scales with the image."""
        h, w = rgb.shape[:2]
        s = self._preview_scale(w, h)
        if s >= 1.0:
            return rgb, f_px, 1.0
        size = (max(1, round(w * s)), max(1, round(h * s)))
        small = np.array(Image.fromarray(rgb).resize(size, Image.BILINEAR))
        return small, (f_px * s if f_px else None), s

    def _result(self, key, pred, took, full=False, scale=1.0):
        inv = self.dp_cli.inverse_metric_depth(pred)
        colour = self.dp_cli.colorize(inv, self.dp_cli.color_scale(inv))
        depth = pred["depth"].float().cpu().numpy()
        finite = depth[np.isfinite(depth)]
        rng = (float(np.percentile(finite, 5)), float(np.percentile(finite, 95))) \
            if finite.size else None
        sky = 100.0 * (1 - finite.size / depth.size)
        # float16 for the hover cache: tops out at 65504, so treat farther points as sky.
        small = shrink(depth, HOVER_MAX_W)
        small = np.where(small > 6e4, np.inf, small).astype(np.float16)
        focal_full_res = float(pred["focallength_px"]) / scale  # report in source pixels
        self.results.put(("depth", key, shrink(colour), small,
                          focal_full_res, rng, sky, took, full))

    def _depth(self, key, job, idx, f_px):
        if job is not self.job or self.source is None:
            return
        self.results.put(("working", key))
        t0 = time.time()
        # A photo's EXIF focal length is used unless the user typed one in
        f_px = f_px or getattr(self.source, "f_px", None)
        rgb, f_in, s = self._model_input(self._frame(idx), f_px)
        pred = self.net.infer(self.transform(rgb), f_px=f_in)
        self._result(key, pred, time.time() - t0, scale=s)

    def _run_full(self, job, keybase, f_px, window, overlap):
        """Whole clip in video mode (joint clips + one focal), like the final render."""
        if job is not self.job or self.source is None:
            return
        n = self.source.count
        t0 = time.time()
        scale = {}

        def frames():
            for idx in range(n):
                if self.full_cancel.is_set() or self.pending_open is not None:
                    raise FullCancelled
                self._serve_display()  # keep scrubbing responsive during the run
                rgb = self._frame(idx)
                # Fill the source cache too, so playback of the clip is smooth.
                self.results.put(("frame", job, idx, shrink(rgb), rgb.shape[:2]))
                small, _, scale["s"] = self._model_input(rgb, None)
                yield self.transform(small)

        # infer_video needs the focal in the pixels of the frames it sees: probe the scale.
        if f_px:
            h, w = self._frame(0).shape[:2]
            f_px = f_px * self._preview_scale(w, h)
        done = 0
        try:
            self.results.put(("full_progress", job, 0, n, 0.0))
            for pred in self.net.infer_video(frames(), window, overlap, f_px=f_px):
                if self.full_cancel.is_set():
                    raise FullCancelled
                self._result(keybase + (done,), pred, 0.0, full=True, scale=scale.get("s", 1.0))
                done += 1
                el = time.time() - t0
                self.results.put(("full_progress", job, done, n, done / el if el else 0.0))
            self.results.put(("full_done", job, f"Full preview: {done} frames in "
                                                f"{time.time() - t0:.1f}s"))
        except FullCancelled:
            self.results.put(("full_done", job, f"Full preview stopped at {done}/{n}."))
        except Exception as exc:
            self.results.put(("full_done", job, f"Full preview failed: {exc}"))
