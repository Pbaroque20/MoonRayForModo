# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: tools/probe_mesh_light_all_engines.py's scene without the window, for rendering outside Modo: a grey
floor and ball, two Modo Mesh Lights above them (radiance 3, Visible to Camera on) whose Prototypes face down toward the
floor and camera (a square of two quads; an octagon beside a quad and a triangle), Modo's other lights and its
environment off. Saved as PROBE_OUT/scene.lxo (test-results/modo-mesh-light), what the reading makes of it in
PROBE_OUT/report.json. For a tester's XPU2 fallbacks that seemed to come with mesh lights (2026-12-14)."""
import json
import math
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\modo-mesh-light'))
out.mkdir(parents=True, exist_ok=True)
result = {}
try:
    scene = modo.Scene()
    floor = scene.addMesh('Floor')
    with floor.geometry as geo:
        points = [geo.vertices.new(p) for p in ((-4, 0, -4), (4, 0, -4), (4, 0, 4), (-4, 0, 4))]
        geo.polygons.new(list(reversed(points)))
    lx.eval('item.create mesh Ball')
    ball = next(i for i in scene.items('mesh') if i.name.startswith('Ball'))
    lx.eval('select.item {%s} set' % ball.id)
    lx.eval('tool.set prim.sphere on')
    lx.eval('tool.attr prim.sphere cenY 0.6')
    for axis in 'XYZ':
        lx.eval('tool.attr prim.sphere size%s 0.6' % axis)
    lx.eval('tool.apply')
    lx.eval('tool.set prim.sphere off')

    def prototype(name, faces_of, at):
        mesh = scene.addMesh(name)
        with mesh.geometry as geo:
            for corners in faces_of:
                geo.polygons.new([geo.vertices.new(c) for c in corners])
        mesh.position.set(at)
        mesh.rotation.set((-0.6, 0.0, 0.0))
        return mesh
    square = [[(-0.5, 0, -0.5), (0, 0, -0.5), (0, 0, 0.5), (-0.5, 0, 0.5)], [(0, 0, -0.5), (0.5, 0, -0.5), (0.5, 0, 0.5), (0, 0, 0.5)]]
    octagon = [(-0.6 + 0.35 * math.cos(math.pi * k / 4), 0, 0.35 * math.sin(math.pi * k / 4)) for k in range(8)]
    mixed = [octagon, [(-0.15, 0, -0.3), (0.25, 0, -0.3), (0.25, 0, 0.3), (-0.15, 0, 0.3)], [(0.35, 0, -0.3), (0.75, 0, 0.0), (0.35, 0, 0.3)]]
    lights = [('Square', square, (-1.6, 1.9, -0.5)), ('Mixed', mixed, (1.4, 1.9, -0.5))]
    if os.environ.get('PROBE_DENSE'):
        # A dense Mesh Light (the tester, 2026-12-14: "the mesh light having too many polygons"): a sphere of
        # PROBE_DENSE sides by half as many segments, in place of the square.
        sides = int(os.environ['PROBE_DENSE'])
        lx.eval('item.create mesh Dense')
        dense = next(i for i in scene.items('mesh') if i.name.startswith('Dense'))
        lx.eval('select.item {%s} set' % dense.id)
        lx.eval('tool.set prim.sphere on')
        lx.eval('tool.attr prim.sphere sides %d' % sides)
        lx.eval('tool.attr prim.sphere segments %d' % max(3, sides // 2))
        for axis in 'XYZ':
            lx.eval('tool.attr prim.sphere size%s 0.4' % axis)
        lx.eval('tool.apply')
        lx.eval('tool.set prim.sphere off')
        dense.position.set((-1.6, 1.9, -0.5))
        result['dense_polygons'] = len(dense.geometry.polygons)
        lights = [('Dense', None, None)] + lights[1:]
    for name, faces, at in lights:
        mesh = dense if faces is None else prototype(name, faces, at)
        before = {i.id for i in scene.items('meshLight', superType=False)}
        lx.eval('item.create meshLight')
        light = next(i for i in scene.items('meshLight', superType=False) if i.id not in before)
        light.name = name + ' Light'
        lx.eval('select.item {%s} set' % light.id)
        lx.eval('light.mesh mesh:{%s}' % mesh.id)
        light.channel('radiance').set(3.0)
        light.channel('visCam').set(1)
    for other in [i for i in scene.items('light') if i.type != 'meshLight']:
        other.channel('render').set('off')
    for environment in list(scene.items('environment')):
        scene.removeItems(environment)
    camera = scene.renderCamera or modo.Camera(next(iter(scene.items('camera'))))
    camera.position.set((0.0, 1.3, 6.5))
    camera.rotation.set((-0.08, 0.0, 0.0))
    for name, value in (('resX', 640), ('resY', 360), ('first', 1), ('last', 1)):
        scene.renderItem.channel(name).set(value)
    lx.eval('!scene.saveAs {%s} $LXOB false' % (out / 'scene.lxo'))
    from moonray_modo import host
    shot = host.snapshot()
    result['lights'] = [{k: v for k, v in l.items() if k != 'shape'} for l in shot.get('lights') or []]
    result['warnings'] = shot.get('warnings')
except Exception:
    result['error'] = traceback.format_exc()
(out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
