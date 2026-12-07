"""A Job Board is a web session, not a desktop-rendered canvas."""
import hashlib
from concurrent.futures import ThreadPoolExecutor
import json
import os
import platform
import re
from pathlib import Path, PureWindowsPath
from urllib.parse import unquote
from uuid import uuid4

from board_session import BoardSessions, origin as _origin, public_image_url
from path_mapping import PROJECTS_DRIVE_ROOT, PROJECTS_UNC_ROOT, convert_path

from PyQt6 import sip
from PyQt6.QtCore import QFile, QLibraryInfo, QIODevice, QObject, QEvent, QTimer, Qt, QUrl, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QApplication, QWidget, QVBoxLayout, QHBoxLayout, QPushButton, QLabel, QScrollArea, QFrame


_drop_workers = ThreadPoolExecutor(max_workers=2, thread_name_prefix="board-file-drop")


def _file_digest(path):
    with path.open('rb') as file:
        return hashlib.file_digest(file, 'sha256').hexdigest()


def _relative(value):
    return (isinstance(value, str) and value and not PureWindowsPath(value).drive
            and not any(part in ('', '.', '..') for part in value.split('/'))
            and not any(ord(c) < 32 or c in '\\:' for c in value))


def reveal_relative(url):
    if (not url.isValid() or url.scheme() != 'shotbox-reveal' or url.authority()
            or url.hasQuery() or url.hasFragment()):
        return None
    encoded = bytes(url.toEncoded()).decode('ascii')
    prefix = 'shotbox-reveal:/'
    if not encoded.startswith(prefix):
        return None
    try:
        value = unquote(encoded[len(prefix):], errors='strict')
    except UnicodeError:
        return None
    return value if _relative(value) else None


def board_projects_root():
    configured = os.environ.get('SHOTBOX_BOARD_PROJECT_ROOT')
    if configured:
        return Path(convert_path(configured))
    root = Path(convert_path(PROJECTS_DRIVE_ROOT))
    if platform.system() == 'Windows' and not root.is_dir():
        return Path(PROJECTS_UNC_ROOT)
    return root


def bound_file(projects, binding, relative, *, directory=False):
    if not _relative(binding) or '/' in binding or not _relative(relative):
        return None
    try:
        if not projects.is_absolute():
            return None
        root = projects.resolve(strict=True) / binding
        target = (root / relative).resolve(strict=True)
        if not root.is_symlink() and target.is_relative_to(root) and (target.is_dir() if directory else target.is_file()):
            return target
    except (OSError, RuntimeError, ValueError):
        pass
    return None


def boards_enabled():
    return os.getenv("SHOTBOX_BOARDS_ENABLED", "1") == "1"


def board_view_class():
    system = platform.system()
    qt_platform = QApplication.platformName()
    if platform.machine().lower() not in ('amd64', 'x86_64'):
        return None
    if (system, qt_platform) == ('Windows', 'windows'):
        executable = 'QtWebEngineProcess.exe'
    elif (system, qt_platform) == ('Linux', 'xcb'):
        executable = 'QtWebEngineProcess'
    else:
        return None
    helper = os.environ.get('QTWEBENGINEPROCESS_PATH') or str(Path(
        QLibraryInfo.path(QLibraryInfo.LibraryPath.LibraryExecutablesPath)) / executable)
    if not os.path.isfile(helper) or not os.access(helper, os.X_OK):
        return None
    try:
        from PyQt6.QtWebChannel import QWebChannel  # required by the isolated reveal bridge
        from PyQt6.QtWebEngineWidgets import QWebEngineView
    except (ImportError, OSError):
        return None
    return QWebEngineView


def board_url(server, job):
    pk = (job or {}).get('id')
    base = QUrl(server or '', QUrl.ParsingMode.StrictMode)
    if (type(pk) is not int or pk <= 0 or not base.isValid() or not base.host()
            or base.scheme() not in ('http', 'https') or '@' in base.authority()
            or base.hasQuery() or base.hasFragment()):
        return None
    base.setPath(f"{base.path().rstrip('/')}/job/{pk}/board/")
    return base


def reveal_file(path):
    return QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))


