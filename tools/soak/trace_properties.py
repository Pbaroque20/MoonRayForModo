# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Property tracing: does each property the UI exposes reach each engine?

For every property in a group, the value is changed from its default and the scene each engine is given is made again
(outside Modo, from the kit's own code):
  - MoonRay: the .rdla text (rdla.scene_text); which attribute lines changed.
  - XPU2: it reads the same .rdla; a changed attribute counts only if XPU2's own source reads that attribute name
    (xpu2/interactive), else XPU2 falls back to MoonRay or ignores it.
  - MoonLightIPR: the packed scene (moonlightipr_scene.pack); whether its bytes changed.
A property that changes none of them is 'dead' in the kit; one MoonRay gets and an engine does not is that engine's gap.
Whether a change that arrives shows in the picture is the render sweep's question (suite_property_sweep).

    python tools/soak/trace_properties.py [--groups render_settings] [--out test-results/soak/trace]

Writes <out>/<group>.json and prints a summary."""
import argparse
import copy
import json
import os
import re
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
try:
    import lx  # noqa: F401  in Modo (tools/probe_cl_trace_properties.py): the kit as Modo has loaded it
except ImportError:
    sys.path[:0] = [str(ROOT / 'kit/MoonRayForModo/python')]
    for _m in ('lx', 'lxu', 'lxifc', 'modo', 'lxu.command', 'lxu.select', 'lxu.utils'):
        sys.modules.setdefault(_m, types.ModuleType(_m))
    sys.modules['lxu'].__path__ = []  # a package, as host.py's import lxu.utils asks

ATTRIBUTE = re.compile(r'^\s*\["(\w+)"\] = ')


RUNTIME = ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime'
IMAGE = ROOT / 'test-results/soak/lights/soak_cookie.png'
SNAPSHOT = ROOT / 'test-results/soak/render_settings/frame_1__form.json'


def base_scene():
    """A scene as Modo hands it over: the render settings soak's first frame (meshes, subdivision, displacement, hair,
    lights, an environment), else a triangle under a distant light."""
    if SNAPSHOT.is_file():
        scene = json.loads(SNAPSHOT.read_text(encoding='utf-8'))
        scene['width'], scene['height'] = 64, 64
        return scene
    from moonray_modo import rdla
    return {'camera': {'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 4, 1], 'focal_mm': 50, 'film_mm': 36},
            'materials': {'': {'color': [.5, .5, .5], 'roughness': .3}},
            'meshes': [{'name': 'Triangle', 'identity': 'mesh1', 'vertices': [[-1, -1, 0], [1, -1, 0], [0, 1, 0]],
                        'faces': [[0, 1, 2]], 'matrix': rdla.IDENTITY}],
            'lights': [{'identity': 'key', 'kind': 'DistantLight', 'color': [1, 1, 1], 'intensity': 1, 'matrix': rdla.IDENTITY}],
            'frame': 1, 'fps': 24.0, 'width': 64, 'height': 64}


# What a setting needs on before it can count (its section's own switch), as the controls set it (a choice by its
# stored value, turned into its place by choice()): set first, in the default and the changed scene alike.
DEPENDS = {
    'min_adaptive_samples': {'sampling_mode': ('choice', 2)}, 'max_adaptive_samples': {'sampling_mode': ('choice', 2)},
    'target_adaptive_error': {'sampling_mode': ('choice', 2)},
    'light_sampling_quality': {'light_sampling_mode': ('choice', 1)},
    'max_geometry_resolution': {'enable_max_geometry_resolution': True},
    'region_left': {'region_enabled': True}, 'region_top': {'region_enabled': True},
    'region_right': {'region_enabled': True}, 'region_bottom': {'region_enabled': True},
    'deep_format': {'deep': True}, 'deep_curvature': {'deep': True}, 'deep_z': {'deep': True}, 'deep_volume': {'deep': True},
    'exr_dwa_level': {'exr_compression': ('choice', 8)},
    'background_mode': {'background_image': str(IMAGE)},
    'background_intensity': {'background_image': str(IMAGE), 'background_mode': ('choice', 'image')},
    'background_rotation': {'background_image': str(IMAGE), 'background_mode': ('choice', 'image')},
    'checkpoint_resume': {'checkpoint': True}, 'checkpoint_minutes': {'checkpoint': True},
    'displacement_adaptive_error': {'displacement_tessellation': ('choice', 0)},
    'dicing_frame': {'displacement_tessellation': ('choice', 2)},
}


# Controls a preference greys out while it is on (Automatic Presence Shadows decides presence shadows itself and leaves
# the Render Settings control unread): traced with that preference off, where the control is live.
PREFERENCES_OFF = {'enable_presence_shadows': ('presence_shadows', 'automatic')}


def choice(field, stored_value):
    """A choice's place in its list, as its control gives it, from the value it stores."""
    return [v for _, v in field['choices']].index(stored_value)


def xpu2_names():
    """Every quoted name in XPU2's own source, and each map field it declares: an attribute it may read."""
    names = set()
    for path in (ROOT / 'xpu2/interactive').rglob('*'):
        if path.suffix in ('.h', '.cc', '.cpp', '.cu', '.py'):
            text = path.read_text(encoding='utf-8', errors='replace')
            names.update(re.findall(r'"(\w+)"', text))
            # Map nodes' attributes declared through field macros (shade_mapnodes.h: F(Rgb, color2)).
            names.update(re.findall(r'\bF\(\s*\w+\s*,\s*(\w+)\s*\)', text))
            # Numbered names made in code ("material" + std::to_string(i): DwaMixMaterial's material0 to material63).
            for stem in re.findall(r'"(\w+)"\s*\+\s*std::to_string', text):
                names.update('%s%d' % (stem, i) for i in range(64))
    return names


TIMES = {}
PROGRESS = None
ROUTES = ('moonray preview', 'moonray file', 'moonray command', 'xpu2 preview', 'xpu2 file', 'moonlightipr', 'session')


