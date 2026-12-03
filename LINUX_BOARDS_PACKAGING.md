# Optional Linux embedded Boards runtime

On Linux x86_64, `sh setup_runtime.sh --with-boards` installs the ordinary
frontend/Matte requirements and `requirements-boards-linux-x86_64.txt` together.
The optional file adds PyQt6-WebEngine 6.11.0 and WebEngine-Qt6 6.11.2, matching
the existing PyQt6 6.11.0, Qt6 6.11.2 and sip 13.13.0 pins. The installer checks
all five versions and imports both WebEngine modules in addition to the normal
desktop/Matte checks. Unsupported platforms fail before runtime mutation.

Installation does not enable Boards. The frontend remains opt-in through
`SHOTBOX_BOARDS_ENABLED=1`; the server's existing Boards switch and permissions
must also allow the job. Omitting `--with-boards` keeps the existing installer
behavior; it does not uninstall an already installed WebEngine package.

`sh setup_runtime.sh --qualify-python313 --with-boards` writes installation,
dependency and import evidence under `.runtime/qualification/python313` without
replacing the installed venv. Its report explicitly leaves promotion readiness
false: imports alone do not qualify a GUI launch.

Before deployment, qualify the complete app and runtime in a private copy with
private HOME/XDG, Xvfb, a private D-Bus with service activation disabled, and a
disposable loopback Django ASGI origin serving the board static files. Run the
actual `run_shotbox_frontend.sh`, select an artist in the real picker, wait for
the main window, open Toolbox and the active job's Board, sign in through the
login form, check its live connection, and check clean teardown. Do not replace
this with a Toolbox-only harness. Preserve evidence and report any failing
phase; do not promote on an import-only pass.

This option does not qualify Windows, macOS, Wayland, GPU acceleration, or a
fresh full-stack download. Normal runtime downloads retain the existing
`.cache/temp/runtime-downloads` category and cache lease handling.
