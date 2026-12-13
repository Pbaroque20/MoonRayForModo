# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test of dwOcean's Preset popup (moonray.ocean.preset, kit ocean_presets.py). Arguments (lx.args):
'setup' makes a new scene with a dwOcean selected and reads the popup (Custom: the item's own defaults are no preset);
'check <label>' writes what the selected dwOcean holds - the popup's value, its wind, wave height, water colour, depth -
to test-results/ocean-presets/probe-<label>.json. The preset itself, Undo and Redo are run between the steps as commands
of their own (a script may not run app.undo):

tools/launch_cl_steps.py probe_cl_ocean_presets.py "moonray.ocean.preset 5" "@{...probe_cl_ocean_presets.py} check storm"
    app.undo "@{...} check undone" app.redo "@{...} check redone"
"""
import json
import pathlib
import traceback
import lx
import modo

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results' / 'ocean-presets'
out.mkdir(parents=True, exist_ok=True)
step = list(lx.args() or [])
label = step[1] if len(step) > 1 else 'setup'
report = {'step': step}
try:
    from moonray_modo import entities, ocean_presets
    if not step or step[0] == 'setup':
        lx.eval('scene.new')
        lx.eval('moonray.entity.add OceanPlaneGeometry')
        oceans = [i for i in modo.Scene().items() if entities.class_of(i) == ocean_presets.CLASS]
        report['added'] = [i.name for i in oceans]
        oceans[0].select(replace=True)
    item = [i for i in modo.Scene().selected if entities.class_of(i) == ocean_presets.CLASS][0]

    def channel(name):
        return item.channel(entities.CHANNEL_PREFIX + name).get()
    report.update(popup=lx.eval('moonray.ocean.preset ?'), wind_speed=channel('wind_speed'), wave_height=channel('wave_height'),
                  depth=channel('depth'), foam_threshold=channel('foam_threshold'),
                  water_color=[channel('water_color' + s) for s in ('.R', '.G', '.B')],
                  matching=ocean_presets.matching(lambda c: item.channel(c).get()))
except Exception:
    report['error'] = traceback.format_exc()
(out / ('probe-%s.json' % label)).write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
