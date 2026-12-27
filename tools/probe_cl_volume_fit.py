# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: Fit to Camera (moonray.volume.fitCamera) on rain, fog and ice curtains, wherever they stand: a scene's
(PROBE_SCENE), or, without one, three made here through a camera that is turned, pitched and tilted - rain behind the
camera, a fog bank edge-on under a turned, moved and scaled locator, an ice cloud of its own scale and rotation order with
the camera inside. Each is selected and fitted; its corners must be the frame's four corners, facing the camera, its depth
kept, and a second press must change nothing (Modo runs no undo from a script: the command's one undo is its flags').
The scene is written as the preview hands it to MoonRay and XPU2 (PROBE_OUT/fitted.rdla and .rdlb) at PROBE_SIZE
(960x540), for rendering the fitted curtain outside Modo; PROBE_KEEP=<class> leaves only that volume in it. Results in
PROBE_OUT/fit.json: what is wrong under 'wrong', nothing where all is right."""
import json
import math
import os
import pathlib
import traceback
import lx

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\volume-fit'))
out.mkdir(parents=True, exist_ok=True)
width, height = (int(v) for v in os.environ.get('PROBE_SIZE', '960x540').split('x'))
result = {'scene': os.environ.get('PROBE_SCENE'), 'curtains': [], 'wrong': []}


def made(modo, entities, scene):
    """The three curtains and what they stand among."""
    camera = scene.renderCamera
    camera.position.set((3.0, 1.7, 6.0))
    camera.rotation.set([math.radians(v) for v in (12.0, 215.0, 8.0)])
    scene.renderItem.channel('resX').set(width)
    scene.renderItem.channel('resY').set(height)
    sun = scene.addItem('sunLight', name='Low sun')
    sun.rotation.set([math.radians(v) for v in (-20.0, 215.0, 0.0)])   # behind the view, so that rain shows its bow
    holder = scene.addItem('groupLocator', name='Holder')
    holder.position.set((40.0, -3.0, 10.0))
    holder.rotation.set([math.radians(v) for v in (0.0, 40.0, 15.0)])
    holder.scale.set((2.0, 2.0, 2.0))
    items = {}
    for name in ('RainVolume', 'FogVolume', 'IceCloudVolume'):
        items[name] = modo.LocatorSuperType(entities.make_item(scene, name, name))
        items[name].channel(entities.CHANNEL_PREFIX + 'modo_sun').set(sun.name)
    items['RainVolume'].position.set((900.0, 500.0, 1200.0))
    items['FogVolume'].setParent(holder)
    items['FogVolume'].position.set((-300.0, 10.0, 0.0))
    items['FogVolume'].rotation.set([0.0, math.radians(35.0), 0.0])
    ice = items['IceCloudVolume']
    ice.rotation.set((0.1, 0.2, 0.3))
    ice.rotation.channel('order').set('zxy')
    ice.scale.set((2.0, 1.0, 1.5))
    ice.position.set((4.0, 2.0, 5.0))


try:
    if os.environ.get('PROBE_SCENE'):
        lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    else:
        lx.eval('!scene.new')
    import modo
    from moonray_modo import entities, host
    from moonray_modo.backplate import card, inverse, transform, turn
    scene = modo.Scene()
    prefix = entities.CHANNEL_PREFIX
    if not os.environ.get('PROBE_SCENE'):
        made(modo, entities, scene)
    camera, aspect = host.rendered_view(scene)
    result.update(camera=camera, aspect=aspect)

    def state(item):
        return {'size': [float(item.channel(prefix + 'modo_size.' + a).get()) for a in 'XYZ'],
                'matrix': [round(float(v), 5) for v in host.world_matrix(item)]}

    def faults(item, before, after):
        """What is not as it should be of a fitted curtain."""
        matrix, size = host.world_matrix(item), after['size']
        found, to_local = [], inverse(matrix)
        near, far = card(camera, aspect, 0.0)[0], card(camera, aspect, 1.0)[0]
        for a, b, (right, up) in zip(near, far, ((-1, -1), (1, -1), (1, 1), (-1, 1))):
            o, d = transform(to_local, a), turn(to_local, [b[k] - a[k] for k in range(3)])
            t = -o[2] / d[2]
            x, y = o[0] + t * d[0], o[1] + t * d[1]
            if t <= 0 or abs(x - right * size[0] / 2) > 1e-4 * size[0] or abs(y - up * size[1] / 2) > 1e-4 * size[1]:
                found.append('a corner of the frame at %.4f, %.4f of %.4f, %.4f' % (x, y, right * size[0] / 2, up * size[1] / 2))
        away = [matrix[12 + k] - camera['matrix'][12 + k] for k in range(3)]
        deep = -sum(away[k] * camera['matrix'][8 + k] for k in range(3))
        thick = size[2] * math.sqrt(sum(v * v for v in matrix[8:11]))
        if deep < thick / 2:
            found.append('the camera stands in it: %.3f deep, %.3f thick' % (deep, thick))
        if abs(size[2] - before['size'][2]) > 1e-6:
            found.append('its depth changed')
        return found
    for item in [i for i in scene.items() if entities.class_of(i) in entities.CURTAINS]:
        entry = {'name': item.name, 'class': entities.class_of(item), 'before': state(item)}
        scene.select(item)
        lx.eval('moonray.volume.fitCamera')
        entry['after'] = state(item)
        wrong = faults(item, entry['before'], entry['after'])
        lx.eval('moonray.volume.fitCamera')
        entry['again'] = state(item)
        if any(abs(a - b) > 1e-3 * max(1.0, abs(a)) for key in ('size', 'matrix') for a, b in zip(entry['after'][key], entry['again'][key])):
            wrong.append('a second press changed it')
        result['wrong'] += ['%s: %s' % (item.name, w) for w in wrong]
        result['curtains'].append(entry)
    from moonray_modo import native, rdla, rdlb
    native.booleans = lambda: True
    native.round_edges = lambda: True
    if os.environ.get('PROBE_KEEP'):
        for item in [i for i in scene.items() if entities.class_of(i) in entities.CURTAINS and entities.class_of(i) != os.environ['PROBE_KEEP']]:
            item.channel('visible').set('allOff')
    snap = host.snapshot()
    with rdlb.collecting() as sink:
        text = rdla.scene_text(snap, width, height, 4, 0.0, (out / 'main.exr').as_posix())
    (out / 'fitted.rdla').write_text(text, encoding='utf-8')
    if sink.objects:
        (out / 'fitted.rdlb').write_bytes(sink.payload())
    result['warnings'] = [str(w)[:200] for w in snap.get('warnings') or []]
except Exception:
    result['error'] = traceback.format_exc()
(out / 'fit.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
