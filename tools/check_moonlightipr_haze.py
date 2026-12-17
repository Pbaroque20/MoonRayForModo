# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR draws haze (dwFogVolume's Particles; the user, 2026-12-16: coloured haze and sunsets): a slab of haze
150 m deep and 16 km long, starting 500 m ahead, a low sun (3 degrees) beyond it, seen from 30 m up, for fine smoke
(0.1 micrometres), dust (0.6) and water (10). Fine smoke reddens the light that crosses the most of it: the haze's band
at the horizon is orange (its rows' red over blue half as much again as water's). Through the kit's own fog
(entities.fog_as_rain) and packer. And inside: the camera within the slab, which MoonLightIPR once drew none of (Renderer's updateCameraMedium).
Writes test-results/moonlightipr-haze/<case>.pfm/.ppm and report.json."""
import json
import math
import pathlib
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'kit/MoonRayForModo/python')]
import check_moonlightipr_session as fixture  # noqa: E402
from moonray_modo import entities  # noqa: E402

folder = ROOT / 'test-results/moonlightipr-haze'
folder.mkdir(parents=True, exist_ok=True)
SUN = 3.0


def haze(particles, radius_um, z=-8500.0):
    made = {'class': 'FogVolume', 'identity': 'haze', 'name': 'Haze',
            'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 75, z, 1], 'attributes': {},
            'parameters': {'particles': particles, 'droplet_radius': radius_um, 'droplet_spread': 0.2, 'visibility': 4875.0,
                           'modo_size': [16000.0, 150.0, 16000.0], 'modo_sun': 'Sun'}}
    return entities.fog_as_rain(made)


def scene(particles, radius_um, z=-8500.0):
    sun_dir = [0.0, math.sin(math.radians(SUN)), -math.cos(math.radians(SUN))]
    return {
        'camera': {'matrix': fixture.look_at([0, 30, 0], [0, 30 + 1000 * math.tan(math.radians(3)), -1000]), 'focal_mm': 20.0, 'film_mm': 36.0},
        'materials': {}, 'meshes': [], 'entities': [haze(particles, radius_um, z)],
        'lights': [{'kind': 'DistantLight', 'identity': 'sun', 'name': 'Sun', 'color': [1, 1, 1], 'intensity': 1.5, 'angle': 2.5,
                    'matrix': fixture.look_at([0, 0, 0], [-v for v in sun_dir])}],
        'environments': [{'kind': 'constant', 'name': 'Sky', 'intensity': 0.25, 'zenith': [.12, .25, .6], 'nadir': [.12, .25, .6]}]}


def measure(pixels, width=960):
    """The brightest pixel (the glow about the sun) and the reddest row's red over blue (the band at the horizon)."""
    values = struct.unpack('<%df' % (len(pixels) // 4), pixels)
    n = len(values) // 3
    best = max(range(n), key=lambda i: values[3 * i] + values[3 * i + 1] + values[3 * i + 2])
    reddest = 0.0
    for row in range(n // width):
        r = sum(values[3 * (row * width + x)] for x in range(width))
        b = sum(values[3 * (row * width + x) + 2] for x in range(width))
        reddest = max(reddest, r / max(1e-9, b))
    return {'glow': [round(v, 2) for v in values[3 * best:3 * best + 3]], 'reddest_row_red_over_blue': round(reddest, 2)}


def main():
    for stale in folder.glob('*.mls'):
        stale.unlink()
    session = fixture.Session(folder)
    report = {}
    try:
        # inside: the camera within the slab (the user, 2026-12-16: a fog or ice cloud around the camera showed nothing in
        # MoonLightIPR; Renderer's updateCameraMedium starts camera paths in it).
        for name, particles, radius, z in (('smoke01', 2, 0.1, -8500.0), ('dust06', 1, 0.6, -8500.0), ('water10', 0, 10.0, -8500.0),
                                           ('inside', 2, 0.1, 0.0)):
            result = session.submit(scene(particles, radius, z))
            fixture.write_images(folder / name, result['pixels'])
            report[name] = dict(measure(result['pixels']), seconds=round(result['done_ms'] / 1000, 2))
            print('%-8s %s' % (name, report[name]))
    finally:
        session.process.kill()
    (folder / 'report.json').write_text(json.dumps(report, indent=1))
    if not report['smoke01']['reddest_row_red_over_blue'] > 1.5 * report['water10']['reddest_row_red_over_blue']:
        raise SystemExit('fine smoke did not redden the light through it more than water')
    if not report['inside']['reddest_row_red_over_blue'] > 1.5 * report['water10']['reddest_row_red_over_blue']:
        raise SystemExit('the camera inside the haze saw none of it')


if __name__ == '__main__':
    main()
