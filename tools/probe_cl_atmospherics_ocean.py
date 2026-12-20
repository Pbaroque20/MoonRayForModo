# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line build of an infinite-depth atmospheric over an infinite dwOcean (the user, 2026-12-19: "fogvolume when
set to infinite depth doesn't go behind an infinite dwocean, same with icecloud"; asked, "drawn over the sea": it should
stay behind the sea, as the sky does). The camera 10 m above the sea looking level; MOONRAY_PROBE_CASE 'fog' (a
dwFogVolume, Infinite Depth, the sun 20 degrees up behind the camera: its glory and fogbow about the point below the
horizon ahead) or 'ice' (a dwIceCloud, Infinite Depth, the sun 10 degrees up ahead: the lower half of its 22 degree halo
below the horizon). Each item placed as the add command places it, or with MOONRAY_PROBE_NEAR=1 its curtain over the
near sea (centred 300 m ahead at the water, 4 x 2 km, 560 m deep: from 20 m ahead), the case that drew over the sea. Written for MoonRay and XPU2 (<case>-ocean.rdla,
<case>-sky.rdla) and packed for MoonLightIPR (.mls), with the ocean and without it. MOONRAY_PROBE_OUT: the folder.
Writes probe-<case>.json."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ['MOONRAY_PROBE_OUT'])
out.mkdir(parents=True, exist_ok=True)
case = os.environ.get('MOONRAY_PROBE_CASE') or 'fog'
result = {'case': case}
WIDTH, HEIGHT = 960, 540


def turned(item, x, y):
    lx.eval('select.item {%s} set' % item.id)
    for channel, v in (('rot.X', x), ('rot.Y', y)):
        lx.eval('transform.channel %s %s' % (channel, v))


try:
    from moonray_modo import entities, host, moonlightipr_scene, properties, scene_export
    scene = modo.Scene()
    scene.renderItem.channel('resX').set(WIDTH)
    scene.renderItem.channel('resY').set(HEIGHT)
    stored = dict(properties.scene_settings())
    stored['samples'] = 16
    properties.write(scene.renderItem, stored)
    for light in list(scene.items('sunLight')):
        scene.removeItems(light)
    sun = scene.addItem('sunLight', name='Sun')
    # The sun's +Z points at it: X by -elevation, then Y by 0 (behind the camera, which looks down -Z) or 180 (ahead).
    turned(sun, -20.0 if case == 'fog' else -10.0, 0.0 if case == 'fog' else 180.0)
    camera = scene.renderCamera
    lx.eval('select.item {%s} set' % camera.id)
    for channel, v in (('pos.X', 0.0), ('pos.Y', 10.0), ('pos.Z', 0.0), ('rot.X', -4.0 if case == 'fog' else 4.0), ('rot.Y', 0.0)):
        lx.eval('transform.channel %s %s' % (channel, v))
    camera.channel('focalLen').set(0.024)
    lx.eval('moonray.entity.add OceanPlaneGeometry')
    ocean = [item for item in scene.items(entities.item_type('OceanPlaneGeometry'))][-1]
    name = 'FogVolume' if case == 'fog' else 'IceCloudVolume'
    lx.eval('moonray.entity.add %s' % name)
    atmos = [item for item in scene.items(entities.item_type(name))][-1]
    atmos.channel(entities.CHANNEL_PREFIX + 'infinite_depth').set(1)
    if os.environ.get('MOONRAY_PROBE_NEAR') == '1':
        case = case + '-near'
        result['case'] = case
        lx.eval('select.item {%s} set' % atmos.id)
        for channel, v in (('pos.X', 0.0), ('pos.Y', 0.0), ('pos.Z', -300.0)):
            lx.eval('transform.channel %s %s' % (channel, v))
        for axis, v in zip('XYZ', (4000.0, 2000.0, 560.0)):
            atmos.channel(entities.CHANNEL_PREFIX + 'modo_size.' + axis).set(v)
    result['placed'] = {item.name: [round(v, 1) for v in host.world_matrix(item)[12:15]] for item in (ocean, atmos)}
    result['sun'] = atmos.channel(entities.CHANNEL_PREFIX + 'modo_sun').get()
    lx.eval('!scene.saveAs {%s} $LXOB false' % (out / ('%s-ocean.lxo' % case)))
    for label in ('ocean', 'sky'):
        if label == 'sky':
            scene.removeItems(ocean)
        warnings = []
        scene_export.export({'path': str(out / ('%s-%s.rdla' % (case, label))), 'frames': False, 'outputs': False,
                             'format': 'rdla', 'collect': False}, warnings)
        with host.by_engine('moonlightipr'):
            seen = host.snapshot()
        payload, _, notes = moonlightipr_scene.pack(seen, WIDTH, HEIGHT, 0.0, set(), 64, denoise=False)
        (out / ('%s-%s.mls' % (case, label))).write_bytes(payload)
        result[label] = {'warnings': warnings[:6], 'moonlightipr_warnings': notes[:6]}
except Exception:
    result['error'] = traceback.format_exc()
(out / ('probe-%s.json' % case)).write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
