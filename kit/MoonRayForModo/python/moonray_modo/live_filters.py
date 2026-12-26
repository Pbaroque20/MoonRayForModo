# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A display filter shown while MoonLightIPR renders (moonlightipr_filters): its newest picture through the filter each
time the filter is free, by modo_display_filters.exe kept running (--serve). Pictures that come faster than they are
filtered are passed over, never queued: the one shown is of the newest there was."""
from pathlib import Path
import tempfile
import time
from PySide2 import QtCore
from . import denoised_filters, entities, moonlightipr_filters, native, terminal

# While a render goes on, how old the other pictures a filter reads (depth, normals) may grow before they are asked for
# again, in seconds: they are what the camera sees first, and settle long before the light does.
REFRESH = 2.0
# How long the program is kept once no filter is looked at, in seconds: looking back and forth starts it once.
IDLE = 60


class LiveFilters(QtCore.QObject):
    # (render, buffer, width, height, pixels, {'beauty': the picture it was made from})
    made = QtCore.Signal(object)
    said = QtCore.Signal(str)

    def __init__(self, parent, look):
        """look(picture): have MoonLightIPR send this picture from now on, 'beauty' or an AOV's buffer key."""
        super().__init__(parent)
        self.look = look
        self.key = None             # the filter's buffer looked at, or None
        self.filter = None          # that filter's buffer as a render makes it (entities.filter_buffer)
        self.held = False           # pictures are someone else's for now (Export AOVs)
        self.inputs, self.pictures, self.refused = {}, {}, None
        self.looking, self.last_round = 'beauty', set()
        self.snapshot = self.runtime = self.name = None
        self.scene = None           # the scene of filters the program holds
        self.text = (None, None)    # (what it was written for, the scene of filters)
        self.busy = None            # the run it is at: (number, render, width, height, the beauty)
        self.waiting = False        # a newer picture came meanwhile
        self.number = self.failures = 0
        self.partial = ''
        self.directory = None
        self.process = QtCore.QProcess(self)
        terminal.watch(self.process, 'Display filters', resident=True)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._finished)
        self.process.errorOccurred.connect(self._error)
        self.idle = QtCore.QTimer(self)
        self.idle.setSingleShot(True)
        self.idle.setInterval(IDLE * 1000)
        self.idle.timeout.connect(self.end)

    # ---- what is looked at
    def choose(self, key, snapshot=None, runtime=None):
        """The display filter's buffer now looked at, of this scene; None for any other buffer."""
        if key is None:
            if self.key is not None:
                self.key, self.pictures, self.waiting = None, {}, False
                self.idle.start()
            return
        self.idle.stop()
        if key != self.key:
            self.pictures, self.last_round = {}, set()
        fresh = key != self.key or snapshot is not self.snapshot
        # filter: the filter's own buffer, key that one or the one over the denoised beauty, which differ in the beauty
        # MoonLightIPR sends alone (render._moonlightipr_look).
        self.key, self.filter, self.snapshot, self.runtime = key, entities.filter_buffer(key), snapshot, runtime
        if not fresh:
            return
        self.inputs, missing = moonlightipr_filters.reads(snapshot, self.filter)
        self.name = next((e['name'] for e in entities.display_filters(snapshot) if entities.filter_key(e) == self.filter), key)
        was, self.refused = self.refused, None
        if missing:
            self.refused = moonlightipr_filters.cannot(self.name, missing)
        elif denoised_filters.program(runtime) is None:
            self.refused = 'MoonLightIPR shows the beauty for %s: this runtime has no %s. Install the runtime of this kit.' % (self.name, denoised_filters.PROGRAM)
        if self.refused and self.refused != was:
            self.said.emit(self.refused)
        self.failures = 0

    def others(self):
        """The pictures the filter reads beside the beauty."""
        return sorted({picture for picture, _ in self.inputs.values()} - {'beauty'}) if not self.refused else []

    def hold(self, held):
        """Pictures asked for by someone else (panel_tools._moonlightipr_fetch) are theirs until this is let go."""
        self.held = bool(held)

    # ---- pictures
    def take(self, packet):
        """A picture of MoonLightIPR's, where it is this filter's to have. Returns whether it was."""
        render, picture, width, height, pixels = packet
        if self.key is None or self.held or picture != self.looking:
            return False
        if self.refused:
            self.made.emit((render, self.key, width, height, pixels, {'beauty': (width, height, pixels)}))
            return True
        self.pictures[picture] = (render, width, height, pixels, time.monotonic())
        self.last_round.discard(picture)
        if picture == 'beauty':
            self._run()
        self._ask(render)
        return True

    def done(self, render):
        """The render has come to its end: the other pictures are asked for once more, and the filter's last is of all of
        them as they ended."""
        if self.key is None or self.held or not self.others():
            return
        self.last_round = set(self.others())
        self._ask(render)

    def _ask(self, render):
        """Has MoonLightIPR send the next picture wanted: one the filter lacks, or has of an older render or for too long,
        then the beauty again."""
        now = time.monotonic()
        def stale(picture):
            held = self.pictures.get(picture)
            return held is None or held[0] < render or picture in self.last_round or now - held[4] > REFRESH
        wanted = next((picture for picture in self.others() if stale(picture)), 'beauty')
        if wanted != self.looking:
            self.looking = wanted
            self.look(wanted)

    def begin(self):
        """Which picture is asked for as a render begins: the one it was at, or the beauty."""
        if self.looking not in self.others():
            self.looking = 'beauty'
        return self.looking

    # ---- the program
    def _run(self):
        if self.key is None or self.refused:
            return
        if self.busy is not None:
            self.waiting = True
            return
        self.waiting = False
        beauty = self.pictures.get('beauty')
        if beauty is None or any(self.pictures.get(p, (0, 0, 0))[1:3] != beauty[1:3] for p in self.others()):
            return      # one of them is still to come, at this size
        render, width, height = beauty[:3]
        try:
            written = (id(self.snapshot), self.filter, width, height)
            if self.text[0] != written:
                self.text = (written, denoised_filters.scene_text(self.snapshot, width, height, [self.filter]))
            text = self.text[1]
            if self.process.state() == QtCore.QProcess.NotRunning:
                self._start()
            folder = Path(self.directory.name)
            lines = []
            if self.scene != text:
                scene = folder / 'filters.rdla'
                scene.write_text(text, encoding='utf-8')
                self.scene = text
                lines.append(['scene', scene])
            for picture in {picture for picture, _ in self.inputs.values()}:
                with (folder / (picture + '.pfm')).open('wb') as stream:
                    stream.write(('PF\n%d %d\n-1.0\n' % (width, height)).encode('ascii'))
                    stream.write(self.pictures[picture][3])
            fields = []
            for name, (picture, held) in sorted(self.inputs.items()):
                fields += ['--input', entities.INPUT_PREFIX + name, folder / (picture + '.pfm'), moonlightipr_filters.channels(held, self.snapshot)]
            self.number += 1
            lines.append(['run', self.number] + fields + ['--output', denoised_filters.OUTPUT_PREFIX + self.filter, folder / 'filtered.pfm'])
            self.process.write(''.join('\t'.join(str(field) for field in line) + '\n' for line in lines).encode('utf-8'))
            self.busy = (self.number, self.key, render, width, height, beauty[3])
        except (OSError, ValueError, KeyError) as exc:
            self._refuse('MoonLightIPR shows the beauty for %s: %s' % (self.name, exc))

    def _start(self):
        environment = QtCore.QProcessEnvironment()
        for key, value in native.environment(self.runtime).items():
            environment.insert(key, value)
        self.process.setProcessEnvironment(environment)
        self.scene, self.partial = None, ''
        if self.directory is None:
            self.directory = tempfile.TemporaryDirectory(prefix='MoonLightIPRFilters-')
        self.process.setProgram(str(denoised_filters.program(self.runtime)))
        self.process.setArguments(['--serve'])
        self.process.start()

    def _read(self):
        self.partial += self.process.readAllStandardOutput().data().decode('utf-8', errors='replace')
        while '\n' in self.partial:
            line, self.partial = self.partial.split('\n', 1)
            words = line.strip().split(' ', 3)
            if len(words) < 3 or words[0] != '@@MODO_FILTERS' or words[1] not in ('DONE', 'FAILED') or not words[2].isdigit():
                continue
            if words[1] == 'FAILED':
                # A scene that could not be read fails the picture asked of it too: the first says why.
                self.busy, self.scene = None, None
                if not self.refused:
                    self._refuse('MoonLightIPR shows the beauty for %s: %s' % (self.name, words[3] if len(words) > 3 else 'the filter failed'))
            elif self.busy is not None and int(words[2]) == self.busy[0]:
                self._made()
        self.partial = self.partial[-65536:]

    def _made(self):
        _, key, render, width, height, beauty = self.busy
        self.busy, self.failures = None, 0
        try:
            with (Path(self.directory.name) / 'filtered.pfm').open('rb') as stream:
                stream.seek(-width * height * 12, 2)
                pixels = stream.read()
        except OSError as exc:
            self._refuse('MoonLightIPR shows the beauty for %s: %s' % (self.name, exc))
            return
        if key == self.key:
            self.made.emit((render, key, width, height, pixels, {'beauty': (width, height, beauty)}))
        if self.waiting:
            self._run()

    def _refuse(self, why):
        """The filter cannot be shown for this scene as it is: said, and the beauty shown in its place until it changes."""
        self.waiting, self.refused = False, why
        self.said.emit(why)
        beauty = self.pictures.get('beauty')
        if self.key is not None and beauty is not None:
            self.made.emit((beauty[0], self.key) + beauty[1:4] + ({'beauty': beauty[1:4]},))

    def _finished(self, code, status):
        busy, self.busy, self.scene = self.busy, None, None
        if busy is None or self.key is None:
            return
        # It ended in the middle of a picture: begun again with the next one, twice, then no more for this scene.
        self.failures += 1
        if self.failures > 2:
            from .dll_check import explain
            why = explain(code, self.process.program(), native.environment(self.runtime).get('PATH'))
            self._refuse('MoonLightIPR shows the beauty for %s: %s' % (self.name, why or 'the display filters ended unexpectedly (0x%08X)' % (code & 0xffffffff)))
        else:
            self._run()

    def _error(self, error):
        if error == QtCore.QProcess.FailedToStart and self.key is not None:
            self.busy = None
            self._refuse('MoonLightIPR shows the beauty for %s: the display filters could not start (%s)' % (self.name, self.process.errorString()))

    # ---- its end
    def running(self):
        return self.process.state() != QtCore.QProcess.NotRunning

    def end(self):
        """The program ended, what it was making and the pictures it was given dropped (another scene in Modo ends every
        process of the last one's, render.end_all); the next picture starts it again."""
        self.idle.stop()
        self.busy, self.waiting, self.scene, self.pictures = None, False, None, {}
        if self.running():
            self.process.kill()

    def close(self):
        self.key = None
        self.end()
        if self.running():
            self.process.waitForFinished(2000)
        if self.directory is not None:
            try:
                self.directory.cleanup()
            except OSError:
                pass
            self.directory = None
