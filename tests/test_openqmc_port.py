# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""OpenQMC sampling in MoonRay and XPU2 (Source Override MOONRAY_MODO_OPENQMC, native-port/modo_openqmc.h and .isph):
the written-out arithmetic gives OpenQMC 0.7.1's own numbers bit for bit (its headers, vendored for MoonLightIPR), and
the vector (ISPC) twin gives the C++ one's, so MoonRay's scalar, vector and XPU modes and XPU2 draw alike."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / 'toolchain/msys64/ucrt64/bin'
GXX, ISPC = BIN / 'g++.exe', BIN / 'ispc.exe'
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

VECTOR = r"""
#include "modo_openqmc.isph"
uniform bool gModoOpenQmc = true;
export void vectorDraw(uniform const uint32 keys[], uniform const uint32 indices[], uniform int count, uniform int dims,
                       uniform float out[])
{
    foreach (i = 0 ... count) {
        float v[4];
        modoOqmcDraw(keys[i], indices[i], dims, v);
        for (uniform int d = 0; d < dims; ++d) out[i * 4 + d] = v[d];
    }
}
"""

VECTOR_HARNESS = r"""
#include "modo_openqmc.h"
#include <cstdio>
#include <cstring>
#include <vector>
extern "C" void vectorDraw(const uint32_t* keys, const uint32_t* indices, int count, int dims, float* out);
int main() {
    std::vector<uint32_t> keys, indices;
    for (uint32_t k = 0; k < 3000; ++k) {
        keys.push_back(modoOqmcPcgOutput(k * 2654435761u));
        indices.push_back(k < 1500 ? k : (k * 977u) % 200000u);
    }
    for (int dims = 1; dims <= 4; ++dims) {
        std::vector<float> vec(keys.size() * 4, -1.0f);
        vectorDraw(keys.data(), indices.data(), int(keys.size()), dims, vec.data());
        for (size_t i = 0; i < keys.size(); ++i) {
            float want[4];
            modoOqmcDraw(keys[i], indices[i], dims, want);
            if (std::memcmp(want, &vec[i * 4], sizeof(float) * dims)) { std::printf("vector differs at %zu dims %d\n", i, dims); return 1; }
        }
    }
    std::printf("vector ok\n");
    return 0;
}
"""


def run(args, cwd):
    env = dict(os.environ, PATH=str(BIN) + os.pathsep + os.environ.get('PATH', ''))
    return subprocess.run([str(a) for a in args], cwd=str(cwd), env=env, capture_output=True, text=True, timeout=600)


class OpenQmcPort(unittest.TestCase):
    def test_the_cpp_port_is_openqmcs_numbers(self):
        self.assertTrue(GXX.exists(), 'Native compiler required')
        with tempfile.TemporaryDirectory() as name:
            out = Path(name)
            (out / 'against.cc').write_text(AGAINST_OPENQMC)
            built = run([GXX, '-std=c++17', '-O1', '-ffp-contract=off', '-I' + str(OQMC), '-I' + str(PORT), 'against.cc', '-o', 'against.exe'], out)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = run([out / 'against.exe'], out)
            self.assertEqual(ran.returncode, 0, ran.stdout[-2000:] + ran.stderr[-1000:])

    def test_the_vector_port_is_the_cpp_ports_numbers(self):
        if not ISPC.exists():
            self.skipTest('no ISPC compiler here')
        with tempfile.TemporaryDirectory() as name:
            out = Path(name)
            (out / 'vector.ispc').write_text(VECTOR)
            (out / 'harness.cc').write_text(VECTOR_HARNESS)
            made = run([ISPC, '--target=avx1-i32x8', '-O2', '-I' + str(PORT), 'vector.ispc', '-o', 'vector.o'], out)
            self.assertEqual(made.returncode, 0, made.stderr[-3000:])
            built = run([GXX, '-std=c++17', '-O1', '-ffp-contract=off', '-I' + str(PORT), 'harness.cc', 'vector.o', '-o', 'vector.exe'], out)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = run([out / 'vector.exe'], out)
            self.assertEqual(ran.returncode, 0, ran.stdout[-2000:] + ran.stderr[-1000:])


class Wiring(unittest.TestCase):
    """The switch from the kit's preference to MoonRay and XPU2."""

    def test_kit_switch(self):
        kit = ROOT / 'kit/MoonRayForModo'
        self.assertIn("    'openqmc': (True, bool),", (kit / 'python/moonray_modo/preferences.py').read_text(encoding='utf-8'))
        source = (kit / 'python/moonray_modo/native.py').read_text(encoding='utf-8')
        self.assertIn("env['MOONRAY_MODO_OPENQMC'] = '1' if openqmc() else '0'", source)
        self.assertIn("return _switch('openqmc', 'MOONRAY_MODO_OPENQMC')", source)
        self.assertIn('srgb_curve(), openqmc())', source)      # a change starts MoonRay and XPU2 again
        self.assertIn('cmd moonray.pref.openqmc ?', (kit / 'preferences.cfg').read_text(encoding='utf-8'))
        self.assertIn("lx.bless(switch('openqmc'),'moonray.pref.openqmc')",
                      (kit / 'lxserv/moonray_preferences.py').read_text(encoding='utf-8'))

    def test_xpu2_follows_it(self):
        interactive = ROOT / 'xpu2/interactive'
        self.assertIn('plan->qmcDepth=modoSourceOverride("MOONRAY_MODO_OPENQMC")?4096u:0u;',
                      (interactive / 'cpu_scene.h').read_text(encoding='utf-8'))
        integrator = (interactive / 'async_integrator.h').read_text(encoding='utf-8')
        self.assertIn('#include "../../native-port/modo_openqmc.h"', integrator)
        self.assertIn('modoOqmcDraw(', integrator)
        self.assertNotIn('#if defined(XPU2_OPENQMC)', integrator)
        self.assertIn("'../../native-port/modo_openqmc.h'", (interactive / 'build_async.py').read_text(encoding='utf-8'))

    def test_moonray_port(self):
        port = (ROOT / 'tools/port_openqmc.py').read_text(encoding='utf-8')
        self.assertIn("ROOT / 'native-port/modo_openqmc.h'", port)
        sampler = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/pbr/sampler'
        if not (sampler / 'IntegratorSample.h').is_file():
            self.skipTest('no MoonRay source tree here')
        self.assertEqual((sampler / 'ModoOpenQmc.h').read_text(encoding='utf-8'), (PORT / 'modo_openqmc.h').read_text(encoding='utf-8'))
        self.assertEqual((sampler / 'ModoOpenQmc.isph').read_text(encoding='utf-8'), (PORT / 'modo_openqmc.isph').read_text(encoding='utf-8'))
        for name in ('IntegratorSample.h', 'SequenceID.isph', 'Sampling.ispc', 'Sampler.cc'):
            self.assertIn('tools/port_openqmc.py', (sampler / name).read_text(encoding='utf-8'), name)
        integrator = sampler.parent / 'integrator'
        for name in ('PathIntegratorUtil.cc', 'PathIntegratorUtil.ispc', 'VolumeEmissionBsdfSampler.h', 'VolumeEmissionLightSampler.h',
                     'VolumeScatterEventSampler.h', 'VolumeScatteringSampler.h'):
            self.assertIn('tools/port_openqmc.py', (integrator / name).read_text(encoding='utf-8'), name)


if __name__ == '__main__':
    unittest.main()
