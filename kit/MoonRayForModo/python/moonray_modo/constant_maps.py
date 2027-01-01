# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The maps of a Shader Tree material that come to one colour everywhere, worked out as the scene is written.

Every channel of every material row is written as a map that lays it over the rows below (graph.bindings), most of them one colour over
another: the AC Cobra's scene had 2,283 of them, 2,122 with nothing in them that changes over a surface, its materials' presence among them.
MoonRay ran each at every hit, 94 % of the car's render. Here such a map gives way to its colour, by the arithmetic MoonRay's own maps do
(native-port/maps/ModoTexture, MoonRay's RampMap and ColorCorrectGammaMap); what reads it is written with that.

A flat normal map stays one: MoonRay bends a normal that comes of a map where what it mirrors would lie below the surface, and not a surface's
own, so that a windscreen without its flat map came out 0.3 % darker. What it reads is worked out all the same. Maps of a MoonShine graph
are the user's own and stay as they are. MOONRAY_MODO_CONSTANT_MAPS=0: every map written, as before."""
import math
import os
import re

# The maps of the Shader Tree's making, by how their names begin (graph.bindings, moonshine.emit, working_space.surface).
OWN = ('/modo/graph/', '/modo/roughness/', '/modo/refraction/', '/modo/strength/', '/modo/transmission/', '/modo/fresnel/', '/modo/anisotropy/',
       '/modo/normal/', '/modo/material/', '/modo/absorption/working/', '/modo/absorption/map/')
_OPENS = re.compile(r'^(\w+)\("([^"\\]*)"\) \{$')
_WHOLE = re.compile(r'^(\w+)\("([^"\\]*)"\) \{ (.*) \}$')
_ENTRY = re.compile(r'^  \["(\w+)"\] = (.*),$')
_ENTRIES = re.compile(r'\["(\w+)"\] = ((?:[^,()]|\((?:[^()]|\([^()]*\))*\))*)(?:, |$)')
_BOUND = re.compile(r'bind\((\w+)\("([^"\\]*)"\)(?:, ?([^()]*(?:\([^()]*\))?))?\)')
_NAMED = re.compile(r'\w+\("([^"\\]*)"\)')
_NUMBER = re.compile(r'^[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?$')
_COLOUR = re.compile(r'^(Rgb|Vec3)\(([^()]*)\)$')
_FLAT = (0.0, 0.0, 1.0)
_LAID = tuple('ModoTextureMap("' + own for own in OWN)


def on():
    return os.environ.get('MOONRAY_MODO_CONSTANT_MAPS') != '0'


def _colour(text):
    """A plain value as a colour; None for one that is not."""
    text = text.strip()
    if _NUMBER.match(text):
        return (float(text),) * 3
    found = _COLOUR.match(text)
    if not found:
        return None
    values = [float(v) for v in found.group(2).split(',')]
    return tuple(values * 3 if len(values) == 1 else values) if len(values) in (1, 3) else None


def _mean(colour):
    # (The very number where all three are the same: their mean may be a hair off it. Added up one by one, as the adapter does: sum() has been more exact since
    # Python 3.12, and Modo's is 3.9.)
    return colour[0] if colour[0] == colour[1] == colour[2] else (colour[0] + colour[1] + colour[2]) / 3.0


def _worked_out(kind, held):
    """What a map with these attributes comes to everywhere: a colour, None where it varies or is not one known here."""
    from .shader_tree_transfer import NotConstant, _blend, ramp_at
    plain = {key: _colour(value) for key, value in held.items() if key not in ('positions', 'colors', 'interpolations')}
    if any(value is None for value in plain.values()):
        return None
    if kind == 'ModoTextureMap':
        mode = plain.get('mode', (0.0,))[0]
        if mode == 0 and not set(held) - {'mode', 'background', 'foreground', 'blend', 'opacity', 'mask'}:
            below, over = plain.get('background', (0.0,) * 3), plain.get('foreground', (1.0,) * 3)
            alpha = max(0.0, min(1.0, _mean(plain.get('opacity', (1.0,) * 3)) * _mean(plain.get('mask', (1.0,) * 3))))
            try:
                mixed = _blend(int(plain.get('blend', (0.0,))[0]), below, over)
            except NotConstant:
                return None
            return tuple(mixed) if alpha == 1.0 else tuple(a * (1 - alpha) + b * alpha for a, b in zip(below, mixed))
        if mode == 10 and not set(held) - {'mode', 'background', 'foreground', 'normal', 'coordinates'}:
            # The working space's matrix, a row in each.
            rows, over = [plain.get(key) for key in ('background', 'normal', 'coordinates')], plain.get('foreground')
            return tuple(row[0] * over[0] + row[1] * over[1] + row[2] * over[2] for row in rows) if over and all(rows) else None
        if mode == 11 and set(held) == {'mode', 'foreground', 'background'}:
            # How much a filled solid stops, by the colour that comes through it and how dense it is; and by a distance.
            dense = max(0.0, plain['background'][0])
            return tuple(-math.log(max(1e-6, min(1.0, v))) * dense for v in plain['foreground'])
        if mode == 4 and set(held) == {'mode', 'foreground', 'distance'}:
            return tuple(-math.log(max(1e-6, min(1.0, v))) / max(1e-9, plain['distance'][0]) for v in plain['foreground'])
        return None
    if kind == 'RampMap' and set(held) == {'ramp_type', 'input', 'positions', 'colors', 'interpolations'} and plain['ramp_type'][0] == 8:
        numbers = lambda text: [float(v) for v in text.strip('{} ').split(',')]
        colours = [_colour(v) for v in re.findall(r'Rgb\([^()]*\)', held['colors'])]
        positions = numbers(held['positions'])
        if len(positions) != len(colours) or None in colours or any(v != 1 for v in numbers(held['interpolations'])) or positions != sorted(positions):
            return None
        return tuple(ramp_at(positions, colours, _mean(plain['input'])))
    if kind == 'ColorCorrectGammaMap' and set(held) == {'input', 'gamma'} and _mean(plain['gamma']) > 0:
        return tuple(v ** (1.0 / _mean(plain['gamma'])) if v > 0 else v for v in plain['input'])
    return None


def _flat(kind, held):
    """Whether a map is a normal that leans nowhere: no normal map, and a height that is the same everywhere (ModoTextureMap's mode 1)."""
    return (kind == 'ModoTextureMap' and held.get('mode') == '1' and _colour(held.get('normal', 'Rgb(0.5, 0.5, 1)')) == (.5, .5, 1.0)
            and _colour(held.get('height', '0')) is not None)


# What a material's lines came to, for the writes that come: a scene is written again for whatever is edited in it, most often with its materials as they
# were, and the AC Cobra's took a third of a second of each, Python's lock held from Modo's own thread.
_FOLDED, _FOLDED_MOST = {}, 512


def folded(lines, asked=()):
    """A material's lines, the maps in them that come to one colour given way to it. asked: texts outside them that name maps of theirs (a
    displacement's height), which stay for those."""
    if not on() or not any(line.startswith(_LAID) for line in lines):
        return lines
    key = tuple(lines), tuple(asked)
    held = _FOLDED.get(key)
    if held is None:
        if len(_FOLDED) >= _FOLDED_MOST:
            _FOLDED.clear()
        held = _FOLDED[key] = tuple(_natively(*key) or _given_way(*key))
    return list(held)


def _natively(lines, asked):
    """What _given_way makes of them, by the geometry adapter (native-modo/constant_maps.cpp), to the letter; None where it is left to Python."""
    import ctypes
    from .rows import _native
    native = _native()
    if not hasattr(native, 'MR_folded'):
        return None
    try:
        text, other = '\0'.join(lines).encode('ascii'), '\0'.join(asked).encode('ascii')
    except UnicodeEncodeError:
        return None
    if text.count(b'\0') != len(lines) - 1:
        return None
    call, size = native.MR_folded, ctypes.c_longlong()
    call.argtypes, call.restype = [ctypes.c_char_p, ctypes.c_longlong, ctypes.c_char_p, ctypes.c_longlong, ctypes.c_void_p], ctypes.c_void_p
    made = call(text, len(text), other, len(other), ctypes.addressof(size))
    return ctypes.string_at(made, size.value).decode('ascii').split('\0') if made else None


def _given_way(lines, asked):
    from .rdla import number, vector
    known, flat, needed, out = {}, set(), set(), []
    for text in asked:
        needed.update(_NAMED.findall(text))

    def value(found):
        name, unit = found.group(2), found.group(3)
        held = known.get(name)
        if held is None:
            return found.group(0)
        by = _colour(unit) if unit else None
        if by is None or unit.startswith('Vec'):
            return found.group(0)
        if unit.startswith('Rgb'):
            return vector([a * b + 0.0 for a, b in zip(held, by)], 'Rgb')
        return number(_mean(held) * by[0] + 0.0)

    def put(text):
        """A value with what is known in it; what is still named is needed."""
        if '("' not in text:
            return text
        text = _BOUND.sub(value, text)
        for name in _NAMED.findall(text):
            needed.add(name)
        return text

    at = 0
    while at < len(lines):
        line = lines[at]
        opened = _OPENS.match(line)
        whole = None if opened else _WHOLE.match(line)
        end = at
        if opened:
            while end < len(lines) and lines[end] != '}':
                end += 1
            entries = [_ENTRY.match(held) for held in lines[at + 1:end]]
            own = end < len(lines) and all(entries) and opened.group(2).startswith(OWN)
            entries = [entry.groups() for entry in entries] if own else None
        elif whole and whole.group(2).startswith(OWN):
            entries = _ENTRIES.findall(whole.group(3))
            own = ', '.join('["%s"] = %s' % entry for entry in entries) == whole.group(3)
        else:
            own = False
        if not own:
            out.append((None, [put(held) for held in lines[at:end + 1]]))
            at = end + 1
            continue
        kind, name = (opened or whole).group(1), (opened or whole).group(2)
        if kind == 'ModoNormalMap' and len(entries) == 1:
            read = _BOUND.fullmatch(entries[0][1])
            if read and read.group(2) in flat:
                entries = [('input', vector(_FLAT))]
        entries = [(key, _BOUND.sub(value, held) if 'bind(' in held else held) for key, held in entries]
        held = dict(entries)
        comes_to = _worked_out(kind, held)
        if comes_to is not None:
            known[name] = comes_to
        elif _flat(kind, held):
            flat.add(name)
        written = ['%s("%s") {' % (kind, name)] + ['  ["%s"] = %s,' % entry for entry in entries] + ['}'] if opened else \
            ['%s("%s") { %s }' % (kind, name, ', '.join('["%s"] = %s' % entry for entry in entries))]
        out.append((name, written, [n for _, text in entries for n in _NAMED.findall(text)]))
        at = end + 1
    # From the last to the first, what is left out needing nothing itself: a map is written where something that is written names it.
    made = []
    for entry in reversed(out):
        if entry[0] is None or entry[0] in needed or (entry[0] not in known and entry[0] not in flat):
            made.append(entry[1])
            if entry[0] is not None:
                needed.update(entry[2])
    return [line for held in reversed(made) for line in held]
