# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what the kit makes of a mesh's curves under Modo's own Curves controls (the mesh item's Render Curves,
Curve Radius Unit, Curve Radius) and under MoonRay's (object overrides' Render Curves as Tubes and widths). A tester,
2026-12-21: changing the Curves values "doesn't change anything in terms of width", and the curve renders "even if the
option Render Curves as Tubes is turned off".

A mesh of three line polygons and one spline (CURV). For each case, read directly and evaluated (host.snapshot and
host.snapshot(evaluated_geometry=True)): the curve entries (kind, identity, radius, first radii, strand count) and the
notices. report.json in MOONRAY_PROBE_OUT also holds Modo's defaults for the mesh's curve channels."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or 'test-results/modo-curves')
out.mkdir(parents=True, exist_ok=True)
report = {}
CHANNELS = ('curves', 'radUnit', 'radius', 'polygons', 'sides', 'start', 'end', 'radGrad', 'rotGrad')


def save():
    (out / 'report.json').write_text(json.dumps(report, indent=1, default=str))


def channels(item):
    held = {}
    for name in CHANNELS:
        try:
            held[name] = item.channel(name).get()
        except Exception as exc:
            held[name] = 'unread: %s' % exc
    return held


def reading(snapshot, mesh):
    held = []
    for entry in snapshot.get('extra_geometry', []):
        if entry.get('kind') != 'curves':
            continue
        radii = entry.get('radii') or []
        held.append({'identity': entry.get('identity'), 'source_item': entry.get('source_item'), 'radius': entry.get('radius'),
                     'radii': [round(float(r), 6) for r in radii[:4]], 'radii_range': [min(radii), max(radii)] if radii else None,
                     'strands': len(entry.get('counts') or [])})
    return {'curves': held, 'warnings': [w for w in snapshot.get('warnings', []) if 'urve' in w or 'radi' in w]}


def case(name, mesh):
    from moonray_modo import host
    result = {'channels': channels(mesh)}
    for mode, evaluated in (('direct', False), ('evaluated', True)):
        try:
            result[mode] = reading(host.snapshot(evaluated_geometry=evaluated), mesh)
        except Exception:
            result[mode] = {'error': traceback.format_exc()[-1500:]}
    report[name] = result
    save()


