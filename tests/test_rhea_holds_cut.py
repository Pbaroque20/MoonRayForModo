# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2 RT with Rhea holds its meshes' cut for as long as the preview follows the scene (panel._refine_detail). The user,
2026-12-07, the mosquito scene: some releases showed "Preparing scene" for 12-14 s, stuck at about 45%. A view at rest
past moonlightipr_detail.rested's limits sent a new dicing camera, and XPU2 cut all 114 adaptive subdivision meshes
again (8-11 s, nothing rendering, its frame at rest stopped). XPU2 RT without Rhea still cuts anew at rest; realtime
switched on again (forget_sea) cuts from the view as it stands."""
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('lx', 'lxu', 'lxifc', 'modo'):
    sys.modules.setdefault(name, types.ModuleType(name))
source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
start = source.index('    def _refine_detail(self):')
end = source.index('    def _refine_ipr(self):')


class Fakes:
    """What _refine_detail reads: not dragging, a view far enough from the held camera, a scene diced by the screen."""
    def __enter__(self):
        package = types.ModuleType('moonray_modo')
        package.__path__ = []
        fakes = {'moonray_modo': package,
                 'moonray_modo.interaction': types.SimpleNamespace(dragging=lambda: False),
                 'moonray_modo.moonlightipr_scene': types.SimpleNamespace(LAST_REFINABLE=False),
                 'moonray_modo.moonlightipr_detail': types.SimpleNamespace(rested=lambda *a: True),
                 'moonray_modo.rdla': types.SimpleNamespace(LAST_CUT_BY_VIEW=True)}
        for name, module in fakes.items():
            if name != 'moonray_modo':
                setattr(package, name.split('.')[1], module)
        self.kept = {name: sys.modules.get(name) for name in fakes}
        sys.modules.update(fakes)
        return self

    def __exit__(self, *exc):
        for name, module in self.kept.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


class Off:
    def isChecked(self):
        return False

    def isActive(self):
        return False

    def start(self):
        pass


def panel(rhea):
    namespace = {'__package__': 'moonray_modo', '__name__': 'moonray_modo.panel'}
    exec('class Panel:\n' + source[start:end], namespace)
    held = namespace['Panel']()
    held.disposed, held._following, held.sent = False, True, []
    held.preview_lock = Off()
    held.release_timer = held.detail_timer = Off()
    held.renderer = types.SimpleNamespace(moonlightipr=None)
    held._output_busy = lambda: False
    held._engine = lambda: 'moonray'
    held._rhea_rt = lambda: rhea
    held._ipr_refine_scene = {'camera': {}, 'meshes': []}
    held._submit = held.sent.append
    held._failed = lambda text: None
    return held


class RheaHoldsCut(unittest.TestCase):
    def test_rhea_keeps_the_cut_at_rest(self):
        with Fakes():
            held = panel(rhea=True)
            held._refine_detail()
            self.assertEqual(held.sent, [])

    def test_xpu2_rt_without_rhea_still_cuts_anew(self):
        with Fakes():
            held = panel(rhea=False)
            held._refine_detail()
            self.assertEqual(len(held.sent), 1)
            self.assertTrue(held._detail_recut)

    def test_realtime_on_again_forgets_the_held_camera(self):
        from moonray_modo import moonlightipr_detail
        moonlightipr_detail.held_dicing({'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 5, 1]}, [], keep=True)
        self.assertIsNotNone(moonlightipr_detail._DICING['camera'])
        moonlightipr_detail.forget_sea()
        self.assertIsNone(moonlightipr_detail._DICING['camera'])


if __name__ == '__main__':
    unittest.main()
