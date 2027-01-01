# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A material's value pulled (a colour, a slider) is followed step by step under XPU2 RT: each step reads that material alone into
the scene sent last (host.material_step), and the release is read and sent the usual way whatever the steps showed. The user,
2026-12-26: "we need to fix the delay in Compositor ... Seems like it's an unnecessary scene read by Modo, and also material
updates/changes". In Modo itself every material of a scene is tried both ways by tools/probe_cl_material_edit.py."""
import ast
import contextlib
import copy
import sys
import textwrap
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
KIT = ROOT / 'kit/MoonRayForModo/python'
sys.path.insert(0, str(KIT))
from moonray_modo import material_edit  # noqa: E402


def source(name, path):
    text = (KIT / 'moonray_modo' / path).read_text(encoding='utf-8')
    node = next(n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.FunctionDef) and n.name == name)
    return ast.get_source_segment(text, node)


class Step(unittest.TestCase):
    """host.material_step with a stand-in for Modo: two materials, the paint's colour pulled."""

    def setUp(self):
        self.paint = {'color': [0.5, 0.5, 0.5]}
        self.reads = []
        self.read = types.SimpleNamespace()
        items = {'paint': types.SimpleNamespace(id='paint', type='advancedMaterial'), 'sun': types.SimpleNamespace(id='sun', type='sunLight'),
                 'sky': types.SimpleNamespace(id='sky', type='envMaterial')}

        def item(identity):
            if identity not in items:
                raise LookupError(identity)
            return items[identity]

        def read_materials(scene, result, warnings, evaluated, worn, edit):
            self.reads.append(edit[0])
            result['materials'].update(paint=dict(copy.deepcopy(self.paint), native_dependencies=[], uv_map=''), glass=copy.deepcopy(self.cached['materials']['glass']))
            result.update(native_materials={}, _materials_read='step')
            return self.concerned

        self.concerned = {'paint'}
        self.asked = ''
        plain = {'paint': {'color': [0.2, 0.2, 0.2], 'native_dependencies': [], 'uv_map': ''}, 'glass': {'ior': 1.5, 'native_dependencies': [], 'uv_map': ''}}
        mesh = {'identity': 'body', 'vertices': [[0, 0, 0]]}
        self.cached = {'materials': copy.deepcopy(plain), 'meshes': [mesh], '_materials_read': 'before'}
        self.kept = {'materials': copy.deepcopy(plain), 'native_materials': {}, 'meshes': [mesh], 'camera': {'matrix': [1]}, 'display': {'exposure': 1}, 'warnings': ['said'],
                     '_materials_read': 'before'}
        self.stands = True
        self.space = dict(
            modo=types.SimpleNamespace(Scene=lambda: types.SimpleNamespace(item=item)),
            lx=types.SimpleNamespace(service=types.SimpleNamespace(Selection=lambda: types.SimpleNamespace(GetTime=lambda: 0.0))),
            held_channels=contextlib.nullcontext, worn_tags=lambda found: {'', 'paint', 'glass'}, read_materials=read_materials,
            materials_stand=lambda read, cached, worn: self.stands, asked_anew=lambda now, then, reading, meshes: self.asked, __name__='moonray_modo.host', __package__='moonray_modo')
        layers = types.ModuleType('moonray_modo.layers')
        layers.held_tree = contextlib.nullcontext
        incremental = types.ModuleType('moonray_modo.incremental')
        incremental.LIGHTS = {'sunLight', 'camera'}
        self.patches = [mock.patch.dict(sys.modules, {'moonray_modo.layers': layers, 'moonray_modo.incremental': incremental}),
                        mock.patch.object(material_edit, 'of_environment', lambda item: item.type == 'envMaterial'),
                        mock.patch.object(material_edit, 'touched', lambda scene, edited, cached, time, worn: ({'paint'}, self.read) if self.touches else None)]
        self.touches = True
        for patch in self.patches:
            patch.start()
            self.addCleanup(patch.stop)
        exec(source('material_step', 'host.py'), self.space)

    def step(self, *edited):
        return self.space['material_step'](self.kept, self.cached, set(edited or ('paint',)))

    def test_the_material_alone_is_new_and_all_else_the_same_objects(self):
        step = self.step()
        self.assertEqual(step['materials']['paint']['color'], [0.5, 0.5, 0.5])
        self.assertEqual(step['materials']['glass'], self.kept['materials']['glass'])
        for part in ('meshes', 'camera', 'display', 'warnings'):
            self.assertIs(step[part], self.kept[part])
        self.assertEqual(step['_materials_read'], 'step')
        self.assertEqual(self.kept['materials']['paint']['color'], [0.2, 0.2, 0.2])     # the scene sent is not written over
        self.assertEqual(self.reads, [{'paint'}])

    def test_the_next_step_goes_on_from_it(self):
        self.kept = self.step()
        self.paint['color'] = [0.6, 0.1, 0.1]
        self.stands = False     # (asked once, of the reading the pull began from: the scene sent is a step's since)
        self.assertEqual(self.step()['materials']['paint']['color'], [0.6, 0.1, 0.1])

    def test_what_more_may_hang_on_is_read_the_usual_way(self):
        for edited in (('sun',), ('paint', 'sun'), ('sky',), ('gone',)):
            self.assertIsNone(self.step(*edited), edited)
            self.assertTrue(material_edit.WHY[0])
        self.assertEqual(self.reads, [])
        for name, value in (('touches', False), ('stands', False), ('concerned', None), ('asked', 'UVs')):
            was = getattr(self, name)
            self.cached.pop('_materials_stand', None)
            setattr(self, name, value)
            self.assertIsNone(self.step(), name)
            setattr(self, name, was)
        self.cached.pop('_materials_stand', None)
        self.assertIsNotNone(self.step())
        for held, key in ((self.cached, '_evaluated_data'), (self.kept, 'render_booleans')):
            held[key] = {'x': 1}
            self.assertIsNone(self.step(), key)
            del held[key]

    def test_a_layer_of_weights_worked_out_later_is_read_the_usual_way(self):
        for word in ('vmap', 'modo_mask'):
            self.paint['layers'] = [{word: 'occlusion'}]
            self.assertIsNone(self.step(), word)
            self.assertEqual(material_edit.WHY[0], 'a layer of weights of its own')

    def test_a_material_something_was_made_of_is_read_the_usual_way(self):
        # (A shadow catcher, a sea: the scene sent does not hold the material as it was read.)
        self.kept['materials']['paint']['catcher'] = True
        self.assertIsNone(self.step())


