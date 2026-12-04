# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Soak suite: the render settings on Modo's Render item, its mr_ channels (stage A, in a test Modo).

    $env:MOONRAY_SOAK_SUITE = 'render_settings'; python tools/launch_gui_probe.py probe_gui_soak.py --timeout 1800
    python tools/soak/judge.py test-results/soak/render_settings --moonray <runtime> --xpu2 <runtime-xpu2>

One modest grid (tools/soak/grid.py), every cell on every frame: diffuse, metal, mirror, glass, rough gloss, a
light-emitting ball, subsurface, dissolve (presence), a checker texture, a coarse ball (shadow terminator), a cube
(subdivision) and a Modo point light over a tile (a sphere light the camera can see). Frame 1 is the defaults; each
later frame is one case (grid.frame_case) with one setting (or a setting and what it needs to show) keyed on the Render
item's mr_ channel, judged against frame 1 or the case named: 'differs' (the picture or the render time changes),
'same' where a value must not change the picture. Each keyed channel is keyed on every frame (its default on the frames
not its own), so Modo's curves never blend two cases.

The frames are captured here, not by grid.capture: grid.capture hands rdla.scene_text the raw snapshot, without the
scene's MoonRay settings (scene_setup.configure) and with the grid's own sample count, so no render setting would reach
the .rdla. capture() below does what Export as MoonRay Scene does (scene_export.export): scene_setup.values(),
host.snapshot, scene_setup.configure, the scene's Pixel Samples and Uniform Fill Light; and the runtime marks the
preview's render.py gives a snapshot (_xpu2 on, so XPU2's sampling generations are written; the newer pixel filters).

