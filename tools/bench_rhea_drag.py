# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A camera drag in XPU2 RT (Rhea) outside Modo, for timing each step (the user, 2026-12-14: "on a heavy scene like
christmas tree, what other ways can we optimize so that camera drags update even quicker"; "do 1-6").

    bench_rhea_drag.py --runtime <runtime-xpu2> --scene <scene.rdla> [--binary <scene.rdlb>] --out <folder>
                       [--steps 60] [--step 0.01] [--every 0.03] [--env KEY=VALUE ...]

The scene (tools/probe_cl_scene_export_xpu2.py's export) is made what the preview hands XPU2 RT: the picture at --size,
XPU2's sampling generations with realtime on and Rhea's outputs (rdla.rhea_lines) added where it has none, Rhea's look
(--draft) in the session's draft.txt. It is loaded, its first frame let finish, then the render camera moved --steps times
by --step scene units along its own X, each move a camera-only edit as the kit sends a drag's step (rdla.camera_delta: the
camera's node_xform alone) with the drag mark, --every seconds after the last was applied, then released. From the
session's lines: each step's Rhea picture (its total, its first picture, its stages, its rays on the card and the store
sent with it) and the gaps between the pictures handed over. <out>/bench.json. Measured on the Christmas Tree, 2026-12-14:
Rhea's step 65 ms (58 in Modo), its first hits on the card 33 ms of it."""
import argparse
import json
import re
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]


