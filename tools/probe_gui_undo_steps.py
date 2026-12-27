# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test: one Undo takes back one edit of a camera's lens, a light, a mesh or a material, whatever the kit's
own listeners do after it.

A new scene with a cube, a Modo camera, a MoonRay perspective camera that takes its lens from Modo (its two sides are
linked, camera_link), a dwVintageCamera and two MoonRay boxes. Each edit is made by the command Modo's own fields use;
the listeners get a second for what they do then; then app.undo is run until every channel looked at is as it was, and
app.redo until it is as after the edit. Two edits in a row are taken back and brought back one by one as well. What is two
steps by its making counts two: the other side of a linked lens written, a MoonRay box's scale put into its size. The last
cases have keys: a zoom whose focal length is edited on MoonRay's side and a box whose scale is animated must keep them, and
a deleted camera must be back after one undo. Writes report.json to MOONRAY_PROBE_OUT, or test-results/undo-steps: for each
edit the values and how many undos and redos it took, and in "wrong" what did not come out so, which must be empty."""
import json
import os
import pathlib
import traceback
import lx
import modo
from PySide2 import QtCore

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\undo-steps')
out.mkdir(parents=True, exist_ok=True)
result = {'edits': {}, 'wrong': [], 'errors': []}
held = {}
MOST = 5
WAIT = 700


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def later(ms, step, *arguments):
    def run():
        try:
            step(*arguments)
        except Exception:
            result['errors'].append(getattr(step, '__name__', 'step') + ': ' + traceback.format_exc()[-1500:])
            finish()
        save()
    QtCore.QTimer.singleShot(ms, run)


def setup():
    scene = modo.Scene()
    mesh = scene.addMesh('Box')
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('tool.set prim.cube on')
    lx.eval('tool.reset')
    lx.eval('tool.doApply')
    lx.eval('tool.set prim.cube off')
    modo.LocatorSuperType(mesh._item).scale.set((1, 1, 1))
    items = {'mesh': mesh.id, 'camera': scene.renderCamera.id, 'material': next(m.id for m in scene.items('advancedMaterial'))}
    for name, kind in (('perspective', 'PerspectiveCamera'), ('zoom', 'PerspectiveCamera'), ('vintage', 'VintageCamera'), ('box', 'BoxGeometry'),
                       ('pulsing', 'BoxGeometry'), ('gone', 'PerspectiveCamera')):
        lx.eval('moonray.entity.add ' + kind)
        items[name] = scene.selected[-1].id
        if kind == 'BoxGeometry':
            modo.LocatorSuperType(scene.selected[-1]._item).scale.set((1, 1, 1))
        elif kind == 'PerspectiveCamera':
            # Modo refuses the f-stop and the focus distance of a camera without depth of field.
            scene.item(items[name]).channel('dof').set(True)
    held['items'], held['scales'] = items, {name: modo.LocatorSuperType(scene.item(items[name])._item).scale.id for name in ('mesh', 'box', 'pulsing')}
    for item, channel, first, last in ((items['zoom'], 'focalLen', .05, .1), (held['scales']['pulsing'], 'scl.X', 1, 3)):
        lx.eval('select.item {%s} set' % items['zoom' if channel == 'focalLen' else 'pulsing'])
        lx.eval('select.channel {%s:%s} set' % (item, channel))
        for when, value in ((0, first), (1, last)):
            lx.eval('channel.key %g %g' % (when, value))
        lx.eval('select.drop channel')
    result['keys'] = {name: keys(name) for name in ('zoom', 'pulsing')}
    later(4000, start)


def keys(name):
    """What an animated channel holds at 0, 0.5 and 1 s: keys hidden under one value give the same three times."""
    item, channel = (held['items']['zoom'], 'focalLen') if name == 'zoom' else (held['scales']['pulsing'], 'scl.X')
    scene = modo.Scene()
    held_ = scene.item(item).channel(channel)
    return [round(lx.object.ChannelRead(scene.scene.Channels(None, when)).Double(held_.item, held_.index), 4) for when in (0.0, 0.5, 1.0)]


def values(watched):
    """What the channels looked at hold, each (item, channel)."""
    scene, found = modo.Scene(), []
    for item, channel in watched:
        value = scene.item(item).channel(channel).get()
        found.append(round(float(value), 5) if not isinstance(value, (tuple, list)) else [round(float(v), 5) for v in value])
    return found


def start():
    i, s = held['items'], held['scales']

    def set_(item, channel, value):
        return 'item.channel %s %s item:{%s}' % (channel, value, item)
    linked = [(i['perspective'], c) for c in ('focalLen', 'mr_focal', 'fStop', 'mr_dof_aperture', 'focusDist', 'mr_dof_focus_distance')]
    held['steps by design'] = {'a linked camera, Modo focal length': 2, 'a linked camera, MoonRay focal length': 2, 'a linked camera, focus distance': 2, 'a linked camera, two edits': 2,
                               'a MoonRay box, scale': 2}
    held['left'] = [
        ('a Modo camera, focal length', [set_(i['camera'], 'focalLen', .085)], [(i['camera'], 'focalLen')]),
        ('a Modo camera, f-stop', [set_(i['camera'], 'fStop', 2.8)], [(i['camera'], 'fStop')]),
        ('a linked camera, Modo focal length', [set_(i['perspective'], 'focalLen', .085)], linked),
        ('a linked camera, MoonRay focal length', [set_(i['perspective'], 'mr_focal', 35)], linked),
        ('a linked camera, focus distance', [set_(i['perspective'], 'focusDist', 3.5)], linked),
        ('a linked camera, two edits', [set_(i['perspective'], 'focalLen', .1), set_(i['perspective'], 'mr_focal', 28)], linked),
        ('a vintage camera, aperture', [set_(i['vintage'], 'mr_dof_aperture', 5.6)], [(i['vintage'], c) for c in ('mr_dof_aperture', 'fStop')]),
        ('a vintage camera, focus', [set_(i['vintage'], 'mr_dof_focus_distance', 2.5)], [(i['vintage'], c) for c in ('mr_dof_focus_distance', 'focusDist')]),
        ('a vintage camera, lens', [set_(i['vintage'], 'mr_lens_model', 3)], [(i['vintage'], c) for c in ('mr_lens_model', 'focalLen')]),
        ('a mesh, scale', [set_(s['mesh'], 'scl.X', 2)], [(s['mesh'], 'scl.X')]),
        ('a MoonRay box, scale', ['select.item {%s} set' % i['box'], set_(s['box'], 'scl.X', 2)], [(s['box'], 'scl.X'), (i['box'], 'mr_size.X')]),
        ('a material, diffuse', ['item.channel advancedMaterial$diffCol {0.8 0.2 0.1} item:{%s}' % i['material']], [(i['material'], 'diffCol.R')]),
        ('a mesh, moved after a camera', [set_(i['camera'], 'focalLen', .07), 'item.name {moved} item:{%s}' % i['mesh']], [(i['camera'], 'focalLen')]),
    ]
    following()


def following():
    if not held['left']:
        zoomed()
        return
    name, commands, watched = held['left'].pop(0)
    held.update(name=name, watched=watched, commands=list(commands), states=[values(watched)])
    edit()


def edit():
    if not held['commands']:
        held['last'] = values(held['watched'])
        held['steps'] = []
        back('app.undo', 'undos', list(reversed(held['states'][:-1])), 0, lambda: back('app.redo', 'redos', held['states'][1:], 0, told))
        return
    command = held['commands'].pop(0)
    lx.eval('!' + command)
    selecting = command.startswith('select.')
    later(WAIT, edited, selecting)


def edited(selecting):
    if not selecting:
        held['states'].append(values(held['watched']))
    edit()


def back(command, called, targets, pressed, then):
    """The command run until each of the targets has been met, in their order: how often for each."""
    counts = held.setdefault('counts', {}).setdefault(called, [])
    if not targets:
        then()
        return
    if pressed >= MOST:
        counts.append(None)
        then()
        return
    try:
        lx.eval('!' + command)
    except RuntimeError:
        # Nothing left to take back or to bring back.
        counts.append(None)
        then()
        return

    def look():
        now = values(held['watched'])
        held['steps'].append([called, now])
        if now == targets[0]:
            counts.append(pressed + 1)
            back(command, called, targets[1:], 0, then)
        else:
            back(command, called, targets, pressed + 1, then)
    later(WAIT // 2, look)


def told():
    counts = held.pop('counts')
    result['edits'][held['name']] = dict(counts, channels=['%s' % channel for _, channel in held['watched']], states=held['states'], steps=held['steps'])
    meant = held['steps by design'].get(held['name'], 1)
    for called, found in counts.items():
        if any(count != meant for count in found):
            result['wrong'].append('%s: %s %s, not %d' % (held['name'], called, found, meant))
    later(300, following)


# ---- Keys, and a camera deleted
def zoomed():
    """MoonRay's focal length of the zoom edited at the start of the timeline: Modo's gets a key there, and keeps the other."""
    lx.eval('select.time 0')
    lx.eval('!item.channel mr_focal 30 item:{%s}' % held['items']['zoom'])
    later(WAIT, zoom_seen)


def zoom_seen():
    now = result['the zoom edited'] = keys('zoom')
    if not (abs(now[0] - .03) < 1e-4 and abs(now[2] - .1) < 1e-4):
        result['wrong'].append('the zoom edited on MoonRay\'s side holds %s' % now)
    lx.eval('!select.item {%s} set' % held['items']['pulsing'])
    lx.eval('!item.channel scl.X 2 item:{%s}' % held['scales']['pulsing'])
    later(WAIT + 400, pulse_seen)


def pulse_seen():
    now = result['the animated scale edited'] = keys('pulsing')
    if now[0] != 2 or now[2] != 3:
        result['wrong'].append('the animated scale of a box holds %s' % now)
    lx.eval('!select.item {%s} set' % held['items']['gone'])
    lx.eval('!item.delete')
    later(WAIT, delete_seen)


def delete_seen():
    result['deleted'] = held['items']['gone'] not in {c.id for c in modo.Scene().items()}
    lx.eval('!app.undo')
    later(WAIT, delete_undone)


def delete_undone():
    back_ = result['back after one undo'] = held['items']['gone'] in {c.id for c in modo.Scene().items()}
    if not (result['deleted'] and back_):
        result['wrong'].append('a deleted camera is not back after one undo')
    finish()


def finish():
    if held.get('finished'):
        return
    held['finished'] = True
    result['done'] = True
    save()
    QtCore.QTimer.singleShot(500, lambda: lx.eval('!app.quit'))


save()
# Scene edits at the probe's top level: from a Qt timer Modo refuses them (addMesh: bad result).
try:
    setup()
except Exception:
    result['errors'].append('setup: ' + traceback.format_exc()[-1500:])
    finish()
