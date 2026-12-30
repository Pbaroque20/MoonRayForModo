# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Camera Navigation in RT (the user, 2026-12-17; camera_navigation): an Alt drag in the preview moves the render camera
as a Modo viewport does. The camera's moves themselves (tumble about a point ahead, pan along its own axes, dolly down its
view), a parent's space undone (local_of), and the preview's switch (off by default) and its command. Placing the camera
in Modo through a parent and each rotation order is tools/probe_cl_camera_place.py's (exact to 1e-15)."""
import math
import pathlib
import sys
import types
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import camera_navigation as nav  # noqa: E402

# A camera 4 units back on +z, 1 up, looking down -z.
CAMERA = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 1, 4, 1]


def rows(m):
    return [m[0:3], m[4:7], m[8:11], m[12:15]]


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


class Moves(unittest.TestCase):
    def assertOrthonormal(self, m):
        x, y, z, _ = rows(m)
        for a in (x, y, z):
            self.assertAlmostEqual(dot(a, a), 1.0, places=9)
        for a, b in ((x, y), (y, z), (x, z)):
            self.assertAlmostEqual(dot(a, b), 0.0, places=9)

    def test_tumble_keeps_the_pivot(self):
        pivot = [0.0, 1.0, 0.0]  # 4 ahead
        for yaw, pitch in ((30, 0), (0, -20), (75, 40), (-120, 10)):
            m = nav.tumbled(CAMERA, yaw, pitch, 4.0)
            self.assertOrthonormal(m)
            _, _, z, p = rows(m)
            ahead = [p[i] - z[i] * 4.0 for i in range(3)]
            for i in range(3):
                self.assertAlmostEqual(ahead[i], pivot[i], places=9)

    def test_tumble_yaw_turns_about_world_up(self):
        m = nav.tumbled(CAMERA, 90.0, 0.0, 4.0)
        _, y, _, p = rows(m)
        self.assertAlmostEqual(p[1], 1.0, places=9)  # height kept
        self.assertAlmostEqual(y[1], 1.0, places=9)  # still upright
        self.assertAlmostEqual(abs(p[0]), 4.0, places=9)

    def test_tumble_about_the_selection_wherever_it_is(self):
        # A pivot off to the side and below (after a pan): the camera orbits it, its distance kept, the pivot where it was
        # in the view.
        pivot = [1.5, 0.2, -1.0]
        def seen(m):
            x, y, z, p = rows(m)
            d = [pivot[i] - p[i] for i in range(3)]
            return [dot(d, x), dot(d, y), dot(d, z)]
        before = seen(CAMERA)
        for yaw, pitch in ((30, 0), (-45, 0), (0, 25), (60, -15)):
            m = nav.tumbled_about(CAMERA, yaw, pitch, pivot)
            self.assertOrthonormal(m)
            self.assertAlmostEqual(nav.distance_to(m, pivot), nav.distance_to(CAMERA, pivot), places=9)
            if pitch == 0:
                for a, b in zip(seen(m), before):
                    self.assertAlmostEqual(a, b, places=9)
        stepped = nav.step(CAMERA, 'tumble', 20, 0, 100, 4.0, 1.0, pivot)
        self.assertAlmostEqual(nav.distance_to(stepped, pivot), nav.distance_to(CAMERA, pivot), places=9)

    def test_pan_and_dolly(self):
        m = nav.panned(CAMERA, 2.0, -1.0)
        self.assertEqual(rows(m)[3], [2.0, 0.0, 4.0])
        m = nav.dollied(CAMERA, 1.5)
        self.assertEqual(rows(m)[3], [0.0, 1.0, 2.5])
        self.assertEqual(rows(m)[:3], rows(CAMERA)[:3])

    def test_mouse_steps(self):
        right = nav.step(CAMERA, 'pan', 10, 0, 100, 4.0, math.radians(40))
        self.assertLess(rows(right)[3][0], 0.0)  # the camera moves left as the picture is dragged right
        forward = nav.step(CAMERA, 'dolly', 0, -10, 100, 4.0, math.radians(40))
        self.assertLess(rows(forward)[3][2], 4.0)  # dragging up moves in
        turned = nav.step(CAMERA, 'tumble', 10, 0, 100, 4.0, math.radians(40))
        self.assertNotEqual(turned, CAMERA)
        self.assertEqual(nav.step(CAMERA, 'other', 5, 5, 100, 4.0, 1.0), CAMERA)

    def test_local_of_undoes_a_parent(self):
        parent = [0, 0, -1, 0, 0, 1, 0, 0, 1, 0, 0, 0, 5, 0, 2, 1]  # turned 90 degrees about y, moved
        world = nav.tumbled(CAMERA, 25.0, 10.0, 4.0)
        local = nav.local_of(world, parent)
        back = [sum(local[4 * i + k] * parent[4 * k + j] for k in range(4)) for i in range(4) for j in range(4)]
        for a, b in zip(back, world):
            self.assertAlmostEqual(a, b, places=9)
        self.assertEqual(nav.local_of(world, None), world)


