# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Compare the kit's Enhance: Modo (RJJ) patterns with Modo's own pictures of them (tools/probe_cl_rjj_reference.py),
outside Modo: each texture through tools/rjj_harness.cpp (modo_patterns.h as the renderers compile it) over the same
plane, beside Modo's picture.

    rjj_compare.py [label ...] [--build]

Prints, per texture, Modo's and the kit's mean, spread (standard deviation) and share of the plane above half its
range, and writes test-results/rjj-reference/compare_<label>.png: Modo's on the left, the kit's on the right. The
patterns are not Modo's code (modo_patterns.h is written after Modo's look): they are matched in look and in these
numbers, not pixel for pixel."""
import json
import math
import os
import pathlib
import struct
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
REF = ROOT / 'test-results/rjj-reference'
HARNESS = ROOT / 'build/rjj/rjj_harness.exe'
GXX = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
RUNTIME = ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime'
OIIO = RUNTIME / 'oiiotool.exe'


def build():
    env = dict(os.environ, PATH=str(GXX.parent) + os.pathsep + os.environ.get('PATH', ''))
    HARNESS.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run([str(GXX), '-O2', '-std=c++17', '-o', str(HARNESS), str(ROOT / 'tools/rjj_harness.cpp')], check=True, env=env)


def read_pfm(path):
    data = path.read_bytes()
    head, rest = data.split(b'\n', 1)
    dims, rest = rest.split(b'\n', 1)
    scale, rest = rest.split(b'\n', 1)
    w, h = (int(v) for v in dims.split())
    channels = 3 if head.strip() == b'PF' else 1
    values = struct.unpack(('<' if float(scale) < 0 else '>') + '%df' % (w * h * channels), rest[:w * h * channels * 4])
    # Top row first, luminance.
    rows = []
    for y in range(h - 1, -1, -1):
        row = []
        for x in range(w):
            i = (y * w + x) * channels
            row.append(values[i] if channels == 1 else .2126 * values[i] + .7152 * values[i + 1] + .0722 * values[i + 2])
        rows.append(row)
    return w, h, rows


def modo_picture(label, size):
    """Modo's render as a PFM of size x size (through a float TIFF: oiiotool's own PFM writer turns row blocks over)."""
    exr = sorted(REF.glob(label + '*.exr'))
    if not exr:
        return None
    tif, pfm = REF / ('modo_%s.tif' % label), REF / ('modo_%s.pfm' % label)
    env = dict(os.environ, PATH=str(RUNTIME) + os.pathsep + os.environ.get('PATH', ''))
    subprocess.run([str(OIIO), str(exr[0]), '--ch', 'R,G,B', '--resize', '%dx%d' % (size, size), '-d', 'float', '--compression', 'none',
                    '-o', str(tif)], check=True, env=env, capture_output=True)
    subprocess.run([str(OIIO), str(tif), '-o', str(pfm)], check=True, env=env, capture_output=True)
    return pfm


def stats(rows):
    flat = [v for row in rows for v in row]
    mean = sum(flat) / len(flat)
    spread = math.sqrt(sum((v - mean) ** 2 for v in flat) / len(flat))
    low, high = min(flat), max(flat)
    half = low + 0.5 * (high - low)
    share = sum(1 for v in flat if v > half) / len(flat) if high > low else 0.0
    return mean, spread, share


def picture(path_a, path_b, out):
    env = dict(os.environ, PATH=str(RUNTIME) + os.pathsep + os.environ.get('PATH', ''))
    subprocess.run([str(OIIO), str(path_a), '--ch', 'R,G,B', str(path_b), '--ch', 'R,G,B', '--mosaic', '2x1', '--colorconvert', 'linear', 'sRGB',
                    '-d', 'uint8', '-o', str(out)], check=True, env=env, capture_output=True)


def compare(label, size=128):
    spec = json.loads((REF / (label + '.json')).read_text())
    data = spec['data']
    case = REF / ('case_%s.txt' % label)
    numbers = [data['pattern'], data['type']] + list(data['settings']) + [v for row in data['rows'] for v in row] + list(data['color1']) + list(data['color2'])
    case.write_text(' '.join(repr(float(v)) if i > 1 else str(int(v)) for i, v in enumerate(numbers)))
    mine = REF / ('kit_%s.pfm' % label)
    subprocess.run([str(HARNESS), str(case), str(mine), str(size), '3', spec.get('facing', 'floor'), str(spec.get('half', 1.0))], check=True)
    theirs = modo_picture(label, size)
    if theirs is None:
        return None
    a, b = stats(read_pfm(theirs)[2]), stats(read_pfm(mine)[2])
    picture(theirs, mine, REF / ('compare_%s.png' % label))
    return a, b


def main():
    args = [a for a in sys.argv[1:] if not a.startswith('--')]
    if '--build' in sys.argv or not HARNESS.is_file():
        build()
    labels = args or sorted(p.stem for p in REF.glob('proc_*.json'))
    print('%-28s %-26s %-26s' % ('texture', 'Modo mean/spread/share', 'kit mean/spread/share'))
    for label in labels:
        got = compare(label)
        if got is None:
            print('%-28s no Modo picture' % label)
            continue
        (ma, sa, ha), (mb, sb, hb) = got
        print('%-28s %.3f %.3f %.2f          %.3f %.3f %.2f' % (label, ma, sa, ha, mb, sb, hb))


if __name__ == '__main__':
    main()
