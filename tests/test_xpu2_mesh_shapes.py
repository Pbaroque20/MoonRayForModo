# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2 keeps the meshes it tessellated on disk, a file for each shape. A posed or animated mesh takes a new shape with every
step: of those quickly made the last eight of a mesh stay (an undo finds them), so that an afternoon's poses do not push every
other scene's out of the folder, and only a mesh's newest is named to the next start (xpu2/interactive/mesh_shapes.h)."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'xpu2/interactive'
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
PROGRAM = r'''
#include <algorithm>
#include <cstdio>
#include <deque>
#include <filesystem>
#include <map>
#include <mutex>
#include <set>
#include <string>
#include "mesh_shapes.h"
static std::filesystem::path shape(int n) { return "shape" + std::to_string(n); }
#define CHECK(x) do { if (!(x)) { std::printf("not so, line %d: %s\n", __LINE__, #x); return 1; } } while (0)
int main() {
    MeshShapes s;
    // What an earlier session made is read back: the newest, and never let go of.
    CHECK(s.now("dragon", shape(0), false).empty());
    CHECK(s.isNewest("dragon", shape(0)) && !s.isNewest("wing", shape(0)));
    // Eight poses stay, and each one after them lets the oldest go.
    for (int n = 1; n <= 8; ++n) CHECK(s.now("dragon", shape(n), true).empty());
    CHECK(s.now("dragon", shape(9), true) == shape(1));
    CHECK(s.now("dragon", shape(10), true) == shape(2));
    CHECK(s.isNewest("dragon", shape(10)) && !s.isNewest("dragon", shape(9)));
    // Undone: the third is read back from the folder, and is the last one again.
    CHECK(s.now("dragon", shape(3), false).empty());
    CHECK(s.isNewest("dragon", shape(3)));
    CHECK(s.now("dragon", shape(11), true) == shape(4));
    CHECK(s.now("dragon", shape(12), true) == shape(5));
    // Another mesh's poses are its own.
    CHECK(s.now("wing", shape(100), true).empty());
    // One long in the making is counted with none, and does not go.
    CHECK(s.now("dragon", shape(13), false).empty());
    CHECK(s.now("dragon", shape(14), true) == shape(6));
    for (int n = 15; n < 40; ++n) CHECK(s.now("dragon", shape(n), true) != shape(13));
    // The next start is told of each mesh's newest alone.
    const auto files = s.files();
    CHECK(files.size() == 2 && files.count(shape(39)) && files.count(shape(100)));
    std::printf("so\n");
}
'''


@unittest.skipUnless(COMPILER.is_file(), 'needs the toolchain')
class MeshShapesTest(unittest.TestCase):
    def test_the_last_few_shapes_of_a_mesh_stay(self):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'shapes.cc', Path(folder) / 'shapes.exe'
            source.write_text(PROGRAM, encoding='utf-8', newline='\n')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            made = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-Wall', '-Wextra', '-Werror', '-I' + str(SOURCE), str(source), '-o', str(program)],
                                  capture_output=True, text=True, env=env)
            self.assertEqual(made.returncode, 0, made.stderr[-3000:])
            self.assertEqual(subprocess.run([str(program)], capture_output=True, text=True, env=env).stdout, 'so\n')


class CacheTest(unittest.TestCase):
    def test_the_cache_goes_by_it(self):
        scene, kept = ((SOURCE / name).read_text(encoding='utf-8') for name in ('cpu_scene.h', 'kept_meshes.h'))
        # Written: a quickly made shape only while it is its mesh's newest, and the file that goes for it with it.
        self.assertIn('const bool quick = m->madeSeconds < 2;', kept)
        self.assertIn('old = meshShapes().now(m->name, path, quick);', kept)
        self.assertIn('if (!quick || meshShapes().isNewest(m->name, path)) writeGeometryFile(key, *m, ', kept)
        # Read back, by the name of the mesh that asks.
        self.assertIn('meshShapes().now(mesh, path, false);', kept)
        self.assertEqual(scene.count('loadGeometry(cacheKey,meshName,keptReads)'), 2)
        # How long a tessellation took goes with the mesh made of it, both kinds.
        self.assertEqual(scene.count('m->madeSeconds=s.seconds;'), 2)
        self.assertEqual(scene.count('s->seconds=double(nowNs()-began)*1e-9;'), 2)

    def test_the_next_start_is_told_of_the_newest(self):
        session = (SOURCE / 'xpu2_session.cc').read_text(encoding='utf-8')
        note = session[session.index('void noteFiles(const cpu::Plan& plan) {'):]
        self.assertIn('cpu::meshShapes().files()', note[:note.index('\n}\n')])


if __name__ == '__main__':
    unittest.main()
