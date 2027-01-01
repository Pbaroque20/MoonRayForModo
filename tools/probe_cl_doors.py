# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The doors that the kit's listeners stand behind (native-modo/doorman.cpp, moonray_modo/quit_release.py), held against Modo telling a listener itself: two
listeners that note all they are told, one added to Modo and one behind a door, while items are made, named, moved, hung, tagged, linked and deleted, scenes are
made and closed, and commands run. What the door hands on is to be what Modo said, in the same order; and with types or names asked for, those of them alone.
And what the kit's own listeners cost at each channel that changes, as they are and behind their doors. MOONRAY_PROBE_OUT: where report.json goes. Nothing is saved."""
import json
import os
import pathlib
import time
import traceback

import lx
import lxifc

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or os.environ['PROBE_OUT'])
out.mkdir(parents=True, exist_ok=True)
result, clock = {'errors': []}, time.perf_counter


def said(value):
    """What was handed over, in words: an item by its name, a command by its own."""
    if isinstance(value, (int, float, str)) or value is None:
        return value
    for kind, ask in ((lx.object.Item, 'Ident'), (lx.object.Command, 'Name')):
        try:
            return getattr(kind(value), ask)()
        except Exception:
            continue
    return 'an object'


def noting(base, prefix, events):
    def one(event):
        return lambda self, *args: self.log.append((event,) + tuple(said(value) for value in args))
    made = type('Noting', (base,), {prefix + event: one(event) for event in events})()
    made.log = []
    return made


def work(scene):
    import modo
    a, b = scene.addItem('locator', 'a'), scene.addItem('mesh', 'b')
    camera = scene.addItem('camera', 'seen')
    for item in (a, b, camera):
        item.position.x.set(0.25)
        item.rotation.y.set(0.5)
    camera.channel('focalLen').set(0.035)
    lx.eval('!select.item {%s} set' % camera.id)
    lx.eval('!item.channel fStop 2.0')
    lx.eval('!item.name other locator')
    b.setParent(a)
    b.setTag('MRtd', 'noted')
    a.itemGraph('shadeLoc') >> b.itemGraph('shadeLoc')
    lx.eval('!channel.create kept float')
    lx.eval('!select.item {%s} set' % b.id)
    lx.eval('!item.delete')
    lx.eval('!scene.new')
    modo.Scene().addItem('camera', 'another').position.z.set(1.0)
    lx.eval('!scene.close')


try:
    import modo
    from moonray_modo import quit_release as doors
    service = lx.service.Listener()
    for name, base, prefix, events, asked in (('items', lxifc.SceneItemListener, 'sil_', doors.ITEMS, {'kinds': ('camera',)}),
                                              ('commands', lxifc.CmdSysListener, 'cmdsysevent_', doors.COMMANDS, {'names': ('item.channel', 'scene.*')})):
        direct = noting(base, prefix, events)
        held = lx.object.Unknown(direct)
        service.AddListener(held)
        listeners = [noting(base, prefix, events) for _ in range(2)]
        before = doors.doors()
        doors.listen(listeners[0])
        doors.listen(listeners[1], **asked)
        row = result[name] = {'doors made': doors.doors() - before}
        work(modo.Scene())
        service.RemoveListener(held)
        if name == 'items':
            cameras, log = {'camera', 'seen', 'another'}, direct.log
            # (A channel's line is its event, what was done, the item and the channel's number.)
            asked_for = [line for line in log if line[0] != 'ChannelValue' or str(line[2]).rstrip('0123456789') in cameras]
        else:
            asked_for = [line for line in direct.log if not line[0].startswith('Execute') or line[1] == 'item.channel' or str(line[1]).startswith('scene.')]
        row.update(told=len(direct.log), kinds=sorted({line[0] for line in direct.log}), **{'the same': listeners[0].log == direct.log, 'asked for': len(asked_for),
                   'those alone': listeners[1].log == asked_for})
        for which, mine, wanted in (('all', listeners[0].log, direct.log), ('some', listeners[1].log, asked_for)):
            if mine != wanted:
                at = next((k for k, (x, y) in enumerate(zip(mine, wanted)) if x != y), min(len(mine), len(wanted)))
                row['first other, ' + which] = [at, len(mine), len(wanted), mine[at:at + 3], wanted[at:at + 3]]
        for heard in [heard for heard in doors._LISTENERS if heard.listener in listeners]:
            doors._taken_out(heard, service)
            doors._LISTENERS.remove(heard)
        counts = [len(listener.log) for listener in listeners]
        modo.Scene().addItem('camera', 'after').position.x.set(1.0)
        row['quiet once taken out'] = counts == [len(listener.log) for listener in listeners]
    # What the kit's own cost: many items moved by Python, a channel at a time.
    scene = modo.Scene()
    items = [scene.addItem('locator', 'l%d' % k) for k in range(400)]
    channels = [item.position.channel(name) for item in items for name in ('pos.X', 'pos.Y', 'pos.Z')]

    def moved(value):
        began = clock()
        for channel in channels:
            channel.set(value)
        return round(1000 * (clock() - began), 1)
    moved(0.5)
    row = result['moving 400 items, ms'] = {'behind doors': [moved(.1 * k) for k in range(5)], 'doors': sum(heard.door is not None for heard in doors._LISTENERS)}
    for heard in doors._LISTENERS:
        if heard.door is not None:
            doors._taken_out(heard, service)
            service.AddListener(heard.com)
    row['told by Modo itself'] = [moved(.1 * k) for k in range(5)]
    for heard in doors._LISTENERS:
        service.RemoveListener(heard.com)
    row['with none of them'] = [moved(.1 * k) for k in range(5)]
    for heard in doors._LISTENERS:
        service.AddListener(heard.com)
except Exception:
    result['errors'].append(traceback.format_exc())
(out / 'report.json').write_text(json.dumps(result, indent=1, default=str))
lx.eval('!app.quit')
