# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""When a drag that a renderer follows is looked at next: just before the renderer is done with the step it has.

It was looked at every 30 ms, whatever the renderer was at. A step set out from where the mouse had been 15 ms before, on average, and where a step
takes 90 ms two looks in three went for nothing, 4 ms of Modo's thread each, which draws Modo's own view (2026-12-31). The renderers tell how long
each step took them ("@@MODO_SESSION STEP <its number> <milliseconds>"), and one takes about as long as the one before it. So there is one look for
each picture now, as late as it can be, and its step is there as the renderer turns to it.

What the renderer says is heard once Modo's thread comes to it, which may be a move of the mouse and a picture of Modo's own view later. So it says
when it took a step up, by the clock that all of the system's programs have ("@@MODO_SESSION TAKEN <its number> <seconds>"); and of each step how
long it had waited for it ("STEP ... <milliseconds waited>"): the next look is taken that much sooner, for Modo's thread comes to a look late too."""
import time

# What lies between a look and the renderer beside the look's own work: Modo's thread busy with something of its own, the command's way.
LEAD = 0.006
# Looks no closer than this, and one more after so long where the renderer takes longer than it did: the newest step takes the waiting one's place.
CLOSEST, AGAIN = 0.010, 0.030
# A renderer that says nothing for so long is not waited for (its first picture of a drag, a scene it loads anew).
LONGEST = 0.300
# A renderer that waited for longer than the first had its step late; for longer than the second, the hand was at rest. No look is taken sooner by more
# than the third; and with each step that was there in time a tenth of what it was taken sooner by is given back.
LATE, RESTED, SOONEST, BACK = 0.002, 0.100, 0.060, 0.1
_AHEAD = []


def here(at):
    """The system's time (its performance counter, in seconds: what the renderers say) by time.perf_counter, which in Modo's Python (3.9) counts from
    its own start: the system's only from 3.10 on. None where it cannot be told."""
    if not _AHEAD:
        import ctypes
        try:
            kernel, ticks, second = ctypes.WinDLL('kernel32'), ctypes.c_longlong(), ctypes.c_longlong()
            kernel.QueryPerformanceFrequency(ctypes.byref(second))
            kernel.QueryPerformanceCounter(ctypes.byref(ticks))
            _AHEAD.append(ticks.value / second.value - time.perf_counter())
        except Exception:
            _AHEAD.append(None)
    return None if _AHEAD[0] is None else at - _AHEAD[0]


def hear(session):
    """What a renderer's session has said by now is read, and acted on. Windows hands it to Modo's thread only once that waits for something to do, and in a
    quick pull the next move of the mouse is there before it has to: that a step had been taken up, upon which the newest one goes out to the renderer, was heard
    up to 80 ms late, and the renderer, done with it after 30, was left without one (2027-01-01). Costs a few millionths of a second where there is nothing."""
    process = getattr(session, 'process', None)
    if process is None:
        return False
    try:
        return process.state() == process.Running and bool(process.waitForReadyRead(0))
    except RuntimeError:        # (the session is gone, and Qt's object with it)
        return False


class Pace:
    def __init__(self, clock=time.perf_counter):
        self.clock = clock
        self.begin()

    def begin(self):
        """A drag begins: nothing is known of how long its steps take."""
        self.taken = self.takes = self.looked_at = self.sent_at = None
        self.waiting, self.look, self.lead, self.stamped = False, 0.004, LEAD, False

    def looked(self, seconds, sent):
        """The drag was looked at, which took so long; sent: with a step for the renderer."""
        self.looked_at = self.clock()
        self.look += 0.3 * (seconds - self.look)
        self.waiting = self.waiting or bool(sent)
        if sent:
            self.sent_at = self.looked_at

    def taken_up(self, at=None):
        """The renderer has taken a step up, and is at it. at: since when, where it says so: one sent after that waits still."""
        if at is None and self.stamped:
            return              # (it says when besides, with the next word)
        now = self.clock()
        if at is not None and not now - LONGEST < at <= now + 0.001:
            at = None           # (heard of so late that it says nothing, or no time of this clock's)
        self.stamped = at is not None
        self.taken = now if at is None else min(at, now)
        self.waiting = at is not None and self.sent_at is not None and self.sent_at > at

    def over(self, seconds, waited=0.0):
        """It is done with a step, which took it so long. A shorter one than those before it is believed at once, a longer one by halves: a drag's
        first step takes twice as long as the others, and a look that comes too soon costs nothing, where one that comes too late has the
        renderer wait for it (40 ms at each of the first five steps, 2026-12-31)."""
        self.takes = seconds if self.takes is None else min(seconds, 0.5 * (self.takes + seconds))
        if LATE < waited < RESTED:
            self.lead = min(self.lead + waited, SOONEST)
        elif waited <= LATE:
            self.lead += BACK * (LEAD - self.lead)
        self.taken = None

    def due(self):
        """How long until the next look, in seconds; 0: now."""
        now = self.clock()
        last = now - self.looked_at if self.looked_at is not None else LONGEST
        wait = CLOSEST - last
        if self.waiting:
            wait = max(wait, AGAIN - last)
        if self.taken is not None and now - self.taken < LONGEST:
            wait = max(wait, self.taken + self.takes - self.look - self.lead - now if self.takes is not None else AGAIN - last)
        return max(0.0, wait)
