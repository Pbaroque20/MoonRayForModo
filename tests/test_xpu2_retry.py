# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A render started by hand gives XPU2 another try after it left the session to MoonRay XPU (persistent.retry_xpu2)."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from test_bucket_settings import persistent_session
from moonray_modo import native


class XPU2Retry(unittest.TestCase):
    def state(self, refused):
        calls = []
        state = SimpleNamespace(running=lambda: True, signature=('runtime', 0, 'auto', 0, None) + native.source_switches() + (native.xpu2(),),
                                stopping=False, sent=None, xpu2_refused=refused,
                                process=SimpleNamespace(kill=lambda: calls.append('restart')),
                                _dispatch=lambda: calls.append('dispatch'), idle=SimpleNamespace(cancel=lambda: None))
        return state, calls

    def test_a_render_by_hand_restarts_a_session_xpu2_left(self):
        Session = persistent_session()
        state, calls = self.state('ended unexpectedly')
        Session.retry_xpu2(state)
        Session.submit(state, 'scene', 'runtime', 0, 'auto', 1, 0)
        self.assertEqual(calls, ['restart'])
        self.assertIsNone(state.xpu2_refused)
        # Asked once: the next update goes to the session started again, as any other.
        state.stopping = False
        Session.submit(state, 'scene', 'runtime', 0, 'auto', 2, 0)
        self.assertEqual(calls, ['restart', 'dispatch'])

    def test_without_a_refusal_nothing_starts_again(self):
        Session = persistent_session()
        state, calls = self.state(None)
        Session.retry_xpu2(state)
        Session.submit(state, 'scene', 'runtime', 0, 'auto', 1, 0)
        self.assertEqual(calls, ['dispatch'])

    def test_an_update_not_by_hand_keeps_the_refusal(self):
        Session = persistent_session()
        state, calls = self.state('it does not render this scene')
        Session.submit(state, 'scene', 'runtime', 0, 'auto', 1, 0)
        self.assertEqual(calls, ['dispatch'])
        self.assertEqual(state.xpu2_refused, 'it does not render this scene')


class LeftForAVintageCamera(unittest.TestCase):
    """A scene seen through a dwVintageCamera whose glass XPU2 does not trace is MoonRay's by what it is
    (persistent.VINTAGE_OPTICS), and only while it is."""
    THROUGH, OTHER = 'local camera = VintageCamera("/modo/camera") {', 'local camera = PerspectiveCamera("/modo/camera") {'
    state = XPU2Retry.state

    def setUp(self):
        self.traces = False
        held = patch.object(native, 'xpu2_traces_glass', lambda: self.traces)
        held.start()
        self.addCleanup(held.stop)

    def left(self):
        Session = persistent_session()
        reason = Session.submit.__globals__['VINTAGE_OPTICS']
        state, calls = self.state(reason)
        return Session, reason, state, calls

    def test_by_hand_the_scene_is_not_loaded_again_for_nothing(self):
        Session, reason, state, calls = self.left()
        Session.retry_xpu2(state)
        Session.submit(state, self.THROUGH, 'runtime', 0, 'auto', 1, 0)
        self.assertEqual((calls, state.xpu2_refused), (['dispatch'], reason))

    def test_another_camera_gives_it_back_without_being_asked(self):
        Session, reason, state, calls = self.left()
        Session.submit(state, self.OTHER, 'runtime', 0, 'auto', 1, 0)
        self.assertEqual((calls, state.xpu2_refused), (['restart'], None))
        # And where no MoonRay is running, the next one started is XPU2.
        Session, reason, state, calls = self.left()
        state.running = lambda: False
        state._launch = lambda: calls.append(('launch', state.xpu2_refused))
        Session.submit(state, self.OTHER, 'runtime', 0, 'auto', 1, 0)
        self.assertEqual(calls, [('launch', None)])

    def test_a_preference_changed_starts_it_again_as_moonrays(self):
        Session, reason, state, calls = self.left()
        Session.submit(state, self.THROUGH, 'runtime', 4, 'auto', 1, 0)
        self.assertEqual((calls, state.xpu2_refused), (['restart'], reason))

    def test_xpu2_keeps_the_one_whose_glass_it_traces(self):
        # The camera made, or chosen, while XPU2 renders the preview: MoonRay takes the scene over from an XPU2 that does not
        # trace its glass, and it is a scene as any other to one that does.
        Session, reason, _, _ = self.left()
        for traces, done, refused, notices in ((False, ['restart'], reason, 1), (True, ['dispatch'], None, 0)):
            self.traces = traces
            said, (state, calls) = [], self.state(None)
            state.xpu2_active, state.xpu2_isa = True, native.cpu_instruction_set()
            state.status = SimpleNamespace(emit=said.append)
            Session.submit(state, self.THROUGH, 'runtime', 0, 'auto', 1, 0)
            self.assertEqual((calls, state.xpu2_refused, len(said)), (done, refused, notices), traces)


class AfterAFallback(unittest.TestCase):
    running = False

    """MoonRay taking over from XPU2 once the scene was applied: its text holds the meshes' fingerprints alone, so that started
    from it every mesh came out empty (the geometry gone, the picture white)."""

    def launch(self, text, prepared, again):
        Session = persistent_session()
        module = Session._launch.__globals__
        written = []

        class Rewrite:
            def __init__(self, request, parent=None):
                written.append(request)
                self.finished = SimpleNamespace(connect=lambda slot: None)

            def isRunning(self):
                return False

            def start(self):
                pass

        held, module['_Rewrite'] = module.get('_Rewrite'), Rewrite
        self.addCleanup(module.__setitem__, '_Rewrite', held)
        class Started(Exception):
            pass

        def started():
            written.append('started')
            raise Started  # the launch itself is not what is asked here

        state = SimpleNamespace(closed=False, running=lambda: self.running, latest=dict(text=text, prepared=prepared, again=again),
                                status=SimpleNamespace(emit=lambda *a: None), _release_mappings=started,
                                clear_to_start=lambda: True, xpu2_chosen=lambda: False)
        state._write_again = lambda request: Session._write_again(state, request)
        try:
            Session._launch(state)
        except Started:
            pass
        return written

    def test_a_scene_applied_is_written_again_first(self):
        written = self.launch('RdlMeshGeometry("m") {\n  -- rdlb ["vertex_list_0"] abc\n}', None, ('arguments',))
        self.assertEqual(len(written), 1)
        self.assertNotEqual(written[0], 'started')

    def test_a_session_started_meanwhile_is_left_alone(self):
        self.running = True
        self.assertEqual(self.launch('RdlMeshGeometry("m") {}', dict(binary=b'x'), None), [])

    def test_a_scene_with_its_parts_starts_at_once(self):
        self.assertEqual(self.launch('RdlMeshGeometry("m") {\n  -- rdlb ["vertex_list_0"] abc\n}', dict(binary=b'x'), ('arguments',))[0], 'started')

    def test_a_scene_all_in_its_text_starts_at_once(self):
        self.assertEqual(self.launch('RdlMeshGeometry("m") {}', None, ('arguments',))[0], 'started')


if __name__ == '__main__':
    unittest.main()
