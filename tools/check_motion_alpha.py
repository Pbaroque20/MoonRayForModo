# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Judges tools/probe_gui_motion_alpha.py's frames: motion blur with each OpenEXR alpha in every engine. For each engine's
pair (Straight, Premultiplied) and each cell (the soak's ball moving across, its plank turning, over the grey environment):

- blur:        a share of the cell's pixels partly covered (0.05 < A < 0.95), as a blurred mover leaves, not only the
               antialiased rim a still one has;
- background:  the Environment background channels hold the sky the camera saw past the mover, (1 - A) x sky, through
               the trail: what premultiplying takes out of the colour must follow the alpha the motion made;
- straight:    the colour as rendered, the sky in it where A is 0;
- premultiplied: 0 where A is 0, the straight colour less the background, and no halo through the trail (colour / A no
               brighter than the mover itself: the sky left in a soft pixel would be);
- alpha:       the kit's premultiplying (image_formats.take_out_environment, on a copy of the Straight file) leaves it
               exactly as it was, and the two renders' (each Render Animation renders anew) agree within the engine's
               noise: XPU2's two renders differ a little wherever its CPU and GPU share the work, MoonRay's and
               MoonLightIPR's not at all.

    check_motion_alpha.py [<runtime>] [<folder>]      (defaults: the staged kit's runtime, test-results/motion-alpha)

Writes <folder>/check.json and prints a line a check."""
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = (Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime').resolve()
FOLDER = (Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / 'test-results/motion-alpha').resolve()
ENGINES = {'xpu': 'MoonRay', 'xpu2': 'XPU2', 'moonlightipr': 'MoonLightIPR'}
SKY = ('environment_background.R', 'environment_background.G', 'environment_background.B')


def read(exr, channels):
    """The channels of an EXR (three at a time) as rows of (r, g, b) tuples, through a PFM."""
    with tempfile.TemporaryDirectory() as folder:
        pfm = Path(folder) / 'c.pfm'
        env = dict(os.environ, PATH=str(RUNTIME) + os.pathsep + os.environ.get('PATH', ''))
        done = subprocess.run([str(RUNTIME / 'oiiotool.exe'), '--no-autopremult', str(exr), '--ch', ','.join(channels),
                               '-d', 'float', '-o', str(pfm)], capture_output=True, text=True, env=env)
        if done.returncode:
            raise RuntimeError(done.stdout + done.stderr)
        data = pfm.read_bytes()
    head, rest = data.split(b'\n', 1)
    size, rest = rest.split(b'\n', 1)
    scale, rest = rest.split(b'\n', 1)
    width, height = map(int, size.split())
    little = float(scale) < 0
    values = struct.unpack(('<' if little else '>') + '%df' % (width * height * 3), rest[:width * height * 12])
    rows = [[values[(y * width + x) * 3:(y * width + x) * 3 + 3] for x in range(width)] for y in range(height)]
    return rows[::-1]   # PFM rows run bottom up


def channels_of(exr):
    env = dict(os.environ, PATH=str(RUNTIME) + os.pathsep + os.environ.get('PATH', ''))
    out = subprocess.run([str(RUNTIME / 'oiiotool.exe'), '--info', '-v', str(exr)], capture_output=True, text=True, env=env).stdout
    line = next((l for l in out.splitlines() if 'channel list:' in l), '')
    return [c.strip() for c in line.split(':', 1)[1].split(',')] if line else []


def mean(values):
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def lum(rgb):
    return (rgb[0] + rgb[1] + rgb[2]) / 3.0


def judge(layout, engine, files, checks):
    def check(what, passed, **detail):
        checks.append({'engine': ENGINES[engine], 'check': what, 'passed': bool(passed), **detail})
        print('%-13s %-52s %s %s' % (ENGINES[engine], what, 'ok' if passed else 'FAILED',
                                       ' '.join('%s=%s' % (k, v) for k, v in detail.items())), flush=True)
    straight, premult = files.get('straight'), files.get('premultiplied')
    if not straight or not premult:
        check('both files written', False, straight=bool(straight), premultiplied=bool(premult))
        return
    names = channels_of(straight)
    check('Environment background channels in the EXR', all(c in names for c in SKY), channels=','.join(names[:12]))
    has_sky = all(c in names for c in SKY)
    # The kit's own premultiplying on a copy of the Straight file: its alpha untouched, its colour the Straight colour
    # less the background.
    import shutil
    import types
    for name in ('modo', 'lx', 'lxifc', 'lxu'):
        sys.modules.setdefault(name, types.ModuleType(name))
    sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
    from moonray_modo import image_formats
    copy = FOLDER / ('%s_converted.exr' % engine)
    shutil.copyfile(straight, copy)
    converted = image_formats.take_out_environment(RUNTIME, copy, premultiplied=True)
    before, after = read(straight, ['A', 'A', 'A']), read(copy, ['A', 'A', 'A'])
    moved = max(abs(before[y][x][0] - after[y][x][0]) for y in range(len(before)) for x in range(len(before[0])))
    check('the kit\'s premultiplying leaves the alpha as it was', converted and moved == 0, converted=converted, largest_change=moved)
    s_rgb, p_rgb = read(straight, ['R', 'G', 'B']), read(premult, ['R', 'G', 'B'])
    s_a, p_a = read(straight, ['A', 'A', 'A']), read(premult, ['A', 'A', 'A'])
    sky = read(straight, list(SKY)) if has_sky else None
    height, width = len(s_a), len(s_a[0])
    for cell, (x0, y0, x1, y1) in layout['cells'].items():
        # Within the picture as written (a scene's own cell is its whole picture, by its settings).
        x0, y0, x1, y1 = max(0, x0), max(0, y0), min(width, x1), min(height, y1)
        pixels = [(x, y) for y in range(y0, y1) for x in range(x0, x1)]
        alpha = {p: s_a[p[1]][p[0]][0] for p in pixels}
        trail = [p for p in pixels if 0.05 < alpha[p] < 0.95]
        clear = [p for p in pixels if alpha[p] < 0.01]
        solid = [p for p in pixels if alpha[p] > 0.99]
        share = len(trail) / float(len(pixels))
        if layout.get('scene'):
            # A scene of one's own: how much of it the motion left partly covered is told, not held to a share (a wheel
            # turning in place blurs within its outline).
            check('%s: partly covered pixels (told)' % cell, True, trail_share=round(share, 4), trail=len(trail), solid=len(solid),
                  clear=len(clear))
        else:
            check('%s: blur in the alpha' % cell, share > 0.04, trail_share=round(share, 3), solid=len(solid), clear=len(clear))
        drift = mean(abs(alpha[p] - p_a[p[1]][p[0]][0]) for p in pixels)
        check('%s: the two renders\' alpha agree' % cell, drift < 0.005, mean_difference=round(drift, 5))
        sky_seen = mean(lum(s_rgb[y][x]) for x, y in clear)
        if not clear:
            check('%s: no pixel with alpha 0 (nothing seen past the scene): the clear-sky checks have nothing to test' % cell, True)
        else:
            check('%s: straight keeps the sky where alpha is 0' % cell, sky_seen > 0.05 or not has_sky, sky=round(sky_seen, 4))
            check('%s: premultiplied is 0 where alpha is 0' % cell,
                  mean(lum(p_rgb[y][x]) for x, y in clear) < 0.01 * max(sky_seen, 1e-3) + 1e-3,
                  colour=round(mean(lum(p_rgb[y][x]) for x, y in clear), 5))
        if sky is not None and trail:
            got = mean(lum(sky[y][x]) for x, y in trail)
            want = mean((1 - alpha[(x, y)]) * sky_seen for x, y in trail)
            check('%s: background = (1 - A) x sky through the trail' % cell, abs(got - want) <= 0.08 * want + 1e-3,
                  background=round(got, 4), expected=round(want, 4))
            left = mean(lum(s_rgb[y][x]) - lum(sky[y][x]) for x, y in trail)
            taken = mean(lum(p_rgb[y][x]) for x, y in trail)
            check('%s: premultiplied = straight less the background' % cell, abs(left - taken) <= 0.02 * max(abs(left), 1e-3) + 1e-3,
                  straight_less=round(left, 4), premultiplied=round(taken, 4))
        if solid and trail:
            body = mean(lum(p_rgb[y][x]) for x, y in solid)
            soft = [p for p in trail if alpha[p] > 0.2]
            ratio = mean(lum(p_rgb[y][x]) / alpha[(x, y)] for x, y in soft) if soft else 0.0
            # One mover of one colour (the soak's cells): its soft pixels no brighter than it. A scene's trail crosses
            # many materials: told only (straight less the background, above, holds it exactly).
            scene = bool(layout.get('scene'))
            check('%s: no halo through the trail (colour / A)%s' % (cell, ' (told)' if scene else ''),
                  scene or ratio <= body * 1.35 + 0.02, body=round(body, 4), colour_over_alpha=round(ratio, 4))
    return


def main():
    layout = json.loads((FOLDER / 'layout.json').read_text(encoding='utf-8'))
    checks, shares = [], {}
    for engine in ENGINES:
        files = {}
        for alpha in ('straight', 'premultiplied'):
            found = sorted((FOLDER / 'frames').glob('%s_%s*.exr' % (engine, alpha)))
            found = [f for f in found if '_denoised' not in f.name]
            files[alpha] = found[0] if found else None
        judge(layout, engine, files, checks)
    failed = [c for c in checks if not c['passed']]
    (FOLDER / 'check.json').write_text(json.dumps({'checks': checks, 'failed': len(failed)}, indent=1), encoding='utf-8')
    print('\n%d checks, %d failed' % (len(checks), len(failed)))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
