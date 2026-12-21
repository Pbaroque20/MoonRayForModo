# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Render Animation's progress window (the user, 2026-12-20: "we need to add a dialogue while rendering animations,
where the user could cancel mid-way"). While a Render Animation runs (animation.Sequence: MoonRay or XPU2;
playblast.MoonLightIPRAnimation: MoonLightIPR), a window beside Modo, not in its way, says the frame being rendered and
how many are done, the current frame's own progress, the time taken and about how long is left (by the frames done so
far in this run), and where the frames go. Cancel stops it now, once asked again (the frames finished are kept, and
Render missing frames takes it up from there); Stop After This Frame lets the frame being rendered finish first. It closes
when the animation is done or canceled, and stays with the reason where it failed.

The texts and the estimate are worked out here without Qt (Watch); the window itself is made only in Modo."""
import time

_WINDOWS = {}


def clock(seconds):
    """A time span as 0:42, 12:05 or 1:02:05."""
    seconds = max(0, int(round(seconds)))
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return '%d:%02d:%02d' % (hours, minutes, seconds) if hours else '%d:%02d' % (minutes, seconds)


class Watch:
    """What the window says of a sequence: total frames, those done before this run began (kept from the folder) and
    the times each frame of this run was done. now() is time.monotonic, given in tests."""

    def __init__(self, total, done_before=0, now=time.monotonic):
        self.total, self.done_before, self.now = int(total), int(done_before), now
        self.started = now()
        self.stamps = []
        self.fraction = 0.0  # the frame being rendered's own progress, 0 to 1 (the render's progress bar)
        self.label = ''      # and what the render says of it
        self.stop_after = False

    def frame_done(self):
        self.stamps.append(self.now())
        self.fraction = 0.0
        self.label = ''

    @property
    def done(self):
        return min(self.total, self.done_before + len(self.stamps))

    def per_frame(self):
        """Seconds a frame by the frames done in this run, or None before the first."""
        if not self.stamps:
            return None
        return (self.stamps[-1] - self.started) / len(self.stamps)

    def left(self):
        """About how long the frames still to render take (the one being rendered counted by its progress)."""
        each = self.per_frame()
        if each is None:
            return None
        return max(0.0, (self.total - self.done - min(self.fraction, 1.0)) * each)

    def heading(self, frame):
        if self.done >= self.total:
            return 'All %d frames rendered' % self.total
        return 'Rendering frame %d  \u00b7  %d of %d' % (frame, self.done + 1, self.total)

    def times(self):
        said = 'Elapsed %s' % clock(self.now() - self.started)
        each, left = self.per_frame(), self.left()
        if each is None:
            return said + '  \u00b7  time left known after the first frame'
        return said + '  \u00b7  about %s left (%s a frame)' % (clock(left), clock(each))

    def took(self):
        """How long the run took, once it is over, and a frame on average where any was rendered in it."""
        said = 'Took %s' % clock(self.now() - self.started)
        each = self.per_frame()
        return said if each is None else said + '  \u00b7  %s a frame' % clock(each)

    def bar(self):
        """The bar's value of 1000: frames done and the one being rendered by its progress."""
        if self.total <= 0:
            return 1000
        return int(round(1000 * min(1.0, (self.done + min(self.fraction, 1.0)) / self.total)))


def watched(sequence):
    """The sequence's Watch, made as it starts."""
    held = getattr(sequence, '_progress_watch', None)
    if held is None:
        held = Watch(sequence.total, len(getattr(sequence, 'completed', []) or []))
        sequence._progress_watch = held
    return held


def stop_after_frame(sequence):
    """Whether the sequence is to stop once the frame being rendered is done (Stop After This Frame)."""
    held = getattr(sequence, '_progress_watch', None)
    return bool(held and held.stop_after)


def show(sequence):
    """The window opened for a sequence that has begun (quietly nothing outside Modo)."""
    watched(sequence)
    try:
        window = _window_class()(sequence)
    except Exception:
        return None
    _WINDOWS[id(sequence)] = window
    window.show()
    window.refresh()
    return window


def frame_done(sequence):
    watched(sequence).frame_done()
    window = _WINDOWS.get(id(sequence))
    if window is not None:
        # Once the sequence has moved on to its next frame (it does just after this): the heading names that one.
        window.refresh_soon()


def progress(sequence, value, label):
    """The frame being rendered's progress (the render's progress bar: value 0 to 100, or below 0 where unknown)."""
    held = getattr(sequence, '_progress_watch', None)
    if held is None:
        return
    held.fraction = max(0.0, min(1.0, float(value) / 100.0)) if value is not None and value >= 0 else held.fraction
    held.label = str(label or '')
    window = _WINDOWS.get(id(sequence))
    if window is not None:
        window.refresh()


