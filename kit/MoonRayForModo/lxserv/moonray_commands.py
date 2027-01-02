# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo loads this module from the kit's lxserv directory."""
import os
import sys
import lx
import lxifc
import lxu.command
import modo

package_root = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'python')
if package_root not in sys.path:
    sys.path.insert(0, package_root)
from moonray_modo.property_notifications import NAME as PROPERTIES_WRITTEN, Followed

# The MoonRay Terminal records the programs the plugin runs from the start of the session, before its window opens.
try:
    from moonray_modo import terminal as _terminal
    _terminal.install()
except Exception:
    pass

# The folder of the plug-in this Modo loaded, read before a package dropped later can write another index.cfg.
try:
    from moonray_modo import plugin_folder as _plugin_folder
except Exception:
    pass

# Installed from a package over an older version: the programs that were in use then, put in place, and what that version left
# and this one does not have, to the Recycle Bin.
try:
    from moonray_modo import stale_files as _stale
    _placed = _stale.finish()
    if _placed:
        lx.out('MoonRay for Modo: the update is finished, %d programs put in place' % len(_placed))
    _moved = _stale.tidy()
    _gone = _stale.discard()
    if _moved:
        lx.out('MoonRay for Modo: %d files an older version left were moved to %s' % (len(_moved), 'the Recycle Bin' if _gone else 'the kit folder\'s _replaced folder'))
except Exception:
    pass


def _same(kind, *args):
    """One popup description for each set of choices (moonray_modo.hint_cache); the kit is on the path only once commands run."""
    from moonray_modo.hint_cache import same
    return same(kind, *args)


class MoonRayView(lxifc.CustomView):
    """The preview in a view of Modo's, which goes and comes back as its viewport is maximized (preview_place)."""
    def customview_Init(self, pane):
        from moonray_modo import preview_place
        custom = lx.object.CustomPane(pane)
        if not custom.test():
            return False
        parent = lx.getQWidget(custom.GetParent())
        if parent is None:
            return False
        self.panel = preview_place.enter(parent)
        return True

    def customview_Cleanup(self, pane):
        from moonray_modo import preview_place
        panel, self.panel = getattr(self, 'panel', None), None
        if panel is not None:
            preview_place.leave(panel)


class OpenPreview(lxu.command.BasicCommand):
    def cmd_Flags(self):
        return lx.symbol.fCMD_UI

    def basic_Execute(self, msg, flags):
        if lx.service.Platform().IsHeadless():
            lx.throw(lx.symbol.e_CMD_DISABLED)
        window = 'layout.createOrClose MoonRayForModoWindow MoonRayForModoLayout %s "MoonRay Preview" width:1000 height:720 persistent:true style:palette'
        lx.eval(window % 'true')
        from moonray_modo.panel import live_panels
        if not live_panels():
            # Another view is in the window: Use Graph Editor in Current Viewport puts the graph there where it is the current
            # one, and Modo keeps that in its layout, after it is closed too. The window then never had its preview again, and
            # most of the MoonRay menu ended with Modo's "Failed". Opened anew, the window's view is the current one whatever
            # was clicked last, and is given the preview back.
            lx.eval(window % 'false')
            lx.eval(window % 'true')
            lx.eval('viewport.restore base.MoonRayForModoViewport false customview')


if not lx.service.Platform().IsHeadless():
    # The name Modo shows for the view in its viewport list and titles a new one with; without
    # it the server's own name is used. Set into Modo's layout it is MoonRay; the window it opens in
    # by itself is titled MoonRay Preview, where it is opened above.
    lx.bless(MoonRayView, 'MoonRayForModoPreview', {lx.symbol.sSRV_USERNAME: 'MoonRay'})
lx.bless(OpenPreview, 'moonray.open')


class PreviewPage(lxu.command.BasicCommand):
    def __init__(self):
        super().__init__()
        self.dyna_Add('page', lx.symbol.sTYPE_STRING)

    def cmd_Flags(self):
        return lx.symbol.fCMD_UI

    def basic_Execute(self, msg, flags):
        from PySide2 import QtWidgets
        from moonray_modo.panel import Panel
        from moonray_modo.panel_tools import WINDOW_PAGES
        if self.dyna_String(0) not in WINDOW_PAGES:
            # Render settings are the Render item's MoonRay properties; no window is needed.
            lx.eval('select.item {%s} set' % modo.Scene().renderItem.id)
            return
        # The kit's own list of its windows (panel.live_panels), not every widget of Modo's: that gave each a Python
        # wrapper, and Modo crashed as it quit.
        from moonray_modo.panel import live_panels
        widget = next((w for w in live_panels() if w.isVisible()), None)
        if widget is None:
            lx.eval('moonray.open')
            # (A preview put back in its window is there at once, and seen a moment later.)
            widget = next((w for w in live_panels() if w.isVisible()), None) or live_panels()[-1]
        # The window does the rest: output renders, the scene dialogs, or selecting the Render
        # item, whose MoonRay properties hold the render settings.
        widget.run(self.dyna_String(0))


class SaveSceneSettings(lxu.command.BasicCommand):
    def __init__(self):
        super().__init__()
        self.dyna_Add('settings', lx.symbol.sTYPE_STRING)

    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def basic_Execute(self, msg, flags):
        from moonray_modo import properties, options
        values = properties.decode(self.dyna_String(0))
        values['render'] = options.render_values(values.get('render', {}))
        if any(key not in options.AOVS for key in values.get('aovs', [])):
            raise ValueError('Unknown AOV')
        properties.write(modo.Scene().renderItem, values)


class SaveObjectSettings(SaveSceneSettings):
    def basic_Enable(self, msg):
        from moonray_modo import properties
        return bool(properties.selected_geometry())

    def basic_Execute(self, msg, flags):
        from moonray_modo import properties, options
        values = options.object_values(properties.decode(self.dyna_String(0)))
        for item in properties.selected_geometry():
            properties.write(item, values)


