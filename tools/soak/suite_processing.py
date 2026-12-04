# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Soak suite: Modo's Processing textures and the like, each against Modo's own render (stage A, in a test Modo).

    $env:MOONRAY_SOAK_SUITE = 'processing'; python tools/launch_gui_probe.py probe_gui_soak.py --timeout 5400
    python tools/soak/judge.py test-results/soak/processing --moonray <runtime> --xpu2 <runtime-xpu2>

Every kind the plugin reads that works on what is beneath it or on the surface itself (procedurals.SURFACE_KINDS but the
Waveforms, which have their own curves against Modo's; Gradient; Constant): one cell for the layer itself (its Enable
keyed off then on), and one for each of its own channels (frame 1 Modo's default, frame 2 changed, as the wiring test
changes it). Nothing is chosen by hand: a channel a kind gains is a cell of its own.

Each cell is a ball on a tile in a self-lit material (no diffuse, no specular, Luminous Intensity 1, the texture on its
Luminous Color): what it shows is the texture alone, lit by nothing, so Modo's renderer and the plugin's engines show the
same numbers. A checker beneath gives a process something to work on; a Vertex Map texture reads a weight map made on
the cell's mesh. Modo renders every frame too (Grid.modo_render), and the judge holds each engine to Modo's picture as it
holds the others to MoonRay's (cells marked 'modo')."""
import math
import os
import pathlib
import sys
import traceback

sys.path.insert(0, str(pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\tools\soak')))
import grid  # noqa: E402
import lx  # noqa: E402
import modo  # noqa: E402
from PySide2 import QtGui  # noqa: E402

GLOW = {'diffAmt': 0.0, 'specAmt': 0.0, 'reflAmt': 0.0, 'tranAmt': 0.0, 'subsAmt': 0.0, 'coatAmt': 0.0, 'radiance': 1.0,
        'lumiCol.R': 1.0, 'lumiCol.G': 1.0, 'lumiCol.B': 1.0}
# Channels every texture layer has: the layer reader's, traced elsewhere.
COMMON = {'enable', 'opacity', 'blend', 'invert', 'effect', 'visible', 'render', 'select', 'lock', 'name', 'drawShape',
          'style', 'parent', 'layerHidden', 'layerOpacity'}
# Kinds whose look comes from what is beneath them.
OVER_CHECKER = {'val.Process_EasyGrad.RJJ', 'val.Process_RegionalHSV.RJJ', 'process'}
# Kinds drawn from random numbers of Modo's own.
RANDOM_KINDS = {'val.Process_RegionalHSV.RJJ'}


def kinds():
    from moonray_modo import procedurals
    return [k for k in procedurals.SURFACE_KINDS if not k.startswith('val.Waveforms_')] + ['gradient', 'constant']


def checker(out):
    image = QtGui.QImage(256, 256, QtGui.QImage.Format_RGB32)
    for y in range(256):
        for x in range(256):
            c = 200 if (x // 32 + y // 32) % 2 else 60
            r, g, b = c, c, c
            if x < 64 and y < 64:
                r, g, b = 220, 40, 40
            if 120 < y < 136:
                r, g, b = 40, 60, 220
            image.setPixelColor(x, y, QtGui.QColor(r, g, b))
    path = out / 'soak_checker.png'
    image.save(str(path))
    return path


def glow(cell):
    for k, v in GLOW.items():
        grid.set_channel(cell.material, k, v, cell.errors)


def layer_of(g, cell, kind):
    """A layer of this kind in the cell's own material group, on its Luminous Color; the layer item."""
    group = cell.material.parent
    lx.eval('item.create %s' % kind)
    layer = g.scene.selected[0]
    lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), layer.id))
    grid.set_channel(layer, 'effect', 'lumiColor', cell.errors)
    return layer


