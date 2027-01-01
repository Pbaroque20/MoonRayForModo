# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What an edit is of, as XPU2 reads it from the change's own text (xpu2/interactive/scene_objects.h named, Scene::told). An object once edited stays marked so
until the scene is prepared whole, so that by the marks alone each move of the camera after something had been pulled was an edit of that thing too, for which
Rhea put the light it had learned by, and each step of a thing after a camera move had all of the picture drawn anew."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import scene_delta, scene_moves  # noqa: E402

COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
OBJECTS = (ROOT / 'xpu2/interactive/scene_objects.h').read_text(encoding='utf-8')
SESSION = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
SCENE = '''SceneVariables {
  ["image_width"] = 1280,
  ["image_height"] = 720,
}
PerspectiveCamera("/modo/camera") {
  ["node_xform"] = Mat4(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 5, 1),
}
local geometry = RdlMeshGeometry("/modo/mesh/7") {
  ["node_xform"] = Mat4(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1),
  ["label"] = "a } and a { of its own",
}
SphereLight("/modo/light/a \\"lamp\\"") {
  ["node_xform"] = Mat4(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 3, 0, 1),
  ["intensity"] = 2,
}
RenderOutput("/modo/output/beauty") {
  ["file_name"] = "a.exr",
}
'''
CHECK = r'''
#include <algorithm>
#include <cstdio>
#include <fstream>
#include <iterator>
#include <set>
#include <string>
#include <string_view>
#include <vector>
@QUOTED@
@NAMED@
int main(int count, char** given) {
    for (int k = 1; k < count; ++k) {
        std::ifstream f(given[k], std::ios::binary);
        const std::string text((std::istreambuf_iterator<char>(f)), {});
        std::set<std::string> names;
        std::printf("%d", named(text, names) ? 1 : 0);
        for (const std::string& n : names) std::printf("\t%s", n.c_str());
        std::printf("\n");
    }
}
'''


def function(name, text=OBJECTS):
    """A function of the header, from its first line to the brace that closes it."""
    begins = re.search(r'^inline [^\n]*\b%s\([^\n]*\{\n' % name, text, re.M).start()
    return text[begins:text.index('\n}\n', begins) + 3]


