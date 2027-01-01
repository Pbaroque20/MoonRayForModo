# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What MoonRay adds to Modo's own Preferences: whether the M key assigns a MoonRay material."""
import os
import sys
package_root=os.path.join(os.path.dirname(os.path.dirname(__file__)),"python")
if package_root not in sys.path: sys.path.insert(0,package_root)
import lx
import lxu.command

# The key map the option writes beside the kit's other configuration, which Modo reads when it starts. While the
# option is off there is no such file, and the key is Modo's own as it always was. (Modo's command for mapping a key
# from a script brought Modo down when it was tried, so the key map is written rather than asked for.)
def _same(kind, *args):
    """One popup description for each set of choices (moonray_modo.hint_cache); the kit is on the path only once commands run."""
    from moonray_modo.hint_cache import same
    return same(kind, *args)


KEYS=os.path.join(os.path.dirname(os.path.dirname(__file__)),'moonray_keys.cfg')
MAPPED='''<?xml version="1.0" encoding="UTF-8"?>
<configuration>
  <!-- Written by MoonRay's preference "M assigns a MoonRay material". Switch that off to remove this file. -->
  <atom type="InputRemapping">
    <hash type="Region" key=".global+(stateless)+.anywhere@m">moonray.material.assign</hash>
  </atom>
</configuration>
'''


class AssignKey(lxu.command.BasicCommand):
    """Give the M key to MoonRay's Assign Material from the next time Modo starts, or back to Modo's."""
    def __init__(self):
        super().__init__()
        self.dyna_Add('value',lx.symbol.sTYPE_BOOLEAN)
        self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
    def cmd_Flags(self):return lx.symbol.fCMD_UI
    def basic_Enable(self,msg):return True
    def cmd_Query(self,index,query):
        lx.object.ValueArray(query).AddInt(1 if os.path.isfile(KEYS) else 0)
    def basic_Execute(self,msg,flags):
        if self.dyna_Int(0):
            with open(KEYS,'w',encoding='utf-8') as held:held.write(MAPPED)
        elif os.path.isfile(KEYS):
            os.remove(KEYS)


lx.bless(AssignKey,'moonray.pref.assignKey')


# The rest of the page: what the plugin remembers on this machine, kept where the preview window keeps its own.
import lxifc


class Listed(lxifc.UIValueHints):
    """A popup's entries: (what is stored, what is shown)."""
    def __init__(self,entries):self._entries=entries
    def uiv_Flags(self):return lx.symbol.fVALHINT_POPUPS
    def uiv_PopCount(self):return len(self._entries)
    def uiv_PopUserName(self,index):return self._entries[index][1]
    def uiv_PopInternalName(self,index):return str(self._entries[index][0])


def held():
    from moonray_modo.preferences import Preferences
    return Preferences()


def render_settings_changed():
    """The Render item's form looks again: a field it greys by a preference only changes when told."""
    from moonray_modo import property_notifications
    property_notifications.notify()


def _followed():
    """The kit's commands' notifier, so that a preference changed elsewhere (Preview Preferences) is shown here as it is."""
    from moonray_modo import property_notifications
    return property_notifications.Followed, ((property_notifications.NAME,''),)


def switch(key,changed=None):
    Followed,watched=_followed()
    class Switch(Followed,lxu.command.BasicCommand):
        WATCHED=watched
        def __init__(self):
            super().__init__()
            self.dyna_Add('value',lx.symbol.sTYPE_BOOLEAN)
            self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
        def cmd_Flags(self):return lx.symbol.fCMD_UI
        def basic_Enable(self,msg):return True
        def cmd_Query(self,index,query):lx.object.ValueArray(query).AddInt(1 if held().get(key) else 0)
        def basic_Execute(self,msg,flags):
            held().set(key,bool(self.dyna_Int(0)))
            if changed:changed()
    return Switch


def number(key,least,most):
    class Number(lxu.command.BasicCommand):
        def __init__(self):
            super().__init__()
            self.dyna_Add('value',lx.symbol.sTYPE_FLOAT)
            self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
        def cmd_Flags(self):return lx.symbol.fCMD_UI
        def basic_Enable(self,msg):return True
        def cmd_Query(self,index,query):lx.object.ValueArray(query).AddFloat(float(held().get(key)))
        def basic_Execute(self,msg,flags):held().set(key,max(least,min(most,float(self.dyna_Float(0)))))
    return Number


