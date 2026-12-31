# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line check: where the time goes as a scene's text is written again after an edit that changed one thing of it (a light added), which every
picture after an edit waits for. MOONRAY_PROBE_SCENES: the scenes, none of them saved. MOONRAY_PROBE_OUT: where text_profile.json goes."""
import cProfile
import io
import json
import os
import pathlib
import pstats
import time
import traceback

import lx
import modo

OUT = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or 'test-results/cl-export/prep')
OUT.mkdir(parents=True, exist_ok=True)
result = {'scenes': [], 'errors': []}


def save():
    (OUT / 'text_profile.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def written(scene):
    from moonray_modo import rdla, rdlb
    with rdlb.collecting():
        return rdla.scene_text(scene, 1920, 1080)


def tried(path):
    from moonray_modo import host
    said = {'scene': os.path.basename(path)}
    result['scenes'].append(said)
    lx.eval('!!scene.open {%s} normal' % path)
    scene = host.snapshot(evaluated_geometry=os.environ.get('MOONRAY_PROBE_WAY') == 'evaluated')
    scene.update(_numbers='scene 1', _realtime=True, _geometry_revision='1:1')
    said['took'] = []
    for again in range(4):
        # Each time a reading of its own, as after an edit: other records with the same lists.
        now = dict(scene, meshes=[dict(mesh) for mesh in scene['meshes']], lights=[dict(light) for light in scene.get('lights') or []])
        began = time.perf_counter()
        text = written(now)
        said['took'].append(round(time.perf_counter() - began, 4))
    said['characters'], said['meshes'] = len(text), len(scene['meshes'])
    now = dict(scene, meshes=[dict(mesh) for mesh in scene['meshes']])
    profile = cProfile.Profile()
    profile.enable()
    written(now)
    profile.disable()
    for order in ('cumulative', 'tottime'):
        out = io.StringIO()
        pstats.Stats(profile, stream=out).sort_stats(order).print_stats(34)
        said[order] = out.getvalue()
    save()
    lx.eval('!scene.close')


try:
    for path in (os.environ.get('MOONRAY_PROBE_SCENES') or '').split(';'):
        if path.strip():
            tried(path.strip())
except Exception:
    result['errors'].append(traceback.format_exc())
save()
