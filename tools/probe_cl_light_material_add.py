# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: a scene (MOONRAY_PROBE_SCENE) whose MoonRay lights were made Modo lights without a light material, opened
and repaired as a scene opening is (moonray.light.materials): each light's material, its Light Colour, what MoonRay is
then given, and that Modo's Light Colour then drives the light (one light's set to 0.5, read back through the snapshot).
Writes test-results/scene-lights/material-add.json."""
import json
import os
import pathlib
import traceback

import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\scene-lights')
out.mkdir(parents=True, exist_ok=True)
report = {}


def given():
    from moonray_modo import host
    snapshot = host.snapshot()
    return {e.get('name'): {'color': (e.get('parameters') or {}).get('color'), 'intensity': round(float((e.get('parameters') or {}).get('intensity', 0.0)), 5)}
            for e in snapshot.get('entities') or [] if 'Light' in str(e.get('class'))}


try:
    lx.eval('!scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    scene = modo.Scene()
    from moonray_modo import entities
    report['lacking_before'] = [item.name for item in entities.lacking_light_material(scene)]
    lx.eval('moonray.light.materials')
    report['lacking_after'] = [item.name for item in entities.lacking_light_material(scene)]
    report['materials'] = {}
    for item in scene.items('areaLight'):
        material = entities.light_material(item)
        report['materials'][item.name] = [float(material.channel('lightCol.' + a).get()) for a in 'RGB'] if material else None
    report['given'] = given()
    # Modo's Light Colour drives it now: one light's set to 0.5.
    first = next(iter(scene.items('areaLight')))
    material = entities.light_material(first)
    for axis in 'RGB':
        material.channel('lightCol.' + axis).set(0.5)
    report['changed_light'] = first.name
    report['given_after_change'] = given()
except Exception:
    report['error'] = traceback.format_exc()
(out / 'material-add.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
lx.out('light material probe written')
