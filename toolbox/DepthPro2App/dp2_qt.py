"""Depth Pro 2 - Qt (PyQt6) interface, per the approved UI design brief
(design/UI_Design_Brief.html): queue | viewer | inspector, render bar, render guide tab,
dark graphite theme with the DP2 red-to-purple accent and iOS-style glass buttons.

The interface uses the Depth Pro 2 render worker, preview engine and project settings.
"""

from __future__ import annotations

import math
import os
import queue
import re
import subprocess
import sys
import threading
import time
from contextlib import closing
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(APP_DIR))

import numpy as np  # noqa: E402
from PyQt6.QtCore import QEvent, QObject, QPointF, QRect, QRectF, QSize, Qt, QTimer, QUrl  # noqa: E402
from PyQt6.QtGui import (QAction, QActionGroup, QColor, QDesktopServices, QFontMetricsF, QIcon, QImage, QKeySequence,  # noqa: E402
                           QPainter, QPainterPath, QPen, QPixmap, QPolygonF, QStandardItem,
                           QStandardItemModel)
from PyQt6.QtWidgets import (QAbstractItemView, QAbstractSpinBox, QApplication,  # noqa: E402
                               QComboBox, QFileDialog, QFrame, QHBoxLayout, QHeaderView,
                               QLabel, QLineEdit, QListView, QMainWindow, QMenu, QMessageBox,
                               QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSpinBox, QSplitter,
                               QStackedWidget, QStyle, QStyledItemDelegate, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

import camera  # noqa: E402,F401
import depthpro2_core as core  # noqa: E402
from model_dialog import ensure_models
import guide  # noqa: E402
import preview as pv  # noqa: E402
import qt_theme as T  # noqa: E402
import qt_widgets as W  # noqa: E402
import seqio  # noqa: E402

CHUNK_PRESETS = {1: 0, 4: 1, 8: 2, 16: 4}  # window -> overlap (as the render guide uses)
CHUNK_SIZES = [1, 4, 8, 16]
RES_MODES = ["auto", "full", "half", "custom"]
AUTO_RENDER_LONG_EDGE = 2048


def _even(v: float) -> int:
    return max(2, int(round(v / 2.0)) * 2)


def render_size(job) -> tuple[int, int]:
    """Resolve the job’s output dimensions while preserving the plate’s aspect ratio."""
    w, h = job.size or (0, 0)
    mode = getattr(job, "res_mode", "auto")
    if not w or not h or mode == "full":
        return w, h
    if mode == "half":
        s = 0.5
    else:
        long_edge = (AUTO_RENDER_LONG_EDGE if mode == "auto"
                     else getattr(job, "res_long", None))
        if not long_edge or long_edge >= max(w, h):
            return w, h
        s = long_edge / max(w, h)
    return min(w, _even(w * s)), min(h, _even(h * s))


def job_f_px_render(job) -> float | None:
    """Focal in pixels at the RENDER size: f_px scales with the image width."""
    f = core.job_f_px(job)
    w, _ = job.size or (0, 0)
    rw, _ = render_size(job)
    return f * rw / w if (f and w and rw) else f


OUTPUT_MODES = ["source", "folder"]


class QtWorker(core.Worker):
    """core.Worker plus the per-job render size: frames are downscaled before the model,
    EXR display windows are scaled to match, and the info txt records the reformat."""

    def _resize(self, job, rgb):
        rw, rh = getattr(job, "render_size_run", None) or (0, 0)
        if not rw or (rgb.shape[1], rgb.shape[0]) == (rw, rh):
            return rgb
        from PIL import Image

        return np.array(Image.fromarray(rgb).resize((rw, rh), Image.Resampling.LANCZOS))

    def _hdr(self, job, hdr):
        rw, rh = getattr(job, "render_size_run", None) or (0, 0)
        if hdr is None or not rw or "displayWindow" not in hdr:
            return hdr
        (x0, y0), (x1, y1) = (tuple(int(v) for v in w) for w in hdr["displayWindow"])
        sw, sh = x1 - x0 + 1, y1 - y0 + 1
        if (sw, sh) == (rw, rh):
            return hdr
        nx0, ny0 = round(x0 * rw / sw), round(y0 * rh / sh)
        out = dict(hdr)
        out["displayWindow"] = (np.array([nx0, ny0]), np.array([nx0 + rw - 1, ny0 + rh - 1]))
        out["dataWindow"] = out["displayWindow"]
        return out

    def _sized_source(self, job, source):
        frames, fps, expected = source

        def resized():
            with closing(frames):
                for label, rgb, hdr in frames:
                    yield label, self._resize(job, rgb), self._hdr(job, hdr)

        return resized(), fps, expected

    def video_source(self, job):
        return self._sized_source(job, super().video_source(job))

    def exr_source(self, job):
        return self._sized_source(job, super().exr_source(job))

    def process_image(self, index, job, net, transform, dp_cli):
        import depth_pro_2.utils as U

        orig, me = U.load_rgb, threading.current_thread()

        def load(path):
            rgb, f = orig(path)
            if threading.current_thread() is not me:  # the preview thread keeps full size
                return rgb, f
            w0 = rgb.shape[1]
            small = self._resize(job, rgb)
            return small, (f * small.shape[1] / w0 if f else None)

        U.load_rgb = load
        try:
            return super().process_image(index, job, net, transform, dp_cli)
        finally:
            U.load_rgb = orig

    def process(self, index, job, net, transform, dp_cli):
        before = set(self.out_dir.glob("*-depth_info.txt"))
        super().process(index, job, net, transform, dp_cli)
        w, h = job.size or (0, 0)
        rw, rh = getattr(job, "render_size_run", None) or (w, h)
        if (rw, rh) == (w, h) or not w:
            return
        new = [p for p in self.out_dir.glob("*-depth_info.txt") if p not in before]
        how = {"half": "half of"}.get(getattr(job, "res_mode", ""), "reformatted from")
        line = (f"Render size:   {rw}x{rh} ({how} the {w}x{h} source; downscaled before the "
                f"model, outputs are at this size - Reformat to the plate in comp)")
        for info in new:
            lines = info.read_text(encoding="utf-8").splitlines()
            at = next((i + 1 for i, x in enumerate(lines) if x.startswith("Size:")), 2)
            lines.insert(at, line)
            info.write_text("\n".join(lines) + "\n", encoding="utf-8")
            self.emit("log", f"Rendered at {rw}x{rh} (source {w}x{h}).")


MODEL_CODES = ["S", "B", "L", "H+"]
MODEL_SUFFIX = {"S": "-s", "B": "-b", "L": "-l", "H+": "-h"}


def model_key_for(code):
    return next(k for k, v in core.MODELS.items() if v.endswith(MODEL_SUFFIX[code]))


def model_code_for(key):
    v = core.MODELS.get(key, "depthpro2-h")
    return next((c for c, s in MODEL_SUFFIX.items() if v.endswith(s)), "H+")


def hline():
    f = QFrame()
    f.setObjectName("HLine")
    return f


def vline():
    f = QFrame()
    f.setObjectName("VLine")
    return f


def label(text="", name=None, wrap=False):
    lab = QLabel(text)
    if name:
        lab.setObjectName(name)
    lab.setWordWrap(wrap)
    return lab


def mono_edit(placeholder="", width=72):
    e = QLineEdit()
    e.setProperty("mono", True)
    e.setPlaceholderText(placeholder)
    e.setFixedWidth(width)
    e.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    return e


def set_invalid(w, bad):
    if bool(w.property("invalid")) != bad:
        w.setProperty("invalid", bad)
        w.style().unpolish(w)
        w.style().polish(w)


# ======================================================================== preview engine
class QtEngine(pv.Engine):
    """Same engine as the Tk app; results also carry the colour-scale distance (metre bar)."""

    def _result(self, key, pred, took, full=False, scale=1.0):
        dp = self.dp_cli
        inv = dp.inverse_metric_depth(pred)
        cs = dp.color_scale(inv)
        colour = dp.colorize(inv, cs)
        depth = pred["depth"].float().cpu().numpy()
        finite = depth[np.isfinite(depth)]
        rng = (float(np.percentile(finite, 5)), float(np.percentile(finite, 95))) \
            if finite.size else None
        sky = 100.0 * (1 - finite.size / depth.size)
        small = pv.shrink(depth, pv.HOVER_MAX_W)
        small = np.where(small > 6e4, np.inf, small).astype(np.float16)
        focal_full_res = float(pred["focallength_px"]) / scale
        self.results.put(("depth", key, pv.shrink(colour), small, focal_full_res, rng, sky,
                          took, full, 1.0 / cs))


class PreviewController(QObject):
    """Handle scrubbing, playback, and depth previews around the playhead."""

    def __init__(self, win: "MainWindow"):
        super().__init__(win)
        self.win = win
        self.job = None
        self.count = 0
        self.labels: list[str] = []
        self.index = 0
        self.fps = None
        self.full_size = None
        self.src_cache = pv.ByteLRU(pv.CACHE_BYTES // 2)
        self.depth_cache = pv.ByteLRU(pv.CACHE_BYTES // 2)
        self.current_src = None
        self.current = None  # depth cache entry shown
        self._planned: set = set()
        self.playing = False
        self._play_t0 = 0.0
        self._play_i0 = 0
        self.results: queue.Queue = queue.Queue()
        self.engine = QtEngine(self.results)
        self.engine.start()
        self.plan_timer = QTimer(self, singleShot=True, interval=pv.PLAN_DELAY_MS)
        self.plan_timer.timeout.connect(self._plan)
        self.play_timer = QTimer(self)
        self.play_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.play_timer.timeout.connect(self._tick)
        self.poll_timer = QTimer(self, interval=30)
        self.poll_timer.timeout.connect(self._poll)
        self.poll_timer.start()

    # -- keys ---------------------------------------------------------------------------
    def _cs(self):
        return self.job.colourspace if self.job is not None else ""

    def _src_key(self, i):
        return (self.job.key, self._cs(), i)

    def _keybase(self):
        return (self.job.key, self._cs(), core.job_f_px(self.job))

    def _depth_key(self, i):
        return self._keybase() + (i,)

    # -- API ----------------------------------------------------------------------------
    def show_job(self, job):
        if self.job is job:
            return
        self.stop_play()
        self.job = job
        self.count, self.labels, self.index, self.fps = 0, [], 0, None
        self.current_src = self.current = None
        self._planned = set()
        tl = self.win.timeline
        tl.count, tl.ready, tl.pending, tl.working = 0, set(), set(), None
        tl.update()
        self.win.viewer.clear()
        self.win.viewer.src_label = job.label
        self.win.frame_lab.setText("\u2014")
        self.win.range_lab.setText("Opening\u2026")
        self.engine.open(job)

    def clear(self):
        self.stop_play()
        self.job = None
        self.count = 0
        for b in self.win.transport:
            b.setEnabled(False)
        self.win.set_transport_visible(True)
        self.win.viewer.clear()
        self.win.timeline.count = 0
        self.win.timeline.update()
        self.win.frame_lab.setText("\u2014")
        self.win.range_lab.setText("")
        self.win.info_lab.setText("")

    def refresh_job(self, job):
        if job is not self.job:
            return
        self.engine.invalidate()
        self.go_to(self.index, force=True)

    def set_paused(self, paused):
        self.engine.set_paused(paused)
        if paused:
            self.engine.set_plan([])
            self._planned = set()
            self.win.timeline.working = None
            self._refresh_marks()
        self.win.viewer.dep_state = "paused" if paused else ""
        self.win.preview_status("Preview depth paused while rendering." if paused else "")
        if not paused:
            self.schedule_plan()
        self._show_depth()

    def step(self, s):
        if not self.count:
            return
        if s == "home":
            self.go_to(0)
        elif s == "end":
            self.go_to(self.count - 1)
        else:
            self.go_to(self.index + s)

    def seek(self, i):
        self.stop_play()
        self.go_to(i)

    def go_to(self, i, force=False, plan=True):
        if self.job is None or not self.count:
            return
        i = max(0, min(self.count - 1, int(i)))
        if i == self.index and not force and self.current_src is not None:
            return
        self.index = i
        self.win.timeline.index = i
        self.win.frame_lab.setText("" if self.job.kind == "image" else self.labels[i])
        src = self.src_cache.get(self._src_key(i))
        if src is not None and not force:
            self.current_src = src
            self.win.viewer.set_images(src=W.np_to_qimage(src), keep_dep=True)
        else:
            self.engine.show(self.job, i)
        self._show_depth()
        self._refresh_marks()
        if plan:
            self.schedule_plan()

    # -- playback ------------------------------------------------------------------------
    def play_fps(self):
        fps = self.fps or self.win.seq_fps() or 24.0
        return max(1.0, min(120.0, float(fps)))

    def toggle_play(self):
        self.stop_play() if self.playing else self.start_play()

    def start_play(self):
        if self.job is None or self.count < 2:
            return
        if self.index >= self.count - 1:
            self.go_to(0, plan=False)
        self.playing = True
        self._play_t0, self._play_i0 = time.perf_counter(), self.index
        self.plan_timer.stop()
        self.win.play_btn.set_glyph("pause")
        self.play_timer.start(max(1, int(500 / self.play_fps())))

    def stop_play(self):
        if not self.playing:
            return
        self.playing = False
        self.play_timer.stop()
        self.win.play_btn.set_glyph("play")
        self.schedule_plan()

    def _tick(self):
        if not self.playing:
            return
        el = time.perf_counter() - self._play_t0
        target = (self._play_i0 + int(el * self.play_fps())) % self.count
        if target != self.index:
            self.go_to(target, plan=False)

    # -- depth planning ------------------------------------------------------------------
    def schedule_plan(self):
        self.plan_timer.start()

    def _frames_around(self):
        r = self.win.range_spin.value()
        i, n = self.index, self.count
        return [i] + list(range(i + 1, min(n, i + r + 1))) + list(range(max(0, i - r), i))

    def _plan(self):
        if self.job is None or not self.count or self.playing:
            return
        if not self.win.auto_toggle.isChecked():
            self.engine.set_plan([])
            self._planned = set()
            self._show_depth()
            self._refresh_marks()
            return
        f_px = core.job_f_px(self.job)
        items = [(self._depth_key(j), self.job, j, f_px) for j in self._frames_around()
                 if self._depth_key(j) not in self.depth_cache]
        self._planned = {it[2] for it in items}
        self.engine.set_plan(items)
        self._show_depth()
        self._refresh_marks()

    def depth_now(self):
        if self.job is None or not self.count:
            return
        key = self._depth_key(self.index)
        if key in self.depth_cache:
            return
        if self.engine.model_state in ("none", "failed"):
            if not ensure_models((pv.PREVIEW_MODEL, "depthpro2-fov"), self.win):
                return
            if self.engine.model_state == "failed":
                self.engine.model_state = "none"
        with self.engine.lock:
            rest = [it for it in self.engine.plan if it[0] != key]
        self._planned.add(self.index)
        self.engine.set_plan([(key, self.job, self.index, core.job_f_px(self.job))] + rest)
        self._show_depth()
        self._refresh_marks()

    def _refresh_marks(self):
        if self.job is None:
            return
        tl = self.win.timeline
        kb = self._keybase()
        tl.ready = {k[3] for k in self.depth_cache if k[:3] == kb}
        tl.pending = self._planned - tl.ready
        tl.update()

    def _show_depth(self):
        v = self.win.viewer
        hit = self.depth_cache.get(self._depth_key(self.index)) if self.job else None
        if hit is None:
            self.current = None
            if not self.engine.paused:
                v.dep_state = "generating" if self.index in self._planned else (
                    "" if self.win.auto_toggle.isChecked() else "off")
            v.near_m = None
            v.set_images(dep=None, depth_small=None)
            self.win.info_lab.setText("")
            return
        colour, depth, focal, rng, sky, near = hit
        self.current = hit
        v.near_m = near
        v.full_size = self.full_size
        v.set_images(dep=W.np_to_qimage(colour), depth_small=depth)
        parts = [f"focal {focal:.0f} px"]
        back = core.job_filmback(self.job)[0] if getattr(self.job, "probed", True) else None
        if back and self.full_size:
            parts[0] += f" ({focal * back / self.full_size[1]:.1f} mm)"
        parts.append(f"{rng[0]:.1f} \u2013 {rng[1]:.1f} m" if rng else "all sky")
        parts.append(f"sky {sky:.0f}%")
        self.win.info_lab.setText("  \u00b7  ".join(parts))

    # -- results -------------------------------------------------------------------------
    def _poll(self):
        marks = False
        try:
            while True:
                ev = self.results.get_nowait()
                kind = ev[0]
                if kind == "opened":
                    _, job, count, labels, fps = ev
                    if job is not self.job:
                        continue
                    if job.kind == "video":  # plain frame numbers: 30, not 000030
                        labels = [str(int(x)) for x in labels]
                    self.count, self.labels, self.fps = count, labels, fps
                    tl = self.win.timeline
                    tl.count, tl.labels = count, labels
                    still = job.kind == "image"
                    self.win.range_lab.setText(
                        "single image" if still else
                        f"/ {labels[0]}\u2013{labels[-1]}  \u00b7  {count} fr")
                    self.win.set_transport_visible(not still)
                    for b in self.win.transport:
                        b.setEnabled(not still)
                    self.index = -1
                    self.go_to(0)
                elif kind == "frame":
                    _, job, idx, small, full_size = ev
                    if job is not self.job:
                        continue
                    self.full_size = full_size
                    self.win.viewer.full_size = full_size
                    self.src_cache.put(self._src_key(idx), small)
                    if idx == self.index:
                        self.current_src = small
                        self.win.viewer.set_images(src=W.np_to_qimage(small), keep_dep=True)
                    if getattr(job, "thumb", None) is None:
                        self.win.set_thumb(job, small)
                elif kind == "working":
                    key = ev[1]
                    if self.job is not None and key[:3] == self._keybase():
                        self.win.timeline.working = key[3]
                        marks = True
                elif kind == "depth":
                    _, key, colour, depth, focal, rng, sky, took, full, near = ev
                    self.depth_cache.put(key, (colour, depth, focal, rng, sky, near))
                    self.win.timeline.working = None
                    self._planned.discard(key[3])
                    if not self.engine.paused:
                        self.win.preview_status(f"Depth {took:.2f} s/frame")
                    marks = True
                    if self.job is not None and key[0] == self.job.key:
                        self.win.set_depth_thumb(self.job, colour)
                    if self.job is not None and key == self._depth_key(self.index):
                        self._show_depth()
                elif kind == "status":
                    if not self.engine.paused:
                        self.win.preview_status(ev[1])
        except queue.Empty:
            pass
        if marks:
            self._refresh_marks()


# ============================================================================ queue view
class QueueDelegate(QStyledItemDelegate):
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.name_font = T.ui_font(9)
        self.meta_font = T.mono_font(7.6)
        self.pill_font = T.ui_font(7.8, 600)

    def sizeHint(self, option, index):
        h = QFontMetricsF(self.name_font).height() + QFontMetricsF(self.meta_font).height() + 20
        return QSize(200, round(h))

    def paint(self, p: QPainter, option, index):
        job = self.win.jobs[index.data(Qt.ItemDataRole.UserRole)]
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        r = option.rect.adjusted(0, 2, 0, -2)
        sel = bool(option.state & QStyle.StateFlag.State_Selected)
        hov = bool(option.state & QStyle.StateFlag.State_MouseOver)
        flat = T.flat()
        if flat:  # Eva: every row is a bordered capsule; selection = accent border + tint
            rr = QRectF(r).adjusted(0.5, 0.5, -0.5, -0.5)
            path = W.theme_path(rr, 3.0)
            acc = T.DP_RED if T.STYLE == "eva" else T.CORAL
            p.fillPath(path, W.rgba(acc, 0.09) if sel else (W.rgba("#FFFFFF", 0.03) if hov else
                                                          W.rgba(T.BG, 0.55)))
            p.setPen(QPen(QColor(acc) if sel else QColor(T.LINE), 1))
            p.drawPath(path)
        elif sel or hov:
            path = QPainterPath()
            path.addRoundedRect(QRectF(r).adjusted(0.5, 0.5, -0.5, -0.5), 8, 8)
            p.fillPath(path, QColor(T.RAISED) if sel else W.rgba("#FFFFFF", 0.035))
            if sel:
                p.setPen(QPen(QColor(T.LINE_STRONG), 1))
                p.drawPath(path)
        # thumbnail: source, with depth on the right half once previewed
        th = r.height() - 16
        tw = round(th * 1.5)
        tr = QRect(r.left() + 8, r.top() + 8, tw, th)
        tp = QPainterPath()
        trad = 5 if T.STYLE == "graphite" else (0 if T.STYLE == "eva" else 2)
        tp.addRoundedRect(QRectF(tr), trad, trad)
        p.setClipPath(tp)
        p.fillRect(tr, QColor("#2B2F36"))
        thumb = getattr(job, "thumb", None)
        if thumb is not None:
            p.drawImage(tr, thumb, self.cover(thumb, tr))
        dthumb = getattr(job, "depth_thumb", None)
        if dthumb is not None:
            half = QRect(tr.left() + tr.width() // 2, tr.top(), tr.width() - tr.width() // 2,
                         tr.height())
            src = self.cover(dthumb, tr)  # same crop as the source, right half only
            p.drawImage(half, dthumb, QRect(src.left() + src.width() // 2, src.top(),
                                            src.width() - src.width() // 2, src.height()))
        p.setClipping(False)
        p.setPen(QPen(W.rgba("#FFFFFF", 0.08), 1))
        p.drawPath(tp)
        # pill (graphite) or lamp + status word (Eva themes)
        text, fg, bg = self.pill(job)
        p.setFont(self.pill_font)
        pf = QFontMetricsF(self.pill_font)
        if flat:
            word, shape = self.eva_status(job, text)
            pw, ph = pf.horizontalAdvance(word) + 16, pf.height() + 3
            pr = QRect(round(r.right() - 8 - pw), round(r.center().y() - ph / 2), round(pw), round(ph))
            cy, lx = pr.center().y() + 0.5, pr.left() + 4.5
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fg)
            if shape == "run":
                p.drawRect(QRectF(lx - 4, cy - 4, 8, 8))
            elif shape == "done":
                if T.STYLE == "eoe":
                    W.draw_cross(p, QPointF(lx, cy), 5, T.CROSS)
                else:
                    p.drawEllipse(QPointF(lx, cy), 4, 4)
            elif shape == "fail":
                p.drawPolygon(QPolygonF([QPointF(lx, cy - 5), QPointF(lx + 5, cy), QPointF(lx, cy + 5),
                                         QPointF(lx - 5, cy)]))
            else:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(fg, 1))
                p.drawRect(QRectF(lx - 3.5, cy - 3.5, 7, 7))
            p.setPen(fg)
            p.drawText(pr.adjusted(12, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, word)
        else:
            pw, ph = pf.horizontalAdvance(text) + 14, pf.height() + 3
            pr = QRect(round(r.right() - 8 - pw), round(r.center().y() - ph / 2), round(pw), round(ph))
            pp = QPainterPath()
            pp.addRoundedRect(QRectF(pr), ph / 2, ph / 2)
            p.fillPath(pp, bg)
            p.setPen(fg)
            p.drawText(pr, Qt.AlignmentFlag.AlignCenter, text)
        # text
        x = tr.right() + 10
        avail = pr.left() - 8 - x
        nf = QFontMetricsF(self.name_font)
        p.setFont(self.name_font)
        p.setPen(QColor(T.TEXT))
        y = r.top() + 8
        p.drawText(QRect(x, y, avail, round(nf.height())), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   nf.elidedText(job.label.split("  [")[0], Qt.TextElideMode.ElideRight, avail))
        mf = QFontMetricsF(self.meta_font)
        p.setFont(self.meta_font)
        p.setPen(QColor(T.MUTED))
        p.drawText(QRect(x, round(y + nf.height() + 2), avail, round(mf.height())),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   mf.elidedText(self.win.job_meta(job), Qt.TextElideMode.ElideRight, avail))
        p.restore()

    @staticmethod
    def cover(img, target):
        """Source rect of img that fills target without stretching (centre crop)."""
        iw, ih = img.width(), img.height()
        ta = target.width() / max(1, target.height())
        if iw / max(1, ih) > ta:
            w = round(ih * ta)
            return QRect((iw - w) // 2, 0, w, ih)
        h = round(iw / ta)
        return QRect(0, (ih - h) // 2, iw, h)

    @staticmethod
    def eva_status(job, text):
        """Console words + lamp shape; colour never carries the meaning alone."""
        eva = T.STYLE == "eva"
        if job.status == "Done":
            return ("COMPLETE" if eva else "DONE"), "done"
        if job.status == "Failed" or (getattr(job, "unreadable", False) and job.status == "Queued"):
            return ("REJECTED" if eva else "FAILED"), "fail"
        if job.status == "Cancelled":
            return ("ABORTED" if eva else "CANCELLED"), "queued"
        if text not in ("Queued",):
            return text.upper(), "run"
        return ("STANDBY" if eva else "WAITING"), "queued"

    @staticmethod
    def pill(job):
        s = getattr(job, "pill", None) or job.status
        if job.status == "Done":
            return "Done", QColor(T.OK), W.rgba(T.OK, 0.14)
        if job.status == "Failed":
            return "\u26A0 Failed", QColor(T.ERR), W.rgba(T.ERR, 0.16)
        if getattr(job, "unreadable", False) and job.status == "Queued":
            return "\u26A0 Unreadable", QColor(T.ERR), W.rgba(T.ERR, 0.16)
        if job.status == "Cancelled":
            return "Cancelled", QColor(T.MUTED), W.rgba("#FFFFFF", 0.07)
        if s not in ("Queued",):
            return s, QColor("#FF6D88" if not T.flat() else T.DP_RED), W.rgba(T.DP_RED, 0.16)
        return "Queued", QColor(T.MUTED), QColor("#2A2A33")


class ThumbLoader(threading.Thread):
    """Per queued job, off the UI thread: probe (fps, size, frame count), then a thumbnail."""

    def __init__(self, out: queue.Queue):
        super().__init__(daemon=True)
        self.inq: queue.Queue = queue.Queue()
        self.out = out

    def run(self):
        while True:
            job = self.inq.get()
            try:
                job.fps, job.fps_note = core.detect_fps(job.kind, job.path, job.seq)
                core.job_size(job)
                cam = core.job_camera(job)
                detected = seqio.find_colourspace(cam.colourspace)
                if detected:
                    job.colourspace = detected
                job.nframes = len(job.seq.frames) if job.kind == "exr" else (
                    core.expected_frames(job) if job.kind == "video" else 1)
            except Exception:
                pass
            job.unreadable = (job.size or (0, 0))[0] == 0
            job.probed = True
            self.out.put(("probe", job))
            if job.unreadable:
                continue
            try:
                if job.kind == "video" and job.cam.is_arriraw:
                    rgb = pv.ArrirawSource(job).get(0)
                elif job.kind == "video":
                    import av

                    from depth_pro_2.utils import upright

                    with av.open(str(job.path)) as c:
                        rgb = seqio.rgb8_to_display_uint8(upright(next(c.decode(video=0))),
                                                          job.colourspace)
                elif job.kind == "image":
                    from PIL import Image, ImageOps

                    with Image.open(job.path) as im:
                        im.draft("RGB", (320, 320))
                        im = ImageOps.exif_transpose(im).convert("RGB")
                        im.thumbnail((320, 320))
                        rgb = seqio.rgb8_to_display_uint8(np.asarray(im), job.colourspace)
                else:
                    rgb, _ = seqio.read_exr_rgb(job.seq.paths()[0][1])
                    rgb = seqio.to_display_uint8(rgb, job.colourspace)
                self.out.put(("thumb", job, pv.shrink(rgb, 160)))
            except Exception:
                pass


# ============================================================================ render guide
class GuidePage(QWidget):
    TINT = {"best": (T.OK, 0.26), "good": (T.OK, 0.13), "ok": (T.WARN, 0.13),
            "slow": (T.WARN, 0.26), "no": (T.ERR, 0.22)}

    def __init__(self):
        super().__init__()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(28, 22, 28, 22)
        lay.setSpacing(10)
        lay.addWidget(label("Render guide \u2014 what to submit", "Title"))
        lay.addWidget(label(
            "Measured on this workstation (RTX 5090, 32 GB). Up to 2K, H+ with 8-frame chunks "
            "gives the best result in good time. 1440p works but is about 3\u00d7 slower. 4K only "
            "fits with 4-frame chunks and uses nearly all GPU memory: close CorridorKey / Resolve "
            "first, or downscale the plate to 2K, and scrub the preview before rendering. Pick "
            "the chunk size in the inspector under Render \u2192 Chunks.", "Muted", wrap=True))
        calc = QHBoxLayout()
        calc.setSpacing(8)
        calc.addWidget(label("Clip length", "Muted"))
        self.secs = QSpinBox()
        self.secs.setRange(1, 3600)
        self.secs.setValue(4)
        self.secs.setSuffix(" s")
        self.secs.setProperty("mono", True)
        self.secs.setFixedWidth(80)
        calc.addWidget(self.secs)
        calc.addSpacing(12)
        calc.addWidget(label("Frame rate", "Muted"))
        self.fps = QComboBox()
        self.fps.setEditable(True)
        self.fps.addItems(["23.976", "24", "25", "29.97", "30", "48", "50", "59.94", "60"])
        self.fps.setCurrentText("24")
        self.fps.setFixedWidth(90)
        calc.addWidget(self.fps)
        self.frames = label("", "MonoMuted")
        calc.addSpacing(12)
        calc.addWidget(self.frames)
        calc.addStretch(1)
        lay.addLayout(calc)
        self.table = QTableWidget(len(guide.BENCH), 7)
        self.table.setObjectName("Guide")
        self.table.setHorizontalHeaderLabels(
            ["Model", "Resolution", "4-frame: per chunk \u00d7 chunks", "Total (4-frame)",
             "8-frame: per chunk \u00d7 chunks", "Total (8-frame)", "Recommendation"])
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        hh = self.table.horizontalHeader()
        hh.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        for c in range(6):
            hh.setSectionResizeMode(c, QHeaderView.ResizeMode.ResizeToContents)
        hh.setSectionResizeMode(6, QHeaderView.ResizeMode.Stretch)
        rowh = round(QFontMetricsF(T.ui_font(9)).height() * 2.3)
        self.table.verticalHeader().setDefaultSectionSize(rowh)
        self.table.setFixedHeight(rowh * len(guide.BENCH) + rowh + 4)
        lay.addWidget(self.table)
        legend = QHBoxLayout()
        legend.setSpacing(8)
        for name in ("best", "good", "ok", "slow", "no"):
            col, a = self.TINT[name]
            c = QColor(col)
            chip = label(guide.RATING_TEXT[name])
            chip.setStyleSheet(f"background: rgba({c.red()},{c.green()},{c.blue()},{a});"
                               f"border-radius: 9px; padding: 2px 10px;")
            legend.addWidget(chip)
        legend.addStretch(1)
        lay.addLayout(legend)
        lay.addWidget(label(
            f"Total = chunks \u00d7 time per chunk + ~{guide.STARTUP_S:.0f} s startup (model load + "
            "focal length). Row colour = the best option on that row; 8-frame chunks give steadier "
            "depth, 4-frame chunks are faster and use less memory. Not included: writing MP4 / "
            "PNG / EXR files (roughly 10\u201330 s per 100 frames at 4K). Times are about \u00b115% "
            "and slow down if other apps use the GPU. 2K (2048\u00d71080) runs within a few percent "
            "of HD. 16-frame chunks are not listed: too slow / too much memory.", "Faint",
            wrap=True))
        lay.addStretch(1)
        self.secs.valueChanged.connect(self.refresh)
        self.fps.currentTextChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        try:
            frames = max(1, round(self.secs.value() * seqio.parse_fps(self.fps.currentText())))
        except ValueError:
            frames = 96
        self.frames.setText(f"= {frames} frames")
        notes = {
            ("H+", "HD / 2K"): "Recommended: H+, 8-frame chunks (steadiest)",
            ("H+", "1440p"): "OK: H+, 4-frame chunks for speed",
            ("H+", "4K UHD"): "Slow: 4-frame only, nothing else on the GPU",
            ("L", "HD / 2K"): "Good: fastest option at HD / 2K",
            ("L", "1440p"): "OK: faster than H+ at 1440p",
            ("L", "4K UHD"): "Slow: 4-frame only; 8-frame runs out of memory",
        }
        mono = T.mono_font(8.5)
        for r, (model, res, pixels, data) in enumerate(guide.BENCH):
            row = [model, f"{res}  ({pixels})"]
            for window in (4, 8):
                bench = data.get(window)
                if bench is None:
                    row += ["not measured (too much memory)", "not practical"]
                    continue
                per, n, _, total = guide.estimate(bench[0], frames, window)
                if guide.RATING[(model, res, window)] == "no":
                    row += [f"{guide.fmt(per)} \u00d7 {n}  (out of GPU memory)",
                            f"~{guide.fmt(total)}  (not practical)"]
                else:
                    row += [f"{guide.fmt(per)} \u00d7 {n}  ({bench[1]:.0f} GB)",
                            f"~{guide.fmt(total)}"]
            row.append(notes[(model, res)])
            best = min((guide.RATING[(model, res, w)] for w in (4, 8)),
                       key=["best", "good", "ok", "slow", "no"].index)
            col, a = self.TINT[best]
            for c, txt in enumerate(row):
                it = QTableWidgetItem("  " + txt)
                it.setBackground(W.rgba(col, a))
                if c in (2, 3, 4, 5):
                    it.setFont(mono)
                if c == 0:
                    it.setFont(T.ui_font(9, 600))
                self.table.setItem(r, c, it)



JP_CAPTIONS = {"Shot": "\u64ae\u5f71", "Render": "\u6f14\u7b97", "Output": "\u51fa\u529b",
               "QUEUE": "\u5f85\u6a5f\u5217"}

# ============================================================================== main window
class MainWindow(QMainWindow):
    def __init__(self, source_frame=None, camera_name="", focal_mm=None):
        super().__init__()
        self.source_frame = source_frame
        self.shot_camera = camera_name
        self.shot_focal_mm = focal_mm
        self.setWindowTitle(f"Make Depth — {source_frame.name}" if source_frame else "Depth Pro 2")
        self.settings = core.load_settings()
        st = self.settings
        W.GLASS["reduce"] = bool(st.get("reduce_transparency", False))
        self.ui = dict(theme=st.get("ui_theme", "graphite"), scheme=st.get("ui_scheme", "shinji"),
                       details=bool(st.get("ui_details", True)),
                       title_card=bool(st.get("ui_title_card", True)),
                       seven_seg=bool(st.get("ui_seven_seg", True)),
                       speed_graph=bool(st.get("ui_speed_graph", True)),
                       jp=bool(st.get("ui_jp_captions", False)))
        T.apply_theme(self.ui["theme"], self.ui["scheme"], self.ui["details"])
        QApplication.instance().setPalette(T.palette())
        QApplication.instance().setStyleSheet(T.stylesheet())
        self._eta_end = None
        self.jobs: list = []
        self.worker = None
        self.events: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.running: list[int] = []
        self.run: dict = {}
        self._lens_loading = False
        self.thumb_q: queue.Queue = queue.Queue()
        self.thumbs = ThumbLoader(self.thumb_q)
        self.thumbs.start()
        self._gpu = None
        self._ready = False  # no settings.json writes until the UI is fully loaded
        self.setAcceptDrops(source_frame is None)

        root = QWidget()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_header())
        outer.addWidget(hline())
        self.pages = QStackedWidget()
        outer.addWidget(self.pages, 1)
        self.pages.addWidget(self._build_render_page())
        self.guide = GuidePage()
        self.pages.addWidget(self.guide)
        self.log = QPlainTextEdit()
        self.log.setObjectName("Log")
        self.log.setReadOnly(True)
        self.log.setFixedHeight(150)
        self.log.setVisible(False)
        logwrap = QWidget()
        lw = QVBoxLayout(logwrap)
        lw.setContentsMargins(10, 6, 10, 6)
        lw.addWidget(self.log)
        self.logwrap = logwrap
        logwrap.setVisible(False)
        outer.addWidget(logwrap)
        self.banner = W.HazardBanner()
        outer.addWidget(self.banner)
        self.footer_line = hline()
        outer.addWidget(self.footer_line)
        outer.addWidget(self._build_footer())
        self.card = W.TitleCard(root)

        self.preview = PreviewController(self)
        self._wire()
        self._apply_settings_to_ui()
        self.load_lens_fields()
        self._ready = True
        if source_frame is not None:
            self.split.widget(0).hide()
            self.queue_lab.hide()
            self.all_bar.hide()
            self.render_btn.setToolTip("Render depth for this precomp (Ctrl+R)")
            self.viewer.setFocus()
        else:
            self.qview.setFocus()
        QTimer(self, interval=100, timeout=self.poll_events).start()
        QTimer(self, interval=60, timeout=self.poll_thumbs).start()
        QTimer(self, interval=2500, timeout=self.refresh_gpu).start()
        self.refresh_gpu()
        self.est_timer = QTimer(self, interval=500, timeout=self.tick_estimates_once)
        self.seg_timer = QTimer(self, interval=50, timeout=self.tick_seven_seg)
        QApplication.instance().installEventFilter(self)
        self.apply_theme(save=False)

    # ------------------------------------------------------------------- header + footer
    def _build_header(self):
        h = W.Deco("header")
        self.header = h
        lay = QHBoxLayout(h)
        lay.setContentsMargins(14, 7, 12, 7)
        lay.setSpacing(16)
        logo = QLabel()
        logo.setPixmap(self._logo_pixmap(26))
        logo.setToolTip("Depth Pro 2")
        self.dp_logo = logo
        lay.addWidget(logo)
        self.brand = W.Brand()
        lay.addWidget(self.brand)
        self.tab_seg = W.Segmented(["Render", "Render guide"], 0, pad=(14, 4))
        lay.addWidget(self.tab_seg)
        lay.addStretch(1)
        self.gpu_lab = label("", "MonoMuted")
        lay.addWidget(self.gpu_lab)
        self.gpu_bar = W.GradientBar(4)
        self.gpu_bar.setFixedWidth(74)
        lay.addWidget(self.gpu_bar)
        self.gpu_mem = label("", "MonoMuted")
        lay.addWidget(self.gpu_mem)
        self.seg7 = W.SevenSeg()
        self.seg7.setToolTip("Render time left for the whole queue")
        lay.addWidget(self.seg7)
        self.gear = W.GlassButton("\u2699", pad=(8, 3), font=T.ui_font(10), tooltip="Settings")
        menu = QMenu(self)
        tm = menu.addMenu("Theme")
        self.theme_group = QActionGroup(self)
        self.act_theme = {}
        for key, name in T.THEMES:
            a = QAction(name, self, checkable=True)
            a.setChecked(self.ui["theme"] == key)
            a.triggered.connect(lambda _=False, k=key: self.set_ui(theme=k))
            self.theme_group.addAction(a)
            tm.addAction(a)
            self.act_theme[key] = a
        self.scheme_menu = menu.addMenu("Colour scheme (Evangelion)")
        self.scheme_group = QActionGroup(self)
        self.act_scheme = {}
        for key in T.SCHEME_ORDER:
            a = QAction(T.EVA_SCHEMES[key]["name"], self, checkable=True)
            a.setChecked(self.ui["scheme"] == key)
            a.triggered.connect(lambda _=False, k=key: self.set_ui(scheme=k))
            self.scheme_group.addAction(a)
            self.scheme_menu.addAction(a)
            self.act_scheme[key] = a
        self.extras_menu = menu.addMenu("Evangelion extras")
        self.act_extra = {}
        for key, name in (("details", "Graphic details"), ("title_card", "Finish title card"),
                          ("seven_seg", "7-segment countdown"), ("speed_graph", "Speed graph"),
                          ("jp", "Japanese captions")):
            a = QAction(name, self, checkable=True)
            a.setChecked(self.ui[key])
            a.toggled.connect(lambda on, k=key: self.set_ui(**{k: on}))
            self.extras_menu.addAction(a)
            self.act_extra[key] = a
        menu.addSeparator()
        self.act_reduce = QAction("Reduce transparency", self, checkable=True)
        self.act_reduce.setChecked(W.GLASS["reduce"])
        self.act_reduce.toggled.connect(self.set_reduce_transparency)
        menu.addAction(self.act_reduce)
        self.act_log = QAction("Show log", self, checkable=True)
        self.act_log.toggled.connect(self.show_log)
        menu.addAction(self.act_log)
        self.gear.clicked.connect(lambda: menu.exec(self.gear.mapToGlobal(
            self.gear.rect().bottomLeft())))
        lay.addWidget(self.gear)
        return h

    def _logo_pixmap(self, height):
        icon = QIcon(str(APP_DIR / "DepthPro2.ico"))
        src = icon.pixmap(256, 256).toImage()
        # crop transparent margins
        xs, ys = [], []
        for y in range(0, src.height(), 2):
            for x in range(0, src.width(), 2):
                if src.pixelColor(x, y).alpha() > 40:
                    xs.append(x)
                    ys.append(y)
        if xs:
            src = src.copy(min(xs), min(ys), max(xs) - min(xs) + 2, max(ys) - min(ys) + 2)
        screen = QApplication.primaryScreen()
        dpr = screen.devicePixelRatio() if screen else 2.0
        img = src.scaledToHeight(round(height * dpr), Qt.TransformationMode.SmoothTransformation)
        pm = QPixmap.fromImage(img)
        pm.setDevicePixelRatio(dpr)
        return pm

    def _build_footer(self):
        f = W.Deco("footer")
        self.footer = f
        lay = QHBoxLayout(f)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(14)
        self.render_btn = W.GlassButton("Render queue", variant="tint", pad=(18, 7),
                                        tooltip="Render every queued job (Ctrl+R)")
        self.cancel_btn = W.GlassButton("Cancel", pad=(14, 7), tooltip="Stop the render now")
        self.cancel_btn.role = "danger"
        self.cancel_btn.setEnabled(False)
        self.hatch = W.Hatch()
        lay.addWidget(self.hatch)
        lay.addWidget(self.render_btn)
        lay.addWidget(self.cancel_btn)
        prog = QVBoxLayout()
        prog.setSpacing(4)
        top = QHBoxLayout()
        self.prog_left = label("Ready.", "MonoMuted")
        self.prog_right = label("", "MonoMuted")
        top.addWidget(self.prog_left, 1)
        top.addWidget(self.prog_right)
        prog.addLayout(top)
        self.file_bar = W.GradientBar(6)
        self.all_bar = W.GradientBar(3, dim=True)
        prog.addWidget(self.file_bar)
        prog.addWidget(self.all_bar)
        lay.addLayout(prog, 1)
        self.queue_lab = label("", "MonoMuted")
        lay.addWidget(self.queue_lab)
        self.speed = W.SpeedGraph()
        self.speed.setToolTip("Render speed (frames per second) over time")
        lay.addWidget(self.speed)
        self.lamps = W.Lamps()
        lay.addWidget(self.lamps)
        self.log_btn = W.GlassButton("Log", pad=(11, 4), font=T.ui_font(8.5),
                                     tooltip="Show / hide the render log")
        lay.addWidget(self.log_btn)
        return f

    # ------------------------------------------------------------------------ render page
    def _build_render_page(self):
        self.split = QSplitter(Qt.Orientation.Horizontal)
        self.split.setHandleWidth(1)
        self.split.setChildrenCollapsible(False)

        # left: queue
        left = W.Deco("queue", "SYS.01")
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 8)
        ll.setSpacing(0)
        qh = QHBoxLayout()
        qh.setContentsMargins(14, 10, 10, 6)
        qh.addWidget(label("QUEUE", "Caps"))
        self.queue_jp = label("", "Jp")
        self.queue_jp.setContentsMargins(6, 0, 0, 0)
        qh.addWidget(self.queue_jp)
        self.queue_count = label("", "Faint")
        qh.addWidget(self.queue_count)
        qh.addStretch(1)
        self.add_btn = W.GlassButton("+ Add", pad=(10, 3), font=T.ui_font(8.5),
                                     tooltip="Add videos, EXR frames or images")
        addmenu = QMenu(self)
        addmenu.addAction("Add files\u2026", self.add_dialog)
        addmenu.addAction("Add folder\u2026", self.add_folder)
        self.add_btn.clicked.connect(lambda: addmenu.exec(self.add_btn.mapToGlobal(
            self.add_btn.rect().bottomLeft())))
        qh.addWidget(self.add_btn)
        ll.addLayout(qh)
        self.model = QStandardItemModel(self)
        self.qview = QListView()
        self.qview.setObjectName("Queue")
        self.qview.setModel(self.model)
        self.qview.setItemDelegate(QueueDelegate(self))
        self.qview.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.qview.setMouseTracking(True)
        self.qview.setUniformItemSizes(True)
        self.qview.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.qview.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.qview.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        ll.addWidget(self.qview, 1)
        self.drop_hint = label("Drop videos, EXR sequences\nor images anywhere", "Faint")
        self.drop_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.drop_hint.setStyleSheet(f"border: 1px dashed {T.LINE_STRONG}; border-radius: 8px;"
                                     f"padding: 12px; margin: 6px 10px 0 10px;")
        ll.addWidget(self.drop_hint)
        self.split.addWidget(left)

        # centre: viewer + timeline + transport
        centre = W.Deco("centre")
        cl = QVBoxLayout(centre)
        cl.setContentsMargins(0, 6, 0, 6)
        cl.setSpacing(4)
        vbar = QHBoxLayout()
        vbar.setContentsMargins(10, 2, 12, 2)
        self.mode_seg = W.Segmented(["Side by side", "Wipe", "Depth"], 0)
        vbar.addWidget(self.mode_seg)
        vbar.addStretch(1)
        self.info_lab = label("", "MonoMuted")
        vbar.addWidget(self.info_lab)
        cl.addLayout(vbar)
        self.viewer = W.Viewer()
        cl.addWidget(self.viewer, 1)
        self.timeline = W.Timeline()
        tlw = QHBoxLayout()
        tlw.setContentsMargins(10, 2, 10, 0)
        tlw.addWidget(self.timeline)
        cl.addLayout(tlw)
        tr = QHBoxLayout()
        tr.setContentsMargins(10, 2, 12, 0)
        tr.setSpacing(5)
        self.transport = []
        for glyph, step, tip in (("first", "home", "First frame (Home)"),
                                 ("back10", -10, "Back 10 frames (Shift+Left)"),
                                 ("prev", -1, "Previous frame (Left)"), (None, None, None),
                                 ("next", 1, "Next frame (Right)"),
                                 ("fwd10", 10, "Forward 10 frames (Shift+Right)"),
                                 ("last", "end", "Last frame (End)")):
            if glyph is None:
                b = W.GlassButton("", variant="light", pad=(15, 3), font=T.ui_font(9, 600),
                                  tooltip="Play / pause (Space)", glyph="play")
                self.play_btn = b
            else:
                b = W.GlassButton("", pad=(10, 3), font=T.ui_font(9), tooltip=tip, glyph=glyph)
                b.clicked.connect(lambda _=False, s=step: (self.preview.stop_play(),
                                                           self.preview.step(s)))
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            self.transport.append(b)
            tr.addWidget(b)
        tr.addSpacing(10)
        self.frame_lab = label("\u2014", "Mono")
        self.frame_lab.setFont(T.mono_font(10, bold=True))
        tr.addWidget(self.frame_lab)
        self.range_lab = label("", "MonoMuted")
        tr.addWidget(self.range_lab)
        tr.addSpacing(16)
        self.pv_status = W.ElidedLabel("", "Faint")
        self.pv_status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.pv_status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        tr.addWidget(self.pv_status, 1)
        tr.addSpacing(12)
        self.auto_toggle = W.Toggle(True)
        self.auto_toggle.setToolTip("Generate depth automatically around the playhead")
        tr.addWidget(self.auto_toggle)
        self.auto_lab = label("Auto depth \u00b1", "Muted")
        tr.addWidget(self.auto_lab)
        self.range_spin = QSpinBox()
        self.range_spin.setRange(0, 30)
        self.range_spin.setProperty("mono", True)
        self.range_spin.setFixedWidth(42)
        self.range_spin.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tr.addWidget(self.range_spin)
        cl.addLayout(tr)
        self.split.addWidget(centre)

        # right: inspector
        self.split.addWidget(self._build_inspector())
        left.setMinimumWidth(250)
        self.split.setStretchFactor(0, 0)
        self.split.setStretchFactor(1, 1)
        self.split.setStretchFactor(2, 0)
        self.split.setSizes([300, 1000, 320])
        return self.split

    def _build_inspector(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(280)
        body = W.Deco("inspector", "SYS.03")
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 2, 0, 10)
        lay.setSpacing(0)

        # Shot
        s = W.Section("Shot", "this job")
        self.shot_sec = s
        self.focal_edit = mono_edit("auto", 70)
        self.focal_edit.setToolTip("Lens focal length in mm. Blank: Depth Pro 2 estimates it.")
        self.camera_label = label("\u2014", "Muted", wrap=True)
        s.row("Camera", self.camera_label)
        s.row("Focal length", self.focal_edit, "mm")
        self.back_combo = QComboBox()
        self.back_combo.addItems([core.FILMBACK_CUSTOM] + [n for n, _ in core.FILMBACK_PRESETS])
        for i, (n, w) in enumerate(core.FILMBACK_PRESETS):
            self.back_combo.setItemData(i + 1, f"{n}: {w:.2f} mm wide", Qt.ItemDataRole.ToolTipRole)
        self.back_combo.setMinimumWidth(190)
        self.back_combo.setMaximumWidth(220)
        s.row("Filmback", self.back_combo)
        self.back_edit = mono_edit("\u2014", 70)
        self.back_edit.setToolTip("Width of the sensor area the image covers, in mm")
        s.row("Filmback width", self.back_edit, "mm")
        self.lens_hint = label("", "HintMuted", wrap=True)
        s.form.addWidget(self.lens_hint)
        s.form.addSpacing(4)
        self.cs_button = self._build_colourspace_picker()
        s.row("Colourspace", self.cs_button)
        self.fps_lab = label("", "Mono")
        s.row("Frame rate", self.fps_lab)
        self.seqfps_edit = mono_edit("24", 60)
        self.seqfps_edit.setToolTip("Used for EXR sequences that don't store a frame rate")
        self.seqfps_row = s.row("EXR fps if not in files", self.seqfps_edit)
        s.form.addSpacing(4)
        self.res_seg = W.Segmented([mode.title() for mode in RES_MODES], 0, pad=(7, 4))
        self.res_seg.setToolTip(f"Auto caps the long edge at {AUTO_RENDER_LONG_EDGE} px. "
                                "Outputs are written at the render size.")
        s.row("Render size", self.res_seg)
        self.res_edit = mono_edit("2048", 70)
        self.res_edit.setToolTip("Long edge in pixels (never upscales)")
        self.res_custom_row = s.row("Long edge", self.res_edit, "px")
        self.res_hint = label("", "HintMuted", wrap=True)
        s.form.addWidget(self.res_hint)
        lay.addWidget(s)
        lay.addWidget(hline())

        # Render
        self.sections = [s]
        r = W.Section("Render", "all jobs")
        self.sections.append(r)
        self.model_seg = W.Segmented(MODEL_CODES, 3, mono=True)
        self.model_seg.setToolTip("S fast \u00b7 B \u00b7 L \u00b7 H+ best (see Render guide)")
        r.row("Model", self.model_seg)
        self.chunk_seg = W.Segmented(["1", "4", "8", "16"], 2, mono=True)
        self.chunk_seg.setToolTip("Frames per chunk; overlap is set automatically (0 / 1 / 2 / 4). "
                                  "1 = every frame on its own: quickest to a first result, "
                                  "no temporal smoothing")
        r.row("Chunks", self.chunk_seg)
        self.rec_lab = label("", "HintMuted", wrap=True)
        r.form.addWidget(self.rec_lab)
        adv = W.Section("Advanced", "", collapsed=True, nested=True)
        adv.layout().setContentsMargins(0, 4, 0, 0)
        self.win_spin = QSpinBox()
        self.win_spin.setRange(1, 64)
        self.ovl_spin = QSpinBox()
        self.ovl_spin.setRange(0, 32)
        for sp in (self.win_spin, self.ovl_spin):
            sp.setProperty("mono", True)
            sp.setFixedWidth(56)
            sp.setAlignment(Qt.AlignmentFlag.AlignRight)
        adv.row("Window", self.win_spin)
        adv.row("Overlap", self.ovl_spin)
        r.form.addWidget(adv)
        lay.addWidget(r)
        lay.addWidget(hline())

        # Output
        o = W.Section("Output", "")
        self.sections.append(o)
        self.t_exr = W.Toggle()
        self.t_png = W.Toggle()
        self.t_mp4 = W.Toggle()
        o.row("EXR depth (Z, metres)", self.t_exr)
        o.row("16-bit PNG (inverse depth)", self.t_png)
        o.row("Colour MP4 / PNG", self.t_mp4)
        o.form.addSpacing(4)
        self.save_seg = W.Segmented(["Sibling folder", "Choose folder"], 0)
        o.row("Save to", self.save_seg)
        self.out_edit = QLineEdit()
        self.out_edit.setPlaceholderText("Choose a folder\u2026")
        self.out_edit.textChanged.connect(lambda t: self.out_edit.setToolTip(t))
        self.browse_btn = W.GlassButton("Browse\u2026", pad=(10, 3), font=T.ui_font(8.5))
        o.row(None, self.out_edit, self.browse_btn, stretch_label=False)
        self.out_hint = label("", "HintMuted", wrap=True)
        o.form.addWidget(self.out_hint)
        self.open_btn = W.GlassButton("Open output folder", pad=(11, 4), font=T.ui_font(8.5),
                                      tooltip="Selected job's output folder")
        o.row(None, self.open_btn, stretch_label=True)
        lay.addWidget(o)
        lay.addStretch(1)
        scroll.setWidget(body)
        return scroll

    # ------------------------------------------------------------------------- wiring
    def _wire(self):
        self.tab_seg.changed.connect(self.pages.setCurrentIndex)
        self.qview.selectionModel().selectionChanged.connect(self.on_select)
        self.qview.customContextMenuRequested.connect(self.queue_menu)
        self.timeline.seek.connect(self.preview.seek)
        self.timeline.wheel_step.connect(lambda s: self.preview.step(s))
        self.viewer.wheel_step.connect(lambda s: self.preview.step(s))
        self.viewer.focus_toggled.connect(self.toggle_focus)
        self.play_btn.clicked.connect(self.preview.toggle_play)
        self.mode_seg.changed.connect(lambda i: self.viewer.set_mode(["side", "wipe", "depth"][i]))
        self.auto_toggle.toggled.connect(lambda _: self.preview.schedule_plan())
        self.range_spin.valueChanged.connect(lambda _: self.preview.schedule_plan())
        self.focal_edit.textEdited.connect(lambda _: self.lens_edited("focal"))
        self.back_edit.textEdited.connect(lambda _: self.lens_edited("back"))
        self.back_combo.activated.connect(self.filmback_preset_chosen)
        self.seqfps_edit.textEdited.connect(self.seq_fps_edited)
        self.res_seg.changed.connect(lambda i: self.res_edited("mode", i))
        self.res_edit.textEdited.connect(lambda _: self.res_edited("long"))
        self.model_seg.changed.connect(lambda _: (self.update_recommendation(), self._res_hint(),
                                                  self.persist()))
        self.chunk_seg.changed.connect(self.chunk_chosen)
        self.win_spin.valueChanged.connect(self.window_spun)
        self.ovl_spin.valueChanged.connect(self.window_spun)
        for t in (self.t_exr, self.t_png, self.t_mp4):
            t.toggled.connect(lambda _: self.persist())
        self.save_seg.changed.connect(lambda _: self.output_mode_changed())
        self.out_edit.editingFinished.connect(self.persist)
        self.browse_btn.clicked.connect(self.pick_output)
        self.open_btn.clicked.connect(self.open_output)
        self.render_btn.clicked.connect(self.start)
        self.cancel_btn.clicked.connect(self.do_cancel)
        self.log_btn.clicked.connect(lambda: self.act_log.setChecked(not self.act_log.isChecked()))

    def _apply_settings_to_ui(self):
        st = self.settings
        self.model_seg.set_index(MODEL_CODES.index(model_code_for(
            st.get("model") if st.get("model") in core.MODELS else next(iter(core.MODELS)))))
        self.win_spin.blockSignals(True)
        self.ovl_spin.blockSignals(True)
        self.win_spin.setValue(int(st.get("window", 8)))
        self.ovl_spin.setValue(int(st.get("overlap", 2)))
        self.win_spin.blockSignals(False)
        self.ovl_spin.blockSignals(False)
        self._sync_chunk_seg()
        om = st.get("output_mode", "source")
        self.t_exr.setChecked(om == "exr" or st.get("out_exr", True))
        self.t_png.setChecked(om != "exr" and st.get("out_png16", False))
        self.t_mp4.setChecked(om != "exr" and st.get("out_mp4", False))
        self.out_edit.setText(st.get("output_dir", ""))
        self.out_edit.setCursorPosition(len(self.out_edit.text()))  # show the folder name end
        self.save_seg.set_index(1 if om == "folder" else 0)
        self.output_mode_changed(save=False)
        st["colourspace"] = seqio.resolve_colourspace(st.get("colourspace") or "")
        self.set_colourspace(st["colourspace"])
        self.seqfps_edit.setText(str(st.get("seq_fps", 24)))
        self.auto_toggle.setChecked(st.get("preview_auto", True))
        self.range_spin.setValue(int(st.get("preview_range", 5)))
        mode = st.get("viewer_mode", "side")
        self.mode_seg.set_index(["side", "wipe", "depth"].index(mode) if mode in
                                ("side", "wipe", "depth") else 0)
        self.viewer.set_mode(["side", "wipe", "depth"][max(0, self.mode_seg.index)])
        self.update_queue_count()
        for b in self.transport:
            b.setEnabled(False)

    # --------------------------------------------------------------------- settings
    def seq_fps(self):
        try:
            return seqio.parse_fps(self.seqfps_edit.text())
        except ValueError:
            return 24.0

    def chunk_values(self):
        return int(self.win_spin.value()), int(self.ovl_spin.value())

    def persist(self):
        if not self._ready:
            return
        try:
            seqio.parse_fps(self.seqfps_edit.text())
            fps = self.seqfps_edit.text().strip()
        except ValueError:
            fps = 24.0
        w, o = self.chunk_values()
        self.settings.update(
            output_dir=self.out_edit.text(),
            output_mode=OUTPUT_MODES[max(0, self.save_seg.index)],
            model=model_key_for(MODEL_CODES[max(0, self.model_seg.index)]),
            window=w, overlap=o, out_mp4=self.t_mp4.isChecked(),
            out_png16=self.t_png.isChecked(), out_exr=self.t_exr.isChecked(),
            seq_fps=fps,
            preview_auto=self.auto_toggle.isChecked(), preview_range=self.range_spin.value(),
            reduce_transparency=W.GLASS["reduce"],
            viewer_mode=["side", "wipe", "depth"][max(0, self.mode_seg.index)],
            ui_theme=self.ui["theme"], ui_scheme=self.ui["scheme"], ui_details=self.ui["details"],
            ui_title_card=self.ui["title_card"], ui_seven_seg=self.ui["seven_seg"],
            ui_speed_graph=self.ui["speed_graph"], ui_jp_captions=self.ui["jp"],
        )
        if self.source_frame is None:
            core.save_settings(self.settings)

    # --------------------------------------------------------------------- themes
    def set_ui(self, **kw):
        self.ui.update(kw)
        self.apply_theme()

    def apply_theme(self, save=True):
        ui = self.ui
        T.apply_theme(ui["theme"], ui["scheme"], ui["details"])
        app = QApplication.instance()
        app.setPalette(T.palette())
        app.setStyleSheet(T.stylesheet())
        flat, eva, eoe = T.flat(), T.STYLE == "eva", T.STYLE == "eoe"
        for k, a in self.act_theme.items():
            a.setChecked(k == T.STYLE)
        for k, a in self.act_scheme.items():
            a.setChecked(k == T.SCHEME)
        self.scheme_menu.setEnabled(eva)
        self.extras_menu.setEnabled(flat)
        self.act_reduce.setEnabled(not flat)
        self.dp_logo.setVisible(not flat)
        self.brand.setVisible(flat)
        self.seg7.setVisible(flat and ui["seven_seg"])
        self.speed.setVisible(flat and ui["speed_graph"])
        self.lamps.setVisible(flat)
        self.hatch.setVisible(eva and ui["details"])
        self.footer_line.setVisible(not flat)
        self.header.set_twinkle(eoe and ui["details"])
        self.render_btn.setText("Make Depth" if self.source_frame else {"eva": "Engage render", "eoe": "Render"}.get(T.STYLE, "Render queue"))
        self.cancel_btn.setText({"eva": "Abort"}.get(T.STYLE, "Cancel"))
        for sec in self.findChildren(W.Section):
            sec.retheme()
        for sec in self.sections:
            sec.set_caption(JP_CAPTIONS.get(sec._title) if (flat and ui["jp"]) else None)
        self.queue_jp.setText(JP_CAPTIONS["QUEUE"] if (flat and ui["jp"]) else "")
        self.queue_jp.setVisible(flat and ui["jp"])
        d = self.qview.itemDelegate()
        d.name_font, d.meta_font, d.pill_font = T.ui_font(9), T.mono_font(7.6), T.ui_font(7.8, 600)
        self.timeline._font = T.mono_font(7.5)
        self.frame_lab.setFont(T.mono_font(10, bold=True))
        self.drop_hint.setStyleSheet(f"border: 1px dashed {T.LINE_STRONG}; border-radius: {T.RM}px;"
                                     f"padding: 12px; margin: 6px 10px 0 10px;")
        for lab in (self.prog_left, self.prog_right, self.queue_lab, self.gpu_lab, self.gpu_mem):
            lab.setStyleSheet(f"color: {T.SAND};" if eoe else "")
        self.update_checks()
        self.tick_seven_seg()
        for w in self.findChildren(QWidget):
            w.updateGeometry()
            w.update()
        self.qview.doItemsLayout()
        if save:
            self.persist()

    def set_reduce_transparency(self, on):
        W.GLASS["reduce"] = on
        for w in self.findChildren(QWidget):
            w.update()
        self.persist()

    def show_log(self, on):
        self.logwrap.setVisible(on)
        self.log.setVisible(on)

    def write_log(self, text):
        self.log.appendPlainText(text.rstrip())

    def preview_status(self, text):
        self.pv_status.setText(text)

    def set_transport_visible(self, on):
        """Timeline + frame buttons are hidden for single images."""
        self.timeline.setVisible(on)
        for w in self.transport + [self.auto_toggle, self.auto_lab, self.range_spin]:
            w.setVisible(on)

    def toggle_focus(self):
        left, right = self.split.widget(0), self.split.widget(2)
        vis = not right.isVisible()
        left.setVisible(vis and self.source_frame is None)
        right.setVisible(vis)
        self.viewer.tools[2].setChecked(not vis)
        if vis and self.source_frame is None:
            self.qview.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.viewer.setFocus(Qt.FocusReason.OtherFocusReason)

    # --------------------------------------------------------------------- chunks
    def _sync_chunk_seg(self):
        w, o = self.chunk_values()
        idx = {c: i for i, c in enumerate(CHUNK_SIZES)}.get(w, -1)
        if idx >= 0 and CHUNK_PRESETS[w] != o:
            idx = -1
        self.chunk_seg.set_index(idx)
        self.update_recommendation()

    def chunk_chosen(self, i):
        w = CHUNK_SIZES[i]
        self.chunk_seg.set_index(i)
        self.win_spin.blockSignals(True)
        self.ovl_spin.blockSignals(True)
        self.win_spin.setValue(w)
        self.ovl_spin.setValue(CHUNK_PRESETS[w])
        self.win_spin.blockSignals(False)
        self.ovl_spin.blockSignals(False)
        self.update_recommendation()
        self.persist()

    def window_spun(self, _):
        self._sync_chunk_seg()
        self.persist()

    def update_recommendation(self):
        """Inline note from the render-guide benchmark for the selected (or first) shot."""
        w, o = self.chunk_values()
        code = MODEL_CODES[max(0, self.model_seg.index)]
        sel = self.selected_jobs() or [j for j in self.jobs if j.status == "Queued"]
        if o >= w:
            self._hint(self.rec_lab, "Overlap must be smaller than the chunk size.", "HintErr")
            return
        if sel and all(j.kind == "image" for j in sel):
            self._hint(self.rec_lab, "Single image: chunk size doesn't apply.", "HintMuted")
            return
        if w == 1:
            self._hint(self.rec_lab, "1-frame chunks: every frame on its own. Fastest to a first "
                                     "frame, but no temporal smoothing, so video depth may "
                                     "flicker.", "HintWarn")
            return
        if w == 16:
            self._hint(self.rec_lab, "16-frame chunks: very slow and memory-hungry on long or "
                                     "large shots (not benchmarked). 8 is recommended.", "HintWarn")
            return
        if not sel:
            self._hint(self.rec_lab, "", "HintMuted")
            return
        job = sel[0]
        if not getattr(job, "probed", True):
            self._hint(self.rec_lab, "", "HintMuted")
            return
        width, _ = render_size(job)
        res = "HD / 2K" if width <= 2200 else ("1440p" if width <= 2700 else "4K UHD")
        bench_model = code if code in ("H+", "L") else None
        rating = guide.RATING.get((bench_model, res, w)) if bench_model and w in (4, 8) else None
        txt, kind = "", "HintMuted"
        if rating == "no":
            txt, kind = f"{res}: {w}-frame chunks are not practical with {code}. Use 4.", "HintErr"
        elif rating == "slow":
            txt, kind = f"{res} with {code} is slow: close other GPU apps first.", "HintWarn"
        elif res == "4K UHD" and w > 4:
            txt, kind = "4K: 4-frame chunks recommended.", "HintWarn"
        if bench_model and w in (4, 8) and rating != "no":
            data = next(d for m, r_, _, d in guide.BENCH if m == bench_model and r_ == res)
            bench = data.get(w)
            n = core.expected_frames(job) if job.kind != "image" else 1
            if bench and n:
                total = guide.estimate(bench[0], n, w)[3]
                est = f"\u2248 {guide.fmt(total)} for {job.label.split('  [')[0]} ({n} fr)."
                txt = f"{txt}  {est}".strip()
        self._hint(self.rec_lab, txt, kind)

    @staticmethod
    def _hint(lab, text, kind):
        if kind == "HintErr" and text:
            text = "\u26A0  " + text
        lab.setText(text)
        lab.setObjectName(kind)
        lab.style().unpolish(lab)
        lab.style().polish(lab)
        lab.setVisible(bool(text))

    # --------------------------------------------------------------------- output
    def output_mode_changed(self, save=True):
        folder = self.save_seg.index == 1
        self.out_edit.setEnabled(folder)
        self.browse_btn.setEnabled(folder)
        if folder:
            txt = "Saves to the folder you choose."
        else:
            txt = (f"Saves to a '<name>{core.SOURCE_FOLDER_SUFFIX}' folder beside the source "
                   "file or EXR sequence folder.")
        self._hint(self.out_hint, txt, "HintMuted")
        if save:
            self.persist()

    def pick_output(self):
        d = QFileDialog.getExistingDirectory(self, "Choose output folder", self.out_edit.text())
        if d:
            self.out_edit.setText(d)
            self.out_edit.setCursorPosition(len(d))
            self.save_seg.set_index(1)
            self.output_mode_changed()

    def open_output(self):
        sel = self.selected_jobs()
        job = sel[0] if sel else None
        if self.save_seg.index == 1:
            chosen = self.out_edit.text().strip()
            d = Path(chosen) if chosen else None
        elif job is not None:
            d = job.out_dir or core.job_out_dir(job, "source", "")
            if not d.is_dir():
                d = d.parent
        else:
            d = None
        if d and Path(d).is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(d.resolve())))
        elif self.save_seg.index != 1:
            self.write_log("Select a job in the queue to open its output folder.")

    # --------------------------------------------------------------------- queue
    def job_meta(self, job):
        if not getattr(job, "probed", True):
            return "reading\u2026"
        if getattr(job, "unreadable", False):
            return "can't read this file"
        w, h = job.size or (0, 0)
        parts = []
        if w:
            rw, rh = render_size(job)
            parts.append(f"{w}\u00d7{h}" if (rw, rh) == (w, h) else f"{w}\u00d7{h} \u2192 {rw}\u00d7{rh}")
        if job.kind == "image":
            parts.append("still")
        else:
            parts.append(core.fps_label(job.fps) if job.fps else
                         f"{core.fps_label(self.seq_fps())}*")
            n = getattr(job, "nframes", None)
            if n:
                parts.append(f"{n} fr")
        focal = core.job_focal_mm(job)
        if focal:
            parts.append(f"{focal:g} mm")
        return " \u00b7 ".join(parts)

    def selected_jobs(self):
        rows = sorted(i.row() for i in self.qview.selectionModel().selectedRows())
        return [self.jobs[self.model.item(r).data(Qt.ItemDataRole.UserRole)] for r in rows]

    def _row_of(self, job):
        ji = self.jobs.index(job)
        for r in range(self.model.rowCount()):
            if self.model.item(r).data(Qt.ItemDataRole.UserRole) == ji:
                return r
        return -1

    def refresh_row(self, job):
        r = self._row_of(job)
        if r >= 0:
            idx = self.model.index(r, 0)
            self.qview.update(idx)

    def update_queue_count(self):
        n = self.model.rowCount()
        self.queue_count.setText(f"  {n}" if n else "")
        self.drop_hint.setVisible(n == 0)

    def set_thumb(self, job, rgb):
        job.thumb = W.np_to_qimage(pv.shrink(rgb, 160))
        self.refresh_row(job)

    def set_depth_thumb(self, job, colour):
        if getattr(job, "depth_thumb", None) is None:
            job.depth_thumb = W.np_to_qimage(pv.shrink(colour, 160))
            self.refresh_row(job)

    def poll_thumbs(self):
        try:
            while True:
                item = self.thumb_q.get_nowait()
                if item[0] == "thumb":
                    _, job, rgb = item
                    if getattr(job, "thumb", None) is None:
                        self.set_thumb(job, rgb)
                    continue
                job = item[1]  # probe finished: fps / size / frame count known
                self.refresh_row(job)
                if job.kind == "video" and (job.fps_note or "").startswith("variable"):
                    self.write_log(f"{job.label}: variable frame rate - average "
                                   f"{core.fps_label(job.fps)} fps is used for the MP4 preview.")
                if job in self.selected_jobs():
                    self.on_select()
                if self.preview.job is job and job.fps and job.kind == "exr":
                    self.preview.fps = job.fps
        except queue.Empty:
            pass

    def add_paths(self, paths):
        if self.source_frame is not None:
            paths = [self.source_frame]
            if not self.source_frame.is_file():
                self.banner.show_text(f"Precomp frame is unavailable: {self.source_frame}")
                self.render_btn.setEnabled(False)
                return
        videos, exrs, images, skipped = [], [], [], []
        own = 0
        for p in map(Path, paths):
            if not p.exists():
                continue
            items = sorted(p.iterdir()) if p.is_dir() else [p]
            for f in items:
                if not f.is_file():
                    continue
                if p.is_dir() and re.search(r"-depth(16|Z)?$", f.stem):
                    own += 1
                    continue
                ext = f.suffix.lower()
                if ext in core.VIDEO_EXTENSIONS:
                    videos.append(f)
                elif ext == seqio.EXR_EXT:
                    exrs.append(f)
                elif ext in core.IMAGE_EXTENSIONS:
                    images.append(f)
                elif not p.is_dir():
                    skipped.append(f.name)
        new = [core.Job("video", str(v).casefold(), v.stem, v.name, path=v) for v in videos]
        for s in seqio.find_sequences(exrs):
            new.append(core.Job("exr", s.key, s.stem, s.label, seq=s,
                                colourspace=self.settings["colourspace"]))
        new += [core.Job("image", str(f).casefold(), f.stem, f.name, path=f) for f in images]
        known = {j.key for j in self.jobs if j.status != "Removed"}
        added, first_row = 0, None
        for job in new:
            if job.key in known:
                continue
            known.add(job.key)
            job.nframes = len(job.seq.frames) if job.kind == "exr" else None
            job.thumb = job.depth_thumb = None
            job.pill = None
            if self.source_frame is not None:
                job.shot_camera = self.shot_camera
                job.focal_mm = self.shot_focal_mm
            job.probed = False  # fps / size / frame count arrive from the ThumbLoader thread
            self.jobs.append(job)
            it = QStandardItem()
            it.setData(len(self.jobs) - 1, Qt.ItemDataRole.UserRole)
            it.setEditable(False)
            self.model.appendRow(it)
            self.thumbs.inq.put(job)
            added += 1
            if first_row is None:
                first_row = self.model.rowCount() - 1
        for name in skipped:
            self.write_log(f"Skipped (not a video, EXR or image): {name}")
        if own:
            self.write_log(f"Ignored {own} existing depth output(s) in the folder.")
        if added:
            self.write_log(f"Added {added} job(s).")
            self.qview.selectionModel().clearSelection()
            self.qview.setCurrentIndex(self.model.index(first_row, 0))
            self.qview.scrollTo(self.model.index(first_row, 0))
        elif new:
            self.write_log("Already in the queue.")
        elif not skipped and not own:
            self.write_log("Nothing to add from: " + ", ".join(str(p) for p in paths)[:300])
        self.update_queue_count()

    def add_dialog(self):
        vids = " ".join(f"*{e}" for e in core.VIDEO_EXTENSIONS)
        common = ".jpg .jpeg .png .tif .tiff .webp .heic .heif .avif .bmp .tga .psd .jp2"
        imgs = " ".join(f"*{e}" for e in common.split() if e in core.IMAGE_EXTENSIONS)
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Add videos, EXR frames or images", "",
            f"Video, EXR or image ({vids} *.exr {imgs});;Video ({vids});;EXR (*.exr);;"
            f"Image ({imgs});;All files (*.*)")
        if paths:
            self.add_paths(paths)

    def add_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Add a folder of videos / EXR frames / images")
        if d:
            self.add_paths([d])

    def remove_selected(self):
        if self.worker:
            return
        rows = sorted((i.row() for i in self.qview.selectionModel().selectedRows()), reverse=True)
        if len(rows) > 1 and QMessageBox.question(
                self, "Depth Pro 2", f"Remove {len(rows)} jobs from the queue?\n"
                "(Files on disk are not touched.)") != QMessageBox.StandardButton.Yes:
            return
        for r in rows:
            job = self.jobs[self.model.item(r).data(Qt.ItemDataRole.UserRole)]
            job.status = "Removed"
            if self.preview.job is job:
                self.preview.clear()
            self.model.removeRow(r)
        self.update_queue_count()

    def requeue_selected(self):
        """Finished / failed / cancelled jobs back to Queued (lens and colourspace kept).
        A new render never overwrites: it writes _v2, _v3 ... outputs."""
        if self.worker:
            return
        for job in self.selected_jobs():
            if job.status in ("Done", "Failed", "Cancelled"):
                job.status, job.pill = "Queued", None
                self.refresh_row(job)
        self.load_lens_fields()

    def clear_finished(self):
        if self.worker:
            return
        for r in reversed(range(self.model.rowCount())):
            job = self.jobs[self.model.item(r).data(Qt.ItemDataRole.UserRole)]
            if job.status in ("Done", "Failed", "Cancelled"):
                job.status = "Removed"
                if self.preview.job is job:
                    self.preview.clear()
                self.model.removeRow(r)
        self.update_queue_count()

    def queue_menu(self, pos):
        m = QMenu(self)
        has = bool(self.selected_jobs())
        a = m.addAction("Open output folder", self.open_output)
        a.setEnabled(has)
        a = m.addAction("Re-queue (render again)", self.requeue_selected)
        a.setEnabled(not self.worker and any(j.status in ("Done", "Failed", "Cancelled")
                                             for j in self.selected_jobs()))
        m.addSeparator()
        a = m.addAction("Remove", self.remove_selected)
        a.setShortcut(QKeySequence.StandardKey.Delete)
        a.setEnabled(has and not self.worker)
        a = m.addAction("Clear finished", self.clear_finished)
        a.setEnabled(not self.worker)
        m.exec(self.qview.viewport().mapToGlobal(pos))

    def on_select(self, *_):
        sel = self.selected_jobs()
        self.load_lens_fields()
        self.update_recommendation()
        if not sel:
            return
        cur = self.qview.currentIndex()
        job = sel[0]
        if cur.isValid() and self.qview.selectionModel().isSelected(cur):
            job = self.jobs[self.model.itemFromIndex(cur).data(Qt.ItemDataRole.UserRole)]
        if getattr(job, "probed", True) and not getattr(job, "unreadable", False):
            self.preview.show_job(job)
        elif self.preview.job is not None:
            self.preview.clear()

    # --------------------------------------------------------------------- shot / lens
    def editable(self, job):
        """Queued and not part of the render in progress."""
        if job.status != "Queued":
            return False
        return not (self.worker and self.jobs.index(job) in self.running)

    def load_lens_fields(self):
        sel = self.selected_jobs()
        job = sel[0] if sel else None
        self._lens_loading = True
        try:
            for w in (self.focal_edit, self.back_edit, self.back_combo,
                      self.res_seg, self.res_edit):
                w.setEnabled(bool(sel) and all(
                    self.editable(j) and getattr(j, "probed", True) for j in sel))
            modes = {getattr(j, "res_mode", "auto") for j in sel}
            self.res_seg.set_index(RES_MODES.index(modes.pop()) if len(modes) == 1 else -1)
            longs = {getattr(j, "res_long", None) for j in sel if getattr(j, "res_mode", "") == "custom"}
            lv = longs.pop() if len(longs) == 1 else None
            self.res_edit.setText(str(lv) if lv else "")
            self.res_edit.setPlaceholderText("mixed" if len(longs) > 1 else "2048")
            set_invalid(self.res_edit, False)
            self.res_custom_row.setVisible(any(getattr(j, "res_mode", "") == "custom" for j in sel))

            def common(attr):
                vals = {getattr(j, attr) for j in sel}
                return (vals.pop(), False) if len(vals) == 1 else (None, len(vals) > 1)

            probed = [j for j in sel if getattr(j, "probed", True)]
            cameras = {core.job_camera(j).name for j in probed}
            self.camera_label.setText("Mixed" if len(cameras) > 1 else (next(iter(cameras), "") or "\u2014"))
            if len(probed) == 1:
                self.camera_label.setToolTip(core.job_camera(probed[0]).lens)
            else:
                self.camera_label.setToolTip("")

            focal, fm = common("focal_mm") if sel else (None, False)
            back, bm = common("filmback_mm") if sel else (None, False)
            file_focals = {core.job_focal_mm(j) for j in probed}
            file_backs = {core.job_filmback(j)[0] for j in probed}
            file_focal = next(iter(file_focals)) if len(file_focals) == 1 else None
            file_back = next(iter(file_backs)) if len(file_backs) == 1 else None
            self.focal_edit.setText(f"{focal:g}" if focal else "")
            self.focal_edit.setPlaceholderText("mixed" if fm or len(file_focals) > 1 else (
                f"{file_focal:g}" if file_focal else "auto"))
            self.back_edit.setText(f"{back:g}" if back else "")
            self.back_edit.setPlaceholderText("mixed" if bm or len(file_backs) > 1 else (
                f"{file_back:.2f}" if file_back else "\u2014"))
            self._sync_preset()
            spaces = {j.colourspace or "sRGB (encoded)" for j in sel}
            if len(spaces) == 1:
                self.set_colourspace(spaces.pop())
            self.cs_button.setEnabled(bool(sel) and all(
                self.editable(j) and getattr(j, "probed", True) for j in sel))
            if job is None:
                self.fps_lab.setText("\u2014")
                self.seqfps_row.setVisible(False)
            elif job.kind == "image":
                self.fps_lab.setText("single image")
                self.seqfps_row.setVisible(False)
            elif not getattr(job, "probed", True):
                self.fps_lab.setText("\u2026")
                self.seqfps_row.setVisible(False)
            elif job.fps:
                note = "VFR avg" if job.fps_note.startswith("variable") else (
                    "header" if job.kind == "exr" else "file")
                self.fps_lab.setText(f"{core.fps_label(job.fps)} \u00b7 {note}")
                self.seqfps_row.setVisible(False)
            else:
                self.fps_lab.setText(f"{core.fps_label(self.seq_fps())} \u00b7 setting")
                self.seqfps_row.setVisible(True)
            states = {j.status for j in sel if j.status != "Queued"}
            rendering = any(j.status == "Queued" and not self.editable(j) and
                            getattr(j, "pill", None) for j in sel)
            waiting = any(j.status == "Queued" and not self.editable(j) and
                          not getattr(j, "pill", None) for j in sel)
            tag = "rendering" if rendering else ("in this render" if waiting else (
                states.pop().lower() if len(states) == 1 else ("finished" if states else "")))
            self.shot_sec.sub.setText(
                "no job selected" if not sel else (
                    ("this job" if len(sel) == 1 else f"{len(sel)} jobs")
                    + (f"  \u00b7  {tag}" if tag else "")))
        finally:
            self._lens_loading = False
        self._lens_hint(job)
        self._res_hint()

    def _sync_preset(self):
        try:
            w = float(self.back_edit.text())
        except ValueError:
            w = None
        idx = 0
        if w:
            for i, (_, v) in enumerate(core.FILMBACK_PRESETS):
                if abs(v - w) < 0.005:
                    idx = i + 1
                    break
        self.back_combo.setCurrentIndex(idx)

    def _lens_hint(self, job):
        if job is None:
            self._hint(self.lens_hint, "Select a job. Leave the lens blank and Depth Pro 2 "
                                       "estimates it.", "HintMuted")
            return
        if not getattr(job, "probed", True):
            self._hint(self.lens_hint, "Reading the file\u2026", "HintMuted")
            return
        if getattr(job, "unreadable", False):
            cam = core.job_camera(job)
            detail = "This file can't be decoded and will be skipped."
            if job.path and job.path.suffix.lower() == ".mxf" and cam.notes:
                detail = cam.notes[-1].split("\n", 1)[0]
            self._hint(self.lens_hint, detail, "HintErr")
            return
        sel = self.selected_jobs()
        if len(sel) > 1:
            lenses = {(core.job_focal_mm(j), core.job_filmback(j)[0])
                      for j in sel if getattr(j, "probed", True)}
            if not lenses:
                return
            missing = [j for j in sel if j.focal_mm and not core.job_filmback(j)[0]]
            if missing:
                verb = "has" if len(missing) == 1 else "have"
                self._hint(self.lens_hint, f"{len(missing)} of {len(sel)} jobs {verb} a focal "
                                           "length but no filmback.", "HintErr")
            elif len(lenses) > 1:
                self._hint(self.lens_hint, f"Mixed lens settings ({len(sel)} jobs). An edit "
                                           "applies to all selected; the other field is kept.",
                           "HintMuted")
            else:
                f, _ = lenses.pop()
                self._hint(self.lens_hint, (f"All {len(sel)} jobs: {f:g} mm lens." if f else
                                            f"All {len(sel)} jobs: focal estimated by Depth Pro 2."),
                           "HintMuted")
            return
        back, src = core.job_filmback(job)
        w, _ = render_size(job)
        if job.focal_mm and not back:
            self._hint(self.lens_hint, "Needs a filmback width to use the focal length.",
                       "HintErr")
        elif core.job_focal_mm(job) and back:
            f_px = job_f_px_render(job)
            if not f_px or not w:
                self._hint(self.lens_hint, "Can't read this file's size.", "HintErr")
                return
            hfov = 2 * math.degrees(math.atan(w / (2 * f_px)))
            source = "" if job.focal_mm else "Focal length from file metadata. "
            self._hint(self.lens_hint, source + f"Model uses {f_px:.0f} px at {w} px wide \u00b7 "
                                       f"{hfov:.1f}\u00b0 H"
                       + ("" if job.filmback_mm else f"\nFilmback {src}."), "HintOk")
        elif core.job_focal_mm(job):
            self._hint(self.lens_hint, "Focal length read from the file. Add a filmback width to "
                                       "use it for depth estimation.", "HintMuted")
        elif back and not job.filmback_mm:
            self._hint(self.lens_hint, f"Focal estimated by Depth Pro 2. Filmback {back:.2f} mm "
                                       f"{src}.", "HintMuted")
        else:
            self._hint(self.lens_hint, "Focal estimated by Depth Pro 2.", "HintMuted")

    def lens_edited(self, field):
        """Apply the edited field ('focal' or 'back') to the selected editable jobs; the other
        field is left as it is on each job (multi-select keeps per-job values)."""
        if self._lens_loading:
            return

        def parse(edit):
            t = edit.text().strip().lower().replace("mm", "").strip()
            if not t:
                return None, True
            try:
                v = float(t)
                return (v, True) if 0.5 <= v <= 2000 else (None, False)
            except ValueError:
                return None, False

        edit = self.focal_edit if field == "focal" else self.back_edit
        value, ok = parse(edit)
        set_invalid(edit, not ok)
        if not ok:
            self._hint(self.lens_hint, "Enter a number in mm, e.g. 35 or 24.89.", "HintErr")
            return
        if field == "back":
            self._sync_preset()
        jobs = [j for j in self.selected_jobs() if self.editable(j)]
        for job in jobs:
            if field == "focal":
                job.focal_mm = value
            else:
                job.filmback_mm = value
            self.refresh_row(job)
        self._lens_hint(jobs[0] if jobs else None)
        if self.preview.job in jobs:
            self.preview._show_depth()
            self.preview._refresh_marks()
            self.preview.schedule_plan()

    def res_edited(self, field, i=None):
        """Render size: apply the edited field to the selected editable jobs only."""
        if self._lens_loading:
            return
        jobs = [j for j in self.selected_jobs() if self.editable(j)]
        if field == "mode":
            mode = RES_MODES[i]
            for j in jobs:
                j.res_mode = mode
                if mode == "custom" and not getattr(j, "res_long", None):
                    try:
                        j.res_long = int(self.res_edit.text() or 2048)
                    except ValueError:
                        j.res_long = 2048
            self.res_custom_row.setVisible(mode == "custom")
            if mode == "custom" and not self.res_edit.text():
                self.res_edit.setText(str(getattr(jobs[0], "res_long", 2048)) if jobs else "2048")
        else:
            t = self.res_edit.text().strip().lower().replace("px", "").strip()
            try:
                v = int(float(t))
                ok = 64 <= v <= 16384
            except ValueError:
                v, ok = None, False
            set_invalid(self.res_edit, not ok)
            if not ok:
                self._hint(self.res_hint, "Enter a long edge in pixels, e.g. 2048.", "HintErr")
                return
            for j in jobs:
                j.res_long = v
        for j in jobs:
            self.refresh_row(j)
        self._res_hint()
        if jobs:
            self._lens_hint(jobs[0])
        self.update_recommendation()
        self.update_checks()

    def _bench_fps(self, width, chunk=4):
        code = MODEL_CODES[max(0, self.model_seg.index)]
        model = code if code in ("H+", "L") else None
        if not model:
            return None
        res = "HD / 2K" if width <= 2200 else ("1440p" if width <= 2700 else "4K UHD")
        data = next((d for m, r_, _, d in guide.BENCH if m == model and r_ == res), {})
        b = data.get(chunk)
        return b[0] if b else None

    def _res_hint(self):
        sel = self.selected_jobs()
        if not sel or not all(getattr(j, "probed", True) for j in sel):
            self._hint(self.res_hint, "", "HintMuted")
            return
        if len(sel) > 1:
            sizes = {(j.size, render_size(j)) for j in sel}
            if len(sizes) == 1:
                (w, h), (rw, rh) = sizes.pop()
                txt = (f"All {len(sel)} jobs render at {rw}\u00d7{rh}." if (rw, rh) != (w, h)
                       else f"All {len(sel)} jobs render at full size.")
            else:
                n = sum(1 for j in sel if render_size(j) != tuple(j.size or (0, 0)))
                txt = f"{n} of {len(sel)} jobs downscaled. An edit applies to all selected."
            self._hint(self.res_hint, txt, "HintMuted")
            return
        job = sel[0]
        w, h = job.size or (0, 0)
        if not w:
            self._hint(self.res_hint, "", "HintMuted")
            return
        rw, rh = render_size(job)
        if getattr(job, "res_mode", "auto") == "auto":
            txt = f"Auto renders at {rw}\u00d7{rh}."
            if (rw, rh) != (w, h):
                txt = f"Auto scales {w}\u00d7{h} to {rw}\u00d7{rh}. Outputs are at this size."
            self._hint(self.res_hint, txt, "HintOk" if (rw, rh) != (w, h) else "HintMuted")
            return
        f_full, f_small = self._bench_fps(w), self._bench_fps(rw)
        code = MODEL_CODES[max(0, self.model_seg.index)]
        if (rw, rh) == (w, h):
            txt = f"Renders at full size, {w}\u00d7{h}."
            if getattr(job, "res_mode", "") == "custom":
                txt += " (The long edge isn't smaller than the source; it never upscales.)"
            elif w > 2700 and job.kind == "image":
                txt += " Half has 4\u00d7 fewer pixels (a still renders about 2\u00d7 faster)."
            elif w > 2700:
                half = self._bench_fps(_even(w / 2))
                txt += (f" Half would be about {half / f_full:.0f}\u00d7 faster with {code} "
                        "(render guide)." if (half and f_full) else
                        " Half has 4\u00d7 fewer pixels and renders much faster.")
            self._hint(self.res_hint, txt, "HintMuted")
            return
        txt = (f"Renders at {rw}\u00d7{rh} from {w}\u00d7{h} ({w * h / (rw * rh):.1f}\u00d7 fewer "
               "pixels")
        if job.kind == "image":
            txt += ", a still renders about 2\u00d7 faster"
        elif f_full and f_small and f_small > f_full:
            txt += f", about {f_small / f_full:.0f}\u00d7 faster with {code}"
        txt += "). Outputs are at this size; softer depth edges."
        self._hint(self.res_hint, txt, "HintOk")

    def filmback_preset_chosen(self, i):
        self.back_edit.setText("" if i == 0 else f"{core.FILMBACK_PRESETS[i - 1][1]:g}")
        self.lens_edited("back")

    def _build_colourspace_picker(self):
        button = QPushButton()
        button.setObjectName("ColourspacePicker")
        button.setFixedWidth(178)
        button.setAccessibleName("Colourspace")
        menu = QMenu(button)
        button.setMenu(menu)
        self.cs_group = QActionGroup(button)
        self.cs_group.triggered.connect(self.apply_colourspace)
        self.cs_actions = {}

        config = seqio.colour_config()
        separator = config.getFamilySeparator() or "/"
        entries = []
        for name in seqio.colourspaces():
            space = config.getColorSpace(name)
            family = space.getFamily()
            parts = tuple(part.strip() for part in family.split(separator) if part.strip())
            if not parts:
                parts = ("Data",) if space.isData() else ("Other",)
            entries.append((parts, name))

        menus = {(): menu}
        for family, name in sorted(entries, key=lambda entry: tuple(p.casefold() for p in entry[0])):
            for depth, part in enumerate(family, start=1):
                path = family[:depth]
                if path not in menus:
                    menus[path] = menus[path[:-1]].addMenu(part.replace("&", "&&"))
            action = menus[family].addAction(name.replace("&", "&&"))
            action.setCheckable(True)
            action.setData(name)
            self.cs_group.addAction(action)
            self.cs_actions[name] = action
        return button

    def set_colourspace(self, name):
        if name not in self.cs_actions:
            name = seqio.resolve_colourspace(name)
        self.colourspace = name
        self.cs_actions[name].setChecked(True)
        text = self.cs_button.fontMetrics().elidedText(name, Qt.TextElideMode.ElideRight, self.cs_button.width() - 30)
        self.cs_button.setText(text.replace("&", "&&"))
        self.cs_button.setToolTip(name)

    def apply_colourspace(self, action):
        cs = action.data()
        self.set_colourspace(cs)
        for job in self.selected_jobs():
            if self.editable(job) and getattr(job, "probed", True):
                if job.kind == "exr":
                    self.settings["colourspace"] = cs
                job.colourspace = cs
                self.preview.refresh_job(job)
                self.refresh_row(job)
        self.persist()

    def seq_fps_edited(self, _):
        try:
            seqio.parse_fps(self.seqfps_edit.text())
            set_invalid(self.seqfps_edit, False)
        except ValueError:
            set_invalid(self.seqfps_edit, True)
            return
        self.persist()
        self.qview.viewport().update()
        sel = self.selected_jobs()
        if sel and not sel[0].fps and sel[0].kind == "exr":
            self.fps_lab.setText(f"{core.fps_label(self.seq_fps())} \u00b7 setting")

    # --------------------------------------------------------------------- GPU meter
    def refresh_gpu(self):
        def query():
            try:
                out = subprocess.run(
                    ["nvidia-smi", "--query-gpu=name,memory.used,memory.total",
                     "--format=csv,noheader,nounits"], capture_output=True, text=True,
                    timeout=4, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                name, used, total = [x.strip() for x in out.stdout.splitlines()[0].split(",")]
                self._gpu = (name.replace("NVIDIA GeForce ", ""), float(used) / 1024,
                             float(total) / 1024)
            except Exception:
                self._gpu = None
        threading.Thread(target=query, daemon=True).start()
        if self._gpu:
            name, used, total = self._gpu
            self.gpu_lab.setText(name)
            self.gpu_bar.set_fraction(used / total)
            self.gpu_mem.setText(f"{used:.1f} / {total:.0f} GB")
            self.gpu_bar.setToolTip("GPU memory in use by all apps")
        self.update_checks()

    def update_checks(self):
        """Three pre-render checks (Eva themes): GPU memory, output folder, lens. Advisory only."""
        if not hasattr(self, "lamps") or not T.flat():
            return
        queued = [j for j in self.jobs if j.status == "Queued"]
        # 1 GPU memory
        g = ("ok", "GPU memory: no reading yet")
        if self._gpu:
            _, used, total = self._gpu
            free = total - used
            big = [j for j in queued if render_size(j)[0] >= 3000]
            win = self.chunk_values()[0]
            if free < 6:
                g = ("fail", f"GPU memory: only {free:.1f} GB free; close other GPU apps")
            elif big and win > 4:
                g = ("warn", f"GPU memory: {free:.1f} GB free; 4K with {win}-frame chunks may run out, "
                             "4-frame chunks recommended")
            else:
                g = ("ok", f"GPU memory: {free:.1f} GB free")
        # 2 output folder
        o = ("ok", "Output folder writable")
        if self.save_seg.index == 1:
            d = Path(self.out_edit.text().strip()) if self.out_edit.text().strip() else None
            probe = d
            while probe is not None and not probe.exists() and probe.parent != probe:
                probe = probe.parent
            if d is None:
                o = ("fail", "Output folder: none chosen")
            elif probe is None or not os.access(probe, os.W_OK):
                o = ("fail", f"Output folder not writable: {d}")
        else:
            bad = []
            for j in queued:
                try:
                    output = core.job_out_dir(j, "source", "")
                    folder = output if output.exists() else output.parent
                    if not folder.is_dir() or not os.access(folder, os.W_OK):
                        bad.append(j.label)
                except Exception:
                    pass
            if bad:
                o = ("fail", f"Can't write next to {len(bad)} source(s): {bad[0]}")
        # 3 lens / files
        l = ("ok", "Lens settings complete")
        no_back = [j for j in queued if j.focal_mm and not core.job_filmback(j)[0]]
        unread = [j for j in queued if getattr(j, "unreadable", False)]
        if no_back:
            l = ("fail", f"{len(no_back)} job(s) have a focal length but no filmback")
        elif unread:
            l = ("warn", f"{len(unread)} unreadable file(s) will be skipped")
        self.lamps.set_states([g, o, l])

    def tick_seven_seg(self):
        if not hasattr(self, "seg7"):
            return
        if self._eta_end is None or not self.worker:
            busy = bool(self.worker)
            self.seg7.set_text("--:--.--", (T.FAINT if T.STYLE == "eva" else T.LAVENDER) if not busy else None,
                               "TIME\nLEFT" if busy else "IDLE\n")
            return
        now = time.time()
        target = max(0.0, self._eta_end - now)
        shown, last = getattr(self, "_eta_shown", None), getattr(self, "_eta_t", now)
        dt = max(0.0, now - last)
        if shown is None:
            shown = target
        else:
            natural = shown - dt
            if target > natural and target <= natural * 1.10 + 1.0:
                shown = natural  # ignore small upward wobbles: keep counting down
            else:  # ease toward the new estimate (time constant ~1.5 s)
                shown = natural + (target - natural) * min(1.0, dt / 1.5)
        self._eta_shown, self._eta_t = max(0.0, shown), now
        left = self._eta_shown
        m, sec = divmod(left, 60)
        if m >= 100:
            h, m = divmod(int(m), 60)
            txt = f"{h:d}:{m:02d}:{int(sec):02d}"
        else:
            txt = f"{int(m):02d}:{int(sec):02d}.{int((sec % 1) * 100):02d}"
        self.seg7.set_text(txt, T.WARN if left < 60 else None, "TIME\nLEFT")

    # --------------------------------------------------------------------- render
    def start(self):
        if self.worker:
            return
        out = self.out_edit.text().strip()
        mode = OUTPUT_MODES[max(0, self.save_seg.index)]
        if mode == "folder" and not out:
            QMessageBox.warning(self, "Depth Pro 2", "Choose an output folder first.")
            return
        window, overlap = self.chunk_values()
        if overlap >= window:
            QMessageBox.warning(self, "Depth Pro 2", "Overlap must be smaller than the chunk size.")
            return
        seq_fps = self.seq_fps()
        bad = [j for j in self.jobs if j.status == "Queued" and getattr(j, "unreadable", False)]
        for j in bad:
            self.write_log(f"Skipped (can't read the file): {j.label}")
        queued = [j for j in self.jobs if j.status == "Queued" and j not in bad]
        if any(getattr(j, "res_mode", "auto") == "auto" and not getattr(j, "probed", True)
               for j in queued):
            QMessageBox.information(self, "Depth Pro 2", "Wait for the queued files to finish reading.")
            return
        no_back = [j.label for j in queued if j.focal_mm and not core.job_filmback(j)[0]]
        if no_back:
            QMessageBox.warning(
                self, "Depth Pro 2", "A focal length in mm needs a filmback width:\n\n"
                + "\n".join(no_back[:8]) + "\n\nPick a filmback for these jobs, or clear the "
                "focal length to let Depth Pro 2 estimate it.")
            return
        for j in queued:
            j.f_px_run = job_f_px_render(j)
            j.render_size_run = render_size(j)
        outputs = core.Outputs(self.t_mp4.isChecked(), self.t_png.isChecked(),
                               self.t_exr.isChecked(), seq_fps)
        if not (outputs.mp4 or outputs.png16 or outputs.exr):
            QMessageBox.warning(self, "Depth Pro 2", "Turn on at least one output.")
            return
        self.running = [i for i, j in enumerate(self.jobs) if j.status == "Queued" and j not in bad]
        if not self.running:
            QMessageBox.information(self, "Depth Pro 2", "Nothing queued. Drop some files first.")
            return
        preset = core.MODELS[model_key_for(MODEL_CODES[self.model_seg.index])]
        paths = ensure_models((preset, "depthpro2-fov"), self)
        if paths is None:
            return
        self.persist()
        self.cancel.clear()
        self.render_btn.setEnabled(False)
        self.cancel_btn.setEnabled(True)
        self.worker = QtWorker([self.jobs[i] for i in self.running], mode, out,
                                  preset,
                                  window, overlap, None, outputs, self.events, self.cancel)
        self.worker.model_paths = paths
        self.preview.set_paused(True)
        self.run = {"t0": time.time(), "totals": None, "job": None, "done_jobs": 0}
        self.prog_left.setText("Loading model\u2026")
        self.prog_right.setText("")
        self.file_bar.busy(True)
        self.all_bar.set_fraction(0)
        self.queue_lab.setText(f"Job 1 / {len(self.running)}")
        self.worker.start()
        self.est_timer.start()
        self._eta_end = None
        self._eta_shown = None
        self.speed.clear()
        if T.flat():
            self.update_checks()
            fails = [t for s, t in self.lamps.states if s == "fail"]
            if fails:
                self.banner.show_text("  \u00b7  ".join(fails))
            self.seg_timer.start()
        if bad:
            self.banner.show_text(f"{len(bad)} unreadable file(s) skipped: "
                                  + ", ".join(j.label for j in bad[:3]))

    def do_cancel(self):
        self.cancel.set()
        self.cancel_btn.setEnabled(False)
        self.prog_left.setText("Cancelling\u2026")

    def _rate(self):
        r = self.run.get("job") or {}
        if r.get("t_first") is None or r.get("n", 0) <= r.get("n_first", 0):
            return None
        dt = r["t_last"] - r["t_first"]
        return (r["n"] - r["n_first"]) / dt if dt > 0 else None

    def tick_estimates_once(self):
        if not self.run or self.run.get("job") is None:
            return
        now = time.time()
        r = self.run["job"]
        totals = self.run.get("totals") or []
        n, total = r.get("n", 0), r.get("total", 0)
        rate = self._rate()
        left = None
        if rate and total > n:
            left = max(0.0, (total - n) / rate - (now - r["t_last"]))
        job = self.jobs[self.running[r["index"]]]
        parts = [job.label.split("  [")[0], f"{n} / {total} fr" if total else f"{n} fr"]
        if rate:
            parts.append(f"{rate:.2f} fps")
        parts.append(f"elapsed {core.fmt_time(now - r['t0'])}")
        if n == 0:
            parts.append("first chunk + focal length\u2026")
        self.prog_left.setText("  \u00b7  ".join(parts))
        self.prog_right.setText(f"{core.fmt_time(left)} left" if left is not None else "")
        j = r["index"]

        def mp(k):
            try:
                w, h = render_size(self.jobs[self.running[k]])
                return max(0.05, w * h / 1e6)
            except Exception:
                return 1.0
        later = sum(t * mp(j + 1 + k) / mp(j) for k, t in enumerate(totals[j + 1:])) if totals else 0
        q = f"Job {j + 1} / {len(self.running)}"
        # past the first bursts: >= 2 s and >= 2 chunks of progress after the first update
        # only trust the rate once two successive measurements agree within 25 %
        # (the first chunk arrives as a burst and gives a wildly low or high rate)
        rates = r.setdefault("rates", [])
        if rate and (not rates or abs(rate - rates[-1]) > 1e-9):
            rates.append(rate)
        steady = len(rates) >= 2 and abs(rates[-1] - rates[-2]) <= 0.25 * max(rates[-1], rates[-2])
        if steady:
            r["steady"] = True
        steady = steady or r.get("steady", False)
        if rate and totals:
            q += f"  \u00b7  queue {core.fmt_time((left or 0.0) + later / rate)} left"
            if steady:
                self._eta_end = now + (left or 0.0) + later / rate
        elif left is not None and steady:
            self._eta_end = now + left
        if rate:
            self.speed.add(rate)
        self.queue_lab.setText(q)

    def _set_pill(self, j, text):
        job = self.jobs[self.running[j]]
        if text in ("Done", "Failed", "Cancelled"):
            job.status = text
            job.pill = None
        else:
            job.pill = text
        self.refresh_row(job)

    def poll_events(self):
        try:
            while True:
                ev = self.events.get_nowait()
                kind = ev[0]
                if kind == "log":
                    self.write_log(ev[1])
                    if ev[1].startswith(("ERROR", "FATAL")) and not self.act_log.isChecked():
                        self.act_log.setChecked(True)
                elif kind == "status":
                    self.prog_left.setText(ev[1])
                elif kind == "totals":
                    self.run["totals"] = ev[1]
                elif kind == "job_start":
                    j = ev[1]
                    self._set_pill(j, "0%")
                    totals = self.run.get("totals") or []
                    self.run["job"] = {"index": j, "t0": time.time(), "n": 0,
                                       "total": totals[j] if j < len(totals) else 0,
                                       "t_first": None}
                    self.file_bar.busy(True)
                    self.tick_estimates_once()
                elif kind == "progress":
                    j, n, total, t = ev[1:]
                    r = self.run.get("job")
                    if r is not None:
                        if r["t_first"] is None:
                            r["t_first"], r["n_first"] = t, n
                        elif t - r["t_first"] < 0.5 and r["n_first"] == r["n"]:
                            r["t_first"], r["n_first"] = t, n
                        if n != r.get("n"):
                            r["updates"] = r.get("updates", 0) + 1
                        r["n"], r["t_last"] = n, t
                        r["total"] = max(total or 0, n) if total else 0
                    self.file_bar.set_fraction(n / max(1, total or n))
                    self._set_pill(j, f"{min(100, 100 * n / total):.0f}%" if total else f"{n} fr")
                    self.tick_estimates_once()
                elif kind == "job_done":
                    j, result = ev[1:]
                    self.file_bar.set_fraction(0)
                    self._set_pill(j, result)
                    if result in ("Done", "Failed"):
                        self.run["done_jobs"] = self.run.get("done_jobs", 0) + 1
                    self.all_bar.set_fraction(self.run["done_jobs"] / max(1, len(self.running)))
                elif kind == "finished":
                    total_time = core.fmt_time(time.time() - self.run.get("t0", time.time()))
                    self.write_log(f"{ev[1]}  Total time {total_time}.")
                    self.prog_left.setText(f"{ev[1]}  Total time {total_time}.")
                    self.prog_right.setText("")
                    self.queue_lab.setText("")
                    self.file_bar.set_fraction(0)
                    if ev[1] != "All done.":
                        self.all_bar.set_fraction(0)
                    self.est_timer.stop()
                    self.seg_timer.stop()
                    self._eta_end = None
                    ran = [self.jobs[i] for i in self.running if i < len(self.jobs)]
                    failed = [j for j in ran if j.status == "Failed"]
                    if failed:
                        self.banner.show_text(f"Render failed for {len(failed)} job(s): "
                                              + ", ".join(j.label for j in failed[:3])
                                              + "  \u00b7  see the log")
                    if T.flat() and self.ui["title_card"]:
                        big = ("RENDER\nCOMPLETE" if ev[1] == "All done." and not failed else
                               ("RENDER\nABORTED" if self.cancel.is_set() else "RENDER\nFAILED"))
                        n_done = sum(1 for j in ran if j.status == "Done")
                        self.card.show_card(f"QUEUE / {len(ran)} JOB{'S' if len(ran) != 1 else ''}", big,
                                            f"{n_done} DONE. {total_time.upper()}.")
                    self.run = {}
                    self.worker = None
                    if self.source_frame is not None:
                        self.requeue_selected()
                    self.preview.set_paused(False)
                    self.render_btn.setEnabled(True)
                    self.cancel_btn.setEnabled(False)
                    self.load_lens_fields()
                    self.tick_seven_seg()
                    self.update_checks()
        except queue.Empty:
            pass

    # --------------------------------------------------------------------- input
    def eventFilter(self, obj, e):
        if e.type() == QEvent.Type.KeyPress and self.isActiveWindow():
            fw = QApplication.focusWidget()
            k, mods = e.key(), e.modifiers()
            if k == Qt.Key.Key_R and mods & Qt.KeyboardModifier.ControlModifier:
                self.start()
                return True
            if isinstance(fw, (QLineEdit, QAbstractSpinBox, QPlainTextEdit, QComboBox,
                               W.Segmented)):
                return False
            if self.pages.currentIndex() != 0:
                return False
            step = 10 if mods & Qt.KeyboardModifier.ShiftModifier else 1
            if k == Qt.Key.Key_Space:
                self.preview.toggle_play()
            elif k == Qt.Key.Key_Left:
                self.preview.stop_play()
                self.preview.step(-step)
            elif k == Qt.Key.Key_Right:
                self.preview.stop_play()
                self.preview.step(step)
            elif k == Qt.Key.Key_Home:
                self.preview.stop_play()
                self.preview.step("home")
            elif k == Qt.Key.Key_End:
                self.preview.stop_play()
                self.preview.step("end")
            elif k == Qt.Key.Key_D and not mods:
                self.preview.depth_now()
            elif k == Qt.Key.Key_F and not mods:
                self.toggle_focus()
            elif k == Qt.Key.Key_Delete and self.source_frame is None and self.selected_jobs():
                self.remove_selected()
            else:
                return False
            return True
        return False

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "card") and self.card.isVisible():
            self.card.setGeometry(self.centralWidget().rect())

    @staticmethod
    def _drop_paths(md):
        out = []
        for u in md.urls():
            p = u.toLocalFile() if u.isLocalFile() else ""
            if not p and u.scheme() == "file":  # UNC / network paths: file://server/share/...
                p = "//" + u.host() + u.path() if u.host() else u.path()
            if p:
                out.append(p)
        return out

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
            if self.card.isVisible():  # a drag dismisses the finish card at once
                self.card.setVisible(False)
        else:
            e.ignore()

    def dragMoveEvent(self, e):
        # accept every move explicitly: an ignored move makes Windows refuse the drop
        if e.mimeData().hasUrls():
            e.setDropAction(Qt.DropAction.CopyAction)
            e.accept()
        else:
            e.ignore()

    def dropEvent(self, e):
        paths = self._drop_paths(e.mimeData())
        if not paths:
            self.write_log("Drop ignored: no files in it.")
            return
        e.setDropAction(Qt.DropAction.CopyAction)
        e.accept()
        try:
            self.tab_seg.set_index(0, emit=True)
            self.add_paths(paths)
        except Exception as exc:  # never fail silently
            self.report_error("Couldn't add the dropped file(s)", exc)

    def report_error(self, what, exc):
        import traceback
        self.write_log(f"ERROR: {what}: {exc}\n{traceback.format_exc()}")
        if not self.act_log.isChecked():
            self.act_log.setChecked(True)
        self.banner.show_text(f"{what}: {exc}  \u00b7  details in the log")

    def closeEvent(self, e):
        if self.worker and QMessageBox.question(
                self, "Depth Pro 2", "A render is running. Quit anyway?") != QMessageBox.StandardButton.Yes:
            e.ignore()
            return
        self.persist()
        self.cancel.set()
        e.accept()


def _install_excepthook(win):
    def hook(etype, value, tb):
        import traceback
        text = "".join(traceback.format_exception(etype, value, tb))
        try:
            (APP_DIR / "dp2_errors.log").open("a", encoding="utf-8").write(
                time.strftime("%Y-%m-%d %H:%M:%S ") + text + "\n")
        except OSError:
            pass
        try:
            win.write_log("ERROR (unexpected): " + text)
            if not win.act_log.isChecked():
                win.act_log.setChecked(True)
        except Exception:
            pass
    sys.excepthook = hook


def main(prepare_app=None, *, source_frame=None, camera_name="", focal_mm=None):
    if sys.platform == "win32":
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Chief.DepthPro2")
        except Exception:
            pass
    app = QApplication(sys.argv)
    from input_behaviour import install_input_wheel_guard
    install_input_wheel_guard(app)
    if prepare_app is not None and not prepare_app(app):
        return
    app.setApplicationName("Depth Pro 2")
    app.setWindowIcon(QIcon(str(APP_DIR / "DepthPro2.ico")))
    app.setStyle("Fusion")
    app.setPalette(T.palette())
    app.setFont(T.ui_font(9))
    app.setStyleSheet(T.stylesheet())
    win = MainWindow(source_frame, camera_name, focal_mm)
    _install_excepthook(win)
    if source_frame:
        screen = win.screen().availableGeometry()
        win.resize(min(1150, screen.width()), min(800, screen.height()))
    else:
        win.resize(1680, 1000)
    win.show()
    if source_frame is not None:
        QTimer.singleShot(0, lambda: win.add_paths([source_frame]))
    elif len(sys.argv) > 1:
        QTimer.singleShot(200, lambda: win.add_paths(sys.argv[1:]))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
