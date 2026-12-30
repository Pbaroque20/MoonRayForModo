# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Mouse graph navigation and schema-driven property editors for Modo Qt."""
import copy,json,math,re,weakref
from pathlib import Path
from PySide2 import QtCore,QtGui,QtWidgets
from shiboken2 import isValid
from . import editor_style,nodes,parameter_state
# (The canvas and what is drawn on it. Everything is made of Qt's own items and brushes: in Modo a painter handed to a Python
# paint callback can outlive its wrapper, so nothing here paints from Python.)
from .editor_style import ACCENT,CANVAS,CLOSEST,COLORS,GRID,GRID_MAJOR,GRID_MINOR,HEADERS,NODE_BODY,NODE_EDGE,TEXT,TEXT_DIM,TEXT_PORT,even_zoom  # noqa: F401
from .file_inputs import file_parameter,named_as_image
from .scrub_field import Brightening,ScrubSpinBox,ScrubIntBox,begin_drag,end_drag

TYPED=(QtWidgets.QLineEdit,QtWidgets.QAbstractSpinBox,QtWidgets.QComboBox,QtWidgets.QAbstractButton,QtWidgets.QPlainTextEdit)


class TabBetween(QtCore.QObject):
    """Tab and Shift+Tab step through a window's settings in order, each field's controls one after another. Modo
    has a Tab shortcut of its own, which took the key from a field being typed in; it is held off here. fields gives
    the fields in order, at the moment of the key."""
    def __init__(self,fields,parent=None):
        super().__init__(parent);self.fields=fields
    def watch(self,field):
        for widget in [field]+field.findChildren(QtWidgets.QWidget):widget.installEventFilter(self)
    def targets(self):
        found=[]
        for field in self.fields():
            if field is None or not isValid(field) or not field.isVisibleTo(field.window()) or not field.isEnabled():continue
            found+=[w for w in [field]+field.findChildren(QtWidgets.QWidget) if isinstance(w,TYPED) and w.isEnabled() and w.focusPolicy()&QtCore.Qt.TabFocus
                    and not (isinstance(w,QtWidgets.QLineEdit) and isinstance(w.parent(),(QtWidgets.QAbstractSpinBox,QtWidgets.QComboBox)))]
        return found
    def eventFilter(self,watched,event):
        kind=event.type()
        if kind in (QtCore.QEvent.ShortcutOverride,QtCore.QEvent.KeyPress) and event.key() in (QtCore.Qt.Key_Tab,QtCore.Qt.Key_Backtab):
            if kind==QtCore.QEvent.ShortcutOverride:
                event.accept();return True
            targets=self.targets()
            if not targets:return False
            here=watched
            while here is not None and here not in targets:here=here.parent()
            back=event.key()==QtCore.Qt.Key_Backtab or bool(event.modifiers()&QtCore.Qt.ShiftModifier)
            index=targets.index(here) if here in targets else -1
            target=targets[(index+(-1 if back else 1))%len(targets)]
            target.setFocus(QtCore.Qt.BacktabFocusReason if back else QtCore.Qt.TabFocusReason)
            if isinstance(target,QtWidgets.QLineEdit):target.selectAll()
            elif isinstance(target,QtWidgets.QAbstractSpinBox):target.selectAll()
            return True
        return False


def tint_value(widget,value,spec,kind=None,key=None,connected=False):
    """Show in a field's text whether its value is the one it starts as, edited, or a connection's (parameter_state.state), by a
    property the window's style sheet reads (editor_style.restate); a field of several parts shows it in each. No Python paint or
    style callbacks. A field made for a connected input stays greyed out when it is tinted again after an edit (the connection
    still gives the value)."""
    for part in getattr(widget,'spins',None) or [getattr(widget,'number',None) or getattr(widget,'line',None) or widget]:
        if connected:part.setProperty('moonray_connected',True)
        editor_style.restate(part,parameter_state.state(value,spec,kind,key,connected or bool(part.property('moonray_connected'))))


def grid_brush(zoom=1.0):
    """The canvas background at a zoom: a tile of fine lines with a stronger one every fifth. It is drawn at the size it shows at
    (stretched with the view, some of its lines doubled and others went), each line on a whole pixel, and of as many squares as
    bring it nearest to a whole number of pixels, so that it stays in step with the nodes, which settle on the grid."""
    step=GRID*zoom
    while step<CLOSEST:step*=5
    squares=min(range(1,9),key=lambda count:(round(abs(count*5*step-round(count*5*step)),3),count))
    size=max(1,int(round(squares*5*step)));tile=QtGui.QPixmap(size,size);tile.fill(QtGui.QColor(CANVAS))
    painter=QtGui.QPainter(tile)
    for colour,each in ((GRID_MINOR,1),(GRID_MAJOR,5)):
        painter.setPen(QtGui.QPen(QtGui.QColor(colour),1))
        for line in range(0,squares*5,each):
            at=int(round(line*step));painter.drawLine(at,0,at,size);painter.drawLine(0,at,size,at)
    painter.end()
    brush=QtGui.QBrush(tile);brush.setTransform(QtGui.QTransform.fromScale(1.0/zoom,1.0/zoom))
    return brush


def dragged_files(event):
    """The files a drag carries, by path, from Explorer or any program that drags files; [] for a drag of anything else."""
    return [url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile()]


def answer_drag(event,taken):
    """Answer a drag of files, and whether it is taken: as a copy whatever key is held, for with Shift Explorer offers to move its
    files, and deletes them where that is accepted. One not taken is accepted all the same, as nothing to do: the pointer says no,
    and Qt offers it to no widget around this one, Modo's own among them, as it does one that is ignored."""
    action=QtCore.Qt.IgnoreAction
    if taken:action=next((held for held in (QtCore.Qt.CopyAction,QtCore.Qt.LinkAction) if event.possibleActions()&held),action)
    event.setDropAction(action);event.accept()
    return action!=QtCore.Qt.IgnoreAction


def curve(a,b):
    distance=max(50,abs(b.x()-a.x())*.5)
    path=QtGui.QPainterPath(a);path.cubicTo(a+QtCore.QPointF(distance,0),b-QtCore.QPointF(distance,0),b)
    return path


class QuickAdd(QtWidgets.QFrame):
    """The Add Node popup: a field to type a node's name in, over the list of every node. What is typed picks the node
    it names and scrolls the list to it: the first whose name begins with it, or else the first whose name holds it.
    Enter, or a click on a name, adds that node; the arrow keys move through the list. tips gives each name's tooltip;
    without it, the material nodes' descriptions are used. colours: that of each name's wires, a dot before it."""
    def __init__(self,parent,kinds,chosen,tips=None,colours=None):
        super().__init__(parent,QtCore.Qt.Popup);self.setObjectName('popup')
        self.chosen=chosen;self.kinds=sorted(kinds,key=str.casefold)
        layout=QtWidgets.QVBoxLayout(self);layout.setContentsMargins(8,8,8,8);layout.setSpacing(6)
        self.search=QtWidgets.QLineEdit();self.search.setPlaceholderText('Node name');layout.addWidget(self.search)
        self.results=QtWidgets.QListWidget();self.results.setIconSize(QtCore.QSize(editor_style.DOT,editor_style.DOT));layout.addWidget(self.results)
        self.results.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.results.setFocusPolicy(QtCore.Qt.NoFocus)
        if tips is None:
            from .node_descriptions import tooltip
            tips={kind:tooltip(kind) for kind in self.kinds}
        for kind in self.kinds:
            row=QtWidgets.QListWidgetItem(kind);row.setToolTip(tips.get(kind,''));self.results.addItem(row)
            if colours and kind in colours:row.setIcon(editor_style.dot(colours[kind]))
        # As wide as its longest name.
        self.results.ensurePolished();self.results.setMinimumSize(max(240,self.results.sizeHintForColumn(0)+18),300)
        if self.results.count():self.results.setCurrentRow(0)
        self.search.textChanged.connect(self.find);self.search.returnPressed.connect(self.accept)
        self.results.itemClicked.connect(lambda item:self.accept())
        self.search.installEventFilter(self)
    def match(self,text):
        """The row of the node what is typed names: a name beginning with it, else one holding it; None for none."""
        query=text.casefold().strip()
        if not query:return 0 if self.kinds else None
        for test in (lambda name:name.startswith(query),lambda name:any(word.startswith(query) for word in name.split()),lambda name:query in name):
            for row,kind in enumerate(self.kinds):
                if test(kind.casefold()):return row
        return None
    def find(self,text):
        row=self.match(text)
        if row is None:
            # Nothing is called that: no node is picked, and Enter adds none.
            self.results.setCurrentRow(-1);self.results.clearSelection();return
        self.results.setCurrentRow(row)
        self.results.scrollToItem(self.results.item(row),QtWidgets.QAbstractItemView.PositionAtCenter)
    def eventFilter(self,watched,event):
        # The arrow keys move through the list while the text stays in the field.
        if event.type()==QtCore.QEvent.KeyPress and event.key() in (QtCore.Qt.Key_Down,QtCore.Qt.Key_Up) and self.results.count():
            step=1 if event.key()==QtCore.Qt.Key_Down else -1
            self.results.setCurrentRow(max(0,min(self.results.count()-1,self.results.currentRow()+step)));return True
        if event.type()==QtCore.QEvent.KeyPress and event.key()==QtCore.Qt.Key_Escape:
            self.close();return True
        return super().eventFilter(watched,event)
    def accept(self):
        item=self.results.currentItem() if self.results.currentRow()>=0 else None
        self.close()
        if item is not None:self.chosen(item.text())
    def open_at(self,point):
        # Kept on the screen the pointer is on.
        self.adjustSize()
        screen=QtWidgets.QApplication.screenAt(point) or QtWidgets.QApplication.primaryScreen()
        area=screen.availableGeometry()
        x=min(max(point.x(),area.left()),area.right()-self.width());y=min(max(point.y(),area.top()),area.bottom()-self.height())
        self.move(x,y);self.show();self.raise_();self.activateWindow();self.search.setFocus(QtCore.Qt.PopupFocusReason)


