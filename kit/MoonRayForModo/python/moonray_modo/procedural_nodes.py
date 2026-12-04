# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's procedural textures as MoonShine graph nodes: one node kind for each procedural the plugin draws (every
Enhance: Modo texture, Modo's own patterns, the Waveforms, Process and RegionalHSV), its settings by Modo's channel
names with Modo's defaults (procedural_defaults), its Type a choice, its Fore and Back colours and alphas, and where it
lies (centre, size, rotation, as a Texture Locator places it).

A graph's node of one of these kinds is read by the same reader as a Shader Tree layer of that kind (procedurals.enhance,
solid, waveform_process, modo_process, regional) and becomes the Modo Procedural node it makes (expand, at
nodes.effective): MoonRay's ModoProceduralMap, XPU2 and MoonLightIPR draw it as they draw the Shader Tree's."""
import math
import types

PREFIX = 'modo_procedural_'
PROCESSES = ('process', 'val.Process_RegionalHSV.RJJ')
# Choices Modo offers that the plugin's tables name (procedurals.CHOICES, TYPES).
LABELS = {'freqs': 'Frequencies', 'freqRatio': 'Frequency Ratio', 'ampRatio': 'Amplitude Ratio'}


def _sources():
    from . import procedurals, procedural_defaults
    found = {}
    for kind in procedural_defaults.DEFAULTS:
        if kind in procedurals.ENHANCE or kind in procedurals.PATTERNS or kind in PROCESSES:
            found[node_kind(kind)] = kind
    return found


_KINDS = {}


def node_kind(source):
    """The graph node kind for a procedural kind: modo_procedural_Organic_Cellular, modo_procedural_noise."""
    return PREFIX + source.replace('val.', '').replace('.RJJ', '').replace('.', '_')


def kinds():
    if not _KINDS:
        _KINDS.update(_sources())
    return dict(_KINDS)


def is_kind(kind):
    return isinstance(kind, str) and kind.startswith(PREFIX) and kind in kinds()


def source_of(kind):
    return kinds()[kind]


def family(kind):
    """Its family as Modo groups them (Organic, Tiles...; Modo's own patterns as Patterns)."""
    source = source_of(kind)
    if source.startswith('val.') and source.endswith('.RJJ') and '_' in source:
        return source[4:-4].split('_', 1)[0]
    return 'Patterns' if source not in PROCESSES else 'Processing'


def label(kind):
    source = source_of(kind)
    if source.startswith('val.') and source.endswith('.RJJ') and '_' in source:
        fam, name = source[4:-4].split('_', 1)
        return '%s - %s' % (fam, name)
    return {'val.noise.gabor': 'Gabor Noise', 'val.noise.poisson': 'Poisson Noise', 'process': 'Process'}.get(source, source.title())


def _choices(source, channel):
    from . import procedurals
    options = procedurals.CHOICES.get((source, channel), procedurals.CHOICES.get(channel, ())) or (
        procedurals.TYPES.get(source, ()) if channel == 'type' else ())
    return tuple(options)


def _enhance_like(source):
    from . import procedurals
    return source in procedurals.ENHANCE


import re

# The names Modo's forms give the channels the kit's names do not spell out (a texture layer's colours and alphas, its
# Texture Locator's placement, the plugin's own Output).
SETTING_LABELS = dict(LABELS, **{
    'ForeGroundColor': 'Foreground Color', 'BackGroundColor': 'Background Color',
    'ForeAlpha': 'Foreground Alpha', 'BackAlpha': 'Background Alpha',
    'color1': 'Color 1', 'color2': 'Color 2', 'alpha1': 'Alpha 1', 'alpha2': 'Alpha 2',
    'center': 'Position', 'size': 'Size', 'rotation': 'Rotation', 'output': 'Output', 'input': 'Input', 'type': 'Type',
    'freqs': 'Frequencies', 'bias': 'Bias', 'gain': 'Gain', 'transWidth': 'Transition Width'})


# Settings edited as Modo keeps them (Modo's storage of each channel, tools/probe_cl_procedural_channel_types.py,
# test-results/procedural-channel-types.json, 2026-12-02): its switches as boxes, its whole numbers in steps of one. The
# user: "seed shouldnt be in float".
SWITCHES = frozenset(('Absolute', 'Fold', 'Fractalize', 'Full3D', 'Heterogeneous', 'Invert', 'Regions', 'Repeat', 'Reverse',
                      'Triangle'))
WHOLE = frozenset(('Blocks', 'Branches', 'Characters', 'DecimalPoint', 'LEDs', 'LeadingZeros', 'Levels', 'NDrops', 'Pattern',
                   'Points', 'Rays', 'Ribs', 'Rivets', 'Sides', 'Stamps', 'Thread', 'ThreadA', 'ThreadB', 'Waves', 'freqs',
                   'level', 'offset', 'sources',
                   # Modo keeps these as floats, but uses only their whole part: its seeds, octaves, counts and repeats.
                   'Count', 'Steps', 'XRepeats', 'YRepeats'))


def _whole_name(name):
    """A seed or an octave count by its name (Seed, NoiseSeed, RegionSeed, WindNoiseSeed, Octaves, WaveOctaves...)."""
    return name.endswith('Seed') or name.endswith('Octaves')


def setting_label(name):
    """A setting as Modo's form names it: its own name, or the channel's words spaced and capitalised (freqRatio:
    Frequency Ratio, lowColor: Low Color, Full3D: Full 3D)."""
    if name in SETTING_LABELS:
        return SETTING_LABELS[name]
    words = re.sub(r'(?<=[a-z])(?=[A-Z0-9])|(?<=[0-9])(?=[A-Za-z])|_', ' ', name).split()
    return ' '.join(w[:1].upper() + w[1:] for w in words) or name


def specs(kind):
    """Its settings as the graph editor shows them: {name: spec}, nodes.specs' form, each with the label Modo's form
    gives it."""
    out = _specs(kind)
    for name, spec in out.items():
        spec['label'] = setting_label(name)
    return out


def _specs(kind):
    from . import procedural_defaults
    source = source_of(kind)
    out = {}

    def add(name, kind_, default, enum=None, flags='', comment=''):
        spec = {'name': name, 'type': kind_, 'default_value': default, 'flags': flags, 'group': 'Settings'}
        if enum:
            spec['enum'] = {str(v): i for i, v in enumerate(enum)}
        if comment:
            spec['comment'] = comment
        out[name] = spec
    for channel, default in procedural_defaults.DEFAULTS[source].items():
        if channel.startswith('@'):
            continue
        options = _choices(source, channel)
        if isinstance(default, str):
            if options:
                add(channel, 'Int', options.index(default) if default in options else 0, options)
            continue
        if options:
            # A choice Modo keeps as its place in the list (Counter's Base Type, Paving's Shape, Tacos' Layout...): a
            # menu, as Modo's form shows it. It was a number field, where 0.5 was read as the first choice still.
            add(channel, 'Int', max(0, min(len(options) - 1, int(default))), options)
            continue
        if channel in SWITCHES:
            add(channel, 'Bool', bool(default))
        elif channel in WHOLE or _whole_name(channel):
            add(channel, 'Int', int(round(float(default))), comment=LABELS.get(channel, ''))
        else:
            add(channel, 'Float', float(default), comment=LABELS.get(channel, ''))
    # A Waveform or Process reshapes what is wired into it: it has no colours, alphas or place of its own (the wiring
    # test, 2026-12-02: all of them changed nothing in any engine), and its form does not list them.
    reshapes = source.startswith('val.Waveforms_') or source in PROCESSES
    enhance = _enhance_like(source)
    if not reshapes:
        # Each colour beside its alpha, as Modo's form pairs them.
        if enhance:
            add('ForeGroundColor', 'Rgb', [1.0, 1.0, 1.0], comment='The pattern where it is high.')
            add('ForeAlpha', 'Float', 1.0)
            add('BackGroundColor', 'Rgb', [0.0, 0.0, 0.0], comment='The pattern where it is low.')
            add('BackAlpha', 'Float', 1.0)
        else:
            add('color1', 'Rgb', [0.0, 0.0, 0.0], comment='The pattern where it is low.')
            add('alpha1', 'Float', 1.0)
            add('color2', 'Rgb', [1.0, 1.0, 1.0], comment='The pattern where it is high.')
            add('alpha2', 'Float', 1.0)
    add('output', 'Int', 0, ('Colour', 'Alpha'))
    if not reshapes:
        for name, value in (('center', [0.0, 0.0, 0.0]), ('size', [1.0, 1.0, 1.0]), ('rotation', [0.0, 0.0, 0.0])):
            out[name] = {'name': name, 'type': 'Vec3f', 'default_value': value, 'flags': '', 'group': 'Placement',
                         'comment': {'center': 'Where its locator is, in the world.', 'size': "Its locator's size.",
                                     'rotation': "Its locator's rotation, in degrees about X, then Y, then Z."}[name]}
    if source.startswith('val.Waveforms_') or source in PROCESSES:
        out['input'] = {'name': 'input', 'type': 'Rgb', 'default_value': [0.0, 0.0, 0.0], 'flags': 'FLAGS_BINDABLE',
                        'group': 'Settings', 'comment': 'The value beneath, which it reshapes.'}
    return out


def locator(values):
    """The Texture Locator's world matrix (column-major, as Modo gives one) from centre, size and rotation."""
    c = [float(v) for v in values.get('center', [0, 0, 0])]
    s = [float(v) or 1.0 for v in values.get('size', [1, 1, 1])]
    r = [math.radians(float(v)) for v in values.get('rotation', [0, 0, 0])]
    cx, sx, cy, sy, cz, sz = math.cos(r[0]), math.sin(r[0]), math.cos(r[1]), math.sin(r[1]), math.cos(r[2]), math.sin(r[2])
    rx = [[1, 0, 0], [0, cx, sx], [0, -sx, cx]]
    ry = [[cy, 0, -sy], [0, 1, 0], [sy, 0, cy]]
    rz = [[cz, sz, 0], [-sz, cz, 0], [0, 0, 1]]
    mul = lambda a, b: [[sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]  # noqa: E731
    rot = mul(mul(rx, ry), rz)
    rows = [[rot[i][j] * s[i] for j in range(3)] for i in range(3)]
    return rows[0] + [0.0] + rows[1] + [0.0] + rows[2] + [0.0] + c + [1.0]


def expand(node):
    """The node as the Modo Procedural node its reader makes of it (procedurals' readers, from a stand-in layer that
    answers each channel with the node's own value): what every engine draws."""
    from . import procedurals
    kind = node['type']
    source = source_of(kind)
    values = dict(node.get('parameters') or {})
    spec = specs(kind)

    def value_of(key, default):
        held = values.get(key, spec.get(key, {}).get('default_value', default))
        options = _choices(source, key)
        if options and isinstance(held, (int, float)) and not isinstance(held, bool) and 0 <= int(held) < len(options):
            return options[int(held)]
        return held
    layer = types.SimpleNamespace(type=source, name=kind)
    channel = lambda _layer, key, default=None: value_of(key, default)  # noqa: E731
    color = lambda _layer, key, default=(0, 0, 0): [float(v) for v in value_of(key, default)]  # noqa: E731
    matrix = locator(values)
    if source.startswith('val.Waveforms_'):
        data = procedurals.waveform_process(layer, channel)
    elif source == 'process':
        data = procedurals.modo_process(layer, channel)[0]
    elif source == 'val.Process_RegionalHSV.RJJ':
        data = procedurals.regional(layer, channel, color)
    elif source in procedurals.ENHANCE:
        data = procedurals.enhance(layer, channel, color, True, matrix)
    else:
        data = procedurals.solid(layer, channel, color, True, matrix, 2)
    params = {'pattern': int(data['pattern']), 'type': int(data.get('type', 0)), 'settings': [float(v) for v in data['settings']],
              'color1': list(data.get('color1', [0, 0, 0])), 'color2': list(data.get('color2', [1, 1, 1])),
              'alpha1': float(data.get('alpha1', 1)), 'alpha2': float(data.get('alpha2', 1)),
              'rows': [float(v) for row in data.get('rows', procedurals.IDENTITY_ROWS) for v in row],
              'output': int(values.get('output', 0)), 'process': bool(data.get('process'))}
    inputs = {k: v for k, v in (node.get('inputs') or {}).items() if k == 'input'}
    return {'type': 'modo_procedural', 'parameters': params, 'inputs': inputs}
