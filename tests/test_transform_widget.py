# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The transform widget's handles and pulls in the preview's picture (transform_widget.py), without Modo."""
import math
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import action_center as center  # noqa: E402
from moonray_modo import transform_widget as widget  # noqa: E402


def camera(yaw=0.0, pitch=0.0, distance=5.0, **more):
    """One that looks at the world's middle from a distance, turned by degrees."""
    a, b = math.radians(yaw), math.radians(pitch)
    back = [math.sin(a) * math.cos(b), math.sin(b), math.cos(a) * math.cos(b)]
    right = [math.cos(a), 0.0, -math.sin(a)]
    up = widget.cross(back, right)
    return dict({'matrix': [*right, 0, *up, 0, *back, 0, *(distance * c for c in back), 1], 'film_mm': 36.0, 'focal_mm': 50.0, 'film_offset': [0, 0], 'pixel_aspect': 1.0}, **more)


def frame(centre=(0, 0, 0), shown=(20, 10, 800, 600), axes=widget.AXES, **view):
    return widget.Frame(camera(**view), 800, 600, shown, centre, axes)


VIEWS = ({'yaw': 30, 'pitch': 25}, {'yaw': -120, 'pitch': 10, 'distance': 40.0}, {'yaw': 200, 'pitch': -35, 'distance': 0.6})


