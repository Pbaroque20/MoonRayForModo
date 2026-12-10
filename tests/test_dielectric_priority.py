# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Overlapping dielectrics (kit dielectrics.py): each object's Dielectric Priority on its MoonRay tab, a Render Settings
switch whose tip points there, in all three engines (the user's design, 2026-12-07)."""
import copy
import pathlib
import sys
import types
import unittest

for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'kit/MoonRayForModo/python')]
import check_moonlightipr_session as fixture  # noqa: E402
from moonray_modo import dielectrics, options, rdla, scene_settings  # noqa: E402


def drink(priority_glass=1, priority_liquid=2, switch=1):
    """The fixture scene with its cube a glass and its ball a liquid sharing the glass's material."""
    scene = fixture.snapshot()
    scene['materials']['blue'] = dict(scene['materials']['blue'], transmission=1.0)
    for mesh in scene['meshes']:
        if mesh['identity'] == 'cube':
            mesh['geometry_settings'] = options.object_values({'dielectric_priority': priority_glass})
        if mesh['identity'] == 'ball':
            mesh['material'] = 'blue'
            mesh['geometry_settings'] = options.object_values({'dielectric_priority': priority_liquid})
    scene['render_settings'] = options.render_values({'overlapping_dielectrics': switch})
    return scene


class Kit(unittest.TestCase):
    def test_the_controls(self):
        self.assertEqual(options.OBJECT['dielectric_priority'][0], 0)
        self.assertEqual(options.object_values({'dielectric_priority': -3})['dielectric_priority'], 0)
        self.assertEqual(options.RENDER['overlapping_dielectrics'][0], 1)
        self.assertIn('overlapping_dielectrics', options.OWN)  # the kit's, not a MoonRay scene variable
        tip = next(entry['tip'] for entry in scene_settings.FIELDS if entry['key'] == 'overlapping_dielectrics')
        self.assertIn("MoonRay tab", tip)
        layout = (ROOT / 'kit/MoonRayForModo/layout.cfg').read_text(encoding='utf-8')
        self.assertIn('cmd moonray.object.dielectric_priority ?', layout)
        self.assertIn("'dielectric_priority',", (ROOT / 'kit/MoonRayForModo/lxserv/moonray_commands.py').read_text(encoding='utf-8'))

    def test_each_object_wears_its_own_priority(self):
        scene = drink()
        self.assertEqual(dielectrics.apply(scene, []), 2)
        meshes = {mesh['identity']: mesh for mesh in scene['meshes']}
        self.assertEqual(set(meshes['cube']['face_materials']), {'blue|priority1', 'red|priority1'})
        self.assertEqual(meshes['ball']['material'], 'blue|priority2')
        self.assertEqual(scene['materials']['blue|priority1']['dielectric_priority'], 1)
        self.assertEqual(scene['materials']['blue|priority2']['transmission'], 1.0)
        self.assertNotIn('dielectric_priority', scene['materials']['blue'])
        text = rdla.scene_text(scene, 64, 36, 1, 0.15, None)
        self.assertIn('if materials["blue|priority1"] then materials["blue|priority1"] { ["priority"] = 1 } end', text)
        self.assertIn('{ ["priority"] = 2 } end', text)
        self.assertTrue(dielectrics.used(scene))
        # MoonRay draws it in its scalar mode only (render.py needs Qt: read).
        source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/render.py').read_text(encoding='utf-8')
        self.assertIn('    if dielectrics.used(snapshot):\n        return DIELECTRICS', source)

    def test_the_switch_off_leaves_them_out(self):
        scene = drink(switch=0)
        dielectrics.apply(scene, [])
        self.assertNotIn('["priority"]', rdla.scene_text(scene, 64, 36, 1, 0.15, None))
        self.assertFalse(dielectrics.used(scene))
        self.assertEqual(dielectrics.priorities(scene['materials'], scene['render_settings']), {})

    def test_none_given_changes_nothing(self):
        scene = fixture.snapshot()
        before = copy.deepcopy(scene)
        self.assertEqual(dielectrics.apply(scene, []), 0)
        self.assertEqual(scene, before)


COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
CHECK = r'''
#define X2_HD
#include <cstdio>
#include "dielectric_core.h"
using namespace xpu2::interactive::dielectric;
int main() {
    int bad = 0;
    // Into a glass (priority 1, 1.5) from air: a surface, air outside.
    Step a = step(empty(), 7, 1, 1.5f, true);
    bad += a.falseHit || a.mediumIor != 1.0f || highest(a.next) < 0;
    // Inside the glass, meeting the water (priority 2) where it reaches into the wall: no surface.
    Step b = step(a.next, 9, 2, 1.33f, true);
    bad += !b.falseHit;
    // Out of the glass into the water's inside (water entered when its surface was passed): the water's index beyond.
    Step c = step(b.next, 7, 1, 1.5f, false);
    bad += c.falseHit || c.mediumIor != 1.33f;
    // Out of the water into air.
    Step d = step(c.next, 9, 2, 1.33f, false);
    bad += d.falseHit || d.mediumIor != 1.0f || highest(d.next) >= 0;
    // A surface with no priority inside the glass: a surface, bending against the glass's index.
    Step e = step(a.next, 3, 0, 1.2f, true);
    bad += e.falseHit || e.mediumIor != 1.5f;
    // Self-overlapping geometry of one material: entered twice, the second is no surface.
    Step f = step(a.next, 7, 1, 1.5f, true);
    bad += !f.falseHit;
    std::printf("%d\n", bad);
    return bad;
}
'''


class Engines(unittest.TestCase):
    @unittest.skipUnless(COMPILER.is_file(), 'Native compiler required')
    def test_xpu2_follows_moonrays_rules(self):
        import os
        import subprocess
        import tempfile
        env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
        with tempfile.TemporaryDirectory() as folder:
            source, exe = pathlib.Path(folder) / 'check.cpp', pathlib.Path(folder) / 'check.exe'
            source.write_text(CHECK, encoding='utf-8')
            built = subprocess.run([str(COMPILER), '-std=c++17', '-I', str(ROOT / 'xpu2/interactive'), str(source), '-o', str(exe)],
                                   capture_output=True, text=True, env=env)
            self.assertEqual(built.returncode, 0, built.stderr[-2000:])
            ran = subprocess.run([str(exe)], capture_output=True, text=True, env=env)
            self.assertEqual(ran.stdout.strip(), '0')

    def test_every_engine_reads_the_priority(self):
        read = lambda path: (ROOT / path).read_text(encoding='utf-8')
        # XPU2: each Material's priority and index, the path's media, the medium's index in ShaderIor.
        self.assertIn('"priority"', read('xpu2/interactive/cpu_scene.h'))
        self.assertIn('dielectric::step(pv.media', read('xpu2/interactive/async_integrator.h'))
        self.assertIn('st.mediumIor : materialIor', read('xpu2/interactive/shade_state.h'))
        self.assertIn("'dielectric_core.h'", read('xpu2/interactive/build_async.py'))
        # MoonLightIPR: the material's priority in the stream (form 'k'), the kernel's media.
        from moonray_modo import moonlightipr_materials
        self.assertEqual(moonlightipr_materials.MATERIAL_PRIORITY, 1 << 25)
        self.assertIn('material.priority = int(', read('moonlightipr/session/scene_loader.cpp'))
        self.assertIn('mediaStep(media, hit.materialId, hit.priority', read('moonlightipr/src/device/kernel.cu'))

    def test_it_is_a_source_override(self):
        # The user, 2026-12-09: "the extended changes/additions to dielectric priority should be a source override".
        read = lambda path: (ROOT / path).read_text(encoding='utf-8')
        self.assertIn("'dielectrics': (True, bool)", read('kit/MoonRayForModo/python/moonray_modo/preferences.py'))  # on by default
        self.assertIn("env['MOONRAY_MODO_DIELECTRICS'] = '1' if dielectrics() else '0'", read('kit/MoonRayForModo/python/moonray_modo/native.py'))
        self.assertIn('dielectrics()', read('kit/MoonRayForModo/python/moonray_modo/native.py'))
        self.assertIn("moonray.pref.dielectrics", read('kit/MoonRayForModo/preferences.cfg'))
        self.assertIn("'moonray.pref.dielectrics'", read('kit/MoonRayForModo/lxserv/moonray_preferences.py'))
        # XPU2 reads it as MoonRay reads its switches (on unless 0); MoonLightIPR is sent no priorities without it.
        self.assertIn('modoSourceOverride("MOONRAY_MODO_DIELECTRICS")', read('xpu2/interactive/cpu_scene.h'))
        self.assertIn('dielectrics_override()', read('kit/MoonRayForModo/python/moonray_modo/moonlightipr_scene.py'))


if __name__ == '__main__':
    unittest.main()
