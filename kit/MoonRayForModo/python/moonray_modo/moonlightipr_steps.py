# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A drag's step for MoonLightIPR told as what it is: where the camera, what was moved and the lights now stand (the session's
SceneLoader::step). Packed whole, each step had every mesh, material and environment of the scene looked over for it, written to a file, read
again and sent to the graphics card anew, which took far longer than the picture made of it.

A step is laid over the scene last packed whole (Placed), which it says again only in what a drag moves; anything else that differs has that
scene packed whole, as before (step: None)."""
import struct

# What the session is told of a step by, and what it is known to take steps by: the word stands in its program (moonlightipr_session.cpp).
WORD = b'modo-step-v1'

# What of a scene its head says (moonlightipr_scene._head), beside the camera: a step says all of it again. And how finely its meshes are to
# be cut, which a step leaves as they are: they are cut anew once the drag is let go of.
_SAID = {'_drag', '_following', '_moved_alone', '_flat_out', '_moonlightipr_sample_clamp', '_moonlightipr_clamp_depth', '_moonlightipr_roughness_clamp',
         'region', '_geometry_detail', '_detail_keep', 'motion_steps', 'width', 'height'}
# Where a mesh stands: all a step may change of one.
_PLACE = ('matrix', 'matrix_close', 'matrix_frame', 'matrix_steps', 'instances', 'instances_close', 'instances_frame', 'instances_steps')
_NONE = object()


class Placed:
    """What a scene packed whole leaves for the steps laid over it (moonlightipr_scene._pack fills it in): the scene as it was handed over,
    each mesh's placements by their number in the session, and what its lights were packed with."""

    def __init__(self, snapshot, environment, runtime):
        self.snapshot, self.environment, self.runtime = snapshot, environment, runtime
        self.id = None              # the scene's own number, once it is sent
        self.refused = False        # the session cannot lay steps over it (something of it moves while the shutter is open)
        self.instances = {}         # {a mesh's identity: the numbers of its placements}
        self.lamps = set()          # the meshes that are lights: their light is packed where they stand
        self.standing = set()       # and those packed for where they stand in some other way (a sea's scale, rounded edges)
        self.compiler = self.named = None
        self.own = 0                # how many of its local lights are lights; the mesh lights' records follow them
        self.emitters = []

    def pack(self, compiler, named, own, local, instances, lamps, standing):
        self.compiler, self.own, self.emitters, self.standing = compiler, own, local[own:], set(standing)
        self.named = {kind: list(names) for kind, names in named.items()}
        self.instances, self.lamps = {held: [int(name[1:]) for name in names] for held, names in instances.items()}, set(lamps)


def _same(one, other):
    """Whether two values of a scene are the same: the same object, or an equal one."""
    if one is other:
        return True
    try:
        return bool(one == other)
    except Exception:
        return False


def _moved(before, after):
    """The numbers of the meshes that stand elsewhere in after than in before, both a scene's meshes; None where they differ in more."""
    if before is after:
        return []
    if len(before) != len(after):
        return None
    moved = []
    for number, (was, now) in enumerate(zip(before, after)):
        if was is now:
            continue
        elsewhere = False
        # (Hundreds of meshes at every step, all but a few with the very same values: those are passed over first.)
        differ = [key for key, old in was.items() if now.get(key, _NONE) is not old]
        if len(now) != len(was) or differ:
            for key in differ + [key for key in now if key not in was]:
                if _same(was.get(key, _NONE), now.get(key, _NONE)):
                    continue
                if key not in _PLACE:
                    return None
                elsewhere = True
        if elsewhere:
            moved.append(number)
    return moved


