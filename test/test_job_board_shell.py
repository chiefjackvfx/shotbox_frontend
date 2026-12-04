"""Real window regression; run on a private xcb display with WebEngine."""
from pathlib import Path
from unittest.mock import Mock, patch
import tempfile
import subprocess
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PyQt6 import sip
from PyQt6.QtCore import Qt, QUrl, QEvent, QCoreApplication, QPoint
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QWidget, QPushButton
try:
    from PyQt6.QtWebEngineWidgets import QWebEngineView
except ImportError:
    QWebEngineView = None

from job_board import BoardWindow


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.end_headers()
        self.wfile.write(b'<nav id="canvas-selector"><a href="/job/7/board/">Common board</a>'
                         b'<a href="/job/7/board/personal/9/">Artist board</a></nav>'
                         b'<style>body{margin:0}header{position:fixed;inset:0 0 auto;height:32px;display:flex}</style>'
                         b'<header><b id="boardTitle">Job</b><button id="barVisibility" aria-pressed="false"></button><div id="windowControls"></div></header>'
                         b'<main id="board" tabindex="0"></main><div id="webDrop"></div>')

    def log_message(self, *args):
        pass


class WindowsClickThrough(unittest.TestCase):
    def test_resume_strip_and_navigation_restore_board_input(self):
        from job_board_shell import JobBoardShell
        app = self.app = QApplication.instance() or QApplication(['board-input-test'])
        window = QWidget()
        self.addCleanup(window.close)
        window.view = Mock()
        page = window.view.page.return_value
        url = QUrl('http://localhost/job/7/board/')
        page.url.return_value = url
        with patch.object(QApplication, 'platformName', return_value='windows'):
            shell = JobBoardShell(window, url, QWidget(window))
        window.show()
        shell.install(True)
        self.assertIn(f'"{shell.token}",true)', page.runJavaScript.call_args.args[0])
        shell.command(shell.token, 'ready')
        shell.command(shell.token, 'header:32')
        flag = Qt.WindowType.WindowTransparentForInput
        for restore in (shell.resume_button.click, shell.resume_button.close, shell.revoke):
            shell.command(shell.token, 'through')
            app.processEvents()
            self.assertTrue(window.windowHandle().flags() & flag)
            self.assertTrue(shell.resume_button.isWindow())
            self.assertTrue(shell.resume_button.isVisible())
            self.assertFalse(shell.resume_button.windowHandle().flags() & flag)
            self.assertEqual(shell.resume_button.width(), window.width())
            restore()
            self.assertFalse(window.windowHandle().flags() & flag)
            self.assertFalse(shell.resume_button.isVisible())


