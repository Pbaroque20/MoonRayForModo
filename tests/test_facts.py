# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The Diagnostics' sections on a scene (facts): what is read from the scene, what the renderers' own counts say, how it is put in
words, and what is recommended where a limit takes something from the picture. No Modo, Qt or renderer. Its look: tools/check_takes.py."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import advice, facts, light_shares, scene_settings  # noqa: E402

HERE = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]]
QUADS = [[0, 1, 2, 3], [4, 5, 6, 7]]


def mesh(name='box', identity='mesh1', faces=QUADS, **more):
    return dict({'name': name, 'identity': identity, 'vertices': [[0, 0, 0]] * 8, 'faces': faces, 'material': '', 'matrix': HERE}, **more)


def scene(meshes=(), render=None, **more):
    held = {'meshes': list(meshes), 'materials': {'': {}}, 'lights': [], 'environments': [], 'entities': [], 'extra_geometry': [], 'render_settings': render or {}}
    held.update(more)
    return held


def settings(**changed):
    return scene_settings.complete(dict(changed))


def look(section, held, engine='xpu2', count=None, shares=None, stored=None):
    """One section of a scene."""
    found = facts.sections(facts.gather(held, stored or settings()), engine, count, shares)
    return next(one for one in found if one.key == section)


def lines(section):
    return {row.key: row for table in section.tables for row in table.rows}


class Words(unittest.TestCase):
    def test_numbers(self):
        self.assertEqual([facts.number(value) for value in (0, 1234, 99999, 100000, 235041, 1240000, 40300000, 3.2e9)],
                         ['0', '1,234', '99,999', '100 K', '235 K', '1.24 M', '40.3 M', '3.20 B'])

    def test_shares(self):
        self.assertEqual([facts.percent(share) for share in (0.0, -1e-9, 0.0004, 0.001, 0.0917, 0.4137, 1.0)],
                         ['0 %', '0 %', '< 0.1 %', '0.1 %', '9.2 %', '41.4 %', '100.0 %'])

    def test_lengths(self):
        self.assertEqual([facts.length(metres) for metres in (2000, 12.5, 1, 0.35, 0.004)], ['2 km', '12.5 m', '1 m', '35 cm', '4 mm'])

    def test_names(self):
        self.assertEqual(facts.few(['a', 'b']), 'a, b')
        self.assertEqual(facts.few('abcdefg'), 'a, b, c and 4 more')
        self.assertEqual((facts.many(1, 'light'), facts.many(12, 'light')), ('1 light', '12 lights'))


