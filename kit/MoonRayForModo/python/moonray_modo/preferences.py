# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What the preview window remembers on this machine, apart from any scene."""
import functools

from PySide2 import QtCore, QtWidgets
from . import editor_style, native

# Of the previews (MoonRay LS and MoonLightIPR). MoonRay itself renders at the camera's resolution.
SIZES = (('320 px wide', 320), ('640 px wide', 640), ('960 px wide', 960), ('1280 px wide', 1280))
# The realtime preview's resolution as a share of the render's (preview_fraction): the render's size divided by it, so a
# tall picture is made as small as a wide one. It took the place of a width in pixels (preview_size), which a tall
# picture could stay full size under. MoonRay LS renders at it too (it had a Resolution of its own for a day, and a width
# limit in pixels before).
# Fit to window (FIT): as large as the preview window shows the picture, in the screen's own pixels, never larger than
# the render (panel._fit_width), made again when the window is made larger or smaller. A user, 2026-12-13: "Is it
# possible to 'read' the size of the MoonRay preview monitor and adjust the preview resolution according to that? I have
# scenes where I have a render resolution of 5K and always have to tinker with the preview sizes."
FIT = -1
FRACTIONS = (('Fit to window', FIT), ('Full resolution', 1), ('1/2 resolution', 2), ('1/3 resolution', 3),
             ('1/4 resolution', 4), ('1/8 resolution', 8), ('1/16 resolution', 16))


def fraction_of_width(width, reference=1920):
    """The share nearest a width in pixels once chosen (preview_size, 320 to 1280), taken of a render the reference
    wide: Full to a quarter, the shares there were when widths were left behind."""
    share = max(1.0, float(width)) / reference
    shares = [value for _, value in FRACTIONS if value > 0][:4]
    return min(shares, key=lambda divisor: abs(1.0 / divisor - share))
