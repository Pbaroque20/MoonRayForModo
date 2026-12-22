# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: the mesh item's Curves panel as rendered, beside Modo's own render (the user, 2026-12-22: "has the curve controls
been checked", then "yes do it": each setting rendered in the preview with XPU2 and with MoonRay, next to Modo's).

Eight meshes in a grid of two columns and four rows, one for each case, each of three strands (a zigzag line, a
spline, a straight line): Render Curves off; on at 5 cm; 6 pixels; a Radius Gradient; Curve Start and End; Render
Curve as Polygons with 3 sides; with a Twist Gradient; with 6 sides and a Refinement Angle of 30 degrees. All made as the
script starts (Modo refused addMesh from a timer, outside a command: "bad result"), one camera seeing them all. Three
pictures: Modo's renderer (render.animation, one frame), the preview with XPU2, and the preview with MoonRay (XPU2 not
chosen: native.xpu2 answered False in this Modo alone, no preference written), and MoonLightIPR's preview (the user:
"does moonlightIPR read curves as well?"). Writes test-results/curves-rendered/{modo,xpu2,moonray,moonlightipr}.png,
curves_compare.png (side by side, each cell named) and report.json; Modo then quits."""
import json
import pathlib
import shutil
import time
import traceback

import lx
import modo
from PySide2 import QtCore, QtGui

OUT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\curves-rendered')
shutil.rmtree(str(OUT), ignore_errors=True)
OUT.mkdir(parents=True, exist_ok=True)
result = {'errors': [], 'steps': []}
held = {'files': {}}

CASES = [
    ('off', '1 Render Curves off', dict(curves=0)),
    ('round_5cm', '2 On, Curve Radius 5 cm', dict(curves=1, radius=0.05)),
    ('pixels_6', '3 Curve Radius 6 pixels', dict(curves=1, radUnit='pixels', radius=6.0)),
    ('taper', '4 Radius Gradient 1 to 0.2', dict(curves=1, radius=0.06, radGrad=[(1.0, 0.0), (0.2, 1.0)])),
    ('start_end', '5 Curve Start 0.25, End 0.75', dict(curves=1, radius=0.05, start=0.25, end=0.75)),
    ('poly_3', '6 As Polygons, 3 Sides', dict(curves=1, radius=0.06, polygons=1, sides=3)),
    ('poly_3_twist', '7 As Polygons, 3 Sides, Twist 0 to 3', dict(curves=1, radius=0.06, polygons=1, sides=3,
                                                                 rotGrad=[(0.0, 0.0), (3.0, 1.0)])),
    ('poly_6_refine_30', '8 As Polygons, 6 Sides, Refinement 30', dict(curves=1, radius=0.06, polygons=1, sides=6, angle=30.0)),
]
ENGINES = ('modo', 'xpu2', 'moonray', 'moonlightipr')
COLUMNS, ROWS, STEP_X, STEP_Y = 2, 4, 4.2, 1.5
WIDTH, HEIGHT = 1400, 1000
ZIGZAG = [(-1.7, -0.3, 0.0), (-1.4, 0.3, 0.1), (-1.1, -0.3, 0.0), (-0.8, 0.3, 0.2), (-0.5, -0.3, 0.0)]
SPLINE = [(-0.3, -0.4, 0.0), (-0.05, 0.5, 0.1), (0.25, -0.3, 0.3), (0.55, 0.45, 0.0), (0.85, -0.2, 0.0)]
STRAIGHT = [(1.1, -0.45, 0.0), (1.7, 0.45, 0.0)]


def save():
    (OUT / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def later(ms, step):
    def run():
        try:
            step()
        except Exception:
            result['errors'].append(getattr(step, '__name__', 'step') + ': ' + traceback.format_exc())
            finish()
        save()
    QtCore.QTimer.singleShot(int(ms), run)


def panel():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()))


def centre(k):
    column, row = k % COLUMNS, k // COLUMNS
    return ((column - (COLUMNS - 1) / 2.0) * STEP_X, ((ROWS - 1) / 2.0 - row) * STEP_Y)


def strands(scene, name, offset):
    mesh = scene.addMesh(name)
    with mesh.geometry as geo:
        accessor = geo.internalMesh.PolygonAccessor()
        for kind, points in ((lx.symbol.iPTYP_LINE, ZIGZAG), (lx.symbol.iPTYP_CURVE, SPLINE), (lx.symbol.iPTYP_LINE, STRAIGHT)):
            ids = tuple(geo.vertices.new((p[0] + offset[0], p[1] + offset[1], p[2])).id for p in points)
            storage = lx.object.storage('p', len(ids))
            storage.set(ids)
            accessor.New(kind, storage, len(ids), 0)
    return mesh


def build():
    scene = modo.Scene()
    render = scene.renderItem
    render.channel('resX').set(WIDTH)
    render.channel('resY').set(HEIGHT)
    render.channel('first').set(1)
    render.channel('last').set(1)
    camera = scene.renderCamera
    camera.position.set((0.0, 0.0, 11.8))
    camera.rotation.set((0.0, 0.0, 0.0), degrees=True)
    result['meshes'] = {}
    for k, (name, label, settings) in enumerate(CASES):
        mesh = strands(scene, 'Curves_' + name, centre(k))
        for channel in ('curves', 'radUnit', 'radius', 'polygons', 'sides', 'start', 'end'):
            if channel in settings:
                mesh.channel(channel).set(settings[channel])
        for channel in ('radGrad', 'rotGrad'):
            if channel in settings:
                keys = mesh.channel(channel).envelope.keyframes
                for value, at in settings[channel]:
                    keys.add(value, at)
        if 'angle' in settings:
            lx.eval('select.item {%s} set' % mesh.id)
            lx.eval('mesh.curveAngle %g mode:freeze' % settings['angle'])
        result['meshes'][name] = {c: mesh.channel(c).get() for c in ('curves', 'radUnit', 'radius', 'polygons', 'sides', 'start', 'end')}
    lx.eval('select.drop item')
    lx.eval('moonray.page preview')
    held['steps'] = list(ENGINES)
    held['began'] = time.monotonic()
    save()
    later(6000, next_step)


def engine_set(engine):
    from moonray_modo import native
    if 'xpu2' not in held:
        held['xpu2'] = native.xpu2
    native.xpu2 = held['xpu2'] if engine != 'moonray' else (lambda: False)


def next_step():
    if not held['steps']:
        sheet()
        finish()
        return
    engine = held['now'] = held['steps'].pop(0)
    engine_set(engine)
    held['started'] = time.monotonic()
    if engine == 'modo':
        lx.eval('!render.animation {%s} PNG' % (OUT / 'modo_frame'))
        later(500, wait_modo)
        return
    p = held.get('panel') or panel()
    if 'panel' not in held:
        held['panel'] = p
        p.renderer.image_object.connect(caught)
        p.renderer.image_ready.connect(caught)
    wanted = 'moonlightipr' if engine == 'moonlightipr' else 'moonray'
    if p.preview_engine.currentData() != wanted:
        p.preview_engine.setCurrentIndex(p.preview_engine.findData(wanted))
    held['last'] = None
    p.start_render()
    later(1000, wait_preview)


def caught(image):
    held['last'] = image.copy() if isinstance(image, QtGui.QImage) else str(image)


def wait_modo():
    found = sorted(OUT.glob('modo_frame*.png'))
    waited = time.monotonic() - held['started']
    if found and found[-1].stat().st_size > 0 and waited > 1.0:
        size = found[-1].stat().st_size
        if held.get('modo_size') == size:
            target = OUT / 'modo.png'
            found[-1].replace(target)
            held['files']['modo'] = target
            result['steps'].append({'engine': 'modo', 'seconds': round(waited, 1)})
            later(300, next_step)
            return
        held['modo_size'] = size
    if waited > 300:
        result['errors'].append('Modo did not render')
        later(300, next_step)
        return
    later(500, wait_modo)


def wait_preview():
    engine = held['now']
    p = held['panel']
    waited = time.monotonic() - held['started']
    # Done once nothing renders and a picture has come (none in 60 s: given up).
    if (p._rendering or waited < 2.0 or (held['last'] is None and waited < 60)) and waited < 300:
        later(500, wait_preview)
        return
    session = p.renderer.session
    entry = {'engine': engine, 'seconds': round(waited, 1), 'status': p.status.text(),
             'xpu2_active': getattr(session, 'xpu2_active', None), 'xpu2_refused': getattr(session, 'xpu2_refused', None),
             'info': p.image_info.text() if hasattr(p, 'image_info') else None,
             'notes': list(getattr(p.renderer, '_notes_held', []))[-5:]}
    last = held['last']
    image = last if isinstance(last, QtGui.QImage) else QtGui.QImage(str(last)) if last else QtGui.QImage()
    if image.isNull():
        image = p.preview.grab().toImage()
        entry['grabbed'] = True
    entry['size'] = (image.width(), image.height())
    target = OUT / ('%s.png' % engine)
    image.save(str(target))
    held['files'][engine] = target
    result['steps'].append(entry)
    later(500, next_step)


def sheet():
    """The three pictures side by side, each cell named as the case it shows."""
    cw = 560
    ch = int(cw * HEIGHT / WIDTH)
    header = 34
    image = QtGui.QImage(cw * len(ENGINES), header + ch, QtGui.QImage.Format_RGB32)
    image.fill(QtGui.QColor(24, 24, 24))
    painter = QtGui.QPainter(image)
    painter.setRenderHint(QtGui.QPainter.SmoothPixmapTransform)
    font = painter.font()
    titles = {'modo': "Modo's renderer", 'xpu2': 'MoonRay XPU2 (preview)', 'moonray': 'MoonRay (preview, XPU2 off)',
              'moonlightipr': 'MoonLightIPR (preview)'}
    for c, engine in enumerate(ENGINES):
        x = c * cw
        font.setPixelSize(17)
        painter.setFont(font)
        painter.setPen(QtGui.QColor(240, 240, 240))
        painter.drawText(QtCore.QRect(x, 0, cw, header), QtCore.Qt.AlignCenter, titles[engine])
        path = held['files'].get(engine)
        picture = QtGui.QImage(str(path)) if path else QtGui.QImage()
        if picture.isNull():
            painter.drawText(QtCore.QRect(x, header, cw, ch), QtCore.Qt.AlignCenter, 'missing')
            continue
        painter.drawImage(QtCore.QRect(x, header, cw, ch), picture)
        font.setPixelSize(12)
        painter.setFont(font)
        for k, (name, label, _) in enumerate(CASES):
            column, row = k % COLUMNS, k // COLUMNS
            painter.setPen(QtGui.QColor(255, 220, 120))
            painter.drawText(x + 6 + column * cw // COLUMNS, header + 4 + row * ch // ROWS + 12, label)
        painter.setPen(QtGui.QColor(60, 60, 60))
        painter.drawLine(x, header, x, header + ch)
    painter.end()
    image.save(str(OUT / 'curves_compare.png'))


def finish():
    if held.get('finished'):
        return
    held['finished'] = True
    result['seconds'] = round(time.monotonic() - held.get('began', time.monotonic()), 1)
    save()
    QtCore.QTimer.singleShot(1500, lambda: lx.eval('!app.quit'))


try:
    build()
except Exception:
    result['errors'].append('build: ' + traceback.format_exc())
    save()
    lx.eval('!app.quit')
