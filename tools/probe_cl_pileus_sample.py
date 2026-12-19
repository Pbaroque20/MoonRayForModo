# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line build of the iridescent cloud sample (the user, 2026-12-18, after a photograph of a pileus's iridescence:
"yes" to a sample scene like it; then "i just want a bright, iridescent cloud similar to the picture"). As in the
photograph: a broad veil of small, alike droplets (dwIridescentCloud, Shape Built-in Pileus) about a sun just beyond the
frame's upper right corner, its colours in great bands about the sun across the frame, bright against a deep blue sky.
No storm tower: the photograph's is lit white by light scattered many times inside it, which the sample leaves out.

The look (LOOK below) can be changed by MOONRAY_PROBE_LOOK, a JSON object of its keys: the sun's elevation in degrees;
the cap's crown along the sun's direction at distance metres; the camera, a portrait 24 mm lens (37 x 53 degrees),
turned left of the sun and down from it by half its view and across and down degrees more, so the sun is just beyond its
upper right corner, and rolled by roll degrees; power, the sun's radiance over Modo's 3 W/m2; sky, the sky's colours'
scale; the veil's droplets (edge, core in micrometres, spread, core_depth in metres in from its edge) and visibility.
MOONRAY_PROBE_VARIANTS: a JSON list of such objects, each over the look, packed for MoonLightIPR as variant-<n>.mls.

Saved to MOONRAY_PROBE_OUT/iridescent_cloud.lxo, written for MoonRay and XPU2 (scene.rdla) and packed for MoonLightIPR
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
# Half the portrait 24 mm lens's view across and up (16 mm film across, 24 mm up), in degrees.
HALF_ACROSS, HALF_UP = math.degrees(math.atan(8.0 / 24.0)), math.degrees(math.atan(12.0 / 24.0))
# The baked cap's top above the item (modo_vdb_grid --pileus for the settings below, measured).
CAP_TOP = 1293.0
# Chosen from contact sheets of MoonLightIPR renders (test-results/iridescent-photo, 2026-12-18): close, the camera
# rolled so the bands sweep across the frame as in the photograph, the sun 8 degrees beyond its corner (its glare out).
LOOK = {'elevation': 65.0, 'distance': 1600.0, 'across': 8.0, 'down': 6.0, 'roll': -30.0,
        # Sunlight several times the sky's, as on a clear day: the veil's colours are the sun's, and the sky's light
        # scattered in it whitens them (at Modo's 3 W/m2 the veil came out lavender, its bands faint).
        'power': 6.0, 'sky': 0.5,
        # Droplets 1 micrometre at the veil's edge growing to 2 at 2 km in along it (Core Depth from the edge, the
        # built-in pileus's rim depth). Droplets so small spread their colours 10 to 50 degrees from the sun, over the
        # whole frame; at 4.5 micrometres they kept them within a few degrees of it and the rest came out grey. Spread
        # 0.05: every engine draws a cloud's droplets as 16 sizes from the edge's to the core's (RainVolume's
        # makeSizes), here 4.7% apart; spread narrower than that drew each size's colours apart, in lines across the
        # cloud where one size gives way to the next.
        # Visibility 1250 m through the 300 m veil: as bright as 500 m through 120 m.
        'edge': 1.0, 'core': 2.0, 'spread': 0.05, 'core_depth': 2000.0, 'visibility': 1250.0,
        # Heaped in billows 400 m across (Softness 0.4, Patch Size), as the photograph's veil is.
        'softness': 0.4, 'patch': 400.0}
# The display's stops: the sun's light at six times Modo's default, two stops down.
EXPOSURE = -2.0
SKY = (('zenColor', (0.015, 0.06, 0.32)), ('skyColor', (0.06, 0.2, 0.55)), ('gndColor', (0.2, 0.22, 0.25)), ('nadColor', (0.1, 0.1, 0.1)))


def channels(item, values):
    from moonray_modo import entities
    for key, value in values.items():
        try:
            item.channel(entities.CHANNEL_PREFIX + key).set(value)
        except Exception as exc:
            result.setdefault('channel_errors', []).append('%s %s: %s' % (item.name, key, exc))