class OneUndo(unittest.TestCase):
    """A drag in the picture: one command of it all leaves an undo."""

    def ran(self, steps, **how):
        ran = []
        drag = nav.Drag(ran.append, 'camera7', CAMERA, **how)
        for step in steps:
            drag.to(step)
        drag.end()
        drag.end()
        return ran

    def test_the_steps_leave_none_and_the_end_one(self):
        steps = [nav.tumbled(CAMERA, turn, 0.0, 4.0) for turn in (5.0, 10.0, 15.0)]
        ran = self.ran(steps)
        self.assertEqual([line.split(' ')[0] for line in ran], ['!moonray.preview.moveCamera'] * 4 + ['!moonray.preview.placeCamera'])
        # Put back where it began before it is placed: the undo then brings back that, and not the last step but one.
        self.assertEqual(ran[3], nav.command('moveCamera', CAMERA, 'camera7'))
        self.assertEqual(ran[4], nav.command('placeCamera', steps[-1], 'camera7'))
        self.assertTrue(ran[4].endswith(' {camera7}'))

    def test_what_placing_makes_new_has_an_undo_of_its_own(self):
        moved = nav.tumbled(CAMERA, 5.0, 0.0, 4.0)
        self.assertEqual(self.ran([moved], makes=True),
                         [nav.command('placeCamera', CAMERA, 'camera7'), nav.command('moveCamera', moved, 'camera7'),
                          nav.command('moveCamera', CAMERA, 'camera7'), nav.command('placeCamera', moved, 'camera7')])

    def test_a_click_places_nothing(self):
        self.assertEqual(self.ran([], makes=True), [])

    def test_when_placing_makes_something_new(self):
        def item(position=True, rotation=True, keys=''):
            held = [(kind, name) for kind, name, there in (('translation', 'pos.X', position), ('rotation', 'rot.Y', rotation), ('scale', 'scl.X', True)) if there]
            made = [types.SimpleNamespace(type=kind, channels=lambda kind=kind, name=name: [Channel(name, keys=[0.0] if kind == keys else [])]) for kind, name in held]
            return types.SimpleNamespace(itemGraph=lambda name: types.SimpleNamespace(reverse=lambda: made))
        for state in ('off', 'anim'):
            with modo_says(state):
                self.assertFalse(nav.makes_new(item()))
                self.assertFalse(nav.makes_new(item(keys='scale')), 'its scale is left alone')
                self.assertTrue(nav.makes_new(item(position=False)))
                self.assertTrue(nav.makes_new(item(rotation=False)))
                self.assertTrue(nav.makes_new(item(keys='rotation')), 'a single key too')
        with modo_says('all'):
            self.assertTrue(nav.makes_new(item()), 'Auto Key')


