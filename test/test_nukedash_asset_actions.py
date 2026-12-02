from __future__ import annotations

import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

PYQT_FRONTEND_DIR = Path(__file__).resolve().parents[1]
if str(PYQT_FRONTEND_DIR) not in sys.path:
    sys.path.insert(0, str(PYQT_FRONTEND_DIR))

from PyQt6.QtWidgets import QApplication, QComboBox, QMainWindow, QPushButton, QTabWidget, QToolButton, QVBoxLayout, QWidget

import page_nukedash


class FakeFolders:
    def __init__(self):
        self.opened_paths: list[str] = []

    def convert_path(self, file_path: str) -> str:
        return str(file_path)

    def openFileLocation(self, file_path: str) -> None:
        self.opened_paths.append(str(file_path))


class TimelineWidget(QWidget):
    def __init__(self, timeline_data: dict, parent=None):
        super().__init__(parent)
        self._last_timeline = timeline_data


class AssetsHarness(QMainWindow):
    _legacy_timeline_assets_dir = page_nukedash.page_nukedash._legacy_timeline_assets_dir
    _resolved_job_matchmove_dir = page_nukedash.page_nukedash._resolved_job_matchmove_dir
    _set_job_matchmove_state = page_nukedash.page_nukedash._set_job_matchmove_state
    _refresh_job_matchmove_state = page_nukedash.page_nukedash._refresh_job_matchmove_state
    _active_job_data = page_nukedash.page_nukedash._active_job_data
    _active_timeline_data = page_nukedash.page_nukedash._active_timeline_data
    _path_from_base_path = page_nukedash.page_nukedash._path_from_base_path
    _first_shot_dir_for_timeline = page_nukedash.page_nukedash._first_shot_dir_for_timeline
    _first_shot_dir_for_job = page_nukedash.page_nukedash._first_shot_dir_for_job
    _infer_vfx_root_from_shot_dir = page_nukedash.page_nukedash._infer_vfx_root_from_shot_dir
    _job_uses_timeline_directories = page_nukedash.page_nukedash._job_uses_timeline_directories
    _resolve_job_assets_dir = page_nukedash.page_nukedash._resolve_job_assets_dir
    _resolve_timeline_assets_dir = page_nukedash.page_nukedash._resolve_timeline_assets_dir
    _resolved_timeline_matchmove_dir = page_nukedash.page_nukedash._resolved_timeline_matchmove_dir
    _set_timeline_matchmove_state = page_nukedash.page_nukedash._set_timeline_matchmove_state
    _refresh_timeline_matchmove_state = page_nukedash.page_nukedash._refresh_timeline_matchmove_state
    _set_assets_button_state = page_nukedash.page_nukedash._set_assets_button_state
    _update_assets_action_buttons = page_nukedash.page_nukedash._update_assets_action_buttons
    _open_assets_directory = page_nukedash.page_nukedash._open_assets_directory
    _on_open_timeline_assets_clicked = page_nukedash.page_nukedash._on_open_timeline_assets_clicked
    _on_open_job_assets_clicked = page_nukedash.page_nukedash._on_open_job_assets_clicked

    def __init__(self, job_data: dict | None = None, current_timeline_index: int = 0):
        super().__init__()

        central = QWidget(self)
        layout = QVBoxLayout(central)
        self.setCentralWidget(central)

        self.comboBox_jobs = QComboBox(central)
        self.btn_open_timeline_assets = QToolButton(central)
        self.btn_open_timeline_assets.setText("Timeline Assets")
        self.btn_open_job_assets = QPushButton("Job Assets", central)
        self.timelines_tabs = QTabWidget(central)

        layout.addWidget(self.comboBox_jobs)
        layout.addWidget(self.btn_open_timeline_assets)
        layout.addWidget(self.btn_open_job_assets)
        layout.addWidget(self.timelines_tabs)

        self.filesIO = FakeFolders()
        self._jobs_by_id = {}
        self._active_job_id = None
        self._pending_job_data = None

        if job_data:
            self._jobs_by_id[job_data["id"]] = job_data
            self._active_job_id = job_data["id"]
            self.comboBox_jobs.addItem(job_data.get("title", "Job"), job_data["id"])
            for timeline in job_data.get("timelines", []) or []:
                self.timelines_tabs.addTab(
                    TimelineWidget(timeline, self.timelines_tabs),
                    timeline.get("title", "Timeline"),
                )
            if 0 <= current_timeline_index < self.timelines_tabs.count():
                self.timelines_tabs.setCurrentIndex(current_timeline_index)


class NukeDashAssetActionsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls._app = QApplication.instance() or QApplication([])

    def test_basic_ui_includes_asset_buttons_row(self):
        tree = ET.parse(PYQT_FRONTEND_DIR / "basic.ui")
        widget_names = {element.get("name") for element in tree.iter() if element.get("name")}
        timeline_button = next(
            element
            for element in tree.iter("widget")
            if element.get("name") == "btn_open_timeline_assets"
        )
        job_button = next(
            element
            for element in tree.iter("widget")
            if element.get("name") == "btn_open_job_assets"
        )

        self.assertIn("assets_actions_row", widget_names)
        self.assertIn("btn_open_timeline_assets", widget_names)
        self.assertIn("btn_open_job_assets", widget_names)
        self.assertEqual(timeline_button.get("class"), "QToolButton")
        self.assertEqual(job_button.get("class"), "QToolButton")

    def test_resolves_job_and_timeline_assets_from_active_timeline_shot(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            base_root = Path(temp_dir) / "PROJECT" / "VFX"
            job_data = {
                "id": 1,
                "title": "PROJECT",
                "timelines": [
                    {
                        "id": 10,
                        "title": "Edit_A",
                        "shots": [{"id": 100, "base_path": str(base_root / "Edit_A" / "SHOT010")}],
                    },
                    {
                        "id": 11,
                        "title": "Edit_B",
                        "shots": [{"id": 101, "base_path": str(base_root / "Edit_B" / "SHOT020")}],
                    },
                ],
            }

            harness = AssetsHarness(job_data, current_timeline_index=0)

            self.assertEqual(
                harness._resolve_timeline_assets_dir(),
                base_root / "Edit_A" / "timeline_assets",
            )
            self.assertEqual(harness._resolve_job_assets_dir(), base_root / "job_assets")

    def test_resolves_timeline_assets_for_empty_timeline_from_job_structure(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            base_root = Path(temp_dir) / "PROJECT" / "VFX"
            job_data = {
                "id": 1,
                "title": "PROJECT",
                "timelines": [
                    {
                        "id": 10,
                        "title": "Edit_A",
                        "shots": [{"id": 100, "base_path": str(base_root / "Edit_A" / "SHOT010")}],
                    },
                    {
                        "id": 11,
                        "title": "Edit_B",
                        "shots": [],
                    },
                ],
            }

            harness = AssetsHarness(job_data, current_timeline_index=1)

            self.assertEqual(
                harness._resolve_timeline_assets_dir(),
                base_root / "Edit_B" / "timeline_assets",
            )

    def test_disables_timeline_button_when_job_has_no_timeline_directories(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            base_root = Path(temp_dir) / "PROJECT" / "VFX"
            job_data = {
                "id": 1,
                "title": "PROJECT",
                "timelines": [
                    {
                        "id": 10,
                        "title": "Main",
                        "shots": [{"id": 100, "base_path": str(base_root / "SHOT010")}],
                    }
                ],
            }

            harness = AssetsHarness(job_data, current_timeline_index=0)
            harness._update_assets_action_buttons()

            self.assertFalse(harness.btn_open_timeline_assets.isEnabled())
            self.assertTrue(harness.btn_open_job_assets.isEnabled())
            self.assertEqual(
                harness.btn_open_job_assets.property("folder_path"),
                str(base_root / "job_assets"),
            )

    def test_asset_buttons_recover_after_share_login_failure(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            timeline = Path(temp_dir) / "VFX" / "Edit_A"
            (timeline / "timeline_assets").mkdir(parents=True)
            job = {"id": 1, "timelines": [{"title": "Edit_A", "shots": [
                {"base_path": str(timeline / "SHOT010")}
            ]}]}
            harness = AssetsHarness(job)
            harness._update_assets_action_buttons()
            with patch.object(Path, "stat", side_effect=OSError(1326, "Logon failure")):
                harness._update_assets_action_buttons()
                self.assertFalse(harness.btn_open_timeline_assets.isEnabled())
                self.assertFalse(harness.btn_open_job_assets.isEnabled())
            harness._update_assets_action_buttons()
            self.assertTrue(harness.btn_open_timeline_assets.isEnabled())
            self.assertTrue(harness.btn_open_job_assets.isEnabled())

    def test_timeline_matchmove_state_updates_when_switching_timelines(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            base_root = Path(temp_dir) / "PROJECT" / "VFX"
            edit_a_shot = base_root / "Edit_A" / "SHOT010"
            edit_b_shot = base_root / "Edit_B" / "SHOT020"
            edit_a_shot.mkdir(parents=True)
            edit_b_shot.mkdir(parents=True)
            work_dir = base_root / "Edit_A" / "Timeline_Assets" / "matchmove" / "work"
            work_dir.mkdir(parents=True)
            (work_dir / "Edit_A_matchmove_v001.3de").write_text("")
            job_data = {
                "id": 1,
                "title": "PROJECT",
                "timelines": [
                    {
                        "id": 10,
                        "title": "Edit_A",
                        "shots": [{"id": 100, "base_path": str(edit_a_shot)}],
                    },
                    {
                        "id": 11,
                        "title": "Edit_B",
                        "shots": [{"id": 101, "base_path": str(edit_b_shot)}],
                    },
                ],
            }
            harness = AssetsHarness(job_data, current_timeline_index=0)

            harness._update_assets_action_buttons()
            self.assertEqual(
                harness.btn_open_timeline_assets.text(),
                "Timeline Assets · 3DE",
            )

            harness.timelines_tabs.setCurrentIndex(1)
            harness._update_assets_action_buttons()
            self.assertEqual(harness.btn_open_timeline_assets.text(), "Timeline Assets")

            harness._update_assets_action_buttons(loading=True)
            self.assertFalse(harness.btn_open_timeline_assets.isEnabled())
            self.assertEqual(
                harness.btn_open_timeline_assets.property("has_matchmove"),
                "false",
            )

    def test_job_assets_warns_when_job_has_moved(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            job = Path(tmpdir) / "PROJECT"
            shot = job / "VFX" / "Edit_A" / "SHOT010"
            shot.mkdir(parents=True)
            harness = AssetsHarness({
                "id": 1,
                "timelines": [{"shots": [{"base_path": str(shot)}]}],
            })
            job.rename(job.with_name("archived"))

            with patch.object(page_nukedash.QMessageBox, "warning") as warning:
                harness._on_open_job_assets_clicked()

            warning.assert_called_once()
            self.assertIn("archived or moved", warning.call_args.args[2])
            self.assertIn(str(job), warning.call_args.args[2])
            self.assertFalse(job.exists())
            self.assertFalse(harness.filesIO.opened_paths)

    def test_offline_load_can_be_ignored_or_retried_after_restore(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir) / "PROJECT"
            job = {"id": 1, "title": "Demo", "timelines": [
                {"shots": [{"base_path": str(root / "VFX" / "edit" / "shot")}]}]}
            harness = AssetsHarness(job)
            box = page_nukedash.QMessageBox
            for choice in (box.StandardButton.Ignore, box.StandardButton.Retry):
                page_nukedash._warn_if_job_offline(harness, job)
                dialog = next(d for d in harness.findChildren(box) if d.isVisible())
                self.assertIn("Demo", dialog.text())
                self.assertIn(str(root), dialog.informativeText())
                self.assertFalse(root.exists())
                if choice == box.StandardButton.Retry:
                    dialog.button(choice).click()
                    dialog = next(d for d in harness.findChildren(box) if d.isVisible())
                    self.assertFalse(root.exists())
                    root.mkdir()
                dialog.button(choice).click()
                self.assertFalse(any(d.isVisible() for d in harness.findChildren(box)))
                self.assertEqual(harness._active_job_id, 1)
            page_nukedash._warn_if_job_offline(harness, job)
            self.assertFalse(any(d.isVisible() for d in harness.findChildren(box)))

    def test_open_handlers_create_and_open_asset_directories(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            base_root = Path(temp_dir) / "PROJECT" / "VFX"
            shot_dir = base_root / "Edit_A" / "SHOT010"
            shot_dir.mkdir(parents=True, exist_ok=True)
            job_data = {
                "id": 1,
                "title": "PROJECT",
                "timelines": [
                    {
                        "id": 10,
                        "title": "Edit_A",
                        "shots": [{"id": 100, "base_path": str(shot_dir)}],
                    }
                ],
            }

            harness = AssetsHarness(job_data, current_timeline_index=0)

            timeline_assets_dir = base_root / "Edit_A" / "timeline_assets"
            job_assets_dir = base_root / "job_assets"
            timeline_assets_dir.mkdir(parents=True)

            harness._on_open_timeline_assets_clicked()
            harness._on_open_job_assets_clicked()

            self.assertTrue(timeline_assets_dir.is_dir())
            self.assertTrue(job_assets_dir.is_dir())
            self.assertEqual(
                harness.filesIO.opened_paths,
                [str(timeline_assets_dir), str(job_assets_dir)],
            )


if __name__ == "__main__":
    unittest.main()
