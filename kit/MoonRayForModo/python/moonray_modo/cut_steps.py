# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A Render Boolean, or a part it cuts, pulled while XPU2 RT follows it, as the scene's text: where the cutters and the parts now are, the
cut faces made again there, and nothing else, as a light's or an object's drag is sent (scene_moves).

Up to 2026-12-30 such a drag waited for the mouse to be let go: every step would have had the whole scene written and compared, and XPU2
took a new cut for a new scene, all its light learned again, 4.3 to 4.9 s from the release to the cut on an engine of 683,000 triangles
(the user: "improve latency for render booleans ... or have the geometry update in realtime if possible"). The holes themselves are cut
ray by ray and cost nothing to move; what is made again is the cut faces, a few hundred triangles each."""
from .scene_moves import ASIDE, BLOCK, WHERE, Places, _bare, _same

# What of a cutter's record is another once it, or what it cuts, has moved (render_booleans.place).
OF_A_CUT = ('matrix', 'reach', 'cuts', 'faces')
DESCRIBED = 'UserData("/modo/render_booleans")'


def _face_lists(face):
    """A cut face's long lists, by the names the renderer has for them: (the kind they are written as, the rows)."""
    lists = [('vertex_list_0', 'vec3', face['vertices']), ('vertices_by_index', 'indices', face['faces']), ('face_vertex_count', 'counts', face['faces'])]
    if face.get('normals'):
        from .rows import repaired_normals
        lists.append(('normal_list', 'vec3', repaired_normals(face['normals'], face['faces'], face['vertices'])))
    return lists


def _face_parts(face):
    """Its faces by the one material it wears, as rdla writes them: every one of them, in order."""
    from array import array
    return array('I', range(len(face['faces'])))


def _shape_of(face):
    """What a cut face's lines in the text go by, but for the values: a step may change none of it."""
    return face.get('identity'), face.get('material', ''), bool(face.get('smooth')), bool(face.get('normals'))


class Cuts(Places):
    """What a drag of Render Booleans and of what they cut moves: the cutters, the parts (entries), the cut faces, the camera with them
    where it moved too. names: what the scene's text calls each mesh, by its identity (render_booleans.names_in); stood: the scene that
    text was written from."""

    def __init__(self, entries, names, stood):
        super().__init__(entries)
        self.names = names
        self.stood = {face['identity']: face for face in stood.get('meshes') or () if face.get('boolean_face')}
        # The cut faces a step has made another than the text has them: each later step holds them all, as it may take the place of
        # one not sent yet, and so does the release (added).
        self.touched = set()

    def alone(self, before, now):
        """Whether a scene differs from the one before it in where the cutters and the parts stand and in what is cut, the camera's place
        besides."""
        if before.keys() - now.keys() - set(ASIDE):
            return False
        for key, value in now.items():
            held = before.get(key)
            if held is value or key in ASIDE:
                continue
            if key == 'meshes':
                if not self._faces_alone(held or (), value or ()):
                    return False
            elif key == 'render_booleans':
                if len(held or ()) != len(value) or not all(a is b or _same(a, b, OF_A_CUT) for a, b in zip(held, value)):
                    return False
            elif key == 'camera':
                if not (self.camera and held and _same(held, value, WHERE)):
                    return False
            elif key not in before or held != value:
                return False
        return True

    def _faces_alone(self, before, now):
        if len(before) != len(now):
            return False
        moving = self.moving['meshes']
        for index, (held, mesh) in enumerate(zip(before, now)):
            if held is mesh:
                continue
            if held.get('boolean_face') and mesh.get('boolean_face'):
                if _shape_of(held) != _shape_of(mesh):
                    return False
            elif not _same(held, mesh, WHERE if index in moving else ()):
                return False
        return True

    def _faces(self, scene):
        """(its name in the text, the cut face) for each that has been another than the text has it."""
        found = []
        for face in scene.get('meshes') or ():
            if not face.get('boolean_face'):
                continue
            identity, was = face['identity'], self.stood.get(face['identity'])
            if was is None:
                return None
            if identity not in self.touched:
                if was is face or (all(was.get(key) is face.get(key) for key in ('vertices', 'faces', 'normals')) and was.get('visibility') == face.get('visibility')):
                    continue
                self.touched.add(identity)
            found.append((self.names[identity][0], face))
        return found

    def _described(self, scene):
        from .rdla import string
        from .render_booleans import description
        text = description(scene, self.names)
        return text and '%s {\n  ["string_values"] = {%s},\n}\n' % (DESCRIBED, string(text))

    def edit(self, scene):
        """The scene with its cutters and cut faces where they now are, as an edit and the long lists beside it (rdlb): None where one is
        not there."""
        from . import rdlb
        from .rdla import encoder, visibility_lines
        from .scene_delta import LIVE
        placed = super().text(scene) if self.entries else ''
        described, faces = self._described(scene), self._faces(scene)
        if placed is None or not described or faces is None:
            return None
        out, sink = [LIVE, placed, described], rdlb.Sink()
        for name, face in faces:
            out.append('RdlMeshGeometry("%s") {\n%s\n  ["part_face_count_list"] = {%d},\n}\n' % (
                name, '\n'.join(visibility_lines(face['visibility'], '  ')), len(face['faces'])))
            held = sink.object('RdlMeshGeometry', name)
            for attribute, kind, rows in _face_lists(face):
                encode, value_type = encoder(kind, rows)
                held.add(value_type, attribute, encode())
            held.add(rdlb.INT_VECTOR, 'part_face_indices', rdlb.int_list(_face_parts(face)))
        return ''.join(out), sink.pieces() if faces else None

    def text(self, scene):
        """That edit with its lists written out, for a renderer handed a change as text alone."""
        from .rdla import _list_text, visibility_lines
        from .scene_delta import LIVE
        placed = super().text(scene) if self.entries else ''
        described, faces = self._described(scene), self._faces(scene)
        if placed is None or not described or faces is None:
            return None
        out = [LIVE, placed, described]
        for name, face in faces:
            lines = visibility_lines(face['visibility'], '  ') + ['  ["%s"] = %s,' % (attribute, _list_text(kind, rows)) for attribute, kind, rows in _face_lists(face)]
            lines += ['  ["part_face_count_list"] = {%d},' % len(face['faces']), '  ["part_face_indices"] = {%s},' % ', '.join(map(str, _face_parts(face)))]
            out.append('RdlMeshGeometry("%s") {\n%s\n}\n' % (name, '\n'.join(lines)))
        return ''.join(out)

    def added(self, delta, scene):
        """An edit with every cut face a step has touched in it, whatever it was compared with: one that the cutter passed over and left
        would keep the cut of the last step, as the text the edit was made against does not know of it."""
        from .scene_delta import LIVE
        whole = self.text(scene) if delta is not None else None
        if whole is None:
            return None     # (the scene loaded whole: what the steps left in it is gone with it)
        whole = whole[len(LIVE):]
        # (What the edit sets of the same objects goes first, and these over it: the same values, all of them.)
        return (delta if delta.startswith(LIVE) else LIVE + delta) + whole