def engines(scene, values):
    """What each engine is given, by route, as the window's Render and preview give it (panel.py -> render.submit):
    MoonRay's .rdla for a preview and for a render to files, its command line (execution mode, threads), XPU2's .rdla
    (a preview, and a render to files it makes: _xpu2), MoonLightIPR's packed scene, and what the window keeps for
    itself around a render (timeout, MoonLightIPR's samples, denoising, display). An error stands in for a route that
    failed."""
    from moonray_modo import rdla, moonlightipr_scene, native
    grid, environment = values['samples'], values['environment']
    made = {}

    def attempt(route, fn):
        import time
        began = time.perf_counter()
        try:
            made[route] = fn()
        except Exception as e:
            made[route] = 'error: %s' % e
        TIMES[route] = TIMES.get(route, 0.0) + time.perf_counter() - began

    attempt('moonray preview', lambda: rdla.scene_text(copy.deepcopy(scene), 64, 64, grid, environment, None))
    attempt('moonray file', lambda: rdla.scene_text(copy.deepcopy(scene), 64, 64, grid, environment, 'trace.exr'))
    mode = scene.get('execution_mode', 'auto')
    attempt('moonray command', lambda: ' '.join(native.arguments('trace.rdla', 'trace.exr', values['threads'],
                                                                   mode if mode in ('scalar', 'vector', 'vectorized', 'xpu', 'auto') else 'auto')))
    attempt('xpu2 preview', lambda: rdla.scene_text(dict(copy.deepcopy(scene), execution_mode='xpu2'), 64, 64, grid, environment, None))
    attempt('xpu2 file', lambda: rdla.scene_text(dict(copy.deepcopy(scene), execution_mode='xpu2', _xpu2=True), 64, 64, grid, environment, 'trace.exr'))

    def pack():
        own = values.get('moonlightipr') or {}
        packed = moonlightipr_scene.pack(copy.deepcopy(scene), 64, 64, environment, (), int(own.get('render_samples', 300)), denoise=False,
                                        runtime=str(RUNTIME))
        return packed[0] if isinstance(packed, tuple) else packed
    attempt('moonlightipr', pack)
    # Around the render, kept by the window and the denoiser rather than sent in a scene.
    made['session'] = json.dumps({'timeout': values.get('timeout'), 'moonlightipr_samples': (values.get('moonlightipr') or {}).get('render_samples'),
                                  'denoising': scene.get('denoising'), 'display': values.get('display'), 'recovery': scene.get('recovery')},
                                 sort_keys=True, default=str)
    return made


def changed_attributes(a, b):
    """The attribute names whose lines differ between two .rdla texts."""
    la, lb = a.splitlines(), b.splitlines()
    import difflib
    names = set()
    for line in difflib.unified_diff(la, lb, lineterm='', n=0):
        if line[:1] in '+-' and not line.startswith(('+++', '---')):
            m = ATTRIBUTE.match(line[1:])
            names.add(m.group(1) if m else line[1:].strip()[:60])
    return sorted(names)


def other_value(field, current):
    """A control value unlike the current one, as the control can give it, or None when there is nothing to try."""
    kind = field['kind']
    if kind in ('bool', 'member'):
        return not bool(current)
    if kind == 'choice' and field.get('choices'):
        others = [i for i in range(len(field['choices'])) if i != current]
        return others[-1] if others else None
    if kind in ('float', 'int'):
        low, high = field.get('low'), field.get('high')
        current = float(current or 0.0)
        for v in (current * 2 if current else 1.0, current / 2, current + 1, high, low):
            if v is None or v == current:
                continue
            if (low is None or v >= low) and (high is None or v <= high):
                return int(round(v)) if kind == 'int' else v
    return None


def at(tree, path):
    for key in path[:-1]:
        tree = tree.setdefault(key, {})
    return tree


def render_settings():
    """Each Render Settings control changed as the control changes it (scene_settings.put on the scene's stored
    settings, read back complete), then the scene made for every engine as the window makes it."""
    from moonray_modo import scene_settings, scene_setup
    fields = [f for group in scene_settings.GROUPS for f in group[2]]
    by_key = {f['key']: f for f in fields}
    names = xpu2_names()

    def made(stored):
        values = scene_settings.complete(copy.deepcopy(stored))
        values['preview_buffer'] = 'beauty'
        scene = base_scene()
        scene_setup.configure(scene, values)
        return engines(scene, values)

    firsts = {}
    rows = []
    for f in fields:
        row = {'key': f['key'], 'label': f['label'], 'kind': f['kind'], 'path': f['path']}
        if not f['path'] or f['kind'] in ('button', 'command', 'text', 'hex'):
            row['result'] = 'not traced (%s): render sweep' % f['kind']
            rows.append(row)
            continue
        needs = DEPENDS.get(f['key'], {})
        before = {}
        try:
            for key, value in needs.items():
                need = by_key[key]
                scene_settings.put(before, need, choice(need, value[1]) if isinstance(value, tuple) else value)
            default = scene_settings.get(scene_settings.complete(copy.deepcopy(before)), f)
            if f['kind'] == 'file':
                value = str(IMAGE) if default != str(IMAGE) else ''
            elif f['key'].startswith('region_'):
                value = 0.25 if f['key'] in ('region_left', 'region_top') else 0.75
            else:
                value = other_value(f, default)
            if value is None:
                row['result'] = 'no other value to try'
                rows.append(row)
                continue
            after = copy.deepcopy(before)
            scene_settings.put(after, f, value)
            row.update(default=default, tried=value, needs=needs)
            import importlib
            held = None
            if f['key'] in PREFERENCES_OFF:
                module, name = PREFERENCES_OFF[f['key']]
                module = importlib.import_module('moonray_modo.' + module)
                held = (module, name, getattr(module, name))
                setattr(module, name, lambda: False)
                row['preference_off'] = '.'.join(PREFERENCES_OFF[f['key']])
            try:
                key = json.dumps(before, sort_keys=True, default=str) + (row.get('preference_off') or '')
                if key not in firsts:
                    firsts[key] = made(before)
                first, now = firsts[key], made(after)
            finally:
                if held:
                    setattr(*held)
        except Exception as e:
            row['result'] = 'error: %s' % e
            rows.append(row)
            continue
        row.update(judge_routes(first, now, names))
        rows.append(row)
        if PROGRESS:
            PROGRESS.write_text('%d of %d fields, seconds by route %s' % (len(rows), len(fields), {k: round(v) for k, v in TIMES.items()}))
    return rows


