# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Conservative host notifications; scene access is deferred to the idle timer."""
import contextlib,os
import lx,lxifc,weakref
from .geometry_cache import of_the_picture

# Modo's hide commands: Hide Selected, Hide Unselected, Invert Hidden, Unhide, Unhide Selected Items, the item list's own Hide
# Unselected, and Render Hide Selected and Render Unhide (tools/probe_cl_surface_list.py). Hiding items
# changes no channel and no geometry: Modo keeps it apart, and its render cache leaves hidden items out, so the scene
# listener heard nothing of it. A 0.6.3.4 tester (2026-12-20, the DeLorean): everything but the selection hidden, then
# shown again, and the preview kept rendering only the selection, RT restarted or not, until a mesh's Render was
# switched to Yes and back. Each one run reads the scene whole again (every live Changes made full) and moves HIDDEN on,
# which geometry_cache.shown holds, so a reading kept from before it is not taken again.
HIDE_COMMANDS=('hide.sel','hide.selLink','hide.unsel','hide.invert','unhide','item.unhide','layer.hideUnselected','renderHide.sel','renderUnhide')
HIDDEN=[0]
# Modo saves nothing of what was hidden, and counts anew each time it is started: what was read while something was hidden is of
# this session of it alone (geometry_cache.shown). Kept on disk by the count, an object hidden today had yesterday's reading taken
# again, in which another one was.
SESSION=os.urandom(8).hex().encode()
_LIVE=weakref.WeakSet()
_HIDING={}
# The open scenes one of those commands was run in (scene_watch.key), and whether something may be hidden in each now. Modo
# saves nothing of it with a scene, so one opened has nothing hidden. None: not listened for from Modo's start on.
_HID=None
# The items those commands have taken out, by scene (scene_watch.key): {an item's identity: its object's address}. Nothing Modo
# can be asked tells that an item is hidden, but its own renderer leaves it out, whatever its Render says: so each command is
# followed as it runs (flipped), and as it is taken back (tools/check_hidden_items.py holds this against Modo).
_GONE={}
# Those of them that Modo's Undo takes back: a step of the kit's own goes beside Modo's. Kept for good, as Modo holds them.
_UNDONE=('hide.sel','hide.unsel','hide.invert','unhide','renderHide.sel','renderUnhide')
_STEPS=[]


def hidden_changed(name=''):
    """Something was hidden or shown again (a hide command ran): every live listener looks at which items are rendered now, or, where it was
    polygons, reads the scene whole."""
    items=_items_selected()
    _hid(name not in ('unhide','renderUnhide') or not items)
    if items:_seen_anew()
    else:_read_whole()


def _seen_anew():
    HIDDEN[0]+=1
    for changes in list(_LIVE):changes.shown()


def _read_whole():
    HIDDEN[0]+=1
    for changes in list(_LIVE):
        changes.full=True


def _items_selected():
    """Whether Modo selects items now: its hide commands are for what is selected, items or polygons."""
    try:
        service=lx.service.Selection()
        kinds=(lx.symbol.iSEL_ITEM,lx.symbol.iSEL_POLYGON,lx.symbol.iSEL_EDGE,lx.symbol.iSEL_VERTEX)
        held=lx.object.storage('i',len(kinds)+1);held.set(kinds+(0,))
        return service.CurrentType(held)==lx.symbol.iSEL_ITEM
    except Exception:return False


def _here():
    import modo
    from . import scene_watch
    return scene_watch.key(modo.Scene().scene)


def _hid(may_be):
    """Note whether something may be hidden now in the open scene; every scene where that cannot be told."""
    global _HID
    if _HID is None:return
    try:here=_here()
    except Exception:here=None
    if here is None:_HID=None
    else:_HID[here]=may_be


def hiding():
    """Whether something may be hidden in the open scene by Modo's hide commands: a mesh hidden and selected is told by nothing
    Modo can be asked, nor is an instance hidden. None where nobody has listened from Modo's start on."""
    try:here=_here()
    except Exception:here=None
    return None if _HID is None or here is None else bool(_HID.get(here))


def gone(item):
    """Whether a hide command has taken the item out of the view, and so out of every render. (Its address too: an identity
    that is given again is another item's.)"""
    if not any(_GONE.values()):return False
    try:
        identity,address=_named(getattr(item,'_item',item))
        return any(hidden.get(identity)==address for hidden in _GONE.values())
    except Exception:return False


