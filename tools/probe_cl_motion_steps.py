# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: which parts of a scene the kit gives motion sub-samples (motion_steps.py), how many, and whether they stand
where Modo has the parts then. PROBE_SCENE and PROBE_FRAME (else the scene's current), or without a scene one made here, with
its shutter half a frame open, at frame 5: a propeller turning 540 degrees a frame, an instance of it, an arm on a hub (a
locator) that turns 240 degrees a frame, a wheel that rolls, a blade that speeds up, a part that turns slowly and one that
stands still. The scene is read as the preview reads it and by Modo's evaluated geometry. Each part's moments are compared with
the scene read again at three of them. Writes test-results/motion-steps-modo/report.json, and for the scene made here
scene-<way>.rdla and .mls, to render outside Modo (scene-<way>-ends.mls: without its moments); PROBE_SAVE: a file it is saved
to as well, for a preview window's probe."""
import json
import math
import os
import pathlib
import time
import traceback

import lx
import modo

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\motion-steps-modo'))
out.mkdir(parents=True, exist_ok=True)
scene_path = os.environ.get('PROBE_SCENE', '')
result = {'scene': scene_path or 'made here', 'readings': {}}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str))


def box(scene, name, size, at=(0.0, 0.0, 0.0)):
    mesh = scene.addMesh(name)
    x, y, z = (v / 2.0 for v in size)
    with mesh.geometry as geometry:
        p = [geometry.vertices.new((a + i, b + j, c + k)) for a, b, c in [at]
             for i, j, k in ((-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z), (-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z))]
        for face in ((0, 1, 2, 3), (5, 4, 7, 6), (1, 5, 6, 2), (4, 0, 3, 7), (3, 2, 6, 7), (4, 5, 1, 0)):
            geometry.polygons.new([p[i] for i in face])
    return mesh


def keyed(channel, value, fps, frames=range(0, 11)):
    for frame in frames:
        channel.set(value(frame), time=frame / fps, key=True)


def made(fps):
    """The scene of the docstring."""
    turn = lambda rate: lambda frame: math.radians(rate * frame)
    scene = modo.Scene()
    propeller = box(scene, 'Propeller', (1.6, 0.25, 0.12))
    propeller.position.set((-2.2, 1.6, 0.0))
    keyed(propeller.rotation.z, turn(540.0), fps)
    hub = scene.addItem('locator', name='Hub')
    hub.position.set((0.4, 1.4, 0.0))
    keyed(hub.rotation.z, turn(240.0), fps)
    arm = box(scene, 'Arm', (0.5, 0.3, 0.3))
    arm.setParent(hub)
    arm.position.set((1.0, 0.0, 0.0))
    wheel = box(scene, 'Wheel', (0.7, 0.7, 0.3))
    keyed(wheel.rotation.z, turn(-400.0), fps)
    keyed(wheel.position.x, lambda frame: -1.0 + 1.2 * (frame - 5), fps)
    wheel.position.y.set(-0.6)
    blade = box(scene, 'Blade', (1.2, 0.2, 0.1))
    blade.position.set((2.8, 1.5, 0.0))
    keyed(blade.rotation.y, lambda frame: math.radians({4: 0.0, 5: 25.0, 6: 330.0}[frame]), fps, (4, 5, 6))
    slow = box(scene, 'Slow', (0.6, 0.6, 0.6))
    slow.position.set((1.6, -0.7, 0.0))
    keyed(slow.rotation.y, turn(20.0), fps)
    still = box(scene, 'Still', (0.6, 0.6, 0.6))
    still.position.set((2.8, -0.7, 0.0))
    lx.eval('select.item {%s} set' % propeller.id)
    lx.eval('item.duplicate instance:true type:locator')
    copy = modo.LocatorSuperType(scene.selected[0]._item)
    copy.name = 'Copy'
    copy.position.set((-2.2, -0.4, 0.0))
    camera = modo.LocatorSuperType(scene.renderCamera._item)
    camera.position.set((0.2, 0.5, 9.0))
    camera.rotation.set((0.0, 0.0, 0.0))
    camera.channel('motionBlur').set(1)
    if camera.channel('blurLen') is not None:
        camera.channel('blurLen').set(0.5)
    lx.service.Selection().SetTime(5.0 / fps)


def far(a, b):
    """How far the unit box's corners stand from one transform to the other."""
    most = 0.0
    for x in (-1, 1):
        for y in (-1, 1):
            for z in (-1, 1):
                p, q = ([x * m[c] + y * m[4 + c] + z * m[8 + c] + m[12 + c] for c in range(3)] for m in (a, b))
                most = max(most, math.dist(p, q))
    return most


