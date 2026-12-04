# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The wiring test's effect check: does each procedural setting do anything?

    python tools/soak/effect_check.py [Organic_Cellular ...] > test-results/soak/trace/effect.txt

Every kind the plugin draws through modo_patterns.h (the code all three engines share): the Enhance: Modo textures,
Modo's own patterns (Noise, Cellular, Checker, Grid, Dots, Wood, Weave, Ripples, Gabor, Poisson), the Waveforms,
Process and RegionalHSV. Each is read by the kit's own reader (procedurals.enhance, solid, waveform_process,
modo_process, regional) from a stand-in layer that answers each channel with Modo's default (as Modo's own pictures
recorded it where they did, else the reader's), so exactly the channels the kit reads are changed. Each is changed in
turn and the pattern evaluated (a pattern through a cube of points, a process over a cube of colours): one whose change
leaves every value the same does nothing; where so it is tried again with each other setting that could hold it back
turned on or raised (a switch turned over; Octaves, Magnitude, Amplitude, Time or Levels set to 4)."""
import json
import os
import subprocess
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'kit/MoonRayForModo/python')]
for _m in ('lx', 'lxu', 'lxifc', 'modo', 'lxu.command', 'lxu.select', 'lxu.utils'):
    sys.modules.setdefault(_m, types.ModuleType(_m))
from moonray_modo import procedurals as P  # noqa: E402

REF = ROOT / 'test-results/rjj-reference'
IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
RAISED = ('Octaves', 'Magnitude', 'Amplitude', 'Time', 'Levels', 'WaveAmplitude', 'WindAmplitude', 'freqs', 'Frequency')
NOT_SWITCHES = RAISED + ('Seed', 'NoiseSeed', 'RegionSeed', 'bias', 'gain', 'Lower', 'Upper')
# Read by the kit but laid on when the layer is blended, not in the pattern (colours, alphas, Use Last Layer): the wiring
# trace follows them to each engine.
SKIPPED = ('color1', 'color2', 'alpha1', 'alpha2', 'value1', 'value2', 'ForeAlpha', 'BackAlpha', 'ForePrev', 'BackPrev',
           'ForeGroundColor', 'BackGroundColor', 'ForeValue', 'BackValue')


def build():
    """tools/soak/effect_check.cpp built against modo_patterns.h, into test-results/soak/trace."""
    out = ROOT / 'test-results/soak/trace/effect_check.exe'
    out.parent.mkdir(parents=True, exist_ok=True)
    gxx = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
    env = dict(os.environ, PATH=str(gxx.parent) + ';' + os.environ.get('PATH', ''))
    subprocess.run([str(gxx), '-O2', '-I', str(ROOT / 'native-port/maps/ModoProcedural'), str(ROOT / 'tools/soak/effect_check.cpp'),
                    '-o', str(out)], check=True, env=env)
    return str(out)


def modo_defaults(kind):
    """Modo's own values of an Enhance texture's channels, as its reference pictures recorded them (by name)."""
    if kind not in P.ENHANCE:
        return {}
    base = 'proc_' + kind.replace('val.', '').replace('.RJJ', '')
    for name in (base + '_wall.json', base + '.json'):
        path = REF / name
        if path.is_file():
            d = json.loads(path.read_text(encoding='utf-8'))
            if d.get('set'):
                continue
            names = P.ENHANCE[kind][2]
            found = {n: float(v) for n, v in zip(names, d['data']['settings']) if n}
            typekey = P.ENHANCE[kind][1]
            options = P.CHOICES.get(typekey) or ()
            if typekey and d['data'].get('type') is not None and int(d['data']['type']) < len(options):
                found[typekey] = options[int(d['data']['type'])]
            return found
    return {}


def subjects():
    """(kind, mode, reader): mode 0 a pattern, 1 a process; reader(channel) the kit's own record of the layer."""
    color = lambda layer, key, default=(0, 0, 0): default  # noqa: E731
    out = []
    for kind in sorted(k for k in P.ENHANCE if isinstance(k, str)):
        if kind.startswith('val.Waveforms_'):
            out.append((kind, 1, lambda ch, k=kind: P.waveform_process(types.SimpleNamespace(type=k, name='x'), ch)))
        else:
            out.append((kind, 0, lambda ch, k=kind: P.enhance(types.SimpleNamespace(type=k, name='x'), ch, color, True, IDENTITY)))
    for kind in sorted(P.PATTERNS):
        if kind in P.ENHANCE:
            continue
        out.append((kind, 0, lambda ch, k=kind: P.solid(types.SimpleNamespace(type=k, name='x'), ch, color, True, IDENTITY, 2)))
    out.append(('process', 1, lambda ch: P.modo_process(types.SimpleNamespace(type='process', name='x'), ch)[0]))
    out.append(('val.Process_RegionalHSV.RJJ', 1, lambda ch: P.regional(types.SimpleNamespace(type='val.Process_RegionalHSV.RJJ', name='x'), ch, color)))
    return out


