import hashlib
import io
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
import app_cache
import model_library as lib


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(app_cache, "CACHE_ROOT", tmp_path / ".cache")
    monkeypatch.setattr(lib, "preferences_file", lambda: tmp_path / "prefs.json")
    monkeypatch.setenv("TORCH_HOME", str(tmp_path / "torch"))
    root = tmp_path / "Downloads"
    lib.save_location(root)
    data = b"small model checkpoint"
    model = lib.Model(
        "probe",
        "probe.pt",
        len(data),
        hashlib.sha256(data).hexdigest(),
        "https://example.invalid/probe.pt",
        "depth-pro-2",
    )
    monkeypatch.setitem(lib.MODELS, model.key, model)
    return model, data, root


def test_existing_locations_corrupt_file_and_cache_clear(library, tmp_path):
    model, data, root = library
    shared = tmp_path / "shared" / "hub" / "checkpoints"
    shared.mkdir(parents=True)
    path = shared / model.name
    path.write_bytes(data)
    path.chmod(0o444)
    lib.save_location(shared.parents[1], additional=True)
    assert lib.resolve([model.key]) == {model.key: str(path)}
    app_cache.clear_cache_files()
    assert lib.resolve([model.key]) == {model.key: str(path)}
    assert not root.exists()
    path.chmod(0o644)
    path.write_bytes(b"x" * len(data))
    assert lib.resolve([model.key]) == {}


class Response(io.BytesIO):
    def __init__(self, data, offset=0):
        super().__init__(data[offset:])
        self.status = 206 if offset else 200
        self.headers = {"Content-Range": f"bytes {offset}-{len(data) - 1}/{len(data)}"}


def test_cancel_resume_and_concurrent_downloads(library, monkeypatch):
    model, data, root = library
    requests = []

    def open_file(request, timeout):
        offset = int(request.headers.get("Range", "bytes=0-")[6:-1])
        requests.append(offset)
        return Response(data, offset)

    monkeypatch.setattr(lib, "urlopen", open_file)
    monkeypatch.setattr(lib, "BLOCK", 4)
    cancel = threading.Event()

    def stop(_label, current, _total):
        if current == 4:
            cancel.set()

    with pytest.raises(InterruptedError):
        lib.download(model, root, cancel, stop)
    assert not (root / model.directory / model.name).exists()
    cancel.clear()
    with ThreadPoolExecutor(max_workers=2) as pool:
        jobs = [
            pool.submit(lib.download, model, root, cancel, lambda *_: None)
            for _ in range(2)
        ]
        assert all(Path(job.result()).read_bytes() == data for job in jobs)
    assert requests == [0, 4]


def test_corrupt_download_and_library_change(library, tmp_path, monkeypatch):
    model, data, root = library
    monkeypatch.setattr(lib, "urlopen", lambda *a, **kw: Response(b"x" * len(data)))
    with pytest.raises(ValueError, match="Checksum"):
        lib.download(model, root, threading.Event(), lambda *_: None)
    assert not list(root.rglob("*.part"))
    folder = root / model.directory
    (folder / model.name).write_bytes(data)
    assert lib.resolve([model.key])
    lib.save_location(tmp_path / "other")
    assert lib.resolve([model.key]) == {}


def test_dialog_requests_only_missing_files(library, monkeypatch):
    from PyQt6.QtWidgets import QApplication, QMessageBox
    from model_dialog import ensure_models

    app = QApplication.instance() or QApplication([])
    model, data, root = library
    monkeypatch.setattr(lib, "urlopen", lambda *a, **kw: Response(data))
    prompts = []

    def accept(parent, title, message, *args):
        prompts.append(message)
        return QMessageBox.StandardButton.Yes

    monkeypatch.setattr(QMessageBox, "question", accept)
    from dataclasses import replace

    installed = replace(model, key="installed", file="existing.pt")
    monkeypatch.setitem(lib.MODELS, installed.key, installed)
    directory = root / installed.directory
    directory.mkdir(parents=True)
    (directory / installed.name).write_bytes(data)
    keys = [installed.key, model.key]
    first = ensure_models(keys)
    assert Path(first[model.key]).read_bytes() == data
    assert ensure_models(keys) == first
    assert len(prompts) == 1 and str(root) in prompts[0] and model.name in prompts[0]
    assert installed.name not in prompts[0]
    app.processEvents()
