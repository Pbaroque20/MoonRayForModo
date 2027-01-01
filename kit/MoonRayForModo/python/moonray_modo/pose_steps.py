# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A joint pulled while XPU2 RT follows it (a morph, a falloff, any deformer of Modo's), as the scene's text: where the things that hang from it
now stand, the points of the meshes it bends, and nothing else (scene_moves has the places alone, cut_steps the cut faces).

Up to 2026-12-31 the first step of such a drag had the bent meshes read whole, 0.35 s of Modo's thread for a dragon, and the rest of it waited
for the mouse to be let go: then they were read again and tessellated anew, 1.5 s, and the new pose faded in (the user: "it should only read
that transform hierarchy. there is a lag, and if we can get this as immediate feedback instead of a fade in"). A pose moves points and changes no
face, no texture coordinate and no material. Modo has worked the points out for its own viewport by the time they are asked for; and XPU2 knows
from the last tessellation how the surface comes of them (xpu2/interactive/pose_recipe.h).

Fur grown on such a mesh turns with its skin (grown, ROOTS): the renderers find where each strand grows and hold it there (strand_roots.h). Up to
2026-12-31's first poses it stood where it had stood, the skin gone from under it, until the scene was read again."""
from .scene_moves import ASIDE, WHERE, Places, _bare, _same, supposed

# The scene's note of the meshes a deformer bends, for a renderer that keeps how their surfaces come of their points.
NOTE = '/modo/xpu2/posed'
# And of the fur that grows on them: each one's geometry, and after it the mesh it grows on.
ROOTS = '/modo/xpu2/rooted'
# An edit that moves no thing, only points: its text may not be empty.
POINTS_ALONE = '-- points alone\n'


def bent(cache):
    """The mesh items something of Modo's bends beside themselves (shapes.note, of the reading kept): joints, morphs, falloffs."""
    noted = (cache or {}).get('_shapes') or {}
    return sorted(identity for identity, held in (noted.get('meshes') or {}).items() if held.bent)


def item_of(mesh):
    return mesh.get('source_item') or str(mesh.get('identity')).split('|')[0]


def poseable(mesh):
    """Whether a record goes by its points: a cage, or polygons whose normals are made of these (normals_of). One that brings normals of its own
    (a vertex normal map of Modo's) is read again."""
    return not any(mesh.get(key) for key in ('instances', 'volumetric', 'boolean_face', 'normals', '_ocean_plane'))


def grown(scene, items):
    """The fur that grows on these mesh items, which turns with their skin: [(an entry of extra_geometry, the scene's mesh it grows on)]. None where
    something else hangs on their points, that a pose of theirs alone would leave behind: curves or points of a mesh itself, or fur whose skin is not in
    the scene."""
    from . import face_tags
    found, skins = [], {}
    for entry in scene.get('extra_geometry') or ():
        owner = item_of(entry)
        if owner not in items:
            continue
        if entry.get('kind') != 'curves' or '|fur|' not in str(entry.get('identity', '')):
            return None
        if owner not in skins:
            skins[owner] = [mesh for mesh in scene.get('meshes') or () if item_of(mesh) == owner and poseable(mesh)]
        worn = entry.get('material', '')
        skin = next((mesh for mesh in skins[owner] if worn in face_tags.worn(mesh)), None) or next(iter(skins[owner]), None)
        if skin is None:
            return None
        found.append((entry, skin))
    return found


def normals_of(mesh):
    """A normal for each corner of a polygon mesh, made of its points as the scene's text has them made (geometry.prepare, by the adapter over all
    of the machine's threads); None for a cage, and where the text has none either: the renderer smooths it itself then, or not."""
    if mesh.get('subdivision'):
        return None
    from .geometry import prepare
    from .rows import repaired_normals
    made = prepare(mesh)
    values = made.get('normals') if made.get('smooth', True) else None
    return repaired_normals(values, made['faces'], made['vertices']) if values else None


def note(scene, written):
    """The scene text's lines that name those geometries. written: the meshes as the text has them, each (its number, its record)."""
    from .rdla import string
    items, written = set(scene.get('_posed') or ()), list(written)
    named = {id(mesh): '/modo/mesh/%d' % number for number, mesh in written if item_of(mesh) in items and poseable(mesh)}
    if not named:
        return []
    said = lambda name, key, values: ['UserData("%s") {' % name, '  ["string_key"] = "%s",' % key, '  ["string_values"] = {%s},' % ', '.join(map(string, values)), '}']
    # (The text's own records of the meshes, which are the scene's or made of them: by their identities.)
    by_identity = {str(mesh.get('identity')): named[id(mesh)] for number, mesh in written if id(mesh) in named}
    rooted = [name for entry, skin in grown(scene, items) or () if str(skin.get('identity')) in by_identity
              for name in ('/modo/extra/' + entry['identity'], by_identity[str(skin['identity'])])]
    return said(NOTE, 'xpu2_posed', list(named.values())) + (said(ROOTS, 'xpu2_rooted', rooted) if rooted else [])


def followed(session, scene, items):
    """Whether XPU2 takes the points of these mesh items alone, in the scene sent last: it says so of itself (persistent.takes), and of each
    geometry once it knows how its surface comes of its points."""
    from .persistent import takes
    from .text_numbers import of_meshes
    if not items or not scene or not takes(session, 'poses'):
        return False
    meshes, ready, items = scene.get('meshes') or (), getattr(session, '_poses', ()), set(items)
    if any(str(cut).split('|')[0] in items for cutter in scene.get('render_booleans') or () for cut in cutter.get('cuts') or ()):
        return False
    numbers, furs = of_meshes(scene, meshes), grown(scene, items)
    if furs is None or not all('/modo/extra/' + entry['identity'] in ready for entry, _ in furs):
        return False
    those = [index for index, mesh in enumerate(meshes) if item_of(mesh) in items]
    return {item_of(meshes[index]) for index in those} == items and all(poseable(meshes[index]) and '/modo/mesh/%d' % numbers[index] in ready for index in those)


def followed_by_moonlightipr(session, scene, items):
    """The same of MoonLightIPR, in the scene last packed whole for it (moonlightipr_steps.Placed.bends): it keeps how each such mesh's surface comes of its
    points."""
    whole, items = getattr(session, 'whole', None), set(items or ())
    if not items or not scene or whole is None or not getattr(session, 'takes_poses', False):
        return False
    if any(str(cut).split('|')[0] in items for cutter in scene.get('render_booleans') or () for cut in cutter.get('cuts') or ()):
        return False
    furs = grown(scene, items)
    if furs is None or not all(entry['identity'] in whole.rooted for entry, _ in furs):
        return False
    those = [mesh for mesh in scene.get('meshes') or () if item_of(mesh) in items]
    return {item_of(mesh) for mesh in those} == items and all(
        poseable(mesh) and mesh.get('identity') in whole.bends and mesh['identity'] not in whole.lamps and mesh['identity'] not in whole.standing for mesh in those)


def read(item, count):
    """A mesh item's points as Modo now has them, of which it is to have so many; None where it cannot be asked."""
    import lx
    import modo
    from . import mesh_reader
    return mesh_reader.points(modo.meshgeometry.MeshProvider.meshFromMeshChannel(lx.object.Item(item), 'deformed'), count)


def posed(scene, meshes, items, read=read, quick=False, pull=None):
    """The records of a scene (meshes) with the points of these mesh items as Modo now has them, the others as they are; None where one cannot
    be taken so. quick: a step of a drag, whose points come from the mesh's skin where it has one (skins), and cost Modo nothing. pull: what that drag moves
    (skins.at_once)."""
    from . import skins
    out, met = list(meshes), set()
    wanted = {item_of(mesh): len(mesh['vertices']) for mesh in out if item_of(mesh) in items} if quick else {}
    had = {(item, wanted[item]): points for item, points in skins.at_once(scene, wanted, pull).items()} if wanted else {}
    for index, mesh in enumerate(out):
        item = item_of(mesh)
        if item not in items:
            continue
        count = len(mesh['vertices'])
        if not poseable(mesh):
            return None
        if (item, count) not in had:
            points = skins.points(scene, item, count) if quick else None
            if points is None:
                points = read(scene.item(item), count)
                # (Let go, Modo's own points are the scene's; and what its skin had said of this pose is held against them.)
                if not quick:
                    skins.held_against(scene, item, points)
            had[(item, count)] = points
        points = had[(item, count)]
        if points is None:
            return None
        met.add(item)
        # (One that this pose leaves as it was keeps its list: nothing is sent of it.)
        if getattr(points, 'digest', None) is None or points.digest != getattr(mesh['vertices'], 'digest', None):
            out[index] = dict(mesh, vertices=points)
    return out if met == set(items) else None


class Poses(Places):
    """What a drag of joints moves: the meshes they bend (bent: each one's name in the text, by its place in the scene's list), and what hangs from
    them as any object does (entries). stood: the meshes of the scene that text was written from."""

    def __init__(self, entries, bent, stood):
        super().__init__(entries)
        self.bent = dict(bent)
        self.stood = stood

    def _moved(self, kind, before, now):
        if kind != 'meshes':
            return super()._moved(kind, before, now)
        if len(before) != len(now):
            return False
        moving = self.moving[kind]
        for index, (held, record) in enumerate(zip(before, now)):
            if held is record:
                continue
            but = (WHERE if index in moving else ()) + (('vertices',) if index in self.bent else ())
            if not _same(held, record, but) or (index in self.bent and len(held['vertices']) != len(record['vertices'])):
                return False
        return True

    def edit(self, scene):
        """Where everything of it is in a scene, as an edit, and the bent meshes' points beside it (rdlb): None where one is not there."""
        from . import rdlb
        from .rdla import encoder
        text = super().text(scene) if self.entries else POINTS_ALONE
        if text is None:
            return None
        sink = rdlb.Sink()
        try:
            for index, name in self.bent.items():
                held = sink.object('RdlMeshGeometry', name)
                for attribute, values in (('vertex_list_0', scene['meshes'][index]['vertices']), ('normal_list', normals_of(scene['meshes'][index]))):
                    if values is not None:
                        encode, value_type = encoder('vec3', values)
                        held.add(value_type, attribute, encode())
        except (KeyError, IndexError, TypeError):
            return None
        return text, sink.pieces()

    def text(self, scene):
        """That edit with its points written out, for a renderer handed a change as text alone."""
        text = super().text(scene) if self.entries else POINTS_ALONE
        return None if text is None else text + ''.join(self._written(name, scene['meshes'][index]) for index, name in self.bent.items())

    @staticmethod
    def _written(name, mesh):
        from .rdla import _list_text
        normals = normals_of(mesh)
        return 'RdlMeshGeometry("%s") {\n  ["vertex_list_0"] = %s,\n%s}\n' % (
            name, _list_text('vec3', mesh['vertices']), '' if normals is None else '  ["normal_list"] = %s,\n' % _list_text('vec3', normals))

    def added(self, delta, scene):
        """An edit with these places and poses in it whatever it was compared with: a mesh let go in the very pose the text the session holds has
        it in would stay in that of the last step."""
        placed = Places(self.entries).added(delta, scene) if self.entries else delta
        meshes = scene.get('meshes') or ()
        if placed is None or any(index >= len(meshes) or meshes[index].get('identity') != self.stood[index].get('identity') for index in self.bent):
            return None     # (the scene loaded whole: what the steps left in it is gone with it)
        for index, name in self.bent.items():
            was, now = self.stood[index]['vertices'], scene['meshes'][index]['vertices']
            if was is now or (getattr(was, 'digest', 0) == getattr(now, 'digest', 1)):
                placed += self._written(name, scene['meshes'][index])
        return placed


def begun(stood, step, text, left=None):
    """The Poses a drag's first step is, from the two scenes alone (as the arguments their texts are written with) and the text of the first; None
    where anything else of the scene is another. left: what the steps of a drag have moved since that text was written (scene_moves.Known.find): a
    drag of joints before this one, whose meshes these steps pose too; None for anything else, which would stay where it was put."""
    if not stood or not text or tuple(stood[1:]) != tuple(step[1:]) or not (left is None or isinstance(left, Poses)):
        return None
    from .text_numbers import of_meshes
    before, now = _bare(stood[0]), _bare(step[0])
    held, meshes = before.get('meshes') or (), now.get('meshes') or ()
    if len(held) != len(meshes):
        return None
    numbers, found = of_meshes(step[0], meshes), dict(left.bent) if left is not None else {}
    straight = list(meshes)
    for index, (was, mesh) in enumerate(zip(held, meshes)):
        if was is mesh or was.get('vertices') is mesh.get('vertices') or index in found and _same(was, mesh):
            continue
        if len(was['vertices']) != len(mesh['vertices']) or not poseable(mesh):
            if _same(was, mesh, WHERE):
                continue
            return None
        name = '/modo/mesh/%d' % numbers[index]
        if '("%s") {' % name not in text or '("/modo/meshLight/geometry/%d")' % numbers[index] in text:
            return None
        found[index] = name
    if not found:
        return None
    for index in found:
        straight[index] = dict(meshes[index], vertices=held[index]['vertices'])
    # What else moved with them, told as a drag of things alone is.
    as_places = (dict(step[0], meshes=straight),) + tuple(step[1:])
    entries = left.entries if left is not None else ()
    if not Places(entries).alone(before, _bare(as_places[0])):
        places = supposed(stood, as_places, text)
        if places is None:
            return None
        entries = tuple(entries) + tuple(entry for entry in places.entries if entry not in entries)
    poses = Poses(entries, found, held)
    return poses if poses.alone(before, now) else None