class _RevealBridge(QObject):
    """Only the isolated top-frame script gets this channel; never page JavaScript."""
    requested = pyqtSignal(str)

    board_selected = pyqtSignal(QUrl)
    catalog_changed = pyqtSignal(str)

    @pyqtSlot(str)
    def select(self, url):
        self.board_selected.emit(QUrl(url))


    @pyqtSlot(str)
    def catalog(self, rows):
        self.catalog_changed.emit(rows)

    folder_requested = pyqtSignal(str, str)

    @pyqtSlot(str, str, str, int, str, result=bool)
    def shot(self, action, binding, relative, shot_id, title):
        return bool(self.open_shot(action, binding, relative, shot_id, title))

    @pyqtSlot(str, str)
    def folder(self, binding, relative):
        self.folder_requested.emit(binding, relative)

    @pyqtSlot(str)
    def link(self, href):
        self.requested.emit(href)


def _install_reveal(page, url, callback, shell, open_folder, open_shot, catalog, select):
    from PyQt6.QtWebChannel import QWebChannel
    from PyQt6.QtWebEngineCore import QWebEngineScript
    channel = QWebChannel(page)
    bridge = _RevealBridge(channel)
    bridge.requested.connect(callback)
    bridge.folder_requested.connect(open_folder)
    bridge.open_shot = open_shot
    bridge.catalog_changed.connect(catalog)
    bridge.board_selected.connect(select)
    channel.registerObject('board', bridge)
    if shell is not None:
        channel.registerObject('windowShell', shell)
    page.setWebChannel(channel, 1)
    library = QFile(':/qtwebchannel/qwebchannel.js')
    if not library.open(QIODevice.OpenModeFlag.ReadOnly):
        return
    script = QWebEngineScript()
    script.setWorldId(1)
    script.setRunsOnSubFrames(False)
    script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentReady)
    href = json.dumps(bytes(url.toEncoded()).decode('ascii'))
    script.setSourceCode(bytes(library.readAll()).decode() + f"""
        if (location.href === {href}) globalThis.boardShellReady = new Promise(resolve =>
          new QWebChannel(qt.webChannelTransport, channel => {{
          resolve(channel.objects.windowShell);
          const nav = document.querySelector('#canvas-selector');
          if (nav) {{
            document.documentElement.classList.add('native-board');
            const sync = () => channel.objects.board.catalog(JSON.stringify(
              [...nav.children].map(el => [el.tagName, el.textContent, el.getAttribute('href') || ''])));
            nav.addEventListener('board-selected', () => {{
              if (location.href === {href}) channel.objects.board.select(new URL(nav.dataset.selected, location.href).href);
            }});
            new MutationObserver(sync).observe(nav, {{childList:true}});
            sync();
          }}
          document.documentElement.setAttribute('data-shotbox-shot-actions','shot-cards');
          document.addEventListener('contextmenu', async e => {{
            const button = e.target.closest?.('button[data-shot-placement]');
            if (!button || !e.isTrusted || location.href !== {href}) return;
            const {{shotPlacement, shotAction}} = button.dataset;
            if (!/^[a-f0-9]{{32}}$/.test(shotPlacement) || !['assets','precomp'].includes(shotAction)) return;
            e.preventDefault(); e.stopImmediatePropagation();
            const action = shotAction + '_menu';
            try {{
              const response = await fetch({href} + 'editor-api/api/shot-cards/' + shotPlacement + '/files',
                {{credentials:'same-origin', redirect:'error', cache:'no-store', signal:AbortSignal.timeout(5000)}});
              if (!response.ok) return;
              const data = await response.json();
              if (data.actions[action] && location.href === {href}) channel.objects.board.shot(action,
                data.job_root_relative, data.actions[action], data.shot_id, data.shot_name);
            }} catch {{ /* The user can retry when the board reconnects. */ }}
          }}, true);
          document.addEventListener('click', async e => {{
            const shotAction = e.target.closest?.('button[data-shot-action][data-placement],button[data-shot-action][data-shot-placement]');
            if (shotAction) {{
              e.preventDefault();
              const {{placement, shotPlacement, shotAction: action}} = shotAction.dataset;
              if (!e.isTrusted || e.button !== 0 || location.href !== {href}) return;
              const target = shotPlacement && /^[a-f0-9]{{32}}$/.test(shotPlacement)
                ? 'editor-api/api/shot-cards/' + shotPlacement + '/files'
                : /^[0-9]+$/.test(placement || '') ? 'media/placements/' + placement + '/shot-actions/' : null;
              if (!target) return;
              try {{
                const response = await fetch({href} + target,
                  {{credentials:'same-origin', redirect:'error', cache:'no-store', signal:AbortSignal.timeout(5000)}});
                if (!response.ok) throw Error();
                const data = await response.json();
                if (location.href !== {href}) return;
                const path = data.actions[action] || '';
                const pushed = await channel.objects.board.shot(action, data.job_root_relative || '',
                  path, data.shot_id || 0, data.shot_name);
                if (pushed && shotPlacement && location.href === {href}) {{
                  const saved = await fetch({href} + target.replace(/files$/, 'controls'), {{
                    method:'POST', credentials:'same-origin', redirect:'error',
                    headers:{{'Content-Type':'application/json','X-CSRFToken':document.querySelector('[name=csrfmiddlewaretoken]').value}},
                    body:JSON.stringify({{action:'shot',fields:{{last_conform:path.split('/').pop()}}}})
                  }});
                  if (!saved.ok) window.alert('Resolve received the render. ShotBox could not save Last conform.');
                  else document.dispatchEvent(new Event('shotbox-shot-updated'));
                }}
              }} catch {{if (location.href === {href}) channel.objects.board.shot(action,'','',0,'');}}
              return;
            }}
            const button = e.target.closest?.('button[data-job-file]');
            if (button) {{
              e.preventDefault();
              const id = button.dataset.jobFile;
              if (!e.isTrusted || e.button !== 0 || location.href !== {href} || !/^[0-9]+$/.test(id)) return;
              let binding = '', path = '';
              try {{
                const response = await fetch({href} + 'media/placements/' + id + '/location/',
                  {{credentials:'same-origin', redirect:'error', cache:'no-store', signal:AbortSignal.timeout(5000)}});
                if (response.ok) {{
                  const data = await response.json();
                  binding = data.job_root_relative || '';
                  path = data.path || '';
                }}
              }} catch {{}}
              if (location.href === {href}) channel.objects.board.folder(binding, path);
              return;
            }}
            const a = e.target.closest?.('a[href]');
            if (a?.protocol !== 'shotbox-reveal:') return;
            e.preventDefault();
            if (e.isTrusted && e.button === 0 && location.href === {href})
              channel.objects.board.link(a.href);
          }}, true);
        }}));
    """)
    page.scripts().insert(script)


