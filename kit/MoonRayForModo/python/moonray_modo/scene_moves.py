# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A light or an object pulled while realtime follows it, as the scene's text: where each thing that moves now stands, and nothing
else, as a camera's drag has long been sent (rdla.camera_delta).

A drag's first step is written and compared whole (render.SceneWriter), and what changed is learned from: which objects' places,
each found among the scene's records and written again here to the same letters. From then on a step is those places alone, and so is
the first step of the next drag of the same things (Known), where nothing but places is another since. Up to
2026-12-30 every step of a light or an object was the whole scene written and compared: 65 ms each on a coffee maker, and as each
step gave up the one still being written, three pictures a second were seen of the seven the graphics card had made."""
import re

# An object of an edit, as scene_delta.difference writes one.
BLOCK = re.compile(r'^(\w+\("([^"]*)"\)|SceneVariables) \{\n((?:  \[.*\n)*)\}\n', re.M)
PLACE = re.compile(r'  \["node_xform"\] = (.*),\n')
# What of an edit is the render's own: the picture's size, which a drag's first step may set anew (a step has it beside the places,
# rdla.size_delta), and the names of its files, which a step leaves as they are, as a camera's always has: its picture is handed over
# in memory, and the release names them again.
OWN = re.compile(r'(?:  \["(?:image_width|image_height|file_name|output_file|checkpoint_file|resume_file)"\] = .*,\n)+')
# The scene's lists of records that stand somewhere, and what of a record says where.
LISTS = ('meshes', 'lights', 'entities', 'extra_geometry', 'environments')
WHERE = ('matrix', 'matrix_close', 'matrix_frame', 'matrix_steps')
# What of a scene is no part of its text: how a step is marked, and what is kept of its reading.
ASIDE = ('_xpu2_drag', '_drag', '_camera_delta', '_moved_alone', '_evaluated_data')


def written(kind, record):
    """Where a record stands, as the scene's text has it; None for an environment whose light is not placed alone."""
    from .rdla import matrix, node_matrix
    if kind == 'environments':
        from .environment_layers import whole
        from .environments import placement
        from .textures import known_files
        with known_files():
            place = placement(whole(record), True)
        return matrix(place) if place is not None else None
    if kind in ('lights', 'entities'):
        from .entities import round_light
        name = record.get('class') if kind == 'entities' else record.get('kind')
        record = {key: round_light(name, record[key]) for key in ('matrix', 'matrix_close') if record.get(key)}
    return node_matrix(record)


def _record(scene, name):
    """The list and the place in it of the record an object of the text is written from, by its name; None for any other object."""
    found = re.fullmatch(r'/modo/(mesh|meshLight/geometry)/(\d+)', name)
    if found:
        from .text_numbers import of_meshes
        numbers = of_meshes(scene, scene.get('meshes') or ())
        return ('meshes', numbers.index(int(found.group(2)))) if int(found.group(2)) in numbers else None
    found = re.fullmatch(r'/modo/environment/scene/(\d+)', name)
    if found:
        return ('environments', int(found.group(1))) if int(found.group(1)) < len(scene.get('environments') or ()) else None
    for start, kind in (('/modo/entity/', 'entities'), ('/modo/light/', 'lights'), ('/modo/extra/', 'extra_geometry')):
        if name.startswith(start):
            identity = name[len(start):]
            places = [index for index, record in enumerate(scene.get(kind) or ()) if str(record.get('identity')) == identity]
            return (kind, places[0]) if len(places) == 1 else None
    return None


def learn(delta, scene):
    """The Places an edit set, made of the scene it was written from (scene_delta.difference); None where it set anything else, or
    where one is not found again to the letter."""
    from .rdla import camera_delta
    if not delta or ''.join(match.group(0) for match in BLOCK.finditer(delta)) != delta:
        return None
    camera, entries = camera_delta(scene), []
    for match in BLOCK.finditer(delta):
        owner, name, body = match.groups()
        if OWN.fullmatch(body):
            continue
        if match.group(0) == camera:
            entries.append((owner, 'camera', None))
            continue
        place, at = PLACE.fullmatch(body), _record(scene, name)
        if not place or at is None or written(at[0], scene[at[0]][at[1]]) != place.group(1):
            return None
        entries.append((owner, *at))
    return Places(entries) if entries else None


