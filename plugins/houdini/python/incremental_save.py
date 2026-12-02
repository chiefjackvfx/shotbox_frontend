# Houdini 22.0 shelf tool
# Incremental Version Up with an animated Longhouse mascot.

import os
import re
import math
import hou

from PySide6 import QtCore, QtGui, QtWidgets


def _open_version_browser_from_shelf():
    try:
        import browser_version
        browser_version.show_version_browser()
    except Exception as error:
        hou.ui.displayMessage(
            "Unable to open Version Browser:\n{}: {}".format(
                type(error).__name__, error
            ),
            title="Version Up"
        )


def _show_version_success(new_filename):
    dialog = VersionUpSuccessDialog(new_filename, hou.qt.mainWindow())
    dialog.exec()


# -----------------------------------------------------------------------------
# Animated Longhouse character: item held overhead, Zelda-style
# -----------------------------------------------------------------------------

class VersionUpCharacter(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super(VersionUpCharacter, self).__init__(parent)
        self.setFixedSize(180, 164)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.phase = 0.0

        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self._tick)
        self.timer.start()

    def _tick(self):
        self.phase += 0.075
        self.update()

    def showEvent(self, event):
        super(VersionUpCharacter, self).showEvent(event)
        if not self.timer.isActive():
            self.timer.start()

    def hideEvent(self, event):
        self.timer.stop()
        super(VersionUpCharacter, self).hideEvent(event)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)

        orange = QtGui.QColor("#FF6600")
        dark = QtGui.QColor("#39333D")
        white = QtGui.QColor("#FFFFFF")
        gold = QtGui.QColor("#FFD45A")
        glow = QtGui.QColor("#FFB52E")

        bob = math.sin(self.phase * 2.0) * 1.5
        body_top = 82.0 + bob
        body_bottom = body_top + 43.0

        limb_pen = QtGui.QPen(dark, 4.0)
        limb_pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        limb_pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)

        # Legs and shoes.
        painter.setPen(limb_pen)
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawLine(QtCore.QPointF(48, body_bottom - 3), QtCore.QPointF(39, 145))
        painter.drawLine(QtCore.QPointF(73, body_bottom - 3), QtCore.QPointF(83, 145))
        painter.setPen(QtGui.QPen(dark, 1.0))
        painter.setBrush(orange)
        painter.drawRoundedRect(QtCore.QRectF(31, 141, 17, 8), 3, 3)
        painter.drawRoundedRect(QtCore.QRectF(79, 141, 17, 8), 3, 3)

        # Raised arms, reaching up to hold the item.
        painter.setPen(limb_pen)
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        left_arm = QtGui.QPainterPath()
        left_arm.moveTo(39, body_top + 13)
        left_arm.cubicTo(22, body_top + 2, 30, 48, 58, 42)
        painter.drawPath(left_arm)

        right_arm = QtGui.QPainterPath()
        right_arm.moveTo(78, body_top + 13)
        right_arm.cubicTo(98, body_top + 2, 91, 48, 69, 42)
        painter.drawPath(right_arm)

        # Orange body.
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(orange)
        painter.drawRoundedRect(QtCore.QRectF(35, body_top, 48, 43), 3, 3)

        # White spiral mark.
        spiral = QtGui.QPainterPath()
        spiral.moveTo(42, body_top + 12)
        spiral.cubicTo(50, body_top + 4, 65, body_top + 5, 72, body_top + 13)
        spiral.cubicTo(78, body_top + 21, 73, body_top + 31, 65, body_top + 32)
        spiral.cubicTo(56, body_top + 34, 48, body_top + 27, 51, body_top + 21)
        spiral.cubicTo(53, body_top + 16, 61, body_top + 16, 64, body_top + 21)
        spiral.cubicTo(66, body_top + 24, 62, body_top + 27, 59, body_top + 25)
        spiral_pen = QtGui.QPen(white, 3.2)
        spiral_pen.setCapStyle(QtCore.Qt.PenCapStyle.RoundCap)
        spiral_pen.setJoinStyle(QtCore.Qt.PenJoinStyle.RoundJoin)
        painter.setPen(spiral_pen)
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
        painter.drawPath(spiral)

        # Hands under the item.
        painter.setPen(QtGui.QPen(dark, 1.0))
        painter.setBrush(white)
        painter.drawEllipse(QtCore.QRectF(52, 36, 10, 10))
        painter.drawEllipse(QtCore.QRectF(66, 36, 10, 10))

        # Glowing item held overhead, gently bobbing and sparkling.
        item_bob = math.sin(self.phase * 2.4) * 2.0
        cx, cy = 64.0, 20.0 + item_bob

        glow.setAlpha(65 + int((math.sin(self.phase * 3.0) + 1.0) * 35))
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(QtCore.QRectF(cx - 20, cy - 20, 40, 40))

        painter.setPen(QtGui.QPen(dark, 1.4))
        painter.setBrush(gold)
        diamond = QtGui.QPolygonF([
            QtCore.QPointF(cx, cy - 13),
            QtCore.QPointF(cx + 11, cy),
            QtCore.QPointF(cx, cy + 13),
            QtCore.QPointF(cx - 11, cy),
        ])
        painter.drawPolygon(diamond)

        painter.setPen(QtGui.QPen(white, 2.0))
        painter.drawLine(QtCore.QPointF(cx, cy - 8), QtCore.QPointF(cx, cy + 7))
        painter.drawLine(QtCore.QPointF(cx - 6, cy - 1), QtCore.QPointF(cx + 5, cy - 1))

        # Small sparkle marks.
        painter.setPen(QtGui.QPen(gold, 2.0))
        for sx, sy, scale in ((24, 22, 1.0), (105, 26, 0.8), (104, 65, 0.65)):
            pulse = 1.0 + 0.25 * math.sin(self.phase * 3.0 + sx)
            size = 4.0 * scale * pulse
            painter.drawLine(QtCore.QPointF(sx - size, sy), QtCore.QPointF(sx + size, sy))
            painter.drawLine(QtCore.QPointF(sx, sy - size), QtCore.QPointF(sx, sy + size))

        painter.end()