class TransformWidget(unittest.TestCase):
    def test_a_place_and_the_ray_through_it(self):
        for view in VIEWS + ({'yaw': 40, 'pitch': 20, 'projection': 'ortho', 'ortho_width': 4.0},):
            f = frame(centre=(0.1, -0.05, 0.02), **view)
            x, y = f.at((0.13, 0.04, -0.03))
            origin, way = f.ray(x, y)
            away = widget.add((0.13, 0.04, -0.03), origin, -1.0)
            off = widget.cross(widget.unit(way), away)
            self.assertLess(math.sqrt(widget.dot(off, off)), 1e-6)

    def test_as_large_at_any_distance(self):
        for view in VIEWS:
            f = frame(**view)
            self.assertAlmostEqual(math.dist(f.middle, f.at(widget.add(f.centre, f.right, f.length(widget.REACH)))), widget.REACH, delta=2.0)

    def test_behind_the_camera_there_is_none(self):
        self.assertEqual(widget.handles(frame(centre=(0, 0, 9.0)), (widget.MOVE,)), [])

    def test_what_each_tool_shows(self):
        f = frame(yaw=30, pitch=25)
        kinds = {tool: {(h.kind, h.axes, bool(h.square)) for h in widget.handles(f, shown)} for tool, shown in widget.TOOLS.items()}
        self.assertTrue({('move', (a,), False) for a in range(3)} <= kinds['TransformMove'])
        self.assertIn(('move', (), True), kinds['TransformMove'])
        self.assertEqual({k for k, _, _ in kinds['TransformRotate']}, {'rotate'})
        self.assertIn(('rotate', (), False), kinds['TransformRotate'])
        self.assertIn(('scale', (), True), kinds['TransformScale'])
        self.assertEqual({k for k, _, _ in kinds['Transform']}, {'move', 'rotate', 'scale'})

    def test_the_pointer_takes_hold_of_what_is_under_it(self):
        for view in VIEWS:
            for shown in widget.TOOLS.values():
                found = widget.handles(frame(**view), shown)
                for handle in found:
                    if handle.tip:
                        self.assertEqual(widget.hit(found, *handle.tip), handle)
                self.assertIsNone(widget.hit(found, 25, 15))

    def test_a_move_along_an_axis_stays_under_the_pointer(self):
        for view in VIEWS:
            f = frame(**view)
            for axis in range(3):
                handle = next((h for h in widget.handles(f, (widget.MOVE,)) if h.axes == (axis,)), None)
                if handle is None:
                    continue
                pull = widget.Pull(f, handle, *handle.tip)
                there = widget.add(f.centre, f.axes[axis], 2.5 * f.length(widget.REACH))
                change = pull.to(*f.at(there))
                self.assertEqual([round(abs(c), 9) > 0 for c in change.move], [k == axis for k in range(3)])
                self.assertAlmostEqual(change.move[axis], 1.5 * f.length(widget.REACH), delta=1e-3 * f.length(widget.REACH))

    def test_a_square_moves_in_its_plane_and_the_middle_across_the_view(self):
        f = frame(yaw=30, pitch=25)
        found = widget.handles(f, (widget.MOVE,))
        flat = next(h for h in found if h.axes == (2, 0))
        at = [sum(c[i] for c in flat.square) / 4.0 for i in range(2)]
        move = widget.Pull(f, flat, *at).to(at[0] + 40, at[1] - 25).move
        self.assertAlmostEqual(move[1], 0.0)
        self.assertGreater(abs(move[0]) + abs(move[2]), 0.01)
        free = next(h for h in found if h.axes == ())
        move = widget.Pull(f, free, *f.middle).to(f.middle[0] + 60, f.middle[1]).move
        self.assertAlmostEqual(widget.dot(move, f.right), f.length(60), delta=1e-4)
        self.assertAlmostEqual(widget.dot(move, f.back), 0.0)

    def test_a_turn_follows_the_ring_past_half_of_it(self):
        f = frame(yaw=30, pitch=50)
        ring = next(h for h in widget.handles(f, (widget.ROTATE,)) if h.axes == (1,))
        radius = f.length(widget.REACH)

        def on_ring(degrees):
            return f.at(widget.add(f.centre, widget.turned((radius, 0, 0), (0, 1, 0), degrees)))
        pull = widget.Pull(f, ring, *on_ring(0))
        for degrees in range(0, 271, 15):
            change = pull.to(*on_ring(degrees))
        self.assertAlmostEqual(change.turn, 270.0, places=3)
        self.assertEqual(change.axis, [0.0, 1.0, 0.0])
        self.assertAlmostEqual(pull.to(*on_ring(262), steps=True).turn, 255.0)

    def test_a_ring_seen_along_itself_turns_by_the_way_along_it(self):
        f = frame(yaw=0, pitch=0)
        ring = next(h for h in widget.handles(f, (widget.ROTATE,)) if h.axes == (1,))
        pull = widget.Pull(f, ring, *f.middle)
        self.assertFalse(pull.flat)
        there, back = pull.to(f.middle[0] + widget.REACH, f.middle[1]).turn, pull.to(f.middle[0] - widget.REACH, f.middle[1]).turn
        self.assertAlmostEqual(abs(there), math.degrees(1.0), places=3)
        self.assertAlmostEqual(there, -back)
        # As the front of the ring goes with the pointer.
        front = widget.turned((0, 0, 1), (0, 1, 0), there)
        self.assertGreater(widget.dot(front, f.right), 0)

    def test_a_scale(self):
        f = frame(yaw=30, pitch=25)
        found = widget.handles(f, (widget.SCALE,))
        cube = next(h for h in found if h.axes == (0,))
        change = widget.Pull(f, cube, *cube.tip).to(*f.at(widget.add(f.centre, f.axes[0], 2.0 * f.length(widget.REACH))))
        self.assertAlmostEqual(change.scale[0], 2.0, places=2)
        self.assertEqual(change.scale[1:], [1.0, 1.0])
        middle = next(h for h in found if not h.axes)
        change = widget.Pull(f, middle, *f.middle).to(f.middle[0] + 150, f.middle[1])
        self.assertEqual(len({round(v, 9) for v in change.scale}), 1)
        self.assertAlmostEqual(change.scale[0], math.e, places=6)

    def test_what_is_said_by_the_pointer(self):
        self.assertEqual(widget.Change(widget.MOVE, (0, 0, 0), move=(0.0123, 0, 0), which=(0,)).said(), 'X 12.3 mm')
        self.assertEqual(widget.Change(widget.MOVE, (0, 0, 0), move=(0, 1.5, 0), which=(1,)).said(), 'Y 1.500 m')
        self.assertEqual(widget.Change(widget.ROTATE, (0, 0, 0), turn=-32.54, which=(2,)).said(), 'Z -32.5°')
        self.assertEqual(widget.Change(widget.SCALE, (0, 0, 0), scale=(1.25, 1.25, 1.25), which=()).said(), '125.0 %')

    def test_the_turns_of_every_rotation_order(self):
        for order in ('xyz', 'xzy', 'yxz', 'yzx', 'zxy', 'zyx'):
            for angles in ((0.3, -0.8, 1.1), (2.0, 0.4, -2.5), (-0.2, 1.4, 3.0), (0.7, math.pi / 2 if order[1] == 'y' else 0.1, 0.0)):
                there = widget.matrix_of(angles, order)
                again = widget.matrix_of(widget.angles_of(there, order), order)
                self.assertLess(max(abs(a - b) for x, y in zip(there, again) for a, b in zip(x, y)), 1e-6, (order, angles))
        # 'zxy' turns about Z first: a way along X, a quarter about Z and then one about X, comes to look along Z.
        way = widget.through((1, 0, 0), widget.matrix_of((math.pi / 2, 0, math.pi / 2), 'zxy'))
        self.assertLess(math.dist(way, (0, 0, 1)), 1e-6)

    # An item under a parent, as Modo puts it together: scaled, turned about its pivot, put in its place, and the parent's on that.
    PARENT = [[1.5 * v for v in row] for row in widget.matrix_of((0.2, 0.9, -0.4), 'zxy')]

    def world_of(self, position, rotation, scale, order, pivot):
        own = [[scale[i] * v for v in row] for i, row in enumerate(widget.matrix_of(rotation, order))]
        linear = widget.times(own, self.PARENT)
        place = widget.add(widget.through(widget.add(position, pivot), self.PARENT), (0.3, -0.2, 0.7))  # (where the pivot stands)
        at = widget.add(place, widget.through(pivot, linear), -1.0)
        return [v for row, last in zip([*linear, at], (0, 0, 0, 1)) for v in [*row, last]], place

    def held(self, order='zxy', scale=(1.0, 1.0, 1.0)):
        self.start = dict(position=[0.4, 0.1, -0.6], rotation=[0.5, -0.3, 1.2], scale=list(scale), order=order, pivot=(0.05, 0.02, 0.04))
        world, place = self.world_of(**self.start)
        parent = [v for row, last in zip([*self.PARENT, (0.3, -0.2, 0.7)], (0, 0, 0, 1)) for v in [*row, last]]
        return widget.Held('a', self.start['position'], self.start['rotation'], order, scale, world, parent, place), world

    def after(self, change, taken='group', **how):
        held, world = self.held(**how)
        position, rotation, scale = held.values(change, taken)
        now = dict(self.start, **{k: v for k, v in (('position', position), ('rotation', rotation), ('scale', scale)) if v is not None})
        return world, self.world_of(**now)[0], (position, rotation, scale)

    def assertNear(self, a, b):
        self.assertLess(max(abs(x - y) for x, y in zip(a, b)), 1e-6)

    def test_an_item_moved_in_the_world_through_its_parent(self):
        before, now, (_, rotation, scale) = self.after(widget.Change(widget.MOVE, (0, 0, 0), move=(0.1, -0.4, 0.25)))
        self.assertNear(now[:12], before[:12])
        self.assertNear(now[12:15], widget.add(before[12:15], (0.1, -0.4, 0.25)))
        self.assertIsNone(rotation)  # (so that a move makes no key of a turn)
        self.assertIsNone(scale)

    def test_an_item_turned_about_the_widgets_centre_and_about_its_own_pivot(self):
        axis, centre = widget.unit((1, 2, -0.5)), (0.2, 0.3, -0.1)
        for order in ('xyz', 'zxy', 'yzx'):
            for scale in ((1.0, 1.0, 1.0), (0.5, 2.0, 1.2)):
                before, now, _ = self.after(widget.Change(widget.ROTATE, centre, axis=axis, turn=75.0), order=order, scale=scale)
                for k in range(3):
                    self.assertNear(now[4 * k:4 * k + 3], widget.turned(before[4 * k:4 * k + 3], axis, 75.0))
                self.assertNear(now[12:15], widget.add(centre, widget.turned(widget.add(before[12:15], centre, -1.0), axis, 75.0)))
        before, now, (position, _, _) = self.after(widget.Change(widget.ROTATE, centre, axis=axis, turn=75.0), 'own')
        self.assertIsNone(position)
        self.assertNear(now[0:3], widget.turned(before[0:3], axis, 75.0))

    def test_an_item_scaled_along_its_own_axes(self):
        held, _ = self.held()
        before, now, (position, rotation, scale) = self.after(widget.Change(widget.SCALE, held.place, scale=(2.0, 1.0, 1.0), axes=held.axes))
        self.assertNear(scale, (2.0, 1.0, 1.0))
        self.assertIsNone(rotation)
        self.assertIsNone(position)
        self.assertNear(now[0:3], [2.0 * v for v in before[0:3]])


