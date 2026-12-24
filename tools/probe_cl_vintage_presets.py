# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command-line test of the vintage Preset popups (moonray.lens.preset, moonray.glass.preset and moonray.film.preset, kit
vintage_presets.py). Arguments (lx.args): 'setup' makes a new scene with a dwVintageCamera and two dwVintageFilters, reads
the popups of the new items, chooses every preset through its command as a user would and reads each back, then selects
the camera, its first preset chosen; 'check <label>' writes what the selected camera holds. The preset itself, Undo and Redo
are run between the steps as commands of their own (a script may not run app.undo):

tools/launch_cl_steps.py probe_cl_vintage_presets.py "moonray.lens.preset 11" "@{...probe_cl_vintage_presets.py} check twin"
    app.undo "@{...} check undone" app.redo "@{...} check redone"
"""
import json
import pathlib
import traceback
import lx
import modo

root = pathlib.Path(r'C:\Users\Raphael Tobar\MoonRayForModo')
out = root / 'test-results' / 'vintage-presets'
out.mkdir(parents=True, exist_ok=True)
step = list(lx.args() or [])
label = step[1] if len(step) > 1 else 'setup'
report = {'step': step}
try:
    from moonray_modo import entities, vintage_presets

    def items(cls):
        return [i for i in modo.Scene().items() if entities.class_of(i) == cls]

    def popup(kind):
        return lx.eval(vintage_presets.COMMANDS[kind] + ' ?')
    if not step or step[0] == 'setup':
        lx.eval('scene.new')
        for cls in ('VintageCamera', 'VintageFilter', 'VintageFilter'):
            lx.eval('moonray.entity.add ' + cls)
        report['added'] = [i.name for cls in ('VintageCamera', 'VintageFilter') for i in items(cls)]
        report['new'], report['chosen'], report['wrong'] = {}, {}, []
        for kind, cls in vintage_presets.CLASSES.items():
            both = items(cls)
            for number, item in enumerate(both):
                item.select(replace=number == 0)
            report['new'][kind] = popup(kind)
            for index, name in enumerate(vintage_presets.names(kind), 1):
                lx.eval('%s %d' % (vintage_presets.COMMANDS[kind], index))
                shown = popup(kind)
                report['chosen'].setdefault(kind, []).append(shown)
                if set(shown if isinstance(shown, (list, tuple)) else [shown]) != {index}:
                    report['wrong'].append([kind, name, shown])
                for item in both:  # every one selected, each channel as the preset has it
                    for channel, value in vintage_presets.channels(kind, name):
                        if abs(float(item.channel(channel).get()) - float(value)) > 1e-4:
                            report['wrong'].append([kind, name, item.name, channel, item.channel(channel).get(), value])
            for index, name in enumerate(vintage_presets.names(kind), 1):  # by its name, as Modo's popup chooses it
                lx.eval('%s %s' % (vintage_presets.COMMANDS[kind], vintage_presets.internal(name)))
                if set(item.channel(channel).get() == value or abs(float(item.channel(channel).get()) - float(value)) < 1e-4
                       for item in both for channel, value in vintage_presets.channels(kind, name)) != {True}:
                    report['wrong'].append([kind, 'by name', name, popup(kind)])
            lx.eval('%s 0' % vintage_presets.COMMANDS[kind])  # Custom: nothing changes
            report.setdefault('after custom', {})[kind] = popup(kind)
        items('VintageCamera')[0].select(replace=True)
        lx.eval('moonray.lens.preset 1')
    item = [i for i in modo.Scene().selected if entities.class_of(i) == 'VintageCamera'][0]
    report.update(popup=popup('lens'), values={k: item.channel(entities.CHANNEL_PREFIX + k).get() for k in (
        'lens_model', 'dof_aperture', 'film_width_aperture', 'dof_focus_distance', 'vignette_compensation', 'lens_haze')})
except Exception:
    report['error'] = traceback.format_exc()
(out / ('probe-%s.json' % label)).write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
