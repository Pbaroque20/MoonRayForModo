# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A Render Boolean dragged while XPU2 RT follows it (cut_steps.py): each step sent as the cutter's place and its cut faces alone, the same
as the whole scene written and compared would have it; the places kept ready for the parts a cutter comes near; and what a drag left
behind put right at its release."""
import re
import shutil
import struct
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import cut_steps, rdla, rdlb, render_booleans, scene_delta, scene_moves  # noqa: E402

BAKER = ROOT / 'build/native-avx/bin/sdf_bake.exe'
LISTS = ('vertex_list_0', 'vertices_by_index', 'face_vertex_count', 'normal_list', 'part_face_indices')


def at(x, y=0.0, z=0.0):
    return [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, float(x), float(y), float(z), 1.0]


def box(identity, x, size=1.0):
    h = 0.5 * size
    points = [(a, b, c) for a in (-h, h) for b in (-h, h) for c in (-h, h)]
    faces = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]
    return {'name': identity, 'identity': identity, 'vertices': points, 'faces': faces, 'material': 'blue', 'matrix': at(x), 'smooth': False}


def knife(x, shape, identity='knife'):
    return {'identity': identity, 'name': 'Boolean', 'shape': shape, 'radius': 0.4, 'height': 0.8, 'local_shader': False, 'matrix': at(x, 0.5), 'hollow': False}


def scene_of(meshes, *cutters):
    """A scene as read for XPU2 RT, its Render Booleans placed."""
    scene = {'meshes': meshes, 'render_booleans': list(cutters), 'camera': {'matrix': at(0, 0, 8), 'focal_mm': 50.0, 'film_mm': 36.0},
             'materials': {'blue': {'color': [0, 0, 1]}}, 'lights': [], 'environments': []}
    with render_booleans.places_ahead():
        render_booleans.place(scene, [])
    return scene


def arguments(scene):
    return scene, 64, 64, 1, 0.0, None


def written(scene):
    with rdlb.collecting() as sink:
        return rdla.scene_text(*arguments(scene)), sink


def moved(scene, x, identity='knife'):
    """A step of a drag of the cutter, as incremental.move_only makes one."""
    step = dict(scene)
    return step if render_booleans.followed(step, {identity: at(x, 0.5)}) else None


def pulled(scene, identity, x):
    """One of a drag of a part."""
    step = dict(scene, meshes=[dict(mesh, matrix=at(x)) if mesh['identity'] == identity else dict(mesh) for mesh in scene['meshes']])
    return step if render_booleans.followed(step, {}) else None


def values(edit):
    """What an edit sets: {(object, attribute): its value as text}."""
    found = {}
    for block in scene_moves.BLOCK.finditer(edit.replace(scene_delta.LIVE, '')):
        for name, value in re.findall(r'  \["(\w+)"\] = (.*),\n', block.group(3)):
            found[(block.group(1), name)] = value
    return found


def held(pieces, name, attribute):
    """A list of an object in a binary scene: what stands there after the list's own header."""
    record = bytes(pieces).split(rdlb.text('RdlMeshGeometry') + rdlb.text(name))[1]
    return record.split(rdlb.text(attribute) + b'\x00\x00', 1)[1]


