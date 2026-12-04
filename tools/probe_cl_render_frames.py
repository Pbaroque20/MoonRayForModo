# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line: Modo's own render of a regression suite's frames, as the reference the judge holds the engines to in
cells marked 'modo' (Grid.modo_render saved the scene and the frames). Rendered here, with no window: in the GUI Modo's
own render hung.

    $env:MOONRAY_REFERENCE = 'test-results/soak/processing'; python tools/launch_cl_probe.py probe_cl_render_frames.py

Writes <folder>/frame_<n>__modo.exr for each frame, and <folder>/modo_reference_report.json."""
import json
import os
import pathlib
import traceback

import lx

folder = pathlib.Path(os.environ.get('MOONRAY_REFERENCE', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\soak\processing'))
if not folder.is_absolute():
    folder = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo') / folder
report = {'frames': {}, 'errors': []}
try:
    held = json.loads((folder / 'modo_reference.json').read_text(encoding='utf-8'))
    lx.eval('!scene.open {%s} normal' % held['scene'])
    import modo
    render = modo.Scene().renderItem
    for f in held['frames']:
        stem = folder / ('frame_%d__modo_raw' % f)
        try:
            for old in folder.glob(stem.name + '*.exr'):
                old.unlink()
            render.channel('first').set(f)
            render.channel('last').set(f)
            lx.eval('!render.animation {%s} openexr' % stem)
            made = sorted(folder.glob(stem.name + '*Final Color*.exr')) or sorted(folder.glob(stem.name + '*.exr'))
            if not made:
                raise RuntimeError('Modo wrote no picture for frame %d' % f)
            target = folder / ('frame_%d__modo.exr' % f)
            if target.exists():
                target.unlink()
            made[0].rename(target)
            for extra in folder.glob(stem.name + '*.exr'):
                extra.unlink()
            report['frames'][str(f)] = str(target)
        except Exception:
            report['errors'].append('frame %d: %s' % (f, traceback.format_exc(limit=3)))
except Exception:
    report['errors'].append(traceback.format_exc())
(folder / 'modo_reference_report.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
lx.out('Modo reference: %d frames, %d errors' % (len(report['frames']), len(report['errors'])))