class VersionUpSuccessDialog(QtWidgets.QDialog):
    def __init__(self, filename, parent=None):
        super(VersionUpSuccessDialog, self).__init__(parent)
        self.setWindowTitle("Version Up Complete")
        self.setModal(True)
        self.setWindowFlags(
            QtCore.Qt.WindowType.Dialog
            | QtCore.Qt.WindowType.WindowTitleHint
            | QtCore.Qt.WindowType.WindowCloseButtonHint
        )
        self.setStyleSheet("""
            QDialog { background: #30343A; color: #F2F2F2; }
            QLabel#Heading { color: #F2F2F2; font-size: 16px; font-weight: 600; }
            QLabel#Filename {
                color: #FFB36B; font-size: 13px; font-weight: 600;
                padding: 5px 8px; background: #414750; border-radius: 5px;
            }
            QLabel#Subheading { color: #B8BEC7; font-size: 11px; }
            QPushButton {
                color: #F2F2F2; background: #484E57;
                border: 1px solid #626A75; border-radius: 5px;
                padding: 7px 22px; min-width: 70px;
            }
            QPushButton:hover { background: #59636F; border-color: #FF8A36; }
        """)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.setSpacing(7)

        heading = QtWidgets.QLabel("This file has versioned up to")
        heading.setObjectName("Heading")
        heading.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(heading)

        self.character = VersionUpCharacter(self)
        layout.addWidget(self.character, 0, QtCore.Qt.AlignmentFlag.AlignCenter)

        name_label = QtWidgets.QLabel(filename)
        name_label.setObjectName("Filename")
        name_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        name_label.setTextInteractionFlags(
            QtCore.Qt.TextInteractionFlag.TextSelectableByMouse
        )
        layout.addWidget(name_label)

        subheading = QtWidgets.QLabel("Your new version is now the active HIP file.")
        subheading.setObjectName("Subheading")
        subheading.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(subheading)

        buttons = QtWidgets.QHBoxLayout()
        buttons.addStretch(1)
        version_control_button = QtWidgets.QPushButton("Open Version Control")
        version_control_button.clicked.connect(self.open_version_control)
        buttons.addWidget(version_control_button)

        ok_button = QtWidgets.QPushButton("OK")
        ok_button.clicked.connect(self.accept)
        buttons.addWidget(ok_button)
        layout.addLayout(buttons)

        self.setFixedWidth(390)
        self.adjustSize()

    def open_version_control(self):
        self.accept()
        QtCore.QTimer.singleShot(0, _open_version_browser_from_shelf)


# -----------------------------------------------------------------------------
# Incremental save
# -----------------------------------------------------------------------------

def incremental_save():
    try:
        current_path = hou.hipFile.path()
        if not current_path:
            hou.ui.displayMessage("Save the HIP file once before using Version Up.")
            return None

        current_path = os.path.abspath(current_path)
        directory = os.path.dirname(current_path)
        filename = os.path.basename(current_path)
        name, extension = os.path.splitext(filename)

        if extension.lower() not in (".hip", ".hiplc", ".hipnc"):
            hou.ui.displayMessage("Unsupported Houdini file extension.")
            return None

        match = re.match(r"^(.+)_([vV])(\d+)$", name)
        if not match:
            hou.ui.displayMessage(
                "Filename must end in _v001, for example shot_v001.hip."
            )
            return None

        base_name, marker, digits = match.groups()
        version = int(digits) + 1
        padding = max(3, len(digits))

        while True:
            new_filename = "{}_{}{}{}".format(
                base_name, marker, str(version).zfill(padding), extension
            )
            save_path = os.path.join(directory, new_filename)
            if not os.path.exists(save_path):
                break
            version += 1

        hou.hipFile.save(save_path)

        # The success popup is intentionally the only normal success feedback.
        _show_version_success(new_filename)
        return save_path

    except Exception as error:
        hou.ui.displayMessage(
            "Version Up failed:\n{}: {}".format(type(error).__name__, error),
            title="Incremental Save"
        )
        return None


if __name__ == "__main__":
    incremental_save()
