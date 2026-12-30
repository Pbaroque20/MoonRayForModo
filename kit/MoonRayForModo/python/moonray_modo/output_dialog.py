# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Output controls for frame sequence rendering."""
from pathlib import Path
from PySide2 import QtWidgets
from . import editor_style
from .sequence_plan import DIGITS, frame_name


# Before a type in the Frames As list: saved in that type alone.
ONLY='only:'


STRAIGHT='Straight: Photoshop, Octane'
PREMULTIPLIED='Premultiplied: After Effects, Nuke'


def alpha_choice(held=None):
    """The OpenEXR alpha drop-down of the windows that save renders (Render Animation, Export AOVs): Straight, the colour
    as rendered with the sky in it where alpha is 0 (as Octane saves it, transparent with clean edges in Photoshop), or
    Premultiplied, the visible environment taken out of the colour (as After Effects and Nuke read OpenEXR). held: what
    was last chosen; None, nothing yet: Straight."""
    box=editor_style.roomy(QtWidgets.QComboBox())
    box.addItem(STRAIGHT,False);box.addItem(PREMULTIPLIED,True)
    box.setCurrentIndex(1 if held else 0)
    box.setToolTip('How the beauty and denoised beauty keep their alpha in the OpenEXR. Straight: the colour as rendered, the '
                   'environment still in it where alpha is 0, as Octane saves it; Photoshop shows the background transparent with clean '
                   'edges. Premultiplied: the visible environment taken out of the colour, as After Effects and Nuke read OpenEXR; '
                   'Photoshop shows it with a black background and dark edges.')
    return box


