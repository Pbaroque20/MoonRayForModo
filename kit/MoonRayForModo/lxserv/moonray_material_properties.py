# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Native Modo material dropdown and schema-filtered property commands."""
import json
import os
import sys
package_root=os.path.join(os.path.dirname(os.path.dirname(__file__)),"python")
if package_root not in sys.path: sys.path.insert(0,package_root)
import lx
import lxifc
import lxu.command
from moonray_modo import properties,shader_library,material_override,property_notifications
from moonray_modo.materials import selected

TYPES=['']+sorted(shader_library.catalog())


lx.bless(property_notifications.Notifier,property_notifications.NAME)

class Observed(lxu.command.BasicCommand):
    def cmd_NotifyAddClient(self,argidx,client):
        if not getattr(self,'_notifications',None):
            self._notifications=lxu.command.NotifierHost()
            self._notifications.add('select.event','item +v')
            self._notifications.add(property_notifications.NAME,'')
        self._notifications.add_client(client)
    def cmd_NotifyRemoveClient(self,client):
        if getattr(self,'_notifications',None):self._notifications.rem_client(client)


class MaterialType(Observed):
    def __init__(self):
        super().__init__()
        self.dyna_Add('type',lx.symbol.sTYPE_INTEGER)
        self.dyna_SetHint(0,tuple((i,(name+' (override)') if name else 'Modo controls (no native override)') for i,name in enumerate(TYPES)))
        self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
    def cmd_Flags(self): return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
    def basic_Enable(self,msg): return bool(selected()) and all(material_override.enabled(properties.read(i)) for i in selected())
    def cmd_Query(self,index,query):
        values=lx.object.ValueArray(query)
        for item in selected():
            shader=material_override.effective(properties.read(item)).get('native_shader','')
            values.AddInt(TYPES.index(shader) if shader in TYPES else 0)
    def basic_Execute(self,msg,flags):
        index=self.dyna_Int(0)
        if not 0<=index<len(TYPES): raise ValueError('Unknown material type')
        shader=TYPES[index]
        for item in selected():
            settings=properties.read(item)
            old=settings.get('native_shader','')
            if old==shader: continue
            presets=settings.setdefault('native_type_presets',{})
            if old: presets[old]=settings.get('native_parameters',{})
            settings.pop('node_graph',None)
            settings['moonshine_override']=bool(shader)
            settings['node_override']=False
            settings['native_shader']=shader
            settings['native_parameters']=shader_library.validate(shader,presets.get(shader,{})) if shader else {}
            if shader: settings['shader']='DwaBaseMaterial'
            properties.write(item,settings)


def filter_command(shader):
    class Filter(Observed):
        def cmd_Flags(self): return lx.symbol.fCMD_UI
        def basic_Enable(self,msg):
            items=selected()
            return bool(items) and all(material_override.summary(item)[1]==shader for item in items)
        def basic_Execute(self,msg,flags): pass
    return Filter


def parameter_command(shader,key,spec):
    enum=spec.get('enum')
    choices=[None,False,True] if spec['type']=='Bool' else [None]+[int(v) for v in enum.values()] if enum else None
    labels=['Default','Off','On'] if spec['type']=='Bool' else ['Default']+list(enum) if enum else None
    class Parameter(Observed):
        def __init__(self):
            super().__init__()
            self.dyna_Add('value',lx.symbol.sTYPE_INTEGER if choices else lx.symbol.sTYPE_STRING)
            if choices: self.dyna_SetHint(0,tuple(enumerate(labels)))
            self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
        def cmd_Flags(self): return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Enable(self,msg):
            items=selected()
            # An input wired in the graph editor is the graph's: greyed, as typing a value cut the wire.
            return bool(items) and all(material_override.summary(item)==(True,shader) and not material_override.driver(item,key) for item in items)
        def cmd_Query(self,index,query):
            values=lx.object.ValueArray(query)
            for item in selected():
                value=properties.peek(item).get('native_parameters',{}).get(key)
                if choices: values.AddInt(choices.index(value) if value in choices else 0)
                else: values.AddString('' if value is None else value if spec['type']=='String' else json.dumps(value))
        def basic_Execute(self,msg,flags):
            if not self.basic_Enable(msg): raise ValueError('Select matching native material')
            if choices:
                index=self.dyna_Int(0)
                if not 0<=index<len(choices): raise ValueError('Invalid parameter selection')
                value=choices[index]
            else:
                text=self.dyna_String(0).strip()
                value=None if not text else text if spec['type']=='String' else json.loads(text)
            if value is not None: value=shader_library.typed(value,spec)
            updates=[]
            for item in selected():
                settings=properties.read(item);params=settings.setdefault('native_parameters',{})
                if value is None: params.pop(key,None)
                else: params[key]=value
                graph=settings.get('node_graph')
                if graph:
                    root=graph['nodes'][graph['root']]
                    if value is None: root.setdefault('parameters',{}).pop(key,None)
                    else: root.setdefault('parameters',{})[key]=value
                    root.setdefault('inputs',{}).pop(key,None)
                updates.append((item,settings))
            for item,settings in updates: properties.write(item,settings)
    return Parameter

