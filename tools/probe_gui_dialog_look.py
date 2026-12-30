# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI (tools/launch_gui_probe.py): the windows, questions and menus the MoonRay menu opens, as Modo draws them, by the menu's own
commands: MOONRAY_PROBE_OUT/*.png and report.json, which names each with its size and says whether it wears the kit's look
(moonray_modo/editor_style.py). What would wait for an answer is drawn and closed unanswered, so that nothing is changed, cleared or
rendered. PROBE_SCENE: the scene to open. Modo then quits. (tools/check_dialog_look.py draws them outside Modo, in seconds.)"""
import json
import os
import pathlib
import time
import traceback

import lx
import modo
from PySide2 import QtCore, QtWidgets

OUT = pathlib.Path(os.environ['MOONRAY_PROBE_OUT'])
OUT.mkdir(parents=True, exist_ok=True)
BEGAN = time.perf_counter()
report = {'windows': [], 'errors': []}
now = ['']
WINDOWS = [
    ('01 render animation', 'moonray.page animation'), ('03 camera sequence', 'moonray.page cameras'), ('04 playblast', 'moonray.page playblast'),
    ('05 bake', 'moonray.page bake'), ('06 light links', 'moonray.page objects'), ('07 light path expressions', 'moonray.page outputs'),
    ('08 color spaces', 'moonray.page colors'), ('09 preview preferences', 'moonray.page preferences'), ('10 assign material', 'moonray.material.assign'),
    ('12 shader tree', 'moonray.material.shaderTreeToMoonShine'), ('12 shader tree, revert', 'moonray.material.moonShineToShaderTree'),
    ('13 rounded edges', 'moonray.roundEdges.transferDialog'), ('14 asset library', 'moonray.library'), ('15 import rdl', 'moonray.rdl.import'),
    ('16 convert lxo', 'moonray.lxo.convert'), ('17 report assets', 'moonray.page report'), ('18 relink images', 'moonray.assets.relink'), ('19 links', 'moonray.links'),
    ('20 package for render', 'moonray.page render_package'), ('21 render log', 'moonray.page log'), ('22 terminal', 'moonray.terminal'), ('23 rhizome', 'moonray.rhizome'),
    ('24 report a problem', 'moonray.reportProblem'), ('25 about', 'moonray.about'), ('27 texture manager', 'moonray.page moonlightipr_textures'),
    ('31 reset preview', 'moonray.preview.reset'), ('31 clear caches', 'moonray.cache.clear')]


def save():
    report['seconds'] = round(time.perf_counter() - BEGAN, 1)
    (OUT / 'report.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')


def finish():
    save()
    QtCore.QTimer.singleShot(1000, lambda: lx.eval('!app.quit'))


def wait(milliseconds):
    clock = QtCore.QElapsedTimer()
    clock.start()
    while clock.elapsed() < milliseconds:
        QtWidgets.QApplication.processEvents(QtCore.QEventLoop.AllEvents, 10)


def looks(widget):
    from moonray_modo import editor_style
    while widget is not None:
        if widget.styleSheet() in (editor_style.sheet(), editor_style.sheet(True)):
            return True
        widget = widget.parentWidget()
    return False


def ours(widget):
    """Whether a window is one of the kit's own dialogs (never Modo's, nor the preview: those stay open)."""
    return isinstance(widget, QtWidgets.QDialog) and looks(widget) or type(widget).__module__.split('.')[0] == 'moonray_modo'


def grab(widget, name):
    widget.grab().save(str(OUT / (name + '.png')))
    report['windows'].append({'name': name, 'size': [QtWidgets.QWidget.width(widget), QtWidgets.QWidget.height(widget)], 'title': widget.windowTitle(), 'in the look': looks(widget)})
    save()


def executed(dialog):
    """In the place of exec_: drawn, and closed without an answer."""
    dialog.setAttribute(QtCore.Qt.WA_ShowWithoutActivating)
    dialog.show()
    wait(500)
    grab(dialog, now[0])
    tabs = dialog.findChild(QtWidgets.QTabWidget)
    for at in range(1, tabs.count() if tabs is not None else 0):
        tabs.setCurrentIndex(at)
        wait(200)
        grab(dialog, '%s, %s' % (now[0], tabs.tabText(at).lower().replace('/', '-')))
    dialog.close()
    return QtWidgets.QDialog.Rejected


def boxed(box):
    executed(box)
    return QtWidgets.QMessageBox.Cancel


def asked(kind):
    def ask(parent, title, text, *args, **named):
        box = QtWidgets.QMessageBox(kind, title, text, parent=parent)
        if args:
            box.setStandardButtons(args[0])
        return boxed(box)
    return staticmethod(ask)


QtWidgets.QDialog.exec_ = executed
QtWidgets.QMessageBox.exec_ = boxed
for word, kind in (('question', QtWidgets.QMessageBox.Question), ('information', QtWidgets.QMessageBox.Information), ('warning', QtWidgets.QMessageBox.Warning)):
    setattr(QtWidgets.QMessageBox, word, asked(kind))


def through(windows):
    if not windows:
        menus()
        return
    (name, command), now[0] = windows[0], windows[0][0]
    before = {id(widget) for widget in QtWidgets.QApplication.topLevelWidgets() if widget.isVisible()}
    drawn = len(report['windows'])
    try:
        lx.eval('!' + command)
        wait(500)
        for widget in [w for w in QtWidgets.QApplication.topLevelWidgets() if w.isVisible() and id(w) not in before and ours(w)]:
            executed(widget)
    except Exception:
        report['errors'].append('%s: %s' % (name, traceback.format_exc()))
    if len(report['windows']) == drawn:
        report['errors'].append('%s: no window' % name)
    save()
    QtCore.QTimer.singleShot(50, lambda: through(windows[1:]))


def menus():
    try:
        from moonray_modo import panel
        shown = panel.live_panels()[0]
        for name, menu in (('33 menu, options', shown.options_menu), ('33 menu, right click', shown._image_menu(QtCore.QPoint(9, 9)))):
            menu.popup(shown.mapToGlobal(QtCore.QPoint(20, 60)))
            wait(300)
            grab(menu, name)
            menu.close()
    except Exception:
        report['errors'].append('menus: ' + traceback.format_exc())
    finish()


QtCore.QTimer.singleShot(1000 * int(os.environ.get('PROBE_LIMIT') or 170), lambda: (report['errors'].append('time is up at ' + now[0]), finish()))
try:
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    lx.eval('!select.item {%s} set' % list(modo.Scene().items('mesh'))[0].id)
    lx.eval('!moonray.open')
    save()
    QtCore.QTimer.singleShot(2500, lambda: through(WINDOWS))
except Exception:
    report['errors'].append(traceback.format_exc())
    finish()
