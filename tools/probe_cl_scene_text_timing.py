# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what writing a scene's text costs (rdla.scene_text), in a scene of heavy replicators (PROBE_SCENE; the
jellies: 133808 placements, 13.8 s a camera move in realtime, 2026-12-08). The scene is read as realtime reads it
(Modo's evaluated geometry), then its text written twice, the second profiled; the busiest calls by their own time and
their total. Writes PROBE_OUT/report.json."""
import cProfile
import json
import os
import pathlib
import pstats
import time
import traceback
import lx

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\scene-text-timing'))
out.mkdir(parents=True, exist_ok=True)
result = {'scene': os.environ.get('PROBE_SCENE')}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str))


try:
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    from moonray_modo import host, rdla
    start = time.perf_counter()
    scene = host.snapshot(evaluated_geometry=True)
    result['reading'] = round(time.perf_counter() - start, 3)
    save()
    start = time.perf_counter()
    text = rdla.scene_text(scene, 640, 360, 4, 0.0)
    result['first_text'] = round(time.perf_counter() - start, 3)
    result['text_chars'] = len(text)
    save()
    profile = cProfile.Profile()
    start = time.perf_counter()
    profile.enable()
    rdla.scene_text(scene, 640, 360, 4, 0.0)
    profile.disable()
    result['second_text'] = round(time.perf_counter() - start, 3)
    stats = pstats.Stats(profile).stats
    rows = [(path.replace(chr(92), '/').split('/')[-1], line, name, nc, round(tt, 3), round(ct, 3))
            for (path, line, name), (_cc, nc, tt, ct, _c) in stats.items()]
    result['own'] = sorted(rows, key=lambda r: -r[4])[:30]
    result['total'] = sorted(rows, key=lambda r: -r[5])[:40]
except Exception:
    result['error'] = traceback.format_exc()
save()
