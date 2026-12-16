# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Modo's own light links split instances into meshes of their own only where an instance is an item of its own (a Modo
mesh instance, in its own groups). A replicator's copies are its item's, linked as it is, and stay instances: every
instance in a scene with Modo light links was split before, a replicator's 2,652 copies of 7 meshes going to XPU2 as as
many meshes (the user's scene, 2026-12-16)."""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import rdla  # noqa: E402


def scene(meshes, native=True, production=None):
    return {'meshes': meshes, 'native_light_links': {'lights': {'light1': {}}} if native else {},
            'production': {'objects': production or {}}}


class LightLinkInstances(unittest.TestCase):
    def test_a_replicators_copies_stay_instances(self):
        copies = {'name': 'r', 'source_item': 'replicator834', 'instance_ids': ['replicator834|p%d' % i for i in range(3)]}
        self.assertEqual(rdla._expanded_for_links(scene([copies])), set())

    def test_mesh_instances_are_split(self):
        mesh = {'name': 'm', 'source_item': 'mesh1', 'instance_ids': ['mesh1', 'meshInst2', 'meshInst3']}
        self.assertEqual(rdla._expanded_for_links(scene([mesh])), {'mesh1', 'meshInst2', 'meshInst3'})

    def test_without_modo_links_nothing_is_split(self):
        mesh = {'name': 'm', 'source_item': 'mesh1', 'instance_ids': ['mesh1', 'meshInst2']}
        self.assertEqual(rdla._expanded_for_links(scene([mesh], native=False)), set())

    def test_moonray_light_links_still_split_their_items(self):
        production = {'meshInst2': {'link_enabled': True}}
        self.assertEqual(rdla._expanded_for_links(scene([], native=False, production=production)), {'meshInst2'})


if __name__ == '__main__':
    unittest.main()
