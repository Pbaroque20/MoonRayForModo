# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Make the Composite buffer of a finished render from the buffers it has kept, without touching the renderer: by the
compositor program kept running where the runtime's can be (live_composite), and step by step through files where not."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import tempfile
from PySide2 import QtCore
from . import compositor, entities, film_view, native, outputs
from . import terminal


class CachedComposite(QtCore.QObject):
    """Runs the scene's compositor graph over the kept frame, one node after another, and adds what it makes to the
    frame as its composite buffer. Asked again with another graph, or of another frame, while it is at work, it
    finishes what it is at and then does what was last asked."""
    def __init__(self, cache):
        super().__init__(cache)
        self.cache = cache; self.job = None; self.requested = None; self.directory = None; self.steps = []; self.log = ''
        self.expected = None; self.result = None; self.otherwise = ()
        # The program kept running (live_composite), once there is something to make; and whether the graph followed is one
        # being edited, which the scene does not have yet (edited).
        self.live = None; self.editing = False
        self.wanting = None     # what was asked for last (wanted), None where there is none to make
        # Called once a new composite is there (the editor's own viewer). And where one is looked at, the preview window and
        # that viewer: each says None where it shows something else, else whether it still makes the last one ready to show.
        self.followers = []; self.viewers = [lambda: self.cache.busy() if self.cache.key == 'composite' else None]
        # A value being dragged is seen drawn by the program through the display's table (_table), and in numbers once it
        # stands still (written). drawers: called with each such picture, (width, height, 8-bit RGBA). Whether what is looked at
        # is one, and whether the preview window has one up; the tables looked up, and what makes one.
        self.drawers = []; self.drawn = self.on_screen = False; self.tables = {}; self.maker = None
        self.process = QtCore.QProcess(self)
        terminal.watch(self.process, 'Compositor')
        self.process.setProcessChannelMode(QtCore.QProcess.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.read)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.error)

    def wanted(self, frame, graph):
        """What tells this frame's composite by this graph from any other, or None where there is none to make: no
        graph, one that does nothing, or one that cannot be made yet."""
        if frame is None or frame.get('partial') or frame.get('snapshot', {}).get('_ipr') or compositor.trivial(graph):
            return None
        needed = compositor.buffers(graph)
        if any((key == 'denoised_beauty' or entities.over_denoised(key)) and key not in frame['files'] for key in needed):
            # The denoiser has not finished, or is off: asked again when it has, and when the display filters over its
            # picture are made (cached_filters).
            return None
        told = [compositor.signature(graph), str(frame.get('denoise_engine') if 'denoised_beauty' in needed else '')]
        if any(entities.over_denoised(key) for key in needed):
            told.append(str(frame.get('denoised_filters')))
        if self.films(frame, needed):
            # A film's picture taken back through the view as it now is.
            told.append(json.dumps(film_view.undone(self.cache._display_of(frame['snapshot']))))
        return ':'.join(told)

    @staticmethod
    def films(frame, needed):
        """Which of the buffers a graph takes are a film's."""
        return film_view.among(frame.get('snapshot'), [key for key in needed if key in frame['files']])

    # ---- the graph followed
    def stored(self, graph):
        """The scene's graph, as the preview window looks at it twice a second: one being edited goes before it until it is
        the scene's too (written)."""
        if not self.editing:
            self.request(graph)

    def edited(self, graph):
        """The graph as it now stands in the editor, which writes it to the scene a moment later: its composite is made at
        once, where one is looked at (and where none is, from the scene, once the value dragged stands still)."""
        self.editing = True
        if any(viewer() is not None for viewer in self.viewers):
            self.request(graph)

    def written(self):
        """The editor's graph is the scene's: what was drawn of it is made in numbers too, and shown as every picture at rest."""
        self.editing = False
        self.tables.clear()     # (a display's table or configuration may be written anew before the next edit)
        if self.live is not None:
            self.again()

    def off_screen(self):
        """The preview window goes back to the pictures held, which a composite that came drawn is none of."""
        if self.on_screen:
            self.on_screen = self.cache.ready_shown = False

    def _held_again(self):
        """What is held is what is to be seen, not what was drawn since."""
        self.drawn = False
        self.off_screen()
        if self.cache.key == 'composite':
            self.cache.serial += 1; self.cache._request()
        self._followed()

    def picture(self, frame=None):
        """The composite of the kept render as it is held, (width, height, pixels) in memory or its file; None where there
        is none."""
        frame = frame or self.cache.frame or {}
        return (frame.get('linear') or {}).get('composite') or (frame.get('files') or {}).get('composite')

    def request(self, graph):
        """Have the composite made by this graph, where it is not made already. Returns nothing; the cache says when
        it is ready or why it cannot be."""
        self.requested = graph
        if self.job is not None or self.cache.closed:
            return
        frame = self.cache.frame
        try:
            wanted = self.wanted(frame, graph)
        except ValueError as exc:
            self._refused('Compositor: ' + str(exc)); return
        self.wanting = wanted
        if wanted is None:
            if frame is not None and (self.picture(frame) is not None or self.drawn):
                # The graph has been emptied: the frame has no composite any more.
                self._drop(frame)
                self._held_again()
            return
        if frame.get('composite_signature') == wanted and self.picture(frame) is not None:
            if self.drawn:
                self._held_again()      # a value dragged and put back
            return
        program = self._program(frame)
        if program is not None:
            try:
                self._follow(frame, graph, wanted, program)
            except (OSError, ValueError, KeyError) as exc:
                self._refused('Cannot make the composite: ' + str(exc))
            return
        try:
            self.directory = tempfile.TemporaryDirectory(prefix='MoonRayComposite-')
            root = Path(self.directory.name)
            # Each Cryptomatte node is a picture of its matte, made from the render's Cryptomatte buffer.
            from . import cryptomatte_pick
            ran, files = compositor.lowered(graph, frame['files'], lambda category, matte: cryptomatte_pick.matte_file(frame, category, matte, root))
            kinds = {key: outputs.display_kind(frame['snapshot'], key) for key in files}
            # A film's picture is taken back through the view first: the Composite is shown through it (film_view).
            before, taken = film_view.back(self.films(frame, compositor.buffers(ran)), files, {}, self.cache._display_of(frame['snapshot']), root)
            files.update(taken)
            # The compositor program where the runtime has it: the graph in one go, on the graphics card or the processor.
            steps, self.result = compositor.jobs(ran, files, kinds, root, composite=compositor.program(frame['runtime']))
            self.steps = before + steps
            self.tool = str(Path(frame['runtime']) / 'oiiotool.exe')
            self.job = (frame, wanted)
            env = QtCore.QProcessEnvironment()
            for key, value in native.environment(frame['runtime']).items():
                env.insert(key, value)
            self.process.setProcessEnvironment(env)
            self.log = ''
            if not self.steps:
                # Nothing to run: the output is one of the frame's own buffers, as it is.
                self.finished(0, QtCore.QProcess.NormalExit)
            else:
                self.next()
        except Exception as exc:
            self.cleanup(); self.cache.notice.emit('Cannot make the composite: ' + str(exc))

    @staticmethod
    def _drop(frame):
        """A frame's composite let go of, in memory and as a file."""
        (frame.get('linear') or {}).pop('composite', None)
        frame.pop('composite_signature', None)
        return frame['files'].pop('composite', None)

    # ---- by the program kept running
    def _program(self, frame):
        """The compositor program to keep running for this render, or None: an older runtime's runs once and ends, and one
        that would not stay up is not tried again. MOONRAY_MODO_LIVE_COMPOSITE=0 goes by files as before."""
        if os.environ.get('MOONRAY_MODO_LIVE_COMPOSITE') == '0' or (self.live is not None and self.live.broken):
            return None
        from .live_composite import serves
        program = compositor.program(frame['runtime'])
        return program if program is not None and serves(program) else None

    def _follow(self, frame, graph, wanted, program):
        from .live_composite import LiveComposite
        if self.live is None:
            self.live = LiveComposite(self, self._made, self._refused, self.cache.notice.emit, self._gone, lambda: any(viewer() for viewer in self.viewers))
        table = self._table(frame) if self.editing else None
        if self.live.at(frame, wanted, table is not None):
            return
        root = self.cache._on_disk(frame['folder'])
        # What the program reads of this render, made once and kept with it.
        kept = frame.setdefault('composite_pictures', {})

        def matte(category, name):
            from . import cryptomatte_pick
            if (category, name) not in kept:
                kept[category, name] = cryptomatte_pick.matte_file(frame, category, name, root)
            return kept[category, name]
        ran, files = compositor.lowered(graph, frame['files'], matte)
        kinds = {key: outputs.display_kind(frame['snapshot'], key) for key in files}
        # A film's picture is taken back through the view first: the Composite is shown through it (film_view).
        films = self.films(frame, compositor.buffers(ran))
        undo = film_view.undone(self.cache._display_of(frame['snapshot'])) if films else []
        reads, kernels, lines, result = compositor.program_plan(ran, files, kinds)
        taken = [(slot, self._taken(kept, root, files[key], compositor._channels(kinds.get(key, key)), undo if key in films else [])) for slot, _, key in reads]
        self.live.request(frame, wanted, program, taken, lambda loads, target: compositor.program_text(loads, kernels, lines, result, target, table), table is not None)

    def _table(self, frame):
        """The table a value being dragged is drawn through, for the way pictures are shown now (display_table); None where there
        is none, or none yet: it is made once, by a display processor of its own, and until then pictures are made ready as at rest."""
        from . import display_table
        from .display_stream import available
        from .moonlightipr_materials import cache_folder
        shown = self.cache._display_of(frame['snapshot'], 'composite')
        key = (json.dumps(shown, sort_keys=True, default=str), str(frame['runtime']))
        if key not in self.tables:
            self.tables[key] = None
            if available(frame['runtime']):
                target = display_table.path_for(shown, frame['runtime'], cache_folder())
                if display_table.there(target):
                    self.tables[key] = target
                elif self.maker is None:
                    self._make_table(key, target, shown, frame['runtime'])
        return self.tables[key]

    def _make_table(self, key, target, shown, runtime):
        from . import display_table
        from .display_async import Stream
        maker = self.maker = Stream(self)

        def answered(job):
            self.maker = None
            data, _, _, error = job.outcome
            if not error and not self.cache.closed:
                try:
                    self.tables[key] = display_table.keep(target, data)
                except OSError:
                    pass
            # (Not from within its own answer.)
            QtCore.QTimer.singleShot(0, maker.stop)
        pixels, width, height = display_table.lattice()
        maker.convert(pixels, width, height, 'beauty', shown, runtime, answered)

    @staticmethod
    def _taken(kept, root, path, channels, undo):
        """A buffer's file as the program reads it (live_composite.Picture), the same one for as long as the file is."""
        from .live_composite import Picture
        stat = Path(path).stat()
        name = (str(path), stat.st_mtime_ns, stat.st_size, tuple(channels), tuple(undo))
        held = kept.get(name)
        if held is None or held.failed:
            if Path(path).suffix.lower() == '.pfm' and channels == ['--ch', '0,1,2'] and not undo:
                held = Picture(path)
            else:
                target = root / ('composite-of-%s.tif' % hashlib.sha256(repr(name).encode('utf-8')).hexdigest()[:16])
                read = ['--no-autopremult', str(path), '--fixnan', 'black'] + channels
                written = ['-d', 'float', '--compression', 'none', '-o', str(target)]
                held = Picture(target, read + ['--chnames', 'R,G,B'] + undo + ['--fixnan', 'black'] + written, read + written, film_view.NOT_UNDONE) if undo else Picture(target, read + written)
            kept[name] = held
        return held

    def _made(self, frame, wanted, width, height, pixels, drawn=False):
        """A composite come from the program: it is the frame's, in memory, and shown where it is what is looked at. One that came
        drawn is only shown."""
        if self.cache.frame is not frame or self.cache.closed or self.wanting is None or frame.get('composite_signature') == self.wanting:
            return      # (the last: a graph gone back, by an undo, to the one whose composite is there)
        if drawn:
            self.drawn = True
            if self.cache.key == 'composite':
                self.cache.show_ready(width, height, pixels)
                self.on_screen = True
            for drawer in list(self.drawers):
                try: drawer(width, height, pixels)
                except Exception: pass
            return
        self.drawn = False
        self.off_screen()
        old = self._drop(frame)
        if old is not None:
            try: Path(old).unlink()
            except OSError: pass
        frame.setdefault('linear', {})['composite'] = (width, height, pixels); frame['composite_signature'] = wanted
        if self.cache.key == 'composite':
            self.cache.serial += 1; self.cache._request()
        # Said once a render: each step of a value being dragged makes one.
        if not frame.get('composite_said'):
            frame['composite_said'] = True; self.cache.notice.emit('Composite ready')
        self._followed()

    def _refused(self, words):
        """Why there is no composite; the next one there is said to be ready again."""
        if self.cache.frame is not None:
            self.cache.frame.pop('composite_said', None)
        self.cache.notice.emit(words)

    def coming(self):
        """Whether the composite asked for last is being made."""
        return self.job is not None or (self.live is not None and self.wanting is not None and self.live.at(self.cache.frame, self.wanting, True))

    def shown(self):
        """The last composite is on the screen: the next is made, by the graph as it now is (live_composite)."""
        if self.live is not None:
            self.live.resume()

    def _followed(self):
        for follower in list(self.followers):
            try: follower()
            except Exception: pass

    def _gone(self):
        """The program would not stay up: by files, as it was."""
        self.again()

    def on_disk(self):
        """The composite as a file among the render's others, for what takes files (Export AOVs, Save Image): written when it
        is asked for, not at each edit."""
        frame = self.cache.frame
        held = ((frame or {}).get('linear') or {}).get('composite')
        if held is None or 'composite' in frame['files']:
            return
        width, height, pixels = held
        target = self.cache._on_disk(frame['folder']) / ('composite-%s.pfm' % hashlib.sha256(frame['composite_signature'].encode('utf-8')).hexdigest()[:16])
        with target.open('wb') as stream:
            stream.write(('PF\n%d %d\n-1.0\n' % (width, height)).encode('ascii')); stream.write(pixels)
        frame['files']['composite'] = target

    def end(self):
        """The program ended: another scene in Modo ends every process of the last one's (render.end_all), and a render begun
        afresh has the graphics card to itself (buffer_cache.forget)."""
        if self.live is not None:
            self.live.end()
        self.drawn = False
        self.off_screen()

    def again(self):
        """Ask once more for what was last asked for: the frame has changed, or the denoiser has finished."""
        if self.requested is not None:
            self.request(self.requested)

    def next(self):
        # otherwise: what is run in place of a step that fails, and what is said then (film_view.back).
        args, self.expected, *self.otherwise = self.steps.pop(0)
        if args and args[0] == '@pfm':
            # ['@pfm', TIFF]: the TIFF the image tool just wrote, made the PFM the compositor program reads (pfm_files),
            # here; the next step taken as a process's end is.
            from .pfm_files import run_step
            try:
                run_step(args, self.expected)
                code = 0
            except (OSError, ValueError) as exc:
                self.log = (self.log + str(exc))[-2048:]
                code = 1
            QtCore.QTimer.singleShot(0, lambda: self.finished(code, QtCore.QProcess.NormalExit))
            return
        # ['@run', program, ...]: a step for another program than the image tool (the compositor program).
        if args and args[0] == '@run':
            self.process.setProgram(args[1]); args = args[2:]
        else:
            self.process.setProgram(self.tool)
        self.process.setArguments(args); self.process.start()

    def read(self):
        self.log = (self.log + self.process.readAllStandardOutput().data().decode('utf-8', errors='replace'))[-2048:]

    def finished(self, code, status):
        if self.job is None:
            return
        if self.steps is not None and (code or status != QtCore.QProcess.NormalExit or (getattr(self, 'expected', None) is not None and not Path(self.expected).is_file())):
            if self.otherwise:
                args, said = self.otherwise
                self.cache.notice.emit(said); self.log = ''
                self.steps.insert(0, (args, self.expected)); self.next(); return
            self.cleanup(); self.cache.notice.emit('The composite could not be made; the other buffers are as they were. ' + self.log[-300:]); return
        if self.steps:
            self.next(); return
        frame, wanted = self.job
        if self.cache.frame is frame and not self.cache.closed:
            try:
                target = frame['folder'] / ('composite-' + hashlib.sha256(wanted.encode('utf-8')).hexdigest()[:16] + '.exr')
                shutil.copyfile(str(self.result), str(target))
                frame['files']['composite'] = target; frame['composite_signature'] = wanted
                self.cache.serial += 1; self.cache._request()
                self.cache.notice.emit('Composite ready')
                self._followed()
            except OSError as exc:
                self.cache.notice.emit('Cannot keep the composite: ' + str(exc))
        asked = self.requested
        self.cleanup()
        if not self.cache.closed and asked is not None:
            # Another graph, or another frame, may have been asked for meanwhile.
            self.request(asked)

    def error(self, error):
        if error == QtCore.QProcess.FailedToStart:
            self.cleanup(); self.cache.notice.emit('Cannot start the compositor: ' + self.process.errorString())

    def cleanup(self):
        self.job = None; self.expected = None; self.steps = []; self.otherwise = ()
        if self.directory:
            try: self.directory.cleanup()
            except OSError: pass
            self.directory = None

    def close(self):
        self.requested = None
        self.followers = []; self.viewers = []; self.drawers = []
        if self.live is not None:
            self.live.close()
        if self.maker is not None:
            self.maker.stop(); self.maker = None
        self.job = None     # What a run cut short has to say is not listened to.
        if self.process.state() != QtCore.QProcess.NotRunning:
            self.process.kill(); self.process.waitForFinished(2000)
        self.cleanup()
