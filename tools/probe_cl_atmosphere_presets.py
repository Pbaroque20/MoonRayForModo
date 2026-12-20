# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line check of the atmospherics' presets (moonray_modo.atmosphere_presets): for MOONRAY_PROBE_CASE (fog, ice,
iridescent or rain) one scene per preset, each chosen through its Preset popup's command as a user would, packed for
MoonLightIPR (<case>-<n>.mls, 960 x 540) into MOONRAY_PROBE_OUT, with probe-presets-<case>.json (each preset's name and
what the popup then reads). The camera and sun suit what is to be seen:
  fog:        the sun 20 degrees up behind the camera, looking 20 degrees down at the point opposite it (the glory),
              the fog's box 400 m ahead along the view, fitted to the frame;
  ice:        the sun 25 degrees up ahead, a 12 mm lens on it (the 22 degree halo, sundogs, arcs), the cloud where the
              add command puts it, fitted to the frame;
  iridescent: the sun 25 degrees up ahead, a 24 mm lens turned 20 degrees off it, the cloud where the add command puts it;
  rain:       the sun 30 degrees up behind the camera, a 12 mm lens 5 degrees up (the bow's top 12 degrees up), the
              curtain 800 m ahead along the view, fitted to the frame."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ['MOONRAY_PROBE_OUT'])
out.mkdir(parents=True, exist_ok=True)
case = os.environ.get('MOONRAY_PROBE_CASE') or 'fog'
CLASSES = {'fog': 'FogVolume', 'ice': 'IceCloudVolume', 'iridescent': 'IridescentCloudVolume', 'rain': 'RainVolume'}
WIDTH, HEIGHT = 960, 540
result = {'case': case, 'presets': []}


def transform(item, **channels):
    lx.eval('select.item {%s} set' % item.id)
    for channel, v in channels.items():
        lx.eval('transform.channel %s %s' % (channel.replace('_', '.'), v))


try:
    import math
    from moonray_modo import atmosphere_presets, entities, host, moonlightipr_scene, properties
    cls = CLASSES[case]
    scene = modo.Scene()
    scene.renderItem.channel('resX').set(WIDTH)
    scene.renderItem.channel('resY').set(HEIGHT)
    stored = dict(properties.scene_settings())
    stored['samples'] = 16
    properties.write(scene.renderItem, stored)
    for light in list(scene.items('sunLight')):
        scene.removeItems(light)
    sun = scene.addItem('sunLight', name='Sun')
    camera = scene.renderCamera
    # (sun turn about X, about Y), (camera pitch, yaw), focal length in metres
    sun_turn, look, focal = {'fog': ((-20.0, 0.0), (-20.0, 0.0), 0.018), 'ice': ((-25.0, 180.0), (25.0, 0.0), 0.012),
                             'iridescent': ((-25.0, 180.0), (25.0, 20.0), 0.024), 'rain': ((-30.0, 0.0), (5.0, 0.0), 0.012)}[case]
    transform(sun, rot_X=sun_turn[0], rot_Y=sun_turn[1])
    transform(camera, pos_X=0.0, pos_Y=10.0, pos_Z=0.0, rot_X=look[0], rot_Y=look[1])
    camera.channel('focalLen').set(focal)
    lx.eval('moonray.entity.add %s' % cls)
    item = [i for i in scene.items(entities.item_type(cls))][-1]
    if case in ('fog', 'rain'):
        # Along the view, facing the camera (its Z the camera's), then sized to the frame (Fit to Camera).
        distance = 400.0 if case == 'fog' else 800.0
        pitch, yaw = math.radians(look[0]), math.radians(look[1])
        ahead = (-math.cos(pitch) * math.sin(yaw), math.sin(pitch), -math.cos(pitch) * math.cos(yaw))
        transform(item, pos_X=ahead[0] * distance, pos_Y=10.0 + ahead[1] * distance, pos_Z=ahead[2] * distance, rot_X=look[0], rot_Y=look[1])
        item.channel(entities.CHANNEL_PREFIX + 'modo_size.Z').set(600.0 if case == 'fog' else 400.0)
    if case in ('fog', 'ice', 'rain'):
        lx.eval('select.item {%s} set' % item.id)
        lx.eval('moonray.volume.fitCamera')
    result['placed'] = [round(v, 1) for v in host.world_matrix(item)[12:15]]
    command = atmosphere_presets.COMMANDS[cls]
    for index, name in enumerate(atmosphere_presets.names(cls), 1):
        lx.eval('select.item {%s} set' % item.id)
        lx.eval('%s %d' % (command, index))
        shown = lx.eval('%s ?' % command)
        with host.by_engine('moonlightipr'):
            seen = host.snapshot()
        payload, _, notes = moonlightipr_scene.pack(seen, WIDTH, HEIGHT, 0.0, set(), 64, denoise=False)
        (out / ('%s-%d.mls' % (case, index))).write_bytes(payload)
        result['presets'].append({'index': index, 'name': name, 'popup': shown, 'notes': notes[:4]})
except Exception:
    result['error'] = traceback.format_exc()
(out / ('probe-presets-%s.json' % case)).write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
