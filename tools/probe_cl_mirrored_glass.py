# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: a glass sphere placed by a negative scale (a tester, 2026-12-16: a sphere at -3.76% on all three axes
rendered as glass turned inside out), against the same sphere at a positive scale, in Modo's own renderer and as the
kit hands it to MoonRay and MoonLightIPR.

Each case is a new scene: a sphere of radius 1 (its item scaled by the case's scale, its mesh made at radius 1 / |scale|
so that it renders the same size), glass (transparent, index 1.5), before a striped backdrop, a camera 5 units back, a
directional light from the camera's side. Writes to PROBE_OUT (test-results/mirrored-glass by default): modo_<case>.exr,
<case>.rdla (rendering moonray_<case>.exr), <case>.mls (960 x 540, for tools/render_mls_files.py), <case>.json, and
report.json (the sphere's world matrix and determinant, warnings)."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\mirrored-glass'))
out.mkdir(parents=True, exist_ok=True)
result = {'cases': {}}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def material_of(scene, name):
    for mask in scene.items('mask'):
        if name in mask.name:
            for child in mask.children():
                if child.type == 'advancedMaterial':
                    return child
    return None


CASES = [('positive', 1.0), ('negative', -1.0), ('negative_small', -0.0376)]

try:
    from moonray_modo import host, rdla, moonlightipr_scene
    for name, scale in CASES:
        entry = {}
        try:
            lx.eval('scene.new')
            scene = modo.Scene()
            render = scene.renderItem
            for c, v in (('resX', 960), ('resY', 540), ('first', 1), ('last', 1)):
                render.channel(c).set(v)
            lx.eval('time.range scene 0.0 0.0')
            # The backdrop: stripes of red and white, 8 units back.
            back = scene.addMesh('Backdrop')
            g = back.geometry
            for k in range(-6, 6):
                pts = [g.vertices.new(p) for p in ((k, -4, -3), (k + 1, -4, -3), (k + 1, 4, -3), (k, 4, -3))]
                g.polygons.new(pts)
            g.setMeshEdits()
            scene.select(back)
            lx.eval('select.type polygon')
            lx.eval('select.all')
            lx.eval('poly.setMaterial {Backdrop} {1.0 1.0 1.0} 0.8 0.0 true false')
            lx.eval('select.drop polygon')
            lx.eval('select.type item')
            # Every other stripe red.
            # The sphere.
            lx.eval('item.create mesh {Sphere}')
            sphere = scene.selected[0]
            r = 1.0 / abs(scale)
            lx.eval('tool.set prim.sphere on')
            for a, v in (('sizeX', r), ('sizeY', r), ('sizeZ', r), ('sides', 32), ('segments', 16), ('cenX', 0.0), ('cenY', 0.0), ('cenZ', 0.0)):
                try:
                    lx.eval('tool.attr prim.sphere %s %s' % (a, v))
                except Exception as exc:
                    entry.setdefault('attr_errors', []).append('%s: %s' % (a, exc))
            lx.eval('tool.apply')
            lx.eval('tool.set prim.sphere off')
            lx.eval('select.type polygon')
            lx.eval('select.all')
            lx.eval('poly.setMaterial {Glass} {1.0 1.0 1.0} 0.0 0.0 true false')
            lx.eval('select.drop polygon')
            lx.eval('select.type item')
            glass = material_of(scene, 'Glass')
            for c, v in (('diffAmt', 0.0), ('tranAmt', 1.0), ('refIndex', 1.5), ('reflAmt', 0.04), ('reflFres', 1.0)):
                try:
                    glass.channel(c).set(v)
                except Exception as exc:
                    entry.setdefault('channel_errors', []).append('%s: %s' % (c, exc))
            sphere.scale.set((scale, scale, scale))
            camera = scene.renderCamera
            camera.position.set((0, 0, 5))
            camera.rotation.set((0, 0, 0), degrees=True)
            for light in list(scene.items('light')):
                light.position.set((0, 2, 5))
                light.rotation.set((-20, 0, 0), degrees=True)
            entry['world'] = host.world_matrix(sphere)
            m = entry['world']
            entry['det'] = (m[0] * (m[5] * m[10] - m[6] * m[9]) - m[1] * (m[4] * m[10] - m[6] * m[8]) + m[2] * (m[4] * m[9] - m[5] * m[8]))
            lx.eval('!scene.saveAs {%s} $LXOB false' % (out / ('%s.lxo' % name)))
            lx.eval('!render.animation {%s} openexr' % str(out / ('modo_%s' % name)))
            with host.by_engine('moonray'):
                snapshot = host.snapshot()
            (out / ('%s.rdla' % name)).write_text(rdla.scene_text(snapshot, 480, 270, 16, 0.0, str(out / ('moonray_%s.exr' % name))), encoding='utf-8')
            if name == 'positive':
                # inst.rdla: the sphere as an instancer's two copies, one as placed and one mirrored (scale -1 on all
                # three axes): XPU2 shares an instanced mesh among its copies and reverses no mirrored copy's faces.
                import copy
                held = copy.deepcopy(snapshot)
                for mesh in held['meshes']:
                    if mesh.get('name') == 'Sphere':
                        mesh['instances'] = [[0.6, 0, 0, 0, 0, 0.6, 0, 0, 0, 0, 0.6, 0, -1.3, 0, 0, 1],
                                             [-0.6, 0, 0, 0, 0, -0.6, 0, 0, 0, 0, -0.6, 0, 1.3, 0, 0, 1]]
                (out / 'inst.rdla').write_text(rdla.scene_text(held, 480, 270, 16, 0.0, str(out / 'inst.exr')), encoding='utf-8')
            with host.by_engine('moonlightipr'):
                seen = host.snapshot()
            payload, _, entry['moonlightipr_warnings'] = moonlightipr_scene.pack(seen, 960, 540, 0.0, set(), 256, denoise=False)
            (out / ('%s.mls' % name)).write_bytes(payload)
            entry['warnings'] = snapshot.get('warnings', [])
        except Exception:
            entry['error'] = traceback.format_exc()[-2500:]
        result['cases'][name] = entry
        save()
        try:
            lx.eval('!scene.close')
        except Exception:
            pass
except Exception:
    result['error'] = traceback.format_exc()
save()
