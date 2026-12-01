"""MoonLightIPR: a ray off a mirror lobe meets a light by its Visible Mirror Reflection (kernel offMirror), not by its
Visible Glossy Reflection, which stood for it before (soak lights, dw_mirror_lobe: the switch changed 0.2%)."""
import pathlib
import re
import unittest

KERNEL = (pathlib.Path(__file__).resolve().parents[1] / 'moonlightipr/src/device/kernel.cu').read_text(encoding='utf-8')


def off_mirror(hidden, via_mirror, reflected=2, mirror=8):
    """kernel.cu offMirror, in Python."""
    if not via_mirror:
        return hidden
    return (hidden & ~reflected) | (reflected if hidden & mirror else 0)


class MirrorLobeLight(unittest.TestCase):
    def test_the_mirror_switch_stands_for_the_glossy_one_off_a_mirror(self):
        self.assertEqual(off_mirror(8, True), 2)       # hidden from mirrors: the glossy share sees nothing
        self.assertEqual(off_mirror(2, True), 0)       # hidden from glossy only: a mirror sees it
        self.assertEqual(off_mirror(2, False), 2)      # off a rough lobe, as before
        self.assertEqual(off_mirror(1 | 8, True), 1 | 2)

    def test_every_light_hit_on_the_path_goes_through_it(self):
        calls = re.findall(r'seenBy\(([^,]+\([^)]*\)|[^,]+), sharp, seen, glossyShare\)', KERNEL)
        main = [c for c in calls if 'offMirror' in c]
        self.assertGreaterEqual(len(main), 3)
        self.assertIn('viaMirror = mirrorLobe;', KERNEL)


if __name__ == '__main__':
    unittest.main()