lx.bless(MaterialType,'moonray.material.type')
for i,shader in enumerate(TYPES):
    lx.bless(filter_command(shader),'moonray.material.filter'+str(i))
    if not shader: continue
    for j,(key,spec) in enumerate(sorted(shader_library.catalog()[shader]['attributes'].items())):
        # Material connections retain the named-input editor instead of raw IDs.
        if spec['type']=='SceneObject*': continue
        lx.bless(parameter_command(shader,key,spec),'moonray.material.param%d_%d'%(i,j))


class MoonShineOverride(Observed):
    def __init__(self):
        super().__init__();self.dyna_Add('enabled',lx.symbol.sTYPE_BOOLEAN)
        self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
    def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
    def basic_Enable(self,msg):return bool(selected()) and all(i.type in ('advancedMaterial','material.moonrayMoonShine',properties.MATERIALX_TYPE) or properties.layer_shader(i) for i in selected())
    def cmd_Query(self,index,query):
        values=lx.object.ValueArray(query)
        for item in selected():values.AddInt(int(material_override.enabled(properties.read(item))))
    def basic_Execute(self,msg,flags):
        if not self.basic_Enable(msg):raise ValueError('Select a MoonShine material')
        from moonray_modo import nodes
        updates=[]
        for item in selected():
            settings=properties.read(item)
            if self.dyna_Int(0):
                settings=material_override.synchronize(settings,settings.get('node_graph') or nodes.from_material(item))
            else:settings['moonshine_override']=False
            updates.append((item,settings))
        for item,settings in updates:properties.write(item,settings)

lx.bless(MoonShineOverride,'moonray.material.moonshineOverride')

class OpenNodes(Observed):
    def cmd_Flags(self): return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
    def basic_Enable(self,msg):
        items=selected()
        return len(items)==1 and (items[0].type in ('advancedMaterial','material.moonrayMoonShine',properties.MATERIALX_TYPE) or properties.layer_shader(items[0])) and material_override.enabled(properties.read(items[0]))
    def basic_Execute(self,msg,flags):
        from moonray_modo.node_editor import open_editor,OpenFailed
        if not self.basic_Enable(msg):raise ValueError('Enable MoonShine Material Override to open its node editor')
        try:open_editor(selected()[0])
        except OpenFailed:pass    # said already, in a message box and the Event Log (node_editor.open_failed)


class NodeOverride(OpenNodes):
    def basic_Enable(self,msg): return True
    def basic_Execute(self,msg,flags):
        import modo
        lx.eval('shader.create material.moonrayMaterialX')
        items=[item for item in modo.Scene().selected if item.type=='material.moonrayMaterialX']
        if len(items)!=1: raise ValueError('Could not identify the new MaterialX Override layer')
        properties.write(items[0],{'materialx_override':False})
        items[0].name='MaterialX Override'

class ApplyGraph(lxu.command.BasicCommand):
    """Write a material's settings from the graph editor, which is not inside a command of its own."""
    def __init__(self):
        super().__init__()
        self.dyna_Add('item',lx.symbol.sTYPE_STRING);self.dyna_Add('settings',lx.symbol.sTYPE_STRING)
    def cmd_Flags(self): return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
    def basic_Execute(self,msg,flags):
        import modo
        try:item=modo.Scene().item(self.dyna_String(0))
        except LookupError:raise ValueError('The material this graph belongs to is no longer in the scene')
        properties.write(item,properties.decode(self.dyna_String(1)))

