# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: picking (focus.hit: Focus, Select Mesh Here, click-select) through a hole a Render Boolean cuts.
A ground (a quad at height 0), a slab above it (a box from 1 to 2), and a Render Boolean (a cylinder along Y, radius
0.5, through the slab); the scene read as the preview reads it (host.snapshot), then rays straight down from height 10
at the hole's middle, inside the hole, and beside it. In the hole the pick should meet the ground (depth 10), not the
slab's top (depth 8). Writes test-results/boolean-pick/report.json."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\boolean-pick')
out.mkdir(parents=True, exist_ok=True)
result = {}


def mesh(name, points, faces):
    lx.eval('item.create mesh')
    item = modo.Scene().selected[0]
    item.name = name
    with modo.Mesh(item).geometry as geometry:
        made = [geometry.vertices.new(p) for p in points]
        for face in faces:
            geometry.polygons.new([made[i] for i in face])
    return item


try:
    ground = mesh('Ground', [(-5, 0, -5), (5, 0, -5), (5, 0, 5), (-5, 0, 5)], [(3, 2, 1, 0)])
    low, high = 1.0, 2.0
    corners = [(-2, low, -2), (2, low, -2), (2, low, 2), (-2, low, 2), (-2, high, -2), (2, high, -2), (2, high, 2), (-2, high, 2)]
    slab = mesh('Slab', corners, [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)])
    lx.eval('item.create renderBool')
    boolean = modo.Scene().selected[0]
    boolean.name = 'Hole'
    for name, value in (('geoType', 'cylinder'), ('radius', 0.5), ('height', 1.6)):
        try:
            boolean.channel(name).set(value)
        except Exception as exc:
            result.setdefault('channel_errors', []).append('%s: %s' % (name, exc))
    lx.eval('select.item {%s} set' % boolean.id)
    lx.eval('transform.channel pos.Y 1.5')
    import os
    if os.environ.get('MOONRAY_PROBE_MESH_CUTTER') == '1':
        # A mesh cutter instead: a box through the slab (Use Surface), Remove Surface as Modo has it by default.
        cutter = mesh('CutterBox', [(-0.5, 0.7, -0.5), (0.5, 0.7, -0.5), (0.5, 0.7, 0.5), (-0.5, 0.7, 0.5),
                                    (-0.5, 2.3, -0.5), (0.5, 2.3, -0.5), (0.5, 2.3, 0.5), (-0.5, 2.3, 0.5)],
                      [(0, 1, 2, 3), (7, 6, 5, 4), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0)])
        lx.eval('select.item {%s} set' % boolean.id)
        lx.eval('item.channel renderBool$useSrf true')
        lx.eval('volume.surf {%s}' % cutter.id)
        result['remove_surface'] = str(boolean.channel('removeSrf').get())
    save = os.environ.get('MOONRAY_PROBE_SAVE')
    if save:
        # For Rhea's harness: the render camera looking down into the hole at an angle, the scene saved as it is.
        camera = modo.Scene().renderCamera
        lx.eval('select.item {%s} set' % camera.id)
        for channel, value in (('pos.X', 0.0), ('pos.Y', 5.0), ('pos.Z', 4.0), ('rot.X', -50.0), ('rot.Y', 0.0)):
            lx.eval('transform.channel %s %s' % (channel, value))
        lx.eval('!scene.saveAs {%s} $LXOB false' % save)
        result['saved'] = save
    from moonray_modo import focus, host
    scene = host.snapshot()
    result['mesh_identities'] = [m.get('identity') for m in scene.get('meshes') or []]
    result['surfaces'] = [c.get('surface') for c in scene.get('render_booleans') or []]
    result['warnings'] = [w for w in scene.get('warnings') or [] if 'Boolean' in w]
    result['render_booleans'] = [{k: v for k, v in c.items() if k in ('name', 'shape', 'radius', 'height', 'cuts', 'hollow')}
                                 for c in scene.get('render_booleans') or []]
    result['meshes'] = [m.get('name') for m in scene.get('meshes') or []]
    # A camera at height 10 looking straight down (its local -Z along world -Y), 36 mm film, 50 mm lens.
    scene['camera'] = dict(scene['camera'], matrix=[1, 0, 0, 0, 0, 0, -1, 0, 0, 1, 0, 0, 0, 10, 0, 1], film_mm=36.0,
                           focal_mm=50.0, film_offset=[0.0, 0.0], pixel_aspect=1.0, projection='persp')
    scene['width'], scene['height'] = 400, 400
    picks = {}
    # The hole is 0.5 across at depth 8 to 9: 0.5 / 8 * 50 / 36 of the picture's half width from its middle.
    for label, (u, v) in (('middle', (0.5, 0.5)), ('inside', (0.53, 0.5)), ('beside', (0.62, 0.5))):
        found = focus.hit(scene, u, v)
        picks[label] = None if found is None else {'depth': round(found[0], 4), 'mesh': found[1].get('name'),
                                                   'cut_face_of': found[1].get('boolean_owner')}
    result['picks'] = picks
except Exception:
    result['error'] = traceback.format_exc()
(out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
