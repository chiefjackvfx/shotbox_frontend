import os
import unittest
from unittest.mock import Mock, patch
from PyQt6.QtCore import QUrl
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QPushButton, QWidget, QVBoxLayout
from board_pair_controls import attach


class PairButton(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_user_click_only_and_fixed_destinations(self):
        win = QWidget()
        bar = QHBoxLayout()
        QVBoxLayout(win).addLayout(bar)
        win.view = Mock()
        with (
            patch.dict(os.environ, SHOTBOX_BOARD_PAIRING="1"),
            patch(
                "board_pair_controls.QDesktopServices.openUrl", return_value=True
            ) as launch,
        ):
            attach(win, QUrl("http://fixture/job/31/board/"))
            self.assertFalse(win.findChildren(QPushButton))
            attach(win, QUrl("https://fixture/job/31/board/"))
            launch.assert_not_called()
            win.findChild(QPushButton).click()
            launch.assert_called_once_with(
                QUrl("https://fixture/job/31/board/pair/approve/")
            )
            win.view.load.assert_called_once_with(
                QUrl("https://fixture/job/31/board/pair/")
            )
