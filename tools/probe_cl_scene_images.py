# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: a scene's image clips, each file and whether it is there, and the images MoonRay's scene (rdla.scene_text
of host.snapshot) names, to see which pictures a render uses and which it lost. PROBE_SCENE. Writes
test-results/scene-images/<scene>.json."""
import json
import os
import pathlib
import re
import traceback

import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\scene-images')
out.mkdir(parents=True, exist_ok=True)
scene_path = os.environ.get('PROBE_SCENE', '')
result = {'scene': scene_path}
try:
    lx.eval('scene.open {%s} normal' % scene_path)
    clips = []
    for clip in modo.Scene().items('videoStill', superType=False):
        name = str(clip.channel('filename').get() or '') if clip.channel('filename') else ''
        clips.append({'clip': clip.name, 'file': name, 'there': bool(name) and os.path.isfile(name)})
    result['clips'] = clips
    # Every item that names a file, whatever its type (a still, a sequence, a movie, a layered image).
    named = []
    for item in modo.Scene().items():
        for channel_name in ('filename', 'pattern', 'file'):
            try:
                channel = item.channel(channel_name)
            except Exception:
                channel = None
            if channel is None:
                continue
            value = str(channel.get() or '')
            if value:
                named.append({'type': item.type, 'name': item.name, 'channel': channel_name, 'file': value,
                              'there': os.path.isfile(value)})
    result['files_named'] = named
    from moonray_modo import host, rdla
    snap = host.snapshot()
    text = rdla.scene_text(snap, snap.get('width', 320), snap.get('height', 240), 2)
    result['rdla_images'] = sorted(set(re.findall(r'"([^"]+\.(?:tx|png|jpe?g|tiff?|exr|tga|hdr|psd|bmp))"', text, re.I)))
    result['materials'] = {tag: {k: (str(v)[:160]) for k, v in m.items() if any(w in k.lower() for w in ('color', 'image', 'texture', 'albedo', 'map'))}
                           for tag, m in list(snap.get('materials', {}).items())[:20]}
    result['warnings'] = [w for w in snap.get('warnings', []) if any(x in w.lower() for x in ('image', 'texture', 'file', 'missing', 'found'))][:20]
except Exception:
    result['error'] = traceback.format_exc()
(out / (pathlib.Path(scene_path).stem or 'scene')).with_suffix('.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
