# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: each of Modo's light item types made in a new scene and its channels listed (name and type), for
MoonRay lights made Modo lights (entities.NATIVE_LIGHTS). Written to test-results/light-channels.json."""
import json
import pathlib
import traceback

import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\light-channels.json')
report = {}
try:
    scene = modo.Scene()
    for kind in ('areaLight', 'pointLight', 'spotLight', 'sunLight', 'cylinderLight', 'meshLight', 'domeLight', 'portal'):
        try:
            item = scene.addItem(kind)
            channels = {}
            for index in range(item.internalItem.ChannelCount()):
                name = item.internalItem.ChannelName(index)
                try:
                    value = item.channel(name).get()
                    value = value if isinstance(value, (int, float, str, bool)) or value is None else str(value)
                except Exception:
                    value = '?'
                channels[name] = value
            report[kind] = {'type': item.type,
                            'channels': channels}
        except Exception:
            report[kind] = {'error': traceback.format_exc()}
except Exception:
    report['error'] = traceback.format_exc()
out.write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
