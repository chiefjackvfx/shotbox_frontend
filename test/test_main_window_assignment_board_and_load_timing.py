from __future__ import annotations

import contextlib
import importlib
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PYQT_FRONTEND_DIR = Path(__file__).resolve().parents[1]
if str(PYQT_FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(PYQT_FRONTEND_DIR))

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import QApplication, QComboBox, QPushButton, QLabel, QMainWindow, QTabWidget, QVBoxLayout, QWidget

import filesIO
import http_help
import page_nukedash
import project_load_profiler


class DummySignal:
    def __init__(self):
        self._callbacks = []
        self.emitted = []

    def connect(self, callback):
        self._callbacks.append(callback)

    def emit(self, *args):
        self.emitted.append(args)
        for callback in list(self._callbacks):
            callback(*args)

    def __call__(self, *args):
        self.emit(*args)


class FakeSettingsManager:
    def __init__(self, startup_tab: int = 0, extra_settings: dict | None = None):
        self.values = {
            "django_username": None,
            "startup_tab": startup_tab,
            "remember_window_size": False,
            "show_startup_loading_dialog": False,
            "enable_assignment_board": False,
            "enable_review_page": False,
            "enable_activity_page": False,
            "enable_import_page": False,
            "enable_xml_import_page": False,
            "debug_modes.project_load_profiler": False,
        }
        if extra_settings:
            self.values.update(extra_settings)

    def get(self, key, default=None):
        return self.values.get(key, default)

    def get_polling_interval_ms(self):
        return 5000

    def save(self):
        return True


class FakeSettingsPage(QWidget):
    def __init__(self, settings_manager):
        super().__init__()
        self.settings_changed = DummySignal()
        self.server_url_changed = DummySignal()
        self.nuke_locks_preview_requested = DummySignal()
        self.nuke_locks_clear_requested = DummySignal()
        self.lock_previews = []
        self.lock_results = []

    def review_nuke_lock_clear_preview(self, preview):
        self.lock_previews.append(preview)

    def show_nuke_lock_clear_result(self, result):
        self.lock_results.append(result)


class FakeLoadingDialog:
    def __init__(self):
        self.messages = []
        self.hidden = False

    def show_loading(self, parent=None, message=None):
        self.messages.append(message)
        self.hidden = False

    def hide_loading(self):
        self.hidden = True

    def set_message(self, message):
        self.messages.append(message)

    def set_detail(self, detail):
        return

    def set_progress(self, current, total):
        return

    def isVisible(self):
        return False

    def center_on_parent(self):
        return


class FakeWorker:
    def __init__(self):
        self.fetch_calls = 0

    def fetch(self):
        self.fetch_calls += 1


class FakeNukeDash(QWidget):
    active_job_changed = pyqtSignal(dict)
    jobs_data_updated = pyqtSignal(list)

    def __init__(self):
        super().__init__()
        self.open_board_nuke = mock.Mock()
        self.lock_clear_preview_requested = DummySignal()
        self.lock_clear_requested = DummySignal()
        self.lock_clear_preview_ready = DummySignal()
        self.lock_clear_finished = DummySignal()
        self._initial_load = False
        self._loading_dialog = FakeLoadingDialog()


class FakeSimplePage(QWidget):
    pass


class FakeNotificationSystem:
    pass


class FakeAssignmentBoardSyncPage:
    def __init__(self):
        self.jobs_data_calls = []
        self.active_job_calls = []
        self.active_timeline_calls = []

    def set_jobs_data(self, jobs, force=False):
        self.jobs_data_calls.append((jobs, force))

    def set_active_job_id(self, job_id):
        self.active_job_calls.append(job_id)

    def set_active_timeline_id(self, timeline_id):
        self.active_timeline_calls.append(timeline_id)


class FakePauseableNukeDash:
    def __init__(self):
        self.pause_calls = []

    def set_auto_refresh_paused(self, paused: bool, *, reason="manual"):
        self.pause_calls.append(paused)


class FakeTimelineTabs:
    def __init__(self, index: int = 0):
        self._index = index

    def currentIndex(self):
        return self._index


def import_main_module():
    sys.modules.pop("main", None)

    fake_modules = {}
    module_specs = {
        "activity_page": ("ActivityPage", FakeSimplePage),
        "page_assignment_board": ("AssignmentBoardPage", FakeSimplePage),
        "review_page": ("ReviewPage", FakeSimplePage),
        "importer_page": ("ImporterPage", FakeSimplePage),
        "import_xml_v2": ("XMLImportPage", FakeSimplePage),
        "import_timeline_page": ("ImportTimelinePage", FakeSimplePage),
        "duration_updater": ("DurationUpdaterPage", FakeSimplePage),
        "shotbox_notifications": ("NotificationSystem", FakeNotificationSystem),
    }
    for module_name, (symbol_name, symbol_value) in module_specs.items():
        module = types.ModuleType(module_name)
        setattr(module, symbol_name, symbol_value)
        fake_modules[module_name] = module

    with mock.patch.dict(sys.modules, fake_modules, clear=False):
        return importlib.import_module("main"), fake_modules


def build_main_window(startup_tab: int = 0, extra_settings: dict | None = None,
                      *, apply_initial_settings: bool = False):
    main_module, fake_modules = import_main_module()
    settings_manager = FakeSettingsManager(startup_tab=startup_tab, extra_settings=extra_settings)
    with mock.patch.dict(sys.modules, fake_modules, clear=False), \
        mock.patch.object(main_module, "get_settings_manager", return_value=settings_manager), \
        mock.patch.object(main_module, "SpecialEventController"), \
        mock.patch.object(main_module, "page_nukedash", FakeNukeDash), \
        mock.patch.object(main_module, "SettingsPage", FakeSettingsPage), \
        mock.patch.object(main_module.MainWindow, "_apply_initial_settings",
                          main_module.MainWindow._apply_initial_settings
                          if apply_initial_settings else lambda self: None), \
        mock.patch.object(main_module.MainWindow, "_apply_notification_settings", lambda self: None), \
        mock.patch.object(main_module.MainWindow, "_start_automatic_nuke_time", lambda self: None), \
        mock.patch.object(main_module.MainWindow, "_apply_window_settings", lambda self: None), \
        mock.patch.object(main_module.MainWindow, "_apply_runtime_settings_to_pages", lambda self: None), \
        mock.patch.object(main_module.MainWindow, "_wire_review_page", lambda self: None), \
        mock.patch.object(main_module.MainWindow, "_wire_assignment_board", lambda self: None), \
        mock.patch.object(main_module.MainWindow, "_wire_activity_page", lambda self: None):
        return main_module.MainWindow()


