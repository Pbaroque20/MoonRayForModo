# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test for the tyre's motion blur in MoonLightIPR (the user, 2026-12-18: "render motion blur tire in each
engine with the different shutter speeds"): the scene (MOONRAY_PROBE_SCENE) at MOONRAY_PROBE_FRAME (else 10), its render
camera's Motion Blur on and its Blur Length set for 1/50, 1/100, 1/200 and 1/500 s at the scene's frame rate, read as
MoonLightIPR reads it (host.by_engine, the shutter's ends) and packed (moonlightipr_scene.pack, 800 x 800, 64 samples,
not denoised) to test-results/tire-shutters/moonlightipr-1-<n>.mls, for the session outside Modo
(tools/render_moonlightipr_packs.py). MOONRAY_PROBE_LABEL: the sidewall's picture, as for tools/probe_cl_tire_shutters.py.
Writes test-results/tire-shutters/moonlightipr-shutters.json."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\tire-shutters')
out.mkdir(parents=True, exist_ok=True)
result = {}
try:
    lx.eval('scene.open {%s} normal' % os.environ['MOONRAY_PROBE_SCENE'])
    label = os.environ.get('MOONRAY_PROBE_LABEL')
    if label:
        before = set(i.id for i in modo.Scene().iterItems() if i.type == 'videoStill')
        lx.eval('clip.addStill {%s}' % label)
        made = [i for i in modo.Scene().iterItems() if i.type == 'videoStill' and i.id not in before]
        for layer in modo.Scene().iterItems():
            if layer.type == 'imageMap' and 'vulcan_sidewall' in layer.name and made:
                lx.eval('select.item {%s} set' % layer.id)
                lx.eval('texture.setIMap {%s}' % made[0].id)
                result.setdefault('label_clips', []).append(layer.name)
    from moonray_modo import animation, host, moonlightipr_scene
    scene = modo.Scene()
    fps = float(scene.fps)
    frame = int(os.environ.get('MOONRAY_PROBE_FRAME') or 10)
    camera = scene.renderCamera
    camera.channel('motionBlur').set(1)
    camera.channel('blurOff').set(0.0)
    result.update(fps=fps, frame=frame, camera=camera.name)
    for denominator in (50, 100, 200, 500):
        camera.channel('blurLen').set(fps / denominator)
        with host.by_engine('moonlightipr'):
            snapshot = animation.capture_frame(frame / fps, False, True, fps)
        payload, _, warnings = moonlightipr_scene.pack(snapshot, 800, 800, 0.0, set(), 64, denoise=False)
        target = out / ('moonlightipr-1-%d.mls' % denominator)
        target.write_bytes(payload)
        result['1/%d' % denominator] = {'blur_length_frames': fps / denominator, 'bytes': len(payload), 'warnings': warnings[:5]}
except Exception:
    result['error'] = traceback.format_exc()
(out / 'moonlightipr-shutters.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
