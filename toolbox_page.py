"""Toolbox page for project setup and reusable utilities."""

from themes import set_widget_style

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication,
    QGroupBox,
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QSizePolicy,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

import copy_speed_ramps_up
from board_session import BoardSessions
from job_board import BoardWindow, board_url, board_view_class, boards_enabled


def _connect_to_resolve():
    """Return ShotBox's Resolve connection and an optional error message."""
    try:
        import DaVinciResolveScript as dvr_script
    except Exception as error:
        return None, f"Could not load the DaVinci Resolve scripting API: {error}"

    try:
        resolve = dvr_script.scriptapp("Resolve")
    except Exception as error:
        return None, f"Could not connect to DaVinci Resolve: {error}"

    if not resolve:
        return None, "Could not connect to DaVinci Resolve. Is Resolve open?"
    return resolve, None


class BoardsTab(QWidget):
    def __init__(self, tabs, toolbox):
        super().__init__(tabs)
        self.tabs, self.toolbox = tabs, toolbox
        self.editor = None
        if QApplication.platformName() == 'xcb' and board_view_class() is not None:
            # Select a composited surface before the main window is shown.
            # Adding WebEngine to a visible raster window recreates its X11 window.
            from PyQt6.QtOpenGLWidgets import QOpenGLWidget
            self._surface_widget = QOpenGLWidget(self)
            self._surface_widget.hide()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        self.message = QLabel('Select a job on a configured ShotBox server.')
        self.message.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.message)

    def clear(self):
        if self.editor is not None:
            editor, self.editor = self.editor, None
            self.layout().removeWidget(editor)
            editor.close()  # Invalidate native callbacks; WA_DeleteOnClose disposes the page.
        self.message.setText('Board session closed. Select Boards again to reopen.')
        self.message.show()

    def refresh(self, job, url):
        if self.editor is not None:
            if self.editor.common_url == url:
                return
            self.clear()
        if url is None:
            self.message.setText('Select a job on a configured ShotBox server.')
        elif self.tabs.currentWidget() is self:
            self.editor = self.toolbox._board_view(self, url, job, embedded=True)
            self.message.hide()
            self.layout().addWidget(self.editor)