# key: (default, kind)
KEYS = {
    'cpu_isa': ('', str),
    'runtime': ('', str), 'cache_folder': ('', str), 'scene_cache': (True, bool), 'preview_engine': ('moonray', str), 'open_engine': ('moonray', str), 'preview_size': (640, int),
    # The realtime preview at the render's resolution divided by this (FRACTIONS); 0, not chosen: from preview_size.
    'preview_fraction': (0, int),
    # Whether the environment lights the scene always, as a path tracer has it ('moonray'), or only with Global
    # Illumination on in the Render item, as Modo's own renderer has it ('modo').
    'environment_lighting': ('moonray', str),
    # Environments one above another: each ray sees the topmost it is let see ('override', as Modo), or all add ('add').
    'environment_stacking': ('override', str),
    # 0: an idle renderer is kept until its scene closes (Panel._scene_closed), its GPU given no work meanwhile.
    'idle_release_minutes': (0, int),
    'persistent_preview': (True, bool), 'memory_hud': (True, bool),
    'ipr': (False, bool), 'show_buckets': (True, bool), 'rt_motion_blur': (True, bool), 'rt_camera_navigation': (False, bool), 'transform_handles': (True, bool), 'preview_camera': ('', str), 'worker_tiles': (True, bool), 'handoff_tiles': (True, bool), 'clay': ('materials', str),
    # The kit's own, with no control: XPU2's hand-off tiles (Show Handoff Tiles) drawn over a realtime preview too.
    # Off, they show over renders only: realtime starts again at every edit, and its hand-offs flicker over the picture.
    'handoff_tiles_realtime': (False, bool),
    'display_gamma': (1.0, float),
    # The strip of takes under the picture, the list of what two of them differ in beside it, and how many times over their
    # difference is shown (takes_view).
    'takes/open': (False, bool), 'takes/settings': (True, bool), 'takes/gain': (8, int),
    # Which of the Diagnostics' two panes is shown (advice.PANES), and which of their sections on the scene are folded away, their
    # names with commas between (facts_view).
    'takes/pane': ('samples', str), 'takes/folded': ('', str),
    # Set on the MoonRay page of Modo's Preferences: what Assign Material starts with, the ink of a draft, whether a
    # preview starts as its window opens, how bright a new MoonRay light is, and whether notices open by themselves.
    'assign/shader': ('DwaBaseMaterial', str), 'assign/smooth': (True, bool), 'assign/angle': (40.0, float),
    # Toon materials lit by their smooth normals on coarse meshes, without steps along the faces (MoonRay reads it
    # as it starts; native.toon_terminator).
    'toon_terminator': (True, bool),
    # Toon materials denoise as other materials do: MoonRay's albedo output gives them their own colour
    # (native.toon_albedo).
    'toon_albedo': (True, bool),
    # Open Image Denoise cleans the albedo and normal guides first and trusts them (native.denoise_clean_guides).
    'denoise_clean_guides': (True, bool),
    # Presence shadows on where a material is cut out by a map, and off where none is (presence_shadows).
    'presence_shadows_auto': (True, bool),
    # Moving lights blur: MoonRay's mb switch set on a light that moves during the shutter (native.light_motion).
    'light_motion': (True, bool),
    # Fog in Cryptomatte, with mattes of its own (native.crypto_volumes).
    'crypto_volumes': (True, bool),
    # Fog in front of a see-through surface in alpha (native.fog_alpha), and each Cryptomatte sample counted once
    # (native.crypto_once).
    'fog_alpha': (True, bool), 'camera_light_lpe': (True, bool), 'mirrored_meshes': (True, bool), 'scalar_emission': (True, bool), 'tilt_shift': (True, bool), 'rainbow': (True, bool), 'booleans': (True, bool), 'dielectrics': (True, bool), 'round_edges': (True, bool), 'displaced_hard_edges': (True, bool), 'eight_bit_textures': (True, bool), 'toon_lines_apart': (True, bool), 'toon_close_gaps': (True, bool), 'toon_ink_color': (True, bool), 'toon_smooth_lines': (True, bool), 'filter_inputs': (True, bool),
    'crypto_once': (True, bool),
    # The preview's display filters made of a tile once its light is in (native.settled_filters).
    'settled_filters': (True, bool),
    # MoonRay's look along PATH as it starts passes over entries that are not folders (native.dso_search).
    'dso_search': (True, bool),
    # A render stopped by hand or by Smart Render finishes the tiles in hand (native.drain_tiles).
    'drain_tiles': (True, bool),
    # Geometry handed to MoonRay as binary beside the scene text (native.binary_geometry).
    'binary_geometry': (True, bool),
    # Renders below Modo's priority, with a processor thread left over (native.low_latency).
    'low_latency': (True, bool),
    # The four of tools/port_source_switches.py (native.usd_specular and the rest).
    'usd_specular': (True, bool),
    'opaque_alpha': (True, bool),
    'transmission_roughness': (True, bool),
    # N-gons ear-clipped whatever their size and winding (native.ngon_ears).
    'ngon_ears': (True, bool),
    # The MoonShine graph's Bump node bumps (native.bump_node).
    'bump_node': (True, bool),
    # Environment images and procedurals laid by every one of Modo's projections (native.environment_projections).
    'environment_projections': (True, bool),
    # The MoonShine graph's Ocean nodes make waves (native.ocean).
    'ocean': (True, bool),
    # Texture Locator projections worked out at each point MoonRay shades (native.surface_projections).
    'surface_projections': (True, bool),
    # The Backplate item: an HDRI and a backplate photo in one, the ground a shadow catcher (native.backplate).
    'backplate': (True, bool),
    # Glass in alpha: the sky seen through glass alone is see-through in the alpha (native.glass_alpha).
    'glass_alpha': (True, bool),
    # Dense glitter flakes in Vector and XPU without a stack overflow (native.flake_caches).
    'flake_caches': (True, bool),
    # Glass and mirrors limited by Mirror / Refraction bounces alone, not by Total (native.mirror_outside_total).
    'mirror_outside_total': (True, bool),
    # Thin glass lets light through to its shadows (native.thin_glass_shadows).
    'thin_glass_shadows': (True, bool),
    # Open meshes refract the same from both sides (native.open_mesh_refraction), off by default since 0.6.3.2, under a
    # name of its own since then (open_mesh_refraction, 0.6.3's, is let go: Preferences).
    'open_sheet_refraction': (False, bool),
    # A light seen by the camera alone is seen: Camera Background Color and Image (native.camera_only_lights).
    'camera_only_lights': (True, bool),
    # A light the camera sees stays where it is through a lens, and past a see-through surface (native.lens_lights).
    'lens_lights': (True, bool),
    # A cookie filter or IES profile with no blur lights as it should, not NaN (native.cookie_unblurred).
    'cookie_unblurred': (True, bool),
    # MoonRay XPU places a turning part at the camera's Rotation Motion Keys along its arc (native.rotation_keys).
    'rotation_keys': (True, bool),
    # A moving part turns about the turn's own axis, not its origin, in MoonRay and XPU2 (native.rotation_axis).
    'rotation_axis': (True, bool),
    # MoonRay's Wireframe output 0 to 1 through Dissolve in vector and XPU modes (native.wireframe_presence).
    'wireframe_presence': (True, bool),
    # An 8-bit texture turned linear by the sRGB curve in MoonRay, not a power of 2.2 (native.srgb_curve).
    'srgb_curve': (True, bool),
    # MoonRay given an ocean's shorter waves as a normal map (native.ocean_split).
    'ocean_split': (True, bool),
    # VDB fire coloured by its temperature (native.vdb_blackbody).
    'vdb_blackbody': (True, bool),
    # VDB sequences, static unticked (native.vdb_sequences).
    'vdb_sequences': (True, bool),
    # Meshes from Modo's Alembic import read from their files (native.alembic_import).
    'alembic_import': (True, bool),
    'auto_xpu': (True, bool),
    'xpu_scheduling': ('windows', str),
    'linux_xpu_previews': (native.DEFAULT_LINUX_XPU_PREVIEWS, str),
    # Realtime with MoonRay where XPU2 does not render the preview (MoonRay XPU chosen): off, on MoonRay's processor
    # path (vector), or on the graphics card (XPU). xpu_realtime is the switch it was before 0.5.3.1, read for its default.
    'xpu_realtime_mode': ('', str),
    'xpu_realtime': (False, bool),
    # A diagnostic: renders hold MoonRay's PBR validity output (native.pbr_validity).
    'pbr_validity': (False, bool),
    # XPU2: what renders on the graphics card, and where its adaptive passes are made.
    'xpu2/renderer': ('xpu2', str), 'xpu2/adaptive_chain': (True, bool), 'xpu2/devices': ('both', str), 'xpu2/rt_cap': ('30', str),
    'draft/ink': ('tan', str), 'draft/width': (640.0, float), 'render_on_open': (False, bool), 'light_intensity': (10.0, float), 'working_space': ('rec709', str), 'notices_open': (False, bool), 'deferred_meshops': (True, bool),
    'ipr/width': (640, int), 'ipr/sampling': ('adaptive', str), 'ipr/samples': (32, int), 'ipr/error': (100.0, float), 'ipr/refine': (False, bool),
    # How many samples a pixel MoonLightIPR gathers before it rests, in realtime.
    'moonlightipr/samples': (256, int),
    # How many samples a pixel a MoonLightIPR Render (realtime off) gathers before it stops.
    'moonlightipr/render_samples': (300, int),
    # A MoonLightIPR Render (realtime off) is made at the active camera's resolution, not the realtime share (on by
    # default since 2026-11-26; a user who switched it off keeps it off).
    'moonlightipr/camera_resolution': (True, bool),
    # MoonLightIPR follows a drag step by step, each step at its first sample, the picture still from the mouse pressed to
    # the release (opt-in); off, a drag is rendered once the mouse is let go.
    'moonlightipr/follow_drags': (False, bool),
    # How large a followed drag's pictures are drawn (native.ipr_drag_size): whole; at half their width and height, enlarged as they are
    # denoised; or so where a whole one takes long.
    'moonlightipr/drag_size': ('auto', str),
    # And denoised by the help of the one before each (native.ipr_temporal; the user, 2026-12-31; on by default since 2027-01-01: "let's make
    # temporal denoising default to on in the kit").
    'moonlightipr/temporal_denoiser': (True, bool),
    # Realtime (RT on) held at its first samples after each change, Alt-click on the picture to refine it (the user,
    # 2026-12-15); off, it refines by itself.
    'moonlightipr/hold_first': (False, bool),
    # XPU2 RT's engine: XPU2 Rhea (a camera move shown at once from XPU2's light kept on the surfaces, XPU2's own picture
    # fading in over it; the default, asked 2026-11-20), or XPU2's realtime frames as before.
    'xpu2/rt_engine': ('rhea', str),
    # Where XPU2 RT (Rhea) keeps what it has learned of a scene for realtime turned on again (native.xpu2_rhea_cache): in
    # memory (gone when the scene closes, or flushed by hand) or on disk (a file a scene in the Cache folder).
    'xpu2/rhea_cache': ('memory', str),
    # XPU2 RT follows a camera drag in the viewport step by step (opt-in, as MoonLightIPR's Follow drags); off, a drag of
    # the viewport's camera is rendered once the mouse is let go.
    'xpu2/follow_drags': (False, bool),
    # Rhea's look (the user, 2026-12-03). Live materials by default (the user, 2026-12-23), Hybrid from 2026-12-09 until
    # then; another style chosen before is kept (native.rhea_style_stored).
    'xpu2/rhea_style': ('live', str),
}
DRAG_SIZE_CHOICES = [('Automatic', 'auto'), ('Full size', 'full'), ('Half size, enlarged', 'half')]
RHEA_STYLE_CHOICES = [('Live materials', 'live'), ('Hybrid', 'blend'), ('Radiance projection', 'vanilla'), ('Vector gradient', 'vector')]
XPU_SCHEDULING_CHOICES = (('windows', 'Windows'), ('linux', 'Linux'))
LINUX_XPU_PREVIEWS = (('periodic', 'Scene FPS'), ('limited', 'Progressive (2 fps, default)'),
                      ('completed', 'Completed passes only'))

