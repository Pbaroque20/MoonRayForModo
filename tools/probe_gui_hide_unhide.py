# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: a tester's report (2026-12-14), "changes on the scene are not picked up by RT anymore. Like hiding meshes using H
and not visible in renders anymore. Even unhiding it doesn't help" (workaround: a mesh's Render switched to Yes and
back). MOONRAY_PROBE_SCENE is opened with its hidden groups shown (the tester's was saved with two groups hidden with
their children, visible allOff), the preview started in XPU2 with RT on, then PROBE_GROUP (Group Locator (2), the
presents) selected and hidden with H (hide.sel) and shown again (unhide), PROBE_WAIT seconds (40) after each. The
picture at each step (shown.png, hidden.png, again.png), the groups' Visible channel, the window's status, and the
MoonRay Terminal's lines (terminal.txt). Writes PROBE_OUT (test-results/hide-unhide-gui)/report.json."""
import json
import os
import pathlib
import time
import traceback
import lx
from PySide2 import QtCore, QtWidgets

out = pathlib.Path(os.environ.get('PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\hide-unhide-gui')
out.mkdir(parents=True, exist_ok=True)
scene_file = os.environ['MOONRAY_PROBE_SCENE']
group_name = os.environ.get('PROBE_GROUP', 'Group Locator (2)')
wait = int(os.environ.get('PROBE_WAIT', '40')) * 1000
result = {'scene': scene_file, 'steps': []}
held = {}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str))
    try:
        from moonray_modo import terminal
        lines = []
        for serial, when, kind, source, text in terminal.entries():
            if text.startswith(('@@MODO_TILES', '@@MODO_WORKERS', '@@MODO_GPU_WORKERS', '@@MODO_PROGRESS')):
                continue
            lines.append('%8.3f %-7s %s: %s' % (when - held.get('wall', when), kind, source, text))
        (out / 'terminal.txt').write_text('\n'.join(lines), encoding='utf-8')
    except Exception:
        result.setdefault('errors', []).append('terminal: ' + traceback.format_exc())


def later(ms, step):
    def run():
        try:
            step()
        except Exception:
            result.setdefault('errors', []).append(step.__name__ + ': ' + traceback.format_exc())
            finish()
        save()
    QtCore.QTimer.singleShot(ms, run)


def groups():
    import modo
    return {g.name: g.channel('visible').get() for g in modo.Scene().items('groupLocator', superType=False)}


def note(what, picture=None):
    panel = held['panel']
    entry = {'step': what, 't': round(time.monotonic() - held['began'], 1), 'status': panel.status.text(),
             'info': panel.image_info.text(), 'groups': groups(),
             'xpu2': getattr(panel.renderer.session, 'xpu2_active', None) if panel.renderer.session else None}
    if picture:
        # What the window draws (in RT its picture is not the preview's image).
        panel.grab().save(str(out / picture))
        entry['picture'] = picture
    result['steps'].append(entry)


def start():
    from moonray_modo.panel import Panel
    panel = held['panel'] = next(w for w in QtWidgets.QApplication.allWidgets() if isinstance(w, Panel))
    panel.preferences.set('xpu2/renderer', 'xpu2')
    panel.preview_engine.setCurrentIndex(panel.preview_engine.findData('moonray'))
    if not panel.rt.isChecked():
        panel.rt.setChecked(True)
    note('RT on')
    later(wait * 2, shown)


def shown():
    note('groups shown', 'shown.png')
    import modo
    group = next(g for g in modo.Scene().items('groupLocator', superType=False) if g.name == group_name)
    held['group'] = group.id
    lx.eval('select.drop item')
    lx.eval('select.item {%s} set' % group.id)
    # Hidden with its children, as the tester's scene was saved (visible allOff; the item list's eye, or H on the
    # group): PROBE_HIDE_BY=command runs hide.sel in item mode instead.
    if os.environ.get('PROBE_HIDE_BY') == 'command':
        lx.eval('select.typeFrom item;pivot;center;edge;polygon;vertex;ptag true')
        lx.eval('hide.sel')
    else:
        lx.eval('item.channel locator$visible allOff')
    held['hid_at'] = time.monotonic()
    note('hidden: ' + group_name)
    later(wait, hidden)


def hidden():
    note('after hiding', 'hidden.png')
    if os.environ.get('PROBE_HIDE_BY') == 'command':
        lx.eval('unhide')
    else:
        lx.eval('select.item {%s} set' % held['group'])
        lx.eval('item.channel locator$visible default')
    held['applied_at_show'] = applied()
    note('shown again')
    later(wait, again)


def applied():
    """How many scenes XPU2 has said it applied so far (the MoonRay Terminal's @@MODO_SESSION APPLIED lines)."""
    try:
        from moonray_modo import terminal
        return sum(1 for entry in terminal.entries() if '@@MODO_SESSION APPLIED' in entry[4])
    except Exception:
        return -1


def again(waited=0):
    # Watched until the window has read the scene and XPU2 applied it (the status back to following the scene), or
    # PROBE_SETTLE seconds (300): a reading that never ends is what the tester saw.
    panel = held['panel']
    status = panel.status.text()
    if status != held.get('last_status'):
        held['last_status'] = status
        note('status after showing again (%d s)' % (wait // 1000 + waited))
    if 'Reading' in status and waited >= int(os.environ.get('PROBE_DUMP_AFTER', '60')) and not held.get('dumped'):
        # A reading that has not ended: where every Python thread stands (stacks.txt), the reading's among them.
        import faulthandler
        with open(out / 'stacks.txt', 'w', encoding='utf-8') as stacks:
            faulthandler.dump_traceback(stacks, all_threads=True)
        held['dumped'] = True
        note('threads dumped (%d s)' % (wait // 1000 + waited))
    # Until XPU2 has applied a scene since it was shown again (or PROBE_SETTLE seconds): the window's reading done is
    # not yet the scene in XPU2.
    taken = applied() > held.get('applied_at_show', 0)
    if not taken and waited < int(os.environ.get('PROBE_SETTLE', '300')):
        later(5000, lambda: again(waited + 5))
        return
    note('after showing again (XPU2 applied a new scene: %s)' % taken, 'again.png')
    later(20000, finish)


def finish():
    result['done'] = True
    save()
    QtCore.QTimer.singleShot(2000, lambda: lx.eval('!app.quit'))


try:
    held['began'] = time.monotonic()
    held['wall'] = time.time()
    # Its dialogs answered as Modo's defaults would ('!!'): the tester's scene names an Octane item, whose popup held a
    # minimized test Modo for hours (the user: "select yes to all at the popup").
    lx.eval('!!scene.open {%s} normal' % scene_file)
    import modo
    for g in modo.Scene().items('groupLocator', superType=False):
        if g.channel('visible').get() == 'allOff':
            g.channel('visible').set('default')
    lx.eval('moonray.page preview')
    later(8000, start)
except Exception:
    result['errors'] = [traceback.format_exc()]
    result['done'] = True
save()