def turned(item, pitch, yaw, roll=0.0):
    lx.eval('select.item {%s} set' % item.id)
    for channel, v in (('rot.X', pitch), ('rot.Y', yaw), ('rot.Z', roll)):
        lx.eval('transform.channel %s %s' % (channel, v))


def looked(scene, sun, cap, camera, look):
    """The scene set to a look (LOOK's keys)."""
    turned(sun, -look['elevation'], 180.0)
    sun.channel('radiance').set(3.0 * look['power'])
    for env in scene.items('envMaterial'):
        for name, rgb in SKY:
            env.channel(name).set(tuple(v * look['sky'] for v in rgb))
    up, ahead = math.sin(math.radians(look['elevation'])), math.cos(math.radians(look['elevation']))
    locator = modo.LocatorSuperType(cap)
    locator.position.set((0.0, look['distance'] * up - CAP_TOP, -look['distance'] * ahead))
    locator.rotation.set((0.0, 0.0, 0.0))
    lx.eval('select.item {%s} set' % camera.id)
    for channel, v in (('pos.X', 0.0), ('pos.Y', 0.0), ('pos.Z', 0.0)):
        lx.eval('transform.channel %s %s' % (channel, v))
    turned(camera, look['elevation'] - HALF_UP - look['down'], HALF_ACROSS + look['across'], look['roll'])
    channels(cap, {'edge_droplet_size': look['edge'], 'core_droplet_size': look['core'], 'droplet_spread': look['spread'],
                   'core_droplet_depth': look['core_depth'], 'visibility': look['visibility'], 'softness': look['softness'],
                   'patch_size': look['patch']})


try:
    from moonray_modo import entities, host, moonlightipr_scene, properties, scene_export
    scene = modo.Scene()
    width, height = (int(v) for v in (os.environ.get('MOONRAY_PROBE_SIZE') or '640x960').split('x'))
    scene.renderItem.channel('resX').set(width)
    scene.renderItem.channel('resY').set(height)
    stored = dict(properties.scene_settings())
    stored['samples'] = int(os.environ.get('MOONRAY_PROBE_SAMPLES') or 32)
    # One scattering: the veil is thin, and light scattered again in it mixes its colours back towards white.
    stored['render'] = dict(stored.get('render') or {}, max_volume_depth=1)
    stored['display'] = dict(stored.get('display') or {}, exposure=EXPOSURE)
    properties.write(scene.renderItem, stored)
    for light in list(scene.items('sunLight')):
        scene.removeItems(light)
    sun = scene.addItem('sunLight', name='Sun')
    camera = scene.renderCamera
    camera.channel('focalLen').set(0.024)
    kind = entities.item_type('IridescentCloudVolume')
    # The veil: a broad cap 3.6 km across (5.1 km along its stretch), 300 m thick. At 120 m it was some nine voxels
    # through (four of MoonLightIPR's cells), and how much of it a ray met rippled with where the curved sheet lay
    # among them: parallel lines across its smooth colours, in every engine.
    lx.eval('moonray.entity.add IridescentCloudVolume')
    cap = [item for item in scene.items(kind)][-1]
    cap.name = 'Iridescent veil'
    channels(cap, {'shape': 2, 'patch_width': 3600.0, 'patch_thickness': 300.0, 'coverage': 0.7, 'stretch': 2.0, 'seed': 3,
                   'patch_detail': 384})
    look = dict(LOOK, **json.loads(os.environ.get('MOONRAY_PROBE_LOOK') or '{}'))
    for n, variant in enumerate(json.loads(os.environ.get('MOONRAY_PROBE_VARIANTS') or '[]')):
        looked(scene, sun, cap, camera, dict(look, **variant))
        with host.by_engine('moonlightipr'):
            seen = host.snapshot()
        (out / ('variant-%d.mls' % n)).write_bytes(moonlightipr_scene.pack(seen, width, height, 0.0, set(), stored['samples'], denoise=False)[0])
        result.setdefault('variants', []).append(variant)
    looked(scene, sun, cap, camera, look)
    result['look'] = look
    result['sun'] = cap.channel(entities.CHANNEL_PREFIX + 'modo_sun').get()
    lx.eval('!scene.saveAs {%s} $LXOB false' % (out / 'iridescent_cloud.lxo'))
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
