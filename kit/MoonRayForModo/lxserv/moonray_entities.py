# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's own scene objects as Modo items: one item type per class, and their commands.

Each class in entity_catalog.json becomes a locator-based item type, moonray.<Class>, whose
channels are that class's attributes, so Modo draws its own controls for them: swatches for
colours, checkboxes and number fields. Commands add what a channel alone cannot: popups with
named choices, pickers for the other MoonRay items an attribute refers to, and file browsers.
tools/generate_entity_forms.py writes the menu and the forms into entities.cfg, numbering the
commands as here: class i in sorted order, attribute j in the order of entities.channels.
"""
import os
import sys
package_root=os.path.join(os.path.dirname(os.path.dirname(__file__)),"python")
if package_root not in sys.path: sys.path.insert(0,package_root)
import lx
import lxifc
import lxu.command
import lxu.package


def _same(kind, *args):
    """One popup description for each set of choices (moonray_modo.hint_cache); the kit is on the path only once commands run."""
    from moonray_modo.hint_cache import same
    return same(kind, *args)


class Popup(lxifc.UIValueHints):
    """A popup of (internal name, label) entries; the argument's value is the entry's index."""
    def __init__(self,entries):self._entries=entries
    def uiv_Flags(self):return lx.symbol.fVALHINT_POPUPS
    def uiv_PopCount(self):return len(self._entries)
    def uiv_PopUserName(self,index):return self._entries[index][1]
    def uiv_PopInternalName(self,index):return self._entries[index][0]


# Modo's camera channels a MoonRay camera's lens drives, and the numbers its choices are stored as.
LENS_FLOATS=('focalLen','apertureX','offsetX','offsetY')
LENS_CHOICES={'filmFit':{'fill':0,'horizontal':1,'vertical':2,'overscan':3},'projType':{'persp':0,'ortho':1}}


def camera_kind(item):
    """The MoonRay camera class a Modo camera is (by the package it carries, or by its item type from before MoonRay
    cameras were Modo cameras), or None."""
    from moonray_modo import entities
    item=lx.object.Item(item)
    try:
        kind=lx.service.Scene().ItemTypeName(item.Type())
        if kind.startswith(entities.TYPE_PREFIX) and kind[len(entities.TYPE_PREFIX):] in entities.VIEWED_CAMERAS:
            return kind[len(entities.TYPE_PREFIX):]
    except Exception:
        return None
    for name in entities.VIEWED_CAMERAS:
        try:
            if item.PackageTest(entities.camera_package(name)):return name
        except Exception:pass
    return None


def lens_modifiers():
    """An evaluation modifier on Modo's cameras: on each that is a MoonRay camera it sets the Modo lens from the
    MoonRay one (entities.modo_lens), so that Modo's viewport, looking through it, frames what MoonRay renders and
    draws its resolution gate there. The Modo channels are then driven, and follow each change to the MoonRay ones,
    undo included. A camera that uses the Modo camera's lens (modo_lens) keeps its own: they are passed through as
    they are, to be edited in its Camera tab. Other cameras are left alone.

    A dwVintageCamera with Lock film gate on is also given a resolution of its own there, of the Render item's width and its
    film's shape (entities.gated), so that the viewport's gate and Modo's own renders have the shape MoonRay's have."""
    import lxu.meta
    from moonray_modo import entities

    class Lens(lxu.meta.EvalModifier):
        def render_item(self,item):
            """The scene's Render item, the same object at each bind: lxu compares what two of them add (mod_Test)."""
            if getattr(self,'_render',None) is None:
                try:self._render=lx.object.Item(lx.object.Scene(item.Context()).AnyItemOfType(lx.service.Scene().ItemTypeLookup('polyRender')))
                except (RuntimeError,LookupError,TypeError,AttributeError):self._render=None
            return self._render
        def bind(self,item,ident):
            # Read: the MoonRay lens and the target distance. Written: the Modo lens. Each by its place in self.slots.
            self.slots={};self.kind=camera_kind(item)
            if self.kind is None:return
            def add(label,channel,kind=lx.symbol.fECHAN_READ,of=item):
                self.slots[label]=len(self.slots);self.mod_add_chan(of,channel,kind)
            for key in entities.lens_inputs(self.kind):add(key,entities.CHANNEL_PREFIX+key)
            add('target','target')
            self.own=self.kind in entities.MODO_LENS_CAMERAS
            if self.own:add('modo_lens',entities.CHANNEL_PREFIX+'modo_lens')
            self.gated=self.kind in entities.GATED_CAMERAS
            self.floats=LENS_FLOATS+(('apertureY',) if self.gated else ())
            # Read as well as written, so that the Modo camera's own values can be passed through.
            for channel in self.floats+tuple(LENS_CHOICES)+(entities.GATE_CHANNELS if self.gated else ()):
                add('out.'+channel,channel,lx.symbol.fECHAN_READ|lx.symbol.fECHAN_WRITE)
            if self.gated:
                for key in entities.GATE_INPUTS:add(key,entities.CHANNEL_PREFIX+key)
                render=self.render_item(item)
                if render is not None:add('render.resX','resX',of=render)
        def change_test(self):
            # A camera made a MoonRay camera (or no longer one) is bound again, with the channels of its kind.
            try:return camera_kind(self.mod_item())==self.kind
            except Exception:return False
        def eval(self):
            if self.kind is None:return
            attributes=self.mod_attr();slots=self.slots
            # The vintage prime's lens model, and the switch that locks its gate, are whole numbers among the lens's float channels.
            def number(label):
                index=self.mod_cust_index(slots[label])
                return attributes.GetInt(index) if label in ('lens_model','modo_lock_gate') else attributes.GetFlt(index)
            if self.own and attributes.GetInt(self.mod_cust_index(slots['modo_lens'])):
                for channel in LENS_FLOATS:
                    index=self.mod_cust_index(slots['out.'+channel]);attributes.SetFlt(index,attributes.GetFlt(index))
                for channel in LENS_CHOICES:
                    index=self.mod_cust_index(slots['out.'+channel]);attributes.SetInt(index,attributes.GetInt(index))
                return
            lens=entities.modo_lens(self.kind,number,number('target'))
            for channel in self.floats:attributes.SetFlt(self.mod_cust_index(slots['out.'+channel]),float(lens[channel]))
            for channel in LENS_CHOICES:
                attributes.SetInt(self.mod_cust_index(slots['out.'+channel]),LENS_CHOICES[channel][lens[channel]])
            if self.gated:
                places={channel:self.mod_cust_index(slots['out.'+channel]) for channel in entities.GATE_CHANNELS}
                own={channel:attributes.GetInt(place) for channel,place in places.items()}
                width=attributes.GetInt(self.mod_cust_index(slots['render.resX'])) if 'render.resX' in slots else own['resX']
                for channel,value in entities.gated(number,own,width).items():attributes.SetInt(places[channel],int(value))

    meta=lxu.meta.Meta_EvalModifier('moonray.cameraLens',Lens)
    meta.set_itemtype('camera')
    root=lxu.meta.MetaRoot(meta)
    root.initialize()


