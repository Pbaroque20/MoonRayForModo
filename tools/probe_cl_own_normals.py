# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: Modo's normals as the kit works them out itself (native-modo/smoothing.h) against Modo's own, corner by corner.
Every mesh is read twice in one Modo: first with the kit's normals, for which Modo is asked nothing, then with Modo's
(MOONRAY_MODO_OWN_NORMALS=0).

PROBE_SCENES (|): scene files. Without it, meshes made to break the rule, sixty to a scene: hills and folds of three, four and
five corners a polygon, some turned over, without an area, three to an edge or hidden, with material, part and selection set tags,
and a random Shader Tree of masks in masks and several materials to a mask. PROBE_SEEDS (|) numbers them; PROBE_TREES (|) is what
is odd in the tree: plain; angles (no two materials alike); off, maskoff (materials, masks switched off); faint, maskfaint (their
opacity); inverted (masks); other (materials that smooth in ways left to Modo).

Each made-up scene is read a third time by a wrong rule. How many corners that one misses says whether the scene could have shown
a fault at all: over a few seeds it has to miss some.

Writes own-normals.json to test-results/own-normals (or PROBE_OUT), and a line for each scene to own-normals.txt: 'same', or how
many corners differ and on which meshes."""
import json
import math
import os
import pathlib
import random
import time
import traceback

import lx
import modo

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\own-normals'))
out.mkdir(parents=True, exist_ok=True)
NEAR = 3e-6             # a hair more than single precision tells apart
MOST = 4000000          # corners looked at one by one; of a scene of more, some
HIDDEN = 0x48494445     # the tag of a polygon hidden from renders
report, lines = {}, []


def rows(layer):
    """A Shader Tree layer and the masks it is in."""
    while layer is not None and (layer.type == 'mask' or 'aterial' in layer.type):
        yield layer
        layer = layer.parent


def held(layer, name, other):
    channel = layer.channel(name)
    return other if channel is None else channel.get()


def shader_tree(scene, chance, kind):
    """Groups of materials in groups, most of them for a tag the meshes wear, and what kind names."""
    render = scene.renderItem

    def material(parent):
        made = scene.addItem('advancedMaterial')
        made.setParent(parent, index=chance.randint(0, 2))
        made.channel('smAngle').set(math.radians(chance.uniform(5, 90) if kind == 'angles' else chance.choice((10, 25, 40, 60, 89))))
        if kind == 'off' and chance.random() < 0.4:
            made.channel('enable').set(False)
        if kind == 'faint' and chance.random() < 0.5:
            made.channel('opacity').set(chance.choice((0.0, 0.3, 0.7)))
        if kind == 'other' and chance.random() < 0.3:
            name, value = chance.choice((('smooth', 0.0), ('smooth', 0.5), ('normalMethod', 'newell'), ('smoothWeight', 1), ('smoothCrease', 2)))
            made.channel(name).set(value)

    def group(parent, deep):
        made = scene.addItem('mask')
        made.setParent(parent, index=chance.randint(1, max(1, len(list(parent.children())))) if parent == render else chance.randint(0, 2))
        said, tag = chance.choice((('Material', 'Red'), ('Material', 'Blue'), ('Material', 'Unnamed'), ('Material', 'Unnamed two'),
                                   ('Material', 'Default'), ('Part', 'Half'), ('Selection Set', 'Chosen'))
                                  + ((('Material', ''),) if chance.random() < 0.2 else ()))
        made.channel('ptyp').set(said)
        made.channel('ptag').set(tag)
        if kind == 'maskoff' and chance.random() < 0.4:
            made.channel('enable').set(False)
        if kind == 'maskfaint' and chance.random() < 0.5:
            made.channel('opacity').set(chance.choice((0.0, 0.3, 0.7)))
        if kind == 'inverted' and chance.random() < 0.4:
            made.channel('invert').set(True)
        for _ in range(chance.randint(0, 2)):
            material(made)
        if deep and chance.random() < 0.6:
            group(made, deep - 1)

    for _ in range(chance.randint(6, 10)):
        group(render, 2)


def hills(scene, chance, name):
    """A mesh of polygons that bend from each other every which way."""
    size, high = chance.choice((4, 9, 17)), chance.choice((0.0, 0.1, 0.3, 0.7, 1.5))
    tags = chance.sample(['Red', 'Blue', 'Unnamed', 'Unnamed two', 'Default', 'red', None], chance.randint(1, 3))
    mixed = chance.random() < 0.5
    with scene.addMesh(name).geometry as geo:
        points = [[geo.vertices.new((x + chance.uniform(-.3, .3), chance.uniform(-high, high), z + chance.uniform(-.3, .3)))
                   for x in range(size + 1)] for z in range(size + 1)]

        def between(a, b, off=0.0):
            return geo.vertices.new([(p + q) / 2 + chance.uniform(-off, off) for p, q in zip(a.position, b.position)])

        def add(*corners):
            made = geo.polygons.new(vertices=corners[::-1] if chance.random() < 0.04 else corners)
            tag = chance.choice(tags) if mixed else tags[0]
            if tag is not None:
                made.materialTag = tag
            if chance.random() < 0.15:
                made.setTag(lx.symbol.i_POLYTAG_PART, chance.choice(('Half', 'Other')))
            if chance.random() < 0.15:
                made.setTag(lx.symbol.i_POLYTAG_PICK, chance.choice(('Chosen', 'Some;Chosen', 'Some')))
            if chance.random() < 0.05:
                made.setTag(HIDDEN, '.')

        cells = [(x, z) for x in range(size) for z in range(size)]
        if chance.random() < 0.5:
            chance.shuffle(cells)
        for x, z in cells:
            a, b, c, d = points[z][x], points[z][x + 1], points[z + 1][x + 1], points[z + 1][x]
            how = chance.random()
            if how < 0.04:
                continue                                        # a hole
            if how < 0.35:
                add(a, d, c), add(a, c, b)
            elif how < 0.45:
                add(a, between(a, d, 0.1), d, c, b)
            elif how < 0.48:
                add(a, d, c, b), add(a, d, geo.vertices.new((x + .5, 1.0, z + .5)))      # three polygons at an edge
            elif how < 0.50:
                add(a, d, c), add(a, c, between(a, c))          # one without an area
            else:
                add(a, d, c, b)


def read(names, now, own):
    from moonray_modo import geometry_cache, scene_meshes
    os.environ['MOONRAY_MODO_OWN_NORMALS'] = own
    began = time.perf_counter()
    found = scene_meshes.read(sorted(names), now)
    return found, round(time.perf_counter() - began, 2), geometry_cache.LAST.get('straight_refused')


def wrongly(names, now, kind):
    """The meshes read by a rule that takes what is odd in the tree the other way; the tree from the bottom up where nothing is."""
    from moonray_modo import layers, scene_meshes
    right, ordered = scene_meshes.smoothing, layers.ordered

    class AllOn:
        """Channels as they are, but for enable, which is on."""
        def __init__(self, channels):
            self.Double, self.channels = channels.Double, channels

        def Integer(self, raw, index):
            return 1 if index == raw.ChannelLookup('enable') else self.channels.Integer(raw, index)

    def odd(layer):
        return any(held(one, 'opacity', 1.0) != 1.0 or held(one, 'invert', False) for one in rows(layer))

    try:
        if kind in ('off', 'maskoff'):
            scene_meshes.smoothing = lambda scene, channels: right(scene, AllOn(channels))
        elif kind in ('faint', 'maskfaint', 'inverted'):
            layers.ordered = lambda render: [one for one in ordered(render) if one.type == 'mask' or not odd(one)]
        else:
            layers.ordered = lambda render: list(reversed(ordered(render)))
        return read(names, now, '1')[0]
    finally:
        scene_meshes.smoothing, layers.ordered = right, ordered


def missed(found, wanted, names):
    """How many corners of one reading are not as in the other, by mesh; '?' for a mesh whose triangles are not even the same."""
    off, corners = {}, sum(len(s.normals.data) // 3 for mesh in wanted.values() for s in mesh.surfaces.values())
    step = 3 * max(1, corners // MOST)
    for identity, theirs in wanted.items():
        ours = found.get(identity)
        if ours is None or sorted(ours.surfaces) != sorted(theirs.surfaces):
            off[names[identity]] = '?'
            continue
        for tags, surface in theirs.surfaces.items():
            one, other = ours.surfaces[tags], surface
            if one.points.data.tobytes() != other.points.data.tobytes() or one.faces.data.tobytes() != other.faces.data.tobytes():
                off[names[identity]] = '?'
                break
            a, b = one.normals.data, other.normals.data
            if a.tobytes() == b.tobytes():
                continue
            many = sum(max(abs(a[i + c] - b[i + c]) for c in range(3)) > NEAR for i in range(0, len(b), step))
            if many:
                off[names[identity]] = off.get(names[identity], 0) + many
    return off, corners


def looked_at(label, make, kind=None):
    from moonray_modo import scene_meshes
    said = report[label] = {}
    try:
        make()
        scene, now = modo.Scene(), float(lx.service.Selection().GetTime())
        names = {mesh.id: mesh.name for mesh in scene.items('mesh')}
        os.environ['MOONRAY_MODO_OWN_NORMALS'] = '1'
        said['lines'] = sorted(str(line) for line in scene_meshes.smoothing(scene, lx.object.Scene(scene).Channels(None, now)))
        ours, said['seconds'], said['refused'] = read(names, now, '1')
        theirs, said["Modo's seconds"], _ = read(names, now, '0')
        off, corners = missed(ours, theirs, names)
        said.update(meshes=len(theirs), corners=corners, off=off)
        known = [many for many in off.values() if many != '?']
        line = 'same' if not off else 'OTHER: %d corners on %d meshes, %d meshes otherwise: %s' % (sum(known), len(known), len(off) - len(known), sorted(off)[:4])
        if kind:
            against, _ = missed(wrongly(names, now, kind), theirs, names)
            said['a wrong rule misses'] = sum(many for many in against.values() if many != '?')
            line += ' (a wrong rule misses %d)' % said['a wrong rule misses']
        lines.append('%-46s %4d meshes %9d corners %7.2f s, Modo %7.2f s  %s' % (label, len(theirs), corners, said['seconds'], said["Modo's seconds"], line))
    except Exception:
        said['error'] = traceback.format_exc()
        lines.append('%-46s FAILED %s' % (label, said['error'].splitlines()[-1]))
    finally:
        os.environ.pop('MOONRAY_MODO_OWN_NORMALS', None)
        (out / 'own-normals.txt').write_text('\n'.join(lines) + '\n', encoding='utf-8')
        (out / 'own-normals.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
        try:
            lx.eval('!scene.close')
        except RuntimeError:
            pass


def made_up(seed, kind):
    lx.eval('!scene.new')
    scene, chance = modo.Scene(), random.Random('%s %s' % (seed, kind))
    shader_tree(scene, chance, kind)
    for n in range(60):
        hills(scene, chance, 'Made %d' % n)


given = [path for path in os.environ.get('PROBE_SCENES', '').split('|') if path]
for path in given:
    looked_at(pathlib.Path(path).stem, lambda: lx.eval('!scene.open {%s} normal' % path))
if not given:
    for kind in os.environ.get('PROBE_TREES', 'plain|angles|off|maskoff|faint|maskfaint|inverted|other').split('|'):
        for seed in os.environ.get('PROBE_SEEDS', '1|2').split('|'):
            looked_at('made up, %s %s' % (kind, seed), lambda: made_up(seed, kind), kind)
