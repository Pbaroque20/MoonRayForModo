# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: does MoonLightIPR's realtime picture follow a material's presence? (the user, 2026-12-21: "moonlightIPR sometimes
relays stale image data after change, such as presence. it stays stuck"). A new scene: a red cube on a grey floor, seen
by the render camera; the preview on MoonLightIPR with realtime on, as an artist has it. The cube's material Dissolve is
then changed by Modo's own command (item.channel, as the Properties panel does), one value at a time with time to
settle, then in a burst a tenth of a second apart ending on a known value. After each: the picture over the cube (its
mean colour), over the floor, the status line, and the scene ids the session was sent and has shown. A stale picture is
one that stays as it was though the Dissolve changed.

Then a texture on the presence (the user: "Texture on presence ... the stuck picture updates unreliably. sometimes it
never updates"): a Checker on the cube's Dissolve, then an image of stripes (and a second one swapped in), each edited
as an artist would (the layer's opacity, enable, invert, the image swapped) and each state come back to; each step's
state is named (state_key), so tools/check_moonlightipr_presence.py can tell a picture that stayed as it was from one
that changed, and hold a state come back to against its first picture. PROBE_PHASES: dissolve,checker,image (all).
Writes test-results/moonlightipr-presence/ (report.json, a PNG per step); Modo then quits."""
import json
import os
import pathlib
import shutil
import time
import traceback

import lx
import modo
from PySide2 import QtCore

OUT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\moonlightipr-presence')
shutil.rmtree(str(OUT), ignore_errors=True)
OUT.mkdir(parents=True, exist_ok=True)
SETTLE = float(os.environ.get('PROBE_SETTLE', '5'))
STEPS = [0.5, 1.0, 0.0, 0.75, 0.25, 0.0, 0.9, 0.0]
BURST = [0.2, 0.8, 0.4, 1.0, 0.6, 0.3]          # a tenth of a second apart; the last one stands
PHASES = (os.environ.get('PROBE_PHASES') or 'dissolve,checker,image').split(',')
# PROBE_FOLLOW_DRAGS=1: Preview Preferences' Follow drags on (moonlightipr/follow_drags), as an artist may have it: only
# then is an edit made with the mouse button down taken up before the release (panel._live_tick).
FOLLOW_DRAGS = os.environ.get('PROBE_FOLLOW_DRAGS') == '1'
# PROBE_SCENE: a scene of the user's opened as it is (never saved) in place of the cube (the user, 2026-12-21: "use the
# library scene ... and press invert to presence"): its texture layers on presence (effect Dissolve) are listed, and
# Invert pressed on one (PROBE_LAYER: its name; else the first enabled), as a click and with the mouse button held; the
# signature is then of the whole picture. Phase 'scene-invert'.
SCENE = os.environ.get('PROBE_SCENE')
PROBE_LAYER = os.environ.get('PROBE_LAYER')
result = {'steps': [], 'errors': []}
held = {}


def save():
    (OUT / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def later(ms, step):
    def run():
        try:
            step()
        except Exception:
            result['errors'].append(step.__name__ + ': ' + traceback.format_exc())
            finish()
        save()
    QtCore.QTimer.singleShot(int(ms), run)


def open_scene():
    """PROBE_SCENE opened as it is; the image nodes wired to a material graph's presence found (PROBE_LAYER: only those
    whose file or material name holds it). Invert is pressed on them as the graph editor writes it (press_invert)."""
    lx.eval('!scene.open {%s} normal' % SCENE)
    scene = modo.Scene()
    from moonray_modo import properties
    found = []
    for item in scene.items('advancedMaterial'):
        try:
            graph = properties.read(item).get('node_graph')
        except Exception:
            continue
        if not isinstance(graph, dict):
            continue
        root = graph.get('nodes', {}).get(graph.get('root'), {})
        node = (root.get('inputs') or {}).get('presence')
        image = graph['nodes'].get(node) if node else None
        if not image or image.get('type') != 'image':
            continue
        entry = {'material': item.name, 'id': item.id, 'node': node, 'file': image['parameters'].get('file'),
                 'invert': bool(image['parameters'].get('invert')), 'albedo_same_file': any(
                     graph['nodes'].get((root.get('inputs') or {}).get('albedo'), {}).get('parameters', {}).get('file') == image['parameters'].get('file')
                     for _ in [0])}
        if PROBE_LAYER and PROBE_LAYER.lower() not in (str(entry['file']) + entry['material']).lower():
            continue
        found.append(entry)
    result['presence_nodes'] = found
    if not found:
        raise RuntimeError('no image node on a presence in %s' % SCENE)
    held['presence_nodes'] = found
    held['inverted_at_start'] = False
    lx.eval('moonray.page preview')
    later(8000, start)


def form_invert(flip):
    """The presence image's Invert set from the material's Properties form, as clicking its checkbox there does."""
    entry = held['presence_nodes'][0]
    if not held.get('form_command'):
        from moonray_modo import shader_library
        catalog = shader_library.catalog()
        shader = 'DwaBaseMaterial'
        i = ([''] + sorted(catalog)).index(shader)
        j = sorted(catalog[shader]['attributes']).index('presence')
        held['form_command'] = 'moonray.material.invert%d_%d' % (i, j)
    lx.eval('select.item {%s} set' % entry['id'])
    value = (not entry['invert']) if flip else entry['invert']
    lx.eval('%s %s' % (held['form_command'], 'true' if value else 'false'))


def press_invert(flip):
    """Invert on each presence image node turned over from how the scene opened (flip) or back, written as the graph
    editor writes a change (node_editor: the form noted for the preview, then moonray.material.applyGraph)."""
    from moonray_modo import nodes, properties
    scene = modo.Scene()
    for entry in held['presence_nodes']:
        item = scene.item(entry['id'])
        settings = properties.read(item)
        graph = json.loads(json.dumps(settings['node_graph']))
        graph['nodes'][entry['node']]['parameters']['invert'] = (not entry['invert']) if flip else entry['invert']
        nodes.FORMS.setdefault(item.id, nodes.material_form(settings))
        settings['node_graph'] = graph
        lx.eval('moonray.material.applyGraph {%s} %s' % (item.id, properties.encode(settings)))


def build():
    """At load (as the soak's suites build): from a timer Modo refused some channel writes."""
    if SCENE:
        open_scene()
        return
    scene = modo.Scene()
    for name, size, centre in (('Floor', (6.0, 0.1, 6.0), (0.0, -0.05, 0.0)), ('Cube', (1.0, 1.0, 1.0), (0.0, 0.5, 0.0))):
        mesh = scene.addMesh(name)
        lx.eval('select.item {%s} set' % mesh.id)
        lx.eval('tool.set prim.cube on')
        lx.eval('tool.reset')
        for axis, value in zip(('sizeX', 'sizeY', 'sizeZ', 'cenX', 'cenY', 'cenZ'), size + centre):
            lx.eval('tool.attr prim.cube %s %s' % (axis, value))
        lx.eval('tool.doApply')
        lx.eval('tool.set prim.cube off')
        lx.eval('select.item {%s} set' % mesh.id)
        # The material poly.setMaterial makes (inside a group of its own, under a name of Modo's choosing): the one new.
        before = {m.id for m in scene.items('advancedMaterial')}
        lx.eval('poly.setMaterial {%s}' % name.lower())
        made = [m for m in scene.items('advancedMaterial') if m.id not in before]
        held[name] = mesh
        if made:
            held[name + ' material'] = made[0]
            # Red for the cube, mid grey for the floor: the default light on white clipped the picture to white.
            colour = (0.8, 0.1, 0.1) if name == 'Cube' else (0.18, 0.18, 0.18)
            for axis, value in zip('RGB', colour):
                made[0].channel('diffCol.' + axis).set(value)
    if 'Cube material' in held:
        held['material'] = held['Cube material']
    camera = scene.renderCamera
    # Level with the cube's middle, so it sits in the middle of the picture and the floor below it.
    camera.position.set((0.0, 0.5, 3.5))
    camera.rotation.set((0.0, 0.0, 0.0), degrees=True)
    render = scene.renderItem
    render.channel('resX').set(480)
    render.channel('resY').set(270)
    result['material'] = held['material'].name if 'material' in held else None
    lx.eval('moonray.page preview')
    later(5000, start)


def panel():
    from moonray_modo.panel import live_panels
    return next(iter(live_panels()))


def start():
    p = held['panel'] = panel()
    if FOLLOW_DRAGS:
        # On this panel alone: the preference itself is in the registry, which the user's own Modo reads.
        p._ipr_drags = lambda: True
    result['follow_drags'] = p._ipr_drags()
    # What the panel decided of each material edit (_materials_as_rendered: True, the picture stands), and with what.
    judged = p._materials_as_rendered

    def traced(items, channels):
        answer = judged(items, channels)
        try:
            kinds = sorted(modo.Scene().item(i).type for i in items)
        except Exception:
            kinds = sorted(items)
        result.setdefault('judged', []).append({'t': round(time.monotonic() - held.get('began', 0), 2), 'state': held.get('state'),
                                                'items': kinds, 'channel_marks': len(set(items) & set(channels)), 'stands': answer})
        return answer
    p._materials_as_rendered = traced
    p.preview_engine.setCurrentIndex(p.preview_engine.findData('moonlightipr'))
    if not p.rt.isChecked():
        p.rt.click()
    result['engine'] = p.preview_engine.currentData()
    held['began'] = time.monotonic()
    held['steps'] = list(STEPS) if 'dissolve' in PHASES else []
    held['state'] = 'dissolve 0'
    if SCENE:
        # A scene of the user's: realtime's first picture waited for (its textures converted, its meshes packed).
        held['state'] = 'scene as opened'
        later(SETTLE * 1000, first_picture)
        return
    if 'dissolve' in PHASES:
        later(SETTLE * 2000, look_then_next)
    else:
        later(SETTLE * 2000, lambda: (observe('start', 0.0), later(200, texture_phase)))


def first_picture():
    p = held['panel']
    session = getattr(p.renderer, 'moonlightipr', None)
    shown = getattr(session, 'frame_shown', None)
    took = time.monotonic() - held['began']
    if (shown is None or shown != getattr(session, 'current', None)) and took < 600:
        later(2000, first_picture)
        return
    result['first_picture_seconds'] = round(took, 1)
    # Left to refine before the first look.
    later(SETTLE * 1000, lambda: (observe('start', None), later(200, texture_phase)))


def region(image, fx0, fy0, fx1, fy1):
    """The mean colour (0-255) of a part of the preview's picture, given as fractions of its size."""
    w, h = image.width(), image.height()
    if not w or not h:
        return None
    total, n = [0, 0, 0], 0
    for y in range(int(fy0 * h), int(fy1 * h), 2):
        for x in range(int(fx0 * w), int(fx1 * w), 2):
            c = image.pixelColor(x, y)
            total[0] += c.red(); total[1] += c.green(); total[2] += c.blue(); n += 1
    return [round(v / max(n, 1), 1) for v in total]


def signature(image):
    """The cube's part of the picture as a 4 x 4 grid of mean red values: two patterns of one mean colour told apart.
    With PROBE_SCENE, the whole picture as an 8 x 8 grid of mean grey values."""
    if SCENE:
        cells = []
        for j in range(16):
            for i in range(16):
                cell = region(image, i / 16.0, j / 16.0, (i + 1) / 16.0, (j + 1) / 16.0)
                cells.append(round(sum(cell) / 3.0, 1) if cell else None)
        return cells
    grid = []
    for j in range(4):
        for i in range(4):
            cell = region(image, 0.45 + 0.025 * i, 0.42 + 0.04 * j, 0.45 + 0.025 * (i + 1), 0.42 + 0.04 * (j + 1))
            grid.append(cell[0] if cell else None)
    return grid


def observe(label, dissolve):
    p = held['panel']
    image = p.preview.image
    session = getattr(getattr(p, 'renderer', None), 'moonlightipr', None) or getattr(getattr(p, 'renderer', None), 'session', None)
    entry = {'step': label, 'dissolve': dissolve, 'seconds': round(time.monotonic() - held['began'], 2),
             'cube': region(image, 0.45, 0.42, 0.55, 0.58), 'floor': region(image, 0.05, 0.85, 0.25, 0.95),
             'status': p.status.text(),
             'channel_now': held['material'].channel('dissAmt').get() if 'material' in held else None,
             'session_current': getattr(session, 'current', None), 'session_sent': (getattr(session, 'sent', None) or {}).get('id'),
             'session_latest': (getattr(session, 'latest', None) or {}).get('id') if getattr(session, 'latest', None) else None,
             'frame_shown': getattr(session, 'frame_shown', None), 'done': getattr(session, 'done', None),
             'state_key': held.get('state'), 'signature': signature(image)}
    before = result['steps'][-1]['signature'] if result['steps'] else None
    if before and entry['signature']:
        # The most any part of the picture changed since the look before (0-255).
        entry['most_changed'] = round(max(abs(a - b) for a, b in zip(entry['signature'], before) if a is not None and b is not None), 1)
        # How many parts of the picture changed by more than noise: one icon inverted changes few, five change more.
        entry['changed_cells'] = sum(1 for a, b in zip(entry['signature'], before) if a is not None and b is not None and abs(a - b) > 4)
    if held.get('form_command'):
        # The form's Invert as Modo's Properties panel asks it, beside the image node's own in the material's graph.
        from moonray_modo import properties
        try:
            entry['form_invert'] = lx.eval(held['form_command'] + ' ?')
        except Exception as exc:
            entry['form_invert'] = 'error: %s' % exc
        node = held['presence_nodes'][0]
        graph = properties.read(modo.Scene().item(node['id'])).get('node_graph') or {}
        entry['node_invert'] = (graph.get('nodes', {}).get(node['node'], {}).get('parameters') or {}).get('invert')
    image.save(str(OUT / ('%02d-%s.png' % (len(result['steps']), label))))
    result['steps'].append(entry)


def set_dissolve(value):
    lx.eval('select.item {%s} set' % held['material'].id)
    lx.eval('item.channel advancedMaterial$dissAmt %s' % value)


def look_then_next():
    if not result['steps']:
        observe('start', 0.0)
    if held['steps']:
        value = held['steps'].pop(0)
        set_dissolve(value)
        held['value'] = value
        held['state'] = 'dissolve %g' % value
        later(500, lambda: observe('early-%g' % value, value))
        later(SETTLE * 1000, settled)
        return
    burst(list(BURST))


def settled():
    observe('settled-%g' % held['value'], held['value'])
    later(200, look_then_next)


# -- a texture on the presence ----------------------------------------------------------------------------------------
def stripes(path, vertical):
    """Black and white stripes, 8 of them, as a PNG: the Dissolve's texture (white dissolves)."""
    from PySide2 import QtGui
    image = QtGui.QImage(256, 256, QtGui.QImage.Format_RGB32)
    for y in range(256):
        for x in range(256):
            on = ((x if vertical else y) // 32) % 2
            image.setPixelColor(x, y, QtGui.QColor(255, 255, 255) if on else QtGui.QColor(0, 0, 0))
    image.save(str(path))
    return path


def add_texture(kind, clip=None):
    """A layer of kind in the cube's material group, above its material, on its Dissolve, laid by its UVs."""
    group = held['material'].parent
    lx.eval('item.create %s' % kind)
    layer = modo.Scene().selected[0]
    lx.eval('texture.parent {%s} %d item:{%s}' % (group.id, len(group.children()), layer.id))
    lx.eval('select.item {%s} set' % layer.id)
    lx.eval('item.channel effect dissolve')
    if clip is not None:
        lx.eval('texture.setIMap {%s}' % clip.id)
        # Laid by the cube's UV map, as the soak's image layers are (an Image Map with none chosen was left out).
        locator = next(i for i in layer.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator')
        lx.eval('select.item {%s} set' % locator.id)
        lx.eval('item.channel projType uv')
        lx.eval('item.channel uvMap Texture')
        lx.eval('select.item {%s} set' % layer.id)
    return layer


def on_layer(name, value):
    lx.eval('select.item {%s} set' % held['layer'].id)
    lx.eval('item.channel %s %s' % (name, value))


def texture_steps(phase):
    """(label, state, action) for a phase: the state names what the picture should be, so a state come back to is one."""
    def new_checker():
        held['layer'] = add_texture('checker')
    def new_image():
        held['clips'] = {}
        for key, vertical in (('A', True), ('B', False)):
            path = stripes(OUT / ('stripes_%s.png' % key), vertical)
            lx.eval('clip.addStill {%s}' % path)
            held['clips'][key] = next(c for c in modo.Scene().items('videoStill', superType=False)
                                      if os.path.normcase(str(c.channel('filename').get() or '')) == os.path.normcase(str(path)))
        held['layer'] = add_texture('imageMap', held['clips']['A'])
    def swap(key):
        lx.eval('select.item {%s} set' % held['layer'].id)
        lx.eval('texture.setIMap {%s}' % held['clips'][key].id)
    common = [('opacity-0.5', phase + ' half', lambda: on_layer('opacity', 0.5)),
              ('opacity-0', 'none', lambda: on_layer('opacity', 0.0)),
              ('opacity-1', phase + ' on', lambda: on_layer('opacity', 1.0)),
              ('disabled', 'none', lambda: on_layer('enable', 'false')),
              ('enabled', phase + ' on', lambda: on_layer('enable', 'true')),
              ('inverted', phase + ' inverted', lambda: on_layer('invert', 'true')),
              ('not-inverted', phase + ' on', lambda: on_layer('invert', 'false'))]
    if phase == 'scene-invert':
        # The scene's presence layer: Invert pressed as a click (twice each way), then with the button held (four times
        # each way). Its state named from how it started.
        flip, back = 'scene inverted', 'scene as opened'
        steps = []
        for n in range(3):
            steps += [('invert-%d' % n, flip, lambda: press_invert(True)), ('back-%d' % n, back, lambda: press_invert(False))]
        for n in range(2):
            steps += [('held-invert-%d' % n, flip, lambda: held_click(lambda: press_invert(True))),
                      ('held-back-%d' % n, back, lambda: held_click(lambda: press_invert(False)))]
        return steps
    if phase == 'form-invert':
        # Invert ticked in the material's Properties form (moonray.material.invert<i>_<j>), not in the graph: the
        # form shows the image node's own, and ticking it there writes the node.
        steps = []
        for n in range(2):
            steps += [('form-invert-%d' % n, 'scene inverted', lambda: form_invert(True)),
                      ('form-back-%d' % n, 'scene as opened', lambda: form_invert(False))]
        return steps
    if phase == 'held-drag':
        # The material's Dissolve dragged as a slider is: several values with the mouse button down, let go after the
        # last. Each drag ends at a value of its own, the picture to show it.
        steps = []
        for n, values in enumerate(([0.2, 0.4, 0.6, 0.8], [0.6, 0.3, 0.1, 0.0], [0.3, 0.6, 0.9, 1.0], [0.7, 0.4, 0.2, 0.0],
                                    [0.25, 0.5], [0.25, 0.0])):
            steps.append(('drag-%d-to-%g' % (n, values[-1]), 'dissolve %g' % values[-1], lambda v=values: held_drag(v)))
        return steps
    if phase in ('held-checker', 'held-image'):
        # Invert as a click on its checkbox makes it: changed while the mouse button is still down (interaction.dragging
        # held true for 250 ms about it), realtime waiting for the release. Before the fix (changes.put_back) the
        # second and later of these were left unrendered.
        kind = phase.split('-')[1]
        first = new_checker if kind == 'checker' else new_image
        inv, on = phase + ' inverted', phase + ' on'
        steps = [(kind + '-added', on, first)]
        for n in range(4):
            steps += [('held-inverted-%d' % n, inv, lambda: held_click(lambda: on_layer('invert', 'true'))),
                      ('held-not-inverted-%d' % n, on, lambda: held_click(lambda: on_layer('invert', 'false')))]
        return steps + [(kind + '-off', 'none', lambda: on_layer('enable', 'false'))]
    if phase in ('invert-checker', 'invert-image'):
        # Invert again and again (the user, 2026-12-21: "it's when i apply the invert option where moonlight has trouble
        # updating"): each left to settle, then quick runs ending each way, then with the layer at half opacity.
        kind = phase.split('-')[1]
        first = new_checker if kind == 'checker' else new_image
        inv, on = phase + ' inverted', phase + ' on'
        steps = [(kind + '-added', on, first)]
        for n in range(3):
            steps += [('inverted-%d' % n, inv, lambda: on_layer('invert', 'true')), ('not-inverted-%d' % n, on, lambda: on_layer('invert', 'false'))]
        steps += [('quick-ending-inverted', inv, lambda: quick(['true', 'false', 'true', 'false', 'true'])),
                  ('quick-ending-not-inverted', on, lambda: quick(['false', 'true', 'false', 'true', 'false'])),
                  ('half-opacity', phase + ' half', lambda: on_layer('opacity', 0.5)),
                  ('half-inverted', phase + ' half inverted', lambda: on_layer('invert', 'true')),
                  ('half-not-inverted', phase + ' half', lambda: on_layer('invert', 'false')),
                  ('full-opacity', on, lambda: on_layer('opacity', 1.0)),
                  ('inverted-last', inv, lambda: on_layer('invert', 'true')),
                  (kind + '-off', 'none', lambda: on_layer('enable', 'false'))]
        return steps
    if phase == 'checker':
        return [('checker-added', 'checker on', new_checker)] + common + [('checker-off', 'none', lambda: on_layer('enable', 'false'))]
    return ([('image-added', 'image on', new_image)] + common
            + [('swapped-to-B', 'image B', lambda: swap('B')), ('swapped-to-A', 'image on', lambda: swap('A')),
               ('swapped-to-B-again', 'image B', lambda: swap('B')), ('image-off', 'none', lambda: on_layer('enable', 'false'))])


def held_click(action, hold_ms=250):
    """action done as though the mouse button were down (as a click on a checkbox has it), let go hold_ms later."""
    from moonray_modo import interaction
    original = held.setdefault('dragging', interaction.dragging)
    polls = result.setdefault('held_polls', [])
    polls.append(0)

    def pressed():
        polls[-1] += 1
        return True
    interaction.dragging = pressed
    try:
        action()
    finally:
        QtCore.QTimer.singleShot(hold_ms, lambda: setattr(interaction, 'dragging', original))


def held_drag(values, step_ms=100):
    """The material's Dissolve set to each of values step_ms apart with the mouse button down, let go after the last."""
    from moonray_modo import interaction
    original = held.setdefault('dragging', interaction.dragging)
    polls = result.setdefault('held_polls', [])
    polls.append(0)

    def pressed():
        polls[-1] += 1
        return True
    interaction.dragging = pressed
    for n, value in enumerate(values):
        QtCore.QTimer.singleShot(step_ms * n, lambda v=value: set_dissolve(v))
    QtCore.QTimer.singleShot(step_ms * len(values) + 50, lambda: setattr(interaction, 'dragging', original))


def quick(values):
    """Invert set to each of values 150 ms apart (the first now), as fast clicks on the checkbox would."""
    for n, value in enumerate(values):
        QtCore.QTimer.singleShot(150 * n, lambda v=value: on_layer('invert', v))


def texture_phase():
    if not held.get('texture_steps'):
        phases = held.setdefault('phases', [p for p in PHASES if p in ('checker', 'image', 'invert-checker', 'invert-image',
                                                                       'held-checker', 'held-image', 'held-drag', 'scene-invert',
                                                                       'form-invert')])
        if not phases:
            finish()
            return
        phase = phases.pop(0)
        if phase not in ('scene-invert', 'form-invert'):
            set_dissolve(0.0)
        held['state'] = 'scene as opened' if phase in ('scene-invert', 'form-invert') else 'none'
        held['texture_steps'] = texture_steps(phase)
    label, state, action = held['texture_steps'].pop(0)
    action()
    held['state'] = state
    later(500, lambda: observe('early-' + label, None))
    later(SETTLE * 1000, lambda: (observe(label, None), later(200, texture_phase)))


def burst(values):
    if values:
        value = values.pop(0)
        set_dissolve(value)
        held['value'] = value
        held['state'] = 'dissolve %g' % value
        later(100, lambda: burst(values))
        return
    later(SETTLE * 1000, lambda: (observe('after-burst-%g' % held['value'], held['value']), later(SETTLE * 1000, final)))


def final():
    observe('after-burst-later-%g' % held['value'], held['value'])
    later(200, texture_phase)


def finish():
    try:
        (OUT / 'render-log.txt').write_text(str(held['panel'].renderer.log), encoding='utf-8', errors='replace')
    except Exception:
        pass
    result['done'] = True
    save()
    QtCore.QTimer.singleShot(1500, lambda: lx.eval('!app.quit'))


try:
    build()
except Exception:
    result['errors'].append('build: ' + traceback.format_exc())
    finish()
save()
