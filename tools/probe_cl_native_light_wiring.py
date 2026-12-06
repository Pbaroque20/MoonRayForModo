# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: End-to-End Property Wiring Audit of the MoonRay lights made Modo lights (entities.NATIVE_LIGHTS), in
Modo, where the scene is read as for a render (host.snapshot).

Each of the nine classes is made twice, as the MoonRay menu adds it (moonray.entity.add) and as a Modo light of its
kind made one by Convert to MoonRay Light (moonray.light.convert), one at a time in the scene. On each:
  - every MoonRay attribute (the package's mr_ channels, entities.catalog), changed from its value in turn: does the
    scene read give the light the new value, and does it reach MoonRay, XPU2 and MoonLightIPR
    (tools/soak/trace_properties.engines and judge_routes, as the wiring test judges them);
  - every channel of the Modo light itself and of its light material (radiance, shadows, visibility, size...): does it
    change the MoonRay light, and does the same channel change a plain Modo light of that kind (a control the light
    loses by being converted).

    python tools/launch_cl_probe.py probe_cl_native_light_wiring.py --timeout 3600

Writes test-results/soak/native_lights_wiring/report.json and summary.txt."""
import copy
import json
import pathlib
import sys
import time
import traceback

import lx
import modo

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
sys.path.insert(0, str(root / 'tools' / 'soak'))
out = root / 'test-results' / 'soak' / 'native_lights_wiring'
out.mkdir(parents=True, exist_ok=True)
progress = out / 'progress.txt'
report = {'rows': [], 'errors': []}

# Values to try for Modo's text channels (the others are numbers, changed as numbers).
TEXT_OTHERS = {'shadType': 'none', 'shape': 'ellipse', 'falloffType': 'inverseSquare'}
# A Modo light's channels that are not about light: the item's own bookkeeping and drawing in the viewport.
SKIP = ('drawShape', 'drawSize', 'select', 'lock', 'wireColor', 'wireOptions', 'fillOptions', 'glOn', 'glDraw', 'glAxis',
        'glSize', 'glIcon', 'glPass', 'glText', 'glSelected', 'glSolid', 'glType', 'showBBox', 'ghosting', 'drawFlags')


def snapshot():
    from moonray_modo import host
    with host.by_engine('moonray'):
        return host.snapshot()


def entity_of(scene, identity):
    return next((e for e in scene.get('entities') or [] if e.get('identity') == identity), None)


def light_of(scene, identity):
    return next((l for l in scene.get('lights') or [] if l.get('identity') == identity), None)


def locator_channels():
    """The channels every locator has (place, turn, size, links): left out of the light's own."""
    scene = modo.Scene()
    loc = scene.addItem('locator', name='wiring_locator')
    names = set(loc.channelNames)
    scene.removeItems(loc)
    return names


def other(value, name):
    """A value unlike value, for a channel of a Modo item; None to leave it."""
    if isinstance(value, bool):
        return not value
    if isinstance(value, int):
        return 1 - value if value in (0, 1) else value + 1
    if isinstance(value, float):
        return value * 2.0 if value else 0.5
    if isinstance(value, str):
        return TEXT_OTHERS.get(name) if TEXT_OTHERS.get(name) != value else None
    return None


def set_channel(item, name, value):
    item.channel(name).set(value)


def engines_judge(trace_properties, values, names, first, now):
    from moonray_modo import scene_setup
    a, b = copy.deepcopy(first), copy.deepcopy(now)
    scene_setup.configure(a, values)
    scene_setup.configure(b, values)
    return trace_properties.judge_routes(trace_properties.engines(a, values), trace_properties.engines(b, values), names)


def changed_parameters(before, after):
    pa, pb = (before or {}).get('parameters') or {}, (after or {}).get('parameters') or {}
    return sorted(k for k in set(pa) | set(pb) if pa.get(k) != pb.get(k))


def changed_light(before, after):
    if before is None or after is None:
        return ['(missing)'] if before is not after else []
    return sorted(k for k in set(before) | set(after) if k != 'matrix' and before.get(k) != after.get(k))


def make(entities, name, way, panel):
    """The light, made the way named; for a MeshLight, given the panel to emit."""
    native = entities.NATIVE_LIGHTS[name]
    if way == 'added':
        lx.eval('moonray.entity.add %s' % name)
        item = modo.Scene().selected[-1]
    else:
        lx.eval('!item.create %s' % native)
        item = modo.Scene().selected[0]
        if name == 'DiskLight':
            item.channel('shape').set('ellipse')
        modo.Scene().select(item)
        lx.eval('moonray.light.convert')
        item = modo.Scene().item(item.id)
    if name == 'MeshLight':
        try:
            item.channel(entities.CHANNEL_PREFIX + 'geometry').set(panel.id)
        except Exception:
            report['errors'].append('%s %s: geometry: %s' % (name, way, traceback.format_exc(limit=1)))
    return item


def plain_reads(native, channel_names, material_names, panel):
    """For a plain Modo light of the kind, which of its channels change what the scene read gives it."""
    scene = modo.Scene()
    lx.eval('!item.create %s' % native)
    light = scene.selected[0]
    material = next((c for c in light.children() if c.type == 'lightMaterial'), None)
    reads = {}
    first = light_of(snapshot(), light.id)
    for target, prefix, names in ((light, '', channel_names), (material, 'material:', material_names)):
        if target is None:
            continue
        for ch in names:
            try:
                was = target.channel(ch).get()
                value = other(was, ch)
                if value is None:
                    continue
                set_channel(target, ch, value)
                reads[prefix + ch] = changed_light(first, light_of(snapshot(), light.id))
                set_channel(target, ch, was)
            except Exception:
                reads[prefix + ch] = 'error'
    scene.removeItems(light, True)
    return reads


try:
    import trace_properties
    from moonray_modo import entities, scene_settings
    catalog = entities.catalog()
    names = trace_properties.xpu2_names()
    values = scene_settings.complete({})
    values['preview_buffer'] = 'beauty'
    base = locator_channels()
    scene = modo.Scene()
    panel = scene.addMesh('wiring_panel')
    geo = panel.geometry
    verts = [geo.vertices.new(p) for p in ((-.4, 1.9, -.4), (.4, 1.9, -.4), (.4, 1.9, .4), (-.4, 1.9, .4))]
    geo.polygons.new(verts)
    geo.setMeshEdits()
    began = time.time()
    plain_cache = {}
    for name in sorted(entities.NATIVE_LIGHTS):
        native = entities.NATIVE_LIGHTS[name]
        size_keys = entities.native_size_keys(name)
        for way in ('added', 'converted'):
            try:
                item = make(entities, name, way, panel)
            except Exception:
                report['errors'].append('%s %s: made: %s' % (name, way, traceback.format_exc(limit=3)))
                continue
            ident = item.id
            first = snapshot()
            mine = entity_of(first, ident)
            head = {'class': name, 'way': way, 'type': item.type, 'package': bool(item.PackageTest(entities.light_package(name))),
                    'exported': mine is not None, 'also_a_modo_light': light_of(first, ident) is not None}
            report['rows'].append(dict(head, key='(item)', result='ok' if mine and not head['also_a_modo_light'] and head['package'] else 'FAIL'))
            # The MoonRay attributes.
            for attr, spec in sorted(catalog[name]['attributes'].items()):
                row = dict(class_=name, way=way, key='mr.' + attr, kind=spec['type'])
                if attr in size_keys:
                    row['result'] = 'size: from the Modo light (see its channels)'
                    report['rows'].append(row)
                    continue
                value = trace_properties.entity_value(spec)
                if value is None:
                    row['result'] = 'not traced (%s)' % spec['type']
                    report['rows'].append(row)
                    continue
                channel = entities.CHANNEL_PREFIX + attr
                try:
                    if isinstance(value, (list, tuple)):
                        suffixes = ('.R', '.G', '.B') if spec['type'] == 'Rgb' else ('.X', '.Y', '.Z')[:len(value)]
                        was = [item.channel(channel + s).get() for s in suffixes]
                        for s, v in zip(suffixes, value):
                            set_channel(item, channel + s, float(v))
                    else:
                        was = item.channel(channel).get()
                        set_channel(item, channel, value)
                except Exception as e:
                    row['result'] = 'CHANNEL: %s' % e
                    report['rows'].append(row)
                    continue
                now = snapshot()
                changed = changed_parameters(mine, entity_of(now, ident))
                row['tried'] = value
                row['scene_read'] = changed
                if attr not in changed:
                    row['result'] = 'DEAD at the scene read' + (' (changed %s)' % changed if changed else '')
                else:
                    try:
                        judged = engines_judge(trace_properties, values, names, first, now)
                        row['reached'] = judged['reached']
                        row['result'] = judged['result']
                    except Exception as e:
                        row['result'] = 'error judging: %s' % e
                try:
                    if isinstance(value, (list, tuple)):
                        for s, v in zip(suffixes, was):
                            set_channel(item, channel + s, v)
                    else:
                        set_channel(item, channel, was)
                except Exception:
                    pass
                report['rows'].append(row)
            # The Modo light's own channels and its light material's.
            own = [c for c in item.channelNames if c not in base and not c.startswith(entities.CHANNEL_PREFIX) and c not in SKIP]
            material = next((c for c in item.children() if c.type == 'lightMaterial'), None)
            material_names = [c for c in material.channelNames if c in ('lightCol.R', 'diffuse', 'specular', 'caustics', 'subsurf',
                                                                        'scatter', 'shadCol.R', 'volumetric')] if material else []
            if native not in plain_cache:
                plain_cache[native] = plain_reads(native, own, material_names, panel)
            plain = plain_cache.get(native, {})
            for target, prefix, chans in ((item, '', own), (material, 'material:', material_names)):
                if target is None:
                    continue
                for ch in chans:
                    row = dict(class_=name, way=way, key='modo.' + prefix + ch)
                    try:
                        was = target.channel(ch).get()
                        value = other(was, ch)
                        if value is None:
                            continue
                        set_channel(target, ch, value)
                    except Exception:
                        continue
                    now = snapshot()
                    changed = changed_parameters(mine, entity_of(now, ident))
                    plain_change = plain.get(prefix + ch)
                    row.update(tried=value, scene_read=changed, plain_modo_light=plain_change)
                    if changed:
                        try:
                            judged = engines_judge(trace_properties, values, names, first, now)
                            row['result'] = 'reaches the MoonRay light (%s): %s' % (', '.join(changed), judged['result'])
                        except Exception as e:
                            row['result'] = 'error judging: %s' % e
                    elif plain_change and plain_change != 'error':
                        row['result'] = 'LOST: a plain Modo light reads it (%s), the MoonRay light does not' % ', '.join(plain_change)
                    else:
                        row['result'] = 'read by neither (Modo-only)'
                    try:
                        set_channel(target, ch, was)
                    except Exception:
                        pass
                    report['rows'].append(row)
            modo.Scene().removeItems(item, True)
            progress.write_text('%s %s done, %d rows, %.0f s' % (name, way, len(report['rows']), time.time() - began))
except Exception:
    report['errors'].append(traceback.format_exc())

for row in report['rows']:
    if 'class_' in row:
        row['class'] = row.pop('class_')
(out / 'report.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
lines = []
for row in report['rows']:
    r = str(row.get('result'))
    if r.startswith(('all engines', 'read by neither', 'size:', 'not traced', 'ok')) or r.startswith('reaches the MoonRay light') and 'all engines' in r:
        continue
    lines.append('%-13s %-9s %-34s %s' % (row.get('class'), row.get('way'), row.get('key'), r))
counts = {}
for row in report['rows']:
    r = str(row.get('result'))
    k = r.split(' (')[0].split(':')[0]
    counts[k] = counts.get(k, 0) + 1
(out / 'summary.txt').write_text('counts: %s\nerrors: %d\n\n%s\n\n%s' % (json.dumps(counts, indent=1), len(report['errors']), '\n'.join(lines),
                                                                          '\n'.join(report['errors'])), encoding='utf-8')
lx.out('native light wiring written')
