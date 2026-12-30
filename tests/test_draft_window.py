# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Draft in the preview window (the user, 2026-12-27): "in draft mode i'm getting "[Preview] Cannot denoise cached beauty:
'denoise_albedo'" and the user should be able to have camera navigation in preview window, with mesh selection on left click"."""
import ast
import pathlib
import sys
import types
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'kit/MoonRayForModo/python/moonray_modo'
sys.path.insert(0, str(PACKAGE.parent))
from moonray_modo import focus  # noqa: E402

I = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def function(name, of, **names):
    """One function of a module that needs Modo's Qt, by itself, with these names in its module."""
    tree = ast.parse((PACKAGE / name).read_text(encoding='utf-8'))
    node = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == of)
    names.update(__name__='moonray_modo.' + name[:-3], __package__='moonray_modo')
    exec(compile(ast.Module(body=[node], type_ignores=[]), name, 'exec'), names)
    return names[of]


class Denoised(unittest.TestCase):
    WHOLE = ('beauty', 'denoise_albedo', 'denoise_normal')

    def ask(self, engine, files, **snapshot):
        said, begun = [], []
        frame = {'files': dict.fromkeys(files, 'a file'), 'snapshot': snapshot}
        worker = SimpleNamespace(cache=SimpleNamespace(frame=frame, notice=SimpleNamespace(emit=said.append)), job=None, requested=None,
                                 AUTO=('optix', 'oidn_cpu'), begin=lambda frame, engine: begun.append(engine))
        function('cached_denoise.py', 'request', NOT_FOR_DENOISING='rendered without')(worker, engine)
        return begun, said

    def test_a_drafts_lines_are_not(self):
        for files in (('beauty',), self.WHOLE):
            for engine in ('optix', 'auto'):
                self.assertEqual(self.ask(engine, files, _draft=2), ([], []))

    def test_a_render_is_where_it_has_what_a_denoiser_needs(self):
        self.assertEqual(self.ask('optix', self.WHOLE), (['optix'], []))
        self.assertEqual(self.ask('auto', self.WHOLE), (['optix'], []))
        # And where it has not, that is said in words: 'denoise_albedo' was all that came of it.
        self.assertEqual(self.ask('oidn_cpu', ('beauty',)), ([], ['rendered without']))
        self.assertEqual(self.ask('auto', ('beauty',)), ([], []))
        self.assertEqual(self.ask('off', self.WHOLE), ([], []))

    def test_none_is_asked_for_as_a_draft_ends(self):
        source = (PACKAGE / 'panel.py').read_text(encoding='utf-8')
        self.assertIn("self._engine()!='moonlightipr' and self._playblasting() is None and not self.draft.isChecked():\n"
                      "            engine=self._preview_denoiser()", source)


class Navigated(unittest.TestCase):
    def test_in_rt_and_in_draft(self):
        navigating, follows = function('panel.py', '_navigating'), function('panel.py', '_picture_follows')

        def window(wanted, draft, rt, following):
            held = SimpleNamespace(preferences=SimpleNamespace(get=lambda key: wanted), draft=SimpleNamespace(isChecked=lambda: draft),
                                   ipr_mode=SimpleNamespace(isChecked=lambda: rt), _following=following)
            held._picture_follows = lambda: follows(held)
            return held
        self.assertTrue(navigating(window(True, True, False, False)))
        self.assertTrue(navigating(window(True, False, True, True)))
        for one in ((True, False, True, False), (True, False, False, True), (True, False, False, False), (False, True, True, True)):
            self.assertFalse(navigating(window(*one)), one)

    def test_a_click_selects_wherever_the_camera_can_be_moved(self):
        source = (PACKAGE / 'panel.py').read_text(encoding='utf-8')
        self.assertIn('if self._navigating() and not mods&QtCore.Qt.AltModifier else None', source)