def judge_routes(first, now, names):
    """Per route, what changed; per engine, whether the value reached it; and a verdict."""
    routes = {}
    for route in ROUTES:
        a, b = first.get(route), now.get(route)
        if isinstance(b, str) and b.startswith('error:'):
            routes[route] = b
        elif route in ('moonray preview', 'moonray file', 'xpu2 preview', 'xpu2 file'):
            attrs = changed_attributes(a, b) if isinstance(a, str) else []
            routes[route] = [x for x in attrs if x in names] if route.startswith('xpu2') else attrs
        else:
            routes[route] = a != b
    reached = {
        'moonray': bool(routes['moonray preview'] if not isinstance(routes['moonray preview'], str) else False)
                   or bool(routes['moonray file'] if not isinstance(routes['moonray file'], str) else False)
                   or routes['moonray command'] is True,
        'xpu2': any(routes[r] and not isinstance(routes[r], str) for r in ('xpu2 preview', 'xpu2 file')) or routes['moonray command'] is True,
        'moonlightipr': routes['moonlightipr'] is True,
    }
    engines_reached = [e for e, ok in reached.items() if ok]
    errors = [r for r, v in routes.items() if isinstance(v, str)]
    if len(engines_reached) == 3:
        verdict = 'all engines'
    elif engines_reached:
        verdict = 'only ' + ', '.join(engines_reached)
    elif routes['session'] is True:
        verdict = 'window only (denoise, display, timeout...): render sweep'
    else:
        verdict = 'DEAD'
    if errors:
        verdict += ' (errors: %s)' % ', '.join(errors)
    return {'routes': routes, 'reached': reached, 'result': verdict}


# A light's settings that act on its picture alone (MoonRay's Light texture: its colour corrections).
TEXTURE_CORRECTIONS = ('gain', 'contrast', 'gamma', 'offset', 'saturation', 'black_level', 'texture_filter')