class Bounces(unittest.TestCase):
    def test_a_plain_scene_has_the_four_every_scene_has(self):
        section = look('bounces', scene([mesh()]))
        self.assertEqual([(row.name, row.cells, row.state) for row in section.tables[0].rows],
                         [('Total', ('4', '4'), ''), ('Diffuse', ('2', '2'), ''), ('Glossy', ('2', '2'), ''), ('Mirror / Refraction', ('4', '4'), '')])
        self.assertEqual((section.tables[0].heads, section.notes), (('Limit', 'Default'), ()))

    def test_what_is_in_the_scene_brings_its_own(self):
        held = scene([mesh(material='skin'), mesh('leaf', 'mesh2', material='leaf')],
                     materials={'': {}, 'skin': {'subsurface_amount': .5}, 'leaf': {'presence': .5}, 'worn by nothing': {'presence': .1}},
                     extra_geometry=[{'kind': 'curves', 'identity': 'hair1', 'name': 'hair', 'counts': [4, 4], 'material': ''}],
                     entities=[{'identity': 'fog1', 'name': 'Fog', 'class': 'BaseVolume', 'parameters': {}, 'matrix': HERE}])
        self.assertEqual([row.name for row in look('bounces', held).tables[0].rows],
                         ['Total', 'Diffuse', 'Glossy', 'Mirror / Refraction', 'Volume', 'Hair', 'Presence', 'Subsurface'])
        self.assertEqual(facts.gather(held, settings())['bounces']['through'], ['leaf'])
        # MoonLightIPR takes no limit for hair nor for see-through surfaces from Render Settings.
        self.assertFalse({'hair', 'presence'} & set(lines(look('bounces', held, 'moonlightipr'))))

    def test_a_limit_of_ones_own_is_marked_and_one_out_of_reach_is_said(self):
        rows = lines(look('bounces', scene([mesh()], {'max_depth': 6, 'max_diffuse_depth': 10})))
        self.assertEqual((rows['total'].state, rows['diffuse'].cells, rows['diffuse'].state), ('changed', ('10', '2'), 'changed'))
        self.assertIn('Total ends a path after 6 bounces of any kind', rows['diffuse'].tip)
        self.assertNotIn('Total ends', rows['glossy'].tip)

    def test_presence_at_nothing_makes_what_is_see_through_solid(self):
        # A tester's planets, 2026-12-28: their clouds were solid, with Presence at 0 in the scene's Render Settings.
        held = scene([mesh(material='clouds')], {'max_presence_depth': 0}, materials={'': {}, 'clouds': {'layers': [{'effect': 'dissolve'}]}})
        section = look('bounces', held)
        self.assertEqual((lines(section)['presence'].cells, lines(section)['presence'].state), (('0', '16'), 'cut'))
        self.assertEqual(section.notes, (('See-through surfaces are solid (clouds): Presence is at 0, which lets no ray pass one.', 'cut'),))
        advised = facts.advice(facts.gather(held, settings()), 'xpu2')
        self.assertEqual([one.changes for one in advised], [[('max_presence_depth', 16)]])
        # Measured to cut light off as well, it is said once, with the kit's own limit rather than a step further.
        shares = light_shares.Shares(past={'presence': (.25, .9)})
        self.assertEqual([one.changes for one in facts.advice(facts.gather(held, settings()), 'xpu2', shares)], [[('max_presence_depth', 16)]])
        # Not in a scene with nothing see-through, nor of MoonLightIPR, which has no such limit.
        self.assertFalse(facts.advice(facts.gather(scene([mesh()], {'max_presence_depth': 0}), settings()), 'xpu2'))
        self.assertFalse(facts.advice(facts.gather(held, settings()), 'moonlightipr'))

    def test_what_was_measured_stands_beside_it(self):
        shares = light_shares.Shares(adds={'total': .0917, 'diffuse': .05, 'glossy': .01, 'mirror': 0.0}, past={'total': (.03, .17), 'mirror': (.001, .02)}, seen=.45, direct=.456)
        section = look('bounces', scene([mesh()]), shares=shares)
        rows = lines(section)
        self.assertEqual(section.tables[0].heads, ('Limit', 'Default', 'Adds', 'Cut off'))
        self.assertEqual((rows['total'].cells, rows['total'].state), (('4', '4', '9.2 %', '3.0 %'), 'cut'))
        self.assertEqual((rows['glossy'].cells, rows['glossy'].state), (('2', '2', '1.0 %', ''), ''))
        self.assertEqual((rows['mirror'].cells, rows['mirror'].state), (('4', '4', '0 %', '0.1 %'), ''))
        self.assertIn('Where it is most, 17.0 % of the light there.', rows['total'].tip)
        self.assertEqual(section.notes, (('45.0 % of the picture\'s light is seen directly, 45.6 % comes straight from the lights, and 9.2 % has bounced.', ''),))
        # What a limit cuts off comes with the setting that gives it back.
        advised = facts.advice(facts.gather(scene([mesh()]), settings()), 'xpu2', shares)
        # (Mirror / Refraction went as far as Total let it: it goes on with it.)
        self.assertEqual([one.changes for one in advised], [[('max_depth', 6), ('max_mirror_depth', 6)]])
        self.assertIn('The Total limit (4) cuts off 3.0 % of the picture\'s light, and 17.0 % where it is most.', advised[0].reason)

    def test_a_kinds_limit_is_raised_with_the_total_it_would_run_into(self):
        shares = light_shares.Shares(past={'diffuse': (.05, .1), 'mirror': (.001, .3), 'glossy': (.03, .03), 'total': (.01, .1)})
        advised = facts.advice(facts.gather(scene([mesh()], {'max_diffuse_depth': 3}), settings()), 'moonray', shares)
        # The two that take the most: a little everywhere, before much in one place.
        self.assertEqual([one.changes for one in advised], [[('max_diffuse_depth', 5), ('max_depth', 5)], [('max_glossy_depth', 4)]])


