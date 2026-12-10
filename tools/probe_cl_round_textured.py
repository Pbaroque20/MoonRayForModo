# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: rounded edges with textures, from a real Modo scene. A cube whose material rounds its edges
(Rounded Edge Width) and carries a cubic-projected Checker on its colour, read by the kit as a render reads it
(host.snapshot), pickled to test-results/round-edges/textured.pkl for a renderer to draw; what was made and any
failures in test-results/round-edges/textured.json."""
import json
import pathlib
import pickle
import traceback
import lx
import modo

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results' / 'round-edges'
out.mkdir(parents=True, exist_ok=True)
result = {}
try:
    lx.eval('item.create mesh')
    lx.eval('tool.set prim.cube on')
    # A metre cube on the ground (the tool's own size here is flat).
    for name, value in (('cenX', 0.0), ('cenY', 0.5), ('cenZ', 0.0), ('sizeX', 1.0), ('sizeY', 1.0), ('sizeZ', 1.0)):
        lx.eval('tool.attr prim.cube %s %s' % (name, value))
    lx.eval('tool.apply')
    lx.eval('tool.set prim.cube off')
    scene = modo.Scene()
    material = next(item for item in scene.items('advancedMaterial'))
    result['material'] = material.name
    scene.select(material)
    lx.eval('item.channel advancedMaterial$rndWidth 0.06')
    lx.eval('item.channel advancedMaterial$rough 0.25')
    lx.eval('item.channel advancedMaterial$specAmt 0.3')
    # A Checker on the colour, cubic, small squares, above the material.
    lx.eval('shader.create checker')
    checker = next(item for item in scene.items('checker'))
    result['checker'] = checker.name
    locator = next((i for i in checker.itemGraph('shadeLoc').forward()), None)
    if locator is not None:
        scene.select(locator)
        lx.eval('item.channel txtrLocator$projType uv')
        lx.eval('item.channel txtrLocator$uvMap Texture')
        for axis in 'XYZ':
            try:
                locator.channel('size.' + axis).set(0.25)
            except Exception as exc:
                result.setdefault('size', []).append('%s: %s' % (axis, str(exc)[:60]))
    for name, values in (('color1', (0.9, 0.15, 0.1)), ('color2', (0.95, 0.9, 0.8))):
        for axis, value in zip('RGB', values):
            try:
                checker.channel(name + '.' + axis).set(value)
            except Exception as exc:
                result.setdefault('colour', []).append('%s.%s: %s' % (name, axis, str(exc)[:60]))
    from moonray_modo import host
    snapshot = host.snapshot()
    result['meshes'] = [m.get('name') for m in snapshot.get('meshes', [])]
    result['materials'] = {tag: {k: v for k, v in m.items() if k.startswith('round_edge')} for tag, m in snapshot.get('materials', {}).items()}
    result['layers'] = {tag: [l.get('kind') for l in (m.get('layers') or [])] for tag, m in snapshot.get('materials', {}).items()}
    result['warnings'] = snapshot.get('warnings', [])
    (out / 'textured.pkl').write_bytes(pickle.dumps(snapshot))
except Exception:
    result['error'] = traceback.format_exc()
(out / 'textured.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
