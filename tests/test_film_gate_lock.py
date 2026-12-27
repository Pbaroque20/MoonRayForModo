# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Lock film gate on a dwVintageCamera (the user, 2026-12-26: "for dwVintageCamera we need an option to lock the film gate
so it overrides the render resolution to follow its proportions"): the picture keeps the render's width, or the camera's own
where it has a resolution of its own, and its height follows the film (camera.gate_height, entities.gated). The reading of the
scene goes by it (host.picture_size), and so do Modo's own viewport and renders, by the camera's resolution channels
(lxserv/moonray_entities.py)."""
import ast
import re
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo'
sys.path.insert(0, str(KIT / 'python'))
from moonray_modo import camera, entities, rdla  # noqa: E402

FILM = {'modo_lock_gate': 1, 'film_width_aperture': 36.0, 'modo_film_height': 24.0, 'pixel_aspect_ratio': 1.0}


def taken(path, name, **given):
    """A function of a module that only Modo can load, by itself, with what of the module it reads (given)."""
    text = path.read_text(encoding='utf-8')
    node = next(n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef) and n.name == name)
    given.setdefault('__package__', 'moonray_modo')
    exec(compile(ast.Module(body=[node], type_ignores=[]), str(path), 'exec'), given)
    return given[name]


def item(**channels):
    return SimpleNamespace(channel=lambda name: SimpleNamespace(get=lambda: channels[name]) if name in channels else None)


def vintage(own=(), **film):
    held = {'resOverride': 0, 'resX': 640, 'resY': 480, **dict(own)}
    return item(**held, **{entities.CHANNEL_PREFIX + key: value for key, value in {**FILM, **film}.items()})


def size(through, render=(1920, 1080)):
    held = lambda of, name, default=None: of.channel(name).get() if of.channel(name) is not None else default
    scene = SimpleNamespace(renderItem=item(resX=render[0], resY=render[1]), renderCamera=None)
    return taken(KIT / 'python/moonray_modo/host.py', 'picture_size', channel=held)(scene, through)


class Shape(unittest.TestCase):
    def test_as_tall_as_the_film(self):
        self.assertEqual(camera.gate_height(1920, 36, 24), 1280)
        self.assertEqual(camera.gate_height(1920, 56, 56), 1920)
        self.assertEqual(camera.gate_height(1920, 24.9, 18.7), 1442)
        self.assertEqual(camera.gate_height(1280, 36, 24), 853)
        self.assertEqual(camera.gate_height(1000, 24, 36), 1500)      # a camera that holds its film upright
        self.assertEqual(camera.gate_height(1920, 36, 24, 2.0), 2560)  # pixels twice as wide as tall
        for wrong in ((0, 36, 24, 1), (1920, 0, 24, 1), (1920, 36, 0, 1), (1920, 36, 24, 0), (1920, 36, float('nan'), 1)):
            with self.assertRaises(ValueError):
                camera.gate_height(*wrong)

    def test_the_render_sees_the_whole_film_and_no_more(self):
        # As MoonRay's projection has it: the film as wide as its width, and as tall as the picture's shape makes it.
        for wide, tall, aspect in ((36.0, 24.0, 1.0), (56.0, 56.0, 1.0), (24.9, 18.7, 1.0), (36.0, 24.0, 1.4)):
            height = camera.gate_height(1920, wide, tall, aspect)
            film, pixel = camera.framing(1920, height, wide / 1000, tall / 1000, aspect, 'horizontal')
            self.assertAlmostEqual(film * 1000, wide)
            self.assertAlmostEqual(film * 1000 * height / 1920 / pixel, tall, delta=wide / 1920)


class Size(unittest.TestCase):
    def test_off_it_is_the_renders(self):
        self.assertEqual(size(vintage(modo_lock_gate=0)), (1920, 1080))
        self.assertEqual(size(vintage(own={'resOverride': 1}, modo_lock_gate=0)), (640, 480))
        self.assertEqual(size(item(resOverride=0)), (1920, 1080))  # a Modo camera has no such channel

    def test_on_it_has_the_films_shape_at_the_renders_width(self):
        self.assertEqual(size(vintage()), (1920, 1280))
        self.assertEqual(size(vintage(), render=(1280, 1280)), (1280, 853))
        self.assertEqual(size(vintage(film_width_aperture=56.0, modo_film_height=56.0)), (1920, 1920))
        self.assertEqual(size(vintage(own={'resOverride': 1})), (640, 427))

    def test_the_same_from_what_modo_worked_out(self):
        """The camera's own channels as the evaluation leaves them (entities.gated) give the size worked out from the film."""
        for own in ({'resOverride': 0, 'resX': 640, 'resY': 480}, {'resOverride': 1, 'resX': 640, 'resY': 480}):
            made = entities.gated(FILM.__getitem__, own, 1920)
            self.assertEqual(made['resOverride'], 1)
            self.assertEqual(size(vintage(own=made)), (made['resX'], made['resY']))
            self.assertEqual(size(vintage(own=made)), size(vintage(own=own)))

    def test_off_the_cameras_own_resolution_is_as_it_was(self):
        own = {'resOverride': 0, 'resX': 640, 'resY': 480}
        self.assertEqual(entities.gated(dict(FILM, modo_lock_gate=0).__getitem__, own, 1920), own)


