# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: a scene (MOONRAY_PROBE_SCENE) opened, and each of its lights written out: the Modo light's channels
(Radiance, size, shape, Visible to Camera), its light material's colour, and what the plugin hands MoonRay for it
(host.snapshot: entities and lights), with the scene's environments and render settings that change a light's look.
Writes test-results/scene-lights/<scene>.json and the snapshot beside it (<scene>.snapshot.pickle)."""
import json
import os
import pathlib
import pickle
import traceback

import lx
import modo

scene_path = pathlib.Path(os.environ['MOONRAY_PROBE_SCENE'])
out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\scene-lights')
out.mkdir(parents=True, exist_ok=True)
report = {'scene': str(scene_path)}


def plain(value):
    return value if isinstance(value, (int, float, str, bool)) or value is None else str(value)


try:
    lx.eval('!scene.open {%s} normal' % scene_path)
    scene = modo.Scene()
    from moonray_modo import entities, host
    lights = []
    for item in scene.items():
        if not item.type.endswith('Light') and item.type not in ('portal',):
            continue
        record = {'name': item.name, 'type': item.type, 'packages': [], 'channels': {}, 'material': {}}
        try:
            record['packages'] = [p for p in item.internalItem.PackageList()] if hasattr(item.internalItem, 'PackageList') else []
        except Exception:
            pass
        for channel in ('radiance', 'width', 'height', 'radius', 'shape', 'visCam', 'samples', 'cone', 'edge', 'spread',
                        'moonray.class', 'moonray.intensity', 'moonray.color.R', 'moonray.normalized', 'moonray.apply_scene_scale'):
            try:
                record['channels'][channel] = plain(item.channel(channel).get())
            except Exception:
                pass
        material = entities.light_material(item)
        if material is not None:
            for channel in ('lightCol.R', 'lightCol.G', 'lightCol.B', 'diffuse', 'specular', 'caustics', 'scatter'):
                try:
                    record['material'][channel] = plain(material.channel(channel).get())
                except Exception:
                    pass
        try:
            record['moonray_class'] = entities.class_of(item)
        except Exception as exc:
            record['moonray_class'] = 'unknown: %s' % exc
        lights.append(record)
    report['modo_lights'] = lights
    snapshot = host.snapshot()
    report['entities'] = [{'class': e.get('class'), 'name': e.get('name'), 'parameters': {k: plain(v) if not isinstance(v, list) else v
                                                                                         for k, v in (e.get('parameters') or {}).items()
                                                                                         if k in ('intensity', 'color', 'normalized', 'apply_scene_scale',
                                                                                                  'width', 'height', 'radius', 'exposure',
                                                                                                  'visible_in_camera', 'on')}}
                          for e in snapshot.get('entities') or [] if 'Light' in str(e.get('class'))]
    report['lights'] = [{k: plain(v) if not isinstance(v, list) else v for k, v in light.items() if k not in ('matrix', 'matrix_close')}
                        for light in snapshot.get('lights') or []]
    report['environments'] = [{k: plain(v) if not isinstance(v, (list, dict)) else v for k, v in env.items() if k not in ('matrix',)}
                              for env in snapshot.get('environments') or []]
    report['settings'] = {k: plain(snapshot.get(k)) for k in ('exposure', 'scene_scale', 'lights_visible_in_camera', 'display', 'max_depth',
                                                               'light_sampling_mode', 'light_samples')}
    (out / (scene_path.stem + '.snapshot.pickle')).write_bytes(pickle.dumps(snapshot, protocol=4))
except Exception:
    report['error'] = traceback.format_exc()
(out / (scene_path.stem + '.json')).write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
lx.out('scene lights written')
