# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Texture conversions run side by side while a scene is written, and waited for once at its end.

Each conversion (maketx for MoonRay, oiiotool for MoonLightIPR) is a program of its own, run once per texture and
cached. Run one after another, a scene of a few hundred textures took minutes to convert (a tester's: 9 minutes).
Inside together(), a conversion is started and the scene goes on being written with the path it will have; at the
end of together() every conversion is waited for, and the first that failed is raised. Outside it, a conversion is
done at once, as before.
"""
import concurrent.futures
import contextlib
import contextvars
import os
import threading

_pool = None
_lock = threading.Lock()
_batch = contextvars.ContextVar('moonray_conversion_batch', default=None)


def _executor():
    global _pool
    with _lock:
        if _pool is None:
            # Each converter uses a few threads of its own; half the processor's threads, at most eight at a time.
            _pool = concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(8, (os.cpu_count() or 2) // 2)),
                                                          thread_name_prefix='MoonRayTextures')
        return _pool


class Batch:
    def __init__(self):
        self.jobs = {}

    def submit(self, key, work):
        if key not in self.jobs:
            # Run as the caller would have (its colour settings are context variables), converting at once there.
            context = contextvars.copy_context()
            context.run(_batch.set, None)
            self.jobs[key] = _executor().submit(context.run, work)
        return self.jobs[key]

    def wait(self):
        failed = None
        for job in list(self.jobs.values()):
            try:
                job.result()
            except Exception as error:
                failed = failed or error
        if failed is not None:
            raise failed


@contextlib.contextmanager
def together():
    """Conversions asked for inside run side by side, and are all done when it ends. Nested, the outermost waits."""
    if _batch.get() is not None:
        yield _batch.get()
        return
    batch = Batch()
    token = _batch.set(batch)
    try:
        yield batch
        batch.wait()
    finally:
        _batch.reset(token)


def finished(key):
    """The file key names, made by now: for what reads it as the scene is written, not only names it. Inside together() a
    conversion's path comes back before its file exists (an environment image into the working colour space, read at once:
    "[WinError 2]", the render refused, for any image not yet in the cache). Raises what the conversion raised."""
    batch = _batch.get()
    job = batch.jobs.get(str(key)) if batch is not None else None
    if job is not None:
        job.result()


class Beside:
    """Files that nothing waits for as they are made: who asks for one goes on with what there is, and looks again once it is there (made).
    A finer version of an image that MoonLightIPR's card asked for held the next edit back until it was made, 5.6 s for three images
    (2026-12-31)."""
    # At once, each with a program of a few threads, below the rest of the machine's work (calm).
    AT_ONCE = 3

    def __init__(self):
        self.jobs, self.refused, self.lock, self.locks = {}, set(), threading.Lock(), {}
        self.over = set()   # done, with something else of the same file still being made: not begun again meanwhile
        self._made, self._pool = 0, None
        self.total = 0      # how many were made in all: what was put together before a file was there is put together again by it

    def alone(self, name):
        """For one job at a time on this file."""
        with self.lock:
            return self.locks.setdefault(name, threading.Lock())

    def doing(self, name):
        """Whether something is being made of this file."""
        with self.lock:
            return any(key[0] == name for key in self.jobs)

    def take(self, key, work):
        """Whether work is done beside, or being done. key: the file it makes, and what else it is for. Not one that could not be done before:
        who asks for it does it then, and hears why."""
        with self.lock:
            if key in self.refused:
                return False
            if key not in self.jobs and key not in self.over:
                if self._pool is None:
                    self._pool = concurrent.futures.ThreadPoolExecutor(max_workers=self.AT_ONCE, thread_name_prefix='MoonRayFinerTextures')
                context = contextvars.copy_context()    # (the caller's colour settings)
                context.run(_batch.set, None)
                context.run(_calm.set, True)
                self.jobs[key] = self._pool.submit(context.run, self._do, key, work)
            return True

    def _do(self, key, work):
        try:
            work()
            made = True
        except Exception:
            made = False
        with self.lock:
            self.jobs.pop(key, None)
            if made:
                self._made += 1
                self.total += 1
            else:
                self.refused.add(key)
            self.over = {held for held in self.over | {key} if any(held[0] == other[0] for other in self.jobs)}

    def busy(self):
        return bool(self.jobs)

    def made(self):
        """How many were made since this was asked last."""
        with self.lock:
            made, self._made = self._made, 0
        return made


BESIDE = Beside()
_calm = contextvars.ContextVar('moonray_conversion_calm', default=False)


def priority():
    """What a converter's program is started with: below the rest of the machine's work where nothing waits for it (BELOW_NORMAL_PRIORITY_CLASS)."""
    return 0x4000 if _calm.get() else 0


def run(key, work):
    """Do work (which makes the file key names) now, or, inside together(), alongside the others."""
    batch = _batch.get()
    if batch is None:
        work()
    else:
        batch.submit(key, work)
