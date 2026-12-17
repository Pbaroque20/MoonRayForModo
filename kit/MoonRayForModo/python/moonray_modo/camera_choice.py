# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Which camera the scene is rendered through: Modo's render camera, or one of MoonRay's own.

A MoonRay camera item renders in place of the Modo camera while its "render through this
camera" channel is on. This module is the one place that reads and sets those channels, so
that at most one is ever on; the preview window and the Render item's form both choose
through it.
"""
import modo
from . import entities

CHANNEL = entities.CHANNEL_PREFIX + 'modo_render_camera'


def cameras(scene=None):
    """The scene's MoonRay camera items, in name order."""
    scene = scene or modo.Scene()
    found = []
    for name in entities.classes('camera'):
        found += entities.items_of(scene, name)
    return sorted(found, key=lambda item: item.name.casefold())


def label(item):
    return '%s: %s' % (entities.display(entities.class_of(item) or 'Camera'), item.name)


def choices(scene=None):
    """(label, item id) for every camera that can be rendered through; the Modo camera's id is ''."""
    scene = scene or modo.Scene()
    moonray = [(label(item), item.id) for item in cameras(scene)]
    if modo_render_moonray(scene) is not None:
        # The render camera is a MoonRay camera (converted, or chosen as render camera): it is listed as such, and
        # not again as "Modo camera", which would render through it all the same.
        return moonray
    try:
        name = scene.renderCamera.name
    except Exception:
        name = 'none'
    return [('Modo camera: ' + name, '')] + moonray


def preview_choices(scene=None):
    """(label, item id) for the preview window's own camera (host.through): the render camera (''), then each Modo camera
    and each MoonRay camera item. The preview renders through the one chosen; the scene's render camera is not changed."""
    scene = scene or modo.Scene()
    try:
        name = scene.renderCamera.name
    except Exception:
        name = 'none'
    modo_cameras = sorted(entities.modo_cameras(scene), key=lambda item: item.name.casefold())
    return ([('Render camera: ' + name, '')] + [('Modo camera: ' + item.name, item.id) for item in modo_cameras]
            + [(label(item), item.id) for item in cameras(scene)])


def dicing_choices(scene=None):
    """(label, item id) for every camera adaptive tessellation can be worked out for: the render camera (''), then each
    Modo camera and each MoonRay camera item."""
    scene = scene or modo.Scene()
    modo_cameras = sorted(entities.modo_cameras(scene), key=lambda item: item.name.casefold())
    return ([('Render camera (default)', '')] + [('Modo camera: ' + item.name, item.id) for item in modo_cameras]
            + [(label(item), item.id) for item in cameras(scene)])


def dicing_current():
    from . import properties
    return properties.scene_settings().get('dicing_camera', '') or ''


def dicing_choose(identity):
    from . import properties
    stored = properties.scene_settings()
    stored['dicing_camera'] = identity
    properties.write(modo.Scene().renderItem, stored)


def rendering(item):
    try:
        return bool(item.channel(CHANNEL).get())
    except Exception:
        return False


def modo_render_moonray(scene=None):
    """Modo's render camera where it is one of MoonRay's cameras, which are Modo cameras too; otherwise None."""
    scene = scene or modo.Scene()
    try:
        camera = scene.renderCamera
        return camera if camera is not None and entities.class_of(camera) is not None else None
    except Exception:
        return None


# The camera rendered through, kept while the mouse is held: it cannot be chosen anew in the middle of a drag, and each
# step of a followed drag asked three times, each a look through every item of the scene (about 5 ms a step).
_HELD = [None]


def current(scene=None):
    """The id of the MoonRay camera being rendered through, or '' for the Modo camera."""
    try:
        from . import interaction
        held = interaction.dragging()
    except Exception:
        held = False
    if held and _HELD[0] is not None:
        return _HELD[0]
    chosen = _current(scene)
    _HELD[0] = chosen if held else None
    return chosen


def _current(scene=None):
    chosen = next((item.id for item in cameras(scene) if rendering(item)), '')
    if not chosen:
        made = modo_render_moonray(scene)
        chosen = made.id if made is not None else ''
    return chosen


def choose(identity, scene=None):
    """Render through the camera with this id, or the Modo camera for ''. Call inside a command."""
    for item in cameras(scene):
        wanted = item.id == identity
        if rendering(item) != wanted:
            item.channel(CHANNEL).set(wanted)
