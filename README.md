# ShotBox Frontend

PyQt6 desktop frontend for ShotBox.

The bottom-right status bar shows time remaining until **6:00 PM local time**
beside the version number, for example `2h 30m left today`. It refreshes while
ShotBox runs and when returning to the app, shows zero after 6 PM, and resets
for the next day.

## Job Boards

Select a job and open the **Boards** tab or **Toolbox → Open Job Board**.
In a pop-out, open **Boards** on the top bar to switch between the common board
and the job’s user boards. The highlighted entry is the current board.
Boards is available by default on desktops connected to a Boards-enabled server.
Set `SHOTBOX_BOARDS_ENABLED=0` to disable it on a workstation.
If you are already signed in to ShotBox in your default browser, choose **Open in browser**.
This opens the original job URL there; it does not sign the embedded window in.
For embedded boards, sign in to Django once per dashboard session. Reopening a
board or opening another job on the same server reuses that in-memory login.
Signing out, switching artist or server, or ending the dashboard discards it.
Django still checks each job and action; the artist picker is not a web login.

On Linux/X11, **Toolbox → Open Job Board** opens a separate window.
Use its top bar or right-click the canvas and choose **Mode** for **Always on top**, **Click-through**,
or **Transparent background**. The same three actions appear when
you right-click the ShotBox dock icon. Dock actions target the frontmost
board pop-out. During click-through the top bar stays visible and clickable. Click **Click-through** again to resume editing the canvas. Linux click-through requires native X11 input-shape support.

On Windows, choose **Click-through** in the pop-out’s top bar. Clicks on the
canvas go to the window beneath it. Click **Resume editing** at the top of the
pop-out to use the board again.

The main dashboard fetches artist profiles and sets a username for attribution;
its per-client HTTP sessions are not authenticated Django browser sessions.
There is no browser-to-desktop approval endpoint in the board login flow. The
configured workstation uses plain HTTP on the LAN, so it cannot safely carry a
new credential exchange. No browser cookie store is inspected. Without an
existing embedded session, the first embedded sign-in is required.
If the route is disabled or unreachable, fix the server and choose **Retry**.

Embedded mode needs compatible PyQt6-WebEngine bindings, Qt WebEngine libraries,
helper executable and resources. On Windows x64, the installer and updater
include them. Run `windows_update_shotbox.bat` to update an existing installation.
On supported Linux x86_64 use `sh setup_runtime.sh --with-boards`; see
`LINUX_BOARDS_PACKAGING.md` for private qualification and promotion steps.
Set `SHOTBOX_BOARD_PROJECT_ROOT` to the workstation's trusted local mapping of
that backend's project parent (default: the mapped `Z:/PROJECTS`). The job
folder comes only from the authenticated board snapshot, never the job title.
Drop one existing in-job file onto the board to link it at the cursor. Use
**Reveal on server** to select the file in the Linux file manager; if file
selection is unavailable, ShotBox opens the containing folder, not the file.
Unbound jobs, missing files and paths outside the bound folder cannot reveal.
On unsupported platforms or without the bindings choose **Open in browser**; browser tabs and their sign-in
sessions are managed by the browser, not closed by ShotBox.

## Artist profiles

Start the updated backend before launching the desktop client. The picker lists active
Django users in the VFX group. Shotbox prepares the last artist’s workspace while you choose a profile. On first
use it prepares the first available artist. Click to enter. Choosing a different
artist loads their workspace in the picker. Settings shows the active artist. Relaunch Shotbox to switch artists.

The backend stores preferences in `profiles/<username>.yaml` under the backend
installation. Set `SHOTBOX_PROFILE_ROOT` to a persistent writable directory to
override this location. Include it in server backups. When upgrading from numeric
filenames, run `python manage.py migrate_artist_profiles --dry-run` in the backend
directory to review the mappings. Stop the backend, run
`python manage.py migrate_artist_profiles`, then restart it. The command preserves
settings and revisions and can be rerun after interruption. After an account rename,
opening its profile updates the filename. Special filename characters are escaped. The picker uses the trusted
desktop API and identifies the session by selection. Deploy it within the studio's
trusted network. A newer save from another session causes a revision conflict.
Reopen Shotbox to load that revision before editing again.

The first session can import preferences from the existing OS-login settings YAML
when its server and linked artist ID match. Workstation tool paths, mounts, OCIO
file path, and server address stay local. Server address changes in Settings take
effect on the next launch.

## Online reference edits

Import Timeline accepts an optional online reference movie by dropping it onto
the reference field or choosing **Browse Reference**. Its first frame corresponds
to timeline frame 0 by default. Adjust **Reference starts at timeline frame** for
a trimmed export or leading slate (negative values). Reference frame rates must
match the timeline, and every included cut must be covered.

