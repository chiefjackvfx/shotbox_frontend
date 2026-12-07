import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from PyQt6.QtCore import QUrl
import job_board


class BoundFiles(unittest.TestCase):
    def test_windows_board_uses_share_when_drive_is_unmapped(self):
        with patch.dict(job_board.os.environ, clear=True), patch.object(job_board.platform, "system", return_value="Windows"):
            with patch.object(Path, "is_dir", return_value=False):
                self.assertEqual(job_board.board_projects_root(), Path(job_board.PROJECTS_UNC_ROOT))
            with patch.object(Path, "is_dir", return_value=True):
                self.assertEqual(job_board.board_projects_root(), Path(job_board.PROJECTS_DRIVE_ROOT))
            with patch.dict(job_board.os.environ, SHOTBOX_BOARD_PROJECT_ROOT="Y:/studio"):
                self.assertEqual(job_board.board_projects_root(), Path("Y:/studio"))

    def test_only_actual_files_under_bound_direct_child(self):
        with tempfile.TemporaryDirectory() as tmp:
            projects = Path(tmp)
            job = projects / 'real job'
            job.mkdir()
            file = job / 'render #1.exr'
            file.touch()
            outside = projects / 'elsewhere'
            outside.touch()
            (job / 'link').symlink_to(outside)
            (projects / 'other').symlink_to(job)
            for binding, rel, expected in [
                    ('real job', file.name, file), (None, file.name, None),
                    ('other', file.name, None), ('../real job', file.name, None),
                    ('real job', '../elsewhere', None), ('real job', 'link', None),
                    ('real job', str(outside), None), ('real job', '.', None),
                    ('real job', 'missing', None)]:
                with self.subTest(binding=binding, rel=rel):
                    self.assertEqual(job_board.bound_file(projects, binding, rel), expected)

    def test_reveal_url_is_one_encoded_relative_path(self):
        for url, result in [('shotbox-reveal:/a%2Fb%20%23.exr','a/b #.exr'),
                            ('shotbox-reveal://other/a',None), ('shotbox-reveal:/a?x',None),
                            ('shotbox-reveal:/%2E%2E%2Fa',None), ('shotbox-reveal:/%2Fa',None),
                            ('shotbox-reveal:/c%3A/foo',None), ('shotbox-reveal:/a%5Cb',None)]:
            with self.subTest(url=url):
                self.assertEqual(job_board.reveal_relative(QUrl(url)),result)
