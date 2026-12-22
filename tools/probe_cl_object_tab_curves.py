# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line (2026-12-22): the MoonRay Object tab's Curves section removed, a mesh's curves rendered as Modo's own
Curves settings have them, hair keeping its strands in the Hair section. A MoonRay scene's tapered B-spline curves
imported (moonray.rdl.apply): the mesh has Render Curves on, the Curve Radius of the wider end and a Radius Gradient down
to the tip, the curve as the path it takes; the strand commands answer and the Curves section's are gone.
MOONRAY_PROBE_OUT/report.json."""
import json
import os
import pathlib
import traceback

import lx
import modo

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\object-tab-curves')
out.mkdir(parents=True, exist_ok=True)
report = {}


def save():
    (out / 'report.json').write_text(json.dumps(report, indent=1, default=str))


try:
    from moonray_modo import extra_geometry, options, properties, rdl_import
    records = [dict(name='black', type='HairDiffuseMaterial', attributes={}),
               dict(name='layer', type='Layer', attributes={'geometries': ['/s/hair'], 'parts': [''], 'surface_shaders': ['black']}),
               dict(name='/s/hair', type='RdlCurveGeometry',
                    attributes={'curves_vertex_count': [5], 'vertex_list_0': [[0, 0, 0], [0, 1, 0], [1, 0, 0], [1, 1, 0], [1, 2, 0]],
                                'radius_list': [.004, .003, .002, .0015, .001], 'curve_type': 2})]
    data = rdl_import.plan({'version': 1, 'objects': records}, 'probe.rdla')
    report['plan'] = [(c['name'], c['kind'], [len(line) for line in c['lines']], c['root_mm'], c['tip_mm']) for c in data['curves']]
    rdl_import.pending = dict(data, alone=False)
    lx.eval('moonray.rdl.apply')
    report['warnings'] = (rdl_import.result or {}).get('warnings') if isinstance(rdl_import.result, dict) else str(rdl_import.result)[:400]
    scene = modo.Scene()
    meshes = [item for item in scene.items('mesh')]
    report['meshes'] = [item.name for item in meshes]
    mesh = next(item for item in meshes if 'hair' in item.name.lower())
    report['channels'] = {key: mesh.channel(key).get() for key in ('curves', 'radius', 'radUnit')}
    report['gradient'] = extra_geometry._gradient(mesh, 'radGrad')
    report['overrides'] = {k: v for k, v in options.object_values(properties.read(mesh)).items() if k.startswith(('override', 'curve', 'hair'))}
    shape = extra_geometry.curve_shape(mesh, {})
    report['shape'] = {k: v for k, v in (shape or {}).items() if k != 'gradient'}
    with mesh.geometry as geo:
        report['points'] = len(geo.vertices)
        report['polygons'] = [(geo.polygons[i].type, len(geo.polygons[i].vertices)) for i in range(len(geo.polygons))]
    collected = extra_geometry.collect(scene, [], properties.scene_settings().get('production', {}))
    report['collected'] = [(e.get('kind'), len(e.get('counts') or []), len(e.get('vertices') or []), e.get('radius'),
                            [round(v, 5) for v in (e.get('radii') or [])[:3]]) for e in collected]
    mesh.select(True)
    report['commands'] = {}
    for name in ('curve_root_width', 'curve_tip_width', 'curve_envelope', 'curve_round', 'curve_uv', 'curves', 'curve_samples', 'curve_basis'):
        try:
            report['commands'][name] = lx.eval('moonray.object.%s ?' % name)
        except Exception as exc:
            report['commands'][name] = 'failed: %s' % exc
except Exception:
    report['error'] = traceback.format_exc()
save()
