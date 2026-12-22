# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rainbows in rain (MoonRay Source Override, MOONRAY_MODO_RAINBOW): a RainVolume's drops scatter by Mie theory, per
colour (rainbow/rainbow_phase.h), in MoonRay (tools/port_rainbow.py, native-port/volumes/ModoRain), XPU2 and
MoonLightIPR. The user, 2026-12-09: "an entity that generates a physically accurate rainbow, using the directional light
as the sun ... as a source override", a rain volume, "to make sense in a real environment, like physical daylight"."""
import math
import os
import struct
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path

for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import entities, moonlightipr_materials, native  # noqa: E402

TABLE = ROOT / 'kit/MoonRayForModo/assets/rainbow_phase.bin'
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'


class Optics(unittest.TestCase):
    def test_the_kit_ships_the_table(self):
        data = TABLE.read_bytes()
        self.assertEqual(data[:8], b'RAINBOW1')
        radii, angles = struct.unpack_from('<II', data, 8)
        # Rain's 16 sizes and, at the same spacing below them, 13 of cloud and fog droplets (glory and corona).
        self.assertEqual((radii, len(data)), (29, 16 + 4 * angles + 4 * radii + 12 * radii + 12 * radii * angles))
        self.assertEqual(data, (ROOT / 'rainbow/rainbow_phase.bin').read_bytes())

    def test_cloud_droplets_show_a_glory_and_a_corona(self):
        # The user, 2026-12-11: "the glory and corona table". A 9 um droplet's glory: rings within ten degrees of the
        # point opposite the sun, backscatter well above the light at 160 degrees; its corona's first dark ring near
        # 0.61 wavelength / radius (2.1 degrees). Rain's sizes are those of the rain-only table.
        data = TABLE.read_bytes()
        radii, angles = struct.unpack_from('<II', data, 8)
        at = 16
        theta = struct.unpack_from('<%df' % angles, data, at); at += 4 * angles
        radius = struct.unpack_from('<%df' % radii, data, at); at += 4 * radii + 12 * radii
        k = min(range(radii), key=lambda i: abs(radius[i] - 0.00935))
        green = struct.unpack_from('<%df' % angles, data, at + 4 * ((k * 3 + 1) * angles))
        near = [(theta[a], green[a]) for a in range(angles) if theta[a] >= 170.0]
        rings = [near[i][0] for i in range(1, len(near) - 1) if near[i][1] > near[i - 1][1] and near[i][1] > near[i + 1][1]]
        self.assertGreaterEqual(len(rings), 3)
        at160 = green[min(range(angles), key=lambda a: abs(theta[a] - 160.0))]
        self.assertGreater(green[angles - 1], 3.0 * at160)
        forward = [(theta[a], green[a]) for a in range(angles) if 0.5 < theta[a] <= 15.0]
        dark = next(forward[i][0] for i in range(1, len(forward) - 1) if forward[i][1] < forward[i - 1][1] and forward[i][1] < forward[i + 1][1])
        self.assertAlmostEqual(dark, math.degrees(0.61 * 0.55 / (radius[k] * 1000.0)), delta=0.3)
        self.assertAlmostEqual(radius[13], 0.025, places=4)
        self.assertAlmostEqual(radius[28], 1.0, places=4)

    def test_a_fog_volume_renders_as_rain_of_cloud_droplets(self):
        # dwFogVolume (the user, 2026-12-11: Atmospherics): droplets in micrometres and a visibility in metres, written as
        # the rain volume every engine renders (Rain Rate 0), its own settings (bank, sun, feather) kept.
        self.assertEqual(entities.display('FogVolume'), 'dwFogVolume')
        fog = {'class': 'FogVolume', 'name': 'fog', 'identity': 'fog',
               'parameters': {'droplet_radius': 8.0, 'droplet_spread': 0.05, 'visibility': 150.0, 'feather': 0.3, 'modo_sun': 'Sun'}}
        entities.fog_as_rain(fog)
        self.assertEqual(fog['class'], 'RainVolume')
        p = fog['parameters']
        self.assertEqual((p['rain_rate'], p['drop_radius'], p['drop_spread'], p['feather'], p['modo_sun']), (0.0, 0.008, 0.05, 0.3, 'Sun'))
        self.assertAlmostEqual(p['extinction'], 3.912 / 150.0)
        self.assertNotIn('visibility', p)
        # Left alone: anything else, and its defaults are fog's (10 um, visibility 300 m).
        rain = {'class': 'RainVolume', 'parameters': {}}
        self.assertIs(entities.fog_as_rain(rain), rain)
        plain = entities.fog_as_rain({'class': 'FogVolume', 'parameters': {}})['parameters']
        self.assertEqual(plain['drop_radius'], 0.01)
        self.assertAlmostEqual(plain['extinction'], 3.912 / 300.0)

    def test_ice_crystals_make_the_22_and_46_degree_halos(self):
        # The user, 2026-12-11: ice halos from randomly oriented crystals (rainbow/ice_halo_tables.cpp). Compact
        # crystals: the 22 degree halo's inner edge red, near 21.7 (minimum deviation through 60 degrees of ice), blue
        # outside it, the sky darker inside; a fainter 46 degree halo.
        data = (ROOT / 'kit/MoonRayForModo/assets/ice_halo_phase.bin').read_bytes()
        self.assertEqual(data, (ROOT / 'rainbow/ice_halo_phase.bin').read_bytes())
        shapes, angles = struct.unpack_from('<II', data, 8)
        at = 16
        theta = struct.unpack_from('<%df' % angles, data, at); at += 4 * angles
        shape = struct.unpack_from('<%df' % shapes, data, at); at += 4 * shapes + 12 * shapes
        k = min(range(shapes), key=lambda i: abs(math.log(shape[i])))
        row = lambda c: struct.unpack_from('<%df' % angles, data, at + 4 * ((k * 3 + c) * angles))
        red, green, blue = row(0), row(1), row(2)

        def edge(values, lo, hi):
            part = [(theta[a], values[a]) for a in range(angles) if lo <= theta[a] <= hi]
            top = max(v for _, v in part)
            return next(t for t, v in part if v >= 0.5 * top)
        self.assertAlmostEqual(edge(red, 18, 30), 21.75, delta=0.2)
        self.assertGreater(edge(blue, 18, 30), edge(red, 18, 30))
        level = sum(green[a] for a in range(angles) if 30 <= theta[a] <= 40) / sum(1 for a in range(angles) if 30 <= theta[a] <= 40)
        self.assertGreater(max(green[a] for a in range(angles) if 21 <= theta[a] <= 24), 8 * level)
        self.assertLess(sum(green[a] for a in range(angles) if 10 <= theta[a] <= 18), sum(green[a] for a in range(angles) if 24 <= theta[a] <= 32))
        self.assertGreater(max(green[a] for a in range(angles) if 45 <= theta[a] <= 48), 1.2 * level)

    def test_an_ice_cloud_renders_as_rain_of_crystals_toward_the_sun(self):
        self.assertEqual(entities.display('IceCloudVolume'), 'dwIceCloud')
        ice = {'class': 'IceCloudVolume', 'parameters': {'crystal_shape': 2.0, 'shape_spread': 0.4, 'visibility': 4000.0,
                                                          'hide_drops': True, 'rainbow_bands': 1}}
        entities.fog_as_rain(ice)
        p = ice['parameters']
        self.assertEqual(ice['class'], 'RainVolume')
        self.assertEqual((p['rain_rate'], p['drop_radius'], p['drop_spread'], p['hide_drops'], p['rainbow_bands']), (0.0, 2.0, 0.4, False, 0))
        self.assertTrue(p['rainbow_table'].endswith('/assets/ice_halo_phase.bin'))
        self.assertAlmostEqual(p['extinction'], 3.912 / 4000.0)
        # Made, it stands toward the sun from the camera, its thin side to the camera. A sun 30 degrees up ahead (its
        # light down -Z: toward it is its +Z).
        up = math.radians(30.0)
        sun = [1, 0, 0, 0, 0, math.cos(up), -math.sin(up), 0, 0, math.sin(up), math.cos(up), 0, 0, 0, 0, 1]
        camera = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 10.0, 2.0, 5.0, 1]
        where, turns = entities.ice_place(camera, sun, distance=1000.0)
        self.assertAlmostEqual(where[1], 2.0 + 1000.0 * math.sin(up), places=6)
        a, b, _ = turns
        facing = (math.cos(a) * math.sin(b), -math.sin(a), math.cos(a) * math.cos(b))
        toward_camera = [(camera[12 + i] - where[i]) / 1000.0 for i in range(3)]
        for i in range(3):
            self.assertAlmostEqual(facing[i], toward_camera[i], places=6)

    def test_the_rain_volume_is_under_atmospherics(self):
        # The user, 2026-12-11: the rain and its glories and coronas "part of a new group called Atmospherics".
        menu = (ROOT / 'kit/MoonRayForModo/entities.cfg').read_text(encoding='utf-8')
        group = menu[menu.index('<hash type="Sheet" key="MoonRayEntityMenu_atmospherics:sheet">'):]
        group = group[:group.index('</hash>')]
        self.assertIn('<atom type="Label">Atmospherics</atom>', group)
        self.assertIn('cmd moonray.entity.add RainVolume', group)
        self.assertIn('cmd moonray.entity.add FogVolume', group)
        self.assertIn('<atom type="Label">*dwFogVolume</atom>', group)
        self.assertIn('<atom type="Label">*dwIceCloud</atom>', group)
        volumes = menu[menu.index('<hash type="Sheet" key="MoonRayEntityMenu_volume:sheet">'):]
        self.assertNotIn('RainVolume', volumes[:volumes.index('</hash>')])

    def test_the_kits_own_classes_start_with_a_star(self):
        # The user, 2026-12-19: "have our custom entities have a '*' starting it to signify they're proposals rather than
        # actual dreamworks entities": the kit's own classes, and TiltShiftCamera, a camera its MoonRay patches add.
        import re
        menu = (ROOT / 'kit/MoonRayForModo/entities.cfg').read_text(encoding='utf-8')
        menu = menu[menu.index('<hash type="Sheet" key="MoonRayEntityMenu:sheet">'):menu.index('MoonRayEntity0:sheet')]
        labels = dict(re.findall(r'val="cmd moonray\.entity\.add (\w+)">\s*<atom type="Label">([^<]+)</atom>', menu))
        self.assertEqual(len(labels), 57)
        starred = {name for name, label in labels.items() if label.startswith('*')}
        # And dwVintageCamera and dwVintageFilter (vintage/, Astra's experiment made part of the kit, 2026-12-22).
        self.assertEqual(starred, {'BackplateEnvironment', 'FogVolume', 'IceCloudVolume', 'IridescentCloudVolume', 'OceanPlaneGeometry',
                                   'RainVolume', 'TiltShiftCamera', 'VintageCamera', 'VintageFilter'})
        self.assertEqual(labels['RectLight'], 'dwRectLight')

    @unittest.skipUnless(COMPILER.is_file(), 'Native compiler required')
    def test_the_bows_are_where_rain_puts_them_and_draws_are_unbiased(self):
        env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
        with tempfile.TemporaryDirectory() as folder:
            exe = Path(folder) / 'check.exe'
            built = subprocess.run([str(COMPILER), '-O2', '-std=c++17', str(ROOT / 'rainbow/rainbow_check.cpp'), '-o', str(exe)],
                                   env=env, capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            ran = subprocess.run([str(exe), str(TABLE), '0.5', '0.3'], env=env, capture_output=True, text=True, timeout=300)
        self.assertEqual(ran.returncode, 0, ran.stdout + ran.stderr)
        got = {line.split()[0]: [float(v) for v in line.split()[1:]] for line in ran.stdout.splitlines()}
        # Each channel a density, and a drawn direction's weight eval / pdf averaging 1: unbiased.
        for v in got['mean_weight']:
            self.assertAlmostEqual(v, 1.0, delta=0.005)
        self.assertAlmostEqual(got['band_share'][0], got['band_share'][1], delta=0.0005)
        # The primary bow: red outside, blue inside, about 41 to 42 degrees from the point opposite the sun; the
        # secondary at 51 to 53 with its colours the other way; Alexander's dark band darker than inside the bow.
        r, g, b = got['primary']
        self.assertTrue(41.5 < r < 42.3 and 40.6 < b < 41.2 and r > g > b, got['primary'])
        r2, g2, b2 = got['secondary']
        self.assertTrue(50.5 < r2 < 52.0 and r2 < g2 < b2 < 53.5, got['secondary'])
        inside, band, bow = got['inside_bow_band_bow']
        self.assertTrue(band < inside / 5 and bow > inside * 4, got['inside_bow_band_bow'])
        # About half of what big drops scatter is their forward diffraction peak (the extinction paradox).
        for v in got['keep']:
            self.assertTrue(0.48 < v < 0.55, got['keep'])

    def test_rain_rate_gives_the_extinction_rain_has(self):
        # Marshall-Palmer: 5 mm/h, about 1e-3 per metre (a visibility of about 4 km); 25 mm/h about 2.8e-3.
        for rate, expected in ((5.0, 1.01e-3), (25.0, 2.77e-3)):
            fog = entities.rain_fog({'class': 'RainVolume', 'identity': 'r', 'name': 'Rain', 'parameters': {'rain_rate': rate}})
            self.assertAlmostEqual(fog['extinction'][0] / expected, 1.0, delta=0.01)
            self.assertEqual(fog['albedo'], [1.0, 1.0, 1.0])


class Kit(unittest.TestCase):
    def scene(self):
        return {'entities': [{'identity': 'r1', 'name': 'Rain', 'class': 'RainVolume', 'parameters': {'rain_rate': 5.0}},
                             {'identity': 'b1', 'name': 'RainBox', 'class': 'BoxGeometry', 'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1],
                              'parameters': {'modo_volume': 'Rain', 'size': [3000, 1800, 2000]}}]}

    def test_moonray_reads_its_table_from_the_kit(self):
        lines = []
        entities.emit_geometry(self.scene(), {}, lines)
        text = '\n'.join(lines)
        self.assertIn('RainVolume("/modo/entity/r1") {', text)
        self.assertIn('["rainbow_table"] = "%s"' % TABLE.resolve().as_posix(), text)
        self.assertIn('RainVolume("/modo/entity/r1")})', text)

    def test_the_rain_brings_its_own_thin_curtain(self):
        # The user, 2026-12-09: the box in the entity, not separate, and thin.
        size = entities.catalog()['RainVolume']['attributes']['modo_size']['default']
        self.assertLess(size[2], min(size[0], size[1]) / 4)
        alone = {'entities': [{'identity': 'r1', 'name': 'Rain', 'class': 'RainVolume', 'matrix': entities.IDENTITY,
                               'parameters': {'rain_rate': 5.0, 'modo_size': [100.0, 50.0, 10.0]}}]}
        lines = []
        entities.emit_geometry(alone, {}, lines)
        text = '\n'.join(lines)
        self.assertIn('RdlMeshGeometry("/modo/entity/r1/curtain") {', text)
        self.assertIn('Vec3(-50.0, -25.0, -5.0)', text)
        self.assertIn('RainVolume("/modo/entity/r1")})', text)
        vertices, _ = entities.rain_curtain(alone['entities'][0])
        self.assertEqual(max(v[2] for v in vertices), 5.0)
        # A scene from before, whose rain fills a separate box, keeps its box alone.
        self.assertEqual(entities.rain_curtains(entities.checked(self.scene())), [])
        self.assertEqual(entities.proxy('RainVolume', lambda key: {'modo_size.X': 4.0, 'modo_size.Y': 2.0, 'modo_size.Z': 1.0}[key]),
                         [('boxes', [((-2.0, -1.0, -0.5), (2.0, 1.0, 0.5))])])

    def test_the_rain_names_its_sun(self):
        rain = {'identity': 'r1', 'name': 'Rain', 'class': 'RainVolume', 'parameters': {}}
        sun = {'name': 'Sun', 'kind': 'DistantLight'}
        self.assertIn('has no sun', entities.rain_sun(rain, [sun])[1])
        rain['parameters']['modo_sun'] = 'Sun'
        self.assertEqual(entities.rain_sun(rain, [sun]), (sun, None))
        self.assertIn('not a directional light', entities.rain_sun(rain, [{'name': 'Sun', 'kind': 'SphereLight'}])[1])
        self.assertIn('not in the scene', entities.rain_sun(rain, [])[1])
        self.assertEqual(entities.catalog()['RainVolume']['attributes']['modo_sun']['interface'], 'LIGHT')

    def test_the_curtain_and_sun_reach_the_overlay(self):
        # The user, 2026-12-10: Infinite Depth, Hide Drops and Feather (rainbow/rain_overlay.h), which need the
        # curtain's frame and its sun.
        attributes = entities.catalog()['RainVolume']['attributes']
        self.assertEqual({k: attributes[k]['type'] for k in ('infinite_depth', 'hide_drops', 'feather')},
                         {'infinite_depth': 'Bool', 'hide_drops': 'Bool', 'feather': 'Float'})
        for kit_only in ('curtain_to_local', 'curtain_half', 'sun_direction', 'sun_irradiance'):
            self.assertNotIn(kit_only, attributes)
        # The curtain 100 along X, turned a quarter about Y (its X along the world's -Z); the sun up and behind.
        c, s = 0.0, 1.0
        rain = {'identity': 'r1', 'name': 'Rain', 'class': 'RainVolume', 'parameters': {'modo_sun': 'Sun', 'modo_size': [40.0, 20.0, 4.0]},
                'matrix': [c, 0, -s, 0, 0, 1, 0, 0, s, 0, c, 0, 100.0, 0, 0, 1]}
        sun = {'name': 'Sun', 'kind': 'sunLight', 'intensity': 3.0, 'color': [1.0, 1.0, 1.0],
               'matrix': [1, 0, 0, 0, 0, 0, -1, 0, 0, 1, 0, 0, 0, 0, 0, 1]}  # its +Z straight up
        held = entities.rain_overlay(rain, [sun])
        m = held['curtain_to_local']
        local = lambda p: [m[4 * r] * p[0] + m[4 * r + 1] * p[1] + m[4 * r + 2] * p[2] + m[4 * r + 3] for r in range(3)]
        self.assertEqual([round(v, 9) for v in local((100.0, 0.0, 0.0))], [0.0, 0.0, 0.0])
        self.assertEqual([round(v, 9) for v in local((100.0, 0.0, -1.0))], [1.0, 0.0, 0.0])  # its X along -Z
        self.assertEqual(held['curtain_half'], [20.0, 10.0, 2.0])
        self.assertEqual([round(v, 9) for v in held['sun_direction']], [0.0, 1.0, 0.0])
        self.assertAlmostEqual(sum(held['sun_irradiance']) / 3.0, 3.0, places=5)
        lines = []
        entities.emit_geometry({'entities': [rain], 'lights': [sun]}, {}, lines)
        text = '\n'.join(lines)
        for key in ('curtain_to_local', 'curtain_half', 'sun_direction', 'sun_irradiance'):
            self.assertIn('["%s"]' % key, text)

    def test_a_new_curtain_stands_across_from_the_sun(self):
        # A sun low behind a camera at the origin looking down -Z: its light goes along -Z, so the curtain is ahead.
        camera = list(entities.IDENTITY)
        sun = [1, 0, 0, 0, 0, math.cos(math.radians(30)), -math.sin(math.radians(30)), 0,
               0, math.sin(math.radians(30)), math.cos(math.radians(30)), 0, 0, 10, 0, 1]
        (x, y, z), turn = entities.rain_place(camera, sun, [2000.0, 1000.0, 200.0], distance=1500.0)
        self.assertAlmostEqual(x, 0.0)
        self.assertAlmostEqual(z, -1500.0)
        self.assertEqual(y, 500.0)  # resting on the ground
        # Its Z (thin side) toward the camera: (sin, 0, cos) of the turn is +Z.
        self.assertAlmostEqual(math.sin(turn), 0.0, places=6)
        self.assertAlmostEqual(math.cos(turn), 1.0, places=6)
        self.assertIsNone(entities.rain_place(camera, [1, 0, 0, 0, 0, 0, 1, 0, 0, 1, 0, 0, 0, 0, 0, 1], [1, 1, 1]))

    def test_the_item_is_part_of_its_override(self):
        self.assertEqual(entities.catalog()['RainVolume']['override'], 'rainbow')
        self.assertIn('fallback_anisotropy', entities.UNSHOWN)
        self.assertIn('rain_rate', entities.catalog()['RainVolume']['attributes'])

    def test_moonlightipr_is_given_the_rain(self):
        fog = entities.even_fog(entities.checked(self.scene()), 'Rain')
        self.assertEqual(fog['anisotropy'], 0.0)
        self.assertEqual((fog['rain']['rate'], fog['rain']['table']), (5.0, TABLE.resolve().as_posix()))
        self.assertEqual(moonlightipr_materials.FOG_RAIN, 4)
        loader = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
        self.assertIn('if (mark != 0x6e534c4d)', loader)
        self.assertIn('material.volumeRainbowTable = in.text(in.value<uint32_t>());', loader)

    def test_the_switch_reaches_all_three_engines(self):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/native.py').read_text(encoding='utf-8')
        self.assertIn("env['MOONRAY_MODO_RAINBOW'] = '1' if rainbow() else '0'", text)
        self.assertIn('tilt_shift(), rainbow(), booleans(), dielectrics(), round_edges(), dso_search()', text)
        self.assertIn('return !value || value[0] != \'0\';', (ROOT / 'native-port/modo_rainbow.cc').read_text(encoding='utf-8'))
        self.assertIn('modoSourceOverride("MOONRAY_MODO_RAINBOW")', (ROOT / 'xpu2/interactive/cpu_scene.h').read_text(encoding='utf-8'))
        self.assertIn("cmd moonray.pref.rainbow ?", (ROOT / 'kit/MoonRayForModo/preferences.cfg').read_text(encoding='utf-8'))


class Engines(unittest.TestCase):
    def test_moonray_phase_is_per_channel_and_weighed(self):
        port = (ROOT / 'tools/port_rainbow.py').read_text(encoding='utf-8')
        self.assertIn('scene_rdl2::math::Color eval(const scene_rdl2::math::Vec3f& wo, const scene_rdl2::math::Vec3f& wi) const {', port)
        self.assertIn("text = edit(text, 'VolumePhase(vp.mG)', 'VolumePhase(vp.mG, vp.mModoRainbow, vp.mModoRainbowShare)', count=5, what=what)", port)

    def test_an_infinite_curtain_is_part_of_the_sky(self):
        # The user, 2026-12-19: "fogvolume when set to infinite depth doesn't go behind an infinite dwocean, same with
        # icecloud": drawn over the sea, it should stay behind it. An infinite curtain lights only a ray that met nothing;
        # each engine says whether its ray did.
        header = (ROOT / 'rainbow/rain_overlay.h').read_text(encoding='utf-8')
        self.assertIn('float tHit, bool sky, float out[3]) {', header)
        self.assertIn('if (c.infinite && !sky) return false;', header)
        integrator = (ROOT / 'xpu2/interactive/async_integrator.h').read_text(encoding='utf-8')
        self.assertIn('const bool sky = hit.geom == ~0u;', integrator)
        self.assertIn('wo, wd, sky ? ray.farT : hit.t, sky, bow)', integrator)
        self.assertEqual(integrator.count('rainbow::overlay('), 1)
        kernel = (ROOT / 'moonlightipr/src/device/kernel.cu').read_text(encoding='utf-8')
        self.assertIn('o3, d3, hit.valid ? hit.t : 1e30f, sky > 0, bow)', kernel)
        # MoonLightIPR's fogs have edges the ray goes on through (the curtain's own box among them): past one, the rest of
        # the line is asked, surfaces only.
        self.assertIn('traceRadiance(origin, direction, beyond, 1e16f, seen, true);', kernel)
        self.assertIn('o, d, tHit, sky, out)', (ROOT / 'native-port/modo_rainbow.cc').read_text(encoding='utf-8'))
        patch = (ROOT / 'patches/native-windows/features/infinite-curtain-sky.moonray.patch').read_text(encoding='utf-8')
        self.assertIn('+        if (shading::modo_rainbow::addOverlays(modoO, modoD, ray.tfar, ray.geomID == -1, modoBow)) {', patch)

    @unittest.skipUnless(COMPILER.is_file(), 'Native compiler required')
    def test_an_infinite_curtain_lights_rays_that_reach_the_sky(self):
        source = r'''
#include <cmath>
#include <cstdio>
#include "rain_overlay.h"
int main() {
    float theta[2] = {0.0f, 3.2f}, rgb[6] = {1, 1, 1, 1, 1, 1}, cdf[2] = {0, 1};
    rainbow::View v;
    v.theta = theta, v.rgb = rgb, v.cdf = cdf, v.count = 2;
    rainbow::Curtain c;
    c.half[0] = c.half[1] = 100.0f, c.half[2] = 10.0f;
    c.toLocal[11] = 50.0f;  // the box from z -60 to -40
    c.sun[0] = c.sun[1] = c.sun[2] = 1.0f, c.sigma = 0.01f;
    const float o[3] = {0, 0, 0}, d[3] = {0, 0, -1};
    float sky[3] = {0, 0, 0}, sea[3] = {0, 0, 0}, finite[3] = {0, 0, 0};
    c.infinite = 1;
    const bool a = rainbow::overlay(c, v, o, d, 1e30f, true, sky);
    const bool b = rainbow::overlay(c, v, o, d, 55.0f, false, sea);  // met something inside the box
    c.infinite = 0;
    const bool f = rainbow::overlay(c, v, o, d, 55.0f, false, finite);
    std::printf("%d %g %d %g %d %g\n", int(a), sky[0], int(b), sea[0], int(f), finite[0]);
}
'''
        env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / 'check.cpp').write_text(source, encoding='utf-8')
            exe = Path(folder) / 'check.exe'
            built = subprocess.run([str(COMPILER), '-O2', '-std=c++17', '-I', str(ROOT / 'rainbow'), str(Path(folder) / 'check.cpp'), '-o', str(exe)],
                                   env=env, capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            a, sky, b, sea, f, finite = subprocess.run([str(exe)], env=env, capture_output=True, text=True, timeout=60).stdout.split()
        self.assertEqual((a, float(sky)), ('1', 1.0))          # the sky: the curtain's whole light
        self.assertEqual((b, float(sea)), ('0', 0.0))          # the sea in front: none
        self.assertEqual(f, '1')                                # a finite curtain still lights what is in it, by depth
        self.assertAlmostEqual(float(finite), 1.0 - math.exp(-0.01 * 15.0), places=5)

    def test_xpu2_and_moonlightipr_share_the_header(self):
        # Through rain_overlay.h, which includes it (the curtain as an overlay, 2026-12-10), and NVRTC is given both.
        self.assertIn('#include "rainbow_phase.h"', (ROOT / 'rainbow/rain_overlay.h').read_text(encoding='utf-8'))
        self.assertIn('#include "../../rainbow/rain_overlay.h"', (ROOT / 'xpu2/interactive/volume_core.h').read_text(encoding='utf-8'))
        build = (ROOT / 'xpu2/interactive/build_async.py').read_text(encoding='utf-8')
        self.assertIn("'../../rainbow/rainbow_phase.h'", build)
        self.assertIn("'../../rainbow/rain_overlay.h'", build)
        kernel = (ROOT / 'moonlightipr/src/device/kernel.cu').read_text(encoding='utf-8')
        self.assertIn('#include "../../../rainbow/rain_overlay.h"', kernel)
        self.assertIn('radiance += fogLight(here, -way, FogPhase{even, rain}', kernel)

    def test_each_engine_meets_the_curtain_where_it_renders(self):
        # The kit gives the curtain and its sun in world space (entities.rain_overlay). The user, 2026-12-14: XPU2's bow
        # stood elsewhere than MoonLightIPR's ("the rainbow in xpu2 would appear if you move the curtain to the left"):
        # XPU2, which renders in world space, turned its rays by the camera's turn first, and MoonRay, which renders in
        # the camera's space, met the world's curtain with its rays as they were. Each was off by the camera's turn.
        integrator = (ROOT / 'xpu2/interactive/async_integrator.h').read_text(encoding='utf-8')
        start = integrator.index('Rain curtains drawn as overlays')
        overlay = integrator[start:integrator.index('radiance += volumeLight;', start)]
        self.assertIn('const float wo[3] = {ray.origin.x, ray.origin.y, ray.origin.z}, wd[3] = {ray.direction.x, ray.direction.y, ray.direction.z};',
                      overlay)
        self.assertNotIn('worldToRender', overlay[overlay.index('const volume::Grids og'):])
        scene = (ROOT / 'xpu2/interactive/cpu_scene.h').read_text(encoding='utf-8')
        self.assertNotIn('rainToRender', scene)  # a feathered rain's fade is met in world space too
        self.assertIn('for(int k=0;k<12;++k)s.rainToLocal[k]=curtain.toLocal[k];', scene)
        rain = (ROOT / 'native-port/volumes/ModoRain/RainVolume.cc').read_text(encoding='utf-8')
        self.assertIn('context->getRender2World()', rain)
        self.assertIn('toRenderSpace(*render2World, toLocal.size() == 12);', rain)
        # MoonLightIPR renders in world space and meets the curtain as the kit gives it.
        kernel = (ROOT / 'moonlightipr/src/device/kernel.cu').read_text(encoding='utf-8')
        self.assertIn('rainbow::overlay(overlays[k].curtain, views[overlays[k].view], o3, d3,', kernel)


if __name__ == '__main__':
    unittest.main()