When no reference is selected, loading an XML automatically looks in the sibling
`Exports/Offline` directory (or the selected project's `Exports/Offline` for XMLs
loaded from elsewhere). Matching ignores a trailing `_XML` and filename case,
preserves versions and `_ALT`, and prefers the XML's dated folder. A unique match
loads automatically; multiple matches require a choice. **Find Reference** repeats
the search and lets you choose an Offline folder when no project folder can be
inferred. An existing reference selection is preserved during automatic discovery.
Discovery only reads directory entries and probes matching media.

Expand **Timeline and reference preview** at the bottom of Import Timeline to
see the editorial cuts alongside the reference video. Click or drag the timeline
to scrub, use Play/Pause or step one frame at a time, and use Fit picture to reset
the picture zoom. Playback follows the reference start offset, including automatic
alignment for exports whose length exactly matches the editorial shot span.
The panel reuses Timeline Review's picture, timeline, and decoder components;
playback is silent and pauses when the panel collapses or the tab is hidden.
Frames are cached only in memory; source media is opened read-only.

Each generated Nuke script includes `OnlineReference` and
`OnlineReferenceRetime`, connected to a free Viewer input. Editorial in/out points
align with the shot's cut inside its handles, starting the working range at 1001.
Handles outside the reference movie are black. The reference uses the movie
reader's colour-space default, independently of the camera plate IDT.

When **Add to ShotBox DB** is enabled, the selected path is saved on
`Timeline.online_reference`. Apply backend migration
`0042_timeline_online_reference` before using this with database imports. The
reference remains at its selected location; importing or deleting a timeline
does not copy or delete it.

## Themes

Choose **Settings → Appearance → Theme (QSS)** to switch between **Dark —
Original**, **GTA VI — Vice Sunset**, and **Christmas — Evergreen & Gold**.
The selection autosaves and applies
throughout the open app without restarting, then persists on the next launch.
Vice Sunset turns the app into a Vice Operations production console: an
original palm-and-skyline header, italic display typography, illuminated
navigation keys, dossier cards, recessed inputs and turquoise focus indicators.
Selecting **Dark — Original** turns the entire design off, including the header.
The header hides its artwork in narrow windows to keep text readable. Shot
colours, task status hues and neutral media canvases retain their meaning.
Missing or unreadable packs fall back to the original theme. Christmas adds
evergreen panels, cranberry controls, warm gold trim, festive artwork and a
live countdown to the 21 December Christmas party. It can also be selected
manually before the automatic event.

Bundled packs are registered in `themes.py`. The seasonal QSS packs inherit
`ui/dark_v01.qss`, apply their comment-based `@map` decorative colour mappings,
and adds standard Qt QSS overrides. This keeps shared widget rules in one place.
Use `themes.set_widget_style(widget, qss)` for local decorative styles so open
widgets and newly created dialogs switch together and restore their original
styles when switching back. Custom painters can use `themes.theme_colour`.
Pack sections marked `/* @local object_name */` through `/* @endlocal */`
also override private stylesheets on matching widgets. `@THEME_UI@` resolves
artwork paths relative to the frontend installation.

## Special Events

Starting **Wednesday 18 November 2026 at 11:00 PM UK time**
(`2026-11-18T23:00:00Z`), ShotBox switches each user's theme to **GTA VI — Vice
Sunset** once. It checks before first paint, every 30 seconds while running,
and immediately when the app returns to the foreground.

**Christmas mode** activates once on **Tuesday 1 December 2026 at midnight UK
time** (`2026-12-01T00:00:00Z`). Its header counts calendar days until the
**Christmas party on 21 December 2026**: 20 days on 1 December, one day on
20 December, and “It's party day!” on the 21st. After the party, it displays
“Merry Christmas!” rather than a negative countdown. The countdown updates
while the app stays open and when returning from sleep or another application.

Late launches apply the newest due theme once and mark earlier due events
handled in the same save, so Christmas cannot be replaced by an overdue GTA
event. Settings does not announce scheduled events or their activation times;
the party countdown appears in the Christmas header when that theme is active.

After activation, users can select any theme. The completion marker survives
preference resets, so each event never forces that user's theme again. Pending
settings are saved before switching; failed loads or saves restore the previous
theme and leave the event eligible for retry. The event runs locally and uses
UTC, so it works offline and does not depend on the computer's timezone.

Users must install a release containing this feature through the normal update
process. Older installations cannot receive this event automatically.

## Time Block Planner

