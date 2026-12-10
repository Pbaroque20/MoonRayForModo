# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what a Render Boolean item is in Modo (render booleans, booleans/sdf_booleans.h). A new scene; a cube and
a Render Boolean made; the cube chosen as the boolean's surface (volume.surf); then the boolean's channels (names, types,
values) and every graph that links it to anything, either way. Writes PROBE_OUT/report.json.
Run: tools/launch_gui_probe.py probe_cl_render_boolean.py --wait (modo_cl did not start its scripts on 2026-12-09)."""
import json
import os
import pathlib
import traceback
import lx
import lxu.select
import modo

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\render-boolean-probe'))
out.mkdir(parents=True, exist_ok=True)
report = {'steps': []}


def save():
    (out / 'report.json').write_text(json.dumps(report, indent=1, default=str))


def step(name, fn):
    try:
        report['steps'].append([name, fn()])
    except Exception:
        report['steps'].append([name, 'error', traceback.format_exc()])
    save()


try:
    lx.eval('scene.new')
    scene = modo.Scene()
    lx.eval('script.run "macro.scriptservice:92663570022:macro"') if False else None
    lx.eval('item.create mesh')
    cube = scene.selected[0]
    cube.name = 'Cutter'
    lx.eval('item.create renderBool')
    boolean = scene.selected[0]
    report['boolean'] = {'type': boolean.type, 'name': boolean.name, 'id': boolean.id}

    def channels():
        found = {}
        for i in range(boolean.internalItem.ChannelCount()):
            name = boolean.internalItem.ChannelName(i)
            try:
                found[name] = [boolean.internalItem.ChannelType(i), boolean.channel(name).get()]
            except Exception as error:
                found[name] = ['?', str(error)]
        return found
    step('channels', channels)
    step('geoType choices', lambda: lx.eval('item.channel renderBool$geoType ? ') if False else None)

    def link():
        scene.select(boolean)
        results = []
        for form in ('volume.surf %s' % cube.id, 'volume.surf {%s}' % cube.name, 'volume.surf'):
            try:
                lx.eval(form)
                results.append([form, 'ran'])
                break
            except Exception as error:
                results.append([form, str(error)])
        return results
    step('link surface', link)

    def graphs():
        found = []
        svc = lx.service.Scene()
        raw = scene.internalItem if hasattr(scene, 'internalItem') else None
        lxscene = lx.object.Scene(scene)
        for g in range(lxscene.GraphCount()):
            graph = lx.object.ItemGraph(lxscene.GraphByIndex(g))
            name = lx.object.SceneGraph(graph).Name()
            try:
                fw = [lx.object.Item(graph.FwdByIndex(boolean, i)).Ident() for i in range(graph.FwdCount(boolean))]
                rv = [lx.object.Item(graph.RevByIndex(boolean, i)).Ident() for i in range(graph.RevCount(boolean))]
            except Exception:
                continue
            if fw or rv:
                found.append({'graph': name, 'forward': fw, 'reverse': rv})
        return {'cube': cube.id, 'links': found}
    step('graphs', graphs)
except Exception:
    report['error'] = traceback.format_exc()
save()
try:
    lx.eval('app.quit')
except Exception:
    pass
