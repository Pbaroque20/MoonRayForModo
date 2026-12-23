# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what Modo's thread reads for a material's edit with the meshes kept (host.snapshot, refresh_materials), as
realtime does at each. Opens MOONRAY_PROBE_SCENE, reads it whole, then changes one material's diffuse amount and reads,
eight times; the last under Python's own profiler. Writes test-results/reading-time/<MOONRAY_PROBE_TAG>.txt."""
import copy
import cProfile
import io
import os
import pathlib
import pstats
import time
import traceback
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\reading-time')
out.mkdir(parents=True, exist_ok=True)
said = []
try:
    lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    from moonray_modo import ahead, host
    began = time.perf_counter()
    first = host.snapshot()
    said.append('whole %.3f s, %d meshes, %d materials' % (time.perf_counter() - began, len(first['meshes']), len(first['materials'])))
    ahead.wait()
    cache = dict(first, meshes=[dict(m) for m in first['meshes']], materials=copy.deepcopy(first['materials']),
                 native_materials=copy.deepcopy(first.get('native_materials', {})))
    worn = [m for m in modo.Scene().items('advancedMaterial') if m.channel('diffAmt')]
    chosen = worn[len(worn) // 2]
    times, profile = [], cProfile.Profile()
    for turn in range(8):
        chosen.channel('diffAmt').set(0.5 + 0.03 * turn)
        began = time.perf_counter()
        if turn == 7:
            profile.enable()
        shot = host.snapshot(reuse_geometry=cache, refresh_materials=True)
        if turn == 7:
            profile.disable()
        times.append(time.perf_counter() - began)
    said.append('material edits: ' + ' '.join('%.0f' % (1000 * t) for t in times) + ' ms (the last profiled)')
    for order in ('tottime', 'cumulative'):
        stream = io.StringIO()
        pstats.Stats(profile, stream=stream).strip_dirs().sort_stats(order).print_stats(45)
        said.append(stream.getvalue())
except Exception:
    said.append(traceback.format_exc())
(out / (os.environ.get('MOONRAY_PROBE_TAG', 'edit') + '.txt')).write_text('\n'.join(said), encoding='utf-8')
