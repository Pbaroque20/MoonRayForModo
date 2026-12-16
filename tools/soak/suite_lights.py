# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Soak suite: every light the kit converts, Modo's and MoonRay's own items (stage A, in a test Modo).

    $env:MOONRAY_SOAK_SUITE = 'lights'; python tools/launch_gui_probe.py probe_gui_soak.py --timeout 1800
    python tools/soak/judge.py test-results/soak/lights --moonray <runtime> --xpu2 <runtime-xpu2>

Isolation. A light lights the whole grid, so every light cell is a walled box: four walls (WALL high, a little inside the
cell's edge, zero thickness so the camera straight above sees them edge-on) round its tile, and its light inside, below
the walls' tops. A straight ray from a light below the tops cannot reach a neighbour's floor, and light bounced inside
leaves only upward, into the environment. Walls are plain geometry every engine traces alike, so the crops do not
depend on a feature under test (light linking or falloff would: a broken link would light the neighbours and make
their toggles pass falsely). What walls cannot hold, has frames of its own: lights with no shadows (which pass through
walls), the sun and distant lights, and the environment (they light everything), each a grid.frame_case against a
baseline, with only a few unwalled stage cells shown. The environment is hidden from the camera (Visible to Camera off,
still lighting), so the background of a whole-picture frame is black and adds nothing to the judge's ratio: a
whole-picture change is then the change of what is shown. The default sun is keyed off on every frame but its own.

Frames:
  - 1, 2: toggles, a walled cell each. Modo lights (point, spot, area, ellipse shape, photometric, mesh light, Visible
    to Camera) by Radiance 0 -> on; MoonRay light items (Sphere, Spot, Rect, Disk, Cylinder, MeshLight) by On;
    their visible_in_camera, diffuse, glossy and mirror lobes; MoonRay light filters (Intensity, Decay, Rod,
    BarnDoor, Cookie_v2), each filter's On keyed;
  - 3: series: Modo radiance, colour, point radius (soft shadows), area size, spot cone and soft edge, IES profiles;
    MoonRay exposure, colour, sphere radius, spot outer/inner cone and falloff, rect spread, disk radius;
  - 4: 'against' pairs (settings that are not channels: the Render item's Light Links, Emitters and Volumes):
    native emitter kind (Disk, Cylinder), the light's intensity/rod/barn/cookie/ramp/decay filters, min/max shadow
    distance, an object's light links (own light out, second light out, a MoonRay light out), shadow exclusion,
    Casts Shadows off, an IES profile against none;
  - 10-19: sun: off (baseline: the environment alone), on, radiance, spread (soft shadows), direction, physical
    (Sun Position), haze, low elevation; MoonRay DistantLight and its angular extent;
  - 30-32: environment radiance and colour, a MoonRay EnvLight replacing it;
  - 33, 44-47: a Modo Dome Light: on, radiance, colour, Visible to Camera, a Spherical HDRI on it (MOONRAY_SOAK_HDRI);
  - 34-42: the EnvLight's intensity, exposure, colour, visible in camera, replacing off, diffuse lobe off; an EnvLight
    with an HDRI, turned, desaturated.
Group 'gaps' (off unless named; what the kit does not convert today, each expected to fail): Modo's Cylinder light, a light's Shadow Type None (frames 20 sun, 21/22 spot), and the light material's Affect Diffuse / Specular.

Captures are configured as a render's are (scene_setup.configure: the Render item's settings, its 'production' among
them, which grid.capture leaves out); path 'form' only. MOONRAY_SOAK_GROUPS: modo,entities,converted,filters,links,sun,
environment[,gaps]. 'converted': Modo lights made MoonRay lights by Convert to MoonRay Light."""
import math
import os
import pathlib
import sys
import traceback

sys.path.insert(0, str(pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\tools\soak')))
sys.path.insert(0, str(pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\tools')))
import grid  # noqa: E402
import json  # noqa: E402
import lx  # noqa: E402
import modo  # noqa: E402
from PySide2 import QtGui  # noqa: E402

GROUPS = 'modo,entities,converted,filters,links,sun,environment'
WALL = 2.2                      # wall height; every light and its size stays below it
SIDE = (-0.45, 1.5, -0.45)      # beside and above the ball: its shadow falls across the tile
HIGH = (-0.45, 1.65, -0.45)     # a light the camera is to see (radius 0.3, top under the walls)
TOP = (0.0, 1.85, 0.0)          # over the ball: spots, areas, discs
BALL = (0.0, 0.62, 0.0)
DOWN = (-90.0, 0.0, 0.0)        # a light's -Z turned to -Y (tools/probe_cl_ies_lights.py; MoonRay items: assumed alike)
UP = (90.0, 0.0, 0.0)
ANGLES = ('cone', 'edge', 'spread', 'elevation', 'azimuth')   # Modo channels in radians, written here in degrees
COLOURS = {'white': (1.0, 1.0, 1.0), 'orange': (1.0, 0.45, 0.1), 'blue': (0.15, 0.35, 1.0)}

BASE = {'diffAmt': 0.8, 'diffCol.R': 0.5, 'diffCol.G': 0.5, 'diffCol.B': 0.5, 'specAmt': 0.0, 'reflAmt': 0.0, 'tranAmt': 0.0,
        'subsAmt': 0.0, 'coatAmt': 0.0, 'radiance': 0.0, 'rough': 0.4}
GLOSSY = {'diffAmt': 0.2, 'specAmt': 0.8, 'rough': 0.1}
# Specular as much as Reflection: under Match Specular (Modo's default) the reflection is the specular's, so a mirror of
# Specular 0 reflected nothing in every engine and the mirror lobe cell stayed black (soak lights, 2026-12-01).
MIRROR = {'diffAmt': 0.0, 'specAmt': 1.0, 'reflAmt': 1.0, 'rough': 0.0}

# MoonRay light items: what each starts with here (entities.STARTING's sizes; intensities set, not the preference's).
DW = {'SphereLight': {'intensity': 50.0, 'radius': 0.1}, 'SpotLight': {'intensity': 50.0, 'lens_radius': 0.05},
      'RectLight': {'intensity': 50.0, 'width': 0.8, 'height': 0.8}, 'DiskLight': {'intensity': 50.0, 'radius': 0.4},
      'CylinderLight': {'intensity': 50.0, 'radius': 0.05, 'height': 0.8}, 'MeshLight': {'intensity': 10.0}}

# Toggles, frames 1 -> 2: name, light type, where, turn, channels, keyed {channel: (frame 1, frame 2)}, ball material.
MODO_TOGGLES = [
    ('point', 'pointLight', SIDE, DOWN, {'radius': 0.05}, {'radiance': (0.0, 4.0)}, None),
    ('spot', 'spotLight', TOP, DOWN, {'cone': 35.0, 'edge': 5.0}, {'radiance': (0.0, 4.0)}, None),
    ('area', 'areaLight', TOP, DOWN, {'size': 0.8}, {'radiance': (0.0, 2.0)}, None),
    # Large, so its corners (where a rectangle and an ellipse differ) light the tile: at 1.2 the shape changed 0.5%.
    # And at 2.2 too (round 12: the engines keep a light's power whatever its shape): a mirror tile shows its outline.
    ('area_ellipse', 'areaLight', TOP, DOWN, {'size': 1.2, 'radiance': 2.0}, {'shape': ('rectangle', 'ellipse')}, MIRROR),
    ('photometric', 'photometryLight', TOP, DOWN, {'ies': 'down'}, {'radiance': (0.0, 2.0)}, None),
    # visCam: verified on areaLight (tools/probe_cl_light_convert.py); host.py reads it on every light, but a point
    # light's having it is UNVERIFIED.
    ('point_camera', 'pointLight', HIGH, DOWN, {'radius': 0.3, 'radiance': 1.0}, {'visCam': (0, 1)}, None),
    ('area_camera', 'areaLight', TOP, UP, {'size': 0.8, 'radiance': 2.0}, {'visCam': (0, 1)}, None),
]
GAP_TOGGLES = [
    # Modo's Cylinder light: host.py skips it ('Skipped unsupported light'). Its 'radiance' is UNVERIFIED.
    ('cylinder_modo', 'cylinderLight', SIDE, DOWN, {}, {'radiance': (0.0, 4.0)}, None),
    # The light material's Affect Diffuse / Affect Specular: channel names 'diffuse' / 'specular' UNVERIFIED (the kit
    # reads only lightCol and enable on a light material).
    ('affect_diffuse', 'pointLight', SIDE, DOWN, {'radiance': 4.0}, {'material:diffuse': (1.0, 0.0)}, None),
    ('affect_specular', 'pointLight', SIDE, DOWN, {'radiance': 4.0}, {'material:specular': (1.0, 0.0)}, GLOSSY),
]
DW_TOGGLES = [
    ('dw_sphere', 'SphereLight', SIDE, DOWN, {}, {'on': (False, True)}, None),
    ('dw_spot', 'SpotLight', TOP, DOWN, {'outer_cone_angle': 50.0, 'inner_cone_angle': 30.0}, {'on': (False, True)}, None),
    ('dw_rect', 'RectLight', TOP, DOWN, {}, {'on': (False, True)}, None),
    ('dw_disk', 'DiskLight', TOP, DOWN, {}, {'on': (False, True)}, None),
    ('dw_cylinder', 'CylinderLight', SIDE, DOWN, {}, {'on': (False, True)}, None),
    # MoonRay's numbers (0 force off, 1 force on): the entity's popup channel stores the integer, so takes no name.
    ('dw_sphere_camera', 'SphereLight', HIGH, DOWN, {'radius': 0.3, 'intensity': 20.0},
     {'visible_in_camera': (0, 1)}, None),
    ('dw_diffuse_lobe', 'SphereLight', SIDE, DOWN, {}, {'visible_diffuse_reflection': (False, True)}, None),
    ('dw_glossy_lobe', 'SphereLight', SIDE, DOWN, {'radius': 0.2}, {'visible_glossy_reflection': (False, True)}, GLOSSY),
    ('dw_mirror_lobe', 'SphereLight', SIDE, DOWN, {'radius': 0.3}, {'visible_mirror_reflection': (False, True)}, MIRROR),
]
# Light filter items toggled by their On: name, filter class, where it stands, its values, the light it is on.
# The values are chosen to show; MoonRay's meaning of the rod's and barn doors' sizes is not checked here.
FILTER_TOGGLES = [
    ('filter_intensity', 'IntensityLightFilter', 'light', {'intensity': 0.2}, 'SphereLight'),
    ('filter_decay', 'DecayLightFilter', 'light', {'falloff_far': True, 'far_start': 0.5, 'far_end': 1.6}, 'SphereLight'),
    ('filter_rod', 'RodLightFilter', 'ball', {'width': 1.0, 'height': 1.0, 'depth': 1.0, 'edge': 0.1}, 'SphereLight'),
    # An opening narrower than the spot's cone (projector_width / height: the frustum's width at distance 1; size_top and
    # size_left add to it): the doors' 1 x 1 opening and 0.4 more cut 0.4% of the spot's light on the tile.
    # MoonRay measures the opening at projector_focal_distance, 30 by default: at 0.3 there it changed 0.4% (round 12).
    ('filter_barn', 'BarnDoorLightFilter', 'light', {'projector_focal_distance': 1.0, 'projector_width': 0.3,
                                                     'projector_height': 0.3, 'edge': 0.05}, 'SpotLight'),
    ('filter_cookie', 'CookieLightFilter_v2', 'light', {'texture': 'cookie'}, 'SpotLight'),
]
SPOT_FOR_FILTERS = {'outer_cone_angle': 60.0, 'inner_cone_angle': 40.0}

# Modo lights made MoonRay lights by Convert to MoonRay Light (light_convert.convert: the package added to the Modo
# light itself): name, Modo kind, where, turn, Modo channels, then keyed on the MoonRay side. Toggled by the package's On,
# so the cell shows the converted light lights as MoonRay's own; a series of the Modo light's own size channel follows.
CONVERTED_TOGGLES = [
    ('conv_point', 'pointLight', SIDE, DOWN, {'radiance': 4.0, 'radius': 0.1}, {'on': (False, True)}),
    ('conv_spot', 'spotLight', TOP, DOWN, {'radiance': 4.0, 'cone': 35.0, 'edge': 5.0}, {'on': (False, True)}),
    ('conv_area', 'areaLight', TOP, DOWN, {'radiance': 2.0, 'size': 0.8}, {'on': (False, True)}),
    ('conv_ellipse', 'areaLight', TOP, DOWN, {'radiance': 2.0, 'size': 0.8, 'shape': 'ellipse'}, {'on': (False, True)}),
    ('conv_cylinder', 'cylinderLight', SIDE, DOWN, {'radiance': 4.0}, {'on': (False, True)}),
    ('conv_point_exposure', 'pointLight', SIDE, DOWN, {'radiance': 4.0, 'radius': 0.1}, {'exposure': (-2.0, 1.0)}),
    ('conv_point_colour', 'pointLight', SIDE, DOWN, {'radiance': 4.0, 'radius': 0.1}, {'color': ('white', 'blue')}),
]
# Frame 3: a converted light's size from the Modo light's own channels (as MODO_SERIES sets them), after converting.
CONVERTED_SERIES = [
    ('conv_point_radius', 'pointLight', SIDE, DOWN, {'radiance': 4.0}, 'radius', [0.02, 0.2, 0.45]),
    ('conv_area_size', 'areaLight', TOP, DOWN, {'radiance': 2.0}, 'size', [0.3, 0.8, 1.6]),
    ('conv_spot_cone', 'spotLight', TOP, DOWN, {'radiance': 4.0, 'edge': 0.0}, 'cone', [12.0, 25.0, 45.0]),
    ('conv_spot_edge', 'spotLight', TOP, DOWN, {'radiance': 4.0, 'cone': 35.0}, 'edge', [0.0, 8.0, 16.0]),
]

# Series, frame 3: name, light type, where, turn, channels, the channel, values.
MODO_SERIES = [
    ('point_radiance', 'pointLight', SIDE, DOWN, {'radius': 0.05}, 'radiance', [1.0, 4.0, 16.0]),
    ('point_colour', 'pointLight', SIDE, DOWN, {'radiance': 4.0}, 'colour', ['white', 'orange', 'blue']),
    ('point_radius', 'pointLight', SIDE, DOWN, {'radiance': 4.0}, 'radius', [0.02, 0.2, 0.45]),
    ('area_size', 'areaLight', TOP, DOWN, {'radiance': 2.0}, 'size', [0.3, 0.8, 1.6]),
    ('spot_cone', 'spotLight', TOP, DOWN, {'radiance': 4.0, 'edge': 0.0}, 'cone', [12.0, 25.0, 45.0]),
    ('spot_edge', 'spotLight', TOP, DOWN, {'radiance': 4.0, 'cone': 35.0}, 'edge', [0.0, 8.0, 16.0]),
    ('ies_profile', 'photometryLight', TOP, DOWN, {'radiance': 2.0}, 'ies', ['down', 'asym', 'quad']),
]
DW_SERIES = [
    ('dw_exposure', 'SphereLight', SIDE, DOWN, {}, 'exposure', [-2.0, 0.0, 2.0]),
    ('dw_colour', 'SphereLight', SIDE, DOWN, {}, 'color', ['white', 'orange', 'blue']),
    ('dw_sphere_radius', 'SphereLight', SIDE, DOWN, {}, 'radius', [0.02, 0.2, 0.45]),
    ('dw_spot_outer', 'SpotLight', TOP, DOWN, {'inner_cone_angle': 5.0}, 'outer_cone_angle', [15.0, 35.0, 70.0]),
    ('dw_spot_inner', 'SpotLight', TOP, DOWN, {'outer_cone_angle': 60.0}, 'inner_cone_angle', [0.0, 25.0, 55.0]),
    ('dw_spot_falloff', 'SpotLight', TOP, DOWN, {'outer_cone_angle': 60.0, 'inner_cone_angle': 10.0}, 'angle_falloff_type',
     ['off', 'linear', 'ease_in_out']),
    ('dw_rect_spread', 'RectLight', TOP, DOWN, {}, 'spread', [0.1, 0.5, 1.0]),
    ('dw_disk_radius', 'DiskLight', TOP, DOWN, {}, 'radius', [0.1, 0.3, 0.6]),
]

# Frame 4: the plain cells others are judged against, each its lights: (engine, type, where, turn, channels).
PLAINS = {
    'plain_point': [('modo', 'pointLight', SIDE, DOWN, {'radiance': 4.0, 'radius': 0.3})],
    'plain_spot': [('modo', 'spotLight', TOP, DOWN, {'radiance': 4.0, 'cone': 35.0, 'edge': 5.0})],
    'plain_photometric': [('modo', 'photometryLight', TOP, DOWN, {'radiance': 2.0})],
    'plain_dw_sphere': [('dw', 'SphereLight', SIDE, DOWN, {})],
    'plain_two_lights': [('modo', 'pointLight', SIDE, DOWN, {'radiance': 4.0, 'radius': 0.1}),
                         ('modo', 'pointLight', (0.45, 1.5, 0.45), DOWN, {'radiance': 4.0, 'radius': 0.1, 'colour': 'blue'})],
}
OWN = '<own light>'   # the cell's first light, in an object's light lists
# name, plain, {'light': the first light's Lighting controls, 'objects': the ball's Object controls, 'channels': the
# first light's channels over the plain's}, group. Keys as production_dialog.py and lighting.py have them.
AGAINST = [
    ('kind_disk', 'plain_point', {'light': {'kind': 'DiskLight'}}, 'links'),
    ('kind_cylinder', 'plain_point', {'light': {'kind': 'CylinderLight'}}, 'links'),
    ('max_shadow_distance', 'plain_point', {'light': {'max_shadow_distance': 0.5}}, 'links'),
    ('min_shadow_distance', 'plain_point', {'light': {'min_shadow_distance': 2.5}}, 'links'),
    ('link_own_light_out', 'plain_point', {'objects': {'link_enabled': True, 'lights': ['__environment__']}}, 'links'),
    ('link_second_light_out', 'plain_two_lights', {'objects': {'link_enabled': True, 'lights': [OWN, '__environment__']}}, 'links'),
    ('link_dw_light_out', 'plain_dw_sphere', {'objects': {'link_enabled': True, 'lights': ['__environment__']}}, 'links'),
    ('shadow_exclude_own', 'plain_point', {'objects': {'shadow_exclude': [OWN]}}, 'links'),
    ('cast_shadows_off', 'plain_point', {'objects': {'cast_shadows': False}}, 'links'),
    ('modo_filter_intensity', 'plain_spot', {'light': {'filter_enabled': True, 'filter_intensity': 0.25}}, 'filters'),
    ('modo_filter_rod', 'plain_spot', {'light': {'rod_enabled': True, 'rod_width': 1.4, 'rod_height': 1.4, 'rod_depth': 1.4,
                                                 'rod_edge': 0.1, 'rod_density': 1.0, 'rod_color': [0.0, 0.0, 0.0]}}, 'filters'),
    ('modo_filter_barn', 'plain_spot', {'light': {'barn_enabled': True, 'barn_top': 0.5, 'barn_left': 0.5, 'barn_edge': 0.05}}, 'filters'),
    ('modo_filter_cookie', 'plain_spot', {'light': {'cookie_file': 'cookie', 'cookie_focal': 30.0, 'cookie_aperture': 24.0}}, 'filters'),
    ('modo_filter_ramp', 'plain_spot', {'light': {'ramp_enabled': True, 'ramp_start': 0.0, 'ramp_end': 2.5,
                                                  'ramp_color0': [1.0, 1.0, 1.0], 'ramp_color1': [1.0, 0.0, 0.0]}}, 'filters'),
    ('modo_filter_decay', 'plain_spot', {'light': {'decay_enabled': True, 'near_start': 0.0, 'near_end': 0.0,
                                                   'far_start': 0.8, 'far_end': 2.0}}, 'filters'),
    ('ies_against_none', 'plain_photometric', {'channels': {'ies': 'down'}}, 'modo'),
]
PRODUCTION = {'lights': {}, 'objects': {}}
GLOBAL_KEYS = []    # (item, channel, default, {frame: value}): keyed on every frame once all frames are known


# -- files ------------------------------------------------------------------------------------------------------------
def files(g):
    """tools/make_test_ies.py's profiles (down, asym, up, quad) and a cookie: a bold checker with a bar across it."""
    import make_test_ies
    saved = sys.argv
    sys.argv = ['make_test_ies.py', str(g.out)]
    try:
        make_test_ies.main()
    finally:
        sys.argv = saved
    g.ies = {name: g.out / (name + '.ies') for name in ('down', 'asym', 'up', 'quad')}
    cookie = QtGui.QImage(128, 128, QtGui.QImage.Format_RGB32)
    for y in range(128):
        for x in range(128):
            v = 255 if (x // 32 + y // 32) % 2 else 0
            if 56 < y < 72:
                v = 255
            cookie.setPixelColor(x, y, QtGui.QColor(v, v, v))
    g.cookie = g.out / 'soak_cookie.png'
    cookie.save(str(g.cookie))


def resolve(g, value):
    return str(g.cookie) if value == 'cookie' else value


# -- cells ------------------------------------------------------------------------------------------------------------
def base(cell, extra=None):
    for k, v in dict(BASE, **(extra or {})).items():
        grid.set_channel(cell.material, k, v, cell.errors)


def walls(g, c):
    """Four walls round the cell's tile, its own mesh among the cell's items (hidden outside its frames)."""
    cx, cz = c.centre
    h = g.spacing * 0.48
    corners = [(cx - h, cz - h), (cx + h, cz - h), (cx + h, cz + h), (cx - h, cz + h)]
    quads = [[((x0, 0.0, z0), (0, 0)), ((x1, 0.0, z1), (1, 0)), ((x1, WALL, z1), (1, 1)), ((x0, WALL, z0), (0, 1))]
             for (x0, z0), (x1, z1) in zip(corners, corners[1:] + corners[:1])]
    c.items.append(g.mesh('soak_walls_' + c.name, quads))


def dress(g, c, ball=None, walled=True):
    c.mesh = c.items[0] if c.items else None   # the ball and tile: the object an Object control is for
    if c.material is not None:
        base(c, ball)
    if walled:
        try:
            walls(g, c)
        except Exception:
            c.errors.append('walls: ' + traceback.format_exc(limit=2))
    return c


def lit_cell(g, name, frames, check, group, meta, ball=None):
    return dress(g, g.cell(name, frames=frames, check=check, group=group, meta=meta), ball)


def place(item, at, turn):
    locator = modo.LocatorSuperType(item)
    locator.position.set(tuple(float(v) for v in at))
    locator.rotation.set(tuple(math.radians(v) for v in turn))    # radians, as tools/probe_cl_blob_shading.py


def set_value(item, name, value, errors):
    """A channel set; a string channel Modo's Python refuses, by item.channel (tools/probe_cl_ies_lights.py)."""
    try:
        item.channel(name).set(value)
        return True
    except Exception:
        try:
            lx.eval('item.channel {%s} {%s} item:{%s}' % (name, value, item.id))
            return True
        except Exception as e:  # noqa: BLE001
            errors.append('%s: %s' % (name, e))
            return False


# -- Modo lights ------------------------------------------------------------------------------------------------------
def light_material(light):
    return next((child for child in light.children() if child.type == 'lightMaterial'), None)


def modo_channels(g, light, key, value):
    """(item, channel, value) for one of this suite's keys on a Modo light."""
    if key == 'colour':
        return [(light_material(light), 'lightCol.' + axis, v) for axis, v in zip('RGB', COLOURS[value])]
    if key.startswith('material:'):
        return [(light_material(light), key.split(':', 1)[1], value)]
    if key == 'ies':
        return [(light, 'filename', str(g.ies[value]) if value else '')]
    if key == 'size':
        return [(light, 'width', value), (light, 'height', value)]
    if key in ANGLES:
        return [(light, key, math.radians(value))]
    return [(light, key, value)]


def modo_light(g, c, kind, at, turn, channels):
    """A Modo light of the kind, at the cell's centre plus at, among the cell's items."""
    cx, cz = c.centre if c is not None else (0.0, 0.0)
    # '!': no dialogs. A photometric light made by the command asks for its IES file in a file browser, which held the
    # capture until it was answered by hand (the lights soak, 2026-11-30); the profile is set below.
    lx.eval('!item.create %s' % kind)
    light = g.scene.selected[0]
    place(light, (cx + at[0], at[1], cz + at[2]), turn)
    for key, value in channels.items():
        for item, name, v in modo_channels(g, light, key, value):
            if item is None:
                (c.errors if c else g.report['errors']).append('%s: the light has no light material' % name)
            else:
                set_value(item, name, v, c.errors if c else g.report['errors'])
    if c is not None:
        c.items.append(light)
    return light


def converted_light(g, c, kind, at, turn, channels):
    """A Modo light made a MoonRay light as Convert to MoonRay Light makes it (light_convert.convert)."""
    from moonray_modo import light_convert
    light = modo_light(g, c, kind, at, turn, channels)
    item, failed = light_convert.convert(light)
    if failed:
        (c.errors if c else g.report['errors']).append('%s: could not set %s' % (light.name, ', '.join(failed)))
    return item


def key_modo(g, c, light, key, off, on):
    for (item, name, a), (_, _, b) in zip(modo_channels(g, light, key, off), modo_channels(g, light, key, on)):
        if item is None:
            c.errors.append('%s: the light has no light material' % name)
        else:
            grid.key_channel(g, item, name, {1: a, 2: b}, c.errors)


def modo_mesh_light(g, c, keyed):
    """Modo's Mesh Light: a panel above the ball facing down (tools/probe_cl_mesh_light_modo.py's winding) as its
    Prototype (light.mesh). The panel is a cell item, so shown on the cell's frames: a hidden Prototype gives no light."""
    cx, cz = c.centre
    s, y = 0.4, 1.9
    panel = g.mesh('soak_panel_' + c.name, [[((cx - s, y, cz - s), (0, 0)), ((cx + s, y, cz - s), (1, 0)),
                                             ((cx + s, y, cz + s), (1, 1)), ((cx - s, y, cz + s), (0, 1))]])
    c.items.append(panel)
    lx.eval('item.create meshLight')
    light = g.scene.selected[0]
    lx.eval('select.item {%s} set' % light.id)
    lx.eval('light.mesh mesh:{%s}' % panel.id)
    c.items.append(light)
    for key, (off, on) in keyed.items():
        key_modo(g, c, light, key, off, on)
    return light


# -- MoonRay light items ----------------------------------------------------------------------------------------------
def dw_channels(item, key, value):
    from moonray_modo import entities
    name = entities.CHANNEL_PREFIX + key
    if isinstance(value, str) and value in COLOURS:
        value = COLOURS[value]
    if key in entities.LOOK_KEYS and entities.class_of(item) in entities.MODO_LOOK:
        # The light's look is the Modo light's own controls (entities.modo_light_values).
        if key == 'visible_in_camera':
            return [(item, 'visCam', 1 if int(value) == 1 else 0)]
        if key == 'color':
            return [(entities.light_material(item), 'lightCol.' + axis, float(v)) for axis, v in zip('RGB', value)]
        raise ValueError('intensity is keyed as the Radiance of the Modo light: not in this suite')
    if isinstance(value, (list, tuple)):
        return [(item, name + suffix, float(v)) for suffix, v in zip(('.R', '.G', '.B'), value)]
    return [(item, name, value)]


def dw_item(g, c, name, at, turn, values, label=None):
    """A MoonRay item with its attributes (mr_<attribute> channels), made as the menu makes it (entities.make_item): a
    MoonRay light is the Modo light of its kind with the class's package (entities.NATIVE_LIGHTS), its size on the Modo
    light's own channels (set_modo_light_size), not on mr_ channels it no longer reads."""
    from moonray_modo import entities
    cx, cz = c.centre if c is not None else (0.0, 0.0)
    errors = c.errors if c is not None else g.report['errors']
    item = entities.make_item(g.scene, name, label or 'soak_%s_%s' % (c.name if c else 'scene', name))
    place(item, (cx + at[0], at[1], cz + at[2]), turn)
    size_keys = entities.native_size_keys(name)
    if size_keys:
        # With the kit's starting values (as the menu makes it) under what the cell gives.
        entities.set_modo_light_size(item, name, dict(entities.starting(name), **{k: list(COLOURS[v]) if isinstance(v, str) and v in COLOURS else resolve(g, v) for k, v in values.items() if k in size_keys}))
    for key, value in values.items():
        if key in size_keys:
            continue
        for target, channel, v in dw_channels(item, key, resolve(g, value)):
            set_value(target, channel, v, errors)
    if c is not None:
        c.items.append(item)
    return item


def dw_light(g, c, name, at, turn, values):
    return dw_item(g, c, name, at, turn, dict(DW.get(name, {}), **values))


def key_dw(g, c, item, key, off, on):
    for (target, channel, a), (_, _, b) in zip(dw_channels(item, key, off), dw_channels(item, key, on)):
        grid.key_channel(g, target, channel, {1: a, 2: b}, c.errors)


def dw_mesh_light(g, c):
    """A MoonRay MeshLight item naming a panel above the ball (entities.mesh_lights makes the panel emit), its On keyed."""
    from moonray_modo import entities
    cx, cz = c.centre
    s, y = 0.4, 1.9
    panel = g.mesh('soak_dwpanel_' + c.name, [[((cx - s, y, cz - s), (0, 0)), ((cx + s, y, cz - s), (1, 0)),
                                               ((cx + s, y, cz + s), (1, 1)), ((cx - s, y, cz + s), (0, 1))]])
    c.items.append(panel)
    light = dw_light(g, c, 'MeshLight', TOP, DOWN, {})
    set_value(light, entities.CHANNEL_PREFIX + 'geometry', panel.id, c.errors)
    key_dw(g, c, light, 'on', False, True)


def build_light(g, c, spec):
    engine, kind, at, turn, channels = spec
    if engine == 'modo':
        return modo_light(g, c, kind, at, turn, channels)
    return dw_light(g, c, kind, at, turn, channels)


# -- the cases --------------------------------------------------------------------------------------------------------
def toggles(g, groups):
    rows = (MODO_TOGGLES if 'modo' in groups else []) + (GAP_TOGGLES if 'gaps' in groups else [])
    for name, kind, at, turn, channels, keyed, ball in rows:
        meta = {'kind': kind, 'keyed': sorted(keyed)}
        if name == 'area_ellipse':
            # The shape shows along the light's outline in the mirror tile alone (0.7%, round 22): judged as an edge,
            # against the control cells' noise.
            meta['edges_only'] = True
        c = lit_cell(g, name, (1, 2), 'toggle', 'modo light', meta, ball)
        try:
            light = modo_light(g, c, kind, at, turn, channels)
            for key, (off, on) in keyed.items():
                key_modo(g, c, light, key, off, on)
        except Exception:
            c.errors.append(traceback.format_exc(limit=3))
    if 'modo' in groups:
        c = lit_cell(g, 'mesh_light', (1, 2), 'toggle', 'modo light', {'kind': 'meshLight', 'keyed': ['radiance']})
        try:
            modo_mesh_light(g, c, {'radiance': (0.0, 3.0)})
        except Exception:
            c.errors.append(traceback.format_exc(limit=3))
    if 'entities' in groups:
        for name, kind, at, turn, values, keyed, ball in DW_TOGGLES:
            c = lit_cell(g, name, (1, 2), 'toggle', 'moonray light', {'class': kind, 'keyed': sorted(keyed)}, ball)
            try:
                light = dw_light(g, c, kind, at, turn, values)
                for key, (off, on) in keyed.items():
                    key_dw(g, c, light, key, off, on)
            except Exception:
                c.errors.append(traceback.format_exc(limit=3))
        c = lit_cell(g, 'dw_mesh_light', (1, 2), 'toggle', 'moonray light', {'class': 'MeshLight', 'keyed': ['on']})
        try:
            dw_mesh_light(g, c)
        except Exception:
            c.errors.append(traceback.format_exc(limit=3))
    if 'converted' in groups:
        for name, kind, at, turn, channels, keyed in CONVERTED_TOGGLES:
            c = lit_cell(g, name, (1, 2), 'toggle', 'converted light', {'kind': kind, 'keyed': sorted(keyed)})
            try:
                light = converted_light(g, c, kind, at, turn, channels)
                for key, (off, on) in keyed.items():
                    key_dw(g, c, light, key, off, on)
            except Exception:
                c.errors.append(traceback.format_exc(limit=3))
    if 'filters' in groups:
        from moonray_modo import entities
        for name, kind, where, values, light_kind in FILTER_TOGGLES:
            c = lit_cell(g, name, (1, 2), 'toggle', 'light filter', {'class': kind, 'light': light_kind})
            try:
                at = SIDE if light_kind == 'SphereLight' else TOP
                light = dw_light(g, c, light_kind, at, DOWN, SPOT_FOR_FILTERS if light_kind == 'SpotLight' else {})
                stand, turn = (BALL, (0.0, 0.0, 0.0)) if where == 'ball' else (at, DOWN)
                light_filter = dw_item(g, c, kind, stand, turn, values)
                set_value(light, entities.CHANNEL_PREFIX + 'light_filters', light_filter.id, c.errors)
                key_dw(g, c, light_filter, 'on', False, True)
            except Exception:
                c.errors.append(traceback.format_exc(limit=3))


def series(g, groups):
    if 'modo' in groups:
        for name, kind, at, turn, channels, key, values in MODO_SERIES:
            for c, v in g.series(name, values, frame=3, group='modo series', meta={'kind': kind, 'key': key}):
                dress(g, c)
                try:
                    modo_light(g, c, kind, at, turn, dict(channels, **{key: v}))
                except Exception:
                    c.errors.append(traceback.format_exc(limit=3))
    if 'entities' in groups:
        for name, kind, at, turn, values, key, steps in DW_SERIES:
            for c, v in g.series(name, steps, frame=3, group='moonray series', meta={'class': kind, 'key': key}):
                dress(g, c)
                try:
                    dw_light(g, c, kind, at, turn, dict(values, **{key: v}))
                except Exception:
                    c.errors.append(traceback.format_exc(limit=3))
    if 'converted' in groups:
        for name, kind, at, turn, channels, key, values in CONVERTED_SERIES:
            for c, v in g.series(name, values, frame=3, group='converted series', meta={'kind': kind, 'key': key}):
                dress(g, c)
                try:
                    converted_light(g, c, kind, at, turn, dict(channels, **{key: v}))
                except Exception:
                    c.errors.append(traceback.format_exc(limit=3))


def against(g, groups):
    """Frame 4: Lighting and Object controls (not keyable), each cell against its plain twin."""
    made = {}
    for name, plain, spec, group in AGAINST:
        if group not in groups:
            continue
        if plain not in made:
            p = lit_cell(g, plain, (4,), 'renders', 'plain', {'lights': len(PLAINS[plain])})
            try:
                for light in PLAINS[plain]:
                    build_light(g, p, light)
            except Exception:
                p.errors.append(traceback.format_exc(limit=3))
            made[plain] = p
        c = lit_cell(g, name, (4,), 'against', group, {'against': plain, 'light': spec.get('light'), 'objects': spec.get('objects'),
                                                       'channels': spec.get('channels')})
        try:
            lights = [build_light(g, c, light) for light in PLAINS[plain]]
            first = lights[0]
            for key, value in (spec.get('channels') or {}).items():
                for item, channel, v in modo_channels(g, first, key, value):
                    set_value(item, channel, v, c.errors)
            if spec.get('light'):
                PRODUCTION['lights'][first.id] = {k: resolve(g, v) for k, v in spec['light'].items()}
            if spec.get('objects'):
                if c.mesh is None:
                    raise ValueError('no ball and tile mesh for the Object controls')
                PRODUCTION['objects'][c.mesh.id] = {k: [first.id if x == OWN else x for x in v] if isinstance(v, list) else v
                                                     for k, v in spec['objects'].items()}
        except Exception:
            c.errors.append(traceback.format_exc(limit=3))


def held(item, channel, overrides, default=None):
    """A channel keyed on every frame: overrides where given, else default (its present value when None)."""
    if default is None:
        default = item.channel(channel).get()
    GLOBAL_KEYS.append((item, channel, default, dict(overrides)))


def whole_pictures(g, groups):
    """Frames 10 and on: lights that reach every cell, each frame judged whole against its baseline."""
    scene = g.scene
    environment = next(iter(scene.items('environment')))
    layer = next(i for i in environment.children() if i.type == 'envMaterial')
    # Seen by no camera (environments.py's 'camera'), still lighting: a whole picture's background is black.
    grid.set_channel(environment, 'visCam', 0, g.report['errors'])
    shown = []
    sun_frames = {}
    if 'sun' in groups or 'environment' in groups:
        g.frame_case(10, 'sun off: the environment alone')
        shown.append(10)
    if 'sun' in groups:
        cases = [(11, 'sun on', 10), (12, 'sun radiance 8', 11), (13, 'sun spread 20 degrees', 11), (14, 'sun turned', 11),
                 (15, 'physical sun (Sun Position), elevation 40', 11), (16, 'physical sun, haze 6', 15),
                 (17, 'physical sun, elevation 15', 15), (18, 'MoonRay DistantLight, sun off', 10),
                 (19, 'MoonRay DistantLight angular extent 8', 18)]
        if 'gaps' in groups:
            cases.append((20, 'sun Shadow Type None (gap: not read)', 11))
        for f, label, base_frame in cases:
            g.frame_case(f, label, against=base_frame)
            shown.append(f)
        sun_frames = {f for f, _, _ in cases if f not in (18, 19)}
    if 'environment' in groups:
        cases = [(30, 'environment radiance 3', 10), (31, 'environment colour warm', 10), (32, 'MoonRay EnvLight replaces it', 10),
                 # A Modo Dome Light (rendered since 2026-12-15, host.dome_light) and each of its settings.
                 (33, "Modo Dome Light on", 10), (44, 'Dome Light radiance 3', 33), (45, 'Dome Light colour warm', 33),
                 (46, 'Dome Light Visible to Camera', 33), (47, 'Dome Light with a Spherical HDRI', 33),
                 # A MoonRay EnvLight's (dwEnvLight's) settings, against it replacing the environment (32).
                 (34, 'EnvLight intensity 3', 32), (35, 'EnvLight exposure +1', 32), (36, 'EnvLight colour blue', 32),
                 (37, 'EnvLight visible in camera', 32), (38, 'EnvLight not replacing Modo environment', 32),
                 (39, 'EnvLight diffuse lobe off', 32),
                 # A textured EnvLight, and its picture's placement and corrections.
                 (40, 'EnvLight with an HDRI', 10), (41, 'EnvLight HDRI turned 90 degrees', 40), (42, 'EnvLight saturation 0', 40)]
        for f, label, base_frame in cases:
            # The diffuse lobe off of the only light: a matte ball goes black, as it should (the glossy one stays lit).
            g.frame_case(f, label, against=base_frame, meta={'may_go_black': True} if f == 39 else None)
            shown.append(f)
    if shown:
        for name, ball in (('stage_matte', None), ('stage_glossy', GLOSSY)):
            dress(g, g.cell(name, frames=tuple(shown), check='renders', group='stage'), ball, walled=False)
    # The default sun: off on every frame but its own.
    if g.sun is None:
        g.report['errors'].append('no default sun in the scene')
    else:
        held(g.sun, 'render', {f: 'on' for f in sun_frames}, 'off')
        if 'sun' in groups:
            held(g.sun, 'radiance', {12: 8.0})
            held(g.sun, 'spread', {13: math.radians(20.0)})
            held(g.sun, 'sunPos', {15: True, 16: True, 17: True}, False)
            held(g.sun, 'elevation', {15: math.radians(40.0), 16: math.radians(40.0), 17: math.radians(15.0)}, math.radians(40.0))
            held(g.sun, 'azimuth', {}, math.radians(30.0))
            held(g.sun, 'haze', {16: 6.0})
            if 'gaps' in groups:
                held(g.sun, 'shadType', {20: 'none'})
            g.sun_turns = {14: (-30.0, 120.0, 0.0)}
            distant = dw_item(g, None, 'DistantLight', (0.0, 10.0, 0.0), (-50.0, 30.0, 0.0), {'intensity': 3.0}, 'soak_DistantLight')
            held(distant, 'render', {18: 'on', 19: 'on'}, 'off')
            from moonray_modo import entities
            # A MoonRay DistantLight is a Modo sun light: its angular extent is the sun's Spread (radians).
            held(distant, 'spread', {19: math.radians(8.0)}, math.radians(0.53))
    if 'environment' in groups:
        held(environment, 'radiance', {30: 3.0})
        for axis, v in zip('RGB', (0.45, 0.25, 0.1)):
            held(layer, 'zenColor.' + axis, {31: v}, 0.25)
        env = dw_item(g, None, 'EnvLight', (0.0, 0.0, 0.0), (0.0, 0.0, 0.0),
                      {'intensity': 1.0, 'color': [1.0, 0.6, 0.3], 'modo_replace_environment': True, 'visible_in_camera': 0},
                      'soak_EnvLight')
        env_frames = (32, 34, 35, 36, 37, 38, 39)
        held(env, 'render', {f: 'on' for f in env_frames}, 'off')
        held(env, 'mr_intensity', {34: 3.0}, 1.0)
        held(env, 'mr_exposure', {35: 1.0}, 0.0)
        for axis, warm, blue in zip('RGB', (1.0, 0.6, 0.3), (0.3, 0.5, 1.0)):
            held(env, 'mr_color.' + axis, {36: blue}, warm)
        held(env, 'mr_visible_in_camera', {37: 1}, 0)
        held(env, 'mr_modo_replace_environment', {38: 0}, 1)
        held(env, 'mr_visible_diffuse_reflection', {39: 0}, 1)
        # An HDRI on a second EnvLight (a picture's name is not keyed): its turn and saturation keyed.
        hdri = os.environ.get('MOONRAY_SOAK_HDRI', r'C:\Users\Raphael Tobar\Downloads\transfer-01a261ea\loc00184-22-8k.exr')
        pictured = dw_item(g, None, 'EnvLight', (0.0, 0.0, 0.0), (0.0, 0.0, 0.0),
                           {'intensity': 1.0, 'modo_replace_environment': True, 'visible_in_camera': 0, 'texture': hdri},
                           'soak_EnvLight_hdri')
        held(pictured, 'render', {40: 'on', 41: 'on', 42: 'on'}, 'off')
        held(pictured, 'mr_texture_rotation', {41: 90.0}, 0.0)
        held(pictured, 'mr_saturation.R', {42: 0.0}, 1.0)
        held(pictured, 'mr_saturation.G', {42: 0.0}, 1.0)
        held(pictured, 'mr_saturation.B', {42: 0.0}, 1.0)
        try:
            dome = modo_light(g, None, 'domeLight', (0.0, 5.0, 0.0), (0.0, 0.0, 0.0), {'radiance': 1.0})
            dome_frames = (33, 44, 45, 46, 47)
            held(dome, 'render', {f: 'on' for f in dome_frames}, 'off')
            held(dome, 'radiance', {44: 3.0}, 1.0)
            held(dome, 'visCam', {46: 1}, 0)
            material = next(c for c in dome.children() if c.type == 'lightMaterial')
            for axis, v in zip('RGB', (1.0, 0.6, 0.3)):
                held(material, 'lightCol.' + axis, {45: v}, 1.0)
            # Its picture: an Image Map of Light Color on it, laid Spherical (as tools/probe_gui_dome_light_tree.py).
            lx.eval('clip.addStill {%s}' % hdri)
            clip = [i for i in g.scene.items('videoStill') if i.channel('filename') is not None and str(i.channel('filename').get()).lower() == hdri.lower()][-1]
            lx.eval('select.item {%s} set' % material.id)
            before = {i.id for i in g.scene.items('imageMap')}
            lx.eval('!!texture.new clip:{%s}' % clip.id)
            picture = next(i for i in g.scene.items('imageMap') if i.id not in before)
            lx.eval('!!texture.parent {%s} 1 item:{%s}' % (dome.id, picture.id))
            lx.eval('item.channel effect lightColor item:{%s}' % picture.id)
            locator = next(i for i in picture.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator')
            lx.eval('item.channel projType spherical item:{%s}' % locator.id)
            # Along Y, as an HDRI is laid (texture.new made it along Z: tipped on its side, its sun near the pole of the
            # map baked from it, where every engine samples it differently).
            lx.eval('item.channel projAxis 1 item:{%s}' % locator.id)
            held(picture, 'enable', {47: 1}, 0)
        except Exception:
            g.report['errors'].append('dome light: ' + traceback.format_exc(limit=3))
    if 'gaps' in groups:
        # A spot's Shadow Type None ('none': tools/probe_cl_blob_shading.py): it passes through walls, so frames of its own.
        g.frame_case(21, 'spot with shadows')
        g.frame_case(22, 'spot Shadow Type None (gap: not read)', against=21)
        c = lit_cell(g, 'spot_shadow', (21, 22), 'renders', 'gaps', {'keyed': ['shadType']})
        try:
            light = modo_light(g, c, 'spotLight', SIDE, (-60.0, -45.0, 0.0), {'radiance': 4.0, 'cone': 40.0})
            grid.key_channel(g, light, 'shadType', {21: light.channel('shadType').get(), 22: 'none'}, c.errors)
        except Exception:
            c.errors.append(traceback.format_exc(limit=3))


def apply_held(g):
    for item, channel, default, overrides in GLOBAL_KEYS:
        try:
            for f in sorted(g.frames):
                value = overrides.get(f, default)
                # A channel of named choices (Render 'on'/'off') takes no keys by name, only its last value: every
                # whole-picture light (the EnvLight, the suns) was on in every frame, frame 4's grid of lights under
                # them too slow to finish. Keyed by its number.
                if isinstance(value, str):
                    value = grid.choice_number(item, channel, value)
                item.channel(channel).set(value, time=g.seconds(f), key=True)
        except Exception as e:  # noqa: BLE001
            g.report['errors'].append('%s %s keys: %s' % (getattr(item, 'name', '?'), channel, e))
    turns = getattr(g, 'sun_turns', None)
    if turns and g.sun is not None:
        rotation = modo.LocatorSuperType(g.sun).rotation
        try:
            for f in sorted(g.frames):
                # Rotation.set with time and key: UNVERIFIED in this kit (no probe keys a rotation).
                rotation.set(tuple(math.radians(v) for v in turns.get(f, (-50.0, 30.0, 0.0))), time=g.seconds(f), key=True)
        except Exception as e:  # noqa: BLE001
            g.report['errors'].append('sun rotation keys: %s' % e)


def write_production(g):
    """The Lighting and Object controls on the Render item's settings (as light_convert.retarget writes them)."""
    from moonray_modo import properties
    stored = properties.scene_settings()
    production = dict(stored.get('production') or {})
    for key in ('lights', 'objects'):
        merged = dict(production.get(key) or {})
        merged.update(PRODUCTION[key])
        production[key] = merged
    stored['production'] = production
    properties.write(g.scene.renderItem, stored)


def capture(g, path='form'):
    """grid.Grid.capture's, with each frame's snapshot configured as a render's is (scene_setup.configure), so the
    Render item's settings reach the scene: Light Links, Emitters and Volumes among them."""
    from moonray_modo import host, rdla, scene_setup
    if not hasattr(g, 'view'):
        g.hide_outside_frames()
        g.frame_camera()
    values = scene_setup.values()
    for f in sorted(g.frames):
        try:
            lx.eval('select.time %f' % g.seconds(f))
            snapshot = host.snapshot()
            scene_setup.configure(snapshot, values)
            stem = 'frame_%d__%s' % (f, path)
            w, h = g.resolution
            (g.out / (stem + '.rdla')).write_text(
                # The scene's own Pixel Samples (4: 16 a pixel), as the grid writes every other suite's: Grid.samples (16)
                # is read by MoonRay as the square root, 256 a pixel, which with 41 lights took 25 minutes a frame.
                rdla.scene_text(snapshot, w, h, values['samples'], 0.0, str(g.out / (stem + '_moonray.exr'))), encoding='utf-8')
            for key in [k for k in snapshot if k.startswith('_')]:
                snapshot.pop(key)
            (g.out / (stem + '.json')).write_text(json.dumps(snapshot, default=grid.plain))
            g.report['captured'].append({'frame': f, 'path': path, 'warnings': snapshot.get('warnings', [])[:40]})
        except Exception:
            g.report['errors'].append('frame %d %s: %s' % (f, path, traceback.format_exc(limit=4)))
    if path not in g.paths:
        g.paths.append(path)
    g.save()


def build(g, groups):
    files(g)
    toggles(g, groups)
    series(g, groups)
    against(g, groups)
    whole_pictures(g, groups)


g = grid.Grid('lights', columns=10)
try:
    groups = (os.environ.get('MOONRAY_SOAK_GROUPS') or GROUPS).split(',')
    build(g, groups)
    apply_held(g)
    write_production(g)
    capture(g)
except Exception:
    g.report['errors'].append(traceback.format_exc())
g.finish()