# Realtime with MoonRay XPU: off, on the processor (MoonRay's vector mode), or on the graphics card (XPU).
XPU_REALTIME_MODES = ('off', 'vector', 'xpu')
XPU_REALTIME_CHOICES = (('off', 'Off'), ('vector', 'On the processor (vector)'), ('xpu', 'On the graphics card (XPU)'))
XPU_REALTIME_TIP = ("RT with MoonRay and MoonRay LS where XPU2 does not render the preview (MoonRay XPU chosen). "
                    "Off: RT is MoonLightIPR's, or MoonRay's with XPU2. On the processor: MoonRay follows the scene in its vector "
                    "mode, restarting quickly at each edit and leaving the graphics card to Modo's viewport. On the graphics card: "
                    "MoonRay follows the scene in XPU, which is somewhat quicker to render but slower to restart, as each change of "
                    "geometry is built on the card again, and shares the card with Modo's viewport. Renders, Render and animations "
                    "keep the scene's Rendering Mode either way")
# Where XPU2 RT (Rhea) keeps its radiance cache (xpu2/rhea_cache).
RHEA_CACHE_CHOICES = (('In memory', 'memory'), ('On disk', 'disk'))
# The samples a pixel each realtime engine may be set to stop at.
LS_SAMPLES = (32, 64, 128)
MOONLIGHTIPR_SAMPLES = (128, 256, 512, 1024)
# How wide Draft renders while the scene is moved, for a quick picture.
DRAFT_WIDTHS = (320, 640, 1280)