def begun(stood, step, text, left=None):
    """The Cuts a drag's first step is, from the two scenes alone (as the arguments their texts are written with) and the text of the
    first; None where anything else of the scene is another, or that text does not have each cut face under a name of its own. left:
    what the steps of a drag have moved since that text was written (scene_moves.Known.find): a drag of cutters before this one, whose
    cut faces these steps set too; None for anything else, which would stay where it was put."""
    from .render_booleans import names_in
    if not stood or not text or tuple(stood[1:]) != tuple(step[1:]) or not (left is None or isinstance(left, Cuts)):
        return None
    before, now = _bare(stood[0]), _bare(step[0])
    names = names_in(text)
    if names is None or not now.get('render_booleans'):
        return None
    faces = [mesh for mesh in before.get('meshes') or () if mesh.get('boolean_face')]
    if any(len(names.get(face['identity']) or ()) != 1 for face in faces):
        return None
    entries = []
    from .text_numbers import of_meshes
    numbers = of_meshes(step[0], now.get('meshes') or ())
    for index, (was, mesh) in enumerate(zip(before.get('meshes') or (), now.get('meshes') or ())):
        if was is mesh or was.get('boolean_face') or _same(was, mesh):
            continue
        # (A mesh light's own copy of its mesh goes by the light: written whole. And each piece of a mesh in pieces has its place.)
        called = names.get(mesh.get('identity'))
        if not called or '("/modo/meshLight/geometry/%d")' % numbers[index] in text:
            return None
        entries += [('RdlMeshGeometry("%s")' % name, 'meshes', index) for name in called]
    if before.get('camera') is not now.get('camera') and before.get('camera') != now.get('camera'):
        from .rdla import camera_delta
        block = BLOCK.match(camera_delta(now) or '')
        if block is None:
            return None
        entries.append((block.group(1), 'camera', None))
    cuts = Cuts(entries, names, before)
    if left is not None:
        cuts.touched |= left.touched
    return cuts if cuts.alone(before, now) else None
