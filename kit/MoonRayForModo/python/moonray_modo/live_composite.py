# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The Composite following its graph as it is edited: the compositor program kept running (modo_composite --serve), the
render's buffers read into it once, its picture handed back in memory it shares with Modo.

Every edit went by the disk before (cached_composite): each buffer the graph takes read again by the image tool and made
another file on Modo's own thread, the program started anew and the graphics card with it, its picture written, written
once more by the image tool and read again to be shown. The user, 2026-12-26: "a preview update takes about 1-2 seconds".
The graph's steps themselves take a few milliseconds.

One run at a time, by the graph asked for last, and none while the picture before it is still being made ready to show: those
a value passes through faster than that are passed over. (A picture come while another is made ready puts that one aside,
buffer_cache: made as fast as they could be, none of a dragged value's was shown until it stood still.)

Making a picture ready to show takes far longer than the graph does (1920 by 1080 through ACES 0.1 s, ACES 2 0.2 s): while a
value is dragged the program draws it as well, through the display's table (display_table), and nothing is waited for."""
from functools import lru_cache
from pathlib import Path
from PySide2 import QtCore
from . import disk_work, native, terminal
from .live_filters import Shared
from .pfm_files import size_of

# What the program answers a run with: one without it runs once and ends (serves).
ANSWER = '@@COMPOSITE'
# How long it is kept with nothing to do, in seconds: the pictures it has read stay on the graphics card meanwhile.
IDLE = 60
# How long a picture is waited for, in seconds, before the program is ended and begun again.
SLOW = 30


@lru_cache(maxsize=4)
def _serves(path, mtime, size):
    return (ANSWER + ' DONE ').encode('ascii') in Path(path).read_bytes()


def serves(program):
    """Whether a compositor program can be kept running and take its pictures in memory (composite.cpp, serve)."""
    def look():
        try:
            stat = Path(program).stat()
            return _serves(str(program), stat.st_mtime_ns, stat.st_size)
        except (OSError, TypeError):
            return False
    return disk_work.known(('composite serves', str(program)), look)


class Picture:
    """A buffer of the render as the program reads it: its file, where that is a PFM the program takes as it is; else the
    uncompressed TIFF the image tool makes of it with these arguments, once a render. otherwise: what is run in their place
    should they fail, and what is said then (film_view.back)."""

    def __init__(self, path, arguments=None, otherwise=None, said=''):
        self.path, self.arguments, self.otherwise, self.said = Path(path), arguments, otherwise, said
        self.ready, self.failed, self.process = arguments is None, '', None


class LiveComposite(QtCore.QObject):
    """made(frame, wanted, width, height, pixels, drawn): a picture, rows bottom first as a PFM's; drawn: ready to draw instead,
    8-bit RGBA with its rows from the top. refused(words): there is none. said(words): something to say beside it. gone(): the
    program cannot be kept running here (broken). showing(): whether the picture before is still being made ready to show; once
    it is there, resume()."""

    def __init__(self, parent, made, refused, said, gone, showing=lambda: False):
        super().__init__(parent)
        self.made, self.refused, self.said, self.gone, self.showing = made, refused, said, gone, showing
        self.frame = None           # the render whose pictures it has
        # What was asked for last and is not begun: (render, wanted, program, [(slot, Picture)], text, drawn); and the run it
        # is at: (number, what was asked, width, height).
        self.asked = self.busy = None
        self.reading = []           # the pictures the image tool is at
        self.shared = None          # where the program puts its picture
        self.number = self.failures = 0
        self.partial = ''
        self.broken = False
        self.process = QtCore.QProcess(self)
        terminal.watch(self.process, 'Compositor', resident=True)
        self.process.setProcessChannelMode(QtCore.QProcess.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._answered)
        self.process.finished.connect(self._ended)
        self.process.errorOccurred.connect(self._error)
        self.idle, self.slow = QtCore.QTimer(self), QtCore.QTimer(self)
        for timer, seconds, does in ((self.idle, IDLE, self.end), (self.slow, SLOW, self._no_answer)):
            timer.setSingleShot(True)
            timer.setInterval(seconds * 1000)
            timer.timeout.connect(does)

    # ---- what is asked
    def request(self, frame, wanted, program, reads, text, drawn=False):
        """The picture of a render by a graph: reads, [(slot, Picture)] of the buffers it takes, and text(loads, target), the
        steps as the program reads them (compositor.program_text). drawn: they have it drawn."""
        if frame is not self.frame:
            self._let_go()
            self.frame = frame
        self.idle.stop()
        self.asked = (frame, wanted, program, reads, text, drawn)
        self._next()

    def at(self, frame, wanted, drawn=False):
        """Whether this very picture is asked for already, or being made; drawn: or it drawn."""
        if frame is not self.frame:
            return False
        last = self.asked or (self.busy and self.busy[1])
        return bool(last) and last[0] is frame and last[1] == wanted and (drawn or not last[5])

    def _next(self):
        if self.asked is None or self.busy is not None:
            return
        reads = self.asked[3]
        pictures = list({id(picture): picture for _, picture in reads}.values())
        failed = next((picture.failed for picture in pictures if picture.failed), '')
        if failed:
            self.asked = None
            self.refused(failed)
            return
        wait = [picture for picture in pictures if not picture.ready]
        for picture in wait:
            self._read(picture)
        if not wait and (self.asked[5] or not self.showing()):
            self._run()

    def resume(self):
        """The picture before is shown: on with what was asked for last."""
        self._next()

    # ---- the render's buffers
    def _read(self, picture):
        """The image tool set to a buffer, where it is not at it already: a process each, beside each other."""
        if picture.ready or picture.failed or picture.process is not None:
            return
        process = picture.process = QtCore.QProcess(self)
        terminal.watch(process, 'Compositor')
        process.setProcessChannelMode(QtCore.QProcess.MergedChannels)
        process.setProcessEnvironment(self._environment())
        process.finished.connect(lambda code, status: self._was_read(picture, process, code == 0 and status == QtCore.QProcess.NormalExit))
        process.errorOccurred.connect(lambda error: self._was_read(picture, process, False) if error == QtCore.QProcess.FailedToStart else None)
        process.setProgram(str(Path(self.frame['runtime']) / 'oiiotool.exe'))
        process.setArguments([str(argument) for argument in picture.arguments])
        self.reading.append(picture)
        process.start()

    def _was_read(self, picture, process, well):
        if picture.process is not process:
            return      # let go of meanwhile (_let_go)
        self.reading.remove(picture)
        picture.process = None
        log = '' if well else process.errorString() + ' ' + process.readAllStandardOutput().data().decode('utf-8', errors='replace')[-300:]
        process.deleteLater()
        if well and picture.path.is_file():
            picture.ready = True
        elif picture.otherwise:
            self.said(picture.said)
            picture.arguments, picture.otherwise = picture.otherwise, None
        else:
            picture.failed = 'The composite could not be made; the other buffers are as they were. ' + log
        self._next()

    def _let_go(self):
        """The last render's pictures dropped, here and in the program."""
        self.asked = None
        for picture in self.reading:
            process, picture.process = picture.process, None
            process.kill()
            process.deleteLater()
        self.reading = []
        if self.running() and self.frame is not None:
            self.process.write(b'forget\n')
        self.frame = None

    # ---- the program
    def _environment(self):
        environment = QtCore.QProcessEnvironment()
        for key, value in native.environment(self.frame['runtime']).items():
            environment.insert(key, value)
        return environment

    def running(self):
        return self.process.state() != QtCore.QProcess.NotRunning

    def _run(self):
        asked, self.asked = self.asked, None
        frame, wanted, program, reads, text, drawn = asked
        try:
            size = size_of(reads[0][1].path)
            if self.shared is None or self.shared.size != size:
                self.shared = Shared(*size)
            if self.running() and self.process.program() != str(program):
                self.process.kill()
                self.process.waitForFinished(2000)
            if not self.running():
                self.partial = ''
                self.process.setProcessEnvironment(self._environment())
                self.process.setProgram(str(program))
                self.process.setArguments(['--serve'])
                self.process.start()
            self.number += 1
            lines = text([(slot, picture.path) for slot, picture in reads], 'memory:' + self.shared.name)
            self.busy = (self.number, asked) + size
            self.process.write(('run %d %d\n%s' % (self.number, lines.count('\n'), lines)).encode('utf-8'))
            self.slow.start()
        except (OSError, ValueError) as exc:
            self.busy = None
            self.refused('Cannot make the composite: %s' % exc)

    def _answered(self):
        self.partial += self.process.readAllStandardOutput().data().decode('utf-8', errors='replace')
        while '\n' in self.partial:
            line, self.partial = self.partial.split('\n', 1)
            words = line.strip().split(' ', 3)
            if len(words) < 3 or words[0] != ANSWER or self.busy is None or words[2] != str(self.busy[0]):
                continue
            if words[1] == 'DONE':
                self._done()
            elif words[1] == 'FAILED':
                self._over()
                if self.asked is None:
                    self.refused('The composite could not be made; the other buffers are as they were. ' + (words[3] if len(words) > 3 else ''))
                self._next()
        self.partial = self.partial[-65536:]

    def _over(self):
        self.busy = None
        self.slow.stop()
        self.idle.start()

    def _done(self):
        _, asked, width, height = self.busy
        self._over()
        self.failures = 0
        try:
            pixels = self.shared.drawn() if asked[5] else self.shared.get()
        except ValueError as exc:
            self.refused('Cannot make the composite: %s' % exc)
        else:
            self.made(asked[0], asked[1], width, height, pixels, asked[5])
        self._next()

    def _no_answer(self):
        if self.busy is not None and self.running():
            self.process.kill()     # begun again (_ended)

    def _ended(self, code, status):
        busy, self.busy = self.busy, None
        self.slow.stop()
        if busy is None:
            return
        # In the middle of a picture: begun again, twice, then no more.
        self.failures += 1
        if self.failures > 2:
            self._break()
            return
        if self.asked is None and busy[1][0] is self.frame:
            self.asked = busy[1]
        self._next()

    def _error(self, error):
        if error == QtCore.QProcess.FailedToStart:
            self.busy = None
            self.slow.stop()
            self._break()

    def _break(self):
        self.broken = True
        self.asked = None
        self.gone()

    # ---- its end
    def end(self):
        """The program ended and what it had dropped; the next request begins it again. (What the image tool made of a render's
        buffers is kept on the disk with that render.)"""
        self.idle.stop()
        self.slow.stop()
        self.busy = self.shared = None
        self._let_go()
        if self.running():
            self.process.kill()

    def close(self):
        self.end()
        if self.running():
            self.process.waitForFinished(2000)
