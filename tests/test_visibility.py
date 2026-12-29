# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What Modo hides is left out of a render: an item's eye and its Render setting, and the kinds of ray a surface is
hidden from, as MoonLightIPR is told them."""
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

for name in ('modo', 'lx', 'lxifc', 'lxu', 'lxu.utils'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
from moonray_modo import host, mask_types, moonlightipr_scene


class Item:
    """A stand-in for one of Modo's items. groups: the Groups it is in, in the order it was put in them."""
    count = 0

    def __init__(self, visible='default', render='default', parent=None, groups=(), kind='mesh'):
        self.values = {'visible': visible, 'render': render}
        self.parent, self.groups, self.kind = parent, groups, kind
        self.type = '' if kind == 'group' else kind    # as Modo's Python has it (mask_types.item_kind)
        Item.count += 1
        self.id = 'item%d' % Item.count

    def itemGraph(self, name):
        return types.SimpleNamespace(reverse=lambda: list(self.groups) if name == 'itemGroups' else [])


def group(render='default', parent=None):
    return Item(render=render, parent=parent, kind='group')


def shown(item, listed=()):
    """listed: the outermost Groups as the Groups list has them."""
    with mock.patch.object(host, 'channel', lambda item, name, default=None: item.values.get(name, default)), \
            mock.patch.object(host, '_groups_listed', lambda: {held.id: n for n, held in enumerate(listed)}), \
            mock.patch.object(mask_types, 'item_kind', lambda item: item.kind):
        return host.render_visible(item)


class RenderVisible(unittest.TestCase):
    """As Modo's own renderer has it: tools/probe_cl_rendered.py holds every setting against its pictures."""
    def test_default_follows_the_eye(self):
        self.assertTrue(shown(Item()))
        self.assertFalse(shown(Item(visible='off')))
        self.assertFalse(shown(Item(visible='allOff')))

    def test_render_setting_settles_it(self):
        self.assertTrue(shown(Item(visible='off', render='on')))
        self.assertFalse(shown(Item(render='off')))

    def test_a_parent_hides_its_children_only_when_told_to(self):
        self.assertTrue(shown(Item(parent=Item(visible='off'))))
        self.assertFalse(shown(Item(parent=Item(visible='allOff'))))
        self.assertFalse(shown(Item(parent=Item(visible='on', parent=Item(visible='allOff')))))
        self.assertTrue(shown(Item(visible='on', parent=Item(visible='allOff'))))
        self.assertTrue(shown(Item(render='on', parent=Item(visible='allOff'))))

    def test_a_parents_render_says_nothing_of_its_children(self):
        self.assertTrue(shown(Item(parent=Item(render='off'))))
        self.assertFalse(shown(Item(parent=Item(visible='allOff', render='on'))))
        self.assertFalse(shown(Item(visible='off', parent=Item(render='on'))))

    def test_a_group_says_it_for_what_is_in_it(self):
        self.assertFalse(shown(Item(groups=[group('off')])))
        self.assertTrue(shown(Item(visible='off', groups=[group('on')])))
        self.assertTrue(shown(Item(groups=[group()])))
        self.assertFalse(shown(Item(visible='off', groups=[group()])))
        # What the item says of itself comes first, and what is under it is not in the group.
        self.assertTrue(shown(Item(render='on', groups=[group('off')])))
        self.assertFalse(shown(Item(render='off', groups=[group('on')])))
        self.assertTrue(shown(Item(parent=Item(groups=[group('off')], kind='groupLocator'))))

    def test_a_group_left_at_default_says_what_the_one_it_is_in_does(self):
        self.assertFalse(shown(Item(groups=[group(parent=group('off'))])))
        self.assertTrue(shown(Item(visible='off', groups=[group(parent=group(parent=group('on')))])))
        self.assertTrue(shown(Item(groups=[group('on', parent=group('off'))])))

    def test_of_several_groups_the_first_listed_counts(self):
        yes, no, neither = group('on'), group('off'), group()
        for listed, says in (((yes, no, neither), True), ((no, yes, neither), False), ((neither, no, yes), False)):
            self.assertEqual(shown(Item(visible='off' if says else 'default', groups=[neither, yes, no]), listed), says)
        # In one that says nothing: as the item was put in those in it.
        over = group()
        yes, no = group('on', over), group('off', over)
        self.assertTrue(shown(Item(visible='off', groups=[yes, no]), (over,)))
        self.assertFalse(shown(Item(groups=[no, yes]), (over,)))

    def test_a_reading_asks_the_scenes_groups_once(self):
        """In a reading a scene none of whose Groups says anything is told by them once, and no item is asked its own."""
        item = Item()
        item.itemGraph = mock.Mock(side_effect=AssertionError('asked'))
        held = types.SimpleNamespace(items=mock.Mock(return_value=[group(), group()]))
        with mock.patch.object(host.modo, 'Scene', lambda: held, create=True), \
                mock.patch.object(host, '_CHANNELS', {}):
            for each in held.items.return_value + [item]:
                each.channel = lambda name, each=each: types.SimpleNamespace(get=lambda: each.values[name])
            self.assertTrue(host.render_visible(item))
            self.assertTrue(host.render_visible(item))
        self.assertEqual(held.items.call_count, 1)


class SeenBy(unittest.TestCase):
    def test_every_ray_finds_a_surface_that_says_nothing(self):
        self.assertEqual(moonlightipr_scene.seen_by({}), 255)

    def test_bits_follow_modos_order(self):
        # camera, indirect, reflection, refraction, subsurface, shadow
        self.assertEqual(moonlightipr_scene.seen_by({'visibility': [True] * 6}), 31)
        self.assertEqual(moonlightipr_scene.seen_by({'visibility': [False, True, True, True, True, True]}), 30)
        self.assertEqual(moonlightipr_scene.seen_by({'visibility': [False, False, False, False, False, True]}), 16)
        self.assertEqual(moonlightipr_scene.seen_by({'visibility': [True, False, False, False, True, False]}), 1)


if __name__ == '__main__':
    unittest.main()