class Places:
    """The objects a drag moves: entries, each (its name in the text, the list its record is in, its place there)."""

    def __init__(self, entries):
        self.entries = tuple(entries)
        self.moving = {kind: {index for _, held, index in entries if held == kind} for kind in LISTS}
        self.camera = any(kind == 'camera' for _, kind, _ in entries)

    def text(self, scene):
        """Where they all stand in a scene, as an edit; None where one is not there."""
        from .rdla import camera_delta
        out = []
        try:
            for owner, kind, index in self.entries:
                place = None if kind == 'camera' else written(kind, scene[kind][index])
                block = camera_delta(scene) if kind == 'camera' else place and '%s {\n  ["node_xform"] = %s,\n}\n' % (owner, place)
                if not block:
                    return None
                out.append(block)
        except (KeyError, IndexError, TypeError):
            return None
        return ''.join(out)

    def edit(self, scene):
        """That edit and the long lists that go beside it, of which places have none (cut_steps.Cuts); None where one is not there."""
        text = self.text(scene)
        return text and (text, None)

    def alone(self, before, now):
        """Whether a scene differs from the one before it in where these stand, and in nothing else of its text."""
        if before.keys() - now.keys() - set(ASIDE):
            return False
        for key, value in now.items():
            held = before.get(key)
            if held is value or key in ASIDE:
                continue
            if key in LISTS:
                if not self._moved(key, held or (), value or ()):
                    return False
            elif key == 'camera':
                if not (self.camera and held and _same(held, value, WHERE)):
                    return False
            elif key not in before or held != value:
                return False
        return True

    def _moved(self, kind, before, now):
        """Whether the records of a list are the same but for the places of those that move."""
        if len(before) != len(now):
            return False
        moving = self.moving[kind]
        for index, (held, record) in enumerate(zip(before, now)):
            if held is record:
                continue
            # (A step has its meshes copied, each the same but for its place: incremental.move_only.)
            if not _same(held, record, WHERE if index in moving else ()):
                return False
        return True

    def added(self, delta, scene):
        """An edit with these places in it whatever it was compared with: after a drag's steps they are not where the text the
        session holds has them, and one let go where that has it would stay at the last step."""
        placed = self.text(scene)
        if delta is None or placed is None:
            return delta
        there = {match.group(1) for match in BLOCK.finditer(delta) if '["node_xform"]' in match.group(3)}
        return delta + ''.join(match.group(0) for match in BLOCK.finditer(placed) if match.group(1) not in there)


# What is named after a mesh and goes nowhere with it: the values at its points and corners, its texture coordinates' among them (rdla.scene_text).
OF_ITS_POINTS = ('uv/', 'map/', 'attribute')


def _stands(text, name, place):
    """Whether the scene's text has one object of this name standing at place, as it is written there: the object's owner, as an edit
    names it; None where it has none; False where it stands otherwise, or something goes by its place that is named after it (a light's
    filters, its shape), or tells where it is through the shutter (motion_steps)."""
    from .motion_steps import NAMED
    from .rdla import string
    named, moves = string(name), string(NAMED + name)[:-1]
    mark, bare, at = '(%s) {' % named, named[1:-1], -1
    # (Read through once, of some scenes 10 MB: every place where the name stands, whatever it is there.)
    there, end = text.find(bare), len(bare)
    while there >= 0:
        after = text[there + end:there + end + 1]
        if after == '/' and text[there - 1:there] == '"':
            # A mesh with texture coordinates has them named after it: taken for something that moves with it, they had the first pull of
            # every such mesh written and compared whole, 80 ms of Modo's thread on the user's Cobra.
            if not text.startswith(OF_ITS_POINTS, there + end + 1):
                return False
        elif after == '"':
            if text.startswith(mark, there - 2):
                if at >= 0:
                    return False
                at = there - 2
            elif text.endswith(moves, 0, there + end):
                return False
        there = text.find(bare, there + end)
    if at < 0:
        return None
    start, line = at, '["node_xform"] = '
    while start and (text[start - 1].isalnum() or text[start - 1] == '_'):
        start -= 1
    there = text.find(line, at)
    if there < 0 or '") {' in text[at + len(mark):there]:
        return False
    return text[start:at] + mark[:-2] if text[there + len(line):text.find(',\n', there)] == place else False


