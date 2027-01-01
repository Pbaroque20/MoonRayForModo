# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Pure Python packer for the MoonLightIPR GPU preview. Does not import or change the Modo scene.

MoonLightIPR approximates the scene MoonRay renders: one fixed uber-shader with layered
textures, the environment and lights. Everything it cannot show is reported as a warning,
never silently.
"""
import hashlib
import math
import re
import struct
import subprocess
from array import array
from itertools import chain, accumulate
from .scene_digest import flat as _digest_flat
from . import face_tags


def flat(value):
    """A list's numbers flat, as the run they were handed over in, and a digest of them (scene_digest.flat); rows of
    numbers (rows.Rows, rows.Faces) known by themselves, whether or not evaluated's hook is set."""
    from .rows import Rows
    if isinstance(value, Rows):
        return value.data, value.digest
    return _digest_flat(value)

IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
# Layout flags; keep in step with moonlightipr/session/scene_loader.cpp.
MESH_HAS_DATA, MESH_HAS_NORMALS, MESH_HAS_MATERIAL_IDS, MESH_SMOOTH, MESH_HAS_UVS, MESH_MOVES, MESH_SUBDIVIDE, MESH_CURVES, MESH_LINEAR, MESH_RIBBON = 1, 2, 4, 8, 16, 32, 64, 128, 256, 512
# A mesh its materials displace: split finer in the session, then moved along its normals by their height (displaced).
MESH_DISPLACE = 1024
# A mesh's rest positions follow its other data (form 'c', PACKED_FORM 4): MoonRay's ref_P (reference_points), sent where
# a glitter material reads reference space and they differ from its points, so that its flakes stay put as it deforms.
MESH_HAS_REST = 2048
# Its corners' normals as given follow (form 'e'): a displaced mesh's hard edges, which the session keeps sharp once
# displaced (welded; the MoonRay Source Override native.displaced_hard_edges).
MESH_HARD_EDGES = 4096
# Something in Modo bends it (a joint, a morph, a falloff): the session keeps how its surface comes of its points, and a drag's steps give these
# alone (moonlightipr_steps._poses). Its key is another than the same mesh's that nothing bends, of which the session has kept nothing.
MESH_BENT = 8192
# The most triangles a displaced mesh is split into, to keep the preview quick.
DISPLACED_TRIANGLES = 400000
# Whether the last scene packed with coarse detail had a mesh cut coarser than at rest (moonlightipr_detail): the
# preview window then sends the scene again with fine detail once it is left alone.
LAST_REFINABLE = False
# A subdivision surface is refined in the session, up to this many quads; MoonRay's own limit is finer.
SUBDIVISION_QUADS = 3000000
SCENE_DENOISE, SCENE_WORKING_SPACE, SCENE_MOTION, SCENE_PRESENCE_SHADOWS, SCENE_FLAT_OUT = 1, 2, 4, 8, 16
# Realtime: what a dwVintageCamera's haze, dust and filters spread is worked out from the picture, not ray by ray.
SCENE_GLOW = 128
# Keep Metallic Flakes (denoising.keeps_flakes): the session's denoiser sets the glitter's light apart (Renderer::setKeepFlakes).
SCENE_KEEP_FLAKES = 32
# A step of a followed drag (render.DRAG_SAMPLES): the session shades it as a material preview (one bounce, one light).
SCENE_DRAG = 64
ENVIRONMENT_ROWS = 64
# What diffuse light sees, what the camera sees, what reflections see, what refractions see: the order the session reads them.
ENVIRONMENT_PARTS = ('lighting', 'background', 'reflected', 'through')
ENVIRONMENT_IMAGE = (1024, 512)
# How a camera turns a point of the picture into a direction, by the session's numbering.
PROJECTIONS = {'persp': 0, 'fisheye': 1, 'spherical': 2, 'ortho': 3}
ENVIRONMENT_BAKE = (256, 128)       # layered environments are composed in Python, pixel by pixel
GRADIENTS = ('constant', 'grad2', 'grad4', 'overcast')
LOCAL_LIGHTS = {'SphereLight': 0, 'RectLight': 1, 'DiskLight': 2, 'SpotLight': 3, 'CylinderLight': 4, 'PortalLight': 5}
MESH_LIGHT = 6
_packed = {}
# A mesh of this many faces or more is kept by the Scene cache once packed (cache_folder); and the form of a packed mesh,
# so that one kept in another form is not taken.
LASTING_FACES = 20000
# 2: its slot map 32 long (moonlightipr_materials.UV_SLOTS, form 'a'); 3: 64 long (form 'b'); 4: rest positions may follow
# (MESH_HAS_REST, form 'c').
PACKED_FORM = 4
_emitters = {}


def finite(values):
    values = [float(v) for v in values]
    if not all(math.isfinite(v) for v in values):
        raise ValueError('Scene contains a non-finite number')
    return values


def unit(values):
    length = math.sqrt(sum(v * v for v in values))
    if not length > 1e-20:
        raise ValueError('Scene contains a zero-length direction')
    return [v / length for v in values]


# An instance: its mesh, material, mesh light (or -1), which rays see it (with its light set above the first 8 bits), its
# own number (Variation by Particle) and where it stands, a 3x4 matrix by rows.
INSTANCE = '<2IiIf12f'
# In an instance record's visibility (form 'c'): one of an instancer's placements, whose object space is its mesh's own.
INSTANCE_FROM_INSTANCER = 1 << 31


def path_clamp(settings):
    """MoonRay's Sample Clamp as MoonLightIPR applies it, to a whole path. MoonRay splits a path at its first surface
    that is not a mirror: each lobe there takes Material Samples squared samples (bsdf_samples, a square root), each
    carrying a share of the path, and its clamp holds each share from its Clamp From Bounce on. MoonLightIPR follows one
    path a sample, unsplit, so the same clamp holds it Material Samples squared times as hard: light reached through
    glass after a diffuse bounce (a watch's dial under its crystal, Casts Caustics on) came out 2.5 to 3 times darker than
    MoonRay's (0.17 to 0.49), and matched with the clamp raised so (2026-11-29). 0 is still no clamp."""
    value = float(settings.get('sample_clamping_value', 0.0) or 0.0)
    if value <= 0.0:
        return 0.0
    root = max(1, int(settings.get('bsdf_samples', 2) or 1))
    return value * root * root


def transform(matrix):
    """Modo and MoonRay store basis vectors in rows; OptiX wants a row-major 3x4."""
    m = finite(matrix)
    if len(m) != 16:
        raise ValueError('Transform must contain 16 values')
    return [m[0], m[4], m[8], m[12], m[1], m[5], m[9], m[13], m[2], m[6], m[10], m[14]]


# A bokeh image is drawn from at this many brightnesses a side.
BOKEH_SIZE = 64


# The side of the table a DomeMaster3D camera's interocular distance map is read into (form 'i').
SEPARATION_SIZE = 128


def separation_values(path, runtime):
    """A DomeMaster3D camera's interocular distance map (MoonRay reads its red channel over the picture, by the pixel's
    place, to scale the eye's offset) as SEPARATION_SIZE x SEPARATION_SIZE values, top row first; made once with the
    runtime's oiiotool and kept in the cache, named by the image's path, size and time."""
    import uuid
    from pathlib import Path
    from .moonlightipr_materials import Compiler, cache_folder
    source = Path(path)
    stat = source.stat()
    digest = hashlib.sha256(repr((str(source.resolve()), stat.st_size, stat.st_mtime_ns, SEPARATION_SIZE, 'moonlightipr-separation-v1')).encode()).hexdigest()
    target = cache_folder() / (digest + '.pfm')
    if not target.is_file() or not target.stat().st_size:
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.with_name(target.stem + '-' + uuid.uuid4().hex + '.pfm')
        try:
            Compiler(runtime).run([str(source), '--ch', 'R,R,R', '--resize', '%dx%d!' % (SEPARATION_SIZE, SEPARATION_SIZE), '-d', 'float',
                                   '-o', str(staged)], source.name)
            staged.replace(target)
        finally:
            if staged.exists():
                staged.unlink()
    data = target.read_bytes()
    head = data.split(b'\n', 3)
    width, height = (int(v) for v in head[1].split())
    if (width, height) != (SEPARATION_SIZE, SEPARATION_SIZE):
        raise ValueError('interocular distance map read at %d x %d' % (width, height))
    values = struct.unpack(('<' if float(head[2]) < 0 else '>') + '%df' % (width * height * 3), head[3][:width * height * 12])
    rows = [[values[(y * width + x) * 3] for x in range(width)] for y in range(height)]
    return [v if math.isfinite(v) else 1.0 for row in reversed(rows) for v in row]


def bokeh_values(path, runtime):
    """A camera's bokeh image as BOKEH_SIZE x BOKEH_SIZE brightnesses, top row first: made once with the runtime's oiiotool
    and kept in the cache, named by the image's path, size and time."""
    import uuid
    from pathlib import Path
    from .moonlightipr_materials import Compiler, cache_folder
    source = Path(path)
    stat = source.stat()
    digest = hashlib.sha256(repr((str(source.resolve()), stat.st_size, stat.st_mtime_ns, BOKEH_SIZE, 'moonlightipr-bokeh-v1')).encode()).hexdigest()
    target = cache_folder() / (digest + '.pfm')
    if not target.is_file() or not target.stat().st_size:
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.with_name(target.stem + '-' + uuid.uuid4().hex + '.pfm')
        try:
            Compiler(runtime).run([str(source), '--ch', 'R,G,B', '--resize', '%dx%d!' % (BOKEH_SIZE, BOKEH_SIZE), '-d', 'float', '-o', str(staged)], source.name)
            staged.replace(target)
        finally:
            if staged.exists():
                staged.unlink()
    data = target.read_bytes()
    head = data.split(b'\n', 3)
    width, height = (int(v) for v in head[1].split())
    if (width, height) != (BOKEH_SIZE, BOKEH_SIZE):
        raise ValueError('bokeh image read at %d x %d' % (width, height))
    values = struct.unpack(('<' if float(head[2]) < 0 else '>') + '%df' % (width * height * 3), head[3][:width * height * 12])
    # PFM rows run from the bottom: turned to top row first.
    rows = [[0.2126 * values[(y * width + x) * 3] + 0.7152 * values[(y * width + x) * 3 + 1] + 0.0722 * values[(y * width + x) * 3 + 2]
             for x in range(width)] for y in range(height)]
    return [max(0.0, v) for row in reversed(rows) for v in row]


def environment_image(item, runtime, full=False):
    """Convert a latitude-longitude image once to a linear float file in the working space."""
    import uuid
    from pathlib import Path
    from .moonlightipr_materials import Compiler, cache_folder, color_space
    from .working_space import TO_AP1, enabled as working_enabled, matrix_argument
    if item['kind'] == 'stack':
        # The plugin composes layered environments and physical skies into one linear image.
        from .environment_layers import texture, native_layers, NATIVE_SIZE, NATIVE_REALTIME_SIZE
        # Laid by the adapter: a Render's at a render's size, realtime's as its images are; in Python, small, for time.
        size = (NATIVE_SIZE if full else NATIVE_REALTIME_SIZE) if native_layers(item['layers']) else ENVIRONMENT_BAKE
        # The composed PFM itself, not the .tx made from it for MoonRay (read before it was made: "[WinError 2]", a car's
        # environment shown grey in realtime).
        source, space, ocio = Path(texture(item, *size, renderer=False)), 'linear', None
    else:
        source = Path(item['path'])
        space, ocio = color_space(source, item.get('color_space', ''), item.get('srgb'))
    stat = source.stat()
    working = working_enabled()
    # A Render's full-size environment is named anew ('full-rows'): one made before pfm_files had its bands out of order
    # (an 8K HDRI's ceiling lights below its floor); realtime's, made smaller, was right.
    digest = hashlib.sha256(repr((str(source.resolve()), stat.st_size, stat.st_mtime_ns, space, ocio, working, 'full-rows' if full else ENVIRONMENT_IMAGE,
                                  'moonlightipr-env-v4')).encode()).hexdigest()
    target = cache_folder() / (digest + '.pfm')
    if not target.is_file() or not target.stat().st_size:
        compiler = Compiler(runtime)
        steps = ((['--colorconvert', 'sRGB', 'linear'] if space == 'sRGB' else [])
                 + (['--ccmatrix', matrix_argument(TO_AP1)] if working else [])
                 # A Render's at its own size, realtime's fitted to ENVIRONMENT_IMAGE: clamped at none as it is shrunk, its
                 # very bright spots ringing below zero otherwise (environment_layers.CLAMPED).
                 + ([] if full else ['--resize', '%dx%d' % ENVIRONMENT_IMAGE, '--clamp:min=0']))
        if not ocio:
            compiler.convert(source, target, True, steps)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            staged = target.with_name(target.stem + '-' + uuid.uuid4().hex + '.exr')
            try:
                compiler.run(['--colorconfig', ocio[0], str(source), '--colorconvert', space, ocio[2], '-d', 'float', '-o', str(staged)], source.name)
                compiler.convert(staged, target, True, steps)
            finally:
                if staged.exists():
                    staged.unlink()
    return str(target)


def environment_section(scene, environment, warnings, runtime):
    """Pack what lights the scene and what the camera sees behind it.

    Each is a column of rows from zenith to nadir, summing the preview light and every
    constant or gradient environment, plus at most one latitude-longitude image: a picture, or a
    layered environment or physical sky the plugin has composed into one.
    """
    import subprocess
    from .working_space import color as working_color
    from .environments import gradient_color
    # MoonRay does not show the preview environment light to the camera; every other ray sees it.
    rows = {name: [[max(0.0, float(environment)) if name != 'background' else 0.0] * 3 for _ in range(ENVIRONMENT_ROWS)]
            for name in ENVIRONMENT_PARTS}
    images = {name: None for name in ENVIRONMENT_PARTS}
    from .environment_layers import whole
    for item in map(whole, scene.get('environments', [])):
        intensity = float(item['intensity'])
        # Each environment is seen by the rays Modo's Visible to ... switches let see it, as MoonRay's EnvLight is by its
        # visible_* attributes (environments.emit): diffuse light (Indirect), the camera, reflections and refractions.
        targets = [name for name, visible in (('lighting', item.get('indirect', True)), ('background', item.get('camera', True)),
                                              ('reflected', item.get('reflection', True)), ('through', item.get('refraction', True))) if visible]
        if item['kind'] in ('image', 'stack'):
            try:
                matrix = finite(item.get('matrix', IDENTITY))
                baked = item
                if item['kind'] == 'stack' and 'matrix' not in item:
                    # A layered HDRI turned whole is baked at rest once, and turned here (environment_layers.held_placement).
                    from .environment_layers import held_placement
                    held = held_placement(item)
                    if held:
                        baked, matrix = held[0], finite(held[1])
                if item['kind'] == 'image' and item.get('moonray_bake'):
                    # A MoonRay EnvLight's picture placed and colour-corrected by MoonRay (env_light_bake), in linear light.
                    from .env_light_bake import bake as env_bake
                    baked = dict(item, path=env_bake(item['path'], item['moonray_bake'], runtime), srgb=False)
                if item['kind'] == 'image' and not item.get('moonray_light'):
                    # A Modo environment image: half a turn about the vertical in its own space, as MoonRay is given it
                    # (environments.emit), its file laid out as Modo shows it (environment_layout): so turned, Modo's
                    # picture (without it, an HDRI faced the other way: a can lit by the room's bright side). A
                    # MoonRay EnvLight item (entities.preview, moonray_light) is placed by its own matrix alone, as
                    # MoonRay places it: given the half turn too, it showed MoonRay's picture half a turn round.
                    matrix = [-v for v in matrix[0:4]] + matrix[4:8] + [-v for v in matrix[8:12]] + matrix[12:16]
                # The image's own axes in world space, which the session turns directions into.
                record = (environment_image(baked, runtime, bool(scene.get('_full_textures'))), intensity, unit(matrix[0:3]) + unit(matrix[4:7]) + unit(matrix[8:11]))
            except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
                warnings.append('MoonLightIPR shows environment %s as uniform grey; its image could not be made (%s).' % (item.get('name', ''), exc))
            else:
                # One image for each kind of ray; any further one falls back to grey.
                fits = [name for name in targets if images[name] is None]
                for name in fits:
                    images[name] = record
                targets = [name for name in targets if name not in fits]
                if not targets:
                    continue
                warnings.append('MoonLightIPR shows one environment image to each kind of ray (lighting, camera, reflections, '
                                'refractions); %s is uniform grey where another is in use.' % item.get('name', ''))
        elif item['kind'] not in GRADIENTS:
            warnings.append('MoonLightIPR shows environment %s as uniform grey; MoonRay renders its %s.' % (item.get('name', ''), item['kind']))
        for y in range(ENVIRONMENT_ROWS):
            height = math.cos((y + .5) / ENVIRONMENT_ROWS * math.pi)
            color = working_color(gradient_color(item, height)) if item['kind'] in GRADIENTS else [.5] * 3
            for name in targets:
                for c, v in enumerate(color):
                    rows[name][y][c] += max(0.0, v) * intensity
    parts = [struct.pack('<I', ENVIRONMENT_ROWS)]
    parts += [struct.pack('<%df' % (ENVIRONMENT_ROWS * 3), *chain.from_iterable(rows[name])) for name in ENVIRONMENT_PARTS]
    for name in ENVIRONMENT_PARTS:
        if images[name] is None:
            parts.append(struct.pack('<I', 0))
            continue
        path = images[name][0].encode('utf-8')
        parts.append(struct.pack('<I', 1) + hashlib.blake2b(path, digest_size=8).digest() + struct.pack('<I', len(path)) + path
                     + struct.pack('<10f', images[name][1], *images[name][2]))
    return parts


