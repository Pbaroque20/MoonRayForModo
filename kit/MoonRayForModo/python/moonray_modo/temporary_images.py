# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The pictures of renders in the temporary folder: how much room they take, and what may be erased of them (Preview
Preferences > Temporary images).

This Modo's own are the renders of the History and of its preview windows, with all their buffers: they go with their scene, or
with Modo. What is there besides is what a Modo that ended badly could not put away: its pictures, and its renderers' working
files. Where a folder's name says which Modo made it, the next one clears it as it starts (takes.clear_left). The other folders'
names do not say, nor did those of the pictures up to 0.6.4.2: such a one is nobody's any more where it is older than every Modo
that runs now.

Plain Python, nothing of Modo's or Qt's: preferences.Dialog shows it, takes_view.erase lets go of the renders."""
import os
import re
import shutil
import tempfile
from pathlib import Path

from . import takes

# What the folders of renders begin with, those of the pictures first; after it, tempfile's eight letters. Nothing else is
# touched, a kit unpacked beside them (MoonRayForModo-0.6.5-kit) as little as another program's.
PICTURES = (takes.PREFIX, 'MoonRayBuffers-')
KINDS = PICTURES + ('MoonRayForModo-', 'MoonRaySession-', 'MoonRayResume-', 'MoonRayComposite-', 'MoonRayDenoise-', 'MoonRayFilters-',
                    'MoonRayViewer-', 'MoonRayCrypto-', 'MoonRayProbe-', 'MoonLightIPRSession-', 'MoonLightIPRFilters-', 'MoonLightIPRFrame-')
NAMED = re.compile('(?:%s)([0-9]+-)?[a-z0-9_]{8}' % '|'.join(re.escape(kind) for kind in KINDS))
# Where renders without a window's folder write what display filters take in (rdla.filter_inputs_file).
INPUTS = ('MoonRayForModo', 'display-filter-inputs')


def folder():
    """The temporary folder, its name in full: Windows gives it as C:\\Users\\SOMEBO~1\\... where the user's name has a space."""
    return Path(tempfile.gettempdir()).resolve()


def _started(kernel, process):
    """When a program was started (seconds since 1970), None where Windows does not say."""
    import ctypes
    handle = kernel.OpenProcess(0x1000, 0, process)
    if not handle:
        return None
    try:
        times = [ctypes.c_uint64() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(ctypes.byref(one) for one in times)):
            return None
        return times[0].value / 1e7 - 11644473600
    finally:
        kernel.CloseHandle(handle)


def oldest():
    """When the first of the Modos that run now was started, this one among them: what is older is none of theirs. None where
    that cannot be told, and nothing is taken for left behind by its age."""
    if os.name != 'nt':
        return None
    import ctypes

    class Entry(ctypes.Structure):
        _fields_ = [('size', ctypes.c_uint32), ('usage', ctypes.c_uint32), ('process', ctypes.c_uint32), ('heap', ctypes.c_size_t),
                    ('module', ctypes.c_uint32), ('threads', ctypes.c_uint32), ('parent', ctypes.c_uint32), ('priority', ctypes.c_int32),
                    ('flags', ctypes.c_uint32), ('name', ctypes.c_wchar * 260)]
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateToolhelp32Snapshot.restype = kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.CreateToolhelp32Snapshot.argtypes = (ctypes.c_uint32, ctypes.c_uint32)
    kernel.Process32FirstW.argtypes = kernel.Process32NextW.argtypes = (ctypes.c_void_p, ctypes.POINTER(Entry))
    kernel.OpenProcess.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
    kernel.GetProcessTimes.argtypes = (ctypes.c_void_p,) + (ctypes.POINTER(ctypes.c_uint64),) * 4
    kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
    listed = kernel.CreateToolhelp32Snapshot(2, 0)
    if listed is None or listed == ctypes.c_void_p(-1).value:
        return None
    modos, entry = {os.getpid()}, Entry(size=ctypes.sizeof(Entry))
    try:
        more = kernel.Process32FirstW(listed, ctypes.byref(entry))
        if not more:
            return None
        while more:
            if entry.name.lower().startswith('modo'):
                modos.add(entry.process)
            more = kernel.Process32NextW(listed, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(listed)
    starts = [_started(kernel, process) for process in modos]
    return None if None in starts else min(starts)


def _older(path, since):
    """Whether it was made, and last written to, before then."""
    if since is None:
        return False
    try:
        state = os.stat(str(path))
    except OSError:
        return False
    return max(getattr(state, 'st_birthtime', state.st_ctime), state.st_mtime) < since


def _in(parent):
    try:
        return list(Path(parent).iterdir())
    except OSError:
        return []


def left(parent=None, since=None):
    """What Modos that have ended left there: folders of renders, and files display filters took in. since: oldest(), asked for
    where it is not given."""
    parent, since, found = Path(parent or folder()), oldest() if since is None else since, []
    for path in _in(parent):
        named = NAMED.fullmatch(path.name)
        if named and path.is_dir() and (takes.owner_gone(path) if named.group(1) else _older(path, since)):
            found.append(path)
    return found + [path for path in _in(parent.joinpath(*INPUTS)) if path.suffix == '.exr' and path.is_file() and _older(path, since)]


def own(parent=None):
    """The folders of this Modo's pictures: its windows', and the History's."""
    begun = tuple('%s%d-' % (kind, os.getpid()) for kind in PICTURES)
    return [path for path in _in(parent or folder()) if path.name.startswith(begun) and path.is_dir()]


def size(paths):
    """The bytes these files, and those in these folders, come to."""
    total = 0
    for path in paths:
        files = [os.path.join(base, name) for base, _, names in os.walk(str(path)) for name in names] if path.is_dir() else [str(path)]
        for name in files:
            try:
                total += os.stat(name).st_size
            except OSError:
                pass
    return total


def room(parent=None):
    """The bytes the pictures there take now: (this Modo's own, what others left)."""
    return size(own(parent)), size(left(parent))


def erase(parent=None):
    """What others left, deleted. A file that is still in use stays, for another time."""
    for path in left(parent):
        if path.is_dir():
            shutil.rmtree(str(path), ignore_errors=True)
        else:
            try:
                path.unlink()
            except OSError:
                pass


def words(count):
    """An amount of room as it is said."""
    if count >= 1024 ** 3:
        return '%.1f GB' % (count / 1024 ** 3)
    return '%d MB' % round(count / 1024 ** 2) if count >= 1024 ** 2 else 'less than 1 MB' if count else 'none'