def _named(item):
    held=lx.object.Item(item)
    return held.Ident(),held.__peekobj__()


def _hideable():
    """The open scene's items a hide command can take out, and the items selected (a Group, a material among them too)."""
    import lxu.select,modo
    return (dict(_named(item._item) for item in modo.Scene().items('locator',superType=True)),
            dict(map(_named,lxu.select.ItemSelection().current())))


def flipped(name,hidden,every,chosen,items):
    """What a hide command is about to hide or show, of the items hidden now, every one there is and those selected, each
    {identity: address}. items: whether Modo selects items: else all but the solo act on polygons, and no item changes."""
    rest={identity:address for identity,address in every.items() if identity not in chosen}
    if name=='layer.hideUnselected':
        # Hides all but the selected, and nothing else; where nothing but the selected is shown already, it shows everything.
        now={identity:address for identity,address in hidden.items() if every.get(identity)==address}
        wanted={} if rest.items()<=now.items() else rest
        return dict(now.items()^wanted.items())
    if not items or name=='hide.selLink':return {}
    # (Hide Unselected hides everything where no such item is selected. Modo refuses it where nothing is, not a polygon either:
    # one refused is never said to be done, and nothing of this comes of it.)
    chosen={identity:address for identity,address in chosen.items() if every.get(identity)==address}
    if name in ('hide.sel','renderHide.sel'):return {identity:address for identity,address in chosen.items() if hidden.get(identity)!=address}
    if name=='item.unhide':return {identity:address for identity,address in chosen.items() if hidden.get(identity)==address}
    if name in ('unhide','renderUnhide'):return dict(hidden)
    if name=='hide.invert':return every
    if name=='hide.unsel':return {identity:address for identity,address in rest.items() if hidden.get(identity)!=address}
    return {}


def _flip(hidden,changed):
    """Hide what is shown of changed and show what is hidden, as Modo does at the command, its Undo and its Redo alike."""
    for identity,address in changed.items():
        if hidden.get(identity)==address:del hidden[identity]
        else:hidden[identity]=address


def _undone():
    """A step taken back or done again: it may have been one of the commands."""
    try:
        if _HID and _here() in _HID:_hid(True)
    except Exception:pass


def watch_hiding(from_the_start=False):
    """Listens, once, for Modo's hide commands as they run (hidden_changed). Quietly where it cannot. from_the_start: as Modo
    starts, before anything can have been hidden."""
    global _HID
    if 'com' in _HIDING:return True

    # The commands under way, innermost last: (name, what is hidden in its scene, what it flips, its step or None).
    running=[]

    class Step(getattr(lxifc,'Undo',object)):
        """What a hide command did, in Modo's list of steps beside its own (which no reading of the scene hears of)."""
        def __init__(self,hidden,changed):self.hidden,self.changed,self.ran=hidden,changed,False
        def undo_Forward(self):self.again()
        def undo_Reverse(self):self.again()
        def again(self):
            if self.ran:
                _flip(self.hidden,self.changed)
                if self.changed:_seen_anew()
                else:_read_whole()

    class AtTheEnd(getattr(lxifc,'Visitor',object)):
        """Modo calls it once the user's command is done and its own step still open: there a step can be added."""
        def __init__(self,step):self.step=step
        def vis_Evaluate(self):
            try:lx.service.Undo().Record(self.step.com)
            except Exception:pass

    class Listener(lxifc.CmdSysListener):
        def cmdsysevent_ExecutePre(self,cmd,kind,isSandboxed,isPostCmd):
            if isSandboxed:return
            try:
                name=lx.object.Command(cmd).Name()
                if name not in HIDE_COMMANDS:return
                hidden=_GONE.setdefault(_here(),{});changed=flipped(name,hidden,*_hideable(),_items_selected());step=None
                if name in _UNDONE:
                    step=Step(hidden,changed);step.com=lx.object.Unknown(step)
                    step.end=AtTheEnd(step);step.end_com=lx.object.Unknown(step.end)
                    _STEPS.append(step)
                    lx.service.Command().DoAtEndOfRootLevelUndoableCommand(step.end_com)
                running.append((name,hidden,changed,step))
            except Exception:pass
        def cmdsysevent_ExecutePost(self,cmd,isSandboxed,isPostCmd):
            if isSandboxed:return
            try:name=lx.object.Command(cmd).Name()
            except Exception:return
            if name not in HIDE_COMMANDS:return
            # (One that failed never comes here: what it was about to do is let go of.)
            while running:
                began,hidden,changed,step=running.pop()
                if began==name:
                    _flip(hidden,changed)
                    if step is not None:step.ran=True
                    break
            hidden_changed(name)
        def cmdsysevent_UserUndo(self):_undone()
        def cmdsysevent_UserRedo(self):_undone()
    try:
        held=Listener()
        from . import quit_release,scene_watch
        _HIDING.update(listener=held,com=quit_release.listen(held,names=HIDE_COMMANDS))
        if from_the_start:
            _HID={}
            # A scene made where one was closed is another scene.
            scene_watch.watch(lambda key:_HID.pop(key,None) if key is not None and _HID else None)
        scene_watch.watch(lambda key:_GONE.pop(key,None))
    except Exception:return False
    return True


