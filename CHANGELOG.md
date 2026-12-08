# Changelog

All notable frontend publish changes should be documented in this file.

## Unreleased

### Added

- [2026-12-08 05:44:39 PM +00:00] Add Paul Willis mode for focused Nuke Dash conforming.

- [2026-12-08 02:42:13 PM +00:00] Identify each desktop launch across its API requests.

- [2026-12-08 02:37:16 PM +00:00] Identify desktop API and embedded board traffic in monitor.

### Changed

- [2026-12-08 05:59:11 PM +00:00] Separate conform filenames, frame details, and shot notes.

- [2026-12-08 05:57:30 PM +00:00] Match Paul Willis card heights across all visible rows.

- [2026-12-08 05:55:07 PM +00:00] Match conform thumbnail sizes to the standard shot cards.

- [2026-12-08 05:54:34 PM +00:00] Show conform render filenames, extensions, and actual frame counts.

- [2026-12-08 05:53:01 PM +00:00] Colour conform checklist actions and respect dashboard UI scale.

- [2026-12-08 05:50:22 PM +00:00] Fit more Paul Willis cards per row using compact previews.

- [2026-12-08 05:47:46 PM +00:00] Place Paul Willis previews beside shot details and actions.

- [2026-12-08 05:46:04 PM +00:00] Allow reconforming up-to-date renders in Paul Willis mode.

- [2026-12-08 05:45:37 PM +00:00] Remove note text from Nuke Dash hover tooltips.

### Fixed

## 6.4.5 - 2026-12-07

### Added

- Open Nuke Dash file actions from board shot cards.

### Fixed

- Open board folders through unmapped Windows project shares.

## 6.4.4 - 2026-12-04

### Changed

- Show board buttons directly on the pop-out top bar.

## 6.4.3 - 2026-12-04

### Added

- Switch between common and user boards from pop-outs.

## 6.4.2 - 2026-12-04

### Added

- Enable Windows Boards click-through with a clickable resume button.

## 6.4.1 - 2026-12-04

### Fixed

- Fix Windows Boards pop-out crash loading the menu script.

## 6.4.0 - 2026-12-04

### Added

- Import reference videos from outside the active job.
- Select common or personal boards and pop out either canvas.
- Open shot scripts, projects, and folders from preview links.
- Add pop-out toolbar modes and keep click-through canvas-only.
- Pop out the current board directly from its tab.
- Control pop-out board modes from the ShotBox dock menu.

### Changed

- Start board pop-outs with visible menus and overlay modes off.
- Label Always on top and verify native window stacking.
- Remove Hide UI from board pop-outs and dock shortcuts.

### Fixed

- Install and enable embedded Boards on Windows x64.

## 6.3.2 - 2026-12-04

### Changed

- Enable Job Boards by default for all desktop users.
- Default depth renders to EXR only in a sibling folder.
- Use shot card camera and focal length for depth renders.
- Use Shotbox’s PyQt6 binding for both Depth Pro windows.

### Fixed

- Keep main window visible when first opening Boards.

## 6.3.1 - 2026-12-03

### Fixed

- Restore Google Images drag-and-drop in desktop boards.
- Launch Depth Pro with Shotbox’s shared Python environment.

## 6.3.0 - 2026-12-03

### Added

- Open single-shot depth renders from the Precomp menu.
- Manage shared models and download missing weights from Settings.
- Add Depth Pro 2 toolbox window.
- Use selected ShotBox artist for anonymous board cursors.
- Add job-following Boards tab alongside pinned Toolbox windows.
- Name dropped workstation media before uploading in Boards.
- Pair Toolbox Boards through an explicitly approved browser session.
- Add optional Linux WebEngine packaging and runtime qualification tests.
- Extract single native file drops with strict MIME validation tests.
- Reveal and place renders within authenticated job bindings.
- Open per-job Toolbox board windows with browser fallback.
- Test board sign-in, isolation, retry, and window cleanup.

### Changed

- Open linked board files’ containing folders from server buttons.
- Require Boards feature parity across web and frontend editors.
- Number depth EXRs from 1001 with four-digit padding.
- Open Toolbox boards using singular job URLs.
- Enlarge review picture with collapsible controls and compact task lanes.

### Fixed

- Link mounted job files from studio LAN board sessions.
- Display online board images and open their source URLs.
- Restore browser image drops in both desktop board views.
- Reuse standalone frameless controls in embedded Job Boards.
- Reuse authenticated board sessions until logout or workspace switch.
- Dispose launcher QObjects before QApplication teardown; test clean process exit.

## 6.2.6 - 2026-12-02

### Added

- Offer Retry and Ignore when opening offline projects.
- Prompt to update outdated plugins when ShotBox starts.

### Changed

- Match thumbnail versions to source media and retain repeat captures.
- Store versioned thumbnails in each shot’s shot_assets/thumbnails folder.

### Fixed

- Prevent project file actions from recreating missing job folders.

## 6.2.5 - 2026-12-02

### Added

- Added Auto Find for Windows preview executables.

### Changed

- Default reference opacity to 0% and volume to 100%.

### Fixed

- Preserve live $HIPNAME expressions during Houdini incremental saves.

## 6.2.4 - 2026-12-01

### Added

- bump

## 6.2.3 - 2026-12-01

