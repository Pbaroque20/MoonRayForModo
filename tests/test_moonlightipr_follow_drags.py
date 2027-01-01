# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR's Follow drags in the preview's preferences: off unless chosen (a drag is rendered once the mouse is let
go), the panel's live tick asking it, and the session holding a render at the press and taking it up at the release. Drag
pictures: how large a followed drag's pictures are drawn. And the Temporal denoiser: each denoised by the help of the one before it."""
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python'))
SOURCE = Path(__file__).resolve().parents[1] / 'kit/MoonRayForModo/python/moonray_modo'

try:
    from moonray_modo import preferences
except ImportError:
    # Without Qt: only what the module names when it is read (as test_moonlightipr_samples does), taken away at once.
    qt = types.ModuleType('PySide2')
    qt.QtCore = types.SimpleNamespace(QSettings=None)
    qt.QtWidgets = types.SimpleNamespace(QDialog=object)
    sys.modules['PySide2'] = qt
    try:
        from moonray_modo import preferences
    finally:
        del sys.modules['PySide2']
        sys.modules.pop('moonray_modo.preferences', None)
        vars(sys.modules['moonray_modo']).pop('preferences', None)


class Store(dict):
    def value(self, key, default=None):
        return self.get(key, default)


def read(stored):
    held = preferences.Preferences.__new__(preferences.Preferences)
    held.store = Store() if stored is None else Store({'moonlightipr/follow_drags': stored})
    return held.get('moonlightipr/follow_drags')


class FollowDrags(unittest.TestCase):
    def test_off_unless_chosen(self):
        self.assertIs(read(None), False)

    def test_chosen_on(self):
        self.assertIs(read('true'), True)
        self.assertIs(read('false'), False)

    def test_in_the_preferences_window(self):
        text = (SOURCE / 'preferences.py').read_text(encoding='utf-8')
        self.assertIn("check('moonlightipr/follow_drags', 'Follow drags'", text)

    def test_the_live_tick_asks_it(self):
        text = (SOURCE / 'panel.py').read_text(encoding='utf-8')
        self.assertIn("if held and ipr and not self._ipr_drags():", text)
        self.assertIn("self.preferences.get('moonlightipr/follow_drags')", text)
        self.assertNotIn('IPR_DRAGS=', text)

    def test_the_session_holds_and_takes_up(self):
        text = (SOURCE / 'moonlightipr_session.py').read_text(encoding='utf-8')
        self.assertIn("self.process.write(b'pause\\n')", text)
        self.assertIn("('continue %d\\n' % held)", text)


ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'


