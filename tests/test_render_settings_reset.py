# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Reset Render Settings, the button at the top of the Render item's form: what a scene's settings are after it
(scene_settings.reset), and what it does to the Render item's channels, their keys and links (properties)."""
import copy
import json
import sys
import types
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))

from moonray_modo import properties, render_channels, scene_settings  # noqa: E402

SHOWN = [e for e in scene_settings.FIELDS if e['path'] and e['key'] not in scene_settings.NOT_IN_FORM]
# What a tester's scenes kept of the settings a kit up to 0.6.5.2 had read wrong beside Octane and Cycles.
MISREAD = {'render': {'bsdf_samples': 16, 'volume_quality': 1.0, 'pixel_filter_width': 0.1, 'max_geometry_resolution': 1},
           'moonlightipr': {'render_samples': 1}, 'subdivision_level': 1}


def another(entry):
    """A value of a setting that is not the one a new scene has."""
    now = scene_settings.get(scene_settings.complete({}), entry)
    kind = render_channels.kind(entry)
    if kind == 'boolean':
        return not now
    if kind == 'string':
        return 'another'
    if kind == 'color':
        return [0.25, 0.5, 0.75]
    if entry['choices']:
        return (now + 1) % len(entry['choices'])
    return next(value for value in ((now or 0) + 1, entry['low'], entry['high']) if value != now and entry['low'] <= value <= entry['high'])


def stored_with(entry, value, stored=None):
    stored = {} if stored is None else stored
    scene_settings.put(stored, entry, value)
    return stored


class Settings(unittest.TestCase):
    def setUp(self):
        patch = mock.patch('moonray_modo.display_memory.remembered', return_value={})
        patch.start()
        self.addCleanup(patch.stop)

    def test_every_setting_the_form_shows_is_as_in_a_new_scene(self):
        new = scene_settings.complete({})
        everything = {}
        for entry in SHOWN:
            stored = stored_with(entry, another(entry))
            self.assertNotEqual(scene_settings.get(scene_settings.complete(stored), entry), scene_settings.get(new, entry), entry['key'])
            self.assertEqual(scene_settings.reset(stored), {}, entry['key'])
            stored_with(entry, another(entry), everything)
        self.assertEqual(scene_settings.complete(scene_settings.reset(everything)), new)

    def test_settings_read_wrong_before_0653(self):
        self.assertEqual(scene_settings.reset(MISREAD), {})

    def test_what_has_a_window_of_its_own_stays(self):
        kept = {'production': {'emitters': ['a']}, 'compositor': {'nodes': [1]}, 'camera_sequence': [{'camera': 'a'}], 'scene_variables': {'fps': 25},
                'animation_output': {'folder': 'x'}, 'asset_settings': {'a': 1}}
        stored = dict(copy.deepcopy(kept), **copy.deepcopy(MISREAD))
        stored['moonlightipr'].update(texture_sizes={'wood.png': 4096}, texture_default=2048)
        given = copy.deepcopy(stored)
        self.assertEqual(scene_settings.reset(stored), dict(kept, moonlightipr={'texture_sizes': {'wood.png': 4096}, 'texture_default': 2048}))
        # And what it was given is as it was.
        self.assertEqual(stored, given)

    def test_outputs_ticked_in_the_form_and_the_scenes_own(self):
        # PBR Validity is ticked in the preferences: it stays.
        self.assertEqual(scene_settings.reset({'aovs': ['depth', 'pbr_validity']}), {'aovs': ['alpha', 'pbr_validity']})
        self.assertEqual(scene_settings.reset({'aovs': ['alpha']}), {})
        self.assertEqual(scene_settings.reset({'aovs': []}), {})
        own = {'name': 'key', 'kind': 'lpe', 'expression': "C.*<L.'key'>"}
        entry = {key: next(e for e in SHOWN if e['key'] == key) for key in ('aov_crypto_object', 'aov_crypto_material')}
        stored = stored_with(entry['aov_crypto_material'], True, {'custom_aovs': [own]})
        left = scene_settings.reset(stored)
        self.assertIn((own['name'], own['expression']), [(each['name'], each['expression']) for each in left['custom_aovs']])
        self.assertTrue(scene_settings.get(left, entry['aov_crypto_object']))
        self.assertFalse(scene_settings.get(left, entry['aov_crypto_material']))
        self.assertEqual(scene_settings.reset(left), left)

    def test_the_dicing_camera_and_the_imports_mark_go(self):
        self.assertEqual(scene_settings.reset({'dicing_camera': 'camera012', 'modo_environment_left_out': True, 'modo_environment': False}), {})

    def test_nothing_set_nothing_to_do(self):
        self.assertEqual(scene_settings.reset({}), {})


