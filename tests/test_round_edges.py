# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Rounded edges from each object's MoonRay tab (kit round_edges.py, rounding/round_core.h): the sharp edges of each rounding mesh
turn the normals as across a circular fillet, in MoonRay, XPU2 and MoonLightIPR, as shading (the user's choice,
2026-12-12: perceptual, cheap, for textures and n-gons), the rays leaving the turned side clear of the hard corner."""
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
// Checks of round_core.h's rounding as shading (bend): a cube's top edge along z at x = 1, y = 1 (top +y, side +x),
// width 0.1, so its fillet is a cylinder of radius 0.1 about (0.9, 0.9); a concave corner (floor +y at x > 0, wall +x at
// x = 0); the cube's edge in two pieces split at z = 0; and a mesh that lets light through.
#include <cmath>
#include <cstdio>
#include "round_core.h"
using namespace rnde;
int bad = 0;
static void expect(const char* what, bool ok) { std::printf("%-56s %s\n", what, ok ? "ok" : "BAD"); bad += !ok; }
int main() {
    Scene s;
    if (!s.read("mesh cube 1\ne 1 1 -1 1 1 1  0 1 0  1 0 0  0.1  0.9 0.9 -1  0.1 1\n"
                "mesh room 1\ne 0 0 -1 0 0 1  0 1 0  1 0 0  0.1  0.1 0.1 -1  0.1 0\n"
                "mesh split 2\ne 1 1 -1 1 1 0  0 1 0  1 0 0  0.1  0.9 0.9 -1  0.1 1\nm 0 0 1  0 0 -1\n"
                "e 1 1 0 1 1 1  0 1 0  1 0 0  0.1  0.9 0.9 0  0.1 1\nm 0 0 1  0 0 -1\n"
                "mesh glass 1\nthrough\ne 1 1 -1 1 1 1  0 1 0  1 0 0  0.1  0.9 0.9 -1  0.1 1\n")) {
        std::printf("%s\n", s.error.c_str());
        return 9;
    }
    auto bendAt = [&](const char* mesh, float x, float y, float z, float gx, float gy, float gz, float n[3], float& lift) {
        const Grid& g = s.grids[s.byName[mesh]];
        const float p[3] = {x, y, z}, ng[3] = {gx, gy, gz};
        float turn[3];
        const bool turned = bend(g, s.edges.data(), s.corners.data(), s.cells.data(), s.list.data(), p, ng, turn, lift);
        const float m[3] = {ng[0] + turn[0], ng[1] + turn[1], ng[2] + turn[2]};
        const float l = std::sqrt(m[0] * m[0] + m[1] * m[1] + m[2] * m[2]);
        for (int k = 0; k < 3; ++k) n[k] = m[k] / l;
        return turned;
    };
    float n[3], lift = 0.0f;
    // Halfway into the width on the top: turned toward the side by atan(1/2), as the fillet there.
    bool t = bendAt("cube", 0.95f, 1, 0, 0, 1, 0, n, lift);
    expect("halfway in, turned as the fillet there", t && std::fabs(n[0] - 0.4472f) < 1e-3f && std::fabs(n[1] - 0.8944f) < 1e-3f);
    expect("its rays start on the plane through the edge", std::fabs(lift - 0.02236f) < 1e-4f);
    // From there, lifted: no ray on the turned side passes through the corner (x < 1, y < 1); unlifted, some do.
    for (int lifted = 1; lifted >= 0; --lifted) {
        int into = 0;
        for (int i = 0; i < 720; ++i) {
            const float a = 6.2831853f * (i + 0.5f) / 720.0f, d[2] = {std::cos(a), std::sin(a)};
            if (d[0] * n[0] + d[1] * n[1] <= 1e-3f) continue;
            const float up = lifted ? lift : 1e-4f, q[2] = {0.95f + up * n[0], 1.0f + up * n[1]};
            bool in = false;
            for (int k = 1; k <= 400 && !in; ++k) {
                const float x = q[0] + 0.001f * k * d[0], y = q[1] + 0.001f * k * d[1];
                in = x < 0.9995f && y < 0.9995f && x > 0.0f && y > 0.0f;
            }
            into += in;
        }
        expect(lifted ? "lifted, no ray on the turned side meets the corner" : "(unlifted, rays on the turned side do)",
               lifted ? into == 0 : into > 0);
    }
    expect("away from the edge, as it is", !bendAt("cube", 0.5f, 1, 0, 0, 1, 0, n, lift));
    t = bendAt("cube", 1, 0.95f, 0, 1, 0, 0, n, lift);
    expect("the side near the edge turns up", t && n[1] > 0.4f && n[0] > 0.8f);
    t = bendAt("cube", 0.95f, 1, 0, 0, -1, 0, n, lift);
    expect("met from inside, turned the other way", t && n[0] < -0.4f && n[1] < -0.8f);
    expect("met from inside, not lifted", lift == 0.0f);
    t = bendAt("room", 0.05f, 0, 0, 0, 1, 0, n, lift);
    expect("a concave corner turns the floor away from the wall", t && n[0] > 0.4f && n[1] > 0.8f);
    expect("a concave corner is not lifted", lift == 0.0f);
    float once[3];
    bendAt("cube", 0.95f, 1, 0, 0, 1, 0, once, lift);
    t = bendAt("split", 0.95f, 1, 0, 0, 1, 0, n, lift);
    expect("where two pieces of a line meet, turned once", t && std::fabs(n[0] - once[0]) < 1e-4f && std::fabs(n[1] - once[1]) < 1e-4f);
    expect("'through' marks the mesh that lets light through", s.through.count("glass") == 1 && s.through.count("cube") == 0);
    std::printf("%d\n", bad);
    return bad;
}
'''


def rounding(scene, width=0.05, same=False, angle=40.0):
    # The object's MoonRay tab: Modo's materials' Rounded Edge Width is not read (his choice, 2026-12-11).
    for mesh in scene['meshes']:
        mesh['geometry_settings'] = dict(mesh.get('geometry_settings') or {}, round_width=width, round_angle=angle, round_same_surface=same)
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
        scene = rounding(fixture.snapshot(), angle=100.0)  # 90 degree edges round at 89, not at 100 (Modo's)
        cube = next(m for m in scene['meshes'] if m['identity'] == 'cube')
        self.assertEqual(round_edges.sharp_edges(cube, scene['materials']), [])

    def test_a_mesh_as_modo_captures_it(self):
        # Found with a cube Modo made (tools/probe_cl_round_textured.py): its polygons tagged "Default", which has no
        # material of its own (the base material ''), and its object setting Subdivide on while object overrides are
        # off (it renders as polygons). Both round.
        scene = fixture.snapshot()
        cube = dict(next(m for m in scene['meshes'] if m['identity'] == 'cube'), face_materials=['Default'] * 6,
                    geometry_settings={'subdivision': True, 'override': False, 'round_width': 0.05}, subdivision=False)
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

    def test_the_object_tab_survives_the_scene_setup(self):
        # The user, 2026-12-10: "the moonray tab for rounded edge width/angle, and round same surface only don't work".
        # scene_setup cleared every object's tab settings without object overrides, the rounding with them, before
        # round_edges read them; they need no overrides, so they are kept where the width is set, and nothing else is.
        from moonray_modo import options, scene_setup
        scene = fixture.snapshot()
        cube = next(m for m in scene['meshes'] if m['identity'] == 'cube')
        tab = options.object_values({'round_width': 0.04, 'round_angle': 30.0, 'round_same_surface': True, 'subdivision': True})
        kept = scene_setup.without_override(tab)
        self.assertEqual(kept, {'override': False, 'round_width': 0.04, 'round_angle': 30.0, 'round_same_surface': True})
        self.assertEqual(len(round_edges.rounded(dict(cube, geometry_settings=kept), scene['materials'])[0]), 4)
        # No width: as before, nothing but the override (the scene's digest unchanged for every other object).
        self.assertEqual(scene_setup.without_override(options.object_values({'round_angle': 30.0})), {'override': False})
        self.assertEqual(scene_setup.without_override(None), {'override': False})

    def test_a_rounding_change_loads_the_scene_whole(self):
        # The user, 2026-12-10: a material's Rounded Edge Width changed while a preview ran did nothing, in every
        # engine; they read the rounding as they build their structures, which a value-only update does not do.
        from moonray_modo import scene_delta
        before = 'UserData("/modo/round_edges") {\n  ["string_key"] = "modo_round_edges",\n  ["string_values"] = {"mesh /a 1\\010e 1"},\n}\n'
        after = before.replace('e 1"', 'e 2"')
        why = []
        self.assertIsNone(scene_delta.difference(before, after, why=why))
        self.assertIn('read as structures are built', why[0])
        other = before.replace('/modo/round_edges', '/modo/other')
        self.assertIsNotNone(scene_delta.difference(other, other.replace('e 1"', 'e 2"')))

    def test_no_rounding_material_no_edges(self):
        scene = fixture.snapshot()
        self.assertEqual(round_edges.description(scene, {'cube': ['/modo/mesh/2']}), '')

    def test_modos_material_rounding_is_not_read(self):
        # The user, 2026-12-11: "rounded edges should not read modo's settings, but only settings from moonray's object
        # tab". The Hyundai's plastic and tyre materials had Modo's Rounded Edge Width at 0.5 mm: 29 meshes rounded and
        # every meeting of them baked, unasked.
        scene = fixture.snapshot()
        for tag in scene['materials']:
            scene['materials'][tag] = dict(scene['materials'][tag], round_edge_width=0.05, round_edge_angle=40.0)
        cube = next(m for m in scene['meshes'] if m['identity'] == 'cube')
        self.assertEqual(round_edges.rounded(cube, scene['materials']), ([], []))
        self.assertEqual(round_edges.width_of(cube, scene['materials']), 0.0)
        self.assertEqual(round_edges.description(scene, {'cube': ['/modo/mesh/2']}), '')
        self.assertNotIn('rndWidth', (ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py').read_text(encoding='utf-8'))

    def test_the_description_names_the_meshes(self):
        text = round_edges.description(rounding(fixture.snapshot()), {'cube': ['/modo/mesh/2', '/modo/mesh/3']})
        self.assertEqual([line for line in text.splitlines() if line.startswith('mesh')], ['mesh /modo/mesh/2 20', 'mesh /modo/mesh/3 20'])
        self.assertTrue(all(len(line.split()) == 19 for line in text.splitlines() if line.startswith('e ')))
        # Its eight corners, each a sphere tangent to its three faces.
        self.assertEqual(len([line for line in text.splitlines() if line.startswith('k ')]), 16)


class Mitres(unittest.TestCase):
    """Rounded edges along a curved outline end on the plane halfway between neighbours (the user's nGon scene,
    2026-12-12: tight rounded corners, the rounding wider than their short edges, streaked and notched)."""
    def prism(self, sides):
        import math
        ring = [(math.cos(2 * math.pi * k / sides), math.sin(2 * math.pi * k / sides)) for k in range(sides)]
        vertices = [[x, 0.0, z] for x, z in ring] + [[x, 0.5, z] for x, z in ring]
        n = sides
        faces = [list(range(n)), [n + k for k in range(n - 1, -1, -1)]] + [[k, n + k, n + (k + 1) % n, (k + 1) % n] for k in range(n)]
        return {'name': 'p', 'identity': 'p', 'vertices': vertices, 'faces': faces, 'material': 'r',
                'geometry_settings': {'round_width': 0.05, 'round_angle': 40.0}}

    def test_a_curved_outline_is_mitred_and_a_box_is_not(self):
        import math
        edges, _ = round_edges.rounded(self.prism(48), {'r': {}})
        planes = round_edges.mitres(edges)
        caps = [i for i, e in enumerate(edges) if abs(e[0][1] - e[1][1]) < 1e-9]  # the caps' outline edges
        self.assertEqual(len(caps), 96)
        self.assertTrue(all(planes[i] for i in caps))
        # Two neighbours share their plane at the point between them (opposite normals: each points into its own edge).
        by_point = {}
        for i in caps:
            for end in (0, 1):
                by_point.setdefault(tuple(round(v, 6) for v in edges[i][end]), []).append(planes[i][end])
        for meeting in by_point.values():
            self.assertEqual(len(meeting), 2)
            self.assertAlmostEqual(sum(x * y for x, y in zip(*meeting)), -1.0, places=5)
        # A box's edges meet at corners (three edges, square turns): square ends, as before.
        cube = next(m for m in fixture.snapshot()['meshes'] if m['identity'] == 'cube')
        box = dict(cube, geometry_settings={'round_width': 0.05})
        edges, _ = round_edges.rounded(box, {})
        self.assertEqual(round_edges.mitres(edges), [None] * len(edges))

    def test_the_description_carries_the_end_planes(self):
        scene = {'materials': {'r': {}}, 'meshes': [self.prism(12)]}
        text = round_edges.description(scene, {'p': ['/modo/mesh/1']})
        lines = text.splitlines()
        self.assertTrue(any(l.startswith('m ') for l in lines))
        for k, line in enumerate(lines):
            if line.startswith('m '):
                self.assertTrue(lines[k - 1].startswith('e '))  # after the edge it is for
                self.assertEqual(len(line.split()), 7)
        # Each engine reads it (round_core.h's "m" line, Edge::ma/mb) in every end test (withinEnds).
        core = (ROOT / 'rounding/round_core.h').read_text(encoding='utf-8')
        self.assertIn('} else if (word == "m") {', core)
        self.assertNotIn('along < 0.0f || along > len', core)
        self.assertNotIn('along < 0.0f || along > len', (ROOT / 'rounding/round_blend.h').read_text(encoding='utf-8'))


class ZeroWidth(unittest.TestCase):
    def test_a_width_of_0_rounds_nothing_with_object_overrides_on_or_off(self):
        # The user, 2026-12-11: "make sure the kit understands that rounded edge width to 0 means that it shouldn't
        # calculate rounded edges even if there is an object override". Whatever else the tab and Modo's materials say.
        from moonray_modo import options, render_booleans, scene_setup
        held = round_edges.on, render_booleans.fillet_many, render_booleans.meet_many, render_booleans.bake_many
        round_edges.on = lambda: True
        def never(*args, **kwargs):
            raise AssertionError('nothing to prepare at width 0')
        render_booleans.fillet_many = render_booleans.meet_many = render_booleans.bake_many = never
        try:
            for override in (True, False):
                scene = fixture.snapshot()
                for tag in scene['materials']:  # Modo's own material width: not read either
                    scene['materials'][tag] = dict(scene['materials'][tag], round_edge_width=0.05, round_edge_angle=10.0)
                for mesh in scene['meshes']:
                    tab = options.object_values({'override': override, 'subdivision': False, 'round_width': 0.0,
                                                 'round_angle': 10.0, 'round_same_surface': True})
                    mesh['geometry_settings'] = tab if override else scene_setup.without_override(tab)
                cube = next(m for m in scene['meshes'] if m['identity'] == 'cube')
                self.assertEqual(round_edges.rounded(cube, scene['materials']), ([], []), override)
                self.assertEqual(round_edges.width_of(cube, scene['materials']), 0.0, override)
                self.assertEqual(round_edges.description(scene, {'cube': ['/modo/mesh/2']}), '', override)
                round_edges.add_fillets(scene)
                self.assertEqual([m for m in scene['meshes'] if m.get('round_fillet')], [], override)
                self.assertEqual(round_edges.blends(scene, {'cube': ['/modo/mesh/2']}), [], override)
        finally:
            round_edges.on, render_booleans.fillet_many, render_booleans.meet_many, render_booleans.bake_many = held


class MoonRayMode(unittest.TestCase):
    def test_moonray_xpu_renders_rounded_edges(self):
        # Rounded edges as shading (2026-12-12): nothing is traced differently, so MoonRay's XPU mode draws them as its
        # processor modes do. The rule that sent such a scene to vector mode, and its notice (2026-12-11), are gone.
        self.assertFalse(hasattr(round_edges, 'moonray_cpu_only'))
        self.assertFalse(hasattr(round_edges, 'XPU_NOTICE'))
        read = lambda path: (ROOT / path).read_text(encoding='utf-8')
        render, panel = read('kit/MoonRayForModo/python/moonray_modo/render.py'), read('kit/MoonRayForModo/python/moonray_modo/panel.py')
        self.assertNotIn('cpu_only(', render)
        self.assertNotIn('XPU_NOTICE', render + panel)


class Through(unittest.TestCase):
    def test_meshes_that_let_light_through_are_marked(self):
        # MoonRay starts every ray of a hit from one point, which it moves off a rounded edge's hard corner; a mesh that
        # lets light through keeps it, for the light it refracts in starts there (round_core.h's 'through').
        held = round_edges.on
        round_edges.on = lambda: True
        try:
            scene = rounding(fixture.snapshot())
            cube = next(m for m in scene['meshes'] if m['identity'] == 'cube')
            names = {'cube': ['/modo/mesh/2']}
            self.assertNotIn('through', round_edges.description(scene, names).splitlines())
            # Any of its materials (a mesh's polygons may have several: face_materials).
            tag = sorted(set(cube.get('face_materials') or [cube.get('material', '')]))[-1]
            for key in ('transmission', 'subsurface_amount'):
                scene['materials'][tag] = dict(scene['materials'].get(tag) or {}, **{key: 0.5})
                lines = round_edges.description(scene, names).splitlines()
                at = next(i for i, line in enumerate(lines) if line.startswith('mesh /modo/mesh/2 '))
                self.assertEqual(lines[at + 1], 'through', key)
                scene['materials'][tag] = dict(scene['materials'][tag], **{key: 0.0})
        finally:
            round_edges.on = held


class ObjectTab(unittest.TestCase):
    def test_the_object_tab_is_in_folding_sections(self):
        # The user, 2026-12-11: "we need to organize the MoonRay Object tab. it needs separation of topics by collapsible
        # sections". Modo folds what follows a labelled divider down to the next one; StartCollapsed sets how it opens.
        import xml.etree.ElementTree as ET
        root = ET.parse(ROOT / 'kit/MoonRayForModo/layout.cfg').getroot()
        sheet = next(h for h in root.iter('hash') if h.get('key') == 'MoonRayMeshProperties:sheet')
        sections, current = [], None
        for control in sheet.findall('list'):
            if control.get('val') == 'div ':
                label = control.find("atom[@type='Label']").text
                folded = control.find("atom[@type='StartCollapsed']").text
                current = (label, folded, [])
                sections.append(current)
            else:
                self.assertIsNotNone(current, 'a control before the first section: ' + control.get('val'))
                current[2].append(control.get('val').split()[1].split('.')[-1])
        self.assertEqual([(label, folded) for label, folded, _ in sections],
                         [('Shadow Catcher', '1'), ('Rounded Edges', '0'), ('Glass', '0'), ('Subdivision and Shading', '0'),
                          ('Curves', '1'), ('Hair', '1')])
        held = {label: keys for label, _, keys in sections}
        self.assertEqual(held['Rounded Edges'], ['round_width', 'round_angle', 'round_same_surface'])
        self.assertEqual(held['Glass'], ['dielectric_priority'])
        self.assertTrue(all(k.startswith('curve') for k in held['Curves']))
        self.assertTrue(all(k.startswith('hair') for k in held['Hair']))


class Meshes(unittest.TestCase):
    """Rounding where meshes meet (the SDF blend, rounding/round_blend.h), n-gons, and the meshes' own space."""
    CUBE = [[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
    FACES = [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]

    def scene(self, second_at):
        def box(name, x):
            return {'name': name, 'identity': name, 'vertices': self.CUBE, 'faces': self.FACES, 'material': 'r',
                    'matrix': [0.5, 0, 0, 0, 0, 0.5, 0, 0, 0, 0, 0.5, 0, x, 0, 0, 1], 'geometry_settings': {'round_width': 0.05}}
        return {'materials': {'r': {}},
                'meshes': [box('a', 0.0), box('b', second_at)]}

    def baked(self, meets=True):
        """render_booleans' baker stood in for: where the meshes meet (the whole overlap, or never), and the grids asked."""
        from moonray_modo import render_booleans
        made = []
        def meet_many(meshes, requests):
            return [((-9, -9, -9), (9, 9, 9)) if meets else None for _ in requests]
        def bake_many(meshes, requests):
            made.extend((region, cells) for _, region, cells in requests)
            return [pathlib.Path('C:/Cache Folder/field%d.msdf' % (n + 1)) for n in range(len(requests))]
        held = render_booleans.meet_many, render_booleans.bake_many
        render_booleans.meet_many, render_booleans.bake_many = meet_many, bake_many
        self.addCleanup(lambda: setattr(render_booleans, 'meet_many', held[0]) or setattr(render_booleans, 'bake_many', held[1]))
        return made

    def test_meshes_that_meet_are_blended(self):
        made = self.baked()
        lines = round_edges.blends(self.scene(0.8), {'a': ['/modo/mesh/1'], 'b': ['/modo/mesh/2']})
        self.assertEqual(len(lines), 1)
        word, first, second, width, field_a, field_b = lines[0].split()
        self.assertEqual((word, first, second, float(width)), ('blend', '/modo/mesh/1', '/modo/mesh/2', 0.05))
        self.assertEqual(field_a, 'C:/Cache%20Folder/field1.msdf')  # spaces kept apart from the line's own
        # Both fields over where they meet (the overlap, three widths around), a cell 1/2.5 of the width along its
        # longest side (1.3: the boxes' whole height).
        (lo, hi), cells = made[0]
        self.assertAlmostEqual(lo[0], 0.3 - 0.15)
        self.assertAlmostEqual(hi[0], 0.5 + 0.15)
        self.assertEqual(cells, 65)

    def test_meshes_apart_are_not(self):
        made = self.baked()
        self.assertEqual(round_edges.blends(self.scene(3.0), {'a': ['m1'], 'b': ['m2']}), [])
        self.assertEqual(made, [])

    def test_bounds_that_overlap_but_surfaces_that_never_meet_bake_nothing(self):
        # A car's panels: their bounds overlap the body's, their surfaces mostly never come near it (the user's Hyundai,
        # 2026-12-11: a hundred grids of hundreds of megabytes). Only where the surfaces come within reach is baked.
        made = self.baked(meets=False)
        self.assertEqual(round_edges.blends(self.scene(0.8), {'a': ['m1'], 'b': ['m2']}), [])
        self.assertEqual(made, [])

    def test_a_long_meeting_is_baked_coarser_within_the_cell_budget(self):
        made = self.baked()
        scene = self.scene(0.8)
        for mesh in scene['meshes']:
            mesh['matrix'] = [40, 0, 0, 0, 0, 40, 0, 0, 0, 0, 40, 0] + mesh['matrix'][12:]
        round_edges.blends(scene, {'a': ['m1'], 'b': ['m2']})
        (lo, hi), cells = made[0]
        sides = [h - l for l, h in zip(lo, hi)]
        h = max(sides) / cells
        self.assertLessEqual((sides[0] / h + 1) * (sides[1] / h + 1) * (sides[2] / h + 1), 1.1 * round_edges.BLEND_VOXELS)

    def test_no_baker_leaves_the_edges(self):
        from moonray_modo import render_booleans
        held = render_booleans.meet_many, render_booleans.bake_many, render_booleans.bake
        def broken(*args, **kwargs):
            raise ValueError('This runtime has no sdf_bake.exe')
        render_booleans.meet_many = render_booleans.bake_many = render_booleans.bake = broken
        try:
            self.assertEqual(round_edges.blends(self.scene(0.8), {'a': ['m1'], 'b': ['m2']}), [])
        finally:
            render_booleans.meet_many, render_booleans.bake_many, render_booleans.bake = held

    def test_the_baker_finds_where_surfaces_meet(self):
        # sdf_bake --meet itself: a box inside a bigger one (bounds overlapping, surfaces apart) never meets; two boxes
        # crossing meet only about where they cross.
        import tempfile
        from moonray_modo import render_booleans
        exe = pathlib.Path(__file__).resolve().parents[1] / 'build/native-avx/bin/sdf_bake.exe'
        if not exe.is_file():
            self.skipTest('sdf_bake.exe is not built')
        folder = pathlib.Path(tempfile.mkdtemp())
        held = render_booleans.baker, render_booleans.cache
        render_booleans.baker, render_booleans.cache = (lambda: exe), (lambda: folder)
        self.addCleanup(lambda: setattr(render_booleans, 'baker', held[0]) or setattr(render_booleans, 'cache', held[1]))
        def box(scale, x):
            return render_booleans.mesh_body([[x + scale * p[0], scale * p[1], scale * p[2]] for p in self.CUBE], self.FACES)
        with render_booleans.Meshes() as meshes:
            inside, crossing = render_booleans.meet_many(meshes, [(box(1.0, 0), box(0.4, 0), 0.1), (box(0.5, 0), box(0.5, 0.8), 0.1)])
        self.assertIsNone(inside)
        lo, hi = crossing
        self.assertGreaterEqual(lo[0], -0.5 - 1e-6)  # not the whole of either box along x: about x = 0.3..0.5
        self.assertLessEqual(hi[0], 1.3 + 1e-6)
        self.assertEqual(sorted(p.name for p in folder.iterdir() if p.suffix == '.mmsh'), [])  # mesh files removed

    def crossing_cubes(self, inside_out=False):
        """Two cubes of 1 crossing (the second moved 0.8 along x and 0.3 up), rounding 0.05 on their MoonRay tabs, their
        materials ra and rb; the baker the repo's own, its cache a folder of the test's."""
        import tempfile
        from moonray_modo import render_booleans
        exe = pathlib.Path(__file__).resolve().parents[1] / 'build/native-avx/bin/sdf_bake.exe'
        if not exe.is_file():
            self.skipTest('sdf_bake.exe is not built')
        folder = pathlib.Path(tempfile.mkdtemp())
        held = render_booleans.baker, render_booleans.cache, round_edges.on
        render_booleans.baker, render_booleans.cache, round_edges.on = (lambda: exe), (lambda: folder), (lambda: True)
        self.addCleanup(lambda: (setattr(render_booleans, 'baker', held[0]), setattr(render_booleans, 'cache', held[1]),
                                 setattr(round_edges, 'on', held[2])))
        def box(name, x, y, tag, flip):
            return {'name': name, 'identity': name, 'vertices': self.CUBE,
                    'faces': [list(reversed(f)) for f in self.FACES] if flip else self.FACES,
                    'material': tag, 'face_materials': [tag] * 6, 'visibility': [True] * 9,
                    'matrix': [0.5, 0, 0, 0, 0, 0.5, 0, 0, 0, 0, 0.5, 0, x, y, 0, 1], 'geometry_settings': {'round_width': 0.05}}
        return {'materials': {'ra': {}, 'rb': {}}, 'meshes': [box('a', 0.0, 0.0, 'ra', inside_out), box('b', 0.8, 0.3, 'rb', False)]}

    def test_crossing_meshes_get_a_geometric_fillet(self):
        # The user, 2026-12-11: "we need to get geometric fillets". Where two rounding meshes cross, a strip of quads
        # along the curve they cross on, outside both, each half in the material of the mesh it meets; nothing baked.
        for inside_out in (False, True):
            scene = self.crossing_cubes(inside_out)
            round_edges.add_fillets(scene)
            fillets = [m for m in scene['meshes'] if m.get('round_fillet')]
            self.assertEqual(len(fillets), 1, inside_out)
            fillet = fillets[0]
            self.assertTrue(fillet['identity'].startswith(round_edges.FILLET))
            self.assertEqual(set(fillet['face_materials']), {'ra', 'rb'})
            self.assertEqual(len(fillet['normals']), 4 * len(fillet['faces']))
            self.assertEqual(fillet['visibility'], [True] * 9)
            self.assertEqual(scene['fillet_pairs'], [('a', 'b')])
            # In the valley outside both cubes (a: -.5..+.5 each way; b: .3..1.3 along x, -.2..+.8 up): each row's middle
            # (nine points a row) outside both; nothing further inside either hard cube than its rounded corners cut away
            # (a right angle's rounding is 0.41 of the width inside its hard corner: there the fillet follows the
            # rounding, not the hard corner, 2026-12-11).
            def depth(p):
                a = min(0.5 - abs(c) for c in p)
                b = min(p[0] - 0.3, 1.3 - p[0], p[1] + 0.2, 0.8 - p[1], 0.5 - abs(p[2]))
                return max(a, b)
            middles = fillet['vertices'][4::9]
            self.assertTrue(middles)
            self.assertTrue(all(depth(p) <= 1e-4 for p in middles), inside_out)
            self.assertLessEqual(max(depth(p) for p in fillet['vertices']), (2 ** 0.5 - 1) * 0.05 + 1e-4, inside_out)
            # The fillet is not rounded itself, and the pair it serves is left out of the baked blends.
            self.assertEqual(round_edges.width_of(fillet, scene['materials']), 0.0)
            made = self.baked()
            self.assertEqual(round_edges.blends(scene, {'a': ['m1'], 'b': ['m2']}), [])
            self.assertEqual(made, [])
            # Read again: the fillet replaced, not added twice.
            round_edges.add_fillets(scene)
            self.assertEqual(len([m for m in scene['meshes'] if m.get('round_fillet')]), 1)

    def test_a_concave_ngon_rounds_its_notch_inward(self):
        # An L-shaped prism: its caps are concave hexagons, their centroids outside the notch's edges. The notch's
        # vertical edge is concave, every other convex.
        ring = [(0, 0), (2, 0), (2, 1), (1, 1), (1, 2), (0, 2)]
        vertices = [[x, 0, z] for x, z in ring] + [[x, 1, z] for x, z in ring]
        # Wound outward, as Modo winds a closed mesh.
        faces = [[0, 1, 2, 3, 4, 5], [11, 10, 9, 8, 7, 6]] + [[6 + i, 6 + (i + 1) % 6, (i + 1) % 6, i] for i in range(6)]
        mesh = {'vertices': vertices, 'faces': faces, 'material': 'r', 'geometry_settings': {'round_width': 0.1}}
        edges, _ = round_edges.rounded(mesh, {'r': {}})
        concave = [e for e in edges if not e[7]]
        self.assertEqual(len(edges), 18)
        self.assertEqual(len(concave), 1)  # the notch's vertical edge: its cap edges are convex
        notch = [e for e in concave if abs(e[0][0] - 1) < 1e-9 and abs(e[0][2] - 1) < 1e-9 and abs(e[1][0] - 1) < 1e-9 and abs(e[1][2] - 1) < 1e-9]
        self.assertEqual(len(notch), 1)

    def test_own_space_writes_each_mesh_once(self):
        mesh = {'name': 'a', 'identity': 'a', 'vertices': self.CUBE, 'faces': self.FACES, 'material': 'r',
                'instances': [[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, 0, 0, 1] for x in (0, 3, 6)], 'geometry_settings': {'round_width': 0.05}}
        scene = {'materials': {'r': {}}, 'meshes': [mesh]}
        self.assertEqual(round_edges.description(scene, {'a': ['i0', 'i1', 'i2']}), '')  # world space: instances wait
        text = round_edges.description(scene, {'a': ['i0', 'i1', 'i2']}, local=True)
        self.assertEqual([l for l in text.splitlines() if not l.startswith(('e ', 'k '))], ['mesh i0 20', 'same i1 i0', 'same i2 i0'])


class Engines(unittest.TestCase):
    @unittest.skipUnless(COMPILER.is_file(), 'Native compiler required')
    def test_hits_turn_as_the_fillet_and_leave_clear_of_the_corner(self):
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
        port = read('tools/port_round_edges.py')
        self.assertIn('modoRoundEdgesUpdate(mRdlSceneContext, mRdlLayer);', port)
        self.assertIn('#include "round_core.h"', port)
        self.assertIn('"${ROOT}/rounding"', read('native-port/CMakeLists.txt'))
        self.assertIn('"/modo/round_edges"', read('xpu2/interactive/cpu_scene.h'))
        # XPU2: each hit turned where it is built (its side and its start), its shading turned by as much on both lanes.
        gpu, cpu = read('xpu2/interactive/async_gpu_device.h'), read('xpu2/interactive/async_cpu.h')
        self.assertIn('roundedge::liftHit(params.rounds, ray, h);', gpu)
        self.assertIn('roundedge::shadeTurn(params.rounds, h, st);', gpu)
        self.assertIn('roundedge::liftHit(roundTables(), ray, out);', cpu)
        self.assertIn('roundedge::shadeTurn(roundTables(), h, st);', cpu)
        # Nothing cut away: no any-hit, filter or second trace for rounding meshes.
        self.assertNotIn('roundedge::', read('xpu2/interactive/async_gpu.cu'))
        self.assertNotIn('const bool rounds = i < plan.roundMeshGrid.size()', read('xpu2/interactive/async_gpu.h'))
        self.assertNotIn('roundedge::fillet(', cpu)
        # MoonRay: the hit turned and its point moved where it is made ready for shading; Embree left as it is.
        self.assertIn('rnde::bend(', port)
        self.assertIn('isect.setP(P + bent * lift);', port)
        self.assertNotIn("patch(RENDERING / 'rt/EmbreeAccelerator.cc'", port)
        self.assertIn("'../../rounding/round_core.h', '../../rounding/round_blend.h', 'round_xpu2.h'", read('xpu2/interactive/build_async.py'))
        self.assertIn('renderer.setRoundEdges(rounds);', read('moonlightipr/session/scene_loader.cpp'))
        kernel = read('moonlightipr/src/device/kernel.cu')
        self.assertIn('rnde::bend(', kernel)
        self.assertNotIn('rnde::virtualHit(', kernel)

    def test_the_gpu_compiles_the_bend_once(self):
        # The user, 2026-12-12: "on the gpu it's important those new calls are called once instead of several times, so
        # that compilation time is minimal". bend is not inlined (one copy in a GPU program), and each GPU program calls
        # it from one place: XPU2 where a hit is built (its shading reads the turn back from the hit), MoonLightIPR where
        # a hit is shaded.
        read = lambda path: (ROOT / path).read_text(encoding='utf-8')
        self.assertIn('RNDE_HD RNDE_NOINLINE inline bool bend(', read('rounding/round_core.h'))
        self.assertEqual(read('xpu2/interactive/round_xpu2.h').count('rnde::bend('), 1)
        self.assertEqual(read('xpu2/interactive/async_gpu_device.h').count('roundedge::liftHit('), 1)
        self.assertIn('__device__ __noinline__ resume::Hit traceSurfacesOnce(const surface::Ray& ray)', read('xpu2/interactive/async_gpu_device.h'))
        self.assertEqual(read('moonlightipr/src/device/kernel.cu').count('rnde::bend('), 1)

    def test_it_is_a_source_override(self):
        read = lambda path: (ROOT / path).read_text(encoding='utf-8')
        self.assertIn("'round_edges': (True, bool)", read('kit/MoonRayForModo/python/moonray_modo/preferences.py'))
        self.assertIn("env['MOONRAY_MODO_ROUND_EDGES'] = '1' if round_edges() else '0'", read('kit/MoonRayForModo/python/moonray_modo/native.py'))
        self.assertIn('moonray.pref.roundEdges', read('kit/MoonRayForModo/preferences.cfg'))
        self.assertIn('modoSourceOverride("MOONRAY_MODO_ROUND_EDGES")', read('xpu2/interactive/cpu_scene.h'))


if __name__ == '__main__':
    unittest.main()