FILTER_DECAY, FILTER_RAMP, FILTER_ROD, FILTER_BARN, FILTER_COOKIE, FILTER_VDB, FILTER_INTENSITY, FILTER_GROUP = 0, 1, 2, 3, 4, 5, 6, 7
FILTER_NEAR, FILTER_FAR = 1, 2
FILTER_DIRECTIONAL, FILTER_MIRROR, FILTER_PLACED = 1, 2, 4
RAMP_SAMPLES = 256


def control_filters(settings, light, scene, warnings):
    """The filters set on a Modo light in Lighting controls, in the form entities.filter_records gives."""
    from .entities import inverse_rows
    from .working_space import color as working_color
    records, name = [], light.get('name', '')
    if settings.get('filter_enabled'):
        scale = float(settings.get('filter_intensity', 1)) * 2 ** float(settings.get('filter_exposure', 0))
        records.append({'kind': 'intensity', 'scale': [c * scale for c in working_color(finite(settings.get('filter_color', [1, 1, 1])))]})
    if settings.get('decay_enabled'):
        distances = [float(settings.get(key, default)) for key, default in (('near_start', 0), ('near_end', 0), ('far_start', 10), ('far_end', 20))]
        records.append({'kind': 'decay', 'near': distances[1] > distances[0], 'far': True, 'distances': distances})
    if settings.get('ramp_enabled'):
        begin, end = float(settings.get('ramp_start', 0)), float(settings.get('ramp_end', 10))
        placed = scene.get('scene_references', {}).get(settings.get('filter_locator'), {}).get('matrix') if settings.get('filter_locator') else None
        if end > begin:
            records.append({'kind': 'ramp', 'directional': False, 'mirror': False, 'rows': inverse_rows(placed) if placed else None,
                            'begin': begin, 'end': end, 'intensity': 1.0, 'density': 1.0, 'positions': [0.0, 1.0],
                            'colors': [working_color(finite(settings.get('ramp_color0', [1, 1, 1]))),
                                       working_color(finite(settings.get('ramp_color1', [0, 0, 0])))], 'interpolations': [1, 1]})
    # The shaping filters, placed as light_filters.emit places them for MoonRay: with a locator, or with the light.
    from .entities import rod_record, barn_record, cookie_record
    located = settings.get('filter_locator')
    transform = scene.get('scene_references', {}).get(located, {}).get('matrix') if located else light.get('matrix', IDENTITY)
    if transform is not None:
        if settings.get('rod_enabled'):
            records.append(rod_record(transform, *(float(settings.get(key, default)) for key, default in (('rod_width', 1), ('rod_height', 1), ('rod_depth', 1), ('rod_radius', 0), ('rod_edge', .1))),
                                      working_color(finite(settings.get('rod_color', [0, 0, 0]))), float(settings.get('rod_density', 1)), bool(settings.get('rod_invert'))))
        if settings.get('barn_enabled'):
            records.append(barn_record(transform if located else None, {side: float(settings.get('barn_' + side, 0)) for side in ('left', 'bottom', 'right', 'top')},
                                       1.0, 1.0, 0.0, float(settings.get('barn_edge', .1)), {side: 1.0 for side in ('left', 'bottom', 'right', 'top')},
                                       30.0, 0.0, [1.0, 1.0, 1.0], 1.0, False, False, False))
        if settings.get('cookie_file'):
            records.append(cookie_record(transform, settings['cookie_file'], float(settings.get('cookie_focal', 30)), float(settings.get('cookie_aperture', 24)), 1.0,
                                         float(settings.get('cookie_density', 1)), bool(settings.get('cookie_invert')), 0, False))
        if settings.get('filter_vdb'):
            records.append({'kind': 'vdb', 'file': settings['filter_vdb'], 'grid': settings.get('filter_vdb_grid', 'density'), 'matrix': transform,
                            'tint': working_color(finite(settings.get('filter_vdb_tint', [0, 0, 0]))), 'invert': False})
    return records


def ies_records(light, warnings):
    """A Photometric light's IES profile as the cookie filters MoonRay is given for it (ies_lights.records)."""
    if not light.get('ies'):
        return []
    from .ies_lights import records
    try:
        return records(light)
    except (OSError, ValueError) as exc:
        warnings.append('MoonLightIPR shows %s without its IES profile (%s).' % (light.get('name', ''), exc))
        return []


def scalar_ramp(compiler, lists):
    """A ramp of numbers as an image the session reads, 257 across its own stops' span: (image, low, high)."""
    from .entities import ramp_eval
    low, high = min(lists[0]), max(lists[0])
    if not high > low:
        high = low + 1.0
    steps = [i / (RAMP_SAMPLES - 1) for i in range(RAMP_SAMPLES)]
    values = [float(ramp_eval(lists[0], lists[1], lists[2], low + (high - low) * x)) for x in steps]
    return compiler.ramp({'positions': steps, 'colors': [[v, v, v] for v in values]}, exact=True), low, high


def multiplied(records):
    """The filters, a Combine that multiplies taken apart into those it holds: a light's filters multiply as it is."""
    result = []
    for record in records:
        if record['kind'] == 'combine' and record['mode'] == 0:
            result += multiplied(record['children'])
        else:
            result.append(record)
    return result


# A light's extras flags (scene form 'i', shared.h LIGHT_TERMINATOR and on): a ray termination light, a two-sided rect or
# disc, and a spot's falloff curve from bit 2 (MoonRay's angle_falloff_type: 0 none, 1 linear, 2 ease in, 3 ease out,
# 4 ease in and out).
EXTRA_TERMINATOR, EXTRA_TWO_SIDED, EXTRA_FALLOFF_SHIFT = 1, 2, 2


def light_extras(light, kind):
    """[shadow near, shadow far, aspect ratio, focal plane distance, flags] of a light record (scene form 'i';
    entities.light_extras gives the keys): 0 and 0 shadow everything, an aspect of 1 and MoonRay's focal plane far away."""
    def number(key, default):
        try:
            held = float(light.get(key, default))
        except (TypeError, ValueError):
            return default
        return held if math.isfinite(held) else default
    flags = (EXTRA_TERMINATOR if light.get('ray_termination') else 0) | (EXTRA_TWO_SIDED if light.get('two_sided') else 0)
    flags |= (max(0, min(4, int(light.get('falloff_type', 4)))) & 7) << EXTRA_FALLOFF_SHIFT
    return [max(0.0, number('shadow_near', 0.0)), max(0.0, number('shadow_far', 0.0)), number('aspect', 1.0) if number('aspect', 1.0) > 0 else 1.0,
            number('focal_plane', 1.0e10), flags]


def picture_transform(light):
    """How a light's picture is laid across it, as MoonRay lays it (ImageDistribution's texture transform, form W): the
    transform from the light's own (u, v) into the picture's, translate(-t) * scale(reps / coverage) * rotate(angle) as
    MoonRay's row vectors (its first two columns, six numbers), the repeats in u and v past which the border colour shows,
    the border colour, and flags: 1 transformed (any of rotation, translation, coverage or repeats not its default), 2 and
    4 mirrored in u and in v. Untransformed, the picture is read as it was before (once across the light)."""
    held = light.get('texture_transform') or {}
    rotation = float(held.get('rotation', 0.0))
    tx, ty = (float(v) for v in (held.get('translation') or (0.0, 0.0))[:2])
    cu, cv = (float(v) for v in (held.get('coverage') or (1.0, 1.0))[:2])
    reps_u, reps_v = float(held.get('reps_u', 1.0)), float(held.get('reps_v', 1.0))
    border = [float(c) for c in (held.get('border') or (1.0, 1.0, 1.0))[:3]]
    transformed = rotation != 0.0 or tx != 0.0 or ty != 0.0 or cu != 1.0 or cv != 1.0 or reps_u != 1.0 or reps_v != 1.0
    if transformed:
        sx, sy = reps_u / (cu if abs(cu) > 1e-9 else 1e-9), reps_v / (cv if abs(cv) > 1e-9 else 1e-9)
        theta = math.radians(rotation)
        c, s = math.cos(theta), math.sin(theta)
        tx, ty = -tx, -ty
        matrix = [c * sx, s * sx, -s * sy, c * sy, c * sx * tx - s * sy * ty, s * sx * tx + c * sy * ty]
    else:
        matrix = [1.0, 0.0, 0.0, 1.0, 0.0, 0.0]
    flags = (1 if transformed else 0) | (2 if held.get('mirror_u') else 0) | (4 if held.get('mirror_v') else 0)
    return matrix + [reps_u, reps_v] + border + [flags]


def packed_filters(records, compiler, light_matrix=None, warnings=None):
    """Decay and ramp filters as the session reads them; a ramp's colours go into a small image."""
    parts = filter_parts(records, compiler, light_matrix, warnings)
    return struct.pack('<I', len(parts)) + b''.join(parts)


def filter_parts(records, compiler, light_matrix=None, warnings=None):
    from .entities import ramp_eval
    parts = []
    for record in records:
        if record['kind'] == 'combine':
            # MoonRay's Combine: a record saying how it joins the filters after it, and how many, then those filters.
            inner = multiplied(record['children'])
            nested = [r for r in inner if r['kind'] == 'combine']
            if nested and warnings is not None:
                warnings.append('MoonLightIPR leaves out a Combine light filter inside another that does not multiply.')
            inner = filter_parts([r for r in inner if r['kind'] != 'combine'], compiler, light_matrix, warnings)
            if inner:
                parts.append(struct.pack('<2I4f12fi12fi', FILTER_GROUP, int(record['mode']) | (len(inner) << 8), *([0.0] * 16), -1, *([0.0] * 12), -1))
                parts += inner
            continue
        if record['kind'] == 'intensity':
            # Only inside a Combine that does not multiply: alone, a light takes its intensity filters in its colour.
            parts.append(struct.pack('<2I4f12fi12fi', FILTER_INTENSITY, 0, *([0.0] * 16), -1, *(list(record['scale']) + [0.0] * 9), -1))
            continue
        if record['kind'] == 'decay':
            parts.append(struct.pack('<2I4f12fi12fi', FILTER_DECAY, (FILTER_NEAR if record['near'] else 0) | (FILTER_FAR if record['far'] else 0),
                                     *record['distances'], *([0.0] * 12), -1, *([0.0] * 12), -1))
        elif record['kind'] == 'rod':
            # Its own way of fading over its edge: from 0 at the box to 1 at the edge's end.
            fade = scalar_ramp(compiler, record['fade'])[0] if record.get('fade') else -1
            parts.append(struct.pack('<2I4f12fi12fi', FILTER_ROD, 1 if record['invert'] else 0, *record['corner'], record['radius'],
                                     *(v for row in record['rows'] for v in row), -1,
                                     record['edge'], record['density'], *record['color'], *([0.0] * 7), fade))
        elif record['kind'] == 'barn':
            from .entities import barn_rows
            rows = barn_rows(record, light_matrix or IDENTITY)
            parts.append(struct.pack('<2I4f12fi12fi', FILTER_BARN, (1 if record['invert'] else 0) | (2 if record['orthographic'] else 0) | (4 if record['physical'] else 0),
                                     *record['low'], *record['high'], *(v for row in rows for v in row), -1,
                                     record['radius'], *record['edges'], record['focal'], *record['color'], record['density'], 0.0, 0.0, -1))
        elif record['kind'] == 'vdb':
            import subprocess
            from .entities import inverse_rows
            from .moonlightipr_volumes import dense, product
            try:
                file, unit = dense(record['file'], record['grid'], compiler.runtime)
            except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                if warnings is not None:
                    warnings.append('MoonLightIPR leaves out a VDB light filter whose grid it cannot read (%s).' % exc)
                continue
            rows = inverse_rows(product(unit, [float(v) for v in record['matrix']]))
            remap, low, high = scalar_ramp(compiler, record['remap']) if record.get('remap') else (-1, 0.0, 1.0)
            # A blur is so far in the filter's own space; how much of the grid's cube that is along each of its axes.
            spans = [1.0 / (math.sqrt(sum(v * v for v in unit[axis * 4:axis * 4 + 3])) or 1.0) for axis in range(3)]
            parts.append(struct.pack('<2I4f12fi12fi', FILTER_VDB, (1 if record['invert'] else 0) | (8 if record.get('round') else 0), low, high, 0.0, 0.0,
                                     *(v for row in rows for v in row), compiler.grid(file), *record['tint'], float(record.get('blur', 0.0)), *spans,
                                     *([0.0] * 5), remap))
        elif record['kind'] == 'cookie':
            import subprocess
            try:
                picture = compiler.texture({'path': record['texture'], 'srgb': False, 'color_space': 'raw', 'repeat': False})
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                if warnings is not None:
                    warnings.append('MoonLightIPR leaves out a cookie whose picture it cannot read (%s).' % exc)
                continue
            if record['front'] is not None and warnings is not None:
                warnings.append('MoonLightIPR throws an orthographic cookie behind its projector as well as in front.')
            parts.append(struct.pack('<2I4f12fi12fi', FILTER_COOKIE, (1 if record['invert'] else 0) | (2 if record['white'] else 0) | (4 if record['edgeless'] else 0)
                                     | (8 if record.get('round') else 0),
                                     0.0, 0.0, 0.0, 0.0, *(v for row in record['rows'] for v in row), picture, record['density'], *record['place'], *record['blur'],
                                     0.0, 0.0, -1))
        elif record['kind'] == 'ramp':
            # The ramp over its own 0 to 1, which the session stretches from begin to end.
            steps = [i / (RAMP_SAMPLES - 1) for i in range(RAMP_SAMPLES)]
            colors = [ramp_eval(record['positions'], record['colors'], record['interpolations'], x) for x in steps]
            texture = compiler.ramp({'positions': steps, 'colors': colors}, exact=True)
            rows = record['rows'] or [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0]]
            flags = ((FILTER_DIRECTIONAL if record['directional'] else 0) | (FILTER_MIRROR if record['mirror'] else 0)
                     | (FILTER_PLACED if record['rows'] else 0))
            parts.append(struct.pack('<2I4f12fi12fi', FILTER_RAMP, flags, record['begin'], record['end'], record['intensity'], record['density'],
                                     *(v for row in rows for v in row), texture, *([0.0] * 12), -1))
    return parts


def scene_scale_of(scene):
    """How many metres a unit of the scene is, as the scene's own scene_scale says (rdla writes 1 for Modo's scenes;
    one brought in from MoonRay keeps its own, MoonRay's default being 0.01)."""
    try:
        held = float((scene.get('scene_variables') or {}).get('scene_scale', 1.0))
    except (TypeError, ValueError):
        return 1.0
    return held if held > 0 and math.isfinite(held) else 1.0


