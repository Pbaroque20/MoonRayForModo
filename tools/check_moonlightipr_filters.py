# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Display filters in MoonLightIPR, through the kit's Renderer outside Modo (the user, 2026-12-22: "make moonlightIPR
support the display filters"). A dwVintageFilter's film is made by MoonLightIPR's session itself where that one can
(moonlightipr_session.shows_film), every other filter by modo_display_filters.exe kept running (live_filters). Each step
chooses a buffer or renders, waits for its picture, and compares its numbers with that program run once over the very
pictures it was made from:

- film: a dwVintageFilter while MoonLightIPR renders, and its last picture; denoised: with a denoiser chosen, the film over
  the denoised beauty; beauty: Beauty chosen after; again: the film chosen once more with the render done, at once;
- blur: a depth of field filter, which reads the Camera depth too; toon: a Toon filter, which reads five pictures;
- refused: a filter that reads what MoonLightIPR does not make shows the beauty, and says so;
- drag: each of a drag's steps goes through the filter, none is shown without it; from a step to its picture in ms;
- stopped: a render stopped as Beauty is looked at, and the film chosen after: over what there is of it.

Run with Modo's Python (PySide2), PYTHONHOME/PYTHONPATH as moonlight-dev-environment says:
  python.exe -S tools/check_moonlightipr_filters.py <runtime> [moonlightipr folder]
The runtime must have modo_display_filters.exe and dwVintageFilter. Writes test-results/moonlightipr-filters/."""
import array
import json
import os
import pathlib
import shutil
import struct
import subprocess
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODO = pathlib.Path(r'C:\Program Files\Modo16.1v9\modo')
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QPA_PLATFORM_PLUGIN_PATH', str(MODO / 'qtplugins/platforms'))
for folder in (MODO, MODO / 'resrc/python3kit/extra64'):
    if folder.is_dir() and hasattr(os, 'add_dll_directory'):
        os.add_dll_directory(str(folder))
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'kit/MoonRayForModo/python')]
RUNTIME = pathlib.Path(sys.argv[1])
os.environ['MOONRAY_MODO_MOONLIGHTIPR'] = str(pathlib.Path(sys.argv[2]) if len(sys.argv) > 2 else RUNTIME / 'moonlightipr')

from PySide2 import QtCore, QtGui  # noqa: E402

app = QtGui.QGuiApplication.instance() or QtGui.QGuiApplication([])
import types  # noqa: E402
watch = types.ModuleType('moonray_modo.scene_watch')    # no scene is open outside Modo
watch.current = lambda: (None, '')
watch.identity = lambda scene=None: None
sys.modules['moonray_modo.scene_watch'] = watch
import moonray_modo  # noqa: E402
moonray_modo.scene_watch = watch
from moonray_modo import denoised_filters, entities, moonlightipr_filters, moonlightipr_session, native  # noqa: E402
from moonray_modo.display import values as display_values  # noqa: E402
from moonray_modo.render import Renderer  # noqa: E402
from check_moonlightipr_session import look_at, snapshot as fixture  # noqa: E402

OUT = ROOT / 'test-results/moonlightipr-filters'
shutil.rmtree(OUT, ignore_errors=True)
OUT.mkdir(parents=True)
W, H = 640, 360
FILM = {'identity': 'film1', 'name': 'Film', 'class': 'VintageFilter', 'parameters': {'input': 'Beauty', 'stock': 2, 'grain': .06, 'halation': 1.0}}
BLUR = {'identity': 'blur1', 'name': 'Blur', 'class': 'DofDisplayFilter',
        'parameters': {'input': 'Beauty', 'depth': 'Camera depth', 'use_camera_attributes': False, 'aperture': 900.0, 'focal_length': 50.0, 'focus_distance': 8.5}}
TOON = {'identity': 'toon1', 'name': 'Toon', 'class': 'ToonDisplayFilter',
        'parameters': {'input_albedo': 'Albedo', 'input_depth': 'Camera depth', 'input_diffuse': 'Direct diffuse', 'input_glossy': 'Direct glossy', 'input_normal': 'Shading normal'}}
SHADOW = {'identity': 'shadow1', 'name': 'Shadows', 'class': 'ShadowDisplayFilter',
          'parameters': {'occluded': 'Direct diffuse', 'unoccluded': 'Diffuse without shadows (shadow pass)'}}
KEY = {e['name']: entities.filter_key(e) for e in (FILM, BLUR, TOON, SHADOW)}
OVER = entities.denoised_key(KEY['Film'])
report = {'steps': {}, 'failures': [], 'said': [], 'notices': [],
          'films_made_by': 'the session' if moonlightipr_session.shows_film(moonlightipr_session.directory(RUNTIME)) else denoised_filters.PROGRAM}
renderer = Renderer()
renderer.status.connect(report['said'].append)
renderer.notices.connect(lambda texts: report['notices'].extend(t for t in texts if t not in report['notices']))
renderer.failed.connect(lambda text: report['failures'].append(text))
finished = []
renderer.finished.connect(finished.append)
images = []
renderer.image_ready.connect(lambda path: images.append(QtGui.QImage(path)))
renderer.image_object.connect(lambda image: images.append(image.copy()))
came = []
renderer.live_filters.made.connect(lambda packet: came.append((time.perf_counter(), packet)))
drawn = []


def sent(packet):
    drawn.append(packet[1])
    if packet[1] == 'display8_film':
        came.append((time.perf_counter(), packet))


renderer.moonlightipr.memory_image.connect(sent)


def scene(buffer, denoiser='off', **extra):
    return dict(fixture(), entities=[dict(FILM), dict(BLUR), dict(TOON), dict(SHADOW)], warnings=[], display=display_values({}), preview_buffer=buffer,
                denoising={'engine': denoiser}, frame=3, **extra)


def until(what, seconds, said):
    ends = time.perf_counter() + seconds
    while not what():
        app.processEvents(QtCore.QEventLoop.AllEvents, 20)
        if report['failures']:
            raise RuntimeError(said + ': ' + report['failures'][-1])
        if time.perf_counter() > ends:
            raise RuntimeError(said + ': not in %d s (%s)' % (seconds, '; '.join(report['said'][-3:])))
        time.sleep(.002)


def settled():
    """The filter has made its last picture, and it is shown; a film of the session's, whose numbers follow once no other
    picture has come for a moment, has those too."""
    live = renderer.live_filters
    if renderer.buffers.busy() or renderer.moonlightipr_frame is not None:
        return False
    if renderer.film_key:
        return not renderer.buffers.ready_shown and linear(renderer.film_key) is not None
    return live.busy is None and not live.waiting and live.looking == 'beauty' and not live.last_round


def linear(key):
    return ((renderer.buffers.progressive_frames.get(key) or {}).get('linear') or {}).get(key)


def once(key, snapshot):
    """The filter run once over the pictures the live one was made from."""
    width, height, _ = linear(key)
    key = entities.filter_buffer(key)
    made, _ = moonlightipr_filters.reads(snapshot, key)
    text = OUT / 'once.rdla'
    text.write_text(denoised_filters.scene_text(snapshot, width, height, [key]), encoding='utf-8')
    arguments = [str(text)]
    for name, (picture, channels) in sorted(made.items()):
        held = linear('beauty')[2] if picture == 'beauty' else renderer.live_filters.pictures[picture][3]
        path = OUT / ('once-%s.pfm' % picture)
        path.write_bytes(b'PF\n%d %d\n-1.0\n' % (width, height) + bytes(held))
        arguments += ['--input', entities.INPUT_PREFIX + name, str(path), moonlightipr_filters.channels(channels, snapshot)]
    target = OUT / 'once.pfm'
    subprocess.run([str(denoised_filters.program(RUNTIME)), *arguments, '--output', denoised_filters.OUTPUT_PREFIX + key, str(target)],
                   env=native.environment(RUNTIME), check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return target.read_bytes()[-width * height * 12:]


def apart(picture, other):
    """How far two pictures' numbers are from each other, at most."""
    return max(abs(a - b) for a, b in zip(array.array('f', bytes(picture)), array.array('f', bytes(other))))


