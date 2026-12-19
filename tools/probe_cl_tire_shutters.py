# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test for the tyre's motion blur (the user, 2026-12-17: "give me a shutter test of these four values:
1/50...1/100...1/200...1/500"): the scene (MOONRAY_PROBE_SCENE) at MOONRAY_PROBE_FRAME (else 10), its render camera's
Motion Blur on and its Blur Length set for each shutter in seconds at the scene's frame rate, written as a render
writes it (scene_export.export) to test-results/tire-shutters/tire-1-<n>.rdla, for moonray.exe outside Modo.
MOONRAY_PROBE_LABEL: a picture the sidewall's clip (vulcan_sidewall) is pointed at, where the scene's own is on a
drive this machine has not. MOONRAY_PROBE_TAG: a name added to each file's (before-..., after-...);
MOONRAY_PROBE_NO_ROTATION=1 writes the meshes without use_rotation_motion_blur, as the kit did before.
Writes test-results/tire-shutters/shutters.json."""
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
    from moonray_modo import scene_export, rdla
    if os.environ.get('MOONRAY_PROBE_NO_ROTATION') == '1':
        rdla.turns_in_shutter = lambda node: False
    label = os.environ.get('MOONRAY_PROBE_LABEL')
    if label:
        # Modo drops a clip whose file is not there as the scene opens: the picture loaded as a new one and given to
        # each image layer named for the sidewall.
        pointed = []
        before = set(i.id for i in modo.Scene().iterItems() if i.type == 'videoStill')
        lx.eval('clip.addStill {%s}' % label)
        made = [i for i in modo.Scene().iterItems() if i.type == 'videoStill' and i.id not in before]
        for layer in modo.Scene().iterItems():
            try:
                if layer.type == 'imageMap' and 'vulcan_sidewall' in layer.name and made:
                    lx.eval('select.item {%s} set' % layer.id)
                    lx.eval('texture.setIMap {%s}' % made[0].id)
                    pointed.append(layer.name)
            except Exception as exc:
                result.setdefault('label_errors', []).append(str(exc))
        result['label_clips'] = pointed
    scene = modo.Scene()
    fps = float(scene.fps)
    frame = int(os.environ.get('MOONRAY_PROBE_FRAME') or 10)
    lx.service.Selection().SetTime(frame / fps)
    camera = scene.renderCamera
    camera.channel('motionBlur').set(1)
    camera.channel('blurOff').set(0.0)
    result.update(fps=fps, frame=frame, camera=camera.name)
    for denominator in (50, 100, 200, 500):
        length = fps / denominator
        camera.channel('blurLen').set(length)
        warnings = []
        tag = os.environ.get('MOONRAY_PROBE_TAG', '')
        target = out / ('%stire-1-%d.rdla' % (tag + '-' if tag else '', denominator))
        written = scene_export.export({'path': str(target), 'frames': False, 'outputs': False, 'format': 'rdla', 'collect': False}, warnings)
        result['1/%d' % denominator] = {'blur_length_frames': length, 'written': [str(w) for w in written], 'warnings': warnings[:5]}
except Exception:
    result['error'] = traceback.format_exc()
(out / ('shutters%s.json' % ('-' + os.environ['MOONRAY_PROBE_TAG'] if os.environ.get('MOONRAY_PROBE_TAG') else ''))).write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