def lights(scene, warnings, environment=0.0, compiler=None, closing=None, named=None):
    """Return (distant, local) light records, with MoonRay's default normalization applied.

    closing, given a dict, is given each light's pose when the shutter closes, in the order of the records: under
    'distant' its direction and axes (9 floats), under 'local' its position, axes and direction (12). named, given a
    dict, is given each record's light by its identity, under 'distant' and 'local' in the same order, for light links."""
    scene_scale = scene_scale_of(scene)
    import subprocess
    from .entities import seen_by_camera
    from .working_space import color as working_color
    controls = scene.get('production', {}).get('lights', {})
    distant, local = [], []
    for index, light in enumerate(scene.get('lights', [])):
        settings = controls.get(light.get('identity', str(index)), {})
        kind = settings.get('kind') or light['kind']
        if kind == 'MeshLight' and light.get('shape'):
            # A Modo Mesh Light: its Prototype's shape shining, as an emitting mesh does (emitter), but a light alone,
            # found by the lights' sampling and not as a surface.
            shape = light['shape']
            record = emitter({'name': light.get('name', ''), 'vertices': shape['vertices'], 'faces': shape['faces'],
                              'matrix': shape['matrix']},
                             {'light_intensity': light['intensity'], 'light_color': light['color'],
                              'light_seen': seen_by_camera(scene, light), 'light_alone': True,
                              'light_hidden': int(light.get('hidden_from', 0))}, warnings)
            if record:
                local.append(record)
                if closing is not None:
                    closing.setdefault('local', []).append([0.0] * 12)
                if named is not None:
                    named.setdefault('local', []).append(light.get('identity', str(index)))
            continue
        if kind not in LOCAL_LIGHTS and kind != 'DistantLight':
            warnings.append('MoonLightIPR does not show %s %s yet.' % (kind, light.get('name', '')))
            continue
        from .entities import round_light
        matrix = round_light(kind, finite(light.get('matrix', IDENTITY)))
        # Held still unless moving lights blur (MoonRay's own way, which MoonLightIPR then follows).
        from .native import light_motion
        ending = round_light(kind, finite(light.get('matrix_close') or matrix)) if light_motion() else matrix
        color = [c * float(light['intensity']) for c in working_color(finite(light['color']))]
        # Filters from Lighting controls, and those a MoonRay light item names.
        filters = multiplied(control_filters(settings, light, scene, warnings) + list(light.get('filters', [])) + ies_records(light, warnings))
        for record in [r for r in filters if r['kind'] == 'intensity']:
            color = [c * s for c, s in zip(color, record['scale'])]
        filters = [r for r in filters if r['kind'] != 'intensity']
        # A picture on the light, read as MoonRay reads it: without a colour conversion. A sphere's and a cylinder's
        # go all the way round, so they repeat where a flat light's stops at its edge.
        texture = -1
        if light.get('texture') and compiler is not None and kind != 'PortalLight':
            try:
                from .moonlightipr_materials import picture_ops
                texture = compiler.texture({'path': light['texture'], 'srgb': False, 'color_space': 'raw',
                                            'repeat': kind in ('SphereLight', 'CylinderLight'),
                                            'picture_ops': picture_ops(light.get('picture_corrections'))})
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                warnings.append('MoonLightIPR shows %s without its texture (%s).' % (light.get('name', ''), exc))
        if filters and (kind == 'DistantLight' or compiler is None):
            warnings.append('MoonLightIPR applies only intensity filters to %s.' % light.get('name', ''))
            filters = []
        if kind == 'DistantLight':
            angle = max(1e-3, float(light.get('angle', .5)))
            # A white Lambertian surface facing the light reflects color * intensity.
            scale = 1 / math.sin(min(math.radians(angle) / 2, math.pi / 2)) ** 2
            # The light sits on its local +Z axis.
            # A sun's disc as the camera sees it has a colour and a width of its own; any other distant light the camera
            # sees is seen as it shines.
            seen = light.get('disc')
            shown = working_color(finite(seen['radiance'])) + [float(seen['angle'])] if seen else [c * scale for c in color] + [angle]
            distant.append(unit(matrix[8:11]) + [c * scale for c in color] + [angle, (1 if seen or seen_by_camera(scene, light) else 0) | (int(light.get('hidden_from', 0)) & 63) << 2]
                           + unit(matrix[0:3]) + unit(matrix[4:7]) + [texture] + shown + picture_transform(light if texture >= 0 else {})
                           + light_extras(light, kind))
            if closing is not None:
                closing.setdefault('distant', []).append(unit(ending[8:11]) + unit(ending[0:3]) + unit(ending[4:7]))
            if named is not None:
                named.setdefault('distant', []).append(light.get('identity', str(index)))
            continue
        # Sizes follow the node's scale; the flat lights emit along local -Z.
        scale_x, scale_y = math.sqrt(sum(v * v for v in matrix[0:3])), math.sqrt(sum(v * v for v in matrix[4:7]))
        width, height = float(light.get('width', 1)) * scale_x, float(light.get('height', 1)) * scale_y
        radius = float(light.get('radius', .001 if kind == 'SpotLight' else .05)) * scale_x
        radius = max(.001 * scale_x, radius) if kind != 'SpotLight' else radius
        if min(width, height, radius) <= 0:
            warnings.append('MoonLightIPR skips light %s, which has no size.' % light.get('name', ''))
            continue
        # A cylinder stands along its local Y axis and emits from its side.
        area = (4 * math.pi * radius ** 2 if kind == 'SphereLight' else width * height if kind in ('RectLight', 'PortalLight')
                else 2 * math.pi * radius * height if kind == 'CylinderLight' else math.pi * radius ** 2)
        if kind == 'SpotLight' and light_extras(light, kind)[2] != 1.0:
            # Its lens is an ellipse, taller than wide by its aspect ratio (form 'i'), as MoonRay's SpotLight's area.
            area /= light_extras(light, kind)[2]
        cone = float(light.get('cone', 45))
        if kind == 'RectLight':
            # A rect light's cone is MoonRay's Spread, as 90 degrees times it (90: every way, MoonRay's default 1).
            cone = 90.0 * min(1.0, max(1e-4, float(light.get('spread', 1.0))))
        if kind == 'PortalLight':
            # MoonRay then lights the scene with the environment only where it shows through a portal.
            lighting = (1 if environment > 0 else 0) + sum(1 for item in scene.get('environments', []) if item.get('indirect', True))
            if lighting != 1:
                warnings.append('MoonLightIPR passes all %d lighting environments through portal %s; MoonRay needs one chosen.'
                                % (lighting, light.get('name', '')))
        # Normalized with MoonRay's default apply_scene_scale: color * intensity is flux / pi, a unit of the scene being
        # scene_scale metres, so a smaller unit brightens the light by its square (LightUtil.h). A MoonRay light set not
        # to apply the scene scale is flux alone, without the pi. A portal is not normalized; its colour and intensity
        # multiply what shows through it.
        scaled = light.get('scene_scaled', True)
        # A light that is not normalized (radiance) is its colour and intensity as they stand, as MoonRay has it.
        normalization = 1.0 if kind == 'PortalLight' or light.get('radiance') else (1 / (math.pi * area * scene_scale ** 2) if scaled else 1 / area)
        if closing is not None:
            closing.setdefault('local', []).append(ending[12:15] + unit(ending[0:3]) + unit(ending[4:7]) + [-v for v in unit(ending[8:11])])
        if named is not None:
            named.setdefault('local', []).append(light.get('identity', str(index)))
        # Seen by the camera where it stands, as MoonRay shows a light whose Visible in Camera is on, or any not forced off with Lights
        # Seen by the Camera on in the scene's render settings (a portal never).
        # Bit 1: the camera sees it; bits 3 to 6: the kinds of rays it is hidden from (entities.hidden_bits).
        seen = (1 if kind != 'PortalLight' and seen_by_camera(scene, light) else 0) | (int(light.get('hidden_from', 0)) & 63) << 2
        # A rect or disc set to Reverse shines from its back: its emitting direction turned round (light_extras).
        facing = 1.0 if light.get('reverse') and kind in ('RectLight', 'DiskLight') else -1.0
        local.append(struct.pack('<I20fiI', LOCAL_LIGHTS[kind], *(matrix[12:15] + unit(matrix[0:3]) + unit(matrix[4:7])
            + [facing * v for v in unit(matrix[8:11])] + [width, height, radius] + [c * normalization for c in color]
            + [cone, max(0.0, cone - 2 * float(light.get('soft_edge', 0)))]), texture, seen)
            + struct.pack('<11fI', *picture_transform(light if texture >= 0 else {}))
            + struct.pack('<4fI', *light_extras(light, kind))
            + (packed_filters(filters, compiler, matrix, warnings) if compiler is not None else struct.pack('<I', 0)))
    return distant, local


def emitter(mesh, settings, warnings):
    """A mesh light's record: its triangles in world space, emitting from their front faces (the side their corners wind
    about) as MoonRay's MeshLight and Modo's Mesh Light. light_alone in settings marks a light that is no surface of the
    scene (a Modo Mesh Light's shape), which a camera ray meeting it from behind passes through."""
    from .scene_digest import content
    from .working_space import color as working_color
    if 'instances' in mesh:
        warnings.append('MoonLightIPR skips mesh light %s; MoonRay needs instance sharing off for it.' % mesh['name'])
        return None
    left_out = face_tags.gone(mesh)
    if left_out is not None:
        mesh = dict(mesh, faces=[face for face, out in zip(mesh['faces'], left_out) if not out])
    matrix = finite(mesh.get('matrix', IDENTITY))
    color = [c * float(settings.get('light_intensity', 1)) for c in working_color(finite(settings.get('light_color', [1, 1, 1])))]
    signature = (content(mesh['vertices']), content(mesh['faces']), tuple(matrix))
    cached = _emitters.get(signature)
    if cached is None:
        # However many triangles: past 50,000 a mesh light was skipped here, its triangles made by the loop below (the
        # user, 2026-12-14: "raise the limit ... or remove it as for the other engines"; the GPU finds one by a binary
        # search over their areas). A shape the adapter read is made by the adapter in one call (rows.world_triangles).
        from .rows import world_triangles
        native = world_triangles(mesh['vertices'], mesh['faces'], matrix)
        if native is not None:
            corners, area, triangles = native
        else:
            triangles = sum(len(face) - 2 for face in mesh['faces'] if len(face) >= 3)
            # Rows of the matrix are the basis vectors, as elsewhere in the snapshot.
            world = [[v[0] * matrix[0 + a] + v[1] * matrix[4 + a] + v[2] * matrix[8 + a] + matrix[12 + a] for a in range(3)]
                     for v in mesh['vertices']]
            corners, area = array('f'), 0.0
            for face in mesh['faces']:
                for i in range(1, len(face) - 1):
                    a, b, c = world[face[0]], world[face[i]], world[face[i + 1]]
                    e1, e2 = [b[k] - a[k] for k in range(3)], [c[k] - a[k] for k in range(3)]
                    normal = (e1[1] * e2[2] - e1[2] * e2[1], e1[2] * e2[0] - e1[0] * e2[2], e1[0] * e2[1] - e1[1] * e2[0])
                    area += .5 * math.sqrt(sum(v * v for v in normal))
                    corners.extend(a + b + c)
        if not triangles > 0:
            warnings.append('MoonLightIPR skips mesh light %s, which has no polygons.' % mesh['name'])
            return None
        if not area > 0 or not math.isfinite(area):
            warnings.append('MoonLightIPR skips mesh light %s, which has no area.' % mesh['name'])
            return None
        if len(_emitters) > 64:
            _emitters.clear()
        cached = _emitters[signature] = (struct.pack('<I', triangles) + corners.tobytes(), area)
    # MoonRay divides by the area, so the light gives the same power at any size.
    # Whether the camera sees the surface shining, as for any light; a mesh light has no cone.
    # Object controls' MoonRay camera appearance decides, as for MoonRay (lighting.mesh_camera): the light shown, the
    # surface shown, or neither, when camera rays pass through it as through a light that is no surface (2); a Modo
    # Mesh Light's shape has no such control and goes by light_seen.
    from .lighting import mesh_camera
    shown, surface = mesh_camera(settings) if 'mesh_camera_mode' in settings else (settings.get('light_seen', True), True)
    seen = (1 if shown else 0) | (2 if settings.get('light_alone') or not (shown or surface) else 0) | (int(settings.get('light_hidden', 0)) & 15) << 2
    return (struct.pack('<I20fiI', MESH_LIGHT, *([0.0] * 12 + [1.0, 1.0, 1.0] + [c / (math.pi * cached[1]) for c in color] + [0.0, 0.0]), -1, seen)
            + struct.pack('<11fI', *picture_transform({})) + struct.pack('<4fI', *light_extras({}, 'MeshLight'))
            + struct.pack('<I', 0) + cached[0])


def seen_by(item):
    """The rays that find a mesh or a set of curves, as the engine's bits: 1 the camera's, 2 light scattered
    diffusely, 4 reflections, 8 light passing through a surface, 16 shadows. Modo's visibility is in MoonRay's
    order: camera, indirect, reflection, refraction, subsurface, shadow."""
    visibility = item.get('visibility')
    if not visibility:
        return 255
    camera, indirect, reflection, refraction, _, shadow = (list(visibility) + [True] * 6)[:6]
    return (1 if camera else 0) | (2 if indirect else 0) | (4 if reflection else 0) | (8 if refraction else 0) | (16 if shadow else 0)


def _dressed(face_materials, material_index):
    """Which materials a mesh's faces wear and their places in the table, which its payload is written with. (Of those alone: with every material's in
    a mesh's signature, one more in the scene had all of them packed again.)"""
    if face_materials is None:
        return ()
    default = material_index['']
    return tuple(sorted((tag, material_index.get(tag, default)) for tag in face_tags.run(face_materials)[0]))


def _laid(flags, *pieces):
    """A mesh's data put together of its runs of numbers, and the key that its content gives it: (key, data). In one go: put on one by one, each had all that
    was there copied again, eight times over in all, and a car of ten million triangles has a gigabyte of it."""
    payload = b''.join(pieces)
    return _keyed(flags, payload), payload


def _keyed(flags, payload):
    """The key of a mesh's data: by the adapter's mark of it, a tenth of the time BLAKE2b takes over as much."""
    from .rows import mark
    return hashlib.blake2b(struct.pack('<I', flags) + mark(payload).encode('ascii'), digest_size=8).digest()


def _mesh_natively(mesh, normals, closing, resting, hard, face_materials, material_index, sets, smooth):
    """mesh_payload's (flags, data) of a mesh as Modo handed it over, by the geometry adapter in one go (rows.packed_mesh); None where it is Python's to do."""
    from .polygons import _RULES
    from .rows import packed_mesh
    default = material_index['']
    ids = face_tags.each(face_materials, lambda tag: material_index.get(tag, default), 'I') if face_materials is not None else None
    payload = packed_mesh(mesh['vertices'], mesh['faces'], _RULES['clean'], normals or None, closing, resting, hard or None, ids, [values for _, values in sets])
    if payload is None:
        return None
    return ((MESH_HAS_NORMALS if normals else MESH_SMOOTH if smooth else 0) | (MESH_HAS_MATERIAL_IDS if ids is not None else 0) | (MESH_HAS_UVS if sets else 0)
            | (MESH_MOVES if closing is not None else 0) | (MESH_HAS_REST if resting is not None else 0) | (MESH_HARD_EDGES if hard else 0)), payload


def cage_payload(mesh, material_index, slots, warnings):
    """A subdivision surface as its control cage, which the session refines.

    MoonRay tessellates each edge into 2 ** level pieces; that many rounds of Catmull-Clark
    give the same density. Returns what mesh_payload returns.
    """
    from .scene_digest import content
    from .moonlightipr_materials import UV_SLOTS
    vertices, faces = mesh['vertices'], mesh['faces']
    face_materials = mesh.get('face_materials')
    available = dict(mesh.get('uv_sets') or {})
    if mesh.get('uvs'):
        available[''] = mesh['uvs']
    with_weights(mesh, available, slots)
    sets = sorted((slot, available[key]) for key, slot in slots.items() if available.get(key))
    creases = mesh.get('creases') or []
    from .rows import corner_count as count_corners, corners as flat_corners, counts as flat_counts, least, most
    corner_count = count_corners(faces)
    level = max(0, min(6, int(mesh.get('subdivision_level', 3))))
    wanted = level
    while level > 0 and corner_count * 4 ** (level - 1) > SUBDIVISION_QUADS:
        level -= 1
    if level < wanted:
        warnings.append('MoonLightIPR subdivides %s %d times rather than %d, to stay under %d quads.' % (mesh['name'], level, wanted, SUBDIVISION_QUADS))
    signature = ('cage', content(vertices), content(faces), content(face_materials) if face_materials is not None else '', level,
                 _dressed(face_materials, material_index),
                 tuple((slot, content(values)) for slot, values in sets), content(creases) if creases else '')
    cached = _packed.get(signature)
    if cached:
        return cached
    if face_materials is not None and len(face_materials) != len(faces):
        raise ValueError('Face materials must match the face count')
    # The corners and counts as the adapter handed them over (rows.Faces) where it did; walked, the faces were made
    # lists one by one.
    held_corners, held_counts = flat_corners(faces), flat_counts(faces)
    if held_corners is not None and held_counts is not None:
        corners = array('I')
        corners.frombytes(held_corners.tobytes() if held_corners.itemsize == 4 else array('i', held_corners).tobytes())
        sizes = array('I')
        sizes.frombytes(held_counts.tobytes() if held_counts.itemsize == 4 else array('i', held_counts).tobytes())
    else:
        try:
            corners = array('I', chain.from_iterable(faces))
        except (TypeError, OverflowError):
            raise ValueError('Invalid face in ' + mesh['name'])
        sizes = array('I', map(len, faces))
    if not len(sizes) or least(sizes) < 3 or most(corners) >= len(vertices):
        raise ValueError('Invalid face in ' + mesh['name'])
    positions = _numbers(vertices, 3)
    if not _finite(positions):
        raise ValueError('Mesh %s contains a non-finite number' % mesh['name'])
    material_ids = array('I')
    if face_materials is not None:
        default = material_index['']
        material_ids = face_tags.each(face_materials, lambda tag: material_index.get(tag, default), 'I')
    uvs, slot_map = [], [-1] * UV_SLOTS
    for slot, values in sets:
        if len(values) != len(corners):
            raise ValueError('Texture coordinates of %s must match its polygon corners' % mesh['name'])
        slot_map[slot] = len(uvs)
        # (The run they came in: made lists of first, one pair at a time, they took half a second of a car's first picture.)
        uvs.append(_numbers(values, 2))
        if len(uvs[-1]) != len(corners) * 2 or not _finite(uvs[-1]):
            raise ValueError('Mesh %s has invalid texture coordinates' % mesh['name'])
    edges, sharpness = array('I'), array('f')
    for a, b, sharp in creases:
        if type(a) is not int or type(b) is not int or a == b or min(a, b) < 0 or max(a, b) >= len(vertices) or sharp < 0:
            raise ValueError('Invalid subdivision crease')
        edges.extend((a, b))
        sharpness.append(float(sharp))
    flags = MESH_SUBDIVIDE | MESH_SMOOTH | (MESH_HAS_MATERIAL_IDS if face_materials is not None else 0) | (MESH_HAS_UVS if uvs else 0)
    key, payload = _laid(flags, struct.pack('<5I', len(vertices), len(faces), len(corners), level, len(sharpness)), positions, sizes, corners, material_ids,
                         *([struct.pack('<I', len(uvs))] + uvs if uvs else []), edges, sharpness)
    _packed[signature] = (key, flags, payload, struct.pack('<%di' % UV_SLOTS, *slot_map))
    return _packed[signature]