### Added

- Allow local previews to use interactive Nuke licences.
- Add synchronized reference audio and volume to Timeline Review.

## 6.2.2 - 2026-12-01

### Changed

- username-based profile storage and the backend migration command.

### Fixed

- Show the server-reported profile filename in Settings.

## 6.2.1 - 2026-11-27

### Added

- [2026-11-27 10:26:55 AM +0000] Show Blender and Houdini logos beside CG asset filenames.

### Changed

- [2026-11-27 10:24:59 AM +0000] Discover versioned CG scenes with descriptive filenames.

## 6.2.0 - 2026-11-27

### Added

- Create Blender job and shot assets with matchmove cameras.
- Configure automatic login delay, defaulting to one second.
- Toggle terminal visibility for Linux application menu launches.
- Use shot duration when creating Houdini CG assets.

### Changed

- Automatically inspect checked cameras before creating CG assets.
- List every startup tab and label legacy import tabs.
- Open Create CG Asset as an independent desktop window.

### Fixed

- Center the login picker over the dashboard during startup.
- Continue dashboard polling when a shot scan loses access.

## 6.1.6 - 2026-11-25

### Changed

- Tested preview recovery after project share login failures.

### Fixed

- Handle inaccessible previews during dashboard refresh and Quick View.

## 6.1.5 - 2026-11-25

### Changed

- Removed bundled rockybtw user settings.
- Tested shot card recovery after share authentication failures.

### Fixed

- Handle inaccessible asset shares during shot refresh and actions.

## 6.1.4 - 2026-11-25

### Fixed

- win

## 6.1.3 - 2026-11-25

### Fixed

- win

## 6.1.2 - 2026-11-25

### Fixed

- win

## 6.1.1 - 2026-11-25

### Fixed

- win fix

## 6.1.0 - 2026-11-25

### Added

- Added profile colours and smooth, pausable countdown rings.
- Prepare task rows during remaining profile picker time.
- Preload dashboard shots during the artist picker countdown.
- Load artist settings and identity before desktop startup.
- Added standalone VFX profile picker with horizontal initial circles.

### Fixed

- Show failing Houdini executable paths during CG asset creation.
- Fix frame range reporting in Houdini acceptance checks.
- Preserve source framing in MP4 previews at 1080 pixels tall.
- Detect timeline import destinations from project folders.
- Open Job Assets on left-click, with menu on right-click.
- Render full Nuke project ranges in batch denoise.
- Resolve relative ARRIRAW plate paths when loading preview timing.
- Load offline references saved as Windows network paths.

## 6.0.1 - 2026-11-18

### Added

- nothing

## 6.0.0 - 2026-11-18

### Added

- Added runtime storage traces and batching release gates.

### Changed

- Extended Nuke activity grace to five minutes after edits.
- Batched Nuke uploads while retaining minute-level recovery.

## 5.8.2 - 2026-11-17

### Changed

- Verify denoise timing, frame numbering, and edit FPS precedence.

### Fixed

- Apply saved cut ranges and retimes to denoising.
- Match equivalent image sequence padding in saved timing scripts.

## 5.8.1 - 2026-11-17

### Added

- Add draggable, rotatable reference wipes with swap and reset.
- Automatically load saved timeline references using workstation path mappings.
- Overlay offline reference movies with synchronized timing and opacity.

### Changed

- Verify wipe rendering, gestures, zoom, playback, and fullscreen.
- Test delayed reference rendering, continuous playback, and failure recovery.
- Test actual preview encoding from 6K sources at 60fps.
- Verify saved references, missing files, and preserved manual selections.
- Verify OG preview timing locally and in prepared scenes.
- Require desktop and web review feature parity going forward.
- Verify reference alignment, compositing, cancellation, and playback integration.

### Fixed

- Prevent reference overlay flicker while playback frames decode.
- Preserve HD resizing for retimed previews; correct OCIO view.
- Apply saved OG cut ranges and retimes to previews.

## 5.8.0 - 2026-11-16

### Added

- Discover matching offline references by filename and export date.
- Add collapsible import timeline and aligned reference video preview.
- Add online reference selection and handle-aligned Nuke retimes.
- Highlight selected review cards and navigate by clicking cards.
- Add JKL timeline playback shortcuts with bidirectional double speed.
- Verify timeline timing, playback, drafts, and existing API integration.
- Add independent Timeline Review tab, tasks, versions, and annotations.
- Relink raw extensions using unique stems and validated timecodes.
- Add separate raw media folder drop zone and matching.
- Load dropped XML timelines without scanning surrounding media.

### Changed

- Extract reference offset calculation; verify varied lead-ins and rates.
- Move reference picker into its own numbered import card.
- Match review colours and interaction states to web styles.
- Move advanced review task fields into left details panel.
- Match Timeline Review sidebar and compact composer to web.
- Open single-shot creation at full-form height within screen bounds.
- Make timeline review column resize dividers easier to see.
- Default task creation off for timeline and single-shot imports.
- Allow further picture and timeline zooming out during review.
- Verify ten-frame proxy handles and bounded Nuke retime ranges.
- Document desktop timeline review controls and media requirements.
- Probe only timeline candidates when scanning raw media folders.
- Show current scan folder beside timeline import progress.

### Fixed

