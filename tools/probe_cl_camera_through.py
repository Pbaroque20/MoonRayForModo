# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: a dw camera tab's "render through this camera" (moonray.camera.through) keeps it to one camera.
Two dwPerspectiveCameras: the first turned on, then the second, then the second off; after each, which cameras render
through, what the tab's checkbox reads for the selected one, and whether the scene's render camera reads (two on made
it fail). Writes test-results/cl-export/camera_through.json."""
import json
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\cl-export\camera_through.json')
result = {'steps': []}
try:
    from moonray_modo import camera_choice, entities
    scene = modo.Scene()
    made = []
    for _ in range(2):
        before = {item.id for item in scene.items('camera')}
        lx.eval('moonray.entity.add PerspectiveCamera')
        made += [item for item in scene.items('camera') if item.id not in before]
    first, second = made[:2]

    def step(label, selected, value):
        scene.select(selected)
        lx.eval('moonray.camera.through %s' % value)
        try:
            chosen = entities.render_camera(scene)
            reads = chosen['name'] if chosen else 'Modo camera'
        except Exception as exc:
            reads = 'error: %s' % exc
        result['steps'].append({'step': label, 'on': [item.name for item in camera_choice.cameras(scene) if camera_choice.rendering(item)],
                                'checkbox': lx.eval('moonray.camera.through ?'), 'render_camera': reads})

    step('first on', first, 'true')
    step('second on', second, 'true')
    step('second off', second, 'false')
except Exception:
    result['error'] = traceback.format_exc()
out.write_text(json.dumps(result, indent=1, default=str))
