# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: scenes' first reading (the meshes read straight on threads, then the render cache) while Modo's own Preview renders the
same scene on its threads: that Modo lives through it, and that every mesh is read as without the Preview. PROBE_SCENES (|),
PROBE_WAITS (milliseconds between a scene's opening and its reading, one round each; the first round of each scene is with the
Preview closed). Modo does not render its Preview in a minimized window: launch_gui_probe.py needs --show. Writes
test-results/beside-preview/report.json as it goes; Modo then quits (not always, while the Preview renders: the launcher's
timeout stops it)."""
import hashlib
import json
import os
import pathlib
import time
import traceback

import lx
from PySide2 import QtCore

OUT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\beside-preview')
OUT.mkdir(parents=True, exist_ok=True)
result = {'rounds': [], 'errors': []}
OPEN = 'layout.createOrClose Preview renderPreview_layout true {Preview} width:[640] height:[480] persistent:[1] style:palette'
CLOSE = 'layout.createOrClose Preview renderPreview_layout false'
waits = [int(v) for v in os.environ.get('PROBE_WAITS', '0|200|600|1500|3000').split('|')]
todo = [(path, None if n == 0 else wait, n) for path in os.environ['PROBE_SCENES'].split('|') for n, wait in enumerate([0] + waits)]
right = {}


def save():
    (OUT / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def later(ms, step):
    def run():
        try:
            step()
        except Exception:
            result['errors'].append(traceback.format_exc())
            finish()
        save()
    QtCore.QTimer.singleShot(int(ms), run)


def marks(read):
    found = {}
    for item, mesh in read.items():
        for tags, s in mesh.surfaces.items():
            text = str((s.points.digest, s.faces.digest, s.normals.digest, sorted((k, v.digest) for k, v in s.uvs.items())))
            found['%s %s' % (item, tags)] = hashlib.md5(text.encode()).hexdigest()
    return found


def begin():
    if not todo:
        finish()
        return
    path, wait, n = todo.pop(0)
    try:
        lx.eval('!scene.close')
    except RuntimeError:
        pass
    # With the Preview's window there from the second round on.
    lx.eval(CLOSE if wait is None else OPEN)
    held = {'scene': pathlib.Path(path).stem, 'round': n, 'preview': wait is not None, 'wait': wait, 'stage': 'opening'}
    result['rounds'].append(held)
    save()
    lx.eval('!scene.open {%s} normal' % path)
    if wait is not None:
        # Paused until asked, in a profile that never ran it.
        lx.eval('!iview.resume')
    held['cpu'], held['clock'] = time.process_time(), time.perf_counter()
    later(wait if wait is not None else 500, lambda: read(held, path))


def read(held, path):
    from moonray_modo import evaluated, geometry_cache
    cpu, clock = time.process_time(), time.perf_counter()
    held['threads busy before'] = round((cpu - held.pop('cpu')) / max(clock - held.pop('clock'), 1e-6), 1)
    held['stage'] = 'reading'
    save()
    moment = float(lx.service.Selection().GetTime())
    geometry_cache.LAST.clear()
    got = geometry_cache.straight(None, moment)
    held['straight'] = round(time.perf_counter() - clock, 2)
    held['threads busy while reading'] = round((time.process_time() - cpu) / max(time.perf_counter() - clock, 1e-6), 1)
    held['parts'] = [round(v, 2) for v in geometry_cache.LAST.get('straight_parts') or ()]
    held['refused'] = {k: str(v)[:80] for k, v in (geometry_cache.LAST.get('straight_refused') or {}).items()}
    held['stage'] = 'render cache'
    save()
    mine = marks(got)
    clock = time.perf_counter()
    data = evaluated.capture(moment, displaced=False, kept=False, read=got)
    held['render cache'] = round(time.perf_counter() - clock, 2)
    held['sent back'] = {k: str(v)[:100] for k, v in (geometry_cache.LAST.get('not_as_read') or {}).items()}
    held['surfaces'] = len(data['surfaces'])
    known = right.setdefault(held['scene'], mine)
    held['meshes'], held['other than without the preview'] = len(got), [k for k in set(known) | set(mine) if known.get(k) != mine.get(k)][:8]
    held['stage'] = 'done'
    save()
    later(300, begin)


def finish():
    result['done'] = True
    save()
    QtCore.QTimer.singleShot(1000, lambda: lx.eval('!app.quit'))


try:
    later(3000, begin)
except Exception:
    result['errors'].append(traceback.format_exc())
    finish()
save()
