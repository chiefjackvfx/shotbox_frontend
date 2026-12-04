"""Depth Pro 2 rendering engine for videos and EXR sequences.

Drop videos, EXR frames or folders onto the window, pick an output folder and a model, press
Start. For each job NAME it writes into the output folder (ticked outputs only):
    NAME-depth.mp4                          colour preview (Turbo: red near, blue far)
    NAME-depth16/NAME-depth16.<frame>.png   16-bit inverse depth, white near, black = infinity
    NAME-depthZ.<frame>.exr                float32 metric depth in metres, channel Z
    NAME-depth_info.txt                     focal length, depth range, PNG -> metres formula
Depth EXR outputs use four-digit frame numbering starting at 1001.
Existing outputs are never overwritten: a _v2, _v3 ... suffix is added instead.
"""

from __future__ import annotations

import json
import os
import queue
import sys
import threading
import time
import traceback
from contextlib import closing
from dataclasses import dataclass, replace
from glob import escape
from pathlib import Path

import camera
import seqio
from seqio import fps_label

APP_DIR = Path(__file__).resolve().parent
sys.path.append(str(APP_DIR.parents[1]))

from model_library import resolve
SETTINGS_FILE = APP_DIR / "settings.json"
VIDEO_EXTENSIONS = (".mov", ".mp4", ".m4v", ".avi", ".mkv", ".webm", ".mpg", ".mpeg", ".mts", ".mxf")
MODELS = {
    "H+  (best, 3.5 GB)": "depthpro2-h",
    "L   (1.3 GB)": "depthpro2-l",
    "B   (386 MB)": "depthpro2-b",
    "S   (fast, 97 MB)": "depthpro2-s",
}
EXR_FIRST_FRAME = 1001
OUTPUT_SUFFIXES = ("-depth.mp4", "-depth16", "-depthZ", "-depth_info.txt", "-depth16_info.txt",
                   "-depth.png", "-depth16.png", "-depthZ.exr")


def local_model_config(preset, paths=None):
    from depth_pro_2.model import PRESETS
    paths = paths or resolve((preset, "depthpro2-fov"))
    if preset not in paths or "depthpro2-fov" not in paths:
        raise ValueError("Missing Depth Pro weights. Open Settings → Models or request a depth preview.")
    return replace(PRESETS[preset], checkpoint_uri=paths[preset], fov_checkpoint_uri=paths["depthpro2-fov"])


def image_extensions() -> tuple[str, ...]:
    """Still-image formats the Depth Pro 2 loader reads (Pillow), minus EXR (sequences)."""
    try:
        from PIL import Image

        unreadable = ("PDF", "PALM", "MPEG", "EPS", "BUFR", "GRIB", "HDF5", "WMF", "FITS")
        exts = {e.lower() for e, f in Image.registered_extensions().items()
                if f not in unreadable and e not in (".pfm", ".exr")}
        return tuple(sorted(exts))
    except Exception:
        return (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".webp", ".bmp", ".heic")


IMAGE_EXTENSIONS = image_extensions()


@dataclass
class Job:
    kind: str  # "video" | "exr" | "image"
    key: str
    name: str  # output stem
    label: str
    path: Path | None = None  # video / image
    seq: seqio.ExrSequence | None = None  # exr
    colourspace: str = ""
    status: str = "Queued"
    fps: float | None = None  # detected frame rate (None: not in the file)
    fps_note: str = ""
    out_dir: Path | None = None  # where the last render of this job was written
    focal_mm: float | None = None  # entered lens focal length (None = let the model estimate)
    filmback_mm: float | None = None  # entered filmback width (None = from metadata / unknown)
    size: tuple[int, int] | None = None  # (w, h) of the frames the model sees, cached
    cam: object = None  # camera.CameraInfo from the file's metadata, cached
    shot_camera: str = ""
    f_px_run: float | None = None  # focal in pixels used for the render (set at Start)


