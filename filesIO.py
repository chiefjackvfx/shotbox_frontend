from pathlib import Path
from dataclasses import dataclass
from functools import lru_cache
import re
import platform  # System and platform identification
import os
import subprocess
from asset_paths import project_job_directory, require_job_directory
import path_mapping
from PyQt6.QtWidgets import *  # UI widgets (buttons, tables, etc.)


def _check_job_paths(paths):
    checked = set()
    for path in paths:
        if path:
            job = project_job_directory(Path(path_mapping.convert_path(path)))
            if job is not None and job not in checked:
                require_job_directory(job)
                checked.add(job)


def job_path_available(owner, path) -> bool:
    try:
        _check_job_paths((path,))
    except OSError as exc:
        QMessageBox.warning(owner, "Job folder unavailable", str(exc))
        return False
    return True


def offline_job_message(timelines, matchmove_path=None):
    def paths():
        for timeline in timelines:
            for shot in timeline.get("shots", []):
                yield shot.get("base_path")
        yield matchmove_path

    try:
        _check_job_paths(paths())
    except OSError as exc:
        return str(exc)
    return None


def job_paths_available(owner, timelines) -> bool:
    message = offline_job_message(timelines)
    if message:
        QMessageBox.warning(owner, "Job folder unavailable", message)
        return False
    return True


@dataclass(frozen=True)
class ShotFileStateSnapshot:
    shot_dir: str
    nk_path: str | None = None
    nk_name: str | None = None
    nk_mtime: float | None = None
    render_path: str | None = None
    render_relpath: str | None = None
    render_display: str | None = None
    render_sequence_path: str | None = None
    render_dir: str | None = None
    render_type: str | None = None
    render_version: int | None = None
    render_mtime: float | None = None
    preview_path: str | None = None
    preview_name: str | None = None
    preview_version: int | None = None
    render_frame_count: int | None = None


@lru_cache(maxsize=512)
def _mov_frame_count(path, mtime_ns, size):
    """Read the video track index once per file revision, without decoding frames."""
    try:
        import av
        with av.open(str(path)) as movie:
            for stream in movie.streams.video:
                if stream.frames:
                    return int(stream.frames)
    except (ImportError, OSError, ValueError):
        pass
    return None


