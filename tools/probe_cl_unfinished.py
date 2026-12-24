# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: the safety net of reading meshes on many threads (unfinished.py). PROBE_SCENE is read whole, and a line added to
PROBE_OUT_FILE: how many meshes were read straight, or why none were. PROBE_STOP=1: this Modo ends itself while they are being
read, as by a crash. Run with a LOCALAPPDATA of its own: a scene stopped so is read by the render cache alone the next time, and
after a second such scene so is a third that was never stopped."""
import ctypes
import json
import os
import threading
import time

import lx
from moonray_modo import evaluated, geometry_cache, scene_reading, unfinished


def stop():
    while not list(unfinished._folder().glob(unfinished.MARKS % '*')):
        time.sleep(0.001)
    time.sleep(0.15)
    ctypes.windll.kernel32.TerminateProcess(ctypes.c_void_p(-1), 5)


lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
if os.environ.get('PROBE_STOP'):
    threading.Thread(target=stop, daemon=True).start()
began = time.perf_counter()
data = evaluated.capture(float(lx.service.Selection().GetTime()), displaced=False)
last = geometry_cache.LAST
with open(os.environ['PROBE_OUT_FILE'], 'a', encoding='utf-8') as to:
    to.write(json.dumps({'seconds': round(time.perf_counter() - began, 2), 'surfaces': len(data['surfaces']), 'read straight': last.get('straight'),
                         'not straight': last.get('straight_unfinished') or last.get('straight_error'),
                         'scenes noted': len(unfinished.notes(scene_reading.adapter_mark())),
                         'marks left': len(list(unfinished._folder().glob(unfinished.MARKS % '*')))}) + '\n')