lx.bless(ApplyGraph,'moonray.material.applyGraph')
lx.bless(OpenNodes,'moonray.material.nodes')
lx.bless(NodeOverride,'moonray.material.nodeOverride')


class MaterialXOverride(Observed):
    def __init__(self):
        super().__init__()
        self.dyna_Add('enabled',lx.symbol.sTYPE_BOOLEAN)
        self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
    def cmd_Flags(self): return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
    def basic_Enable(self,msg): return len(selected())==1 and selected()[0].type=='material.moonrayMaterialX'
    def cmd_Query(self,index,query):
        values=lx.object.ValueArray(query)
        for item in selected(): values.AddInt(int(bool(properties.read(item).get('materialx_override',False))))
    def basic_Execute(self,msg,flags):
        items=selected()
        if len(items)!=1 or items[0].type!='material.moonrayMaterialX': raise ValueError('Select one MaterialX Override layer')
        item=items[0]
        if self.dyna_Int(0):
            from moonray_modo.node_editor import open_editor
            open_editor(item,materialx_override=True)
        else:
            settings=properties.read(item);settings['materialx_override']=False;properties.write(item,settings)


class EditMaterialX(OpenNodes):
    def basic_Enable(self,msg): return len(selected())==1 and selected()[0].type=='material.moonrayMaterialX'
    def basic_Execute(self,msg,flags):
        from moonray_modo.node_editor import open_editor
        items=selected()
        if len(items)!=1 or items[0].type!='material.moonrayMaterialX': raise ValueError('Select one MaterialX Override layer')
        open_editor(items[0],materialx_override=True)

lx.bless(MaterialXOverride,'moonray.material.materialxOverride')
lx.bless(EditMaterialX,'moonray.material.editMaterialX')


class RegularMaterialFilter(Observed):
    def cmd_Flags(self): return lx.symbol.fCMD_UI
    def basic_Enable(self,msg):
        items=selected()
        return bool(items) and all(item.type=='advancedMaterial' for item in items)
    def basic_Execute(self,msg,flags): pass

lx.bless(RegularMaterialFilter,'moonray.material.regularFilter')


class CryptomatteFilter(Observed):
    """The Cryptomatte tab, for any material."""
    def cmd_Flags(self): return lx.symbol.fCMD_UI
    def basic_Enable(self,msg): return bool(selected())
    def basic_Execute(self,msg,flags): pass


class Watched(lxifc.UIValueHints):
    """The events a Cryptomatte field follows: the selection, and a material setting written. Without them listed here a
    field kept the first material's value."""
    def __init__(self,notifiers):self._notifiers=notifiers
    def uiv_Flags(self):return 0
    def uiv_NotifierCount(self):return len(self._notifiers)
    def uiv_NotifierByIndex(self,index):return self._notifiers[index]


def crypto_setting(key,text):
    """A material's Cryptomatte name (text) or ID (a whole number), kept with its other MoonRay settings."""
    from moonray_modo.options import CRYPTO_ID_MAX
    class CryptoSetting(Observed):
        def __init__(self):
            super().__init__();self.dyna_Add('value',lx.symbol.sTYPE_STRING if text else lx.symbol.sTYPE_INTEGER)
            self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
        def cmd_Flags(self): return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Enable(self,msg): return bool(selected())
        def arg_UIValueHints(self,index):
            from moonray_modo.hint_cache import same
            return same(Watched,(('select.event','item +v'),(property_notifications.NAME,'')))
        def cmd_Query(self,index,query):
            values=lx.object.ValueArray(query)
            for item in selected():
                held=properties.read(item).get(key)
                if text: values.AddString(str(held or ''))
                else: values.AddInt(int(held or 0))
        def basic_Execute(self,msg,flags):
            value=(self.dyna_String(0) or '').strip() if text else min(CRYPTO_ID_MAX,max(0,self.dyna_Int(0)))
            for item in selected():
                settings=properties.read(item);settings[key]=value;properties.write(item,settings)
    return CryptoSetting


