"""Start the bundled Depth Pro desktop application in its own Qt runtime."""

import os
from pathlib import Path

from PyQt6.QtCore import QProcess, QProcessEnvironment


def open_tool(parent):
    root = Path(__file__).resolve().parent / "DepthPro2App"
    python = root / ".venv" / ("Scripts/pythonw.exe" if os.name == "nt" else "bin/python")
    if not python.is_file():
        raise RuntimeError(
            f"Depth Pro's Python environment is missing at {python}. "
            f"Create .venv in {root} and install its requirements.txt."
        )
    process = QProcess()
    process.setProgram(str(python))
    process.setArguments([str(root / "toolbox_window.py")])
    process.setWorkingDirectory(str(root))
    env = QProcessEnvironment.systemEnvironment()
    for name in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "QT_PLUGIN_PATH",
                 "QT_QPA_PLATFORM_PLUGIN_PATH", "QML_IMPORT_PATH", "QML2_IMPORT_PATH"):
        env.remove(name)
    env.insert("TORCH_HOME", str(root / "models"))
    process.setProcessEnvironment(env)
    started, _pid = process.startDetached()
    if not started:
        raise RuntimeError(f"Could not start {python}: {process.errorString()}")
