# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Motion sub-samples in XPU2 (the kit's motion_steps.py, cpu_scene.h motionSteps): a part whose way over the shutter its two
ends do not tell, blurred in one picture, against the mean of still pictures of it at even moments of the same way.

A box lit from one side turns three quarters round, a whole turn, unevenly, or flies along a half circle: as a mesh, a
subdivision surface, a mesh smoothing its own normals, one displaced, one of a toon material, one that mirrors, and an instancer's
copies written the kit's two ways.
Each picture is compared with the stills' mean by its 6 x 6 pixel blocks, with its moments and without them (what the ends
alone give). A turn the ends do tell is compared as well: its faces are lit as they turn, not as they stood at the opening.

    python tools/check_motion_steps.py <folder with moonray_xpu2.exe> [out folder] [--card] [--moonray <runtime>] [--only name]

--card: the graphics card alone, where the processor renders by default. --moonray: MoonRay's own scalar mode on the turn the
ends tell, beside them. Exits 1 where a picture is further from the stills than noise."""
import argparse
import array
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import motion_steps, native  # noqa: E402

SIZE, STILLS, MOMENTS, BLOCK = 120, 48, 31, 6
# How far a block may be from the stills' mean (the box's brightest face is about 0.6), and how far one must be without
# the moments for the case to show anything.
NEAR, FAR = 0.02, 0.05
PLACE = '/modo/mesh/0'
COPIES = '/modo/instances/0'


def turned(axis, degrees, at=(0.0, 0.0, 0.0), scale=(1.0, 1.0, 1.0)):
    """A transform's sixteen numbers, rows, points as rows before it: scaled, turned about x, y or z, placed."""
    c, s = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    rows = {'x': [[1, 0, 0], [0, c, s], [0, -s, c]], 'y': [[c, 0, -s], [0, 1, 0], [s, 0, c]], 'z': [[c, s, 0], [-s, c, 0], [0, 0, 1]]}[axis]
    out = []
    for k in range(3):
        out += [v * scale[k] for v in rows[k]] + [0.0]
    return out + list(at) + [1.0]


# Each case: how it is made, its way over the shutter (0 the opening, 1 the closing), whether the ends tell it.
CASES = {
    'a turn the ends tell': ('mesh', lambda u: turned('y', -45 + 90 * u), True),
    'three quarters of a turn': ('mesh', lambda u: turned('y', 270 * u), False),
    'a whole turn': ('mesh', lambda u: turned('y', 20 + 360 * u), False),
    'a turn and a half': ('mesh', lambda u: turned('x', 540 * u, (0.0, 1.1 * u - 0.55, 0.0), (0.7,) * 3), False),
    'faster as it goes': ('mesh', lambda u: turned('y', 160 * u * u), False),
    'along a half circle': ('mesh', lambda u: turned('y', 30, (math.cos(math.pi * u), math.sin(math.pi * u) - 0.5, 0.0), (0.5,) * 3), False),
    'rolling': ('mesh', lambda u: turned('z', -200 * u, (-1.2 + 2.4 * u, 0.0, 0.0), (0.6,) * 3), False),
    'a subdivision surface': ('subdivision', lambda u: turned('y', 270 * u), False),
    'smoothing its own normals': ('smooth', lambda u: turned('y', 270 * u), False),
    'mirrored': ('mesh', lambda u: turned('y', 270 * u, scale=(-1.0, 1.0, 1.0)), False),
    'mirrored, smoothing its own': ('smooth', lambda u: turned('y', 270 * u, scale=(-1.0, 1.0, 1.0)), False),
    'displaced': ('displaced', lambda u: turned('y', 270 * u), False),
    'a toon material': ('toon', lambda u: turned('y', 270 * u), False),
    'copies in one list': ('list', lambda u: turned('y', 270 * u, scale=(0.6,) * 3), False),
    'a copy of its own': ('copy', lambda u: turned('y', 270 * u), False),
}


def matrix(m):
    return 'Mat4(' + ', '.join(repr(round(v, 9)) for v in m) + ')'


def box(kind):
    """A box, 1.2 x 1.6 x 0.5, its corners' normals its faces' (or none, where it smooths its own)."""
    x, y, z = 0.6, 0.8, 0.25
    points = [(-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z), (-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z)]
    faces = [((0, 1, 2, 3), (0, 0, 1)), ((5, 4, 7, 6), (0, 0, -1)), ((1, 5, 6, 2), (1, 0, 0)), ((4, 0, 3, 7), (-1, 0, 0)),
             ((3, 2, 6, 7), (0, 1, 0)), ((4, 5, 1, 0), (0, -1, 0))]
    lines = ['["vertex_list_0"] = {%s}' % ', '.join('Vec3(%g, %g, %g)' % p for p in points),
             '["vertices_by_index"] = {%s}' % ', '.join(str(v) for f, n in faces for v in f), '["face_vertex_count"] = {4, 4, 4, 4, 4, 4}']
    if kind == 'subdivision':
        lines += ['["is_subd"] = true', '["mesh_resolution"] = 8']
    else:
        lines += ['["is_subd"] = false'] + (['["mesh_resolution"] = 6'] if kind == 'displaced' else [])
        lines += (['["smooth_normal"] = true'] if kind in ('smooth', 'displaced') else
                  ['["normal_list"] = {%s}' % ', '.join('Vec3(%g, %g, %g)' % n for f, n in faces for v in f)])
    return lines


