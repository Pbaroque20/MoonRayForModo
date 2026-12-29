# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: the kit's own list of a scene's surfaces (surface_list, the adapter's MR_surface_list) held against the one
Modo's render cache gives, field by field: the surfaces and their order, copies, tags, places, flags, layers and UV maps, and
the numbers each mesh was filled in with. For the scenes of PROBE_SCENES ('|' between them) and, with PROBE_MADE=1, for scenes
made here of what is awkward: masks for items, in one another, off, empty; copies, hidden ones, one linked again; folders;
which UV maps are listed; meshes without polygons; Modo's hide commands, for items and for polygons; one item of every kind Modo
has, beside a mesh, and what copies meshes, which the list is to leave to the cache; and edits, listed anew
from a reading before (PROBE_EDITS=1 for the opened scenes too). PROBE_ONLY='hidden polygons|kinds' makes those scenes alone.
PROBE_DISPLACED=1 reads as for MoonRay; PROBE_WRITTEN=1 writes the whole scene both ways as well and compares the text. PROBE_OUT/report.json says for each what differs, why no list was made, and the seconds."""
import json
import os
import pathlib
import re
import time
import traceback
import lx
import modo

out = pathlib.Path(os.environ['PROBE_OUT'])
out.mkdir(parents=True, exist_ok=True)
SHAPED = os.environ.get('PROBE_DISPLACED') == '1'
report = {}


def run(work, listing):
    """work() with the kit's own list, or with Modo's render cache: (what it made, seconds, how it was listed)."""
    from moonray_modo import geometry_cache
    os.environ['MOONRAY_MODO_SURFACE_LIST'] = '1' if listing else '0'
    geometry_cache.LAST.pop('listed', None)
    began = time.perf_counter()
    try:
        made = work()
        return made, round(time.perf_counter() - began, 3), geometry_cache.LAST.get('listed')
    finally:
        os.environ.pop('MOONRAY_MODO_SURFACE_LIST')


def rows(prototype):
    return [[getattr(one.get(name), 'digest', None) or str(one.get(name))[:200] for name in ('vertices', 'faces', 'normals')]
            + [getattr(uvs, 'digest', None) or str(uvs)[:200] for uvs in one.get('uv_sets') or ()] for one in prototype.get('segments') or ()]


def triangles_of(prototype):
    """Its triangles in no order, each corner's place, normal and UVs."""
    found = []
    for one in prototype.get('segments') or ():
        points, corners, normals = one['vertices'].data, one['faces'].data, one['normals'].data
        maps = [uvs.data for uvs in one['uv_sets']]
        for t in range(0, len(corners), 3):
            found.append(sorted(tuple(round(v, 4) for v in [*points[3 * corners[c]:3 * corners[c] + 3], *normals[3 * c:3 * c + 3]] +
                                      [n for uvs in maps for n in uvs[2 * c:2 * c + 2]]) for c in range(t, t + 3)))
    return sorted(found)


def same_numbers(mine, other):
    """Whether two prototypes hold the same; by their triangles where one was read straight and the other by Modo's render cache,
    which has them in another order."""
    one, two = rows(mine), rows(other)
    if one == two:
        return True
    straight = [any(str(digest).startswith('run') for segment in held for digest in segment) for held in (one, two)]
    return straight[0] != straight[1] and triangles_of(mine) == triangles_of(other)


