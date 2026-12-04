"""Depth Pro 2 Qt widgets: glass buttons, segmented controls, toggles, sections, progress bars,
the timeline and the image viewer (design brief sections 1, 3 and 4)."""

from __future__ import annotations

import math
from typing import Callable

import numpy as np
from PyQt6.QtCore import QPointF, QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtCore import QEasingCurve, QPropertyAnimation
from PyQt6.QtGui import (QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QPolygonF)
from PyQt6.QtWidgets import (QAbstractButton, QGraphicsOpacityEffect, QHBoxLayout, QLabel,
                               QSizePolicy, QVBoxLayout, QWidget)
import random
from pathlib import Path

import qt_theme as T

# Set by the app ("Reduce transparency"): glass buttons draw solid instead.
GLASS = {"reduce": False}


def rgba(hex_or_rgb, a):
    c = QColor(hex_or_rgb)
    c.setAlphaF(a)
    return c


def chamfer_path(r: QRectF, c=6.0, slant=0.0) -> QPainterPath:
    """Hard-edged EVA shape: top-right corner cut at 45 deg; slant>0 slopes the right edge."""
    path = QPainterPath()
    if slant:
        path.moveTo(r.left(), r.top())
        path.lineTo(r.right(), r.top())
        path.lineTo(r.right() - slant, r.bottom())
        path.lineTo(r.left(), r.bottom())
    else:
        c = min(c, r.height() / 2)
        path.moveTo(r.left(), r.top())
        path.lineTo(r.right() - c, r.top())
        path.lineTo(r.right(), r.top() + c)
        path.lineTo(r.right(), r.bottom())
        path.lineTo(r.left(), r.bottom())
    path.closeSubpath()
    return path


def theme_path(r: QRectF, graphite_radius: float, slant=0.0) -> QPainterPath:
    if T.STYLE == "eva":
        return chamfer_path(r, 5.0, slant)
    path = QPainterPath()
    rad = graphite_radius if T.STYLE == "graphite" else min(3.0, graphite_radius)
    path.addRoundedRect(r, rad, rad)
    return path