def small_scene():
    """A triangle under a distant light: what the MoonRay items' tracing adds its items to (quick to write and pack)."""
    from moonray_modo import rdla
    return {'camera': {'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 4, 1], 'focal_mm': 50, 'film_mm': 36},
            'materials': {'': {'color': [.5, .5, .5], 'roughness': .3}},
            'meshes': [{'name': 'Triangle', 'identity': 'mesh1', 'vertices': [[-1, -1, 0], [1, -1, 0], [0, 1, 0]],
                        'faces': [[0, 1, 2]], 'matrix': rdla.IDENTITY}],
            'lights': [{'identity': 'key', 'kind': 'DistantLight', 'color': [1, 1, 1], 'intensity': 1, 'matrix': rdla.IDENTITY}],
            'frame': 1, 'fps': 24.0, 'width': 64, 'height': 64}


def entity_value(attribute):
    """An attribute's value unlike its default, as a MoonRay item's property gives it; None where there is nothing to
    try here (a reference to another item, a list, a file: the render sweep's)."""
    kind, default = attribute['type'], attribute.get('default')
    if attribute.get('enum'):
        others = [v for v in attribute['enum'].values() if v != default]
        return others[-1] if others else None
    if kind == 'Bool':
        return not bool(default)
    if kind in ('Float', 'Int'):
        low, high = attribute.get('min'), attribute.get('max')
        current = float(default or 0)
        for v in (current * 2 if current else 1.0, current / 2, current + 1, high, low):
            if v is None or v == current:
                continue
            if (low is None or v >= low) and (high is None or v <= high):
                return int(round(v)) if kind == 'Int' else v
        return None
    if kind == 'Rgb':
        return [0.25, 0.5, 0.75] if list(default or [0, 0, 0]) != [0.25, 0.5, 0.75] else [0.75, 0.5, 0.25]
    if kind in ('Vec2f', 'Vec3f'):
        return [float(v) + 1.0 for v in (default or ([0, 0] if kind == 'Vec2f' else [0, 0, 0]))]
    return None


def moonray_items():
    """Each MoonRay item's attributes (entities.catalog), on an item of its own (a camera rendered through, a light filter
    on a MoonRay light), each changed from its default in turn, as its property sets it."""
    from moonray_modo import entities as ent, scene_settings, scene_setup, rdla
    catalog = ent.catalog()
    names = xpu2_names()
    values = scene_settings.complete({})
    values['preview_buffer'] = 'beauty'
    rows = []

    def made(cls, params):
        scene = small_scene()
        scene_setup.configure(scene, values)
        # On where the class has an On (the value traced wins: 'on' itself, off, was overwritten on before); a class
        # without one (cameras, geometry, display filters, BackplateEnvironment) given it was refused by every route,
        # "Unknown ... attribute: on" (round 7, 2026-12-01: 375 attributes read as dead).
        on = {'on': True} if 'on' in catalog[cls]['attributes'] else {}
        item = {'identity': 'trace.' + cls, 'name': 'trace_' + cls, 'class': cls, 'matrix': list(rdla.IDENTITY),
                'parameters': dict(on, **params), 'attributes': []}
        extra = [item]
        category = catalog[cls]['category']
        if category == 'camera':
            item['parameters']['modo_render_camera'] = True
        if category == 'lightfilter':
            extra.append({'identity': 'trace.host', 'name': 'trace_host', 'class': 'SphereLight', 'matrix': list(rdla.IDENTITY),
                          'parameters': {'on': True, 'light_filters': [item['name']]}, 'attributes': []})
        scene['entities'] = list(scene.get('entities') or []) + extra
        return engines(scene, values)

    for cls in sorted(catalog):
        attributes = catalog[cls]['attributes']
        try:
            first = made(cls, {})
        except Exception as e:
            rows.append({'key': cls, 'result': 'error: the item alone: %s' % e})
            continue
        for name, attribute in sorted(attributes.items()):
            row = {'key': '%s.%s' % (cls, name), 'label': attribute.get('label') or name, 'kind': attribute['type'],
                   'category': catalog[cls]['category']}
            value = entity_value(attribute)
            if value is None:
                row['result'] = 'not traced (%s): render sweep' % attribute['type']
                rows.append(row)
                continue
            row.update(default=attribute.get('default'), tried=value)
            # A light's texture settings, and the colour corrections MoonRay applies to its picture, count only on a light
            # that has a picture: traced with one (2026-12-07: they read as MoonLightIPR's gaps, which draws them).
            needs = {'texture': str(IMAGE)} if 'texture' in attributes and IMAGE.is_file() and (
                name.startswith('texture_') or name in TEXTURE_CORRECTIONS) else {}
            try:
                base = made(cls, needs) if needs else first
                now = made(cls, dict(needs, **{name: value}))
            except Exception as e:
                row['result'] = 'error: %s' % e
                rows.append(row)
                continue
            if needs:
                row['needs'] = needs
            row.update(judge_routes(base, now, names))
            rows.append(row)
            if PROGRESS:
                PROGRESS.write_text('%s: %d rows, seconds by route %s' % (cls, len(rows), {k: round(v) for k, v in TIMES.items()}))
    return rows


PROCEDURAL_LAYER = {'identity': 'trace.layer', 'kind': 'noise', 'effect': 'diffCol', 'opacity': 1.0, 'blend': 'normal', 'uv_map': '',
                    'invert': False, 'groups': [], 'absolute_groups': [], 'projection': 'cubic', 'uv_matrix': [1.0, 0.0, 0.0, 0.0, 1.0, 0.0],
                    'rotation': 0.0, 'scale': [1.0, 1.0], 'locator_matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1], 'axis': 2,
                    'coordinate_key': 'trace'}


PROCEDURAL_SNAPSHOT = ROOT / 'test-results/soak/materials/frame_2__form.json'
_PROCEDURAL_MATERIAL = []


def procedural_scene(kind, solid_map, values):
    """The small scene with one material as the materials soak captured its Simple Noise cell (a Modo material stack,
    as layers.collect gives it), its layer made this procedural (its colours and alphas also on the layer)."""
    from moonray_modo import scene_setup
    if not _PROCEDURAL_MATERIAL:
        _PROCEDURAL_MATERIAL.append(json.loads(PROCEDURAL_SNAPSHOT.read_text(encoding='utf-8'))['materials']['soak_proc_noise_simple'])
    material = copy.deepcopy(_PROCEDURAL_MATERIAL[0])
    s = small_scene()
    scene_setup.configure(s, values)
    for row in material.get('material_stack') or []:
        for layer in row.get('layers') or []:
            if layer.get('solid_map'):
                for k in [k for k in layer if k not in PROCEDURAL_LAYER and k not in ('solid_map', 'kind')]:
                    layer.pop(k)  # the Simple Noise's own channels (octaves...)
                layer.update(kind=kind, solid_map=solid_map, absolute_groups=[], bias=solid_map['settings'][-2], gain=solid_map['settings'][-1],
                             **{k: solid_map[k] for k in ('color1', 'color2', 'alpha1', 'alpha2')})
    s['materials'][''] = material
    return s


def procedural_value(value, name, kind):
    """A channel value unlike the current one, as Modo's channel can take it; None where there is nothing to try."""
    from moonray_modo import procedurals
    if isinstance(value, bool):
        return not value
    # A switch held as 0 or 1 is turned over, and a share up to 1 halved: 1 + 1 and 1.0 * 2 were held at 1 by Modo, and
    # read as settings the kit does not read (round 20: ForeAlpha, BackAlpha, Full3D...).
    if isinstance(value, int):
        from moonray_modo import procedural_nodes
        # A count (X and Y Repeats, Count, Levels...) one more: as a switch, 1 became 0, which the kit reads as unset
        # (1), and Tiles' repeats read as dead.
        if name in procedural_nodes.WHOLE and name not in procedural_nodes.SWITCHES:
            return value + 1
        return 1 - value if value in (0, 1) else value + 1
    if isinstance(value, float):
        return value / 2 if 0 < value <= 1 else (value * 2 if value else 0.5)
    if isinstance(value, str):
        options = procedurals.CHOICES.get((kind, name), procedurals.CHOICES.get(name, ())) or procedurals.TYPES.get(kind, ())
        others = [o for o in options if o != value]
        return others[-1] if others else None
    return None


VALUE_CHANNELS = ('ForeValue', 'BackValue', 'value1', 'value2')


def value_layer_trace(layer, name, value, before, read, scenes, names):
    """A value channel of a procedural traced with the layer's effect a value one (Roughness): what the kit reads of the
    layer as a value before and after, and each engine's scene with that value map. The layer's effect and the channel
    are put back."""
    import lx
    effect = layer.channel('effect').get()
    try:
        lx.eval('item.channel effect {rough} item:{%s}' % layer.id)
        first = read(layer)[False]
        lx.eval('item.channel {%s} {%s} item:{%s}' % (name, value, layer.id))
        now = read(layer)[False]
        if layer.channel(name).get() == before:
            return {'result': 'not traced (Modo kept %r on a value layer)' % (before,)}
        if now == first:
            return {'result': 'NOT READ by the kit (a value layer)'}
        if not first or not now:
            return {'result': 'error: no solid map as a value'}
        return judge_routes(scenes(layer, first), scenes(layer, now), names)
    except Exception as e:
        return {'result': 'error: %s' % e}
    finally:
        for channel, held in ((name, before), ('effect', effect)):
            try:
                lx.eval('item.channel {%s} {%s} item:{%s}' % (channel, held, layer.id))
            except Exception:
                pass


def procedurals_group():
    """Modo's procedural textures, each made in Modo (needs Modo: tools/probe_cl_trace_properties.py): each of its own
    channels changed in turn, read as the kit reads the layer (procedurals.solid, as a colour and as a value), and the
    layer carried through each engine's scene on a small scene. A channel that changes nothing the kit reads is 'not
    read'; one the kit reads and an engine's scene does not show is that engine's gap."""
    import lx
    import modo
    from moonray_modo import procedurals, host, scene_settings
    # Without ModoProceduralMap in the runtime MoonRay and XPU2 are given the patterns baked: a setting then changes the
    # baked image's pixels, not the scene's text, and every setting read as MoonLightIPR's alone (round 15, no
    # MOONRAY_MODO_RUNTIME given). Traced only against a runtime that has the map.
    if not procedurals.map_available():
        return [{'key': 'procedurals', 'result': 'error: the runtime (%s) has no ModoProceduralMap: set MOONRAY_MODO_RUNTIME'
                 % os.environ.get('MOONRAY_MODO_RUNTIME', 'default')}]
    names = xpu2_names()
    values = scene_settings.complete({})
    values['preview_buffer'] = 'beauty'
    scene = modo.Scene()
    kinds = list(procedurals.PATTERNS) + list(procedurals.ENHANCE)
    made, rows = {}, []
    for kind in kinds:
        try:
            lx.eval('item.create %s' % kind)
            made[kind] = scene.selected[0]
        except Exception as e:
            rows.append({'key': kind, 'result': 'error: could not make it: %s' % e})
    # Channels every texture layer has (enable, opacity, blend, effect...): the layer reader's, traced elsewhere.
    common = set.intersection(*[set(item.channelNames) for item in made.values()]) if made else set()

    def read(layer):
        out = {}
        for is_color in (True, False):
            if layer.type.startswith('val.Waveforms_') and layer.type.endswith('.RJJ'):
                # As the kit renders a Waveform (layers.py): a curve of the value beneath it, with its Invert, Reverse,
                # Repeat and Triangle; read as a pattern of its own, those four read as not read, or dead.
                data = procedurals.waveform_process(layer, host.channel)
            else:
                data = procedurals.solid(layer, host.channel, host.color, is_color, list(PROCEDURAL_LAYER['locator_matrix']), 2)
            out[is_color] = json.dumps(data, sort_keys=True, default=str) if data else None
        return out

    def scenes(layer, data):
        from moonray_modo import scene_setup
        s = small_scene()
        scene_setup.configure(s, values)
        return engines(procedural_scene(layer.type, json.loads(data), values), values)

    for kind, layer in made.items():
        try:
            first = read(layer)
            base = scenes(layer, first[True]) if first[True] else None
        except Exception as e:
            rows.append({'key': kind, 'result': 'error: the layer alone: %s' % e})
            continue
        for name in sorted(set(layer.channelNames) - common):
            row = {'key': '%s.%s' % (kind, name), 'label': name, 'category': 'procedural'}
            try:
                before = layer.channel(name).get()
            except Exception as e:
                row['result'] = 'not traced (unreadable: %s)' % e
                rows.append(row)
                continue
            value = procedural_value(before, name, kind)
            if value is None:
                row['result'] = 'not traced (%s): render sweep' % type(before).__name__
                rows.append(row)
                continue
            row.update(default=before, tried=value)
            if name in VALUE_CHANNELS:
                # Fore and Back Value: Modo disables them on a colour layer ("Command disabled"); traced on the layer
                # made a value layer (Roughness), the scene each engine is given then carrying the value map.
                row.update(value_layer_trace(layer, name, value, before, read, scenes, names))
                rows.append(row)
                continue
            try:
                lx.eval('item.channel {%s} {%s} item:{%s}' % (name, value, layer.id))
                now = read(layer)
                held = layer.channel(name).get()
                if held == before:
                    row['result'] = 'not traced (Modo kept %r)' % (before,)
                elif now == first:
                    row['result'] = 'NOT READ by the kit'
                elif now[True] == first[True] and now[False] != first[False]:
                    # Value 1 and 2, and the like: the value a layer with a value effect takes; the colour scenes the
                    # engines are traced with do not show it (round 20 called them dead).
                    row['result'] = 'read (value effect only)'
                elif base is None or not now[True]:
                    row['result'] = 'read (value effect only)' if now[False] != first[False] else 'error: no solid map'
                else:
                    row.update(judge_routes(base, scenes(layer, now[True]), names))
            except Exception as e:
                row['result'] = 'error: %s' % e
            finally:
                try:
                    lx.eval('item.channel {%s} {%s} item:{%s}' % (name, before, layer.id))
                except Exception:
                    pass
            rows.append(row)
        if PROGRESS:
            PROGRESS.write_text('procedurals %s: %d rows' % (kind, len(rows)))
    return rows


SHADER_CLASS = re.compile(r'^\s*(?:\S+\s*=\s*)?(\w+)\("/')


def graph_scene(graph, values):
    """The small scene with its one material a MoonShine graph, as the graph editor leaves it on a material
    (materials.load_materialx: DwaBaseMaterial overridden by the graph, its root's shader the native one)."""
    from moonray_modo import scene_setup
    from moonray_modo import extra_geometry
    s = small_scene()
    s['warnings'] = []
    attach = extra_geometry.attach
    if not hasattr(sys.modules['lx'], 'service'):
        extra_geometry.attach = lambda scene, settings: None  # outside Modo: no file geometry, and no Modo to ask
    try:
        scene_setup.configure(s, values)
    finally:
        extra_geometry.attach = attach
    s['meshes'][0]['uvs'] = [[0, 0], [1, 0], [.5, 1]]
    s['materials'][''] = {'color': [.5, .5, .5], 'roughness': .3, 'shader': 'DwaBaseMaterial', 'moonshine_override': True,
                          'native_shader': graph['nodes'][graph['root']]['type'], 'node_graph': graph,
                          # As material_override.synchronize gives them: the graph output's own settings.
                          'native_parameters': dict(graph['nodes'][graph['root']].get('parameters') or {})}
    return s


def moonshine_group():
    """MoonShine graph editor connections (needs no Modo): every link the editor allows (nodes.validate, as its
    can_connect asks), each traced through every engine's scene on a small scene.
      - each input: every connectable input of every node kind (materials as the graph's output, the others wired into
        a DwaBaseMaterial), a source the editor accepts linked into it against the input left unlinked;
      - each source: every texture, normal and displacement node linked into a DwaBaseMaterial against none.
    XPU2 counts only when it reads the input's name and knows every shader class the link adds (else it hands the
    scene to MoonRay)."""
    from moonray_modo import nodes, scene_settings
    names = xpu2_names()
    values = scene_settings.complete({})
    values['preview_buffer'] = 'beauty'
    kinds = nodes.kinds()
    materials = [k for k in kinds if nodes.category(k) == 'material']
    rows = []

    def graph(root_kind, extra=None, displacement=None):
        g = {'version': 1, 'root': 'out', 'nodes': {'out': {'type': root_kind, 'parameters': {}, 'inputs': {}}}}
        g['nodes'].update(copy.deepcopy(extra or {}))
        if displacement:
            g['displacement'] = displacement
        return g

    def socket(kind, key):
        spec = nodes.specs(kind)[key]
        if spec['type'] != 'SceneObject*':
            return 'map'
        return {'INTERFACE_NORMALMAP': 'normal', 'INTERFACE_MAP': 'map', 'INTERFACE_DISPLACEMENT': 'displacement'}.get(
            spec.get('interface'), 'material')

    # Sources by the category they give, in the order tried: the kit's Checker first (a map every engine draws).
    def source_nodes(kind):
        if kind == 'normalmap':
            return {'src': {'type': 'normalmap', 'parameters': {}, 'inputs': {'in': 'chk'}},
                    'chk': {'type': 'checker', 'parameters': {}, 'inputs': {}}}
        if kind == 'NormalDisplacement' and 'height' in nodes.specs(kind):
            return {'src': {'type': kind, 'parameters': {}, 'inputs': {'height': 'chk'}},
                    'chk': {'type': 'checker', 'parameters': {}, 'inputs': {}}}
        return {'src': {'type': kind, 'parameters': {}, 'inputs': {}}}
    # Sources that show something when linked: a material of its own (an Adjust or a Switch with nothing in it is
    # empty in every engine), a displacement that moves the surface.
    preferred = {'map': ['checker'], 'normal': ['normalmap'], 'material': ['DwaBaseMaterial'], 'displacement': ['NormalDisplacement']}
    by_category = {}
    for k in kinds:
        by_category.setdefault(nodes.category(k), []).append(k)

    def candidates(category):
        return preferred.get(category, []) + [k for k in by_category.get(category, []) if k not in preferred.get(category, [])]

    dwa = 'DwaBaseMaterial'
    # The material's own normal (its first normal input in order is the fuzz's, which shows only under fuzz).
    host_key = {'map': 'albedo', 'normal': 'input_normal'}

    def enabled(kind, linked=None):
        """The settings that let an input count, as an artist sets them before wiring it: every show_ switch of a
        material on (emission, glitter, iridescence and fuzz are off at MoonRay's defaults, and wired then change no
        picture, MoonRay's included), and a switch or mix pointed at the input linked (a link into material5 of a
        switch left at 0 changes nothing either)."""
        params = {}
        spec = nodes.specs(kind)
        for key, attribute in spec.items():
            if key.startswith(('show_', 'use_')) and attribute.get('type') == 'Bool':
                params[key] = True
        if linked:
            import re as _re
            number = _re.match(r'^(?:material|input|normal|displacement)(\d+)$', linked)
            if number and 'choice' in spec:
                params['choice'] = int(number.group(1))
            elif number and 'mix' in spec:
                params['mix'] = float(number.group(1))
                if 'remap_mix_to_inputs' in spec:
                    params['remap_mix_to_inputs'] = False
            # A lobe's settings show only with the lobe there: each shown lobe at full (clearcoat, fuzz, iridescence,
            # glitter), the metal for the metal's colours, anisotropy for the tangent it turns.
            for key in list(params):
                lobe = key[len('show_'):] if key.startswith('show_') else None
                if lobe and spec.get(lobe, {}).get('type') == 'Float':
                    params[lobe] = 1.0
            if linked.startswith('metallic_') and spec.get('metallic', {}).get('type') == 'Float':
                params['metallic'] = 1.0
            # Lobes with no show_ switch, at 0 by default: their own settings count once they are there.
            for lobe in ('iridescence', 'clearcoat', 'fuzz', 'glitter', 'diffuse_transmission'):
                if linked.startswith(lobe + '_') and spec.get(lobe, {}).get('type') == 'Float':
                    params[lobe] = 1.0
            if linked == 'shading_tangent' and spec.get('anisotropy', {}).get('type') == 'Float':
                params['anisotropy'] = 0.8
            # A ramp's entries count up to its points: each ramp ten points (a toon's diffuse and specular ramps, a hair
            # toon's highlights), its diffuse the ramp and its specular the toon's; a highlight at no intensity raised.
            for key, attribute in spec.items():
                if key.endswith('positions') and attribute.get('type') == 'FloatVector':
                    params[key] = [i / 9.0 for i in range(10)]
                    stem = key[:-len('positions')]
                    if spec.get(stem + 'interpolations', {}).get('type') == 'IntVector':
                        params[stem + 'interpolations'] = [1] * 10
                    if spec.get(stem + 'colors', {}).get('type') == 'RgbVector':
                        params[stem + 'colors'] = [[i / 9.0, 0.5, 1.0 - i / 9.0] for i in range(10)]
                if key.endswith('_intensity') and key != linked and attribute.get('type') == 'Float':
                    try:
                        if float(str(attribute.get('default', '0')).rstrip('f')) == 0.0:
                            params[key] = 1.0
                    except ValueError:
                        pass
            if (spec.get('diffuse_model', {}).get('enum') or {}).get('ramp') is not None:
                params['diffuse_model'] = int(spec['diffuse_model']['enum']['ramp'])
            if (spec.get('specular_model', {}).get('enum') or {}).get('Toon') is not None and linked.startswith('toon_specular'):
                params['specular_model'] = int(spec['specular_model']['enum']['Toon'])
        return params

    # A normal's dial counts only with a normal map wired to that normal.
    DIALED = {'input_normal_dial': 'input_normal', 'clearcoat_normal_dial': 'independent_clearcoat_normal',
              'fuzz_normal_dial': 'fuzz_normal', 'moisture_normal_dial': 'independent_moisture_normal'}

    def dialled(kind, linked):
        target = DIALED.get(linked or '')
        if not target or target not in nodes.specs(kind):
            return {}, {}
        return {target: 'dial_n'}, {'dial_n': {'type': 'normalmap', 'parameters': {}, 'inputs': {'in': 'dial_c'}},
                                    'dial_c': {'type': 'checker', 'parameters': {}, 'inputs': {}}}

    def hosted(kind, extra_inputs=None, extra_nodes=None, linked=None):
        """A graph with a node of this kind under the material: a material kind is the output itself, a texture or a
        normal node wired into DwaBaseMaterial, a displacement node the graph's displacement. Its settings as enabled
        gives them for the input linked (the same in the graph with the input left unlinked)."""
        wired, more = dialled(kind, linked)
        own = {'type': kind, 'parameters': enabled(kind, linked), 'inputs': dict(wired, **(extra_inputs or {}))}
        extra_nodes = dict(extra_nodes or {}, **more)
        if nodes.category(kind) == 'material':
            g = graph(kind, extra_nodes)
            g['nodes']['out']['parameters'].update(own['parameters'])
            g['nodes']['out']['inputs'].update(own['inputs'])
            return g, 'out'
        category = nodes.category(kind)
        extra = dict(extra_nodes or {}, node=own)
        if category == 'displacement':
            return graph(dwa, extra, displacement='node'), 'node'
        g = graph(dwa, extra)
        if host_key.get(category):
            g['nodes']['out']['inputs'][host_key[category]] = 'node'
        return g, 'node'

    def accepted(g):
        try:
            nodes.validate(g)
            return True
        except (ValueError, KeyError, TypeError):
            return False

    def traced(first_graph, now_graph):
        first, now = engines(graph_scene(first_graph, values), values), engines(graph_scene(now_graph, values), values)
        row = judge_routes(first, now, names)
        a, b = first.get('xpu2 preview'), now.get('xpu2 preview')
        if isinstance(a, str) and isinstance(b, str) and not b.startswith('error:'):
            old = {m.group(1) for m in map(SHADER_CLASS.match, a.splitlines()) if m}
            new = {m.group(1) for m in map(SHADER_CLASS.match, b.splitlines()) if m} - old
            unknown = sorted(c for c in new if c not in names)
            if unknown:
                row['xpu2_unknown_classes'] = unknown
                if row['reached'].get('xpu2'):
                    row['reached']['xpu2'] = False
                    ok = [e for e, v in row['reached'].items() if v]
                    row['result'] = ('only ' + ', '.join(ok) if ok else 'DEAD') + ' (XPU2 lacks %s)' % ', '.join(unknown)
        return row

    # Each input.
    for kind in kinds:
        try:
            keys = [k for k in nodes.specs(kind) if nodes.connectable(kind, k)]
        except Exception as e:
            rows.append({'key': 'input ' + kind, 'result': 'error: %s' % e})
            continue
        for key in keys:
            row = {'key': 'input %s.%s' % (kind, key), 'label': key, 'category': 'moonshine input', 'socket': socket(kind, key)}
            base, _ = hosted(kind, linked=key)
            if not accepted(base):
                row['result'] = 'not traced (the editor refuses the node alone)'
                rows.append(row)
                continue
            linked = None
            for source in candidates(socket(kind, key)):
                if source == kind:
                    continue
                extra = source_nodes(source)
                g, _ = hosted(kind, {key: 'src'}, extra, linked=key)
                if accepted(g):
                    linked, row['source'] = g, source
                    break
                if socket(kind, key) in ('material', 'displacement') and len(row.setdefault('refused', [])) < 3:
                    row['refused'].append(source)
            if linked is None:
                row['result'] = 'not traced (no source the editor accepts)'
                rows.append(row)
                continue
            base_with = copy.deepcopy(linked)
            target = base_with['nodes']['out' if nodes.category(kind) == 'material' else 'node']
            target['inputs'].pop(key, None)
            try:
                row.update(traced(base_with, linked))
            except Exception as e:
                row['result'] = 'error: %s' % e
            rows.append(row)
        if PROGRESS:
            PROGRESS.write_text('moonshine inputs %s: %d rows, seconds by route %s' % (kind, len(rows), {k: round(v) for k, v in TIMES.items()}))
    # Each source.
    alone = graph(dwa)
    for kind in kinds:
        category = nodes.category(kind)
        if category == 'material':
            continue
        row = {'key': 'source ' + kind, 'label': kind, 'category': 'moonshine source', 'socket': category}
        g, _ = hosted(kind, None, {'chk': {'type': 'checker', 'parameters': {}, 'inputs': {}}} if kind == 'normalmap' else None)
        if kind == 'normalmap':
            g['nodes']['node']['inputs']['in'] = 'chk'
        if category in ('map', 'normal') and not host_key.get(category):
            row['result'] = 'not traced (DwaBaseMaterial has no %s input)' % category
        elif not accepted(g):
            row['result'] = 'not traced (the editor refuses it on DwaBaseMaterial)'
        else:
            try:
                row.update(traced(alone, g))
            except Exception as e:
                row['result'] = 'error: %s' % e
        rows.append(row)
        if PROGRESS:
            PROGRESS.write_text('moonshine sources %s: %d rows' % (kind, len(rows)))
    # An Environment graph's nodes draw an environment, not a surface: the kit refuses them in a material's graph (every
    # route's error says so) and reads an environment's graph in Modo, as its layers (environments.collect,
    # shader_tree_environment). Not traced here, rather than dead.
    for row in rows:
        routes = [v for v in (row.get('routes') or {}).values() if isinstance(v, str) and v.startswith('error')]
        if row.get('result', '').startswith('DEAD') and routes and all('an Environment graph node' in v for v in routes):
            row['result'] = 'not traced (an Environment graph node: read in Modo, as its environment\'s layers)'
    return rows


def graph_value(value, name, source):
    """A setting of a procedural graph node changed as procedural_value changes a Modo channel; a list (colour, centre,
    size, rotation) by its first number."""
    if isinstance(value, list) and value and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in value):
        first = procedural_value(float(value[0]), name, source)
        return [first] + list(value[1:]) if first is not None else None
    return procedural_value(value, name, source)


