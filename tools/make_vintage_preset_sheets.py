# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""One picture of all of a vintage Preset popup's presets (moonray_modo.vintage_presets), for the docs and to judge them by:
every preset on the same flowers and lights (experiments/dwVintageCamera/garden.py), rendered by MoonRay XPU.

    make_vintage_preset_sheets.py <runtime> <output folder> <lens|glass|film> [--width 360] [--samples 9] [--only NAME ...]

runtime: a folder with moonray.exe and dwVintageCamera's and dwVintageFilter's plug-ins (a kit's own). samples: the square
root of the samples a pixel. The lens sheet renders each preset, a long lens from as much farther back as keeps the flower's
size; the glass sheet puts each in front of a Helios at f/2.8,
the ones for black and white developed on Fine Silver, what they take of the light made up in its exposure; the film sheet
develops one render through every film. A film is shown as the kit shows it, in plain sRGB; the camera's own pictures two
thirds of a stop darker, as the study's are."""
import argparse
import json
import math
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser()
parser.add_argument('runtime', type=Path)
parser.add_argument('output', type=Path)
parser.add_argument('kind', choices=('lens', 'glass', 'film'))
parser.add_argument('--width', type=int, default=360)
parser.add_argument('--samples', type=int, default=9)
parser.add_argument('--only', nargs='+', help='these presets alone, for a closer look')
parser.add_argument('--columns', type=int, default=0)
args = parser.parse_args()
os.environ['VINTAGE_TEST_RUNTIME'] = str(args.runtime.resolve())  # the study's modules take the kit's own lenses with it
sys.path.insert(0, str(ROOT / 'experiments/dwVintageCamera'))
from garden import bin_dir, export_preview, garden, models, preview, render, runtime  # noqa: E402
from moonray_modo import entities, vintage_presets  # noqa: E402

folder = args.output.resolve()
folder.mkdir(parents=True, exist_ok=True)
SPEC = {kind: entities.catalog()[cls]['attributes'] for kind, cls in vintage_presets.CLASSES.items()}
CAMERA = '["near"]=0.001,'
SHOWN = ('Helios-44-2', 2.8)  # the lens the glasses and films are seen through
FLOWER = 0.605  # metres from the garden's camera to the flower it is focused on


def settings(kind, name, leave=(), **changed):
    """A preset's settings as RDLA attributes."""
    text = []
    for key, value in dict(vintage_presets.values(kind, name), **changed).items():
        if key in leave:
            continue
        kind_of = SPEC[kind][key]['type']
        text.append('["%s"]=%s,' % (key, 'Rgb(%g,%g,%g)' % tuple(value) if kind_of == 'Rgb' else
                                    str(bool(value)).lower() if kind_of == 'Bool' else '%d' % value if kind_of == 'Int' else '%g' % value))
    return ' '.join(text)


def once(text, old, new):
    if text.count(old) != 1:
        raise SystemExit('The garden is made another way: ' + old)
    return text.replace(old, new)


def developed(scene, key, films):
    """The scene with the picture developed by dwVintageFilters: films (name, settings) each into <key>-<name>.exr."""
    scene = once(scene, 'SceneVariables {', 'SceneVariables { ["two_stage_output"]=false,')
    scene += '\nlocal raw=RenderOutput("raw") { ["result"]=0, ["file_name"]=%s, ["channel_format"]=0 }\n' % json.dumps(str(folder / (key + '.exr')))
    for name, text in films:
        path = folder / ('%s-%s.exr' % (key, name))
        path.unlink(missing_ok=True)
        scene += ('VintageFilter("%s") { ["input"]=raw, %s }\nRenderOutput("%s-output") { ["result"]=15, ["display_filter"]=VintageFilter("%s"), '
                  '["file_name"]=%s, ["channel_format"]=0 }\n' % (name, text, name, name, json.dumps(str(path))))
    return scene


def slug(name):
    return name.lower().replace(' ', '-')


def tile(key, label, note, square=False):
    """A picture with its preset's name beneath it; a square one centred on the sheet's own shape."""
    width, height = args.width, 2 * args.width // 3
    size = max(11, width // 22)
    out = folder / ('tile-%s.png' % key)
    picture = [folder / (key + '.png')]
    if square:
        picture += ['--resize', '%dx%d' % (height, height)]
    subprocess.run([bin_dir / 'oiiotool.exe', *picture, '--pattern', 'constant:color=0.067,0.074,0.085', '%dx%d' % (width, height + 2 * size + 18), '3',
                    '--paste', '+%d+0' % ((width - height) // 2 if square else 0),
                    '--text:x=8:y=%d:size=%d:color=0.95,0.94,0.9' % (height + size + 6, size), label,
                    '--text:x=8:y=%d:size=%d:color=0.66,0.66,0.63' % (height + 2 * size + 10, size * 3 // 4), note, '-d', 'uint8', '-o', out], check=True)
    return out


names = args.only or vintage_presets.names(args.kind)
tiles = []
for number, name in enumerate(names):
    began, key, square, film = time.perf_counter(), '%s-%s' % (args.kind, slug(name)), False, args.kind == 'film'
    held = vintage_presets.values(args.kind, name)
    if args.kind == 'lens':
        prime = models[held['lens_model']]
        square = held['film_width_aperture'] > 50
        scene = garden(args.width, args.samples, held['dof_aperture'], held['lens_model'], study=True, square=square)
        # Its lens and aperture, and a square frame's film, are the garden's own arguments.
        scene = once(scene, CAMERA, CAMERA + ' ' + settings('lens', name, ('lens_model', 'dof_aperture') + (('film_width_aperture',) if square else ())))
        if prime[1] > 60 and not square:
            away = FLOWER * prime[1] / 58.6  # the garden is laid out for the Helios
            scene = once(scene, '-.026,.009,0,1)', '-.026,.009,%.4f,1)' % (away - FLOWER))
            scene = once(scene, '["dof_focus_distance"]=%g' % FLOWER, '["dof_focus_distance"]=%.4f' % away)
        render(runtime, folder, 'xpu', key, args.width, args.samples, '', scene, height=args.width if square else None)
        note = '%s %g mm, f/%g' % (prime[0], prime[1], held['dof_aperture'])
    else:
        model = [m[0] for m in models].index(SHOWN[0])
        scene = garden(args.width, args.samples, SHOWN[1], model)
        if args.kind == 'glass':
            scene = once(scene, CAMERA, CAMERA + ' ["front_filter"]=VintageFilter("glass"),')
            monochrome = name.endswith('Black and White')
            r, g, b = held['transmission']
            stops = -math.log2(.27 * r + .62 * g + .11 * b)  # as the black and white film weighs them
            film = monochrome
            developer = settings('film', 'Fine Silver', exposure=stops) if monochrome else settings('film', 'No Film')
            render(runtime, folder, 'xpu', key, args.width, args.samples, '', developed(scene, key, [('glass', settings('glass', name) + ' ' + developer)]))
            key, note = key + ('-glass' if monochrome else ''), 'on Fine Silver, exposed %.1f stops more' % stops if monochrome else 'camera output'
        else:
            if number == 0:  # one render, developed through each
                render(runtime, folder, 'xpu', 'film', args.width, args.samples, '',
                       developed(scene, 'film', [(slug(n), settings('film', n)) for n in names]))
            note = next(label for label, value in SPEC['film']['stock']['enum'].items() if value == held['stock'])
    export_preview(folder, key, gain=1) if film else preview(folder, key)
    tiles.append(tile(key, name, note, square))
    print('%-28s %.1f s' % (name, time.perf_counter() - began), flush=True)
columns = args.columns or (5 if len(tiles) > 6 else 3)
rows = (len(tiles) + columns - 1) // columns
subprocess.run([bin_dir / 'oiiotool.exe', *tiles, '--mosaic:pad=4', '%dx%d' % (columns, rows), '--iscolorspace', 'srgb_rec709_scene',
                '--attrib', 'colorInteropID', 'srgb_rec709_scene', '-d', 'uint8', '-o', folder / ('%s-presets.png' % args.kind)], check=True)
print('sheet', folder / ('%s-presets.png' % args.kind))
