# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: a scene's preview on one engine, as the artist sees it. PROBE_SCENE (the dragon test scene unless named) is
opened, the preview set to PROBE_ENGINE (moonlightipr, moonray or moonray_ls; moonlightipr unless named), Start pressed,
and after PROBE_SECONDS (20) the picture saved with the status line and the notices: PROBE_OUT/<engine>.png and
<engine>.json (test-results/engine-picture). Modo then quits."""
import json
import os
import pathlib
import time
import traceback
import lx
from PySide2 import QtCore, QtWidgets

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\engine-picture'))
out.mkdir(parents=True, exist_ok=True)
engine = os.environ.get('PROBE_ENGINE', 'moonlightipr')
scene = os.environ.get('PROBE_SCENE', r'C:\Users\Raphael Tobar\Downloads\dragon_test.lxo')
seconds = float(os.environ.get('PROBE_SECONDS', '20'))
result = {'scene': scene, 'engine': engine}
held = {}


def save():
    (out / ('%s%s.json' % (engine, os.environ.get('PROBE_TAG', '')))).write_text(json.dumps(result, indent=1, default=str))


def later(ms, step):
    def run():
        try:
            step()
        except Exception:
            result.setdefault('errors', []).append(step.__name__ + ': ' + traceback.format_exc())
            result['done'] = True
            save()
            QtCore.QTimer.singleShot(2000, lambda: lx.eval('!app.quit'))
    QtCore.QTimer.singleShot(ms, run)


def build_flipped_planes():
    """The user's test (2026-12-11): two glass panels side by side, single quads (open meshes), the right
    one's face flipped, before red stripes."""
    import modo
    lx.eval('scene.new')
    sc = modo.Scene()

    def quad(mesh_name, corners, tag):
        mesh = sc.addMesh(mesh_name)
        with mesh.geometry as g:
            vs = [g.vertices.new(c) for c in corners]
            g.polygons.new(vs)
        lx.eval('select.item {%s} set' % mesh.id)
        lx.eval('select.typeFrom polygon')
        lx.eval('select.all')
        lx.eval('poly.setMaterial {%s}' % tag)
        lx.eval('select.typeFrom item')
        return mesh

    w = 0.35
    for i, x in enumerate((-0.4, 0.4)):
        front = [(x - w, 0.55, 0.0), (x + w, 0.55, 0.0), (x + w, 1.15, 0.0), (x - w, 1.15, 0.0)]
        quad('panel_%d' % i, front if i == 0 else list(reversed(front)), 'glass')
    # Stripes behind them.
    for k in range(8):
        y0 = 0.2 + k * 0.15
        quad('stripe_%d' % k, [(-1.5, y0, -1.0), (1.5, y0, -1.0), (1.5, y0 + 0.075, -1.0), (-1.5, y0 + 0.075, -1.0)], 'stripe')
    for material in sc.items('advancedMaterial'):
        mask = material.parent
        ptag = mask.channel('ptag') if mask is not None else None
        tag = ptag.get() if ptag is not None else ''
        if tag == 'glass':
            material.channel('tranAmt').set(1.0)
            material.channel('diffAmt').set(0.0)
            material.channel('refIndex').set(1.5)
            material.channel('reflAmt').set(0.0)
        elif tag == 'stripe':
            material.channel('diffCol').set((0.9, 0.1, 0.05))
    camera = sc.renderCamera
    camera.position.set((0.0, 0.85, 2.0))
    camera.rotation.set((0.0, 0.0, 0.0))
    lx.eval('render.res 0 480')
    lx.eval('render.res 1 270')