Open **Toolbox → Time Block Planner → Open Time Block Planner** to launch
the planner in a separate window. Repeated clicks bring the same window forward;
closing and reopening it keeps the current session. It follows the selected
ShotBox theme and closes with the application. This prototype uses sample tasks;
plans are kept only while ShotBox is open and do not update server tasks.

## Entry Point

- Run the app from `main.py` using frontend `venv` (Python 3.13 on Linux, Windows and macOS).
- Use the normal Windows installer/update batch files or Unix installer/update
  scripts to prepare that environment. They provision local Python without
  changing system Python or PATH and install frontend and Matte dependencies
  together. Setup tools and managed Python live under ignored `.runtime/`.

Python 3.13 qualification is available through
`sh setup_runtime.sh --qualify-python313` on Linux/macOS or
`powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\setup_runtime.ps1 --qualify-python313`
on Windows. It builds an isolated `.runtime/qualification/python313/venv` and
records installation evidence in the neighbouring `report.json`. The desktop
and Matte worker share that interpreter when launched explicitly from it.
All installers select Python 3.13 through `runtime_python.txt`. Normal
installers/updaters migrate older environments with a rollback backup. Existing
launchers keep using frontend `venv`; no special launch command is needed.
Windows/macOS dependency resolution passed; native acceptance remains pending. See
[Python 3.13 qualification](toolbox/shotbox_matte/docs/PYTHON313_QUALIFICATION.md)
for launch commands, results, pending checks and the promotion procedure.

An older frontend `venv` is moved to `.runtime/backups` before migration. The
new environment is created directly at its final path, verified, and restored
from backup if migration fails. Successful backups remain available for manual
rollback: close Shotbox and restore the backup to its original `venv` path;
virtual environments must not be run from renamed backup directories. A legacy
parent `../.venv` is preserved, because another application may share it.
Interrupted setup is recovered on the next installer/update run.

On Windows, `windows_run_shotbox.bat` enables unbuffered output and Python fault
diagnostics. Failed launches show the exit code and pause, including native
failures with negative Windows exit codes. Copy the error output above the
prompt when reporting a crash. If using an older launcher, run
`venv\Scripts\python.exe -u -X faulthandler main.py` from an open Command Prompt
in the frontend folder, then run `echo Exit code: %ERRORLEVEL%`.

DaVinci Resolve's native scripting library loads only when a Resolve action is
requested. Normal Shotbox startup does not load or require that library.

On Linux, open Settings → Startup and clear **Show terminal window when Shotbox
starts** to launch directly into the login picker from the application menu.
The option appears for a user menu shortcut that runs this installation’s
`run_shotbox_frontend.sh` when `desktop-file-edit` is available. Recheck it
to restore the terminal on the next menu launch.

At startup, the terminal shows an ASCII version of the Shotbox logo alongside
Shotbox, Python, OS, Qt, media and Matte package versions, followed by the active
Python executable path. Versions come from the running environment's installed
metadata without loading inference libraries or probing the GPU. Missing packages
show `not installed`; unreadable metadata shows `unknown`.
Supported terminals use orange and light grey, with an eight-colour terminal
palette strip at the bottom; set `NO_COLOR` to disable colour and the strip.
Redirected output is plain text, terminals below 80 columns omit the logo, and
launches without a console skip the banner.

Video previews suppress FFmpeg's repeated input, metadata and stream summaries
by default, while warnings and playback errors remain enabled. To inspect those
summaries, launch with
`QT_LOGGING_RULES="qt.multimedia.ffmpeg.mediadataholder.info=true"`.

## Make All Previews

**Make All Previews** reuses one headless Nuke process for the batch, loading a
fresh preview template for each input. Rendering uses up to 16 threads and
top-down processing. The existing output naming, quality, slate, progress,
overwrite setting, and per-preview database updates still apply. Cancel stops
the worker; a failed input is reported before the next input is attempted.
Single-preview generation keeps its existing launch path.

Worker temporary files and Nuke disk caches live in `.cache/temp/preview-worker-*`,
protected from Clear Cache until the process stops, then removed automatically.
The mixed MOV/EXR verification batch took 15.7 seconds versus 30.8 seconds before
the change, with identical decoded frames. See
[batch preview verification](docs/PREVIEW_BATCH_VERIFICATION.md) for measurements,
test commands, and the limits of this comparison.

## Houdini and Blender job and shot assets

In NukeDash, click **Job Assets** to open the folder in your file explorer.
To create an asset, right-click **Job Assets** and choose
**Create CG Asset**. Enter a new asset name and check the camera exports to include.
ShotBox imports the checked exports in background Houdini to calculate their duration.
ShotBox discovers `*_hou.py` exports from job, timeline and shot matchmove export
folders; **Browse** adds other 3DE Houdini Python exports. Checking an export runs its Python code in Houdini. No camera is required for an empty scene.