def others(kind, key, value):
    """Values unlike value, as the channel can take them."""
    if isinstance(value, str):
        options = P.CHOICES.get((kind, key), P.CHOICES.get(key, ())) or P.TYPES.get(kind, ())
        return [o for o in options if o != value][-1:] if options else []
    v = float(value)
    if v in (0.0, 1.0):
        return [1.0 - v, v + 2.0]
    if 0 < v <= 1:
        return [v / 2, v * 2 + 1]
    return [v * 2 + 1 if v else 0.5, v / 2 if v else 2.0]


def main():
    exe = build()
    only = sys.argv[1:]

    def run(lines):
        made = subprocess.run([exe], input='\n'.join(lines) + '\n', capture_output=True, text=True, check=True).stdout.split('\n')
        return [list(map(float, x.split())) for x in made if x.strip()]

    for kind, mode, reader in subjects():
        if only and not any(o in kind for o in only):
            continue
        modo = modo_defaults(kind)
        asked = {}

        def channel_for(override):
            def channel(layer, key, default=None):
                asked.setdefault(key, modo.get(key, default))
                return override.get(key, modo.get(key, default))
            return channel

        def line(override):
            try:
                data = reader(channel_for(override))
            except Exception as e:  # noqa: BLE001
                return None, str(e)
            s = (list(data['settings']) + [0.0] * 24)[:24]
            rows = [float(v) for row in (data.get('rows') or P.IDENTITY_ROWS) for v in row][:12]
            return '%d %d %d %s %s' % (mode, data['pattern'], data.get('type', 0), ' '.join('%.6g' % float(v) for v in s),
                                       ' '.join('%.6g' % v for v in rows)), None

        base, error = line({})
        if base is None:
            print('%s | - | not checked: the reader refused its defaults (%s)' % (kind, error))
            continue
        keys = [k for k in asked if k not in SKIPPED and not str(k).startswith('@')]
        switches = []
        for k in keys:
            v = asked[k]
            if k in RAISED and not isinstance(v, str):
                switches.append((k, 4.0))
            elif not isinstance(v, str) and v in (0, 1, 0.0, 1.0, True, False) and k not in NOT_SWITCHES:
                switches.append((k, 1.0 - float(v)))
            elif isinstance(v, str):
                # A choice (a Type, a Noise Type): each other one may be what lets a setting count (Noise's Frequencies
                # with Fractal, not Simple).
                options = P.CHOICES.get((kind, k), P.CHOICES.get(k, ())) or P.TYPES.get(kind, ())
                switches += [(k, o) for o in options if o != v]
        jobs, plan = [base], []
        for k in keys:
            for v in others(kind, k, asked[k]):
                changed, _ = line({k: v})
                if changed is None:
                    continue
                plan.append((k, None, len(jobs)))
                jobs.append(changed)
                for s, on in switches:
                    if s == k:
                        continue
                    b, _ = line({s: on})
                    c, _ = line({s: on, k: v})
                    if b and c:
                        plan.append((k, ('%s=%s' % (s, on)) if isinstance(on, str) else s, len(jobs)))
                        jobs += [b, c]
        values = run(jobs)
        result = {}
        for k, s, at in plan:
            r = result.setdefault(k, {'alone': 0.0, 'with': {}})
            if s is None:
                r['alone'] = max(r['alone'], max(abs(x - y) for x, y in zip(values[at], values[0])))
            else:
                r['with'][s] = max(r['with'].get(s, 0.0), max(abs(x - y) for x, y in zip(values[at + 1], values[at])))
        for k in keys:
            if k not in result:
                print('%s | %s | not checked: no other value to try (Modo default %s)' % (kind, k, asked[k]))
                continue
            r = result[k]
            if r['alone'] > 1e-4:
                verdict = 'works'
            else:
                need = [s for s, d in r['with'].items() if d > 1e-4]
                verdict = ('works with %s set' % ' or '.join(sorted(set(need)))) if need else 'DOES NOTHING'
            print('%s | %s | %s (Modo default %s)' % (kind, k, verdict, ('%g' % asked[k]) if not isinstance(asked[k], str) else asked[k]))


if __name__ == '__main__':
    main()