class Channel:
    """A Modo channel as the kit's writing of it sees one: its keys, and what was written of them."""

    def __init__(self, name, keys=(), value=0.0):
        self.name, self.index, self.keys, self.value, self.item, self.wrote, self.layers = name, 7, list(keys), value, self, [], []
        self.scene = types.SimpleNamespace(chanRead=self, chanWrite=self)

    @property
    def isAnimated(self):
        return len(self.keys) > 1

    def set(self, *layer):
        self.layers.append(layer)

    def Envelope(self, item, index):
        if not self.keys:
            raise LookupError('no envelope')
        return self.keys

    def DoubleKey(self, item, index, value, create):
        self.wrote.append((item is self, index, value, create))


def modo_says(state):
    """Auto Key's mode, as anim.autoKey answers it; an exception for a Modo that does not."""
    def ask(line):
        if line != 'anim.autoKey ?' or isinstance(state, Exception):
            raise state if isinstance(state, Exception) else RuntimeError(line)
        return state
    return mock.patch.dict('sys.modules', lx=types.SimpleNamespace(eval=ask, symbol=types.SimpleNamespace(s_ACTIONLAYER_EDIT='edit')))


class Keys(unittest.TestCase):
    """An animated camera keeps its animation: a move is a key at the current time (tools/probe_cl_camera_place.py, in Modo)."""

    def test_a_value_is_written_as_a_key(self):
        channels = [Channel('pos.X', keys=[0.0, 1.0]), Channel('pos.Y')]
        nav.write(channels, (2, 3.5), False)
        self.assertEqual([channel.wrote for channel in channels], [[(True, 7, 2.0, False)], [(True, 7, 3.5, False)]])
        self.assertEqual(channels[0].layers, [()], 'the edit layer, at the current time')
        nav.write(channels[1:], (4.0,), True)
        self.assertEqual(channels[1].wrote[-1], (True, 7, 4.0, True))

    def test_auto_key(self):
        for state, wanted in (('all', True), ('anim', False), ('off', False), (RuntimeError('no such command'), False)):
            with modo_says(state):
                self.assertEqual(nav.keys_everything(), wanted, state)

    def test_a_single_key_is_one(self):
        with modo_says('anim'):
            self.assertEqual([nav.keyed(Channel('pos.X', keys=keys)) for keys in ([], [0.0], [0.0, 1.0])], [False, True, True])

    def test_nothing_places_a_camera_by_a_plain_write(self):
        for name in ('python/moonray_modo/camera_navigation.py', 'lxserv/moonray_volume_fit.py'):
            source = (ROOT / 'kit/MoonRayForModo' / name).read_text(encoding='utf-8')
            self.assertNotRegex(source, r"(position|rotation|\)|channel)\.set\([^)]", name)

    def test_the_angles_nearest_to_those_there(self):
        def turn(angles, order='zxy'):
            """The rows of the turn about X, Y and Z in this order."""
            made = [[float(i == j) for j in range(3)] for i in range(3)]
            for axis in order:
                a = 'xyz'.index(axis); b, c = (a + 1) % 3, (a + 2) % 3; s, k = math.sin(angles[a]), math.cos(angles[a])
                step = [[float(i == j) for j in range(3)] for i in range(3)]
                step[b][b], step[b][c], step[c][b], step[c][c] = k, s, -s, k
                made = [[sum(made[i][n] * step[n][j] for n in range(3)) for j in range(3)] for i in range(3)]
            return made
        degrees = math.radians
        for order in ('zxy', 'xyz', 'yxz'):
            middle = 'xyz'.index(order[1])
            for angles, now in (((-.1, degrees(10), .02), (-.12, degrees(368), 0.0)), ((degrees(170), degrees(-175), degrees(179)), (degrees(10), degrees(4), 0.0)),
                                ((.3, .2, .1), (.3, .2, .1)), ((.3, .2, .1), (.3 - 4 * math.pi, .2, .1 + 2 * math.pi))):
                found = nav.nearest_angles(angles, now, middle)
                for a, b in zip(sum(turn(angles, order), []), sum(turn(found, order), [])):
                    self.assertAlmostEqual(a, b, places=12)
                self.assertLessEqual(sum(abs(a - b) for a, b in zip(found, now)), sum(abs(a - b) for a, b in zip(angles, now)) + 1e-12)
        self.assertAlmostEqual(math.degrees(nav.nearest_angles((0.0, degrees(10), 0.0), (0.0, degrees(368), 0.0), 0)[1]), 370.0)
        self.assertEqual(nav.nearest_angles((.3, .2, .1), (.3, .2, .1), 0), [.3, .2, .1])


