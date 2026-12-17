# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what Modo's material Double Sided does in Modo's own renderer (the user, 2026-12-16: support it), and
the material's channels as the kit reads them.

Each case is a new scene: one square 2 units across at the origin, facing the camera (its front) or away from it (its
back), its material's Double Sided on or off; a red backdrop behind it, facing the camera; a camera 5 units back; a
directional light from the camera's side, a dim grey environment. Writes to PROBE_OUT (test-results/double-sided by
default) modo_<case>.exr and report.json: the material's channels (those whose name has "side" or "dbl" first), the
square's polygon normal, and the warnings. The square's pixel at the picture's middle says whether Modo drew it."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\double-sided'))
out.mkdir(parents=True, exist_ok=True)
SIZE = 64
result = {'cases': {}}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def quad(scene, name, corners, material, colour):
    mesh = scene.addMesh(name)
    geometry = mesh.geometry
    points = [geometry.vertices.new(c) for c in corners]
    geometry.polygons.new(points)
    geometry.setMeshEdits()
    scene.select(mesh)
    lx.eval('select.type polygon')
    lx.eval('select.all')
    lx.eval('poly.setMaterial {%s} {%s} 0.8 0.0 true false' % (material, ' '.join(str(v) for v in colour)))
    lx.eval('select.drop polygon')
    lx.eval('select.type item')
    return mesh


def material_named(scene, name):
    for mask in scene.items('mask'):
        if mask.name.startswith(name) or name in mask.name:
            for child in mask.children():
                if child.type == 'advancedMaterial':
                    return child
    return None


def channels(item):
    held = {}
    for c in item.channelNames:
        try:
            v = item.channel(c).get()
        except Exception:
            continue
        if isinstance(v, (int, float, str)):
            held[c] = v
    first = {k: v for k, v in held.items() if 'side' in k.lower() or 'dbl' in k.lower()}
    return first, held


CASES = [('front_double', True, 1), ('front_single', True, 0), ('back_double', False, 1), ('back_single', False, 0),
         # mirror_*: the square off to the side facing the camera, its back toward a mirror behind it, a point light
         # between them on its back: whether reflections see a single-sided back face.
         ('mirror_double', True, 1), ('mirror_single', True, 0)]

try:
    for name, facing, double in CASES:
        entry = {}
        try:
            lx.eval('scene.new')
            scene = modo.Scene()
            render = scene.renderItem
            for c, v in (('resX', SIZE), ('resY', SIZE), ('first', 1), ('last', 1)):
                render.channel(c).set(v)
            lx.eval('time.range scene 0.0 0.0')
            # The square: counter-clockwise seen from the camera (+z) or clockwise.
            mirror = name.startswith('mirror')
            dx = 1.5 if mirror else 0.0
            ccw = [(dx - .5, -.5, 0), (dx + .5, -.5, 0), (dx + .5, .5, 0), (dx - .5, .5, 0)] if mirror else [(-1, -1, 0), (1, -1, 0), (1, 1, 0), (-1, 1, 0)]
            square = quad(scene, 'Square', ccw if facing else list(reversed(ccw)), 'SquareMat', (1.0, 1.0, 1.0))
            quad(scene, 'Backdrop', [(-6, -6, -3), (6, -6, -3), (6, 6, -3), (-6, 6, -3)], 'BackdropMat', (1.0, 0.0, 0.0))
            if mirror:
                back = material_named(scene, 'BackdropMat')
                for c, v in (('diffAmt', 0.0), ('reflAmt', 1.0), ('reflBlur', 0), ('reflFres', 0.0)):
                    try:
                        back.channel(c).set(v)
                    except Exception:
                        pass
                lx.eval('item.create pointLight')
                lamp = scene.selected[0]
                lamp.position.set((1.5, 0, -1.5))
                entry['mirror_channels'] = {c: back.channel(c).get() for c in ('diffAmt', 'reflAmt') if c in back.channelNames}
            material = material_named(scene, 'SquareMat')
            if material is not None:
                first, everything = channels(material)
                entry['side_channels_before'] = first
                for c in first:
                    if c.lower().startswith('dbl') or 'double' in c.lower():
                        material.channel(c).set(double)
                entry['side_channels'] = channels(material)[0]
                if name == 'front_double':
                    result['material_channels'] = everything
            with square.geometry as g:
                pass
            try:
                entry['normal'] = list(square.geometry.polygons[0].normal)
            except Exception as exc:
                entry['normal'] = 'unread: %s' % exc
            camera = scene.renderCamera
            camera.position.set((0, 0, 5))
            camera.rotation.set((0, 0, 0), degrees=True)
            for light in list(scene.items('light')):
                if light.type == 'pointLight':
                    continue
                if mirror:
                    scene.removeItems(light)
                    continue
                light.position.set((0, 0, 5))
                light.rotation.set((0, 0, 0), degrees=True)
            lx.eval('!scene.saveAs {%s} $LXOB false' % (out / ('%s.lxo' % name)))
            lx.eval('!render.animation {%s} openexr' % str(out / ('modo_%s' % name)))
            from moonray_modo import host, rdla
            with host.by_engine('moonray'):
                snapshot = host.snapshot()
            # Double Sided Always off: the materials' Double Sided decides (rdla.sidedness_followed).
            snapshot.setdefault('render_settings', {})['double_sided_always'] = 0
            text = rdla.scene_text(snapshot, SIZE, SIZE, 16, 0.0, str(out / ('moonray_%s.exr' % name)))
            from moonray_modo import moonlightipr_scene
            with host.by_engine('moonlightipr'):
                seen = host.snapshot()
            seen.setdefault('render_settings', {})['double_sided_always'] = 0
            payload, _, entry['moonlightipr_warnings'] = moonlightipr_scene.pack(seen, 960, 540, 0.0, set(), 64, denoise=False)
            (out / ('%s.mls' % name)).write_bytes(payload)
            (out / ('%s.rdla' % name)).write_text(text, encoding='utf-8')
            entry['side_type_lines'] = text.count('["side_type"] = 1')
            entry['double_sided'] = {tag: m.get('double_sided') for tag, m in (snapshot.get('materials') or {}).items()}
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
