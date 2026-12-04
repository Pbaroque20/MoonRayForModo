# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Soak suite: motion blur, the shutter, Render Animation's frames, keyed channels and the camera (stage A, in a test Modo).

    $env:MOONRAY_SOAK_SUITE = 'animation'; python tools/launch_gui_probe.py probe_gui_soak.py --timeout 1800
    python tools/soak/judge_animation.py test-results/soak/animation --moonray <runtime> --xpu2 <runtime-xpu2>

judge_animation.py runs judge.py first (renders, black, agreement with MoonRay, each path against the form), then this
suite's own checks. judge.py's toggle is frames 1 and 2, which does not suit motion: blur at a frame needs keys around
it (the shutter opens and closes about the frame: Blur Length 0.5 is a quarter of a frame each side, 1.0 half), and a
moving thing at frames 1 and 2 stands in two places, which a toggle would take for the blur. So here motion blur is
switched by capture path, the same Modo frame captured twice: 'form' with the camera's Motion Blur off, 'blur_on' with
it on. Every moving thing is keyed linearly at f-2 .. f+2 about its captured frame f (five keys in a line, so Modo's
spline is straight through f-1 .. f+1, past the longest shutter here).

Modo frames captured (each cell hidden outside its own frames, grid.hide_outside_frames):
  - 10: the moving cells: a ball moving across, a plank turning, a slab sheared by a keyed Morph influence (deforming),
    a spot light moving across its tile (the light motion override), two mesh instances moving, a fur patch moving.
    Paths: 'form' (blur off), 'blur_on' (Blur Length 0.5), 'shutter_0p25' and 'shutter_1p0' (the shutter length series,
    with 'form' as 0 and 'blur_on' as 0.5), 'light_motion_off' (blur on, Preferences > light_motion off: only the
    light's cell may change against 'blur_on', and it renders as unblurred).
  - 30 to 34: Render Animation consistency, a still scene (nothing keyed, the camera held): 'form' with Same Noise
    Every Frame (lock_frame_noise) off, the frames must differ in noise alone; 'noise_locked' with it on, the frames
    must match. Captured as Render Animation reads a frame (animation.capture_frame, the frame and fps put in).
  - 40, 41, 42: a keyed material colour (red on 40, blue on 42, between them on 41).
  - 50: the camera moving across (keys 48..52): 'form' sharp, 'blur_on' blurred, on cells of their own.
  - 60: the camera moved one cell across (held over 58..62): the same cells as 50, each where its neighbour was.
The camera is keyed (pos.X) about every captured frame, held where grid.frame_camera put it except on 50 and 60.
MOONRAY_SOAK_GROUPS: blur,noise,keyed,camera (all unless named).

Out: frame_<n>__<path>.json/.rdla, layout.json, animation.json (this suite's paths and series), report.json."""
import json
import math
import os
import pathlib
import sys
import traceback

sys.path.insert(0, str(pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\tools\soak')))
import grid  # noqa: E402
import lx  # noqa: E402
import modo  # noqa: E402

BLUR_FRAME = 10
STILL_FRAMES = [30, 31, 32, 33, 34]
KEYED_FRAMES = [40, 41, 42]
CAMERA_BLUR_FRAME = 50
CAMERA_MOVED_FRAME = 60
SHUTTERS = [('shutter_0p25', 0.25), ('blur_on', 0.5), ('shutter_1p0', 1.0)]   # Blur Length, in frames
CAMERA_SPEED = 1.0      # metres a frame, along x, on frame 50
BASE = {'diffAmt': 0.8, 'diffCol.R': 0.5, 'diffCol.G': 0.5, 'diffCol.B': 0.5, 'specAmt': 0.0, 'reflAmt': 0.0, 'rough': 0.4}


# -- geometry -------------------------------------------------------------------------------------------------------
def box(cx, cy, cz, sx, sy, sz):
    """A box's six quads, centred on (cx, cy, cz), sx, sy, sz across."""
    def p(i, j, k):
        return (cx + (i - .5) * sx, cy + (j - .5) * sy, cz + (k - .5) * sz)
    faces = [((0, 0, 0), (0, 1, 0), (1, 1, 0), (1, 0, 0)), ((0, 0, 1), (1, 0, 1), (1, 1, 1), (0, 1, 1)),
             ((0, 0, 0), (1, 0, 0), (1, 0, 1), (0, 0, 1)), ((0, 1, 0), (0, 1, 1), (1, 1, 1), (1, 1, 0)),
             ((0, 0, 0), (0, 0, 1), (0, 1, 1), (0, 1, 0)), ((1, 0, 0), (1, 1, 0), (1, 1, 1), (1, 0, 1))]
    uv = [(0, 0), (0, 1), (1, 1), (1, 0)]
    return [[(p(*corner), uv[n]) for n, corner in enumerate(face)] for face in faces]


def patch(half, n):
    """An n x n grid of quads in XZ about the item's origin, half across each way."""
    quads = []
    for i in range(n):
        for j in range(n):
            def p(a, b):
                return ((-half + 2 * half * a / n, 0.0, -half + 2 * half * b / n), (a / n, b / n))
            quads.append([p(i, j), p(i, j + 1), p(i + 1, j + 1), p(i + 1, j)])
    return quads


def base(material, errors, extra=None):
    for k, v in dict(BASE, **(extra or {})).items():
        grid.set_channel(material, k, v, errors)


def part(g, cell, name, quads, colour=(0.8, 0.15, 0.1), at=None):
    """A mesh of the cell's own (its points about the item's origin, the item placed at the cell's centre or at), its
    own material in colour; hidden outside the cell's frames with the cell's other items."""
    item = g.mesh('soak_%s_%s' % (cell.name, name), quads)
    cx, cz = cell.centre
    item.position.set(at or (cx, 0.0, cz))
    cell.items.append(item)
    material = g.material_for(item, 'soak_%s_%s' % (cell.name, name))
    if material is not None:
        base(material, cell.errors, {'diffCol.R': colour[0], 'diffCol.G': colour[1], 'diffCol.B': colour[2]})
    else:
        cell.errors.append('%s: no material' % name)
    return item, material


def line_keys(g, channel, frame, at_frame, per_frame, errors, label):
    """channel (a modo channel, as item.position.x) keyed at frame-2 .. frame+2 in a line through at_frame."""
    try:
        for k in range(-2, 3):
            channel.set(at_frame + per_frame * k, time=g.seconds(frame + k), key=True)
        return True
    except Exception as e:  # noqa: BLE001
        errors.append('%s keys: %s' % (label, e))
        return False


# -- the cells ------------------------------------------------------------------------------------------------------
def blur_cells(g):
    """Frame 10: a cell for each kind of motion, each moving through the frame (keys at 8..12)."""
    f = BLUR_FRAME
    made = []

    c = g.cell('move_translate', frames=(f,), check='blur', group='motion', meta={'motion': 'item translation'}, ball=False)
    try:
        ball, _ = part(g, c, 'ball', g.ball(0.0, 0.0))
        line_keys(g, ball.position.x, f, c.centre[0], 0.8, c.errors, 'pos.X')
    except Exception:
        c.errors.append(traceback.format_exc(limit=3))
    made.append(c)

    c = g.cell('move_rotate', frames=(f,), check='blur', group='motion', meta={'motion': 'item rotation'}, ball=False)
    try:
        plank, _ = part(g, c, 'plank', box(0.0, 0.15, 0.0, 1.8, 0.3, 0.3))
        line_keys(g, plank.rotation.y, f, 0.0, math.radians(40.0), c.errors, 'rot.Y')
    except Exception:
        c.errors.append(traceback.format_exc(limit=3))
    made.append(c)

    c = g.cell('move_deform', frames=(f,), check='blur', group='motion', meta={'motion': 'deforming mesh (Morph influence)'}, ball=False)
    try:
        slab, _ = part(g, c, 'slab', patch(0.6, 8), at=(c.centre[0], 0.05, c.centre[1]))
        with slab.geometry as geometry:
            vmap = geometry.vmaps.addMorphMap('Shear')
            for vertex in geometry.vertices:
                x, y, z = vertex.position
                vmap[vertex.index] = (0.8 * z / 0.6, 0.0, 0.0)     # sideways, so the camera above sees it move
        deformer = g.scene.addItem('morphDeform', name='soak_move_deform_influence')
        for name in ('mapName', 'morphMap'):                      # the probe's way: one of the two names
            try:
                deformer.channel(name).set('Shear')
                break
            except Exception:  # noqa: BLE001
                continue
        deformer.itemGraph('deformers') >> slab.itemGraph('deformers')
        line_keys(g, deformer.channel('strength'), f, 0.5, 0.25, c.errors, 'strength')
    except Exception:
        c.errors.append(traceback.format_exc(limit=3))
    made.append(c)

    c = g.cell('move_light', frames=(f,), check='blur', group='motion', meta={'motion': 'spot light (light motion override)', 'light': True},
               ball=False)
    try:
        light = g.scene.addItem('spotLight', name='soak_move_light_spot')
        light.position.set((c.centre[0], 3.0, c.centre[1]))
        light.rotation.set((-90.0, 0.0, 0.0), degrees=True)        # straight down at its tile
        grid.set_channel(light, 'cone', math.radians(11.0), c.errors)
        grid.set_channel(light, 'radiance', 20.0, c.errors)        # unverified: bright enough over the sun
        c.items.append(light)
        line_keys(g, light.position.x, f, c.centre[0], 0.8, c.errors, 'light pos.X')
    except Exception:
        c.errors.append(traceback.format_exc(limit=3))
    made.append(c)

    c = g.cell('move_instances', frames=(f,), check='blur', group='motion', meta={'motion': 'mesh instances'}, ball=False)
    try:
        source, _ = part(g, c, 'source', g.ball(0.0, 0.0, r=0.3), at=(c.centre[0], 0.0, c.centre[1] - 0.6))
        for k, dz in enumerate((0.0, 0.6)):
            lx.eval('select.item {%s} set' % source.id)
            lx.eval('item.duplicate instance:true type:locator')
            held = modo.LocatorSuperType(g.scene.selected[0])
            held.position.set((c.centre[0], 0.0, c.centre[1] + dz))
            c.items.append(held)
            line_keys(g, held.position.x, f, c.centre[0], 0.8 if k == 0 else -0.8, c.errors, 'instance %d pos.X' % k)
    except Exception:
        c.errors.append(traceback.format_exc(limit=3))
    made.append(c)

    c = g.cell('move_fur', frames=(f,), check='blur', group='motion', meta={'motion': 'fur on a moving item'}, ball=False)
    try:
        skin, material = part(g, c, 'skin', patch(0.5, 4), colour=(0.6, 0.45, 0.3), at=(c.centre[0], 0.02, c.centre[1]))
        mask = material.parent if material is not None else None
        before = {i.id for i in g.scene.iterItems()}
        lx.eval('select.item {%s} set' % mask.id)
        lx.eval('shader.create furMaterial')
        fur = next(i for i in g.scene.iterItems() if i.id not in before and i.type == 'furMaterial')
        for key, value in (('dist', .015), ('length', .12), ('width', .5), ('flex', .6), ('strays', 0.0)):
            grid.set_channel(fur, key, value, c.errors)
        line_keys(g, skin.position.x, f, c.centre[0], 0.8, c.errors, 'skin pos.X')
    except Exception:
        c.errors.append(traceback.format_exc(limit=3))
    made.append(c)
    return made


def still_cells(g):
    """Frames 30-34: nothing keyed: Render Animation's frames of a still scene (noisy enough to tell noise from noise)."""
    for name, extra in (('still_diffuse', {}), ('still_glossy', {'specAmt': 0.7, 'rough': 0.35, 'diffAmt': 0.3}),
                        ('still_reflective', {'reflAmt': 0.6, 'rough': 0.2, 'diffAmt': 0.2})):
        c = g.cell(name, frames=tuple(STILL_FRAMES), check='still', group='render animation')
        if c.material is not None:
            base(c.material, c.errors, extra)


def keyed_cells(g):
    """Frames 40-42: a material colour keyed red on 40 and blue on 42 (between them on 41)."""
    c = g.cell('keyed_colour', frames=tuple(KEYED_FRAMES), check='keyed', group='keyed channel',
               meta={'channel': 'diffCol', 'red_on': KEYED_FRAMES[0], 'blue_on': KEYED_FRAMES[-1]})
    if c.material is None:
        return
    base(c.material, c.errors)
    first, last = KEYED_FRAMES[0], KEYED_FRAMES[-1]
    for axis, (a, b) in (('R', (0.85, 0.05)), ('G', (0.05, 0.05)), ('B', (0.05, 0.85))):
        grid.key_channel(g, c.material, 'diffCol.' + axis, {first: a, last: b}, c.errors)


def camera_cells(g):
    """Frames 50 and 60: a row of cells, each its own colour, for the moving and the moved camera."""
    colours = [(0.8, 0.2, 0.2), (0.2, 0.8, 0.2), (0.2, 0.2, 0.8), (0.8, 0.8, 0.2), (0.2, 0.8, 0.8), (0.8, 0.2, 0.8)]
    for k, colour in enumerate(colours):
        c = g.cell('camera_%d' % k, frames=(CAMERA_BLUR_FRAME, CAMERA_MOVED_FRAME), check='camera', group='camera', meta={'order': k})
        if c.material is not None:
            base(c.material, c.errors, {'diffCol.R': colour[0], 'diffCol.G': colour[1], 'diffCol.B': colour[2], 'specAmt': 0.3, 'rough': 0.3})
    g.frame_case(CAMERA_BLUR_FRAME, 'camera moving across (keys %d..%d)' % (CAMERA_BLUR_FRAME - 2, CAMERA_BLUR_FRAME + 2))
    g.frame_case(CAMERA_MOVED_FRAME, 'camera moved one cell across', against=CAMERA_BLUR_FRAME, judge='differs')


def key_camera(g, groups):
    """The camera keyed along x about every captured frame: held where frame_camera put it, moving on 50, one cell
    across on 60. Called after frame_camera."""
    x = float(g.camera.position.x.get())
    held = {}
    for f in sorted(g.frames):
        for k in range(-2, 3):
            held[f + k] = x
    if 'camera' in groups:
        for k in range(-2, 3):
            held[CAMERA_BLUR_FRAME + k] = x + CAMERA_SPEED * k
            held[CAMERA_MOVED_FRAME + k] = x + g.spacing
    for frame, value in sorted(held.items()):
        g.camera.position.x.set(value, time=g.seconds(frame), key=True)
    return x


# -- capture --------------------------------------------------------------------------------------------------------
def capture(g, path, frames, motion=False, lock=None):
    """Each frame as Render Animation reads it (animation.capture_frame, with the shutter's ends where motion), the
    frame and fps put in as it puts them, and the scene's render settings (lock_frame_noise as given): its .rdla and
    the snapshot every engine is given."""
    from moonray_modo import animation, properties, rdla, scene_settings
    fps = float(g.scene.fps)
    for f in frames:
        try:
            lx.eval('select.time %f' % g.seconds(f))
            snapshot = animation.capture_frame(g.seconds(f), False, motion, fps)
            snapshot['frame'], snapshot['fps'] = f, fps
            render = dict(scene_settings.complete(properties.scene_settings()).get('render') or {})
            if lock is not None:
                render['lock_frame_noise'] = int(bool(lock))
            snapshot['render_settings'] = render
            stem = 'frame_%d__%s' % (f, path)
            w, h = g.resolution
            (g.out / (stem + '.rdla')).write_text(
                rdla.scene_text(snapshot, w, h, g.samples, 0.0, str(g.out / (stem + '_moonray.exr'))), encoding='utf-8')
            for key in [k for k in snapshot if k.startswith('_')]:
                snapshot.pop(key)
            (g.out / (stem + '.json')).write_text(json.dumps(snapshot, default=grid.plain))
            g.report['captured'].append({'frame': f, 'path': path, 'motion': motion,
                                         'moves': bool(snapshot.get('motion_steps')), 'lock_frame_noise': lock})
        except Exception:
            g.report['errors'].append('frame %d %s: %s' % (f, path, traceback.format_exc(limit=4)))
    if path not in g.paths:
        g.paths.append(path)
    g.save()


def set_blur(g, on, length=0.5):
    g.camera.channel('motionBlur').set(1 if on else 0)
    g.camera.channel('blurLen').set(float(length))
    g.camera.channel('blurOff').set(0.0)


def light_motion_off(g):
    """'light_motion_off': frame 10 with blur on and the light motion override off, in the test Modo's own preferences
    (MOONRAY_MODO_PREFERENCES, never the user's), put back as found."""
    from PySide2 import QtCore
    from moonray_modo import native
    if not os.environ.get('MOONRAY_MODO_PREFERENCES'):
        g.report['errors'].append('light_motion_off: not a test Modo (MOONRAY_MODO_PREFERENCES unset); left out')
        return
    settings = QtCore.QSettings('MoonRayForModo', native.settings_name())
    before = settings.value('light_motion', None)
    try:
        settings.setValue('light_motion', False)
        if native.light_motion():
            g.report['errors'].append('light_motion_off: the preference did not take')
        capture(g, 'light_motion_off', [BLUR_FRAME], motion=True)
    finally:
        if before is None:
            settings.remove('light_motion')
        else:
            settings.setValue('light_motion', before)


def run(g, groups):
    if 'blur' in groups:
        blur_cells(g)
    if 'noise' in groups:
        still_cells(g)
    if 'keyed' in groups:
        keyed_cells(g)
    if 'camera' in groups:
        camera_cells(g)
    g.hide_outside_frames()
    g.frame_camera()
    key_camera(g, groups)
    every = sorted(g.frames)
    set_blur(g, False)
    capture(g, 'form', every, motion=False, lock=False)
    blurred = ([BLUR_FRAME] if 'blur' in groups else []) + ([CAMERA_BLUR_FRAME] if 'camera' in groups else [])
    if blurred:
        set_blur(g, True, 0.5)
        capture(g, 'blur_on', blurred, motion=True)
    if 'blur' in groups:
        for path, length in SHUTTERS:
            if path != 'blur_on':
                set_blur(g, True, length)
                capture(g, path, [BLUR_FRAME], motion=True)
        set_blur(g, True, 0.5)
        try:
            light_motion_off(g)
        except Exception:
            g.report['errors'].append('light_motion_off: ' + traceback.format_exc(limit=3))
    set_blur(g, False)
    if 'noise' in groups:
        capture(g, 'noise_locked', STILL_FRAMES, motion=False, lock=True)
    (g.out / 'animation.json').write_text(json.dumps({
        'groups': groups, 'blur_frame': BLUR_FRAME, 'still_frames': STILL_FRAMES, 'keyed_frames': KEYED_FRAMES,
        'camera_blur_frame': CAMERA_BLUR_FRAME, 'camera_moved_frame': CAMERA_MOVED_FRAME, 'camera_shift_pixels': g.cell_pixels,
        'shutter_series': [['form', 0.0]] + [[p, v] for p, v in SHUTTERS],
        'unlocked_path': 'form', 'locked_path': 'noise_locked', 'light_off_path': 'light_motion_off'}, indent=1), encoding='utf-8')


g = grid.Grid('animation', columns=8)
try:
    groups = (os.environ.get('MOONRAY_SOAK_GROUPS') or 'blur,noise,keyed,camera').split(',')
    run(g, groups)
except Exception:
    g.report['errors'].append(traceback.format_exc())
g.finish()
