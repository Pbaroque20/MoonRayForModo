# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Make kit/.../procedural_switches.py and docs/PROCEDURAL_SWITCHES.md from the effect check's results
(tools/soak/effect_check.py > test-results/soak/trace/effect.txt): each Enhance: Modo setting that takes effect only once
one other is set, with Modo's defaults.

    python tools/soak/effect_check.py > test-results/soak/trace/effect.txt
    python tools/soak/make_procedural_switches.py"""
import json
import re
import sys
import types
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'kit/MoonRayForModo/python')]
for name in ('lx', 'lxu', 'lxifc', 'modo', 'lxu.command', 'lxu.select', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
from moonray_modo import procedurals  # noqa: E402

# Where a Waveform draws flat over nothing, its settings only seem to wait on each other: not said.
SKIP = ('val.Waveforms_',)


def found():
    needs = defaultdict(dict)
    for line in (ROOT / 'test-results/soak/trace/effect.txt').read_text(encoding='utf-8').splitlines():
        m = re.match(r'(\S+) \| (\S+) \| works with (.+) set \(Modo default (\S+)\)', line)
        if not m or m.group(1).startswith(SKIP):
            continue
        kind, setting, switches, default = m.groups()
        if ' or ' in switches:
            # Other choices of one setting (Noise's Type Fractal or Turbulence): said together; anything else is left
            # unsaid (a texture whose settings wait on several others at once).
            parts = switches.split(' or ')
            names = {p.split('=', 1)[0] for p in parts}
            if len(names) != 1 or not all('=' in p for p in parts):
                continue
            switches = '%s=%s' % (names.pop(), '|'.join(p.split('=', 1)[1] for p in parts))
        try:
            needs[kind][setting] = (switches, float(default))
        except ValueError:
            needs[kind][setting] = (switches, default)     # a choice (a Noise Type)
    return needs


def defaults(kind):
    """Modo's default of each channel the kit reads of this kind, by name, as the effect check recorded them."""
    held = {}
    for line in (ROOT / 'test-results/soak/trace/effect.txt').read_text(encoding='utf-8').splitlines():
        m = re.match(r'(\S+) \| (\S+) \| .*\(Modo default (.*)\)$', line)
        if m and m.group(1) == kind:
            try:
                held[m.group(2)] = float(m.group(3))
            except ValueError:
                held[m.group(2)] = m.group(3)
    return held