class ObjectFilter(Followed, lxu.command.BasicCommand):
    WATCHED = (('select.event', 'item +d'),)
    def cmd_Flags(self): return lx.symbol.fCMD_UI
    def basic_Enable(self,msg):
        from moonray_modo import properties
        return bool(properties.selected_geometry())
    def basic_Execute(self,msg,flags): pass

lx.bless(ObjectFilter,'moonray.object.filter')


class Watched(lxifc.UIValueHints):
    """The events a field follows: Modo listens only for those named here, and a field with none keeps showing the value it
    was first drawn with, whichever item is selected after."""
    def __init__(self, notifiers):
        self._notifiers = notifiers

    def uiv_Flags(self):
        return 0

    def uiv_NotifierCount(self):
        return len(self._notifiers)

    def uiv_NotifierByIndex(self, index):
        return self._notifiers[index]


def watched():
    """The selection changing, and a setting of the plugin's being written."""
    from moonray_modo import property_notifications
    return _same(Watched, (('select.event', 'item +v'), (property_notifications.NAME, '')))


def object_command(key):
    from moonray_modo import options
    default = options.OBJECT[key][0]

    class ObjectSetting(lxu.command.BasicCommand):
        def __init__(self):
            super().__init__()
            self.dyna_Add('value', lx.symbol.sTYPE_BOOLEAN if type(default) is bool else (lx.symbol.sTYPE_FLOAT if type(default) is float else lx.symbol.sTYPE_INTEGER))
            self.basic_SetFlags(0, lx.symbol.fCMDARG_QUERY)

        def cmd_Flags(self):
            return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

        def basic_Enable(self, msg):
            from moonray_modo import properties
            return bool(properties.selected_geometry())

        def arg_UIValueHints(self, index):
            return watched()

        def basic_Execute(self, msg, flags):
            from moonray_modo import properties
            value = bool(self.dyna_Int(0)) if type(default) is bool else (self.dyna_Float(0) if type(default) is float else self.dyna_Int(0))
            for item in properties.selected_geometry():
                values = options.object_values(properties.read(item))
                values[key] = value
                properties.write(item, options.object_values(values))

        def cmd_Query(self, index, query):
            from moonray_modo import properties
            values = lx.object.ValueArray(query)
            for item in properties.selected_geometry():
                value=options.object_values(properties.read(item))[key]
                if type(default) is float: values.AddFloat(float(value))
                else: values.AddInt(int(value))

        def basic_Notifier(self, index):
            if index == 0:
                return ('select.event', 'item +v')
            if index == 1:
                return ('scene.edit', '')
    return ObjectSetting


class RoundWidth(lxu.command.BasicCommand):
    """Rounded Edge Width as a distance (the user, 2026-12-13): shown in the object's Width Unit ('3 mm'); typed as a
    bare number in Modo's Default Unit, or with a unit of its own ('0.2 in'), Width Unit then that unit
    (round_edges.width_entered). Kept in metres (round_width)."""
    def __init__(self):
        super().__init__()
        self.dyna_Add('value', lx.symbol.sTYPE_STRING)
        self.basic_SetFlags(0, lx.symbol.fCMDARG_QUERY)

    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def basic_Enable(self, msg):
        from moonray_modo import properties
        return bool(properties.selected_geometry())

    def arg_UIValueHints(self, index):
        return watched()

    def basic_Execute(self, msg, flags):
        from moonray_modo import properties, options, round_edges
        metres, unit = round_edges.width_entered(self.dyna_String(0), round_edges.scene_unit())
        for item in properties.selected_geometry():
            values = options.object_values(properties.read(item))
            values['round_width'] = metres
            if unit is not None:
                values['round_width_unit'] = unit
            properties.write(item, options.object_values(values))

    def cmd_Query(self, index, query):
        from moonray_modo import properties, options, round_edges
        values = lx.object.ValueArray(query)
        for item in properties.selected_geometry():
            held = options.object_values(properties.read(item))
            values.AddString(round_edges.width_text(held['round_width'], held['round_width_unit']))


class UnitPopup(lxifc.UIValueHints):
    """Width Unit's entries, and the events the popup follows (as watched())."""
    def __init__(self, entries, notifiers):
        self._entries, self._notifiers = entries, notifiers

    def uiv_Flags(self):
        return lx.symbol.fVALHINT_POPUPS

    def uiv_PopCount(self):
        return len(self._entries)

    def uiv_PopUserName(self, index):
        return self._entries[index][1]

    def uiv_PopInternalName(self, index):
        return self._entries[index][0]

    def uiv_NotifierCount(self):
        return len(self._notifiers)

    def uiv_NotifierByIndex(self, index):
        return self._notifiers[index]


class RoundWidthUnit(lxu.command.BasicCommand):
    """Width Unit: the unit Rounded Edge Width is shown and typed in. The width stays as it is: 3 mm becomes 0.3 cm."""
    def __init__(self):
        super().__init__()
        self.dyna_Add('unit', lx.symbol.sTYPE_INTEGER)
        self.basic_SetFlags(0, lx.symbol.fCMDARG_QUERY)

    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def basic_Enable(self, msg):
        from moonray_modo import properties
        return bool(properties.selected_geometry())

    def arg_UIValueHints(self, index):
        from moonray_modo import property_notifications, round_edges
        entries = [(abbreviation, '%s (%s)' % (name, abbreviation)) for abbreviation, name, _ in round_edges.WIDTH_UNITS]
        return _same(UnitPopup, entries, (('select.event', 'item +v'), (property_notifications.NAME, '')))

    def basic_Execute(self, msg, flags):
        from moonray_modo import properties, options, round_edges
        unit = self.dyna_Int(0)
        if not 0 <= unit < len(round_edges.WIDTH_UNITS):
            raise ValueError('No such unit')
        for item in properties.selected_geometry():
            values = options.object_values(properties.read(item))
            values['round_width_unit'] = unit
            properties.write(item, options.object_values(values))

    def cmd_Query(self, index, query):
        from moonray_modo import properties, options
        values = lx.object.ValueArray(query)
        for item in properties.selected_geometry():
            values.AddInt(options.object_values(properties.read(item))['round_width_unit'])


