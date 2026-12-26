# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line (tools/launch_cl_probe.py): what a scene's notices say as its camera and lights are edited, each reading
taking the meshes of the one before as the preview's do (host.snapshot, reuse_geometry). PROBE_SCENE: a scene rendered through a
dwVintageCamera whose f-number is past its lens's; never saved. The notices after each step go to MOONRAY_PROBE_OUT/notices.json."""
import json
import os
import pathlib
import traceback

import lx
import modo

OUT = pathlib.Path(os.environ['MOONRAY_PROBE_OUT'])
OUT.mkdir(parents=True, exist_ok=True)
result = {'errors': [], 'steps': []}
try:
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    from moonray_modo import entities, host
    scene = modo.Scene()
    camera = next(c for c in scene.items('camera') if entities.class_of(c) == 'VintageCamera')
    held = {'read': None}

    def step(name, **channels):
        for key, value in channels.items():
            lx.eval('!item.channel %s%s {%s} item:{%s}' % (entities.CHANNEL_PREFIX, key, value, camera.id))
        held['read'] = host.snapshot(reuse_geometry=held['read'])
        result['steps'].append({'step': name, 'meshes kept': not held['read']['_full_capture'], 'notices': held['read']['warnings'],
                                'said again': held['read']['_notices_again']})
    step('as saved')
    step('f/2.8', dof_aperture=2.8)
    step('f/16', dof_aperture=16)
    step('f/16, Physical exposure off', physical_exposure=0)
    step('Physical exposure on again', physical_exposure=1)
    lx.eval('!item.create pointLight {A light}')
    step('with a light')
    result['read whole'] = host.snapshot()['warnings']
except Exception:
    result['errors'].append(traceback.format_exc())
(OUT / 'notices.json').write_text(json.dumps(result, indent=1, ensure_ascii=False), encoding='utf-8')
lx.eval('!app.quit')
