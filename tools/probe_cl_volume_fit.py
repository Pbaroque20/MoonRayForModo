# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: Fit to Camera (moonray.volume.fitCamera) on a scene's rain, fog or ice curtains (PROBE_SCENE): each
curtain selected and fitted, its size and place before and after, fitted twice (the second changes nothing; Modo runs
no undo from a script, so the command's one undo is its flags'), and the scene written as
the preview hands it to MoonRay and XPU2 (PROBE_OUT/fitted.rdla and .rdlb) at PROBE_SIZE (960x540), for rendering
the fitted curtain outside Modo. Results in PROBE_OUT/fit.json."""
import json
import os
import pathlib
import traceback
import lx

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\volume-fit'))
out.mkdir(parents=True, exist_ok=True)
width, height = (int(v) for v in os.environ.get('PROBE_SIZE', '960x540').split('x'))
result = {'scene': os.environ.get('PROBE_SCENE'), 'curtains': []}
try:
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    import modo
    from moonray_modo import entities, host
    scene = modo.Scene()
    prefix = entities.CHANNEL_PREFIX
    view = host.rendered_view(scene)
    result['camera'] = view[0] if view else None
    result['aspect'] = view[1] if view else None

    def state(item):
        return {'size': [float(item.channel(prefix + 'modo_size.' + a).get()) for a in 'XYZ'],
                'place': [round(float(v), 6) for v in host.world_matrix(item)[12:15]]}
    for item in [i for i in scene.items() if entities.class_of(i) in entities.CURTAINS]:
        entry = {'name': item.name, 'class': entities.class_of(item), 'before': state(item)}
        scene.select(item)
        lx.eval('moonray.volume.fitCamera')
        entry['after'] = state(item)
        # Fitting again changes nothing: the curtain already fills the frame.
        lx.eval('moonray.volume.fitCamera')
        entry['again'] = state(item)
        result['curtains'].append(entry)
    from moonray_modo import native, rdla, rdlb
    native.booleans = lambda: True
    native.round_edges = lambda: True
    snap = host.snapshot()
    with rdlb.collecting() as sink:
        text = rdla.scene_text(snap, width, height, 4, 0.0, (out / 'main.exr').as_posix())
    (out / 'fitted.rdla').write_text(text, encoding='utf-8')
    if sink.objects:
        (out / 'fitted.rdlb').write_bytes(sink.payload())
except Exception:
    result['error'] = traceback.format_exc()
(out / 'fit.json').write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