class ActionCenters(unittest.TestCase):
    """Modo's action centers and axes, against what its own tools did with three items in its window (2026-12-30,
    tools/probe_gui_action_centers.py): A and B under a parent turned 30 degrees about Y, C under none."""
    PARENT = [0.8660254, 0, -0.5, 0, 0, 1, 0, 0, 0.5, 0, 0.8660254, 0, 0.3, 0.1, -0.2, 1]
    VIEW = widget.matrix_of((0.3, 0.4, 0.1), 'zxy')

    def items(self, which='ABC'):
        out = []
        for name, place, turn in (('A', (0.5, 0.2, 0.1), (40, 15, 0)), ('B', (-0.4, 0.6, 0.7), (0, 0, 25)), ('C', (0.9, -0.35, 0.25), (10, -50, 5))):
            if name not in which:
                continue
            parent = self.PARENT if name != 'C' else None
            above = widget.three(parent) if parent else [list(a) for a in widget.AXES]
            radians = [math.radians(v) for v in turn]
            at = widget.add(widget.through(place, above), parent[12:15] if parent else (0, 0, 0))
            world = [v for row, last in zip([*widget.times(widget.matrix_of(radians, 'zxy'), above), at], (0, 0, 0, 1)) for v in [*row, last]]
            out.append(widget.Held(name, place, radians, 'zxy', (1, 1, 1), world, parent))
        return out

    def stand(self, preset, which='ABC', plane=None):
        on = (lambda name: name == preset) if preset else (lambda name: False)
        return center.stand(center.active(on), self.items(which), self.VIEW, plane)

    def near(self, a, b, off=1e-4):
        self.assertLess(max(abs(x - y) for x, y in zip(a, b)), off, (a, b))

    def test_which_are_on(self):
        self.assertEqual(center.active(lambda name: name == 'actr.selectauto'), ('select', 'auto'))
        self.assertEqual(center.active(lambda name: name in ('center.select', 'axis.view')), ('select', 'view'))  # (each set by itself)
        self.assertEqual(center.active(lambda name: False), (None, None))

    def test_the_middle_of_several_is_their_mean(self):
        for preset in ('actr.auto', 'actr.select', 'actr.selectauto', 'actr.border', 'actr.screen'):
            self.near(self.stand(preset).centre, (0.6622, 0.2167, 0.1643))
            self.near(self.stand(preset, 'AC').centre, (0.8415, -0.0250, -0.0567))
            self.assertEqual(self.stand(preset).how, center.GROUP)
        self.assertEqual(self.stand('actr.origin').centre, [0, 0, 0])
        for preset in ('actr.pivot', 'actr.worldAxis'):  # the last one selected's
            self.near(self.stand(preset).centre, (0.9, -0.35, 0.25))
            self.near(self.stand(preset, 'AB').centre, (0.3036, 0.7, 0.6062))

    def test_the_ways_they_point(self):
        for preset in ('actr.auto', 'actr.selectauto', 'actr.origin', 'actr.worldAxis'):
            self.assertEqual(self.stand(preset).axes, [list(a) for a in widget.AXES])
        for got, measured in zip(self.stand('actr.select').axes, ((0.9914, 0.0675, -0.1125), (-0.0207, 0.9272, 0.3739), (0.1296, -0.3683, 0.9206))):
            self.near(got, measured)
        for got, measured in zip(self.stand('actr.select', 'AC').axes, ((0.9839, -0.1674, 0.0618), (0.1011, 0.8083, 0.5801), (-0.1471, -0.5645, 0.8122))):
            self.near(got, measured)
        one = self.items('A')[0]
        self.assertEqual(self.stand('actr.select', 'A').axes, one.axes)
        self.assertEqual(self.stand('actr.screen').axes, self.VIEW)
        self.near(self.stand('actr.pivot', 'AB').axes[0], (0.8660, 0, -0.5))  # its parent's

    def test_a_turned_work_plane(self):
        plane = center.plane_axes([math.radians(v) for v in (30, 20, 10)])
        for got, measured in zip(plane, ((0.8957, 0.3316, -0.2962), (-0.1504, 0.8529, 0.5000), (0.4184, -0.4033, 0.8138))):
            self.near(got, measured)
        for preset in ('actr.auto', 'actr.selectauto', 'actr.origin', 'actr.worldAxis', None):
            self.assertEqual(self.stand(preset, plane=plane).axes, plane)
        # With none set every item goes along it, not along its own parent's.
        stand = self.stand(None, plane=plane)
        change = widget.Change(widget.MOVE, stand.centre, move=plane[0], which=(0,), axes=plane)
        change.ground = stand.ground
        for one in self.items():
            position, _, _ = one.values(change, stand.how)
            self.near(widget.through(widget.add(position, one.position, -1.0), one.parent), plane[0])

    def test_each_by_its_own_channels_or_its_own_axes(self):
        for preset in (None, 'actr.parent', 'actr.pivotparent', 'actr.parentAxis'):
            stand = self.stand(preset)
            self.assertEqual(stand.how, center.EACH)
            # Moved along X: each along its parent's, as if its position's X were given more.
            change = widget.Change(widget.MOVE, stand.centre, move=stand.axes[0], which=(0,), axes=stand.axes)
            for one in self.items():
                self.near(widget.add(one.values(change, stand.how)[0], one.position, -1.0), (1, 0, 0), 1e-6)
            # Turned about X: its rotation's X, about the way that goes: the measured ones.
            change = widget.Change(widget.ROTATE, stand.centre, turn=30.0, which=(0,))
            for one, measured in zip(self.items(), ((0.7071, 0, -0.7071), (0.8660, 0, -0.5), (0.6428, 0, 0.7660))):
                position, rotation, _ = one.values(change, stand.how)
                self.assertIsNone(position)
                self.near(widget.add(rotation, one.rotation, -1.0), (math.radians(30), 0, 0), 1e-9)
                self.near(one.gimbal[0], measured)
                turned = widget.times(widget.matrix_of(rotation, 'zxy'), one.parent)
                for k in range(3):
                    self.near(turned[k], widget.turned(one.world[k], one.gimbal[0], 30.0), 1e-6)
        for preset in ('actr.local', 'actr.localAxis'):
            stand = self.stand(preset)
            self.assertEqual(stand.how, center.OWN)
            change = widget.Change(widget.MOVE, stand.centre, move=[2.0 * v for v in stand.axes[1]], which=(1,), axes=stand.axes)
            for one in self.items():
                self.near(widget.through(widget.add(one.values(change, stand.how)[0], one.position, -1.0), one.parent), [2.0 * v for v in one.axes[1]], 1e-6)

    def test_all_as_one_about_the_middle(self):
        stand = self.stand('actr.auto')
        change = widget.Change(widget.SCALE, stand.centre, scale=(2.0, 1.0, 1.0), which=(0,), axes=stand.axes)
        for one, measured in zip(self.items(), (0.783 - 0.6622, 0.3036 - 0.6622, 0.9 - 0.6622)):
            position, rotation, scale = one.values(change, stand.how)
            self.near(widget.through(widget.add(position, one.position, -1.0), one.parent), (measured, 0, 0), 2e-4)
            self.assertEqual((rotation, scale), (None, [2.0, 1.0, 1.0]))