def pane(identity, across, **more):
    """A square standing one metre in front of the camera, this far to its right: two faces, the left one worn by 'red'."""
    points = [(across + x, y, -1.0) for y in (-.1, .1) for x in (-.1, 0.0, .1)]
    return dict({'identity': identity, 'name': identity, 'vertices': points, 'faces': [[0, 1, 4, 3], [1, 2, 5, 4]], 'matrix': I,
                 'face_materials': ['red', 'blue']}, **more)


class Clicked(unittest.TestCase):
    """The user, 2026-12-27: "when the user selects mesh by left-clicking, they are also highlighting its material in the modo list or
    shadertree"."""
    MATERIALS = {'': {'item': None}, 'red': {'item': 'material1'}, 'blue': {'material_stack': [{'item': 'material2'}, {'item': 'image3|a'}, {}]}}

    def click(self, at, mode='set', clicked=True, selected=(), meshes=None):
        """A click this far across the picture's middle row, metres one metre ahead: (what is selected after it, what is said)."""
        scene = {'camera': {'identity': 'camera1', 'matrix': I, 'focal_mm': 36.0, 'film_mm': 36.0}, 'width': 200, 'height': 100,
                 'meshes': meshes or [pane('left', -.2), pane('right', .2)], 'materials': self.MATERIALS}
        held, said = list(selected), []

        def run(command):
            words = command.replace('{', '').replace('}', '').split()
            if words == ['select.drop', 'item']:
                del held[:]
            elif words[2] == 'add':
                if words[1] not in held:
                    held.append(words[1])
            else:
                held.remove(words[1])

        class Scene:
            selected = property(lambda self: [SimpleNamespace(id=one) for one in held])

            def item(self, identity):
                if identity == 'nothing':
                    raise LookupError(identity)
                return SimpleNamespace(id=identity, name=identity.capitalize())
        rect = SimpleNamespace(left=lambda: 0, top=lambda: 0, width=lambda: 200, height=lambda: 100, isEmpty=lambda: False, contains=lambda p: True)
        window = SimpleNamespace(preview=SimpleNamespace(image_rect=lambda: rect), status=SimpleNamespace(setText=said.append),
                                 _picked_scene=lambda: scene, _outline_selected=lambda *a: '')
        modo = types.ModuleType('modo')
        modo.Scene = Scene
        names = {'lx': SimpleNamespace(eval=run), 'QtCore': SimpleNamespace(QPointF=lambda p: p, QTimer=SimpleNamespace(singleShot=lambda *a: None))}
        with mock.patch.dict(sys.modules, modo=modo):
            function('panel.py', 'mesh_at', **names)(window, SimpleNamespace(x=lambda: 100 + 200 * at, y=lambda: 50), mode, clicked=clicked)
        return held, said

    def test_the_mesh_and_the_material_clicked_on(self):
        # The mesh last: Modo shows the properties of what was selected last.
        self.assertEqual(self.click(-.25), (['material1', 'left'], ['Selected Left and its material Material1.']))
        self.assertEqual(self.click(-.15, selected=['another'])[0], ['image3', 'left'])
        self.assertEqual(self.click(.25)[0], ['image3', 'right'])

    def test_shift_adds_them(self):
        self.assertEqual(self.click(.15, 'add', selected=['image3', 'left'])[0], ['image3', 'left', 'material1', 'right'])

    def test_ctrl_takes_them_out(self):
        self.assertEqual(self.click(.15, 'remove', selected=['material1', 'right']), ([], ['Deselected Right.']))
        # Not a material that a mesh still selected wears.
        self.assertEqual(self.click(.15, 'remove', selected=['material1', 'left', 'right'])[0], ['material1', 'left'])

    def test_a_material_modo_cannot_select(self):
        bare = [pane('left', -.2, face_materials=[], material='none'), pane('right', .2)]
        self.assertEqual(self.click(-.25, meshes=bare), (['left'], ['Selected Left.']))
        with mock.patch.dict(self.MATERIALS, red={'item': 'nothing'}):
            self.assertEqual(self.click(-.25)[1], ['Selected Left.'])

    def test_select_mesh_here_is_the_mesh_alone(self):
        self.assertEqual(self.click(-.25, clicked=False), (['left'], ['Selected Left.']))

    def test_an_instance_and_what_it_wears(self):
        copies = [pane('left', 0, instances=[I[:12] + [-.2, 0, 0, 1], I[:12] + [.2, 0, 0, 1]], instance_ids=['left|a', 'copy|left'])]
        self.assertEqual(self.click(.15, meshes=copies)[0], ['material1', 'copy'])
        self.assertEqual(self.click(-.15, meshes=copies)[0], ['image3', 'left'])
        self.assertEqual(self.click(.15, 'remove', selected=['material1', 'copy', 'left'], meshes=copies)[0], ['material1', 'left'])

    def test_what_a_material_names(self):
        self.assertEqual([focus.material_item(self.MATERIALS.get(tag)) for tag in ('red', 'blue', '', 'gone')], ['material1', 'image3', None, None])


