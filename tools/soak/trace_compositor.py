# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The wiring test's compositor group: does each compositor node's every setting and input change the composite?

    python tools/soak/trace_compositor.py [--runtime <kit runtime>] [--out test-results/soak/trace]

Each kind of node (compositor.NODES, but the note and the output) is put between buffers and the output on small test
pictures (a ramp with a checker, a second picture for b, a mask), and the composite made for real, as the plugin makes
it (composite_output): by the compositor program on the graphics card where the runtime has it, and by the image tool
alone. Each setting is changed in turn (a number to another in its range, a choice to another, a colour to another) and
each input left out in turn; the composite each time is held against the default's (oiiotool --diff). One that changes
nothing does nothing on that path. Writes <out>/compositor.json and prints a summary."""
import argparse
import copy
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'kit/MoonRayForModo/python')]
for _m in ('lx', 'lxu', 'lxifc', 'modo', 'lxu.command', 'lxu.select', 'lxu.utils'):
    sys.modules.setdefault(_m, types.ModuleType(_m))
from moonray_modo import compositor  # noqa: E402

# The note draws nothing and the output is the composite itself; a Cryptomatte node is made its matte picture from a
# render's Cryptomatte buffer first (compositor.lowered), which tests/test_compositor_cryptomatte follows.
SKIP = ('note', 'output', 'cryptomatte')
SIZE = 48


def run(runtime, *args):
    env = dict(os.environ, PATH=str(runtime) + os.pathsep + os.environ.get('PATH', ''))
    return subprocess.run([str(runtime / 'oiiotool.exe')] + [str(a) for a in args], env=env, capture_output=True, text=True, timeout=300)


def pictures(runtime, folder):
    """The buffers: beauty a ramp with a checker over it (some values over 1, for glow and tone maps), b a fill of
    another colour with a disc, mask a soft ramp down."""
    made = {}
    beauty = folder / 'beauty.exr'
    run(runtime, '--pattern', 'fill:topleft=0,0,0:topright=2,0.5,0.1:bottomleft=0.1,0.6,1.5:bottomright=1,1,1', '%dx%d' % (SIZE, SIZE), 3,
        '--pattern', 'checker:width=6:height=6:color1=0.2,0.2,0.2:color2=0.8,0.8,0.8', '%dx%d' % (SIZE, SIZE), 3, '--mul', '-d', 'float', '-o', beauty)
    second = folder / 'second.exr'
    run(runtime, '--pattern', 'constant:color=0.9,0.3,0.2', '%dx%d' % (SIZE, SIZE), 3, '-d', 'float', '-o', second)
    mask = folder / 'mask.exr'
    run(runtime, '--pattern', 'fill:top=0,0,0:bottom=1,1,1', '%dx%d' % (SIZE, SIZE), 3, '-d', 'float', '-o', mask)
    for name, path in (('beauty', beauty), ('second', second), ('mask', mask)):
        if not path.is_file():
            raise SystemExit('could not make the test picture ' + name)
        made[name] = str(path)
    return made


def composite(runtime, graph, files, folder, program):
    """The composite's file, made as composite_output makes it; or a string saying why it was not."""
    if folder.exists():
        shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    channels = {key: ['--ch', 'R,G,B'] for key in files}
    try:
        steps, result = compositor.jobs(graph, files, {key: 'beauty' for key in files}, folder, channels=channels, composite=program)
    except Exception as e:  # noqa: BLE001
        return 'error: %s' % e
    env = dict(os.environ, PATH=str(runtime) + os.pathsep + os.environ.get('PATH', ''))
    for args, target in steps:
        if args and args[0] == '@pfm':
            from moonray_modo.pfm_files import run_step
            try:
                run_step(args, target)
            except (OSError, ValueError) as e:
                return 'error: %s' % e
            continue
        command = args[1:] if args and args[0] == '@run' else [str(runtime / 'oiiotool.exe')] + args
        done = subprocess.run([str(c) for c in command], env=env, capture_output=True, timeout=300)
        if done.returncode or not Path(target).is_file():
            return 'error: %s' % done.stdout.decode('utf-8', errors='replace')[-200:]
    return str(result)


def differs(runtime, a, b):
    """The mean difference of two pictures (oiiotool --diff), or None."""
    done = run(runtime, a, b, '--diff')
    for line in (done.stdout + done.stderr).splitlines():
        if 'Mean error' in line:
            try:
                return float(line.split('=')[1].split()[0])
            except (IndexError, ValueError):
                return None
    return 0.0 if done.returncode == 0 else None


def others(spec, value):
    """Values unlike value, as the setting can take them."""
    kind = spec[0]
    if kind == 'number':
        low, high = spec[2], spec[3]
        for v in (value * 2 if value else 0.5, value + 1, value / 2, high, low, (low + high) / 2):
            if v != value and low <= v <= high:
                return [v]
        return []
    if kind == 'choice':
        return [c for c in spec[2] if c != value][-1:]
    if kind == 'color':
        return [[1.0 - float(c) if abs(float(c) - 0.5) > 1e-6 else 0.9 for c in value]]
    if kind == 'buffer':
        return ['second'] if value != 'second' else ['beauty']
    return []


