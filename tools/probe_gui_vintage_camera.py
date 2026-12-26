# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: dwVintageCamera and dwVintageFilter in a test Modo, as an artist makes them (the user, 2026-12-22: "integrate
astras push"). Four lit balls, the nearest in focus; a dwVintageCamera (moonray.entity.add) made the render camera, its
Helios at f/2 focused on the near ball; a dwVintageFilter named Film on Portra 400. The preview with MoonRay: XPU2 renders
the scene, or one that does not trace the glass leaves it to MoonRay XPU and says why (report.json: xpu2_active, notices);
the beauty and the Film buffer kept. Then MoonLightIPR, the same glass in it.
Writes test-results/vintage-camera-gui/{beauty,film,moonlightipr}.png and report.json; Modo then quits.
Another lens: MOONRAY_PROBE_LENS (its lens_model), its film MOONRAY_PROBE_FILM_WIDTH (mm), a square picture
MOONRAY_PROBE_SQUARE=1, and MOONRAY_PROBE_OUT another folder for the results; MOONRAY_PROBE_XPU2_RUNTIME an XPU2 to test in
place of the kit's."""
import json
import os
import pathlib
import shutil
import time
import traceback

import lx
import modo
from PySide2 import QtCore, QtGui

OUT = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\vintage-camera-gui')
LENS = int(os.environ.get('MOONRAY_PROBE_LENS') or 0)
FILM_WIDTH = float(os.environ.get('MOONRAY_PROBE_FILM_WIDTH') or 0)
SQUARE = os.environ.get('MOONRAY_PROBE_SQUARE') == '1'
shutil.rmtree(str(OUT), ignore_errors=True)
OUT.mkdir(parents=True, exist_ok=True)
result = {'errors': [], 'steps': []}
held = {}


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


def build():
    from moonray_modo import entities
    scene = modo.Scene()
    for x, z, size in ((0.0, 0.0, 0.5), (-1.2, -3.0, 0.4), (1.3, -6.0, 0.4), (0.4, -10.0, 0.5)):
        lx.eval('select.typeFrom item')
        lx.eval('item.create mesh')
        lx.eval('tool.set prim.sphere on')
        for axis, value in (('cenX', x), ('cenY', size), ('cenZ', z), ('sizeX', size), ('sizeY', size), ('sizeZ', size)):
            lx.eval('tool.attr prim.sphere %s %s' % (axis, value))
        lx.eval('tool.apply')
        lx.eval('tool.set prim.sphere off')
    before = {item.id for item in scene.items('camera')}
    lx.eval('moonray.entity.add VintageCamera')
    camera = next(item for item in scene.items('camera') if item.id not in before)
    held['camera'] = camera.id
    camera.position.set((0.0, 0.6, 4.0))
    camera.rotation.set((0.0, 0.0, 0.0), degrees=True)
    lx.eval('render.camera {%s}' % camera.id)
    lx.eval('select.item {%s} set' % camera.id)
    for name, value in (('dof', 'true'), ('fStop', '2.0'), ('focusDist', '4.0')):
        try:
            lx.eval('item.channel camera$%s %s' % (name, value))
        except Exception as exc:
            result.setdefault('set_errors', {})[name] = str(exc)
    if LENS:
        camera.channel(entities.CHANNEL_PREFIX + 'lens_model').set(LENS)
    if FILM_WIDTH:
        camera.channel(entities.CHANNEL_PREFIX + 'film_width_aperture').set(FILM_WIDTH)
    result['camera'] = {'id': camera.id, 'type': camera.type,
                        'lens_model': camera.channel(entities.CHANNEL_PREFIX + 'lens_model').get(),
                        'film_width': camera.channel(entities.CHANNEL_PREFIX + 'film_width_aperture').get(),
                        'lens': [label for i, _, label in entities.choice_labels('VintageCamera', 'lens_model') if i == LENS],
                        'lenses': len(entities.choice_labels('VintageCamera', 'lens_model'))}
    filters = entities.item_type('VintageFilter')
    before = {item.id for item in scene.items(filters, superType=False)}
    lx.eval('moonray.entity.add VintageFilter')
    film = next(item for item in scene.items(filters, superType=False) if item.id not in before)
    film.name = 'Film'
    film.channel(entities.CHANNEL_PREFIX + 'stock').set(3)
    result['film'] = {'id': film.id, 'stock': film.channel(entities.CHANNEL_PREFIX + 'stock').get(),
                      'input': film.channel(entities.CHANNEL_PREFIX + 'input').get()}
    render = scene.renderItem
    render.channel('resX').set(480)
    render.channel('resY').set(480 if SQUARE else 320)
    # (MoonRay's Pixel Samples is greyed while XPU2 is the renderer chosen, as it is by default: the scene's own samples
    # are kept. A command that fails shows Modo's dialog and holds the probe: none here can.)
    lx.eval('moonray.page preview')
    held['began'] = time.monotonic()
    save()
    later(6000, first)