def job_size(job) -> tuple[int, int]:
    """(width, height) of the upright full-resolution frames the model is given."""
    if job.size:
        return job.size
    try:
        if job.kind == "video":
            import av

            from depth_pro_2.utils import upright

            with av.open(str(job.path)) as c:
                h, w = upright(next(c.decode(video=0))).shape[:2]
        elif job.kind == "image":
            from PIL import Image

            with Image.open(job.path) as im:
                w, h = im.size
                if im.getexif().get(0x0112) in (5, 6, 7, 8):  # EXIF says rotate 90
                    w, h = h, w
        else:
            import OpenEXR

            hdr = OpenEXR.File(str(job.seq.paths()[0][1]), header_only=True).parts[0].header
            (x0, y0), (x1, y1) = (tuple(v) for v in hdr.get("displayWindow", hdr["dataWindow"]))
            w, h = int(x1 - x0 + 1), int(y1 - y0 + 1)
        job.size = (int(w), int(h))
    except Exception:
        job.size = (0, 0)
    return job.size


def job_camera(job):
    """Camera / sensor metadata in the source file (cached)."""
    if job.cam is None:
        w, h = job_size(job)
        try:
            if job.kind == "video":
                job.cam = camera.from_video(job.path, w, h)
                if job.cam.is_arriraw:
                    job.size = job.cam.frame_size
                    if job.cam.fps and not job.fps:
                        job.fps, job.fps_note = job.cam.fps, "ARRIRAW metadata"
            elif job.kind == "image":
                job.cam = camera.from_image(job.path, w, h)
            else:
                import OpenEXR

                hdr = OpenEXR.File(str(job.seq.paths()[0][1]), header_only=True).parts[0].header
                job.cam = camera.from_exr(hdr, w, h)
        except Exception:
            job.cam = camera.CameraInfo()
        if job.shot_camera:
            job.cam = replace(job.cam, make="", model=job.shot_camera)
            if not job.cam.sensor_w_mm:
                preset = shot_camera_filmback(job.shot_camera)
                if preset:
                    name, width = preset
                    job.cam.sensor_w_mm = width
                    job.cam.sensor_source = f"shot card camera preset ({name})"
    return job.cam


def shot_camera_filmback(camera_name):
    """Use an exact camera or model preset; a measured EXR aperture takes priority."""
    def normalize(name):
        return "".join(c for c in name.casefold() if c.isalnum()).removeprefix("arri")

    key = normalize(camera_name)
    for name, width in FILMBACK_PRESETS:
        if key in (normalize(name), normalize(name.removesuffix(" open gate"))):
            return name, width
    return None


def job_filmback(job) -> tuple[float | None, str]:
    """(filmback width mm, where it came from): entered > file metadata > unknown."""
    if job.filmback_mm:
        return job.filmback_mm, "entered in the app"
    cam = job_camera(job)
    if cam.sensor_w_mm:
        return cam.sensor_w_mm, f"from {cam.sensor_source}"
    return None, ""


def job_focal_mm(job) -> float | None:
    """Manual lens setting takes precedence over the value read from the source."""
    return job.focal_mm or job_camera(job).lens_focal_mm


def job_f_px(job) -> float | None:
    """Focal length in pixels for the model, or None to let Depth Pro 2 estimate it.
    f_px = focal_mm / filmback_width_mm * image_width_px."""
    focal = job_focal_mm(job)
    if not focal:
        return None
    back, _ = job_filmback(job)
    w, _ = job_size(job)
    if not back or not w:
        return None
    return focal / back * w


@dataclass
class Outputs:
    mp4: bool
    png16: bool
    exr: bool
    seq_fps: float


def load_settings() -> dict:
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_settings(data: dict) -> None:
    try:
        SETTINGS_FILE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    except Exception:
        pass


def unique_stem(out_dir: Path, stem: str) -> str:
    """A name whose outputs don't exist yet, so nothing is ever overwritten."""
    candidate, n = stem, 1
    while (any((out_dir / f"{candidate}{s}").exists() for s in OUTPUT_SUFFIXES)
           or next(out_dir.glob(f"{escape(candidate)}-depthZ.*.exr"), None) is not None):
        n += 1
        candidate = f"{stem}_v{n}"
    return candidate


