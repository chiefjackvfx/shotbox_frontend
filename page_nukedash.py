from __future__ import annotations

# page_nukedash.py
"""
ShotBox NukeDash Page
"""
import os
import re
import json
import hashlib
import time
import sys
from pathlib import Path

from PyQt6 import QtWidgets, uic, sip
from PyQt6.QtCore import QEvent, QObject, QThread, QThreadPool, QTimer, pyqtSignal, pyqtSlot, Qt
from PyQt6.QtGui import QImage, QStandardItemModel, QStandardItem
from PyQt6.QtWidgets import (
    QMainWindow,
    QProgressBar,
    QProgressDialog,
    QDialog,
    QMenu,
    QVBoxLayout,
    QLabel,
    QFrame,
    QWidget,
    QSpacerItem,
    QSizePolicy,
    QMessageBox,
    QFileDialog,
    QToolButton,
)

import widgets
import http_help
import filesIO
from asset_paths import ASSET_ROOT_DIRECTORY_NAMES, asset_path, prepare_project_directory
from nuke_lock_worker import NukeLockWorker
import project_load_profiler
import nukedash_excel_export
import cg_asset_actions
from nuke_lock_utils import display_owner_name, parse_lock_info
from settings import get_settings_manager
from timeline_matchmove_dialog import TimelineMatchmoveCandidate, TimelineMatchmoveDialog
from quick_view import QuickViewController
from thumbnail_updates import BatchThumbnailWorker
from flow_layout import FlowLayout


# Get the directory where this script is located (for cross-platform path handling)
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))


def _dashboard_asset_path(parent, directory, *relative_parts) -> Path | None:
    """Treat inaccessible project storage as unavailable during dashboard refresh."""
    try:
        return asset_path(parent, directory, *relative_parts)
    except OSError:
        return None


def _warn_if_job_offline(page, job):
    """Only prompt on project load. Background refreshes stay quiet."""
    message = filesIO.offline_job_message(job.get("timelines", []), job.get("matchmove_path"))
    if not message:
        return
    title = job.get("title") or "This project"
    dialog = QMessageBox(QMessageBox.Icon.Warning, "Project offline",
                         f"{title} seems to have left the building.", parent=page)
    dialog.setTextFormat(Qt.TextFormat.PlainText)
    dialog.setInformativeText(f"{message}\n\nChoose Ignore to browse the saved project details.")
    dialog.setStandardButtons(QMessageBox.StandardButton.Retry | QMessageBox.StandardButton.Ignore)
    dialog.setDefaultButton(QMessageBox.StandardButton.Ignore)
    dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)

    def finished(result):
        if result == QMessageBox.StandardButton.Retry and page._active_job_id == job.get("id"):
            _warn_if_job_offline(page, job)

    dialog.finished.connect(finished)
    dialog.open()


def _single_shot(owner, delay: int, callback) -> None:
    """Keep delayed work owned by its page so deletion cancels it."""
    timer = QTimer(owner)
    timer.setSingleShot(True)
    def run():
        if not getattr(owner, "_shutting_down", False):
            callback()
    timer.timeout.connect(run)
    timer.timeout.connect(timer.deleteLater)
    timer.start(delay)


class LoadingDialog(QDialog):
    """A popup loading dialog with an animated progress bar."""
    
    def __init__(self, parent=None, message="Loading..."):
        super().__init__(parent)
        self.setWindowTitle("Loading")
        self.setFixedSize(350, 120)
        self._parent_ref = None
        
        # Use a decorated dialog so it can be dragged between monitors.
        self.setWindowFlags(Qt.WindowType.Dialog)
        self.setModal(True)
        
        # Set object name for QSS styling
        self.setObjectName("LoadingDialog")
        
        # Layout
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(8)
        
        # Message label
        self._label = QLabel(message)
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._label)
        
        # Detail label (for showing current item)
        self._detail_label = QLabel("")
        self._detail_label.setObjectName("detail_label")
        self._detail_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self._detail_label)
        
        # Progress bar
        self._progress = QProgressBar()
        self._progress.setTextVisible(False)
        self._progress.setMinimumWidth(300)
        layout.addWidget(self._progress)
    
    def set_message(self, message: str):
        """Update the loading message."""
        self._label.setText(message)
    
    def set_detail(self, detail: str):
        """Update the detail text (current item being loaded)."""
        self._detail_label.setText(detail)
    
    def set_progress(self, current: int, total: int):
        """Set determinate progress."""
        self._progress.setRange(0, total)
        self._progress.setValue(current)
    
    def set_indeterminate(self):
        """Set indeterminate (animated) mode."""
        self._progress.setRange(0, 0)
    
    def center_on_parent(self):
        """Re-center on parent window."""
        if self._parent_ref:
            parent_geo = self._parent_ref.geometry()
            x = parent_geo.x() + (parent_geo.width() - self.width()) // 2
            y = parent_geo.y() + (parent_geo.height() - self.height()) // 2
            self.move(x, y)
    
    def show_loading(self, parent=None, message=None):
        """Show the dialog centered on the parent window."""
        if parent:
            self._parent_ref = parent
        
        self.center_on_parent()
        
        if message:
            self._label.setText(message)
        
        self._detail_label.setText("")
        self.set_indeterminate()
        self.show()
        self.raise_()
        self.activateWindow()
    
    def hide_loading(self):
        """Hide the dialog."""
        self._detail_label.setText("")
        self.hide()


class ChunkedJobLoader(QObject):
    """Loads job data in chunks to keep UI responsive."""
    
    finished = pyqtSignal()
    progress = pyqtSignal(int, int, str)  # current, total, message
    detail = pyqtSignal(str)  # detail message for current item
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self._queue = []
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._process_next)
        self._current_idx = 0
        self._total = 0
        self._callback = None
        self._batch_size = 4
        self._batch_time_budget_ms = 8.0

    def start_loading(self, tasks: list, callback=None, batch_size=4):
        """
        Start processing tasks. Each task is a tuple of (callable, description).
        callback is called when all done.
        """
        self._queue = tasks
        self._total = len(tasks)
        self._current_idx = 0
        self._callback = callback
        self._batch_size = batch_size
        
        if self._total == 0:
            self.finished.emit()
            if callback:
                callback()
            return
        
        # Emit initial progress
        self.progress.emit(0, self._total, f"Loading 0/{self._total}...")
        
        # Use a zero-delay timer so work happens in short event-loop slices.
        self._timer.start(0)
    
    def _process_next(self):
        """Process the next task in the queue."""
        if self._current_idx >= self._total:
            self._timer.stop()
            self.finished.emit()
            if self._callback:
                self._callback()
            return

        deadline = time.perf_counter() + (self._batch_time_budget_ms / 1000.0)
        processed = 0

        while self._current_idx < self._total and processed < max(1, int(self._batch_size)):
            task_item = self._queue[self._current_idx]
            if isinstance(task_item, tuple):
                task, description = task_item
                self.detail.emit(description)
            else:
                task = task_item

            self.progress.emit(
                self._current_idx + 1,
                self._total,
                f"Loading {self._current_idx + 1}/{self._total}...",
            )

            try:
                task()
            except Exception:
                pass

            self._current_idx += 1
            processed += 1
            if time.perf_counter() >= deadline:
                break

        if self._current_idx >= self._total:
            self._timer.stop()
            self.finished.emit()
            if self._callback:
                self._callback()
            return

        self._timer.start(0)
    
    def stop(self):
        """Stop loading."""
        self._timer.stop()
        self._queue = []


def _sig(obj) -> str:
    try:
        payload = json.dumps(obj, sort_keys=True, separators=(",", ":"))
    except Exception:
        payload = str(obj)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()


_BATCH_PREVIEW_PROGRESS_STEPS = 1000


def _batch_preview_progress_value(
    task_index: int,
    task_count: int,
    current_frame: int = 0,
    total_frames: int = 0,
) -> tuple[int, int]:
    """Return a smooth aggregate progress value for a batch preview render."""
    safe_count = max(1, int(task_count))
    safe_index = min(safe_count, max(0, int(task_index)))
    frame_fraction = 0.0
    if total_frames > 0:
        frame_fraction = min(1.0, max(0.0, current_frame / total_frames))
    value = round(
        (safe_index + frame_fraction) * _BATCH_PREVIEW_PROGRESS_STEPS
    )
    maximum = safe_count * _BATCH_PREVIEW_PROGRESS_STEPS
    return min(maximum, value), maximum


def _nuke_time_identity(server, artist_id):
    """Compare independently captured desktop bindings, never infer identity."""
    if type(artist_id) is not int or artist_id <= 0:
        return None
    from plugins.nuke.nuke_time_calc.transport import _validate_origin
    try:
        if isinstance(server, str) and server.endswith('/api/'):
            server = server[:-5]
        origin = _validate_origin(server, allow_lan_http=True)
    except (ValueError, TypeError):
        return None
    return origin.scheme, origin.netloc, artist_id


class _NukeJobsSnapshot(list):
    """A list-compatible API result retaining its request-time provenance."""
    def __init__(self, jobs, context, generation):
        super().__init__(jobs)
        self.source_context = context
        self.source_generation = generation


class ApiWorker(QObject):
    data_ready = pyqtSignal(object)
    users_ready = pyqtSignal(list)
    error = pyqtSignal(str)

    def __init__(self, startup_shots=None):
        super().__init__()
        self.startup_shots = startup_shots
        self.api = http_help.DjangoAPI()
        self._users_loaded_at = None
        self._users_base_url = None

    @pyqtSlot()
    def fetch(self):
        if QThread.currentThread().isInterruptionRequested():
            return
        try:
            binding = getattr(self, '_time_reporting_binding', (None, 0))
            context, generation = binding
            source = _nuke_time_identity(self.api.base_url, context[2]) if context else None
            preload, self.startup_shots = self.startup_shots, None
            data = None
            if preload is not None and (context is None or context[2] == preload.artist_id):
                data = preload.result_for(self.api.base_url, self.api.get_current_username())
            if data is None:
                data = self.api.getAPI()
            if not isinstance(data, list):
                raise ValueError("API did not return a list")
            if (source != context or binding != getattr(self, '_time_reporting_binding', (None, 0))
                    or (context and _nuke_time_identity(self.api.base_url, context[2]) != source)):
                context = None
            data = _NukeJobsSnapshot(data, context, generation)
            if (self._users_loaded_at is None or self._users_base_url != self.api.base_url
                    or time.monotonic() - self._users_loaded_at >= 60):
                try:
                    users = self.api.get_users()
                except Exception:
                    pass  # Retry on the next fetch, without losing the job data.
                else:
                    self._users_loaded_at = time.monotonic()
                    self._users_base_url = self.api.base_url
                    self.users_ready.emit(users)
            self.data_ready.emit(data)
        except Exception as e:
            self.error.emit(str(e))


def resolve_effective_shots_layout_mode(
    base_mode: str,
    compact_enabled: bool,
    available_width: int,
    breakpoint: int = 1200,
) -> str:
    """Resolve the active layout mode from preferences plus compact-view state."""
    normalized = widgets._normalize_layout_mode(base_mode)
    if compact_enabled and normalized != "v02_grid":
        return "grid"
    return normalized


def _normalize_task_style(style: str) -> str:
    return "checklist" if str(style).lower() == "checklist" else "card"


def _nukedash_combo_jobs(jobs: list[dict], active_job_id=None, show_hidden=False) -> list[dict]:
    """Filter hidden jobs unless opted in, retaining the active job."""
    return [
        job
        for job in jobs
        if show_hidden or not bool(job.get("hidden", False)) or job.get("id") == active_job_id
    ]


