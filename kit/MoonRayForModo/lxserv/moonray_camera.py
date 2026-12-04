# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The camera the scene renders through, as one popup: Modo's render camera or a MoonRay camera item.

moonray_modo/camera_choice.py keeps the choice, in the MoonRay cameras' own "render through
this camera" channels. The Render item's MoonRay form and the preview window both show this
command's popup.
"""
import os
import sys
package_root=os.path.join(os.path.dirname(os.path.dirname(__file__)),"python")
if package_root not in sys.path: sys.path.insert(0,package_root)
import lx
import lxifc
import lxu.command


def _same(kind, *args):
    """One popup description for each set of choices (moonray_modo.hint_cache); the kit is on the path only once commands run."""
    from moonray_modo.hint_cache import same
    return same(kind, *args)


class Hints(lxifc.UIValueHints):
    """The events the popup follows and its (internal name, label) entries."""
    def __init__(self,notifiers,entries):self._notifiers,self._entries=notifiers,entries
    def uiv_Flags(self):return lx.symbol.fVALHINT_POPUPS
    def uiv_PopCount(self):return len(self._entries)
    def uiv_PopUserName(self,index):return self._entries[index][1]
    def uiv_PopInternalName(self,index):return self._entries[index][0]
    def uiv_NotifierCount(self):return len(self._notifiers)
    def uiv_NotifierByIndex(self,index):return self._notifiers[index]


def register():
    from moonray_modo import camera_choice,property_notifications
    WATCHED=(('select.event','item +v'),(property_notifications.NAME,''))

    class Camera(lxu.command.BasicCommand):
        def __init__(self):
            super().__init__()
            self.dyna_Add('camera',lx.symbol.sTYPE_INTEGER)
            self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def arg_UIValueHints(self,index):
            return _same(Hints,WATCHED,[('camera%d'%i,label) for i,(label,_) in enumerate(camera_choice.choices())])
        def cmd_Query(self,index,query):
            identities=[identity for _,identity in camera_choice.choices()]
            current=camera_choice.current()
            lx.object.ValueArray(query).AddInt(identities.index(current) if current in identities else 0)
        def basic_Execute(self,msg,flags):
            entries=camera_choice.choices();index=self.dyna_Int(0)
            if not 0<=index<len(entries):raise ValueError('No such camera')
            camera_choice.choose(entries[index][1])
            property_notifications.notify()

    lx.bless(Camera,'moonray.camera')

    class Dicing(lxu.command.BasicCommand):
        """The camera MoonRay works adaptive tessellation out for: the render camera, or another of the scene's."""
        def __init__(self):
            super().__init__()
            self.dyna_Add('camera',lx.symbol.sTYPE_INTEGER)
            self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def arg_UIValueHints(self,index):
            return _same(Hints,WATCHED,[('dicing%d'%i,label) for i,(label,_) in enumerate(camera_choice.dicing_choices())])
        def cmd_Query(self,index,query):
            identities=[identity for _,identity in camera_choice.dicing_choices()]
            current=camera_choice.dicing_current()
            lx.object.ValueArray(query).AddInt(identities.index(current) if current in identities else 0)
        def basic_Execute(self,msg,flags):
            entries=camera_choice.dicing_choices();index=self.dyna_Int(0)
            if not 0<=index<len(entries):raise ValueError('No such camera')
            camera_choice.dicing_choose(entries[index][1])
            property_notifications.notify()

    lx.bless(Dicing,'moonray.dicing_camera')

    class Convert(lxu.command.BasicCommand):
        """The selected Modo cameras (or the render camera) made into MoonRay camera items of the kind chosen in its popup;
        run from a menu, Modo asks for the kind, starting on the one the camera is most like."""
        def __init__(self):
            super().__init__()
            self.dyna_Add('kind',lx.symbol.sTYPE_INTEGER)
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Enable(self,msg):
            from moonray_modo.camera_convert import selected_cameras
            try:return bool(selected_cameras())
            except Exception:return False
        def arg_UIValueHints(self,index):
            from moonray_modo.camera_convert import KINDS
            return _same(Hints,(),[(kind,label) for kind,label in KINDS])
        def cmd_DialogInit(self):
            from moonray_modo.camera_convert import KINDS,selected_cameras,suited
            cameras=selected_cameras()
            kinds=[kind for kind,_ in KINDS]
            self.attr_SetInt(0,kinds.index(suited(cameras[0])) if cameras else 0)
        def basic_Execute(self,msg,flags):
            import modo
            from moonray_modo.camera_convert import KINDS,convert,selected_cameras
            index=self.dyna_Int(0)
            if not 0<=index<len(KINDS):raise ValueError('No such MoonRay camera')
            made=[convert(camera,KINDS[index][0]) for camera in selected_cameras()]
            if made:modo.Scene().select(made)
            property_notifications.notify()

    lx.bless(Convert,'moonray.camera.convert')

    class Revert(lxu.command.BasicCommand):
        """The selected MoonRay cameras made Modo's own cameras again (Change to Modo Camera), framing as they did."""
        def cmd_Flags(self):return lx.symbol.fCMD_MODEL|lx.symbol.fCMD_UNDO
        def basic_Enable(self,msg):
            from moonray_modo.camera_convert import selected_moonray_cameras
            try:return bool(selected_moonray_cameras())
            except Exception:return False
        def basic_Execute(self,msg,flags):
            import modo
            from moonray_modo.camera_convert import revert,selected_moonray_cameras
            made=[revert(camera) for camera in selected_moonray_cameras()]
            if made:modo.Scene().select(made)
            property_notifications.notify()

    lx.bless(Revert,'moonray.camera.revert')


# A fault here must not keep the rest of the kit from loading.
try:register()
except Exception as exc:
    try:lx.out('The MoonRay camera chooser is unavailable: %s'%exc)
    except Exception:pass
