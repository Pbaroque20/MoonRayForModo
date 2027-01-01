# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's transform tools in the preview window: transform_widget's handles over the picture while it follows the scene (Camera
Navigation in RT and Draft), for the tool that is on in Modo, where Modo's action center and axis put them (action_center).

Which tool that is Modo is asked (tool.set ... ?), so that whatever turns one on or off does here too: the user's own hotkeys, the
toolbar, the drop tool. A pull is followed as a drag in a viewport is: its steps leave no undo (moonray.preview.moveItems), and at
its end the items are put back and placed once (moonray.preview.placeItems), which one Undo takes back whole."""
import math
import time

import lx
from PySide2 import QtCore, QtGui, QtWidgets

from . import action_center
from . import transform_widget as widget
from . import interaction
from .interaction import Paced
from .transform_widget import Drag, read

# How often Modo's tool, the selection and the camera are looked at, and a pull's steps are sent, in milliseconds.
LOOK_MS, STEP_MS = 100, 30
# X, Y and Z as Modo colours them, what goes by none of them, and what the pointer is over or holds.
COLOURS, PLAIN, HELD = ('#f0564d', '#84c94f', '#4b93f7'), '#f4f4f4', '#ffcf40'
# More items than this are moved by Modo's own tools alone.
MOST_ITEMS = 256
# What of a scene's camera a picture goes by (selection_outline.projector, focus.ray).
CAMERA = ('matrix', 'focal_mm', 'film_mm', 'film_offset', 'pixel_aspect', 'projection', 'ortho_width')


def on(tool):
    """Whether one of Modo's tools is on."""
    try:
        return str(lx.eval('tool.set {%s} ?' % tool)).lower() in ('on', '1', 'true')
    except Exception:
        return False


def active_tool():
    """Which of Modo's transform tools is on, or None. (Not one that edits the items' pivots: those are not in the picture.)"""
    name = next((name for name in widget.TOOLS if on(name)), None)
    try:
        return name if name and not int(lx.eval('tool.attr xfrm.transform pivot ?') or 0) else None
    except Exception:
        return name


def work_plane():
    """The axes of Modo's work plane where that has been turned, else None."""
    try:
        turn = [float(lx.eval('workPlane.edit rot%s:?' % axis) or 0.0) for axis in 'XYZ']
    except Exception:
        return None
    return action_center.plane_axes(turn) if any(abs(angle) > 1e-9 for angle in turn) else None


def items_selected():
    """The items a tool moves: those selected that stand somewhere, and whose parents are not moved with them. None outside
    Modo's item mode, where its tools move points, edges and polygons."""
    import modo
    try:
        if not lx.eval('select.typeFrom {item;vertex;edge;polygon;center;pivot;ptag} ?'):
            return None
    except Exception:
        pass
    found = []
    for item in modo.Scene().selected:
        try:
            if item.channel('worldMatrix') is not None and item.type not in ('scene',):
                found.append(item)
        except Exception:
            continue
        if len(found) > MOST_ITEMS:
            return None
    chosen = {item.id for item in found}

    def carried(item):
        parent = item.parent
        while parent is not None:
            if parent.id in chosen:
                return True
            parent = parent.parent
        return False
    return [item for item in found if not carried(item)]


def transform(item, kind):
    """One of an item's own transforms (its position, rotation, scale, pivot), or None where it has none. (Asked of modo's own
    item.position and the rest, one that is not there is made.)"""
    import modo
    which = {'position': lx.symbol.iXFRM_POSITION, 'rotation': lx.symbol.iXFRM_ROTATION, 'scale': lx.symbol.iXFRM_SCALE, 'pivot': lx.symbol.iXFRM_PIVOT}[kind]
    try:
        return modo.Item(lx.object.Locator(item).GetTransformItem(which))
    except (LookupError, RuntimeError, TypeError):
        return None


PREFIX = {'position': 'pos.', 'rotation': 'rot.', 'scale': 'scl.', 'pivot': 'pos.'}


def channels(item, kind):
    held = transform(item, kind)
    return [held.channel(PREFIX[kind] + axis) for axis in 'XYZ'] if held is not None else None


