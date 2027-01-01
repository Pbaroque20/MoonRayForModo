# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The points of a mesh that joints bend, worked out beside Modo (the plug-in's MR_skin, native-modo/skin.cpp): from where its joints stand, which Modo
says in a thousandth of a second, where the bent mesh itself costs its thread fifty. For the steps of a joint pulled while the preview follows
(pose_steps.posed), so that Modo's own view is as quick as without one.

A skin is made of a mesh once (prepared, as the preview has a moment) and is used only once it has given back the very points that Modo has for the pose
the joints are in. Let go, the preview has Modo's points again, and a skin that is off those by more than is seen is not asked again (held_against). None is asked while the setup is being edited."""
import ctypes
import os
from array import array

# How far a skin's points may be off Modo's own, in parts of the mesh's size.
NEAR = 2e-5
_MADE = {}      # a mesh item: its Skin, or why it has none
_OFF = {}       # a mesh item: how often its skin was found off at a release (held_against)
SETUP = 'the setup is being edited'     # (as the plug-in says it: looked at again once that is over)


class Skin:
    def __init__(self, held, free, points):
        self.held, self._free, self.points = held, free, points

    def __del__(self):
        if self.held:
            self._free(self.held)
            self.held = None


def _library():
    if os.environ.get('MOONRAY_MODO_SKINS') == '0':
        return None
    from . import evaluated
    library = evaluated._load()
    call = getattr(library, 'MR_skin', None)
    if call is None:
        return None
    if call.argtypes is None:
        call.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_void_p, ctypes.c_double, ctypes.c_void_p, ctypes.c_char_p]
        call.restype = ctypes.c_void_p
        library.MR_skin_points.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_double, ctypes.c_void_p]
        library.MR_skin_points.restype = ctypes.c_longlong
        library.MR_skin_apart.argtypes, library.MR_skin_apart.restype = library.MR_skin_points.argtypes, ctypes.c_double
        library.MR_skin_free.argtypes, library.MR_skin_free.restype = [ctypes.c_void_p], None
        if hasattr(library, 'MR_skins_points'):
            library.MR_skins_points.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_double, ctypes.c_void_p, ctypes.c_longlong, ctypes.c_char_p]
            library.MR_skins_points.restype = ctypes.c_int
    return library


def _now():
    import lx
    return float(lx.service.Selection().GetTime())


def _apart(library, skin, scene, his):
    """How far Modo's own points (his) lie off a skin's of this moment at the most, in parts of the mesh's size."""
    import lx
    from .rows import numbers
    held = numbers(his, 3)
    if held is None or len(held) != 3 * skin.points:
        return float('inf')
    off = library.MR_skin_apart(skin.held, lx.object.Scene(scene).__peekobj__(), _now(), held.buffer_info()[0])
    return off if off >= 0 else float('inf')


def forget(item=None):
    """One mesh's skin (an item's name), or every one: its mesh, its weights or its joints were edited."""
    if item is None:
        _MADE.clear()
        _OFF.clear()
    else:
        _MADE.pop(item, None)
        _OFF.pop(item, None)


def prepared(scene, item, read):
    """Makes a mesh item's skin where it has none yet, and holds it against the points Modo has for it now (read: pose_steps.read). Whether it has one."""
    if item in _MADE:
        return isinstance(_MADE[item], Skin)
    _MADE[item] = 'the plug-in has no such call'
    try:
        library = _library()
        if library is None:
            return False
        import lx
        import modo
        mesh = scene.item(item)
        own = modo.meshgeometry.MeshProvider.meshFromMeshChannel(lx.object.Item(mesh), 'read')
        count, why = ctypes.c_longlong(0), ctypes.create_string_buffer(200)
        held = library.MR_skin(lx.object.Scene(scene).__peekobj__(), item.encode('utf-8'), own.__peekobj__(), _now(), ctypes.byref(count), why)
        if not held:
            _MADE[item] = why.value.decode('utf-8', 'replace')
            if _MADE[item] == SETUP:
                del _MADE[item]
            return False
        skin = Skin(held, library.MR_skin_free, count.value)
        his = read(mesh, skin.points)
        off = float('inf') if his is None else _apart(library, skin, scene, his)
        if not off <= NEAR:
            _MADE[item] = 'its points are off by %.2g' % off
            return False
        _MADE[item] = skin
        return True
    except (ImportError, AttributeError, LookupError, RuntimeError, OSError, TypeError) as exc:
        _MADE[item] = type(exc).__name__ + ': ' + str(exc)
        return False


