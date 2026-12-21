# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: Smart Render and Safe Denoising in the picture's right-click menu (the user, 2026-12-21: "smart render/safe
denoise should not apply to RT XPU moonray and moonray LS"; "safe denoising, right click menu shoudl be either on/off,
because the denoiser method would be driven by render settings"). A cube; the menu built as a right-click builds it
(panel._image_menu) for: a MoonRay render, MoonRay LS, RT with MoonRay on the standard XPU (XPU2 switched off for this
Modo alone), and with Render Settings' Denoiser Off. For each: whether Smart Render and Safe Denoising are greyed and
why, Safe Denoising's entries, and the words at the foot of the picture; under RT, whether the renderer watches for
Smart Render or saves for Safe Denoising. Writes test-results/smart-safe-quick/report.json; Modo then quits."""
import json
import pathlib
import traceback

import lx
import modo
from PySide2 import QtCore

OUT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\smart-safe-quick')
OUT.mkdir(parents=True, exist_ok=True)
result = {'cases': {}, 'errors': []}
held = {}


def save():
    (OUT / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def later(ms, step):
    def run():
        try:
            step()
        except Exception:
            result['errors'].append(traceback.format_exc())
            finish()
        save()
    QtCore.QTimer.singleShot(int(ms), run)


def build():
    scene = modo.Scene()
    mesh = scene.addMesh('Cube')
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('tool.set prim.cube on')
    lx.eval('tool.reset')
    lx.eval('tool.doApply')
    lx.eval('tool.set prim.cube off')
    scene.renderCamera.position.set((0.0, 0.0, 4.0))
    scene.renderItem.channel('resX').set(320)
    scene.renderItem.channel('resY').set(240)
    lx.eval('moonray.page preview')
    later(5000, start)


def panel():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()))


def denoising(**changes):
    p = held['panel']
    stored = dict(p._settings_values()['denoising'])
    stored.update(changes)
    p._store(denoising=stored)


def look(name):
    p = held['panel']
    menu = held['menu'] = p._image_menu(QtCore.QPoint(10, 10))
    smart, safe = p._smart_menu, p._safe_menu
    renderer = p.renderer
    result['cases'][name] = {
        'engine': p.preview_engine.currentData(), 'rt': p.ipr_mode.isChecked(), 'following': p._following,
        'away': p._denoise_switches_away(),
        'smart_enabled': smart.isEnabled(), 'smart_tip': smart.toolTip(),
        'safe_enabled': safe.isEnabled(), 'safe_tip': safe.toolTip(),
        'safe_entries': [(a.text(), a.isChecked(), a.isEnabled()) for a in safe.actions()],
        'hud': p._hud_words(),
        'renderer_smart': getattr(renderer, 'smart', None) is not None,
        'renderer_safe_files': len(getattr(renderer, 'safe_files', None) or []),
        'snapshot_realtime': bool(((getattr(renderer, 'active', None) or {}).get('snapshot') or {}).get('_realtime')),
        'status': p.status.text()}
    menu.deleteLater()


def start():
    p = held['panel'] = panel()
    p.preview_engine.setCurrentIndex(p.preview_engine.findData('moonray'))
    denoising(engine='optix', safe=False, smart='medium')
    look('moonray render, smart on')
    denoising(smart='off', safe=True)
    look('moonray render, safe on')
    # The standard XPU: XPU2 off in this Modo alone (as PROBE_NO_XPU2 does), so MoonRay LS is listed and RT is MoonRay's.
    from moonray_modo import native
    native.xpu2 = lambda: False
    p._sync_engines()
    result['ls_listed'] = p.preview_engine.findData('moonray_ls') >= 0
    p.preview_engine.setCurrentIndex(p.preview_engine.findData('moonray_ls'))
    look('moonray LS, safe on')
    p.preview_engine.setCurrentIndex(p.preview_engine.findData('moonray'))
    result['rt_enabled'] = p.rt.isEnabled()
    if p.rt.isEnabled() and not p.rt.isChecked():
        p.rt.click()
    later(10000, rt_safe)


def rt_safe():
    look('RT MoonRay XPU, safe on')
    # Smart Render instead: the settings changed, realtime renders again (a render setting is followed).
    denoising(safe=False, smart='medium')
    later(8000, rt_smart)


def rt_smart():
    look('RT MoonRay XPU, smart on')
    p = held['panel']
    if p.rt.isChecked():
        p.rt.click()
    later(3000, denoiser_off)


def denoiser_off():
    p = held['panel']
    if p._rendering:
        p.start.click()
    denoising(engine='off', safe=False, smart='off')
    look('moonray render, denoiser off')
    p._safe_chosen(True)
    result['safe_on_with_denoiser_off'] = {'status': p.status.text(), 'safe': p._settings_values()['denoising'].get('safe')}
    denoising(engine='oidn_cpu')
    p._safe_chosen(True)
    after = p._settings_values()['denoising']
    result['safe_on_with_oidn'] = {'status': p.status.text(), 'safe': after.get('safe'), 'engine': after.get('engine')}
    finish()


def finish():
    result['done'] = True
    save()
    QtCore.QTimer.singleShot(1500, lambda: lx.eval('!app.quit'))


try:
    build()
except Exception:
    result['errors'].append('build: ' + traceback.format_exc())
    finish()
save()