# Settings Modo's form has that Modo itself does not follow, as the kit draws them (procedurals.enhance, modo_process).
GRAPH_EXPECTED = {('val.Panels_Plates.RJJ', 'Distrib'): "Modo draws each plate whole: its pictures show no plate greyer"}


def switch_on(kind, source, name, defaults):
    """The settings that let a procedural node's setting count (procedural_switches.NEEDS): {switch: value}, or {}."""
    from moonray_modo import procedural_switches, nodes
    need = procedural_switches.NEEDS.get(source, {}).get(name)
    if not need:
        return {}
    switch, _, switch_default = need
    spec = nodes.specs(kind).get(switch)
    if spec is None:
        return {}
    if switch in procedural_switches.TOGGLES:
        return {switch: 1.0 if spec['type'] == 'Float' else 1}
    if isinstance(switch_default, str) and switch_default.startswith('='):
        wanted = switch_default[1:].split('|')[0]
        enum = spec.get('enum') or {}
        return {switch: enum[wanted]} if wanted in enum else {}
    # Counted once other than Modo's default (Magnitude above 0, Octaves above 1): one more than it.
    above = (float(switch_default) if isinstance(switch_default, (int, float)) else 0.0) + 1.0
    return {switch: above if spec['type'] == 'Float' else int(above)}