FPS defaults to 25. Cameras and their keyed hierarchies are shifted to frame
1001, preserving frame spacing. The longest selected camera sets the duration;
**Override camera duration** allows another frame count. Static cameras or
exports without detectable keyframes require a manual duration. Changing the selection or FPS triggers another inspection.
**Create and Open** waits for inspection and rechecks exports that changed on disk.

**Create and Open** saves `job_assets/cg/<name>/<name>_v001.hip`, creates `geo/`
and `assets/`, sets `$JOB` to the asset folder, and launches Houdini. Existing
`Job_Assets` folders are reused. Creation requires a new name; version existing
assets in Houdini. Filename buttons beside Job Assets open each asset's latest
numeric `.hip` version; right-click a button to open its folder in Explorer.

For shot assets, right-click **Assets** on the shot card and choose **Create CG
Asset**. The same dialog shows the shot name and discovers only that shot's
matchmove camera exports, including its configured matchmove path. Browse can
add other exports. The destination is
`<shot>/shot_assets/cg/<name>/<name>_v001.hip`, with `geo/` and `assets/` beside
the scene. Existing `Shot_Assets` folders are reused. CG creation does not
create a matchmove folder. Names are unique within each shot, so another shot
or job can use the same asset name.

Orange filename buttons on the shot card open the latest asset versions;
right-click opens their folders in Explorer. Buttons wrap in narrow cards,
shorten long filenames visually, and follow the 3DE controls' compact-mode
visibility. Full filenames and paths remain available in their tooltips.

For Blender, choose **Blender** in the same dialog. Checking a 3DE
`*_blender.py` export executes it in background Blender. Each export gets its
own collection. The first checked export supplies the active camera and render
settings. Camera, parent and lens animation and camera plate timing move
together to frame 1001. With no exports checked, enter a duration to create
an empty Blender scene.

**Create and Open** saves `<name>_v001.blend` in the job or shot CG asset
folder. For both Blender and Houdini, existing filenames can include descriptive
text between the asset folder name and the trailing version, such as
`park/park_blockout_version_12_v01.blend`. Spaces, underscores, hyphens and
dots are accepted as separators. The filename button opens the highest trailing
version number in the folder. Set **Blender
Executable** in Settings if Blender is unavailable on `PATH`.

Set **Houdini Executable** in Settings if Houdini is not available through `HFS`
or `PATH`. Its matching `hython` is required, together with an available
commercial licence. Workers use factory Houdini paths and isolated preferences;
opening the saved `.hip` directly bypasses the personal `123.py` new-scene
picker. The original startup script is not modified.

Run the live creation/reopening check with an available licence:

```bash
venv/bin/python test/houdini_cg_acceptance.py --houdini /path/to/houdini
```

Add `--export /path/to/camera_hou.py` once per real camera export to validate
those files. Without exports, the check generates two representative cameras.
Add `--scope shot` to validate the shot destination instead of job assets.
The check creates all scenes under the protected application cache and removes
them afterward. Interactive opening and the absence of a competing startup
dialog should also be checked in the desktop application.

## Model library

Open **Settings → Models** to change the download folder (default `~/Shotbox Models`),
rescan, or locate existing files in place. This folder can be shared or read-only
when its weights are already present. Hover over a preset’s status to see its
verified paths. The first scan checks file contents and can take several minutes
for the full Matte pack. Downloads start after you confirm the missing files,
size, and destination. Retry an interrupted download to resume when supported.

Depth Pro uses the selected checkpoint and a shared field-of-view checkpoint.
Matte, Roto, and the Nuke integration use the same six components. For gated
Matte downloads, accept access on Hugging Face and sign in locally using
`hf auth login` or set `HF_TOKEN` before launching Shotbox.
The `.cache/model-checksums` directory stores verification receipts. Clearing
the cache causes the next scan to verify the external files again.

## Cache and temporary files