class Steps(unittest.TestCase):
    """A pull's steps as commands: one Undo in all."""

    def test_what_the_commands_are_given(self):
        rows = [('mesh012', ([0.1, -2.5, 3e-7], None, [1.0, 1.0, 2.0])), ('light~3', (None, [0.5, 0.25, -1.0], None))]
        self.assertEqual(widget.read(widget.written(rows)), rows)
        for bad in ('mesh012;p:1,2', 'mesh012;p:1,2,nan', 'mesh012;r:1,2,1e40'):
            self.assertRaises(ValueError, widget.read, bad)

    def test_put_back_and_placed_once(self):
        start, steps = [('a', ([0.0, 0.0, 0.0], None, None))], [[('a', ([float(k), 0.0, 0.0], None, None))] for k in (1, 2, 3)]
        ran = []
        drag = widget.Drag(ran.append, start)
        for step in steps:
            drag.to(step)
        drag.end()
        self.assertEqual([line.split(' ')[0] for line in ran], ['!moonray.preview.moveItems'] * 4 + ['!moonray.preview.placeItems'])
        self.assertEqual([line.split(' ')[1].strip('{}') for line in ran[3:]], [widget.written(start), widget.written(steps[-1])])
        # Esc puts all back and leaves no undo; what makes a key is done first, with an undo of its own.
        ran = []
        drag = widget.Drag(ran.append, start, makes=True)
        drag.to(steps[0])
        drag.end(kept=False)
        self.assertEqual([line.split(' ')[0] for line in ran], ['!moonray.preview.placeItems'] + ['!moonray.preview.moveItems'] * 2)
        ran = []
        widget.Drag(ran.append, start).end()  # (a click that moved nothing)
        self.assertEqual(ran, [])

    def test_the_commands_are_there(self):
        commands = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_commands.py').read_text(encoding='utf-8')
        self.assertIn("lx.bless(PlaceItems, 'moonray.preview.placeItems')", commands)
        self.assertIn("lx.bless(MoveItems, 'moonray.preview.moveItems')", commands)

    def test_the_window_has_them(self):
        """On by default, apart from Camera Navigation, which is not; and the picture takes the keyboard for the tools' keys."""
        package = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
        self.assertIn("'transform_handles': (True, bool)", (package / 'preferences.py').read_text(encoding='utf-8'))
        panel = (package / 'panel.py').read_text(encoding='utf-8')
        self.assertIn("checkable(menu,'Transform Handles in RT and Draft')", panel)
        self.assertIn('self.transform_tool.wanted()', panel[panel.index('QtCore.QEvent.Enter'):][:400])
        # (Before Camera Navigation and the click that selects: a pull at a handle is neither.)
        events = panel[panel.index('    def eventFilter(self,watched,event):'):]
        self.assertLess(events.index('self.transform_tool.event_of(event)'), events.index('self._navigation_event(event)'))
        self.assertLess(events.index('self.transform_tool.event_of(event)'), events.index('self._click_select(event)'))
        self.assertIn('self.transform.paint(painter)', (package / 'viewer.py').read_text(encoding='utf-8'))

    def test_modo_is_asked_once_while_a_button_is_down(self):
        """Which tool is on, what it moves, the action center and the work plane: forty questions ten times a second, while a joint was pulled in Modo's own
        view (2027-01-01)."""
        import ast
        from types import SimpleNamespace
        tree = ast.parse((ROOT / 'kit/MoonRayForModo/python/moonray_modo/transform_tool.py').read_text(encoding='utf-8'))
        asked = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == '_asked')
        said, state = [], {'down': False, 'tool': 'TransformRotate', 'items': ['joint']}
        names = dict(interaction=SimpleNamespace(dragging=lambda: state['down']), active_tool=lambda: said.append('tool') or state['tool'], items_selected=lambda: said.append('items') or state['items'],
                     action_center=SimpleNamespace(active=lambda on: said.append('center') or ('pivot', 'parent')), on=None, work_plane=lambda: said.append('plane'))
        exec(compile(ast.Module(body=[asked], type_ignores=[]), 'transform_tool.py', 'exec'), names)
        tool = SimpleNamespace(kept=None)
        look = lambda: names['_asked'](tool)
        whole = ('TransformRotate', ['joint'], ('pivot', 'parent'), None)
        self.assertEqual([look(), look(), len(said)], [whole, whole, 8])
        # Pressed: asked anew, as what is selected may be another by it, and then no more.
        said.clear()
        state['down'], state['items'] = True, ['jaw']
        self.assertEqual([look()[1] for _ in range(9)], [['jaw']] * 9)
        self.assertEqual(said, ['tool', 'items', 'center', 'plane'])
        state['down'], state['tool'] = False, None
        self.assertEqual(look(), (None, None, None, None))
        self.assertIsNone(tool.kept)

    def test_the_preview_waits_from_the_press_on(self):
        """The first step of a drag does not wait for samples the graphics card has in hand: they are held as the button goes down,
        and go on where it was let go with nothing moved."""
        package = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
        panel, tool = ((package / name).read_text(encoding='utf-8') for name in ('panel.py', 'transform_tool.py'))
        navigation = panel[panel.index('    def _navigation_event(self,event):'):panel.index('    def _fit_selected(self):')]
        self.assertLess(navigation.index('self._pull_begins(True)'), navigation.index('self._pull_begins(False)'))
        take, end = tool[tool.index('    def _take('):tool.index('    def _to(')], tool[tool.index('    def _end('):tool.index('    # Its picture')]
        self.assertIn('self.panel._pull_begins(True)', take)
        self.assertLess(end.index('self.panel._pull_begins(False)'), end.index('drag.end(kept)'))


if __name__ == '__main__':
    unittest.main()
