"""Read browser references and local file selections from native board drops."""
from pathlib import Path

from PyQt6.QtCore import QMimeData

from path_mapping import convert_path


def renderer_web_drop(mime: QMimeData) -> bool:
    """Identify browser references while keeping file URI selections separate."""
    if mime.hasFormat('text/uri-list'):
        urls = mime.urls()
        return bool(urls) and all(u.isValid() and u.scheme() in ('http', 'https', 'data', 'blob') for u in urls)
    return (mime.hasHtml() or mime.hasFormat('text/x-moz-url')
            or mime.hasFormat('text/x-moz-url-data')
            or (mime.hasText() and mime.text().lstrip().lower().startswith(
                ('https://', 'http://', 'data:image/'))))


def web_drop_fields(mime: QMimeData) -> dict[str, str]:
    fields = {}
    if mime.hasHtml():
        fields['text/html'] = mime.html()
    if mime.hasText():
        fields['text/plain'] = mime.text()
    if mime.hasUrls():
        fields['text/uri-list'] = '\r\n'.join(bytes(url.toEncoded()).decode('ascii')
                                               for url in mime.urls())
    for kind in ('text/x-moz-url', 'text/x-moz-url-data'):
        raw = bytes(mime.data(kind))
        if not raw:
            continue
        if raw.startswith((b'\xff\xfe', b'\xfe\xff')):
            encoding = 'utf-16'
        elif raw.startswith(b'\0'):
            encoding = 'utf-16-be'
        else:
            encoding = 'utf-16-le' if b'\0' in raw else 'utf-8'
        fields['text/x-moz-url'] = raw.decode(encoding, errors='replace').rstrip('\0')
        break
    return fields


def drop_file(mime: QMimeData) -> Path | None:
    """Return an absolute regular-file path, or None for unsupported drops.

    Only known project aliases are converted. No network URL, directory,
    sequence expansion, task lookup, or serialized Python/Qt object is opened.
    This extracts a path only; callers still enforce their job access policy.
    """
    files = drop_files(mime)
    return files[0] if len(files) == 1 else None


def drop_files(mime: QMimeData) -> list[Path]:
    """Validate the entire URI selection before handing any files to Chromium."""
    if not mime.hasFormat('text/uri-list'):
        return []
    data = mime.data('text/uri-list')
    if data.size() > 65536:
        return []
    entries = [line for line in bytes(data).splitlines() if line and not line.startswith(b'#')]
    urls = mime.urls()
    if not 0 < len(entries) == len(urls) <= 256:
        return []
    paths = [_local_path(url) for url in urls]
    return paths if all(paths) else []


def _local_path(url):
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