def _entities(before, after):
    """Whether a scene's MoonRay items are those before but for where cameras and lights stand."""
    if before is after:
        return True
    before, after = before or [], after or []
    if len(before) != len(after):
        return False
    from .entities import catalog
    for was, now in zip(before, after):
        if was is now:
            continue
        if any(not _same(was.get(key), now.get(key)) for key in was.keys() | now.keys() if key not in ('matrix', 'matrix_close')):
            return False
        if not _same(was.get('matrix'), now.get('matrix')) and catalog()[now['class']]['category'] not in ('camera', 'light'):
            return False
    # A light's filter thrown from a camera or light item goes with that item.
    return not any((entity.get('parameters') or {}).get('projector') for entity in after)


def step(placed, snapshot, width, height, environment, samples, denoise, runtime):
    """The bytes of a scene that is placed's with things elsewhere (SceneLoader::step); None where it is more than that."""
    base = placed.snapshot
    if placed.refused or placed.compiler is None or environment != placed.environment or runtime != placed.runtime or snapshot.get('_draft') or base.get('_draft'):
        return None
    lit = relit = False
    for key in base.keys() | snapshot.keys():
        old, new = base.get(key, _NONE), snapshot.get(key, _NONE)
        if old is new or key in _SAID or key in ('camera', 'meshes'):
            continue
        if key == 'lights':
            if any(was is not now and (was.get('shape') or now.get('shape')) for was, now in zip(old or [], new or [])):
                return None         # (a Mesh Light: its shape, where it stands, is an object of the scene as well)
            lit = lit or not _same(old, new)
        elif key == 'entities':
            if not _entities(base.get('entities'), snapshot.get('entities')):
                return None
            relit = True
        elif not _same(old, new):
            return None
    moved = _moved(base.get('meshes') or [], snapshot.get('meshes') or [])
    if moved is None:
        return None
    from . import moonlightipr_scene as whole
    from .entities import checked, preview, replaces_environment
    meshes = snapshot.get('meshes') or []
    places = []
    for number in moved:
        mesh = meshes[number]
        held = placed.instances.get(mesh.get('identity'))
        # A mesh that is a light, that is cut or whose edges are rounded, or a sea (instance_scale) is packed for where it stands.
        if held is None or mesh.get('identity') in placed.lamps or snapshot.get('render_booleans') or mesh.get('identity') in placed.standing:
            return None
        now = mesh['instances'] if 'instances' in mesh else [mesh.get('matrix', whole.IDENTITY)]
        if len(now) != len(held):
            return None
        places += [struct.pack('<I12f', at, *whole.transform(matrix)) for at, matrix in zip(held, now)]
    # The scene with nothing in it but what the camera and the lights are made from: sharp, as a drag's step is shown.
    thin = {key: value for key, value in snapshot.items() if key != 'motion_steps'}
    thin.update(meshes=[], extra_geometry=[])
    if replaces_environment(thin):
        environment = 0.0
    listed, unsaid = checked(thin), []
    seen = preview(thin, unsaid)
    parts = whole._head(seen, listed, width, height, samples, denoise, runtime, unsaid)[0]
    parts += [struct.pack('<I', len(places))] + places
    if lit or (relit and seen.get('lights')):
        lights = _lights(placed, whole, seen, environment)
        if lights is None:
            return None
        parts += lights
    else:
        parts.append(struct.pack('<I', 0))
    return b''.join(parts)


def _lights(placed, whole, scene, environment):
    """All of a scene's lights, the mesh lights' records as they were; None where they are other lights, or show other pictures."""
    compiler, images, grids = placed.compiler, len(placed.compiler.textures), len(placed.compiler.grids)
    named = {'distant': [], 'local': []}
    distant, local = whole.lights(scene, [], environment, compiler, {'distant': [], 'local': []}, named)
    if len(compiler.textures) != images or len(compiler.grids) != grids:
        placed.refused = True       # (they stand in the list the next step would count from)
        return None
    if named['distant'] != placed.named['distant'] or named['local'] != placed.named['local'][:placed.own] or len(local) != placed.own:
        return None
    local += placed.emitters
    return ([struct.pack('<2I', 1, len(distant))] + [struct.pack('<7fI6fi4f11fI4fI', *light) for light in distant]
            + [struct.pack('<I', len(local))] + local)