try:
    if scene_path:
        lx.eval('scene.open {%s} normal' % scene_path)
        if os.environ.get('PROBE_FRAME'):
            lx.service.Selection().SetTime(int(os.environ['PROBE_FRAME']) / float(modo.Scene().fps))
    else:
        lx.eval('scene.new')
        made(float(modo.Scene().fps))
        if os.environ.get('PROBE_SAVE'):
            lx.eval('!scene.saveAs {%s} $LXOB false' % os.environ['PROBE_SAVE'])
    from moonray_modo import animation, host, motion_steps, moonlightipr_scene, rdla
    fps, now = float(modo.Scene().fps), lx.service.Selection().GetTime()
    result.update(fps=fps, frame=now * fps)
    questions, spent = [0], [0.0]
    ask, look = host.places, motion_steps.read

    def asked(*args):
        place = ask(*args)

        def counted(item):
            questions[0] += 1
            return place(item)
        return counted

    def looked(*args, **kwargs):
        questions[0], began = 0, time.perf_counter()
        host.places = asked
        try:
            return look(*args, **kwargs)
        finally:
            host.places = ask
            spent[0] = time.perf_counter() - began
    motion_steps.read = looked
    for way, evaluated in (('preview', False), ('evaluated', True)):
        began = time.perf_counter()
        snapshot = animation.capture_frame(now, evaluated, True, fps)
        seconds = time.perf_counter() - began
        camera = snapshot['camera']
        ends = [float(camera.get('shutter_offset', 0)) + side * float(camera.get('shutter_length', .5)) / 2 for side in (-1, 1)]
        report = result['readings'][way] = {'seconds': round(seconds, 3), 'moments took': round(spent[0], 4), 'questions': questions[0],
                                            'shutter': ends, 'meshes': len(snapshot['meshes']), 'parts': []}
        held = []
        for mesh in snapshot['meshes']:
            if mesh.get('instances_close'):
                steps = mesh.get('instances_steps') or [None] * len(mesh['instances'])
                held += [(mesh['name'], str(name), first, last, given) for name, first, last, given in
                         zip(mesh.get('instance_ids') or steps, mesh['instances'], mesh['instances_close'], steps)]
            else:
                held.append((mesh['name'], str(mesh.get('source_item') or mesh.get('identity')).split('|')[0], mesh.get('matrix'), mesh.get('matrix_close'), mesh.get('matrix_steps')))
        again = {}
        for name, item, first, last, given in held:
            row = {'name': name, 'item': item, 'turned by its ends': round(math.degrees(motion_steps.turn(first, last)), 2) if first and last else None,
                   'moments': len(given) if given else 0}
            if given:
                # The scene read again as it stands at three of the moments, whatever way that reading goes.
                row['off'] = []
                for k in (1, len(given) // 2, len(given) - 2):
                    share = k / (len(given) - 1)
                    if share not in again:
                        lx.service.Selection().SetTime(now + (ends[0] + share * (ends[1] - ends[0])) / fps)
                        again[share] = {}
                        for m in host.snapshot(evaluated_geometry=evaluated)['meshes']:
                            for n, x in zip(m.get('instance_ids') or [str(m.get('source_item') or m.get('identity')).split('|')[0]], m.get('instances') or [m.get('matrix')]):
                                again[share][str(n)] = x
                        lx.service.Selection().SetTime(now)
                    there = again[share].get(item)
                    row['off'].append(round(far(there, given[k]), 6) if there else None)
                row['most turned between two'] = round(max(math.degrees(motion_steps.turn(a, b)) for a, b in zip(given, given[1:])), 2)
            report['parts'].append(row)
        if not scene_path:
            (out / ('scene-%s.rdla' % way)).write_text(rdla.scene_text(snapshot, 960, 540, 16, 0.3, str(out / ('%s.exr' % way))), encoding='utf-8')
            pack = lambda: moonlightipr_scene.pack(dict(snapshot, _flat_out=True), 960, 540, 0.3, samples=512, denoise=False)[0]
            (out / ('scene-%s.mls' % way)).write_bytes(pack())
            # The same scene by its shutter's two ends alone.
            for mesh in snapshot['meshes']:
                mesh.pop('matrix_steps', None)
                mesh.pop('instances_steps', None)
            (out / ('scene-%s-ends.mls' % way)).write_bytes(pack())
        else:
            report['parts'] = [row for row in report['parts'] if row['turned by its ends'] or row['moments']][:60]
        save()
    result['done'] = True
except Exception:
    result['error'] = traceback.format_exc()
save()
lx.out('motion steps: ' + str(out))
