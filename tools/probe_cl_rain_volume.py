# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: a Rain Volume made by moonray.entity.add in a scene with one directional light takes that light as
its sun and stands across the ground from it, facing the render camera; and a directional light turned -30 degrees
about X shines down (its Z up), as a new sun made for the rain is. Writes test-results/cl-export/rain_volume.json."""
import json
import math
import pathlib
import traceback
import lx
import modo

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results' / 'cl-export' / 'rain_volume.json'
out.parent.mkdir(parents=True, exist_ok=True)
result = {}
try:
    from moonray_modo import entities
    from moonray_modo.host import world_matrix
    scene = modo.Scene()
    prefix = entities.CHANNEL_PREFIX
    result['default_suns'] = [item.name for item in scene.items('sunLight')]
    for item in list(scene.items('sunLight')):
        scene.removeItems(item)
    sun = scene.addItem('sunLight', name='Probe Sun')
    modo.LocatorSuperType(sun).rotation.set((math.radians(-30.0), 0.0, 0.0))
    result['sun_matrix'] = world_matrix(sun)
    result['sun_shines_down'] = world_matrix(sun)[9] > 0  # its Z (row 2) up: the light, along -Z, goes down
    before = {item.id for item in scene.items()}
    lx.eval('moonray.entity.add RainVolume')
    made = [item for item in scene.items() if item.id not in before]
    result['made'] = [(item.name, item.type) for item in made]
    rain = next(item for item in made if item.type == entities.item_type('RainVolume'))
    result['sun'] = rain.channel(prefix + 'modo_sun').get()
    result['size'] = [rain.channel(prefix + 'modo_size.' + axis).get() for axis in 'XYZ']
    result['rain_matrix'] = world_matrix(rain)
    camera = scene.renderCamera
    result['camera_matrix'] = world_matrix(camera) if camera is not None else None
except Exception:
    result['error'] = traceback.format_exc()
out.write_text(json.dumps(result, indent=1), encoding='utf-8')
