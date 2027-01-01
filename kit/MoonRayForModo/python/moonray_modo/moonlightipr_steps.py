# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A drag's step for MoonLightIPR told as what it is: where the camera, what was moved and the lights now stand (the session's
SceneLoader::step). Packed whole, each step had every mesh, material and environment of the scene looked over for it, written to a file, read
again and sent to the graphics card anew, which took far longer than the picture made of it.

A step is laid over the scene last packed whole (Placed), which it says again only in what a drag moves; anything else that differs has that
scene packed whole, as before (step: None). A Render Boolean, or a part it cuts, is moved as well: the holes are cut ray by ray, and the step has
the few cut faces that are others than that scene's, and what cuts what (_cuts). And a mesh that a joint, a morph or anything else of Modo's bends is
given the points it has now, and nothing else of it (_poses): the session knows how its surface comes of them."""
import struct

# What the session is told of a step by, and what it is known to take steps by: the word stands in its program (moonlightipr_session.cpp).
WORD = b'modo-step-v1'
# And the word before what a step says of its Render Booleans, by which one is known to take that (scene_loader.cpp, StepCuts), and to take
# every step as the bytes it is, after its line, not in hexadecimal: a cut face is long (moonlightipr_session.cpp, Commands::read).
CUTS = b'modo-cuts-v1'
# And the word before the poses of what something bends, by which one is known to take those (scene_loader.cpp, StepPoses).
POSES = b'modo-pose-v1'
_NOTHING_THERE = 0xffffffff

# What of a scene its head says (moonlightipr_scene._head), beside the camera: a step says all of it again. And how finely its meshes are to
# be cut, which a step leaves as they are: they are cut anew once the drag is let go of.
_SAID = {'_drag', '_following', '_moved_alone', '_flat_out', '_moonlightipr_sample_clamp', '_moonlightipr_clamp_depth', '_moonlightipr_roughness_clamp',
         'region', '_geometry_detail', '_detail_keep', 'motion_steps', 'width', 'height', '_posed'}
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
        self.bends = {}             # {one that something bends: its number among the session's meshes, whether it came with a normal a corner}
        self.rooted = set()         # the fur, by its identity, that turns with one of those it grows on
        self.lamps = set()          # the meshes that are lights: their light is packed where they stand
        self.standing = set()       # and those packed for where they stand in some other way (a sea's scale, rounded edges)
        self.compiler = self.named = None
        self.own = 0                # how many of its local lights are lights; the mesh lights' records follow them
        self.emitters = []
        self.records = None         # its placements as they were packed, and what a cut face is packed with (cut)

    def pack(self, compiler, named, own, local, instances, lamps, standing):
        self.compiler, self.own, self.emitters, self.standing = compiler, own, local[own:], set(standing)
        self.named = {kind: list(names) for kind, names in named.items()}
        self.instances, self.lamps = {held: [int(name[1:]) for name in names] for held, names in instances.items()}, set(lamps)

    def cut(self, records, sets, materials, slots, resting, displaces):
        """What its Render Booleans' cut faces are packed with, for the steps that have others (_cuts)."""
        self.records, self.sets, self.materials, self.slots, self.resting, self.displaces = records, sets, materials, dict(slots), resting, displaces


def _same(one, other):
    """Whether two values of a scene are the same: the same object, or an equal one."""
    if one is other:
        return True
    try:
        return bool(one == other)
    except Exception:
        return False


def _moved(before, after, bends=()):
    """The numbers of the meshes that stand elsewhere in after than in before, both a scene's meshes, and of those that have other points, of the ones
    that may (bends, by their identities); None where they differ in more."""
    if before is after:
        return [], []
    if len(before) != len(after):
        return None
    moved, posed = [], []
    for number, (was, now) in enumerate(zip(before, after)):
        if was is now:
            continue
        elsewhere = bent = False
        # (Hundreds of meshes at every step, all but a few with the very same values: those are passed over first.)
        differ = [key for key, old in was.items() if now.get(key, _NONE) is not old]
        if len(now) != len(was) or differ:
            for key in differ + [key for key in now if key not in was]:
                if _same(was.get(key, _NONE), now.get(key, _NONE)):
                    continue
                if key == 'vertices' and now.get('identity') in bends and len(was[key]) == len(now[key]):
                    bent = True
                    continue
                if key not in _PLACE:
                    return None
                elsewhere = True
        if elsewhere:
            moved.append(number)
        if bent:
            posed.append(number)
    return moved, posed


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


def _cut_faces(scene):
    """A scene's cut faces by their identities, but for the empty ones, which hold a place in the scene's text alone."""
    return {mesh['identity']: mesh for mesh in scene.get('meshes') or () if mesh.get('boolean_face') and not mesh.get('boolean_empty')}


def _same_face(one, other):
    # (Their lists are kept from step to step while neither the cutter nor the part has moved: render_booleans.)
    return one is other or (one is not None and all(one.get(key) is other.get(key) for key in ('vertices', 'faces', 'normals'))
                            and all(_same(one.get(key), other.get(key)) for key in ('material', 'face_materials', 'smooth', 'visibility')))


