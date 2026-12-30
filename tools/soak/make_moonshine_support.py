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
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import map_library, nodes  # noqa: E402
TRACE = ROOT / 'test-results/soak/trace/moonshine.json'
OUT = ROOT / 'kit/MoonRayForModo/python/moonray_modo/moonshine_support.json'
ENGINES = ('moonray', 'xpu2', 'moonlightipr')


def shaded():
    """The maps and normal maps XPU2 shades now, by its own table: a node it has taken on since the audit's trace is not
    marked, and one it has not is, whatever the trace says (OpenVdbMap, 2026-12-29)."""
    listed = (ROOT / 'xpu2/interactive/shade_mapnodes.h').read_text(encoding='utf-8')
    admitted = (ROOT / 'xpu2/interactive/map_admission.h').read_text(encoding='utf-8')
    admitted = admitted[admitted.index('inline const MapClass* mapClass('):admitted.index('#undef X2_MAP_ENTRY')]
    return set(re.findall(r'\bX\(Map\w+, "(\w+)"', listed)) | set(re.findall(r'"([A-Z]\w+)"', admitted))


SHADED = shaded()


def lacking(kind):
    """Whether this is a node of MoonRay's library that XPU2 has no shader for. (Displacements it makes otherwise, and the
    USD readers are one to it, whatever type they read.)"""
    return kind in map_library.catalog() and nodes.category(kind) != 'displacement' and kind not in SHADED and not kind.startswith('UsdPrimvarReader_')


def falls_back(kind):
    return 'falls back', 'XPU2 has no %s: the frame is drawn by MoonRay' % kind


def states(entry):
    """{engine: (state, reason)} for the engines that do not draw it."""
    out = {}
    result = entry.get('result', '')
    role, _, name = entry['key'].partition(' ')
    for engine in ENGINES:
        if engine == 'xpu2' and role == 'source' and lacking(name):
            out[engine] = falls_back(name)
            continue
        if entry.get('reached', {}).get(engine):
            continue
        if engine == 'xpu2' and 'XPU2 lacks ' in result:
            lacks = result.split('XPU2 lacks ', 1)[1].rstrip(')')
            if lacks in SHADED:
                continue
            out[engine] = falls_back(lacks)
        else:
            out[engine] = ('not shown', '')
    return out


# Inputs whose mark says what an engine does draw there (the trace wired a plain texture; another source is drawn).
REASONS = {('bump', 'normal', 'moonlightipr'): 'MoonLightIPR draws a normal map here from a Modo Texture node (a Shader Tree '
                                                'layer, as Convert to MoonShine makes them), not from other textures'}


def build(entries):
    table = {'nodes': {}, 'inputs': {}}
    # The engines each kind's inputs reach when something is wired into them: a node that only passes on what is wired
    # into it (a Bump node) draws nothing anywhere with nothing wired, so its mark as a source alone said it was not drawn
    # where it is (the user, 2026-12-06: the Bump node marked not shown in MoonLightIPR, which draws its height and a
    # Modo Texture's normal beneath it).
    reached_by_inputs = {}
    for entry in entries:
        role, _, name = entry['key'].partition(' ')
        if role == 'input':
            kind = name.partition('.')[0]
            for engine in ENGINES:
                if entry.get('reached', {}).get(engine):
                    reached_by_inputs.setdefault(kind, set()).add(engine)
    for entry in entries:
        role, _, name = entry['key'].partition(' ')
        if name.startswith('modo_environment'):
            continue
        found = states(entry)
        if not found:
            continue
        if role == 'source':
            found = {e: v for e, v in found.items() if e not in reached_by_inputs.get(name, set())}
            if found:
                table['nodes'][name] = {e: list(v) for e, v in found.items()}
        elif role == 'input':
            kind, _, key = name.partition('.')
            marks = {}
            for e, (state, reason) in found.items():
                marks[e] = [state, REASONS.get((kind, key, e), reason)]
            table['inputs'].setdefault(kind, {})[key] = marks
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