class GraphView(QtWidgets.QGraphicsView):
    def __init__(self,editor,scene):
        super().__init__(scene);self.editor=editor;self.start_socket=None;self.rubber=None;self.pan=None;self.move_before=None;self.lifted=None
        # The marquee, from the point it began, and what was selected already where it adds to that; holding: the left button
        # is down on the canvas, and the list of properties waits for it to come up.
        self.band=None;self.band_from=None;self.band_base=[];self.holding=False
        # Files dragged over the canvas (dragEnterEvent), None while there are none; what would take them (outline), and the
        # item that outlines it.
        self.dragged=None;self.outlined=None;self.drop_mark=None
        # The end (node, input) of the wire that the node being dragged lies on and would go into (mark_wire).
        self.into=None
        self.setRenderHint(QtGui.QPainter.Antialiasing);self.setDragMode(self.RubberBandDrag)
        # The whole view drawn again at each change: Qt's least update left a moved node's wire where it had been on a
        # tester's screen until something drew the whole view (a node deleted). A graph is small enough for it.
        self.setViewportUpdateMode(self.FullViewportUpdate)
        self.setTransformationAnchor(self.AnchorUnderMouse);self.setBackgroundBrush(grid_brush())
        # Panning is by dragging; the canvas has no edges to scroll to.
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff);self.setVerticalScrollBarPolicy(QtCore.Qt.ScrollBarAlwaysOff)
        self.setFrameShape(QtWidgets.QFrame.NoFrame)
        self.setToolTip('')
    def socket_at(self,point):
        for item in self.items(point):
            if getattr(item,'is_socket',False):return item
    def node_at(self,point):
        owner=self.itemAt(point)
        while owner is not None and not hasattr(owner,'identity'):owner=owner.parentItem()
        return owner
    def cancel_wire(self):
        if self.rubber and self.rubber.scene():self.scene().removeItem(self.rubber)
        self.rubber=None;self.start_socket=None;self.lifted=None
    def wired_to(self,identity,key):
        """The node feeding an input, or None."""
        target=getattr(self.editor,'target',None)
        try:node=target(identity) if callable(target) else self.editor.graph['nodes'].get(identity)
        except (KeyError,ValueError):return None
        return ((node or {}).get('inputs') or {}).get(key)
    def wire_at(self,point,near=7):
        """The end (node, input) of the wire that runs within so many pixels of a point of the view, or None."""
        best=None
        for edge in self.editor.links:
            path=edge.path();last=None
            for step in range(41):
                here=QtCore.QPointF(self.mapFromScene(path.pointAtPercent(step/40.0)))
                if last is not None:
                    along,away=here-last,QtCore.QPointF(point)-last
                    long=along.x()**2+along.y()**2
                    t=max(0.0,min(1.0,(away.x()*along.x()+away.y()*along.y())/long)) if long else 0.0
                    off=math.hypot(away.x()-t*along.x(),away.y()-t*along.y())
                    if off<=near and (best is None or off<best[0]):best=(off,edge.connection)
                last=here
        return best[1] if best else None
    def wire_under(self):
        """The end of the wire a dragged node lies on, where it could go into that (Editor.fits_wire): of several the one that runs
        through more of it."""
        goes=getattr(self.editor,'goes_between',None)
        chosen=[item for item in self.scene().selectedItems() if hasattr(item,'sockets')]
        if goes is None or len(chosen)!=1 or not goes(chosen[0].identity):return None
        box,found=chosen[0].sceneBoundingRect(),[]
        for edge in self.editor.links:
            path=edge.path()
            if not path.boundingRect().adjusted(-1,-1,1,1).intersects(box):continue
            inside=sum(box.contains(path.pointAtPercent(step/40.0)) for step in range(1,40))
            if inside:found.append((inside,edge.connection))
        for _,connection in sorted(found,key=lambda entry:-entry[0]):
            if self.editor.fits_wire(chosen[0].identity,connection):return connection
        return None
    def mark_wire(self):
        """That wire lit while the node is over it. (The wires are drawn anew as the node moves.)"""
        self.into=self.wire_under()
        for edge in self.editor.links:
            # (Over the node, which else hides the wire between two that stand close.)
            if edge.connection==self.into:edge.setPen(QtGui.QPen(QtGui.QColor(editor_style.ACCENT),4,QtCore.Qt.SolidLine,QtCore.Qt.RoundCap));edge.setZValue(5)
    def let_go_on_wire(self):
        """The node let go on a wire (mark_wire) connected into it, by an editor that does that: its move and the wiring are one step to
        undo, which the editor makes. Whether it was."""
        into,self.into=self.into,None
        put=getattr(self.editor,'put_between',None)
        chosen=[item.identity for item in self.scene().selectedItems() if hasattr(item,'sockets')]
        return into is not None and put is not None and len(chosen)==1 and put(chosen[0],into,self.move_before)
    def output_socket(self,identity):
        return next((item for item in self.scene().items() if getattr(item,'is_socket',False) and item.identity==identity and item.key is None),None)
    def wheelEvent(self,event):
        factor=1.15 if event.angleDelta().y()>0 else 1/1.15
        # Zooming in is always allowed up to three times life size, and zooming out down to a twentieth. Framing a
        # large graph can leave the view smaller than a fifth; held to that as a floor in both directions, the wheel
        # then did nothing at all.
        now=self.transform().m11();wanted=now*factor
        if (factor>1 and wanted<=3.0) or (factor<1 and wanted>=.05):
            settled=even_zoom(wanted)
            # (Far out, that may be the zoom it has.)
            if (settled-now)*(factor-1)<=1e-9:settled=wanted
            self.scale(settled/now,settled/now)
        event.accept()
    def fit(self,bounds):
        """Show this part of the canvas whole, never larger than life: a small graph is not blown up to fill the window."""
        self.fitInView(bounds,QtCore.Qt.KeepAspectRatio)
        now=self.transform().m11();settled=even_zoom(min(1.0,now),math.floor);self.scale(settled/now,settled/now)
    # The grid is drawn for the zoom it is seen at (grid_brush). fitInView is followed by one of these (fit).
    def scale(self,across,down):
        super().scale(across,down);self.setBackgroundBrush(grid_brush(self.transform().m11()))
    def resetTransform(self):
        super().resetTransform();self.setBackgroundBrush(grid_brush())
    def mousePressEvent(self,event):
        # Middle drag pans, and so does Alt with the left button.
        if event.button()==QtCore.Qt.MiddleButton or (event.button()==QtCore.Qt.LeftButton and event.modifiers()&QtCore.Qt.AltModifier):
            self.pan=event.pos();self.setCursor(QtCore.Qt.ClosedHandCursor);event.accept();return
        socket=self.socket_at(event.pos())
        if socket and event.button()==QtCore.Qt.LeftButton:
            self.cancel_wire()
            # A connected input picks its wire up, held from the node that feeds it: let go over nothing to
            # disconnect it, over another input to move it there, or back on this input to leave it.
            source=self.wired_to(socket.identity,socket.key) if socket.key is not None else None
            held=self.output_socket(source) if source else None
            if held is not None:
                self.lifted=(socket.identity,socket.key,source);socket=held
            self.start_socket=socket
            self.rubber=self.scene().addPath(curve(socket.scenePos(),socket.scenePos()),QtGui.QPen(QtGui.QColor('#a9d7ff'),2,QtCore.Qt.DashLine));self.rubber.setZValue(10)
            self.editor.focus_socket(socket.identity,socket.key)
            event.accept();return
        if event.button()==QtCore.Qt.LeftButton:
            self.holding=True
            if self.node_at(event.pos()) is None:
                self.begin_band(event);event.accept();return
            self.move_before=copy.deepcopy(self.editor.graph)
        super().mousePressEvent(event)
    def begin_band(self,event):
        """A marquee from empty canvas, drawn from the first pixel: Qt's own waits for the mouse to have moved 10 pixels or so.
        Ctrl or Shift adds to what is selected."""
        adding=bool(event.modifiers()&(QtCore.Qt.ControlModifier|QtCore.Qt.ShiftModifier))
        self.band_base=list(self.scene().selectedItems()) if adding else []
        if not adding:self.scene().clearSelection()
        self.band_from=event.pos()
        self.band=QtWidgets.QRubberBand(QtWidgets.QRubberBand.Rectangle,self.viewport())
        self.band.setGeometry(QtCore.QRect(self.band_from,QtCore.QSize()));self.band.show()
    def move_band(self,point):
        area=QtCore.QRect(self.band_from,point).normalized()
        self.band.setGeometry(area)
        shape=QtGui.QPainterPath();shape.addPolygon(self.mapToScene(area));shape.closeSubpath()
        self.scene().setSelectionArea(shape,self.viewportTransform())
        for item in self.band_base:item.setSelected(True)
    def end_band(self):
        self.band.hide();self.band.deleteLater()
        self.band=None;self.band_from=None;self.band_base=[]
    def mouseMoveEvent(self,event):
        if self.band is not None:
            self.move_band(event.pos());event.accept();return
        if self.pan is not None:
            delta=event.pos()-self.pan;self.pan=event.pos()
            self.horizontalScrollBar().setValue(self.horizontalScrollBar().value()-delta.x());self.verticalScrollBar().setValue(self.verticalScrollBar().value()-delta.y());event.accept();return
        if self.start_socket:
            start=self.start_socket;end=self.socket_at(event.pos());point=self.mapToScene(event.pos())
            a,b=(start.scenePos(),point) if start.key is None else (point,start.scenePos())
            self.rubber.setPath(curve(a,b));valid=end and end.key is not start.key and ((end.key is None)!=(start.key is None))
            if valid:
                source,target=(start,end) if start.key is None else (end,start)
                valid=self.editor.can_connect(source.identity,target.identity,target.key)
            self.rubber.setPen(QtGui.QPen(QtGui.QColor('#89ce94' if valid else '#a9d7ff' if end is None else '#f08a84'),2,QtCore.Qt.DashLine));event.accept();return
        super().mouseMoveEvent(event)
        if self.move_before is not None and self.holding:self.mark_wire()
    def mouseReleaseEvent(self,event):
        if event.button()==QtCore.Qt.LeftButton and self.holding:
            self.holding=False;self.editor.selection_settled()
        if self.band is not None and event.button()==QtCore.Qt.LeftButton:
            self.end_band();event.accept();return
        if self.pan is not None and event.button() in (QtCore.Qt.MiddleButton,QtCore.Qt.LeftButton):
            self.pan=None;self.unsetCursor();event.accept();return
        if self.start_socket and event.button()==QtCore.Qt.LeftButton and self.lifted:
            identity,key,source=self.lifted;end=self.socket_at(event.pos());self.cancel_wire()
            if end is not None and (end.identity,end.key)==(identity,key):self.editor.socket(identity,key)
            elif end is not None and end.key is not None and self.editor.can_connect(source,end.identity,end.key):
                self.editor.unlink(identity,key);self.editor.connect_nodes(source,end.identity,end.key)
            else:
                self.editor.unlink(identity,key);self.editor.info.setText('Disconnected '+key.replace('_',' ')+'.')
            event.accept();return
        if self.start_socket and event.button()==QtCore.Qt.LeftButton:
            start=self.start_socket;end=self.socket_at(event.pos());self.cancel_wire()
            if end and end is not start and ((end.key is None)!=(start.key is None)):
                source,target=(start,end) if start.key is None else (end,start)
                self.editor.connect_nodes(source.identity,target.identity,target.key)
            elif end is start:self.editor.socket(start.identity,start.key)
            elif end is None and start.key is not None and self.node_at(event.pos()) is None:
                # An input's wire let go over empty canvas: choose the node to feed it.
                self.editor.quick_add(self.mapToScene(event.pos()),event.globalPos(),(start.identity,start.key))
            elif end is None and start.key is None and self.node_at(event.pos()) is None and hasattr(self.editor,'add_wired'):
                # An output's: the node to take it.
                self.editor.quick_add(self.mapToScene(event.pos()),event.globalPos(),feeds=start.identity)
            else:self.editor.info.setText('Connection cancelled.')
            event.accept();return
        super().mouseReleaseEvent(event)
        if self.move_before is not None:
            self.editor.snap_selected()
            if not self.let_go_on_wire():
                # A click moved nothing, and is no step to undo.
                if self.editor.graph!=self.move_before:self.editor.remember(self.move_before)
            self.move_before=None
    def mouseDoubleClickEvent(self,event):
        if event.button()==QtCore.Qt.LeftButton and self.itemAt(event.pos()) is None:
            self.editor.quick_add(self.mapToScene(event.pos()),event.globalPos());event.accept();return
        # On a wire: a node to go into it. (A wire's item is all the canvas under its bend: beside the wire, that is empty.)
        if event.button()==QtCore.Qt.LeftButton and self.node_at(event.pos()) is None and hasattr(self.editor,'add_wired'):
            self.editor.quick_add(self.mapToScene(event.pos()),event.globalPos(),between=self.wire_at(event.pos()));event.accept();return
        super().mouseDoubleClickEvent(event)
    def keyPressEvent(self,event):
        key=event.key()
        if key==QtCore.Qt.Key_Escape:
            self.cancel_wire();self.editor.pending=None;event.accept();return
        if event.matches(QtGui.QKeySequence.Undo):self.editor.undo();event.accept();return
        if event.matches(QtGui.QKeySequence.Redo):self.editor.redo();event.accept();return
        if key==QtCore.Qt.Key_D and event.modifiers()&QtCore.Qt.ControlModifier:self.editor.duplicate();event.accept();return
        if key in (QtCore.Qt.Key_Delete,QtCore.Qt.Key_Backspace):self.editor.remove();event.accept();return
        if key==QtCore.Qt.Key_F:self.editor.frame();event.accept();return
        if key in (QtCore.Qt.Key_A,QtCore.Qt.Key_Home):self.editor.frame(everything=True);event.accept();return
        if key==QtCore.Qt.Key_Tab:
            point=self.mapFromGlobal(QtGui.QCursor.pos())
            if not self.rect().contains(point):point=self.rect().center()
            self.editor.quick_add(self.mapToScene(point),self.mapToGlobal(point));event.accept();return
        super().keyPressEvent(event)
    def focusNextPrevChild(self,forward):
        # Tab opens the add-node search here rather than leaving the canvas.
        return False
    def event(self,event):
        # Tab is the canvas's own, before any shortcut of Modo's or of the window takes it.
        if event.type()==QtCore.QEvent.ShortcutOverride and event.key()==QtCore.Qt.Key_Tab:
            event.accept();return True
        return super().event(event)
    def enterEvent(self,event):
        # The pointer over the canvas gives it the keys, so that Tab adds a node there whatever was clicked last;
        # but not from a field being typed in.
        focused=QtWidgets.QApplication.focusWidget()
        if not isinstance(focused,(QtWidgets.QLineEdit,QtWidgets.QAbstractSpinBox,QtWidgets.QPlainTextEdit,QtWidgets.QTextEdit)):
            self.setFocus(QtCore.Qt.MouseFocusReason)
        super().enterEvent(event)
    def contextMenuEvent(self,event):
        socket=self.socket_at(event.pos());item=self.itemAt(event.pos())
        owner=self.node_at(event.pos())
        identity=getattr(owner,'identity',None)
        graph=self.editor.graph
        menu=QtWidgets.QMenu(self);connection=None
        def entry(label,what,enabled=True):
            # Made first and then added; each says what it does through its data.
            action=QtWidgets.QAction(label,menu);action.setData(what);action.setEnabled(enabled);menu.addAction(action)
        if socket and socket.key is not None:
            connection=(socket.identity,socket.key);entry('Disconnect '+socket.key.replace('_',' '),'disconnect')
        elif item and getattr(item,'connection',None):
            connection=item.connection;entry('Disconnect','disconnect')
        if identity in graph['nodes']:
            if owner is not None and not owner.isSelected():
                self.scene().clearSelection();owner.setSelected(True)
            if connection:menu.addSeparator()
            if nodes.category(graph['nodes'][identity]['type'])=='material':
                entry('Material Output (current)' if identity==graph['root'] else 'Set as Material Output','output',identity!=graph['root'])
            kind=graph['nodes'][identity]['type']
            if nodes.category(kind)=='displacement' or kind=='ocean':
                # The displacement output, set or taken off again; an Ocean node's through the Vector Displacement it feeds
                # (Editor.displacement_output adds one where there is none).
                shown=graph.get('displacement');fed=(graph['nodes'].get(shown) or {}).get('inputs') or {}
                current=shown==identity or (kind=='ocean' and fed.get('vector')==identity)
                entry('Clear Displacement Output' if current else 'Set as Displacement Output','displacement')
            if nodes.category(kind) in ('map','material') and getattr(self.editor,'item',None) is not None:
                # Solo (solo.py): this node's colour alone on the material's meshes, in the preview window.
                from . import solo
                entry('Stop Solo' if solo.is_node(self.editor.item.id,identity) else 'Solo in Preview','solo')
            if getattr(owner,'hidden_ports',0) or identity in self.editor.expanded:
                entry('Show Fewer Inputs' if identity in self.editor.expanded else 'Show All Inputs','expand')
            entry('Duplicate\tCtrl+D','duplicate')
            entry('Delete\tDel','delete')
            # The loose network this node is part of, beside the material's own (Editor.loose_network).
            entry('Remove Network...','remove_network',bool(self.editor.loose_network(identity)))
        if not menu.isEmpty():menu.addSeparator()
        entry('Add Node...\tTab','add');entry('Frame Selected\tF','frame');entry('Frame All\tA','frame_all')
        chosen=menu.exec_(event.globalPos())
        what=chosen.data() if chosen is not None else None
        if what=='output':self.editor.output(identity)
        elif what=='displacement':self.editor.displacement_output()
        elif what=='solo':
            from . import solo
            if solo.is_node(self.editor.item.id,identity):solo.clear()
            else:
                node=graph['nodes'][identity]
                solo.solo_node(self.editor.item.id,identity,'%s in %s'%(node.get('label') or node['type'],self.editor.item.name))
        elif what=='disconnect':self.editor.unlink(*connection)
        elif what=='expand':self.editor.toggle_expanded(identity)
        elif what=='duplicate':self.editor.duplicate()
        elif what=='delete':self.editor.remove()
        elif what=='remove_network':self.editor.remove_network(identity)
        elif what=='add':self.editor.quick_add(self.mapToScene(event.pos()),event.globalPos())
        elif what=='frame':self.editor.frame()
        elif what=='frame_all':self.editor.frame(everything=True)
    # Files dragged from Explorer onto the canvas: images are the editor's to load (Editor.drop_target, drop_images), and every
    # other file is refused here. An editor that loads none (the compositor's) leaves each drag to Qt, as any drag but one of files is.
    def dragEnterEvent(self,event):
        files=dragged_files(event) if hasattr(self.editor,'drop_images') else []
        self.dragged=None
        if not files:super().dragEnterEvent(event);return
        from .textures import same_image
        images=[path for path in files if named_as_image(path)]
        self.dragged={'files':files,'taken':bool(images),'single':same_image(images)}
        self.dragMoveEvent(event)
    def dragMoveEvent(self,event):
        if self.dragged is None:super().dragMoveEvent(event);return
        taken=answer_drag(event,self.dragged['taken'])
        self.outline(self.editor.drop_target(event.pos()) if taken and self.dragged['single'] else None)
    def dragLeaveEvent(self,event):
        if self.dragged is None:super().dragLeaveEvent(event);return
        self.dragged=None;self.outline(None)
    def dropEvent(self,event):
        if self.dragged is None:super().dropEvent(event);return
        dragged,self.dragged=self.dragged,None;self.outline(None)
        if not answer_drag(event,dragged['taken']):return
        editor,point=self.editor,self.mapToScene(event.pos())
        target=editor.drop_target(event.pos()) if dragged['single'] else None
        # Loaded once Explorer has its answer: it waits for this to return, and would hang on a message box of the editor's.
        def load():
            if not (isValid(self) and self.isVisible()):return
            # The keys come to the canvas with the images: Ctrl+Z takes them off again, and is not Explorer's, undoing a file.
            self.activateWindow();self.setFocus(QtCore.Qt.OtherFocusReason)
            editor.drop_images(dragged['files'],point,target)
        QtCore.QTimer.singleShot(0,load)
    def outline(self,target):
        """Outline what an image let go here would go to (Editor.drop_target; Node.drop_outline); None for nothing."""
        if target==self.outlined and (target is None or isValid(self.drop_mark)):return
        if self.drop_mark is not None and isValid(self.drop_mark):self.scene().removeItem(self.drop_mark)
        self.outlined=target
        self.drop_mark=self.editor.items[target[0]].drop_outline(target[1]) if target else None


