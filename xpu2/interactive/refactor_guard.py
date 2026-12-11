# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2's refactor guard: the same scenes rendered by two XPU2 builds must come out identical, pixel for pixel, on each
lane. A refactor that only moves code (the compile-time work of 2026-12-10) changes no sampling and no arithmetic, so
any difference is a mistake, not noise.

refactor_guard.py record  --runtime <runtime-xpu2> --out <folder>    renders the scenes and keeps the frames
refactor_guard.py compare --runtime <runtime-xpu2> --out <folder>    renders them again and compares with the record

Each scene renders on the CPU lane and the GPU lane alone (XPU2_SESSION_MODE 0 and 1; the shared lane splits work by
timing, so it is not repeatable), at a fixed sample count, through validate.py's session protocol."""
import argparse
import json
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import validate  # noqa: E402

ROOT = HERE.parents[1]
SCENES = {
    'booleans': 'test-results/booleans/showcase.rdla',
    'dielectrics': 'test-results/dielectrics/on.rdla',
    'dragon-glass': 'test-results/dragon-glass/dragon_test.rdla',
    'room-sun': 'test-results/guide-room/room-sun.rdla',
    'jellies': 'test-results/jellies/jellies_bundled.rdla',
    'metal-edge': 'test-results/metal-edge/moonray.rdla',
    'rain': 'test-results/rainbow/rain-b-240.rdla',
    'rounded-blend': 'test-results/round-edges/guard-blend.rdla',
}
LANES = {'cpu': 0, 'gpu': 1}


def options(scene, spp, size, timeout):
    a = argparse.Namespace(scene=[scene], spp=spp, size=size, threads=0, env=[], timeout=timeout)
    return a


def run(runtime, out, spp, size, timeout, scenes):
    exe = runtime / 'moonray_xpu2.exe'
    frames, infos = {}, {}
    for name in scenes:
        path = ROOT / SCENES[name]
        if not path.is_file():
            infos[name] = {'error': 'no scene %s' % path}
            continue
        for lane, mode in LANES.items():
            a = options(path, spp, size, timeout)
            frame, info = validate.render(a, out / name / lane, exe, validate.xpu2_env(a, mode))
            frames[(name, lane)], infos['%s/%s' % (name, lane)] = frame, info
    return frames, infos


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('step', choices=('record', 'compare'))
    p.add_argument('--runtime', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--spp', type=int, default=4)
    p.add_argument('--size', default='480x270')
    p.add_argument('--timeout', type=float, default=900)
    p.add_argument('--scene', action='append', choices=list(SCENES), help='only these scenes (default: all)')
    a = p.parse_args()
    size = tuple(int(v) for v in a.size.split('x'))
    scenes = a.scene or list(SCENES)
    record = a.out / 'record'
    if a.step == 'record':
        if record.exists():
            shutil.rmtree(record)
        frames, infos = run(a.runtime, record, a.spp, size, a.timeout, scenes)
        (record / 'record.json').write_text(json.dumps({'runtime': str(a.runtime), 'spp': a.spp, 'size': a.size, 'runs': infos},
                                                       indent=1), encoding='utf-8')
        bad = [k for k, v in infos.items() if v.get('error')]
        print('recorded %d frames%s' % (sum(1 for f in frames.values() if f), (', failed: %s' % bad) if bad else ''))
        return 1 if bad else 0
    held = json.loads((record / 'record.json').read_text(encoding='utf-8'))
    now = a.out / 'compare'
    if now.exists():
        shutil.rmtree(now)
    frames, infos = run(a.runtime, now, held['spp'], tuple(int(v) for v in held['size'].split('x')), a.timeout, scenes)
    results, failed = {}, []
    for (name, lane), frame in frames.items():
        old_folder = record / name / lane
        olds = sorted(old_folder.glob('frame-*.pfm'))
        if not frame or not olds:
            results['%s/%s' % (name, lane)] = 'not rendered'
            failed.append('%s/%s' % (name, lane))
            continue
        old = validate.read_pfm(olds[-1])
        c = validate.compare(old, frame, 'record', 'now')
        same = bool(c.get('identical'))
        results['%s/%s' % (name, lane)] = 'identical' if same else 'DIFFERENT: %s' % json.dumps(
            {k: v for k, v in c.items() if k in ('max_abs', 'mean_abs', 'differing', 'blocks')})[:300]
        seconds = (infos.get('%s/%s' % (name, lane)) or {}).get('seconds')
        was = held['runs'].get('%s/%s' % (name, lane), {}).get('seconds')
        results['%s/%s' % (name, lane)] += '  (%s s, was %s s)' % (seconds, was)
        if not same:
            failed.append('%s/%s' % (name, lane))
    (now / 'compare.json').write_text(json.dumps(results, indent=1), encoding='utf-8')
    for k, v in results.items():
        print('%-22s %s' % (k, v))
    print('PASSED: every frame identical' if not failed else 'FAILED: %s' % failed)
    return 1 if failed else 0


if __name__ == '__main__':
    raise SystemExit(main())