def beneath(g, cell, clip):
    """The checker beneath, by the cell's UVs, on its Luminous Color."""
    layer = layer_of(g, cell, 'imageMap')
    locator = next(i for i in layer.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator')
    locator.channel('projType').set('uv')
    grid.set_channel(locator, 'uvMap', 'Texture', cell.errors)
    lx.eval('select.item {%s} set' % layer.id)
    lx.eval('texture.setIMap {%s}' % clip.id)


def weight_map(cell, layer):
    """A weight map on the cell's mesh, its height (0 at the tile, 1 at the ball's top), for a Vertex Map texture."""
    item = cell.items[0] if getattr(cell, 'items', None) else None
    if item is None:
        cell.errors.append('weight map: the cell has no mesh')
        return
    with item.geometry as geo:
        vmap = geo.vmaps.addMap(lx.symbol.i_VMAP_WEIGHT, 'Height')
        for v in geo.vertices:
            vmap[v.index] = (max(0.0, min(1.0, v.position[1] / 1.24)),)
    grid.set_channel(layer, 'vmap', 'Height', cell.errors)


# Channels that are not a setting of the look: the viewport's drawing, and what Modo works out as it renders (a
# Gradient's input value and its texture's own values, raw and as laid on).
NOT_SETTINGS = ('gldisp', 'ignSclGrp', 'inVal')
COMPUTED = ('raw', 'texture')
PLAIN = ('float', 'integer', 'boolean', 'string', 'distance', 'percent', 'angle', 'light', 'fpixel', 'color1', 'uvcoord',
         'axis', 'time', 'mass', 'speed', 'acceleration', 'force')


def settable(layer, name):
    """Whether a channel is a setting to change: a plain number, switch, choice or colour (a Gradient's curve, an
    envelope, ended Modo when read or keyed), not one Modo works out itself."""
    if name in NOT_SETTINGS or name.startswith(COMPUTED):
        return False
    try:
        storage = str(layer.channel(name).storageType or '')
    except Exception:  # noqa: BLE001
        return False
    return storage in PLAIN


# Channels of free text, not of choices: a name Modo reads (a Gradient's input, a Wireframe's edge map), tried as such.
# Set to 0, 1, 2... they read the numbers back as text, and the cell keyed '' to '63' (round 48).
TEXT_TRIES = {'param': 'incidenceAngle', 'edgeMap': 'soak_edges'}


def other_value(layer, channel):
    """A value unlike the channel's, as the wiring test changes it: a switch turned over, a whole number one more, a
    share up to 1 halved, any other number doubled (0: 0.5); a choice among words the last other one Modo offers; a
    channel of free text the name TEXT_TRIES gives it."""
    held = layer.channel(channel)
    before = held.get()
    if isinstance(before, str) and channel in TEXT_TRIES:
        return TEXT_TRIES[channel]
    if isinstance(before, bool):
        return not before
    if isinstance(before, int):
        return 1 - before if before in (0, 1) else before + 1
    if isinstance(before, float):
        return before / 2 if 0 < before <= 1 else (before * 2 if before else 0.5)
    if isinstance(before, str):
        names = []
        try:
            for number in range(64):
                try:
                    held.set(number)
                except Exception:  # noqa: BLE001
                    break
                name = str(held.get())
                if name in names:
                    break
                names.append(name)
        finally:
            try:
                held.set(before)
            except Exception:  # noqa: BLE001
                pass
        if names and all(n == str(i) for i, n in enumerate(names)):
            return None   # free text that TEXT_TRIES does not name: no choice to try
        others = [n for n in names if n != before]
        return others[-1] if others else None
    return None


def made(g, kind, clip, name, channel=None):
    """A cell for this kind: the layer keyed off and on (channel None), or one of its channels keyed from Modo's default
    to another value."""
    # The floor in 24 x 24 quads: Occlusion, Curvature and Tension are worked out at the mesh's points (a single quad left
    # them nothing to show). A Constant starts black, as Modo's does.
    # RegionalHSV gives each region a colour at random from Modo's own random numbers, which the plugin cannot draw
    # the same (its engines share theirs): its pictures are held to MoonRay's, not Modo's; whether a change shows is
    # still held to Modo's (Modo's render, 2026-12-02).
    meta = {'kind': kind, 'channel': channel, 'modo': True, 'random': kind in RANDOM_KINDS}
    if kind == 'constant':
        meta['may_go_black'] = True
    c = g.cell(name, frames=(1, 2), check='toggle', group=kind, meta=meta, divisions=24)
    if c.material is None:
        return None, None
    glow(c)
    try:
        if kind in OVER_CHECKER:
            beneath(g, c, clip)
        layer = layer_of(g, c, kind)
        if kind == 'vmapTexture':
            weight_map(c, layer)
        if channel is None:
            grid.key_channel(g, layer, 'enable', {1: False, 2: True}, c.errors)
        else:
            before = layer.channel(channel).get()
            after = other_value(layer, channel)
            if after is None:
                c.errors.append('%s: no other value to try (%r)' % (channel, before))
            elif channel in TEXT_TRIES and isinstance(before, str):
                # Free text takes no keys: a second layer of the kind with the name tried, shown on frame 2 alone, the
                # first (Modo's default) on frame 1 alone.
                c.meta['default'], c.meta['tried'] = before, after
                second = layer_of(g, c, kind)
                second.channel(channel).set(after)
                grid.key_channel(g, layer, 'enable', {1: True, 2: False}, c.errors)
                grid.key_channel(g, second, 'enable', {1: False, 2: True}, c.errors)
            else:
                c.meta['default'], c.meta['tried'] = before, after
                if not grid.key_channel(g, layer, channel, {1: before, 2: after}, c.errors):
                    # A text or choice channel keyed as text where Modo takes it; else set on frame 2 alone.
                    c.meta['unkeyed'] = True
        return c, layer
    except Exception:
        c.errors.append(traceback.format_exc(limit=3))
        return c, None


def build(g):
    lx.eval('clip.addStill {%s}' % checker(g.out))
    clip = g.scene.items('videoStill')[-1]
    for kind in kinds():
        # Where it has got to, saved as it goes: a Modo that stops partway leaves the kind it stopped on.
        g.report['building'] = kind
        g.save()
        try:
            cell, layer = made(g, kind, clip, '%s_layer' % kind.replace('.', '_'))
            if layer is None:
                continue
            listed = [n for n in layer.channelNames if n not in COMMON and not n.startswith(('pos', 'rot', 'scl'))]
            own = [n for n in listed if settable(layer, n)]

            def storage(n):
                try:
                    return str(layer.channel(n).storageType)
                except Exception:  # noqa: BLE001
                    return '?'
            g.report.setdefault('skipped', {})[kind] = {n: storage(n) for n in listed if n not in own}
            g.report.setdefault('channels', {})[kind] = own
            for name in own:
                g.report['building'] = '%s %s' % (kind, name)
                g.save()
                made(g, kind, clip, '%s__%s' % (kind.replace('.', '_'), name), name)
        except Exception:
            g.report['errors'].append('%s: %s' % (kind, traceback.format_exc(limit=3)))


g = grid.Grid('processing', columns=12)
try:
    build(g)
    g.capture('form')
    g.modo_render()
except Exception:
    g.report['errors'].append(traceback.format_exc())
g.finish()