def ended(sequence, status, message=None):
    """The sequence has stopped, and its window stays, saying how: every frame rendered, its Cancel become OK;
    canceled (or stopped after a frame), Close, with the frames kept; failed, Close, with the reason. The user,
    2026-12-21: "when animation completes there's no way for the dialogue to close. it stays open even if you press
    cancel. so there should be a button which changes Cancel to OK", then "after cancelling, the button should change to
    close. when the animation ends, it changes to OK"."""
    window = _WINDOWS.pop(id(sequence), None)
    if window is None:
        return
    held = getattr(sequence, '_progress_watch', None)
    every = held is not None and held.done >= held.total
    if status == 'failed' and message:
        window.failed(message)
    elif status == 'complete' or every:
        window.complete()
    else:
        window.canceled()


def canceled_text(watch, folder):
    """What the window says once the animation is canceled: (heading, the line under the bar)."""
    kept = '1 frame kept' if watch.done == 1 else '%d frames kept' % watch.done
    return ('Animation canceled  \u00b7  %s of %d' % (kept, watch.total),
            'In %s. Render missing frames takes it up from there.' % folder)


def complete_text(watch, folder):
    """What the window says once every frame is rendered: (heading, the line under the bar)."""
    frames = '1 frame' if watch.total == 1 else '%d frames' % watch.total
    return 'Animation complete  \u00b7  ' + frames, 'Every frame is in ' + str(folder)


def question_text(done):
    """What Cancel asks before it stops the animation."""
    kept = 'The frame finished is kept' if done == 1 else 'The %d frames finished are kept' % done
    if done == 0:
        kept = 'No frame is finished yet'
        return 'The frame being rendered is not saved. %s.' % kept
    return 'The frame being rendered is not saved. %s in the folder, and Render missing frames takes it up from there.' % kept


def stopped_text(sequence, asked):
    """The preview's status line once the sequence was stopped by the window: Cancel (asked 'cancel') or Stop After This
    Frame ('after')."""
    held = watched(sequence)
    kept = held.done
    where = str(getattr(sequence, 'directory', ''))
    if asked == 'after':
        return 'Animation stopped after this frame, as asked: %d of %d frames in %s.' % (kept, held.total, where)
    return 'Animation canceled: %d of %d frames kept in %s; Render missing frames takes it up from there.' % (kept, held.total, where)


_CLASS = []


