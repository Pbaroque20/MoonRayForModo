# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A Modo camera made into a MoonRay camera item in its place (convert), with as much of its lens as the chosen kind has.

A perspective MoonRay camera takes the focal length, film back and offsets, pixel aspect, depth of field and bokeh, as
the plugin translates them when it renders through the Modo camera (host.snapshot); an orthographic one takes the
window's width in their place. A fisheye, spherical or dome camera takes only the place: a Modo camera has nothing
its lens could be read from. The new camera does not become the one rendered through: that is chosen in Render
Settings, Camera, as before."""
import math

# (MoonRay class, what the popup says).
KINDS = (('PerspectiveCamera', 'Perspective'), ('TiltShiftCamera', 'Tilt-Shift'), ('OrthographicCamera', 'Orthographic'), ('FisheyeCamera', 'Fisheye'),
         ('SphericalCamera', 'Spherical'), ('DomeMaster3DCamera', 'Dome (DomeMaster3D)'))


def selected_cameras():
    """The Modo cameras selected, or the render camera where none is."""
    import modo
    scene = modo.Scene()
    from . import entities
    chosen = [item for item in scene.selected if item.type == 'camera' and entities.class_of(item) is None]
    if chosen:
        return chosen
    render = scene.renderCamera
    return [render] if render is not None and entities.class_of(render) is None else []


def suited(camera):
    """The kind a Modo camera is most like: orthographic for an orthographic one, otherwise perspective."""
    from .host import channel
    return 'OrthographicCamera' if channel(camera, 'projType', 'persp') == 'ortho' else 'PerspectiveCamera'


def taken(kind):
    """The attributes of a MoonRay camera that lens() takes from the Modo camera, and the shutter, which is the scene's:
    greyed in its dw tab while it uses the Modo camera's lens (lxserv/moonray_entities.py, cui_Enabled)."""
    if kind not in ('PerspectiveCamera', 'TiltShiftCamera', 'OrthographicCamera'):
        return frozenset()
    common = {'horizontal_film_offset', 'vertical_film_offset', 'pixel_aspect_ratio', 'dof', 'dof_aperture', 'dof_focus_distance',
              'bokeh', 'bokeh_sides', 'bokeh_angle', 'film_width_aperture', 'mb_shutter_open', 'mb_shutter_close'}
    if kind in ('PerspectiveCamera', 'TiltShiftCamera'):
        common |= {'focal', 'stereo_view', 'stereo_interocular_distance', 'stereo_convergence_distance'}
    return frozenset(common)


def lens(camera, kind):
    """The MoonRay attributes the chosen kind takes from the Modo camera, as host.snapshot reads them."""
    import modo
    from . import properties
    from .camera import framing, offsets
    from .host import channel
    if kind not in ('PerspectiveCamera', 'TiltShiftCamera', 'OrthographicCamera'):
        return {}
    render = modo.Scene().renderItem
    width, height = int(channel(render, 'resX', 1280)), int(channel(render, 'resY', 720))
    pixel_aspect = float(channel(render, 'pAspect', 1))
    if channel(camera, 'resOverride', 0):
        width, height = int(channel(camera, 'resX', width)), int(channel(camera, 'resY', height))
        pixel_aspect = float(channel(camera, 'pAspect', pixel_aspect))
    # The offset is measured as the camera being made measures it: across the film, or across the window.
    projection = 'ortho' if kind == 'OrthographicCamera' else 'persp'
    aperture_x, moonray_pixel_aspect = framing(width, height, float(channel(camera, 'apertureX', .036)),
                                               float(channel(camera, 'apertureY', .024)), pixel_aspect, channel(camera, 'filmFit', 'fill'))
    focal = float(channel(camera, 'focalLen', .05))
    from .camera import ortho_width as seen_across
    ortho_width = float(properties.read(camera).get('ortho_width', seen_across(aperture_x, channel(camera, 'focusDist', 4), focal)))
    film_offset = offsets(float(channel(camera, 'offsetX', 0)), float(channel(camera, 'offsetY', 0)), projection, aperture_x,
                          ortho_width, pixel_aspect)
    blades = int(channel(camera, 'irisBlades', 0))
    result = {'horizontal_film_offset': film_offset[0], 'vertical_film_offset': film_offset[1],
              'pixel_aspect_ratio': moonray_pixel_aspect, 'dof': bool(channel(camera, 'dof', 0)),
              'dof_aperture': float(channel(camera, 'fStop', 4)), 'dof_focus_distance': float(channel(camera, 'focusDist', 4)),
              'bokeh': blades >= 3, 'bokeh_sides': max(0, blades), 'bokeh_angle': math.degrees(float(channel(camera, 'irisRot', 0)))}
    if kind in ('PerspectiveCamera', 'TiltShiftCamera'):
        result.update(focal=focal * 1000, film_width_aperture=aperture_x * 1000)
        # Modo's stereo: one eye, how far apart and where they meet. Both eyes at once is the middle view here.
        eye = str(channel(camera, 'stereoEye', 'both')) if channel(camera, 'stereo', 0) else ''
        result.update(stereo_view={'left': 1, 'right': 2}.get(eye, 0), stereo_interocular_distance=float(channel(camera, 'ioDist', .065)),
                      stereo_convergence_distance=float(channel(camera, 'convDist', 2.0)))
    else:
        result.update(film_width_aperture=ortho_width)
    return result


