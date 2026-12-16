# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test: a tester's report (2026-12-15), "MoonRay stopped using the Environment light", once a bigger scene
(a USD kitchen) had been opened, for every scene after it in that Modo, MoonRay and MoonLightIPR alike, until Modo is
restarted. A new scene's environment read and rendered (before), then MOONRAY_PROBE_SCENE opened and rendered, then a new
scene again (after): each reading's environments and notices, each scene sent (its environments and the EnvLight in its
text where written), and the session's lines about textures and lights. test-results/environment-lost/<TAG>/report.json."""
import json
import os
import pathlib
import time
import traceback
import lx
import modo
from PySide2 import QtCore

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\environment-lost') / os.environ.get('MOONRAY_PROBE_TAG', 'run')
out.mkdir(parents=True, exist_ok=True)
ENGINE = os.environ.get('MOONRAY_PROBE_ENGINE', 'moonray')
WAIT = float(os.environ.get('MOONRAY_PROBE_WAIT', '25'))
T0 = time.perf_counter()
result = {'phase': 'start', 'readings': [], 'sent': [], 'session': [], 'statuses': []}


def now():
    return round(time.perf_counter() - T0, 2)


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def panel_widget():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()), None)


def environments(scene):
    found = []
    for e in (scene or {}).get('environments') or []:
        found.append({k: (v if not isinstance(v, (list, dict)) or k in ('zenith', 'sky', 'ground', 'nadir') else '...')
                      for k, v in e.items() if k not in ('layers',)})
    return found


def hook(panel):
    from moonray_modo import host, environments as env_module
    snapshot = host.snapshot

    def watched(*a, **k):
        scene = snapshot(*a, **k)
        result['readings'].append({'at': now(), 'phase': result['phase'], 'environments': environments(scene),
                                   'lights': [l.get('type') or l.get('kind') for l in scene.get('lights') or []],
                                   'warnings': list(scene.get('warnings') or [])[:12]})
        save()
        return scene
    host.snapshot = watched
    emit = env_module.emit

    def emitted(envs, lines):
        before = len(lines)
        try:
            return emit(envs, lines)
        except Exception:
            result.setdefault('emit_errors', []).append([now(), result['phase'], traceback.format_exc()[-1500:]])
            save()
            raise
        finally:
            result.setdefault('emitted', []).append([now(), result['phase'], len(envs), [l[:200] for l in lines[before:] if 'texture' in l or 'EnvLight' in l or 'color' in l][:6]])
    env_module.emit = emitted
    from moonray_modo import rdla
    text_of = rdla.scene_text

    def written(*a, **k):
        text = text_of(*a, **k)
        try:
            body = text if isinstance(text, str) else text[0]
            (out / ('scene-%s.rdla' % result['phase'].split(':')[0].replace(' ', '-'))).write_text(body, encoding='utf-8')
        except Exception:
            result.setdefault('errors', []).append('scene text: ' + traceback.format_exc())
        return text
    rdla.scene_text = written
    submit = panel.renderer.submit

    def sent(scene, *a, **k):
        result['sent'].append({'at': now(), 'phase': result['phase'], 'environments': environments(scene),
                               'warnings': list((scene or {}).get('warnings') or [])[:12]})
        save()
        return submit(scene, *a, **k)
    panel.renderer.submit = sent
    said = panel.status.setText

    def setText(text, said=said):
        result['statuses'].append([now(), result['phase'], str(text)[:160]])
        return said(text)
    panel.status.setText = setText


def hook_session():
    panel = panel_widget()
    for name in ('session', 'moonlightipr'):
        session = getattr(panel.renderer, name, None) if panel else None
        if session is not None and hasattr(session, 'output') and not getattr(session, '_probe_heard', False):
            session._probe_heard = True

            def heard(text):
                for line in str(text).splitlines():
                    low = line.lower()
                    if any(w in low for w in ('texture', 'envlight', 'environment', 'light', 'error', 'warning', 'cannot', 'failed')):
                        result['session'].append([now(), result['phase'], line.strip()[:240]])
            session.output.connect(heard)
    if result['phase'] != 'end':
        QtCore.QTimer.singleShot(500, hook_session)


def render(phase, then, wait=None):
    wait = WAIT if wait is None else wait

    def go():
        result['phase'] = phase
        try:
            panel = panel_widget()
            panel.preview_engine.setCurrentIndex(panel.preview_engine.findData(ENGINE))
            if panel.rt.isChecked():
                panel.rt.click()
            panel.start_render()
        except Exception:
            result.setdefault('errors', []).append(phase + ': ' + traceback.format_exc())
        save()
        QtCore.QTimer.singleShot(int(wait * 1000), lambda: stop_then(then))
    return go


