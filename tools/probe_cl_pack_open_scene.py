# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: the scene already open (after other steps of tools/launch_cl_steps.py, e.g. a conversion) packed for
MoonLightIPR (<PROBE_NAME>.mls) and written for MoonRay (<PROBE_NAME>.rdla) in MOONRAY_PROBE_OUT, at the render's size
(PROBE_WIDTH/PROBE_HEIGHT override it). Render them outside Modo with tools/render_snapshot_moonlightipr.py and moonray.exe.
The scene's material graphs go to <PROBE_NAME>-graphs.json, MoonLightIPR's snapshot to <PROBE_NAME>.pickle (to pack it
again outside Modo with moonlightipr_scene.pack), notes to <PROBE_NAME>-pack.json."""
import json
import os
import pathlib
import traceback
import modo

out = pathlib.Path(os.environ['MOONRAY_PROBE_OUT'])
name = os.environ.get('PROBE_NAME', 'scene')
report = {}
try:
    from moonray_modo import host, rdla, moonlightipr_scene, properties, material_override
    scene = modo.Scene()
    render = scene.renderItem
    width = int(os.environ.get('PROBE_WIDTH') or render.channel('resX').get())
    height = int(os.environ.get('PROBE_HEIGHT') or render.channel('resY').get())
    graphs = {}
    for item in scene.items('advancedMaterial', superType=True):
        settings = properties.read(item)
        if material_override.enabled(settings) and settings.get('node_graph'):
            graphs[item.name] = settings['node_graph']
    (out / (name + '-graphs.json')).write_text(json.dumps(graphs, indent=1, sort_keys=True, default=str))
    with host.by_engine('moonray'):
        snapshot = host.snapshot(evaluated_geometry=True)
    (out / (name + '.rdla')).write_text(rdla.scene_text(snapshot, width, height, 6, 0.0, str(out / (name + '.exr'))), encoding='utf-8')
    report['moonray warnings'] = snapshot.get('warnings')
    with host.by_engine('moonlightipr'):
        seen = host.snapshot()
    import pickle
    (out / (name + '.pickle')).write_bytes(pickle.dumps(seen, protocol=4))
    payload, _, report['moonlightipr warnings'] = moonlightipr_scene.pack(seen, width, height, 0.0, set(), 512, denoise=False)
    (out / (name + '.mls')).write_bytes(payload)
    report['size'] = [width, height]
except Exception:
    report['error'] = traceback.format_exc()
(out / (name + '-pack.json')).write_text(json.dumps(report, indent=1, default=str))
