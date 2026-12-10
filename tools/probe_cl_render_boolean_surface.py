# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: how a Render Boolean (renderBool) names its Surface As Volume (Modo's own control: the command
volume.surf), to confirm how render_booleans.capture finds it. The surface is set by that command, then every graph of
the scene is searched for a link between the two. Writes test-results/cl-export/render_boolean_surface.json."""
import json
import pathlib
import traceback
import lx
import modo

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results' / 'cl-export' / 'render_boolean_surface.json'
out.parent.mkdir(parents=True, exist_ok=True)
result = {}
try:
    scene = modo.Scene()
    boolean = scene.addItem('renderBool', name='Probe Boolean')
    surface = scene.addMesh('Probe Surface')
    scene.select(boolean)
    lx.eval('item.channel renderBool$useSrf true')
    try:
        lx.eval('volume.surf {%s}' % surface.id)
        result['set'] = 'ok'
    except Exception as exc:
        result['set'] = str(exc)[:200]
    try:
        result['query'] = str(lx.eval('volume.surf ?'))
    except Exception as exc:
        result['query'] = str(exc)[:200]
    # Every graph of the scene, and what it links to and from the Render Boolean.
    scn = lx.object.Scene(lx.object.Item(boolean).Context())
    item = lx.object.Item(boolean)
    found = {}
    for i in range(scn.GraphCount()):
        graph = scn.GraphByIndex(i)
        try:
            name = graph.Name()
            ig = lx.object.ItemGraph(graph)
        except Exception:
            continue
        fwd = [lx.object.Item(ig.FwdByIndex(item, k)).Ident() for k in range(ig.FwdCount(item))]
        rev = [lx.object.Item(ig.RevByIndex(item, k)).Ident() for k in range(ig.RevCount(item))]
        if fwd or rev:
            found[name] = {'forward': fwd, 'reverse': rev}
    result['graphs'] = found
    result['surface_id'] = surface.id
except Exception:
    result['error'] = traceback.format_exc()
out.write_text(json.dumps(result, indent=1), encoding='utf-8')