def held(item):
    """An item as a pull finds it (transform_widget.Held)."""
    from .host import world_matrix
    values = {}
    for kind, plain in (('position', 0.0), ('rotation', 0.0), ('scale', 1.0), ('pivot', 0.0)):
        found = channels(item, kind)
        values[kind] = [float(channel.get()) for channel in found] if found else [plain] * 3
    turned = transform(item, 'rotation')
    order = 'zxy'
    if turned is not None:
        try:
            order = str(turned.channel('order').get()).lower()
        except Exception:
            pass
    order = order if len(order) == 3 and set(order) == set('xyz') else 'zxy'
    world = world_matrix(item)
    parent = world_matrix(item.parent) if item.parent is not None else None
    pivot = [sum(values['pivot'][k] * world[4 * k + j] for k in range(3)) + world[12 + j] for j in range(3)]
    return widget.Held(item.id, values['position'], values['rotation'], order, values['scale'], world, parent, pivot)


def place(rows):
    """Items' channels written as Modo's own tools write them (camera_navigation.write: a key where there are keys). In a command."""
    import modo
    from .camera_navigation import keys_everything, write
    everything, scene = keys_everything(), modo.Scene()
    for identity, parts in rows:
        item = scene.item(identity)
        for kind, values in zip(('position', 'rotation', 'scale'), parts):
            if values is None:
                continue
            found = channels(item, kind)
            if found is None:  # (made here, where it stands: modo's own)
                getattr(item, kind)
                found = channels(item, kind)
            write(found, values, everything)


def makes_new(items, kinds):
    """Whether moving them makes something they had not: a transform, or a key."""
    from .camera_navigation import keyed, keys_everything
    if keys_everything():
        return True
    for item in items:
        for kind in kinds:
            found = channels(item, kind)
            if found is None or any(keyed(channel) for channel in found):
                return True
    return False


