# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: the renderers kept loaded for one scene are ended as soon as another scene is current in Modo, and never run
beside the next scene's (the user, 2026-12-22: "if the user changes scenes, any session process should get killed",
"this is to mitigate gpu issues"). A ball rendered on MoonRay (XPU2); once XPU2 has had it some seconds, a new scene:
within a second its process should be gone (killed, not started again), one line of the Render Log saying so and the
status line nothing ("keep the status session indications silent"). The new scene rendered: one renderer process alone. Back to the first scene (scene.set): the second scene's process gone
in turn. Writes test-results/scene-sessions-gui/report.json; Modo then quits."""
import ctypes
import json
import pathlib
import shutil
import subprocess
import time
import traceback

import lx
import modo
from PySide2 import QtCore

OUT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\scene-sessions-gui')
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


def alive(pid):
    """Whether a process is still there: asked of Windows, never signalled (os.kill would end it)."""
    if not pid:
        return False
    kernel = ctypes.windll.kernel32
    handle = kernel.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return False
    code = ctypes.c_ulong()
    told = kernel.GetExitCodeProcess(handle, ctypes.byref(code))
    kernel.CloseHandle(handle)
    return bool(told) and code.value == 259


def renderers():
    """The renderer processes running on this machine (MoonRay, XPU2, MoonLightIPR): image name and process ID."""
    out = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'], capture_output=True, text=True, creationflags=0x08000000).stdout
    found = []
    for line in out.splitlines():
        cells = [cell.strip('"') for cell in line.split('","')]
        if len(cells) > 1 and cells[0].lower().startswith(('moonray', 'moonlight')):
            found.append((cells[0], int(cells[1])))
    return found


def panel():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()))


def state(step):
    p = held['panel']
    session = p.renderer.session
    pid = session.process.processId() if session.running() else 0
    entry = {'step': step, 'at': round(time.monotonic() - held['began'], 2), 'scene': modo.Scene().name,
             'session_running': session.running(), 'xpu2_active': getattr(session, 'xpu2_active', None), 'pid': pid,
             'moonlightipr_running': p.renderer.moonlightipr.running(), 'rendering': p._rendering,
             'status': p.status.text(), 'processes': renderers(),
             'watched_pid_alive': alive(held.get('pid'))}
    result['steps'].append(entry)
    return entry


def ball(name):
    scene = modo.Scene()
    mesh = scene.addMesh(name)
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('tool.set prim.sphere on')
    lx.eval('tool.reset')
    for axis in ('sizeX', 'sizeY', 'sizeZ'):
        lx.eval('!tool.attr prim.sphere %s 0.6' % axis)
    lx.eval('tool.doApply')
    lx.eval('tool.set prim.sphere off')
    camera = scene.renderCamera
    camera.position.set((0.0, 0.0, 3.0))
    camera.rotation.set((0.0, 0.0, 0.0), degrees=True)
    scene.renderItem.channel('resX').set(320)
    scene.renderItem.channel('resY').set(240)


def build():
    ball('Ball')
    held['first'] = modo.Scene().name
    lx.eval('moonray.page preview')
    later(6000, start)


def start():
    p = held['panel'] = panel()
    p.preview_engine.setCurrentIndex(p.preview_engine.findData('moonray'))
    held['began'] = time.monotonic()
    p.start_render()
    held['tries'] = 0
    later(1000, wait_first)


def wait_first():
    """The first scene's XPU2 up and some seconds into its render."""
    entry = state('first scene rendering')
    held['tries'] += 1
    if entry['session_running'] and entry['xpu2_active']:
        held.setdefault('up', time.monotonic())
    if held.get('up') and time.monotonic() - held['up'] > 8:
        held['pid'] = entry['pid']
        result['first_pid'] = entry['pid']
        held['switched'] = time.monotonic()
        lx.eval('scene.new')
        held['looks'] = 0
        later(250, after_new)
        return
    if held['tries'] > 120:
        result['errors'].append('the first scene never had XPU2 running')
        finish()
        return
    later(1000, wait_first)


def after_new():
    entry = state('after scene.new')
    entry['since_switch'] = round(time.monotonic() - held['switched'], 2)
    held['looks'] += 1
    if held['looks'] == 3:
        # Its ball made a moment after (made in the step that made the scene, Modo refused it: "bad result").
        try:
            ball('Ball two')
        except Exception:
            result['errors'].append('second ball: ' + traceback.format_exc().splitlines()[-1])
    if held['looks'] < 16:
        later(250, after_new)
        return
    result['notes'] = list(getattr(held['panel'].renderer, '_notes_held', []))
    p = held['panel']
    held['pid'] = None
    held['tries'] = 0
    held.pop('up', None)
    p.start_render()
    later(1000, wait_second)


def wait_second():
    entry = state('second scene rendering')
    held['tries'] += 1
    if entry['session_running'] and entry['xpu2_active']:
        held.setdefault('up', time.monotonic())
    if held.get('up') and time.monotonic() - held['up'] > 8:
        held['pid'] = entry['pid']
        result['second_pid'] = entry['pid']
        result['second_processes'] = entry['processes']
        back()
        return
    if held['tries'] > 120:
        result['errors'].append('the second scene never had XPU2 running')
        finish()
        return
    later(1000, wait_second)


def back():
    """Back to the first scene, by scene.set (the index of the first is looked for)."""
    held['switched'] = time.monotonic()
    for index in (1, 0, 2):
        try:
            lx.eval('scene.set %d' % index)
        except Exception:
            continue
        if modo.Scene().name == held['first']:
            result['back_with'] = index
            break
    held['looks'] = 0
    later(250, after_back)


def after_back():
    entry = state('after scene.set back')
    entry['since_switch'] = round(time.monotonic() - held['switched'], 2)
    held['looks'] += 1
    if held['looks'] < 16:
        later(250, after_back)
        return
    result['notes_after_back'] = list(getattr(held['panel'].renderer, '_notes_held', []))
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