def np_to_qimage(arr: np.ndarray) -> QImage:
    arr = np.ascontiguousarray(arr)
    h, w = arr.shape[:2]
    return QImage(arr.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()


def luminance_samples(pm: QPixmap, n=6) -> list[list[float]]:
    """n x n grid of linear-light luminance (0-1) samples of a pixmap."""
    img = pm.toImage().scaled(n, n, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    out = []
    for y in range(img.height()):
        row = []
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            lin = [((v / 255) / 12.92 if v <= 10 else (((v / 255) + 0.055) / 1.055) ** 2.4)
                   for v in (c.red(), c.green(), c.blue())]
            row.append(0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2])
        out.append(row)
    return out


def mean_luminance(pm: QPixmap) -> float:
    s = luminance_samples(pm)
    return sum(map(sum, s)) / max(1, sum(map(len, s)))


def glass_mode(pm: QPixmap):
    """('light', 0) or ('dark', scrim alpha) so that the label keeps >= 4.5:1 against the
    WORST part of the backdrop under the text (centre band), not just the average."""
    s = luminance_samples(pm)
    band = [v for row in s[2:4] for v in row[1:5]]
    mean = sum(band) / len(band)
    # light frost: bg = 0.82 L + 0.18 vs dark text (L 0.006) needs bg >= 0.202 -> L >= 0.027
    if mean > 0.2 and min(band) >= 0.03:
        return "light", 0.0
    # dark scrim sized on the brightest sample: bg <= ~0.15 vs light text (0.82) -> >= 4.5:1
    target = 0.09
    hi = max(band)
    return "dark", max(0.22, 0.0 if hi <= target else min(0.92, 1 - target / hi))


def blur_pixmap(pm: QPixmap, factor=10) -> QPixmap:
    """Cheap, good-looking blur: shrink then smooth-scale back up (twice)."""
    if pm.isNull():
        return pm
    w, h = pm.width(), pm.height()
    small = pm.scaled(max(1, w // factor), max(1, h // factor), Qt.AspectRatioMode.IgnoreAspectRatio,
                      Qt.TransformationMode.SmoothTransformation)
    small = small.scaled(max(1, w // (factor // 2)), max(1, h // (factor // 2)),
                         Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    out = small.scaled(w, h, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    out.setDevicePixelRatio(pm.devicePixelRatio())
    return out


class ElidedLabel(QLabel):
    """Label that shows '...' instead of a clipped fragment when it doesn't fit."""

    def __init__(self, text="", name=None):
        super().__init__()
        self._full = text
        if name:
            self.setObjectName(name)
        self.setMinimumWidth(0)

    def setText(self, text):
        self._full = text
        self.setToolTip(text)
        self._apply()

    def text(self):
        return self._full

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._apply()

    def _apply(self):
        fm = self.fontMetrics()
        el = fm.elidedText(self._full, Qt.TextElideMode.ElideRight, max(0, self.width() - 2))
        if el in ("", "\u2026") or fm.horizontalAdvance(el) < fm.horizontalAdvance("\u2026abcd"):
            el = ""  # too narrow: hide rather than show a fragment
        QLabel.setText(self, el)


# ------------------------------------------------------------------------------- glass button
class GlassButton(QAbstractButton):
    """iOS-style glass button: translucent fill, blurred backdrop (when the parent offers one),
    bright top edge, soft shadow. Variants: 'clear', 'tint' (DP2 accent), 'light' (frosted)."""

    def __init__(self, text="", parent=None, variant="clear", pad=(12, 5), radius=None,
                 font=None, tooltip="", glyph=None):
        super().__init__(parent)
        self.setText(text)
        self.glyph = glyph  # vector icon instead of text: play pause first last prev next ...
        self.variant = variant
        self.pad = pad
        self.radius = radius
        self._font = font or T.ui_font(9, 600 if variant == "tint" else 400)
        self.setFont(self._font)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        if tooltip:
            self.setToolTip(tooltip)
        self.backdrop: Callable[[QRect], QPixmap | None] | None = None
        self._kbd = False

    def focusInEvent(self, e):
        self._kbd = e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(e)

    def set_glyph(self, g):
        self.glyph = g
        self.update()

    def _cur_font(self):
        if not T.flat():
            return self._font
        f = T.ui_font(self._font.pointSizeF(), 700 if self.variant == "tint" else 600)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
        return f

    def _cur_text(self):
        return T.caps(self.text())

    def _draw_glyph(self, p, r, colour):
        """Triangles and bars at one consistent size (transport controls)."""
        s = QFontMetricsF(self._font).height() * 0.42
        c = r.center()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(colour)

        def tri(cx, left):
            path = QPainterPath()
            if left:
                path.moveTo(cx + s * 0.5, c.y() - s * 0.6)
                path.lineTo(cx + s * 0.5, c.y() + s * 0.6)
                path.lineTo(cx - s * 0.5, c.y())
            else:
                path.moveTo(cx - s * 0.5, c.y() - s * 0.6)
                path.lineTo(cx - s * 0.5, c.y() + s * 0.6)
                path.lineTo(cx + s * 0.5, c.y())
            path.closeSubpath()
            p.drawPath(path)

        def bar(cx):
            p.drawRoundedRect(QRectF(cx - s * 0.13, c.y() - s * 0.6, s * 0.26, s * 1.2), 0.6, 0.6)

        g, x = self.glyph, c.x()
        if g == "play":
            tri(x + s * 0.08, False)
        elif g == "pause":
            for dx in (-0.28, 0.28):
                p.drawRoundedRect(QRectF(x + dx * s - s * 0.15, c.y() - s * 0.6, s * 0.3, s * 1.2),
                                  0.8, 0.8)
        elif g == "prev":
            tri(x, True)
        elif g == "next":
            tri(x, False)
        elif g == "back10":
            tri(x - s * 0.42, True)
            tri(x + s * 0.42, True)
        elif g == "fwd10":
            tri(x - s * 0.42, False)
            tri(x + s * 0.42, False)
        elif g == "first":
            bar(x - s * 0.55)
            tri(x + s * 0.15, True)
        elif g == "last":
            tri(x - s * 0.15, False)
            bar(x + s * 0.55)

    def sizeHint(self):
        fm = QFontMetricsF(self._cur_font())
        if self.glyph:
            h = fm.height() + 2 * self.pad[1]
            return QSize(math.ceil(fm.height() * (1.25 if self.glyph in ("back10", "fwd10")
                                                  else 0.9) + 2 * self.pad[0]),
                         math.ceil(h) + 3)
        w = fm.horizontalAdvance(self._cur_text()) + 2 * self.pad[0] + \
            (10 if (T.STYLE == "eva" and self.variant == "tint") else 0)
        h = fm.height() + 2 * self.pad[1]
        return QSize(math.ceil(max(w, h)) + 2, math.ceil(h) + 3)  # +3: shadow room

    def minimumSizeHint(self):
        return self.sizeHint()

    def _paint_flat(self, p):
        """Evangelion / End of Evangelion: flat, hard-edged, no glass (brief section 3)."""
        r = QRectF(self.rect()).adjusted(1, 1, -1, -2)
        eva = T.STYLE == "eva"
        v = self.variant
        hover = self.underMouse() and self.isEnabled()
        if not self.isEnabled():
            p.setOpacity(0.38)
        danger = getattr(self, "role", "") == "danger"
        filled = v in ("tint", "light")
        line = QColor(T.ERR if danger else (T.LABEL if eva else (T.SAND if filled else T.LAVENDER)))
        path = theme_path(r, 3.0, slant=9.0 if (eva and v == "tint") else 0.0)
        if self.backdrop is not None or (danger and not eva):  # solid backing keeps it readable
            p.fillPath(path, rgba(T.BG, 0.82))
        if filled:
            fill = QColor(T.PRIMARY if v == "tint" else (T.DP_RED if eva else T.SAND))
            if hover:
                fill = fill.lighter(112)
            if self.isDown():
                fill = fill.darker(115)
            p.fillPath(path, fill)
            colour = QColor(T.ACCENT_TEXT)
        else:
            a = 0.30 if self.isDown() else (0.16 if hover else 0.0)
            if self.isCheckable() and self.isChecked():
                a = max(a, 0.26)
            if a:
                p.fillPath(path, rgba(line, a))
            p.setPen(QPen(line, 1))
            p.drawPath(path)
            colour = QColor(line if (eva or danger) else T.TEXT)
        if self.hasFocus() and self._kbd and self.focusPolicy() != Qt.FocusPolicy.NoFocus:
            p.setPen(QPen(QColor(T.TEXT), 1, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(r.adjusted(-1, -1, 1, 1))
        if self.glyph:
            self._draw_glyph(p, r, colour)
            return
        p.setFont(self._cur_font())
        p.setPen(colour)
        tr = r.adjusted(0, 0, -8, 0) if (eva and v == "tint") else r
        p.drawText(tr, Qt.AlignmentFlag.AlignCenter, self._cur_text())

    def paintEvent(self, _):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if T.flat():
                self._paint_flat(p)
                return
            r = QRectF(self.rect()).adjusted(1, 0.5, -1, -2.5)
            rad = self.radius if self.radius is not None else min(r.height() / 2, 10.0)
            down = self.isDown()
            hover = self.underMouse() and self.isEnabled()
            if not self.isEnabled():
                p.setOpacity(0.38)
            if self.isDown():  # press-in: 97 %
                c = r.center()
                p.translate(c)
                p.scale(0.97, 0.97)
                p.translate(-c)
            path = QPainterPath()
            path.addRoundedRect(r, rad, rad)
            solid = GLASS["reduce"]

            # soft shadow (3 stacked low-alpha shapes below the button)
            if not solid:
                for i, a in ((3, 0.07), (2, 0.09), (1, 0.12)):
                    sp = QPainterPath()
                    sp.addRoundedRect(r.adjusted(-i * 0.3, i, i * 0.3, i), rad + i, rad + i)
                    p.fillPath(sp, rgba("#000000", a))

            # backdrop blur (viewer overlays) + an adaptive dark scrim so the label keeps
            # >= 4.5:1 contrast over bright plates (brief section 3)
            over_image = False
            bright = False  # iOS-style: over bright content the glass turns light, text dark
            if not solid and self.backdrop is not None:
                pm = self.backdrop(self.geometry())
                if pm is not None and not pm.isNull():
                    over_image = True
                    p.save()
                    p.setClipPath(path)
                    p.drawPixmap(self.rect(), pm)
                    mode, a = glass_mode(pm)
                    if mode == "light" and self.variant == "clear":
                        bright = True
                        p.fillPath(path, rgba("#FFFFFF", 0.18))
                    else:
                        if mode == "light":  # tinted / light variants: plain dark scrim
                            a = 0.5
                        p.fillPath(path, rgba("#000000", a))
                    p.restore()

            # fill
            g = QLinearGradient(r.topLeft(), r.bottomLeft())
            v = self.variant
            if solid:
                if v == "tint":
                    g = QLinearGradient(r.topLeft(), r.topRight())
                    g.setColorAt(0, QColor(T.DP_RED))
                    g.setColorAt(1, QColor(T.DP_PURPLE))
                elif v == "light":
                    g.setColorAt(0, QColor("#F2F2F6"))
                    g.setColorAt(1, QColor("#DADAE2"))
                else:
                    base = QColor(T.HOVER if hover else T.RAISED)
                    g.setColorAt(0, base.lighter(112))
                    g.setColorAt(1, base)
            elif v == "tint":
                g = QLinearGradient(r.topLeft(), r.bottomRight())
                k = 0.1 if hover else 0.0
                g.setColorAt(0, rgba(T.DP_RED, 0.72 + k))
                g.setColorAt(1, rgba(T.DP_PURPLE, 0.62 + k))
            elif v == "light":
                g.setColorAt(0, rgba("#FFFFFF", 0.90 if hover else 0.84))
                g.setColorAt(1, rgba("#FFFFFF", 0.70 if hover else 0.64))
            else:
                k = 0.07 if hover else 0.0
                if down:
                    k = 0.12
                if over_image:  # lighter sheen so the scrim can do its job
                    g.setColorAt(0, rgba("#FFFFFF", 0.10 + k * 0.6))
                    g.setColorAt(1, rgba("#FFFFFF", 0.02 + k * 0.6))
                else:
                    g.setColorAt(0, rgba("#FFFFFF", 0.15 + k))
                    g.setColorAt(1, rgba("#FFFFFF", 0.05 + k))
            p.fillPath(path, g)

            # rim + top highlight + bottom inner shade
            rim = {"tint": rgba("#FFA0BE", 0.38), "light": rgba("#FFFFFF", 0.65)}.get(
                v, rgba("#FFFFFF", 0.15 if not solid else 0.07))
            p.setPen(QPen(rim, 1))
            p.drawPath(path)
            if not solid:
                hl = QLinearGradient(r.topLeft(), QPointF(r.left(), r.top() + r.height() * 0.5))
                hl.setColorAt(0, rgba("#FFFFFF", 0.42 if v != "clear" else 0.32))
                hl.setColorAt(1, rgba("#FFFFFF", 0.0))
                inner = QPainterPath()
                inner.addRoundedRect(r.adjusted(1, 1, -1, -1), max(0, rad - 1), max(0, rad - 1))
                p.setPen(QPen(hl, 1))
                p.drawPath(inner)

            # checked (e.g. active zoom / focus mode): accent rim + dot, keeps text contrast
            if self.isCheckable() and self.isChecked() and v == "clear":
                p.setPen(QPen(rgba(T.DP_RED, 0.95), 1.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(T.DP_RED))
                p.drawEllipse(QPointF(r.center().x(), r.bottom() - 2.2), 1.6, 1.6)

            # focus ring (keyboard)
            if self.hasFocus() and self._kbd and self.focusPolicy() != Qt.FocusPolicy.NoFocus:
                p.setPen(QPen(rgba(T.DP_RED, 0.8), 1.5))
                p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), rad + 1, rad + 1)

            # label (glyph or text); a 1 px dark shadow under light text over images
            colour = QColor("#111114") if (v == "light" or bright) else \
                QColor("#FFFFFF" if v == "tint" else T.TEXT)
            if self.glyph:
                self._draw_glyph(p, r, colour)
                return
            p.setFont(self._font)
            if over_image:
                p.setPen(rgba("#FFFFFF", 0.22) if bright else rgba("#000000", 0.55))
                p.drawText(r.translated(0, 1), Qt.AlignmentFlag.AlignCenter, self.text())
            p.setPen(colour)
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.text())


# --------------------------------------------------------------------------- segmented control
class Segmented(QWidget):
    """Glass segmented control (2-4 options). Emits changed(index); index -1 = none selected."""

    changed = pyqtSignal(int)

    def __init__(self, options, index=0, parent=None, font=None, pad=(10, 4), mono=False):
        super().__init__(parent)
        self.options = list(options)
        self.index = index
        self.pad = pad
        self._font = font or (T.mono_font(8.5) if mono else T.ui_font(8.8))
        self._hover = -1
        self._enabled_items = [True] * len(self.options)
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self._kbd = False

    def focusInEvent(self, e):
        self._kbd = e.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason)
        super().focusInEvent(e)

    def _cur_font(self):
        if not T.flat() or self._font.family() == T.mono_family():
            return self._font
        f = T.ui_font(self._font.pointSizeF(), 600)
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 0.8)
        return f

    def _widths(self):
        fm = QFontMetricsF(self._cur_font())
        return [fm.horizontalAdvance(T.caps(t)) + 2 * self.pad[0] for t in self.options]

    def sizeHint(self):
        fm = QFontMetricsF(self._cur_font())
        return QSize(math.ceil(sum(self._widths())) + 6, math.ceil(fm.height() + 2 * self.pad[1]) + 6)

    def minimumSizeHint(self):
        return self.sizeHint()

    def set_index(self, i, emit=False):
        if i != self.index:
            self.index = i
            self.update()
            if emit:
                self.changed.emit(i)

    def set_item_enabled(self, i, on):
        self._enabled_items[i] = on
        self.update()

    def _rects(self):
        x = 3.0
        out = []
        h = self.height() - 6
        for w in self._widths():
            out.append(QRectF(x, 3, w, h))
            x += w
        return out

    def _at(self, pos):
        for i, r in enumerate(self._rects()):
            if r.contains(pos):
                return i
        return -1

    def mouseMoveEvent(self, e):
        h = self._at(e.position())
        if h != self._hover:
            self._hover = h
            self.update()

    def leaveEvent(self, _):
        self._hover = -1
        self.update()

    def mousePressEvent(self, e):
        i = self._at(e.position())
        if i >= 0 and self._enabled_items[i] and self.isEnabled():
            self.set_index(i, emit=True)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            n = len(self.options)
            i = (max(0, self.index) + (1 if e.key() == Qt.Key.Key_Right else -1)) % n
            self.set_index(i, emit=True)
        else:
            super().keyPressEvent(e)

    def _paint_flat(self, p):
        eva = T.STYLE == "eva"
        acc = QColor(T.DP_RED if eva else T.LAVENDER)
        p.setFont(self._cur_font())
        for i, (r, text) in enumerate(zip(self._rects(), self.options)):
            r = r.adjusted(0.5, 0.5, -0.5, -0.5)
            sel = i == self.index
            ok = self._enabled_items[i]
            if sel:
                p.fillRect(r, acc)
            elif i == self._hover and ok:
                p.fillRect(r, rgba(acc, 0.16))
            p.setPen(QPen(acc if (sel or eva) else QColor(T.LINE_STRONG), 1))
            p.drawRect(r)
            p.setPen(QColor(T.ACCENT_TEXT) if sel else QColor(
                (T.LABEL if eva else T.MUTED) if ok else T.FAINT))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, T.caps(text))
        if self.hasFocus() and self._kbd:
            p.setPen(QPen(QColor(T.TEXT), 1, Qt.PenStyle.DashLine))
            p.drawRect(QRectF(self.rect()).adjusted(1, 1, -1, -1))

    def paintEvent(self, _):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if not self.isEnabled():
                p.setOpacity(0.4)
            if T.flat():
                p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                self._paint_flat(p)
                return
            outer = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            rad = min(outer.height() / 2, 9.0)
            path = QPainterPath()
            path.addRoundedRect(outer, rad, rad)
            solid = GLASS["reduce"]
            g = QLinearGradient(outer.topLeft(), outer.bottomLeft())
            if solid:
                g.setColorAt(0, QColor(T.PANEL))
                g.setColorAt(1, QColor(T.PANEL))
            else:
                g.setColorAt(0, rgba("#FFFFFF", 0.09))
                g.setColorAt(1, rgba("#FFFFFF", 0.03))
            p.fillPath(path, g)
            p.setPen(QPen(rgba("#FFFFFF", 0.12 if not solid else 0.06), 1))
            p.drawPath(path)
            p.setFont(self._font)
            for i, (r, text) in enumerate(zip(self._rects(), self.options)):
                sel = i == self.index
                if sel or (i == self._hover and self._enabled_items[i]):
                    sp = QPainterPath()
                    rr = min(r.height() / 2, 7.0)
                    sp.addRoundedRect(r, rr, rr)
                    sg = QLinearGradient(r.topLeft(), r.bottomLeft())
                    if sel:
                        if solid:
                            sg.setColorAt(0, QColor(T.HOVER).lighter(125))
                            sg.setColorAt(1, QColor(T.HOVER))
                        else:
                            sg.setColorAt(0, rgba("#FFFFFF", 0.26))
                            sg.setColorAt(1, rgba("#FFFFFF", 0.11))
                    else:
                        sg.setColorAt(0, rgba("#FFFFFF", 0.06))
                        sg.setColorAt(1, rgba("#FFFFFF", 0.03))
                    p.fillPath(sp, sg)
                    if sel and not solid:
                        hl = QLinearGradient(r.topLeft(), QPointF(r.left(), r.center().y()))
                        hl.setColorAt(0, rgba("#FFFFFF", 0.40))
                        hl.setColorAt(1, rgba("#FFFFFF", 0.0))
                        p.setPen(QPen(hl, 1))
                        p.drawPath(sp)
                p.setPen(QColor(T.TEXT if sel else (T.MUTED if self._enabled_items[i] else T.FAINT)))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, text)
            if self.hasFocus() and self._kbd:
                p.setPen(QPen(rgba(T.DP_RED, 0.8), 1.5))
                p.drawRoundedRect(outer, rad, rad)


# ------------------------------------------------------------------------------------ toggle
class Toggle(QAbstractButton):
    def __init__(self, checked=False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def sizeHint(self):
        h = round(QFontMetricsF(T.ui_font(9)).height() * 0.95)
        return QSize(round(h * 1.85), h)

    def paintEvent(self, _):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            if not self.isEnabled():
                p.setOpacity(0.4)
            s = self.sizeHint()
            r = QRectF(0.5, (self.height() - s.height()) / 2 + 0.5, s.width() - 1, s.height() - 1)
            on = self.isChecked()
            if T.STYLE == "eva":
                p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                c = QColor(T.DP_RED if on else T.FAINT)
                p.setPen(QPen(c, 1))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(r)
                d = r.height() - 4
                x = r.right() - 2 - d * 1.3 if on else r.left() + 2
                p.fillRect(QRectF(x + 0.5, r.top() + 2.5, d * 1.3 - 1, d - 1), c)
                if self.hasFocus():
                    p.setPen(QPen(QColor(T.TEXT), 1, Qt.PenStyle.DashLine))
                    p.drawRect(r.adjusted(-2, -2, 2, 2))
                return
            path = QPainterPath()
            path.addRoundedRect(r, r.height() / 2, r.height() / 2)
            if on:
                g = QLinearGradient(r.topLeft(), r.topRight())
                g.setColorAt(0, QColor(T.DP_RED))
                g.setColorAt(1, QColor(T.DP_MID))
                p.fillPath(path, g)
            else:
                p.fillPath(path, QColor(T.LINE_STRONG))
            d = r.height() - 4
            x = r.right() - 2 - d if on else r.left() + 2
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.SAND if T.STYLE == "eoe" else "#FFFFFF"))
            p.drawEllipse(QRectF(x, r.top() + 2, d, d))
            if self.hasFocus():
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(rgba("#FFFFFF", 0.6), 1))
                p.drawRoundedRect(r.adjusted(-1, -1, 1, 1), r.height() / 2 + 1, r.height() / 2 + 1)


