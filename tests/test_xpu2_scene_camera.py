# SPDX-License-Identifier: Apache-2.0
"""XPU2 takes a scene's camera and layer as MoonRay does: SceneVariables' camera, else the first camera made
(SceneContext::getPrimaryCamera), and its layer, else the first layer found (SceneVariables::getLayer). It read
SceneVariables' alone, so a scene naming neither (the example scenes, given to moonray_xpu2 render) went to MoonRay
saying "Perspective camera required", though it held a perspective camera. The user, 2026-12-20: "fix the xpu2 camera
default"."""
from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCENE = ROOT / 'xpu2/interactive/cpu_scene.h'
SESSION = ROOT / 'xpu2/interactive/xpu2_session.cc'


class XPU2SceneCamera(unittest.TestCase):
    def test_the_camera_and_layer_as_moonray_chooses_them(self):
        scene = SCENE.read_text(encoding='utf-8')
        self.assertIn('inline const rdl::SceneObject* sceneCamera(const rdl::SceneContext& context){return context.getPrimaryCamera();}',
                      scene)
        self.assertIn('inline const rdl::SceneObject* sceneLayer(const rdl::SceneContext& context){return context.getSceneVariables().getLayer();}',
                      scene)

    def test_nothing_reads_them_from_scene_variables_alone(self):
        for path in (SCENE, SESSION):
            text = path.read_text(encoding='utf-8')
            self.assertFalse(re.search(r'get<rdl::SceneObject\*>\(sv, *"camera"\)', text), path.name)
            self.assertFalse(re.search(r'get<rdl::SceneObject\*>\(sv, *"layer"\)|sv\.get<rdl::SceneObject\*>\("layer"\)', text), path.name)
            self.assertNotIn('getSceneVariables().get(rdl::SceneVariables::sCamera)', text, path.name)
        self.assertEqual(SESSION.read_text(encoding='utf-8').count('sceneCamera(*source)'), 2)
        self.assertIn('sceneLayer(*source)', SESSION.read_text(encoding='utf-8'))

    def test_a_scene_with_no_camera_says_so(self):
        scene = SCENE.read_text(encoding='utf-8')
        self.assertIn('need(camera,"No camera in the scene");need(paths||camera->getSceneClass().getName()=="PerspectiveCamera",'
                      '"Perspective camera required");', scene)


if __name__ == '__main__':
    unittest.main()