class TimingHarness(QMainWindow):
    def _request_api_refresh(self):
        self._worker.fetch()
    _set_loaded_time_text = page_nukedash.page_nukedash._set_loaded_time_text
    _start_load_timing = page_nukedash.page_nukedash._start_load_timing
    _finish_load_timing = page_nukedash.page_nukedash._finish_load_timing
    _fail_load_timing = page_nukedash.page_nukedash._fail_load_timing
    _finish_timed_load_after_data = page_nukedash.page_nukedash._finish_timed_load_after_data
    _set_project_load_profiler_enabled = page_nukedash.page_nukedash._set_project_load_profiler_enabled
    _start_project_switch_profile = page_nukedash.page_nukedash._start_project_switch_profile
    _complete_project_switch_profile = page_nukedash.page_nukedash._complete_project_switch_profile
    _fail_project_switch_profile = page_nukedash.page_nukedash._fail_project_switch_profile
    _emit_project_load_report_if_ready = page_nukedash.page_nukedash._emit_project_load_report_if_ready
    refresh_clicked = page_nukedash.page_nukedash.refresh_clicked
    _on_error = page_nukedash.page_nukedash._on_error
    _on_data = page_nukedash.page_nukedash._on_data
    _populate_job_selector = page_nukedash.page_nukedash._populate_job_selector
    set_show_hidden_jobs = page_nukedash.page_nukedash.set_show_hidden_jobs
    _remove_retained_hidden_job_options = (
        page_nukedash.page_nukedash._remove_retained_hidden_job_options
    )
    _on_job_load_complete = page_nukedash.page_nukedash._on_job_load_complete
    _on_timeline_tab_changed = page_nukedash.page_nukedash._on_timeline_tab_changed

    def __init__(self):
        super().__init__()
        central = QWidget(self)
        layout = QVBoxLayout(central)
        self.setCentralWidget(central)

        self.label_loaded_time = QLabel("", central)
        self.comboBox_jobs = QComboBox(central)
        self.timelines_tabs = QTabWidget(central)
        self.timelines_tabs.addTab(QWidget(self.timelines_tabs), "Timeline 1")

        layout.addWidget(self.label_loaded_time)
        layout.addWidget(self.comboBox_jobs)
        layout.addWidget(self.timelines_tabs)

        self._loading_dialog = FakeLoadingDialog()
        self._worker = FakeWorker()
        self._load_timing_context = None
        self._load_timing_started_at = None
        self._set_loaded_time_text("--")
        self.report_lines = []
        self._project_load_profiler = project_load_profiler.ProjectLoadProfiler(
            enabled=False,
            printer=self.report_lines.append,
        )
        self._project_load_report_timer = page_nukedash.QTimer(self)
        self._project_load_report_timer.setSingleShot(True)
        self._project_load_report_timer.timeout.connect(self._emit_project_load_report_if_ready)
        self._project_load_report_poll_ms = 1
        self._project_load_report_grace_seconds = 0.0

        self._initial_load = False
        self._dropdowns_populated = True
        self._is_chunked_loading = False
        self._pending_refresh_jobs = None
        self._pending_scroll_restore = None
        self._session_restored = False
        self._active_job_id = 1
        self._jobs_by_id = {}
        self._pending_job_data = {"id": 1, "title": "Job A", "timelines": []}
        self._active_timeline_index = 0

        self.jobs_data_updated = DummySignal()
        self.active_job_changed = DummySignal()
        self.active_timeline_changed = DummySignal()

        self.show()
        QApplication.processEvents()

    def _populate_filter_dropdowns(self):
        self._dropdowns_populated = True

    def _reconcile_jobs_list(self, jobs):
        return

    def _silent_update_job(self, job_data):
        return

    def _apply_filters(self, force=False):
        return

    def _apply_compact_view_state(self):
        return

    def _save_session_state(self):
        return

    def _restore_session_state(self, restore_data):
        return

    def _load_timeline_if_needed(self, index):
        return

    def _do_activate_pending_job(self):
        return


class ImmediateChunkLoader:
    def __init__(self):
        self.tasks = []

    def stop(self):
        return

    def start_loading(self, tasks, callback=None, batch_size=1):
        self.tasks = list(tasks)
        for task_item in self.tasks:
            task = task_item[0] if isinstance(task_item, tuple) else task_item
            task()


class NullProfiler:
    def measure_wall(self, *args, **kwargs):
        return contextlib.nullcontext()

    def measure_work(self, *args, **kwargs):
        return contextlib.nullcontext()


class MinimalLoadingShotCard(QWidget):
    def __init__(self, data=None, parent=None, task_style="card"):
        super().__init__(parent)
        self.data = dict(data or {})
        self.task_style = task_style
        self.render_state = None
        self.nuke_open_handler = None
        self.compact_mode = False

    def update_from_data(self, shot_data):
        self.data = dict(shot_data or {})

    def set_task_render_state(self, render_state):
        self.render_state = dict(render_state or {})

    def set_nuke_open_handler(self, handler):
        self.nuke_open_handler = handler

    def set_task_style(self, task_style):
        self.task_style = task_style

    def set_compact_mode(self, enabled):
        self.compact_mode = bool(enabled)


class RecordingTimelineWidget(QWidget):
    def __init__(self, name: str):
        super().__init__()
        self.setObjectName(name)
        self.shots_layout = QVBoxLayout()
        self.setLayout(self.shots_layout)
        self.update_calls = []

    def set_nuke_open_handler(self, handler):
        self.nuke_open_handler = handler

    def set_task_style(self, task_style):
        self.task_style = task_style

    def update_from_data(self, timeline, desired_order=None):
        self.update_calls.append((timeline, list(desired_order or [])))


