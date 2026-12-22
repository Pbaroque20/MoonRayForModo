# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: how Modo itself makes a mesh's curves into polygons (the mesh item's Curves panel: Render Curve as
Polygons, Sides, Twist Gradient) and where its Curve Refinement Angle lives, for the kit to follow them all (the user,
2026-12-22: "for curves, render curves as polygons doesn't do anything", "have everything in the curves panel read").

A mesh of two open lines (LINE polygons, made as rdl_import makes them) and the cases: Render Curves on; with Render
Curve as Polygons, Sides 3; Sides 8; a Twist Gradient; Curve Start and End. For each, read directly and as Modo
evaluates it (host.snapshot(evaluated_geometry=True)): the meshes (vertices, faces, the first face's size, UV maps),
the render cache's surfaces and the curve entries. The mesh item's channels named like curve or angle, mesh.curveAngle
queried. With MOONRAY_PROBE_RENDER=1 each case is rendered by Modo's renderer into MOONRAY_PROBE_OUT. report.json."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\curve-polygons')
out.mkdir(parents=True, exist_ok=True)
report = {'cases': {}}


def save():
    (out / 'report.json').write_text(json.dumps(report, indent=1, default=str))


def lines(scene):
    item = scene.addMesh('Wires')
    with item.geometry as geo:
        accessor = geo.internalMesh.PolygonAccessor()
        for k in range(2):
            ids = tuple(geo.vertices.new((x * 0.25 - 1.0, 0.2 + 0.6 * k, 0.1 * (x % 2))).id for x in range(9))
            storage = lx.object.storage('p', len(ids))
            storage.set(ids)
            accessor.New(lx.symbol.iPTYP_LINE, storage, len(ids), 0)
    return item


def reading(snapshot):
    held = {'meshes': [], 'curves': [], 'surfaces': []}
    for m in snapshot.get('meshes', []):
        faces = m.get('faces') or []
        held['meshes'].append({'name': m.get('name'), 'identity': m.get('identity'), 'vertices': len(m.get('vertices') or []),
                               'faces': len(faces), 'first_face': len(faces[0]) if faces else None,
                               'uv_keys': [k for k in m if 'uv' in k.lower()], 'keys': sorted(m)[:30]})
    for e in snapshot.get('extra_geometry', []):
        if e.get('kind') == 'curves':
            held['curves'].append({'identity': e.get('identity'), 'strands': len(e.get('counts') or []), 'points': len(list(e.get('vertices') or [])),
                                   'radius': e.get('radius'), 'round': e.get('round')})
    data = snapshot.get('_evaluated_data') or {}
    for s in data.get('surfaces', []):
        held['surfaces'].append({k: s.get(k) for k in ('source_item', 'material', 'source_id')})
    held['prototypes'] = {str(k): {'segments': [{'faces': len(seg.get('faces') or []), 'per_face': len((seg.get('faces') or [[]])[0]),
                                                  'vertices': len(seg.get('vertices') or []), 'uv_sets': len(seg.get('uv_sets') or [])}
                                                 for seg in p.get('segments', [])]} for k, p in (data.get('prototypes') or {}).items()}
    return held


def case(name, mesh):
    from moonray_modo import host
    result = {}
    for mode, evaluated in (('direct', False), ('evaluated', True)):
        try:
            result[mode] = reading(host.snapshot(evaluated_geometry=evaluated))
        except Exception:
            result[mode] = {'error': traceback.format_exc()[-1200:]}
    report['cases'][name] = result
    save()
    if os.environ.get('MOONRAY_PROBE_RENDER'):
        try:
            lx.eval('!render.animation {%s} openexr' % (out / name))
        except Exception:
            report['cases'][name]['render_error'] = traceback.format_exc()[-600:]
    save()


try:
    lx.eval('scene.new')
    scene = modo.Scene()
    mesh = lines(scene)
    render = scene.renderItem
    render.channel('resX').set(480)
    render.channel('resY').set(270)
    render.channel('first').set(1)
    render.channel('last').set(1)
    camera = scene.renderCamera
    camera.position.set((0.0, 0.5, 3.0))
    camera.rotation.set((0.0, 0.0, 0.0), degrees=True)
    with mesh.geometry as geo:
        report['polygon_types'] = [str(p.type) for p in geo.polygons]
    report['curve_like_channels'] = [mesh._item.ChannelName(k) for k in range(mesh._item.ChannelCount())
                                     if any(w in mesh._item.ChannelName(k).lower() for w in ('curv', 'angle', 'subd', 'rad', 'rot', 'side', 'poly', 'start', 'end'))]
    lx.eval('select.item {%s} set' % mesh.id)
    for query in ('mesh.curveAngle ?', 'mesh.curveSubdiv ?'):
        try:
            report[query] = lx.eval(query)
        except Exception as exc:
            report[query] = 'failed: %r' % exc
    save()
    mesh.channel('curves').set(1)
    mesh.channel('radius').set(0.04)
    case('tubes', mesh)
    mesh.channel('polygons').set(1)
    mesh.channel('sides').set(3)
    case('polygons_3', mesh)
    mesh.channel('sides').set(8)
    case('polygons_8', mesh)
    try:
        keys = mesh.channel('rotGrad').envelope.keyframes
        keys.add(0.0, 0.0)
        keys.add(1.0, 1.0)
        report['twist_written'] = 'ok'
    except Exception:
        report['twist_written'] = traceback.format_exc()[-500:]
    mesh.channel('sides').set(3)
    case('polygons_3_twist', mesh)
    mesh.channel('start').set(0.25)
    mesh.channel('end').set(0.75)
    case('polygons_3_twist_span', mesh)
    lx.eval('!scene.saveAs {%s} $LXOB false' % (out / 'curve_polygons.lxo'))
except Exception:
    report['error'] = traceback.format_exc()
save()