class DragPictures(unittest.TestCase):
    """Whole, or at half their width and height and enlarged as they are denoised (Renderer::setQuarter)."""
    SESSION = (ROOT / 'moonlightipr/session/moonlightipr_session.cpp').read_text(encoding='utf-8')

    def test_the_choice_and_what_the_session_is_told(self):
        from moonray_modo import native
        self.assertEqual(preferences.KEYS['moonlightipr/drag_size'], ('auto', str))
        self.assertEqual([value for _, value in preferences.DRAG_SIZE_CHOICES], ['auto', 'full', 'half'])
        with mock.patch.dict(os.environ):
            os.environ.pop('MOONLIGHTIPR_QUARTER', None)
            for stored, told in (('auto', ''), ('full', '0'), ('half', '1'), ('of another version', '')):
                with mock.patch.object(native, '_setting', lambda name, default=None, stored=stored: stored if name == 'moonlightipr/drag_size' else default):
                    self.assertEqual(native.ipr_drag_size(), told)
            os.environ['MOONLIGHTIPR_QUARTER'] = '0'
            self.assertEqual(native.ipr_drag_size(), '0', 'said in the environment, to compare')
        text = (SOURCE / 'moonlightipr_session.py').read_text(encoding='utf-8')
        self.assertIn("env.insert('MOONLIGHTIPR_QUARTER', self.drag_size)", text)
        self.assertIn('native.ipr_drag_size() != self.drag_size', text, 'a session started with another choice is started again')
        self.assertIn("form.addRow('Drag pictures', combo('moonlightipr/drag_size', DRAG_SIZE_CHOICES,", (SOURCE / 'preferences.py').read_text(encoding='utf-8'))

    def test_one_size_for_a_drag_and_never_its_numbers(self):
        # Chosen at the first step and kept to the release; a picture whose numbers are asked for, or one something is laid over, is drawn whole.
        self.assertIn('if (settings.drag && !lastSettings.drag) dragQuartered = dragSize.quarter(settings.width, settings.height);', self.SESSION)
        self.assertIn('renderer.setQuarter(settings.drag && dragQuartered && showDenoised && drawsItself());', self.SESSION)
        send = self.SESSION.index('auto send = [&](')
        self.assertLess(self.SESSION.index('whole();', send), self.SESSION.index('readPicture(settings, ', send))
        self.assertIn('if (!showDenoised) whole();', self.SESSION)

    @unittest.skipUnless(COMPILER.is_file(), 'the toolchain is not here')
    def test_when_a_picture_is_drawn_at_half_its_size(self):
        start = self.SESSION.index('class DragSize {')
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder, 'size.cpp'), Path(folder, 'size.exe')
            source.write_text('#include <algorithm>\n#include <cstdint>\n#include <cstdio>\n#include <cstdlib>\n' +
                              self.SESSION[start:self.SESSION.index('\n};\n', start) + 4] + '''
int main() {
    DragSize size;
    auto say = [&](uint32_t w, uint32_t h) { std::printf("%d", int(size.quarter(w, h))); };
    say(640, 480); say(1024, 576); say(1920, 1080); say(1920, 1600);        // before any drag: a car's
    for (int i = 0; i < 30; ++i) size.took(.016, 1920, 1080, false);        // a scene that takes 16 ms a whole picture
    say(1920, 1080); say(3840, 2160);
    for (int i = 0; i < 30; ++i) size.took(.0315, 1920, 1080, false);       // one that takes a little over a thirtieth of a second,
    say(1920, 1080);
    for (int i = 0; i < 30; ++i) size.took(.028, 1920, 1080, false);        // and then a little under: as the last drag was
    say(1920, 1080);
    for (int i = 0; i < 30; ++i) size.took(.0145, 1920, 1080, true);        // told by its small pictures: 14.5 ms, a whole one about 34
    say(1920, 1080);
    for (int i = 0; i < 30; ++i) size.took(.0105, 1920, 1080, true);        // 10.5 ms: a whole one about 17
    say(1920, 1080);
}
''', encoding='utf-8')
            path = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-o', str(program), str(source)], check=True, env=path, capture_output=True)
            said = {}
            for chosen in ('', '0', '1'):
                said[chosen] = subprocess.run([str(program)], check=True, env=dict(path, MOONLIGHTIPR_QUARTER=chosen), capture_output=True, text=True).stdout
        self.assertEqual(said, {'': '0011' + '01' + '1' + '1' + '1' + '0', '0': '0' * 10, '1': '1' * 10})


