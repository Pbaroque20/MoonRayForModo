# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: a mesh's Curve Refinement Angle (Properties > Curves, set by mesh.curveAngle on the selected mesh) read
without selecting anything: the layer service's CurveSmoothAngle by layer index, and Item by the same index to know
whose. Two meshes, one left at Modo's default, the other set to 20 degrees. MOONRAY_PROBE_OUT/report.json."""
import json
import math
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\curve-angle')
out.mkdir(parents=True, exist_ok=True)
report = {}


def save():
    (out / 'report.json').write_text(json.dumps(report, indent=1, default=str))


try:
    lx.eval('scene.new')
    scene = modo.Scene()
    plain = scene.addMesh('Plain')
    set_one = scene.addMesh('Twenty')
    lx.eval('select.item {%s} set' % set_one.id)
    for form in ('mesh.curveAngle %r mode:freeze' % math.radians(20.0), 'mesh.curveAngle %r' % math.radians(20.0)):
        try:
            lx.eval(form)
            report['set_by'] = form
            break
        except Exception as exc:
            report.setdefault('set_failed', []).append('%s: %r' % (form, exc))
    lx.eval('select.drop item')
    layers = lx.service.Layer()
    report['layer_methods'] = [m for m in dir(layers) if not m.startswith('_')]
    found = []
    try:
        scan = lx.object.LayerScan(layers.ScanAllocate(lx.symbol.f_LAYERSCAN_ALL))
        count = scan.Count()
        for index in range(count):
            entry = {'index': index}
            try:
                entry['item'] = lx.object.Item(scan.MeshItem(index)).Ident()
            except Exception as exc:
                entry['item'] = 'failed: %r' % exc
            for label, call in (('service_in_scan', lambda: layers.CurveSmoothAngle(index)),
                                ('patch_level', lambda: layers.PatchSubdivision(index)),
                                ('spline_level', lambda: layers.SplinePatchSubdivision(index))):
                try:
                    entry[label] = call()
                except Exception as exc:
                    entry[label] = 'failed: %r' % exc
            found.append(entry)
        scan.Apply()
    except Exception:
        report['scan_error'] = traceback.format_exc()[-800:]
    report['scan'] = found
    direct = []
    for index in range(8):
        entry = {'index': index}
        for name in ('CurveSmoothAngle', 'Item'):
            try:
                value = getattr(layers, name)(index)
                entry[name] = lx.object.Item(value).Ident() if name == 'Item' else value
            except Exception as exc:
                entry[name] = 'failed: %r' % exc
        direct.append(entry)
    report['service'] = direct
    queries = {}
    for ident in (plain.id, set_one.id):
        held = queries[ident] = {}
        for first in ('query layerservice layer.index ? %s' % ident, 'query layerservice layer.index ? {%s}' % ident):
            try:
                held['index'] = lx.eval(first)
                break
            except Exception as exc:
                held.setdefault('index_failed', []).append('%s: %r' % (first, exc))
        for name in ('layer.curveSmoothAngle', 'layer.curveAngle', 'layer.curveSmooth', 'layer.splinePatch', 'layer.patchSubdiv',
                     'layer.curveSmoothing', 'layer.curveSubdiv'):
            try:
                held[name] = lx.eval('query layerservice %s ? %s' % (name, held.get('index', 'main')))
            except Exception as exc:
                held[name] = 'failed: %r' % exc
    report['queries'] = queries
    report['ids'] = {'plain': plain.id, 'twenty': set_one.id, 'twenty_radians': math.radians(20.0)}
except Exception:
    report['error'] = traceback.format_exc()
save()
