# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Isolated GUI test: how Modo keeps a textured Dome Light, to render it (the user, 2026-12-15: "support this: textured
Modo domes aren't supported yet"). A new scene, a Dome Light made, an Image Map of MOONRAY_PROBE_IMAGE added to it as the
Shader Tree's Add Layer does with the light selected; then every item under the render item and the light written with
its type, parent, effect, projection channels and image, and the light's own channels. Also saved as dome.lxo, for the
tests. test-results/dome-light/report.json, then Modo quits."""
import json
import os
import pathlib
import traceback
import lx
import modo
from PySide2 import QtCore

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\dome-light')
out.mkdir(parents=True, exist_ok=True)
result = {'steps': []}


def save():
    (out / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def step(command):
    try:
        lx.eval(command)
        result["steps"].append([command, "ok"]); save()
    except Exception as exc:
        result["steps"].append([command, "failed: %s" % exc]); save()


def describe(item):
    entry = {'id': item.id, 'type': item.type, 'name': item.name, 'parent': item.parent.id if item.parent else None}
    for name in ('effect', 'projType', 'projAxis', 'enable', 'opacity', 'blend', 'lightCol.R', 'radiance', 'visCam',
                 'visInd', 'visRefl', 'visRefr', 'ptag', 'ptyp', 'filename', 'gamma', 'colorspace'):
        try:
            channel = item.channel(name)
            if channel is not None:
                entry[name] = channel.get()
        except Exception:
            pass
    try:
        clip = item.itemGraph('shadeLoc').forward()
        entry['shadeLoc'] = [c.id for c in clip]
    except Exception:
        pass
    try:
        entry['clip'] = lx.eval('texture.setIMap ?') if False else None
    except Exception:
        pass
    return entry


def walk(item, depth=0, found=None):
    found = [] if found is None else found
    found.append(dict(describe(item), depth=depth))
    try:
        for child in item.children():
            walk(child, depth + 1, found)
    except Exception:
        pass
    return found


def begin():
    try:
        step('!!scene.new')
        step('item.create domeLight')
        scene = modo.Scene()
        dome = scene.selected[-1]
        result['dome'] = describe(dome)
        result['dome_children'] = [describe(c) for c in dome.children()]
        image = os.environ.get('MOONRAY_PROBE_IMAGE')
        step('clip.addStill {%s}' % image)
        clip = next(iter(scene.items('videoStill')), None)
        result['clip'] = describe(clip) if clip is not None else None
        # The light selected, an Image Map added from the Shader Tree, as the user would; its image set to the clip.
        material = next((c for c in dome.children() if c.type == 'lightMaterial'), None)
        result['material'] = describe(material) if material is not None else None
        step('select.item {%s} set' % (material.id if material is not None else dome.id))
        # An Image Map of the clip on what is selected, without the image browser shader.create opens.
        step('!!texture.new clip:{%s}' % clip.id)
        made = next((i for i in scene.items('imageMap')), None)
        # On the dome, above its light material, as Modo's Shader Tree puts a light's layer.
        # MOONRAY_PROBE_AS_ENVIRONMENT=1: the picture on the scene's environment instead, the dome taken away (to compare).
        as_environment = os.environ.get('MOONRAY_PROBE_AS_ENVIRONMENT') == '1'
        owner = next(iter(scene.items('environment')), None) if as_environment else dome
        if made is not None and owner is not None:
            step('!!texture.parent {%s} 1 item:{%s}' % (owner.id, made.id))
            if as_environment:
                step('item.channel effect envColor item:{%s}' % made.id)
                # Its light turned to nothing (deleted, Modo crashed saving the scene after it).
                step('item.channel radiance 0.0 item:{%s}' % dome.id)
        made = next((i for i in scene.items('imageMap')), None)
        # Spherical (latitude/longitude), as a dome's HDRI is laid (MOONRAY_PROBE_PROJECTION; texture.new made it Front).
        if made is not None:
            locator = next((i for i in made.itemGraph('shadeLoc').forward() if i.type == 'txtrLocator'), None)
            if locator is not None:
                step('item.channel projType %s item:{%s}' % (os.environ.get('MOONRAY_PROBE_PROJECTION', 'spherical'), locator.id))
        result['made'] = describe(made) if made is not None else None
        result['dome_layers'] = [describe(c) for c in dome.children()]
        result['tree'] = walk(scene.renderItem)
        result['dome_after'] = walk(dome)
        step('!!scene.saveAs {%s} $LXOB false' % str(out / 'dome.lxo'))
        # A sphere to light, and the scene rendered (MOONRAY_PROBE_ENGINE): what the reading found, and the picture.
        step('item.create mesh')
        step('tool.set prim.sphere on')
        step('tool.reset')
        step('tool.doApply')
        step('tool.set prim.sphere off 0')
        step('moonray.open')
    except Exception:
        result['error'] = traceback.format_exc()
    save()
    QtCore.QTimer.singleShot(8000, render)


def render():
    try:
        from moonray_modo.panel import live_panels
        from moonray_modo import host
        panel = next(iter(live_panels()))
        snapshot = host.snapshot

        def watched(*a, **k):
            scene = snapshot(*a, **k)
            result.setdefault('readings', []).append({'environments': [{k2: v for k2, v in e.items() if k2 in (
                'kind', 'name', 'identity', 'intensity', 'camera', 'path', 'dome_light')} for e in scene.get('environments') or []],
                'warnings': list(scene.get('warnings') or [])[:8], 'dome': [e for e in scene.get('environments') or [] if e.get('dome_light')]})
            save()
            return scene
        host.snapshot = watched
        from moonray_modo import rdla
        text_of = rdla.scene_text

        def written(*a, **k):
            text = text_of(*a, **k)
            try:
                (out / 'scene.rdla').write_text(text if isinstance(text, str) else text[0], encoding='utf-8')
            except Exception:
                pass
            return text
        rdla.scene_text = written
        panel.preview_engine.setCurrentIndex(panel.preview_engine.findData(os.environ.get('MOONRAY_PROBE_ENGINE', 'moonray')))
        panel.start_render()
    except Exception:
        result['error_render'] = traceback.format_exc()
    save()
    QtCore.QTimer.singleShot(30000, shot)


def shot():
    try:
        from moonray_modo.panel import live_panels
        panel = next(iter(live_panels()))
        panel.preview.image.save(str(out / ('%s-%s.png' % ('environment' if os.environ.get('MOONRAY_PROBE_AS_ENVIRONMENT') == '1' else 'dome', os.environ.get('MOONRAY_PROBE_ENGINE', 'moonray')))))
        panel.stop()
    except Exception:
        result['error_shot'] = traceback.format_exc()
    save()
    QtCore.QTimer.singleShot(3000, lambda: lx.eval('!app.quit'))


save()
QtCore.QTimer.singleShot(6000, begin)