# ----------------------------------------------------------------------- collapsible section
class Section(QWidget):
    """Inspector section: caps title, faint subtitle, chevron; click the header to fold."""

    def __init__(self, title, subtitle="", parent=None, collapsed=False, nested=False):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 10, 14, 12)
        self.nested = nested
        lay.setSpacing(7)
        self.header = QWidget()
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        hl = QHBoxLayout(self.header)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)
        self.chev = QLabel()
        self.chev.setObjectName("Faint")
        t = QLabel(title if nested else title.upper())
        t.setObjectName("Muted" if nested else "Caps")
        self.sub = QLabel(subtitle)
        self.sub.setObjectName("Faint")
        self.title_lab, self._title = t, title
        self._labels = []
        self.jp = QLabel("")
        self.jp.setObjectName("Jp")
        self.jp.setVisible(False)
        hl.addWidget(self.chev)
        hl.addWidget(t)
        hl.addWidget(self.jp)
        hl.addStretch(1)
        hl.addWidget(self.sub)
        lay.addWidget(self.header)
        self.body = QWidget()
        self.form = QVBoxLayout(self.body)
        self.form.setContentsMargins(0, 2, 0, 0)
        self.form.setSpacing(7)
        lay.addWidget(self.body)
        self.header.mousePressEvent = lambda e: self.set_collapsed(not self.collapsed)
        self.collapsed = False
        self.set_collapsed(collapsed)

    def set_caption(self, jp: str | None):
        """Optional small Japanese caption next to the title (Eva themes)."""
        self.jp.setText(jp or "")
        self.jp.setVisible(bool(jp))

    def retheme(self):
        for lab, text in self._labels:
            lab.setText(T.caps(text))
        self.update()

    def paintEvent(self, e):
        super().paintEvent(e)
        if T.STYLE == "eva" and T.DETAILS and not self.nested:
            with QPainter(self) as p:
                p.fillRect(QRectF(14, 2, 22, 2), QColor(T.DP_RED))
                p.fillRect(QRectF(self.width() - 20, self.height() - 3, 6, 1), QColor(T.FAINT))

    def set_collapsed(self, c):
        self.collapsed = c
        self.body.setVisible(not c)
        self.chev.setText("\u25B8" if c else "\u25BE")

    def row(self, label, *widgets, stretch_label=True):
        """A 'Label ........ [widgets]' row; returns the row widget."""
        w = QWidget()
        hl = QHBoxLayout(w)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(6)
        if label is not None:
            lab = QLabel(T.caps(label))
            lab.setObjectName("Muted")
            self._labels.append((lab, label))
            hl.addWidget(lab)
        if stretch_label:
            hl.addStretch(1)
        for x in widgets:
            if isinstance(x, str):
                lab = QLabel(x)
                lab.setObjectName("Muted")
                hl.addWidget(lab)
            else:
                hl.addWidget(x)
        self.form.addWidget(w)
        return w