lx.bless(RoundWidth, 'moonray.object.round_width')
lx.bless(RoundWidthUnit, 'moonray.object.round_width_unit')


def object_text(key):
    """A text setting of an object, such as its Cryptomatte name."""
    class ObjectText(lxu.command.BasicCommand):
        def __init__(self):
            super().__init__()
            self.dyna_Add('value', lx.symbol.sTYPE_STRING)
            self.basic_SetFlags(0, lx.symbol.fCMDARG_QUERY)

        def cmd_Flags(self):
            return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

        def basic_Enable(self, msg):
            from moonray_modo import properties
            return bool(properties.selected_geometry())

        def arg_UIValueHints(self, index):
            return watched()

        def basic_Execute(self, msg, flags):
            from moonray_modo import options, properties
            for item in properties.selected_geometry():
                values = options.object_values(properties.read(item))
                values[key] = self.dyna_String(0) or ''
                properties.write(item, dict(properties.read(item), **options.object_values(values)))

        def cmd_Query(self, index, query):
            from moonray_modo import options, properties
            values = lx.object.ValueArray(query)
            for item in properties.selected_geometry():
                values.AddString(str(options.object_values(properties.read(item))[key]))

        def basic_Notifier(self, index):
            if index == 0:
                return ('select.event', 'item +v')
            if index == 1:
                return ('scene.edit', '')
    return ObjectText


class ObjectPopup(lxifc.UIValueHints):
    """The choices of an object setting that is one of a list."""
    def __init__(self, labels):
        self.labels = labels

    def uiv_Flags(self):
        return lx.symbol.fVALHINT_POPUPS

    def uiv_PopCount(self):
        return len(self.labels)

    def uiv_PopUserName(self, index):
        return self.labels[index]

    def uiv_PopInternalName(self, index):
        return 'choice%d' % index


def object_choice(key, choices):
    """A popup for an object setting. choices() gives (stored value, label) pairs, which may depend on the scene."""
    class ObjectChoice(lxu.command.BasicCommand):
        def __init__(self):
            super().__init__()
            self.dyna_Add('value', lx.symbol.sTYPE_INTEGER)
            self.basic_SetFlags(0, lx.symbol.fCMDARG_QUERY)

        def cmd_Flags(self):
            return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

        def basic_Enable(self, msg):
            from moonray_modo import properties
            return bool(properties.selected_geometry())

        def arg_UIValueHints(self, index):
            return _same(ObjectPopup,[label for _, label in choices()])

        def cmd_Query(self, index, query):
            from moonray_modo import options, properties
            held = lx.object.ValueArray(query)
            stored = [value for value, _ in choices()]
            for item in properties.selected_geometry():
                value = options.object_values(properties.read(item))[key]
                held.AddInt(stored.index(value) if value in stored else 0)

        def basic_Execute(self, msg, flags):
            from moonray_modo import options, properties
            offered = choices()
            index = self.dyna_Int(0)
            if not 0 <= index < len(offered):
                raise ValueError('That choice is no longer offered')
            for item in properties.selected_geometry():
                values = options.object_values(properties.read(item))
                values[key] = offered[index][0]
                properties.write(item, options.object_values(values))

        def basic_Notifier(self, index):
            if index == 0:
                return ('select.event', 'item +v')
            if index == 1:
                return ('scene.edit', '')
    return ObjectChoice


def scalp_choices():
    """The meshes hair can grow on: every mesh but the ones selected, which hold the guides."""
    import modo
    scene = modo.Scene()
    chosen = {item.id for item in scene.selected}
    return [('', '(none)')] + sorted(((item.id, item.name) for item in scene.items('mesh', superType=False) if item.id not in chosen),
                                     key=lambda entry: entry[1].lower())


def hair_modes():
    from moonray_modo import options
    return [(value, label) for label, value in options.HAIR_MODES]


lx.bless(object_choice('hair_scalp', scalp_choices), 'moonray.object.hair_scalp')
lx.bless(object_choice('hair_mode', hair_modes), 'moonray.object.hair_mode')


lx.bless(object_text('crypto_name'), 'moonray.object.crypto_name')


class BooleanSwitch(Followed, lxu.command.BasicCommand):
    """A Render Boolean's switch of its own (render_booleans.py), kept in its MoonRay settings under KEY."""
    KEY = None
    # Its checkbox follows the selection and edits, through the notifiers Modo asks Python commands for (Followed).
    WATCHED = (('select.event', 'item +v'), ('scene.edit', ''))

    def __init__(self):
        super().__init__()
        self.dyna_Add('value', lx.symbol.sTYPE_BOOLEAN)
        self.basic_SetFlags(0, lx.symbol.fCMDARG_QUERY)

    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def selected(self):
        return [item for item in modo.Scene().selected if item.type == 'renderBool']

    def basic_Enable(self, msg):
        return bool(self.selected())

    def basic_Execute(self, msg, flags):
        from moonray_modo import properties
        for item in self.selected():
            properties.write(item, dict(properties.read(item), **{self.KEY: bool(self.dyna_Int(0))}))

    def cmd_Query(self, index, query):
        from moonray_modo import properties
        values = lx.object.ValueArray(query)
        for item in self.selected():
            values.AddInt(int(bool(properties.read(item).get(self.KEY))))


class BooleanHollow(BooleanSwitch):
    """A Render Boolean's Hollow (render_booleans.py): what it cuts is left an empty shell, with no cut face."""
    KEY = 'boolean_hollow'


