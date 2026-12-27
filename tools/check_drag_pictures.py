# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What XPU2 RT shows while a drag goes on that it draws itself, not Rhea (through a dwVintageCamera, with motion blur on, XPU2
as XPU2 RT's engine): every picture the whole view, coarse at first, never black, never a few tiles stretched over the rest.

A field of boxes is dragged past the camera, a step every 60 ms, as the kit sends them (session_harness.py --channel): a
step not taken yet is written over by the next. Of each picture of a step, and of the release after them, the share of the
view's tiles (8 x 8 pixels) that have samples of their own is read: a tile all of one value was filled in from others. And
each is set against the last picture of the release, block by block: striped, stretched or of another part of the view, it is
further from it than noise and the drag's small moves take it.

    python tools/check_drag_pictures.py <folder with moonray_xpu2.exe> [out folder] [--scene <scene.rdla>[|<lists.rdlb>]] [--rest]
                                        [--move x] [--whole share] [--steps n] [--pace s] [--rhea] [--view <buffer>] [--env K=V ...]

--rest: no drag, but the scene as it comes up and an edit made while nothing is dragged (its camera placed elsewhere): the first
four pictures of each against its own last.

--scene: another scene, its camera moved to the right by --move a step. Where many samples find no light (through a
dwVintageCamera, in the dark) a tile can be black throughout and is taken for one without samples: give the share to ask for
with --whole, and look at the pictures. --view: a buffer the scene has an output for, or denoised_beauty (--scene guides adds
the denoiser's guides to the field of boxes). Exits 1 where a picture looked at is not of the whole view or not like the last one,
or where fewer than a third of the steps were shown."""
import argparse
import array
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDES = ('RenderOutput("/modo/preview/denoise_albedo") { ["file_name"] = "albedo.exr", ["channel_format"] = 0, ["result"] = 7, ["material_aov"] = "albedo" }\n'
          'RenderOutput("/modo/preview/denoise_normal") { ["file_name"] = "normal.exr", ["channel_format"] = 0, ["result"] = 3, ["state_variable"] = 2 }\n')
REALTIME = ('UserData("/modo/xpu2/generations") {\n  ["float_key"] = "xpu2_generations",\n'
            '  ["float_values_0"] = {2, 1, 16, 0, 10, 4, 0, 1, 1, 1},\n}\n')


def field():
    """Boxes on a floor, of many greys, under one lamp and a sky: a sample a pixel of it takes the card a few launches."""
    corners = [(-1, 0, 1), (1, 0, 1), (1, 2, 1), (-1, 2, 1), (-1, 0, -1), (1, 0, -1), (1, 2, -1), (-1, 2, -1)]
    faces = [(0, 1, 2, 3), (5, 4, 7, 6), (1, 5, 6, 2), (4, 0, 3, 7), (3, 2, 6, 7), (4, 5, 1, 0)]
    points, corner = [(-90, 0, 90), (90, 0, 90), (90, 0, -90), (-90, 0, -90)], [0, 1, 2, 3]
    for x in range(-12, 13):
        for z in range(-12, 13):
            size, at = 0.35 + 0.1 * ((x * 7 + z * 3) % 5), len(points)
            points += [(x * 2.5 + size * a, size * b * (1 + (x * x + z) % 3), z * 2.5 + size * c) for a, b, c in corners]
            corner += [at + k for face in faces for k in face]
    return '\n'.join([
        'local camera = PerspectiveCamera("/modo/camera") {\n  ["node_xform"] = Mat4(1,0,0,0, 0,0.939692620786,-0.342020143326,0, 0,0.342020143326,0.939692620786,0, 0,9,26,1),\n  ["focal"] = 35,\n}',
        'local lamp = RectLight("lamp") { ["node_xform"] = Mat4(1,0,0,0, 0,0,-1,0, 0,1,0,0, 6,18,6,1), ["width"] = 8, ["height"] = 8, ["intensity"] = 1.5 }',
        'local sky = EnvLight("sky") { ["color"] = Rgb(0.10, 0.13, 0.2) }',
        'local lights = LightSet("lights") { lamp, sky }',
        'local grey = DwaBaseMaterial("grey") { ["albedo"] = Rgb(0.5, 0.45, 0.4), ["roughness"] = 0.4 }',
        'local boxes = RdlMeshGeometry("boxes") { ["is_subd"] = false, ["smooth_normal"] = false, ["vertex_list_0"] = {%s}, ["vertices_by_index"] = {%s}, '
        '["face_vertex_count"] = {%s} }' % (', '.join('Vec3(%g, %g, %g)' % p for p in points), ', '.join(map(str, corner)), ', '.join(['4'] * (len(corner) // 4))),
        'GeometrySet("geometries") { boxes }',
        'local layer = Layer("layer") { {boxes, "", grey, lights} }',
        'RenderOutput("beauty") { ["result"] = 0, ["file_name"] = "picture.exr" }',
        'SceneVariables { ["camera"] = camera, ["layer"] = layer, ["image_width"] = 1920, ["image_height"] = 1080, ["pixel_samples"] = 4, ["light_samples"] = 1, '
        '["bsdf_samples"] = 1, ["max_depth"] = 4, ["sampling_mode"] = 0, ["two_stage_output"] = false }']) + '\n'


def realtime(text):
    """The scene asked for as the kit's RT asks for it."""
    there = re.search(r'UserData\("/modo/xpu2/generations"\) \{.*?\n\}\n', text, re.S)
    return text.replace(there.group(0), REALTIME) if there else REALTIME + text


def moved(text, by):
    """The change that puts the scene's camera so far to the right of where it stands."""
    kind, body = re.search(r'(\w+)\("/modo/camera"\) \{(.*?)\n\}', text, re.S).groups()
    place = re.search(r'\["node_xform"\] = (.*?),\n', body + '\n').group(1)
    numbers = [float(v) for v in re.search(r'Mat4\((.*?)\)', place).group(1).split(',')]
    numbers[12] += by
    there = 'Mat4(%s)' % ', '.join('%.12g' % v for v in numbers)
    return '%s("/modo/camera") {\n  ["node_xform"] = %s,\n}\n' % (kind, 'blur(%s, %s)' % (there, there) if place.startswith('blur') else there)


def green_of(path):
    raw = path.read_bytes()
    start = raw.index(b'-1.0\n') + 5
    width, height = map(int, raw[3:raw.index(b'\n', 3)].split())
    values = array.array('f')
    values.frombytes(raw[start:])
    return values[1::3], width, height


def blocks(path, across=24, down=14):
    """The picture's mean in each of so many blocks, a spark counted for no more than white."""
    green, width, height = green_of(path)
    w, h = width // across, height // down
    return [sum(min(v, 1.0) for y in range(b * h, b * h + h, 2) for v in green[y * width + a * w:y * width + a * w + w]) / (w * ((h + 1) // 2))
            for b in range(down) for a in range(across)]


def apart(a, b):
    return sum(abs(x - y) for x, y in zip(a, b)) / max(1e-6, sum(b))


def sampled(path):
    """The share of the picture's tiles that have samples of their own; 0 for a black picture."""
    green, width, height = green_of(path)
    if max(green) <= 0:
        return 0.0
    own, tiles = 0, 0
    for y in range(0, height - 7, 8):
        rows = [green[(y + k) * width:(y + k + 1) * width] for k in (0, 4, 7)]
        for x in range(0, width - 7, 8):
            tiles += 1
            own += any(row[x + k] != rows[0][x] for row in rows for k in (0, 4, 7))
    return own / tiles


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('runtime', type=Path)
    p.add_argument('out', type=Path, nargs='?', default=Path(tempfile.gettempdir()) / 'moonray-drag-pictures')
    p.add_argument('--scene', default='')
    p.add_argument('--move', type=float, default=0.01)
    p.add_argument('--whole', type=float, default=0.97)
    p.add_argument('--like', type=float, default=0.2, help='how far from the last picture one may be, of its light')
    p.add_argument('--steps', type=int, default=16)
    p.add_argument('--pace', type=float, default=0.06)
    p.add_argument('--rest', action='store_true')
    p.add_argument('--rhea', action='store_true')
    p.add_argument('--view', default='')
    p.add_argument('--film', default='', help="a film to look through, as the kit tells it: 'displayfilter_film stock=3'")
    p.add_argument('--env', action='append', default=[])
    a = p.parse_args()
    if (a.out / 'run').exists():  # the harness starts in a new folder: this check's own, of a run before, goes; no other
        if not (a.out / 'run/session').is_dir():
            raise SystemExit('%s is not of a run of this check: give another folder' % (a.out / 'run'))
        shutil.rmtree(a.out / 'run')
    a.out.mkdir(parents=True, exist_ok=True)
    files = a.scene.split('|') if a.scene and a.scene != 'guides' else []
    text = realtime(Path(files[0]).read_text(encoding='utf-8') if files else field() + (GUIDES if a.scene else ''))
    (a.out / 'scene.rdla').write_text(text, encoding='utf-8', newline='\n')
    steps = []
    for k in range(1, a.steps + 2):
        steps.append(a.out / ('step-%02d.rdla' % k))
        steps[-1].write_text(moved(text, a.move * min(k, a.steps)), encoding='utf-8', newline='\n')
    command = [sys.executable, '-B', str(ROOT / 'xpu2/interactive/session_harness.py'), '--exe', str(a.runtime / 'moonray_xpu2.exe'), '--output', str(a.out / 'run'),
               '--channel', '--keep-most', '4', '--timeout', '110']
    command += ['--keep-pictures', '1'] if a.rest else ['--keep-pictures', '2', '--drag', '--first-done', '--rest-after', '0.5', '--stop-after', str(a.pace)]
    for scene in [str(a.out / 'scene.rdla')] + files[1:]:
        command += ['--scene', scene]
    for step in steps[-1:] if a.rest else steps[:-1]:
        command += ['--delta', str(step)]
    command += ([] if a.rest else ['--release', str(steps[-1])]) + (['--view', a.view] if a.view else []) + (['--film', a.film] if a.film else [])
    for v in ([] if a.rhea else ['XPU2_SESSION_RHEA=0']) + a.env:
        command += ['--env', v]
    done = subprocess.run(command, capture_output=True, text=True, creationflags=0x08000000)
    if not (a.out / 'run/report.json').is_file():
        raise SystemExit('No report: %s' % done.stderr[-600:])
    report = json.loads((a.out / 'run/report.json').read_text(encoding='utf-8'))
    if report['fallback']:
        raise SystemExit('XPU2 left the scene: %s' % report['fallback'])
    sent = {n: t for t, kind, n in report['events'] if kind == 'SENT'}
    pictures = {}
    for path in (a.out / 'run').glob('frame-*-*.pfm'):
        n, t = path.stem.split('-')[1:]
        pictures.setdefault(int(n), []).append((float(t), path))
    last, shown, wrong = 2 if a.rest else a.steps + 2, [], []
    if a.rest:  # the scene as it comes up: from the moment it was ready
        sent[1] = next(float(line.split()[0]) for line in (a.out / 'run/protocol.log').read_text(encoding='utf-8').splitlines() if 'scene ready in' in line)
    names = {1: 'at rest', last: 'an edit' if a.rest else 'release'}
    end = blocks(a.out / ('run/frame-%d.pfm' % last))
    for n in sorted(pictures):
        if a.rest:
            end = blocks(a.out / ('run/frame-%d.pfm' % n))
        for t, path in sorted(pictures[n]):
            share, far = sampled(path), apart(blocks(path), end)
            (shown if n < last else []).append(n)
            if share < a.whole or far > a.like:
                wrong.append((n, share, far))
            print('%-9s %4d ms after it %s: samples in %3d %% of the view, %.2f from the last picture%s%s' % (
                names.get(n, 'step %d' % (n - 1)), round(1000 * (t - sent[n])), 'was ready' if n == 1 else 'was sent', round(100 * share), far,
                '' if share >= a.whole else '   NOT WHOLE', '' if far <= a.like else '   NOT LIKE IT'))
    if a.rest:
        print('%d pictures, %d wrong' % (sum(map(len, pictures.values())), len(wrong)))
        return 1 if wrong or set(pictures) != {1, 2} else 0
    seen = len(set(shown))
    print('%d of %d steps shown; %d pictures wrong' % (seen, a.steps, len(wrong)))
    return 1 if wrong or 3 * seen < a.steps else 0


if __name__ == '__main__':
    sys.exit(main())
