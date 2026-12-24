# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what a whole reading of PROBE_SCENE costs Modo's thread, and what one for the other engine costs after it
with nothing edited in between ("there should only be one scene load", the user, 2026-12-23). PROBE_ENGINES (xpu2
moonlightipr), read one after the other in one Modo; the cache folder is the probe's own (PROBE_OUT/cache), emptied by
nothing: remove it for a cold start. PROBE_CODE: a word the readings are kept under in place of the kit's own code, so
that one kept before a change of the kit is taken after it, to time what comes after; PROBE_WHOLE=0: the whole reading is not
looked for, only its meshes' (a scene saved since). Writes PROBE_OUT/<PROBE_LABEL>.json: each reading's seconds, what the geometry cache says
of it (geometry_cache.LAST), the key it would be kept under, and with PROBE_PROFILE=1 where the time went."""
import copy
import cProfile
import io
import json
import os
import pathlib
import pickle
import pstats
import threading
import time
import traceback
import lx

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\engine-switch'))
out.mkdir(parents=True, exist_ok=True)
report = {'readings': []}


def save():
    (out / (os.environ.get('PROBE_LABEL', 'report') + '.json')).write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')


try:
    from moonray_modo import cache_folder, evaluated, geometry_cache, host, scene_reading
    cache_folder._HELD['root'], cache_folder._HELD['scene'] = pathlib.Path(os.environ.get('PROBE_CACHE') or out / 'cache'), True
    if os.environ.get('PROBE_CODE'):
        scene_reading._READING_CODE[:] = [os.environ['PROBE_CODE']]
        scene_reading._ADAPTER[:] = [os.environ['PROBE_CODE']]
    began = time.perf_counter()
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    report['open_seconds'] = round(time.perf_counter() - began, 2)
    report['changed_when_opened'] = int(lx.eval1('query sceneservice scene.changed ? current'))
    save()
    for engine in os.environ.get('PROBE_ENGINES', 'xpu2 moonlightipr').split():
        entry = {'engine': engine}
        report['readings'].append(entry)
        with host.by_engine(engine):
            began = time.perf_counter()
            key = scene_reading.key(True)
            entry['key_seconds'], entry['key'] = round(time.perf_counter() - began, 2), key is not None
            began = time.perf_counter()
            scene = scene_reading.load(key) if os.environ.get('PROBE_WHOLE') != '0' else None
            entry['kept_whole'], entry['load_seconds'] = scene is not None, round(time.perf_counter() - began, 2)
            if scene is None:
                profile = cProfile.Profile() if os.environ.get('PROBE_PROFILE') == '1' else None
                began = time.perf_counter()
                if profile:
                    profile.enable()
                scene = host.snapshot(evaluated_geometry=True)
                if profile:
                    profile.disable()
                entry['seconds'] = round(time.perf_counter() - began, 2)
                entry['geometry'] = dict(geometry_cache.LAST)
                if profile:
                    for order in ('cumulative', 'tottime'):
                        text = io.StringIO()
                        pstats.Stats(profile, stream=text).sort_stats(order).print_stats(45)
                        (out / ('%s-%s-%s.txt' % (os.environ.get('PROBE_LABEL', 'report'), engine, order))).write_text(text.getvalue(), encoding='utf-8')
                save()
                if key is not None:
                    began = time.perf_counter()
                    frozen = scene_reading.freeze(scene)
                    entry['freeze_seconds'], entry['frozen'] = round(time.perf_counter() - began, 2), len(frozen or b'')
                    began = time.perf_counter()
                    entry['files_told'] = scene_reading.files(scene) is not None
                    entry['files_seconds'] = round(time.perf_counter() - began, 2)
                    scene_reading.keep(key, frozen, scene)
                    del frozen
            # The other engine as the preview window has it since (panel._followed_reading): what was read, kept.
            began = time.perf_counter()
            kept = dict(scene, meshes=[dict(m) for m in scene['meshes']], materials=copy.deepcopy(scene['materials']),
                        native_materials=copy.deepcopy(scene.get('native_materials', {})))
            entry['copied_seconds'] = round(time.perf_counter() - began, 2)
            entry['displaced'] = (scene.get('_evaluated_data') or {}).get('_modo_displaced')
        with host.by_engine('moonlightipr' if engine != 'moonlightipr' else 'moonray'):
            began = time.perf_counter()
            followed = host.snapshot(evaluated_geometry=True, reuse_geometry=kept)
            entry['followed_seconds'], entry['followed_meshes'] = round(time.perf_counter() - began, 2), len(followed.get('meshes') or [])
            del followed, kept
        with host.by_engine(engine):
            entry['meshes'], entry['materials'] = len(scene.get('meshes') or []), len(scene.get('materials') or {})
            entry['changed_after'] = int(lx.eval1('query sceneservice scene.changed ? current'))
            if os.environ.get('PROBE_PICKLE') == '1':
                (out / ('%s-%s.pickle' % (os.environ.get('PROBE_LABEL', 'report'), engine))).write_bytes(pickle.dumps(scene, protocol=4))
        save()
    began = time.perf_counter()
    for thread in threading.enumerate():
        if thread is not threading.current_thread() and thread.daemon and 'keep' in str(getattr(thread, '_target', '')):
            thread.join(240)
    report['kept_written_seconds'] = round(time.perf_counter() - began, 2)
except Exception:
    report['error'] = traceback.format_exc()
save()