def placed(kind, matrices, still=False):
    """(the part's own transform, the instancer's lines): matrices, where it opens and where it closes, or the one it stands at."""
    first, last = matrices[0], matrices[-1]
    own = ['["node_xform"] = %s' % (matrix(first) if still or first == last else 'blur(%s, %s)' % (matrix(first), matrix(last)))]
    if kind not in ('list', 'copy'):
        return own, None
    if kind == 'copy':
        return [], own + ['["xform_list"] = {%s}' % matrix([float(n % 5 == 0) for n in range(16)])]
    beside = turned('y', 25, (-1.3, 0.0, 0.0), (0.6,) * 3)
    lines = ['["xform_list"] = {%s, %s}' % (matrix(beside), matrix(first))]
    return [], lines + ([] if still else ['["xform_list_close"] = {%s, %s}' % (matrix(beside), matrix(last))])


def scene(name, moments=True, still=None, image='picture.exr', samples=16):
    kind, way, told = CASES[name]
    first, last = (way(still), way(still)) if still is not None else (way(0.0), way(1.0))
    own, instancer = placed(kind, [first, last], still is not None)
    part = '/modo/instancer/reference' if instancer else PLACE
    text = ['local camera = PerspectiveCamera("camera") { ["node_xform"] = Mat4(1,0,0,0, 0,1,0,0, 0,0,1,0, 0,0,6,1), ["focal"] = 45, ["mb_shutter_open"] = -0.25, ["mb_shutter_close"] = 0.25 }',
            'local light = DistantLight("light") { ["node_xform"] = %s, ["intensity"] = 40, ["normalized"] = false, ["angular_extent"] = 20, ["visible_in_camera"] = 2 }' % matrix(turned('y', 65)),
            'local fill = EnvLight("fill") { ["color"] = Rgb(0.02, 0.03, 0.05), ["visible_in_camera"] = 2 }',
            'local lights = LightSet("lights") { light, fill }',
            'local grey = DwaBaseMaterial("grey") { ["albedo"] = Rgb(0.5, 0.5, 0.5), ["specular"] = 0 }',
            'local part = RdlMeshGeometry("%s") { %s }' % (part, ', '.join(box(kind) + own + ['["use_rotation_motion_blur"] = true', '["curved_motion_blur_sample_count"] = 16', '["side_type"] = 0']))]
    shown, given = 'part', 'grey, lights'
    if kind == 'toon':
        text.insert(-1, 'local toon = DwaToonMaterial("toon") {}')
        given = 'toon, lights'
    if kind == 'displaced':
        text.insert(-1, 'local push = NormalDisplacement("push") { ["height"] = 0.12 }')
        given = 'grey, lights, push'
    if instancer:
        named = COPIES + '/0' if kind == 'copy' else COPIES
        text += ['local copies = RdlInstancerGeometry("%s") { ["method"] = 2, ["references"] = {part}, ["use_reference_xforms"] = false, %s }' % (named, ', '.join(instancer))]
        shown = 'copies'
    if moments and still is None and not told:
        held = [way(k / (MOMENTS - 1)) for k in range(MOMENTS)]
        text += motion_steps.lines({'copy': COPIES + '/0', 'list': COPIES}.get(kind, PLACE), {'copy': [0], 'list': [1]}.get(kind, []), [held])
    return '\n'.join(text + [
        'GeometrySet("geometries") { %s }' % shown,
        'local layer = Layer("layer") { %s }' % ', '.join('{%s, "", %s}' % (n, given) for n in dict.fromkeys(('part', shown))),
        'RenderOutput("beauty") { ["result"] = 0, ["file_name"] = "%s" }' % image,
        'SceneVariables { ["camera"] = camera, ["layer"] = layer, ["image_width"] = %d, ["image_height"] = %d, ["pixel_samples"] = %d, ["light_samples"] = 1, ["bsdf_samples"] = 1, '
        '["max_depth"] = 1, ["sampling_mode"] = 0, ["two_stage_output"] = false, ["fps"] = 24, ["motion_steps"] = {-0.25, 0.25}, ["enable_motion_blur"] = %s }' % (SIZE, SIZE, samples, 'false' if still is not None else 'true')]) + '\n'


def moved(name, u):
    """The edit that puts a still scene's part where it stands at u."""
    kind, way, told = CASES[name]
    own, instancer = placed(kind, [way(u)], True)
    if instancer:
        return 'RdlInstancerGeometry("%s") { %s }\n' % (COPIES + '/0' if kind == 'copy' else COPIES, instancer[0])
    return 'RdlMeshGeometry("%s") { %s }\n' % (PLACE, own[0])


