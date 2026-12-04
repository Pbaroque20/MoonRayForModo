# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Soak tests' grid, in a test Modo (stage A of every soak suite; stage B is tools/soak/judge.py).

His design (2026-11-29): one large render holds every case, a cell each, in a grid. A property that is off or on is
keyed: frame 1 off, frame 2 on. A series of values is a row of cells, one value each. Cells a frame does not need are
hidden from its render (their Render channel keyed off). The judge finds each cell by the layout this writes (each
cell's rectangle in the picture, its frames, what it shows and how it is judged), so it knows which property a cell is
showing.

A suite script (tools/soak/suite_*.py, run by tools/launch_gui_probe.py) does:

    import sys; sys.path.insert(0, r'<repo>\\tools\\soak'); import grid
    g = grid.Grid('materials', columns=12)
    c = g.cell('specular', frames=(1, 2), check='toggle', group='material')     # a ball on a tile, its own material
    g.key(c.material, 'specAmt', {1: 0.0, 2: 0.5})                              # off on frame 1, on on frame 2
    s = g.series('roughness', [0.0, 0.25, 0.5, 0.75, 1.0], frame=3)             # cells in a row, a value each
    for cell, value in s: cell.material.channel('rough').set(value)
    g.capture()                                                                  # every frame: snapshot, .rdla, layout
    g.finish()                                                                   # report.json, quit Modo

Whole-picture suites (render settings, Source Overrides, cameras) use g.frame_case(): a frame of its own, the whole
picture judged against another frame, with its render time compared (redundant values: no change in time or picture).

Out: MOONRAY_SOAK_OUT or test-results/soak/<suite>: frame_<n>__<path>.json/.rdla, layout.json, report.json."""
import json
import math
import os
import pathlib
import traceback

import lx
import modo

ROOT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')


class Cell:
    def __init__(self, grid, name, index, frames, check, group, meta):
        self.grid, self.name, self.index, self.frames = grid, name, index, tuple(frames)
        self.check, self.group, self.meta = check, group, dict(meta or {})
        self.items = []
        self.material = None
        self.centre = (0.0, 0.0)
        self.errors = []

    def record(self):
        return {'name': self.name, 'index': self.index, 'frames': list(self.frames), 'check': self.check,
                'group': self.group, 'meta': self.meta, 'centre': self.centre, 'errors': self.errors,
                'rect': self.grid.rect(self)}


class Grid:
    """Cells on a floor of tiles, seen straight down by a long lens (each cell's rectangle is exact enough to crop)."""

    def __init__(self, suite, columns=12, cell_pixels=160, spacing=2.4, samples=4, out=None):
        # samples: MoonRay's Pixel Samples as rdla.scene_text writes it, the square root (4: 16 a pixel, the scene's
        # own default). It was 16, 256 a pixel: the lights and outputs suites, which wrote with it, took 25 minutes
        # and more a frame.
        self.suite = suite
        self.out = pathlib.Path(out or os.environ.get('MOONRAY_SOAK_OUT') or ROOT / 'test-results/soak' / suite)
        self.out.mkdir(parents=True, exist_ok=True)
        self.columns, self.cell_pixels, self.spacing, self.samples = columns, cell_pixels, spacing, samples
        self.cells = []
        self.frames = {}          # frame -> {'label', 'against', 'judge'} for whole-picture frames
        self.report = {'suite': suite, 'errors': [], 'captured': []}
        self.scene = modo.Scene()
        self.paths = ['form']     # suites add 'moonshine' or 'converted' captures themselves (capture(path=...))
        self._setup()

    # -- the scene ---------------------------------------------------------------------------------------------------
    def _setup(self):
        scene = self.scene
        self.render = scene.renderItem
        try:
            environment = next(iter(scene.items('environment')))
            layer = next(i for i in environment.children() if i.type == 'envMaterial')
            layer.channel('type').set('constant')
            for axis in 'RGB':
                layer.channel('zenColor.' + axis).set(0.25)
        except Exception:
            self.report['errors'].append('environment: ' + traceback.format_exc(limit=2))
        try:
            self.sun = next(iter(scene.items('sunLight')))
            self.sun.rotation.set((-50.0, 30.0, 0.0), degrees=True)   # raking enough that bumps and balls cast relief
        except StopIteration:
            self.sun = None
        self.camera = scene.renderCamera

    def mesh(self, name, quads):
        """A mesh of quads (lists of four (position, uv)) with a UV map named Texture."""
        item = self.scene.addMesh(name)
        with item.geometry as g:
            uvmap = g.vmaps.addMap(lx.symbol.i_VMAP_TEXTUREUV, 'Texture')
            for quad in quads:
                verts = [g.vertices.new(p) for p, _ in quad]
                poly = g.polygons.new(verts)
                for v, (_, uv) in zip(verts, quad):
                    poly.setUV(uv, v, uvmap)
        return item

    @staticmethod
    def tile(cx, cz, half, divisions=1):
        """A floor tile of divisions x divisions quads (one by default; finer where a texture is worked out at the
        mesh's points, as Occlusion and Curvature are)."""
        p = lambda u, v: ((cx + (u - 0.5) * 2 * half, 0.0, cz + (v - 0.5) * 2 * half), (u, v))
        n = max(1, int(divisions))
        return [[p(i / n, j / n), p(i / n, (j + 1) / n), p((i + 1) / n, (j + 1) / n), p((i + 1) / n, j / n)]
                for i in range(n) for j in range(n)]

    @staticmethod
    def ball(cx, cz, r=0.62, rings=20, around=40):
        quads = []
        for i in range(rings):
            for j in range(around):
                def p(a, b):
                    t, f = math.pi * a / rings, 2 * math.pi * b / around
                    return ((cx + r * math.sin(t) * math.cos(f), r + r * math.cos(t), cz + r * math.sin(t) * math.sin(f)),
                            (b / around, 1 - a / rings))
                # Corners turned so the faces point outward, as the tile's point up: wound the other way the ball was
                # inside out, and MoonRay (and XPU2) drop a mirror ray that leaves below the geometric normal, so every
                # mirror and glossy ball came out black (the render_settings soak, 2026-11-30).
                quads.append([p(i, j), p(i, j + 1), p(i + 1, j + 1), p(i + 1, j)])
        return quads

    def position(self, index):
        return ((index % self.columns) * self.spacing, (index // self.columns) * self.spacing)

    def material_for(self, item, tag):
        """The item's polygons tagged tag, with a Shader Tree material group of their own; its material item."""
        lx.eval('select.item {%s} set' % item.id)
        lx.eval('select.typeFrom polygon')
        lx.eval('select.all')
        lx.eval('poly.setMaterial {%s} {0.5 0.5 0.5} 0.8 0.0 true false false' % tag)
        lx.eval('select.typeFrom item')
        found = [m for m in self.scene.items('advancedMaterial') if m.parent is not None and tag in (m.parent.name or '')]
        return found[-1] if found else None

    def cell(self, name, frames=(1, 2), check='toggle', group='', meta=None, ball=True, floor=True, divisions=1):
        """A cell: a tile and a ball on it (either can be left out), their own material, shown on the frames given."""
        c = Cell(self, name, len(self.cells), frames, check, group, meta)
        cx, cz = self.position(c.index)
        c.centre = (cx, cz)
        try:
            quads = (self.tile(cx, cz, self.spacing * 0.45, divisions) if floor else []) + (self.ball(cx, cz) if ball else [])
            if quads:
                item = self.mesh('soak_' + name, quads)
                c.items.append(item)
                c.material = self.material_for(item, 'soak_' + name)
        except Exception:
            c.errors.append(traceback.format_exc(limit=3))
        self.cells.append(c)
        for f in frames:
            self.frames.setdefault(f, {'label': 'frame %d' % f})
        return c

    def series(self, name, values, frame=3, group='', meta=None, check='series'):
        """A row of cells, a value each, in one frame: each must differ from the one before (no redundant value)."""
        out = []
        for k, v in enumerate(values):
            c = self.cell('%s_%s' % (name, str(v).replace('.', 'p').replace('-', 'm')), frames=(frame,), check=check, group=group,
                          meta=dict(meta or {}, series=name, value=v, order=k))
            out.append((c, v))
        return out

    def frame_case(self, frame, label, against=None, judge='differs', meta=None):
        """A whole-picture case: frame shows label, judged against the frame against (differs: picture or time)."""
        self.frames[frame] = {'label': label, 'against': against, 'judge': judge, 'meta': dict(meta or {})}

    # -- keys and visibility ------------------------------------------------------------------------------------------
    def seconds(self, frame):
        return float(frame) / float(self.scene.fps)

    def key(self, item, channel, by_frame):
        """The channel keyed on each frame given; a frame not given holds the nearest key."""
        if item is None:
            raise ValueError('no item to key %s on' % channel)
        for frame, value in sorted(by_frame.items()):
            # A channel of named choices takes no keys by name, only its last value (Render, a light's Shadow Type):
            # keyed by its number for that name.
            if isinstance(value, str):
                value = choice_number(item, channel, value)
            item.channel(channel).set(value, time=self.seconds(frame), key=True)

    def hide_outside_frames(self):
        """Each cell's items rendered only on its own frames (Render keyed on and off)."""
        every = sorted(self.frames)
        for c in self.cells:
            for item in c.items:
                for f in every:
                    try:
                        # By number (1 on, 2 off): keyed by its text name ('on', 'off') the Render channel took no keys,
                        # only the last value set, so every cell rendered as on the last frame (the frame-4 cells on every
                        # frame, all others never) and every keyed cell judged "0% change" (tools/probe_cl_render_channel.py).
                        item.channel('render').set(1 if f in c.frames else 2, time=self.seconds(f), key=True)
                    except Exception:
                        c.errors.append('render key: ' + traceback.format_exc(limit=1))

    # -- the camera and the picture ----------------------------------------------------------------------------------
    def frame_camera(self):
        """Straight down over the grid, a long lens from far, so cells are near-square rectangles in the picture."""
        rows = max(1, (len(self.cells) + self.columns - 1) // self.columns)
        cols = min(self.columns, max(1, len(self.cells)))
        width, depth = cols * self.spacing, rows * self.spacing
        self.view = {'cx': (cols - 1) * self.spacing / 2, 'cz': (rows - 1) * self.spacing / 2, 'width': width, 'depth': depth}
        self.resolution = (cols * self.cell_pixels, rows * self.cell_pixels)
        self.render.channel('resX').set(self.resolution[0])
        self.render.channel('resY').set(self.resolution[1])
        self.height = 200.0
        aperture = float(self.camera.channel('apertureX').get())
        focal = aperture * self.height / width      # the film width spans the grid's width at the floor
        self.camera.channel('focalLen').set(focal)
        try:
            self.camera.channel('filmFit').set('horizontal')
        except Exception:
            pass
        self.camera.position.set((self.view['cx'], self.height, self.view['cz']))
        self.camera.rotation.set((-90.0, 0.0, 0.0), degrees=True)

    def rect(self, c):
        """The cell's rectangle in pixels [x0, y0, x1, y1] (y down), shrunk a little from its edges."""
        if not hasattr(self, 'view'):
            return None
        w, h = self.resolution
        scale = w / self.view['width']
        x = w / 2 + (c.centre[0] - self.view['cx']) * scale
        y = h / 2 + (c.centre[1] - self.view['cz']) * scale
        half = self.spacing * 0.42 * scale
        return [int(x - half), int(y - half), int(x + half), int(y + half)]

    # -- capture ------------------------------------------------------------------------------------------------------
    def capture(self, path='form', frames=None):
        """Every frame (or those given) as the plugin reads it: the snapshot every engine is given and MoonRay's scene."""
        # As Export as MoonRay Scene writes a frame (scene_export.py): the scene's MoonRay settings read at the frame (its
        # keyed render settings channels with it), motion where the render settings or the camera ask for it, and
        # scene_setup.configure (render settings, outputs, scene variables, production settings).
        from moonray_modo import host, rdla, scene_setup
        from moonray_modo.animation import capture_current
        if not hasattr(self, 'view'):
            self.hide_outside_frames()
            self.frame_camera()
        for f in sorted(frames or self.frames):
            try:
                lx.service.Selection().SetTime(self.seconds(f))
                held = scene_setup.values()
                if held.get('final_motion') or host.camera_motion_blur(self.scene):
                    snapshot = capture_current(held['surface'] == 2)
                else:
                    snapshot = host.snapshot(evaluated_geometry=held['surface'] == 2)
                    snapshot.pop('_full_capture', None)
                    snapshot.pop('_evaluated_data', None)
                snapshot['frame'], snapshot['fps'] = f, float(self.scene.fps)
                scene_setup.configure(snapshot, held)
                stem = 'frame_%d__%s' % (f, path)
                (self.out / (stem + '.rdla')).write_text(
                    rdla.scene_text(snapshot, snapshot['width'], snapshot['height'], held['samples'], held['environment'],
                                    str(self.out / (stem + '_moonray.exr'))), encoding='utf-8')
                for key in [k for k in snapshot if k.startswith('_')]:
                    snapshot.pop(key)
                # Mesh rows (rows.Rows, Faces, Singles) as plain lists: written with default=str they were their repr,
                # and MoonLightIPR (the judge) could not read a mesh back ("could not convert string to float").
                (self.out / (stem + '.json')).write_text(json.dumps(snapshot, default=plain))
                self.report['captured'].append({'frame': f, 'path': path})
            except Exception:
                self.report['errors'].append('frame %d %s: %s' % (f, path, traceback.format_exc(limit=4)))
        if path not in self.paths:
            self.paths.append(path)
        self.save()

    def modo_render(self, frames=None):
        """Every frame (or those given) rendered by Modo itself, as frame_<n>__modo.exr beside the engines' pictures: the
        reference the judge holds the engines to in cells marked 'modo' (a self-lit texture shows the same numbers in
        Modo's renderer as in the plugin's engines).

        Rendered in the GUI, Modo's own render hung (the processing suite, 2026-12-02): the scene is saved here as
        modo_reference.lxo with the frames to render, and tools/probe_cl_render_frames.py renders them in Modo's
        command-line version, with no window, as Modo's other reference pictures are made."""
        if not hasattr(self, 'view'):
            self.hide_outside_frames()
            self.frame_camera()
        try:
            scene_file = self.out / 'modo_reference.lxo'
            lx.eval('!scene.saveAs {%s} $LXOB false' % scene_file)
            (self.out / 'modo_reference.json').write_text(json.dumps({'scene': str(scene_file), 'frames': sorted(frames or self.frames)}),
                                                          encoding='utf-8')
            self.report['modo_reference'] = str(scene_file)
        except Exception:
            self.report['errors'].append('modo reference scene: %s' % traceback.format_exc(limit=3))
        self.save()

    def save(self):
        layout = {'suite': self.suite, 'resolution': getattr(self, 'resolution', None), 'paths': self.paths,
                  'frames': {str(k): v for k, v in self.frames.items()}, 'cells': [c.record() for c in self.cells]}
        (self.out / 'layout.json').write_text(json.dumps(layout, indent=1, default=str), encoding='utf-8')
        (self.out / 'report.json').write_text(json.dumps(self.report, indent=1, default=str), encoding='utf-8')

    def finish(self, quit=True):
        self.save()
        if quit:
            from PySide2 import QtCore
            QtCore.QTimer.singleShot(1500, lambda: lx.eval('!app.quit'))


def choice_number(item, channel, name):
    """The number of a named choice on a channel of choices (its stored integer), found by setting each in turn and
    reading its name back; the channel's value is put back. A channel that is not one of choices: the name itself."""
    # Once for each kind of item and channel: found by setting the channel to each number in turn, every set wakes the
    # kit's listeners, and asked for every light on every frame (the lights suite's held Render keys) the capture never
    # finished.
    known = (getattr(item, 'type', ''), channel, name)
    if known in CHOICES:
        return CHOICES[known]
    CHOICES[known] = number = _choice_number(item, channel, name)
    return number


CHOICES = {}


def _choice_number(item, channel, name):
    held = item.channel(channel)
    before = held.get()
    if not isinstance(before, str):
        return name
    try:
        for number in range(64):
            try:
                held.set(number)
            except Exception:  # noqa: BLE001
                break
            if str(held.get()) == name:
                return number
    finally:
        try:
            held.set(before)
        except Exception:  # noqa: BLE001
            pass
    raise ValueError('%s has no choice %s' % (channel, name))


def plain(value):
    """json.dumps' default for a snapshot: a mesh's rows (rows.Rows and its kinds) as lists of their rows, anything else
    as text."""
    try:
        from moonray_modo.rows import Rows
    except ImportError:
        Rows = ()
    if Rows and isinstance(value, Rows):
        return [list(row) if isinstance(row, (tuple, list)) else row for row in value]
    return str(value)


def set_channel(item, key, value, errors):
    """A channel set, an unknown channel the case's error, not the run's."""
    try:
        item.channel(key).set(value)
        return True
    except Exception as e:  # noqa: BLE001
        errors.append('%s: %s' % (key, e))
        return False


def key_channel(grid, item, key, by_frame, errors):
    try:
        grid.key(item, key, by_frame)
        return True
    except Exception as e:  # noqa: BLE001
        errors.append('%s keys: %s' % (key, e))
        return False