def camera(text):
    """The scene's camera block: its class and node_xform's sixteen numbers."""
    found = re.search(r'(\w*Camera)\("/modo/camera"\)\s*\{[^}]*?\["node_xform"\]\s*=\s*Mat4\(([^)]*)\)', text, re.S)
    if not found:
        raise SystemExit('no /modo/camera node_xform in the scene')
    return found.group(1), [float(v) for v in found.group(2).split(',')]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--runtime', type=Path, required=True)
    p.add_argument('--scene', type=Path, required=True)
    p.add_argument('--binary', type=Path)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--steps', type=int, default=60)
    p.add_argument('--step', type=float, default=0.01)
    p.add_argument('--every', type=float, default=0.03)
    p.add_argument('--moonray', type=Path, default=HERE / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime/moonray.exe')
    p.add_argument('--env', action='append', default=[])
    p.add_argument('--draft', default='on hybrid', help="Rhea's look (the session's draft.txt)")
    p.add_argument('--size', default='432x576', help="the picture's size, as the preview renders it (the Christmas Tree's "
                   "preview in Modo: 432 x 576)")
    a = p.parse_args()
    out = a.out.resolve()
    out.mkdir(parents=True, exist_ok=True)
    text = a.scene.read_text(encoding='utf-8')
    kind, m = camera(text)
    # As the preview hands it over with RT on (rdla.py: XPU2's sampling generations, realtime its ninth value; an export
    # to a file has none), at the preview's size.
    width, height = (int(v) for v in a.size.split('x'))
    text = re.sub(r'\["image_width"\] = \d+', '["image_width"] = %d' % width, text, count=1)
    text = re.sub(r'\["image_height"\] = \d+', '["image_height"] = %d' % height, text, count=1)
    if 'UserData("/modo/xpu2/generations")' not in text:
        text += ('\nUserData("/modo/xpu2/generations") {\n  ["float_key"] = "xpu2_generations",\n'
                 '  ["float_values_0"] = {2, 1, 2, 0, 10, 4, 30, 1, 1, 1},\n}\n')
    # And Rhea's outputs, as render.py has the scene written for XPU2 RT (rdla.rhea_lines): without them the session
    # renders XPU2's frames alone ("the scene lacks Rhea's outputs").
    sys.path.insert(0, str(HERE / 'kit/MoonRayForModo/python'))
    from moonray_modo import rdla
    if 'RenderOutput("/%s")' % rdla.RHEA_OUTPUTS[0][0] not in text:
        text += '\n' + '\n'.join(rdla.rhea_lines((out / 'rhea.exr').as_posix())) + '\n'
    realtime = out / 'scene-rt.rdla'
    realtime.write_text(text, encoding='utf-8')
    a.scene = realtime
    deltas = []
    # Along the camera's own X (row 0 of the row-vector matrix), as a sideways drag.
    for k in range(1, a.steps + 2):
        moved = list(m)
        for i in range(3):
            moved[12 + i] = m[12 + i] + m[i] * a.step * k
        path = out / ('step-%03d.rdla' % k)
        path.write_text('%s("/modo/camera") {\n  ["node_xform"] = Mat4(%s),\n}\n' % (kind, ', '.join('%.12g' % v for v in moved)), encoding='utf-8')
        deltas.append(path)
    release = deltas.pop()
    harness = out / 'harness'
    if harness.exists():
        import shutil
        shutil.rmtree(harness)
    scenes = ['--scene', str(a.scene)] + (['--scene', str(a.binary)] if a.binary else [])
    args = [sys.executable, str(HERE / 'xpu2/interactive/session_harness.py'), '--exe', str(a.runtime / 'moonray_xpu2.exe'), *scenes,
            '--output', str(harness), '--drag', '--first-done', '--rest-after', '3', '--stop-after', str(a.every),
            '--release', str(release), '--timeout', '900',
            '--env', 'MOONRAY_XPU2_MOONRAY=%s' % a.moonray, '--env', 'XPU2_SESSION_RT_ENGINE=rhea',
            # The kit's default look (native.xpu2_rhea_style: hybrid, its outlines on).
            '--draft', a.draft]
    for d in deltas:
        args += ['--delta', str(d)]
    for e in a.env:
        args += ['--env', e]
    done = subprocess.run(args, capture_output=True, text=True)
    lines = (harness / 'protocol.log').read_text(encoding='utf-8', errors='replace').splitlines() if (harness / 'protocol.log').exists() else []
    steps, gaps, shown = [], [], []
    number = r'([0-9.]+)'
    for line in lines:
        if 'ahead of the GPU in' in line and "a drag's step" in line:
            got = {'total': re.search(r'ahead of the GPU in ' + number + ' s', line), 'first': re.search(r'first picture ' + number + ' s', line),
                   'coarse_rays': re.search(r'coarse rays ' + number + ' ms', line), 'rings_rays': re.search(r"rings' rays " + number + ' ms', line),
                   'rays_made': re.search(r'rays made ' + number + ' ms', line), 'shaded': re.search(r'shaded ' + number + ' ms', line),
                   'fills': re.search(r'fills ' + number + ' ms', line), 'coarse_picture': re.search(r'coarse picture ' + number + ' ms', line),
                   'fxaa': re.search(r'FXAA ' + number + ' ms', line), 'shown': re.search(r'shown ' + number + ' ms', line)}
            step = {k: float(v.group(1)) for k, v in got.items() if v}
            card = re.search(r'(\d+) rays, (\d+) of them on the graphics card in ' + number + ' ms', line)
            if card:
                step.update(rays=float(card.group(1)), card_rays=float(card.group(2)), card_ms=float(card.group(3)))
            steps.append(step)
        elif steps and 'store sent' in line:
            sent = re.search(r'store sent ' + number + ' MB, ' + number + ' ms', line)
            if sent:
                steps[-1].update(store_mb=float(sent.group(1)), store_ms=float(sent.group(2)))
        stamp = re.match(r'\s*([0-9.]+)\s', line)
        if stamp and '@@MODO_SHARED' in line:
            shown.append(float(stamp.group(1)))
    for x, y in zip(shown, shown[1:]):
        gaps.append(round((y - x) * 1000, 1))

    def summary(key):
        values = [s[key] for s in steps if key in s]
        if not values:
            return None
        scale = 1000 if key in ('total', 'first') else 1
        return {'median': round(statistics.median(values) * scale, 1), 'max': round(max(values) * scale, 1), 'n': len(values)}
    report = {'harness': done.stdout.strip().splitlines()[-1:] if done.stdout else [], 'steps': len(steps),
              'ms': {k: summary(k) for k in ('total', 'first', 'coarse_rays', 'rings_rays', 'rays_made', 'shaded', 'fills', 'coarse_picture', 'fxaa',
                                             'shown', 'card_ms', 'store_ms', 'store_mb', 'rays', 'card_rays')},
              'pictures_handed_over': len(shown), 'gap_ms_median': statistics.median(gaps) if gaps else None}
    (out / 'bench.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
    print(json.dumps(report, indent=1))


if __name__ == '__main__':
    main()