class BoardWindow(QWidget):
    closed = pyqtSignal()
    logged_out = pyqtSignal()
    pop_out_requested = pyqtSignal()
    select_requested = pyqtSignal(QUrl)

    def __init__(self, parent, url, title, sessions=None, *, embedded=False, artist_username=None, artist_id=None):
        super().__init__(parent, Qt.WindowType.Widget if embedded else Qt.WindowType.Window)
        self.setWindowTitle(f"Job Board — {title}")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(1200, 800)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        recovery = QWidget(self)
        recovery.setAutoFillBackground(True)
        toolbar = QHBoxLayout(recovery)
        layout.addWidget(recovery)
        self._board = url
        self.common_url = QUrl(url)
        self.common_url.setPath(re.sub(r'/personal/[0-9]+/$', '/', url.path()))
        self._selector = None
        if embedded:
            self._selector = QScrollArea(recovery)
            self._selector.setFrameShape(QFrame.Shape.NoFrame)
            self._selector.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self._selector.setWidgetResizable(True)
            self._selector.setFixedHeight(37)
            toolbar.addWidget(self._selector, 1)
        self.status = QLabel()
        toolbar.addWidget(self.status, 0 if embedded else 1)
        self.retry = QPushButton('Retry')
        self.retry.setObjectName('retry_board')
        self.retry.hide()
        toolbar.addWidget(self.retry)
        if embedded:
            pop_out = QPushButton('Pop out')
            pop_out.setObjectName('pop_out_board')
            pop_out.clicked.connect(self.pop_out_requested.emit)
            toolbar.addWidget(pop_out)
        browser = QPushButton('Open in browser')
        browser.setObjectName('open_browser')
        browser.clicked.connect(lambda: self._open_browser(url))
        toolbar.addWidget(browser)
        if not embedded:
            pin = QPushButton('Always on top')
            pin.setObjectName('pin_board')
            pin.setCheckable(True)
            pin.toggled.connect(self._set_pinned)
            toolbar.addWidget(pin)
        self.shell = None
        self.view = None
        self._epoch = 0
        self.open_shot_nuke = None
        self._menu_shot_cards = {}
        view_class = board_view_class()
        if view_class is None:
            self.status.setText('Embedded browser unavailable. Open in browser to use your browser session.')
            self.resize(740, 100)
            return
        from PyQt6.QtWebEngineCore import QWebEngineSettings
        view = view_class(self)
        view.setPage((sessions or BoardSessions()).page(url, view))
        if isinstance(artist_username, str) and artist_username and '@' not in artist_username:
            # A top-level document hint, never a navigation parameter or header.
            import ipaddress
            from PyQt6.QtWebEngineCore import QWebEngineScript
            try:
                ipaddress.ip_address(artist_username)
            except ValueError:
                hint = QWebEngineScript()
                hint.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
                hint.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
                hint.setRunsOnSubFrames(False)
                href = json.dumps(bytes(url.toEncoded()).decode('ascii'))
                hint.setSourceCode(f'if (location.href === {href}) window.shotboxCursorArtist = '
                                   + json.dumps(artist_username[:32]) + ';')
                view.page().scripts().insert(hint)
        self.view = view
        if not embedded:
            from job_board_shell import JobBoardShell
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.shell = JobBoardShell(self, url, recovery)
        view.setContextMenuPolicy(Qt.ContextMenuPolicy.PreventContextMenu)
        _install_reveal(view.page(), url, self._reveal_link, self.shell, self._reveal, self._open_shot_action, self._update_selector, self.select_requested.emit)
        view.settings().setUnknownUrlSchemePolicy(
            QWebEngineSettings.UnknownUrlSchemePolicy.DisallowUnknownUrlSchemes)
        view.page().newWindowRequested.connect(self._open_image_source)
        self._projects = board_projects_root()
        QApplication.instance().installEventFilter(self)
        view.urlChanged.connect(self._invalidate)
        layout.addWidget(view, 1)
        logout_url = self.common_url.resolved(QUrl('../../../logout/'))
        self._logout_requested = False
        view.page().navigationRequested.connect(
            lambda request: self._navigation_started(request, logout_url))
        view.loadFinished.connect(self._load_finished)
        from PyQt6.QtWebEngineCore import QWebEngineHttpRequest
        initial = QWebEngineHttpRequest(url)
        if type(artist_id) is int and artist_id > 0:
            initial.setHeader(b'X-ShotBox-Board-Artist', str(artist_id).encode('ascii'))
        self.retry.clicked.connect(lambda: view.load(initial))
        view.load(initial)

    def _board_target(self, target):
        return (_origin(target) == _origin(self.common_url) and not target.userInfo()
                and not target.hasQuery() and not target.hasFragment()
                and re.fullmatch(re.escape(self.common_url.path()) + r'(?:personal/[0-9]+/)?', target.path()))

    def _update_selector(self, raw):
        if self._selector is None or self.view.url() != self._board:
            return
        rows = json.loads(raw)
        container = QWidget()
        bar = QHBoxLayout(container)
        bar.setContentsMargins(0, 0, 0, 0)
        for tag, label, href in rows:
            if tag == 'SPAN':
                bar.addWidget(QLabel(label))
                continue
            button = QPushButton(label)
            if tag == 'A':
                target = self._board.resolved(QUrl(href))
                if not self._board_target(target):
                    continue
                button.setCheckable(True)
                button.setChecked(target == self._board)
                button.clicked.connect(lambda checked, url=target: self.select_requested.emit(url))
            elif tag == 'BUTTON':
                button.clicked.connect(lambda: self.view.page().runJavaScript(
                    "document.querySelector('#canvas-selector button')?.click()"))
            bar.addWidget(button)
        bar.addStretch()
        self._selector.setWidget(container)

    def _load_finished(self, ok):
        requested, self._logout_requested = self._logout_requested, False
        # Forget local authority even if Django's signed-out landing page fails.
        if requested:
            self.logged_out.emit()
            return
        self.retry.setVisible(not ok)
        if ok and self.view.url().path() == self.common_url.resolved(QUrl('../../../login/')).path():
            self.status.setText('Sign in once here, or use Open in browser if already signed in there.')
        else:
            self.status.setText('' if ok else 'Board unavailable. Check the server, board access and feature flag.')

    def _open_image_source(self, request):
        url = request.requestedUrl()
        if request.isUserInitiated() and self.view.url() == self._board and public_image_url(url):
            source = json.dumps(url.toString(QUrl.ComponentFormattingOption.FullyEncoded))
            self.view.page().runJavaScript(
                f"[...document.querySelectorAll('.item[data-kind=image] img, .online-reference img')]"
                f".some(image => image.src === {source})",
                lambda matched: self._open_browser(url) if matched is True else None,
            )

    def _open_browser(self, url):
        if not QDesktopServices.openUrl(url):
            self.status.setText('Could not launch the default browser.')

    def _set_pinned(self, pinned):
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, pinned)
        self.show()

    def _navigation_started(self, request, logout):
        ignored = QUrl.UrlFormattingOption.RemoveQuery | QUrl.UrlFormattingOption.RemoveFragment
        target = request.url()
        if target.scheme() == 'shotbox-reveal':
            request.reject()
            return
        if (not request.isMainFrame() or _origin(target) != _origin(self._board)
                or target.userInfo()):
            request.reject()
            return
        if self._board_target(target) and target != self._board:
            request.reject()
            QTimer.singleShot(0, lambda: self.select_requested.emit(target) if not sip.isdeleted(self) else None)
            return
        self._invalidate()
        if request.url().matches(logout, ignored):
            self._logout_requested = True

    def _invalidate(self, *_):
        self._epoch += 1

    def _with_binding(self, action, unavailable=None, *, for_drop=False):
        """Read the server-verified binding using the isolated board session."""
        view, epoch = self.view, self._epoch
        def current():
            return not sip.isdeleted(view) and self._epoch == epoch and view.url() == self._board
        if not current():
            return
        href = json.dumps(bytes(self._board.toEncoded()).decode('ascii'))
        key = json.dumps('binding_' + uuid4().hex)
        script = f"""if (location.href === {href}) {{
          const drop = {json.dumps(for_drop)} && document.querySelector('#editor-config')?.dataset.dropBinding === '1';
          fetch({href} + (drop ? 'media/drop-binding/' : 'snapshot/'),
            {{credentials:'same-origin', redirect:'error', cache:'no-store', signal:AbortSignal.timeout(5000)}})
            .then(async r => {{
              const data = await r.json();
              globalThis[{key}] = r.ok ? {{folder:data.job_root_relative, verify:drop && data.verify_file}}
                : {{error:data.detail || 'The board server denied access to the job folder.'}};
            }})
            .catch(() => globalThis[{key}] = {{error:'Could not retrieve the job folder. Check the board connection and session.'}});
        }}"""
        # Async results cannot be returned as promises by runJavaScript. Poll only
        # this isolated world's one-shot result; drop callbacks on navigation/close.
        view.page().runJavaScript(script, 1)
        def poll(remaining):
            if not current():
                return
            def result(value):
                if not current():
                    return
                if value is None and remaining:
                    QTimer.singleShot(50, lambda: poll(remaining - 1))
                elif isinstance(value, dict) and value.get('folder'):
                    if for_drop:
                        action(value['folder'], value.get('verify', False))
                    else:
                        action(value['folder'])
                elif unavailable:
                    reason = 'Timed out retrieving the job folder.'
                    if isinstance(value, dict):
                        reason = value.get('error') or 'This board has no accessible bound job folder. Check its binding and server mount.'
                    unavailable(reason)
            view.page().runJavaScript(
                f'(() => {{const v=globalThis[{key}];delete globalThis[{key}];return v}})()', 1, result)
        poll(100)

    def _reveal_link(self, href):
        relative = reveal_relative(QUrl(href, QUrl.ParsingMode.StrictMode))
        if relative and self.view.url() == self._board:
            self._with_binding(lambda binding: self._reveal(binding, relative))

    def _reveal(self, binding, relative):
        if self.view.url() != self._board:
            return
        path = bound_file(self._projects, binding, relative)
        if path is None:
            self._drop_notice("Cannot locate this linked file on the job mount.")
        elif not reveal_file(path):
            self._drop_notice("Could not open the containing folder.")

    def _open_shot_action(self, action, binding, relative, shot_id, title):
        if self.view.url() != self._board:
            return
        folders = {'shot', 'matchmove', 'precomp', 'assets', 'assets_menu', 'precomp_menu'}
        if action.startswith("project:"):
            action = "project"
        elif action.startswith("cg:"):
            action = "cg"
        if action not in folders | {'nuke', 'project', 'cg', 'render', 'render_sequence'}:
            return
        target = bound_file(self._projects, binding, relative, directory=action in folders or action == "render_sequence")
        if target is None:
            return self._drop_notice('This shot file or folder is unavailable on the job mount.')
        try:
            if action == 'nuke' and target.suffix.lower() == '.nk':
                if self.open_shot_nuke and shot_id:
                    self.open_shot_nuke(shot_id, title, str(target))
                else:
                    from filesIO import Folders
                    Folders().open_file(str(target))
            elif action == 'project' and target.suffix.lower() == '.3de':
                from matchmove_helpers import open_3de_project
                open_3de_project(str(target))
            elif action in ('assets_menu', 'precomp_menu'):
                from PyQt6.QtGui import QCursor
                from PyQt6.QtWidgets import QMenu
                from widgets import ShotCard
                # The Assets menu can launch a nonmodal CG dialog parented to the card.
                key = (shot_id, str(target))
                if key not in self._menu_shot_cards:
                    self._menu_shot_cards[key] = ShotCard(dict(id=shot_id, title=title, base_path=str(target)), parent=self)
                    self._menu_shot_cards[key].hide()
                card = self._menu_shot_cards[key]
                menu = QMenu(card)
                try:
                    if action == 'assets_menu':
                        card._populate_assets_menu(menu)
                    else:
                        card._populate_precomp_menu(menu)
                    menu.exec(QCursor.pos())
                finally:
                    menu.deleteLater()
            elif action == 'cg' and target.suffix.lower() in ('.hip', '.blend'):
                from cg_asset_actions import configured_scene
                from cg_asset_helpers import open_scene
                open_scene(target, configured_scene(target))
            elif action == 'render_sequence' or (action == 'render' and target.suffix.lower() == '.mov'):
                from filesIO import Folders
                if Folders().push2dvr(str(target), shot_name=title):
                    return True
                self._drop_notice('Resolve could not import this render.')
            elif action in folders and not QDesktopServices.openUrl(QUrl.fromLocalFile(str(target))):
                self._drop_notice('Could not open the shot folder.')
        except (OSError, ValueError, RuntimeError) as exc:
            self._drop_notice(f'Could not open the shot target: {exc}')

    def _drop_notice(self, reason):
        # The pop-out hides the Qt toolbar. Show the reason on the board itself.
        if self.view.url() == self._board:
            href = json.dumps(bytes(self._board.toEncoded()).decode('ascii'))
            self.view.page().runJavaScript(f'if(location.href === {href} && typeof notice === "function") notice({json.dumps(reason)})')
        self.status.setText(reason)

    def _drop(self, binding, path, point, verify=False):
        if not _relative(binding) or '/' in binding:
            return self._drop_notice('No usable job folder is bound to this board.')
        try:
            root = self._projects.resolve(strict=True) / binding
            relative = path.resolve(strict=True).relative_to(root).as_posix()
        except (ValueError, RuntimeError, OSError):
            return self._drop_notice('Cannot link this file: it must be inside this board’s bound job folder.')
        if bound_file(self._projects, binding, relative) is None:
            return self._drop_notice("Cannot link this file: check the job mount and file location.")
        if verify:
            epoch = self._epoch
            self._drop_notice('Checking the dropped file against the job copy…')
            future = _drop_workers.submit(_file_digest, path)
            def finished():
                if sip.isdeleted(self) or self._epoch != epoch or self.view.url() != self._board:
                    return
                if not future.done():
                    QTimer.singleShot(100, finished)
                    return
                try:
                    digest = future.result()
                except OSError:
                    self._drop_notice('Could not read the dropped file. Check the job mount.')
                    return
                self._send_drop(relative, point, {'folder': binding, 'sha256': digest})
            finished()
        else:
            self._send_drop(relative, point)

    def _send_drop(self, relative, point, proof=None):
        zoom = self.view.zoomFactor()
        args = json.dumps([relative, point.x()/zoom, point.y()/zoom, proof])
        href = json.dumps(bytes(self._board.toEncoded()).decode('ascii'))
        self.view.page().runJavaScript(f"""if (location.href === {href}) {{
          const [path,x,y,proof] = {args};
          const rect = document.getElementById('canvas')?.getBoundingClientRect();
          window.shotboxBoardNativeDrop?.(path, Math.round(x-(rect?.left ?? 0)),
                                              Math.round(y-(rect?.top ?? 0)), proof);
        }}""")

    def eventFilter(self, target, event):
        kind = event.type()
        if kind not in (QEvent.Type.DragEnter, QEvent.Type.DragMove, QEvent.Type.Drop):
            return False
        view = self.view
        if not isinstance(target, QWidget) or not view or (target != view and not view.isAncestorOf(target)):
            return False
        from job_board_mime import drop_files, renderer_web_drop, web_drop_fields
        mime = event.mimeData()
        if view.url() != self._board:
            event.ignore()
            return True
        if renderer_web_drop(mime):
            event.acceptProposedAction()
            if kind == QEvent.Type.Drop:
                point = target.mapTo(view, event.position().toPoint())
                zoom = view.zoomFactor()
                args = json.dumps([web_drop_fields(mime), point.x()/zoom, point.y()/zoom])
                href = json.dumps(bytes(self._board.toEncoded()).decode('ascii'))
                # WebEngine can discard browser MIME formats during native drag conversion.
                # Feed the original references to the same DOM handler as a browser drop.
                view.page().runJavaScript(f"""if (location.href === {href}) {{
                  const [fields, clientX, clientY] = {args};
                  const dataTransfer = new DataTransfer();
                  for (const [type, value] of Object.entries(fields)) dataTransfer.setData(type, value);
                  document.elementFromPoint(clientX, clientY)?.dispatchEvent(new DragEvent('drop', {{
                    dataTransfer, clientX, clientY, bubbles: true, cancelable: true
                  }}));
                }}""")
            return True
        paths = drop_files(mime)
        reason = None
        if not paths:
            reason = 'No readable local file was offered. Drag a file from Files or use Import media.'
        elif not event.possibleActions() & Qt.DropAction.CopyAction:
            reason = 'This board requires a copy. Hold Ctrl while dragging from Files.'
        elif (not mime.hasHtml() and all(p.suffix.lower() in {'.mp4', '.webm', '.mov'}
                and Path(u.toLocalFile()).is_file() for p, u in zip(paths, mime.urls()))):
            # Chromium supplies the selected bytes. The editor links job matches
            # and offers an upload for references from anywhere else.
            return False
        elif all(p.suffix.lower() in {'.png', '.jpg', '.jpeg', '.gif', '.webp', '.mp4', '.webm', '.mov'}
                 and not p.is_relative_to(self._projects.resolve())
                 and not Path(convert_path(u.toLocalFile())).is_relative_to(self._projects)
                 for p, u in zip(paths, mime.urls())) and not mime.hasHtml():
            return False  # Chromium grants only user-dropped Files; never pass paths to JS.
        elif len(paths) != 1:
            reason = 'Project files must be linked one at a time from the bound job folder.'
        elif mime.hasHtml() and not paths[0].is_relative_to(self._projects.resolve()):
            reason = 'Ambiguous file and HTML drop. Use Import media to choose the file.'
        if reason:
            if kind == QEvent.Type.DragEnter:
                self._drop_notice(reason)
            event.ignore()
        else:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            if kind == QEvent.Type.Drop:
                point = target.mapTo(view, event.position().toPoint())
                self._with_binding(lambda binding, verify: self._drop(binding, paths[0], point, verify),
                                   self._drop_notice, for_drop=True)
        return True  # Never also deliver to Chromium's HTML drop handler.

    def closeEvent(self, event):
        if self.shell:
            self.shell.revoke()
        self._invalidate()
        self.closed.emit()
        super().closeEvent(event)
