# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's transform tools in the preview's picture, drawn offscreen without Modo (transform_tool): each tool's handles over a light and
a dark ground, one of them under the pointer. Kept as <folder>/handles.png; how long they take to draw is said.

    tools/check_transform_handles.py <folder>, with Modo's Python (PySide2) as tools/check_colour_popup.py says."""
import os
import pathlib
import sys
import time
import types
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODO = pathlib.Path(r'C:\Program Files\Modo16.1v9\modo')
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
os.environ.setdefault('QT_QPA_PLATFORM_PLUGIN_PATH', str(MODO / 'qtplugins/platforms'))
for folder in (MODO, MODO / 'resrc/python3kit/extra64'):
    if folder.is_dir() and hasattr(os, 'add_dll_directory'):
        os.add_dll_directory(str(folder))
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
for name in ('lx', 'modo'):
    sys.modules.setdefault(name, mock.MagicMock())

from PySide2 import QtCore, QtGui, QtWidgets  # noqa: E402

app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
from moonray_modo import action_center, transform_tool, transform_widget as widget  # noqa: E402

WIDE, HIGH = 300, 260
CAMERA = {'matrix': [0.88, 0.0, -0.475, 0, -0.2, 0.907, -0.37, 0, 0.431, 0.421, 0.798, 0, 1.6, 1.7, 3.2, 1], 'focal_mm': 50, 'film_mm': 36}


def drawn(tool, lit, ground):
    """A tool's handles as the preview paints them, over a ground."""
    view = types.SimpleNamespace(image_rect=lambda: QtCore.QRectF(0, 0, WIDE, HIGH), width=lambda: WIDE, height=lambda: HIGH)
    held = types.SimpleNamespace(view=view, pull=None, drawn=(None, None, None), stood=(tool,), seen=(CAMERA, WIDE, HIGH, (0.0, 0.0, float(WIDE), float(HIGH))),
                                 stand=action_center.Stand([0.2, 0.25, 0.3], widget.matrix_of((0.0, 0.3, 0.0), 'zxy'), action_center.GROUP))
    for name in ('paint', '_drawn', '_draw', '_framed'):
        setattr(held, name, types.MethodType(getattr(transform_tool.TransformTool, name), held))
    held.found = widget.handles(held._framed(), widget.TOOLS[tool])
    held.over = next((h for h in held.found if (h.kind, h.axes) == lit), None)
    image = QtGui.QImage(WIDE, HIGH, QtGui.QImage.Format_RGB32)
    image.fill(QtGui.QColor(ground))
    painter = QtGui.QPainter(image)
    begun = time.perf_counter()
    held.paint(painter)
    first = time.perf_counter()
    held.paint(painter)
    again = time.perf_counter()
    painter.end()
    return image, 1000 * (first - begun), 1000 * (again - first)


out = pathlib.Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)
tools = (('TransformMove', ('move', (0,))), ('TransformRotate', ('rotate', (1,))), ('TransformScale', ('scale', (2,))), ('Transform', ('move', (1,))))
sheet = QtGui.QImage(WIDE * len(tools), HIGH * 2, QtGui.QImage.Format_RGB32)
painter = QtGui.QPainter(sheet)
for row, ground in enumerate(('#3a3f46', '#dcdad5')):
    for column, (tool, lit) in enumerate(tools):
        image, first, again = drawn(tool, lit, ground)
        painter.drawImage(column * WIDE, row * HIGH, image)
        if not row:
            print('%-16s drawn in %.2f ms, laid on again in %.3f ms' % (tool, first, again))
painter.end()
sheet.save(str(out / 'handles.png'))
print(out / 'handles.png')