Runtime caches and disposable working files live in `.cache` beside `main.py`,
including on Windows and macOS. EXR preview proxies use `.cache/exr-previews-v1`;
thumbnail uploads, exports, and Nuke/3DE requests use `.cache/temp`.
ARRIRAW thumbnail decoding uses Nuke when PyAV has no decoder, with temporary
frames and Nuke caches in `.cache/temp/thumbnail-nuke-*`, removed after decoding.
Runtime setup downloads and disposable installation files also use `.cache/temp`,
protected while setup runs. Persistent Python, setup tools and environment
backups live under `.runtime` and are not deleted by Clear Cache.
CG scene preparation uses `.cache/temp/cg-asset-*`, protected until its
worker exits. It includes isolated worker preferences, requests, diagnostics
and prepared scenes; these files are disposable.
Proxy JPEGs sit directly inside each job folder, named
`original_frame_name_<unique_id>.jpg`. The stable suffix identifies the source
path, keeping matching names from different shots and sequences separate.
Source-change checks are stored inside the JPEG metadata. Existing hashed or
nested proxies migrate when their sequences reopen.
Precomp EXR previews sample at 10 fps to reduce preparation work while retaining
the shot's normal timing. Hovering a folder in the right-click Precomp menu
shows its preview without waiting for the folder submenu to open. The panel
moves beside the submenu when it opens without restarting preparation.
Hovering first shows a still from the EXR while the
playback proxy is prepared, then switches to playback automatically. The still
loads independently of queued proxy jobs; its loading indicator sits in the
corner once an image is visible.
Moving away cancels queued preview work for that folder. Temporary read failures
retry on the next hover, and an open folder preview resumes after cache clearing.
See [preview verification](docs/EXR_PREVIEW_VERIFICATION.md) for lifecycle tests
and the Python 3.11/3.13 comparison.

Use **Settings → Cache → Clear Cache** to remove cached previews and unused
temporary files. The button clears in the background, stops preview preparation,
and keeps temporary files needed by running exports or external applications.
Previews rebuild when opened again. The `.cache` directory is ignored by Git.
**Open Cache Folder** opens that directory in your system's file browser.

