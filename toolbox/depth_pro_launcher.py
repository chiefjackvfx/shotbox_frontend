"""Start the bundled Depth Pro desktop application using Shotbox’s Python environment."""

import os
import sys
from importlib.util import find_spec
from pathlib import Path

from PyQt6.QtCore import QProcess, QProcessEnvironment


def open_tool(parent, *, source_frame=None, camera_name="", focal_mm=None):
    root = Path(__file__).resolve().parent / "DepthPro2App"
    python = Path(sys.executable)
    if os.name == "nt" and python.with_name("pythonw.exe").is_file():
        python = python.with_name("pythonw.exe")
    missing = [name for name in ("PyQt6", "depth_pro_2", "timm", "pillow_heif")
               if find_spec(name) is None]
    if missing:
        raise RuntimeError("Run the Shotbox installer or updater to install the missing "
                           "Depth Pro dependencies in Shotbox’s main environment: " + ", ".join(missing))
    process = QProcess()
    process.setProgram(str(python))
    arguments = [str(root / "toolbox_window.py")]
    if source_frame is not None:
        frame = Path(source_frame).resolve(strict=True)
        if not frame.is_file() or frame.suffix.lower() != ".exr":
            raise RuntimeError(f"Choose an EXR precomp frame: {frame}")
        arguments.extend(["--single-shot", str(frame)])
        if camera_name:
            arguments.append("--camera=" + camera_name)
        if focal_mm is not None:
            arguments.extend(["--focal-mm", str(focal_mm)])
    process.setArguments(arguments)
    process.setWorkingDirectory(str(root))
    env = QProcessEnvironment.systemEnvironment()
    for name in ("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "QT_PLUGIN_PATH",
                 "QT_QPA_PLATFORM_PLUGIN_PATH", "QML_IMPORT_PATH", "QML2_IMPORT_PATH"):
        env.remove(name)
    process.setProcessEnvironment(env)
    started, _pid = process.startDetached()
    if not started:
        raise RuntimeError(f"Could not start {python}: {process.errorString()}")