class Wiring(unittest.TestCase):
    def test_off_by_default_and_wired(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/preferences.py').read_text(encoding='utf-8')
        self.assertIn("'rt_camera_navigation': (False, bool)", source)
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        self.assertIn("checkable(menu,'Camera Navigation in RT and Draft')", panel)
        self.assertIn("moonray.preview.placeCamera", panel)
        self.assertIn("nav['drag'].to(nav['matrix'])", panel)
        self.assertIn("nav['drag'].end()", panel)
        commands = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_commands.py').read_text(encoding='utf-8')
        self.assertIn("lx.bless(PlaceCamera, 'moonray.preview.placeCamera')", commands)
        self.assertIn("lx.bless(MoveCamera, 'moonray.preview.moveCamera')", commands)
        step = commands[commands.index('class MoveCamera(PlaceCamera):'):commands.index("lx.bless(MoveCamera")]
        self.assertIn('fCMD_INTERNAL', step)
        self.assertNotIn('fCMD_UNDO', step)
        self.assertIn("self.dyna_Add('camera', lx.symbol.sTYPE_STRING)", commands)

    def test_the_preview_has_its_own_camera(self):
        # The camera list is the preview's own (host.through), not the scene's render camera; RT's camera watch and the
        # navigation follow it; the tumble turns about the selection.
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        self.assertIn("host.through(self._preview_camera())", panel)
        self.assertNotIn("lx.eval('moonray.camera %d'%index)", panel)
        self.assertIn("identity=self._preview_camera() or camera_choice.current(scene)", panel)
        self.assertIn("camera_navigation.selection_centre(scene)", panel)
        # The render camera in yellow, in the list and while it is the one shown (the user, 2026-12-17).
        self.assertIn("RENDER_CAMERA_YELLOW = '#f2d24b'", panel)
        self.assertIn("QtCore.Qt.ForegroundRole", panel)
        # Only the render camera's entry yellow in the open list (the user, 2026-12-18): the list's entries drawn as items
        # in their own colours, and the others in the application's text colour, not the box's palette(text), which the
        # yellow had become (pictured offscreen with Modo's Qt: every entry yellow before, the render camera's alone after).
        self.assertIn("self.camera.setItemDelegate(CameraEntries(self.camera))", panel)
        self.assertIn("class CameraEntries(QtWidgets.QStyledItemDelegate):", panel)
        self.assertNotIn("QComboBox QAbstractItemView{color:palette(text);}", panel)
        self.assertIn("plain=QtWidgets.QApplication.palette(self.camera.view()).color(QtGui.QPalette.Text).name()", panel)
        host = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py').read_text(encoding='utf-8')
        self.assertIn("keyed = preview_keyed(scene) or camera_sequence.keyed(", host)


class CameraListRoom(unittest.TestCase):
    """The camera list's entries have room around their words, and the list is as wide as its longest entry (the user,
    2026-12-18: the text looked flanked against the edges). Drawn as plain items (for their own colours) they started 4
    pixels from the list's edge in rows 20 pixels high; with CameraEntries, 11 to 12 pixels in and 28 high (pictured
    offscreen with Modo's Qt), the render camera's entry still yellow."""
    def test_the_entries_have_room_and_the_list_fits_them(self):
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        entries = panel[panel.index('class CameraEntries'):panel.index('# The preview windows open')]
        self.assertIn('ROOM_ACROSS, ROOM_DOWN = 10, 4', entries)
        self.assertIn('return QtCore.QSize(size.width() + 2 * self.ROOM_ACROSS, size.height() + 2 * self.ROOM_DOWN)', entries)
        self.assertIn('room = shown.rect.adjusted(self.ROOM_ACROSS, 0, -self.ROOM_ACROSS, 0)', entries)
        # The highlight across the whole row, the words alone drawn in from the edges.
        self.assertIn("words, shown.text = shown.text, ''", entries)
        self.assertIn('QtGui.QPalette.HighlightedText if chosen else QtGui.QPalette.Text', entries)
        self.assertIn('view.setMinimumWidth(view.sizeHintForColumn(0)+scroll+2*view.frameWidth())', panel)

    def test_the_box_is_as_wide_as_its_longest_entry_where_there_is_room(self):
        # Sized as Qt first saw it, before the scene's cameras were listed, it cut "dwPerspectiveCamera: Camera_Studio
        # Original" short at "Camera_Stu" (pictured in a test Modo on the user's scene); now 398 px for 362 px of words
        # in a 984 px window, offscreen with Modo's Qt, and as narrow as before where the window is.
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        box = panel[panel.index('class CameraList(QtWidgets.QComboBox):'):panel.index('# The preview windows open')]
        self.assertIn('self.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)', box)
        self.assertIn('return QtCore.QSize(size.width() + self.ROOM, size.height())', box)
        self.assertIn('return QtCore.QSize(min(size.width(), self.NARROWEST), size.height())', box)
        self.assertIn('        self.camera=CameraList()\n', panel)


class NavigationThroughAMoonRayCamera(unittest.TestCase):
    """Navigating through a MoonRay camera item chosen in the preview's camera list (a dwPerspectiveCamera) goes to Rhea
    as the camera's place alone, as through the render camera. Its record in the scene's entities moves with it, which
    was taken for a move of other MoonRay items: XPU2 rendered every step whole, each abandoning the one before, and no
    picture came until the release (the user, 2026-12-18: "Rhea cam nav is very sluggish"; on his scene, through
    tools/probe_gui_rhea_navigation.py: 0 pictures during a drag before, 31 in 4.7 s after, MoonLightIPR 33 in 4.4 s)."""
    def alone(self):
        import ast
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        tree = ast.parse(source)
        node = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == '_camera_record_alone')
        space = {}
        exec(compile(ast.Module(body=[node], type_ignores=[]), 'panel', 'exec'), space)
        return space['_camera_record_alone']

    def test_the_camera_items_own_record_alone_moved(self):
        alone = self.alone()
        light = {'identity': 'light1'}
        camera = {'identity': 'camera005', 'matrix': [0] * 16}
        kept = {'camera': {'identity': 'camera005'}, 'entities': [light, camera]}
        moved = {'camera': {'identity': 'camera005'}, 'entities': [light, dict(camera, matrix=[1] * 16)]}
        self.assertTrue(alone(moved, kept))
        # Another MoonRay item moved with it, or a list changed in length: not the camera alone.
        self.assertFalse(alone({'camera': {'identity': 'camera005'}, 'entities': [dict(light), dict(camera)]}, kept))
        self.assertFalse(alone({'camera': {'identity': 'camera005'}, 'entities': [light]}, kept))
        # Through the render camera (a Modo camera, no record of its own), any record changed is another item's.
        self.assertFalse(alone({'camera': {'identity': 'camera013'}, 'entities': [light, dict(camera)]}, kept))

    def test_the_step_is_the_cameras_place_alone(self):
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        self.assertIn("all(fast.get(part) is kept.get(part) or (part == 'entities' and _camera_record_alone(fast, kept))", panel)