class SilentUpdateHarness(QMainWindow):
    _silent_update_job = page_nukedash.page_nukedash._silent_update_job
    _desired_shot_order_names = page_nukedash.page_nukedash._desired_shot_order_names
    _count_sortable_tasks = page_nukedash.page_nukedash._count_sortable_tasks
    _sort_shot_entries = page_nukedash.page_nukedash._sort_shot_entries

    def __init__(self, timeline_widget: QWidget):
        super().__init__()
        central = QWidget(self)
        layout = QVBoxLayout(central)
        self.setCentralWidget(central)
        self.timelines_tabs = QTabWidget(central)
        self.timelines_tabs.addTab(timeline_widget, "Timeline 1")
        layout.addWidget(self.timelines_tabs)

        self._task_style = "card"
        self._compact_view_enabled = False
        self._card_spacing = 8
        self.show_hidden_shots = False
        self.show_hidden_tasks = False
        self._handle_nuke_open_request = None
        self._shot_card_api = mock.Mock()
        self.filesIO = mock.Mock()
        self._last_job_sig = None
        self._task_materialize_queue = []
        self.sort_mode = "title_desc"
        self.show()
        QApplication.processEvents()

    def _reset_task_materialize_queue(self):
        self._task_materialize_queue = []

    def _effective_shots_layout_mode(self):
        return "grid"

    def _filters_enabled(self):
        return True

    def _current_sort_mode(self) -> str:
        return self.sort_mode

    def _apply_compact_view_state(self):
        return

    def _update_assets_action_buttons(self):
        return


class PollTrackingShotCard(QWidget):
    def __init__(self, shot_id: int, shot_dir: str, parent=None):
        super().__init__(parent)
        self._shot_id = shot_id
        self.shot_dir = shot_dir
        self.data = {"id": shot_id}
        self.snapshots = []
        self.setObjectName(f"shot-{shot_id}")

    def apply_file_state_snapshot(self, snapshot):
        self.snapshots.append(snapshot)
        return None


class PollTimelineWidget(QWidget):
    def __init__(self, cards: list[QWidget], parent=None):
        super().__init__(parent)
        self.shots_layout = QVBoxLayout()
        self.setLayout(self.shots_layout)
        for card in cards:
            self.shots_layout.addWidget(card)


class FilePollHarness(QMainWindow):
    _retry_preview_updates = page_nukedash.page_nukedash._retry_preview_updates
    _iter_timeline_shot_cards = page_nukedash.page_nukedash._iter_timeline_shot_cards
    _reset_shot_file_poll_targets = page_nukedash.page_nukedash._reset_shot_file_poll_targets
    _sync_preview_video_cache = page_nukedash.page_nukedash._sync_preview_video_cache
    _poll_visible_shot_card_file_state_batch = (
        page_nukedash.page_nukedash._poll_visible_shot_card_file_state_batch
    )

    def __init__(self, timelines: list[QWidget]):
        super().__init__()
        central = QWidget(self)
        layout = QVBoxLayout(central)
        self.setCentralWidget(central)
        self.timelines_tabs = QTabWidget(central)
        for index, widget in enumerate(timelines, start=1):
            self.timelines_tabs.addTab(widget, f"Timeline {index}")
        layout.addWidget(self.timelines_tabs)

        self._shot_file_poll_targets = []
        self._shot_file_poll_cursor = 0
        self._shot_file_poll_batch_size = 2
        self.filesIO = mock.Mock()
        self._shot_card_api = mock.Mock()
        self._jobs_by_id = {}
        self.show()
        QApplication.processEvents()


class ChunkedJobLoadHarness(QMainWindow):
    _start_job_loading = page_nukedash.page_nukedash._start_job_loading
    _count_sortable_tasks = page_nukedash.page_nukedash._count_sortable_tasks
    _sort_shot_entries = page_nukedash.page_nukedash._sort_shot_entries

    def __init__(self):
        super().__init__()
        central = QWidget(self)
        layout = QVBoxLayout(central)
        self.setCentralWidget(central)
        self.timelines_tabs = QTabWidget(central)
        layout.addWidget(self.timelines_tabs)

        self._chunked_loader = ImmediateChunkLoader()
        self._project_load_profiler = NullProfiler()
        self._task_materialize_queue = []
        self._active_job_id = None
        self._card_spacing = 8
        self._task_style = "card"
        self._compact_view_enabled = False
        self._row_height = 0
        self.show_hidden_shots = False
        self.show_hidden_tasks = False
        self._timeline_widgets = {}
        self._handle_nuke_open_request = None
        self._shot_card_api = mock.Mock()
        self.filesIO = mock.Mock()

    def _reset_task_materialize_queue(self):
        self._task_materialize_queue = []

    def _update_assets_action_buttons(self, loading=False):
        return

    def _effective_shots_layout_mode(self):
        return "grid"

    def _current_task_render_state(self):
        return {}

    def _filters_enabled(self):
        return False

    def _on_job_load_complete(self):
        return


def build_assignment_sync_harness(main_module):
    job_one = {"id": 1, "title": "Job A", "timelines": [{"id": 101, "title": "TL 1"}]}
    job_two = {
        "id": 2,
        "title": "Job B",
        "timelines": [
            {"id": 201, "title": "TL 1"},
            {"id": 202, "title": "TL 2"},
        ],
    }

    class AssignmentSyncHarness:
        _sync_assignment_board_from_nukedash = (
            main_module.MainWindow._sync_assignment_board_from_nukedash
        )
        _on_jobs_data_updated_for_assignment = (
            main_module.MainWindow._on_jobs_data_updated_for_assignment
        )
        _on_active_job_changed_for_assignment = (
            main_module.MainWindow._on_active_job_changed_for_assignment
        )
        _on_active_timeline_changed_for_assignment = (
            main_module.MainWindow._on_active_timeline_changed_for_assignment
        )
        _get_active_job_data = main_module.MainWindow._get_active_job_data

        def __init__(self):
            self.page_assignment_board = FakeAssignmentBoardSyncPage()
            self.page_nukedash = types.SimpleNamespace(
                _jobs_by_id={1: job_one, 2: job_two},
                _active_job_id=2,
                timelines_tabs=FakeTimelineTabs(1),
            )

    return AssignmentSyncHarness()


def build_assignment_refresh_harness(main_module):
    class AssignmentRefreshHarness:
        _on_assignment_drag_state_changed = (
            main_module.MainWindow._on_assignment_drag_state_changed
        )
        _on_assignment_auto_refresh_pause_changed = (
            main_module.MainWindow._on_assignment_auto_refresh_pause_changed
        )
        _apply_assignment_refresh_pause = (
            main_module.MainWindow._apply_assignment_refresh_pause
        )

        def __init__(self):
            self._assignment_drag_refresh_pause = False
            self._assignment_manual_refresh_pause = False
            self.page_nukedash = FakePauseableNukeDash()

    return AssignmentRefreshHarness()


class MainWindowActivityIdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        state = mock.patch.multiple(
            http_help.DjangoAPI,
            _default_base_url="http://old-server:8000/api/",
            _current_username=None, _cached_users=None, _lock_owner_id=None,
            _lock_identity_store=http_help.NukeLockIdentityStore(Path(temporary.name)),
        )
        state.start()
        self.addCleanup(state.stop)
        self.requests = mock.patch.object(http_help.requests.Session, "request").start()
        self.addCleanup(mock.patch.stopall)
        self.requests.return_value.status_code = 200
        self.requests.return_value.json.return_value = [{"id": 1, "username": "jack", "groups": [1]}]

    def make_window(self, **settings):
        window = build_main_window(extra_settings=settings, apply_initial_settings=True)
        self.addCleanup(self.cleanup_window, window)
        return window

    def cleanup_window(self, window):
        window.close()
        window.deleteLater()
        self.app.processEvents()

    def test_startup_looks_up_user_on_saved_server_and_sends_identity(self):
        self.make_window(django_username=1, server_url="http://saved-server:8000")
        self.assertEqual(self.requests.call_args.args[1], "http://saved-server:8000/api/users")
        api = http_help.DjangoAPI()
        api.update_task(12, status="done")
        self.assertEqual(self.requests.call_args.kwargs["headers"]["X-ShotBox-User"], "jack")

    def test_saved_user_change_and_unlink_update_existing_api_requests(self):
        window = self.make_window(django_username=1)
        api = http_help.DjangoAPI()
        http_help.DjangoAPI._cached_users.append({"id": 2, "username": "cronk"})
        window.page_settings.settings_changed.emit("django_username", 2)
        api.update_task(12, status="done")
        self.assertEqual(self.requests.call_args.kwargs["headers"]["X-ShotBox-User"], "cronk")
        window.page_settings.settings_changed.emit("django_username", None)
        api.update_task(12, status="in_progress")
        self.assertNotIn("X-ShotBox-User", self.requests.call_args.kwargs["headers"])

    def test_server_change_resolves_user_again_instead_of_reusing_cached_name(self):
        window = self.make_window(django_username=1)
        self.requests.return_value.json.return_value = [{"id": 1, "username": "other_artist", "groups": [1]}]
        window.page_settings.server_url_changed.emit("http://new-server:8000")
        self.assertEqual(self.requests.call_args.args[1], "http://new-server:8000/api/users")
        self.assertEqual(http_help.DjangoAPI.get_current_username(), "other_artist")

    def test_failed_lookup_can_recover_when_user_is_selected_again(self):
        self.requests.side_effect = http_help.requests.ConnectionError("offline")
        window = self.make_window(django_username=1)
        self.assertIsNone(http_help.DjangoAPI.get_current_username())
        self.requests.side_effect = None
        window.page_settings.settings_changed.emit("django_username", 1)
        self.assertEqual(http_help.DjangoAPI.get_current_username(), "jack")

    def test_nuke_lock_setting_changes_are_forwarded_to_dashboard(self):
        window = self.make_window()
        window.page_nukedash.set_nuke_lock_release_settings = mock.Mock()
        window._settings_manager.values.update(
            nuke_lock_release_grace_sec=180, nuke_lock_auto_release=False,
        )
        for key, value in (("nuke_lock_release_grace_sec", 180), ("nuke_lock_auto_release", False)):
            window.page_settings.settings_changed.emit(key, value)
        self.assertEqual(window.page_nukedash.set_nuke_lock_release_settings.call_args_list, [
            mock.call(180, False), mock.call(180, False),
        ])

    def test_nuke_detector_debug_changes_are_forwarded_to_dashboard(self):
        window = self.make_window()
        window.page_nukedash.set_nuke_detector_debug = mock.Mock()
        window.page_settings.settings_changed.emit("debug_modes.nuke_detector", True)
        window.page_settings.settings_changed.emit("debug_modes.nuke_detector", False)
        self.assertEqual(window.page_nukedash.set_nuke_detector_debug.call_args_list, [
            mock.call(True), mock.call(False),
        ])

    def test_nuke_detector_interval_changes_are_forwarded_to_dashboard(self):
        window = self.make_window()
        window.page_nukedash.set_nuke_detector_interval = mock.Mock()
        window.page_settings.settings_changed.emit("nuke_detector_interval_sec", 5)
        window.page_nukedash.set_nuke_detector_interval.assert_called_once_with(5)

    def test_manual_lock_cleanup_requests_and_results_connect_settings_to_worker_page(self):
        window = self.make_window()
        preview = {"stale_only": True, "shots": [{"shot_id": 7}]}
        result = {"cleared": [{"shot_id": 7}], "failed": [], "skipped": []}
        window.page_settings.nuke_locks_preview_requested.emit(True)
        self.assertEqual(window.page_nukedash.lock_clear_preview_requested.emitted, [(True,)])
        window.page_nukedash.lock_clear_preview_ready.emit(preview)
        self.assertEqual(window.page_settings.lock_previews, [preview])
        window.page_settings.nuke_locks_clear_requested.emit(preview)
        self.assertEqual(window.page_nukedash.lock_clear_requested.emitted, [(preview,)])
        window.page_nukedash.lock_clear_finished.emit(result)
        self.assertEqual(window.page_settings.lock_results, [result])


class MainWindowAssignmentBoardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_toolbox_board_tracks_host_selection_and_closes_on_unlink(self):
        with mock.patch.dict(os.environ, SHOTBOX_BOARDS_ENABLED='1'), mock.patch.dict(
                sys.modules, {'PyQt6.QtWebEngineWidgets': None}):
            window = build_main_window(startup_tab=9, extra_settings={'server_url': 'http://127.0.0.1:1'})
            self.addCleanup(window.page_timeline_review._media_pool.waitForDone)
            self.addCleanup(window.close)
            box = window.page_toolbox
            dash = window.page_nukedash
            tabs = window.tabs.count()
            self.assertIn('Boards', [window.tabs.tabText(i) for i in range(tabs)])
            self.assertIs(window.tabs.currentWidget(), box)
            self.assertFalse(box.board_button.isEnabled())
            dash._active_job_id = 42
            dash._jobs_by_id = {42: {'id': 42, 'title': 'Alpha'}}
            dash.jobs_data_updated.emit(list(dash._jobs_by_id.values()))
            self.assertIsNone(window.page_boards.editor)
            box.board_button.click()
            window.tabs.setCurrentWidget(window.page_boards)
            editor = window.page_boards.editor
            self.assertIsNone(editor.view)
            self.assertIn('Open in browser', editor.status.text())
            self.assertFalse(editor.isWindow())
            with mock.patch('PyQt6.QtGui.QDesktopServices.openUrl', return_value=True) as launch:
                editor.findChild(QPushButton, 'open_browser').click()
                self.assertEqual(launch.call_args.args[0].toString(), 'http://127.0.0.1:1/job/42/board/')
            self.assertIn('http://127.0.0.1:1/job/42/board/', box.board_windows)
            self.assertEqual(window.tabs.count(), tabs)
            dash._active_job_id = None
            dash.jobs_data_updated.emit([])
            self.assertIsNone(window.page_boards.editor)
            self.assertTrue(box.board_windows)
            self.assertFalse(box.board_button.isEnabled())
            with mock.patch.object(http_help.DjangoAPI, 'set_current_user_by_id'):
                window._on_settings_changed('django_username', None)
            self.assertFalse(box.board_windows)

    def test_new_startup_choices_open_the_selected_page(self):
        for tab_id, attribute in ((7, "page_assignment_board"), (8, "page_importer"),
                                  (9, "page_toolbox")):
            with self.subTest(tab_id=tab_id):
                window = build_main_window(startup_tab=tab_id, extra_settings={
                    "enable_assignment_board": True, "enable_import_page": True,
                })
                try:
                    self.assertIs(window.tabs.currentWidget(), getattr(window, attribute))
                finally:
                    window.close()

    def test_timeline_review_has_its_own_tab_and_stable_startup_id(self):
        window = build_main_window(startup_tab=6)
        try:
            self.assertIs(window.tabs.currentWidget(), window.page_timeline_review)
            self.assertIn("Timeline Review", [window.tabs.tabText(i) for i in range(window.tabs.count())])
            self.assertFalse(hasattr(window, "page_review"))
        finally:
            window.close()

    def test_import_timeline_is_independent_and_has_stable_startup_id(self):
        window = build_main_window(startup_tab=5, extra_settings={'enable_timeline_import_page': True})
        try:
            self.assertTrue(hasattr(window, 'page_timelineImport'))
            self.assertFalse(hasattr(window, 'page_xmlImport'))
            self.assertIs(window.tabs.currentWidget(), window.page_timelineImport)
            self.assertIn('Import Timeline', [window.tabs.tabText(i) for i in range(window.tabs.count())])
        finally:
            window.close()

    def test_disabled_import_timeline_startup_falls_back_to_tasks(self):
        window = build_main_window(startup_tab=5)
        try:
            self.assertFalse(hasattr(window, 'page_timelineImport'))
            self.assertIs(window.tabs.currentWidget(), window.page_nukedash)
        finally:
            window.close()

    def test_assignment_board_tab_is_not_created_when_feature_flag_is_off(self):
        window = build_main_window(startup_tab=0)
        try:
            tab_titles = [window.tabs.tabText(i) for i in range(window.tabs.count())]
            self.assertFalse(hasattr(window, "page_assignment_board"))
            self.assertFalse(hasattr(window, "page_review"))
            self.assertFalse(hasattr(window, "page_activity"))
            self.assertFalse(hasattr(window, "page_importer"))
            self.assertFalse(hasattr(window, "page_xmlImport"))
            self.assertNotIn("Assignment Board", tab_titles)
            self.assertNotIn("Review", tab_titles)
            self.assertNotIn("Import (Legacy)", tab_titles)
            self.assertNotIn("XML Import V2 (Legacy)", tab_titles)
            self.assertNotIn("📋 Activity", tab_titles)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_toolbox_tab_is_always_immediately_before_settings(self):
        window = build_main_window(startup_tab=0)
        try:
            tab_titles = [window.tabs.tabText(i) for i in range(window.tabs.count())]
            self.assertTrue(hasattr(window, "page_toolbox"))
            self.assertEqual(tab_titles[-2:], ["Toolbox", "⚙ Settings"])
            self.assertIs(window.tabs.widget(window.tabs.count() - 2), window.page_toolbox)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_startup_tab_review_mapping_falls_back_to_tasks_when_review_is_disabled(self):
        window = build_main_window(startup_tab=1)
        try:
            self.assertIs(window.tabs.currentWidget(), window.page_nukedash)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_startup_tab_activity_mapping_falls_back_to_tasks_when_activity_is_disabled(self):
        window = build_main_window(startup_tab=3)
        try:
            self.assertIs(window.tabs.currentWidget(), window.page_nukedash)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_startup_tab_xml_import_mapping_falls_back_to_tasks_when_xml_import_is_disabled(self):
        window = build_main_window(startup_tab=2)
        try:
            self.assertIs(window.tabs.currentWidget(), window.page_nukedash)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()

    def test_optional_pages_can_be_reenabled_from_settings_on_next_launch(self):
        window = build_main_window(
            startup_tab=1,
            extra_settings={
                "enable_assignment_board": True,
                "enable_review_page": True,
                "enable_activity_page": True,
                "enable_import_page": True,
                "enable_xml_import_page": True,
            },
        )
        try:
            tab_titles = [window.tabs.tabText(i) for i in range(window.tabs.count())]
            self.assertIn("Assignment Board", tab_titles)
            self.assertIn("Review", tab_titles)
            self.assertIn("Import (Legacy)", tab_titles)
            self.assertIn("XML Import V2 (Legacy)", tab_titles)
            self.assertIn("📋 Activity", tab_titles)
            self.assertIs(window.tabs.currentWidget(), window.page_review)
        finally:
            window.close()
            window.deleteLater()
            self.app.processEvents()


