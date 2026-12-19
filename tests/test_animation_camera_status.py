# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Render Animation's window shows what the camera rendered through has on (the user, 2026-12-16: "show the user the
status of motion blur and depth of field for the active camera"): animation.camera_status, a line a camera, a Camera
Sequence's cameras each with their frames, and Motion Blur in Render Settings, which blurs every camera."""
import pathlib
import sys
import types
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
import moonray_modo  # noqa: E402  (the package itself, before load's stand-ins: patch.dict takes back what it adds)


def load():
    qt = types.ModuleType('PySide2')
    qt.QtCore = types.ModuleType('QtCore')
    qt.QtCore.QObject = object
    with mock.patch.dict(sys.modules, {'PySide2': qt, 'PySide2.QtCore': qt.QtCore, 'lx': types.ModuleType('lx'),
                                       'moonray_modo.host': types.ModuleType('moonray_modo.host')}):
        sys.modules.pop('moonray_modo.animation', None)
        from moonray_modo import animation
    sys.modules.pop('moonray_modo.animation', None)
    return animation


animation = load()


class Camera(SimpleNamespace):
    pass


def world(cameras, render, keys=None, every=False):
    """Stand-ins for Modo, the kit's settings and its Camera Sequence: cameras by name, each its channels."""
    host = types.ModuleType('moonray_modo.host')
    host.channel = lambda item, name, default=None: item.channels.get(name, default)
    host.rendered_camera = lambda scene: cameras[render]
    properties = types.ModuleType('moonray_modo.properties')
    properties.scene_settings = lambda: {'final_motion': every}
    sequence = types.ModuleType('moonray_modo.camera_sequence')
    sequence.keyed = lambda scene, frame: (cameras[keys(frame)], False) if keys else None
    entities = types.ModuleType('moonray_modo.entities')
    entities.class_of = lambda item: None
    entities.CHANNEL_PREFIX = 'mr_'
    modo = types.ModuleType('modo')
    modo.Scene = lambda: SimpleNamespace(item=lambda identity: cameras[identity])
    return {'moonray_modo.host': host, 'moonray_modo.properties': properties, 'moonray_modo.camera_sequence': sequence,
            'moonray_modo.entities': entities, 'modo': modo}


def cam(name, blur=0, dof=0):
    return Camera(name=name, channels={'motionBlur': blur, 'dof': dof})


class CameraStatus(unittest.TestCase):
    def run_status(self, stubs, first=1, last=10, step=1, camera=None):
        # The package's own attributes too: `from . import properties` takes the attribute where another test has already
        # imported the real module (the full suite).
        package = sys.modules['moonray_modo']
        names = {name.split('.')[1]: module for name, module in stubs.items() if name.startswith('moonray_modo.')}
        with mock.patch.dict(sys.modules, stubs), mock.patch.object(animation, 'host', stubs['moonray_modo.host']), \
                mock.patch.multiple(package, create=True, **names):
            return animation.camera_status(first, last, step, camera=camera)

    def test_one_camera(self):
        cameras = {'Camera': cam('Camera', blur=1, dof=0)}
        self.assertEqual(self.run_status(world(cameras, 'Camera')), 'Camera: motion blur on (camera), depth of field off')

    def test_render_settings_no_longer_blur_every_camera(self):
        # The camera alone says (the user, 2026-12-18: Render Settings' Motion Blur removed, "that is determined by the
        # camera and preview prefs"); a Motion Blur left set in an older scene's settings blurs nothing.
        cameras = {'Camera': cam('Camera', blur=0, dof=1)}
        self.assertEqual(self.run_status(world(cameras, 'Camera', every=True)), 'Camera: motion blur off, depth of field on')

    def test_a_camera_sequence_by_its_cuts(self):
        cameras = {'Wide': cam('Wide', blur=1), 'Close': cam('Close', dof=1)}
        text = self.run_status(world(cameras, 'Wide', keys=lambda f: 'Wide' if f <= 4 else 'Close'))
        self.assertEqual(text.splitlines(), ['Wide: motion blur on (camera), depth of field off (frames 1-4)',
                                             'Close: motion blur off, depth of field on (frames 5-10)'])

    def test_a_camera_chosen_for_every_frame(self):
        # Render Animation's Render through (the user, 2026-12-17): one camera for every frame, past a Camera Sequence.
        cameras = {'Wide': cam('Wide', blur=1), 'Close': cam('Close', dof=1)}
        text = self.run_status(world(cameras, 'Wide', keys=lambda f: 'Wide' if f <= 4 else 'Close'), camera='Close')
        self.assertEqual(text, 'Close: motion blur off, depth of field on')

    def test_in_the_window(self):
        dialog = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/output_dialog.py').read_text(encoding='utf-8')
        self.assertIn("form.addRow('Camera',self.camera)", dialog)
        self.assertIn("form.addRow('Render through',self.through)", dialog)
        self.assertIn('self.camera_status(self.first.value(),self.last.value(),self.step.value(),camera=self.through.currentData() or None)', dialog)
        self.assertIn("'camera':self.through.currentData() or ''", dialog)
        tools = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/panel_tools.py').read_text(encoding='utf-8')
        self.assertIn('camera_status=camera_status, cameras=cameras)', tools)
        self.assertEqual(tools.count('through=dialog.through.currentData() or None'), 2)
        anim = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/animation.py').read_text(encoding='utf-8')
        self.assertIn('with host.by_engine(self.panel._engine()),host.through(self.through):', anim)


if __name__ == '__main__':
    unittest.main()
