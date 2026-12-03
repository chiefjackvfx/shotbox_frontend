"""Native MIME contract, using real Qt MIME objects and isolated local files."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PyQt6.QtCore import QMimeData, QUrl

from app_cache import cache_directory, temporary_cache_task
from job_board_mime import drop_file
from path_mapping import PathMapping


class DropFileTests(unittest.TestCase):
    @temporary_cache_task
    def run(self, result=None):
        return super().run(result)

    def setUp(self):
        directory = tempfile.TemporaryDirectory(dir=cache_directory("temp"))
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.file = self.root / "render #1 ü.1001.exr"
        self.file.touch()

    def mime(self, *urls):
        mime = QMimeData()
        mime.setUrls(list(urls))
        return mime

    def test_single_local_file_and_exact_uri_payload(self):
        url = QUrl.fromLocalFile(str(self.file))
        mime = self.mime(url)
        self.assertEqual(mime.formats(), ["text/uri-list"])
        self.assertEqual(bytes(mime.data("text/uri-list")),
                         bytes(url.toEncoded()) + b"\r\n")
        self.assertEqual(drop_file(mime), self.file)
        self.assertTrue(drop_file(mime).is_absolute())

    def test_reject_nonlocal_ambiguous_and_nonfiles(self):
        good = QUrl.fromLocalFile(str(self.file))
        for urls in [[], [good, good], [good, QUrl("https://example.org/a.exr")],
                     [QUrl("https://example.org/a.exr")],
                     [QUrl("file://server/share/a.exr")],
                     [QUrl("file://localhost" + str(self.file))],
                     [QUrl("file:relative.exr")],
                     [QUrl.fromLocalFile(str(self.root))],
                     [QUrl.fromLocalFile(str(self.root / "missing.exr"))]]:
            with self.subTest(urls=urls):
                self.assertIsNone(drop_file(self.mime(*urls)))

    def test_web_drag_can_pass_to_renderer_without_granting_local_files(self):
        from job_board_mime import renderer_web_drop
        for url in ('https://example.org/reference.png', 'data:image/png;base64,AA=='):
            mime = self.mime(QUrl(url))
            mime.setHtml('<img>')
            self.assertTrue(renderer_web_drop(mime))
            mime.setUrls([QUrl(url), QUrl.fromLocalFile(str(self.file))])
            self.assertFalse(renderer_web_drop(mime))
        self.assertFalse(renderer_web_drop(self.mime(QUrl('shotbox-reveal:/file.png'))))
        self.assertFalse(renderer_web_drop(self.mime(QUrl.fromLocalFile(str(self.file)))))

    def test_reject_traversal_query_fragment_and_controls(self):
        uri = QUrl.fromLocalFile(str(self.file)).toString(QUrl.ComponentFormattingOption.FullyEncoded)
        for value in [uri + "?x=1", uri + "#fragment",
                      uri.replace(self.file.name.split()[0], "%00render", 1),
                      self.root.as_uri() + "/../" + self.root.name + "/" + self.file.name,
                      self.root.as_uri() + "/%2e%2e/" + self.root.name + "/" + self.file.name,
                      self.root.as_uri() + "/%5c..%5crender.exr"]:
            with self.subTest(value=value):
                self.assertIsNone(drop_file(self.mime(QUrl(value))))

    def test_confirmed_internal_sources_are_not_render_files(self):
        # page_assignment_board.py:159-162; time_block_planner.py:281,684,760.
        for kind, data in [("application/x-shotbox-task", b"7"),
                           ("application/x-task", b'{"id":7,"output_path":"/tmp/render.exr"}'),
                           ("application/x-lunch", b"lunch"),
                           ("application/x-qabstractitemmodeldatalist", b"\x80\x04pickle"),
                           ("application/json", b'{"path":"/tmp/render.exr"}'),
                           ("text/plain", str(self.file).encode()),
                           ("text/html", b'<img src="file:///tmp/render.exr">')]:
            with self.subTest(kind=kind):
                mime = QMimeData()
                mime.setData(kind, data)
                self.assertIsNone(drop_file(mime))

    def test_known_alias_only(self):
        mapping = PathMapping(("Z:/PROJECTS",), (str(self.root),), ("/Volumes/projects/PROJECTS",))
        with patch("path_mapping.PATH_MAPPINGS", (mapping,)):
            self.assertEqual(drop_file(self.mime(QUrl.fromLocalFile("Z:/PROJECTS/" + self.file.name))), self.file)
            for path in ["Z:/PROJECTS-other/" + self.file.name,
                         "Y:/PROJECTS/" + self.file.name,
                         "Z:/PROJECTS/../" + self.file.name]:
                self.assertIsNone(drop_file(self.mime(QUrl.fromLocalFile(path))))

    def test_malformed_uri_list_and_oversized_payload(self):
        for data in [b"", b"not a URL", b"file:///one\r\nnot a URL",
                     b"x" * 65537]:
            mime = QMimeData()
            mime.setData("text/uri-list", data)
            self.assertIsNone(drop_file(mime))

    def test_special_file_and_broken_symlink(self):
        broken = self.root / "broken"
        broken.symlink_to(self.root / "missing")
        self.assertIsNone(drop_file(self.mime(QUrl.fromLocalFile(str(broken)))))
        if hasattr(os, "mkfifo"):
            fifo = self.root / "fifo"
            os.mkfifo(fifo)
            self.assertIsNone(drop_file(self.mime(QUrl.fromLocalFile(str(fifo)))))


if __name__ == "__main__":
    unittest.main()
