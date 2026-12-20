# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Diagnostic: which of the given commands Modo knows, and what importing an lxserv file raises. MOONRAY_PROBE_OUT gets
command-check.json. MOONRAY_PROBE_COMMANDS: commands, comma separated; MOONRAY_PROBE_LXSERV: an lxserv file to import."""
import importlib.util
import json
import os
import pathlib
import traceback
import lx

out = pathlib.Path(os.environ['MOONRAY_PROBE_OUT'])
out.mkdir(parents=True, exist_ok=True)
result = {}
for name in (os.environ.get('MOONRAY_PROBE_COMMANDS') or '').split(','):
    if not name:
        continue
    try:
        result[name] = str(lx.eval('%s ?' % name))
    except Exception as e:
        result[name] = 'error: %s' % e
path = os.environ.get('MOONRAY_PROBE_LXSERV')
if path:
    try:
        spec = importlib.util.spec_from_file_location('probe_lxserv', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        result['import'] = 'ok'
    except Exception:
        result['import'] = traceback.format_exc()
(out / 'command-check.json').write_text(json.dumps(result, indent=1), encoding='utf-8')
