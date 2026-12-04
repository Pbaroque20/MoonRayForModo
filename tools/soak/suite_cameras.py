# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Soak suite: MoonRay's cameras and their lens channels, and the two-way lens link (stage A, in a test Modo).

    $env:MOONRAY_SOAK_SUITE = 'cameras'; python tools/launch_gui_probe.py probe_gui_soak.py --timeout 1800
    python tools/soak/judge.py test-results/soak/cameras --moonray <runtime> --xpu2 <runtime-xpu2>

One grid (tools/soak/grid.py), every cell on every frame. The MoonRay cameras are Modo cameras with a MoonRay camera
package (entities.make_item, entities.camera_package): Perspective and Tilt-Shift with Modo's lens (mr_modo_lens on, as
a new one starts) and without, Orthographic with and without, Fisheye, Spherical and DomeMaster3D. Which one renders a
frame is keyed: mr_modo_render_camera on for that camera on that frame, off for every other (entities.render_camera
allows one); none on renders through the grid's Modo camera (frame 1, the reference, and the last frame, judged 'same').
The perspective kinds stand where the grid's camera stands, with its lens, so that one with Modo's lens, and one without
given the same lens in its mr_ channels, must render as frame 1 ('same'); every other case changes one lens, depth of
field, bokeh or stereo channel against its camera's base frame ('differs'). Fisheye, spherical and dome cameras stand
low over the grid, so their projections fill the picture; their base frames are judged against nothing.

The lens link (camera_link.py, lxserv/moonray_entities.py: a channel listener and moonray.entity.lensLink) needs no
render: on cameras that never render, each linked mr_ channel is set and the Modo channel read back, and the other way,
with moonray.entity.lensLink run at once (the listener runs it from a Qt timer, which a script does not yield to); each
check is in report.json 'link_checks' with pass or fail. The link follows only edits made while undo records: the undo
state is recorded with each check.