class Render(unittest.TestCase):
    """A Render item with the kit's channels: (value, how many keys, how many links) of each."""
    id = 'polyRender010'

    def setUp(self):
        self.tag, self.ran, self.written = {}, [], []
        self.names, self.held = [], {}
        for e in render_channels.entries():
            name, value = render_channels.channel(e), render_channels.defaults()[e['key']]
            for part, number in ([('.' + p, n) for p, n in zip('RGB', value)] if render_channels.kind(e) == 'color' else [('', value)]):
                self.names.append(name + part)
                self.held[name + part] = ['' if render_channels.kind(e) == 'string' else number, 0, 0]
        self.fresh = copy.deepcopy(self.held)
        self.internalItem = self
        at = lambda index: self.held[self.names[index]]    # noqa: E731

        def envelope(item, index):
            if not at(index)[1]:
                raise LookupError('no keys')
            return object()
        read = types.SimpleNamespace(Integer=lambda item, index: int(at(index)[0]), Double=lambda item, index: float(at(index)[0]),
                                     String=lambda item, index: at(index)[0], Envelope=envelope)
        host = types.ModuleType('lx')
        host.symbol = types.SimpleNamespace(s_ACTIONLAYER_EDIT='edit', sGRAPH_CHANLINKS='chanLinks')
        host.service = types.SimpleNamespace(Selection=lambda: types.SimpleNamespace(GetTime=lambda: 0.0))
        host.object = types.SimpleNamespace(
            Scene=lambda scene: types.SimpleNamespace(Channels=lambda layer, time: None, GraphLookup=lambda name: None),
            ChannelRead=lambda channels: read, ChannelGraph=lambda graph: types.SimpleNamespace(RevCount=lambda item, index: at(index)[2]))
        host.eval = self.run_command
        patches = [mock.patch.dict(sys.modules, {'lx': host}), mock.patch.object(properties, 'read', lambda item: copy.deepcopy(self.tag)),
                   mock.patch.object(properties, 'write', lambda item, values: self.written.append(values)),
                   mock.patch.object(properties, 'CHANGED', [0])]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    # As Modo has them.
    def PackageTest(self, name):
        return True

    def Ident(self):
        return self.id

    def ChannelCount(self):
        return len(self.names)

    def ChannelLookup(self, name):
        if name not in self.names:
            raise LookupError(name)
        return self.names.index(name)

    def Context(self):
        return self

    def channel(self, name):
        held = self.held[name]

        def unlink():
            held[2] = 0
        return types.SimpleNamespace(revCount=held[2], disconnectInput=unlink)

    def run_command(self, command):
        """Modo's two commands on channels, with what they refuse (measured in Modo 16.1)."""
        self.ran.append(command)
        words = command.split()
        if words[0] == '!channel.clear':
            name = words[1][len('channel:{%s:' % self.id):-1]
            held = self.held[name]
            if held[2] or isinstance(self.fresh[name][0], str) or held[:2] == self.fresh[name][:2]:
                raise RuntimeError('One or more animated channels must be selected.')
            held[:2] = self.fresh[name][:2]
        elif words[0] == '!item.channel':
            name, value = words[1].strip('{}'), command.split(None, 2)[2].rsplit(' item:', 1)[0].strip('{}')
            self.held[name][0] = value if isinstance(self.fresh[name][0], str) else float(value) if value not in ('true', 'false') else value == 'true'
        else:
            raise AssertionError(command)

    def same_as_new(self):
        return {name: held for name, held in self.held.items()
                if held[1:] != [0, 0] or (held[0] != self.fresh[name][0] if isinstance(held[0], str) else not render_channels.same(held[0], self.fresh[name][0]))}

    def test_nothing_to_reset_in_a_new_scene(self):
        self.assertFalse(properties.can_reset(self))
        properties.reset_render_settings(self)
        self.assertEqual((self.ran, self.written), ([], []))

    def test_values_keys_and_links_of_the_channels(self):
        self.held['mr_bsdf_samples'][0] = 16
        self.held['mr_max_depth'][:2] = [3, 2]
        self.held['mr_max_diffuse_depth'][1] = 1          # keyed at its default
        self.held['mr_light_multiplier'][0::2] = [5.0, 1]
        self.held['mr_max_glossy_depth'][2] = 1           # driven, at its default just now
        self.held['mr_background_color.G'][0] = 0.5
        self.held['mr_lut'][0] = 'C:/luts/look.cube'
        self.assertTrue(properties.can_reset(self))
        properties.reset_render_settings(self)
        self.assertEqual(self.same_as_new(), {})
        self.assertFalse(properties.can_reset(self))
        self.assertEqual(properties.CHANGED, [1])
        # Nothing else was touched.
        self.assertEqual({word for command in self.ran for word in [command.split()[1]] if 'mr_' in word and not any(
            each in word for each in ('bsdf_samples', 'max_depth', 'max_diffuse_depth', 'light_multiplier', 'max_glossy_depth', 'background_color.G', 'lut'))}, set())

    def test_each_of_these_alone_is_something_to_reset(self):
        for name, held in (('mr_bsdf_samples', [16, 0, 0]), ('mr_max_depth', [4, 1, 0]), ('mr_max_depth', [4, 0, 1]), ('mr_lut', ['a.cube', 0, 0]),
                           ('mr_background_color.B', [0.0, 1, 0])):
            was, self.held[name] = self.held[name], held
            self.assertTrue(properties.can_reset(self), (name, held))
            self.held[name] = was
            self.assertFalse(properties.can_reset(self), name)

    def test_a_tag_an_older_kit_saved(self):
        self.tag = dict(copy.deepcopy(MISREAD), production={'emitters': ['a']})
        self.assertTrue(properties.can_reset(self))
        properties.reset_render_settings(self)
        self.assertEqual(self.written, [{'production': {'emitters': ['a']}}])
        json.dumps(self.written)


