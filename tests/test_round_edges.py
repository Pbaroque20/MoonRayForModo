# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rounded edges from Modo's materials (kit round_edges.py, rounding/round_core.h): the sharp edges of each rounding mesh
turn the shading normal as across a circular fillet, in MoonRay, XPU2 and MoonLightIPR. The user's choice, 2026-12-09:
the edges themselves (exact at any scale), with small distance fields only where rounding meshes cross (not yet)."""
import os
import pathlib
import subprocess
import sys
import tempfile
import types
import unittest

for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'kit/MoonRayForModo/python')]
import check_moonlightipr_session as fixture  # noqa: E402
from moonray_modo import round_edges  # noqa: E402

COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
CHECK = r'''
// Checks of round_core.h's virtual fillets: a cube's top edge along z at x = 1, y = 1 (top +y, side +x), width 0.1,
// so its fillet is a cylinder of radius 0.1 about (0.9, 0.9); and a concave corner (floor +y at x > 0, wall +x at x = 0).
#include <cmath>
#include <cstdio>
#include "round_core.h"
using namespace rnde;
int bad = 0;
static void expect(const char* what, bool ok) { std::printf("%-44s %s\n", what, ok ? "ok" : "BAD"); bad += !ok; }
int main() {
    Scene s;
    if (!s.read("mesh cube 1\ne 1 1 -1 1 1 1  0 1 0  1 0 0  0.1  0.9 0.9 -1  0.1 1\n"
                "mesh room 1\ne 0 0 -1 0 0 1  0 1 0  1 0 0  0.1  0.1 0.1 -1  0.1 0\n")) return 9;
    const Grid& cube = s.grids[s.byName["cube"]];
    const Grid& room = s.grids[s.byName["room"]];
    auto run = [&](const Grid& g, float ox, float oy, float dx, float dy, float tHard, float& t, float n[3]) {
        const float l = std::sqrt(dx * dx + dy * dy);
        const float o[3] = {ox, oy, 0}, d[3] = {dx / l, dy / l, 0};
        return virtualHit(g, s.edges.data(), s.corners.data(), s.cells.data(), s.list.data(), o, d, tHard, t, n);
    };
    float t, n[3];
    // Straight down at x = 0.97: the top met at y = 1 (t 1); the fillet at y = 0.9 + sqrt(0.01 - 0.07^2).
    int r = run(cube, 0.97f, 2.0f, 0, -1, 1.0f, t, n);
    const float y = 0.9f + std::sqrt(0.01f - 0.0049f);
    expect("down near the edge meets the fillet", r == VirtualHit && std::fabs(t - (2.0f - y)) < 1e-4f);
    expect("its normal is radial", std::fabs(n[0] - 0.7f) < 1e-3f && std::fabs(n[1] - (y - 0.9f) / 0.1f) < 1e-3f);
    // Straight down away from the edge (x = 0.5): the hit as it is.
    expect("down away from the edge is the face", run(cube, 0.5f, 2.0f, 0, -1, 1.0f, t, n) == VirtualNone);
    // From the side at y = 0.995, toward -x: the side met at x = 1 (t 1); the fillet further in.
    r = run(cube, 2.0f, 0.995f, -1, 0, 1.0f, t, n);
    expect("from the side meets the fillet", r == VirtualHit && std::fabs(t - 1.0688f) < 1e-3f && n[1] > n[0] && n[0] > 0.0f);
    // Grazing the corner: x + y = 1.99, up and to the left, meets the side at y = 0.99 (t = 0.5 * sqrt(2)): its line
    // passes 0.134 from the fillet's axis, past its radius: through the air the fillet leaves.
    r = run(cube, 1.5f, 0.49f, -1, 1, 0.5f * std::sqrt(2.0f), t, n);
    expect("grazing the cut-away corner passes", r == VirtualPass);
    // Concave: a ray straight down at x = 0.03 meets the floor at y = 0 (t 1); the fillet fills the corner above it.
    r = run(room, 0.03f, 1.0f, 0, -1, 1.0f, t, n);
    expect("down into a concave corner meets the fillet first", r == VirtualHit && t < 1.0f && n[0] > 0.0f && n[1] > 0.0f);
    expect("down on the floor past the width is the floor", run(room, 0.5f, 1.0f, 0, -1, 1.0f, t, n) == VirtualNone);
    std::printf("%d\n", bad);
    return bad;
}
'''


def rounding(scene, width=0.05, same=False):
    for tag in ('red', 'blue'):
        scene['materials'][tag] = dict(scene['materials'][tag], round_edge_width=width, round_edge_angle=40.0, round_edge_same_surface=same)
    return scene


class Kit(unittest.TestCase):
    def test_a_cubes_twelve_edges_in_world_space(self):
        scene = rounding(fixture.snapshot())
        cube = next(m for m in scene['meshes'] if m['identity'] == 'cube')
        edges = round_edges.sharp_edges(cube, scene['materials'])
        self.assertEqual(len(edges), 12)
        # The fixture's cube: at (2.3, .8, 0), scaled .8: its corners at 1.5 and 3.1, 0 and 1.6, -.8 and .8.
        xs = {round(v, 6) for a, b, *_ in edges for v in (a[0], b[0])}
        self.assertEqual(xs, {1.5, 3.1})
        self.assertTrue(all(abs(sum(c * c for c in e[2]) - 1) < 1e-9 for e in edges))
        # Each fillet cuts its convex corner away: its axis a width in from both faces.
        self.assertTrue(all(e[7] and abs(e[6] - 0.05) < 1e-9 for e in edges))

    def test_same_surface_only_and_the_angle(self):
        scene = rounding(fixture.snapshot(), same=True)
        cube = next(m for m in scene['meshes'] if m['identity'] == 'cube')
        self.assertEqual(len(round_edges.sharp_edges(cube, scene['materials'])), 4)  # the cube's red/blue edges stay sharp
        scene = rounding(fixture.snapshot())
        for tag in ('red', 'blue'):
            scene['materials'][tag]['round_edge_angle'] = 100.0  # 90 degree edges round at 89, not at 100 (Modo's)
        self.assertEqual(round_edges.sharp_edges(cube, scene['materials']), [])

    def test_a_mesh_as_modo_captures_it(self):
        # Found with a cube Modo made (tools/probe_cl_round_textured.py): its polygons tagged "Default", which has no
        # material of its own (the base material ''), and its object setting Subdivide on while object overrides are
        # off (it renders as polygons). Both round.
        scene = fixture.snapshot()
        scene['materials'][''] = dict(scene['materials'][''], round_edge_width=0.05, round_edge_angle=40.0)
        cube = dict(next(m for m in scene['meshes'] if m['identity'] == 'cube'), face_materials=['Default'] * 6,
                    geometry_settings={'subdivision': True, 'override': False}, subdivision=False)
        edges, corners = round_edges.rounded(cube, scene['materials'])
        self.assertEqual((len(edges), len(corners)), (12, 8))
        self.assertEqual(round_edges.rounded(dict(cube, subdivision=True), scene['materials']), ([], []))

    def test_the_object_tab_rounds_the_whole_mesh(self):
        # The user, 2026-12-09: "the rounded edges option should be in the moonray object tab". Over its materials'.
        from moonray_modo import options
        self.assertEqual(options.OBJECT['round_width'][0], 0.0)
        scene = fixture.snapshot()
        cube = next(m for m in scene['meshes'] if m['identity'] == 'cube')
        self.assertEqual(round_edges.rounded(cube, scene['materials']), ([], []))
        held = dict(cube, geometry_settings=options.object_values({'round_width': 0.04}))
        edges, corners = round_edges.rounded(held, scene['materials'])
        self.assertEqual((len(edges), len(corners)), (12, 8))
        self.assertTrue(all(abs(e[4] - 0.04) < 1e-12 for e in edges))
        same = dict(cube, geometry_settings=options.object_values({'round_width': 0.04, 'round_same_surface': True}))
        self.assertEqual(len(round_edges.rounded(same, scene['materials'])[0]), 4)  # the red/blue edges stay sharp
        layout = (ROOT / 'kit/MoonRayForModo/layout.cfg').read_text(encoding='utf-8')
        self.assertIn('cmd moonray.object.round_width ?', layout)

    def test_no_rounding_material_no_edges(self):
        scene = fixture.snapshot()
        self.assertEqual(round_edges.description(scene, {'cube': ['/modo/mesh/2']}), '')

    def test_the_description_names_the_meshes(self):
        text = round_edges.description(rounding(fixture.snapshot()), {'cube': ['/modo/mesh/2', '/modo/mesh/3']})
        self.assertEqual([line for line in text.splitlines() if line.startswith('mesh')], ['mesh /modo/mesh/2 20', 'mesh /modo/mesh/3 20'])
        self.assertTrue(all(len(line.split()) == 19 for line in text.splitlines() if line.startswith('e ')))
        # Its eight corners, each a sphere tangent to its three faces.
        self.assertEqual(len([line for line in text.splitlines() if line.startswith('k ')]), 16)


class Engines(unittest.TestCase):
    @unittest.skipUnless(COMPILER.is_file(), 'Native compiler required')
    def test_rays_meet_the_virtual_fillet(self):
        env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
        with tempfile.TemporaryDirectory() as folder:
            source, exe = pathlib.Path(folder) / 'check.cpp', pathlib.Path(folder) / 'check.exe'
            source.write_text(CHECK, encoding='utf-8')
            built = subprocess.run([str(COMPILER), '-std=c++17', '-I', str(ROOT / 'rounding'), str(source), '-o', str(exe)],
                                   capture_output=True, text=True, env=env)
            self.assertEqual(built.returncode, 0, built.stderr[-2000:])
            self.assertEqual(subprocess.run([str(exe)], capture_output=True, text=True, env=env).stdout.strip().splitlines()[-1], '0')

    def test_every_engine_reads_the_edges(self):
        read = lambda path: (ROOT / path).read_text(encoding='utf-8')
        self.assertIn('modoRoundEdgesUpdate(mRdlSceneContext, mRdlLayer);', read('tools/port_round_edges.py'))
        self.assertIn('#include "round_core.h"', read('tools/port_round_edges.py'))
        self.assertIn('"${ROOT}/rounding"', read('native-port/CMakeLists.txt'))
        self.assertIn('"/modo/round_edges"', read('xpu2/interactive/cpu_scene.h'))
        # XPU2: hits moved onto fillets and shaded with their normals on both lanes, cut-away corners passed.
        self.assertIn('roundedge::onFillet(params.rounds, ray, h, n);', read('xpu2/interactive/async_gpu_device.h'))
        self.assertIn('roundedge::shadeFillet(params.rounds, h.geom, way, st);', read('xpu2/interactive/async_gpu_device.h'))
        self.assertIn('roundedge::fillet(params.rounds, geom, o, d, optixGetRayTmax(), tv, n) == rnde::VirtualPass', read('xpu2/interactive/async_gpu.cu'))
        self.assertIn('roundedge::onFillet(roundTables(), ray, out, n);', read('xpu2/interactive/async_cpu.h'))
        # MoonRay: the Embree filter and the hit moved where it is made ready for shading.
        self.assertIn('modoRoundFilter', read('tools/port_round_edges.py'))
        self.assertIn("'../../rounding/round_core.h', 'round_xpu2.h'", read('xpu2/interactive/build_async.py'))
        self.assertIn('renderer.setRoundEdges(rounds);', read('moonlightipr/session/scene_loader.cpp'))
        self.assertIn('rnde::virtualHit(', read('moonlightipr/src/device/kernel.cu'))

    def test_it_is_a_source_override(self):
        read = lambda path: (ROOT / path).read_text(encoding='utf-8')
        self.assertIn("'round_edges': (True, bool)", read('kit/MoonRayForModo/python/moonray_modo/preferences.py'))
        self.assertIn("env['MOONRAY_MODO_ROUND_EDGES'] = '1' if round_edges() else '0'", read('kit/MoonRayForModo/python/moonray_modo/native.py'))
        self.assertIn('moonray.pref.roundEdges', read('kit/MoonRayForModo/preferences.cfg'))
        self.assertIn('modoSourceOverride("MOONRAY_MODO_ROUND_EDGES")', read('xpu2/interactive/cpu_scene.h'))


if __name__ == '__main__':
    unittest.main()
