# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's preview session takes a change once the frame it prepares has begun and shown a picture (persistent_session.inc).
A change broke the preparation off before, and because a preparation broken off can leave half a geometry behind, the scene was
then loaded whole: a colour pulled in MoonRay XPU on a car sent thirty values, loaded the car 29 times and showed nothing (December
2026). Where the change came just as the graphics card's structures were done, the session ended (0xC0000409): the scene, and with
it the plugins, was let go of before those structures, which still held instanced meshes a plugin had made."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
SESSION = (ROOT / 'native-port/persistent_session.inc').read_text(encoding='utf-8')
CHECK = r'''
#include <cstdio>
#include "modo_scene_memory.h"
int bad = 0;
static void expect(const char* what, bool ok) { if (!ok) { std::printf("%s\n", what); ++bad; } }
int main() {
    expect("a change", modoCommandChanges("7\ndelta\nmodo-memory:1:x\nnone\n"));
    expect("a drag's step", modoCommandChanges("7\ndelta\nmodo-memory:1:x\nnone\ndrag\n"));
    expect("a whole scene", !modoCommandChanges("7\nfull\nmodo-memory:1:x\nmodo-memory:1:x\n"));
    expect("the end", !modoCommandChanges("7\nquit\n-\n-\n"));
    expect("a file named so", !modoCommandChanges("7\nfull\ndelta\ndelta\n"));
    expect("a command cut short", !modoCommandChanges("7\ndel") && !modoCommandChanges("7") && !modoCommandChanges(""));
    // As the kit's channel holds them (session_channel.py): the size, then the text, and an event set.
    const std::string name = "Local\\MoonRayForModoCommand_test_" + std::to_string(GetCurrentProcessId());
    HANDLE mapping = CreateFileMappingA(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, 65536, name.c_str());
    char* data = static_cast<char*>(MapViewOfFile(mapping, FILE_MAP_WRITE, 0, 0, 65536));
    HANDLE event = CreateEventA(nullptr, TRUE, FALSE, (name + "_ready").c_str());
    auto send = [&](const std::string& text) {
        const uint32_t size = uint32_t(text.size());
        memcpy(data, &size, 4); memcpy(data + 4, text.data(), size); SetEvent(event);
    };
    ModoSceneCommand command(name.c_str());
    expect("nothing there", !command.ready() && !command.change());
    const std::string change = "12\ndelta\nmodo-memory:123456:Local\\MoonRayForModoScene_1_0123456789abcdef\nnone\n";
    send(change);
    expect("a change there", command.change() && command.change());
    expect("looked at, and left where it is", command.ready() && command.receive() == change && !command.ready());
    send("13\nfull\nx\nx\n");
    expect("a whole scene there", command.ready() && !command.change());
    send("14\nquit\n-\n-\n");
    expect("the end there", command.ready() && !command.change());
    return bad;
}
'''


class Changes(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt' and COMPILER.is_file(), 'Requires the build tools')
    def test_a_change_is_told_from_a_whole_scene_and_the_end(self):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder, 'change.cc'), Path(folder, 'change.exe')
            source.write_text(CHECK, encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
            built = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-I', str(ROOT / 'native-port'), str(source), '-o', str(program)],
                                   capture_output=True, text=True, env=env)
            self.assertEqual(built.returncode, 0, built.stderr[-2000:])
            ran = subprocess.run([str(program)], capture_output=True, text=True, env=env)
            self.assertEqual((ran.returncode, ran.stdout), (0, ''))

    def test_the_kit_writes_a_commands_kind_on_its_second_line(self):
        kit = (ROOT / 'kit/MoonRayForModo/python/moonray_modo/persistent.py').read_text(encoding='utf-8')
        self.assertIn("command='%d\\n%s\\n%s\\n%s\\n'%(request['id'],mode,", kit)
        self.assertIn("mode='delta' if delta is not None else 'full'", kit)

    def test_a_preparation_is_broken_off_for_a_whole_scene_or_the_end_alone(self):
        self.assertIn('context->setRenderPrepCallBack({}, breaksOff);', SESSION)
        rule = SESSION[SESSION.index('auto breaksOff = [&]() {'):SESSION.index('auto event = [](')]
        self.assertIn('if (command.enabled()) return !command.change();', rule)

    def test_a_change_waits_for_the_frames_first_picture_and_no_longer_than_a_second(self):
        self.assertIn('return waiting() && (published || breaksOff() || Clock::now() - begun >= std::chrono::seconds(1));', SESSION)
        self.assertIn('while (!context->isFrameComplete() && !stops()) {', SESSION)
        # A frame done before it was ever seen is shown, though a change waits; its files are not written.
        self.assertIn('if(complete || unseen) {', SESSION)
        self.assertIn('complete = context->isFrameComplete() && !waiting();', SESSION)

    def test_the_plugins_are_held_before_a_scene_is_let_go_of(self):
        load = SESSION[SESSION.index('auto load = [&]() {'):]
        self.assertLess(load.index('modoHoldPlugins(context->getSceneContext());'), load.index('context.reset();'))
        hold = SESSION[SESSION.index('void modoHoldPlugins('):SESSION.index('::renderPersistent(')]
        self.assertIn('LoadLibraryExA(', hold)
        self.assertNotIn('FreeLibrary', hold)


if __name__ == '__main__':
    unittest.main()
