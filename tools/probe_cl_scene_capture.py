# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line capture of a scene file as the plugin hands it to the renderers (as Export as MoonRay Scene writes it):
MOONRAY_PROBE_SCENE opened, scene_setup.configure'd, written to test-results/cl-export/<stem>.json (the snapshot,
which MoonLightIPR packs) and <stem>.rdla (MoonRay's and XPU2's scene), with a summary of its transmissive materials
in <stem>-materials.json. MOONRAY_PROBE_SIZE (e.g. 512) scales the render to that width."""
import json
import os
import pathlib
import traceback
import lx

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\cl-export')
out.mkdir(parents=True, exist_ok=True)
source = os.environ['MOONRAY_PROBE_SCENE']
stem = pathlib.Path(source).stem
result = {'file': source}
try:
    lx.eval('scene.open {%s} normal' % source)
    from moonray_modo import host, rdla, scene_setup
    held = scene_setup.values()
    snapshot = host.snapshot(evaluated_geometry=held['surface'] == 2)
    snapshot.pop('_full_capture', None)
    snapshot.pop('_evaluated_data', None)
    scene_setup.configure(snapshot, held)
    width = int(os.environ.get('MOONRAY_PROBE_SIZE', '0') or 0)
    w, h = snapshot['width'], snapshot['height']
    if width:
        w, h = width, max(1, round(h * width / w))
        snapshot['width'], snapshot['height'] = w, h
    (out / (stem + '.rdla')).write_text(rdla.scene_text(snapshot, w, h, held['samples'], held['environment'], str(out / (stem + '.exr'))),
                                        encoding='utf-8')
    for key in [k for k in snapshot if k.startswith('_')]:
        snapshot.pop(key)

    def plain(value):
        # The kit's compact arrays (Rows, Faces) as plain lists, so the file can be read back and packed.
        if isinstance(value, dict):
            return {k: plain(v) for k, v in value.items()}
        if isinstance(value, (list, tuple)):
            return [plain(v) for v in value]
        if isinstance(value, (str, bytes, int, float, bool)) or value is None:
            return value
        try:
            return [plain(v) for v in value]
        except TypeError:
            return str(value)
    (out / (stem + '.json')).write_text(json.dumps(plain(snapshot), default=str))
    glass = {}
    for name, m in snapshot.get('materials', {}).items():
        if float(m.get('transmission', 0) or 0) > 0 or float(m.get('presence', 1) or 1) < 1:
            glass[name] = {k: m.get(k) for k in ('transmission', 'transmission_color', 'thin_geometry', 'ior', 'roughness', 'presence',
                                                  'standard_material', 'class') if k in m}
    users = {}
    for mesh in snapshot.get('meshes', []):
        for mat in {mesh.get('material')} | set(mesh.get('face_materials') or []):
            if mat in glass:
                users.setdefault(mat, []).append(mesh.get('name'))
    result.update(size=[w, h], meshes=len(snapshot.get('meshes', [])), glass=glass, glass_meshes=users,
                  render={k: snapshot.get('render_settings', {}).get(k) for k in ('max_depth', 'max_mirror_depth', 'max_glossy_depth', 'enable_presence_shadows')})
except Exception:
    result['error'] = traceback.format_exc()
(out / (stem + '-materials.json')).write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
