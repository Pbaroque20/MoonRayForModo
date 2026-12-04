# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Soak tests' judge for the animation suite (tools/soak/suite_animation.py): judge.py first, then the checks it cannot
express, on the pictures it rendered (each frame of each path, by each engine, kept beside the capture).

    judge_animation.py <capture folder> --moonray <runtime> [--xpu2 <runtime-xpu2>] [--engines ...] [--fresh] ...

Arguments as judge.py's. The checks, per engine (animation.json, written by the suite, says the frames and paths):
  - blur:      each moving cell (check 'blur', frame 10; check 'camera', frame 50) differs from 'form' (blur off) in
               'blur_on' by at least RESPOND, its brightness within BLUR_BRIGHTNESS (blur moves light, it makes none);
  - shutter:   'form' (0), 'shutter_0p25', 'blur_on' (0.5), 'shutter_1p0': each differs from the one before, and the
               change from 'form' grows with the shutter;
  - light:     'light_motion_off' (blur on, the light motion override off): the light's cell changes from 'form' less
               than half as much as in 'blur_on' (its light is not blurred); MoonRay and XPU2 only (MoonLightIPR reads
               the override as it packs, in the judge's process: judge.py has no per-path environment);
  - still:     frames 30-34 of a still scene: with Same Noise Every Frame ('noise_locked') each frame's pixels match
               frame 30's (within LOCKED); without it ('form') they differ (noise changes frame to frame), but the
               picture does not: brightness within STILL_BRIGHTNESS, tiles within STILL;
  - keyed:     the keyed colour: red over blue on 40, blue over red on 42, 41 between them, each frame differing;
  - camera:    frame 60 (the camera one cell across) at each cell's rectangle moved one cell left matches frame 50
               (sharp, 'form') at the cell's own rectangle within STILL, and differs from it at the same rectangle.
Writes <capture>/judged/animation_report.json; the verdict is NOT SHIPPABLE where judge.py's or any of these fail."""
import argparse
import json
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import judge  # noqa: E402

BLUR_BRIGHTNESS = 0.15
LOCKED = 0.002          # pixel RMS difference over the cell's mean luminance
STILL = 0.06            # tile change (judge.change) allowed to noise alone
STILL_BRIGHTNESS = 0.02


def crop_pixels(image, rect):
    w, h, v = image
    x0, y0, x1, y1 = rect
    out = []
    for y in range(max(0, y0), min(h, y1)):
        for x in range(max(0, x0), min(w, x1)):
            i = (y * w + x) * 3
            out.append(.2126 * v[i] + .7152 * v[i + 1] + .0722 * v[i + 2])
    return out


def crop_rgb(image, rect):
    w, h, v = image
    x0, y0, x1, y1 = rect
    s, n = [0.0, 0.0, 0.0], 0
    for y in range(max(0, y0), min(h, y1)):
        for x in range(max(0, x0), min(w, x1)):
            i = (y * w + x) * 3
            for k in range(3):
                s[k] += v[i + k]
            n += 1
    return [x / max(1, n) for x in s]


def pixel_rms(a, b):
    d = math.sqrt(judge.mean([(x - y) ** 2 for x, y in zip(a, b)]))
    return d / max(1e-6, max(judge.mean(a), judge.mean(b)))


def brightness(a, b):
    return judge.mean(a) / max(1e-6, judge.mean(b)) - 1


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument('capture', type=Path)
    p.add_argument('--engines', default='moonray,xpu2,moonlightipr')
    a, _ = p.parse_known_args(argv)
    argv = list(sys.argv[1:] if argv is None else argv)
    status = judge.main(argv)
    engines = [e for e in a.engines.split(',') if e]
    layout = json.loads((a.capture / 'layout.json').read_text(encoding='utf-8'))
    spec = json.loads((a.capture / 'animation.json').read_text(encoding='utf-8'))
    cells = layout['cells']
    images, fails, notes = {}, [], []

    def image(f, path, engine):
        key = (f, path, engine)
        if key not in images:
            pfm = a.capture / ('frame_%d__%s_%s.pfm' % (f, path, engine))
            images[key] = judge.read_pfm(pfm) if pfm.is_file() else None
        return images[key]

    def fail(where, why):
        fails.append({'where': where, 'why': why})

    def tiles(c, f, path, engine, rect=None):
        im = image(f, path, engine)
        return judge.crop_tiles(im, rect or c['rect']) if im and c.get('rect') else None

    for engine in engines:
        # Blur on against off, at each moving cell's frame.
        for c in cells:
            if c['check'] not in ('blur', 'camera'):
                continue
            f = spec['blur_frame'] if c['check'] == 'blur' else spec['camera_blur_frame']
            off, on = tiles(c, f, 'form', engine), tiles(c, f, 'blur_on', engine)
            where = '%s frame %d %s' % (c['name'], f, engine)
            if not off or not on:
                fail(where, 'blur: not rendered in form or blur_on')
                continue
            d, b = judge.change(off, on), brightness(on, off)
            notes.append({'where': where + ' blur', 'change': round(d, 4), 'brightness': round(b, 4)})
            if d < judge.RESPOND:
                fail(where, 'not blurred: %.1f%% change from blur off to on' % (100 * d))
            if abs(b) > BLUR_BRIGHTNESS:
                fail(where, 'blur changes brightness by %+.0f%%' % (100 * b))
        # The shutter length series.
        series = spec['shutter_series']
        for c in cells:
            if c['check'] != 'blur':
                continue
            f, off = spec['blur_frame'], tiles(c, spec['blur_frame'], 'form', engine)
            grown = []
            for (before, _), (after, length) in zip(series, series[1:]):
                x, y = tiles(c, f, before, engine), tiles(c, f, after, engine)
                where = '%s %s %s' % (c['name'], after, engine)
                if not x or not y or not off:
                    fail(where, 'shutter series: not rendered')
                    continue
                d = judge.change(x, y)
                grown.append((length, judge.change(off, y)))
                notes.append({'where': where, 'change': round(d, 4)})
                if d < judge.RESPOND:
                    fail(where, 'redundant: %.1f%% change from %s' % (100 * d, before))
            for (l0, d0), (l1, d1) in zip(grown, grown[1:]):
                if d1 <= d0:
                    fail('%s shutter %s %s' % (c['name'], l1, engine), 'blur does not grow with the shutter: %.3f at %s, %.3f at %s' % (d0, l0, d1, l1))
        # The light motion override.
        if engine != 'moonlightipr':
            for c in cells:
                if c['check'] != 'blur' or not c['meta'].get('light'):
                    continue
                f = spec['blur_frame']
                off, on, held = (tiles(c, f, p, engine) for p in ('form', 'blur_on', spec['light_off_path']))
                where = '%s %s %s' % (c['name'], spec['light_off_path'], engine)
                if not off or not on or not held:
                    fail(where, 'light motion: not rendered')
                    continue
                d_on, d_off = judge.change(off, on), judge.change(off, held)
                notes.append({'where': where, 'blur_on': round(d_on, 4), 'override_off': round(d_off, 4)})
                if not d_off < d_on / 2:
                    fail(where, 'the light still blurs with light motion off: %.1f%% against %.1f%% with it on' % (100 * d_off, 100 * d_on))
        # Render Animation's frames of a still scene.
        still = spec['still_frames']
        for c in cells:
            if c['check'] != 'still' or not c.get('rect'):
                continue
            for path, locked in ((spec['locked_path'], True), (spec['unlocked_path'], False)):
                first = image(still[0], path, engine)
                if not first:
                    fail('%s %s %s' % (c['name'], path, engine), 'still frames: frame %d not rendered' % still[0])
                    continue
                px0, t0 = crop_pixels(first, c['rect']), judge.crop_tiles(first, c['rect'])
                for f in still[1:]:
                    im = image(f, path, engine)
                    where = '%s frame %d %s %s' % (c['name'], f, path, engine)
                    if not im:
                        fail(where, 'still frames: not rendered')
                        continue
                    rms, t = pixel_rms(px0, crop_pixels(im, c['rect'])), judge.crop_tiles(im, c['rect'])
                    d, b = judge.change(t0, t), brightness(t, t0)
                    notes.append({'where': where, 'pixel_rms': round(rms, 5), 'change': round(d, 4), 'brightness': round(b, 4)})
                    if locked and rms > LOCKED:
                        fail(where, 'Same Noise Every Frame on, yet frame %d differs from %d: %.2f%% pixel RMS' % (f, still[0], 100 * rms))
                    if not locked:
                        if rms <= LOCKED:
                            fail(where, 'Same Noise Every Frame off, yet the noise is the same as frame %d' % still[0])
                        if d > STILL or abs(b) > STILL_BRIGHTNESS:
                            fail(where, 'a still scene changes more than its noise: %.1f%% tiles, %+.1f%% brightness' % (100 * d, 100 * b))
        # The keyed colour.
        for c in cells:
            if c['check'] != 'keyed' or not c.get('rect'):
                continue
            frames = spec['keyed_frames']
            rgb = {f: crop_rgb(image(f, 'form', engine), c['rect']) for f in frames if image(f, 'form', engine)}
            where = '%s %s' % (c['name'], engine)
            if len(rgb) != len(frames):
                fail(where, 'keyed colour: not every frame rendered')
                continue
            notes.append({'where': where, 'rgb': {str(f): [round(x, 4) for x in v] for f, v in rgb.items()}})
            red, mid, blue = (rgb[f] for f in frames)
            if not red[0] > red[2]:
                fail(where, 'frame %d is not red: %s' % (frames[0], red))
            if not blue[2] > blue[0]:
                fail(where, 'frame %d is not blue: %s' % (frames[-1], blue))
            if not (min(red[0], blue[0]) < mid[0] < max(red[0], blue[0]) and min(red[2], blue[2]) < mid[2] < max(red[2], blue[2])):
                fail(where, 'frame %d is not between its keys: %s' % (frames[1], mid))
            for f0, f1 in zip(frames, frames[1:]):
                d = judge.change(tiles(c, f0, 'form', engine), tiles(c, f1, 'form', engine))
                if d < judge.RESPOND:
                    fail(where, 'frame %d ignores the keyed colour: %.1f%% change from %d' % (f1, 100 * d, f0))
        # The moved camera.
        shift = int(spec['camera_shift_pixels'])
        moved, sharp = spec['camera_moved_frame'], spec['camera_blur_frame']
        for c in cells:
            if c['check'] != 'camera' or not c.get('rect'):
                continue
            x0, y0, x1, y1 = c['rect']
            if x0 - shift < 0:
                continue
            here, there = tiles(c, sharp, 'form', engine), tiles(c, moved, 'form', engine, [x0 - shift, y0, x1 - shift, y1])
            same_place = tiles(c, moved, 'form', engine)
            where = '%s frame %d %s' % (c['name'], moved, engine)
            if not here or not there or not same_place:
                fail(where, 'camera: not rendered')
                continue
            d, d_same = judge.change(here, there), judge.change(here, same_place)
            notes.append({'where': where, 'shifted': round(d, 4), 'unshifted': round(d_same, 4)})
            if d > STILL:
                fail(where, 'the moved camera does not show the cell one cell across: %.1f%% change' % (100 * d))
            if d_same < judge.RESPOND:
                fail(where, 'the camera did not move: %.1f%% change at the same place' % (100 * d_same))

    out = a.capture / 'judged'
    out.mkdir(exist_ok=True)
    verdict = 'SHIPPABLE' if not fails and status == 0 else 'NOT SHIPPABLE'
    (out / 'animation_report.json').write_text(json.dumps({'verdict': verdict, 'judge_status': status, 'failures': fails, 'notes': notes},
                                                          indent=1), encoding='utf-8')
    for x in fails:
        print('FAIL %s: %s' % (x['where'], x['why']))
    print('animation %s: %d animation failures (judge.py %s). Report: %s' % (verdict, len(fails), 'passed' if status == 0 else 'failed',
                                                                               out / 'animation_report.json'))
    return 0 if verdict == 'SHIPPABLE' else 1


if __name__ == '__main__':
    sys.exit(main())