def differences(ours, theirs):
    wrong, apart, digits = [], 0.0, 0
    if len(ours['surfaces']) != len(theirs['surfaces']):
        wrong.append('%d surfaces, not %d' % (len(ours['surfaces']), len(theirs['surfaces'])))
    for mine, other in zip(ours['surfaces'], theirs['surfaces']):
        for name in sorted((set(mine) | set(other)) - {'matrix', 'matrix_close', 'source_instanced'}):
            if mine.get(name) != other.get(name):
                wrong.append([other.get('source_item'), other.get('material'), name, str(mine.get(name))[:160], str(other.get(name))[:160]])
        off = max(abs(a - b) / max(1.0, abs(b)) for a, b in zip(mine['matrix'], other['matrix']))
        apart, digits = max(apart, off), digits + (mine['matrix'] == other['matrix'])
    if list(ours['prototypes']) != list(theirs['prototypes']):
        wrong.append('the numbers of the meshes')
    def asked(prototype):
        # What the kit takes of them: the UV maps, by name. (A Variation or Tension texture has Modo list one of its own beside.)
        return dict(prototype, features=[f.get('name') for f in prototype.get('features') or () if f.get('type') == 0x54585556])
    for key in ours['prototypes']:
        mine, other = asked(ours['prototypes'][key]), asked(theirs['prototypes'].get(key) or {})
        for name in sorted((set(mine) | set(other)) - {'segments'}):
            if mine.get(name) != other.get(name):
                wrong.append([other.get('item'), other.get('material'), name, str(mine.get(name))[:300], str(other.get(name))[:300]])
        if not same_numbers(mine, other):
            wrong.append([other.get('item'), other.get('material'), 'numbers', str(rows(mine))[:300], str(rows(other))[:300]])
    return {'surfaces': len(theirs['surfaces']), 'wrong': len(wrong), 'which': wrong[:6], 'places apart': apart, 'places to the digit': digits}


def compare(name, work, right=None):
    """work() with the kit's own list held against what Modo's render cache lists: of work(), or of right() where that is given."""
    try:
        ours, quick, listed = run(work, True)
        _, *slow = run(work, False)[:2] if right else (None,)
        theirs, whole, _ = run(right or work, False)
        report[name] = dict(differences(ours, theirs), listed=listed, seconds=[quick] + slow + [whole])
        return ours if listed is True else None
    except Exception:
        report[name] = traceback.format_exc()
    finally:
        (out / 'report.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')


def now():
    return lx.service.Selection().GetTime()


def record(name):
    """The open scene, read whole both ways (the meshes read once)."""
    from moonray_modo import evaluated, geometry_cache
    evaluated._load()
    geometry_cache.LAST.clear()
    read = geometry_cache.straight(None, now(), SHAPED)
    made = compare(name, lambda: evaluated.capture(now(), None, SHAPED, kept=False, read=read))
    if isinstance(report[name], dict):
        report[name].update(read=len(read), refused=geometry_cache.LAST.get('straight_refused'), others=geometry_cache.LAST.get('not_as_read'))
    return made


def again(name, before, only):
    """The items of only read again, the others kept from before; it is to be the scene as read whole now, listed by Modo."""
    from moonray_modo import evaluated, geometry_cache

    def part():
        read = geometry_cache.straight(set(only), now(), SHAPED) if only else {}
        return evaluated.capture(now(), None, SHAPED, only=set(only) or {evaluated.NO_ITEM}, before=before, kept=False, direct=False, read=read)

    def whole():
        return evaluated.capture(now(), None, SHAPED, kept=False, read=geometry_cache.straight(None, now(), SHAPED))
    if before is None:
        report[name] = 'nothing listed to go on from'
    else:
        compare(name, part, whole)