def start():
    from moonray_modo.panel import Panel
    if os.environ.get('PROBE_NO_XPU2') == '1':
        # MoonRay XPU itself, for a comparison with XPU2 (which renders the 'moonray' preview by default).
        from moonray_modo import native
        native.xpu2 = lambda: False
    result['xpu2'] = os.environ.get('PROBE_NO_XPU2') != '1'
    for name in [n for n in os.environ.get('PROBE_SWITCH_OFF', '').split(',') if n]:
        # A MoonRay Source Override off for this picture (native.<name>), as its preference off would have it.
        from moonray_modo import native
        setattr(native, name, lambda: False)
        result.setdefault('switched_off', []).append(name)
    panel = held['panel'] = next(w for w in QtWidgets.QApplication.allWidgets() if isinstance(w, Panel))
    panel.preview_engine.setCurrentIndex(panel.preview_engine.findData(engine))
    if os.environ.get('PROBE_RT') == '1' and not panel.rt.isChecked():
        panel.rt.click()  # realtime on (XPU2 RT), as an artist leaves it
        result['rt'] = True
    if os.environ.get('PROBE_TRACE'):
        # What the renderer says, timed (renderer-said.txt).
        said_path = out / ('renderer-said%s.txt' % os.environ.get('PROBE_TAG', ''))
        said_path.write_text('', encoding='utf-8')

        def said(text):
            with said_path.open('a', encoding='utf-8', errors='replace') as stream:
                for line in str(text).splitlines():
                    if line.strip() and not line.startswith(('@@MODO_TILES', '@@MODO_WORKERS', '@@MODO_GPU_WORKERS', '@@MODO_SHARED', '@@MODO_PROGRESS', '@@MODO_BUCKET', '@@MODO_PROVISIONAL')):
                        stream.write('%.2f %s\n' % (time.monotonic() - held.get('began', time.monotonic()), line[:300]))

        def hook():
            session = getattr(getattr(panel, 'renderer', None), 'session', None)
            if session is not None and not held.get('hooked'):
                session.output.connect(said)
                held['hooked'] = True
            elif not held.get('hooked') and not result.get('done'):
                QtCore.QTimer.singleShot(100, hook)
        hook()
    panel.start.click()
    held['began'] = time.monotonic()
    if os.environ.get('PROBE_TRACE'):
        # Every change of the status line, timed, to see what restarts a render.
        trace = result.setdefault('trace', [])

        def look():
            text = panel.status.text()
            if not trace or trace[-1][1] != text:
                trace.append((round(time.monotonic() - held['began'], 2), text))
            # And the picture every 2 s (PROBE_TRACE=frames), to tell a restart from a pass that refines it.
            if os.environ.get('PROBE_TRACE') == 'frames':
                n = int((time.monotonic() - held['began']) / 2.0)
                if n not in held.setdefault('shots', set()):
                    held['shots'].add(n)
                    panel.preview.image.save(str(out / ('trace-%03d.png' % n)))
            if not result.get('done'):
                QtCore.QTimer.singleShot(250, look)
        look()
    later(int(seconds * 1000), grab)


def grab():
    panel = held['panel']
    panel.preview.image.save(str(out / ('%s%s.png' % (engine, os.environ.get('PROBE_TAG', '')))))
    result.update(status=panel.status.text(), seconds=round(time.monotonic() - held['began'], 1))
    for name in ('notices', 'notice'):
        widget = getattr(panel, name, None)
        if widget is not None and hasattr(widget, 'text'):
            result['notices'] = widget.text()
    if panel._rendering:
        panel.start.click()   # Stop
    result['done'] = True
    save()
    # Modo let quit, not killed: a test Modo killed asks at its next start about the work it lost.
    QtCore.QTimer.singleShot(4000, lambda: lx.eval('!app.quit'))


try:
    if scene == 'flipped_planes':
        build_flipped_planes()
    else:
        lx.eval('!!scene.open {%s} normal' % scene)
    if os.environ.get('PROBE_ORBIT'):
        # The render camera turned PROBE_ORBIT degrees about the vertical through the middle of the items named in
        # PROBE_ORBIT_ITEMS (comma separated; their world places averaged), to see them from another side.
        import math
        import modo
        sc = modo.Scene()
        names = [n for n in os.environ.get('PROBE_ORBIT_ITEMS', '').split(',') if n]
        places = []
        for item in sc.items():
            if item.name in names:
                m = lx.object.Matrix(item.channel('worldMatrix').get()).Get4()
                places.append((m[3][0], m[3][1], m[3][2]))
        centre = [sum(p[k] for p in places) / len(places) for k in range(3)] if places else [0.0, 0.0, 0.0]
        camera = sc.renderCamera
        pivot = sc.addItem('locator', 'probe_orbit')
        pivot.position.set(centre)
        lx.eval('item.parent {%s} {%s} 0 inPlace:1' % (camera.id, pivot.id))
        pivot.rotation.y.set(math.radians(float(os.environ['PROBE_ORBIT'])))
        result['orbit'] = {'degrees': float(os.environ['PROBE_ORBIT']), 'centre': centre, 'items': len(places)}
    lx.eval('moonray.page preview')
    later(5000, start)
except Exception:
    result['errors'] = [traceback.format_exc()]
    result['done'] = True
    QtCore.QTimer.singleShot(2000, lambda: lx.eval('!app.quit'))
save()
