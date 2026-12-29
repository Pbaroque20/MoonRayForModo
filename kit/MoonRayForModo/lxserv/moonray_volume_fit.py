# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""moonray.volume.fitCamera: Fit to Camera, under a dwRainVolume's curtain size (and a dwFogVolume's or dwIceCloud's):
the selected volumes' curtains brought before the camera the renderers render through, facing it and filling its frame,
wherever they stood; their depth and distance stay (entities.curtain_fit; the user, 2026-12-14: "a button to set the size
of the volume to fit in a camera's frame"; 2026-12-26: it goes to the camera, and asks nobody to turn it first). One
undo."""
import lx
import lxu.command

TITLE = 'Fit to Camera'


def curtains():
    """The selected volumes that bring their own curtain."""
    import modo
    from moonray_modo import entities
    return [item for item in modo.Scene().selected if entities.class_of(item) in entities.CURTAINS]


class Fit(lxu.command.BasicCommand):
    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def cmd_NotifyAddClient(self, argidx, client):
        if not getattr(self, '_notifications', None):
            self._notifications = lxu.command.NotifierHost()
            # Enabled while a curtain is selected.
            self._notifications.add('select.event', 'item +vdt')
        self._notifications.add_client(client)

    def cmd_NotifyRemoveClient(self, client):
        if getattr(self, '_notifications', None):
            self._notifications.rem_client(client)

    def basic_Enable(self, msg):
        return bool(curtains())

    def basic_Execute(self, msg, flags):
        import modo
        from moonray_modo import editor_style, entities, host
        from moonray_modo.camera_navigation import keys_everything, place, write
        view = host.rendered_view(modo.Scene())
        if view is None:
            editor_style.say(TITLE, 'The scene needs a perspective or orthographic render camera to fit to.', 'Warning')
            return
        prefix = entities.CHANNEL_PREFIX
        for item in curtains():
            size = [float(item.channel(prefix + 'modo_size.' + axis).get()) for axis in 'XYZ']
            matrix, (width, height, _) = entities.curtain_fit(host.world_matrix(item), size, *view)
            write([item.channel(prefix + 'modo_size.' + axis) for axis in 'XY'], (width, height), keys_everything())
            place(modo.LocatorSuperType(item), matrix)


lx.bless(Fit, 'moonray.volume.fitCamera')