def choice(key,entries,changed=None):
    """entries are (what is stored, what is shown), or a function giving them; changed is called after a choice."""
    Followed,watched=_followed()
    class Choice(Followed,lxu.command.BasicCommand):
        WATCHED=watched
        def __init__(self):
            super().__init__()
            self.dyna_Add('value',lx.symbol.sTYPE_INTEGER)
            self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
        def cmd_Flags(self):return lx.symbol.fCMD_UI
        def basic_Enable(self,msg):return True
        def listed(self):return entries() if callable(entries) else entries
        def arg_UIValueHints(self,index):return _same(Listed,self.listed())
        def cmd_Query(self,index,query):
            values=[value for value,_ in self.listed()];now=held().get(key)
            lx.object.ValueArray(query).AddInt(values.index(now) if now in values else 0)
        def basic_Execute(self,msg,flags):
            values=[value for value,_ in self.listed()];index=self.dyna_Int(0)
            if 0<=index<len(values):
                held().set(key,values[index])
                if changed:changed()
    return Choice


def scene_cache_changed():
    """What the kit holds of its cache folder's settings is read anew."""
    from moonray_modo import cache_folder
    cache_folder.forget()


def draft_widths():
    from moonray_modo.preferences import DRAFT_WIDTHS
    return [(float(width),'%d'%width) for width in DRAFT_WIDTHS]


def shaders():
    from moonray_modo import shader_library
    return [(name,name) for name in sorted(shader_library.catalog())]


class RuntimeFolder(lxu.command.BasicCommand):
    """Where the MoonRay runtime is: typed, or left empty for the one that came with the kit."""
    def __init__(self):
        super().__init__()
        self.dyna_Add('value',lx.symbol.sTYPE_STRING)
        self.basic_SetFlags(0,lx.symbol.fCMDARG_QUERY)
    def cmd_Flags(self):return lx.symbol.fCMD_UI
    def basic_Enable(self,msg):return True
    def cmd_Query(self,index,query):lx.object.ValueArray(query).AddString(str(held().get('runtime')))
    def basic_Execute(self,msg,flags):held().set('runtime',self.dyna_String(0).strip())


class RuntimeBrowse(lxu.command.BasicCommand):
    """Choose the MoonRay runtime's folder from a dialog."""
    def cmd_Flags(self):return lx.symbol.fCMD_UI
    def basic_Enable(self,msg):return True
    def basic_Execute(self,msg,flags):
        import modo
        try:path=modo.dialogs.dirBrowse('Folder of the MoonRay runtime',str(held().get('runtime')))
        except RuntimeError:return
        if path:held().set('runtime',path)