class Tick(unittest.TestCase):
    """The order the live tick takes it in (panel._live_tick)."""

    def setUp(self):
        self.tick = source('_live_tick', 'panel.py')

    def test_a_step_waits_for_the_one_being_written(self):
        # A newer scene has the one being written given up: of a scene slow to write no step would reach XPU2. Held back
        # before its form is noted as rendered (_materials_as_rendered), with its channels' marks.
        waits = self.tick.index("if held and vdrag and reuse=='materials' and getattr(self.renderer,'writer',None) is not None:")
        self.assertIn('self.changes.put_back(full,items);return', self.tick[waits:waits + 260])
        self.assertLess(waits, self.tick.index('self._materials_as_rendered(items,self.changes.consumed_channels)'))

    def test_the_release_is_sent_whatever_it_finds(self):
        self.assertIn("if reuse=='materials' and not settling and not released and self._materials_as_rendered(", self.tick)
        step = self.tick[self.tick.index("elif held and vdrag and reuse=='materials':"):]
        self.assertIn("self._drag_scene=None;self._drag_held=True", step[:700])
        self.assertIn("self._submit(dict(scene,**{'_drag' if ipr else '_xpu2_drag':True}),digest=('live-drag',object()))", step[:800])
        # Every item the pull touched is among those the release reads.
        self.assertIn('moved.update(told)\n                if not carried', self.tick)

    def test_moonrays_own_realtime_follows_a_value_too(self):
        """As XPU2 RT does; not a preview at rest, MoonRay LS, nor where XPU2 renders and follows no drags."""
        import moonray_modo
        native = types.ModuleType('moonray_modo.native')
        scope = {'__package__': 'moonray_modo', '__name__': 'moonray_modo.panel'}
        exec(textwrap.dedent(source('_value_drags', 'panel.py')), scope)
        for xpu2, follows, engine, realtime, said in ((True, True, 'moonray', True, True), (True, False, 'moonray', True, False), (False, False, 'moonray', True, True),
                                                      (False, False, 'moonray', False, False), (False, False, 'moonray_ls', True, False)):
            native.xpu2 = lambda xpu2=xpu2: xpu2
            window = types.SimpleNamespace(_xpu2_drags=lambda: follows, preview_engine=types.SimpleNamespace(currentData=lambda: engine),
                                           ipr_mode=types.SimpleNamespace(isChecked=lambda: realtime))
            with mock.patch.dict(sys.modules, {'moonray_modo.native': native}), mock.patch.object(moonray_modo, 'native', native, create=True):
                self.assertIs(scope['_value_drags'](window), said, (xpu2, follows, engine, realtime))
        self.assertIn('vdrag=xdrag or (held and (ipr or self._value_drags()))', self.tick)
        # Something moved there, read the usual way: its picture is shown though a newer step was sent.
        self.assertIn('self._submit(dict(scene,_xpu2_drag=True) if vdrag and not xdrag else scene,digest=digest)', self.tick)

    def test_moonlightipr_follows_a_value_where_it_can_be_read_by_itself(self):
        """A colour dragged showed nothing in MoonLightIPR before the mouse was let go. One whose material cannot be read by itself still
        waits, and is asked of Modo once in the drag, not at every look."""
        held = self.tick.index("if held and ipr and reuse not in (True,'transforms') and (")
        self.assertIn("getattr(self,'_pull_waits',False) if reuse=='materials' else sky or getattr(self,'_live_drag_read',False)):", self.tick[held:held + 260])
        pulled = self.tick.index("if ipr and pulled is None and (self._geometry_cache or {}).get('_evaluated_data') is None:")
        self.assertLess(held, pulled)
        # The release is sent whatever it finds (_drag_held): the form was noted as rendered when the pull was first looked at.
        self.assertIn("self._pull_waits=self._drag_held=True\n                    self.changes.put_back(full,items);self.release_timer.start();return",
                      self.tick[pulled:pulled + 640])
        # In a scene read as Modo evaluates it each step is read the usual way, for as long as that is quick.
        self.assertIn("if held and ipr and reuse=='materials' and clock.perf_counter()-reading>PULL_READ:self._pull_waits=True", self.tick)
        self.assertIn('if not held:self._live_drag_read=self._pull_waits=self.left_to_modo=False', self.tick)
        # Follow drags off: nothing is looked at before the release.
        self.assertLess(self.tick.index('if held and ipr and not self._ipr_drags():'), held)
        # Marked as MoonLightIPR's own steps are: one sample, shown though a newer one was sent.
        self.assertIn("if (request.get('snapshot') or {}).get('_drag'):", source('_tell', 'moonlightipr_session.py'))

    def test_a_steps_picture_is_shown_though_a_newer_was_sent(self):
        """render: a marked step's scene is kept by its number; persistent: the numbers whose pictures are handed on."""
        ready = source('_pass_ready', 'render.py')
        self.assertIn("if snapshot.get('_xpu2_drag'):", ready)
        self.assertIn("drag=bool(snapshot.get('_xpu2_drag'))", ready)
        dispatch = source('_dispatch', 'persistent.py')
        # MoonRay's session is told of no drag: its command stays the four lines it reads.
        self.assertIn("if request.get('drag') and getattr(self,'xpu2_active',False) and mode=='delta':command+='drag\\n'", dispatch)

    def test_nothing_else_is_asked_of_modo_for_a_step(self):
        order = [self.tick.index(text) for text in ('if fast is not None:scene=fast', 'elif pulled is not None:scene=pulled', 'elif not blurred:\n                reading=clock.perf_counter()\n                scene = self._capture(')]
        self.assertEqual(order, sorted(order))
        self.assertIn('if held and fast is None and pulled is None:', self.tick)


if __name__ == '__main__':
    unittest.main()
