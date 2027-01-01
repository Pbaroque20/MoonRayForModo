# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonLightIPR goes on with a program that is compiled where the one made for a scene's materials is not (moonlightipr/src/ready_kernels.h):
OptiX takes a minute and more for one, and a material given to a mesh was seen after 62 s (2026-12-31)."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
PROGRAM = '''
#include "ready_kernels.h"
#include <cstdio>
#include <cstdlib>
using namespace moonlightipr;
int main(int count, char** a) {
    const std::string what = a[1];
    if (what == "use") {
        std::vector<unsigned> compiled;
        for (int i = 4; i < count; ++i) compiled.push_back(unsigned(std::atoi(a[i])));
        std::printf("%u", kernelToUse(unsigned(std::atoi(a[2])), std::atoll(a[3]), compiled, 128));
        return 0;
    }
    const std::string folder = a[2];
    ReadyKernels kernels(folder + "/list.txt", a[3]);
    const auto path = [&](unsigned features) { return folder + "/kernel" + std::to_string(features) + ".ptx"; };
    if (what == "add") for (int i = 4; i < count; ++i) kernels.add(unsigned(std::atoi(a[i])), path);
    for (const unsigned features : kernels.compiled(path)) std::printf("%u ", features);
}
'''


@unittest.skipUnless(os.name == 'nt' and COMPILER.is_file(), 'needs the compiler in toolchain/')
class Ready(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.at = Path(cls.folder.name)
        (cls.at / 'main.cpp').write_text(PROGRAM, encoding='utf-8')
        environment = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ['PATH'])
        done = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-static', '-I' + str(ROOT / 'moonlightipr/src'), str(cls.at / 'main.cpp'), '-o', str(cls.at / 'main.exe')],
                              env=environment, capture_output=True, text=True)
        assert done.returncode == 0, done.stderr

    @classmethod
    def tearDownClass(cls):
        cls.folder.cleanup()

    def said(self, *arguments):
        return subprocess.run([str(self.at / 'main.exe')] + [str(argument) for argument in arguments], capture_output=True, text=True, check=True).stdout.strip()

    def use(self, wanted, running, *compiled):
        return int(self.said('use', wanted, running, *compiled))

    def test_which_is_used(self):
        self.assertEqual(self.use(4, 127, 4, 127), 4)                  # its own, compiled
        self.assertEqual(self.use(0, 64, 64), 64)                      # the one in use draws it: a material taken away
        self.assertEqual(self.use(4, 64, 64, 127, 36), 36)             # one more is asked for: the smallest there is with it
        self.assertEqual(self.use(4, -1, 127), 127)                    # a session that begins
        self.assertEqual(self.use(4, 64, 64), 4)                       # none that has it: compiled now, as ever
        self.assertEqual(self.use(4, -1), 4)
        # One for a vintage lens draws through that alone, and none of the others does.
        self.assertEqual(self.use(4 + 128, 127, 127, 4), 4 + 128)
        self.assertEqual(self.use(4 + 128, 127, 127, 255), 255)
        self.assertEqual(self.use(4, 255, 255), 4)

    def test_what_is_compiled(self):
        for features in (0, 4, 127):
            (self.at / ('kernel%d.ptx' % features)).write_text('text of %d' % features)
        self.assertEqual(self.said('held', self.at, 'driver 1'), '')
        self.assertEqual(self.said('add', self.at, 'driver 1', 0, 127, 127), '0 127')
        self.assertEqual(self.said('add', self.at, 'driver 1', 9), '0 127')             # (there is no such kernel)
        # Another driver, or another text (a kit's update): compiled anew before it counts, and as before with the old ones.
        self.assertEqual(self.said('held', self.at, 'driver 2'), '')
        self.assertEqual(self.said('add', self.at, 'driver 2', 4), '4')
        (self.at / 'kernel127.ptx').write_text('a newer text')
        self.assertEqual(self.said('held', self.at, 'driver 1'), '0')
        (self.at / 'kernel127.ptx').write_text('text of 127')
        self.assertEqual(self.said('held', self.at, 'driver 1'), '0 127')


class Used(unittest.TestCase):
    def test_the_session_uses_them(self):
        renderer = (ROOT / 'moonlightipr/src/renderer.cpp').read_text(encoding='utf-8')
        body = renderer[renderer.index('    void specialize(unsigned features) {'):renderer.index('    std::string usedList() const {')]
        self.assertLess(body.index('if (pipeline && stand == kernelFeatures) return;'), body.index('destroyPipeline();'))
        self.assertIn('if (compileBeside) compileBeside(features);', body)
        self.assertIn('readyOnes().add(features', renderer[renderer.index('    void remember(unsigned features) {'):][:300])
        # Compiled ahead, the very one.
        self.assertIn('impl->standIns = false;', renderer[renderer.index('void Renderer::prepareKernel('):][:120])
        session = (ROOT / 'moonlightipr/session/moonlightipr_session.cpp').read_text(encoding='utf-8')
        self.assertIn('MOONRAY_MODO_MOONLIGHTIPR_WARM', session)
        self.assertIn('BELOW_NORMAL_PRIORITY_CLASS', session)


if __name__ == '__main__':
    unittest.main()