- Align trimmed reference edits to matching editorial frame spans.
- Decode unsupported MXF thumbnails through Nuke with reviewed IDTs.
- Quarantine unavailable-shot uploads without blocking subsequent Nuke time delivery.

## 5.7.5 - 2026-11-16

### Added

- Show hours remaining until 6 PM beside application version.

## 5.7.4 - 2026-11-16

### Fixed

- Recognize mapped Windows project shares when verifying Nuke shots.

## 5.7.3 - 2026-11-16

### Fixed

- Pass extended Windows paths through SQLite queue connections.

## 5.7.2 - 2026-11-16

### Fixed

- fix win
- Nuke installation now registers and updates the time plugin.

## 5.7.1 - 2026-11-13

### Added

- win

## 5.7.0 - 2026-11-13

### Added

- nuke time calc system

## 5.6.0 - 2026-11-04

### Added

- Detect new render outputs asynchronously with retryable activity reporting.

### Changed

- Standardize loading, creation, and Review as movable dialog windows.

## 5.5.0 - 2026-11-03

### Changed

- Make Quick View movable without popup screenshot input grabs.
- Replace Roto dimensions with five clip-aware size presets.

### Fixed

- Fix Windows mount mismatches during shot and Nuke generation.
- Restore configured Quick View size using a floating dialog.
- Prevent unnecessary ellipses in fitting Nuke button labels.
- Widen Nuke buttons; move Render below when space runs out.
- Fix Create Task opening size and verify dialog layout.

## 5.4.4 - 2026-11-02

### Fixed

- 3de v fix

## 5.4.3 - 2026-11-02

### Added

- Show compact frame-reference badges between task titles and notes.
- Select batch MP4 clips for local or Deadline rendering.
- Add shot checkboxes before starting batch denoise.
- Add producer workboards and nine charts to PDF reports.
- Add frontend PDF report prototype with activity charts and thumbnails.
- Create shot Houdini assets with cameras and orange launch buttons.
- Test shot CG scope isolation, cancellation, paths, and layouts.

### Changed

- Leave hidden shots unchecked in batch denoise selection.
- Allow Deadline denoise overwrite and per-batch MP4 overwrite selection.
- Preselect batch MP4 clips missing matching preview files.
- Preselect batch denoise shots missing matching DN precomps.
- Refine PDF pagination, shot summaries, approval details, and navigation.
- Omit input transforms from generated shot notes.

### Fixed

- Fix 3DE version selection and prevent destination overwrites.
- Test 3DE versioning, save failures, collisions, and copy cleanup.
- Keep frame-reference badges within responsive task layouts without overlap.
- Repair task-style fixtures for current shot action controls.
- Accept verified Neat small-area confirmations during Linux batch denoise.
- Preserve connected degrain stamp positions during Nuke file creation.
- Test degrain placement across stamp ordering and custom templates.
- Prevent PDF chart legend overlap on larger jobs.

## 5.4.2 - 2026-10-29

### Changed

- Style Houdini asset buttons like 3DE with orange accents.

## 5.4.1 - 2026-10-29

### Added

- Test 3DE launch paths and preserve startup failure diagnostics.

### Fixed

- Fix 3DE headless launches from Windows paths containing spaces.

## 5.4.0 - 2026-10-29

### Added

- Create job CG assets with cameras and Houdini launchers.
- Test Houdini asset timing, cancellation, saving, and dashboard integration.
- Open job matchmove projects through a separate filename button.
- Test Deadline cache cleanup, recovery, and active-worker protection.
- Mark latest renders green when matching their last conform.
- Show/hide shot tasks from filters row; remember visibility preference.
- Preview matchmove precomp sequences before creating 3DE projects.
- Test additional matchmove creation and preserve existing project versions.
- Test folder opening, filename updates, and styled narrow-grid layouts.
- Open existing shot matchmove projects through dedicated 3DE buttons.
- Test 3DE visibility, project selection, errors, and layout switching.
- Create job matchmove projects across timelines with labelled sequences.
- Test matchmove menus, job persistence, and legacy project compatibility.
- Support qualified Windows/Linux Deadline denoise workers and path preflight.
- Detect single-shot durations; support EXRs, metadata, and editable notes.
- Support sixteen single-shot layers with scrollable media review.
- Set up multiple denoised plates with connected Stamps branches.
- Configure Deadline chunks and concurrent tasks per worker.
- Submit denoise profiles to Deadline with persistent job receipts.
- Render local projects through the verified local Linux worker.
- Allow editing timeline names in import settings.
- Import Resolve DRT timelines with constant-speed retimes and validation.
- Show additional original clip counts beside shot source filenames.
- Test clip menus, timeline scoping, deduplication, and plate identity.

### Changed