lx.bless(CryptomatteFilter,'moonray.material.cryptoFilter')
lx.bless(crypto_setting('crypto_name',True),'moonray.material.crypto_name')
lx.bless(crypto_setting('crypto_id',False),'moonray.material.crypto_id')


class AddMoonShineOverride(OpenNodes):
    def basic_Enable(self,msg):return True
    def basic_Execute(self,msg,flags):
        import modo
        from moonray_modo import nodes
        if len(selected())==1 and selected()[0].type=='advancedMaterial':
            AddOverrideAbove().basic_Execute(msg,flags);return
        lx.eval('shader.create material.moonrayMoonShine')
        items=[item for item in modo.Scene().selected if item.type=='material.moonrayMoonShine']
        if len(items)!=1:raise ValueError('Could not identify the new MoonShine Material Override layer')
        item=items[0]
        item.name='MoonShine Material Override'
        properties.write(item,material_override.synchronize({},nodes.from_material(item)))

class MoonShineLayerFilter(Observed):
    def cmd_Flags(self):return lx.symbol.fCMD_UI
    def basic_Enable(self,msg):
        items=selected()
        return bool(items) and all(item.type=='material.moonrayMoonShine' for item in items)
    def basic_Execute(self,msg,flags):pass

lx.bless(AddMoonShineOverride,'moonray.material.addMoonShineOverride')
lx.bless(MoonShineLayerFilter,'moonray.material.layerFilter')


class AddOverrideAbove(OpenNodes):
    def basic_Enable(self,msg):
        items=selected()
        return len(items)==1 and items[0].type=='advancedMaterial'
    def basic_Execute(self,msg,flags):
        import modo
        import copy
        from moonray_modo import nodes
        if not self.basic_Enable(msg):raise ValueError('Select one Modo material')
        source=selected()[0];parent=source.parent;index=source.parentIndex
        if parent is None:raise ValueError('The material must belong to the Shader Tree')
        settings=properties.read(source)
        graph=copy.deepcopy(settings.get('node_graph')) if material_override.enabled(settings) and settings.get('node_graph') else nodes.from_material(source)
        settings=material_override.synchronize({},graph)
        scene=modo.Scene()
        item=scene.addItem('material.moonrayMoonShine',name='MoonShine Material Override - '+source.name)
        item.setParent(parent,index+1)
        properties.write(item,settings)
        scene.select(item)

lx.bless(AddOverrideAbove,'moonray.material.addOverrideAbove')


class MoveShaderTreeTextures(lxu.command.BasicCommand):
    """MoonRay > Move Shader Tree Textures to MoonShine Graphs (shader_tree_scene): one undoable step. What it did is
    written to the Event Log; the last run's lines are kept in LAST_REPORT for probes."""
    LAST_REPORT=[]
    def __init__(self):
        super().__init__()
        # selected: only the materials selected in the Shader Tree and those inside the groups selected there
        # (shader_tree_scene.selected_materials); off, all of them.
        self.dyna_Add('selected',lx.symbol.sTYPE_BOOLEAN)
        self.basic_SetFlags(0,lx.symbol.fCMDARG_OPTIONAL)
    def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
    def basic_Enable(self,msg):return True
    def basic_Execute(self,msg,flags):
        import modo
        from moonray_modo import shader_tree_scene,shader_tree_dialog
        only=None
        if self.dyna_IsSet(0) and self.dyna_Bool(0):
            only=set(shader_tree_scene.selected_materials(modo.Scene().selected))
            if not only:
                shader_tree_scene.LAST_REPORT[:]=['Nothing to convert: select materials or material groups in the Shader Tree.']
                lx.out('MoonRay: '+shader_tree_scene.LAST_REPORT[0])
                return
        # Realtime off first (as from the menu): it would render the scene edit by edit as it changes.
        shader_tree_dialog.realtime_off('Realtime off: Shader Tree -> MoonShine is changing the scene.')
        try:report=shader_tree_scene.run(only=only)
        except shader_tree_dialog.Cancelled:
            # Stopped while the scene was being read: nothing was changed.
            shader_tree_scene.LAST_REPORT[:]=['Cancelled: the scene is as it was.']
            lx.out('MoonRay: Move Shader Tree Textures to MoonShine Graphs cancelled; the scene is as it was.')
            return
        except Exception:
            import traceback
            shader_tree_scene.LAST_REPORT[:]=['Failed: '+traceback.format_exc()]
            lx.out('MoonRay: Move Shader Tree Textures to MoonShine Graphs failed: '+traceback.format_exc())
            raise
        lines=report.lines()
        MoveShaderTreeTextures.LAST_REPORT[:]=lines
        for line in lines:lx.out('MoonRay: '+line)
        shader_tree_scene.LAST_REPORT[:]=lines
        reselect()