@unittest.skipUnless(BAKER.is_file(), 'sdf_bake.exe is not built (tools/build_sdf_bake.py)')
class Steps(unittest.TestCase):
    def setUp(self):
        for store in (render_booleans._KEPT, render_booleans._SLOTS, render_booleans._NOT_CUT, render_booleans._BOUNDS, render_booleans._NAMES):
            store.clear()
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, True)
        for name, value in (('baker', lambda: BAKER), ('cache', lambda: folder), ('on', lambda: True)):
            patch = mock.patch.object(render_booleans, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(render_booleans.stop_server)

    def scene(self, shape=0, x=-0.6):
        return scene_of([box('a', -1.2), box('b', 0.0), box('c', 1.2)], knife(x, shape))

    def begun(self, scene, step):
        text, _ = written(scene)
        return text, cut_steps.begun(arguments(scene), arguments(step), text)

    def as_the_whole_scene_has_it(self, text, cuts, step):
        """The step's edit says all that the whole scene, written and compared, would have: the very values and lists."""
        edit, lists = cuts.edit(step)
        whole, sink = written(step)
        wanted, _ = scene_delta.change(text, whole, sink, True, booleans=True)
        self.assertTrue(scene_delta.live(edit))
        told = values(edit)
        for key, value in values(wanted).items():
            self.assertEqual(told.get(key), value, key)
        changed = [line.strip() for line, before in zip(whole.splitlines(), text.splitlines()) if line != before and '-- rdlb' in line]
        self.assertTrue(changed or cuts.entries)
        faces = {render_booleans.names_in(whole)[mesh['identity']][0]: mesh for mesh in step['meshes'] if mesh.get('boolean_face')}
        differing = {name for name, mesh in faces.items() if mesh is not None and mesh['identity'] in cuts.touched}
        for (owner, attribute), (_, name, _, encoded) in sink.lists.items():
            if name in differing:
                self.assertIn(attribute, LISTS)
                self.assertTrue(held(lists, name, attribute).startswith(bytes(encoded)), (name, attribute))
        # And every list that is another in the whole scene is of a face the step holds.
        owner = None
        for line, before in zip(whole.splitlines(), text.splitlines()):
            found = re.search(r'RdlMeshGeometry\("([^"]+)"\)', line)
            owner = found.group(1) if found else owner
            if line != before and '-- rdlb' in line:
                self.assertIn(owner, differing)
        return edit, lists

    def test_a_step_is_what_the_whole_scene_would_say(self):
        for shape in (0, 1, 2, 3):
            with self.subTest(shape=shape):
                self.setUp()
                scene = self.scene(shape)
                step = moved(scene, -0.5)
                text, cuts = self.begun(scene, step)
                self.assertIsNotNone(cuts)
                self.as_the_whole_scene_has_it(text, cuts, step)
                # The steps after it, each from the one before: onto the third part, which had no cut face yet, and off the first.
                for x in (0.1, 0.7, 1.3):
                    before, step = step, moved(step, x)
                    self.assertIsNotNone(step)
                    self.assertTrue(cuts.alone(before, step))
                    self.as_the_whole_scene_has_it(text, cuts, step)

    def test_a_part_pulled_through_a_cutter_is_one_too(self):
        # From where it is not cut, through the cutter and out again, its own place with what is cut of it.
        scene = self.scene(x=0.0)
        step = pulled(scene, 'c', 1.1)
        text, cuts = self.begun(scene, step)
        self.assertEqual([entry[1:] for entry in cuts.entries], [('meshes', 2)])
        for x in (1.1, 0.6, 0.0, -0.4, -3.0):
            before, step = step, pulled(step, 'c', x)
            self.assertTrue(cuts.alone(before, step))
            edit, _ = self.as_the_whole_scene_has_it(text, cuts, step)
            self.assertIn('RdlMeshGeometry("/modo/mesh/2") {\n  ["node_xform"] = ', edit)
        # Another part moved in the middle of it is not this drag's.
        self.assertFalse(cuts.alone(step, pulled(step, 'a', -1.0)))
        # Both of them, as a group carries them.
        both = pulled(pulled(scene, 'c', 1.1), 'a', -1.0)
        self.assertEqual([entry[2] for entry in self.begun(scene, both)[1].entries], [0, 2])
        # A mesh light goes by its light: written whole.
        text = written(scene)[0].replace('RdlMeshGeometry("/modo/mesh/2")', 'RdlMeshGeometry("/modo/meshLight/geometry/2") RdlMeshGeometry("/modo/mesh/2")')
        render_booleans.noted(text, render_booleans.names_in(written(scene)[0]))
        self.assertIsNone(cut_steps.begun(arguments(scene), arguments(pulled(scene, 'c', 1.1)), text))

    def test_a_step_holds_every_cut_face_the_drag_has_touched(self):
        scene = self.scene()
        step = moved(scene, 1.2)
        text, cuts = self.begun(scene, step)
        cuts.edit(step)
        touched = set(cuts.touched)
        self.assertEqual(len(touched), 3)       # (a and b emptied, c cut)
        back = moved(step, -0.6)
        edit, _ = cuts.edit(back)
        self.assertEqual(cuts.touched, touched)
        self.assertEqual(edit.count('RdlMeshGeometry('), 3)
        # Let go where it began, the text the session holds says nothing of it: every one of them goes with the release.
        whole, _ = written(back)
        self.assertEqual([line for line, was in zip(whole.splitlines(), text.splitlines()) if line != was and '-- rdlb' not in line], [])
        released = scene_moves.settled('\n', {'places': cuts}, back)
        self.assertTrue(scene_delta.live(released))
        self.assertEqual(released.count('RdlMeshGeometry('), 3)
        for name in LISTS + ('part_face_count_list', 'visible_in_camera'):
            self.assertEqual(released.count('["%s"]' % name), 3, name)
        self.assertIn(cut_steps.DESCRIBED, released)
        self.assertIsNone(scene_moves.settled(None, {'places': cuts}, back))

    def test_a_scene_with_a_cryptomatte_keeps_its_lines(self):
        # Its object IDs are written by the meshes' names, in lists named by what they hold: a cut face called otherwise once it was
        # empty had the whole scene loaded anew at the release (a tester's connector, 2026-12-30).
        scene = self.scene()
        scene.update(custom_aovs=[{'name': 'Crypto', 'kind': 'cryptomatte', 'category': 'object'}], preview_buffer_files={'beauty': 'beauty.exr'})
        step = moved(scene, 1.2)
        text, cuts = self.begun(scene, step)
        self.assertIn('/modo/crypto/', text)
        self.as_the_whole_scene_has_it(text, cuts, step)
        self.assertEqual(len([mesh for mesh in step['meshes'] if mesh.get('boolean_empty')]), 2)

    def test_the_camera_goes_with_it_and_nothing_else_does(self):
        scene = self.scene()
        step = moved(scene, -0.5)
        step['camera'] = dict(step['camera'], matrix=at(0.5, 0, 8))
        _, cuts = self.begun(scene, step)
        self.assertTrue(cuts.camera)
        self.assertIn('Camera("/modo/camera") {\n  ["node_xform"]', cuts.edit(step)[0])
        lit = dict(moved(scene, -0.5), materials={'blue': {'color': [1, 0, 0]}})
        self.assertIsNone(self.begun(scene, lit)[1])
        part = moved(scene, -0.5)
        part['meshes'] = [dict(mesh, material='red') if mesh['identity'] == 'c' else mesh for mesh in part['meshes']]
        self.assertIsNone(self.begun(scene, part)[1])
        # After a drag of something else whose places the text does not have, the scene is written whole.
        text, _ = written(scene)
        step = moved(scene, -0.5)
        self.assertIsNone(cut_steps.begun(arguments(scene), arguments(step), text, scene_moves.Places([('X("y")', 'lights', 0)])))
        earlier = cut_steps.begun(arguments(scene), arguments(step), text)
        earlier.edit(moved(step, 1.2))
        self.assertEqual(cut_steps.begun(arguments(scene), arguments(step), text, earlier).touched, earlier.touched)

    def test_places_are_ready_for_the_parts_a_cutter_comes_near(self):
        meshes = [box('p%03d' % n, 1.2 * n) for n in range(render_booleans.AHEAD + 20)]
        scene = scene_of(meshes, knife(0.0, 1))
        faces = [mesh for mesh in scene['meshes'] if mesh.get('boolean_face')]
        self.assertEqual(len(faces), render_booleans.AHEAD)
        self.assertEqual([mesh['boolean_owner'] for mesh in faces], ['p%03d' % n for n in range(render_booleans.AHEAD)])
        self.assertEqual([bool(mesh.get('boolean_empty')) for mesh in faces[:2]], [False, True])
        # Into a part that has its place, a move alone; past the last of them, not.
        near = moved(scene, 1.2 * 30)
        self.assertEqual([mesh['identity'] for mesh in near['meshes']], [mesh['identity'] for mesh in scene['meshes']])
        self.assertIsNone(moved(scene, 1.2 * (render_booleans.AHEAD + 5)))
        # Read again where it then stands, the scene has its place, and those around it.
        far = scene_of(meshes, knife(1.2 * (render_booleans.AHEAD + 5), 1))
        self.assertEqual([mesh['identity'] for mesh in far['meshes']][:len(scene['meshes'])], [mesh['identity'] for mesh in scene['meshes']])
        self.assertIsNotNone(moved(far, 1.2 * (render_booleans.AHEAD + 7)))
        # Read again near where it was, nothing is added: one place more would have the whole scene loaded anew.
        again = scene_of(meshes, knife(1.2 * 40, 1))
        self.assertEqual([mesh['identity'] for mesh in again['meshes']], [mesh['identity'] for mesh in far['meshes']])
        # A scene read for anything but XPU2 RT has the cut faces alone, and those that were.
        plain = {'meshes': list(meshes), 'render_booleans': [knife(0.0, 1)], 'materials': {}}
        render_booleans.place(plain, [])
        owners = [mesh['boolean_owner'] for mesh in plain['meshes'] if mesh.get('boolean_face')]
        self.assertEqual(owners[0], 'p000')
        self.assertLess(len(owners), 6)

    def test_cut_together_they_are_as_one_by_one(self):
        # One request for all the cut faces of a step (sdf_bake.exe serve, CAPS), worked out side by side: the very faces.
        def faces(shape):
            render_booleans._KEPT.clear()
            scene = scene_of([box('p%d' % n, 0.13 * n, 0.5) for n in range(9)], dict(knife(0.5, shape), radius=0.6))
            return {mesh['identity']: (bytes(mesh['vertices'].data), bytes(mesh['faces'].data), bytes(mesh['normals'].data) if mesh['normals'] else b'')
                    for mesh in scene['meshes'] if mesh.get('boolean_exact')}
        for shape in (0, 1, 2, 3):
            with mock.patch.object(render_booleans, '_cut_together', lambda wanted: None):
                singly = faces(shape)
            with mock.patch.object(render_booleans, 'cut_face', side_effect=AssertionError('asked for singly')) as asked:
                try:
                    together = faces(shape)
                except AssertionError:
                    if render_booleans._SERVER.get('singly'):
                        self.skipTest('this sdf_bake.exe cuts one at a time')
                    raise
            self.assertGreater(len(singly), 3)
            self.assertEqual(together, singly)
            self.assertFalse(asked.called)

    def test_what_cannot_be_told_so_waits(self):
        scene = self.scene()
        scene['render_booleans'][0]['shape'] = render_booleans.MESH_GRID       # (its surface a mesh's)
        self.assertIsNone(moved(scene, -0.5))
        scene = self.scene()
        with mock.patch.object(render_booleans, 'cut_face', lambda *a, **k: None), mock.patch.object(render_booleans, '_cut_together', lambda wanted: None):
            self.assertIsNone(moved(scene, -0.5))       # (no exact cut face to be had)

    def test_a_step_is_the_scene_read_there(self):
        # As a reading leaves it, its objects' settings on every mesh, the cut faces among them: the reading that checks a release
        # finds the scene that was sent, which is then not sent again (panel).
        from moonray_modo import scene_digest

        def read(x):
            scene = self.scene(x=x)
            for mesh in scene['meshes']:
                mesh.update(geometry_settings={'override': False}, subdivision_level=3)
            return scene
        for x in (-0.5, 1.2, 9.0):
            self.assertEqual(scene_digest.digest(moved(read(-0.6), x)), scene_digest.digest(read(x)), x)

    def test_a_scene_taken_back_keeps_its_own_order_of_places(self):
        scene = self.scene()
        order = [mesh['identity'] for mesh in scene['meshes']]
        render_booleans._SLOTS.clear()      # (another session of Modo's: the Scene cache)
        step = moved(scene, 1.2)
        self.assertEqual([mesh['identity'] for mesh in step['meshes']], order)

    def test_a_scene_of_many_meshes_does_not_walk_them_at_each_step(self):
        meshes = [box('p%04d' % n, 1.2 * n) for n in range(render_booleans.KEPT_LIMIT + 50)]
        scene = scene_of(meshes, knife(0.0, 1))
        with mock.patch.object(render_booleans, 'bounds', side_effect=render_booleans.bounds) as walked:
            self.assertIsNotNone(moved(scene, 0.1))
        self.assertLess(walked.call_count, 10)


    def test_cut_faces_come_and_go_where_the_renderer_takes_them_so(self):
        # XPU2's scene has a place for each: a cut past them is no step of its. MoonLightIPR's steps may have more, or fewer.
        scene = scene_of([box('a', -1.2), box('b', 0.0), box('c', 1.2)], knife(-1.2, 0))
        with mock.patch.object(render_booleans, 'AHEAD', 0):
            render_booleans._SLOTS.clear()
            scene = scene_of([box('a', -1.2), box('b', 0.0), box('c', 1.2)], knife(-1.2, 0))
            faces = lambda held: [mesh['identity'] for mesh in held['meshes'] if mesh.get('boolean_face') and not mesh.get('boolean_empty')]
            self.assertEqual(len(faces(scene)), 1)
            step = dict(scene)
            self.assertFalse(render_booleans.followed(step, {'knife': at(1.2, 0.5)}))
            step = dict(scene)
            self.assertTrue(render_booleans.followed(step, {'knife': at(1.2, 0.5)}, True))
            self.assertEqual(len(faces(step)), 1)
            self.assertNotEqual(faces(step), faces(scene))

    # The running sdf_bake.exe makes a primitive cutter's surface itself, by its numbers: made here, a ball's 9,000 points were most of what a
    # step of its drag cost the kit (the user, 2026-12-31: "any python script that can be made into native c++ do it").
    def drawn(self, value):
        held = render_booleans._SERVER['drawn']
        render_booleans._SERVER['drawn'] = value
        self.addCleanup(render_booleans._SERVER.__setitem__, 'drawn', held)

    def cut(self, shape, matrix, drawn):
        render_booleans.stop_server()
        render_booleans._KEPT.clear()
        cutter = {'identity': 'knife', 'name': 'Boolean', 'shape': shape, 'radius': 0.55, 'height': 1.1, 'matrix': matrix}
        self.drawn(str(BAKER) if drawn else None)
        answer = render_booleans._served_cap(box('a', 0.0, 1.0), cutter)
        self.assertIsNotNone(answer)
        return answer

    def test_the_very_faces_of_the_polygons_made_here(self):
        turned = [0.8, 0.36, -0.48, 0, 0.0, 0.96, 0.72, 0, 0.6, -0.48, 0.64, 0, 0.35, 0.3, 0.25, 1]
        for shape in (0, 1, 2, 3):
            for matrix in (at(0.35, 0.3), turned):
                with self.subTest(shape=shape, matrix=matrix[0]):
                    self.assertEqual(self.cut(shape, matrix, False), self.cut(shape, matrix, True))

    def test_a_program_from_before_it_is_sent_the_polygons(self):
        asked, ask = [], render_booleans._ask

        def before(code, payload):
            asked.append((code, b'MPRM1' in payload))
            if code == b'CAP ' and b'MPRM1' in payload:
                return b'ERR ', b'not a cutter'
            if code == b'CAPS' and b'MPRM1' in payload:
                count = payload[:4]
                return b'MCPS', count + (b'ERR ' + (12).to_bytes(8, 'little') + b'not a cutter') * int.from_bytes(count, 'little')
            return ask(code, payload)
        self.drawn(None)
        with mock.patch.object(render_booleans, '_ask', before):
            scene = scene_of([box('a', -0.4), box('b', 0.4)], knife(0.0, 0))
            self.assertEqual(sum(1 for mesh in scene['meshes'] if mesh.get('boolean_exact')), 2)
            refused = [entry for entry in asked if entry[1]]
            self.assertEqual(len(refused), 1)
            render_booleans.followed(dict(scene), {'knife': at(0.1, 0.5)})
            self.assertEqual([entry for entry in asked if entry[1]], refused)       # (not tried again)

    def test_the_box_it_fills_goes_by_its_numbers(self):
        turned = [0.8, 0.36, -0.48, 0, 0.0, 0.96, 0.72, 0, 0.6, -0.48, 0.64, 0, 0.35, 0.3, 0.25, 1]
        for shape in (0, 1, 2, 3):
            for matrix in (at(0.35, 0.3), turned):
                cutter = {'shape': shape, 'radius': 0.55, 'height': 1.1, 'matrix': matrix}
                local, _ = render_booleans.primitive(shape, 0.55, 1.1)
                low, high = render_booleans.bounds([render_booleans.transform((x, y - (0.55 if shape == 3 else 0), z), matrix) for x, y, z in local])
                lo, hi = render_booleans.reach_of(cutter)
                for k in range(3):
                    # Never within its points, and no more than its flat sides stand off the curve.
                    self.assertTrue(-1e-9 < low[k] - lo[k] < 1e-3 and -1e-9 < hi[k] - high[k] < 1e-3, (shape, k, low, lo, high, hi))


class Sent(unittest.TestCase):
    def test_a_mesh_as_modo_hands_it_over_is_sent_as_its_lists_are(self):
        from array import array
        from moonray_modo.rows import Faces, Rows
        points = [(float(n), 0.5 * n, -1.0 * n) for n in range(12)]
        run = Rows(array('f', [c for p in points for c in p]), 3, 'v')
        for faces in ([[0, 1, 2], [3, 4, 5], [9, 10, 11]], [[0, 1, 2, 3], [4, 5, 6, 7], [8, 9, 10, 11]], [[0, 1, 2], [3, 4, 5, 6], [7, 8, 9, 10, 11]]):
            held = Faces(array('I', [c for f in faces for c in f]), array('I', map(len, faces)), 'f')
            self.assertEqual(render_booleans._mesh_body(run, held), render_booleans._mesh_body(points, faces))


class Wired(unittest.TestCase):
    """The preview, the kit's session and XPU2 say the same of it."""
    PANEL = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
    SESSION = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')

    def test_the_renderer_says_that_it_takes_them(self):
        self.assertIn('@@MODO_XPU2 TAKES lists cuts objects', self.SESSION)
        self.assertIn("takes(getattr(self.renderer,'session',None),'cuts')", self.PANEL)

    def test_a_drag_of_a_cutter_goes_on_from_there(self):
        tick = self.PANEL[self.PANEL.index('    def _live_tick(self):'):]
        asked = tick.index('cutting=held and')
        # At each step, and at the release, of XPU2 RT and of MoonLightIPR (the user, 2026-12-31).
        self.assertEqual(tick[asked:].count('cuts=self._cuts_followed()'), 3)
        self.assertIn('if cutting and not self._cuts_followed():', tick)
        followed = self.PANEL[self.PANEL.index('    def _cuts_followed(self):'):]
        self.assertIn("return COME_AND_GO if getattr(getattr(self.renderer,'moonlightipr',None),'takes_cuts',False) else False", followed[:1400])

    def test_the_light_stands_and_the_card_takes_the_cut_alone(self):
        # Rhea learned all its light anew for each cut, three of the four or five seconds until one was seen (rhea/DESIGN.md 66).
        cuts = self.SESSION[self.SESSION.index('if (rheaCuts) {'):]
        self.assertIn('rheaView.cutsEdited(*scene.plan, rheaDragStep);', cuts[:900])
        self.assertIn('if (rheaWanted && fresh && !scene.cameraFrom && !rheaKeeps && !rheaCuts && !rheaObjects && !rheaMoves) {', self.SESSION)      # (where it is let go of)
        self.assertIn('gpu->updateCuts(scene.plan)', self.SESSION)
        realtime = (ROOT / 'rhea/rhea_realtime.h').read_text(encoding='utf-8')
        edited = realtime[realtime.index('void cutsEdited('):]
        self.assertNotIn('store.clear()', edited[:edited.index('\n    }\n')])

    def test_what_shows_the_same_is_not_shaded_again(self):
        warp = (ROOT / 'rhea/object_warp.h').read_text(encoding='utf-8')
        kept = warp[warp.index('Lits lightKept('):]
        kept = kept[:kept.index('return Lits{nullptr, each_[kind].data()};')]
        self.assertLess(kept.index('cardMet(job_, asks_.data(), count)'), kept.index('lightNow(scene, askNew_.data(), fresh'))
        # For a picture that asks for it alone: every other lets go of what was kept.
        self.assertIn('answering_ = std::exchange(keepsAnswers, 0)', warp)
        self.assertIn('if (!answering_ && answered_) letGoAnswers();', warp)

    def test_both_programs_call_the_cut_faces_the_same(self):
        said = (ROOT / 'xpu2/interactive/cpu_scene.h').read_text(encoding='utf-8')
        self.assertIn('line.rfind("made\\t",0)==0', said)
        self.assertIn("'made\\t' + name", (ROOT / 'kit/MoonRayForModo/python/moonray_modo/render_booleans.py').read_text(encoding='utf-8'))


class TheToolOnTheDisk(unittest.TestCase):
    def test_it_is_looked_for_once_for_all_of_a_steps_cut_faces(self):
        """For each of them, 28 times a step: 8 ms of Modo's thread (2027-01-01)."""
        looked, sent = [], []
        place = [1.0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
        cutter = {'identity': 'cutter', 'shape': 0, 'radius': 0.5, 'height': 1.0, 'matrix': place}
        wanted = [('face %d' % k, ('made of', k), None, {'identity': 'part %d' % k, 'matrix': place, 'vertices': [], 'faces': []}, cutter, ()) for k in range(24)]
        with mock.patch.object(render_booleans, 'baker', lambda: looked.append(1) or 'sdf_bake.exe'), mock.patch.object(render_booleans, '_load', lambda mesh: 7), \
                mock.patch.object(render_booleans, '_let_go', lambda keep: None), mock.patch.object(render_booleans, '_ask', lambda code, payload: sent.append((code, payload))), \
                mock.patch.dict(render_booleans._SERVER, {'refused': None}), mock.patch.dict(render_booleans._KEPT, clear=True):
            render_booleans._SERVER.pop('singly', None), render_booleans._SERVER.pop('drawn', None)
            render_booleans._cut_together(wanted)
        self.assertEqual((len(looked), [code for code, _ in sent]), (1, [b'CAPS']))
        self.assertEqual(sent[0][1][:4], struct.pack('<I', 24))


if __name__ == '__main__':
    unittest.main()
