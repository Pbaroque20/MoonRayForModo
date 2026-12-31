# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what a second Material row of the Shader Tree does to the bump and the normal map under it, by its Blend Mode: asked of
Modo's own renderer. A square for each blend, its material bumped by a noise, another material laid over; a lamp from the side. Writes
row_blend_bump.json into PROBE_OUT: how uneven each square came out ("uneven", the noise seen: its bump is still there), with the picture."""
import json
import math
import os
import pathlib
import traceback

import lx
import modo

OUT = pathlib.Path(os.environ['PROBE_OUT'])
CELL, WIDE = 48, 6
RED, BLUE = (.8, .2, .2), (.2, .2, .8)
EFFECT = os.environ.get('PROBE_EFFECT', 'bump')  # or 'displace'
report = {'error': None, 'squares': []}


def save():
    (OUT / 'row_blend_bump.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')


def made(command, kind):
    """What a command adds to the Shader Tree."""
    scene = modo.Scene()
    before = {item.id for item in scene.iterItems()}
    lx.eval(command)
    return next(item for item in scene.iterItems() if item.id not in before and item.type == kind)


def coloured(material, colour):
    for part, value in zip('RGB', colour):
        lx.eval('!item.channel advancedMaterial$diffCol.%s %s item:{%s}' % (part, value, material.id))


def square(tag, x, y):
    """A square with a material of its own, made as an artist makes one: its mask in the Shader Tree, and the material in it."""
    item = modo.Scene().addMesh(tag)
    with item.geometry as geo:
        geo.polygons.new(vertices=[geo.vertices.new((x + a * .92, y + b * .92, 0)) for a, b in ((-.5, -.5), (.5, -.5), (.5, .5), (-.5, .5))])
    for word in ('select.item {%s} set' % item.id, 'select.type polygon', 'select.all', 'poly.setMaterial {%s}' % tag, 'select.type item'):
        lx.eval('!' + word)
    mask = next(held for held in modo.Scene().items('mask', superType=False) if held.channel('ptag').get() == tag)
    return mask, next(child for child in mask.children() if child.type == 'advancedMaterial')


try:
    lx.eval('!scene.new')
    scene = modo.Scene()
    for item in list(scene.items('mesh')) + list(scene.items('light', superType=True)) + list(scene.items('environment')):
        scene.removeItems(item)
    from moonray_modo import graph
    cases = [(None, 1.0)] + [('normal', part) for part in (.05, .25, .5, .75, .95, 1.0)] + [(word, part) for word in graph.BLENDS if word != 'normal'
                                                                                             for part in ((.5, 1.0) if word in ('multiply', 'add') else (1.0,))]
    # In a Group (its Blend Mode, its opacity), the row in it whole or not; and a row whose mask is a grey of one half, or white.
    cases += [((group, part), row) for group, part, row in (('normal', 1.0, 1.0), ('normal', .5, 1.0), ('normal', 1.0, .5), ('multiply', 1.0, 1.0), ('multiply', .5, 1.0),
                                                            ('add', 1.0, 1.0), ('add', .5, 1.0))]
    cases += [('masked', .5), ('masked', 1.0)]
    rows = -(-len(cases) // WIDE)
    camera = scene.renderCamera
    place = modo.LocatorSuperType(camera._item)
    place.position.set((WIDE / 2 - .5, rows / 2 - .5, 50))
    place.rotation.set((0, 0, 0))
    for name, value in (('focalLen', .05), ('apertureX', .024 * WIDE / 24), ('apertureY', .024 * rows / 24), ('offsetX', 0.0), ('offsetY', 0.0)):
        camera.channel(name).set(value)
    for name, value in (('resX', WIDE * CELL), ('resY', rows * CELL), ('first', 1), ('last', 1)):
        scene.renderItem.channel(name).set(value)
    lamp = modo.LocatorSuperType(scene.addItem('sunLight', name='side')._item)
    lamp.rotation.set((0, math.radians(70), 0))
    for n, (blend, opacity) in enumerate(cases):
        tag = 'square_%d' % n
        mask, base = square(tag, n % WIDE, rows - 1 - n // WIDE)
        said = {'blend': blend, 'opacity': opacity}
        base.channel('bumpAmp').set(.05)
        coloured(base, RED)
        lx.eval('!select.item {%s} set' % mask.id)
        noise = made('!shader.create noise', 'noise')
        noise.channel('effect').set(EFFECT)
        group, grey = None, None
        if isinstance(blend, tuple):
            lx.eval('!select.item {%s} set' % mask.id)
            group = made('!shader.create mask', 'mask')
            lx.eval('!item.channel textureLayer$blend %s item:{%s}' % (blend[0], group.id))
            lx.eval('!item.channel textureLayer$opacity %s item:{%s}' % (blend[1], group.id))
            blend = 'normal'
        elif blend == 'masked':
            grey, opacity, blend = opacity, 1.0, 'normal'
        if blend is not None:
            lx.eval('!select.item {%s} set' % (group or mask).id)
            over = made('!shader.create advancedMaterial', 'advancedMaterial')
            over.channel('bumpAmp').set(.05)
            coloured(over, BLUE)
            try:
                lx.eval('!item.channel textureLayer$blend %s item:{%s}' % (blend, over.id))
            except Exception as wrong:
                said['refused'] = str(wrong)
            lx.eval('!item.channel textureLayer$opacity %s item:{%s}' % (opacity, over.id))
            if grey is not None:
                lx.eval('!select.item {%s} set' % mask.id)
                plain = made('!shader.create constant', 'constant')
                lx.eval('!item.channel textureLayer$effect layerMask item:{%s}' % plain.id)
                lx.eval('!item.channel constant$value %s item:{%s}' % (grey, plain.id))
            said['set'] = [over.channel('blend').get(), over.channel('opacity').get(), [round(over.channel('diffCol.' + part).get(), 3) for part in 'RGB']]
        said['rows, the lowest first'] = [child.type if child.type != 'mask' else [held.type for held in child.children()] for child in mask.children()]
        report['squares'].append(said)
    save()
    for old in OUT.glob('row_blend.*'):
        old.unlink()
    lx.eval('!render.animation {%s} openexr' % (OUT / 'row_blend'))
    picture = lx.object.Image(lx.service.Image().Load(str(next(OUT.glob('row_blend.Final Color*')))))
    held = lx.object.storage()
    held.setType('f')
    held.setSize(4)
    for n, said in enumerate(report['squares']):
        values, colours = [], []
        for y in range(8, CELL - 8, 2):
            for x in range(8, CELL - 8, 2):
                picture.GetPixel(n % WIDE * CELL + x, n // WIDE * CELL + y, lx.symbol.iIMP_RGBAFP, held)
                colours.append(held.get()[:3])
                values.append(sum(colours[-1]) / 3)
        mean = sum(values) / len(values)
        said['mean'] = [round(sum(one[k] for one in colours) / len(colours), 4) for k in range(3)]
        said['uneven'] = round(math.sqrt(sum((v - mean) ** 2 for v in values) / len(values)) / max(mean, 1e-6), 3)
except Exception:
    report['error'] = traceback.format_exc()
save()
