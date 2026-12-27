# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: First UV map in Modo itself, as a tester met it (0.6.4.2: "Missing UV values for the first UV map" with a
picture on a DwaMetalMaterial's anisotropy until a UV map was named). Four panels, each with a MoonShine material that has the
picture there and names no UV map: one with a map without UVs before its own by name, one with half its polygons in each of two
maps, one without UVs, and one with its own map alone. Each is read as the preview reads
a mesh and as Modo evaluates it, and made into MoonRay's text. test-results/first-uv-map/report.json: 'wrong' is empty where the
readings go on, with the UVs of the right map; the scene is saved beside it as uv_maps.lxo, for a render."""
import json
import os
import pathlib
import struct
import traceback
import zlib
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\first-uv-map')
out.mkdir(parents=True, exist_ok=True)
report = {'wrong': [], 'panels': {}}


def save():
    (out / 'report.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')


def picture(path, size=64):
    """Grey stripes, finer to the right, as a PNG."""
    rows = b''.join(b'\x00' + bytes(255 if (x * x // 256 + y // 16) % 2 else 40 for x in range(size)) for y in range(size))
    chunk = lambda kind, data: struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 0, 0, 0, 0)) + chunk(b'IDAT', zlib.compress(rows)) + chunk(b'IEND', b''))


SQUARE = ((0, 0), (1, 0), (1, 1), (0, 1))


def panel(name, x, maps):
    """Two quads side by side, each with corners of its own, bent so that they catch the light; maps: {name: the quads that have UVs in it}."""
    mesh = modo.Scene().addMesh(name)
    lx.eval('select.item {%s} set' % mesh.id)
    with mesh.geometry as geo:
        for q in range(2):
            geo.polygons.new([geo.vertices.new((x + 0.45 * (q + u), 0.9 * v, 0.1 * (q + u == 1))) for u, v in SQUARE])
    for key, quads in maps.items():
        with modo.Mesh(mesh).geometry as geo:
            uvs = geo.vmaps.addUVMap(key)
            for q in quads:
                for i, (u, v) in enumerate(SQUARE):
                    uvs[4 * q + i] = ((q + u) / 2.0, v)
    return mesh


def metal(mesh, image, uv_map=''):
    from moonray_modo import materials, nodes, properties
    from moonray_modo.material_override import synchronize
    lx.eval('select.item {%s} set' % mesh.id)
    before = {i.id for i in modo.Scene().iterItems()}
    material = materials.assign(kind='material.moonrayMoonShine', name=mesh.name + ' Metal')
    if material is None:
        material = next(i for i in modo.Scene().iterItems() if i.type == 'material.moonrayMoonShine' and i.id not in before)
    graph = nodes.new('DwaMetalMaterial')
    graph['nodes']['brushed'] = {'type': 'image', 'parameters': {'file': str(image), 'srgb': False, 'uv_map': uv_map}, 'inputs': {}, 'position': [0, 0]}
    graph['nodes']['surface']['inputs'].update(anisotropy='brushed', metallic_color='brushed')     # (the colour, to be seen in a render)
    graph['nodes']['surface']['parameters'].update({'roughness': 0.4})
    settings = properties.read(material)
    settings.update(native_shader='DwaMetalMaterial', node_graph=graph, node_override=True)
    properties.write(material, synchronize(settings, graph))
    return material


def read(label, evaluated):
    """The scene as it is given to MoonRay, and what its text holds."""
    from moonray_modo import host, rdla
    held = {}
    try:
        taken = host.snapshot(evaluated_geometry=evaluated)
        held['notices'] = [str(w)[:260] for w in taken.get('warnings') or [] if 'UV' in str(w)]
        text = rdla.scene_text(taken, taken['width'], taken['height'], 4, 0, 'x.exr')
        held['anisotropy wired'] = text.count('["anisotropy"] = bind(')
        # Each polygon's UVs, corner by corner: what its picture is laid by.
        held['uvs'] = {}
        for m in taken.get('meshes') or []:
            corners, laid, at = [len(f) for f in m['faces']], list(m.get('uvs') or []), 0
            for count in corners:
                held['uvs'].setdefault(str(m['name'])[:40], []).append([tuple(round(float(c), 3) for c in uv) for uv in laid[at:at + count]])
                at += count
        (out / (label + '.rdla')).write_text(text, encoding='utf-8')
    except Exception:
        held['error'] = traceback.format_exc()[-1500:]
        report['wrong'].append([label, held['error'].strip().splitlines()[-1]])
    report['panels'][label] = held
    save()
    return held


try:
    lx.eval('scene.new')
    image = out / 'brushed.png'
    picture(image)
    first = panel('Empty first', -2.2, {'Aaa': (), 'UVMap': (0, 1)})
    halves = panel('Half and half', -1.1, {'Left': (0,), 'Right': (1,)})
    none = panel('No UVs', 0.0, {})
    own = panel('Its own', 1.1, {'Texture': (0, 1)})
    report['maps'] = {mesh.name: [m.name for m in mesh.geometry.vmaps.uvMaps] for mesh in (first, halves, none, own)}
    made = [metal(mesh, image) for mesh in (first, halves, none, own)]
    report['materials'] = [m.name for m in made]
    camera = modo.Scene().renderCamera
    camera.position.set((-0.1, 0.45, 6.4)), camera.rotation.set((0.0, 0.0, 0.0))
    render = modo.Scene().renderItem
    for name, value in (('resX', 640), ('resY', 240), ('first', 1), ('last', 1)):
        render.channel(name).set(value)
    read('as the preview reads it', False)
    read('as Modo evaluates it', True)
    lx.eval('!scene.saveAs {%s} $LXOB false' % (out / 'uv_maps.lxo'))
    report['saved'] = True
except Exception:
    report['error'] = traceback.format_exc()
save()
lx.eval('!app.quit')
