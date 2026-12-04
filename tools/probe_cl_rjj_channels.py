# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: every channel of an Enhance: Modo (RJJ) layer and what it starts at, to test-results/rjj-reference/
channels_<kind>.json. MOONRAY_RJJ_KINDS: comma-separated layer types (val.Display_Counter1.RJJ...)."""
import json
import os
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\rjj-reference')
out.mkdir(parents=True, exist_ok=True)
for kind in [k for k in os.environ.get('MOONRAY_RJJ_KINDS', '').split(',') if k]:
    found = {}
    try:
        lx.eval('scene.new')
        scene = modo.Scene()
        lx.eval('!item.create %s' % kind)
        layer = scene.selected[0]
        for ch in layer.channels():
            try:
                found[ch.name] = ch.get()
            except Exception as exc:
                found[ch.name] = 'unreadable: %s' % exc
    except Exception:
        found['error'] = traceback.format_exc()
    (out / ('channels_%s.json' % kind)).write_text(json.dumps(found, indent=1, default=str))
lx.out('RJJ channels written')
