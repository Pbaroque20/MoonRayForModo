# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A matte shadow catcher (a MoonRay Object's Make as Shadow Catcher) shows what the camera would see past it, darkened
by the shadows on it, rather than black: MoonRay (tools/port_shadow_catcher.py), XPU2 and MoonLightIPR alike."""
import pathlib
import sys
import unittest

import native_patches

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
sys.path.insert(0, str(ROOT / 'tools'))


def text(path):
    return (ROOT / path).read_text(encoding='utf-8')


class ShadowCatcherBackgroundTests(unittest.TestCase):
    def test_object_catcher_is_a_matte(self):
        from moonray_modo import backplate, native
        held = native.shadow_catcher_runtime
        native.shadow_catcher_runtime = lambda *a, **k: True
        try:
            scene = {'meshes': [{'name': 'Ground', 'identity': 'g', 'vertices': [[0, 0, 0], [1, 0, 0], [1, 0, 1]], 'faces': [[0, 1, 2]],
                                 'material': 'm', 'geometry_settings': {'shadow_catcher': True, 'shadow_strength': 0.5}}]}
            backplate.catchers(scene, [])
        finally:
            native.shadow_catcher_runtime = held
        material = scene['materials'][scene['meshes'][0]['material']]
        self.assertEqual(material['shadow_catcher'], {'strength': 0.5, 'matte': True})

    def test_moonray_port_shows_the_background(self):
        import port_glass_alpha as glass
        import port_shadow_catcher as port
        self.assertIn('modoCatcherBackground(', port.BACKGROUND_HELPER)
        self.assertIn('LPE_EVENT_SCATTERING_TYPE_STRAIGHT', port.BACKGROUND_HELPER)
        self.assertIn('modoCatcherLpe(pbrTls, rays[slot], bgLpe', port.SHARE_HELPERS)
        self.assertIn('modoMatteCatcherAt(isect)', port.KEEP_NEW)
        # Scalar: the camera-visible lights past the hit, through the camera's straight event in the outputs.
        self.assertIn('intersectVisibleLight(modoPast', port.PRIMARY_NEW)
        self.assertIn('straightEventTransition', port.PRIMARY_NEW)
        # The sources built are those the ports write (where they are checked out): the catcher's camera code as
        # tools/port_glass_alpha.py, which runs after it, leaves it.
        block = glass.patch_text('catcher', port.CATCHER_BLOCK, glass.CATCHER_EDITS['pbr/integrator/PathIntegratorBundled.ispc'][:2])
        helper = port.BACKGROUND_HELPER.split('void\nintegrateBundled(')[0]   # glass's helper goes in after it
        for name, block in (('PathIntegratorBundled.ispc', helper), ('PathIntegratorBundled.ispc', block),
                            ('PathIntegratorMultiSampler.ispc', port.SHARE_HELPERS), ('PathIntegratorMultiSampler.ispc', port.KEEP_NEW),
                            ('PathIntegrator.cc', port.PRIMARY_NEW)):
            source = port.RENDERING / 'pbr/integrator' / name
            if source.exists():
                self.assertIn(block, source.read_bytes().decode('utf-8').replace('\r\n', '\n'), name)

    def test_seen_through_glass(self):
        # A matte seen through glass alone: in tools/port_glass_alpha.py, which runs after the catcher's port and
        # anchors on its code; the same in XPU2 and MoonLightIPR.
        import port_glass_alpha as glass
        import port_shadow_catcher as catcher
        self.assertIn(glass.CATCHER_DEPTH_OLD, catcher.CATCHER_BLOCK)
        self.assertIn(glass.CATCHER_ALPHA_OLD, catcher.CATCHER_BLOCK)
        self.assertIn(glass.SHARE_SCALE_OLD, catcher.SHARE_CALL)
        self.assertIn(glass.SCALAR_SEES_OLD, catcher.RECURSE_SAMPLE_NEW)
        self.assertIn(glass.SCALAR_ALPHA_OLD, catcher.RECURSE_SAMPLE_NEW)
        self.assertIn('rs->mPathVertex.modoSeeThrough != 0', glass.CATCHER_DEPTH_NEW)
        self.assertIn('modoTakeAlpha(pbrTls, *rs, -reduceTransparency(pv.pathThroughput) * (1.f - modoCatcher))', glass.CATCHER_ALPHA_NEW)
        self.assertIn('modoSeenThrough() += reduceTransparency(pv.pathThroughput) * (1.f - strength * (1.f - part))',
                      glass.SCALAR_ALPHA_NEW)
        for name in glass.CATCHER_EDITS:
            self.assertIn(name, glass.EDITS)
        integrator = text('xpu2/interactive/async_integrator.h')
        self.assertIn('const bool catcherThrough = catcherMatte && pv.depth > 0 && pv.seeThrough;', integrator)
        self.assertIn('catcherAlpha = -catcher * catcherAlphaScale * part;', integrator)
        kernel = text('moonlightipr/src/device/kernel.cu')
        self.assertIn('const bool throughGlass = !camera && matte && seeThrough && depth > 0;', kernel)

    def test_moonlightipr_catcher_share_is_called_once(self):
        # catcherShare (a whole direct-light pass) and catcherBackground at one place each in the path loop: inlined
        # into each case they doubled the kernel and made OptiX's first compile of it take minutes.
        # Counted with their definitions; catcherShare once more for the alpha (__raygen__aovs).
        kernel = text('moonlightipr/src/device/kernel.cu')
        self.assertEqual(kernel.count('catcherShare('), 3)
        self.assertEqual(kernel.count('catcherBackground('), 2)

    def test_seen_in_reflections(self):
        # A matte reached by any other ray past the camera: what that ray's kind sees of the lights past it, the alpha
        # left as it is; in all three engines.
        import port_shadow_catcher as catcher
        self.assertIn('if (rayDepth > 0 && !modoMatte) {', catcher.CATCHER_BLOCK)
        self.assertIn('transparency = rayDepth > 0 ? 0.f : 1.f - modoCatcher;', catcher.CATCHER_BLOCK)
        self.assertIn('lobeTypeToRayMask(rs.mPathVertex.lobeType)', catcher.BACKGROUND_HELPER)
        self.assertIn('ray.ext.depth == 0 ? pv.pathPixelWeight : 0.f', catcher.SHARE_CALL)
        self.assertIn('lobeTypeToRayMask(pv.lobeType)', catcher.RECURSE_SAMPLE_NEW)
        integrator = text('xpu2/interactive/async_integrator.h')
        self.assertIn('lightsPastRadiance(c, root, backend, backend.lightSet(hit.geom), rayMask(pv.lobeType)', integrator)
        kernel = text('moonlightipr/src/device/kernel.cu')
        self.assertIn('catcherPastBackground(hit.p, direction, seen, sharp, glossyShare, cameFrom)', kernel)

    def test_moonlightipr_means_start_afresh(self):
        # The first sample of a running mean replaces what the buffer held (a NaN left by a former allocation stayed).
        vec = text('moonlightipr/src/device/vec.h')
        self.assertIn('return weight >= 1.0f ? value : lerp(held, value, weight);', vec)
        kernel = text('moonlightipr/src/device/kernel.cu')
        self.assertNotIn('const float3 b = lerp(', kernel)
        self.assertIn('const float3 b = runningMean(', kernel)

    def test_patch_exported(self):
        patch = native_patches.text('moonray')
        self.assertTrue('modoCatcherBackground' in patch and 'modoMatteCatcherAt' in patch and 'modoTakeAlpha' in patch,
                        'MoonRay\'s patches lack the shadow catcher\'s background (patches/native-windows/features)')

    def test_xpu2_and_moonlightipr_show_the_background(self):
        integrator = text('xpu2/interactive/async_integrator.h')
        self.assertIn('catcherShown = pv.T * visibleLightRadiance(c, root, backend, hit.point', integrator)
        self.assertIn('aov::lpeStraight(at, pv.lpe), aov::LpeLight', integrator)
        self.assertIn('lobeLpe[0] = catcherLpe;', integrator)
        kernel = text('moonlightipr/src/device/kernel.cu')
        self.assertIn('ML_INLINE float3 catcherBackground(', kernel)
        self.assertIn('behind = catcherBackground(hit.p, direction, seenLight);', kernel)


if __name__ == '__main__':
    unittest.main()
