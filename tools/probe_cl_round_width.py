# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test of Rounded Edge Width as typed (moonray.object.round_width, round_edges.width_entered). Arguments
(lx.args): 'setup' makes a new scene with a mesh selected and writes Modo's unit preferences (what round_edges.scene_unit
reads); 'check <label>' writes the selected mesh's width (metres), its Width Unit and what the field shows, to
test-results/round-width/probe-<label>.json. The widths are typed, and undone, as commands of their own between steps:

tools/launch_cl_steps.py probe_cl_round_width.py 'moonray.object.round_width "5 mm"' "@{...probe_cl_round_width.py} check mm"
    "moonray.object.round_width 0.003" "@{...} check bare" app.undo "@{...} check undone"
"""
import json
import pathlib
import traceback
import lx
import modo

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results' / 'round-width'
out.mkdir(parents=True, exist_ok=True)
step = list(lx.args() or [])
label = step[1] if len(step) > 1 else 'setup'
report = {'step': step}
try:
    from moonray_modo import options, properties, round_edges
    if not step or step[0] == 'setup':
        lx.eval('scene.new')
        lx.eval('item.create mesh')
        for key in ('units.system', 'units.default'):
            try:
                report[key] = lx.eval('pref.value %s ?' % key)
            except Exception as error:
                report[key] = 'error: %s' % error
        report['scene_unit'] = round_edges.scene_unit()
    meshes = [item for item in modo.Scene().selected if item.type == 'mesh']
    report['selected'] = [item.name for item in meshes]
    if meshes:
        values = options.object_values(properties.read(meshes[0]))
        report['round_width'] = values['round_width']
        report['round_width_unit'] = values['round_width_unit']
        report['field'] = lx.eval('moonray.object.round_width ?')
except Exception:
    report['error'] = traceback.format_exc()
(out / ('probe-%s.json' % label)).write_text(json.dumps(report, indent=1), encoding='utf-8')
