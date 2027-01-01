# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A followed drag looked at just before the renderer is done with the step it has (drag_pace.py), and what the renderers tell of their steps."""
import importlib.util
import math
import os
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
COMPILER = ROOT / 'toolchain/msys64/ucrt64/bin/g++.exe'
PATH = ROOT / 'kit/MoonRayForModo/python/moonray_modo/drag_pace.py'
spec = importlib.util.spec_from_file_location('drag_pace_alone', PATH)
drag_pace = importlib.util.module_from_spec(spec)
spec.loader.exec_module(drag_pace)


class Drag:
    """A hand that moves all the while, a renderer that takes so long over a step, and the looks between them, by a clock of their own."""

    def __init__(self, takes, look=.004, way=.001, pace=None, heard=lambda now: 0.0, says=True):
        # heard: how long what the renderer says waits for Modo's thread. says: whether it says how long it had waited for a step.
        self.now, self.takes, self.look, self.way, self.heard, self.says = 0.0, takes, look, way, heard, says
        self.pace = pace or drag_pace.Pace(lambda: self.now)
        self.waiting = None         # the step that waits for the renderer: where the mouse was then
        self.busy, self.ages, self.idle, self.looks, self.waited, self.said = None, [], 0.0, 0, 0.0, []

    def run(self, seconds):
        free = 0.0
        while self.now < seconds:
            if self.busy and self.now >= self.busy:
                self.say(self.pace.over, self.takes(self.now), self.waited if self.says else 0.0)
                self.busy, free = None, self.now
            if self.busy is None and self.waiting is not None:
                self.ages.append(self.now - self.waiting)
                self.waited = self.now - free if free else 0.0
                self.idle += self.now - free
                self.waiting, self.busy = None, self.now + self.takes(self.now)
                self.say(self.pace.taken_up, *([self.now] if self.says else []))
            while self.said and self.now >= self.said[0][0]:
                _, what, arguments = self.said.pop(0)
                what(*arguments)
            if self.pace.due() <= 0:
                seen = self.now
                self.now += self.look
                self.waiting = seen
                self.pace.looked(self.look, True)
                self.looks += 1
                self.now += self.way
            self.now += .0005
        return self


    def say(self, what, *arguments):
        self.said.append((max(self.now + self.heard(self.now), self.said[-1][0] if self.said else 0.0), what, arguments))


