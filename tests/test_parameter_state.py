# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Deferred value-color checks; no Modo or Qt required."""
import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'kit/MoonRayForModo/python'))
from moonray_modo import parameter_state as state

class ParameterState(unittest.TestCase):
    def test_scalar_default_and_reset(self):
        spec={'type':'Float','default':'0.5f'}
        self.assertEqual(state.color(.5,spec),state.DEFAULT_COLOR)
        self.assertEqual(state.color(.8,spec),state.EDITED_COLOR)
        self.assertEqual(state.color(.5,spec),state.DEFAULT_COLOR)
    def test_rgb_and_vector(self):
        spec={'type':'Rgb','default':'Rgb(0.2f, 0.3f, 0.4f)'}
        self.assertEqual(state.color([.2,.3,.4],spec),state.DEFAULT_COLOR)
        self.assertEqual(state.color([.2,.3,.9],spec),state.EDITED_COLOR)
    def test_file_bool_and_reference(self):
        for spec,default,changed in [({'type':'String','default':'""'},'',r'C:/texture.exr'),
                                     ({'type':'Bool','default':'false'},False,True),
                                     ({'type':'SceneObject*'},None,{'item':'camera'})]:
            self.assertEqual(state.color(default,spec),state.DEFAULT_COLOR)
            self.assertEqual(state.color(changed,spec),state.EDITED_COLOR)
    def test_connected_is_greyed_out(self):
        self.assertEqual(state.color(1,{'type':'Int','default':'1'},connected=True),state.CONNECTED_COLOR)
        self.assertEqual(state.color(5,{'type':'Int','default':'1'},connected=True),state.CONNECTED_COLOR)
    def test_a_state_and_a_colour_for_each(self):
        spec={'type':'Float','default':'0.5f'}
        self.assertEqual([state.state(.5,spec),state.state(.8,spec),state.state(.5,spec,connected=True),state.state(.8,spec,connected=True)],['','edited','connected','connected'])
        self.assertEqual(len({state.DEFAULT_COLOR,state.EDITED_COLOR,state.CONNECTED_COLOR}),3)
    def test_control_rounding_does_not_fake_edits(self):
        self.assertTrue(state.equal(.333333,1/3))
        self.assertFalse(state.equal(.333334,1/3))
        self.assertFalse(state.equal(1e12,1e12+1))
    def test_declared_arrays(self):
        self.assertEqual(state.color([0.,1.],{'type':'FloatVector','default':'{0.0f, 1.0f}'}),state.DEFAULT_COLOR)

if __name__=='__main__':unittest.main()