SOURCE_FOLDER_SUFFIX = "_depth"  # clip.mov -> clip_depth/ next to it
FILMBACK_CUSTOM = "Custom / from file"
FILMBACK_PRESETS = [  # (name, horizontal aperture mm)
    ("Full frame / VistaVision", 36.00),
    ("ARRI Alexa LF open gate", 36.70),
    ("ARRI Alexa Mini LF open gate", 36.70),
    ("ARRI Alexa 35 open gate", 27.99),
    ("ARRI Alexa Mini open gate", 28.25),
    ("ARRI Alexa Mini 16:9 HD", 23.76),
    ("RED V-Raptor 8K VV", 40.96),
    ("RED Komodo 6K", 27.03),
    ("Sony Venice 2 8.6K FF", 35.90),
    ("Sony FX6 / FX3 (FF 16:9)", 35.60),
    ("Blackmagic URSA 12K", 27.03),
    ("Super 35 (3-perf / 4-perf)", 24.89),
    ("APS-C (Sony / Nikon)", 23.50),
    ("APS-C (Canon)", 22.30),
    ("Micro Four Thirds", 17.30),
    ('1" type', 13.20),
]


def job_out_dir(job, mode: str, custom: str) -> Path:
    """Return the chosen folder or a sibling of the source file or sequence folder."""
    if mode == "folder":
        return Path(custom)
    source = job.seq.folder if job.kind == "exr" else job.path
    name = source.name if job.kind == "exr" else job.name
    return source.parent / f"{name}{SOURCE_FOLDER_SUFFIX}"


def prefetch(iterable, size=6, stop: threading.Event | None = None):
    """Run a generator on a helper thread so disk reads/decoding overlap GPU work.

    The helper stops as soon as `stop` is set or the consumer goes away (cancel), instead of
    blocking forever on a full queue.
    """
    q: queue.Queue = queue.Queue(maxsize=size)
    done = object()
    halt = threading.Event()

    def stopped():
        return halt.is_set() or (stop is not None and stop.is_set())

    def put(item):
        while not stopped():
            try:
                q.put(item, timeout=0.2)
                return True
            except queue.Full:
                pass
        return False

    def fill():
        try:
            for item in iterable:
                if not put(item):
                    return
        except BaseException as exc:  # surfaced in the consumer
            put(exc)
        put(done)

    threading.Thread(target=fill, daemon=True).start()
    try:
        while True:
            try:
                item = q.get(timeout=0.2)
            except queue.Empty:
                if stopped():
                    return
                continue
            if item is done:
                return
            if isinstance(item, BaseException):
                raise item
            yield item
    finally:
        halt.set()


def detect_fps(kind, path=None, seq=None):
    """(fps float or None, note) for a job: from the video stream or the EXR header."""
    if kind == "video":
        try:
            import av

            with av.open(str(path)) as c:
                s = c.streams.video[0]
                avg, guess = s.average_rate, s.guessed_rate
                rate = avg or guess or s.base_rate
                if rate is None:
                    return None, "unknown"
                vfr = bool(avg and guess and abs(float(avg) / float(guess) - 1) > 0.005)
                return float(rate), "variable frame rate (average)" if vfr else "from file"
        except Exception:
            return None, "unknown"
    if kind == "exr":
        try:
            import OpenEXR

            first = seq.paths()[0][1]
            hdr = OpenEXR.File(str(first), header_only=True).parts[0].header
            rate = hdr.get("framesPerSecond")
            if rate:
                return float(rate), "from EXR header"
        except Exception:
            pass
        return None, "not in file"
    return None, "single image"


def expected_frames(job) -> int:
    """Frame count for the time estimate (container metadata for videos: fast, approximate)."""
    if job.kind == "image":
        return 1
    if job.kind == "exr":
        return len(job.seq.frames)
    if job.cam is not None and job.cam.is_arriraw:
        return job.cam.frame_count
    try:
        import av

        with av.open(str(job.path)) as c:
            s = c.streams.video[0]
            fps = float(s.average_rate or 30.0)
            return int(s.frames or round((c.duration or 0) / av.time_base * fps))
    except Exception:
        return 0


def fmt_time(seconds: float) -> str:
    seconds = max(0, int(round(seconds)))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class Cancelled(Exception):
    pass


