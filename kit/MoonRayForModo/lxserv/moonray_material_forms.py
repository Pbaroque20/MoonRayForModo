# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Typed property commands for native MoonRay materials, one per attribute of each shader.

A material's native values live in its MoonRay tag, where the graph editor also keeps them, so
these commands edit that one record. Each takes the kind of argument its attribute is, which is
what lets Modo draw a checkbox, a popup, a number field or a colour swatch for it.
tools/generate_material_item_forms.py writes the forms into material_forms.cfg, numbering the
commands as here and as moonray_material_properties.py does: shader i among the sorted names
after a blank first entry, attribute j in sorted order.
"""
import json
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


class Hints(lxifc.UIValueHints):
    """What Modo needs to draw a control and keep it current: the events that mean its value
    may have changed, and for a popup its (internal name, label) entries, the argument's value
    being the entry's index. Modo only listens for events named here; a control with none kept
    showing the value it was first drawn with."""
    def __init__(self,notifiers,entries=()):self._notifiers,self._entries=notifiers,entries
    def uiv_Flags(self):return lx.symbol.fVALHINT_POPUPS if self._entries else 0
    def uiv_NotifierCount(self):return len(self._notifiers)
    def uiv_NotifierByIndex(self,index):return self._notifiers[index]
    def uiv_PopCount(self):return len(self._entries)
    def uiv_PopUserName(self,index):return self._entries[index][1]
    def uiv_PopInternalName(self,index):return self._entries[index][0]


def register():
    from moonray_modo import properties,shader_library,material_override,property_notifications,node_defaults,graph_images,ramps
    from moonray_modo.materials import selected
    TYPES=['']+sorted(shader_library.catalog())

    def matching(shader):
        items=selected()
        # Asked by every control at every refresh: each material's summary is found once for each version of its tag.
        if items and all(material_override.summary(item)==(True,shader) for item in items):
            return items
        return []

    WATCHED=(('select.event','item +v'),(property_notifications.NAME,''))

    def driven(items,keys):
        """The type of the graph node wired to one of these inputs of any of the items, or None: such an input is the
        graph's, greyed here, and a value typed in would have cut the wire."""
        for item in items:
            for key in keys:
                found=material_override.driver(item,key)
                if found:return found
        return None

    def refuse(found,key):
        raise ValueError('%s is driven by a %s node in the graph editor: disconnect it there to set a value here.'%(key.replace('_',' ').capitalize(),found))

    def command(shader,key,spec):
        kind=spec['type']
        # What is not kept is what the material starts with: MoonRay's default, or the plugin's own start.
        try:default=node_defaults.start(shader,key,spec)
        except ValueError:default=None
        enum=spec.get('enum')
        if enum:
            ordered=sorted(((int(v),str(k)) for k,v in enum.items()))
            numbers=[number for number,_ in ordered]
            labels=[(('choice%d'%number),' '.join(word.capitalize() for word in label.replace('_',' ').split())) for number,label in ordered]
        if kind=='Bool':how,argument='boolean',lx.symbol.sTYPE_BOOLEAN
        elif enum:how,argument='choice',lx.symbol.sTYPE_INTEGER
        elif kind in ('Int','Long'):how,argument='integer',lx.symbol.sTYPE_INTEGER
        elif kind in ('Float','Double'):how,argument='float',lx.symbol.sTYPE_FLOAT
        elif kind=='Rgb':how,argument='color',lx.symbol.sTYPE_COLOR
        else:how,argument='text',lx.symbol.sTYPE_STRING

        class Attribute(lxu.command.BasicCommand):
            def __init__(self):
                super().__init__()
                self.dyna_Add('value',argument)
                self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
            def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
            def basic_Enable(self,msg):
                items=matching(shader)
                return bool(items) and not driven(items,(key,))
            def arg_UIValueHints(self,index):
                return _same(Hints,WATCHED,labels if how=='choice' else ())
            def cmd_Query(self,index,query):
                values=lx.object.ValueArray(query)
                for item in matching(shader):
                    value=properties.peek(item).get('native_parameters',{}).get(key,default)
                    if how=='boolean':values.AddInt(int(bool(value)))
                    elif how=='choice':values.AddInt(numbers.index(int(value)) if value is not None and int(value) in numbers else 0)
                    elif how=='integer':values.AddInt(int(value or 0))
                    elif how=='float':values.AddFloat(float(value or 0.0))
                    elif how=='color':
                        # The form Modo's own commands hand a colour over in.
                        held=lx.object.Value(values.AddEmptyValue())
                        held.SetString(' '.join('%.9g'%float(v) for v in (value or [0.0,0.0,0.0])))
                    elif value is None:values.AddString('')
                    else:values.AddString(value if kind=='String' else json.dumps(value))
            def basic_Execute(self,msg,flags):
                items=matching(shader)
                if not items:raise ValueError('Select a '+shader+' material')
                found=driven(items,(key,))
                if found:refuse(found,key)
                if how=='boolean':value=bool(self.dyna_Int(0))
                elif how=='choice':
                    index=self.dyna_Int(0)
                    if not 0<=index<len(numbers):raise ValueError('Invalid choice')
                    value=numbers[index]
                elif how=='integer':value=int(self.dyna_Int(0))
                elif how=='float':value=float(self.dyna_Float(0))
                elif how=='color':
                    value=[float(part) for part in self.dyna_String(0).replace(',',' ').split()[:3]]
                    if len(value)!=3:raise ValueError('Expected a colour')
                else:
                    text=self.dyna_String(0).strip()
                    value=None if not text else text if kind=='String' else json.loads(text)
                if value is not None:value=shader_library.typed(value,spec)
                # A value back at MoonRay's own default is not kept.
                if value is not None and default is not None and properties.same_value(value,default):value=None
                updates=[]
                for item in items:
                    settings=properties.read(item);parameters=settings.setdefault('native_parameters',{})
                    # The value it already has (a field entered as it shows, 0.3 for a stored 0.30000000000000004): this
                    # material is left as it is, and nothing renders again for it.
                    held=parameters.get(key,default)
                    if (value is None and key not in parameters) or (value is not None and held is not None and properties.same_value(value,held)):continue
                    if value is None:parameters.pop(key,None)
                    else:parameters[key]=value
                    graph=settings.get('node_graph')
                    if graph:
                        # The graph editor shows the same material; keep its output node in step.
                        root=graph['nodes'][graph['root']]
                        if value is None:root.setdefault('parameters',{}).pop(key,None)
                        else:root.setdefault('parameters',{})[key]=value
                        root.setdefault('inputs',{}).pop(key,None)
                    updates.append((item,settings))
                for item,settings in updates:properties.write(item,settings)
        return Attribute

    def part_command(shader,key,spec,part):
        """One number of a vector attribute, so that a direction is two or three number fields and not a list to type."""
        default=node_defaults.value(spec)
        class Part(lxu.command.BasicCommand):
            def __init__(self):
                super().__init__()
                self.dyna_Add('value',lx.symbol.sTYPE_FLOAT)
                self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
            def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
            def basic_Enable(self,msg):
                items=matching(shader)
                return bool(items) and not driven(items,(key,))
            def arg_UIValueHints(self,index):return _same(Hints,WATCHED)
            def cmd_Query(self,index,query):
                values=lx.object.ValueArray(query)
                for item in matching(shader):
                    held=properties.peek(item).get('native_parameters',{}).get(key) or default
                    values.AddFloat(float(held[part]))
            def basic_Execute(self,msg,flags):
                items=matching(shader)
                if not items:raise ValueError('Select a '+shader+' material')
                found=driven(items,(key,))
                if found:refuse(found,key)
                number=float(self.dyna_Float(0));updates=[]
                for item in items:
                    settings=properties.read(item);parameters=settings.setdefault('native_parameters',{})
                    held=[float(v) for v in (parameters.get(key) or default)]
                    # The number it already has: this material is left as it is (see Attribute).
                    if properties.same_value(held[part],number):continue
                    value=list(held);value[part]=number
                    value=shader_library.typed(value,spec)
                    # A value back at MoonRay's own default is not kept.
                    if properties.same_value(value,default):value=None
                    graph=settings.get('node_graph');root=graph['nodes'][graph['root']] if graph else None
                    if value is None:parameters.pop(key,None)
                    else:parameters[key]=value
                    if root is not None:
                        # The graph editor shows the same material; keep its output node in step.
                        if value is None:root.setdefault('parameters',{}).pop(key,None)
                        else:root.setdefault('parameters',{})[key]=value
                        root.setdefault('inputs',{}).pop(key,None)
                    updates.append((item,settings))
                for item,settings in updates:properties.write(item,settings)
        return Part

    def overridden():
        items=selected()
        return items if items and all(material_override.enabled(properties.read(item)) for item in items) else []

    # How a material's polygons are smoothed, which the assign dialog sets when the material is made.
    SMOOTHING=(('modo','As Modo\'s Material Says'),('flat','Flat'),('angle','Smooth Within the Angle'))
    class Smoothing(lxu.command.BasicCommand):
        def __init__(self):
            super().__init__()
            self.dyna_Add('value',lx.symbol.sTYPE_INTEGER)
            self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Enable(self,msg):return bool(overridden())
        def arg_UIValueHints(self,index):return _same(Hints,WATCHED,SMOOTHING)
        def cmd_Query(self,index,query):
            values=lx.object.ValueArray(query)
            for item in overridden():
                held=properties.read(item).get('smoothing')
                values.AddInt(0 if held is None else 2 if held else 1)
        def basic_Execute(self,msg,flags):
            index=self.dyna_Int(0)
            if not 0<=index<3:raise ValueError('Invalid choice')
            updates=[]
            for item in overridden():
                settings=properties.read(item)
                if index==0:settings.pop('smoothing',None)
                else:
                    settings['smoothing']=index==2;settings.setdefault('smoothing_angle',40.0)
                updates.append((item,settings))
            for item,settings in updates:properties.write(item,settings)
    class SmoothingAngle(lxu.command.BasicCommand):
        def __init__(self):
            super().__init__()
            self.dyna_Add('value',lx.symbol.sTYPE_FLOAT)
            self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Enable(self,msg):
            items=overridden()
            return bool(items) and all(properties.read(item).get('smoothing') for item in items)
        def arg_UIValueHints(self,index):return _same(Hints,WATCHED)
        def cmd_Query(self,index,query):
            values=lx.object.ValueArray(query)
            for item in overridden():values.AddFloat(float(properties.read(item).get('smoothing_angle',40.0)))
        def basic_Execute(self,msg,flags):
            angle=max(0.0,min(180.0,float(self.dyna_Float(0))));updates=[]
            for item in overridden():
                settings=properties.read(item);settings['smoothing_angle']=angle
                updates.append((item,settings))
            for item,settings in updates:properties.write(item,settings)
    class Neighbours(lxu.command.BasicCommand):
        """Choose the objects whose surfaces join in the selected materials' subsurface light: MoonRay's sss trace set."""
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Enable(self,msg):return bool(overridden())
        def basic_Execute(self,msg,flags):
            import modo
            from PySide2 import QtCore,QtWidgets
            items=overridden()
            if not items:return
            held=set(properties.read(items[0]).get('sss_trace_set') or [])
            dialog=QtWidgets.QDialog();dialog.setWindowTitle('Subsurface neighbours');dialog.resize(360,420)
            layout=QtWidgets.QVBoxLayout(dialog)
            note=QtWidgets.QLabel('Light that scatters beneath this material\'s surface is gathered from the surface wearing it alone, which leaves a seam where two objects of one body meet. '
                                  'Tick the objects that should join in: the one wearing the material and those it meets.')
            note.setWordWrap(True);layout.addWidget(note)
            listed=QtWidgets.QListWidget();layout.addWidget(listed,1)
            # Modo's host style omits item-view check indicators. Draw explicit empty/filled
            # squares here so artists can see and change membership without guessing.
            listed.setStyleSheet('QListWidget::indicator { width: 14px; height: 14px; border: 1px solid #333333; background: #eeeeee; } '
                                 'QListWidget::indicator:checked { background: #168ec4; border: 2px solid #153e52; }')
            for mesh in sorted(modo.Scene().items('mesh',superType=False),key=lambda i:i.name.casefold()):
                row=QtWidgets.QListWidgetItem(mesh.name,listed);row.setData(QtCore.Qt.UserRole,mesh.id)
                row.setFlags(row.flags()|QtCore.Qt.ItemIsUserCheckable);row.setCheckState(QtCore.Qt.Checked if mesh.id in held else QtCore.Qt.Unchecked)
            buttons=QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.Ok|QtWidgets.QDialogButtonBox.Cancel)
            buttons.accepted.connect(dialog.accept);buttons.rejected.connect(dialog.reject);layout.addWidget(buttons)
            if dialog.exec_()!=QtWidgets.QDialog.Accepted:return
            chosen=[listed.item(i).data(QtCore.Qt.UserRole) for i in range(listed.count()) if listed.item(i).checkState()==QtCore.Qt.Checked]
            updates=[]
            for item in items:
                settings=properties.read(item)
                if chosen:settings['sss_trace_set']=chosen
                else:settings.pop('sss_trace_set',None)
                updates.append((item,settings))
            for item,settings in updates:properties.write(item,settings)
    lx.bless(Neighbours,'moonray.material.neighbours')
    lx.bless(Smoothing,'moonray.material.smoothing')
    lx.bless(SmoothingAngle,'moonray.material.smoothing_angle')

    def image_command(shader,key):
        """The image on one of a material's inputs: none, the one it has, or a new one to load.
        The image is a node wired to the input in the material's graph, which is what the graph
        editor shows too."""
        class Image(lxu.command.BasicCommand):
            def __init__(self):
                super().__init__()
                self.dyna_Add('value',lx.symbol.sTYPE_INTEGER)
                self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
            def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
            def basic_Enable(self,msg):return bool(matching(shader))
            def found(self):
                items=matching(shader)
                try:return graph_images.image(properties.read(items[0]),key) if items else None
                except Exception:return None
            def arg_UIValueHints(self,index):
                entries=[('none','(none)'),('load','Load Image...')]
                found=self.found()
                if found is not None:entries.append(('current',graph_images.label(found)))
                return _same(Hints,WATCHED,entries)
            def cmd_Query(self,index,query):
                lx.object.ValueArray(query).AddInt(2 if self.found() is not None else 0)
            def basic_Execute(self,msg,flags):
                import modo
                items=matching(shader);choice=self.dyna_Int(0)
                if not items or choice==2:return
                path=None
                if choice==1:
                    try:path=modo.dialogs.customFile('fileOpen','Choose an image for '+key.replace('_',' '),('images','all'),('Images','All files'),
                                                     ('*.exr;*.hdr;*.tx;*.tif;*.tiff;*.png;*.jpg;*.jpeg;*.tga','*.*'))
                    except RuntimeError:return
                    if not path:return
                    # One tile of a UDIM set (body.1002.exr with its siblings) is the whole set, as in the graph editor
                    # (textures.udim_set): the form is the kit's own, so it can read a set where Modo's picker reads one file.
                    from moonray_modo.textures import udim_set
                    try:found=udim_set(path)
                    except OSError:found=None
                    if found:
                        import os
                        lx.out('MoonRay: %s is one of %d UDIM tiles (%d to %d): using %s'%(os.path.basename(path),len(found[1]),found[1][0],found[1][-1],os.path.basename(found[0])))
                        path=found[0]
                updates=[]
                for item in items:
                    settings=properties.read(item)
                    graph=graph_images.set_image(settings,key,path) if path else graph_images.clear_image(settings,key)
                    updates.append((item,material_override.synchronize(settings,graph)))
                for item,settings in updates:properties.write(item,settings)
        return Image

    def invert_command(shader,key):
        """The Invert of the image on one of a material's inputs: the image node's own, as the graph editor shows it, so
        that ticking it in either place shows in the other (the user, 2026-12-21: "show the invert option in the modo
        properties form reflecting what we have in moonshine, at all places where invert is available"). Greyed where
        nothing with an Invert is wired to the input."""
        class Invert(lxu.command.BasicCommand):
            def __init__(self):
                super().__init__()
                self.dyna_Add('value',lx.symbol.sTYPE_BOOLEAN)
                self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
            def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
            def held(self,item):
                try:return graph_images.inverted(properties.peek(item),key)
                except Exception:return None
            def basic_Enable(self,msg):
                items=matching(shader)
                return bool(items) and all(self.held(item) is not None for item in items)
            def arg_UIValueHints(self,index):return _same(Hints,WATCHED)
            def cmd_Query(self,index,query):
                values=lx.object.ValueArray(query)
                for item in matching(shader):values.AddInt(int(bool(self.held(item))))
            def basic_Execute(self,msg,flags):
                items=matching(shader)
                if not items:raise ValueError('Select a '+shader+' material')
                value=bool(self.dyna_Int(0))
                updates=[]
                for item in items:
                    settings=properties.read(item)
                    if graph_images.inverted(settings,key) in (None,value):continue
                    graph=graph_images.set_inverted(settings,key,value)
                    if graph is not None:updates.append((item,material_override.synchronize(settings,graph)))
                for item,settings in updates:properties.write(item,settings)
        return Invert

    def ramp_command(shader,title,keys):
        """A ramp of the material, opened in the ramp editor: its positions, its colours or values and how each
        blends to the next are the one thing there, and are written back together."""
        schema=shader_library.catalog()[shader]['attributes']
        class Ramp(lxu.command.BasicCommand):
            def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
            def basic_Enable(self,msg):
                items=matching(shader)
                return bool(items) and not driven(items,keys)
            def basic_Execute(self,msg,flags):
                from PySide2 import QtWidgets
                from moonray_modo.ramp_editor import RampDialog
                items=matching(shader)
                if not items:raise ValueError('Select a '+shader+' material')
                found=driven(items,keys)
                if found:refuse(found,keys[0])
                held=properties.read(items[0]).get('native_parameters',{})
                lists=[held.get(key,node_defaults.value(schema[key])) or [] for key in keys]
                if len({len(v) for v in lists})!=1:lists=[[],[],[]]
                def live(result):
                    # The ramp as it stands in the editor, shown in the preview without being kept.
                    properties.try_out(items,{key:shader_library.typed(value,schema[key]) for key,value in zip(keys,result)})
                dialog=RampDialog(shader+': '+title,lists[0],lists[1],lists[2],schema[keys[1]]['type']=='RgbVector',QtWidgets.QApplication.activeWindow(),live)
                try:accepted=dialog.exec_()==QtWidgets.QDialog.Accepted
                finally:properties.given_up(items)
                if not accepted:return
                values=[shader_library.typed(value,schema[key]) for key,value in zip(keys,dialog.result())]
                updates=[]
                for item in items:
                    settings=properties.read(item);parameters=settings.setdefault('native_parameters',{})
                    graph=settings.get('node_graph');root=graph['nodes'][graph['root']] if graph else None
                    for key,value in zip(keys,values):
                        parameters[key]=value
                        if root is not None:
                            # The graph editor shows the same material; keep its output node in step.
                            root.setdefault('parameters',{})[key]=value;root.setdefault('inputs',{}).pop(key,None)
                    updates.append((item,settings))
                for item,settings in updates:properties.write(item,settings)
        return Ramp

    class Marker(lxu.package.BasicPackage):
        """Carries nothing; a material holds the one named for its shader, which is what the
        shader's form looks for."""
    for i,shader in enumerate(TYPES):
        if not shader:continue
        lx.bless(type('Marker'+shader,(Marker,),{}),properties.SHADER_PACKAGE+shader)
        texturable=graph_images.offered(shader)
        found=ramps.groups(shader_library.catalog()[shader]['attributes'])
        for j,(key,spec) in enumerate(sorted(shader_library.catalog()[shader]['attributes'].items())):
            if key in found:lx.bless(ramp_command(shader,found[key][0],found[key][1:]),'moonray.material.ramp%d_%d'%(i,j))
            if key in texturable:
                lx.bless(image_command(shader,key),'moonray.material.map%d_%d'%(i,j))
                lx.bless(invert_command(shader,key),'moonray.material.invert%d_%d'%(i,j))
            # Connections to other materials keep the graph editor's named inputs.
            if spec['type']=='SceneObject*':continue
            lx.bless(command(shader,key,spec),'moonray.material.attr%d_%d'%(i,j))
            for part in range(ramps.numbers(spec)):lx.bless(part_command(shader,key,spec,part),'moonray.material.attr%d_%d_%d'%(i,j,part))


# A fault here must not keep the rest of the kit from loading.
try:register()
except Exception as exc:
    try:lx.out('MoonRay material forms are unavailable: %s'%exc)
    except Exception:pass
