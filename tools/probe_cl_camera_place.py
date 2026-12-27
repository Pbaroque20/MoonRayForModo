# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: how a camera is placed from a world matrix (the user, 2026-12-17: camera navigation in the preview with
RT on). Reads the render camera's world matrix as the kit does (host.world_matrix), turns and moves it with
camera_navigation.place (in the camera's rotation order, through a parent), reads it back, and checks the two agree;
also under a rotated, moved parent and in each rotation order. Then the same on a camera with keys, half way between two
and after a single one, in each of Auto Key's modes: the keys it has afterwards beside those Modo's own transform.channel
leaves. Writes test-results/camera-place/report.json."""
import json
import math
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\camera-place')
out.mkdir(parents=True, exist_ok=True)
result = {'cases': {}}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


try:
    from moonray_modo import host, camera_navigation
    lx.eval('scene.new')
    scene = modo.Scene()
    camera = scene.renderCamera
    result['rotation_channels'] = [c for c in camera.channelNames if 'rot' in c.lower()][:12]
    xfrm = camera.rotation
    result['rotation_item'] = xfrm.name if xfrm else None
    try:
        result['order'] = xfrm.channel('order').get()
    except Exception as exc:
        result['order'] = 'unread: %s' % exc
    for parented in (False, True):
        for order in ('xyz', 'zxy', 'yxz'):
            name = '%s_%s' % ('parent' if parented else 'plain', order)
            entry = {}
            try:
                camera.position.set((0.3, 0.75, 4.0))
                camera.rotation.set((-5.0, 10.0, 2.0), degrees=True)
                try:
                    camera.rotation.channel('order').set(order)
                except Exception as exc:
                    entry['order_error'] = str(exc)
                if parented:
                    lx.eval('item.create locator')
                    loc = scene.selected[0]
                    loc.position.set((1.0, -2.0, 0.5))
                    loc.rotation.set((15.0, -30.0, 5.0), degrees=True)
                    lx.eval('item.parent {%s} {%s} 0 inPlace:1' % (camera.id, loc.id))
                lx.eval('select.item {%s} set' % camera.id)
                before = host.world_matrix(camera)
                # A turn of 20 degrees about world up through a point 4 units ahead, and a step to the side.
                wanted = camera_navigation.tumbled(before, 20.0, -7.0, 4.0)
                if parented:
                    entry['parent_world'] = host.world_matrix(camera.parent)
                    entry['parent_name'] = camera.parent.name
                    entry['transforms'] = [(i.name, i.type) for i in camera.transforms] if hasattr(camera, 'transforms') else None
                camera_navigation.place(camera, wanted)
                # Read once Modo has evaluated the edit (a command between: within one script the world matrix is stale).
                lx.eval('select.item {%s} set' % camera.id)
                after = host.world_matrix(camera)
                if parented:
                    entry['local_expected'] = camera_navigation.local_of(wanted, entry['parent_world'])
                    entry['position_now'] = list(camera.position.get())
                entry['error_max'] = max(abs(a - b) for a, b in zip(wanted, after))
                entry['wanted'] = wanted
                entry['after'] = after
                if parented:
                    lx.eval('item.parent {%s} {} 0 inPlace:1' % camera.id)
            except Exception:
                entry['error'] = traceback.format_exc()[-2000:]
            result['cases'][name] = entry
            save()

    from modo import channel as mc

    def keys(channel):
        reader = lx.object.ChannelRead(scene.scene.Channels(lx.symbol.s_ACTIONLAYER_EDIT, 0.0))
        try:
            envelope = mc.Envelope(reader.Envelope(channel.item, channel.index))
        except (LookupError, RuntimeError):
            return []
        return [(round(key[0], 3), round(key[1], 4)) for key in envelope.keyframes]

    def at(channel, when):
        reader = lx.object.ChannelRead(scene.scene.Channels(None, when))
        return round(reader.Double(channel.item, channel.index), 4)

    result['keys'] = {}
    camera.rotation.channel('order').set('zxy')
    camera.position.set((0.0, 0.75, 4.0))
    camera.rotation.set((0.0, 0.0, 0.0))
    for mode in ('anim', 'all', 'off'):
        for held in (0, 1, 2):
            found = {}
            for way in ('Modo', 'the kit'):
                lx.eval('anim.autoKey mode:off')
                lx.eval('select.item {%s} set' % camera.id)
                for name, first, last in (('pos.X', 0.0, 1.0), ('rot.Y', math.radians(360.0), math.radians(380.0))):
                    part = camera.position if name.startswith('pos') else camera.rotation
                    lx.eval('select.channel {%s:%s} set' % (part.id, name))
                    lx.eval('!channel.clear')
                    part.channel(name).set(first)
                    for when, value in ((0, first), (1, last))[:held]:
                        lx.eval('channel.key %g %r' % (when, value if name.startswith('pos') else math.degrees(value)))
                lx.eval('select.time 0.5')
                lx.eval('anim.autoKey mode:%s' % mode)
                if way == 'Modo':
                    lx.eval('transform.channel pos.X 5.0')
                    lx.eval('transform.channel rot.Y 375.0')
                else:
                    wanted = host.world_matrix(camera)
                    turn = math.radians(375.0)
                    wanted[0:3], wanted[8:11], wanted[12] = [math.cos(turn), 0.0, -math.sin(turn)], [math.sin(turn), 0.0, math.cos(turn)], 5.0
                    camera_navigation.place(camera, wanted)
                lx.eval('select.item {%s} set' % camera.id)
                where = [camera.position.channel('pos.X'), camera.rotation.channel('rot.Y')]
                found[way] = [[keys(channel) for channel in where], [[at(channel, when) for when in (0.0, 0.5, 1.0)] for channel in where]]
            result['keys']['%s, %d keys' % (mode, held)] = dict(found, same=found['Modo'] == found['the kit'])
            save()
except Exception:
    result['error'] = traceback.format_exc()
save()