class BooleanLargerWins(BooleanSwitch):
    """A Render Boolean's Reverse Mesh Priority (render_booleans.overlapping): where meshes it cuts overlap, the larger
    cut face fills the overlap, not the smaller (the user, 2026-12-13: "we should have a checkbox in render booleans to
    reverse mesh priority")."""
    KEY = 'boolean_larger_wins'


lx.bless(BooleanHollow, 'moonray.boolean.hollow')
lx.bless(BooleanLargerWins, 'moonray.boolean.larger_wins')
class CameraFilter(Followed, lxu.command.BasicCommand):
    """Shows the camera's MoonRay tab while a camera is selected."""
    WATCHED = (('select.event', 'item +d'),)
    def cmd_Flags(self): return lx.symbol.fCMD_UI
    def basic_Enable(self, msg):
        from moonray_modo import camera_motion
        return bool(camera_motion.selected_cameras())
    def basic_Execute(self, msg, flags): pass


def camera_command(key):
    """A camera's own setting (camera_motion): Rotation Motion Blur, or Rotation Motion Keys."""
    from moonray_modo import camera_motion
    default = camera_motion.DEFAULTS[key]

    class CameraSetting(lxu.command.BasicCommand):
        def __init__(self):
            super().__init__()
            self.dyna_Add('value', lx.symbol.sTYPE_BOOLEAN if type(default) is bool else lx.symbol.sTYPE_INTEGER)
            self.basic_SetFlags(0, lx.symbol.fCMDARG_QUERY)

        def cmd_Flags(self):
            return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

        def basic_Enable(self, msg):
            return bool(camera_motion.selected_cameras())

        def arg_UIValueHints(self, index):
            return watched()

        def basic_Execute(self, msg, flags):
            value = bool(self.dyna_Int(0)) if type(default) is bool else self.dyna_Int(0)
            for camera in camera_motion.selected_cameras():
                camera_motion.write(camera, {key: value})

        def cmd_Query(self, index, query):
            values = lx.object.ValueArray(query)
            for camera in camera_motion.selected_cameras():
                values.AddInt(int(camera_motion.read(camera)[key]))
    return CameraSetting


class XpuStandardKeys(Followed, lxu.command.BasicCommand):
    """MoonRay XPU's own count of keys along a turning part's arc, 64, shown on the camera's MoonRay tab: active while the
    Source Override "Rotation motion keys" is off (MoonRay XPU then uses it, whatever the camera's Rotation Motion Keys),
    greyed out while it is on (the camera's count is used then). The user, 2026-12-17: "if the override is on, then the
    standard XPU way is greyed out". It is MoonRay's own and cannot be changed here."""
    WATCHED = (('select.event', 'item +v'), (PROPERTIES_WRITTEN, ''))
    def __init__(self):
        super().__init__()
        self.dyna_Add('value', lx.symbol.sTYPE_INTEGER)
        self.basic_SetFlags(0, lx.symbol.fCMDARG_QUERY)
    def cmd_Flags(self): return lx.symbol.fCMD_UI
    def basic_Enable(self, msg):
        from moonray_modo import camera_motion, native
        return bool(camera_motion.selected_cameras()) and not native.rotation_keys()
    def basic_Execute(self, msg, flags): pass
    def cmd_Query(self, index, query):
        from moonray_modo.camera_motion import XPU_STANDARD_KEYS
        lx.object.ValueArray(query).AddInt(XPU_STANDARD_KEYS)


lx.bless(CameraFilter, 'moonray.camera.filter')
lx.bless(XpuStandardKeys, 'moonray.camera.xpu_standard_keys')
lx.bless(camera_command('rotation_blur'), 'moonray.camera.rotation_blur')
lx.bless(camera_command('rotation_keys'), 'moonray.camera.rotation_keys')
lx.bless(PreviewPage, 'moonray.page')
lx.bless(SaveSceneSettings, 'moonray.sceneSettings')
lx.bless(SaveObjectSettings, 'moonray.objectSettings')
for _key in ('override', 'subdivision', 'level', 'smooth', 'normal_override', 'smoothing_angle', 'angular_tessellation', 'tessellation_angle', 'adaptive_error', 'share_instances', 'dynamic_tessellation',
             'curve_root_width', 'curve_tip_width', 'curve_envelope', 'curve_uv', 'curve_round',
             'hair', 'hair_count', 'hair_width', 'hair_clump', 'hair_length', 'hair_seed', 'hair_guides', 'crypto_id',
             'shadow_catcher', 'shadow_strength', 'dielectric_priority', 'round_angle', 'round_same_surface',
             'round_highlights'):
    lx.bless(object_command(_key), 'moonray.object.' + _key)


class AssignMaterial(lxu.command.BasicCommand):
    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def basic_Enable(self, msg):
        from moonray_modo import properties
        return bool(properties.selected_meshes())

    def basic_Execute(self, msg, flags):
        import modo
        from moonray_modo.materials import assign,target,names_in_use,existing_look,assign_existing
        from moonray_modo.material_editor import choose
        chosen=choose(target(),names_in_use(),lambda name:existing_look(modo.Scene(),name))
        if chosen is not False and chosen.get('existing'):
            # Assign Material to Selected: the existing material on the selection, as Modo's Polygon Set Material does.
            assign_existing(chosen['existing'])
        elif chosen is not False:
            assign(chosen['shader'],name=chosen['name'],color=chosen['color'],smoothing=chosen['smoothing'],angle=chosen['angle'],
                   replace=chosen.get('replace',False))