def retarget(old, new):
    """The scene's MoonRay settings that name a camera by its identity, the Camera Sequence's keys and the dicing
    camera, made to name the camera that replaced it."""
    import modo
    from . import properties
    if old == new:
        return
    stored = properties.scene_settings()
    changed = False
    sequence = stored.get('camera_sequence')
    if isinstance(sequence, dict):
        for key in sequence.get('keys') or []:
            if isinstance(key, dict) and key.get('camera') == old:
                key['camera'] = new
                changed = True
    if stored.get('dicing_camera') == old:
        stored['dicing_camera'] = new
        changed = True
    if changed:
        properties.write(modo.Scene().renderItem, stored)


def convert(camera, kind):
    """The Modo camera made a MoonRay camera of the chosen kind, with its lens: it takes the kind's package, and stays
    the item it is, with its name, place, parent, children, animation and links, and its part as render camera, in
    the Camera Sequence and as the dicing camera. Returns it."""
    from . import entities
    if kind not in dict(KINDS):
        raise ValueError('Unknown MoonRay camera: ' + kind)
    values = dict(entities.starting(kind), **lens(camera, kind))
    camera.PackageAdd(entities.camera_package(kind))
    for key, value in values.items():
        try:
            camera.channel(entities.CHANNEL_PREFIX + key).set(value)
        except (TypeError, ValueError, AttributeError, LookupError, RuntimeError):
            pass
    return camera


def selected_moonray_cameras():
    """The MoonRay cameras that are Modo cameras (a camera with a MoonRay camera package) among those selected."""
    import modo
    from . import entities
    return [item for item in modo.Scene().selected if item.type == 'camera' and entities.class_of(item) in entities.VIEWED_CAMERAS]


def revert(camera):
    """A MoonRay camera made Modo's own camera again (Change to Modo Camera): Modo's lens channels are given what the
    MoonRay lens framed (focal length, film, offsets, or an orthographic view's width; a fisheye, spherical or dome
    camera's width across as a perspective view), and its depth of field, and the MoonRay package is taken off. It
    stays the item it is, with its name, place, parent, children, animation and its part as render camera, in the
    Camera Sequence and as the dicing camera. Returns it."""
    from . import entities
    name = entities.class_of(camera)
    if name not in entities.VIEWED_CAMERAS:
        return camera
    if entities.uses_modo_lens(camera, name):
        # Its lens is already Modo's own.
        camera.PackageRemove(entities.camera_package(name))
        return camera

    def number(attribute):
        try:
            return float(camera.channel(attribute if attribute == 'target' else entities.CHANNEL_PREFIX + attribute).get())
        except (TypeError, ValueError, AttributeError, LookupError, RuntimeError):
            return float(entities.starting(name).get(attribute, 0.0))
    values = entities.modo_lens(name, number, number('target'))
    for modo_name, attribute in (('dof', 'dof'), ('fStop', 'dof_aperture'), ('focusDist', 'dof_focus_distance')):
        try:
            values[modo_name] = camera.channel(entities.CHANNEL_PREFIX + attribute).get()
        except (TypeError, ValueError, AttributeError, LookupError, RuntimeError):
            pass
    camera.PackageRemove(entities.camera_package(name))
    for key, value in values.items():
        try:
            camera.channel(key).set(value)
        except (TypeError, ValueError, AttributeError, LookupError, RuntimeError):
            pass
    return camera
