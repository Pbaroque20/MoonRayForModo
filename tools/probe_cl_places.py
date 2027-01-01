# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: where a scene's items stand as the plug-in says at once (places.read, MR_item_places) held against Modo's own Python for each
(host.world_matrix), to the last bit; with some of them moved, turned and made larger, and at another time. For the scenes of PROBE_SCENES ('|' between
them; only read). PROBE_OUT/report.json says for each how many were asked, how many differ, and how long each way took."""
import json
import os
import pathlib
import time
import traceback
import lx
import modo

out = pathlib.Path(os.environ['PROBE_OUT'])
out.mkdir(parents=True, exist_ok=True)
report = {}


def held():
    """How the two agree now."""
    from moonray_modo import places
    from moonray_modo.host import world_matrix
    scene = modo.Scene()
    items = [item for kind in ('mesh', 'meshInst', 'groupLocator', 'locator', 'camera', 'light') for item in scene.items(kind, superType=kind == 'light')]
    names = [item.id for item in items]
    began = time.perf_counter()
    one = {item.id: world_matrix(scene.item(item.id)) for item in items}
    alone = time.perf_counter() - began
    began = time.perf_counter()
    read = places.read(scene, names + ['no such item'])
    at_once = time.perf_counter() - began
    return {'asked': len(one), 'answered': len(read), 'differ': sorted(name for name in one if read.get(name) != one[name])[:8], 'unknown': 'no such item' in read,
            'alone_ms': round(1000 * alone, 2), 'at_once_ms': round(1000 * at_once, 2)}


try:
    lx.eval('!log.toConsole false')
except RuntimeError:
    pass
for path in os.environ['PROBE_SCENES'].split('|'):
    said = report[os.path.basename(path)] = {}
    try:
        lx.eval('!!scene.open {%s} normal' % path)
        said['as it is'] = held()
        scene = modo.Scene()
        for k, mesh in enumerate(scene.items('mesh')[:12]):
            lx.eval('!select.item {%s} set' % mesh.id)
            lx.eval('!transform.channel %s %s' % (('pos.X', 0.3 + k), ('rot.Y', 17.0 + k), ('scl.Z', 1.25))[k % 3])
        said['some of them moved'] = held()
        lx.eval('!select.time 0.5')
        said['at half a second'] = held()
        lx.eval('!!scene.close')
    except Exception:
        said['error'] = traceback.format_exc()
    (out / 'report.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
lx.eval('!app.quit')