class RheaStepsLight(unittest.TestCase):
    """A step of a drag XPU2 RT follows is a pass of a render: it no longer looks at the runtime's files and PATH's folders
    anew at every step (native._recent: some 70 looks at the disk a step, 24 ms on Modo's thread and seconds where the disk
    was busy), nor writes the session's important.txt and draft.txt unchanged (persistent._write_small: each swapped in
    while the session read it, up to 0.4 s a step). Profiled on the user's scene, 2026-12-18."""
    def test_what_the_disk_says_is_kept_a_few_seconds(self):
        import os
        import tempfile
        from moonray_modo import disk_work, native
        with tempfile.TemporaryDirectory() as folder:
            kept = os.path.join(folder, 'kept')
            os.mkdir(kept)
            path = os.pathsep.join([kept, os.path.join(folder, 'missing')])
            self.assertEqual(native.folders_only(path), kept)
            os.rmdir(kept)
            self.assertEqual(native.folders_only(path), kept)  # within RECENT_SECONDS: as found
            held = native.RECENT_SECONDS
            try:
                native.RECENT_SECONDS = 0.0
                self.assertEqual(native.folders_only(path), kept)  # looked at again on a thread, as it was until then
            finally:
                native.RECENT_SECONDS = held
            self.assertTrue(disk_work.settled())
            self.assertEqual(native.folders_only(path), '')
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/native.py').read_text(encoding='utf-8')
        self.assertIn("env['RDL2_DSO_PATH'] = _recent(('dsos', str(directory))", source)
        self.assertIn("return list(_recent(('display_filters', str(directory)),", source)
        # The checks of what a runtime can do go by its files as they stand; a pass takes what they found a few seconds ago (told).
        self.assertNotIn("_recent(('crypto_categories'", source)
        self.assertIn("said = _recent(('told', str(directory)), lambda: dict(", source)

    def test_the_sessions_small_files_are_written_when_they_change(self):
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/persistent.py').read_text(encoding='utf-8')
        self.assertIn("_write_small(root,'important.txt','1' if important else '0')", source)
        self.assertIn("if _WRITTEN.get(key) == text:", source)
        # A session started again in the same folder has none of them: written anew (test_disk_work).
        launch = source[source.index('    def _launch(self'):source.index('    def _dispatch')]
        self.assertLess(launch.index('path.unlink()'), launch.index('_none_written(self.root);self._view_written=None'))
        self.assertLess(launch.index('_none_written(self.root);self._view_written=None'), launch.index("say_choices(self.root,request.get('important'))"))
        self.assertLess(launch.index("say_choices(self.root,request.get('important'))"), launch.index('self.select_view(self.view)'))


