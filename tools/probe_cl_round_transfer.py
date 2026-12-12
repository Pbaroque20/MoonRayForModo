# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: MoonRay > Transfer Modo Rounded Edges Values to MoonRay Meshes (kit round_transfer.py, the geometry
adapter's MR_round_edges_transfer, native-modo/round_transfer.cpp). A new scene of five meshes:
- box: its material rounds (5 mm, 30 degrees, Same Surface Only);
- two: two materials that round differently (2 mm at 40 degrees, 4 mm at 20): the widest is taken, and said;
- plain: its material does not round;
- tabbed: its material does not round, its MoonRay tab rounds already (10 mm) beside a setting of its own (crypto_name);
- smooth: a subdivision surface whose material rounds (3 mm).
The survey, then Transfer (every mesh's tab read back), Undo, Transfer of the selected meshes only, Remove; each tab's
values read back as the kit reads them (options.object_values). Writes test-results/round-edges/transfer.json."""
import json
import math
import pathlib
import traceback
import lx
import modo

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results' / 'round-edges'
out.mkdir(parents=True, exist_ok=True)
report = {}


def tag_of(item):
    try:
        return item.readTag('MRAY')
    except (LookupError, RuntimeError):
        return None


def tabs(scene):
    from moonray_modo import options, properties
    found = {}
    for item in scene.items('mesh', superType=False):
        raw = properties.read(item)
        values = options.object_values(raw)   # raises where a type is wrong: the kit could not read the tab
        found[item.name] = {'raw': {k: raw[k] for k in sorted(raw) if k.startswith('round_') or k == 'crypto_name'},
                            'width': values['round_width'], 'angle': values['round_angle'], 'same': values['round_same_surface'],
                            'tag': tag_of(item)}
    return found


MATERIALS = (('probe_round', 0.005, 30.0, True), ('probe_two_a', 0.002, 40.0, False), ('probe_two_b', 0.004, 20.0, False),
             ('probe_plain', 0.0, 40.0, False), ('probe_smooth', 0.003, 40.0, False))


def groups(scene):
    """Each material's group and material, made as an artist's (poly.setMaterial: a group and a material in the Shader
    Tree, below the Base Shader) on a palette mesh of one polygon made first, so that no other mesh's polygons are
    tagged by it; each material's rounding set."""
    palette = scene.addMesh('palette')
    with palette.geometry as geo:
        geo.polygons.new([geo.vertices.new(p) for p in ((-9, 0, -1), (-9, 0, 1), (-8, 0, 1), (-8, 0, -1))])
    for tag, width, angle, same in MATERIALS:
        lx.eval('select.item {%s} set' % palette.id)
        lx.eval('select.typeFrom polygon')
        lx.eval('select.all')
        lx.eval('poly.setMaterial {%s} {0.5 0.5 0.5} 0.8 0.0 true false false' % tag)
        lx.eval('select.typeFrom item')
        material = [m for m in scene.items('advancedMaterial') if m.parent is not None and tag in (m.parent.name or '')][-1]
        material.channel('rndWidth').set(width)
        material.channel('rndAngle').set(math.radians(angle))
        material.channel('rndSame').set(1 if same else 0)
    lx.eval('select.drop item')
    return palette


def mesh_with(scene, name, x, tags):
    """A mesh of one quad for each tag, side by side, its polygons tagged through the geometry (no selection)."""
    mesh = scene.addMesh(name)
    with mesh.geometry as geo:
        for k, tag in enumerate(tags):
            polygon = geo.polygons.new([geo.vertices.new(p) for p in ((x + 2 * k, 0, -1), (x + 2 * k, 0, 1), (x + 2 * k + 1.5, 0, 1), (x + 2 * k + 1.5, 0, -1))])
            polygon.materialTag = tag
    return mesh


def polygons_of(scene):
    found = {}
    for item in scene.items('mesh', superType=False):
        found[item.name] = [p.materialTag for p in item.geometry.polygons]
    return found


# Arguments (lx.args): 'setup' makes the scene and stops (Undo is tried as commands of its own, between the steps: inside
# a script Modo refuses app.undo); 'check <label>' writes every tab to transfer-<label>.json; none: the whole test.
step = list(lx.args() or [])
if step and step[0] == 'check':
    found = tabs(modo.Scene())
    (out / ('transfer-%s.json' % (step[1] if len(step) > 1 else 'check'))).write_text(json.dumps(found, indent=1, default=str), encoding='utf-8')
try:
    if step and step[0] == 'check':
        raise SystemExit  # caught below: the check is all
    from moonray_modo import round_transfer, properties, options
    lx.eval('scene.new')
    scene = modo.Scene()
    palette = groups(scene)
    # The subdivision surface first, converted by Modo's own command while it is the only mesh with polygons besides the
    # palette (whose polygon may be converted with it).
    smooth = mesh_with(scene, 'smooth', 18, ['probe_smooth'])
    lx.eval('select.item {%s} set' % smooth.id)
    lx.eval('select.typeFrom polygon')
    lx.eval('select.all')
    lx.eval('poly.convert face subpatch true')
    lx.eval('select.typeFrom item')
    lx.eval('select.drop item')
    box = mesh_with(scene, 'box', 0, ['probe_round'])
    two = mesh_with(scene, 'two', 4, ['probe_two_a', 'probe_two_b'])
    plain = mesh_with(scene, 'plain', 10, ['probe_plain'])
    tabbed = mesh_with(scene, 'tabbed', 14, ['probe_plain'])
    report['polygons'] = polygons_of(scene)
    if step and step[0] == 'setup':
        raise SystemExit
    # Diagnostics: each group's tag channels as Modo gives them, and what MR_shader_stacks says applies to box's surface.
    report['masks'] = {}
    for mask in scene.items('mask', superType=False):
        entry = {}
        for name in ('ptyp', 'ptag', 'enable', 'render'):
            try:
                value = mask.channel(name).get()
                entry[name] = [value, type(value).__name__]
            except Exception as exc:
                entry[name] = 'error %s' % exc
        try:
            raw = lx.object.Item(mask)
            kinds = {}
            for name in ('ptyp', 'ptag'):
                index = raw.ChannelLookup(name)
                kinds[name] = [raw.ChannelType(index), raw.ChannelStorageType(index) if hasattr(raw, 'ChannelStorageType') else None]
            entry['types'] = kinds
            entry['symbols'] = {'string': lx.symbol.i_TYPE_STRING, 'integer': lx.symbol.i_TYPE_INTEGER, 'object': lx.symbol.i_TYPE_OBJECT,
                                'float': lx.symbol.i_TYPE_FLOAT}
        except Exception as exc:
            entry['types'] = 'error %s' % exc
        entry['children'] = [(child.name, child.type) for child in mask.children()]
        entry['parent'] = mask.parent.type if mask.parent else None
        report['masks'][mask.name] = entry
    try:
        import ctypes
        from moonray_modo.evaluated import _load
        bridge = _load()
        call = bridge.MR_shader_stacks
        call.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_char_p]
        call.restype = ctypes.c_char_p
        layers = ';'.join(m.id for m in scene.items('advancedMaterial'))
        request = '%s\tprobe_round\t\t%s' % (box.id, layers)
        held = scene.scene if hasattr(scene, 'scene') else scene
        report['stacks_answer'] = (call(ctypes.c_void_p(held.__peekobj__()), float(lx.service.Selection().GetTime()), request.encode()) or b'').decode()
        report['stacks_names'] = {m.id: m.name for m in scene.items('advancedMaterial')}
    except Exception as exc:
        report['stacks_error'] = str(exc)
    # The tabbed mesh's own MoonRay tab, as its Object tab would write it: rounded at 10 mm, and a Cryptomatte name.
    properties.write(tabbed, options.object_values({'round_width': 0.01, 'crypto_name': 'keep me'}))
    report['before'] = tabs(scene)
    report['survey'] = [repr(row) for row in round_transfer.run(round_transfer.SURVEY)]
    lx.eval('moonray.roundEdges.transfer 1 0')
    report['transfer_report'] = list(round_transfer.LAST_REPORT)
    report['after_transfer'] = tabs(scene)
    try:
        lx.eval('app.undo')
        report['after_undo'] = tabs(scene)
    except Exception as exc:
        report['undo_error'] = str(exc)
    # Of the selected meshes only: box and plain selected.
    lx.eval('select.item {%s} set' % box.id)
    lx.eval('select.item {%s} add' % plain.id)
    lx.eval('moonray.roundEdges.transfer 1 1')
    report['selected_report'] = list(round_transfer.LAST_REPORT)
    report['after_selected'] = tabs(scene)
    lx.eval('select.drop item')
    lx.eval('moonray.roundEdges.transfer 1 0')
    lx.eval('moonray.roundEdges.transfer 2 0')
    report['remove_report'] = list(round_transfer.LAST_REPORT)
    report['after_remove'] = tabs(scene)
    lx.eval('moonray.roundEdges.transfer 2 0')
    report['remove_again_report'] = list(round_transfer.LAST_REPORT)
except SystemExit:
    pass
except Exception:
    report['error'] = traceback.format_exc()[-3000:]
if not step:
    (out / 'transfer.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
