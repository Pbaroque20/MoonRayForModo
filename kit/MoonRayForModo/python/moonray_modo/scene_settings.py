# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The render settings a scene keeps on its Render item, and how each is shown in its form.

The settings are one record in the Render item's MoonRay tag. complete() fills in what a scene
has not set; FIELDS lists the ones edited in the Render item's MoonRay properties, in the order
and groups the form shows them. lxserv/moonray_render_settings.py makes a command for each and
tools/generate_render_forms.py lays them out.
"""
import copy
from . import moonlightipr_aovs, options

# Preview-only choices are kept with the window, not the scene.
DEFAULTS = {
    'samples': 4, 'environment': 0.0, 'threads': 0, 'timeout': 0, 'surface': 0, 'subdivision_level': 3,
    'light_multiplier': 1.0, 'modo_environment': True, 'environment_multiplier': 1.0,
    'region_enabled': False, 'region': [0.0, 0.0, 1.0, 1.0],
    'production': {}, 'asset_settings': {}, 'scene_variables': {},
    # A new scene outputs the object Cryptomatte, so the first render already has the mattes to look at.
    'custom_aovs': [{'name': 'crypto_object', 'kind': 'cryptomatte', 'category': 'object', 'depth': 6, 'precision': 0, 'filter': 0, 'part': '', 'expression': ''}], 'aovs': ['alpha'],
    # The AOVs MoonLightIPR's buffer list offers (moonlightipr_aovs), Alpha alone until others are ticked, as MoonRay's.
    'moonlightipr_aovs': ['alpha'],
    'recovery': {'enabled': False, 'resume': True, 'minutes': 1.0},
    # A deep EXR written beside the render: every surface and volume a pixel sees, each at its own depth.
    'deep': {'enabled': False, 'format': 0, 'curvature': 45.0, 'z': 2.0, 'volume': 10},
    # How the final EXR is compressed, by MoonRay's numbers (options.EXR_COMPRESSIONS), and the level of its DWA ones.
    'exr': {'compression': 1, 'dwa_level': 85.0, 'multipart': False, 'cryptomatte_file': False},
    # Keep Fine Detail More and Keep Metallic Flakes on (the user, 2026-12-19: "keep metallic flakes in denoiser on should be
    # default", fur detail More): flakes only act in a scene with glitter (denoising.keeps_flakes).
    'denoising': {'engine': 'off', 'preview': True, 'final': True, 'safe': False, 'smart': 'off', 'detail': 'more', 'flakes': True},
    # XPU2's sampling generations: 16 samples a pixel on average and a noise target of 10 by default; the rest are what
    # XPU2 does without them. 8 from 2026-12-11, when OpenQMC (since removed) made 8 as clean as 16 in about half the
    # time; 16 again from 2026-12-19 (the user: "make 16 pixel samples for xpu2 default again").
    'xpu2_generations': {'on': True, 'samples': 16, 'spend': 'time', 'noise': 10.0, 'seed': 4, 'most': 0, 'cpu': True, 'realtime': 30},
    # MoonLightIPR's Render (realtime off): samples a pixel it gathers before it stops.
    # MoonLightIPR's own: its Render's samples, and its firefly controls apart from MoonRay's (Noise and Filtering): its
    # Sample Clamp, the bounce it holds from (1, as MoonRay: what the camera sees directly, a sun in a mirror too, is
    # left alone; 0 clamps through clear glass too, where its fireflies are) and its Roughness Clamp. A scene that has
    # not set its Sample Clamp or Roughness Clamp takes MoonRay's (complete).
    # Its Texture Manager's (moonlightipr_textures): each texture's size in realtime by its file, and the default for the rest.
    'moonlightipr': {'render_samples': 300, 'sample_clamp': 10.0, 'clamp_depth': 1, 'roughness_clamp': 0.0,
                     'texture_sizes': {}, 'texture_default': 1024},
    'execution_mode': 'auto', 'preview_buffer': 'beauty',
    # The camera MoonRay tessellates adaptive geometry for, by its item's identity; '' for the render camera.
    'dicing_camera': '',
    # The compositor's graph over a finished render's buffers (compositor.py); none until one is made.
    'compositor': {},
    # Cameras keyed to ranges of frames, each rendered through over its range (camera_sequence.py).
    'camera_sequence': {'enabled': True, 'keys': []},
    # What the Render Animation window last rendered with, for it to open with (sequence_plan.window_values).
    'animation_output': {},
}


# complete()'s answers, by what they are made from: the scene's stored settings, the working space the preferences name
# and the display settings last chosen. The panel asked at every tick of a realtime move, 33 times a camera move in a
# tester's jellies, each a fresh copy of every default and the preferences read (2026-12-08). The newest few are kept.
_COMPLETE = {}


def _clone(value):
    """A copy of settings (dicts, lists and plain values), nothing shared: several times quicker than copy.deepcopy,
    which went through every value generically (about a millisecond a copy, ten copies a drag's step)."""
    if isinstance(value, dict):
        return {key: _clone(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_clone(item) for item in value]
    if isinstance(value, (str, int, float, bool, type(None), tuple)):
        return value if not isinstance(value, tuple) else tuple(_clone(item) for item in value)
    return copy.deepcopy(value)


def complete(stored, copied=True):
    """Every setting, with the default for each one the scene has not set. copied=False: the answer kept, for those who
    only read it (a copy of every setting was about a millisecond, ten times a drag's step)."""
    import json
    try:
        from .preferences import Preferences
        chosen = Preferences().get('working_space')
    except Exception:
        chosen = None
    try:
        from . import display_memory
        last = display_memory.remembered()
        key = (json.dumps(stored, sort_keys=True, default=str), chosen, json.dumps(last, sort_keys=True, default=str))
    except (TypeError, ValueError):
        return _complete(stored)
    held = _COMPLETE.get(key)
    if held is None:
        held = _complete(stored)
        if len(_COMPLETE) >= 8:
            _COMPLETE.clear()
        _COMPLETE[key] = held
    # A copy: those who ask may change what they are given.
    return _clone(held) if copied else held


def _complete(stored):
    from .display import DEFAULTS as display_defaults
    from .background import DEFAULTS as background_defaults
    result = copy.deepcopy(DEFAULTS)
    for key in DEFAULTS:
        if key in stored:
            held = copy.deepcopy(stored[key])
            if isinstance(DEFAULTS[key], dict) and key in ('recovery', 'denoising', 'deep', 'exr', 'xpu2_generations', 'moonlightipr'):
                result[key].update(held if isinstance(held, dict) else {})
            else:
                result[key] = held
    if 'working_space' not in (result.get('asset_settings') or {}):
        # A scene that has not chosen its render working space renders in the one the MoonRay preferences name.
        try:
            from .preferences import Preferences
            chosen = Preferences().get('working_space')
        except Exception:
            chosen = 'rec709'
        if chosen in ('rec709', 'acescg'):
            result['asset_settings'] = dict(result.get('asset_settings') or {}, working_space=chosen)
    render = dict(stored.get('render') or {})
    if render and 'sampling_mode' not in render:
        render['sampling_mode'] = 0
    try:
        result['render'] = options.render_values(render)
    except ValueError:
        result['render'] = options.render_values({})
    # MoonLightIPR's clamps, where the scene has not set them: MoonRay's, as both engines shared them before, so that a
    # scene keeps its look.
    own = stored.get('moonlightipr') if isinstance(stored.get('moonlightipr'), dict) else {}
    if 'sample_clamp' not in own:
        result['moonlightipr']['sample_clamp'] = float(result['render']['sample_clamping_value'])
    if 'roughness_clamp' not in own:
        result['moonlightipr']['roughness_clamp'] = float(result['render']['roughness_clamping_factor'])
    result['background'] = dict(background_defaults, **(stored.get('background') or {}))
    # What the scene has not chosen for itself is as last chosen through MoonRay on this machine.
    from . import display_memory
    last = display_memory.remembered()
    result['display'] = {key: (stored.get('display') or {}).get(key, last.get(key, value))
                         for key, value in display_defaults.items() if key != 'working_space'}
    return result


def field(key, path, kind, label, tip='', low=None, high=None, choices=None, scale=1.0, member=None):
    return {'key': key, 'path': path, 'kind': kind, 'label': label, 'tip': tip, 'low': low, 'high': high,
            'choices': choices, 'scale': scale, 'member': member}


def render_field(key, label, tip=''):
    default, low, high, _ = options.RENDER[key]
    if key in options.BOOLS:
        return field(key, ('render', key), 'bool', label, tip)
    if key in options.ENUMS:
        return field(key, ('render', key), 'choice', label, tip, choices=options.ENUMS[key])
    return field(key, ('render', key), 'float' if isinstance(default, float) else 'int', label, tip, low, high)


DENOISERS = [('Off', 'off'), ('NVIDIA OptiX (GPU)', 'optix'), ('Intel Open Image Denoise (CPU)', 'oidn_cpu')]
DETAILS = [('Off', 'off'), ('Some', 'some'), ('More', 'more')]
SMART = [('Off', 'off'), ('Draft: stop soonest', 'draft'), ('Medium', 'medium'), ('Fine: stop latest', 'fine')]
BACKGROUNDS = [('Scene environment', 'environment'), ('Black', 'black'), ('Solid color', 'color'), ('Image', 'image')]
SURFACES = [('As modeled', 0), ('Smooth subdivision', 1), ('Modo evaluated geometry', 2)]
VIEWS = [('Modo color management', 'modo'), ('ACES 1.3 (sRGB display)', 'aces'), ('ACES 2.0 (sRGB display)', 'aces2'), ('sRGB', 'srgb'), ('Highlight compression + sRGB', 'reinhard'), ('Raw linear', 'raw'), ('OCIO display / view', 'ocio')]
LUT_SPACES = [('After display transform', 'display'), ('Scene-linear, before view', 'linear')]
DEEP_FORMATS = [('OpenEXR 2', 0), ('OpenDCX 2', 1)]
# Where a Cryptomatte tick of XPU and XPU2 Outputs (AOVs) is kept: among the scene's outputs, a member by its category.
CRYPTOMATTE_PATH = ('custom_aovs',)
MODES = [('Auto (XPU, Vector, Scalar)', 'auto'), ('XPU (NVIDIA GPU + CPU)', 'xpu'), ('Vector (CPU / AVX)', 'vectorized'), ('Scalar (CPU)', 'scalar')]

# Groups whose sheet in the Render item's form has a name of its own (tools/generate_render_forms.py); the others are
# numbered in order, these left out of the count.
SHEET_KEYS = {'XPU2 Sampling': 'MoonRayRenderXPU2', 'MoonLightIPR': 'MoonRayRenderMoonLightIPR',
              'MoonLightIPR Outputs (AOVs)': 'MoonRayRenderMoonLightIPRAOVs'}
# Settings kept as commands but shown elsewhere, not in the Render item's form: PBR Validity is a diagnostic in the
# MoonRay preferences (moonray.pref.pbrValidity).
NOT_IN_FORM = {'aov_pbr_validity'}
# The button at the top of the form (moonray.render.reset): its label, and its tooltip.
RESET = ('Reset Render Settings', 'Every setting on this tab back to its default, as in a new scene, with any keys and channel links on them removed: those that '
         'light the scene too, such as Use Modo Environments, which is on in a new scene. The Render '
         'Camera stays, and so does what has a window of its own: light links, light path expressions, texture sizes. Undo brings the old settings back. Greyed '
         'while there is nothing to reset')
# The settings of the form that make the whole picture lighter or darker: what a reset did to them is said in the preview (reset_light).
LIGHT = ('light_multiplier', 'modo_environment', 'environment_multiplier', 'environment', 'exposure')
# What a reset leaves of a group: what is chosen in the Texture Manager.
RESET_KEEPS = {'moonlightipr': ('texture_sizes', 'texture_default')}

# (group, starts collapsed, fields). A field of kind 'button' runs a command instead, and one of
# kind 'command' shows a command of its own, named in its tip's place.
GROUPS = [
    ('Camera', False, [
        field('camera', None, 'command', 'Render Camera', 'Render through the Modo render camera or one of the MoonRay cameras in the scene, such as a fisheye'),
    ]),
    ('XPU Sampling', True, [
        render_field('sampling_mode', 'Sampling', 'Adaptive stops sampling a pixel once it is clean enough'),
        field('samples', ('samples',), 'int', 'Pixel Samples', 'Uniform sampling: 4 means 4 x 4 = 16 samples per pixel', 1, 64),
        render_field('min_adaptive_samples', 'Minimum Samples', 'Adaptive sampling: fewest samples per pixel'),
        render_field('max_adaptive_samples', 'Maximum Samples', 'Adaptive sampling: most samples per pixel'),
        render_field('target_adaptive_error', 'Target Error', 'Adaptive sampling: lower is cleaner and slower'),
        render_field('light_sampling_mode', 'Light Sampling', 'Uniform samples every light at every point. With many lights, Adaptive with Light Quality 0 is much faster (about three times on a scene of 59 lights), with somewhat different noise'),
        render_field('light_sampling_quality', 'Light Quality', 'Adaptive light sampling: how many lights each point samples. 0 picks a few lights by importance, the fastest with many lights; higher values sample more of them and can be slower than Uniform'),
        render_field('light_samples', 'Light Samples', '2 means 2 x 2 samples per light'),
        render_field('bsdf_samples', 'Material Samples', '2 means 2 x 2 samples per material'),
        render_field('bssrdf_samples', 'Subsurface Samples', '2 means 2 x 2 subsurface samples. MoonRay XPU2 takes at most 4 x 4'),
    ]),
    ('XPU2 Sampling', False, [
        field('xpu2_samples', ('xpu2_generations', 'samples'), 'int', 'Generation Samples', "What the render is worth, in samples a pixel on average: the generations share them out where the picture is still noisy. 0: Pixel Samples squared. XPU2 previews always sample this way: MoonRay's Sampling Mode and adaptive settings are for MoonRay renders", 0, 4096),
        field('xpu2_seed', ('xpu2_generations', 'seed'), 'int', 'First Look', 'Samples every pixel gets first, before the generations choose where the rest go. 0: an eighth of Generation Samples, 16 at least', 0, 16384),
        field('xpu2_spend', ('xpu2_generations', 'spend'), 'choice', 'Halting Rule', 'Time = Gen. Samples: the render stops after about the time a plain render of Generation Samples would take, that time spent where the noise is. Exact = Gen. Samples: the render stops once it has taken Generation Samples a pixel on average, however long that takes. For the same number in every pixel, set First Look to it too', choices=[('Time = Gen. Samples', 'time'), ('Exact = Gen. Samples', 'samples')]),
        field('xpu2_noise', ('xpu2_generations', 'noise'), 'float', 'Halt at Noise', "A part of the picture stops early once it is this clean, in Target Error's units (lower is cleaner, and slower). 0: none, every pixel gets its share. MoonRay's Target Error is for MoonRay renders", 0.0, 1000.0),
        field('xpu2_cpu', ('xpu2_generations', 'cpu'), 'bool', 'CPU Workers', "The processor's workers take part in the generations beside the graphics card. Off: the graphics card takes every sample. Which devices XPU2 uses at all: Preferences > MoonRay > XPU2 > Device Management"),
        field('xpu2_realtime', ('xpu2_generations', 'realtime'), 'int', 'RT Sample %', 'While realtime follows the scene (RT), the share of Generation Samples XPU2 takes, in percent: lower settles sooner and noisier. 30 unless changed, and a change is saved with the scene. Previews started with Render and final renders take them all', 1, 100),
    ]),
    ('MoonLightIPR', False, [
        field('moonlightipr_render_samples', ('moonlightipr', 'render_samples'), 'int', 'Render Samples', 'Render with MoonLightIPR (realtime off) gathers this many samples a pixel, as fast as the graphics card can, and stops; Render Animation too, each frame. The label under the picture says how many it has so far. 300 unless changed, and a change is saved with the scene', 1, 100000),
        # MoonLightIPR's own firefly controls, apart from MoonRay's under Noise and Filtering.
        field('moonlightipr_sample_clamp', ('moonlightipr', 'sample_clamp'), 'float', 'Sample Clamp', "MoonLightIPR's own: limits how bright one sample (a whole path) may be, which removes fireflies; 0 is no limit. Until it is set it follows MoonRay's, held over a whole path as MoonRay holds each of the Material Samples squared it splits a path into (10 x 2 x 2 = 40 unless changed); set, it is MoonLightIPR's own, saved with the scene. MoonRay's own is under Noise and Filtering", 0.0, 1000000.0),
        field('moonlightipr_clamp_depth', ('moonlightipr', 'clamp_depth'), 'int', 'Clamp From Bounce', "MoonLightIPR's own: the Sample Clamp applies from this bounce on. 1, the default, as MoonRay, leaves what the camera sees directly or through glass alone, a sun in a mirror too; 0 clamps from what the camera sees, which takes away the fireflies seen through clear glass (refraction through smooth glass is not a bounce) but dims glints. MoonRay's own is under Noise and Filtering. Saved with the scene", 0, 100),
        field('moonlightipr_roughness_clamp', ('moonlightipr', 'roughness_clamp'), 'float', 'Roughness Clamp', "MoonLightIPR's own: roughens shiny surfaces seen after a bounce, which removes fireflies from indirect caustics; 0 is off, 1 the most. As in MoonRay, it roughens hair and the materials MoonRay renders as DwaBase, not plain materials. Until it is set it is MoonRay's (0 unless changed); set, it is MoonLightIPR's own, saved with the scene. MoonRay's own is under Noise and Filtering", 0.0, 1.0),
        field('moonlightipr_textures', None, 'button', 'Texture Manager...', "How large each image is in MoonLightIPR's realtime preview: 1024 pixels on its longer side unless chosen otherwise, Fit to preview, 2048, 4096 or its full size, each texture or many at once. Render and Render Animation always use full size. Saved with the scene"),
    ]),
    ('Bounces', False, [
        render_field('max_depth', 'Total'),
        render_field('max_diffuse_depth', 'Diffuse'),
        render_field('max_glossy_depth', 'Glossy'),
        render_field('max_mirror_depth', 'Mirror / Refraction', 'Raise for stacked glass surfaces'),
        render_field('shadow_terminator_fix', 'Shadow Terminator', 'Softens the faceted shadow edge on coarse meshes'),
        render_field('max_volume_depth', 'Volume', 'How many times light bounces inside fog, smoke and clouds. 1 is quick; more brightens thick clouds'),
        render_field('max_hair_depth', 'Hair', 'Bounces from hair to hair. More brightens light hair'),
        render_field('disable_optimized_hair_sampling', 'Sample Hair Lobes Separately', 'Each part of a hair material (its highlights, its colour and what passes through) is sampled on its own, so that light path expressions can pick them out one by one. Slower'),
        render_field('max_presence_depth', 'Presence', 'How many see-through surfaces a ray passes; at 0 they are all solid'),
        render_field('max_subsurface_per_path', 'Subsurface', 'How many times one path may go beneath a surface'),
    ]),
    ('Volumes', True, [
        render_field('volume_quality', 'Quality', 'How finely fog and clouds are stepped through; higher is cleaner and slower'),
        render_field('volume_shadow_quality', 'Shadow Quality', 'The same, for the shadows volumes cast'),
        render_field('volume_illumination_samples', 'Light Samples', 'Samples of light taken along each ray through a volume; 0 turns volume lighting off'),
        render_field('volume_indirect_samples', 'Indirect Samples', 'Samples of bounced light inside volumes'),
        render_field('volume_opacity_threshold', 'Opacity Threshold', 'A ray stops once a volume has hidden this much of what is behind it'),
        render_field('volume_overlap_mode', 'Overlapping Volumes', 'What is rendered where volumes overlap'),
        render_field('volume_attenuation_factor', 'Attenuation Factor', 'With Volume bounces above 1: how much less each further bounce of light is stopped by the volume. Lower looks more see-through'),
        render_field('volume_contribution_factor', 'Contribution Factor', 'With Volume bounces above 1: how much less each further bounce of light adds. Lower looks darker'),
        render_field('volume_phase_attenuation_factor', 'Phase Attenuation Factor', 'With Volume bounces above 1: how much more evenly each further bounce of light is thrown, whatever way the volume throws it at first'),
    ]),
    ('Noise and Filtering', True, [
        render_field('sample_clamping_value', 'Sample Clamp', "Limits how bright one sample may be, which removes fireflies; 0 is no limit. MoonRay's and XPU2's; MoonLightIPR has its own in its group"),
        render_field('sample_clamping_depth', 'Clamp From Bounce', "The clamp applies from this bounce on; 1 leaves what the camera sees directly alone. MoonRay's and XPU2's; MoonLightIPR has its own in its group"),
        render_field('roughness_clamping_factor', 'Roughness Clamp', "Roughens materials after a bounce to remove fireflies; 0 is off. MoonRay's and XPU2's; MoonLightIPR has its own in its group"),
        render_field('russian_roulette_threshold', 'Russian Roulette', 'Paths dimmer than this may be ended early. Lower is cleaner and slower'),
        render_field('pixel_filter', 'Pixel Filter'),
        render_field('pixel_filter_width', 'Pixel Filter Width', 'In pixels'),
        render_field('texture_blur', 'Texture Blur', 'Softens every texture lookup'),
        render_field('transparency_threshold', 'Transparency Threshold', 'A ray stops once surfaces have hidden this much of what is behind them'),
        render_field('presence_threshold', 'Presence Threshold', 'A ray through see-through surfaces stops once they have hidden this much'),
        render_field('enable_presence_shadows', 'Presence Shadows', 'See-through surfaces cast lighter shadows. Slower. Greyed with Automatic Presence Shadows on (Preferences > MoonRay > Renderer)'),
        render_field('presence_quality', 'Presence Quality', 'How finely light through layered see-through surfaces is followed: 1 follows every layer (cleanest), lower lets chance decide past a point (faster, noisier)'),
        render_field('cryptomatte_multi_presence', 'Cryptomatte Multi-Presence', 'With a Cryptomatte output: each see-through surface a ray passes is a matte sample of its own, so objects behind see-through ones keep their mattes'),
        render_field('lock_frame_noise', 'Same Noise Every Frame', 'The noise pattern does not change from frame to frame'),
    ]),
    # MoonRay's switches over the whole render, as it has them.
    ('Global Switches', True, [
        render_field('enable_displacement', 'Displacement', 'Off renders every displaced surface flat, as it is before its displacement'),
        render_field('displacement_tessellation', 'Displacement Tessellation', "How displaced meshes and subdivision surfaces are cut into triangles. Follow Modo: displaced meshes come from Modo as Modo dices and displaces them (its Displacement Rate on the Render item), so they look exactly as in Modo, every displacement layer included; subdivision surfaces are cut by MoonRay to that rate. Uniform and Fixed dicing camera: MoonRay dices and displaces the meshes itself, from the plain mesh and its displacement layers: quicker to hand over and lighter on memory for heavy displacement, though a displacement layer the kit cannot carry is left out. Uniform: by each mesh's resolution (a subdivision surface's level), the same whatever the camera. Fixed dicing camera: finely where large on screen, worked out from the Dicing Camera (or the render camera) held at the Dicing Frame, so the triangles stay put while the camera moves (no shimmer in an animation). An object's own Subdivision Screen Error wins; instances stay uniform"),
        render_field('displacement_adaptive_error', 'Adaptive Error Override', "Pixels of screen error in place of Modo's Displacement Rate (lower is finer). 0: Modo's"),
        render_field('dicing_frame', 'Dicing Frame', "The frame the fixed dicing camera is held at. -1: the scene's first frame"),
        render_field('enable_subsurface_scattering', 'Subsurface Scattering', 'Off renders subsurface materials with plain diffuse light, which is quicker'),
        render_field('enable_shadowing', 'Shadows', 'Off casts no shadows anywhere: lights reach everything they face'),
        render_field('double_sided_always', 'Double Sided Always', "On: every face is seen from both sides, whatever its material's Double Sided says. Off: as in Modo's own render, a face turned away from the camera is drawn only where its material is Double Sided (its shadow is cast either way)"),
        render_field('overlapping_dielectrics', 'Overlapping Dielectrics', "Glass, water and other see-through materials that overlap, such as a drink in a glass, are rendered by each object's Dielectric Priority, set on the object's MoonRay tab: where two overlap, the higher priority (the lower number, 1 the highest) is what is there, and the other is left out inside it. Off: priorities are ignored, and overlaps render as they are modelled"),
        render_field('lights_visible_in_camera', 'Lights Seen by the Camera', 'On shows lights to the camera as glowing shapes. Each MoonRay light can say otherwise for itself'),
        render_field('enable_max_geometry_resolution', 'Limit Geometry Resolution', 'Caps how finely subdivision surfaces and displacement are tessellated'),
        render_field('max_geometry_resolution', 'Geometry Resolution Limit', 'The cap, as a tessellation resolution'),
        field('dicing_camera', None, 'command', 'Dicing Camera', 'The camera adaptive tessellation is worked out for: the render camera, or another, for a render whose camera moves or is very close'),
    ]),
    ('Denoising', False, [
        field('denoiser', ('denoising', 'engine'), 'choice', 'Denoiser', '', choices=DENOISERS),
        field('denoise_final', ('denoising', 'final'), 'bool', 'Save Denoised EXR', 'Written beside the original EXR, which is kept'),
        field('denoise_detail', ('denoising', 'detail'), 'choice', 'Keep Fine Detail', 'Fur, hair and curves are denoised with the rest, and where the render has them a share of their rendered detail goes back over them, so that their strands stay as sharp as they render: Some a quarter, More half, with more of their grain; Off is the denoiser alone', choices=DETAILS),
        field('denoise_flakes', ('denoising', 'flakes'), 'bool', 'Keep Metallic Flakes', 'Metallic paint whose flakes are a pixel or smaller can come out of the denoiser smooth, like plastic. On, the light of the flakes is set aside while the picture is denoised and put back after, half of it as rendered, so the paint keeps its sparkle. For materials with Glitter; denoising takes a little longer. Flakes several pixels wide the denoiser keeps by itself: leave this off for those'),
        field('smart_render', ('denoising', 'smart'), 'choice', 'Smart Render', 'A MoonRay render in the preview window is stopped once its picture is clean enough for the denoiser, and denoised: no need to wait for every sample. Draft stops soonest and leaves the denoiser the most to do; Fine stops latest. With no denoiser chosen, OptiX is used, or Open Image Denoise where OptiX will not run. A picture full of fine texture may never read as clean, and renders to its end. Greyed while Safe Denoising is on: switch that off first', choices=SMART),
        field('denoise_safe', ('denoising', 'safe'), 'bool', 'Safe Denoising', 'Keep every buffer of a render stopped by hand, and let Continue take it up again: the picture so far is saved as it renders, every few seconds where that is quick and less often for a large picture with many buffers. Under XPU2 it saves between its sampling generations and, on Stop, where it stands, with or without the Denoiser. With this off, Stop still keeps the beauty and denoises it. Greyed while Smart Render is Draft, Medium or Fine: set that to Off first'),
    ]),
    ('Lighting', True, [
        field('light_multiplier', ('light_multiplier',), 'float', 'Light Multiplier', 'Scales every Modo light', 0.0, 10000.0),
        field('modo_environment', ('modo_environment',), 'bool', 'Use Modo Environments'),
        field('environment_multiplier', ('environment_multiplier',), 'float', 'Environment Multiplier', '', 0.0, 10000.0),
        field('environment', ('environment',), 'float', 'Uniform Fill Light', 'Extra even light from all directions; 0 is none', 0.0, 100.0),
        field('objects', None, 'button', 'Light Links, Emitters and Volumes...', 'Per-object and per-light scene controls'),
    ]),
    ('Camera Background', True, [
        field('background_mode', ('background', 'mode'), 'choice', 'Background', 'What the camera sees behind the scene', choices=BACKGROUNDS),
        field('background_color', ('background', 'color'), 'hex', 'Color'),
        field('background_image', ('background', 'image'), 'file', 'Image', 'A lat-long image'),
        field('background_intensity', ('background', 'intensity'), 'float', 'Brightness', '', 0.0, 10000.0),
        field('background_rotation', ('background', 'rotation'), 'float', 'Rotation', 'Degrees', -360.0, 360.0),
    ]),
    ('Geometry', True, [
        field('surface', ('surface',), 'choice', 'Surfaces', 'Evaluated geometry uses Modo tessellation and displacement', choices=SURFACES),
        field('subdivision_level', ('subdivision_level',), 'int', 'Subdivision Level', 'For meshes without their own MoonRay settings', 1, 5),
    ]),
    ('Render Region', True, [
        field('region_enabled', ('region_enabled',), 'bool', 'Render Region'),
        field('region_left', ('region', 0), 'float', 'Left', 'Percent of the frame', 0.0, 100.0, scale=100.0),
        field('region_top', ('region', 1), 'float', 'Top', 'Percent of the frame', 0.0, 100.0, scale=100.0),
        field('region_right', ('region', 2), 'float', 'Right', 'Percent of the frame', 0.0, 100.0, scale=100.0),
        field('region_bottom', ('region', 3), 'float', 'Bottom', 'Percent of the frame', 0.0, 100.0, scale=100.0),
    ]),
    # MoonRay XPU and XPU2 share their outputs: a tick turns a buffer on, rendered, listed among the preview window's
    # buffers and written to the EXR; Alpha alone is on in a new scene.
    ('XPU and XPU2 Outputs (AOVs)', True,
     # The tip names a channel as an artist would (alpha, depth), not by its EXR name (A, depth.Z).
     [field('aov_' + key, ('aovs',), 'member', label, 'On: MoonRay XPU and XPU2 render it, the preview window lists it among its buffers, and the EXR has its ' + {'A': 'alpha', 'depth.Z': 'depth'}.get(channel, channel) + ' channel' + (', as does a PNG, TIFF or Targa saved from the render. On in a new scene' if key == 'alpha' else ''), member=key)
      for key, (label, _, channel) in options.AOVS.items()] +
     # The Cryptomatte of each category, beside the beauty: one of the scene's outputs (custom_aovs, CRYPTOMATTE_PATH),
     # the same one the Light Path Expressions window lists, which MoonRay's Vector mode writes too.
     [field('aov_crypto_' + category, CRYPTOMATTE_PATH, 'member', label, 'On: MoonRay XPU and XPU2 (and Vector) write the ' + what + ' Cryptomatte beside the beauty: its mattes in the EXR, as Nuke, Fusion and After Effects pick them, and the preview window lists it among its buffers' + (' (on in a new scene)' if category == 'object' else ''), member=category)
      for category, label, what in (('object', 'Cryptomatte: Objects', 'object'), ('material', 'Cryptomatte: Materials', 'material'))]),
    ('MoonLightIPR Outputs (AOVs)', True,
     [field('moonlightipr_aov_' + key, ('moonlightipr_aovs',), 'member', label, tip, member=key)
      for label, key, tip in moonlightipr_aovs.LISTED]),
    ('Display', True, [
        field('view', ('display', 'view'), 'choice', 'View Transform', 'How the preview is shown; EXRs stay linear. Modo color management follows the OCIO configuration and color spaces in Modo\'s system preferences; what is chosen here is remembered for new scenes; OCIO display / view uses the configuration, source, display and view named below', choices=VIEWS),
        field('exposure', ('display', 'exposure'), 'float', 'Exposure', 'Stops', -20.0, 20.0),
        field('lut', ('display', 'lut'), 'file', 'LUT File'),
        field('lut_space', ('display', 'lut_space'), 'choice', 'LUT Applies', '', choices=LUT_SPACES),
        field('ocio_config', ('display', 'config'), 'file', 'OCIO Config'),
        field('ocio_source', ('display', 'source'), 'text', 'OCIO Source'),
        field('ocio_display', ('display', 'display'), 'text', 'OCIO Display'),
        field('ocio_view', ('display', 'ocio_view'), 'text', 'OCIO View'),
        field('colors', None, 'button', 'Input Color Spaces and Texture Cache...'),
    ]),
    ('Output Renders', True, [
        field('exr_compression', ('exr', 'compression'), 'choice', 'EXR Compression', 'How Render EXR and animations compress their EXRs. The lossy ones make smaller files; they are not used with checkpoints or Safe Denoising, which take a render up again from what it saved', choices=options.EXR_COMPRESSIONS),
        field('exr_dwa_level', ('exr', 'dwa_level'), 'float', 'DWA Compression Level', 'For DWAA and DWAB: higher is smaller and loses more', 0.0, 1000.0),
        field('exr_multipart', ('exr', 'multipart'), 'bool', 'Multi-Part EXR', 'Each output in a part of its own in the EXR, which a compositor can read one at a time, not all together. The beauty, its alpha and any Cryptomatte stay in the first part'),
        field('exr_cryptomatte_file', ('exr', 'cryptomatte_file'), 'bool', 'Cryptomatte in Its Own File', 'The Cryptomatte written to an EXR of its own beside the picture (shot.cryptomatte.0030.exr), not into the picture: image editors such as Photoshop then open the picture without offering a layer for every matte, and Nuke and Fusion read the Cryptomatte file as they read it in the picture. With a lossy EXR compression (PXR24, B44, DWAA, DWAB) the Cryptomatte always goes to its own file, saved losslessly: its IDs are exact numbers that a lossy compression changes, every change one more matte. Not with checkpoints or Safe Denoising, which keep it in the picture'),
        field('deep', ('deep', 'enabled'), 'bool', 'Save a Deep EXR', 'Written beside the render as name.deep.exr: every surface and volume a pixel sees, each at its own depth, for deep compositing'),
        field('deep_format', ('deep', 'format'), 'choice', 'Deep Format', 'OpenEXR 2 opens everywhere. OpenDCX adds per-sample coverage masks, for compositors that read them', choices=DEEP_FORMATS),
        field('deep_curvature', ('deep', 'curvature'), 'float', 'Deep Curvature Tolerance', 'Degrees a surface may curve within a pixel before it is split into more deep samples', 0.0, 180.0),
        field('deep_z', ('deep', 'z'), 'float', 'Deep Depth Tolerance', 'How far a surface may run in depth within a pixel before it is split', 0.0, 1000000.0),
        field('deep_volume', ('deep', 'volume'), 'int', 'Deep Volume Detail', 'Lower makes smaller files for volumes', 1, 1000),
        field('checkpoint', ('recovery', 'enabled'), 'bool', 'Save Checkpoints'),
        field('checkpoint_resume', ('recovery', 'resume'), 'bool', 'Resume Matching Checkpoint'),
        field('checkpoint_minutes', ('recovery', 'minutes'), 'float', 'Checkpoint Interval', 'Minutes', 0.1, 1440.0),
    ]),
    ('System', True, [
        field('execution_mode', ('execution_mode',), 'choice', 'Rendering Mode', '', choices=MODES),
        field('threads', ('threads',), 'int', 'CPU Threads', '0 uses every thread', 0, 4096),
        field('timeout', ('timeout',), 'int', 'Time Limit', 'Minutes; 0 is no limit', 0, 10080),
        render_field('bucket_size', 'Bucket Size'),
        render_field('batch_tile_order', 'Bucket Order',
                     'Auto uses Morton for Linux XPU scheduling and Spiral square for Windows XPU and CPU. Choose an order to keep it when switching schedules.'),
        render_field('important_first', 'Important Parts First', 'A MoonRay render in the preview window looks over the whole picture in its first passes, then renders the buckets with the most in them (edges, detail, noise) before the plain ones, in the Bucket Order chosen. Greyed under Linux XPU scheduling (Preferences) in XPU or Auto mode, which renders in the tile order MoonRay itself uses'),
    ]),
    # Outputs that are written as expressions rather than ticked: a part of the light picked out by the path it took,
    # a value a material holds, an ID matte.
    ('Advanced', True, [
        field('outputs', None, 'button', 'Light Path Expressions...', 'Named outputs of the render: light path expressions, material AOVs and ID mattes'),
    ]),
]

# Each setting once, as its command is made (lxserv/moonray_render_settings.py), however many groups show it.
FIELDS = []
for _, _, _entries in GROUPS:
    FIELDS.extend(entry for entry in _entries if all(entry['key'] != held['key'] for held in FIELDS))
del _entries

# The groups of settings that no reading of the scene asks for (host.snapshot): how what was read is rendered and written out. They go
# into the scene once it is read (scene_setup.configure), so that another sample count leaves the reading there is as it is.
RENDER_GROUPS = ('XPU Sampling', 'XPU2 Sampling', 'MoonLightIPR', 'Bounces', 'Volumes', 'Noise and Filtering', 'Denoising', 'Render Region',
                 'Output Renders', 'System')
_OF_THE_RENDER = {tuple(part for part in entry['path'] if isinstance(part, str)) for group, _, entries in GROUPS if group in RENDER_GROUPS
                  for entry in entries if entry['path']}


def read_by(values):
    """Settings without those of the render alone (RENDER_GROUPS): what a reading of the scene may ask for."""
    result = {}
    for key, value in values.items():
        if (key,) in _OF_THE_RENDER:
            continue
        if isinstance(value, dict) and any(len(path) > 1 and path[0] == key for path in _OF_THE_RENDER):
            value = {name: held for name, held in value.items() if (key, name) not in _OF_THE_RENDER}
            if not value:
                continue
        result[key] = value
    return result


def render_alone(now, then):
    """Whether settings differ from those before in nothing but what is the render's alone."""
    return isinstance(now, dict) and isinstance(then, dict) and read_by(now) == read_by(then)


def hex_to_rgb(text):
    text = str(text).strip().lstrip('#')
    try:
        return [int(text[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    except (ValueError, IndexError):
        return [0.0, 0.0, 0.0]


def rgb_to_hex(rgb):
    return '#' + ''.join('%02x' % max(0, min(255, int(round(float(v) * 255)))) for v in rgb)


def get(values, entry):
    """A field's value out of complete() settings, as its control shows it."""
    held = values
    for step in entry['path']:
        held = held[step]
    kind = entry['kind']
    if kind == 'member' and entry['path'] == CRYPTOMATTE_PATH:
        from .outputs import has_cryptomatte
        return has_cryptomatte(held, entry['member'])
    if kind == 'member':
        return entry['member'] in held
    if kind == 'choice':
        known = [value for _, value in entry['choices']]
        return known.index(held) if held in known else 0
    if kind == 'hex':
        return hex_to_rgb(held)
    if kind == 'float':
        return float(held) * entry['scale']
    if kind == 'int':
        return int(held)
    if kind == 'bool':
        return bool(held)
    return str(held)


def put(stored, entry, value):
    """Set a field in a scene's stored settings from what its control gives."""
    kind, path = entry['kind'], entry['path']
    if kind == 'member' and path == CRYPTOMATTE_PATH:
        from .outputs import with_cryptomatte
        stored[path[0]] = with_cryptomatte(complete(stored)[path[0]], entry['member'], bool(value))
        return
    if kind == 'member':
        held = list(complete(stored)[path[0]])
        if value and entry['member'] not in held:
            held.append(entry['member'])
        elif not value and entry['member'] in held:
            held.remove(entry['member'])
        stored[path[0]] = held
        return
    if kind == 'choice':
        if not 0 <= int(value) < len(entry['choices']):
            raise ValueError('Invalid choice')
        value = entry['choices'][int(value)][1]
    elif kind == 'hex':
        value = rgb_to_hex(value)
    elif kind == 'float':
        value = min(entry['high'], max(entry['low'], float(value))) / entry['scale']
    elif kind == 'int':
        value = min(entry['high'], max(entry['low'], int(value)))
    elif kind == 'bool':
        value = bool(value)
    else:
        value = str(value).strip()
    if len(path) == 1:
        stored[path[0]] = value
        if path[0] == 'modo_environment':
            stored.pop('modo_environment_left_out', None)  # the artist's own choice from here on (properties.LEFT_OUT)
        return
    if path in (('denoising', 'smart'), ('denoising', 'safe')):
        from .denoising import one_or_other
        held = dict(stored.get('denoising') or {})
        held[path[1]] = value
        stored['denoising'] = one_or_other(held, path[1])
        return
    # The parts of a group are kept together, so start from all of them.
    group = complete(stored)[path[0]]
    group = list(group) if isinstance(group, list) else dict(group)
    group[path[1]] = value
    if path[0] == 'render':
        group = options.render_values(group)
    stored[path[0]] = group
    if path[0] == 'display':
        # Kept for the scenes to come, and for the next time Modo is opened.
        from . import display_memory
        display_memory.remember(path[1], value)


def reset_light(before, after):
    """What a reset changed of the scene's light (LIGHT), in words, '' for nothing; and those settings as they are after it. before, after:
    all of its settings (complete)."""
    said, held = [], {}
    for entry in FIELDS:
        if entry['key'] in LIGHT:
            was, now = get(before, entry), get(after, entry)
            held[entry['key']] = now
            if was != now:
                said.append('%s is %s again (it was %s)' % (entry['label'], *(('on' if value else 'off') if entry['kind'] == 'bool' else '%g' % value for value in (now, was))))
    return ('Reset Render Settings changed the light: %s. MoonRay > Render Settings has it.' % ', '.join(said) if said else ''), held


def reset(stored):
    """A scene's stored settings without those its form shows: each is then as in a new scene, not set (the view as last chosen
    on this machine, MoonLightIPR's clamps MoonRay's). What the form does not show stays: the scene's own outputs, light links,
    colour spaces, texture sizes, the compositor's graph, the camera sequence. The settings given are not changed."""
    from .outputs import has_cryptomatte, with_cryptomatte
    left = _clone(stored)
    shown = [entry for entry in FIELDS if entry['path'] and entry['key'] not in NOT_IN_FORM]
    # (The Dicing Camera is chosen by a command of its own; the last is no setting, but the import's mark on one of them.)
    for name in dict.fromkeys([entry['path'][0] for entry in shown] + ['dicing_camera', 'modo_environment_left_out']):
        if name not in left:
            continue
        held = left.pop(name)
        ticks = [entry['member'] for entry in shown if entry['path'][0] == name and entry['kind'] == 'member']
        if ticks and isinstance(held, list):
            # The form's ticks as a new scene has them, and whatever else the list holds.
            if name == CRYPTOMATTE_PATH[0]:
                kept = held
                for category in ticks:
                    kept = with_cryptomatte(kept, category, has_cryptomatte(DEFAULTS[name], category))
            else:
                kept = DEFAULTS[name] + [member for member in held if member not in ticks]
            if kept != DEFAULTS[name]:
                left[name] = kept
        elif name in RESET_KEEPS and isinstance(held, dict):
            kept = {key: value for key, value in held.items() if key in RESET_KEEPS[name] and value != DEFAULTS[name].get(key)}
            if kept:
                left[name] = kept
    return left
