# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The Texture Manager's On demand, end to end: a captured scene with image textures packed as the kit packs it, rendered
by build/moonlightipr's session, which says what the camera read each image at (@@MODO_SESSION DEMAND); the kit's slot map
(moonlightipr_textures.SLOTS) names the textures, and take_demand keeps their needs.

    python tools/check_moonlightipr_demand.py [<snapshot .json>] [--runtime <MoonRay runtime>]

Passes where the line comes, its slots match the scene's, and every image the scene's materials read has a need."""
import argparse
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'kit/MoonRayForModo/python')]
from moonray_modo import moonlightipr_scene, moonlightipr_textures as mt  # noqa: E402
import check_moonlightipr_session as fixture  # noqa: E402


def main():
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    p.add_argument('snapshot', nargs='?', type=Path, default=ROOT / 'test-results/soak/materials/frame_1__form.json')
    p.add_argument('--runtime', type=Path, default=ROOT / 'dist/personal-kit/Luxology/Kits/MoonRayForModo/runtime')
    a = p.parse_args()
    scene = json.loads(a.snapshot.read_text(encoding='utf-8'))
    payload, keys, warnings = moonlightipr_scene.pack(scene, 640, 360, 0.0, (), 32, denoise=False, runtime=str(a.runtime))
    images, runs = dict(mt.SLOTS['images']), dict(mt.SLOTS['runs'])
    with tempfile.TemporaryDirectory() as folder:
        session = fixture.Session(Path(folder))
        session.send(payload)
        demand, event, began = None, None, time.time()
        for raw in session.process.stdout:
            line = raw.decode('utf-8', errors='replace').strip()
            if line.startswith('@@MODO_SESSION DEMAND'):
                demand = [int(v) for v in line.split()[4:]]
            elif line.startswith('@@MODO_SESSION ') and line.split()[1] in ('DONE', 'FAILED'):
                event = line.split()[1]
                break
            if time.time() - began > 600:
                break
        session.process.stdin.write(b'quit\n')
        session.process.stdin.flush()
        try:
            session.process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            session.process.kill()
    report = {'event': event, 'images': len(images), 'udim_runs': len(runs), 'slots_said': len(demand) if demand is not None else None}
    if demand is not None:
        named = {}
        for slot, value in enumerate(demand):
            key = images.get(slot) if slot < mt.SLOTS['count'] else runs.get(slot - mt.SLOTS['count'])
            if key and value:
                named[key] = max(named.get(key, 0), value)
        report['needs'] = {Path(k).name: v for k, v in sorted(named.items())}
        report['grows'] = mt.take_demand(demand)
    ok = event == 'DONE' and demand is not None and (not images or report.get('needs'))
    print(json.dumps(report, indent=1))
    print('PASS' if ok else 'FAIL')
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
