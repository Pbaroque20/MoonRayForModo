# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: which meshes of a scene are open (an edge one polygon alone borders) and which materials let
light through, for the open-mesh refraction override (tools/port_open_mesh_refraction.py). Opens MOONRAY_PROBE_SCENE
(dialogs answered with their defaults) and writes test-results/cl-open-meshes/report.json: each mesh's name, polygon
count, open edges (meshes under MOONRAY_PROBE_MAX_POLYS polygons, 300000 unless set; others skipped), and each material
with transparency or refraction set, with its channels."""
import json
import os
import pathlib
import traceback
import lx
import modo

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results/cl-open-meshes'
out.mkdir(parents=True, exist_ok=True)
result = {'meshes': [], 'materials': []}
limit = int(os.environ.get('MOONRAY_PROBE_MAX_POLYS', '300000'))


def channel(item, name):
    try:
        return item.channel(name).get()
    except Exception:
        return None


try:
    lx.eval('!!scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    scene = modo.Scene()
    for mesh in scene.items('mesh'):
        geometry = mesh.geometry
        entry = {'name': mesh.name, 'polygons': geometry.polygons.__len__(), 'points': geometry.vertices.__len__()}
        tags = set()
        if entry['polygons'] <= limit:
            uses = {}
            corners = {}
            for polygon in geometry.polygons:
                ids = [v.index for v in polygon.vertices]
                try:
                    tags.add(polygon.materialTag)
                except Exception:
                    pass
                for k in range(len(ids)):
                    a, b = ids[k], ids[(k + 1) % len(ids)]
                    if a != b:
                        key = (min(a, b), max(a, b))
                        uses[key] = uses.get(key, 0) + 1
            entry['open_edges'] = sum(1 for n in uses.values() if n == 1)
            entry['edges'] = len(uses)
            # Per material tag where asked (MOONRAY_PROBE_TAGS): that tag's polygons alone, their open edges and normals.
            wanted = [w for w in os.environ.get('MOONRAY_PROBE_TAGS', '').split(',') if w]
            for want in wanted:
                own = {}
                normal = [0.0, 0.0, 0.0]
                count = 0
                for polygon in geometry.polygons:
                    try:
                        if polygon.materialTag != want:
                            continue
                    except Exception:
                        continue
                    count += 1
                    n = polygon.normal
                    for k in range(3):
                        normal[k] += n[k]
                    ids = [v.index for v in polygon.vertices]
                    for k in range(len(ids)):
                        a, b = ids[k], ids[(k + 1) % len(ids)]
                        if a != b:
                            key = (min(a, b), max(a, b))
                            own[key] = own.get(key, 0) + 1
                if count:
                    entry.setdefault('tags', {})[want] = {'polygons': count, 'open_edges': sum(1 for n in own.values() if n == 1),
                                                         'edges': len(own), 'normal_sum': [round(x, 2) for x in normal]}
        entry['material_tags'] = sorted(str(t) for t in tags)
        result['meshes'].append(entry)
    for material in scene.items('advancedMaterial'):
        values = {name: channel(material, name) for name in ('tranAmt', 'refIndex', 'dblSided', 'tranRough', 'tranCol.R', 'diffAmt', 'subsAmt', 'reflAmt')}
        tag = None
        try:
            mask = material.parent
            tag = channel(mask, 'ptag')
        except Exception:
            pass
        values.update(name=material.name, mask_tag=tag)
        result['materials'].append(values)
    for kind in ('material.moonrayMaterial', 'material.moonrayMoonShine', 'material.moonrayMaterialX'):
        try:
            for material in scene.items(kind):
                result['materials'].append({'name': material.name, 'type': kind})
        except Exception:
            pass
except Exception:
    result['error'] = traceback.format_exc()
(out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
lx.eval('!app.quit')