def material_option(key):
    class MaterialOption(Followed, lxu.command.BasicCommand):
        WATCHED = (('select.event', 'item +vd'), (PROPERTIES_WRITTEN, ''))
        def __init__(self):
            super().__init__()
            self.dyna_Add('value',lx.symbol.sTYPE_BOOLEAN)
            self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)

        def cmd_Flags(self):
            return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

        def basic_Enable(self,msg):
            from moonray_modo.materials import selected
            return bool(selected())

        def basic_Execute(self,msg,flags):
            from moonray_modo import properties
            from moonray_modo.materials import selected
            for item in selected():
                values=properties.read(item)
                if key=='shader':
                    values['moonshine_override']=False
                    values.pop('native_shader',None)
                    values.pop('native_parameters',None)
                values[key]=('DwaBaseMaterial' if self.dyna_Int(0) else '') if key=='shader' else bool(self.dyna_Int(0))
                properties.write(item,values)

        def cmd_Query(self,index,query):
            from moonray_modo import properties
            from moonray_modo.materials import selected
            values=lx.object.ValueArray(query)
            for item in selected():
                value=properties.read(item).get(key)
                values.AddInt(int(value=='DwaBaseMaterial' if key=='shader' else bool(value)))
    return MaterialOption

lx.bless(AssignMaterial,'moonray.material.assign')


class ImportMaterialX(lxu.command.BasicCommand):
    """Put a MaterialX file's material on the selected meshes. The file is asked for unless it is given."""
    def __init__(self):
        super().__init__()
        self.dyna_Add('file', lx.symbol.sTYPE_STRING)
        self.basic_SetFlags(0, lx.symbol.fCMDARG_OPTIONAL)

    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def basic_Enable(self, msg):
        from moonray_modo import properties
        return bool(properties.selected_meshes())

    def basic_Execute(self, msg, flags):
        import modo
        from moonray_modo import editor_style, materials
        path = self.dyna_String(0) if self.dyna_IsSet(0) else None
        if not path:
            try:
                path = modo.dialogs.customFile('fileOpen', 'Import MaterialX Material', ('mtlx', 'all'), ('MaterialX files', 'All files'), ('*.mtlx', '*.*'))
            except RuntimeError:
                return
        if not path:
            return
        try:
            materials.import_materialx(str(path))
        except ValueError as exc:
            # What the file uses that cannot be followed, in the importer's own words.
            editor_style.say('Import MaterialX Material', 'This MaterialX file could not be imported.' + chr(10) * 2 + str(exc), 'Warning')


lx.bless(ImportMaterialX, 'moonray.material.importMaterialX')


class LoadMaterialX(Followed, lxu.command.BasicCommand):
    """Give the selected MaterialX material the material of a file. The file is asked for unless it is given."""
    WATCHED = (('select.event', 'item +d'),)
    def __init__(self):
        super().__init__()
        self.dyna_Add('file', lx.symbol.sTYPE_STRING)
        self.basic_SetFlags(0, lx.symbol.fCMDARG_OPTIONAL)

    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def chosen(self):
        from moonray_modo import properties
        return [item for item in modo.Scene().selected if item.type == properties.MATERIALX_TYPE]

    def basic_Enable(self, msg):
        return len(self.chosen()) == 1

    def basic_Execute(self, msg, flags):
        from moonray_modo import editor_style, materials
        items = self.chosen()
        if len(items) != 1:
            return
        path = self.dyna_String(0) if self.dyna_IsSet(0) else None
        if not path:
            try:
                path = modo.dialogs.customFile('fileOpen', 'Load MaterialX File', ('mtlx', 'all'), ('MaterialX files', 'All files'), ('*.mtlx', '*.*'))
            except RuntimeError:
                return
        if not path:
            return
        try:
            materials.load_materialx(items[0], str(path))
        except ValueError as exc:
            editor_style.say('Load MaterialX File', 'This MaterialX file could not be loaded.' + chr(10) * 2 + str(exc), 'Warning')


lx.bless(LoadMaterialX, 'moonray.material.loadMaterialX')
lx.bless(material_option('shader'),'moonray.material.enable')
lx.bless(material_option('thin_geometry'),'moonray.material.thin')


def material_control(key):
    from moonray_modo.material_settings import DEFAULTS, validate
    default = DEFAULTS[key]
    class MaterialControl(Followed, lxu.command.BasicCommand):
        WATCHED = (('select.event', 'item +vd'), (PROPERTIES_WRITTEN, ''))
        def __init__(self):
            super().__init__()
            kind = lx.symbol.sTYPE_BOOLEAN if type(default) is bool else (
                lx.symbol.sTYPE_INTEGER if type(default) is int else lx.symbol.sTYPE_ANGLE)
            self.dyna_Add('value',kind)
            self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
            if key=='subsurface_model':
                self.dyna_SetHint(0,((0,'normalized'),(1,'dipole'),(2,'randomWalk')))

        def cmd_Flags(self):
            return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

        def basic_Enable(self,msg):
            from moonray_modo.materials import selected
            return bool(selected())

        def basic_Execute(self,msg,flags):
            from moonray_modo import properties
            from moonray_modo.materials import selected
            value=validate(key,self.dyna_Float(0) if type(default) is float else self.dyna_Int(0))
            for item in selected():
                settings=properties.read(item)
                settings[key]=value
                properties.write(item,settings)

        def cmd_Query(self,index,query):
            from moonray_modo import properties
            from moonray_modo.materials import selected
            output=lx.object.ValueArray(query)
            for item in selected():
                value=validate(key,properties.read(item).get(key,default))
                if type(default) is float:
                    output.AddFloat(value)
                else:
                    output.AddInt(int(value))
    return MaterialControl


for _key in ('subsurface_model','anisotropy_angle','sss_input_normal','sss_resolve_self_intersections'):
    lx.bless(material_control(_key),'moonray.material.'+_key)


class DockPreview(lxu.command.BasicCommand):
    def cmd_Flags(self):
        return lx.symbol.fCMD_UI

    def basic_Execute(self,msg,flags):
        lx.eval('viewport.restore base.MoonRayForModoViewport false customview')

lx.bless(DockPreview,'moonray.dock')


