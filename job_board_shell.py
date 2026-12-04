"""Host the standalone desktop/window-menu.js in the existing private board page.

The two shell assets are vendored from shotbox_boards/desktop, not imported
from a sibling checkout. No standalone page/profile or external URL handlers.
"""
import json
import logging
import re
from pathlib import Path
from uuid import uuid4

from PyQt6.QtCore import QObject, Qt, QEvent, QPoint, pyqtSlot
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication, QPushButton
from job_board_shell_assets.input_shape import open_shape, set_header

MENU = (Path(__file__).parent / 'job_board_shell_assets/window-menu.js').read_text(encoding='utf-8')
E = Qt.Edge
EDGES = {'n': E.TopEdge, 's': E.BottomEdge, 'w': E.LeftEdge, 'e': E.RightEdge,
         'nw': E.TopEdge | E.LeftEdge, 'ne': E.TopEdge | E.RightEdge,
         'sw': E.BottomEdge | E.LeftEdge, 'se': E.BottomEdge | E.RightEdge}


class JobBoardShell(QObject):
    def __init__(self, window, url, toolbar):
        super().__init__(window)
        self.window, self.url, self.toolbar = window, url, toolbar
        self.page = window.view.page()
        self.token = None
        self.active = self.through = False
        self.height = 0
        self.glass = False
        self.top = False
        self.dock = None
        self.shape = open_shape(QApplication.platformName())
        self.resume_button = None
        if QApplication.platformName() == 'windows':
            # A separate owned tool window still receives input when the board
            # HWND passes clicks to the application beneath it.
            self.resume_button = QPushButton('Click-through on — Resume editing', window)
            self.resume_button.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint)
            self.resume_button.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            self.resume_button.clicked.connect(self._resume_editing)
            self.resume_button.installEventFilter(self)
        if self.shape:
            self.destroyed.connect(lambda _, display=self.shape: display.close())
        self.page.loadStarted.connect(self.revoke)
        self.page.urlChanged.connect(self.revoke)
        self.page.renderProcessTerminated.connect(self.revoke)
        self.page.loadFinished.connect(self.install)
        window.installEventFilter(self)

    def _frame(self, active):
        win = self.window
        visible = win.isVisible()
        win.setWindowFlag(Qt.WindowType.FramelessWindowHint, active)
        win.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, active and self.top)
        self.toolbar.setVisible(not active)
        if visible:
            win.show()

    def revoke(self, *_):
        self.token = None
        if self.dock:
            self.dock.close()
            self.dock = None
        if self.through:
            self._set_through(False)
        self.height = 0
        if self.active:
            self.active = False
            self._frame(False)
            self.page.setBackgroundColor(QColor('white'))

    def install(self, ok):
        if not ok or self.page.url() != self.url:
            return
        self.token = uuid4().hex
        args = ','.join(map(json.dumps, [self.url.toString(self.url.ComponentFormattingOption.FullyEncoded),
                                         self.token, bool(self.shape) or self.resume_button is not None]))
        # Bind standalone's synchronous prompt API lexically; no page prompt
        # override and no second QWebChannel competing with the reveal bridge.
        self.page.runJavaScript(f'''globalThis.boardShellReady?.then(shell => {{
            const prompt = (token, command) => shell.command(token, command);
            ({MENU})({args});
            if (globalThis.updateWindowMenu) prompt({json.dumps(self.token)}, 'ready');
        }})''', 1)

    @pyqtSlot(str, str)
    def command(self, token, key):
        if token != self.token or self.page.url() != self.url:
            return
        win = self.window
        if key == 'ready' and not self.active:
            self.active = True
            self._frame(True)
            if self.resume_button is not None:
                self.render()
                return
            from board_dock import DockReceiver, install_launcher
            try:
                self.dock = DockReceiver(self, install_launcher())
            except (ImportError, OSError, ValueError) as error:
                logging.getLogger(__name__).warning('Boards dock actions unavailable: %s', error)
        elif not self.active:
            return
        elif key == 'move':
            win.windowHandle().startSystemMove()
        elif key.startswith('resize:') and key[7:] in EDGES and not win.isMaximized():
            win.windowHandle().startSystemResize(EDGES[key[7:]])
        elif key == 'maximize':
            win.showNormal() if win.isMaximized() else win.showMaximized()
        elif key == 'minimize':
            win.showMinimized()
        elif key == 'close':
            win.close()
            return
        elif key in ('top', 'glass'):
            setattr(self, key, not getattr(self, key))
            if key == 'top':
                win.windowHandle().setFlag(Qt.WindowType.WindowStaysOnTopHint, self.top)
        elif key == 'through' and (self.shape or self.resume_button is not None):
            if not self.through and not self.height:
                return
            self._set_through(not self.through)
        elif re.fullmatch(r'header:[0-9]{1,5}', key):
            if int(key[7:]) == 0:
                return
            self.height = min(65535, int(key[7:]))
            if self.through and self.resume_button is not None:
                self._position_resume_button()
            elif self.through:
                set_header(self.shape, int(win.winId()), self.height)
        else:
            return
        self.render()

    def _resume_editing(self):
        self._set_through(False)
        self.render()

    def _position_resume_button(self):
        win = self.window
        height = max(1, round(self.height / win.devicePixelRatioF()))
        self.resume_button.resize(win.width(), height)
        self.resume_button.move(win.mapToGlobal(QPoint(0, 0)))

    def _set_through(self, enabled):
        if self.resume_button is None:
            set_header(self.shape, int(self.window.winId()), self.height if enabled else None)
        else:
            handle = self.window.windowHandle()
            if enabled:
                self._position_resume_button()
                self.resume_button.show()
            handle.setFlag(Qt.WindowType.WindowTransparentForInput, enabled)
            if not enabled:
                self.resume_button.hide()
        self.through = enabled

    def eventFilter(self, obj, event):
        if obj is self.resume_button:
            if self.through and event.type() == QEvent.Type.Close:
                self._resume_editing()
            return False
        if self.through and self.resume_button is not None and event.type() in (
                QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.DevicePixelRatioChange):
            self._position_resume_button()
        if self.active and event.type() == QEvent.Type.WindowStateChange:
            self.render()
        return False

    def render(self):
        self.page.setBackgroundColor(QColor('transparent' if self.glass else '#101216'))
        state = dict(glass=self.glass, top=self.top, through=self.through,
                     maximized=self.window.isMaximized())
        self.page.runJavaScript('globalThis.updateWindowMenu?.(' + json.dumps(state) + ')', 1)
