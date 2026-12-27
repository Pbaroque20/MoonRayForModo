# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""How the MoonShine graph editor and the Compositor look (editor_style): every text can be read on what it is on, the style sheet
is whole, and the canvas's grid stays even. No Modo and no Qt: tools/check_editor_look.py draws both windows with Modo's Qt."""
import math
import re
import sys
import unittest
import xml.etree.ElementTree as xml
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import editor_style as style


def light(colour):
    parts = [int(colour[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]
    r, g, b = (v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(one, other):
    """How well one colour stands out from another, 1 to 21: 4.5 is the least the web's guidelines (WCAG) ask of small text, and 3 of
    large text and of marks."""
    high, low = sorted((light(one), light(other)), reverse=True)
    return (high + 0.05) / (low + 0.05)


class Reading(unittest.TestCase):
    def readable(self, least, texts, grounds):
        for text in texts:
            for ground in grounds:
                with self.subTest(text=text, ground=ground):
                    self.assertGreaterEqual(contrast(getattr(style, text, text), getattr(style, ground, ground)), least)

    def test_the_measure(self):
        self.assertAlmostEqual(contrast('#000000', '#ffffff'), 21.0, places=3)
        self.assertAlmostEqual(contrast('#777777', '#ffffff'), 4.48, places=2)

    def test_values_titles_and_names(self):
        self.readable(4.5, ['TEXT'], ['FIELD', 'PANEL', 'BAND', 'BUTTON', 'HOVER', 'HELD', 'CHOSEN', 'NODE_BODY'])
        self.readable(4.5, ['TEXT_PORT'], ['PANEL', 'NODE_BODY', 'FIELD'])

    def test_help_and_hints(self):
        self.readable(4.5, ['TEXT_DIM'], ['PANEL', 'NODE_BODY', 'BAND', 'CANVAS'])

    def test_what_cannot_be_used_is_still_there_to_see(self):
        self.readable(3.0, ['TEXT_OFF'], ['PANEL'])

    def test_an_edited_value_and_one_a_wire_gives(self):
        self.readable(4.5, ['EDITED'], ['FIELD', 'PANEL'])
        self.readable(4.5, ['CONNECTED', 'WIRED'], ['PANEL'])

    def test_what_is_on(self):
        self.readable(4.5, ['ACCENT'], ['CHOSEN', 'PANEL'])
        self.readable(4.5, ['ON_LIGHT'], ['ACCENT'])

    def test_a_node_of_every_kind(self):
        self.assertEqual(set(style.HEADERS), set(style.COLORS))
        self.readable(4.5, ['TEXT'], style.HEADERS.values())
        self.readable(3.0, style.COLORS.values(), ['CANVAS', 'PANEL', 'NODE_BODY'])

    def test_a_number_written_on_a_colour(self):
        for r in range(0, 256, 51):
            for g in range(0, 256, 51):
                for b in range(0, 256, 51):
                    ground = '#%02x%02x%02x' % (r, g, b)
                    with self.subTest(ground=ground):
                        self.assertGreaterEqual(contrast(style.over(ground), ground), 3.8)


class Sheet(unittest.TestCase):
    def test_it_is_whole(self):
        sheet = style.sheet()
        self.assertNotIn('%(', sheet)
        self.assertEqual(sheet.count('{'), sheet.count('}'))
        for selector, rules in re.findall(r'([^{}]+)\{([^{}]*)\}', sheet):
            for rule in rules.split(';'):
                with self.subTest(selector=selector.strip(), rule=rule.strip()):
                    self.assertTrue(not rule.strip() or re.match(r'[a-z-]+: \S', rule.strip()))

    def test_its_pictures_are_in_the_kit(self):
        named = {Path(path) for path in re.findall(r'url\("([^"]+)"\)', style.sheet())} | {style.IMAGES / 'chevron-down.svg', style.IMAGES / 'chevron-right.svg'}
        # The takes strip's own sheet, laid over this one (takes_view, which needs Qt: read as text).
        strip = (Path(style.__file__).parent / 'takes_view.py').read_text(encoding='utf-8')
        own = {style.IMAGES / name for name in re.findall(r'url\("%\(IMAGES\)s/([^"]+)"\)', strip)}
        self.assertTrue(own)
        named |= own
        self.assertGreater(len(named), 4)
        for path in named:
            with self.subTest(picture=path.name):
                self.assertTrue(xml.parse(str(path)).getroot().tag.endswith('svg'))
        self.assertEqual({path.name for path in style.IMAGES.iterdir()}, {path.name for path in named})


class Zoom(unittest.TestCase):
    def test_the_grid_falls_on_whole_pixels(self):
        for k in range(5, 300):
            zoom = style.even_zoom(k / 100.0)
            step = style.GRID * zoom * (1 if zoom * style.GRID >= style.CLOSEST - 1e-6 else 5)
            with self.subTest(zoom=k / 100.0):
                self.assertAlmostEqual(step, round(step), places=6)
                self.assertLessEqual(abs(zoom - k / 100.0), 0.0251)

    def test_what_is_framed_stays_whole(self):
        # The zoom settled on is never nearer than the one the picture fitted at, however small.
        for zoom in (1.0, 0.9999, 0.76, 0.4, 0.399, 0.1, 0.051, 0.013, 0.004):
            with self.subTest(zoom=zoom):
                self.assertLessEqual(style.even_zoom(zoom, math.floor), zoom)
                self.assertGreater(style.even_zoom(zoom, math.floor), 0.0)
        self.assertEqual(style.even_zoom(1.0, math.floor), 1.0)


if __name__ == '__main__':
    unittest.main()