def picture(path):
    raw, start = path.read_bytes(), 0
    for _ in range(3):
        start = raw.index(b'\n', start) + 1
    values = array.array('f')
    values.frombytes(raw[start:start + SIZE * SIZE * 12])
    return values


def session(runtime, out, text, deltas=(), card=False):
    if out.exists():        # this tool's own, of a run before: the harness starts in a new folder
        shutil.rmtree(out)
    out.mkdir(parents=True)
    first = out / 'scene.rdla'
    first.write_text(text, encoding='utf-8')
    command = [sys.executable, '-B', str(ROOT / 'xpu2/interactive/session_harness.py'), '--exe', str(runtime / 'moonray_xpu2.exe'), '--scene', str(first),
               '--output', str(out), '--timeout', '110', '--env', 'XPU2_SESSION_MODE=%d' % card]
    for n, delta in enumerate(deltas):
        (out / ('delta-%d.rdla' % n)).write_text(delta, encoding='utf-8')
        command += ['--delta', str(out / ('delta-%d.rdla' % n))]
    done = subprocess.run(command, capture_output=True, text=True, creationflags=0x08000000)
    log = (out / 'protocol.log').read_text(encoding='utf-8', errors='replace') if (out / 'protocol.log').is_file() else ''
    wrong = [line for line in log.splitlines() if 'FALLBACK' in line or 'rror:' in line]
    made = sorted(out.glob('frame-*.pfm'), key=lambda p: int(p.stem.split('-')[1]))
    if wrong or len(made) != 1 + len(deltas):
        raise SystemExit('%s: %d pictures of %d (exit %d) %s' % (out.name, len(made), 1 + len(deltas), done.returncode, (wrong or [done.stderr[-400:]])[0][:400]))
    return [picture(p) for p in made]


def blocks(values, flip=False):
    out = []
    for top in range(0, SIZE, BLOCK):
        for left in range(0, SIZE, BLOCK):
            out.append(math.fsum(values[3 * ((SIZE - 1 - y if flip else y) * SIZE + x) + 1] for y in range(top, top + BLOCK) for x in range(left, left + BLOCK)) / BLOCK ** 2)
    return out


def apart(one, other):
    return max(abs(a - b) for a, b in zip(one, other))


def moonray(runtime, out, name):
    out.mkdir(parents=True, exist_ok=True)
    text, image = out / 'scene.rdla', out / 'picture.exr'
    text.write_text(scene(name, image=image.as_posix()), encoding='utf-8')
    env = native.environment(runtime)
    done = subprocess.run([str(runtime / 'moonray.exe')] + native.arguments(text, image, threads=4, mode='scalar'), env=env, capture_output=True, text=True, errors='replace',
                          timeout=300, creationflags=0x08000000)
    if done.returncode or not image.is_file():
        raise SystemExit('MoonRay failed (%d): %s' % (done.returncode, (done.stdout + done.stderr)[-1200:]))
    subprocess.run([str(runtime / 'oiiotool.exe'), str(image), '--ch', 'R,G,B', '-d', 'float', '-o', str(out / 'picture.pfm')], env=env, check=True, capture_output=True, creationflags=0x08000000)
    return picture(out / 'picture.pfm')


def main():
    options = argparse.ArgumentParser()
    options.add_argument('runtime', type=Path)
    options.add_argument('out', type=Path, nargs='?')
    options.add_argument('--card', action='store_true')
    options.add_argument('--moonray', type=Path)
    options.add_argument('--only', action='append')
    given = options.parse_args()
    runtime, out = given.runtime.resolve(), (given.out or Path(tempfile.mkdtemp(prefix='motion-steps-'))).resolve()
    failed = 0
    for name in given.only or CASES:
        kind, way, told = CASES[name]
        at = out / name.replace(' ', '-')
        places = [(k + 0.5) / STILLS for k in range(STILLS)]
        stills = session(runtime, at / 'stills', scene(name, still=places[0], samples=4), [moved(name, u) for u in places[1:]], given.card)
        truth = [math.fsum(column) / STILLS for column in zip(*(blocks(p) for p in stills))]
        blurred = apart(truth, blocks(session(runtime, at / 'blurred', scene(name), card=given.card)[0]))
        ends = None if told else apart(truth, blocks(session(runtime, at / 'ends', scene(name, moments=False), card=given.card)[0]))
        right = blurred < NEAR and (told or ends > FAR)
        failed += not right
        line = '%-28s %.4f from the stills%s' % (name, blurred, '' if told else ', its ends alone %.4f' % ends)
        if given.moonray and told:
            made = moonray(given.moonray.resolve(), at / 'moonray', name)
            line += ', MoonRay %.4f' % min(apart(truth, blocks(made)), apart(truth, blocks(made, True)))
        print(line + ('' if right else '   WRONG'), flush=True)
    print('%s (%s)' % ('FAILED: %d' % failed if failed else 'all as it should be', out))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
