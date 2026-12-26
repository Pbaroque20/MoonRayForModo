# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Make the display filters' pictures of a kept preview frame over its denoised beauty (denoised_filters), each a buffer
of its own beside the render's (entities.denoised_key), without touching the renderer."""
from pathlib import Path
import shutil
import tempfile
from PySide2 import QtCore
from . import entities, native
from . import terminal
from .denoised_filters import PROGRAM, program, remade, size, steps


class CachedFilters(QtCore.QObject):
    """Makes the display filters' pictures of the kept frame over its denoised beauty, once the denoiser has made it, and
    puts them in the frame beside those the render made. Where one cannot be made, a notice says why."""

    def __init__(self, cache):
        super().__init__(cache)
        self.cache = cache; self.job = None; self.directory = None; self.log = ''; self.targets = {}
        self.process = QtCore.QProcess(self)
        terminal.watch(self.process, 'Display filters')
        self.process.setProcessChannelMode(QtCore.QProcess.MergedChannels)
        self.process.readyReadStandardOutput.connect(self.read)
        self.process.finished.connect(self.finished)
        self.process.errorOccurred.connect(self.error)

    def wanted(self, frame):
        """The frame's display filters to make over its denoised beauty, or none: no frame, one part way, MoonRay LS's, one
        with no denoised beauty yet, or one whose filters are made already. Those the render made a picture of, and the
        one looked at: MoonRay's realtime has the picture of the buffer looked at alone (outputs.preview)."""
        if frame is None or frame.get('partial') or self.cache.closed:
            return []
        snapshot = frame.get('snapshot') or {}
        if snapshot.get('_ipr') or 'denoised_beauty' not in frame['files'] or program(frame['runtime']) is None:
            return []
        # Those made already over this denoised picture, or that could not be (another denoiser's is another file).
        done = frame.get('filters_done', []) if frame.get('denoised_filters') == str(frame['files']['denoised_beauty']) else []
        try:
            keys = remade(snapshot, others=bool(frame.get('filter_inputs')))
        except (KeyError, ValueError):
            return []
        return [key for key in keys if key not in done and (key in frame['files'] or entities.denoised_key(key) == self.cache.key)]

    def cannot(self, frame):
        """Why the filter looked at over the denoised beauty is not to be made of this frame, where that is not said yet."""
        key = self.cache.key
        if not entities.over_denoised(key) or frame is None or frame.get('partial') or self.cache.closed:
            return None
        files, snapshot = frame['files'], frame.get('snapshot') or {}
        if 'denoised_beauty' not in files or key in files or snapshot.get('_ipr'):
            return None
        plain = entities.filter_buffer(key)
        if frame.get('denoised_filters') == str(files['denoised_beauty']) and plain in frame.get('filters_done', []):
            return None
        if program(frame['runtime']) is None:
            return 'this runtime has no %s. Install the runtime of this kit.' % PROGRAM
        try:
            if plain in remade(snapshot, others=True):
                return 'this render kept none of the other outputs the filter reads.'
        except (KeyError, ValueError):
            pass
        return 'this render was made without the filter. Render again.'

    def again(self):
        """The frame has changed, its denoised beauty has been made, or another filter is looked at: what is to be made is."""
        if self.job is not None or self.cache.closed:
            return
        frame = self.cache.frame
        keys = self.wanted(frame)
        if not keys:
            why = self.cannot(frame)
            if why:
                self.done(frame, str(frame['files']['denoised_beauty']), [entities.filter_buffer(self.cache.key)])
                self.cache.notice.emit('Shown as rendered, not over the denoised beauty: ' + why)
            return
        beauty = Path(str(frame['files']['denoised_beauty']))
        measured = size(beauty)
        if measured is None:
            return
        try:
            self.directory = tempfile.TemporaryDirectory(prefix='MoonRayFilters-')
            inputs = frame.get('filter_inputs')
            made = steps(frame['runtime'], frame['snapshot'], measured[0], measured[1], beauty,
                         Path(inputs) if inputs and Path(inputs).is_file() else None, self.directory.name, keys)
            if made is None:
                self.cleanup(); return
            jobs, self.targets = made
            tool, args, self.expected = jobs[0]
            self.job = (frame, str(frame['files']['denoised_beauty']), keys)
            env = QtCore.QProcessEnvironment()
            for key, value in native.environment(frame['runtime']).items():
                env.insert(key, value)
            self.process.setProcessEnvironment(env)
            self.log = ''
            self.process.setProgram(str(tool)); self.process.setArguments(args); self.process.start()
        except Exception as exc:
            self.cleanup(); self.cache.notice.emit('Display filters not made over the denoised beauty: %s' % exc)

    def read(self):
        self.log = (self.log + self.process.readAllStandardOutput().data().decode('utf-8', errors='replace'))[-2048:]

    def finished(self, code, status):
        if self.job is None:
            return
        frame, made, keys = self.job
        if code or status != QtCore.QProcess.NormalExit or not all(Path(path).is_file() for path in self.targets.values()):
            self.failed('Display filters not made over the denoised beauty: ' + (self.log.strip()[-300:] or 'the program failed'))
            return
        if self.cache.frame is frame and not self.cache.closed:
            self.done(frame, made, keys)
            try:
                import hashlib
                mark = hashlib.sha1(made.encode('utf-8')).hexdigest()[:8]
                for key, path in self.targets.items():
                    over = entities.denoised_key(key)
                    kept = frame['folder'] / ('%s-%s.exr' % (over, mark))
                    shutil.copyfile(str(path), str(kept))
                    frame['files'][over] = kept
                    frame.get('linear', {}).pop(over, None)
                self.cache.serial += 1; self.cache._request()
                if entities.over_denoised(self.cache.key) and entities.filter_buffer(self.cache.key) in keys:
                    names = {entities.filter_key(entity): entity['name'] for entity in entities.display_filters(frame['snapshot'])}
                    self.cache.ready(names[entities.filter_buffer(self.cache.key)] + entities.DENOISED_NAME + ' ready')
                # A graph that takes one of them can be made now.
                self.cache.compositor.again()
            except OSError as exc:
                self.cache.notice.emit('Cannot keep the display filters made over the denoised beauty: ' + str(exc))
        self.cleanup()
        if not self.cache.closed:
            self.again()

    @staticmethod
    def done(frame, made, keys):
        """These filters are not to be made over this denoised picture (made, its file) again."""
        if frame.get('denoised_filters') != made:
            frame['denoised_filters'], frame['filters_done'] = made, []
        frame['filters_done'] = frame['filters_done'] + list(keys)

    def failed(self, words):
        """They could not be made: said, and not tried again for this denoised picture. The render's own are shown in their
        place (BufferCache._start), not those over another denoiser's picture."""
        frame, made, keys = self.job
        self.done(frame, made, keys)
        for key in keys:
            frame['files'].pop(entities.denoised_key(key), None)
        self.cleanup()
        self.cache.notice.emit(words)
        if not self.cache.closed:
            self.cache.serial += 1; self.cache._request()
            self.again()

    def error(self, error):
        if error == QtCore.QProcess.FailedToStart and self.job is not None:
            self.failed('Cannot start the display filters: ' + self.process.errorString())

    def cleanup(self):
        self.job = None; self.targets = {}
        if self.directory:
            try: self.directory.cleanup()
            except OSError: pass
            self.directory = None

    def close(self):
        self.job = None
        if self.process.state() != QtCore.QProcess.NotRunning:
            self.process.kill(); self.process.waitForFinished(2000)
        self.cleanup()
