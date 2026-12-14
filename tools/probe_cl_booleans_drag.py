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

    written = {}

    def step(label, scene, start):
        took = time.perf_counter() - start
        entry = {'step': label, 'seconds': round(took, 3), 'placing': round(sum(placing), 3), 'cut faces': faces(scene)}
        placing.clear()
        if os.environ.get('PROBE_TEXT') == '1':
            # The writer's share, as the preview's (render.SceneWriter): the scene's text with its geometry as binary,
            # and the change against the scene before it, Render Booleans let through (scene_delta).
            from moonray_modo import rdlb, scene_delta
            began = time.perf_counter()
            with rdlb.collecting() as sink:
                text = rdla.scene_text(scene, 1280, 720, 4, 0.0, (out / 'main.exr').as_posix())
            entry['text'] = round(time.perf_counter() - began, 3)
            if 'text' in written:
                began = time.perf_counter()
                why = []
                delta = scene_delta.difference(written['text'], text, sink.text_of, why=why, booleans=True)
                entry['delta'] = round(time.perf_counter() - began, 3)
                entry['delta_kb'] = None if delta is None else round(len(delta) / 1e3, 1)
                entry['delta_kind'] = 'whole scene: ' + (why[0] if why else '?') if delta is None else ('live' if scene_delta.live(delta) else 'values')
            written['text'] = text
        if os.environ.get('PROBE_MOONLIGHT') == '1':
            # MoonLightIPR's share (moonlightipr_session's writer): the scene packed, the meshes the running process holds
            # (keys of the packs before) not sent again.
            from moonray_modo import moonlightipr_scene
            began = time.perf_counter()
            payload, keys, _ = moonlightipr_scene.pack(scene, 1280, 720, 0.15, written.setdefault('known', set()), 256, True, None)
            entry['moonlight'] = round(time.perf_counter() - began, 3)
            entry['moonlight_kb'] = round(len(payload) / 1e3, 1)
            written['known'] = set(keys)  # as the session holds them once a pack is acknowledged
        result['steps'].append(entry)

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

    # PROBE_EXPORT=1: the scene as the preview writes it for MoonRay and XPU2 (text alone, no binary file): whole at the
    # first reading (read.rdla), then each step's change against the step before (NN-step.delta.rdla, Render Booleans let
    # through as for XPU2), or the whole scene where there is none to make (NN-step.rdla): for the engines' side outside
    # Modo (session_harness.py --scene read.rdla --delta ...).
    exported = {'count': 0}

    def export(label, scene):
        if os.environ.get('PROBE_EXPORT') != '1':
            return
        from moonray_modo import scene_delta
        text = rdla.scene_text(scene, 1280, 720, 4, 0.0, (out / 'main.exr').as_posix())
        if 'text' not in exported:
            (out / 'read.rdla').write_text(text, encoding='utf-8')
        else:
            exported['count'] += 1
            name = '%02d-%s' % (exported['count'], label.replace(' ', '-'))
            why = []
            delta = scene_delta.difference(exported['text'], text, why=why, booleans=True)
            if delta is None:
                (out / (name + '.rdla')).write_text(text, encoding='utf-8')
            else:
                (out / (name + '.delta.rdla')).write_text(delta, encoding='utf-8')
            result.setdefault('exported', []).append([name, 'whole scene: ' + (why[0] if why else '?') if delta is None else
                                                      ('live' if scene_delta.live(delta) else 'values'), round(len(delta or text) / 1e3, 1)])
        exported['text'] = text
    export('read', scene)

    def moved(item_id, label, scene):
        start = time.perf_counter()
        cache = dict(scene, meshes=[dict(m) for m in scene['meshes']])
        again = host.snapshot(evaluated_geometry=evaluated, reuse_geometry=cache)
        incremental.refresh_transforms(modo.Scene(), again, [item_id] if item_id else None)
        if again.get('render_booleans'):
            render_booleans.again(again, again.setdefault('warnings', []))
        step(label, again, start)
        export(label, again)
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
    if os.environ.get('PROBE_EXPORT') == '1':
        # The last scene whole: a session that took the changes should render it as one that loads it.
        (out / 'last.rdla').write_text(exported['text'], encoding='utf-8')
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
