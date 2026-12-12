# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay > Transfer Modo Rounded Edges Values to MoonRay Meshes... (the user, 2026-12-12). Modo's Rounded Edge Width,
Rounded Edge Angle and Round Same Surface Only are set on materials; the plugin's rounded edges come from each mesh's
MoonRay tab alone since 0.6.3.2. This writes the materials' values to the MoonRay tab of each mesh they are on, or takes
the tab's rounded edges off again.

The work is the geometry adapter's, natively (native-modo/round_transfer.cpp, MR_round_edges_transfer; the user,
2026-12-12: "make this transfer native into a c++ code"): every mesh's polygon tags walked and, for each, the topmost
material of the Shader Tree that applies to them found as Modo renders it; a mesh takes the widest of its materials'
widths, with that material's angle and Same Surface Only. Here: the dialog that asks which (dialog), the undoable
command's part (execute, for moonray.roundEdges.transfer) and the summary of what was done."""
import ctypes

SURVEY, TRANSFER, REMOVE = 0, 1, 2
TITLE = 'Transfer Modo Rounded Edges'
# The last run's summary, for probes and tests.
LAST_REPORT = []


class Mesh:
    """One mesh of the adapter's answer: its materials' rounding (width 0: none), its MoonRay tab's as it was, what was
    done (survey, set, same, none, removed, unset, skipped), flags (subd, mixed, badtag) and the rounding materials as
    (name, width, angle, same)."""
    __slots__ = ('ident', 'name', 'width', 'angle', 'same', 'tab_width', 'tab_angle', 'tab_same', 'done', 'flags', 'materials')

    def __repr__(self):
        return 'Mesh(%s)' % ', '.join('%s=%r' % (key, getattr(self, key)) for key in self.__slots__)


def parse(answer):
    """The adapter's answer as Mesh rows. RuntimeError with its reason where it begins '!'."""
    if answer.startswith('!'):
        raise RuntimeError(answer[1:].strip() or 'the geometry adapter failed')
    rows = []
    for line in answer.splitlines():
        fields = line.split('\t')
        if len(fields) < 11:
            continue
        row = Mesh()
        row.ident, row.name = fields[0], fields[1]
        try:
            row.width, row.angle, row.same = float(fields[2]), float(fields[3]), fields[4] == '1'
            row.tab_width, row.tab_angle, row.tab_same = float(fields[5]), float(fields[6]), fields[7] == '1'
        except ValueError:
            continue
        row.done = fields[8]
        row.flags = set(flag for flag in fields[9].split(',') if flag)
        row.materials = []
        for entry in fields[10].split(';'):
            name, _, values = entry.rpartition('=')
            parts = values.split('/')
            if name and len(parts) == 3:
                try:
                    row.materials.append((name, float(parts[0]), float(parts[1]), parts[2] == '1'))
                except ValueError:
                    pass
        rows.append(row)
    return rows


def run(mode, only=None):
    """MR_round_edges_transfer on the open scene at the current time: its Mesh rows. only: mesh identities to do, else
    every mesh. RuntimeError where the installed geometry adapter is older than this kit."""
    import lx
    import modo
    from .evaluated import _load
    try:
        bridge = _load()
        call = bridge.MR_round_edges_transfer
    except (AttributeError, ValueError, OSError) as exc:
        raise RuntimeError('the geometry adapter (bin/MoonRayGeometry.lx) is older than the kit: install the new kit and '
                           'restart Modo (%s)' % exc)
    call.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_int, ctypes.c_char_p]
    call.restype = ctypes.c_char_p
    scene = modo.Scene()
    held = scene.scene if hasattr(scene, 'scene') else scene
    answer = call(ctypes.c_void_p(held.__peekobj__()), float(lx.service.Selection().GetTime()), int(mode),
                  '\n'.join(only or []).encode('utf-8'))
    return parse((answer or b'').decode('utf-8', errors='replace'))


def size(width):
    """A width as an artist reads it: in millimetres below a metre."""
    if width < 1.0:
        return '%g mm' % round(width * 1000.0, 4)
    return '%g m' % round(width, 4)


def _names(rows, most=4):
    names = [row.name for row in rows]
    return ', '.join(names[:most]) + (' and %d more' % (len(names) - most) if len(names) > most else '')


