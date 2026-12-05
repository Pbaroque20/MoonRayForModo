# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""OpenQMC sampling measured (the Source Override MOONRAY_MODO_OPENQMC, tools/port_openqmc.py): a scene rendered by
MoonRay at equal samples with the switch off and on, each against one reference of many samples (the switch off), in
the execution modes asked. Prints, per mode and sample count, each picture's mean against the reference's (the same
picture must come out: within noise) and its relMSE (the noise left: lower is better), and writes report.json.

measure_openqmc.py <runtime> <scene.rdla> <out folder> [--modes xpu,vector,scalar] [--samples 4,16,64] [--reference 1024]
                   [--res 0.25]

Pixel samples are MoonRay's pixel_samples scene variable (the side of its grid: n x n a pixel)."""
import argparse
import json
import os
import struct
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kit/MoonRayForModo/python'), str(ROOT / 'tools/soak')]


def render(runtime, scene, out, mode, side, res, openqmc, timeout):
    from moonray_modo import native
    exr = out / ('%s_%d_%s.exr' % (mode, side, 'oqmc' if openqmc else 'moonray'))
    if exr.is_file() and exr.stat().st_mtime > scene.stat().st_mtime:
        return exr, None
    env = dict(native.environment(runtime), MOONRAY_MODO_OPENQMC='1' if openqmc else '0')
    began = time.time()
    # The scene's binary part beside it (its meshes, as MoonRay's example scenes keep them): without it MoonRay renders
    # a scene with no geometry for as long as it takes.
    inputs = ['-in', str(scene)] + (['-in', str(scene.with_suffix('.rdlb'))] if scene.with_suffix('.rdlb').is_file() else [])
    done = subprocess.run([str(runtime / 'moonray.exe')] + inputs + ['-out', str(exr), '-exec_mode', mode, '-res', str(res),
                           '-scene_var', 'pixel_samples', str(side)], env=env, cwd=str(scene.parent), capture_output=True,
                          text=True, timeout=timeout)
    if done.returncode or not exr.is_file():
        raise SystemExit('moonray failed (%s, %d, openqmc %s):\n%s' % (mode, side, openqmc, (done.stdout + done.stderr)[-1500:]))
    return exr, time.time() - began


def pixels(runtime, exr):
    from judge import read_pfm, to_pfm
    pfm = exr.with_suffix('.pfm')
    if not pfm.is_file() or pfm.stat().st_mtime < exr.stat().st_mtime:
        to_pfm(runtime, exr, pfm)
    return read_pfm(pfm)[2]


def compare(values, reference):
    mean = sum(values) / len(values)
    want = sum(reference) / len(reference)
    rel = sum((v - r) ** 2 / (r * r + 1e-2) for v, r in zip(values, reference)) / len(values)
    return mean, want, rel


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('runtime')
    ap.add_argument('scene')
    ap.add_argument('out')
    ap.add_argument('--modes', default='xpu,vector,scalar')
    ap.add_argument('--samples', default='2,4,8')
    ap.add_argument('--reference', type=int, default=32)
    ap.add_argument('--res', type=float, default=0.25)
    ap.add_argument('--timeout', type=int, default=7200)
    a = ap.parse_args()
    runtime, scene, out = Path(a.runtime).resolve(), Path(a.scene).resolve(), Path(a.out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    modes = [m for m in a.modes.split(',') if m]
    ref_exr, _ = render(runtime, scene, out, modes[0], a.reference, a.res, False, a.timeout)
    reference = pixels(runtime, ref_exr)
    report = {'scene': str(scene), 'reference': {'mode': modes[0], 'side': a.reference}, 'rows': []}
    for mode in modes:
        for side in (int(s) for s in a.samples.split(',')):
            row = {'mode': mode, 'side': side}
            for openqmc in (False, True):
                exr, took = render(runtime, scene, out, mode, side, a.res, openqmc, a.timeout)
                mean, want, rel = compare(pixels(runtime, exr), reference)
                key = 'openqmc' if openqmc else 'moonray'
                row[key] = {'mean': mean, 'relMSE': rel, 'seconds': took}
            row['reference_mean'] = want
            row['relMSE_ratio'] = row['openqmc']['relMSE'] / row['moonray']['relMSE'] if row['moonray']['relMSE'] else None
            report['rows'].append(row)
            print('%-6s %2dx%-2d  mean ref %.5f  moonray %.5f (relMSE %.5f)  openqmc %.5f (relMSE %.5f)  ratio %.3f' % (
                mode, side, side, want, row['moonray']['mean'], row['moonray']['relMSE'], row['openqmc']['mean'],
                row['openqmc']['relMSE'], row['relMSE_ratio'] or 0), flush=True)
    (out / 'report.json').write_text(json.dumps(report, indent=1))


if __name__ == '__main__':
    main()
