# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: a film over the denoised beauty ("dwVintageFilter + Denoise") beside the film as rendered, in the preview window.

PROBE_SCENE: a scene with a dwVintageFilter, an ordinary camera named Camera and a dwVintageCamera; never saved. Rendered
through the ordinary camera with XPU2, MoonRay XPU and MoonLightIPR, the denoiser switched off and on, then followed with
RT on through the dwVintageCamera by MoonRay. Each step's picture, the buffers shown on the way to it, and how much
neighbouring pixels part (noise and grain) go to MOONRAY_PROBE_OUT; PROBE_KEEP=1 keeps every picture shown while MoonRay
XPU renders.
"""
import json
import os
import pathlib
import time
import traceback

import lx
import modo
from PySide2 import QtCore, QtGui

OUT = pathlib.Path(os.environ['MOONRAY_PROBE_OUT'])
OUT.mkdir(parents=True, exist_ok=True)
LONGEST = float(os.environ.get('PROBE_LONGEST', '30'))
KEEP = os.environ.get('PROBE_KEEP') == '1'
result = {'errors': [], 'steps': []}
held = {'ended': 0, 'pictures': 0, 'kept': 0, 'began': time.monotonic()}
# (name, what is done, the buffer to be shown at the end)
STEPS = [
    ('XPU2 rendered, the film', dict(renderer='xpu2', engine='moonray', buffer='film', render=True), 'film'),
    ('XPU2, the film + Denoise', dict(buffer='over'), 'over'),
    ('XPU2, Denoised Beauty', dict(buffer='denoised_beauty'), 'denoised_beauty'),
    ('XPU2, Beauty', dict(buffer='beauty'), 'beauty'),
    ('MoonRay XPU rendered, the film + Denoise', dict(renderer='moonray', buffer='over', render=True, keep=True), 'over'),
    ('MoonRay XPU, the film', dict(buffer='film'), 'film'),
    ('back to the film + Denoise', dict(buffer='over'), 'over'),
    ('denoiser off', dict(denoiser='off'), 'film'),
    ('denoiser on', dict(denoiser='optix'), 'over'),
    ('MoonLightIPR rendered, the film + Denoise', dict(engine='moonlightipr', buffer='over', render=True), 'over'),
    ('MoonLightIPR, the film', dict(buffer='film'), 'film'),
    ('RT through the dwVintageCamera, the film + Denoise', dict(renderer='xpu2', engine='moonray', camera='VintageCamera', buffer='over', rt=True), 'over'),
    ('RT, opened up', dict(channels={'dof_aperture': '2.8', 'physical_exposure': '0'}), 'over'),
    ('RT, the film', dict(buffer='film'), 'film'),
    ('RT, back to the film + Denoise', dict(buffer='over'), 'over'),
]
only = [s for s in os.environ.get('PROBE_STEPS', '').split(';') if s]
if only:
    STEPS = [s for s in STEPS if any(s[0].startswith(o) for o in only)]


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


def key_of(name):
    from moonray_modo import entities
    plain = entities.filter_key({'identity': held['filter']})
    return {'film': plain, 'over': entities.denoised_key(plain)}.get(name, name)


def name_of(key):
    return next((n for n in ('film', 'over') if key_of(n) == key), key)


def shown():
    return name_of((held['panel'].renderer.buffers.displayed or {}).get('key'))


def apart(image):
    """How far a pixel is from the mean of the four beside it, of 255, over the picture's middle: its noise and its grain."""
    if image.isNull():
        return None
    grey = image.convertToFormat(QtGui.QImage.Format_Grayscale8)
    data, stride, wide, high = bytes(grey.constBits()), grey.bytesPerLine(), grey.width(), grey.height()
    total = count = 0
    for y in range(high // 5, 4 * high // 5, 3):
        for x in range(wide // 5, 4 * wide // 5, 3):
            at = y * stride + x
            total += abs(4 * data[at] - data[at - 1] - data[at + 1] - data[at - stride] - data[at + stride])
            count += 1
    return round(total / (4.0 * max(1, count)), 3)


def build():
    from moonray_modo import entities
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    held['filter'] = next(i for i in modo.Scene().items() if entities.class_of(i) == 'VintageFilter').id
    held['cameras'] = {'VintageCamera': next(c.id for c in modo.Scene().items('camera') if entities.class_of(c) == 'VintageCamera'),
                       'Camera': next(c.id for c in modo.Scene().items('camera') if c.name == 'Camera')}
    lx.eval('moonray.page preview')
    later(7000, first)


def ended(*_):
    held['ended'] += 1


def picture(*_):
    """Every picture shown while a step waits: when, of which buffer, and kept where asked for."""
    held['pictures'] += 1
    if 'step' not in held:
        return
    held['way'].append((round(time.monotonic() - held['asked'], 2), shown()))
    if KEEP and held['step'].get('keep') and held['kept'] < 60:
        held['kept'] += 1
        QtCore.QTimer.singleShot(0, lambda n=held['kept']: held['panel'].preview.image.save(str(OUT / ('way-%02d.png' % n))))


def first():
    own_xpu2()
    from moonray_modo import native
    from moonray_modo.panel import live_panels
    # RT through the dwVintageCamera as MoonRay's, whose list has the films: an XPU2 that traces its glass would follow the
    # scene itself, with the beauty alone in the list.
    native.xpu2_traces_glass = lambda: False
    p = held['panel'] = next(iter(live_panels()))
    p.renderer.finished.connect(ended)
    p.renderer.image_object.connect(picture)
    p.renderer.image_ready.connect(picture)
    values = p._settings_values()
    p._store(display=dict(values['display'], view='aces', exposure=0.0), denoising=dict(values['denoising'], engine='optix'))
    look_through('Camera')
    later(1500, begin, 0)


def look_through(which):
    p = held['panel']
    p.preferences.set('preview_camera', held['cameras'][which])
    p._sync_cameras()


def begin(index):
    from moonray_modo import entities, native
    p, (name, does, wanted) = held['panel'], STEPS[index]
    held.update(step=does, way=[], asked=time.monotonic(), since=held['ended'])
    if 'renderer' in does:
        p.preferences.store.setValue('xpu2/renderer', does['renderer'])
        native.settings_forget()
    if 'engine' in does and p.preview_engine.currentData() != does['engine']:
        p.preview_engine.setCurrentIndex(p.preview_engine.findData(does['engine']))
    if 'camera' in does:
        look_through(does['camera'])
    if 'denoiser' in does:
        p._store(denoising=dict(p._settings_values()['denoising'], engine=does['denoiser']))
    if 'buffer' in does:
        row = p.buffer.findData(key_of(does['buffer']))
        held['row'] = [row, row >= 0 and bool(p.buffer.view().isRowHidden(row))]
        p.buffer.setCurrentIndex(row)
        p.buffer.activated.emit(row)
    for channel, value in does.get('channels', {}).items():
        lx.eval('channel.value %s channel:{%s:%s}' % (value, held['cameras']['VintageCamera'], entities.CHANNEL_PREFIX + channel))
    if does.get('render'):
        p.start_render()
    if does.get('rt'):
        p.rt.click()
    later(300, waited, index)


def waited(index):
    """The step is looked at once the buffer it is for has stood for a second and a half, its render ended; or after LONGEST."""
    p, (name, does, wanted) = held['panel'], STEPS[index]
    now = time.monotonic()
    there = shown() == wanted and (not does.get('render') or held['ended'] > held['since']) and p.renderer.buffers.job is None
    held['stood'] = held.get('stood') or now if there else None
    if (there and now - held['stood'] > 1.5) or now - held['asked'] > LONGEST:
        held['stood'] = None
        look(index, there)
    else:
        later(100, waited, index)


def look(index, there):
    p, (name, does, wanted) = held['panel'], STEPS[index]
    image = p.preview.image.convertToFormat(QtGui.QImage.Format_RGB888)
    image.save(str(OUT / ('%02d %s.png' % (index, name.replace('+', 'over')))))
    way = [w for k, w in enumerate(held['way']) if k == 0 or w[1] != held['way'][k - 1][1]]
    listed = [(p.buffer.itemText(row), bool(p.buffer.view().isRowHidden(row))) for row in range(p.buffer.count())]
    frame = p.renderer.buffers.frame or {}
    result['steps'].append({
        'step': name, 'right': bool(there), 'seconds': round(time.monotonic() - held['asked'], 1), 'shown': shown(), 'chosen': p.buffer.currentText(), 'way': way, 'pictures': len(held['way']),
        'apart of 255': apart(image), 'size': [image.width(), image.height()], 'info': p.image_info.text(), 'status': p.status.text()[:160],
        'films listed': [t for t in listed if 'Filter' in t[0] or 'Denois' in t[0]], 'files': sorted(name_of(k) for k in frame.get('files', {})),
        'xpu2 active': getattr(p.renderer.session, 'xpu2_active', None), 'notices': p.warnings.toPlainText()[:400],
        'fatal': [line[:200] for line in str(getattr(p.renderer, 'log', '')).splitlines() if 'Fatal' in line or 'ERROR' in line][-3:],
        'log': [] if there else [line[:240] for line in str(getattr(p.renderer, 'log', '')).splitlines()[-25:]]})
    save()
    if index + 1 < len(STEPS):
        later(200, begin, index + 1)
    else:
        later(300, finish)


def own_xpu2():
    """MOONRAY_PROBE_XPU2_RUNTIME: XPU2 from there, not from the test profile's kit, whose runtimes no launch refreshes. The
    devices, asked as the window opened, are asked again of that one."""
    if os.environ.get('MOONRAY_PROBE_XPU2_RUNTIME'):
        from moonray_modo import devices, native
        native.xpu2_runtime = lambda: pathlib.Path(os.environ['MOONRAY_PROBE_XPU2_RUNTIME'])
        native._XPU2_AVAILABLE[:] = []
        result['xpu2_runtime'] = os.environ['MOONRAY_PROBE_XPU2_RUNTIME']
        result['devices'] = [devices.listed(again=True), devices.mode()]


def finish():
    if held.get('finished'):
        return
    held['finished'] = True
    result['took'] = round(time.monotonic() - held['began'], 1)
    try:
        p = held['panel']
        if p.rt.isChecked():
            p.rt.click()
        p.preferences.store.remove('xpu2/renderer')
        p.preferences.set('preview_camera', '')
    except Exception:
        result['errors'].append('put back: ' + traceback.format_exc())
    save()
    QtCore.QTimer.singleShot(1500, lambda: lx.eval('!app.quit'))


try:
    build()
except Exception:
    result['errors'].append('build: ' + traceback.format_exc())
    save()
    lx.eval('!app.quit')