def summary(mode, rows, selected=False):
    """What was done, in lines an artist reads: the first says it in short."""
    scope = 'selected meshes' if selected else 'meshes'
    lines = []
    if mode == TRANSFER:
        written = [row for row in rows if row.done == 'set']
        same = [row for row in rows if row.done == 'same']
        none = [row for row in rows if row.done == 'none']
        skipped = [row for row in rows if row.done == 'skipped']
        if written:
            lines.append('Rounded edges set on the MoonRay tab of %d %s, from their materials: %s.'
                         % (len(written), 'mesh' if len(written) == 1 else scope, _names(written)))
        elif same:
            lines.append('Nothing to change: the MoonRay tab of %s already had %s materials\' rounded edges.'
                         % ('1 mesh' if len(same) == 1 else '%d %s' % (len(same), scope), 'its' if len(same) == 1 else 'their'))
        else:
            lines.append('Nothing to transfer: none of the %s wears a material with a Rounded Edge Width.' % scope)
        for row in written:
            lines.append('%s: %s, %g degrees%s.' % (row.name, size(row.width), row.angle, ', same surface only' if row.same else ''))
        if same and written:
            lines.append('%d already had these values: %s.' % (len(same), _names(same)))
        if none and (written or same):
            lines.append('1 wears no material that rounds edges; its MoonRay tab is as it was.' if len(none) == 1 else
                         '%d wear no material that rounds edges; their MoonRay tab is as it was.' % len(none))
        for row in rows:
            if 'mixed' in row.flags and row.done in ('set', 'same'):
                lines.append('%s: its materials round differently (%s); the widest was set, as the MoonRay tab has one width for '
                             'the whole object.' % (row.name, ', '.join('%s %s' % (name, size(width)) for name, width, _, _ in row.materials)))
            if 'subd' in row.flags and row.done in ('set', 'same'):
                lines.append('%s: its subdivision surfaces are left sharp; rounded edges apply to polygons.' % row.name)
        for row in skipped:
            lines.append('%s: its MoonRay tab could not be read, and was left as it is.' % row.name)
    else:
        removed = [row for row in rows if row.done == 'removed']
        skipped = [row for row in rows if row.done == 'skipped']
        if removed:
            lines.append('Rounded edges taken off the MoonRay tab of %d %s: %s.'
                         % (len(removed), 'mesh' if len(removed) == 1 else scope, _names(removed)))
        else:
            lines.append('Nothing to remove: none of the %s has rounded edges on its MoonRay tab.' % scope)
        for row in skipped:
            lines.append('%s: its MoonRay tab could not be read, and was left as it is.' % row.name)
    if any(row.done in ('set', 'removed') for row in rows):
        lines.append("Modo's materials are as they were. Ctrl+Z undoes it.")
    return lines


def selected_meshes():
    import modo
    return [item.id for item in modo.Scene().selected if item.type == 'mesh']


def execute(mode, selected=False):
    """The undoable command's part (moonray.roundEdges.transfer): transfer or remove, for the selected meshes or every
    mesh; the summary in LAST_REPORT and the Event Log."""
    import lx
    only = selected_meshes() if selected else None
    if selected and not only:
        LAST_REPORT[:] = ['No mesh is selected: nothing was changed.']
    else:
        rows = run(mode, only)
        LAST_REPORT[:] = summary(mode, rows, selected)
        if any(row.done in ('set', 'removed') for row in rows):
            # The MoonRay tab and the previews read the meshes' settings again, as after a field of the tab is set.
            from .property_notifications import notify
            notify()
    for line in LAST_REPORT:
        lx.out('MoonRay: ' + line)
    return list(LAST_REPORT)


def dialog():
    """Asks in a window: transfer from Modo's materials, or remove from the MoonRay tab, for the selected meshes or all;
    then the undoable command, and the summary. Where there is no window to ask in (Modo's command line), nothing."""
    import lx
    try:
        from PySide2 import QtWidgets
    except ImportError:
        return []
    if QtWidgets.QApplication.instance() is None:
        return []
    try:
        rows = run(SURVEY)
    except RuntimeError as exc:
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Warning, TITLE, 'The scene could not be read: %s.' % exc,
                                    QtWidgets.QMessageBox.Ok, None)
        box.exec_()
        box.deleteLater()
        return []
    chosen = set(selected_meshes())
    rounding = [row for row in rows if row.width > 0.0]
    tabbed = [row for row in rows if row.tab_width > 0.0]
    widths = sorted(set(round(row.width, 9) for row in rounding))
    found = ('%d of the scene\'s %d meshes wear materials with a Rounded Edge Width (%s).'
             % (len(rounding), len(rows), ', '.join(size(width) for width in widths[:4]) + (', ...' if len(widths) > 4 else ''))
             if rounding else "None of the scene's %d meshes wears a material with a Rounded Edge Width." % len(rows))
    tab = ('%d %s rounded edges on %s MoonRay tab.' % (len(tabbed), 'has' if len(tabbed) == 1 else 'have', 'its' if len(tabbed) == 1 else 'their')
           if tabbed else 'No mesh has rounded edges on its MoonRay tab.')
    box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Question, TITLE,
                                "Modo's Rounded Edge Width, Angle and Same Surface Only are set on materials; MoonRay rounds an "
                                "object's edges from its MoonRay tab (Rounded Edges) alone.",
                                QtWidgets.QMessageBox.NoButton, None)
    box.setInformativeText(found + ' ' + tab + '\n\nTransfer writes each mesh\'s materials\' values to its MoonRay tab (the widest, '
                           'where its materials differ). Remove takes the rounded edges off the MoonRay tab. Modo\'s materials are '
                           'left as they are. Ctrl+Z undoes either.')
    transfer = box.addButton('Transfer from Materials', QtWidgets.QMessageBox.AcceptRole)
    remove = box.addButton('Remove from MoonRay Tab', QtWidgets.QMessageBox.AcceptRole)
    box.addButton(QtWidgets.QMessageBox.Cancel)
    only = None
    if chosen:
        only = QtWidgets.QCheckBox('Selected meshes only (%d selected)' % len(chosen))
        only.setChecked(True)
        box.setCheckBox(only)
    box.setDefaultButton(transfer)
    box.exec_()
    clicked = box.clickedButton()
    selected = bool(only is not None and only.isChecked())
    box.deleteLater()
    if clicked is not transfer and clicked is not remove:
        return []
    mode = TRANSFER if clicked is transfer else REMOVE
    try:
        lx.eval('moonray.roundEdges.transfer %d %d' % (mode, 1 if selected else 0))
    except Exception as exc:
        LAST_REPORT[:] = ['Failed: %s' % exc]
    from .shader_tree_dialog import summary as show
    show(list(LAST_REPORT), TITLE)
    return list(LAST_REPORT)
