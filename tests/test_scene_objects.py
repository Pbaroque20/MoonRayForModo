# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A light, a mesh or a material added to a scene or taken from it told to XPU2 as that alone (scene_objects.py, text_numbers.py): what the
change makes of the scene that is loaded is the scene its whole text makes. The model of a loaded scene here takes our own texts as the real one
does (xpu2/interactive/scene_objects_check.cc holds the two against each other with the scene library itself)."""
import re
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import rdla, rdlb, scene_delta, scene_objects, text_numbers  # noqa: E402
from test_scene_moves import at, scene  # noqa: E402
from test_edits_at_once import quad  # noqa: E402
from test_bucket_settings import persistent_session  # noqa: E402

LAYER = re.compile(r'^\s*assign\((\w+), ("[^"]*"), ("[^"]*"), ("[^"]*")\)$', re.M)
INTO = re.compile(r'table\.insert\(geometries, ([^\n]+)\)$', re.M)


class Loaded:
    """What each object is given, what is in the sets, and the rows of the layer."""

    def __init__(self):
        self.values, self.sets, self.rows = {}, {}, {}

    def read(self, text, lists=None):
        """lists: those that came beside a change; None where all of the text's are there."""
        for line in text.split('\n'):
            if line.startswith(scene_objects.SAY):
                what, *names = line[len(scene_objects.SAY):].split(' ', 1)[0], *re.findall(r'"(?:\\.|[^"\\])*"', line)
                owner = next(held for held in self.values if (names[0] in held if held != 'SceneVariables' else names[0] == '"__SceneVariables__"'))
                if what == 'gone':
                    self.values[owner] = {'"active"': 'false'} if owner.startswith('RenderOutput(') else {}
                    self.sets.pop(owner, None)
                elif what == 'unset':
                    self.values[owner].pop(names[1], None)
                elif what == 'emptied':
                    self.sets[next(held for held in self.sets if names[0] in held)] = set()
                if what in ('gone', 'rows'):
                    self.rows = {key: row for key, row in self.rows.items() if key[0] != owner}
                    for held in self.sets.values():
                        held.discard(owner)
        tables, places, lights = {}, {}, []
        for statement in scene_objects.statements(text):
            for owner, values in scene_objects.objects(statement).items():
                held = self.values.setdefault(owner, {})
                for attribute, value in values.items():
                    if isinstance(value, tuple) and lists is not None and (owner, attribute[1:-1]) not in lists:
                        assert held.get(attribute) == value, (owner, attribute)
                    held[attribute] = value
            entry = scene_objects._entry(statement)
            if entry and entry[1].endswith(')'):
                if '[' in entry[0]:
                    name, key = entry[0].split('[', 1)
                    tables.setdefault(name, {})[key[:-1]] = entry[1]
                self.values.setdefault(entry[1], {})
            if statement.startswith('table.insert(lights, '):
                lights.append(scene_objects.OBJECT.search(statement).group(0))
            filled = scene_objects.SET.match(statement)
            if filled:
                inside = statement[filled.end():]
                self.sets.setdefault(filled.group(1), set()).update(lights if inside.startswith('lights') else scene_objects.OBJECT.findall(inside))
            places.update(scene_objects.IN_BLOCK.findall(statement))
            for name in INTO.findall(statement):
                self.sets.setdefault('GeometrySet("/modo/geometrySet")', set()).add(places.get(name, name))
            if statement.startswith('do\n'):
                for name, part, tag, owner in LAYER.findall(statement):
                    row = [tables.get('materials', {}).get(tag), tables.get('objectLightSets', {}).get(owner) or tables.get('materialLightSets', {}).get(tag)]
                    row += [tables.get(table, {}).get(tag) for table in ('displacements', 'volumes')]
                    self.rows[(places[name], part)] = tuple(row)
        return self

    def same_as(self, case, fresh, said):
        for owner, values in fresh.values.items():
            held = dict(self.values.get(owner) or {})
            if held.get('"active"') == 'true':
                held.pop('"active"')
            case.assertEqual(held, values, (said, owner))
        for owner in set(self.values) - set(fresh.values):
            case.assertIn(self.values[owner], ({}, {'"active"': 'false'}), (said, owner))
        case.assertEqual({owner: held for owner, held in self.sets.items() if held or owner in fresh.sets}, fresh.sets, said)
        case.assertEqual(self.rows, fresh.rows, said)


