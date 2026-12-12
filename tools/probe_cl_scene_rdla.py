# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: the scene in MOONRAY_PROBE_SCENE written for MoonRay and XPU2 as the preview reads it (host.snapshot,
scene_setup.configure, rdla.scene_text) to test-results/scene-rdla/<name>.rdla at PROBE_SIZE (default 640x360) with
PROBE_SAMPLES pixel samples a side (default 4), and its see-through materials listed (transmission, index, thin, Modo's
rounding) with the meshes that wear them, to <name>.json."""
import json
import os
import pathlib
import traceback
import lx

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results' / 'scene-rdla'
out.mkdir(parents=True, exist_ok=True)
name = pathlib.Path(os.environ['MOONRAY_PROBE_SCENE']).stem.replace(' ', '_')
report = {}
try:
    lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    from moonray_modo import host, rdla, scene_setup
    snapshot = host.snapshot()
    scene_setup.configure(snapshot, scene_setup.values())
    glass = {}
    for tag, material in (snapshot.get('materials') or {}).items():
        if not isinstance(material, dict):
            continue
        held = material.get('material_stack') or [material]
        top = held[-1] if isinstance(held[-1], dict) else material
        amount = top.get('transmission', top.get('tranAmt', 0)) or 0
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            amount = 0.0
        if amount > 0:
            glass[tag] = {k: v for k, v in top.items() if any(w in k.lower() for w in ('trans', 'ior', 'refract', 'thin', 'round', 'disp', 'two', 'sided', 'rough'))}
    report['glass'] = glass
    report['meshes'] = [{'name': m.get('name'), 'faces': len(m.get('faces') or []),
                         'tags': sorted(set(m.get('face_materials') or [m.get('material', '')]) & set(glass)),
                         'round': (m.get('geometry_settings') or {}).get('round_width')}
                        for m in snapshot.get('meshes') or [] if set(m.get('face_materials') or [m.get('material', '')]) & set(glass)]
    w, h = (int(v) for v in os.environ.get('PROBE_SIZE', '640x360').split('x'))
    text = rdla.scene_text(snapshot, w, h, int(os.environ.get('PROBE_SAMPLES', '4')), 0.0, str(out / (name + '.exr')))
    (out / (name + '.rdla')).write_text(text, encoding='utf-8')
    report['rdla'] = str(out / (name + '.rdla'))
except Exception:
    report['error'] = traceback.format_exc()
(out / (name + '.json')).write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
lx.eval('app.quit')
