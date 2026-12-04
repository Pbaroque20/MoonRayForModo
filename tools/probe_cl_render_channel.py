# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: how a channel can be keyed per frame from Python so that it reads its keys back (the soak grid keyed
with channel.set(value, time=, key=True), which made no keys). Three ways, on a mesh's Render channel and on a material's
Roughness: set() with the scene's action, set() with the default (edit) action, and the select.time / channel commands.
Writes test-results/soak/render-channel.json."""
import json
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\soak\render-channel.json')
result = {}
scene = modo.Scene()
fps = float(scene.fps)
plan_render = {1: 'off', 2: 'on', 3: 'off', 4: 'on'}
plan_rough = {1: 0.1, 2: 0.9, 3: 0.2, 4: 0.8}


def read(channel, plan):
    return {frame: str(channel.get(time=frame / fps)) for frame in plan}


def try_way(name, setter):
    entry = {}
    try:
        mesh = scene.addMesh('probe_' + name)
        setter(mesh, 'render', plan_render)
        entry['render'] = read(mesh.channel('render'), plan_render)
        lx.eval('select.item {%s} set' % mesh.id)
        lx.eval('poly.setMaterial {probe_%s} {0.5 0.5 0.5} 0.8 0.0 true false false' % name) if False else None
        material = scene.addItem('advancedMaterial')
        setter(material, 'rough', plan_rough)
        entry['rough'] = read(material.channel('rough'), plan_rough)
        entry['animated'] = bool(mesh.channel('render').isAnimated) if hasattr(mesh.channel('render'), 'isAnimated') else None
    except Exception:
        entry['error'] = traceback.format_exc(limit=3)
    result[name] = entry


def scene_action(item, key, plan):
    for frame, value in plan.items():
        item.channel(key).set(value, time=frame / fps, key=True, action=lx.symbol.s_ACTIONLAYER_ANIM)


def default_action(item, key, plan):
    for frame, value in plan.items():
        item.channel(key).set(value, time=frame / fps, key=True)


def commands(item, key, plan):
    for frame, value in plan.items():
        lx.eval('select.time %f' % (frame / fps))
        lx.eval('item.channel {%s:%s} {%s}' % (item.id, key, value))
        lx.eval('channel.key mode:add channel:{%s:%s}' % (item.id, key))


for name, way in (('scene_action', scene_action), ('default_action', default_action)):
    try_way(name, way)
# The Render channel's numbers: each set alone, read back as text; then keyed as numbers.
numbers = {}
mesh = scene.addMesh('probe_numbers')
for number in (0, 1, 2):
    mesh.channel('render').set(number)
    numbers[number] = str(mesh.channel('render').get())
result['numbers'] = numbers
from moonray_modo.host import render_visible
keyed = scene.addMesh('probe_keyed_numbers')
plan = {1: 2, 2: 1, 3: 2, 4: 1}
for frame, value in plan.items():
    keyed.channel('render').set(value, time=frame / fps, key=True)
result['keyed_numbers'] = {frame: str(keyed.channel('render').get(time=frame / fps)) for frame in plan}
seen = {}
for frame in plan:
    lx.eval('select.time %f' % (frame / fps))
    seen[frame] = bool(render_visible(keyed))
result['keyed_numbers_render_visible'] = seen
out.write_text(json.dumps(result, indent=1), encoding='utf-8')
lx.eval('app.quit')
