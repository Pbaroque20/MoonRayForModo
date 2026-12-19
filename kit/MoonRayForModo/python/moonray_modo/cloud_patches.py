# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""dwIridescentCloud's built-in shapes (the user, 2026-12-18: the cloud without a VDB file of one's own, "baked", so
that no engine's GPU programs change and nothing is compiled again): thin, broken patches of cloud, as altocumulus and
lenticular clouds are (Shape: Built-in Patches), or a pileus, a smooth thin cap draped over a dome (Built-in Pileus, after
his photograph of pileus iridescence), made by the runtime's modo_vdb_grid --patches or --pileus into a VDB file in the
Cache folder, once for each kind and set of settings (width, thickness, patch size, coverage, softness, stretch, seed,
detail). The cloud then renders
from that file exactly as from a VDB of one's own (entities.cloud_as_rain): MoonRay, XPU2 and MoonLightIPR alike.

A file is made when a scene is read (baked: about a second at the default detail) and, for Modo's viewport, on a thread
of its own (ready), which draws nothing until it is there."""
import hashlib
import subprocess
import threading
from pathlib import Path

# The patches' settings: (the item's attribute, the argument's place) in modo_vdb_grid --patches' order.
SETTINGS = ('patch_width', 'patch_thickness', 'patch_size', 'coverage', 'softness', 'stretch', 'seed', 'patch_detail')
# Changed when the generator makes other patches for the same settings: files made before are not used again.
VERSION = 'cloud-patches-v2'
GRID = 'density'
# Shape's values for the built-in shapes, as modo_vdb_grid's modes.
KINDS = {1: 'patches', 2: 'pileus'}
# The grid of a built-in shape that says how far in from its edge each point is, along the cloud, in metres: its
# droplets' depth (vdb_preview.depth_block), where the shape bakes one (the pileus, from v2).
RIM_GRID = 'rim_depth'
RIM_KINDS = ('pileus',)

_lock = threading.Lock()
_busy = set()


def settings(values):
    """The patches' settings, from a mapping of the item's attributes (an entity's parameters, read with the catalog's
    defaults by get(key)), clamped as the generator clamps them."""
    get = values if callable(values) else values.get
    def number(key, low, high, default):
        try:
            found = float(get(key))
        except (TypeError, ValueError):
            found = default
        return min(high, max(low, found if found == found else default))
    return {'patch_width': number('patch_width', 1e-3, 1e7, 1000.0), 'patch_thickness': number('patch_thickness', 1e-3, 1e6, 80.0),
            'patch_size': number('patch_size', 1e-3, 1e7, 150.0), 'coverage': number('coverage', 0.0, 1.0, 0.5),
            'softness': number('softness', 0.0, 1.0, 0.5), 'stretch': number('stretch', 0.05, 20.0, 1.5),
            'seed': int(number('seed', 0, 4294967295, 1)), 'patch_detail': int(number('patch_detail', 64, 1024, 256))}


def _tool():
    from . import native
    runtime = native.default_runtime()
    return Path(runtime) / 'modo_vdb_grid.exe', runtime


def target(values, kind='patches'):
    """The file the patches (or the pileus) for these settings are kept in (made or not)."""
    from .moonlightipr_materials import cache_folder
    held = settings(values)
    tool, _ = _tool()
    try:
        stamp = tool.stat()
        made_by = (stamp.st_size, stamp.st_mtime_ns)
    except OSError:
        made_by = None
    digest = hashlib.sha256(repr((VERSION, made_by, sorted(held.items())) + (() if kind == 'patches' else (kind,))).encode('utf-8')).hexdigest()[:24]
    return cache_folder() / 'CloudPatches' / (digest + '.vdb')


def baked(values, kind='patches'):
    """The VDB file of the patches (or the pileus: kind) for these settings, made now where it is not there yet; None
    where it cannot be made (no modo_vdb_grid in the runtime, or a shape that covers nothing)."""
    found = target(values, kind)
    if found.is_file() and found.stat().st_size:
        return found
    tool, runtime = _tool()
    if not tool.is_file():
        return None
    from . import native
    held = settings(values)
    found.parent.mkdir(parents=True, exist_ok=True)
    staged = found.with_suffix('.part')
    command = [str(tool), '--' + kind, str(staged)] + [repr(held[key]) if isinstance(held[key], float) else str(held[key]) for key in SETTINGS]
    done = subprocess.run(command, env=native.environment(runtime), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), timeout=600)
    if done.returncode or not staged.is_file():
        try:
            staged.unlink()
        except OSError:
            pass
        return None
    staged.replace(found)
    return found


def ready(values, kind='patches'):
    """The patches' (or pileus') file where it is made; else None, and it is made on a thread of its own (Modo's viewport
    draws the cloud once it is there, and never waits for it)."""
    found = target(values, kind)
    if found.is_file() and found.stat().st_size:
        return found
    key = str(found)
    with _lock:
        if key in _busy:
            return None
        _busy.add(key)

    def make():
        try:
            baked(values, kind)
        except Exception:
            pass
        with _lock:
            _busy.discard(key)
    threading.Thread(target=make, daemon=True).start()
    return None
