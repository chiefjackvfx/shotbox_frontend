"""Lowercase asset folders for new projects, with legacy title-case lookup."""
from pathlib import Path
import platform

from path_mapping import PATH_MAPPINGS


ASSET_ROOT_DIRECTORY_NAMES = {"vfx", "nuke"}

_LEGACY_NAMES = {
    'job_assets': 'Job_Assets',
    'timeline_assets': 'Timeline_Assets',
    'shot_assets': 'Shot_Assets',
}


def asset_path(parent, directory, *relative_parts) -> Path:
    """Find an existing asset path, otherwise return its lowercase destination.

    Prefer lowercase when both spellings contain the requested path. Reuse a
    title-case folder/file when it already exists, without moving any assets.
    This function only resolves paths; callers decide whether to create them.
    """
    canonical = directory.lower()
    candidates = [Path(parent) / canonical, Path(parent) / _LEGACY_NAMES[canonical]]
    if relative_parts:
        for candidate in candidates:
            child = candidate.joinpath(*relative_parts)
            if child.exists():
                return child
    for candidate in candidates:
        if candidate.is_dir():
            return candidate.joinpath(*relative_parts)
    return candidates[0].joinpath(*relative_parts)


def project_job_directory(path: Path) -> Path | None:
    """Locate the job under a mapped projects share or above VFX/Nuke."""
    for mapping in PATH_MAPPINGS:
        for alias in mapping.roots_for(platform.system()):
            root = Path(alias)
            if path.is_relative_to(root):
                parts = path.relative_to(root).parts
                return root / parts[0] if parts else None
    for parent in (*reversed(path.parents), path):
        if parent.name.lower() in ASSET_ROOT_DIRECTORY_NAMES:
            return parent.parent
    # Studios can mount the projects share at a different local location.
    for parent in path.parents:
        if parent.name.casefold() in {"projects", "projects b"}:
            return parent / path.relative_to(parent).parts[0]
    return None


def require_job_directory(job: Path) -> None:
    if not job.is_dir():
        raise FileNotFoundError(
            "Shotbox couldn’t find this job folder on the server. "
            f"It may have been archived or moved.\n\n{job}"
        )


def prepare_project_directory(directory: Path, fallback: Path | None = None) -> None:
    """Create descendants one at a time so a missing job stays missing."""
    job = project_job_directory(directory) or fallback
    if job is None:
        directory.mkdir(parents=True, exist_ok=True)
        return
    require_job_directory(job)
    current = job
    for component in directory.relative_to(job).parts:
        current = current / component
        current.mkdir(exist_ok=True)
