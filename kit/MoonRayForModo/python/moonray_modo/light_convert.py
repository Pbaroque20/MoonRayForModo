# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A Modo light made a MoonRay light (convert), lighting the scene as it did, and back (revert).

MoonRay lights are Modo's own lights with a MoonRay package (entities.NATIVE_LIGHTS), as MoonRay cameras are Modo
cameras: converting adds the package of its MoonRay class to the Modo light itself, which keeps its name, place,
parent, children, animation, size and Lighting controls. Its colour and strength are put on the MoonRay channels as the
plugin translates the Modo light when it renders it (host.snapshot, light_units): Modo's radiance and MoonRay's
intensity are different measures. Reverting takes the package off: a Modo light again, its MoonRay values let go."""

# A Modo light's kind and, for an area light, its shape: the MoonRay class it becomes.
CLASSES = {'pointLight': 'SphereLight', 'spotLight': 'SpotLight', 'sunLight': 'DistantLight', 'cylinderLight': 'CylinderLight',
           'meshLight': 'MeshLight', 'domeLight': 'EnvLight', 'portal': 'PortalLight'}


def moonray_class(light):
    """The MoonRay class a Modo light becomes, or None."""
    from .host import channel
    if light.type == 'areaLight':
        return 'DiskLight' if str(channel(light, 'shape', 'rectangle')) == 'ellipse' else 'RectLight'
    return CLASSES.get(light.type)


def selected_lights():
    """The Modo lights selected that may be made MoonRay lights (not MoonRay ones already)."""
    import modo
    from . import entities
    return [item for item in modo.Scene().selected if moonray_class(item) and entities.class_of(item) is None]


# Kept for the command and tests that name it.
selected_area_lights = selected_lights


def selected_moonray_lights():
    """The MoonRay lights selected that are Modo lights with a package (to be made plain Modo lights again)."""
    import modo
    from . import entities
    return [item for item in modo.Scene().selected if entities.class_of(item) in entities.NATIVE_LIGHTS
            and item.type == entities.NATIVE_LIGHTS[entities.class_of(item)]]


def values(light):
    """What the MoonRay light is given, by MoonRay attribute: its colour, intensity, and whether the camera sees it. Its
    size is the Modo light's own channels' (entities.modo_light_size)."""
    from .host import channel, color
    from .light_units import intensity
    material = next((child for child in light.children() if child.type == 'lightMaterial'), None)
    held = {'color': list(color(material, 'lightCol')) if material is not None else [1.0, 1.0, 1.0]}
    try:
        size = {'width': float(channel(light, 'width', 1)), 'height': float(channel(light, 'height', 1)),
                'radius': max(.001, float(channel(light, 'radius', .05))),
                'cone': __import__('math').degrees(float(channel(light, 'cone', .785)))}
        held['intensity'] = intensity(light.type, float(channel(light, 'radiance', 1)), size, str(channel(light, 'shape', 'rectangle')))
    except (TypeError, ValueError, KeyError, LookupError):
        pass  # a kind light_units has no measure for (a dome, a portal): MoonRay's own intensity
    if channel(light, 'visCam', 0):
        # Seen where it stands, as Modo's Visible to Camera shows it (MoonRay's visible_in_camera, 1: on).
        held['visible_in_camera'] = 1
    return held


def convertible(light):
    """Why a light cannot be converted, or None."""
    from . import entities
    if entities.class_of(light) is not None:
        return '%s is a MoonRay light already' % light.name
    if moonray_class(light) is None:
        return '%s is not a kind of light MoonRay has' % light.name
    return None


def retarget(old, new):
    """The scene's Lighting controls kept for a light (by its identity) given to the item that replaced it: a MoonRay
    light of the type from before made a Modo light by Change Type (moonray.light.upgrade) may come out another item."""
    import modo
    from . import properties
    if old == new:
        return
    stored = properties.scene_settings()
    lights = (stored.get('production') or {}).get('lights') or {}
    if old in lights and new not in lights:
        lights[new] = lights.pop(old)
        properties.write(modo.Scene().renderItem, stored)


def apply(item, held):
    """The MoonRay channels set to held (values()). Returns the attributes that could not be set."""
    from . import entities
    failed = []
    for key, value in held.items():
        try:
            if isinstance(value, (list, tuple)):
                for suffix, part in zip(('.R', '.G', '.B'), value):
                    item.channel(entities.CHANNEL_PREFIX + key + suffix).set(float(part))
            else:
                item.channel(entities.CHANNEL_PREFIX + key).set(value)
        except (TypeError, ValueError, AttributeError, LookupError, RuntimeError):
            failed.append(key)
    return failed


def convert(light):
    """The Modo light made a MoonRay light of its class (call inside a command): the package added to it. Returns (the
    light, the attributes it could not be given)."""
    from . import entities
    reason = convertible(light)
    if reason:
        raise ValueError(reason)
    held = values(light)
    name = moonray_class(light)
    light.PackageAdd(entities.light_package(name))
    return light, apply(light, held)


def revert(light):
    """A MoonRay light made a plain Modo light again (call inside a command): its package taken off."""
    from . import entities
    name = entities.class_of(light)
    if name not in entities.NATIVE_LIGHTS:
        raise ValueError('%s is not a MoonRay light made a Modo light' % light.name)
    light.PackageRemove(entities.light_package(name))
    return light