def light(name, x, **more):
    return dict({'identity': name, 'name': name, 'kind': 'RectLight', 'matrix': at(x, 2), 'color': [1, 1, 1], 'intensity': 2.0, 'width': 1.0, 'height': 1.0}, **more)


def mesh(name, x, **more):
    return dict(quad(x), identity=name, name=name, matrix=at(x), **more)


class Told(unittest.TestCase):
    def setUp(self):
        text_numbers._held.clear()

    def written(self, held):
        with rdlb.collecting() as sink:
            return rdla.scene_text(dict(held, _numbers='scene 1'), 640, 360), sink

    def follow(self, *scenes, whole=()):
        """Each scene told as a change to the one before it, as a session has it: the change of each."""
        text, _ = self.written(scenes[0])
        loaded, gone, changes = Loaded().read(text), {}, []
        for index, held in enumerate(scenes[1:], 1):
            for again in (False, True):
                now, sink = self.written(held)
                why, clashing = [], []
                change, beside = scene_delta.change(text, now, sink, True, why=why, booleans=True, grown=gone, clashing=clashing)
                if again or not clashing or not text_numbers.anew({'_numbers': 'scene 1'}, clashing):
                    break
            if change is None:
                self.assertIn(index, whole, why)
                loaded, gone = Loaded().read(now), {}
            else:
                self.assertNotIn(index, whole)
                # (The lists that went beside it: a scene of them alone.)
                sent = {key for key in sink.lists if beside is not None and self.has(beside, sink, key)}
                loaded.read(change, sent)
                loaded.same_as(self, Loaded().read(now), 'step %d' % index)
            changes.append(change)
            text = now
        return changes

    @staticmethod
    def has(beside, sink, key):
        klass, name, kind, encoded = sink.lists[key]
        data = bytes(beside)
        return name.encode('utf-8') in data and bytes(encoded) in data

    def test_lights_come_and_go(self):
        base = scene()
        more = dict(base, lights=base['lights'] + [light('light2', 1.0)])
        added, taken, back, none, all_of_them = self.follow(base, more, base, more, dict(base, lights=[], entities=[]), more)
        self.assertTrue(scene_objects.told(added))
        self.assertIn('--! gone "/modo/entity/lamp"', none)
        self.assertIn('RectLight("/modo/light/light2") {', added)
        self.assertNotIn('RdlMeshGeometry(', added)
        self.assertIn('--! gone "/modo/light/light2"', taken)
        self.assertNotIn('RdlMeshGeometry(', back)

    def test_meshes_come_and_go(self):
        base = scene()
        more = dict(base, meshes=[mesh('a', 4.0)] + base['meshes'])
        added, taken, both = self.follow(base, more, base, dict(more, meshes=more['meshes'][:2] + [mesh('b', 6.0)]))
        # The first in the list, and yet no other has another name for it.
        self.assertEqual(set(re.findall(r'RdlMeshGeometry\("([^"]*)"\) \{', added)), {'/modo/mesh/2'})
        self.assertIn('--! gone "/modo/mesh/2"', taken)
        self.assertIn('--! gone "/modo/mesh/1"', both)
        self.assertEqual(set(re.findall(r'RdlMeshGeometry\("([^"]*)"\) \{', both)), {'/modo/mesh/2', '/modo/mesh/3'})

    def test_a_mesh_changed_in_its_faces(self):
        base = scene()
        first = base['meshes'][0]
        other = dict(base, meshes=[dict(first, vertices=first['vertices'] + [[0.5, 2.0, 0.0]], faces=[list(face) for face in first['faces']] + [[0, 1, 4]],
                                        uvs=list(first['uvs']) + [[0.0, 0.0], [1.0, 0.0], [0.5, 1.0]])] + base['meshes'][1:])
        change, back = self.follow(base, other, base)
        self.assertTrue(scene_objects.told(change))
        self.assertEqual(set(re.findall(r'RdlMeshGeometry\("([^"]*)"\) \{', change)), {'/modo/mesh/0'})

    def test_an_instance_takes_its_mesh_out_of_the_set(self):
        base = scene()
        first = base['meshes'][0]
        copied = dict(base, meshes=[dict(first, instances=[first['matrix'], at(5.0)], instance_ids=['mesh000', 'inst1'])] + base['meshes'][1:])
        change, back = self.follow(base, copied, base)
        self.assertIn('--! rows "/modo/mesh/0"', change)
        self.assertIn('--! gone "/modo/instances/0"', back)

    def test_materials(self):
        base = scene(materials={'stone': {'color': [0.4, 0.4, 0.4], 'roughness': 0.8, 'metallic': 0}})
        paint = {'color': [0.8, 0.1, 0.1], 'roughness': 0.3, 'metallic': 0}
        worn = dict(base, materials=dict(base['materials'], paint=paint), meshes=[dict(base['meshes'][0], material='paint')] + base['meshes'][1:])
        coated = dict(worn, materials=dict(worn['materials'], paint=dict(paint, shader='DwaBaseMaterial', subsurface=0.0)))
        added, otherwise, back = self.follow(base, worn, coated, base)
        # Before the other in its place among the materials, and yet that one has its own number still.
        self.assertIn('materials["paint"] = UsdPreviewSurface("/modo/material/2") {', added)
        self.assertIn('materials["stone"] = UsdPreviewSurface("/modo/material/1")\n', added)
        # Another kind of material under the same tag has another number: a name stands for one kind of object while the scene is loaded.
        self.assertIn('materials["paint"] = DwaBaseMaterial("/modo/material/3") {', otherwise)
        self.assertIn('--! gone "/modo/material/2"', otherwise)
        self.assertIn('--! rows "/modo/mesh/0"', otherwise)

    def test_what_a_light_is_linked_to(self):
        base = dict(scene(), production={'objects': {'mesh000': {'link_enabled': True, 'lights': ['light1']}}, 'lights': {}})
        both = dict(base, lights=base['lights'] + [light('light2', 1.0)],
                    production={'objects': {'mesh000': {'link_enabled': True, 'lights': ['light1', 'light2']}}, 'lights': {}})
        added, taken = self.follow(base, both, base)
        self.assertIn('--! emptied "/modo/links/mesh000"', added)
        self.assertIn('--! emptied "/modo/links/mesh000"', taken)
        # Linked for the first time, by a mesh whose own lines are the same: its row says so.
        change, back = self.follow(scene(), base, scene())
        self.assertIn('--! rows "/modo/mesh/0"', change)

    def test_what_a_statement_is(self):
        # What the copies of a mesh carry is written in the middle of their block, as a line of its own.
        block = 'do\n  geometry = RdlMeshGeometry("a") {\n    ["x"] = 1,\n  }\nUserData("u") {\n  ["y"] = 2,\n}\n  assign(geometry, "", "", "o")\nend'
        self.assertEqual(scene_objects.statements('local a\n%s\nMap("m") { ["z"] = 3 }' % block), ['local a', block, 'Map("m") { ["z"] = 3 }'])
        self.assertEqual(scene_objects.objects(block), {'RdlMeshGeometry("a")': {'"x"': '1'}, 'UserData("u")': {'"y"': '2'}})
        # What goes on with the row before it is a part of that one.
        row = 'table.insert(assignments, {Box("b"), "", lightSet})\nif sets["b"] then table.insert(assignments[#assignments], sets["b"]) end'
        self.assertEqual(scene_objects.statements(row + '\nlocal b'), [row, 'local b'])

    def test_what_is_loaded_whole(self):
        base = scene()
        # Another light under the name of one that was there.
        self.follow(base, dict(base, lights=[dict(base['lights'][0], kind='RectLight', width=1.0, height=1.0)]), whole=(1,))
        with self.assertRaises(scene_objects.Unclear):
            scene_objects.grown('UserData("/modo/round_edges") {\n  ["a"] = 1,\n}\n', '\n')

    def test_a_session_that_takes_none_told_so(self):
        base = scene()
        before, _ = self.written(base)
        now, sink = self.written(dict(base, lights=base['lights'] + [light('light2', 1.0)]))
        why = []
        self.assertEqual(scene_delta.change(before, now, sink, True, why=why), (None, None))
        self.assertRegex(why[0], 'lines, the one before')