class Looks(unittest.TestCase):
    def test_what_the_renderer_says_is_heard_late(self):
        """Modo's thread is at the mouse and at its own view for 10 to 40 ms at a time: MoonLightIPR showed 23 pictures a second of the AC Cobra
        where it can make 28, as each step came after the one before it was done (2026-12-31)."""
        late = lambda now: .010 + .015 * (1 + math.sin(17 * now)) * (1 if int(now * 5) % 3 else .3)
        for takes, most in ((.035, .006), (.090, .006), (.170, .006)):
            deaf, drag = (Drag(lambda now, takes=takes: takes, heard=late, says=says).run(8.0) for says in (False, True))
            self.assertLess(drag.idle / len(drag.ages), most, takes)
            self.assertLess(drag.idle, .6 * deaf.idle, takes)
            self.assertGreater(len(drag.ages), len(deaf.ages), takes)
            # Not at the price of many looks, nor of steps from long ago.
            self.assertLessEqual(drag.looks, len(drag.ages) * 1.5 + 6, takes)
            self.assertLess(sum(drag.ages[4:]) / len(drag.ages[4:]), .016, takes)

    def test_a_step_sent_since_waits_still(self):
        clock = [10.0]
        pace = drag_pace.Pace(lambda: clock[0])
        pace.over(.100)
        clock[0] = 10.020
        pace.looked(.004, True)                 # sent at 10.020, while the renderer was at the one before
        clock[0] = 10.050                       # heard of now: that one was taken up at 10.000
        pace.taken_up()
        pace.taken_up(10.000)
        self.assertTrue(pace.waiting)
        self.assertAlmostEqual(pace.taken, 10.000)
        self.assertAlmostEqual(pace.due(), .100 - pace.look - pace.lead - .050)     # a newer one goes just before it is done
        pace.taken_up()                         # (the word for older kits, which says no time: of no use beside the other)
        self.assertAlmostEqual(pace.taken, 10.000)
        pace.taken_up(10.030)
        self.assertFalse(pace.waiting)
        # No time of this clock's, or one of long ago: taken up as it is heard of.
        for other in (338410.5, 3.0):
            pace.taken_up(other)
            self.assertEqual((pace.taken, pace.stamped), (10.050, False))

    @unittest.skipUnless(os.name == 'nt' and COMPILER.is_file(), 'Requires the toolchain')
    def test_one_clock_for_both(self):
        with tempfile.TemporaryDirectory() as folder:
            source, program = Path(folder) / 'clock.cc', Path(folder) / 'clock.exe'
            source.write_text('#include <chrono>\n#include <cstdio>\nint main() { std::printf("%.4f", std::chrono::duration<double>('
                              'std::chrono::steady_clock::now().time_since_epoch()).count()); }\n', encoding='utf-8')
            env = dict(os.environ, PATH=str(COMPILER.parent) + os.pathsep + os.environ['PATH'])
            subprocess.run([str(COMPILER), str(source), '-o', str(program), '-static'], env=env, check=True, capture_output=True)
            before = time.perf_counter()
            said = drag_pace.here(float(subprocess.run([str(program)], env=env, capture_output=True, text=True, check=True).stdout))
            self.assertTrue(before - .001 <= said <= time.perf_counter() + .001, (before, said))
            # Modo's Python counts from its own start: the same, whatever its clock's beginning.
            with mock.patch.object(drag_pace, '_AHEAD', []), mock.patch.object(drag_pace.time, 'perf_counter', lambda real=time.perf_counter: real() - 5000.0):
                before = drag_pace.time.perf_counter()
                said = drag_pace.here(float(subprocess.run([str(program)], env=env, capture_output=True, text=True, check=True).stdout))
                self.assertTrue(before - .001 <= said <= drag_pace.time.perf_counter() + .001, (before, said))

    def test_what_the_renderer_said_is_asked_for(self):
        """Qt hands it over only where its thread waits for something to do, and in a quick pull it never does."""
        class Process:
            Running = 2

            def __init__(self, state, says=True):
                self.held, self.says, self.asked = state, says, []

            def state(self):
                if self.held is None:
                    raise RuntimeError('Internal C++ object already deleted.')
                return self.held

            def waitForReadyRead(self, milliseconds):
                self.asked.append(milliseconds)
                return self.says

        process = Process(2)
        self.assertTrue(drag_pace.hear(SimpleNamespace(process=process)))
        self.assertEqual(process.asked, [0])                # (never waited for)
        self.assertFalse(drag_pace.hear(SimpleNamespace(process=Process(2, says=False))))
        for process in (Process(0), Process(1), Process(None)):
            self.assertFalse(drag_pace.hear(SimpleNamespace(process=process)))
            self.assertEqual(process.asked, [])
        self.assertFalse(drag_pace.hear(SimpleNamespace()))
        self.assertFalse(drag_pace.hear(None))

    def test_what_it_was_taken_sooner_by_is_given_back(self):
        pace = drag_pace.Pace(lambda: 0.0)
        pace.over(.050, .020)
        self.assertAlmostEqual(pace.lead, drag_pace.LEAD + .020)
        pace.over(.050, .400)                   # the hand had been at rest
        self.assertAlmostEqual(pace.lead, drag_pace.LEAD + .020)
        for _ in range(40):
            pace.over(.050, 0.0)
        self.assertLess(pace.lead, drag_pace.LEAD + .001)
        for _ in range(9):
            pace.over(.050, .040)
        self.assertEqual(pace.lead, drag_pace.SOONEST)

    def test_one_for_each_picture_and_as_late_as_it_can_be(self):
        for takes in (.020, .037, .060, .091, .180):
            drag = Drag(lambda now, takes=takes: takes).run(6.0)
            steady = drag.ages[4:]
            # From where the mouse was 15 ms before at most, look and way (5) in it; at every 30 ms it was 20, and up to 35.
            self.assertLess(sum(steady) / len(steady), .0135, takes)
            self.assertLess(max(steady), .016, takes)
            self.assertLessEqual(drag.looks, len(drag.ages) * 1.1 + 6, takes)
            # The renderer does not wait for it.
            self.assertLess(drag.idle / len(drag.ages), .002, takes)

    def test_a_renderer_whose_steps_differ(self):
        drag = Drag(lambda now: .060 if int(now * 3) % 2 else .100).run(8.0)
        steady = drag.ages[4:]
        self.assertLess(sum(steady) / len(steady), .022)
        self.assertLess(drag.idle / len(drag.ages), .008)
        self.assertLess(drag.looks, len(drag.ages) * 1.9)

    def test_a_first_step_that_takes_twice_as_long(self):
        # (Render Booleans of 30 parts: 411 ms, then 211, 198, 188 ...)
        drag = Drag(lambda now: .41 if now < .3 else .19, look=.030).run(4.0)
        self.assertLess(drag.idle, .070)

    def test_nothing_known_yet(self):
        clock = [10.0]
        pace = drag_pace.Pace(lambda: clock[0])
        self.assertEqual(pace.due(), 0.0)               # a drag's first look is at once
        pace.looked(.004, True)
        self.assertAlmostEqual(pace.due(), drag_pace.AGAIN)     # its step waits: a newer one only after a while
        pace.taken_up()
        clock[0] += .031
        self.assertEqual(pace.due(), 0.0)               # how long steps take is not known: as before
        pace.looked(.004, False)                        # the hand rests: nothing to send
        self.assertAlmostEqual(pace.due(), drag_pace.AGAIN)

    def test_a_renderer_at_rest_is_not_waited_for(self):
        clock = [10.0]
        pace = drag_pace.Pace(lambda: clock[0])
        pace.taken_up()
        clock[0] += .080
        pace.over(.080)
        clock[0] += 1.0
        self.assertEqual(pace.due(), 0.0)
        pace.taken_up()
        self.assertGreater(pace.due(), .060)
        clock[0] += drag_pace.LONGEST                   # one that never says it is done
        self.assertEqual(pace.due(), 0.0)
        pace.begin()
        self.assertIsNone(pace.takes)


class Told(unittest.TestCase):
    def test_both_renderers_tell(self):
        read = lambda name: (ROOT / name).read_text(encoding='utf-8')
        for name in ('xpu2/interactive/xpu2_session.cc', 'moonlightipr/session/moonlightipr_session.cpp'):
            self.assertIn('event("STEP", ', read(name))
            self.assertIn('event("TAKEN", ', read(name))
        for name in ('persistent', 'moonlightipr_session'):
            session = read('kit/MoonRayForModo/python/moonray_modo/%s.py' % name).replace(' ', '')
            self.assertIn("iflen(parts)in(4,5)andparts[1]=='STEP':", session)
            self.assertIn('self.stepped.emit(int(parts[2]),float(parts[3])/1000,float(parts[4])/1000iflen(parts)>4else0.0)', session)
        panel = read('kit/MoonRayForModo/python/moonray_modo/panel.py')
        self.assertIn('session.acknowledged.connect(self._renderer_took);session.taken.connect(self._renderer_took);session.stepped.connect(self._renderer_over)', panel)
        self.assertIn('if held and (ipr or xdrag) and self.pace.due()>self._due_by:', panel)


if __name__ == '__main__':
    unittest.main()
