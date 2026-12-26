# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2 works out the layers of a material that never change once, as a scene is prepared (map_admission.h, 2026-12-25), read
from its source. The kit writes a Modo material as some eighty layers, most of them of one colour: the AC Cobra's 6,488 were
run at every hit, 366 are left. Checked by rendering one card for each kind of layer with and without it (36 cards, the same
to the last bit), and the user's scenes."""
import re
import unittest
from pathlib import Path

XPU2 = Path(__file__).resolve().parents[1] / 'xpu2/interactive'


def code(name):
    return re.sub(r'//[^\n]*', '', (XPU2 / name).read_text(encoding='utf-8'))


def body(source, start):
    """A function's text, from its first line to its closing brace."""
    at = source.index(start)
    depth, k = 0, source.index('{', at)
    for k in range(k, len(source)):
        depth += {'{': 1, '}': -1}.get(source[k], 0)
        if not depth:
            return source[at:k + 1]


class WorkedOutOnce(unittest.TestCase):
    def setUp(self):
        self.maps = code('map_admission.h')

    def test_a_switch_runs_every_map_as_it_is_written(self):
        folds = body(self.maps, 'static bool folds() {')
        self.assertIn('XPU2_SESSION_FOLD_MAPS', folds)
        self.assertRegex(body(self.maps, 'bool constant(const rdl::SceneObject& m, shade::Color& value) {'), r'if \(!folds\(\)')
        self.assertIn('folds() ? under(m) : nullptr', self.maps)

    def test_a_map_that_reads_the_place_is_none(self):
        # Asked where nothing is a number: a value that came of the place would be none either.
        constant = body(self.maps, 'bool constant(const rdl::SceneObject& m, shade::Color& value) {')
        for part in ('st.P = st.Ng = st.N = st.dPds = st.dPdt = st.wo = surface::V3{no, no, no};', 'st.s = st.t = no;', '!surface::finite(out)',
                     'if (h.bindingCount || !alone('):
            self.assertIn(part, constant)

    def test_layers_that_read_each_other_are_refused_not_followed(self):
        self.assertIn('need(asking.insert(&m).second, m.getName() + ": map cycle");', body(self.maps, 'bool constant(const rdl::SceneObject& m, shade::Color& value) {'))

    def test_what_a_layer_gives_back_as_it_came(self):
        under = body(self.maps, 'const rdl::SceneObject* underOf(const rdl::SceneObject& m) {')
        # A correction that corrects nothing, whole and not by channel.
        self.assertIn('return mix == 1.0f && by == 1.0f && more == 0.0f ? in : nullptr;', under)
        self.assertIn('"use_per_channel_gamma" : "use_per_channel_gain_offset"', under)
        # Times one, by one, plus or less nothing.
        self.assertIn('const float none = blend == 1 || blend == 5 ? 1.0f : 0.0f;', under)
        # Only where the attribute's own colour, which the map's is multiplied by, is white.
        self.assertIn('own.r == 1.0f && own.g == 1.0f && own.b == 1.0f ? boundTo(m, attribute) : nullptr', body(self.maps, 'static const rdl::SceneObject* whole('))

    def test_the_alpha_of_a_file_without_one(self):
        alpha = body(self.maps, 'bool noAlpha(const rdl::SceneObject& m, shade::Color& value) {')
        # As texture::texelChannels fills it, for whole files that go on past their edges, not corrected.
        self.assertIn('file->channels > 3 || (file->channels == 2 && file->alphaChannel == 1)', alpha)
        self.assertIn('texture::modoOpaqueAlpha() ? 1.0f : 0.0f', alpha)
        for part in ('"alpha_only"', '"wrap_around"', '<UDIM>', '"saturation_enabled", "contrast_enabled", "gamma_enabled", "gain_offset_enabled", "TMI_control_enabled"'):
            self.assertIn(part, alpha)
        self.assertRegex(code('host_texture.h'), r'channels=spec\.nchannels;alphaChannel=spec\.alpha_channel;')

    def test_a_flat_normal_map_stays_a_map(self):
        # Taken for the surface's own normal, the AC Cobra's windscreen came out 0.3% darker: MoonRay bends a normal that
        # comes of a map where what it mirrors would lie below the surface (adaptNormal), and not a surface's own.
        normal = body(code('dwa_admission.h'), 'auto normalReg = [&](unsigned k) -> unsigned {')
        self.assertRegex(normal, r'is not a normal map"\);\s*return maps->reg\(\*m\);')

    def test_the_log_says_how_many(self):
        self.assertIn("XPU2: maps: %zu run at each hit's material, %zu worked out once", (XPU2 / 'cpu_scene.h').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