def _names(kind, record, index, scene, numbers):
    """The names the scene's text has a record under, all that goes by its place where nothing is named after them; none for a record
    that something else may go by. numbers: the scene's meshes' (text_numbers)."""
    if kind == 'meshes':
        return ['/modo/mesh/%d' % numbers[index], '/modo/meshLight/geometry/%d' % numbers[index]]
    from .entities import catalog, replaces_environment
    if kind == 'environments':
        # (With a MoonRay light in their place, those left are numbered anew.)
        return [] if replaces_environment(scene) else ['/modo/environment/scene/%d' % index]
    entities = scene.get('entities') or ()
    lit = kind == 'lights' or (kind == 'entities' and catalog()[record['class']]['category'] == 'light')
    # (Rain and clouds are lit by the sun's direction, written into them.)
    if not lit or (record.get('class') or record.get('kind')) == 'DistantLight' and any(catalog()[one['class']]['category'] != 'light' for one in entities):
        return []
    return ['/modo/%s/%s' % ('light' if kind == 'lights' else 'entity', record.get('identity'))]


def supposed(stood, step, text):
    """The Places a drag's first step is, from the two scenes alone (as the arguments their texts are written with) and the text of the
    first: each object and light that now stands elsewhere, found in that text where it stood. None where anything else differs, or
    something else may go by one's place: then the step is written whole and learned from (learn). So the first drag of a thing waits
    for no writing either; its release, written whole, is looked over for what else went with it (Known.look_over)."""
    if not stood or tuple(stood[1:]) != tuple(step[1:]):
        return None
    before, now, entries = _bare(stood[0]), _bare(step[0]), []
    # (First what costs nothing to tell: a Render Boolean's step is never one of these, and the text was read through for each of its cut faces, 60 ms.)
    if any(held is not value and held != value for held, value in ((before.get(key), value) for key, value in now.items() if key not in LISTS and key not in ASIDE and key != 'camera')):
        return None
    from .text_numbers import of_meshes
    numbers = of_meshes(step[0], now.get('meshes') or ())
    for kind in LISTS:
        held, records = before.get(kind) or (), now.get(kind) or ()
        if len(held) != len(records):
            return None
        for index, (was, record) in enumerate(zip(held, records)):
            if was is record or _same(was, record):
                continue
            owners = [_stands(text, name, written(kind, was)) for name in _names(kind, record, index, now, numbers)]
            if not any(owners) or False in owners:
                return None
            entries += [(owner, kind, index) for owner in owners if owner]
    places = Places(entries) if entries else None
    return places if places is not None and places.alone(before, now) else None


