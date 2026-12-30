# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Visual node authoring with editable inputs and non-destructive override layers.

The editor is a window of its own that does not block Modo: it can sit on another monitor
while the scene is worked on. open_editor() shows it. The material in the scene is the one
copy of the graph: every edit here is written to it through an undoable command, and an edit
made elsewhere, such as in the material's properties form, is shown here.
"""
import copy
import json
import math
import os
import uuid
from PySide2 import QtCore,QtGui,QtWidgets
from . import editor_style,nodes,materialx,properties,shader_library,node_defaults,node_order,node_presets,graph_images
from .file_inputs import dropped,image_filter,left_out
from .ramps import parts as ramps_parts
from .node_widgets import (GraphView,ParameterDelegate,NumericField,RadialField,ChoiceField,ToggleField,toggled,IntegerField,VectorField,TextField,NameField,RampField,MatrixField,ramp_groups,QuickAdd,key_of,describe,hint,COLORS,HEADERS,NODE_BODY,NODE_EDGE,ACCENT,
                           TEXT,TEXT_PORT,TEXT_DIM,GRID,curve,file_parameter,tint_value)
import lx


WIDTH,HEADER,ROW=190,24,20
# Inputs shown on a node that has more; the rest are a click away.
SHOWN=6
# A node with more inputs than this, in more than one group (a material), shows them in its groups (port_rows).
GROUPED_FROM=12
# The key of the mark (QGraphicsItem.data) every wire of the canvas carries, so that edges() finds each to redraw it.
WIRE=0x57495245
# How often a value changing in the editor is written to the material, at most, in milliseconds (publish_soon).
PUBLISH_EVERY=150


def default_folds(kind):
    """The groups a kind of node starts with folded away: all but Diffuse and Specular; a kind with neither (a map, a
    light filter) has its first group open, not every group folded."""
    # The same groups Modo's form for the material starts with open (form_groups).
    from moonray_modo.form_groups import opened
    groups=list(dict.fromkeys(group for _,(group,) in grouped(kind) if group is not None))
    return set(groups)-opened(groups)


def grouped(kind):
    """A node's properties in its groups, what it works on first (node_order), in the order the groups first come among them (as
    the material forms are laid out): [(key, (group,))]. A node whose properties are all in one group has no group shown, (None,)."""
    from moonray_modo.node_order import ordered
    specs=nodes.specs(kind)
    keys=ordered(kind,specs,nodes.category(kind)=='material')
    names=[str(specs[key].get('group') or 'Parameters') for key in keys]
    order=list(dict.fromkeys(names))
    if len(order)<2:return [(key,(None,)) for key in keys]
    return [(key,(name,)) for name in order for key,group in zip(keys,names) if group==name]


def socket_category(editor,identity,key):
    kind=editor.graph['nodes'][identity]['type']
    return nodes.category(kind) if key is None else input_category(kind,key)


def input_category(kind,key):
    """What an input of a kind of node takes: a map, a normal, a displacement or a material."""
    spec=nodes.specs(kind)[key]
    if spec['type']=='SceneObject*':
        return {'INTERFACE_NORMALMAP':'normal','INTERFACE_MAP':'map','INTERFACE_DISPLACEMENT':'displacement'}.get(spec.get('interface'),'material')
    return 'map'


def around(place):
    """Places all about one, itself first and then the nearest: two squares of the grid apart, as far as 1200 each way."""
    steps=range(-30,31)
    offsets=sorted(((x*2*GRID,y*2*GRID) for x in steps for y in steps),key=lambda offset:offset[0]**2+offset[1]**2)
    return [place+QtCore.QPointF(*offset) for offset in offsets]


def rounded(width,height,radius,square_bottom=False):
    path=QtGui.QPainterPath();path.addRoundedRect(QtCore.QRectF(0,0,width,height),radius,radius)
    if square_bottom:
        lower=QtGui.QPainterPath();lower.addRect(QtCore.QRectF(0,height-radius,width,radius));path=path.united(lower)
    return path


def image_title(kind,value):
    """A node's header where it has no name of its own: its kind's title, and for an image node the name of the image it
    reads after it (image · albedo.png), so that a graph of several image nodes says which is which (the user,
    2026-12-06). A sequence's name as its first frame's file is written."""
    words=nodes.title(kind)
    from .node_previews import IMAGE_NODES
    key=IMAGE_NODES.get(kind)
    held=((value.get('parameters') or {}).get(key) or '') if key else ''
    if held:
        from pathlib import PureWindowsPath
        words+=' · '+PureWindowsPath(str(held)).name
    return words


def text(parent,words,color,x,y,width,size=-1):
    """A label cut short to fit, with the whole of it as its tooltip."""
    item=QtWidgets.QGraphicsSimpleTextItem(parent)
    font=item.font()
    if size:font.setPointSizeF(max(6.0,font.pointSizeF()+size))
    item.setFont(font);item.setBrush(QtGui.QColor(color))
    item.setText(QtGui.QFontMetrics(font).elidedText(words,QtCore.Qt.ElideRight,int(width)))
    if item.text()!=words:item.setToolTip(words)
    item.setPos(x,y)
    return item


class Socket(QtWidgets.QGraphicsEllipseItem):
    def __init__(self,editor,identity,key,parent):
        super().__init__(-5,-5,10,10,parent)
        self.is_socket=True
        self.setCursor(QtCore.Qt.CrossCursor)
        self.editor,self.identity,self.key=editor,identity,key
        self.setBrush(QtGui.QColor(COLORS[socket_category(editor,identity,key)]));self.setPen(QtGui.QPen(QtGui.QColor(NODE_EDGE),1.5))
        self.setToolTip('Drag to an input to connect, or to empty canvas to add a node that takes it' if key is None else key+': drag a wire here, or drag from here to empty canvas to add a node. Right-click to disconnect.')
    def mousePressEvent(self,event):
        self.editor.socket(self.identity,self.key)
        event.accept()


class Toggle(QtWidgets.QGraphicsSimpleTextItem):
    """The line at the foot of a node that shows or hides the rest of its inputs."""
    def __init__(self,editor,identity,words,parent):
        super().__init__(words,parent)
        self.editor,self.identity=editor,identity
        self.setBrush(QtGui.QColor(TEXT_DIM));self.setCursor(QtCore.Qt.PointingHandCursor)
    def mousePressEvent(self,event):
        event.accept()
        # The node is rebuilt, and this item with it, once the click has been dealt with.
        QtCore.QTimer.singleShot(0,lambda editor=self.editor,identity=self.identity:editor.toggle_expanded(identity))


class GroupToggle(QtWidgets.QGraphicsSimpleTextItem):
    """A group's line among a node's inputs (Diffuse, Specular, Clearcoat ...), as the Properties panel groups them:
    clicked, the group's inputs are put away, but for those connected, or brought back."""
    def __init__(self,editor,kind,group,words,parent):
        super().__init__(words,parent)
        self.editor,self.kind,self.group=editor,kind,group
        self.setBrush(QtGui.QColor(TEXT_DIM));self.setCursor(QtCore.Qt.PointingHandCursor)
        font=self.font();font.setBold(True);font.setPointSizeF(max(6.0,font.pointSizeF()-1));self.setFont(font)
        self.setToolTip('Click to show or put away the %s inputs; connected ones are always shown'%group)
    def mousePressEvent(self,event):
        event.accept()
        # The node is rebuilt, and this item with it, once the click has been dealt with.
        QtCore.QTimer.singleShot(0,lambda editor=self.editor,kind=self.kind,group=self.group:editor.fold_port_group(kind,group))


def port_rows(kind,ports,authored,folded):
    """A node's input rows in its groups: [('group', name, connected, of)] then [('port', key)] for each input of the
    group shown, all of an open group's and only the connected ones of a folded group. None for a kind whose inputs are
    in one group, which keeps its plain list."""
    order=[(key,group) for key,(group,) in grouped(kind) if key in ports]
    if not order or order[0][1] is None:return None
    rows=[]
    for name in dict.fromkeys(group for _,group in order):
        members=[key for key,group in order if group==name]
        connected=[key for key in members if key in authored]
        rows.append(('group',name,len(connected),len(members)))
        rows.extend(('port',key) for key in (connected if name in folded else members))
    return rows


# How long the list of properties is filled for before the window is let answer, in seconds.
FILL_SLICE=.008
# A node soloed in the preview (solo.py), apart from the selection's amber.
SOLO_COLOR='#2ec4b6'
# View > Show Support For's marks: not drawn by the chosen engine (orange, with a restricted sign: it was red with a
# cross, which read as an error; the user, 2026-12-07), or drawn by MoonRay in its place.
SUPPORT_COLORS={'not shown':'#f28c28','falls back':'#f2cc8f'}


def restricted_sign(parent,x,y,size,colour):
    """A restricted sign (a ring crossed by a slash, top left to bottom right) drawn at x, y (its top left), size across,
    as items of parent: drawn, not a font's glyph, so it looks the same wherever the editor runs."""
    pen=QtGui.QPen(QtGui.QColor(colour),max(1.2,size*.14));pen.setCapStyle(QtCore.Qt.RoundCap)
    ring=QtWidgets.QGraphicsEllipseItem(x,y,size,size,parent);ring.setPen(pen);ring.setBrush(QtCore.Qt.NoBrush)
    inset=size*.15
    slash=QtWidgets.QGraphicsLineItem(x+inset,y+inset,x+size-inset,y+size-inset,parent);slash.setPen(pen)
    return ring,slash


