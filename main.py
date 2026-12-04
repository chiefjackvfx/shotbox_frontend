from __future__ import annotations

# main.py
"""
ShotBox Main Application
"""
import os
import sys
import platform
import importlib
from pathlib import Path

# Qt's FFmpeg backend dumps every video's metadata at info level. Apply this
# before Qt loads; later user-supplied rules can explicitly re-enable the dump.
os.environ["QT_LOGGING_RULES"] = (
    "qt.multimedia.ffmpeg.mediadataholder.info=false;"
    + os.environ.get("QT_LOGGING_RULES", "")
)

if __name__ == "__main__":
    try:
        from startup_banner import print_banner

        print_banner()
    except Exception:
        # Terminal diagnostics must never prevent the desktop app from opening.
        pass

from PyQt6 import QtWidgets
from PyQt6.QtCore import QProcess, QTimer, Qt, qInstallMessageHandler
from PyQt6.QtWidgets import QMainWindow, QMessageBox, QTabWidget, QSizePolicy

from startup_tabs import STARTUP_TABS
from artist_picker import ProfileIris, motion_enabled
from input_behaviour import install_input_wheel_guard

import app_update
import plugins_install
from app_version import APP_VERSION
from themes import apply_theme, create_theme_header, set_widget_style
from workday_countdown import WorkdayCountdown
from special_events import SpecialEventController
import http_help
import filesIO
from duration_updater import DurationUpdaterPage
from settings import SettingsPage, get_settings_manager
from toolbox_page import ToolboxPage
from page_nukedash import page_nukedash
from nuke_headless_tasks import PreviewConfig
import widgets as widgets_module  # For updating BASE_URL
from shotbox_notifications import NotificationSystem

ENABLE_ASSIGNMENT_BOARD = False  # Default for restoring the Assignment Board tab on next launch.
ENABLE_REVIEW_PAGE = False  # Default for restoring the Review tab on next launch.
ENABLE_ACTIVITY_PAGE = False  # Default for restoring the Activity tab on next launch.
ENABLE_IMPORT_PAGE = False  # Default for restoring the Import tab on next launch.
ENABLE_XML_IMPORT_PAGE = False  # Default for restoring the XML Import tab on next launch.
ENABLE_TIMELINE_IMPORT_PAGE = False


def _load_optional_class(enabled: bool, module_name: str, class_name: str):
    if not enabled:
        return None
    module = importlib.import_module(module_name)
    return getattr(module, class_name, None)


def _show_automatic_update_dialog(parent, status: app_update.UpdateStatus) -> str:
    """Show the startup update prompt and return the selected action."""
    dialog = QMessageBox(parent)
    dialog.setIcon(QMessageBox.Icon.Information)
    dialog.setWindowTitle("ShotBox Update Available")
    dialog.setText(
        "A ShotBox update is available.\n\n"
        f"Installed: {status.current_display}\n"
        f"Latest: {status.remote_display or 'origin/main'}"
    )

    details = [status.status_message]
    if status.changelog_preview:
        details.extend(("", "What's new:", status.changelog_preview))
    dialog.setInformativeText("\n".join(details))

    if status.can_update:
        action_button = dialog.addButton(
            "Update Now", QMessageBox.ButtonRole.AcceptRole
        )
        action_name = "update"
    else:
        action_button = dialog.addButton(
            "Open Settings", QMessageBox.ButtonRole.ActionRole
        )
        action_name = "settings"

    remind_button = dialog.addButton(
        "Remind Later", QMessageBox.ButtonRole.RejectRole
    )
    dialog.setDefaultButton(remind_button)
    dialog.setEscapeButton(remind_button)
    dialog.exec()

    if dialog.clickedButton() is action_button:
        return action_name
    return "later"


# Get the directory where this script is located (for cross-platform path handling)
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
UI_DIR = os.path.join(SCRIPT_DIR, "ui")

# Debug flags - can be toggled from settings
DEBUG_GENERAL = False
DEBUG_API = False
DEBUG_UI = False
DEBUG_NOTIFICATIONS = False
DEBUG_PROJECT_LOAD_PROFILER = False

_qt_message_handler_prev = None


def _qt_message_filter(msg_type, context, message):
    global _qt_message_handler_prev
    if "QObject::disconnect" in message and "QFFmpeg::" in message:
        return
    if _qt_message_handler_prev:
        _qt_message_handler_prev(msg_type, context, message)


def _set_qt_multimedia_warning_filter(enabled: bool) -> None:
    global _qt_message_handler_prev
    if enabled:
        if _qt_message_handler_prev is None:
            _qt_message_handler_prev = qInstallMessageHandler(_qt_message_filter)
    else:
        if _qt_message_handler_prev is not None:
            qInstallMessageHandler(_qt_message_handler_prev)
            _qt_message_handler_prev = None

