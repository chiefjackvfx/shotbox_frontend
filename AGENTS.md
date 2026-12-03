# Development changelog

After each development task, use `$update-app-changelog` to record meaningful completed changes in `CHANGELOG.md` under `## Unreleased`, grouped as Added, Changed, and Fixed. If the personal skill is unavailable, follow these instructions directly: use single-line bullets prefixed with the actual Europe/London timestamp and UTC offset (`[YYYY-MM-DD hh:mm:ss AM/PM +HH:MM]`, using a 12-hour clock), avoid duplicates and unrelated pre-existing work, and preserve released history. Limit each note to 10 words, excluding its timestamp and bullet marker. Include internal maintenance, tests, and tooling as well as user-facing changes. Keep timestamps in pending notes; omit them from release-manager fields and new published notes.

Always use the 12-hour timestamp format above, including when applying `$update-app-changelog`; this project convention overrides its default ISO timestamp format. Keep the date, seconds, AM/PM, and Europe/London UTC offset.

Development tasks only update pending notes. Do not bump versions, commit, tag, launch `release_manager.py`, or publish automatically. The user runs the release manager, reviews notes, chooses a version, and uses Commit Release and Push Release explicitly.

# Scrolling and input values

Mouse wheel and trackpad scrolling must never change input values or switch tabs, even when the control has focus. This applies throughout the frontend, including new pages, dialogs, combo boxes, numeric and date/time fields, sliders, dials, and custom inputs.

Scrolling over an input must scroll its surrounding page when possible. Preserve normal scrolling in lists, open dropdown lists, text areas, and scroll bars without committing a new input value. Controls must remain editable through deliberate clicks, typing, and keyboard navigation.

Reuse the application-wide guard in `input_behaviour.py`, installed through `install_input_wheel_guard`. Ensure new custom controls follow the same rule; do not introduce focus-based exceptions that allow scrolling to edit values.

# Runtime cache and temporary files

This development rule applies to Codex, other coding agents, and all human developers working on the frontend.

All new frontend features must store disposable runtime temporary files and disk caches under `shotbox_frontend/.cache`, resolved relative to the frontend installation on every platform.

Use `app_cache.cache_directory("temp")` for working files and pass it explicitly as `dir=` to `TemporaryDirectory`, `NamedTemporaryFile`, or `mkstemp`. Use a named category such as `app_cache.cache_directory("exr-previews-v1")` for reusable disk caches. Avoid system temporary-directory defaults and hardcoded machine paths.

Decorate operations that need temporary files while running with `@app_cache.temporary_cache_task`, so Settings → Cache → Clear Cache preserves those files. New background cache writers must support cancellation and finish outstanding writes before cache clearing deletes their files; clear associated memory caches as well. Keep `.cache/` ignored by Git and document any new cache category when adding it.

# Review feature parity

When changing or adding review features, implement the change in both the desktop
Timeline Review tab (`shotbox_frontend`) and the web timeline review
(`shotbox_backend/tasks/templates/tasks/edit_player.html` and its static assets).
Keep their controls, appearance and behavior aligned where the platforms allow.
The desktop remains independent of hosted/synchronized sessions and custom cursors.
Keep local offline reference files local: never upload or share their contents or
paths through review sessions. Avoid API or database changes when existing
interfaces suffice. Verify both implementations and document platform limitations.

# Boards feature parity

Keep ShotBox Boards features, controls and behavior aligned between the web
editor and the frontend app unless the request explicitly specifies a difference.
Verify changes through the shared editor and both server adapters when applicable.