try:
    lx.eval('scene.new')
    scene = modo.Scene()
    mesh = scene.addMesh('Wires')
    with mesh.geometry as geo:
        for k in range(3):
            line = [geo.vertices.new((x * 0.5 - 1.0, 0.5 + 0.3 * k, 0.0)) for x in range(5)]
            geo.polygons.new(line, reversed=False)
    # The three polygons as lines: two-or-more-point polygons made as faces, retyped.
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('select.type polygon')
    lx.eval('select.all')
    lx.eval('poly.convert line face true')
    lx.eval('select.type item')
    curve = scene.addMesh('Spline')
    lx.eval('select.item {%s} set' % curve.id)
    lx.eval('tool.set prim.curve on')
    lx.eval('tool.reset')
    lx.eval('tool.setAttr prim.curve ptX 0.0')
    lx.eval('tool.doApply')
    lx.eval('tool.set prim.curve off')
    report['polygon_types'] = {}
    for item in (mesh, curve):
        with item.geometry as geo:
            report['polygon_types'][item.name] = [str(p.type) for p in geo.polygons]
    report['defaults'] = {'Wires': channels(mesh), 'Spline': channels(curve)}
    from moonray_modo import extra_geometry
    report['modo_curves_default'] = extra_geometry.modo_curves(mesh)
    save()
    case('default', mesh)
    mesh.channel('curves').set(1)
    case('modo_render_curves_on', mesh)
    mesh.channel('radUnit').set('meters')
    mesh.channel('radius').set(0.02)
    case('modo_radius_2cm_meters', mesh)
    mesh.channel('radius').set(0.05)
    case('modo_radius_5cm_meters', mesh)
    # A Radius Gradient of two keys: full at the curve's start, a fifth at its end.
    try:
        keys = mesh.channel('radGrad').envelope.keyframes
        keys.add(1.0, 0.0)
        keys.add(0.2, 1.0)
        report['gradient_written'] = 'ok'
    except Exception:
        report['gradient_written'] = traceback.format_exc()[-600:]
    from moonray_modo import extra_geometry
    report['gradient_keyed'] = extra_geometry._gradient(mesh, 'radGrad')
    tries = {}
    index = mesh._item.ChannelLookup('radGrad')
    for label, action in (('setup', lx.symbol.s_ACTIONLAYER_SETUP), ('edit', lx.symbol.s_ACTIONLAYER_EDIT), ('evaluated', None)):
        try:
            read = lx.object.ChannelRead(scene.scene.Channels(action, 0.0))
            envelope = lx.object.Envelope(read.Envelope(mesh._item, index))
            tries['envelope_' + label] = [envelope.Evaluate(t) for t in (0.0, 0.5, 1.0)]
        except Exception as exc:
            tries['envelope_' + label] = 'failed: %r' % exc
        try:
            read = lx.object.ChannelRead(scene.scene.Channels(action, 0.0))
            value = read.ValueObj(mesh._item, index)
            tries['valueobj_' + label] = str(type(value))
            for kind in ('GradientFilter', 'Envelope'):
                try:
                    wrapped = getattr(lx.object, kind)(value)
                    tries['valueobj_%s_%s' % (label, kind)] = [wrapped.Evaluate(t) for t in (0.0, 0.5, 1.0)]
                except Exception as exc:
                    tries['valueobj_%s_%s' % (label, kind)] = 'failed: %r' % exc
        except Exception as exc:
            tries['valueobj_' + label] = 'failed: %r' % exc
    for label, item in (('keyed', mesh), ('untouched', curve)):
        at = item._item.ChannelLookup('radGrad')
        try:
            read = lx.object.ChannelRead(scene.scene.Channels(None, 0.0))
            gradient = lx.object.GradientFilter(read.ValueObj(item._item, at))
            tries['filter_' + label] = [gradient.Evaluate(0.0, x) for x in (0.0, 0.25, 0.5, 1.0)]
            tries['filter_swapped_' + label] = [gradient.Evaluate(x, 0.0) for x in (0.0, 0.25, 0.5, 1.0)]
        except Exception as exc:
            tries['filter_' + label] = 'failed: %r' % exc
        try:
            read = lx.object.ChannelRead(scene.scene.Channels(lx.symbol.s_ACTIONLAYER_SETUP, 0.0))
            envelope = lx.object.Envelope(read.Envelope(item._item, at))
            tries['envelope_' + label] = [envelope.EvaluateF(x) for x in (0.0, 0.25, 0.5, 1.0)]
            keys = envelope.Enumerator()
            count = 0
            try:
                keys.First()
                count = 1
                while True:
                    keys.Next()
                    count += 1
            except LookupError:
                pass
            tries['keys_' + label] = count
        except Exception as exc:
            tries['envelope_' + label + '_methods'] = 'failed: %r' % exc
    report['gradient_reads'] = tries
    case('modo_radius_5cm_gradient', mesh)
    mesh.channel('radUnit').set('pixels')
    mesh.channel('radius').set(3.0)
    case('modo_radius_3px', mesh)
    from moonray_modo import host as reader
    whole = [e for e in reader.snapshot().get('extra_geometry', []) if e.get('kind') == 'curves']
    report['whole_points'] = [[[round(c, 4) for c in v] for v in list(e['vertices'])[:10]] for e in whole]
    mesh.channel('start').set(0.25)
    mesh.channel('end').set(0.75)
    case('modo_start_end_quarter', mesh)
    from moonray_modo import host as reader
    spans = [e for e in reader.snapshot().get('extra_geometry', []) if e.get('kind') == 'curves']
    report['start_end_points'] = [[[round(c, 4) for c in v] for v in list(e['vertices'])[:9]] for e in spans]
    mesh.channel('start').set(0.0)
    mesh.channel('end').set(1.0)
    mesh.channel('curves').set(0)
    case('modo_render_curves_off', mesh)
    from moonray_modo import options, properties
    values = options.object_values(properties.read(mesh))
    values.update(curves=False)
    properties.write(mesh, options.object_values(values))
    case('moonray_tubes_off_no_overrides', mesh)
    values.update(override=True, curves=False)
    properties.write(mesh, options.object_values(values))
    case('moonray_tubes_off_overrides', mesh)
    values.update(override=True, curves=True, curve_root_width=10.0, curve_tip_width=10.0)
    properties.write(mesh, options.object_values(values))
    case('moonray_tubes_10mm_overrides', mesh)
    lx.eval('!scene.saveAs {%s} $LXOB false' % (out / 'modo_curves.lxo'))
except Exception:
    report['error'] = traceback.format_exc()
save()
