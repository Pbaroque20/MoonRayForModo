# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test of dwVintageCamera's Lock film gate (entities.gated, lxserv/moonray_entities.py lens_modifiers): the
camera's resolution channels as Modo evaluates them and the size the kit reads (host.picture_size, the scene as captured, its
MoonRay text, and the scene as the Rhizome window hands it to other machines), with the lock off and on, for other films, another
render width, a resolution of the camera's own, a lens preset, and the scene saved and opened again; and the size of a picture
Modo's own renderer makes. Writes test-results/film-gate/report.json: 'wrong' is empty where all is as it should be."""
import json
import pathlib
import re
import traceback
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\film-gate')
out.mkdir(parents=True, exist_ok=True)
for old in list(out.glob('*')) + list(out.glob('rhizome/job/*')):
    if old.is_file():
        old.unlink()
report = {'steps': {}, 'wrong': []}
NAMES = ('resOverride', 'resX', 'resY', 'focalLen', 'apertureX', 'apertureY', 'filmFit')


def save():
    (out / 'report.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')


def look(label, camera, size, override):
    from moonray_modo import host
    held = {name: camera.channel(name).get() if camera.channel(name) else None for name in NAMES}
    held['picture_size'] = list(host.picture_size(modo.Scene(), camera))
    held['rendered through'] = list(host.picture_size(modo.Scene(), host.rendered_camera(modo.Scene())))
    report['steps'][label] = held
    if tuple(held['picture_size']) != size:
        report['wrong'].append([label, 'picture_size', held['picture_size'], size])
    if (int(held['resOverride']), int(held['resX']), int(held['resY'])) != override:
        report['wrong'].append([label, 'evaluated', [held['resOverride'], held['resX'], held['resY']], override])
    save()


def film(camera, **values):
    for key, value in values.items():
        camera.channel('mr_' + key).set(value)


try:
    from moonray_modo import entities, rdla, scene_export
    from moonray_modo.host import snapshot
    lx.eval('scene.new')
    scene = modo.Scene()
    render = scene.renderItem
    render.channel('resX').set(1920), render.channel('resY').set(1080)
    lx.eval('moonray.entity.add VintageCamera')
    camera = next(i for i in scene.items('camera') if entities.class_of(i) == 'VintageCamera')
    own = tuple(int(camera.channel(name).get()) for name in ('resOverride', 'resX', 'resY'))
    report['channels'] = [name for name in camera.channelNames if re.search('res|spect|film|apert', name, re.I)]
    report['own'] = own
    look('off', camera, (1920, 1080), own)
    film(camera, modo_lock_gate=1)
    look('36 x 24', camera, (1920, 1280), (1, 1920, 1280))
    film(camera, film_width_aperture=56.0, modo_film_height=56.0)
    look('56 x 56', camera, (1920, 1920), (1, 1920, 1920))
    render.channel('resX').set(1000)
    look('render width 1000', camera, (1000, 1000), (1, 1000, 1000))
    camera.channel('resOverride').set(1), camera.channel('resX').set(640)
    look('a width of its own', camera, (640, 640), (1, 640, 640))
    film(camera, modo_lock_gate=0)
    look('off, its own resolution', camera, (640, own[2]), (1, 640, own[2]))
    camera.channel('resOverride').set(0), camera.channel('resX').set(own[1])
    look('off again', camera, (1000, 1080), own)
    film(camera, modo_lock_gate=1)
    camera.select(replace=True)
    for name, size in (('Super 35 Cinema', (1000, 751)), ('Twin-Lens Reflex', (1000, 1000)), ('Swirly Portrait', (1000, 667))):
        from moonray_modo import vintage_presets
        lx.eval('moonray.lens.preset %d' % (vintage_presets.names('lens').index(name) + 1))
        look('preset ' + name, camera, size, (1,) + size)
    # Rendered through, as the engines are given it.
    film(camera, modo_render_camera=1, film_width_aperture=36.0, modo_film_height=24.0)
    render.channel('resX').set(480)
    look('rendered through', camera, (480, 320), (1, 480, 320))
    taken = snapshot()
    text = rdla.scene_text(taken, taken['width'], taken['height'], 4, 0, 'x.exr')
    (out / 'scene.rdla').write_text(text, encoding='utf-8')
    # (A number that is MoonRay's own default, as a film 36 mm wide is, is not written.)
    held = {key: (re.findall(r'\["%s"\] = ([\d.]+)' % key, text) or [default])[0]
            for key, default in (('image_width', ''), ('image_height', ''), ('film_width_aperture', '36'))}
    report['steps']['scene text'] = dict(held, size=[taken['width'], taken['height']], modo_=len(re.findall(r'"modo_(?:lock_gate|film_height)"', text)))
    if (held['image_width'], held['image_height']) != ('480', '320') or float(held['film_width_aperture']) != 36.0:
        report['wrong'].append(['scene text', held])
    save()
    # A render on several machines: the scene each of them is given.
    from moonray_modo import rhizome_window
    paths, _ = rhizome_window.export_job(out / 'rhizome', 'shot', [None])
    text = pathlib.Path(paths[0]).read_text(encoding='utf-8')
    held = [int(value) for key in ('image_width', 'image_height') for value in re.findall(r'\["%s"\] = (\d+)' % key, text)]
    report['steps']['rhizome'] = {'size': held, 'files': [pathlib.Path(path).name for path in paths]}
    if held != [480, 320]:
        report['wrong'].append(['rhizome', held])
    save()
    # Modo's own renderer, through the same camera.
    lx.eval('render.camera {%s}' % camera.id)
    render.channel('first').set(1), render.channel('last').set(1)
    render.channel('resX').set(96)
    lx.eval('!render.animation {%s} openexr' % str(out / 'modo'))
    # Opened again from a file.
    path = out / 'gate.lxo'
    lx.eval('!scene.saveAs {%s} $LXOB false' % path)
    lx.eval('!scene.close')
    lx.eval('scene.open {%s} normal' % path)
    scene = modo.Scene()
    camera = next(i for i in scene.items('camera') if entities.class_of(i) == 'VintageCamera')
    report['kept'] = {key: camera.channel('mr_' + key).get() for key in ('modo_lock_gate', 'modo_film_height', 'film_width_aperture')}
    look('opened again', camera, (96, 64), (1, 96, 64))
    scene.renderItem.channel('resX').set(300)
    look('opened again, render width 300', camera, (300, 200), (1, 300, 200))
except Exception:
    report['error'] = traceback.format_exc()
report['pictures'] = sorted(p.name for p in out.glob('modo*'))
save()