def written(name):
    """The scene's whole text and rows, as a render is given them, both ways; nothing kept on disk, nor taken from there."""
    from moonray_modo import geometry_cache, host, rdla, rdlb, scene_setup
    held = geometry_cache.load, geometry_cache.keep

    def work():
        geometry_cache._SESSION.clear()
        settings = scene_setup.values()
        scene = host.snapshot(evaluated_geometry=True)
        scene_setup.configure(scene, settings)
        with rdlb.collecting() as sink:
            text = rdla.scene_text(scene, 640, 360, 4, 0.0, (out / 'main.exr').as_posix())
        return text, sink.payload() if sink.objects else b''
    geometry_cache.load, geometry_cache.keep = lambda key: None, lambda *kept: None
    try:
        (ours, quick, listed), (theirs, slow, _) = run(work, True), run(work, False)
    finally:
        geometry_cache.load, geometry_cache.keep = held
    mine, other = ours[0].splitlines(), theirs[0].splitlines()
    number = re.compile(r'-?\d+(?:\.\d+)?(?:e[-+]?\d+)?')

    def rounded(a, b):
        """Whether two lines are one place, but for the last digits: Modo's render cache holds places in 4 bytes."""
        x, y = ([float(n) for n in number.findall(line)] for line in (a, b))
        return ('node_xform' in a or 'xform_list' in a) and number.sub('', a) == number.sub('', b) and all(abs(p - q) <= 1e-6 * max(1.0, abs(q)) for p, q in zip(x, y))
    pairs = [(a, b) for a, b in zip(mine, other) if a != b]
    others = [pair for pair in pairs if not rounded(*pair)]
    report[name] = {'listed': listed, 'text': len(mine) == len(other) and not others, 'places rounded': len(pairs) - len(others), 'rows': ours[1] == theirs[1],
                    'sizes': [len(ours[0]), len(ours[1])], 'seconds': [quick, slow], 'lines': [[a[:200], b[:200]] for a, b in others[:4]]}


# ---- Scenes made here ----
def cube(name, tags=('M1',), parts=None, picks=None, at=(0, 0, 0), maps=()):
    item = modo.Scene().addMesh(name)
    item.position.set(at)
    with item.geometry as geo:
        points = [geo.vertices.new((a, b, c)) for a in (0, 1) for b in (0, 1) for c in (0, 1)]
        for n, corners in enumerate(((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))):
            polygon = geo.polygons.new(vertices=[points[i] for i in corners], reversed=False)
            polygon.materialTag = tags[n % len(tags)]
            if parts and parts[n % len(parts)]:
                polygon.setTag(lx.symbol.i_POLYTAG_PART, parts[n % len(parts)])
            if picks and picks[n % len(picks)]:
                polygon.setTag(lx.symbol.i_POLYTAG_PICK, picks[n % len(picks)])
        for name in maps:
            geo.vmaps.addUVMap(name)
    return item


def mask(name, tag='', kind='Material', parent=None, items=(), fill=True, **channels):
    scene = modo.Scene()
    made = scene.addItem('mask', name=name)
    made.setParent(parent or scene.renderItem, index=1)
    made.channel('ptyp').set(kind)
    made.channel('ptag').set(tag)
    for item in items:
        made.itemGraph('shadeLoc') >> item.itemGraph('shadeLoc')
    for key, value in channels.items():
        made.channel(key).set(value)
    if fill:
        scene.addItem('advancedMaterial', name='in ' + name).setParent(made)
    return made


def fresh():
    lx.eval('!scene.new')
    scene = modo.Scene()
    for item in list(scene.items('mesh')):
        scene.removeItems(item)
    return scene


def copy(item, at=None, name=None):
    made = modo.LocatorSuperType(modo.Scene().duplicateItem(item, instance=True)._item)
    if at:
        made.position.set(at)
    if name:
        made.name = name
    return made


def picture(under, uv, projection='uv', kind='imageMap', **channels):
    layer = modo.Scene().addItem(kind, name='%s %s' % (projection, uv))
    layer.setParent(under)
    for locator in layer.itemGraph('shadeLoc').forward():
        if locator.type == 'txtrLocator':
            locator.channel('projType').set(projection)
            locator.channel('uvMap').set(uv)
    for key, value in channels.items():
        layer.channel(key).set(value)
    return layer


