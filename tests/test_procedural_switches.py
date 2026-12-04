# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Procedural settings that take effect only once another is set (procedural_switches, the effect check of 2026-12-01):
the render notice names a setting changed from Modo's default while its switch is still off (Cellular's Octaves,
Frequency and Increment without Fractalize, a noise's Seed while its Magnitude is 0), and says nothing otherwise; the
docs page lists every one."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import procedural_switches as switches  # noqa: E402


def reader(values):
    return lambda key, default: values.get(key, default)


class Notice(unittest.TestCase):
    def test_cellular_without_fractalize(self):
        said = switches.notice('val.Organic_Cellular.RJJ', reader({'Octaves': 0.158, 'Frequency': 1.0, 'Fractalize': 0}), 'Cellular')
        self.assertEqual(said, 'Organic - Cellular (Cellular): Frequency and Octaves take effect only with Fractalize on.')

    def test_nothing_with_the_switch_on_or_at_defaults(self):
        self.assertIsNone(switches.notice('val.Organic_Cellular.RJJ', reader({'Octaves': 6, 'Fractalize': 1})))
        self.assertIsNone(switches.notice('val.Organic_Cellular.RJJ', reader({})))
        self.assertIsNone(switches.notice('val.Noise_Bozo.RJJ', reader({'Octaves': 6})))

    def test_a_noise_needs_its_magnitude(self):
        said = switches.notice('val.Tiles_Basket.RJJ', reader({'NoiseSeed': 3}))
        self.assertIn('Noise Seed takes effect only with Magnitude other than 0', said)

    def test_the_layer_reader_says_it(self):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/layers.py').read_text(encoding='utf-8')
        self.assertIn('switch_notice(layer.type,', text)

    def test_the_docs_list_each(self):
        page = (ROOT / 'docs/PROCEDURAL_SWITCHES.md').read_text(encoding='utf-8')
        for kind in switches.NEEDS:
            self.assertIn('| %s |' % switches.title(kind), page)


if __name__ == '__main__':
    unittest.main()
