# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: a scene with two cameras in MoonLightIPR realtime, the second chosen (the user, 2026-12-03, of the Ring scene:
"moonlightIPR RT glitches when you use a second camera, the render appears to restart and goes into a loop", and Focus
should set the camera the preview renders through, not the first). PROBE_SCENE opened; its cameras, Modo's render
camera and the MoonRay camera rendered through (camera_choice) noted; PROBE_SWITCH (render, the default: Modo's render
camera made the other camera; choice: the preview window's camera choice) to the second; RT on with MoonLightIPR, and for
PROBE_WATCH seconds every status, every scene sent and every restart of the preview noted; then Focus picked at the
picture's centre and each camera's focus distance read before and after. Writes test-results/second-camera/report.json;
Modo then quits."""
import json
import os
import pathlib
import time
import traceback
import lx
import modo
from PySide2 import QtCore, QtWidgets

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\second-camera'))
out.mkdir(parents=True, exist_ok=True)
scene_path = os.environ.get('PROBE_SCENE', r'C:\Users\Raphael Tobar\Downloads\Ring_MoonRay_bundled2.lxo')
switch = os.environ.get('PROBE_SWITCH', 'render')
watch = float(os.environ.get('PROBE_WATCH', '40'))
result = {'scene': scene_path, 'switch': switch, 'statuses': [], 'sent': [], 'starts': []}
held = {'began': time.monotonic(), 'wall': time.time()}


def stamp():
    return round(time.monotonic() - held['began'], 2)


def save():
    try:
        from moonray_modo import terminal
        result['terminal'] = ['%7.2f %s %s: %s' % (when - held['wall'], kind, source, text[:220])
                              for _, when, kind, source, text in terminal.entries()
                              if not text.startswith(('@@MODO_TILES', '@@MODO_WORKERS', '@@MODO_GPU_WORKERS', '@@MODO_PROGRESS'))][-400:]
    except Exception:
        result['terminal_error'] = traceback.format_exc()[-500:]
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str))


def later(ms, step):
    def run():
        try:
            step()
        except Exception:
            result.setdefault('errors', []).append(step.__name__ + ': ' + traceback.format_exc())
            finish()
    QtCore.QTimer.singleShot(ms, run)


def panel():
    from moonray_modo.panel import Panel
    return next(w for w in QtWidgets.QApplication.allWidgets() if isinstance(w, Panel))


def cameras():
    from moonray_modo import camera_choice, entities
    s = modo.Scene()
    found = []
    for item in s.items('camera'):
        try:
            focus = item.channel('focusDist').get()
        except Exception:
            focus = None
        found.append({'name': item.name, 'id': item.id, 'moonray_class': entities.class_of(item),
                      'renders_through': camera_choice.rendering(item), 'focusDist': focus})
    return {'cameras': found, 'render_camera': getattr(s.renderCamera, 'name', None), 'choice': camera_choice.current(s),
            'choices': camera_choice.choices(s)}


def begin():
    result['before'] = cameras()
    save()
    s = modo.Scene()
    others = [c for c in s.items('camera') if c.id != s.renderCamera.id]
    if not others:
        result['errors'] = ['one camera only']
        finish()
        return
    second = others[0]
    result['second'] = second.name
    if switch == 'render':
        lx.eval('render.camera {%s}' % second.id)
    elif switch == 'none':
        pass  # the scene as saved (PROBE_SWITCH=none): its own render camera and camera choice
    else:
        from moonray_modo import camera_choice
        camera_choice.choose(second.id, s)
    result['after_switch'] = cameras()
    save()
    later(3000, rt_on)


def rt_on():
    p = panel()
    p.preview_engine.setCurrentIndex(p.preview_engine.findData('moonlightipr'))
    p.rt.click()
    result['rt_on_at'] = stamp()
    held['watch_until'] = time.monotonic() + watch
    if os.environ.get('PROBE_FLIP') == '1':
        # The preview window's camera menu used while RT runs: the Modo camera (entry 0), then back to the last entry.
        def pick(index):
            def step():
                p = panel()
                result.setdefault('flips', []).append((stamp(), index, p.camera.itemText(index)))
                p.camera.setCurrentIndex(index)
                p._camera_chosen(index)
                save()
            return step
        later(10000, pick(0))
        later(22000, lambda: pick(panel().camera.count() - 1)())
    later(250, look)


def look():
    p = panel()
    status = p.status.text()
    if not result['statuses'] or result['statuses'][-1][1] != status:
        result['statuses'].append((stamp(), status))
    if time.monotonic() < held['watch_until']:
        later(250, look)
        return
    result['rendered_camera'] = (getattr(p, '_asset_scene', None) or {}).get('camera', {}).get('identity')
    p.preview.image.save(str(out / 'realtime.png'))
    save()
    later(500, focus)


def focus():
    p = panel()
    rect = p.preview.image_rect()
    result['focus_before'] = cameras()['cameras']
    p.focus_at(QtCore.QPoint(int(rect.center().x()), int(rect.center().y())))
    result['focus_status'] = p.status.text()
    result['focus_after'] = cameras()['cameras']
    save()
    if p.rt.isChecked():
        p.rt.click()
    later(3000, finish)


def finish():
    result['done'] = True
    save()
    QtCore.QTimer.singleShot(4000, lambda: lx.eval('!app.quit'))


try:
    from moonray_modo import render as _render
    # Every scene the preview sends, and every start of a renderer: a loop shows as many.
    for name in ('start', 'restart', 'submit'):
        original = getattr(_render, name, None)
        if callable(original):
            def counted(*args, _original=original, _name=name, **kwargs):
                result['starts'].append((stamp(), _name))
                return _original(*args, **kwargs)
            setattr(_render, name, counted)
    from moonray_modo import host
    original_snapshot = host.snapshot

    def snapshot(*args, **kwargs):
        made = original_snapshot(*args, **kwargs)
        try:
            result['sent'].append((stamp(), (made or {}).get('camera', {}).get('identity')))
        except Exception:
            pass
        return made
    host.snapshot = snapshot
    lx.eval('!scene.open {%s} normal' % scene_path)
    result['opened_at'] = stamp()
    lx.eval('moonray.page preview')
    later(8000, begin)
except Exception:
    result['errors'] = [traceback.format_exc()]
    save()
    finish()