class Known:
    """What drags have moved so far, the newest last: a drag that moves the same again has nothing to learn, and its first step need not
    be written and compared whole (50 ms of the wait for its first picture on a coffee maker, more on a car).

    Each is held with what it was learned from: the scene that stood and the drag's first step, as the arguments their texts were written
    with (render.SceneWriter). It holds as long as both are what they were but for where things stand."""

    MOST = 8

    def __init__(self):
        self.held = []
        self.refused = {}

    def keep(self, places, stood, step):
        """Places learned from a drag's first step."""
        if places is not None and stood:
            self.held = [entry for entry in self.held if entry[0].entries != places.entries][1 - self.MOST:] + [(places, tuple(stood), tuple(step))]

    def find(self, stood, step, left=None, text=None):
        """The Places a drag's first step is, all of it, where they are known, or can be told from the text of the scene that stood
        (supposed); None otherwise. left: the Places a drag's steps have moved in the session since the text it holds was written:
        another's would stay there."""
        if not stood:
            return None
        for places, was, learned in reversed(self.held):
            if (left is None or left.entries == places.entries) and places.alone(_bare(stood[0]), _bare(step[0])) and alike(was, stood) and alike(learned, step):
                return places
        places = supposed(stood, step, text) if left is None and text else None
        if places is None or places.entries in self.refused:
            return None
        self.keep(places, stood, step)
        return places

    def look_over(self, places, delta, now):
        """What the scene written whole (now, its arguments) says of a drag's steps, once it is let go: where more than their places was
        another since the text before them, their first step is written whole from now on, as long as the scene is this one."""
        if places is None or delta is None:
            return
        own = {owner for owner, _, _ in places.entries}
        for match in BLOCK.finditer(delta):
            if match.group(1) not in own and not OWN.fullmatch(match.group(3)):
                self.refused[places.entries] = tuple(now)
                self.held = [entry for entry in self.held if entry[0].entries != places.entries]
                return

    def trim(self, stood):
        """Those that no longer hold for the scene as it now stands let go, and with them the geometry of a scene that is no more."""
        self.held = [entry for entry in self.held if alike(entry[1], stood)]
        self.refused = {entries: was for entries, was in self.refused.items() if alike(was, stood)}


# What a scene holds of the files its render writes: their names are each render's own, their endings the scene's.
FILES = ('preview_buffer_files', '_rhea_outputs', '_denoise_guides', '_readings', '_dots', '_safe', '_deep_file')


def _bare(scene):
    """A scene without what is its render's alone."""
    from .camera_text import OF_THE_RENDER
    return {key: value for key, value in scene.items() if key not in OF_THE_RENDER and key not in FILES}


def _files(scene):
    """The files a scene's render writes, by the endings of their names alone."""
    from .camera_text import base
    name, held = base(scene), repr([scene.get(key) for key in FILES])
    return held.replace(name, '') if name else held


def alike(held, now):
    """Whether two scenes, as the arguments their texts are written with, are the same but for where the things in them stand, the camera
    too: what else of the text goes by a thing's place (a map projected from it) is then as it was found to be."""
    if tuple(held[1:]) != tuple(now[1:]) or _files(held[0]) != _files(now[0]):
        return False
    held, now = _bare(held[0]), _bare(now[0])
    if (held.keys() ^ now.keys()) - set(ASIDE):
        return False
    for key, value in now.items():
        had = held.get(key)
        if had is value or key in ASIDE:
            continue
        if key == 'camera':
            if not (had and value and _same(had, value, WHERE)):
                return False
        elif key in LISTS:
            if len(had or ()) != len(value or ()) or not all(a is b or _same(a, b, WHERE) for a, b in zip(had or (), value or ())):
                return False
        elif had != value:
            return False
    return True


def _same(held, record, but=()):
    """Whether two records hold the same values but for some, their lists the very same or, where short, equal."""
    if held.keys() != record.keys() and (held.keys() ^ record.keys()) - set(but):
        return False
    for key, value in record.items():
        had = held.get(key)
        if had is value or key in but:
            continue
        # (An environment's layers, each placed by itself.)
        if key == 'layers' and 'matrix' in but and had is not None and len(had) == len(value) and all(
                isinstance(a, dict) and isinstance(b, dict) and _same(a, b, but) for a, b in zip(had, value)):
            continue
        # (Copies' places are listed anew at each step, each the same where it has not moved.)
        if key in ('instances', 'instances_close', 'instances_frame', 'instances_steps') and had is not None and len(had) == len(value):
            if all(a is b for a, b in zip(had, value)):
                continue
            return False
        if isinstance(value, (list, tuple)) and len(value) > 64 or had != value:
            return False
    return True


def settled(delta, applied, scene):
    """An edit made against the text a session holds, right after a drag's steps too (Places.added); applied: what it holds
    (persistent)."""
    places = (applied or {}).get('places')
    return places.added(delta, scene) if places is not None else delta