- Add humorous Houdini licence errors suggesting checking with Jack.
- Show separate job 3DE buttons; wrap projects across rows.
- Document and test multiple projects, version refreshes, and removal.
- Style 3DE buttons with purple accents and charcoal backgrounds.
- Document purple styling; verify text-only buttons across interaction states.
- Keep project creation in Job Assets; move existing-project access.
- Document and test job filename buttons, refreshes, and folders.
- Stop creating timeline import sidecars; preserve existing legacy files.
- Document and test imports, thumbnails, and denoise without sidecars.
- Keep Deadline submission files in cache; delete resolved artifacts.
- Document temporary Deadline receipts and legacy reconciliation.
- Document and test render conform indicators across views and refreshes.
- Document and test task visibility across layouts and reloads.
- Test preview lifecycle and clean up closed matchmove menus.
- Allow additional matchmove creation from Assets using existing paths.
- Shorten matchmove labels; add work/export folder actions and tests.
- Show 3DE filenames and document right-click folder access.
- Document dedicated 3DE buttons and simplify Assets menus.
- Rename folder controls label to Assets.
- Stop creating timeline assets; preserve access to legacy folders.
- Document matchmove workflows and backend migration deployment order.
- Verify mixed-farm renders, chunk boundaries, and dashboard submissions.
- Enable Nuke path mapping with documented configuration rollback.
- Test movie durations, EXR thumbnails, notes, and Nuke playback.
- Use dated 12-hour timestamps for pending changelog notes.
- Use plain denoise Retimes starting at 1001; increase spacing.
- Extend timeline import and shot linking to sixteen video layers.
- Parallelize Linux denoise batches without changing image settings.
- Move project path button left of the destination path.
- Move denoise into each original clip's context menu.
- Limit batch denoise to the selected timeline's original clips.
- Document source denoise scope and single/batch output naming.

### Fixed

- Clear stale file polling targets before reloading shot cards.
- Keep filename buttons aligned with other grid action controls.
- Only show Timeline Assets when its folder already exists.
- Match Job Assets styling to timeline assets controls.
- Show latest 3DE version per project across asset menus.
- Set every denoised Read input transform to ACEScg.
- Preserve aspect ratios; only downscale sources wider than 4096.
- Copy complete EXR sequences and preserve native source frame ranges.
- Recover configured project shares when Deadline roots are empty.
- Preserve selected plate outputs and ignore unrelated missing clips.

## 5.3.0 - 2026-10-27

### Added

- Show import readiness, shot counts, and responsive review panels.
- Test focused inputs, page scrolling, dropdown lists, and keyboard editing.
- Show animated loading feedback while scanning folders and parsing timelines.
- Apply detected clip IDTs and ACES display to thumbnails.
- Verify thumbnail colour transforms, overrides, and mixed-camera plate selection.
- Accept folder drops across the entire Import Timeline panel.
- Test folder drops, XML defaults, and protected dialog behavior.
- Test lowercase asset creation and legacy folder compatibility.
- Show retime percentages in shot notes and Nuke backdrops.
- Read preserved ARRI lens metadata from managed MXF headers.
- Include lens names and focal lengths in shot notes.
- Show camera and lens metadata in Nuke info backdrops.
- Test embedded metadata parsing, preserved notes, and Nuke backdrops.
- Detect per-clip input transforms from media and camera metadata.
- Append detected camera make and model to shot notes.
- Test colour detection, mixed-camera imports, and preserved shot notes.
- Added folder timeline imports with reviewed local media matching.
- Added XML/OTIO timing choices, fractional retimes, and uneven handles.
- Added frontend import sidecars and native Nuke acceptance checks.

### Changed

- Use Shotbox orange for timeline controls and glowing tab.
- Refresh Import Timeline with modern cards and clearer controls.
- Import either XML or OTIO using only selected-file timing.
- Verify independent timeline selection and retain legacy import regressions.
- Document mandatory scrolling protection for all frontend input controls.
- Automatically select a single XML timeline ahead of OTIO.
- Create lowercase asset folders while reusing legacy title-case folders.
- Remove source and timing diagnostics from Nuke info backdrops.
- Combine camera make/model into one notes and backdrop line.
- Label inferred colour-space assumptions and allow manual transform overrides.
- Renamed XML Import page labels to XML Import V2.
- Removed unused Portable scripts checkbox from import pages.
- Highlighted new Import Timeline tab with a golden glow.
- Documented timeline imports and expanded XML regression coverage.

### Fixed

- Prevent wheel scrolling from changing inputs throughout the application.
- Preserve scan cancellation status after background parsing finishes.
- Preserve thumbnail precision and avoid transforming rendered previews twice.
- Find legacy metadata and matchmove within mixed-case asset layouts.
- Keep shot in/out on editorial timelines, separate from Nuke.
- Install missing OTIO dependency in the actual frontend runtime.
- Verify OTIO during setup and explain module loading failures.
- Detect timeline handles automatically from available local media ranges.
- Start imported clips at 1001 with correct edit cuts.
- Preserve template timing nodes for clips at normal speed.
- Fixed black MXF thumbnails from invalid camera colour metadata.
- Generate thumbnails from primary plates when previews are unavailable.

## 5.2.14 - 2026-10-27

### Added

- Add hidden Windows profiling with direct F2/Enter messages.
- Test hidden key dispatch and visible fallback lifecycle.

### Changed

- Try hidden Windows denoise before the working visible method.

### Fixed

- Preserve cancellation and profile metadata across Windows denoise attempts.

## 5.2.13 - 2026-10-27

### Added

- Verify hotkey ordering, cancellation, and committed profile rendering.

### Changed

- Automate Windows Neat profiling with F2, then Enter.

### Fixed

- Confirm committed keyboard profiles before saving and rendering EXRs.

## 5.2.12 - 2026-10-27