lx.bless(choice('cpu_isa', (('avx2', 'AVX2'), ('avx', 'AVX')), render_settings_changed), 'moonray.pref.cpuIsa')
lx.bless(choice('open_engine',(('moonray','MoonRay'),('moonray_ls','MoonRay LS'),('moonlightipr','MoonLightIPR'))),'moonray.pref.engine')
lx.bless(choice('environment_lighting',(('moonray','MoonRay: always'),('modo','Follow Modo: with Global Illumination on'))),'moonray.pref.environmentLighting')
lx.bless(choice('environment_stacking',(('override','Override: each ray sees the topmost'),('add','Add: each adds to those under it'))),'moonray.pref.environmentStacking')
lx.bless(switch('ipr'),'moonray.pref.live')
lx.bless(switch('render_on_open'),'moonray.pref.renderOnOpen')
lx.bless(switch('notices_open'),'moonray.pref.noticesOpen')
# Modo's redraw of a skin put off while one of its joints is pulled, where it is slow (deferred_meshops; the user, 2027-01-01: "a setting in moonray system prefs").
lx.bless(switch('deferred_meshops'),'moonray.pref.deferredMeshops')
# The Scene cache, as in the Preview Preferences too.
lx.bless(switch('scene_cache',scene_cache_changed),'moonray.pref.sceneCache')
lx.bless(switch('toon_terminator'),'moonray.pref.toonTerminator')
lx.bless(switch('toon_albedo'),'moonray.pref.toonAlbedo')
lx.bless(switch('denoise_clean_guides'),'moonray.pref.denoiseCleanGuides')
lx.bless(switch('light_motion'),'moonray.pref.lightMotion')
lx.bless(switch('crypto_volumes'),'moonray.pref.cryptoVolumes')
lx.bless(switch('fog_alpha'),'moonray.pref.fogAlpha')
lx.bless(switch('camera_light_lpe'),'moonray.pref.cameraLightLpe')
lx.bless(switch('mirrored_meshes'),'moonray.pref.mirroredMeshes')
lx.bless(switch('scalar_emission'),'moonray.pref.scalarEmission')
lx.bless(switch('tilt_shift'),'moonray.pref.tiltShift')
lx.bless(switch('rainbow'),'moonray.pref.rainbow')
lx.bless(switch('booleans'),'moonray.pref.booleans')
lx.bless(switch('dielectrics'),'moonray.pref.dielectrics')
lx.bless(switch('round_edges'),'moonray.pref.roundEdges')
lx.bless(switch('displaced_hard_edges'),'moonray.pref.displacedHardEdges')
lx.bless(switch('camera_only_lights'),'moonray.pref.cameraOnlyLights')
lx.bless(switch('lens_lights'),'moonray.pref.lensLights')
lx.bless(switch('cookie_unblurred'),'moonray.pref.cookieUnblurred')
lx.bless(switch('rotation_keys'),'moonray.pref.rotationKeys')
lx.bless(switch('rotation_axis'),'moonray.pref.rotationAxis')
lx.bless(switch('wireframe_presence'),'moonray.pref.wireframePresence')
lx.bless(switch('srgb_curve'),'moonray.pref.srgbCurve')
lx.bless(switch('eight_bit_textures'),'moonray.pref.eightBitTextures')
lx.bless(switch('presence_shadows_auto',render_settings_changed),'moonray.pref.presenceShadowsAuto')
lx.bless(switch('toon_lines_apart'),'moonray.pref.toonLinesApart')
lx.bless(switch('toon_close_gaps'),'moonray.pref.toonCloseGaps')
lx.bless(switch('toon_ink_color'),'moonray.pref.toonInkColor')
lx.bless(switch('toon_smooth_lines'),'moonray.pref.toonSmoothLines')
lx.bless(switch('filter_inputs'),'moonray.pref.filterInputs')
lx.bless(switch('crypto_once'),'moonray.pref.cryptoOnce')
lx.bless(switch('settled_filters'),'moonray.pref.settledFilters')
lx.bless(switch('dso_search'),'moonray.pref.dsoSearch')
lx.bless(switch('drain_tiles'),'moonray.pref.drainTiles')
lx.bless(switch('binary_geometry'),'moonray.pref.binaryGeometry')
lx.bless(switch('low_latency'),'moonray.pref.lowLatency')
lx.bless(switch('usd_specular'),'moonray.pref.usdSpecular')
lx.bless(switch('opaque_alpha'),'moonray.pref.opaqueAlpha')
lx.bless(switch('transmission_roughness'),'moonray.pref.transmissionRoughness')
lx.bless(switch('auto_xpu'),'moonray.pref.autoXpu')
from moonray_modo.preferences import XPU_REALTIME_CHOICES, XPU_SCHEDULING_CHOICES, LINUX_XPU_PREVIEWS
lx.bless(choice('linux_xpu_previews',LINUX_XPU_PREVIEWS),'moonray.pref.linuxXpuPreviews')
# The Render item's form greys Important Parts First under Linux scheduling: told to look again.
lx.bless(choice('xpu_scheduling',XPU_SCHEDULING_CHOICES,render_settings_changed),'moonray.pref.xpuScheduling')
lx.bless(choice('xpu_realtime_mode',XPU_REALTIME_CHOICES,render_settings_changed),'moonray.pref.xpuRealtime')
lx.bless(switch('pbr_validity',render_settings_changed),'moonray.pref.pbrValidity')
# The Render item's form greys Smart Render, Safe Denoising and XPU2's sampling by this choice: told to look again.
lx.bless(choice('xpu2/renderer',(('xpu','MoonRay XPU'),('xpu2','MoonRay XPU2')),render_settings_changed),'moonray.pref.xpu2')
lx.bless(switch('xpu2/adaptive_chain'),'moonray.pref.xpu2Chain')
lx.bless(choice('xpu2/devices',(('both','Processor and graphics cards'),('gpu','Graphics cards only'),('cpu','Processor only'))),'moonray.pref.xpu2Devices')
lx.bless(choice('xpu2/rt_cap',(('none','None'),('30','30'),('60','60'))),'moonray.pref.xpu2RealtimeCap')
lx.bless(switch('ngon_ears'),'moonray.pref.ngonEars')
lx.bless(switch('bump_node'),'moonray.pref.bumpNode')
lx.bless(switch('environment_projections'),'moonray.pref.environmentProjections')
lx.bless(switch('ocean'),'moonray.pref.ocean')
lx.bless(switch('surface_projections'),'moonray.pref.surfaceProjections')
lx.bless(switch('backplate'),'moonray.pref.backplate')
lx.bless(switch('glass_alpha'),'moonray.pref.glassAlpha')
lx.bless(switch('flake_caches'),'moonray.pref.flakeCaches')
lx.bless(switch('mirror_outside_total'),'moonray.pref.mirrorOutsideTotal')
lx.bless(switch('thin_glass_shadows'),'moonray.pref.thinGlassShadows')
lx.bless(switch('open_sheet_refraction'),'moonray.pref.openMeshRefraction')
lx.bless(switch('ocean_split'),'moonray.pref.oceanSplit')
lx.bless(switch('vdb_blackbody'),'moonray.pref.vdbBlackbody')
lx.bless(switch('vdb_sequences'),'moonray.pref.vdbSequences')
lx.bless(switch('alembic_import'),'moonray.pref.alembicImport')
lx.bless(choice('assign/shader',shaders),'moonray.pref.assignType')
lx.bless(switch('assign/smooth'),'moonray.pref.assignSmooth')
lx.bless(number('assign/angle',0.0,180.0),'moonray.pref.assignAngle')
lx.bless(choice('draft/ink',(('tan','Tan'),('purple','Pastel purple'),('grey','Grey'))),'moonray.pref.draftInk')
lx.bless(choice('draft/width',draft_widths),'moonray.pref.draftWidth')
lx.bless(number('light_intensity',0.0,1e9),'moonray.pref.lightIntensity')
lx.bless(choice('working_space',(('rec709','Linear Rec.709'),('acescg','ACEScg (AP1, D60)'))),'moonray.pref.workingSpace')
lx.bless(RuntimeFolder,'moonray.pref.runtime')
lx.bless(RuntimeBrowse,'moonray.pref.runtimeBrowse')