def pose_points(mesh, by_corner):
    """The points of a bent mesh, and the normals beside them (empty: the session makes them), as its payload has them: a cage's own (cage_payload), a
    polygon mesh's (mesh_payload), a corner each where it comes with normals (by_corner)."""
    if not by_corner:
        return _numbers(mesh['vertices'], 3), array('f')
    from .rows import corners as flat_corners
    held = flat_corners(mesh['faces'])
    corners = array('I')
    corners.frombytes(array('i', chain.from_iterable(mesh['faces']) if held is None else held).tobytes())
    return _by_corner(mesh['vertices'], corners), _numbers(mesh['normals'], 3)


def absent(meshes, materials):
    """The materials, and once more, marked (MATERIAL_ABSENT), those of faces left out of the render (face_tags.HIDDEN), which the
    kernel lets every ray by. They stay in their mesh, subdivided, displaced and smoothed with what stands beside them."""
    tags = {tag for mesh in meshes for tag in (face_tags.run(mesh['face_materials'])[0] if mesh.get('face_materials') else ()) if face_tags.hidden(tag)}
    made = {}
    for tag in tags:
        held = materials.get(face_tags.own(tag), materials[''])
        made[tag] = dict({key: value for key, value in held.items() if key != '_volume'} if isinstance(held, dict) else {}, _absent=True)
    return dict(materials, **made) if made else materials


def solid_regions(meshes, materials):
    """The materials, those whose graphs have a map laid out in the object's space (graph_bake.solid: a noise, mostly)
    given the box their meshes' points fill, in the meshes' own space (_object_region, {'low', 'high'}), which that map
    is baked over (graph_bake.scene). The others as they were."""
    from . import graph_bake, nodes

    def laid(held):
        for row in held.get('material_stack') or [held]:
            graph = row.get('node_graph')
            if not graph:
                continue
            try:
                graph = nodes.expand_ocean(nodes.effective(graph))
            except (ValueError, KeyError, TypeError):
                continue
            if any(graph_bake.solid(graph, key) for key in graph.get('nodes', {})):
                return True
        return False
    wanted = {tag for tag, held in materials.items() if isinstance(held, dict) and laid(held)}
    if not wanted:
        return materials
    boxes = {}
    for mesh in meshes:
        tags = {tag if tag in materials else '' for tag in face_tags.worn(mesh)} & wanted
        if not tags or not mesh.get('vertices'):
            continue
        points = _numbers(mesh['vertices'], 3)
        if not len(points):
            continue
        low = [min(points[axis::3]) for axis in range(3)]
        high = [max(points[axis::3]) for axis in range(3)]
        for tag in tags:
            held = boxes.get(tag)
            boxes[tag] = (low, high) if held is None else ([min(a, b) for a, b in zip(held[0], low)], [max(a, b) for a, b in zip(held[1], high)])
    result = dict(materials)
    for tag, (low, high) in boxes.items():
        region = {'low': low, 'high': high}
        held = dict(result[tag], _object_region=region)
        if held.get('material_stack'):
            held['material_stack'] = [dict(row, _object_region=region) for row in held['material_stack']]
        result[tag] = held
    return result


# A displaced mesh split by its distance from the camera (the session's splitByDistance): edges no longer than this many
# pixels from where the camera is, within DISPLACED_TRIANGLES, the camera taken to steps of this share of its distance
# from the mesh, so that a small move keeps the cut (it is part of the mesh's key, as its levels are).
DISTANCE_PIXELS, DISTANCE_STEP = 2.0, 0.1


def distance_split(mesh, camera, width):
    """For a displaced mesh with no instances, (the camera in the mesh's own space, snapped, and the angle an edge may
    span), for a split by distance; None where it is placed more than once or the camera is not known."""
    if not camera or mesh.get('instances') or not width:
        return None
    try:
        held = camera.get('matrix') or IDENTITY
        place = [float(held[12]), float(held[13]), float(held[14])]
        m = [float(v) for v in (mesh.get('matrix') or IDENTITY)]
        a = [[m[0], m[4], m[8]], [m[1], m[5], m[9]], [m[2], m[6], m[10]]]
        det = (a[0][0] * (a[1][1] * a[2][2] - a[1][2] * a[2][1]) - a[0][1] * (a[1][0] * a[2][2] - a[1][2] * a[2][0])
               + a[0][2] * (a[1][0] * a[2][1] - a[1][1] * a[2][0]))
        if not abs(det) > 1e-12:
            return None
        inverse = [[(a[(j + 1) % 3][(i + 1) % 3] * a[(j + 2) % 3][(i + 2) % 3] - a[(j + 1) % 3][(i + 2) % 3] * a[(j + 2) % 3][(i + 1) % 3]) / det
                    for j in range(3)] for i in range(3)]
        offset = [place[k] - m[12 + k] for k in range(3)]
        local = [sum(inverse[r][k] * offset[k] for k in range(3)) for r in range(3)]
        from .rows import numbers
        points = numbers(mesh.get('vertices'), 3)
        points = points if points is not None else [c for v in mesh.get('vertices') or () for c in v]
        if not points:
            return None
        low = [min(points[k::3]) for k in range(3)]
        high = [max(points[k::3]) for k in range(3)]
        nearest = math.sqrt(sum(max(low[k] - local[k], 0.0, local[k] - high[k]) ** 2 for k in range(3)))
        # Snapped to steps of a tenth of the way to the mesh (or of its size, where the camera is over it).
        size = max(high[k] - low[k] for k in range(3))
        step = max(DISTANCE_STEP * max(nearest, 0.05 * size), 1e-3)
        step = 2.0 ** math.floor(math.log2(step))
        snapped = [round(v / step) * step for v in local]
        angle = DISTANCE_PIXELS * float(camera['film_mm']) / float(camera['focal_mm']) / float(width)
        return snapped, angle
    except (TypeError, ValueError, KeyError, ZeroDivisionError):
        return None


# The triangles the displaced meshes split evenly (distance_spread) may come to together, each at least
# DISPLACED_TRIANGLES: a head close up split evenly within 400,000 alone kept a third of MoonRay's relief.
EVEN_TRIANGLES = 2400000
# The triangles all displaced meshes (not seas) may come to together: each keeps DISPLACED_TRIANGLES while there are at most
# 15 of them (hero heads as before); with more, they share this. At DISPLACED_TRIANGLES each, a field of 40 displaced
# rocks came to 16 M.
TOTAL_DISPLACED_TRIANGLES = 6000000


def displaced_cap(count):
    """Each displaced mesh's own budget (split by distance, or the least split evenly) where count displaced meshes
    that are not seas share TOTAL_DISPLACED_TRIANGLES."""
    return min(DISPLACED_TRIANGLES, TOTAL_DISPLACED_TRIANGLES // max(1, int(count)))
# A displaced mesh (not a sea) whose farthest part is less than this many times as far from the camera as its nearest is
# split evenly (distance_spread): split by distance, a skin head close up had a level's step across its cheek.
DISTANCE_SPREAD = 4.0


def distance_spread(mesh, camera):
    """How many times as far from the camera the farthest corner of the mesh's bounds is as the nearest point of them,
    in the mesh's own space; None where it cannot be told (instanced, no camera, a camera inside the bounds)."""
    if not camera or mesh.get('instances'):
        return None
    try:
        held = camera.get('matrix') or IDENTITY
        m = [float(v) for v in (mesh.get('matrix') or IDENTITY)]
        from .rows import numbers
        points = numbers(mesh.get('vertices'), 3)
        points = points if points is not None else [c for v in mesh.get('vertices') or () for c in v]
        if not points:
            return None
        low = [min(points[k::3]) for k in range(3)]
        high = [max(points[k::3]) for k in range(3)]
        eye = [float(held[12]), float(held[13]), float(held[14])]
        # The bounds' corners placed in the scene (row vectors), and their nearest point to the eye.
        corners = [[x, y, z] for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])]
        placed = [[sum(c[k] * m[4 * k + j] for k in range(3)) + m[12 + j] for j in range(3)] for c in corners]
        lows = [min(p[j] for p in placed) for j in range(3)]
        highs = [max(p[j] for p in placed) for j in range(3)]
        nearest = math.sqrt(sum(max(lows[j] - eye[j], 0.0, eye[j] - highs[j]) ** 2 for j in range(3)))
        farthest = max(math.sqrt(sum((p[j] - eye[j]) ** 2 for j in range(3))) for p in placed)
        if not nearest > 1e-6:
            return None
        return farthest / nearest
    except (TypeError, ValueError, KeyError, ZeroDivisionError):
        return None


def smoother_cage(mesh, camera, even_budget, cap=None):
    """A displaced subdivision surface subdivided as many more times as its resolution asks and its budget allows
    (SUBDIVISION_QUADS; its even budget where it is split evenly, else DISPLACED_TRIANGLES), before the session splits
    it further: the session's splits are flat, and displaced over them a skin head showed its level-2 cage's facets as
    bands across the cheek, where MoonRay's subdivision is smooth."""
    level = int(mesh.get('subdivision_level', 3))
    try:
        wanted = min(6, int(round(math.log2(max(1.0, float(mesh.get('mesh_resolution') or 2 ** level))))))
        corners = sum(map(len, mesh['faces']))
    except (TypeError, ValueError):
        return mesh
    spread = distance_spread(mesh, camera)
    cap = DISPLACED_TRIANGLES if cap is None else int(cap)
    budget = max(cap, int(even_budget or 0)) if spread is not None and spread < DISTANCE_SPREAD else cap
    while wanted > level and (corners * 4 ** (wanted - 1) > SUBDIVISION_QUADS or 2 * corners * 4 ** (wanted - 1) > budget):
        wanted -= 1
    return dict(mesh, subdivision_level=wanted) if wanted > level else mesh


def welded(mesh):
    """A displaced polygon mesh without its corners' normals, so that the session keeps each point once and displaces
    it once along its points' smooth normal: with corner normals every corner is a vertex of its own (mesh_payload),
    each face's copy of an edge was displaced apart from the next one's, and a displaced ball showed black cracks along
    every polygon edge, a hard-edged box wide open ones. As MoonRay does it (PolyMesh::tessellate: a displaced mesh's
    own normals are dropped, each point displaced once along the smooth normal of its faces, the shading normals made
    smooth again from the displaced shape), and XPU2 with it: the session smooths its normals from the shape too.

    With the Source Override "Displaced hard edges stay sharp" (native.displaced_hard_edges) the corners' normals go
    along as hard_keys (MESH_HARD_EDGES), a flat-shaded mesh's each polygon's own: the session, having displaced each
    point once, splits the points where their corners disagree and shades each side of a hard edge on its own, as
    MoonRay and XPU2 then do (native-port/modo_hard_edges.h)."""
    if mesh.get('subdivision'):
        return mesh
    normals = mesh.get('normals')
    smooth = mesh.get('smooth', True)
    if _hard_edges():
        if normals and smooth:
            return dict(mesh, normals=None, hard_keys=normals)
        if not smooth:
            from .rdla import polygon_normals
            return dict(mesh, normals=None, smooth=True, hard_keys=polygon_normals(mesh['vertices'], mesh['faces']))
    if not normals:
        return mesh
    return dict(mesh, normals=None)


def _hard_edges():
    """Whether displaced polygon meshes keep their hard edges (native.displaced_hard_edges, a MoonRay Source Override)."""
    from .native import displaced_hard_edges
    return displaced_hard_edges()


def displacement_inputs(material):
    """What a material's displacement reads besides its program, for the displaced mesh's key: each Ocean node's tile at
    the frame being written (its settings and time, ocean.key), and every image its graphs and Shader Tree layers name.
    The session displaces a mesh once, when it first has its key: an ocean's mesh kept its first frame's waves through a
    playblast, only its shading moving, where its key left out the frame's tiles."""
    import json
    from . import ocean
    found = []
    for row in (material.get('material_stack') or [material]) if isinstance(material, dict) else ():
        graph = row.get('node_graph') if isinstance(row, dict) else None
        for node in sorted(((graph or {}).get('nodes') or {}).values(), key=lambda n: json.dumps(n, sort_keys=True, default=str)):
            kind, params = node.get('type'), node.get('parameters') or {}
            if kind in ('ocean', 'ocean_foam', 'ocean_crest') and params:
                try:
                    held = ocean.settings(params)
                    found.append(['ocean', ocean.key(held, ocean.CONTEXT['time'] or 0.0), [ocean.key(s, ocean.CONTEXT['time'] or 0.0) for s in ocean.swell_values(held)], node.get('_scale', 1.0)])
                except (ValueError, TypeError, KeyError):
                    found.append(['ocean', params])
            elif kind in ('image', 'ImageMap'):
                found.append([kind, params.get('texture') or params.get('filename')])
        for layer in (row.get('layers') or []) if isinstance(row, dict) else ():
            if isinstance(layer, dict) and layer.get('path'):
                found.append(['layer', layer.get('path')])
    return json.dumps(found, sort_keys=True, default=str).encode('utf-8')


def straight_out(mesh, programs, materials):
    """Whether a displaced mesh's pose can be told by its cage's points alone: a subdivision surface whose materials (programs, as displaced made them) lift it
    along its own normals, by no vector (step 1 of a program). Its vertices stand off the surface as far as they did then."""
    if not mesh.get('subdivision'):
        return False
    tags = set(face_tags.run(mesh['face_materials'])[0]) if mesh.get('face_materials') else face_tags.worn(mesh)
    return not any(step[0] == 1 for tag in tags for step in programs.get(tag if tag in materials else '') or ())


def displaced(mesh, key, flags, payload, materials, material_index, warnings, limit=None, camera=None, width=0, moonray_cap=True,
              even_budget=None, cap=None, programs=None):
    """A mesh as the session displaces it, where one of its materials displaces it (form 'L'): after its data, how many
    times to split each triangle into four, the material its instances give it, and each displacing material's
    program (moonlightipr_materials.displacement_tree), as its count and its operations. The key then names the
    displacement too, which a change to it makes again. programs: each material's program by its tag, worked out once
    a pack and shared (moonlightipr_scene._pack)."""
    from .moonlightipr_materials import displacement
    programs = {} if programs is None else programs
    # (Those of faces left out of the render too: what stands beside them is displaced as it is with them there.)
    tags = set(face_tags.run(mesh['face_materials'])[0]) if mesh.get('face_materials') else face_tags.worn(mesh)
    distances = []
    read = b''
    for tag in sorted(tags):
        name = tag if tag in materials else ''
        held = materials.get(name)
        if name not in programs:
            programs[name] = displacement(held) if held else None
        program = programs[name]
        if program:
            read += displacement_inputs(held)
        if program:
            distances.append((material_index.get(tag, material_index['']), program))
    if not distances:
        return key, flags, payload
    faces = mesh['faces']
    if mesh.get('subdivision'):
        level = max(0, min(6, int(mesh.get('subdivision_level', 3))))
        triangles = 2 * sum(map(len, faces)) * 4 ** max(0, level - 1) if level else sum(len(f) - 2 for f in faces)
        # As cage_payload subdivides it, its quads within SUBDIVISION_QUADS.
        corner_count = sum(map(len, faces))
        while level > 0 and corner_count * 4 ** (level - 1) > SUBDIVISION_QUADS:
            level -= 1
    else:
        triangles = sum(len(f) - 2 for f in faces)
    if moonray_cap:
        # No finer than MoonRay dices it (rdla): at most mesh_resolution pieces along each of the cage's (or the polygons')
        # edges, 2 to the Subdivision Level unless the mesh says, however fine its screen error asks. Split to 2 pixels
        # an edge, a skin's pores and a jaw's outline came out sharp and strong where MoonRay's were soft (a tester's
        # DwaSkinMaterial head). A subdivided cage has its level's share already. Seas keep their own (ocean.py).
        try:
            resolution = float(mesh.get('mesh_resolution') or 2 ** int(mesh.get('subdivision_level', 3)))
        except (TypeError, ValueError):
            resolution = 8.0
        allowed = max(0, int(round(math.log2(max(1.0, resolution)))) - (level if mesh.get('subdivision') else 0))
        limit = allowed if limit is None else min(limit, allowed)
    near = distance_split(mesh, camera, width)
    # Its own budget (displaced_cap: DISPLACED_TRIANGLES unless many displaced meshes share TOTAL_DISPLACED_TRIANGLES).
    cap = DISPLACED_TRIANGLES if cap is None else max(1, int(cap))
    budget = cap
    if near is not None and moonray_cap:
        # Near and far alike (a head close up): split evenly, as far as its own budget allows (even_budget, the
        # scene's EVEN_TRIANGLES shared by such meshes; at least DISPLACED_TRIANGLES). Split by distance, the budget
        # bound the nearest part's split short of the rest's and a level's step showed across the cheek. Seas are split
        # by distance as before.
        spread = distance_spread(mesh, camera)
        if spread is not None and spread < DISTANCE_SPREAD:
            near = None
            budget = max(cap, int(even_budget or cap))
    levels = 0
    # As many times as its budget allows, and no more than its size on screen needs (limit, moonlightipr_detail).
    while levels < 8 and triangles * 4 ** (levels + 1) <= budget and (limit is None or levels < limit):
        levels += 1
    if near is not None:
        # Split by distance (form 'T'): as many levels as the budget allows the nearest of it, the farthest fewer.
        trailer = struct.pack('<I', 0x80000000 | (min(8, limit) if limit is not None else 8)) + struct.pack('<4fI', *near[0], near[1], cap) \
            + struct.pack('<2I', material_index.get(mesh.get('material', ''), material_index['']), len(distances))
    else:
        trailer = struct.pack('<3I', levels, material_index.get(mesh.get('material', ''), material_index['']), len(distances))
    for index, program in distances:
        trailer += struct.pack('<2I', index, len(program)) + b''.join(struct.pack('<I2fI', code, a, b, c) for code, a, b, c in program)
    # The key names what the displacement reads too (displacement_inputs), so that a new frame's tiles displace anew.
    return hashlib.blake2b(key + trailer + read, digest_size=8).digest(), flags | MESH_DISPLACE, payload + trailer


