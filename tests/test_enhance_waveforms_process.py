# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Enhance: Modo's Waveforms are curves of the value beneath them (procedurals.waveform_process, modo_patterns.h
mp_waveform, pattern 420 on), as Modo draws them: flat over nothing on a floor and on a wall, the constant beneath given
back by Ramp, and over a ramp up the wall each one's curve (round 31, 2026-12-01: within 0.03 on average of Modo's for
15 of 16). Checked here through the C++ code itself where the toolchain is present."""
import pathlib
import shutil
import subprocess
import sys
import tempfile
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit' / 'MoonRayForModo' / 'python'))
from moonray_modo import layers, procedurals  # noqa: E402,F401

GXX = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
SOURCE = r'''
#include <cstdio>
#include <cmath>
#include <algorithm>
#include "modo_patterns.h"
int main() {
    int pattern;
    while (std::scanf("%d", &pattern) == 1) {
        MP_Settings s;
        for (int i = 0; i < 24; ++i) std::scanf("%f", &s.v[i]);
        for (int k = 0; k <= 4; ++k) { float t = k / 4.0f; std::printf("%.4f ", mp_process(pattern, t, t, t, s).r); }
        std::printf("\n");
    }
}
'''


def data(name, **values):
    layer = types.SimpleNamespace(type='val.Waveforms_%s.RJJ' % name)
    return procedurals.waveform_process(layer, lambda item, key, default=None: values.get(key, default))


class Waveforms(unittest.TestCase):
    def test_they_read_what_is_beneath(self):
        d = data('Ramp')
        self.assertTrue(d['process'])
        self.assertEqual(d['pattern'], 420 + list(procedurals.WAVEFORMS).index('Ramp'))
        self.assertIn('val.Waveforms_Sine.RJJ', procedurals.SURFACE_KINDS)

    def test_switches_are_read(self):
        s = data('Ramp', Invert=1, Triangle=1)['settings']
        self.assertEqual(s[10:14], [1.0, 0.0, 0.0, 1.0])

    @unittest.skipUnless(GXX.is_file(), 'needs the toolchain')
    def test_curves_as_modo_draws_them(self):
        folder = pathlib.Path(tempfile.mkdtemp())
        try:
            (folder / 'w.cpp').write_text(SOURCE)
            env = dict(__import__('os').environ, PATH=str(GXX.parent) + ';' + __import__('os').environ.get('PATH', ''))
            subprocess.run([str(GXX), '-O1', '-I', str(ROOT / 'native-port/maps/ModoProcedural'), str(folder / 'w.cpp'),
                            '-o', str(folder / 'w.exe')], check=True, env=env, capture_output=True)
            cases = {'Ramp': ({}, [0, .25, .5, .75, 1]), 'Gamma': ({'GammaAmount': .5}, [0, .0625, .25, .5625, 1]),
                     'Sine': ({}, [.5, 1, .5, 0, .5]), 'Scallop': ({}, [0, .7071, 1, .7071, 0]),
                     'Ramp ': ({'Invert': 1}, [1, .75, .5, .25, 0]), 'Ramp  ': ({'Triangle': 1}, [0, .5, 1, .5, 0])}
            lines = []
            for name, (values, _) in cases.items():
                d = data(name.strip(), **values)
                lines.append('%d %s' % (d['pattern'], ' '.join(str(v) for v in d['settings'])))
            out = subprocess.run([str(folder / 'w.exe')], input='\n'.join(lines) + '\n', capture_output=True, text=True,
                                 check=True).stdout.split('\n')
            for (name, (_, expected)), row in zip(cases.items(), out):
                for got, want in zip(map(float, row.split()), expected):
                    self.assertAlmostEqual(got, want, delta=0.01, msg=name)
        finally:
            shutil.rmtree(folder, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
