# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""OpenQMC sampling in XPU2 (its preference, off by default; native-port/modo_openqmc.h): the written-out arithmetic
gives OpenQMC 0.7.1's own numbers bit for bit (its headers, vendored for MoonLightIPR), so both XPU2 lanes draw
OpenQMC's samples; and the switch, from the kit's preference to XPU2 alone (the user, 2026-12-10: XPU2 only, off by
default; MoonRay's port waits on branch openqmc-paused)."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / 'toolchain/msys64/ucrt64/bin'
GXX = BIN / 'g++.exe'
OQMC = ROOT / 'moonlightipr/third_party/openqmc/include'
PORT = ROOT / 'native-port'

AGAINST_OPENQMC = r"""
#include <oqmc/owen.h>
#include <oqmc/pcg.h>
#include <oqmc/float.h>
#include "modo_openqmc.h"
#include <cstdio>
#include <cstring>
#include <initializer_list>
int main() {
    unsigned long long checked = 0;
    for (unsigned s = 0; s < 64; ++s) {
        const uint32_t seed = oqmc::pcg::hash(s * 7919u + 13u);
        for (uint32_t index = 0; index < 4096; index += (index < 64 ? 1 : 37)) {
            for (int dims = 1; dims <= 4; ++dims) {
                uint32_t want[4] = {}, got[4] = {};
                switch (dims) {
                case 1: oqmc::shuffledScrambledSobol<1>(index, seed, want); break;
                case 2: oqmc::shuffledScrambledSobol<2>(index, seed, want); break;
                case 3: oqmc::shuffledScrambledSobol<3>(index, seed, want); break;
                default: oqmc::shuffledScrambledSobol<4>(index, seed, want); break;
                }
                modoOqmcShuffledScrambledSobol(index, seed, dims, got);
                if (std::memcmp(want, got, sizeof(uint32_t) * dims)) { std::printf("sobol differs %u %u %d\n", index, seed, dims); return 1; }
                ++checked;
            }
        }
    }
    // A draw: the key as a domain (pcg's transition), past 2^16 the index's high part another, OpenQMC's float.
    for (uint32_t key = 1; key < 2000000000u; key += 99991u) {
        for (uint32_t index : {0u, 1u, 7u, 255u, 65535u, 65536u, 70000u, 1u << 20}) {
            uint32_t pattern = oqmc::pcg::stateTransition(key);
            if (index >> 16) pattern = oqmc::pcg::stateTransition(pattern + (index >> 16));
            uint32_t bits[4];
            oqmc::shuffledScrambledSobol<4>(index & 0xffffu, oqmc::pcg::output(pattern), bits);
            float got[4];
            modoOqmcDraw(key, index, 4, got);
            for (int i = 0; i < 4; ++i) {
                const float want = oqmc::uintToFloat(bits[i]);
                if (std::memcmp(&want, &got[i], 4) || !(got[i] >= 0.0f && got[i] < 1.0f)) { std::printf("draw differs %u %u\n", key, index); return 1; }
            }
            ++checked;
        }
    }
    std::printf("checked %llu\n", checked);
    return 0;
}
"""


def run(args, cwd):
    env = dict(os.environ, PATH=str(BIN) + os.pathsep + os.environ.get('PATH', ''))
    return subprocess.run([str(a) for a in args], cwd=str(cwd), env=env, capture_output=True, text=True, timeout=600)


class OpenQmcDraws(unittest.TestCase):
    def test_the_draws_are_openqmcs_numbers(self):
        self.assertTrue(GXX.exists(), 'Native compiler required')
        with tempfile.TemporaryDirectory() as name:
            out = Path(name)
            (out / 'against.cc').write_text(AGAINST_OPENQMC)
            built = run([GXX, '-std=c++17', '-O1', '-ffp-contract=off', '-I' + str(OQMC), '-I' + str(PORT), 'against.cc', '-o', 'against.exe'], out)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = run([out / 'against.exe'], out)
            self.assertEqual(ran.returncode, 0, ran.stdout[-2000:] + ran.stderr[-1000:])


class Wiring(unittest.TestCase):
    """The switch from the kit's preference to XPU2 alone, off by default."""

    def test_kit_switch_is_off_by_default(self):
        kit = ROOT / 'kit/MoonRayForModo'
        # On by default since 2026-12-11 (the user: Generation Samples 8 with OpenQMC as the default).
        self.assertIn("    'openqmc': (False, bool),", (kit / 'python/moonray_modo/preferences.py').read_text(encoding='utf-8'))
        source = (kit / 'python/moonray_modo/native.py').read_text(encoding='utf-8')
        self.assertIn("env['MOONRAY_MODO_OPENQMC'] = '1' if openqmc() else '0'", source)
        self.assertIn("settings_value('openqmc', False)", source)
        self.assertIn("os.environ.get('MOONRAY_MODO_OPENQMC', '0') == '1'", source)
        self.assertIn('srgb_curve(), openqmc())', source)      # a change starts XPU2 again
        cfg = (kit / 'preferences.cfg').read_text(encoding='utf-8')
        self.assertIn('cmd moonray.pref.openqmc ?', cfg)
        self.assertIn('OpenQMC sampling (XPU2)', cfg)
        self.assertIn("lx.bless(switch('openqmc'),'moonray.pref.openqmc')",
                      (kit / 'lxserv/moonray_preferences.py').read_text(encoding='utf-8'))

    def test_xpu2_follows_it_and_moonray_does_not(self):
        interactive = ROOT / 'xpu2/interactive'
        scene = (interactive / 'cpu_scene.h').read_text(encoding='utf-8')
        self.assertIn('{const char* q=std::getenv("MOONRAY_MODO_OPENQMC");plan->qmcDepth=q&&q[0]==\'1\'?4096u:0u;}', scene)
        integrator = (interactive / 'async_integrator.h').read_text(encoding='utf-8')
        self.assertIn('#include "../../native-port/modo_openqmc.h"', integrator)
        self.assertIn('modoOqmcDraw(', integrator)
        self.assertNotIn('#if defined(XPU2_OPENQMC)', integrator)
        self.assertIn("'../../native-port/modo_openqmc.h'", (interactive / 'build_async.py').read_text(encoding='utf-8'))
        self.assertFalse((ROOT / 'tools/port_openqmc.py').exists())  # MoonRay's port is not in this branch


if __name__ == '__main__':
    unittest.main()