class Node(QtWidgets.QGraphicsRectItem):
    """A node, made of Qt's own shapes. The item itself paints nothing, so that Qt does not
    draw its dashed selection box; the outline changes colour instead."""
    def __init__(self,editor,identity,value):
        kind=value['type'];category=nodes.category(kind)
        ports=[key for key in nodes.specs(kind) if nodes.connectable(kind,key)]
        authored=list(value.get('inputs',{}))
        ports=authored+[key for key in ports if key not in authored]
        expanded=identity in editor.expanded or editor.show_all.isChecked()
        # A material's long list of inputs in its groups, each folded away but for its connected inputs (port_rows); a
        # node shown whole (Show All Inputs, or its own) has every group open.
        folds=set() if expanded else editor.port_folds(kind)
        rows=port_rows(kind,ports,authored,folds) if len(ports)>GROUPED_FROM else None
        if rows is not None:
            shown=[row[1] for row in rows if row[0]=='port'];self.hidden_ports=0;foot=False
        else:
            shown=ports if expanded else ports[:max(SHOWN,len(authored))]
            self.hidden_ports=len(ports)-len(shown)
            foot=bool(self.hidden_ports) or (identity in editor.expanded and len(ports)>SHOWN)
            rows=[('port',key) for key in shown]
        height=HEADER+len(rows)*ROW+(ROW if foot else 0)+8
        # A texture node shows what it makes beneath its inputs (node_previews).
        previews=getattr(editor,'previews',None)
        self.previewed=previews is not None and previews.wanted(identity)
        self.preview_top=height
        if self.previewed:
            from .node_previews import SIZE
            height+=SIZE+8
        super().__init__(0,0,WIDTH,height)
        self.editor,self.identity=editor,identity
        self.setFlags(self.ItemIsMovable|self.ItemIsSelectable|self.ItemSendsGeometryChanges|self.ItemHasNoContents)
        self.body=QtWidgets.QGraphicsPathItem(rounded(WIDTH,height,6),self)
        self.body.setBrush(QtGui.QColor(NODE_BODY));self.body.setPen(QtGui.QPen(QtGui.QColor(NODE_EDGE),1))
        header=QtWidgets.QGraphicsPathItem(rounded(WIDTH,HEADER,6,square_bottom=True),self)
        header.setBrush(QtGui.QColor(HEADERS[category]));header.setPen(QtGui.QPen(QtCore.Qt.NoPen))
        role='OUTPUT' if identity==editor.graph['root'] else 'DISPLACEMENT' if identity==editor.graph.get('displacement') else ''
        # A ramp left in MoonRay's default space slides over the surface as the camera moves; say so on the node.
        if follows_camera(value):role='FOLLOWS CAMERA'
        # Soloed in the preview (solo.py): marked in a colour of its own, its outline and a SOLO badge.
        from . import solo
        item=getattr(editor,'item',None)
        self.soloed=item is not None and solo.is_node(item.id,identity)
        if self.soloed:
            role='SOLO'
            self.body.setPen(QtGui.QPen(QtGui.QColor(SOLO_COLOR),2.5))
        badge=None
        if role:
            badge=text(self,role,SOLO_COLOR if self.soloed else TEXT,0,6,90,size=-2);badge.setPos(WIDTH-badge.boundingRect().width()-12,6);badge.setOpacity(1 if self.soloed else .8)
        title=text(self,value.get('label') or image_title(kind,value),TEXT,10,4,WIDTH-24-(badge.boundingRect().width()+8 if badge else 0))
        self.title_item,self.title_width,self.kind=title,WIDTH-24-(badge.boundingRect().width()+8 if badge else 0),kind
        if not title.toolTip():title.setToolTip(kind)
        # What the engine chosen under View > Show Support For does with this node (moonshine_support): a mark on its
        # corner where it does not draw it, or hands the frame to MoonRay.
        from . import moonshine_support
        engine=getattr(editor,'support_engine','')
        self.support=moonshine_support.node(kind,engine) if engine else ('','')
        if self.support[0]:
            mark=QtWidgets.QGraphicsEllipseItem(-7,-7,14,14,self);mark.setPos(0,0)
            mark.setBrush(QtGui.QColor(SUPPORT_COLORS[self.support[0]]));mark.setPen(QtGui.QPen(QtGui.QColor(NODE_EDGE),1))
            mark.setToolTip(moonshine_support.words(self.support[0],self.support[1],engine,'node'))
            if self.support[0]=='not shown':
                for item in restricted_sign(mark,-4.5,-4.5,9,'#000000'):item.setToolTip(mark.toolTip())
            else:
                sign=text(mark,'↺','#000000',-5,-9,12,size=-2);sign.setToolTip(mark.toolTip())
        self.sockets={None:Socket(editor,identity,None,self)};self.sockets[None].setPos(WIDTH,HEADER/2)
        for index,row in enumerate(rows):
            y=HEADER+4+index*ROW
            if row[0]=='group':
                _,name,connected,of=row
                opened=name not in folds
                words='%s %s'%('▾' if opened else '▸',name)+(' (%d/%d)'%(connected,of) if connected else ' (%d)'%of)
                GroupToggle(editor,kind,name,words,self).setPos(8,y+3)
                continue
            key=row[1]
            state,reason=moonshine_support.port(kind,key,engine) if engine and not self.support[0] else ('','')
            label=text(self,nodes.setting_label(kind,key)+(' ↺' if state=='falls back' else ''),
                       SUPPORT_COLORS[state] if state else TEXT if key in authored else TEXT_PORT,12,y+2,WIDTH-22-(14 if state=='not shown' else 0),size=-1)
            label.setToolTip(key+('\n'+moonshine_support.words(state,reason,engine,'input') if state else ''))
            if state=='not shown':
                # The restricted sign just after the input's name.
                box=label.boundingRect();across=min(10.0,box.height()*.6)
                for item in restricted_sign(self,12+box.width()+3,y+2+(box.height()-across)/2,across,SUPPORT_COLORS[state]):
                    item.setToolTip(label.toolTip())
            socket=Socket(editor,identity,key,self);socket.setPos(0,y+ROW/2);self.sockets[key]=socket
        if foot:
            words=('+ %d more inputs'%self.hidden_ports) if self.hidden_ports else '- fewer inputs'
            toggle=Toggle(editor,identity,words,self);font=toggle.font();font.setPointSizeF(max(6.0,font.pointSizeF()-1));toggle.setFont(font)
            toggle.setPos(12,HEADER+6+len(rows)*ROW)
        self.preview=None
        if self.previewed:self.show_preview(None,waiting=True)
        self.setPos(*value.get('position',[0,0]))
    def show_preview(self,path,waiting=False,missing=None):
        """The node's picture, or words for why there is none yet. missing: words for an image that is not there (a
        UDIM set with no tile found), drawn on MoonRay's missing-image colour."""
        from .node_previews import SIZE,MISSING_COLOUR
        if self.preview is not None and self.preview.scene():self.preview.scene().removeItem(self.preview)
        left=(WIDTH-SIZE)/2
        # A UDIM set says so, with its tiles, under the pointer (its picture is its first tile, marked as a set).
        try:
            from .graph_images import udim_words
            from .node_previews import image_file
            said=udim_words(image_file(self.editor.graph,self.identity))
        except Exception:said=None
        if missing:
            self.preview=QtWidgets.QGraphicsRectItem(0,0,SIZE,SIZE,self);self.preview.setPos(left,self.preview_top)
            self.preview.setBrush(QtGui.QColor(MISSING_COLOUR));self.preview.setPen(QtGui.QPen(QtCore.Qt.NoPen))
            # In two lines, to be read whole in the square.
            half=missing.split(' ');half=[' '.join(half[:len(half)//2]),' '.join(half[len(half)//2:])]
            for index,line in enumerate(half):text(self.preview,line,'#000000',4,int(SIZE/2-16+index*16),SIZE-8,size=-1)
            self.preview.setToolTip(missing+(' ('+said+')' if said else ''))
            return
        if path:
            pixmap=QtGui.QPixmap(path)
            if not pixmap.isNull():
                self.preview=QtWidgets.QGraphicsPixmapItem(pixmap.scaled(SIZE,SIZE,QtCore.Qt.IgnoreAspectRatio,QtCore.Qt.SmoothTransformation),self)
                self.preview.setPos(left,self.preview_top)
                tip='A UDIM set: %s. Shown is its first tile.'%said if said else 'What this node makes, over one unit of UV'
                if self.image_key():tip+='\nDouble-click to choose its picture.'
                self.preview.setToolTip(tip)
                return
        self.preview=text(self,'Rendering...' if waiting else 'No preview',TEXT_DIM,int(left)+8,int(self.preview_top+SIZE/2-8),SIZE-8,size=-1)
    def image_key(self):
        """The parameter holding an image node's file (node_previews.IMAGE_NODES); None for any other node."""
        from .node_previews import IMAGE_NODES
        node=self.editor.graph.get('nodes',{}).get(self.identity) or {}
        return IMAGE_NODES.get(node.get('type'))
    def on_preview(self,point):
        """Whether a point (the node's coordinates) is in its preview square, whatever is drawn there."""
        if not self.previewed:return False
        from .node_previews import SIZE
        return QtCore.QRectF((WIDTH-SIZE)/2,self.preview_top,SIZE,SIZE).contains(point)
    def mouseDoubleClickEvent(self,event):
        # An image node's preview double-clicked: its picture chosen, as its file field's Browse does (the user,
        # 2026-12-03: "double-clicking on an image preview in a node opens the file explorer to select a picture").
        key=self.image_key()
        if key and event.button()==QtCore.Qt.LeftButton and self.on_preview(event.pos()):
            event.accept()
            # After the click is done with: choosing rebuilds the canvas, this node with it.
            editor,identity=self.editor,self.identity
            QtCore.QTimer.singleShot(0,lambda:editor.choose_node_file(identity,key))
            return
        super().mouseDoubleClickEvent(event)
    def input_at(self,point):
        """The input whose row a point is in (the node's coordinates), its socket over the node's edge included; None for none."""
        return next((key for key,socket in self.sockets.items() if key is not None and abs(point.y()-socket.pos().y())<=ROW/2),None)
    def drop_outline(self,key=None):
        """What an image held over the canvas would go to, outlined in the selection's amber: the node, or the row of an input."""
        path=rounded(WIDTH,self.rect().height(),6)
        if key is not None:path=QtGui.QPainterPath();path.addRoundedRect(QtCore.QRectF(-7,self.sockets[key].pos().y()-ROW/2,WIDTH+7,ROW),4,4)
        mark=QtWidgets.QGraphicsPathItem(path,self);fill=QtGui.QColor(ACCENT);fill.setAlpha(48)
        mark.setPen(QtGui.QPen(QtGui.QColor(ACCENT),2));mark.setBrush(fill)
        return mark
    def retitle(self,value):
        """The header again from the node's values (image_title): an image node's file chosen anew shows in it."""
        words=value.get('label') or image_title(self.kind,value)
        font=self.title_item.font()
        self.title_item.setText(QtGui.QFontMetrics(font).elidedText(words,QtCore.Qt.ElideRight,int(self.title_width)))
        self.title_item.setToolTip(words if self.title_item.text()!=words else self.kind)

    def itemChange(self,change,value):
        # Not while the canvas is made again (rebuild places every node): the properties' filling (busy) does not
        # stop a node's wires following it, or a wire stayed where the node was until the graph was rebuilt.
        if change==self.ItemPositionHasChanged and hasattr(self,'identity') and not getattr(self.editor,'rebuilding',False):
            # Said in the diagnostics where it fails (Qt keeps quiet about a fault in here, and the wires stayed put).
            try:
                self.editor.graph['nodes'][self.identity]['position']=[self.pos().x(),self.pos().y()]
                self.editor.edges()
            except Exception as exc:
                from .preview_diagnostics import record
                record('Graph editor node %s moved, wires not redrawn: %r (in graph: %s, rebuilding: %s, busy: %s)'%(
                    self.identity,exc,self.identity in self.editor.graph.get('nodes',{}),getattr(self.editor,'rebuilding',None),
                    getattr(self.editor,'busy',None)))
        elif change==self.ItemSelectedHasChanged and hasattr(self,'body'):
            self.body.setPen(QtGui.QPen(QtGui.QColor(ACCENT),2) if value else QtGui.QPen(QtGui.QColor(SOLO_COLOR),2.5) if getattr(self,'soloed',False) else QtGui.QPen(QtGui.QColor(NODE_EDGE),1))
            self.setZValue(1 if value else 0)
        return super().itemChange(change,value)


def owner_name(item):
    """What a material belongs to: the object its mask is for, or else the mask itself."""
    mask=item.parent
    if mask is None or mask.type!='mask':return 'All objects'
    try:
        # A mask can be tied to an item rather than to a material tag.
        linked=mask.itemGraph('shadeLoc').forward()
        if linked:return ', '.join(entry.name for entry in linked)
    except Exception:pass
    # A mask made by Assign MoonShine Material is named for its mesh.
    name=mask.name
    return name[len('MoonShine - '):] if name.startswith('MoonShine - ') else name


def material_meshes(item):
    """The meshes a material is on: the item its mask is tied to, or those that use the mask's
    material tag. With nothing to go on, every mesh in the scene."""
    import modo
    scene=modo.Scene();mask=item.parent
    everything=list(scene.items('mesh'))
    if mask is None or mask.type!='mask':return everything
    try:
        linked=[entry for entry in mask.itemGraph('shadeLoc').forward() if entry.type=='mesh']
        if linked:return linked
    except Exception:pass
    try:tag=mask.channel('ptag').get()
    except Exception:tag=''
    if not tag:return everything
    found=[]
    for mesh in everything:
        try:
            inner=mesh.geometry.internalMesh
            if tag in [inner.PTagByIndex(lx.symbol.i_PTAG_MATR,index) for index in range(inner.PTagCount(lx.symbol.i_PTAG_MATR))]:found.append(mesh)
        except Exception:pass
    return found or everything


def uv_choices(item):
    """The UV maps to choose from for a material, as (label, name): those of the meshes it is on."""
    names=[]
    try:
        for mesh in material_meshes(item):
            for uv in mesh.geometry.vmaps.uvMaps:
                if uv.name not in names:names.append(uv.name)
    except Exception:pass
    return [('First UV map','')]+[(name,name) for name in sorted(names,key=str.casefold)]


def graph_materials():
    """The scene's materials that have a MoonShine graph, as (label, item), in name order."""
    import modo
    from . import material_override
    found=[]
    try:
        scene=modo.Scene()
        candidates=[item for item in scene.items('advancedMaterial',superType=True) if item.type!='material.moonrayMaterialX']
    except Exception:return found
    for item in candidates:
        try:
            if item.type=='advancedMaterial' and not material_override.enabled(properties.read(item)):continue
            found.append((owner_name(item)+'  /  '+item.name,item))
        except Exception:pass
    return sorted(found,key=lambda entry:entry[0].casefold())


def follows_camera(node):
    """A ramp or gradient laid out in the camera's space, which MoonRay calls render space and uses by default."""
    return node['type'] in ('RampMap','GradientMap') and int(node.get('parameters',{}).get('space',0)) in (0,1)


# The open editors, by the material they edit, so that asking for one again brings it forward.
_open={}
# Whether Modo's quitting closes the open editors (_close_on_quit), asked once.
_quit_hooked=[False]


def _close_on_quit():
    """Modo quitting closes every open graph editor first, as its Close button does: its node previews, its MoonRay
    Widget's session and its scene watcher stopped while Qt still stands. Left open, Modo crashed on the way out
    (0xC0000005, tools/probe_quit_graph_editor.py); closed first, it quit cleanly. Reference cycles are collected on
    Modo's main thread from the first graph editor on (main_thread_gc)."""
    from . import main_thread_gc;main_thread_gc.install()
    if _quit_hooked[0]:return
    application=QtCore.QCoreApplication.instance()
    if application is None:return
    def closing():
        from shiboken2 import isValid
        for editor in list(_open.values()):
            try:
                if isValid(editor):editor.done(0)
            except Exception:
                pass
        _open.clear()
    application.aboutToQuit.connect(closing)
    _quit_hooked[0]=True


class OpenFailed(RuntimeError):
    """The graph editor could not be made; already said to the user (open_failed)."""


def open_failed(item,exc,parent=None):
    """Say why a graph editor could not open: in a message box, in Modo's Event Log and in the diagnostics, with the
    traceback. It failed in silence before: Open Graph Editor did nothing, and another material chosen in the editor's
    list closed the window (a tester's, on a material with UDIM images)."""
    import traceback
    try:name=item.name
    except Exception:name=str(getattr(item,'id',item))
    said='The MoonShine graph editor could not open for %s: %s'%(name,exc or type(exc).__name__)
    trace=''.join(traceback.format_exception(type(exc),exc,exc.__traceback__))
    try:
        from .preview_diagnostics import record
        record(said+'\n'+trace)
    except Exception:pass
    try:
        for line in [said]+trace.rstrip().splitlines():lx.out('MoonRay: '+line)
    except Exception:pass
    try:
        box=editor_style.box('Warning','MoonShine Graph',said,QtWidgets.QMessageBox.Ok,parent or _modo_window())
        box.setInformativeText('The details are in the Event Log.');box.setDetailedText(trace);box.exec_()
    except Exception:pass
    return said


def _modo_window():
    """The window a graph editor belongs to: Modo's own, from the active window, never another graph editor, a popup
    or a window on its way out (it would take the editor with it as its child). Where none is active (Modo in the
    background), None: the editor is a window of its own, as before 0.5.6.3's follow-ups.

    Modo's other windows are never looked for (QApplication.topLevelWidgets): that wraps each of them, and Modo crashed
    on quitting once a graph editor had opened with Modo in the background (quit_release; probe_gui_quit_after_editor.py,
    exit 0xC0000005 with the scan, a clean exit without)."""
    window=QtWidgets.QApplication.activeWindow()
    while isinstance(window,Editor):window=window.parentWidget()
    if window is None:return None
    if not window.isVisible() or (window.windowFlags() & QtCore.Qt.Popup)==QtCore.Qt.Popup or window.testAttribute(QtCore.Qt.WA_DeleteOnClose):
        return None
    return window


def bring_forward(editor):
    """An editor shown in front: out of the taskbar if it was minimised, raised and made the active window. Asked again
    once Modo is done with the click that opened it, which can take the activation back to its own window, leaving the
    editor behind it as if nothing had opened."""
    from shiboken2 import isValid
    def forward():
        if not isValid(editor) or not editor.isVisible():return
        if editor.isMinimized():editor.setWindowState(editor.windowState()&~QtCore.Qt.WindowMinimized|QtCore.Qt.WindowActive)
        editor.raise_();editor.activateWindow()
    forward();QtCore.QTimer.singleShot(0,forward)


def open_editor(item,materialx_override=False):
    """Show the graph editor for a material without blocking Modo. Where it cannot be made, the reason is shown
    (open_failed) and OpenFailed raised."""
    from shiboken2 import isValid
    key=(item.id,bool(materialx_override))
    editor=_open.get(key)
    if editor is not None and isValid(editor) and editor.isVisible() and not getattr(editor,'scene_gone',False):
        bring_forward(editor);return editor
    _open.pop(key,None)
    try:editor=Editor(item,materialx_override)
    except Exception as exc:
        raise OpenFailed(open_failed(item,exc)) from exc
    _open[key]=editor
    editor.finished.connect(lambda *_,key=key,editor=editor:_open.pop(key,None) if _open.get(key) is editor else None)
    _close_on_quit()
    editor.show();bring_forward(editor)
    return editor


class _NoWidget:
    """In place of the MoonRay Widget where the docked editor has none: told of each change, it does nothing."""
    def graph_changed(self,graph):pass
    def shutdown(self):pass


class Editor(QtWidgets.QDialog):
    def __init__(self,item,materialx_override=False,host=None):
        # A window in its own right, above Modo's but not blocking it: Modo's, never another editor. Another material
        # chosen in the editor's list opens its editor while that one is the active window, and then closes it, which
        # deleted the new editor with it as its child: the window went the moment it came.
        # host, the docked editor (graph_dock.GraphDock), holds it in a Modo viewport instead, as a widget.
        self.host=host
        if host is not None:
            super().__init__(host)
            self.setWindowFlags(QtCore.Qt.Widget)
            self.setModal(False)
            self.setMinimumSize(320,240)
        else:
            super().__init__(_modo_window())
            self.setWindowFlags(QtCore.Qt.Window|QtCore.Qt.WindowTitleHint|QtCore.Qt.WindowSystemMenuHint|QtCore.Qt.WindowMinMaxButtonsHint|QtCore.Qt.WindowCloseButtonHint)
            self.setModal(False);self.setAttribute(QtCore.Qt.WA_DeleteOnClose)
            self.setMinimumSize(900,560)
        # Made in build. Where that fails part way, what it had hooked up (its watchers, its MoonRay Widget's session, its
        # previews) is let go as a closing editor's is, and the window is not left standing unseen.
        try:self.build(item,materialx_override)
        except Exception:
            try:self.done(0)
            except Exception:pass
            self.deleteLater()
            raise
    def build(self,item,materialx_override):
        from .preview_diagnostics import record
        record('Graph editor opened')
        self.numeric_fields=[]
        self.item=item;self.materialx_override=materialx_override;self.graph_key="materialx_graph" if materialx_override else "node_graph";settings=properties.read(item)
        self.graph=copy.deepcopy(settings.get(self.graph_key) or nodes.from_material(item))
        self.pending=None;self.items={};self.links=[];self.busy=self.rebuilding=False
        # writing: this window is the one changing the material. live: edits are written as made.
        self.writing=False;self.live=False
        self.undo_states=[];self.redo_states=[];self.selected_input=None;self.add_at=None
        # The nodes showing all of their inputs. A matter of the view, not of the graph.
        self.expanded=set()
        self.title_prefix='MaterialX Override - ' if materialx_override else 'MoonShine Graph - '
        self.refresh_title();self.resize(1280,800)
        # Renamed in the Shader Tree while the editor is open: the title follows within a second.
        self.title_timer=QtCore.QTimer(self);self.title_timer.setInterval(1000);self.title_timer.timeout.connect(self.refresh_title);self.title_timer.start()
        editor_style.dress(self)
        layout=QtWidgets.QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
        bar,toolbar=editor_style.part('bar');layout.addWidget(bar)
        self.kinds=QtWidgets.QComboBox(self);self.kinds.addItems(nodes.kinds());self.kinds.hide()
        self.menus=[]
        def menu_button(title,actions):
            button=QtWidgets.QToolButton();button.setObjectName('menu');button.setText(title);button.setPopupMode(QtWidgets.QToolButton.InstantPopup)
            menu=QtWidgets.QMenu(button);self.menus.append(menu)
            for label,callback in actions:
                if label is None:menu.addSeparator()
                else:menu.addAction(label,callback)
            button.setMenu(menu);toolbar.addWidget(button);return menu
        def checkable(menu,label,checked):
            # Made first and then added: an action a menu makes for a label cannot be used later in Modo's Qt.
            action=QtWidgets.QAction(label,self);action.setCheckable(True);action.setChecked(checked);menu.addAction(action)
            return action
        graph_menu=menu_button('Graph', [('Import MaterialX...',self.import_file),('Export Definitions...',self.export_file),('Inspect MaterialX Support...',self.inspect_materialx),
                    (None,None),('Check Asset Files...',self.check_assets),('Fix Ramps That Follow the Camera',self.fix_camera_ramps),
                    (None,None),('Add Override Layer...',self.add_override),('Toggle Override Layer',self.toggle_override),(None,None)])
        # Another material's whole network removed (remove_material_network): offered only while the scene has more than
        # one, and never this window's own.
        remove_network=QtWidgets.QAction('Remove Network...',self);remove_network.triggered.connect(lambda *_:self.remove_material_network())
        remove_network.setToolTip('Remove another material\'s node network. Not this one, and only while the scene has more than one.')
        graph_menu.addAction(remove_network);graph_menu.setToolTipsVisible(True)
        graph_menu.aboutToShow.connect(lambda:remove_network.setEnabled(len(graph_materials())>1))
        menu_button('Node', [('Add Node...\tTab',lambda:self.quick_add()),('Duplicate\tCtrl+D',self.duplicate),('Delete\tDel',self.remove),
                    (None,None),('Set as Material Output',self.output),('Set / Clear Displacement Output',self.displacement_output),
                    (None,None),('Connect Input...',self.connect_selected),('Disconnect Input...',self.disconnect),
                    ('Browse Image...',self.browse_image),('Texture Set...',self.texture_set),('Reset Selected Input',self.reset_input)])
        menu_button('Presets',[('Save Selected Nodes...',lambda:self.save_preset(False)),('Save Whole Network...',lambda:self.save_preset(True)),
                    (None,None),('Load Preset...',self.load_preset),('Delete Preset...',self.delete_preset)])
        view_menu=menu_button('View',[('Frame Selected\tF',self.frame),('Frame All\tA',lambda:self.frame(everything=True)),('Arrange Nodes',self.arrange_nodes),(None,None)])
        self.snap=checkable(view_menu,'Snap to Grid',True)
        self.auto_connect=checkable(view_menu,'Connect New Nodes to the Selected Input',True)
        self.show_all=checkable(view_menu,'Show All Inputs on Every Node',False)
        self.show_library=checkable(view_menu,'Node Library',True)
        self.show_previews=checkable(view_menu,'Previews on Texture Nodes',True)
        self.show_all.toggled.connect(self.rebuild)
        self.show_previews.toggled.connect(self.rebuild)
        # View > Show Support For: what the chosen engine does not draw, marked on the nodes and their inputs
        # (moonshine_support, from the wiring audit). It never changes the graph.
        from .moonshine_support import ENGINES as SUPPORT_ENGINES
        support_menu=view_menu.addMenu('Show Support For');support_menu.setToolTipsVisible(True)
        support_menu.setToolTip('Mark the nodes and inputs an engine does not draw. The graph is the same for every engine.')
        self.support_group=QtWidgets.QActionGroup(self);self.support_group.setExclusive(True)
        stored=str(QtCore.QSettings('MoonRayForModo','GraphEditor').value('support_engine','moonlightipr') or '')
        self.support_engine=stored if stored in dict(SUPPORT_ENGINES) else ''
        for code,label in [('','Nothing')]+list(SUPPORT_ENGINES):
            action=QtWidgets.QAction(label,self);action.setCheckable(True);action.setChecked(code==self.support_engine);action.setData(code)
            self.support_group.addAction(action);support_menu.addAction(action)
        self.support_group.triggered.connect(self.choose_support)
        from .node_previews import Previews
        self.previews=Previews(self)
        # The MoonRay kept loaded for the previews goes with the editor.
        self.finished.connect(lambda *_:self.previews.close())
        # Every material with a graph, named with the object it belongs to; choosing one moves
        # the editor to it.
        self.material_picker=editor_style.roomy(QtWidgets.QComboBox());self.material_picker.setMinimumWidth(260)
        self.material_picker.setSizeAdjustPolicy(QtWidgets.QComboBox.AdjustToContents)
        self.material_picker.setToolTip('The material being edited. Choose another to switch to it.')
        self.material_picker.activated.connect(self.switch_material)
        line=editor_style.rule();line.setVisible(not materialx_override)
        toolbar.addWidget(line);toolbar.addWidget(self.material_picker);self.material_picker.setVisible(not materialx_override)
        self.fill_materials()
        toolbar.addWidget(editor_style.rule())
        for label,tip,callback in [('Undo','Ctrl+Z',self.undo),('Redo','Ctrl+Y',self.redo)]:
            button=QtWidgets.QToolButton();button.setText(label);button.setToolTip(tip);button.setAutoRaise(True);button.clicked.connect(callback);toolbar.addWidget(button)
        toolbar.addStretch(1)
        self.output_label=QtWidgets.QLabel();self.output_label.setEnabled(False);self.output_label.setToolTip('The material that is rendered.');toolbar.addWidget(self.output_label)
        splitter=QtWidgets.QSplitter();splitter.setHandleWidth(1);layout.addWidget(splitter,1)
        self.build_node_browser(splitter)
        self.show_library.toggled.connect(self.library.setVisible)
        self.canvas=QtWidgets.QGraphicsScene(self);self.view=GraphView(self,self.canvas);splitter.addWidget(self.view)
        inspector=QtWidgets.QSplitter(QtCore.Qt.Vertical);inspector.setHandleWidth(1);splitter.addWidget(inspector)
        pane=QtWidgets.QWidget();right=QtWidgets.QVBoxLayout(pane);right.setContentsMargins(10,8,10,8);right.setSpacing(6);inspector.addWidget(pane)
        splitter.setSizes([210,710,360]);splitter.setStretchFactor(1,1)
        self.property_title=QtWidgets.QLabel('Properties');self.property_title.setObjectName('title');right.addWidget(self.property_title)
        self.property_search=QtWidgets.QLineEdit();self.property_search.setClearButtonEnabled(True);self.property_search.setPlaceholderText('Filter properties');right.addWidget(self.property_search);self.property_search.textChanged.connect(self.filter_properties)
        self.layers=editor_style.roomy(QtWidgets.QComboBox());self.layers.setToolTip('The override layer that edits go to');right.addWidget(self.layers)
        self.table=QtWidgets.QTableWidget(0,2);self.table.horizontalHeader().hide();self.table.horizontalHeader().setStretchLastSection(True);self.table.verticalHeader().hide();self.table.setShowGrid(False);right.addWidget(self.table,1)
        self.table.setColumnWidth(0,132 if self.host is None else 112);self.table.horizontalHeader().setMinimumSectionSize(40);self.table.verticalHeader().setDefaultSectionSize(30)
        # With nothing selected there is only the title, not an empty table.
        self.property_hint=QtWidgets.QLabel('Select a node to edit its inputs.');self.property_hint.setEnabled(False);self.property_hint.setAlignment(QtCore.Qt.AlignTop);right.addWidget(self.property_hint,1)
        self.table.setItemDelegateForColumn(1,ParameterDelegate(self))
        self.table.setContextMenuPolicy(QtCore.Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.property_menu)
        self.property_help=QtWidgets.QLabel('');self.property_help.setObjectName('help');self.property_help.setWordWrap(True);self.property_help.setEnabled(False)
        self.property_help.setAlignment(QtCore.Qt.AlignTop);self.property_help.setMinimumHeight(self.fontMetrics().lineSpacing()*3+7);right.addWidget(self.property_help)
        self.table.setMouseTracking(True);self.table.cellEntered.connect(self.describe_row);self.table.currentCellChanged.connect(lambda row,*_:self.describe_row(row))
        self.table.cellClicked.connect(self.fold_group)
        if self.host is not None:
            # Docked: lean, for the whole graph to be read in a viewport (graph_dock). The node library shown, at a width
            # to read it (the user, 2026-12-03: it was hidden and had to be dragged out; View > Node Library hides it,
            # kept so for the next dock), no MoonRay Widget (the preview window shows the
            # material), no footer: the graph alone. The material's settings are in Modo's own form outside it; the
            # selected node's inputs (a noise's or an ocean's own settings) in Properties (named Node Inputs until 2026-11-30), a narrow list toggled from
            # the toolbar or View > Properties, hidden until asked for and kept so for the next dock.
            self.material_preview=_NoWidget()
            settings=QtCore.QSettings('MoonRayForModo','GraphEditor')
            library_on=settings.value('dock_node_library',True) in (True,'true','1',1)
            self.show_library.setChecked(library_on);self.library.setVisible(library_on)
            self.property_search.hide();self.property_help.hide()
            stored=QtCore.QSettings('MoonRayForModo','GraphEditor').value('dock_node_inputs',False)
            shown=stored in (True,'true','1',1)
            self.show_inputs=checkable(view_menu,'Properties',shown)
            button=QtWidgets.QToolButton();button.setText('Properties');button.setCheckable(True);button.setChecked(shown);button.setAutoRaise(True)
            button.setToolTip('Show the selected node\'s properties beside the graph: a noise\'s or an ocean\'s own settings. The material\'s settings are in its Modo form.')
            toolbar.insertWidget(toolbar.count()-2,button)

            def inputs_shown(on,button=button,inspector=inspector,splitter=splitter):
                for control in (button,self.show_inputs):
                    if control.isChecked()!=on:
                        blocker=QtCore.QSignalBlocker(control);control.setChecked(on);del blocker
                inspector.setVisible(on)
                splitter.setSizes([splitter.sizes()[0],1000,304 if on else 0])
                QtCore.QSettings('MoonRayForModo','GraphEditor').setValue('dock_node_inputs',bool(on))
            button.toggled.connect(inputs_shown);self.show_inputs.toggled.connect(inputs_shown)
            inspector.setVisible(shown);splitter.setSizes([180 if library_on else 0,1000,304 if shown else 0])

            def library_shown(on,splitter=splitter):
                # Shown at a width to read, not left at none for the user to drag out.
                sizes=splitter.sizes()
                if on and sizes[0]<120:
                    splitter.setSizes([180,max(400,sizes[1]-180),sizes[2]])
                QtCore.QSettings('MoonRayForModo','GraphEditor').setValue('dock_node_library',bool(on))
            self.show_library.toggled.connect(library_shown)
        else:
            from .material_preview import Panel
            self.material_preview=Panel(self.item,self.preview_draft,self,embedded=True);inspector.addWidget(self.material_preview);inspector.setSizes([420,340])
        self.finished.connect(lambda *_:self.material_preview.shutdown())
        from . import property_notifications
        property_notifications.watchers.append(self.scene_changed)
        self.finished.connect(lambda *_:self.stop_watching())
        # The material's scene closed: let go of it (scene_closed). Its item still answers as if it were there, and its
        # id may be another scene's material's; a value written to it crashed Modo.
        from . import solo
        solo.LISTENERS.append(self.solo_changed)
        self.finished.connect(lambda *_:solo.LISTENERS.remove(self.solo_changed) if self.solo_changed in solo.LISTENERS else None)
        from . import scene_watch
        self.scene_key=scene_watch.key_of_item(self.item);self.scene_gone=False
        scene_watch.watch(self.scene_closed)
        self.finished.connect(lambda *_:scene_watch.unwatch(self.scene_closed))
        # The material deleted (or its group): let go of it the same way (item_removed).
        self.item_ident=self.item.id
        scene_watch.watch_items(self.item_removed)
        self.finished.connect(lambda *_:scene_watch.unwatch_items(self.item_removed))
        foot,footer=editor_style.part('foot',(10,5,8,5));layout.addWidget(foot)
        self.info=QtWidgets.QLabel('Tab or double-click adds a node. Drag between sockets to connect.')
        # A long message is cut short rather than widening the window.
        self.info.setSizePolicy(QtWidgets.QSizePolicy.Ignored,QtWidgets.QSizePolicy.Preferred)
        self.info.setToolTip('Wheel zooms. Middle drag, or Alt and drag, pans. F frames the selection, A everything. Tab or double-click adds a node; drag an input to empty canvas to add the node that feeds it. Drop image files from Explorer on empty canvas to add them, on an image node to replace its image, or on an input to feed it. Ctrl+D duplicates, Delete removes, Ctrl+Z undoes. Drag a wire off its input to disconnect it or move it to another input; right-click a socket or wire to disconnect.')
        footer.addWidget(self.info,1)
        buttons=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Close);footer.addWidget(buttons)
        buttons.button(QtWidgets.QDialogButtonBox.Close).setToolTip('Edits are written to the material as they are made; Ctrl+Z here or in Modo undoes them')
        buttons.rejected.connect(self.reject)
        if self.host is not None:
            foot.hide()
        self.inspect_waiting=False;self.fill_job=None
        self.canvas.selectionChanged.connect(self.selection_changed);self.table.itemChanged.connect(self.edited);self.layers.currentIndexChanged.connect(self.inspect)
        for button in self.findChildren(QtWidgets.QPushButton):
            button.setAutoDefault(False);button.setDefault(False)
        self.rebuild();self.frame_output()
        self.live=True
    def refresh_title(self):
        """The window's title with the material's name as Modo has it now: renamed in the Shader Tree, the title follows."""
        try:name=self.item.name
        except Exception:return
        title=getattr(self,'title_prefix','MoonShine Graph - ')+name
        if self.windowTitle()!=title:self.setWindowTitle(title)
    def fill_materials(self):
        """List the scene's graph materials, with this one chosen."""
        self.refresh_title()
        entries=graph_materials()
        if self.item.id not in [item.id for _,item in entries]:entries.insert(0,(owner_name(self.item)+'  /  '+self.item.name,self.item))
        blocker=QtCore.QSignalBlocker(self.material_picker)
        self.material_picker.clear()
        for label,item in entries:self.material_picker.addItem(label,item.id)
        self.material_picker.setCurrentIndex(max(0,self.material_picker.findData(self.item.id)))
        del blocker
    def changeEvent(self,event):
        # Materials may have been added or renamed while the editor was in the background.
        if event.type()==QtCore.QEvent.ActivationChange and self.isActiveWindow() and hasattr(self,'material_picker'):
            try:self.fill_materials()
            except Exception:pass
        super().changeEvent(event)
    def switch_material(self,index):
        """Move the editor to the material chosen in the list."""
        import modo
        identity=self.material_picker.itemData(index)
        if identity==self.item.id:return
        try:item=modo.Scene().item(identity)
        except LookupError:self.fill_materials();self.info.setText('That material is no longer in the scene.');return
        self.commit_inputs()
        if self.host is not None:
            # Docked: the dock shows the other material in its place.
            QtCore.QTimer.singleShot(0,lambda:self.host.show_material(item));return
        geometry=self.geometry()
        try:editor=open_editor(item)
        except OpenFailed as exc:
            # Said already (open_failed); this window stays, on its own material.
            self.fill_materials();self.info.setText(str(exc));return
        editor.setGeometry(geometry)
        # This window goes once the click that chose the material has been dealt with, and only once the other stands:
        # then the other is brought to the front again, or it was left behind Modo as this one went.
        from shiboken2 import isValid
        def hand_over():
            if not (isValid(editor) and editor.isVisible()):
                self.fill_materials();self.info.setText('The editor for that material did not stay open; see the Event Log.');return
            self.reject();bring_forward(editor)
        QtCore.QTimer.singleShot(0,hand_over)
    def keyPressEvent(self,event):
        if event.key() in (QtCore.Qt.Key_Return,QtCore.Qt.Key_Enter):
            self.commit_inputs()
            event.accept();return
        super().keyPressEvent(event)
    def build_node_browser(self,splitter):
        pane=self.library=QtWidgets.QWidget();layout=QtWidgets.QVBoxLayout(pane);layout.setContentsMargins(8,8,8,0);layout.setSpacing(6)
        self.node_search=QtWidgets.QLineEdit();self.node_search.setClearButtonEnabled(True);self.node_search.setPlaceholderText('Search nodes');layout.addWidget(self.node_search)
        self.node_tree=QtWidgets.QTreeWidget();editor_style.node_list(self.node_tree);layout.addWidget(self.node_tree,1)
        self.node_tree.setToolTip('Click a node to add it')
        groups={}
        for kind in nodes.kinds():
            category=nodes.category(kind);name=kind.casefold()
            from . import procedural_nodes
            if procedural_nodes.is_kind(kind):
                # Modo's procedural textures, by Modo's families (procedural_nodes), under Modo's own names.
                group='Modo procedurals: '+procedural_nodes.family(kind)
                if group not in groups:
                    groups[group]=editor_style.entry(self.node_tree,group)
                row=editor_style.entry(groups[group],procedural_nodes.label(kind),COLORS[category]);row.setData(0,QtCore.Qt.UserRole,kind)
                row.setToolTip(0,"Modo's %s procedural, as the Shader Tree draws it: in MoonRay, XPU2 and MoonLightIPR."%procedural_nodes.label(kind))
                continue
            if kind in nodes.MODO_NODES:group='Modo Shader Tree'
            elif category=='material':group='Hair materials' if 'hair' in name else 'Materials'
            elif category=='normal':group='Normals and bump'
            elif category=='displacement':group='Displacement'
            elif any(v in name for v in ('image','udim','uvtexture')):group='Image textures'
            elif any(v in name for v in ('project','texcoord','transform','primvar')):group='Coordinates and projections'
            elif any(v in name for v in ('colorcorrect','hsv','rgbto','gamma','saturation','contrast')):group='Color adjustments'
            elif any(v in name for v in ('noise','checker','ramp','gradient','random','wireframe','curvature','vdb','ocean')):group='Procedural textures'
            elif kind in nodes.MAPS or any(v in name for v in ('opmap','blend','mix','layer','switch','clamp','remap','constant')):group='Math and blending'
            else:group='Data and utilities'
            if group not in groups:
                groups[group]=editor_style.entry(self.node_tree,group)
                groups[group].setExpanded(group=='Materials')
            row=editor_style.entry(groups[group],kind,COLORS[category]);row.setData(0,QtCore.Qt.UserRole,kind)
            from .node_descriptions import tooltip
            row.setToolTip(0,tooltip(kind))
        self.node_tree.sortItems(0,QtCore.Qt.AscendingOrder)
        self.node_tree.itemClicked.connect(self.add_from_browser)
        self.node_search.textChanged.connect(self.filter_node_browser)
        splitter.addWidget(pane)
    def filter_node_browser(self,text):
        query=text.casefold().strip()
        for index in range(self.node_tree.topLevelItemCount()):
            group=self.node_tree.topLevelItem(index);visible=False
            for child in range(group.childCount()):
                row=group.child(child);match=query in (group.text(0)+' '+row.text(0)).casefold()
                row.setHidden(not match);visible=visible or match
            group.setHidden(not visible)
            if query and visible:group.setExpanded(True)
    def add_from_browser(self,item,column):
        kind=item.data(0,QtCore.Qt.UserRole)
        if not kind:return
        self.kinds.setCurrentText(kind);self.add()
    def choose_node_color(self,identity,key):
        self.commit_inputs()
        node=nodes.drawn_nodes(self.graph)[identity];spec=nodes.specs(node['type'])[key]
        current=node.get('parameters',{}).get(key,node_defaults.value(spec))
        from . import parameter_state
        from .colour_popup import pick
        # The kit's colour popup (colour_popup) at the pointer: the graph and its preview follow it as it is chosen, one
        # step to undo (remember keeps the popup's moves as one drag); Esc puts the colour back.
        before=copy.deepcopy(self.graph);steps=len(self.undo_states)
        def follow(rgb):
            held=copy.deepcopy(self.graph)
            try:
                target=self.target(identity);target.setdefault('parameters',{})[key]=[parameter_state.kept_colour(part) for part in rgb]
                self.unlink_override(identity,target,key);self.validate_draft();self.remember(held)
            except ValueError as exc:self.graph=held;self.error(exc)
        chosen=pick([max(0,min(1,parameter_state.shown_colour(v))) for v in current[:3]],self,None,follow,key.replace('_',' ').capitalize())
        if chosen is None:
            # Esc (or no change): the graph as it was, exactly, and the popup's steps not left to undo.
            del self.undo_states[steps:]
            if self.graph!=before:
                self.graph=before
                self.material_preview.graph_changed(self.graph);self.publish_soon()
        self.rebuild()
    def choose_node_file(self,identity,key):
        self.commit_inputs()
        node=nodes.drawn_nodes(self.graph)[identity];spec=nodes.specs(node['type'])[key]
        current=node.get('parameters',{}).get(key,node_defaults.value(spec)) or ''
        multiple=spec['type']=='StringVector'
        start=current[0] if multiple and current else current if isinstance(current,str) else ''
        start=os.path.expandvars(os.path.expanduser(start))
        if not os.path.isfile(start):start=os.path.dirname(start) or getattr(self,'last_asset_directory','')
        filters='OpenVDB (*.vdb);;All files (*)' if node['type']=='OpenVdbMap' else image_filter()
        path=None
        clips=modo_images() if not multiple and node['type']!='OpenVdbMap' else []
        if clips:
            # The images of the scene, as Modo's Clip Browser lists them, are a click away; a file elsewhere still is.
            menu=QtWidgets.QMenu(self)
            heading=menu.addAction('Images in the scene');heading.setEnabled(False)
            for name,filename in clips:
                action=menu.addAction(name);action.setData(filename);action.setToolTip(filename)
            menu.addSeparator();browse=menu.addAction('Browse Files...');browse.setData(None)
            menu.setToolTipsVisible(True)
            chosen=menu.exec_(QtGui.QCursor.pos())
            if chosen is None:return
            path=chosen.data()
        if not path:
            chooser=QtWidgets.QFileDialog.getOpenFileNames if multiple else QtWidgets.QFileDialog.getOpenFileName
            path,_=chooser(self,'Choose '+key,start,filters)
            if not path:return
            self.last_asset_directory=os.path.dirname(path[0] if multiple else path)
        if not multiple and node['type']!='OpenVdbMap':path=self.udim_choice(path)
        self.set_file(identity,key,path)
    def set_file(self,identity,key,path):
        """A node's file, chosen or dropped on it, as one step to undo; what is wired to the node stays. Whether it was taken."""
        before=copy.deepcopy(self.graph)
        try:
            target=self.target(identity);target.setdefault('parameters',{})[key]=path
            target.setdefault('inputs',{}).pop(key,None)
            self.validate_draft();self.remember(before);self.rebuild();return True
        except (ValueError,TypeError) as exc:self.graph=before;self.error(exc);return False
    def udim_choice(self,path):
        """A file chosen that is one tile of a UDIM set (textures.udim_set: body.1001.exr with body.1002.exr beside it) is
        the whole set, as a path with <UDIM> in place of the number, by itself (asked 2026-11-27: no question); said in
        the Event Log and beside the pointer. One tile alone is had by typing its name in the field. Windows allows no
        <UDIM> in a file's name; the kit finds the tiles by the pattern at render time."""
        path,said=self.whole_set(path)
        if said:self.say(said)
        return path
    def whole_set(self,path):
        """(the UDIM set a file is one tile of, what is said of it), or (the file, None) for one that is no tile."""
        from .textures import udim_set
        try:found=udim_set(path)
        except OSError:found=None
        if not found:return path,None
        pattern,tiles=found
        return pattern,'%s is one of %d UDIM tiles (%d to %d): using %s'%(os.path.basename(path),len(tiles),tiles[0],tiles[-1],os.path.basename(pattern))
    def say(self,*lines):
        """Say something without stopping the work: at the foot of the window, in the Event Log, and beside the pointer, as
        the docked editor has no foot."""
        self.info.setText('. '.join(lines))
        for line in lines:
            try:lx.out('MoonRay: '+line)
            except Exception:pass
        QtWidgets.QToolTip.showText(QtGui.QCursor.pos(),'\n'.join(lines),self)
    def drop_target(self,point):
        """What an image let go at a point of the canvas (the view's) goes to: (node, None), an image node, whose file it
        becomes; (node, input), an input, which it feeds; None, where it is a node of its own."""
        item=self.items.get(getattr(self.view.node_at(point),'identity',None))
        node=self.graph['nodes'].get(item.identity) if item is not None else None
        if node is None:return None
        if graph_images.file_key(node):return item.identity,None
        key=item.input_at(item.mapFromScene(self.view.mapToScene(point)))
        return (item.identity,key) if key is not None and graph_images.takes_image(node['type'],key) else None
    def drop_images(self,paths,point,target=None):
        """Files let go on the canvas (GraphView.dropEvent), as one step to undo. One image on a target (drop_target) is that
        node's file, or feeds that input. Otherwise each is an image node with its file chosen, about the point (the scene's),
        the tiles of a UDIM set one node together. What is not an image is left out, and said."""
        from shiboken2 import isValid
        from .textures import is_tile
        if getattr(self,'scene_gone',False):return
        self.commit_inputs()
        images,others=dropped(paths);files=[];said=[]
        for path in images:
            if any(is_tile(path,held) for held in files):continue
            path,words=self.whole_set(path);files.append(path)
            if words:said.append(words)
        if others:said.append(left_out(others))
        # Said once the window has come forward (GraphView.dropEvent), which puts away a tooltip shown before.
        if said:QtCore.QTimer.singleShot(200,lambda:self.say(*said) if isValid(self) else None)
        if not files:return
        self.last_asset_directory=os.path.dirname(files[0])
        identity,key=target if target and len(files)==1 and target[0] in self.graph['nodes'] else (None,None)
        if identity is not None and key is None:
            if not self.set_file(identity,graph_images.file_key(self.graph['nodes'][identity]),files[0]):return
            self.select([identity])
        else:
            before=copy.deepcopy(self.graph)
            try:
                made=self.image_nodes(files,point) if identity is None else self.feed_input(identity,key,files[0])
                self.validate_draft();self.remember(before);self.rebuild()
            except (ValueError,KeyError,TypeError) as exc:self.graph=before;self.error(exc);return
            self.select(made);self.bring_into_view(made)
        self.info.setText('Loaded '+(os.path.basename(files[0]) if len(files)==1 else '%d images'%len(files)))
    def image_nodes(self,files,point):
        """An image node for each file, in rows about a point of the scene: in the free room nearest to it, of what is in view
        where there is some. Their identities."""
        width,height=self.node_size('image',pictured=True)
        across,down=((size//GRID+2)*GRID for size in (width,height))
        columns=math.ceil(math.sqrt(len(files)))
        width+=across*(columns-1);height+=down*((len(files)-1)//columns)
        visible,clamp=self.in_view(width,height)
        places=around(clamp(point.x()-width/2,point.y()-height/2))
        seen=[place for place in places if visible.contains(QtCore.QRectF(place,QtCore.QSizeF(width,height)))]
        first=self.free_place(seen+places,width,height)
        return [self.new_node('image',first+QtCore.QPointF(index%columns*across,index//columns*down),file=path) for index,path in enumerate(files)]
    def feed_input(self,identity,key,path):
        """An image node to the left of a node and wired to an input of it, by the rules of the material's form (graph_images):
        read as colour or as data, as the input is, and through a Normal Map node for a normal. The identities made."""
        kind,item=self.graph['nodes'][identity]['type'],self.items[identity]
        normal=graph_images.takes_normal(kind,key);step=graph_images.COLUMN
        width,height=self.node_size('image',pictured=True)
        place=QtCore.QPointF(item.pos().x()-step*(2 if normal else 1),item.sockets[key].scenePos().y()-HEADER/2)
        place=self.free_place(around(place),width+(step if normal else 0),height)
        made=[self.new_node('image',place,file=path,srgb=graph_images.reads_colour(kind,key))]
        if normal:
            made.append(self.new_node('normalmap',place+QtCore.QPointF(step,0)))
            self.graph['nodes'][made[1]]['inputs']['in']=made[0]
        self.target(identity).setdefault('inputs',{})[key]=made[-1]
        return made
    def texture_set(self,paths=()):
        """Node > Texture Set: a list of images, each to the input its name says (texture_set_window), made into nodes and wired to
        the material's output or the material chosen."""
        self.commit_inputs()
        from .texture_set_window import TextureSet
        window=TextureSet(self,paths or (),self.selected())
        if window.exec_()==QtWidgets.QDialog.Accepted:self.add_texture_set(*window.result())
        window.deleteLater()
    def add_texture_set(self,images,identity=None):
        """The nodes of a set of images ([(file, the inputs that take it)], texture_set.takers), as one step to undo: each wired to the
        inputs of a node (identity) as an image dropped on them is, through a Normal Map, a Bump or a displacement node where it is
        for that, in a column beside it in the order of its inputs; those for nothing beneath them. An image node that feeds such an
        input alone already is given the file instead. The identities made or changed."""
        from . import texture_set
        before=copy.deepcopy(self.graph);made=[];members=self.graph['nodes']
        try:
            wanted=[(key,channel,turned,path) for path,takers in images for key,channel,turned in takers] if identity in members else []
            loose=[path for path,takers in images if identity not in members or not takers]
            if wanted:
                kind=members[identity]['type'];order=[key for key,_ in grouped(kind)]
                wanted.sort(key=lambda entry:order.index(entry[0]) if entry[0] in order else len(order))
                item=self.items[identity];width,height=self.node_size('image',pictured=True);step=graph_images.COLUMN
                fresh=[entry for entry in wanted if not self.refile(identity,*entry,made)]
                if fresh:
                    through=any(key in (texture_set.DISPLACEMENT,texture_set.BUMP) or graph_images.takes_normal(kind,key) for key,_,_,_ in fresh)
                    down,beside=((int(size)//GRID+2)*GRID for size in (height,width))
                    across=max(width+(step if through else 0),beside*len(loose))
                    place=self.free_place(around(QtCore.QPointF(item.pos().x()-step*(2 if through else 1),item.pos().y())),across,down*(len(fresh)+bool(loose))-2*GRID)
                    for row,entry in enumerate(fresh):made+=self.feed_from_set(identity,*entry,place+QtCore.QPointF(0,row*down))
                    made+=[self.new_node('image',place+QtCore.QPointF(index*beside,len(fresh)*down),file=path) for index,path in enumerate(loose)];loose=[]
            if loose:made+=self.image_nodes(loose,self.view.mapToScene(self.view.viewport().rect().center()))
            self.validate_draft();self.remember(before);self.rebuild()
        except (ValueError,KeyError,TypeError) as exc:self.graph=before;self.rebuild();self.error(exc);return []
        self.select(made);self.bring_into_view(made)
        self.info.setText('%d images added%s'%(len(images),' and connected' if wanted else ''))
        return made
    def refile(self,identity,key,channel,turned,path,made):
        """An image of a set for an input that an image node feeds already, and nothing else: its file, in place of nodes of its own.
        Whether that was done; the node noted in made."""
        from . import texture_set
        members=self.graph['nodes']
        def used(name):return sum(list((node.get('inputs') or {}).values()).count(name) for node in members.values())
        if key==texture_set.DISPLACEMENT:held=members.get(self.graph.get('displacement'));named='height'
        else:
            fed=self.target(identity).get('inputs',{}).get(next((name for name in ('input_normal','normal') if name in nodes.specs(members[identity]['type'])),'') if key==texture_set.BUMP else key)
            held=members.get(fed);named=None
            if held is not None and held['type'] in ('normalmap','bump'):
                if (held['type']=='bump')!=(key==texture_set.BUMP) or used(fed)>1:return False
                named='in' if held['type']=='normalmap' else 'height'
            elif key==texture_set.BUMP:return False
        source=(held.get('inputs') or {}).get(named) if held is not None and named else fed if held is not None and key!=texture_set.DISPLACEMENT else None
        node=members.get(source)
        if node is None or node['type']!='image' or used(source)>1:return False
        node.setdefault('parameters',{}).update(file=path,channel=channel,invert=turned);made.append(source)
        return True
    def feed_from_set(self,identity,key,channel,turned,path,place):
        """An image node at a place, and what it goes through, wired to an input of a node (add_texture_set). The identities made."""
        from . import texture_set
        kind=self.graph['nodes'][identity]['type'];beside=place+QtCore.QPointF(graph_images.COLUMN,0)
        colour=key not in (texture_set.DISPLACEMENT,texture_set.BUMP) and not channel and graph_images.reads_colour(kind,key)
        made=[self.new_node('image',place,file=path,srgb=colour,**({'channel':channel} if channel else {}),**({'invert':True} if turned else {}))]
        members=self.graph['nodes']
        if key==texture_set.DISPLACEMENT:
            # A centimetre either way of the middle grey, which is where such maps have the surface itself.
            made.append(self.new_node('NormalDisplacement',beside,height_multiplier=.01,zero_value=.5,bound_padding=.01))
            members[made[1]]['inputs']['height']=made[0];self.graph['displacement']=made[1]
            return made
        if key==texture_set.BUMP:
            key=next(name for name in ('input_normal','normal') if name in nodes.specs(kind))
            made.append(self.new_node('bump',beside));members[made[1]]['inputs']['height']=made[0]
        elif graph_images.takes_normal(kind,key):
            made.append(self.new_node('normalmap',beside));members[made[1]]['inputs']['in']=made[0]
        self.target(identity).setdefault('inputs',{})[key]=made[-1]
        return made
    def select(self,identities):
        """Select these nodes and no others; the list of properties is filled once, not for each."""
        self.busy=True
        try:
            self.canvas.clearSelection()
            for identity in identities:self.items[identity].setSelected(True)
        finally:self.busy=False
        self.inspect()
    def bring_into_view(self,identities):
        """Scroll the canvas to these nodes, only as far as it takes to see them."""
        bounds=QtCore.QRectF()
        for identity in identities:bounds=bounds.united(self.items[identity].sceneBoundingRect())
        visible,_=self.in_view(0,0)
        if visible.contains(bounds):return
        if bounds.width()>visible.width() or bounds.height()>visible.height():self.view.centerOn(bounds.center())
        else:self.view.ensureVisible(bounds,GRID,GRID)
    def commit_inputs(self):
        from shiboken2 import isValid
        for field in list(self.numeric_fields):
            if isValid(field):field.interpretText()
        self.table.itemDelegateForColumn(1).commit_pending()

    @QtCore.Slot(str,str)
    def numeric_focus(self,identity,key):
        if self.selected()!=identity:return
        for row in range(self.table.rowCount()):
            if key_of(self.table,row)==key:self.table.setCurrentCell(row,1);return

    @QtCore.Slot(str,str,int,float)
    def numeric_changed(self,identity,key,layer,value):
        self.set_value(identity,key,layer,value)

    @QtCore.Slot(str,str,int,int)
    def choice_changed(self,identity,key,layer,value):
        try:switch=nodes.specs(self.graph['nodes'][identity]['type'])[key]['type']=='Bool'
        except KeyError:return
        self.set_value(identity,key,layer,bool(value) if switch else int(value))

    def describe_row(self,row,*args):
        """Say what the property under the pointer, or the one being edited, is."""
        identity=self.selected()
        if identity is None or not 0<=row<self.table.rowCount():return
        try:self.property_help.setText(describe(key_of(self.table,row),nodes.specs(self.graph['nodes'][identity]['type'])[key_of(self.table,row)]))
        except KeyError:pass

    def eventFilter(self,watched,event):
        # A property control says which row it is in when the pointer or the keyboard reaches it.
        row=getattr(watched,'property_row',None)
        if row is not None and event.type() in (QtCore.QEvent.Enter,QtCore.QEvent.FocusIn):self.describe_row(row)
        return super().eventFilter(watched,event)

    def place_field(self,row,cell,field):
        """Put a control that stays in place into a row of the property list."""
        field.setToolTip('');field.property_row=row;field.installEventFilter(self)
        # The control covers the cell beneath it, swatch and text included.
        field.setAutoFillBackground(True)
        for child in field.findChildren(QtWidgets.QWidget):child.property_row=row;child.installEventFilter(self)
        # Tab and Shift+Tab go from field to field down the list.
        if getattr(self,'tab_between',None) is None:
            from .node_widgets import TabBetween
            self.tab_between=TabBetween(lambda:[self.table.cellWidget(r,1) for r in range(self.table.rowCount()) if not self.table.isRowHidden(r)],self)
        self.tab_between.watch(field)
        cell.setFlags(cell.flags() & ~QtCore.Qt.ItemIsEditable)
        # The control shows the value. Left in the cell as well, the old text shows through behind it.
        cell.setText('');cell.setData(QtCore.Qt.DecorationRole,None);cell.setBackground(QtGui.QBrush())
        self.table.setCellWidget(row,1,field)

    def object_changed(self,identity,key,layer,value):
        self.set_value(identity,key,layer,value)

    def holds(self,identity,key,layer,value):
        """Whether a value entered for a node's input is the one the editor already shows for it (the node's own, an
        override layer's, or what it starts at), give or take a float's last digits: entered so, nothing changes,
        nothing is written, and nothing renders again (Enter pressed in a field at 0 that was 0)."""
        node=self.graph['nodes'][identity];spec=nodes.specs(node['type'])[key]
        if key in (node.get('inputs') or {}):return False
        held=(node.get('parameters') or {}).get(key,node_defaults.start(node['type'],key,spec))
        if layer>=0:
            layered=self.graph['overrides'][layer]
            if layered.get('node')!=identity or key in (layered.get('inputs') or {}):return False
            if key not in (layered.get('parameters') or {}):return False
            held=layered['parameters'][key]
        return properties.same_value(value,held)

    def set_value(self,identity,key,layer,value):
        """Take a value from one of the property controls that stay in place."""
        if self.busy:return
        before=copy.deepcopy(self.graph)
        try:
            node=self.graph['nodes'][identity];spec=nodes.specs(node['type'])[key]
            value=shader_library.typed(value,spec)
            if self.holds(identity,key,layer,value):return
            target=node if layer<0 else self.graph['overrides'][layer]
            if layer>=0 and target['node']!=identity:raise ValueError('Override targets another node')
            target.setdefault('parameters',{})[key]=value;self.unlink_override(identity,target,key)
            if layer<0:
                # One of the material's controls may stand for several nodes, such as one picture read at three scales.
                for control in self.graph.get('controls',[]):
                    if control.get('node')==identity and control.get('key')==key:
                        for other in control.get('also',[]):
                            if other in self.graph['nodes']:self.graph['nodes'][other].setdefault('parameters',{})[key]=copy.deepcopy(value)
            self.validate_draft();self.remember(before)
            # Update backing text without invoking the transient delegate path.
            if self.selected()==identity:
                blocker=QtCore.QSignalBlocker(self.table)
                for row in range(self.table.rowCount()):
                    if key_of(self.table,row)==key:
                        cell=self.table.item(row,1);field=self.table.cellWidget(row,1)
                        font=cell.font();font.setItalic(False);cell.setFont(font)
                        cell.setBackground(QtGui.QBrush())
                        if field is not None:
                            # The control shows the value; the cell beneath it stays empty.
                            cell.setText('');tint_value(field,value,spec,node['type'],key)
                        else:
                            cell.setText(json.dumps(value))
                            self.table.itemDelegateForColumn(1).decorate(cell,spec,value)
                        break
                del blocker
            self.edges();self.retitle(identity)
            # The nodes' pictures follow the value: a Modo procedural's at once, as it is dragged (node_previews.live),
            # MoonRay's render of each once the edits pause.
            self.previews.schedule()
        except (ValueError,TypeError,KeyError,IndexError) as exc:
            self.graph=before;self.info.setText(str(exc))

    def retitle(self,identity):
        """A node's header made again from its values, where it is drawn (NodeItem.retitle)."""
        item=getattr(self,'items',{}).get(identity)
        if item is not None and hasattr(item,'retitle'):
            try:item.retitle(self.graph['nodes'][identity])
            except (KeyError,RuntimeError):pass

    def solo_changed(self):
        """Something was soloed or the solo ended: the nodes drawn again, the soloed one marked."""
        from shiboken2 import isValid
        if isValid(self) and not getattr(self,'scene_gone',False):self.rebuild()
    def scene_closed(self,key):
        """A scene was destroyed: where it was this editor's (or which it was cannot be told), nothing more is written and
        the editor goes (docked, the dock shows the material selected next)."""
        if self.scene_gone or (key is not None and self.scene_key is not None and key!=self.scene_key):return
        self.let_go()
    def item_removed(self,ident,key):
        """An item is about to be deleted: where it is this editor's material, or a group holding it, the editor lets go
        as when its scene closes. Told while the item still stands, so nothing of it is read after it has gone (a graph
        open on a deleted material crashed Modo)."""
        if self.scene_gone or (key is not None and self.scene_key is not None and key!=self.scene_key):return
        mine=ident==self.item_ident
        if not mine:
            try:
                parent=self.item.parent
                while parent is not None and not mine:
                    mine=parent.id==ident;parent=parent.parent
            except Exception:
                return
        if not mine:return
        try:
            import lx
            lx.out('MoonShine graph: %s was deleted, so its graph editor closed.'%self.item.name)
        except Exception:pass
        self.let_go()
    def let_go(self):
        """Nothing more is read or written: the preview stopped, the editor goes (docked, the dock shows the material
        selected next)."""
        self.scene_gone=True;self.live=False
        timer=getattr(self,'_publish_timer',None)
        if timer is not None:timer.stop()
        # Its MoonRay Widget reads the material too: stopped first.
        try:self.material_preview.shutdown()
        except Exception:pass
        QtCore.QTimer.singleShot(0,lambda:self.done(0))
    def preview_draft(self):
        if getattr(self,'scene_gone',False):return {}
        self.commit_inputs()
        material=copy.deepcopy(properties.read(self.item))
        material.update(node_graph=copy.deepcopy(self.graph),node_override=True)
        return material
    def fix_camera_ramps(self):
        """Lay every ramp and gradient that follows the camera out on its object instead."""
        found=[key for key,node in self.graph['nodes'].items() if follows_camera(node)]
        if not found:self.info.setText('No ramp or gradient in this graph follows the camera.');return
        before=copy.deepcopy(self.graph)
        for key in found:self.graph['nodes'][key].setdefault('parameters',{})['space']=nodes.SPACE_OBJECT
        self.remember(before);self.rebuild()
        self.info.setText('%d ramp%s now stay%s on the object.'%(len(found),'' if len(found)==1 else 's','s' if len(found)==1 else ''))
    def stop_watching(self):
        from . import property_notifications
        if self.scene_changed in property_notifications.watchers:property_notifications.watchers.remove(self.scene_changed)
    def error(self,exc): QtWidgets.QMessageBox.warning(self,'Node graph',str(exc))
    def selected(self): return next((item.identity for item in self.canvas.selectedItems() if isinstance(item,Node)),None)
    def selected_nodes(self): return [item.identity for item in self.canvas.selectedItems() if isinstance(item,Node)]
    def choose_support(self,action):
        """View > Show Support For: mark what that engine does not draw; the graph is untouched."""
        self.support_engine=str(action.data() or '')
        QtCore.QSettings('MoonRayForModo','GraphEditor').setValue('support_engine',self.support_engine)
        self.rebuild()
    def rebuild(self,*args):
        selected=self.selected()
        if hasattr(self,'view'):self.view.cancel_wire();self.view.outline(None)
        self.busy=self.rebuilding=True;self.pending=None;self.items={};self.links=[];self.canvas.clear()
        # Whatever goes wrong in here, the editor is not left busy or rebuilding for good: no edit was taken after it, and
        # no wire followed its node (a tester's wire stayed where its node had been until a node was deleted).
        try:
            graph=nodes.effective(self.graph)
            self.output_label.setText('Output: '+graph['nodes'][graph['root']]['type'])
            for identity,value in graph['nodes'].items():
                try:item=Node(self,identity,nodes.drawn(self.graph,value,identity))
                except Exception as exc:
                    from .preview_diagnostics import record
                    record('Graph editor node %s could not be drawn: %r'%(identity,exc));self.info.setText('A node could not be drawn: %s'%exc);continue
                self.items[identity]=item;self.canvas.addItem(item)
            self.edges();old=self.layers.currentIndex();self.layers.clear();self.layers.addItem('Base graph',-1)
            # The layer chooser is only there when there is a layer to choose.
            self.layers.setVisible(bool(self.graph.get('overrides')))
            for index,layer in enumerate(self.graph.get('overrides',[])):
                self.layers.addItem(('On: ' if layer.get('enabled',True) else 'Off: ')+layer.get('name','Override'),index)
            self.layers.setCurrentIndex(min(max(0,old),self.layers.count()-1))
        finally:self.busy=self.rebuilding=False
        if selected in self.items:self.items[selected].setSelected(True)
        # Room on every side, so the graph can be panned freely.
        self.canvas.setSceneRect(self.canvas.itemsBoundingRect().adjusted(-3000,-3000,3000,3000));self.inspect()
        moving=sum(1 for node in graph['nodes'].values() if follows_camera(node))
        if moving:self.info.setText('%d ramp%s follow%s the camera. Graph > Fix Ramps That Follow the Camera puts %s on the object.'%(
            moving,'' if moving==1 else 's','s' if moving==1 else '','it' if moving==1 else 'them'))
        self.material_preview.graph_changed(self.graph);self.publish_draft()
        self.previews.schedule()
    def edges(self):
        if not hasattr(self,'canvas'): return
        # Every wire on the canvas goes, found by the mark Qt keeps on it (WIRE), not by this window's list of them: a
        # wire in the list whose C++ side Qt had deleted threw when asked for its scene, every later move of a node
        # failed at it, and wires the list no longer held stayed where they were drawn until the graph was rebuilt (a
        # tester's wires, until a node was deleted: Graph editor node ... moved, wires not redrawn, in the diagnostics).
        self.links=[]
        for item in self.canvas.items():
            try:
                if item.data(WIRE)=='wire':self.canvas.removeItem(item)
            except RuntimeError:pass
        graph=nodes.effective(self.graph)
        for identity,node in graph['nodes'].items():
            if identity not in self.items: continue
            for key,source in node.get('inputs',{}).items():
                if source not in self.items: continue
                a=self.items[source].sockets[None].scenePos()
                target=self.items[identity];b=target.sockets[key].scenePos() if key in target.sockets else target.scenePos()+QtCore.QPointF(0,20)
                path=curve(a,b)
                # A wire takes the colour of what it carries.
                pen=QtGui.QPen(QtGui.QColor(COLORS[nodes.category(graph['nodes'][source]['type'])]),2);pen.setCapStyle(QtCore.Qt.RoundCap)
                edge=self.canvas.addPath(path,pen);edge.setData(WIRE,'wire');edge.setZValue(-1);edge.connection=(identity,key);edge.setToolTip('Right-click to disconnect '+key);self.links.append(edge)
    def remember(self,before):
        # A graph as it was (a value entered as it stood) is no edit: the material preview and the scene are left alone.
        if before==self.graph:return
        # A number dragged (scrub_field) is one undo, back to where the drag began, however many steps it took.
        from .scrub_field import scrub_in_progress
        drag=scrub_in_progress()
        if drag is None or drag!=getattr(self,'_undo_drag',None):
            self.undo_states.append(before);self.undo_states=self.undo_states[-50:]
        self._undo_drag=drag;self.redo_states=[]
        self.material_preview.graph_changed(self.graph);self.publish_soon()
    def publish_soon(self):
        """publish_draft for a value as it changes (a spin box steps, a field is typed in): at most once in PUBLISH_EVERY,
        the last value always. Written at every step, each wrote the material and had the preview follow it, which a
        held arrow or a fast scroll made into a queue of renders behind the hand. A number being dragged (scrub_field) is
        written once, when it is let go: written as it went, Modo's form for the material was rebuilt over and over."""
        timer=getattr(self,'_publish_timer',None)
        if timer is None:
            timer=self._publish_timer=QtCore.QTimer(self);timer.setSingleShot(True);timer.setInterval(PUBLISH_EVERY)
            timer.timeout.connect(self.publish_when_let_go)
        if not timer.isActive():timer.start()
    def publish_when_let_go(self):
        from .scrub_field import scrub_in_progress
        # Kept waiting while the drag goes on; the timer running also keeps scene_changed from taking the stored graph.
        # A release never seen (the field gone mid-drag) does not hold the write off for good: a minute at most.
        waited=getattr(self,'_publish_waits',0)
        if scrub_in_progress() is not None and waited*PUBLISH_EVERY<60000:
            self._publish_waits=waited+1;self._publish_timer.start();return
        self._publish_waits=0;self.publish_draft()
    def draft_settings(self):
        """The material's settings with the graph as it stands."""
        settings=copy.deepcopy(properties.read(self.item))
        settings[self.graph_key]=copy.deepcopy(self.graph)
        if self.materialx_override:settings['materialx_override']=True
        else:
            from .material_override import synchronize
            settings=synchronize(settings,settings[self.graph_key])
        return settings
    def stored_graph(self):
        return properties.read(self.item).get(self.graph_key) or nodes.from_material(self.item)
    def publish_draft(self):
        """Write the graph to the material, so the scene and the preview have it as it is edited."""
        if self.writing or not self.live or getattr(self,'scene_gone',False):return
        try:
            if self.graph==self.stored_graph():return
            nodes.validate(self.graph)
            settings=self.draft_settings()
        except (ValueError,KeyError,TypeError,RuntimeError,LookupError):
            # A graph that is not yet valid is not written; the scene keeps the last valid one.
            return
        # The material's form before this write, for the preview to compare with (panel._materials_as_rendered): a node
        # moved, or added wired to nothing, is then no new picture from the first such edit on.
        try:nodes.FORMS.setdefault(self.item.id,nodes.material_form(properties.read(self.item)))
        except Exception:pass
        self.writing=True
        try:lx.eval('moonray.material.applyGraph {%s} %s'%(self.item.id,properties.encode(settings)))
        except (RuntimeError,LookupError) as exc:self.info.setText('Could not update the material: '+str(exc))
        finally:self.writing=False
    def scene_changed(self):
        """The material was written; if not by this window, show what it holds now."""
        from shiboken2 import isValid
        if self.writing or not isValid(self) or self.busy or getattr(self,'scene_gone',False):return
        # A value of this window's is still to be written (publish_soon): the window's graph is the newer.
        timer=getattr(self,'_publish_timer',None)
        if timer is not None and timer.isActive():return
        try:stored=self.stored_graph()
        except (RuntimeError,LookupError):return
        if stored==self.graph:return
        self.undo_states.append(copy.deepcopy(self.graph));self.undo_states=self.undo_states[-50:];self.redo_states=[]
        self.graph=copy.deepcopy(stored)
        self.writing=True
        try:self.rebuild()
        finally:self.writing=False
    def undo(self):
        if self.undo_states:self.redo_states.append(copy.deepcopy(self.graph));self.graph=self.undo_states.pop();self.rebuild()
    def redo(self):
        if self.redo_states:self.undo_states.append(copy.deepcopy(self.graph));self.graph=self.redo_states.pop();self.rebuild()
    def frame(self,everything=False):
        """Fit the selected nodes in the view, or all of them when none is selected."""
        if not self.items:return
        chosen=[] if everything else [self.items[identity] for identity in self.selected_nodes() if identity in self.items]
        bounds=QtCore.QRectF()
        for item in chosen or self.items.values():bounds=bounds.united(item.sceneBoundingRect())
        self.view.fit(bounds.adjusted(-60,-60,60,60))
    def frame_output(self):
        """Show the graph from its output node, at a size its text can be read at. A small graph is shown whole; a large
        one, such as an imported MaterialX material, is too small to read when all of it is fitted in, so the view opens
        on the output and what feeds it, and the user zooms out from there."""
        if not self.items:return
        self.frame(everything=True)
        if self.view.transform().m11()>=.6:return
        output=self.items.get(self.graph.get('root'))
        if output is None:return
        self.view.resetTransform()
        # The output sits at the right of what feeds it: leave it a third of the way in from that side.
        centre=output.sceneBoundingRect().center()
        self.view.centerOn(centre.x()-self.view.viewport().width()/6.0,centre.y())
    def snap_selected(self):
        """Settle moved nodes onto the grid."""
        if not self.snap.isChecked():return
        for item in self.canvas.selectedItems():
            if isinstance(item,Node):item.setPos(round(item.pos().x()/GRID)*GRID,round(item.pos().y()/GRID)*GRID)
    def toggle_expanded(self,identity):
        if identity in self.expanded:self.expanded.discard(identity)
        else:self.expanded.add(identity)
        self.rebuild()
    def port_folds(self,kind):
        """The groups of a kind of node whose inputs are put away on its nodes (GroupToggle), as last left: kept for each
        kind, apart from the property table's. A kind never folded or unfolded yet has only Diffuse and Specular open."""
        settings=QtCore.QSettings('MoonRayForModo','GraphEditor')
        if not settings.contains('ports/'+kind):return default_folds(kind)
        return {name for name in str(settings.value('ports/'+kind,'') or '').split('|') if name}
    def fold_port_group(self,kind,group):
        """A group's line on a node was clicked: its inputs are put away on every node of the kind, or brought back."""
        folded=self.port_folds(kind);folded^={group}
        QtCore.QSettings('MoonRayForModo','GraphEditor').setValue('ports/'+kind,'|'.join(sorted(folded)) or '|')
        self.rebuild()
    def quick_add(self,scene_point=None,global_point=None,connect=None,feeds=None,between=None):
        """Open the add-node search at a point. connect names the input the new node will feed; feeds, a node whose output the new
        one will take; between, the input at the end of a wire that the new one goes into. Of those the list has the nodes that
        can (the user, 2026-12-30: "when you drag out a noodle from the output and release somewhere in open space it
        automatically opens the list of nodes so you can already create a node and they are connected")."""
        if scene_point is None:
            centre=self.view.viewport().rect().center();scene_point=self.view.mapToScene(centre);global_point=self.view.viewport().mapToGlobal(centre)
        def chosen(kind):
            if feeds or between:self.add_wired(kind,scene_point,feeds,between);return
            self.add_at=scene_point
            if connect:self.selected_input=connect
            self.kinds.setCurrentText(kind);self.add(connect=bool(connect))
        kinds=[kind for kind in nodes.kinds() if self.wired_ways(kind,feeds,between)] if feeds or between else nodes.kinds()
        if not kinds:self.info.setText('No node takes this.');return
        self.popup=QuickAdd(self,kinds,chosen,colours={kind:COLORS[nodes.category(kind)] for kind in kinds});self.popup.open_at(global_point)
    def wired_ways(self,kind,feeds=None,between=None):
        """The inputs of a kind of node that would take a node's output (feeds), or the wire that ends at an input (between), whose
        end the node has to be able to feed in its place; the one it works on first."""
        if between:
            identity,key=between;feeds=(nodes.effective(self.graph)['nodes'][identity].get('inputs') or {}).get(key)
            if nodes.category(kind)!=input_category(self.graph['nodes'][identity]['type'],key):return []
        if feeds not in self.graph['nodes']:return []
        return node_order.takers(kind,self.graph['nodes'][feeds]['type'],input_category)
    def add_wired(self,kind,point,feeds=None,between=None):
        """A new node at a point, fed by a node (feeds) or put into a wire (between), as one step to undo."""
        self.commit_inputs();before=copy.deepcopy(self.graph)
        ways=self.wired_ways(kind,feeds,between);width,height=self.node_size(kind)
        try:
            identity=self.new_node(kind,self.free_place(around(QtCore.QPointF(point.x() if feeds else point.x()-width/2,point.y()-HEADER/2)),width,height))
            if not self.wire_through(identity,ways,feeds,between):raise ValueError(kind+' does not take this')
        except (ValueError,KeyError,IndexError) as exc:self.graph=before;self.error(exc);return
        self.remember(before);self.rebuild();self.select([identity])
    def wire_through(self,identity,ways,feeds=None,between=None):
        """A node wired to what it takes, by the first of the inputs that the graph allows, and into the end of the wire where it goes
        between. Whether it was."""
        kept=copy.deepcopy(self.graph)
        for way in ways:
            try:
                node=self.graph['nodes'][identity]
                if between:
                    end=self.target(between[0]);feeds=(end.get('inputs') or {}).get(between[1])
                    if feeds is None:return False
                    end['inputs'][between[1]]=identity
                node.setdefault('inputs',{})[way]=feeds
                self.validate_draft();return True
            except (ValueError,KeyError):self.graph=copy.deepcopy(kept)
        return False
    def goes_between(self,identity):
        """Whether a node that is dragged may go into a wire it is put on: it feeds nothing yet, and has an input free for the wire."""
        graph=nodes.effective(self.graph);node=graph['nodes'].get(identity)
        if node is None or identity in (graph.get('root'),graph.get('displacement')) or getattr(self,'pending',None):return False
        return not any(identity in (other.get('inputs') or {}).values() for other in graph['nodes'].values())
    def fits_wire(self,identity,connection):
        """The inputs by which a node could go into a wire (its end: node, input), those that are free; [] for none."""
        if connection[0]==identity:return []
        held=nodes.effective(self.graph)['nodes'][identity].get('inputs') or {}
        source=(nodes.effective(self.graph)['nodes'][connection[0]].get('inputs') or {}).get(connection[1])
        if source==identity:return []
        return [key for key in self.wired_ways(self.graph['nodes'][identity]['type'],None,connection) if not held.get(key)]
    def put_between(self,identity,connection,before):
        """A node let go on a wire, connected into it, as one step to undo with its move (before: the graph as that began). Whether it was."""
        if not self.wire_through(identity,self.fits_wire(identity,connection),None,connection):return False
        self.remember(before);self.rebuild();self.select([identity]);self.info.setText('Connected in between.');return True
    def duplicate(self):
        chosen=self.selected_nodes()
        if not chosen:return
        self.commit_inputs();before=copy.deepcopy(self.graph);made=[]
        for identity in chosen:
            copied=copy.deepcopy(self.graph['nodes'][identity]);x,y=copied.get('position',[0,0])
            copied['position']=[x+2*GRID,y+2*GRID]
            new='node_'+uuid.uuid4().hex[:12];self.graph['nodes'][new]=copied;made.append(new)
        try:self.validate_draft()
        except ValueError as exc:self.graph=before;self.error(exc);return
        self.remember(before);self.rebuild();self.canvas.clearSelection()
        for identity in made:self.items[identity].setSelected(True)
    def save_preset(self,whole):
        """Keep the selected nodes, or all of the graph, as a preset of its own for any scene."""
        self.commit_inputs();chosen=None if whole else self.selected_nodes()
        if not whole and not chosen:self.error('Select the nodes to save first.');return
        # Where it goes, chosen in a save dialog that opens in the presets folder (the user, 2026-12-09: "it's not clear
        # where the .json files get saved"); its name is the file's. Saved there, it is listed in Load Preset; saved
        # elsewhere, Load Preset's Browse finds it. The dialog asks before replacing a file.
        start=str(node_presets.folder()/('Selected Nodes.json' if chosen else 'Network.json'))
        try:node_presets.folder().mkdir(parents=True,exist_ok=True)
        except OSError:pass
        path,_=QtWidgets.QFileDialog.getSaveFileName(self,'Save Preset',start,'Graph presets (*.json)')
        if not path:return
        if not path.lower().endswith('.json'):path+='.json'
        import pathlib
        name=pathlib.Path(path).stem
        try:node_presets.save(name,node_presets.capture(self.graph,chosen),path)
        except (OSError,ValueError) as exc:self.error(exc);return
        self.info.setText('Saved preset %s to %s'%(name,path))
    def chosen_preset(self,title,browsing=True):
        """Ask which preset; (name, path), or None. browsing: a file anywhere may be chosen too (Load, not Delete)."""
        rows=node_presets.listed()
        if not rows and not browsing:self.info.setText('No presets in %s.'%node_presets.folder());return None
        browse='Browse for a file...'
        labels=['%s (%s)'%(name,node_presets.LABELS[kind]) for name,kind,_ in rows]+([browse] if browsing else [])
        label,ok=QtWidgets.QInputDialog.getItem(self,title,'Preset (from %s)'%node_presets.folder(),labels,0,False)
        if not ok:return None
        if label!=browse:return rows[labels.index(label)][::2]
        # A preset kept anywhere else: chosen in an open dialog, starting in the presets folder.
        path,_=QtWidgets.QFileDialog.getOpenFileName(self,title,str(node_presets.folder()),'Graph presets (*.json)')
        if not path:return None
        import pathlib
        return pathlib.Path(path).stem,pathlib.Path(path)
    def load_preset(self):
        """Add a preset's nodes where the view is, or with a whole network, put it in the graph's place. One undoable step."""
        chosen=self.chosen_preset('Load Preset')
        if chosen is None:return
        self.commit_inputs();name,path=chosen
        try:preset=node_presets.read(path)
        except (OSError,ValueError) as exc:self.error(exc);return
        replace=False
        if preset['kind']==node_presets.NETWORK:
            dialog=QtWidgets.QMessageBox(QtWidgets.QMessageBox.Question,'Load Preset',name+' is a whole network.',parent=self)
            replacing=dialog.addButton('Replace This Graph',QtWidgets.QMessageBox.AcceptRole)
            adding=dialog.addButton('Add Its Nodes',QtWidgets.QMessageBox.AcceptRole)
            dialog.addButton(QtWidgets.QMessageBox.Cancel);dialog.exec_()
            if dialog.clickedButton() not in (replacing,adding):return
            replace=dialog.clickedButton()==replacing
        before=copy.deepcopy(self.graph);made=[]
        try:
            if replace:self.graph=node_presets.network_of(preset)
            else:
                centre=self.view.mapToScene(self.view.viewport().rect().center())
                made=node_presets.added_to(self.graph,preset,(centre.x(),centre.y()))
            self.validate_draft()
        except (ValueError,KeyError,TypeError) as exc:self.graph=before;self.error('This preset cannot be loaded: '+str(exc));return
        self.remember(before);self.rebuild();self.canvas.clearSelection()
        for identity in made:self.items[identity].setSelected(True)
        if replace:self.frame(everything=True)
        self.info.setText('Loaded preset '+name)
    def delete_preset(self):
        chosen=self.chosen_preset('Delete Preset',browsing=False)
        if chosen is None:return
        name,path=chosen
        if QtWidgets.QMessageBox.question(self,'Delete Preset','Delete the preset '+name+'? This cannot be undone.')!=QtWidgets.QMessageBox.Yes:return
        try:path.unlink()
        except OSError as exc:self.error(exc);return
        self.info.setText('Deleted preset '+name)
    def focus_socket(self,identity,key):
        self.canvas.clearSelection();self.items[identity].setSelected(True)
        if key is not None:self.selected_input=(identity,key);self.info.setText('Selected input: '+key+'. Drag a wire here or add a compatible node with Auto-connect enabled.')
    def validate_draft(self):
        draft=copy.deepcopy(self.graph);index=self.layers.currentData()
        if index is not None and index>=0:draft['overrides'][index]['enabled']=True
        return nodes.validate(draft)
    def can_connect(self,source,identity,key):
        before=copy.deepcopy(self.graph)
        try:self.target(identity).setdefault('inputs',{})[key]=source;self.validate_draft();return True
        except (ValueError,KeyError,TypeError):return False
        finally:self.graph=before
    def connect_nodes(self,source,identity,key):
        before=copy.deepcopy(self.graph)
        try:
            self.target(identity).setdefault('inputs',{})[key]=source
            self.validate_draft();self.remember(before);self.rebuild();self.info.setText('Connected to '+key)
        except (ValueError,KeyError) as exc:self.graph=before;self.error(exc)
    def unlink(self,identity,key):
        before=copy.deepcopy(self.graph)
        try:
            target=self.target(identity)
            if self.layers.currentData()<0:target.setdefault('inputs',{}).pop(key,None)
            else:target.setdefault('inputs',{})[key]=None
            self.validate_draft();self.remember(before);self.rebuild()
        except ValueError as exc:self.graph=before;self.error(exc)
    def node_size(self,kind,pictured=False):
        """The width and height a new node of a kind is drawn at; pictured, with the picture beneath its inputs, where they are on."""
        ports=sum(1 for key in nodes.specs(kind) if nodes.connectable(kind,key))
        shown=ports if self.show_all.isChecked() else min(ports,SHOWN)
        from .node_previews import SIZE
        return WIDTH,HEADER+shown*ROW+(ROW if shown<ports else 0)+8+(SIZE+8 if pictured and self.previews.enabled() else 0)
    def in_view(self,width,height):
        """The part of the canvas in view, and a function that keeps the place (x, y) of something of this size within it."""
        visible=self.view.mapToScene(self.view.viewport().rect()).boundingRect()
        def clamp(x,y):
            return QtCore.QPointF(max(visible.left(),min(x,visible.right()-width)) if visible.width()>=width else visible.center().x()-width/2,
                                 max(visible.top(),min(y,visible.bottom()-height)) if visible.height()>=height else visible.center().y()-height/2)
        return visible,clamp
    def free_place(self,places,width,height):
        """The first of these places where something of this size covers no node, or the one where it covers the least of them;
        on the grid, where nodes snap to it."""
        taken=[item.sceneBoundingRect().adjusted(-12,-12,12,12).getRect() for item in self.items.values()]
        def overlap(place):
            left,top=place.x(),place.y()
            return sum(max(0,min(left+width,x+across)-max(left,x))*max(0,min(top+height,y+down)-max(top,y)) for x,y,across,down in taken)
        best=None
        for place in places:
            covered=overlap(place)
            if best is None or covered<best[0]:best=(covered,place)
            if not covered:break
        place=best[1]
        return QtCore.QPointF(round(place.x()/GRID)*GRID,round(place.y()/GRID)*GRID) if self.snap.isChecked() else place
    def new_node(self,kind,place,**values):
        """Put a node in the graph, with what its kind starts with and these values over it; its identity. The step to undo is
        the caller's."""
        defaults=node_defaults.parameters(kind)
        if kind in ('RampMap','GradientMap'):
            # MoonRay's own default lays these out in the camera's space, where they slide over
            # the surface as the camera moves; a new one starts fixed to the object instead.
            defaults=dict(defaults,space=nodes.SPACE_OBJECT)
        identity='node_'+uuid.uuid4().hex[:12]
        self.graph['nodes'][identity]={'type':kind,'parameters':dict(defaults,**values),'inputs':{},'position':[place.x(),place.y()]}
        return identity
    def add(self,connect=False):
        self.commit_inputs()
        kind=self.kinds.currentText()
        if kind not in nodes.kinds():self.error('Choose a supported node from the search results');return
        before=copy.deepcopy(self.graph)
        width,height=self.node_size(kind);visible,clamp=self.in_view(width,height)
        point=self.add_at or visible.center();self.add_at=None
        places=[clamp(point.x()-width/2,point.y()-height/2)]
        for row in range(5):
            for column in range(5):
                places.append(clamp(visible.left()+column*max(0,visible.width()-width)/4,
                                    visible.top()+row*max(0,visible.height()-height)/4))
        # Search only the visible area. Crowded views may overlap, never jump offscreen.
        try:identity=self.new_node(kind,self.free_place(places,width,height))
        except ValueError as exc:self.error('Cannot initialize node defaults: '+str(exc));return
        unconnected=copy.deepcopy(self.graph)
        if (connect or self.auto_connect.isChecked()) and self.selected_input:
            target,key=self.selected_input
            if target in self.graph['nodes']:
                try:
                    self.target(target).setdefault('inputs',{})[key]=identity;self.validate_draft()
                except (ValueError,KeyError) as exc:
                    self.graph=unconnected;self.info.setText('Node added without a connection: '+str(exc))
        self.remember(before);self.rebuild();self.canvas.clearSelection();self.items[identity].setSelected(True)
    def browse_image(self):
        identity=self.selected()
        if not identity:self.error('Select a texture node first');return
        kind=self.graph['nodes'][identity]['type'];schema=nodes.specs(kind)
        filenames=[key for key,spec in schema.items() if file_parameter(spec)]
        if not filenames:self.error('This node has no file input');return
        key=filenames[0]
        if len(filenames)>1:
            key,ok=QtWidgets.QInputDialog.getItem(self,'File input','Input',filenames,0,False)
            if not ok:return
        self.choose_node_file(identity,key)
    def property_menu(self,point):
        row=self.table.rowAt(point.y());identity=self.selected()
        if row<0 or not identity or row in getattr(self,'group_rows',{}):return
        self.table.setCurrentCell(row,1)
        key=key_of(self.table,row);spec=nodes.specs(self.graph['nodes'][identity]['type'])[key]
        if spec['type']=='SceneObject*':return
        menu=QtWidgets.QMenu(self)
        for label,what in ([('Browse Files...','browse')] if file_parameter(spec) else [])+[('Reset to Default','reset')]:
            action=QtWidgets.QAction(label,menu);action.setData(what);menu.addAction(action)
        self.offer_spread(menu,identity,key)
        action=self.chosen(menu,self.table.viewport().mapToGlobal(point))
        what=action.data() if action is not None else None
        if what=='browse':self.choose_node_file(identity,key)
        elif what=='reset':self.reset_input()
        elif what in ('all','empty'):self.spread_file(identity,key,what=='empty')
    def chosen(self,menu,at):
        """A menu opened, and what was chosen in it."""
        return menu.exec_(at)
    @QtCore.Slot(str,str,object,object)
    def file_menu(self,identity,key,menu,at):
        """A file's field right-clicked: the menu of its text, and the node's other image fields."""
        self.offer_spread(menu,identity,key)
        action=self.chosen(menu,at)
        what=action.data() if action is not None else None
        menu.deleteLater()
        # (The property list is made anew: this field's own menu ends first.)
        if what in ('all','empty'):QtCore.QTimer.singleShot(0,lambda:self.spread_file(identity,key,what=='empty'))
    def other_files(self,identity,key):
        """(a file field's file, the node's other file fields as [(key, its file)]), as the graph draws them. No other: ('', [])."""
        node=nodes.drawn_nodes(self.graph).get(identity)
        if node is None:return '',[]
        specs=nodes.specs(node['type']);held=node.get('parameters',{})
        if key not in specs or not file_parameter(specs[key]) or specs[key]['type']!='String':return '',[]
        def file(name):return str(held.get(name,node_defaults.value(specs[name])) or '')
        return file(key),[(name,file(name)) for name in specs if name!=key and file_parameter(specs[name]) and specs[name]['type']=='String']
    def offer_spread(self,menu,identity,key):
        """A file field's menu on a node with others: its file for all of them, or for those with none (the user, 2026-12-30: "a
        right click context menu if a user wishes to distribute the same file path to the rest of the image fields")."""
        path,others=self.other_files(identity,key)
        if not others:return
        empty=[name for name,held in others if not held]
        if menu.actions():menu.addSeparator()
        name=os.path.basename(path.replace('\\','/'))
        for label,what,on in (('Use This Image in All Image Fields','all',any(held!=path for _,held in others)),
                              ('Use This Image in the %d Empty Fields'%len(empty) if len(empty)!=1 else 'Use This Image in the Empty Field','empty',0<len(empty)<len(others))):
            if what=='empty' and not on:continue
            action=QtWidgets.QAction(label,menu);action.setData(what);action.setEnabled(bool(path) and on);menu.addAction(action)
            action.setToolTip(name if path else 'Choose an image in this field first.')
        menu.setToolTipsVisible(True)
    def spread_file(self,identity,key,empty=False):
        """A file field's file put in the node's other image fields too, all of them or those with none, as one step to undo; how
        many took it."""
        self.commit_inputs()
        path,others=self.other_files(identity,key)
        names=[name for name,held in others if held!=path and (not empty or not held)]
        if not path or not names:return 0
        before=copy.deepcopy(self.graph)
        try:
            target=self.target(identity)
            for name in names:
                target.setdefault('parameters',{})[name]=path
                target.setdefault('inputs',{}).pop(name,None)
            self.validate_draft();self.remember(before);self.rebuild()
        except (ValueError,TypeError) as exc:self.graph=before;self.error(exc);return 0
        self.say('%s used in %d more image field%s'%(os.path.basename(path.replace('\\','/')),len(names),'' if len(names)==1 else 's'))
        return len(names)
    def check_assets(self):
        self.commit_inputs()
        from .textures import source_tiles
        missing=[];checked=0
        graph=nodes.effective(self.graph)
        for identity,node in graph['nodes'].items():
            for key,spec in nodes.specs(node['type']).items():
                if not file_parameter(spec):continue
                value=node.get('parameters',{}).get(key,node_defaults.start(node['type'],key,spec))
                for path in value if isinstance(value,list) else [value]:
                    if not path:continue
                    checked+=1
                    try:exists=bool(source_tiles(path))
                    except (OSError,ValueError):exists=False
                    if not exists:missing.append(node.get('label',node['type'])+' / '+key+': '+path)
        dialog=QtWidgets.QMessageBox(self)
        dialog.setWindowTitle('Graph asset files')
        dialog.setIcon(QtWidgets.QMessageBox.Warning if missing else QtWidgets.QMessageBox.Information)
        dialog.setText(str(len(missing))+' missing file inputs out of '+str(checked)+'.' if missing else 'All '+str(checked)+' assigned file inputs were found.')
        dialog.setInformativeText('Checks the current graph and enabled overrides, including UDIM tiles. External referenced materials are not included.')
        if missing:dialog.setDetailedText('\n'.join(missing))
        dialog.exec_()
    def reset_input(self):
        self.commit_inputs()
        identity=self.selected();row=self.table.currentRow()
        if not identity or row<0 or row in getattr(self,'group_rows',{}):return
        key=key_of(self.table,row);before=copy.deepcopy(self.graph)
        try:
            target=self.target(identity);target.setdefault('parameters',{}).pop(key,None);target.setdefault('inputs',{}).pop(key,None)
            self.validate_draft();self.remember(before);self.rebuild()
        except ValueError as exc:self.graph=before;self.error(exc)
    def filter_properties(self,*args):
        query=self.property_search.text().casefold()
        # A search reaching a folded group's row made without its field: filled again, with those it reaches.
        if query and not self.busy and any(query in searched for searched in getattr(self,'lazy_rows',{}).values()):
            self.inspect();return
        hidden=getattr(self,'hidden_rows',set());headers=getattr(self,'group_rows',{});groups=getattr(self,'row_groups',{})
        folded=self.folded_groups()
        matched=set()
        for row in range(self.table.rowCount()):
            if row in headers:continue
            match=query in (self.table.item(row,0).text()+' '+key_of(self.table,row)).casefold()
            if match and row not in hidden:matched.add(groups.get(row))
            # Searching shows what matches even in a folded group; otherwise a folded group's rows are put away.
            self.table.setRowHidden(row,row in hidden or not match or (not query and groups.get(row) in folded))
        # A group with no row of its own to show (its inputs are connections only) has no header either.
        present={groups[row] for row in range(self.table.rowCount()) if row in groups and row not in headers and row not in hidden}
        for row,group in headers.items():
            self.table.setRowHidden(row,group not in present or (bool(query) and group not in matched))
            opened=group not in folded or bool(query)
            self.table.item(row,0).setText(('\u25be ' if opened else '\u25b8 ')+group);editor_style.unfold(self.table.cellWidget(row,0),opened)
    def folded_groups(self):
        """The groups of the selected node's kind that are folded away, as last left: kept for each kind of node."""
        identity=self.selected()
        if not identity or identity not in self.graph['nodes']:return set()
        kind=self.graph['nodes'][identity]['type']
        settings=QtCore.QSettings('MoonRayForModo','GraphEditor')
        if not settings.contains('folded/'+kind):
            # A kind never folded or unfolded yet starts with only its Diffuse and Specular groups open (its first where it
            # has neither): told from the kind's own groups, so that it is known before the list has a row (fill_properties
            # builds by it).
            return default_folds(kind)
        held=settings.value('folded/'+kind,'') or ''
        folded={name for name in str(held).split('|') if name}
        # Never every group folded away: the first stays open, or the list showed nothing but its headers.
        groups=list(dict.fromkeys(group for _,(group,) in grouped(kind) if group is not None))
        if groups and set(groups)<=folded:folded.discard(groups[0])
        return folded
    def fold_group(self,row,column=0):
        """A group's header was clicked: its rows are put away, or brought back."""
        group=getattr(self,'group_rows',{}).get(row)
        identity=self.selected()
        if group is None or not identity:return
        folded=self.folded_groups();folded^={group}
        QtCore.QSettings('MoonRayForModo','GraphEditor').setValue('folded/'+self.graph['nodes'][identity]['type'],'|'.join(sorted(folded)))
        # A group folded when the list was filled has its rows without their fields (fill_properties): opened, the list is
        # filled again, with them.
        # The list stays where it was scrolled to, the group's header where it was clicked: filled again, it went back to
        # the top.
        bar=self.table.verticalScrollBar();kept=bar.value()
        if group not in folded and group in getattr(self,'lazy_groups',set()):
            self.inspect()
        else:self.filter_properties()
        bar.setValue(min(kept,bar.maximum()))
        QtCore.QTimer.singleShot(0,lambda:bar.setValue(min(kept,bar.maximum())))
    def group_header(self,group):
        """A row naming a group of properties, across the table, that folds the group away when clicked."""
        row=self.table.rowCount();self.table.insertRow(row)
        item=QtWidgets.QTableWidgetItem('\u25be '+group);item.setData(QtCore.Qt.UserRole,'');item.setFlags(QtCore.Qt.ItemIsEnabled)
        item.setToolTip('Click to fold or unfold the %s properties'%group)
        self.table.setItem(row,0,item);self.table.setSpan(row,0,1,2);self.group_rows[row]=group
        # Over it a band of its own ground, the group's name in the lightest text: a grey read poorly against the rows (a tester).
        self.table.setCellWidget(row,0,editor_style.heading(group))
    def edit_ramp(self,identity,key):
        """Open the ramp editor on a ramp's three lists, and write them back together."""
        from .ramp_editor import RampDialog
        if identity not in self.graph['nodes']:return
        self.commit_inputs()
        kind=self.graph['nodes'][identity]['type'];schema=nodes.specs(kind)
        group=ramp_groups(schema).get(key)
        if group is None:return
        title,keys=group[0],group[1:]
        node=nodes.drawn_nodes(self.graph)[identity]
        held=[node.get('parameters',{}).get(k,node_defaults.value(schema[k])) or [] for k in keys]
        if len({len(v) for v in held})!=1:held=[[],[],[]]
        dialog=RampDialog(kind+': '+title,held[0],held[1],held[2],schema[keys[1]]['type']=='RgbVector',self)
        if dialog.exec_()==QtWidgets.QDialog.Accepted:self.set_ramp(identity,key,*dialog.result())
    def set_ramp(self,identity,key,positions,values,modes):
        """Write a ramp's three lists as one change, so that they never disagree in length."""
        schema=nodes.specs(self.graph['nodes'][identity]['type']);keys=ramp_groups(schema)[key][1:]
        before=copy.deepcopy(self.graph)
        try:
            target=self.target(identity)
            for k,value in zip(keys,(positions,values,modes)):
                target.setdefault('parameters',{})[k]=shader_library.typed(value,schema[k])
                target.setdefault('inputs',{}).pop(k,None)
            self.validate_draft();self.remember(before);self.edges();self.inspect()
        except (ValueError,TypeError,KeyError) as exc:
            self.graph=before;self.info.setText(str(exc))
    def remove(self):
        chosen=self.selected_nodes()
        if not chosen: return
        if self.graph['root'] in chosen:
            if len(chosen)==1:self.error('Choose another output before deleting this node');return
            chosen=[identity for identity in chosen if identity!=self.graph['root']]
            self.info.setText('The output node was kept.')
        self.remove_nodes(chosen)
    def used_nodes(self):
        """The nodes the material renders with: the output's and the displacement's, and all that feeds them, through any
        override layer's wires too."""
        wires={}
        for identity,node in self.graph['nodes'].items():wires.setdefault(identity,set()).update(v for v in node.get('inputs',{}).values() if v)
        for layer in self.graph.get('overrides',[]):
            wires.setdefault(layer.get('node'),set()).update(v for v in layer.get('inputs',{}).values() if v)
        used=set();stack=[n for n in (self.graph.get('root'),self.graph.get('displacement')) if n]
        while stack:
            identity=stack.pop()
            if identity in used or identity not in self.graph['nodes']:continue
            used.add(identity);stack.extend(wires.get(identity,()))
        return used
    def loose_network(self,identity):
        """The nodes wired, either way, to this one that the material does not render with (used_nodes): a network of its
        own beside the material's, such as a material left over after another was set as the output. None where the
        node is one the material uses."""
        used=self.used_nodes()
        if identity in used or identity not in self.graph['nodes']:return None
        neighbours={}
        for source,node in self.graph['nodes'].items():
            for target in node.get('inputs',{}).values():
                if target in self.graph['nodes']:
                    neighbours.setdefault(source,set()).add(target);neighbours.setdefault(target,set()).add(source)
        found=set();stack=[identity]
        while stack:
            current=stack.pop()
            if current in found or current in used:continue
            found.add(current);stack.extend(neighbours.get(current,()))
        return found
    def remove_network(self,identity=None):
        """Remove the loose network a node belongs to (loose_network), once asked: never the material's own."""
        if not isinstance(identity,str):identity=self.selected()
        if not identity:self.error('Select a node of the network to remove');return
        network=self.loose_network(identity)
        if not network:
            self.error('This node is part of the material\'s own network: it feeds the material output. Remove a network that is beside it, or delete nodes one by one.');return
        named=', '.join(sorted({self.graph['nodes'][n].get('label',self.graph['nodes'][n]['type']) for n in network})[:4])
        asked=QtWidgets.QMessageBox.question(self,'Remove Network','Remove this network of %d node%s (%s)? The material output does not use it.%s'%(
            len(network),'' if len(network)==1 else 's',named,' Ctrl+Z undoes it.'),QtWidgets.QMessageBox.Yes|QtWidgets.QMessageBox.Cancel,QtWidgets.QMessageBox.Cancel)
        if asked!=QtWidgets.QMessageBox.Yes:return
        self.remove_nodes(sorted(network))
        self.info.setText('Removed a network of %d node%s.'%(len(network),'' if len(network)==1 else 's'))
    def remove_material_network(self):
        """Remove another material's whole network, once asked. Not this window's own, and only while the scene has more
        than one: a material with a graph goes back to Modo's own material; one added from Add Layer, which is MoonRay's by
        its type, is deleted from the Shader Tree."""
        import modo
        others=[(label,item) for label,item in graph_materials() if item.id!=self.item.id]
        if not others:self.error('This is the scene\'s only node network: there is none other to remove.');return
        labels=[label for label,_ in others]
        label,ok=QtWidgets.QInputDialog.getItem(self,'Remove Network','The node network to remove:',labels,0,False)
        if not ok:return
        item=others[labels.index(label)][1]
        layer=item.type!='advancedMaterial'
        words=('Remove %s? It is a MoonRay material layer, so the layer is deleted from the Shader Tree.' if layer else
               'Remove the node network of %s? The material stays, as Modo\'s own material.')%item.name
        asked=QtWidgets.QMessageBox.question(self,'Remove Network',words+' Ctrl+Z in Modo undoes it.',QtWidgets.QMessageBox.Yes|QtWidgets.QMessageBox.Cancel,QtWidgets.QMessageBox.Cancel)
        if asked!=QtWidgets.QMessageBox.Yes:return
        from shiboken2 import isValid
        held=_open.get((item.id,False))
        if held is not None and isValid(held):held.reject()
        try:
            if layer:
                lx.eval('select.item {%s} set'%item.id)
                try:lx.eval('texture.delete')
                except RuntimeError:lx.eval('item.delete')
            else:
                settings=properties.read(item)
                settings.pop('node_graph',None);settings.update(moonshine_override=False,node_override=False)
                lx.eval('moonray.material.applyGraph {%s} %s'%(item.id,properties.encode(settings)))
        except (RuntimeError,LookupError) as exc:
            self.error('Could not remove the network: '+str(exc));return
        self.fill_materials()
        self.info.setText('Removed the node network of %s.'%label)
    def remove_nodes(self,chosen):
        """Delete these nodes, the wires to them and override layers on them, as one step to undo."""
        before=copy.deepcopy(self.graph)
        for identity in chosen:
            self.graph['nodes'].pop(identity);self.expanded.discard(identity)
            if self.graph.get('displacement')==identity:self.graph.pop('displacement')
        for node in self.graph['nodes'].values(): node['inputs']={k:v for k,v in node.get('inputs',{}).items() if v not in chosen}
        self.graph['overrides']=[v for v in self.graph.get('overrides',[]) if v['node'] not in chosen]
        for layer in self.graph['overrides']: layer['inputs']={k:v for k,v in layer.get('inputs',{}).items() if v not in chosen}
        self.remember(before);self.rebuild()
    def output(self,identity=None):
        self.commit_inputs()
        if not isinstance(identity,str):identity=self.selected()
        if identity and nodes.category(self.graph['nodes'][identity]['type'])=='material':
            before=copy.deepcopy(self.graph);self.graph['root']=identity;self.remember(before);self.rebuild()
        else: self.error('Select a surface material node')
    def displacement_output(self):
        identity=self.selected()
        if identity and self.graph['nodes'][identity]['type']=='ocean':
            # An Ocean node is a vector texture: it displaces through a Vector Displacement, made here and wired to it as
            # the output, or taken off again where one already is.
            before=copy.deepcopy(self.graph);members=self.graph['nodes']
            current=members.get(self.graph.get('displacement')) or {}
            if self.graph.get('displacement')==identity or (current.get('type')=='VectorDisplacement' and (current.get('inputs') or {}).get('vector')==identity):
                self.graph.pop('displacement')
            else:
                fed=next((key for key,node in members.items() if node.get('type')=='VectorDisplacement' and (node.get('inputs') or {}).get('vector')==identity),None)
                if fed is None:
                    fed='node_'+uuid.uuid4().hex[:12];x,y=(members[identity].get('position') or [0,0])[:2]
                    members[fed]={'type':'VectorDisplacement','parameters':node_defaults.parameters('VectorDisplacement'),
                                  'inputs':{'vector':identity},'position':[x+WIDTH+60,y]}
                self.graph['displacement']=fed
            self.remember(before);self.rebuild();return
        if identity and nodes.category(self.graph['nodes'][identity]['type'])=='displacement':
            before=copy.deepcopy(self.graph)
            if self.graph.get('displacement')==identity:self.graph.pop('displacement')
            else:self.graph['displacement']=identity
            self.remember(before);self.rebuild()
        else:self.error('Select a scalar, vector or combined displacement node, or an Ocean node. Click again to detach it.')

    def unlink_override(self,identity,target,key):
        """After a value is typed, dragged or picked: a node's connection to that input stays (the connection gives the
        value, the number greyed out beside it is kept for when it is disconnected); an override's own input for it is
        dropped, as the override now gives a value."""
        if target is not self.graph['nodes'].get(identity):target.setdefault('inputs',{}).pop(key,None)
    def target(self,identity):
        index=self.layers.currentData()
        if index is None or index<0: return self.graph['nodes'][identity]
        layer=self.graph['overrides'][index]
        if layer['node']!=identity: raise ValueError('This override targets another node. Select its node or create another override.')
        return layer
    def socket(self,identity,key):
        if key is None: self.pending=identity;self.info.setText('Select an input to connect.');return
        if self.pending is None: return
        source=self.pending;self.pending=None;self.connect_nodes(source,identity,key)
    def connect_selected(self):
        target=self.selected()
        if not target: return
        kind=self.graph['nodes'][target]['type'];ports=[key for key in nodes.specs(kind) if nodes.connectable(kind,key)]
        if not ports: return
        port,ok=QtWidgets.QInputDialog.getItem(self,'Connect','Input',ports,0,False)
        if not ok: return
        sources=[key for key in self.graph['nodes'] if key!=target]
        if not sources: return
        labels=[key+' — '+self.graph['nodes'][key]['type'] for key in sources]
        label,ok=QtWidgets.QInputDialog.getItem(self,'Connect','Source',labels,0,False)
        if ok: self.pending=sources[labels.index(label)];self.socket(target,port)
    def disconnect(self):
        identity=self.selected()
        if not identity: return
        keys=list(nodes.drawn_nodes(self.graph)[identity].get('inputs',{}))
        if not keys: return
        key,ok=QtWidgets.QInputDialog.getItem(self,'Disconnect','Input',keys,0,False)
        if ok:self.unlink(identity,key)
    def selection_changed(self):
        """The selection has changed. Filling the list of properties takes a large material a second, which is not to be had in
        the middle of a click or a marquee: with the button down on the canvas it waits for the button to come up."""
        if self.view.holding:self.inspect_waiting=True
        else:self.inspect()

    def selection_settled(self):
        """The button has come up: the list is filled from just after, once the picture has shown what was selected, a little at
        a time so that the window keeps answering."""
        if self.inspect_waiting:QtCore.QTimer.singleShot(10,self.inspect_now_waited)

    def inspect_now_waited(self):
        from shiboken2 import isValid
        if isValid(self) and self.inspect_waiting and not self.view.holding and not self.busy:
            self.inspect_waiting=False;self.fill_job=self.fill_properties();self.fill_slice()

    def fill_slice(self):
        """Some rows of the list, for no more than a few milliseconds, then back to the window. A list being filled gives way to
        anything that fills it again; with the button down on the canvas it waits."""
        from shiboken2 import isValid
        if not isValid(self) or self.fill_job is None:return
        if self.view.holding:
            QtCore.QTimer.singleShot(30,self.fill_slice);return
        import time
        job=self.fill_job;ending=time.perf_counter()+FILL_SLICE;self.busy=True
        try:
            while time.perf_counter()<ending:next(job)
        except StopIteration:
            self.fill_job=None;return
        except Exception:
            self.fill_job=None;self.busy=False;raise
        self.busy=False;self.filter_properties()
        QtCore.QTimer.singleShot(0,self.fill_slice)

    def inspect(self,*args):
        if self.busy: return
        self.inspect_waiting=False;self.fill_job=None
        # A row that cannot be made no longer leaves the editor busy for good (no edit taken, no wire following its
        # node): it is said, and the rest of the editor goes on.
        try:
            for _ in self.fill_properties():pass
        except Exception as exc:
            self.busy=False
            from .preview_diagnostics import record
            record('Graph editor properties failed: %r'%(exc,))
            self.info.setText('The properties could not all be listed: %s'%exc)

    def fill_properties(self):
        """Fills the list of properties, as a generator that stops after each row (fill_slice)."""
        self.busy=True;self.numeric_fields=[];self.table.setRowCount(0);identity=self.selected()
        # With no node chosen, the material's own controls: what its MaterialX file named for adjusting.
        controls=[] if identity else [c for c in self.graph.get('controls',[]) if c.get('node') in self.graph['nodes'] and c.get('key') in nodes.specs(self.graph['nodes'][c['node']]['type'])]
        self.property_title.setText(self.graph['nodes'][identity].get('label',nodes.title(self.graph['nodes'][identity]['type'])) if identity else 'Material Controls' if controls else 'Properties')
        listed=bool(identity or controls)
        for widget,shown in ((self.table,listed),(self.property_search,listed),(self.property_help,listed),(self.property_hint,not listed)):widget.setVisible(shown)
        self.property_help.setText('Point at a property to read what it does.')
        self.hidden_rows=set();self.group_rows={};self.row_groups={}
        # The rows of a group folded away are made without their fields, which are most of what filling the list takes
        # (a DwaBaseMaterial's hundred and more, a second or so): a label and the value as text, put away. Opened, or
        # reached by a search, the list is filled again with them (fold_group, filter_properties).
        lazy=set() if not identity else self.folded_groups()
        query=self.property_search.text().strip().casefold()
        # The text each such row is searched by, so that a search builds only the rows it reaches (filter_properties).
        self.lazy_groups=set();self.lazy_rows={}
        if listed:
            effective=nodes.drawn_nodes(self.graph)
            rows=grouped(effective[identity]['type']) if identity else [(c['node'],c['key'],c.get('label'),c.get('kind')=='number') for c in controls]
            if identity:rows=[(identity,key,group,False) for key,group in rows]
            shown_group=None
            for identity,key,title,single in rows:
                yield
                if identity is not None and isinstance(title,tuple):
                    # A node's row carries its group: a header goes in front of the first of each.
                    group=title[0];title=None
                    if group is not None and group!=shown_group:
                        shown_group=group;self.group_header(group)
                    self.row_groups[self.table.rowCount()]=group
                node=effective[identity];spec=nodes.specs(node['type'])[key]
                group_now=self.row_groups.get(self.table.rowCount())
                searched=(nodes.setting_label(node['type'],key)+' '+key.replace('_',' ')+' '+key).casefold()
                if group_now in lazy and not (query and query in searched) and not (spec['type']=='SceneObject*' and spec.get('interface') not in ('INTERFACE_CAMERA','INTERFACE_NODE')):
                    row=self.table.rowCount();self.table.insertRow(row)
                    label=QtWidgets.QTableWidgetItem(nodes.setting_label(node['type'],key));label.setData(QtCore.Qt.UserRole,key);label.setFlags(label.flags() & ~QtCore.Qt.ItemIsEditable)
                    value=node.get('parameters',{}).get(key) if spec['type']=='SceneObject*' else node.get('parameters',{}).get(key,node_defaults.start(node['type'],key,spec))
                    self.table.setItem(row,0,label);self.table.setItem(row,1,QtWidgets.QTableWidgetItem('' if value is None else json.dumps(value)))
                    self.lazy_groups.add(group_now);self.lazy_rows[row]=searched
                    continue
                # A control is a row of its own, never one of a ramp's three lists.
                ramps=ramp_groups(nodes.specs(node['type'])) if title is None else {}
                members={member:group for group in ramps.values() for member in group[1:]}
                if spec['type']=='SceneObject*':
                    if spec.get('interface') in ('INTERFACE_CAMERA','INTERFACE_NODE'):
                        import modo
                        row=self.table.rowCount();self.table.insertRow(row)
                        label=QtWidgets.QTableWidgetItem(nodes.setting_label(node['type'],key));label.setData(QtCore.Qt.UserRole,key);label.setFlags(label.flags() & ~QtCore.Qt.ItemIsEditable)
                        self.table.setItem(row,0,label)
                        pick=editor_style.roomy(QtWidgets.QComboBox());pick.addItem('None',None)
                        for item in sorted(modo.Scene().items('camera' if spec.get('interface')=='INTERFACE_CAMERA' else 'locator'),key=lambda i:i.name.casefold()):pick.addItem(item.name,item.id)
                        chosen=node.get('parameters',{}).get(key) or {};pick.setCurrentIndex(max(0,pick.findData(chosen.get('item'))));self.table.setCellWidget(row,1,pick)
                        tint_value(pick,chosen or None,spec,node['type'],key)
                        pick.currentIndexChanged.connect(lambda _index,n=identity,k=key,w=pick:self.scene_reference(n,k,w.currentData()))
                    continue
                row=self.table.rowCount();self.table.insertRow(row)
                label=QtWidgets.QTableWidgetItem(nodes.setting_label(node['type'],key));label.setData(QtCore.Qt.UserRole,key);label.setFlags(label.flags() & ~QtCore.Qt.ItemIsEditable)
                if title:label.setText(title)
                inherited=key not in node.get('parameters',{})
                value=node.get('parameters',{}).get(key,node_defaults.start(node['type'],key,spec))
                cell=QtWidgets.QTableWidgetItem('' if value is None else json.dumps(value))
                if key in node.get('inputs',{}):label.setForeground(QtGui.QBrush(QtGui.QColor(editor_style.WIRED)));label.setToolTip('Connected from '+node['inputs'][key]+': the connection gives the value, so the number is greyed out; it is used again once disconnected')
                if inherited:
                    font=cell.font();font.setItalic(True);cell.setFont(font)
                cell.setToolTip(str(spec.get('comment',''))+' Default: '+str(spec.get('default',spec.get('default_value',''))))
                limits=[str(spec[k]) for k in ('min','max') if k in spec]
                if limits:
                    cell.setToolTip(cell.toolTip()+' Allowed range: '+str(spec.get('min','unbounded'))+' to '+str(spec.get('max','unbounded')))
                if file_parameter(spec):
                    cell.setToolTip(cell.toolTip()+' Click to browse for a file. Press F2 to type or paste a path, including <UDIM> patterns.')
                    # A UDIM set says so beside its name, with its tiles (or that none are found).
                    from .graph_images import udim_words
                    said=udim_words(value) if isinstance(value,str) else None
                    if said:label.setText(label.text()+' · '+said);label.setToolTip(said);cell.setToolTip(said+'. '+cell.toolTip())
                self.table.setItem(row,0,label);self.table.setItem(row,1,cell)
                self.table.itemDelegateForColumn(1).decorate(cell,spec,value)
                layer=self.layers.currentData() if self.layers.currentData() is not None else -1
                connected=key in node.get('inputs',{})
                if key in members:
                    title,positions_key,values_key,blends_key=members[key]
                    if key!=positions_key:
                        # Its row is the ramp's; the list is not shown on its own.
                        self.hidden_rows.add(row);continue
                    held=[node.get('parameters',{}).get(k,node_defaults.value(nodes.specs(node['type'])[k])) or [] for k in (positions_key,values_key)]
                    label.setText(title);cell.setText('');cell.setData(QtCore.Qt.DecorationRole,None)
                    field=RampField(identity,key,held[0],held[1],self.table)
                    field.edit.connect(self.edit_ramp);self.place_field(row,cell,field)
                    continue
                if single and isinstance(value,list) and value:
                    # One number that the graph holds as three alike: shown and set as the one it is.
                    cell.setText('');cell.setData(QtCore.Qt.DecorationRole,None)
                    field=NumericField(identity,key,layer,{'type':'Float'},value[0],self.table,kind=node['type'],connected=connected)
                    field.changed.connect(lambda i,k,l,v:self.set_value(i,k,l,[v,v,v]));field.focused.connect(self.numeric_focus)
                    self.place_field(row,cell,field);self.numeric_fields.append(field)
                elif spec['type'] in ('Float','Double') and not spec.get('enum'):
                    # A hue or an angle has a slider beside its number.
                    from .parameter_state import slider_range
                    span=slider_range(key,spec)
                    field=(RadialField(identity,key,layer,spec,value,span,self.table,kind=node['type'],connected=connected) if span else
                           NumericField(identity,key,layer,spec,value,self.table,kind=node['type'],connected=connected))
                    field.changed.connect(self.numeric_changed);field.focused.connect(self.numeric_focus)
                    self.place_field(row,cell,field);self.numeric_fields.append(field)
                elif spec['type']=='Bool' or spec.get('enum') or spec['type'] in ('Int','Long'):
                    # Switches, named choices and whole numbers stay in place too, ready to click.
                    try:
                        made=(IntegerField if spec['type'] in ('Int','Long') and not spec.get('enum') else
                              ToggleField if toggled(node['type'],key,spec) else ChoiceField)
                        field=made(identity,key,layer,spec,value,self.table,kind=node['type'],connected=connected)
                    except (TypeError,ValueError):field=None
                    if field is not None:
                        field.changed.connect(self.choice_changed);self.place_field(row,cell,field)
                        if isinstance(field,IntegerField):self.numeric_fields.append(field)
                elif spec['type'] in ('Rgb','Vec2f','Vec3f','Vec2d','Vec3d'):
                    field=VectorField(identity,key,layer,spec,value,self.table,kind=node['type'],connected=connected)
                    field.changed.connect(self.object_changed);self.place_field(row,cell,field)
                elif spec['type']=='String' and key=='uv_map':
                    # The UV maps of the meshes this material is on, rather than a name to type.
                    field=NameField(identity,key,layer,spec,value,uv_choices(self.item),self.table,kind=node['type'],connected=connected)
                    field.changed.connect(self.object_changed);self.place_field(row,cell,field)
                elif spec['type']=='String' and key=='vertex_map' and node['type'] in nodes.MODO_NODES:
                    # The weight and colour maps of the meshes, by name (shader_tree_masks.map_choices).
                    from .shader_tree_masks import map_choices
                    field=NameField(identity,key,layer,spec,value,map_choices(self.item),self.table,kind=node['type'],connected=connected)
                    field.changed.connect(self.object_changed);self.place_field(row,cell,field)
                elif spec['type']=='String':
                    field=TextField(identity,key,layer,spec,value,hint(key,spec),self.table,kind=node['type'],connected=connected)
                    field.changed.connect(self.object_changed);field.browse.connect(self.choose_node_file);field.asked.connect(self.file_menu);self.place_field(row,cell,field)
                elif spec['type'] in ('Mat4f','Mat4d') and ramps_parts(value) is not None:
                    # A transform is a move, a turn and a size, not sixteen numbers to type.
                    cell.setText('');cell.setData(QtCore.Qt.DecorationRole,None)
                    field=MatrixField(identity,key,layer,value,self.table,kind=node['type'])
                    field.changed.connect(self.object_changed);self.place_field(row,cell,field)
                else:
                    # Lists and the like are typed as they are stored; say what that looks like.
                    cell.setToolTip('Double-click to edit. A list is typed in brackets, for example ["a", "b"] or [1.0, 2.0].')
        self.busy=False;self.filter_properties()
    def scene_reference(self,identity,key,value):
        before=copy.deepcopy(self.graph)
        try:
            self.target(identity).setdefault('parameters',{})[key]={'item':value} if value else None
            self.validate_draft();self.remember(before)
            for row in range(self.table.rowCount()):
                if key_of(self.table,row)==key:
                    widget=self.table.cellWidget(row,1)
                    spec=nodes.specs(self.graph['nodes'][identity]['type'])[key]
                    tint_value(widget,{'item':value} if value else None,spec,self.graph['nodes'][identity]['type'],key)
                    break
        except (ValueError,TypeError) as exc:self.graph=before;self.error(exc)

    def edited(self,cell):
        if self.busy or cell.column()!=1: return
        identity=self.selected()
        if not identity: return
        old=copy.deepcopy(self.graph)
        try:
            key=key_of(self.table,cell.row());text=cell.text().strip();target=self.target(identity)
            if not text:
                if self.layers.currentData()>=0: raise ValueError('For an override, enter a value or disable the layer to restore the base')
                target.setdefault('parameters',{}).pop(key,None)
            else:
                spec=nodes.specs(self.graph['nodes'][identity]['type'])[key]
                try:value=shader_library.typed(json.loads(text),spec)
                except ValueError as exc:raise ValueError(key+': '+str(exc))
                if not self.holds(identity,key,self.layers.currentData(),value):
                    target.setdefault('parameters',{})[key]=value
                    self.unlink_override(identity,target,key)
            if self.graph==old:
                # Entered as it was: the cell shows the value again, and nothing is written or rendered.
                blocker=QtCore.QSignalBlocker(self.table)
                spec=nodes.specs(self.graph['nodes'][identity]['type'])[key]
                self.table.itemDelegateForColumn(1).decorate(cell,spec,
                    nodes.drawn_nodes(self.graph)[identity].get('parameters',{}).get(key,node_defaults.value(spec)))
                del blocker
                return
            self.validate_draft();self.remember(old)
            blocker=QtCore.QSignalBlocker(self.table)
            self.table.itemDelegateForColumn(1).decorate(cell,nodes.specs(self.graph['nodes'][identity]['type'])[key],
                nodes.drawn_nodes(self.graph)[identity].get('parameters',{}).get(key,node_defaults.value(nodes.specs(self.graph['nodes'][identity]['type'])[key])))
            del blocker
            # Scalar edits do not change the node layout. Keep the active Qt
            # cell editor alive until its delegate has finished committing.
            self.edges();self.retitle(identity);self.material_preview.graph_changed(self.graph);self.publish_soon()
        except (ValueError,TypeError) as exc:
            self.graph=old
            # No modal dialog or table destruction inside setModelData: both
            # can re-enter Qt while it still owns the committing editor.
            self.info.setText(str(exc))
            QtCore.QTimer.singleShot(0,self.inspect)
    def add_override(self):
        identity=self.selected()
        if not identity: self.error('Select a node to override');return
        name,ok=QtWidgets.QInputDialog.getText(self,'Override layer','Name')
        if ok:
            before=copy.deepcopy(self.graph)
            self.graph.setdefault('overrides',[]).append({'name':name or 'Override','enabled':True,'node':identity,'parameters':{},'inputs':{}})
            self.remember(before);self.rebuild();self.layers.setCurrentIndex(self.layers.count()-1);self.items[identity].setSelected(True)
    def toggle_override(self):
        index=self.layers.currentData()
        if index is not None and index>=0:
            before=copy.deepcopy(self.graph);layer=self.graph['overrides'][index];layer['enabled']=not layer.get('enabled',True)
            try:nodes.validate(self.graph);self.remember(before);self.rebuild()
            except ValueError as exc:self.graph=before;self.error(exc)
    def arrange_nodes(self):
        """Set the nodes out in columns from the output back, as an imported graph is."""
        before=copy.deepcopy(self.graph)
        nodes.arrange(self.graph);self.remember(before);self.rebuild();self.frame(everything=True)
    def inspect_materialx(self):
        path,_=QtWidgets.QFileDialog.getOpenFileName(self,'Inspect MaterialX','','MaterialX (*.mtlx)')
        if not path:return
        try:
            result=materialx.inspect_document(path)
            dialog=QtWidgets.QMessageBox(self);dialog.setWindowTitle('MaterialX compatibility')
            supported=sum(v['status']=='translatable' for v in result['materials'])
            dialog.setText(str(supported)+' of '+str(len(result['materials']))+' surface materials translate with the current bridge.')
            dialog.setInformativeText('This checks translation, not rendered equivalence. External shader-source implementations are not executed.')
            dialog.setDetailedText(json.dumps(result,indent=2));dialog.exec_()
        except (ValueError,OSError) as exc:self.error(exc)
    def import_file(self):
        path,_=QtWidgets.QFileDialog.getOpenFileName(self,'Import MaterialX','','MaterialX (*.mtlx)')
        if path:
            try: graph=materialx.read(path);before=copy.deepcopy(self.graph);self.graph=graph;self.remember(before);self.rebuild();self.frame_output()
            except (ValueError,OSError) as exc: self.error(exc)
    def export_file(self):
        path,_=QtWidgets.QFileDialog.getSaveFileName(self,'Export MoonRay MaterialX definitions','','MaterialX (*.mtlx)')
        if path:
            try: materialx.write(self.graph,path if path.lower().endswith('.mtlx') else path+'.mtlx')
            except (ValueError,OSError) as exc: self.error(exc)
    def save(self,close=True):
        if getattr(self,'scene_gone',False):return
        self.commit_inputs()
        try:
            graph=nodes.validate(self.graph);root=graph['nodes'][graph['root']]
            settings=properties.read(self.item)
            settings[self.graph_key]=self.graph
            if self.materialx_override:
                settings['materialx_override']=True
            else:
                from .material_override import synchronize
                settings=synchronize(settings,self.graph)
            # The window does not block Modo, so the scene is changed through a command, which
            # is what makes the change undoable.
            lx.eval('moonray.material.applyGraph {%s} %s'%(self.item.id,properties.encode(settings)))
            self.info.setText('Applied to '+self.item.name+': '+root['type'])
            if close:self.accept()
        except (ValueError,RuntimeError,LookupError) as exc: self.error(exc)


def modo_images():
    """The scene's images, as Modo's Clip Browser lists them: (name, file) for each still whose file is on this
    machine, a UDIM pattern included."""
    try:
        import modo
        from .textures import source_tiles
        found=[]
        for clip in modo.Scene().items('videoStill'):
            try:filename=clip.channel('filename').get()
            except (LookupError,RuntimeError,AttributeError):continue
            if filename and source_tiles(filename):found.append((clip.name,str(filename)))
        return sorted(found,key=lambda entry:entry[0].lower())
    except Exception:
        return []