def live_picture_of(source_graph, identity='node'):
    """The graph editor's live picture of a Modo procedural node (node_previews.live, the one that follows a drag), as
    bytes, or None where the node has none (fed by another node, or the library is not built). Qt is not needed for it:
    where PySide2 is missing, stand-ins are there only while the picture is made (left in place, the kit's own
    QSettings lookups failed and every engine's scene with them)."""
    added = []
    try:
        import PySide2  # noqa: F401
    except ImportError:
        qt, core, gui = types.ModuleType('PySide2'), types.ModuleType('PySide2.QtCore'), types.ModuleType('PySide2.QtGui')

        class _QObject:
            pass
        core.QObject = core.QRunnable = _QObject
        core.Signal = lambda *a, **k: None
        core.Slot = lambda *a, **k: (lambda f: f)
        qt.QtCore, qt.QtGui = core, gui
        shiboken = types.ModuleType('shiboken2')
        shiboken.isValid = lambda o: True
        for name, module in (('PySide2', qt), ('PySide2.QtCore', core), ('PySide2.QtGui', gui), ('shiboken2', shiboken)):
            if name not in sys.modules:
                sys.modules[name] = module
                added.append(name)
    try:
        from moonray_modo import node_previews, nodes
        if node_previews.library() is None:
            return None
        graph = nodes.effective(source_graph)
        record = node_previews.live_record(graph, identity, node_previews.frame(source_graph, graph, identity))
        return None if record is None else bytes(node_previews.live_picture(record))
    finally:
        for name in added:
            sys.modules.pop(name, None)


