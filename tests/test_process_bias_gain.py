# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's Process texture: its Bias and Gain are followed (procedurals.modo_process gives them to ModoProceduralMap's
pattern 401, modo_patterns.h mp_modo_process). Modo works them out on the colour taken as a direction: each channel over
the colour's length through Schlick's bias, then gain, and the length put back (its renders of a Process over six greys
and two colours, 2026-12-02: the kit's C++ within 0.0005 of all 64). Before, they were set aside with a notice.
Run outside Modo."""
import math
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for _m in ('lx', 'lxu', 'lxifc', 'modo'):
    sys.modules.setdefault(_m, types.ModuleType(_m))
from moonray_modo import procedurals  # noqa: E402


def bias(x, b):
    b = min(0.99999, max(0.00001, b))
    x = min(1.0, max(0.0, x))
    return x / ((1.0 / b - 2.0) * (1.0 - x) + 1.0)


def gain(t, g):
    return 0.5 * bias(2 * t, 1 - g) if t < 0.5 else 1 - 0.5 * bias(2 - 2 * t, 1 - g)


def process(colour, b, g):
    """mp_modo_process's Bias and Gain, as Modo has them."""
    length = math.sqrt(sum(c * c for c in colour))
    return [length * gain(bias(c / length, b), g) for c in colour]


# (colour beneath, bias, gain, Modo's render)
MODO = [((0.4, 0.4, 0.4), 0.25, 0.5, (0.2168, 0.2168, 0.2168)),
        ((0.95, 0.95, 0.95), 0.9, 0.5, (1.5215, 1.5215, 1.5215)),
        ((0.6, 0.6, 0.6), 0.5, 0.75, (0.7036, 0.7036, 0.7036)),
        ((0.8, 0.2, 0.1), 0.25, 0.5, (0.7451, 0.0794, 0.0363)),
        ((0.2, 0.6, 0.9), 0.75, 0.5, (0.4399, 0.8608, 1.0244)),
        ((0.8, 0.2, 0.1), 0.5, 0.75, (0.8198, 0.0982, 0.0397))]


class ProcessBiasGain(unittest.TestCase):
    def test_the_reader_gives_them_to_the_map(self):
        values = {'hue': 0.0, 'sat': 0.0, 'val': 0.0, 'hueShift': 0.0, 'bias': 0.3, 'gain': 0.7}
        data, unfollowed = procedurals.modo_process(None, lambda _layer, key, default=None: values.get(key, default))
        self.assertEqual(data['settings'][22:24], [0.3, 0.7])
        self.assertFalse(unfollowed)

    def test_at_their_defaults_nothing_changes(self):
        values = {'bias': 0.5, 'gain': 0.5}
        data, _ = procedurals.modo_process(None, lambda _layer, key, default=None: values.get(key, default))
        self.assertEqual(data['settings'][22:24], [0.5, 0.5])

    def test_the_rule_gives_modos_renders(self):
        for colour, b, g, modo in MODO:
            for mine, theirs in zip(process(colour, b, g), modo):
                self.assertAlmostEqual(mine, theirs, delta=0.002, msg=(colour, b, g))

    def test_the_native_code_has_the_rule(self):
        text = (ROOT / 'native-port/maps/ModoProcedural/modo_patterns.h').read_text(encoding='utf-8')
        body = text[text.index('MP_HEAVY MP_Rgb mp_modo_process'):text.index('MP_HEAVY float mp_waveform')]
        self.assertIn('mp_gain(mp_bias(out.r / length, s.v[22]), s.v[23])', body)


if __name__ == '__main__':
    unittest.main()
