# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A step of a drag MoonLightIPR follows is shaded as a material preview: the kit marks its scene (SCENE_DRAG), and the
session renders it with its direct light and one bounce, one light a sample, eight glass crossings and no fog scattering.
The release's full render is a scene without the mark, so every setting comes back with it."""
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    return (ROOT / path).read_text(encoding='utf-8')


class DragShading(unittest.TestCase):
    def test_the_kit_marks_a_drag_step(self):
        scene = read('kit/MoonRayForModo/python/moonray_modo/moonlightipr_scene.py')
        self.assertIn('SCENE_DRAG = 64', scene)
        self.assertIn("SCENE_DRAG if scene.get('_drag') else 0", scene)
        # The step's scene keeps the mark it is sent with; the release's settled scene drops it.
        self.assertIn("if drag:snapshot=dict(request['snapshot'],_flat_out=True)", read('kit/MoonRayForModo/python/moonray_modo/render.py'))
        self.assertIn("scene.pop('_drag',None)", read('kit/MoonRayForModo/python/moonray_modo/panel.py'))

    def test_the_session_cuts_the_step_to_a_material_preview(self):
        loader = read('moonlightipr/session/scene_loader.cpp')
        self.assertIn('SCENE_DRAG = 64,', loader)
        self.assertIn('renderer.setDragShading(drag);', loader)
        self.assertIn('renderer.setMaxDepth(std::min(head.maxDepth, 1u), std::min(head.maxDiffuseDepth, 1u), std::min(head.maxGlossyDepth, 1u), 0u, presenceShadows,', loader)
        # Glass as at rest: two crossings, one wall of a jar, left all glass that has a second one black in a drag.
        self.assertIn('std::min(head.maxMirrorDepth, dragGlass)', loader)
        self.assertIn('getenv("MOONLIGHTIPR_DRAG_GLASS"); return v ? uint32_t(std::strtoul(v, nullptr, 10)) : 8u; }();', loader)
        # Of a scene loaded whole and of a step laid over one alike.
        self.assertEqual(loader.count('    finish(head);\n'), 2)

    def test_one_light_a_sample_while_dragging(self):
        renderer = read('moonlightipr/src/renderer.cpp')
        self.assertIn('impl->params.lightPick = impl->lightPickScene || (impl->dragShading && count > 1);', renderer)
        self.assertIn('impl->params.lightPick = impl->lightPickScene || (on && impl->params.lightCount > 1);', renderer)
        # A scene with no lights (lit by its environment) never picks one: the kernel would read past the table.
        self.assertNotIn('impl->params.lightPick = impl->lightPickScene || on;', renderer)
        self.assertIn('void setDragShading(bool on);', read('moonlightipr/include/moonlightipr/moonlightipr.h'))


if __name__ == '__main__':
    unittest.main()