from .polygons import fan as _fan, corners as _corners, rules as _polygon_rules


from .rows import gather as _gather


def _numbers(rows, width):
    """Rows of width numbers each, flat: the array they were handed over in, where they were (scene_digest.flat)."""
    held = flat(rows)
    if held is not None and held[0].typecode == 'f' and len(held[0]) == width * len(rows):
        return held[0]
    return array('f', chain.from_iterable(rows))


def _finite(values):
    """Whether every number of a float array is finite: by the adapter, away from Python's lock, where it can; else a
    sum, which is finite only if every term is."""
    from .rows import finite
    held = finite(values)
    return held if held is not None else math.isfinite(sum(values))


def _by_corner(rows, corners):
    """Points (three numbers each) at each corner, flat. From the bytes they came in where they did: each point's
    twelve bytes joined, twice as fast as gathering the lists' numbers."""
    held = flat(rows)
    if held is not None and held[0].typecode == 'f' and len(held[0]) == 3 * len(rows):
        # By the adapter where it can: away from Python's lock (joined here, a car's meshes held Modo for seconds).
        from .rows import gather
        gathered = gather(held[0], 12, corners)
        if gathered is not None:
            return gathered
        data = held[0].tobytes()
        pieces = [data[i:i + 12] for i in range(0, len(data), 12)]
        result = array('f')
        result.frombytes(b''.join(map(pieces.__getitem__, corners)))
        return result
    return array('f', chain.from_iterable(map(rows.__getitem__, corners)))


def with_weights(mesh, available, slots):
    """The weight maps the materials read (Modo's Weight Map Texture, moonlightipr_materials), each as coordinates of its
    own, for each corner of each polygon: the weight first, then nothing."""
    for key in slots:
        if not key.startswith('@vmap:'):
            continue
        name = key[len('@vmap:'):]
        from . import curvature
        from .shader_tree_masks import RGB_SUFFIX
        bent_name, _, bent_part = name.rpartition(RGB_SUFFIX)
        if not bent_name or bent_part not in ('0', '1', '2'):
            bent_name, bent_part = name, '0'
        if curvature.parse(bent_name) is not None:
            # A CurvatureMap, worked out at each vertex (curvature.weights), one channel of its colour.
            try:
                available[key] = [(value, 0.0) for value in curvature.weights(mesh, bent_name, int(bent_part))]
            except (KeyError, IndexError, TypeError, ValueError):
                pass
            continue
        corners = (mesh.get('corner_attributes') or {}).get(name)
        points = (mesh.get('point_attributes') or {}).get(name)
        from .shader_tree_masks import RGB_SUFFIX
        base, _, part = name.rpartition(RGB_SUFFIX)
        if not corners and not points and base and part in ('0', '1', '2'):
            # One channel of a colour map (a graph's RGB Vertex Map node: shader_tree_masks.ipr_rows), as a weight.
            for source in ('corner_attributes', 'point_attributes'):
                held = (mesh.get(source) or {}).get(base)
                # A colour map, or any of three numbers (a primvar reader's vector, normal or point).
                if held and held.get('kind') != 'float' and held.get('values') and len(held['values'][0]) >= 3:
                    taken = {'kind': 'float', 'values': [[float(value[int(part)])] for value in held['values']]}
                    corners, points = (taken, None) if source == 'corner_attributes' else (None, taken)
                    break
        if corners and corners.get('kind') == 'float':
            values = _singles(corners['values'])
            available[key] = [(float(value[0]), 0.0) for value in corners['values']] if values is None else [(value, 0.0) for value in values]
        elif points and points.get('kind') == 'float':
            values = _singles(points['values'])
            if values is None:
                values = [float(value[0]) for value in points['values']]
            available[key] = [(values[point], 0.0) for face in mesh['faces'] for point in face]


def _singles(values):
    """A weight map's numbers as a list, where they came as a run (rows.Singles); else None."""
    from .rows import Singles
    return values.data.tolist() if isinstance(values, Singles) else None


def rest_points(mesh):
    """A mesh's rest positions (reference_points.NAME, MoonRay's ref_P), where they are not its points as they are; else
    None, the session taking its points as their own rest."""
    from .reference_points import NAME
    held = (mesh.get('point_attributes') or {}).get(NAME) or {}
    values = held.get('values') if isinstance(held, dict) else None
    if values is None or values is mesh['vertices'] or len(values) != len(mesh['vertices']):
        return None
    from .scene_digest import content
    return None if content(values) == content(mesh['vertices']) else values