class FitSelected(unittest.TestCase):
    """Shift+A with Camera Navigation in RT fits the preview's camera to the selection, as in a Modo viewport (the user,
    2026-12-18): its turn kept, moved so the selection's middle is straight ahead and a sphere about it fills the
    narrower of the picture's angles (camera_navigation.framed)."""
    def test_the_box_is_framed_ahead_with_the_turn_kept(self):
        turned = nav.tumbled([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 5, 2, 9, 1], 30.0, -15.0, 4.0)
        low, high = (-1.0, 0.0, -2.0), (3.0, 2.0, 0.0)
        fov = 2.0 * math.atan(0.024 / (2.0 * 0.05))
        matrix, distance = nav.framed(turned, low, high, fov, 1.5)
        self.assertEqual(matrix[:12], [float(v) for v in turned[:12]])
        centre = [1.0, 1.0, -1.0]
        ahead = [-v for v in nav._unit(turned[8:11])]
        for k in range(3):
            self.assertAlmostEqual(matrix[12 + k] + ahead[k] * distance, centre[k], places=9)
        # The sphere about the box just inside the vertical angle (the narrower here), with its margin.
        radius = 0.5 * math.sqrt(4 ** 2 + 2 ** 2 + 2 ** 2)
        self.assertAlmostEqual(radius / distance, math.sin(fov / 2) / 1.1, places=9)

    def test_a_tall_film_fits_by_its_width(self):
        fov = 2.0 * math.atan(0.036 / (2.0 * 0.05))
        _, wide = nav.framed([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], (-1, -1, -1), (1, 1, 1), fov, 1.5)
        _, tall = nav.framed([1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], (-1, -1, -1), (1, 1, 1), fov, 0.5)
        self.assertGreater(tall, wide)

    def test_the_selections_box_from_its_meshes_corners(self):
        from types import ModuleType, SimpleNamespace
        from unittest import mock
        host = ModuleType('moonray_modo.host')
        placed = {'m': [2, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 10, 0, 0, 1], 'l': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 7, 0, 1],
                  'c': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 99, 99, 99, 1]}
        host.world_matrix = lambda item: placed[item.id]
        mesh = SimpleNamespace(id='m', type='mesh', geometry=SimpleNamespace(boundingBox=((-1, -1, -1), (1, 1, 1))))
        locator = SimpleNamespace(id='l', type='locator')
        camera = SimpleNamespace(id='c', type='camera')
        with mock.patch.dict(sys.modules, {'moonray_modo.host': host}):
            box = nav.selection_bounds(SimpleNamespace(selected=[mesh, locator, camera]))
        self.assertEqual(box, ([0.0, -1.0, -1.0], [12.0, 7.0, 1.0]))  # the mesh from x 8 to 12, the locator at x 0, y 7
        with mock.patch.dict(sys.modules, {'moonray_modo.host': host}):
            self.assertIsNone(nav.selection_bounds(SimpleNamespace(selected=[camera])))

    def test_shift_a_in_the_picture(self):
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        self.assertIn("event.key()==QtCore.Qt.Key_A and event.modifiers()&QtCore.Qt.ShiftModifier", panel)
        self.assertIn("event.type() in (QtCore.QEvent.ShortcutOverride,QtCore.QEvent.KeyPress) and self._navigating()", panel)
        self.assertIn("if event.type()==QtCore.QEvent.KeyPress and not event.isAutoRepeat():self._fit_selected()", panel)
        self.assertIn("self.preview.setFocusPolicy(QtCore.Qt.ClickFocus)", panel)
        body = panel[panel.index('    def _fit_selected(self):'):panel.index('    def _navigation_send(self):')]
        self.assertIn("lx.eval('moonray.preview.placeCamera {%s} {%s}'%(' '.join('%.9g'%v for v in matrix),camera.id))", body)


