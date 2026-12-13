# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test of Shader Tree -> MoonShine for the selection (moonray.material.moveShaderTreeTextures true;
shader_tree_scene.selected_materials). Run on probe_cl_shader_tree_scene.py's scene (MOONRAY_PROBE_OUT/shader_tree.lxo).
Arguments (lx.args): 'setup' opens it and selects the Tags group mask and the Udim material alone; 'check <label>' writes,
for each material, whether its settings hold a MoonShine graph and which image layers of its group are still on, to
MOONRAY_PROBE_OUT/selected-<label>.json. The conversion and Undo run as commands of their own between the steps:

tools/launch_cl_steps.py probe_cl_shader_tree_scene.py probe_cl_shader_tree_selected.py
    "moonray.material.moveShaderTreeTextures true" "@{...probe_cl_shader_tree_selected.py} check converted"
    app.undo "@{...} check undone"
"""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\shader-tree-selected')
step = list(lx.args() or [])
label = step[1] if len(step) > 1 else 'setup'
report = {'step': step}
# The group masks of the test scene by their polygon tag (SelSet's mask is for the selection set SetX).
TAGS = ('Tags', 'Shared', 'SetX', 'Nested', 'Udim', 'Repeat', 'Blend')
try:
    from moonray_modo import properties

    def mask_of(tag):
        return next(m for m in modo.Scene().items('mask', superType=False) if m.channel('ptag').get() == tag)

    def material_in(mask):
        return next(i for i in mask.children() if i.type == 'advancedMaterial')
    if not step or step[0] == 'setup':
        lx.eval('!scene.open {%s}' % (out / 'shader_tree.lxo'))
        lx.eval('select.item {%s} set' % mask_of('Tags').id)
        lx.eval('select.item {%s} add' % material_in(mask_of('Udim')).id)
        report['selected'] = [i.name for i in modo.Scene().selected]
    state = {}
    for tag in TAGS:
        mask = mask_of(tag)
        material = material_in(mask)
        held = properties.read(material)
        layers = [i for i in mask.children(recursive=True) if i.type == 'imageMap']
        state[tag] = {'graph': bool(held.get('graph') or held.get('moonshine') or held.get('native_shader')),
                      'settings': sorted(held)[:12],
                      'layers_on': sorted(l.name for l in layers if l.channel('enable').get()),
                      'layers_off': sorted(l.name for l in layers if not l.channel('enable').get())}
    report['state'] = state
except Exception:
    report['error'] = traceback.format_exc()
out.mkdir(parents=True, exist_ok=True)
(out / ('selected-%s.json' % label)).write_text(json.dumps(report, indent=1), encoding='utf-8')
