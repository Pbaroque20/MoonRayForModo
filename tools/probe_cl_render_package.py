# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test of Package for Render (render_package) on a scene read by the kit: MOONRAY_PROBE_SCENE at
MOONRAY_PROBE_FRAME (else 10), its render camera's motion blur on at MOONRAY_PROBE_BLUR frames (else 0.5), read with
its shutter as a render reads it, written as RDLA + RDLB with the geometry's lists as binary (the window's default),
checked, and packed into MOONRAY_PROBE_PACKAGE without the runtime. MOONRAY_PROBE_LABEL: a picture given to the image
layers named vulcan_sidewall (the tyre's label, its own file on a drive this machine has not). Writes
<package>.probe.json: the flight check and what was packed."""
import json
import os
import pathlib
import traceback
import lx
import modo

result = {}
package = pathlib.Path(os.environ['MOONRAY_PROBE_PACKAGE'])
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
    from moonray_modo import animation, native, rdla, rdlb, render_package
    from moonray_modo.scene_setup import configure, values as scene_values
    scene = modo.Scene()
    fps = float(scene.fps)
    frame = int(os.environ.get('MOONRAY_PROBE_FRAME') or 10)
    camera = scene.renderCamera
    camera.channel('motionBlur').set(1)
    camera.channel('blurLen').set(float(os.environ.get('MOONRAY_PROBE_BLUR') or 0.5))
    camera.channel('blurOff').set(0.0)
    held = scene_values()
    snapshot = animation.capture_frame(frame / fps, held['surface'] == 2, None, fps)
    configure(snapshot, held)
    arguments = (snapshot, snapshot['width'], snapshot['height'], held['samples'], held['environment'], 'output/beauty.exr')
    with rdlb.collecting(fingerprints=False) as sink:
        text = rdla.scene_text(*arguments)
    payload = sink.payload() if sink.objects else None
    result['binary_bytes'] = len(payload or b'')
    staged = render_package.Staged('split')
    staged.add('scene', text, payload, None, native.rotation_keys_value(snapshot), snapshot.get('warnings', []))
    checked = render_package.check(staged)
    runtime = native.find_runtime(native.default_runtime())
    result['report'] = render_package.report(staged, checked, runtime, False)
    written = render_package.pack(staged, checked, package, runtime, False, 'scalar', render_package.switches_now(runtime), 'probe')
    staged.discard()
    result['packed'] = sorted(p.relative_to(written).as_posix() for p in written.rglob('*') if p.is_file())
except Exception:
    result['error'] = traceback.format_exc()
package.with_suffix('.probe.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
