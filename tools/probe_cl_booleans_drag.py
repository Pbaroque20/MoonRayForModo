# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: Render Boolean drags timed in Modo on a scene (PROBE_SCENE). The scene read whole once, its Render
Boolean items shown; then the first Render Boolean moved three times, and the largest part it cuts moved three times,
each step read as the preview reads a move (its geometry kept, transforms read again, the cut faces placed anew:
panel._capture_read with reuse 'transforms'); and once with nothing moved. Each step's time, render_booleans.place's
share of it, and the scene text written after the last (what the preview hands an engine), to PROBE_OUT/drag.json.

PROBE_BAKER: the sdf_bake.exe to use (the test profile's kit has no runtime of its own). PROBE_OLD_BOOLEANS: a
render_booleans.py of another version in the kit's place, to time it (the user, 2026-12-13: "render booleans would
update faster on complex meshes")."""
import json
import os
import pathlib
import time
import traceback
import lx

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\booleans-drag'))
out.mkdir(parents=True, exist_ok=True)
result = {'scene': os.environ.get('PROBE_SCENE'), 'steps': []}
try:
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    import sys
    import modo
    import moonray_modo
    from moonray_modo import host, incremental, native, properties, rdla, scene_settings
    native.booleans = lambda: True
    native.round_edges = lambda: True
    for item in modo.Scene().items('renderBool', superType=False):
        item.channel('visible').set('default')
    if os.environ.get('PROBE_OLD_BOOLEANS'):
        import importlib.util
        spec = importlib.util.spec_from_loader('moonray_modo.render_booleans', loader=None)
        old = importlib.util.module_from_spec(spec)
        old.__package__ = 'moonray_modo'
        source = pathlib.Path(os.environ['PROBE_OLD_BOOLEANS']).read_text(encoding='utf-8')
        exec(compile(source, os.environ['PROBE_OLD_BOOLEANS'], 'exec'), old.__dict__)
        sys.modules['moonray_modo.render_booleans'] = old
        moonray_modo.render_booleans = old
        result['booleans_code'] = os.environ['PROBE_OLD_BOOLEANS']
    from moonray_modo import render_booleans
    if os.environ.get('PROBE_BAKER'):
        render_booleans.baker = lambda: pathlib.Path(os.environ['PROBE_BAKER'])
    placing = []
    real_place = render_booleans.place

    def timed(scene, warnings):
        start = time.perf_counter()
        real_place(scene, warnings)
        placing.append(time.perf_counter() - start)
    render_booleans.place = timed
    evaluated = scene_settings.complete(properties.scene_settings())['surface'] == 2

    def faces(scene):
        held = [m for m in scene['meshes'] if m.get('boolean_face')]
        return len(held), sum(len(m['faces']) for m in held)

    def step(label, scene, start):
        took = time.perf_counter() - start
        result['steps'].append({'step': label, 'seconds': round(took, 3), 'placing': round(sum(placing), 3),
                                'cut faces': faces(scene)})
        placing.clear()

    start = time.perf_counter()
    scene = host.snapshot(evaluated_geometry=evaluated)
    step('read whole', scene, start)

    def area(mesh):
        total = 0.0
        for face in mesh['faces']:
            a = mesh['vertices'][face[0]]
            for i in range(1, len(face) - 1):
                b, c = mesh['vertices'][face[i]], mesh['vertices'][face[i + 1]]
                e, f = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
                total += 0.5 * sum(x * x for x in (e[1] * f[2] - e[2] * f[1], e[2] * f[0] - e[0] * f[2], e[0] * f[1] - e[1] * f[0])) ** 0.5
        return total
    # Each cut face's area, by the mesh it is of: the same, whichever code made it.
    result['areas'] = {str(m.get('boolean_owner')): round(area(m), 9) for m in scene['meshes'] if m.get('boolean_face')}
    result['meshes'] = len([m for m in scene['meshes'] if not m.get('boolean_face')])
    result['triangles'] = sum(sum(max(0, len(f) - 2) for f in m['faces']) for m in scene['meshes'] if not m.get('boolean_face'))
    cutter = scene['render_booleans'][0]
    by_id = {m['identity']: m for m in scene['meshes']}
    largest = max(cutter['cuts'], key=lambda identity: len(by_id[identity]['faces']))
    result['cutter'], result['part'] = cutter['name'], by_id[largest].get('name')
    result['part_faces'] = len(by_id[largest]['faces'])

    def moved(item_id, label, scene):
        start = time.perf_counter()
        cache = dict(scene, meshes=[dict(m) for m in scene['meshes']])
        again = host.snapshot(evaluated_geometry=evaluated, reuse_geometry=cache)
        incremental.refresh_transforms(modo.Scene(), again, [item_id] if item_id else None)
        if again.get('render_booleans'):
            render_booleans.again(again, again.setdefault('warnings', []))
        step(label, again, start)
        return again

    def nudge(item_id):
        # As a drag moves it: its X position, by Modo's own command on it alone.
        lx.eval('select.item {%s} set' % item_id)
        x = float(lx.eval('transform.channel pos.X ?'))
        lx.eval('transform.channel pos.X %r' % (x + 0.002))

    boolean, part = cutter['identity'], largest.split('|')[0]
    for k in range(3):
        nudge(boolean)
        scene = moved(boolean, 'boolean moved %d' % k, scene)
    for k in range(3):
        nudge(part)
        scene = moved(part, 'part moved %d' % k, scene)
    scene = moved(None, 'nothing moved', scene)
    # Its geometry as binary, as the preview loads it (rdlb, Load geometry as binary).
    from moonray_modo import rdlb
    start = time.perf_counter()
    with rdlb.collecting() as sink:
        text = rdla.scene_text(scene, 1280, 720, 4, 0.0)
    binary = sink.payload() if sink.objects else b''
    result['scene_text'] = round(time.perf_counter() - start, 3)
    result['scene_text_mb'] = round((len(text) + len(binary)) / 1e6, 1)
    stop = getattr(render_booleans, 'stop_server', None)
    if stop:
        stop()
except Exception:
    result['error'] = traceback.format_exc()
(out / 'drag.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