class VectorEdit(QtWidgets.QWidget):
    color_accepted=QtCore.Signal()
    def __init__(self,count,color,parent):
        super().__init__(parent);layout=QtWidgets.QHBoxLayout(self);layout.setContentsMargins(0,0,0,0);self.spins=[];self.choosing_color=False
        for _ in range(count):
            spin=QtWidgets.QDoubleSpinBox();spin.setRange(0.0,1.0) if color else spin.setRange(-1e12,1e12);spin.setDecimals(6);spin.setSingleStep(.01);layout.addWidget(spin);self.spins.append(spin)
        if color:
            self.swatch=QtWidgets.QPushButton();self.swatch.setFixedSize(40,24);self.swatch.setAutoDefault(False);self.swatch.setDefault(False);self.swatch.setAccessibleName('Choose color');layout.addWidget(self.swatch);self.swatch.clicked.connect(self.choose)
            for spin in self.spins:spin.valueChanged.connect(self.update_swatch)
            self.update_swatch()
    def update_swatch(self,*args):
        color=QtGui.QColor.fromRgbF(*[max(0,min(1,s.value())) for s in self.spins[:3]])
        self.swatch.setStyleSheet(editor_style.swatch(color.name()))
        self.swatch.setToolTip('Choose color — RGB '+', '.join(format(s.value(),'.4g') for s in self.spins[:3]))
    def choose(self):
        # The kit's colour popup (colour_popup), beside the swatch; the numbers follow it as it is chosen.
        from .colour_popup import pick
        initial=[max(0,min(1,s.value())) for s in self.spins[:3]]
        def follow(rgb):
            for spin,value in zip(self.spins,rgb):spin.setValue(value)
        self.choosing_color=True
        try:color=pick(initial,self,self.swatch,follow)
        finally:self.choosing_color=False
        if color is not None:
            follow(color)
            self.color_accepted.emit()

