# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The MoonRay Source Override "Open meshes refract alike from both sides" (MOONRAY_MODO_OPEN_MESH_REFRACTION). MoonRay
takes a hit on a surface's back as light leaving the solid it closes; an open mesh closes none, so a flipped plane
refracted otherwise than its twin and a mosquito's wing was dark from one side (the user, 2026-12-11). With it on, a mesh
with an edge one face alone borders takes its index of refraction as thin geometry does, from either side; whether a hit
is entering stays as MoonRay has it, so a Two Sided map, fuzz, coats, render booleans and subsurface still tell the back
from the front: in MoonRay (tools/port_open_mesh_refraction.py), XPU2 (cpu::openSurface) and
MoonLightIPR (openSurfaceOf). Off, MoonRay as its source has it."""
import subprocess
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo'
sys.path.insert(0, str(KIT / 'python'))
from moonray_modo import native  # noqa: E402


def text(relative):
    return (ROOT / relative).read_text(encoding='utf-8')


class Switch(unittest.TestCase):
    def test_a_source_override_on_by_default(self):
        # Off by default since 0.6.3.2: two-surface glass with no rim (car windows) turned to mirrors with it on.
        # Stored under a new name since 0.6.3.2, so that 0.6.3's stored "on" no longer holds; the old one let go.
        prefs = text('kit/MoonRayForModo/python/moonray_modo/preferences.py')
        self.assertIn("'open_sheet_refraction': (False, bool)", prefs)
        self.assertNotIn("'open_mesh_refraction': (", prefs)
        self.assertIn("'xpu2_motion', 'open_mesh_refraction'):", prefs)
        self.assertIn("return _switch('open_sheet_refraction', 'MOONRAY_MODO_OPEN_MESH_REFRACTION', default=False)",
                      text('kit/MoonRayForModo/python/moonray_modo/native.py'))
        self.assertIn("lx.bless(switch('open_sheet_refraction'),'moonray.pref.openMeshRefraction')",
                      text('kit/MoonRayForModo/lxserv/moonray_preferences.py'))
        page = text('kit/MoonRayForModo/preferences.cfg')
        self.assertIn('cmd moonray.pref.openMeshRefraction ?', page)
        self.assertIn('Open meshes refract alike from both sides', page)
        # In the Source Overrides section, beside the other glass switches.
        self.assertLess(page.index('cmd moonray.pref.thinGlassShadows ?'), page.index('cmd moonray.pref.openMeshRefraction ?'))

    def test_engines_read_it_as_they_start(self):
        for on in (True, False):
            with mock.patch.object(native, 'open_mesh_refraction', return_value=on):
                self.assertEqual(native.environment(KIT)['MOONRAY_MODO_OPEN_MESH_REFRACTION'], '1' if on else '0')
                # A session started with it otherwise is started again.
                self.assertIn(on, native.source_switches())
        session = text('kit/MoonRayForModo/python/moonray_modo/moonlightipr_session.py')
        self.assertIn("env.insert('MOONRAY_MODO_OPEN_MESH_REFRACTION'", session)
        self.assertIn('native.open_mesh_refraction() != self.open_refraction', session)

    def test_unset_reads_as_on_in_every_engine(self):
        port = text('tools/port_open_mesh_refraction.py')
        self.assertIn('std::getenv("MOONRAY_MODO_OPEN_MESH_REFRACTION")', port)
        self.assertIn("return !value || value[0] != '0';", port)
        self.assertIn('modoSourceOverride("MOONRAY_MODO_OPEN_MESH_REFRACTION")', text('xpu2/interactive/cpu_scene.h'))
        renderer = text('moonlightipr/src/renderer.cpp')
        self.assertIn('std::getenv("MOONRAY_MODO_OPEN_MESH_REFRACTION")', renderer)
        self.assertIn("return !value || value[0] != '0';", renderer)


class Engines(unittest.TestCase):
    def test_moonray_patch_applied_once(self):
        result = subprocess.run([sys.executable, str(ROOT / 'tools/port_open_mesh_refraction.py')],
                                capture_output=True, text=True, check=True)
        self.assertIn('already applied', result.stdout)
        lib = 'upstream/openmoonray/moonray/moonray/lib/rendering/'
        init = text(lib + 'geom/IntersectionInit.cc')
        # Entering is MoonRay's own; the hit carries the mesh's flag alone.
        self.assertIn('isect.setModoOpenSurface(primPtr->mModoOpenSurface);', init)
        self.assertNotIn('isect.setIsEntering(primPtr->mModoOpenSurface);', init)
        self.assertIn('isect.setIsEntering(false);', init)
        self.assertIn('geomMesh.mModoOpenSurface = geom::internal::modoOpenSurface(mesh);', text(lib + 'rt/EmbreeAccelerator.cc'))
        # Read only where the index of refraction is chosen, in scalar and vector shading alike.
        self.assertEqual(text(lib + 'shading/Ior.h').count('isThinGeometry = isThinGeometry || state.isModoOpenSurface();'), 2)
        self.assertIn('Flags_get(state.mFlags, INTERSECTION_FLAGS_MODO_OPEN_SURFACE)', text(lib + 'shading/ispc/Ior.isph'))
        self.assertIn('ModoOpenSurface         = 1 << 12', text(lib + 'shading/Intersection.h'))
        self.assertIn('INTERSECTION_FLAGS_MODO_OPEN_SURFACE           = 1 <<12', text(lib + 'shading/ispc/Intersection.isph'))

    def test_xpu2_refracts_open_meshes_alike(self):
        shade = text('xpu2/interactive/shade_material.h')
        self.assertIn('st.openSurface = m.openSurface;', shade)
        self.assertNotIn('st.entering = front || m.openSurface;', shade)
        self.assertIn('thin = thin || st.openSurface;', text('xpu2/interactive/shade_state.h'))
        cpu = text('xpu2/interactive/async_cpu.h')
        self.assertIn('cpu::openSurface(m);  // worked out here', cpu)
        self.assertEqual(cpu.count('attributes.openSurface = cpu::openSurface(data);'), 3)
        self.assertIn('attributes.openSurface = cpu::openSurface(m);', text('xpu2/interactive/async_gpu.h'))
        scene = text('xpu2/interactive/cpu_scene.h')
        # Vertices told apart by place, so a split at a seam opens nothing; worked out once. The questions themselves:
        # open_surface.h, tried in test_xpu2_open_surface.
        self.assertIn('mutable signed char openCached=-1;', scene)
        self.assertIn('openmesh::sheet(m.positions,m.triangles)&&openmesh::border(m.positions,m.triangles);', scene)

    def test_moonlightipr_bends_the_back_as_the_front(self):
        kernel = text('moonlightipr/src/device/kernel.cu')
        self.assertIn('if (inside && surface.transmission > 0.0f && !surface.thin && !hit.openSurface) {', kernel)
        self.assertIn('const bool inside = dot(hit.ng, toViewer) < 0.0f;', kernel)
        self.assertIn('const bool entering = dot(hit.ng, direction) < 0.0f;', kernel)
        self.assertIn('hit->openSurface = mesh.openSurface;', kernel)
        self.assertIn('unsigned openSurface;', text('moonlightipr/src/device/shared.h'))
        renderer = text('moonlightipr/src/renderer.cpp')
        self.assertIn('mesh->openSurface = openSurfaceOf(desc.positions, desc.vertexCount, desc.indices, desc.triangleCount);', renderer)
        self.assertIn('entry.openSurface = mesh->openSurface ? 1u : 0u;', renderer)

    def test_only_sheets_count_as_open(self):
        # A glass ball open at its poles (the booleans test scene's) or a room missing a wall is a solid: only a mesh that
        # encloses next to nothing for its area is a sheet, by one rule in all three engines.
        self.assertIn('std::fabs(volume) < 0.04 * area * std::sqrt(area)', text('xpu2/interactive/open_surface.h'))
        self.assertIn('std::fabs(volume) < 0.04 * area * std::sqrt(area)', text('tools/port_open_mesh_refraction.py'))
        self.assertIn('std::fabs(volume) < 0.04 * area * std::sqrt(area)', text('moonlightipr/src/renderer.cpp'))


if __name__ == '__main__':
    unittest.main()
