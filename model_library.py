"""Workstation model catalog, verified local discovery and resumable downloads."""

from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from app_cache import cache_directory, _cache_process_lock

FRONTEND = Path(__file__).resolve().parent
BLOCK = 4 * 1024 * 1024


@dataclass(frozen=True)
class Model:
    key: str
    file: str
    size: int
    sha256: str
    url: str
    directory: str

    @property
    def name(self):
        return Path(self.file).name


def catalog():
    models = {}
    depth = FRONTEND / "toolbox/DepthPro2App/model_manifest.json"
    for preset, item in json.loads(depth.read_text()).items():
        key = "depthpro2-" + preset
        models[key] = Model(
            key,
            item["file"],
            item["bytes"],
            item["sha256"],
            "https://ml-site.cdn-apple.com/models/depth-pro-2/" + item["file"],
            "depth-pro-2",
        )
    matte = FRONTEND / "toolbox/shotbox_matte/models/manifest.json"
    for key, item in json.loads(matte.read_text())["models"].items():
        repo = (
            "LTX-2.5/resolve/69ecadd4932572caf956135d41cbcdbd697aa442/" + item["file"]
        )
        if key == "alpha_lora":
            repo = (
                "LTX-2.5-22b-IC-LoRA-Alpha-Gen/resolve/022929cacae064bc9c16f35e975110d707721499/"
                + Path(item["file"]).name
            )
        models[key] = Model(
            key,
            item["file"],
            item["bytes"],
            item["sha256"],
            "https://huggingface.co/Lightricks/" + repo,
            "shotbox-matte",
        )
    return models


MODELS = catalog()
PACKS = {
    f"Depth Pro {code.upper()}": ("depthpro2-" + code, "depthpro2-fov")
    for code in "sblh"
}
PACKS["Shotbox Matte / Roto"] = tuple(
    key for key, m in MODELS.items() if m.directory == "shotbox-matte"
)


def preferences_file():
    base = os.environ.get("APPDATA" if os.name == "nt" else "XDG_CONFIG_HOME")
    return (
        Path(base) if base else Path.home() / ".config"
    ) / "Shotbox/model-library.json"


def preferences():
    try:
        return json.loads(preferences_file().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def library_root():
    return Path(
        preferences().get("root") or Path.home() / "Shotbox Models"
    ).expanduser()


def save_location(directory, *, additional=False):
    path = Path(directory).expanduser().resolve()
    data = preferences()
    if additional:
        data["locations"] = list(dict.fromkeys([str(path), *data.get("locations", [])]))
    else:
        if path.is_relative_to(FRONTEND):
            raise ValueError("Choose a model library outside the Shotbox installation.")
        data["root"] = str(path)
    target = preferences_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=target.parent, delete=False
    ) as stream:
        json.dump(data, stream)
    try:
        os.replace(stream.name, target)
    finally:
        Path(stream.name).unlink(missing_ok=True)


def _check(cancel):
    if cancel and cancel.is_set():
        raise InterruptedError("Cancelled")


def verified(path, model, cancel=None):
    try:
        st = path.stat()
    except (FileNotFoundError, NotADirectoryError, PermissionError):
        return False
    if st.st_size != model.size or not path.is_file():
        return False
    identity = (
        str(path.resolve()),
        st.st_dev,
        st.st_ino,
        st.st_size,
        st.st_mtime_ns,
        st.st_ctime_ns,
        model.sha256,
    )
    marker = (
        cache_directory("model-checksums")
        / hashlib.sha256(repr(identity).encode()).hexdigest()
    )
    if marker.is_file():
        return True
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        while chunk := stream.read(BLOCK):
            _check(cancel)
            digest.update(chunk)
    if digest.hexdigest() != model.sha256:
        return False
    after = path.stat()
    if (after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns) != (
        st.st_ino,
        st.st_size,
        st.st_mtime_ns,
        st.st_ctime_ns,
    ):
        return False
    with _cache_process_lock():
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.touch()
    return True


