# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What Modo's hide commands take out of a render, in Modo's own picture and in the kit's reading of the scene.

check_hidden_items.py [--sequences 30] [--seed 1] [--kit kit/MoonRayForModo] [--adapter MoonRayGeometry.lx] [--profile gui-profile]

Random steps in modo_cl.exe, each as a user's key gives it (from the root, not within a script): items or polygons selected, hidden,
soloed, shown, deleted, and any of it taken back and done again. After each sequence Modo renders its picture of the scene (a row of
squares, two of them lit by a lamp each), and the kit reads the scene as modeled: both must lack the same. Ends with 1 where they do not,
the steps of each such sequence told. The kit is copied into the test profile, which a GUI probe must have made once."""
import argparse
import json
import math
import os
import pathlib
import random
import shutil
import subprocess
import sys

CELL = 8
NAMES = ['A', 'B', 'C', 'copy 3', 'copy 4', 'lamp 5', 'lamp 6', 'D', 'E', 'F 1', 'F 2', 'G 1', 'G 2']
ITEMS = ['A', 'B', 'C', 'copy 3', 'copy 4', 'lamp 5', 'lamp 6', 'D', 'E', 'F', 'G', 'locator', 'Group']
# Steps taken back past the sequence's own would undo the scene itself: these many of no matter go first.
SPARE = 12


def steps(chance):
    """One sequence: commands, and calls of this module's functions as ':...'."""
    made, commands = [], 0
    while commands < 7:
        kind = chance.random()
        if kind < .34:
            made.append(':take(%s)' % ', '.join(repr(name) for name in chance.sample(ITEMS, chance.choice((0, 1, 1, 2, 3)))))
        elif kind < .42:
            made.append(':polygons(%r%s)' % (chance.choice('FG'), chance.choice(('', ', 0', ', 1', ', 0, 1'))))
        elif kind < .8:
            commands += 1
            made.append('!' + chance.choice(('hide.sel', 'hide.sel', 'hide.sel', 'hide.unsel', 'hide.invert', 'unhide', 'item.unhide', 'item.unhide',
                                             'layer.hideUnselected', 'layer.hideUnselected', 'renderHide.sel', 'renderUnhide')))
        elif kind < .84:
            made += [':take(%r)' % chance.choice(('B', 'copy 3', 'D', 'lamp 6')), '!item.delete']
        elif commands:
            back = chance.choice((1, 1, 2, 3))
            made += ['!app.undo'] * back + ['!app.redo'] * chance.choice((0, 0, 1, back))
    return made


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--sequences', type=int, default=30)
    parser.add_argument('--seed', type=int, default=1)
    parser.add_argument('--kit', type=pathlib.Path, default=pathlib.Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo')
    parser.add_argument('--adapter', type=pathlib.Path)
    parser.add_argument('--root', type=pathlib.Path, default=pathlib.Path(__file__).resolve().parents[1])
    parser.add_argument('--profile', default='gui-profile')
    parser.add_argument('--steps', nargs='+', help='sequences of your own, the steps of each joined by |')
    args = parser.parse_args()
    profile = args.root / 'test-results' / args.profile
    config, out = profile / 'Configs', args.root / 'test-results/hidden-items'
    if not (config / 'MoonRayForModo').is_dir():
        raise SystemExit('Run a GUI probe once first: it sets the test profile up (%s).' % profile)
    shutil.copytree(args.kit, config / 'MoonRayForModo', dirs_exist_ok=True, ignore=shutil.ignore_patterns('__pycache__'))
    if args.adapter:
        shutil.copyfile(args.adapter, config / 'MoonRayForModo/bin/MoonRayGeometry.lx')
    out.mkdir(parents=True, exist_ok=True)
    (out / 'told.json').unlink(missing_ok=True)
    chance = random.Random(args.seed)
    sequences = [own.split('|') for own in args.steps] if args.steps else [steps(chance) for _ in range(args.sequences)]
    lines, calls = [], {}

    def call(code):
        if code not in calls:
            calls[code] = path = out / ('call_%d.py' % len(calls))
            path.write_text('# python\nimport sys\nif %r not in sys.path: sys.path.insert(0, %r)\nimport check_hidden_items as c\nc.guarded(%r)\n'
                            % (str(pathlib.Path(__file__).parent), str(pathlib.Path(__file__).parent), code), encoding='utf-8')
        lines.append('@{%s}' % calls[code])
    for number, sequence in enumerate(sequences):
        call('fresh()')
        lines.extend('!item.channel polyRender$irrRays %d item:{polyRender010}' % (65 + n) for n in range(SPARE))
        for step in sequence:
            call(step[1:]) if step.startswith(':') else lines.append(step)
        call('look(%d)' % number)
    done = subprocess.run([r'C:\Program Files\Modo16.1v9\modo\modo_cl.exe', '-path:user=' + str(profile), '-config:' + str(config)],
                          input=('\n'.join(lines + ['app.quit']) + '\n').encode('utf-8'), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          env=dict(os.environ, MOONRAY_MODO_PREFERENCES='TestPreview', HIDDEN_ITEMS_OUT=str(out)), timeout=600,
                          creationflags=subprocess.CREATE_NO_WINDOW)
    (out / 'said.txt').write_bytes(done.stdout)
    told = json.loads((out / 'told.json').read_text(encoding='utf-8')) if (out / 'told.json').is_file() else {'looks': [], 'errors': ['nothing told']}
    wrong = [look for look in told['looks'] if look['modo'] != look['kit']]
    for look in wrong:
        print('%s\n    Modo leaves out: %s\n    the kit:         %s' % (' '.join(sequences[look['number']]), ', '.join(look['modo']), ', '.join(look['kit'])))
    for error in told['errors'][:3]:
        print(error)
    print('%d sequences, %d alike, %d with something hidden at the end; modo_cl ended with %d' % (
        len(told['looks']), len(told['looks']) - len(wrong), sum(bool(look['modo']) for look in told['looks']), done.returncode))
    raise SystemExit(bool(wrong or told['errors'] or len(told['looks']) != len(sequences) or done.returncode))


# ---- What Modo runs ----

made, told = {}, {'looks': [], 'errors': []}


def guarded(code):
    import traceback
    try:
        exec(code, globals())
    except Exception:
        told['errors'].append(code + '\n' + traceback.format_exc())
        save()


def save():
    (pathlib.Path(os.environ['HIDDEN_ITEMS_OUT']) / 'told.json').write_text(json.dumps(told), encoding='utf-8')


def square(name, x, size=.8, more=0):
    import modo
    item = modo.Scene().addMesh(name)
    with item.geometry as geometry:
        for n in range(1 + more):
            geometry.polygons.new(vertices=[geometry.vertices.new((x + n + a * size, b * size, 0)) for a, b in ((-.5, -.5), (.5, -.5), (.5, .5), (-.5, .5))])
    return item


def fresh():
    """A row of squares, one a cell: A; B with C under it; two copies of A; two on the ground lit by a lamp each; D under a locator; E in
    a Group; F and G, two polygons each."""
    import lx
    import modo
    lx.eval('!scene.new')
    scene = modo.Scene()
    for item in list(scene.items('mesh')) + list(scene.items('light', superType=True)) + list(scene.items('environment')):
        scene.removeItems(item)
    camera, wide = scene.renderCamera, len(NAMES)
    place = modo.LocatorSuperType(camera._item)
    place.position.set((wide / 2 - .5, 0, wide * .05 / .024))
    place.rotation.set((0, 0, 0))
    for name, value in (('focalLen', .05), ('apertureX', .024), ('apertureY', .024 / wide), ('offsetX', 0.0), ('offsetY', 0.0)):
        camera.channel(name).set(value)
    for name, value in (('resX', wide * CELL), ('resY', CELL), ('first', 1), ('last', 1)):
        scene.renderItem.channel(name).set(value)
    scene.items('advancedMaterial')[0].channel('radiance').set(0.02)
    made.clear()
    made.update(A=square('A', 0), B=square('B', 1), C=square('C', 2))
    made['C'].setParent(made['B'])
    for n in (3, 4):
        copy = modo.LocatorSuperType(scene.duplicateItem(made['A'], instance=True)._item)
        copy.name = 'copy %d' % n
        copy.position.set((n, 0, 0))
        made[copy.name] = copy
    square('ground', 5.5, 2)
    for n in (5, 6):
        lamp = made['lamp %d' % n] = modo.LocatorSuperType(scene.addItem('spotLight', name='lamp %d' % n)._item)
        lamp.position.set((n, 0, 3))
        lamp.channel('cone').set(math.radians(9))
        lamp.channel('edge').set(0.0)
    made['locator'] = scene.addItem('locator', name='locator')
    made['D'], made['E'] = square('D', 7), square('E', 8)
    made['D'].setParent(made['locator'])
    before = {held.id for held in scene.items('group')}
    lx.eval('!select.drop item')
    lx.eval('!group.create {Group} std empty')
    made['Group'] = next(held for held in scene.items('group') if held.id not in before)
    made['Group'].itemGraph('itemGroups') >> made['E'].itemGraph('itemGroups')
    made['F'], made['G'] = square('F', 9, more=1), square('G', 11, more=1)
    take()


def take(*names):
    """Those items selected, in item mode."""
    import lx
    import modo
    there = {item.id for item in modo.Scene().items('locator', superType=True)} | {item.id for item in modo.Scene().items('group')}
    lx.eval('!select.typeFrom item;pivot;center;edge;polygon;vertex;ptag true')
    lx.eval('!select.drop item')
    for name in names:
        if made[name].id in there:
            lx.eval('!select.item {%s} add' % made[name].id)


def polygons(name, *which):
    """Polygons of a mesh selected, in polygon mode."""
    import lx
    take(name)
    lx.eval('!select.typeFrom polygon;vertex;edge;item;pivot;center;ptag true')
    lx.eval('!select.drop polygon')
    layer = lx.eval('!query layerservice layer.index ? main')
    for n in which:
        lx.eval('!select.element %s polygon add %d' % (layer, n))


def look(number):
    """What Modo's own picture lacks now, and what the kit's reading of the scene does."""
    import lx
    import modo
    out = pathlib.Path(os.environ['HIDDEN_ITEMS_OUT'])
    kit = read()
    for old in out.glob('one.*'):
        old.unlink()
    lx.eval('!render.animation {%s} openexr' % (out / 'one'))
    found = next(out.glob('one.Final Color*'))
    picture, held, lit = lx.object.Image(lx.service.Image().Load(str(found))), lx.object.storage('f', 4), []
    for n, name in enumerate(NAMES):
        picture.GetPixel(n * CELL + CELL // 2, CELL // 2, lx.symbol.iIMP_RGBAFP, held)
        lit.append(max(held.get()[:3]) > (.1 if 'lamp' in name else .005))
    del picture
    found.unlink()
    left_out = [name for name, there in zip(NAMES, lit) if not there]
    ground = next((item for item in modo.Scene().items('mesh') if item.name == 'ground'), None)
    from moonray_modo.changes import gone
    if ground is None or gone(ground):      # (nothing there for the lamps to light)
        kit = sorted(set(kit) | {'lamp 5', 'lamp 6'}, key=NAMES.index)
    told['looks'].append({'number': number, 'modo': left_out, 'kit': kit})
    save()


def read():
    from moonray_modo import face_tags, host
    result, there = host.snapshot(evaluated_geometry=False), set()
    for mesh in result['meshes']:
        out = face_tags.gone(mesh)
        if mesh['name'] in 'FG':
            there.update('%s %d' % (mesh['name'], n + 1) for n in range(len(mesh['faces'])) if not (out and out[n]))
        elif 'instances' in mesh:
            there.update(name for name in ('A', 'copy 3', 'copy 4') if made[name].id in mesh['instance_ids'])
        else:
            there.add(mesh['name'])
    there.update(light['name'] for light in result['lights'])
    return [name for name in NAMES if name not in there]


if __name__ == '__main__':
    main()
