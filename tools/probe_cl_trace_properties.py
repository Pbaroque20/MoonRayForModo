# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test: the wiring test (tools/soak/trace_properties.py) inside Modo, where the kit's scene code runs
as it does for a render. MOONRAY_TRACE_GROUPS: comma-separated groups (all unless named). Writes
test-results/soak/trace/<group>.json and trace/summary.txt.

    python tools/launch_cl_probe.py probe_cl_trace_properties.py --timeout 1800"""
import os
import pathlib
import sys
import traceback

import lx

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
sys.path.insert(0, str(root / 'tools' / 'soak'))
out = root / 'test-results' / 'soak' / 'trace'
out.mkdir(parents=True, exist_ok=True)
try:
    import trace_properties
    groups = os.environ.get('MOONRAY_TRACE_GROUPS') or ','.join(trace_properties.GROUPS)
    import io
    import contextlib
    held = io.StringIO()
    with contextlib.redirect_stdout(held):
        trace_properties.main(['--groups', groups, '--out', str(out)])
    (out / 'summary.txt').write_text(held.getvalue(), encoding='utf-8')
except Exception:
    (out / 'summary.txt').write_text(traceback.format_exc(), encoding='utf-8')
lx.out('trace written')