class MoonRayGraphView(lxifc.CustomView):
    """The MoonShine graph editor in a Modo viewport (graph_dock): the selected material's graph, docked as Modo's
    Schematic is."""
    def customview_Init(self, pane):
        from PySide2 import QtWidgets
        from moonray_modo.graph_dock import GraphDock
        custom = lx.object.CustomPane(pane)
        if not custom.test():
            return False
        parent = lx.getQWidget(custom.GetParent())
        if parent is None:
            return False
        layout = parent.layout() or QtWidgets.QVBoxLayout(parent)
        layout.setContentsMargins(0, 0, 0, 0)
        self.dock = GraphDock(parent)
        layout.addWidget(self.dock)
        return True

    def customview_Cleanup(self, pane):
        if getattr(self, 'dock', None) is not None:
            self.dock.dispose()
            self.dock.deleteLater()
            self.dock = None


class DockGraph(lxu.command.BasicCommand):
    def cmd_Flags(self):
        return lx.symbol.fCMD_UI

    def basic_Execute(self, msg, flags):
        lx.eval('viewport.restore base.MoonRayGraphViewport false customview')


if not lx.service.Platform().IsHeadless():
    lx.bless(MoonRayGraphView, 'MoonRayGraphView', {lx.symbol.sSRV_USERNAME: 'MoonShine Graph'})
lx.bless(DockGraph, 'moonray.graph.dock')


class OpenGraphWindow(lxu.command.BasicCommand):
    """MoonRay > Open MoonShine Graph Editor: the graph editor in a window of its own, no graph in it yet
    (graph_dock.GraphWindow): the material selected in Modo, or one chosen from its list."""
    def cmd_Flags(self):
        return lx.symbol.fCMD_UI

    def basic_Execute(self, msg, flags):
        from moonray_modo.graph_dock import open_window
        open_window()


lx.bless(OpenGraphWindow, 'moonray.graph.open')


# Compatibility aliases for saved menus/macros. They once belonged to an external-render
# PView route, which is gone: Modo cannot host an external renderer in its native PView.
class NativePreviewStartup(lxu.command.BasicCommand):
    def cmd_Flags(self):
        return lx.symbol.fCMD_UI

    def basic_Execute(self, msg, flags):
        pass


lx.bless(NativePreviewStartup, 'moonray.native.startup')
lx.bless(OpenPreview, 'moonray.native.open')
lx.bless(DockPreview, 'moonray.native.dock')


class AnimationFrame(lxu.command.BasicCommand):
    def cmd_Flags(self):
        return lx.symbol.fCMD_UI

    def basic_Execute(self,msg,flags):
        from moonray_modo.animation import active
        if active is not None and active.running:
            active.capture()

lx.bless(AnimationFrame,'moonray.animationFrame')


class EditNativeMaterial(lxu.command.BasicCommand):
    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO
    def basic_Enable(self,msg):
        from moonray_modo.materials import selected
        return len(selected())==1
    def basic_Execute(self,msg,flags):
        from moonray_modo.materials import selected
        from moonray_modo.material_editor import edit
        items=selected()
        if len(items)!=1: raise ValueError('Select one Shader Tree material')
        edit(items[0],modo.Scene())

lx.bless(EditNativeMaterial,'moonray.material.editNative')


class AboutMoonRay(lxu.command.BasicCommand):
    def cmd_Flags(self): return lx.symbol.fCMD_UI
    def basic_Execute(self,msg,flags):
        from moonray_modo.about import show
        show()

lx.bless(AboutMoonRay,'moonray.about')


class ReportProblem(lxu.command.BasicCommand):
    """MoonRay > Report a Problem...: the engine report window (engine_report), with the preview's last failure and
    Render Log where the preview window is open."""
    def cmd_Flags(self): return lx.symbol.fCMD_UI
    def basic_Execute(self,msg,flags):
        from moonray_modo.engine_report import show_from_menu
        show_from_menu()

lx.bless(ReportProblem,'moonray.reportProblem')


class ResetPreview(lxu.command.BasicCommand):
    """MoonRay > Reset Preview Window...: the preview window closed, its settings backed up and cleared
    (preview_reset), and opened again with its defaults: for a window stuck in a state it cannot show (a tester's,
    empty with its toolbar in a corner, 2026-12-16)."""
    def cmd_Flags(self): return lx.symbol.fCMD_UI
    def basic_Execute(self,msg,flags):
        if lx.service.Platform().IsHeadless():
            lx.throw(lx.symbol.e_CMD_DISABLED)
        from moonray_modo import editor_style
        asked=editor_style.ask('Reset Preview Window',
            'Close the MoonRay Preview window and put its settings back to their defaults (engine, runtime, realtime, '
            'display and cache folder among them)? They are saved to a backup file first. A MoonRay view docked in a '
            'Modo layout takes the defaults when Modo starts again.','Reset',careful=True)
        if not asked:return
        try:lx.eval('layout.createOrClose MoonRayForModoWindow MoonRayForModoLayout false')
        except RuntimeError:pass
        from moonray_modo.preview_reset import reset
        path,count=reset()
        lx.eval('moonray.open')
        editor_style.say('Reset Preview Window',
            ('The preview window opened with its defaults. Its %d settings were saved to %s.'%(count,path)) if path else
            'The preview window opened with its defaults (it had no settings saved).')

lx.bless(ResetPreview,'moonray.preview.reset')