### Added

- Record DPI, recognition scores, and actual mouse input coordinates.
- Test UHD mouse input, partial failures, and DPI cleanup.

### Changed

- Use real mouse clicks for visible Windows denoise controls.

### Fixed

- Align Windows denoise capture and clicks using physical coordinates.

## 5.2.11 - 2026-10-27

### Added

- Add Windows screenshot fixtures and control recognition regression tests.
- Test unfocused denoise, covered controls, and screen coordinate checks.

### Changed

- Record Windows control scale calibration in denoise job logs.

### Fixed

- Recognize Windows Neat controls using captured, scale-adjusted Windows references.
- Distinguish disabled Apply and preview controls before advancing denoise.
- Replace foreground gating with Neat control visibility checks.

## 5.2.10 - 2026-10-27

### Added

- Test visible denoise ownership, capture, focus, sequencing, and cleanup.

### Changed

- Run Windows denoise visibly; document foreground profiling requirements.

### Fixed

- Capture visible Neat pixels instead of requesting offscreen painting.
- Report persistently black captures before the full profiling timeout.

## 5.2.9 - 2026-10-27

### Added

- Add Windows Profile Check step before applying denoise profiles.
- Test loading waits, ordered profiling clicks, and preview readiness.

### Changed

- Accept Windows Neat 6.1.3; document remaining native verification.

### Fixed

- Allow Windows input preparation to finish before reporting dialog failures.

## 5.2.8 - 2026-10-27

### Added

- Add visible Windows profiling diagnosis without automatic rendering.
- Test diagnostic setup isolation, launch, and profiling lifecycle.

## 5.2.7 - 2026-10-27

### Added

- Test language-bar filtering while preserving genuine plugin warnings.

### Fixed

- Exclude Windows input helpers from denoise modal detection.

## 5.2.6 - 2026-10-27

### Added

- Record window dimensions when denoise capture remains unavailable.
- Test Windows GUI launch and host shutdown lifecycle.

### Changed

- Profile each clip's first frame on Windows and Linux.
- Launch Windows denoise with full NukeX GUI privately.
- Document Windows launch hypothesis and remaining verification.

### Fixed

- Retry temporarily empty Windows profiling windows before failing.
- Preserve plugin warning details when dialog screenshots fail.

## 5.2.5 - 2026-10-27

### Added

- Read separate Qt denoise dialogs through Windows accessibility.
- Test accessibility cleanup, timeouts, cancellation, and transient denoise windows.

### Changed

- Document Windows diagnostic retry and pending native qualification.

### Fixed

- Allow opening Windows denoise dialogs time to settle.

## 5.2.4 - 2026-10-27

### Fixed

- Ignore local EXR fixture and remove oversized unpushed history.

## 5.2.3 - 2026-10-27

### Added

- Denoise original media using versioned template outputs.
- Added native template, media, lifecycle, and Windows acceptance checks.

### Changed

- Recorded real three-shot denoise and versioning verification.
- Store profiled Nuke scripts exclusively in the worker cache.
- Removed saved-comp denoising and legacy acceptance/benchmark tools.
- Migrated denoise regressions to template-only media requests.
- Label denoise output choices Overwrite and Version up.
- Limit denoise width to 4096 without upscaling.
- Documented template workflow and pending Windows qualification.

### Fixed

- Apply shot IDT before validating denoise media readers.
- Recognize Neat Apply label sizes after fresh profiling.
- Retry transient Linux profiling windows without confirming stale profiles.

## 5.2.2 - 2026-10-27

### Added

- Covered Windows termination races and original-error preservation.
- Capture native dialog text when Windows screenshots fail.

### Fixed

- Wait for job termination before closing Windows workers.
- Retry black Windows captures using bounded client painting.

## 5.2.1 - 2026-10-27

### Added

- Added staged NukeX 17.1v2 Windows qualification checks.
- Added native shutdown and batch failure-continuation acceptance.
- Added Nuke 17.0 and verifier failure regression coverage.

### Fixed

- Prevented Windows qualification selecting other Nuke versions.
- Prevented failed Apply clicks leaving profile confirmation receipts.
- Allowed Nuke 17.0 denoise without exact-version restrictions.
- Show actual Nuke startup errors in verification output.

## 5.2.0 - 2026-10-26

### Added

- Added Windows private-desktop denoise backend and process cleanup.
- Added Windows denoise regressions and native verification commands.
- Added Denoise toolbar button for queued job-wide clip processing.
- Added batch denoise cancellation, failure, and native acceptance coverage.
- Added batch preview timing, fidelity, cancellation, and failure coverage.
- Added Qt denoise startup and profile-readiness regression coverage.
- Added isolated denoise timing and thread-count benchmark coverage.
- Covered direct folder hovering and repeated native right-click reopening.
- Added preview lifecycle and Python runtime acceptance coverage.
- Added coverage for queued proxies and late EXR thumbnails.
- Added live denoise console stages, Nuke output, and errors.
- Added background Neat Video denoise from shot-card menus.
- Added denoise cancellation and Nuke acceptance coverage.
- Added deferred-publication, collision, and cross-volume rollback coverage.
- Added Roto processing-mode selection with live plan summaries.
- Added Roto mode switching and worker option regressions.
- Added long-sequence GUI, export, and bridge regressions.

