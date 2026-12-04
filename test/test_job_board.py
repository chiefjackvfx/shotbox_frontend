from contextlib import suppress
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtWidgets import QApplication, QPushButton
from toolbox_page import ToolboxPage
from PyQt6.QtTest import QTest
try:
    from PyQt6.QtWebEngineWidgets import QWebEngineView
except ImportError:
    QWebEngineView = None


class WindowsBoardRuntime(unittest.TestCase):
    def test_native_windows_view_requires_exe_helper(self):
        from job_board import board_view_class

        view = object()
        modules = {
            'PyQt6.QtWebChannel': SimpleNamespace(QWebChannel=object()),
            'PyQt6.QtWebEngineWidgets': SimpleNamespace(QWebEngineView=view),
        }
        with (TemporaryDirectory() as directory,
              patch('job_board.platform.system', return_value='Windows'),
              patch('job_board.platform.machine', return_value='AMD64'),
              patch('job_board.QApplication.platformName', return_value='windows'),
              patch('job_board.QLibraryInfo.path', return_value=directory),
              patch.dict(os.environ, QTWEBENGINEPROCESS_PATH=''),
              patch.dict('sys.modules', modules)):
            self.assertIsNone(board_view_class())
            helper = Path(directory) / 'QtWebEngineProcess.exe'
            helper.touch()
            helper.chmod(0o700)
            self.assertIs(board_view_class(), view)


class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.paths.append(self.path)
        if getattr(self.server, "unavailable", False):
            self.send_error(404)
            return
        if self.path == '/job/42/board/' and not self.headers.get('Cookie'):
            self.send_response(302)
            self.send_header('Location', '/login/')
            self.end_headers()
            return
        self.send_response(200)
        self.send_header('Content-Type', 'text/html')
        self.end_headers()
        with suppress(BrokenPipeError, ConnectionResetError):  # Window closed mid-response.
            self.wfile.write(b'<title>Fixture</title><form method=post action=/login/><button>Sign in</button></form>')

    def do_POST(self):
        if self.path == '/logout/':
            self.send_response(303)
            self.send_header('Set-Cookie', 'sessionid=; Max-Age=0; Path=/')
            self.send_header('Location', '/login/')
            self.end_headers()
            return
        self.send_response(303)
        self.send_header('Set-Cookie', 'sessionid=fixture; Path=/; HttpOnly')
        self.send_header('Location', '/job/42/board/')
        self.end_headers()

    def log_message(self, *args):
        pass


