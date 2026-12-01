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
import re
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
try:
    import lx  # noqa: F401  in Modo (tools/probe_cl_trace_properties.py): the kit as Modo has loaded it
except ImportError:
    sys.path[:0] = [str(ROOT / 'kit/MoonRayForModo/python')]
    for _m in ('lx', 'lxu', 'lxifc', 'modo', 'lxu.command', 'lxu.select'):
        sys.modules.setdefault(_m, types.ModuleType(_m))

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
            'frame': 1, 'width': 64, 'height': 64}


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
    """Every quoted name in XPU2's own source: an attribute it may read."""
    names = set()
    for path in (ROOT / 'xpu2/interactive').rglob('*'):
        if path.suffix in ('.h', '.cc', '.cpp', '.cu', '.py'):
            names.update(re.findall(r'"(\w+)"', path.read_text(encoding='utf-8', errors='replace')))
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


def small_scene():
    """A triangle under a distant light: what the MoonRay items' tracing adds its items to (quick to write and pack)."""
    from moonray_modo import rdla
    return {'camera': {'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 4, 1], 'focal_mm': 50, 'film_mm': 36},
            'materials': {'': {'color': [.5, .5, .5], 'roughness': .3}},
            'meshes': [{'name': 'Triangle', 'identity': 'mesh1', 'vertices': [[-1, -1, 0], [1, -1, 0], [0, 1, 0]],
                        'faces': [[0, 1, 2]], 'matrix': rdla.IDENTITY}],
            'lights': [{'identity': 'key', 'kind': 'DistantLight', 'color': [1, 1, 1], 'intensity': 1, 'matrix': rdla.IDENTITY}],
            'frame': 1, 'width': 64, 'height': 64}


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
        item = {'identity': 'trace.' + cls, 'name': 'trace_' + cls, 'class': cls, 'matrix': list(rdla.IDENTITY),
                'parameters': dict(params, on=True), 'attributes': []}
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
            try:
                now = made(cls, {name: value})
            except Exception as e:
                row['result'] = 'error: %s' % e
                rows.append(row)
                continue
            row.update(judge_routes(first, now, names))
            rows.append(row)
            if PROGRESS:
                PROGRESS.write_text('%s: %d rows, seconds by route %s' % (cls, len(rows), {k: round(v) for k, v in TIMES.items()}))
    return rows


GROUPS = {'render_settings': render_settings, 'moonray_items': moonray_items}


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
