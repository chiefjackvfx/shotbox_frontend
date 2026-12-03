#!/usr/bin/env python3
"""Launch the Depth Pro 2 Qt desktop app."""

import os
import sys
from pathlib import Path

if __name__ == "__main__":
    venv = Path(__file__).resolve().parent / ".venv"
    interpreter = venv / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if interpreter.is_file() and Path(sys.prefix).resolve() != venv.resolve():
        os.execv(str(interpreter), [str(interpreter), __file__, *sys.argv[1:]])

    from dp2_qt import main

    main()
