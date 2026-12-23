# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2's own display filters (xpu2/interactive/aov_display.h), rendered by XPU2 itself outside Modo: a scene the kit
writes with a dwVintageFilter, a depth of field filter that takes its lens from the camera, a Color Correct and a chain
of two, a camera with 24 mm film. XPU2 must not leave the scene to MoonRay, and each filter's picture must be the one
modo_display_filters.exe makes from XPU2's own beauty and depth, pixel for pixel. Then the time its filters take at 1920
by 1080, on all threads.

  check_xpu2_display_filters.py <kit runtime> <runtime-xpu2>

Until 2026-12-22 XPU2 had no dwVintageFilter (it left the scene to MoonRay XPU) and a depth of field filter ended it."""
import json
import os
import shutil
import subprocess
import sys
import time
from array import array
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'kit/MoonRayForModo/python')]
from check_moonlightipr_session import snapshot as fixture  # noqa: E402
from moonray_modo import denoised_filters, entities, native, rdla  # noqa: E402

RUNTIME, XPU2 = Path(sys.argv[1]), Path(sys.argv[2])
native.xpu2_runtime = lambda: XPU2
OUT = ROOT / 'test-results/xpu2-display-filters'
shutil.rmtree(OUT, ignore_errors=True)
OUT.mkdir(parents=True)
FILTERS = [{'identity': 'film1', 'name': 'Film', 'class': 'VintageFilter', 'parameters': {'input': 'Beauty', 'grain': .12, 'halation': 1.0}},
           {'identity': 'blur1', 'name': 'Blur', 'class': 'DofDisplayFilter', 'parameters': {'input': 'Beauty', 'depth': 'Camera depth'}},
           {'identity': 'grey1', 'name': 'Grey', 'class': 'ColorCorrectDisplayFilter', 'parameters': {'input': 'Beauty', 'saturation': 0.0}},
           {'identity': 'film2', 'name': 'Film on grey', 'class': 'VintageFilter', 'parameters': {'input': 'Grey', 'stock': 3, 'halation_um': 900.0}}]
FLAGS = subprocess.CREATE_NO_WINDOW


def render(name, width, height, filters, samples):
    folder = OUT / name
    folder.mkdir()
    files = {'beauty': folder / 'beauty.exr', 'depth': folder / 'depth.exr', **{entities.filter_key(e): folder / (e['identity'] + '.exr') for e in filters}}
    held = fixture()
    scene = dict(held, entities=filters, frame=5, aovs=['depth'], _xpu2=True, preview_buffer_files={k: str(v) for k, v in files.items()},
                 camera=dict(held['camera'], film_mm=24.0, focal_mm=33.0, f_stop=700.0, focus_distance=8.5))
    (folder / 'scene.rdla').write_text(rdla.scene_text(scene, width, height, samples, 0.0), encoding='utf-8')
    command = [sys.executable, str(ROOT / 'xpu2/interactive/session_harness.py'), '--exe', str(XPU2 / 'moonray_xpu2.exe'), '--scene',
               str(folder / 'scene.rdla'), '--output', str(folder / 'out'), '--timeout', '240']
    for key, value in native.xpu2_environment(str(RUNTIME)).items():
        command += ['--env', '%s=%s' % (key, value)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=400, creationflags=FLAGS)
    said = json.loads((folder / 'out/report.json').read_text(encoding='utf-8')) if (folder / 'out/report.json').is_file() else {}
    log = (folder / 'out/protocol.log').read_text(encoding='utf-8', errors='replace') if (folder / 'out/protocol.log').is_file() else ''
    return scene, files, {'exit': done.returncode, 'fallback': said.get('fallback'), 'pictures': sum(f.get('pictures', 0) for f in (said.get('frames') or {}).values()),
                          'written_in': [line.strip()[-60:] for line in log.splitlines() if 'output files written' in line][-1:],
                          'fatal': [line.strip()[:200] for line in log.splitlines() if 'Fatal' in line]}


def pixels(path, name):
    target = OUT / (name + '.pfm')
    subprocess.run([str(RUNTIME / 'oiiotool.exe'), str(path), '-d', 'float', '-o', str(target)], env=native.environment(RUNTIME), check=True,
                   capture_output=True, creationflags=FLAGS)
    data = target.read_bytes()
    values = array('f')
    values.frombytes(data[len(data) - 4 * ((len(data) - len(b'\n'.join(data.split(b'\n', 3)[:3])) - 1) // 4):])
    return values


W, H = 480, 272
report = {}
scene, files, report['render'] = render('scene', W, H, FILTERS, 4)
good = report['render']['exit'] == 0 and report['render']['fallback'] is None and not report['render']['fatal']
if good:
    text = OUT / 'filters.rdla'
    keys = [entities.filter_key(e) for e in FILTERS]
    text.write_text(denoised_filters.scene_text(scene, W, H, keys), encoding='utf-8')
    arguments = [str(text)]
    for name in entities.filter_inputs(scene):
        beauty = denoised_filters.is_beauty(name)
        arguments += ['--input', entities.INPUT_PREFIX + name, str(files['beauty' if beauty else 'depth']), '-' if beauty else '@1']
    for key in keys:
        arguments += ['--output', denoised_filters.OUTPUT_PREFIX + key, str(OUT / (key + '.exr'))]
    subprocess.run([str(denoised_filters.program(RUNTIME)), *arguments], env=native.environment(RUNTIME), check=True, capture_output=True, creationflags=FLAGS)
    beauty = pixels(files['beauty'], 'beauty')
    for entity, key in zip(FILTERS, keys):
        ours, its = pixels(OUT / (key + '.exr'), 'program'), pixels(files[key], 'xpu2')
        apart = max(abs(a - b) for a, b in zip(ours, its))
        report[entity['name']] = {'apart_from_the_program': apart, 'changes_the_beauty': max(abs(a - b) for a, b in zip(its, beauty)) > .01}
        good = good and apart == 0 and report[entity['name']]['changes_the_beauty']
    # The film's own speed: a frame of 1920 by 1080, its files written at the end with the filter over it.
    began = time.perf_counter()
    _, _, report['at_1080p'] = render('large', 1920, 1080, FILTERS[:1], 1)
    report['at_1080p']['seconds_in_all'] = round(time.perf_counter() - began, 1)
    good = good and report['at_1080p']['fallback'] is None
(OUT / 'report.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
print(json.dumps(report, indent=1))
print('XPU2 display filters: ' + ('passed' if good else 'FAILED'))
raise SystemExit(0 if good else 1)
