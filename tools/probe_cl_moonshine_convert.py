# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: Shader Tree -> MoonShine on a scene (MOONRAY_PROBE_SCENE), each progress step logged with its time, and
every thread's stack written each minute (faulthandler), so that a conversion that stops shows where. Writes
test-results/moonshine-convert/<scene>.log and the summary.

    $env:MOONRAY_PROBE_SCENE = 'C:\\...\\scene.lxo'; python tools/launch_cl_probe.py probe_cl_moonshine_convert.py --timeout 1800"""
import faulthandler
import os
import pathlib
import time
import traceback

import lx

scene = pathlib.Path(os.environ['MOONRAY_PROBE_SCENE'])
out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\moonshine-convert')
out.mkdir(parents=True, exist_ok=True)
log_path = out / (scene.stem + '.log')
stacks = open(out / (scene.stem + '.stacks.txt'), 'w')
faulthandler.dump_traceback_later(60, repeat=True, file=stacks)
began = time.perf_counter()


def log(text):
    with log_path.open('a', encoding='utf-8') as f:
        f.write('%8.2f  %s\n' % (time.perf_counter() - began, text))


log_path.write_text('', encoding='utf-8')
try:
    from moonray_modo import shader_tree_dialog
    original = shader_tree_dialog.Progress.step

    def step(self, text, done=None, total=None):
        log('step: %s (%s/%s)' % (text, done, total))
        return original(self, text, done, total)
    shader_tree_dialog.Progress.step = step
    log('opening %s' % scene)
    lx.eval('!scene.open {%s} normal' % scene)
    log('opened')
    lines = shader_tree_dialog.run(choice='current', show=False)
    log('done')
    for line in lines:
        log('summary: ' + line)
except Exception:
    log('error: ' + traceback.format_exc())
finally:
    faulthandler.cancel_dump_traceback_later()
    stacks.close()
lx.out('moonshine convert probe written')