def install_cancel_checkpoints(net, cancel: threading.Event):
    """Abort inference within about one transformer block when cancel is set.

    PyTorch queues GPU work ahead of the GPU, so a plain check in a forward hook runs when
    work is *queued*: by the time Cancel is pressed the rest of the clip is already queued and
    the cancel lands only after it. Each checkpoint therefore waits for the GPU to finish the
    previous block (one block stays queued, so the GPU never idles), then checks the flag.
    """
    import torch

    state = {"prev": None}
    use_cuda = torch.cuda.is_available()

    def check(_module, _inputs):
        if cancel.is_set():
            raise Cancelled
        if use_cuda:
            ev = torch.cuda.Event()
            ev.record()
            prev, state["prev"] = state["prev"], ev
            if prev is not None:
                prev.synchronize()  # GPU is at most one block behind this point
            if cancel.is_set():
                raise Cancelled

    handles = []
    for name, module in net.named_modules():
        parts = name.split(".")
        is_block = type(module).__name__ == "EvaBlock"  # every transformer block (+ FOV net)
        is_decoder_stage = parts[:2] in (["decoder", "fusions"], ["decoder", "convs"]) \
            and len(parts) == 3
        if is_block or is_decoder_stage:
            handles.append(module.register_forward_pre_hook(check))
    return handles


