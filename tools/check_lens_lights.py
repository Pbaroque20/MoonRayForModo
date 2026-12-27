# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Renders a light the camera sees, through several cameras and past see-through cards, with a MoonRay built with
tools/port_lens_lights.py, and checks where it stands: MoonRay's vector and XPU modes against its scalar mode, which has always
looked for such a light from where the ray starts.

An area light a camera sees hangs before a grey wall. Through depth of field, an orthographic and a stereo camera, and with a
half see-through card in front of the light, behind it, or behind it with nothing further back, each mode's picture is compared
with the scalar one by its 8 x 8 pixel blocks: with the switch on (MOONRAY_MODO_LENS_LIGHTS) they agree, off they do not. Through a
pinhole camera, no card, the switch changes no value.

    python tools/check_lens_lights.py <runtime with moonray.exe> [out folder]
"""
import array
import math
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import native  # noqa: E402

WIDTH, HEIGHT = 160, 120
SCENE = '''
local camera = %(camera)s
local light = RectLight("light") { ["node_xform"] = Mat4(1,0,0,0, 0,1,0,0, 0,0,1,0, 0.3,0.1,-4,1), ["width"] = 1, ["height"] = 0.8,
    ["normalized"] = false, ["sidedness"] = 2, ["visible_in_camera"] = 1 }
local lights = LightSet("lights") { light }
local grey = DwaBaseMaterial("grey") { ["albedo"] = Rgb(0.2,0.2,0.2), ["specular"] = 0 }
local glassy = DwaBaseMaterial("card material") { ["albedo"] = Rgb(0.05,0.1,0.2), ["specular"] = 0, ["presence"] = 0.5 }
local function quad(name, x0, x1, y0, y1, z)
    return RdlMeshGeometry(name) { ["vertex_list_0"] = {Vec3(x0,y0,z), Vec3(x1,y0,z), Vec3(x1,y1,z), Vec3(x0,y1,z)},
        ["vertices_by_index"] = {0,1,2,3}, ["face_vertex_count"] = {4}, ["is_subd"] = false, ["side_type"] = 1 }
end
%(quads)s
GeometrySet("geos") { %(names)s }
local layer = Layer("layer") { %(assigned)s }
RenderOutput("beauty") { ["result"] = 0, ["file_name"] = "%(image)s", ["channel_name"] = "beauty" }
SceneVariables { ["camera"] = camera, ["layer"] = layer, ["image_width"] = %(width)d, ["image_height"] = %(height)d,
    ["pixel_samples"] = 8, ["light_samples"] = 1, ["bsdf_samples"] = 1, ["max_depth"] = 1, ["sampling_mode"] = 0, ["two_stage_output"] = false }
'''
PINHOLE = 'PerspectiveCamera("camera") { ["focal"] = 30 }'


def wall(z=-10):
    return 'wall', 'grey', '-20, 20, -20, 20, %g' % z


def card(z):
    return 'card', 'glassy', '-4, 0.3, -4, 4, %g' % z


# Each camera, and what stands there besides the light, which hangs 4 away.
CASES = {
    'pinhole': (PINHOLE, [wall()]),
    'depth of field': ('PerspectiveCamera("camera") { ["focal"] = 30, ["dof"] = true, ["dof_aperture"] = 0.8, ["dof_focus_distance"] = 9 }', [wall()]),
    'orthographic': ('OrthographicCamera("camera") { ["film_width_aperture"] = 4 }', [wall()]),
    'stereo, left eye': ('PerspectiveCamera("camera") { ["focal"] = 30, ["stereo_view"] = 1, ["stereo_interocular_distance"] = 1, '
                         '["stereo_convergence_distance"] = 10 }', [wall()]),
    'card before the light': (PINHOLE, [card(-3.5), wall(-7)]),
    'card behind the light': (PINHOLE, [card(-7), wall()]),
    'card, nothing behind': (PINHOLE, [card(-7)]),
}
# How far apart a block of two pictures may be, for noise (the light's own radiance is 1).
NOISE = 0.03


def render(runtime, out, name, mode, on, threads=4):
    camera, quads = CASES[name]
    tag = '%s, %s, %s' % (name, mode, 'on' if on else 'off')
    scene, image = out / (tag + '.rdla'), out / (tag + '.exr')
    scene.write_text(SCENE % {'camera': camera, 'quads': '\n'.join('local %s = quad("%s", %s)' % (n, n, at) for n, material, at in quads),
                              'names': ', '.join(n for n, material, at in quads), 'image': image.as_posix(), 'width': WIDTH, 'height': HEIGHT,
                              'assigned': ', '.join('{%s, "", %s, lights}' % (n, material) for n, material, at in quads)}, encoding='utf-8')
    env = dict(native.environment(runtime), MOONRAY_MODO_LENS_LIGHTS='1' if on else '0')
    done = subprocess.run([str(runtime / 'moonray.exe')] + native.arguments(scene, image, threads=threads, mode=mode), env=env,
                          capture_output=True, text=True, errors='replace', timeout=300, creationflags=0x08000000)
    (out / (tag + '.log')).write_text(done.stdout + done.stderr, encoding='utf-8')
    if done.returncode or not image.is_file():
        raise SystemExit('%s failed (%d): %s' % (tag, done.returncode, (done.stdout + done.stderr)[-1500:]))
    made = out / (tag + '.pfm')
    subprocess.run([str(runtime / 'oiiotool.exe'), str(image), '--ch', 'beauty.R,beauty.G,beauty.B', '-d', 'float', '-o', str(made)], env=env,
                   check=True, capture_output=True, creationflags=0x08000000)
    head, size, scale, raw = made.read_bytes().split(b'\n', 3)
    values = array.array('f')
    values.frombytes(raw[:WIDTH * HEIGHT * 12])
    return values


def apart(one, other):
    """The greatest difference between two pictures' 8 x 8 blocks, their red values' means."""
    worst = 0.0
    for top in range(0, HEIGHT, 8):
        for left in range(0, WIDTH, 8):
            cells = [3 * (y * WIDTH + x) for y in range(top, top + 8) for x in range(left, left + 8)]
            worst = max(worst, abs(math.fsum(one[c] - other[c] for c in cells)) / len(cells))
    return worst


def main():
    runtime = Path(sys.argv[1]).resolve()
    out = Path(sys.argv[2]).resolve() if len(sys.argv) > 2 else Path(tempfile.mkdtemp(prefix='lens-lights-'))
    out.mkdir(parents=True, exist_ok=True)
    wanted = {('pinhole', 'vectorized', on): 1 for on in (True, False)}     # one thread: the same sums in the same order
    for name in CASES:
        wanted[name, 'scalar', True] = 4
        for mode in ('vectorized', 'xpu'):
            for on in (True, False):
                wanted.setdefault((name, mode, on), 4)
    with ThreadPoolExecutor(3) as pool:
        made = dict(zip(wanted, pool.map(lambda job: render(runtime, out, *job[0], threads=job[1]), list(wanted.items()))))
    failed = 0
    same = made['pinhole', 'vectorized', True].tobytes() == made['pinhole', 'vectorized', False].tobytes()
    print('%-28s %s' % ('pinhole, on against off', 'the same to the last bit' if same else 'DIFFERENT'))
    failed += not same
    for name in CASES:
        for mode in ('vectorized', 'xpu'):
            on, off = (apart(made[name, mode, on], made[name, 'scalar', True]) for on in (True, False))
            right = on < NOISE and (off < NOISE if name == 'pinhole' else off > 3 * NOISE)
            failed += not right
            print('%-28s %-11s against scalar: %.3f with the switch on, %.3f off%s' % (name, mode, on, off, '' if right else '   WRONG'))
    print('%s (%s)' % ('FAILED: %d' % failed if failed else 'all as it should be', out))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
