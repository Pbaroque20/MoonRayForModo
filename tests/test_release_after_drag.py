# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Letting go of a camera drag in XPU2 RT (the user, 2026-12-14: "Rhea upon letting go stalls responsiveness, the mouse
should be able to interrupt whatever is processing so that the user can change navigation modes"). On the Christmas
Tree the release held Modo 8 to 11 s: the camera found moved by looking at the viewport was handed to the release as an
item of its own ("not a move: camera"), and the scene was read whole, its Mesh Light's 306,176-polygon prototype read
and measured in Python; then the preview window a pixel narrower made XPU2 load the whole scene again ("image_width
changed")."""
import ast
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
PANEL = ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py'
HOST = ROOT / 'kit/MoonRayForModo/python/moonray_modo/host.py'


def source(path, name):
    text = path.read_text(encoding='utf-8')
    node = next(n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef) and n.name == name)
    return ast.get_source_segment(text, node), node


class PolledCameraNotKeptForTheRelease(unittest.TestCase):
    def test_only_what_modo_told_is_kept(self):
        body, _ = source(PANEL, '_live_tick')
        self.assertIn('told=set(items)\n            items|=polled', body)
        kept = body[body.index("self._known_in_pull['of things']=True"):]
        self.assertTrue(kept.split('\n', 1)[1].startswith('                    moved.update(told);self._moves_only='), kept[:200])
        self.assertNotIn('if fast is not None:moved.update(items);self._moves_only', body)


class KeptWithoutDragMarks(unittest.TestCase):
    """The scene kept as the one sent (_kept_capture) leaves out every drag mark, MoonLightIPR's _drag among them: kept,
    the release made from it (move_only, _drag_scene) was marked too, and MoonLightIPR stopped at one sample a pixel after
    a drag (the user, 2026-12-15: "it freezes at its lowest pixel sample", "this is a bug since it's incoherent")."""

    def test_every_mark_left_out(self):
        text = PANEL.read_text(encoding='utf-8')
        self.assertIn("DRAG_MARKS=('_drag','_xpu2_drag','_camera_delta','_moved_alone')", text)
        body, _ = source(PANEL, '_submit')
        self.assertIn('self._kept_capture={key:value for key,value in scene.items() if key not in DRAG_MARKS} if any(mark in scene for mark in DRAG_MARKS) else scene', body)

    def test_a_moonlightipr_step_kept_unmarked(self):
        marks = ('_drag', '_xpu2_drag', '_camera_delta', '_moved_alone')
        step = {'camera': {'matrix': [1]}, 'meshes': [], '_drag': True}
        kept = {key: value for key, value in step.items() if key not in marks} if any(mark in step for mark in marks) else step
        self.assertNotIn('_drag', kept)
        self.assertIs(kept['meshes'], step['meshes'])    # the same parts, so that move_only finds them unchanged
        plain = {'camera': {}}
        self.assertIs({key: value for key, value in plain.items() if key not in marks} if any(m in plain for m in marks) else plain, plain)


class NoCheckAfterACameraRelease(unittest.TestCase):
    """A release sent as a move alone is read again at the next tick to check it, but not where only cameras and lights
    moved (classify: True): that reading held Modo about a second after every camera drag and found nothing new."""

    def test_only_a_move_of_more_is_checked(self):
        body, _ = source(PANEL, '_live_tick')
        released = body.split("release_move=True;self._drag_count('released as a move alone')")[1].split('else:')[0]
        self.assertIn('elif reuse is not True:moved.update(items)', released)
        # A pose is not looked at again either, where nothing carries a move further than it shows; what is kept of the scene follows it later.
        self.assertIn(".get('driven',True):self.__dict__.setdefault('_moved_since_read',set()).update(items)", released)
        self.assertNotIn("release_move=True;moved.update(items)", body)


