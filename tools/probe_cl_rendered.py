# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what Modo's own renderer shows of a scene's items, held against what the kit takes to be rendered
(host.render_visible) and against the surfaces listed by the geometry adapter (MR_surface_list) and by Modo's render cache.

A square of its own for every setting of Render and Visible of an item, of what it is under, and of the Groups it is in, all in one
picture of Modo's; then a spot light over a floor for each. A third scene has items hidden by Modo's Hide commands, which change no
channel. Writes rendered.json into PROBE_OUT, with the pictures: "wrong" is to be empty everywhere."""
import itertools
import json
import math
import os
import pathlib
import time
import traceback

import lx
import modo

OUT = pathlib.Path(os.environ['PROBE_OUT'])
RENDER, SHOWN, GROUP = ('default', 'on', 'off'), ('default', 'on', 'off', 'allOff'), ('default', 'on', 'off')
WIDE, CELL = 24, 8
report = {'error': None}


def save():
    (OUT / 'rendered.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')


def cases():
    """(what the item is in or under, the settings)."""
    found = [('under a locator', one) for one in itertools.product(RENDER, SHOWN, RENDER, SHOWN)]
    found += [('under two', one) for one in itertools.product(SHOWN, SHOWN, SHOWN)]
    found += [('in a Group', one) for one in itertools.product(GROUP, RENDER, SHOWN)]
    found += [('under what is in a Group', one) for one in itertools.product(GROUP, SHOWN)]
    for what in ('in two Groups', 'in two Groups, the second put in first', 'in two Groups, the second first in the list'):
        found += [(what, one) for one in itertools.product(GROUP, GROUP)]
    for what in ('in two Groups under a third', 'in a Group and the one that is in', 'in a Group under a third, and in another'):
        found += [(what, one) for one in itertools.product(GROUP, GROUP, GROUP)]
    return found


def put(item, render=None, shown=None):
    if render is not None:
        item.channel('render').set(render)
    if shown is not None:
        item.channel('visible').set(shown)
    return item


def group(says):
    """A Group made as Modo's own command makes one (one made by a script alone has no Render)."""
    scene = modo.Scene()
    before = {held.id for held in scene.items('group')}
    lx.eval('!select.drop item')
    lx.eval('!group.create {} std empty')
    made = next(held for held in scene.items('group') if held.id not in before)
    return put(made, says)


def join(held, item):
    held.itemGraph('itemGroups') >> item.itemGraph('itemGroups')


def arrange(what, settings, item):
    scene = modo.Scene()
    if what == 'under a locator':
        item.setParent(put(scene.addItem('groupLocator'), *settings[:2]))
        put(item, *settings[2:])
    elif what == 'under two':
        top, under = (put(scene.addItem('groupLocator'), None, shown) for shown in settings[:2])
        under.setParent(top)
        item.setParent(under)
        put(item, None, settings[2])
    elif what == 'in a Group':
        join(group(settings[0]), put(item, *settings[1:]))
    elif what == 'under what is in a Group':
        under = put(scene.addItem('groupLocator'), None, settings[1])
        item.setParent(under)
        join(group(settings[0]), under)
    else:
        first, second = group(settings[0]), group(settings[1])
        third = group(settings[2]) if len(settings) > 2 else None
        order = (first, second)
        if what == 'in two Groups, the second put in first':
            order = (second, first)
        elif what == 'in two Groups, the second first in the list':
            lx.eval('!group.parent {%s} {} 0' % second.id)
        elif what == 'in two Groups under a third':
            first.setParent(third)
            second.setParent(third)
        elif what == 'in a Group and the one that is in':
            first.setParent(third)
            order = (second, first, third)
        elif what == 'in a Group under a third, and in another':
            first.setParent(third)
        for held in order:
            join(held, item)


def square(name, x, y, size):
    item = modo.Scene().addMesh(name)
    with item.geometry as geo:
        geo.polygons.new(vertices=[geo.vertices.new((x + a * size, y + b * size, 0)) for a, b in ((-.5, -.5), (.5, -.5), (.5, .5), (-.5, .5))])
    return item


def lamp(name, x, y):
    item = modo.LocatorSuperType(modo.Scene().addItem('spotLight', name=name)._item)
    item.position.set((x, y, 3))
    item.channel('cone').set(math.radians(9))
    item.channel('edge').set(0.0)
    return item


def fresh(rows, glowing):
    """An empty scene seen from the front, one unit a cell."""
    lx.eval('!scene.new')
    scene = modo.Scene()
    for item in list(scene.items('mesh')) + list(scene.items('light', superType=True)) + list(scene.items('environment')):
        scene.removeItems(item)
    camera = scene.renderCamera
    place = modo.LocatorSuperType(camera._item)
    place.position.set((WIDE / 2 - .5, rows / 2 - .5, 50))
    place.rotation.set((0, 0, 0))
    for name, value in (('focalLen', .05), ('apertureX', .024), ('apertureY', .024 * rows / WIDE), ('offsetX', 0.0), ('offsetY', 0.0)):
        camera.channel(name).set(value)
    for name, value in (('resX', WIDE * CELL), ('resY', rows * CELL), ('first', 1), ('last', 1)):
        scene.renderItem.channel(name).set(value)
    scene.items('advancedMaterial')[0].channel('radiance').set(1.0 if glowing else 0.0)
    if not glowing:
        square('floor', WIDE / 2 - .5, rows / 2 - .5, 60)
    return scene