def masks():
    scene = fresh()
    a, b = cube('a'), cube('b', ('M1', 'M2'), at=(2, 0, 0))
    c, e = cube('c', ('M3',), ('P', None), ('S', None, 'T'), at=(4, 0, 0)), cube('e', ('M5', ''), at=(6, 0, 0))
    locator, group = scene.addItem('groupLocator', name='g'), scene.addItem('group', name='G')
    b.setParent(locator)
    group.itemGraph('itemGroups') >> c.itemGraph('itemGroups')
    mask('M1 off', 'M1', enable=0)
    one, two = mask('M1 holds', 'M1'), mask('M2 holds', 'M2')
    mask('M2 in M1', 'M2', parent=one), mask('plain in M1', parent=one), mask('for a in M2', items=[a], parent=two), mask('for b in M2', items=[b], parent=two)
    three = mask('for a', items=[a])
    mask('M1 in for a', 'M1', parent=three), mask('M2 in for a', 'M2', parent=three), mask('for a, M1', 'M1', items=[a])
    mask('for locator g', items=[locator]), mask('for group G', items=[group])
    mask('part P', 'P', 'Part'), mask('set S', 'S', 'Selection Set'), mask('set T', 'T', 'Selection Set'), mask('all', '(all)'), mask('M3 kindless', 'M3', '')
    mask('empty', fill=False), mask('M3 empty', 'M3', fill=False), mask('only for a, empty', items=[a], fill=False)
    mask('the empty one', parent=mask('holds an empty one', fill=False), fill=False)
    mask('unrendered', 'M1', render=0), mask('no such tag', 'nowhere'), mask('M1 in for g', 'M1', parent=mask('for g, holds M1', items=[locator]))
    record('made: masks')


def masks_for_several():
    scene = fresh()
    a, b, c = (cube(name, ('M9', 'M1'), at=(2 * n, 0, 0)) for n, name in enumerate('abc'))
    d = copy(c, (4, 2, 0), 'd of c')
    mask('M1', 'M1')
    record('made: a tag no mask names')
    two = mask('M9 for b and a', 'M9', items=[b, a])
    record('made: a mask for two meshes')
    two.channel('ptag').set('')
    mask('M9 inside', 'M9', parent=two)
    record('made: a mask in one for two meshes')
    two.channel('ptag').set('nowhere')
    mask('M9 for a copy', 'M9', items=[d])
    record('made: a mask for a copy')


def copies():
    scene = fresh()
    a, b, hidden = cube('a'), cube('b', ('M1', 'M2'), at=(2, 0, 0)), cube('hidden source', at=(4, 0, 0))
    mask('M1', 'M1'), mask('M2', 'M2')
    held = [copy(a, (0, 2 + 2 * n, 0), 'copy %d' % n) for n in range(4)]
    for item in (b, b, held[0], hidden):
        copy(item, (8, 0, 0))
    mask('for a', items=[a]), mask('for a, copies too', items=[a], instApply=1), mask('for a copy', items=[held[1]])
    record('made: copies')
    graph = lx.object.ItemGraph(lx.object.Scene(scene).GraphLookup('source'))
    graph.DeleteLink(lx.object.Item(held[1]._item), lx.object.Item(a._item)), graph.AddLink(lx.object.Item(held[1]._item), lx.object.Item(a._item))
    record('made: a copy linked again')
    held[2].channel('visible').set('off'), hidden.channel('visible').set('off')
    before = record('made: copies, some hidden')
    held[2].channel('visible').set('default')
    again('made: a copy shown again', before, ())


def places():
    scene = fresh()
    mask('M1', 'M1')
    parent = scene.addItem('locator', name='parent')
    parent.position.set((1, 2, 3)), parent.rotation.set((0.3, 0.2, 0.1)), parent.scale.set((1.5, 0.5, 2))
    a, b = cube('a', at=(1, 1, 1)), cube('b', at=(5, 0, 0))
    a.rotation.set((0.4, 0.5, 0.6)), a.scale.set((2, 1, -1)), a.setParent(parent)
    copy(a).setParent(None)
    for item, axis, value in ((a, 'X', 0.7), (b, 'Y', 0.3)):
        lx.eval('!select.item {%s} set' % item.id)
        lx.eval('!transform.add type:piv')
        for piece in modo.Scene().items('translation'):
            if piece.channel('pos.' + axis) is not None and piece in item.transforms and 'iv' in piece.name:
                piece.channel('pos.' + axis).set(value)
    b.position.x.set(0.0, 0.0, True), b.position.x.set(24.0, 1.0, True)
    record('made: places')
    scene.renderCamera.channel('motionBlur').set(1), scene.renderCamera.channel('blurLen').set(0.5)
    before = record('made: places, blurred')
    a.position.set((3, 3, 3))
    again('made: one moved', before, ())


