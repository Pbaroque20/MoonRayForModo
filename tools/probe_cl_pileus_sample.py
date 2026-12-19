# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line build of the pileus sample scene (the user, 2026-12-18, after a photograph of pileus iridescence over a
storm tower: "yes" to a sample scene like it): a tall cumulus (dwIridescentCloud, Shape VDB File: the user's
vdbcloud_107_TallVerticalCloud, large droplets, thick and white) 7 km away, its top just hiding a sun 26 degrees up, and
a pileus over it (Shape Built-in Pileus: small droplets, all alike, thin), the camera looking up at them; saved to
MOONRAY_PROBE_OUT/pileus_iridescence.lxo, written for MoonRay and XPU2 (scene.rdla) and packed for MoonLightIPR
(scene.mls). MOONRAY_PROBE_SIZE: the picture, WxH (else 640x960); MOONRAY_PROBE_SAMPLES (else 32). Writes
MOONRAY_PROBE_OUT/probe.json."""
import json
import math
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ['MOONRAY_PROBE_OUT'])
out.mkdir(parents=True, exist_ok=True)
result = {}
TOWER = r'H:/Textures/10 VDB Clouds/vdbcloud_107_TallVerticalCloud.vdb'


def channels(item, values):
    from moonray_modo import entities
    for key, value in values.items():
        try:
            item.channel(entities.CHANNEL_PREFIX + key).set(value)
        except Exception as exc:
            result.setdefault('channel_errors', []).append('%s %s: %s' % (item.name, key, exc))


def placed(item, position, scale=1.0):
    locator = modo.LocatorSuperType(item)
    locator.position.set(position)
    locator.rotation.set((0.0, 0.0, 0.0))
    locator.scale.set((scale, scale, scale))


try:
    from moonray_modo import entities, host, moonlightipr_scene, properties, scene_export
    scene = modo.Scene()
    width, height = (int(v) for v in (os.environ.get('MOONRAY_PROBE_SIZE') or '640x960').split('x'))
    scene.renderItem.channel('resX').set(width)
    scene.renderItem.channel('resY').set(height)
    stored = dict(properties.scene_settings())
    stored['samples'] = int(os.environ.get('MOONRAY_PROBE_SAMPLES') or 32)
    # Light bounces about inside the tower, so that it is lit grey from within rather than a black shape against the
    # sun (one bounce, the first look); the thin pileus colours by its first scattering either way.
    stored['render'] = dict(stored.get('render') or {}, max_volume_depth=int(os.environ.get('MOONRAY_PROBE_VOLUME_DEPTH') or 4))
    # Two stops down, as for a photograph taken near the sun: the display's (the EXRs stay linear).
    stored['display'] = dict(stored.get('display') or {}, exposure=-2.0)
    properties.write(scene.renderItem, stored)
    for light in list(scene.items('sunLight')):
        scene.removeItems(light)
    # The sun 26 degrees up, straight ahead (its +Z toward it: X by -26, then Y by 180).
    sun = scene.addItem('sunLight', name='Sun')
    lx.eval('select.item {%s} set' % sun.id)
    for channel, v in (('rot.X', -26.0), ('rot.Y', 180.0)):
        lx.eval('transform.channel %s %s' % (channel, v))
    result['toward_sun'] = [round(v, 4) for v in host.world_matrix(sun)[8:11]]
    # The deep blue sky of a clear day around a storm tower, darker overhead.
    for env in scene.items('envMaterial'):
        for name, rgb in (('zenColor', (0.01, 0.05, 0.28)), ('skyColor', (0.06, 0.2, 0.55)), ('gndColor', (0.2, 0.22, 0.25)), ('nadColor', (0.1, 0.1, 0.1))):
            try:
                env.channel(name).set(rgb)
            except Exception as exc:
                result.setdefault('env_errors', []).append('%s: %s' % (name, exc))
    camera = scene.renderCamera
    lx.eval('select.item {%s} set' % camera.id)
    for channel, v in (('pos.X', 0.0), ('pos.Y', 0.0), ('pos.Z', 0.0), ('rot.X', 22.0), ('rot.Y', 0.0)):
        lx.eval('transform.channel %s %s' % (channel, v))
    camera.channel('focalLen').set(0.024)
    kind = entities.item_type('IridescentCloudVolume')
    # The tower: 500 times the file's units (2 km across, 3.1 km tall), its top (1690 m above its place) 300 m over the
    # sun's line at 7 km (3414 m up).
    lx.eval('moonray.entity.add IridescentCloudVolume')
    tower = [item for item in scene.items(kind)][-1]
    tower.name = 'Storm tower'
    channels(tower, {'shape': 0, 'model': TOWER, 'density_grid': 'density', 'edge_droplet_size': 15.0, 'core_droplet_size': 20.0,
                     'droplet_spread': 0.3, 'visibility': 250.0, 'core_droplet_depth': 100.0})
    placed(tower, (0.0, 3414.0 - 1690.0 + 300.0, -7000.0), 500.0)
    # The pileus over its top: a broad, soft cap 3.6 km across, wider than it is deep (stretch 2), reaching further down
    # its sides (coverage 0.7); its top about 200 m over the tower's.
    lx.eval('moonray.entity.add IridescentCloudVolume')
    pileus = [item for item in scene.items(kind)][-1]
    pileus.name = 'Pileus'
    channels(pileus, {'shape': 2, 'patch_width': 3600.0, 'patch_thickness': 80.0, 'coverage': 0.7, 'softness': 0.9, 'stretch': 2.0,
                      'seed': 3, 'patch_detail': 384, 'edge_droplet_size': 1.5, 'core_droplet_size': 6.0, 'droplet_spread': 0.03,
                      # Core Depth in from the cap's edge (the built-in pileus's rim_depth, up to about 1.8 km at its
                      # crown): the droplets grow across most of the cap, so its colours fill it in bands along its outline.
                      'visibility': 1200.0, 'core_droplet_depth': 1200.0})
    # Its baked shape is 5.1 km across, its cap's top 1293 m above the item (measured with modo_vdb_grid).
    placed(pileus, (0.0, 3414.0 + 300.0 + 200.0 - 1293.0, -7000.0))
    result['suns'] = {item.name: item.channel(entities.CHANNEL_PREFIX + 'modo_sun').get() for item in (tower, pileus)}
    lx.eval('!scene.saveAs {%s} $LXOB false' % (out / 'pileus_iridescence.lxo'))
    warnings = []
    written = scene_export.export({'path': str(out / 'scene.rdla'), 'frames': False, 'outputs': False, 'format': 'rdla', 'collect': False}, warnings)
    result['rdla'] = [str(w) for w in written]
    result['warnings'] = warnings[:8]
    with host.by_engine('moonlightipr'):
        seen = host.snapshot()
    payload, _, result['moonlightipr_warnings'] = moonlightipr_scene.pack(seen, width, height, 0.0, set(), stored['samples'], denoise=False)
    (out / 'scene.mls').write_bytes(payload)
    result['clouds'] = [{'name': e.get('name'), 'model': (e.get('cloud') or {}).get('model'), 'depth': (e.get('parameters') or {}).get('cloud_depth_file')}
                        for e in seen.get('entities') or [] if e.get('cloud')]
except Exception:
    result['error'] = traceback.format_exc()
(out / 'probe.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