class ReleaseIdleRenderers(lxu.command.BasicCommand):
    """Free completed sessions only; never interrupt sampling or queued work."""
    def cmd_Flags(self): return lx.symbol.fCMD_UI
    def basic_Enable(self, msg): return True
    def basic_Execute(self, msg, flags):
        from PySide2 import QtWidgets
        from moonray_modo.render import Renderer
        released = 0
        seen = set()
        # The preview windows and the graph editors' MoonRay Widgets, from the kit's own lists: not every widget of
        # Modo's, which gave each a Python wrapper, and Modo crashed as it quit.
        from moonray_modo.panel import live_panels
        from moonray_modo import node_editor
        holders = list(live_panels()) + [getattr(e, 'material_preview', None) for e in list(node_editor._open.values())]
        for widget in holders:
            renderer = getattr(widget, 'renderer', None)
            if not isinstance(renderer, Renderer) or id(renderer) in seen: continue
            seen.add(id(renderer))
            for session in (renderer.session, renderer.moonlightipr):
                released += int(session.idle.release_now())
        lx.out('MoonRay: released %d idle renderer session(s); active renders were left running.' % released)

lx.bless(choice('idle_release_minutes', ((0,'Never'),(1,'After 1 minute'),(5,'After 5 minutes'),(15,'After 15 minutes'),(30,'After 30 minutes'))),'moonray.pref.idleRelease')
lx.bless(ReleaseIdleRenderers,'moonray.releaseIdle')
