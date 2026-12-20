# SPDX-License-Identifier: Apache-2.0
"""Compare Linux XPU beauty preview costs with the native pass schedule unchanged."""
import argparse
import json
import re
import statistics
from pathlib import Path
from types import SimpleNamespace

from check_xpu_progressive import capture


def trial(args, label, policy):
    out = args.out / label
    settings = SimpleNamespace(runtime=args.runtime, out=out, width=args.width, height=args.height,
                               samples=args.samples, threads=args.threads, mode='xpu', scheduling='linux',
                               linux_completed_only=policy == 'completed', linux_limited=policy == 'limited',
                               timing=True, adaptive=False,
                               buckets=True, camera=False, verify=False)
    row = capture(settings, args.scene)
    folder = out / (args.scene + '-xpu')
    log = (folder / 'session.log').read_text(encoding='utf-8', errors='replace')
    if 'MoonRay tile dispatch order: Morton;' not in log:
        raise RuntimeError('Morton traversal was not confirmed')
    def field(name):
        result = re.search(r'\|\s*' + re.escape(name) + r'\s*=\s*(\S+)', log)
        if not result:
            raise RuntimeError('Missing renderer statistic: ' + name)
        return result[1]
    h, m, s = field('Mcrt time').split(':')
    row.update(policy=policy, trial=label,
               mcrt_s=round(int(h)*3600 + int(m)*60 + float(s), 4),
               isa=field('SIMD build support'), samples=int(field('Pixel samples').replace(',', '')))
    if row['samples'] != args.width * args.height * args.samples**2:
        raise RuntimeError('Unexpected sample count')
    if 'Modo progressive snapshot:' in log or 'Modo final snapshot:' in log:
        raise RuntimeError('Snapshot failure during benchmark')
    print(row, flush=True)
    return row


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runtime', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('--scene', choices=['sphere', 'box', 'sphere2'], default='sphere')
    parser.add_argument('--width', type=int, default=768)
    parser.add_argument('--height', type=int, default=768)
    parser.add_argument('--samples', type=int, default=3, help='Square root of uniform samples per pixel')
    parser.add_argument('--threads', type=int, default=8)
    parser.add_argument('--blocks', type=int, default=2, help='Four timed runs per block')
    parser.add_argument('--compare', nargs=2, choices=('periodic', 'limited', 'completed'),
                        default=('periodic', 'completed'), help='Two Linux XPU preview policies to compare')
    args = parser.parse_args()
    a_policy, b_policy = args.compare
    if a_policy == b_policy:
        parser.error('Choose two different preview policies')
    if min(args.width, args.height, args.samples, args.threads, args.blocks) < 1:
        parser.error('All numeric values must be positive')
    args.out.mkdir(parents=True, exist_ok=False)
    warmup = trial(args, 'warmup', a_policy)
    rows = []
    # Balance startup/temperature drift. No PFM captures or pixel analysis in timed loops.
    for block in range(args.blocks):
        order = (a_policy, b_policy) if block % 2 == 0 else (b_policy, a_policy)
        for policy in order + order[::-1]:
            label = '%02d-%s' % (len(rows)+1, policy)
            row = trial(args, label, policy)
            if row['isa'] != warmup['isa']:
                raise RuntimeError('Instruction set changed')
            rows.append(row)
            (args.out / 'trials.json').write_text(json.dumps(rows, indent=2), encoding='utf-8')
    result = {}
    for key in ('mcrt_s','wall_s','frames','reports'):
        a, b = [statistics.median(r[key] for r in rows if r['policy'] == p)
                for p in args.compare]
        result[key] = {a_policy:a, b_policy:b, 'reduction_pct':round(100*(a-b)/a, 2) if a else None}
    print(result)
    (args.out / 'summary.json').write_text(json.dumps(result, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