def _window_class():
    if _CLASS:
        return _CLASS[0]
    from PySide2 import QtCore, QtGui, QtWidgets

    class Window(QtWidgets.QDialog):
        def __init__(self, sequence):
            panel = sequence.panel
            super().__init__(panel.window() if hasattr(panel, 'window') else None)
            # Whether the animation is over (complete, canceled or failed). Not 'done': that is QDialog's own done(),
            # which close and reject call to hide the dialog. Named so, a True put in its place, the window never closed,
            # by Cancel nor OK nor its frame (the user, 2026-12-21: "OK does not close the window").
            self.sequence, self.over = sequence, False
            self.setWindowTitle('Render Animation')
            self.setModal(False)
            self.setMinimumWidth(460)
            layout = QtWidgets.QVBoxLayout(self)
            self.heading = QtWidgets.QLabel()
            font = self.heading.font()
            font.setBold(True)
            font.setPointSizeF(font.pointSizeF() * 1.15)
            self.heading.setFont(font)
            layout.addWidget(self.heading)
            self.bar = QtWidgets.QProgressBar()
            self.bar.setRange(0, 1000)
            self.bar.setTextVisible(False)
            layout.addWidget(self.bar)
            self.now = QtWidgets.QLabel()
            self.now.setStyleSheet('color: palette(mid);')
            layout.addWidget(self.now)
            self.times = QtWidgets.QLabel()
            layout.addWidget(self.times)
            where = QtWidgets.QHBoxLayout()
            self.folder = QtWidgets.QLabel()
            self.folder.setTextInteractionFlags(QtCore.Qt.TextSelectableByMouse)
            where.addWidget(self.folder, 1)
            opened = QtWidgets.QPushButton('Open Folder')
            opened.setToolTip('Show the folder the frames are written to')
            opened.clicked.connect(self.open_folder)
            where.addWidget(opened)
            layout.addLayout(where)
            buttons = QtWidgets.QHBoxLayout()
            buttons.addStretch(1)
            self.after = QtWidgets.QPushButton('Stop After This Frame')
            self.after.setCheckable(True)
            self.after.setToolTip('Let the frame being rendered finish, then stop. Press again to go on rendering every frame.')
            self.after.toggled.connect(self.stop_after)
            buttons.addWidget(self.after)
            self.cancel = QtWidgets.QPushButton('Cancel')
            self.cancel.setToolTip('Stop the animation now. The frames finished are kept; Render missing frames takes it up from there.')
            self.cancel.clicked.connect(self.ask_cancel)
            buttons.addWidget(self.cancel)
            layout.addLayout(buttons)
            # The elapsed time moves on between frames too.
            self.tick = QtCore.QTimer(self)
            self.tick.setInterval(1000)
            self.tick.timeout.connect(self.refresh)
            self.tick.start()

        def refresh(self):
            if self.over:
                return
            held = watched(self.sequence)
            self.heading.setText(held.heading(getattr(self.sequence, 'frame', 0)))
            self.bar.setValue(held.bar())
            self.now.setText(held.label[:160] if held.label else ' ')
            self.times.setText(held.times())
            folder = str(getattr(self.sequence, 'directory', ''))
            self.folder.setText(self.folder.fontMetrics().elidedText(folder, QtCore.Qt.ElideMiddle, 320))
            self.folder.setToolTip(folder)

        def refresh_soon(self):
            QtCore.QTimer.singleShot(0, self.refresh)

        def open_folder(self):
            QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(getattr(self.sequence, 'directory', ''))))

        def stop_after(self, on):
            watched(self.sequence).stop_after = bool(on)
            self.after.setText('Stopping After This Frame' if on else 'Stop After This Frame')

        def ask_cancel(self):
            if self.over or not getattr(self.sequence, 'running', False):
                self.close()
                return
            held = watched(self.sequence)
            asked = QtWidgets.QMessageBox(self)
            asked.setWindowTitle('Cancel Render Animation')
            asked.setIcon(QtWidgets.QMessageBox.Question)
            asked.setText('Stop the animation now?')
            asked.setInformativeText(question_text(held.done))
            stop = asked.addButton('Cancel Animation', QtWidgets.QMessageBox.DestructiveRole)
            asked.addButton('Keep Rendering', QtWidgets.QMessageBox.RejectRole)
            asked.exec_()
            if asked.clickedButton() is stop:
                cancel(self.sequence)

        def complete(self):
            """Every frame rendered: said so, the bar full, the time it took; OK closes the window."""
            self.over = True
            self.tick.stop()
            held = watched(self.sequence)
            heading, line = complete_text(held, getattr(self.sequence, 'directory', ''))
            self.heading.setText(heading)
            self.bar.setValue(1000)
            self.now.setText(line)
            self.now.setStyleSheet('')
            self.times.setText(held.took())
            self.after.setEnabled(False)
            self.cancel.setText('OK')
            self.cancel.setToolTip('Close this window')
            self.cancel.setDefault(True)

        def canceled(self):
            """Canceled, or stopped after a frame: the frames kept said; Close closes the window."""
            self.over = True
            self.tick.stop()
            held = watched(self.sequence)
            heading, line = canceled_text(held, getattr(self.sequence, 'directory', ''))
            self.heading.setText(heading)
            self.bar.setValue(int(round(1000 * min(1.0, held.done / max(1, held.total)))))
            self.now.setText(line)
            self.now.setStyleSheet('')
            self.times.setText(held.took())
            self.after.setEnabled(False)
            self.cancel.setText('Close')
            self.cancel.setToolTip('Close this window')

        def failed(self, message):
            self.over = True
            self.tick.stop()
            self.heading.setText('Animation stopped')
            self.now.setText(str(message)[:300])
            self.now.setWordWrap(True)
            self.now.setStyleSheet('')
            self.after.setEnabled(False)
            self.cancel.setText('Close')

        def closeEvent(self, event):
            if not self.over and getattr(self.sequence, 'running', False):
                # Closed by its frame: the same as Cancel, asked first; the window stays if the render goes on.
                event.ignore()
                self.ask_cancel()
                return
            self.tick.stop()
            super().closeEvent(event)

    _CLASS.append(Window)
    return Window


def cancel(sequence):
    """Cancel pressed and confirmed: the sequence stopped now, the preview told so."""
    text = stopped_text(sequence, 'cancel')
    sequence.stop('canceled')
    try:
        sequence.panel.status.setText(text)
    except Exception:
        pass
