# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The orange outline a mesh clicked in the preview shows for a moment with Camera Navigation in RT on (selection_outline;
the user, 2026-12-18: "an orange 2 pixel outline fades in and out that borders the mesh"). The drawing itself (Qt) was
pictured offscreen with Modo's own Qt; here, that the mesh lands in the picture where its pixels are (the inverse of
the pick's ray), the fade, and the wiring."""
import re
import sys
import unittest
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import focus, selection_outline as so


def camera(**extra):
    held = {'matrix': [0.8, 0.0, -0.6, 0, 0.0, 1.0, 0.0, 0, 0.6, 0.0, 0.8, 0, 1.0, 2.0, 5.0, 1], 'film_mm': 36.0, 'focal_mm': 50.0}
    held.update(extra)
    return held


class Projection(unittest.TestCase):
    def check(self, held, width=640, height=360):
        project = so.projector(held, width, height)
        for u, v in ((0.5, 0.5), (0.1, 0.2), (0.93, 0.71), (0.0, 1.0)):
            eye, direction = focus.ray(held, width, height, u, v)
            point = [eye[k] + 3.7 * direction[k] for k in range(3)]
            got = project(point)
            self.assertAlmostEqual(got[0], u, places=9)
            self.assertAlmostEqual(got[1], v, places=9)

    def test_it_undoes_the_picks_ray(self):
        self.check(camera())

    def test_with_the_films_offset_and_the_pixels_aspect(self):
        self.check(camera(film_offset=[1.5, -0.8], pixel_aspect=1.25), 800, 400)

    def test_through_an_orthographic_camera(self):
        self.check(camera(projection='ortho', ortho_width=7.0))

    def test_behind_the_camera_is_nowhere(self):
        project = so.projector(camera(), 640, 360)
        eye, direction = focus.ray(camera(), 640, 360, 0.5, 0.5)
        self.assertIsNone(project([eye[k] - 2.0 * direction[k] for k in range(3)]))


class Faces(unittest.TestCase):
    def scene(self):
        return {'camera': {'matrix': [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 5, 1], 'film_mm': 36.0, 'focal_mm': 50.0},
                'width': 640, 'height': 360}

    def test_a_square_lands_in_the_middle_of_the_picture(self):
        mesh = {'vertices': [[-0.5, -0.5, 0], [0.5, -0.5, 0], [0.5, 0.5, 0], [-0.5, 0.5, 0]], 'faces': [[0, 1, 2, 3]]}
        faces = so.screen_faces(self.scene(), mesh, 0, (640, 360))
        xs = [x for x, _ in faces[0]]
        ys = [y for _, y in faces[0]]
        self.assertAlmostEqual((min(xs) + max(xs)) / 2, 320, places=6)
        self.assertAlmostEqual((min(ys) + max(ys)) / 2, 180, places=6)
        # 1 unit across at 5 units, a 50 mm lens on 36 mm of film: 640 * 50 / 36 / 5 pixels.
        self.assertAlmostEqual(max(xs) - min(xs), 640 * 50 / 36 / 5, places=6)

    def test_the_placement_picked_is_the_one_outlined(self):
        mesh = {'vertices': [[0, 0, 0], [0.1, 0, 0], [0, 0.1, 0]], 'faces': [[0, 1, 2]],
                'instances': [[1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, -1, 0, 0, 1], [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 1, 0, 0, 1]]}
        left = so.screen_faces(self.scene(), mesh, 0, (640, 360))[0][0][0]
        right = so.screen_faces(self.scene(), mesh, 1, (640, 360))[0][0][0]
        self.assertLess(left, 320)
        self.assertGreater(right, 320)

    def test_behind_or_too_heavy_is_not_outlined(self):
        behind = {'vertices': [[0, 0, 6], [1, 0, 6], [0, 1, 6]], 'faces': [[0, 1, 2]]}
        self.assertIsNone(so.screen_faces(self.scene(), behind, 0, (640, 360)))
        heavy = {'vertices': [[0, 0, 0]], 'faces': [[0, 0, 0]] * (so.MOST_FACES + 1)}
        self.assertIsNone(so.screen_faces(self.scene(), heavy, 0, (640, 360)))


class Fade(unittest.TestCase):
    def test_in_held_and_out(self):
        self.assertEqual(so.opacity_at(0.0), 0.0)
        self.assertAlmostEqual(so.opacity_at(so.FADE_IN / 2), 0.5)
        self.assertEqual(so.opacity_at(so.FADE_IN + so.HOLD / 2), 1.0)
        self.assertAlmostEqual(so.opacity_at(so.FADE_IN + so.HOLD + so.FADE_OUT / 2), 0.5)
        self.assertEqual(so.opacity_at(so.FADE_IN + so.HOLD + so.FADE_OUT + 0.1), 0.0)

    def test_it_waits_while_modo_is_busy(self):
        # Modo took 2 s to show a selection: the outline goes on from where it was, not to its end.
        shown = so.later(so.later(so.FADE_IN / 2, 0.016), 2.0)
        self.assertAlmostEqual(shown, so.FADE_IN / 2 + 0.016 + so.STEP)
        self.assertGreater(so.opacity_at(shown), 0.5)

    def test_two_pixels_in_modos_orange(self):
        self.assertEqual(so.WIDTH, 2)
        self.assertEqual(so.ORANGE, (244, 156, 28))


class Held(unittest.TestCase):
    def test_no_picture_is_made_of_bytes_nobody_holds(self):
        # A QImage only points at its pixels. Made of bytes without a name it reads memory already given back: with a large picture
        # that ended Modo (2026-12-29). Drawn by tools/check_takes.py, with Qt.
        loose = re.compile(r"QImage\(\s*(?:bytes\(|bytearray\(|b'|[\w.\[\]()]*\.(?:tobytes|read|read_bytes|join|getvalue)\()")
        self.assertTrue(loose.search('QtGui.QImage(bytes(made), w, h)') and loose.search('QImage(numbers.tobytes(), w, h)'))
        for path in sorted((ROOT / 'kit/MoonRayForModo').rglob('*.py')):
            self.assertIsNone(loose.search(path.read_text(encoding='utf-8')), path.name)


class Wired(unittest.TestCase):
    def test_a_click_with_navigation_outlines_what_it_selects(self):
        panel = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        # Before Modo is told of the selection, which may take it a second to show in a heavy scene.
        outlined = panel.index("outlined=self._outline_selected(scene,mesh,number) if clicked else ''")
        self.assertLess(outlined, panel.index("lx.eval('select.item {%s} add'%identity)", outlined))
        self.assertIn('image=selection_outline.picture(scene,mesh,number,size)', panel)
        self.assertIn("self._outline=selection_outline.outline_class()(self.preview)", panel)
        self.assertIn('self._outline.show_outline(image,rect)', panel)

    def test_the_preview_paints_it_itself(self):
        """No widget over the picture: with one, all of Modo's window was painted anew beneath it at each step of its fade, and flickered."""
        outline = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/selection_outline.py').read_text(encoding='utf-8')
        self.assertNotIn('QtWidgets', outline)
        viewer = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/viewer.py').read_text(encoding='utf-8')
        painted = viewer.split('    def paintGL(self):')[1].split('    def _paint_xpu_tiles')[0]
        self.assertLess(painted.index('self.transform.paint(painter)'), painted.index('self.outline.paint(painter)'))
        self.assertLess(painted.index('self.outline.paint(painter)'), painted.index('painter.end()'))


if __name__ == '__main__':
    unittest.main()
