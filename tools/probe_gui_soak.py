# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Runs a soak suite (tools/soak/suite_<name>.py) in the test Modo: tools/launch_gui_probe.py takes probes only from
tools/ itself (probe.resolve().parent == tools), so this stands in for whichever suite MOONRAY_SOAK_SUITE names.

    $env:MOONRAY_SOAK_SUITE = 'materials'; python tools/launch_gui_probe.py probe_gui_soak.py --timeout 1800

The suite runs in this script's own globals, as if it were the probe itself: the Qt timers a suite keeps in its globals
stay alive as every probe's do."""
import os
import pathlib

_suite = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\tools\soak') / ('suite_%s.py' % os.environ.get('MOONRAY_SOAK_SUITE', 'materials'))
exec(compile(_suite.read_text(encoding='utf-8'), str(_suite), 'exec'), globals())
