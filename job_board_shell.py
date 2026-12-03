"""Host the standalone desktop/window-menu.js in the existing private board page.

The two shell assets are vendored from shotbox_boards/desktop, not imported
from a sibling checkout. No standalone page/profile or external URL handlers.
"""
import json
import re
from pathlib import Path
from uuid import uuid4

from PyQt6.QtCore import QObject, Qt, QEvent, QSettings, pyqtSlot
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication
from job_board_shell_assets.input_shape import open_shape, set_header

MENU = (Path(__file__).parent / 'job_board_shell_assets/window-menu.js').read_text()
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
        self.active = self.through = self.hide_ui = False
        self.height = 0
        self.settings = QSettings('Shotbox', 'JobBoardWindow')
        self.glass = self.settings.value('glass', False, type=bool)
        self.top = self.settings.value('top', False, type=bool)
        self.shape = open_shape(QApplication.platformName())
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
        if self.through:
            set_header(self.shape, int(self.window.winId()), None)
        self.through = self.hide_ui = False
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
                                         self.token, bool(self.shape)]))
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
            self.settings.setValue(key, getattr(self, key))
            if key == 'top':
                win.windowHandle().setFlag(Qt.WindowType.WindowStaysOnTopHint, self.top)
        elif key == 'hide_ui' and not self.through:
            self.hide_ui = not self.hide_ui
        elif key == 'through' and self.shape and self.height and not self.hide_ui:
            self.through = not self.through
            set_header(self.shape, int(win.winId()), self.height if self.through else None)
        elif re.fullmatch(r'header:[0-9]{1,5}', key):
            self.height = min(65535, int(key[7:]))
            if self.through:
                set_header(self.shape, int(win.winId()), self.height or None)
        else:
            return
        self.render()

    def eventFilter(self, obj, event):
        if self.active and event.type() == QEvent.Type.WindowStateChange:
            self.render()
        return False

    def render(self):
        self.page.setBackgroundColor(QColor('transparent' if self.glass else '#101216'))
        state = dict(glass=self.glass, top=self.top, through=self.through,
                     hide_ui=self.hide_ui, maximized=self.window.isMaximized())
        self.page.runJavaScript('globalThis.updateWindowMenu?.(' + json.dumps(state) + ')', 1)
