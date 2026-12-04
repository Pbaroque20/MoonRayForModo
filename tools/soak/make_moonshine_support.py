# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Make kit/.../moonshine_support.json from the End-to-End Property Wiring Audit's MoonShine run
(tools/soak/trace_properties.py --groups moonshine, test-results/soak/trace/moonshine.json): for each node and each of
its inputs that an engine does not draw, what that engine does with it. The MoonShine graph editor marks them
(moonshine_support, node_editor's View > Show Support For); nothing here changes a graph.

    python tools/soak/trace_properties.py --groups moonshine
    python tools/soak/make_moonshine_support.py

Each entry is 'not shown' (the engine renders as if the link or node were not there) or 'falls back' (XPU2 has no
shader for it: the picture is MoonRay's). Nodes and inputs every engine draws are left out. Environment nodes are
traced into a material, where they belong to no engine, and are left out too."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRACE = ROOT / 'test-results/soak/trace/moonshine.json'
OUT = ROOT / 'kit/MoonRayForModo/python/moonray_modo/moonshine_support.json'
ENGINES = ('moonray', 'xpu2', 'moonlightipr')


def states(entry):
    """{engine: (state, reason)} for the engines that do not draw it."""
    out = {}
    result = entry.get('result', '')
    for engine in ENGINES:
        if entry.get('reached', {}).get(engine):
            continue
        if engine == 'xpu2' and 'XPU2 lacks ' in result:
            lacks = result.split('XPU2 lacks ', 1)[1].rstrip(')')
            out[engine] = ('falls back', 'XPU2 has no %s: the frame is drawn by MoonRay' % lacks)
        else:
            out[engine] = ('not shown', '')
    return out


def build(entries):
    table = {'nodes': {}, 'inputs': {}}
    for entry in entries:
        role, _, name = entry['key'].partition(' ')
        if name.startswith('modo_environment'):
            continue
        found = states(entry)
        if not found:
            continue
        if role == 'source':
            table['nodes'][name] = {e: list(v) for e, v in found.items()}
        elif role == 'input':
            kind, _, key = name.partition('.')
            table['inputs'].setdefault(kind, {})[key] = {e: list(v) for e, v in found.items()}
    return table


def main():
    entries = json.loads(TRACE.read_text(encoding='utf-8'))
    table = build(entries)
    table['traced'] = len(entries)
    OUT.write_text(json.dumps(table, indent=1, sort_keys=True) + '\n', encoding='utf-8')
    print('%d nodes, %d inputs marked, of %d traced' % (len(table['nodes']), sum(len(v) for v in table['inputs'].values()),
                                                       len(entries)))


if __name__ == '__main__':
    sys.exit(main())