def stop_then(then):
    try:
        log = getattr(panel_widget().renderer, 'log', '') or ''
        result.setdefault('kit_notes', []).append([result['phase'], [l for l in log.splitlines() if 'MoonRay for Modo:' in l]])
        from moonray_modo import terminal
        panel = panel_widget()
        result.setdefault('terminal_notes', []).append([result['phase'], [e[4][:200] for e in list(terminal._entries) if e[2] == 'note' and 'Safeguard' in str(e[4])],
                                                        repr(getattr(panel, '_engines_scene', None)), panel.renderer.session.running()])
    except Exception:
        pass
    try:
        image = panel_widget().preview.image
        if image is not None and not image.isNull():
            name = 'pic-%s.png' % result['phase'].split(':')[0].replace(' ', '-')
            image.save(str(out / name))
            # Its mean brightness, for a picture with and without the environment's light at a glance.
            small = image.scaled(64, 36)
            from PySide2 import QtGui
            values = [QtGui.qGray(small.pixel(x, y)) for x in range(small.width()) for y in range(small.height())]
            result.setdefault('pictures', []).append([result['phase'], name, round(sum(values) / len(values), 1)])
    except Exception:
        result.setdefault('errors', []).append('picture: ' + traceback.format_exc())
    try:
        panel_widget().stop()
    except Exception:
        pass
    QtCore.QTimer.singleShot(3000, then)


def add_envlight():
    """MOONRAY_PROBE_ENVLIGHT: a dwEnvLight (MoonRay's EnvLight item) with that image, as the tester's scenes have one."""
    path = os.environ.get('MOONRAY_PROBE_ENVLIGHT')
    if not path:
        return
    try:
        lx.eval('moonray.entity.add EnvLight')
        light = modo.Scene().selected[-1]
        lx.eval('item.channel mr_texture {%s} item:%s' % (path, light.id))
        result.setdefault('envlights', []).append([result['phase'], light.name, light.type])
    except Exception:
        result.setdefault('errors', []).append('envlight: ' + traceback.format_exc())


def opened(path, then):
    def go():
        try:
            lx.eval('!!scene.open {%s} normal' % path)
            if os.environ.get('MOONRAY_PROBE_ENVLIGHT_HEAVY'):
                # Its own dwEnvLight where it has one; else one added.
                own = [i.name for i in modo.Scene().items('moonray.EnvLight')]
                result.setdefault('heavy_envlights', []).append([path, own])
                if not own:
                    add_envlight()
        except Exception:
            result.setdefault('errors', []).append('open: ' + traceback.format_exc())
        QtCore.QTimer.singleShot(5000, then)
    return go


def fresh(then):
    def go():
        # MOONRAY_PROBE_BREAK_TEXTURE: a cached environment texture made unreadable first (the kit's safeguard to see it).
        broken = os.environ.get('MOONRAY_PROBE_BREAK_TEXTURE')
        if broken and pathlib.Path(broken).exists():
            pathlib.Path(broken).write_bytes(b'')
        try:
            lx.eval('!!scene.new')
            lx.eval('item.create mesh')
            # A sphere in it, as the tester made one (an empty scene has no light set in use: MoonRay lights nothing).
            lx.eval('tool.set prim.sphere on')
            lx.eval('tool.reset')
            lx.eval('tool.doApply')
            lx.eval('tool.set prim.sphere off 0')
            add_envlight()
        except Exception:
            result.setdefault('errors', []).append('new: ' + traceback.format_exc())
        QtCore.QTimer.singleShot(3000, then)
    return go


def finish():
    result['phase'] = 'end'
    save()
    lx.eval('!app.quit')


def begin(tries=0):
    panel = panel_widget()
    if panel is None:
        if tries < 60:
            QtCore.QTimer.singleShot(1000, lambda: begin(tries + 1))
        return
    try:
        hook(panel)
        hook_session()
        # MOONRAY_PROBE_NO_SAFEGUARD=1: the loaded renderers kept across scenes, as before 0.6.3.4.1 (to see the bug itself).
        if os.environ.get('MOONRAY_PROBE_NO_SAFEGUARD') == '1':
            panel._fresh_engines_for_scene = lambda: None
            result['safeguard'] = False
        # MOONRAY_PROBE_RENDERER: the MoonRay engine's renderer (xpu2, or moonray: MoonRay's own on the processor).
        if os.environ.get('MOONRAY_PROBE_RENDERER'):
            panel.preferences.set('xpu2/renderer', os.environ['MOONRAY_PROBE_RENDERER'])
            result['renderer'] = os.environ['MOONRAY_PROBE_RENDERER']
    except Exception:
        result['error'] = traceback.format_exc()
    # MOONRAY_PROBE_SCENES: several scenes, ';' between them, each followed by a new scene (a sphere, a dwEnvLight where
    # MOONRAY_PROBE_ENVLIGHT names an image); MOONRAY_PROBE_SCENE alone, as before. MOONRAY_PROBE_HEAVY_WAIT: how long
    # each of them renders (a heavy scene takes a while to read).
    scenes = [s for s in os.environ.get('MOONRAY_PROBE_SCENES', '').split(';') if s] or [os.environ['MOONRAY_PROBE_SCENE']]
    heavy = float(os.environ.get('MOONRAY_PROBE_HEAVY_WAIT', str(WAIT)))
    chain = finish
    for number in range(len(scenes) - 1, -1, -1):
        chain = render('after %d: a new scene' % (number + 1), chain)
        chain = fresh(chain)
        chain = render('scene %d: %s' % (number + 1, pathlib.Path(scenes[number]).stem), chain, heavy)
        chain = opened(scenes[number], chain)
    chain = render('before: a new scene', chain)
    fresh(chain)()


try:
    lx.eval('moonray.open')
except Exception:
    result['error_open'] = traceback.format_exc()
save()
QtCore.QTimer.singleShot(8000, begin)