def grab(name):
    p = held['panel']
    last = held.get('last')
    image = last if isinstance(last, QtGui.QImage) else QtGui.QImage(str(last)) if last else QtGui.QImage()
    if image.isNull():
        image = p.preview.grab().toImage()
    image.save(str(OUT / (name + '.png')))
    return (image.width(), image.height())


def caught(image):
    held['last'] = image.copy() if isinstance(image, QtGui.QImage) else str(image)


def render(engine, then):
    p = held['panel']
    if p.preview_engine.currentData() != engine:
        p.preview_engine.setCurrentIndex(p.preview_engine.findData(engine))
    held['last'] = None
    held['statuses'] = []
    held['started'] = time.monotonic()
    p.start_render()
    held['then'] = then
    later(1000, wait)


def wait():
    p = held['panel']
    said = p.status.text()
    if said and (not held['statuses'] or held['statuses'][-1] != said):
        held['statuses'].append(said)
    waited = time.monotonic() - held['started']
    if (p._rendering or waited < 2.0 or (held['last'] is None and waited < 90)) and waited < 240:
        later(500, wait)
        return
    held['then']()


def step(name):
    p = held['panel']
    session = p.renderer.session
    entry = {'step': name, 'seconds': round(time.monotonic() - held['started'], 1), 'statuses': held['statuses'],
             'xpu2_active': getattr(session, 'xpu2_active', None), 'xpu2_refused': getattr(session, 'xpu2_refused', None),
             'info': p.image_info.text(), 'buffer': p.buffer.currentText(),
             'buffers': [p.buffer.itemText(i) for i in range(p.buffer.count())],
             'notices': p.warnings.toPlainText()[-800:] if hasattr(p, 'warnings') else None,
             'log_lines': [line for line in str(getattr(p.renderer, 'log', '')).splitlines()
                           if 'Vintage' in line or 'vintage' in line or 'Error' in line][:20]}
    result['steps'].append(entry)
    return entry


def own_xpu2():
    """MOONRAY_PROBE_XPU2_RUNTIME: XPU2 from there, not from the test profile's kit, whose runtimes no launch refreshes. The
    devices, asked as the window opened, are asked again of that one."""
    if os.environ.get('MOONRAY_PROBE_XPU2_RUNTIME'):
        from moonray_modo import devices, native
        native.xpu2_runtime = lambda: pathlib.Path(os.environ['MOONRAY_PROBE_XPU2_RUNTIME'])
        native._XPU2_AVAILABLE[:] = []
        result['xpu2_runtime'] = os.environ['MOONRAY_PROBE_XPU2_RUNTIME']
        result['devices'] = [devices.listed(again=True), devices.mode()]


def first():
    own_xpu2()
    p = held['panel'] = panel()
    p.renderer.image_object.connect(caught)
    p.renderer.image_ready.connect(caught)
    render('moonray', after_moonray)


def after_moonray():
    entry = step('moonray')
    entry['picture'] = grab('beauty')
    index = held['panel'].buffer.findText('Film')
    entry['film_index'] = index
    if index >= 0:
        held['last'] = None
        held['panel'].buffer.setCurrentIndex(index)
        later(4000, after_film)
    else:
        render('moonlightipr', after_moonlightipr)


def after_film():
    entry = step('film buffer')
    entry['picture'] = grab('film')
    render('moonlightipr', after_moonlightipr)


def after_moonlightipr():
    entry = step('moonlightipr')
    entry['picture'] = grab('moonlightipr')
    finish()


def finish():
    if held.get('finished'):
        return
    held['finished'] = True
    save()
    QtCore.QTimer.singleShot(1500, lambda: lx.eval('!app.quit'))


try:
    build()
except Exception:
    result['errors'].append('build: ' + traceback.format_exc())
    save()
    lx.eval('!app.quit')