WHERE = r'''
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <map>
#include <random>
#include <vector>
#define __device__
#define __global__
#define __forceinline__ inline
struct Dim { unsigned x, y, z; };
static Dim blockIdx{0, 0, 0}, blockDim{1, 1, 1}, threadIdx{0, 0, 0};
struct float2 { float x, y; };
struct float3 { float x, y, z; };
struct float4 { float x, y, z, w; };
static float2 make_float2(float x, float y) { return {x, y}; }
namespace picture {
@FLOW@
}
struct Renderer { struct Placed { uint32_t instance; float now[12], home[12]; }; };
struct Held {
    std::vector<unsigned> which;
    std::vector<float> back;
    void upload(const std::vector<unsigned>& v) { which = v; }
    void upload(const std::vector<float>& v) { back = v; }
};
struct Impl {
    std::vector<int> instances = std::vector<int>(5);
    std::vector<Renderer::Placed> placedNow;
    struct { std::vector<Renderer::Placed> placed; Held moved, back; } before;
    @BACK@
};
static std::mt19937 at(5);
static double U(double a, double b) { return std::uniform_real_distribution<double>(a, b)(at); }
static void over(const double* a, const double* b, double* to) {
    for (int r = 0; r < 3; ++r)
        for (int c = 0; c < 4; ++c) to[4 * r + c] = a[4 * r] * b[c] + a[4 * r + 1] * b[4 + c] + a[4 * r + 2] * b[8 + c] + (c == 3 ? a[4 * r + 3] : 0.0);
}
// Turned, made larger and put somewhere.
static void place(double* m, double far) {
    const double t = U(-3, 3), c = std::cos(t), s = std::sin(t), k = U(0.4, 2), turn[12] = {c * k, 0, s * k, U(-far, far), 0, k * U(0.8, 1.2), 0, U(-far, far), -s * k, 0, c * k, U(-far, far)};
    const double v = U(-3, 3), d = std::cos(v), e = std::sin(v), tip[12] = {1, 0, 0, 0, 0, d, -e, 0, 0, e, d, 0};
    over(turn, tip, m);
}
static void camera(picture::Frame& f, double t, unsigned w, unsigned h) {
    const double c = std::cos(t), s = std::sin(t), high = 0.4;
    const float eye[3] = {float(3 * s), 1.0f, float(3 * c)}, u[3] = {float(c * high * w / h), 0, float(-s * high * w / h)}, v[3] = {0, float(high), 0}, way[3] = {float(-s), 0, float(-c)};
    std::memcpy(f.eye, eye, 12), std::memcpy(f.u, u, 12), std::memcpy(f.v, v, 12), std::memcpy(f.w, way, 12);
}
int main() {
    const unsigned w = 48, h = 30, n = w * h;
    double most = 0, standing = 0;
    int moved = 0, none = 0;
    for (int trial = 0; trial < 40; ++trial) {
        // Five things: the first stands, the second has moved since, the third is back where its scene has it, the fourth moved in the picture before alone as
        // it did now, the fifth has only just been moved.
        double home[5][12], then[5][12], now[5][12];
        for (int k = 0; k < 5; ++k) {
            place(home[k], 1);
            std::memcpy(then[k], home[k], sizeof then[k]), std::memcpy(now[k], home[k], sizeof now[k]);
            if (k == 1 || k == 2 || k == 3) place(then[k], 1);
            if (k == 1 || k == 4) place(now[k], 1);
            if (k == 3) std::memcpy(now[k], then[k], sizeof now[k]);
        }
        Impl impl;
        const auto tell = [&](std::vector<Renderer::Placed>& to, int k, const double* stands) {
            Renderer::Placed p;
            p.instance = unsigned(k);
            for (int i = 0; i < 12; ++i) p.now[i] = float(stands[i]), p.home[i] = float(home[k][i]);
            to.push_back(p);
        };
        for (int k : {1, 3, 4}) tell(impl.placedNow, k, now[k]);
        for (int k : {1, 2, 3}) tell(impl.before.placed, k, then[k]);
        if (!impl.waysBack()) std::printf("WRONG none moved\n");
        const std::vector<unsigned>& which = impl.before.moved.which;
        none += which[0] == 0 && which[3] == 0, moved += which[1] && which[2] && which[4];
        picture::Frame is, was;
        camera(is, 0.3, w, h), camera(was, 0.3 - 0.02 * trial, w, h);
        std::vector<float4> normals(n), albedos(n);
        std::vector<float2> flow(n);
        for (unsigned i = 0; i < n; ++i) normals[i] = {0, 0, 1, i % 7 ? float(U(1, 6)) : 0.0f}, albedos[i] = {1, 1, 1, float(i % 6)};
        for (unsigned i = 0; i < n; ++i) blockIdx.x = i, picture::pictureFlow(normals.data(), albedos.data(), which.data(), impl.before.back.back.data(), w, n, is, was, flow.data());
        for (unsigned i = 0; i < n; ++i) {
            const double a = 2 * (i % w + 0.5) / w - 1, b = 2 * (i / w + 0.5) / h - 1, deep = normals[i].w;
            double q[3], p[3];
            for (int k = 0; k < 3; ++k) q[k] = (deep > 0 ? is.eye[k] + deep * (is.w[k] + a * is.u[k] + b * is.v[k]) : (is.w[k] + a * is.u[k] + b * is.v[k]) * 1e9);
            const int of = int(albedos[i].w) - 1;
            if (of >= 0 && deep > 0) {  // the place of the thing seen there, by its own numbers, and that place then
                const double* m = now[of];
                double own[3], c[9], all = 0;
                for (int r = 0; r < 3; ++r)
                    for (int k = 0; k < 3; ++k) c[3 * r + k] = m[4 * ((k + 1) % 3) + (r + 1) % 3] * m[4 * ((k + 2) % 3) + (r + 2) % 3] - m[4 * ((k + 1) % 3) + (r + 2) % 3] * m[4 * ((k + 2) % 3) + (r + 1) % 3];
                for (int k = 0; k < 3; ++k) all += m[k] * c[3 * k];
                for (int r = 0; r < 3; ++r) own[r] = (c[3 * r] * (q[0] - m[3]) + c[3 * r + 1] * (q[1] - m[7]) + c[3 * r + 2] * (q[2] - m[11])) / all;
                for (int r = 0; r < 3; ++r) p[r] = then[of][4 * r] * own[0] + then[of][4 * r + 1] * own[1] + then[of][4 * r + 2] * own[2] + then[of][4 * r + 3];
            } else
                for (int k = 0; k < 3; ++k) p[k] = q[k];
            double uu = 0, vv = 0, du = 0, dv = 0, dw = 0;
            for (int k = 0; k < 3; ++k) {
                const double d = p[k] - was.eye[k];
                uu += double(was.u[k]) * was.u[k], vv += double(was.v[k]) * was.v[k], du += d * was.u[k], dv += d * was.v[k], dw += d * was.w[k];
            }
            if (dw < 0.3) continue;  // (behind the camera, or beside it)
            const double x = (du / (uu * dw) + 1) * w / 2 - 0.5, y = (dv / (vv * dw) + 1) * h / 2 - 0.5;
            const double off = std::max(std::fabs(flow[i].x - (i % w - x)), std::fabs(flow[i].y - (i / w - y))) / (1 + std::fabs(x) + std::fabs(y));
            most = std::max(most, off);
            if (!trial && (of < 0 || of == 0 || of == 3)) standing = std::max(standing, double(std::max(std::fabs(flow[i].x), std::fabs(flow[i].y))));
        }
    }
    Impl still;
    still.placedNow.resize(1), still.before.placed.resize(1);
    std::printf("off %.6f standing %.6f moved %d none %d still %d\n", most, standing, moved, none, int(still.waysBack()));
}
'''


