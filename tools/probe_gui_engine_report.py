# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test (tools/launch_gui_probe.py, a test profile): the engine report window (engine_report.py). A failed
render is said to the preview (panel._failed's notices, without stopping anything), so that Report... shows beside the
Notices button; the Report a Problem window is opened from it, and the panel and the window are saved as pictures with the
report's text and the issue link it would open (never opened: no browser is started). Writes
test-results/engine-report-gui/: panel.png, report.png, report.md, link.txt, result.json; then Modo quits."""
import json
import os
import pathlib
import traceback
import lx
from PySide2 import QtCore, QtWidgets

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\engine-report-gui')
out.mkdir(parents=True, exist_ok=True)
result = {}


def save():
    (out / 'result.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def panel_widget():
    from moonray_modo.panel import Panel
    return next(w for w in QtWidgets.QApplication.allWidgets() if isinstance(w, Panel))


def begin(tries=0):
    try:
        panel = panel_widget()
    except StopIteration:
        if tries < 60:
            QtCore.QTimer.singleShot(1000, lambda: begin(tries + 1))
            return
        result['error'] = 'no preview panel'
        save()
        lx.eval('!app.quit')
        return
    try:
        # A render that failed, as _failed says it (its notices and the button), the renderer left alone.
        panel._failure = 'MoonLightIPR exited (0xC0000005). Refresh to start a new session; see Render Log.'
        panel._last_failure = panel._failure
        panel._set_notices(['Render unavailable: ' + panel._failure])
        QtWidgets.QApplication.processEvents()
        result['report_button_visible'] = panel.report_button.isVisible()
        panel.window().grab().save(str(out / 'panel.png'))
        QtCore.QTimer.singleShot(1500, look)
        # Pressed as the artist would: the window is modal, and look() runs inside it.
        panel.report_button.click()
    except Exception:
        result['error'] = traceback.format_exc()
    save()
    QtCore.QTimer.singleShot(500, lambda: lx.eval('!app.quit'))


def look():
    try:
        dialog = next(w for w in QtWidgets.QApplication.topLevelWidgets() if isinstance(w, QtWidgets.QDialog) and w.windowTitle() == 'Report a Problem')
        dialog.grab().save(str(out / 'report.png'))
        edits = dialog.findChildren(QtWidgets.QPlainTextEdit)
        report = max(edits, key=lambda e: len(e.toPlainText())).toPlainText()
        (out / 'report.md').write_text(report, encoding='utf-8')
        title = dialog.findChildren(QtWidgets.QLineEdit)[0].text()
        from moonray_modo import engine_report
        reason, rows, render_log, terminal_log = engine_report.gather(engine_report.preview_panel())
        url, cut = engine_report.issue_link(title, reason, '', rows, render_log, terminal_log, 'engine-report-x.md')
        (out / 'link.txt').write_text(url, encoding='utf-8')
        result.update(title=title, rows=rows, report_chars=len(report), link_chars=len(url), link_cut=cut,
                      buttons=[b.text() for b in dialog.findChildren(QtWidgets.QPushButton)])
        import os
        result['home_in_report'] = os.path.expanduser('~').lower() in report.lower()
        dialog.reject()
    except Exception:
        result['error_look'] = traceback.format_exc()
    save()


def from_menu():
    """MOONRAY_PROBE_FROM_MENU=1: MoonRay > Report a Problem... (moonray.reportProblem) with no preview window open."""
    try:
        QtCore.QTimer.singleShot(1500, look)
        lx.eval('moonray.reportProblem')
        result['from_menu'] = True
    except Exception:
        result['error'] = traceback.format_exc()
    save()
    QtCore.QTimer.singleShot(500, lambda: lx.eval('!app.quit'))


if os.environ.get('MOONRAY_PROBE_FROM_MENU') == '1':
    out = out / 'from-menu'
    out.mkdir(parents=True, exist_ok=True)
    QtCore.QTimer.singleShot(5000, from_menu)
else:
    try:
        lx.eval('moonray.open')
    except Exception:
        result['error_open'] = traceback.format_exc()
    save()
    QtCore.QTimer.singleShot(8000, begin)