def base_graph(kind):
    """The node of this kind with every input wired: image and a the beauty, b the second picture, mask and lines the
    mask, a Sum's first two the beauty and the second."""
    nodes = {'beauty': {'type': 'input', 'parameters': {'buffer': 'beauty'}, 'inputs': {}, 'position': [0, 0]},
             'second': {'type': 'input', 'parameters': {'buffer': 'second'}, 'inputs': {}, 'position': [0, 0]},
             'mask': {'type': 'input', 'parameters': {'buffer': 'mask'}, 'inputs': {}, 'position': [0, 0]}}
    spec = compositor.NODES[kind]
    params = {name: copy.deepcopy(p[1]) for name, p in spec['parameters'].items()}
    wired = {}
    for port in spec['inputs']:
        if port in ('image', 'a'):
            wired[port] = 'beauty'
        elif port == 'b':
            wired[port] = 'second'
        elif port in ('mask', 'lines'):
            wired[port] = 'mask'
        elif port in ('in1', 'in2'):
            wired[port] = 'beauty' if port == 'in1' else 'second'
    nodes['node'] = {'type': kind, 'parameters': params, 'inputs': wired, 'position': [0, 0]}
    nodes['out'] = {'type': 'output', 'parameters': {}, 'inputs': {'image': 'node'}, 'position': [0, 0]}
    return {'nodes': nodes, 'root': 'out'}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('--runtime', type=Path, default=ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime')
    p.add_argument('--out', type=Path, default=ROOT / 'test-results/soak/trace')
    a = p.parse_args(argv)
    runtime = a.runtime.resolve()
    a.out.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix='compositor_trace_'))
    files = pictures(runtime, work)
    program = compositor.program(runtime)
    paths = [('program', program)] if program else []
    paths.append(('image tool', None))
    rows = []
    for kind in sorted(compositor.NODES):
        if kind in SKIP:
            continue
        spec = compositor.NODES[kind]
        for path_name, prog in paths:
            base = base_graph(kind)
            first = composite(runtime, base, files, work / ('%s_base' % kind), prog)
            if first.startswith('error'):
                rows.append({'key': '%s (%s)' % (kind, path_name), 'result': first})
                continue
            # The node itself: against the beauty alone (a node that changes nothing at its defaults is named).
            plain = base_graph(kind)
            plain['nodes']['out']['inputs']['image'] = 'beauty'
            alone = composite(runtime, plain, files, work / ('%s_plain' % kind), prog)
            if not alone.startswith('error') and kind not in ('input',):
                d = differs(runtime, first, alone)
                rows.append({'key': '%s (%s)' % (kind, path_name), 'label': 'the node at its defaults', 'change': d,
                             'result': 'works' if d and d > 1e-6 else 'changes nothing at its defaults'})
            for name, setting in spec['parameters'].items():
                for value in others(setting, base['nodes']['node']['parameters'][name]):
                    g = copy.deepcopy(base)
                    g['nodes']['node']['parameters'][name] = value
                    made = composite(runtime, g, files, work / ('%s_%s' % (kind, name)), prog)
                    row = {'key': '%s.%s (%s)' % (kind, name, path_name), 'tried': value}
                    if made.startswith('error'):
                        row['result'] = made
                    else:
                        d = differs(runtime, first, made)
                        row.update(change=d, result='works' if d and d > 1e-6 else 'DOES NOTHING')
                    rows.append(row)
            # An input counts only where the node changes something: a node at its defaults that leaves the picture as
            # it is (Grade, Levels, Math) is given its first setting changed before its inputs are left out.
            moved = copy.deepcopy(base)
            if not alone.startswith('error') and (differs(runtime, first, alone) or 0.0) <= 1e-6:
                for name, setting in spec['parameters'].items():
                    tried = others(setting, moved['nodes']['node']['parameters'][name])
                    if setting[0] == 'number' and tried:
                        moved['nodes']['node']['parameters'][name] = tried[0]
                        break
                first = composite(runtime, moved, files, work / ('%s_moved' % kind), prog)
            for port in list(base['nodes']['node']['inputs']):
                g = copy.deepcopy(moved)
                g['nodes']['node']['inputs'].pop(port)
                made = composite(runtime, g, files, work / ('%s_no_%s' % (kind, port)), prog)
                row = {'key': '%s.<%s> (%s)' % (kind, port, path_name)}
                if made.startswith('error'):
                    row['result'] = made
                else:
                    d = differs(runtime, first, made)
                    row.update(change=d, result='works' if d and d > 1e-6 else 'DOES NOTHING (left out, the same)')
                rows.append(row)
    shutil.rmtree(work, ignore_errors=True)
    (a.out / 'compositor.json').write_text(json.dumps(rows, indent=1, default=str), encoding='utf-8')
    from collections import Counter
    print('compositor', len(rows), dict(Counter(r['result'].split(':')[0].split(' (')[0] for r in rows)))
    for r in rows:
        if not r['result'].startswith('works'):
            print('  %-40s %s' % (r['key'], r['result'][:120]))


if __name__ == '__main__':
    main()
