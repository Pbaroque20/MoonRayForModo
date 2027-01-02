# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The folder the kit's plug-in (MoonRayGeometry.lx) and the libraries loaded into Modo stand in: the one Modo itself loads
plug-ins from, as the kit's index.cfg names it (AutoScan).

bin in a checkout and in a development kit, bin/<version> in a release (tools/package_development_release.py). A package
(.lpk) is dropped on an open Modo, which holds the plug-in it loaded, and Windows lets no file in use be written over: with
one name for every version the old plug-in stayed beside the new kit's code after each such update, and Modo said
"Installation Completed" (the user, 2027-01-01: "when a user updates by an .LPK, does it overwrite files for sure? or does it
fail on some?"). A folder of its own is never in the way: the new index.cfg names it, and Modo loads the new plug-in when it
starts again.

Read once, as the kit is first imported (lxserv/moonray_commands.py): a package dropped later in the session writes another
index.cfg, whose plug-in this Modo has not loaded."""
import re
from pathlib import Path

KIT = Path(__file__).resolve().parents[2]
USUAL = 'bin'


def named(root):
    """What index.cfg calls it, '/' between its parts; bin where it says nothing, or names a place outside the kit."""
    try:
        said = re.search(r'<list\s+type="AutoScan">\s*([^<]*?)\s*</list>', (Path(root) / 'index.cfg').read_text(encoding='utf-8', errors='replace'))
    except OSError:
        return USUAL
    name = said.group(1).replace('\\', '/').strip('/') if said else ''
    return USUAL if not name or ':' in name or '..' in name.split('/') else name


FOLDER = named(KIT)


def held(name):
    """The path of a file Modo loads: in that folder, or in bin where only bin has it."""
    path = KIT / FOLDER / name
    return path if FOLDER == USUAL or path.is_file() else KIT / USUAL / name
