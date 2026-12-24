# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what writing a kept reading as XPU2's scene costs (rdla.scene_text with its geometry's binary lists), in Modo,
where the geometry adapter's quick ways are there. PROBE_READING: a file of the Scene cache's Scenes folder; twice, the second
with everything written once before; PROBE_PROFILE=1: with where the time goes. PROBE_DETAIL=fine: as the preview window's
realtime writes it, its dense meshes made lighter. PROBE_HANDS: how many threads look at the meshes (ahead.HANDS). With a
digest of what was written, to hold one version of the code against another. PROBE_OUT/<PROBE_LABEL>.txt and .rdla."""
import cProfile
import hashlib
import io
import os
import pathlib
import pickle
import pstats
import threading
import time
import traceback

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\write-time'))
out.mkdir(parents=True, exist_ok=True)
lines = []


def work():
    try:
        began = time.perf_counter()
        with open(os.environ['PROBE_READING'], 'rb') as stream:
            signature, (frozen, standing) = pickle.load(stream)
        read = time.perf_counter()
        from moonray_modo import evaluated  # noqa: F401  (its hook for the rows)
        scene = pickle.loads(frozen)
        lines.append('file read %.2f s, unpickled %.2f s, %d meshes, %d MB' % (read - began, time.perf_counter() - read, len(scene['meshes']), len(frozen) >> 20))
        del frozen
        if os.environ.get('PROBE_DETAIL'):
            scene['_geometry_detail'] = os.environ['PROBE_DETAIL']
            scene['_realtime'] = True
        from moonray_modo import ahead, rdla, rdlb
        ahead.HANDS = int(os.environ.get('PROBE_HANDS') or ahead.HANDS)
        for turn in range(2):
            profile = cProfile.Profile() if os.environ.get('PROBE_PROFILE') == '1' else None
            began = time.perf_counter()
            if profile:
                profile.enable()
            with rdlb.collecting() as sink:
                text = rdla.scene_text(scene, 1080, 608)
            made = time.perf_counter()
            pieces = sink.pieces()
            if profile:
                profile.disable()
            lines.append('turn %d: text %.2f s (%d kB), pieces %.2f s (%d MB)' % (turn, made - began, len(text) >> 10, time.perf_counter() - made, len(pieces) >> 20))
            lines.append('written: text %s, lists %s' % (hashlib.blake2b(text.encode('utf-8'), digest_size=12).hexdigest(),
                                                         hashlib.blake2b(bytes(pieces), digest_size=12).hexdigest()))
            if not turn:
                (out / (os.environ.get('PROBE_LABEL', 'write') + '.rdla')).write_text(text, encoding='utf-8')
            if profile:
                shown = io.StringIO()
                held = pstats.Stats(profile, stream=shown)
                held.sort_stats('tottime').print_stats(26)
                held.sort_stats('cumulative').print_stats(34)
                lines.extend(line[:190] for line in shown.getvalue().splitlines() if line.strip())
    except Exception:
        lines.append(traceback.format_exc())


# On a thread, as the preview window writes it (render.SceneWriter), Modo's own thread waiting for it.
thread = threading.Thread(target=work)
thread.start()
thread.join()
(out / (os.environ.get('PROBE_LABEL', 'write') + '.txt')).write_text('\n'.join(lines), encoding='utf-8')