class ClickSelect(unittest.TestCase):
    """With Camera Navigation in RT on, a left click in the picture selects the mesh under it (the user, 2026-12-18: "with
    camera nav in preview window activated, left-click becomes select mesh here"), as a click in Modo's 3D view does."""
    def test_a_click_selects_and_a_drag_does_not(self):
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        self.assertIn('self._click_select(event)', panel)
        # Only with navigation on, never with Alt (which navigates), and only a press and release close in time and place.
        self.assertIn("self._select_press=(time.monotonic(),event.pos(),mods) if self._navigating() and not mods&QtCore.Qt.AltModifier else None", panel)
        self.assertIn("(event.pos()-pressed[1]).manhattanLength()>self.ALT_CLICK_PIXELS:return", panel)
        # Shift adds, Ctrl takes out, a plain click selects it alone.
        self.assertIn("mode='add' if mods&QtCore.Qt.ShiftModifier else 'remove' if mods&QtCore.Qt.ControlModifier else 'set'", panel)
        self.assertIn("if not self.light_at(event.pos(),mode,clicked=True):self.mesh_at(event.pos(),mode,clicked=True)", panel)
        self.assertIn("lx.eval('select.item {%s} remove'%identity)", panel)
        self.assertIn("if mode!='add':lx.eval('select.drop item')", panel)
        # The press is not taken: the picture still pans when it is dragged.
        start = panel.index('def _click_select(self,event):')
        self.assertNotIn('return True', panel[start:panel.index('def ', start + 10)])


if __name__ == '__main__':
    unittest.main()
