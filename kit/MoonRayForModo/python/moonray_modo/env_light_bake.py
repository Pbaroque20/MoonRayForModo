# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A MoonRay EnvLight's picture as MoonRay shows it, for MoonLightIPR, which takes an environment as a plain
latitude-longitude picture: its placement (texture rotation, translation, coverage, repeats, mirroring, border colour)
and colour corrections (gamma, contrast, saturation, gain, offset, temperature) made by MoonRay itself. MoonRay renders
the light alone through a latitude-longitude SphericalCamera at its middle, and that picture is the environment
MoonLightIPR is given. The wiring audit, 2026-12-07: an EnvLight's placement and corrections reached MoonRay and not
MoonLightIPR.

The SphericalCamera's picture comes a quarter turn round from the EnvLight's own layout (its column u shows the light's
u + 0.25); the bake is shifted back by a quarter of its width. Kept in the cache folder by what makes it."""
import hashlib
import json
import os
import re
import subprocess
from pathlib import Path

from .cache_folder import root as cache_root

VERSION = 'env-light-bake-v1'
PLACEMENT = ('texture_rotation', 'texture_translation', 'texture_coverage', 'texture_reps_u', 'texture_reps_v',
             'texture_mirror_u', 'texture_mirror_v', 'texture_border_color')
CORRECTIONS = ('gamma', 'contrast', 'saturation', 'gain', 'offset', 'temperature')
DEFAULTS = {'texture_rotation': 0.0, 'texture_translation': [0.0, 0.0], 'texture_coverage': [1.0, 1.0], 'texture_reps_u': 1.0,
            'texture_reps_v': 1.0, 'texture_mirror_u': False, 'texture_mirror_v': False, 'texture_border_color': [0.0, 0.0, 0.0],
            'gamma': [1.0, 1.0, 1.0], 'contrast': [1.0, 1.0, 1.0], 'saturation': [1.0, 1.0, 1.0], 'gain': [1.0, 1.0, 1.0],
            'offset': [0.0, 0.0, 0.0], 'temperature': [0.0, 0.0, 0.0]}
# The widest bake (a Render's full-size environment is at most this).
WIDEST = 8192


def changes(parameters):
    """The EnvLight's placement and corrections that differ from MoonRay's defaults: {name: value}, empty for none."""
    found = {}
    for key in PLACEMENT + CORRECTIONS:
        if key not in (parameters or {}):
            continue
        held, default = parameters[key], DEFAULTS[key]
        if isinstance(default, list):
            try:
                held = [float(v) for v in held][:len(default)]
            except (TypeError, ValueError):
                continue
            # The border colour shows only where the picture is moved off its own area.
            if held != default:
                found[key] = held
        elif isinstance(default, bool):
            if bool(held) != default:
                found[key] = bool(held)
        else:
            try:
                if float(held) != default:
                    found[key] = float(held)
            except (TypeError, ValueError):
                continue
    if set(found) == {'texture_border_color'}:
        return {}
    return found


def _value(value):
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, list):
        kind = {2: 'Vec2', 3: 'Rgb'}[len(value)]
        return '%s(%s)' % (kind, ', '.join('%.9g' % v for v in value))
    return '%.9g' % value


def _size(texture, runtime):
    from . import native
    tool = native.tool('oiiotool.exe', runtime)
    out = subprocess.run([str(tool), '--info', str(texture)], env=native.environment(tool.parent), stdout=subprocess.PIPE,
                         stderr=subprocess.STDOUT, text=True, timeout=60, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)).stdout
    # (Its path stands first in what is said, and may hold such a pair as well: a folder named 512x512.)
    found = re.search(r'(\d+)\s*x\s*(\d+)(?:\s*x\s*\d+)?,\s*\d+\s+channel', out)
    if not found:
        raise ValueError('cannot read the environment picture %s' % Path(texture).name)
    return int(found.group(1)), int(found.group(2))


def scene_text(texture, found, width, height, output):
    """The MoonRay scene that renders the EnvLight alone through a latitude-longitude camera (a speck of geometry far
    below: with none, MoonRay renders black)."""
    settings = ''.join('    [%s] = %s,\n' % (json.dumps(key), _value(value)) for key, value in sorted(found.items()))
    return ('SceneVariables {\n    ["image_width"] = %d,\n    ["image_height"] = %d,\n    ["pixel_samples"] = 2,\n'
            '    ["lights_visible_in_camera"] = true,\n    ["camera"] = SphericalCamera("/bake/camera"),\n}\n'
            'SphericalCamera("/bake/camera") {\n}\n'
            'EnvLight("/bake/env") {\n    ["texture"] = %s,\n    ["visible_in_camera"] = 1,\n%s}\n'
            'LightSet("/bake/lights") { EnvLight("/bake/env") }\n'
            'DwaBaseMaterial("/bake/material") {}\n'
            'BoxGeometry("/bake/speck") { ["size"] = Vec3(0.000001, 0.000001, 0.000001), '
            '["node_xform"] = Mat4(1,0,0,0, 0,1,0,0, 0,0,1,0, 0,-1000000,0,1) }\n'
            'Layer("/bake/layer") { {BoxGeometry("/bake/speck"), "", DwaBaseMaterial("/bake/material"), LightSet("/bake/lights")} }\n'
            % (width, height, json.dumps(str(texture).replace('\\', '/')), settings))


def bake(texture, parameters, runtime):
    """The path of an EXR of the EnvLight's picture as MoonRay shows it (placement and corrections made), made once; the
    picture itself where nothing is changed."""
    found = changes(parameters)
    if not found:
        return str(texture)
    from . import native
    source = Path(texture)
    stat = source.stat()
    width, height = _size(source, runtime)
    if width > WIDEST:
        height, width = max(4, round(height * WIDEST / width)), WIDEST
    width = max(4, width - width % 4)  # a quarter of it, to shift back by, in whole pixels
    key = hashlib.sha256(json.dumps([VERSION, str(source.resolve()), stat.st_size, stat.st_mtime_ns, width, height, found],
                                    sort_keys=True).encode()).hexdigest()
    folder = cache_root() / 'EnvLightBakes'
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / (key + '.exr')
    if target.is_file() and target.stat().st_size:
        return str(target)
    runtime = native.find_runtime(runtime)
    environment = native.environment(runtime)
    rendered = folder / (key + '-render.exr')
    scene = folder / (key + '.rdla')
    scene.write_text(scene_text(source, found, width, height, rendered), encoding='utf-8')
    try:
        done = subprocess.run([str(Path(runtime) / 'moonray.exe')] + native.arguments(scene, rendered, 0, 'vectorized'),
                              env=environment, cwd=str(folder), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if done.returncode or not rendered.is_file():
            raise ValueError('MoonRay could not bake the environment light: ' + done.stdout.decode(errors='replace')[-300:].strip())
        # A quarter turn back into the EnvLight's own layout.
        staged = folder / (key + '-shifted.exr')
        shifted = subprocess.run([str(native.tool('oiiotool.exe', runtime)), str(rendered), '--ch', 'R,G,B', '--cshift',
                                  '+%d+0' % (width // 4), '-d', 'float', '-o', str(staged)], env=environment,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300,
                                 creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if shifted.returncode:
            raise ValueError('the baked environment could not be turned: ' + shifted.stdout.decode(errors='replace')[-300:].strip())
        os.replace(staged, target)
    finally:
        for held in (rendered, scene):
            try:
                held.unlink()
            except OSError:
                pass
    return str(target)
