# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: MoonRay lights made Modo lights (entities.NATIVE_LIGHTS). Each class added as the menu adds it
(moonray.entity.add): its item type and package; its size set on the Modo light's own channels and read back by the
scene's reading (host.snapshot) as the MoonRay light's, once, and not again as a Modo light. A MoonRay RectLight of the
type from before (a locator) made a Modo area light by moonray.light.upgrade, its size and colour kept. Written to
test-results/native-lights.json."""
import json
import math
import pathlib
import traceback

import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\native-lights.json')
report = {'added': {}, 'upgrade': {}}
SIZES = {'RectLight': {'width': 2.0, 'height': 0.5}, 'DiskLight': {'width': 3.0, 'height': 3.0},
         'SphereLight': {'radius': 0.25}, 'SpotLight': {'cone': math.radians(40.0), 'edge': math.radians(5.0), 'radius': 0.1},
         'DistantLight': {'spread': math.radians(2.0)}, 'CylinderLight': {'radius': 0.3, 'length': 4.0},
         'PortalLight': {'width': 1.5, 'height': 2.5}, 'EnvLight': {}, 'MeshLight': {}}
try:
    from moonray_modo import entities, host
    scene = modo.Scene()
    for name, native in entities.NATIVE_LIGHTS.items():
        entry = {}
        try:
            lx.eval('moonray.entity.add %s' % name)
            item = modo.Scene().selected[-1]
            entry.update(type=item.type, expected=native, package=bool(item.PackageTest(entities.light_package(name))),
                         class_of=entities.class_of(item), identity=item.id)
            for channel, value in SIZES[name].items():
                item.channel(channel).set(value)
        except Exception:
            entry['error'] = traceback.format_exc()
        report['added'][name] = entry
    with host.by_engine('moonray'):
        snapshot = host.snapshot()
    by_id = {e['identity']: e for e in snapshot.get('entities', [])}
    modo_lights = {light.get('identity') for light in snapshot.get('lights', [])}
    for name, entry in report['added'].items():
        identity = entry.get('identity')
        found = by_id.get(identity)
        entry['exported_as'] = found.get('class') if found else None
        entry['size'] = {k: v for k, v in (found or {}).get('parameters', {}).items() if k in entities.native_size_keys(name)}
        entry['also_a_modo_light'] = identity in modo_lights
    report['warnings'] = [w for w in snapshot.get('warnings', []) if 'MoonRay item' in w or 'light' in w.lower()][:20]
    # The type from before: a locator RectLight, made a Modo area light.
    try:
        legacy = scene.addItem(entities.item_type('RectLight'), name='Old Rect')
        legacy.channel(entities.CHANNEL_PREFIX + 'width').set(3.0)
        legacy.channel(entities.CHANNEL_PREFIX + 'height').set(1.25)
        legacy.channel(entities.CHANNEL_PREFIX + 'color.R').set(0.2)
        before = legacy.type
        lx.eval('moonray.light.upgrade {%s}' % legacy.id)
        light = next(i for i in modo.Scene().items('areaLight') if i.name == 'Old Rect')
        report['upgrade'] = {'before': before, 'after': light.type, 'package': bool(light.PackageTest(entities.light_package('RectLight'))),
                             'width': light.channel('width').get(), 'height': light.channel('height').get(),
                             'color_r': light.channel(entities.CHANNEL_PREFIX + 'color.R').get(),
                             'shape': light.channel('shape').get()}
    except Exception:
        report['upgrade'] = {'error': traceback.format_exc()}
except Exception:
    report['error'] = traceback.format_exc()
out.write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