class Viewport(unittest.TestCase):
    """The evaluation on Modo's cameras, with the two classes of Modo's library it stands on in few lines (lxu.meta)."""
    def modifier(self):
        class EvalModifier:
            def mod_add_chan(self, of, channel, kind=1):
                # As in Modo: one name the item has no channel for, and nothing of the modifier is evaluated on it.
                if channel not in of:
                    raise LookupError(channel)
                self._custom.append((of, channel, kind))

            def mod_cust_index(self, index):
                return index

            def mod_attr(self):
                return self

            def GetInt(self, index):
                of, channel, _ = self._custom[index]
                value = of[channel]
                assert isinstance(value, int), (channel, value)
                return value

            def GetFlt(self, index):
                of, channel, _ = self._custom[index]
                assert isinstance(of[channel], float), (channel, of[channel])
                return of[channel]

            def _set(self, index, value, kind):
                of, channel, access = self._custom[index]
                assert access & 2, channel + ' is only read'
                assert isinstance(value, kind) and isinstance(of[channel], kind), (channel, value)
                self.written[channel] = value
            SetInt = lambda self, index, value: self._set(index, value, int)
            SetFlt = lambda self, index, value: self._set(index, value, float)

        found = {}
        meta = types.ModuleType('lxu.meta')
        meta.EvalModifier = EvalModifier
        meta.Meta_EvalModifier = lambda name, cls: found.setdefault('class', cls) and SimpleNamespace(set_itemtype=lambda kind: None)
        meta.MetaRoot = lambda made: SimpleNamespace(initialize=lambda: None)
        lxu = types.ModuleType('lxu')
        lxu.meta = meta
        render = self.render
        lx = SimpleNamespace(symbol=SimpleNamespace(fECHAN_READ=1, fECHAN_WRITE=2),
                             object=SimpleNamespace(Item=lambda held: held, Scene=lambda context: SimpleNamespace(AnyItemOfType=lambda kind: render)),
                             service=SimpleNamespace(Scene=lambda: SimpleNamespace(ItemTypeLookup=lambda name: name)))
        source = (KIT / 'lxserv/moonray_entities.py').read_text(encoding='utf-8')
        given = {'lx': lx, 'camera_kind': lambda held: self.kind}
        for line in re.findall(r'^LENS_(?:FLOATS|CHOICES)=.*$', source, re.M):
            exec(line, given)
        with patch.dict(sys.modules, {'lxu': lxu, 'lxu.meta': meta}):
            taken(KIT / 'lxserv/moonray_entities.py', 'lens_modifiers', **given)()
        return found['class']

    class Item(dict):
        def Context(self):
            return None

    def evaluated(self, kind='VintageCamera', render=1920, own=(), **film):
        self.kind, self.render = kind, render and self.Item(resX=render)
        held = {'target': 1.0, 'filmFit': 0, 'projType': 0, 'focalLen': .05, 'apertureX': .036, 'apertureY': .02, 'offsetX': 0.0, 'offsetY': 0.0,
                'resOverride': 0, 'resX': 640, 'resY': 480, **dict(own)}     # (a Modo camera has no pAspect)
        values = {'lens_model': 0, 'focal': 30.0, 'horizontal_film_offset': 0.0, 'vertical_film_offset': 0.0, 'modo_lens': 0, **FILM, **film}
        held.update({entities.CHANNEL_PREFIX + key: value for key, value in values.items()})
        made, place, bound = self.modifier()(), self.Item(held), []
        for _ in range(2):  # lxu binds again to see whether what is read is still the same: the same channels of the same items
            made._custom, made.written = [], {}
            made.bind(place, 0)
            bound.append(made._custom)
        self.assertTrue(all(a[0] is b[0] and a[1:] == b[1:] for a, b in zip(*bound)) and len(bound[0]) == len(bound[1]))
        made.eval()
        return made

    def test_locked_the_camera_has_a_resolution_of_its_own(self):
        made = self.evaluated()
        self.assertEqual({key: made.written[key] for key in entities.GATE_CHANNELS}, {'resOverride': 1, 'resX': 1920, 'resY': 1280})
        self.assertAlmostEqual(made.written['apertureX'], .036)
        self.assertAlmostEqual(made.written['apertureY'], .024)
        square = self.evaluated(render=1000, film_width_aperture=56.0, modo_film_height=56.0)
        self.assertEqual((square.written['resX'], square.written['resY']), (1000, 1000))
        self.assertEqual(self.evaluated(own={'resOverride': 1}).written['resX'], 640)

    def test_unlocked_its_own_stays(self):
        made = self.evaluated(modo_lock_gate=0)
        self.assertEqual({key: made.written[key] for key in entities.GATE_CHANNELS}, {'resOverride': 0, 'resX': 640, 'resY': 480})

    def test_without_a_render_item_it_goes_by_the_cameras_own_width(self):
        made = self.evaluated(render=None)
        self.assertEqual((made.written['resX'], made.written['resY']), (640, 427))

    def test_no_other_camera_is_given_one(self):
        made = self.evaluated(kind='PerspectiveCamera')
        self.assertFalse(set(made.written) & set(entities.GATE_CHANNELS + ('apertureY',)))