class Sent(unittest.TestCase):
    CHANGE = scene_objects.HEAD + 'RectLight("a") {\n}\n'

    def state(self, *takes, **more):
        written = self.written = []

        def write(request, suffix, text, payload=None):
            written.append((suffix, text))
            return 'modo-memory:' + suffix
        applied = {'id': 2, 'text': 'one'}
        request = {'id': 3, 'text': 'two', 'prepared': {'base': applied, 'delta': self.CHANGE, 'full_bytes': b'two', 'delta_bytes': self.CHANGE.encode()}}
        return SimpleNamespace(**dict(dict(latest=request, sent=None, applied=applied, _write_scene=write, root=Path('.'), scene_memory=True, command_channel=Mock(),
                                           status=Mock(), output=Mock(), closed=False, stopping=False, xpu2_active=True, _takes=frozenset(takes)), **more))

    def test_to_a_renderer_that_takes_it(self):
        session = persistent_session()
        for takes, more, mode in ((('lists', 'cuts', 'objects'), {}, 'delta'), (('lists', 'cuts'), {}, 'full'), (('lists', 'objects'), {'xpu2_active': False}, 'full')):
            state = self.state(*takes, **more)
            state.gone = {'"a"': 'RectLight("a")'}
            session._dispatch(state)
            self.assertIn('\n%s\n' % mode, state.command_channel.send.call_args[0][0], takes)
            self.assertEqual(self.written[0][0], mode)
            # Of a scene loaded whole nothing is gone.
            self.assertEqual('gone' in vars(state), mode == 'delta')

    def test_what_it_could_not_make_goes_whole(self):
        session = persistent_session()
        state = self.state('lists', 'cuts', 'objects')
        session._dispatch(state)
        state.partial, state.process = '', Mock()
        state.process.readAllStandardOutput.return_value.data.return_value = b'@@MODO_SESSION WHOLE 3\n'
        state._dispatch = lambda: session._dispatch(state)
        session._read(state)
        self.assertEqual([suffix for suffix, _ in self.written], ['delta', 'full'])
        self.assertIn('3\nfull\n', state.command_channel.send.call_args[0][0])
        self.assertIs(state.sent, state.latest)
        source = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        given_up = source[source.index('scene.apply(delta);'):][:900]
        self.assertLess(given_up.index('if (!scene.byObjects) throw;'), given_up.index('event("WHOLE", id);'))

    def test_the_words_are_the_renderers(self):
        header = (ROOT / 'xpu2/interactive/scene_objects.h').read_text(encoding='utf-8')
        self.assertIn('HEAD = "%s";' % scene_objects.HEAD.replace('\n', '\\n'), header)
        self.assertIn('SAY = "%s";' % scene_objects.SAY, header)
        for word in scene_objects.WORDS:
            self.assertIn('what == "%s"' % word, header)


