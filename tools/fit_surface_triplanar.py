# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Reads tools/probe_cl_surface_triplanar.py's renders: for each pixel of the ball, the point the camera ray meets, the
three planes' coordinates there (X plane (z, y), Y plane (x, z), Z plane (x, y), each + 0.5, over the locator's size),
and the planes' weights solved from the red (u) and green (v) Modo drew, the weights adding to 1. Then how well the
rule weight_i = max(|a_i| - t, 0) ** (1 + 25 * hardness) fits, with a the normal or the place over the size, for t
from 0 to 0.7. fit_surface_triplanar.py <folder> [case ...]  (PFMs made beside the EXRs by the runtime's oiiotool)"""
import json
import math
import os
import struct
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / 'test-results/camera-lights/runtime'


def read_pfm(path):
    data = Path(path).read_bytes()
    parts = data.split(b'\n', 3)
    w, h = map(int, parts[1].split())
    scale = float(parts[2])
    values = struct.unpack(('<' if scale < 0 else '>') + '%df' % (w * h * 3), parts[3][:w * h * 12])
    return w, h, values


def pixels(folder, case):
    exr = folder / ('modo_%s.Final Color Output.0001.exr' % case)
    pfm = folder / ('modo_%s.pfm' % case)
    env = dict(os.environ, PATH=str(RUNTIME) + os.pathsep + os.environ.get('PATH', ''))
    subprocess.run([str(RUNTIME / 'oiiotool.exe'), str(exr), '--ch', 'R,G,B', '-o', str(pfm)], env=env, check=True)
    return read_pfm(pfm)


def main():
    folder = Path(sys.argv[1])
    report = json.loads((folder / 'report.json').read_text(encoding='utf-8'))
    d, a, f = report['distance'], report['aperture'], report['focal']
    cases = sys.argv[2:] or [c for c in report['cases'] if c != 'planar']
    found = {}
    for case in cases:
        hardness = float(report['cases'][case]['locator']['triplanarBlending'])
        size = abs(report['cases'][case]['matrix'][0]) or 1.0
        w, h, v = pixels(folder, case)
        samples = []
        for j in range(h):
            for i in range(w):
                # PFM rows run bottom up.
                fx = ((i + .5) / w - .5) * a
                fy = ((j + .5) / h - .5) * a
                n = math.sqrt(fx * fx + fy * fy + f * f)
                dx, dy, dz = fx / n, fy / n, -f / n
                b = d * dz
                c = d * d - .25
                disc = b * b - c
                if disc <= 0:
                    continue
                t = -b - math.sqrt(disc)
                x, y, z = dx * t, dy * t, d + dz * t
                if abs(x) > .48 or abs(y) > .48:
                    continue
                R, G = v[(j * w + i) * 3], v[(j * w + i) * 3 + 1]
                samples.append((x, y, z, R, G))
        # Solved weights where the coordinates differ enough to tell the planes apart.
        solved = []
        for x, y, z, R, G in samples:
            qx, qy, qz = x / size, y / size, z / size
            if abs(qz - qx) < .08 or abs(qz - qy) < .08:
                continue
            wx = (R - (qx + .5)) / (qz - qx)
            wy = (G - (qy + .5)) / (qz - qy)
            solved.append((x / .5, y / .5, z / .5, qx, qy, qz, wx, wy, 1 - wx - wy))
        best = None
        for basis in ('normal', 'place'):
            for t10 in range(0, 71, 5):
                thr = t10 / 100.0
                power = 1 + 25 * hardness
                err, count = 0.0, 0
                for nx, ny, nz, qx, qy, qz, wx, wy, wz in solved:
                    s = (nx, ny, nz) if basis == 'normal' else (qx * 2, qy * 2, qz * 2)
                    raw = [max(abs(c) - thr, 0.0) ** power for c in s]
                    total = sum(raw)
                    if total <= 0:
                        continue
                    p = [r / total for r in raw]
                    err += (p[0] - wx) ** 2 + (p[1] - wy) ** 2
                    count += 1
                rms = math.sqrt(err / max(1, count))
                if best is None or rms < best[0]:
                    best = (rms, basis, thr, count)
        found[case] = {'hardness': hardness, 'size': size, 'pixels': len(samples), 'solved': len(solved),
                       'best': {'rms': round(best[0], 4), 'basis': best[1], 'threshold': best[2], 'used': best[3]},
                       'some': [[round(c, 3) for c in s] for s in solved[:: max(1, len(solved) // 12)]]}
        print(case, found[case]['best'], flush=True)
    (folder / 'fit.json').write_text(json.dumps(found, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
