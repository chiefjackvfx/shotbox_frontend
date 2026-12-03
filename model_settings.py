"""Models section of desktop settings."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import (
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
)
from model_dialog import ensure_models
from model_library import MODELS, PACKS, library_root, resolve, save_location


class ModelsSettings(QGroupBox):
    def __init__(self):
        super().__init__("Models")
        layout = QGridLayout(self)
        self.folder = QLabel(str(library_root()))
        self.folder.setWordWrap(True)
        layout.addWidget(self.folder, 0, 0, 1, 2)
        actions = QHBoxLayout()
        for title, handler in (
            ("Choose model folder", self.choose),
            ("Locate existing models", self.locate),
            ("Locate file", self.locate_file),
            ("Rescan", self.scan),
        ):
            button = QPushButton(title)
            button.clicked.connect(handler)
            actions.addWidget(button)
        layout.addLayout(actions, 1, 0, 1, 3)
        self.rows = {}
        for row, (title, keys) in enumerate(PACKS.items(), 2):
            label = QLabel()
            label.setWordWrap(True)
            button = QPushButton("Download missing")
            button.clicked.connect(lambda _, k=keys: self.acquire(k))
            layout.addWidget(QLabel(title), row, 0)
            layout.addWidget(label, row, 1)
            layout.addWidget(button, row, 2)
            self.rows[title] = label, button
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.cancel = Event()
        self.future = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.poll)
        executor = self.executor
        cancel = self.cancel
        self.destroyed.connect(
            lambda: (cancel.set(), executor.shutdown(wait=False, cancel_futures=True))
        )

    def showEvent(self, event):
        super().showEvent(event)
        if self.future is None:
            self.scan()

    def choose(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Choose Shotbox model folder", str(library_root())
        )
        self.save(folder, False)

    def locate(self):
        folder = QFileDialog.getExistingDirectory(
            self, "Locate folder containing model files"
        )
        self.save(folder, True)

    def locate_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Locate model file", "", "Model weights (*.pt *.safetensors)"
        )
        self.save(path, True)

    def save(self, path, additional):
        if path:
            try:
                save_location(path, additional=additional)
                self.folder.setText(str(library_root()))
                self.scan()
            except (ValueError, OSError) as exc:
                QMessageBox.warning(self, "Shotbox Models", str(exc))

    def acquire(self, keys):
        ensure_models(keys, self)
        self.scan()

    def scan(self):
        if self.future:
            self.future.cancel()
        self.future = self.executor.submit(resolve, tuple(MODELS), cancel=self.cancel)
        for label, button in self.rows.values():
            label.setText("Checking files…")
            button.setEnabled(False)
        self.timer.start(180)

    def poll(self):
        if not self.future.done():
            return
        self.timer.stop()
        try:
            found = self.future.result()
        except Exception as exc:
            for label, _ in self.rows.values():
                label.setText(str(exc))
            return
        for title, keys in PACKS.items():
            missing = [k for k in keys if k not in found]
            label, button = self.rows[title]
            paths = "\n".join(found[k] for k in keys if k in found)
            label.setToolTip(paths)
            if missing:
                size = sum(MODELS[k].size for k in missing) / 1e9
                label.setText(
                    f"{len(keys) - len(missing)}/{len(keys)} ready · {size:.2f} GB missing"
                )
            else:
                label.setText("Ready")
            button.setEnabled(bool(missing))
