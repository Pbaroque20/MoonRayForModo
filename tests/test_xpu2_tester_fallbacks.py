# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Two of a tester's XPU2 fallbacks (2026-12-14): "XPU2 left this scene to MoonRay XPU: Invalid volume quality", and
"... OptiX's shader cache no longer holds XPU2's GPU programs"."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
XPU2 = ROOT / 'xpu2/interactive'


def read(name):
    return (XPU2 / name).read_text(encoding='utf-8')


class VolumeQuality(unittest.TestCase):
    def test_zero_is_taken_as_moonray_takes_it(self):
        # MoonRay: 1 / max(1e-5, quality). The kit's Quality fields go down to 0, which XPU2 refused.
        moonray = (ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/pbr/integrator/PathIntegrator.cc')
        if moonray.is_file():
            self.assertIn('mInvVolumeQuality = 1.0f / scene_rdl2::math::max(1e-5f, params.mIntegratorVolumeQuality);',
                          moonray.read_text(encoding='utf-8'))
        scene = read('cpu_scene.h')
        self.assertIn('plan->volumeQuality=std::max(1e-5f,q);plan->volumeShadowQuality=std::max(1e-5f,sq);', scene)
        self.assertNotIn('q>0.0f&&std::isfinite(sq)&&sq>0.0f', scene)
        options = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/options.py').read_text(encoding='utf-8')
        self.assertIn("'volume_quality': (0.5, 0.0, 1.0, 'Volume quality'),", options)


class ShaderCache(unittest.TestCase):
    def test_xpu2_keeps_its_programs_in_a_cache_of_its_own(self):
        # OptiX's shared cache lets the least recently used programs go once all of the machine's OptiX programs fill it.
        lane = read('async_gpu.h')
        self.assertIn('inline std::string optixCacheFolder() {', lane)
        self.assertIn('"\\\\MoonRayForModo\\\\xpu2-optix-cache"', lane)
        context = lane[lane.index('ox(optixDeviceContextCreate(driver.context, &context, &optix_));'):]
        context = context[:context.index('OptixModule modules[ModuleCount]{};')]
        self.assertIn('optixDeviceContextSetCacheLocation(optix_, optixCacheFolder().c_str()) == OPTIX_SUCCESS', context)
        self.assertIn('optixDeviceContextSetCacheDatabaseSizes(optix_, size_t(2) << 30, size_t(4) << 30);', context)
        # A folder that cannot be made turns OptiX's cache off: the shared one again, and on.
        self.assertIn('optixDeviceContextSetCacheEnabled(optix_, 1);', context)
        # OPTIX_CACHE_PATH (tests, tools) still chooses.
        self.assertIn('std::getenv("OPTIX_CACHE_PATH")', lane[lane.index('inline std::string optixCacheFolder() {'):])

    def test_a_mark_names_the_cache_its_programs_went_into(self):
        session = read('xpu2_session.cc')
        stamp = session[session.index('ShaderStamp shaderStamp(const Programs& p) {'):]
        stamp = stamp[:stamp.index('stamp.programs = h;')]
        self.assertIn('const std::string cache = async::optixCacheFolder();', stamp)
        self.assertNotIn('a new graphics driver?', session)
        self.assertTrue(re.search(r'fallback\("XPU2\'s shader cache no longer holds its GPU programs', session))

    def test_the_guard_is_told_at_once(self):
        # It waits a minute for the programs and is joined once they are loaded: looking every 0.1 s, it held every start up.
        session = read('xpu2_session.cc')
        guard = session[session.index('        std::thread guard([&] {'):]
        guard = guard[:guard.index('        });')]
        self.assertIn('if (loadedNow.wait_for(lock, std::chrono::seconds(60), [&] { return loaded; })) return;', guard)
        self.assertNotIn('sleep_for', guard)
        self.assertEqual(session.count('guardDone();'), 2)  # loaded, and where that failed


if __name__ == '__main__':
    unittest.main()