**Development rule for Codex, other coding agents, and human developers:** all
new runtime temporary files and disk caches must use the shared `app_cache`
helpers and the frontend `.cache` folder. Follow the cleanup requirements in
[AGENTS.md](AGENTS.md#runtime-cache-and-temporary-files).

## Main Live Modules

- `main.py` wires the application tabs and startup behavior.
- `page_nukedash.py` is the primary task / Nuke dashboard.
- `page_assignment_board.py` is the active assignment board implementation.
- `review_page.py`, `activity_page.py`, and `import_xml_v2.py` are active feature pages.

## Review renders and colour management

**Timeline Review** is a separate desktop tab for reviewing assembled edits,
versioned MP4 previews, tasks and frame annotations using the existing backend.
See [Timeline Review](docs/TIMELINE_REVIEW.md) for controls, media requirements
and verification. Choose it as the Default Tab in Settings if desired.

Use **Play Render** to play the latest MOV or EXR sequence in a shot's
`renders/comp` folder. While viewing a render, the button changes to **Play Preview**
to return to the chosen preview at the current playback time. If a shot has only
previews or only renders, the button plays the selected media. The **Media**
selector lists versions for the active mode: previews in preview mode and
renders in render mode. Shots without previews remain available for render review.
Switch versions with the selector or Up/Down to keep the playback time and
paused/playing state, as in Quick View. Shorter versions clamp to their last
frame; moving to another shot starts at the beginning.

For a supervisor and team watching together, choose shots from **Review** or use
**Previous/Next** (Page Up/Page Down). Render mode stays active between shots;
a missing render stops playback and offers an explicit switch to the preview.
**Play Timeline** plays from the current shot through the remaining shots, stops
at missing media, and restores your loop setting when finished. Manual shot or
version selection ends timeline playback. **Loop** repeats a shot or its In/Out
range. Use `[` and `]` to set the range at the current frame and `\` to reset it.
Version comparisons keep that range at the same playback times; changing shots
resets the range to the whole shot.

**Present** (F11) opens the same player full-screen, retaining playback position
and the visible shot, version, and transport. Escape returns to the normal tab.
**Drawing** reveals the annotation tools; selecting a drawing tool pauses
playback. EXR frame counters use the sequence's source numbers; movie counters
start at 1001. Review automatically loads the active range into its frame cache,
including while paused. Pressing Play waits for those frames to load, then plays
the cached images at the selected FPS. EXR reads, movie decoding, and OCIO
processing run during loading; cached loops and frame stepping reuse the images.
The cache row shows loaded frames and RAM usage; **Load Frames** loads the current
range and retries unavailable frames. **Cache RAM** defaults to 1 GB, can be raised
up to 8 GB, and is remembered in workstation settings. Ranges larger than the
budget load in sections, with playback holding its frame while the next section
loads. Increase RAM or shorten In/Out to keep a whole range cached. Changing
sources, resolution, or OCIO settings rebuilds the cache. Pausing during loading
cancels automatic playback while frame loading continues.

Up to three background reads run together within the display-cache budget.
Ordinary RGB(A) EXRs use a decoder that lets the interface stay responsive;
layered EXRs read their RGB channels together without loading unrelated passes.
Loading time depends on storage and CPU speed. Review currently plays
images only; movie audio is not played.

Use **Resolution** beside the playback status to choose **Full**, **Half**,
**Quarter**, or **Eighth**. Full is the default for detailed QC. Lower settings
reduce the displayed pixel dimensions before OCIO processing, which helps with
expensive transforms such as ACES 2. Changing resolution retains the current
frame, playing/paused state, and In/Out range. Return to Full to inspect
fine detail. EXR decompression still reads the source frame at its original size.

Click **OCIO** to expand the colour controls. Choose an `.ocio` file, the `OCIO`
environment configuration, or the built-in ACES studio configuration, then select
Input, Display, View, and Look. EXRs default to the shot colourspace or ACEScg;
movies default to sRGB when the configuration provides that space. Input choices
are remembered separately for EXRs and movies. The OCIO configuration and
selections are saved with the existing application settings.

OCIO starts off unless saved settings or an environment configuration enable it.
With OCIO off, floating point EXRs are clipped for display without a colour
transform. With it enabled, the display transform runs on floating point pixels
before screen conversion. It does not modify render files. EXR reads run in the
background with a bounded display-frame cache. The **FPS** control sets playback speed without
changing the source's frame count. EXR sequences use the current rate, initially
24 fps; movies start at their encoded frame rate.

Review selectors use available row space and open wider menus for long names.
Long selected values use ellipses, retaining render version suffixes; hover for
the full label and source path. Popup menus stay within the current screen and
support arrow-key selection without triggering Review playback shortcuts.

Install the updated `requirements.txt` for the OpenColorIO Python bindings.
The pipeline uses the official [OCIO viewing API](https://opencolorio.readthedocs.io/en/latest/api/apphelpers.html)
and [OpenEXR Python reader](https://openexr.com/en/latest/python.html).


## Conformed render indicator

The shot card’s Push to DVR/render button is green when its latest available
render matches Last Conform. It updates after a successful Resolve push or
background refresh, and returns to its normal colour when a newer render appears
or the render becomes unavailable. The indicator also works in compact and grid
views. MOV/EXR display suffixes and EXR frame ranges do not change version matches.

## Shot card task visibility

Use **Show tasks** in the filters row, beside **Hidden tasks**, to show or hide
task sections on shot cards, including their task headers and Add Task buttons.
The preference is remembered across restarts and applies to all dashboard layouts
and jobs.
Task data and the existing task filters are preserved when sections are hidden.

## Shotbox Matte Toolbox and Nuke integration

Open **Toolbox → Open Shotbox Matte** for the owned Matte pop-out. Its source
and backend live in `toolbox/shotbox_matte/`; the Nuke host integration lives in
`plugins/nuke/`. Both ship with the frontend, without model weights or a copied
inference environment.

For a compact single-sequence workflow, right-click a shot's **Precomp** button,
choose its sequence folder, then **Roto**. The popup uses the sequence displayed
in the menu preview. It defaults to 25 FPS, ACEScg, Version up and `_roto`, with
optional inclusive source In/Out, editable generation bounds and a Seed field
defaulting to 42. **Frame processing** switches between **Segments · recommended**
and **Full range · experimental**. It defaults to Segments for each new source;
switching modes updates the plan and summary. The live summary
shows model padding and the provisional output folder; extra model frames are
trimmed before export. **Generate Now** keeps progress and cancellation in the
popup while Shotbox remains usable. **Add to Queue** is reserved for future work.

Matte shares Shotbox's main Python 3.13 environment, including its background
workers. Choose the external library in **Settings → Models**. Install the Nuke
integration from **Settings → Plugins → Shotbox Matte / Nuke**. Restart Nuke after
integration updates. Nuke defaults to frontend `venv`; advanced custom Nuke
interpreter overrides remain supported. Shotbox stays open while Matte is busy.
CUDA generation requires a supported Windows/Linux NVIDIA GPU (Linux glibc
2.34 or newer for the pinned Qt build); macOS retains
the frontend without CUDA inference dependencies.

Matte's worker files, staged EXRs, overwrite backups and export locks use
`.cache/temp/shotbox-matte/`, including retained partial frames after cancellation
or failure. Exporting to another drive or network mount copies files from this
cache to the final output. Setup downloads and default Nuke jobs also use
`.cache/temp/`; active desktop and Nuke sessions protect their files during
Settings → Cache → Clear Cache. `.cache/.lease.lock` is retained as coordination
metadata. Final mattes are written to the chosen production output locations.
See [Matte setup](toolbox/shotbox_matte/README.md) and
[Nuke installation](plugins/nuke/README.md).

[Linux integration verification](toolbox/shotbox_matte/docs/SHOTBOX_INTEGRATION_VERIFICATION.md) records the relocated runtime checks and platform limits.

## Denoise (Windows and Linux)

Click **Denoise** beside **mp4s**, or right-click a shot card's `.nk` button and
choose **Denoise**. Both actions process original source media using
`template_denoise_v01.nk`; an existing compositing script is unnecessary.
Compositing scripts, original footage, and the supplied template remain unchanged.

Choose **Overwrite** (default) to replace the latest matching denoise
version, or **Version up** to allocate the next unused version. Outputs
are scene-linear half-float EXRs under
`renders/precomp/<shot>_DN_v###`. Multiple original clips use the preview-style
`<shot>_plate_01_DN_v###` naming. If no version exists, either choice starts at
`v001`. Successful shorter overwrites remove only matching out-of-range EXRs.
The generated `.nk`, including its fresh noise profile, is saved only to the
worker cache at `.cache/temp/denoise-*/profiled.nk`. Output folders contain EXRs
only. Cancellation or failure can leave partial EXR frames; rerunning Overwrite
replaces them. Cached scripts are disposable and removed by Clear Cache.

Each worker loads a fresh template copy and builds
**Read1 → TimeOffset → Reformat1 → Neat Video → Write1**. It detects the source
range, dimensions, pixel aspect and movie FPS, falling back to the shot FPS
when media has none. Output numbering starts at **1001** without changing
playback speed or duration; a still produces one frame. Widths above **4096**
resize to 4096 with proportional height, preserving pixel aspect. At or below
4096, Reformat is bypassed. Portrait footage follows the same width-only rule.
There is no upscaling, cropping or padding. Height rounds to the nearest pixel.

Movies, image sequences and stills are accepted through Nuke's installed
readers and codecs, with no extension whitelist. Sequence patterns (`####` or
`%04d`) are supported; Nuke also groups numbered image files. Missing sequence
frames and unreadable media produce per-clip errors. The shot's input-colourspace
selection uses the same mapping as previews; defaults are ACEScg for EXR and
sRGB for other inputs. The template's OCIO configuration and Neat filter settings
are retained. Every clip evaluates its first frame and performs fresh
**Auto Profile → Apply** before rendering. Windows uses **F2 → Enter**
in the visible Neat editor. Only `Write1` renders, without a display
transform. Existing editing locks are neither acquired nor released.

Job-wide denoise includes unique originals per shot across all timelines,
including hidden shots. Missing inputs are counted as skipped. Clips run
sequentially; individual failures do not stop the remaining queue. Both actions
share a busy guard. **Cancel**, closing the progress window, and application
shutdown stop the active worker and discard the remaining queue after cleanup.
Progress includes frame counts, a timestamped activity log and **Open Logs**.

The target is **NukeX 17.1v2**, installed and licensed, with Neat Video
**6.1.2** on Linux or **6.1.2 / 6.1.3** on Windows, and
English Neat controls at normal scaling. Configure the Nuke executable in
Settings. Other Nuke 17 minor versions remain supported by the launcher but do
not count toward 17.1v2 qualification. Unknown dialogs and controls stop the job
before rendering with an unverified profile.

Linux batch denoise recognises the Neat Video 6.1.2 small-area warning and
clicks **Use the small area** after matching its text and button. Profiling must
still finish before Apply is clicked. Other confirmation dialogs stop the job.

Linux uses a private authenticated Xvfb display and Openbox:

```bash
# Rocky / RHEL / Fedora
sudo dnf install xorg-x11-server-Xvfb openbox
# Debian / Ubuntu
sudo apt install xvfb openbox
```

Normal Shotbox runtime setup installs Python Xlib. Windows now **tries a hidden
private desktop first**. Nuke and Neat still create GUI windows, but they are
isolated from your displayed desktop. F2 and Enter are posted directly to the
owned Neat window, without screen matching, global keyboard injection or a
desktop switch. This is an experimental hidden GUI workflow, not a Neat CLI API.

The host must confirm committed profile/settings data before rendering. If the
hidden editor does not finish profiling within 90 seconds, posted input fails,
a hidden warning appears, or the editor closes without a committed profile,
Shotbox closes that attempt and retries once using the **working visible
F2/Enter method**. Source errors and failures after profile confirmation are not
retried. Cancel prevents fallback. A successful hidden attempt keeps rendering
on its private desktop.

The activity log identifies hidden mode and any visible fallback. Attempt logs
live under `hidden-attempt` and `visible-attempt` in the job's cache folder;
`attempts.json` records outcomes and `keyboard-input.jsonl` records the transport
inside each attempt. The final `profiled.nk`, media metadata and profile receipt
are also retained at the normal job root. All files stay under `.cache/temp`.

To force the known visible method, set `SHOTBOX_DENOISE_WINDOWS_DISPLAY=visible`
in the environment used to launch Shotbox. Default is `hidden`. In visible mode,
keep Neat active and leave the keyboard alone for F2/Enter. Your Windows display
scaling, including 150%, can remain unchanged. Profile Check is skipped.

Visible Windows F2/Enter profiling and rendering were confirmed working by the
user. The hidden transport and automatic fallback pass mocked regressions;
live hidden Windows operation remains unverified. Linux retains its private
Xvfb display and verified `--tg` launch. macOS is not supported.

Before the versioned editor opens, Windows allows up to two minutes for the
`NeatVideo6 OFX 64` loading window, without clicking or dismissing it.
Other modal windows retain the two-second settling interval. Diagnostics read Windows
accessibility labels when native child controls expose no text. This queries
separate toolkit instances, including Neat's `Qt5152QWindow` and Nuke's Qt 6,
without depending on a readable screenshot. The read-only helper uses
Windows PowerShell/.NET UI Automation on the same desktop, with a
four-second timeout and cancellation support. On another failure, use **Open
Logs** and share `unexpected-dialog.json`, including its `accessibility` section.
If accessibility is unavailable, that section records the reason; the helper
log is `dialog-accessibility.log`. A successful accessibility query can still
return only the window title, as observed for the `Information` dialog.
The PNG may still be black. Unknown dialogs
still stop the job without being dismissed.

Run the Windows acceptance command from the frontend directory:

```powershell
.\venv\Scripts\python.exe test\denoise_windows_acceptance.py --nuke "C:\Program Files\Nuke17.1v2\Nuke17.1.exe"
```

If an unreadable Neat warning still blocks profiling, reproduce the most recent
Shotbox job visibly from the frontend directory:

```powershell
.\venv\Scripts\python.exe test\denoise_windows_diagnostic.py
```

This intentionally opens a visible NukeX window using the cached template,
source, colourspace, sizing and first-frame profiling setup. It does not start
a render or dismiss any Neat dialogs. Screenshot the warning before dismissing
it; if the profile editor opens normally, report that instead. Close this Nuke
window when finished. Working scripts, logs and redirected output paths stay
under `.cache/temp/denoise-visible-*`. The command prints the selected job and
clip; pass `--request "C:\path\to\failed-job\request.json"` to select another.

The verifier requires the supplied `test/noise_test.exr`, template, Python test
dependencies and `ffmpeg` on PATH for movie fixtures. It explicitly checks
17.1v2, NukeX licensing and plugin loading, then tests the template workflow.
It prints PASS/FAIL and report/log paths. Both UI entry points must also pass
with disposable shots before declaring Windows qualified.

All test outputs and worker logs, captures and recovery copies live under
`.cache/temp/denoise-*`. Active jobs hold cache leases so **Clear Cache** preserves
them. Completed diagnostics can be cleared. `SHOTBOX_DENOISE_XVFB` and
`SHOTBOX_DENOISE_OPENBOX` override Linux display executables for testing.
See [denoise verification](docs/DENOISE_VERIFICATION.md) for evidence and commands.


### Batch MP4 selection and Deadline

Make All Previews lists original clips and latest render previews for the current
job. Clips missing a matching preview file start checked; existing previews start
unchecked, matching each plate and version, including legacy preview filenames.
Tick individual entries or use Select all / Select none, then choose Render
locally or Add to Deadline. The **Overwrite existing MP4s** checkbox starts from
the Preview overwrite setting and can be changed for this batch on either destination.

Deadline uses the configured queues, qualified workers, and project path checks.
Nuke prepares the preview scene locally; each complete MP4 is submitted as one
Deadline task, preserving the local preview template, slate, colourspace, and
quality settings. Submission reports queued job IDs, not completed renders.
Manage or cancel submitted jobs in Deadline Monitor. If submission is uncertain,
check its reported submission reference in Monitor before retrying. Queued jobs
do not update the shot's preview field before rendering.


Batch denoise preselects visible shots missing matching DN EXR precomps under
`renders/precomp`. Empty DN folders count as missing. For shots with multiple
source plates, the shot is selected if any plate lacks a matching DN precomp;
checking a shot includes all its source clips. Hidden shots and existing DN shots start unchecked and remain available
for manual selection. Hover over a shot to see each clip's DN status.

Denoise **Overwrite** and **Version up** are available for both Local and Deadline.
Overwrite targets the latest matching DN version; Version up creates a new one.
Existing outputs remain untouched during preparation and are replaced when the
render runs. Shots with existing outputs still start unchecked.
