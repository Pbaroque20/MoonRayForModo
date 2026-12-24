# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Make the display filters' buffers of a kept preview frame again over its denoised beauty (denoised_filters),
without touching the renderer."""
from pathlib import Path
import shutil
import tempfile
from PySide2 import QtCore
from . import native
from . import terminal
from .denoised_filters import program, remade, size, steps


class CachedFilters(QtCore.QObject):
    """Makes the display filters' buffers of the kept frame again over its denoised beauty, once the denoiser has
    made it, and puts them in the frame in place of those the render made. A filter that cannot be made so keeps the
    render's picture, and a notice says why."""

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
        """The frame's buffers to make again, or none: no frame, one part way, MoonRay LS's, one with no denoised beauty
        yet, or one whose filters are made already."""
        if frame is None or frame.get('partial') or self.cache.closed:
            return []
        snapshot = frame.get('snapshot') or {}
        if snapshot.get('_ipr') or 'denoised_beauty' not in frame['files'] or program(frame['runtime']) is None:
            return []
        # Made already over this denoised picture (another denoiser's is another file).
        if frame.get('denoised_filters') == str(frame['files']['denoised_beauty']):
            return []
        try:
            keys = remade(snapshot, others=bool(frame.get('filter_inputs')))
        except (KeyError, ValueError):
            return []
        return [key for key in keys if key in frame['files']]

    def again(self):
        """The frame has changed, or its denoised beauty has been made: its filters are made again where they are to be."""
        if self.job is not None or self.cache.closed:
            return
        frame = self.cache.frame
        keys = self.wanted(frame)
        if not keys:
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
            self.job = (frame, str(frame['files']['denoised_beauty']))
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
        frame, made = self.job
        if code or status != QtCore.QProcess.NormalExit or not all(Path(path).is_file() for path in self.targets.values()):
            # Kept as the render made them, and not tried again for this denoised picture.
            frame['denoised_filters'] = made
            self.cleanup()
            self.cache.notice.emit('Display filters shown as rendered, not over the denoised beauty: ' + (self.log.strip()[-300:] or 'the program failed'))
            return
        if self.cache.frame is frame and not self.cache.closed:
            try:
                import hashlib
                mark = hashlib.sha1(made.encode('utf-8')).hexdigest()[:8]
                for key, path in self.targets.items():
                    kept = frame['folder'] / ('denoised-%s-%s.exr' % (mark, key))
                    shutil.copyfile(str(path), str(kept))
                    frame.setdefault('rendered_filters', {}).setdefault(key, frame['files'][key])
                    frame['files'][key] = kept
                    frame.get('linear', {}).pop(key, None)
                frame['denoised_filters'] = made
                self.cache.serial += 1; self.cache._request()
                # A graph that takes one of them is of the new picture.
                self.cache.compositor.again()
            except OSError as exc:
                self.cache.notice.emit('Cannot keep the display filters made over the denoised beauty: ' + str(exc))
        self.cleanup()
        if not self.cache.closed:
            self.again()

    def error(self, error):
        if error == QtCore.QProcess.FailedToStart and self.job is not None:
            self.job[0]['denoised_filters'] = self.job[1]
            self.cleanup(); self.cache.notice.emit('Cannot start the display filters: ' + self.process.errorString())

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