def pictures(blurred):
    scene = fresh()
    scene.renderCamera.channel('motionBlur').set(int(blurred))
    cases = {'nothing': (), 'second': (('Two',),), 'second then first': (('Two',), ('One',)), 'first then second': (('One',), ('Two',)), 'unnamed': (('',),),
             'unnamed and second': (('',), ('Two',)), 'missing': (('Nine',),), 'missing and second': (('Nine',), ('Two',)), 'planar': (('Two', 'planar'),),
             'second off': (('Two', 'uv', 'imageMap', dict(enable=0)),), 'second unrendered': (('Two', 'uv', 'imageMap', dict(render=0)),),
             'transparent second': (('Two', 'uv', 'imageMap', dict(opacity=0.0)),), 'missing off': (('Nine', 'uv', 'imageMap', dict(enable=0)),),
             'noise by uv': (('Two', 'uv', 'noise'),), 'cellular by uv': (('Two', 'uv', 'cellular'),), 'gradient': (('Two', 'uv', 'gradient'),),
             'twice second': (('Two',), ('Two',)), 'weight': (('Two', 'uv', 'vmapTexture'),)}
    for n, (case, layers) in enumerate(cases.items()):
        cube(case, (case,), maps=('One', 'Two', 'Three'), at=(2.0 * n, 0, 0))
        under = mask(case, case)
        for given in layers:
            picture(under, *given[:3], **(given[3] if len(given) > 3 else {}))
    for case, how in (('off', dict(enable=0)), ('unrendered', dict(render=0)), ('transparent', dict(opacity=0.0))):
        cube('in a mask that is ' + case, (case,), maps=('One', 'Two', 'Three'), at=(0, 4, 0))
        picture(mask(case, case, **how), 'Two')
    record('made: UV maps, motion blur ' + ('on' if blurred else 'off'))


def folders():
    scene = fresh()
    cube('Gr\u00fcn', ('Gr\u00fcn', 'Gl\u00e4nzend "x"\\y'), maps=('One', 'Zwei \u00fc'))
    mask('gr\u00fcn', 'Gr\u00fcn'), mask('gl', 'Gl\u00e4nzend "x"\\y')
    held = scene.addItem('shaderFolder', name='folder')
    held.setParent(scene.renderItem, index=1)
    picture(mask('in a folder', 'Gr\u00fcn', parent=held), 'Zwei \u00fc')
    scene.addItem('advancedMaterial', name='loose in a folder').setParent(held)
    scene.addItem('shaderFolder', name='empty folder').setParent(scene.renderItem, index=1)
    record('made: folders and letters')


def bare():
    scene = fresh()
    mask('M1', 'M1')
    a, empty, points = cube('a'), scene.addMesh('empty'), scene.addMesh('points alone')
    with points.geometry as geo:
        for x in range(4):
            geo.vertices.new((x, 5, 0))
    copy(empty)
    record('made: meshes without polygons')
    line = scene.addMesh('curve')
    lx.eval('!select.item {%s} set' % line.id)
    lx.eval('!tool.set prim.curve on')
    lx.eval('!tool.attr prim.curve mode add')
    for n in range(4):
        lx.eval('!tool.attr prim.curve number %d' % (n + 1))
        for axis, value in (('ptX', n), ('ptY', n % 2), ('ptZ', 0)):
            lx.eval('!tool.attr prim.curve %s %g' % (axis, value))
    lx.eval('!tool.doApply')
    lx.eval('!tool.set prim.curve off')
    record('made: a curve too')


