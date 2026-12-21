# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A MoonRay XPU preview stopped part way (by hand, or by Smart Render) keeps its Alpha and Environment background with
its beauty and the denoiser's guides, so that Save Image's PNG offers its alpha as a finished render's does. The user,
2026-12-21, the dragon test scene: "xpu moonray didn't save alpha but switched to xpu2 and the dialogue popped up".
They are asked for after the beauty and not waited for: out of time without them, the picture is kept as before. No
Modo."""
import pathlib
import textwrap
import types
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
RENDER = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/render.py').read_text(encoding='utf-8')


def method(name):
    start = RENDER.index('    def %s(self' % name)
    end = RENDER.index('\n    def ', start + 10)
    space = {}
    exec(textwrap.dedent(RENDER[start:end]), space)
    return space[name]


def renderer(gather):
    kept = {}
    held = types.SimpleNamespace(gather=gather, closed=False, canceled=False, active={'runtime': 'rt', 'snapshot': {}},
                                 backend_status='', kept=types.SimpleNamespace(emit=lambda done: kept.setdefault('emitted', done)))
    held.buffers = types.SimpleNamespace(keep=lambda pictures, *rest: kept.setdefault('pictures', pictures) is not None)
    held.session = types.SimpleNamespace(select_view=lambda key: None)
    held.stop = lambda keep=False: kept.setdefault('stopped', keep)
    return held, kept


PICTURE = (2, 1, b'\0' * 24)


class StopKeepsAlpha(unittest.TestCase):
    gathered = staticmethod(method('_gathered'))

    def test_the_alpha_and_environment_are_asked_for_after_the_beauty(self):
        keep = RENDER[RENDER.index('    def keep_progress(self):'):]
        keep = keep[:keep.index('\n    def ', 10)]
        self.assertIn("extra=[key for key in ('alpha','environment_background') if key in (getattr(self,'preview_files',None) or {})]", keep)
        self.assertLess(keep.index("+['beauty']"), keep.index('views+=extra'))
        self.assertIn("'needed':set(views)-set(extra)", keep)

    def test_all_in_keeps_them_all(self):
        gather = {'got': {'beauty': [PICTURE], 'denoise_albedo': [PICTURE], 'denoise_normal': [PICTURE], 'alpha': [PICTURE]},
                  'needed': {'beauty', 'denoise_albedo', 'denoise_normal'}}
        held, kept = renderer(gather)
        self.gathered(held, gather, True)
        self.assertEqual(set(kept['pictures']), {'beauty', 'denoise_albedo', 'denoise_normal', 'alpha'})
        self.assertTrue(kept['emitted'])

    def test_out_of_time_without_the_alpha_keeps_the_rest(self):
        gather = {'got': {'beauty': [PICTURE], 'denoise_albedo': [PICTURE], 'denoise_normal': [PICTURE]},
                  'needed': {'beauty', 'denoise_albedo', 'denoise_normal'}}
        held, kept = renderer(gather)
        self.gathered(held, gather, False)
        self.assertEqual(set(kept['pictures']), {'beauty', 'denoise_albedo', 'denoise_normal'})
        self.assertTrue(kept['emitted'])

    def test_out_of_time_without_the_beauty_keeps_nothing_as_before(self):
        gather = {'got': {'denoise_albedo': [PICTURE], 'denoise_normal': [PICTURE]},
                  'needed': {'beauty', 'denoise_albedo', 'denoise_normal'}}
        held, kept = renderer(gather)
        self.gathered(held, gather, False)
        self.assertNotIn('pictures', kept)
        self.assertFalse(kept['emitted'])


if __name__ == '__main__':
    unittest.main()
