# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What an older version of the kit left behind, deleted after a newer one is installed from its package (.lpk).

Modo installs a package by adding and overwriting files: a module or runtime file an older version had and the new one
does not would stay, and could still be loaded. The package names those files (superseded.txt in the kit's folder: what
earlier releases installed and this one does not, tools/package_lpk.py); the first time the kit starts after, each that is
there is deleted for good, and nothing is said of it (the user, 2027-01-01: "instead of recycle bin, it should be a silent
permanent delete"). Nothing else is looked at, so a file the package does not name stays where it is, whoever put it there: the
artist's preferences are in none of these files. Up to 0.6.6 they were moved into _replaced/<time>/; those folders go too.

And what the update could not write over (finish). A package is dropped on an open Modo, and a renderer that runs beside its
preview holds its program and libraries: Windows lets no file in use be written over, and Modo says nothing of it. So the package
lays each program that changed a second time into update/<version>/, where nothing is in the way, and the next start of Modo, when
no renderer runs yet, puts it in the old one's place (the user, 2027-01-01: "can there be a script where once the new version is
in, on restart, the old one gets discarded").

Only in the kit's own folder: a package once unpacked into Kits itself, and a walk from there took every other kit's files.
Done once for each version installed; nothing happens to a kit not installed from a package (no superseded.txt).
"""
import re
import shutil
from pathlib import Path

KIT = 'MoonRayForModo'
LIST = 'installed.txt'
SUPERSEDED = 'superseded.txt'
DONE = 'installed.tidied'
ASIDE = '_replaced'
UPDATE = 'update'


def kit_root():
    return Path(__file__).resolve().parents[2]


def is_kit_folder(root):
    """Whether this folder is the kit's own: named for it, with the kit's own index.cfg."""
    if root.name != KIT:
        return False
    try:
        found = re.search(r'kit="([^"]+)"', (root / 'index.cfg').read_text(encoding='utf-8', errors='replace'))
    except OSError:
        return False
    return bool(found) and found.group(1) == KIT


def inside(name):
    """A plain path within the folder: nothing that climbs out of it, or names a drive."""
    parts = name.split('/')
    return bool(name) and '..' not in parts and not name.startswith('/') and ':' not in name


def finish(root=None, version=None):
    """Put the programs the package laid beside the old ones in their places; returns the paths put in place (relative to the
    kit's folder). One still in use is left where it is, for the next start. What another version laid there is not this kit's
    any more, and goes."""
    root = Path(root) if root else kit_root()
    spare = root / UPDATE
    if not spare.is_dir() or not is_kit_folder(root):
        return []
    if version is None:
        from . import __version__ as version
    placed = []
    for path in sorted(p for p in spare.rglob('*') if p.is_file()):
        held, _, name = path.relative_to(spare).as_posix().partition('/')
        try:
            if held != version or not name:
                path.unlink()
                continue
            (root / name).parent.mkdir(parents=True, exist_ok=True)
            path.replace(root / name)
            placed.append(name)
        except OSError:
            pass
    for folder in sorted((p for p in spare.rglob('*') if p.is_dir()), key=lambda p: -len(p.parts)) + [spare]:
        try:
            folder.rmdir()
        except OSError:
            pass  # something is still in it
    return placed


def discard(root=None):
    """Delete what updates up to 0.6.6 moved aside: the folders they made in _replaced, each named by its time, and nothing else
    that may be there."""
    root = Path(root) if root else kit_root()
    aside = root / ASIDE
    if not aside.is_dir() or not is_kit_folder(root):
        return
    for folder in aside.iterdir():
        if re.fullmatch(r'\d{8}-\d{6}', folder.name) and folder.is_dir():
            shutil.rmtree(str(folder), ignore_errors=True)
    emptied(aside, root)


def emptied(folder, root):
    """A folder that is empty now is removed, and so on upwards, within the kit's."""
    while folder != root and root in folder.parents:
        try:
            folder.rmdir()
        except OSError:
            return  # something is still in it
        folder = folder.parent


def tidy(root=None, current=None):
    """Delete what the package says earlier releases left; returns the paths deleted (relative to the kit's folder). Gone through
    again at the next start where one could not be, being in use. Nothing where the package's lists are of another version than
    the kit (current): a later one copied over from its ZIPs may have such a file again; and nothing the package itself installs."""
    root = Path(root) if root else kit_root()
    if not is_kit_folder(root):
        return []
    try:
        listed = (root / LIST).read_text(encoding='utf-8').splitlines()
        version = listed[0].strip()
        names = (root / SUPERSEDED).read_text(encoding='utf-8').splitlines()
    except (OSError, IndexError):
        return []
    if current is None:
        from . import __version__ as current
    if version != current:
        return []
    installed = {name.strip().lower() for name in listed[1:]}
    try:
        if (root / DONE).read_text(encoding='utf-8').strip() == version:
            return []
    except OSError:
        pass
    gone, kept = [], False
    for name in names:
        name = name.strip().replace('\\', '/')
        if not inside(name) or name.lower() in installed or not (root / name).is_file():
            continue
        try:
            (root / name).unlink()
            gone.append(name)
            emptied((root / name).parent, root)
        except OSError:
            kept = True  # in use
    if kept:
        return gone
    try:
        (root / DONE).write_text(version, encoding='utf-8')
    except OSError:
        pass
    return gone
