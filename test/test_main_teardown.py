"""Exercise launcher disposal in a fresh Qt process, including interpreter exit."""
import os
from pathlib import Path
import subprocess
import sys
import unittest


class LauncherTeardownTest(unittest.TestCase):
    def test_disposes_ui_and_python_application_children_before_application(self):
        source = Path(__file__).resolve().parents[1] / 'main.py'
        script = r'''
import ast
import sys
from pathlib import Path
from PyQt6 import sip
from PyQt6.QtCore import QObject, QTimer
from PyQt6.QtWidgets import QApplication, QWidget
source = ast.parse(Path(sys.argv[1]).read_text())
helper = next(node for node in source.body
              if isinstance(node, ast.FunctionDef)
              and node.name == 'dispose_application_objects')
exec(compile(ast.Module(body=[helper], type_ignores=[]), sys.argv[1], 'exec'))
app = QApplication([])
window = QWidget()
child = QObject(window)
timer = QTimer(app)
window.cycle = window
app.main_window = window
window.show()
QTimer.singleShot(0, window.close)
assert app.exec() == 0
dispose_application_objects(app)
assert sip.isdeleted(window)
assert sip.isdeleted(child)
assert sip.isdeleted(timer)
assert app.main_window is None
assert not sip.isdeleted(app)
assert not sip.isdeleted(app.eventDispatcher())
print('disposal passed', flush=True)
'''
        result = subprocess.run(
            [sys.executable, '-c', script, str(source)],
            env={**os.environ, 'QT_QPA_PLATFORM': 'offscreen'},
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('disposal passed', result.stdout)
