# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A change from one scene text to the next told object by object, for our generated RDLA alone: what is new, what is changed and what is
gone, where the lines themselves are others (scene_delta tells of values alone). XPU2 takes it onto the scene it holds (Scene::apply): a
light added to a car had the whole car loaded again, 4 s of the 5.7 until it was seen (the user, 2026-12-31: "mitigate lags when a scene item
is added in RT").

The change is the new text without the statements that are in both, but for what the rest needs of them: a material that something new wears
is there as its name alone. What a text cannot say of a scene that is loaded comes before it, a line each (WORDS): RDLA adds to a set and
sets values, it takes nothing away and puts nothing back.

Each object goes by its name, and keeps it from text to text (text_numbers). What is not understood here has the scene loaded whole."""
import re
from collections import Counter

HEAD = '-- scene objects changed\n'
# What a line before the text says: an object that is in the scene no more; a geometry taken out of the layer and the geometry sets, to be put in
# again as the text has it; a set emptied, to be filled again; an attribute at its default, with nothing connected.
WORDS = ('gone', 'rows', 'emptied', 'unset')
SAY = '--! '

STRING = r'"(?:\\.|[^"\\])*"'
NAMED = r'\w+\(' + STRING + r'\)'
# Where a statement begins: a line that is neither inside one nor its end, nor adds to the row that the one before it put in the layer.
START = re.compile(r'\n(?![ \t})]|end\b|if [^\n]* then table\.insert\(assignments\[#assignments\]|\n|$)')
OPENS = re.compile(r'(' + NAMED + r'|SceneVariables)\s*\{\s*$')
WHOLE_LINE = re.compile(r'(' + NAMED + r')\s*\{(.*)\}\s*\)?\s*$')
ATTRIBUTE = re.compile(r'^\s*\[' + STRING + r'\]\s*=\s*')
NAME_OF = re.compile(r'^\s*\[(' + STRING + r')\]')
BINARY = re.compile(r'^\s*-- rdlb \[(' + STRING + r')\] (\w+)\s*$')
# An object at the front of a statement, by the ways it is written there.
OWN = re.compile(r'^' + NAMED + r'\s*\{')
LIGHT = re.compile(r'^table\.insert\(lights, ' + NAMED + r'\s*\{')
ENTRY = re.compile(r'^(\w+(?:\[' + STRING + r'\])+) = (' + NAMED + r')?')
LOCAL = re.compile(r'^local (\w+) = (' + NAMED + r')')
SET = re.compile(r'^(?:[^\n]*?= )?(' + NAMED + r')\((?=[\w{])')
ROW = re.compile(r'^table\.insert\((geometries, |assignments, \{|lights, )(' + NAMED + r')')
IN_BLOCK = re.compile(r'(\w+) = (' + NAMED + r')\s*\{')
ROWS = re.compile(r'^\s*(?:assign\(|table\.insert\((?:geometries|assignments)|local a = |if .* then table\.insert\()')
QUOTED = re.compile(STRING)
OBJECT = re.compile(NAMED)
# The words of a value written out whole (scene_delta.LITERALS).
from .scene_delta import _entries, _plain  # noqa: E402

VARIABLES = 'SceneVariables'
GEOMETRY = ('RdlMeshGeometry(', 'RdlInstancerGeometry(', 'RdlCurveGeometry(', 'RdlPointGeometry(')
SETS = ('LightSet(', 'ShadowSet(', 'LightFilterSet(')
# What a renderer goes by where it is there: not told of as gone.
TELLING = ('UserData("/modo/render_booleans")', 'UserData("/modo/round_edges")', 'UserData("/modo/xpu2/generations")')
# Read as structures are made, not at an edit (scene_delta.WHOLE).
STRUCTURES = 'UserData("/modo/round_edges")'
DENSITY = 'UserData("/modo/xpu2/texture_density")'


class Unclear(Exception):
    """Why the whole scene is to be loaded after all."""


def told(change):
    """Whether a change is told object by object, for a session that takes it so."""
    return bool(change) and change.startswith(HEAD)


def statements(text):
    made, block = [], None
    for piece in START.split(text):
        if block is not None:
            block.append(piece)
        elif piece.startswith('do\n'):
            block = [piece]
        else:
            made.append(piece)
        # (A block may have a line that is written as one of its own: what the copies of a mesh carry.)
        if block is not None and piece.endswith('\nend'):
            made.append('\n'.join(block))
            block = None
    return made + (block or [])


def objects(statement):
    """{an object the statement writes: {attribute: its value, or its list's fingerprint}}."""
    found, owner = {}, None
    for line in statement.split('\n'):
        bare = line.strip()
        if owner is None:
            opened = OPENS.search(line)
            if opened:
                owner = opened.group(1)
                found.setdefault(owner, {})
                continue
            whole = WHOLE_LINE.search(line)
            if whole:
                entries = _entries(whole.group(2))
                if entries is None:
                    raise Unclear('%s is written as nothing known here' % whole.group(1))
                found.setdefault(whole.group(1), {}).update(entries)
            continue
        if bare in ('}', '})'):
            owner = None
            continue
        kept = BINARY.match(line)
        if kept:
            found[owner][kept.group(1)] = ('list', kept.group(2))
            continue
        if not bare or bare.startswith('--'):
            continue
        named = ATTRIBUTE.match(line)
        if not named:
            raise Unclear('%s: a line that is not a value' % owner)
        found[owner][NAME_OF.match(line).group(1)] = line[named.end():].rstrip().rstrip(',')
    if owner is not None:
        raise Unclear('%s has no end' % owner)
    return found


def _connected(value):
    """Whether a value, as it is written, has an object in it: a connection, which stays until it is taken away."""
    return isinstance(value, str) and not _plain(value)


def _raw(named):
    """An object's name as a directive has it: as it is written, where nothing in it is escaped but a quote or a backslash."""
    if named == VARIABLES:
        return '"__SceneVariables__"'      # (as the scene library names it)
    name = QUOTED.search(named).group(0)
    if re.search(r'\\[^"\\]', name):
        raise Unclear('a name written with escapes')
    return name


def _entry(statement):
    """(what is set, the object it is set to, or the rest of its line) of a statement that sets a place in a table or a local."""
    found = ENTRY.match(statement) or LOCAL.match(statement)
    if not found:
        return None
    return found.group(1), found.group(2) or statement[found.end():].split('\n', 1)[0]


def grown(previous, current, sink=None, gone_before=None):
    """(the change, the long lists that go beside it) from the text a session holds to the next. sink: the rdlb.Sink the next one was written
    with. gone_before: {name: object} of what earlier changes took away, brought up to date here. Raises Unclear where the scene is to be loaded
    whole, with the names, if any, that stand for another kind of object than they did."""
    held, ahead = Counter(statements(previous)), []
    for statement in statements(current):
        if held[statement] > 0:
            held[statement] -= 1
            ahead.append((statement, False))
        else:
            ahead.append((statement, True))
    left = [statement for statement, count in held.items() for _ in range(count)]
    fresh = [statement for statement, new in ahead if new]
    before, after = {}, {}
    for those, made in ((left, before), (fresh, after)):
        for statement in those:
            for owner, values in objects(statement).items():
                made.setdefault(owner, {}).update(values)
    said, again = [], set()

    def say(word, named, attribute=''):
        line = '%s%s %s%s\n' % (SAY, word, _raw(named), ' ' + attribute if attribute else '')
        if line not in said:
            said.append(line)

    # What stands where in the tables and locals that the rest goes by: a statement that is as it was still says something else where one of these
    # is another now.
    were, are = ({entry for entry in map(_entry, those) if entry} for those in (left, fresh))
    words = set()
    for place, value in were ^ are:
        words.update(QUOTED.findall(place) or [place])
    # Statements that are gone, by what they were.
    lost = set(before) - set(after)
    for owner in sorted(lost):
        if owner == VARIABLES or owner in TELLING:
            raise Unclear('%s is gone' % owner)
        if owner == DENSITY:
            continue
        if owner in current:
            raise Unclear('%s is named and not written' % owner)
        if 'Geometry(' in owner and not owner.startswith(GEOMETRY):
            raise Unclear('%s is gone' % owner)
        say('gone', owner)
    names = {_raw(owner): owner for owner in after}
    kinds = dict(gone_before or {}, **{_raw(owner): owner for owner in before})
    clash = sorted(name for name, owner in names.items() if kinds.get(name, owner) != owner)
    if clash:
        raise Unclear('%s is of another kind' % clash[0], clash)
    if STRUCTURES in after or STRUCTURES in before:
        raise Unclear('%s changed (read as structures are built)' % STRUCTURES)
    sets_were = {found.group(1) for found in map(SET.match, left) if found}
    sets_are = {found.group(1) for found in map(SET.match, fresh) if found}
    for named in sorted(sets_were):
        if not named.startswith(SETS):
            raise Unclear('%s changed' % named)
        if named in sets_are:
            say('emptied', named)
        elif named not in current:
            say('gone', named)
        else:
            raise Unclear('%s is named and not written' % named)
    for statement in left:
        if statement.startswith(('do\n', 'local ', '--')) or objects(statement) or _entry(statement) or SET.match(statement):
            continue
        row = ROW.match(statement)
        if not row or row.group(1) == 'lights, ' and row.group(2) not in lost:
            raise Unclear('a line that is no value is gone: %s' % statement.split('\n')[0][:120])
        if row.group(2) not in lost:
            say('rows', row.group(2))

    def out_of_the_layer(statement):
        for _, named in IN_BLOCK.findall(statement):
            if named.startswith(GEOMETRY) and named not in lost:
                say('rows', named)

    rows = lambda statement: [line for line in statement.split('\n') if ROWS.match(line)]
    blocks = {}
    for statement in fresh:
        if statement.startswith('do\n'):
            for _, named in IN_BLOCK.findall(statement):
                blocks[named] = rows(statement)
    for statement in left:
        if statement.startswith('do\n'):
            found = [named for _, named in IN_BLOCK.findall(statement)]
            if any(blocks.get(named) != rows(statement) for named in found):
                out_of_the_layer(statement)
    # What an object that stays no longer says of itself, or says by other means.
    lists = []
    for owner, values in after.items():
        was = before.get(owner, {})
        for attribute, value in was.items():
            if attribute not in values or value != values[attribute] and (_connected(value) or _connected(values[attribute])):
                say('unset', owner, attribute)
        lists += [(owner, attribute[1:-1]) for attribute, value in values.items() if isinstance(value, tuple) and was.get(attribute) != value]
    made = []
    for statement, new in ahead:
        if new:
            made.append(statement)
            continue
        mention = any(word in statement for word in words) if words else False
        if statement.startswith('do\n'):
            if mention:
                out_of_the_layer(statement)
                made.append(statement)
        elif OWN.match(statement) or LIGHT.match(statement):
            if mention:
                made.append(statement)
        else:
            entry = None if mention else ENTRY.match(statement)
            if entry and entry.group(2):
                made.append('%s = %s' % entry.groups())
            elif not mention and LOCAL.match(statement) and OPENS.search(statement.split('\n', 1)[0]):
                made.append(LOCAL.match(statement).group(0))
            else:
                made.append(statement)
    # An output that was taken away does not come back by its values alone.
    made += ['%s {\n  ["active"] = true,\n}' % owner for owner in after if owner.startswith('RenderOutput(') and owner not in before and '"active"' not in after[owner]]
    if DENSITY in lost:
        made.append('%s {\n  ["string_values"] = {},\n  ["int_values"] = {},\n}' % DENSITY)
    beside = None
    if lists:
        if sink is None:
            raise Unclear('its lists are not there')
        there = [entry for entry in lists if entry in sink.lists]
        for owner, attribute in set(lists) - set(there):
            text = sink.text_of(owner, attribute)
            if text is None:
                raise Unclear('%s %s could not be read' % (owner, attribute))
            made.append('%s {\n  ["%s"] = %s,\n}' % (owner, attribute, text))
        beside = sink.only(there) if there else None
    if gone_before is not None:
        gone_before.update((_raw(owner), owner) for owner in lost if owner != DENSITY)
        gone_before.update((_raw(named), named) for named in sets_were - sets_are)
        for name in names:
            gone_before.pop(name, None)
    return HEAD + ''.join(said) + '\n'.join(made) + '\n', beside
