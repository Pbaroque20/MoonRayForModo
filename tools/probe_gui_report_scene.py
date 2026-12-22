# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""GUI: Report a Problem's scene parts on a real scene (engine_report): the Scene section (scene_summary), the scene
packaged for sending with and without its textures (package_scene, as Package the Scene does), and the e-mail it would
open (email_body, mailto). A scene with a textured ball (PROBE_TEXTURE, an image file) in the preview window. Writes
test-results/report-scene/report.json, with each ZIP's file list and the scene text's strings that look like paths;
Modo then quits."""
import json
import os
import pathlib
import shutil
import traceback
import zipfile

import lx
import modo
from PySide2 import QtCore

OUT = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\report-scene')
shutil.rmtree(str(OUT), ignore_errors=True)
OUT.mkdir(parents=True, exist_ok=True)
TEXTURE = os.environ.get('PROBE_TEXTURE') or r'C:\Users\Raphael Tobar\MoonRayForModo\downloads\user-scenes\raspberry\Raspberry_Scene\imported_images\Studio_Setup_5_REAL2.hdr'
result = {'errors': []}


def save():
    (OUT / 'report.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')


def later(ms, step):
    def run():
        try:
            step()
        except Exception:
            result['errors'].append(getattr(step, '__name__', 'step') + ': ' + traceback.format_exc())
        save()
    QtCore.QTimer.singleShot(int(ms), run)


def build():
    scene = modo.Scene()
    mesh = scene.addMesh('Ball')
    lx.eval('select.item {%s} set' % mesh.id)
    lx.eval('tool.set prim.sphere on')
    lx.eval('tool.reset')
    lx.eval('tool.doApply')
    lx.eval('tool.set prim.sphere off')
    lx.eval('select.item {%s} set' % mesh.id)
    before = {m.id for m in scene.items('advancedMaterial')}
    lx.eval('poly.setMaterial {ball}')
    lx.eval('clip.addStill {%s}' % TEXTURE)
    clip = next(iter(scene.items('videoStill')))
    material = next(m for m in scene.items('advancedMaterial') if m.id not in before)
    lx.eval('select.item {%s} set' % material.id)
    lx.eval('!!texture.new clip:{%s}' % clip.id)
    scene.renderItem.channel('resX').set(320)
    scene.renderItem.channel('resY').set(240)
    lx.eval('moonray.page preview')
    later(6000, check)


def look(zip_path):
    with zipfile.ZipFile(str(zip_path)) as archive:
        names = archive.namelist()
        scene = next((n for n in names if n.endswith('scene.rdla')), None)
        text = archive.read(scene).decode('utf-8') if scene else ''
        readme = archive.read('moonray-scene/README.txt').decode('utf-8') if 'moonray-scene/README.txt' in names else ''
    from moonray_modo import render_package
    strings = [render_package.unescape(m.group(1)) for m in render_package.STRING.finditer(text)]
    paths = [s for s in strings if ('/' in s or '\\' in s) and ('.' in s.rsplit('/', 1)[-1])]
    home = os.path.expanduser('~')
    return {'files': names, 'path_strings': paths[:40], 'home_in_scene': home in text or home.replace('\\', '/') in text,
            'home_in_readme': home in readme, 'bytes': zip_path.stat().st_size}


def check():
    from moonray_modo import engine_report
    from moonray_modo.panel import live_panels
    panel = next(iter(live_panels()))
    result['scene_rows'] = engine_report.scene_summary()
    for textures in (True, False):
        target, info = engine_report.package_scene(panel, textures, lambda what: None)
        result['with_textures' if textures else 'without_textures'] = {'info': info, 'words': engine_report.package_words(info),
                                                                        'zip': look(target)}
    body = engine_report.email_body('CUDA error 719 (test)', [('Graphics card', 'test')], 'engine-report-x.md',
                                    result['with_textures']['info'])
    result['email_body'] = body
    result['mailto'] = engine_report.mailto('[Engine report] test', body)
    QtCore.QTimer.singleShot(1500, lambda: lx.eval('!app.quit'))


try:
    build()
except Exception:
    result['errors'].append('build: ' + traceback.format_exc())
    save()
    lx.eval('!app.quit')