class PlaceCamera(lxu.command.BasicCommand):
    """The render camera put at a world matrix (16 numbers, the kit's rows; camera_navigation.place): a step of navigating
    it from the preview window with RT on (the user, 2026-12-17). Through its parent, in its own rotation order, its scale
    kept. Undoable, as a viewport's navigation through the camera is."""
    def __init__(self):
        super().__init__()
        self.dyna_Add('matrix', lx.symbol.sTYPE_STRING)
        # The camera to place (the preview's own: its camera list); none, the render camera.
        self.dyna_Add('camera', lx.symbol.sTYPE_STRING)
        self.basic_SetFlags(1, lx.symbol.fCMDARG_OPTIONAL)

    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def basic_Execute(self, msg, flags):
        from moonray_modo import camera_navigation
        values = [float(v) for v in self.dyna_String(0).split()]
        if len(values) != 16 or not all(v == v and abs(v) < 1e12 for v in values):
            raise ValueError('A camera matrix is 16 numbers')
        scene = modo.Scene()
        identity = self.dyna_String(1) if self.dyna_IsSet(1) else ''
        camera = scene.item(identity) if identity else scene.renderCamera
        if camera is None:
            return
        camera_navigation.place(camera, values)

lx.bless(PlaceCamera, 'moonray.preview.placeCamera')


class MoveCamera(PlaceCamera):
    """The same without an undo: a step of a drag in the preview window, whose end is one placeCamera from where it began
    (camera_navigation.Drag)."""
    def cmd_Flags(self):
        return lx.symbol.fCMD_INTERNAL


lx.bless(MoveCamera, 'moonray.preview.moveCamera')


class PlaceItems(lxu.command.BasicCommand):
    """Items given their position, rotation and scale (transform_tool.written): the end of a pull at the transform widget in the
    preview window, which one Undo takes back whole. Keys are made where Modo's own tools make them."""
    def __init__(self):
        super().__init__()
        self.dyna_Add('items', lx.symbol.sTYPE_STRING)

    def cmd_Flags(self):
        return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO

    def basic_Execute(self, msg, flags):
        from moonray_modo import transform_tool
        transform_tool.place(transform_tool.read(self.dyna_String(0)))


lx.bless(PlaceItems, 'moonray.preview.placeItems')


class MoveItems(PlaceItems):
    """The same without an undo: a step of the pull, whose end is one placeItems from where it began (transform_tool.Drag)."""
    def cmd_Flags(self):
        return lx.symbol.fCMD_INTERNAL


lx.bless(MoveItems, 'moonray.preview.moveItems')


def cache_command(programs):
    """MoonRay > Clear Caches (Keep Shaders)... (programs False) and Clear All Caches... (True): what the kit keeps in
    its cache folder removed (cache_folder.clear), asked first and said after. All Caches takes the compiled GPU programs
    too, which take minutes to make again (the user, 2026-12-16: one to clear all, one to clear all but the shaders)."""
    class ClearCaches(lxu.command.BasicCommand):
        def cmd_Flags(self): return lx.symbol.fCMD_UI
        def basic_Execute(self,msg,flags):
            if lx.service.Platform().IsHeadless():
                lx.throw(lx.symbol.e_CMD_DISABLED)
            import modo
            from moonray_modo import cache_folder
            title='Clear All Caches' if programs else 'Clear Caches (Keep Shaders)'
            what=('Everything the kit keeps in %s: kept scenes and meshes, converted textures and environments, baked lights '
                  'and graphs, XPU2\'s geometry and Rhea\'s radiance cache%s. They are made again when next needed, so the next '
                  'render of each scene takes longer.'%(cache_folder.root(),
                  ', and the compiled GPU programs of MoonLightIPR and XPU2' if programs else ''))
            if programs:
                what+=('\n\nAfter this, choose Compile XPU2 Shaders before rendering with XPU2 (about 15 minutes), and '
                       'MoonLightIPR compiles its programs again when it next starts (a few minutes).')
            else:
                what+='\n\nThe compiled GPU programs are kept: nothing has to be compiled again.'
            # Qt's own box, which wraps a long text by itself: Modo's dialogs grew as wide as the longest line. (With its label
            # given a width Qt found the box narrow enough and wrapped nothing: the text was cut off at the right.)
            from PySide2 import QtWidgets
            from moonray_modo import editor_style
            def box(text,question):
                shown=editor_style.box('Question' if question else 'Information',title,text,
                                       QtWidgets.QMessageBox.Yes|QtWidgets.QMessageBox.No if question else QtWidgets.QMessageBox.Ok)
                if question:shown.setDefaultButton(QtWidgets.QMessageBox.No)
                return shown.exec_()
            if box(what+'\n\nClear them now?',True)!=QtWidgets.QMessageBox.Yes:return
            removed,freed,left=cache_folder.clear(programs=programs)
            said=('%d files removed, %.1f GB freed.'%(removed,freed/1024**3) if freed>=1024**3
                  else '%d files removed, %.0f MB freed.'%(removed,freed/1024**2))
            if left:said+='\n%d files in use by a render were left; clear again once it is done.'%left
            box(said,False)
    return ClearCaches


lx.bless(cache_command(False),'moonray.cache.clear')
lx.bless(cache_command(True),'moonray.cache.clearAll')


class MoonRayTerminal(lxu.command.BasicCommand):
    def cmd_Flags(self): return lx.symbol.fCMD_UI
    def basic_Execute(self,msg,flags):
        from PySide2 import QtWidgets
        from moonray_modo.terminal import show
        show(QtWidgets.QApplication.activeWindow())

lx.bless(MoonRayTerminal,'moonray.terminal')


class CaptureMotion(lxu.command.BasicCommand):
    def cmd_Flags(self):return lx.symbol.fCMD_UI
    def basic_Execute(self,msg,flags):
        from moonray_modo import animation
        if animation.single_request is not None:animation.single_result=animation.single_request()

lx.bless(CaptureMotion,'moonray.captureMotion')


class RelinkAssets(lxu.command.BasicCommand):
    def cmd_Flags(self):return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO
    def basic_Execute(self,msg,flags):
        from moonray_modo.asset_relink import show
        show()
lx.bless(RelinkAssets,'moonray.assets.relink')


class AssetLibrary(lxu.command.BasicCommand):
    def basic_Execute(self,msg,flags):
        from moonray_modo.asset_browser import show
        show()