# ----------------------------------------------------------------------------- progress bar
class GradientBar(QWidget):
    """Rounded progress bar with the DP2 gradient; busy() shows a moving shimmer."""

    def __init__(self, height=6, parent=None, dim=False):
        super().__init__(parent)
        self.value = 0.0
        self._busy = False
        self._phase = 0.0
        self.dim = dim
        self.setFixedHeight(height)
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)

    def set_fraction(self, f):
        self._busy = False
        self._timer.stop()
        self.value = max(0.0, min(1.0, f))
        self.update()

    def busy(self, on=True):
        self._busy = on
        if on:
            self._timer.start(33)
        else:
            self._timer.stop()
        self.update()

    def _tick(self):
        self._phase = (self._phase + 0.012) % 1.0
        self.update()

    def _paint_flat(self, p):
        r = QRectF(self.rect())
        eva = T.STYLE == "eva"
        col = QColor(T.OK if self.dim else (T.DP_RED if eva else T.SAND))
        if eva:
            cell, gap = (7.0, 2.0) if r.height() >= 5 else (5.0, 1.5)
            n = max(1, int((r.width() + gap) // (cell + gap)))
            lit = round(n * self.value)
            b0 = int(n * self._phase) if self._busy else -99
            for i in range(n):
                on = (i < lit) if not self._busy else (b0 <= i < b0 + max(2, n // 6))
                p.fillRect(QRectF(i * (cell + gap), 0, cell, r.height()), col if on else QColor(T.LINE))
            return
        p.fillRect(r, rgba(T.BG, 0.7))
        if self._busy:
            w = r.width() * 0.25
            p.fillRect(QRectF(-w + (r.width() + w) * self._phase, 0, w, r.height()), col)
        elif self.value > 0:
            p.fillRect(QRectF(0, 0, r.width() * self.value, r.height()), col)

    def paintEvent(self, _):
        with QPainter(self) as p:
            if T.flat():
                self._paint_flat(p)
                return
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            r = QRectF(self.rect())
            rad = r.height() / 2
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.RAISED))
            p.drawRoundedRect(r, rad, rad)
            if self.dim:
                p.setOpacity(0.6)
            g = QLinearGradient(r.topLeft(), r.topRight())
            g.setColorAt(0, QColor(T.DP_RED))
            g.setColorAt(0.55, QColor(T.DP_MID))
            g.setColorAt(1, QColor(T.DP_PURPLE))
            if self._busy:
                w = r.width() * 0.25
                x = -w + (r.width() + w) * self._phase
                p.setBrush(g)
                p.setClipRect(r)
                p.drawRoundedRect(QRectF(x, 0, w, r.height()), rad, rad)
            elif self.value > 0:
                p.setBrush(g)
                p.drawRoundedRect(QRectF(0, 0, max(r.height(), r.width() * self.value), r.height()),
                                  rad, rad)


# --------------------------------------------------------------------------------- timeline
class Timeline(QWidget):
    """Frame ruler: playhead, depth-ready / pending / working marks; click or drag to seek."""

    seek = pyqtSignal(int)
    wheel_step = pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.count = 0
        self.labels: list[str] = []
        self.index = 0
        self.ready: set[int] = set()
        self.pending: set[int] = set()
        self.working: int | None = None
        self._font = T.mono_font(7.5)
        fm = QFontMetricsF(self._font)
        self.setFixedHeight(round(fm.height() * 1.4 + 30))
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _track(self):
        fm = QFontMetricsF(self._font)
        top = fm.height() + 6
        return QRectF(1, top, self.width() - 2, self.height() - top - 2)

    def _x0x1(self):
        r = self._track()
        return r.left() + 8, r.right() - 8

    def x_of(self, i):
        x0, x1 = self._x0x1()
        return x0 + (i + 0.5) * (x1 - x0) / max(1, self.count)

    def _seek_at(self, x):
        if not self.count:
            return
        x0, x1 = self._x0x1()
        i = int((x - x0) / max(1e-6, x1 - x0) * self.count)
        self.seek.emit(max(0, min(self.count - 1, i)))

    def mousePressEvent(self, e):
        self._seek_at(e.position().x())

    def mouseMoveEvent(self, e):
        if e.buttons() & Qt.MouseButton.LeftButton:
            self._seek_at(e.position().x())

    def wheelEvent(self, e):
        self.wheel_step.emit(-1 if e.angleDelta().y() > 0 else 1)

    @staticmethod
    def _runs(frames):
        runs, start, prev = [], None, None
        for i in sorted(frames):
            if start is None:
                start = prev = i
            elif i == prev + 1:
                prev = i
            else:
                runs.append((start, prev))
                start = prev = i
        if start is not None:
            runs.append((start, prev))
        return runs

    def paintEvent(self, _):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            tr = self._track()
            path = QPainterPath()
            rad = 6 if T.STYLE == "graphite" else (0 if T.STYLE == "eva" else 2)
            path.addRoundedRect(tr, rad, rad)
            p.fillPath(path, QColor(T.PANEL if T.STYLE != "eva" else "#000000"))
            p.setPen(QPen(QColor(T.LINE), 1))
            p.drawPath(path)
            if not self.count:
                p.setPen(QColor(T.FAINT))
                p.setFont(T.ui_font(8.5))
                p.drawText(tr, Qt.AlignmentFlag.AlignCenter, "No clip loaded")
                return
            x0, x1 = self._x0x1()
            cell = (x1 - x0) / self.count
            p.save()
            p.setClipPath(path)
            inner = tr.adjusted(0, 4, 0, -4)
            gap = 1 if cell >= 3 else 0
            for frames, col in ((self.pending, rgba(T.WARN, 0.28)),):
                for a, b in self._runs(frames):
                    p.fillRect(QRectF(x0 + a * cell + gap / 2, inner.top(),
                                      (b - a + 1) * cell - gap, inner.height()), col)
            g = QLinearGradient(QPointF(x0, 0), QPointF(x1, 0))
            if T.flat():
                g.setColorAt(0, QColor(T.READY))
                g.setColorAt(1, QColor(T.READY))
            else:
                g.setColorAt(0, QColor(T.DP_RED))
                g.setColorAt(0.55, QColor(T.DP_MID))
                g.setColorAt(1, QColor(T.DP_PURPLE))
            for a, b in self._runs(self.ready):
                xa, wa = x0 + a * cell + gap / 2, (b - a + 1) * cell - gap
                p.fillRect(QRectF(xa, inner.top(), wa, inner.height()), rgba("#FFFFFF", 0.07))
                p.fillRect(QRectF(xa, inner.bottom() - 4, wa, 4), g)
            if self.working is not None:
                a = self.working
                p.fillRect(QRectF(x0 + a * cell, inner.top(), max(2.0, cell), inner.height()),
                           QColor(T.WARN))
            p.restore()
            # ticks + labels
            p.setFont(self._font)
            fm = QFontMetricsF(self._font)
            min_px = fm.horizontalAdvance(self.labels[-1]) + fm.horizontalAdvance("000")
            approx = max(1, int(self.count * min_px / max(1, x1 - x0)) + 1)
            step = next(s for s in (1, 2, 5, 10, 20, 25, 50, 100, 200, 250, 500, 1000, 10**9)
                        if s >= approx)
            for i in range(0, self.count, step):
                x = self.x_of(i)
                p.setPen(QPen(QColor(T.LINE_STRONG), 1))
                p.drawLine(QPointF(x, tr.top()), QPointF(x, tr.top() + 4))
                p.setPen(QColor(T.FAINT))
                lab = self.labels[i]
                w = fm.horizontalAdvance(lab)
                p.drawText(QPointF(min(max(1, x - w / 2), self.width() - w - 1), fm.ascent() + 1), lab)
            # playhead
            x = self.x_of(self.index)
            p.setPen(QPen(rgba("#000000", 0.5), 4))
            p.drawLine(QPointF(x, tr.top() - 2), QPointF(x, tr.bottom() + 1))
            if T.STYLE == "eoe":  # crosses of light at the ends of depth-ready runs
                for a, b in self._runs(self.ready):
                    for i in {a, b}:
                        draw_cross(p, QPointF(self.x_of(i), tr.center().y() - 1), 4.5, T.CROSS)
            head = QColor("#FFFFFF" if T.STYLE == "graphite" else (T.DP_RED if T.STYLE == "eva" else T.SAND))
            p.setPen(QPen(head, 2))
            p.drawLine(QPointF(x, tr.top() - 2), QPointF(x, tr.bottom() + 1))
            tri = QPainterPath()
            tri.moveTo(x - 5, tr.top() - 3)
            tri.lineTo(x + 5, tr.top() - 3)
            tri.lineTo(x, tr.top() + 3)
            tri.closeSubpath()
            p.fillPath(tri, head)


# ----------------------------------------------------------------------------------- viewer
TURBO = None  # 256x3 uint8 LUT, filled lazily from depth_pro_2.cli


def turbo_lut():
    global TURBO
    if TURBO is None:
        try:
            from matplotlib import colormaps

            TURBO = (colormaps["turbo"](np.linspace(0, 1, 256))[:, :3] * 255).astype(np.uint8)
        except Exception:
            TURBO = np.stack([np.linspace(0, 255, 256)] * 3, axis=1).astype(np.uint8)
    return TURBO


class Viewer(QWidget):
    """Source / depth viewer. Modes: 'side' (side by side), 'wipe' (drag divider), 'depth'.
    Zoom: fit or 1:1 (100 % of the preview image, drag to pan). Hover shows the distance."""

    hovered = pyqtSignal(str)
    wheel_step = pyqtSignal(int)
    focus_toggled = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMouseTracking(True)
        self.setMinimumSize(320, 180)
        self.src: QImage | None = None
        self.dep: QImage | None = None
        self.depth_small: np.ndarray | None = None
        self.full_size = None  # (h, w) of the source
        self.near_m: float | None = None  # depth at the top of the colour scale
        self.src_label = "Source"
        self.dep_label = "Depth preview \u00b7 S model, 720p"
        self.dep_state = ""  # "" | "generating" | "paused" | "off"
        self.mode = "side"
        self.wipe = 0.5
        self.zoom = 1.0  # relative to Fit: 1 = fit, 2 = 2x ...
        self.zoom_1to1 = False  # True whenever zoomed in (drag pans)
        self.pan = QPointF(0, 0)
        self._drag = None
        self._readout = ""
        self._readout_pos = None
        self.empty_text = "Drop videos, EXR sequences or images anywhere"
        self._base: QPixmap | None = None
        self._blur: QPixmap | None = None
        self._dirty = True
        # floating glass tools (bottom-left of the source image)
        self.tools = []
        for text, tip in (("Fit", "Fit the image to the viewer"),
                          ("2\u00d7", "Zoom in: 2\u00d7, click again for 4\u00d7 "
                                       "(Ctrl+wheel zooms, drag to pan, double-click toggles)"),
                          ("Focus", "Hide the queue and inspector (F)")):
            b = GlassButton(text, self, pad=(9, 3), font=T.ui_font(8.5), tooltip=tip)
            b.setCheckable(True)
            b.backdrop = self._backdrop_for
            self.tools.append(b)
        self.tools[0].setChecked(True)
        self.tools[0].clicked.connect(lambda: self.set_zoom(1.0))
        self.tools[1].clicked.connect(
            lambda: self.set_zoom(4.0 if 1.5 < self.zoom < 3.0 else 2.0))
        self.tools[2].clicked.connect(self.focus_toggled.emit)

    # ---- data ---------------------------------------------------------------------------
    def set_images(self, src=None, dep=None, depth_small=None, keep_dep=False):
        if src is not None:
            self.src = src
        if not keep_dep:
            self.dep = dep
            self.depth_small = depth_small
        self._dirty = True
        self._place_tools()
        self.update()

    def clear(self):
        self.src = self.dep = None
        self.depth_small = None
        self._readout = ""
        self._dirty = True
        self._place_tools()
        self.update()

    def set_mode(self, mode):
        self.mode = mode
        self._dirty = True
        self._place_tools()
        self.update()

    def set_zoom(self, z, anchor: QPointF | None = None):
        """Zoom relative to Fit (1-8x). anchor: keep this viewer point fixed (Ctrl+wheel)."""
        z = 1.0 if z is False else (2.0 if z is True else float(z))
        z = max(1.0, min(8.0, z))
        if anchor is not None and z > 1.0:
            s_slot, d_slot = self._slots()
            slot = d_slot if (self.mode == "side" and d_slot.contains(anchor)) else s_slot
            c = slot.center() + self.pan
            self.pan = self.pan + (anchor - c) * (1 - z / self.zoom)
        elif z == 1.0 or anchor is None:
            self.pan = QPointF(0, 0)
        self.zoom = z
        self.zoom_1to1 = z > 1.0
        self.tools[0].setChecked(z == 1.0)
        self.tools[1].setChecked(z > 1.0)
        self.tools[1].setText(f"{z:g}\u00d7" if z > 1.0 else "2\u00d7")
        self._dirty = True
        self._place_tools()
        self.update()

    # ---- geometry -----------------------------------------------------------------------
    def _slots(self):
        m = 10
        r = QRectF(self.rect()).adjusted(m, 4, -m, -4)
        if self.mode == "side":
            im = self.src if self.src is not None else self.dep
            aspect = im.width() / max(1, im.height()) if im is not None else 16 / 9
            w2, h2 = (r.width() - 8) / 2, (r.height() - 8) / 2
            side = min(w2, r.height() * aspect)  # image width when side by side
            stack = min(r.width(), h2 * aspect)  # image width when stacked
            if stack > side * 1.08:
                return QRectF(r.left(), r.top(), r.width(), h2), \
                    QRectF(r.left(), r.top() + h2 + 8, r.width(), h2)
            return QRectF(r.left(), r.top(), w2, r.height()), \
                QRectF(r.left() + w2 + 8, r.top(), w2, r.height())
        return r, r

    def _img_rect(self, img: QImage | None, slot: QRectF, ref: QImage | None = None) -> QRectF:
        im = img or ref
        if im is None:
            return slot
        base = self.src if self.src is not None else im  # depth always sized to the plate
        iw, ih = base.width(), base.height()
        s = min(slot.width() / iw, slot.height() / ih) * self.zoom
        w, h = iw * s, ih * s
        c = slot.center() + (self.pan if self.zoom > 1.0 else QPointF(0, 0))
        return QRectF(c.x() - w / 2, c.y() - h / 2, w, h)

    def resizeEvent(self, e):
        self._dirty = True
        self._place_tools()
        super().resizeEvent(e)

    def _place_tools(self):
        s_slot, _ = self._slots()
        ir = self._img_rect(self.src, s_slot) if not self.zoom_1to1 else s_slot
        ir = ir.intersected(s_slot)
        x, y = ir.left() + 8, ir.bottom() - 8
        for b in self.tools:
            sh = b.sizeHint()
            b.setGeometry(round(x), round(y - sh.height()), sh.width(), sh.height())
            x += sh.width() + 3
        vis = self.src is not None and self.mode != "depth"
        for b in self.tools:
            b.setVisible(vis or (self.mode == "depth" and self.dep is not None))

    # ---- painting -----------------------------------------------------------------------
    def _render_base(self):
        dpr = self.devicePixelRatioF()
        pm = QPixmap(round(self.width() * dpr), round(self.height() * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(QColor(T.BG))
        with QPainter(pm) as p:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            s_slot, d_slot = self._slots()

            def draw(img, slot, clip=None):
                r = self._img_rect(img, slot)
                p.save()
                path = QPainterPath()
                path.addRoundedRect(slot, 7, 7)
                p.setClipPath(path)
                if clip is not None:
                    p.setClipRect(clip, Qt.ClipOperation.IntersectClip)
                p.drawImage(r, img)
                p.restore()
                return r

            def placeholder(slot, text):
                path = QPainterPath()
                path.addRoundedRect(slot, 7, 7)
                p.fillPath(path, QColor(T.PANEL))
                p.setPen(QColor(T.FAINT))
                p.setFont(T.ui_font(9))
                p.drawText(slot, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, text)

            if self.src is None and self.dep is None:
                placeholder(QRectF(self.rect()).adjusted(10, 4, -10, -4), self.empty_text)
            elif self.mode == "side":
                if self.src is not None:
                    draw(self.src, s_slot)
                else:
                    placeholder(s_slot, "Loading frame\u2026")
                if self.dep is not None:
                    draw(self.dep, d_slot)
                else:
                    placeholder(d_slot, self._dep_placeholder())
            elif self.mode == "depth":
                if self.dep is not None:
                    draw(self.dep, d_slot)
                else:
                    placeholder(d_slot, self._dep_placeholder())
            else:  # wipe
                if self.src is not None:
                    r = draw(self.src, s_slot)
                else:
                    r = s_slot
                x = r.left() + r.width() * self.wipe
                if self.dep is not None:
                    draw(self.dep, s_slot, QRectF(x, r.top() - 1, r.right() - x + 1, r.height() + 2))
        self._base = pm
        self._blur = None
        self._dirty = False

    def _dep_placeholder(self):
        return {"generating": "Generating depth\u2026",
                "paused": "Depth preview paused while rendering",
                "off": "Auto depth is off \u2014 press D for this frame"}.get(
            self.dep_state, "No depth for this frame yet")

    def _backdrop_for(self, rect: QRect):
        if self._base is None:
            return None
        if self._blur is None:
            self._blur = blur_pixmap(self._base, 12)
        dpr = self._blur.devicePixelRatio()
        src = QRect(round(rect.x() * dpr), round(rect.y() * dpr),
                    round(rect.width() * dpr), round(rect.height() * dpr))
        pm = self._blur.copy(src)
        pm.setDevicePixelRatio(dpr)
        return pm

    def _pill(self, p, text, anchor: QPointF, align="tl", mono=False, alpha=0.5):
        f = T.mono_font(8) if mono else T.ui_font(8)
        p.setFont(f)
        fm = QFontMetricsF(f)
        w, h = fm.horizontalAdvance(text) + 12, fm.height() + 4
        x = anchor.x() if "l" in align else anchor.x() - w
        y = anchor.y() if "t" in align else anchor.y() - h
        r = QRectF(x, y, w, h)
        path = QPainterPath()
        rad = 5 if T.STYLE == "graphite" else (0 if T.STYLE == "eva" else 2)
        path.addRoundedRect(r, rad, rad)
        p.fillPath(path, rgba("#000000", alpha if T.STYLE == "graphite" else 0.8))
        p.setPen(rgba("#FFFFFF", 0.9) if T.STYLE == "graphite" else
                 QColor(T.DP_RED if T.STYLE == "eva" else T.SAND))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, T.caps(text) if not mono else text)

    def paintEvent(self, _):
        dpr = self.devicePixelRatioF()
        want = QSize(round(self.width() * dpr), round(self.height() * dpr))
        if self._dirty or self._base is None or self._base.size() != want:
            self._render_base()
        with QPainter(self) as p:
            p.drawPixmap(0, 0, self._base)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            s_slot, d_slot = self._slots()
            if T.flat() and T.DETAILS:  # tick ruler along the top edge (outside the images)
                col = rgba(T.FAINT, 0.7)
                for i, x in enumerate(range(10, self.width() - 10, 10)):
                    hgt = 5 if i % 5 == 0 else 2
                    p.fillRect(QRectF(x, 0, 1, hgt), col if i % 5 else rgba(T.DP_RED if T.STYLE == "eva" else T.LAVENDER, 0.7))
            if self.src is None and self.dep is None:
                return
            if T.flat():  # corner brackets around each visible image
                col = QColor(T.DP_RED if T.STYLE == "eva" else T.LAVENDER)
                rects = []
                if self.mode == "side":
                    if self.src is not None:
                        rects.append(self._img_rect(self.src, s_slot).intersected(s_slot))
                    if self.dep is not None:
                        rects.append(self._img_rect(self.dep, d_slot).intersected(d_slot))
                else:
                    img = self.dep if (self.mode == "depth" and self.dep is not None) else self.src
                    slot = d_slot if self.mode == "depth" else s_slot
                    if img is not None:
                        rects.append(self._img_rect(img, slot).intersected(slot))
                p.save()
                p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
                p.setPen(QPen(col, 2))
                for r in rects:
                    k = min(16.0, r.width() / 6, r.height() / 6)
                    for cx, cy, dx, dy in ((r.left(), r.top(), 1, 1), (r.right(), r.top(), -1, 1),
                                           (r.left(), r.bottom(), 1, -1), (r.right(), r.bottom(), -1, -1)):
                        p.drawLine(QPointF(cx, cy), QPointF(cx + dx * k, cy))
                        p.drawLine(QPointF(cx, cy), QPointF(cx, cy + dy * k))
                p.restore()
            # labels
            if self.mode == "side":
                if self.src is not None:
                    r = self._img_rect(self.src, s_slot).intersected(s_slot)
                    self._pill(p, self.src_label, r.topLeft() + QPointF(8, 7))
                if self.dep is not None:
                    r = self._img_rect(self.dep, d_slot).intersected(d_slot)
                    self._pill(p, self.dep_label, r.topLeft() + QPointF(8, 7))
                    self._scale_bar(p, r)
            elif self.mode == "depth" and self.dep is not None:
                r = self._img_rect(self.dep, d_slot).intersected(d_slot)
                self._pill(p, self.dep_label, r.topLeft() + QPointF(8, 7))
                self._scale_bar(p, r)
            elif self.mode == "wipe":
                r = self._img_rect(self.src, s_slot) if self.src is not None else s_slot
                vis = r.intersected(s_slot)
                self._pill(p, self.src_label, vis.topLeft() + QPointF(8, 7))
                if self.dep is not None:
                    self._pill(p, "Depth", vis.topRight() + QPointF(-8, 7), align="tr")
                    self._scale_bar(p, vis)
                x = r.left() + r.width() * self.wipe
                p.setPen(QPen(rgba("#000000", 0.45), 4))
                p.drawLine(QPointF(x, vis.top()), QPointF(x, vis.bottom()))
                p.setPen(QPen(QColor("#FFFFFF"), 1.5))
                p.drawLine(QPointF(x, vis.top()), QPointF(x, vis.bottom()))
                c = QPointF(x, vis.center().y())
                p.setBrush(rgba("#FFFFFF", 0.92))
                p.setPen(QPen(rgba("#000000", 0.35), 1))
                p.drawEllipse(c, 9, 9)
                p.setPen(QPen(QColor("#111114"), 1.4))
                p.drawLine(c + QPointF(-4, 0), c + QPointF(-1.5, -2.5))
                p.drawLine(c + QPointF(-4, 0), c + QPointF(-1.5, 2.5))
                p.drawLine(c + QPointF(4, 0), c + QPointF(1.5, -2.5))
                p.drawLine(c + QPointF(4, 0), c + QPointF(1.5, 2.5))
            if self._readout:
                area = d_slot if self.mode != "wipe" else s_slot
                ir = self._img_rect(self.dep if self.dep is not None else self.src,
                                    area).intersected(area)
                self._pill(p, self._readout, ir.bottomRight() + QPointF(-8, -8), align="br",
                           mono=True, alpha=0.62)

    def _scale_bar(self, p, r: QRectF):
        """Turbo colour bar with distances (colour = inverse depth: near at the top)."""
        if self.near_m is None:
            return
        lut = turbo_lut()
        h = min(r.height() * 0.55, 220)
        bar = QRectF(r.right() - 16, r.top() + 44, 6, h)
        g = QLinearGradient(bar.topLeft(), bar.bottomLeft())
        for t in np.linspace(0, 1, 9):
            c = lut[int((1 - t) * 255)]
            g.setColorAt(float(t), QColor(int(c[0]), int(c[1]), int(c[2])))
        path = QPainterPath()
        path.addRoundedRect(bar, 3, 3)
        p.fillPath(path, g)
        p.setPen(QPen(rgba("#000000", 0.5), 1))
        p.drawPath(path)
        p.setFont(T.mono_font(7.5))
        fm = QFontMetricsF(p.font())
        # inverse-depth fractions: 1 -> near, 0.5 -> 2x near, 0.25 -> 4x, 0 -> infinity
        for t, frac in ((0.0, 1.0), (0.5, 0.5), (0.75, 0.25), (1.0, 0.0)):
            d = self.near_m / frac if frac > 0 else None
            txt = "\u221e" if d is None else (f"{d:.1f} m" if d < 100 else f"{d:.0f} m")
            y = bar.top() + t * bar.height()
            w = fm.horizontalAdvance(txt)
            tr = QRectF(bar.left() - w - 10, y - fm.height() / 2 - 1, w + 6, fm.height() + 2)
            pp = QPainterPath()
            pp.addRoundedRect(tr, 3, 3)
            p.fillPath(pp, rgba("#000000", 0.45))
            p.setPen(rgba("#FFFFFF", 0.9))
            p.drawText(tr, Qt.AlignmentFlag.AlignCenter, txt)

    # ---- interaction --------------------------------------------------------------------
    def _hover_pos(self, pos: QPointF):
        """(x, y) in source pixels + the image fraction, from whichever pane is under pos."""
        s_slot, d_slot = self._slots()
        for img, slot in ((self.src, s_slot), (self.dep, d_slot)):
            if img is None or not slot.contains(pos):
                continue
            r = self._img_rect(img, slot)
            if r.contains(pos):
                return (pos.x() - r.left()) / r.width(), (pos.y() - r.top()) / r.height()
        return None

    def mouseMoveEvent(self, e):
        pos = e.position()
        if self._drag is not None:
            kind, start, val = self._drag
            if kind == "wipe":
                s_slot, _ = self._slots()
                r = self._img_rect(self.src, s_slot)
                self.wipe = max(0.0, min(1.0, (pos.x() - r.left()) / max(1, r.width())))
            else:
                self.pan = self._clamp_pan(val + (pos - start))
            self._dirty = True
            self.update()
        self._update_readout(pos)

    def _update_readout(self, pos):
        frac = self._hover_pos(pos)
        if frac is None or self.depth_small is None:
            if self._readout:
                self._readout = ""
                self.update()
            return
        fx, fy = frac
        dh, dw = self.depth_small.shape
        d = float(self.depth_small[min(dh - 1, int(fy * dh)), min(dw - 1, int(fx * dw))])
        fh, fw = self.full_size or (dh, dw)
        dist = "sky / infinite" if not np.isfinite(d) else f"{d:.2f} m"
        self._readout = f"x {int(fx * fw)}  y {int(fy * fh)}  \u00b7  {dist}"
        self.update()

    def leaveEvent(self, _):
        self._readout = ""
        self.update()

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        self._wipe_before = self.wipe
        if self.mode == "wipe":
            s_slot, _ = self._slots()
            r = self._img_rect(self.src, s_slot)
            near = abs(e.position().x() - (r.left() + r.width() * self.wipe)) < 14
            if near or not self.zoom_1to1:
                self._drag = ("wipe", e.position(), None)
                self.mouseMoveEvent(e)
                return
        if self.zoom_1to1:
            self._drag = ("pan", e.position(), QPointF(self.pan))
            self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseReleaseEvent(self, _):
        self._drag = None
        self.unsetCursor()

    def _clamp_pan(self, pan: QPointF) -> QPointF:
        """Keep at least a quarter of the zoomed image inside its pane."""
        s_slot, _ = self._slots()
        old = self.pan
        self.pan = QPointF(0, 0)
        r = self._img_rect(self.src if self.src is not None else self.dep, s_slot)
        self.pan = old
        mx = max(0.0, (r.width() - s_slot.width()) / 2 + s_slot.width() * 0.75)
        my = max(0.0, (r.height() - s_slot.height()) / 2 + s_slot.height() * 0.75)
        return QPointF(max(-mx, min(mx, pan.x())), max(-my, min(my, pan.y())))

    def mouseDoubleClickEvent(self, e):
        self.wipe = getattr(self, "_wipe_before", self.wipe)  # a double-click is not a wipe drag
        self._drag = None
        self.set_zoom(1.0 if self.zoom > 1.0 else 2.0, e.position())

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            steps = [1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 8.0]
            up = e.angleDelta().y() > 0
            cur = min(range(len(steps)), key=lambda i: abs(steps[i] - self.zoom))
            self.set_zoom(steps[max(0, min(len(steps) - 1, cur + (1 if up else -1)))],
                          e.position())
            return
        self.wheel_step.emit(-1 if e.angleDelta().y() > 0 else 1)


# =================================================================== Evangelion theme pieces
def draw_cross(p: QPainter, c: QPointF, size: float, colour, glow=True):
    """Thin cross of light (End of Evangelion 'done' marker)."""
    col = QColor(colour)
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    if glow:
        p.setPen(QPen(rgba(col, 0.25), 3.2))
        p.drawLine(QPointF(c.x(), c.y() - size), QPointF(c.x(), c.y() + size * 1.25))
        p.drawLine(QPointF(c.x() - size * 0.7, c.y() - size * 0.3), QPointF(c.x() + size * 0.7, c.y() - size * 0.3))
    p.setPen(QPen(col, 1.2))
    p.drawLine(QPointF(c.x(), c.y() - size), QPointF(c.x(), c.y() + size * 1.25))
    p.drawLine(QPointF(c.x() - size * 0.7, c.y() - size * 0.3), QPointF(c.x() + size * 0.7, c.y() - size * 0.3))
    p.restore()


_HEX = {}


def hex_tile(colour: str) -> QPixmap:
    if colour not in _HEX:
        w, h = 28, 48.5
        pm = QPixmap(56, 97)
        pm.fill(Qt.GlobalColor.transparent)
        with QPainter(pm) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.scale(2, 2)
            p.setPen(QPen(QColor(colour), 0.8))
            poly = QPolygonF([QPointF(14, 0), QPointF(28, 8.08), QPointF(28, 24.25), QPointF(14, 32.33),
                              QPointF(0, 24.25), QPointF(0, 8.08), QPointF(14, 0)])
            p.drawPolyline(poly)
            p.drawLine(QPointF(14, 32.33), QPointF(14, h))
        pm.setDevicePixelRatio(2)
        _HEX[colour] = pm
    return _HEX[colour]


class Deco(QWidget):
    """Themed background for header / footer / panels: graphite = flat panel colour; Eva = black
    + hex grid, registration marks, panel IDs, scan lines; End of Eva = night sky, stars, red sea."""

    def __init__(self, role: str, pid: str = "", parent=None):
        super().__init__(parent)
        self.role, self.pid = role, pid
        rnd = random.Random({"header": 3, "footer": 5, "queue": 7, "inspector": 11}.get(role, 13))
        self._stars = [(rnd.random(), rnd.random(), rnd.choice((0.8, 1.0, 1.0, 1.5)), rnd.random())
                       for _ in range(70 if role == "header" else 40)]
        self._tw = 0.0
        self._twinkle = QTimer(self, interval=140, timeout=self._tick)

    def set_twinkle(self, on: bool):
        if on:
            self._twinkle.start()
        else:
            self._twinkle.stop()

    def _tick(self):
        self._tw += 0.14
        self.update()

    def paintEvent(self, _):
        with QPainter(self) as p:
            r = QRectF(self.rect())
            st = T.STYLE
            if st == "graphite":
                p.fillRect(r, QColor(T.PANEL if self.role in ("header", "footer", "queue", "inspector") else T.BG))
                return
            if st == "eva":
                p.fillRect(r, QColor("#000000"))
                if self.role in ("queue", "inspector", "centre") and T.DETAILS:
                    p.setOpacity(0.55)
                    p.drawTiledPixmap(self.rect(), hex_tile(T.HEXC))
                    p.setOpacity(1)
                if self.role == "header":
                    if T.DETAILS:
                        for y in range(0, self.height(), 3):
                            p.fillRect(QRectF(0, y, r.width(), 1), rgba(T.DP_RED, 0.045))
                    p.fillRect(QRectF(0, r.bottom() - 1, r.width(), 2), QColor(T.DP_RED))
                elif self.role == "footer":
                    p.fillRect(QRectF(0, 0, r.width(), 2), QColor(T.DP_RED))
                elif T.DETAILS and self.role in ("queue", "inspector"):
                    p.setPen(QPen(rgba(T.FAINT, 0.8), 1))
                    for (x, y) in ((4, 4), (r.width() - 11, r.height() - 11)):
                        p.drawLine(QPointF(x + 3.5, y), QPointF(x + 3.5, y + 7))
                        p.drawLine(QPointF(x, y + 3.5), QPointF(x + 7, y + 3.5))
                    if self.pid:
                        f = T.mono_font(6.5)
                        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.4)
                        p.setFont(f)
                        p.setPen(rgba(T.FAINT, 0.9))
                        fm = QFontMetricsF(f)
                        p.drawText(QPointF(r.width() - fm.horizontalAdvance(self.pid) - 18, r.height() - 5), self.pid)
                return
            # ---- End of Evangelion
            if self.role == "header":
                g = QLinearGradient(r.topLeft(), r.bottomLeft())
                g.setColorAt(0, QColor("#1B1A6E"))
                g.setColorAt(0.6, QColor("#3A2F8F"))
                g.setColorAt(1, QColor("#6E489F"))
                p.fillRect(r, g)
                self._stars_paint(p, r, 0.85)
                h = QLinearGradient(r.topLeft(), r.topRight())
                for at, c in ((0, "#3B2F8F"), (0.35, "#C87BB4"), (0.55, "#F6B3A0"), (0.8, "#E8505B"), (1, "#7D3337")):
                    h.setColorAt(at, QColor(c))
                p.fillRect(QRectF(0, r.bottom() - 2, r.width(), 3), h)
                if T.DETAILS:
                    draw_cross(p, QPointF(r.width() * 0.47, r.height() * 0.42), 6, T.CROSS)
                    p.setOpacity(0.5)
                    draw_cross(p, QPointF(r.width() * 0.53, r.height() * 0.30), 4, T.CROSS)
                    p.setOpacity(1)
            elif self.role == "footer":
                g = QLinearGradient(r.topLeft(), r.bottomLeft())
                g.setColorAt(0, QColor("#4A1A2A"))
                g.setColorAt(0.6, QColor("#6E2836"))
                g.setColorAt(1, QColor("#9A3F4B"))
                p.fillRect(r, g)
                sand = QLinearGradient(QPointF(0, r.bottom() - 5), QPointF(0, r.bottom()))
                sand.setColorAt(0, QColor("#F6C1AD"))
                sand.setColorAt(1, QColor(T.SAND))
                p.fillRect(QRectF(0, r.bottom() - 5, r.width(), 5), sand)
                if T.DETAILS:  # a few dark monolith shards at the edges
                    p.setRenderHint(QPainter.RenderHint.Antialiasing)
                    for x, w, h, a in ((6, 11, 30, -8), (23, 7, 17, 6), (r.width() - 22, 12, 26, 7), (r.width() - 39, 7, 14, -5)):
                        p.save()
                        p.translate(x + w / 2, r.bottom() - 5)
                        p.rotate(a)
                        p.fillRect(QRectF(-w / 2, -h, w, h), rgba("#3B3F55", 0.55))
                        p.restore()
            else:
                p.fillRect(r, QColor(T.PANEL if self.role != "centre" else T.BG))
                if T.DETAILS:
                    self._stars_paint(p, r, 0.35)

    def _stars_paint(self, p, r, alpha):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        for i, (x, y, s, ph) in enumerate(self._stars):
            if self.role == "header" and x > 0.62:
                continue
            a = alpha * (0.55 + 0.45 * math.sin(self._tw * (0.6 + ph) + ph * 6.28)) if self._twinkle.isActive() else alpha * (0.5 + 0.5 * ph)
            p.setBrush(rgba("#FFFFFF", max(0.05, a)))
            p.drawEllipse(QPointF(x * r.width(), y * r.height()), s * 0.6, s * 0.6)


def load_logo(height_px: int, dpr: float) -> QPixmap | None:
    """The user's own NERV logo file (assets/logo/nerv_logo.png); None if absent."""
    f = Path(__file__).resolve().parent / "assets" / "logo" / "nerv_logo.png"
    if not f.exists():
        return None
    img = QImage(str(f))
    if img.isNull():
        return None
    # crop transparent margins once
    xs = ys = None
    small = img.scaled(200, 200, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    pts = [(x, y) for y in range(small.height()) for x in range(small.width())
           if small.pixelColor(x, y).alpha() > 30]
    if pts:
        k = img.width() / small.width()
        x0, x1 = min(a for a, _ in pts) * k, (max(a for a, _ in pts) + 1) * k
        y0, y1 = min(b for _, b in pts) * k, (max(b for _, b in pts) + 1) * k
        img = img.copy(int(x0), int(y0), int(x1 - x0), int(y1 - y0))
    out = QPixmap.fromImage(img.scaledToHeight(round(height_px * dpr), Qt.TransformationMode.SmoothTransformation))
    out.setDevicePixelRatio(dpr)
    return out


class Brand(QWidget):
    """Header brand for the Eva themes: NERV logo + compressed serif 'DEPTH PRO 2' (+ barcode)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._logo = None
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)

    def sizeHint(self):
        return QSize(300, 40)

    def paintEvent(self, _):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            h = self.height()
            dpr = self.devicePixelRatioF()
            if self._logo is None or abs(self._logo.height() / dpr - (h - 6)) > 1:
                self._logo = load_logo(max(10, h - 6), dpr) or QPixmap()
            x = 0.0
            if not self._logo.isNull():
                p.drawPixmap(QPointF(0, 3), self._logo)
                x = self._logo.width() / dpr + 10
            eva = T.STYLE == "eva"
            f = T.serif_font(h * 0.62, 100)
            fm = QFontMetricsF(f)
            title = "DEPTH PRO 2"
            sx = 0.74  # mechanical compression
            tw = fm.horizontalAdvance(title) * sx
            if eva:
                block = chamfer_path(QRectF(x, 4, tw + 34, h - 8), slant=12)
                p.fillPath(block, QColor(T.DP_RED))
            p.save()
            p.translate(x + (11 if eva else 0), h / 2 + fm.ascent() * 0.36)
            p.scale(sx, 1)
            p.setFont(f)
            if not eva:
                p.setPen(rgba(T.SAND, 0.25))
                p.drawText(QPointF(0, 1.5), title)
            p.setPen(QColor(T.ACCENT_TEXT if eva else T.SAND))
            p.drawText(QPointF(0, 0), title)
            p.restore()
            x += tw + (40 if eva else 14)
            if eva and T.DETAILS:  # barcode strip
                col = rgba(T.DP_RED, 0.55)
                pattern = [1, 2, 1, 1, 3, 1, 2, 2, 1, 3, 1, 1, 2, 1, 1, 2, 3, 1]
                xx = x
                for i, w in enumerate(pattern):
                    if i % 2 == 0:
                        p.fillRect(QRectF(xx, h / 2 - 8, w, 16), col)
                    xx += w + 1
            self.setMinimumWidth(int(x + (60 if eva else 0)))


_SEG = {  # segments a b c d e f g
    "0": "abcdef", "1": "bc", "2": "abged", "3": "abgcd", "4": "fgbc", "5": "afgcd", "6": "afgedc",
    "7": "abc", "8": "abcdefg", "9": "abcdfg", "-": "g", " ": ""}


class SevenSeg(QWidget):
    """7-segment readout (render time left), drawn as polygons with a soft glow."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.text = "--:--.--"
        self.colour = None
        self.caption = ""
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_text(self, t, colour=None, caption=""):
        if (t, colour, caption) != (self.text, self.colour, self.caption):
            self.text, self.colour, self.caption = t, colour, caption
            self.update()

    def sizeHint(self):
        return QSize(150, 32)

    def _digit(self, p, x, y, w, h, ch, col):
        t = max(2.0, w * 0.18)
        segs = _SEG.get(ch, "")
        m = h / 2
        geo = {"a": (x + t * 0.6, y, w - t * 1.2, t, "h"), "d": (x + t * 0.6, y + h - t, w - t * 1.2, t, "h"),
               "g": (x + t * 0.6, y + m - t / 2, w - t * 1.2, t, "h"),
               "f": (x, y + t * 0.6, t, m - t * 0.9, "v"), "b": (x + w - t, y + t * 0.6, t, m - t * 0.9, "v"),
               "e": (x, y + m + t * 0.3, t, m - t * 0.9, "v"), "c": (x + w - t, y + m + t * 0.3, t, m - t * 0.9, "v")}
        for k, (sx, sy, sw, sh, o) in geo.items():
            on = k in segs
            c = col if on else rgba(col, 0.08)
            if o == "h":
                poly = QPolygonF([QPointF(sx, sy + sh / 2), QPointF(sx + sh / 2, sy), QPointF(sx + sw - sh / 2, sy),
                                  QPointF(sx + sw, sy + sh / 2), QPointF(sx + sw - sh / 2, sy + sh), QPointF(sx + sh / 2, sy + sh)])
            else:
                poly = QPolygonF([QPointF(sx + sw / 2, sy), QPointF(sx + sw, sy + sw / 2), QPointF(sx + sw, sy + sh - sw / 2),
                                  QPointF(sx + sw / 2, sy + sh), QPointF(sx, sy + sh - sw / 2), QPointF(sx, sy + sw / 2)])
            if on:
                p.setPen(QPen(rgba(col, 0.25), 3))
                p.setBrush(c)
            else:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(c)
            p.drawPolygon(poly)

    def paintEvent(self, _):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            col = QColor(self.colour or (T.DP_RED if T.STYLE == "eva" else T.SAND))
            h = self.height() - 8
            w = h * 0.52
            cap_f = T.ui_font(6.5, 700)
            cap_f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.2)
            fm = QFontMetricsF(cap_f)
            x = 2.0
            if self.caption:
                p.setFont(cap_f)
                p.setPen(QColor(T.LABEL if T.STYLE == "eva" else T.LAVENDER))
                for i, line in enumerate(self.caption.split("\n")):
                    p.drawText(QPointF(x, 4 + fm.ascent() + i * fm.height()), line)
                x += max(fm.horizontalAdvance(l) for l in self.caption.split("\n")) + 8
            y = 4.0
            for ch in self.text:
                if ch in ":.":
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(col)
                    d = max(2.0, w * 0.2)
                    if ch == ":":
                        p.drawRect(QRectF(x + 1, y + h * 0.28, d, d))
                        p.drawRect(QRectF(x + 1, y + h * 0.66, d, d))
                    else:
                        p.drawRect(QRectF(x + 1, y + h - d, d, d))
                    x += d + 4
                else:
                    small = False
                    self._digit(p, x, y, w, h, ch, col)
                    x += w + 4
            need = int(x + 2)
            if self.minimumWidth() != need:
                self.setMinimumWidth(need)


class TitleCard(QWidget):
    """Full-window title card when the queue finishes (black + compressed serif, or EoE sky)."""

    def __init__(self, parent):
        super().__init__(parent)
        self.lines = ("", "", "")
        self.setVisible(False)
        self._fx = QGraphicsOpacityEffect(self)
        self.setGraphicsEffect(self._fx)
        self._anim = QPropertyAnimation(self._fx, b"opacity", self)
        self._hide = QTimer(self, singleShot=True, timeout=self._out)
        self._logo = None

    def show_card(self, small, big, foot, secs=1.6):
        self.lines = (small, big, foot)
        self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.setVisible(True)
        self._anim.stop()
        if T.STYLE == "eoe":
            self._fx.setOpacity(0.0)
            self._anim.setDuration(450)
            self._anim.setStartValue(0.0)
            self._anim.setEndValue(1.0)
            self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._anim.start()
        else:
            self._fx.setOpacity(1.0)  # hard cut, like the show's cards
        self._hide.start(int(secs * 1000))

    def _out(self):
        if T.STYLE == "eoe":
            self._anim.stop()
            self._anim.setDuration(600)
            self._anim.setStartValue(1.0)
            self._anim.setEndValue(0.0)
            self._anim.finished.connect(self._done)
            self._anim.start()
        else:
            self.setVisible(False)

    def _done(self):
        try:
            self._anim.finished.disconnect(self._done)
        except (RuntimeError, TypeError):
            pass
        self.setVisible(False)

    def mousePressEvent(self, _):
        self._hide.stop()
        self.setVisible(False)

    def paintEvent(self, _):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            r = QRectF(self.rect())
            if T.STYLE == "eoe":
                sky = QRectF(0, 0, r.width(), r.height() * 0.80)
                g = QLinearGradient(sky.topLeft(), sky.bottomLeft())
                for at, c in ((0, "#1B1A6E"), (0.6, "#4A3A9A"), (1, "#B07AB0")):
                    g.setColorAt(at, QColor(c))
                p.fillRect(sky, g)
                sea = QRectF(0, sky.bottom(), r.width(), r.height() * 0.13)
                g2 = QLinearGradient(sea.topLeft(), sea.bottomLeft())
                g2.setColorAt(0, QColor("#C4545A"))
                g2.setColorAt(1, QColor("#E8686A"))
                p.fillRect(sea, g2)
                p.fillRect(QRectF(0, sea.bottom(), r.width(), r.height() - sea.bottom()), QColor(T.SAND))
                rnd = random.Random(9)
                p.setPen(Qt.PenStyle.NoPen)
                for _ in range(160):
                    p.setBrush(rgba("#FFFFFF", rnd.uniform(0.2, 0.9)))
                    p.drawEllipse(QPointF(rnd.random() * r.width(), rnd.random() * r.height() * 0.72),
                                  rnd.choice((0.6, 0.8, 1.1)), rnd.choice((0.6, 0.8, 1.1)))
                ink = QColor(T.SAND)
            else:
                p.fillRect(r, QColor("#000000"))
                ink = QColor("#FFFFFF")
            dpr = self.devicePixelRatioF()
            lh = round(min(r.height() * 0.12, 120))
            if self._logo is None or abs(self._logo.height() / dpr - lh) > 1:
                self._logo = load_logo(lh, dpr) or QPixmap()
            if not self._logo.isNull():
                p.drawPixmap(QPointF(r.width() - self._logo.width() / dpr - lh * 0.4, lh * 0.4), self._logo)
            x0 = r.width() * 0.09
            big_px = min(r.height() * 0.2, r.width() * 0.1)
            y = r.height() * (0.14 if T.STYLE == "eoe" else 0.30)
            small, big, foot = self.lines
            for text, px, sx in ((small, big_px * 0.32, 0.72), *[(b, big_px, 0.62) for b in big.split("\n")],
                                 (foot, big_px * 0.42, 0.7)):
                if not text:
                    continue
                f = T.serif_font(px, 100)
                fm = QFontMetricsF(f)
                y += fm.ascent() * 0.98
                if T.STYLE == "eoe" and text == foot:
                    w = fm.horizontalAdvance(text) * sx
                    p.fillRect(QRectF(x0 - 14, y - fm.ascent() - 6, w + 28, fm.height() + 12), rgba(T.BG, 0.62))
                p.save()
                p.translate(x0, y)
                p.scale(sx, 1)
                p.setFont(f)
                p.setPen(ink)
                p.drawText(QPointF(0, 0), text)
                p.restore()
                y += fm.descent() * 0.4 + px * 0.06


class Lamps(QWidget):
    """Pre-render checks: GPU memory / output folder / lens. ok | warn | fail per lamp."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.states = [("ok", ""), ("ok", ""), ("ok", "")]
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_states(self, states):
        self.states = states
        sym = {"ok": "\u2713", "warn": "\u25B2"}
        self.setToolTip("Pre-render checks\n" + "\n".join(
            f"{sym.get(s, chr(0x2715))} {t}" for s, t in states))
        self.update()

    def sizeHint(self):
        return QSize(120, 26)

    def paintEvent(self, _):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            ok = sum(1 for s, _ in self.states if s == "ok")
            if T.STYLE == "eoe":  # night backing chip over the red sea
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(rgba(T.BG, 0.82))
                p.drawRoundedRect(QRectF(self.rect()).adjusted(0, 2, 0, -2), 3, 3)
                p.translate(6, 0)
            f = T.ui_font(7.5, 700)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 1.0)
            p.setFont(f)
            fm = QFontMetricsF(f)
            lab = f"CHECKS {ok}/3"
            col_ok = QColor(T.OK)
            p.setPen(col_ok if ok == 3 else QColor(T.WARN if all(s != "fail" for s, _ in self.states) else T.ERR))
            p.drawText(QPointF(0, self.height() / 2 + fm.ascent() / 2 - 1), lab)
            x = fm.horizontalAdvance(lab) + 8
            cy = self.height() / 2
            for s, _ in self.states:
                c = QColor({"ok": T.OK, "warn": T.WARN}.get(s, T.ERR))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(c)
                if s == "ok":
                    p.drawEllipse(QPointF(x + 4, cy), 3.6, 3.6)
                elif s == "warn":
                    p.drawPolygon(QPolygonF([QPointF(x + 4, cy - 4.5), QPointF(x + 8.5, cy + 3.5), QPointF(x - 0.5, cy + 3.5)]))
                else:
                    p.drawPolygon(QPolygonF([QPointF(x + 4, cy - 4.5), QPointF(x + 8.5, cy), QPointF(x + 4, cy + 4.5), QPointF(x - 0.5, cy)]))
                x += 13
            self.setMinimumWidth(int(x + (14 if T.STYLE == "eoe" else 2)))


class SpeedGraph(QWidget):
    """Tiny render-speed history (fps over time), like the show's sync graphs."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.samples: list[float] = []
        self.setFixedSize(86, 26)

    def add(self, v):
        self.samples.append(v)
        self.samples = self.samples[-90:]
        self.update()

    def clear(self):
        self.samples = []
        self.update()

    def paintEvent(self, _):
        with QPainter(self) as p:
            r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
            p.setPen(QPen(QColor(T.LINE), 1))
            p.drawRect(r)
            for i in range(1, 4):
                p.drawLine(QPointF(r.left() + r.width() * i / 4, r.top()), QPointF(r.left() + r.width() * i / 4, r.bottom()))
            if len(self.samples) < 2:
                return
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            hi = max(self.samples) * 1.15 or 1
            n = len(self.samples)
            pts = [QPointF(r.left() + r.width() * i / max(1, n - 1), r.bottom() - 2 - (r.height() - 4) * v / hi)
                   for i, v in enumerate(self.samples)]
            p.setPen(QPen(QColor(T.OK), 1.3))
            p.drawPolyline(QPolygonF(pts))


class HazardBanner(QWidget):
    """Real warnings only: hazard stripes (Eva) or a calm bordered strip with a diamond (EoE)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.text = ""
        self.setVisible(False)
        self.setFixedHeight(46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click to dismiss")
        self._t = QTimer(self, singleShot=True, timeout=lambda: self.setVisible(False))

    def show_text(self, text, secs=12):
        self.text = text
        self.setVisible(True)
        self.update()
        self._t.start(int(secs * 1000))

    def mousePressEvent(self, _):
        self.setVisible(False)

    def paintEvent(self, _):
        with QPainter(self) as p:
            r = QRectF(self.rect())
            col = QColor(T.ERR)
            p.fillRect(r, QColor(T.BG))
            if T.STYLE == "eva":
                p.save()
                for band in (QRectF(0, 0, r.width(), 7), QRectF(0, r.height() - 7, r.width(), 7)):
                    p.setClipRect(band)
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(col)
                    x = -20.0
                    while x < r.width() + 20:
                        p.drawPolygon(QPolygonF([QPointF(x, band.bottom()), QPointF(x + 7, band.top()),
                                                 QPointF(x + 14, band.top()), QPointF(x + 7, band.bottom())]))
                        x += 14
                p.restore()
            else:
                p.setPen(QPen(col, 1.5))
                p.drawRect(r.adjusted(1, 1, -1, -1))
            f = T.ui_font(10.5, 800)
            f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.0)
            p.setFont(f)
            p.setPen(col)
            head = "WARNING" if T.STYLE == "eva" else "\u25C6  ATTENTION"
            fm = QFontMetricsF(f)
            p.drawText(QRectF(14, 0, 200, r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, head)
            p.setFont(T.mono_font(8.5))
            p.drawText(QRectF(28 + fm.horizontalAdvance(head), 0, r.width() - 60 - fm.horizontalAdvance(head), r.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap, self.text)


class Hatch(QWidget):
    """Small diagonal-hatched block (Eva detail next to the render button)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedWidth(30)

    def paintEvent(self, _):
        with QPainter(self) as p:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setClipRect(self.rect())
            p.setPen(QPen(rgba(T.DP_RED, 0.4), 2))
            for x in range(-self.height(), self.width() + 4, 7):
                p.drawLine(QPointF(x, self.height()), QPointF(x + self.height(), 0))