def moonshine_procedurals_group():
    """Modo's procedurals as MoonShine graph nodes (procedural_nodes; needs no Modo, but a runtime with
    ModoProceduralMap): each node kind wired into a DwaBaseMaterial's Albedo, each of its settings changed from its
    default in turn and carried through each engine's scene on a small scene, as the procedurals group traces the
    Shader Tree's layers. The user, 2026-12-02: "the wiring test should be applied to these new nodes in graph editor"."""
    from moonray_modo import nodes, node_defaults, procedural_nodes, procedurals, scene_settings
    if not procedurals.map_available():
        return [{'key': 'moonshine procedurals', 'result': 'error: the runtime (%s) has no ModoProceduralMap: set MOONRAY_MODO_RUNTIME'
                 % os.environ.get('MOONRAY_MODO_RUNTIME', 'default')}]
    names = xpu2_names()
    values = scene_settings.complete({})
    values['preview_buffer'] = 'beauty'
    rows = []

    def graph(kind, parameters):
        return {'version': 1, 'root': 'out', 'nodes': {
            'out': {'type': 'DwaBaseMaterial', 'parameters': {}, 'inputs': {'albedo': 'node'}},
            'node': {'type': kind, 'parameters': parameters, 'inputs': {}}}}

    for kind in sorted(procedural_nodes.kinds()):
        source = procedural_nodes.source_of(kind)
        try:
            defaults = node_defaults.parameters(kind)
            nodes.validate(graph(kind, defaults))
            base = engines(graph_scene(graph(kind, defaults), values), values)
        except Exception as e:
            rows.append({'key': 'graph ' + kind, 'result': 'error: the node alone: %s' % e})
            continue
        for name, spec in nodes.specs(kind).items():
            if nodes.connectable(kind, name):
                continue    # its links: the moonshine group's inputs
            row = {'key': 'graph %s.%s' % (kind, name), 'label': name, 'category': 'moonshine procedural'}
            before = defaults.get(name, node_defaults.value(spec))
            value = graph_value(before, name, source)
            if value is None or value == before:
                row['result'] = 'not traced (%s): render sweep' % type(before).__name__
                rows.append(row)
                continue
            row.update(default=before, tried=value)
            if (source, name) in GRAPH_EXPECTED:
                row['result'] = 'not traced (%s)' % GRAPH_EXPECTED[(source, name)]
                rows.append(row)
                continue
            try:
                # A setting Modo follows only once another is set (procedural_switches: Distrib with Regions on, Octaves
                # with Fractalize...) is traced with that one set, against the node with it set alone.
                switched = switch_on(kind, source, name, defaults)
                start = base
                if switched:
                    row['with'] = switched
                    start = engines(graph_scene(graph(kind, dict(defaults, **switched)), values), values)
                changed = graph(kind, dict(defaults, **switched, **{name: value}))
                nodes.validate(changed)
                row.update(judge_routes(start, engines(graph_scene(changed, values), values), names))
                # The graph editor's live picture of the node (what follows a drag): does it follow this setting too?
                before_live = live_picture_of(graph(kind, dict(defaults, **switched)))
                after_live = live_picture_of(changed)
                row['live'] = 'none' if before_live is None or after_live is None else (
                    'follows' if before_live != after_live else 'unchanged')
            except Exception as e:
                row['result'] = 'error: %s' % e
            rows.append(row)
        if PROGRESS:
            PROGRESS.write_text('moonshine procedurals %s: %d rows' % (kind, len(rows)))
    return rows


GROUPS = {'render_settings': render_settings, 'moonray_items': moonray_items, 'procedurals': procedurals_group,
          'moonshine': moonshine_group, 'moonshine_procedurals': moonshine_procedurals_group}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('--groups', default=','.join(GROUPS))
    p.add_argument('--out', type=Path, default=ROOT / 'test-results/soak/trace')
    a = p.parse_args(argv)
    a.out.mkdir(parents=True, exist_ok=True)
    global PROGRESS
    PROGRESS = a.out / 'progress.txt'
    for name in a.groups.split(','):
        rows = GROUPS[name]()
        (a.out / (name + '.json')).write_text(json.dumps(rows, indent=1, default=str), encoding='utf-8')
        from collections import Counter
        print(name, len(rows), dict(Counter(r['result'].split(' (errors')[0].split(':')[0] for r in rows)))


if __name__ == '__main__':
    main()