def hidden():
    from moonray_modo import changes
    scene = fresh()
    mask('M1', 'M1')
    a, b, c = cube('a'), cube('b', at=(2, 0, 0)), cube('c', at=(4, 0, 0))
    d = copy(a, (0, 2, 0), 'd of a')
    items, polygons = ('!select.typeFrom %s true' % kinds for kinds in ('item;pivot;center;edge;polygon;vertex;ptag', 'polygon;vertex;edge;item;pivot;center;ptag'))

    def step(name, *commands):
        for command in commands:
            lx.eval(command)
        record('made: ' + name)
        report['made: ' + name] = dict(report['made: ' + name], hiding=changes.hiding()) if isinstance(report['made: ' + name], dict) else report['made: ' + name]
    step('nothing hidden', items)
    step('one hidden, selected', '!select.item {%s} set' % b.id, '!hide.sel')
    step('shown by polygons, selected', polygons, '!unhide')
    step('one hidden, not selected', items, '!select.item {%s} set' % a.id)
    step('shown by polygons', polygons, '!unhide')
    step('shown by items', items, '!unhide')
    step('a copy hidden', '!select.item {%s} set' % d.id, '!hide.sel')
    step('shown again', '!unhide')
    step('render hidden', '!select.item {%s} set' % c.id, '!renderHide.sel')
    step('render shown again', '!renderUnhide')
    step('hidden by the item list', '!select.item {%s} set' % b.id, '!layer.hideUnselected')


def drawn(data):
    """Each surface's triangles, whatever their order: every corner's place, normal and UVs."""
    found = {}
    for surface in data['surfaces']:
        triangles = []
        for one in data['prototypes'][str(surface['source_id'])]['segments']:
            rows = [[tuple(round(float(n), 4) + 0.0 for n in row) for row in held] for held in [one['vertices'], one['normals'] or ()] + list(one.get('uv_sets') or ())]
            for n, face in enumerate(one['faces']):
                corners = [tuple([rows[0][int(i)]] + [held[n * 3 + k] if len(held) == 3 * len(one['faces']) else held[int(i)] for held in rows[1:] if held])
                           for k, i in enumerate(face)]
                triangles.append(min(tuple(corners[k:] + corners[:k]) for k in range(3)))
        name = modo.Scene().item(surface['source_item']).name
        found['%s, %s' % (name, surface.get('material'))] = sorted(triangles)
    return found


def hidden_polygons():
    """Polygons hidden, and render hidden (saved with a scene): what is read straight held against Modo's render cache alone."""
    from moonray_modo import evaluated, geometry_cache
    for kind in ('face', 'subpatch', 'psubdiv'):
        for command, back in (('hide.sel', 'unhide'), ('renderHide.sel', 'renderUnhide')):
            for chosen in ((1,), (0, 2, 4), (0, 1, 2, 3, 4, 5)):
                name = 'made: %s, polygons %s by %s' % (kind, ' '.join(map(str, chosen)), command)
                try:
                    fresh()
                    mask('M1', 'M1'), mask('M2', 'M2')
                    item = cube('a', ('M1', 'M2'), maps=('One',))
                    cube('b', ('M2',), at=(2, 0, 0))
                    lx.eval('!select.item {%s} set' % item.id)
                    if kind != 'face':
                        lx.eval('!poly.convert face %s true' % kind)
                    lx.eval('!select.typeFrom polygon;vertex;edge;item;pivot;center;ptag true')
                    told = {}
                    for step in ('before', 'hidden', 'back'):
                        if step == 'hidden':
                            for n in chosen:
                                item.geometry.polygons[n].select(n == chosen[0])
                        if step != 'before':
                            lx.eval('!' + (command if step == 'hidden' else back))
                        geometry_cache.LAST.clear()
                        read = geometry_cache.straight(None, now(), SHAPED)
                        ours = drawn(evaluated.capture(now(), None, SHAPED, kept=False, read=read))
                        listed = geometry_cache.LAST.get('listed')
                        theirs = drawn(evaluated.capture(now(), None, SHAPED, kept=False, read={}))
                        told[step] = {'read': sorted(modo.Scene().item(held).name for held in read), 'listed': listed, 'triangles': {k: len(v) for k, v in theirs.items()},
                                      'wrong': sorted(k for k in set(ours) | set(theirs) if ours.get(k) != theirs.get(k)),
                                      'refused': geometry_cache.LAST.get('straight_refused')}
                    report[name] = dict(told['hidden'], wrong=sum(len(held['wrong']) for held in told.values()), steps=told)
                except Exception:
                    report[name] = traceback.format_exc()
                (out / 'report.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')


