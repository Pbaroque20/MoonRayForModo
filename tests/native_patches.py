# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""OpenMoonRay's patches as the tests read them: each repository's base patch (patches/native-windows/<name>.patch, the
Windows build) and the patches split from it by tools/split_native_patches.py (features/, series.json's entries marked
split), in series order. A change may be in any of a repository's patches, so a test looks in all of them."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATCHES = ROOT / 'patches/native-windows'


def _repositories():
    return json.loads((PATCHES / 'sources.json').read_text(encoding='utf-8'))['repositories']


def paths(name=None):
    """The base and split patches of one repository (sources.json's name: 'moonray', 'scene_rdl2'...) or of all."""
    sources = _repositories()
    series = json.loads((PATCHES / 'features/series.json').read_text(encoding='utf-8'))['patches']
    found = []
    for key, entry in sources.items():
        if name in (None, key) and entry.get('patch'):
            found.append(ROOT / entry['patch'])
    wanted = {entry['path'] for key, entry in sources.items() if name in (None, key)}
    found += [PATCHES / 'features' / e['patch'] for e in series if e.get('split') and e['repo'] in wanted]
    return found


def text(name=None):
    """All of the patches' text, one after the other."""
    return ''.join(path.read_text(encoding='utf-8') for path in paths(name))


def added(name=None):
    """Only the lines the patches add, each with its '+' (a patch's context may hold lines an earlier one added)."""
    return ''.join(line for path in paths(name) for line in path.read_text(encoding='utf-8').splitlines(True)
                   if line.startswith('+') and not line.startswith('+++'))
