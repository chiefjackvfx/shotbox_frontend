@echo off
rem Launch the Depth Pro 2 drag-and-drop app (files dropped on this .bat are queued too).
start "" "%~dp0..\..\venv\Scripts\pythonw.exe" "%~dp0depthpro2_app.py" %*
