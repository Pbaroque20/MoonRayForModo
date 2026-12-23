# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what a scene's first reading and writing take as the preview does them, and where Modo's thread is
meanwhile. Opens MOONRAY_PROBE_SCENE, reads it (host.snapshot), waits for what is worked out beside the reading
(ahead.py) and writes it with its geometry as binary (rdla.scene_text, rdlb.collecting) on a thread of its own, twice:
as a Modo just started has it, and again.

MOONRAY_PROBE_AHEAD: 'now' (as the kit has it), 'after' (its work begun when the reading is done) or 'none'.
Writes test-results/reading-time/<MOONRAY_PROBE_TAG>.json."""
import hashlib
import json
import os
import pathlib
import sys
import threading
import time
import traceback
from collections import Counter
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\reading-time')
out.mkdir(parents=True, exist_ok=True)
result = {}
main = threading.main_thread().ident


def sampled(work):
    """What work gives, how long it took, and the kit's own lines Modo's thread stood in the longest."""
    rows, done = Counter(), threading.Event()
    me = threading.get_ident()

    def look():
        last = time.perf_counter()
        while not done.wait(0.002):
            frame = sys._current_frames().get(me)
            now = time.perf_counter()
            names = []
            while frame is not None and len(names) < 40:
                name = os.path.basename(frame.f_code.co_filename)
                names.append('%s:%d %s' % (name, frame.f_lineno, frame.f_code.co_name))
                frame = frame.f_back
            rows[' < '.join(names[:2])] += (now - last) * 1e3
            last = now
    watcher = threading.Thread(target=look, daemon=True)
    if os.environ.get('MOONRAY_PROBE_SAMPLED'):
        watcher.start()
    began = time.perf_counter()
    value = work()
    took = time.perf_counter() - began
    done.set()
    return value, round(took, 3), [[round(v), k] for k, v in rows.most_common(30)]


try:
    lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    from moonray_modo import ahead, host, rdla, rdlb
    way = os.environ.get('MOONRAY_PROBE_AHEAD', 'now')
    taken = []
    take = ahead.take
    if way != 'now':
        ahead.take = lambda mesh, materials=(): taken.append((mesh, materials))
    for label in ('first', 'again'):
        entry = result[label] = {}
        shot, entry['reading'], entry['reading at'] = sampled(host.snapshot)
        # (An adapter built with a clock in its mesh reader says what each of its steps took.)
        from moonray_modo import mesh_reader
        clock = getattr(mesh_reader.bridge(), 'MR_mesh_times', None)
        if clock is not None:
            import ctypes
            clock.restype = ctypes.c_char_p
            entry['mesh times'] = clock().decode()

        def write():
            began = time.perf_counter()
            if way == 'after':
                for one in taken:
                    take(*one)
            ahead.wait()
            entry['waited'] = round(time.perf_counter() - began, 3)
            with rdlb.collecting() as sink:
                text = rdla.scene_text(shot, 976, 549)
            entry['written'] = round(time.perf_counter() - began, 3)
            entry['text'] = hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]
            entry['binary'] = hashlib.sha256(bytes(sink.payload())).hexdigest()[:16]
        thread = threading.Thread(target=write)
        thread.start()
        thread.join()
        del taken[:]
    result['way'] = way
except Exception:
    result['error'] = traceback.format_exc()
(out / (os.environ.get('MOONRAY_PROBE_TAG', 'run') + '.json')).write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