Settings that cannot change this scene's picture or time as judge.py renders it are in SKIP, with the reason; the
report lists them (report.json 'skipped'). A case only some engine reads carries meta 'engines' (judge.py renders and judges
it in those alone)."""
import os
import pathlib
import sys
import traceback

sys.path.insert(0, str(pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\tools\soak')))
import grid  # noqa: E402
import lx  # noqa: E402
from PySide2 import QtGui  # noqa: E402

BASE = {'diffAmt': 0.8, 'diffCol.R': 0.5, 'diffCol.G': 0.5, 'diffCol.B': 0.5, 'specAmt': 0.0, 'reflAmt': 0.0, 'tranAmt': 0.0,
        'subsAmt': 0.0, 'coatAmt': 0.0, 'radiance': 0.0, 'dissAmt': 0.0, 'rough': 0.4, 'metallic': 0.0, 'sheen': 0.0}
# The cells: name, material channels over BASE (names as suite_materials.py uses them), shape.
CELLS = [
    ('diffuse', {}, 'ball'),
    ('metal', {'metallic': 1.0, 'specAmt': 1.0, 'rough': 0.25, 'diffCol.R': 0.9, 'diffCol.G': 0.7, 'diffCol.B': 0.3}, 'ball'),
    ('mirror', {'reflAmt': 1.0, 'specAmt': 1.0, 'rough': 0.0, 'diffAmt': 0.0}, 'ball'),
    ('glass', {'tranAmt': 1.0, 'diffAmt': 0.0, 'specAmt': 0.04, 'rough': 0.0, 'refIndex': 1.5}, 'ball'),
    ('rough_gloss', {'specAmt': 0.8, 'rough': 0.5}, 'ball'),
    ('emitter', {'radiance': 8.0, 'lumiCol.R': 1.0, 'lumiCol.G': 0.6, 'lumiCol.B': 0.2, 'diffAmt': 0.2}, 'ball'),
    ('subsurface', {'subsAmt': 0.8, 'subsCol.R': 0.9, 'subsCol.G': 0.3, 'subsCol.B': 0.2}, 'ball'),
    ('dissolve', {'dissAmt': 0.6}, 'ball'),
    ('textured', {}, 'ball'),
    ('coarse_ball', {'specAmt': 0.3, 'rough': 0.3}, 'coarse'),
    ('cube', {}, 'cube'),
    ('sphere_light', {}, 'light'),
]

# The cases: name, {setting key: channel value} (the channel holds what the form shows: a choice by its place in the
# list, Render Region in percent, a colour as RGB), the case judged against (None: frame 1, the defaults), the judge,
# the engines that read it (None: all). Choice places from scene_settings.GROUPS / options.ENUMS.
MOONRAY = ('moonray',)
XPU2 = ('xpu2',)
MLIPR = ('moonlightipr',)
# MoonRay render settings MoonLightIPR does not read, by decision (it keeps its own simple controls): a case of these alone
# is judged in MoonRay and XPU2 (the wiring test's "only moonray, xpu2", test-results/soak/trace/render_settings.json).
MOONRAY_ONLY = {
    'light_sampling_mode', 'light_sampling_quality', 'light_samples', 'bsdf_samples', 'bssrdf_samples',
    'max_presence_depth', 'shadow_terminator_fix', 'sample_clamping_depth', 'russian_roulette_threshold', 'pixel_filter',
    'pixel_filter_width', 'texture_blur', 'transparency_threshold', 'presence_threshold', 'presence_quality',
    'enable_subsurface_scattering', 'enable_shadowing', 'lights_visible_in_camera', 'enable_max_geometry_resolution'}
# What the read keys need beside them in a case (a clamp's depth needs a clamp value, which MoonLightIPR reads).
MOONRAY_ONLY_BESIDE = {'sample_clamping_value', 'surface', 'displacement_tessellation', 'max_geometry_resolution'}
# Cells that go black on a case in every engine judged, as MoonRay has it: Subsurface off leaves a subsurface-only
# material nothing (upstream PathIntegratorSubsurface.cc returns black when enable_subsurface_scattering is off).
MAY_GO_BLACK = {'subsurface_off'}
CASES = [
    # XPU Sampling: MoonRay's (XPU2 samples by its generations, MoonLightIPR by judge.py's --samples).
    ('samples_2', {'samples': 2}, None, 'differs', MOONRAY),
    ('samples_8', {'samples': 8}, None, 'differs', MOONRAY),
    ('adaptive', {'sampling_mode': 1}, None, 'differs', MOONRAY),
    ('adaptive_min_64', {'sampling_mode': 1, 'min_adaptive_samples': 64}, 'adaptive', 'differs', MOONRAY),
    ('adaptive_max_64', {'sampling_mode': 1, 'max_adaptive_samples': 64}, 'adaptive', 'differs', MOONRAY),
    ('adaptive_error_2', {'sampling_mode': 1, 'target_adaptive_error': 2.0}, 'adaptive', 'differs', MOONRAY),
    ('light_sampling_adaptive', {'light_sampling_mode': 1}, None, 'differs', None),
    ('light_quality_0p1', {'light_sampling_mode': 1, 'light_sampling_quality': 0.1}, 'light_sampling_adaptive', 'differs', None),
    ('light_samples_1', {'light_samples': 1}, None, 'differs', None),
    ('light_samples_4', {'light_samples': 4}, None, 'differs', None),
    ('bsdf_samples_1', {'bsdf_samples': 1}, None, 'differs', None),
    ('bsdf_samples_4', {'bsdf_samples': 4}, None, 'differs', None),
    ('bssrdf_samples_1', {'bssrdf_samples': 1}, None, 'differs', None),
    ('bssrdf_samples_4', {'bssrdf_samples': 4}, None, 'differs', None),
    # XPU2 Sampling: XPU2's alone.
    ('xpu2_samples_4', {'xpu2_samples': 4}, None, 'differs', XPU2),
    ('xpu2_samples_64', {'xpu2_samples': 64}, None, 'differs', XPU2),
    ('xpu2_seed_64', {'xpu2_seed': 64}, None, 'differs', XPU2),
    ('xpu2_spend_exact', {'xpu2_spend': 1}, None, 'differs', XPU2),
    ('xpu2_noise_0', {'xpu2_noise': 0.0}, None, 'differs', XPU2),
    ('xpu2_noise_1', {'xpu2_noise': 1.0}, None, 'differs', XPU2),
    ('xpu2_cpu_off', {'xpu2_cpu': False}, None, 'differs', XPU2),
    # MoonLightIPR's own clamps (scene_setup.configure: _moonlightipr_*). Its Roughness Clamp roughens DwaBase materials
    # alone: the subsurface cell's.
    ('mlipr_clamp_0p5', {'moonlightipr_sample_clamp': 0.5}, None, 'differs', MLIPR),
    ('mlipr_clamp_off', {'moonlightipr_sample_clamp': 0.0}, None, 'differs', MLIPR),
    ('mlipr_clamp_depth_0', {'moonlightipr_sample_clamp': 0.5, 'moonlightipr_clamp_depth': 0}, 'mlipr_clamp_0p5', 'differs', MLIPR),
    ('mlipr_roughness_clamp_1', {'moonlightipr_roughness_clamp': 1.0}, None, 'differs', MLIPR),
    # Bounces.
    ('max_depth_0', {'max_depth': 0}, None, 'differs', None),
    ('max_depth_1', {'max_depth': 1}, None, 'differs', None),
    ('max_depth_2', {'max_depth': 2}, None, 'differs', None),
    ('diffuse_depth_0', {'max_diffuse_depth': 0}, None, 'differs', None),
    ('diffuse_depth_4', {'max_diffuse_depth': 4}, None, 'differs', None),
    ('glossy_depth_0', {'max_glossy_depth': 0}, None, 'differs', None),
    ('glossy_depth_4', {'max_glossy_depth': 4, 'max_depth': 8}, None, 'differs', None),
    ('mirror_depth_0', {'max_mirror_depth': 0}, None, 'differs', None),
    ('mirror_depth_1', {'max_mirror_depth': 1}, None, 'differs', None),
    ('mirror_depth_8', {'max_mirror_depth': 8, 'max_depth': 8}, None, 'differs', None),
    ('terminator_off', {'shadow_terminator_fix': 0}, None, 'differs', None),
    ('terminator_sine', {'shadow_terminator_fix': 2}, None, 'differs', None),
    ('terminator_ggx', {'shadow_terminator_fix': 3}, None, 'differs', None),
    ('terminator_cosine', {'shadow_terminator_fix': 4}, None, 'differs', None),
    ('presence_depth_0', {'max_presence_depth': 0}, None, 'differs', None),
    ('presence_depth_1', {'max_presence_depth': 1}, None, 'differs', None),
    ('subsurface_per_path_0', {'max_subsurface_per_path': 0}, None, 'differs', None),
    # Noise and Filtering.
    ('clamp_0p5', {'sample_clamping_value': 0.5}, None, 'differs', None),
    ('clamp_off', {'sample_clamping_value': 0.0}, None, 'differs', None),
    ('clamp_depth_0', {'sample_clamping_value': 0.5, 'sample_clamping_depth': 0}, 'clamp_0p5', 'differs', None),
    ('roughness_clamp_1', {'roughness_clamping_factor': 1.0}, None, 'differs', None),
    ('russian_roulette_0', {'russian_roulette_threshold': 0.0}, None, 'differs', None),
    ('russian_roulette_0p5', {'russian_roulette_threshold': 0.5}, None, 'differs', None),
    ('filter_box', {'pixel_filter': 0}, None, 'differs', None),
    ('filter_quadratic', {'pixel_filter': 2}, None, 'differs', None),
    ('filter_gaussian', {'pixel_filter': 3}, None, 'differs', None),
    ('filter_triangle', {'pixel_filter': 4}, None, 'differs', None),
    ('filter_blackman_harris', {'pixel_filter': 5}, None, 'differs', None),
    ('filter_width_1', {'pixel_filter_width': 1.0}, None, 'differs', None),
    ('filter_width_6', {'pixel_filter_width': 6.0}, None, 'differs', None),
    ('texture_blur_0p02', {'texture_blur': 0.02}, None, 'differs', None),
    ('texture_blur_0p2', {'texture_blur': 0.2}, 'texture_blur_0p02', 'differs', None),
    ('transparency_threshold_0p5', {'transparency_threshold': 0.5}, None, 'differs', None),
    ('presence_threshold_0p3', {'presence_threshold': 0.3}, None, 'differs', None),
    ('presence_shadows_on', {'enable_presence_shadows': True}, None, 'differs', None),
    ('presence_quality_0', {'presence_quality': 0.0}, None, 'differs', None),
    ('presence_quality_1', {'presence_quality': 1.0}, None, 'differs', None),
    # Global Switches (displacement's are in SKIP: nothing here is displaced; the tessellation ones show on the
    # subdivided cube, against Smooth subdivision).
    ('subsurface_off', {'enable_subsurface_scattering': False}, None, 'differs', None),
    ('shadows_off', {'enable_shadowing': False}, None, 'differs', None),
    ('lights_seen', {'lights_visible_in_camera': True}, None, 'differs', None),
    # Geometry.
    ('smooth_subdivision', {'surface': 1}, None, 'differs', None),
    ('subdivision_level_1', {'surface': 1, 'subdivision_level': 1}, 'smooth_subdivision', 'differs', None),
    ('tessellation_uniform', {'surface': 1, 'displacement_tessellation': 0}, 'smooth_subdivision', 'differs', None),
    ('tessellation_error_20', {'surface': 1, 'displacement_adaptive_error': 20.0}, 'smooth_subdivision', 'differs', None),
    ('geometry_limit_2', {'surface': 1, 'displacement_tessellation': 0, 'enable_max_geometry_resolution': True,
                          'max_geometry_resolution': 2}, 'tessellation_uniform', 'differs', None),
    # Modo's evaluated geometry of plain quad meshes is the meshes as modelled.
    ('evaluated_geometry', {'surface': 2}, None, 'same', None),
    # Lighting.
    ('light_multiplier_0p25', {'light_multiplier': 0.25}, None, 'differs', None),
    ('light_multiplier_4', {'light_multiplier': 4.0}, None, 'differs', None),
    ('modo_environment_off', {'modo_environment': False}, None, 'differs', None),
    ('environment_multiplier_0', {'environment_multiplier': 0.0}, None, 'differs', None),
    ('environment_multiplier_4', {'environment_multiplier': 4.0}, None, 'differs', None),
    ('uniform_fill_0p5', {'environment': 0.5}, None, 'differs', None),
    # Camera Background: seen in the gaps between the tiles.
    ('background_black', {'background_mode': 1}, None, 'differs', None),
    ('background_red', {'background_mode': 2, 'background_color': [1.0, 0.0, 0.0]}, None, 'differs', None),
    ('background_blue', {'background_mode': 2, 'background_color': [0.0, 0.0, 1.0]}, 'background_red', 'differs', None),
    ('background_bright', {'background_mode': 2, 'background_color': [1.0, 0.0, 0.0], 'background_intensity': 4.0},
     'background_red', 'differs', None),
    ('background_image', {'background_mode': 3, 'background_image': '<checker>'}, None, 'differs', None),
    # Render Region (the cells are not judged on these frames: those outside it are black).
    ('region_left_half', {'region_enabled': True, 'region_right': 50.0}, None, 'differs', None),
    ('region_top_half', {'region_enabled': True, 'region_bottom': 50.0}, 'region_left_half', 'differs', None),
    # Outputs (AOVs): each costs time; the judge reads the beauty alone, so all at once, by render time.
    ('aovs_all', '<aovs>', None, 'differs', ('moonray', 'xpu2')),
    ('moonlightipr_aovs_all', '<moonlightipr_aovs>', None, 'differs', MLIPR),
    # Output Renders: lossless EXR choices keep the picture.
    ('exr_none', {'exr_compression': 1}, None, 'same', ('moonray', 'xpu2')),
    ('exr_piz', {'exr_compression': 4}, None, 'same', ('moonray', 'xpu2')),
    ('exr_multipart', {'exr_multipart': True}, None, 'same', ('moonray', 'xpu2')),
    # System: written into the .rdla as progressive_tile_order and checkpoint_tile_order alone (rdla.py; batch_tile_order
    # is the kit's own, options.OWN): a batch render may not change. Kept, as asked, to flag it if so.
    ('tile_order_morton', {'batch_tile_order': 0}, None, 'differs', MOONRAY),
    ('tile_order_random', {'batch_tile_order': 5}, None, 'differs', MOONRAY),
]
REGION_CASES = ('region_left_half', 'region_top_half')

# Settings left out, and why (each the setting's key).
SKIP = {
    'xpu2_realtime': 'only while realtime follows the scene (xpu2_sampling.budget); judge renders are not realtime',
    'moonlightipr_render_samples': "judge.py gives MoonLightIPR its own sample count (--samples)",
    'max_volume_depth': 'no volume in the scene', 'volume_quality': 'no volume in the scene',
    'volume_shadow_quality': 'no volume in the scene', 'volume_illumination_samples': 'no volume in the scene',
    'volume_indirect_samples': 'no volume in the scene', 'volume_opacity_threshold': 'no volume in the scene',
    'volume_overlap_mode': 'no volume in the scene', 'volume_attenuation_factor': 'no volume in the scene',
    'volume_contribution_factor': 'no volume in the scene', 'volume_phase_attenuation_factor': 'no volume in the scene',
    'max_hair_depth': 'no hair in the scene', 'disable_optimized_hair_sampling': 'no hair in the scene',
    'cryptomatte_multi_presence': 'changes the Cryptomatte alone; judge.py reads R, G, B',
    'lock_frame_noise': 'changes the noise from frame to frame alone, under the 8 x 8 tile means judge.py compares',
    'enable_displacement': 'nothing in the scene is displaced',
    'dicing_frame': 'a fixed dicing camera held at another frame: the camera does not move',
    'denoiser': 'the kit denoises after the render (preview window, Render to File); judge.py renders the raw beauty',
    'denoise_preview': 'as denoiser', 'denoise_final': 'as denoiser', 'denoise_detail': 'as denoiser',
    'denoise_flakes': 'as denoiser', 'smart_render': 'preview window only', 'denoise_safe': 'preview window only',
    'background_rotation': 'the camera looks straight down: the gaps see one direction of the image whatever its turn',
    'view': 'display transform of the preview; EXRs stay linear', 'exposure': 'as view', 'lut': 'as view',
    'lut_space': 'as view', 'ocio_config': 'as view', 'ocio_source': 'as view', 'ocio_display': 'as view', 'ocio_view': 'as view',
    'final_motion': 'nothing moves (and motion is captured by animation.capture_current at render time)',
    'exr_compression_lossy': 'PXR24/B44/DWA lose less than judge.py sees; exr_dwa_level as well',
    'exr_dwa_level': 'only with DWAA/DWAB, lossy', 'exr_cryptomatte_file': 'moves the Cryptomatte to another file; judge.py reads R, G, B',
    'deep': 'the deep file is asked for by Render to File (_deep_file), not by the scene_setup path judge.py renders',
    'deep_format': 'as deep', 'deep_curvature': 'as deep', 'deep_z': 'as deep', 'deep_volume': 'as deep',
    'checkpoint': 'checkpoints are asked for by Render to File (_recovery)', 'checkpoint_resume': 'as checkpoint',
    'checkpoint_minutes': 'as checkpoint',
    'execution_mode': "moonray.exe's command line, not the .rdla: judge.py always passes -exec_mode auto",
    'threads': "moonray.exe's command line: judge.py passes all threads", 'timeout': 'the preview window stops the render, not MoonRay',
    'bucket_size': "the kit's own (options.OWN), given to the persistent session, not written into the .rdla",
    'important_first': "the preview window's progressive passes only (options.OWN)",
}


def checker(out):
    image = QtGui.QImage(256, 256, QtGui.QImage.Format_RGB32)
    for y in range(256):
        for x in range(256):
            c = 220 if (x // 16 + y // 16) % 2 else 30
            image.setPixelColor(x, y, QtGui.QColor(c, c, c))
    path = out / 'soak_checker.png'
    image.save(str(path))
    return path


def cube(cx, cz, half=0.5):
    """Six quads, each wound as grid.tile is ((b - a) x (c - a) outward): corners C - U - V, C + U - V, C + U + V, C - U + V
    with U x V the face's normal."""
    centre = (cx, half, cz)
    faces = [((1, 0, 0), (0, 1, 0), (0, 0, 1)), ((-1, 0, 0), (0, 0, 1), (0, 1, 0)), ((0, 1, 0), (0, 0, 1), (1, 0, 0)),
             ((0, -1, 0), (1, 0, 0), (0, 0, 1)), ((0, 0, 1), (1, 0, 0), (0, 1, 0)), ((0, 0, -1), (0, 1, 0), (1, 0, 0))]
    quads = []
    for n, u, v in faces:
        def p(a, b, uv):
            return (tuple(centre[i] + half * (n[i] + a * u[i] + b * v[i]) for i in range(3)), uv)
        quads.append([p(-1, -1, (0, 0)), p(1, -1, (1, 0)), p(1, 1, (1, 1)), p(-1, 1, (0, 1))])
    return quads


