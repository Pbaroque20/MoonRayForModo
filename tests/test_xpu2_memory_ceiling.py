# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2's memory ceiling is on its RAM; what the graphics cards hold for it goes beside (xpu2/interactive/memory_ceiling.h),
and the driver is asked for the memory of the GPU programs' stacks before anything is launched (async_gpu.h's holdStacks).
Windows counts a program's memory on a card as the program's, and the ceiling, the RAM free less a reserve, counted it too.
A tester's RTX 4090 with 16 GB of RAM free ended every scene in CUDA error 719 for two weeks (December 2026): the driver was
refused the stacks, OptiX launched without them, and the card turned the launch away ("SKEDCHECK05_LOCAL_MEMORY_TOTAL_SIZE
failed" in Windows' event log). An RTX 3090 did the same with XPU2_SESSION_MEMORY_MB=10000. No GPU: a process under a ceiling
of its own, and the order things are asked for."""
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
XPU2 = ROOT / 'xpu2/interactive'
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
ASYNC = (XPU2 / 'async_gpu.h').read_text(encoding='utf-8')
LANE = (XPU2 / 'gpu_lane.h').read_text(encoding='utf-8')
SESSION = (XPU2 / 'xpu2_session.cc').read_text(encoding='utf-8')
TEXTURE = (XPU2 / 'host_texture.h').read_text(encoding='utf-8')
CHECK = r'''
#include <cstdio>
#include "memory_ceiling.h"
namespace c = xpu2::interactive::ceiling;
int bad = 0;
static void expect(const char* what, bool ok) { std::printf("%-86s %s\n", what, ok ? "ok" : "BAD"); bad += !ok; }
constexpr size_t MB = size_t(1) << 20;
static void* take(size_t mb) { return VirtualAlloc(nullptr, mb * MB, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE); }
static void give(void* p) { if (p) VirtualFree(p, 0, MEM_RELEASE); }
static bool room(size_t mb) { void* p = take(mb); give(p); return p != nullptr; }
int main() {
    expect("without a ceiling nothing is short", c::left() == ~size_t(0) && !c::lift(MB));
    expect("the ceiling is set, 300 MB over what the process has", c::begin(c::committed() + 300 * MB));
    void* ram = take(200);
    expect("RAM under it", ram && !room(200) && room(60));
    expect("what is left under it", c::left() > 60 * MB && c::left() < 120 * MB);
    // A buffer of a lane's: the driver commits its bytes for the process.
    c::buffers(500 * MB);
    void* card = take(500);
    expect("a card's 500 MB beside it", card && c::onCards() == 500 * MB);
    expect("the RAM's room as it was", !room(200) && room(60) && c::left() > 60 * MB && c::left() < 170 * MB);
    give(card);
    c::buffers(-(long long)(500 * MB));
    expect("given back", c::onCards() == 0);
    // The driver's stacks: how many bytes is not known before it takes them.
    void* stacks = nullptr;
    size_t took = 0;
    {
        c::Open open;
        stacks = take(900);
        took = open.taken();
        expect("asked twice, what the driver took is counted once", open.taken() == 0);
    }
    expect("the driver's 900 MB taken and measured", stacks && took >= 900 * MB && took < 920 * MB && c::onCards() == took);
    expect("and the RAM's room still as it was", !room(200) && room(60));
    // A buffer made while the driver takes its own is not the driver's.
    void *more = nullptr, *buffer = nullptr;
    {
        c::Open open;
        c::buffers(100 * MB);
        buffer = take(100);
        more = take(300);
    }
    expect("a buffer made meanwhile counted once", buffer && more && c::onCards() >= 1300 * MB && c::onCards() < 1330 * MB);
    // Two cards' drivers at once, each measured while the other takes its own: together counted once.
    const size_t apart = c::onCards();
    void *one = nullptr, *two = nullptr;
    {
        c::Open first, second;
        one = take(200);
        two = take(200);
        first.taken();
        second.taken();
    }
    expect("two drivers at once counted once", one && two && c::onCards() - apart >= 400 * MB && c::onCards() - apart < 420 * MB && !room(200));
    // What Windows can still give all programs, not what this one may take: the ceiling is no part of it.
    expect("what Windows can commit is the machine's", c::committable() > 2 * c::left() && c::committable() > 1000 * MB);
    // A refusal leaves all as it was.
    const size_t before = c::onCards();
    { c::Open open; }
    expect("a driver that took nothing", c::onCards() == before && !room(200));
    // A render's files: the ceiling lifted while they are written.
    expect("lifted, and set back", c::lift(400 * MB) && room(400) && c::lift(0) && !room(400));
    // The lane goes.
    give(stacks);
    give(more);
    give(buffer);
    give(one);
    give(two);
    c::buffers(-(long long)(100 * MB));
    c::gone(before - 100 * MB);
    expect("a lane gone is counted no more", c::onCards() == 0);
    c::gone(MB);
    expect("nor below nothing", c::onCards() == 0);
    give(ram);
    std::printf("%d wrong\n", bad);
    return bad;
}
'''


class Ceiling(unittest.TestCase):
    @unittest.skipUnless(COMPILER.exists(), 'needs the toolchain')
    def test_the_ram_has_a_ceiling_and_the_cards_go_beside_it(self):
        environment = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ.get('PATH', ''))
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'check.cc', Path(folder) / 'check.exe'
            source.write_text(CHECK, encoding='utf-8')
            built = subprocess.run([str(COMPILER), '-std=c++17', '-O1', '-Wall', '-Wextra', '-Werror', '-I', str(XPU2), str(source), '-o', str(program)],
                                   capture_output=True, text=True, env=environment)
            self.assertEqual(built.returncode, 0, built.stderr[-3000:])
            ran = subprocess.run([str(program)], capture_output=True, text=True, env=environment, timeout=60)
        self.assertEqual(ran.returncode, 0, ran.stdout)
        self.assertIn('0 wrong', ran.stdout)

    def test_every_byte_on_a_card_is_counted(self):
        # One way to take memory on a card and one to give it back, each counted beside the ceiling.
        for name, source in (('async_gpu.h', ASYNC), ('gpu_lane.h', LANE)):
            body = re.sub(r'^inline void (?:take|give)\(.*\n(?: .*\n)?', '', source, flags=re.M)
            self.assertNotRegex(body, r'cuMemAlloc_v2_p\(', name)
            self.assertNotRegex(body, r'cuMemFree_v2_p\(', name)
        take = LANE[LANE.index('inline void take('):LANE.index('inline void give(')]
        self.assertLess(take.index('ceiling::buffers((long long)n);'), take.index('cuMemAlloc_v2_p('))  # the limit raised first
        self.assertIn('if(e!=CUDA_SUCCESS){*p=0;ceiling::buffers(-(long long)n);}', take)

    def test_the_session_has_one_ceiling(self):
        self.assertIn('if (ceiling::begin(limit)) {', SESSION)
        self.assertNotIn('SetInformationJobObject', SESSION)
        self.assertNotIn('AssignProcessToJobObject', SESSION)
        # What asks for tiles back is the room left under it, not all that is committed: the cards' part is no RAM.
        pressure = TEXTURE[TEXTURE.index('inline size_t pressure('):TEXTURE.index('inline void watchPressure(')]
        self.assertIn('ceiling::left()', pressure)
        self.assertNotIn('PrivateUsage', pressure)
        # And Windows itself running out of memory to commit, the cards' part with the rest: Modo is refused its own then.
        self.assertIn('ceiling::committable()', pressure)


class Stacks(unittest.TestCase):
    def body(self, start):
        text = ASYNC[ASYNC.index(start):]
        return text[:text.index('\n    }\n')]

    def test_the_driver_is_asked_before_anything_is_launched(self):
        hold = self.body('    void holdStacks(const Program& p) {')
        self.assertIn('if (bytes <= stacksHeld_) return;', hold)
        self.assertLess(hold.index('ceiling::Open open;'), hold.index('cuCtxSetLimit_p(CU_LIMIT_STACK_SIZE'))
        self.assertNotIn('optixLaunch(', hold)
        # Refused, the reason in words, which the kit does not take for a program that failed (test_xpu2_safe_stacks).
        self.assertIn('throw std::runtime_error(why);', hold)
        self.assertIn('the graphics driver has no memory for the stacks of XPU2', hold)
        # A scene's stacks before anything of it is on the card; and a frame's, where its program asks for more.
        prepare = self.body('    void prepareOwn(const cpu::PlanView& plan) {')
        fit, held = prepare.index('program.fitStack(!plan->volumes.empty(), plan->subsurface);'), prepare.index('holdStacks(program);')
        self.assertLess(prepare.index('mappedReady()'), fit)
        self.assertLess(fit, held)
        self.assertLess(held, prepare.index('std::vector<OptixInstance> instances'))
        begin = self.body('    void begin(U32 samplesPerChunk')
        fit, held = begin.index('program_->fitStack('), begin.index('holdStacks(*program_);')
        self.assertLess(fit, held)
        self.assertLess(held, begin.index('firstLaunches();'))
        self.assertLess(begin.index('proveStacks(*program_);'), begin.index('gpu::launched("frame start");'))

    def test_every_program_is_made_before_the_stacks(self):
        # Once the driver has made them, each pipeline more took 0.11 s: a quarter of a second of a heavy scene's first picture.
        ready = SESSION[SESSION.index('            gpu = gpuLane(p, {}, cards[0]);'):]
        self.assertLess(ready.index('gpu->rheaLightReady();'), ready.index('gpu->stacksReady();'))
        self.assertLess(ready.index('gpu->besideReady();'), ready.index('gpu->stacksReady();'))
        self.assertLess(ready.index('next->stacksReady();'), ready.index('gpu->follow(std::move(next));'))
        # Not as a lane is made: Compile XPU2 Shaders makes one too, and launches nothing.
        made = ASYNC[ASYNC.index('    explicit GpuLane('):ASYNC.index('    ~GpuLane() {')]
        self.assertNotIn('holdStacks(', made)
        self.assertNotIn('stacksReady(', made)

    def test_the_first_launch_has_nothing_to_do(self):
        prove = self.body('    void proveStacks(const Program& p) {')
        self.assertIn('params.pixels = 0;', prove)
        self.assertLess(prove.index('ceiling::Open open;'), prove.index('optixLaunch('))
        self.assertLess(prove.index('optixLaunch('), prove.index('driver.drain();'))
        # Only as a frame begins, after what a launch is handed is made: at a scene's preparation the parked samples' queue was
        # not there yet, and XPU2 ended by an access violation.
        self.assertEqual(len(re.findall(r'^ +proveStacks\(', ASYNC, re.M)), 1)
        begin = self.body('    void begin(U32 samplesPerChunk')
        self.assertLess(begin.index('sizeParked(partial);'), begin.index('proveStacks(*program_);'))
        # The kit's second try makes its first launches with the limit out of the way too.
        climb = self.body('    void firstLaunches() {')
        self.assertLess(climb.index('ceiling::Open open;'), climb.index('optixLaunch('))

    def test_what_optix_writes_is_heard(self):
        # A driver refused memory says so in OptiX's log and nowhere else: both contexts have a reader.
        for name, source in (('async_gpu.h', ASYNC), ('gpu_lane.h', LANE)):
            made = [m.start() for m in re.finditer(r'optixDeviceContextCreate\(', source)]
            self.assertEqual(len(made), 1, name)
            self.assertIn('optixListen(context);', source[made[0] - 120:made[0]], name)
        self.assertIn('context.logCallbackFunction=&optixSays;', LANE)
        # And a failure's words carry it; the session still knows OptiX's own out of memory by its number.
        self.assertIn('if(const std::string wrote=optixSaid();!wrote.empty())said+="; OptiX: "+wrote;', LANE)
        self.assertIn('why.rfind("OptiX error 7002", 0) == 0', SESSION)


if __name__ == '__main__':
    unittest.main()