class Settings(unittest.TestCase):
    def test_the_settings_and_their_form(self):
        held = entities.catalog()['VintageCamera']['attributes']
        self.assertIs(held['modo_lock_gate']['default'], False)  # a scene from before keeps its size
        self.assertEqual((held['film_width_aperture']['default'], held['modo_film_height']['default']), (36.0, 24.0))
        self.assertEqual({held[key]['group'] for key in ('film_width_aperture', 'modo_film_height', 'modo_lock_gate')}, {'Film gate'})
        self.assertEqual(entities.limits('VintageCamera', 'modo_film_height'), (1.0, 300.0))
        forms = (KIT / 'entities.cfg').read_text(encoding='utf-8')
        for key in ('film_width_aperture', 'modo_film_height', 'modo_lock_gate'):
            self.assertIn('item.channel camera$mr_%s ?' % key, forms)
        self.assertEqual([name for name in entities.classes('camera') if 'modo_lock_gate' in entities.catalog()[name]['attributes']],
                         list(entities.GATED_CAMERAS))

    def test_moonray_is_not_told_of_it(self):
        entity = {'identity': 'c', 'name': 'lens', 'class': 'VintageCamera', 'matrix': rdla.IDENTITY,
                  'parameters': {'modo_lock_gate': True, 'modo_film_height': 56.0, 'film_width_aperture': 56.0}}
        text = '\n'.join(entities.block([entity], entity)[1])
        self.assertIn('film_width_aperture', text)
        self.assertNotIn('modo_', text)

    def test_the_size_is_that_of_the_camera_rendered_through(self):
        """The size said beside the picture before anything is rendered: Modo's render camera's was said, whichever camera
        the preview looked through."""
        calls = []

        class Through:
            def __init__(self, identity):
                calls.append(identity)

            def __enter__(self):
                calls.append('in')

            def __exit__(self, *args):
                calls.append('out')
        host = SimpleNamespace(through=Through, rendered_camera=lambda scene: 'camera of ' + scene, picture_size=lambda scene, camera: (scene, camera, list(calls)))
        modo = types.ModuleType('modo')
        modo.Scene = lambda: 'the scene'
        with patch.dict(sys.modules, {'modo': modo}):
            said = taken(KIT / 'python/moonray_modo/panel.py', '_planned_size', host=host)(SimpleNamespace(_preview_camera=lambda: 'camera006'))
        self.assertEqual(said, ('the scene', 'camera of the scene', ['camera006', 'in']))


if __name__ == '__main__':
    unittest.main()