def material(item, channels, errors):
    for k, v in dict(BASE, **channels).items():
        grid.set_channel(item, k, v, errors)


def texture_layer(g, cell, clip):
    """A checker image as the cell's diffuse colour (suite_materials.add_layer, cut down)."""
    group = cell.material.parent
    lx.eval('item.create imageMap')
    layer = g.scene.selected[0]
    lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), layer.id))
    locator = next(i for i in layer.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator')
    locator.channel('projType').set('uv')
    grid.set_channel(locator, 'uvMap', 'Texture', cell.errors)
    grid.set_channel(layer, 'effect', 'diffColor', cell.errors)
    lx.eval('select.item {%s} set' % layer.id)
    lx.eval('texture.setIMap {%s}' % clip.id)


def build_cells(g, frames, judged):
    path = checker(g.out)
    lx.eval('clip.addStill {%s}' % path)
    clip = g.scene.items('videoStill')[-1]
    g.checker = path
    for name, channels, shape in CELLS:
        # A mirror (its tile a mirror too) shows only what it reflects: black where the environment is off, in every
        # engine alike, which the judge then takes as right (meta may_go_black).
        c = g.cell(name, frames=judged, check='renders', group='scene', ball=(shape == 'ball'), floor=True,
                   meta={'may_go_black': True} if name == 'mirror' else None)
        try:
            cx, cz = c.centre
            extra = {'coarse': lambda: g.ball(cx, cz, rings=6, around=10), 'cube': lambda: cube(cx, cz)}.get(shape)
            if extra:
                item = g.mesh('soak_%s_shape' % name, extra())
                c.items.append(item)
                tagged = g.material_for(item, 'soak_%s_shape' % name)
                if tagged is not None:
                    material(tagged, channels, c.errors)
            if shape == 'light':
                # A Modo point light (MoonRay's SphereLight, host.py) over the tile: 'radiance' and 'radius' as host.py
                # reads them. The radiance's scale is not verified against Modo's own renders.
                light = g.scene.addItem('pointLight', name='soak_sphere_light')
                light.position.set((cx, 1.2, cz))
                grid.set_channel(light, 'radius', 0.35, c.errors)
                grid.set_channel(light, 'radiance', 30.0, c.errors)
                c.items.append(light)
            if c.material is not None:
                material(c.material, channels if shape == 'ball' else {}, c.errors)
            if name == 'textured' and c.material is not None:
                texture_layer(g, c, clip)
        except Exception:
            c.errors.append(traceback.format_exc(limit=3))
        # Shown on every frame (no hiding: capture() leaves grid.hide_outside_frames out), judged on those given.
        c.frames = tuple(judged)
    return frames


def plan(g):
    """{case name: frame}, and each keyed channel's value on each frame: frame 1 the defaults."""
    from moonray_modo import presence_shadows, render_channels
    entries = {entry['key']: entry for entry in render_channels.entries()}
    defaults = render_channels.defaults()
    try:
        if presence_shadows.automatic():
            # Automatic Presence Shadows (Preferences > MoonRay > Renderer) sets the switch itself (presence_shadows.render_values).
            SKIP['enable_presence_shadows'] = 'Automatic Presence Shadows is on in this Modo: the preference decides'
    except Exception:
        pass
    numbered, values = {}, {}
    frame = 2
    for name, settings, against, judge, engines in CASES:
        if settings == '<aovs>':
            settings = {e['key']: True for e in entries.values() if e['path'] in (('aovs',), ('custom_aovs',))}
        elif settings == '<moonlightipr_aovs>':
            settings = {e['key']: True for e in entries.values() if e['path'] == ('moonlightipr_aovs',)}
        if any(key in SKIP for key in settings):
            continue
        unknown = [key for key in settings if key not in entries]
        if unknown:
            g.report['errors'].append('case %s: no such setting %s' % (name, unknown))
            continue
        if engines is None and any(k in MOONRAY_ONLY for k in settings) and all(
                k in MOONRAY_ONLY or k in MOONRAY_ONLY_BESIDE for k in settings):
            engines = ('moonray', 'xpu2')
        numbered[name] = frame
        meta = {'settings': settings, 'engines': list(engines) if engines else None}
        if name in MAY_GO_BLACK:
            meta['may_go_black'] = True
        g.frame_case(frame, name, against=numbered.get(against, 1), judge=judge, meta=meta)
        for key, value in settings.items():
            values.setdefault(key, {})[frame] = value
        frame += 1
    g.frame_case(1, 'defaults')
    every = list(range(1, frame))
    keyed, static = {}, {}
    for key, by_frame in values.items():
        entry = entries[key]
        kind = render_channels.kind(entry)
        name = render_channels.channel(entry)
        default = defaults.get(key)
        if kind == 'string':
            # Text channels are set at each frame's capture, not keyed (whether Modo keys a string channel is not verified).
            static[name] = {f: (str(g.checker) if by_frame.get(f) == '<checker>' else by_frame.get(f, '')) for f in every}
        elif kind == 'color':
            for i, part in enumerate('RGB'):
                keyed[name + '.' + part] = {f: float(by_frame.get(f, default)[i]) for f in every}
        else:
            keyed[name] = {f: by_frame.get(f, default) for f in every}
    return numbered, every, keyed, static


def runtime_marks():
    """What render.py tells a snapshot of the runtime: its pixel filters, Cryptomatte categories, bump step."""
    from moonray_modo import native
    marks = {}
    try:
        from moonray_modo.preferences import Preferences
        runtime = native.find_runtime(os.environ.get('MOONRAY_MODO_RUNTIME') or Preferences().get('runtime') or native.default_runtime())
    except Exception:
        return marks
    for key, ask in (('_pixel_filters', 'supports_pixel_filters'), ('_crypto_categories', 'supports_crypto_categories'),
                     ('_bump_step', 'supports_bump_step'), ('_display_filter_classes', 'display_filter_classes'),
                     ('_paired_instance_motion', 'supports_paired_instance_motion')):
        try:
            marks[key] = getattr(native, ask)(runtime)
        except Exception:
            pass
    return marks


def capture(g, frames=None, static=None, path='form'):
    """Each frame as Export as MoonRay Scene writes it (the scene's MoonRay settings configured), .rdla and .json."""
    import json
    from moonray_modo import host, properties, rdla, scene_setup
    if not hasattr(g, 'view'):
        g.frame_camera()
    marks = runtime_marks()
    w, h = g.resolution
    for f in sorted(frames or g.frames):
        try:
            lx.eval('select.time %f' % g.seconds(f))
            for name, by_frame in (static or {}).items():
                g.render.channel(name).set(by_frame.get(f, ''))
            properties.CHANGED[0] += 1            # the render channels read again at this time (properties._recent_render_channels)
            held = scene_setup.values()
            snapshot = host.snapshot(evaluated_geometry=held['surface'] == 2)
            snapshot.pop('_full_capture', None)
            snapshot.pop('_evaluated_data', None)
            scene_setup.configure(snapshot, held)
            snapshot.update(marks)
            snapshot['_xpu2'] = True
            stem = 'frame_%d__%s' % (f, path)
            (g.out / (stem + '.rdla')).write_text(
                rdla.scene_text(snapshot, w, h, held['samples'], held['environment'], str(g.out / (stem + '_moonray.exr'))), encoding='utf-8')
            # MoonLightIPR's own (_moonlightipr_*) and other plain marks stay; the rest of the underscored keys go, as grid.capture.
            for key in [k for k in snapshot if k.startswith('_')]:
                if not isinstance(snapshot[key], (bool, int, float, str)):
                    snapshot.pop(key)
            (g.out / (stem + '.json')).write_text(json.dumps(snapshot, default=grid.plain))
            g.report['captured'].append({'frame': f, 'path': path, 'samples': held['samples']})
        except Exception:
            g.report['errors'].append('frame %d %s: %s' % (f, path, traceback.format_exc(limit=4)))
    if path not in g.paths:
        g.paths.append(path)
    g.save()


g = grid.Grid('render_settings', columns=6)
# The sun half a degree across, not Modo's 0.01: so small a disc MoonRay meets through glass at about 20 times its light
# (its disc test rounds the cosine to 1, DistantLight.cc), a spark in the glass cell that tested MoonRay's artifact, not
# glass (docs/DECISIONS_BACKLOG.md item 6, Option A, 2026-12-02).
if g.sun is not None:
    import math
    grid.set_channel(g.sun, 'spread', math.radians(0.5), g.report['errors'])
try:
    from moonray_modo import properties
    if not properties.has_render_channels(g.render):
        lx.eval('!moonray.render.toChannels')
    g.checker = checker(g.out)   # plan() names it for the background image case; build_cells used to set it after
    numbered, every, keyed, static = plan(g)
    judged = tuple(f for f in every if f not in [numbered.get(n) for n in REGION_CASES])
    build_cells(g, every, judged)
    for name, by_frame in keyed.items():
        grid.key_channel(g, g.render, name, by_frame, g.report['errors'])
    g.report['skipped'] = SKIP
    g.report['cases'] = numbered
    capture(g, static=static)
except Exception:
    g.report['errors'].append(traceback.format_exc())
g.finish()