class Geometry(unittest.TestCase):
    def test_what_is_there(self):
        held = scene([mesh(), mesh('ball', 'mesh2', subdivision='catclark', subdivision_level=3), mesh('stone', 'mesh3', instances=[HERE] * 5, instance_ids=list('abcde'))])
        section = look('geometry', held)
        rows = lines(section)
        self.assertEqual([rows[key].cells for key in ('objects', 'placed', 'polygons')], [('3',), ('4',), ('6',)])
        # Two quads: 4 triangles as they are, 5 times over, and each corner a patch of 4 x 4 quads at level 3.
        # Which may be fewer: by default a subdivision surface is cut by its size in the picture.
        self.assertEqual(rows['triangles'].cells, ('up to ' + facts.number(4 + 5 * 4 + 8 * 32),))
        held['render_settings'] = {'displacement_tessellation': 0}
        self.assertEqual(lines(look('geometry', held))['triangles'].cells, ('280',))
        self.assertEqual([(row.name, row.cells) for row in section.tables[1].rows], [('ball', ('3', '256')), ('stone', ('', '20')), ('box', ('', '4'))])
        self.assertEqual((rows['mesh3'].tip, rows['mesh2'].tip), ('2 polygons, placed 5 times.', '2 polygons, Subdivision Level 3.'))
        self.assertFalse(section.notes)

    def test_an_object_of_several_materials_is_one(self):
        rows = lines(look('geometry', scene([mesh(identity='mesh1|True|'), mesh(identity='mesh1|True|Texture')])))
        self.assertEqual((rows['objects'].cells, rows['mesh1'].cells), (('1',), ('', '8')))

    def test_a_limit_that_keeps_the_cage(self):
        # The same tester's planets: their spheres stayed flat-sided, whatever the levels were set to.
        ball = mesh('Earth', 'mesh2', subdivision='catclark', subdivision_level=3)
        for limit, words, reason in ((1, 'Earth keeps the flat sides of the cage: Limit Geometry Resolution is on, at 1.', 'keep the flat sides of their cage (Earth)'),
                                     (4, 'Earth is cut less finely than its Subdivision Level asks: Limit Geometry Resolution is on, at 4.', 'less finely than their level asks (Earth)')):
            held = scene([ball, mesh()], {'enable_max_geometry_resolution': True, 'max_geometry_resolution': limit})
            section = look('geometry', held)
            self.assertEqual(section.notes, ((words, 'cut'),))
            self.assertEqual((lines(section)['mesh2'].state, lines(section)['mesh1'].state), ('cut', ''))
            advised = facts.advice(facts.gather(held, settings()), 'moonlightipr')
            self.assertEqual([one.changes for one in advised], [[('enable_max_geometry_resolution', False)]])
            self.assertIn(reason, advised[0].reason)
        # A limit above what is asked for keeps nothing back.
        self.assertFalse(look('geometry', scene([ball], {'enable_max_geometry_resolution': True, 'max_geometry_resolution': 8})).notes)

    def test_modos_own_geometry_is_said_where_it_was_not_asked_for(self):
        held = scene([mesh(evaluated_geometry=True)])
        self.assertIn('Modo\'s own geometry is rendered', look('geometry', held).notes[0][0])
        self.assertFalse(look('geometry', held, stored=settings(surface=2)).notes)

    def test_hair_and_points(self):
        rows = lines(look('geometry', scene(extra_geometry=[
            {'kind': 'curves', 'identity': 'fur1', 'name': 'fur', 'fur_file': 'x', 'fur_fibres': 120000}, {'kind': 'points', 'identity': 'dust', 'name': 'dust', 'vertices': [[0, 0, 0]] * 7},
            {'kind': 'vdb', 'identity': 'cloud', 'name': 'cloud', 'file': 'C:/clouds/one.vdb'}])))
        self.assertEqual([rows[key].cells for key in ('objects', 'strands', 'points')], [('2',), ('120 K',), ('7',)])
        self.assertEqual(rows['fur1'].cells, ('', '120 K hairs'))

    def test_xpu2s_own_count(self):
        count = facts.counted('235041 235000 0 0 0 4 0 | 109471 109471 /modo/mesh/4 | 384 384 /modo/mesh/0 | 5 5 /modo/other', {'/modo/mesh/4': 'mesh2', '/modo/mesh/0': 'mesh1'})
        self.assertEqual((count.triangles, count.held, count.megabytes, count.by_item), (235041, 235000, 4, {'mesh2': 109471, 'mesh1': 384}))
        section = look('geometry', scene([mesh(), mesh('ball', 'mesh2')]), count=count)
        rows = lines(section)
        self.assertEqual((rows['triangles'].cells, rows['memory'].cells), (('235 K',), ('4 MB',)))
        self.assertEqual([(row.name, row.cells[1]) for row in section.tables[1].rows], [('ball', '109 K'), ('box', '384')])
        for broken in ('', 'words', '1 2 3', '1 2 3 4 5 6 7 | x'):
            self.assertIsNone(facts.counted(broken), broken)

    def test_moonrays_own_count(self):
        log = '''31.0 00:00:25    1.9 GB | Geometry memory                  = 20.02 MB
31.0 00:00:25    1.9 GB | ---------- Geometry Statistics ---------------------------
31.0 00:00:25    1.9 GB | Geometry     Face   Mesh Vertex Curves Curves   Instance
31.0 00:00:25    1.9 GB | Name         Count  Count       Count  CV Count Count
31.0 00:00:25    1.9 GB | ------------ ------ ----------- ------ -------- ---
31.0 00:00:25    1.9 GB | /modo/mesh/0    384         225      0        0   0
31.0 00:00:25    1.9 GB | /modo/mesh/1   3283        8968      0        0   0
31.0 00:00:25    1.9 GB | /modo/extra/fur1      0           0   1200     4800   0
31.0 00:00:25    1.9 GB | ---------- Geometry Statistics Summary -------------------
31.0 00:00:25    1.9 GB | Total Face Count                 = 3667
'''
        count = facts.counted_log(log, {'/modo/mesh/0': 'mesh1', '/modo/mesh/1': 'mesh2'})
        self.assertEqual((count.triangles, count.held, count.curves, count.megabytes, count.by_item), (None, 3667, 1200, 20, {'mesh1': 384, 'mesh2': 3283}))
        # As the renderer's process hands it over.
        self.assertEqual(facts.counted_log(log.replace('\n', '\r\n'), {'/modo/mesh/0': 'mesh1', '/modo/mesh/1': 'mesh2'}), count)
        section = look('geometry', scene([mesh(), mesh('ball', 'mesh2')]), 'moonray', count)
        self.assertEqual((lines(section)['faces'].cells, section.tables[1].heads), (('3,667',), ('Level', 'Faces')))
        # A log whose table has been let go of says nothing.
        self.assertIsNone(facts.counted_log(log[log.index('Name  '):]))
        self.assertIsNone(facts.counted_log(''))


