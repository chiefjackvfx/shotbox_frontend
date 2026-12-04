"""Exercise Depth Pro painting in its own Qt application, as launched by Shotbox."""
import os
from pathlib import Path
import subprocess
import sys


def test_depth_popouts_paint_with_pyqt6(tmp_path):
    app_dir = Path(__file__).resolve().parents[1] / "toolbox" / "DepthPro2App"
    result = subprocess.run(
        [sys.executable, "-c", """
from pathlib import Path
import sys
from unittest.mock import patch
import time
import numpy as np
import OpenEXR
from PyQt6.QtWidgets import QApplication
from dp2_qt import MainWindow, core

app = QApplication([])
plate = Path(sys.argv[1]) / "plate.1001.exr"
pixels = np.zeros((32, 48), dtype=np.float32)
OpenEXR.File({}, dict(R=pixels, G=pixels.copy(), B=pixels.copy())).write(str(plate))
with patch.object(core, "load_settings", return_value={"preview_auto": False}), patch.object(core, "save_settings"):
    for source in (None, plate):
        window = MainWindow(source, camera_name="ARRI ALEXA Mini LF", focal_mm=37.5) if source else MainWindow()
        assert window.t_exr.isChecked()
        assert not window.t_png.isChecked()
        assert not window.t_mp4.isChecked()
        assert window.save_seg.index == 0
        window.add_paths([plate])
        window.show()
        app.processEvents()
        deadline = time.monotonic() + 10
        while window.jobs[0].thumb is None:
            app.processEvents()
            assert time.monotonic() < deadline
            time.sleep(.01)
        assert window.model.rowCount() == 1
        if source:
            job = window.jobs[0]
            assert core.job_camera(job).name == "ARRI ALEXA Mini LF"
            assert core.job_filmback(job)[0] == 36.70
            assert core.job_f_px(job) == 37.5 / 36.70 * 48
        else:
            assert window.jobs[0].focal_mm is None
        assert not window.grab().isNull()
        window.close()
assert "PySide6" not in sys.modules
""", str(tmp_path)],
        cwd=app_dir, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"},
        capture_output=True, text=True, timeout=60,
    )
    assert result.returncode == 0, result.stderr