class FitWithinAPixel(unittest.TestCase):
    """Fit to window keeps the size it was made at within 2 pixels or 2% (as _fit_resized does)."""

    def dimensions(self, fit_width, made=None, fraction='fit', scene=(1280, 1706)):
        _, node = source(PANEL, '_dimensions')
        namespace = {}
        exec(compile(ast.Module(body=[node], type_ignores=[]), str(PANEL), 'exec'), namespace)
        import sys
        import types
        preferences = types.ModuleType('moonray_modo.preferences')
        preferences.FIT = 'fit'
        package = types.ModuleType('moonray_modo')
        package.__path__ = []
        package.preferences = preferences
        kept = {name: sys.modules.get(name) for name in ('moonray_modo', 'moonray_modo.preferences')}
        sys.modules.update({'moonray_modo': package, 'moonray_modo.preferences': preferences})
        try:
            namespace['__package__'] = 'moonray_modo'
            panel = SimpleNamespace(_preview_share=lambda s: s['width'] / fit_width, _engine=lambda: 'moonray', _shared=lambda: True,
                                    _playblasting=lambda: None, _fit_window=lambda: (800, 600, 1.0),
                                    ipr_mode=SimpleNamespace(isChecked=lambda: True),
                                    preferences=SimpleNamespace(get=lambda key: fraction), _following=True)
            if made is not None:
                panel._fit_made = made
            exec_globals = namespace['_dimensions'].__globals__
            exec_globals['__package__'] = 'moonray_modo'
            return namespace['_dimensions'](panel, {'width': scene[0], 'height': scene[1]}), panel._fit_made
        finally:
            for name, module in kept.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module

    def test_a_pixel_narrower_keeps_the_size(self):
        (width, height), made = self.dimensions(431, made=(432, 1280, 1706))
        self.assertEqual(width, 432)
        self.assertEqual(made, (432, 1280, 1706))

    def test_a_real_resize_takes_the_new_size(self):
        (width, _), _ = self.dimensions(400, made=(432, 1280, 1706))
        self.assertEqual(width, 400)

    def test_another_resolution_takes_its_own(self):
        (width, _), _ = self.dimensions(431, made=(432, 1920, 1080))
        self.assertEqual(width, 431)

    def test_a_chosen_share_is_not_held(self):
        (width, _), _ = self.dimensions(431, made=(432, 1280, 1706), fraction=3)
        self.assertEqual(width, 431)


class PrototypeKeptWhileNothingIsHeard(unittest.TestCase):
    """The shape read before is taken while Modo told of nothing since but cameras, lights and their transforms."""

    def test_the_reading_takes_it(self):
        body, _ = source(HOST, 'mesh_light_shape')
        self.assertIn('kept = _kept_shapes()', body)
        self.assertIn('if held is not None and held[0] == time:', body)
        self.assertIn('kept[prototype.id] = (time, vertices, faces)', body)
        kept, _ = source(HOST, '_kept_shapes')
        self.assertIn("geometry_cache._slot('mesh-lights')", kept)
        self.assertIn('if heard is None or not _harmless(modo.Scene(), heard):', kept)
        self.assertIn("'mesh-lights'", (ROOT / 'kit/MoonRayForModo/python/moonray_modo/geometry_cache.py').read_text(encoding='utf-8'))

    def harmless(self, kinds):
        import sys
        import types
        sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
        for name in ('lx', 'lxu', 'lxu.utils', 'lxifc', 'modo'):
            sys.modules.setdefault(name, types.ModuleType(name))
        from moonray_modo import host
        items = {}
        for identity, (kind, owners) in kinds.items():
            items[identity] = SimpleNamespace(type=kind, itemGraph=lambda graph, owners=owners: SimpleNamespace(
                forward=lambda owners=owners: [SimpleNamespace(type=o) for o in owners]))
        return host._harmless(SimpleNamespace(item=lambda identity: items[identity]), set(kinds))

    def test_a_camera_drag_is_harmless(self):
        self.assertTrue(self.harmless({'cam': ('camera', []), 'pos': ('translation', ['camera'])}))
        self.assertTrue(self.harmless({'light': ('meshLight', []), 'sun': ('sunLight', [])}))
        self.assertTrue(self.harmless({}))

    def test_a_mesh_or_its_place_is_not(self):
        self.assertFalse(self.harmless({'tree': ('mesh', [])}))
        self.assertFalse(self.harmless({'pos': ('translation', ['mesh'])}))
        self.assertFalse(self.harmless({'pos': ('translation', ['locator'])}))
        self.assertFalse(self.harmless({'op': ('deform.bend', [])}))


if __name__ == '__main__':
    unittest.main()
