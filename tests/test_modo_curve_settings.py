# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A mesh's curves follow Modo's own Curves settings on the Mesh item, MoonRay object overrides or not (the user,
2026-12-22: the MoonRay Object tab's Curves section removed, "it's redundant since we can just use modo's curves panel";
hair keeps its strands in the Hair section): Render Curves (off: none render), Curve Radius in meters or pixels, Radius
Gradient, Curve Start and End. A tester, 2026-12-21:
changing them changed nothing, and the curves rendered with Render Curves off, at 1 mm (tools/probe_cl_modo_curves.py
found the same in Modo: Modo's defaults are Render Curves off, 5 cm, meters).

Curve Start and End on a line polygon keep whole segments, as Modo does (2026-12-22: the curves rendered beside Modo's own
render, tools/probe_gui_curves_rendered.py, cut a zigzag elsewhere than Modo did); tests/fixtures/modo_curve_start_end.json
holds what Modo kept."""
import json
import math
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
import moonray_modo
from moonray_modo import extra_geometry, incremental

LINE = [(float(x), 0.0, 0.0) for x in range(5)]
IDENTITY = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def mesh(**channels):
    held = dict(curves=0, radius=.05, radUnit='meters', start=0.0, end=1.0)
    held.update(channels)
    return SimpleNamespace(id='wires', name='Wires', type='mesh', held=held)


def host(camera_matrix=IDENTITY, projection='persp'):
    """A stand-in for host: channels from the fake items, a camera at the origin looking down -Z."""
    fake = types.ModuleType('moonray_modo.host')
    camera = SimpleNamespace(id='cam', held=dict(projType=projection, apertureX=.036, apertureY=.024, focalLen=.036,
                                                 filmFit='horizontal', resOverride=0, focusDist=4.0))
    render = SimpleNamespace(id='render', held=dict(pAspect=1.0))
    fake.channel = lambda item, name, default=None: item.held.get(name, default)
    fake.rendered_camera = lambda scene: camera
    fake.picture_size = lambda scene, camera=None: (1000, 500)
    fake.world_matrix = lambda item: list(camera_matrix if item is camera else IDENTITY)
    fake.scene = SimpleNamespace(renderItem=render)
    return fake


def standing_in(case, fake_host, stored):
    """host and properties replaced for a test: in sys.modules, and on the package, where `from . import properties`
    finds a module already imported by another test."""
    properties = types.ModuleType('moonray_modo.properties')
    properties.read = lambda item: dict(stored)
    for held in (patch.dict(sys.modules, {'moonray_modo.host': fake_host, 'moonray_modo.properties': properties}),
                 patch.object(moonray_modo, 'host', fake_host, create=True),
                 patch.object(moonray_modo, 'properties', properties, create=True)):
        held.start()
        case.addCleanup(held.stop)


class ModoCurveSettings(unittest.TestCase):
    def setUp(self):
        self.host = host()
        standing_in(self, self.host, {})
        gradient = patch.object(extra_geometry, '_gradient', lambda item, name, neutral=1.0: None)
        gradient.start()
        self.addCleanup(gradient.stop)

    def test_render_curves_off_renders_none(self):
        self.assertIsNone(extra_geometry.curve_shape(mesh(curves=0), {}))

    def test_curve_radius_in_meters_is_the_tube(self):
        shape = extra_geometry.curve_shape(mesh(curves=1, radius=.02), {})
        self.assertEqual((shape['root'], shape['tip']), (.02, .02))
        self.assertTrue(shape['round'])
        self.assertNotIn('pixels', shape)
        self.assertNotIn('span', shape)

    def test_curve_radius_in_pixels_is_kept_for_the_camera(self):
        shape = extra_geometry.curve_shape(mesh(curves=1, radius=3.0, radUnit='pixels'), {})
        self.assertEqual(shape['pixels'], 3.0)
        self.assertEqual(shape['root'], .001)

    def test_start_and_end_are_kept(self):
        shape = extra_geometry.curve_shape(mesh(curves=1, start=.25, end=.75), {})
        self.assertEqual(shape['span'], (.25, .75))

    def test_a_pixel_is_as_wide_as_the_camera_sees_it_at_that_depth(self):
        footprint = extra_geometry.pixel_footprint(self.host.scene)
        # 36 mm of film, a 36 mm lens, 1000 pixels: at 10 m in front (-Z), a pixel spans 1 cm.
        self.assertAlmostEqual(footprint((0.0, 0.0, -10.0)), .01)
        self.assertAlmostEqual(footprint((3.0, 1.0, -20.0)), .02)

    def test_a_pixel_of_an_orthographic_camera_is_the_same_everywhere(self):
        self.host = host(projection='ortho')
        standing_in(self, self.host, {'ortho_width': 5.0})
        footprint = extra_geometry.pixel_footprint(self.host.scene)
        self.assertAlmostEqual(footprint((0.0, 0.0, -1.0)), .005)
        self.assertAlmostEqual(footprint((0.0, 0.0, -50.0)), .005)


class ObjectOverrides(unittest.TestCase):
    """Object overrides no longer have curves of their own: what an older scene saved there is passed over; hair keeps
    its strands."""
    OLD = dict(override=True, curves=True, curve_root_width=5.0, curve_tip_width=1.0, curve_envelope=2.0, curve_samples=3,
               curve_uv=False, curve_round=False, curve_basis=1)

    def setUp(self):
        gradient = patch.object(extra_geometry, '_gradient', lambda item, name, neutral=1.0: None)
        gradient.start()
        self.addCleanup(gradient.stop)

    def shape(self, stored, **channels):
        standing_in(self, host(), stored)
        return extra_geometry.curve_shape(mesh(**channels), {'curve_samples': 12})

    def test_modo_render_curves_decides_with_overrides(self):
        self.assertIsNone(self.shape(self.OLD, curves=0))
        shape = self.shape(self.OLD, curves=1, radius=.02)
        self.assertEqual((shape['root'], shape['tip'], shape['envelope'], shape['round'], shape['uv'], shape['basis'], shape['samples']),
                         (.02, .02, 1.0, True, True, 0, 12))
        self.assertNotIn('hair', shape)

    def test_hair_takes_its_strands(self):
        shape = self.shape(dict(self.OLD, hair=True, hair_count=40), curves=0)
        self.assertAlmostEqual(shape['root'], .0025)
        self.assertAlmostEqual(shape['tip'], .0005)
        self.assertEqual((shape['envelope'], shape['round'], shape['uv'], shape['basis'], shape['samples']), (2.0, False, False, 0, 12))
        self.assertEqual(shape['hair']['count'], 40)
        # Modo's Curve Start, End and Radius are the curves' own, not the hair's.
        self.assertNotIn('span', self.shape(dict(self.OLD, hair=True), curves=1, start=.5))

    def test_hair_without_overrides_is_not_grown(self):
        self.assertIsNone(self.shape(dict(self.OLD, override=False, hair=True), curves=0))


class Shapes(unittest.TestCase):
    def test_span_keeps_the_middle(self):
        kept = extra_geometry.span(LINE, .25, .75)
        self.assertEqual(kept[0], (1.0, 0.0, 0.0))
        self.assertEqual(kept[-1], (3.0, 0.0, 0.0))
        self.assertAlmostEqual(sum(math.dist(a, b) for a, b in zip(kept, kept[1:])), 2.0)

    def test_span_between_points(self):
        kept = extra_geometry.span(LINE, .1, .3)
        self.assertAlmostEqual(kept[0][0], .4)
        self.assertAlmostEqual(kept[-1][0], 1.2)

    def test_span_whole_and_nothing(self):
        self.assertIs(extra_geometry.span(LINE, 0.0, 1.0), LINE)
        self.assertIsNone(extra_geometry.span(LINE, .6, .4))

    def test_gradient_between_samples(self):
        samples = [1.0, 0.0, 1.0]
        self.assertAlmostEqual(extra_geometry.along_gradient(samples, .25), .5)
        self.assertAlmostEqual(extra_geometry.along_gradient(samples, 1.0), 1.0)
        self.assertAlmostEqual(extra_geometry.along_gradient(samples, -1.0), 1.0)

    def test_each_point_its_own_width(self):
        shape = dict(root=.001, tip=.001, envelope=1.0, uv=True, width_at=lambda point, along: .01 + point[0] + along)
        entry = extra_geometry.batches('wires', 'Wires', [(LINE, 'Default', None)], shape, '', IDENTITY)[0]
        self.assertEqual(len(entry['radii']), 5)
        self.assertAlmostEqual(entry['radii'][2], .01 + 2.0 + .5)
        self.assertAlmostEqual(entry['radius'], .01)


class LineStartEnd(unittest.TestCase):
    def test_as_modo_keeps_them(self):
        data = json.loads((Path(__file__).resolve().parent / 'fixtures/modo_curve_start_end.json').read_text())
        self.assertGreaterEqual(len(data['cases']), 60)
        for case in data['cases']:
            with self.subTest(case=case):
                strand = [(x, 0.0, 0.0) for x in case['line']]
                kept = extra_geometry.span(strand, case['start'], case['end'], line=True, polygons=case['polygons'])
                if case['kept'] is None:
                    self.assertIsNone(kept)
                    continue
                self.assertIsNotNone(kept)
                self.assertAlmostEqual(kept[0][0], case['kept'][0], places=3)
                self.assertAlmostEqual(kept[-1][0], case['kept'][1], places=3)

    def test_only_whole_segments(self):
        kept = extra_geometry.span(LINE, .1, .9, line=True)
        self.assertEqual(kept, [(1.0, 0.0, 0.0), (2.0, 0.0, 0.0), (3.0, 0.0, 0.0), (4.0, 0.0, 0.0)])
        self.assertEqual(extra_geometry.span(LINE, .1, .9, line=True, polygons=True)[-1], (3.0, 0.0, 0.0))

    def test_a_spline_is_still_cut_where_they_fall(self):
        kept = extra_geometry.span(LINE, .1, .9)
        self.assertAlmostEqual(kept[0][0], .4)
        self.assertAlmostEqual(kept[-1][0], 3.6)

    def test_the_reading_tells_lines_from_splines(self):
        source = (Path(extra_geometry.__file__)).read_text(encoding='utf-8')
        self.assertIn('lines_read={id(strand) for strand,_,_ in strands}', source)
        self.assertIn("line=id(strand) in lines_read,polygons=bool(shape.get('polygons'))", source)


class LiveEdits(unittest.TestCase):
    def test_a_camera_move_reads_pixel_wide_curves_again(self):
        fake = types.ModuleType('moonray_modo.host')
        fake.world_matrix = lambda item: ['moved']
        camera = SimpleNamespace(id='cam', type='camera')
        move = SimpleNamespace(id='move', type='translation', itemGraph=lambda _: SimpleNamespace(forward=lambda: [camera]))
        scene = SimpleNamespace(item=lambda identity: move if identity == 'move' else camera)
        with patch.dict(sys.modules, {'moonray_modo.host': fake}), patch.object(moonray_modo, 'host', fake, create=True):
            snapshot = {'camera': {'identity': 'cam'}, 'extra_geometry': [{'kind': 'curves'}]}
            self.assertEqual(incremental.camera_moves_only(scene, snapshot, {'move'}), ['moved'])
            snapshot['extra_geometry'][0]['screen_radius'] = True
            self.assertIsNone(incremental.camera_moves_only(scene, snapshot, {'move'}))

    def test_switching_render_curves_on_reads_the_scene_whole(self):
        on = SimpleNamespace(id='wires', type='mesh', channel=lambda name: SimpleNamespace(get=lambda: 1))
        scene = SimpleNamespace(item=lambda identity: on)
        with patch.object(incremental, 'touches_particles', lambda *a: False):
            self.assertIs(incremental.classify(scene, {'wires'}, {}), False)


if __name__ == '__main__':
    unittest.main()