class Lights(unittest.TestCase):
    LAMPS = [{'kind': 'RectLight', 'identity': 'area1', 'name': 'Key', 'intensity': 2.0, 'color': [1, 1, 1]},
             {'kind': 'SphereLight', 'identity': 'point1', 'name': 'Lamp', 'intensity': 1.0, 'color': [1, 1, 1]},
             {'kind': 'SpotLight', 'identity': 'spot1', 'name': 'Off', 'intensity': 0.0, 'color': [1, 1, 1]},
             {'kind': 'SpotLight', 'identity': 'spot2', 'name': 'Black', 'intensity': 1.0, 'color': [0, 0, 0]}]

    def held(self, **more):
        return scene([mesh()], lights=self.LAMPS, environments=[{'name': 'Sky', 'identity': 'environment1', 'intensity': 1.0}],
                     entities=[{'identity': 'rect1', 'name': 'Window', 'class': 'RectLight', 'parameters': {}, 'matrix': HERE},
                               {'identity': 'rect2', 'name': 'Shut', 'class': 'RectLight', 'parameters': {'on': False}, 'matrix': HERE}],
                     _left_out=[['Hidden one', 'hidden', 'light9']], **more)

    def test_what_lights_the_scene_and_what_does_not(self):
        section = look('lights', self.held(), stored=settings(environment=0.0))
        self.assertEqual([(row.name, row.cells) for row in section.tables[0].rows], [('Sky', ('Environment',)), ('Key', ('Area',)), ('Lamp', ('Point',)), ('Window', ('Area',))])
        self.assertEqual((section.tables[1].heads, [(row.name, row.cells[0]) for row in section.tables[1].rows]),
                         (('Left out',), [('Hidden one', 'hidden'), ('Off', 'its radiance is 0'), ('Black', 'its colour is black'), ('Shut', 'switched off')]))

    def test_what_they_cost(self):
        words = lambda **render: look('lights', self.held(render=render), stored=settings(environment=0.0)).notes[0][0]
        self.assertEqual(words(light_samples=2), 'Shadow rays at each point a sample meets: 16 (4 lights, 4 samples of each).')
        self.assertIn('Adaptive', words(light_sampling_mode=1))
        # Of a single light none can be picked.
        one = look('lights', scene([mesh()], lights=self.LAMPS[:1], render={'light_sampling_mode': 1, 'light_samples': 1}), stored=settings(environment=0.0))
        self.assertEqual(one.notes[0][0], 'Shadow rays at each point a sample meets: 1 (1 light, 1 sample of each).')

    def test_what_each_gives(self):
        shares = light_shares.Shares(lights={'environment:0': .1, 'area1': .6, 'point1': .0001, 'rect1': .25}, shining=.05)
        section = look('lights', self.held(), shares=shares, stored=settings(environment=0.0))
        self.assertEqual([(row.name, row.cells[1], row.state) for row in section.tables[0].rows],
                         [('Key', '60.0 %', ''), ('Window', '25.0 %', ''), ('Sky', '10.0 %', ''), ('Lamp', '< 0.1 %', 'quiet'), ('Shining surfaces', '5.0 %', '')])

    def test_a_scene_without_a_light(self):
        self.assertEqual(look('lights', scene([mesh()]), stored=settings(environment=0.0)).notes[0][0], 'No light is in this scene but what shines by itself.')
        held = scene([mesh()], _left_out=[['Key', 'hidden', 'light9']])
        self.assertEqual(look('lights', held, stored=settings(environment=0.0)).notes[0], ('Every light of this scene is left out.', 'cut'))

    def test_a_long_list_is_cut_short(self):
        many = [dict(self.LAMPS[0], identity='area%d' % index, name='Lamp %d' % index) for index in range(40)]
        rows = look('lights', scene([mesh()], lights=many), stored=settings(environment=0.0)).tables[0].rows
        self.assertEqual((len(rows), rows[-1].name), (facts.LISTED + 1, '28 more'))