def reselect():
    """What is selected selected again, so that Modo draws the forms showing it anew: a material's Properties kept what
    they showed before its conversion until it was left and selected again (the user, 2026-12-13). Within the command,
    so in its one undo step."""
    import modo
    held=[item.id for item in modo.Scene().selected]
    if not held:return
    try:
        lx.eval('select.drop item')
        for identity in held:lx.eval('select.item {%s} add'%identity)
    except RuntimeError:pass

lx.bless(MoveShaderTreeTextures,'moonray.material.moveShaderTreeTextures')


class OpenSceneAsMoonShine(lxu.command.BasicCommand):
    """MoonRay > Open Scene as MoonShine... (moonshine_open): a scene opened with its Shader Tree images in MoonShine
    graphs, never loaded by Modo. filename: the scene, else one is asked for."""
    def __init__(self):
        super().__init__()
        self.dyna_Add('filename',lx.symbol.sTYPE_STRING)
        self.basic_SetFlags(0,lx.symbol.fCMDARG_OPTIONAL)
    def cmd_Flags(self):return lx.symbol.fCMD_UI
    def basic_Enable(self,msg):return True
    def basic_Execute(self,msg,flags):
        import modo
        from moonray_modo import moonshine_open
        path=self.dyna_String(0) if self.dyna_IsSet(0) else ''
        if not path:
            path=modo.dialogs.customFile('fileOpen','Open Scene as MoonShine',('lxo',),('Modo Scene',),('*.lxo',))
        if not path:return
        moonshine_open.open_scene(path)

lx.bless(OpenSceneAsMoonShine,'moonray.material.openSceneAsMoonShine')


class ShaderTreeToMoonShine(lxu.command.BasicCommand):
    """MoonRay > Shader Tree -> MoonShine... (shader_tree_dialog): asks whether to convert the open scene or to open one
    and convert it, with a progress bar, and shows the summary."""
    def cmd_Flags(self):return lx.symbol.fCMD_UI
    def basic_Enable(self,msg):return True
    def basic_Execute(self,msg,flags):
        from moonray_modo import shader_tree_dialog
        shader_tree_dialog.run()

lx.bless(ShaderTreeToMoonShine,'moonray.material.shaderTreeToMoonShine')


class SelectedToMoonShine(lxu.command.BasicCommand):
    """Convert to MoonShine Network (the Shader Tree's right-click menu and MoonRay > Shader Tree -> MoonShine (Selected)):
    the selected materials, and every material inside the selected groups, the rest of the Shader Tree left as it is
    (a user, 2026-12-13: "Convert to MoonShine network on a per-MaterialGroup-Basis"). One undoable step, with the
    progress bar and the summary of the whole-scene conversion."""
    def cmd_Flags(self):return lx.symbol.fCMD_UI
    def basic_Enable(self,msg):
        import modo
        return any(item.type in ('advancedMaterial','mask') for item in modo.Scene().selected)
    def basic_Execute(self,msg,flags):
        from moonray_modo import shader_tree_dialog
        shader_tree_dialog.run_selected()

lx.bless(SelectedToMoonShine,'moonray.material.selectedToMoonShine')