# Only set XCB platform on Linux (Windows auto-detects the correct plugin)
if platform.system() == "Linux":
    os.environ.setdefault("QT_QPA_PLATFORM", "xcb")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        install_input_wheel_guard(QtWidgets.QApplication.instance())
        
        # Initialize settings manager first
        self._settings_manager = get_settings_manager()
        self._special_event = SpecialEventController(self._settings_manager, self)

        self._enable_assignment_board = bool(
            self._settings_manager.get("enable_assignment_board", ENABLE_ASSIGNMENT_BOARD)
        )
        self._enable_review_page = bool(
            self._settings_manager.get("enable_review_page", ENABLE_REVIEW_PAGE)
        )
        self._enable_activity_page = bool(
            self._settings_manager.get("enable_activity_page", ENABLE_ACTIVITY_PAGE)
        )
        self._enable_import_page = bool(
            self._settings_manager.get("enable_import_page", ENABLE_IMPORT_PAGE)
        )
        self._enable_xml_import_page = bool(
            self._settings_manager.get("enable_xml_import_page", ENABLE_XML_IMPORT_PAGE)
        )
        self._enable_timeline_import_page = bool(
            self._settings_manager.get("enable_timeline_import_page", ENABLE_TIMELINE_IMPORT_PAGE)
        )
        
        # Apply settings to modules before creating pages
        self._apply_initial_settings()
        staging = getattr(self._settings_manager, "staging", False)
        if not staging:
            self._special_event.check()
        if hasattr(self._settings_manager, "artist"):
            http_help.DjangoAPI.set_current_username(self._settings_manager.artist["username"])
        else:
            http_help.DjangoAPI.set_current_user_by_id(self._settings_manager.get("django_username"))

        # Notifications
        self._notification_system = NotificationSystem()
        self._apply_notification_settings()

        self.setWindowTitle('ShotBox')
        picker = getattr(self._settings_manager, "startup_picker", None)
        if picker:
            picker.set_load_progress("Building shot dashboard…")
            picker.repaint()
        self.page_nukedash = page_nukedash()
        
        # Create the importer page
        importer_page_class = _load_optional_class(
            self._enable_import_page, "importer_page", "ImporterPage"
        )
        if importer_page_class is not None:
            self.page_importer = importer_page_class()

        self.tabs = QTabWidget()
        if self._enable_timeline_import_page:
            from presentation_widgets import NewFeatureTabBar

            self.tabs.setTabBar(NewFeatureTabBar('Import Timeline', self.tabs))
        self.tabs.addTab(self.page_nukedash, 'Tasks / Nuke dash')
        assignment_board_class = _load_optional_class(
            self._enable_assignment_board, "page_assignment_board", "AssignmentBoardPage"
        )
        if assignment_board_class is not None:
            self.page_assignment_board = assignment_board_class()
            self.tabs.addTab(self.page_assignment_board, 'Assignment Board')
        review_page_class = _load_optional_class(
            self._enable_review_page, "review_page", "ReviewPage"
        )
        if review_page_class is not None:
            self.page_review = review_page_class()
            if hasattr(self.page_review, "set_settings_manager"):
                self.page_review.set_settings_manager(self._settings_manager)
            self.tabs.addTab(self.page_review, 'Review')
        if picker:
            picker.set_load_progress("Loading workspace tabs…")
            picker.repaint()
        from timeline_review_page import TimelineReviewPage

        self.page_timeline_review = TimelineReviewPage()
        self.page_timeline_review.set_settings_manager(self._settings_manager)
        if hasattr(self.page_nukedash, "active_job_changed"):
            self.page_nukedash.active_job_changed.connect(self.page_timeline_review.set_initial_job)
        self.tabs.addTab(self.page_timeline_review, 'Timeline Review')
        if hasattr(self, "page_importer"):
            self.tabs.addTab(self.page_importer, 'Import (Legacy)')

        # XML Import V2 (combined XML parsing + Nuke setup + Django import)
        xml_import_page_class = _load_optional_class(
            self._enable_xml_import_page, "import_xml_v2", "XMLImportPage"
        )
        if xml_import_page_class is not None:
            self.page_xmlImport = xml_import_page_class()
            self.tabs.addTab(self.page_xmlImport, 'XML Import V2 (Legacy)')

        timeline_import_class = _load_optional_class(
            self._enable_timeline_import_page, 'import_timeline_page', 'ImportTimelinePage'
        )
        if timeline_import_class is not None:
            self.page_timelineImport = timeline_import_class()
            timeline_tab = self.tabs.addTab(self.page_timelineImport, 'Import Timeline')
            self.tabs.setTabToolTip(timeline_tab, 'New feature: import timelines using local media-managed clips')

        self.page_DurationUpdaterPage = DurationUpdaterPage()
        #self.tabs.addTab(self.page_DurationUpdaterPage, "Duration Updater")
        
        # Activity Page
        activity_page_class = _load_optional_class(
            self._enable_activity_page, "activity_page", "ActivityPage"
        )
        if activity_page_class is not None:
            self.page_activity = activity_page_class()
            self.tabs.addTab(self.page_activity, '📋 Activity')

        self.page_toolbox = ToolboxPage()
        self.page_toolbox.bind_job_board(self._get_active_job_data,
                                        lambda: self._settings_manager.get('server_url', ''),
                                        self.page_nukedash.open_board_nuke,
                                        lambda: self._settings_manager.get("django_username"))
        self.page_nukedash.active_job_changed.connect(self.page_toolbox.refresh_job_board)
        self.page_nukedash.jobs_data_updated.connect(self.page_toolbox.refresh_job_board)
        from job_board import boards_enabled
        if boards_enabled():
            self.page_boards = self.page_toolbox.create_boards_tab(self.tabs)
        self.tabs.addTab(self.page_toolbox, 'Toolbox')

        # Settings page (keep at the end)
        self.page_settings = SettingsPage(self._settings_manager)
        self.tabs.addTab(self.page_settings, '⚙ Settings')
        
        # Connect settings signals
        self.page_settings.settings_changed.connect(self._on_settings_changed)
        self.page_settings.server_url_changed.connect(self._on_server_url_changed)
        if hasattr(self.page_settings, "cache_clear_requested"):
            self.page_settings.cache_clear_requested.connect(self.page_timeline_review.clear_frame_cache)
        self.page_settings.nuke_locks_preview_requested.connect(self.page_nukedash.lock_clear_preview_requested)
        self.page_settings.nuke_locks_clear_requested.connect(self.page_nukedash.lock_clear_requested)
        self.page_nukedash.lock_clear_preview_ready.connect(self.page_settings.review_nuke_lock_clear_preview)
        self.page_nukedash.lock_clear_finished.connect(self.page_settings.show_nuke_lock_clear_result)
        
        shell = QtWidgets.QWidget(self)
        shell_layout = QtWidgets.QVBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)
        self._theme_header = create_theme_header(shell)
        shell_layout.addWidget(self._theme_header)
        shell_layout.addWidget(self.tabs, 1)
        self.setCentralWidget(shell)
        self.version_label = QtWidgets.QLabel(f"ShotBox v{APP_VERSION}", self)
        set_widget_style(self.version_label, "color: #9CA3AF;")
        self.version_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.version_label.setContentsMargins(0, 0, 6, 0)
        self.statusBar().setSizeGripEnabled(False)
        self.workday_countdown = WorkdayCountdown(self)
        self.statusBar().addPermanentWidget(self.workday_countdown)
        self.statusBar().addPermanentWidget(self.version_label)
        self._relax_minimum_sizes()
        
        self._shown_once = False
        self._review_sync_in_progress = False
        self._review_files_io = filesIO.Folders()
        self._review_refresh_requested = False
        self._assignment_drag_refresh_pause = False
        self._assignment_manual_refresh_pause = False
        
        # Apply saved window settings
        self._apply_window_settings()
        
        # Apply runtime settings into pages
        self._apply_runtime_settings_to_pages()
        if hasattr(self, "page_review"):
            self._wire_review_page()
        if hasattr(self, "page_assignment_board"):
            self._wire_assignment_board()
        if hasattr(self, "page_activity"):
            self._wire_activity_page()
        self._apply_startup_tab()

        self._automatic_update_check_started = False
        self._automatic_update_check_finished = False
        self._automatic_update_process = None
        self._automatic_update_initial_status = None
        self._special_event.bind_settings_page(self.page_settings)
        if not staging:
            self._start_automatic_nuke_time()
            self._special_event.start()

    def activate_staged_session(self):
        self._special_event.check()
        self._special_event.start()
        if not self.page_nukedash._awaiting_workspace:
            self.page_nukedash.set_auto_refresh_paused(False, reason="workspace_startup")
        self.page_nukedash._start_lock_maintenance_timers()
        self._start_automatic_nuke_time()

    def _start_automatic_nuke_time(self):
        from nuke_time_setup_controller import AutomaticNukeTimeSetup
        self._nuke_time_setup = AutomaticNukeTimeSetup(self)
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._nuke_time_setup.close)
        self._sync_automatic_nuke_time()

    def _sync_automatic_nuke_time(self):
        controller = getattr(self, '_nuke_time_setup', None)
        if controller is None:
            return
        server = self._settings_manager.get('server_url', '')
        artist = self._settings_manager.get('django_username')
        self.page_nukedash.set_time_reporting_context(server, artist)
        controller.set_context(server_url=server, artist_id=artist)

    def _relax_minimum_sizes(self):
        """Allow the main window to shrink below child size hints."""
        self.setMinimumSize(0, 0)
        self.tabs.setMinimumSize(0, 0)
        self.tabs.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)

        pages = [
            self.page_nukedash,
            self.page_toolbox,
            self.page_settings,
        ]
        if hasattr(self, "page_assignment_board"):
            pages.insert(1, self.page_assignment_board)
        if hasattr(self, "page_review"):
            pages.insert(1, self.page_review)
        if hasattr(self, "page_importer"):
            pages.insert(-1, self.page_importer)
        if hasattr(self, "page_xmlImport"):
            pages.insert(-1, self.page_xmlImport)
        if hasattr(self, "page_activity"):
            pages.insert(-1, self.page_activity)
        for page in pages:
            page.setMinimumSize(0, 0)
            page.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
            if isinstance(page, QMainWindow):
                central = page.centralWidget()
                if central:
                    central.setMinimumSize(0, 0)
                    central.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        
    def _on_activity_clicked(self, shot_id: int, job_id: int):
        """Handle click on activity entry - navigate to the shot."""
        # Switch to Tasks tab
        self.tabs.setCurrentWidget(self.page_nukedash)
        
        # You could expand the relevant job/timeline here if you have that functionality
        print(f"[Activity] Navigate to shot {shot_id} in job {job_id}")

    def _apply_initial_settings(self):
        """Apply settings to modules before they are instantiated."""
        # Apply server URL to http_help and widgets (must happen before any API objects are created)
        server_url = self._settings_manager.get("server_url", "http://192.168.10.207:8000")
        self._update_server_url(server_url)

        # Apply theme early (so UI and dialogs pick it up on first paint)
        theme_file = self._settings_manager.get("theme_file", "dark_v01.qss")
        self._apply_theme_file(theme_file)

        # Apply debug flags early (modules/pages can read these globals)
        global DEBUG_GENERAL, DEBUG_API, DEBUG_UI, DEBUG_NOTIFICATIONS, DEBUG_PROJECT_LOAD_PROFILER
        DEBUG_GENERAL = bool(self._settings_manager.get("debug_modes.general", False))
        DEBUG_API = bool(self._settings_manager.get("debug_modes.api_calls", False))
        DEBUG_UI = bool(self._settings_manager.get("debug_modes.ui_updates", False))
        DEBUG_NOTIFICATIONS = bool(
            self._settings_manager.get("debug_modes.notifications", False)
        )
        DEBUG_PROJECT_LOAD_PROFILER = bool(
            self._settings_manager.get("debug_modes.project_load_profiler", False)
        )
        self._debug_notifications = DEBUG_NOTIFICATIONS

        suppress_qt_warnings = bool(
            self._settings_manager.get("debug_modes.suppress_qt_multimedia_warnings", False)
        )
        _set_qt_multimedia_warning_filter(suppress_qt_warnings)

        # Apply preview generation defaults
        preview_quality = self._settings_manager.get("preview_quality", "medium")
        PreviewConfig.DEFAULT_QUALITY = preview_quality or PreviewConfig.DEFAULT_QUALITY
        preview_subdir = self._settings_manager.get(
            "preview_output_subdir", PreviewConfig.PREVIEW_SUBDIR
        )
        PreviewConfig.PREVIEW_SUBDIR = preview_subdir or PreviewConfig.PREVIEW_SUBDIR
    
    
    def _apply_theme_file(self, theme_file: str) -> None:
        """Apply a QSS theme file to the whole app."""
        apply_theme(theme_file)

    def _update_server_url(self, url: str):
        """Update server URL in all relevant modules."""
        if not url:
            return
        
        base_url = url.rstrip('/')
        api_url = base_url + '/api/'
        
        # Update http_help.DjangoAPI default base_url
        http_help.DjangoAPI.set_default_base_url(api_url)
        
        # Update widgets.BASE_URL
        widgets_module.BASE_URL = base_url
    
    def _apply_window_settings(self):
        """Apply saved window size/position and always-on-top settings."""
        if self._settings_manager.get("remember_window_size", True):
            width = self._settings_manager.get("window_width", 1200)
            height = self._settings_manager.get("window_height", 800)
            x = self._settings_manager.get("window_x", 100)
            y = self._settings_manager.get("window_y", 100)
            self.resize(width, height)
            self.move(x, y)
        
        if self._settings_manager.get("always_on_top", False):
            self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)

    def _startup_tab_widget(self, startup_tab: int):
        tab = STARTUP_TABS.get(startup_tab)
        return getattr(self, tab[1], None) if tab else None

    def _apply_startup_tab(self) -> None:
        """Select the configured startup tab using stable logical tab ids."""
        startup_tab = self._settings_manager.get("startup_tab", 0)
        if not isinstance(startup_tab, int):
            return
        widget = self._startup_tab_widget(startup_tab)
        if widget is not None:
            self.tabs.setCurrentWidget(widget)
    
    def _apply_runtime_settings_to_pages(self) -> None:
        """Push saved settings into already-created page widgets/timers."""
        # Polling interval for the API worker (page_nukedash._timer)
        polling_ms = self._settings_manager.get_polling_interval_ms()
        if hasattr(self, "page_nukedash") and hasattr(self.page_nukedash, "_timer"):
            self.page_nukedash._timer.setInterval(polling_ms)

        # Auto refresh toggle (reuses existing checkbox logic)
        auto_refresh_enabled = bool(self._settings_manager.get("auto_refresh_enabled", True))
        if hasattr(self, "page_nukedash") and hasattr(self.page_nukedash, "checkBox_refresh"):
            self.page_nukedash.checkBox_refresh.setChecked(auto_refresh_enabled)

        # Activity feed refresh settings
        activity_auto_refresh = bool(self._settings_manager.get("activity_auto_refresh", True))
        activity_interval = int(self._settings_manager.get("activity_refresh_interval", 30))
        if hasattr(self, "page_activity"):
            self.page_activity.set_auto_refresh(activity_auto_refresh)
            self.page_activity.set_refresh_interval(activity_interval)
            self.page_activity.set_notifications_debug(
                bool(getattr(self, "_debug_notifications", False))
            )

        # UI density defaults for nukedash
        shots_layout_mode = self._settings_manager.get("shots_layout_mode", "list")
        compact_view_enabled = bool(self._settings_manager.get("compact_view_enabled", False))
        task_style = self._settings_manager.get("nukedash_task_style", "checklist")
        preview_size = self._settings_manager.get("preview_thumbnail_size", "Medium")
        card_spacing = self._settings_manager.get("card_spacing", 8)
        row_height = self._settings_manager.get("row_height", 0)
        if hasattr(self, "page_nukedash") and hasattr(self.page_nukedash, "apply_ui_density_settings"):
            if hasattr(self.page_nukedash, "checkBox_compact_view"):
                self.page_nukedash.checkBox_compact_view.setChecked(compact_view_enabled)
            if hasattr(self.page_nukedash, "apply_shots_layout_mode"):
                self.page_nukedash.apply_shots_layout_mode(shots_layout_mode)
            if hasattr(self.page_nukedash, "apply_task_style"):
                self.page_nukedash.apply_task_style(task_style)
            self.page_nukedash.apply_ui_density_settings(
                preview_size=preview_size,
                card_spacing=card_spacing,
                row_height=row_height
            )


    def _apply_notification_settings(self) -> None:
        if not getattr(self, "_notification_system", None):
            return
        mode = self._settings_manager.get("notifications", "off")
        self._notification_system.set_mode(mode)

        lifetime_seconds = self._settings_manager.get("notifications_lifetime", 5)
        self._notification_system.set_lifetime_ms(int(lifetime_seconds) * 1000)

        size = self._settings_manager.get("notifications_size", "normal")
        self._notification_system.set_size(str(size).lower())

        animations = self._settings_manager.get("notifications_animations", True)
        self._notification_system.set_animations(bool(animations))

        dnd = self._settings_manager.get("notifications_do_not_disturb", False)
        self._notification_system.set_do_not_disturb(bool(dnd))

        subtle = self._settings_manager.get("notifications_subtle", False)
        self._notification_system.set_subtle_mode(bool(subtle))

    def _wire_review_page(self) -> None:
        if not hasattr(self, "page_review") or not hasattr(self, "page_nukedash"):
            return

        if hasattr(self.page_review, "review_selection_bar"):
            bar = self.page_review.review_selection_bar
            bar.job_changed.connect(self._on_review_job_selected)
            bar.timeline_changed.connect(self._on_review_timeline_selected)
            bar.refresh_clicked.connect(self._on_review_refresh_clicked)

        self.page_nukedash.jobs_data_updated.connect(self._on_jobs_data_updated_for_review)
        self.page_nukedash.active_job_changed.connect(self._on_active_job_changed_for_review)
        self.page_nukedash.active_timeline_changed.connect(self._on_active_timeline_changed_for_review)

    def _wire_activity_page(self) -> None:
        if not hasattr(self, "page_activity"):
            return
        if hasattr(self.page_activity, "activity_notification"):
            self.page_activity.activity_notification.connect(self._on_activity_notification)

    def _log_notifications(self, message: str) -> None:
        if getattr(self, "_debug_notifications", False):
            print(message)

    def _on_activity_notification(self, activity: dict) -> None:
        self._log_notifications(f"[Notifications] Received activity: {activity.get('id')}")
        if not getattr(self, "_notification_system", None):
            self._log_notifications("[Notifications] Notification system not initialized")
            return
        if not self._notification_system.is_enabled():
            self._log_notifications("[Notifications] Notification system disabled by settings")
            return

        username = activity.get("username") or "System"
        action = activity.get("action_text") or activity.get("action_type") or "Updated"
        shot_code = activity.get("shot_code") or ""
        detail = self._format_activity_detail(activity)
        time_ago = activity.get("timestamp_human")

        self._notification_system.show_notification(
            username=username,
            action=action,
            shot_code=shot_code,
            detail=detail,
            time_ago=time_ago,
        )
        self._log_notifications("[Notifications] Notification shown")

    def _format_activity_detail(self, activity: dict) -> str:
        old_value = activity.get("old_value")
        new_value = activity.get("new_value")
        if old_value and new_value and old_value != "None":
            return f"{old_value} → {new_value}"
        if new_value and new_value != "None":
            return str(new_value)

        details = activity.get("details", {}) or {}
        task_title = details.get("task_title")
        if task_title:
            return f"Task: {task_title}"
        field_name = details.get("field")
        if field_name:
            return f"Field: {field_name}"
        return ""

    def _wire_assignment_board(self) -> None:
        if not hasattr(self, "page_assignment_board") or not hasattr(self, "page_nukedash"):
            return
        self.page_nukedash.jobs_data_updated.connect(self._on_jobs_data_updated_for_assignment)
        self.page_nukedash.active_job_changed.connect(self._on_active_job_changed_for_assignment)
        self.page_nukedash.active_timeline_changed.connect(self._on_active_timeline_changed_for_assignment)
        self.page_assignment_board.drag_state_changed.connect(self._on_assignment_drag_state_changed)
        self.page_assignment_board.auto_refresh_pause_changed.connect(
            self._on_assignment_auto_refresh_pause_changed
        )
        self.page_assignment_board.task_data_changed.connect(self._on_assignment_task_changed)
        if hasattr(self, "tabs"):
            self.tabs.currentChanged.connect(self._on_tab_changed)
        QTimer.singleShot(0, self._sync_assignment_board_from_nukedash)

    def _on_tab_changed(self, index: int) -> None:
        if not hasattr(self, "tabs") or not hasattr(self, "page_assignment_board"):
            return
        if self.tabs.widget(index) is self.page_assignment_board:
            self._sync_assignment_board_from_nukedash()

    def _sync_assignment_board_from_nukedash(self) -> None:
        if not hasattr(self, "page_assignment_board") or not hasattr(self, "page_nukedash"):
            return
        jobs_by_id = getattr(self.page_nukedash, "_jobs_by_id", None)
        if jobs_by_id:
            jobs = list(jobs_by_id.values())
            if jobs:
                self._on_jobs_data_updated_for_assignment(jobs)
        job_data = self._get_active_job_data()
        if job_data:
            self._on_active_job_changed_for_assignment(job_data)
            if hasattr(self.page_nukedash, "timelines_tabs"):
                self._on_active_timeline_changed_for_assignment(
                    self.page_nukedash.timelines_tabs.currentIndex()
                )

    def _on_assignment_drag_state_changed(self, active: bool) -> None:
        self._assignment_drag_refresh_pause = active
        self._apply_assignment_refresh_pause()

    def _on_assignment_auto_refresh_pause_changed(self, paused: bool) -> None:
        self._assignment_manual_refresh_pause = paused
        self._apply_assignment_refresh_pause()

    def _apply_assignment_refresh_pause(self) -> None:
        if hasattr(self, "page_nukedash") and hasattr(self.page_nukedash, "set_auto_refresh_paused"):
            self.page_nukedash.set_auto_refresh_paused(
                self._assignment_drag_refresh_pause or self._assignment_manual_refresh_pause,
                reason="assignment",
            )

    def _on_jobs_data_updated_for_assignment(self, jobs: list):
        if not hasattr(self, "page_assignment_board"):
            return
        self.page_assignment_board.set_jobs_data(jobs)

    def _on_assignment_task_changed(self, shot_id: int, task_data: dict) -> None:
        # Tab activation reuses this snapshot before the next server poll.
        jobs = getattr(self.page_nukedash, "_jobs_by_id", {})
        for job in jobs.values():
            for timeline in job.get("timelines", []):
                for shot in timeline.get("shots", []):
                    if shot.get("id") != shot_id:
                        continue
                    tasks = shot.setdefault("tasks", [])
                    task_id = task_data.get("id")
                    if task_data.get("deleted"):
                        shot["tasks"] = [task for task in tasks if task.get("id") != task_id]
                    else:
                        existing = next((task for task in tasks if task.get("id") == task_id), None)
                        if existing is None:
                            tasks.append(dict(task_data))
                        else:
                            existing.update(task_data)
                    self.page_nukedash._last_job_sig = None
                    return

    def _on_active_job_changed_for_assignment(self, job_data: dict):
        if not hasattr(self, "page_assignment_board"):
            return
        jobs_by_id = getattr(self.page_nukedash, "_jobs_by_id", None)
        if jobs_by_id:
            self.page_assignment_board.set_jobs_data(list(jobs_by_id.values()))
        job_id = job_data.get("id")
        if job_id is not None:
            self.page_assignment_board.set_active_job_id(job_id)

    def _on_active_timeline_changed_for_assignment(self, index: int):
        if not hasattr(self, "page_assignment_board"):
            return
        job_data = self._get_active_job_data()
        if not job_data:
            return
        timelines = job_data.get("timelines", [])
        if not (0 <= index < len(timelines)):
            return
        timeline_id = timelines[index].get("id")
        if hasattr(self.page_assignment_board, "set_active_timeline_id"):
            self.page_assignment_board.set_active_timeline_id(timeline_id)

    def _on_jobs_data_updated_for_review(self, jobs: list):
        if not hasattr(self, "page_review"):
            return
        bar = getattr(self.page_review, "review_selection_bar", None)
        if not bar:
            return
        should_update = self._review_refresh_requested or bar.combo_job.count() == 0
        if not should_update:
            return

        self.page_review.set_job_options(jobs)

        active_job_id = getattr(self.page_nukedash, "_active_job_id", None)
        if active_job_id is not None:
            self._sync_review_selection(job_id=active_job_id)

            job_data = self.page_nukedash._jobs_by_id.get(active_job_id)
            if job_data:
                timelines = job_data.get("timelines", [])
                if hasattr(self.page_nukedash, "timelines_tabs"):
                    timeline_index = self.page_nukedash.timelines_tabs.currentIndex()
                else:
                    timeline_index = 0
                if 0 <= timeline_index < len(timelines):
                    timeline_id = timelines[timeline_index].get("id")
                    self.page_review.set_timeline_options(timelines)
                    self._sync_review_selection(job_id=active_job_id, timeline_id=timeline_id)
                    if timeline_id is not None:
                        self._update_review_shots(job_data, timeline_id)

        self._review_refresh_requested = False

    def _on_review_refresh_clicked(self):
        self._review_refresh_requested = True
        self.page_nukedash.refresh_clicked()

    def _on_active_job_changed_for_review(self, job_data: dict):
        if not hasattr(self, "page_review"):
            return
        timelines = job_data.get("timelines", [])
        self.page_review.set_timeline_options(timelines)

        active_job_id = job_data.get("id")
        timeline_index = 0
        if hasattr(self.page_nukedash, "timelines_tabs"):
            timeline_index = self.page_nukedash.timelines_tabs.currentIndex()

        timeline_id = None
        if 0 <= timeline_index < len(timelines):
            timeline_id = timelines[timeline_index].get("id")

        self._sync_review_selection(job_id=active_job_id, timeline_id=timeline_id)
        if timeline_id is not None:
            self._update_review_shots(job_data, timeline_id)
        else:
            self.page_review.set_shots([])

    def _on_active_timeline_changed_for_review(self, index: int):
        job_data = self._get_active_job_data()
        if not job_data:
            return
        timelines = job_data.get("timelines", [])
        if not (0 <= index < len(timelines)):
            return
        timeline = timelines[index]
        timeline_id = timeline.get("id")
        self._sync_review_selection(job_id=job_data.get("id"), timeline_id=timeline_id)
        if timeline_id is not None:
            self._update_review_shots(job_data, timeline_id)

    def _on_review_job_selected(self, job_id: int):
        if self._review_sync_in_progress:
            return
        self._select_job_in_tasks(job_id)

    def _on_review_timeline_selected(self, timeline_id: int):
        if self._review_sync_in_progress:
            return
        job_data = self._get_active_job_data()
        if not job_data:
            return
        timelines = job_data.get("timelines", [])
        for idx, timeline in enumerate(timelines):
            if timeline.get("id") == timeline_id:
                if hasattr(self.page_nukedash, "timelines_tabs"):
                    self.page_nukedash.timelines_tabs.setCurrentIndex(idx)
                return

    def _sync_review_selection(self, job_id: int | None = None, timeline_id: int | None = None):
        if not hasattr(self, "page_review"):
            return
        self._review_sync_in_progress = True
        try:
            if job_id is not None:
                self.page_review.set_selected_job_id(job_id)
            if timeline_id is not None:
                self.page_review.set_selected_timeline_id(timeline_id)
        finally:
            self._review_sync_in_progress = False

    def _get_active_job_data(self) -> dict | None:
        if not hasattr(self.page_nukedash, "_jobs_by_id"):
            return None
        active_job_id = getattr(self.page_nukedash, "_active_job_id", None)
        if active_job_id is None:
            return None
        return self.page_nukedash._jobs_by_id.get(active_job_id)

    def _select_job_in_tasks(self, job_id: int):
        if not hasattr(self.page_nukedash, "comboBox_jobs"):
            return
        combo = self.page_nukedash.comboBox_jobs
        for i in range(combo.count()):
            if combo.itemData(i) == job_id:
                combo.setCurrentIndex(i)
                return

    def _update_review_shots(self, job_data: dict, timeline_id: int):
        if not hasattr(self, "page_review"):
            return
        timeline = None
        for tl in job_data.get("timelines", []):
            if tl.get("id") == timeline_id:
                timeline = tl
                break
        if not timeline:
            self.page_review.set_shots([])
            return
        shots = self._build_review_shots_from_timeline(timeline)
        self.page_review.set_shots(shots)

    def _build_review_shots_from_timeline(self, timeline: dict) -> list:
        shots = []
        for shot in timeline.get("shots", []):
            preview_video = shot.get("preview_video")
            base_path = shot.get("base_path")
            full_path = None
            if preview_video:
                preview_path = Path(preview_video)
                if preview_path.is_absolute():
                    full_path = Path(self._review_files_io.convert_path(preview_video))
                elif base_path:
                    full_path = Path(self._review_files_io.convert_path(base_path)) / preview_video
                if full_path and not full_path.exists():
                    full_path = None

            shots.append({
                "id": shot.get("id"),
                "title": shot.get("title", f"Shot {shot.get('id', '')}"),
                "video_path": str(full_path) if full_path else None,
                "tasks": shot.get("tasks", []),
                "base_path": base_path,
                "preview_video": preview_video,
                "thumbnail": f"{widgets_module.BASE_URL}{shot.get('thumbnail')}" if shot.get("thumbnail") else None,
                "duration": shot.get("duration"),
                "handles": shot.get("handles"),
                "colourspace": shot.get("colourspace") or shot.get("colorspace"),
                "edit_inpoint": shot.get("edit_inpoint"),
                "edit_outpoint": shot.get("edit_outpoint"),
            })

        return shots


    def _on_settings_changed(self, key: str, value):
        """Handle settings changes that need immediate action."""
        if key == "theme_file":
            self._apply_theme_file(value)

        elif key == "django_username":
            self.page_toolbox.close_boards()
            http_help.DjangoAPI.set_current_user_by_id(value)
            self.page_toolbox.refresh_job_board()
            self._sync_automatic_nuke_time()

        elif key == "show_hidden_jobs":
            self.page_nukedash.set_show_hidden_jobs(bool(value))

        elif key == "always_on_top":
            # Toggle always on top - works immediately without restart
            was_visible = self.isVisible()
            if value:
                self.setWindowFlags(self.windowFlags() | Qt.WindowType.WindowStaysOnTopHint)
            else:
                self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowStaysOnTopHint)
            if was_visible:
                self.show()  # Re-show to apply the flag change
        
        elif key == "auto_refresh_enabled":
            # Toggle auto-refresh in nukedash page
            if hasattr(self, 'page_nukedash') and hasattr(self.page_nukedash, 'checkBox_refresh'):
                self.page_nukedash.checkBox_refresh.setChecked(value)
        
        elif key == "polling_interval":
            # Update polling timer interval (value is already in ms)
            if hasattr(self, 'page_nukedash') and hasattr(self.page_nukedash, '_timer'):
                self.page_nukedash._timer.setInterval(value)

        elif key == "activity_auto_refresh":
            if hasattr(self, "page_activity"):
                self.page_activity.set_auto_refresh(bool(value))

        elif key in {"nuke_lock_auto_release", "nuke_lock_release_grace_sec"}:
            self.page_nukedash.set_nuke_lock_release_settings(
                self._settings_manager.get("nuke_lock_release_grace_sec", 90),
                self._settings_manager.get("nuke_lock_auto_release", True),
            )

        elif key == "nuke_detector_interval_sec":
            self.page_nukedash.set_nuke_detector_interval(int(value))

        elif key == "activity_refresh_interval":
            if hasattr(self, "page_activity"):
                self.page_activity.set_refresh_interval(int(value))

        elif key == "preview_quality":
            PreviewConfig.DEFAULT_QUALITY = value or PreviewConfig.DEFAULT_QUALITY

        elif key == "preview_output_subdir":
            PreviewConfig.PREVIEW_SUBDIR = value or PreviewConfig.PREVIEW_SUBDIR

        elif key == "preview_thumbnail_size":
            if hasattr(self, 'page_nukedash'):
                self.page_nukedash.apply_ui_density_settings(preview_size=value)

        elif key.startswith("notifications"):
            self._apply_notification_settings()

        elif key == "debug_modes.suppress_qt_multimedia_warnings":
            _set_qt_multimedia_warning_filter(bool(value))

        elif key == "debug_modes.nuke_detector":
            self.page_nukedash.set_nuke_detector_debug(bool(value))

        elif key == "card_spacing":
            if hasattr(self, 'page_nukedash'):
                self.page_nukedash.apply_ui_density_settings(card_spacing=value)

        elif key == "row_height":
            if hasattr(self, 'page_nukedash'):
                self.page_nukedash.apply_ui_density_settings(row_height=value)

        elif key == "quick_view_screen_percentage":
            if hasattr(self, "page_nukedash"):
                self.page_nukedash.set_quick_view_screen_percentage(value)

        elif key == "shots_layout_mode":
            if hasattr(self, "page_nukedash") and hasattr(self.page_nukedash, "apply_shots_layout_mode"):
                self.page_nukedash.apply_shots_layout_mode(value)

        elif key == "compact_view_enabled":
            if hasattr(self, "page_nukedash") and hasattr(self.page_nukedash, "checkBox_compact_view"):
                self.page_nukedash.checkBox_compact_view.setChecked(bool(value))

        elif key == "nukedash_task_style":
            if hasattr(self, "page_nukedash") and hasattr(self.page_nukedash, "apply_task_style"):
                self.page_nukedash.apply_task_style(value)

        elif key == "startup_tab":
            if isinstance(value, int):
                widget = self._startup_tab_widget(value)
                if widget is not None:
                    self.tabs.setCurrentWidget(widget)

        elif key == "remember_last_session":
            if hasattr(self, "page_nukedash") and hasattr(
                self.page_nukedash, "_on_remember_last_session_changed"
            ):
                self.page_nukedash._on_remember_last_session_changed(bool(value))
        
        elif key == "debug_modes.general":
            # Store in a global or module-level variable for general debugging
            global DEBUG_GENERAL
            DEBUG_GENERAL = value
        
        elif key == "debug_modes.api_calls":
            # Could hook into http_help if we add debug logging there
            global DEBUG_API
            DEBUG_API = value
        
        elif key == "debug_modes.ui_updates":
            # For UI update debugging
            global DEBUG_UI
            DEBUG_UI = value

        elif key == "debug_modes.notifications":
            global DEBUG_NOTIFICATIONS
            DEBUG_NOTIFICATIONS = bool(value)
            self._debug_notifications = DEBUG_NOTIFICATIONS
            if hasattr(self, "page_activity"):
                self.page_activity.set_notifications_debug(DEBUG_NOTIFICATIONS)

        elif key == "debug_modes.project_load_profiler":
            global DEBUG_PROJECT_LOAD_PROFILER
            DEBUG_PROJECT_LOAD_PROFILER = bool(value)
            if hasattr(self, "page_nukedash") and hasattr(
                self.page_nukedash, "_set_project_load_profiler_enabled"
            ):
                self.page_nukedash._set_project_load_profiler_enabled(bool(value))
    
    def _on_server_url_changed(self, url: str):
        """Handle server URL change."""
        self.page_toolbox.close_boards()
        self._update_server_url(url)
        self.page_timeline_review.reset_server()
        http_help.DjangoAPI.set_current_user_by_id(
            self._settings_manager.get("django_username")
        )
        self.page_toolbox.refresh_job_board()
        self._sync_automatic_nuke_time()

    def _start_automatic_update_check(self) -> None:
        """Fetch origin/main asynchronously once during this app launch."""
        if self._automatic_update_check_started:
            return
        self._automatic_update_check_started = True

        status = app_update.inspect_install()
        self._automatic_update_initial_status = status
        if not status.can_check:
            self._complete_automatic_update_check(status)
            return

        self.page_settings.set_update_check_in_progress()
        process = QProcess(self)
        process.setWorkingDirectory(str(app_update.REPO_ROOT))
        process.finished.connect(self._on_automatic_update_fetch_finished)
        process.errorOccurred.connect(self._on_automatic_update_fetch_error)
        self._automatic_update_process = process
        process.start(
            "git",
            ["fetch", app_update.UPDATE_REMOTE, app_update.UPDATE_BRANCH],
        )

    def _on_automatic_update_fetch_finished(
        self,
        exit_code: int,
        _exit_status: QProcess.ExitStatus,
    ) -> None:
        if self._automatic_update_check_finished:
            return

        process = self._automatic_update_process
        if exit_code == 0:
            status = app_update.check_for_updates(fetch_remote=False)
        else:
            error_message = "Failed to fetch updates from GitHub."
            if process is not None:
                stderr = bytes(process.readAllStandardError()).decode(
                    errors="replace"
                ).strip()
                if stderr:
                    error_message = stderr
            status = self._automatic_update_failure_status(error_message)
        self._complete_automatic_update_check(status)

    def _on_automatic_update_fetch_error(
        self, _process_error: QProcess.ProcessError
    ) -> None:
        if self._automatic_update_check_finished:
            return
        process = self._automatic_update_process
        error_message = (
            process.errorString()
            if process is not None
            else "Could not start the automatic update check."
        )
        self._complete_automatic_update_check(
            self._automatic_update_failure_status(error_message)
        )

    def _automatic_update_failure_status(
        self, error_message: str
    ) -> app_update.UpdateStatus:
        status = self._automatic_update_initial_status or app_update.inspect_install()
        status.status_message = error_message or "Failed to fetch updates from GitHub."
        status.changelog_preview = "Could not load remote changelog."
        status.has_update = False
        status.can_update = False
        return status

    def _complete_automatic_update_check(
        self, status: app_update.UpdateStatus
    ) -> None:
        if self._automatic_update_check_finished:
            return
        self._automatic_update_check_finished = True
        self.page_settings.apply_update_status(status)

        process = self._automatic_update_process
        if process is not None:
            process.deleteLater()
            self._automatic_update_process = None

        if status.has_update and self.isVisible():
            QTimer.singleShot(
                0,
                lambda checked_status=status: self._prompt_for_automatic_update(
                    checked_status
                ),
            )

    def _prompt_for_automatic_update(self, status: app_update.UpdateStatus) -> None:
        if not self.isVisible():
            return

        action = _show_automatic_update_dialog(self, status)
        if action == "update":
            self.page_settings.launch_update_and_restart(
                status, parent=self, confirm=False
            )
        elif action == "settings":
            self.tabs.setCurrentWidget(self.page_settings)
            QTimer.singleShot(0, self.page_settings.focus_update_section)
    
    def _check_startup_updates(self):
        updates = plugins_install.pending_plugin_updates(
            self._settings_manager.get("threede_exe_path", ""),
            self._settings_manager.get("houdini_user_pref_dir", ""),
        )
        if updates:
            buttons = QMessageBox.StandardButton
            answer = QMessageBox.question(
                self, "ShotBox plugin updates",
                "Update these plugins to the versions bundled with ShotBox?\n\n"
                + "\n".join(updates),
                buttons.Yes | buttons.No, buttons.No,
            )
            if answer == buttons.Yes:
                failures = []
                for name, install in updates.items():
                    try:
                        result = install()
                        failures.extend(f"{name} — {path}: {error}"
                                        for path, error in result.failures.items())
                    except Exception as exc:
                        failures.append(f"{name}: {exc}")
                if failures:
                    QMessageBox.warning(self, "Plugin update issues", "\n".join(failures))
                else:
                    QMessageBox.information(self, "Plugins updated",
                                            "Restart any affected applications to load the updates.")
        self._start_automatic_update_check()

    def showEvent(self, event):
        """Show loading dialog when main window appears."""
        super().showEvent(event)
        # Only show on first appearance
        if not self._shown_once:
            self._shown_once = True
            QTimer.singleShot(250, self._check_startup_updates)
            # Show the loading dialog centered on the main window after it's visible
            show_loading = (not hasattr(self._settings_manager, "artist")
                            and self._settings_manager.get("show_startup_loading_dialog", True))
            if show_loading and hasattr(self.page_nukedash, '_initial_load') and self.page_nukedash._initial_load:
                # Use immediate timer for first show
                QTimer.singleShot(10, self._show_initial_loading)
    
    def _show_initial_loading(self):
        """Show the initial loading dialog."""
        if hasattr(self.page_nukedash, '_loading_dialog') and self.page_nukedash._initial_load:
            self.page_nukedash._loading_dialog.show_loading(self, "Connecting to server...")
    
    def moveEvent(self, event):
        """Re-center loading dialog when window moves."""
        super().moveEvent(event)
        if hasattr(self.page_nukedash, '_loading_dialog'):
            dialog = self.page_nukedash._loading_dialog
            if dialog.isVisible():
                dialog.center_on_parent()
        
        # Save window position if setting enabled
        if self._settings_manager.get("remember_window_size", True):
            pos = self.pos()
            self._settings_manager.set("window_x", pos.x(), save=False)
            self._settings_manager.set("window_y", pos.y(), save=False)
    
    def resizeEvent(self, event):
        """Re-center loading dialog when window resizes."""
        super().resizeEvent(event)
        if hasattr(self.page_nukedash, '_loading_dialog'):
            dialog = self.page_nukedash._loading_dialog
            if dialog.isVisible():
                dialog.center_on_parent()
        
        # Save window size if setting enabled
        if self._settings_manager.get("remember_window_size", True):
            size = self.size()
            self._settings_manager.set("window_width", size.width(), save=False)
            self._settings_manager.set("window_height", size.height(), save=False)
    
    def closeEvent(self, event):
        """Persist UI state and stop worker threads when closing the application."""
        toolbox = getattr(self, "page_toolbox", None)
        if toolbox is not None and toolbox.has_busy_tools():
            QtWidgets.QMessageBox.information(self, "Matte is busy",
                "Finish or cancel Matte's active work before closing Shotbox.")
            event.ignore()
            return
        activity = getattr(self, "page_activity", None)
        if activity is not None and hasattr(activity, "shutdown") and not activity.shutdown():
            event.ignore()
            if not getattr(self._settings_manager, "staging", False):
                QTimer.singleShot(100, self.close)
            return
        if toolbox is not None:
            toolbox.close_tools()
        self.page_timeline_review.shutdown()
        process = getattr(self, "_automatic_update_process", None)
        if process is not None and process.state() != QProcess.ProcessState.NotRunning:
            self._automatic_update_check_finished = True
            process.blockSignals(True)
            process.terminate()
            if not process.waitForFinished(500):
                process.kill()
                process.waitForFinished(500)

        # Save session state (job, timeline, scroll) before closing
        if hasattr(self, 'page_nukedash') and hasattr(self.page_nukedash, '_save_session_state'):
            try:
                self.page_nukedash._save_session_state()
            except Exception:
                pass  # Silent fail on shutdown
        
        # Save window geometry before closing
        if hasattr(self._settings_manager, "artist"):
            if not self._settings_manager.save():
                QMessageBox.warning(self, "Artist settings were not saved", self._settings_manager.save_error)
        elif self._settings_manager.get("remember_window_size", True):
            self._settings_manager.save()
        
        # Stop the API worker thread
        if hasattr(self, 'page_nukedash') and hasattr(self.page_nukedash, '_thread'):
            shutdown = getattr(self.page_nukedash, "shutdown", None)
            if callable(shutdown):
                if not shutdown():
                    self.page_nukedash._thread.finished.connect(self.close)
                    event.ignore()
                    return
            else:
                try:
                    self.page_nukedash._thread.quit()
                    self.page_nukedash._thread.wait(1000)
                except Exception:
                    pass
        
        if hasattr(self, "picker_memory"):
            self.picker_memory.setValue("workspace_center", self.geometry().center())
        super().closeEvent(event)