def known(item):
    """Whether a mesh item was looked at, and has a skin or cannot have one."""
    return item in _MADE


def serve(items):
    """Whether these mesh items' points all come from their skins."""
    return all(isinstance(_MADE.get(item), Skin) for item in items)


def lacking(items):
    """Why not all of these mesh items' points come from their skins, of the first that has none; '' where they do."""
    for item in sorted(items):
        held = _MADE.get(item)
        if not isinstance(held, Skin):
            return held or 'no skin made yet'
    return ''


def why(item):
    """Why a mesh item has no skin of its own; '' where it has one, or was not looked at."""
    held = _MADE.get(item, '')
    return held if isinstance(held, str) else ''


def _room(skin):
    return array('f', (0.0,)) * (3 * skin.points)


def _rows(held):
    from .mesh_reader import Mesh
    from .rows import mark
    return Mesh.rows(held, mark(held))


def _points(library, skin, scene):
    import lx
    held = _room(skin)
    if library.MR_skin_points(skin.held, lx.object.Scene(scene).__peekobj__(), _now(), held.buffer_info()[0]) != skin.points:
        return None
    return _rows(held)


def _together(library, skins, scene, pull=None):
    """The points of several skins, each joint asked for once whichever of them it bends; None where the plug-in gives them one by one alone. pull: as at_once
    has it."""
    import lx
    if not hasattr(library, 'MR_skins_points'):
        return None
    held, many = [_room(skin) for skin in skins], len(skins)
    whose, outs = (ctypes.c_void_p * many)(*(skin.held for skin in skins)), (ctypes.c_void_p * many)(*(run.buffer_info()[0] for run in held))
    if library.MR_skins_points(many, whose, lx.object.Scene(scene).__peekobj__(), _now(), outs, *(pull or (0, None))) != many:
        return None
    return [_rows(run) for run in held]


def points(scene, item, count):
    """A mesh item's points in the pose its joints have now, as pose_steps.read gives them; None where it has no skin, or another number of points."""
    skin = _MADE.get(item)
    if not isinstance(skin, Skin) or skin.points != count:
        return None
    try:
        return _points(_library(), skin, scene)
    except (ImportError, AttributeError, RuntimeError, OSError, TypeError):
        return None


def at_once(scene, wanted, pull=None):
    """Several mesh items' points ({item: how many}) as points gives each, in one call: {item: its points}, of those that have a skin of so many; {} where
    they are to be asked for one by one. pull: for a step of one, its number and the items that it moves, one to a line (incremental.pull_of): the other joints
    stand where its first step found them, and are not asked for again."""
    those = [(item, _MADE[item]) for item, count in wanted.items() if isinstance(_MADE.get(item), Skin) and _MADE[item].points == count]
    if not those:
        return {}
    try:
        found = _together(_library(), [skin for _, skin in those], scene, pull)
    except (ImportError, AttributeError, RuntimeError, OSError, TypeError):
        return {}
    return {item: points for (item, _), points in zip(those, found)} if found else {}


def held_against(scene, item, his):
    """A pull is let go and Modo's own points of the last pose are there (his): a skin that says others is let go of. Once, it is made anew (its joints may
    have been placed anew in the setup, which says nothing of the mesh); off again, it is let go of for good. How far off it was."""
    skin = _MADE.get(item)
    if not isinstance(skin, Skin) or his is None:
        return None
    off = _apart(_library(), skin, scene, his)
    if not off <= 10 * NEAR:
        # (Where nothing can be said, as while the setup is being edited, it is made anew and no more is thought of it.)
        if off != float('inf'):
            _OFF[item] = _OFF.get(item, 0) + 1
        if _OFF.get(item, 0) > 1:
            _MADE[item] = 'its points were off by %.2g in another pose' % off
        else:
            del _MADE[item]
    return off