class RevertShaderTreeTextures(lxu.command.BasicCommand):
    """The revert itself (shader_tree_revert): Modo materials and texture layers again, one undoable step; its lines in
    the Event Log and shader_tree_revert.LAST_REPORT."""
    def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
    def basic_Enable(self,msg):return True
    def basic_Execute(self,msg,flags):
        from moonray_modo import shader_tree_revert,shader_tree_dialog
        shader_tree_dialog.realtime_off('Realtime off: MoonShine -> Shader Tree is changing the scene.')
        try:report=shader_tree_revert.run()
        except Exception:
            import traceback
            shader_tree_revert.LAST_REPORT[:]=['Failed: '+traceback.format_exc()]
            lx.out('MoonRay: MoonShine -> Shader Tree failed: '+traceback.format_exc())
            raise
        lines=report.lines()
        shader_tree_revert.LAST_REPORT[:]=lines
        for line in lines:lx.out('MoonRay: '+line)

lx.bless(RevertShaderTreeTextures,'moonray.material.revertShaderTreeTextures')


class MoonShineToShaderTree(lxu.command.BasicCommand):
    """MoonRay > MoonShine -> Shader Tree (Revert)...: asks first, reverts (RevertShaderTreeTextures), shows the summary."""
    def cmd_Flags(self):return lx.symbol.fCMD_UI
    def basic_Enable(self,msg):return True
    def basic_Execute(self,msg,flags):
        from moonray_modo import shader_tree_dialog
        shader_tree_dialog.revert()

lx.bless(MoonShineToShaderTree,'moonray.material.moonShineToShaderTree')


# A diffuse edited in Modo: a linked material has it already (material_diffuse), and what shows it is told. One of a scene
# saved before the link takes it as its colour once the edit has stopped, which links it: a scene may not be changed from
# inside a listener, and a colour picker's drag sends many values.
_DIFFUSE_EDITED=set()


class DiffuseToColour(lxu.command.BasicCommand):
    def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
    def basic_Enable(self,msg):return True
    def basic_Execute(self,msg,flags):
        import modo
        from moonray_modo.material_diffuse import from_diffuse
        held=list(_DIFFUSE_EDITED);_DIFFUSE_EDITED.clear()
        for identity in held:
            try:from_diffuse(modo.Scene().item(identity))
            except LookupError:pass

lx.bless(DiffuseToColour,'moonray.material.diffuseToColour')


def _diffuse_settled():
    try:
        from PySide2 import QtCore,QtWidgets
        import modo
        from moonray_modo.material_diffuse import differs
        if QtWidgets.QApplication.mouseButtons()!=QtCore.Qt.NoButton:
            _diffuse_settled.timer.start();return
        # Only a real difference makes a step: an undo leaves the two the same, and must keep what can be redone.
        scene=modo.Scene();found=False
        for identity in _DIFFUSE_EDITED:
            try:found=differs(scene.item(identity)) or found
            except LookupError:pass
        if found:lx.eval('moonray.material.diffuseToColour')
        else:
            _DIFFUSE_EDITED.clear()
            property_notifications.notify()
    except Exception as exc:
        _DIFFUSE_EDITED.clear()
        lx.out('A MoonRay material did not follow its diffuse: %s'%exc)


class _DiffuseWatcher(lxifc.SceneItemListener):
    def sil_ChannelValue(self,action,item,index):
        try:
            made=lx.object.Item(item)
            if not made.TestType(_DiffuseWatcher.material_type):return
            if not made.ChannelName(index).startswith('diffCol'):return
            _DIFFUSE_EDITED.add(made.Ident())
            if getattr(_diffuse_settled,'timer',None) is None:
                from PySide2 import QtCore
                _diffuse_settled.timer=QtCore.QTimer();_diffuse_settled.timer.setSingleShot(True);_diffuse_settled.timer.setInterval(200)
                _diffuse_settled.timer.timeout.connect(_diffuse_settled)
            _diffuse_settled.timer.start()
        except Exception:pass


try:
    _DiffuseWatcher.material_type=lx.service.Scene().ItemTypeLookup('advancedMaterial')
    _diffuse_watcher=_DiffuseWatcher()
    # Taken out as Modo quits, while Python still stands (quit_release).
    from moonray_modo import quit_release
    quit_release.listen(_diffuse_watcher,kinds=('advancedMaterial',))
except Exception as exc:
    lx.out('MoonRay materials will not follow their diffuse: %s'%exc)