class AssignLibraryMaterial(lxu.command.BasicCommand):
    def __init__(self):
        super().__init__();self.dyna_Add('settings',lx.symbol.sTYPE_STRING)
    def cmd_Flags(self):return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO
    def basic_Execute(self,msg,flags):
        from moonray_modo import properties,materials,shader_library
        values=properties.decode(self.dyna_String(0));shader=values['shader'];parameters=shader_library.validate(shader,values.get('parameters',{}))
        material=materials.assign(shader)
        settings=properties.read(material);settings['native_parameters']=dict(settings.get('native_parameters') or {},**parameters);properties.write(material,settings)

lx.bless(AssetLibrary,'moonray.library')


class RhizomeWindow(lxu.command.BasicCommand):
    """MoonRay > Rhizome: Decentralized Rendering: XPU2 across the studio's machines (rhizome_window.py)."""
    def cmd_Flags(self): return lx.symbol.fCMD_UI
    def basic_Execute(self, msg, flags):
        from moonray_modo.rhizome_window import show
        show()
lx.bless(RhizomeWindow, 'moonray.rhizome')


class ConvertLxo(lxu.command.BasicCommand):
    """MoonRay > Convert LXO to RDL: Modo scenes on disk written as MoonRay scenes in the background (lxo_convert_window.py)."""
    def cmd_Flags(self): return lx.symbol.fCMD_UI
    def basic_Execute(self, msg, flags):
        from moonray_modo.lxo_convert_window import show
        show()
lx.bless(ConvertLxo, 'moonray.lxo.convert')


class LinksWindow(lxu.command.BasicCommand):
    """MoonRay > Links: the scene's meshes linked to .lxo files of their own (Scene Proxies), edited in the scene and
    written back on save, as Illustrator's Links panel lists placed images (links_window.py)."""
    def cmd_Flags(self): return lx.symbol.fCMD_UI
    def basic_Execute(self, msg, flags):
        from moonray_modo.links_window import show
        show()
lx.bless(LinksWindow, 'moonray.links')


class LinksAct(lxu.command.BasicCommand):
    """What the Links panel does (links.ACTIONS: link, edit, update, done, relink, embed, standin, saved), as one
    command: Modo lets a script change an item (its link record, a tag) only inside a command, and the action is one step
    to undo. ids: the items, as JSON; path: the folder linked to (link), the file relinked to (relink) or the stand-in
    (standin)."""
    def __init__(self):
        super().__init__()
        self.dyna_Add('action', lx.symbol.sTYPE_STRING)
        self.dyna_Add('ids', lx.symbol.sTYPE_STRING)
        self.dyna_Add('path', lx.symbol.sTYPE_STRING)
        self.basic_SetFlags(1, lx.symbol.fCMDARG_OPTIONAL)
        self.basic_SetFlags(2, lx.symbol.fCMDARG_OPTIONAL)
    def cmd_Flags(self): return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO
    def basic_Execute(self, msg, flags):
        from moonray_modo import links
        links.act(self.dyna_String(0), self.dyna_String(1) if self.dyna_IsSet(1) else '', self.dyna_String(2) if self.dyna_IsSet(2) else '')
lx.bless(LinksAct, 'moonray.links.act')


# Saving a scene writes its meshes being edited from their links to their files (links.after_save), whether the Links
# window has been opened or not.
try:
    from moonray_modo import links as _links
    _links.watch_saves()
except Exception as _exc:
    lx.out('MoonRay Links will not write edited meshes on save: %s' % _exc)
lx.bless(AssignLibraryMaterial,'moonray.library.assign')

class AssignMaterialBundle(lxu.command.BasicCommand):
    def __init__(self):
        super().__init__();self.dyna_Add('settings',lx.symbol.sTYPE_STRING)
    def cmd_Flags(self):return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO
    def basic_Execute(self,msg,flags):
        from moonray_modo import properties,material_bundle
        material_bundle.assign(properties.decode(self.dyna_String(0))['path'])
lx.bless(AssignMaterialBundle,'moonray.library.bundle')


class ImportRdl(lxu.command.BasicCommand):
    def cmd_Flags(self):return lx.symbol.fCMD_UI
    def basic_Execute(self,msg,flags):
        from moonray_modo.rdl_import_dialog import show
        show()

class ApplyRdl(lxu.command.BasicCommand):
    def cmd_Flags(self):return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO
    def basic_Execute(self,msg,flags):
        from moonray_modo import rdl_import
        if rdl_import.pending is None:raise ValueError('Choose an RDL scene in MoonRay > Import RDL scene first')
        rdl_import.result=rdl_import.apply(rdl_import.pending,rdl_import.pending.get('alone',True),rdl_import.pending.get('progress'))

lx.bless(ImportRdl,'moonray.rdl.import')
lx.bless(ApplyRdl,'moonray.rdl.apply')


class ImportLibraryAsset(lxu.command.BasicCommand):
    def __init__(self):
        super().__init__();self.dyna_Add('settings',lx.symbol.sTYPE_STRING)
    def cmd_Flags(self):return lx.symbol.fCMD_MODEL | lx.symbol.fCMD_UNDO
    def basic_Execute(self,msg,flags):
        from moonray_modo import properties,asset_import
        values=properties.decode(self.dyna_String(0))
        asset_import.execute(values['path'],values.get('material_name'))
lx.bless(ImportLibraryAsset,'moonray.library.importAsset')


# MoonLightIPR's kernels compiled into OptiX's cache in the background as Modo opens, where they were compiled for this
# machine before and the cache lost them (a kit install that changed them, a driver update): the first preview of each
# kind of scene then starts in seconds rather than after a minute or more (moonlightipr_session.warm_up).
if not lx.service.Platform().IsHeadless():
    try:
        from moonray_modo import moonlightipr_session as _moonlightipr_session
        _moonlightipr_session.warm_up()
    except Exception:
        pass
