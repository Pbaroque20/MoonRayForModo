# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test of a Render Boolean's MoonRay switches (moonray.boolean.hollow, moonray.boolean.larger_wins: Reverse
Mesh Priority). Arguments (lx.args): 'setup' makes a new scene with a Render Boolean selected; 'check <label>' writes what
the switches say and what its settings hold to test-results/boolean-switches/probe-<label>.json. The switches are set,
and undone, as commands of their own between the steps."""
import json
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\boolean-switches')
out.mkdir(parents=True, exist_ok=True)
step = list(lx.args() or [])
label = step[1] if len(step) > 1 else 'setup'
report = {'step': step}
try:
    from moonray_modo import properties
    if not step or step[0] == 'setup':
        lx.eval('scene.new')
        lx.eval('item.create renderBool')
    booleans = [item for item in modo.Scene().selected if item.type == 'renderBool']
    report['selected'] = [item.name for item in booleans]
    if booleans:
        report['larger_wins'] = lx.eval('moonray.boolean.larger_wins ?')
        report['hollow'] = lx.eval('moonray.boolean.hollow ?')
        report['settings'] = {k: v for k, v in properties.read(booleans[0]).items() if k.startswith('boolean_')}
except Exception:
    report['error'] = traceback.format_exc()
(out / ('probe-%s.json' % label)).write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
