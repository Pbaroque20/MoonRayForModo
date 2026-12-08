# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: every channel control of each MoonRay camera's and light's dw tab reads on the item it is made.
For each class made a Modo camera or light (entities.VIEWED_CAMERAS, NATIVE_LIGHTS), one is added by moonray.entity.add,
selected, and each 'item.channel owner$channel ?' its form holds (kit entities.cfg, the class's sheets) is run as the
form runs it. Writes test-results/cl-export/entity_forms.json: per class, the controls and those that failed."""
import json
import pathlib
import re
import traceback
import lx
import modo

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results' / 'cl-export' / 'entity_forms.json'
out.parent.mkdir(parents=True, exist_ok=True)
result = {}
try:
    from moonray_modo import entities
    cfg = (root / 'kit' / 'MoonRayForModo' / 'entities.cfg').read_text(encoding='utf-8')
    scene = modo.Scene()
    for name in list(entities.VIEWED_CAMERAS) + list(entities.NATIVE_LIGHTS):
        parts = cfg.split('<hash type="Sheet" key="')
        sheets = [part for part in parts if part.startswith('MoonRayEntity_%s_' % name)]
        controls = sorted(set(re.findall(r'val="cmd (item\.channel [^"]+ \?)"', ''.join(sheets))))
        entry = {'controls': len(controls)}
        before = {item.id for item in scene.items()}
        try:
            lx.eval('moonray.entity.add %s' % name)
        except Exception as exc:
            entry['add_error'] = str(exc)[:200]
        made = [item for item in scene.items() if item.id not in before and item.type in ('camera',) + tuple(set(entities.NATIVE_LIGHTS.values()))]
        if not made:
            entry['made'] = False
            result[name] = entry
            continue
        scene.select(made[0])
        failed = []
        for control in controls:
            try:
                lx.eval(control)
            except Exception as exc:
                failed.append('%s: %s' % (control, str(exc)[:80]))
        entry['failed'] = failed
        result[name] = entry
except Exception:
    result['error'] = traceback.format_exc()
out.write_text(json.dumps(result, indent=1, default=str))
