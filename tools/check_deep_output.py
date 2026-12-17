# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Save a Deep EXR, checked again (the user, 2026-12-17: re-check deep EXR and OpenDCX 2): a cube before a backdrop,
written by the kit (rdla.scene_text with the deep settings and a deep file, as render.py asks for one) in OpenEXR 2 and
OpenDCX 2, rendered by MoonRay and by XPU2 (its session through xpu2/interactive/session_harness.py). For each file: it
is a deep OpenEXR, its channels (OpenDCX's subpixel mask and flags where asked for, OpenEXR 2's none), the deep settings
in the scene's text, and the deep image flattened (oiiotool --flatten) against the beauty rendered beside it.

check_deep_output.py [moonray bin folder] [xpu2 runtime folder]; writes test-results/deep-check/report.json."""
import json
import os
import pathlib
import struct
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'kit/MoonRayForModo/python'), str(ROOT / 'tools/soak')]
from moonray_modo import native, rdla  # noqa: E402
from judge_outputs import exr_header  # noqa: E402

MOONRAY = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / 'build/native-renderer-avx/bin'
KIT = pathlib.Path(os.environ['APPDATA']) / 'Luxology/Kits/MoonRayForModo'
XPU2 = pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else KIT / 'runtime-xpu2'
RUNTIME = KIT / 'runtime'
OUT = ROOT / 'test-results/deep-check'
OUT.mkdir(parents=True, exist_ok=True)
W, H = 96, 64


def box(identity, low, high, material):
    (x0, y0, z0), (x1, y1, z1) = low, high
    v = [[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0], [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]]
    f = [[0, 3, 2, 1], [4, 5, 6, 7], [0, 1, 5, 4], [1, 2, 6, 5], [2, 3, 7, 6], [3, 0, 4, 7]]
    return {'identity': identity, 'name': identity, 'material': material, 'vertices': v, 'faces': f, 'matrix': rdla.IDENTITY}


def scene(fmt, deep_file):
    camera = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 6, 1]
    return {'camera': {'matrix': camera, 'film_mm': 36, 'focal_mm': 50},
            'lights': [{'kind': 'DistantLight', 'identity': 'sun', 'name': 'Sun', 'color': [1, 1, 1], 'intensity': 3.0, 'angle': 1.0,
                        'matrix': [1, 0, 0, 0, 0, 0.8, 0.6, 0, 0, -0.6, 0.8, 0, 0, 0, 0, 1]}],
            'materials': {'cube': {'name': 'Cube', 'color': [0.8, 0.3, 0.1]}, 'back': {'name': 'Back', 'color': [0.2, 0.5, 0.8]}},
            'meshes': [box('cube', (-0.7, -0.7, -0.7), (0.7, 0.7, 0.7), 'cube'), box('back', (-6, -4, -4.2), (6, 4, -4.0), 'back')],
            'deep': {'enabled': True, 'format': fmt, 'curvature': 30.0, 'z': 1.5, 'volume': 12}, '_deep_file': str(deep_file)}


def pfm(path):
    d = path.read_bytes()
    p = d.split(b'\n', 3)
    w, h = map(int, p[1].split())
    return w, h, struct.unpack('<%df' % (w * h * 3), p[3][:w * h * 12])


def flat_against(env, deep, beauty, name):
    """The deep image flattened, against the beauty: the mean of each channel's difference over the beauty's mean."""
    tool = str(RUNTIME / 'oiiotool.exe')
    a, b = OUT / (name + '_flat.pfm'), OUT / (name + '_beauty.pfm')
    subprocess.run([tool, str(deep), '--flatten', '--ch', 'R,G,B', '-d', 'float', '-o', str(a)], env=env, check=True, capture_output=True)
    subprocess.run([tool, str(beauty), '--ch', 'R,G,B', '-d', 'float', '-o', str(b)], env=env, check=True, capture_output=True)
    _, _, fa = pfm(a)
    _, _, fb = pfm(b)
    diff = [sum(abs(fa[i] - fb[i]) for i in range(c, len(fa), 3)) for c in range(3)]
    mean = [sum(fb[i] for i in range(c, len(fb), 3)) for c in range(3)]
    return [round(d / max(1e-9, m), 4) for d, m in zip(diff, mean)]


def describe(path):
    head = exr_header(path)
    part = head['parts'][0]
    return {'deep': head['deep'], 'type': part['type'], 'channels': [c for c, _ in part['channels']]}


def main():
    env = native.environment(RUNTIME)
    report = {}
    for fmt, label in ((0, 'exr2'), (1, 'dcx2')):
        deep = OUT / ('moonray_%s.deep.exr' % label)
        beauty = OUT / ('moonray_%s.exr' % label)
        for stale in (deep, beauty):
            if stale.exists():
                stale.unlink()
        text = rdla.scene_text(scene(fmt, deep), W, H, 16, 0.0, str(beauty))
        source = OUT / ('%s.rdla' % label)
        source.write_text(text, encoding='utf-8')
        entry = {'settings': [line.strip() for line in text.splitlines() if line.strip().startswith('["deep_')]}
        run_env = dict(env)
        run_env['PATH'] = str(MOONRAY) + ';' + str(RUNTIME) + ';' + run_env['PATH']
        done = subprocess.run([str(MOONRAY / 'moonray.exe')] + native.arguments(source, beauty, mode='scalar'), env=run_env, capture_output=True, text=True)
        entry['moonray_exit'] = done.returncode
        if deep.exists():
            entry['moonray'] = describe(deep)
            entry['moonray_flat_vs_beauty'] = flat_against(env, deep, beauty, 'moonray_' + label)
        else:
            entry['moonray'] = 'no deep file: ' + (done.stdout + done.stderr)[-600:]
        # XPU2: the same scene, the files at their own names.
        xdeep, xbeauty = OUT / ('xpu2_%s.deep.exr' % label), OUT / ('xpu2_%s.exr' % label)
        for stale in (xdeep, xbeauty):
            if stale.exists():
                stale.unlink()
        xsource = OUT / ('x_%s.rdla' % label)
        xsource.write_text(rdla.scene_text(scene(fmt, xdeep), W, H, 16, 0.0, str(xbeauty)), encoding='utf-8')
        xenv = dict(env)
        xenv['PATH'] = str(XPU2) + ';' + str(RUNTIME) + ';' + xenv['PATH']
        xenv['RDL2_DSO_PATH'] = str(XPU2)
        xenv['REZ_MOONRAY_ROOT'] = str(XPU2)
        harness = ROOT / 'xpu2/interactive/session_harness.py'
        done = subprocess.run([sys.executable, str(harness), '--exe', str(XPU2 / 'moonray_xpu2.exe'), '--scene', str(xsource),
                               '--output', str(OUT / ('x_' + label)), '--timeout', '300'], env=xenv, capture_output=True, text=True)
        entry['xpu2_report'] = (done.stdout or '')[-400:]
        if xdeep.exists():
            entry['xpu2'] = describe(xdeep)
            if xbeauty.exists():
                entry['xpu2_flat_vs_beauty'] = flat_against(env, xdeep, xbeauty, 'xpu2_' + label)
        else:
            entry['xpu2'] = 'no deep file'
        report[label] = entry
        print(label, json.dumps({k: v for k, v in entry.items() if k != 'xpu2_report'}, indent=1)[:1500])
    (OUT / 'report.json').write_text(json.dumps(report, indent=1), encoding='utf-8')


if __name__ == '__main__':
    main()
