# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: Report a Problem's e-mail end to end on a small scene (the user, 2026-12-22: "do a test of a small scene to send
to email"). A lit ball rendered in the preview window; Report a Problem opened from it; its own buttons pressed: Package
the Scene (with its textures), then Email Report, which opens the e-mail program addressed to the report address, the
report saved and selected in its folder to attach. Nothing is sent: the message is left for the user. Writes
test-results/report-email/report.json (what the window said, the package, the mail link's length); Modo then quits."""
import json
import pathlib
import shutil
import time
import traceback

import lx
import modo
from PySide2 import QtCore, QtGui, QtWidgets

OUT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\report-email')
shutil.rmtree(str(OUT), ignore_errors=True)
OUT.mkdir(parents=True, exist_ok=True)
result = {'errors': [], 'said': []}
held = {}


def save():
    (OUT / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def later(ms, step):
    def run():
        try:
            step()
        except Exception:
            result['errors'].append(getattr(step, '__name__', 'step') + ': ' + traceback.format_exc())
        save()
    QtCore.QTimer.singleShot(int(ms), run)


def build():
    lx.eval('select.typeFrom item')
    lx.eval('item.create mesh')
    lx.eval('tool.set prim.sphere on')
    for axis, value in (('cenY', 0.5), ('sizeX', 0.5), ('sizeY', 0.5), ('sizeZ', 0.5)):
        lx.eval('tool.attr prim.sphere %s %s' % (axis, value))
    lx.eval('tool.apply')
    lx.eval('tool.set prim.sphere off')
    scene = modo.Scene()
    camera = scene.renderCamera
    camera.position.set((0.0, 0.6, 3.0))
    camera.rotation.set((0.0, 0.0, 0.0), degrees=True)
    scene.renderItem.channel('resX').set(480)
    scene.renderItem.channel('resY').set(320)
    lx.eval('moonray.page preview')
    later(6000, start)


def start():
    from moonray_modo.panel import live_panels
    p = held['panel'] = next(iter(live_panels()))
    p.preview_engine.setCurrentIndex(p.preview_engine.findData('moonray'))
    p.start_render()
    held['began'] = time.monotonic()
    later(1000, wait)


def wait():
    p = held['panel']
    waited = time.monotonic() - held['began']
    if (p._rendering or waited < 3) and waited < 120:
        later(500, wait)
        return
    result['rendered'] = {'seconds': round(waited, 1), 'status': p.status.text(), 'info': p.image_info.text()}
    # The mail link opened as the window opens it, and kept for the report.
    original = QtGui.QDesktopServices.openUrl

    def opened(url):
        text = bytes(url.toEncoded()).decode('ascii', 'replace')
        result.setdefault('opened', []).append(text if not text.startswith('mailto:') else
                                               {'mailto_chars': len(text), 'to': text[7:text.find('?')], 'head': text[:160]})
        return original(url)
    QtGui.QDesktopServices.openUrl = opened
    later(2000, press_package)
    from moonray_modo import engine_report
    engine_report.show(p)        # modal: the timers above press its buttons
    QtGui.QDesktopServices.openUrl = original
    finish()


def dialog():
    window = QtWidgets.QApplication.activeModalWidget()
    if window is None or window.windowTitle() != 'Report a Problem':
        raise RuntimeError('No Report a Problem window: %r' % (window.windowTitle() if window else None))
    return window


def button(window, text):
    return next(b for b in window.findChildren(QtWidgets.QPushButton) if b.text() == text)


def said(window):
    labels = [label.text() for label in window.findChildren(QtWidgets.QLabel) if label.text()]
    return labels[-1] if labels else ''


def press_package():
    window = dialog()
    result['scene_section'] = [label.text() for label in window.findChildren(QtWidgets.QLabel)
                               if 'Mesh' in label.text() or 'Scene' in label.text()][:4]
    button(window, 'Package the Scene...').click()
    result['said'].append(('package', said(window)))
    from moonray_modo import engine_report
    packages = sorted(engine_report.reports_folder().glob('moonray-scene-*.zip'), key=lambda p: p.stat().st_mtime)
    result['latest_package'] = (str(packages[-1]), packages[-1].stat().st_size) if packages else None
    later(2500, press_email)


def press_email():
    window = dialog()
    button(window, 'Email Report...').click()
    result['said'].append(('email', said(window)))
    later(4000, lambda: dialog().accept())


def finish():
    if held.get('finished'):
        return
    held['finished'] = True
    save()
    QtCore.QTimer.singleShot(2000, lambda: lx.eval('!app.quit'))


try:
    build()
except Exception:
    result['errors'].append('build: ' + traceback.format_exc())
    save()
    lx.eval('!app.quit')