class Told(unittest.TestCase):
    @unittest.skipUnless(COMPILER.is_file() and os.name == 'nt', 'no compiler')
    def test_a_change_says_what_it_is_of(self):
        edits = {
            'the camera': ('0, 0, 5, 1', '0, 0, 6, 1', ['/modo/camera']),
            'an object': ('0, 0, 0, 1),\n  ["label"]', '0, 4, 0, 1),\n  ["label"]', ['/modo/mesh/7']),
            'a lamp': ('["intensity"] = 2', '["intensity"] = 3', ['/modo/light/a "lamp"']),
            'the size': ('= 1280', '= 1920', ['SceneVariables']),
            'the files': ('a.exr', 'b.exr', ['/modo/output/beauty']),
            'nothing': ('0, 0, 5, 1', '0, 0, 5, 1', []),
        }
        texts, wanted = [], []
        for what, (old, new, names) in edits.items():
            self.assertIn(old, SCENE, what)
            delta = scene_delta.difference(SCENE, SCENE.replace(old, new, 1))
            self.assertIsNotNone(delta, what)
            texts.append(delta), wanted.append((True, names))
        every = SCENE
        for old, new, _ in edits.values():
            every = every.replace(old, new, 1)
        texts.append(scene_delta.difference(SCENE, every)), wanted.append((True, sorted(n for _, _, names in edits.values() for n in names)))
        # (Lines that a Windows editor ends; a remark; what is no such text, or broken off.)
        texts.append(texts[0].replace('\n', '\r\n')), wanted.append(wanted[0])
        texts.append('-- render booleans changed\n' + texts[1]), wanted.append(wanted[1])
        for text in ('local a = 1\n' + texts[0], texts[0] + 'materials["a"] = 2\n', texts[0].rstrip().rstrip('}'), 'assign("/modo/a", "/modo/b") {\n}\n'):
            texts.append(text), wanted.append((False, None))
        with tempfile.TemporaryDirectory() as folder:
            folder = Path(folder)
            (folder / 'check.cc').write_text(CHECK.replace('@QUOTED@', function('quoted')).replace('@NAMED@', function('named')), encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ['PATH'])
            done = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-static', str(folder / 'check.cc'), '-o', str(folder / 'check.exe')], env=env, capture_output=True, text=True)
            self.assertEqual(done.returncode, 0, done.stderr[-2000:])
            files = []
            for k, text in enumerate(texts):
                files.append(folder / ('%d.rdla' % k))
                files[-1].write_bytes(text.encode('utf-8'))
            said = subprocess.run([str(folder / 'check.exe'), *map(str, files)], env=env, capture_output=True, text=True, encoding='utf-8').stdout.splitlines()
        self.assertEqual(len(said), len(texts))
        for line, (known, names), text in zip(said, wanted, texts):
            own, *found = line.split('\t')
            self.assertEqual(own == '1', known, text)
            if known:
                self.assertEqual(sorted(found), sorted(names), text)

    def test_the_kits_steps_are_such_texts(self):
        """A drag's steps are written without the scene (scene_moves, camera_text, pose_steps): blocks as difference has them."""
        for name in ('scene_moves.py', 'pose_steps.py'):
            source = (ROOT / 'kit/MoonRayForModo/python/moonray_modo' / name).read_text(encoding='utf-8')
            self.assertRegex(source, r"\{\\n  \[\"(node_xform|vertex_list_0)\"\] = %s,\\n.*\}\\n'", name)
        self.assertTrue(scene_moves.BLOCK.match('SphereLight("/modo/light/a") {\n  ["node_xform"] = Mat4(1),\n}\n'))

    def test_an_edit_is_judged_by_what_it_is_of(self):
        camera = SESSION[SESSION.index('    bool onlyCameraDirty() {'):SESSION.index('    bool onlyMaterialsDirty() const {')]
        self.assertIn('if (!isTold(*it->second)) continue;', camera)
        self.assertIn('if (told.nothing()) return !placedFrom;', camera)
        self.assertLess(camera.index('outputsRenamed = true;'), camera.index('isTold'))
        places = SESSION[SESSION.index('    bool onlyPlacementsDirty() {'):SESSION.index('    bool coarseFirst = true, coarse = false;')]
        for line in ('if (!told.nothing()) toldCamera = toldLights = false, toldThings = told.lists;', 'toldCamera = toldCamera || isTold(*o);',
                     'toldLights = toldLights || isTold(*o);', 'toldThings = toldThings || isTold(*o);'):
            self.assertIn(line, places)
        # Each place is the base plan's with every move since: the marks count there, not what is told.
        self.assertIn('if (!o->isDirty() || o == dicing) continue;', places)
        # (The picture stands for things or for lamps, whichever the pull began with, and not for both at once: rhea/DESIGN.md 73, 74.)
        for line in ('!scene.toldCamera && (!scene.toldLights || (rheaStaysLamps && rheaLightStands && !scene.toldThings && lampsTold()))) {\n', '} else still.refused = !stillBegins(scene.toldLights) && rheaDragStep;',
                     'scene.placementEdit && !scene.toldCamera && scene.toldLights == still.lamps &&', '!(still.lamps && scene.toldThings);', '(scene.placementEdit && !scene.toldThings && scene.toldLights)'):
            self.assertIn(line, SESSION)
        self.assertNotIn('scene.editedLights.empty() &&', SESSION)

    def test_a_colour_pulled_after_an_object(self):
        """The object stays marked, and the light learned was let go of for it with every step of the colour."""
        for name, line in (('onlyMaterialsDirty', 'if (!o.isDirty() || !isTold(o) || &o == dicing'), ('onlyCutsDirty', 'if (!o.isDirty() || (!isTold(o) && !told.lists) || &o == dicing')):
            judge = SESSION[SESSION.index('    bool %s() const {' % name):]
            self.assertIn(line, judge[:judge.index('\n    }\n')], name)
        # Its mesh may have been made anew where it was pulled to: the same place, and the light stands.
        gone = SESSION[SESSION.index('    void findMaterialsGone(const cpu::PlanView& before) {'):]
        gone = gone[:gone.index('\n    }\n')]
        self.assertIn('if (told.more || !sameThings(*before, *plan)) return;', gone)
        self.assertIn('isA<rdl::Displacement>()', gone)
        # And the card has that mesh before the picture: drawn by the processor, each step of the colour took 0.46 s for 0.1.
        self.assertIn('meshesAnew = !same;', gone)
        self.assertIn('(rheaCuts || (rheaKeeps && scene.meshesAnew)) && rheaCardHits', SESSION)

    def test_a_change_is_added_to_those_before_it(self):
        apply = SESSION[SESSION.index('    void apply(const std::string& change) {'):SESSION.index('    bool cpuBeside = false;')]
        self.assertLess(apply.index('if (!changed) told = {};'), apply.index('changed = true;'))
        self.assertIn('told.lists = true;', apply)
        self.assertIn('(told.nothing() && !told.outputs && !stepLast)', apply)


if __name__ == '__main__':
    unittest.main()