class MainWindowAssignmentBoardSyncTests(unittest.TestCase):
    def test_saved_edit_survives_board_tab_reactivation_from_nukedash_cache(self):
        board_module = importlib.import_module("page_assignment_board")
        main_module, _fake_modules = import_main_module()
        app = QApplication.instance() or QApplication([])
        source_jobs = [{"id": 1, "title": "Job", "timelines": [{"id": 101, "shots": [
            {"id": 1001, "title": "SH010", "tasks": [
                {"id": 7, "title": "Comp", "artist": None, "status": "in_progress"},
            ]},
        ]}]}]
        harness = types.SimpleNamespace(page_nukedash=types.SimpleNamespace(_jobs_by_id={1: source_jobs[0]}))
        with mock.patch.object(board_module.AssignmentBoardPage, "_load_users", lambda self: None):
            board = board_module.AssignmentBoardPage()
        try:
            board.task_data_changed.connect(
                lambda shot_id, task: main_module.MainWindow._on_assignment_task_changed(harness, shot_id, task)
            )
            board.show()
            board.set_jobs_data(source_jobs)
            app.processEvents()
            board.columns["unassigned"].task_cards[7][1]._apply_updated_task({"id": 7, "title": "Renamed"})
            board.hide()
            board.set_jobs_data(list(harness.page_nukedash._jobs_by_id.values()))
            board.show()
            app.processEvents()
            self.assertEqual(board.columns["unassigned"].task_cards[7][1].btn_task_title.text(), "Renamed")
        finally:
            board.close()
            board.deleteLater()
            app.processEvents()

    def test_board_task_changes_update_snapshot_used_on_tab_activation(self):
        main_module, _fake_modules = import_main_module()
        shot = {"id": 1001, "tasks": [{"id": 7, "title": "Comp", "artist": 10}]}
        nuke_page = types.SimpleNamespace(
            _jobs_by_id={1: {"id": 1, "timelines": [{"shots": [shot]}]}},
            _last_job_sig="old signature",
        )
        harness = types.SimpleNamespace(page_nukedash=nuke_page)
        handler = main_module.MainWindow._on_assignment_task_changed

        handler(harness, 1001, {"id": 7, "title": "Renamed", "artist": 20})
        self.assertEqual(shot["tasks"], [{"id": 7, "title": "Renamed", "artist": 20}])
        self.assertIsNone(nuke_page._last_job_sig)

        handler(harness, 1001, {"id": 8, "title": "Paint", "artist": None})
        self.assertEqual(len(shot["tasks"]), 2)
        handler(harness, 1001, {"id": 7, "deleted": True})
        self.assertEqual(shot["tasks"], [{"id": 8, "title": "Paint", "artist": None}])

    def test_active_job_sync_pushes_jobs_snapshot_to_assignment_board(self):
        main_module, fake_modules = import_main_module()
        with mock.patch.dict(sys.modules, fake_modules, clear=False):
            harness = build_assignment_sync_harness(main_module)
            active_job = harness.page_nukedash._jobs_by_id[2]

            harness._on_active_job_changed_for_assignment(active_job)

            self.assertEqual(
                harness.page_assignment_board.jobs_data_calls[-1][0],
                list(harness.page_nukedash._jobs_by_id.values()),
            )
            self.assertEqual(harness.page_assignment_board.active_job_calls[-1], 2)

    def test_sync_from_nukedash_applies_current_job_and_timeline(self):
        main_module, fake_modules = import_main_module()
        with mock.patch.dict(sys.modules, fake_modules, clear=False):
            harness = build_assignment_sync_harness(main_module)

            harness._sync_assignment_board_from_nukedash()

            self.assertEqual(
                harness.page_assignment_board.jobs_data_calls[-1][0],
                list(harness.page_nukedash._jobs_by_id.values()),
            )
            self.assertEqual(harness.page_assignment_board.active_job_calls[-1], 2)
            self.assertEqual(harness.page_assignment_board.active_timeline_calls[-1], 202)


class MainWindowAssignmentBoardRefreshPauseTests(unittest.TestCase):
    def test_manual_pause_and_drag_pause_are_combined(self):
        main_module, fake_modules = import_main_module()
        with mock.patch.dict(sys.modules, fake_modules, clear=False):
            harness = build_assignment_refresh_harness(main_module)

            harness._on_assignment_auto_refresh_pause_changed(True)
            harness._on_assignment_drag_state_changed(True)
            harness._on_assignment_drag_state_changed(False)
            harness._on_assignment_auto_refresh_pause_changed(False)

            self.assertEqual(harness.page_nukedash.pause_calls, [True, True, True, False])


class NukeDashLoadTimingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.harness = TimingHarness()

    def tearDown(self):
        self.harness.close()
        self.harness.deleteLater()
        self.app.processEvents()

    def test_default_label_is_placeholder(self):
        self.assertEqual(self.harness.label_loaded_time.text(), "Loaded in: --")

    def test_startup_path_formats_elapsed_time_on_job_complete(self):
        with mock.patch.object(page_nukedash.time, "perf_counter", side_effect=[10.0, 25.49]):
            self.harness._start_load_timing("startup")
            self.harness._on_job_load_complete()

        self.assertEqual(self.harness.label_loaded_time.text(), "Loaded in: 15.5s")

    def test_manual_refresh_path_updates_label_after_on_data(self):
        jobs = [{"id": 1, "title": "Job A", "timelines": []}]
        self.harness._jobs_by_id = {1: jobs[0]}
        self.harness._active_job_id = 1

        with mock.patch.object(page_nukedash.time, "perf_counter", side_effect=[100.0, 112.34]):
            self.harness.refresh_clicked()
            self.harness._on_data(jobs)

        self.assertEqual(self.harness._worker.fetch_calls, 1)
        self.assertEqual(self.harness.label_loaded_time.text(), "Loaded in: 12.3s")

    def test_hidden_jobs_are_excluded_only_from_nukedash_combo(self):
        jobs = [
            {"id": 1, "title": "Visible Job", "hidden": False, "timelines": []},
            {"id": 2, "title": "Hidden Job", "hidden": True, "timelines": []},
        ]

        self.harness._on_data(jobs)

        self.assertEqual(self.harness.comboBox_jobs.count(), 1)
        self.assertEqual(self.harness.comboBox_jobs.itemData(0), 1)
        self.assertEqual(set(self.harness._jobs_by_id), {1, 2})
        self.assertEqual(self.harness.jobs_data_updated.emitted[-1][0], jobs)

    def test_show_hidden_jobs_toggle_keeps_active_job_and_enables_hidden_choices(self):
        jobs = [dict(id=1, title='Visible', hidden=False, timelines=[]),
                dict(id=2, title='Hidden', hidden=True, timelines=[])]
        self.harness._active_job_id = 1
        self.harness._on_data(jobs)
        self.harness.set_show_hidden_jobs(True)
        combo = self.harness.comboBox_jobs
        self.assertEqual(combo.currentData(), 1)
        self.assertTrue(combo.model().item(combo.findData(2)).isEnabled())
        self.harness._remove_retained_hidden_job_options(1)
        self.assertGreaterEqual(combo.findData(2), 0)
        self.harness._active_job_id = 2
        self.harness.set_show_hidden_jobs(False)
        self.assertEqual(combo.currentData(), 2)
        self.assertFalse(combo.model().item(combo.findData(2)).isEnabled())
        self.harness._remove_retained_hidden_job_options(1)
        self.assertEqual(combo.findData(2), -1)

    def test_show_hidden_jobs_allows_restoring_hidden_job_on_startup(self):
        self.harness._show_hidden_jobs = True
        self.harness._active_job_id = None
        self.harness._settings_manager = FakeSettingsManager(
            extra_settings={'remember_last_session': True, 'last_job_id': 2})
        jobs = [dict(id=1, title='Visible', hidden=False, timelines=[]),
                dict(id=2, title='Hidden', hidden=True, timelines=[])]
        self.harness._on_data(jobs)
        self.assertEqual(self.harness.comboBox_jobs.currentData(), 2)
        self.assertTrue(self.harness.comboBox_jobs.model().item(1).isEnabled())

    def test_active_hidden_job_is_retained_disabled_until_switch(self):
        jobs = [
            {"id": 1, "title": "Visible Job", "hidden": False, "timelines": []},
            {"id": 2, "title": "Hidden Job", "hidden": True, "timelines": []},
        ]
        self.harness._active_job_id = 2

        self.harness._on_data(jobs)

        hidden_index = self.harness.comboBox_jobs.findData(2)
        self.assertGreaterEqual(hidden_index, 0)
        self.assertEqual(self.harness.comboBox_jobs.currentData(), 2)
        self.assertEqual(self.harness.comboBox_jobs.itemText(hidden_index), "Hidden Job (Hidden)")
        self.assertFalse(self.harness.comboBox_jobs.model().item(hidden_index).isEnabled())

        self.harness._remove_retained_hidden_job_options(selected_job_id=1)

        self.assertEqual(self.harness.comboBox_jobs.count(), 1)
        self.assertEqual(self.harness.comboBox_jobs.currentData(), 1)
        self.assertEqual(self.harness.comboBox_jobs.findData(2), -1)

    def test_hidden_saved_job_is_not_restored_on_startup(self):
        jobs = [
            {"id": 1, "title": "Visible Job", "hidden": False, "timelines": []},
            {"id": 2, "title": "Hidden Job", "hidden": True, "timelines": []},
        ]
        self.harness._active_job_id = None
        self.harness._settings_manager = FakeSettingsManager(
            extra_settings={"remember_last_session": True, "last_job_id": 2}
        )

        with mock.patch.object(page_nukedash.QTimer, "singleShot"):
            self.harness._on_data(jobs)

        self.assertEqual(self.harness.comboBox_jobs.count(), 1)
        self.assertEqual(self.harness.comboBox_jobs.currentData(), 1)
        self.assertEqual(self.harness._pending_job["id"], 1)

    def test_startup_with_only_hidden_jobs_leaves_combo_empty(self):
        jobs = [
            {"id": 2, "title": "Hidden Job", "hidden": True, "timelines": []},
        ]
        self.harness._active_job_id = None

        self.harness._on_data(jobs)

        self.assertEqual(self.harness.comboBox_jobs.count(), 0)
        self.assertEqual(set(self.harness._jobs_by_id), {2})
        self.assertEqual(self.harness.jobs_data_updated.emitted[-1][0], jobs)

    def test_job_switch_path_updates_label_after_job_load_complete(self):
        with mock.patch.object(page_nukedash.time, "perf_counter", side_effect=[5.0, 8.24]):
            self.harness._start_load_timing("job_switch")
            self.harness._on_job_load_complete()

        self.assertEqual(self.harness.label_loaded_time.text(), "Loaded in: 3.2s")

    def test_timeline_switch_does_not_change_loaded_time_label(self):
        self.harness._set_loaded_time_text("9.9s")
        self.harness._on_timeline_tab_changed(0)

        self.assertEqual(self.harness.label_loaded_time.text(), "Loaded in: 9.9s")

    def test_error_path_sets_failed_status(self):
        with mock.patch.object(page_nukedash.time, "perf_counter", return_value=1.0):
            self.harness._start_load_timing("manual_refresh")

        self.harness._on_error("boom")

        self.assertEqual(self.harness.label_loaded_time.text(), "Loaded in: failed")

    def test_manual_refresh_does_not_start_project_switch_profiler(self):
        self.harness._set_project_load_profiler_enabled(True)
        self.harness.refresh_clicked()

        self.assertFalse(self.harness._project_load_profiler.has_active_session())
        self.assertEqual(self.harness.report_lines, [])

    def test_timeline_switch_does_not_emit_project_switch_report(self):
        self.harness._set_project_load_profiler_enabled(True)
        self.harness._on_timeline_tab_changed(0)

        self.assertEqual(self.harness.report_lines, [])

    def test_project_switch_profiler_emits_report_once_when_enabled(self):
        self.harness._set_project_load_profiler_enabled(True)
        self.harness._start_project_switch_profile({"id": 9, "title": "Job Nine"})
        self.harness._project_load_profiler.record_wall_duration("job_lookup", 0.25)
        self.harness._project_load_profiler.record_wall_duration("timeline_build", 0.75)
        self.harness._project_load_profiler.record_work_duration(
            "shot_card_create", 1.50, count=3
        )
        self.harness._complete_project_switch_profile()

        header_lines = [
            line for line in self.harness.report_lines if "status=success" in line
        ]
        self.assertEqual(len(header_lines), 1)
        self.assertIn("job=Job Nine", header_lines[0])
        self.assertFalse(self.harness._project_load_profiler.has_active_session())

    def test_failed_project_switch_profiler_emits_failed_report(self):
        self.harness._set_project_load_profiler_enabled(True)
        self.harness._start_project_switch_profile({"id": 3, "title": "Job Three"})
        self.harness._fail_project_switch_profile("boom")

        header_lines = [
            line for line in self.harness.report_lines if "status=failed" in line
        ]
        self.assertEqual(len(header_lines), 1)
        self.assertIn("reason=boom", header_lines[0])


class NukeDashChunkedJobLoadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_start_job_loading_creates_all_shot_cards_in_initial_chunked_pass(self):
        harness = ChunkedJobLoadHarness()
        job_data = {
            "id": 101,
            "title": "Job A",
            "timelines": [
                {
                    "id": 501,
                    "title": "Timeline 1",
                    "shots": [
                        {"id": 11, "title": "Shot 11", "tasks": []},
                        {"id": 12, "title": "Shot 12", "tasks": []},
                        {"id": 13, "title": "Shot 13", "tasks": []},
                    ],
                }
            ],
        }
        try:
            with mock.patch.object(page_nukedash.widgets, "ShotCard", MinimalLoadingShotCard):
                harness._start_job_loading(job_data)

            self.assertEqual(harness.timelines_tabs.count(), 1)
            timeline_widget = harness.timelines_tabs.widget(0)
            self.assertIsNotNone(timeline_widget)

            shot_names = []
            for index in range(timeline_widget.shots_layout.count()):
                item = timeline_widget.shots_layout.itemAt(index)
                widget = item.widget() if item else None
                if widget is not None:
                    shot_names.append(widget.objectName())

            self.assertEqual(shot_names, ["shot-11", "shot-12", "shot-13"])
        finally:
            harness.close()
            harness.deleteLater()
            self.app.processEvents()


class NukeDashSilentRefreshOrderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_silent_update_job_passes_sorted_order_to_existing_timeline_refresh(self):
        timeline_widget = RecordingTimelineWidget("timeline-501")
        harness = SilentUpdateHarness(timeline_widget)
        job_data = {
            "id": 101,
            "title": "Job A",
            "timelines": [
                {
                    "id": 501,
                    "title": "Timeline 1",
                    "shots": [
                        {"id": 11, "title": "Alpha", "tasks": []},
                        {"id": 12, "title": "Gamma", "tasks": []},
                        {"id": 13, "title": "Beta", "tasks": []},
                    ],
                }
            ],
        }
        try:
            harness._silent_update_job(job_data)
            self.assertEqual(
                timeline_widget.update_calls[-1][1],
                ["shot-12", "shot-13", "shot-11"],
            )
        finally:
            harness.close()
            harness.deleteLater()
            self.app.processEvents()

    def test_silent_update_job_keeps_real_timeline_widget_sorted_without_followup_pass(self):
        initial_timeline = {
            "id": 501,
            "title": "Timeline 1",
            "shots": [
                {"id": 11, "title": "Alpha", "tasks": []},
                {"id": 12, "title": "Beta", "tasks": []},
                {"id": 13, "title": "Gamma", "tasks": []},
            ],
        }
        job_data = {
            "id": 101,
            "title": "Job A",
            "timelines": [initial_timeline],
        }
        with mock.patch.object(page_nukedash.widgets, "ShotCard", MinimalLoadingShotCard):
            timeline_widget = page_nukedash.widgets.TimelineFrame(
                initial_timeline,
                show_hidden=False,
                layout_mode="grid",
                card_spacing=8,
                compact_mode=False,
                task_style="card",
                api=mock.Mock(),
                folders=mock.Mock(),
            )
            harness = SilentUpdateHarness(timeline_widget)
            try:
                harness._silent_update_job(job_data)

                shot_names = []
                for index in range(timeline_widget.shots_layout.count()):
                    item = timeline_widget.shots_layout.itemAt(index)
                    widget = item.widget() if item else None
                    if widget is not None:
                        shot_names.append(widget.objectName())

                self.assertEqual(shot_names, ["shot-13", "shot-12", "shot-11"])
            finally:
                harness.close()
                harness.deleteLater()
                timeline_widget.deleteLater()
                self.app.processEvents()


class NukeDashFilePollTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_poll_continues_after_share_login_failure_and_retries_shot(self):
        with tempfile.TemporaryDirectory() as directory:
            shot = Path(directory) / "umbrella010"
            comp = shot / "renders" / "comp"
            comp.mkdir(parents=True)
            movie = comp / "umbrella010_v001.mov"
            movie.touch()
            denied = PollTrackingShotCard(1, str(shot))
            other = PollTrackingShotCard(2, str(Path(directory) / "other"))
            harness = FilePollHarness([PollTimelineWidget([denied, other])])
            self.addCleanup(harness.deleteLater)
            self.addCleanup(harness.close)
            harness.filesIO = filesIO.Folders()
            stat = Path.stat

            def fail_comp_stat(path, *args, **kwargs):
                if path == comp:
                    raise OSError(1326, "Logon failure")
                return stat(path, *args, **kwargs)

            with mock.patch("render_detection.report_loaded_shot"):
                with mock.patch.object(Path, "stat", fail_comp_stat):
                    harness._poll_visible_shot_card_file_state_batch()
                    harness._poll_visible_shot_card_file_state_batch()
                    self.assertEqual(denied.snapshots, [])
                    self.assertEqual(len(other.snapshots), 1)
                    harness._shot_card_api.update_shot.assert_not_called()
                harness._poll_visible_shot_card_file_state_batch()
                self.assertEqual(denied.snapshots[0].render_path, str(movie))

    def test_file_poll_batches_visible_cards_on_current_timeline_only(self):
        timeline_one_cards = [
            PollTrackingShotCard(1, "/tmp/shot001"),
            PollTrackingShotCard(2, "/tmp/shot002"),
            PollTrackingShotCard(3, "/tmp/shot003"),
        ]
        timeline_two_cards = [
            PollTrackingShotCard(4, "/tmp/shot004"),
        ]
        harness = FilePollHarness(
            [
                PollTimelineWidget(timeline_one_cards),
                PollTimelineWidget(timeline_two_cards),
            ]
        )
        harness.filesIO.scan_shot_file_state.side_effect = (
            lambda shot_dir: filesIO.ShotFileStateSnapshot(shot_dir=shot_dir)
        )
        harness.filesIO.convert_path.side_effect = lambda path: path
        harness._shot_card_api.base_url = "http://backend/api/"
        reporter_patch = mock.patch("render_detection.report_loaded_shot")
        report = reporter_patch.start()
        self.addCleanup(reporter_patch.stop)
        try:
            harness._poll_visible_shot_card_file_state_batch()
            harness._poll_visible_shot_card_file_state_batch()
            harness._poll_visible_shot_card_file_state_batch()

            scanned_dirs = [
                call.args[0] for call in harness.filesIO.scan_shot_file_state.call_args_list
            ]
            self.assertEqual(scanned_dirs[:3], ["/tmp/shot001", "/tmp/shot002", "/tmp/shot003"])
            self.assertNotIn("/tmp/shot004", scanned_dirs)
            self.assertEqual([call.args[1] for call in report.call_args_list], [1, 2, 3])
            self.assertEqual(report.call_args_list[0].args,
                             ("http://backend/api/", 1, Path("/tmp/shot001/renders/comp")))
        finally:
            harness.close()
            harness.deleteLater()
            self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