### Changed

- Enabled single and batch denoise actions on Windows.
- Reused headless Nuke workers for faster batch previews.
- Halved measured denoise duration with lightweight Qt startup.
- Documented measured denoise timings and recommended thread settings.
- Close Denoise popup automatically after successful rendering and cleanup.
- Show denoise steps, activity history, elapsed time, and rendering progress.
- Denoise now ignores shot locks and open editing sessions.
- Documented Linux denoise requirements and Nuke verification.
- Unified Python 3.13 defaults across all desktop platforms.
- Removed 250-frame restrictions from Matte and Nuke workflows.

### Fixed

- Preserved native Windows denoise errors in failure reports.
- Show precomp previews on hover without waiting for submenus.
- Fixed EXR preview cancellation, retries, and cache clearing recovery.
- Restored EXR still previews while playback proxies are preparing.
- Fixed Denoise Close button, Escape, and window dismissal.
- Excluded verified denoise workers from editing-session lock detection.
- Avoided hidden autosave recovery prompts before loading denoise scripts.
- Fixed background NukeX loading and Neat Video Apply detection.
- Deferred Matte output folders until successful generation completes.

## 5.1.0 - 2026-10-26

### Added

- Added isolated Python 3.13 qualification with environment evidence.
- Added Python 3.13 migration rollback and compatibility regressions.

### Changed

- Switched normal Linux launches and updates to Python 3.13.
- Centralized runtime selection with platform-specific production defaults.
- Recorded Python 3.13 GPU, Nuke, and migration qualification.

## 5.0.1 - 2026-10-26

### Added

- Added Resolve import isolation and connection error regressions.
- Added Windows launcher coverage for native and Python failures.
- Added Qt logging defaults and override regression coverage.
- Added eight-colour palette strip beneath terminal startup diagnostics.

### Changed

- Documented deferred Resolve scripting library loading.
- Enabled Windows startup fault diagnostics and documented crash reporting.
- Documented optional FFmpeg metadata logging for troubleshooting.
- Documented palette controls and extended terminal banner rendering coverage.

### Fixed

- Deferred Resolve native imports to prevent Windows startup crashes.
- Fixed Windows launcher hiding negative native crash exit codes.
- Suppressed repeated FFmpeg video metadata dumps by default.

## 5.0.0 - 2026-10-26

### Added

- Added logo-derived terminal banner with runtime and dependency versions.
- Added startup banner layout, colour and failure regression coverage.
- Added automatic Python 3.12 migration with recoverable environment backups.
- Added shared-runtime setup, rollback and interpreter regression coverage.

### Changed

- Documented startup diagnostics and terminal colour behaviour.
- Unified Shotbox and Matte dependencies in the main environment.
- Removed standalone Matte launchers, private setup and Windows packaging.
- Updated Nuke defaults while preserving custom interpreters and models.
- Documented shared setup, migration recovery and platform requirements.

### Fixed

- Fixed Matte workers using a different Python than Shotbox.

## 4.5.0 - 2026-10-26

### Added

- Added compact Precomp Roto popup with seed and generation controls.
- Added Roto planning, export, cancellation and lifecycle regression coverage.
- Added cached Matte export and cross-volume recovery regressions.
- Added Linux GPU and Nuke integration verification report.
- Added owned Matte pop-out with isolated GPU worker configuration.
- Added Shotbox-managed Nuke installation and shared model settings.
- Added cross-process cache protection and integration regression coverage.
- Added Precomp folder menus with open and copy actions.
- Added Assets-style corner menu arrow to Precomp.
- Added Roto placeholder for Precomp folders containing EXR sequences.
- Added cached EXR previews beside open folder submenus.
- Added preview tests covering hovering, caching, refresh, failures, and deletion.
- Added preview detection regressions for mixed versions, gaps, and sidecars.
- Added looping EXR sequence playback in Precomp preview panels.
- Added playback regressions covering looping, cancellation, failures, and stale frames.
- Added proxy cache, timing, cancellation, and decoder fallback regressions.
- Added Settings button clearing caches and unused temporary files.
- Added cache clearing, running task protection, and Settings regression coverage.
- Added Settings button opening the frontend cache folder.
- Added centred loading spinner to Precomp EXR preview panels.
- Added proxy naming, migration, invalidation, and nested cleanup regressions.

### Changed

- Clarified maximum Roto height and quality versus generation time.
- Changed Roto lifecycle regressions to exercise Generate Now clicks.
- Shared Matte worker transport and documented compact Roto workflow.
- Defaulted Matte exports to Version up on every launch.
- Shared EXR pixel decoding between playback and menu previews.
- Used small local proxies for realtime Precomp preview playback.
- Bounded preview caches and released closed menu playback images.
- Centralized disposable runtime files under frontend .cache; ignored in Git.
- Documented frontend cache location and Settings cleanup behavior.
- Documented mandatory .cache rule for coding agents and human developers.
- Reduced Precomp previews to 10fps with fewer proxy frames.
- Updated preview sampling and timing regressions for 10fps playback.
- Updated preview regressions to verify spinner loading and cleanup.
- Flattened Precomp JPEG caches into job folders with unique suffixes.
- Preserved existing proxy caches through automatic filename migration.

