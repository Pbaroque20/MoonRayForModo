# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line check: a scene that lights, meshes and instances are added to and taken from, read for that alone (incremental.grown), against
the same scene read whole. After each step both readings must be the same, as modeled and as Modo evaluates it. MOONRAY_PROBE_SCENES: the
scenes, one after another with ;, none of them saved (without it, a small one made here). MOONRAY_PROBE_OUT: where items_added.json goes."""
import hashlib
import json
import os
import pathlib
import struct
import sys
import time
import traceback
import zlib

import lx
import modo

OUT = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or 'test-results/cl-export/prep')
OUT.mkdir(parents=True, exist_ok=True)
result = {'scenes': [], 'errors': []}
held = {}
# What a reading says of itself and not of the scene.
OF_THE_READING = ('_full_capture', '_evaluated_data', '_materials_read', '_notices_again', '_captured', '_left_out')


def save():
    (OUT / 'items_added.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def chosen():
    return modo.Scene().selected[-1]


def largest():
    # (Of the scene as it was opened; not the very largest of a heavy one, read anew at every step.)
    meshes = sorted((len(m.geometry.polygons), m.id) for m in modo.Scene().items('mesh', superType=False) if m.id in held['first'])
    return ([identity for count, identity in meshes if 0 < count < 200000] or [identity for count, identity in meshes])[-1]


def moved(identity, x, y, z):
    lx.eval('select.item {%s} set' % identity)
    for axis, value in zip('XYZ', (x, y, z)):
        lx.eval('transform.channel pos.%s %r' % (axis, value))


def light():
    lx.eval('item.create areaLight')
    held['light'] = chosen().id
    moved(held['light'], 1.0, 2.0, 0.5)


def lamp(kind):
    lx.eval('item.create %s' % kind)
    held[kind] = chosen().id


def brighter(kind):
    item = modo.Scene().item(held[kind])
    names = {channel.name for channel in item.channels()}
    name = next(name for name in ('radiance', 'intensity', 'samples') if name in names)
    lx.eval('item.channel {%s$%s} %r item:{%s}' % (item.type, name, 2 * item.channel(name).get() + 1, item.id))


def cube(name='cube'):
    lx.eval('item.create mesh')
    held[name] = chosen().id
    lx.eval('tool.set prim.cube on')
    for side in 'XYZ':
        lx.eval('tool.attr prim.cube size%s 0.4' % side)
    lx.eval('tool.doApply')
    lx.eval('tool.set prim.cube off')
    moved(held[name], 0.5, 1.0, 0.25)


def again(source, name, instance):
    lx.eval('select.item {%s} set' % source)
    lx.eval('item.duplicate %s locator false true' % ('true' if instance else 'false'))
    held[name] = chosen().id
    moved(held[name], 0.4, 0.2, -0.3)


def gone(name):
    lx.eval('select.item {%s} set' % held[name])
    lx.eval('item.delete')


def coloured():
    # A new mesh in a material that nothing wore: made on it, taken off the scene's others by a tag of its own.
    lx.eval('select.item {%s} set' % held['cube'])
    lx.eval('select.typeFrom polygon;item true')
    lx.eval('select.all')
    lx.eval('poly.setMaterial {Added material} {0.8 0.2 0.1} 0.8 0.04 true false')
    lx.eval('select.typeFrom item;polygon true')


def shaded(kind, tag='Added material', name=None):
    # A texture put on the added material, as the Shader Tree's Add Layer does with the material selected.
    before = {item.id for item in modo.Scene().iterItems()}
    lx.eval('select.item {%s} set' % next(item.id for item in modo.Scene().items('mask') if item.channel('ptag').get() == tag))
    lx.eval('shader.create %s' % kind)
    held[name or kind] = next(item.id for item in modo.Scene().items(kind) if item.id not in before)


def worn(identity):
    # A material of the scene's own on this mesh, one with a group in the Shader Tree; the added one where it has none.
    grouped = {item.channel('ptag').get() for item in modo.Scene().items('mask')}
    return next((polygon.materialTag for polygon in modo.Scene().item(identity).geometry.polygons if polygon.materialTag in grouped), 'Added material')


def pictured():
    # A small image file of its own, on it.
    path = OUT / 'four.png'
    rows = b''.join(b'\0' + bytes(value for x in range(4) for value in (60 * x, 60 * y, 90)) for y in range(4))
    part = lambda name, data: struct.pack('>I', len(data)) + name + data + struct.pack('>I', zlib.crc32(name + data))
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + part(b'IHDR', struct.pack('>IIBBBBB', 4, 4, 8, 2, 0, 0, 0)) + part(b'IDAT', zlib.compress(rows)) + part(b'IEND', b''))
    lx.eval('clip.addStill {%s}' % str(path).replace('\\', '/'))
    # (By way of another layer: made as an image at once, it asks for a file in a window, which ends modo_cl.)
    shaded('constant')
    before = {item.id for item in modo.Scene().items('imageMap')}
    lx.eval('item.setType imageMap textureLayer')
    lx.eval('texture.setIMap {four}')
    held['imageMap'] = next(item.id for item in modo.Scene().items('imageMap') if item.id not in before)


def fogged():
    # One of MoonRay's own items, *dwFogVolume.
    lx.eval('item.create moonray.FogVolume')
    held['fog'] = chosen().id


def thinner():
    # A value of its own, whichever of its numbers comes first.
    item = modo.Scene().item(held['fog'])
    for channel in item.channels():
        if channel.name.startswith('modo_') or channel.isAnimated or not isinstance(channel.get(), float) or channel.get() <= 0:
            continue
        lx.eval('item.channel {%s$%s} %r item:{%s}' % (item.type, channel.name, 0.75 * channel.get(), item.id))
        return


def arranged(name, place, under=None):
    # A layer put elsewhere in the Shader Tree, as its being pulled there does.
    into = modo.Scene().item(under or held[name]) if under else modo.Scene().item(held[name]).parent
    lx.eval('texture.parent {%s} %d item:{%s}' % (into.id, place, held[name]))


def valued(name, channel, value):
    item = modo.Scene().item(held[name])
    lx.eval('item.channel {%s$%s} %s item:{%s}' % (item.type, channel, value, item.id))


def own_material():
    held['material'] = next(item.id for item in modo.Scene().items('advancedMaterial') if item.parent and item.parent.type == 'mask'
                            and item.parent.channel('ptag').get() == 'Added material')
    held['mask'] = modo.Scene().item(held['material']).parent.id


def laid(name, channel, value):
    # How a texture is laid on: its locator's.
    locator = next(item for item in modo.Scene().item(held[name]).itemGraph('shadeLoc').forward() if item.type == 'txtrLocator')
    lx.eval('item.channel txtrLocator$%s %s item:{%s}' % (channel, value, locator.id))


def unshaded(name):
    lx.eval('select.item {%s} set' % held[name])
    lx.eval('texture.delete')


def group_gone():
    held['mask'] = next(item.id for item in modo.Scene().items('mask') if item.channel('ptag').get() == 'Added material')
    unshaded('mask')


def shown(name, how):
    lx.eval('item.channel locator$visible %s item:{%s}' % (how, held[name]))


def edited(name='cube'):
    lx.eval('select.item {%s} set' % held[name])
    lx.eval('select.typeFrom vertex;item true')
    lx.eval('select.all')
    lx.eval('tool.set xfrm.move on')
    lx.eval('tool.setAttr xfrm.move X 0.05')
    lx.eval('tool.doApply')
    lx.eval('tool.set xfrm.move off')
    lx.eval('select.typeFrom item;vertex true')


STEPS = [('a light', light), ('a cube', cube), ('a copy', lambda: again(largest(), 'copy', False)), ('an instance', lambda: again(largest(), 'instance', True)),
         ('an instance of the cube', lambda: again(held['cube'], 'second', True)), ('a light and a cube', lambda: (light(), cube('other'))),
         ('an instance and a move', lambda: (again(largest(), 'third', True), moved(held['cube'], 0.1, 0.2, 0.3))), ('the cube coloured', coloured),
         ('a noise on it', lambda: shaded('noise')), ('an image on it', pictured), ('the noise under the image', lambda: arranged('noise', 1)), ('and back', lambda: arranged('noise', 3)),
         ('the image projected', lambda: laid('imageMap', 'projType', 'planar')), ('the noise as a bump', lambda: valued('noise', 'effect', 'bump')),
         ('smoothed otherwise', lambda: (own_material(), valued('material', 'smAngle', '10.0'))), ('its material off', lambda: valued('material', 'enable', 'false')),
         ('and on', lambda: valued('material', 'enable', 'true')), ('its group fainter', lambda: valued('mask', 'opacity', '0.5')),
         ('its group off', lambda: valued('mask', 'enable', 'false')), ('its group on', lambda: valued('mask', 'enable', 'true')),
         ('the cube edited', edited), ('the largest edited', lambda: (held.update(largest=largest()), edited('largest'))),
         # Edits of several kinds at once, as they gather with RT off and as a script makes them (incremental.together).
         ('moved and coloured at once', lambda: (moved(held['cube'], 0.2, 0.3, 0.1), valued('material', 'diffCol.R', '0.4'))),
         ('the largest moved, the cube edited, its colour another', lambda: (moved(largest(), 0.03, 0.02, 0.01), edited(), valued('material', 'diffCol.G', '0.7'))),
         # (The image is projected onto the cube and its instance from where each stands.)
         ('the cube moved', lambda: moved(held['cube'], 0.15, 0.1, 0.05)), ('its instance moved', lambda: moved(held['second'], 0.7, 0.2, 0.1)),
         ('its image laid otherwise, a move and a light', lambda: (laid('imageMap', 'projAxis', '0'), moved(held['cube'], 0.1, 0.1, 0.1), brighter('light'))),
         ('an instance, a move and a colour', lambda: (again(largest(), 'fourth', True), moved(held['cube'], 0.3, 0.1, 0.2), valued('material', 'diffCol.B', '0.2'))),
         # (It asks for places on the surface that the meshes were read without: those that wear it are read again, host.asked_of.)
         ('a noise on what the largest wears', lambda: shaded('noise', worn(largest()), 'worn')), ('that noise gone', lambda: unshaded('worn')), ('the noise gone', lambda: unshaded('noise')),
         ('its material gone', group_gone), ('the copy hidden', lambda: shown('copy', 'allOff')),
         ('the copy shown', lambda: shown('copy', 'on')),
         # (Its instances go and come with it.)
         ('the cube hidden', lambda: shown('cube', 'off')), ('the cube shown', lambda: shown('cube', 'default')),
         ('the largest hidden', lambda: (held.update(largest=largest()), shown('largest', 'off'))), ('the largest shown', lambda: shown('largest', 'default')), ('an instance gone', lambda: gone('instance')), ('the copy gone', lambda: gone('copy')), ('the light gone', lambda: gone('light')), ('a cylinder light', lambda: lamp('cylinderLight')),
         ('it brighter', lambda: brighter('cylinderLight')), ('a dome light', lambda: lamp('domeLight')), ('that brighter', lambda: brighter('domeLight')),
         ('the dome light gone', lambda: gone('domeLight')), ('a photometric light', lambda: lamp('photometryLight')),
         ('that one brighter', lambda: brighter('photometryLight')), ('a fog', fogged), ('the fog thinner', thinner), ('the fog gone', lambda: gone('fog')),
         ('the cube gone with its instance', lambda: gone('cube'))]


def canon(scene):
    from moonray_modo.scene_digest import brief
    # A stack's material is numbered as the reading came to it: named here by what is in it.
    named = {tag: 'stack ' + hashlib.md5(json.dumps(brief(material), sort_keys=True, default=str).encode('utf-8')).hexdigest()
             for tag, material in scene['materials'].items() if tag.startswith('evaluated_material_')}
    text = json.dumps(brief({key: value for key, value in scene.items() if key not in OF_THE_READING}), default=str)
    for tag in sorted(named, key=len, reverse=True):
        text = text.replace(tag, named[tag])
    made = {}
    for key, value in json.loads(text).items():
        if key in ('meshes', 'extra_geometry'):
            value = {mesh['identity']: mesh for mesh in value}
        elif key == 'warnings':
            value = sorted(set(value))
        made[key] = value
    return made


def apart(one, other, at='', found=None):
    """Where two scenes differ, the first few places."""
    found = [] if found is None else found
    if len(found) > 12 or one == other:
        return found
    if isinstance(one, dict) and isinstance(other, dict):
        for key in sorted(set(one) | set(other)):
            if key not in one or key not in other:
                found.append('%s/%s only %s' % (at, key, 'read whole' if key not in one else 'as added'))
            else:
                apart(one[key], other[key], '%s/%s' % (at, key), found)
    elif isinstance(one, list) and isinstance(other, list) and len(one) == len(other):
        for index, pair in enumerate(zip(one, other)):
            apart(pair[0], pair[1], '%s[%d]' % (at, index), found)
    else:
        found.append('%s: %.90s, read whole %.90s' % (at, one, other))
    return found


def read(evaluated, cache=None, reuse=False, items=None):
    from moonray_modo import host
    parts = reuse if isinstance(reuse, dict) else {}
    began = time.perf_counter()
    scene = host.snapshot(evaluated_geometry=evaluated, reuse_geometry=cache if reuse else None, refresh_materials=reuse == 'materials' or bool(parts),
                          dirty_meshes=parts.get('dirty_meshes'), shading_kept=bool(parts.get('shading_kept')), instances_of=parts.get('instances_of'),
                          edited=items if reuse == 'materials' else parts.get('layers'))
    if reuse == 'transforms' or parts.get('placements'):
        from moonray_modo.incremental import refresh_transforms
        refresh_transforms(modo.Scene(), scene, None, loose=())
    return scene, round(time.perf_counter() - began, 3)


def kept(scene):
    # As the panel keeps a reading for the next (_capture_read).
    from moonray_modo import incremental, shapes
    from moonray_modo.material_edit import copied
    cache = dict(scene, warnings=list(scene.get('warnings') or []), meshes=[dict(mesh) for mesh in scene['meshes']], materials=copied(scene['materials']),
                 native_materials=copied(scene.get('native_materials', {})), _shapes=shapes.note(modo.Scene(), None),
                 _shown_items=incremental.shown_items(modo.Scene()))
    if scene.get('_evaluated_data') is not None:
        cache['_item_transforms'], cache['_loose_items'] = incremental.standing(modo.Scene(), scene)
    return cache


def tried(path):
    from moonray_modo import changes, geometry_cache, incremental, material_edit
    said = {'scene': os.path.basename(path) if path else 'made here', 'steps': []}
    result['scenes'].append(said)
    if path:
        lx.eval('!scene.open {%s} normal' % path)
    else:
        lx.eval('scene.new')
        cube('first'), moved(held['first_cube'] if 'first_cube' in held else held['first'], 0.0, 0.0, 0.0)
        again(held['first'], 'beside', True)
    held['first'] = {mesh.id for mesh in modo.Scene().items('mesh', superType=False)}
    ways = [way for way in (False, True) if os.environ.get('MOONRAY_PROBE_WAY', '') in ('', 'evaluated' if way else 'modeled')]
    cache = {}
    for way in ways:
        scene, took = read(way)
        cache[way] = kept(scene)
        said['evaluated' if way else 'modeled'] = {'read whole': took, 'meshes': len(scene['meshes'])}
    save()
    # Which notices, of which items, have the scene read whole outright.
    outright, set_full = [], changes.Changes.full.fset

    def full_said(self, value):
        if value:
            frame = sys._getframe(1)
            of = [self._own(frame.f_locals[name]) for name in ('item', 'source', 'target') if frame.f_locals.get(name) is not None]
            outright.append('%s %s %s' % (frame.f_code.co_name, of, frame.f_locals.get('graph') or ''))
        set_full(self, value)
    changes.Changes.full = changes.Changes.full.setter(full_said)
    told = changes.Changes()
    told.consume()
    for name, step in STEPS:
        result['at'] = name
        save()
        outright.clear()
        step()
        # What was told that is of nothing new, where the scene is to be read whole.
        those = set(told.new) | set(told.gone)
        why = sorted(set(outright))[:3] + [sorted(doubt[0]) for doubt in told.doubts
                                                if not (doubt[0] <= those if doubt[2] else doubt[0] & those or doubt[1] and doubt[0] & told.places)][:4]
        full, items = told.consume(grown=True)
        new, away, seen, tree = dict(told.consumed_new), dict(told.consumed_gone), told.consumed_seen, set(told.consumed_tree)
        for way in ways:
            row = {'step': name, 'way': 'evaluated' if way else 'modeled', 'new': new, 'gone': away}
            said['steps'].append(row)
            reuse = False if full else (incremental.grown(modo.Scene(), items, cache[way], new, away, seen=seen, tree=tree) if new or away or seen or tree
                                        else incremental.together(modo.Scene(), items, cache[way]) if items else True)
            row['read'] = 'whole: %s' % (why if full else incremental.GROWN or 'classify') if reuse is False else str(reuse)
            whole, row['whole'] = read(way)
            if reuse is False:
                cache[way] = kept(whole)
                continue
            geometry_cache.LAST.clear()
            part, row['alone'] = read(way, cache[way], reuse, items)
            # How the surfaces of an evaluated reading were come by: worked out, or why Modo's render cache was asked.
            row['how'] = {key: str(value)[:160] for key, value in geometry_cache.LAST.items() if key in ('listed', 'read_directly', 'straight_error', 'refused')}
            row['full'] = bool(part.get('_full_capture'))
            row['again'] = [str(what)[:160] for what in material_edit.AGAIN]
            row['apart'] = apart(canon(part), canon(whole))
            cache[way] = kept(part)
        save()
    told.close()
    lx.eval('!scene.close')


try:
    for path in (os.environ.get('MOONRAY_PROBE_SCENES') or '').split(';'):
        held.clear()
        tried(path.strip())
except Exception:
    result['errors'].append(traceback.format_exc())
save()