def register():
    from moonray_modo import editor_style,entities

    def vector(add,default):
        # One number serves when every component starts the same, which is nearly always.
        if len(set(default))==1:add.SetDefault(float(default[0]),0)
        else:
            try:
                values=lx.object.storage('d',len(default));values.set(tuple(float(v) for v in default))
                add.SetDefaultVec(values)
            except Exception:pass

    def instance(name):
        """The item in the viewport: a wireframe that follows the attributes giving its size."""
        inputs=entities.proxy_inputs(name)
        def point3(values):
            # The form Modo's own drawing example hands to Vertex.
            import modo
            return modo.Vector3(float(values[0]),float(values[1]),float(values[2]))
        defaults={key:(value if not isinstance(value,list) else None) for key,_,_,value,_ in entities.channels(name)}
        # An Ocean Plane is drawn in the world's space: its waves' points stand where the sea is (ocean_viewport), around
        # the viewport's eye, and its grid is placed by its matrix here.
        world=name=='OceanPlaneGeometry'
        kinds={key:(channel,kind) for key,channel,kind,_,_ in entities.channels(name)}
        def placed(point,matrix):
            x,y,z=(float(v) for v in point)
            return (x*matrix[0]+y*matrix[4]+z*matrix[8]+matrix[12],x*matrix[1]+y*matrix[5]+z*matrix[9]+matrix[13],
                    x*matrix[2]+y*matrix[6]+z*matrix[10]+matrix[14])
        class Drawn(lxu.package.BasicPackageInstance, lxifc.ViewItem3D):
            def vitm_WorldSpace(self):
                # Drawn in the item's own space, so the shape moves, turns and scales with it; an Ocean Plane in the world's.
                return world
            def world_matrix(self,read):
                """The item's world matrix, 16 numbers, the rows of Modo's (its place the last)."""
                try:
                    rows=lx.object.Matrix(read.ValueObj(self.item,self.item.ChannelLookup('worldMatrix'))).Get4()
                except Exception:
                    import modo
                    rows=lx.object.Matrix(modo.Item(self.item).channel('worldMatrix').get()).Get4()
                return [float(value) for row in rows for value in row]
            def vitm_Draw(self,chanRead,strokeDraw,selectionFlags,itemColor):
                # Nothing here may raise: a fault while drawing would repeat on every redraw.
                try:
                    read=lx.object.ChannelRead(chanRead);stroke=lx.object.StrokeDraw(strokeDraw)
                    values={}
                    for key,channel in inputs:
                        try:values[key]=float(read.Double(self.item,self.item.ChannelLookup(channel)))
                        except Exception:values[key]=float(defaults.get(key.split('.')[0]) or 1.0)
                    matrix=self.world_matrix(read) if world else None
                    for kind,data in entities.proxy(name,lambda key:values.get(key,1.0)):
                        if matrix is not None and kind in ('lines','strip'):data=[placed(point,matrix) for point in data]
                        if kind=='circles':
                            stroke.Begin(lx.symbol.iSTROKE_CIRCLES,itemColor,1.0)
                            for centre,normal in data:
                                stroke.Vertex(point3(centre),lx.symbol.iSTROKE_ABSOLUTE)
                                stroke.Vertex(point3(normal),lx.symbol.iSTROKE_ABSOLUTE)
                        elif kind=='boxes':
                            stroke.Begin(lx.symbol.iSTROKE_BOXES,itemColor,1.0)
                            for low,high in data:
                                stroke.Vertex(point3(low),lx.symbol.iSTROKE_ABSOLUTE)
                                stroke.Vertex(point3(high),lx.symbol.iSTROKE_ABSOLUTE)
                        else:
                            stroke.Begin(lx.symbol.iSTROKE_LINES if kind=='lines' else lx.symbol.iSTROKE_LINE_STRIP,itemColor,1.0)
                            for point in data:stroke.Vertex(point3(point),lx.symbol.iSTROKE_ABSOLUTE)
                    # A VDB shape's grid, and an iridescent cloud's (one file, no sequence).
                    if name in ('VdbGeometry','IridescentCloudVolume'):self.draw_grid(read,stroke,itemColor,name=='VdbGeometry')
                    if world:self.draw_sea(read,stroke,itemColor,matrix)
                except Exception:
                    # Kept for probes (entities.DRAW_FAULTS), the last of each kind of item; never shown, never raised.
                    try:
                        import traceback
                        entities.DRAW_FAULTS[name]=traceback.format_exc()[-1500:]
                    except Exception:pass
            def draw_sea(self,read,stroke,itemColor,matrix):
                """An Ocean Plane's waves: points where the sea's surface stands at the timeline's moment (ocean_viewport),
                at the item's height, around the viewport's eye. None where Waves in the Viewport is off, or where the
                Ocean nodes override is off (the plane is left out of renders then). Where its material tag names a Modo
                material, that material's sea (ocean_meshes.draw_level)."""
                from moonray_modo import native, ocean_plane, ocean_viewport
                def value(key):
                    channel,kind=kinds[key]
                    index=self.item.ChannelLookup(channel)
                    if kind=='string':return read.String(self.item,index) or ''
                    if kind in ('boolean','integer'):return int(read.Integer(self.item,index))
                    return float(read.Double(self.item,index))
                if not value('viewport_points') or not native.ocean():return
                tag=value('modo_material')
                if tag:
                    # The sea of the Modo material its tag names, as the renders give it that material's (ocean_meshes);
                    # its own where no material has the tag, as the renders do too.
                    from moonray_modo import ocean_meshes
                    if ocean_meshes.draw_level(stroke,self.item.Ident(),tag,matrix[13],max(value('tile_size'),1e-3),
                                               max(value('viewport_spacing'),0.05),max(value('viewport_distance'),1.0),
                                               lx.service.Selection().GetTime()) is not None:return
                params={key:value(key) for key in ocean_plane.OCEAN_KEYS if key in kinds}
                ocean_viewport.draw(stroke,self.item.Ident(),params,lx.service.Selection().GetTime(),matrix[13],
                                    max(value('tile_size'),1e-3),max(value('viewport_spacing'),0.05),max(value('viewport_distance'),1.0),itemColor)
            def draw_grid(self,read,stroke,itemColor,sequenced=True):
                """A VDB shape's grid: the box it fills and points where it is thick (vdb_preview), of the frame's own
                file in a sequence; nothing until they are ready."""
                from moonray_modo import vdb_preview
                prefix=entities.CHANNEL_PREFIX
                def channel(key,kind):
                    index=self.item.ChannelLookup(prefix+key)
                    return read.String(self.item,index) if kind=='s' else read.Float(self.item,index) if kind=='f' else read.Integer(self.item,index)
                model=channel('model','s') or ''
                if not sequenced and channel('shape','i') in (1,2):
                    # An iridescent cloud's built-in patches or pileus: the file the kit makes for their settings
                    # (cloud_patches), drawn once it is made.
                    from moonray_modo import cloud_patches
                    values={key:channel(key,'i' if key in ('seed','patch_detail') else 'f') for key in cloud_patches.SETTINGS}
                    made=cloud_patches.ready(values,cloud_patches.KINDS[channel('shape','i')])
                    if not made:return
                    model=str(made).replace(chr(92),'/')
                    shown=vdb_preview.ready(model,cloud_patches.GRID)
                    if shown and vdb_preview.draw(stroke,shown,itemColor):self.grid_shown=shown
                    return
                if not model:return
                if not sequenced:
                    shown=vdb_preview.ready(model,channel('density_grid','s'))
                    if shown and vdb_preview.draw(stroke,shown,itemColor):self.grid_shown=shown
                    return
                parameters={'model':model,'static':channel('static','i'),'modo_frame_offset':channel('modo_frame_offset','i'),
                            'modo_sequence_hold':channel('modo_sequence_hold','i')}
                found=model
                if entities.vdb_sequenced(parameters):
                    import modo
                    pattern=model if '#' in os.path.basename(model) else entities.vdb_pattern(model)
                    frame=int(round(lx.service.Selection().GetTime()*float(modo.Scene().fps)))+int(parameters['modo_frame_offset'] or 0)
                    found=entities.vdb_frame_file(pattern,frame,bool(parameters['modo_sequence_hold']))
                    if not found:return
                    # Until the frame's own is ready, the last one drawn stands for it.
                    shown=vdb_preview.ready(found,channel('density_grid','s')) or getattr(self,'grid_shown',None)
                else:
                    shown=vdb_preview.ready(found,channel('density_grid','s'))
                if not shown:return
                # Drawn by the geometry adapter, in C++, on the viewport's own stroke object.
                if vdb_preview.draw(stroke,shown,itemColor):self.grid_shown=shown
        return Drawn

    def package(name):
        plan=entities.channels(name)
        Drawn=instance(name)
        limits={channel:entities.limits(name,key) for key,channel,kind,default,choices in plan}
        # The channels the Modo camera's lens gives a MoonRay camera that uses it, and that switch's channel.
        from moonray_modo.camera_convert import taken
        driven={channel for key,channel,kind,default,choices in plan if key in taken(name)}
        switch=next((channel for key,channel,kind,default,choices in plan if key=='modo_lens'),None)
        class Typed(lxu.package.BasicPackage, lxu.package.BasicItemBehaviors, lxifc.ChannelUI):
            def newborn(self,item,original,flags):
                # Called for newly created items, not when a saved scene is loaded. A duplicate keeps
                # the authored values of its source, rather than being reset to today's preferences.
                try:
                    if original is not None and lx.object.Item(original).test():return
                except TypeError:
                    # A fresh item passes a null lx.object.Unknown, not None. Casting it to Item
                    # raises "no interface"; it is the normal no-original case, not a duplicate.
                    pass
                except (RuntimeError,LookupError):
                    return
                # Newborn can run before evaluated channels exist. The high-level modo.Channel
                # helper constructs an evaluated reader even for writes, which fails here.
                # Use the item's own setup context directly, within the creation transaction.
                writer=lx.object.ChannelWrite(item.Context().Channels(lx.symbol.s_ACTIONLAYER_SETUP,0.0))
                for key,value in entities.starting(name).items():
                    try:
                        index=item.ChannelLookup(entities.CHANNEL_PREFIX+key)
                        if writer.Type(item,index)==lx.symbol.i_TYPE_INTEGER:
                            writer.Integer(item,index,int(value))
                        else:
                            writer.Double(item,index,float(value))
                    except (TypeError,ValueError,AttributeError,LookupError,RuntimeError) as exc:
                        lx.out('MoonRay: cannot initialize %s.%s: %s'%(name,key,exc))
            def test_parent(self,item,parent):return True
            def pkg_Attach(self):return Drawn(self.acts)
            def pkg_TestInterface(self,guid):return guid==lx.symbol.u_PACKAGEINSTANCE or guid==lx.symbol.u_VIEWITEM3D
            def pkg_SetupChannels(self,addChan):
                add=lx.object.AddChannel(addChan)
                for key,channel,kind,default,choices in plan:
                    if kind=='boolean':
                        add.NewChannel(channel,lx.symbol.sTYPE_BOOLEAN)
                        add.SetDefault(0.0,int(default))
                    elif kind=='integer':
                        add.NewChannel(channel,lx.symbol.sTYPE_INTEGER)
                        add.SetDefault(0.0,int(default))
                        # No popup names are attached here: Modo keeps the address it is given
                        # and crashed when it later drew the form. choice_command draws the popup.
                    elif kind=='float':
                        add.NewChannel(channel,lx.symbol.sTYPE_FLOAT)
                        add.SetDefault(float(default),0)
                    elif kind=='color':
                        add.NewChannel(channel,lx.symbol.sTYPE_COLOR1)
                        add.SetVector(lx.symbol.sCHANVEC_RGB)
                        vector(add,default)
                    elif kind in ('xy','xyz'):
                        add.NewChannel(channel,lx.symbol.sTYPE_FLOAT)
                        add.SetVector(lx.symbol.sCHANVEC_XY if kind=='xy' else lx.symbol.sCHANVEC_XYZ)
                        vector(add,default)
                    else:
                        add.NewChannel(channel,lx.symbol.sTYPE_STRING)
            def cui_UIHints(self,channelName,hints):
                # Lengths, sizes and angles stop at zero in the form, a vintage lens's and film's numbers where they do.
                low,high=limits.get(channelName,(None,None))
                try:
                    if low is not None:lx.object.UIHints(hints).MinFloat(float(low))
                    if high is not None:lx.object.UIHints(hints).MaxFloat(float(high))
                except Exception:pass
                return lx.result.OK
            # A camera that uses the Modo camera's lens: what that lens gives it (camera_convert.taken) is greyed in its dw
            # tab, where values typed did nothing, and looks again as the switch is turned.
            def cui_Enabled(self,channelName,msg,item,chanRead):
                if channelName not in driven or not switch:return lx.result.OK
                try:
                    held=lx.object.Item(item);read=lx.object.ChannelRead(chanRead)
                    if read.Integer(held,held.ChannelLookup(switch)):return lx.result.CMD_DISABLED
                except Exception:pass
                return lx.result.OK
            def cui_DependencyCount(self,channelName):return 1 if channelName in driven and switch else 0
            def cui_DependencyByIndexName(self,channelName,index):return ('camera',switch)
            def cui_DependencyByIndex(self,channelName,index):return (lx.service.Scene().ItemTypeLookup('camera'),switch)
        return Typed

    def chosen(name):
        import modo
        return [item for item in modo.Scene().selected if entities.class_of(item)==name]

    def kinds(category):
        """The classes of a kind: a category by name, or the classes themselves."""
        # What a display filter takes in may be another display filter, made new from the picker as well.
        if category=='renderoutput':return entities.classes('displayfilter')
        if category=='sun':return ['DistantLight']
        return entities.classes(category) if isinstance(category,str) else list(category)

    def sun_lights(scene):
        """The names of the scene's directional lights (Modo's, and MoonRay's Distant Lights, which are Modo's too)."""
        try:return sorted({item.name for item in scene.items('sunLight',superType=False)})
        except (LookupError,RuntimeError,TypeError):return []

    def rain_sun(item,scene,title='Rain Volume',toward_sun=False):
        """A new rain volume's sun (the user, 2026-12-09: set when it is made): the scene's one directional light, or the
        one the user picks where there are several, or a new one where there is none; then the curtain stood where its
        rainbow shows, across the ground from the sun and facing the render camera."""
        import math,modo
        prefix=entities.CHANNEL_PREFIX;suns=sun_lights(scene)
        if not suns:
            if not editor_style.ask(title,'Its bows and rings need a sun, and the scene has no directional light. Add one as the sun?','Add a Sun','No'):
                return
            taken={other.name for other in scene.items()};label,count='Sun',1
            while label in taken:
                count+=1;label='Sun %d'%count
            sun=entities.make_item(scene,'DistantLight',label)
            for key,value in entities.starting('DistantLight').items():
                try:sun.channel(prefix+key).set(value)
                except (TypeError,ValueError,AttributeError,LookupError,RuntimeError):pass
            # Low behind the view, 30 degrees up, so that its bow stands above the ground ahead.
            modo.LocatorSuperType(sun).rotation.set((math.radians(-30.0),0.0,0.0))
            suns=[sun.name]
        if len(suns)>1:
            editor_style.say(title,'The scene has %d directional lights: choose the one that is the sun under %s > Sun (%s).'
                             %(len(suns),title.split()[0],', '.join(suns)))
            return
        item.channel(prefix+'modo_sun').set(suns[0])
        camera=scene.renderCamera
        if camera is None:return
        try:
            from moonray_modo.host import world_matrix
            if toward_sun:
                # An ice cloud: toward the sun, facing the camera, its halos about the sun.
                placed=entities.ice_place(world_matrix(camera),world_matrix(scene.item(suns[0])))
                if placed:
                    where,turns=placed;locator=modo.LocatorSuperType(item)
                    locator.position.set(where);locator.rotation.set(turns)
                    if item.type==entities.item_type('IridescentCloudVolume'):
                        # Its VDB about a kilometre across, as such clouds are (a file's units are its maker's).
                        from moonray_modo import vdb_preview
                        found=vdb_preview.extent(text(item,prefix+'model'),text(item,prefix+'density_grid'))
                        if found and max(found)>0:locator.scale.set((1000.0/max(found),)*3)
                return
            size=[float(item.channel(prefix+'modo_size.'+axis).get()) for axis in 'XYZ']
            placed=entities.rain_place(world_matrix(camera),world_matrix(scene.item(suns[0])),size)
            if placed:
                where,turn=placed;locator=modo.LocatorSuperType(item)
                locator.position.set(where);locator.rotation.set((0.0,turn,0.0))
        except (TypeError,ValueError,AttributeError,LookupError,RuntimeError):pass

    def candidates(category,excluding=()):
        """The names of the scene's MoonRay items of one kind, for a picker."""
        import modo
        scene=modo.Scene();names=[]
        if category=='mesh':
            # A mesh light emits from a real mesh, so these are the scene's Modo meshes.
            return sorted({item.name for item in scene.items('mesh',superType=False)})
        if category=='sun':
            # The scene's directional lights: Modo's own and MoonRay's (a Modo directional light with its package).
            return sun_lights(scene)
        if category=='renderoutput':
            # The render's outputs first, as the Outputs window and the AOV list name them.
            try:
                from moonray_modo import properties,scene_settings
                custom=scene_settings.complete(properties.scene_settings()).get('custom_aovs',[])
            except Exception:custom=[]
            filters=[]
            for name in kinds(category):
                try:filters+=[item.name for item in entities.items_of(scene,name) if item.id not in excluding]
                except (LookupError,RuntimeError,TypeError):pass
            return entities.output_names(custom)+sorted(set(filters))
        for name in kinds(category):
            try:names+=[item.name for item in entities.items_of(scene,name) if item.id not in excluding]
            except (LookupError,RuntimeError,TypeError):pass
        return sorted(set(names))

    class Listed(lxu.command.BasicCommand):
        """A command with one queried popup argument that follows the selection."""
        ALSO=()  # the notifiers it follows besides
        def __init__(self):
            super().__init__()
            self.dyna_Add('value',lx.symbol.sTYPE_INTEGER)
            self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def cmd_NotifyAddClient(self,argidx,client):
            if not getattr(self,'_notifications',None):
                self._notifications=lxu.command.NotifierHost()
                # Value, enabled state and the list itself (+t): a popup's choices change with the selected item.
                self._notifications.add('select.event','item +vdt')
                for notifier in self.ALSO:self._notifications.add(notifier,'')
            self._notifications.add_client(client)
        def cmd_NotifyRemoveClient(self,client):
            if getattr(self,'_notifications',None):self._notifications.rem_client(client)

    def text(item,channel):
        try:return str(item.channel(channel).get() or '').strip()
        except (TypeError,ValueError,AttributeError,LookupError,RuntimeError):return ''

    def choice_command(name,key,channel):
        """A popup for an attribute with named values."""
        labels=entities.choice_labels(name,key)
        numbers=[number for number,_,_ in labels]
        # A light's own Presence Shadows: Automatic Presence Shadows (Preferences) decides, and says so when it changes.
        from moonray_modo import property_notifications
        automatic=key=='presence_shadows'
        class Choice(Listed):
            ALSO=(property_notifications.NAME,) if automatic else ()
            def arg_UIValueHints(self,index):return _same(Popup,[(internal,label) for _,internal,label in labels])
            def basic_Enable(self,msg):
                if automatic:
                    from moonray_modo.presence_shadows import automatic as presence_automatic
                    if presence_automatic():return False
                return bool(chosen(name))
            def cmd_Query(self,index,query):
                values=lx.object.ValueArray(query)
                for item in chosen(name):
                    try:value=int(item.channel(channel).get())
                    except (TypeError,ValueError,AttributeError,LookupError,RuntimeError):value=numbers[0]
                    values.AddInt(numbers.index(value) if value in numbers else 0)
            def basic_Execute(self,msg,flags):
                index=self.dyna_Int(0)
                if not 0<=index<len(numbers):raise ValueError('Invalid choice')
                for item in chosen(name):item.channel(channel).set(numbers[index])
        return Choice

    def spaced(name):
        """EnvLight -> Env Light, for a popup entry."""
        words=''
        for c in name.replace('_',' '):
            if c.isupper() and words and words[-1].islower():words+=' '
            words+=c
        return words

    def create(category,index):
        """Add a new MoonRay item of the index-th class of a kind, under a name no other item has."""
        import modo
        scene=modo.Scene();name=kinds(category)[index]
        # The kit's own items (Ocean Plane, Backplate) are each part of a Source Override: offered only while it is on.
        refused=entities.override_off(name)
        if refused:
            raise ValueError(refused)
        taken={item.name for item in scene.items()}
        label,count=entities.display(name),1
        while label in taken:
            count+=1;label='%s %d'%(entities.display(name),count)
        item=scene.addItem(entities.item_type(name),name=label)
        for key,value in entities.starting(name).items():
            try:item.channel(entities.CHANNEL_PREFIX+key).set(value)
            except (TypeError,ValueError,AttributeError,LookupError,RuntimeError):pass
        return item.name

    def offered(category,held=()):
        """What a picker lists: the scene's items of the kind, then one entry per class to make a new one."""
        existing=[n for n in candidates(category,{item.id for owner in entities.classes() for item in chosen(owner)}) if n not in held]
        return existing,([] if category=='mesh' else ['New '+entities.display(n) for n in kinds(category)])

    def pick_command(name,channel,category):
        """A popup of the MoonRay items an attribute can point at: none, those in the scene, or a new one."""
        class Pick(Listed):
            def arg_UIValueHints(self,index):
                existing,fresh=offered(category)
                return _same(Popup,[('none','(none)')]+[('item%d'%i,label) for i,label in enumerate(existing)]
                             +[('new%d'%i,label) for i,label in enumerate(fresh)])
            def basic_Enable(self,msg):return bool(chosen(name))
            def cmd_Query(self,index,query):
                values=lx.object.ValueArray(query);existing,_=offered(category)
                for item in chosen(name):
                    current=text(item,channel)
                    values.AddInt(existing.index(current)+1 if current in existing else 0)
            def basic_Execute(self,msg,flags):
                existing,fresh=offered(category);index=self.dyna_Int(0)
                if not 0<=index<=len(existing)+len(fresh):raise ValueError('That item is no longer in the scene')
                items=chosen(name)
                value='' if index==0 else existing[index-1] if index<=len(existing) else create(category,index-1-len(existing))
                for item in items:item.channel(channel).set(value)
        return Pick

    def relist(items):
        """Select the items again as they were, which has the popups that follow them list what they now hold: what
        was just attached or detached showed only once the item was chosen again."""
        try:
            import modo
            scene=modo.Scene();before=list(scene.selected)
            scene.select(before or items)
        except Exception:
            pass

    def held_names(item,channel):
        return [part.strip() for part in text(item,channel).split(',') if part.strip()]

    def append_command(name,channel,category):
        """A popup that attaches one more MoonRay item, from the scene or newly made, to an
        attribute that holds several."""
        class Append(Listed):
            def lists(self):
                items=chosen(name)
                return offered(category,held_names(items[0],channel) if len(items)==1 else ())
            def arg_UIValueHints(self,index):
                existing,fresh=self.lists()
                return _same(Popup,[('choose','(choose)')]+[('item%d'%i,label) for i,label in enumerate(existing)]
                             +[('new%d'%i,label) for i,label in enumerate(fresh)])
            def basic_Enable(self,msg):return bool(chosen(name))
            def cmd_Query(self,index,query):
                values=lx.object.ValueArray(query)
                for item in chosen(name):values.AddInt(0)
            def basic_Execute(self,msg,flags):
                existing,fresh=self.lists();index=self.dyna_Int(0)-1
                if index<0:return
                if index>=len(existing)+len(fresh):raise ValueError('That item is no longer in the scene')
                items=chosen(name)
                added=existing[index] if index<len(existing) else create(category,index-len(existing))
                for item in items:
                    held=held_names(item,channel)
                    if added not in held:item.channel(channel).set(', '.join(held+[added]))
                relist(items)
        return Append

    def remove_command(name,channel):
        """A popup that detaches one of the items an attribute holds; the item itself stays in the scene."""
        class Remove(Listed):
            def held(self):
                names=[]
                for item in chosen(name):names+=[n for n in held_names(item,channel) if n not in names]
                return names
            def arg_UIValueHints(self,index):
                return _same(Popup,[('choose','(choose to detach)')]+[('item%d'%i,label) for i,label in enumerate(self.held())])
            def basic_Enable(self,msg):return bool(self.held())
            def cmd_Query(self,index,query):
                values=lx.object.ValueArray(query)
                for item in chosen(name):values.AddInt(0)
            def basic_Execute(self,msg,flags):
                names=self.held();index=self.dyna_Int(0)-1
                if index<0:return
                if index>=len(names):raise ValueError('That item is no longer attached')
                items=chosen(name)
                for item in items:
                    item.channel(channel).set(', '.join(n for n in held_names(item,channel) if n!=names[index]))
                relist(items)
        return Remove

    def browse_command(name,channel,label):
        """A file dialog whose answer goes into a path attribute."""
        class Browse(lxu.command.BasicCommand):
            def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
            def basic_Enable(self,msg):return bool(chosen(name))
            def basic_Execute(self,msg,flags):
                import modo
                items=chosen(name)
                if not items:return
                # Images or volume files by what the attribute is for, with every file as the other choice.
                wanted=(('vdb','OpenVDB files','*.vdb') if 'vdb' in channel or channel.endswith('model') else
                        ('images','Images','*.exr;*.hdr;*.tx;*.tif;*.tiff;*.png;*.jpg;*.jpeg;*.tga'))
                try:path=modo.dialogs.customFile('fileOpen','Choose '+label,(wanted[0],'all'),(wanted[1],'All files'),(wanted[2],'*.*'))
                except RuntimeError:return
                if not path:return
                if name=='IridescentCloudVolume' and channel==entities.CHANNEL_PREFIX+'model':
                    for item in items:cloud_file(item,str(path))
                    return
                for item in items:item.channel(channel).set(str(path).replace('\\','/'))
        return Browse

    def cloud_file(item,path):
        """An iridescent cloud's VDB file, chosen: Shape set to VDB File (picking a file means the file is wanted, where a
        new cloud starts as built-in patches), and the cloud sized to about a kilometre across, as one made with a file
        is (rain_sun), unless sized by hand: left at 1, or at the size given for its file before, it takes the new
        file's. The user, 2026-12-19: "i set shape to vdb and it doesn't render": a VDB some 5 units across was 5 m of
        cloud 3 km away."""
        import modo
        from moonray_modo import vdb_preview
        prefix=entities.CHANNEL_PREFIX
        before=text(item,prefix+'model');grid=text(item,prefix+'density_grid') or 'density'
        item.channel(prefix+'model').set(str(path).replace(chr(92),'/'))
        try:item.channel(prefix+'shape').set(0)
        except (TypeError,ValueError,AttributeError,LookupError,RuntimeError):pass
        def kilometre(model):
            found=vdb_preview.extent(model,grid) if model else None
            return 1000.0/max(found) if found and max(found)>0 else None
        try:
            wanted=kilometre(str(path))
            if wanted is None:return
            locator=modo.LocatorSuperType(item);now=[float(v) for v in locator.scale.get()]
            earlier=kilometre(before) if before and before!=str(path) else None
            if (all(abs(v-1.0)<1e-6 for v in now)
                    or (earlier and all(abs(v-earlier)<=1e-6*max(1.0,earlier) for v in now))):
                locator.scale.set((wanted,)*3)
        except (TypeError,ValueError,AttributeError,LookupError,RuntimeError):pass

    def load_vdb(item,path):
        """Give a VDB shape its file, and what it needs to show as one: the file's first grid as its density, and
        a VDB volume inside it. Without the volume the shape renders as nothing, or as the box it sits in."""
        import modo
        prefix=entities.CHANNEL_PREFIX;scene=modo.Scene()
        # The file as chosen: its file setting (Static or Sequence) says whether its numbered siblings are the frames
        # (entities.resolve_vdb).
        item.channel(prefix+'model').set(str(path).replace(chr(92),'/'))
        # A file that is one frame of a numbered sequence (EmberGen's, Houdini's...) plays with the timeline at once:
        # static is unticked for it, where it was left ticked and the timeline did nothing (a tester's report). Ticked
        # again, the shape shows the one file chosen.
        if entities.vdb_pattern(str(path))!=str(path):
            try:
                item.channel(prefix+'static').set(0)
                frames=entities.vdb_sequence(entities.vdb_pattern(str(path)))
                lx.out('MoonRay: %s is one of %d numbered VDB files: played as a sequence (static unticked).'%(os.path.basename(str(path)),len(frames)))
            except (LookupError,RuntimeError,TypeError,ValueError):pass
        grids=entities.vdb_grids(str(path))
        if grids and text(item,prefix+'density_grid') not in grids:
            item.channel(prefix+'density_grid').set('density' if 'density' in grids else grids[0])
        for other in ('emission_grid','velocity_grid'):
            if text(item,prefix+other) and text(item,prefix+other) not in grids:item.channel(prefix+other).set('')
        if not text(item,prefix+'modo_volume'):
            taken={other.name for other in scene.items()}
            label,count='VDB Volume',1
            while label in taken:
                count+=1;label='VDB Volume %d'%count
            volume=scene.addItem(entities.item_type('VdbVolume'),name=label)
            item.channel(prefix+'modo_volume').set(volume.name)

    def ask_vdb():
        """A VDB file chosen in a file dialog, or None."""
        import modo
        try:return modo.dialogs.customFile('fileOpen','Choose a VDB file',('vdb','all'),('OpenVDB files','All files'),('*.vdb','*.*')) or None
        except RuntimeError:return None

    def volume_file(volume,path):
        """A VDB volume's file: MoonRay keeps it on the VDB shape that names the volume (VdbGeometry's model), which is
        given it, or made for it where there is none, so that a VDB volume added alone shows its file."""
        import modo
        from pathlib import Path as FilePath
        scene=modo.Scene();prefix=entities.CHANNEL_PREFIX
        shapes=[i for i in scene.items(entities.item_type('VdbGeometry')) if text(i,prefix+'modo_volume')==volume.name]
        if not shapes:
            shape=entities.make_item(scene,'VdbGeometry','VDB '+FilePath(str(path)).stem)
            for key,value in entities.starting('VdbGeometry').items():
                try:shape.channel(prefix+key).set(value)
                except (TypeError,ValueError,AttributeError,LookupError,RuntimeError):pass
            shape.channel(prefix+'modo_volume').set(volume.name)
            shapes=[shape]
        for shape in shapes:load_vdb(shape,path)
        return shapes

    def scene_names(mode,item,channel):
        """What there is to choose from for an attribute that used to be typed."""
        import modo
        scene=modo.Scene()
        if mode=='grid':
            # The grids of the item's own volume file; the usual names until it has one that can be read.
            source=text(item,entities.CHANNEL_PREFIX+('model' if item.type==entities.item_type('VdbGeometry') else 'vdb_map'))
            return entities.vdb_grids(source) or ['density','temperature','flame','vel']
        if mode=='label':
            found=set()
            for owner in entities.classes():
                if channel[len(entities.CHANNEL_PREFIX):] not in entities.catalog()[owner]['attributes']:continue
                try:found.update(text(other,channel) for other in entities.items_of(scene,owner))
                except (LookupError,RuntimeError,TypeError):pass
            return sorted(found-{''})
        if mode=='material':
            found=set()
            for mask in scene.items('mask'):
                try:found.add(str(mask.channel('ptag').get() or ''))
                except (TypeError,ValueError,AttributeError,LookupError,RuntimeError):pass
            return sorted(found-{''})
        if mode=='uv':
            found=set()
            for mesh in scene.items('mesh',superType=False):
                try:found.update(vmap.name for vmap in mesh.geometry.vmaps.uvMaps)
                except (TypeError,ValueError,AttributeError,LookupError,RuntimeError):pass
            return sorted(found)
        return []

    def option_command(name,channel,mode,label):
        """A popup in place of a box to type in: a file from a dialog, a grid of the volume file, a name
        already in use (or a new one), a material or a UV map of the scene."""
        action={'file':'Choose file...','clip':'Load image...','label':'New label...'}.get(mode)
        class Option(Listed):
            def values(self):
                items=chosen(name)
                if not items:return []
                current=text(items[0],channel)
                found=[] if mode=='file' else loaded_images() if mode=='clip' else scene_names(mode,items[0],channel)
                return found+([current] if current and current not in found else [])
            def shown(self,value):
                return value.replace('\\','/').rsplit('/',1)[-1] if mode in ('file','clip') else value
            def arg_UIValueHints(self,index):
                values=self.values()
                return _same(Popup,[('none','(none)')]+[('value%d'%i,self.shown(v)) for i,v in enumerate(values)]+([('action',action)] if action else []))
            def basic_Enable(self,msg):return bool(chosen(name))
            def cmd_Query(self,index,query):
                held=lx.object.ValueArray(query);values=self.values()
                for item in chosen(name):
                    current=text(item,channel)
                    held.AddInt(values.index(current)+1 if current in values else 0)
            def basic_Execute(self,msg,flags):
                values=self.values();index=self.dyna_Int(0);items=chosen(name)
                if not items or index<0:return
                if index==0:value=''
                elif index<=len(values):value=values[index-1]
                elif mode=='clip':
                    import modo
                    try:path=modo.dialogs.customFile('fileOpen','Choose '+label,('images','all'),('Images','All files'),
                                                      ('*.exr;*.hdr;*.tx;*.tif;*.tiff;*.png;*.jpg;*.jpeg;*.tga','*.*'))
                    except RuntimeError:return
                    if not path:return
                    value=str(path).replace('\\','/')
                elif mode=='file':
                    import modo
                    # Images or volume files by what the attribute is for, with every file as the other choice.
                    wanted=(('vdb','OpenVDB files','*.vdb') if 'vdb' in channel or channel.endswith('model') else
                            ('images','Images','*.exr;*.hdr;*.tx;*.tif;*.tiff;*.png;*.jpg;*.jpeg;*.tga'))
                    try:path=modo.dialogs.customFile('fileOpen','Choose '+label,(wanted[0],'all'),(wanted[1],'All files'),(wanted[2],'*.*'))
                    except RuntimeError:return
                    if not path:return
                    value=str(path).replace('\\','/')
                    if name=='VdbGeometry' and channel==entities.CHANNEL_PREFIX+'model':
                        for item in items:load_vdb(item,value)
                        return
                    if name=='IridescentCloudVolume' and channel==entities.CHANNEL_PREFIX+'model':
                        for item in items:cloud_file(item,value)
                        return
                else:
                    typed,accepted=editor_style.prompt('New '+label,'Letters, numbers and underscores:')
                    value=''.join(c for c in str(typed).strip().replace(' ','_') if c.isalnum() or c=='_')
                    if not accepted or not value:return
                if mode=='clip' and value:add_image(value)
                for item in items:item.channel(channel).set(value)
        return Option

    def loaded_images():
        """The files of Modo's loaded still images (its Clips), as the Backplate's image fields offer them."""
        import modo
        found=[]
        try:
            for clip in modo.Scene().items('videoStill'):
                try:path=str(clip.channel('filename').get() or '').replace('\\','/')
                except (TypeError,ValueError,AttributeError,LookupError,RuntimeError):continue
                if path and path not in found:found.append(path)
        except (LookupError,RuntimeError,TypeError):pass
        return found

    def add_image(path):
        """An image chosen for the Backplate loaded into Modo's images (Clips) where it is not already, so that it is
        there with the scene's other images (saved, packed and relinked with them)."""
        wanted=path.replace('\\','/').lower()
        if any(held.lower()==wanted for held in loaded_images()):return
        try:lx.eval('!clip.addStill {%s}'%path)
        except Exception:pass

    def ramp_command(name,label,keys):
        """Opens the ramp editor on the three lists that make one ramp."""
        attributes=entities.catalog()[name]['attributes']
        kinds=[attributes[key]['type'] for key in keys]
        channels=[entities.CHANNEL_PREFIX+key for key in keys]
        class Ramp(lxu.command.BasicCommand):
            def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
            def basic_Enable(self,msg):return len(chosen(name))==1
            def basic_Execute(self,msg,flags):
                items=chosen(name)
                if len(items)!=1:return
                from moonray_modo import ramp_editor
                texts=ramp_editor.edit(label,kinds,[text(items[0],channel) for channel in channels])
                if texts is None:return
                for channel,value in zip(channels,texts):items[0].channel(channel).set(value)
        return Ramp

    for i,name in enumerate(entities.classes()):
        for k,(label,positions,values,interpolations) in enumerate(entities.RAMPS.get(name,[])):
            lx.bless(ramp_command(name,label,(positions,values,interpolations)),'moonray.entity.ramp%d_%d'%(i,k))

    for i,name in enumerate(entities.classes()):
        attributes=entities.catalog()[name]['attributes']
        for j,(key,channel,kind,default,choices) in enumerate(entities.channels(name)):
            spec=attributes[key];category=entities.reference_category(spec);shown=entities.presentation(name,key)
            if shown in ('file','clip','grid','label','material','uv'):
                lx.bless(option_command(name,channel,shown,spec.get('label',key.replace('_',' '))),'moonray.entity.option%d_%d'%(i,j))
            elif shown in ('hidden','ramp'):pass
            elif choices:lx.bless(choice_command(name,key,channel),'moonray.entity.choice%d_%d'%(i,j))
            elif category and spec['type']=='SceneObject*':
                # A portal shows an environment or a distant light, not any light.
                if (name,key)==('PortalLight','light'):category=('EnvLight','DistantLight')
                if name=='VintageCamera' and key in ('front_filter', 'front_filter_2', 'front_filter_3', 'front_filter_4'):category=('VintageFilter',)
                # A rain volume's sun: any of the scene's directional lights, MoonRay's or Modo's own.
                if name in ('RainVolume','FogVolume','IceCloudVolume','IridescentCloudVolume') and key=='modo_sun':category='sun'
                # And only a real mesh can be a mesh light's surface, or a bake camera's subject.
                if key=='geometry':category="mesh"
                lx.bless(pick_command(name,channel,category),'moonray.entity.pick%d_%d'%(i,j))
            elif category:
                lx.bless(append_command(name,channel,category),'moonray.entity.append%d_%d'%(i,j))
                lx.bless(remove_command(name,channel),'moonray.entity.remove%d_%d'%(i,j))

    for name in entities.classes():
        if name in entities.VIEWED_CAMERAS:
            # A MoonRay camera with a view is Modo's own camera with this package, its attributes as channels: Modo
            # lists it, looks through it by its lens and draws its resolution gate, as for any camera.
            pkg=package(name)
            pkg.pkg_Attach=lambda self:lxu.package.BasicPackageInstance(self.acts)
            pkg.pkg_TestInterface=lambda self,guid:guid==lx.symbol.u_PACKAGEINSTANCE
            lx.bless(pkg,entities.camera_package(name),{lx.symbol.sSRV_USERNAME:entities.display(name)})
            # Its item type from before stays, so that scenes saved with one load; each is made a Modo camera with
            # the package as it loads (Upgrade, below).
            legacy=package(name)
            legacy.pkg_Attach=lambda self:lxu.package.BasicPackageInstance(self.acts)
            legacy.pkg_TestInterface=lambda self,guid:guid==lx.symbol.u_PACKAGEINSTANCE
            lx.bless(legacy,entities.item_type(name),{lx.symbol.sPKG_SUPERTYPE:'camera',lx.symbol.sSRV_USERNAME:entities.display(name)})
        elif name in entities.NATIVE_LIGHTS:
            # A MoonRay light is Modo's own light of its kind with this package, its attributes as channels: Modo draws,
            # selects and sizes it as any light of that kind (the user, 2026-12-05).
            pkg=package(name)
            pkg.pkg_Attach=lambda self:lxu.package.BasicPackageInstance(self.acts)
            pkg.pkg_TestInterface=lambda self,guid:guid==lx.symbol.u_PACKAGEINSTANCE
            lx.bless(pkg,entities.light_package(name),{lx.symbol.sSRV_USERNAME:entities.display(name)})
            # Its item type from before stays, a locator as it was, so that scenes saved with one load; each is made a
            # Modo light with the package as it loads (UpgradeLight, below).
            lx.bless(package(name),entities.item_type(name),{lx.symbol.sPKG_SUPERTYPE:'locator',lx.symbol.sSRV_USERNAME:entities.display(name)})
        else:
            lx.bless(package(name),entities.item_type(name),{lx.symbol.sPKG_SUPERTYPE:'locator',lx.symbol.sSRV_USERNAME:entities.display(name)})
    try:lens_modifiers()
    except Exception as exc:
        lx.out('MoonRay cameras will not frame the viewport as they render: %s'%exc)

    class Upgrade(lxu.command.BasicCommand):
        """A MoonRay camera item of the type from before made Modo's own camera with the MoonRay package, by Modo's
        Change Type: its name, place, parent, children, animation and MoonRay values are kept, and so is its part in
        the render camera, the Camera Sequence and the dicing camera."""
        def __init__(self):
            super().__init__()
            self.dyna_Add('item',lx.symbol.sTYPE_STRING)
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Execute(self,msg,flags):
            import modo
            from moonray_modo import camera_convert
            scene=modo.Scene()
            try:item=scene.item(self.dyna_String(0))
            except LookupError:return
            name=entities.class_of(item)
            if name is None or not item.type.startswith(entities.TYPE_PREFIX):return
            values={}
            for key,channel,kind,default,choices in entities.channels(name):
                try:values[channel]=item.channel(channel).get()
                except Exception:pass
            old=item.id
            render=scene.renderCamera is not None and scene.renderCamera.id==old
            lx.eval('select.item {%s} set'%old)
            lx.eval('item.setType camera')
            made=[i for i in modo.Scene().selected if i.type=='camera']
            if not made:
                lx.out('MoonRay: %s could not be made a Modo camera.'%item.name);return
            camera=made[-1]
            camera.PackageAdd(entities.camera_package(name))
            for channel,value in values.items():
                try:camera.channel(channel).set(value)
                except Exception:pass
            if render:lx.eval('render.camera {%s}'%camera.id)
            camera_convert.retarget(old,camera.id)
            lx.out('MoonRay: %s is now a Modo camera with its MoonRay settings.'%camera.name)

    lx.bless(Upgrade,'moonray.camera.upgrade')

    class UpgradeLight(lxu.command.BasicCommand):
        """A MoonRay light item of the type from before (a locator) made Modo's own light of its kind with the MoonRay
        package, by Modo's Change Type: its name, place, parent, children and animation are kept, its MoonRay values
        put on the package's channels and its size on the Modo light's own (entities.set_modo_light_size)."""
        def __init__(self):
            super().__init__()
            self.dyna_Add('item',lx.symbol.sTYPE_STRING)
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Execute(self,msg,flags):
            import modo
            scene=modo.Scene()
            try:item=scene.item(self.dyna_String(0))
            except LookupError:return
            name=entities.class_of(item)
            if name not in entities.NATIVE_LIGHTS or not item.type.startswith(entities.TYPE_PREFIX):return
            values={}
            for key,channel,kind,default,choices in entities.channels(name):
                for suffix in ('','.R','.G','.B','.X','.Y','.Z'):
                    try:values[channel+suffix]=item.channel(channel+suffix).get()
                    except Exception:pass
            parameters=entities.from_channels(name,lambda channel:values.get(channel))
            old=item.id
            lx.eval('select.item {%s} set'%old)
            lx.eval('item.setType %s'%entities.NATIVE_LIGHTS[name])
            made=[i for i in modo.Scene().selected if i.type==entities.NATIVE_LIGHTS[name]]
            if not made:
                lx.out('MoonRay: %s could not be made a Modo light.'%item.name);return
            light=made[-1]
            light.PackageAdd(entities.light_package(name))
            for channel,value in values.items():
                try:light.channel(channel).set(value)
                except Exception:pass
            entities.set_modo_light_size(light,name,parameters)
            from moonray_modo import light_convert
            light_convert.retarget(old,light.id)
            lx.out('MoonRay: %s is now a Modo %s with its MoonRay settings.'%(light.name,entities.NATIVE_LIGHTS[name]))

    lx.bless(UpgradeLight,'moonray.light.upgrade')

    light_types={entities.item_type(name) for name in entities.NATIVE_LIGHTS}

    def upgrade(identity):
        try:
            import modo
            command='moonray.light.upgrade' if modo.Scene().item(identity).type in light_types else 'moonray.camera.upgrade'
            lx.eval('%s {%s}'%(command,identity))
        except Exception:pass

    legacy_types={entities.item_type(name) for name in entities.VIEWED_CAMERAS}|light_types

    def upgrade_all():
        """Every MoonRay camera and light of the type from before in the scene made a Modo camera or light; and every
        MoonRay light made a Modo light without a light material given one (moonray.light.materials)."""
        try:
            import modo
            for item in [item for item in modo.Scene().items() if item.type in legacy_types]:
                upgrade(item.id)
        except Exception:pass
        try:
            import modo
            if entities.lacking_light_material(modo.Scene()):lx.eval('moonray.light.materials')
        except Exception:pass

    class LightMaterials(lxu.command.BasicCommand):
        """Each MoonRay light made a Modo light that has no light material (a scene saved after its MoonRay lights were
        made Modo lights by Change Type, which gives them none) given one, its Light Colour the MoonRay colour the light
        carries: Modo's Light Colour then drives it, as on any Modo light (the user, 2026-12-07)."""
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Execute(self,msg,flags):
            import modo
            for item in entities.lacking_light_material(modo.Scene()):
                try:
                    entities.give_light_material(item,entities.class_of(item))
                    lx.out('MoonRay: %s is given a light material, its Light Colour its MoonRay colour.'%item.name)
                except Exception as exc:
                    lx.out('MoonRay: %s could not be given a light material (%s).'%(item.name,exc))
    lx.bless(LightMaterials,'moonray.light.materials')

    # ---- Seas on Modo's own meshes in the viewport (ocean_meshes) ---------------------------------------------------
    # A mesh wearing a material whose graph displaces by an Ocean node carries this package, whose drawing is the points
    # of its sea; it is added as that material's settings are written, and to such meshes of a scene as it is opened.
    class OceanPointsDrawn(lxu.package.BasicPackageInstance, lxifc.ViewItem3D):
        def vitm_WorldSpace(self):return True
        def vitm_Draw(self,chanRead,strokeDraw,selectionFlags,itemColor):
            # Nothing here may raise: a fault while drawing would repeat on every redraw.
            try:
                from moonray_modo import ocean_meshes
                ocean_meshes.CALLS['vitm']+=1
                read=lx.object.ChannelRead(chanRead);stroke=lx.object.StrokeDraw(strokeDraw)
                rows=lx.object.Matrix(read.ValueObj(self.item,self.item.ChannelLookup('worldMatrix'))).Get4()
                ocean_meshes.draw(self.item,stroke,[float(v) for row in rows for v in row],lx.service.Selection().GetTime())
            except Exception:
                try:
                    import traceback
                    from moonray_modo import ocean_meshes
                    ocean_meshes.FAULTS['draw']=traceback.format_exc()[-1500:]
                except Exception:pass

    class OceanPoints(lxu.package.BasicPackage):
        def pkg_Attach(self):return OceanPointsDrawn(self.acts)
        def pkg_TestInterface(self,guid):return guid==lx.symbol.u_PACKAGEINSTANCE or guid==lx.symbol.u_VIEWITEM3D
    from moonray_modo import ocean_meshes
    lx.bless(OceanPoints,ocean_meshes.PACKAGE,{lx.symbol.sSRV_USERNAME:'MoonRay Ocean Points'})

    class AttachOceanPoints(lxu.command.BasicCommand):
        """The meshes wearing a material whose graph displaces by an Ocean node given the package that draws their sea."""
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Execute(self,msg,flags):
            from moonray_modo import ocean_meshes
            try:ocean_meshes.attach()
            except Exception:pass
    lx.bless(AttachOceanPoints,'moonray.ocean.attachPoints')

    def attach_ocean_points():
        """Once a scene is open: its meshes wearing a sea get the package that draws it, where one does not have it. A
        scene with none is left as it is (no step is added to its undo)."""
        try:
            from moonray_modo import ocean_meshes
            if ocean_meshes.lacking():lx.eval('moonray.ocean.attachPoints')
        except Exception:pass

    # ---- A Backplate's photo in the viewport (backplate_viewport) ----------------------------------------------------
    class BackplateViewport(lxu.command.BasicCommand):
        """Each Backplate's photo shown behind the scene in camera views by a Modo Backdrop under it, as its "backplate
        in the viewport" and its photo say: made, changed or taken away."""
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Execute(self,msg,flags):
            from moonray_modo import backplate_viewport
            try:backplate_viewport.sync()
            except Exception:
                import traceback
                entities.DRAW_FAULTS['backplate_viewport']=traceback.format_exc()[-1500:]
    lx.bless(BackplateViewport,'moonray.backplate.viewport')

    def backplate_viewport_later():
        """Soon after a change (several at once give one step): the Backdrops brought in line where they are not. A scene
        in order is left as it is (no step is added to its undo)."""
        try:
            if getattr(register,'backplates',None) is None:
                from PySide2 import QtCore
                register.backplates=QtCore.QTimer();register.backplates.setSingleShot(True);register.backplates.setInterval(200)
                def run():
                    try:
                        from moonray_modo import backplate_viewport
                        if backplate_viewport.lacking():lx.eval('moonray.backplate.viewport')
                    except Exception:pass
                register.backplates.timeout.connect(run)
            register.backplates.start()
        except Exception:pass

    def slow_skins_watched():
        """From Modo's first scene on: its redraw of a skin put off where that is slow (deferred_meshops)."""
        try:
            from moonray_modo import deferred_meshops
            deferred_meshops.start()
        except Exception:pass

    # The Backplate settings its Backdrop follows, and the camera channels a card's size follows (backplate_viewport).
    from moonray_modo import backplate_viewport as _viewport
    backplate_channels={entities.CHANNEL_PREFIX+key for key in _viewport.PLATE_KEYS}
    camera_channels=set(_viewport.CAMERA_CHANNELS)
    def is_backplate(item):
        """Whether an item is a Backplate; its type looked up the first time, once Modo knows it."""
        if getattr(register,'backplate_type',None) is None:
            register.backplate_type=lx.service.Scene().ItemTypeLookup(entities.item_type('BackplateEnvironment'))
        return item.Type()==register.backplate_type

    class Watcher(lxifc.SceneItemListener):
        """Sees MoonRay cameras of the type from before come in, and has them made Modo cameras once Modo has finished:
        a scene may not be changed from inside the making of an item. A scene being opened tells of no items as they
        are read, so the whole scene is looked through once it is open (and its seas given their points, above)."""
        def sil_SceneCreate(self,scene):
            try:
                from PySide2 import QtCore
                QtCore.QTimer.singleShot(0,upgrade_all)
                QtCore.QTimer.singleShot(0,attach_ocean_points)
                QtCore.QTimer.singleShot(0,backplate_viewport_later)
                QtCore.QTimer.singleShot(0,slow_skins_watched)
                QtCore.QTimer.singleShot(0,quit_release.doors)
            except Exception:pass
        def sil_ItemRemove(self,item):
            try:
                if is_backplate(lx.object.Item(item)):backplate_viewport_later()
            except Exception:pass
        def sil_ChannelValue(self,action,item,index):
            try:
                made=lx.object.Item(item)
                name=made.ChannelName(index)
                if name in backplate_channels and is_backplate(made):backplate_viewport_later()
                elif name in camera_channels and lx.service.Scene().ItemTypeName(made.Type())=='camera':backplate_viewport_later()
            except Exception:pass
        def sil_ItemAdd(self,item):
            try:
                made=lx.object.Item(item)
                if is_backplate(made):backplate_viewport_later()
                kind=lx.service.Scene().ItemTypeName(made.Type())
                if kind.startswith(entities.TYPE_PREFIX) and (kind[len(entities.TYPE_PREFIX):] in entities.VIEWED_CAMERAS
                                                             or kind[len(entities.TYPE_PREFIX):] in entities.NATIVE_LIGHTS):
                    from PySide2 import QtCore
                    identity=made.Ident()
                    QtCore.QTimer.singleShot(0,lambda:upgrade(identity))
            except Exception:pass
    # Kept, or the listener is let go of as soon as this function returns.
    register.watcher=Watcher()
    # Taken out as Modo quits, while Python still stands (quit_release).
    from moonray_modo import changes,opening,quit_release,scene_watch
    quit_release.listen(register.watcher,kinds=(entities.item_type('BackplateEnvironment'),'camera'))
    # And whether a scene stands as it was opened, from the first one on (scene_watch.as_opened).
    scene_watch.start()
    # And what is hidden in it by a command, which only the command tells (changes.hiding).
    changes.watch_hiding(True)
    # And what a preview's start asks of a scene's file, done while Modo opens the scene (opening).
    opening.listen()

    class OceanTime(lxifc.SelectionListener):
        """The timeline moved: the meshes showing a sea drawn again at the new moment (ocean_meshes.redraw; Modo keeps a
        mesh's drawing until the mesh itself changes)."""
        def selevent_Time(self,time):
            try:
                from moonray_modo import ocean_meshes
                ocean_meshes.redraw()
            except Exception:pass
    register.ocean_time=OceanTime()
    try:quit_release.listen(register.ocean_time)
    except Exception as exc:lx.out('MoonRay: seas on meshes will not move with the timeline in the viewport: %s'%exc)

    # ---- Scaling a MoonRay light (or a sized MoonRay item) with Modo's scale tool -----------------------------------
    # The renderers follow an item's scale, but its Width and Height (or Radius) kept the numbers typed. Once a scale
    # is let go of, it is put into the item's size (entities.scaled_size) and the scale set back to 1: the item stays as
    # big as it was scaled to, and its properties say how big that is.
    sized_types={entities.item_type(name):name for name in entities.SCALED_SIZES}
    # Each item's scale and size as they were just before their scale was put into the size: an undo that brings them
    # back is left alone, or the scale tool's own step could never be undone.
    applied={}

    def scale_item(item):
        """The item's scale transform, or None where it has none (never scaled)."""
        import modo
        try:
            found=lx.object.Locator(item.internalItem).GetTransformItem(lx.symbol.iXFRM_SCALE)
            return modo.Item(found) if found else None
        except Exception:return None

    def scale_change(item):
        """What putting an item's scale into its size takes: (its scale channels, its size channels, the new sizes, its class,
        its scale, its sizes), or None where there is nothing to put. An animated scale (or size) is left as it is: the
        renderers follow it, and one value written over its keys held it still in the animation (up to 2026-12-27)."""
        name=sized_types.get(item.type)
        transform=scale_item(item)
        if name is None or transform is None:return None
        scales=[transform.channel('scl.'+axis) for axis in 'XYZ']
        scale=tuple(float(channel.get()) for channel in scales)
        if all(abs(v-1.0)<1e-6 for v in scale):return None
        sizes={key:item.channel(entities.CHANNEL_PREFIX+key) for key in entities.SCALED_SIZES[name]}
        values={key:float(channel.get()) for key,channel in sizes.items()}
        if applied.get(item.id)==(scale,values):return None     # an undo brought this back: leave it
        made=entities.scaled_size(name,values,scale)
        from moonray_modo.camera_navigation import keyed
        if made is None or any(keyed(channel) for channel in scales+list(sizes.values())):return None
        return scales,sizes,made,name,scale,values

    def apply_scale(item):
        """Put the item's scale into its size: True where it changed anything."""
        change=scale_change(item)
        if change is None:return False
        scales,sizes,made,name,scale,values=change
        for key,value in made.items():sizes[key].set(value)
        for channel in scales:channel.set(1.0)
        applied[item.id]=(scale,values)
        if entities.uneven_across(name,scale):entities.SCALED_UNEVENLY[item.id]=True
        return True

    class ApplyScale(lxu.command.BasicCommand):
        """The selected MoonRay lights' (and sized MoonRay items') scale put into their size, the scale set back to 1:
        what the scale tool did, said in their Width, Height or Radius. Run by itself once a scale is let go of."""
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Execute(self,msg,flags):
            import modo
            for item in modo.Scene().selected:
                try:apply_scale(item)
                except Exception:pass
    lx.bless(ApplyScale,'moonray.entity.applyScale')

    def settled():
        """Once the scale has stopped changing and the mouse is let go of: put it into the size. Where there is something to
        put: the command is a step of Modo's undo, and an empty one after an undo took away what could be redone."""
        try:
            import modo
            from PySide2 import QtCore,QtWidgets
            if QtWidgets.QApplication.mouseButtons()!=QtCore.Qt.NoButton:
                register.scaling.start();return
            if any(scale_change(item) is not None for item in modo.Scene().selected):lx.eval('moonray.entity.applyScale')
        except Exception:pass

    class ScaleWatcher(lxifc.SceneItemListener):
        """Sees a scale change and has it put into the size once the scaling has stopped."""
        def sil_ChannelValue(self,action,item,index):
            try:
                made=lx.object.Item(item)
                if made.Type()!=register.scale_type:return
                if not made.ChannelName(index).startswith('scl'):return
                if getattr(register,'scaling',None) is None:
                    from PySide2 import QtCore
                    register.scaling=QtCore.QTimer();register.scaling.setSingleShot(True);register.scaling.setInterval(300)
                    register.scaling.timeout.connect(settled)
                register.scaling.start()
            except Exception:pass
    try:
        register.scale_type=lx.service.Scene().ItemTypeLookup(lx.symbol.sITYPE_SCALE)
        register.scale_watcher=ScaleWatcher()
        from moonray_modo import quit_release
        quit_release.listen(register.scale_watcher,kinds=(lx.symbol.sITYPE_SCALE,))
    except Exception as exc:
        lx.out('MoonRay lights will not take their scale into their size: %s'%exc)

    # The two-way link of a MoonRay camera's lens channels and its Modo camera's own, while it takes Modo's lens
    # (camera_link; a tester, 2026-11-29; the user: "do the two-way link"). An artist's edit to either side is written
    # to the other by moonray.entity.lensLink, its own undo step, once the edit is done. Only edits made while undo is
    # recording are followed: undo and redo, and a scene loading, restore both sides as they were and are left alone
    # (following them would make a new edit at each undo, and undo would never get past it).
    from moonray_modo import camera_link
    register.lens_pending={};register.linking=False
    def lens_writes():
        """What the edits seen since the last run ask to be written: [(camera, [(channel, value)])], the linked cameras whose
        two sides do not agree."""
        import modo
        scene=modo.Scene();found=[]
        for ident,changed in list(register.lens_pending.items()):
            try:
                item=scene.item(ident)
                kind=camera_kind(item)
                if kind not in camera_link.LINKED_CAMERAS or not entities.uses_modo_lens(item,kind):continue
                asked=camera_link.writes(changed,lambda channel:item.channel(channel).get())
                if asked:found.append((item,asked))
            except Exception:pass
        return found

    class LensLink(lxu.command.BasicCommand):
        """Each camera edited since the last run: the other side of each linked channel written to agree."""
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Execute(self,msg,flags):
            from moonray_modo.camera_navigation import keys_everything,write
            found=lens_writes();register.lens_pending={}
            register.linking=True
            try:
                for item,asked in found:
                    for name,value in asked:
                        try:
                            # A number as Modo's own fields give it: a key where the channel has keys (a zoom), not one value over them.
                            if isinstance(value,float):write([item.channel(name)],[value],keys_everything())
                            else:item.channel(name).set(value)
                        except Exception:pass
            finally:
                register.linking=False
    lx.bless(LensLink,'moonray.entity.lensLink')

    def link_lenses():
        try:
            if not register.lens_pending:return
            # Not inside another command (a dialog or menu's event loop): tried again once it is done (host.command_running).
            from moonray_modo.host import command_running
            if command_running():
                register.lens_timer.setInterval(50);register.lens_timer.start();return
            # Only where a side is to be written: the command is a step of Modo's undo. Run after every edit of any camera's
            # lens, and after a camera was deleted, it left an empty one, and Undo had to be pressed twice (0.6 to 2026-12-27).
            if lens_writes():lx.eval('moonray.entity.lensLink')
            else:register.lens_pending={}
        except Exception:pass

    class LensWatcher(lxifc.SceneItemListener):
        """Sees an edit to a linked lens channel of a camera and has the other side follow it."""
        def sil_ChannelValue(self,action,item,index):
            try:
                if register.linking:return
                made=lx.object.Item(item)
                if not made.TestType(register.camera_type):return
                name=made.ChannelName(index)
                if name not in register.lens_watched:return
                # Undo and redo playback, and loading, record no undo: theirs are left alone.
                if lx.service.Undo().State()!=getattr(lx.symbol,'iUNDO_ACTIVE',1):return
                held=register.lens_pending.setdefault(made.Ident(),[])
                # The latest edit of a linked pair is the one followed: its other side's pending edit goes, and it is
                # put last (camera_link.partners).
                drop=camera_link.partners(name)|{name}
                held[:]=[n for n in held if n not in drop]+[name]
                if getattr(register,'lens_timer',None) is None:
                    from PySide2 import QtCore
                    register.lens_timer=QtCore.QTimer();register.lens_timer.setSingleShot(True);register.lens_timer.setInterval(0)
                    register.lens_timer.timeout.connect(link_lenses)
                register.lens_timer.start()
            except Exception:pass
    try:
        register.camera_type=lx.service.Scene().ItemTypeLookup(lx.symbol.sITYPE_CAMERA)
        register.lens_watched=camera_link.watched()
        register.lens_watcher=LensWatcher()
        from moonray_modo import quit_release
        quit_release.listen(register.lens_watcher,kinds=(lx.symbol.sITYPE_CAMERA,))
    except Exception as exc:
        lx.out("MoonRay cameras' lens channels will not follow the Modo camera's: %s"%exc)

    # The first, generic item kept its class and values in a tag. It stays registered so that
    # scenes holding one still load and render; new items use the types above.
    class Entity(lxu.package.BasicPackage, lxu.package.BasicItemBehaviors):
        def test_parent(self,item,parent):return True

    lx.bless(Entity,entities.ITEM_TYPE,{lx.symbol.sPKG_SUPERTYPE:'locator',lx.symbol.sSRV_USERNAME:'MoonRay Item'})

    class Add(lxu.command.BasicCommand):
        def __init__(self):
            super().__init__()
            self.dyna_Add('class',lx.symbol.sTYPE_STRING)
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Enable(self,msg):return True
        def basic_Execute(self,msg,flags):
            import modo
            name=self.dyna_String(0)
            if name not in entities.catalog():raise ValueError('Unknown MoonRay class: '+name)
            # The kit's own items (Ocean Plane, Backplate) are each part of a Source Override: offered only while it is on.
            refused=entities.override_off(name)
            if refused:
                editor_style.say(entities.titled(name),refused,'Warning')
                return
            scene=modo.Scene()
            item=entities.make_item(scene,name,entities.display(name))
            # MoonRay's own starting values make some items do nothing visible; begin with ones that show.
            for key,value in entities.starting(name).items():
                try:item.channel(entities.CHANNEL_PREFIX+key).set(value)
                except (TypeError,ValueError,AttributeError,LookupError,RuntimeError):pass
            if name in entities.VIEWED_CAMERAS and scene.renderCamera is not None:
                try:entities.stand_like(item,scene.renderCamera)
                except (TypeError,ValueError,AttributeError,LookupError,RuntimeError):pass
            if name=='VdbGeometry':
                # A VDB shape is nothing without its file: ask for it now, and set up what shows it.
                try:path=modo.dialogs.customFile('fileOpen','Choose a VDB file',('vdb','all'),('OpenVDB files','All files'),('*.vdb','*.*'))
                except RuntimeError:path=None
                if path:load_vdb(item,path)
            elif name=='VdbVolume':
                # A VDB volume shows a file through the VDB shape that names it: asked for now, the shape is made too.
                path=ask_vdb()
                if path:volume_file(item,path)
            elif name in ('RainVolume','FogVolume','IceCloudVolume','IridescentCloudVolume'):
                # Its curtain (fog bank, ice cloud) is its own; its sun is asked for now, and it stands where its bow (or,
                # an ice cloud, its halo about the sun) shows. An iridescent cloud is a VDB's, asked for now too, and
                # stands toward the sun, where its colours show.
                if name=='IridescentCloudVolume':
                    # Built-in patches from the start (the user, 2026-12-18): a cloud shows at once, a kilometre across, and
                    # a VDB of one's own is a Shape and a file away. Saved scenes' clouds keep their VDB (Shape's default).
                    item.channel(entities.CHANNEL_PREFIX+'shape').set(1)
                try:rain_sun(item,scene,{'FogVolume':'Fog Volume','IceCloudVolume':'Ice Cloud','IridescentCloudVolume':'Iridescent Cloud'}.get(name,'Rain Volume'),
                             toward_sun=name in ('IceCloudVolume','IridescentCloudVolume'))
                except RuntimeError:pass
            scene.select(item)

    lx.bless(Add,'moonray.entity.add')

    class LoadVdb(lxu.command.BasicCommand):
        """Give the selected VDB shapes a file, by path: what choosing one in the properties does, for scripts."""
        def __init__(self):
            super().__init__()
            self.dyna_Add('file',lx.symbol.sTYPE_STRING)
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Enable(self,msg):return bool(chosen('VdbGeometry'))
        def basic_Execute(self,msg,flags):
            for item in chosen('VdbGeometry'):load_vdb(item,self.dyna_String(0))

    lx.bless(LoadVdb,'moonray.entity.loadVdb')

    class VolumeFile(lxu.command.BasicCommand):
        """Load VDB File on a VDB volume: the file goes to the VDB shape that names the volume, made where there is none.
        With a file given (scripts), no dialog."""
        def __init__(self):
            super().__init__()
            self.dyna_Add('file',lx.symbol.sTYPE_STRING);self.basic_SetFlags(0,lx.symbol.fCMDARG_OPTIONAL)
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Enable(self,msg):return bool(chosen('VdbVolume'))
        def basic_Execute(self,msg,flags):
            volumes=chosen('VdbVolume')
            path=self.dyna_String(0) if self.dyna_IsSet(0) else ask_vdb()
            if not path:return
            for volume in volumes:volume_file(volume,path)

    lx.bless(VolumeFile,'moonray.entity.volumeFile')


# A fault here must not keep the rest of the kit from loading.
try:register()
except Exception as exc:
    try:lx.out('MoonRay items are unavailable: %s'%exc)
    except Exception:pass
