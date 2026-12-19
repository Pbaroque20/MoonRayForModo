# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test of dwIridescentCloud's built-in patches (cloud_patches; the user, 2026-12-18): a new scene with a
sun low ahead, the camera looking at it, and an iridescent cloud made as the menu makes one (moonray.entity.add: Shape
at Built-in Patches, standing toward the sun); the scene read as a render reads it, the cloud's baked VDB and depth block
checked, and the scene packed by Package for Render into MOONRAY_PROBE_PACKAGE (480 x 360, 8 samples) for render.bat.
MOONRAY_PROBE_PATCHES: settings to give the cloud, as key=value,... (coverage=0.6,stretch=3). Writes
<package>.probe.json."""
import json
import math
import os
import pathlib
import traceback
import lx
import modo

result = {}
package = pathlib.Path(os.environ['MOONRAY_PROBE_PACKAGE'])
try:
    from moonray_modo import animation, entities, native, rdla, rdlb, render_package
    from moonray_modo.host import world_matrix
    from moonray_modo.scene_setup import configure, values as scene_values
    scene = modo.Scene()
    scene.renderItem.channel('resX').set(480)
    scene.renderItem.channel('resY').set(360)
    # The sun 12 degrees up, ahead (a directional light shines down its -Z: toward it is its +Z).
    sun = scene.addItem('sunLight')
    lx.eval('select.item {%s} set' % sun.id)
    for channel, v in (('rot.X', 12.0), ('rot.Y', 180.0)):
        lx.eval('transform.channel %s %s' % (channel, v))
    toward = world_matrix(sun)[8:11]
    result['toward_sun'] = [round(v, 4) for v in toward]
    # The camera at the origin, looking at the sun (XYZ order: pitch about X, then the turn about Y).
    camera = scene.renderCamera
    lx.eval('select.item {%s} set' % camera.id)
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, toward[1]))))
    yaw = math.degrees(math.atan2(-toward[0], -toward[2]))
    for channel, v in (('pos.X', 0.0), ('pos.Y', 0.0), ('pos.Z', 0.0), ('rot.X', pitch), ('rot.Y', yaw)):
        lx.eval('transform.channel %s %s' % (channel, v))
    lx.eval('moonray.entity.add IridescentCloudVolume')
    cloud = next(item for item in scene.items(entities.item_type('IridescentCloudVolume')))
    prefix = entities.CHANNEL_PREFIX
    result['shape'] = cloud.channel(prefix + 'shape').get()
    result['sun_picked'] = cloud.channel(prefix + 'modo_sun').get()
    result['cloud_at'] = [round(v, 1) for v in world_matrix(cloud)[12:15]]
    for pair in filter(None, (os.environ.get('MOONRAY_PROBE_PATCHES') or '').split(',')):
        key, _, v = pair.partition('=')
        cloud.channel(prefix + key.strip()).set(float(v) if '.' in v else int(v))
    held = scene_values()
    snapshot = animation.capture_frame(0.0, held['surface'] == 2, None, float(scene.fps))
    configure(snapshot, held)
    made = [e for e in snapshot.get('entities') or [] if e.get('cloud')]
    result['clouds'] = [{'model': e['cloud']['model'], 'grid': e['cloud']['density_grid'],
                         'model_there': pathlib.Path(e['cloud']['model']).is_file() if e['cloud']['model'] else False,
                         'depth_file': e['parameters'].get('cloud_depth_file'),
                         'depth_there': pathlib.Path(e['parameters'].get('cloud_depth_file') or '').is_file(),
                         'kept_out': sorted(k for k in e['parameters'] if k in ('shape', 'coverage', 'patch_size', 'seed'))} for e in made]
    with rdlb.collecting(fingerprints=False) as sink:
        text = rdla.scene_text(snapshot, 480, 360, 8, held['environment'], 'output/beauty.exr')
    payload = sink.payload() if sink.objects else None
    staged = render_package.Staged('split')
    staged.add('scene', text, payload, None, native.rotation_keys_value(snapshot), snapshot.get('warnings', []))
    checked = render_package.check(staged)
    runtime = native.find_runtime(native.default_runtime())
    result['report'] = render_package.report(staged, checked, runtime, False)
    written = render_package.pack(staged, checked, package, runtime, False, 'vectorized', render_package.switches_now(runtime), 'probe')
    staged.discard()
    result['packed'] = sorted(p.relative_to(written).as_posix() for p in written.rglob('*') if p.is_file())
except Exception:
    result['error'] = traceback.format_exc()
package.with_suffix('.probe.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