class AnimationDialog(QtWidgets.QDialog):
    def __init__(self, settings, parent=None, values=None, camera_status=None, cameras=None):
        super().__init__(parent)
        # What it opens with: sequence_plan.window_values, the scene's settings and what it last rendered with.
        values=values or {}
        editor_style.window(self,'Render animation',(600,300))
        body,foot=editor_style.laid(self)
        body.addWidget(editor_style.words('Picture','section'))
        form=picture=editor_style.form(body)
        # Which engine renders the frames: MoonRay (XPU), MoonRay itself in Render Settings' execution mode; MoonRay (XPU2),
        # XPU2 whatever renders the preview (render.xpu2_output); or MoonLightIPR, to Render Samples a pixel (Render
        # Settings, MoonLightIPR). 'moonray', kept before there were two, is the one the preferences render the preview with.
        from . import native
        self.engine=editor_style.roomy(QtWidgets.QComboBox())
        self.engine.addItem('MoonRay (XPU)','xpu');self.engine.addItem('MoonRay (XPU2)','xpu2');self.engine.addItem('MoonLightIPR','moonlightipr')
        held=values.get('engine') or 'moonray'
        if held=='moonray':held='xpu2' if native.xpu2() else 'xpu'
        if not native.xpu2_available():
            # No XPU2 in the kit: its entry is there, greyed.
            self.engine.model().item(1).setEnabled(False)
            if held=='xpu2':held='xpu'
        self.engine.setCurrentIndex(max(0,self.engine.findData(held)))
        self.engine.setToolTip("MoonRay (XPU) renders each frame with MoonRay itself, in Render Settings' Execution Mode (Auto: the graphics card "
                               'first, then the processor), with every output, checkpoints among them. '
                               "MoonRay (XPU2) renders each frame with XPU2, the graphics card and the processor together as Preferences > MoonRay > XPU2 "
                               "says, whatever renders the preview; what XPU2 does not write (checkpoints, a scene's deep image with volumes) goes to MoonRay. "
                               "MoonLightIPR renders each frame on the graphics card to its Render Samples a pixel (Render Settings, MoonLightIPR), "
                               'written as an EXR of its own picture, the beauty, with its denoised beauty beside it (frame.denoised.0001.exr) where the Denoiser is on, as MoonRay writes it; no other outputs.')
        self.engine.currentIndexChanged.connect(self.update_summary)
        form.addRow('Engine',self.engine)
        self.first=QtWidgets.QSpinBox();self.first.setRange(-100000,100000);self.first.setValue(int(values.get('first',1)))
        self.last=QtWidgets.QSpinBox();self.last.setRange(-100000,100000);self.last.setValue(int(values.get('last',1)))
        self.step=QtWidgets.QSpinBox();self.step.setRange(1,100000);self.step.setValue(int(values.get('step',1)))
        self.fps=QtWidgets.QDoubleSpinBox();self.fps.setRange(.001,1000);self.fps.setDecimals(3);self.fps.setValue(float(values.get('fps',24)))
        # Each frame is an EXR, MoonRay's own file; it may be saved in another picture type beside it as well.
        from .image_formats import FORMATS
        self.type=editor_style.roomy(QtWidgets.QComboBox());self.type.addItem('OpenEXR only',None)
        for key,label,extension,numbers,shown in FORMATS:
            if extension!='exr':self.type.addItem(label+' only',ONLY+key)
        for key,label,extension,numbers,shown in FORMATS:
            if extension!='exr':self.type.addItem('OpenEXR, and '+label,key)
        self.type.setCurrentIndex(max(0,self.type.findData(settings.value('output/animation_type',None))))
        self.type.setToolTip('OpenEXR keeps every output. Another type holds the picture as the preview shows it, denoised where the render is, with its alpha where Alpha is on in Render Settings (JPEG has none). A type on its own leaves no EXR: the other outputs are not kept.')
        self.type.currentIndexChanged.connect(self.update_summary)
        self.settings=settings
        # No motion blur switch of its own (the user, 2026-12-16): each frame is blurred as Render blurs it, by Motion Blur in
        # Render Settings or on the camera rendered through at that frame (animation.scene_motion). What the camera
        # rendered through has on is shown instead, for the frames chosen (camera_status: animation.camera_status).
        self.camera_status=camera_status
        # The camera the frames are rendered through (the user, 2026-12-17: the preview window has its own camera, so Render
        # Animation chooses too): the render camera, a Camera Sequence's keys kept, or any camera of the scene for every
        # frame (host.through), the scene left as it is.
        self.through=editor_style.roomy(QtWidgets.QComboBox())
        for label,identity in (cameras or [('Render camera', '')]):self.through.addItem(label,identity)
        self.through.setCurrentIndex(max(0,self.through.findData(str(values.get('camera','') or ''))))
        self.through.setToolTip('The camera every frame is rendered through. Render camera: the scene\'s render camera, or a Camera Sequence\'s '
                                'camera at each frame where the scene has one. Another camera: that one for every frame; the scene is not changed.')
        form.addRow('Render through',self.through)
        self.camera=QtWidgets.QLabel();self.camera.setWordWrap(True)
        self.camera.setToolTip('The camera the frames are rendered through (a Camera Sequence\'s for each frame) and what it has on. '
                               'Change them on the camera, or Motion Blur in Render Settings for every camera.')
        form.addRow('Camera',self.camera)
        # The frames, on two lines.
        body.addWidget(editor_style.words('Frames','section'))
        form=frames=editor_style.form(body)
        form.addRow('Frames',editor_style.row((self.first,1),'to',(self.last,1),'every',(self.step,1)))
        form.addRow('Frames per second',editor_style.row((self.fps,1),2))
        for control,said in ((self.first,'The first frame'),(self.last,'The last frame'),(self.step,'1 renders every frame, 2 every other one')):control.setToolTip(said)
        # What is written, and where.
        body.addWidget(editor_style.words('Files','section'))
        form=editor_style.form(body)
        self.folder=QtWidgets.QLineEdit(str(values.get('folder') or settings.value('output/animation','')))
        browse=QtWidgets.QPushButton('Browse…');browse.clicked.connect(self.browse)
        form.addRow('Output folder',editor_style.row((self.folder,1),browse))
        self.prefix=QtWidgets.QLineEdit(str(values.get('prefix','frame')))
        self.digits=QtWidgets.QSpinBox();self.digits.setRange(1,12);self.digits.setValue(int(values.get('digits',DIGITS)))
        self.digits.setToolTip('How many digits the frame numbers have, filled out with zeros: 4 names frame 1 frame.0001.exr.')
        form.addRow('File prefix',editor_style.row((self.prefix,1),'Frame digits',self.digits))
        form.addRow('Frames as',self.type)
        # Off: the frames with their alpha, the colour as rendered (as Octane saves them), or premultiplied with the visible
        # environment taken out where OpenEXR alpha below says so. On: opaque.
        self.environment=QtWidgets.QCheckBox('Keep environment background in the beauty');self.environment.setChecked(bool(values.get('environment',False)))
        self.environment.setToolTip('On: the beauty (and its denoised copy and the picture saved beside it) is saved as it renders, the environment '
                                    'behind the scene in it and no transparency. Off: the beauty and denoised beauty keep their alpha, so the background is transparent '
                                    'in Photoshop and other compositors, with clean edges; the environment is also kept as its own layer in the EXR. '
                                    'For After Effects or Nuke, choose OpenEXR alpha: Premultiplied. '
                                    'The other outputs are saved as MoonRay writes them either way.')
        # How the beauty's alpha is saved in the OpenEXR, chosen for each export (the user, 2026-12-17: "for after effects
        # or Nuke, we should have an option for the user to choose when one exports"). It opens on what was last chosen,
        # or else on Straight.
        self.alpha=alpha_choice(values.get('premultiplied'))
        form.addRow('OpenEXR alpha',self.alpha)
        form.addRow('',self.environment)
        self.environment.toggled.connect(lambda on:self.alpha.setEnabled(not on));self.alpha.setEnabled(not self.environment.isChecked())
        self.missing=QtWidgets.QCheckBox('Render missing frames / resume sequence');form.addRow('',self.missing)
        self.missing.setToolTip('Keep recognizable EXR frames and render gaps. Use the same scene and render settings as the original sequence.')
        editor_style.even(picture,frames,form)
        self.summary=editor_style.words(QtWidgets.QLabel());body.addWidget(self.summary);body.addStretch(1)
        editor_style.answers(self,foot,'Render sequence')
        for control in (self.first,self.last,self.step,self.digits):control.valueChanged.connect(self.update_summary)
        for control in (self.first,self.last,self.step):control.valueChanged.connect(self.update_camera)
        self.through.currentIndexChanged.connect(self.update_camera)
        self.update_camera()
        self.prefix.textChanged.connect(self.update_summary);self.update_summary()

    def update_camera(self,*args):
        if self.camera_status is None:
            self.camera.setText('As the scene asks at each frame.');return
        try:self.camera.setText(self.camera_status(self.first.value(),self.last.value(),self.step.value(),camera=self.through.currentData() or None))
        except Exception as exc:self.camera.setText('Could not be read: %s'%exc)

    def browse(self):
        folder=QtWidgets.QFileDialog.getExistingDirectory(self,'Animation output folder',self.folder.text())
        if folder:self.folder.setText(folder)

    def update_summary(self,*args):
        count=max(0,(self.last.value()-self.first.value())//self.step.value()+1)
        also='';extension='exr'
        if getattr(self,'type',None) is not None and self.type.currentData():
            from .image_formats import find
            held=self.type.currentData()
            if held.startswith(ONLY):extension=find(held[len(ONLY):])[2]
            else:also=' and .%s'%find(held)[2]
        by=' · '+(self.engine.currentText() if getattr(self,'engine',None) is not None else 'MoonRay')
        self.summary.setText('%d frames · %s%s%s\nExisting frames are never overwritten. Enable Render missing frames to keep the frames already there and render the others.'%(count,frame_name(self.prefix.text(),self.first.value(),self.digits.value(),extension),also,by))

    def kept(self):
        """What the window has now, as it is kept with the scene for the next time it opens."""
        return {'engine':self.engine.currentData(),'folder':self.folder.text().strip(),'prefix':self.prefix.text(),'digits':self.digits.value(),'first':self.first.value(),
                'last':self.last.value(),'step':self.step.value(),'fps':self.fps.value(),
                'environment':self.environment.isChecked(),'premultiplied':self.premultiplied(),'camera':self.through.currentData() or ''}

    def premultiplied(self):
        """The OpenEXR alpha chosen: True premultiplied (After Effects, Nuke), False straight (Photoshop, Octane)."""
        return bool(self.alpha.currentData())

    def export_as(self):
        """The other type each frame is saved in, {'type', 'quality', 'only'}, or None for OpenEXR only. only: in that type
        alone, with no EXR left beside it."""
        key=self.type.currentData()
        self.settings.setValue('output/animation_type',key or '')
        if not key:return None
        only=key.startswith(ONLY)
        return {'type':key[len(ONLY):] if only else key,'quality':int(self.settings.value('output/jpeg_quality',92)),'only':only}

    def accept(self):
        import re
        if not self.folder.text().strip() or not Path(self.folder.text().strip()).is_absolute():
            QtWidgets.QMessageBox.warning(self,'Output folder','Choose an absolute output folder.');return
        if self.last.value()<self.first.value() or self.last.value()-self.first.value()>100000:
            QtWidgets.QMessageBox.warning(self,'Frame range','Last frame must follow first frame, with at most 100001 frame positions.');return
        if not re.fullmatch(r'[A-Za-z0-9_-]+',self.prefix.text()):
            QtWidgets.QMessageBox.warning(self,'File prefix','Use letters, digits, underscores or hyphens.');return
        super().accept()