@contextlib.contextmanager
def nothing_to_render():
    """What is written to the scene meanwhile leaves every render of it as it is (how its pictures are shown: the exposure).
    Modo tells of it as of any setting, a channel of the Render item and the record there of all the scene's settings: every
    preview had the whole scene read again for an exposure changed, and found nothing new to render, Modo held for 1.2 s with
    a car in it. What the previews had noted before is put back (as links._unseen_scenes does)."""
    held=[(changes,changes.full,set(changes.items),set(changes.channel_items),changes._told) for changes in list(_LIVE)]
    for changes,*_ in held:changes._told=True    # (nor are they told of an edit: _hear)
    try:yield
    finally:
        for changes,full,items,channels,told in held:
            changes.full,changes._told=full,told
            changes.items.intersection_update(items);changes.channel_items.intersection_update(channels)


class Changes(lxifc.SceneItemListener):
    # Called at the first edit Modo tells of since the panel last looked (_hear): panel._edit_heard.
    heard=None
    _told=False
    # How often the whole scene was said to have changed (full): a scene that could not be read is one to be read whole already,
    # and is read again once it was edited since (panel._read_again).
    edits=0
    _full=False
    # Items made and taken away since the panel last looked, and what they are, of the kinds that a reading takes in or leaves out by
    # themselves (incremental.grown), and what was told of items beside that, which is a change to the whole scene unless it is of one of
    # those: for each notice, the items it names. Modo tells of a new item's place, of what it hangs from and of its name before it tells
    # of the item itself, so that only all of it together says which it was (consume).
    # seen: an item was hidden or shown again, so that other meshes may be rendered now (incremental.grown looks at which).
    # tree: what of the Shader Tree has another place in it, is on or off, or has another effect (_arranged).
    @property
    def full(self):return bool(self._full or self.new or self.gone or self.doubts or self.hung or self.seen or self.tree)
    @full.setter
    def full(self,value):
        self._full=value
        if value:self.edits+=1
        else:self._nothing_new()
    def _nothing_new(self):
        self.new={};self.gone={};self.lost=set();self.places=set();self.doubts=[];self.hung=0;self.seen=False;self.tree=set()
    new,gone,lost,places,doubts,hung,seen,tree={},{},frozenset(),frozenset(),(),0,False,frozenset()
    consumed_new,consumed_gone,consumed_seen,consumed_tree={},{},False,frozenset()
    def shown(self):
        """Something is rendered now that was not, or the other way round."""
        self.seen=True;self.edits+=1;self._hear()
    def _arranged(self,item):
        """What the materials are made of is arranged anew: a layer, a material or a group of them was put elsewhere in the Shader Tree, switched
        on or off, or given another effect. Which materials are other ones for it is asked of all of them (incremental.grown), and of the meshes
        those that wear one that asks them for something else. False for what is not of the tree."""
        identity,kind=self._own(item)
        from .incremental import arranges
        if identity is None or not arranges(kind):return False
        if 'doubts' not in self.__dict__:self._nothing_new()
        self.tree.add(identity);self.edits+=1;self._hear();return True
    def __init__(self):
        self._nothing_new();self.consumed_new={};self.consumed_gone={}
        self.full=True;self.items=set();self.service=lx.service.Listener();self.registered=False
        _LIVE.add(self);watch_hiding()
        # The items whose channels changed, beside items (a material's tag alone is told of in tagged): consume hands
        # them on as consumed_channels, so a material's tag rewritten with nothing to render anew can be told apart.
        self.channel_items=set();self.consumed_channels=set()
        # Scenes closed and made since the panel last looked: the picture may be of a scene no longer open.
        self.closed=self.created=False
        # Whether an item that is not the Schematic's own was removed since Modo last told of deletions (deleted).
        self._removed_other=False
        # Registered through one COM object kept for it, as Modo's SDK asks: Modo's Python makes a new one at every call,
        # so RemoveListener(self) named one Modo never had ('not found'), the listener stayed for good, and the panel's
        # closing (dispose) stopped there, its renderer left running into Modo's exit, which crashed.
        self.com=lx.object.Unknown(self)
        try:self.service.AddListener(self.com);self.registered=True
        except (RuntimeError,LookupError):pass
    def invalidate(self,*args):self.full=True
    # The Schematic's own items (a node, a backdrop, a note) and workspaces (assembly groups), the graph that ties a
    # node to its item, and the one that puts items in a workspace: none of them is anything a render reads. A node
    # moved, made, wired again as it was, a workspace filled or a note typed in is no edit, and realtime does not start
    # again for it (each was taken for a change to the scene, read whole).
    SCHEMATIC_TYPES=('schmNode','backdropSchm','noteSchm')
    SCHEMATIC_GRAPHS=('schmItem',)
    def _kind(self,name):
        """An item type's code by its name, or None where Modo has no such type."""
        held=self.__dict__.setdefault('_kinds',{})
        if name not in held:
            try:held[name]=lx.service.Scene().ItemTypeLookup(name)
            except (RuntimeError,LookupError):held[name]=None
        return held[name]
    def _schematic(self,item):
        """Whether an item is one of the Schematic's own: a node, a backdrop or a note, or a workspace (a group whose
        group type is assembly, as Modo makes one). Where it cannot be told, it is not."""
        try:
            item=lx.object.Item(item)
            kind=item.Type()
            if kind in [self._kind(name) for name in self.SCHEMATIC_TYPES]:return True
            if kind!=self._kind('group'):return False
            try:return lx.object.StringTag(item).Get(lx.symbol.i_GROUP_TYPE if hasattr(lx.symbol,'i_GROUP_TYPE') else 0x47545950)=='assembly'
            except (RuntimeError,LookupError,TypeError):return False
        except (RuntimeError,LookupError,TypeError):return False
    def _new_group(self,item):
        """Whether an item is a group: one newly made holds nothing yet, and what it comes to hold, or any channel or
        link given it, is told of by itself. (A Schematic workspace is made so, its type set after.)"""
        try:return lx.object.Item(item).Type()==self._kind('group')
        except (RuntimeError,LookupError,TypeError):return False
    def _empty_group(self,item):
        """Whether an item is a group with no member: its tags, package or name are nothing a render reads."""
        if not self._new_group(item):return False
        try:
            item=lx.object.Item(item)
            graph=lx.object.ItemGraph(lx.object.Scene(item.Context()).GraphLookup('itemGroups'))
            return graph.FwdCount(item)==0
        except (RuntimeError,LookupError,TypeError):return False
    def _beside(self,item):
        """Whether what was told of an item (a tag, a package, its name) leaves the render as it was: the item is the
        Schematic's own, or a group with no member yet."""
        return self._schematic(item) or self._empty_group(item)
    @staticmethod
    def _own(item):
        """An item's identity and what it is; None and None where it cannot be told."""
        try:
            item=lx.object.Item(item);return item.Ident(),lx.service.Scene().ItemTypeName(item.Type())
        except (RuntimeError,LookupError,TypeError):return None,None
    def _doubt(self,*items,places=True,each=False):
        """Something told of these items: a change to the whole scene, unless one of them (each: every one) is new or gone. places: a transform
        item that was made or taken away will do; not where it was joined to an item or parted from it, which then stands elsewhere, if it
        stands."""
        named={self._own(item)[0] for item in items}-{None}
        if not named:self.full=True;return
        if 'doubts' not in self.__dict__:self._nothing_new()
        self.doubts.append((named,places,each));self.edits+=1;self._hear()
    # The links between a new item, or one taken away, and one that stays, by which that one is what it was: what hangs from it, which lights light
    # it, the mesh an instance is of, where a texture lies (incremental.grown looks at that). By any other (a deformer's, a falloff's, a
    # constraint's) it may take its shape or its place from the new one.
    PLAIN_LINKS=frozenset(('parent','localShader','meshInst','source','shadeLoc'))
    def _plain(self,name,*items):
        """Whether a link of this graph between these is one of those. (A replicator, or another item that makes geometry, may be linked to what
        it copies as an instance is to its mesh.)"""
        if name not in self.PLAIN_LINKS:return False
        if name not in ('meshInst','source'):return True
        from .incremental import grows
        return all(self._place(item) is not None or grows(self._own(item)[1]) for item in items)
    def packaged(self,item,*args):
        if self._beside(item):return
        # (Of a light, which is read with all it carries at each reading, and of what a material is made of: a mesh may be made a Render
        # Boolean so.)
        from .incremental import BARE,grows
        kind=self._own(item)[1]
        if kind not in BARE|{'mesh','meshInst'} and grows(kind):self._doubt(item)
        else:self.full=True
    @staticmethod
    def _graph_name(graph):
        """A link notice's graph, by name: Modo hands the name itself (a graph object, where one is given, is asked its
        name). None where it cannot be told."""
        if isinstance(graph,str):return graph
        try:return lx.object.SceneGraph(graph).Name()
        except (RuntimeError,LookupError,TypeError):return None
    def _schematic_link(self,graph,source,target):
        """Whether a link is the Schematic's own: on its node graph, or putting an item in a workspace."""
        name=self._graph_name(graph)
        if name is None:return False
        if name in self.SCHEMATIC_GRAPHS:return True
        # An item put in or taken out of a workspace; a workspace, or a group with no member, put among the scene's groups.
        # (An item taken out of any other group is a change, even where it was the last: a light's group may be one.)
        if name=='itemGroups':return self._schematic(source) or self._schematic(target)
        return name=='groups' and (self._beside(source) or self._beside(target))
    def renamed(self,item,*args):
        """An item renamed: the scene is read again, unless it is one of the Schematic's own, a group with no member yet, or new. No reading
        goes by the name of a transform or of the place a texture lies at (Modo gives them others as a layer is pulled elsewhere in the Shader
        Tree); a layer's or a material's is in what is said of the materials."""
        if self._beside(item) or self._place(item) is not None or self._own(item)[1]=='txtrLocator':return
        if not self._arranged(item):self._doubt(item)
    def item_changed(self,item,*args):
        """An item removed: the scene is read again, unless it is one of the Schematic's own or of a kind that goes by itself."""
        if self._beside(item):return
        from .incremental import grows
        identity,kind=self._own(item)
        place=self._place(item) is not None
        if identity is not None and (place or grows(kind)):
            # (What was told of it before is told of nothing now.)
            if 'doubts' not in self.__dict__:self._nothing_new()
            self.items.discard(identity);self.channel_items.discard(identity);self.new.pop(identity,None)
            if place:self.lost.add(identity);self.places.add(identity)
            else:self.gone[identity]=kind
            self.edits+=1;self._hear();return
        self.full=True;self._removed_other=True
    def _shines(self,name,source,target):
        """A mesh chosen for a Mesh Light to shine from, or no longer (its Prototype): the light and the mesh are read again, which is a surface of
        the scene or is not. Told of as any other link, it had the whole scene read."""
        if name!='shadeLoc':return False
        found={kind:identity for identity,kind in (self._own(source),self._own(target))}
        if set(found)!={'meshLight','mesh'}:return False
        self.items.update(found.values());self.edits+=1;self._hear();return True
    def deleted(self,*args):
        """Items deleted, as Modo tells after the removal of each (which names it): the scene is read again unless all
        that went since were the Schematic's own."""
        if getattr(self,'_removed_other',True):self.full=True
        self._removed_other=False
    def unlinked(self,graph,source,target,*args):
        if self._schematic_link(graph,source,target):return
        name=self._graph_name(graph)
        if name=='parent' and self._arranged(source) or self._shines(name,source,target):return
        self._doubt(source,target,places=name!='xfrmCore',each=name!='xfrmCore' and not self._plain(name,source,target))
    # An item moved for the first time is given a place of its own: Modo adds a transform item and joins it to the
    # item moved. That is a move like any other, not a change to what the scene holds, and is told of as one: taken
    # for a change to the scene, it had the whole scene read again in the middle of the first drag of anything.
    PLACES=('translation','rotation','scale','transform')
    def _place(self,item):
        """The identity of a transform item, or None for anything else or where it cannot be told."""
        try:
            item=lx.object.Item(item)
            kinds=getattr(self,'_place_types',None)
            if kinds is None:
                scenes=lx.service.Scene();kinds=self._place_types={scenes.ItemTypeLookup(name) for name in self.PLACES}
            return item.Ident() if item.Type() in kinds else None
        except (RuntimeError,LookupError,TypeError):return None
    def placed(self,item,*args):
        if self._schematic(item):return
        identity=self._place(item)
        if 'doubts' not in self.__dict__:self._nothing_new()
        if identity is not None:self.items.add(identity);self.lost.discard(identity);self.places.add(identity);return
        if self._new_group(item):return
        from .incremental import grows
        identity,kind=self._own(item)
        if identity is not None and grows(kind):
            # (Undone, a deletion brings back the item it took away: read anew like any new one.)
            self.gone.pop(identity,None);self.new[identity]=kind;self.edits+=1;self._hear();self._came();return
        self.full=True
    def parented(self,item,*args):
        """An item put under another: the scene is read again, unless it is one of the Schematic's own, or new."""
        if self._schematic(item):return
        identity=self._place(item)
        if identity is not None:self.items.add(identity)
        elif not self._arranged(item):self._doubt(item)
    def hangs(self,item,*args):
        """What hangs from an item is another now: told beside the notice of what was put there, or taken away (parented)."""
        if self._schematic(item):return
        self.hung+=1;self.edits+=1;self._hear()
    def joined(self,graph,source,target,*args):
        if self._schematic_link(graph,source,target):return
        # (Modo hands the graph's name; asked as an object, every link was taken for a change to the scene.)
        name=self._graph_name(graph)
        if name=='parent' and self._arranged(source) or self._shines(name,source,target):return
        if name!='xfrmCore':self._doubt(source,target,each=not self._plain(name,source,target));return
        for item in (source,target):
            identity=self._place(item)
            if identity is not None:self.items.add(identity)
    def _record_says(self,item):
        """What the Render item's record of the scene's settings (properties.TAG), told of as written, says anew since it was last
        looked at: None, nothing of the render; 'render', something of the render alone (its samples, its bounces:
        scene_settings.read_by); 'scene', something a reading of the scene may ask for. The view and the exposure its pictures are
        shown by and the compositor's graph are in that record and no part of a render: undone in Modo, each had the whole scene
        read again (what the kit writes itself is told beforehand, nothing_to_render)."""
        known=self.__dict__.setdefault('_records',{});place=self._record_place(item);held=self._record(item);before=known.get(place)
        known[place]=held
        if held is not None and before==held:return None
        return 'render' if held is not None and before is not None and before[0]==held[0] else 'scene'
    @staticmethod
    def _record_place(item):
        """The Render item and the scene it is in: two scenes' have one name."""
        context=item.Context()
        return getattr(context,'__peekobj__',lambda:None)(),item.Ident()
    @staticmethod
    def _record(item):
        """What the record on the Render item says of a render: what a reading of the scene may ask of it, and all; or None where
        there is none to read."""
        import json,lxu
        from .properties import TAG
        try:held=json.loads(lx.object.StringTag(item).Get(lxu.utils.lxID4(TAG)))
        except (RuntimeError,LookupError,TypeError,ValueError):return None
        return Changes._said(held) if isinstance(held,dict) else None
    @staticmethod
    def _said(held):
        import json
        from .scene_settings import read_by
        held={key:value for key,value in held.items() if key not in ('display','compositor')}
        return tuple(json.dumps(part,sort_keys=True) for part in (read_by(held),held))
    def _remember_record(self):
        """The record of the scene now open looked at before Modo first tells of it: the first undo too then knows what it was."""
        try:
            import modo
            item=lx.object.Item(modo.Scene().renderItem);said=self._record(item)
            # (A scene with none yet has the settings that go without saying: its first sample count set had all of it read again.)
            if said is None:
                from . import properties
                said=self._said(properties.scene_settings())
            self.__dict__.setdefault('_records',{})[self._record_place(item)]=said
        except Exception:self.__dict__.setdefault('_records',{})[None]=None
    def _shown_by(self,item,name):
        """Whether a channel only says how the pictures are shown (render_channels: the view, the exposure): one of the Render
        item's. A MoonRay light, and a film, have an exposure of their own under the same name, which is theirs to render."""
        if not name.startswith('mr_'):return False
        held=self.__dict__.get('_shown_channels')
        if held is None:
            from . import render_channels
            held=self._shown_channels={render_channels.channel(entry) for entry in render_channels.entries() if entry['path'][0]=='display'}
        return name in held and item.Type()==self._kind('polyRender')
    # Called at each item that is new and may be read by itself: panel._look_added.
    came=None
    def _came(self):
        try:
            if self.came is not None:self.came()
        except Exception:pass
    def _hear(self):
        """An edit said at once, the first since the panel last looked (consume): its timer comes to it only once Modo has drawn
        its own views."""
        if self.heard is None or self._told:return
        self._told=True
        try:self.heard()
        except Exception:pass
    def tagged(self,item,*args):
        """A tag set on an item: on a material, its MoonRay settings and graph (properties.TAG), which the graph editor and
        the Properties panel write at every change. That is the material's edit like a channel's, told as one (the edit is
        then the materials', incremental.classify): taken for a change to the scene, each step of a value in the graph
        editor read the whole scene again, meshes and all. On anything else a tag may say anything: the scene is read."""
        try:
            item=lx.object.Item(item)
            kind=lx.service.Scene().ItemTypeName(item.Type())
            from .incremental import MATERIALS
            if kind in MATERIALS or kind.startswith('material.'):self.items.add(item.Ident());self._hear()
            elif kind=='polyRender':
                said=self._record_says(item)
                if said=='render':self.items.add(item.Ident());self._hear()
                elif said:self.full=True
            elif not self._beside(item):self._doubt(item)
        except (RuntimeError,LookupError,TypeError):self.full=True
    def _stands(self,item):
        """Whether an item is one of the scene's things that stand somewhere (a mesh, a group of them, a light), not of the Shader Tree."""
        try:return bool(item.TestType(self._kind('locator')))
        except (AttributeError,RuntimeError,TypeError):return False
    # Of those, what is a matter of the materials alone. (What a group masks by, its tag and the kind of it, may be more: an item, a group of them.)
    ARRANGES=frozenset(('enable','opacity','effect','smooth','smAngle'))
    def _reaches_out(self,item,name):
        """Whether a channel set may change more of the scene than its item's own part in it: the scene is then read again. A
        layer's or a material's opacity is its material's like any value of it, and so is a texture layer switched on or off
        but one that displaces; read whole, each held Modo for 1.1 s with a car in the scene. A material switched off shows
        the one beneath, which may smooth the meshes otherwise; and the angle a material smooths them by is in the meshes as
        they are read: taken for an edit of the material alone, another one changed nothing in the preview."""
        if name in ('smooth','smAngle'):return True
        if name not in ('enable','render','visible','ptag','ptyp','effect','opacity'):return False
        if name not in ('enable','opacity'):return True
        from .incremental import MATERIALS
        kind=lx.service.Scene().ItemTypeName(item.Type())
        material=kind=='advancedMaterial' or kind.startswith('material.')
        if name=='opacity':return not material and kind not in MATERIALS
        return material or kind not in MATERIALS or not self._colours(item)
    @staticmethod
    def _colours(item):
        """Whether a texture layer goes into its material and nothing else: its effect is one the kit reads there."""
        from .textures import EFFECT_ALIASES,EFFECTS
        try:effect=lx.object.Scene(item.Context()).Channels(lx.symbol.s_ACTIONLAYER_EDIT,0.0).String(item,item.ChannelLookup('effect'))
        except (RuntimeError,LookupError,TypeError,ValueError,AttributeError):return False
        return effect!='displace' and EFFECT_ALIASES.get(effect,effect) in EFFECTS
    def sil_ChannelValue(self,action,item,index):
        try:
            item=lx.object.Item(item)
            # A Schematic node moved or resized, a note or backdrop changed: nothing a render reads.
            if self._schematic(item):return
            name=item.ChannelName(index)
            if self._shown_by(item,name):return
            # Of the Render item, the picture's size and frames and the render's settings: no mesh and no material is read by them
            # (incremental.classify); any other channel of it has the scene read.
            identity=item.Ident()
            if identity in self.gone or identity in self.lost:return
            if item.Type()==self._kind('polyRender') and not of_the_picture(name):self.full=True
            elif name in ('visible','render') and self._stands(item):self.shown();return
            elif self._reaches_out(item,name) and not (name in self.ARRANGES and self._arranged(item)):self._doubt(item)
            self.items.add(identity);self.channel_items.add(identity);self._hear()
        except (RuntimeError,LookupError):self.full=True
    def _grown(self):
        """Whether items made and taken away are all that was told of beside items: every doubt is of one of them."""
        those=set(self.new)|set(self.gone)
        return bool(those or self.seen or self.tree) and not self._full and all(named<=those if each else named&those or places and named&self.places for named,places,each in self.doubts)
    def told(self):
        """What consume(grown=True) would hand out, left to be handed out: whether the whole scene is to be read again, the items something was told of,
        those new, those gone, whether something was hidden or shown, and what of the Shader Tree is arranged anew."""
        if self.registered and self._grown():return False,set(self.items)|set(self.new),dict(self.new),dict(self.gone),self.seen,set(self.tree)
        return bool(self.full or not self.registered),set(self.items),{},{},False,set()
    def consume(self,grown=False):
        """(whether the whole scene is to be read again, the items something was told of), all of it forgotten here. grown: the caller takes
        in new items, and leaves out those gone, by themselves (consumed_new, consumed_gone; consumed_seen: and looks at which are rendered now);
        they are the whole scene for any other. So is the Shader Tree arranged anew (consumed_tree)."""
        alone=grown and self.registered and self._grown()
        self.consumed_new,self.consumed_gone,self.consumed_seen,self.consumed_tree=(self.new,self.gone,self.seen,self.tree) if alone else ({},{},False,set())
        result=(not alone and self.full or not self.registered,set(self.items)|set(self.consumed_new))
        self.full=False;self.items.clear();self._told=False
        self.consumed_channels=set(self.channel_items);self.channel_items.clear()
        if not self.__dict__.get('_records'):self._remember_record()
        return result
    def put_back(self,full,items):
        """What consume handed out, put back to be looked at later (a drag's release): the items with the mark of those
        whose channels changed (consumed_channels). Put back without it, a texture layer's Invert clicked while the mouse
        button was still down (it changes as the button goes down) waited for the release and was then taken for a
        material's settings written again with nothing to render anew (panel._materials_as_rendered): MoonLightIPR kept
        the picture from before it, until some other edit (the user, 2026-12-21: "it's when i apply the invert option
        where moonlight has trouble updating")."""
        self._full=self._full or bool(full);items=set(items);self.items.update(items-set(self.consumed_new))
        self.new={**self.consumed_new,**self.new};self.gone={**self.consumed_gone,**self.gone};self.seen=self.seen or self.consumed_seen
        self.tree=set(self.tree)|set(self.consumed_tree)
        self.channel_items.update(items&self.consumed_channels)
    def close(self):
        if self.registered:
            self.registered=False
            try:self.service.RemoveListener(self.com)
            except (RuntimeError,LookupError):pass
    def sil_SceneCreate(self,*args):
        """Another scene made: Modo keeps a scene's images in one of its own, made with the first, and opens a preset in one. Where it takes the
        place of the one open, all that is in it is told of as made, its Render item and cameras too."""
        self.created=True;self.hung+=1;self.edits+=1;self._hear()
    def sil_SceneDestroy(self,*args):self.full=self.closed=True
    sil_SceneClear=invalidate
    sil_ItemPostDelete=deleted
    sil_ItemAdd=placed
    sil_ItemRemove=item_changed
    sil_ItemParent=parented
    sil_ItemChild=hangs
    sil_ItemAddChannel=invalidate
    sil_ItemName=renamed
    # Modo tells of the scene's name when the scene is first edited after it was opened or saved (its title gains a
    # mark), as well as when it is saved under another name. Neither changes what is in it.
    def sil_SceneFilename(self,*args):pass
    sil_ItemLocal=invalidate
    sil_ItemSource=invalidate
    sil_ItemPackage=packaged
    sil_ItemTag=tagged
    sil_ItemRemoveChannel=invalidate
    sil_LinkAdd=joined
    sil_LinkRemAfter=unlinked
    sil_LinkSet=joined
    sil_ChanLinkAdd=invalidate
    sil_ChanLinkRemAfter=invalidate
    sil_ChanLinkSet=invalidate

    sil_ItemChannelName=invalidate
    sil_ItemChannelDefault=invalidate
    sil_ItemChannelMinMax=invalidate
    sil_ItemChannelType=invalidate