def show_after_workspace_load(window, picker):
    """Hand off from the profile picker to the selected dashboard."""
    dashboard = window.page_nukedash
    app = QtWidgets.QApplication.instance()
    app.setQuitOnLastWindowClosed(False)

    link_picker = app.platformName() == "xcb"

    def finish_reveal():
        if windows_login:
            print("[ShotBox] Dashboard shown, login complete", flush=True)
        if link_picker:
            window.windowHandle().setTransientParent(None)
        window._settings_manager.startup_picker = None
        app.setQuitOnLastWindowClosed(True)
        picker.deleteLater()

    windows_login = app.platformName() == "windows"

    def reveal():
        if not windows_login:
            dashboard.startup_ready.disconnect(reveal)
        # X11 uses this focus link. On Windows the dashboard should never
        # become an owned native window of the short-lived picker.
        if link_picker:
            window.winId()
            window.windowHandle().setTransientParent(picker.windowHandle())
        picker.accepted.connect(finish_reveal)
        animation = window._settings_manager.get("login_animation", "iris")
        if animation != "none" and motion_enabled(window) and picker.isVisible():
            overlay = ProfileIris(window, picker, chromatic=animation == "chromatic")
            overlay.start()
        else:
            window.show()
            picker.accept()

    def cancel():
        dashboard._awaiting_workspace = False
        # A worker may still be finishing a request when the picker closes.
        if window.close():
            app.quit()
        else:
            QTimer.singleShot(250, cancel)

    def failed(message):
        picker.set_load_progress("Could not load shots", 0, 1)
        picker.progress.setToolTip(message)
        picker.retry_button.show()

    def retry():
        picker.retry_button.hide()
        picker.set_load_progress("Fetching shots…")
        dashboard._request_api_refresh()

    picker.rejected.connect(cancel)
    if windows_login:
        print("[ShotBox] Starting dashboard transition", flush=True)
        picker.set_load_progress("Opening workspace…", 1, 1)
        reveal()
        return

    dashboard.startup_progress.connect(picker.set_load_progress)
    dashboard.startup_ready.connect(reveal)
    dashboard.startup_failed.connect(failed)
    picker.retry_button.clicked.connect(retry)
    picker.set_load_progress("Loading shots…")
    if not dashboard._awaiting_workspace:
        reveal()


def dispose_application_objects(app):
    """Dispose UI objects after workers stop, while QApplication is still alive."""
    import gc
    from PyQt6 import sip
    from PyQt6.QtCore import QCoreApplication, QEvent

    for widget in app.topLevelWidgets():
        if not sip.isdeleted(widget):
            widget.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    # Leave Qt's internal application children to QApplication itself.
    for child in app.children():
        if sip.ispycreated(child) and not sip.isdeleted(child):
            child.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.main_window = None
    gc.collect()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)


if __name__ == '__main__':
    from artist_session import start_artist_session
    from job_board import boards_enabled
    if boards_enabled():
        QtWidgets.QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QtWidgets.QApplication(sys.argv)
    install_input_wheel_guard(app)
    app.setQuitOnLastWindowClosed(False)

    def session_ready(window):
        if window is None:
            app.quit()
            return
        app.main_window = window
        show_after_workspace_load(window, window._settings_manager.startup_picker)

    QTimer.singleShot(0, lambda: start_artist_session(MainWindow, session_ready))
    exit_code = app.exec()
    dispose_application_objects(app)
    sys.exit(exit_code)