@unittest.skipUnless(QWebEngineView and os.getenv('QT_QPA_PLATFORM') == 'xcb', 'requires headed WebEngine')
class JobShell(unittest.TestCase):
    def test_popout_boards_menu_switches_between_common_and_personal(self):
        from toolbox_page import ToolboxPage
        app = type(self).app = QApplication.instance() or QApplication(['shell-test'])
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        data = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, XDG_DATA_HOME=data))
        common = f'http://127.0.0.1:{server.server_port}/job/7/board/'
        personal = common + 'personal/9/'
        box = ToolboxPage()
        self.addCleanup(box.close_boards)
        self.addCleanup(box.close)
        box.bind_job_board(lambda: {'id': 7, 'title': 'Fixture'},
                           lambda: f'http://127.0.0.1:{server.server_port}')
        box._open_job_board()

        def wait(predicate):
            until = time.monotonic() + 5
            while not predicate() and time.monotonic() < until:
                QTest.qWait(20)
            self.assertTrue(predicate())

        for source, target in ((common, personal), (personal, common)):
            wait(lambda: source in box.board_windows and box.board_windows[source].shell.active)
            window = box.board_windows[source]
            def click(selector):
                coords = []
                window.view.page().runJavaScript(
                    f'(()=>{{const r=document.querySelector({selector!r}).getBoundingClientRect();'
                    'return [r.x+r.width/2,r.y+r.height/2]})()', coords.append)
                wait(lambda: coords)
                QTest.mouseClick(window.view.focusProxy(), Qt.MouseButton.LeftButton,
                                 pos=QPoint(*map(int, coords[0])))
            click('.popout-board-picker summary')
            click(f'#canvas-selector a[href="{QUrl(target).path()}"]')
            wait(lambda: list(box.board_windows) == [target] and box.board_windows[target].shell.active)
        box.close_boards()
        app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_editor_replaces_host_frame_but_other_pages_do_not(self):
        app = type(self).app = QApplication.instance() or QApplication(['shell-test'])
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = QUrl(f'http://127.0.0.1:{server.server_port}/job/7/board/')
        data = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, XDG_DATA_HOME=data))
        dashboard = QWidget()
        self.addCleanup(dashboard.close)
        dashboard.show()
        win = BoardWindow(dashboard, url, 'Fixture')
        try:
            win.show()
            frame = Qt.WindowType.FramelessWindowHint
            def wait(predicate):
                until = time.monotonic() + 5
                while not predicate() and time.monotonic() < until:
                    QTest.qWait(20)
                self.assertTrue(predicate())
            wait(lambda: bool(win.windowFlags() & frame))
            self.assertEqual(win.view.geometry(), win.rect())
            self.assertFalse(win.status.isVisible())
            # Synthetic page clicks cannot control the host. Real renderer input can.
            def js(expr):
                result = []
                win.view.page().runJavaScript(expr, result.append)
                wait(lambda: bool(result))
                return result[0]
            def click(label):
                coords = js(f"(()=>{{const r=document.querySelector('#windowControls [title=\"{label}\"]').getBoundingClientRect();return [r.x+r.width/2,r.y+r.height/2]}})()")
                QTest.mouseClick(win.view.focusProxy(), Qt.MouseButton.LeftButton,
                                 pos=QPoint(*map(int, coords)))
            self.assertFalse(win.shell.top or win.shell.glass or win.shell.through)
            self.assertTrue(js("document.querySelector('header').classList.contains('bar-fixed')"))
            self.assertEqual(js("document.querySelector('#barVisibility').getAttribute('aria-pressed')"), 'true')
            js("document.querySelector('[title=Maximize]').click()")
            self.assertFalse(win.isMaximized())
            self.assertEqual(js("document.querySelector('#windowControls [title=\"Always on top\"]').textContent"),
                             'Always on top')
            click('Maximize')
            wait(win.isMaximized)
            click('Restore')
            wait(lambda: not win.isMaximized())
            self.assertTrue(js("typeof qt === 'undefined' && typeof boardShellReady === 'undefined'"))
            self.assertEqual(js("document.querySelectorAll('#webDrop .window-option').length"), 4 + bool(win.shell.shape))
            from board_dock import send
            # Dock routing needs an EWMH window manager on the private display.
            if os.environ.get('SHOTBOX_TEST_BOARD_DOCK'):
                # Native clicks reach the bar and pass through the canvas.
                from Xlib import X, Xatom, display, protocol
                from Xlib.ext import xtest
                connection = display.Display()
                self.addCleanup(connection.close)
                dashboard.setGeometry(win.geometry())
                under = QPushButton('Underlying canvas target', dashboard)
                under.setGeometry(20, 130, 180, 50)
                under.setCheckable(True)
                under.show()
                win.raise_()

                def native_click(point):
                    xtest.fake_input(connection, X.MotionNotify, x=point.x(), y=point.y())
                    for event in (X.ButtonPress, X.ButtonRelease):
                        xtest.fake_input(connection, event, 1)
                    connection.sync()

                def toolbar_click(label):
                    coords = js(f"""(()=>{{const r=document.querySelector('.board-mode-controls [title="{label}"]').getBoundingClientRect();
                                          return [r.x+r.width/2,r.y+r.height/2]}})()""")
                    native_click(win.view.mapToGlobal(QPoint(*map(int, coords))))

                if not win.shell.top:
                    click('Always on top')
                    wait(lambda: win.shell.top)
                # A separate X client can take focus and request a raise.
                # Check the WM's actual stacking order, independently of Qt.
                root = connection.screen().root
                rival = root.create_window(40, 40, 300, 200, 0, X.CopyFromParent)
                self.addCleanup(rival.destroy)
                stacking = connection.intern_atom('_NET_CLIENT_LIST_STACKING')
                active = connection.intern_atom('_NET_ACTIVE_WINDOW')

                def focus_rival():
                    rival.map()
                    rival.configure(stack_mode=X.Above)
                    request = protocol.event.ClientMessage(window=rival, client_type=active,
                        data=(32, [2, X.CurrentTime, 0, 0, 0]))
                    root.send_event(request, event_mask=X.SubstructureRedirectMask | X.SubstructureNotifyMask)
                    connection.sync()
                    wait(lambda: root.get_full_property(active, Xatom.WINDOW).value[0] == rival.id)

                def board_above_rival():
                    order = list(root.get_full_property(stacking, Xatom.WINDOW).value)
                    return order.index(int(win.winId())) > order.index(rival.id)

                focus_rival()
                wait(board_above_rival)
                rival.unmap()
                connection.sync()
                toolbar_click('Click-through')
                wait(lambda: win.shell.through)
                native_click(under.mapToGlobal(under.rect().center()))
                wait(under.isChecked)
                before = win.shell.glass
                toolbar_click('Transparent background')
                wait(lambda: win.shell.glass != before)
                toolbar_click('Click-through')
                wait(lambda: not win.shell.through)
                click('Always on top')
                wait(lambda: not win.shell.top)
                focus_rival()
                wait(lambda: not board_above_rival())
                rival.unmap()
                connection.sync()
                embedded = BoardWindow(dashboard, url, 'Embedded', embedded=True)
                self.addCleanup(embedded.close)
                embedded.show()
                self.assertIsNone(embedded.shell)
                other = BoardWindow(dashboard, url, 'Second pop-out')
                self.addCleanup(lambda: other.close() if not sip.isdeleted(other) else None)
                other.show()
                wait(lambda: other.shell.active and other.shell.height > 0)
                self.assertTrue(win.shell.glass)
                self.assertFalse(other.shell.glass or other.shell.top or other.shell.through)
                entry, = (Path(data) / 'applications').glob('*.desktop')
                script = ("from gi.repository import Gio; import sys; "
                          "Gio.DesktopAppInfo.new_from_filename(sys.argv[1]).launch_action(sys.argv[2],None)")
                for key, action in [('top', 'BoardTop'), ('glass', 'BoardGlass'),
                                    ('through', 'BoardThrough'),
                                    ('through', 'BoardThrough'),
                                    ('glass', 'BoardGlass'), ('top', 'BoardTop')]:
                    previous = getattr(other.shell, key)
                    first = getattr(win.shell, key)
                    subprocess.run(['/usr/bin/python3', '-c', script, str(entry), action], check=True)
                    wait(lambda: getattr(other.shell, key) != previous)
                    self.assertEqual(getattr(win.shell, key), first)
                    self.assertFalse(dashboard.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
                other.close()
                win.view.load(url.resolved(QUrl('/login/')))
                wait(lambda: not win.shell.active)
                self.assertFalse(send('glass'))

            win.view.load(url.resolved(QUrl('/login/')))
            wait(lambda: win.view.url().path() == '/login/' and win.status.isVisible())
            self.assertFalse(win.windowFlags() & frame)
            self.assertTrue(win.status.text())
        finally:
            win.close()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()
