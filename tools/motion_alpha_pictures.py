# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Pictures of tools/probe_gui_motion_alpha.py's frames for the Parameter Soak Testing page: a row for each engine
(MoonRay, XPU2, MoonLightIPR), and in it the Straight file laid over a checker as Photoshop reads it (its colour times
its alpha, then the checker beneath), the Premultiplied file laid over the same checker as After Effects and Nuke read
it (its colour as it is, the checker beneath), and the alpha. Clean edges in both, and no sky in the trail, is what the
alpha choice promises; a halo or a dark rim would show here.

    motion_alpha_pictures.py <probe folder> <picture.jpg> [<width of a panel>]"""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = Path(os.environ.get('MOONRAY_MODO_RUNTIME') or ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime')
ENGINES = (('xpu', 'MoonRay'), ('xpu2', 'XPU2'), ('moonlightipr', 'MoonLightIPR'))


def tool(*args):
    env = dict(os.environ, PATH=str(RUNTIME) + os.pathsep + os.environ.get('PATH', ''))
    done = subprocess.run([str(RUNTIME / 'oiiotool.exe')] + [str(a) for a in args], capture_output=True, text=True, env=env)
    if done.returncode:
        raise RuntimeError(done.stdout + done.stderr)
    return done.stdout


def size(path):
    info = tool('--info', path).split(':', 1)[1]
    width, height = info.split(',')[0].split('x')
    return int(width), int(height)


def main():
    folder, target = Path(sys.argv[1]), Path(sys.argv[2])
    panel = int(sys.argv[3]) if len(sys.argv) > 3 else 360
    frames = folder / 'frames'
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        tiles = []
        for engine, label in ENGINES:
            straight = next((p for p in sorted(frames.glob(engine + '_straight*.exr')) if 'denoised' not in p.name), None)
            premult = next((p for p in sorted(frames.glob(engine + '_premultiplied*.exr')) if 'denoised' not in p.name), None)
            if not straight or not premult:
                continue
            width, height = size(straight)
            high = max(1, round(panel * height / width))
            checker = work / 'checker.exr'
            square = max(4, width // 24)
            tool('--pattern', 'checker:width=%d:height=%d:color1=0.18,0.18,0.18:color2=0.55,0.55,0.55' % (square, square),
                 '%dx%d' % (width, height), 3, '--ch', 'R,G,B,A=1', '-d', 'float', '-o', checker)
            # Straight: the colour is the surface's own, alpha beside it; Photoshop multiplies them before laying it over.
            over_s = work / ('%s_s.exr' % engine)
            tool('--no-autopremult', straight, '--ch', 'R,G,B,A', '--premult', checker, '--over', '-o', over_s)
            # Premultiplied: the colour already times its alpha, laid over as it is.
            over_p = work / ('%s_p.exr' % engine)
            tool('--no-autopremult', premult, '--ch', 'R,G,B,A', checker, '--over', '-o', over_p)
            alpha = work / ('%s_a.exr' % engine)
            tool('--no-autopremult', straight, '--ch', 'A,A,A', '--chnames', 'R,G,B', '-o', alpha)
            for kind, source in (('s', over_s), ('p', over_p), ('a', alpha)):
                shown = work / ('%s_%s.png' % (engine, kind))
                # The label in white on a dark band across the panel's top: readable over the checker and the alpha.
                tool(source, '--ch', 'R,G,B', '--resize', '%dx%d' % (panel, high),
                     *([] if kind == 'a' else ['--colorconvert', 'linear', 'sRGB']),
                     '--box:color=0.05,0.05,0.05:fill=1', '0,0,%d,28' % (panel - 1),
                     '--text:x=8:y=21:size=17:color=1,1,1', '%s - %s' % (label, {'s': 'Straight', 'p': 'Premultiplied',
                                                                                'a': 'alpha'}[kind]),
                     '-d', 'uint8', '-o', shown)
                tiles.append(shown)
        if not tiles:
            raise SystemExit('No frames in ' + str(frames))
        target.parent.mkdir(parents=True, exist_ok=True)
        tool(*tiles, '--mosaic:pad=4', '3x%d' % (len(tiles) // 3), '--ch', 'R,G,B', '-d', 'uint8', '--quality', 88, '-o', target)
    print(target)


if __name__ == '__main__':
    main()
