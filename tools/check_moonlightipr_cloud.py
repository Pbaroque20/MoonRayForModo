# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR draws an iridescent cloud (dwIridescentCloud; the user, 2026-12-16): a pileus over a cumulus that hides
the sun, its droplets from small at its edges to larger in its core (rainbow/cloud_depth.h), against the same veil with
droplets all of the core's size. Both are the kit's own cloud (entities.fog_as_rain: its depth block and frame) through
the kit's packer (moonlightipr_volumes.clouds, form 'm'). The iridescent veil's colours differ from the uniform one's
near the sun; elsewhere they are alike. Writes test-results/moonlightipr-cloud/<case>.pfm/.ppm and report.json.

Needs the runtime's modo_vdb_grid (MOONRAY_MODO_RUNTIME) and the cloud VDB (argument, or the user's test cloud)."""
import json
import math
import os
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'kit/MoonRayForModo/python')]
import check_moonlightipr_session as fixture  # noqa: E402
from moonray_modo import entities  # noqa: E402

VDB = sys.argv[1] if len(sys.argv) > 1 else 'H:/Textures/10 VDB Clouds/vdbcloud_103_standardnoiseycloud.vdb'
folder = ROOT / 'test-results/moonlightipr-cloud'
folder.mkdir(parents=True, exist_ok=True)
D = 5000.0


def ahead(deg):
    return D * math.tan(math.radians(deg))


def placed(scale, centre):
    """The VDB's matrix: scaled, its middle (about -0.2, 0.05, -0.36 in its own units) at centre."""
    sx, sy, sz = scale
    return [sx, 0, 0, 0, 0, sy, 0, 0, 0, 0, sz, 0, centre[0] + 0.2 * sx, centre[1] - 0.05 * sy, centre[2] + 0.36 * sz, 1]


def cloud(identity, matrix, edge, core, depth, spread, visibility):
    made = {'class': 'IridescentCloudVolume', 'identity': identity, 'name': identity, 'matrix': matrix, 'attributes': {},
            'parameters': {'model': VDB, 'density_grid': 'density', 'edge_droplet_size': edge, 'core_droplet_size': core,
                           'core_droplet_depth': depth, 'droplet_spread': spread, 'visibility': visibility, 'modo_sun': 'Sun'}}
    return entities.fog_as_rain(made)


def scene(iridescent):
    sun_dir = [0.0, math.sin(math.radians(14)), -math.cos(math.radians(14))]
    cumulus = cloud('cumulus', placed((350, 350, 350), [0, ahead(12), -D]), 10.0, 10.0, 100.0, 0.3, 500.0)
    veil = cloud('veil', placed((420, 30, 300), [ahead(-6), ahead(16), -D + 300]), 2.0 if iridescent else 8.0, 8.0, 30.0, 0.05, 2500.0)
    return {
        'camera': {'matrix': fixture.look_at([0, 0, 0], [0, ahead(13), -D]), 'focal_mm': 24.0, 'film_mm': 36.0},
        'materials': {}, 'meshes': [], 'entities': [cumulus, veil],
        'lights': [{'kind': 'DistantLight', 'identity': 'sun', 'name': 'Sun', 'color': [1, 1, 1], 'intensity': 3.0, 'angle': 0.53,
                    'matrix': fixture.look_at([0, 0, 0], [-v for v in sun_dir])}],
        'environments': [{'kind': 'constant', 'name': 'Sky', 'intensity': 1.0, 'zenith': [.12, .25, .6], 'nadir': [.12, .25, .6]}]}


def colourful(pixels):
    """How far the picture's lit pixels are from grey, on average (chromaticity), and the most."""
    import struct
    values = struct.unpack('<%df' % (len(pixels) // 4), pixels)
    total = most = count = 0.0
    for r, g, b in zip(values[0::3], values[1::3], values[2::3]):
        s = r + g + b
        if s < 0.05:
            continue
        spread = (max(r, g, b) - min(r, g, b)) / s
        total, most, count = total + spread, max(most, spread), count + 1
    return {'mean': round(total / max(1, count), 4), 'most': round(most, 4), 'lit': int(count)}


def main():
    for stale in folder.glob('*.mls'):
        stale.unlink()
    session = fixture.Session(folder)
    report = {}
    try:
        for name, iridescent in (('uniform', False), ('iridescent', True)):
            result = session.submit(scene(iridescent))
            fixture.write_images(folder / name, result['pixels'])
            report[name] = dict(colourful(result['pixels']), seconds=round(result['done_ms'] / 1000, 2))
            print('%-11s %s' % (name, report[name]))
    finally:
        session.process.kill()
    (folder / 'report.json').write_text(json.dumps(report, indent=1))
    if report['iridescent']['lit'] == 0:
        raise SystemExit('the clouds were not drawn')


if __name__ == '__main__':
    main()