from .node_defaults import value as default_value

class NumericField(ScrubSpinBox):
    """A persistent property control; entering a value never destroys its widget. Dragged on, number or arrows, it steps
    as the preview window's EV does (scrub_field)."""
    changed=QtCore.Signal(str,str,int,float)
    focused=QtCore.Signal(str,str)
    def __init__(self,identity,key,layer,spec,value,parent=None,kind=None,connected=False):
        super().__init__(parent)
        self.identity,self.key,self.layer=identity,key,layer
        self.spec,self.kind=spec,kind
        # 0.01 a step, 0.001 with Ctrl and 0.1 with Shift, dragged or by the arrows (a tester found 0.1 too coarse).
        self.setDecimals(6);self.setSingleStep(.01);self.COARSE=10;self.setKeyboardTracking(False)
        self.setRange(float(str(spec.get('min',-1e12)).rstrip('f')),
                      float(str(spec.get('max',1e12)).rstrip('f')))
        self.setValue(float(value or 0));self.setFrame(False)
        self.setAccessibleName(key)
        tint_value(self,value,spec,kind,key,connected)
        self.setFocusPolicy(QtCore.Qt.StrongFocus)
        self.valueChanged.connect(self.publish)
    def focusInEvent(self,event):
        super().focusInEvent(event);self.focused.emit(self.identity,self.key)
    def wheelEvent(self,event):
        # Scrolling the list of properties must not change the ones the pointer passes over.
        if self.hasFocus():super().wheelEvent(event)
        else:event.ignore()
    @QtCore.Slot(float)
    def publish(self,value):
        tint_value(self,value,self.spec,self.kind,self.key)
        self.changed.emit(self.identity,self.key,self.layer,value)