Frames are captured as suite_render_settings.py captures them (the scene's MoonRay settings configured), not by
grid.capture. Lens channels a case keys are keyed on each frame its camera renders, so Modo's curves never blend two
cases on a frame that is rendered."""
import math
import os
import pathlib
import sys
import traceback

sys.path.insert(0, str(pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\tools\soak')))
import grid  # noqa: E402
import lx  # noqa: E402

BASE = {'diffAmt': 0.8, 'diffCol.R': 0.5, 'diffCol.G': 0.5, 'diffCol.B': 0.5, 'specAmt': 0.0, 'reflAmt': 0.0, 'tranAmt': 0.0,
        'radiance': 0.0, 'rough': 0.4, 'metallic': 0.0}
CELLS = [
    ('diffuse', {}),
    ('red', {'diffCol.R': 0.8, 'diffCol.G': 0.1, 'diffCol.B': 0.1}),
    ('metal', {'metallic': 1.0, 'specAmt': 1.0, 'rough': 0.25}),
    ('mirror', {'reflAmt': 1.0, 'specAmt': 1.0, 'rough': 0.0, 'diffAmt': 0.0}),
    ('glass', {'tranAmt': 1.0, 'diffAmt': 0.0, 'specAmt': 0.04, 'rough': 0.0, 'refIndex': 1.5}),
    ('emitter', {'radiance': 30.0, 'lumiCol.R': 1.0, 'lumiCol.G': 0.8, 'lumiCol.B': 0.5, 'diffAmt': 0.2}),
    ('blue', {'diffCol.R': 0.1, 'diffCol.G': 0.2, 'diffCol.B': 0.8}),
    ('gloss', {'specAmt': 0.8, 'rough': 0.3}),
]
# The cameras: key, MoonRay class, Modo's lens (mr_modo_lens), where it stands ('grid': as the grid's camera, 'low':
# over the grid's middle at LOW of its width, looking down).
CAMERAS = [
    ('P_on', 'PerspectiveCamera', True, 'grid'),
    ('P_off', 'PerspectiveCamera', False, 'grid'),
    ('P_defaults', 'PerspectiveCamera', False, 'grid'),       # mr_ lens left at MoonRay's defaults (30 mm on 24 mm)
    ('T_plain', 'TiltShiftCamera', True, 'grid'),
    ('T_on', 'TiltShiftCamera', True, 'grid'),
    ('T_off', 'TiltShiftCamera', False, 'grid'),
    ('O_on', 'OrthographicCamera', True, 'grid'),
    ('O_off', 'OrthographicCamera', False, 'grid'),
    ('F', 'FisheyeCamera', None, 'low'),
    ('S', 'SphericalCamera', None, 'low'),
    ('D', 'DomeMaster3DCamera', None, 'low'),
]
LOW = 0.4
BASELINE = '-'
SKIP = {
    'mb_shutter_open / mb_shutter_close / mb_shutter_bias': 'nothing moves in the scene',
    'bokeh_image': 'needs an image file of a bokeh shape',
    'pixel_sample_map / interocular_distance_map_file_name': 'need map files',
    'medium_geometry / medium_material': 'need a medium item the camera stands in',
    'near / far (other kinds)': 'checked on the perspective camera without Modo lens',
    'Modo Edge Weighting (irisBias)': 'not followed by the kit (host.py says so)',
}


def cases(lens):
    """(name, camera, {channel: value}, against, judge): channels are the camera item's, mr_ ones or Modo's own; each
    case lists every channel it needs (its camera's base frame has none). lens: the grid camera's focal (m), film (m),
    width (scene units)."""
    f, film, width = lens['focal'], lens['film'], lens['width']
    mr_dof = {'mr_dof': True, 'mr_dof_aperture': 1.4, 'mr_dof_focus_distance': 100.0}
    bokeh5 = dict(mr_dof, mr_bokeh=True, mr_bokeh_sides=5)
    modo_dof = {'dof': True, 'fStop': 1.4, 'focusDist': 100.0}
    right = {'mr_stereo_view': 2}
    return [
        # Perspective, Modo's lens: what renders is the Modo camera's lens (camera_convert.lens).
        ('p_on', 'P_on', {}, None, 'same'),
        ('p_on_focal', 'P_on', {'focalLen': f * 1.5}, 'p_on', 'differs'),
        ('p_on_dof', 'P_on', modo_dof, 'p_on', 'differs'),
        ('p_on_dof_f4', 'P_on', dict(modo_dof, fStop=4.0), 'p_on_dof', 'differs'),
        ('p_on_dof_focus', 'P_on', dict(modo_dof, focusDist=150.0), 'p_on_dof', 'differs'),
        ('p_on_blades5', 'P_on', dict(modo_dof, irisBlades=5), 'p_on_dof', 'differs'),
        ('p_on_iris_rotation', 'P_on', dict(modo_dof, irisBlades=5, irisRot=math.radians(20.0)), 'p_on_blades5', 'differs'),
        ('p_on_stereo_left', 'P_on', {'stereo': True, 'stereoEye': 'left', 'ioDist': 6.0}, 'p_on', 'differs'),
        ('p_on_stereo_right', 'P_on', {'stereo': True, 'stereoEye': 'right', 'ioDist': 6.0}, 'p_on_stereo_left', 'differs'),
        ('p_on_convergence', 'P_on', {'stereo': True, 'stereoEye': 'right', 'ioDist': 6.0, 'convDist': 50.0}, 'p_on_stereo_right', 'differs'),
        # mr_modo_lens off: the mr_ lens renders. P_defaults, never given a lens, against P_on: the switch decides which.
        ('p_defaults_off', 'P_defaults', {}, 'p_on', 'differs'),
        ('p_off', 'P_off', {}, None, 'same'),
        ('p_off_focal', 'P_off', {'mr_focal': f * 1000 * 1.5}, 'p_off', 'differs'),
        ('p_off_film', 'P_off', {'mr_film_width_aperture': film * 1000 * 0.7}, 'p_off', 'differs'),
        ('p_off_h_offset', 'P_off', {'mr_horizontal_film_offset': film * 1000 * 0.1}, 'p_off', 'differs'),
        ('p_off_v_offset', 'P_off', {'mr_vertical_film_offset': film * 1000 * 0.1}, 'p_off', 'differs'),
        ('p_off_pixel_aspect', 'P_off', {'mr_pixel_aspect_ratio': 1.5}, 'p_off', 'differs'),
        ('p_off_dof', 'P_off', mr_dof, 'p_off', 'differs'),
        ('p_off_dof_f4', 'P_off', dict(mr_dof, mr_dof_aperture=4.0), 'p_off_dof', 'differs'),
        ('p_off_dof_focus', 'P_off', dict(mr_dof, mr_dof_focus_distance=150.0), 'p_off_dof', 'differs'),
        ('p_off_bokeh5', 'P_off', bokeh5, 'p_off_dof', 'differs'),
        ('p_off_bokeh3', 'P_off', dict(bokeh5, mr_bokeh_sides=3), 'p_off_bokeh5', 'differs'),
        ('p_off_bokeh_angle', 'P_off', dict(bokeh5, mr_bokeh_sides=3, mr_bokeh_angle=30.0), 'p_off_bokeh3', 'differs'),
        ('p_off_bokeh_weight', 'P_off', dict(bokeh5, mr_bokeh_weight_location=1.0, mr_bokeh_weight_strength=1.0), 'p_off_bokeh5', 'differs'),
        ('p_off_stereo_left', 'P_off', {'mr_stereo_view': 1}, 'p_off', 'differs'),
        ('p_off_stereo_right', 'P_off', right, 'p_off_stereo_left', 'differs'),
        ('p_off_interocular', 'P_off', dict(right, mr_stereo_interocular_distance=20.0), 'p_off_stereo_right', 'differs'),
        ('p_off_convergence', 'P_off', dict(right, mr_stereo_convergence_distance=50.0), 'p_off_stereo_right', 'differs'),
        ('p_off_near', 'P_off', {'mr_near': 199.0}, 'p_off', 'differs'),       # cuts the balls' tops (the camera is 200 up)
        ('p_off_far', 'P_off', {'mr_far': 199.5}, 'p_off', 'differs'),         # cuts the floor
        # Tilt-shift: with no tilt, a perspective camera; its tilt shows with depth of field (focused on the floor).
        ('t_plain', 'T_plain', {}, None, 'same'),
        ('t_dof', 'T_on', {'dof': True, 'fStop': 1.4, 'focusDist': 200.0}, 't_plain', 'differs'),
        ('t_tilt', 'T_on', {'dof': True, 'fStop': 1.4, 'focusDist': 200.0, 'mr_lens_tilt': 1.0}, 't_dof', 'differs'),
        ('t_tilt_direction', 'T_on', {'dof': True, 'fStop': 1.4, 'focusDist': 200.0, 'mr_lens_tilt': 1.0, 'mr_tilt_direction': 90.0},
         't_tilt', 'differs'),
        ('t_shift', 'T_on', {'offsetX': film * 0.1}, 't_plain', 'differs'),     # Modo's film offset is the shift (metres)
        ('t_off_focal', 'T_off', {'mr_focal': f * 1000 * 1.5}, 't_plain', 'differs'),
        # Orthographic: from 200 up through a long lens the perspective view is nearly orthographic, so its base is judged
        # against nothing. With Modo's lens its width is film x Focus Distance / focal (camera.ortho_width).
        ('o_on', 'O_on', {}, BASELINE, 'differs'),
        ('o_on_focus', 'O_on', {'focusDist': 120.0}, 'o_on', 'differs'),
        ('o_off', 'O_off', {}, 'o_on', 'same'),
        ('o_off_width', 'O_off', {'mr_film_width_aperture': width * 0.6}, 'o_off', 'differs'),
        ('o_off_h_offset', 'O_off', {'mr_horizontal_film_offset': width * 0.1}, 'o_off', 'differs'),
        ('o_off_pixel_aspect', 'O_off', {'mr_pixel_aspect_ratio': 1.5}, 'o_off', 'differs'),
        ('o_off_dof', 'O_off', {'mr_dof': True, 'mr_dof_aperture': 1.4, 'mr_dof_focus_distance': 100.0}, 'o_off', 'differs'),
        # Fisheye (choices: entities.channels, mr_mapping and mr_format).
        ('f', 'F', {}, BASELINE, 'differs'),
        ('f_equidistant', 'F', {'mr_mapping': 1}, 'f', 'differs'),
        ('f_equisolid', 'F', {'mr_mapping': 2}, 'f', 'differs'),
        ('f_orthographic', 'F', {'mr_mapping': 3}, 'f', 'differs'),
        ('f_cropped', 'F', {'mr_format': 1}, 'f', 'differs'),
        ('f_diagonal', 'F', {'mr_format': 2}, 'f', 'differs'),
        ('f_fov_120', 'F', {'mr_fov': 120.0}, 'f', 'differs'),
        ('f_zoom_2', 'F', {'mr_zoom': 2.0}, 'f', 'differs'),
        # Spherical.
        ('s', 'S', {}, BASELINE, 'differs'),
        ('s_longitude', 'S', {'mr_min_longitude': -90.0, 'mr_max_longitude': 90.0}, 's', 'differs'),
        ('s_latitude', 'S', {'mr_min_latitude': -45.0, 'mr_max_latitude': 45.0}, 's', 'differs'),
        ('s_inside_out', 'S', {'mr_inside_out': True}, 's', 'differs'),
        ('s_offset_radius', 'S', {'mr_offset_radius': 1.0}, 's', 'differs'),
        ('s_latitude_zoom', 'S', {'mr_latitude_zoom_offset': 0.2}, 's', 'differs'),
        ('s_longitude_zoom', 'S', {'mr_longitude_zoom_offset': 0.2}, 's', 'differs'),
        ('s_focal', 'S', {'mr_focal': 60.0}, 's', 'differs'),                   # may be redundant: flagged if so
        # DomeMaster3D.
        ('d', 'D', {}, BASELINE, 'differs'),
        ('d_fov_horizontal', 'D', {'mr_FOV_horizontal_angle': 180.0}, 'd', 'differs'),
        ('d_fov_vertical', 'D', {'mr_FOV_vertical_angle': 90.0}, 'd', 'differs'),
        ('d_zenith', 'D', {'mr_zenith_mode': True}, 'd', 'differs'),
        ('d_flip_x', 'D', {'mr_flip_ray_x': True}, 'd', 'differs'),
        ('d_flip_y', 'D', {'mr_flip_ray_y': True}, 'd', 'differs'),
        ('d_stereo_left', 'D', {'mr_stereo_view': 1}, 'd', 'differs'),
        ('d_stereo_right', 'D', {'mr_stereo_view': 2}, 'd_stereo_left', 'differs'),
        ('d_interocular', 'D', {'mr_stereo_view': 2, 'mr_stereo_interocular_distance': 50.0}, 'd_stereo_right', 'differs'),
        ('d_convergence', 'D', {'mr_stereo_view': 2, 'mr_stereo_convergence_distance': 50.0}, 'd_stereo_right', 'differs'),
        ('d_head_tilt', 'D', {'mr_stereo_view': 2, 'mr_head_tilt_map': 0.0}, 'd_stereo_right', 'differs'),
        # Every mr_modo_render_camera off again: the grid's Modo camera.
        ('modo_again', None, {}, None, 'same'),
    ]


# The link checks: (MoonRay attribute, a value for the mr_ side, a value for the Modo side), each different from what
# a new camera holds (camera_link.LINKS converts between them).
LINK_VALUES = {'focal': (50.0, 0.085), 'dof': (True, False), 'dof_aperture': (2.8, 5.6), 'dof_focus_distance': (7.5, 12.0),
               'bokeh_sides': (6, 7), 'bokeh_angle': (30.0, math.radians(45.0)),
               'stereo_interocular_distance': (0.08, 0.1), 'stereo_convergence_distance': (3.0, 5.0)}


def argument(value):
    """A value as item.channel takes it (properties._argument)."""
    if isinstance(value, bool):
        return '1' if value else '0'
    if isinstance(value, float):
        return repr(value)
    return '{%s}' % value


# Modo's channels that take an edit only with their feature on ("This only applies when Depth of Field is enabled").
NEEDS = {'focusDist': 'dof', 'fStop': 'dof', 'irisBlades': 'dof', 'irisRot': 'dof', 'irisBias': 'dof',
         'ioDist': 'stereo', 'convDist': 'stereo'}


ANGLE_CHANNELS = ('irisRot',)


def edit(item, name, value):
    """An edit as an artist's (a command, so undo records it and the link's listener follows it), and the link run.
    A channel Modo locks without its feature has the feature switched on first, as an artist would."""
    if name in NEEDS:
        try:
            if not item.channel(NEEDS[name]).get():
                lx.eval('item.channel {%s} 1 item:{%s}' % (NEEDS[name], item.id))
                lx.eval('moonray.entity.lensLink')
        except Exception:  # noqa: BLE001
            pass
    # A command takes an angle channel in degrees, as the artist types it (it holds radians): irisRot set to 0.785 was
    # 0.785 degrees, and the link rightly wrote 0.785 to mr_bokeh_angle (the cameras soak, 2026-11-30).
    typed = math.degrees(value) if name in ANGLE_CHANNELS else value
    lx.eval('item.channel {%s} %s item:{%s}' % (name, argument(typed), item.id))
    flushed = ''
    try:
        lx.eval('moonray.entity.lensLink')
    except Exception as e:  # noqa: BLE001
        flushed = 'moonray.entity.lensLink: %s' % e
    try:
        from PySide2 import QtCore
        QtCore.QCoreApplication.processEvents()
    except Exception:
        pass
    return flushed


def check(g, item, label, set_name, value, read_name, expected, linked=True):
    from moonray_modo import camera_link
    record = {'camera': label, 'set': set_name, 'value': value, 'read': read_name, 'expected': expected}
    try:
        record['undo_state'] = lx.service.Undo().State()
    except Exception:
        pass
    try:
        before = item.channel(read_name).get()
        record['flush'] = edit(item, set_name, value)
        got = item.channel(read_name).get()
        record['got'] = got
        record['pass'] = camera_link.agree(got, expected) if linked else camera_link.agree(got, before)
    except Exception:
        record['pass'] = False
        record['error'] = traceback.format_exc(limit=3)
    g.report.setdefault('link_checks', []).append(record)


def link_checks(g):
    """Each linked channel both ways on a perspective and a tilt-shift camera with Modo's lens, the bokeh switch, and a
    camera without Modo's lens, which is not linked. None of these cameras renders."""
    from moonray_modo import camera_link
    for kind in camera_link.LINKED_CAMERAS:
        item = make_camera(g, 'link_' + kind, kind, True)
        for attribute, modo_name, to_moonray, to_modo in camera_link.LINKS:
            mr_value, modo_value = LINK_VALUES[attribute]
            check(g, item, kind, 'mr_' + attribute, mr_value, modo_name, to_modo(mr_value))
            check(g, item, kind, modo_name, modo_value, 'mr_' + attribute, to_moonray(modo_value))
        # MoonRay's bokeh switch follows Modo's blades (three or more: on), and the other way.
        edit(item, 'irisBlades', 0)
        sides = int(item.channel('mr_bokeh_sides').get() or 0)
        check(g, item, kind, 'mr_bokeh', True, 'irisBlades', sides if sides >= 3 else camera_link.BOKEH_BLADES)
        check(g, item, kind, 'mr_bokeh', False, 'irisBlades', 0)
        check(g, item, kind, 'irisBlades', 6, 'mr_bokeh', True)
    item = make_camera(g, 'link_off', 'PerspectiveCamera', False)
    # Not linked, but driven: with Modo's lens off, the lens modifier sets Modo's focal length from mr_focal, so that
    # Modo's viewport frames what MoonRay renders (lxserv/moonray_entities.py lens_modifiers): 70 mm reads 0.07.
    check(g, item, 'PerspectiveCamera, Modo lens off', 'mr_focal', 70.0, 'focalLen', 0.07)
    item = make_camera(g, 'link_ortho', 'OrthographicCamera', True)
    # The orthographic camera is not among camera_link.LINKED_CAMERAS: its mr_dof is not linked.
    check(g, item, 'OrthographicCamera', 'mr_dof_aperture', 2.8, 'fStop', None, linked=False)
    passed = sum(1 for r in g.report['link_checks'] if r.get('pass'))
    g.report['link_summary'] = '%d of %d link checks pass' % (passed, len(g.report['link_checks']))
    if passed < len(g.report['link_checks']):
        g.report['errors'].append('lens link: ' + g.report['link_summary'])


def make_camera(g, label, kind, modo_lens, place='grid'):
    """A MoonRay camera of kind (a Modo camera with its package), started as the kit starts one (entities.starting),
    standing where place says, with the grid camera's lens on its Modo channels."""
    from moonray_modo import entities
    item = entities.make_item(g.scene, kind, 'soak_' + label)
    for key, value in entities.starting(kind).items():
        grid.set_channel(item, entities.CHANNEL_PREFIX + key, value, g.report['errors'])
    if modo_lens is not None:
        grid.set_channel(item, 'mr_modo_lens', bool(modo_lens), g.report['errors'])
    source = g.camera
    for name in ('focalLen', 'apertureX', 'apertureY', 'filmFit'):
        try:
            item.channel(name).set(source.channel(name).get())
        except Exception as e:  # noqa: BLE001
            g.report['errors'].append('%s %s: %s' % (label, name, e))
    import modo
    target = modo.LocatorSuperType(item)
    if place == 'low':
        target.position.set((g.view['cx'], g.view['width'] * LOW, g.view['cz']))
    else:
        target.position.set(modo.LocatorSuperType(source).position.get())
    target.rotation.set((-90.0, 0.0, 0.0), degrees=True)
    return item


def build_cameras(g):
    lens = {'focal': float(g.camera.channel('focalLen').get()), 'film': float(g.camera.channel('apertureX').get()),
            'width': g.view['width']}
    items = {}
    for key, kind, modo_lens, place in CAMERAS:
        items[key] = make_camera(g, key, kind, modo_lens, place)
    # Without Modo's lens, the same lens in the mr_ channels (MoonRay's millimetres; the orthographic one's width in the
    # scene's units). Set, not keyed: each case keys what it changes.
    for key in ('P_off', 'T_off'):
        grid.set_channel(items[key], 'mr_focal', lens['focal'] * 1000, g.report['errors'])
        grid.set_channel(items[key], 'mr_film_width_aperture', lens['film'] * 1000, g.report['errors'])
    grid.set_channel(items['O_off'], 'mr_film_width_aperture', lens['width'], g.report['errors'])
    # The orthographic camera with Modo's lens: Modo's orthographic projection, as wide as the grid (camera.ortho_width).
    grid.set_channel(items['O_on'], 'projType', 'ortho', g.report['errors'])
    grid.set_channel(items['O_on'], 'focusDist', 200.0, g.report['errors'])
    return items, lens


def plan(g, items, lens):
    """Frame 1 the grid's Modo camera; a frame for each case; the keys."""
    every_case = cases(lens)
    frames = {name: k + 2 for k, (name, *_rest) in enumerate(every_case)}
    last = len(every_case) + 1
    every = list(range(1, last + 1))
    g.frame_case(1, 'modo camera')
    for name, camera, channels, against, judge in every_case:
        g.frame_case(frames[name], name, against=None if against == BASELINE else frames.get(against, 1), judge=judge,
                     meta={'camera': camera, 'channels': channels,
                           # A fisheye, spherical or dome picture is a circle or a strip, low over the grid: cells outside
                           # it are black in every engine alike, as they should be (judge: may_go_black).
                           'may_go_black': camera in ('F', 'S', 'D')})
    # Which camera renders each frame.
    for key, item in items.items():
        rendering = {f: False for f in every}
        for name, camera, *_rest in every_case:
            if camera == key:
                rendering[frames[name]] = True
        grid.key_channel(g, item, 'mr_modo_render_camera', rendering, g.report['errors'])
    # Each camera's case channels, on each frame it renders: the case's value, else what the camera holds now.
    for key, item in items.items():
        own = [(frames[name], channels) for name, camera, channels, *_rest in every_case if camera == key]
        names = sorted({n for _, channels in own for n in channels})
        for n in names:
            try:
                held = item.channel(n).get()
            except Exception as e:  # noqa: BLE001
                g.report['errors'].append('%s %s: %s' % (key, n, e))
                continue
            grid.key_channel(g, item, n, {f: channels.get(n, held) for f, channels in own}, g.report['errors'])
    return every


def runtime_marks():
    """What render.py tells a snapshot of the runtime (suite_render_settings.runtime_marks)."""
    from moonray_modo import native
    marks = {}
    try:
        from moonray_modo.preferences import Preferences
        runtime = native.find_runtime(os.environ.get('MOONRAY_MODO_RUNTIME') or Preferences().get('runtime') or native.default_runtime())
    except Exception:
        return marks
    for key, ask in (('_pixel_filters', 'supports_pixel_filters'), ('_crypto_categories', 'supports_crypto_categories'),
                     ('_bump_step', 'supports_bump_step'), ('_display_filter_classes', 'display_filter_classes'),
                     ('_paired_instance_motion', 'supports_paired_instance_motion')):
        try:
            marks[key] = getattr(native, ask)(runtime)
        except Exception:
            pass
    return marks


def capture(g, frames=None, path='form'):
    """Each frame as Export as MoonRay Scene writes it (suite_render_settings.capture, without its text channels)."""
    import json
    from moonray_modo import host, properties, rdla, scene_setup
    marks = runtime_marks()
    w, h = g.resolution
    for f in sorted(frames or g.frames):
        try:
            lx.eval('select.time %f' % g.seconds(f))
            properties.CHANGED[0] += 1
            held = scene_setup.values()
            snapshot = host.snapshot(evaluated_geometry=held['surface'] == 2)
            snapshot.pop('_full_capture', None)
            snapshot.pop('_evaluated_data', None)
            scene_setup.configure(snapshot, held)
            snapshot.update(marks)
            snapshot['_xpu2'] = True
            through = next((e['name'] for e in snapshot.get('entities') or [] if (e.get('parameters') or {}).get('modo_render_camera')), None)
            stem = 'frame_%d__%s' % (f, path)
            (g.out / (stem + '.rdla')).write_text(
                rdla.scene_text(snapshot, w, h, held['samples'], held['environment'], str(g.out / (stem + '_moonray.exr'))), encoding='utf-8')
            for key in [k for k in snapshot if k.startswith('_')]:
                if not isinstance(snapshot[key], (bool, int, float, str)):
                    snapshot.pop(key)
            (g.out / (stem + '.json')).write_text(json.dumps(snapshot, default=grid.plain))
            # The camera the frame was rendered through, to check against the case's.
            g.report['captured'].append({'frame': f, 'path': path, 'through': through})
            wanted = (g.frames.get(f, {}).get('meta') or {}).get('camera')
            if (wanted is None) != (through is None) or (wanted and through != 'soak_' + wanted):
                g.report['errors'].append('frame %d renders through %s, not %s' % (f, through, wanted))
        except Exception:
            g.report['errors'].append('frame %d %s: %s' % (f, path, traceback.format_exc(limit=4)))
    if path not in g.paths:
        g.paths.append(path)
    g.save()


g = grid.Grid('cameras', columns=4)
try:
    from moonray_modo import properties
    if not properties.has_render_channels(g.render):
        lx.eval('!moonray.render.toChannels')
    made = []
    for name, channels in CELLS:
        c = g.cell(name, frames=(1,), check='renders', group='scene')
        if c.material is not None:
            for k, v in dict(BASE, **channels).items():
                grid.set_channel(c.material, k, v, c.errors)
        made.append(c)
    g.frame_camera()             # the grid's Modo camera placed, so the MoonRay cameras can stand where it stands
    link_checks(g)               # before any keys: the link's own writes touch only the link cameras
    items, lens = build_cameras(g)
    every = plan(g, items, lens)
    for c in made:
        # Shown and judged on every frame (capture() does not hide cells).
        c.frames = tuple(every)
    g.report['skipped'] = SKIP
    capture(g)
except Exception:
    g.report['errors'].append(traceback.format_exc())
g.finish()
