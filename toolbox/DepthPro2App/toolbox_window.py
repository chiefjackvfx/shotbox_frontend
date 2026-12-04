"""Reuse the running Depth Pro window when opened again from Shotbox."""

import argparse
from functools import partial
import hashlib
import os
import sys
from pathlib import Path

from PyQt6.QtCore import QLockFile
from PyQt6.QtNetwork import QLocalServer, QLocalSocket

sys.path.append(str(Path(__file__).resolve().parents[2]))
from app_cache import cache_directory, temporary_cache_lease


def prepare_app(app, source_frame=None, camera_name="", focal_mm=None):
    location = f"{Path(__file__).resolve()}|{Path.home()}"
    if source_frame is not None:
        location += "|" + os.path.normcase(str(source_frame.resolve()))
        if camera_name or focal_mm is not None:
            location += f"|{camera_name}|{focal_mm}"
    name = "shotbox-depth-" + hashlib.sha256(location.encode()).hexdigest()[:24]
    runtime = cache_directory("temp")
    lock = QLockFile(str(runtime / (name + ".lock")))
    if not lock.tryLock(0):
        client = QLocalSocket()
        client.connectToServer(name)
        client.waitForConnected(1000)
        return False

    server = QLocalServer(app)
    server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
    QLocalServer.removeServer(name)  # The lock owner can recover a stale socket.
    if not server.listen(name):
        raise RuntimeError(server.errorString())

    def activate():
        from dp2_qt import MainWindow

        while server.hasPendingConnections():
            server.nextPendingConnection().deleteLater()
        for window in app.topLevelWidgets():
            if isinstance(window, MainWindow):
                if window.isMinimized():
                    window.showNormal()
                window.raise_()
                window.activateWindow()
                break

    server.newConnection.connect(activate)
    app.aboutToQuit.connect(server.close)
    app.aboutToQuit.connect(lock.unlock)
    app._depth_instance_lock = lock
    return True


if __name__ == "__main__":
    with temporary_cache_lease():
        os.environ["MPLCONFIGDIR"] = str(cache_directory("temp") / "depth-pro-matplotlib")
        from dp2_qt import main

        parser = argparse.ArgumentParser()
        parser.add_argument("--single-shot", type=Path)
        parser.add_argument("paths", nargs="*")
        parser.add_argument("--camera", default="")
        parser.add_argument("--focal-mm", type=float)
        args = parser.parse_args()
        shot = dict(source_frame=args.single_shot, camera_name=args.camera, focal_mm=args.focal_mm)
        main(partial(prepare_app, **shot), **shot)
