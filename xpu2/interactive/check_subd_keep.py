# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Subdivision with a net's tables kept (subd_keep.h) against MoonRay's own tessellate, on nets that are hard on it.

check_subd_keep.py --exe <moonray_xpu2.exe> --output <new folder>

Small scenes posed over and over in XPU2's session with XPU2_SESSION_SUBD_KEEP=check, in which xpu2_geom.dll makes each
tessellation twice and compares every buffer: adaptive and uniform resolutions, faces of three to six corners, creases
and corners, parts without a material, open borders under each rule, the bilinear scheme, displacement, face-varying
attributes, two meshes of one net, resolutions and nets that change and come back, time steps under motion blur, a
fisheye camera. Exits 1 where one differs, or where a net that should have been known was not."""
import argparse
import json
import math
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
POSES = 4


def net(kind, n, m):
    """A net's faces over a grid of n x m vertices, closed (a torus) or open (a sheet), quads or mixed: every seventh
    quad as two triangles, and every eleventh joined with the next into a face of six corners."""
    closed = kind != 'open' and kind != 'open_mixed'
    at = (lambda i, j: (i % n) * m + j % m) if closed else (lambda i, j: i * m + j)
    faces, joined = [], set()
    for i in range(n if closed else n - 1):
        for j in range(m if closed else m - 1):
            if (i, j) in joined:
                continue
            quad = [at(i, j), at(i + 1, j), at(i + 1, j + 1), at(i, j + 1)]
            k = i * m + j
            if kind.endswith('mixed') and k % 7 == 3:
                faces += [quad[:3], [quad[0], quad[2], quad[3]]]
            elif kind.endswith('mixed') and k % 11 == 5 and j + 2 < m:
                joined.add((i, j + 1))
                faces.append([at(i, j), at(i + 1, j), at(i + 1, j + 1), at(i + 1, j + 2), at(i, j + 2), at(i, j + 1)])
            else:
                faces.append(quad)
    return faces


def points(kind, n, m, pose, centre):
    """The grid's vertices in a pose: bent, twisted and swollen a little more with each."""
    out = []
    for i in range(n):
        for j in range(m):
            u, v = 2 * math.pi * i / n, 2 * math.pi * j / m
            if kind.startswith('open'):
                x, y, z = 2.0 * i / (n - 1) - 1, 2.0 * j / (m - 1) - 1, .15 * math.sin(3 * u) * math.cos(2 * v)
            else:
                r = .35 + .06 * math.sin(3 * u + pose)
                x, y, z = (.65 + r * math.cos(v)) * math.cos(u), (.65 + r * math.cos(v)) * math.sin(u), r * math.sin(v)
            bend = .5 * pose * x * x
            turn = .7 * pose * y
            x, z = x * math.cos(turn) - z * math.sin(turn), x * math.sin(turn) + z * math.cos(turn)
            out.append((centre[0] + x, centre[1] + y, centre[2] + z + bend))
    return out


def vec(name, values):
    return '{' + ', '.join('%s(%s)' % (name, ', '.join('%.9g' % c for c in v)) for v in values) + '}'


def numbers(values):
    return '{' + ', '.join('%.9g' % v for v in values) + '}'


# name: net, its size, resolution, screen error (0: uniform), and what else its mesh has.
MESHES = {
    'uniform': ('quads', 24, 16, 8, 0, {}),
    'adaptive': ('quads', 80, 60, 8, 2, {}),
    'adaptive_mixed': ('mixed', 80, 60, 8, 2, {}),
    'fine_mixed': ('mixed', 30, 20, 6, .5, {}),
    'creased': ('quads', 60, 40, 8, 3, {'creases': 4.5, 'corners': 6}),
    'creases_change': ('quads', 24, 16, 4, 0, {'creases': [2, 2, 7, 2]}),
    'parts': ('mixed', 70, 50, 6, 2, {'parts': 3}),
    'border': ('open', 60, 50, 8, 2, {'subd_boundary': 2}),
    'border_edges': ('open_mixed', 60, 50, 8, 2, {'subd_boundary': 1, 'subd_fvar_linear': 1}),
    'border_none': ('open', 30, 20, 4, 0, {'subd_boundary': 0}),
    'bilinear': ('mixed', 60, 40, 6, 2, {'subd_scheme': 0}),
    'displaced': ('mixed', 70, 40, 6, 2, {'displace': .04}),
    'displaced_uniform': ('open_mixed', 24, 20, 6, 0, {'displace': .06}),
    'attributes': ('mixed', 50, 50, 6, 2, {'varying': True}),
    'no_uv': ('mixed', 60, 40, 6, 2, {'uv': False}),
    'twin_a': ('quads', 50, 44, 6, 2, {}),
    'twin_b': ('quads', 50, 44, 6, 2, {}),
    'resolution_change': ('mixed', 60, 40, [4, 8, 2, 8], 2, {}),
    'cage': ('quads', 24, 16, [8, 1, 8, 1], 0, {}),
    'net_change': (['quads', 'mixed', 'quads', 'mixed'], 48, 46, 6, 2, {}),
}


