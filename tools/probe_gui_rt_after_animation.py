# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A tester (2026-11-29): after rendering the animation and going back to the timeline, starting realtime says "Render
unavailable: Motion blur cannot change visibility: mesh262|evaluated_material_3|0". This probe opens the scene
(MOONRAY_PROBE_SCENE), renders frames 0 to 2 with motion blur by Render Animation's engine (MOONRAY_PROBE_ENGINE:
moonlightipr or xpu2), goes back to frame 0, switches realtime on and notes the preview's status line, each step to
test-results/rt-after-animation/steps-<engine>.txt.

    python tools/launch_gui_probe.py probe_gui_rt_after_animation.py --timeout 900"""
import os
import pathlib
import time
import traceback

import lx
import modo
from PySide2 import QtCore

ENGINE = os.environ.get('MOONRAY_PROBE_ENGINE', 'moonlightipr')
OUT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\rt-after-animation')
OUT.mkdir(parents=True, exist_ok=True)
FRAMES = OUT / ('frames-' + ENGINE)
FRAMES.mkdir(exist_ok=True)
LOG = open(OUT / ('steps-%s.txt' % ENGINE), 'w', encoding='utf-8')
held = {'began': time.monotonic()}


def note(text):
    LOG.write('%7.1f %s\n' % (time.monotonic() - held['began'], text))
    LOG.flush()


def panel():
    from moonray_modo.panel import live_panels
    panels = live_panels()
    return panels[0] if panels else None


def later(ms, call):
    def run():
        try:
            call()
        except Exception:
            note('EXCEPTION ' + traceback.format_exc().replace('\n', ' | ')[-1500:])
            finish()
    QtCore.QTimer.singleShot(int(ms), run)


def status():
    p = panel()
    return p.status.text()[:300] if p is not None else 'no panel'


def setup():
    lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    note('opened; frame %s' % round(lx.service.Selection().GetTime() * modo.Scene().fps))
    lx.eval('moonray.page preview')
    later(5000, animate)


def animate():
    p = panel()
    if p is None:
        note('no panel yet')
        later(2000, animate)
        return
    fps = float(modo.Scene().fps)
    if ENGINE == 'moonlightipr':
        from moonray_modo.playblast import MoonLightIPRAnimation
        from moonray_modo.panel_tools import moonlightipr_render_samples
        widest = int(modo.Scene().renderItem.channel('resX').get())
        sequence = MoonLightIPRAnimation(p, str(FRAMES), 0, 2, fps, step=1, prefix='frame', width=widest,
                                         samples=min(64, moonlightipr_render_samples()), motion=True, digits=4, export_as=None,
                                         missing=False, denoise=False)
    else:
        from moonray_modo.animation import Sequence
        p.preferences.set('xpu2/renderer', 'xpu2')
        sequence = Sequence(p, str(FRAMES), 0, 2, fps, True, step=1, prefix='frame', missing=False, export_as=None, digits=4,
                            engine='xpu2')
    if p.ipr_mode.isChecked():
        p.ipr_mode.setChecked(False)
    p.stop()
    p._output_view()
    p.sequence = sequence
    sequence.start()
    note('Render Animation started (%s, motion blur on): %s' % (ENGINE, status()))
    held['waited'] = 0
    later(3000, wait_animation)


def wait_animation():
    p = panel()
    held['waited'] += 3
    busy = p._output_busy() if p is not None else False
    if busy and held['waited'] < 600:
        if held['waited'] % 30 == 0:
            note('  rendering... %s' % status())
        later(3000, wait_animation)
        return
    note('Render Animation done (%s s): %s; frames written: %d' % (held['waited'], status(), len(list(FRAMES.glob('*.exr')))))
    lx.eval('select.time 0.0')
    note('back to frame 0')
    later(2000, realtime)


def realtime():
    p = panel()
    if not p.rt.isChecked():
        p.rt.click()
    note('realtime on: %s' % status())
    held['looks'] = 0
    later(3000, look)


def look():
    held['looks'] += 1
    note('  status: %s' % status())
    if held['looks'] < 6:
        later(3000, look)
    else:
        finish()


def finish():
    note('done')
    LOG.close()
    QtCore.QTimer.singleShot(1500, lambda: lx.eval('!app.quit'))


try:
    setup()
except Exception:
    note('setup EXCEPTION ' + traceback.format_exc().replace('\n', ' | '))
    finish()