def mesh_payload(mesh, material_index, slots, simplified=None, rest=False):
    """Triangulate one mesh; return (key, flags, payload, slot map), cached by the content of its lists. simplified,
    where given (moonlightipr_detail), makes it lighter first: about its triangles, within its error (simplify.py).

    slots maps coordinate keys to scene-wide slots; the mesh carries the sets it has, and the
    slot map says which of them serves each slot.
    """
    from .scene_digest import content
    from .moonlightipr_materials import UV_SLOTS
    vertices, faces = mesh['vertices'], mesh['faces']
    smooth = bool(mesh.get('smooth', True))
    # As in the RDLA path, authored normals apply only to smooth, unsubdivided meshes.
    normals = mesh.get('normals') if smooth and not mesh.get('subdivision') else None
    # A displaced mesh's corners' normals as given (welded): its hard edges, once the session has displaced it.
    hard = mesh.get('hard_keys') if smooth and not normals and not mesh.get('subdivision') and not simplified else None
    face_materials = mesh.get('face_materials')
    # With motion blur, where the vertices are when the shutter closes, if they move at all.
    closing = mesh.get('vertices_close')
    if closing is not None and (closing is vertices or closing == vertices):
        closing = None
    # Rest positions (MESH_HAS_REST), where a glitter material reads reference space: not for a mesh made lighter, whose
    # points are no longer its own.
    resting = rest_points(mesh) if rest and not simplified else None
    # '' names the primary UVs; other keys are coordinates the capture baked for one projection.
    available = dict(mesh.get('uv_sets') or {})
    if mesh.get('uvs'):
        available[''] = mesh['uvs']
    with_weights(mesh, available, slots)
    sets = sorted((slot, available[key]) for key, slot in slots.items() if available.get(key))
    # Keyed by content, so a mesh recaptured into new lists is not triangulated again.
    signature = (content(vertices), content(faces), content(normals) if normals else '',
                 content(face_materials) if face_materials is not None else '', smooth, content(resting) if resting is not None else '',
                 _dressed(face_materials, material_index),
                 tuple((slot, content(values)) for slot, values in sets), content(closing) if closing is not None else '',
                 (simplified['triangles'], round(simplified['error'], 6)) if simplified else None,
                 # How its n-gons are cut (polygons.rules, the MoonRay Source Override "N-gons triangulated cleanly").
                 _polygon_rules())
    if hard:
        signature += (('hard_keys', content(hard)),)
    cached = _packed.get(signature)
    if cached:
        return cached
    # A heavy mesh, or one made lighter, as the Scene cache kept it (cache_folder): simplifying and packing a car's 29
    # dense meshes took 35 s; a small one is packed sooner than read.
    lasting = bool(simplified) or len(faces) >= LASTING_FACES
    if lasting:
        from . import cache_folder
        held = cache_folder.kept('MoonLightIPR/meshes', ('mesh', PACKED_FORM, signature))
        if held is not None:
            _packed[signature] = held
            return held
    if face_materials is not None and len(face_materials) != len(faces):
        raise ValueError('Face materials must match the face count')
    made = None if simplified else _mesh_natively(mesh, normals, closing, resting, hard, face_materials, material_index, sets, smooth)
    if made is not None:
        slot_map = [-1] * UV_SLOTS
        for place, (slot, _) in enumerate(sets):
            slot_map[slot] = place
        _packed[signature] = (_keyed(*made), *made, struct.pack('<%di' % UV_SLOTS, *slot_map))
        if lasting:
            cache_folder.keep('MoonLightIPR/meshes', ('mesh', PACKED_FORM, signature), _packed[signature])
        return _packed[signature]
    held = flat(faces)
    if held is not None and held[0].typecode == 'i':
        # The corners as they were handed over; one below zero reads as too high a point, and is refused below.
        corners = array('I')
        corners.frombytes(held[0].tobytes())
    else:
        try:
            corners = array('I', chain.from_iterable(faces))
        except (TypeError, OverflowError):
            raise ValueError('Invalid face in ' + mesh['name'])
    # The faces' sizes from their counts where Modo handed them over (each face walked, they were made lists one by one,
    # Python's lock held), and the largest corner by the adapter.
    from .rows import counts as face_counts, most, iota
    sizes_held = face_counts(faces)
    widest = max(sizes_held) if sizes_held is not None and len(sizes_held) else max(map(len, faces))
    least = min(sizes_held) if sizes_held is not None and len(sizes_held) else min(map(len, faces))
    if least < 3 or most(corners) >= len(vertices):
        raise ValueError('Invalid face in ' + mesh['name'])
    # Modo's render cache gives triangles: then each corner is a triangle corner, as it is.
    triangles = widest == 3
    if normals and len(normals) != len(corners):
        raise ValueError('Face-varying normals must match the corner count')
    if hard and len(hard) != len(corners):
        hard = None
    quads = not triangles and least == widest == 4
    # Faces not all triangles cut by the geometry adapter in one call (polygons.triangulate): each triangle corner's
    # polygon corner, and each triangle's face. Cut here a face or a corner at a time where it cannot.
    cut = None
    if not triangles:
        from .polygons import triangulate
        cut = triangulate(vertices, faces, False)
    fan = None      # each triangle corner as an index into the polygon corners
    if cut is not None:
        fan = cut[0]
    elif normals or sets or hard:
        if triangles:
            fan = iota(len(corners))
        elif quads:
            fan = array('I', [o + k for o in range(0, len(corners), 4) for k in (0, 1, 2, 0, 2, 3)])
        else:
            # The same triangles as polygon by polygon, in one pass: each polygon's fan, moved to where its corners start.
            sizes = list(map(len, faces))
            # An n-gon ear-clipped as MoonRay does it (polygons.corners), the rest fanned.
            fan = array('I', [start + k for start, face in zip(accumulate([0] + sizes[:-1]), faces) for k in _corners(face, vertices)])
    if closing is not None and len(closing) != len(vertices):
        raise ValueError('Motion samples of %s must have equal vertex counts' % mesh['name'])
    moved, rested = array('f'), array('f')
    if resting is not None and len(resting) != len(vertices):
        resting = None
    if normals:
        # With per-corner normals every corner is its own vertex.
        indices = fan
        positions = _by_corner(vertices, corners)
        shading = _numbers(normals, 3)
        if closing is not None:
            moved = _by_corner(closing, corners)
        if resting is not None:
            rested = _by_corner(resting, corners)
    else:
        if closing is not None:
            moved = _numbers(closing, 3)
        if resting is not None:
            rested = _numbers(resting, 3)
        if triangles:
            indices = corners
        elif cut is not None and (picked := _gather(corners, 4, cut[0])) is not None:
            indices = picked
        elif quads:
            indices = array('I', [face[k] for face in faces for k in (0, 1, 2, 0, 2, 3)])
        else:
            indices = array('I', [face[k] for face in faces for k in _corners(face, vertices)])
        positions, shading = _numbers(vertices, 3), array('f')
    # A sum is finite only if every term is.
    if not all(_finite(values) for values in (positions, shading, moved, rested)):
        raise ValueError('Mesh %s contains a non-finite number' % mesh['name'])
    material_ids = array('I')
    if face_materials is not None:
        default = material_index['']
        per_face = face_tags.each(face_materials, lambda tag: material_index.get(tag, default), 'I')
        by_triangle = None
        if cut is not None:
            faces_of = array('I')
            faces_of.frombytes(cut[1].tobytes())
            by_triangle = _gather(per_face, 4, faces_of)
        material_ids = per_face if triangles else by_triangle if by_triangle is not None else             array('I', [index for tag, face in zip(face_materials, faces)
                                   for index in [material_index.get(tag, default)] * (len(face) - 2)])
    # Texture coordinates go per triangle corner, whichever way the vertices are shared.
    uvs, slot_map = [], [-1] * UV_SLOTS
    for slot, values in sets:
        if len(values) != len(corners):
            raise ValueError('Texture coordinates of %s must match its polygon corners' % mesh['name'])
        slot_map[slot] = len(uvs)
        laid = None if triangles or cut is None else _gather(_numbers(values, 2), 8, fan)
        uvs.append(_numbers(values, 2) if triangles else laid if laid is not None else array('f', chain.from_iterable(map(values.__getitem__, fan))))
        if len(uvs[-1]) != len(fan) * 2 or not _finite(uvs[-1]):
            raise ValueError('Mesh %s has invalid texture coordinates' % mesh['name'])
    if simplified:
        # Lighter, as far as it is small on screen: its normals the full mesh's (given where it had none and is smooth).
        from . import simplify
        made = simplify.arrays(positions, indices, shading if normals else None, moved if moved else None, uvs,
                               material_ids if face_materials is not None else None, smooth, simplified['triangles'], simplified['error'])
        if made is not None:
            positions, given, moved, indices, uvs, material_ids, _ = made
            if len(given):
                shading, normals = given, True
    # The corners' normals as given at each triangle corner (MESH_HARD_EDGES), as the texture coordinates are laid.
    keys = array('f')
    if hard and not simplified:
        laid = None if triangles or cut is None else _gather(_numbers(hard, 3), 12, fan)
        keys = _numbers(hard, 3) if triangles else laid if laid is not None else array('f', chain.from_iterable(map(hard.__getitem__, fan)))
        if len(keys) != len(indices) * 3 or not _finite(keys):
            keys = array('f')
    flags = ((MESH_HAS_NORMALS if normals else MESH_SMOOTH if smooth else 0) | (MESH_HAS_MATERIAL_IDS if face_materials is not None else 0)
             | (MESH_HAS_UVS if uvs else 0) | (MESH_MOVES if moved else 0) | (MESH_HAS_REST if rested else 0)
             | (MESH_HARD_EDGES if keys else 0))
    key, payload = _laid(flags, struct.pack('<2I', len(positions) // 3, len(indices) // 3), positions, shading, indices, material_ids,
                         *([struct.pack('<I', len(uvs))] + list(uvs) if uvs else []), moved, rested, keys)
    _packed[signature] = (key, flags, payload, struct.pack('<%di' % UV_SLOTS, *slot_map))
    if lasting:
        from . import cache_folder
        cache_folder.keep('MoonLightIPR/meshes', ('mesh', PACKED_FORM, signature), _packed[signature])
    return _packed[signature]


def linked_lights(scene, owner, tag, every):
    """The identities of the lights that reach a part of an object, by MoonRay's own order (rdla, lighting): the
    object's Light Links, else its material's, else Modo's group light links, which leave the environment on; None
    where nothing limits them."""
    held = (scene.get('production') or {}).get('objects', {}).get(owner) or {}
    if held.get('link_enabled'):
        return set(held.get('lights') or [])
    material = ((scene.get('materials') or {}).get(tag) or {}).get('rdl_layer_links') or {}
    if material.get('link_enabled'):
        return set(material.get('lights') or [])
    links = scene.get('native_light_links') or {}
    if any(links.values()):
        from .native_light_links import allowed
        return set(allowed(links, owner, tag, every)) | {'__environment__'}
    return None


def light_sets(scene, named, linked, instances, warnings):
    """The lights each instance is lit by, as a table of sets: a bit for the lighting environment, then one for each
    distant light and each other light, in the order they are packed. Set 0 is every light, which the GPU takes as
    such without looking. Each instance's set is written in its visibility word, above its eight bits.
    Returns (words a set, the sets)."""
    count = 1 + len(named['distant']) + len(named['local'])
    words = (count + 31) // 32
    every = set(named['distant']) | set(named['local'])
    surroundings = {'__environment__'} | {e.get('identity') for e in scene.get('environments', []) if e.get('identity')}
    table, index = [[0xffffffff] * words], {}
    # Each mesh's set worked out once for all its instances (they share its list of materials): worked out for every
    # instance, each walked every face's material, instances times faces for a scattered scene.
    sets = {}
    for place, owner, tags in linked:
        held = sets.get((owner, id(tags)))
        if held is None or held[0] is not tags:
            chosen = [linked_lights(scene, owner, tag, every) for tag in dict.fromkeys(tags)]
            if any(c != chosen[0] for c in chosen[1:]):
                warnings.append('MoonLightIPR lights all of %s as its first material is lit; its materials are linked to different '
                                'lights, which MoonRay shows.' % owner)
            allowed, key = chosen[0], None
            gone = sorted((allowed or set()) - every - surroundings)
            if gone:
                # A linked light not in the render (disabled or deleted): left out, as MoonRay leaves it (lighting).
                from .lighting import dropped_link_notice
                note = dropped_link_notice(owner, gone)
                if note not in warnings:
                    warnings.append(note)
            if allowed is not None:
                bits = ([0] if allowed & surroundings else []) + [1 + i for i, name in enumerate(named['distant']) if name in allowed]
                bits += [1 + len(named['distant']) + i for i, name in enumerate(named['local']) if name in allowed]
                key = tuple(bits)
                if key not in index:
                    row = [0] * words
                    for bit in bits:
                        row[bit >> 5] |= 1 << (bit & 31)
                    index[key] = len(table)
                    table.append(row)
            held = sets[(owner, id(tags))] = (tags, key)
        key = held[1]
        if key is None:
            continue
        record = bytearray(instances[place])
        seen = struct.unpack_from('<I', record, 12)[0] & 255
        struct.pack_into('<I', record, 12, seen | (index[key] << 8))
        instances[place] = bytes(record)
    return words, table


# The materials of the last scene packed, as compiled (the compiler's state after them, and their records), by what they
# were compiled from. A step of a camera drag changes none of it, and compiling every material again was two thirds of
# its packing: about 140 of 210 ms on a car of 25 materials (the user's drags, 2026-12-16), which held a followed drag to
# about seven steps a second. Lights and the rest add to the compiler after the materials, never changing what is there.
_MATERIALS_HELD = {}
_COMPILER_STATE = ('textures', 'slots', 'grids', 'layers', 'tiles', 'tile_runs', 'missing')


def _materials_compiled(compiler, materials, runtime, side, textures, width, material_index=None):
    """The materials' records by their places (material_index; by the order of their tags without), compiled into compiler; taken from the last pack
    where nothing they come from changed. A place that no material has holds the first's."""
    import json
    from .moonlightipr_textures import slots_back, slots_held, wanted_now
    order = sorted(materials) if material_index is None else sorted(materials, key=material_index.get)
    try:
        key = json.dumps([materials, str(runtime), side, textures, width, order if material_index is None else [[tag, material_index[tag]] for tag in order],
                          wanted_now(side) if side else None], sort_keys=True, default=str)
    except (TypeError, ValueError):
        key = None
    held = _MATERIALS_HELD.get('state') if key is not None and _MATERIALS_HELD.get('key') == key else None
    if held is not None:
        for name, value in held.items():
            setattr(compiler, name, _copied(value))
        slots_back(_MATERIALS_HELD['demand'])
        return list(_MATERIALS_HELD['records'])
    made = [compiler.material(materials[tag], tag or 'base material') for tag in order]
    records = made if material_index is None else [made[0]] * (material_index[order[-1]] + 1)
    if material_index is not None:
        for tag, record in zip(order, made):
            records[material_index[tag]] = record
    _MATERIALS_HELD.clear()
    if key is not None:
        _MATERIALS_HELD.update(key=key, records=list(records), demand=slots_held(),
                               state={name: _copied(getattr(compiler, name)) for name in _COMPILER_STATE})
    return records


def _copied(value):
    """A copy of a compiler container: its own dicts and lists, the records in them shared (they are not changed)."""
    if isinstance(value, dict):
        return {k: (list(v) if isinstance(v, list) else v) for k, v in value.items()}
    if isinstance(value, list):
        return list(value)
    return value


def pack(scene, width, height, environment=0.15, known=(), samples=256, denoise=True, runtime=None, placed=None):
    # Ocean nodes' tiles are made for the frame being packed (ocean.writing), with the kit's modo_ocean.dll.
    from . import ocean
    with ocean.writing(scene.get('time') or 0.0, runtime):
        # Their repeats fitted to the meshes they are on, where Fit to Mesh is on (ocean.fitted).
        # Displaced instances' scale in their mesh's points, as MoonRay and XPU2 have them, and a sea's own scale too
        # (a mesh wearing an Ocean node, no other): MoonLightIPR displaces in a mesh's own space (instance_scale).
        from . import instance_scale
        return _configured(ocean.fitted(instance_scale.baked(scene, single=True)), width, height, environment, known, samples, denoise, runtime, placed)


def lens_focus_tilt(camera, scene_scale=1.0):
    """A tilt-shift camera's plane of focus for the kernel (entities.camera_view gives a camera its lens_tilt): its
    normal is the view direction plus these much of the picture's right and up. The plane leans as MoonRay's
    TiltShiftCamera leans it (tools/port_tilt_shift.py): about a hinge line f / sin(tilt) from the view, on the side the
    tilt direction points to, its slope from the camera focus distance * sin(tilt) / f, f in the scene's units (a unit
    being scene_scale metres). [0, 0], square to the view, for any other camera and without depth of field."""
    if not (camera.get('dof') and camera.get('lens_tilt')):
        return [0.0, 0.0]
    focal = max(float(camera['focal_mm']), 1e-5) / 1000.0 / scene_scale
    slope = float(camera.get('focus_distance', 4)) * math.sin(math.radians(float(camera['lens_tilt']))) / focal
    turn = math.radians(float(camera.get('tilt_direction', 0.0)))
    tilt = [slope * math.sin(turn), -slope * math.cos(turn)]
    return tilt if all(math.isfinite(v) for v in tilt) else [0.0, 0.0]


def vintage_lens(camera):
    """A dwVintageCamera's lens for the session (entities.camera_view gives a camera its vintage), which traces it glass by glass
    (scene_loader.cpp, vintageLens): its settings, then those of each filter in front of it. A nought alone for any other camera.
    The scene is taken for metres whatever its scale, as MoonRay is told to for such a camera (rdla, scene_scale)."""
    held = camera.get('vintage')
    if not held:
        return struct.pack('<I', 0)
    numbers = lambda settings, *keys: [float(settings[key]) for key in keys]  # noqa: E731
    parts = [struct.pack('<Iif9f3I', 1, int(held['lens_model']), 1.0,
                         *numbers(held, 'dof_aperture', 'dof_focus_distance', 'lens_haze', 'lens_dust', 'iris_rotation',
                                  'vignette_compensation', 'hood_length', 'hood_rear_diameter', 'hood_front_diameter'),
                         bool(held['physical_exposure']), bool(held['lens_dispersion']), len(held['filters']))]
    for glass in held['filters']:
        parts.append(struct.pack('<9fiI', *numbers(glass, 'ring_diameter', 'mount_depth', 'diffusion', 'glass_thickness', 'glass_spacing',
                                                   'reflection_scale'), *[float(v) for v in glass['transmission']],
                                 int(glass['diffusion_profile']), bool(glass['ghosts'])))
    return b''.join(parts)


def frame_noise(scene, settings):
    """The frame's noise for the kernel: MoonRay's own seed from the frame's number and the stereo eye
    (RenderContext.cc getInitialSeed: (frame + 8429) x (2 (1193047 + eye + 6037) + 1)), which is never 0, so that an
    animation's frames have noise of their own. A snapshot without a frame is frame 0. MoonRay's render settings
    (Same Noise Every Frame among them) are MoonRay's: MoonLightIPR keeps its own simple controls."""
    try:
        frame = int(round(float(scene.get('frame') or 0)))
    except (TypeError, ValueError):
        frame = 0
    camera = scene.get('camera') or {}
    from . import stereo
    eye = stereo.VIEWS.get(stereo.view(camera, scene) or '', 0) if camera else 0
    if camera.get('dome_stereo'):
        eye = stereo.VIEWS.get(camera['dome_stereo'].get('eye'), 0)
    seed = ((frame + 8429) * (2 * (1193047 + eye + 6037) + 1)) & 0xffffffff
    return seed or 1


def camera_clip(camera):
    """A MoonRay camera item's near and far clipping planes (entities.camera_view gives it near and far), in the scene's
    units; 0, 0 for a camera that clips nothing (a Modo camera's view, as MoonLightIPR always drew it)."""
    near, far = (float(camera.get(key) or 0.0) for key in ('near', 'far'))
    near, far = (v if math.isfinite(v) and v > 0 else 0.0 for v in (near, far))
    return [near, far]


def dome_eye(camera):
    """A DomeMaster3D camera's stereo eye (entities.camera_view gives it dome_stereo): its signed offset across, by
    MoonRay's computeInterocularOffset (-half the interocular distance for the left eye), negated for a camera whose
    rays are flipped across (the kit flips its longitude), and the convergence distance. 0, 0 for none."""
    held = camera.get('dome_stereo')
    if not held or camera.get('projection') != 'spherical':
        return [0.0, 0.0]
    offset = (-0.5 if held.get('eye') == 'left' else 0.5) * float(held.get('interocular', 6.5))
    if held.get('flip_x'):
        offset = -offset
    parallax = float(held.get('convergence', 360.0))
    return [offset if math.isfinite(offset) else 0.0, parallax if math.isfinite(parallax) and parallax > 0 else 0.0]


def _configured(scene, width, height, environment=0.15, known=(), samples=256, denoise=True, runtime=None, placed=None):
    """Serialize a snapshot. Return (bytes, mesh keys, warnings).

    known holds the mesh keys the receiving session has already loaded; their data is left out.
    runtime is the MoonRay folder whose oiiotool converts textures; the default runtime if omitted.
    placed (moonlightipr_steps.Placed) is given what a drag's steps are laid over the scene by.
    """
    from .working_space import configuration as working_configuration
    from .textures import configuration as texture_configuration
    from . import conversions
    # The scene's textures are converted side by side, and all are done before the scene is handed to the session. Its
    # own name: called _pack as the function below is, it was replaced by it (2026-11-12 to 11-14), and each texture was
    # converted one after another, without the scene's colour settings.
    from .graph_bake import final as final_bakes
    # A Render's (its images at their full size): MoonShine graphs baked at a final render's sizes too (graph_bake.final).
    with working_configuration(scene.get('asset_settings', {})), texture_configuration(scene.get('asset_settings', {})), conversions.together(),             final_bakes(bool(scene.get('_full_textures'))):
        return _pack(scene, int(width), int(height), float(environment), set(known), int(samples), bool(denoise), runtime, placed)


def _head(scene, listed, width, height, samples, denoise, runtime, warnings):
    """What a scene says before its images: the picture, how far its light goes, and the camera, in the packed form (the session's readHead).
    Return (its parts, the camera, whether things move while the shutter is open, where the frame falls in that). A step of a drag says this
    much again and hardly anything else (moonlightipr_steps)."""
    from .working_space import TO_AP1, enabled as working_enabled
    # A stereo camera's eye: moved sideways, its film the other way (stereo.placed); the left for both eyes.
    from . import stereo
    camera = stereo.placed(scene['camera'], scene)
    if camera.get('vintage') and scene.get('_draft') == 2:
        # A draft's lines are a pinhole's. Drawn from where the lens's glass stands, they lie where its picture does.
        from .focus import through_glass
        camera = dict(through_glass(dict(scene, camera=camera, entities=listed))['camera'], vintage=None)
    projection = camera.get('projection', 'persp')
    if projection not in PROJECTIONS:
        raise ValueError('MoonLightIPR previews perspective, orthographic, fisheye and spherical cameras only')
    # The pixel aspect ratio (y over x), as MoonRay's perspective and orthographic cameras divide their window's height by
    # it (PerspectiveCamera / OrthographicCamera computeProjectionMatrix; 0 read as 1); its other cameras have none.
    pixel_aspect = float(camera.get('pixel_aspect', 1) or 1)
    if not (math.isfinite(pixel_aspect) and pixel_aspect > 0):
        pixel_aspect = 1.0
    if projection == 'ortho':
        # An orthographic camera's rays run side by side over a window this wide, in the scene's units, and as high as
        # the picture's shape over the pixel aspect ratio.
        width_across = float(camera.get('ortho_width', 1.0))
        if not width_across > 0:
            raise ValueError('Orthographic width must be positive')
        camera = dict(camera, projection_values=[width_across, pixel_aspect, 0.0, 0.0], dof=False)
    if camera['focal_mm'] <= 0 or camera['film_mm'] <= 0:
        raise ValueError('Camera focal length and film width must be positive')
    # How many metres a unit of the scene is: 1 for Modo's scenes, MoonRay's 0.01 for one brought in that set none.
    scene_scale = scene_scale_of(scene)
    # The part of the picture to render: left, top, right, bottom, as fractions. The rest is black.
    region = [float(v) for v in (scene.get('region') or camera.get('region') or [0, 0, 1, 1])]
    if len(region) != 4 or not all(math.isfinite(v) for v in region) or region[2] <= region[0] or region[3] <= region[1]:
        region = [0.0, 0.0, 1.0, 1.0]
    # MoonRay's lens: the f-stop gives its diameter from the focal length, in metres.
    lens = [0.0, 1.0, 0, 0.0]
    if camera.get('dof'):
        stop, focus = float(camera.get('f_stop', 4)), float(camera.get('focus_distance', 4))
        # Depth of field on with no aperture or focus distance (a MoonRay camera item's dof ticked, its aperture left at
        # 0): sharp, as MoonRay renders it. MoonLightIPR refused the whole scene for it (the wiring audit, 2026-12-07).
        if stop > 0 and focus > 0 and math.isfinite(stop) and math.isfinite(focus):
            blades = int(camera.get('iris_blades', 0))
            # The lens in units of the scene, a unit being scene_scale metres (ProjectiveCamera.cc), and a metre itself for a
            # dwVintageCamera (vintage_lens).
            unit_metres = 1.0 if camera.get('vintage') else scene_scale
            lens = [camera['focal_mm'] / stop / 2000 / unit_metres, focus, blades if blades >= 3 else 0, float(camera.get('iris_rotation', 0))]
    # A perspective camera's film offset moves the middle of the picture, in halves of the film's width, as MoonRay's
    # window does; other cameras keep theirs at the middle.
    film_shift = [0.0, 0.0]
    if projection == 'persp':
        half = float(camera['film_mm']) / 2.0
        film_shift = [float(v) / half for v in camera.get('film_offset', [0, 0])]
    elif projection == 'ortho' and any(camera.get('film_offset', [0, 0])):
        # An orthographic camera's film offset slides its window, in the scene's units, as MoonRay's does. Its rays
        # stay side by side, so the eye moves instead, along the camera's own right and up (it was left out, and an
        # offset Modo orthographic camera's picture sat away from where Modo's is: a report).
        # Up the window, by the offset over the pixel aspect ratio, as MoonRay's window is placed.
        offset = [float(camera['film_offset'][0]), float(camera['film_offset'][1]) / pixel_aspect]

        def slid(matrix):
            matrix = [float(v) for v in matrix]
            right, up = unit(matrix[0:3]), unit(matrix[4:7])
            matrix[12:15] = [t + r * offset[0] + u * offset[1] for t, r, u in zip(matrix[12:15], right, up)]
            return matrix
        camera = dict(camera, **{key: slid(camera[key]) for key in ('matrix', 'matrix_close') if camera.get(key)})
    elif any(camera.get('film_offset', [0, 0])):
        warnings.append('MoonLightIPR ignores the film offset of a fisheye or spherical camera.')
    if projection == 'persp' and pixel_aspect != 1.0:
        # The pixel aspect ratio shortens the window alone, as wide as before (MoonRay's PerspectiveCamera divides its
        # window's height by it): the session's camera takes it beside its field of view (Renderer cameraFrame,
        # projectionValues[1], as an orthographic camera's). Dividing the field of view by it narrowed the picture both
        # ways, a zoom (soak cameras, 2026-12-01, frame p_off_pixel_aspect).
        camera = dict(camera, projection_values=[0.0, pixel_aspect, 0.0, 0.0])
    tall = 1.0

    def placed(matrix, focal):
        """Eye, target, up and vertical field of view. The camera looks down its local -Z axis;
        MoonRay's field of view is horizontal (the pixel aspect ratio is the session's, above)."""
        matrix = finite(matrix)
        eye = matrix[12:15]
        return (eye + [e - z for e, z in zip(eye, unit(matrix[8:11]))] + unit(matrix[4:7])
                + [math.degrees(2 * math.atan(camera['film_mm'] / (2 * focal) * height / width / tall))])
    pose = placed(camera.get('matrix', IDENTITY), camera['focal_mm'])
    # A snapshot captured with motion blur says where everything is when the shutter opens, and
    # again, under keys ending in _close, when it closes.
    motion = bool(scene.get('motion_steps'))
    if motion and camera.get('focal_mm_close', camera['focal_mm']) <= 0:
        raise ValueError('Camera focal length must be positive at both shutter endpoints')
    from .presence_shadows import render_values as presence_render_values
    settings = presence_render_values(scene)
    # The scene's bounces as MoonRay takes them (render settings, 0 to 64). Held to 8 before, a scene asking for more lost
    # light trapped between surfaces: water drops on a can, whose light goes in, off the label and out, came out black
    # where MoonRay's 16 Total bounces carried them through (the user, 2026-12-05, the Dose scene).
    depths = [int(settings[key]) for key in ('max_depth', 'max_diffuse_depth', 'max_glossy_depth', 'max_volume_depth')]
    # Form 'f': Mirror / Refraction bounces too (max_mirror_depth), for smooth glass past Total bounces
    # (native.mirror_outside_total), at most 16 as XPU2 takes.
    depths.append(min(16, int(settings.get('max_mirror_depth', 4))))
    # Material colours are worked out in Rec.709; the session takes them to the working space.
    working = working_enabled()
    # The letter after MLS says which form of scene this is; the session refuses any other than its own.
    # A tilt-shift camera's tilted lens (entities.camera_view, lens_focus_tilt): its plane of focus leans as MoonRay's
    # TiltShiftCamera leans it (tools/port_tilt_shift.py).
    focus_tilt = lens_focus_tilt(camera, scene_scale) if projection == 'persp' else [0.0, 0.0]
    from .denoising import keeps_flakes
    # Form 'Z': a material may be a shadow catcher (moonlightipr_materials, MATERIAL_SHADOW_CATCHER). Form 'b': each
    # mesh's slot map is 64 long (moonlightipr_materials.UV_SLOTS), where it was 8, then 32 (form 'a'). Form 'c': a material
    # may have MoonRay's glitter (moonlightipr_materials, MATERIAL_GLITTER). Form 'd': a fog says how it is lit
    # (moonlightipr_volumes.switches).
    # Form 'g': a MoonRay camera item's clipping planes and a DomeMaster3D camera's eye, and the frame's noise
    # (camera_clip, dome_eye, frame_noise).
    # Form 'h': a material may have a back material, MoonRay's DwaTwoSidedMaterial (moonlightipr_layered.two_sided).
    # Form 'k': the render booleans' cuts (render_booleans.description), after the light sets.
    # Form 'o': a dwVintageCamera's lens (vintage_lens), after the bokeh image. Form 'p': each placement's moments between
    # the shutter's ends (moments), after where it stands at the frame.
    parts = [b'MLSp',struct.pack('<9I', width, height, *depths, samples, (SCENE_DENOISE if denoise else 0)
                                  | (SCENE_WORKING_SPACE if working else 0) | (SCENE_MOTION if motion else 0)
                                  # See-through surfaces cast whole shadows unless the scene asks for lighter ones, as in MoonRay.
                                  | (SCENE_PRESENCE_SHADOWS if settings.get('enable_presence_shadows') else 0)
                                  # A playblast's frame: every sample, as fast as the graphics card can.
                                  | (SCENE_FLAT_OUT if scene.get('_flat_out') else 0)
                                  | (SCENE_KEEP_FLAKES if denoise and keeps_flakes(scene) else 0)
                                  | (SCENE_DRAG if scene.get('_drag') else 0)
                                  | (SCENE_GLOW if scene.get('_following') else 0)),
             # The scene's sample clamp, and from which bounce it holds, the subsurface scatterings a path may have and the roughness
             # clamp (form 'Q'); then how each further bounce in fog counts for less (form 'G').
             # Its own Sample Clamp, Clamp From Bounce and Roughness Clamp (scene_setup): MoonRay's stay MoonRay's. A scene
             # read without them (a test's) takes MoonRay's clamps and clamps from bounce 1.
             struct.pack('<fIIf', float(scene.get('_moonlightipr_sample_clamp', path_clamp(settings))),
                         int(scene.get('_moonlightipr_clamp_depth', 1)), int(settings['max_subsurface_per_path']),
                         float(scene.get('_moonlightipr_roughness_clamp', settings.get('roughness_clamping_factor', 0.0)) or 0.0)),
             struct.pack('<3f', *(float(settings[key]) for key in ('volume_attenuation_factor', 'volume_contribution_factor',
                                                                  'volume_phase_attenuation_factor'))),
             struct.pack('<9f', *(v for row in (TO_AP1 if working else [[1, 0, 0], [0, 1, 0], [0, 0, 1]]) for v in row)),
             struct.pack('<10f', *pose), struct.pack('<2fIf', *lens),
             struct.pack('<I4f', PROJECTIONS[projection], *[float(v) for v in (camera.get('projection_values') or [0, 0, 0, 0])]),
             # Draft: 1 draws what is outside the region as lines, 2 the whole picture.
             struct.pack('<4fI', *region, int(scene.get('_draft') or 0)),
             # The film offset (form 'H'), and the tilt of the plane of focus (form 'Y').
             struct.pack('<2f', *film_shift), struct.pack('<2f', *focus_tilt),
             # A MoonRay camera item's clipping planes and a DomeMaster3D camera's stereo eye (form 'g').
             struct.pack('<4f', *camera_clip(camera), *dome_eye(camera)),
             # The frame's noise (form 'g', frame_noise).
             struct.pack('<I', frame_noise(scene, settings)),
             # A SphericalCamera's Inside Out with an offset radius (form 'i'): each ray starts that far out along its way
             # and is turned back (SphericalCamera::createRayImpl).
             struct.pack('<fI', float(camera.get('inside_out_radius', 0.0) or 0.0), 1 if camera.get('inside_out_radius') else 0)]
    # A DomeMaster3D camera's interocular distance map (form 'i'): its size, then its red channel, top row first; 0 none.
    import subprocess
    separation = None
    held = camera.get('dome_stereo') or {}
    if held.get('separation_map') and dome_eye(camera)[0]:
        try:
            separation = separation_values(held['separation_map'], runtime)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            warnings.append('MoonLightIPR draws the eye without its interocular distance map (%s).' % exc)
    parts.append(struct.pack('<I', SEPARATION_SIZE if separation else 0))
    if separation:
        parts.append(struct.pack('<%df' % len(separation), *separation))
    # A bokeh image: its size and its brightnesses, top row first (form 'B'); 0 for none.
    import subprocess
    bokeh = None
    if camera.get('dof') and camera.get('bokeh_image'):
        try:
            bokeh = bokeh_values(camera['bokeh_image'], runtime)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            warnings.append('MoonLightIPR draws the lens without its bokeh image (%s).' % exc)
    parts.append(struct.pack('<I', BOKEH_SIZE if bokeh else 0))
    if bokeh:
        parts.append(struct.pack('<%df' % len(bokeh), *bokeh))
    parts.append(vintage_lens(camera))
    # Where the frame falls in the shutter (0 its opening, 1 its closing), and each moving placement there as well
    # (at_frame, form 'U'): the session shows the frame itself at the moment it holds without motion blur, and blends each
    # half of the shutter from it. Blended between the ends alone, a car's wheels, turning a third of a turn while the
    # shutter was open, came out half their size, and their spokes beside them.
    steps = scene.get('motion_steps') or []
    frame_moment = 0.5
    if len(steps) == 2 and float(steps[1]) > float(steps[0]):
        frame_moment = min(1.0, max(0.0, -float(steps[0]) / (float(steps[1]) - float(steps[0]))))

    if motion:
        parts.append(struct.pack('<10f', *placed(camera.get('matrix_close', camera.get('matrix', IDENTITY)),
                                                 camera.get('focal_mm_close', camera['focal_mm']))))
        parts.append(struct.pack('<f', frame_moment))
    return parts, camera, motion, frame_moment


def _pack(scene, width, height, environment, known, samples, denoise, runtime, placed=None):
    from . import geometry, options
    if scene.get('_draft') == 2:
        # A draft's lines are as clean after a few passes as after hundreds, and there is nothing in them to denoise.
        # Fewer still while a drag is being followed, which wants pictures more than clean ones.
        samples, denoise = min(samples, int(scene.get('_draft_samples') or 12)), False
    from .moonlightipr_materials import Compiler
    if not 16 <= width <= 16384 or not 16 <= height <= 16384:
        raise ValueError('Image dimensions must be between 16 and 16384')
    if samples < 1:
        raise ValueError('MoonLightIPR needs at least one sample')
    # N-gons cut by the MoonRay Source Override's rules or MoonRay's own (native.ngon_ears), read once for the pack.
    from . import native, polygons
    polygons.follow(native.ngon_ears())
    from . import left_out
    warnings = left_out.moonlightipr(scene)
    # Which lights light an object is drawn (light_sets); whose shadows fall where is still MoonRay's to work out.
    if any(held.get('shadow_exclude') or held.get('shadow_receivers')
           for held in (scene.get('production') or {}).get('objects', {}).values() if isinstance(held, dict)):
        warnings.append('MoonLightIPR casts every shadow alike: the shadows objects are set not to cast, and those set not to fall on '
                        'other objects, show in MoonRay only.')
    if any(isinstance(held, dict) and held.get('sss_trace_set') for held in (scene.get('materials') or {}).values()):
        warnings.append('MoonLightIPR does not join neighbouring objects in subsurface light: a material\'s subsurface neighbours show in MoonRay only.')
    # MoonRay's own items arrive beside the Modo ones; draw those that have a counterpart here.
    from .entities import preview as preview_entities, replaces_environment
    if replaces_environment(scene):
        environment = 0.0   # the preview environment light goes too
    # The MoonRay items as the scene has them, before they are made into what MoonLightIPR draws: a material's volume
    # item is looked up among them.
    from .entities import checked as checked_entities
    listed = checked_entities(scene)
    scene = preview_entities(scene, warnings)
    parts, camera, motion, frame_moment = _head(scene, listed, width, height, samples, denoise, runtime, warnings)

    def at_frame(opening, ending, frame):
        """A placement at the frame, packed: where it was read there, else on the line between its ends."""
        if frame is not None:
            return struct.pack('<12f', *transform(frame))
        return struct.pack('<12f', *[a + (b - a) * frame_moment for a, b in zip(transform(opening), transform(ending))])

    def moments(held):
        """A placement's moments from the shutter's opening to its closing (motion_steps), packed: how many, and each; none
        where its ends and the frame tell its way."""
        return struct.pack('<I', len(held or ())) + b''.join(struct.pack('<12f', *transform(m)) for m in held or ())
    materials = dict(scene.get('materials', {}))
    materials.setdefault('', {'color': [.5, .5, .5], 'roughness': .4, 'metallic': 0})
    from .clay import material as clay_material
    clay = clay_material(scene.get('_clay_preview'))
    if clay:
        materials = {tag: clay for tag in materials}
    # A material filled with a MoonRay volume item (rdla.material_volume): the volume alone is drawn as the fog it is
    # when it is even all through (entities.even_fog), as a MoonRay box or sphere of fog is; otherwise its meshes are
    # left out. A surface filled with fog shows its surface.
    from .rdla import material_volume
    from .entities import even_fog
    alone = set()
    for tag, held in list(materials.items()):
        name, only = material_volume(held)
        if not name:
            continue
        fog = even_fog(listed, name)
        if only and fog is not None:
            materials[tag] = {'color': [0.0, 0.0, 0.0], 'roughness': 1.0, 'metallic': 0, '_volume': fog}
            if any(name in (e['name'], e['identity']) and e.get('bindings') for e in listed):
                warnings.append('MoonLightIPR shows the fog %s even all through, without the maps wired into it; MoonRay renders them.' % (held.get('name') or name))
        elif only:
            alone.add(tag)
        else:
            warnings.append('MoonLightIPR shows %s without the fog MoonRay fills it with.' % (held.get('name') or tag))
    # VDB volumes: each a unit cube over its grid, in a material that is the fog.
    from .moonlightipr_volumes import fogs as vdb_fogs
    # With the MoonRay items as the scene had them (listed): preview_entities made them into what is drawn and let the
    # list go, and an iridescent cloud's fog is its item's (moonlightipr_volumes.clouds).
    fogs = vdb_fogs(dict(scene, entities=listed), runtime, warnings)
    for _, tag, fog in fogs:
        materials[tag] = fog
    materials = solid_regions(scene.get('meshes', []), materials)
    # MoonRay's DwaTwoSidedMaterial: its back material a material of its own, which the kernel gives the back of a face.
    from .moonlightipr_layered import two_sided
    backs = two_sided(materials)
    materials = absent(scene.get('meshes', []), materials)
    # Where each is in the table the session is sent: in a preview, where it was put first (text_numbers.places). By their order alone, a material
    # given to a cube moved the others along, and every mesh of a car, which has its faces' materials by their places, was sent and built again: 4 s.
    from .text_numbers import places
    material_index = dict(zip(sorted(materials), places(scene, 'moonlightipr materials', sorted(materials))))
    for tag, back in backs.items():
        materials[tag] = dict(materials[tag], _back_index=material_index[back])
    # A Render's images at their full size, realtime's no larger than MAX_TEXTURE_SIDE (moonlightipr_materials).
    from .moonlightipr_materials import MAX_TEXTURE_SIDE
    # The Texture Manager's sizes (moonlightipr_textures): an image's own, or the scene's default, past the cap.
    from .moonlightipr_textures import chooser
    realtime_side = 0 if scene.get('_full_textures') else MAX_TEXTURE_SIDE
    compiler = Compiler(runtime, realtime_side, chooser(scene.get('_moonlightipr_textures'), width, realtime_side))
    # Materials' Double Sided decides only with Double Sided Always off (rdla.sidedness_followed).
    from .rdla import sidedness_followed
    compiler.sidedness = sidedness_followed(scene)
    # Overlapping dielectrics (dielectrics.py): the priorities while Render Settings has them on, none otherwise.
    from . import dielectrics
    from .native import dielectrics as dielectrics_override
    if not (dielectrics.on(scene.get('render_settings')) and dielectrics_override()):
        materials = {tag: ({k: v for k, v in m.items() if k != dielectrics.KEY} if isinstance(m, dict) and m.get(dielectrics.KEY) else m)
                     for tag, m in materials.items()}
    records = _materials_compiled(compiler, materials, runtime, realtime_side, scene.get('_moonlightipr_textures'), width, material_index)
    # Lights now, since a filter's ramp or a light's picture adds to the images.
    # Where each light is when the shutter closes: lights move as the camera and the meshes do.
    closing = {'distant': [], 'local': []}
    named = {'distant': [], 'local': []}
    distant, local = lights(scene, warnings, environment, compiler, closing, named)
    own, lamps, standing = len(local), set(), set()     # (for a drag's steps: moonlightipr_steps.Placed)
    # Each instance's object and materials, for the lights that reach it (light_sets), by its place among the instances.
    linked = []
    boolean_names = {}  # render booleans: each mesh's instances by name (form 'k')
    # Images first: the session reads them before the layers and lights that name them.
    parts += [struct.pack('<I', len(compiler.textures))] + list(compiler.textures)
    parts += [struct.pack('<I', len(compiler.grids))] + list(compiler.grids)
    parts += [struct.pack('<I', len(records))] + records
    parts += [struct.pack('<I', len(compiler.layers))] + compiler.layers
    parts.append(struct.pack('<I%di' % len(compiler.tiles), len(compiler.tiles), *compiler.tiles))
    warnings += compiler.warnings()

    parts += environment_section(scene, environment, warnings, runtime)
    objects = scene.get('production', {}).get('objects', {})

    used, meshes, instances, order = set(), [], [], {}
    # The items something in Modo bends (pose_steps.bent), where the session takes their poses, and the keys their meshes were packed under.
    bending, packed_under = set(scene.get('_posed') or ()), set()
    from .pose_steps import item_of
    # (Not an empty cut face's placeholder, there for the scene text's sessions alone: render_booleans._slots.)
    drawn = [m for m in geometry.render_meshes(scene.get('meshes', [])) if not m.get('boolean_empty')] + [fog for fog, _, _ in fogs]
    # How finely each subdivided and displaced mesh is cut: by its size on screen, coarser while the scene is being
    # edited (its _geometry_detail, from the preview window), never finer than Modo's level or the budget.
    from . import moonlightipr_detail
    from .moonlightipr_materials import displacement as displacement_program

    # Whether each material displaces, worked out once a pack: asked mesh by mesh, a car's 320 meshes worked out its
    # 25 materials' programs 456 times (about 20 ms of each step of a drag).
    displacing = {}

    def displaces(mesh):
        for tag in face_tags.worn(mesh):
            name = tag if tag in materials else ''
            if name not in displacing:
                held = materials.get(name)
                displacing[name] = displacement_program(held) if held else None
            if displacing[name]:
                return True
        return False
    global LAST_REFINABLE
    # Following the scene, its meshes are cut from a camera held through its edits (_detail_keep, the preview window):
    # cut from the camera itself, a move of it simplified and packed dense meshes anew (a car's 26 s, Modo held meanwhile).
    cutting = moonlightipr_detail.held_dicing(camera, drawn, bool(scene.get('_detail_keep'))) if scene.get('_geometry_detail') else camera
    # Instanced meshes cut where they are seas alone (moonlightipr_detail.plan, ocean.wears_ocean).
    from .ocean import ocean_tags, wears_ocean
    seas = ocean_tags(materials)
    cuts, LAST_REFINABLE = moonlightipr_detail.plan(drawn, cutting, width, scene.get('_geometry_detail', 'fine'), displaces,
                                                    lambda mesh: wears_ocean(mesh, materials, seas))
    # Realtime's seas (wears_ocean) cut fine from the first, from the camera held since the preview came on
    # (moonlightipr_detail.held_sea), and split by their distance from it (below): a sea is displaced once while
    # realtime follows the scene. Split from the camera itself, each move of the view gave a sea a new key and the session
    # displaced it again (the dragon test scene: five times in a minute's moves). Their own plan ('sea'), so that its
    # held levels are not the other meshes'. A draft keeps its own coarse cut; other meshes are cut as before.
    sea_cameras = {}
    if scene.get('_geometry_detail') and not scene.get('_draft') and camera and seas:
        for mesh in drawn:
            if wears_ocean(mesh, materials, seas):
                held = sea_cameras[id(mesh)] = moonlightipr_detail.held_sea(camera, mesh)
                cuts.update(moonlightipr_detail.plan([mesh], held, width, 'sea', displaces, lambda mesh: True)[0])
    # The dense meshes made lighter side by side first (the adapter lets Python go meanwhile): the loop below then finds
    # them packed (a car's 30 dense meshes, 22 s one after another).
    dense = [(mesh, cuts[id(mesh)]['simplify']) for mesh in drawn
             if mesh['faces'] and not mesh.get('subdivision') and (cuts.get(id(mesh)) or {}).get('simplify')]
    if len(dense) > 1:
        import os
        from concurrent.futures import ThreadPoolExecutor

        def ahead(pair):
            try:
                mesh_payload(pair[0], material_index, compiler.slots, pair[1])
            except Exception:
                pass    # Said again, and stopped on, when the loop comes to it.
        with ThreadPoolExecutor(max_workers=min(len(dense), os.cpu_count() or 4)) as pool:
            list(pool.map(ahead, dense))
    # Rest positions go with the meshes whose material reads its surface in reference space (reference_points.tags).
    from . import reference_points
    resting = reference_points.tags(materials)
    # Displaced meshes cut by the screen as MoonRay cuts them (rdla, displacement_budget): their resolution from the
    # budget they share, within Modo's Minimum Edge Length; split no finer than it (displaced, moonray_cap). Uniform
    # tessellation keeps the level's.
    from . import displacement_budget, options
    sea_worn = lambda mesh: wears_ocean(mesh, materials, seas)
    screen_shared = displacement_budget.shared_resolution(drawn, displaces, sea_worn)         if options.render_values(scene.get('render_settings', {}))['displacement_tessellation'] else None
    min_edge = float(scene.get('displacement_min_edge') or 0.0)
    # The budget each displaced mesh split evenly may have (displaced): EVEN_TRIANGLES shared by the displaced meshes
    # that are not seas (which of them are split evenly is told mesh by mesh).
    displaced_count = sum(1 for mesh in drawn if mesh.get('faces') and not sea_worn(mesh) and displaces(mesh))
    even_budget = EVEN_TRIANGLES // max(1, displaced_count)
    # And each one's own, the total over them all bounded (displaced_cap).
    cap = displaced_cap(displaced_count)
    for mesh in drawn:
        if not mesh['faces']:
            continue
        cut, sea_camera = cuts.get(id(mesh)), sea_cameras.get(id(mesh))
        if seas and sea_worn(mesh):
            standing.add(mesh.get('identity'))      # (its scale is in its points: instance_scale)
        if cut is not None and mesh.get('subdivision'):
            mesh = dict(mesh, subdivision_level=cut['subdivision'])
        if screen_shared and displacement_budget.screen_cut(mesh, displaces, sea_worn):
            mesh = dict(mesh, mesh_resolution=displacement_budget.adaptive_resolution(
                mesh, 2 ** int(mesh.get('subdivision_level', 3)), screen_shared, min_edge))
            if mesh.get('subdivision') and (cut is None or cut['subdivision'] >= int(mesh.get('subdivision_level', 3))):
                mesh = smoother_cage(mesh, scene.get('camera'), even_budget, cap)
        if not mesh.get('subdivision') and mesh['faces'] and displaces(mesh) and not sea_worn(mesh) \
                and scene.get('displacement_smooth', True) and mesh.get('smooth', True):
            # Modo's Smooth Positions, as MoonRay is handed it (rdla, smooth_positions): the cage split onto Modo's
            # smooth surface, then split by the session as many times less finely. Split from its flat faces, a coarse
            # cage's facets showed through its relief.
            from . import smooth_positions
            held_cut = mesh.get('mesh_resolution') or 2 ** int(mesh.get('subdivision_level', 3))
            split = smooth_positions.splits(mesh, held_cut)
            if split > 1:
                mesh = dict(smooth_positions.refine(mesh, split), mesh_resolution=smooth_positions.resolution(held_cut, split))
                if cut is not None:
                    cut = dict(cut, splits=max(0, cut['splits'] - int(round(math.log2(split)))))
        if face_tags.worn(mesh) <= alone:
            # A fog that is not even all through (a VDB's, or one with ramps), which MoonLightIPR draws in VDB items only.
            warnings.append('MoonLightIPR leaves out %s, whose fog is not even all through; MoonRay renders it.' % mesh['name'])
            continue
        if mesh.get('subdivision'):
            if mesh.get('vertices_close') is not None and mesh['vertices_close'] != mesh['vertices']:
                warnings.append('MoonLightIPR shows subdivision mesh %s without its change of shape during the shutter.' % mesh['name'])
            key, flags, payload, slot_map = cage_payload(mesh, material_index, compiler.slots, warnings)
        else:
            if (mesh.get('normals') or not mesh.get('smooth', True)) and displaces(mesh):
                mesh = welded(mesh)
            key, flags, payload, slot_map = mesh_payload(mesh, material_index, compiler.slots, cut.get('simplify') if cut else None,
                                                         rest=reference_points.on(mesh, resting, materials))
        # A draft splits a sea (wears_ocean) by its distance from the camera its meshes are cut from, held through its
        # edits (_draft, moonlightipr_detail.held_dicing): split from the camera itself, each step of a camera drag gave
        # the sea a new key, and the session displaced it again (2.4 s a step on the dragon test scene). Realtime splits
        # it from the camera held since it came on (sea_cameras, above). Other displaced meshes and renders split from
        # the camera as before.
        key, flags, payload = displaced(mesh, key, flags, payload, materials, material_index, warnings, cut['splits'] if cut else None,
                                        cutting if scene.get('_draft') and wears_ocean(mesh, materials, seas)
                                        else sea_camera if sea_camera is not None else scene.get('camera'), width,
                                        not wears_ocean(mesh, materials, seas), even_budget,
                                        None if wears_ocean(mesh, materials, seas) else cap, programs=displacing)
        if bending and item_of(mesh) in bending and not flags & (MESH_MOVES | MESH_HAS_REST) and not (cut and cut.get('simplify')) \
                and mesh.get('identity') not in standing and (not flags & MESH_DISPLACE or straight_out(mesh, displacing, materials)
                                                              and not wears_ocean(mesh, materials, seas)):
            packed_under.add(key)
            key, flags = hashlib.blake2b(key + b'bent', digest_size=8).digest(), flags | MESH_BENT
        if key not in order:
            order[key] = len(meshes)
            # Send the data once per session; later scenes refer to it by key.
            meshes.append((key + struct.pack('<I', flags | MESH_HAS_DATA) + slot_map, payload) if key not in known
                          else (key + struct.pack('<I', flags) + slot_map,))
        used.add(key)
        if flags & MESH_BENT and placed is not None:
            placed.bends[mesh.get('identity')] = order[key], bool(flags & MESH_HAS_NORMALS)
        material = material_index.get(mesh.get('material', ''), material_index[''])
        # A mesh light is its object's own surface, so the object says which light it is.
        light = -1
        owner = objects.get(mesh.get('source_item') or str(mesh.get('identity', '')).split('|')[0], {})
        if owner.get('mesh_light'):
            # Set in Object controls, or by a MoonRay mesh light item that names this mesh.
            record = emitter(mesh, owner, warnings)
            if record:
                light = len(local)
                local.append(record)
                lamps.add(mesh.get('identity'))
                named['local'].append(mesh.get('source_item') or str(mesh.get('identity', '')).split('|')[0])
                # A mesh light is held where it is during the shutter.
                closing['local'].append([0.0] * 12)
        opening = mesh['instances'] if 'instances' in mesh else [mesh.get('matrix', IDENTITY)]
        ending = (mesh.get('instances_close') or opening) if 'instances' in mesh else [mesh.get('matrix_close', opening[0])]
        if len(ending) != len(opening):
            raise ValueError('Instance shutter transforms of %s must match' % mesh['name'])
        # Where each placement stands at the frame, where it was read there (motion.apply_motion).
        framing = mesh.get('instances_frame') if 'instances' in mesh else ([mesh['matrix_frame']] if mesh.get('matrix_frame') else None)
        if framing is not None and len(framing) != len(opening):
            framing = None
        # And its moments between the shutter's ends, where those do not tell its way.
        stepped = (mesh.get('instances_steps') if 'instances' in mesh else [mesh.get('matrix_steps')]) or [None] * len(opening)
        # A fog's box is found by every ray, and so is a mesh light, which is the light itself.
        seen = 255 if light >= 0 or mesh.get('volume') else seen_by(mesh)
        # An instancer's placements (MoonRay's RdlInstancerGeometry, rdla): its object space is the mesh's own node_xform's,
        # not the placement's, which MoonRay's glitter in object space reads (the top bit, form 'c').
        if 'instances' in mesh:
            seen |= INSTANCE_FROM_INSTANCER
        # Each placement's own number, which a Variation Texture by Particle reads (occlusion.particles), else 0.
        variation = mesh.get('instance_variation') or []
        if len(variation) != len(opening):
            variation = [0.0] * len(opening)
        worn = face_tags.rendered(mesh)
        for index, (placement, later, number) in enumerate(zip(opening, ending, variation)):
            boolean_names.setdefault(mesh.get('identity'), []).append('i%d' % len(instances))
            linked.append((len(instances), mesh.get('source_item') or str(mesh.get('identity', '')).split('|')[0], worn))
            instances.append(struct.pack(INSTANCE, order[key], material, light, seen, float(number), *transform(placement))
                             + (struct.pack('<12f', *transform(later)) + at_frame(placement, later, framing[index] if framing else None)
                                + moments(stepped[index]) if motion else b''))
    # A Modo Mesh Light whose Visible to Camera is on is seen where its Prototype's shape stands: the engine shows a mesh
    # light where a camera ray meets its surface, and this light's surface is in no layer (MoonRay keeps a MeshLight's
    # geometry out of it), so it is a surface of its own that camera rays alone find, hiding nothing else (1: the
    # camera's rays, as seen_by counts them).
    from .entities import seen_by_camera
    light_controls = scene.get('production', {}).get('lights', {})
    for index, light in enumerate(scene.get('lights', [])):
        identity = light.get('identity', str(index))
        kind = light_controls.get(identity, {}).get('kind') or light['kind']
        if kind != 'MeshLight' or not light.get('shape') or not seen_by_camera(scene, light) or identity not in named['local']:
            continue
        shape = light['shape']
        surface = {'name': light.get('name', ''), 'identity': identity, 'vertices': shape['vertices'], 'faces': shape['faces'],
                   'matrix': shape['matrix'], 'smooth': False, 'material': ''}
        key, flags, payload, slot_map = mesh_payload(surface, material_index, compiler.slots)
        if key not in order:
            order[key] = len(meshes)
            meshes.append((key + struct.pack('<I', flags | MESH_HAS_DATA) + slot_map, payload) if key not in known
                          else (key + struct.pack('<I', flags) + slot_map,))
        used.add(key)
        placement = transform(shape['matrix'])
        # Held where it is all through the shutter: the same at its close and at the frame.
        instances.append(struct.pack(INSTANCE, order[key], material_index[''], named['local'].index(identity), 1, 0.0,
                                     *placement) + (struct.pack('<12f', *placement) * 2 + moments(None) if motion else b''))
    # Curves are curves on the GPU too: each strand a run of round segments, in the strands' own material.
    from .moonlightipr_curves import payload as curve_payload
    from .moonlightipr_materials import UV_SLOTS
    # The fur on what something bends turns with its skin (pose_steps.grown): the session finds where each strand grows.
    from .pose_steps import grown
    growing = {id(entry): skin.get('identity') for entry, skin in (grown(scene, bending) if bending else None) or () if skin.get('identity') in (placed.bends if placed else ())}
    roots = []
    for entry in scene.get('extra_geometry', []):
        skin = growing.get(id(entry))
        if entry.get('kind') == 'curves' and entry.get('fur_file'):
            # Fur grown into a file for MoonRay: the preview takes a share of its fibres from the file.
            entry = fur_from_file(entry)
        if entry.get('kind') != 'curves' or not entry.get('vertices'):
            continue
        packed = curve_payload(entry, compiler.slots.get(''))
        if packed is None:
            continue
        key, payload, coordinates, straight, moves = packed
        # MoonRay's own default strand is a flat ribbon that faces the view; Round tubes is the object's choice.
        ribbon = not entry.get('round')
        key = key if not ribbon else hashlib.blake2b(key + b'ribbon', digest_size=8).digest()
        if skin is not None and not moves:
            key = hashlib.blake2b(key + b'bent', digest_size=8).digest()
        if key not in order:
            order[key] = len(meshes)
            flags = (MESH_CURVES | (MESH_HAS_UVS if coordinates else 0) | (MESH_LINEAR if straight else 0) | (MESH_MOVES if moves else 0)
                     | (MESH_RIBBON if ribbon else 0) | (MESH_BENT if skin is not None and not moves else 0))
            slot_map = [-1] * UV_SLOTS
            if coordinates:
                slot_map[compiler.slots['']] = 0
            head = key + struct.pack('<I', flags | (0 if key in known else MESH_HAS_DATA)) + struct.pack('<%di' % UV_SLOTS, *slot_map)
            meshes.append((head,) if key in known else (head, payload))
        used.add(key)
        if skin is not None and not moves:
            roots.append(struct.pack('<2I', order[key], placed.bends[skin][0]))
            placed.rooted.add(entry.get('identity'))
        placement = transform(entry.get('matrix') or IDENTITY)
        linked.append((len(instances), entry.get('source_item') or str(entry.get('identity', '')).split('|')[0], [entry.get('material', '')]))
        close = entry.get('matrix_close') or entry.get('matrix') or IDENTITY
        instances.append(struct.pack(INSTANCE, order[key], material_index.get(entry.get('material', ''), material_index['']), -1, seen_by(entry), 0.0, *placement)
                         + (struct.pack('<12f', *transform(close)) + at_frame(entry.get('matrix') or IDENTITY, close, entry.get('matrix_frame'))
                            + moments(None) if motion else b''))
    if any(entry.get('kind') not in ('curves', 'vdb') for entry in scene.get('extra_geometry', [])):
        warnings.append('MoonLightIPR does not show points.')
    table = light_sets(scene, named, linked, instances, warnings)
    parts.append(struct.pack('<I', len(distant)))
    parts += [struct.pack('<7fI6fi4f11fI4fI', *light) for light in distant]
    parts += [struct.pack('<I', len(local))] + local
    parts += [struct.pack('<I', len(meshes))] + [piece for mesh in meshes for piece in mesh] + [struct.pack('<I', len(instances))] + instances
    if motion:
        # Form 'F': the lights' poses when the shutter closes, as many as there are lights of each kind.
        parts += [struct.pack('<I', len(closing['distant']))] + [struct.pack('<9f', *pose) for pose in closing['distant']]
        parts += [struct.pack('<I', len(closing['local']))] + [struct.pack('<12f', *pose) for pose in closing['local']]
    # Form 'J': the light sets, as many words each as the lights need bits.
    parts += [struct.pack('<2I', table[0], len(table[1]))] + [struct.pack('<%dI' % table[0], *words) for words in table[1]]
    # Form 'k': the render booleans (render_booleans.py), their surfaces the instances, named 'i' and their index; or none.
    cuts = b''
    if scene.get('render_booleans'):
        from . import render_booleans
        if render_booleans.on():
            try:
                cuts = (render_booleans.description(scene, boolean_names) or '').encode('utf-8')
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                warnings.append('Render booleans are not shown in MoonLightIPR: %s' % error)
    parts += [struct.pack('<I', len(cuts)), cuts]
    # Form 'k' too: the rounding meshes' sharp edges (round_edges.py), by the same instance names; or none.
    rounds = b''
    from . import round_edges
    if round_edges.on():
        rounds = (round_edges.description(scene, boolean_names) or '').encode('utf-8')
        # Told in the scene's space, where each rounding mesh stands.
        rounding = {name.decode('ascii') for name in re.findall(rb'^(?:mesh|same) (i\d+)', rounds, re.M)}
        standing.update(identity for identity, names in boolean_names.items() if not rounding.isdisjoint(names))
    parts += [struct.pack('<I', len(rounds)), rounds]
    if roots:
        parts += [b'modo-root-v1', struct.pack('<I', len(roots))] + roots
    if placed is not None:
        placed.pack(compiler, named, own, local, boolean_names, lamps, standing)
        placed.cut(instances, len(table[1]), material_index, compiler.slots, resting, displaces)
    # Drop cached triangulations of meshes that have left the scene.
    for identity in [k for k, v in _packed.items() if v[0] not in used and v[0] not in packed_under]:
        del _packed[identity]
    return b''.join(parts), used, list(dict.fromkeys(warnings))


# Fur read from a file, by the file and how much of it was taken: reading a million fibres is not done twice.
_FUR = {}
# The most fibres of a fur file the GPU preview draws.
FUR_MOST = 150000


def fur_from_file(entry):
    """A fur entry that names a file, with a share of the file's fibres in it as lists."""
    key = (entry['fur_file'], FUR_MOST)
    held = _FUR.get(key)
    if held is None:
        from . import fur_native
        try:
            vertices, counts, radii, places, fibres = fur_native.read(entry['fur_file'], FUR_MOST)
            # The preview draws a share of the fibres, each wider by as much as there are fewer, so that the fur
            # covers what the whole of it covers. (MoonRay renders every fibre at its own width.)
            if counts and fibres > len(counts):
                wider = (fibres / float(len(counts))) ** .5
                radii = [radius * wider for radius in radii]
        except (OSError, ValueError, EOFError):
            return entry
        if len(_FUR) >= 6:
            _FUR.pop(next(iter(_FUR)))
        held = _FUR[key] = dict(vertices=vertices, counts=counts, radii=radii, uvs=places)
    return dict(entry, **held)