class Boards(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
        cls.app = QApplication.instance() or QApplication(['board-test'])

    def setUp(self):
        flag = patch.dict(os.environ)
        flag.start()
        os.environ.pop('SHOTBOX_BOARDS_ENABLED', None)
        self.addCleanup(flag.stop)
        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Fixture)
        self.server.paths = []
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        self.base = f'http://127.0.0.1:{self.server.server_port}'
        self.job = {'id': 42, 'title': 'Alpha'}

    def start_toolbox(self):
        self.box = ToolboxPage()
        self.addCleanup(self.box.close)
        self.addCleanup(self.box.close_tools)
        self.box.bind_job_board(lambda: self.job, lambda: self.base)
        self.box.resize(900, 1000)
        self.box.show()
        self.app.processEvents()
        self.click = lambda: QTest.mouseClick(self.box.board_button, Qt.MouseButton.LeftButton)

    def wait(self, predicate):
        until = time.monotonic() + 5
        while not predicate() and time.monotonic() < until:
            QTest.qWait(20)
        self.assertTrue(predicate())

    @unittest.skipUnless(QWebEngineView, 'optional WebEngine not installed')
    def test_sign_in_inside_board(self):
        self.start_toolbox()
        self.click()
        win, = self.box.board_windows.values()
        self.assertTrue(win.isWindow() and win.isVisible())
        self.assertFalse(win.isModal())
        self.assertIn('Alpha', win.windowTitle())
        view = win.findChild(QWebEngineView)
        self.wait(lambda: view.url().path() == '/login/' and view.title() == 'Fixture')
        view.page().runJavaScript("document.querySelector('button').click()")
        self.wait(lambda: view.url().path() == '/job/42/board/')
        self.assertEqual(self.server.paths.count('/job/42/board/'), 2)
        self.assertTrue(view.page().profile().isOffTheRecord())
        self.wait(lambda: view.title() == 'Fixture')
        view.page().runJavaScript("const f=document.querySelector('form'); f.action='/logout/'; f.submit()")
        self.wait(lambda: not self.box.board_windows)

    @unittest.skipUnless(QWebEngineView, 'optional WebEngine not installed')
    def test_job_switch_reuse_close_reopen_and_logout(self):
        self.start_toolbox()
        self.click()
        a, = self.box.board_windows.values()
        a.showMinimized()
        self.click()
        self.assertEqual(list(self.box.board_windows.values()), [a])
        self.assertFalse(a.isMinimized())
        self.job = {'id': 9, 'title': 'Beta'}
        self.click()
        _, b = self.box.board_windows.values()
        self.wait(lambda: '/job/9/board/' in self.server.paths)
        self.wait(lambda: a.findChild(QWebEngineView).url().path() == '/login/')
        b.close()
        self.assertEqual(list(self.box.board_windows.values()), [a])
        self.click()
        _, reopened = self.box.board_windows.values()
        self.assertIsNot(b, reopened)
        a.findChild(QWebEngineView).setUrl(QUrl(self.base + '/logout/'))
        self.wait(lambda: not self.box.board_windows)
        self.assertTrue(self.box.isVisible())

    @unittest.skipUnless(QWebEngineView, 'optional WebEngine not installed')
    def test_first_boards_visit_preserves_native_window(self):
        from PyQt6.QtWidgets import QTabWidget
        if self.app.platformName() != 'xcb':
            self.skipTest('embedded Boards requires X11')
        tabs = QTabWidget()
        self.addCleanup(tabs.close)
        box = ToolboxPage()
        self.addCleanup(box.close_tools)
        box.bind_job_board(lambda: self.job, lambda: self.base)
        tabs.addTab(box, 'Toolbox')
        board = box.create_boards_tab(tabs)
        tabs.show()
        self.assertTrue(QTest.qWaitForWindowExposed(tabs))
        native_id = int(tabs.winId())
        self.assertIsNone(board.editor)
        tabs.setCurrentWidget(board)
        self.wait(lambda: board.editor.view.title() == 'Fixture')
        self.assertEqual(int(tabs.winId()), native_id)

    @unittest.skipUnless(QWebEngineView, 'optional WebEngine not installed')
    def test_tab_logout_revokes_both_views(self):
        from PyQt6.QtWidgets import QTabWidget
        self.start_toolbox()
        tabs = QTabWidget()
        self.addCleanup(tabs.close)
        tabs.addTab(self.box, 'Toolbox')
        tab = self.box.create_boards_tab(tabs)
        tabs.setCurrentWidget(tab)
        button = tab.editor.findChild(QPushButton, 'pop_out_board')
        button.click()
        button.click()
        window, = self.box.board_windows.values()
        self.assertEqual(window._board, tab.editor._board)
        self.assertIsNone(window.findChild(QPushButton, 'pop_out_board'))
        view = tab.editor.view
        self.wait(lambda: view.title() == 'Fixture')
        view.page().runJavaScript("const f=document.querySelector('form'); f.action='/logout/'; f.submit()")
        self.wait(lambda: tab.editor is None and not self.box.board_windows)
        self.assertFalse(self.box._board_sessions._profiles)

    def test_gate_and_unsafe_settings(self):
        self.start_toolbox()
        self.assertTrue(self.box.board_button.isEnabled())
        for self.base in ('https://name:secret@localhost', 'https://localhost/?token=x', 'file:///tmp'):
            self.box.refresh_job_board()
            self.assertFalse(self.box.board_button.isEnabled())
        self.base = 'http://127.0.0.1:1'
        with patch.dict(os.environ, SHOTBOX_BOARDS_ENABLED='0'):
            self.box.refresh_job_board()
            self.assertFalse(self.box.board_button.isEnabled())

    def test_browser_offer_uses_only_original_url(self):
        self.start_toolbox()
        with patch.dict('sys.modules', {'PyQt6.QtWebEngineWidgets': None}):
            self.click()
        win, = self.box.board_windows.values()
        with patch('PyQt6.QtGui.QDesktopServices.openUrl', return_value=True) as opened:
            QTest.mouseClick(win.findChild(QPushButton, 'open_browser'), Qt.MouseButton.LeftButton)
        self.assertEqual(opened.call_args.args[0].toString(), self.base + '/job/42/board/')
        self.box.close_tools()
        self.assertFalse(self.box.board_windows)

    @unittest.skipUnless(QWebEngineView, 'optional WebEngine not installed')
    def test_unavailable_backend_then_retry(self):
        self.start_toolbox()
        self.server.unavailable = True
        self.click()
        win, = self.box.board_windows.values()
        retry = win.findChild(QPushButton, 'retry_board')
        self.wait(lambda: retry is not None and retry.isVisible())
        self.server.unavailable = False
        QTest.mouseClick(retry, Qt.MouseButton.LeftButton)
        self.wait(lambda: win.findChild(QWebEngineView).title() == 'Fixture' and not retry.isVisible())
        pin = win.findChild(QPushButton, 'pin_board')
        QTest.mouseClick(pin, Qt.MouseButton.LeftButton)
        self.assertTrue(win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)
        self.assertFalse(self.box.windowFlags() & Qt.WindowType.WindowStaysOnTopHint)

    @unittest.skipUnless(QWebEngineView, 'optional WebEngine not installed')
    def test_unusable_renderer_offers_browser_without_starting_chromium(self):
        self.start_toolbox()
        with patch.dict(os.environ, QTWEBENGINEPROCESS_PATH='/nonexistent/ShotBoxRenderer'):
            # An invalid helper can terminate the process if a view is constructed.
            with patch('PyQt6.QtWebEngineWidgets.QWebEngineView', side_effect=AssertionError('unsafe start')):
                from job_board import BoardWindow
                win = BoardWindow(None, QUrl(self.base + '/job/42/board/'), 'Fixture')
        self.addCleanup(win.close)
        self.assertIn('Open in browser', win.status.text())

    def test_no_selection(self):
        toolbox = ToolboxPage()
        button = toolbox.findChild(QPushButton, 'open_job_board')
        self.assertIsNotNone(button)
        self.assertFalse(button.isEnabled())