def seen(name, count, rows):
    """Whether each cell of the picture Modo's renderer makes of the scene has something in it."""
    for old in OUT.glob(name + '.*'):
        old.unlink()
    lx.eval('!render.animation {%s} openexr' % (OUT / name))
    picture = lx.object.Image(lx.service.Image().Load(str(next(OUT.glob(name + '.Final Color*')))))
    held = lx.object.storage()
    held.setType('f')
    held.setSize(4)
    values = []
    for n in range(count):
        picture.GetPixel(n % WIDE * CELL + CELL // 2, (rows - 1 - n // WIDE) * CELL + CELL // 2, lx.symbol.iIMP_RGBAFP, held)
        values.append(max(held.get()[:3]))
    most = max(values)
    return [value > most * .3 for value in values] if most > 0 else [False] * count


def listed(own):
    """The meshes listed as rendered, by the geometry adapter's own list or by Modo's render cache; and how."""
    from moonray_modo import evaluated, geometry_cache
    os.environ['MOONRAY_MODO_SURFACE_LIST'] = '1' if own else '0'
    geometry_cache.LAST.pop('listed', None)
    found = evaluated.capture(0.0, None, False, kept=False, read=geometry_cache.straight(None, 0.0, False))
    os.environ.pop('MOONRAY_MODO_SURFACE_LIST')
    return {surface['source_item'] for surface in found['surfaces']}, geometry_cache.LAST.get('listed')


def settings(name):
    from moonray_modo import evaluated, host
    evaluated._load()
    made = cases()
    rows = math.ceil(len(made) / WIDE)
    scene = fresh(rows, name == 'meshes')
    items = []
    for n, (what, held) in enumerate(made):
        x, y = n % WIDE, n // WIDE
        item = square('mesh %d' % n, x, y, .8) if name == 'meshes' else lamp('light %d' % n, x, y)
        arrange(what, held, item)
        items.append(item.id)
    shown = seen(name, len(made), rows)
    said = {'the kit': [bool(host.render_visible(scene.item(identity))) for identity in items]}
    with host.held_channels():
        said['the kit, in a reading'] = [bool(host.render_visible(scene.item(identity))) for identity in items]
    entry = report[name] = {'cells': len(made), 'shown': sum(shown)}
    if name == 'meshes':
        for word, own in (('the adapter', True), ('the render cache', False)):
            found, how = listed(own)
            said[word] = [identity in found for identity in items]
            if own:
                entry['listed'] = how
    entry['wrong'] = {word: [[*made[n], 'Modo shows it' if shown[n] else 'Modo does not'] for n in range(len(made)) if held[n] != shown[n]]
                      for word, held in said.items()}


def commands():
    """What Modo's Hide command (hide.sel) takes out of its pictures: a mesh, what is under one, an instance, a light."""
    from moonray_modo import evaluated
    evaluated._load()
    scene = fresh(2, False)
    names = ['a mesh', 'a mesh hidden', 'under a mesh hidden', 'an instance', 'an instance hidden', 'a light', 'a light hidden', 'lit by a mesh']
    floor = next(item for item in scene.items('mesh') if item.name == 'floor')
    floor.channel('render').set('off')
    items = [square('m%d' % n, n, 0, .8) for n in range(3)]
    items[2].setParent(items[1])
    for n in (3, 4):
        copy = modo.LocatorSuperType(scene.duplicateItem(items[0], instance=True)._item)
        copy.position.set((n, 0, 0))
        items.append(copy)
    ground = square('ground', 5.5, 0, 2)
    items += [lamp('l%d' % n, n, 0) for n in (5, 6)]
    scene.items('advancedMaterial')[0].channel('radiance').set(0.02)
    lx.eval('!select.typeFrom item;pivot;center;edge;polygon;vertex;ptag true')
    for n in (1, 4, 6):
        lx.eval('!select.item {%s} set' % items[n].id)
        lx.eval('!hide.sel')
    lx.eval('!select.drop item')
    for old in OUT.glob('commands.*'):
        old.unlink()
    lx.eval('!render.animation {%s} openexr' % (OUT / 'commands'))
    picture = lx.object.Image(lx.service.Image().Load(str(next(OUT.glob('commands.Final Color*')))))
    held = lx.object.storage()
    held.setType('f')
    held.setSize(4)
    report['commands'] = {}
    for n, name in enumerate(names[:7]):
        picture.GetPixel(n * CELL + CELL // 2, CELL + CELL // 2, lx.symbol.iIMP_RGBAFP, held)
        report['commands'][name] = [round(value, 4) for value in held.get()[:3]]
    report['commands']['ground'] = ground.name


OUT.mkdir(parents=True, exist_ok=True)
for step in (lambda: settings('meshes'), lambda: settings('lights'), commands):
    began = time.time()
    try:
        step()
    except Exception:
        report['error'] = traceback.format_exc()
    report.setdefault('seconds', []).append(round(time.time() - began, 1))
    save()
