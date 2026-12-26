# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A picture in memory converted for display by modo_display_stream.exe through Qt's own process pipes, on Modo's
event loop: no Python thread.

The thread that did it (memory_display.Worker) waited for Python's lock before it could even begin, and inside Modo the
lock is free mostly while the kit's own code runs: during a followed drag a picture waited 110 to 150 ms (up to 520) to
start a 29 ms conversion (the user's drags of 2026-12-16). Here Python runs only to hand the picture to the process and to
take the result back; the process converts in the meantime, and Qt says when its answer has come."""
import mmap
import os
import struct
import time
from functools import lru_cache
from pathlib import Path
from PySide2 import QtCore
from . import disk_work, display_stream, native


SHARED = b'modo-display-shared-v1'
SMALL = 16


@lru_cache(maxsize=4)
def _shares(path, mtime, size):
    return SHARED in Path(path).read_bytes()


def shares(runtime):
    """Whether the runtime's display processor takes a picture in shared memory (modo_display_stream.cpp)."""
    helper = Path(runtime) / 'modo_display_stream.exe'

    def look():
        try:
            stat = helper.stat()
        except OSError:
            return False
        return _shares(str(helper), stat.st_mtime_ns, stat.st_size)
    return disk_work.known(('display shares', str(helper)), look)


class Job(QtCore.QObject):
    """One conversion, shaped as memory_display.Worker is for buffer_cache._memory_finished: its outcome, when it began
    and ended, and wait() (it is over once it has its outcome)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.outcome = None
        self.began = time.perf_counter()
        self.ended = None

    def wait(self, timeout=0):
        return self.outcome is not None


class Stream(QtCore.QObject):
    """The display processor kept running between pictures, started again for other settings or once it has stopped."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = None
        self.signature = None
        self.pending = None      # (job, done) of the picture being converted
        self.received = bytearray()
        # The shared mappings (name, size, mmap) the picture goes in and its result comes out of, kept while pictures
        # are the same size: through the pipes each went in Qt's chunks, each when Modo's busy loop let it (112 to
        # 172 ms a picture during the user's drags, 2026-12-16), where a copy into memory takes a millisecond.
        self.shared = None
        self.counter = 0
        self.unasked = 0         # answers still to come to pictures nobody waits for (expect)

    def running(self):
        return self.process is not None and self.process.state() != QtCore.QProcess.NotRunning

    def expect(self, kind, settings, runtime):
        """The processor started before there is a picture, a small one sent through it: its start and its first conversion
        (its libraries, its colour transform: 0.16 s, 0.5 s beside a renderer reading its scene) are over by the time the
        first picture comes."""
        if self.pending is not None or self.running():
            return
        args, signature = display_stream.command(kind, settings, runtime)
        self._start(args, signature, runtime)
        self.unasked = 1
        self.process.write(struct.pack('<III', SMALL, SMALL, 0) + bytes(SMALL * SMALL * 12))

    def _start(self, args, signature, runtime):
        self.stop()
        process = QtCore.QProcess(self)
        environment = QtCore.QProcessEnvironment()
        for key, value in native.environment(runtime).items():
            environment.insert(key, value)
        process.setProcessEnvironment(environment)
        process.setStandardErrorFile(QtCore.QProcess.nullDevice())
        process.readyReadStandardOutput.connect(self._read)
        process.finished.connect(self._ended)
        process.errorOccurred.connect(self._ended)
        process.setProgram(args[0])
        process.setArguments(args[1:])
        process.start()
        self.process, self.signature = process, signature

    def convert(self, pixels, width, height, kind, settings, runtime, done):
        """Converts pixels (float RGB, width x height) and calls done(data, width, height, error) on Modo's thread.
        Returns the Job. One picture at a time: the caller waits for done before the next (buffer_cache.busy)."""
        job = Job(self)
        if self.pending is not None:
            raise RuntimeError('The display processor is converting another picture')
        if width <= 0 or height <= 0 or len(pixels) != width * height * 12:
            raise ValueError('Invalid float image size')
        args, signature = display_stream.command(kind, settings, runtime)
        if self.process is None or signature != self.signature or self.process.state() == QtCore.QProcess.NotRunning:
            self._start(args, signature, runtime)
        self.pending = (job, done)
        if not self.unasked:
            self.received = bytearray()
        if shares(runtime):
            names = self._mappings(width, height)
            self.shared[2][:len(pixels)] = pixels
            request = ('%s %s %s %d %d' % (SHARED.decode(), names[0], names[1], width, height)).encode('ascii')
            self.process.write(struct.pack('<III', 0, 0, len(request)) + request)
            return job
        # Written into Qt's buffer at once; Qt feeds the pipe as the process reads it.
        self.process.write(struct.pack('<III', width, height, 0))
        self.process.write(bytes(pixels))
        return job

    def _mappings(self, width, height):
        """The two named mappings for a picture of this size: made anew when the size changes."""
        if self.shared is None or self.shared[0] != (width, height):
            self._unmap()
            self.counter += 1
            base = 'Local\\MoonRayForModoDisplay_%d_%d' % (os.getpid(), self.counter)
            names = (base + '_in', base + '_out')
            self.shared = ((width, height), names, mmap.mmap(-1, width * height * 12, tagname=names[0]),
                           mmap.mmap(-1, width * height * 4, tagname=names[1]))
        return self.shared[1]

    def _unmap(self):
        if self.shared is not None:
            for view in self.shared[2:]:
                try:
                    view.close()
                except Exception:
                    pass
        self.shared = None

    def _finish(self, data, width, height, error):
        if self.pending is None:
            return
        job, done = self.pending
        self.pending = None
        job.ended = time.perf_counter()
        job.outcome = (data, width, height, error)
        done(job)

    @QtCore.Slot()
    def _read(self):
        process = self.process
        if process is None:
            return
        self.received += process.readAllStandardOutput().data()
        while self.unasked and len(self.received) >= 12:
            # A picture nobody waits for (expect): its answer, or its error, passed over.
            status, width, height = struct.unpack('<III', bytes(self.received[:12]))
            size = 12 + (width * height * 4 if status == 1 else 0 if status else width)
            if len(self.received) < size:
                return
            del self.received[:size]
            self.unasked -= 1
        if self.pending is None or len(self.received) < 12:
            return
        status, width, height = struct.unpack('<III', bytes(self.received[:12]))
        if not status:
            # An error: its text follows, width bytes long.
            if width > 4096:
                self._failed('Invalid display error response')
            elif len(self.received) >= 12 + width:
                self._failed(bytes(self.received[12:12 + width]).decode('utf-8', errors='replace'))
            return
        if status == 2 and self.shared is not None and (width, height) == self.shared[0]:
            # The result is in the output mapping.
            del self.received[:12]
            self._finish(bytes(self.shared[3][:width * height * 4]), width, height, '')
            return
        if status != 1 or not width or not height or width * height * 12 > 512 * 1024 * 1024:
            self._failed('Invalid display image response')
            return
        size = width * height * 4
        if len(self.received) >= 12 + size:
            data = bytes(self.received[12:12 + size])
            del self.received[:12 + size]
            self._finish(data, width, height, '')

    def _failed(self, error):
        # The processor is started afresh for the next picture.
        self.stop()
        self._finish(None, 0, 0, error)

    @QtCore.Slot()
    def _ended(self, *args):
        if self.pending is not None:
            self._finish(None, 0, 0, 'Display processor stopped before completing the image')

    def stop(self):
        process, self.process, self.signature = self.process, None, None
        if process is not None:
            for signal in (process.readyReadStandardOutput, process.finished, process.errorOccurred):
                try:
                    signal.disconnect()
                except (RuntimeError, TypeError):
                    pass
            if process.state() != QtCore.QProcess.NotRunning:
                process.kill()
                process.waitForFinished(2000)
            process.deleteLater()
        self.received = bytearray()
        self.unasked = 0
        self._unmap()
