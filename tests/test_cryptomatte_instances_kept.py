# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""An instancer's Cryptomatte IDs are kept from one write to the next while its instances and what names them are the
same (2026-12-08): a replicator's 133809 instances were named, hashed and looked up at every realtime camera move, 17 s
of the 19.8 s the scene's text took in a tester's jellies, 5 s after the first fixes. The IDs themselves are unchanged."""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import cryptomatte  # noqa: E402


def scene(name='Jelly'):
    return {'cryptomatte_objects': {'replicator1': {'name': name}}, 'custom_aovs': [{'kind': 'cryptomatte'}]}


class Kept(unittest.TestCase):
    def setUp(self):
        self.mesh = {'name': 'mesh060', 'instances': [[1.0] * 16] * 4,
                     'instance_ids': ['replicator1|%d' % i for i in range(4)]}

    def test_the_same_ids_as_made_anew(self):
        kept = cryptomatte.ids(self.mesh, 'object', scene(), True)
        cryptomatte._INSTANCE_IDS.clear()
        cryptomatte._HASHES.clear()
        self.assertEqual(list(cryptomatte.ids(self.mesh, 'object', scene(), True)), list(kept))
        # Each a hash of its own name, as before.
        self.assertEqual(kept[0], cryptomatte.as_float(cryptomatte._hash32(cryptomatte.name(self.mesh, 'object', scene(), 'replicator1|0'))))

    def test_kept_while_nothing_names_them_otherwise(self):
        first = cryptomatte.ids(self.mesh, 'object', scene(), True)
        self.assertIs(cryptomatte.ids(self.mesh, 'object', scene(), True), first)

    def test_made_again_when_their_names_change(self):
        first = cryptomatte.ids(self.mesh, 'object', scene(), True)
        again = cryptomatte.ids(self.mesh, 'object', scene('Gummy'), True)
        self.assertIsNot(again, first)
        self.assertNotEqual(list(again), list(first))
        # Another list of instances is never taken for this one.
        other = dict(self.mesh, instance_ids=list(self.mesh['instance_ids']))
        self.assertIsNot(cryptomatte.ids(other, 'object', scene('Gummy'), True), again)

    def test_the_hash_is_kept_and_the_same(self):
        self.assertEqual(cryptomatte.hash32('Jelly [replicator1|0]'), cryptomatte._hash32('Jelly [replicator1|0]'))
        self.assertIn('Jelly [replicator1|0]', cryptomatte._HASHES)


if __name__ == '__main__':
    unittest.main()