class Volumes(unittest.TestCase):
    FOG = {'identity': 'fog1', 'name': 'Mist', 'class': 'FogVolume', 'parameters': {}, 'matrix': HERE}

    def test_none(self):
        section = look('volumes', scene([mesh()]))
        self.assertEqual((section.tables, section.notes), ((), (('No fog, cloud or other volume is in this scene.', ''),)))

    def test_what_is_there_and_its_settings(self):
        held = scene([mesh()], {'volume_quality': .25, 'volume_indirect_samples': 2}, entities=[self.FOG],
                     extra_geometry=[{'kind': 'vdb', 'identity': 'smoke', 'name': 'Smoke', 'file': 'C:/smoke/smoke.0001.vdb'}])
        section = look('volumes', held)
        rows = lines(section)
        self.assertEqual([(row.name, row.cells) for row in section.tables[0].rows], [('Mist', ('dwFog',)), ('Smoke', ('VDB',))])
        self.assertIn(' x ', rows['volume:0'].tip)
        self.assertEqual(rows['volume:1'].tip, 'smoke.0001.vdb')
        self.assertEqual(section.tables[1].heads, ('Set to', 'Default'))
        # The three that matter most are always listed; any other where it is not as the kit ships it.
        self.assertEqual([(row.key, row.cells, row.state) for row in section.tables[1].rows],
                         [('volume_quality', ('0.25', '0.5'), 'changed'), ('volume_shadow_quality', ('1', '1'), ''), ('volume_illumination_samples', ('4', '4'), ''),
                          ('volume_indirect_samples', ('2', '0'), 'changed')])

    def test_modos_own_fog(self):
        # A light's fog and the environment's come as shapes that hold them: they are volumes, and no objects of the scene.
        corners = [[0, 0, 0], [2, 0, 0], [2, 3, 0], [0, 3, 4]]
        twice = [[2, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [5, 0, 0, 1]]
        held = scene([mesh(), mesh('Lamp Fog', 'modo_volumetrics:lamp', vertices=corners, matrix=twice, volumetric=True, source_item='lamp'),
                      mesh('Air', 'modo_volumetrics:', vertices=corners, volumetric=True, source_item=None)])
        rows = lines(look('volumes', held))
        self.assertEqual([(rows[key].name, rows[key].cells) for key in ('volume:0', 'volume:1')], [('Lamp Fog', ('Fog of a light',)), ('Air', ('Environment fog',))])
        self.assertEqual((rows['volume:0'].tip, rows['volume:1'].tip), ('4 m x 3 m x 4 m', '2 m x 3 m x 4 m'))
        self.assertEqual(lines(look('geometry', held))['objects'].cells, ('1',))

    def test_no_light_falls_on_them(self):
        held = scene([mesh()], {'volume_illumination_samples': 0}, entities=[self.FOG])
        self.assertEqual(look('volumes', held).notes[0][1], 'cut')
        self.assertEqual([one.changes for one in facts.advice(facts.gather(held, settings()))], [[('volume_illumination_samples', 4)]])

    def test_what_they_add_and_what_their_limit_cuts_off(self):
        held = scene([mesh()], entities=[self.FOG])
        said = lambda past: look('volumes', held, shares=light_shares.Shares(adds={'volume': .3}, past={'volume': past}, volumes=.3)).notes
        self.assertEqual(said((.001, .01)), (('30.0 % of the picture\'s light comes by way of a volume.', ''),))
        self.assertEqual(said((.08, .3)), (('30.0 % of the picture\'s light comes by way of a volume. The Volume bounce limit (1) cuts 8.0 % off.', 'cut'),))


class Panes(unittest.TestCase):
    def test_every_section_and_what_is_recommended_has_its_pane(self):
        held = scene([mesh(material='clouds', subdivision='catclark', subdivision_level=3)],
                     {'max_presence_depth': 0, 'volume_illumination_samples': 0, 'enable_max_geometry_resolution': True, 'max_geometry_resolution': 1},
                     materials={'': {}, 'clouds': {'layers': [{'effect': 'dissolve'}]}}, entities=[Volumes.FOG])
        gathered = facts.gather(held, settings())
        self.assertEqual([section.key for section in facts.sections(gathered, 'xpu2')], [key for pane in advice.PANES.values() for key in pane if key != 'samples'])
        found = facts.advice(gathered, 'xpu2', light_shares.Shares(past={'total': (.05, .1)}))
        self.assertEqual([(one.changes[0][0], one.about) for one in advice.of('samples', found)], [('max_presence_depth', 'bounces'), ('max_depth', 'bounces')])
        self.assertEqual([(one.changes[0][0], one.about) for one in advice.of('scene', found)],
                         [('enable_max_geometry_resolution', 'geometry'), ('volume_illumination_samples', 'volumes')])


class Items(unittest.TestCase):
    """A line that names an item of the scene knows it, for a click to select it in Modo (the user, 2026-12-29); no other line does."""

    def named(self, section, held, **more):
        return {row.name: row.item for table in look(section, held, **more).tables for row in table.rows if row.item}

    def test_objects(self):
        held = scene([mesh('Table', 'mesh1|False|Texture', material='wood'), mesh('Table', 'mesh1|False|Other', material='steel'), mesh('Pipe', 'mesh2|tube|a', source_item='mesh2')],
                     extra_geometry=[{'kind': 'curves', 'identity': 'mesh3|curves|', 'source_item': 'mesh3', 'name': 'Rug', 'counts': [4] * 90}])
        self.assertEqual(self.named('geometry', held), {'Table': 'mesh1', 'Pipe': 'mesh2', 'Rug': 'mesh3'})

    def test_lights_and_those_left_out(self):
        held = Lights().held(production={'objects': {'mesh1': {'mesh_light': True}}})
        self.assertEqual(self.named('lights', held), {'Sky': 'environment1', 'Key': 'area1', 'Lamp': 'point1', 'Window': 'rect1', 'box': 'mesh1',
                                                      'Hidden one': 'light9', 'Off': 'spot1', 'Black': 'spot2', 'Shut': 'rect2'})
        # The fill light is a render setting, and what stands for several lights or for none is no item either.
        many = scene([mesh()], lights=[dict(Lights.LAMPS[0], identity='area%d' % index, name='Lamp %d' % index) for index in range(40)])
        shares = light_shares.Shares(lights={'fill': .9}, shining=.05, others=.01)
        self.assertEqual([row.name for row in look('lights', many, shares=shares, stored=settings(environment=.5)).tables[0].rows if not row.item],
                         ['Uniform Fill Light', '29 more', 'Lights not told apart', 'Shining surfaces'])

    def test_volumes(self):
        corners = [[0, 0, 0], [2, 0, 0], [2, 3, 0], [0, 3, 4]]
        held = scene([mesh('Lamp Fog', 'modo_volumetrics:lamp', vertices=corners, volumetric=True, source_item='lamp'),
                      mesh('Air', 'modo_volumetrics:envMaterial1', vertices=corners, volumetric=True, source_item=None)], entities=[Volumes.FOG],
                     extra_geometry=[{'kind': 'vdb', 'identity': 'smoke|vdb', 'source_item': 'smoke', 'name': 'Smoke', 'file': 'C:/smoke/smoke.0001.vdb'},
                                     {'kind': 'vdb', 'identity': 'modo_particles:sprite|dust', 'source_item': 'dust', 'name': 'Dust', 'file': ''}])
        self.assertEqual(self.named('volumes', held), {'Lamp Fog': 'lamp', 'Air': 'envMaterial1', 'Mist': 'fog1', 'Smoke': 'smoke', 'Dust': 'dust'})

    def test_a_setting_is_none(self):
        held = scene([mesh()], entities=[Volumes.FOG])
        self.assertEqual(self.named('bounces', held), {})
        self.assertEqual(self.named('volumes', held), {'Mist': 'fog1'})


class LeftOut(unittest.TestCase):
    """The lights a scene leaves out are noted for the Diagnostics alone: nothing that asks whether a scene is another one sees them."""

    def test_they_are_no_part_of_what_a_scene_is(self):
        from moonray_modo import camera_text, incremental, recovery
        self.assertIn('_left_out', camera_text.OF_THE_RENDER)
        self.assertIn('_left_out', incremental.NAMES_ONLY)
        self.assertIn('_left_out', recovery.APART)
        kit = Path(facts.__file__).parent
        self.assertIn("'compositor','_left_out')", (kit / 'panel.py').read_text(encoding='utf-8'))
        self.assertIn("'_notices_again','_left_out','production'", (kit / 'assets.py').read_text(encoding='utf-8'))
        host = (kit / 'host.py').read_text(encoding='utf-8')
        self.assertIn("left_out=result['_left_out']=[]", host)
        self.assertEqual((host.count('left_out.append([item.name,'), host.count(',item.id])\n            continue')), (3, 3))


class InTheWindow(unittest.TestCase):
    def test_a_name_in_angle_brackets_is_read_out_whole(self):
        # (glTF files call their lights <root>_1, and the line below the picture is formatted text.)
        self.assertIn('html.escape(told)', (Path(facts.__file__).parent / 'panel.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
