# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: rounded edges and geometric fillets in the n-gon scene (MOONRAY_PROBE_SCENE, the user's
nGon_Test_bundled.lxo: meshes whose caps are single polygons of hundreds of corners). Every mesh rounded as its MoonRay
tab would (round_width PROBE_ROUND_WIDTH, default 1 mm), the fillets where they cross made (round_edges.add_fillets),
and the scene written for MoonRay with them (ngon-fillets.rdla) and without (ngon-plain.rdla), with what was found in
test-results/round-edges/ngon-fillets.json."""
import json
import os
import pathlib
import time
import traceback
import lx

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results' / 'round-edges'
out.mkdir(parents=True, exist_ok=True)
report = {}
try:
    lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    from moonray_modo import host, rdla, render_booleans, round_edges
    render_booleans.baker = lambda: root / 'build/native-avx/bin/sdf_bake.exe'
    cache = out / 'ngon-cache'
    cache.mkdir(exist_ok=True)
    render_booleans.cache = lambda: cache
    width = float(os.environ.get('PROBE_ROUND_WIDTH', '0.001'))
    report['fillet_calls'] = []
    held_fillets = render_booleans.fillet_many

    def spy(meshes, requests):
        try:
            strips = held_fillets(meshes, requests)
            report['fillet_calls'].append([None if s is None else len(s[2]) for s in strips])
            return strips
        except Exception:
            report['fillet_calls'].append(traceback.format_exc())
            raise
    render_booleans.fillet_many = spy
    held_run = render_booleans._run_baker

    def run_spy(mode, lines):
        if mode == '--fillet':
            import shutil
            for n, line in enumerate(lines):
                for k in (0, 1):
                    shutil.copy(line[k], str(out / ('ngon-job-%d-%d.mmsh' % (n, k))))
                report.setdefault('jobs', []).append(line[2:])
        printed = held_run(mode, lines)
        report.setdefault('printed', []).append([mode, printed])
        return printed
    render_booleans._run_baker = run_spy
    for label in ('plain', 'fillets'):
        snapshot = host.snapshot()
        for mesh in snapshot.get('meshes') or []:
            mesh['geometry_settings'] = dict(mesh.get('geometry_settings') or {}, round_width=width, round_angle=40.0)
        began = time.perf_counter()
        if label == 'fillets':
            for n, mesh in enumerate(m for m in snapshot['meshes'] if not m.get('round_fillet')):
                body, _ = render_booleans.mesh_body(*render_booleans.world_mesh(mesh))
                (out / ('ngon-mesh-%d.mmsh' % n)).write_bytes(body)
            round_edges.add_fillets(snapshot)
        else:
            snapshot['meshes'] = [m for m in snapshot['meshes'] if not m.get('round_fillet')]
            snapshot['fillet_pairs'] = []
        seconds = time.perf_counter() - began
        fillets = [m for m in snapshot['meshes'] if m.get('round_fillet')]
        report[label] = {'seconds': round(seconds, 2), 'fillets': [(m['name'], len(m['faces'])) for m in fillets],
                         'meshes': [(m.get('name'), len(m.get('faces') or []), max([len(f) for f in m.get('faces') or []] or [0]),
                                     [[round(v, 4) for v in b] for b in zip(*render_booleans.bounds(render_booleans.world_mesh(m)[0]))])
                                    for m in snapshot['meshes'] if not m.get('round_fillet')]}
        text = rdla.scene_text(snapshot, 960, 540, 64, 0.0, str(out / ('ngon-%s.exr' % label)))
        (out / ('ngon-%s.rdla' % label)).write_text(text, encoding='utf-8')
except Exception:
    report['error'] = traceback.format_exc()
(out / 'ngon-fillets.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
lx.eval('app.quit')