class Preferences:
    @native.settings_unasked()  # its own looking after, no part of what a reading of the scene goes by
    def __init__(self):
        self.store = QtCore.QSettings('MoonRayForModo', native.settings_name())
        installation = native.installation_id()
        wrote = False
        if installation and native.settings_value('runtime_installation') != installation:
            # A newly installed kit brings its own runtime; the earlier choice is kept aside.
            self.store.setValue('previous_runtime', self.store.value('runtime', ''))
            self.store.setValue('runtime', native.default_runtime())
            self.store.setValue('runtime_installation', installation)
            wrote = True
        # Motion blur in the preview follows the camera rendered through (panel._motion_wanted) since 0.5.5: the switches
        # it had of its own (MoonLightIPR's, XPU2 realtime's) are let go.
        # And 0.6.3's open_mesh_refraction: on where it had been touched, it kept car windows mirrors after 0.6.3.2 made
        # the switch off by default (the user's machine, 2026-12-12); its successor is open_sheet_refraction.
        # And drags/moved, a drag's picture moved on with the camera, in no release (experiments/moved-picture).
        for gone in ('preview_motion', 'preview_motion_default', 'xpu2_motion', 'open_mesh_refraction', 'drags/moved'):
            if native.settings_value(gone) is not None:
                self.store.remove(gone)
                wrote = True
        # What was written here is read again at once (native.settings_value). Only then: a Preferences is made at every
        # tick of the panel, and letting go of everything each time had every setting read from the registry again.
        if wrote:
            native.settings_forget()

    def get(self, key):
        if key == 'cpu_isa':
            return native.cpu_instruction_set()
        if key == 'linux_xpu_previews':
            return native.linux_xpu_previews()
        default, kind = KEYS[key]
        # Kept for a moment (native.settings_value): read from the registry at every call, the panel's timers spent
        # seconds of a realtime camera move here. A store of another kind (a test's) is read as it is.
        try:
            real = isinstance(self.store, QtCore.QSettings)
        except TypeError:
            real = False
        value = native.settings_value(key, default) if real else self.store.value(key, default)
        try:
            if kind is bool:
                return str(value).lower() in ('true', '1')
            if kind is str:
                if key == 'ipr/sampling' and value not in ('adaptive', 'uniform'):
                    return default
                if key == 'xpu_scheduling':
                    return native.scheduling_value(value)
                if key == 'xpu2/rhea_style':
                    return native.rhea_style_stored(value)
                if key == 'xpu_realtime_mode' and value not in XPU_REALTIME_MODES:
                    # Not chosen yet: on the processor where the switch it replaces was on, else on the graphics card.
                    return 'vector' if self.get('xpu_realtime') else 'xpu'
                if key == 'preview_engine' and value == 'moonlight':
                    # The engine's name as 0.3.50.1 and 0.3.50.2 stored it.
                    return 'moonlightipr'
                return str(value) if value else (native.default_runtime() if key == 'runtime' else default)
            if key in ('moonlightipr/samples', 'ipr/samples'):
                # Fewer than can be chosen now (32 and 64 for MoonLightIPR, 1 to 16 for MoonRay LS, which could once
                # be chosen) are taken up to the fewest that can.
                levels = MOONLIGHTIPR_SAMPLES if key == 'moonlightipr/samples' else LS_SAMPLES
                return next((v for v in levels if v >= int(value)), levels[-1])
            if key == 'draft/width':
                # A width that could once be typed is taken to the nearest of those that can be chosen now.
                return float(min(DRAFT_WIDTHS, key=lambda width: abs(width - float(value))))
            if key == 'preview_fraction' and kind(value) not in [v for _, v in FRACTIONS]:
                # Not chosen yet: the width once chosen in pixels as the nearest share of a 1920-wide render (640 px, the
                # old default, a third); Fit to window where none was.
                held = self.store.value('preview_size')
                try:
                    return fraction_of_width(int(held)) if held is not None and int(held) > 0 else FIT
                except (TypeError, ValueError):
                    return FIT
            if key == 'preview_size' and kind(value) <= 0:
                # Scene resolution, as it could once be set to: a realtime preview is no longer made that large.
                return default
            return kind(value)
        except (TypeError, ValueError):
            return default

    def set(self, key, value):
        if key == 'cpu_isa':
            native.set_cpu_instruction_set(value, self.store)
            return
        self.store.setValue(key, ('true' if value else 'false') if KEYS[key][1] is bool else value)
        native.settings_forget(key)


def moonlightipr_render_samples():
    """MoonLightIPR's Render samples a pixel: the open scene's (MoonLightIPR in its render settings), 300 unless changed."""
    from . import scene_settings
    try:
        from . import properties
        return int(scene_settings.complete(properties.scene_settings())['moonlightipr']['render_samples'])
    except Exception:
        return int(scene_settings.DEFAULTS['moonlightipr']['render_samples'])


def realtime_share():
    """XPU2 RT Sample %, the open scene's (XPU2 Sampling in its render settings); None with no scene to read it from."""
    try:
        from . import properties, scene_settings
        return int(scene_settings.complete(properties.scene_settings())['xpu2_generations']['realtime'])
    except Exception:
        return None


