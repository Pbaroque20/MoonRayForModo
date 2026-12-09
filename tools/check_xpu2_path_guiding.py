# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2's path guiding (xpu2/interactive/guide_core.h) against XPU2 without it, on one scene.

    check_xpu2_path_guiding.py --runtime <runtime-xpu2> --scene <scene.rdla> --out <folder> [--spp 64] [--reference-spp 1024]

Three frames by validate.py's session protocol, on the graphics card (XPU2_SESSION_MODE=1; --mode to change): guiding
off and on at --spp, and off at --reference-spp, the reference. Guiding passes where it is unbiased (its frame against
the plain one at the same samples: every block's mean difference within noise, validate.statistical's z test) and
reports how much nearer the reference it is (root mean square error of luminance, each frame's) and its time.
"""
import argparse, json, math, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'xpu2' / 'interactive'))
import validate  # noqa: E402


def rmse(a, b):
    wa, ha, ca, va = a
    vb = b[3]
    s, n = 0.0, 0
    for p in range(wa * ha):
        la = 0.2126 * va[p * ca] + 0.7152 * va[p * ca + 1] + 0.0722 * va[p * ca + 2]
        lb = 0.2126 * vb[p * ca] + 0.7152 * vb[p * ca + 1] + 0.0722 * vb[p * ca + 2]
        d = la - lb
        if d == d and abs(d) != float('inf'):
            s += d * d
            n += 1
    return math.sqrt(s / n) if n else float('nan')


def relative_rmse(a, b):
    """The root mean square of each pixel's luminance error over the reference's (plus 0.01): bright and dim parts of the
    picture count alike (the absolute error is all a sunlit patch's)."""
    wa, ha, ca, va = a
    vb = b[3]
    s, n = 0.0, 0
    for p in range(wa * ha):
        la = 0.2126 * va[p * ca] + 0.7152 * va[p * ca + 1] + 0.0722 * va[p * ca + 2]
        lb = 0.2126 * vb[p * ca] + 0.7152 * vb[p * ca + 1] + 0.0722 * vb[p * ca + 2]
        d = (la - lb) / (abs(lb) + 0.01)
        if d == d and abs(d) != float('inf'):
            s += d * d
            n += 1
    return math.sqrt(s / n) if n else float('nan')


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--runtime', type=Path, required=True)
    p.add_argument('--scene', type=Path, action='append', required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--spp', type=int, default=64)
    p.add_argument('--reference-spp', type=int, default=1024)
    p.add_argument('--size', default='320x240')
    p.add_argument('--mode', type=int, default=1, help='XPU2_SESSION_MODE: 0 CPU, 1 graphics card, 2 both')
    p.add_argument('--timeout', type=float, default=1800)
    p.add_argument('--env', action='append', default=[])
    p.add_argument('--reference', type=Path, help='a reference frame already rendered (a .pfm): not rendered again')
    p.add_argument('--off-frame', type=Path, help='the plain frame already rendered (a .pfm)')
    a = p.parse_args(argv)
    a.size = None if a.size == 'scene' else tuple(int(v) for v in a.size.lower().split('x'))
    a.threads = 0
    exe = a.runtime / 'moonray_xpu2.exe'
    a.out.mkdir(parents=True, exist_ok=True)
    base = validate.xpu2_env(a, a.mode)
    runs, frames = {}, {}
    plan = [('reference', a.reference_spp, '0'), ('off', a.spp, '0'), ('on', a.spp, '1')]
    if a.reference:
        plan = [x for x in plan if x[0] != 'reference']
        frames['reference'], runs['reference'] = validate.read_pfm(a.reference), {'given': str(a.reference)}
    if a.off_frame:
        plan = [x for x in plan if x[0] != 'off']
        frames['off'], runs['off'] = validate.read_pfm(a.off_frame), {'given': str(a.off_frame)}
    for name, spp, guiding in plan:
        a.spp, keep = spp, a.spp
        env = dict(base, XPU2_SESSION_PATH_GUIDING=guiding)
        frames[name], runs[name] = validate.render(a, a.out / name, exe, env)
        a.spp = keep
        print(name, runs[name].get('seconds'), 's', runs[name].get('error') or '')
    result = {'runs': runs}
    if all(frames.values()):
        result['bias_on_vs_off'] = validate.statistical(frames['on'], frames['off'], picture=a.out / 'bias-on-off.png')
        result['bias_on_vs_reference'] = validate.statistical(frames['on'], frames['reference'], picture=a.out / 'bias-on-reference.png')
        result['rmse_off'] = rmse(frames['off'], frames['reference'])
        result['rmse_on'] = rmse(frames['on'], frames['reference'])
        result['rmse_ratio'] = result['rmse_on'] / result['rmse_off'] if result['rmse_off'] > 0 else None
        result['relative_rmse_off'] = relative_rmse(frames['off'], frames['reference'])
        result['relative_rmse_on'] = relative_rmse(frames['on'], frames['reference'])
        result['relative_rmse_ratio'] = result['relative_rmse_on'] / result['relative_rmse_off'] if result['relative_rmse_off'] > 0 else None
        result['unbiased'] = result['bias_on_vs_off']['imperceptible']
        result['passed'] = result['unbiased']
    else:
        result['passed'] = False
    (a.out / 'result.json').write_text(json.dumps(result, indent=1), encoding='utf-8')
    print(json.dumps({k: v for k, v in result.items() if k != 'runs'}, indent=1))
    return 0 if result['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
