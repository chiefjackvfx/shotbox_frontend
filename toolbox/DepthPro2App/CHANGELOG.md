## Unreleased

### Added

- [2026-12-03T12:40:42+00:00] Added shell launcher using the project virtual environment.
- [2026-12-03T12:48:05+00:00] Enabled direct Python launches using the project virtual environment.
- [2026-12-03T12:50:28+00:00] Added VS Code launch configuration for Depth Pro 2.
- [2026-12-03T14:28:26+00:00] Added default Auto render size with a 2048-pixel cap.
- [2026-12-03T14:30:33+00:00] Added ACES OCIO colourspaces and project config support.
- [2026-12-03T14:33:10+00:00] Grouped colourspaces into nested OCIO family menus.
- [2026-12-03T14:37:37+00:00] Loaded camera, lens, and colourspace metadata automatically.
- [2026-12-03T14:47:06+00:00] Added Nuke-backed preview and rendering for ARRIRAW MXF.

### Changed

- [2026-12-03T13:01:20+00:00] Removed the Tk interface and routed launchers to Qt.
- [2026-12-03T13:03:43+00:00] Archived redundant launchers, backups, and historical QA artifacts.
- [2026-12-03T14:08:41+00:00] Simplified saving to sibling or user-selected folders.
- [2026-12-03T14:12:44+00:00] Wrote EXR frames directly into the output folder.

### Fixed

- [2026-12-03T12:58:04+00:00] Fixed VS Code Play for paths containing spaces.
- [2026-12-03T14:05:26+00:00] Ended Qt painting explicitly during debugger launches.
- [2026-12-03T14:11:21+00:00] Report failed renders and explain GPU memory errors.
- [2026-12-03T14:17:39+00:00] Retry GPU memory failures with smaller render chunks.
- [2026-12-03T14:40:26+00:00] Enabled colourspace selection for still preview and rendering.
