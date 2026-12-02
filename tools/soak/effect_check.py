"""The wiring test's effect check (python tools/soak/effect_check.py [Organic_Cellular ...]): each procedural setting changed in turn, evaluated through modo_patterns.h (the code all three engines
share). A setting whose change leaves every value the same does nothing; where so, it is tried again with each switch
(a setting that is 0 or 1) turned over in turn, to find the one it needs."""
import json, subprocess, sys, types, pathlib
ROOT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
sys.path[:0] = [str(ROOT / 'kit/MoonRayForModo/python')]
for m in ('lx','lxu','lxifc','modo','lxu.command','lxu.select','lxu.utils'): sys.modules.setdefault(m, types.ModuleType(m))
from moonray_modo import procedurals as P


def build():
    """tools/soak/effect_check.cpp built against modo_patterns.h, into test-results/soak/trace."""
    import os
    out = ROOT / 'test-results/soak/trace/effect_check.exe'
    out.parent.mkdir(parents=True, exist_ok=True)
    gxx = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
    env = dict(os.environ, PATH=str(gxx.parent) + ';' + os.environ.get('PATH', ''))
    subprocess.run([str(gxx), '-O2', '-I', str(ROOT / 'native-port/maps/ModoProcedural'), str(ROOT / 'tools/soak/effect_check.cpp'),
                    '-o', str(out)], check=True, env=env)
    return str(out)


EXE = build()
REF = ROOT / 'test-results/rjj-reference'

def defaults(kind):
    base = 'proc_' + kind.replace('val.', '').replace('.RJJ', '')
    for name in (base + '_wall.json', base + '.json'):
        f = REF / name
        if f.is_file():
            d = json.loads(f.read_text(encoding='utf-8'))
            if not d.get('set'):
                return d['data']['pattern'], d['data']['type'], [float(v) for v in d['data']['settings']]
    return None

def changed(v):
    if v in (0.0, 1.0): return [1.0 - v, v + 2.0]
    if 0 < v <= 1: return [v / 2, v * 2 + 1]
    return [v * 2 + 1 if v else 0.5, v / 2 if v else 2.0]

def run(lines):
    out = subprocess.run([EXE], input='\n'.join(lines) + '\n', capture_output=True, text=True, check=True).stdout.split('\n')
    return [list(map(float, l.split())) for l in out if l.strip()]

def line(pattern, type_, s):
    return '%d %d %s' % (pattern, type_, ' '.join('%.6g' % v for v in s))

def differs(a, b):
    return max(abs(x - y) for x, y in zip(a, b))

only = sys.argv[1:]   # parts of kinds' names to check, all where none given
for kind, (pattern, typekey, names) in sorted((k, v) for k, v in P.ENHANCE.items() if isinstance(k, str)):
    if only and not any(o in kind for o in only): continue
    found = defaults(kind)
    if not found:
        print('%s | - | not checked: no Modo defaults captured' % kind); continue
    pat, typ, s = found
    s = (s + [0.0] * 24)[:24]
    named = [(i, n) for i, n in enumerate(names) if n and i < 22 and n not in ('Lower', 'Upper') and not n.startswith('@')]
    # Enablers: each switch (a setting at 0 or 1) turned over, and the settings that let others count once they are
    # raised (a single octave has no Frequency or Increment to show; a noise of Magnitude 0 no Seed or Scale): each
    # set to 4.
    RAISED = ('Octaves', 'Magnitude', 'Amplitude', 'Time', 'Levels', 'WaveAmplitude', 'WindAmplitude')
    switches = [(i, n, 1.0 - s[i]) for i, n in named if s[i] in (0.0, 1.0) and n not in RAISED + ('Seed', 'NoiseSeed', 'RegionSeed')]
    switches += [(i, n, 4.0) for i, n in named if n in RAISED and s[i] != 4.0]
    # Every picture this kind needs: the default, each setting changed, and each again over each switch turned over.
    jobs = [s]
    plan = []
    for i, n in named:
        for v in changed(s[i]):
            t = list(s); t[i] = v
            plan.append((i, n, None, len(jobs))); jobs.append(t)
            for k, kn, on in switches:
                if k == i: continue
                b = list(s); b[k] = on
                c = list(b); c[i] = v
                plan.append((i, n, kn, len(jobs))); jobs += [b, c]
    vals = run([line(pat, typ, j) for j in jobs])
    res = {}
    for i, n, kn, at in plan:
        r = res.setdefault(n, {'alone': 0.0, 'with': {}, 'default': s[i]})
        if kn is None:
            r['alone'] = max(r['alone'], differs(vals[at], vals[0]))
        else:
            r['with'][kn] = max(r['with'].get(kn, 0.0), differs(vals[at + 1], vals[at]))
    for n, r in res.items():
        if r['alone'] > 1e-4:
            verdict = 'works'
        else:
            need = [kn for kn, d in r['with'].items() if d > 1e-4]
            verdict = ('works with %s set' % ' or '.join(need)) if need else 'DOES NOTHING'
        print('%s | %s | %s (Modo default %g)' % (kind, n, verdict, r['default']))