def pick(value, pose):
    return value[pose % len(value)] if isinstance(value, list) else value


def mesh(name, k, pose, whole, motion):
    kind, n, m, resolution, error, more = MESHES[name]
    kind = pick(kind, pose)
    centre = (2.4 * (k % 5) - 4.8, 2.4 * (k // 5) - 3.6, 0)
    path = '/check/' + name
    lines = ['["vertex_list_0"] = ' + vec('Vec3', points(kind, n, m, pose, centre)), '["mesh_resolution"] = %d' % pick(resolution, pose)]
    if motion:
        lines.append('["vertex_list_1"] = ' + vec('Vec3', points(kind, n, m, pose + .35, centre)))
    faces = net(kind, n, m)
    if whole or isinstance(MESHES[name][0], list):
        corners = [v for f in faces for v in f]
        lines += ['["vertices_by_index"] = ' + numbers(corners), '["face_vertex_count"] = ' + numbers(map(len, faces)), '["is_subd"] = true',
                  '["smooth_normal"] = true', '["adaptive_error"] = %g' % error]
        if more.get('uv', True):  # face varying, with a seam along the last row and column
            uv = []
            for f in faces:
                wide = max(f) // m - min(f) // m > 1
                tall = max(v % m for v in f) - min(v % m for v in f) > 2
                uv += [((v // m + (n if wide and v // m == 0 else 0)) / n, (v % m + (m if tall and v % m < 2 else 0)) / m) for v in f]
            lines.append('["uv_list"] = ' + vec('Vec2', uv))
        for key in ('subd_boundary', 'subd_fvar_linear', 'subd_scheme'):
            if key in more:
                lines.append('["%s"] = %d' % (key, more[key]))
        if 'corners' in more:
            lines += ['["subd_corner_indices"] = ' + numbers(range(0, n * m, 97)), '["subd_corner_sharpnesses"] = ' + numbers([more['corners']] * len(range(0, n * m, 97)))]
        if 'parts' in more:
            share = [[f for f in range(len(faces)) if f * 5 // len(faces) % more['parts'] == p] for p in range(more['parts'])]
            lines += ['["part_list"] = {%s}' % ', '.join('"part%d"' % p for p in range(more['parts'])),
                      '["part_face_count_list"] = ' + numbers(map(len, share)), '["part_face_indices"] = ' + numbers(f for s in share for f in s)]
        if more.get('varying'):
            lines.append('["primitive_attributes"] = {UserData("%s/uv1"), UserData("%s/weight")}' % (path, path))
    if 'creases' in more:
        ring = [i * m for i in range(n)]
        edges = [v for i in range(n) for v in (ring[i], ring[(i + 1) % n])]
        lines += ['["subd_crease_indices"] = ' + numbers(edges), '["subd_crease_sharpnesses"] = ' + numbers([pick(more['creases'], pose)] * n)]
    text = 'RdlMeshGeometry("%s") {\n  %s,\n}\n' % (path, ',\n  '.join(lines))
    if whole and more.get('varying'):
        text = ('UserData("%s/uv1") {["vec2f_key"] = "second", ["rate"] = 6, ["vec2f_values_0"] = %s}\n' % (path, vec('Vec2', [(v % 13, f % 17) for f, face in enumerate(faces) for v in face]))
                + 'UserData("%s/weight") {["float_key"] = "weight", ["rate"] = 5, ["float_values_0"] = %s}\n' % (path, numbers(v % 7 for v in range(n * m))) + text)
    return text


def scene(names, camera, motion):
    eye = '["node_xform"] = Mat4(1, 0, 0, 0,  0, 1, 0, 0,  0, 0, 1, 0,  0, 0, 13, 1)'
    lens = {'perspective': 'PerspectiveCamera("/check/camera") {%s, ["focal"] = 30, ["film_width_aperture"] = 24}' % eye,
            'fisheye': 'FisheyeCamera("/check/camera") {%s}' % eye}[camera]
    text = ['local camera = ' + lens, 'local lights = LightSet("/check/lights") {DistantLight("/check/sun") {["intensity"] = 2}}',
            'local clay = DwaBaseMaterial("/check/clay") {["albedo"] = Rgb(.6, .5, .4), ["show_specular"] = false}']
    entries, geometries = [], []
    for k, name in enumerate(names):
        more = MESHES[name][5]
        text.append(mesh(name, k, 0, True, motion))
        path = 'RdlMeshGeometry("/check/%s")' % name
        geometries.append(path)
        displaced = ''
        if 'displace' in more:
            text.append('NormalDisplacement("/check/%s/displacement") {["height"] = %g, ["bound_padding"] = .05}' % (name, more['displace']))
            displaced = ', NormalDisplacement("/check/%s/displacement")' % name
        # The last part of a mesh of parts is given nothing.
        for part in ['part%d' % p for p in range(more['parts'] - 1)] if 'parts' in more else ['']:
            entries.append('{%s, "%s", clay, lights%s}' % (path, part, displaced))
    text += ['GeometrySet("/check/geometries") {%s}' % ', '.join(geometries), 'local layer = Layer("/check/layer") {\n  %s,\n}' % ',\n  '.join(entries),
             'SceneVariables {["camera"] = camera, ["layer"] = layer, ["image_width"] = 160, ["image_height"] = 90, ["pixel_samples"] = 1, '
             '["enable_displacement"] = true, ["enable_motion_blur"] = %s, ["motion_steps"] = {-.25, .25}, ["max_geometry_resolution"] = 1024}' % ('true' if motion else 'false'),
             'RenderOutput("/check/beauty") {["file_name"] = "check.exr", ["result"] = 0}',
             'RenderOutput("/check/alpha") {["file_name"] = "check.exr", ["channel_name"] = "A", ["result"] = 1}']
    return '\n'.join(text) + '\n'


RUNS = {'still': ('perspective', False, list(MESHES)),
        'motion': ('perspective', True, ['uniform', 'adaptive_mixed', 'creased', 'parts', 'border', 'attributes', 'twin_a', 'twin_b']),
        'fisheye': ('fisheye', False, ['uniform', 'adaptive', 'adaptive_mixed', 'border', 'displaced'])}


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--exe', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--runs', default=','.join(RUNS))
    p.add_argument('--env', action='append', default=[])
    a = p.parse_args()
    a.output.mkdir(parents=True)
    report, bad = {}, []
    for run in a.runs.split(','):
        camera, motion, names = RUNS[run]
        first = a.output / (run + '-0.rdla')
        first.write_text(scene(names, camera, motion), encoding='utf-8', newline='\n')
        command = [sys.executable, str(HERE / 'session_harness.py'), '--exe', str(a.exe), '--scene', str(first), '--output', str(a.output / run),
                   '--timeout', '100', '--stop-after', '1', '--drain-after', '1']
        for pose in range(1, POSES):
            delta = a.output / ('%s-%d.rdla' % (run, pose))
            delta.write_text(''.join(mesh(n, k, pose, False, motion) for k, n in enumerate(names)), encoding='utf-8', newline='\n')
            command += ['--delta', str(delta)]
        for e in ['XPU2_SESSION_MODE=1', 'XPU2_SESSION_GEOMETRY_CACHE=0', 'XPU2_SESSION_SUBD_KEEP=check'] + a.env:
            command += ['--env', e]
        done = subprocess.run(command, capture_output=True, text=True)
        path = a.output / run / 'protocol.log'
        log = path.read_text(encoding='utf-8', errors='replace') if path.is_file() else done.stdout + done.stderr
        compared = re.findall(r"kept against MoonRay's own, (\d+) faces, (\d+) quads, \d+ vertices \(\d+ in no quad\): (.*)", log)
        known = log.count('its net was known')
        # The first pose makes every net; each later one knows it, but where the net itself changed.
        nets = {(n, json.dumps([pick(MESHES[n][0], q), pick(MESHES[n][5].get('creases'), q), pick(MESHES[n][3], q) <= 1])) for n in names for q in range(POSES)}
        twins = 1 if {'twin_a', 'twin_b'} <= set(names) else 0
        wanted = len(names) * POSES - len(nets) + twins
        differ = [c for c in compared if c[2].strip() != 'the same']
        report[run] = {'exit': done.returncode, 'meshes': len(names), 'poses': POSES, 'compared': len(compared), 'different': differ, 'net_known': known, 'net_known_expected': wanted}
        print(run, json.dumps(report[run]))
        if differ or len(compared) < len(names) * POSES or known < wanted:
            bad.append(run)
            print('\n'.join(l for l in log.splitlines() if re.search(r'rror|FALLBACK|refus|nsupported|xpu2_geom: in', l))[:2000])
    (a.output / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
