# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Where a render's light comes from, measured: what each light gives, what each kind of bounce adds, and what a limit on bounces cuts off
(the user, 2026-12-28, for the preview window's Diagnostics).

Nothing in a finished picture tells these apart. So the scene the renderer holds is rendered again, small (PIXELS, 4 samples
each), with an output for each question: a light path expression that lets through the light that came one way alone (docs: MoonRay's Light
Path Expressions). Light past a limit is not in any picture, so the limits are raised while it is measured.

In two passes or three. A renderer follows all the expressions at once, in a table of every combination of counts a path can have: for the
kinds and the lights together that is thousands, and making the table took MoonRay and XPU2 six seconds, over a minute with 24 lights, and
with volumes in the scene it did not end. A few questions at a time it takes a tenth of a second.

It goes to the renderer as changes of the scene it has loaded, and comes out of it with the next change that is sent (persistent.Session.
measure): a scene of a gigabyte is not loaded again for it, neither way. So everything it sets, it sets back from the scene's own text.

Its pictures' numbers are worked out by the geometry adapter (dots), by the Python here without it. Nothing of Modo's or Qt's."""
import math
import re
from pathlib import Path

# How large a small render is, how many samples its pixels have, and what a spot of it is across (render_noise.SPOT is a picture's own).
# Larger than the 32,000 it began with (the user, 2026-12-29: "a bit of a higher-res"), as far as the renderer is quick: a room with three
# lamps and a coffee maker of glass took XPU2 4.6 s for these in place of 2.2, MoonRay XPU 9.1 in place of 5.4 (15 for as many as XPU2).
PIXELS, SAMPLES, SPOT = {'xpu2': 128000, 'moonray': 72000}, 4, 8
# What is shown of it as a picture (Shares.pictures) is finer: so many dots across a spot, each of 2 by 2 pixels.
FINE = 4
# Lights beyond this many are measured together.
LIGHTS = 24
PREFIX = '/modo/measure/'
# Past a limit of more bounces than this nothing is asked: light has been through all it meets by then, and the table grows by each.
FAR = 12
# How many combinations of the counts of its kinds a pass may have (a table of 64: a tenth of a second).
COUNTS = 64

# ---- light path expressions: OSL's, as MoonRay and XPU2 read them. A path begins at the camera (C); a scattering is of a kind (D diffuse, G
# glossy, S mirror, s straight through a see-through surface) or in a volume (V); it ends at a light (L) or something that shines (O).
_STRAIGHT, _TURN = '<.s>*', '<.[^s]>'
# The scattering the light is met at, and the light; or a shining surface that a bounce's ray came upon.
_END = '((%s%s<L.>)|<O.>)' % (_TURN, _STRAIGHT)
_ANY_END = '[<L.><O.>]'
# All that lights the scene: what a light or a shining surface gives by way of something, and not itself as it is seen. (Asked for rather than
# what is seen as it is: MoonRay counts that without the fog in front of it, more than the picture has of light.)
LIT = 'C%s%s.*%s' % (_STRAIGHT, _TURN, _ANY_END)
SHINING = 'C%s%s.*<O.>' % (_STRAIGHT, _TURN)


def bounced(kind, count):
    """Light that bounced this way so many times, or more, before the scattering that a light lit."""
    if kind == 'total':
        return 'C(%s%s){%d}.*%s' % (_STRAIGHT, _TURN, count, _END)
    if kind == 'presence':
        return 'C([^s]*<.s>){%d}.*%s' % (count, _ANY_END)
    if kind == 'volume':
        # (A volume's first scattering is a bounce of its own: at a limit of 0 it throws no light at all.)
        return 'C(<[^V].>*<V.>){%d}.*%s' % (count, _ANY_END)
    letter = {'diffuse': 'D', 'glossy': 'G', 'mirror': 'S'}[kind]
    return 'C([^%s]*%s){%d}.*%s' % (letter, letter, count, _END)


def lit_by(label):
    """The light one light gives what is in the scene: not the light itself as it is seen."""
    return "C%s%s.*<L.'%s'>" % (_STRAIGHT, _TURN, label)


# ---- the scene's text
_LIGHT = re.compile(r'(?m)^(?:table\.insert\(lights, )?(\w+Light)\("([^"]+)"\) \{')
_RECORD = re.compile(r'(?m)^UserData\("/modo/xpu2/generations"\) \{\n(?:.*\n)*?  \["float_values_0"\] = \{([^}]*)\},?$')
_DISC = '/disc'


def _variables(text):
    """SceneVariables as they stand in a scene's text: {name: value as written}, those of one line."""
    began = re.search(r'(?m)^SceneVariables \{\n', text)
    if not began:
        return {}
    end = text.find('\n}', began.end() - 1)
    return dict(re.findall(r'(?m)^  \["(\w+)"\] = (.*?),?$', text[began.end():end + 1]))


def _attribute(text, start, name):
    """An attribute as an object's block that begins at start writes it, or None. (A block on one line, or on lines of its own.)"""
    end = text.find('}', start)
    line = text.find('\n', start)
    if line >= 0 and line < end:
        end = text.find('\n}', start)
    found = re.compile(r'\["%s"\] = ("(?:[^"\\]|\\.)*"|[^,\n}]+)' % re.escape(name)).search(text, start, end if end > 0 else len(text))
    return found.group(1).strip() if found else None


def lights_of(text):
    """Every light in a scene's text: [(class, name, its label as written)], a lamp's disc (which is only seen) with its lamp."""
    found = []
    for match in _LIGHT.finditer(text):
        found.append((match.group(1), match.group(2), _attribute(text, match.end(), 'label') or '""'))
    return found


def owners(text):
    """The item each geometry in a scene's text is of: {its name there: the item's identity}."""
    found, last = {}, None
    for name, extra, owner in re.findall(r'(?m)geometry = RdlMeshGeometry\("([^"]+)"\) \{$|^  local g = \w+\("/modo/extra/([^"]+)"\) \{|^  assign\(geometry, "[^"]*", "(?:[^"\\]|\\.)*", "([^"]*)"\)$', text):
        if name:
            last = name
        elif extra:
            found['/modo/extra/' + extra] = extra.split('|')[0]
        elif last:
            found[last] = owner
    return found


def identity_of(name, of_mesh=None):
    """What facts knows a light by, from the name it has in the scene: its item's, or 'environment:0' for Modo's first environment."""
    if name == '/modo/environment':
        return 'fill'
    if name.startswith('/modo/meshLight/'):
        return (of_mesh or {}).get(name.replace('/meshLight/', '/mesh/'), name)
    for before, after in (('/modo/environment/scene/', 'environment:'), ('/modo/light/', ''), ('/modo/entity/', '')):
        if name.startswith(before):
            return after + name[len(before):].split('/')[0]
    return name


def raised(kind, limit):
    """A limit as it is measured with: further by enough to see what lies past it, no further, as every bounce takes its time. Of light
    scattered in volumes, the slowest of all, one scattering more."""
    return min(16, limit + 1) if kind == 'volume' else min(64, limit + (4 if limit <= 4 else 3 if limit <= 6 else 2))


class Plan:
    """What goes to the renderer: passes, [(the change, the picture's file, [(what is asked, its channel)])], one after another; undo, the
    change that puts the scene back after any of them; lights, {a light's label: the identities it stands for}; across and up, the spots of
    a picture; limits, the scene's own."""
    __slots__ = ('passes', 'undo', 'lights', 'across', 'up', 'limits')


def _spread(by_kind):
    """The questions of the kinds spread over passes of few combinations each. by_kind: [(how many counts it tells apart, [question])]."""
    passes, now, combined = [], [], 1
    for counts, questions in by_kind:
        if now and combined * counts > COUNTS:
            passes.append(now)
            now, combined = [], 1
        now, combined = now + questions, combined * counts
    return passes + ([now] if now else [])


def _written(name, values):
    return ['%s {' % name] + ['  ["%s"] = %s,' % (key, value) for key, value in values] + ['}']


def plan(text, kinds, folder, engine='moonray'):
    """The Plan for a scene's text as its renderer has it loaded. kinds: the kinds of bounces it has (facts.gather). folder: a place for the
    picture. engine: who renders it (PIXELS)."""
    from . import facts
    held = _variables(text)
    if not all(key in held for key in ('image_width', 'image_height', 'max_depth', 'pixel_samples')):
        raise ValueError('The scene cannot be measured: its settings are not in its text')
    whole = lambda key, otherwise=0: int(float(held.get(key, otherwise)))
    width, height = whole('image_width'), whole('image_height')
    box = [int(part) for part in re.findall(r'-?\d+', held['sub_viewport'])] if 'sub_viewport' in held else [0, 0, width, height]
    seen = max(1, (box[2] - box[0]) * (box[3] - box[1]))
    scale = min(1.0, math.sqrt(PIXELS.get(engine, PIXELS['moonray']) / seen))
    size = lambda length: max(SPOT, SPOT * int(round(length * scale / SPOT)))
    values = [('image_width', size(width)), ('image_height', size(height))]
    if 'sub_viewport' in held:
        low = [int(box[0] * scale) // SPOT * SPOT, int(box[1] * scale) // SPOT * SPOT]
        box = low + [low[0] + size(box[2] - box[0]), low[1] + size(box[3] - box[1])]
        values.append(('sub_viewport', '{%s}' % ', '.join(map(str, box))))
        wide, high = box[2] - box[0], box[3] - box[1]
    else:
        wide, high = size(width), size(height)
    for key in ('aperture_window', 'region_window'):
        if key in held:
            values.append((key, '{%s}' % ', '.join(str(int(round(int(part) * scale))) for part in re.findall(r'-?\d+', held[key]))))
    values += [('sampling_mode', 0), ('pixel_samples', max(1, int(round(math.sqrt(SAMPLES))))), ('light_samples', 1), ('bsdf_samples', 1), ('bssrdf_samples', 1)]
    if 'res' in held:
        values.append(('res', 1))
    values += [(key, 'false') for key in ('checkpoint_active', 'resume_render', 'resumable_output') if key in held]
    limits = {kind: whole(key) for key, kind in facts.BOUNCES if key in held}
    # Beyond what is cut off: every limit further, but those of see-through surfaces and volumes where the scene has none.
    by_kind = []
    for key, kind in facts.BOUNCES:
        if kind not in ('total', 'diffuse', 'glossy', 'mirror', 'volume', 'presence') or kind not in limits or (kind in ('volume', 'presence') and kind not in kinds):
            continue
        limit = limits[kind]
        if limit <= FAR:
            values.append((key, raised(kind, limit)))
        # What takes more bounces of a kind than Total allows of any is cut off by Total, and asked of it alone. A hair's bounces are glossy
        # ones with a limit of their own (Hair): past which limit such a path is cannot be told.
        past = limit <= FAR and (kind in ('total', 'presence', 'volume') or limit < limits['total']) and not (kind == 'glossy' and 'hair' in kinds)
        by_kind.append((limit + 2 if past else 2, [('adds ' + kind, bounced(kind, 1))] + ([('past ' + kind, bounced(kind, limit + 1))] if past else [])))
    # (Only what the scene's own text says can be set back to what it was.)
    values = [(key, value) for key, value in values if key in held]
    found, of_mesh = lights_of(text), owners(text)
    labels, by_label = {}, {}
    lamp_of = lambda name: name[:-len(_DISC)] if name.endswith(_DISC) else name
    # Of more lights than are told apart: the skies and suns first, then as they come; the rest together.
    for kind, name, _ in sorted(found, key=lambda light: {'EnvLight': 0, 'DistantLight': 1}.get(light[0], 2)):
        lamp = lamp_of(name)
        if lamp in labels:
            continue
        labels[lamp] = 'm%d' % min(len(labels), LIGHTS - 1)
        by_label.setdefault(labels[lamp], []).append(identity_of(lamp, of_mesh))
    # The lights with the count of all bounces, then the kinds.
    passes = [[('lit', LIT), ('shining', SHINING)] + by_kind[0][1] + [('light ' + label, lit_by(label)) for label in by_label]] + _spread(by_kind[1:])

    made = Plan()
    made.lights, made.limits, made.across, made.up = by_label, limits, wide // SPOT, high // SPOT
    quote = lambda value: '"%s"' % str(value).replace('\\', '/').replace('"', '\\"')
    delta, undo = _written('SceneVariables', values), _written('SceneVariables', [(key, held[key]) for key, _ in values])
    record = _RECORD.search(text)
    if record:
        # XPU2's own sampling: so many samples a pixel exactly, in one go, by the graphics card and the processor (rdla.py).
        numbers = [part.strip() for part in record.group(1).split(',')]
        small = [str(2), str(1), str(SAMPLES), str(1), '0.01', numbers[5] if len(numbers) > 5 else '0', str(SAMPLES), numbers[7] if len(numbers) > 7 else '1', '0', '1']
        delta += _written('UserData("/modo/xpu2/generations")', [('float_values_0', '{%s}' % ', '.join(small))])
        undo += _written('UserData("/modo/xpu2/generations")', [('float_values_0', '{%s}' % record.group(1).strip())])
    # The scene's own outputs rest meanwhile: they would be written over the picture that is looked at.
    for match in re.finditer(r'(?m)^RenderOutput\("([^"]+)"\) \{', text):
        name = 'RenderOutput(%s)' % quote(match.group(1))
        delta += _written(name, [('active', 'false')])
        undo += _written(name, [('active', _attribute(text, match.end(), 'active') or 'true')])
    for kind, name, label in found:
        delta += _written('%s(%s)' % (kind, quote(name)), [('label', quote(labels[lamp_of(name)]))])
        undo += _written('%s(%s)' % (kind, quote(name)), [('label', label)])
    made.passes = []
    for number, questions in enumerate(passes):
        file, resting = Path(folder) / ('measured-%d.exr' % (number + 1)), []
        for channel, expression in [('beauty', '')] + [('c%d' % index, expression) for index, (_, expression) in enumerate(questions)]:
            name = 'RenderOutput(%s)' % quote('%s%d/%s' % (PREFIX, number + 1, channel))
            delta += _written(name, [('active', 'true'), ('file_name', quote(file)), ('channel_name', quote(channel)), ('channel_format', 0), ('compression', 1)]
                              + ([('result', 8), ('lpe', quote(expression))] if expression else [('result', 0)]))
            resting += _written(name, [('active', 'false')])
        made.passes.append(('\n'.join(delta) + '\n', file, [('beauty', 'beauty')] + [(what, 'c%d' % index) for index, (what, _) in enumerate(questions)]))
        # The next pass has the scene as this one left it, but for this one's outputs.
        delta, undo = resting, undo + resting
    made.undo = '\n'.join(undo) + '\n'
    return made


# ---- what it found
class Shares:
    """What was measured of a render. adds and past, by kind of bounce: the share of the picture's light that came by at least one bounce of
    the kind, and that a limit cuts off, the latter as (over the picture, where it is most). lights: each light's share of the light on the
    scene, by what facts knows it by; others: that of the lights measured together; shining: that of what shines by itself. seen, direct: the
    shares of the picture's light that are seen as they are, and that come straight from the lights. volumes: that came by way of a volume.
    pictures: where, coarsely, {'adds <kind>', 'past <kind>' or 'light <identity>': a byte a dot, the bottom row first, 255 for all of the
    light there}, across by up dots: a few kilobytes each, so that they stay in memory."""
    __slots__ = ('adds', 'past', 'lights', 'others', 'shining', 'seen', 'direct', 'volumes', 'pictures', 'across', 'up')

    def __init__(self, adds=None, past=None, lights=None, others=None, shining=None, seen=0.0, direct=None, volumes=None, pictures=None, across=0, up=0):
        self.adds, self.past, self.lights, self.others = adds or {}, past or {}, lights or {}, others
        self.shining, self.seen, self.direct, self.volumes = shining, seen, direct, volumes
        self.pictures, self.across, self.up = pictures or {}, across, up


def steps(made, folder):
    """The image tool's arguments that make each output one small picture of a pixel a dot, and where they are: a {what: file} a pass."""
    arguments, files = [], []
    for number, (_, picture, asked) in enumerate(made.passes):
        arguments += [str(picture), '--label', 'W', '--pop']
        files.append({})
        for what, channel in asked:
            file = files[-1][what] = Path(folder) / ('%d-%s.pfm' % (number + 1, channel))
            # (Of a render region its own part alone: the file's data window.)
            arguments += ['W', '--ch', ','.join('%s.%s' % (channel, part) for part in 'RGB'), '--fixnan', 'black', '--resize:filter=box',
                          '%dx%d' % (made.across * FINE, made.up * FINE), '-d', 'float', '-o', str(file), '--pop']
    return arguments, files


def _light(numbers):
    """The light in each dot of a small picture's numbers."""
    from . import dots
    found = dots.light(numbers)
    return found if found is not None else [0.2126 * r + 0.7152 * g + 0.0722 * b for r, g, b in zip(numbers[0::3], numbers[1::3], numbers[2::3])]


def _spots(dots, across):
    """The light in each spot, from that of its dots; across: dots in a row."""
    found = []
    for first in range(0, len(dots), across * FINE):
        rows = [dots[row:row + across] for row in range(first, first + across * FINE, across)]
        found += [sum(sum(row[place:place + FINE]) for row in rows) / FINE ** 2 for place in range(0, across, FINE)]
    return found


def _soft(dots, across):
    """A picture's light with that of the dots beside each mixed in, a quarter of the way: seven times the samples for every dot."""
    beside = [dots[place - (place % across > 0)] + 2 * light + dots[place + (place % across < across - 1)] for place, light in enumerate(dots)]
    last = len(dots) - across
    return [(beside[place - across * (place >= across)] + 2 * light + beside[place + across * (place < last)]) / 16 for place, light in enumerate(beside)]


def _picture(part, whole):
    """The share that a part of the light is of the whole at each dot, a byte each. A dark dot is held to a tenth of the picture's own
    light: a handful of samples says nothing of so little."""
    dim = 0.1 * sum(whole) / max(1, len(whole))
    return bytes(min(255, int(255 * max(0.0, some) / max(light, dim) + 0.5)) for some, light in zip(part, whole)) if dim > 0 else bytes(len(part))


class Whole:
    """The light in each dot of a small picture, across of them in a row, that others are parts of."""

    def __init__(self, light, across):
        self.light, self.across, self.total, self.held = light, across, sum(light), None

    def part(self, some):
        """Of a part of it, dot by dot: (its light, the share of the light at the spot that has the most of it, a picture of the shares). A
        dark spot is held to a tenth of the picture's own light, and the few spots that have more than all others are passed over, a handful
        of samples making them."""
        from . import dots
        found = dots.share(some, self.light, self.across, len(self.light) // self.across, FINE)
        if found is not None:
            return found
        if self.held is None:
            self.held = _spots(self.light, self.across), _soft(self.light, self.across), 0.1 * self.total / len(self.light)
        spots, soft, dim = self.held
        by_spot = sorted(max(0.0, lost) / max(light, dim) if max(light, dim) > 0 else 0.0 for lost, light in zip(_spots(some, self.across), spots))
        return sum(some), min(1.0, by_spot[max(0, len(by_spot) - 1 - len(by_spot) // 50)]), _picture(_soft(some, self.across), soft)


def shares(made, by_pass):
    """The Shares from the small pictures' light, {what: a number a dot} for each pass; None of a black picture."""
    across = made.across * FINE
    found = Shares(across=across, up=made.up * FINE)
    for pictures in by_pass:
        # (Each pass has samples of its own: its parts are shares of its own light.)
        whole = Whole(pictures['beauty'], across)
        if not whole.total > 0:
            return None
        for what in pictures:
            sort, _, kind = what.partition(' ')
            if sort in ('adds', 'past'):
                given, most, found.pictures[what] = whole.part(pictures[what])
                share = min(1.0, max(0.0, given / whole.total))
                if sort == 'adds':
                    found.adds[kind] = share
                else:
                    found.past[kind] = share, most
    pictures = by_pass[0]
    lit = Whole(pictures['lit'], across)
    found.seen = max(0.0, 1.0 - max(0.0, lit.total) / sum(pictures['beauty']))
    share_of = lambda given: min(1.0, max(0.0, given / lit.total)) if lit.total > 0 else 0.0
    found.shining = share_of(sum(pictures['shining']))
    for label, identities in made.lights.items():
        given = pictures['light ' + label]
        if len(identities) == 1:
            found.pictures['light ' + identities[0]] = lit.part(given)[2]
            found.lights[identities[0]] = share_of(sum(given))
        else:
            found.others = share_of(sum(given))
    found.direct = max(0.0, 1.0 - found.seen - found.adds.get('total', 0.0))
    found.volumes = found.adds.get('volume')
    return found


def read(runtime, made, folder, environment=None, started=None):
    """The Shares of a measuring render whose pictures are there. Runs the image tool: for a thread. started: told of its process, to end it
    by."""
    import subprocess
    from . import native, render_noise
    arguments, files = steps(made, folder)
    process = subprocess.Popen([str(Path(runtime) / 'oiiotool.exe')] + arguments, env=environment or native.environment(runtime), stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=0x08000000)
    if started:
        started(process)
    said, _ = process.communicate()
    if process.returncode:
        raise ValueError('The measured picture could not be read: %s' % said.decode('utf-8', 'replace').strip()[:300])
    return shares(made, [{what: _light(render_noise.read_spots(path)[2]) for what, path in asked.items()} for asked in files])
