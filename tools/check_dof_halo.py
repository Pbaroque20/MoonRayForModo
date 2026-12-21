# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Measures tools/probe_gui_dof_halo.py's pictures: how much of the sky is left in the soft edges depth of field makes.

The ball is yellow (no blue) and the sky light grey, so at a soft edge, with the sky taken out, the colour has no blue:
  - environment: the Environment background against the sky times (1 - alpha), the share of the pixel's rays that reach
    the sky (1.0 where they agree);
  - leak: the blue of (beauty - Environment background) / alpha, as a share of the sky's blue (0 where none is left);
  - in the saved PNGs, the blue of the straight colour (premultiplied divided by its alpha) as a share of the sky's.
Each over the pixels whose alpha is between 0.05 and 0.95.

    python tools/check_dof_halo.py [test-results/dof-halo]
"""
import pathlib
import struct
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
RUNTIME = ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime'


def floats(path):
    """An image's first three channels (a single channel spread to three) as rows of (r, g, b) floats."""
    from moonray_modo import native  # noqa: F401
    with tempfile.TemporaryDirectory() as folder:
        target = pathlib.Path(folder) / 'x.pfm'
        info = subprocess.run([str(RUNTIME / 'oiiotool.exe'), '--info', str(path)], capture_output=True, text=True).stdout
        one = ', 1 channel' in info
        subprocess.run([str(RUNTIME / 'oiiotool.exe'), str(path), '--ch', '0,0,0' if one else '0,1,2', '-d', 'float', '-o', str(target)],
                       check=True, capture_output=True)
        data = target.read_bytes()
    head, rest = data.split(b'\n', 1)
    size, rest = rest.split(b'\n', 1)
    scale, body = rest.split(b'\n', 1)
    width, height = (int(v) for v in size.split())
    values = struct.unpack('<%df' % (3 * width * height), body[:12 * width * height])
    pixels = [values[3 * i:3 * i + 3] for i in range(width * height)]
    # PFM rows run bottom to top.
    return width, height, [pixels[(height - 1 - y) * width:(height - y) * width] for y in range(height)]


def measure(folder):
    folder = pathlib.Path(folder)
    found = {}
    files = {p.stem: p for p in folder.glob('*.exr')} | {p.stem: p for p in folder.glob('*.pfm')}
    if not {'beauty', 'alpha', 'environment_background'} <= set(files):
        return {'missing': sorted({'beauty', 'alpha', 'environment_background'} - set(files))}
    _, _, alpha = floats(files['alpha'])
    _, _, env = floats(files['environment_background'])
    clear = [env[y][x] for y in range(len(alpha)) for x in range(len(alpha[0])) if alpha[y][x][0] < 0.01]
    clear.sort(key=lambda c: c[2])
    sky = clear[len(clear) // 2] if clear else (0.0, 0.0, 0.0)
    found['sky'] = [round(v, 3) for v in sky]
    soft = [(y, x) for y in range(len(alpha)) for x in range(len(alpha[0])) if 0.05 < alpha[y][x][0] < 0.95]
    found['soft_pixels'] = len(soft)
    # What is left where nothing covers the pixel (alpha 0): the beauty less the Environment background, which is nothing
    # where the background holds all the camera sees past every surface. Something left there (a light seen directly)
    # is divided by the small alpha of a soft edge beside it, and is the light rim.
    _, _, beauty = floats(files['beauty'])
    clear_at = [(y, x) for y in range(len(alpha)) for x in range(len(alpha[0])) if alpha[y][x][0] < 0.005]
    if clear_at:
        left = [max(beauty[y][x][c] - env[y][x][c] for c in range(3)) for y, x in clear_at]
        seen = [max(beauty[y][x]) for y, x in clear_at]
        found['clear_pixels'] = len(clear_at)
        found['left_where_clear'] = {'mean': round(sum(left) / len(left), 4), 'max': round(max(left), 3),
                                     'share_over_0.05': round(sum(1 for v in left if v > 0.05) / len(left), 3),
                                     'beauty_mean_there': round(sum(seen) / len(seen), 4)}
    if not soft or sky[2] <= 0:
        return found
    ratio = [env[y][x][2] / (sky[2] * (1 - alpha[y][x][0])) for y, x in soft]
    found['environment_vs_sky_share'] = round(sum(ratio) / len(ratio), 3)
    for key in ('beauty', 'denoised_beauty'):
        if key not in files:
            continue
        _, _, colour = floats(files[key])
        leak = [(colour[y][x][2] - env[y][x][2]) / alpha[y][x][0] / sky[2] for y, x in soft]
        found['%s_leak' % key] = {'mean': round(sum(leak) / len(leak), 3), 'p95': round(sorted(leak)[int(0.95 * len(leak))], 3)}
    from test_save_image_types import png_pixels
    for png in sorted(folder.glob('*.png')):
        pixels = png_pixels(png)
        edges = [p for p in pixels if 0.05 < p[3] < 0.95]
        if not edges:
            found[png.stem] = 'no soft edges'
            continue
        premultiplied = 'premultiplied' in png.stem
        blue = [(p[2] / p[3] if premultiplied else p[2]) for p in edges]
        found[png.stem] = {'soft': len(edges), 'blue_mean': round(sum(blue) / len(blue), 3),
                           'blue_p95': round(sorted(blue)[int(0.95 * len(blue))], 3)}
    return found


def main():
    root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else ROOT / 'test-results/dof-halo')
    sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
    for engine in sorted(p for p in root.iterdir() if p.is_dir()):
        print('==', engine.name)
        for key, value in measure(engine).items():
            print('   %-28s %s' % (key, value))


if __name__ == '__main__':
    main()
