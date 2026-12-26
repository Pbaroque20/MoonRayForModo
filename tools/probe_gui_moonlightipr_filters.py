# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: display filters in MoonLightIPR, as an artist uses them (the user, 2026-12-22: "make moonlightIPR support the
display filters"). A lit ball, a dwVintageFilter named Film on Silver monochrome (black and white), MoonLightIPR as the
preview. The Film buffer is in its list and stays chosen; the picture is grey, Beauty in colour; Export AOVs offers Film
and writes it beside Beauty and Alpha, and what was looked at comes back; another stock renders in colour. No notice says
MoonLightIPR does not show it. Writes test-results/moonlightipr-filters-gui/ and report.json; Modo then quits."""
import json
import os
import pathlib
import shutil
import time
import traceback

import lx
import modo
from PySide2 import QtCore, QtGui

OUT = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\moonlightipr-filters-gui')
shutil.rmtree(str(OUT), ignore_errors=True)
OUT.mkdir(parents=True, exist_ok=True)
result = {'errors': [], 'steps': {}}
held = {}


def save():
    (OUT / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def later(ms, step, *arguments):
    def run():
        try:
            step(*arguments)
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
    lx.eval('item.create mesh')
    lx.eval('tool.set prim.sphere on')
    for axis, value in (('cenY', 0.5), ('sizeX', 0.5), ('sizeY', 0.5), ('sizeZ', 0.5)):
        lx.eval('tool.attr prim.sphere %s %s' % (axis, value))
    lx.eval('tool.apply')
    lx.eval('tool.set prim.sphere off')
    # The default material, orange: grey on black and white film, not in the beauty.
    for item in scene.items('advancedMaterial'):
        item.channel('diffCol.R').set(0.9)
        item.channel('diffCol.G').set(0.35)
        item.channel('diffCol.B').set(0.05)
    filters = entities.item_type('VintageFilter')
    before = {item.id for item in scene.items(filters, superType=False)}
    lx.eval('moonray.entity.add VintageFilter')
    film = next(item for item in scene.items(filters, superType=False) if item.id not in before)
    film.name = 'Film'
    film.channel(entities.CHANNEL_PREFIX + 'stock').set(2)
    held['film'], held['key'] = film, entities.filter_key({'identity': film.id})
    held['stock'] = entities.CHANNEL_PREFIX + 'stock'
    scene.renderItem.channel('resX').set(480)
    scene.renderItem.channel('resY').set(320)
    lx.eval('moonray.page preview')
    later(6000, first)


def shown(p):
    """The buffers listed, in order: those not hidden."""
    view = p.buffer.view()
    return [p.buffer.itemText(i) for i in range(p.buffer.count()) if not view.isRowHidden(i)]


def colour(p):
    """How far the shown picture's pixels are from grey, at most and on average, in 8-bit steps."""
    image = p.preview.image.convertToFormat(QtGui.QImage.Format_RGB888)
    apart = []
    for y in range(0, image.height(), 7):
        for x in range(0, image.width(), 7):
            c = QtGui.QColor(image.pixel(x, y))
            apart.append(max(c.red(), c.green(), c.blue()) - min(c.red(), c.green(), c.blue()))
    return {'most': max(apart), 'mean': round(sum(apart) / len(apart), 2), 'size': [image.width(), image.height()]}


def quiet(p):
    # (A film MoonLightIPR's session makes itself is shown as it comes, and its numbers follow once it is left alone.)
    live, film = p.renderer.live_filters, p.renderer.film_key and p.renderer.buffers.ready_shown
    return not p._rendering and live.busy is None and not live.waiting and not p.renderer.buffers.busy() and not film


def when(ready, then, seconds=240, calm=3):
    """then once ready() has held for calm looks, a third of a second apart."""
    ends = time.monotonic() + seconds
    state = {'calm': 0}

    def look():
        state['calm'] = state['calm'] + 1 if ready() else 0
        if state['calm'] >= calm:
            then()
        elif time.monotonic() > ends:
            raise RuntimeError('waited %d s: %s' % (seconds, held['panel'].status.text()))
        else:
            later(330, look)
    later(330, look)


def note(name, **more):
    p = held['panel']
    p.preview.image.convertToFormat(QtGui.QImage.Format_RGB888).save(str(OUT / (name + '.png')))
    result['steps'][name] = dict(buffer=p.buffer.currentText(), colour=colour(p), status=p.status.text(), info=p.image_info.text(),
                                 notices=p.warnings.toPlainText()[-600:], **more)
    save()


def first():
    p = held['panel'] = panel()
    p.preview_engine.setCurrentIndex(p.preview_engine.findData('moonlightipr'))
    row = p.buffer.findData(held['key'])
    result['listed'] = {'film_row': row, 'shown': shown(p)}
    p.buffer.setCurrentIndex(row)
    p.start_render()
    when(lambda: quiet(p) and p.renderer.buffers.progressive_frames.get(held['key']) is not None, film_done)


def film_done():
    p = held['panel']
    result['listed']['shown'] = shown(p)
    result['film_made_by'] = 'the session' if p.renderer.film_key else 'modo_display_filters.exe'
    note('film')
    snapshot, names = p._moonlightipr_listing()
    result['export'] = {'offered': [label for _, label in names]}
    frame, folder = p._moonlightipr_fetch(['beauty', held['key'], 'alpha'])
    result['export'].update(written=sorted(frame['files']), skipped=list(p._moonlightipr_skipped))
    for key, path in frame['files'].items():
        shutil.copyfile(str(path), str(OUT / ('export-%s.exr' % key)))
    shutil.rmtree(str(folder), ignore_errors=True)
    when(lambda: quiet(p), after_export, 60)


def after_export():
    note('after_export')
    p = held['panel']
    p.buffer.setCurrentIndex(p.buffer.findData('beauty'))
    when(lambda: quiet(p), beauty_done, 60)


def beauty_done():
    note('beauty')
    p = held['panel']
    # Portra 400: by a command, as Modo takes an edit from a timer no other way.
    lx.eval('select.item {%s} set' % held['film'].id)
    lx.eval('item.channel name:{%s} value:3 item:{%s}' % (held['stock'], held['film'].id))
    result['stock_now'] = held['film'].channel(held['stock']).get()
    p.buffer.setCurrentIndex(p.buffer.findData(held['key']))
    p.start_render()
    held['before'] = p.renderer.moonlightipr_serial
    when(lambda: quiet(p), portra_done)


def portra_done():
    note('portra')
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
    result['errors'].append(traceback.format_exc())
    save()
    lx.eval('app.quit')
save()