class Dialog(QtWidgets.QDialog):
    """The few choices about previewing that do not belong to a scene, and XPU2 RT Sample %, which does, kept to hand."""
    def __init__(self, preferences, parent=None):
        super().__init__(parent)
        self.preferences = preferences
        editor_style.window(self, 'MoonRay Preview Preferences')
        self.resize(720, min(900, QtWidgets.QApplication.primaryScreen().availableGeometry().height() - 80))
        body, foot = editor_style.laid(self, (0, 0, 0, 0))
        area, held = editor_style.page()
        body.addWidget(area)
        self.widgets = {}

        forms = []

        def section(title):
            """The rows under a heading."""
            held.addWidget(editor_style.words(title, 'section'))
            forms.append(editor_style.form(held))
            return forms[-1]

        def combo(key, entries, tip=''):
            widget = editor_style.roomy(QtWidgets.QComboBox())
            for label, value in entries:
                widget.addItem(label, value)
            widget.setCurrentIndex(max(0, widget.findData(preferences.get(key))))
            widget.setToolTip(tip)
            self.widgets[key] = widget
            return widget

        def check(key, label, tip=''):
            widget = QtWidgets.QCheckBox(label)
            widget.setChecked(preferences.get(key))
            widget.setToolTip(tip)
            self.widgets[key] = widget
            return widget

        form = section('Folders')
        self.runtime = QtWidgets.QLineEdit(preferences.get('runtime'))
        self.runtime.setMinimumWidth(320)
        browse = QtWidgets.QPushButton('Browse...')
        browse.clicked.connect(self._browse)
        form.addRow('MoonRay folder', editor_style.row((self.runtime, 1), browse))
        # Where the kit and its renderers keep what they make once and use again (cache_folder).
        self.cache = QtWidgets.QLineEdit(preferences.get('cache_folder'))
        self.cache.setPlaceholderText('In your profile (%LOCALAPPDATA%\\MoonRayForModo)')
        self.cache.setToolTip("Where converted textures and environments, MoonLightIPR's images, the renderers' tessellations and other "
                              'things made once and used again are kept. Empty: in your profile. What the old folder holds is left '
                              'there; the new one fills as things are made again. Applies to renders started after saving')
        browse_cache = QtWidgets.QPushButton('Browse...')
        browse_cache.clicked.connect(self._browse_cache)
        clear_cache = QtWidgets.QPushButton('Clear Cache')
        clear_cache.setToolTip('Removes what the kit keeps in the cache folder: kept scenes and meshes, converted textures and '
                               "environments, MoonLightIPR's images, baked patterns and Rhea's radiance cache. Each is made again when next needed, so the "
                               "next render of a scene takes longer. Nothing else in the folder is touched, nor MoonLightIPR's "
                               'compiled programs.')
        clear_cache.clicked.connect(self._clear_cache)
        form.addRow('Scene cache folder', editor_style.row((self.cache, 1), browse_cache, clear_cache))
        form.addRow('', check('scene_cache', 'Scene cache',
                          "Keeps a scene's prepared meshes in the cache folder (simplified and packed for the realtime previews, "
                          'tessellated), so that a scene opened again, or the same meshes in another, is ready sooner. At most '
                          '10 GB, the least lately used let go. The status says Caching scene... while it keeps what it makes, and Loading scene '
                          'from cache... while it reads back what it kept. And while Modo opens a scene you have rendered before, what its '
                          'first preview needs is read from the disk ahead of time.'))
        # Where the pictures of renders are while Modo runs, how much room they take, and gone at a word (temporary_images).
        from . import temporary_images
        where = QtWidgets.QLineEdit(str(temporary_images.folder()))
        where.setReadOnly(True)
        where.setCursorPosition(0)
        where.setToolTip("Where the pictures of your renders are while Modo runs: the last ten of each scene in the History, with all their "
                         'buffers, at most 4 GB. They are deleted when the scene is closed, or Modo. To keep one for good, look at it and '
                         "use Save Image... in the picture's right-click menu.")
        self.images_room = QtWidgets.QLabel()
        self.images_room.setToolTip('The room they take now, with what earlier sessions left there.')
        self.erase_images = QtWidgets.QPushButton('Erase Images')
        self.erase_images.setToolTip('Deletes every render in the History, of all scenes, and the pictures and working files earlier sessions left in the '
                                     'temporary folder. The picture the preview window shows stays.')
        self.erase_images.clicked.connect(self._erase_images)
        form.addRow('Temporary images', editor_style.row((where, 1), self.images_room, self.erase_images))
        self.images_looked = QtCore.QTimer(self)
        self.images_looked.setInterval(100)
        self.images_looked.timeout.connect(self._images_seen)
        self._images('Looking...')
        form = section('Previews')
        # The same choice as Preferences > MoonRay > XPU2 > Renderer: one setting. Greyed without XPU2's renderer in the kit.
        engine = combo('xpu2/renderer', [('MoonRay XPU2', 'xpu2'), ('MoonRay XPU', 'xpu')],
                       "Which renders MoonRay's preview where it would render on the graphics card: MoonRay XPU2, or MoonRay "
                       "XPU. The same choice as Preferences > MoonRay > XPU2. Final renders are MoonRay's either way")
        engine.setEnabled((native.xpu2_runtime() / 'moonray_xpu2.exe').is_file())
        form.addRow('Rendering engine', engine)

        form.addRow('Realtime preview resolution', combo('preview_fraction', FRACTIONS,
                    "The realtime previews' size as a share of the render's resolution, tall or wide alike: MoonLightIPR, "
                    "MoonRay LS, and RT with MoonRay XPU2 or XPU. Fit to window makes them as large as the preview window "
                    "shows them (never larger than the render), again each time the window is made larger or smaller. "
                    "Render makes the picture at its full resolution."))
        # The same choice as Preferences > MoonRay > XPU (graphics card): one setting.
        form.addRow('Realtime with MoonRay XPU', combo('xpu_realtime_mode', [(label, value) for value, label in XPU_REALTIME_CHOICES],
                                                        XPU_REALTIME_TIP + '. The same choice as Preferences > MoonRay > XPU (graphics card)'))
        form.addRow('', check('persistent_preview', 'Keep MoonRay loaded between previews',
                          'Faster updates; structural edits still reload the scene'))
        form.addRow('Release idle renderer memory', combo('idle_release_minutes',
                    [('When the scene closes', 0), ('After 1 minute', 1), ('After 5 minutes', 5), ('After 15 minutes', 15), ('After 30 minutes', 30)],
                    'A stopped preview keeps its renderer loaded and idle, with no work for the graphics card, so the next one starts at once; '
                    'it frees its memory when the scene closes, or after this long idle. Cached images are kept; active renders are never interrupted.'))
        # Motion blur has no switch here: every engine, realtime too, blurs where the camera rendered through or the render
        # settings say (panel._motion_wanted).
        form.addRow('', check('memory_hud', 'Memory in the picture',
                          "What the renderer holds, the machine's free RAM and the graphics card's memory, read once a second "
                          'and shown at the bottom right of the picture, in colour when it runs short. Off, it is hidden and nothing is read'))
        form = section('XPU2 realtime')
        self.realtime_held = realtime_share()
        self.realtime_share = QtWidgets.QSpinBox()
        self.realtime_share.setRange(1, 100)
        self.realtime_share.setValue(30 if self.realtime_held is None else self.realtime_held)
        self.realtime_share.setEnabled(self.realtime_held is not None and native.xpu2())
        self.realtime_share.setToolTip('MoonRay XPU2 only. While realtime follows the scene (RT), the share of Generation Samples XPU2 takes, in '
                                       "percent: lower settles sooner and noisier. 30 unless changed. The open scene's own, saved with it, the same as in its render settings")
        form.addRow('XPU2 RT Sample %', self.realtime_share)
        rt_engine = combo('xpu2/rt_engine', [('Rhea', 'rhea'), ('XPU2', 'xpu2')],
                          'MoonRay XPU2 only. What renders realtime (RT on): XPU2 Rhea (the default), which shows a camera move '
                          'at once from the light XPU2 has already rendered on the surfaces, XPU2\'s own picture fading in over '
                          'it; or XPU2\'s realtime frames as before. Render is XPU2\'s either way')
        rt_drags = check('xpu2/follow_drags', 'XPU2 RT follows drags',
                         'MoonRay XPU2 only. Realtime (RT on) follows a drag as it happens, each step rendered as it comes: of the '
                         'camera, a light, an object, or the rotation of an environment\'s picture (its Texture Locator). A joint is '
                         'followed while you pull it with the handles in the preview; pulled in Modo\'s own view, it is shown once the '
                         'mouse is let go. Off, the picture is rendered once the mouse is let go')
        form.addRow('XPU2 RT engine', rt_engine)
        form.addRow('', rt_drags)
        # Rhea's outlines are part of the Vector gradient style alone (the user, 2026-12-03: no separate switch for them;
        # 2026-12-05: none on Radiance projection).
        rhea_style = combo('xpu2/rhea_style', RHEA_STYLE_CHOICES,
                           "MoonRay XPU2 RT (Rhea) only. How Rhea draws the scene as you move it, until XPU2's picture comes in. "
                           'Live materials: Rhea keeps the light that falls on each surface, and draws textures, metal, paint, '
                           'reflections and glass anew for each view on the graphics card; closest to the finished picture. Where the '
                           'card cannot render a scene, Hybrid is drawn. Hybrid: the picture Rhea has already seen of each surface, '
                           'and a smooth gradient where it has seen none yet; more pictures a second in heavy scenes, its reflections '
                           'as they were last seen. Radiance projection: what Rhea has seen, as it is, without the gradient. Vector '
                           'gradient: each object as a clean gradient of its own colours, with black outlines (silhouettes, edges '
                           'between objects, creases) at every distance. Shows at the next picture')
        form.addRow('Rhea style', rhea_style)
        # Rhea's radiance cache (rhea/rhea_cache.h): in memory or on disk, and its button beside it, Flush (in memory) or
        # Clear (on disk) Radiance Cache.
        rhea_cache = combo('xpu2/rhea_cache', RHEA_CACHE_CHOICES,
                           'MoonRay XPU2 RT (Rhea) only. What Rhea has learned of a scene (the light XPU2 has rendered on its surfaces) is '
                           'kept for the next time realtime is turned on for the same scene, unchanged, so that it starts from what it knew. '
                           'In memory: kept while the scene is open, dropped when it closes, or by Flush Radiance Cache. On disk: also '
                           'written as a file a scene in the cache folder (Rhea), read again when the same scene is opened later, also '
                           'after Modo is restarted; Clear Radiance Cache removes the files, as Clear Cache does. An edit to a light, a '
                           'material or a mesh starts afresh (undone, it finds what it knew)')
        self.rhea_button = QtWidgets.QPushButton()
        self.rhea_button.clicked.connect(lambda: self._rhea_cache_button(rhea_cache.currentData()))
        form.addRow('Rhea radiance cache', editor_style.row((rhea_cache, 1), self.rhea_button))

        def rhea_cache_chosen(_=None):
            on_disk = rhea_cache.currentData() == 'disk'
            self.rhea_button.setText('Clear Radiance Cache' if on_disk else 'Flush Radiance Cache')
            self.rhea_button.setToolTip(
                "Removes Rhea's radiance cache files from the cache folder (and what a running XPU2 holds): the next realtime "
                "of each scene starts with nothing learned." if on_disk else
                'Drops what Rhea has learned that a running XPU2 holds in memory: the next realtime starts with nothing learned.')
        rhea_cache.currentIndexChanged.connect(rhea_cache_chosen)
        rhea_cache_chosen()

        def engine_chosen(_=None):
            xpu2 = engine.currentData() == 'xpu2' and engine.isEnabled()
            self.realtime_share.setEnabled(self.realtime_held is not None and xpu2)
            rt_engine.setEnabled(xpu2)
            rt_drags.setEnabled(xpu2)
            rhea = xpu2 and rt_engine.currentData() == 'rhea'
            rhea_cache.setEnabled(rhea)
            self.rhea_button.setEnabled(rhea)
        engine.currentIndexChanged.connect(engine_chosen)
        rt_engine.currentIndexChanged.connect(engine_chosen)
        engine_chosen()
        form = section('MoonLightIPR quality')
        form.addRow('RT pixel samples', combo('moonlightipr/samples', [('%d per pixel' % v, v) for v in MOONLIGHTIPR_SAMPLES],
                                              'How many samples a pixel MoonLightIPR gathers in realtime (RT on) before it rests. Fewer settles sooner and is grainier.'))
        form.addRow('', check('moonlightipr/camera_resolution', "Render at the camera's resolution",
                          "Render with MoonLightIPR (RT off) makes the picture at the active camera's resolution, as MoonRay's "
                          'Render does. Realtime keeps Realtime preview resolution, as XPU2 realtime does'))
        form.addRow('', check('moonlightipr/follow_drags', 'Follow drags',
                          "Realtime (RT on) follows a drag of the camera, of items or of a material's value as it happens: the picture stops sampling "
                          'when the mouse is pressed, shows each step of the drag at one sample a pixel, and samples to the end '
                          'once the mouse is let go. A joint is followed while you pull it with the handles in the preview; pulled in '
                          "Modo's own view, it is shown once the mouse is let go. Off, the picture is rendered once the mouse is let go"))
        form.addRow('Drag pictures', combo('moonlightipr/drag_size', DRAG_SIZE_CHOICES,
                                           'How large the pictures of a followed drag are drawn. Half size draws a quarter of the pixels and has the '
                                           "graphics card's denoiser enlarge them: two to three times as many pictures a second, a little softer until the mouse "
                                           'is let go. Automatic does so where a full picture would take longer than a thirtieth of a second'))
        form.addRow('', check('moonlightipr/temporal_denoiser', 'Temporal denoiser',
                          'With Denoised Beauty, each picture of a followed drag is denoised by the help of the one before it: calmer from '
                          'picture to picture, most of all in dark places and behind glass, for a little more time a picture. It helps where the '
                          'camera or an item is moved; a light or a material that changes is denoised picture by picture, so that nothing of '
                          'how it was lingers'))
        form.addRow('', check('moonlightipr/hold_first', 'Hold at first samples',
                          'Realtime (RT on) shows each change at its first samples and holds the picture there. Alt-click '
                          'the picture to refine it to its RT pixel samples. Off, the picture refines by itself'))
        form = section('MoonRay LS quality')
        sampling = combo('ipr/sampling', [('Adaptive', 'adaptive'), ('Uniform', 'uniform')],
                         'Adaptive takes more samples where a pixel is still noisy and stops where it is clean enough, by the '
                         'Adaptive error below. Uniform gives every pixel the same samples, for an even grain.')
        form.addRow('Sampling', sampling)
        form.addRow('Most samples a pixel', combo('ipr/samples', [('%d per pixel' % v, v) for v in LS_SAMPLES],
                                                   'The most samples a pixel MoonRay LS takes, never more than the render settings of the scene give. '
                                                   "Uniform takes MoonRay's square grid of no more than this: 25 for 32, 64, 121 for 128. More is cleaner and slower."))
        self.error = QtWidgets.QDoubleSpinBox()
        self.error.setRange(.1, 1000)
        self.error.setDecimals(1)
        self.error.setSingleStep(10)
        self.error.setValue(preferences.get('ipr/error'))
        self.error.setToolTip('Adaptive sampling: higher stops sooner')
        form.addRow('Adaptive error', self.error)
        # Adaptive sampling's own: greyed under uniform sampling.
        self.error.setEnabled(sampling.currentData() == 'adaptive')
        sampling.currentIndexChanged.connect(lambda _: self.error.setEnabled(sampling.currentData() == 'adaptive'))
        # The same switch as Preferences > MoonRay > Renderer > Diagnostics: one setting.
        form = section('Diagnostics')
        form.addRow('', check('pbr_validity', 'PBR validity output (XPU / XPU2 only)',
                          'For MoonRay XPU and XPU2 only: MoonLightIPR does not draw it. While on, their renders hold MoonRay\'s PBR '
                          'validity output in place of the standard outputs, and the preview shows it: green where a material is '
                          'physically plausible, red where it is not, yellow in between. Off, the standard outputs again. The same '
                          'switch as Preferences > MoonRay > Renderer > Diagnostics'))
        editor_style.even(*forms)
        held.addStretch(1)
        editor_style.answers(self, foot)

    def _browse(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(self, 'Choose the MoonRay folder', self.runtime.text())
        if path:
            self.runtime.setText(path)

    def _clear_cache(self):
        """Clear Cache: asked first, then what the kit keeps in the folder removed (cache_folder.clear) and said."""
        from . import cache_folder
        where = cache_folder.root()
        asked = QtWidgets.QMessageBox.question(self, 'Clear Cache',
            'Remove what the kit keeps in %s?\n\nKept scenes and meshes, converted textures and environments are made again '
            'when next needed, so the next render of each scene takes longer.' % where,
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
        if asked != QtWidgets.QMessageBox.Yes:
            return
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        try:
            removed, freed, left = cache_folder.clear()
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        said = ('%d files removed, %.1f GB freed.' % (removed, freed / 1024 ** 3) if freed >= 1024 ** 3
                else '%d files removed, %.0f MB freed.' % (removed, freed / 1024 ** 2))
        if left:
            said += '\n%d files in use by a render were left; clear again once it is done.' % left
        QtWidgets.QMessageBox.information(self, 'Clear Cache', said)

    def _images(self, meanwhile, *first):
        """How much room the temporary images take, looked at on a thread (a busy disk would hold Modo), once these are done: said
        by _images_seen."""
        from . import disk_work, temporary_images
        self.images_room.setText(meanwhile)
        self.erase_images.setEnabled(False)
        found = self.images_found = []

        def look():
            try:
                for do in first:
                    do()
                found.append(temporary_images.room())
            finally:
                found.append((0, 0))
        disk_work.later(look)
        self.images_looked.start()

    def _images_seen(self):
        if self.images_found:
            from . import temporary_images
            self.images_looked.stop()
            self.images_room.setText(temporary_images.words(sum(self.images_found[0])))
            self.erase_images.setEnabled(any(self.images_found[0]))

    def _erase_images(self):
        """Erase Images: asked first, then the History's renders let go of and what earlier sessions left deleted."""
        from . import takes, takes_view, temporary_images
        count, (own, left) = len(takes.STORE.takes), self.images_found[0]
        said = ['%s in the History: %s.' % ('One render' if count == 1 else '%d renders' % count, temporary_images.words(own))] if count else []
        said += ['Left by earlier sessions: %s.' % temporary_images.words(left)] if left else []
        asked = QtWidgets.QMessageBox.question(self, 'Erase Images',
            'Erase the temporary images of your renders?\n\n%s\n\nErased renders cannot be brought back. The picture the preview window shows stays.'
            % ('\n'.join(said) or 'There are none but the picture shown.'),
            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
        if asked == QtWidgets.QMessageBox.Yes:
            self._images('Erasing...', *[functools.partial(thread.join, 60) for thread in takes_view.erase()], temporary_images.erase)

    def _rhea_cache_button(self, where):
        """Flush Radiance Cache (in memory) or Clear Radiance Cache (on disk), and said (cache_folder.rhea_flush, rhea_clear)."""
        from . import cache_folder
        if where == 'disk':
            count, size = cache_folder.rhea_files()
            asked = QtWidgets.QMessageBox.question(self, 'Clear Radiance Cache',
                "Remove Rhea's radiance cache from %s?\n\n%d files, %.0f MB. Realtime with Rhea starts with nothing learned for "
                'each scene.' % (cache_folder.rhea_folder(), count, size / 1024 ** 2),
                QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No, QtWidgets.QMessageBox.No)
            if asked != QtWidgets.QMessageBox.Yes:
                return
            removed, freed, left = cache_folder.rhea_clear()
            said = '%d files removed, %.0f MB freed.' % (removed, freed / 1024 ** 2)
            if left:
                said += '\n%d files in use were left; clear again once realtime is off.' % left
            QtWidgets.QMessageBox.information(self, 'Clear Radiance Cache', said)
            return
        said = ("Rhea's radiance cache is flushed: a running XPU2 drops what it has learned as its next frame starts."
                if cache_folder.rhea_flush('memory') else "Rhea's radiance cache could not be flushed: the cache folder cannot be written.")
        QtWidgets.QMessageBox.information(self, 'Flush Radiance Cache', said)

    def _browse_cache(self):
        path = QtWidgets.QFileDialog.getExistingDirectory(self, 'Choose the cache folder', self.cache.text())
        if path:
            self.cache.setText(path)

    def accept(self):
        self.preferences.set('runtime', self.runtime.text().strip())
        self.preferences.set('cache_folder', self.cache.text().strip())
        from .cache_folder import forget
        forget()
        self.preferences.set('ipr/error', self.error.value())
        if self.realtime_share.isEnabled() and self.realtime_share.value() != self.realtime_held:
            # Through its command, as in the render settings: undone with the scene, and the form follows.
            import lx
            lx.eval('moonray.render.xpu2_realtime %d' % self.realtime_share.value())
        for key, widget in self.widgets.items():
            self.preferences.set(key, widget.currentData() if isinstance(widget, QtWidgets.QComboBox) else widget.isChecked())
        super().accept()
