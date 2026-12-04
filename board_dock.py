"""Linux dock actions for ShotBox's native job board pop-outs."""
import argparse
from configparser import ConfigParser, Error
import hashlib
import os
from pathlib import Path
import shlex
import sys
import tempfile

ROOT = Path(__file__).resolve().parent
ACTIONS = {
    'top': 'Toggle Always on Top',
    'through': 'Toggle Click-through',
    'glass': 'Toggle Transparent Background',
}
# Each checkout controls only its own pop-outs on the current X display.
ATOM = '_SHOTBOX_BOARD_' + hashlib.sha256(os.fsencode(ROOT)).hexdigest()[:20]


def read_entry(path):
    entry = ConfigParser(interpolation=None, delimiters=('=',), strict=False)
    entry.optionxform = str
    entry.read(path, encoding='utf-8')
    return entry


def frontend_entry(directory):
    for path in sorted(directory.glob('*.desktop')):
        try:
            entry = read_entry(path)['Desktop Entry']
            argv = shlex.split(entry['Exec'])
            if argv and Path(argv[0]) == ROOT / 'run_shotbox_frontend.sh':
                return path
            if (entry.get('Path') == str(ROOT) and argv and argv[-1] == 'main.py'
                    and any(Path(arg).name.startswith('python') for arg in argv[:-1])):
                return path
        except (KeyError, ValueError, OSError, Error):
            continue
    return directory / 'com.shotbox.Frontend.desktop'


def quoted(path):
    text = str(path)
    for char in ('\\', '"', '`', '$'):
        text = text.replace(char, '\\' + char)
    return '"' + text.replace('\\', '\\\\').replace('%', '%%') + '"'


def install_launcher():
    directory = Path(os.environ.get('XDG_DATA_HOME') or Path.home()/'.local/share')/'applications'
    directory.mkdir(parents=True, exist_ok=True)
    path = frontend_entry(directory)
    entry = read_entry(path)
    if not entry.has_section('Desktop Entry'):
        entry['Desktop Entry'] = dict(Type='Application', Name='ShotBox',
            Exec=quoted(ROOT/'run_shotbox_frontend.sh'), Icon=str(ROOT/'ui/shotbox_logo.png'),
            Terminal='false', Categories='Graphics;')
    desktop = entry['Desktop Entry']
    names = list(filter(None, desktop.get('Actions', '').split(';')))
    changed = entry.remove_section('Desktop Action BoardHideUi')
    if 'BoardHideUi' in names:
        names = [name for name in names if name != 'BoardHideUi']
        changed = True
    for key, title in ACTIONS.items():
        name = 'Board' + key.title().replace('_', '')
        group = 'Desktop Action ' + name
        values = {'Name': title, 'Exec': f'{quoted(sys.executable)} {quoted(__file__)} {key}'}
        if name not in names:
            names.append(name)
            changed = True
        if group not in entry or any(entry[group].get(k) != v for k, v in values.items()):
            entry[group] = values
            changed = True
    if changed:
        desktop['Actions'] = ';'.join(names) + ';'
        if not desktop.get('Comment'):
            desktop['Comment'] = 'Open ShotBox and control the frontmost job board pop-out'
        with tempfile.NamedTemporaryFile('w', dir=directory, delete=False, encoding='utf-8') as tmp:
            entry.write(tmp, space_around_delimiters=False)
        os.chmod(tmp.name, path.stat().st_mode & 0o777 if path.exists() else 0o644)
        os.replace(tmp.name, path)
    return path.stem


class DockReceiver:
    """A dedicated X connection selects messages on this pop-out alone."""

    def __init__(self, shell, desktop_id):
        from Xlib import X, Xatom, display
        from PyQt6.QtCore import QSocketNotifier
        self.shell = shell
        self.display = display.Display()
        self.window = self.display.create_resource_object('window', int(shell.window.winId()))
        self.atom = self.display.intern_atom(ATOM)
        self.window.set_wm_class(desktop_id, desktop_id)
        self.window.change_property(self.atom, Xatom.CARDINAL, 32, [1])
        self.window.change_attributes(event_mask=X.PropertyChangeMask)
        self.display.sync()
        self.notifier = QSocketNotifier(self.display.fileno(), QSocketNotifier.Type.Read, shell)
        self.notifier.activated.connect(self.receive)
        self.receive()

    def receive(self, *_):
        from Xlib import X
        while self.display.pending_events():
            event = self.display.next_event()
            if event.type == X.ClientMessage and event.client_type == self.atom:
                fmt, data = event.data
                if fmt == 8:
                    key = bytes(data).rstrip(b'\0').decode('ascii', errors='replace')
                    if key in ACTIONS:
                        self.shell.command(self.shell.token, key)

    def close(self):
        self.notifier.setEnabled(False)
        self.notifier.deleteLater()
        self.window.delete_property(self.atom)
        self.display.close()


def send(action):
    from Xlib import X, Xatom, display, error, protocol
    connection = display.Display()
    try:
        root = connection.screen().root
        stacking = root.get_full_property(connection.intern_atom('_NET_CLIENT_LIST_STACKING'), Xatom.WINDOW)
        atom = connection.intern_atom(ATOM)
        for xid in reversed(stacking.value if stacking is not None else []):
            window = connection.create_resource_object('window', int(xid))
            try:
                if window.get_full_property(atom, Xatom.CARDINAL) is None:
                    continue
                packet = protocol.event.ClientMessage(window=window, client_type=atom,
                    data=(8, action.encode('ascii').ljust(20, b'\0')))
                window.send_event(packet, event_mask=X.PropertyChangeMask)
                connection.sync()
                return True
            except error.BadWindow:
                continue
        return False
    finally:
        connection.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=[*ACTIONS, 'install'])
    action = parser.parse_args().action
    if action == 'install':
        print(install_launcher())
    elif not send(action):
        sys.exit('No ShotBox board pop-out is open.')