class TemporalDenoiser(unittest.TestCase):
    """A drag's pictures denoised by the help of the one before each (Renderer::setTemporal): chosen in the preferences, told to a session that runs."""
    SESSION = (ROOT / 'moonlightipr/session/moonlightipr_session.cpp').read_text(encoding='utf-8')
    RENDERER = (ROOT / 'moonlightipr/src/renderer.cpp').read_text(encoding='utf-8')

    def test_the_choice(self):
        from moonray_modo import native
        self.assertEqual(preferences.KEYS['moonlightipr/temporal_denoiser'], (True, bool))      # (on unless it is switched off)
        self.assertIn("check('moonlightipr/temporal_denoiser', 'Temporal denoiser',", (SOURCE / 'preferences.py').read_text(encoding='utf-8'))
        with mock.patch.dict(os.environ):
            os.environ.pop('MOONLIGHTIPR_TEMPORAL', None)
            for stored, told in ((False, False), ('false', False), (True, True), ('true', True)):
                with mock.patch.object(native, '_setting', lambda name, default=None, stored=stored: stored if name == 'moonlightipr/temporal_denoiser' else default):
                    self.assertIs(native.ipr_temporal(), told)
            with mock.patch.object(native, '_setting', lambda name, default=None: default):
                self.assertIs(native.ipr_temporal(), True, 'never chosen')
            os.environ['MOONLIGHTIPR_TEMPORAL'] = '1'
            self.assertIs(native.ipr_temporal(), True, 'said in the environment, to compare')

    def test_a_running_session_is_told(self):
        text = (SOURCE / 'moonlightipr_session.py').read_text(encoding='utf-8')
        self.assertIn("env.insert('MOONLIGHTIPR_TEMPORAL', '1' if self.temporal else '0')", text)
        self.assertNotIn('ipr_temporal() != self.temporal', text, 'nothing is loaded again for it')
        body = text[text.index('    def _tell_temporal(self):'):text.index('    def step(self, snapshot, generation):')]
        for knows, before, now, said in ((True, False, True, [b'temporal modo-temporal-v1 1\n']), (True, True, False, [b'temporal modo-temporal-v1 0\n']),
                                         (True, True, True, []), (False, False, True, [])):
            told = []
            space = {'native': types.SimpleNamespace(ipr_temporal=lambda now=now: now), '_knows': lambda directory, word, knows=knows: knows, 'TEMPORAL': b'modo-temporal-v1'}
            exec('class Session:\n' + body, space)
            session = space['Session']()
            session.temporal, session.directory, session.process = before, None, types.SimpleNamespace(write=told.append)
            session._tell_temporal(), session._tell_temporal()
            self.assertEqual(told, said)
        # In the middle of a render as well, which goes on: no scene comes for it.
        self.assertEqual(self.SESSION.count('temporalTold('), 2)
        self.assertIn('if (word == "modo-temporal-v1") renderer.setTemporal(on == "1");', self.SESSION)
        self.assertIn('renderer.setTemporal(goesBy && goesBy[0] == \'1\');', self.SESSION)

    def test_it_begins_afresh_where_more_is_another_than_the_view(self):
        loader = (ROOT / 'moonlightipr/session/scene_loader.cpp').read_text(encoding='utf-8')
        self.assertIn('renderer.setStood(std::move(stood), !lit && !relit && !cuts.any && !whole->cut && !bends);', loader)
        self.assertIn('renderer.setStood({}, false);', loader)
        for where in ('if (!on) impl->before.there = false;', 'if (!alike) impl->before.there = false;', 'impl->quarter = on;\n    impl->before.there = false;',
                      'impl->dropFollower();\n    impl->updateCamera();'):
            self.assertIn(where, self.RENDERER)

    @unittest.skipUnless(COMPILER.is_file(), 'the toolchain is not here')
    def test_where_a_pixel_was(self):
        picture = (ROOT / 'moonlightipr/src/picture/picture.cu').read_text(encoding='utf-8')
        flow = picture[picture.index('struct Frame {'):picture.index('\n}\n', picture.index('void pictureFlow(')) + 3].replace('extern "C" ', '')
        begins = self.RENDERER.index('    bool waysBack() {')
        back = self.RENDERER[begins:self.RENDERER.index('\n    }\n', begins) + 7]
        text = WHERE.replace('@FLOW@', 'static unsigned thread() { return blockIdx.x * blockDim.x + threadIdx.x; }\n' + flow).replace('@BACK@', back)
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder, 'where.cpp'), Path(folder, 'where.exe')
            source.write_text(text, encoding='utf-8')
            path = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            made = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-o', str(program), str(source)], env=path, capture_output=True, text=True)
            self.assertEqual(made.returncode, 0, made.stderr[-3000:])
            said = subprocess.run([str(program)], check=True, env=path, capture_output=True, text=True).stdout
        self.assertNotIn('WRONG', said)
        numbers = dict(zip(said.split()[::2], map(float, said.split()[1::2])))
        self.assertLess(numbers['off'], 2e-3, said)
        self.assertLess(numbers['standing'], 1e-3, said)
        self.assertEqual((numbers['moved'], numbers['none'], numbers['still']), (40, 40, 0), said)


if __name__ == '__main__':
    unittest.main()