class Named(unittest.TestCase):
    """The name of an item in the Diagnostics clicked (panel.select_item): that item selected, and a mesh outlined in the picture."""

    def click(self, identity, mode='set', outlined=True, selected=('before',), gone=()):
        """(what is selected after it, what was outlined, what is said)."""
        scene = {'camera': {'identity': 'camera1'}, 'lights': [{'identity': 'sun1', 'name': 'Sun', 'kind': 'SphereLight', 'matrix': I}], 'meshes': [
            pane('chair|False|Texture', 0.0, faces=[[0, 1, 4, 3]]), pane('chair|False|Other', 0.0), pane('stone', 0.0, instance_ids=['stone', 'copy1', 'copy2'], instances=[I] * 3)]}
        held, seen, said = list(selected), [], []

        def run(command):
            words = command.replace('{', '').replace('}', '').split()
            if words == ['select.drop', 'item']:
                del held[:]
            elif words[2] == 'add':
                held.append(words[1])
            else:
                held.remove(words[1])

        def item(name):
            if name in gone:
                raise LookupError(name)
            return SimpleNamespace(id=name, name=name.title())

        def outline(scene, mesh, number):
            seen.append((mesh['identity'], number))
            return ''
        window = SimpleNamespace(status=SimpleNamespace(setText=said.append), _picked_scene=lambda: scene, _outline_selected=outline,
                                 _outline_light=lambda scene, light: seen.append(light['identity']) or '')
        with mock.patch.dict(sys.modules, {'modo': SimpleNamespace(Scene=lambda: SimpleNamespace(item=item))}):
            function('panel.py', 'select_item', lx=SimpleNamespace(eval=run))(window, identity, 'As it was called', mode, outlined)
        return held, seen, said[-1]

    def test_it_is_selected_alone_with_the_others_or_not_at_all(self):
        self.assertEqual(self.click('lamp'), (['lamp'], [], 'Selected Lamp.'))
        self.assertEqual(self.click('lamp', 'add'), (['before', 'lamp'], [], 'Selected Lamp.'))
        self.assertEqual(self.click('before', 'remove'), ([], [], 'Deselected Before.'))

    def test_a_mesh_shows_where_it_is(self):
        # The larger part of one read as two, and a copy where the copy stands.
        self.assertEqual(self.click('chair')[1], [('chair|False|Other', 0)])
        self.assertEqual(self.click('copy1')[1], [('stone', 1)])
        # A light as well (light_pick.outline).
        self.assertEqual(self.click('sun1'), (['sun1'], ['sun1'], 'Selected Sun1.'))
        # Not over the picture of an earlier render.
        self.assertEqual(self.click('chair', outlined=False), (['chair'], [], 'Selected Chair.'))

    def test_one_that_is_gone_says_so(self):
        self.assertEqual(self.click('lamp', gone=('lamp',)), (['before'], [], 'As it was called is no longer in the scene.'))


if __name__ == '__main__':
    unittest.main()
