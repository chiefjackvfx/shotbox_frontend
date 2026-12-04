"""Real Qt acceptance probe; only run against the disposable Django fixture."""
import sys
import time
from urllib.parse import urlsplit
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from PyQt6.QtWebEngineWidgets import QWebEngineView
from toolbox_page import ToolboxPage
from main import MainWindow


def main(base):
    assert urlsplit(base).hostname == '127.0.0.1'
    app = QApplication(['desktop-session-probe'])
    box = ToolboxPage()
    job = {'id': 31}
    box.bind_job_board(lambda: job, lambda: base)
    box.show()

    def opened():
        box.board_button.click()
        return list(box.board_windows.values())[-1]

    def js(win, expression):
        result = []
        win.view.page().runJavaScript(expression, result.append)
        until = time.monotonic() + 2
        while not result and time.monotonic() < until:
            QTest.qWait(20)
        return result[0] if result else None

    def wait(fn, message):
        until = time.monotonic() + 8
        while not fn() and time.monotonic() < until:
            QTest.qWait(25)
        assert fn(), message

    def login(win):
        wait(lambda: js(win, "!!document.querySelector('#id_password')"), 'expected Django login')
        js(win, "id_username.value='fixture'; id_password.value='fixture-only'; id_password.form.requestSubmit()")
        wait(lambda: js(win, "document.querySelector('#editor-config')?.dataset.edit === '1'"), 'expected editable Common board')

    try:
        w = opened()
        login(w)
        w.close()
        w = opened()
        wait(lambda: js(w, "document.querySelector('#editor-config')?.dataset.edit === '1'"), 'second popout prompted again')
        job['id'] = 32
        other = opened()
        wait(lambda: js(other, "document.body.innerText.includes('403') || document.body.innerText.includes('Forbidden')"), 'ungranted board must be denied')
        js(w, """(() => { const f=document.createElement('form'), i=document.createElement('input');
          f.method='post'; f.action='/logout/'; i.name='csrfmiddlewaretoken';
          i.value=document.cookie.split('; ').find(c=>c.startsWith('csrftoken=')).slice(10);
          f.append(i); document.body.append(f); f.submit(); })()""")
        try:
            wait(lambda: not box.board_windows, 'logout did not close all boards')
        except AssertionError:
            print('logout result', w.view.url().path(), js(w, 'document.body.innerText.slice(0,400)'), flush=True)
            raise
        job['id'] = 31
        login(opened())
        from unittest.mock import Mock, patch
        host = Mock(page_toolbox=box)
        with patch('main.http_help.DjangoAPI.set_current_user_by_id'):
            MainWindow._on_settings_changed(host, 'django_username', 999)
        assert not box.board_windows
        w = opened()
        wait(lambda: js(w, "!!document.querySelector('#id_password')"), 'artist switch retained login')
    finally:
        box.close_tools()
        box.close()
        QTest.qWait(200)


if __name__ == '__main__':
    main(sys.argv[1])