class Worker(threading.Thread):
    """Runs the queue on a background thread; talks to the UI only through `events`."""

    def __init__(self, jobs, out_mode, out_custom, model_name, window, overlap, f_px, outputs,
                 events, cancel):
        super().__init__(daemon=True)
        self.jobs, self.model_name = jobs, model_name
        self.out_mode, self.out_custom = out_mode, out_custom
        self.out_dir = None  # set per job
        self.window, self.overlap, self.f_px = window, overlap, f_px
        self.model_paths = None
        self.outputs: Outputs = outputs
        self.events, self.cancel = events, cancel

    def emit(self, *event):
        self.events.put(event)

    @staticmethod
    def _cam_with_filmback(job, cam):
        """A filmback typed into the app overrides the file's metadata in the info txt."""
        if job.filmback_mm:
            return replace(cam, sensor_w_mm=job.filmback_mm, sensor_source="the Lens settings in the app")
        return cam

    def run(self):
        try:
            self.emit("log", "Loading PyTorch and Depth Pro 2...")
            import torch

            from depth_pro_2 import cli as dp_cli
            from depth_pro_2.model import create_model_and_transforms
            from depth_pro_2.utils import default_device

            device = default_device()
            if device.type != "cuda":
                self.emit("log", f"WARNING: no CUDA GPU found, running on {device} (very slow).")
            self.emit("log", f"Loading model {self.model_name} on {device}...")
            self.emit("status", "Loading model...")
            net, transform = create_model_and_transforms(local_model_config(self.model_name, self.model_paths), device)
            if self.cancel.is_set():
                raise Cancelled
            hooks = install_cancel_checkpoints(net, self.cancel)
            self.emit("log", f"Model ready ({len(hooks)} cancel checkpoints).")
            self.emit("totals", [expected_frames(j) for j in self.jobs])

            failed = 0
            for index, job in enumerate(self.jobs):
                if self.cancel.is_set():
                    raise Cancelled
                self.emit("job_start", index)
                try:
                    self.out_dir = job_out_dir(job, self.out_mode, self.out_custom)
                    self.out_dir.mkdir(parents=self.out_mode == "folder", exist_ok=True)
                    job.out_dir = self.out_dir
                    self.process_with_memory_retry(index, job, net, transform, dp_cli, torch)
                    self.emit("job_done", index, "Done")
                except Cancelled:
                    self.emit("job_done", index, "Cancelled")
                    raise
                except Exception as exc:  # keep going with the rest of the queue
                    failed += 1
                    self.emit("job_done", index, "Failed")
                    if isinstance(exc, torch.OutOfMemoryError):
                        self.emit("log", "ERROR: GPU memory ran out. Use a lighter model or Half resolution. "
                                         "Re-queue the failed job to try again.")
                    self.emit("log", f"ERROR on {job.label}: {exc}\n{traceback.format_exc()}")
                finally:
                    if torch.cuda.is_available():
                        torch.cuda.empty_cache()
            self.emit("finished", f"Render failed for {failed} job(s)." if failed else "All done.")
        except Cancelled:
            self.emit("finished", "Cancelled.")
        except Exception as exc:
            self.emit("log", f"FATAL: {exc}\n{traceback.format_exc()}")
            self.emit("finished", "Stopped with an error.")

    def process_with_memory_retry(self, index, job, net, transform, dp_cli, torch):
        original = self.window, self.overlap
        try:
            while True:
                if self.cancel.is_set():
                    raise Cancelled
                try:
                    return self.process(index, job, net, transform, dp_cli)
                except torch.OutOfMemoryError:
                    smaller = next((size for size in (16, 8, 4, 1) if size < self.window), None)
                    if job.kind == "image" or smaller is None or not torch.cuda.is_available():
                        raise

                # Leave the exception handler before releasing cached GPU allocations.
                torch.cuda.empty_cache()
                previous = self.window
                self.window = smaller
                self.overlap = min(self.overlap, smaller // 4)
                self.emit("log", f"GPU memory ran out with chunk {previous}. Retrying "
                                 f"{job.label} from the first frame with chunk {self.window}, "
                                 f"overlap {self.overlap}. Any existing outputs are kept.")
                self.emit("job_start", index)
        finally:
            self.window, self.overlap = original

    # -- sources yield (frame_label, rgb_uint8, src_exr_header_or_None) ----------------------
    def video_source(self, job: Job):
        cam = job_camera(job)
        if cam.is_arriraw:
            def frames():
                for index in range(cam.frame_count):
                    rgb = seqio.read_arriraw_rgb(job.path, cam.first_frame + index,
                                                job.colourspace or cam.colourspace)
                    yield f"{index:06d}", rgb, None

            return frames(), job.fps or cam.fps or 24.0, cam.frame_count

        import av

        from depth_pro_2.utils import upright

        container = av.open(str(job.path))
        stream = container.streams.video[0]
        stream.thread_type = "AUTO"
        fps = job.fps or float(stream.average_rate or 30.0)
        expected = stream.frames or round((container.duration or 0) / av.time_base * fps)

        def frames():
            with container:
                for i, f in enumerate(container.decode(stream)):
                    yield f"{i:06d}", seqio.rgb8_to_display_uint8(upright(f), job.colourspace), None

        return frames(), fps, expected

    def exr_source(self, job: Job):
        items = job.seq.paths()
        pad = job.seq.padding or 4

        def read_frame(item):
            num, path = item
            rgb, hdr = seqio.read_exr_rgb(path)
            return f"{num:0{pad}d}", seqio.to_display_uint8(rgb, job.colourspace), hdr

        fps = job.fps or self.outputs.seq_fps  # EXR header rate, else the app setting
        return prefetch(map(read_frame, items), stop=self.cancel), fps, len(items)

    def process_image(self, index, job: Job, net, transform, dp_cli):
        """A single still image: one frame, EXIF focal length if the photo has one."""
        import numpy as np

        from depth_pro_2.utils import load_rgb

        o = self.outputs
        stem = unique_stem(self.out_dir, job.name)
        colour_png = self.out_dir / f"{stem}-depth.png"
        png16 = self.out_dir / f"{stem}-depth16.png"
        exr = self.out_dir / f"{stem}-depthZ.{EXR_FIRST_FRAME:04d}.exr"
        info = self.out_dir / f"{stem}-depth_info.txt"
        made = [p.name for p, on in ((colour_png, o.mp4), (png16, o.png16), (exr, o.exr)) if on]
        self.emit("log", f"--- {job.label} (image) -> {self.out_dir}  [{', '.join(made)}]")

        rgb, exif_fpx = load_rgb(job.path)
        rgb = seqio.rgb8_to_display_uint8(rgb, job.colourspace)
        f_px = job.f_px_run or exif_fpx
        source = "given" if job.f_px_run else ("from EXIF" if exif_fpx else "estimated")
        pred = net.infer(transform(rgb), f_px=f_px)
        inv = dp_cli.inverse_metric_depth(pred)
        scale = dp_cli.color_scale(inv)
        if o.mp4:
            from PIL import Image

            Image.fromarray(dp_cli.colorize(inv, scale)).save(colour_png, compress_level=1)
        if o.png16:
            dp_cli.grayscale16(inv, scale).save(png16, compress_level=1)
        if o.exr:
            seqio.write_depth_exr(exr, pred["depth"].float().cpu().numpy(),
                                  float(pred["focallength_px"]), None)
        counts = np.zeros(len(dp_cli.DEPTH_BINS), dtype=np.int64)
        dp_cli.count_depth(counts, inv)
        self.emit("progress", index, 1, 1, time.time())

        focal = float(pred["focallength_px"])
        h_px, w_px = rgb.shape[:2]
        cam_lines = camera.describe(focal, w_px, h_px, {
            "given": f"entered: {job.focal_mm:g} mm lens" if job.focal_mm else "from camera metadata",
            "from EXIF": "from the photo's EXIF",
            "estimated": "estimated by Depth Pro 2"}[source],
            self._cam_with_filmback(job, camera.from_image(job.path, w_px, h_px)))
        finite = counts[:-1]
        rng = ""
        if finite.sum():
            centers = np.sqrt(dp_cli.DEPTH_BINS[:-1] * dp_cli.DEPTH_BINS[1:])
            lo, hi = centers[np.searchsorted(np.cumsum(finite) / finite.sum(), (0.05, 0.95))]
            rng = f"{lo:.2f} m to {hi:.2f} m (5th-95th percentile)"
        sky = 100 * counts[-1] / max(1, counts.sum())
        k = 65535 / scale
        lines = [f"Source:        {job.path}", f"Model:         {self.model_name}",
                 f"Size:          {rgb.shape[1]}x{rgb.shape[0]} (single image)",
                 *cam_lines, "", f"Depth range:   {rng}",
                 f"Infinite/sky:  {sky:.1f}% of pixels", ""]
        if job.colourspace:
            lines.insert(2, f"Colourspace:   {job.colourspace} (converted to sRGB for the model)")
        if o.exr:
            lines += [f"EXR ({exr.name}): float32 metric depth in METRES in channel Z "
                      f"(depth.Z in Nuke). Sky = {seqio.SKY_DEPTH_M:g} m.", ""]
        if o.png16:
            lines += [f"16-bit PNG ({png16.name}): INVERSE depth, white = near, black = far.",
                      f"  Depth in metres = {k:.4f} / pixel_value (0-65535)",
                      f"                  = {1 / scale:.6f} / normalised_value (0-1)"]
        info.write_text("\n".join(lines) + "\n", encoding="utf-8")
        self.emit("log", f"Wrote {', '.join(made)}. {camera.short(cam_lines)} Depth {rng}.")

    def process(self, index, job: Job, net, transform, dp_cli):
        import numpy as np

        if job.kind == "image":
            return self.process_image(index, job, net, transform, dp_cli)
        o = self.outputs
        stem = unique_stem(self.out_dir, job.name)
        mp4 = self.out_dir / f"{stem}-depth.mp4"
        png_dir = self.out_dir / f"{stem}-depth16"
        exr_prefix = f"{stem}-depthZ"
        info = self.out_dir / f"{stem}-depth_info.txt"
        made = [name for name, on in ((mp4.name, o.mp4), (png_dir.name + "/", o.png16),
                                      (f"{exr_prefix}.<frame>.exr", o.exr)) if on]
        extra = f"  [{job.colourspace}]" if job.kind == "exr" else ""
        self.emit("log", f"--- {job.label}{extra} -> {self.out_dir}  [{', '.join(made)}]")

        if job.kind == "video":
            source, fps, expected = self.video_source(job)
        else:
            source, fps, expected = self.exr_source(job)

        labels: list[tuple[str, object]] = []  # (frame label, src header) in decode order

        def tensors():
            for label, rgb, hdr in source:
                if self.cancel.is_set():
                    raise Cancelled
                labels.append((label, hdr))
                yield transform(rgb)

        counts = np.zeros(len(dp_cli.DEPTH_BINS), dtype=np.int64)
        scale = prediction = None
        count, t0 = 0, time.time()
        first_label = last_label = None
        writer = dp_cli.VideoWriter(mp4, fps) if o.mp4 else None
        try:
            with closing(source), closing(tensors()) as inputs, closing(net.infer_video(
                inputs, self.window, self.overlap, f_px=job.f_px_run, mode="buffered"
            )) as predictions:
                for prediction in predictions:
                    if self.cancel.is_set():
                        raise Cancelled
                    label, hdr = labels[count]
                    first_label = first_label or label
                    last_label = label
                    inv = dp_cli.inverse_metric_depth(prediction)
                    if scale is None:
                        scale = dp_cli.color_scale(inv)
                    if writer:
                        writer.write(dp_cli.colorize(inv, scale))
                    if o.png16:
                        if count == 0:
                            png_dir.mkdir()
                        dp_cli.grayscale16(inv, scale).save(
                            png_dir / f"{png_dir.name}.{label}.png", compress_level=1)
                    if o.exr:
                        seqio.write_depth_exr(
                            self.out_dir / f"{exr_prefix}.{EXR_FIRST_FRAME + count:04d}.exr",
                            prediction["depth"].float().cpu().numpy(),
                            float(prediction["focallength_px"]), hdr)
                    dp_cli.count_depth(counts, inv)
                    count += 1
                    self.emit("progress", index, count, expected, time.time())
            if self.cancel.is_set():
                raise Cancelled
        except Cancelled:
            made_any = count > 0 or (o.mp4 and mp4.exists())
            self.emit("log", f"Cancelled {job.label} after {count} frame(s)." +
                      (f" Partial outputs kept: {', '.join(made)}" if made_any else ""))
            raise
        finally:
            if writer:
                writer.__exit__()

        if prediction is None:
            raise RuntimeError("no frames could be decoded")
        focal = float(prediction["focallength_px"])
        h_px, w_px = prediction["depth"].shape[-2:]
        cam = job_camera(job)
        focal_source = "estimated by Depth Pro 2"
        if job.f_px_run:
            focal_source = f"entered: {job.focal_mm:g} mm lens" if job.focal_mm else "from camera metadata"
        cam_lines = camera.describe(
            focal, w_px, h_px, focal_source, self._cam_with_filmback(job, cam))
        k = 65535 / scale
        finite = counts[:-1]
        rng = ""
        if finite.sum():
            centers = np.sqrt(dp_cli.DEPTH_BINS[:-1] * dp_cli.DEPTH_BINS[1:])
            lo, hi = centers[np.searchsorted(np.cumsum(finite) / finite.sum(), (0.05, 0.95))]
            rng = f"{lo:.2f} m to {hi:.2f} m (5th-95th percentile)"
        sky = 100 * counts[-1] / max(1, counts.sum())
        src = job.path if job.kind == "video" else job.seq.folder / job.label.split("  [")[0]
        fps_src = job.fps_note if job.fps else (
            "EXR fps setting - not in the files" if job.kind == "exr" else "default")
        lines = [
            f"Source:        {src}",
            f"Model:         {self.model_name}",
            f"Source frames: {count} ({first_label} - {last_label}) at {fps_label(fps)} fps"
            f" ({fps_src})",
            f"Chunk:         {self.window} frames, overlap {self.overlap}",
        ]
        if job.colourspace and job.kind in ("exr", "video"):
            lines.append(f"Colourspace:   {job.colourspace} (converted to sRGB for the model)")
        lines += [
            f"Size:          {w_px}x{h_px}",
            *cam_lines,
            "",
            f"Depth range:   {rng}",
            f"Infinite/sky:  {sky:.1f}% of pixels",
            "",
        ]
        if o.exr:
            lines += [
                f"EXR frames:    {EXR_FIRST_FRAME:04d} - {EXR_FIRST_FRAME + count - 1:04d}",
                f"EXR ({exr_prefix}.####.exr): float32 metric depth in METRES in channel Z",
                "  (Nuke reads it as depth.Z). Z = distance along the camera's view axis,",
                f"  not straight-line distance. Sky / infinitely far = {seqio.SKY_DEPTH_M:g} m.",
                "",
            ]
        if o.png16:
            lines += [
                f"16-bit PNG ({png_dir.name}/): INVERSE depth, white = near, black = infinitely far.",
                "  Read as raw / linear data (Raw in Nuke, Non-Color in Blender).",
                f"  Depth in metres = {k:.4f} / pixel_value          (0-65535 integer)",
                f"                  = {1 / scale:.6f} / normalised_value  (0-1 float, e.g. Nuke)",
                "  Scale is fixed from the first frame: things that later come closer than the",
                "  nearest point of frame 1 (+20% headroom) clip at white. The EXR doesn't clip.",
            ]
        info.write_text("\n".join(lines) + "\n", encoding="utf-8")
        took = time.time() - t0
        self.emit("log", f"Wrote {count} frames in {took:.0f}s ({count / took:.2f} fps). "
                         f"{camera.short(cam_lines)} Depth {rng}.")
