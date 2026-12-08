# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR and a MoonRay light's six lobe switches (visible_diffuse_*, visible_glossy_*, visible_mirror_*). Each
reflection switch was paired with the other (glossy with mirror) and diffuse reflection with diffuse transmission, a
pair seen if either was on: Visible Glossy Reflection, Visible Mirror Reflection or Visible Diffuse Reflection off alone
changed nothing in MoonLightIPR where MoonRay hid the light (soak lights, 2026-12-01: dw_diffuse_lobe, dw_glossy_lobe).
Now diffuse light follows Visible Diffuse Reflection, and glossy and mirror reflections have a bit each (shared.h
HIDDEN_FROM_MIRROR). Since scene form 'i' (2026-12-07) a light's diffuse transmission and its glossy and mirror
refractions are their own too (HIDDEN_FROM_DIFFUSE_THROUGH, HIDDEN_FROM_THROUGH, HIDDEN_FROM_MIRROR_THROUGH); an
environment still pairs them."""
import sys
import types
import unittest
from pathlib import Path

for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import entities  # noqa: E402


def light(**switches):
    return {'class': 'SphereLight', 'identity': 'l', 'name': 'L', 'parameters': {'visible_' + k: v for k, v in switches.items()}}


def bits(**switches):
    notes = []
    return entities.hidden_bits(entities.lobes_seen(light(**switches), 'L', notes, split=True)), notes


class LightLobes(unittest.TestCase):
    def test_all_on_hides_nothing(self):
        self.assertEqual(bits(), (0, []))

    def test_each_reflection_switch_alone(self):
        self.assertEqual(bits(glossy_reflection=False)[0], 2)
        self.assertEqual(bits(mirror_reflection=False)[0], 8)
        self.assertEqual(bits(glossy_reflection=False, mirror_reflection=False)[0], 10)

    def test_diffuse_reflection_and_transmission_apart(self):
        self.assertEqual(bits(diffuse_reflection=False), (1, []))
        self.assertEqual(bits(diffuse_transmission=False), (16, []))

    def test_refractions_apart(self):
        self.assertEqual(bits(glossy_transmission=False, mirror_transmission=False)[0], 4 | 32)
        self.assertEqual(bits(glossy_transmission=False)[0], 4)
        self.assertEqual(bits(mirror_transmission=False)[0], 32)

    def test_an_environment_pairs_them_with_a_notice(self):
        notes = []
        shown = entities.lobes_seen(light(diffuse_transmission=False), 'L', notes)
        self.assertTrue(shown['indirect'])
        self.assertTrue(notes)

    def test_an_environment_reflects_with_either(self):
        shown = entities.lobes_seen(light(glossy_reflection=False), 'L', [])
        self.assertTrue(shown['reflection'])
        self.assertEqual(entities.hidden_bits({'reflection': False}), 10)

    def test_the_session_and_kernel_take_six_bits(self):
        shared = (ROOT / 'moonlightipr/src/device/shared.h').read_text(encoding='utf-8')
        self.assertIn('HIDDEN_FROM_MIRROR = 8', shared)
        kernel = (ROOT / 'moonlightipr/src/device/kernel.cu').read_text(encoding='utf-8')
        self.assertIn('(light.pad >> LIGHT_HIDDEN_SHIFT) & 63u', kernel)
        self.assertIn('seen == SEEN_REFLECTED ? HIDDEN_FROM_MIRROR', kernel)
        self.assertIn('HIDDEN_FROM_MIRROR_THROUGH = 32', shared)
        loader = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
        self.assertNotIn('(seen >> 2) & 7u', loader)
        renderer = (ROOT / 'moonlightipr/src/renderer.cpp').read_text(encoding='utf-8')
        self.assertNotIn('hiddenFrom & 7u', renderer)
        scene = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/moonlightipr_scene.py').read_text(encoding='utf-8')
        self.assertNotIn("get('hidden_from', 0)) & 7)", scene)
        self.assertNotIn("get('light_hidden', 0)) & 7)", scene)


if __name__ == '__main__':
    unittest.main()
