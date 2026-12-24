# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""After one of XPU2's GPU programs failed (CUDA error 700 to 719, what a GPU stack too small for the card ends in), the
kit starts XPU2 again once in a Modo session with safe stacks (each half as large again, whole in every scene) before
MoonRay XPU takes the preview over; and XPU2's log gives the stacks it asks for. A tester's RTX 4090 (driver 617.42) left
two scenes to MoonRay XPU with CUDA error 719 (2026-12-21). A new process, not a GPU lane made anew in the same one: tried
on an RTX 3090 with a stack made too small (XPU2_TEST_STACK_BYTES), the error came again in the same process. No GPU."""
import pathlib
import sys
import types
import unittest
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
ASYNC = (ROOT / 'xpu2/interactive/async_gpu.h').read_text(encoding='utf-8')
KIT = ROOT / 'kit/MoonRayForModo/python'
PERSISTENT = (KIT / 'moonray_modo/persistent.py').read_text(encoding='utf-8')
NATIVE = (KIT / 'moonray_modo/native.py').read_text(encoding='utf-8')

for name in ('modo', 'lx', 'lxifc', 'lxu'):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.path.insert(0, str(KIT))
from moonray_modo import native


class KitStartsAgain(unittest.TestCase):
    def tearDown(self):
        native._SAFE_STACKS = False

    def test_which_failures_are_gpu_programs(self):
        self.assertTrue(native.gpu_program_failed("CUDA error 719 (an unspecified launch failure, after XPU2's path tracing)"))
        self.assertTrue(native.gpu_program_failed('CUDA error 700 (an illegal memory access)'))
        # A launch Windows stopped (TDR) is in the range: started again once too, then MoonRay takes it as before.
        self.assertTrue(native.gpu_program_failed('CUDA error 702 (a launch timed out (Windows stopped the card: TDR))'))
        self.assertFalse(native.gpu_program_failed('CUDA error 2'))  # out of memory: XPU2's texture overflow mode
        self.assertFalse(native.gpu_program_failed('OptiX error 7002 (out of memory)'))
        # The same failure where OptiX meets it first (an RTX 3090 whose driver was refused the stacks, 2026-12-24).
        self.assertTrue(native.gpu_program_failed('OptiX error 7900 (CUDA failed)'))
        self.assertTrue(native.gpu_program_failed('OptiX error 7050 (a launch failed)'))
        # No memory for the stacks: larger ones would only ask for more.
        self.assertFalse(native.gpu_program_failed("the graphics driver has no memory for the stacks of XPU2's GPU programs (7.9 GB)"))
        self.assertFalse(native.gpu_program_failed('the scene did not load'))
        self.assertFalse(native.gpu_program_failed(None))

    def test_safe_stacks_stay_on_for_the_modo_session(self):
        self.assertFalse(native.xpu2_safe_stacks())
        native.use_xpu2_safe_stacks()
        self.assertTrue(native.xpu2_safe_stacks())

    def test_the_status_line_says_them(self):
        for name, value in (('_gpu', 'RTX 4090'), ('_cpu', 'Ryzen 9 5950X')):
            held = patch.object(native, name, lambda value=value: value)
            held.start()
            self.addCleanup(held.stop)
        log = 'MoonRay XPU2 preview session\n'
        self.assertEqual(native.execution_status(log), 'XPU2 active (RTX 4090 + Ryzen 9 5950X)')
        native.use_xpu2_safe_stacks()
        self.assertEqual(native.execution_status(log), 'XPU2 active (RTX 4090 + Ryzen 9 5950X) · LGS')
        self.assertEqual(native.execution_status('@@MODO_XPU2 RHEA 40 1\n'), 'Rhea · 40% of the view known · learning · LGS')
        # MoonRay's own engines are not XPU2's: no word of its stacks.
        self.assertEqual(native.execution_status('Executing a scalar render\n'), 'Scalar active (Ryzen 9 5950X)')

    def test_xpu2_starts_with_them(self):
        self.assertIn("**({'XPU2_SAFE_STACKS': '1'} if _SAFE_STACKS else {})}", NATIVE)

    def test_the_first_gpu_failure_starts_xpu2_again(self):
        handler = PERSISTENT[PERSISTENT.index("if line.startswith('@@MODO_XPU2 FALLBACK'):"):]
        handler = handler[:handler.index('                continue\n', handler.index('self.xpu2_refused=reason')) + 1]
        self.assertIn('failed=native.gpu_program_failed(reason)', handler)
        retry = handler.index('if failed and not native.xpu2_safe_stacks():')
        refused = handler.index('self.xpu2_refused=reason')
        self.assertLess(retry, refused)
        between = handler[retry:refused]
        self.assertIn('native.use_xpu2_safe_stacks()', between)
        self.assertIn('self.notice.emit(said)', between)
        self.assertIn('if not self.closed:self._end_failed_xpu2()\n                    continue', between)
        self.assertNotIn('xpu2_refused', between)
        # The second failure: MoonRay XPU, said, the failed XPU2 ended at once as well.
        after = handler[refused:]
        self.assertIn("MoonRay XPU renders this preview instead.", after)
        self.assertIn('if failed:self._end_failed_xpu2()', after)

    def test_a_failed_xpu2_is_ended_at_once(self):
        # Left to end by itself it went on for minutes, the preview waiting for it to relaunch (_exit).
        body = PERSISTENT[PERSISTENT.index('    def _end_failed_xpu2(self):'):]
        body = body[:body.index('\n    def ')]
        self.assertIn('self.stopping=True', body)
        self.assertIn('self.process.kill()', body)


class SafeStacks(unittest.TestCase):
    def test_safe_stacks_are_larger_and_whole(self):
        self.assertIn('const unsigned maps = std::max(own(2), safe ? 2 * mapsAtLeast : mapsAtLeast);', ASYNC)
        self.assertIn('fitted = !safe && stacks.cssCC == std::max(ccVolume, ccSubsurface);', ASYNC)
        self.assertIn('const auto more = [](unsigned v) { return (v + v / 2 + 15u) & ~15u; };', ASYNC)
        self.assertIn('std::getenv("XPU2_SAFE_STACKS")', ASYNC)

    def test_the_test_hook_gives_way_to_safe_stacks(self):
        self.assertIn('if (const char* test = std::getenv("XPU2_TEST_STACK_BYTES"); test && !safeStacks().load()) {', ASYNC)

    def test_the_lane_lets_go_quietly(self):
        destructor = ASYNC[ASYNC.index('    ~GpuLane() {'):]
        destructor = destructor[:destructor.index('\n    }\n')]
        self.assertNotIn('use();', destructor.replace('useQuietly();', ''))

    def test_the_stacks_are_in_the_log(self):
        self.assertIn('MoonRay XPU2: GPU stacks%s: continuation %u bytes', ASYNC)
        self.assertIn('in all %.1f GB of the card (%.1f) for its %.0f threads', ASYNC)

    def test_the_second_try_starts_step_by_step(self):
        # Where it fails too, the error names the step: the program, its stacks, their number, or what the frame's first launch
        # writes (a tester's RTX 4090 failed at "frame start" both times, 2026-12-23, and no other card does).
        begin = ASYNC[ASYNC.index('    void begin(U32 samplesPerChunk'):]
        self.assertLess(begin.index('if (safeStacks().load() && climbed_ != program_) firstLaunches();'), begin.index('gpu::launched("frame start");'))
        climb = ASYNC[ASYNC.index('    void firstLaunches() {'):]
        climb = climb[:climb.index('\n    }\n')]
        self.assertIn('p.pixels = 0;', climb)  # a thread past the last pixel returns at once (async_gpu.cu, initAovs)
        device = (ROOT / 'xpu2/interactive/async_gpu.cu').read_text(encoding='utf-8')
        self.assertIn('if (i >= params.pixels) return;', device[device.index('static __device__ void initAovs() {'):][:200])
        steps = [climb.index(name) for name in ('one thread, nothing to do, the smaller stack', 'one thread, nothing to do, the whole stack',
                                                'a thread for every pixel, nothing to do')]
        self.assertEqual(steps, sorted(steps))
        self.assertLess(climb.index('optixLaunch('), climb.index('driver.drain();'))  # each one waited for


if __name__ == '__main__':
    unittest.main()
