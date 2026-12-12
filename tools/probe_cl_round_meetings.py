# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: rounded edges where meshes meet, in the scene in MOONRAY_PROBE_SCENE.

How many pairs of rounding meshes the bounds alone took for meeting, and the cells their grids would have had (the
whole overlap, before 0.6.3.2); then where the surfaces truly meet (sdf_bake --meet) and the grids baked now, with the
time each step took. Bakes go to a folder of their own (test-results/round-meetings/cache), with the repo's baker."""
import json
import math
import os
import pathlib
import shutil
import time
import traceback
import lx

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results/round-meetings'
cache = out / 'cache'
shutil.rmtree(cache, ignore_errors=True)
cache.mkdir(parents=True, exist_ok=True)
result = {}
try:
    lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    from moonray_modo import host, render_booleans, round_edges
    render_booleans.cache = lambda: cache
    render_booleans.baker = lambda: root / 'build/native-avx/bin/sdf_bake.exe'
    t = time.perf_counter()
    scene = host.snapshot()
    result['snapshot_seconds'] = round(time.perf_counter() - t, 2)
    materials = scene.get('materials') or {}
    found = []
    for mesh in scene.get('meshes') or []:
        if mesh.get('instances') or not mesh.get('faces'):
            continue
        width = round_edges.width_of(mesh, materials)
        if width > 0.0:
            points, faces = render_booleans.world_mesh(mesh)
            if points:
                found.append((width, round_edges._bounds(points), len(faces)))
    result['rounding_meshes'] = len(found)
    old_pairs, old_cells = 0, 0
    for i in range(len(found)):
        for j in range(i + 1, len(found)):
            a, b = found[i], found[j]
            k = max(a[0], b[0])
            lo = [max(a[1][0][c], b[1][0][c]) - 3 * k for c in range(3)]
            hi = [min(a[1][1][c], b[1][1][c]) + 3 * k for c in range(3)]
            if any(h <= l for l, h in zip(lo, hi)):
                continue
            longest = max(h - l for l, h in zip(lo, hi))
            cells = max(8, min(1024, int(math.ceil(longest / (k / 2.5)))))
            h = longest / cells
            old_pairs += 1
            old_cells += 2 * math.prod(int(math.ceil((hh - ll) / h)) + 1 for ll, hh in zip(lo, hi))
    result['before'] = {'pairs': old_pairs, 'grids': 2 * old_pairs, 'grid_GB': round(old_cells * 4 / 2 ** 30, 2)}
    names = {str(m.get('identity', '')): [str(m.get('identity', ''))] for m in scene.get('meshes') or []}
    t = time.perf_counter()
    lines = round_edges.blends(scene, names)
    first = time.perf_counter() - t
    t = time.perf_counter()
    again = round_edges.blends(scene, names)
    result['now'] = {'pairs': len(lines), 'grids': len(list(cache.glob('*.msdf'))),
                     'grid_GB': round(sum(p.stat().st_size for p in cache.glob('*.msdf')) / 2 ** 30, 3),
                     'largest_MB': round(max([p.stat().st_size for p in cache.glob('*.msdf')] or [0]) / 2 ** 20, 1),
                     'first_seconds': round(first, 2), 'cached_seconds': round(time.perf_counter() - t, 2),
                     'same_twice': lines == again}
except Exception:
    result['error'] = traceback.format_exc()
(out / 'result.json').write_text(json.dumps(result, indent=1), encoding='utf-8')
lx.eval('app.quit')
