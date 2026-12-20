# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""dwIridescentCloud (the user, 2026-12-16: iridescent clouds from the Mie table, a VDB cloud, droplets by depth into
it): the kit's item as the RainVolume it renders as (entities.cloud_as_rain), its depth block's frame (cloud_to_unit),
its VDB written in place of a curtain (emit_geometry), and MoonLightIPR's fog of it (moonlightipr_volumes.clouds)
packed in form 'm'. The droplets' sizes themselves are each engine's (rainbow/cloud_depth.h)."""
import pathlib
import struct
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import entities, vdb_preview  # noqa: E402

IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
# A depth block's rows (unit cube to the grid's space): 4 x 2 x 6 units, from (-2, -1, -3).
ROWS = (4, 0, 0, 0, 0, 2, 0, 0, 0, 0, 6, 0, -2, -1, -3, 1)


def cloud(matrix=IDENTITY, **parameters):
    return {'class': 'IridescentCloudVolume', 'identity': 'veil', 'name': 'Veil', 'matrix': list(matrix), 'attributes': {},
            'parameters': dict({'model': 'C:\\clouds\\veil.vdb', 'density_grid': 'density', 'edge_droplet_size': 3.0,
                                'core_droplet_size': 12.0, 'core_droplet_depth': 40.0, 'droplet_spread': 0.05,
                                'visibility': 2000.0}, **parameters)}


def transform(rows12, p):
    return [rows12[4 * i] * p[0] + rows12[4 * i + 1] * p[1] + rows12[4 * i + 2] * p[2] + rows12[4 * i + 3] for i in range(3)]


class AsRain(unittest.TestCase):
    def made(self, **kw):
        with mock.patch.object(vdb_preview, 'depth_block', lambda path, grid, scale: ('C:/cache/veil.depth.mlv', ROWS)):
            return entities.fog_as_rain(cloud(**kw))

    def test_the_rain_volume_it_renders_as(self):
        held = self.made()
        p = held['parameters']
        self.assertEqual(held['class'], 'RainVolume')
        self.assertEqual((p['rain_rate'], p['density']), (0.0, 1.0))
        self.assertAlmostEqual(p['edge_drop_radius'], 0.003)   # micrometres to millimetres
        self.assertAlmostEqual(p['core_drop_radius'], 0.012)
        self.assertAlmostEqual(p['drop_radius'], 0.012)        # the core's: the rain's own phase, the sizes' last
        self.assertAlmostEqual(p['extinction'], 3.912 / 2000.0)
        self.assertEqual((p['core_depth'], p['drop_spread']), (40.0, 0.05))
        self.assertEqual(p['cloud_depth_file'], 'C:/cache/veil.depth.mlv')
        for own in ('model', 'density_grid', 'edge_droplet_size', 'core_droplet_size', 'core_droplet_depth', 'visibility'):
            self.assertNotIn(own, p)
        self.assertEqual(held['cloud']['model'], 'C:/clouds/veil.vdb')
        self.assertEqual(held['cloud']['density_grid'], 'density')

    def test_sizes_held_to_cloud_droplets(self):
        p = self.made(edge_droplet_size=0.1, core_droplet_size=90.0)['parameters']
        self.assertAlmostEqual(p['edge_drop_radius'], 0.001)
        self.assertAlmostEqual(p['core_drop_radius'], 0.025)

    def test_the_frame_takes_the_world_into_the_blocks_unit_cube(self):
        # The item scaled by 100 and moved: a point of the grid's space at the block's far corner is (1, 1, 1).
        matrix = [100, 0, 0, 0, 0, 100, 0, 0, 0, 0, 100, 0, 50, 60, 70, 1]
        to_unit = self.made(matrix=matrix)['cloud']['to_unit']
        for unit in ((0, 0, 0), (1, 1, 1), (0.5, 0.25, 0.75)):
            grid = [ROWS[12 + k] + sum(unit[i] * ROWS[4 * i + k] for i in range(3)) for k in range(3)]
            world = [matrix[12 + k] + sum(grid[i] * matrix[4 * i + k] for i in range(3)) for k in range(3)]
            for got, want in zip(transform(to_unit, world), unit):
                self.assertAlmostEqual(got, want, places=9)

    def test_without_a_depth_block_no_depth_file(self):
        with mock.patch.object(vdb_preview, 'depth_block', lambda path, grid, scale: None):
            held = entities.fog_as_rain(cloud())
        self.assertNotIn('cloud_depth_file', held['parameters'])
        self.assertNotIn('to_unit', held['cloud'])

    def test_named_and_listed_as_atmospherics(self):
        self.assertEqual(entities.display('IridescentCloudVolume'), 'dwIridescentCloud')
        for key in ('edge_drop_radius', 'core_drop_radius', 'cloud_depth_file', 'core_depth'):
            self.assertIn(key, entities.UNSHOWN)  # the rain volume's, which the cloud sets
        attributes = entities.catalog()['IridescentCloudVolume']['attributes']
        self.assertTrue(attributes['model'].get('filename'))
        for key in ('core_droplet_depth', 'edge_droplet_size', 'core_droplet_size', 'modo_sun'):
            self.assertIn(key, attributes)
        sys.path.insert(0, str(ROOT / 'tools'))
        forms = (ROOT / 'kit/MoonRayForModo/entities.cfg').read_text(encoding='utf-8')
        self.assertIn('moonray.entity.add IridescentCloudVolume', forms)


class Written(unittest.TestCase):
    def test_its_vdb_in_place_of_a_curtain(self):
        with mock.patch.object(vdb_preview, 'depth_block', lambda path, grid, scale: ('C:/cache/veil.depth.mlv', ROWS)):
            held = entities.fog_as_rain(cloud())
        self.assertNotIn(held, entities.rain_curtains([held]))
        lines = []
        with mock.patch.object(entities, 'checked', lambda scene: [held]), \
                mock.patch.object(entities, 'rain_overlay', lambda e, lights: {'curtain_to_local': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0],
                                                                                'curtain_half': [1, 1, 1], 'sun_direction': [0, 1, 0],
                                                                                'sun_irradiance': [0, 0, 0]}), \
                mock.patch.object(entities, 'rainbow_table', lambda: 'C:/kit/rainbow_phase.bin'):
            entities.emit_geometry({'entities': [held], 'lights': []}, {}, lines)
        text = '\n'.join(lines)
        self.assertIn('VdbGeometry("/modo/entity/veil/cloud")', text)
        self.assertIn('["model"] = "C:/clouds/veil.vdb"', text)
        self.assertNotIn('/curtain', text)
        self.assertIn('["edge_drop_radius"]', text)
        self.assertIn('["cloud_depth_file"] = "C:/cache/veil.depth.mlv"', text)
        # Its frame is the depth block's, not the curtain's.
        self.assertIn('["curtain_to_local"] = {%s}' % ', '.join('%r' % float(v) for v in held['cloud']['to_unit']), text)


class MoonLightIPR(unittest.TestCase):
    def test_a_fog_on_its_grid_with_the_cloud(self):
        from moonray_modo import moonlightipr_volumes, native
        with mock.patch.object(vdb_preview, 'depth_block', lambda path, grid, scale: ('C:/cache/veil.depth.mlv', ROWS)):
            held = entities.fog_as_rain(cloud())
        unit = [2, 0, 0, 0, 0, 2, 0, 0, 0, 0, 2, 0, -1, -1, -1, 1]
        with mock.patch.object(moonlightipr_volumes, 'dense', lambda path, grid, runtime, colours=False: ('C:/cache/veil.mlv', unit)), \
                mock.patch.object(native, 'rainbow', lambda: True):
            made = moonlightipr_volumes.clouds({'entities': [held]}, None, [])
        self.assertEqual(len(made), 1)
        mesh, tag, material = made[0]
        fog = material['_volume']
        self.assertEqual(fog['grid'], 'C:/cache/veil.mlv')
        self.assertAlmostEqual(fog['extinction'][0], 3.912 / 2000.0)
        self.assertEqual(fog['rain']['cloud']['depth'], 'C:/cache/veil.depth.mlv')
        self.assertAlmostEqual(fog['rain']['cloud']['edge'], 0.003)
        self.assertEqual(fog['rain']['cloud']['core_depth'], 40.0)
        self.assertEqual(fog['rain']['cloud']['rows'], held['cloud']['to_unit'])

    def test_the_packer_hands_the_items_on(self):
        # The packer made the items into what is drawn and let their list go before the fogs: a cloud's was never made.
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/moonlightipr_scene.py').read_text(encoding='utf-8')
        self.assertIn('fogs = vdb_fogs(dict(scene, entities=listed), runtime, warnings)', source)

    def test_form_m_carries_the_cloud(self):
        loader = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
        self.assertIn('material.volumeRainEdgeRadius = in.value<float>();', loader)
        self.assertIn('if (mark != 0x6e534c4d)', loader)
        writer = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/moonlightipr_materials.py').read_text(encoding='utf-8')
        self.assertIn("struct.pack('<fi12ff'", writer)


class DepthBlock(unittest.TestCase):
    def test_a_ball_is_deepest_in_its_middle(self):
        # A coarse copy written as modo_vdb_grid writes it (_made stood in for): a ball of density, 12 cells across a
        # 12-unit cube, scaled by 10 into the scene.
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        n = 12
        values = []
        for z in range(n):
            for y in range(n):
                for x in range(n):
                    r = ((x + .5 - n / 2) ** 2 + (y + .5 - n / 2) ** 2 + (z + .5 - n / 2) ** 2) ** .5
                    values.append(1.0 if r < 5 else 0.0)
        rows = (12, 0, 0, 0, 0, 12, 0, 0, 0, 0, 12, 0, -6, -6, -6, 1)
        source = pathlib.Path(folder.name) / 'ball.mlv'
        source.write_bytes(b'MLV1' + struct.pack('<3I', n, n, n) + struct.pack('<f', 1.0) + struct.pack('<16f', *rows)
                           + struct.pack('<%df' % len(values), *values))
        with mock.patch.object(vdb_preview, '_made', lambda path, grid: ('ball', source)):
            held = vdb_preview.depth_block('ball.vdb', 'density', (10, 10, 10))
        data = pathlib.Path(held[0]).read_bytes()
        depth = struct.unpack('<%df' % (n ** 3), data[84:])
        middle = depth[(n // 2 * n + n // 2) * n + n // 2]
        corner = depth[0]
        self.assertEqual(corner, 0.0)
        # About the ball's radius in (5 cells of 10 units each), less the blur's softening of its edge.
        self.assertGreater(middle, 25.0)
        self.assertLess(middle, 60.0)
        self.assertEqual(held[1], rows)

    def test_a_rim_block_is_the_baked_distance_at_the_items_scale(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        values = [0.0, 100.0, 250.0, 0.0, 50.0, 400.0, 10.0, 0.0]
        rows = (2, 0, 0, 0, 0, 2, 0, 0, 0, 0, 2, 0, -1, -1, -1, 1)
        source = pathlib.Path(folder.name) / 'rim.mlv'
        source.write_bytes(b'MLV1' + struct.pack('<3I', 2, 2, 2) + struct.pack('<f', 400.0) + struct.pack('<16f', *rows)
                           + struct.pack('<8f', *values))
        asked = []
        def made(path, grid, cells=40):
            asked.append(cells)
            return ('rim-%s-%d' % (grid, cells), source)
        with mock.patch.object(vdb_preview, '_made', made):
            held = vdb_preview.rim_block('cap.vdb', 'rim_depth', (2, 2, 5))
            # Made once: asked again, the same file.
            self.assertEqual(vdb_preview.rim_block('cap.vdb', 'rim_depth', (2, 2, 5))[0], held[0])
        data = pathlib.Path(held[0]).read_bytes()
        self.assertEqual(struct.unpack('<8f', data[84:]), tuple(v * 3.0 for v in values))
        self.assertEqual(struct.unpack('<f', data[16:20])[0], 1200.0)
        self.assertEqual(held[1], rows)
        # Read finer than the viewport's copies: between coarse cells the bends drew lines across the colours.
        self.assertEqual(asked[0], vdb_preview.RIM_CELLS)
        self.assertGreaterEqual(vdb_preview.RIM_CELLS, 100)
        with mock.patch.object(vdb_preview, '_made', lambda path, grid, cells=40: None):
            self.assertIsNone(vdb_preview.rim_block('own.vdb', 'rim_depth'))


class BuiltInPatches(unittest.TestCase):
    """Shape: Built-in Patches (the user, 2026-12-18, "baked"): thin, broken patches of cloud the kit makes into a VDB in
    its cache (cloud_patches, modo_vdb_grid --patches), rendered from that file as from one's own, by every engine. No
    engine's GPU programs change. Rendered by MoonRay through Package for Render on a scene the kit read
    (tools/probe_cl_cloud_patches.py): the patches, coloured at their edges near the sun."""
    def test_its_controls_and_their_defaults(self):
        attributes = entities.catalog()['IridescentCloudVolume']['attributes']
        self.assertEqual(attributes['shape']['default'], 0)  # saved scenes' clouds keep their VDB
        self.assertEqual(attributes['shape']['enum'], {'VDB file': 0, 'built-in patches': 1, 'built-in pileus': 2})
        self.assertEqual(list(attributes)[0], 'shape')
        defaults = {key: attributes[key]['default'] for key in ('patch_width', 'patch_thickness', 'patch_size', 'coverage', 'softness',
                                                                 'stretch', 'seed', 'patch_detail')}
        self.assertEqual(defaults, {'patch_width': 1000.0, 'patch_thickness': 80.0, 'patch_size': 150.0, 'coverage': 0.5,
                                    'softness': 0.5, 'stretch': 1.5, 'seed': 1, 'patch_detail': 256})
        form = (ROOT / 'kit/MoonRayForModo/entities.cfg').read_text(encoding='utf-8')
        for key in ('coverage', 'patch_size', 'patch_detail'):
            self.assertIn('IridescentCloudVolume$mr_' + key, form)
        # Shape, a choice, through its choice command.
        self.assertRegex(form, r'cmd moonray\.entity\.choice\d+_\d+ \?">\s*<atom type="Label">shape</atom>')

    def test_the_cloud_renders_from_the_baked_file(self):
        from moonray_modo import cloud_patches
        asked = {}
        def baked(get, kind='patches'):
            asked.update({key: get(key) for key in cloud_patches.SETTINGS}, kind=kind)
            return pathlib.Path('C:/cache/CloudPatches/made.vdb')
        with mock.patch.object(cloud_patches, 'baked', baked), \
                mock.patch.object(vdb_preview, 'depth_block', lambda path, grid, scale: ('C:/cache/made.depth.mlv', ROWS)):
            held = entities.fog_as_rain(cloud(shape=1, coverage=0.7, seed=4))
        self.assertEqual(held['cloud']['model'], 'C:/cache/CloudPatches/made.vdb')
        self.assertEqual(held['cloud']['density_grid'], 'density')
        self.assertEqual((asked['coverage'], asked['seed'], asked['patch_size'], asked['kind']), (0.7, 4, 150.0, 'patches'))
        # Built-in Pileus: the cap made the same way, its own kind; its droplets' depth in from its edge along the cap
        # (its rim grid; the user, 2026-12-18: its colours should flood the cloud, not ring the sun).
        rims = []
        def rim(path, grid, scale):
            rims.append((path, grid))
            return ('C:/cache/rim.depth.mlv', ROWS)
        with mock.patch.object(cloud_patches, 'baked', baked), mock.patch.object(vdb_preview, 'rim_block', rim), \
                mock.patch.object(vdb_preview, 'depth_block', lambda path, grid, scale: self.fail('through the sheet')):
            capped = entities.fog_as_rain(cloud(shape=2))
        self.assertEqual(capped['cloud']['model'], 'C:/cache/CloudPatches/made.vdb')
        self.assertEqual(asked['kind'], 'pileus')
        self.assertEqual(rims, [('C:/cache/CloudPatches/made.vdb', 'rim_depth')])
        self.assertEqual(capped['parameters']['cloud_depth_file'], 'C:/cache/rim.depth.mlv')
        # A file baked before the rim grid (or none in it): the depth through the cloud, as before.
        with mock.patch.object(cloud_patches, 'baked', baked), mock.patch.object(vdb_preview, 'rim_block', lambda *a: None), \
                mock.patch.object(vdb_preview, 'depth_block', lambda path, grid, scale: ('C:/cache/through.depth.mlv', ROWS)):
            self.assertEqual(entities.fog_as_rain(cloud(shape=2))['parameters']['cloud_depth_file'], 'C:/cache/through.depth.mlv')
        # Patches keep the depth through the cloud.
        with mock.patch.object(cloud_patches, 'baked', baked), \
                mock.patch.object(vdb_preview, 'rim_block', lambda *a: self.fail('patches have no rim grid')), \
                mock.patch.object(vdb_preview, 'depth_block', lambda path, grid, scale: None):
            entities.fog_as_rain(cloud(shape=1))
        for own in ('shape',) + cloud_patches.SETTINGS:
            self.assertNotIn(own, held['parameters'])
        # Shape at VDB File: one's own file, as before.
        with mock.patch.object(vdb_preview, 'depth_block', lambda path, grid, scale: None), \
                mock.patch.object(vdb_preview, 'rim_block', lambda *a: self.fail('one\'s own file has no rim grid')):
            self.assertEqual(entities.fog_as_rain(cloud(shape=0))['cloud']['model'], 'C:/clouds/veil.vdb')

    def test_settings_name_their_file(self):
        from moonray_modo import cloud_patches
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch('moonray_modo.moonlightipr_materials.cache_folder', lambda: pathlib.Path(folder)):
            first = cloud_patches.target({'coverage': 0.5})
            self.assertEqual(first, cloud_patches.target({'coverage': 0.5, 'seed': 1}))  # the default seed
            self.assertNotEqual(first, cloud_patches.target({'coverage': 0.6}))
            self.assertEqual(first.parent.name, 'CloudPatches')
            self.assertNotEqual(first, cloud_patches.target({'coverage': 0.5}, 'pileus'))
        held = cloud_patches.settings({'coverage': 3, 'patch_detail': 5, 'stretch': 'x'})
        self.assertEqual((held['coverage'], held['patch_detail'], held['stretch']), (1.0, 64, 1.5))

    def test_choosing_a_vdb_file_shows_it(self):
        # The user, 2026-12-19: "i set shape to vdb and it doesn't render": the cloud, made as built-in patches at
        # scale 1, was its VDB's 5 units, 5 m of cloud 3 km away. Choosing the file (either picker) sets Shape to VDB
        # File and sizes the cloud to about a kilometre, unless sized by hand.
        source = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_entities.py').read_text(encoding='utf-8')
        self.assertEqual(source.count("if name=='IridescentCloudVolume' and channel==entities.CHANNEL_PREFIX+'model':"), 2)
        helper = source[source.index('    def cloud_file(item,path):'):source.index('    def load_vdb(item,path):')]
        self.assertIn("item.channel(prefix+'shape').set(0)", helper)
        self.assertIn('return 1000.0/max(found)', helper)
        self.assertIn('locator.scale.set((wanted,)*3)', helper)

    def test_a_new_cloud_starts_with_patches_and_the_viewport_draws_them(self):
        source = (ROOT / 'kit/MoonRayForModo/lxserv/moonray_entities.py').read_text(encoding='utf-8')
        self.assertIn("item.channel(entities.CHANNEL_PREFIX+'shape').set(1)", source)
        self.assertNotIn("if name=='IridescentCloudVolume':\n                    path=ask_vdb()", source)
        self.assertIn("made=cloud_patches.ready(values,cloud_patches.KINDS[channel('shape','i')])", source)

    @unittest.skipUnless((ROOT / 'build/native-avx/bin/modo_vdb_grid.exe').is_file(), 'modo_vdb_grid not built here')
    def test_the_generator_covers_what_is_asked_and_repeats_itself(self):
        import os
        import subprocess
        tool = ROOT / 'build/native-avx/bin/modo_vdb_grid.exe'
        env = dict(os.environ, PATH=str(ROOT / 'toolchain/msys64/ucrt64/bin') + os.pathsep + os.environ.get('PATH', ''))
        def bake(folder, name, coverage, seed):
            vdb, block = pathlib.Path(folder) / (name + '.vdb'), pathlib.Path(folder) / (name + '.mlv')
            for command in ([str(tool), '--patches', str(vdb), '1000', '80', '150', str(coverage), '0.5', '1.5', str(seed), '96'],
                            [str(tool), str(vdb), 'density', '96', str(block)]):
                done = subprocess.run(command, env=env, capture_output=True)
                if done.returncode:
                    self.skipTest('modo_vdb_grid does not run here: %r' % done.stdout[-300:])
            return block.read_bytes()
        def covered(block):
            nx, ny, nz = struct.unpack_from('<3i', block, 4)
            values = struct.unpack_from('<%df' % (nx * ny * nz), block, 84)
            column = [sum(values[z * nx * ny + i] for z in range(nz)) for i in range(nx * ny)]
            return sum(1 for v in column if v > 0.02 * max(column)) / float(96 * 96)
        with tempfile.TemporaryDirectory() as folder:
            once, again = bake(folder, 'a', 0.5, 7), bake(folder, 'b', 0.5, 7)
            self.assertEqual(once, again)
            self.assertNotEqual(once, bake(folder, 'c', 0.5, 8))
            self.assertAlmostEqual(covered(once), 0.5, delta=0.15)
            self.assertLess(covered(bake(folder, 'd', 0.2, 7)), covered(once))
            # The pileus: a cap, the same for the same settings, reaching further down with more coverage.
            def cap(name, coverage):
                vdb, block = pathlib.Path(folder) / (name + '.vdb'), pathlib.Path(folder) / (name + '.mlv')
                for command in ([str(tool), '--pileus', str(vdb), '1000', '60', '150', str(coverage), '0.5', '1.5', '3', '96'],
                                [str(tool), str(vdb), 'density', '96', str(block)]):
                    self.assertEqual(subprocess.run(command, env=env, capture_output=True).returncode, 0)
                return block.read_bytes()
            low, again_low, deep = cap('p', 0.3), cap('q', 0.3), cap('r', 0.9)
            self.assertEqual(low, again_low)
            self.assertGreater(struct.unpack_from('<3i', deep, 4)[1], struct.unpack_from('<3i', low, 4)[1])
            # Its rim grid: how far in from the edge, along the cap, in metres: about nothing at the edge, the most at
            # the crown, near the arc from crown to edge (its reach, 25 + 75 x coverage degrees, of a dome some 500 m
            # about).
            vdb, block = pathlib.Path(folder) / 'r.vdb', pathlib.Path(folder) / 'r-rim.mlv'
            self.assertEqual(subprocess.run([str(tool), str(vdb), 'rim_depth', '40', str(block)], env=env, capture_output=True).returncode, 0)
            data = block.read_bytes()
            nx, ny, nz = struct.unpack_from('<3i', data, 4)
            rim = struct.unpack_from('<%df' % (nx * ny * nz), data, 84)
            across = [max(rim[(nz // 2 * ny + y) * nx + x] for y in range(ny)) for x in range(nx)]
            crown = max(across)
            self.assertGreater(crown, 400.0)
            self.assertLess(crown, 1500.0)
            self.assertLess(min(across[0], across[-1]), 0.15 * crown)
            self.assertGreater(across[nx // 2], 0.6 * crown)
            # Below Softness 1 the cap is heaped in billows (the user, 2026-12-18: a cloud like the photograph's): over
            # its middle, the density through the sheet varies from place to place far more than the smooth cap's
            # (measured 0.47 against 0.07 of their means).
            def lumpiness(name, softness):
                vdb, block = pathlib.Path(folder) / (name + '.vdb'), pathlib.Path(folder) / (name + '.mlv')
                for command in ([str(tool), '--pileus', str(vdb), '1000', '60', '150', '0.6', str(softness), '1.5', '3', '96'],
                                [str(tool), str(vdb), 'density', '96', str(block)]):
                    self.assertEqual(subprocess.run(command, env=env, capture_output=True).returncode, 0)
                data = block.read_bytes()
                nx, ny, nz = struct.unpack_from('<3i', data, 4)
                cells = struct.unpack_from('<%df' % (nx * ny * nz), data, 84)
                columns = [sum(cells[(z * ny + y) * nx + x] for y in range(ny))
                           for z in range(nz // 4, 3 * nz // 4) for x in range(nx // 4, 3 * nx // 4)]
                columns = [c for c in columns if c > 0]
                mean = sum(columns) / len(columns)
                return (sum((c - mean) ** 2 for c in columns) / len(columns)) ** 0.5 / mean
            smooth = lumpiness('smooth', 1.0)
            self.assertLess(smooth, 0.2)
            self.assertGreater(lumpiness('billowy', 0.3), 3.0 * smooth)


if __name__ == '__main__':
    unittest.main()
