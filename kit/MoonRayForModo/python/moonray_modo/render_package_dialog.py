# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The Package for Render window (MoonRay > Package for Render...): where to, which frames, which format, whether the
MoonRay runtime goes too and how render.bat renders; Check writes the scenes and shows the flight check
(render_package.check, report); Package packs them (render_package.pack)."""
from pathlib import Path
from PySide2 import QtCore, QtGui, QtWidgets

from . import render_package

MODES = (('auto', 'Auto (XPU where there is a graphics card, else Vector)'), ('xpu', 'XPU'), ('vectorized', 'Vector'),
         ('scalar', 'Scalar'))


class RenderPackageDialog(QtWidgets.QDialog):
    def __init__(self, panel, runtime, frames=(1, 1), version='', parent=None):
        super().__init__(parent or panel)
        self.panel, self.runtime, self.version = panel, Path(runtime), version
        self.staged = self.checked = None
        self.settings = QtCore.QSettings('MoonRayForModo', 'RenderPackage')
        self.setWindowTitle('Package for Render')
        self.resize(760, 640)
        layout = QtWidgets.QVBoxLayout(self)
        about = QtWidgets.QLabel('The scene as MoonRay renders it, in one folder to hand to someone to render: every file it '
                                 'reads copied beside it, named by paths relative to the folder, and a render.bat that renders it '
                                 'there. Check shows what goes in, and what is missing, before anything is packed.')
        about.setWordWrap(True)
        layout.addWidget(about)
        form = QtWidgets.QFormLayout()
        row = QtWidgets.QHBoxLayout()
        self.folder = QtWidgets.QLineEdit(str(self.settings.value('folder', '')))
        self.folder.setToolTip('A new or empty folder: the package is written there.')
        browse = QtWidgets.QPushButton('Browse...')
        browse.setAutoDefault(False)
        browse.clicked.connect(self.browse)
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        form.addRow('Package folder', row)
        frames_row = QtWidgets.QHBoxLayout()
        self.current = QtWidgets.QRadioButton('Current frame')
        self.range = QtWidgets.QRadioButton('Frames')
        self.first, self.last, self.step = QtWidgets.QSpinBox(), QtWidgets.QSpinBox(), QtWidgets.QSpinBox()
        for box in (self.first, self.last):
            box.setRange(-100000, 100000)
        self.step.setRange(1, 10000)
        self.first.setValue(int(frames[0]))
        self.last.setValue(int(frames[1]))
        self.step.setValue(1)
        (self.range if str(self.settings.value('range', 'false')).lower() == 'true' else self.current).setChecked(True)
        frames_row.addWidget(self.current)
        frames_row.addWidget(self.range)
        for label, box in (('first', self.first), ('to', self.last), ('step', self.step)):
            frames_row.addWidget(QtWidgets.QLabel(label))
            frames_row.addWidget(box)
        frames_row.addStretch(1)
        form.addRow('Frames', frames_row)
        self.format = QtWidgets.QComboBox()
        from .scene_export import FORMATS
        for key, label in FORMATS:
            self.format.addItem(label, key)
        self.format.setCurrentIndex(max(0, self.format.findData(str(self.settings.value('format', 'rdla')))))
        form.addRow('Format', self.format)
        self.include_runtime = QtWidgets.QCheckBox('Pack the MoonRay runtime too (%s), so render.bat needs nothing else'
                                                   % render_package.megabytes(render_package.folder_size(self.runtime, render_package.RUNTIME_LEFT_OUT)))
        self.include_runtime.setToolTip('The MoonRay for Modo runtime this kit renders with, without the MoonLightIPR preview. '
                                        'Without it, render.bat is given a MoonRay for Modo runtime of the same kit version: a stock '
                                        'MoonRay lacks the kit\'s own classes and its Source Overrides.')
        self.include_runtime.setChecked(str(self.settings.value('runtime', 'true')).lower() == 'true')
        form.addRow('', self.include_runtime)
        self.mode = QtWidgets.QComboBox()
        for key, label in MODES:
            self.mode.addItem(label, key)
        self.mode.setCurrentIndex(max(0, self.mode.findData(str(self.settings.value('mode', 'auto')))))
        self.mode.setToolTip('How render.bat has MoonRay render: it can be changed in render.bat (set "MODE=...").')
        form.addRow('render.bat renders with', self.mode)
        layout.addLayout(form)
        self.view = QtWidgets.QPlainTextEdit()
        self.view.setReadOnly(True)
        self.view.setPlaceholderText('Check writes the scenes and lists every file they read: found, and missing.')
        font = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.FixedFont)
        self.view.setFont(font)
        layout.addWidget(self.view, 1)
        buttons = QtWidgets.QHBoxLayout()
        self.status = QtWidgets.QLabel()
        self.check_button = QtWidgets.QPushButton('Check')
        self.check_button.clicked.connect(self.run_check)
        self.pack_button = QtWidgets.QPushButton('Package')
        self.pack_button.setEnabled(False)
        self.pack_button.clicked.connect(self.run_pack)
        close = QtWidgets.QPushButton('Close')
        close.clicked.connect(self.reject)
        buttons.addWidget(self.status, 1)
        buttons.addWidget(self.check_button)
        buttons.addWidget(self.pack_button)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        # What the check was made for: another choice needs another check.
        for widget in (self.current, self.range, self.first, self.last, self.step, self.format):
            signal = widget.toggled if isinstance(widget, QtWidgets.QRadioButton) else (
                widget.valueChanged if isinstance(widget, QtWidgets.QSpinBox) else widget.currentIndexChanged)
            signal.connect(self.stale)

    def browse(self):
        folder = QtWidgets.QFileDialog.getExistingDirectory(self, 'Package folder', self.folder.text())
        if folder:
            self.folder.setText(folder)

    def frames(self):
        if self.current.isChecked():
            return None
        first, last, step = self.first.value(), self.last.value(), self.step.value()
        if last < first:
            raise ValueError('The last frame comes before the first')
        chosen = list(range(first, last + 1, step))
        if len(chosen) > 10000:
            raise ValueError('Package at most 10000 frames at once')
        return chosen

    def stale(self, *args):
        """A choice changed since the check: its scenes are let go, and Package waits for another check."""
        self.discard()
        self.pack_button.setEnabled(False)
        if self.view.toPlainText():
            self.status.setText('Changed since the check: Check again.')

    def discard(self):
        if self.staged is not None:
            self.staged.discard()
        self.staged = self.checked = None

    def run_check(self):
        self.discard()
        try:
            frames = self.frames()
        except ValueError as exc:
            self.status.setText(str(exc))
            return
        count = 1 if frames is None else len(frames)
        dialog = QtWidgets.QProgressDialog('Writing the scenes...', 'Cancel', 0, count, self)
        dialog.setWindowTitle('Package for Render')
        dialog.setWindowModality(QtCore.Qt.WindowModal)
        dialog.setMinimumDuration(0)

        def progress(done, total):
            dialog.setValue(done)
            QtWidgets.QApplication.processEvents()
            return not dialog.wasCanceled()
        try:
            self.staged = self.panel._render_package_stage(frames, self.format.currentData(), progress)
            dialog.setValue(count)
            self.checked = render_package.check(self.staged)
        except Exception as exc:
            dialog.close()
            self.discard()
            self.status.setText('Not checked: %s' % exc)
            return
        dialog.close()
        self.view.setPlainText(render_package.report(self.staged, self.checked, self.runtime, self.include_runtime.isChecked(),
                                                     self.notes()))
        missing = len(self.checked['missing'])
        self.status.setText('Checked: %d file%s found%s.' % (sum(len(e['files']) for e in self.checked['found']),
                            '' if sum(len(e['files']) for e in self.checked['found']) == 1 else 's',
                            ', %d missing' % missing if missing else ', none missing'))
        self.pack_button.setEnabled(True)

    def notes(self):
        notes = ['', 'render.bat renders with MoonRay (%s), the MoonRay Source Overrides set as Modo sets them now.'
                 % self.mode.currentText().split(' (')[0]]
        try:
            from .denoising import settings
            if settings(self.panel._settings_values().get('denoising', {})).get('final'):
                notes.append('The Denoiser runs in Modo after a render: the packed scenes render without it.')
        except Exception:
            pass
        return notes

    def run_pack(self):
        if self.staged is None or self.checked is None:
            self.status.setText('Check first.')
            return
        folder = self.folder.text().strip()
        if not folder or not Path(folder).is_absolute():
            self.status.setText('Choose an absolute package folder.')
            return
        if self.checked['missing']:
            answer = QtWidgets.QMessageBox.question(
                self, 'Package for Render', '%d file%s the scene names %s not on this machine; the package renders without '
                'them. Package anyway?' % (len(self.checked['missing']), '' if len(self.checked['missing']) == 1 else 's',
                                           'is' if len(self.checked['missing']) == 1 else 'are'))
            if answer != QtWidgets.QMessageBox.Yes:
                return
        self.settings.setValue('folder', str(Path(folder).parent))
        self.settings.setValue('format', self.format.currentData())
        self.settings.setValue('runtime', 'true' if self.include_runtime.isChecked() else 'false')
        self.settings.setValue('mode', self.mode.currentData())
        self.settings.setValue('range', 'true' if self.range.isChecked() else 'false')
        dialog = QtWidgets.QProgressDialog('Packing...', None, 0, 100, self)
        dialog.setWindowTitle('Package for Render')
        dialog.setWindowModality(QtCore.Qt.WindowModal)
        dialog.setMinimumDuration(0)

        def progress(done, total, what):
            dialog.setMaximum(max(1, total))
            dialog.setValue(done)
            dialog.setLabelText(what if len(what) < 90 else what[:40] + '...' + what[-45:])
            QtWidgets.QApplication.processEvents()
        try:
            written = render_package.pack(self.staged, self.checked, folder, self.runtime, self.include_runtime.isChecked(),
                                          self.mode.currentData(), render_package.switches_now(self.runtime), self.version, progress)
        except Exception as exc:
            dialog.close()
            self.status.setText('Not packed: %s' % exc)
            return
        dialog.close()
        self.discard()
        self.pack_button.setEnabled(False)
        self.status.setText('Packed: %s' % written)
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(str(written)))

    def done(self, result):
        self.discard()
        super().done(result)
