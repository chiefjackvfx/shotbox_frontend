"""Real WebEngine native bridge integration; run this file with --isolated.

The launcher uses the qualified interpreter, Xvfb, private HOME/XDG/DBus,
loopback HTTP fixtures and a private project tree. No installed environment is
modified. Only the reveal_file OS boundary is replaced. Native Qt drag events
are delivered to Chromium's focusProxy, not to a bridge helper.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from urllib.parse import quote

EVIDENCE = Path(os.environ.get('SHOTBOX_NATIVE_QA_OUTPUT', tempfile.gettempdir()))
CANDIDATE = sys.executable


def isolated():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    run = Path(tempfile.mkdtemp(prefix='shotbox-board-bridge-', dir=EVIDENCE))
    env = dict(os.environ)
    for key in tuple(env):
        if key.startswith(('QT_', 'QML_', 'PYTHON', 'XDG_', 'DBUS_', 'SHOTBOX_')):
            env.pop(key)
    for key, name in [('HOME', 'home'), ('XDG_CONFIG_HOME', 'config'),
                      ('XDG_CACHE_HOME', 'cache'), ('XDG_DATA_HOME', 'data'),
                      ('XDG_RUNTIME_DIR', 'runtime'), ('TMPDIR', 'tmp'),
                      ('SHOTBOX_BOARD_PROJECT_ROOT', 'projects')]:
        target = run / name
        target.mkdir(mode=0o700)
        env[key] = str(target)
    guards = run / 'bin'
    guards.mkdir()
    for name in ('xdg-open', 'gio', 'firefox', 'sensible-browser'):
        guard = guards / name
        guard.write_text('#!/bin/sh\nexit 1\n')
        guard.chmod(0o700)
    env['PATH'] = str(guards) + ':/usr/bin:/bin'
    env['BROWSER'] = str(guards / 'xdg-open')
    env.update(QT_QPA_PLATFORM='xcb', QTWEBENGINE_CHROMIUM_FLAGS='--disable-gpu',
               SHOTBOX_NATIVE_TEST_ISOLATED='1', SHOTBOX_BOARDS_ENABLED='1',
               SHOTBOX_NATIVE_TEST_EVIDENCE=str(run), PYTHONDONTWRITEBYTECODE='1')
    command = ['/usr/bin/dbus-run-session', '--', '/usr/bin/xvfb-run', '-a',
               '-s', '-screen 0 1280x900x24', CANDIDATE, str(Path(__file__).resolve()), '-v']
    (run / 'command.json').write_text(json.dumps(command, indent=2))
    source = Path(__file__).resolve().parents[1] / 'job_board.py'
    source_bytes = source.read_bytes()
    (run / 'source-sha256.txt').write_text(hashlib.sha256(source_bytes).hexdigest() + '\n')
    (run / 'job_board.source.py').write_bytes(source_bytes)
    (run / 'integration-test.source.py').write_bytes(Path(__file__).read_bytes())
    result = subprocess.run(command, env=env, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, timeout=180)
    (run / 'results.log').write_text(result.stdout)
    print(result.stdout, end='')
    print(f'Evidence: {run}', flush=True)
    return result.returncode


if __name__ == '__main__' and '--isolated' in sys.argv:
    sys.exit(isolated())

ISOLATED = os.environ.get('SHOTBOX_NATIVE_TEST_ISOLATED') == '1'
if ISOLATED:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from PyQt6.QtCore import QCoreApplication, QEvent, QMimeData, QObject, QPoint, QPointF, Qt, QUrl, pyqtSlot
    from PyQt6.QtGui import QDesktopServices, QDragEnterEvent, QDragMoveEvent, QDropEvent
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtWebEngineWidgets import QWebEngineView
    import job_board

    class ExternalSchemeSink(QObject):
        """Catch C++ QDesktopServices calls that Python mocks cannot intercept."""
        def __init__(self):
            super().__init__()
            self.urls = []

        @pyqtSlot(QUrl)
        def capture(self, url):
            self.urls.append(url.toString())


class FixtureHandler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.requests.append(self.path)
        if self.path == '/job/42/board/media/drop-binding/':
            body = json.dumps(dict(job_root_relative=self.server.root_relative, verify_file=True)).encode()
            status, kind = 200, 'application/json'
        elif self.path == '/job/42/board/snapshot/':
            body = json.dumps({'job_root_relative': self.server.root_relative,
                               'cards': [], 'edges': [], 'revision': 0}).encode()
            status, kind = self.server.snapshot_status, 'application/json'
        elif getattr(self.server, 'upload_fixture', False):
            boards = Path(__file__).resolve().parents[2] / 'shotbox_backend/boards'
            body = ('''<!doctype html><button id="import-media">Import</button><input name="csrfmiddlewaretoken">
              <main><div id="canvas" style="height:600px"></div></main>''' +
                    (boards/'templates/boards/media_picker.html').read_text() + '<script>' +
                    (boards/'static/boards/media.js').read_text() + '''
              window.posts=[]; window.fixtureReady=true;
              const canvas=document.querySelector('#canvas');
              canvas.ondragover=e=>e.preventDefault();
              const media=initBoardMedia({canvas,notice:()=>{},refresh:async()=>{},revision:()=>0,
                editorWrite:async(path,{body})=>{
                  const q=new URL(path,location.href).searchParams;
                  posts.push([q.get('upload_name'),q.get('append_uuid'),await body.text()]);
                  if(posts.length===1)throw Error('Name taken');
                }});media.enable(true,'fixture-a');</script>''').encode()
            status, kind = 200, 'text/html'
        else:
            body = b'''<!doctype html><html><body style="margin:0">
<a id="reveal" style="display:block;width:600px;height:100px"
 href="shotbox-reveal:/plates/hello%20%23%20world.exr">Reveal fixture</a>
<script>window.nativeDrops=[];
window.shotboxBoardNativeDrop=(rel,x,y)=>window.nativeDrops.push([rel,x,y]);
window.fixtureReady=true;</script></body></html>'''
            status, kind = 200, 'text/html'
        self.send_response(status)
        self.send_header('Content-Type', kind)
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@unittest.skipUnless(ISOLATED, 'Run this file with --isolated for private headed integration')
class NativeBoardIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication(['native-board-test'])
        cls.scheme_sink = ExternalSchemeSink()
        QDesktopServices.setUrlHandler('shotbox-reveal', cls.scheme_sink.capture)
        cls.servers = []
        for _ in range(2):
            server = ThreadingHTTPServer(('127.0.0.1', 0), FixtureHandler)
            server.requests = []
            server.snapshot_status = 200
            server.root_relative = 'fixture-a'
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            cls.servers.append(server)
        cls.base = f'http://127.0.0.1:{cls.servers[0].server_port}'
        cls.other = f'http://127.0.0.1:{cls.servers[1].server_port}'
        cls.project = Path(os.environ['SHOTBOX_BOARD_PROJECT_ROOT'])
        cls.file = cls.project / 'fixture-a' / 'plates' / 'hello # world.exr'
        cls.file.parent.mkdir(parents=True)
        cls.file.write_bytes(b'private fixture only')
        cls.outside = cls.project / 'other-job' / 'outside.exr'
        cls.outside.parent.mkdir()
        cls.outside.write_bytes(b'outside job fixture')
        (cls.file.parent / 'escape.exr').symlink_to(cls.outside)

    @classmethod
    def tearDownClass(cls):
        for server in cls.servers:
            server.shutdown()
            server.server_close()

    def setUp(self):
        self.window = None
        self.scheme_sink.urls.clear()
        for server in self.servers:
            server.requests.clear()
            server.snapshot_status = 200
            server.root_relative = 'fixture-a'
        # create=True lets the baseline fail behaviorally before the seam exists.
        self.reveal = self.enterContext(patch.object(job_board, 'reveal_file', create=True))
        self.external = self.enterContext(patch.object(QDesktopServices, 'openUrl', return_value=False))

    def tearDown(self):
        if self.window is not None:
            self.window.close()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            self.app.processEvents()
        self.external.assert_not_called()
        self.assertEqual(self.scheme_sink.urls, [], 'Reveal links must never escape to OS handlers')

    def wait(self, predicate, message, timeout=8):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            self.app.processEvents()
            if predicate():
                return
            QTest.qWait(20)
        self.fail(message)

    def js(self, script):
        result = []
        self.view.page().runJavaScript(script, lambda value: result.append(value))
        self.wait(lambda: bool(result), 'JavaScript callback timed out')
        return result[0]

    def open_board(self):
        self.window = job_board.BoardWindow(None, QUrl(self.base + '/job/42/board/'), 'Fixture')
        self.view = self.window.findChild(QWebEngineView)
        self.assertIsNotNone(self.view, 'Real QWebEngineView required')
        self.window.show()
        self.window.activateWindow()
        self.wait(lambda: self.view.isVisible() and self.js('window.fixtureReady === true'), 'Board did not load')
        QTest.qWait(500)
        evidence = Path(os.environ['SHOTBOX_NATIVE_TEST_EVIDENCE'])
        self.window.grab().save(str(evidence / (self._testMethodName + '.png')))

    def navigate(self, url, *, allow_rejected=False):
        finished = []
        self.view.loadFinished.connect(finished.append)
        self.view.load(QUrl(url))
        self.wait(lambda: bool(finished), 'Navigation did not finish')
        if not allow_rejected:
            self.assertTrue(finished[-1])
        QTest.qWait(300)
        return finished[-1]

    def click_reveal(self, relative='plates/hello # world.exr'):
        href = 'shotbox-reveal:/' + quote(relative, safe='/')
        self.js('document.getElementById("reveal").href=' + json.dumps(href))
        target = self.view.focusProxy()
        self.assertIsNotNone(target, 'Chromium focusProxy required')
        QTest.mouseClick(target, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(50, 45))
        QTest.qWait(400)

    def drop(self, path):
        target = self.view.focusProxy()
        self.assertIsNotNone(target, 'Chromium focusProxy required')
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(path))])
        position = QPoint(217, 163)
        enter = QDragEnterEvent(position, Qt.DropAction.CopyAction, mime,
                                Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(target, enter)
        QTest.qWait(80)
        move = QDragMoveEvent(position, Qt.DropAction.CopyAction, mime,
                              Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(target, move)
        QTest.qWait(120)
        drop = QDropEvent(QPointF(position), Qt.DropAction.CopyAction, mime,
                         Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(target, drop)
        QTest.qWait(400)
        return enter.isAccepted(), drop.isAccepted(), self.js('window.nativeDrops')

    def test_local_drop_names_and_retries_same_source(self):
        server = self.servers[0]
        server.upload_fixture = True
        self.addCleanup(setattr, server, 'upload_fixture', False)
        source = self.project.parent / 'local.v2.png'
        source.write_bytes(b'unchanged')
        self.open_board()
        self.drop(source)
        self.wait(lambda: self.js("document.querySelector('#media-picker').open"), 'Native local drop did not open naming prompt')
        self.assertEqual(self.js("document.querySelector('#upload-stem').value"), 'local.v2')
        self.assertTrue(self.js("document.querySelector('#append-uuid').checked"))
        self.js("document.querySelector('#upload-media').click()")
        self.wait(lambda: self.js("document.querySelector('#media-message').textContent==='Name taken'"), 'Collision missing')
        self.js("document.querySelector('#upload-stem').value='renamed'; document.querySelector('#append-uuid').click();document.querySelector('#upload-media').click()")
        self.wait(lambda: not self.js("document.querySelector('#media-picker').open"), 'Retry failed')
        self.assertEqual(self.js('posts'), [['local.v2','1','unchanged'],['renamed','0','unchanged']])
        self.assertEqual(source.read_bytes(), b'unchanged')

    def test_trusted_click_reveals_decoded_job_file_exactly_once(self):
        self.open_board()
        self.click_reveal()
        self.assertEqual(self.reveal.call_count, 1, 'Trusted headed link must reveal once')
        self.assertEqual(Path(self.reveal.call_args.args[0]), self.file)
        self.assertIn('/job/42/board/snapshot/', self.servers[0].requests)

    def test_studio_drop_uses_verified_binding_and_content_digest(self):
        self.servers[0].snapshot_status = 403
        self.open_board()
        self.js("""const config = document.createElement('div'); config.id='editor-config';
                   config.dataset.dropBinding='1'; document.body.append(config);
                   window.shotboxBoardNativeDrop=(...args)=>window.nativeDrops.push(args)""")
        self.drop(self.file)
        self.wait(lambda: self.js("nativeDrops.length === 1"), 'Studio project drop was not delivered')
        self.assertEqual(self.js('nativeDrops[0]'), ['plates/hello # world.exr', 217, 163,
                         dict(folder='fixture-a', sha256=hashlib.sha256(self.file.read_bytes()).hexdigest())])
        self.assertNotIn('/job/42/board/snapshot/', self.servers[0].requests)

    def test_native_focus_proxy_drop_calls_javascript_exactly_once(self):
        self.open_board()
        entered, dropped, calls = self.drop(self.file)
        self.assertEqual(calls, [['plates/hello # world.exr', 217, 163]])
        self.assertTrue(entered, 'Native drag enter must accept an authorized file')
        self.assertTrue(dropped, 'Native drop must accept an authorized file')
        self.reveal.assert_not_called()
        self.assertIn('/job/42/board/snapshot/', self.servers[0].requests)

    def assert_blocked(self, relative='plates/hello # world.exr', path=None):
        self.click_reveal(relative)
        self.reveal.assert_not_called()
        _, _, calls = self.drop(path or self.file)
        self.assertEqual(calls, [], 'Untrusted native drop must not reach JavaScript')

    def test_unauthorized_snapshot_blocks_native_actions(self):
        self.servers[0].snapshot_status = 403
        self.open_board()
        self.assert_blocked()
        self.assertIn('/job/42/board/snapshot/', self.servers[0].requests)

    def test_other_page_cannot_reuse_board_authority(self):
        self.open_board()
        self.navigate(self.base + '/untrusted/')
        self.assert_blocked()

    def test_other_origin_cannot_reuse_board_authority(self):
        self.open_board()
        loaded = self.navigate(self.other + '/job/42/board/', allow_rejected=True)
        if loaded:
            self.assert_blocked()
        else:
            # Rejecting cross-origin navigation outright is also secure.
            self.assertEqual(self.servers[1].requests, [])
            self.assertEqual(self.view.url().toString(), self.base + '/job/42/board/')
            self.reveal.assert_not_called()
            self.assertEqual(self.js('window.nativeDrops'), [])

    def test_outside_job_paths_and_symlinks_are_rejected(self):
        self.open_board()
        for relative, path in [('../other-job/outside.exr', self.outside),
                               ('plates/escape.exr', self.file.parent / 'escape.exr')]:
            with self.subTest(relative=relative):
                self.assert_blocked(relative, path)

    def test_snapshot_cannot_authorize_project_traversal(self):
        self.servers[0].root_relative = '../'
        self.open_board()
        self.assert_blocked()
        self.assertIn('/job/42/board/snapshot/', self.servers[0].requests)


if __name__ == '__main__':
    unittest.main()
