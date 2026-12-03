"""Model acquisition UI shared by PyQt Shotbox and its PySide hosts."""

import threading
from concurrent.futures import ThreadPoolExecutor

from model_library import MODELS, check_download_space, download, library_root, resolve


def ensure_models(keys, parent=None, overrides=None, *, qt="PyQt6"):
    if qt == "PySide6":
        from PySide6.QtCore import QEventLoop, QTimer, Qt
        from PySide6.QtWidgets import QMessageBox, QProgressDialog
    else:
        from PyQt6.QtCore import QEventLoop, QTimer, Qt
        from PyQt6.QtWidgets import QMessageBox, QProgressDialog

    def run(operation):
        cancel = threading.Event()
        status = [("Checking model files…", 0, 0)]

        def progress(message, current, total):
            status[0] = (message, current, total)

        dialog = QProgressDialog("Checking model files…", "Cancel", 0, 0, parent)
        dialog.setWindowTitle("Shotbox Models")
        dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
        dialog.setAutoClose(False)
        dialog.setAutoReset(False)
        dialog.canceled.connect(cancel.set)
        loop = QEventLoop()
        timer = QTimer()
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(operation, cancel, progress)

            def tick():
                if future.done():
                    loop.quit()
                    return
                message, current, total = status[0]
                dialog.setLabelText(message)
                dialog.setRange(0, 100 if total else 0)
                if total:
                    dialog.setValue(current * 100 // total)

            timer.timeout.connect(tick)
            timer.start(100)
            dialog.setMinimumDuration(400)
            QTimer.singleShot(
                400,
                lambda: (
                    dialog.show() if not future.done() and not cancel.is_set() else None
                ),
            )
            loop.exec()
            timer.stop()
            dialog.close()
            dialog.deleteLater()
            return future.result()

    try:
        root = library_root()
        found = run(
            lambda c, p: resolve(keys, overrides, root=root, cancel=c, progress=p)
        )
        missing = [MODELS[key] for key in keys if key not in found]
        if not missing:
            return found
        names = "\n".join(model.name for model in missing)
        size = sum(model.size for model in missing) / 1e9
        answer = QMessageBox.question(
            parent,
            "Download missing models?",
            f"Download {size:.2f} GB to {root}?\n\n{names}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return None

        def fetch(cancel, progress):
            check_download_space(missing, root)
            for model in missing:
                found[model.key] = download(model, root, cancel, progress)
            return found

        return run(fetch)
    except InterruptedError:
        return None
    except Exception as exc:
        QMessageBox.warning(parent, "Shotbox Models", str(exc))
        return None
