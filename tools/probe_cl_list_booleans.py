# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: a scene's Render Boolean items (PROBE_SCENE) as Modo has them - visibility, render, shape, size, Use
Surface - and whether the kit takes each (host.render_visible), to PROBE_OUT/booleans.json."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\scene-startup'))
out.mkdir(parents=True, exist_ok=True)
result = {}
try:
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    from moonray_modo.host import render_visible
    found = []
    for item in modo.Scene().items('renderBool', superType=False):
        held = {'name': item.name, 'taken': render_visible(item), 'parent': item.parent.name if item.parent else None}
        for name in ('visible', 'render', 'enable', 'geoType', 'radius', 'height', 'useSrf', 'localShader'):
            try:
                held[name] = item.channel(name).get()
            except Exception:
                held[name] = None
        found.append(held)
    result['render_booleans'] = found
    result['types'] = sorted({i.type for i in modo.Scene().items()})
except Exception:
    result['error'] = traceback.format_exc()
(out / 'booleans.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
