"""Store successive shot thumbnails together on the project filesystem."""

import os
import re
import time
from pathlib import Path

from asset_paths import asset_path, prepare_project_directory


def _versions(directory, shot_name):
    pattern = re.compile(re.escape(shot_name) + r"_thumb_v(\d+)(?:_r(\d+))?\.(?:png|jpe?g)$", re.I)
    if directory.is_dir():
        for path in directory.iterdir():
            match = pattern.fullmatch(path.name)
            if match and path.is_file():
                yield int(match[1]), int(match[2] or 1), path


def _source_version(source_path, shot_dir):
    """Read the media filename or its containing version folder."""
    if not source_path:
        return None
    source = Path(str(source_path).replace("\\", "/").split("?", 1)[0])
    names = [source.stem]
    if source.is_relative_to(shot_dir):
        names.extend(reversed(source.parent.relative_to(shot_dir).parts))
    else:
        names.append(source.parent.name)
    for name in names:
        matches = re.findall(r"(?:^|[._-])v(\d+)(?=$|[._-])", name, re.I)
        if matches:
            return int(matches[-1])
    return None


def latest_shot_thumbnail(shot_dir):
    root = Path(shot_dir)
    directory = asset_path(root, "shot_assets", "thumbnails")
    latest = max(_versions(directory, root.name),
                 key=lambda item: (item[2].stat().st_mtime_ns, item), default=None)
    return latest[2] if latest else None


def write_shot_thumbnail(shot_dir, suffix, write, *, source_path=None):
    """Publish a complete image, reserving each version across image formats."""
    root = Path(shot_dir)
    directory = asset_path(root, "shot_assets", "thumbnails")
    prepare_project_directory(directory)
    source_version = _source_version(source_path, root)
    versions = [(v, r) for folder in (root, directory) for v, r, _ in _versions(folder, root.name)]
    if source_version is None:
        counter = max((v for v, _ in versions), default=0)
    else:
        counter = max((r for v, r in versions if v == source_version), default=0)
    while True:
        counter += 1
        version = counter if source_version is None else source_version
        revision = 1 if source_version is None else counter
        stem = f"{root.name}_thumb_v{version:03d}"
        if revision > 1:
            stem += f"_r{revision:03d}"
        reservation = directory / f".{stem}"
        try:
            reservation.mkdir()
        except FileExistsError:
            continue
        target = directory / (stem + suffix)
        staging = reservation / target.name
        try:
            if any((v, r) == (version, revision) for v, r, _ in _versions(directory, root.name)):
                continue
            if not write(str(staging)):
                return None
            saved_at = time.time_ns()
            os.utime(staging, ns=(saved_at, saved_at))
            staging.replace(target)
            return str(target)
        finally:
            staging.unlink(missing_ok=True)
            reservation.rmdir()