def main():
    needs = found()
    lines = ['"""Procedural settings that take effect only once another is set (the render notice, layers.collect), as the',
             "wiring test's effect check found them through modo_patterns.h: each Enhance: Modo texture, each of its settings that",
             "does nothing until another is set, with Modo's defaults. Made by tools/soak/make_procedural_switches.py from the",
             'check\'s results; docs/PROCEDURAL_SWITCHES.md lists the same."""',
             '',
             '# Switches that are on or off; the rest count once they are other than Modo\'s default (Magnitude above 0, Octaves above 1).',
             "TOGGLES = ('Fractalize', 'Regions', 'Absolute', 'Stagger', 'Full3D')",
             "# kind -> {setting: (the setting it waits on, the setting's Modo default, that one's Modo default)}",
             'NEEDS = {']
    for kind in sorted(needs):
        settings = defaults(kind)
        lines.append('    %r: {' % kind)
        for setting, (switch, default) in sorted(needs[kind].items()):
            if '=' in switch:
                # A choice that lets it count (Noise's Type Fractal): held as '=' and the choice.
                switch, wanted = switch.split('=', 1)
                lines.append('        %r: (%r, %r, %r),' % (setting, switch, default, '=' + wanted))
            else:
                lines.append('        %r: (%r, %r, %r),' % (setting, switch, default, float(settings.get(switch, 0.0))))
        lines.append('    },')
    lines.append('}')
    lines.append('''

# Modo's own labels of its classic patterns' channels, where the channel's name is not them.
LABELS = {'freqs': 'Frequencies', 'freqRatio': 'Frequency Ratio', 'ampRatio': 'Amplitude Ratio', 'type': 'Type'}
KINDS = {'noise': 'Noise', 'cellular': 'Cellular', 'checker': 'Checker', 'grid': 'Grid', 'dots': 'Dots', 'wood': 'Wood',
         'weave': 'Weave', 'ripples': 'Ripples', 'val.noise.gabor': 'Gabor Noise', 'val.noise.poisson': 'Poisson Noise'}


def words(name):
    """A channel's name as Modo labels it (NoiseSeed: Noise Seed, ThreadAAmp: Thread A Amp, freqs: Frequencies)."""
    import re
    if name in LABELS:
        return LABELS[name]
    made = ' '.join(re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+', name)) or name
    return made[:1].upper() + made[1:]


def title(kind):
    """An Enhance: Modo texture's name as Modo heads its settings (val.Organic_Cellular.RJJ: Organic - Cellular)."""
    if kind in KINDS:
        return KINDS[kind]
    return kind.replace('val.', '').replace('.RJJ', '').replace('_', ' - ', 1)


def state(switch, switch_default):
    """What the setting waited on must be: Fractalize on, Magnitude other than 0, Octaves above 1, Type Fractal."""
    if isinstance(switch_default, str) and switch_default.startswith('='):
        return '%s %s' % (words(switch), ' or '.join(c.title() for c in switch_default[1:].split('|')))
    if switch in TOGGLES:
        return '%s %s' % (words(switch), 'on' if not switch_default else 'off')
    if switch_default == 0:
        return '%s other than 0' % words(switch)
    return '%s above %g' % (words(switch), switch_default)


def notice(kind, value, label=None):
    """The render notice for a layer of this kind: the settings it changed from Modo's default while what each waits on
    is still as Modo starts it, grouped; None where there are none. value(channel, default) reads the layer."""
    found = {}
    for setting, (switch, default, switch_default) in sorted(NEEDS.get(kind, {}).items()):
        try:
            if isinstance(default, str):
                if str(value(setting, default)) == default:
                    continue
            elif abs(float(value(setting, default)) - default) <= 1e-6:
                continue
            if isinstance(switch_default, str) and switch_default.startswith('='):
                if str(value(switch, '')) in switch_default[1:].split('|'):
                    continue
            elif abs(float(value(switch, switch_default)) - switch_default) > 1e-6:
                continue
        except (TypeError, ValueError):
            continue
        found.setdefault((switch, switch_default), []).append(words(setting))
    if not found:
        return None
    parts = []
    for (switch, switch_default), settings in sorted(found.items()):
        listed = settings[0] if len(settings) == 1 else ', '.join(settings[:-1]) + ' and ' + settings[-1]
        parts.append('%s %s effect only with %s' % (listed, 'takes' if len(settings) == 1 else 'take', state(switch, switch_default)))
    return '%s%s: %s.' % (title(kind), (' (%s)' % label) if label else '', '; '.join(parts))
''')
    target = ROOT / 'kit/MoonRayForModo/python/moonray_modo/procedural_switches.py'
    target.write_text('\n'.join(lines), encoding='utf-8', newline='\n')
    sys.modules.pop('moonray_modo.procedural_switches', None)
    from moonray_modo import procedural_switches as made
    page = ['# Procedural settings that need a switch', '',
            "Some settings of Modo's Enhance: Modo textures do nothing until another setting is turned on or set. Modo's form does",
            'not say so. Here is each one, as MoonRay, XPU2 and MoonLightIPR draw them; a render that changes such a setting while',
            'what it waits on is still at its default names it in its notices.', '',
            'The most common:', '',
            "- **Magnitude** (the texture's noise): its **Seed, Octaves, Scale and Detail** take effect only once Magnitude is other than 0.",
            '- **Fractalize** (Cellular and others): **Octaves, Frequency and Increment** take effect only with Fractalize on.',
            '- **Octaves**: where a texture starts with one, its **Frequency and Increment** take effect only with Octaves above 1.',
            '', '| Texture | Settings | Take effect only with |', '|---|---|---|']
    for kind, entries in sorted(made.NEEDS.items()):
        grouped = defaultdict(list)
        for setting, (switch, _, switch_default) in sorted(entries.items()):
            grouped[(switch, switch_default)].append(made.words(setting))
        for (switch, switch_default), settings in sorted(grouped.items()):
            page.append('| %s | %s | %s |' % (made.title(kind), ', '.join(settings), made.state(switch, switch_default)))
    page += ['', "Found by the Exhaustive Matrix / Combinatorial Testing (`tools/soak/effect_check.py`): each setting changed in turn through the",
             'pattern code all three engines share, and again with each other setting that could hold it back turned on or raised.']
    (ROOT / 'docs/PROCEDURAL_SWITCHES.md').write_text('\n'.join(page) + '\n', encoding='utf-8', newline='\n')
    print('%d textures, %d settings' % (len(made.NEEDS), sum(len(v) for v in made.NEEDS.values())))


if __name__ == '__main__':
    main()