def _cuts(placed, scene):
    """What a step says of the scene's Render Booleans, after all else (the session's StepCuts): nothing where they cut as they do in the
    scene packed whole; else the cut faces that are others than that scene's, where each goes among its placements or past them, those that
    are gone, and what cuts what. None where a step cannot say it."""
    from . import moonlightipr_scene as whole, render_booleans
    before, now = _cut_faces(placed.snapshot), _cut_faces(scene)
    others = [face for identity, face in now.items() if not _same_face(before.get(identity), face)]
    gone = [identity for identity in before if identity not in now]
    if not others and not gone and _same(placed.snapshot.get('render_booleans'), scene.get('render_booleans')):
        return b''
    # A cutter that uses a surface, or a part it could not be cut from exactly, is told by a grid of distances: a file made for each place.
    if placed.records is None or any(cutter['shape'] == render_booleans.MESH_GRID for cutter in scene.get('render_booleans') or ()) or not all(
            face.get('boolean_exact') for face in now.values()):
        return None
    names = {identity: ['i%d' % number for number in numbers] for identity, numbers in placed.instances.items()}
    count, meshes, faces = len(placed.records), [], []
    for face in others:
        identity = face['identity']
        if identity in placed.standing or identity in placed.lamps or placed.displaces(face):
            return None
        held = placed.instances.get(identity)
        if held:
            at, lit = held[0], struct.unpack_from('<I', placed.records[held[0]], 12)[0] >> 8
        elif placed.sets > 1:
            return None         # (which lights reach it is worked out with the whole scene)
        else:
            at, lit, count = count, 0, count + 1
        key, flags, payload, slots = whole.mesh_payload(face, placed.materials, placed.slots, rest=placed.resting)
        faces.append(struct.pack('<4I', at, len(meshes), placed.materials.get(face.get('material', ''), placed.materials['']), whole.seen_by(face) | lit << 8))
        meshes.append(key + struct.pack('<I', flags | whole.MESH_HAS_DATA) + slots + payload)
        names[identity] = ['i%d' % at]
    for identity in gone:
        for number in placed.instances.get(identity) or ():
            faces.append(struct.pack('<4I', number, _NOTHING_THERE, 0, 0))
        names.pop(identity, None)
    text = (render_booleans.description(scene, names) or '').encode('utf-8')
    return b''.join([CUTS, struct.pack('<I', len(meshes))] + meshes + [struct.pack('<I', len(faces))] + faces + [struct.pack('<I', len(text)), text])


def _poses(placed, meshes, posed):
    """What a step says of the meshes (posed: their numbers in the scene) that something bends, where they have other points than in the scene
    packed whole (the session's StepPoses); nothing where none has. None where one's cannot be told."""
    if not posed:
        return b''
    from . import geometry, moonlightipr_scene as whole
    said = []
    for number in posed:
        mesh = meshes[number]
        # (One that is a light or whose edges are rounded is packed for where its points are.)
        if mesh['identity'] in placed.lamps or mesh['identity'] in placed.standing:
            return None
        at, by_corner = placed.bends[mesh['identity']]
        if by_corner:
            # (Its normals, a corner each, as the whole scene's packing has them made: geometry.render_meshes.)
            mesh = geometry.prepare(mesh)
            if not mesh.get('normals') or not mesh.get('smooth', True):
                return None
        points, normals = whole.pose_points(mesh, by_corner)
        if not whole._finite(points) or not whole._finite(normals) or (normals and len(normals) != len(points)):
            return None
        said += [struct.pack('<3I', at, len(points) // 3, 1 if normals else 0), points.tobytes(), normals.tobytes()]
    return b''.join([POSES, struct.pack('<I', len(posed))] + said)


def step(placed, snapshot, width, height, environment, samples, denoise, runtime, cuts=False, poses=False):
    """The bytes of a scene that is placed's with things elsewhere (SceneLoader::step); None where it is more than that. cuts: the session
    takes Render Booleans that cut elsewhere (CUTS). poses: and the points of what something bends (POSES)."""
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
        elif not (_same(old, new) or (cuts and key == 'render_booleans')):
            return None
    before, meshes = base.get('meshes') or [], snapshot.get('meshes') or []
    cut = b''
    if cuts and (base.get('render_booleans') or snapshot.get('render_booleans')):
        if before is not meshes or base.get('render_booleans') is not snapshot.get('render_booleans'):
            cut = _cuts(placed, snapshot)
            if cut is None:
                return None
            before, meshes = ([mesh for mesh in held if not mesh.get('boolean_face')] for held in (before, meshes))
    moved = _moved(before, meshes, placed.bends if poses else ())
    if moved is None:
        return None
    moved, bent = moved
    bent = _poses(placed, meshes, bent)
    if bent is None:
        return None
    from . import moonlightipr_scene as whole
    from .entities import checked, preview, replaces_environment
    places = []
    for number in moved:
        mesh = meshes[number]
        held = placed.instances.get(mesh.get('identity'))
        # A mesh that is a light or whose edges are rounded, or a sea (instance_scale), is packed for where it stands; and one that is cut,
        # for a session that does not take the cuts of a step.
        if held is None or mesh.get('identity') in placed.lamps or (snapshot.get('render_booleans') and not cuts) or mesh.get('identity') in placed.standing:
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
    return b''.join(parts + [bent, cut])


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
