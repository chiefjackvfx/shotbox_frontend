"""Real window regression; run on a private xcb display with WebEngine."""
import os
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from PyQt6.QtCore import Qt, QUrl, QEvent, QCoreApplication, QPoint
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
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
        self.wfile.write(b'<header><b id="boardTitle">Job</b><div id="windowControls"></div></header>'
                         b'<main id="board" tabindex="0"></main><div id="webDrop"></div>')

    def log_message(self, *args):
        pass


@unittest.skipUnless(QWebEngineView and os.getenv('QT_QPA_PLATFORM') == 'xcb', 'requires headed WebEngine')
class JobShell(unittest.TestCase):
    def test_editor_replaces_host_frame_but_other_pages_do_not(self):
        app = type(self).app = QApplication.instance() or QApplication(['shell-test'])
        server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        url = QUrl(f'http://127.0.0.1:{server.server_port}/job/7/board/')
        win = BoardWindow(None, url, 'Fixture')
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
            js("document.querySelector('[title=Maximize]').click()")
            self.assertFalse(win.isMaximized())
            click('Maximize')
            wait(win.isMaximized)
            click('Restore')
            wait(lambda: not win.isMaximized())
            self.assertTrue(js("typeof qt === 'undefined' && typeof boardShellReady === 'undefined'"))
            win.view.load(url.resolved(QUrl('/login/')))
            wait(lambda: win.view.url().path() == '/login/' and win.status.isVisible())
            self.assertFalse(win.windowFlags() & frame)
            self.assertTrue(win.status.text())
        finally:
            win.close()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()
