"""User-initiated launch only; neither URL carries identity, code or credentials."""

import os
from PyQt6.QtCore import QUrl
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QPushButton


def attach(window, board):
    if (
        not window.view
        or board.scheme() != "https"
        or os.getenv("SHOTBOX_BOARD_PAIRING") != "1"
    ):
        return
    button = QPushButton("Pair with browser…", window)
    window.layout().insertWidget(0, button)

    def start():
        if QDesktopServices.openUrl(board.resolved(QUrl("pair/approve/"))):
            window.view.load(board.resolved(QUrl("pair/")))
        else:
            window.status.setText(
                "Could not open the browser approval page. No pairing started."
            )

    button.clicked.connect(start)