### Fixed

- Fixed Generate Now crashing when Qt forwarded button state.
- Kept Toolbox Matte staging, backups and locks inside .cache.
- Restored Assets left-click opening folders; retained right-click matchmove options.
- Recognized mixed EXR versions and incomplete sequences for previews.

## 4.4.5 - 2026-10-23

### Added

- Added Windows regressions and native Linux process lifecycle coverage.
- Added live Nuke detector debug output and settings coverage.
- Added configurable Nuke detector interval with live settings coverage.
- Added regressions protecting foreign locks during local cleanup.
- Added Settings buttons clearing this machine's stale or active locks.
- Added cleanup tests covering ownership, heartbeats, failures, and UI updates.

### Fixed

- Cleared unmatched local locks despite unidentified Nuke sessions.
- Matched Windows usernames, mapped drives, UNC paths, and Linux mounts.
- Stopped heartbeats for unmatched local locks during release grace.

## 4.4.4 - 2026-10-23

### Added

- Added regressions for stale lock recovery and identity persistence.
- Added configurable Nuke lock clearing and settings regression coverage.

### Fixed

- Persisted Nuke ownership identities across restarts and lookup failures.
- Recovered stale local locks using their original ownership identities.

## 4.4.3 - 2026-10-14

### Added

- Added regressions for Nuke ownership, heartbeats, launches, and release recovery.

### Changed

- Moved Nuke lock maintenance and claims into a dedicated worker.
- Updated detector test imports for current frontend layout.

### Fixed

- Updated stale lock displays when unchanged heartbeats age.
- Cleaned owned stale Nuke locks across all jobs.
- Preserved stale status until an open Nuke script is confirmed.
- Unified Nuke ownership checks and preserved original heartbeat owners.
- Preserved Nuke lock tracking across version changes and restarts.
- Kept stale Nuke locks and their owners visible.
- Filled shot grid width and preserved left-to-right row ordering.
- Improved grid text contrast, control sizing, and responsive task wrapping.
- Restored jobs dropdown sizing after asynchronous loading and refreshes.
- Made dashboard filter labels readable without clipping.
- Restored single-line filters, separating spacer, and uniform box typography.
- Protected Nuke locks when process detection is uncertain.
- Fixed Nuke Dash filters, hidden shots, and removed jobs.
- Moved dashboard requests into workers; cached artist lookups.
- Made Nuke Dash task creation atomic.
- Corrected preview overwrite, plate selection, cancellation, and save retries.
- Restored scroll positions, thumbnail clearing, and independent refresh pauses.
- Cancelled dashboard callbacks and safely stopped workers during shutdown.
- Fixed assignment moves, rollback, and board data synchronisation.
- Created tasks atomically; corrected deletion counts and stale selections.
- Restored thumbnails; removed repeated artist requests and rejected invalid drops.
- Prevented Create Task fields clipping on differently scaled monitors.

## 4.4.2 - 2026-10-07

### Added

- better review page

### Fixed

- small ui fixes

## 4.4.1 - 2026-10-05

### Added

- Clicking shot thumbnails opens Quick View.
- Update shot thumbnails from the current Quick View frame.
- Click Quick View videos to toggle play and pause.
- Added Thumbs button to refresh all current job thumbnails.

### Fixed

- Resolve activity users after configuring the saved server.
- Apply activity user changes immediately; clear caches between servers.
- Enter creates tasks, including after preset and artist clicks.

## 4.4.0 - 2026-10-05

### Added

- Added optional staggered grid with responsive shot cards.

### Changed

- Sized Nuke buttons to text, giving renders remaining space.
- Renamed grid and card presentation to v02, preserving preferences.
- Moved Assets and Precomp onto v02 cards' second action line.
- Reduced v02 checklist row height and spacing.

### Fixed

- Preserved original clip filenames with width-aware middle ellipsis.
- Kept Nuke and render filenames on single lines.
- Preserved layout attachment when switching shot views.
- Cancelled completion flashes when task widgets are removed.
- Stopped sizing probes shrinking thumbnails and triggering flicker.
- Applied v02 card presentation during initial job loading.

## 4.3.1 - 2026-09-24

### Added

- Settings save automatically, including when leaving or quitting.

## 4.3.0 - 2026-09-22

### Added

- plugins for 3de updater

### Changed

- better settings layout

## 4.2.2 - 2026-09-21

### Added

- vnum

## 4.2.1 - 2026-09-21

### Fixed

- bump test

## 4.2.0 - 2026-09-21

### Added

- auto updater
- toolbox for extra pipeline tools and stuff

### Changed

- old jobs dont show any more ctrl by django admin page hide tage

## 4.1.1 - 2026-09-03

### Changed

- press space on the export to open in default viewer
- small changes to ui

## 4.1.0 - 2026-09-02

### Changed

- quick view hold frame when paused and version is changed

## 4.0.0 - 2026-09-02

### Added

- add Quick View previews to NukeDash thumbnails
- - open Quick View with Space while hovering a thumbnail
- - support video playback with still-image fallback
- - add responsive scrubbing, seeking, mute and looping
- - add scroll-to-zoom, drag-to-pan and centre-based resizing
- - navigate shots with Left/Right
- - navigate preview versions with Up/Down
- - keep the original thumbnail at the top of the version stack
- - add J/K/L reverse, stop and forward playback
- - add comma/period single-frame stepping
- - preserve playback positions between inline and popup previews

