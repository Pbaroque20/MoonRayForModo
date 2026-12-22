# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2 says which CUDA error and which of its GPU programs failed. A tester's report (2026-12-21, 0.6.4, RTX 4090) said
only "CUDA error 719": a program that fails is reported at the next wait on the card, not where it was launched, so each
launch now leaves its label (gpu::launched) and a CUDA error names it and itself in words (gpu::Driver::check). No GPU."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
LANE = (ROOT / 'xpu2/interactive/gpu_lane.h').read_text(encoding='utf-8')
ASYNC = (ROOT / 'xpu2/interactive/async_gpu.h').read_text(encoding='utf-8')


class Xpu2Errors(unittest.TestCase):
    def test_a_cuda_error_is_named_with_the_program_launched_last(self):
        self.assertIn('case 719:return "an unspecified launch failure"', LANE)
        self.assertIn('case 700:return "an illegal memory access"', LANE)
        self.assertIn('said+="after XPU2\'s ";said+=last;', LANE)

    def test_out_of_memory_is_said_bare(self):
        # The session takes exactly "CUDA error 2" for texture overflow mode.
        check = LANE[LANE.index(' static void check(CUresult e){'):]
        check = check[:check.index('\n }\n') + 3]
        self.assertIn('if(e!=CUDA_ERROR_OUT_OF_MEMORY){', check)
        session = (ROOT / 'xpu2/interactive/xpu2_session.cc').read_text(encoding='utf-8')
        self.assertIn('why == "CUDA error 2"', session)

    def test_every_gpu_launch_is_labelled(self):
        for name, source in (('async_gpu.h', ASYNC), ('gpu_lane.h', LANE)):
            launches = len(re.findall(r'optixLaunch\(|cuLaunchKernel_p\(', source))
            labelled = len(re.findall(r'launched\("[^"]+"\)', source))
            self.assertEqual(launches, labelled, name)



if __name__ == '__main__':
    unittest.main()