class Folders:
    def __init__(self):
        pass

    def _shot_dir_path(self, folder) -> Path:
        return Path(self.convert_path(folder))

    def _latest_nk_in_shot_dir(self, shot_dir: Path):
        scripts = shot_dir / "scripts"
        files = list(scripts.glob("*.nk"))

        version_pattern = re.compile(r"_v(\d+)\.nk$", re.IGNORECASE)

        best_file = None
        highest_version = -1

        for file in files:
            match = version_pattern.search(file.name)
            if match:
                version = int(match.group(1))
                if version > highest_version:
                    highest_version = version
                    best_file = file

        return best_file

    def latest_nk(self, folder):
        return self._latest_nk_in_shot_dir(self._shot_dir_path(folder))
    def latest_render(self, folder):
        render_info = self.latest_render_info(folder)
        if not render_info:
            return "none", "No Render"
        return render_info.get("render_path", "none"), render_info.get("display_name", "No Render")

    def latest_render_info(self, folder):
        renders_dir = self._shot_dir_path(folder) / "renders" / "comp"

        if not renders_dir.exists():
            return None

        mov_info = self._latest_mov_render(renders_dir)
        exr_info = self._latest_exr_render(renders_dir)

        if mov_info and exr_info:
            mov_version = mov_info.get("version", -1)
            exr_version = exr_info.get("version", -1)
            if exr_version >= mov_version:
                return exr_info

        if mov_info:
            path = Path(mov_info["render_path"])
            try:
                stat = path.stat()
                mov_info["frame_count"] = _mov_frame_count(path, stat.st_mtime_ns, stat.st_size)
            except OSError:
                mov_info["frame_count"] = None
            return mov_info
        return exr_info

    def _latest_mov_render(self, renders_dir: Path):
        files = list(renders_dir.glob("*.mov"))
        version_pattern = re.compile(r"_v(\d+)\.mov$", re.IGNORECASE)

        best_file = None
        highest_version = -1

        for file in files:
            match = version_pattern.search(file.name)
            if match:
                version = int(match.group(1))
                if version > highest_version:
                    highest_version = version
                    best_file = file

        if not best_file:
            return None

        try:
            mtime = best_file.stat().st_mtime
        except Exception:
            mtime = None

        return {
            "display_name": f"{best_file.name}",
            "render_path": str(best_file),
            "render_relpath": best_file.name,
            "mtime": mtime,
            "type": "mov",
            "version": highest_version,
        }

    def _latest_exr_render(self, renders_dir: Path):
        version_pattern = re.compile(r"_v(\d+)$", re.IGNORECASE)
        candidates = []

        for entry in renders_dir.iterdir():
            if not entry.is_dir():
                continue
            match = version_pattern.search(entry.name)
            if not match:
                continue
            candidates.append((int(match.group(1)), entry))

        if not candidates:
            return None

        candidates.sort(key=lambda item: item[0], reverse=True)

        for version, folder in candidates:
            seq_info = self._exr_sequence_info(renders_dir, folder, version)
            if seq_info:
                return seq_info

        return None

    def _exr_sequence_info(self, renders_dir: Path, folder: Path, version: int):
        version_token = rf"_v0*{version}"
        pattern = re.compile(version_token + r"[._-]?(\d+)\.exr$", re.IGNORECASE)
        fallback_pattern = re.compile(r"(\d+)\.exr$", re.IGNORECASE)
        files = list(folder.glob("*.exr"))
        matches = []

        for file in files:
            match = pattern.search(file.name)
            if match:
                matches.append((file, match.group(1)))

        if not matches:
            for file in files:
                match = fallback_pattern.search(file.name)
                if match:
                    matches.append((file, match.group(1)))

        if not matches:
            return None

        first_frame_file, first_number = min(matches, key=lambda item: (int(item[1]), item[0].name))
        prefix = first_frame_file.stem[:-len(first_number)]
        padding = len(first_number)
        sequence_name = f"{prefix}{'#' * padding}{first_frame_file.suffix}"
        frame_numbers = set()
        latest_mtime = None
        for file, number in matches:
            frame = int(number)
            if file.stem != f"{prefix}{frame:0{padding}d}":
                continue
            frame_numbers.add(frame)
            try:
                mtime = file.stat().st_mtime
            except OSError:
                continue
            if latest_mtime is None or mtime > latest_mtime:
                latest_mtime = mtime

        relpath = first_frame_file.relative_to(renders_dir).as_posix()
        frame_range = f"{int(first_number)}-{max(frame_numbers)}"
        display_name = f"{sequence_name} {frame_range}"

        return {
            "display_name": display_name,
            "render_path": str(first_frame_file),
            "render_relpath": relpath,
            "sequence_path": str(folder / sequence_name),
            "render_dir": str(folder),
            "mtime": latest_mtime,
            "type": "exr",
            "version": version,
            "frame_range": frame_range,
            "frame_count": len(frame_numbers),
        }

    def latest_preview(self, folder):
        """Find the highest version preview video in renders/precomp/previews."""
        previews_dir = (
            self._shot_dir_path(folder) / "renders" / "precomp" / "previews"
        )

        if not previews_dir.exists():
            return None, None

        files = list(previews_dir.glob("*.mp4"))

        try:
            candidates = []
            for file in files:
                version = self._preview_version_from_name(file.name)
                if version is None:
                    continue
                try:
                    modified_time = file.stat().st_mtime
                except Exception:
                    modified_time = 0.0
                candidates.append((version, modified_time, self._is_legacy_preview_name(file.name), file))

            if candidates:
                candidates.sort(key=lambda item: (-item[0], -item[1], item[2], item[3].name.lower()))
                best_file = candidates[0][3]
                return str(best_file), str(best_file.name)
            return None, None
        except:
            return None, None

    def preview_versions(self, folder) -> tuple[str, ...]:
        """Return every versioned preview, ordered oldest to newest."""
        previews_dir = (
            self._shot_dir_path(folder) / "renders" / "precomp" / "previews"
        )
        if not previews_dir.exists():
            return ()

        candidates = []
        for file in previews_dir.glob("*.mp4"):
            version = self._preview_version_from_name(file.name)
            if version is None:
                continue
            try:
                modified_time = file.stat().st_mtime
            except Exception:
                modified_time = 0.0
            candidates.append(
                (
                    version,
                    modified_time,
                    not self._is_legacy_preview_name(file.name),
                    file.name.lower(),
                    file,
                )
            )

        candidates.sort(key=lambda item: item[:-1])
        return tuple(str(item[-1]) for item in candidates)

    def _preview_version_from_name(self, file_name: str):
        match = re.search(r"_v(\d+)(?:_preview)?\.mp4$", file_name, re.IGNORECASE)
        if match:
            return int(match.group(1))
        return None

    def scan_shot_file_state(self, folder) -> ShotFileStateSnapshot:
        shot_dir = self._shot_dir_path(folder)
        latest_nk = self._latest_nk_in_shot_dir(shot_dir)
        render_info = self.latest_render_info(shot_dir)
        preview_path, preview_name = self.latest_preview(shot_dir)
        preview_version = (
            self._preview_version_from_name(preview_name) if preview_name else None
        )

        nk_path = str(latest_nk) if latest_nk else None
        nk_name = latest_nk.name if latest_nk else None
        try:
            nk_mtime = latest_nk.stat().st_mtime if latest_nk else None
        except Exception:
            nk_mtime = None

        return ShotFileStateSnapshot(
            shot_dir=str(shot_dir),
            nk_path=nk_path,
            nk_name=nk_name,
            nk_mtime=nk_mtime,
            render_path=render_info.get("render_path") if render_info else None,
            render_relpath=render_info.get("render_relpath") if render_info else None,
            render_display=render_info.get("display_name") if render_info else None,
            render_sequence_path=render_info.get("sequence_path") if render_info else None,
            render_dir=render_info.get("render_dir") if render_info else None,
            render_type=render_info.get("type") if render_info else None,
            render_version=render_info.get("version") if render_info else None,
            render_frame_count=render_info.get("frame_count") if render_info else None,
            render_mtime=render_info.get("mtime") if render_info else None,
            preview_path=str(preview_path) if preview_path else None,
            preview_name=preview_name,
            preview_version=preview_version,
        )

    def _is_legacy_preview_name(self, file_name: str) -> bool:
        return file_name.lower().endswith("_preview.mp4")

    def conform(self, clip):
        print(clip)

    def _resolve_dvr_bin_name(self, clip, shot_name=None):
        resolved_shot_name = str(shot_name).strip() if shot_name is not None else ""
        if resolved_shot_name:
            return resolved_shot_name
        return str(os.path.basename(str(clip))[:6])
        
    def push2dvr(self, clip, matte=False, shot_name=None):
        """
        Push a clip to DaVinci Resolve media pool.
        
        Returns:
            bool: True if successful, False if failed
        """
        clip = self.convert_path(clip)
        shotname = self._resolve_dvr_bin_name(clip, shot_name=shot_name)
        print(f"clip: {clip}")
        
        if clip == "none":
            return False

        projectManager = None
        resolve = None
        
        try:
            # Resolve's native extension can crash the interpreter while loading.
            # Load it only for this explicit action, never during Shotbox startup.
            import DaVinciResolveScript as dvr_script

            resolve = dvr_script.scriptapp("Resolve")
        except Exception as e:
            QMessageBox.critical(None, "Error", f"Error connecting to Resolve:\n{e}\nIs Resolve open?")
            return False
        
        if not resolve:
            QMessageBox.critical(None, "Error", "Could not connect to DaVinci Resolve.\nIs Resolve open?")
            return False
            
        try:
            projectManager = resolve.GetProjectManager()
        except Exception as e:
            QMessageBox.critical(None, "Error", f"Error finding Resolve project:\n{e}\nIs Resolve open?\nTurn on external scripting in preferences, general")
            return False
            
        if not projectManager:
            QMessageBox.critical(None, "Error", "Could not get Project Manager.\nIs Resolve open?")
            return False
            
        try:
            project = projectManager.GetCurrentProject()
        except Exception as e:
            QMessageBox.critical(None, "Error", f"Error finding Resolve project:\n{e}\nIs Resolve open?\nTurn on external scripting in preferences, general")
            return False
            
        if not project:
            QMessageBox.critical(None, "Error", "No project is currently open in Resolve.")
            return False
            
        try:
            mediaStorage = resolve.GetMediaStorage()
            mediaPool = project.GetMediaPool()
            rootFolder = mediaPool.GetRootFolder()
            bins = rootFolder.GetSubFolderList()
            
            vfxBin = None
            for bin in bins:
                binName = bin.GetName()
                if binName == "vfx" or binName == "VFX":
                    vfxBin = bin
                    
            if vfxBin == None:
                vfxBin = mediaPool.AddSubFolder(rootFolder, "VFX")
                
            shotBin = vfxBin
            subbins = vfxBin.GetSubFolderList()
            shotBinDupe = False
            
            for bin in subbins:
                binName = bin.GetName()
                if binName == shotname:
                    shotbin1 = bin
                    shotBinDupe = True
                    
            if shotBinDupe:
                shotBin = shotbin1
            else:
                shotBin = mediaPool.AddSubFolder(vfxBin, shotname)

            mediaPool.SetCurrentFolder(shotBin)
            mediaPool.DeleteClips(clip)
            mediaClip = None
            if isinstance(clip, str):
                if os.path.isdir(clip):
                    mediaClip = mediaPool.ImportMedia(clip)
                elif "#" in clip or re.search(r"%0\d+d", clip):
                    mediaClip = mediaStorage.AddItemListToMediaPool([clip])
                    if not mediaClip and "#" in clip:
                        match = re.search(r"(#+)(?=\.exr$)", clip, re.IGNORECASE)
                        if match:
                            digits = len(match.group(1))
                            printf_path = re.sub(
                                r"(#+)(?=\.exr$)",
                                f"%0{digits}d",
                                clip,
                                flags=re.IGNORECASE,
                            )
                            mediaClip = mediaStorage.AddItemListToMediaPool([printf_path])

            if not mediaClip:
                mediaClip = mediaPool.ImportMedia(clip)

            if not mediaClip:
                QMessageBox.critical(None, "Error", f"Failed to import media:\n{clip}")
                return False

            for f in mediaClip:
                f.SetClipColor("Lime")
                
            if matte:
                listmatte = [matte]
                mediaStorage.AddClipMattesToMediaPool(mediaClip[0], listmatte)
            
            # Success!
            return True
            
        except Exception as e:
            QMessageBox.critical(None, "Error", f"Error importing to Resolve:\n{e}")
            return False
    

    def convert_path(self, file_path: str) -> str:
        """Convert between Linux/macOS and Windows project paths."""
        return path_mapping.convert_path(file_path)
    def openFileLocation(self, file):
        file = self.convert_path(file)
        if not job_path_available(None, file):
            return False
        if not file or not os.path.exists(file):
            QMessageBox.warning(None, "Open folder", f"This path could not be found.\n\n{file}")
            return False
        if os.path.isfile(file):
            file = os.path.dirname(file)
            #print(file)
        if platform.system() == "Windows":
            os.startfile(file)
            #print(file)
        elif platform.system() == "Darwin":
            subprocess.call(["open", file])
        else:
            subprocess.call(["xdg-open", file])
            #print(file)

    def open_file(self, path):
        system = platform.system()
        path = self.convert_path(path)
        if not job_path_available(None, path):
            return False
        if not path or not os.path.exists(path):
            QMessageBox.warning(None, "Open file", f"This file could not be found.\n\n{path}")
            return False
        if system == "Darwin":
            subprocess.Popen(["open", path])
        elif system == "Linux":
            #print(path)
            subprocess.Popen(["xdg-open", path])
        else:
            print(path)
            os.startfile(path)