class Pieces(unittest.TestCase):
    def test_a_piece_of_a_mesh_goes_by_its_part(self):
        # What a plan had of a mesh is taken over by its name (cpu_scene.h, prepare), and kept on the disk by a key with its pieces in it. With
        # the number of its row in the layer in them, one layer of the Shader Tree switched off had 75 of a car's 135 meshes made anew, 3.7 s:
        # the rows of the mesh it was on go to the end of the layer, and all after them move up.
        source = (ROOT / 'xpu2/interactive/cpu_scene.h').read_text(encoding='utf-8')
        at = source.index('inline std::vector<Piece> meshPieces(')
        pieces = source[at:source.index('return out;\n}', at)]
        self.assertIn('const auto named=[&layer](int row){return "#"+layer.lookupGeomAndPart(row).second;};', pieces)
        self.assertEqual(pieces.count('out.push_back({a,named(a),'), 2)
        self.assertNotIn('to_string', pieces)
        self.assertIn('displacementKey+=p.suffix+":"+ds->getName()+";";', source)

    def test_a_mesh_the_edit_did_not_reach_is_not_read_again(self):
        # Half of the plan at each step of a cutter pulled through a model of 30 parts: which buffers each part's attributes have, and its
        # faces by the rows of their materials. The plan before has them, where nothing of the mesh changed and its parts have those rows still.
        source = (ROOT / 'xpu2/interactive/cpu_scene.h').read_text(encoding='utf-8')
        at = source.index('inline std::shared_ptr<const GeometryRead> geometryRead(')
        read = source[at:source.index('return read;}', at)]
        self.assertLess(read.index('if(before&&before->rows==rows)return nullptr;'), read.index('signature(o,frame)'))
        self.assertIn('rows.push_back(layer.getAssignmentId(&geom,part));', read)
        at = source.index('auto& ownRead=plan->geometryReads[o.getName()];')
        taken = source[at:source.index('need(!pieces.empty()', at)]
        self.assertIn('if(edited&&(sameScene||!edited->affected.count(ri::objectId(o.getName())))){', taken)
        self.assertNotIn('signature(o,frame)', source[at:source.index('tessellations.clear();', at)])


