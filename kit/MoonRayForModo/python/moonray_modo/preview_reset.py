# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay > Reset Preview Window (moonray.preview.reset; the user, 2026-12-16, for a tester's preview window stuck
empty, its toolbar in a corner): the preview's settings (QSettings MoonRayForModo/<native.settings_name()>, the
registry's HKCU\\Software\\MoonRayForModo\\NativePreview) written to a backup file and cleared, so that the preview opens
with its defaults; what the kit keeps of them in memory let go of too. restore() puts a backup back."""
import json
import os
import tempfile
import time
from pathlib import Path


def _store(QtCore=None):
    if QtCore is None:
        from PySide2 import QtCore
    from . import native
    return QtCore.QSettings('MoonRayForModo', native.settings_name())


def backup_folder():
    """Where the backups go: the kit's own folder under LOCALAPPDATA (the cache folder may itself be a setting being
    reset), in backups."""
    return Path(os.environ.get('LOCALAPPDATA', tempfile.gettempdir())) / 'MoonRayForModo' / 'backups'


def _plain(value):
    """A setting as JSON holds it: its own value where JSON can, else its text."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    try:
        return bytes(value).decode('latin-1') if hasattr(value, 'data') else str(value)
    except Exception:
        return str(value)


def reset(QtCore=None, folder=None, stamp=None):
    """The preview's settings backed up (a JSON file of every key and value) and cleared: (the backup's path, how many
    settings it holds). With none set, no file: (None, 0)."""
    store = _store(QtCore)
    held = {str(key): _plain(store.value(key)) for key in store.allKeys()}
    path = None
    if held:
        folder = Path(folder) if folder else backup_folder()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / ('preview-settings-%s.json' % (stamp or time.strftime('%Y%m%d-%H%M%S')))
        path.write_text(json.dumps(held, indent=1, sort_keys=True) + '\n', encoding='utf-8')
    store.clear()
    store.sync()
    forget()
    return path, len(held)


def restore(path, QtCore=None):
    """A backup (reset's file) put back in place of what the preview has now: how many settings it held."""
    held = json.loads(Path(path).read_text(encoding='utf-8'))
    store = _store(QtCore)
    store.clear()
    for key, value in held.items():
        store.setValue(key, value)
    store.sync()
    forget()
    return len(held)


def forget():
    """What the kit keeps of the settings in memory let go of: read again from the store."""
    from . import native
    native.settings_forget()
    try:
        from . import cache_folder
        cache_folder.forget()
    except Exception:
        pass
