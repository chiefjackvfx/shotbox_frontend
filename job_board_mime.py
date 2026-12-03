"""Extract a single existing file from native drops without deserialization.

The audited ShotBox internal drags carry tasks, not render paths. Only the
standard file URI format is currently supported; plain text is not a file drag.
"""
from pathlib import Path

from PyQt6.QtCore import QMimeData

from path_mapping import convert_path


def drop_file(mime: QMimeData) -> Path | None:
    """Return an absolute regular-file path, or None for unsupported drops.

    Only known project aliases are converted. No network URL, directory,
    sequence expansion, task lookup, or serialized Python/Qt object is opened.
    This extracts a path only; callers still enforce their job access policy.
    """
    if not mime.hasFormat("text/uri-list"):
        return None
    data = mime.data("text/uri-list")
    if data.size() > 65536:
        return None
    # Count raw entries too: Qt can silently discard malformed URL entries.
    entries = [line for line in bytes(data).splitlines()
               if line and not line.startswith(b"#")]
    urls = mime.urls()
    if len(entries) != 1 or len(urls) != 1:
        return None
    url = urls[0]
    if (not url.isValid() or not url.isLocalFile() or url.authority()
            or url.hasQuery() or url.hasFragment()):
        return None
    value = url.toLocalFile()
    normalized = value.replace("\\", "/")
    if (not value or normalized.startswith("//")
            or any(ord(character) < 32 or ord(character) == 127 for character in value)
            or ".." in normalized.split("/")):
        return None
    # Windows separators are meaningful only on Windows or in mapped aliases.
    if (len(value) >= 4 and value[0] == "/" and value[1].isascii()
            and value[1].isalpha() and value[2:4] == ":/"):
        value = value[1:]
    mapped = convert_path(value)
    path = Path(mapped)
    if not path.is_absolute():
        return None
    if "\\" in str(path) and path.anchor == "/":
        return None
    try:
        resolved = path.resolve(strict=True)
        return resolved if resolved.is_file() else None
    except (OSError, ValueError, RuntimeError):
        return None
