# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: how Modo lays an image on a surface by the Triplanar projection (the user, 2026-12-03: "we also need
to make sure triplanar projection works as well"). A ball of radius 0.5 at the origin, seen from +Z by a long lens (nearly
straight on), luminous only (no lights, a black environment), its luminous colour the image tools/make_uv_code_image.py
makes (red u, green v): each pixel's red and green, with the three planes' known coordinates there, give the planes'
weights. Cases: Blending Hardness 0, 0.5 and 1; the locator sized 0.5 (whether the weights follow the normal or the
place over the locator's size); the locator turned 30 degrees about Y. Each renders modo_<case>.exr and writes the
plugin's scene (<case>.rdla) and report.json. PROBE_OUT: the folder (test-results/surface-triplanar)."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\surface-triplanar'))
out.mkdir(parents=True, exist_ok=True)
IMAGE = os.environ.get('PROBE_IMAGE', str(out / 'uv_code.exr'))
SIZE = (256, 256)
DISTANCE = 50.0
APERTURE = 0.036
WIDTH = 1.1            # metres seen across at the ball's middle
FOCAL = APERTURE * DISTANCE / WIDTH
# name: (hardness, locator size, locator turn about Y in degrees)
CASES = [('planar', 0.0, 1.0, 0.0), ('hard0', 0.0, 1.0, 0.0), ('hard05', 0.5, 1.0, 0.0), ('hard1', 1.0, 1.0, 0.0),
         ('size05', 0.0, 0.5, 0.0), ('turn30', 0.0, 1.0, 30.0)]
result = {'size': SIZE, 'distance': DISTANCE, 'aperture': APERTURE, 'focal': FOCAL, 'cases': {}}


def plain(value):
    """json.dumps' default for a snapshot (as tools/soak/grid.plain): a mesh's rows as lists of their rows."""
    try:
        from moonray_modo.rows import Rows
    except ImportError:
        Rows = ()
    if Rows and isinstance(value, Rows):
        return [list(row) if isinstance(row, (tuple, list)) else row for row in value]
    return str(value)


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str))


def set_channel(item, name, value):
    try:
        item.channel(name).set(value)
    except Exception:
        lx.eval('item.channel {%s} {%s} item:{%s}' % (name, value, item.id))


try:
    from moonray_modo import host, rdla
    scene = modo.Scene()
    render = scene.renderItem
    for name, value in (('resX', SIZE[0]), ('resY', SIZE[1]), ('first', 1), ('last', 1)):
        render.channel(name).set(value)
    for kind in ('sunLight', 'pointLight', 'spotLight', 'areaLight'):
        for light in scene.items(kind):
            light.channel('render').set('off')
    environment = next(iter(scene.items('environment')))
    envmat = next((i for i in environment.children() if i.type == 'envMaterial'), None)
    if envmat is not None:
        envmat.channel('type').set('constant')
        for axis in 'RGB':
            envmat.channel('zenColor.' + axis).set(0.0)
    camera = scene.renderCamera
    camera.position.set((0, 0, DISTANCE))
    camera.rotation.set((0, 0, 0))
    camera.channel('projType').set('persp')
    for name, value in (('focalLen', FOCAL), ('apertureX', APERTURE), ('apertureY', APERTURE)):
        set_channel(camera, name, value)
    lx.eval('item.create mesh')
    lx.eval('tool.set prim.sphere on')
    for attribute, value in (('sizeX', 0.5), ('sizeY', 0.5), ('sizeZ', 0.5), ('sides', 96), ('segments', 48)):
        try:
            lx.eval('tool.attr prim.sphere %s %s' % (attribute, value))
        except RuntimeError:
            result.setdefault('sphere_attributes_refused', []).append(attribute)
    lx.eval('tool.apply')
    lx.eval('tool.set prim.sphere off')
    # The ball's own material group (as tools/probe_cl_rjj_reference.py makes one), the image above the material in it.
    mesh = scene.items('mesh')[-1]
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('select.typeFrom polygon')
    lx.eval('select.all')
    lx.eval('poly.setMaterial {tri_glow} {0.5 0.5 0.5} 0.8 0.0 true false false')
    lx.eval('select.typeFrom item')
    material = [m for m in scene.items('advancedMaterial') if m.parent is not None and 'tri_glow' in (m.parent.name or '')][-1]
    for name, value in (('diffAmt', 0.0), ('specAmt', 0.0), ('reflAmt', 0.0), ('radiance', float(os.environ.get('PROBE_RADIANCE', '1.0')))):
        set_channel(material, name, value)
    for axis in 'RGB':
        material.channel('lumiCol.' + axis).set(1.0)
    group = material.parent
    lx.eval('clip.addStill {%s}' % IMAGE)
    clip = scene.items('videoStill')[-1]
    lx.eval('!item.create imageMap')
    layer = scene.selected[0]
    lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), layer.id))
    lx.eval('select.item {%s} set' % layer.id)
    lx.eval('texture.setIMap {%s}' % clip.id)
    layer.channel('effect').set('lumiColor')
    result['layer'] = {'parent': layer.parent.name if layer.parent else None, 'index': layer.parentIndex,
                       'material_index': material.parentIndex, 'effect': str(layer.channel('effect').get()),
                       'clips': len(scene.items('videoStill'))}
    locator = next(i for i in layer.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator')
    result['default_hardness'] = float(locator.channel('triplanarBlending').get())
    for name, hardness, size, turn in CASES:
        entry = {}
        try:
            locator.channel('projType').set('planar' if name == 'planar' else 'triplanar')
            set_channel(locator, 'triplanarBlending', hardness)
            locator.scale.set((size, size, size))
            locator.rotation.set((0, turn, 0), degrees=True)
            entry['locator'] = {c: str(locator.channel(c).get()) for c in ('projType', 'projAxis', 'triplanarBlending', 'tileU', 'tileV')}
            entry['matrix'] = host.world_matrix(locator)
            lx.eval('!render.animation {%s} openexr' % str(out / ('modo_%s' % name)))
            snapshot = host.snapshot()
            (out / ('%s.rdla' % name)).write_text(
                rdla.scene_text(snapshot, SIZE[0], SIZE[1], 4, 0.0, str(out / ('moonray_%s.exr' % name))), encoding='utf-8')
            entry['warnings'] = list(snapshot.get('warnings', []))[:6]
            # The scene as the plugin reads it (for MoonLightIPR, as tools/probe_cl_environment_projections.py keeps it).
            kept = {k: v for k, v in snapshot.items() if not k.startswith('_')}
            (out / ('%s.json' % name)).write_text(json.dumps(kept, default=plain), encoding='utf-8')
        except Exception:
            entry['error'] = traceback.format_exc()[-2500:]
        result['cases'][name] = entry
        save()
except Exception:
    result['error'] = traceback.format_exc()
save()
