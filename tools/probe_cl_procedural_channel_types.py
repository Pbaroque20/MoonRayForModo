# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line probe: the storage type Modo gives each channel of each procedural texture the kit draws (integer,
float, boolean, percent, angle, distance...), so the MoonShine graph's procedural nodes edit each setting as Modo's form
does (a Seed in whole numbers, a switch as a box). Writes test-results/procedural-channel-types.json:
{kind: {channel: storage type}}, for tools/soak/make_procedural_defaults.py to make the kit's table from.

    python tools/launch_cl_probe.py probe_cl_procedural_channel_types.py --timeout 900"""
import json
import pathlib
import traceback
import lx
import modo

out = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\procedural-channel-types.json')
report = {'types': {}, 'errors': {}}
try:
    from moonray_modo import procedurals
    kinds = list(dict.fromkeys(list(procedurals.PATTERNS) + list(procedurals.ENHANCE) + ['process']))
    kinds = [k for k in kinds if isinstance(k, str)]
    lx.eval('scene.new')
    scene = modo.Scene()
    for kind in kinds:
        try:
            lx.eval('!item.create %s' % kind)
            item = scene.selected[0]
            found = {}
            obj = item.internalItem
            for index in range(obj.ChannelCount()):
                name = obj.ChannelName(index)
                try:
                    found[name] = obj.ChannelStorageType(index)
                except Exception:
                    found[name] = None
                try:
                    found[name] = {'storage': found[name], 'type': obj.ChannelType(index)}
                except Exception:
                    found[name] = {'storage': found[name]}
            report['types'][kind] = found
        except Exception:
            report['errors'][kind] = traceback.format_exc(limit=3)
except Exception:
    report['error'] = traceback.format_exc()
out.write_text(json.dumps(report, indent=1, default=str))
lx.out('Procedural channel types: ' + str(out))