## 3.3.3 - 2026-09-02

### Changed

- added sRGB Encoded Rec.709 (sRGB)
- changed to referance from one list  presets
- default is   Input - ARRI - V4 LogC (EI800) - Wide Gamut4

## 3.3.2 - 2026-08-20

### Fixed

- fixed clour spacce when making nk scripts from xml will now use colour spcae selected, again

## 3.3.1 - 2026-08-11

### Added

- path mapping for projects B

## 3.3.0 - 2026-07-27

### Added

- server path remapping, thanks adobe

## 3.2.0 - 2026-07-27

### Changed

- changed the way you star a 3de project and make it more clear to see when a shot or job has a 3de project

## 3.1.0 - 2026-07-13

### Added

- back to work

## 3.0.0 - 2026-04-30

### Added

- mac support! for paul

## 2.0.5 - 2026-04-30

### Fixed

- patch

## 2.0.4 - 2026-04-24

### Fixed

- push to dvr fix

## 2.0.3 - 2026-04-20

### Changed

- better nuke 17 template
- nuke in use says username not machione name

## 2.0.2 - 2026-04-07

### Fixed

- nk template write pathing fix

## 2.0.1 - 2026-04-07

### Fixed

- nuke template fix

## 2.0.0 - 2026-04-07

### Added

- todo list ui option to task cards. and progress buttons

### Fixed

- match move bug

## 1.6.0 - 2026-04-02

### Added

- added check list feature ui

### Changed

- filters on at boot

## 1.5.0 - 2026-03-29

### Added

- timeline bnased 3de

### Changed

- better previews inc fromeexrs

## 1.4.3 - 2026-03-29

### Fixed

- fix

## 1.4.2 - 2026-03-29

### Fixed

- windows fix

## 1.4.1 - 2026-03-29

### Fixed

- fix 3de for win

## 1.4.0 - 2026-03-29

### Added

- 3de matchmove project maker and opening throiugh right clicking assets when a exr is detexted in precomp

### Changed

- made xml logic more robust and can now handle time outs with tries

## 1.3.1 - 2026-03-29

### Added

- Added an explicit Input transform / colourspace selector to the single-shot creation dialog in import_xml_v2.py.
- The single-shot flow now uses the dialog-selected colourspace for .nk creation instead of always using the page default.
- Single-shot creation now supports up to 5 clips in one shot, with the first clip used as the primary/V1 plate and additional clips mapped to V2-V5.

## 1.3.0 - 2026-03-29

### Added

- Import payloads now keep original_clip as the primary copied plate and support original_clips for the full copied-plate list.

### Changed

- XML import now builds shots under VFX instead of nuke, using VFX/timeline>/shot>/....
- Imported source clips are copied into each shot’s local plates/ folder, with duplicate filenames resolved safely, so generated .nk files reference local media instead of external paths.
- New import-created scripts and thumbnails now start at v001 with 3-digit version padding.
- Legacy shot .txt / note-file creation was removed from the import flow.
- XML shot naming was relaxed so prefixes are no longer treated as 3 characters only; 3-digit shot numbering remains (010, 020, etc.) and final names are validated against the shot title limit.

## 1.2.0 - 2026-03-28

### Changed

- Improved Assignment Board sync with NukeDash so current job and timeline selection stay aligned when the board opens or refreshes.
- Added a Show hidden checkbox to Assignment Board so hidden tasks can be displayed without changing the Hide done/approved filter.
- Added a Stop auto refresh checkbox to Assignment Board to pause NukeDash auto-refresh directly from the board.
- Updated refresh pause handling so drag-and-drop pauses and the new manual auto-refresh pause work together correctly.
- Added focused test coverage for Assignment Board job sync, hidden-task filtering, and auto-refresh pause behavior.

### Fixed

- Fixed Assignment Board startup sync so it now loads the same active job as NukeDash instead of defaulting to the first job.

## 1.1.0 - 2026-03-28

### Added

- change log in settings

## 1.0.1 - 2026-03-28

### Fixed

- fixed gap in tasks load when filterd away

## 1.0.0 - 2026-03-28

### Changed

- Reduced task-load cost in Nuke Dash by switching task creation from eager all-at-once rendering to queued incremental materialization. Tasks are now built in small batches, and only for the current timeline instead of every timeline in the project.
- Also added a simple task-load status label in the UI so it shows Loading tasks... while the current timeline is filling in, then Tasks loaded when finished.

## 0.1.4 - 2026-03-28

### Changed

- nothing this is just a test

## 0.1.3 - 2026-03-28

### Fixed

- windows updater

## 0.1.2 - 2026-03-28

### Added

- release manager

## 0.1.1 - 2026-03-28


### Fixed

- windows installer.

## 0.1.0 - 2026-03-28

### Added

- Initial frontend publish versioning with a semantic app version and git commit display.
- Settings page update controls for checking GitHub and launching a self-update.

### Changed

- Windows source install, run, and update scripts now target the current frontend repo layout.
- Added a source-based Linux updater script for git-backed frontend installs.

### Fixed

- Update detection now distinguishes up-to-date, behind, ahead, and diverged git states.