class TransformTool(QtCore.QObject):
    """The widget over one preview window's picture (panel.Panel), which hands it the picture's events first and has it painted
    last (viewer.paintGL)."""

    def __init__(self, panel):
        super().__init__(panel)
        self.panel, self.view = panel, panel.preview
        self.stand = self.seen = self.frame = self.over = self.pull = self.drag = None
        self.found, self.stood, self.pointer = [], None, None
        self.paced = Paced(self._step, STEP_MS, QtCore.QTimer.singleShot)
        self.drawn = None, None, None      # what the handles were drawn from, their picture and where it lies
        self.kept = None                    # what Modo answered (_asked) while a button was down
        self.view.transform = self
        self.timer = QtCore.QTimer(self)
        self.timer.setInterval(LOOK_MS)
        self.timer.timeout.connect(self.look)
        self.timer.start()

    # Where it stands ------------------------------------------------------------------------------------------------------------
    def look(self):
        """Modo's tool, selection and action center, and the picture's camera, as they are now."""
        # (Nor while a joint is pulled in Modo's own view, which the picture waits for: they stay where the picture has it.)
        if self.pull is not None or self.panel.left_to_modo:
            return
        stood, begun = None, time.monotonic()
        try:
            if self.wanted() and not self._other():
                tool, *by = self._asked()
                if tool:
                    stood = self._standing(tool, *by)
        except Exception as exc:
            self.panel.status.setText('The transform widget: %s' % exc)
        if stood != self.stood:
            self.stood = stood
            self._lay()
        # (Many items take a while to read: never more than a tenth of Modo's time goes on it.)
        self.timer.setInterval(max(LOOK_MS, int(10000 * (time.monotonic() - begun))))

    def wanted(self):
        """Whether the handles have a place in the picture now: asked for (Transform Handles), in one that follows the scene."""
        return bool(self.view.isVisible() and self.panel.preferences.get('transform_handles') and self.panel._picture_follows())

    def _other(self):
        """Whether the picture's left button is for something else just now: the Focus tool, a region, two pictures compared, a
        picture of the Diagnostics."""
        view = self.view
        return bool(view.aiming or view.region_tool or view.compare.mode is not None or view.compare.diagnostic is not None)

    def _asked(self):
        """Modo's tool, what it moves, its action center and its work plane: forty questions, 3 ms of Modo's thread. While a button is held down none of them has
        another answer, and they are asked once: something pulled in Modo's own view has the handles follow it ten times a second."""
        down = interaction.dragging()
        if down and self.kept is not None:
            return self.kept
        tool = active_tool()
        items = items_selected() if tool else None
        asked = (tool, items, action_center.active(on), work_plane()) if items else (tool, None, None, None)
        self.kept = asked if down else None
        return asked

    def _standing(self, tool, items, center, plane):
        if not items:
            return None
        scene = self.panel._picked_scene()
        camera = (scene or {}).get('camera')
        area = self.view.image_rect()
        if not camera or area.isEmpty():
            return None
        camera = {key: camera[key] for key in CAMERA if key in camera}
        matrix = [float(v) for v in camera['matrix']]
        self.seen = camera, scene['width'], scene['height'], (area.x(), area.y(), area.width(), area.height())
        self.stand = action_center.stand(center, [held(item) for item in items], [widget.unit(matrix[k:k + 3]) for k in (0, 4, 8)], plane)
        # What all that comes to: the same as the last time, nothing is drawn anew.
        return tool, tuple(item.id for item in items), self.stand.key(), repr(self.seen)

    def _framed(self, centre=None):
        """The widget in the picture as it stands (or about another centre, a move's)."""
        return widget.Frame(*self.seen, centre or self.stand.centre, self.stand.axes, self.stand.rings)

    def _lay(self):
        if self.stood is None:
            changed, self.frame, self.found, self.over = bool(self.found), None, [], None
        else:
            self.frame = self._framed()
            self.found = widget.handles(self.frame, widget.TOOLS[self.stood[0]])
            changed, self.over = True, widget.hit(self.found, *self.pointer) if self.pointer else None
        if changed:
            self.view.update()

    # The picture's events -------------------------------------------------------------------------------------------------------
    def event_of(self, event):
        """An event of the picture's; True where it was the widget's."""
        kind = event.type()
        if kind == QtCore.QEvent.Hide and self.pull is not None:
            self._end()
            return False
        if kind == QtCore.QEvent.Leave:
            self.pointer = None
            if self.over is not None and self.pull is None:
                self.over = None
                self.view.update()
            return False
        if self.pull is not None and kind in (QtCore.QEvent.KeyPress, QtCore.QEvent.ShortcutOverride) and event.key() == QtCore.Qt.Key_Escape:
            event.accept()
            if kind == QtCore.QEvent.KeyPress:
                self._end(kept=False)
            return True
        if kind not in (QtCore.QEvent.MouseButtonPress, QtCore.QEvent.MouseMove, QtCore.QEvent.MouseButtonRelease):
            return False
        x, y = float(event.pos().x()), float(event.pos().y())
        if kind == QtCore.QEvent.MouseMove:
            self.pointer = (x, y)
            if self.pull is not None:
                if not event.buttons() & QtCore.Qt.LeftButton:  # (let go where the picture was not told)
                    self._end()
                    return True
                self._to(x, y, bool(event.modifiers() & QtCore.Qt.ControlModifier))
                return True
            if event.buttons() == QtCore.Qt.NoButton and self.found:
                over = widget.hit(self.found, x, y)
                if over != self.over:
                    self.over = over
                    self.view.update()
            return False
        if kind == QtCore.QEvent.MouseButtonPress:
            if event.button() != QtCore.Qt.LeftButton or event.modifiers() & QtCore.Qt.AltModifier or self.pull is not None:
                return self.pull is not None
            self.look()  # (as it stands at this very moment)
            handle = widget.hit(self.found, x, y) if self.found else None
            return handle is not None and self._take(handle, x, y)
        if self.pull is None:
            return False
        if event.button() == QtCore.Qt.LeftButton:
            self._to(x, y, bool(event.modifiers() & QtCore.Qt.ControlModifier), last=True)
            self._end()
        return True

    # A pull ---------------------------------------------------------------------------------------------------------------------
    def _take(self, handle, x, y):
        try:
            items = items_selected()
            self.helds = [held(item) for item in items]
            kinds = {widget.MOVE: ('position',), widget.ROTATE: ('rotation', 'position'), widget.SCALE: ('scale', 'position')}[handle.kind]
            # (Turned or scaled about its own pivot, an item keeps its place: no key is made of that.)
            if handle.kind != widget.MOVE and (self.stand.how != action_center.GROUP or
                                               (len(items) == 1 and math.dist(self.helds[0].place, self.frame.centre) < 1e-9)):
                kinds = kinds[:1]
            start = [(h.identity, (h.position if 'position' in kinds else None, h.rotation if 'rotation' in kinds else None, h.scale if 'scale' in kinds else None)) for h in self.helds]
            self.drag = Drag(lx.eval, start, makes_new(items, kinds))
            self.pull, self.over = widget.Pull(self.frame, handle, x, y), handle
            self.panel._pull_begins(True)
        except Exception as exc:
            self.pull = self.drag = None
            self.panel.status.setText('Cannot move this: %s' % exc)
        self.view.update()
        return True

    def _to(self, x, y, steps, last=False):
        change = self.pull.to(x, y, steps)  # (by every one of the mouse's moves: a turn adds them up)
        change.ground = self.stand.ground
        self.paced(change, x, y, now=last)

    def _step(self, change, x, y):
        """The items put where a pull has them, the handles with them, and beside the pointer how far. All of it at the drag's pace:
        painted at each of a mouse's moves, more than a hundred a second and up to 10 ms each in Modo's window, the handles left
        Modo's thread no time for the pictures of the drag that were ready."""
        self._send(change)
        if self.pull is None:  # (it could not be moved, or was let go)
            return
        if change.kind == widget.MOVE:
            self.frame = self._framed([a + b for a, b in zip(self.pull.frame.centre, change.move)])
            self.found = widget.handles(self.frame, widget.TOOLS[self.stood[0]])
        words = change.said()
        if words:
            QtWidgets.QToolTip.showText(self.view.mapToGlobal(QtCore.QPoint(int(x) + 18, int(y) + 18)), words, self.view, QtCore.QRect(-9, -9, 1, 1))
        self.view.update()

    def _send(self, change):
        """The items put where a pull has them."""
        if self.drag is None or (self.drag.last is None and change.nothing()):
            return
        kept = [start[1] for start in self.drag.start]
        rows = []
        for one, begun in zip(self.helds, kept):
            values = one.values(change, self.stand.how)
            # (Each step says all that the pull may change, so that one that goes back puts it back.)
            rows.append((one.identity, tuple(value if value is not None else was for value, was in zip(values, begun))))
        try:
            self.drag.to(rows)
        except Exception as exc:
            self.panel.status.setText('Cannot move this: %s' % exc)
            self._end(kept=False)

    def _end(self, kept=True):
        self.paced.stop()
        drag, self.drag, self.pull = self.drag, None, None
        QtWidgets.QToolTip.hideText()
        if drag is not None:
            if drag.last is None:  # (nothing was moved)
                self.panel._pull_begins(False)
            try:
                drag.end(kept)
            except Exception as exc:
                self.panel.status.setText('Cannot move this: %s' % exc)
        self.stood = None
        self.look()

    # Its picture ----------------------------------------------------------------------------------------------------------------
    def paint(self, painter):
        if not self.found:
            return
        area = self.view.image_rect()
        shown = area.x(), area.y(), area.width(), area.height()
        if shown != self.seen[3] and self.pull is None:  # the picture zoomed or moved: they stay on it
            self.seen = (*self.seen[:3], shown)
            self.frame = self._framed()
            self.found = widget.handles(self.frame, widget.TOOLS[self.stood[0]])
        held_now = self.pull.handle if self.pull is not None else self.over
        seen = [handle for handle in self.found if self.pull is None or handle == held_now or handle.kind == self.pull.handle.kind]
        # Drawn by Qt's own hand into a small picture, whose edges it makes smooth (the preview's surface has none of that), and laid
        # on until something of it changes: a picture of the scene that comes meanwhile costs nothing more.
        scale = painter.device().devicePixelRatioF()
        key = [(handle.kind, handle.axes, handle.line, handle.square, handle.tip, handle == held_now) for handle in seen], scale
        if key != self.drawn[0]:
            self.drawn = key, *self._drawn(seen, held_now, scale)
        painter.drawImage(self.drawn[2], self.drawn[1])

    def _drawn(self, found, held_now, scale):
        points = [p for handle in found for p in (handle.line or handle.square)]
        left, top = (math.floor(min(p[i] for p in points)) - 12 for i in (0, 1))
        right, bottom = (math.ceil(max(p[i] for p in points)) + 12 for i in (0, 1))
        # (No more of it than the window shows.)
        left, top, right, bottom = max(left, -12), max(top, -12), min(right, self.view.width() + 12), min(bottom, self.view.height() + 12)
        image = QtGui.QImage(max(1, math.ceil((right - left) * scale)), max(1, math.ceil((bottom - top) * scale)), QtGui.QImage.Format_ARGB32_Premultiplied)
        image.setDevicePixelRatio(scale)
        image.fill(0)
        painter = QtGui.QPainter(image)
        try:
            painter.setRenderHint(QtGui.QPainter.Antialiasing)
            painter.translate(-left, -top)
            # (What is farthest from the hand first, so that the middle lies on top.)
            for handle in reversed(found):
                self._draw(painter, handle, handle == held_now)
        finally:
            painter.end()
        return image, QtCore.QPointF(left, top)

    def _draw(self, painter, handle, lit):
        along = handle.axes[0] if len(handle.axes) == 1 else next(a for a in range(3) if a not in handle.axes) if len(handle.axes) == 2 else None
        colour = QtGui.QColor(HELD if lit else PLAIN if along is None else COLOURS[along])
        painter.setPen(QtCore.Qt.NoPen)
        if handle.square:
            if len(handle.axes) == 2:
                colour.setAlpha(190 if lit else 110)
                painter.setBrush(colour)
                painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(*p) for p in handle.square]))
                return
            # The middle: a dot to move by, a small square to scale by.
            x, y = (sum(p[i] for p in handle.square) / 4.0 for i in (0, 1))
            painter.setBrush(colour)
            if handle.kind == widget.MOVE:
                painter.drawEllipse(QtCore.QPointF(x, y), 4.5, 4.5)
            else:
                painter.drawRoundedRect(QtCore.QRectF(x - 5.0, y - 5.0, 10.0, 10.0), 1.5, 1.5)
            return
        line = handle.line
        if handle.tip:
            # Its line ends inside the arrow or the cube, and begins clear of the middle.
            (ax, ay), (bx, by) = line[0], handle.tip
            long = math.hypot(bx - ax, by - ay) or 1.0
            ux, uy = (bx - ax) / long, (by - ay) / long
            line = [(ax + ux * 9.0, ay + uy * 9.0) if long > 24.0 else (ax, ay), (bx, by)]
        around = handle.kind == widget.ROTATE and not handle.axes
        if around and not lit:
            colour.setAlpha(120)
        painter.setBrush(QtCore.Qt.NoBrush)
        painter.setPen(QtGui.QPen(colour, 1.2 if around else 2.6 if lit else 2.0, QtCore.Qt.SolidLine, QtCore.Qt.RoundCap, QtCore.Qt.RoundJoin))
        painter.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(*p) for p in line]))
        if not handle.tip:
            return
        painter.setPen(QtCore.Qt.NoPen)
        painter.setBrush(colour)
        if handle.kind == widget.MOVE:
            tip = [(bx + ux * 12.0, by + uy * 12.0), (bx - uy * 4.6, by + ux * 4.6), (bx + uy * 4.6, by - ux * 4.6)]
        else:
            tip = [(bx + (a * ux - b * uy) * 4.4, by + (a * uy + b * ux) * 4.4) for a, b in ((1, 1), (1, -1), (-1, -1), (-1, 1))]
        painter.drawPolygon(QtGui.QPolygonF([QtCore.QPointF(*p) for p in tip]))
