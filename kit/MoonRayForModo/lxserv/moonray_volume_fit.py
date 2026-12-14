# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""moonray.volume.fitCamera: Fit to Camera, under a dwRainVolume's curtain size (and a dwFogVolume's or dwIceCloud's):
the selected volumes' curtains sized to the frame of the camera the renderers render through, each sliding along its
own sides to stand centred in the frame, its depth, distance and facing kept (entities.curtain_fit; the user,
2026-12-14: "a button to set the size of the volume to fit in a camera's frame"). One undo."""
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
        from moonray_modo import entities, host
        from moonray_modo.backplate import inverse, turn
        scene = modo.Scene()
        view = host.rendered_view(scene)
        if view is None:
            modo.dialogs.alert(TITLE, 'The scene needs a perspective or orthographic render camera to fit to.', 'warning')
            return
        camera, aspect = view
        prefix = entities.CHANNEL_PREFIX
        missed = []
        for item in curtains():
            matrix = host.world_matrix(item)
            size = [float(item.channel(prefix + 'modo_size.' + axis).get()) for axis in 'XYZ']
            fitted = entities.curtain_fit(matrix, size, camera, aspect)
            if fitted is None:
                missed.append(item.name)
                continue
            where, (width, height, _) = fitted
            item.channel(prefix + 'modo_size.X').set(width)
            item.channel(prefix + 'modo_size.Y').set(height)
            # Slid in the world, its position set in its parent's space.
            step = [where[k] - float(matrix[12 + k]) for k in range(3)]
            parent = item.parent
            if parent is not None:
                step = turn(inverse(host.world_matrix(parent)), step)
            position = modo.LocatorSuperType(item).position
            now = position.get()
            position.set(tuple(float(now[k]) + step[k] for k in range(3)))
        if missed:
            modo.dialogs.alert(TITLE, '%s: the camera does not see the curtain face on (edge-on, or behind the camera). '
                               'Turn it to face the camera, then fit it again.' % ', '.join(missed), 'warning')


lx.bless(Fit, 'moonray.volume.fitCamera')
