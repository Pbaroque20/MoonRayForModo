# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test of Package for Render through the preview window (panel_tools._render_package_stage and the
render_package_dialog window): a ball turning over two frames, read for the current frame as RDLA + RDLB and for frames
1 to 2 as RDLA, each checked and packed; the window built and closed. Writes test-results/render-package-gui/report.json."""
import json
import pathlib
import traceback
import lx
from PySide2 import QtCore, QtWidgets

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results/render-package-gui'
out.mkdir(parents=True, exist_ok=True)
result = {}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def panel_widget():
    from moonray_modo.panel import Panel
    return next(w for w in QtWidgets.QApplication.allWidgets() if isinstance(w, Panel))


def package(name, frames, kind):
    from moonray_modo import native, render_package
    panel = panel_widget()
    staged = panel._render_package_stage(frames, kind)
    try:
        checked = render_package.check(staged)
        runtime = native.find_runtime(native.default_runtime())
        target = out / name
        written = render_package.pack(staged, checked, target, runtime, False, 'auto', render_package.switches_now(runtime), 'gui-probe')
        result[name] = {'report': render_package.report(staged, checked, runtime, False),
                        'files': sorted(p.relative_to(written).as_posix() for p in written.rglob('*') if p.is_file()),
                        'frames': [f['frame'] for f in staged.frames]}
    finally:
        staged.discard()


def steps():
    try:
        package('current', None, 'split')
    except Exception:
        result['current_error'] = traceback.format_exc()
    try:
        package('frames', [1, 2], 'rdla')
    except Exception:
        result['frames_error'] = traceback.format_exc()
    try:
        from moonray_modo.render_package_dialog import RenderPackageDialog
        from moonray_modo import native
        dialog = RenderPackageDialog(panel_widget(), native.find_runtime(native.default_runtime()), (1, 2), 'gui-probe')
        dialog.show()
        QtWidgets.QApplication.processEvents()
        result['dialog'] = {'title': dialog.windowTitle(), 'formats': dialog.format.count(), 'modes': dialog.mode.count(),
                            'runtime_label': dialog.include_runtime.text()}
        dialog.grab().save(str(out / 'dialog.png'))
        dialog.done(0)
    except Exception:
        result['dialog_error'] = traceback.format_exc()
    save()
    lx.eval('!app.quit')


try:
    for old in out.glob('*'):
        if old.is_file():
            old.unlink()
    lx.eval('item.create mesh')
    lx.eval('tool.set prim.sphere on')
    lx.eval('tool.apply')
    lx.eval('tool.set prim.sphere off')
    lx.eval('moonray.open')
    QtCore.QTimer.singleShot(8000, steps)
except Exception:
    result['setup_error'] = traceback.format_exc()
    save()
