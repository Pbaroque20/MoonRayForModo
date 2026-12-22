# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what Modo says as the current scene changes (the user, 2026-12-22: "if the user changes scenes, any
session process should get killed", "to mitigate gpu issues"; "if a scene is different but shares the same name, the
scene loaded in the session should have a unique identifier"). A selection listener's Current events (with the scene
selection type's code) and a scene item listener's SceneCreate/SceneDestroy, through: a new scene, another new scene,
scene.set back to the first, scene.current to the second. For each scene: its name, file, render item id (the panel's
old key) and scene_watch.key. MOONRAY_PROBE_OUT/report.json."""
import json
import os
import pathlib
import traceback
import lx
import lxifc
import modo

out = pathlib.Path(os.environ.get('MOONRAY_PROBE_OUT') or r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\scene-switch')
out.mkdir(parents=True, exist_ok=True)
report = {'events': [], 'scenes': []}


def save():
    (out / 'report.json').write_text(json.dumps(report, indent=1, default=str))


class Selections(lxifc.SelectionListener):
    def selevent_Current(self, kind):
        try:
            name = lx.service.Selection().LookupName(kind)
        except Exception as exc:
            name = 'unnamed: %r' % exc
        report['events'].append(('current', kind, name))


class Scenes(lxifc.SceneItemListener):
    def sil_SceneCreate(self, scene):
        report['events'].append(('create',))

    def sil_SceneDestroy(self, scene):
        report['events'].append(('destroy',))


def look(step):
    from moonray_modo import scene_watch
    scene = modo.Scene()
    try:
        own = scene_watch.key(scene.scene)
    except Exception as exc:
        own = 'failed: %r' % exc
    report['scenes'].append({'step': step, 'name': scene.name, 'file': scene.filename, 'render_item': scene.renderItem.id,
                             'key': own, 'events_so_far': len(report['events'])})
    save()


try:
    try:
        report['scene_type'] = (lx.symbol.sSELTYP_SCENE, lx.service.Selection().LookupType(lx.symbol.sSELTYP_SCENE))
    except Exception as exc:
        report['scene_type'] = 'failed: %r' % exc
    selections, scenes = Selections(), Scenes()
    from moonray_modo import quit_release
    quit_release.listen(selections)
    quit_release.listen(scenes)
    look('start')
    lx.eval('scene.new')
    look('after scene.new')
    lx.eval('scene.new')
    look('after a second scene.new')
    for command in ('scene.set 0', 'scene.set 1', 'scene.current'):
        try:
            if command == 'scene.current':
                report['scene.current ?'] = lx.eval('scene.current ?')
                continue
            lx.eval(command)
            look('after ' + command)
        except Exception as exc:
            report.setdefault('failed', []).append('%s: %r' % (command, exc))
            save()
except Exception:
    report['error'] = traceback.format_exc()
save()