class QuietSlider(QtWidgets.QSlider):
    """A slider that scrolling the list of properties passes over, as it does a number."""
    def wheelEvent(self,event):
        if self.hasFocus():super().wheelEvent(event)
        else:event.ignore()


class SliderRow(QtWidgets.QWidget):
    """A number and a slider across a range. The slider moves the number as it is dragged and the value is taken when it is let
    go (commit), as one step to undo; a click or a key on it is taken at once. A number typed past the ends stands, with the
    slider at that end. Without a commit the number says each step of the slider's drag itself, as it does when it is dragged on:
    for an editor that keeps up with it, and keeps a drag as one step to undo (scrub_field)."""
    STEPS=1000
    def __init__(self,number,span,commit=None,parent=None):
        super().__init__(parent)
        self.number,self.commit,self.low,self.high=number,commit,span[0],span[1]
        layout=QtWidgets.QHBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(8)
        self.number.setDecimals(min(3,self.number.decimals()));self.number.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons);self.number.setFixedWidth(64)
        self.slider=QuietSlider(QtCore.Qt.Horizontal,self);self.slider.setRange(0,self.STEPS);self.slider.setFocusPolicy(QtCore.Qt.ClickFocus)
        self.slider.setSingleStep(self.STEPS//100);self.slider.setPageStep(self.STEPS//10)
        layout.addWidget(self.number);layout.addWidget(self.slider,1)
        self.place(self.number.value())
        self.number.valueChanged.connect(self.place)
        self.slider.valueChanged.connect(self.moved)
        if self.commit is None:self.slider.sliderPressed.connect(begin_drag)
        self.slider.sliderReleased.connect(self.released)
    def interpretText(self):
        self.number.interpretText()
    def value(self):
        return self.number.value()
    def place(self,value):
        # Under the hand the slider stays where the hand has it.
        if self.slider.isSliderDown():return
        blocker=QtCore.QSignalBlocker(self.slider)
        self.slider.setValue(int(round((min(self.high,max(self.low,value))-self.low)/(self.high-self.low)*self.STEPS)))
        del blocker
    def picked(self,position):
        return round(self.low+(self.high-self.low)*position/self.STEPS,3)
    def moved(self,position):
        if self.slider.isSliderDown() and self.commit is not None:
            # Shown as it is dragged; not yet taken.
            blocker=QtCore.QSignalBlocker(self.number)
            self.number.setValue(self.picked(position))
            del blocker
        else:self.number.setValue(self.picked(position))
    def released(self):
        if self.commit is None:
            end_drag();self.place(self.number.value())
        # Shown while dragged with the number's signals held, so this is what publishes it.
        else:self.commit(self.number.value())
    def hideEvent(self,event):
        # Taken away mid-drag (another node chosen): the drag ends, so that nothing waits on its release.
        if self.commit is None and self.slider.isSliderDown():end_drag()
        super().hideEvent(event)


class RadialField(SliderRow):
    """A hue or an angle in the graph editor (parameter_state.slider_range): its property's number, and the slider."""
    def __init__(self,identity,key,layer,spec,value,span,parent=None,kind=None,connected=False):
        number=NumericField(identity,key,layer,spec,value,None,kind=kind,connected=connected)
        super().__init__(number,span,number.publish,parent)
        self.identity,self.key=identity,key
        self.changed,self.focused=number.changed,number.focused
        self.slider.sliderPressed.connect(lambda:self.focused.emit(self.identity,self.key))


# The spaces a ramp or gradient can be laid out in, said plainly and with the usual ones first.
SPACE_LABELS={'object':'Object (stays on the object)','world':'World (fixed in the scene)','texture':'Texture (follows the UVs)',
              'render':'Render (follows the camera)','camera':'Camera (follows the camera)','screen':'Screen (follows the picture)',
              'reference':'Reference (a rest position)'}
SPACE_ORDER=(4,2,6,0,1,3,5)


class ChoiceField(QtWidgets.QComboBox):
    """A switch or a list of named values that is always there to click. As a cell editor made
    on demand it lost the click that opened its list and had to be nudged with an arrow key."""
    changed=QtCore.Signal(str,str,int,int)
    def __init__(self,identity,key,layer,spec,value,parent=None,kind=None,connected=False):
        super().__init__(parent)
        self.identity,self.key,self.layer=identity,key,layer
        self.spec,self.kind=spec,kind
        if spec['type']=='Bool':entries=[('Off',0),('On',1)]
        else:entries=[(' '.join(word.capitalize() for word in str(label).replace('_',' ').split()),int(number)) for label,number in sorted(spec['enum'].items(),key=lambda entry:int(entry[1]))]
        if key=='space':
            # Say what each space means for where the pattern sits; MoonRay's names alone do not.
            entries=[(SPACE_LABELS.get(label.casefold(),label),number) for label,number in entries]
            entries.sort(key=lambda entry:SPACE_ORDER.index(entry[1]) if entry[1] in SPACE_ORDER else len(SPACE_ORDER))
        for label,number in entries:self.addItem(label,number)
        self.setCurrentIndex(max(0,self.findData(int(value or 0))))
        self.setFrame(False);self.setAccessibleName(key);self.setFocusPolicy(QtCore.Qt.StrongFocus);editor_style.roomy(self)
        tint_value(self,value,spec,kind,key,connected)
        # Only a choice made by hand counts, not the value being set from the graph.
        self.activated.connect(self.publish)
    def wheelEvent(self,event):
        # Scrolling the list of properties must not change the ones the pointer passes over.
        if self.hasFocus():super().wheelEvent(event)
        else:event.ignore()
    @QtCore.Slot(int)
    def publish(self,index):
        self.changed.emit(self.identity,self.key,self.layer,int(self.itemData(index)))


# Switches shown as a box to tick rather than an Off/On list (the user, 2026-12-15: "let's have invert for image nodes
# into a toggle instead of a drop-down to select between On/Off"): (node kind, parameter).
TOGGLES={('image','invert'),('modo_environment_image','invert')}


def toggled(kind,key,spec):
    """Whether this switch is a box to tick (TOGGLES)."""
    return spec.get('type')=='Bool' and (kind,key) in TOGGLES


class ToggleField(QtWidgets.QCheckBox):
    """A switch ticked on or off in one click, said as ChoiceField says it (changed: 0 or 1)."""
    changed=QtCore.Signal(str,str,int,int)
    def __init__(self,identity,key,layer,spec,value,parent=None,kind=None,connected=False):
        super().__init__(parent)
        self.identity,self.key,self.layer=identity,key,layer
        self.spec,self.kind=spec,kind
        on=value if isinstance(value,bool) else str(value).strip().lower() in ('1','true','on','yes')
        self.setChecked(bool(on))
        self.setAccessibleName(key);self.setFocusPolicy(QtCore.Qt.StrongFocus)
        tint_value(self,value,spec,kind,key,connected)
        # Only a click counts, not the value being set from the graph.
        self.clicked.connect(self.publish)
    @QtCore.Slot(bool)
    def publish(self,checked):
        tint_value(self,bool(checked),self.spec,self.kind,self.key)
        self.changed.emit(self.identity,self.key,self.layer,int(bool(checked)))


class IntegerField(ScrubIntBox):
    """A whole number that is always there to edit, dragged on as a NumericField is."""
    changed=QtCore.Signal(str,str,int,int)
    def __init__(self,identity,key,layer,spec,value,parent=None,kind=None,connected=False):
        super().__init__(parent)
        self.identity,self.key,self.layer=identity,key,layer
        self.spec,self.kind=spec,kind
        self.setKeyboardTracking(False)
        self.setRange(int(float(str(spec.get('min',-2147483647)).rstrip('f'))),int(float(str(spec.get('max',2147483647)).rstrip('f'))))
        self.setValue(int(value or 0));self.setFrame(False);self.setAccessibleName(key);self.setFocusPolicy(QtCore.Qt.StrongFocus)
        tint_value(self,value,spec,kind,key,connected)
        self.valueChanged.connect(self.publish)
    def wheelEvent(self,event):
        if self.hasFocus():super().wheelEvent(event)
        else:event.ignore()
    @QtCore.Slot(int)
    def publish(self,value):
        self.changed.emit(self.identity,self.key,self.layer,int(value))


class VectorField(QtWidgets.QWidget):
    """Two or three numbers side by side; a colour also has a swatch that opens the picker."""
    changed=QtCore.Signal(str,str,int,object)
    def __init__(self,identity,key,layer,spec,value,parent=None,kind=None,connected=False):
        super().__init__(parent)
        self.identity,self.key,self.layer=identity,key,layer
        self.spec,self.kind=spec,kind
        count=2 if spec['type'] in ('Vec2f','Vec2d') else 3
        self.is_color=spec['type']=='Rgb'
        # The numbers of a colour are in sRGB, as in Modo's form: what is not edited keeps its exact value.
        self.held=[float(part) for part in value[:count]] if self.is_color and isinstance(value,(list,tuple)) else []
        layout=QtWidgets.QHBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(3)
        self.swatch=None
        if self.is_color:
            self.swatch=QtWidgets.QPushButton();self.swatch.setFixedSize(28,20);self.swatch.setAutoDefault(False);self.swatch.setDefault(False)
            self.swatch.setToolTip('Choose a colour\nShift-drag: brighter or darker');self.swatch.clicked.connect(self.choose);layout.addWidget(self.swatch)
            # A Shift-drag on it (scrub_field.Brightening), while there is one.
            self.brightening=None
            self.swatch.installEventFilter(self)
        self.spins=[]
        values=list(value) if isinstance(value,(list,tuple)) else []
        low=float(str(spec['min']).rstrip('f')) if 'min' in spec else -1e12
        high=float(str(spec['max']).rstrip('f')) if 'max' in spec else 1e12
        for index in range(count):
            # A colour's parts stay between 0 and 1. 0.01 a step, 0.001 with Ctrl and 0.1 with Shift.
            spin=ScrubSpinBox();spin.setRange(max(low,0.0),min(high,1.0)) if self.is_color else spin.setRange(low,high)
            spin.setDecimals(3);spin.setSingleStep(.01);spin.COARSE=10
            spin.setButtonSymbols(QtWidgets.QAbstractSpinBox.NoButtons);spin.setKeyboardTracking(False);spin.setFrame(False)
            spin.setFocusPolicy(QtCore.Qt.StrongFocus);spin.setToolTip(('Red','Green','Blue')[index] if self.is_color else 'XYZ'[index])
            part=float(values[index]) if index<len(values) else 0.0
            spin.setValue(parameter_state.shown_colour(part) if self.is_color else part)
            spin.installEventFilter(self)
            spin.valueChanged.connect(self.publish);layout.addWidget(spin,1);self.spins.append(spin)
            tint_value(spin,value,spec,kind,key,connected)
        self.paint_swatch()
    def eventFilter(self,watched,event):
        if watched is self.swatch and self.swatch is not None:
            return self.shift_drag(event)
        # Scrolling the list of properties must not change the numbers the pointer passes over.
        if event.type()==QtCore.QEvent.Wheel and not watched.hasFocus():
            event.ignore();return True
        return False
    def shift_drag(self,event):
        """Shift held, a drag on the swatch makes the colour brighter (right or up) or darker (scrub_field.Brightening). A
        Shift click that does not drag opens the picker, as a click does."""
        kind=event.type()
        if kind==QtCore.QEvent.MouseButtonPress and event.button()==QtCore.Qt.LeftButton and event.modifiers()&QtCore.Qt.ShiftModifier:
            self.brightening=Brightening(event.globalPos(),[spin.value() for spin in self.spins])
            return True
        if self.brightening is None:
            return False
        if kind==QtCore.QEvent.MouseMove:
            parts=self.brightening.moved(event.globalPos())
            if parts is not None:
                for spin,part in zip(self.spins,parts):
                    blocker=QtCore.QSignalBlocker(spin);spin.setValue(part);del blocker
                self.publish()
            return True
        if kind==QtCore.QEvent.MouseButtonRelease and event.button()==QtCore.Qt.LeftButton:
            dragged=self.brightening.over();self.brightening=None
            if not dragged:QtCore.QTimer.singleShot(0,self.choose)
            return True
        return False
    def hideEvent(self,event):
        # Taken away mid-drag (another node chosen): the drag ends, so that nothing waits on its release.
        if getattr(self,'brightening',None) is not None:
            self.brightening.over();self.brightening=None
        super().hideEvent(event)
    def value(self):
        if not self.is_color:return [spin.value() for spin in self.spins]
        result=[]
        for index,spin in enumerate(self.spins):
            kept=self.held[index] if index<len(self.held) else None
            result.append(kept if kept is not None and abs(parameter_state.shown_colour(kept)-spin.value())<.0005 else parameter_state.kept_colour(spin.value()))
        return result
    def paint_swatch(self):
        if self.swatch is None:return
        color=QtGui.QColor.fromRgbF(*[max(0.0,min(1.0,spin.value())) for spin in self.spins])
        self.swatch.setStyleSheet(editor_style.swatch(color.name()))
    def choose(self):
        # The kit's colour popup (colour_popup), beside the swatch: the graph and its preview follow it as it is chosen,
        # one step to undo; Esc puts the colour back.
        from .colour_popup import pick
        def follow(rgb):
            for spin,part in zip(self.spins,rgb):
                blocker=QtCore.QSignalBlocker(spin);spin.setValue(part);del blocker
            self.publish()
        pick([max(0.0,min(1.0,spin.value())) for spin in self.spins],self,self.swatch,follow,self.key.replace('_',' ').capitalize())
    def publish(self,*args):
        self.paint_swatch()
        for spin in self.spins:tint_value(spin,self.value(),self.spec,self.kind,self.key)
        self.changed.emit(self.identity,self.key,self.layer,self.value())


class TextField(QtWidgets.QWidget):
    """A line of text that says what belongs in it while it is empty; a file also has a button
    that opens the file browser."""
    changed=QtCore.Signal(str,str,int,object)
    browse=QtCore.Signal(str,str)
    # A file's field right-clicked: Qt's own menu for its text, for the editor to put its actions on, and where.
    asked=QtCore.Signal(str,str,object,object)
    def __init__(self,identity,key,layer,spec,value,hint,parent=None,kind=None,connected=False):
        super().__init__(parent)
        self.identity,self.key,self.layer=identity,key,layer
        self.spec,self.kind=spec,kind
        layout=QtWidgets.QHBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(3)
        self.line=QtWidgets.QLineEdit(str(value or ''));self.line.setFrame(False);self.line.setPlaceholderText(hint)
        self.held=self.line.text()
        self.line.editingFinished.connect(self.publish);layout.addWidget(self.line,1)
        tint_value(self.line,value,spec,kind,key,connected)
        if file_parameter(spec):
            button=QtWidgets.QToolButton();button.setObjectName('browse');button.setText('...');button.setToolTip('Browse for a file')
            # The property list is rebuilt after a file is chosen; let this click finish first.
            button.clicked.connect(lambda:QtCore.QTimer.singleShot(0,lambda:self.browse.emit(self.identity,self.key)));layout.addWidget(button)
            self.line.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
            self.line.customContextMenuRequested.connect(self.ask)
    @QtCore.Slot(QtCore.QPoint)
    def ask(self,point):
        self.publish()  # (what is typed there and not entered yet)
        self.asked.emit(self.identity,self.key,self.line.createStandardContextMenu(),self.line.mapToGlobal(point))
    def publish(self):
        if self.line.text()==self.held:return
        self.held=self.line.text()
        tint_value(self.line,self.held,self.spec,self.kind,self.key)
        self.changed.emit(self.identity,self.key,self.layer,self.held)


class NameField(QtWidgets.QComboBox):
    """A choice among names found in the scene, such as the UV maps of the meshes a material is
    on, in place of typing one."""
    changed=QtCore.Signal(str,str,int,object)
    def __init__(self,identity,key,layer,spec,value,entries,parent=None,kind=None,connected=False):
        super().__init__(parent)
        self.identity,self.key,self.layer=identity,key,layer
        self.spec,self.kind=spec,kind
        for label,name in entries:self.addItem(label,name)
        value=str(value or '')
        if self.findData(value)<0:
            # A name the scene no longer has is kept, and shown for what it is.
            self.addItem(value+'  (not found)',value)
        self.setCurrentIndex(self.findData(value))
        self.setFrame(False);self.setAccessibleName(key);self.setFocusPolicy(QtCore.Qt.StrongFocus);editor_style.roomy(self)
        tint_value(self,value,spec,kind,key,connected)
        self.activated.connect(self.publish)
    def wheelEvent(self,event):
        if self.hasFocus():super().wheelEvent(event)
        else:event.ignore()
    @QtCore.Slot(int)
    def publish(self,index):
        self.changed.emit(self.identity,self.key,self.layer,str(self.itemData(index)))


from .ramps import groups as ramp_groups


class MatrixDialog(QtWidgets.QDialog):
    """A transform as a move, a turn and a size. result() gives its sixteen numbers."""
    def __init__(self,title,held,parent=None):
        super().__init__(parent)
        editor_style.window(self,title)
        body,foot=editor_style.laid(self)
        grid=QtWidgets.QGridLayout();body.addLayout(grid);self.spins=[]
        for column,name in enumerate('XYZ'):
            head=QtWidgets.QLabel(name);head.setAlignment(QtCore.Qt.AlignCenter);grid.addWidget(head,0,column+1)
        for row,(name,values,step,tip) in enumerate((('Move',held[0],.1,'Where the projection sits'),('Turn',held[1],5.0,'Degrees about each axis, X first, then Y, then Z'),
                                                     ('Size',held[2],.1,'How large the projection is along each axis'))):
            grid.addWidget(QtWidgets.QLabel(name),row+1,0);line=[]
            for column in range(3):
                spin=QtWidgets.QDoubleSpinBox();spin.setRange(-1e9,1e9);spin.setDecimals(4);spin.setSingleStep(step);spin.setKeyboardTracking(False)
                spin.setValue(float(values[column]));spin.setToolTip(tip);spin.setAccessibleName(name+' '+'XYZ'[column])
                grid.addWidget(spin,row+1,column+1);line.append(spin)
            self.spins.append(line)
        reset=QtWidgets.QPushButton('Reset');reset.setAutoDefault(False);reset.clicked.connect(self.reset)
        foot.addWidget(reset);editor_style.answers(self,foot)
    def reset(self):
        for line,rest in zip(self.spins,(0.0,0.0,1.0)):
            for spin in line:spin.setValue(rest)
    def result(self):
        from .ramps import matrix
        move,turn,size=[[spin.value() for spin in line] for line in self.spins]
        # A size of nothing leaves no transform to turn back into these numbers.
        return matrix(move,turn,[v if abs(v)>1e-9 else 1e-9 for v in size])


class MatrixField(QtWidgets.QPushButton):
    """A transform said in a line; a click opens its move, turn and size."""
    changed=QtCore.Signal(str,str,int,object)
    def __init__(self,identity,key,layer,value,parent=None,kind=None):
        super().__init__(parent)
        from .ramps import words
        self.identity,self.key,self.layer,self.value,self.kind=identity,key,layer,list(value),kind
        self.setAutoDefault(False);self.setDefault(False);self.setFlat(True);self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setAccessibleName(key);self.setText(words(value));self.setToolTip('Click to move, turn or size it.')
        self.setStyleSheet('QPushButton { text-align: left; padding: 2px 6px; margin: 2px 0px; }')
        # The property list is rebuilt once the value has changed; let this click finish first.
        self.clicked.connect(lambda:QtCore.QTimer.singleShot(0,self.open))
    def open(self):
        from .ramps import parts
        if not isValid(self):return
        dialog=MatrixDialog((self.kind+': ' if self.kind else '')+self.key.replace('_',' '),parts(self.value),self.window())
        if dialog.exec_()!=QtWidgets.QDialog.Accepted:return
        from .ramps import words
        self.value=dialog.result();self.setText(words(self.value))
        self.changed.emit(self.identity,self.key,self.layer,list(self.value))


class RampField(QtWidgets.QPushButton):
    """A ramp as a strip of its colours; a click opens the ramp editor."""
    edit=QtCore.Signal(str,str)
    def __init__(self,identity,key,positions,values,parent=None):
        super().__init__(parent)
        self.identity,self.key=identity,key
        self.setAutoDefault(False);self.setDefault(False);self.setFlat(True);self.setCursor(QtCore.Qt.PointingHandCursor)
        self.setAccessibleName(key)
        self.show_ramp(positions,values)
        # The property list is rebuilt once the ramp has changed; let this click finish first.
        self.clicked.connect(lambda:QtCore.QTimer.singleShot(0,lambda:self.edit.emit(self.identity,self.key)))
    def show_ramp(self,positions,values):
        stops=[]
        for position,value in sorted(zip(positions,values),key=lambda pair:pair[0]):
            parts=list(value)[:3] if isinstance(value,(list,tuple)) else [value]*3
            # Shown as it will look, not as it is stored: the colours are linear.
            shown=[max(0.0,min(1.0,float(v)))**(1/2.2) for v in parts]
            stops.append('stop:%.4f %s'%(max(0.0,min(1.0,float(position))),QtGui.QColor.fromRgbF(*shown).name()))
        if not stops:stops=['stop:0 #ffffff','stop:1 #000000']
        self.setStyleSheet(editor_style.swatch('qlineargradient(x1:0, y1:0, x2:1, y2:0, %s)'%', '.join(stops))+' QPushButton { margin: 2px 0px; min-height: 16px; }')
        self.setToolTip('%d stops. Click to edit the ramp.'%len(positions))


def key_of(table,row):
    """The attribute a row of the property list is for; the row shows its name in plain words."""
    item=table.item(row,0)
    return item.data(QtCore.Qt.UserRole) or item.text()


def describe(key,spec):
    """What a property is, the values it takes and what it starts at, in a few lines."""
    words=' '.join(str(spec.get('comment','')).split())
    parts=[words] if words else []
    kind=spec['type']
    if spec.get('enum'):pass
    elif 'min' in spec or 'max' in spec:
        parts.append('Range: %s to %s.'%(str(spec.get('min','any')).rstrip('f'),str(spec.get('max','any')).rstrip('f')))
    default=spec.get('default',spec.get('default_value'))
    if default not in (None,'') and not spec.get('enum') and kind!='Bool':
        shown=str(default)
        # MoonRay writes its numbers as C++ does.
        if kind in ('Float','Double') and shown.endswith('f'):shown=shown[:-1]
        parts.append('Default: %s.'%shown)
    if file_parameter(spec):parts.append('A file path; <UDIM> stands for the tile number.')
    return (key.replace('_',' ')+': ' if parts else key.replace('_',' '))+' '.join(parts)


def hint(key,spec):
    """What to type into an empty text property."""
    if file_parameter(spec):return 'Path to a file'
    name=key.casefold()
    if 'primitive_attribute' in name or 'attribute_name' in name or name.endswith('attribute'):return 'Name of a mesh attribute'
    if 'uv' in name:return 'Name of a UV map'
    if 'label' in name:return 'A name of your choice'
    words=' '.join(str(spec.get('comment','')).split())
    first=re.match(r'(.+?[.!?])(?=\s|$)',words)
    words=(first.group(1) if first else words).rstrip('.')
    return words[:60]+('...' if len(words)>60 else '') if words else 'Text'


class ParameterDelegate(QtWidgets.QStyledItemDelegate):
    def __init__(self,editor):
        super().__init__(editor.table);self.editor=editor;self.active_editor=None
        self.pending_focus=None
        self.focus_timer=QtCore.QTimer(self);self.focus_timer.setSingleShot(True)
        self.focus_timer.timeout.connect(self.commit_focus)
    def detach_editor(self,widget):
        if self.pending_focus is not None and self.pending_focus() is widget:
            self.focus_timer.stop();self.pending_focus=None
        if self.active_editor is widget:self.active_editor=None
        if isValid(widget):
            widget.removeEventFilter(self)
            for child in widget.findChildren(QtWidgets.QWidget):child.removeEventFilter(self)
    def destroyEditor(self,widget,index):
        # Drop Python callbacks/filters before Qt destroys the cell editor.
        # Never capture the dying widget in its own destroyed signal.
        self.detach_editor(widget)
        super().destroyEditor(widget,index)
    @QtCore.Slot()
    def commit_focus(self):
        reference=self.pending_focus;self.pending_focus=None
        widget=reference() if reference else None
        if widget is not None:self.commit_if_left(widget)
    def schema(self,index):
        identity=self.editor.selected();key=key_of(self.editor.table,index.row())
        return nodes.specs(self.editor.graph['nodes'][identity]['type'])[key]
    def decorate(self,cell,spec,value):
        identity=self.editor.selected()
        node=nodes.effective(self.editor.graph)['nodes'].get(identity,{})
        label=self.editor.table.item(cell.row(),0)
        key=(label.data(QtCore.Qt.UserRole) or label.text()) if label else None
        cell.setForeground(QtGui.QBrush(QtGui.QColor(parameter_state.color(value,spec,node.get('type'),key,key in node.get('inputs',{})))))
        # Use Qt's native delegate painting. Borrowed QPainter/style-option
        # wrappers must not cross a Python paint callback in the Modo host.
        decoration=None
        if file_parameter(spec):
            decoration=QtGui.QIcon(str(Path(__file__).resolve().parents[2]/'assets/folder.svg'))
        elif spec['type']=='Rgb' and isinstance(value,(list,tuple)) and len(value)==3:
            decoration=QtGui.QColor.fromRgbF(*[max(0,min(1,parameter_state.shown_colour(v))) for v in value])
        cell.setData(QtCore.Qt.DecorationRole,decoration)
    def editorEvent(self,event,model,option,index):
        if index.column()==1 and file_parameter(self.schema(index)):
            if event.type()==QtCore.QEvent.MouseButtonRelease and event.button()==QtCore.Qt.LeftButton:
                identity=self.editor.selected();key=key_of(self.editor.table,index.row())
                self.editor.choose_node_file(identity,key);return True
            if event.type()==QtCore.QEvent.MouseButtonDblClick:return True
        if event.type()==QtCore.QEvent.MouseButtonRelease and event.button()==QtCore.Qt.LeftButton and event.pos().x()<option.rect.left()+29:
            try:
                if index.column()==1 and self.schema(index)['type']=='Rgb':
                    identity=self.editor.selected();key=key_of(self.editor.table,index.row())
                    self.editor.choose_node_color(identity,key);return True
            except (ValueError,TypeError,KeyError):pass
        return super().editorEvent(event,model,option,index)
    def createEditor(self,parent,option,index):
        if index.column()!=1:return None
        spec=self.schema(index);kind=spec['type'];enum=spec.get('enum')
        if kind=='Bool' or enum:
            widget=QtWidgets.QComboBox(parent)
            for label,value in ([('Off',False),('On',True)] if kind=='Bool' else [(k,int(v)) for k,v in enum.items()]):widget.addItem(label,value)
        elif kind in ('Int','Long'):
            widget=QtWidgets.QSpinBox(parent);widget.setRange(-2147483647,2147483647)
        elif kind in ('Float','Double'):
            widget=QtWidgets.QDoubleSpinBox(parent);widget.setRange(-1e12,1e12);widget.setDecimals(6);widget.setSingleStep(.1)
        elif kind in ('Rgb','Vec2f','Vec3f','Vec2d','Vec3d'):widget=VectorEdit(2 if kind in ('Vec2f','Vec2d') else 3,kind=='Rgb',parent)
        else:widget=QtWidgets.QLineEdit(parent)
        # Apply schema bounds before the editor receives its initial value.
        spins=widget.spins if isinstance(widget,VectorEdit) else ([widget] if isinstance(widget,QtWidgets.QAbstractSpinBox) else [])
        for spin in spins:
            for key,setter in (('min',spin.setMinimum),('max',spin.setMaximum)):
                if key in spec:
                    limit=float(str(spec[key]).rstrip('f'))
                    setter(int(limit) if isinstance(spin,QtWidgets.QSpinBox) else limit)
        self.active_editor=widget
        identity=self.editor.selected();key=key_of(self.editor.table,index.row())
        widget.parameter_tint=(spec,self.editor.graph['nodes'][identity]['type'],key)
        if isinstance(widget,VectorEdit):
            for spin in widget.spins:spin.valueChanged.connect(self.refresh_tint)
        elif isinstance(widget,QtWidgets.QComboBox):widget.currentIndexChanged.connect(self.refresh_tint)
        elif isinstance(widget,QtWidgets.QAbstractSpinBox):widget.valueChanged.connect(self.refresh_tint)
        elif isinstance(widget,QtWidgets.QLineEdit):widget.textChanged.connect(self.refresh_tint)
        widget.installEventFilter(self)
        for child in widget.findChildren(QtWidgets.QWidget):child.installEventFilter(self)
        if isinstance(widget,VectorEdit):widget.color_accepted.connect(self.commit_pending)
        return widget
    def refresh_tint(self,*args):
        widget=self.active_editor
        if widget is None or not isValid(widget):return
        spec,kind,key=widget.parameter_tint
        if isinstance(widget,VectorEdit):value=[spin.value() for spin in widget.spins]
        elif isinstance(widget,QtWidgets.QComboBox):value=widget.currentData()
        elif isinstance(widget,QtWidgets.QAbstractSpinBox):value=widget.value()
        else:
            try:value=widget.text() if spec['type']=='String' else json.loads(widget.text())
            except (TypeError,ValueError):return
        tint_value(widget,value,spec,kind,key)
        if isinstance(widget,VectorEdit):
            for spin in widget.spins:tint_value(spin,value,spec,kind,key)

    def eventFilter(self,watched,event):
        widget=self.active_editor
        if widget is not None and not isValid(widget):
            self.active_editor=None;widget=None
        if widget is None or not isValid(watched):return False
        belongs=widget is not None and (watched is widget or widget.isAncestorOf(watched))
        if not belongs:return False
        if belongs:
            if event.type()==QtCore.QEvent.KeyPress:
                if event.key() in (QtCore.Qt.Key_Return,QtCore.Qt.Key_Enter):
                    self.commit_pending();event.accept();return True
                if event.key()==QtCore.Qt.Key_Escape:
                    self.detach_editor(widget)
                    self.closeEditor.emit(widget,QtWidgets.QAbstractItemDelegate.RevertModelCache)
                    event.accept();return True
            if event.type()==QtCore.QEvent.FocusOut:
                # Moving between RGB components or into the color picker is not
                # leaving this composite editor. Check once focus has settled.
                self.pending_focus=weakref.ref(widget);self.focus_timer.start(0)
                return False
            if watched is not widget:return False
        return super().eventFilter(watched,event)
    def commit_if_left(self,widget):
        if self.active_editor is not widget or not isValid(widget) or getattr(widget,'choosing_color',False):return
        focus=QtWidgets.QApplication.focusWidget()
        if focus is widget or (focus is not None and widget.isAncestorOf(focus)):return
        self.commit_pending()
    def commit_pending(self):
        widget=self.active_editor
        if widget is None:return
        self.detach_editor(widget)
        if not isValid(widget):return
        try:
            if isinstance(widget,QtWidgets.QAbstractSpinBox):widget.interpretText()
            if isinstance(widget,VectorEdit):
                for spin in widget.spins:spin.interpretText()
            self.commitData.emit(widget)
            if isValid(widget):self.closeEditor.emit(widget,QtWidgets.QAbstractItemDelegate.NoHint)
        except RuntimeError:pass  # Qt may have already destroyed a closed cell editor.
    def setEditorData(self,widget,index):
        spec=self.schema(index);raw=index.data();value=json.loads(raw) if raw else default_value(spec)
        if isinstance(widget,QtWidgets.QComboBox):widget.setCurrentIndex(max(0,widget.findData(value)))
        elif isinstance(widget,(QtWidgets.QSpinBox,QtWidgets.QDoubleSpinBox)):widget.setValue(float(value or 0) if isinstance(widget,QtWidgets.QDoubleSpinBox) else int(value or 0))
        elif isinstance(widget,VectorEdit):
            for spin,v in zip(widget.spins,value if isinstance(value,list) else [0]*len(widget.spins)):spin.setValue(v)
        else:widget.setText(str(value or '') if spec['type']=='String' else (raw or ''))
        self.refresh_tint()
    def setModelData(self,widget,model,index):
        if isinstance(widget,QtWidgets.QComboBox):value=widget.currentData()
        elif isinstance(widget,(QtWidgets.QSpinBox,QtWidgets.QDoubleSpinBox)):value=widget.value()
        elif isinstance(widget,VectorEdit):value=[spin.value() for spin in widget.spins]
        else:
            if self.schema(index)['type']=='String':value=widget.text()
            else:
                model.setData(index,widget.text());return
        model.setData(index,json.dumps(value))