class Numbered(unittest.TestCase):
    def setUp(self):
        text_numbers._held.clear()

    def test_each_keeps_its_own(self):
        preview = {'_numbers': 'scene 1'}
        self.assertEqual(text_numbers.given(preview, 'meshes', 'abc'), [0, 1, 2])
        self.assertEqual(text_numbers.given(preview, 'meshes', 'xbca'), [3, 1, 2, 0])
        self.assertEqual(text_numbers.given(preview, 'meshes', ['b', 'b', 'b']), [1, 4, 5])      # (a mesh written in pieces)
        self.assertEqual(text_numbers.given(preview, 'materials', 'abc'), [0, 1, 2])
        self.assertEqual(text_numbers.given({'_numbers': 'scene 2'}, 'meshes', 'xb'), [0, 1])
        # A render, an export: by their places.
        self.assertEqual(text_numbers.given({}, 'meshes', 'xbca'), [0, 1, 2, 3])

    def test_a_material_named_anew(self):
        preview = {'_numbers': 'scene 1'}
        text_numbers.of_materials(preview, ['', 'glass', 'paint'])
        for name, number in (('"/modo/material/2"', 2), ('"/modo/material/2/sss_mix"', 2), ('"/modo/graph/2/7"', 2), ('"/modo/graph/1002003/0"', 2),
                             ('"/modo/graph/%d/0"' % (1000000000 + 2 * rdla.NATIVE_SPAN + 5), 2), ('"/modo/graph/900000002/1"', 2),
                             ('"/modo/native/stack/1002000"', 2), ('"/modo/displacement/shader/2"', 2), ('"/modo/absorption/map/2"', 2),
                             ('"/modo/mesh/2"', None), ('"/modo/light/light2"', None)):
            self.assertEqual(text_numbers.material_number(name), number, name)
        self.assertFalse(text_numbers.anew(preview, ['"/modo/graph/2/7"', '"/modo/light/light2"']))
        self.assertTrue(text_numbers.anew(preview, ['"/modo/graph/2/7"', '"/modo/material/2"']))
        self.assertEqual(text_numbers.of_materials(preview, ['', 'glass', 'paint', 'new']), [0, 1, 3, 4])


if __name__ == '__main__':
    unittest.main()
