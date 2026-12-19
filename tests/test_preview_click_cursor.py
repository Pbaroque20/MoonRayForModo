# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The preview's cursor for a click that selects (the user, 2026-12-18: "change click icon, which is a grabbing hand,
into an index point for camera nav in preview window"): with Camera Navigation in RT on, a left press in the picture
shows a pointing hand, and the grabbing hand once it moves far enough to be a pan; without it, and for the middle
button, the grabbing hand as before. The Qt checks need the Modo-compatible PySide2 and are skipped without it."""
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
try:
    from PySide2 import QtCore, QtGui, QtWidgets
except ImportError:
    QtCore = QtGui = QtWidgets = None


class PanelSaysWhen(unittest.TestCase):
    def test_the_panel_sets_click_selects_on_each_press(self):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel.py').read_text(encoding='utf-8')
        start = text.index('    def _click_select(self,event):')
        body = text[start:text.index('\n    # An Alt+click', start)]
        self.assertIn('self.preview.click_selects=self._select_press is not None', body)

    def test_the_viewer_knows_a_click_from_a_pan(self):
        text = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/viewer.py').read_text(encoding='utf-8')
        self.assertIn('QtCore.Qt.PointingHandCursor if pointing else QtCore.Qt.ClosedHandCursor', text)
        self.assertIn('CLICK_PIXELS = 6', text)


@unittest.skipIf(QtWidgets is None, 'Requires the Modo-compatible PySide2 environment')
class PressCursor(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
        for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
            sys.modules.setdefault(name, types.ModuleType(name))
        from moonray_modo.viewer import SoftwarePreview
        cls.Preview = SoftwarePreview

    def setUp(self):
        self.view = self.Preview()
        self.view.resize(200, 100)
        image = QtGui.QImage(200, 100, QtGui.QImage.Format_RGB32)
        image.fill(QtGui.QColor(40, 40, 40))
        self.view.set_image(image)

    def tearDown(self):
        self.view.deleteLater()

    def mouse(self, kind, x, y, button=None):
        button = button or QtCore.Qt.LeftButton
        held = QtCore.Qt.NoButton if kind == QtCore.QEvent.MouseButtonRelease else button
        event = QtGui.QMouseEvent(kind, QtCore.QPointF(x, y), button, held, QtCore.Qt.NoModifier)
        {QtCore.QEvent.MouseButtonPress: self.view.mousePressEvent, QtCore.QEvent.MouseMove: self.view.mouseMoveEvent,
         QtCore.QEvent.MouseButtonRelease: self.view.mouseReleaseEvent}[kind](event)

    def shape(self):
        return self.view.cursor().shape()

    def test_a_press_that_selects_points(self):
        self.view.click_selects = True
        self.mouse(QtCore.QEvent.MouseButtonPress, 50, 50)
        self.assertEqual(self.shape(), QtCore.Qt.PointingHandCursor)
        self.mouse(QtCore.QEvent.MouseMove, 52, 51)
        self.assertEqual(self.shape(), QtCore.Qt.PointingHandCursor, 'a click may wobble a little')
        self.mouse(QtCore.QEvent.MouseMove, 70, 50)
        self.assertEqual(self.shape(), QtCore.Qt.ClosedHandCursor, 'a pan grabs')
        self.mouse(QtCore.QEvent.MouseButtonRelease, 70, 50)
        self.assertEqual(self.shape(), QtCore.Qt.ArrowCursor)

    def test_a_press_without_camera_navigation_grabs(self):
        self.view.click_selects = False
        self.mouse(QtCore.QEvent.MouseButtonPress, 50, 50)
        self.assertEqual(self.shape(), QtCore.Qt.ClosedHandCursor)

    def test_the_middle_button_grabs(self):
        self.view.click_selects = True
        self.mouse(QtCore.QEvent.MouseButtonPress, 50, 50, QtCore.Qt.MiddleButton)
        self.assertEqual(self.shape(), QtCore.Qt.ClosedHandCursor)


if __name__ == '__main__':
    unittest.main()
