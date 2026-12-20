# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what Modo's Hide Unselected (hide.unsel) and Unhide All (unhide) change on mesh items, in item mode.
Three meshes made, one selected, the rest hidden, then all shown: each mesh's channels (every one modo reads) compared
before, after hiding and after showing again; the sceneservice's hidden query beside them. A 0.6.3.4 tester
(2026-12-20): unhiding did not bring the meshes back into the preview. Writes MOONRAY_PROBE_OUT/hide-channels.json."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\hide-channels')
out.mkdir(parents=True, exist_ok=True)
result = {}


def channels(item):
    held = {}
    for channel in item.channels():
        try:
            held[channel.name] = str(channel.get())
        except Exception:
            pass
    return held


def hidden(item):
    try:
        return lx.eval('query sceneservice item.isHidden ? {%s}' % item.id)
    except Exception as e:
        return 'query failed: %s' % e


try:
    scene = modo.Scene()
    meshes = [scene.addMesh('probe_mesh_%d' % i) for i in range(3)]
    before = {m.name: channels(m) for m in meshes}
    lx.eval('select.typeFrom item;pivot;center;edge;polygon;vertex;ptag true')
    lx.eval('select.item {%s} set' % meshes[0].id)
    lx.eval('hide.unsel')
    after_hide = {m.name: channels(m) for m in meshes}
    result['hidden_query_after_hide'] = {m.name: hidden(m) for m in meshes}
    lx.eval('unhide')
    after_show = {m.name: channels(m) for m in meshes}
    result['hidden_query_after_show'] = {m.name: hidden(m) for m in meshes}
    result['changed_by_hide'] = {m.name: {k: [before[m.name].get(k), v] for k, v in after_hide[m.name].items() if before[m.name].get(k) != v}
                                 for m in meshes}
    result['changed_by_show'] = {m.name: {k: [after_hide[m.name].get(k), v] for k, v in after_show[m.name].items() if after_hide[m.name].get(k) != v}
                                 for m in meshes}
except Exception:
    result['error'] = traceback.format_exc()
(out / 'hide-channels.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