def copiers():
    """A replicator over a mesh's points: its copies are the render cache's to list."""
    scene = fresh()
    one, over = cube('one'), cube('over', at=(4, 0, 0))
    made = scene.addItem('replicator', name='copies')
    lx.eval('select.item {%s} set' % made.id)
    lx.eval('replicator.source {%s}' % one.id)
    over.itemGraph('particle') >> made.itemGraph('particle')
    record('made: a replicator')


def kinds():
    """One item of each kind beside a mesh: left to the render cache, or it makes no surface. 'kinds' in the report: those listed,
    those left, those Modo cannot evaluate alone (guard.h), and any listed wrongly. Of the procedural textures and the channel modifiers, 150 kinds taken by their names, the
    first few (PROBE_ALL=1: every one, two minutes)."""
    from moonray_modo import evaluated, geometry_cache
    evaluated._load()
    service = lx.service.Scene()
    held = report['kinds'] = {'listed': [], 'left': {}, 'wrong': {}, 'not made': [], 'given up on': []}
    scene, met = None, {'val.': 0, 'cm': 0}
    for i in range(service.ItemTypeCount()):
        kind = service.ItemTypeName(service.ItemTypeByIndex(i))
        alike = next((start for start in met if kind.startswith(start)), None)
        if alike:
            met[alike] += 1
            if met[alike] > 5 and os.environ.get('PROBE_ALL') != '1':
                continue
        if kind in ('scene', 'render', 'polyRender', 'mesh', 'meshInst'):
            continue
        held['at'] = kind
        (out / 'report.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
        if scene is None:
            scene = fresh()
            cube('a')
            read = geometry_cache.straight(None, now(), SHAPED)
            stood = {item.id for item in scene.iterItems()}
        try:
            made = scene.addItem(kind)
        except Exception:
            held['not made'].append(kind)
            scene = None
            continue

        def work():
            return evaluated.capture(now(), None, SHAPED, kept=False, read=dict(read))
        try:
            ours, _, listed = run(work, True)
            if listed is not True:
                held['left'][kind] = listed
                continue
            found = differences(ours, run(work, False)[0])
            if found['wrong']:
                held['wrong'][kind] = found
            else:
                held['listed'].append(kind)
        except Exception as exc:
            # (Alone as it is here, Modo's render cache cannot be made over it, the kit's list on or off.)
            if 'Modo gave up' in str(exc) or 'have no file' in str(exc):
                held['given up on'].append(kind)
            else:
                held['wrong'][kind] = '%s: %s' % (type(exc).__name__, exc)
        finally:
            # The same scene for the next, where it is as it was again (its transforms go with an item: asked to remove one
            # of those once more, Modo ends).
            try:
                scene.removeItems(made)
                if {item.id for item in scene.iterItems()} != stood:
                    scene = None
            except Exception:
                scene = None
    held.pop('at')


def edits():
    scene = fresh()
    a, b, c = cube('a', ('M1', 'M2'), maps=('One',)), cube('b', ('M1', 'M2'), at=(2, 0, 0)), cube('c', at=(4, 0, 0))
    copy(b, (2, 2, 0))
    mask('M1', 'M1'), mask('M2', 'M2')
    before = record('made: before the edits')
    again('made: nothing edited', before, ())
    with b.geometry as geo:
        for polygon in list(geo.polygons)[:2]:
            polygon.materialTag = 'M3'
    again('made: polygons of a tag no mask names', before, (b.id,))
    masked = mask('M3', 'M3')
    again('made: a mask for it', before, (b.id,))
    again('made: a mask for it, its mesh not named', before, ())
    before = record('made: read whole after it')
    with a.geometry as geo:
        list(geo.polygons)[0].materialTag = 'M3'
    again('made: polygons given another material', before, (a.id,))
    new = cube('new', ('M2',), at=(6, 0, 0))
    again('made: a mesh more', before, (a.id, new.id))
    scene.removeItems(c)
    again('made: a mesh fewer', before, (a.id, new.id))
    modo.Scene().items('meshInst')[0].channel('visible').set('off')
    again('made: a copy no longer rendered', before, (a.id, new.id))
    before = record('made: read whole once more')
    b.channel('visible').set('allOff')
    again('made: a mesh no longer rendered', before, ())
    hidden = record('made: read whole without it')
    b.channel('visible').set('default')
    again('made: it rendered again', hidden, ())
    third = scene.item(masked.id)
    third.channel('ptag').set('M4')
    again('made: a mask for another tag', before, ())
    third.channel('ptag').set('M3')
    third.setParent(mask('for the new one', items=[new], fill=False))
    again('made: a mask put into another', before, ())
    d = copy(new, (6, 2, 0), 'd of new')
    before = record('made: a copy of the new one')
    lx.eval('!select.drop item')
    lx.eval('!group.create {no render} std empty')
    group = next(held for held in scene.items('group') if held.name == 'no render')
    group.itemGraph('itemGroups') >> new.itemGraph('itemGroups')
    group.channel('render').set('off')
    again('made: a mesh in a Group that is not rendered, its copy is', before, ())
    record('made: read whole with it')
    group.itemGraph('itemGroups') >> d.itemGraph('itemGroups')
    again('made: the copy in that Group too', before, ())


def asks():
    """With Motion Blur on a mesh has only the UV maps asked for: a texture made later that asks for another."""
    scene = fresh()
    scene.renderCamera.channel('motionBlur').set(1)
    a, b = cube('a', ('M1',), maps=('One', 'Two')), cube('b', ('M2',), maps=('One', 'Two'), at=(2, 0, 0))
    first, second = mask('M1', 'M1'), mask('M2', 'M2')
    picture(first, 'One'), picture(second, 'One')
    before = record('made: one UV map asked for')
    asked = picture(first, 'Two')
    again('made: another asked for', before, ())
    asked.channel('enable').set(0)
    again('made: that one off', before, ())


if os.environ.get('PROBE_MADE') == '1':
    for name, work in (('masks', masks), ('masks for several', masks_for_several), ('copies', copies), ('places', places), ('pictures', lambda: pictures(False)),
                       ('pictures, blurred', lambda: pictures(True)), ('folders', folders), ('bare', bare), ('hidden', hidden), ('hidden polygons', hidden_polygons), ('copiers', copiers), ('kinds', kinds), ('edits', edits),
                       ('asks', asks)):
        if name not in os.environ.get('PROBE_ONLY', name).split('|'):
            continue
        try:
            work()
        except Exception:
            report['failed: ' + name] = traceback.format_exc()
            (out / 'report.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
for path in filter(None, os.environ.get('PROBE_SCENES', '').split('|')):
    name = pathlib.Path(path).stem
    try:
        lx.eval('!scene.open {%s} normal' % path)
        whole = record(name)
        if os.environ.get('PROBE_EDITS') == '1':
            again(name + ', nothing edited', whole, ())
            worn = [held['item'] for held in (whole or {}).get('prototypes', {}).values()]
            again(name + ', one mesh read again', whole, worn[:1])
        if os.environ.get('PROBE_WRITTEN') == '1':
            written(name + ', written')
    except Exception:
        report[name] = traceback.format_exc()
    (out / 'report.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
