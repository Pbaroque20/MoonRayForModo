# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2 writes a render's files with its memory ceiling lifted (the user, 2026-12-20: "for writing exr the cap should be
removed"), as far as the machine can spare ("but there should be a safeguard where the users computer shouldn't run
out of memory"), and a file its writer met an error in is not "written".
A 0.6.3.4 user's report (2026-12-20): "Denoising failed (0x00000001)", the session at 21917 MB of its 21918 MB ceiling
as it finished, every OpenEXR compression buffer refused (EXR_ERR_OUT_OF_MEMORY), "6 output files written", and the
beauty unreadable ("Some scanline chunks were missing or corrupted")."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SESSION = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
WRITE = (ROOT / 'xpu2/interactive/aov_write.h').read_text(encoding='utf-8')


class WritingRoom(unittest.TestCase):
    def test_the_ceiling_is_lifted_while_files_are_written_and_set_back(self):
        self.assertIn('ceilingJob = job;', SESSION)
        room = SESSION[SESSION.index('class WritingRoom {'):SESSION.index('// The session\'s committed memory now and at its peak')]
        # Lifted by the first writer, set back by the last (a checkpoint is written beside the render): by the RAM free
        # then, less a reserve for Windows and Modo, a 32nd of the machine's and 1 GB at least.
        self.assertIn('if (writers()++ || !ceilingJob || !ceilingBytes) return;', room)
        self.assertIn('std::max<size_t>(size_t(status.ullTotalPhys / 32), 1ull << 30)', room)
        self.assertIn('status.ullAvailPhys > keep ? size_t(status.ullAvailPhys) - keep : 0', room)
        self.assertIn('lifted() = setCeiling(ceilingBytes + spare);', room)
        self.assertIn('if (--writers() == 0 && lifted()) {', room)
        self.assertIn('setCeiling(ceilingBytes);', room)
        self.assertIn('std::lock_guard<std::mutex> lock(mutex());', room)

    def test_every_writer_has_the_room(self):
        # The frame's files (and its deep files) and a checkpoint's.
        final = SESSION[SESSION.index('const auto writing = Clock::now();'):]
        self.assertLess(final.index('const WritingRoom room;'), final.index('aov::writeOutputs(*scene.plan->aovs, result'))
        checkpoint = SESSION[SESSION.index('if (first) first();'):]
        self.assertLess(checkpoint.index('const WritingRoom room;'), checkpoint.index('aov::writeOutputs(*plan, r, width, height, warnings, true'))
        self.assertEqual(len(re.findall(r'const WritingRoom room;', SESSION)), 2)

    def test_a_file_the_writer_met_an_error_in_is_an_error(self):
        close = WRITE[WRITE.index('if (!io->close())'):]
        self.assertLess(close.index('if (io->has_error()) return "Cannot write "'), close.index('if (written) written(file.name);'))


if __name__ == '__main__':
    unittest.main()