class ToolboxPage(QWidget):
    """Landing page for project setup workflows and frequently used tools."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._tool_windows = {}
        self.board_windows = {}
        self.boards_tab = None
        self._board_sessions = BoardSessions()
        self._setup_ui()

    def _setup_ui(self) -> None:
        self.setObjectName("toolbox_page")
        set_widget_style(self, """
            QWidget#toolbox_page QLabel { background: transparent; }
            QLabel#toolbox_title { font-size: 28px; font-weight: bold; color: #F3F4F6; }
            QLabel#toolbox_description { color: #9CA3AF; font-size: 13px; }
            QLabel#toolbox_section { color: #FF8659; font-size: 11px; font-weight: bold; }
            QGroupBox#copy_speed_ramps_group {
                background: #22262E; border: 1px solid #363D49;
                border-radius: 10px; margin-top: 14px; padding-top: 16px;
                font-size: 18px; font-weight: bold; color: #F3F4F6;
            }
            QGroupBox#copy_speed_ramps_group::title {
                subcontrol-origin: margin; subcontrol-position: top left;
                left: 22px; padding: 0 8px;
            }
            QLabel#toolbox_tool_description { color: #B7BFCC; font-size: 13px; }
            QLabel#copy_speed_ramps_guide { color: #D4D9E2; font-size: 13px; }
            QLabel#toolbox_requirement { color: #909BAB; font-size: 11px; }
            QLabel#copy_speed_ramps_status {
                color: #AAB6C7; font-size: 12px; padding-top: 4px;
            }
            QFrame#toolbox_divider { background: #363D49; border: none; max-height: 1px; }
            QPushButton#copy_speed_ramps_button {
                background: #FF6B35; color: #171A20; border: 1px solid #FF6B35;
                border-radius: 6px; padding: 11px 18px; font-size: 12px;
                font-weight: bold; text-transform: none;
            }
            QPushButton#copy_speed_ramps_button:hover { background: #FF8659; border-color: #FF8659; }
            QPushButton#copy_speed_ramps_button:pressed { background: #E45B29; }
            QPushButton#copy_speed_ramps_button:focus { border: 1px solid #FFE0D2; }
            QPushButton#copy_speed_ramps_button:disabled {
                background: #343B47; border-color: #343B47; color: #919BAC;
            }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        layout.addWidget(scroll)

        canvas = QWidget()
        canvas_layout = QHBoxLayout(canvas)
        canvas_layout.setContentsMargins(32, 32, 32, 32)
        content = QWidget()
        content.setMaximumWidth(720)
        content.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(12)
        canvas_layout.addWidget(content, 1, Qt.AlignmentFlag.AlignTop)
        canvas_layout.addStretch(0)
        scroll.setWidget(canvas)

        title = QLabel("Toolbox")
        title.setObjectName("toolbox_title")
        content_layout.addWidget(title)

        description = QLabel("Project setup and everyday tools for your workflow.")
        description.setObjectName("toolbox_description")
        description.setWordWrap(True)
        content_layout.addWidget(description)
        content_layout.addSpacing(20)

        section = QLabel("DAVINCI RESOLVE  /  TIMELINE TOOLS")
        section.setObjectName("toolbox_section")
        section.setWordWrap(True)
        content_layout.addWidget(section)

        speed_ramps_group = QGroupBox("Copy Speed Ramps Up")
        speed_ramps_group.setObjectName("copy_speed_ramps_group")
        speed_ramps_layout = QVBoxLayout(speed_ramps_group)
        speed_ramps_layout.setContentsMargins(24, 28, 24, 24)
        speed_ramps_layout.setSpacing(18)

        tool_description = QLabel("Transfer speed ramps to the clips on the video layer above.")
        tool_description.setObjectName("toolbox_tool_description")
        tool_description.setWordWrap(True)
        speed_ramps_layout.addWidget(tool_description)

        guide = QLabel(
            '<p style="margin-top: 0;"><b>How to use</b></p>'
            '<p>1. Put each clip that already has a speed ramp on the lower video layer.</p>'
            '<p>2. Put the clip that should receive the ramp directly above it.</p>'
            '<p>3. Align the visible starts of both clips exactly, then click the button.</p>'
            '<p style="color: #9CA3AF; margin-bottom: 0;">All matching pairs on the current '
            'timeline are processed. ShotBox creates and opens a new timeline; '
            'the original timeline is left unchanged.</p>'
        )
        guide.setObjectName("copy_speed_ramps_guide")
        guide.setWordWrap(True)
        speed_ramps_layout.addWidget(guide)

        divider = QFrame()
        divider.setObjectName("toolbox_divider")
        divider.setFixedHeight(1)
        speed_ramps_layout.addWidget(divider)

        requirement = QLabel("Open a timeline in DaVinci Resolve to use this tool.")
        requirement.setObjectName("toolbox_requirement")
        requirement.setWordWrap(True)
        speed_ramps_layout.addWidget(requirement)

        self.copy_speed_ramps_button = QPushButton("Copy Speed Ramps Up")
        self.copy_speed_ramps_button.setObjectName("copy_speed_ramps_button")
        self.copy_speed_ramps_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.copy_speed_ramps_button.clicked.connect(self._copy_speed_ramps_up)
        speed_ramps_layout.addWidget(self.copy_speed_ramps_button, 0, Qt.AlignmentFlag.AlignLeft)

        self.copy_speed_ramps_status = QLabel("Ready.")
        self.copy_speed_ramps_status.setObjectName("copy_speed_ramps_status")
        self.copy_speed_ramps_status.setWordWrap(True)
        self.copy_speed_ramps_status.setTextFormat(Qt.TextFormat.PlainText)
        speed_ramps_layout.addWidget(self.copy_speed_ramps_status)
        content_layout.addWidget(speed_ramps_group)

        self.board_button = QPushButton("Open Job Board")
        self.board_button.setObjectName("open_job_board")
        self.board_button.setEnabled(False)
        content_layout.addWidget(self.board_button)

        from toolbox.registry import TOOLS
        content_layout.addSpacing(20)
        for tool in TOOLS:
            group = QGroupBox(tool.title)
            tool_layout = QVBoxLayout(group)
            description = QLabel(tool.description)
            description.setWordWrap(True)
            tool_layout.addWidget(description)
            button = QPushButton("Open " + tool.title)
            button.setObjectName("open_" + tool.id)
            button.clicked.connect(lambda _checked=False, entry=tool: self._open_tool(entry))
            tool_layout.addWidget(button)
            content_layout.addWidget(group)

    def bind_job_board(self, active_job, server_url, open_shot_nuke=None, artist_id=None):
        self._artist_id = artist_id
        self._open_shot_nuke = open_shot_nuke
        self._board_context = lambda: (active_job(), server_url())
        self.board_button.clicked.connect(self._open_job_board)
        self.refresh_job_board()

    def refresh_job_board(self):
        job, server = self._board_context()
        enabled = boards_enabled()
        if self.boards_tab is not None:
            self.boards_tab.refresh(job, board_url(server, job) if enabled else None)
        self.board_button.setEnabled(enabled and board_url(server, job) is not None)
        self.board_button.setToolTip('Select a job on a configured ShotBox server.' if enabled
                                     else 'Job Boards are disabled on this desktop.')

    def create_boards_tab(self, tabs):
        self.boards_tab = BoardsTab(tabs, self)
        tabs.addTab(self.boards_tab, 'Boards')
        tabs.currentChanged.connect(self.refresh_job_board)
        return self.boards_tab

    def _board_view(self, parent, url, job, *, embedded=False):
        from http_help import DjangoAPI
        window = BoardWindow(parent, url, job.get('title') or job['id'],
                             self._board_sessions, embedded=embedded,
                             artist_username=DjangoAPI.get_current_username(),
                             artist_id=self._artist_id() if self._artist_id else None)
        window.open_shot_nuke = self._open_shot_nuke
        from board_pair_controls import attach
        attach(window, window.common_url)
        if embedded:
            window.pop_out_requested.connect(lambda: self._open_job_board(selected=window._board))
            def select(target):
                tab = self.boards_tab
                if tab.editor is window and target != window._board and window._board_target(target):
                    tab.clear()
                    tab.editor = self._board_view(tab, target, job, embedded=True)
                    tab.message.hide()
                    tab.layout().addWidget(tab.editor)
            window.select_requested.connect(select)
        window.logged_out.connect(self.close_boards)
        return window

    def _open_job_board(self, *, selected=None):
        job, server = self._board_context()
        url = board_url(server, job)
        if url is None or not boards_enabled():
            return
        if selected is not None:
            url = selected
        self._show_board_popout(url, job)

    def _show_board_popout(self, url, job, replacing=None):
        key = url.toString()
        window = self.board_windows.get(key)
        if window is None:
            window = self._board_view(self.window(), url, job)
            if replacing is not None:
                window.setGeometry(replacing.normalGeometry() if replacing.isMaximized() else replacing.geometry())
                window.setWindowState(replacing.windowState())
                if window.shell and replacing.shell:
                    window.shell.top = replacing.shell.top
                    window.shell.glass = replacing.shell.glass
            self.board_windows[key] = window
            def select(target):
                if (self.board_windows.get(key) is window and window.view.url() == window._board
                        and target != window._board and window._board_target(target)):
                    self._show_board_popout(target, job, replacing=window)
            window.select_requested.connect(select)
            window.closed.connect(lambda: self.board_windows.pop(key, None))
        if window.isMinimized():
            window.showNormal()
        else:
            window.show()
        window.raise_()
        window.activateWindow()
        if replacing is not None:
            replacing.close()

    def close_boards(self):
        self._board_sessions.reset()
        if self.boards_tab is not None:
            self.boards_tab.clear()
        for window in list(self.board_windows.values()):
            window.close()

    def _open_tool(self, tool):
        window = self._tool_windows.get(tool.id)
        if window is None:
            try:
                window = tool.open(self.window())
            except Exception as exc:
                message = f"Could not open {tool.title}: {exc}"
                if tool.id == "shotbox_matte":
                    message += "\nCheck Settings → Plugins."
                QMessageBox.warning(self, tool.title, message)
                return
            if window is None:  # Detached tools manage their own windows.
                return
            self._track_tool_window(tool.id, window)
        window.showNormal()
        window.raise_()
        window.activateWindow()

    def _track_tool_window(self, key, window):
        self._tool_windows[key] = window
        window.setProperty("shotboxToolId", key)
        window.destroyed.connect(self._tool_window_destroyed)

    def _tool_window_destroyed(self, window):
        self._tool_windows.pop(window.property("shotboxToolId"), None)

    def has_busy_tools(self):
        return any(window.is_busy() for window in self._tool_windows.values())

    def open_roto(self, source_frame):
        from pathlib import Path
        from toolbox.shotbox_matte.plugin import open_roto

        source_frame = str(Path(source_frame).resolve())
        window = self._tool_windows.get("shotbox_roto")
        if window is None:
            try:
                window = open_roto(self.window(), source_frame)
            except Exception as exc:
                QMessageBox.warning(self, "Generate Roto", f"Could not open Matte: {exc}\nCheck Settings → Plugins.")
                return
            self._track_tool_window("shotbox_roto", window)
        elif window.source_frame != source_frame:
            if window.is_busy():
                window.showNormal()
                window.raise_()
                window.activateWindow()
                QMessageBox.information(window, "Roto is busy",
                    "Finish or cancel the current Matte work before choosing another sequence.")
                return
            window.load_source(source_frame)
        window.showNormal()
        window.raise_()
        window.activateWindow()

    def close_tools(self):
        self.close_boards()
        for window in list(self._tool_windows.values()):
            window.close()

    def _copy_speed_ramps_up(self) -> None:
        title = "Copy Speed Ramps Up"
        self.copy_speed_ramps_button.setEnabled(False)
        self.copy_speed_ramps_button.setText("Running...")
        self.copy_speed_ramps_status.setText("Connecting to DaVinci Resolve...")
        QApplication.processEvents()

        try:
            resolve, connection_error = _connect_to_resolve()
            if connection_error:
                result = {"success": False, "message": connection_error, "warnings": []}
            else:
                self.copy_speed_ramps_status.setText("Copying speed ramps...")
                QApplication.processEvents()
                result = copy_speed_ramps_up.run(resolve)
        except Exception as error:
            result = {
                "success": False,
                "message": f"Copy Speed Ramps Up failed: {error}",
                "warnings": [],
            }
        finally:
            self.copy_speed_ramps_button.setText("Copy Speed Ramps Up")
            self.copy_speed_ramps_button.setEnabled(True)

        if not isinstance(result, dict):
            result = {
                "success": False,
                "message": "The tool returned an invalid result.",
                "warnings": [],
            }

        message = str(result.get("message") or "The tool returned no status message.")
        warnings = [str(warning) for warning in (result.get("warnings") or [])]

        if result.get("success"):
            dialog_message = message
            if warnings:
                dialog_message += "\n\nWarnings:\n- " + "\n- ".join(warnings)
            self.copy_speed_ramps_status.setText(dialog_message)
            QMessageBox.information(self, title, dialog_message)
        else:
            self.copy_speed_ramps_status.setText(message)
            QMessageBox.critical(self, title, message)