class Light(unittest.TestCase):
    """What a reset did to the scene's light is said in the preview, for as long as it stands (the user, 2026-12-31: "it looks brighter
    after pressing reset render settings"; the environment, off in the scene as saved, was on again)."""

    def said(self, stored):
        return scene_settings.reset_light(scene_settings.complete(stored), scene_settings.complete(scene_settings.reset(stored)))

    def test_what_made_the_picture_lighter_is_named(self):
        text, held = self.said({'modo_environment': False, 'light_multiplier': 2.5, 'render': {'max_depth': 6}})
        self.assertIn('Use Modo Environments is on again (it was off)', text)
        self.assertIn('Light Multiplier is 1 again (it was 2.5)', text)
        self.assertNotIn('Total', text)                 # (the bounces are no matter of light and dark)
        self.assertEqual(set(held), set(scene_settings.LIGHT))
        self.assertEqual(self.said({'render': {'max_depth': 6}})[0], '')

    def test_it_is_said_until_it_is_changed_and_of_that_scene_alone(self):
        before = scene_settings.complete({'modo_environment': False})
        with mock.patch.object(properties, 'scene_settings', lambda: {}), mock.patch.object(properties, '_this_scene', lambda: 7), mock.patch.object(properties, 'RESET_LIGHT', None):
            self.assertEqual(properties.reset_light(scene_settings.complete({})), '')
            properties.note_reset(before)
            self.assertIn('on again', properties.reset_light(scene_settings.complete({})))
            self.assertIn('on again', properties.reset_light(scene_settings.complete({'render': {'max_depth': 6}})))
            self.assertEqual(properties.reset_light(before), '')
            with mock.patch.object(properties, '_this_scene', lambda: 8):
                self.assertEqual(properties.reset_light(scene_settings.complete({})), '')
            properties.note_reset(scene_settings.complete({}))          # (a reset that changed none of it)
            self.assertEqual(properties.reset_light(scene_settings.complete({})), '')


class Form(unittest.TestCase):
    def test_the_button_is_first_on_the_form_and_has_its_name_for_undo(self):
        kit = ET.parse(str(ROOT / 'kit/MoonRayForModo/render_settings.cfg')).getroot()
        sheet = next(each for each in kit.iter('hash') if each.get('type') == 'Sheet' and each.get('key') == 'MoonRayRender:sheet')
        first = next(each for each in sheet if each.get('type') == 'Control')
        self.assertEqual(first.get('val'), 'cmd moonray.render.reset')
        words = {atom.get('type'): atom.text for atom in first}
        self.assertEqual((words['Label'], words['Tooltip']), scene_settings.RESET)
        told = next(each for each in kit.iter('hash') if each.get('key') == 'moonray.render.reset@en_US')
        self.assertEqual({atom.get('type'): atom.text for atom in told}['UserName'], 'Reset Render Settings')
        self.assertIn("lx.bless(Reset,'moonray.render.reset')", (ROOT / 'kit/MoonRayForModo/lxserv/moonray_render_settings.py').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