def submit(snapshot, samples=48):
    renderer.moonlightipr_once = samples
    before = len(finished)
    renderer.submit(snapshot, str(RUNTIME), W, H, 1, 0.0, 0, engine='moonlightipr')
    return before


def look(name, snapshot, key, seconds=60, wait=settled):
    began, first = time.perf_counter(), len(came)
    renderer.buffers.select(key, snapshot['display'])
    until(lambda: len(came) > first and wait(), seconds, name)
    return round((came[first][0] - began) * 1000)


def note(name, key, snapshot, **held):
    picture, beauty = linear(key), linear('beauty')
    off = apart(picture[2], once(key, snapshot))
    held.update(over_its_pictures=off < 1e-4, apart=off, differs_from_beauty=bytes(picture[2]) != bytes(beauty[2]))
    if images:
        images[-1].save(str(OUT / (name + '.png')))
    report['steps'][name] = held


try:
    # The film from the start, no denoiser.
    plain = scene(KEY['Film'])
    before = submit(plain)
    until(lambda: len(finished) > before and settled(), 240, 'film')
    first = came[0][1]
    note('film', KEY['Film'], plain, pictures=len(came), denoised_asked=renderer.moonlightipr.denoised_view,
         gap_ms=round((came[-1][0] - came[0][0]) / max(1, len(came) - 1) * 1000), grey=all(abs(a - b) < 1e-6 for a, b in zip(*[struct.unpack_from('<30f', bytes(linear(KEY['Film'])[2]), W * 150 * 12)[k::3] for k in (0, 1)])))
    noisy = bytes(linear('beauty')[2])
    # A denoiser chosen: the film over the denoised beauty.
    clean = scene(OVER, 'optix')
    before = submit(clean)
    until(lambda: len(finished) > before and settled(), 120, 'denoised')
    note('denoised', OVER, clean, denoised_asked=renderer.moonlightipr.denoised_view, beauty_is_denoised=bytes(linear('beauty')[2]) != noisy)
    denoised = bytes(linear('beauty')[2])
    # Beauty chosen: MoonLightIPR's own, not denoised, no filter kept waiting on it.
    renderer.buffers.select('beauty', clean['display'])
    until(lambda: bytes(linear('beauty')[2]) != denoised and not renderer.buffers.busy(), 30, 'beauty')
    report['steps']['beauty'] = {'its_own': True, 'filter_let_go': renderer.live_filters.key is None and not renderer.film_key}
    # The film again: from the render as it stands, nothing rendered.
    was = len(finished)
    ms = look('again', clean, OVER, wait=lambda: settled() and bytes(linear('beauty')[2]) == denoised)
    note('again', OVER, clean, first_picture_ms=ms, rendered_again=len(finished) != was)
    # A filter that reads the depth too, and one that reads five pictures.
    for name, entity in (('blur', BLUR), ('toon', TOON)):
        look(name, clean, KEY[entity['name']], 90, lambda: settled() and set(renderer.live_filters.others()) <= set(renderer.live_filters.pictures))
        # Every picture is gathered beside the beauty from the start: nothing is rendered again for them.
        note(name, KEY[entity['name']], clean, reads=renderer.live_filters.others(), rendered_again=len(finished) != was)
    # One it cannot make.
    look('refused', clean, KEY['Shadows'], 30, lambda: linear(KEY['Shadows']) is not None)
    report['steps']['refused'] = {'shows_the_beauty': bytes(linear(KEY['Shadows'])[2]) == bytes(linear('beauty')[2]),
                                  'said': any('Shadows' in t for t in report['notices'])}
    # A drag's step, looked at through the film.
    renderer.buffers.select(KEY['Film'], clean['display'])
    until(settled, 30, 'back to the film')
    count, drawn[:], steps_ms = len(came), [], []
    for step in range(12):
        moved = dict(clean, preview_buffer=KEY['Film'], _drag=True, camera=dict(clean['camera'], matrix=look_at([.4 * step + .4, 2.2, 8.5], [0, .9, 0])))
        began = time.perf_counter()
        submit(moved, None)
        until(lambda: len(came) > count + step, 30, 'drag step %d' % step)
        steps_ms.append(round((came[-1][0] - began) * 1000))
    until(settled, 30, 'drag')
    off = apart(linear(KEY['Film'])[2], once(KEY['Film'], moved))
    report['steps']['drag'] = {'pictures': len(came) - count, 'steps_ms': steps_ms, 'drawn_plain': drawn.count('display8_beauty'),
                               'over_its_pictures': off < 1e-4, 'apart': off}
    report['size'] = linear(KEY['Film'])[:2]
    # A render stopped, and the film chosen once it is: of the picture there is.
    plain = scene('beauty')
    before = submit(plain, 100000)
    until(lambda: renderer.moonlightipr.samples_now and renderer.moonlightipr.samples_now[0] == renderer.moonlightipr_serial and linear('beauty') is not None, 60, 'before the stop')
    if not renderer.settle():
        raise RuntimeError('stopped: the render could not be brought to its end')
    until(lambda: len(finished) > before and not renderer.buffers.busy(), 60, 'the stop')
    ms = look('stopped', plain, KEY['Film'])
    note('stopped', KEY['Film'], plain, first_picture_ms=ms)
except Exception as exc:
    import traceback
    report['failures'].append(traceback.format_exc()[-1500:])
ran = renderer.live_filters.running()
renderer.close()
app.processEvents()
report['program'] = {'kept_running': ran, 'ended_with_the_preview': not renderer.live_filters.running()}
(OUT / 'report.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
print(json.dumps({k: v for k, v in report.items() if k != 'said'}, indent=1, default=str))
steps = report['steps']
good = (not report['failures'] and all(steps[n]['over_its_pictures'] for n in ('film', 'denoised', 'again', 'blur', 'toon', 'drag', 'stopped'))
        and all(steps[n]['differs_from_beauty'] for n in ('film', 'denoised', 'again', 'blur', 'toon', 'stopped'))
        and steps['film']['pictures'] > 1 and steps['film']['grey'] and not steps['film']['denoised_asked'] and steps['denoised']['denoised_asked']
        and steps['denoised']['beauty_is_denoised'] and not steps['again']['rendered_again'] and steps['refused']['shows_the_beauty']
        and steps['refused']['said'] and not steps['drag']['drawn_plain'] and report['program']['ended_with_the_preview'])
print('MoonLightIPR display filters: ' + ('passed' if good else 'FAILED'))
raise SystemExit(0 if good else 1)