class page_nukedash(QMainWindow):
    startup_ready = pyqtSignal()
    startup_progress = pyqtSignal(str, int, int)
    startup_failed = pyqtSignal(str)
    fetch_requested = pyqtSignal()
    lock_claim_requested = pyqtSignal(dict)
    lock_launch_finished = pyqtSignal(int, bool)
    lock_stop_requested = pyqtSignal()
    lock_release_settings_changed = pyqtSignal(int, bool)
    lock_debug_changed = pyqtSignal(bool)
    lock_interval_changed = pyqtSignal(int)
    lock_clear_preview_requested = pyqtSignal(bool)
    lock_clear_requested = pyqtSignal(dict)
    lock_clear_preview_ready = pyqtSignal(dict)
    lock_clear_finished = pyqtSignal(dict)
    jobs_data_updated = pyqtSignal(list)
    active_job_changed = pyqtSignal(dict)
    active_timeline_changed = pyqtSignal(int)

    def __init__(self):
        super().__init__()
        self._shutting_down = False
        self._fetch_in_flight = False
        self._refresh_pause_reasons = set()
        self._preview_updates_pending = {}
        self._users = []
        ui_path = os.path.join(SCRIPT_DIR, "basic.ui")
        uic.loadUi(ui_path, self)

        # Leave room while loading, then elide unusually long job names.
        self.comboBox_jobs.compact = False
        self.comboBox_jobs.setMinimumWidth(200)
        self.comboBox_jobs.setMaximumWidth(400)
        self.comboBox_jobs.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        self.checkBox_paul_willis_mode = QtWidgets.QCheckBox("Paul Willis mode", self.search_bar)
        self.checkBox_paul_willis_mode.setToolTip("Show shot previews, conform history and render controls")
        self._setup_toolbar_layouts()

        self._load_timing_context = None
        self._load_timing_started_at = None
        self._set_loaded_time_text("--")


        # Populate preview size options
        self.comboBox_preview_size.addItems(["NoThumb", "Tiny", "Small", "Medium", "Large"])
        self.comboBox_preview_size.setCurrentText("Medium")

        sort_combo = getattr(self, "comboBox_sort", None)
        if sort_combo is not None:
            sort_combo.clear()
            sort_combo.addItem("A-Z", "title_asc")
            sort_combo.addItem("Z-A", "title_desc")
            sort_combo.addItem("Highest Tasks", "task_count_desc")
            sort_combo.addItem("Lowest Tasks", "task_count_asc")
            default_sort_index = sort_combo.findData("title_asc")
            sort_combo.setCurrentIndex(default_sort_index if default_sort_index >= 0 else 0)

        self.comboBox_jobs.currentIndexChanged.connect(self._on_job_selected)
        self.filesIO = filesIO.Folders()
        self._shot_card_api = http_help.DjangoAPI()
        self._quick_view_controller = QuickViewController(
            self,
            cards_provider=lambda: self._iter_timeline_shot_cards(visible_only=True),
            screen_percentage=get_settings_manager().get(
                "quick_view_screen_percentage",
                70,
            ),
        )
        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.installEventFilter(self)

        self._setup_assets_menus()

        # --- Loading Dialog Setup ---
        self._loading_dialog = LoadingDialog(self, "Loading ShotBox...")
        self._initial_load = True  # Track if this is the first load
        
        # --- Chunked Loader Setup ---
        self._chunked_loader = ChunkedJobLoader(self)
        self._chunked_loader.progress.connect(self._on_load_progress)
        self._chunked_loader.detail.connect(self._on_load_detail)
        self._chunked_loader.finished.connect(self._on_load_finished)

        # Define mapping of labels to pixel widths
        self._preview_size_map = {
            "NoThumb": 240,
            "Tiny" : 80,
            "Small": 160,
            "Medium": 240,
            "Large": 360
        }

        self._card_spacing = 8
        self._row_height = 0

        # Connect change signal
        self.comboBox_preview_size.currentTextChanged.connect(self._on_preview_size_changed)



        self.show_hidden_shots = bool(getattr(self, "checkBox_hidden_shot", None) and self.checkBox_hidden_shot.isChecked())
        self.show_hidden_tasks = bool(getattr(self, "checkBox_hidden_tasks", None) and self.checkBox_hidden_tasks.isChecked())
        self.show_to_conform = bool(getattr(self, "checkBox_show_to_conform", None) and self.checkBox_show_to_conform.isChecked())
        # print(self.show_hidden_shots, self.show_hidden_tasks)  # Debug only

        enable_filters_checkbox = getattr(self, "checkBox_enable_filters", None)

        if hasattr(self, "checkBox_hidden_shot") and self.checkBox_hidden_shot:
            self.checkBox_hidden_shot.stateChanged.connect(self._on_toggle_hidden)
        if hasattr(self, "checkBox_hidden_tasks") and self.checkBox_hidden_tasks:
            self.checkBox_hidden_tasks.stateChanged.connect(self._on_toggle_hidden)
        if hasattr(self, "checkBox_show_to_conform") and self.checkBox_show_to_conform:
            self.checkBox_show_to_conform.stateChanged.connect(self._on_toggle_to_conform)
        
        # --- Filtering Setup ---
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(500)  # 500ms after typing stops
        self._search_timer.timeout.connect(self._apply_filters)
        
        # Timer for debouncing hidden checkbox toggle
        self._toggle_hidden_timer = QTimer(self)
        self._toggle_hidden_timer.setSingleShot(True)
        self._toggle_hidden_timer.setInterval(200)  # 200ms debounce
        self._toggle_hidden_timer.timeout.connect(self._do_toggle_hidden)
        
        # --- Scroll debouncing for filter application ---
        self._is_scrolling = False
        self._scroll_end_timer = QTimer(self)
        self._scroll_end_timer.setSingleShot(True)
        self._scroll_end_timer.setInterval(150)  # 150ms after scroll stops
        self._scroll_end_timer.timeout.connect(self._on_scroll_ended)
        self._pending_filter_apply = False
        
        self.Search_bar.textChanged.connect(self._on_search_changed)
        if sort_combo is not None:
            sort_combo.currentIndexChanged.connect(self._on_sort_changed)
        self.comboBox_sort_artist.currentIndexChanged.connect(self._apply_filters)
        self.comboBox_sort_status.currentIndexChanged.connect(self._on_status_combo_index_changed)
        
        # Update results count when switching timeline tabs
        self.timelines_tabs.currentChanged.connect(self._on_timeline_tab_changed)

        self.btn_refresh.clicked.connect(self.refresh_clicked)
        
        # --- Make All Previews Button ---
        # Add button programmatically next to refresh button
        from PyQt6.QtWidgets import QPushButton
        #self.btn_make_previews = QPushButton("Make All Previews")
        self.btn_make_previews.setToolTip("Generate previews for all shots with original clips or latest renders")
        self.btn_make_previews.clicked.connect(self._on_make_all_previews_clicked)
        self.btn_denoise.setToolTip("Denoise all original clips in the selected timeline, including hidden shots (maximum width 4096)")
        self.btn_denoise.setEnabled(sys.platform in ("linux", "win32"))
        if sys.platform not in ("linux", "win32"):
            self.btn_denoise.setToolTip("Background denoise supports Windows and Linux")
        self.btn_denoise.clicked.connect(self._on_denoise_all_clicked)
        self._thumbnail_batch_worker = None
        self._thumbnail_batch_progress = None
        self.btn_update_thumbnails.setToolTip(
            "Update all shot thumbnails in this job from the middle frame of each latest MP4 preview"
        )
        self.btn_update_thumbnails.clicked.connect(self._on_update_all_thumbnails_clicked)
        if hasattr(self, "btn_export_excel") and self.btn_export_excel:
            self.btn_export_excel.setToolTip("Export the current job timelines to an Excel summary")
            self.btn_export_excel.clicked.connect(self._on_export_excel_clicked)
        

        self.jobs_container = self.frame_jobs
        self.timelines_layout = self.scrollArea_frame.layout()

        self._thread = QThread(self)
        self._settings_manager = get_settings_manager()
        preload = getattr(self._settings_manager, "startup_shots", None)
        if preload is not None:
            self._settings_manager.startup_shots = None
        self._awaiting_workspace = bool(getattr(self._settings_manager, "startup_picker", None))
        if self._awaiting_workspace:
            self._refresh_pause_reasons.add("workspace_startup")
        self._startup_filters_applied = False
        self._startup_task_total = 0
        self._worker = ApiWorker(preload)
        self._worker.moveToThread(self._thread)
        self._worker.data_ready.connect(self._on_data)
        self._worker.users_ready.connect(self._on_users_data)
        self._worker.error.connect(self._on_error)
        self.fetch_requested.connect(self._worker.fetch, Qt.ConnectionType.QueuedConnection)
        self._thread.finished.connect(self._worker.deleteLater)
        self._thread.start()

        self._timer = QTimer(self)
        self._timer.setInterval(5000) # timer 5
        self._timer.timeout.connect(self._request_api_refresh)

        # --- Auto Refresh Checkbox Setup ---
        self.checkBox_refresh.setChecked(False)  # Disabled by default
        self.checkBox_refresh.stateChanged.connect(self._on_auto_refresh_changed)

        self._last_jobs_sig = None
        self._jobs_by_id = {}     # latest API snapshot keyed by id
        self._active_job_id = None
        self._dropdowns_populated = False  # Track if dropdowns are populated
        self._is_chunked_loading = False  # Flag to prevent background updates during loading
        self._pending_refresh_jobs = None  # Store pending refresh data if received during loading
        
        # --- Session Restore Setup ---
        self._show_hidden_jobs = bool(self._settings_manager.get("show_hidden_jobs", False))
        saved_layout_mode = self._settings_manager.get("shots_layout_mode", "list")
        self._shots_layout_mode = widgets._normalize_layout_mode(saved_layout_mode)
        self._task_style = _normalize_task_style(
            self._settings_manager.get("nukedash_task_style", "checklist")
        )
        self._tasks_visible = bool(self._settings_manager.get("nukedash_show_tasks", True))
        self.checkBox_show_tasks.setChecked(self._tasks_visible)
        self.checkBox_show_tasks.toggled.connect(self._on_tasks_visibility_changed)
        self._paul_willis_mode = bool(self._settings_manager.get("nukedash_paul_willis_mode", False))
        self.checkBox_paul_willis_mode.setChecked(self._paul_willis_mode)
        self.checkBox_show_tasks.setEnabled(not self._paul_willis_mode)
        self.checkBox_paul_willis_mode.toggled.connect(self._on_paul_willis_mode_changed)
        self._compact_view_enabled = False
        self._compact_auto_grid_breakpoint = 1200
        if hasattr(self, "checkBox_compact_view") and self.checkBox_compact_view:
            self.checkBox_compact_view.stateChanged.connect(self._on_compact_view_changed)
            self.checkBox_compact_view.setChecked(
                bool(self._settings_manager.get("compact_view_enabled", False))
            )
        self._session_restored = False  # Track if session has been restored
        self._pending_scroll_restore = None  # Store scroll position to restore after loading
        self._restoring_filter_controls = False
        self._saved_filter_state = self._load_saved_filter_state()
        self._lock_interval_ms = max(1, min(60, int(self._settings_manager.get("nuke_detector_interval_sec", 45)))) * 1000
        self._lock_release_grace_sec = int(self._settings_manager.get("nuke_lock_release_grace_sec", 90))
        self._lock_auto_release = bool(self._settings_manager.get("nuke_lock_auto_release", True))
        self._debug_nuke_detector = bool(self._settings_manager.get("debug_modes.nuke_detector", False))
        self._pending_nuke_opens = {}
        self._lock_read_api = http_help.DjangoAPI(base_url=self._worker.api.base_url)
        self._project_load_profiler = project_load_profiler.ProjectLoadProfiler(
            enabled=bool(
                self._settings_manager.get("debug_modes.project_load_profiler", False)
            )
        )
        project_load_profiler.install_profiler(self._project_load_profiler)
        self._project_load_report_timer = QTimer(self)
        self._project_load_report_timer.setSingleShot(True)
        self._project_load_report_timer.timeout.connect(self._emit_project_load_report_if_ready)
        self._project_load_report_poll_ms = 50
        self._project_load_report_grace_seconds = 2.0
        self._task_materialize_batch_size = 8
        self._task_materialize_time_budget_ms = 8.0
        self._task_materialize_queue = []
        self._task_materialize_timer = QTimer(self)
        self._task_materialize_timer.setSingleShot(True)
        self._task_materialize_timer.timeout.connect(self._process_task_materialize_queue)
        self._set_task_loading_text("Tasks loaded")

        self._shot_file_poll_targets = []
        self._shot_file_poll_cursor = 0
        self._shot_file_poll_batch_size = 8
        self._shot_file_poll_timer = QTimer(self)
        self._shot_file_poll_timer.setInterval(1000)
        self._shot_file_poll_timer.timeout.connect(self._poll_visible_shot_card_file_state_batch)
        self._shot_file_tooltip_timer = QTimer(self)
        self._shot_file_tooltip_timer.setInterval(30_000)
        self._shot_file_tooltip_timer.timeout.connect(self._refresh_visible_shot_card_tooltips)

        self._apply_saved_filter_state_to_controls()
        if enable_filters_checkbox is not None:
            enable_filters_checkbox.stateChanged.connect(self._on_enable_filters_changed)
        updater = getattr(self, "_update_assets_action_buttons", None)
        if callable(updater):
            updater()
        self._start_load_timing("startup")
        self._set_filter_controls_enabled(self._filters_enabled())
        self._request_api_refresh()
        if not getattr(self._settings_manager, "staging", False):
            self._start_lock_maintenance_timers()
        else:
            self.set_time_reporting_context(self._settings_manager.server, self._settings_manager.artist["id"])
        self._shot_file_poll_timer.start()
        self._shot_file_tooltip_timer.start()
        
        # Connect scroll detection after UI is loaded
        _single_shot(self, 100, self._setup_scroll_detection)
    
    def _setup_toolbar_layouts(self):
        """Keep filters on one line, with space before the selector controls."""
        for combo in (self.comboBox_sort, self.comboBox_sort_artist,
                      self.comboBox_sort_status):
            combo.setMinimumWidth(128)
        self.comboBox_sort.setMinimumWidth(108)
        self.comboBox_sort_artist.setMaximumWidth(240)
        self.comboBox_sort_status.setMinimumWidth(168)
        self.Search_bar.setMinimumWidth(164)
        self.Search_bar.setMaximumWidth(260)

        def wrap(bar, groups):
            layout = bar.layout()
            while layout.count():
                layout.takeAt(0)
            bar.setMaximumHeight(16777215)
            layout.setContentsMargins(8, 4, 8, 4)
            container = QWidget(bar)
            flow = FlowLayout(container, h_spacing=16, v_spacing=8)
            height = max(32, *(control.sizeHint().height()
                               for controls in groups for control in controls))
            for controls in groups:
                group = QWidget(container)
                row = QtWidgets.QHBoxLayout(group)
                row.setContentsMargins(0, 0, 0, 0)
                row.setSpacing(8)
                for control in controls:
                    row.addWidget(control)
                group.setFixedHeight(height)
                group.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
                flow.addWidget(group)
            layout.addWidget(container)

        wrap(self.top_bar, [
            (self.label_4, self.comboBox_jobs),
            (self.label_3, self.comboBox_preview_size),
            (self.checkBox_refresh,),
            (self.btn_denoise, self.btn_make_previews, self.btn_update_thumbnails, self.btn_export_excel),
            (self.checkBox_compact_view,),
            (self.label_loaded_time, self.label_task_loading),
        ])
        layout = self.search_bar.layout()
        while layout.count():
            layout.takeAt(0)
        layout.setContentsMargins(8, 4, 8, 4)
        scroll = QtWidgets.QScrollArea(self.search_bar)
        scroll.setObjectName("dashboard_filter_scroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        contents = QWidget()
        row = QtWidgets.QHBoxLayout(contents)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(6)
        left = (self.label_mode_state, self.checkBox_enable_filters,
                self.checkBox_show_to_conform, self.checkBox_hidden_shot,
                self.checkBox_hidden_tasks, self.checkBox_show_tasks, self.checkBox_paul_willis_mode)
        right = (self.label_sort, self.comboBox_sort, self.label,
                 self.comboBox_sort_artist, self.label_2,
                 self.comboBox_sort_status, self.Search_bar, self.Label_results)
        boxes = (self.comboBox_sort, self.comboBox_sort_artist,
                 self.comboBox_sort_status, self.Search_bar)
        for box in boxes:
            box.ensurePolished()
        box_height = max(box.sizeHint().height() for box in boxes)
        for box in boxes:
            box.setFixedHeight(box_height)
        for control in left:
            row.addWidget(control)
        row.addSpacing(16)
        row.addStretch(1)
        for control in right:
            row.addWidget(control)
        row.setSizeConstraint(QtWidgets.QLayout.SizeConstraint.SetMinimumSize)
        height = max(control.sizeHint().height() for control in (*left, *right))
        scroll.setFixedHeight(height + scroll.horizontalScrollBar().sizeHint().height())
        scroll.setWidget(contents)
        self.search_bar.setFixedHeight(scroll.height() + 8)
        layout.addWidget(scroll)
        self._filter_row_scroll = scroll

    def _setup_scroll_detection(self):
        """Connect to scroll area's scrollbar signals to detect scrolling."""
        # Find the scroll area in timelines_tabs
        main_scroll = getattr(self, "preview_scroll", None)
        if main_scroll is not None:
            main_scroll.verticalScrollBar().valueChanged.connect(self._on_scroll_activity)
            return
        tabs = self.timelines_tabs
        for i in range(tabs.count()):
            widget = tabs.widget(i)
            if widget:
                # Look for QScrollArea children
                from PyQt6.QtWidgets import QScrollArea
                scroll_areas = widget.findChildren(QScrollArea)
                for scroll_area in scroll_areas:
                    vbar = scroll_area.verticalScrollBar()
                    if vbar:
                        vbar.valueChanged.connect(self._on_scroll_activity)
        
        # Also connect to the main scroll area if it exists
        if hasattr(self, 'scrollArea_frame'):
            scroll_area = self.scrollArea_frame
            if hasattr(scroll_area, 'verticalScrollBar'):
                vbar = scroll_area.verticalScrollBar()
                if vbar:
                    vbar.valueChanged.connect(self._on_scroll_activity)

    def eventFilter(self, watched, event):
        """Handle the Space shortcuts without stealing typing input."""
        viewport = getattr(self, "_status_popup_viewport", None)
        if viewport is not None and watched is viewport and event.type() in (
            QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonRelease,
        ) and event.button() == Qt.MouseButton.LeftButton:
            combo = self.comboBox_sort_status
            index = combo.view().indexAt(event.position().toPoint())
            if index.isValid() and index.flags() & Qt.ItemFlag.ItemIsUserCheckable:
                if event.type() == QEvent.Type.MouseButtonPress:
                    self._on_status_popup_pressed(index)
                # QComboBox otherwise activates its old current item ('All')
                # when its delegate consumes a checkbox click.
                return True
        controller = getattr(self, "_quick_view_controller", None)
        if (
            controller is not None
            and event.type() == QEvent.Type.KeyPress
            and event.key() == Qt.Key.Key_Space
        ):
            if event.isAutoRepeat():
                return False
            if controller.is_open:
                return bool(controller.toggle())
            if not self._quick_view_shortcut_available():
                return False
            if self._open_hovered_render_in_default_app():
                return True
            return bool(controller.toggle())
        return super().eventFilter(watched, event)

    def _open_hovered_render_in_default_app(self) -> bool:
        """Open the render belonging to the hovered Conform/Push2DVR button."""
        for card in self._iter_timeline_shot_cards(visible_only=True):
            button = getattr(card, "btn_latest_render", None)
            hover_button = card._conform_button if getattr(card, "_paul_willis_mode", False) else button
            if hover_button is None or not hover_button.underMouse():
                continue

            render_path = button.property("file_path")
            if not render_path or str(render_path).lower() == "none":
                return False

            folders = getattr(card, "filesIO", None)
            if folders is None or not hasattr(folders, "open_file"):
                return False
            folders.open_file(str(render_path))
            return True
        return False

    def _quick_view_shortcut_available(self) -> bool:
        if not self.isVisible():
            return False
        top_level = self.window()
        if top_level is not None and not top_level.isActiveWindow():
            return False

        app = QtWidgets.QApplication.instance()
        focus_widget = app.focusWidget() if app is not None else None
        return not self._quick_view_focus_blocks_shortcut(focus_widget)

    @staticmethod
    def _quick_view_focus_blocks_shortcut(focus_widget) -> bool:
        if isinstance(
            focus_widget,
            (QtWidgets.QLineEdit, QtWidgets.QTextEdit, QtWidgets.QPlainTextEdit),
        ):
            return True
        if isinstance(focus_widget, QtWidgets.QComboBox):
            if focus_widget.isEditable() or focus_widget.view().isVisible():
                return True
        return False

    def _iter_timeline_shot_cards(
        self,
        timeline_widget: QWidget | None = None,
        *,
        visible_only: bool = False,
    ) -> list:
        tabs = getattr(self, "timelines_tabs", None)
        widget = timeline_widget or (tabs.currentWidget() if tabs is not None else None)
        if not widget or not hasattr(widget, "shots_layout"):
            return []

        cards = []
        for index in range(widget.shots_layout.count()):
            item = widget.shots_layout.itemAt(index)
            card = item.widget() if item else None
            if card is None or not hasattr(card, "data"):
                continue
            if visible_only and card.isHidden():
                continue
            cards.append(card)
        return cards

    def _reset_shot_file_poll_targets(self) -> None:
        conform = bool(getattr(self, "show_to_conform", False))
        new_targets = self._iter_timeline_shot_cards(visible_only=not conform)
        old_names = [
            getattr(card, "objectName", lambda: "")()
            for card in getattr(self, "_shot_file_poll_targets", [])
        ]
        new_names = [getattr(card, "objectName", lambda: "")() for card in new_targets]
        if new_names == old_names:
            self._shot_file_poll_targets = new_targets
            if new_targets:
                self._shot_file_poll_cursor %= len(new_targets)
            else:
                self._shot_file_poll_cursor = 0
            return
        self._shot_file_poll_targets = new_targets
        self._shot_file_poll_cursor = 0

    def _sync_preview_video_cache(self, shot_id: int, preview_video: str) -> None:
        for job in getattr(self, "_jobs_by_id", {}).values():
            for timeline in job.get("timelines", []) or []:
                for shot in timeline.get("shots", []) or []:
                    if shot.get("id") == shot_id:
                        shot["preview_video"] = preview_video
                        return

    def _poll_visible_shot_card_file_state_batch(self) -> None:
        if getattr(getattr(self, "_settings_manager", None), "staging", False):
            return
        timeline_matchmove_refresher = getattr(
            self,
            "_refresh_timeline_matchmove_state",
            None,
        )
        if callable(timeline_matchmove_refresher):
            timeline_matchmove_refresher()
        job_refresher = getattr(self, "_refresh_job_matchmove_state", None)
        if callable(job_refresher):
            job_refresher()
        self._reset_shot_file_poll_targets()
        targets = getattr(self, "_shot_file_poll_targets", [])
        if not hasattr(self, "_preview_updates_pending"):
            self._preview_updates_pending = {}
        if not targets:
            self._retry_preview_updates()
            return

        total = len(targets)
        batch_size = max(1, min(self._shot_file_poll_batch_size, (total + 9) // 10))
        processed = 0
        conform_changed = False
        while processed < min(batch_size, total):
            if self._shot_file_poll_cursor >= total:
                self._shot_file_poll_cursor = 0
            shot_card = targets[self._shot_file_poll_cursor]
            self._shot_file_poll_cursor += 1
            processed += 1

            conform = bool(getattr(self, "show_to_conform", False))
            if shot_card is None or (not shot_card.isVisible() and not (conform and self.isVisible())):
                continue
            shot_dir = getattr(shot_card, "shot_dir", None)
            if not shot_dir:
                continue

            preview_before = str((shot_card.data or {}).get("preview_video") or "").strip()
            render_button = getattr(shot_card, "btn_latest_render", None)
            render_before = (render_button.property("render_display"), render_button.property("file_path")) if render_button else None
            from render_detection import report_loaded_shot
            shot_id = getattr(shot_card, "_shot_id", None)
            if shot_id is not None:
                report_loaded_shot(
                    self._shot_card_api.base_url, shot_id,
                    Path(self.filesIO.convert_path(shot_dir)) / "renders" / "comp",
                )
            try:
                snapshot = self.filesIO.scan_shot_file_state(shot_dir)
            except OSError:
                # Keep the last complete snapshot and retry on the next pass.
                continue
            preview_relative = None
            if hasattr(shot_card, "apply_file_state_snapshot"):
                preview_relative = shot_card.apply_file_state_snapshot(snapshot)
            if conform and render_button and render_before != (render_button.property("render_display"), render_button.property("file_path")):
                conform_changed = True
            if not preview_relative or preview_relative == preview_before:
                continue

            shot_id = getattr(shot_card, "_shot_id", None)
            if shot_id is None:
                continue

            self._sync_preview_video_cache(int(shot_id), preview_relative)
            self._preview_updates_pending[int(shot_id)] = {"path": preview_relative, "retry_at": 0}
        self._retry_preview_updates()
        if conform_changed:
            _single_shot(self, 0, lambda: self._apply_filters(force=True))

    def _retry_preview_updates(self) -> None:
        pending = getattr(self, "_preview_updates_pending", {})
        for shot_id, update in list(pending.items()):
            if time.monotonic() < update["retry_at"]:
                continue
            try:
                self._shot_card_api.update_shot(shot_id, preview_video=update["path"])
            except Exception:
                update["retry_at"] = time.monotonic() + 5
            else:
                pending.pop(shot_id, None)

    def _refresh_visible_shot_card_tooltips(self) -> None:
        for shot_card in self._iter_timeline_shot_cards(visible_only=True):
            refresh = getattr(shot_card, "refresh_file_state_tooltips", None)
            if callable(refresh):
                refresh()

    def _set_loaded_time_text(self, value: str) -> None:
        label = getattr(self, "label_loaded_time", None)
        if label is not None:
            label.setText(f"Loaded in: {value}")

    def _set_task_loading_text(self, value: str) -> None:
        label = getattr(self, "label_task_loading", None)
        if label is not None:
            label.setText(value)
            label.setToolTip("")
            label.show()

    def _prepare_task_loading_progress(self, timeline_index: int | None = None) -> None:
        total = 0
        for entry in getattr(self, "_task_materialize_queue", []):
            total += len(entry.get("task_ids", []) or [])
        if getattr(self, "_awaiting_workspace", False):
            self._startup_task_total = total
            self.startup_progress.emit("Preparing tasks…", 0, total)
        if total > 0:
            self._start_task_loading_timing(timeline_index)
        else:
            self._finish_task_loading_timing(timeline_index)

    def _active_task_loading_key(self, timeline_index: int | None = None):
        if timeline_index is None and self._task_loading_timeline_key is not None:
            return self._task_loading_timeline_key
        return self._timeline_task_loading_key(timeline_index)

    def _timeline_task_loading_key(self, index: int | None = None):
        tabs = getattr(self, "timelines_tabs", None)
        if tabs is None:
            return f"tab-{0 if index is None else index}"
        if index is None:
            index = tabs.currentIndex()
        if index is None:
            index = 0
        widget = tabs.widget(index) if 0 <= index < tabs.count() else None
        if widget is not None:
            name = widget.objectName()
            if name:
                return name
            timeline = getattr(widget, "_last_timeline", None)
            if isinstance(timeline, dict) and timeline.get("id") is not None:
                return f"timeline-{timeline.get('id')}"
        return f"tab-{index}"

    def _start_task_loading_timing(self, timeline_index: int | None = None) -> None:
        self._set_task_loading_text("Loading tasks...")

    def _finish_task_loading_timing(self, timeline_index: int | None = None) -> None:
        self._set_task_loading_text("Tasks loaded")

    def _sync_task_loading_status(self, timeline_index: int | None = None) -> None:
        if getattr(self, "_task_materialize_queue", []):
            self._start_task_loading_timing(timeline_index)
            return
        self._finish_task_loading_timing(timeline_index)

    def _start_load_timing(self, context: str) -> None:
        self._load_timing_context = context
        self._load_timing_started_at = time.perf_counter()
        self._set_loaded_time_text("loading...")

    def _finish_load_timing(self) -> None:
        if self._load_timing_started_at is None:
            self._load_timing_context = None
            return
        elapsed = max(0.0, time.perf_counter() - self._load_timing_started_at)
        self._set_loaded_time_text(f"{elapsed:.1f}s")
        self._load_timing_context = None
        self._load_timing_started_at = None

    def _fail_load_timing(self) -> None:
        if self._load_timing_context is None:
            return
        self._set_loaded_time_text("failed")
        self._load_timing_context = None
        self._load_timing_started_at = None

    def _finish_timed_load_after_data(self) -> None:
        if self._load_timing_context == "manual_refresh":
            self._finish_load_timing()
        elif self._load_timing_context == "startup" and self.comboBox_jobs.count() == 0:
            self._finish_load_timing()

    def _default_saved_filter_state(self) -> dict:
        return {
            "enabled": True,
            "sort_mode": "title_asc",
            "artist_id": None,
            "status_values": [],
            "show_hidden_shots": False,
            "show_hidden_tasks": False,
            "show_to_conform": False,
        }

    def _normalize_saved_filter_state(self, state: dict | None) -> dict:
        normalized = self._default_saved_filter_state()
        if isinstance(state, dict):
            normalized.update(state)
        normalized["enabled"] = bool(normalized.get("enabled", True))
        normalized["sort_mode"] = str(normalized.get("sort_mode", "title_asc") or "title_asc")
        normalized["artist_id"] = normalized.get("artist_id")
        normalized["status_values"] = [
            value
            for value in normalized.get("status_values", []) or []
            if value not in (None, "")
        ]
        normalized["show_hidden_shots"] = bool(normalized.get("show_hidden_shots", False))
        normalized["show_hidden_tasks"] = bool(normalized.get("show_hidden_tasks", False))
        normalized["show_to_conform"] = bool(normalized.get("show_to_conform", False))
        return normalized

    def _load_saved_filter_state(self) -> dict:
        if not hasattr(self, "_settings_manager") or self._settings_manager is None:
            return self._default_saved_filter_state()
        if not self._settings_manager.get("remember_last_session", True):
            return self._default_saved_filter_state()
        saved = self._settings_manager.get("nukedash_filter_state", self._default_saved_filter_state())
        return self._normalize_saved_filter_state(saved)

    def _current_structured_filter_state(self) -> dict:
        sort_combo = getattr(self, "comboBox_sort", None)
        return self._normalize_saved_filter_state(
            {
                "enabled": self._filters_enabled(),
                "sort_mode": (
                    sort_combo.currentData()
                    if sort_combo is not None and sort_combo.currentData() is not None
                    else "title_asc"
                ),
                "artist_id": self.comboBox_sort_artist.currentData(),
                "status_values": sorted(getattr(self, "_status_filter_values", set())),
                "show_hidden_shots": bool(getattr(self, "show_hidden_shots", False)),
                "show_hidden_tasks": bool(getattr(self, "show_hidden_tasks", False)),
                "show_to_conform": bool(getattr(self, "show_to_conform", False)),
            }
        )

    def _persist_filter_state(self) -> None:
        if getattr(self, "_restoring_filter_controls", False):
            return
        if not hasattr(self, "_settings_manager") or self._settings_manager is None:
            return
        if not self._settings_manager.get("remember_last_session", True):
            self._saved_filter_state = self._default_saved_filter_state()
            self._settings_manager.set(
                "nukedash_filter_state", self._saved_filter_state, save=False
            )
            return
        self._saved_filter_state = self._current_structured_filter_state()
        self._settings_manager.set(
            "nukedash_filter_state", self._saved_filter_state, save=False
        )

    def _on_remember_last_session_changed(self, enabled: bool) -> None:
        if not hasattr(self, "_settings_manager") or self._settings_manager is None:
            return
        if enabled:
            self._persist_filter_state()
            return
        self._saved_filter_state = self._default_saved_filter_state()
        self._settings_manager.set("nukedash_filter_state", self._saved_filter_state, save=False)

    def _apply_saved_artist_filter(self) -> None:
        target_artist_id = self._saved_filter_state.get("artist_id")
        combo = getattr(self, "comboBox_sort_artist", None)
        if combo is None:
            return
        combo.blockSignals(True)
        try:
            for index in range(combo.count()):
                if combo.itemData(index) == target_artist_id:
                    combo.setCurrentIndex(index)
                    return
            all_index = combo.findData(None)
            combo.setCurrentIndex(all_index if all_index >= 0 else 0)
        finally:
            combo.blockSignals(False)

    def _apply_saved_status_filter_values(self) -> None:
        if not hasattr(self, "_status_filter_items"):
            return
        target_values = {
            value
            for value in self._saved_filter_state.get("status_values", []) or []
            if value in self._status_filter_items
        }
        self._status_filter_blocked = True
        try:
            for value, item in self._status_filter_items.items():
                item.setCheckState(
                    Qt.CheckState.Checked
                    if value in target_values
                    else Qt.CheckState.Unchecked
                )
        finally:
            self._status_filter_blocked = False
        self._status_filter_values = set(target_values)
        self._update_status_filter_label()

    def _apply_saved_filter_state_to_controls(self) -> None:
        self._restoring_filter_controls = True
        try:
            if hasattr(self, "checkBox_enable_filters") and self.checkBox_enable_filters:
                self.checkBox_enable_filters.blockSignals(True)
                self.checkBox_enable_filters.setChecked(
                    bool(self._saved_filter_state.get("enabled", True))
                )
                self.checkBox_enable_filters.blockSignals(False)
            if hasattr(self, "checkBox_hidden_shot") and self.checkBox_hidden_shot:
                self.checkBox_hidden_shot.blockSignals(True)
                self.checkBox_hidden_shot.setChecked(
                    bool(self._saved_filter_state.get("show_hidden_shots", False))
                )
                self.checkBox_hidden_shot.blockSignals(False)
            if hasattr(self, "checkBox_hidden_tasks") and self.checkBox_hidden_tasks:
                self.checkBox_hidden_tasks.blockSignals(True)
                self.checkBox_hidden_tasks.setChecked(
                    bool(self._saved_filter_state.get("show_hidden_tasks", False))
                )
                self.checkBox_hidden_tasks.blockSignals(False)
            if hasattr(self, "checkBox_show_to_conform") and self.checkBox_show_to_conform:
                self.checkBox_show_to_conform.blockSignals(True)
                self.checkBox_show_to_conform.setChecked(
                    bool(self._saved_filter_state.get("show_to_conform", False))
                )
                self.checkBox_show_to_conform.blockSignals(False)
            sort_combo = getattr(self, "comboBox_sort", None)
            if sort_combo is not None:
                sort_combo.blockSignals(True)
                idx = sort_combo.findData(self._saved_filter_state.get("sort_mode", "title_asc"))
                sort_combo.setCurrentIndex(idx if idx >= 0 else 0)
                sort_combo.blockSignals(False)
            if hasattr(self, "Search_bar") and self.Search_bar:
                self.Search_bar.blockSignals(True)
                self.Search_bar.clear()
                self.Search_bar.blockSignals(False)
            self.show_hidden_shots = bool(
                getattr(self, "checkBox_hidden_shot", None)
                and self.checkBox_hidden_shot.isChecked()
            )
            self.show_hidden_tasks = bool(
                getattr(self, "checkBox_hidden_tasks", None)
                and self.checkBox_hidden_tasks.isChecked()
            )
            self.show_to_conform = bool(
                getattr(self, "checkBox_show_to_conform", None)
                and self.checkBox_show_to_conform.isChecked()
            )
            self._apply_saved_artist_filter()
            self._apply_saved_status_filter_values()
        finally:
            self._restoring_filter_controls = False

    def _current_task_render_state(
        self,
        *,
        filters_enabled: bool | None = None,
        search_text: str | None = None,
        artist_filter=None,
        status_filter_values=None,
        hide_hidden_tasks: bool | None = None,
    ) -> dict:
        return {
            "filters_enabled": self._filters_enabled() if filters_enabled is None else bool(filters_enabled),
            "search_text": (
                self.Search_bar.text().strip().lower()
                if search_text is None
                else str(search_text or "").strip().lower()
            ),
            "artist_filter": self.comboBox_sort_artist.currentData() if artist_filter is None else artist_filter,
            "status_filter_values": sorted(
                set(getattr(self, "_status_filter_values", set()) if status_filter_values is None else status_filter_values)
            ),
            "hide_hidden_tasks": (
                (not self.show_hidden_tasks)
                if hide_hidden_tasks is None
                else bool(hide_hidden_tasks)
            ),
        }

    def _task_matches_filters(
        self,
        task_data: dict,
        *,
        search_text: str = "",
        artist_filter=None,
        status_filter_values=None,
        hide_hidden_tasks: bool = True,
    ) -> bool:
        if not isinstance(task_data, dict):
            return False
        if hide_hidden_tasks and task_data.get("hidden", False):
            return False
        if artist_filter is not None and task_data.get("artist") != artist_filter:
            return False
        status_values = set(status_filter_values or set())
        if status_values and task_data.get("status") not in status_values:
            return False
        if search_text:
            searchable = " ".join(
                str(part or "")
                for part in (task_data.get("title"), task_data.get("notes"))
                if part
            ).lower()
            if search_text not in searchable:
                return False
        return True

    def _visible_task_ids_for_shot(
        self,
        shot_data: dict,
        *,
        search_text: str = "",
        artist_filter=None,
        status_filter_values=None,
        hide_hidden_tasks: bool = True,
        filters_enabled: bool = True,
    ) -> list:
        visible_ids = []
        for task in shot_data.get("tasks", []) or []:
            task_id = task.get("id")
            if task_id is None:
                continue
            if not filters_enabled:
                visible_ids.append(task_id)
                continue
            if self._task_matches_filters(
                task,
                search_text=search_text,
                artist_filter=artist_filter,
                status_filter_values=status_filter_values,
                hide_hidden_tasks=hide_hidden_tasks,
            ):
                visible_ids.append(task_id)
        return visible_ids

    def _shot_matches_search(self, shot_data: dict, search_text: str) -> bool:
        if not search_text:
            return True
        searchable = " ".join(
            str(part or "")
            for part in (shot_data.get("title"), shot_data.get("notes"))
            if part
        ).lower()
        return search_text in searchable

    def _reset_task_materialize_queue(self) -> None:
        timer = getattr(self, "_task_materialize_timer", None)
        if timer is not None:
            timer.stop()
        self._task_materialize_queue = []

    def _enqueue_task_materialization(self, shot_card: widgets.ShotCard, task_ids: list) -> None:
        if not task_ids:
            return
        if not hasattr(self, "_task_materialize_queue"):
            self._task_materialize_queue = []
        self._task_materialize_queue.append(
            {"shot_card": shot_card, "task_ids": list(task_ids)}
        )

    def _process_task_materialize_queue(self, max_widgets: int | None = None) -> None:
        if not hasattr(self, "_task_materialize_queue"):
            self._task_materialize_queue = []
        if self._task_materialize_queue:
            self._start_task_loading_timing()
        batch_size = getattr(self, "_task_materialize_batch_size", 20)
        budget = batch_size if max_widgets is None else max(0, int(max_widgets))
        deadline = time.perf_counter() + (
            max(0.0, float(getattr(self, "_task_materialize_time_budget_ms", 8.0))) / 1000.0
        )
        while budget > 0 and self._task_materialize_queue:
            entry = self._task_materialize_queue[0]
            shot_card = entry.get("shot_card")
            pending_ids = list(entry.get("task_ids", []))
            if shot_card is None:
                self._task_materialize_queue.pop(0)
                continue
            try:
                created_ids = shot_card.materialize_task_ids(pending_ids, max_count=budget)
            except RuntimeError:
                self._task_materialize_queue.pop(0)
                continue
            if created_ids:
                created_set = set(created_ids)
                entry["task_ids"] = [
                    task_id for task_id in pending_ids if task_id not in created_set
                ]
                budget -= len(created_ids)
            else:
                entry["task_ids"] = []
            if not entry["task_ids"]:
                self._task_materialize_queue.pop(0)
            if max_widgets is None and time.perf_counter() >= deadline:
                break
        timer = getattr(self, "_task_materialize_timer", None)
        if self._task_materialize_queue and timer is not None:
            timer.start(0)
        self._sync_task_loading_status()
        if getattr(self, "_awaiting_workspace", False) and self._startup_filters_applied:
            remaining = sum(len(entry["task_ids"]) for entry in self._task_materialize_queue)
            total = self._startup_task_total
            self.startup_progress.emit(f"Loading tasks {total - remaining}/{total}", total - remaining, total)
            if not remaining:
                self._finish_workspace_startup()

    def _finish_workspace_startup(self):
        self._awaiting_workspace = False
        if not getattr(self._settings_manager, "staging", False):
            self.set_auto_refresh_paused(False, reason="workspace_startup")
        self.startup_ready.emit()

    def _set_project_load_profiler_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if not enabled and self._project_load_profiler.has_active_session():
            self._project_load_profiler.mark_incomplete("disabled")
            self._emit_project_load_report_if_ready(force=True)
        self._project_load_profiler.set_enabled(enabled)

    def _start_project_switch_profile(self, job_data: dict) -> None:
        if not self._project_load_profiler.enabled:
            return
        if self._project_load_profiler.has_active_session():
            self._project_load_profiler.mark_incomplete("replaced_by_new_switch")
            self._emit_project_load_report_if_ready(force=True)
        self._project_load_report_timer.stop()
        self._project_load_profiler.start_session(
            job_data.get("id"), job_data.get("title", "Untitled Job")
        )

    def _complete_project_switch_profile(self) -> None:
        if not self._project_load_profiler.has_active_session():
            return
        self._project_load_profiler.mark_success()
        self._emit_project_load_report_if_ready()

    def _fail_project_switch_profile(self, reason: str) -> None:
        if not self._project_load_profiler.has_active_session():
            return
        self._project_load_profiler.mark_failed(reason)
        self._emit_project_load_report_if_ready(force=True)

    def _emit_project_load_report_if_ready(self, force: bool = False) -> None:
        emitted = self._project_load_profiler.emit_report_if_ready(
            grace_seconds=self._project_load_report_grace_seconds,
            force=force,
        )
        if emitted or not self._project_load_profiler.has_pending_report():
            self._project_load_report_timer.stop()
            return
        self._project_load_report_timer.start(self._project_load_report_poll_ms)
    
    def _on_scroll_activity(self, value):
        """Called when user scrolls - defer expensive operations."""
        self._is_scrolling = True
        # Reset the scroll end timer
        self._scroll_end_timer.stop()
        self._scroll_end_timer.start()
    
    def _on_scroll_ended(self):
        """Called when scrolling has stopped for 150ms."""
        self._is_scrolling = False
        # If there's a pending filter apply, do it now
        if self._pending_filter_apply:
            self._pending_filter_apply = False
            self._apply_filters()
        
        # Save session state when scrolling stops (but not during initial load)
        if not self._initial_load and self._session_restored:
            self._save_session_state()

    def _start_lock_maintenance_timers(self):
        self._lock_thread = QThread(self)
        self._lock_worker = NukeLockWorker(
            api=http_help.DjangoAPI(base_url=self._lock_read_api.base_url, skip_activity_logging=True),
            interval_ms=self._lock_interval_ms,
            release_grace_sec=self._lock_release_grace_sec,
            auto_release=self._lock_auto_release,
            debug=self._debug_nuke_detector,
        )
        self._lock_worker.moveToThread(self._lock_thread)
        self.lock_claim_requested.connect(self._lock_worker.claim)
        self.lock_launch_finished.connect(self._lock_worker.finish_launch)
        self.lock_stop_requested.connect(self._lock_worker.stop)
        self.lock_release_settings_changed.connect(self._lock_worker.configure_release)
        self.lock_debug_changed.connect(self._lock_worker.configure_debug)
        self.lock_interval_changed.connect(self._lock_worker.configure_interval)
        self.lock_clear_preview_requested.connect(self._lock_worker.preview_clear)
        self.lock_clear_requested.connect(self._lock_worker.clear_locks)
        self._lock_worker.clear_preview_ready.connect(self.lock_clear_preview_ready)
        self._lock_worker.clear_finished.connect(self.lock_clear_finished)
        self._lock_worker.lock_updated.connect(self._on_worker_lock_updated)
        self._lock_worker.claim_finished.connect(self._on_nuke_lock_claimed)
        self._lock_worker.stopped.connect(self._lock_thread.quit, Qt.ConnectionType.DirectConnection)
        self._lock_thread.started.connect(self._lock_worker.start)
        self._lock_thread.finished.connect(self._lock_worker.deleteLater)
        self._lock_thread.start()

    def set_nuke_lock_release_settings(self, grace_seconds: int, enabled: bool):
        self._lock_release_grace_sec = max(1, min(3600, int(grace_seconds)))
        self._lock_auto_release = bool(enabled)
        self.lock_release_settings_changed.emit(self._lock_release_grace_sec, self._lock_auto_release)

    def set_nuke_detector_debug(self, enabled: bool):
        self._debug_nuke_detector = bool(enabled)
        self.lock_debug_changed.emit(self._debug_nuke_detector)

    def set_nuke_detector_interval(self, seconds: int):
        seconds = max(1, min(60, int(seconds)))
        self._lock_interval_ms = seconds * 1000
        self.lock_interval_changed.emit(seconds)

    @pyqtSlot(int, object)
    def _on_worker_lock_updated(self, shot_id, value):
        if not self._shutting_down:
            self._apply_shot_lock_value(shot_id, value)

    def _active_job_data(self) -> dict | None:
        jobs_by_id = getattr(self, "_jobs_by_id", None)
        active_job_id = getattr(self, "_active_job_id", None)
        if isinstance(jobs_by_id, dict) and active_job_id in jobs_by_id:
            job_data = jobs_by_id.get(active_job_id)
            if isinstance(job_data, dict):
                return job_data

        pending_job_data = getattr(self, "_pending_job_data", None)
        if isinstance(pending_job_data, dict):
            return pending_job_data

        combo = getattr(self, "comboBox_jobs", None)
        combo_job_id = combo.currentData() if combo is not None else None
        if isinstance(jobs_by_id, dict) and combo_job_id in jobs_by_id:
            job_data = jobs_by_id.get(combo_job_id)
            if isinstance(job_data, dict):
                return job_data
        return None

    def _active_timeline_data(self) -> dict | None:
        tabs = getattr(self, "timelines_tabs", None)
        if tabs is None:
            return None

        current_widget = tabs.currentWidget()
        current_timeline = getattr(current_widget, "_last_timeline", None)
        if isinstance(current_timeline, dict):
            return current_timeline

        job_data = self._active_job_data()
        timelines = job_data.get("timelines", []) if isinstance(job_data, dict) else []

        if current_widget is not None:
            name = str(current_widget.objectName() or "")
            if name.startswith("timeline-"):
                try:
                    timeline_id = int(name.split("timeline-", 1)[1])
                except ValueError:
                    timeline_id = None
                if timeline_id is not None:
                    for timeline in timelines:
                        if timeline.get("id") == timeline_id:
                            return timeline

        index = tabs.currentIndex()
        if isinstance(index, int) and 0 <= index < len(timelines):
            timeline = timelines[index]
            if isinstance(timeline, dict):
                return timeline
        return None

    def _path_from_base_path(self, value: str | None) -> Path | None:
        normalized = str(value or "").strip()
        if not normalized:
            return None
        try:
            normalized = self.filesIO.convert_path(normalized)
        except Exception:
            pass
        normalized = str(normalized or "").strip()
        return Path(normalized) if normalized else None

    def _first_shot_dir_for_timeline(self, timeline_data: dict | None) -> Path | None:
        shots = timeline_data.get("shots", []) if isinstance(timeline_data, dict) else []
        for shot in shots:
            shot_dir = self._path_from_base_path((shot or {}).get("base_path"))
            if shot_dir is not None:
                return shot_dir
        return None

    def _first_shot_dir_for_job(self, job_data: dict | None) -> Path | None:
        timelines = job_data.get("timelines", []) if isinstance(job_data, dict) else []
        for timeline in timelines:
            shot_dir = self._first_shot_dir_for_timeline(timeline)
            if shot_dir is not None:
                return shot_dir
        return None

    def _infer_vfx_root_from_shot_dir(self, shot_dir: Path | None) -> Path | None:
        if shot_dir is None:
            return None
        timeline_root = shot_dir.parent
        if not timeline_root or timeline_root == shot_dir:
            return None
        if timeline_root.name.lower() in ASSET_ROOT_DIRECTORY_NAMES:
            return timeline_root
        vfx_root = timeline_root.parent
        if not vfx_root or vfx_root == timeline_root:
            return None
        return vfx_root

    def _job_uses_timeline_directories(self, shot_dir: Path | None) -> bool:
        if shot_dir is None:
            return False
        timeline_root = shot_dir.parent
        return bool(
            timeline_root and timeline_root.name.lower() not in ASSET_ROOT_DIRECTORY_NAMES
        )

    def _setup_assets_menus(self) -> None:
        row = getattr(self, "assets_actions_row", None)
        if row is not None and not isinstance(row.layout(), FlowLayout):
            old_layout = row.layout()
            controls = []
            while old_layout.count():
                item = old_layout.takeAt(0)
                if item.widget() is not None:
                    controls.append(item.widget())
            sip.delete(old_layout)
            self.horizontalLayout_assets_actions = FlowLayout(row, h_spacing=6, v_spacing=6)
            for control in controls:
                self.horizontalLayout_assets_actions.addWidget(control)
            row.setMaximumHeight(16777215)
            row.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        button = getattr(self, "btn_open_job_matchmove", None)
        self._job_matchmove_buttons = [button] if button is not None else []
        if button is not None:
            button.hide()
            button.clicked.connect(lambda checked=False, button=button: self._on_open_job_matchmove_clicked(button))
            button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda pos, button=button: self._on_job_matchmove_context_menu(pos, button)
            )
        if hasattr(self, "btn_open_timeline_assets") and self.btn_open_timeline_assets:
            self._timeline_assets_menu = QMenu(self)
            self._timeline_assets_menu.aboutToShow.connect(
                self._on_timeline_assets_menu_about_to_show
            )
            self.btn_open_timeline_assets.setMenu(self._timeline_assets_menu)
            self.btn_open_timeline_assets.setPopupMode(
                QToolButton.ToolButtonPopupMode.InstantPopup
            )
            self.btn_open_timeline_assets.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextOnly
            )
        if hasattr(self, "btn_open_job_assets") and self.btn_open_job_assets:
            self.btn_open_job_assets.clicked.connect(self._on_open_job_assets_clicked)
            self.btn_open_job_assets.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        for name, callback in (
            ("btn_open_job_assets", self._show_job_assets_matchmove_menu),
            ("btn_open_timeline_assets", self._show_timeline_assets_matchmove_menu),
        ):
            button = getattr(self, name, None)
            if button is not None:
                button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
                button.customContextMenuRequested.connect(
                    lambda pos, button=button, callback=callback: callback(button.mapToGlobal(pos))
                )

    def _resolve_job_assets_dir(self) -> Path | None:
        shot_dir = self._first_shot_dir_for_job(self._active_job_data())
        vfx_root = self._infer_vfx_root_from_shot_dir(shot_dir)
        if vfx_root is None:
            return None
        return _dashboard_asset_path(vfx_root, 'job_assets')

    def _resolved_job_matchmove_dir(self) -> Path | None:
        configured = str((self._active_job_data() or {}).get("matchmove_path") or "").strip()
        if configured:
            return self._path_from_base_path(configured)
        assets = self._resolve_job_assets_dir()
        if assets is None:
            return None
        return _dashboard_asset_path(assets.parent, 'job_assets', 'matchmove')

    def _discover_job_matchmove_candidates(self, job_data: dict | None = None) -> list[TimelineMatchmoveCandidate]:
        job = job_data if isinstance(job_data, dict) else self._active_job_data()
        candidates = []
        seen = set()
        for timeline in (job or {}).get("timelines", []) or []:
            for candidate in self._discover_timeline_matchmove_candidates(timeline):
                key = os.path.normcase(os.path.realpath(candidate.sequence_info.folder_path))
                if key not in seen:
                    seen.add(key)
                    candidates.append(candidate)
        return sorted(candidates, key=lambda candidate: (
            candidate.display_title.casefold(), candidate.sequence_info.folder_path.casefold()
        ))

    def _apply_job_payload(self, payload: dict | None) -> None:
        if not isinstance(payload, dict):
            return
        job = getattr(self, "_jobs_by_id", {}).get(payload.get("id"))
        if isinstance(job, dict):
            # PATCH responses include nested timelines; preserve existing tab payloads.
            job.update({key: value for key, value in payload.items() if key != "timelines"})

    def _set_job_matchmove_state(self, projects, matchmove_dir) -> None:
        assets = getattr(self, "btn_open_job_assets", None)
        if assets is not None:
            assets.setText("Job Assets")
            widgets._set_dynamic_property(assets, "has_matchmove", "false")
        buttons = getattr(self, "_job_matchmove_buttons", [])
        if not buttons:
            return
        layout = getattr(self, "horizontalLayout_assets_actions", None)
        while len(buttons) < len(projects):
            button = QToolButton(buttons[0].parentWidget())
            button.setObjectName("btn_open_job_matchmove")
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            button.clicked.connect(
                lambda checked=False, button=button: self._on_open_job_matchmove_clicked(button)
            )
            button.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            button.customContextMenuRequested.connect(
                lambda pos, button=button: self._on_job_matchmove_context_menu(pos, button)
            )
            if layout is not None:
                layout.insertWidget(layout.indexOf(buttons[0]) + len(buttons), button)
            buttons.append(button)
        while len(buttons) > max(1, len(projects)):
            button = buttons.pop()
            button.hide()
            if layout is not None:
                layout.removeWidget(button)
            button.deleteLater()
        helpers = widgets._load_matchmove_helpers() if projects else None
        for index, button in enumerate(buttons):
            project = projects[index] if index < len(projects) else None
            button.setVisible(project is not None)
            widgets._set_dynamic_property(button, "has_matchmove", "true" if project else "false")
            if project is None:
                button.setText("3DE")
                button.setToolTip("")
                button.setProperty("project_path", "")
                button.setProperty("project_key", "")
                continue
            match = helpers.GENERIC_PROJECT_FILENAME_RE.match(project.name)
            key = ("versioned:" + match.group("base") if match else "standalone:" + project.name).casefold()
            button.setProperty("project_key", key)
            button.setProperty("project_path", str(project))
            button.setText(re.sub(r"_matchmove", "", project.name, flags=re.IGNORECASE))
            button.setToolTip(f"Open 3DE project\n{project}\nRight-click to open work or export folders")
        if layout is not None:
            layout.invalidate()

    def _on_open_job_matchmove_clicked(self, button=None) -> None:
        if not filesIO.job_path_available(self, self._first_shot_dir_for_job(self._active_job_data())):
            return
        button = button or self.btn_open_job_matchmove
        key = button.property("project_key")
        self._refresh_job_matchmove_state()
        project = next((candidate.property("project_path")
                        for candidate in self._job_matchmove_buttons
                        if key and candidate.property("project_key") == key), None)
        if not project or not Path(project).is_file():
            QMessageBox.warning(self, "Open Matchmove",
                                "This 3DE project is unavailable. The file may have moved or been deleted.")
            return
        self._open_timeline_matchmove_project(project)

    def _on_job_matchmove_context_menu(self, pos, button=None) -> None:
        button = button or self.btn_open_job_matchmove
        menu = QMenu(self)
        try:
            for folder in ("work", "export"):
                action = menu.addAction(f"Open {folder.title()} in Explorer")
                action.triggered.connect(
                    lambda checked=False, folder=folder: self._open_job_matchmove_folder(folder)
                )
            menu.exec(button.mapToGlobal(pos))
        finally:
            menu.deleteLater()

    def _open_job_matchmove_folder(self, folder: str) -> None:
        if not filesIO.job_path_available(self, self._first_shot_dir_for_job(self._active_job_data())):
            return
        try:
            root = self._resolved_job_matchmove_dir()
            if root is None:
                raise FileNotFoundError("No job matchmove folder could be resolved")
            helpers = widgets._load_matchmove_helpers()
            builder = {"work": helpers.build_work_directory, "export": helpers.build_export_directory}[folder]
            directory = Path(builder(str(root)))
            if not directory.is_dir():
                raise FileNotFoundError(f"The 3DE {folder} folder is unavailable:\n{directory}")
            self.filesIO.openFileLocation(str(directory))
        except Exception as exc:
            QMessageBox.warning(self, "Open Matchmove Folder", f"Could not open the {folder} folder.\n\n{exc}")

    def _refresh_job_matchmove_state(self):
        directory = None
        try:
            directory = self._resolved_job_matchmove_dir()
            projects = widgets.list_matchmove_projects(str(directory)) if directory else []
        except Exception:
            projects = []
        self._set_job_matchmove_state(projects, directory)
        return projects

    def _populate_job_assets_menu(self, menu: QMenu) -> bool:
        menu.clear()
        if not isinstance(self._active_job_data(), dict):
            return False
        open_assets = menu.addAction("Open Job Assets in File Browser")
        open_assets.setEnabled(self._resolve_job_assets_dir() is not None or self._resolved_job_matchmove_dir() is not None)
        open_assets.triggered.connect(self._on_open_job_assets_clicked)
        menu.addSeparator()
        create_cg = menu.addAction("Create CG Asset")
        create_cg.setEnabled(self._resolve_job_assets_dir() is not None)
        create_cg.triggered.connect(lambda checked=False: cg_asset_actions.create_for_job(self))
        menu.addSeparator()
        try:
            directory = self._resolved_job_matchmove_dir()
            projects = widgets.list_matchmove_projects(str(directory)) if directory else []
            self._set_job_matchmove_state(projects, directory)
            matchmove_menu = menu.addMenu("Matchmove")
            # Scan only when the menu is opened, never on every dashboard refresh.
            candidates = self._discover_job_matchmove_candidates() if directory else []
            create = matchmove_menu.addAction("Create New 3DE Project")
            create.setEnabled(bool(directory and candidates))
            if directory and candidates:
                create.triggered.connect(lambda checked=False: self._create_job_matchmove_project())
            else:
                reason = "No job matchmove folder could be resolved" if directory is None else "No valid EXR precomp folders found in this job"
                message = matchmove_menu.addAction(reason)
                message.setEnabled(False)
        except Exception as exc:
            self._set_job_matchmove_state([], None)
            unavailable = menu.addAction(f"Matchmove unavailable: {exc}")
            unavailable.setEnabled(False)
        return True

    def _show_job_assets_matchmove_menu(self, global_pos) -> bool:
        menu = QMenu(self)
        shown = self._populate_job_assets_menu(menu)
        if shown:
            menu.exec(global_pos)
        return shown

    def _legacy_timeline_assets_dir(self) -> Path | None:
        assets = self._resolve_timeline_assets_dir()
        try:
            return assets if assets is not None and assets.is_dir() else None
        except OSError:
            return None

    def _resolve_timeline_assets_dir(self) -> Path | None:
        timeline_data = self._active_timeline_data()
        shot_dir = self._first_shot_dir_for_timeline(timeline_data)
        if shot_dir is not None:
            timeline_root = shot_dir.parent
            if timeline_root and timeline_root.name.lower() not in ASSET_ROOT_DIRECTORY_NAMES:
                return _dashboard_asset_path(timeline_root, 'timeline_assets')

        job_data = self._active_job_data()
        reference_shot_dir = self._first_shot_dir_for_job(job_data)
        if not self._job_uses_timeline_directories(reference_shot_dir):
            return None

        vfx_root = self._infer_vfx_root_from_shot_dir(reference_shot_dir)
        timeline_title = str((timeline_data or {}).get("title") or "").strip()
        if vfx_root is None or not timeline_title:
            return None
        return _dashboard_asset_path(vfx_root / timeline_title, 'timeline_assets')

    def _resolved_timeline_matchmove_dir(self) -> Path | None:
        timeline_data = self._active_timeline_data()
        configured_path = str((timeline_data or {}).get("matchmove_path") or "").strip()
        if configured_path:
            try:
                configured_path = self.filesIO.convert_path(configured_path)
            except Exception:
                pass
            return Path(str(configured_path))

        timeline_assets_dir = self._resolve_timeline_assets_dir()
        if timeline_assets_dir is None:
            return None
        return _dashboard_asset_path(timeline_assets_dir.parent, 'timeline_assets', 'matchmove')

    def _discover_timeline_matchmove_candidates(
        self,
        timeline_data: dict | None = None,
    ) -> list[TimelineMatchmoveCandidate]:
        timeline_payload = timeline_data if isinstance(timeline_data, dict) else self._active_timeline_data()
        if not isinstance(timeline_payload, dict):
            return []

        candidates: list[TimelineMatchmoveCandidate] = []
        seen_folders: set[str] = set()
        for shot in timeline_payload.get("shots", []) or []:
            shot_root = self._path_from_base_path((shot or {}).get("base_path"))
            if shot_root is None:
                continue
            shot_title = str((shot or {}).get("title") or shot_root.name or "Shot")
            shot_id = (shot or {}).get("id")
            for sequence_info in widgets.list_valid_precomp_sequences(str(shot_root)):
                folder_key = os.path.normcase(os.path.normpath(sequence_info.folder_path))
                if folder_key in seen_folders:
                    continue
                seen_folders.add(folder_key)
                candidates.append(
                    TimelineMatchmoveCandidate(
                        shot_id=shot_id,
                        shot_title=shot_title,
                        shot_root=str(shot_root),
                        sequence_info=sequence_info,
                        timeline_title=str(timeline_payload.get("title") or "Timeline"),
                    )
                )

        return sorted(
            candidates,
            key=lambda candidate: (
                candidate.shot_title.lower(),
                Path(candidate.sequence_info.folder_path).name.lower(),
            ),
        )

    def _apply_timeline_payload(self, timeline_payload: dict | None) -> None:
        if not isinstance(timeline_payload, dict):
            return

        timeline_id = timeline_payload.get("id")
        try:
            timeline_id_int = int(timeline_id)
        except (TypeError, ValueError):
            return

        for job_data in getattr(self, "_jobs_by_id", {}).values():
            timelines = job_data.get("timelines", []) if isinstance(job_data, dict) else []
            for index, timeline in enumerate(timelines):
                if timeline.get("id") != timeline_id_int:
                    continue
                merged = dict(timeline)
                merged.update(timeline_payload)
                timelines[index] = merged
                break

        tabs = getattr(self, "timelines_tabs", None)
        if tabs is None:
            return
        for index in range(tabs.count()):
            widget = tabs.widget(index)
            current_payload = getattr(widget, "_last_timeline", None)
            if isinstance(current_payload, dict) and current_payload.get("id") == timeline_id_int:
                merged = dict(current_payload)
                merged.update(timeline_payload)
                widget._last_timeline = merged

    def _open_timeline_matchmove_project(self, project_path: str) -> None:
        if not filesIO.job_path_available(self, project_path):
            return
        try:
            widgets.open_3de_project(project_path)
        except Exception as exc:
            QMessageBox.warning(
                self,
                "Open Matchmove",
                f"Could not open the 3DE project.\n\n{project_path}\n\n{exc}",
            )

    def _set_timeline_matchmove_state(
        self,
        existing_projects,
        matchmove_dir: Path | None,
    ) -> None:
        button = getattr(self, "btn_open_timeline_assets", None)
        if button is None:
            return

        projects = list(existing_projects or [])
        has_matchmove = bool(projects)
        widgets._set_dynamic_property(
            button,
            "has_matchmove",
            "true" if has_matchmove else "false",
        )
        button.setText("Timeline Assets · 3DE" if has_matchmove else "Timeline Assets")

        if has_matchmove:
            project_label = "project" if len(projects) == 1 else "projects"
            button.setToolTip(
                f"{len(projects)} timeline matchmove {project_label}\n"
                f"{matchmove_dir}\nClick for asset options"
            )
        elif button.isEnabled():
            folder_path = str(button.property("folder_path") or "").strip()
            tooltip = "Open timeline assets and matchmove options"
            if folder_path:
                tooltip = f"{tooltip}\n{folder_path}"
            button.setToolTip(tooltip)

    def _refresh_timeline_matchmove_state(self):
        button = getattr(self, "btn_open_timeline_assets", None)
        existing_projects = []
        matchmove_dir = None
        if button is not None and button.isEnabled():
            try:
                matchmove_dir = self._resolved_timeline_matchmove_dir()
                if matchmove_dir is not None:
                    existing_projects = widgets.list_matchmove_projects(str(matchmove_dir))
            except Exception:
                existing_projects = []
        self._set_timeline_matchmove_state(existing_projects, matchmove_dir)
        return existing_projects

    def _populate_timeline_assets_menu(self, menu: QMenu) -> bool:
        timeline_data = self._active_timeline_data()
        if not isinstance(timeline_data, dict):
            return False

        menu.clear()
        open_assets = menu.addAction("Open Timeline Assets in File Browser")
        open_assets.triggered.connect(self._on_open_timeline_assets_clicked)
        menu.addSeparator()

        try:
            try:
                widgets._load_matchmove_helpers()
            except Exception as exc:
                self._set_timeline_matchmove_state([], None)
                widgets._show_matchmove_unavailable(self, exc)
                unavailable = menu.addAction("Matchmove unavailable")
                unavailable.setEnabled(False)
                return True

            matchmove_dir = self._resolved_timeline_matchmove_dir()
            if matchmove_dir is None:
                return False

            existing_projects = widgets.list_matchmove_projects(str(matchmove_dir))
            self._set_timeline_matchmove_state(existing_projects, matchmove_dir)

            matchmove_menu = menu.addMenu("Matchmove")
            for project_path in existing_projects:
                action = matchmove_menu.addAction(f"Open {project_path.name}")
                action.triggered.connect(
                    lambda checked=False, path=str(project_path): self._open_timeline_matchmove_project(path)
                )

            return True
        except Exception as exc:
            self._set_timeline_matchmove_state([], None)
            QMessageBox.critical(
                self,
                "Timeline Assets Menu Error",
                f"Opening the Timeline Assets matchmove menu failed.\n\n{exc}",
            )
            return True

    def _on_timeline_assets_menu_about_to_show(self) -> None:
        try:
            self._populate_timeline_assets_menu(self._timeline_assets_menu)
        except Exception as exc:
            QMessageBox.critical(
                self,
                "Timeline Assets Menu Error",
                f"Opening the Timeline Assets matchmove menu failed.\n\n{exc}",
            )

    def _show_timeline_assets_matchmove_menu(self, global_pos) -> bool:
        """Show the Timeline Assets menu at an explicit position for compatibility."""
        menu = QMenu(self)
        shown = self._populate_timeline_assets_menu(menu)
        if shown:
            menu.exec(global_pos)
        return shown

    def _create_job_matchmove_project(
        self,
        candidates: list[TimelineMatchmoveCandidate] | None = None,
    ) -> None:
        job_data = self._active_job_data()
        if not isinstance(job_data, dict):
            return

        if not filesIO.job_paths_available(self, job_data.get("timelines", [])):
            return
        job_id = job_data.get("id")
        try:
            job_id_int = int(job_id)
        except (TypeError, ValueError):
            return

        matchmove_dir = self._resolved_job_matchmove_dir()
        if matchmove_dir is None:
            QMessageBox.warning(
                self,
                "Create Matchmove",
                "No job matchmove folder could be resolved from the current selection.",
            )
            return

        if candidates is None:
            try:
                candidates = self._discover_job_matchmove_candidates(job_data)
            except Exception as exc:
                widgets._show_matchmove_unavailable(self, exc)
                return

        if not candidates:
            QMessageBox.information(
                self,
                "Create Matchmove",
                "No valid EXR precomp folders were found for the active job.",
            )
            return

        dialog = TimelineMatchmoveDialog(
            timeline_title=str(job_data.get("title") or "Job"),
            scope_label="Job",
            candidates=list(candidates),
            matchmove_dir=str(matchmove_dir),
            parent=self,
        )
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return

        request = dialog.built_request
        if request is None:
            return

        log_lines: list[str] = []
        result = None
        try:
            prepare_project_directory(Path(request.matchmove_dir))
            prepare_project_directory(Path(request.project_dir))
            prepare_project_directory(Path(request.export_dir))
            result = widgets.run_headless_3de(request, log_lines.append)
        except Exception as exc:
            detail = str(exc)
            if log_lines:
                detail = f"{detail}\n\n" + "\n".join(log_lines[-20:])
            QMessageBox.critical(self, "Create Matchmove", detail)
            return
        finally:
            if result is not None:
                widgets.cleanup_headless_artifacts(result)

        open_warning = None
        try:
            widgets.open_3de_project(request.project_path)
        except Exception as exc:
            open_warning = str(exc)

        patch_warning = None
        job_payload = None
        api = getattr(getattr(self, "_worker", None), "api", None)
        if api is None:
            api = http_help.DjangoAPI()
        try:
            job_payload = api.update_job(
                job_id_int,
                matchmove_path=request.matchmove_dir,
            )
        except Exception as exc:
            patch_warning = str(exc)
            job_payload = {"id": job_id_int, "matchmove_path": request.matchmove_dir}

        if not job_payload:
            job_payload = {"id": job_id_int, "matchmove_path": request.matchmove_dir}

        self._apply_job_payload(job_payload)
        updater = getattr(self, "_update_assets_action_buttons", None)
        if callable(updater):
            updater()

        message_lines = [
            f"Created 3DE project: {Path(request.project_path).name}",
            f"Matchmove folder: {request.matchmove_dir}",
        ]
        if open_warning:
            message_lines.append(f"Created project, but opening it in 3DE failed: {open_warning}")
        if patch_warning:
            message_lines.append(
                f"Created project, but saving matchmove_path to ShotBox failed: {patch_warning}"
            )
        QMessageBox.information(self, "Create Matchmove", "\n\n".join(message_lines))

    def _set_assets_button_state(
        self,
        button_name: str,
        folder_label: str,
        folder_path: Path | None,
        *,
        loading: bool = False,
    ) -> None:
        button = getattr(self, button_name, None)
        if button is None:
            return
        if loading:
            button.setEnabled(False)
            button.setProperty("folder_path", "")
            button.setToolTip(f"Loading {folder_label.lower()}...")
            return
        if folder_path is None:
            button.setEnabled(False)
            button.setProperty("folder_path", "")
            button.setToolTip(
                f"No {folder_label.lower()} folder could be resolved from the current selection."
            )
            return
        button.setEnabled(True)
        button.setProperty("folder_path", str(folder_path))
        button.setToolTip(f"Open {folder_label.lower()}\n{folder_path}")

    def _update_assets_action_buttons(self, *, loading: bool = False) -> None:
        if loading:
            self.btn_open_timeline_assets.hide()
            self._set_assets_button_state(
                "btn_open_timeline_assets", "Timeline Assets", None, loading=True
            )
            self._set_assets_button_state(
                "btn_open_job_assets", "Job Assets", None, loading=True
            )
            self._set_timeline_matchmove_state([], None)
            self._set_job_matchmove_state([], None)
            cg_asset_actions.refresh_buttons(self, loading=True)
            return

        legacy_assets = self._legacy_timeline_assets_dir()
        self.btn_open_timeline_assets.setVisible(legacy_assets is not None)
        self._set_assets_button_state(
            "btn_open_timeline_assets",
            "Timeline Assets",
            legacy_assets,
        )
        self._set_assets_button_state(
            "btn_open_job_assets",
            "Job Assets",
            self._resolve_job_assets_dir() or self._resolved_job_matchmove_dir(),
        )
        self._refresh_timeline_matchmove_state()
        self._refresh_job_matchmove_state()
        cg_asset_actions.refresh_buttons(self)

    def _open_assets_directory(self, folder_path: Path | None, folder_label: str) -> None:
        if folder_path is None:
            QMessageBox.information(
                self,
                folder_label,
                f"No {folder_label.lower()} folder could be resolved from the current selection.",
            )
            return
        try:
            prepare_project_directory(folder_path, folder_path.parent)
        except OSError as exc:
            QMessageBox.warning(
                self,
                folder_label,
                f"Could not prepare the folder.\n\n{folder_path}\n\n{exc}",
            )
            return
        try:
            self.filesIO.openFileLocation(str(folder_path))
        except Exception as exc:
            QMessageBox.warning(
                self,
                folder_label,
                f"Could not open the folder.\n\n{folder_path}\n\n{exc}",
            )

    def _on_open_timeline_assets_clicked(self) -> None:
        if not filesIO.job_path_available(self, self._first_shot_dir_for_timeline(self._active_timeline_data())):
            return
        directory = self._legacy_timeline_assets_dir()
        if directory is None:
            QMessageBox.information(self, "Timeline Assets", "The legacy timeline assets folder is unavailable.")
            return
        self._open_assets_directory(directory, "Timeline Assets")

    def _on_open_job_assets_clicked(self) -> None:
        directory = self._resolve_job_assets_dir()
        self._open_assets_directory(directory or self._resolved_job_matchmove_dir(), "Job Assets")

    def _iter_shot_cards(self):
        tabs = self.timelines_tabs
        for i in range(tabs.count()):
            timeline_widget = tabs.widget(i)
            if not timeline_widget or not hasattr(timeline_widget, "shots_layout"):
                continue
            layout = timeline_widget.shots_layout
            for j in range(layout.count()):
                item = layout.itemAt(j)
                card = item.widget() if item else None
                if isinstance(card, widgets.ShotCard):
                    yield card

    def _find_shot_card_by_id(self, shot_id: int):
        for card in self._iter_shot_cards():
            if getattr(card, "_shot_id", None) == shot_id:
                return card
        return None

    def _update_jobs_cache_lock_value(self, shot_id: int, nuke_in_use):
        for job_data in self._jobs_by_id.values():
            timelines = job_data.get("timelines", []) if isinstance(job_data, dict) else []
            for timeline in timelines:
                for shot in timeline.get("shots", []):
                    if shot.get("id") == shot_id:
                        shot["nuke_in_use"] = nuke_in_use
                        return

    def _apply_shot_lock_value(self, shot_id: int, nuke_in_use):
        self._update_jobs_cache_lock_value(shot_id, nuke_in_use)
        card = self._find_shot_card_by_id(shot_id)
        if card:
            card.data["nuke_in_use"] = nuke_in_use
            card.refresh_lock_state_from_data()

    def _apply_shot_lock_payload(self, shot_payload: dict):
        if not isinstance(shot_payload, dict):
            return
        shot_id = shot_payload.get("id")
        if shot_id is None:
            return
        self._apply_shot_lock_value(int(shot_id), shot_payload.get("nuke_in_use"))

    def _warn_lock_conflict(self, shot_title: str, lock_status: dict | None, detail: str | None):
        owner = display_owner_name((lock_status or {}).get("owner"))
        msg = detail or "This Nuke script is currently locked by another system."
        QMessageBox.warning(
            self,
            "Nuke Lock Conflict",
            f"{msg}\n\nShot: {shot_title}\nLocked by: {owner}",
        )

    def set_time_reporting_context(self, server_url, artist_id):
        """Bind desktop provenance; call at startup and on server/artist changes.

        This never configures reporting or changes API/ordinary launch behavior.
        Existing API clients must actually fetch from this origin before their
        snapshots can be used. An account switch invalidates in-flight results
        and pending handoffs, including an A -> B -> A round trip.
        """
        context = _nuke_time_identity(server_url, artist_id)
        previous, generation = getattr(self, '_time_reporting_binding', (None, 0))
        if context != previous:
            generation += 1
            self._jobs_source_context = None
            self._jobs_source_generation = None
        binding = (context, generation)
        self._time_reporting_binding = binding
        self._worker._time_reporting_binding = binding

    def _handle_nuke_open_request(self, shot_card: widgets.ShotCard, nk_path: str):
        self._open_shot_script(shot_card.data or {}, shot_card.filesIO, nk_path)

    def open_board_nuke(self, shot_id, title, nk_path):
        from filesIO import Folders
        self._open_shot_script(dict(id=shot_id, title=title), Folders(), nk_path)

    def _open_shot_script(self, shot_data, files_io, nk_path):
        shot_id = shot_data.get("id")
        shot_title = shot_data.get("title", "Unknown Shot")
        if shot_id is None or not nk_path or int(shot_id) in self._pending_nuke_opens:
            return

        from copy import deepcopy
        binding = getattr(self, '_time_reporting_binding', (None, 0))
        time_context, time_generation = binding
        time_jobs = []
        try:
            source = _nuke_time_identity(
                getattr(self._lock_read_api, 'base_url', None), time_context[2]) if time_context else None
            if (time_context != source or time_context != getattr(self, '_jobs_source_context', None)
                    or time_generation != getattr(self, '_jobs_source_generation', None)):
                time_context = None
            if time_context:
                time_jobs = deepcopy(list(getattr(self, '_jobs_by_id', {}).values()))
        except Exception:
            time_context = None
        try:
            fresh_shot = self._lock_read_api.get_shot(int(shot_id))
        except Exception as exc:
            QMessageBox.warning(self, "Open Nuke", f"Could not refresh lock state.\n\n{exc}")
            return

        self._apply_shot_lock_payload(fresh_shot)
        lock_info = parse_lock_info(fresh_shot.get("nuke_in_use"))
        force_take = False
        system_id = self._lock_read_api.get_lock_owner_id()
        already_owned = bool(lock_info and lock_info.normalized_owner in self._lock_read_api.get_lock_owner_ids())
        if already_owned:
            # Renew the stored owner; changing it would conflict with the backend.
            system_id = lock_info.normalized_owner
        if lock_info:
            if already_owned:
                popup = QMessageBox(self)
                popup.setWindowTitle("Already Locked By You")
                popup.setIcon(QMessageBox.Icon.Warning)
                popup.setText(
                    f"This script is already locked by your machine.\n\n"
                    f"Shot: {shot_title}\n"
                    f"Script: {os.path.basename(nk_path)}\n\n"
                    f"Opening again can create duplicate Nuke sessions."
                )
                cancel_btn = popup.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
                continue_btn = popup.addButton("Open Anyway", QMessageBox.ButtonRole.AcceptRole)
                popup.setDefaultButton(cancel_btn)
                popup.exec()
                if popup.clickedButton() is not continue_btn:
                    return
            else:
                owner = lock_info.display_owner
                stale_note = "\nStatus: heartbeat stale." if lock_info.is_stale() else ""
                popup = QMessageBox(self)
                popup.setWindowTitle("Nuke Script In Use")
                popup.setIcon(QMessageBox.Icon.Warning)
                popup.setText(
                    f"This script is currently locked by another machine.\n\n"
                    f"Shot: {shot_title}\n"
                    f"Script: {os.path.basename(nk_path)}\n"
                    f"Locked by: {owner}{stale_note}"
                )
                cancel_btn = popup.addButton("Cancel", QMessageBox.ButtonRole.RejectRole)
                force_btn = popup.addButton("Force Take", QMessageBox.ButtonRole.AcceptRole)
                popup.setDefaultButton(cancel_btn)
                popup.exec()
                if popup.clickedButton() is not force_btn:
                    return
                force_take = True

        try:
            if (binding != getattr(self, '_time_reporting_binding', (None, 0))
                    or (time_context and _nuke_time_identity(
                        getattr(self._lock_read_api, 'base_url', None), time_context[2]) != time_context)):
                time_context = None
        except Exception:
            time_context = None
        self._pending_nuke_opens[int(shot_id)] = {
            "files_io": files_io, "shot_title": shot_title,
            "time_shot": deepcopy(fresh_shot),
            "time_context": time_context, "time_jobs": time_jobs, "time_generation": time_generation,
        }
        self.lock_claim_requested.emit({
            "shot_id": int(shot_id), "script_path": str(nk_path),
            "base_path": fresh_shot.get("base_path") or shot_data.get("base_path"),
            "owner_id": system_id, "force": force_take, "already_owned": already_owned,
        })

    @pyqtSlot(dict)
    def _on_nuke_lock_claimed(self, request):
        shot_id = request["shot_id"]
        pending = self._pending_nuke_opens.pop(shot_id, None)
        if pending is None or self._shutting_down:
            return
        result = request["result"]
        if not result.get("ok"):
            if result.get("conflict"):
                self._warn_lock_conflict(
                    pending["shot_title"], result.get("lock_status"), result.get("detail"),
                )
            else:
                QMessageBox.warning(self, "Open Nuke", result.get("detail") or "Could not claim Nuke lock.")
            return
        # Optional, offline identity handoff; never replace the OS file association.
        try:
            from plugins.nuke.nuke_time_calc.managed_setup import record_launch_context
            current, generation = getattr(self, '_time_reporting_binding', (None, 0))
            context = pending.get('time_context')
            if (context is not None and context == current
                    and pending.get('time_generation') == generation):
                record_launch_context(
                    pending.get('time_jobs', ()), pending.get('time_shot'), request['script_path'],
                    source_server=context[0] + '://' + context[1], source_artist_id=context[2],
                )
        except Exception:
            # Context failure must not change existing lock/launch behaviour or leak config.
            import logging
            logging.getLogger(__name__).warning("Nuke time context handoff unavailable")
        try:
            launched = pending["files_io"].open_file(request["script_path"])
        except Exception as exc:
            self.lock_launch_finished.emit(shot_id, False)
            QMessageBox.warning(self, "Open Nuke", f"Failed to launch Nuke.\n\n{exc}")
        else:
            self.lock_launch_finished.emit(shot_id, launched is not False)

    def _ensure_denoise_controller(self):
        if getattr(self, "_denoise_controller", None) is None:
            from denoise_controller import DenoiseController
            self._denoise_controller = DenoiseController(self)
            self._denoise_controller.busy_changed.connect(self._on_denoise_busy_changed)
            self._denoise_controller.idle.connect(self._request_api_refresh)
        return self._denoise_controller

    def _on_denoise_busy_changed(self, busy):
        self.btn_denoise.setEnabled(not busy and sys.platform in ("linux", "win32"))
        self.set_auto_refresh_paused(busy, reason="denoise")

    def _handle_denoise_request(self, shot_card: widgets.ShotCard, clip_path):
        if getattr(self, "_shutting_down", False):
            return
        controller = getattr(self, "_denoise_controller", None)
        if controller and controller.busy:
            return
        if sys.platform not in ("linux", "win32"):
            QMessageBox.warning(self, "Denoise", "Background denoise supports Windows and Linux.")
            return
        if not str(clip_path or "").strip():
            QMessageBox.information(self, "Denoise", "Select an original clip to denoise.")
            return
        job = {"timelines": [{"shots": [dict(shot_card.data or {})]}]}
        if not filesIO.job_paths_available(self, job["timelines"]):
            return
        tasks, skipped = self._collect_denoise_tasks(job, filesIO.Folders(), source_path=clip_path)
        self._start_template_denoise(tasks, skipped)

    def _collect_denoise_tasks(self, active_job, files_io, *, source_path=None):
        from denoise_template import collect_tasks
        return collect_tasks(active_job, files_io, source_path=source_path)

    def _start_template_denoise(self, tasks, skipped, *, timeline_name=None):
        from denoise_controller import choose_batch_shots, choose_output_mode
        if not tasks:
            QMessageBox.information(self, "Denoise", f"No source media found.\n\nSkipped: {skipped}")
            return
        if timeline_name is not None:
            tasks = choose_batch_shots(self, tasks, timeline_name=timeline_name)
            if not tasks:
                return
        mode = choose_output_mode(self, len(tasks), skipped, timeline_name=timeline_name, include_destination=True)
        if mode is None:
            return
        import uuid
        deadline = mode.get("deadline") if isinstance(mode, dict) else None
        batch_name = f"Shotbox Denoise — {timeline_name or 'Selected clips'} — {uuid.uuid4().hex[:8]}"
        for task in tasks:
            task["media"]["mode"] = mode["mode"] if isinstance(mode, dict) else mode
            if timeline_name is not None:
                task["media"]["use_project_range"] = True
            if deadline:
                task["media"]["deadline"] = {**deadline, "batch_name": batch_name}
        self._ensure_denoise_controller().start_batch(tasks, skipped=skipped)

    def _on_denoise_all_clicked(self):
        if getattr(self, "_shutting_down", False):
            return
        controller = getattr(self, "_denoise_controller", None)
        if controller and controller.busy:
            if controller.dialog:
                controller.dialog.show()
                controller.dialog.raise_()
            return
        if sys.platform not in ("linux", "win32"):
            QMessageBox.warning(self, "Denoise", "Background denoise supports Windows and Linux.")
            return
        timeline = self._active_timeline_data()
        if not timeline:
            QMessageBox.information(self, "Denoise", "No timeline selected.")
            return
        if not filesIO.job_paths_available(self, [timeline]):
            return
        tasks, skipped = self._collect_denoise_tasks({"timelines": [timeline]}, filesIO.Folders())
        self._start_template_denoise(tasks, skipped, timeline_name=timeline.get("title") or "Untitled timeline")

    def _populate_filter_dropdowns(self):
        """Populate artist and status filter dropdowns."""
        # Only populate once
        if self._dropdowns_populated:
            return
        
        # Populate artist dropdown
        self.comboBox_sort_artist.blockSignals(True)
        self.comboBox_sort_artist.clear()
        self.comboBox_sort_artist.addItem("All Artists", None)
        
        # Get unique artists from API
        for user in getattr(self, "_users", []):
            user_id = user.get("id")
            username = user.get("username", f"User {user_id}")
            self.comboBox_sort_artist.addItem(username, user_id)
        
        self.comboBox_sort_artist.blockSignals(False)
        self.comboBox_sort_artist.updateGeometry()
        
        # Populate status dropdown (multi-select with checkboxes)
        self._setup_status_filter_dropdown()
        self._apply_saved_filter_state_to_controls()
        
        self._dropdowns_populated = True

    @pyqtSlot(list)
    def _on_users_data(self, users: list) -> None:
        if self._shutting_down:
            return
        self._users = users
        if not self._dropdowns_populated:
            return
        combo = self.comboBox_sort_artist
        selected = combo.currentData()
        if selected is None:
            selected = self._saved_filter_state.get("artist_id")
        combo.blockSignals(True)
        combo.clear()
        combo.addItem("All Artists", None)
        for user in users:
            combo.addItem(user.get("username") or f"User {user.get('id')}", user.get("id"))
        combo.setCurrentIndex(max(0, combo.findData(selected)))
        combo.blockSignals(False)
        combo.updateGeometry()
        for card in self._iter_shot_cards():
            card._sync_task_widgets_from_data()
        if not self._is_chunked_loading:
            self._apply_filters(force=True)

    def _setup_status_filter_dropdown(self) -> None:
        if hasattr(self, "_status_filter_ready") and self._status_filter_ready:
            return
        self._status_filter_ready = True

        self._status_filter_values = set()
        self._status_filter_items = {}
        self._status_filter_blocked = False
        self._status_label_map = {value: label for value, label in http_help.TASK_STATUS_CHOICES}

        model = QStandardItemModel(self.comboBox_sort_status)

        all_item = QStandardItem("All")
        all_item.setData("all", Qt.ItemDataRole.UserRole)
        all_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        model.appendRow(all_item)

        none_item = QStandardItem("None")
        none_item.setData("none", Qt.ItemDataRole.UserRole)
        none_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
        model.appendRow(none_item)

        for value, label in http_help.TASK_STATUS_CHOICES:
            item = QStandardItem(label)
            item.setData(value, Qt.ItemDataRole.UserRole)
            item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            item.setCheckState(Qt.CheckState.Unchecked)
            model.appendRow(item)
            self._status_filter_items[value] = item

        self.comboBox_sort_status.setModel(model)
        self._status_popup_viewport = self.comboBox_sort_status.view().viewport()
        self._status_popup_viewport.installEventFilter(self)
        self.comboBox_sort_status.setEditable(True)
        if self.comboBox_sort_status.lineEdit():
            self.comboBox_sort_status.lineEdit().setReadOnly(True)
            self.comboBox_sort_status.lineEdit().setPlaceholderText("Any Status")
            self.comboBox_sort_status.lineEdit().setFont(self.comboBox_sort_status.font())

        self.comboBox_sort_status.view().pressed.connect(self._on_status_popup_pressed)
        self.comboBox_sort_status.activated.connect(self._on_status_combo_activated)
        model.itemChanged.connect(self._on_status_item_changed)
        self._update_status_filter_label()

    def _on_status_popup_pressed(self, index) -> None:
        if not hasattr(self, "_status_filter_ready") or not self._status_filter_ready:
            return
        if not index.isValid():
            return
        model = self.comboBox_sort_status.model()
        if not model:
            return
        item = model.itemFromIndex(index)
        if not item:
            return
        if not item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            return
        next_state = (
            Qt.CheckState.Unchecked
            if item.checkState() == Qt.CheckState.Checked
            else Qt.CheckState.Checked
        )
        item.setCheckState(next_state)

    def _on_status_combo_index_changed(self, index: int) -> None:
        if hasattr(self, "_status_filter_ready") and self._status_filter_ready:
            self._update_status_filter_label()
            return
        self._apply_filters()

    def _on_status_combo_activated(self, index: int) -> None:
        if not hasattr(self, "_status_filter_ready") or not self._status_filter_ready:
            return
        model = self.comboBox_sort_status.model()
        if not model:
            return
        item = model.item(index)
        if not item:
            return
        if item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            return
        action = item.data(Qt.ItemDataRole.UserRole)
        if action == "all":
            self._set_all_status_filters(True)
        elif action == "none":
            self._set_all_status_filters(False)

    def _set_all_status_filters(self, checked: bool) -> None:
        if not hasattr(self, "_status_filter_items"):
            return
        self._status_filter_blocked = True
        for value, item in self._status_filter_items.items():
            item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self._status_filter_blocked = False
        if checked:
            self._status_filter_values = set(self._status_filter_items.keys())
        else:
            self._status_filter_values = set()
        self._update_status_filter_label()
        self._apply_filters()

    def _on_status_item_changed(self, item: QStandardItem) -> None:
        if not hasattr(self, "_status_filter_ready") or not self._status_filter_ready:
            return
        if self._status_filter_blocked:
            return
        if not item.flags() & Qt.ItemFlag.ItemIsUserCheckable:
            return
        value = item.data(Qt.ItemDataRole.UserRole)
        if item.checkState() == Qt.CheckState.Checked:
            self._status_filter_values.add(value)
        else:
            self._status_filter_values.discard(value)
        self._update_status_filter_label()
        self._apply_filters()

    def _update_status_filter_label(self) -> None:
        if not hasattr(self, "_status_filter_items"):
            return
        selected = sorted(self._status_filter_values)
        total = len(self._status_filter_items)
        selected_count = len(selected)
        if selected_count == 0:
            text = "Any Status"
        elif selected_count == total:
            text = "All Statuses"
        elif selected_count <= 2:
            labels = [self._status_label_map.get(v, str(v)) for v in selected]
            text = ", ".join(labels)
        else:
            text = f"{selected_count} Statuses"
        if self.comboBox_sort_status.isEditable():
            self.comboBox_sort_status.setEditText(text)
            if self.comboBox_sort_status.lineEdit():
                self.comboBox_sort_status.lineEdit().setCursorPosition(0)

    def _on_sort_changed(self, index: int) -> None:
        if hasattr(self, "_last_filter_sig"):
            del self._last_filter_sig
        self._apply_filters(force=True)

    def _filters_enabled(self) -> bool:
        checkbox = getattr(self, "checkBox_enable_filters", None)
        if checkbox is None:
            return True
        return bool(checkbox.isChecked())

    def _set_filter_controls_enabled(self, enabled: bool) -> None:
        for name in (
            "checkBox_show_to_conform",
            "checkBox_hidden_shot",
            "checkBox_hidden_tasks",
            "comboBox_sort",
            "comboBox_sort_artist",
            "comboBox_sort_status",
            "Search_bar",
        ):
            widget = getattr(self, name, None)
            if widget is not None:
                widget.setEnabled(enabled)

    def _set_all_task_widgets_visible(self) -> None:
        tabs = getattr(self, "timelines_tabs", None)
        if tabs is None:
            return
        for i in range(tabs.count()):
            timeline_widget = tabs.widget(i)
            if not timeline_widget or not hasattr(timeline_widget, "shots_layout"):
                continue
            shots_layout = timeline_widget.shots_layout
            for j in range(shots_layout.count()):
                item = shots_layout.itemAt(j)
                shot_card = item.widget() if item else None
                if not shot_card or not hasattr(shot_card, "frame_tasks"):
                    continue
                layout = shot_card.frame_tasks.layout()
                if layout is None:
                    continue
                for k in range(layout.count()):
                    task_item = layout.itemAt(k)
                    task_widget = task_item.widget() if task_item else None
                    if isinstance(task_widget, widgets.TaskWidget) and not task_widget.isVisible():
                        task_widget.setVisible(True)

    def _restore_timeline_api_order(self, timeline_widget: QWidget) -> None:
        if not timeline_widget or not hasattr(timeline_widget, "shots_layout"):
            return
        timeline_data = getattr(timeline_widget, "_last_timeline", {}) or {}
        desired_names = []
        for shot in timeline_data.get("shots", []) or []:
            shot_id = shot.get("id")
            if shot_id is None:
                continue
            desired_names.append(f"shot-{shot_id}")
        if desired_names:
            widgets._ensure_order(timeline_widget.shots_layout, desired_names)

    def _on_enable_filters_changed(self, state) -> None:
        enabled = self._filters_enabled()
        self._set_filter_controls_enabled(enabled)
        if not enabled:
            self._search_timer.stop()
            self._toggle_hidden_timer.stop()
            self._pending_filter_apply = False
            self._set_all_task_widgets_visible()
        if hasattr(self, "_last_filter_sig"):
            del self._last_filter_sig
        self._apply_filters(force=True)

    def _current_sort_mode(self) -> str:
        sort_combo = getattr(self, "comboBox_sort", None)
        if sort_combo is not None:
            mode = sort_combo.currentData()
            if mode in ("title_asc", "title_desc", "task_count_desc", "task_count_asc"):
                return mode
        return "title_asc"

    def _count_sortable_tasks(self, shot_data: dict, hide_hidden_tasks: bool) -> int:
        tasks = shot_data.get("tasks", []) or []
        if not hide_hidden_tasks:
            return len(tasks)
        return sum(1 for task in tasks if not task.get("hidden", False))

    def _sort_shot_entries(self, shot_entries: list[dict]) -> list[dict]:
        if len(shot_entries) <= 1:
            return list(shot_entries)
        if not self._filters_enabled():
            return list(shot_entries)

        sorted_entries = list(shot_entries)
        sort_mode = self._current_sort_mode()

        sorted_entries.sort(key=lambda entry: entry["shot_id"])
        sorted_entries.sort(key=lambda entry: entry["title"])

        if sort_mode == "title_desc":
            sorted_entries.sort(key=lambda entry: entry["title"], reverse=True)
        elif sort_mode == "task_count_desc":
            sorted_entries.sort(key=lambda entry: entry["task_count"], reverse=True)
        elif sort_mode == "task_count_asc":
            sorted_entries.sort(key=lambda entry: entry["task_count"])

        return sorted_entries

    def _desired_shot_order_names(self, shots: list[dict], hide_hidden_tasks: bool) -> list[str]:
        shot_entries = []
        for shot in shots or []:
            shot_id = shot.get("id")
            if shot_id is None:
                continue
            try:
                shot_id_value = int(shot_id)
            except (TypeError, ValueError):
                shot_id_value = 0
            shot_entries.append(
                {
                    "name": f"shot-{shot_id}",
                    "shot": shot,
                    "title": str(shot.get("title", "") or "").lower(),
                    "shot_id": shot_id_value,
                    "task_count": self._count_sortable_tasks(shot, hide_hidden_tasks),
                }
            )
        return [entry["name"] for entry in self._sort_shot_entries(shot_entries) if entry["name"]]

    def _apply_sort_to_timeline(self, timeline_widget: QWidget, hide_hidden_tasks: bool) -> None:
        if not timeline_widget or not hasattr(timeline_widget, "shots_layout"):
            return

        shots_layout = timeline_widget.shots_layout
        shot_entries = []

        for i in range(shots_layout.count()):
            item = shots_layout.itemAt(i)
            if not item:
                continue
            shot_card = item.widget()
            if not shot_card or not hasattr(shot_card, "data"):
                continue

            data = shot_card.data or {}
            title = str(data.get("title", "") or "")
            shot_id = data.get("id")
            try:
                shot_id_value = int(shot_id)
            except (TypeError, ValueError):
                shot_id_value = 0

            shot_entries.append(
                {
                    "name": shot_card.objectName(),
                    "title": title.lower(),
                    "shot_id": shot_id_value,
                    "task_count": self._count_sortable_tasks(data, hide_hidden_tasks),
                }
            )

        desired_names = [entry["name"] for entry in self._sort_shot_entries(shot_entries) if entry["name"]]
        if desired_names:
            widgets._ensure_order(shots_layout, desired_names)
    
    def _on_search_changed(self, text):
        """Restart search timer when user types."""
        self._search_timer.stop()
        self._search_timer.start()
    
    def _on_timeline_tab_changed(self, index):
        """Update the results count when user switches timeline tabs."""
        # Clear the filter signature to force re-count for the new tab
        if hasattr(self, '_last_filter_sig'):
            del self._last_filter_sig
        # Reapply filters to update the count for current timeline
        self._apply_filters()
        updater = getattr(self, "_update_assets_action_buttons", None)
        if callable(updater):
            updater()
        self.active_timeline_changed.emit(index)
        
        # Save session state when timeline tab changes (but not during initial load)
        if not self._initial_load and self._session_restored:
            self._save_session_state()
    
    def _apply_filters(self, force=False):
        """Apply all filter criteria to shots. This is the single source of truth for shot visibility.
        
        Args:
            force: If True, apply filters even while scrolling
        """
        # Defer filter application while user is scrolling (unless forced)
        if not force and self._is_scrolling:
            self._pending_filter_apply = True
            return
        if force and hasattr(self, "_last_filter_sig"):
            delattr(self, "_last_filter_sig")

        tabs = self.timelines_tabs
        current_tab_index = tabs.currentIndex()
        filters_enabled = self._filters_enabled()
        search_text = self.Search_bar.text().strip().lower()
        artist_filter = self.comboBox_sort_artist.currentData()
        status_filter_values = set(getattr(self, "_status_filter_values", set()))
        show_to_conform = bool(getattr(self, "show_to_conform", False))
        hide_hidden_tasks = not self.show_hidden_tasks
        self._persist_filter_state()

        render_state = self._current_task_render_state(
            filters_enabled=filters_enabled,
            search_text=search_text,
            artist_filter=artist_filter,
            status_filter_values=status_filter_values,
            hide_hidden_tasks=hide_hidden_tasks,
        )
        if not self._filters_enabled():
            filter_sig = ("filters_disabled", current_tab_index)
            if hasattr(self, "_last_filter_sig") and self._last_filter_sig == filter_sig:
                return
            self._last_filter_sig = filter_sig
            self._reset_task_materialize_queue()

            current_timeline_visible_count = 0
            for i in range(tabs.count()):
                timeline_widget = tabs.widget(i)
                if not timeline_widget or not hasattr(timeline_widget, "shots_layout"):
                    continue

                is_current_timeline = i == current_tab_index
                shots_layout = timeline_widget.shots_layout
                timeline_shot_count = 0

                for j in range(shots_layout.count()):
                    item = shots_layout.itemAt(j)
                    if not item:
                        continue
                    shot_card = item.widget()
                    if not shot_card or not hasattr(shot_card, "data"):
                        continue
                    timeline_shot_count += 1
                    if not shot_card.isVisible():
                        shot_card.setVisible(True)
                    if hasattr(shot_card, "set_task_render_state"):
                        shot_card.set_task_render_state(render_state)
                    visible_task_ids = self._visible_task_ids_for_shot(
                        shot_card.data or {},
                        filters_enabled=False,
                    )
                    pending_task_ids = shot_card.set_visible_task_ids(visible_task_ids)
                    if is_current_timeline:
                        self._enqueue_task_materialization(shot_card, pending_task_ids)

                self._restore_timeline_api_order(timeline_widget)
                if is_current_timeline:
                    current_timeline_visible_count = timeline_shot_count

            if hasattr(self, "Label_results"):
                self.Label_results.setText(f"{current_timeline_visible_count} results")
            self._prepare_task_loading_progress(current_tab_index)
            self._process_task_materialize_queue(self._task_materialize_batch_size)
            reset_poll_targets = getattr(self, "_reset_shot_file_poll_targets", None)
            if callable(reset_poll_targets):
                reset_poll_targets()
            poll_batch = getattr(self, "_poll_visible_shot_card_file_state_batch", None)
            if callable(poll_batch):
                poll_batch()
            return

        # Build a signature of current filter state to avoid redundant work
        # Include current tab index so results update when switching timelines
        filter_sig = (
            search_text,
            self._current_sort_mode(),
            artist_filter,
            tuple(sorted(status_filter_values)),
            self.show_hidden_shots,
            self.show_hidden_tasks,
            show_to_conform,
            current_tab_index,
        )
        if hasattr(self, '_last_filter_sig') and self._last_filter_sig == filter_sig:
            # Filters haven't changed, skip the expensive iteration
            return
        self._last_filter_sig = filter_sig
        self._reset_task_materialize_queue()
        
        current_timeline_visible_count = 0
        
        # Pre-compute whether we have any active filters for early exit optimization
        has_search = bool(search_text)
        has_artist = artist_filter is not None
        has_status = bool(status_filter_values)
        has_task_filters = has_artist or has_status
        hide_hidden_shots = (not self.show_hidden_shots) and (not show_to_conform)
        
        for i in range(tabs.count()):
            timeline_widget = tabs.widget(i)
            if not timeline_widget or not hasattr(timeline_widget, 'shots_layout'):
                continue
            
            is_current_timeline = (i == current_tab_index)
            shots_layout = timeline_widget.shots_layout
            
            for j in range(shots_layout.count()):
                item = shots_layout.itemAt(j)
                if not item:
                    continue
                shot_card = item.widget()
                if not shot_card or not hasattr(shot_card, 'data'):
                    continue
                
                # Start assuming visible, then check each filter
                visible = True
                data = shot_card.data or {}
                if hasattr(shot_card, "set_task_render_state"):
                    shot_card.set_task_render_state(render_state)
                is_shot_hidden = bool(data.get("hidden", False))
                visible_task_ids = []

                if hide_hidden_shots and is_shot_hidden:
                    shot_card.set_visible_task_ids([])
                    setattr(shot_card, "_pending_task_materialize_ids", [])
                    if not shot_card.isHidden():
                        shot_card.setVisible(False)
                    continue

                if show_to_conform:
                    visible_task_ids = self._visible_task_ids_for_shot(
                        data,
                        hide_hidden_tasks=hide_hidden_tasks,
                        filters_enabled=True,
                    )
                    pending_task_ids = shot_card.set_visible_task_ids(visible_task_ids)
                    setattr(shot_card, "_pending_task_materialize_ids", pending_task_ids)
                    visible = self._shot_needs_conform(shot_card, data)
                else:
                    visible_task_count = self._apply_task_visibility(
                        shot_card,
                        hide_hidden_tasks,
                        search_text=search_text,
                        artist_filter=artist_filter,
                        status_filter_values=status_filter_values,
                    )
                    visible_task_ids = getattr(shot_card, "_visible_task_ids", [])
                    # A search can match the shot itself or an eligible task.
                    if has_search and not visible_task_count and not self._shot_matches_search(data, search_text):
                        visible = False
                    if has_task_filters and visible_task_count == 0:
                        visible = False
                
                # Only call setVisible if state actually changed
                if shot_card.isHidden() == visible:
                    shot_card.setVisible(visible)
                
                if visible:
                    # Only count for current timeline
                    if is_current_timeline:
                        current_timeline_visible_count += 1
                    pending_task_ids = getattr(shot_card, "_pending_task_materialize_ids", [])
                    if is_current_timeline:
                        self._enqueue_task_materialization(shot_card, pending_task_ids)
                else:
                    shot_card.set_visible_task_ids([])
                    setattr(shot_card, "_pending_task_materialize_ids", [])

            self._apply_sort_to_timeline(timeline_widget, hide_hidden_tasks)
        
        # Update results label - show current timeline count
        if hasattr(self, 'Label_results'):
            self.Label_results.setText(f"{current_timeline_visible_count} results")
        self._prepare_task_loading_progress(current_tab_index)
        self._process_task_materialize_queue(self._task_materialize_batch_size)
        reset_poll_targets = getattr(self, "_reset_shot_file_poll_targets", None)
        if callable(reset_poll_targets):
            reset_poll_targets()
        poll_batch = getattr(self, "_poll_visible_shot_card_file_state_batch", None)
        if callable(poll_batch):
            poll_batch()

    def _apply_task_visibility(
        self,
        shot_card: QWidget,
        hide_hidden: bool,
        search_text: str = "",
        artist_filter=None,
        status_filter_values=None,
    ) -> int:
        if not hasattr(shot_card, "data"):
            return 0
        visible_task_ids = self._visible_task_ids_for_shot(
            shot_card.data or {},
            search_text=search_text,
            artist_filter=artist_filter,
            status_filter_values=status_filter_values,
            hide_hidden_tasks=hide_hidden,
            filters_enabled=True,
        )
        if hasattr(shot_card, "set_visible_task_ids"):
            pending_ids = shot_card.set_visible_task_ids(visible_task_ids)
            setattr(shot_card, "_pending_task_materialize_ids", pending_ids)
        return len(visible_task_ids)

    def _shot_needs_conform(self, shot_card: QWidget, shot_data: dict) -> bool:
        if getattr(shot_card, "_paul_willis_mode", False):
            return shot_card._conform_button.property("conform_state") == "ready"
        latest_render = None
        if hasattr(shot_card, "btn_latest_render") and shot_card.btn_latest_render:
            latest_render = (
                shot_card.btn_latest_render.property("render_display")
                or shot_card.btn_latest_render.text()
            )
        if not latest_render or latest_render.strip() in ("No Render", "None"):
            return False

        last_conform = shot_data.get("last_conform")
        if not last_conform or str(last_conform).strip() in ("None", ""):
            return True

        if hasattr(shot_card, "_normalize_render_label"):
            normalize = shot_card._normalize_render_label
        else:
            normalize = self._normalize_render_label
        return normalize(latest_render) != normalize(str(last_conform))

    def _normalize_render_label(self, value: str) -> str:
        if not value:
            return ""
        text = value.strip()
        upper = text.upper()
        if upper.endswith("(MOV)") or upper.endswith("(EXR)"):
            text = text.rsplit("(", 1)[0].strip()
        parts = text.rsplit(" ", 1)
        if len(parts) == 2:
            tail = parts[1]
            if "-" in tail:
                left, right = tail.split("-", 1)
                if left.isdigit() and right.isdigit():
                    return parts[0].strip()
        return text
    
    def _get_searchable_text(self, shot_data: dict, tasks=None) -> str:
        """Build searchable text from shot data."""
        parts = []
        
        # Shot fields
        parts.append(shot_data.get("title", ""))
        parts.append(shot_data.get("notes", ""))
        
        # Task fields
        for task in (tasks if tasks is not None else shot_data.get("tasks", [])):
            parts.append(task.get("title", ""))
            parts.append(task.get("notes", ""))
        
        return " ".join(str(p) for p in parts if p)

    def _on_toggle_hidden(self, state):
        """Handle checkbox state change with debouncing."""
        if hasattr(self, "checkBox_hidden_shot") and self.checkBox_hidden_shot:
            self.show_hidden_shots = bool(self.checkBox_hidden_shot.isChecked())
        if hasattr(self, "checkBox_hidden_tasks") and self.checkBox_hidden_tasks:
            self.show_hidden_tasks = bool(self.checkBox_hidden_tasks.isChecked())
        # Stop any pending toggle
        self._toggle_hidden_timer.stop()
        # Start timer to execute actual toggle after 200ms
        self._toggle_hidden_timer.start()
    
    def _do_toggle_hidden(self):
        """Actually perform the toggle after debounce delay."""
        # Just apply filters - they handle hidden state
        self._apply_filters()

    def _on_toggle_to_conform(self, state):
        if hasattr(self, "checkBox_show_to_conform") and self.checkBox_show_to_conform:
            self.show_to_conform = bool(self.checkBox_show_to_conform.isChecked())
        else:
            self.show_to_conform = bool(state)
        self._apply_filters()



    def _on_preview_size_changed(self, text):
        width = self._preview_size_map.get(text, 240)
        thumbnails_enabled = text != "NoThumb"
        if hasattr(widgets, "set_global_thumbnail_mode"):
            widgets.set_global_thumbnail_mode(thumbnails_enabled, width)

        tabs = self.timelines_tabs
        for i in range(tabs.count()):
            container = tabs.widget(i)
            # find all ShotCard descendants in this tab
            for shot in container.findChildren(widgets.ShotCard):
                if hasattr(shot, "set_thumbnails_enabled"):
                    shot.set_thumbnails_enabled(thumbnails_enabled)
                if not thumbnails_enabled:
                    continue
                if hasattr(shot, "set_thumbnail_width"):
                    shot.set_thumbnail_width(width)

    def _apply_density_to_timeline(self, timeline_widget: QWidget):
        if not timeline_widget or not hasattr(timeline_widget, "shots_layout"):
            return
        layout = timeline_widget.shots_layout
        if self._card_spacing is not None:
            layout.setSpacing(max(0, int(self._card_spacing)))

        if self._compact_view_enabled or self._row_height is None:
            target_height = 0
        else:
            target_height = int(self._row_height)

        for i in range(layout.count()):
            item = layout.itemAt(i)
            if not item or not item.widget():
                continue
            card = item.widget()
            if not isinstance(card, widgets.ShotCard):
                continue
            if target_height > 0:
                card.setMinimumHeight(target_height)
            else:
                card.setMinimumHeight(0)

    def _available_shots_width(self) -> int:
        tabs = getattr(self, "timelines_tabs", None)
        if tabs is None:
            return self.width()
        current = tabs.currentWidget()
        if current and current.width() > 0:
            return current.width()
        if tabs.width() > 0:
            return tabs.width()
        return self.width()

    def _effective_shots_layout_mode(self, available_width: int | None = None) -> str:
        if getattr(self, "_paul_willis_mode", False):
            return "v02_grid"
        width = self._available_shots_width() if available_width is None else available_width
        return resolve_effective_shots_layout_mode(
            self._shots_layout_mode,
            self._compact_view_enabled,
            width,
            self._compact_auto_grid_breakpoint,
        )

    def _reapply_current_preview_size(self) -> None:
        preview_combo = getattr(self, "comboBox_preview_size", None)
        if preview_combo is None:
            return
        self._on_preview_size_changed(preview_combo.currentText())

    def _collect_preview_tasks(self, active_job, files_io, *, overwrite=False):
        from nuke_headless_tasks import preview_version_exists

        preview_tasks = []
        job_name = active_job.get("title", "Project")

        for timeline in active_job.get("timelines", []):
            for shot in timeline.get("shots", []):
                shot_id = shot.get("id")
                shot_name = shot.get("title", f"shot_{shot_id}")
                shot_dir = shot.get("base_path", "")
                original_clip = str(shot.get("original_clip") or "").strip()

                if not shot_dir:
                    continue

                local_shot_dir = files_io.convert_path(shot_dir)

                clip_paths = shot.get("original_clips") or [original_clip]
                clip_paths = list(dict.fromkeys(
                    str(path).strip() for path in clip_paths
                    if path and str(path).strip().lower() not in {"none", "—", "offline"}
                ))
                for plate_index, clip_path in enumerate(clip_paths, start=1):
                    plate_name = f"plate_{plate_index:02d}"
                    exists = preview_version_exists(local_shot_dir, shot_name, 1, plate_name=plate_name)
                    if not shot.get("original_clips"):
                        # Legacy single-plate previews had no plate suffix.
                        exists = exists or preview_version_exists(
                            local_shot_dir, shot_name, 1, include_plate_previews=False,
                        )
                    if overwrite or not exists:
                        preview_tasks.append({
                            "shot": shot,
                            "source_type": "original_clip",
                            "source_path": clip_path,
                            "plate_name": plate_name,
                            "version": 1,
                            "job_name": job_name,
                        })

                render_info = files_io.latest_render_info(shot_dir)
                if not render_info:
                    continue

                render_path = render_info.get("sequence_path") or render_info.get("render_path")
                render_version = render_info.get("version")
                if not render_path or render_version is None:
                    continue
                if not overwrite and preview_version_exists(
                    local_shot_dir, shot_name, int(render_version), include_plate_previews=False,
                ):
                    continue

                preview_tasks.append({
                    "shot": shot,
                    "source_type": "render",
                    "source_path": render_path,
                    "version": int(render_version),
                    "media_type": render_info.get("type"),
                    "job_name": job_name,
                })

        return preview_tasks

    def _on_paul_willis_mode_changed(self, checked: bool) -> None:
        self._paul_willis_mode = checked
        self._settings_manager.set("nukedash_paul_willis_mode", checked)
        self.checkBox_show_tasks.setEnabled(not checked)
        for index in range(self.timelines_tabs.count()):
            timeline = self.timelines_tabs.widget(index)
            timeline._paul_willis_mode = checked
            for card in self._iter_timeline_shot_cards(timeline):
                card.set_paul_willis_mode(checked)
        self._apply_compact_view_state()
        self._apply_filters(force=True)

    def _on_tasks_visibility_changed(self, checked: bool) -> None:
        self._tasks_visible = bool(checked)
        if self._settings_manager.get("nukedash_show_tasks", True) != self._tasks_visible:
            self._settings_manager.set("nukedash_show_tasks", self._tasks_visible, save=False)
            self._settings_manager.save()
        tabs = getattr(self, "timelines_tabs", None)
        if tabs is not None:
            for index in range(tabs.count()):
                timeline = tabs.widget(index)
                if hasattr(timeline, "set_tasks_visible"):
                    timeline.set_tasks_visible(self._tasks_visible)

    def _persist_compact_view_setting(self) -> None:
        if not hasattr(self, "_settings_manager") or not self._settings_manager:
            return
        current = bool(self._settings_manager.get("compact_view_enabled", False))
        if current == self._compact_view_enabled:
            return
        self._settings_manager.set("compact_view_enabled", self._compact_view_enabled, save=False)
        self._settings_manager.save()

    def _on_compact_view_changed(self, state):
        checkbox = getattr(self, "checkBox_compact_view", None)
        if checkbox is not None:
            self._compact_view_enabled = bool(checkbox.isChecked())
        else:
            self._compact_view_enabled = bool(state)
        self._persist_compact_view_setting()
        self._apply_compact_view_state()

    def _apply_compact_view_state(self) -> None:
        tabs = getattr(self, "timelines_tabs", None)
        if tabs is None:
            return

        effective_mode = self._effective_shots_layout_mode()
        for i in range(tabs.count()):
            widget = tabs.widget(i)
            if not widget:
                continue
            if hasattr(widget, "set_layout_mode"):
                widget.set_layout_mode(effective_mode, self._card_spacing)
            if hasattr(widget, "set_task_style"):
                widget.set_task_style(self._task_style)
            if hasattr(widget, "set_compact_mode"):
                widget.set_compact_mode(self._compact_view_enabled)
            if hasattr(widget, "set_tasks_visible"):
                widget.set_tasks_visible(getattr(self, "_tasks_visible", True))
            self._apply_density_to_timeline(widget)

        self._reapply_current_preview_size()

    def apply_ui_density_settings(self, preview_size=None, card_spacing=None, row_height=None):
        """Apply UI density settings (preview size, spacing, row height)."""
        if preview_size:
            if preview_size in self._preview_size_map:
                self.comboBox_preview_size.blockSignals(True)
                self.comboBox_preview_size.setCurrentText(preview_size)
                self.comboBox_preview_size.blockSignals(False)
                self._on_preview_size_changed(preview_size)

        if card_spacing is not None:
            self._card_spacing = card_spacing

        if row_height is not None:
            self._row_height = row_height

        tabs = self.timelines_tabs
        for i in range(tabs.count()):
            self._apply_density_to_timeline(tabs.widget(i))

        if self._compact_view_enabled:
            self._apply_compact_view_state()

    def set_quick_view_screen_percentage(self, percentage: int) -> None:
        controller = getattr(self, "_quick_view_controller", None)
        if controller is not None:
            controller.set_screen_percentage(percentage)

    def apply_task_style(self, style: str) -> None:
        self._task_style = _normalize_task_style(style)
        tabs = getattr(self, "timelines_tabs", None)
        if tabs is None:
            return
        for i in range(tabs.count()):
            widget = tabs.widget(i)
            if widget and hasattr(widget, "set_task_style"):
                widget.set_task_style(self._task_style)
        self._apply_filters(force=True)

    def apply_shots_layout_mode(self, mode: str):
        """Switch between list, legacy grid and v02 grid shot cards."""
        self._shots_layout_mode = widgets._normalize_layout_mode(mode)
        self._apply_compact_view_state()

    def resizeEvent(self, event):
        previous_mode = self._effective_shots_layout_mode()
        super().resizeEvent(event)
        if not self._compact_view_enabled:
            return
        current_mode = self._effective_shots_layout_mode()
        if current_mode != previous_mode:
            self._apply_compact_view_state()


    def refresh_clicked(self):
        self._start_load_timing("manual_refresh")
        parent_window = self.window()
        self._loading_dialog.show_loading(parent_window, "Refreshing...")
        self._request_api_refresh()

    def _on_update_all_thumbnails_clicked(self):
        if self._thumbnail_batch_worker is not None:
            return
        job = self._active_job_data()
        if not job:
            QMessageBox.information(self, "Update Thumbnails", "No job selected.")
            return
        if not filesIO.job_paths_available(self, job.get("timelines", [])):
            return
        try:
            import av
        except ImportError:
            QMessageBox.warning(self, "Update Thumbnails", "PyAV is required to capture preview or plate frames.")
            return
        shots = []
        seen = set()
        for timeline in job.get("timelines", []) or []:
            for shot in timeline.get("shots", []) or []:
                shot_id = shot.get("id")
                if shot_id and shot_id not in seen:
                    seen.add(shot_id)
                    shots.append(shot)
        if not shots:
            QMessageBox.information(self, "Update Thumbnails", "This job has no shots.")
            return
        progress = QProgressDialog("Updating thumbnails…", "Cancel", 0, len(shots), self)
        progress.setWindowTitle("Update Thumbnails")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        worker = BatchThumbnailWorker(shots, http_help.DjangoAPI(), filesIO.Folders())
        worker.signals.progress.connect(self._on_thumbnail_batch_progress)
        worker.signals.updated.connect(self._on_thumbnail_batch_updated)
        worker.signals.finished.connect(self._on_thumbnail_batch_finished)
        progress.canceled.connect(worker.cancel)
        self._thumbnail_batch_worker = worker
        self._thumbnail_batch_progress = progress
        self.btn_update_thumbnails.setEnabled(False)
        self.btn_make_previews.setEnabled(False)
        self.set_auto_refresh_paused(True, reason="thumbnails")
        progress.show()
        QThreadPool.globalInstance().start(worker)

    @pyqtSlot(int, str)
    def _on_thumbnail_batch_progress(self, completed: int, message: str) -> None:
        progress = self._thumbnail_batch_progress
        if progress is not None and not progress.wasCanceled():
            progress.setLabelText(message)
            progress.setValue(completed)

    @pyqtSlot(int, str, QImage)
    def _on_thumbnail_batch_updated(self, shot_id: int, thumbnail: str, image: QImage) -> None:
        for job in self._jobs_by_id.values():
            for timeline in job.get("timelines", []) or []:
                for shot in timeline.get("shots", []) or []:
                    if shot.get("id") == shot_id:
                        shot["thumbnail"] = thumbnail
        for index in range(self.timelines_tabs.count()):
            for card in self._iter_timeline_shot_cards(self.timelines_tabs.widget(index)):
                if card.data.get("id") == shot_id:
                    card.apply_thumbnail_update(thumbnail, image)

    @pyqtSlot(object)
    def _on_thumbnail_batch_finished(self, summary: dict) -> None:
        progress = self._thumbnail_batch_progress
        self._thumbnail_batch_progress = None
        self._thumbnail_batch_worker = None
        if progress is not None:
            progress.close()
            progress.deleteLater()
        self.btn_update_thumbnails.setEnabled(True)
        self.btn_make_previews.setEnabled(True)
        self.set_auto_refresh_paused(False, reason="thumbnails")
        title = "Cancelled." if summary["cancelled"] else "Done."
        message = (
            f"{title}\n\nUpdated: {summary['updated']}\nFailed: {summary['failed']}\n"
            f"Skipped (no preview or primary clip): {summary['skipped']}"
        )
        if summary["remaining"]:
            message += f"\nRemaining: {summary['remaining']}"
        if summary["errors"]:
            message += "\n\n" + "\n".join(summary["errors"][:5])
        QMessageBox.information(self, "Update Thumbnails", message)

    def _on_make_all_previews_clicked(self):
        """Generate previews for all shots that need them in the current job."""
        from PyQt6.QtWidgets import QMessageBox, QProgressDialog, QApplication
        from PyQt6.QtCore import Qt
        
        # Import the preview generator
        try:
            from nuke_headless_tasks import (
                PreviewGenerator,
                parse_preview_progress,
                preview_input_exists,
                resolve_preview_input_colourspace,
            )
        except ImportError:
            QMessageBox.warning(
                self, "Make All Previews",
                "nuke_headless_tasks module not found.\n\nEnsure it's in the application directory."
            )
            return

        settings = get_settings_manager()
        preview_quality = settings.get("preview_quality", "medium")
        overwrite_enabled = bool(settings.get("preview_overwrite", False))
        nuke_exe_path = settings.get("nuke_exe_path", "")
        
        # Check if we have an active job
        if self._active_job_id is None:
            QMessageBox.warning(self, "Make All Previews", "No job selected.")
            return
        
        # Get the active job data
        active_job = self._jobs_by_id.get(self._active_job_id)
        if not active_job:
            QMessageBox.warning(self, "Make All Previews", "Job data not found.")
            return
        
        if not filesIO.job_paths_available(self, active_job.get("timelines", [])):
            return
        # Create the preview generator and check Nuke availability
        generator = PreviewGenerator(
            nuke_path=nuke_exe_path or None,
            interactive_license=settings.get("preview_interactive_license", False),
        )
        if not generator.nuke_available:
            QMessageBox.warning(
                self, "Make All Previews",
                "Nuke executable not found.\n\nPlease ensure Nuke is installed."
            )
            return
        
        # Collect all shots that need previews
        files_io = filesIO.Folders()
        preview_tasks = self._collect_preview_tasks(active_job, files_io, overwrite=True)
        
        if not preview_tasks:
            QMessageBox.information(
                self, "Make All Previews",
                "No source clips or renders were found for this job."
            )
            return
        
        from preview_batch_ui import choose_preview_batch
        selection = choose_preview_batch(self, preview_tasks, overwrite=overwrite_enabled)
        if not selection:
            return
        preview_tasks = selection['tasks']
        overwrite_enabled = selection.get('overwrite', overwrite_enabled)
        if not preview_tasks:
            return
        if selection.get('deadline') is not None:
            from preview_deadline import submit_batch
            submit_batch(self, preview_tasks, generator, selection['deadline'], files_io,
                         quality=preview_quality, overwrite=overwrite_enabled)
            return

        # Create progress dialog
        _, batch_progress_maximum = _batch_preview_progress_value(
            0,
            len(preview_tasks),
        )
        progress = QProgressDialog(
            "Generating MP4 previews...",
            "Cancel",
            0,
            batch_progress_maximum,
            self,
        )
        progress.setWindowTitle("Make All Previews")
        progress.setWindowModality(Qt.WindowModality.WindowModal)
        progress.setMinimumDuration(0)
        progress.setAutoClose(False)
        progress.setAutoReset(False)
        progress.show()
        
        # Process each task
        api = http_help.DjangoAPI()
        completed = 0
        failed = 0
        skipped = 0
        
        cancelled = False
        self.set_auto_refresh_paused(True, reason="previews")
        try:
            generator.begin_preview_batch()
            for i, task in enumerate(preview_tasks):
                if progress.wasCanceled():
                    break
            
                shot = task["shot"]
                shot_id = shot.get("id")
                shot_name = shot.get("title", f"shot_{shot_id}")
                shot_dir = shot.get("base_path", "")
                source_path = task["source_path"]
                version = task["version"]
                job_name = task["job_name"]
                source_type = task["source_type"]
                plate_name = task.get("plate_name")
                media_type = task.get("media_type")
                preview_target_label = (
                    f"{shot_name} {plate_name} v{version:03d}"
                    if plate_name
                    else f"{shot_name} v{version:03d}"
                )
            
                # Update progress
                task_start_value, _ = _batch_preview_progress_value(
                    i,
                    len(preview_tasks),
                )
                progress.setValue(task_start_value)
                progress.setLabelText(
                    f"Creating MP4 {i + 1} of {len(preview_tasks)}: "
                    f"{preview_target_label}\n\n"
                    f"Completed: {completed} | Failed: {failed} | Skipped: {skipped}"
                )
                QApplication.processEvents()
            
                # Convert paths for local filesystem
                local_shot_dir = files_io.convert_path(shot_dir)
            
                # Build full source path
                local_source = files_io.convert_path(source_path)
            
                # Validate source exists
                if not preview_input_exists(local_source):
                    skipped += 1
                    print(f"[SKIP] {shot_name}: Source not found - {local_source}")
                    progress.setValue(
                        _batch_preview_progress_value(i + 1, len(preview_tasks))[0]
                    )
                    continue
            
                # Get shot metadata
                colourspace = resolve_preview_input_colourspace(
                    source_type=source_type,
                    media_type=media_type,
                    input_path=local_source,
                    requested_colourspace=shot.get("colourspace", "sRGB"),
                )
                fps = shot.get("fps", 25)
            
                # Check for cancelled
                def check_cancelled():
                    QApplication.processEvents()
                    return progress.wasCanceled()

                def on_output(line):
                    print(line)
                    frame_progress = parse_preview_progress(line)
                    if frame_progress is not None:
                        current_frame, total_frames = frame_progress
                        progress_value, progress_maximum = _batch_preview_progress_value(
                            i,
                            len(preview_tasks),
                            current_frame,
                            total_frames,
                        )
                        current_percentage = round(
                            (current_frame / total_frames) * 100
                        )
                        overall_percentage = round(
                            (progress_value / progress_maximum) * 100
                        )
                        progress.setValue(progress_value)
                        progress.setLabelText(
                            f"Creating MP4 {i + 1} of {len(preview_tasks)}: "
                            f"{preview_target_label}\n\n"
                            f"Overall {overall_percentage}% — current MP4 "
                            f"{current_percentage}% "
                            f"(frame {current_frame} of {total_frames})\n"
                            f"Completed: {completed} | Failed: {failed} | "
                            f"Skipped: {skipped}"
                        )
                    QApplication.processEvents()
            
                # Generate the preview (with overwrite)
                render_fn = generator.generate_preview_with_overwrite if overwrite_enabled else generator.generate_preview
                result = render_fn(
                    input_path=local_source,
                    shot_dir=local_shot_dir,
                    shot_name=shot_name,
                    project=job_name,
                    artist="ShotBox",
                    colourspace=colourspace,
                    fps=fps,
                    quality=preview_quality,
                    version=version,
                    plate_name=plate_name,
                    on_output=on_output,
                    check_cancelled=check_cancelled,
                )
            
                if progress.wasCanceled():
                    break

                progress.setValue(
                    _batch_preview_progress_value(i + 1, len(preview_tasks))[0]
                )
                QApplication.processEvents()
            
                if result.error == "FILE_EXISTS" and not overwrite_enabled:
                    skipped += 1
                    print(f"[SKIP] {shot_name}: Preview already exists")
                    continue

                if result.success:
                    completed += 1
                    # Update the shot's preview_video field in the database
                    try:
                        api.update_shot(shot_id, preview_video=result.relative_path)
                    except Exception as e:
                        print(f"[WARN] Could not update preview_video for {shot_name}: {e}")
                else:
                    failed += 1
                    print(f"[FAIL] {shot_name}: {result.error}")
                    if result.output_lines:
                        print("[NUKE OUTPUT]")
                        for line in result.output_lines[-20:]:
                            print(line)
        
            cancelled = progress.wasCanceled()
            if not cancelled:
                progress.setValue(batch_progress_maximum)
        finally:
            cancelled = cancelled or progress.wasCanceled()
            try:
                generator.end_preview_batch()
            finally:
                progress.close()
                self.set_auto_refresh_paused(False, reason="previews")

        # Show summary
        if cancelled:
            summary = f"Cancelled.\n\nCompleted: {completed}\nFailed: {failed}\nSkipped: {skipped}"
        else:
            summary = f"Done!\n\nCompleted: {completed}\nFailed: {failed}\nSkipped: {skipped}"
        if failed:
            summary += "\n\nSee console output for Nuke command details."
        
        QMessageBox.information(self, "Make All Previews", summary)
        
        # Refresh to show updated previews
        self._request_api_refresh()

    def _on_auto_refresh_changed(self, state):
        """Toggle API polling timer on/off based on checkbox state."""
        if state and not getattr(self, "_refresh_pause_reasons", set()) and not getattr(self, "_shutting_down", False):
            # Start polling timers
            self._timer.start()
        else:
            # Stop polling timers
            self._timer.stop()

    def set_auto_refresh_paused(self, paused: bool, *, reason: str = "manual") -> None:
        """Temporarily pause auto-refresh without changing user preference."""
        if not hasattr(self, "_refresh_pause_reasons"):
            self._refresh_pause_reasons = set()
        if paused:
            self._refresh_pause_reasons.add(reason)
        else:
            self._refresh_pause_reasons.discard(reason)
        if self._refresh_pause_reasons:
            if self._timer:
                self._timer.stop()
            return
        if self.checkBox_refresh.isChecked() and self._timer and not getattr(self, "_shutting_down", False):
            self._timer.start()

    def _request_api_refresh(self) -> None:
        if self._shutting_down or self._fetch_in_flight:
            return
        self._fetch_in_flight = True
        self.fetch_requested.emit()

    def shutdown(self) -> bool:
        denoise = getattr(self, "_denoise_controller", None)
        if denoise and not denoise.shutdown():
            return False
        self._shutting_down = True
        for timer in self.findChildren(QTimer):
            timer.stop()
        self._chunked_loader.stop()
        worker = getattr(self, "_thumbnail_batch_worker", None)
        if worker is not None:
            worker.cancel()
        self._thread.requestInterruption()
        self._thread.quit()
        lock_thread = getattr(self, "_lock_thread", None)
        if lock_thread is not None and lock_thread.isRunning():
            lock_thread.requestInterruption()
            self.lock_stop_requested.emit()
        stopped = self._thread.wait(1000)
        if lock_thread is not None:
            stopped = lock_thread.wait(1000) and stopped
        return stopped

    def closeEvent(self, event):
        if not self.shutdown():
            for thread in (self._thread, getattr(self, "_lock_thread", None)):
                if thread is not None and thread.isRunning():
                    thread.finished.connect(self.close)
            event.ignore()
            return
        super().closeEvent(event)

    @pyqtSlot(str)
    def _on_error(self, msg):
        self._fetch_in_flight = False
        if getattr(self, "_shutting_down", False):
            return
        self._loading_dialog.hide_loading()  # Hide loading dialog on error
        reset_queue = getattr(self, "_reset_task_materialize_queue", None)
        if callable(reset_queue):
            reset_queue()
        self._fail_load_timing()
        self._fail_project_switch_profile(str(msg))
        if getattr(self, "_awaiting_workspace", False):
            if QtWidgets.QApplication.platformName() == "windows":
                self._set_task_loading_text("Could not load shots · Click Refresh to retry")
                self.label_task_loading.setToolTip(str(msg))
            self.startup_failed.emit(str(msg))
        pass  # Could log to file if needed
        # print("API error:", msg)

    def _active_job_data(self) -> dict | None:
        if self._active_job_id is not None:
            job = getattr(self, "_jobs_by_id", {}).get(self._active_job_id)
            if isinstance(job, dict):
                return job
        combo = getattr(self, "comboBox_jobs", None)
        if combo is not None:
            job_id = combo.currentData()
            job = getattr(self, "_jobs_by_id", {}).get(job_id)
            if isinstance(job, dict):
                return job
        return None

    def _on_export_excel_clicked(self):
        job_data = self._active_job_data()
        if not isinstance(job_data, dict):
            QMessageBox.warning(self, "Export Excel", "No active job is loaded.")
            return

        default_name = nukedash_excel_export.default_export_filename(job_data)
        default_path = str(Path.home() / default_name)
        destination, _ = QFileDialog.getSaveFileName(
            self,
            "Export Timeline Summary",
            default_path,
            "Excel Workbook (*.xlsx)",
        )
        if not destination:
            return

        try:
            output_path = nukedash_excel_export.export_job_timeline_summary(
                job_data,
                destination,
                include_hidden=self.show_hidden_shots,
                base_url=getattr(widgets, "BASE_URL", None),
            )
        except Exception as exc:
            QMessageBox.critical(self, "Export Excel", f"Could not export Excel file:\n{exc}")
            return

        QMessageBox.information(self, "Export Excel", f"Exported timeline summary:\n{output_path}")

    def set_show_hidden_jobs(self, enabled):
        self._show_hidden_jobs = bool(enabled)
        self._populate_job_selector(list(getattr(self, '_jobs_by_id', {}).values()))
        if self._active_job_id is None and self.comboBox_jobs.count():
            self._on_job_selected(self.comboBox_jobs.currentIndex())

    def _populate_job_selector(self, jobs):
        # --- populate comboBox_jobs ---
        combo_jobs = _nukedash_combo_jobs(jobs, self._active_job_id, getattr(self, '_show_hidden_jobs', False))

        # Save the currently selected job ID before clearing
        previously_selected_job_id = self.comboBox_jobs.currentData()

        self.comboBox_jobs.blockSignals(True)  # avoid triggering anything while updating
        self.comboBox_jobs.clear()

        hidden_combo_indexes = []
        for job in combo_jobs:
            job_id = job.get("id")
            title = job.get("title", f"Untitled Job {job_id}")
            if job.get("hidden", False):
                title = f"{title} (Hidden)"
            self.comboBox_jobs.addItem(title, job_id)
            if job.get("hidden", False):
                hidden_combo_indexes.append(self.comboBox_jobs.count() - 1)

        # The active job is authoritative. This also keeps a job selected when
        # an admin hides it while the application is already displaying it.
        selection_job_id = self._active_job_id
        if self.comboBox_jobs.findData(selection_job_id) < 0:
            selection_job_id = previously_selected_job_id
        selection_index = self.comboBox_jobs.findData(selection_job_id)
        if selection_index >= 0:
            self.comboBox_jobs.setCurrentIndex(selection_index)

        # With hidden jobs off, retain the active hidden job for context only.
        combo_model = self.comboBox_jobs.model()
        for index in hidden_combo_indexes:
            item = combo_model.item(index)
            if item is not None:
                item.setEnabled(getattr(self, '_show_hidden_jobs', False))
                item.setToolTip("This job is hidden in Django admin")

        self.comboBox_jobs.blockSignals(False)
        # The initial request now completes after the first layout pass. Qt's
        # minimum-content adjustment policy retains the empty control's width
        # unless the content-aware size hint is explicitly invalidated.
        self.comboBox_jobs.updateGeometry()

        return combo_jobs

    @pyqtSlot(object)
    def _on_data(self, jobs):
        self._fetch_in_flight = False
        if getattr(self, "_shutting_down", False):
            return
        if getattr(self, "_thumbnail_batch_worker", None) is not None:
            # Keep an older in-flight refresh from replacing uploaded images.
            return
        
        # BUGFIX: Defer processing if chunked loading is in progress
        # This prevents duplicate shots from being created by background refresh
        if self._is_chunked_loading:
            self._pending_refresh_jobs = jobs
            return

        incoming_ids = {job.get("id") for job in jobs}
        if self._active_job_id is not None and self._active_job_id not in incoming_ids:
            self._active_job_id = None
            self._pending_job_data = None
            self._last_job_sig = None
            self._reset_task_materialize_queue()
            self.timelines_tabs.blockSignals(True)
            while self.timelines_tabs.count():
                tab = self.timelines_tabs.widget(0)
                self.timelines_tabs.removeTab(0)
                tab.deleteLater()
            self.timelines_tabs.blockSignals(False)

        # Hide loading dialog now that data has arrived (but only after initial load completes)
        if not self._initial_load:
            self._loading_dialog.hide_loading()

        # Populate filter dropdowns on first data load
        if not self._dropdowns_populated:
            self._populate_filter_dropdowns()

        combo_jobs = self._populate_job_selector(jobs)

        # index by id for fast lookup
        by_id = {}
        for job in jobs:
            job_id = job.get("id")
            if job_id is None:
                continue
            by_id[job_id] = job

        selectable_by_id = {
            job.get("id"): job
            for job in combo_jobs
            if job.get("id") is not None and (getattr(self, '_show_hidden_jobs', False) or not bool(job.get("hidden", False)))
        }
        self._jobs_by_id = by_id
        self._jobs_source_context = getattr(jobs, 'source_context', None)
        self._jobs_source_generation = getattr(jobs, 'source_generation', None)
        if not combo_jobs:
            self._initial_load = False
            self._session_restored = True
            self._loading_dialog.hide_loading()
            if hasattr(self, "Label_results"):
                self.Label_results.setText("0 results")
            self.jobs_data_updated.emit(jobs)
            self._finish_timed_load_after_data()
            if getattr(self, "_awaiting_workspace", False):
                if QtWidgets.QApplication.platformName() == "windows":
                    self._set_task_loading_text("No shots to load")
                self._finish_workspace_startup()
            updater = getattr(self, "_update_assets_action_buttons", None)
            if callable(updater):
                updater()
            return
        
        # AUTO-SELECT JOB ON INITIAL LOAD
        # Try to restore last session first, otherwise select first job
        if self._active_job_id is None and self.comboBox_jobs.count() > 0:
            target_job_id = None
            target_job = None
            
            # Check if we should restore last session
            if not self._session_restored and self._settings_manager.get("remember_last_session", True):
                last_job_id = self._settings_manager.get("last_job_id")
                if last_job_id is not None and last_job_id in selectable_by_id:
                    target_job_id = last_job_id
                    target_job = selectable_by_id[last_job_id]
                    # Store timeline/scroll to restore after job loads
                    self._pending_scroll_restore = {
                        "timeline_index": self._settings_manager.get("last_timeline_index", 0),
                        "scroll_position": self._settings_manager.get("last_scroll_position", 0)
                    }
                    self._session_restored = True
            
            # Fall back to first job if no session to restore
            if target_job is None:
                target_job_id = self.comboBox_jobs.itemData(0)
                target_job = selectable_by_id.get(target_job_id)
                self._session_restored = True  # Mark as restored even if just using first job
            
            if target_job:
                # Find and select the job in the combobox
                for i in range(self.comboBox_jobs.count()):
                    if self.comboBox_jobs.itemData(i) == target_job_id:
                        self.comboBox_jobs.blockSignals(True)
                        self.comboBox_jobs.setCurrentIndex(i)
                        self.comboBox_jobs.blockSignals(False)
                        break
                
                # Store for delayed activation
                self._pending_job = target_job
                self._jobs_by_id = by_id  # Set this early so activation can use it
                # Update loading message
                job_title = target_job.get("title", "job")
                self._loading_dialog.set_message(f"Loading {job_title}...")
                # Use timer to let UI update, then start chunked loading
                _single_shot(self, 50, self._do_activate_pending_job)
                return  # Exit early, rest will happen after activation

        # update job buttons list in place and avoid full clear
        self._reconcile_jobs_list(jobs)

        # if a job is open, update it using chunked loading (silently, no dialog)
        if self._active_job_id is not None and self._active_job_id in by_id:
            # For background updates, just update without showing dialog
            self._silent_update_job(by_id[self._active_job_id])

        self._jobs_by_id = by_id
        
        # Clear the filter signature cache so filters will be reapplied
        # (but only if data actually changed - _silent_update_job handles this)
        if hasattr(self, '_last_filter_sig'):
            del self._last_filter_sig
        
        # Reapply filters after data update (with small delay to ensure widgets are ready)
        # Use force=True to apply even if user happens to be scrolling
        _single_shot(self, 50, lambda: self._apply_filters(force=True))
        self.jobs_data_updated.emit(jobs)
        updater = getattr(self, "_update_assets_action_buttons", None)
        if callable(updater):
            updater()
        self._finish_timed_load_after_data()

    def _remove_retained_hidden_job_options(self, selected_job_id):
        if getattr(self, '_show_hidden_jobs', False):
            return
        self.comboBox_jobs.blockSignals(True)
        try:
            for combo_index in reversed(range(self.comboBox_jobs.count())):
                combo_job_id = self.comboBox_jobs.itemData(combo_index)
                combo_job = self._jobs_by_id.get(combo_job_id)
                if (
                    combo_job_id != selected_job_id
                    and combo_job
                    and combo_job.get("hidden", False)
                ):
                    self.comboBox_jobs.removeItem(combo_index)

            selected_index = self.comboBox_jobs.findData(selected_job_id)
            if selected_index >= 0:
                self.comboBox_jobs.setCurrentIndex(selected_index)
        finally:
            self.comboBox_jobs.blockSignals(False)
        
    def _on_job_selected(self, index):
        if index < 0:
            return
        job_id = self.comboBox_jobs.itemData(index)
        job = self._jobs_by_id.get(job_id)
        if job:
            if (job.get("hidden", False) and job_id != self._active_job_id
                    and not getattr(self, '_show_hidden_jobs', False)):
                active_index = self.comboBox_jobs.findData(self._active_job_id)
                if active_index >= 0:
                    self.comboBox_jobs.blockSignals(True)
                    self.comboBox_jobs.setCurrentIndex(active_index)
                    self.comboBox_jobs.blockSignals(False)
                return

            # Once the user leaves a retained hidden job, remove it from the
            # selector immediately so it cannot be selected again.
            self._remove_retained_hidden_job_options(job_id)

            is_explicit_switch = not (
                self._initial_load and self._load_timing_context == "startup"
            )
            if is_explicit_switch:
                self._start_project_switch_profile(job)
            with self._project_load_profiler.measure_wall("job_lookup"):
                if is_explicit_switch:
                    self._start_load_timing("job_switch")
                # Stop any existing loading and reset the loading flag
                self._chunked_loader.stop()
                self._is_chunked_loading = False  # BUGFIX: Reset flag when stopping
                
                # Clear pending scroll restore since user is manually selecting a job
                self._pending_scroll_restore = None
                
                # Find the top-level window for proper centering
                parent_window = self.window()
                
                # Show loading dialog
                job_title = job.get("title", "job")
                if is_explicit_switch or not hasattr(self._settings_manager, "artist"):
                    self._loading_dialog.show_loading(parent_window, f"Loading {job_title}...")
                
            # Start chunked loading after dialog is shown
            _single_shot(self, 50, lambda: self._start_job_loading(job))
    
    def _start_job_loading(self, job_data: dict):
        """Start loading a job using chunked loader with per-shot-card progress."""
        self._is_chunked_loading = True  # BUGFIX: Prevent background updates during loading
        # Cards are deleted during reload; discard polling references first.
        self._shot_file_poll_targets = []
        self._shot_file_poll_cursor = 0
        self._reset_task_materialize_queue()
        if hasattr(self, "_last_filter_sig"):
            delattr(self, "_last_filter_sig")
        self._active_job_id = job_data.get("id")
        updater = getattr(self, "_update_assets_action_buttons", None)
        if callable(updater):
            updater(loading=True)
        effective_layout_mode = self._effective_shots_layout_mode()
        render_state = self._current_task_render_state()

        with self._project_load_profiler.measure_wall("timeline_build"):
            # Build list of tasks to execute - each task is (callable, description)
            tasks = []
            tabs = self.timelines_tabs
            
            # First, collect existing tabs
            existing_tabs = {tabs.widget(i).objectName(): tabs.widget(i)
                        for i in range(tabs.count())
                        if tabs.widget(i) and tabs.widget(i).objectName()}
            
            timelines = job_data.get("timelines", [])
            keep_tab_names = set()
            
            # We'll store references to timeline widgets we create/find
            self._timeline_widgets = {}
            
            # Phase 1: Create/prepare timeline containers (without shots)
            for tl in timelines:
                tid = tl.get("id")
                name = f"timeline-{tid}"
                title = tl.get("title", f"Timeline {tid}")
                keep_tab_names.add(name)
                
                if name in existing_tabs:
                    # Store existing widget reference
                    self._timeline_widgets[name] = existing_tabs[name]
                    # Task: clear existing shots to prepare for reload
                    w = existing_tabs[name]
                    def prepare_existing_task(widget=w, t=title):
                        idx = tabs.indexOf(widget)
                        if idx >= 0:
                            tabs.setTabText(idx, t)
                        if hasattr(widget, "set_nuke_open_handler"):
                            widget.set_nuke_open_handler(self._handle_nuke_open_request)
                        if hasattr(widget, "set_layout_mode"):
                            widget.set_layout_mode(effective_layout_mode, self._card_spacing)
                        if hasattr(widget, "set_task_style"):
                            widget.set_task_style(self._task_style)
                        if hasattr(widget, "set_compact_mode"):
                            widget.set_compact_mode(self._compact_view_enabled)
                        if hasattr(widget, "set_tasks_visible"):
                            widget.set_tasks_visible(getattr(self, "_tasks_visible", True))
                        # Clear existing shot cards
                        if hasattr(widget, 'shots_layout'):
                            layout = widget.shots_layout
                            layout.setSpacing(max(0, int(self._card_spacing)))
                            while layout.count():
                                item = layout.takeAt(0)
                                if item.widget():
                                    item.widget().deleteLater()
                    tasks.append((prepare_existing_task, f"Preparing {title}..."))
                else:
                    # Task: create new empty timeline container
                    def create_timeline_task(data=tl, t=title, n=name, tid_=tid):
                        # Create a minimal TimelineFrame without populating shots
                        w = widgets.TimelineFrame.__new__(widgets.TimelineFrame)
                        QWidget.__init__(w)
                        w.show_hidden = self.show_hidden_shots
                        w._last_timeline = data
                        w._layout_mode = effective_layout_mode
                        w._compact_mode = self._compact_view_enabled
                        w._paul_willis_mode = getattr(self, "_paul_willis_mode", False)
                        w._tasks_visible = getattr(self, "_tasks_visible", True)
                        w._task_style = self._task_style
                        w._nuke_open_handler = self._handle_nuke_open_request
                        w._api = self._shot_card_api
                        w._folders = self.filesIO
                        w._quick_view_controller = getattr(
                            self,
                            "_quick_view_controller",
                            None,
                        )
                        w.setObjectName(n)

                        # Set up the basic layout structure
                        w.frame = QFrame()
                        w.frame.setFrameShape(QFrame.Shape.StyledPanel)
                        frame_layout = QVBoxLayout()
                        w.shots_layout = widgets._create_shots_layout(effective_layout_mode, self._card_spacing)
                        w.shots_layout.setSpacing(max(0, int(self._card_spacing)))
                        frame_layout.addLayout(w.shots_layout)
                        w.frame.setLayout(frame_layout)
                        
                        main_layout = QVBoxLayout(w)
                        main_layout.addWidget(w.frame)
                        w.setLayout(main_layout)
                        
                        tabs.addTab(w, t)
                        self._timeline_widgets[n] = w
                    tasks.append((create_timeline_task, f"Creating {title}..."))
            
            # Tasks: remove stale tabs
            for name, w in existing_tabs.items():
                if name not in keep_tab_names:
                    def remove_task(widget=w, tab_name=name):
                        idx = tabs.indexOf(widget)
                        if idx >= 0:
                            tabs.removeTab(idx)
                        widget.deleteLater()
                    tasks.append((remove_task, "Cleaning up..."))
            
            # Phase 2: Create individual shot cards for each timeline
            hide_hidden_tasks = not self.show_hidden_tasks
            for tl in timelines:
                tid = tl.get("id")
                tl_name = f"timeline-{tid}"
                tl_title = tl.get("title", f"Timeline {tid}")
                shots = tl.get("shots", [])

                shot_entries = []
                for shot in shots:
                    shot_id = shot.get("id")
                    try:
                        shot_id_value = int(shot_id)
                    except (TypeError, ValueError):
                        shot_id_value = 0
                    shot_entries.append(
                        {
                            "shot": shot,
                            "title": str(shot.get("title", "") or "").lower(),
                            "shot_id": shot_id_value,
                            "task_count": self._count_sortable_tasks(shot, hide_hidden_tasks),
                        }
                    )

                for entry in self._sort_shot_entries(shot_entries):
                    shot = entry["shot"]
                    shot_id = shot.get("id")
                    shot_title = shot.get("title", f"Shot {shot_id}")
                    
                    # Task: create one shot card
                    def create_shot_task(shot_data=shot, timeline_name=tl_name):
                        timeline_widget = self._timeline_widgets.get(timeline_name)
                        if timeline_widget and hasattr(timeline_widget, 'shots_layout'):
                            # BUGFIX: Check for existing shot card to prevent duplicates
                            shot_name = f"shot-{shot_data.get('id')}"
                            layout = timeline_widget.shots_layout
                            for i in range(layout.count()):
                                item = layout.itemAt(i)
                                card_widget = item.widget() if item else None
                                if card_widget and card_widget.objectName() == shot_name:
                                    # Already exists, update it instead of creating duplicate
                                    card_widget.update_from_data(shot_data)
                                    if hasattr(card_widget, "set_task_render_state"):
                                        card_widget.set_task_render_state(render_state)
                                    if hasattr(card_widget, "set_nuke_open_handler"):
                                        card_widget.set_nuke_open_handler(self._handle_nuke_open_request)
                                    if hasattr(card_widget, "set_task_style"):
                                        card_widget.set_task_style(self._task_style)
                                    if hasattr(card_widget, "set_v02_grid"):
                                        card_widget.set_v02_grid(timeline_widget._layout_mode == "v02_grid")
                                    return

                            with self._project_load_profiler.measure_work("shot_card_create"):
                                card = widgets._create_shot_card(
                                    shot_data,
                                    parent=timeline_widget,
                                    task_style=self._task_style,
                                    api=self._shot_card_api,
                                    folders=self.filesIO,
                                    quick_view_controller=getattr(
                                        self,
                                        "_quick_view_controller",
                                        None,
                                    ),
                                )
                            card.setObjectName(shot_name)
                            if hasattr(card, "set_task_render_state"):
                                card.set_task_render_state(render_state)
                            card.set_nuke_open_handler(self._handle_nuke_open_request)
                            card.set_compact_mode(self._compact_view_enabled)
                            if hasattr(card, "set_v02_grid"):
                                card.set_v02_grid(timeline_widget._layout_mode == "v02_grid")
                            if (
                                (not self._compact_view_enabled)
                                and self._row_height
                                and int(self._row_height) > 0
                            ):
                                card.setMinimumHeight(int(self._row_height))
                            # Don't set visibility here - _apply_filters will handle it after loading
                            timeline_widget.shots_layout.addWidget(card)
                    
                    tasks.append((create_shot_task, f"{tl_title}: {shot_title}"))
            
            # Phase 3: Add spacers to each timeline after shots are loaded
            for tl in timelines:
                tid = tl.get("id")
                tl_name = f"timeline-{tid}"
                
                def add_spacer_task(timeline_name=tl_name):
                    timeline_widget = self._timeline_widgets.get(timeline_name)
                    if timeline_widget and hasattr(timeline_widget, 'shots_layout'):
                        from PyQt6.QtWidgets import QSpacerItem, QSizePolicy
                        if effective_layout_mode == "list":
                            spacer = QSpacerItem(20, 40, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
                            timeline_widget.shots_layout.addItem(spacer)
                tasks.append((add_spacer_task, "Finalizing..."))
            
            # Store job data for after loading completes
            self._pending_job_data = job_data
            
            # Start the chunked loader
            self._chunked_loader.start_loading(tasks, self._on_job_load_complete)
    
    def _on_load_progress(self, current: int, total: int, message: str):
        """Handle progress updates from chunked loader."""
        if getattr(self, "_awaiting_workspace", False):
            self.startup_progress.emit(f"Loading shots {current}/{total}", current, total)
        self._loading_dialog.set_progress(current, total)
        self._loading_dialog.set_message(f"Loading shots ({current}/{total})")
    
    def _on_load_detail(self, detail: str):
        """Handle detail updates from chunked loader."""
        self._loading_dialog.set_detail(detail)
    
    def _on_load_finished(self):
        """Called when chunked loader finishes all tasks."""
        pass  # Actual completion handled by callback
    
    def _on_job_load_complete(self):
        """Called when job loading is fully complete."""
        # BUGFIX: Clear loading flag first
        self._is_chunked_loading = False
        
        # Reconcile jobs list
        if hasattr(self, '_pending_job_data'):
            self._reconcile_jobs_list([self._pending_job_data])
        
        # Hide loading dialog
        self._loading_dialog.hide_loading()
        self._finish_load_timing()
        self._complete_project_switch_profile()
        self._initial_load = False
        
        # Restore timeline tab and scroll position if pending
        if self._pending_scroll_restore:
            restore_data = self._pending_scroll_restore
            self._pending_scroll_restore = None
            timeline_index = restore_data.get("timeline_index", 0)
            tabs = self.timelines_tabs
            if tabs.count() > 0 and 0 <= timeline_index < tabs.count():
                tabs.blockSignals(True)
                tabs.setCurrentIndex(timeline_index)
                tabs.blockSignals(False)
            scroll_position = restore_data.get("scroll_position", 0)
            if scroll_position > 0:
                _single_shot(self, 50, lambda: self._restore_scroll_position(scroll_position))
        else:
            # No session to restore, save current state (user selected a new job)
            _single_shot(self, 150, self._save_session_state)

        self._apply_compact_view_state()
        updater = getattr(self, "_update_assets_action_buttons", None)
        if callable(updater):
            updater()
        # Wait for the restored timeline's filters before testing queue completion.
        def apply_restored_filters():
            self._apply_filters(force=True)
            if getattr(self, "_awaiting_workspace", False):
                self._startup_filters_applied = True
                if not self._task_materialize_queue:
                    self._finish_workspace_startup()
        _single_shot(self, 50, apply_restored_filters)
        
        # BUGFIX: Process any refresh data that arrived during loading
        if self._pending_refresh_jobs is not None:
            pending = self._pending_refresh_jobs
            self._pending_refresh_jobs = None
            # Process with a small delay to let UI settle
            _single_shot(self, 100, lambda: self._on_data(pending))
        if hasattr(self, "_pending_job_data") and self._pending_job_data:
            self.active_job_changed.emit(self._pending_job_data)
            _warn_if_job_offline(self, self._pending_job_data)
    
    def _restore_session_state(self, restore_data: dict):
        """Restore timeline tab and scroll position from saved session."""
        # Restore timeline tab
        timeline_index = restore_data.get("timeline_index", 0)
        tabs = self.timelines_tabs
        if tabs.count() > 0 and timeline_index < tabs.count():
            tabs.setCurrentIndex(timeline_index)
        
        # Restore scroll position with a small delay to ensure tab is active
        scroll_position = restore_data.get("scroll_position", 0)
        if scroll_position > 0:
            _single_shot(self, 50, lambda: self._restore_scroll_position(scroll_position))
    
    def _restore_scroll_position(self, position: int):
        """Restore scroll position for the current timeline tab."""
        scroll = getattr(self, "preview_scroll", None)
        if scroll is not None:
            scroll.verticalScrollBar().setValue(position)
            return
        tabs = self.timelines_tabs
        current_widget = tabs.currentWidget()
        if current_widget:
            # Find QScrollArea in the current tab
            from PyQt6.QtWidgets import QScrollArea
            scroll_areas = current_widget.findChildren(QScrollArea)
            for scroll_area in scroll_areas:
                vbar = scroll_area.verticalScrollBar()
                if vbar:
                    vbar.setValue(position)
                    break
    
    def _save_session_state(self):
        """Save current session state (job, timeline, scroll) to settings."""
        if not self._settings_manager.get("remember_last_session", True):
            return
        
        # Save current job ID
        if self._active_job_id is not None:
            self._settings_manager.set("last_job_id", self._active_job_id, save=False)
        
        # Save current timeline tab index
        tabs = self.timelines_tabs
        self._settings_manager.set("last_timeline_index", tabs.currentIndex(), save=False)
        
        # Save scroll position of current timeline
        scroll_position = 0
        main_scroll = getattr(self, "preview_scroll", None)
        current_widget = tabs.currentWidget() if main_scroll is None else None
        if main_scroll is not None:
            scroll_position = main_scroll.verticalScrollBar().value()
        if current_widget:
            from PyQt6.QtWidgets import QScrollArea
            scroll_areas = current_widget.findChildren(QScrollArea)
            for scroll_area in scroll_areas:
                vbar = scroll_area.verticalScrollBar()
                if vbar:
                    scroll_position = vbar.value()
                    break
        self._settings_manager.set("last_scroll_position", scroll_position, save=False)
        
        # Save to file
        self._settings_manager.save()
    
    def _silent_update_job(self, job_data: dict):
        """Update job data silently without showing loading dialog (for background refreshes)."""
        # Check if data has actually changed using signature
        new_sig = _sig(job_data)
        if hasattr(self, '_last_job_sig') and self._last_job_sig == new_sig:
            # Data hasn't changed, skip the update entirely
            return
        self._last_job_sig = new_sig
        self._reset_task_materialize_queue()
        
        tabs = self.timelines_tabs
        
        existing = {tabs.widget(i).objectName(): tabs.widget(i)
                    for i in range(tabs.count())
                    if tabs.widget(i) and tabs.widget(i).objectName()}

        timelines = job_data.get("timelines", [])
        keep_names = set()
        effective_layout_mode = self._effective_shots_layout_mode()
        hide_hidden_tasks = not self.show_hidden_tasks

        for tl in timelines:
            tid = tl.get("id")
            name = f"timeline-{tid}"
            title = tl.get("title", f"Timeline {tid}")
            keep_names.add(name)
            desired_order = self._desired_shot_order_names(
                tl.get("shots", []) or [],
                hide_hidden_tasks,
            )
            
            if name in existing:
                w = existing[name]
                if hasattr(w, "set_nuke_open_handler"):
                    w.set_nuke_open_handler(self._handle_nuke_open_request)
                if hasattr(w, "set_task_style"):
                    w.set_task_style(self._task_style)
                if hasattr(w, "update_from_data"):
                    w.update_from_data(tl, desired_order=desired_order)
                idx = tabs.indexOf(w)
                if idx >= 0:
                    tabs.setTabText(idx, title)
            else:
                w = widgets.TimelineFrame(
                    tl,
                    self.show_hidden_shots,
                    layout_mode=effective_layout_mode,
                    card_spacing=self._card_spacing,
                    compact_mode=self._compact_view_enabled,
                    tasks_visible=getattr(self, "_tasks_visible", True),
                    paul_willis_mode=getattr(self, "_paul_willis_mode", False),
                    task_style=self._task_style,
                    nuke_open_handler=self._handle_nuke_open_request,
                    api=self._shot_card_api,
                    folders=self.filesIO,
                    desired_order=desired_order,
                    quick_view_controller=getattr(
                        self,
                        "_quick_view_controller",
                        None,
                    ),
                )
                w.setObjectName(name)
                if hasattr(w, "shots_layout"):
                    w.shots_layout.setSpacing(max(0, int(self._card_spacing)))
                tabs.addTab(w, title)
        
        # Remove stale tabs
        for name, w in existing.items():
            if name not in keep_names:
                idx = tabs.indexOf(w)
                if idx >= 0:
                    tabs.removeTab(idx)
                w.deleteLater()

        self._apply_compact_view_state()
        updater = getattr(self, "_update_assets_action_buttons", None)
        if callable(updater):
            updater()
    
    def _do_activate_pending_job(self):
        """Actually activate the job after dialog has shown."""
        if hasattr(self, '_pending_job') and self._pending_job:
            self._start_job_loading(self._pending_job)
            self._pending_job = None


    def _reconcile_jobs_list(self, jobs_list):
        layout = self.jobs_container.layout()
        mapping = {}
        for i in range(layout.count()):
            item = layout.itemAt(i)
            w = item.widget() if item else None
            if w is not None and w.objectName():
                mapping[w.objectName()] = w

        desired_order = []
        for job in jobs_list:
            jid = job.get("id")
            title = job.get("title", "Untitled Job")
            if jid is None:
                continue
            name = f"job-{jid}"
            desired_order.append(name)
            if name in mapping:
                # update button text if changed
                if mapping[name].text() != title:
                    mapping[name].setText(title)
                # update stored data for later activations
                mapping[name].data = job
            """else:
                btn = widgets.JobBtn(
                    title=title,
                    data=job,
                    frame_layout=self.timelines_layout,
                    on_activate=self._activate_job
                )
                btn.setObjectName(name)
                layout.addWidget(btn)
                

        # remove stale
        for name, w in list(mapping.items()):
            if name not in desired_order:
                layout.removeWidget(w)
                w.deleteLater()"""

        # order
        widgets._ensure_order(layout, desired_order)
        # --- add vertical spacer at the end ---
        for i in reversed(range(layout.count())):
            item = layout.itemAt(i)
            if isinstance(item, QSpacerItem):
                layout.takeAt(i)
        spacer = QSpacerItem(20, 40, QSizePolicy.Policy.Minimum, QSizePolicy.Policy.Expanding)
        layout.addItem(spacer)
