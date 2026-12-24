# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what Modo counts as changes since a scene was saved (query sceneservice scene.changed, a count) as PROBE_SCENE
is opened and nothing edited, what of the scene it was told of meanwhile (a SceneItemListener's calls by kind, those after the
opening apart), and which Shader Tree layers displace. Needs nothing of the kit, so it tells Modo's own changes from the kit's:
run it in a profile without. PROBE_OUT/<PROBE_LABEL>.json."""
import collections
import json
import os
import pathlib
import time
import traceback
import lx
import lxifc

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\scene-changed'))
out.mkdir(parents=True, exist_ok=True)
result = {}
told = collections.Counter()
where = ['opening']


def note(name):
    def heard(self, *args):
        told[where[0] + ' ' + name] += 1
        if len(result.setdefault('events', [])) < 60:
            row = [name, round(time.perf_counter() - began, 3), count()]
            for value in args:
                try:
                    if isinstance(value, (int, float, str)):
                        row.append(value)
                    else:
                        held_item = lx.object.Item(value)
                        row += [held_item.Ident(), held_item.UniqueName()]
                        tags = lx.object.StringTag(held_item)
                        row.append([(tags.ByIndex(k)) for k in range(tags.Count())][:12])
                except Exception as exc:
                    row.append('? %s' % str(exc)[:60])
            result['events'].append(row)
        if name in ('sil_SceneCreate', 'sil_SceneChanged', 'sil_SceneClear', 'sil_SceneMakeCurrent', 'sil_SceneFilename', 'sil_ActionPostCurrent'):
            result.setdefault('order', []).append((name, round(time.perf_counter() - began, 2), count()))
    return heard


def count():
    try:
        return int(lx.eval1('query sceneservice scene.changed ? current'))
    except Exception as exc:
        return str(exc)[:80]


Listener = type('Listener', (lxifc.SceneItemListener,), {name: note(name) for name in dir(lxifc.SceneItemListener) if name.startswith('sil_')})
try:
    began = time.perf_counter()
    held = Listener()
    com = lx.object.Unknown(held)
    lx.service.Listener().AddListener(com)
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    where[0] = 'after'
    result['open_seconds'], result['changed'] = round(time.perf_counter() - began, 2), count()
    for name in ('undo.count', 'undo.N', 'undo.list', 'undo.top', 'redo.count'):
        try:
            result[name] = lx.evalN('query undoservice %s ?' % name)[:20]
        except Exception as exc:
            result[name] = str(exc)[:120]
    import modo
    scene = modo.Scene()
    result['items'] = sum(1 for _ in scene.iterItems())
    began = time.perf_counter()
    layers = [(item.name, item.type, str(item.channel('effect').get()), item.channel('enable').get()) for item in scene.items('textureLayer', superType=True)
              if item.channel('effect') is not None]
    result['layers'], result['layer_seconds'] = len(layers), round(time.perf_counter() - began, 3)
    result['displacing'] = [row for row in layers if 'displace' in row[2].lower()][:40]
    result['proxies'] = len(scene.items('proxy', superType=False))
    result['changed_after_looking'] = count()
    where[0] = 'edits'
    camera = lx.object.Item(scene.renderCamera).Ident()
    for step, command in (('move', '!transform.channel pos.X 1.25'), ('undo', 'app.undo'), ('undo again', 'app.undo'), ('and again', 'app.undo'), ('move', '!transform.channel pos.X 2.5')):
        try:
            lx.eval('select.item {%s} set' % camera)
            lx.eval(command)
            result.setdefault('steps', []).append((step, count(), scene.renderCamera.position.x.get()))
        except Exception as exc:
            result.setdefault('steps', []).append((step, count(), str(exc)[:100]))
except Exception:
    result['error'] = traceback.format_exc()
result['told'] = dict(told)
(out / (os.environ.get('PROBE_LABEL', 'report') + '.json')).write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