def resolve(keys, overrides=None, *, root=None, cancel=None, progress=None):
    root = Path(root or library_root())
    locations = [root, *(Path(p) for p in preferences().get("locations", []))]
    explicit = {}
    if any(MODELS[k].directory == "shotbox-matte" for k in keys):
        from toolbox.shotbox_matte.configuration import load_configuration

        legacy = load_configuration()
        if legacy["model_root"]:
            locations.append(Path(legacy["model_root"]))
        config = Path(legacy["model_config"]).expanduser()
        if legacy["model_config"] and config.is_file():
            data = json.loads(config.read_text(encoding="utf-8"))
            explicit.update(
                {
                    k: config.parent / Path(v).expanduser()
                    for k, v in data.get("models", data).items()
                    if v
                }
            )
    explicit.update(
        {k: Path(v).expanduser() for k, v in (overrides or {}).items() if v}
    )
    torch = Path(
        os.getenv("TORCH_HOME")
        or Path(os.getenv("XDG_CACHE_HOME") or Path.home() / ".cache") / "torch"
    )
    found = {}
    for key in keys:
        _check(cancel)
        model = MODELS[key]
        if progress:
            progress("Checking " + model.name, 0, 0)
        candidates = [explicit[key]] if key in explicit else []
        roots = locations + ([torch] if model.directory == "depth-pro-2" else [])
        for base in roots:
            if base.name == model.name:
                candidates.append(base)
            for folder in (base / model.directory, base, base / "models"):
                candidates.extend((folder / model.file, folder / model.name))
                if model.directory == "depth-pro-2":
                    candidates.extend(
                        (
                            folder / "hub/checkpoints" / model.name,
                            folder / "checkpoints" / model.name,
                        )
                    )
        if model.directory == "shotbox-matte":
            hf_home = Path(os.getenv("HF_HOME") or Path.home() / ".cache/huggingface")
            hub = Path(os.getenv("HF_HUB_CACHE") or hf_home / "hub")
            repo, remote_file = model.url.removeprefix("https://huggingface.co/").split(
                "/resolve/"
            )
            revision, relative = remote_file.split("/", 1)
            snapshots = hub / ("models--" + repo.replace("/", "--")) / "snapshots"
            candidates.append(snapshots / revision / relative)
            candidates.extend(snapshots.glob("*/" + relative))
        for path in dict.fromkeys(candidates):
            if verified(path, model, cancel):
                found[key] = str(path.resolve())
                break
    return found


@contextmanager
def _download_lock(path, cancel):
    with path.open("a+b") as stream:
        if os.name == "nt":
            import msvcrt

            if not path.stat().st_size:
                stream.write(b"0")
                stream.flush()
        else:
            import fcntl
        while True:
            _check(cancel)
            try:
                if os.name == "nt":
                    stream.seek(0)
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except (BlockingIOError, PermissionError):
                time.sleep(0.15)
        yield


def check_download_space(models, root):
    root.mkdir(parents=True, exist_ok=True)
    needed = 0
    for model in models:
        target = root / model.directory / model.file
        part = target.with_suffix(target.suffix + ".part")
        try:
            partial_size = part.stat().st_size
        except FileNotFoundError:
            partial_size = 0
        needed += (
            model.size - partial_size if partial_size <= model.size else model.size
        )
    if shutil.disk_usage(root).free < needed:
        raise OSError(
            f"The missing files require {needed / 1e9:.2f} GB of free space in {root}."
        )


def download(model, root, cancel, progress):
    target = Path(root) / model.directory / model.file
    target.parent.mkdir(parents=True, exist_ok=True)
    progress("Waiting for " + model.name, 0, 0)
    with _download_lock(target.with_suffix(target.suffix + ".lock"), cancel):
        if verified(target, model, cancel):
            return str(target)
        part = target.with_suffix(target.suffix + ".part")
        offset = part.stat().st_size if part.exists() else 0
        if offset >= model.size:
            if verified(part, model, cancel):
                os.replace(part, target)
                return str(target)
            part.unlink()
            offset = 0
        if shutil.disk_usage(target.parent).free < model.size - offset:
            raise OSError(
                f"Insufficient free space for {model.name} in {target.parent}"
            )
        req = Request(
            model.url, headers={"Range": f"bytes={offset}-"} if offset else {}
        )
        if model.url.startswith("https://huggingface.co/"):
            token = os.getenv("HF_TOKEN")
            token_file = Path(
                os.getenv("HF_TOKEN_PATH")
                or Path(os.getenv("HF_HOME") or Path.home() / ".cache/huggingface")
                / "token"
            )
            if not token and token_file.is_file():
                token = token_file.read_text().strip()
            if token:
                req.add_unredirected_header("Authorization", "Bearer " + token)
        try:
            response = urlopen(req, timeout=30)
        except HTTPError as exc:
            if exc.code in (401, 403) and model.url.startswith(
                "https://huggingface.co/"
            ):
                repo = model.url.split("/resolve/")[0]
                raise ValueError(
                    f"Request model access at {repo} and sign in with the Hugging Face CLI, "
                    "or locate an existing copy in Settings → Models."
                ) from exc
            raise
        with response:
            if response.status == 206:
                if not response.headers.get("Content-Range", "").startswith(
                    f"bytes {offset}-"
                ):
                    raise OSError("Invalid download resume position")
            else:
                offset = 0
            with part.open("ab" if offset else "wb") as stream:
                while chunk := response.read(BLOCK):
                    _check(cancel)
                    offset += len(chunk)
                    if offset > model.size:
                        raise ValueError(f"Unexpected download size for {model.name}")
                    stream.write(chunk)
                    progress(model.name, offset, model.size)
        if offset != model.size:
            raise OSError(f"Incomplete download of {model.name}. Retry to resume.")
        progress("Verifying " + model.name, 0, 0)
        if not verified(part, model, cancel):
            part.unlink()
            raise ValueError(f"Checksum mismatch for {model.name}. Retry the download.")
        os.replace(part, target)
        return str(target.resolve())
