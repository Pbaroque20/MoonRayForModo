# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The materials of a MoonLightIPR scene are compiled once while they stay the same (moonlightipr_scene._materials_compiled):
a camera drag's steps took about 140 of their 210 ms compiling every material again (the user's drags, 2026-12-16).
What is packed must be exactly what a fresh compile packs: the same bytes, scene after scene, whatever came between."""
import copy
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import moonlightipr_scene
from test_moonlightipr import scene


def layered():
    """The test scene with a textured, layered material, so that compiling leaves layers and slots behind."""
    made = scene()
    made['materials']['red']['textures'] = {'specCol': {'kind': 'constant', 'value': [1, 1, 1]}}
    made['materials']['blue'] = {'color': [.1, .1, .8], 'roughness': .2, 'textures': {'specCol': {'kind': 'constant', 'value': [.5, .5, .5]}}}
    made['meshes'][0]['face_materials'] = ['blue']
    return made


def moved(made, x):
    """The same scene, its camera moved (a drag's step)."""
    made = copy.deepcopy(made)
    made['camera']['matrix'][12] = x
    return made


def fresh(made):
    moonlightipr_scene._MATERIALS_HELD.clear()
    return moonlightipr_scene.pack(made, 320, 180, .2)[0]


class MaterialsHeld(unittest.TestCase):
    def tearDown(self):
        moonlightipr_scene._MATERIALS_HELD.clear()

    def test_a_drag_packs_what_a_fresh_compile_packs(self):
        first, second = layered(), moved(layered(), 0.7)
        expected_first, expected_second = fresh(first), fresh(second)
        moonlightipr_scene._MATERIALS_HELD.clear()
        self.assertEqual(moonlightipr_scene.pack(first, 320, 180, .2)[0], expected_first)
        self.assertTrue(moonlightipr_scene._MATERIALS_HELD)     # kept for the next step
        self.assertEqual(moonlightipr_scene.pack(second, 320, 180, .2)[0], expected_second)
        # Again and again, as a drag goes on: what is kept is not worn by its use.
        for _ in range(3):
            self.assertEqual(moonlightipr_scene.pack(first, 320, 180, .2)[0], expected_first)

    def test_a_changed_material_is_compiled_again(self):
        first = layered()
        changed = copy.deepcopy(first)
        changed['materials']['blue']['color'] = [.9, .9, .1]
        expected = fresh(changed)
        moonlightipr_scene._MATERIALS_HELD.clear()
        moonlightipr_scene.pack(first, 320, 180, .2)
        self.assertEqual(moonlightipr_scene.pack(changed, 320, 180, .2)[0], expected)
        self.assertNotEqual(expected, fresh(first))

    def test_a_texture_wanted_finer_is_compiled_again(self):
        """On demand: by the camera alone, no material touched. Kept as they were, the materials went on with the size they had, and the list of
        which texture is in which slot was empty, so that nothing more was heard of what the card asked for (0.6.4 to 0.6.6)."""
        from unittest import mock
        from moonray_modo import conversions, moonlightipr_materials, moonlightipr_textures as textures
        first, compiled = layered(), []
        material = moonlightipr_materials.Compiler.material

        def counted(compiler, *given):
            compiled.append(1)
            textures.note_slot(3, path='C:/maps/tyre.png')
            return material(compiler, *given)
        demanded = {}
        with mock.patch.object(moonlightipr_materials.Compiler, 'material', counted), mock.patch.object(textures, 'DEMANDED', demanded), \
                mock.patch.object(conversions, 'BESIDE', conversions.Beside()):
            moonlightipr_scene.pack(first, 320, 180, .2)
            once = len(compiled)
            self.assertTrue(once)
            moonlightipr_scene.pack(moved(first, .7), 320, 180, .2)
            self.assertEqual(len(compiled), once)
            self.assertEqual(textures.SLOTS['images'], {3: 'C:/maps/tyre.png'})      # (known still, with the materials as they were kept)
            demanded['C:/maps/tyre.png'] = 700       # no more than it has
            moonlightipr_scene.pack(first, 320, 180, .2)
            self.assertEqual(len(compiled), once)
            demanded['C:/maps/tyre.png'] = 2985
            moonlightipr_scene.pack(first, 320, 180, .2)
            self.assertEqual(len(compiled), 2 * once)
            moonlightipr_scene.pack(first, 320, 180, .2)
            self.assertEqual(len(compiled), 2 * once)
            conversions.BESIDE.total += 1           # (one that was waited for is there)
            moonlightipr_scene.pack(first, 320, 180, .2)
            self.assertEqual(len(compiled), 3 * once)

    def test_another_size_is_compiled_again(self):
        first = layered()
        expected = moonlightipr_scene.pack(first, 640, 360, .2)[0] if not moonlightipr_scene._MATERIALS_HELD.clear() else None
        moonlightipr_scene._MATERIALS_HELD.clear()
        moonlightipr_scene.pack(first, 320, 180, .2)
        self.assertEqual(moonlightipr_scene.pack(first, 640, 360, .2)[0], expected)


if __name__ == '__main__':
    unittest.main()
