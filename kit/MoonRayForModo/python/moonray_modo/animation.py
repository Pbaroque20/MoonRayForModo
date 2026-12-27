# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Bounded frame-at-a-time render queue; scene sampling runs in a Modo command."""
from pathlib import Path
import json
import math
import re
import hashlib
from PySide2 import QtCore
import lx
from . import host

active = None


def scene_motion():
    """Whether the scene asks for motion blur now: Motion Blur on the camera rendered through at this moment
    (host.rendered_camera: a Camera Sequence's for the frame), as Render takes it (panel._motion_wanted). Render Settings
    had a Motion Blur of its own that blurred every camera; the camera alone says, and the preview's Motion Blur in RT for
    realtime (the user, 2026-12-18)."""
    try:
        import modo
        return host.camera_motion_blur(modo.Scene())
    except Exception:
        return False


def camera_switches(item):
    """A camera's own Motion Blur and Depth of Field (Modo's motionBlur and dof; a MoonRay camera item's own dof):
    (motion, dof)."""
    from .host import channel
    motion = bool(int(channel(item, 'motionBlur', 0) or 0))
    dof = bool(int(channel(item, 'dof', 0) or 0))
    if not dof:
        try:
            from . import entities
            if entities.class_of(item) is not None:
                dof = bool(int(channel(item, entities.CHANNEL_PREFIX + 'dof', 0) or 0))
        except Exception:
            pass
    return motion, dof


def camera_status(first, last, step=1, camera=None):
    """What the frames first to last (by step) will be rendered with, for Render Animation's window (the user,
    2026-12-16: "show the user the status of motion blur and depth of field for the active camera"): the camera rendered
    through (a Camera Sequence's for each frame, else the MoonRay camera chosen, else the render camera), whether it
    blurs and has depth of field. Text, a line a camera."""
    import modo
    scene = modo.Scene()
    runs = []  # [camera name, motion, dof, first frame, last frame]
    try:
        from . import camera_sequence
        frames = list(range(int(first), int(last) + 1, max(1, int(step))))[:5000]
        chosen = scene.item(camera) if camera else None  # Render Animation's own camera (host.through), every frame
        for frame in frames:
            keyed = camera_sequence.keyed(scene, frame) if chosen is None else None
            item = chosen if chosen is not None else keyed[0] if keyed is not None else host.rendered_camera(scene)
            motion, dof = camera_switches(item)
            if runs and runs[-1][0] == item.name and runs[-1][1:3] == [motion, dof]:
                runs[-1][4] = frame
            else:
                runs.append([item.name, motion, dof, frame, frame])
    except Exception:
        item = host.rendered_camera(scene)
        motion, dof = camera_switches(item)
        runs = [[item.name, motion, dof, first, last]]
    def said(name, motion, dof):
        blur = 'on (camera)' if motion else 'off'
        return '%s: motion blur %s, depth of field %s' % (name, blur, 'on' if dof else 'off')
    if len(runs) == 1:
        return said(*runs[0][:3])
    return '\n'.join('%s (frames %d-%d)' % (said(*run[:3]), run[3], run[4]) for run in runs[:8]) + \
        ('\n... and %d more cuts' % (len(runs) - 8) if len(runs) > 8 else '')


def capture_frame(time, evaluated=False, motion=False, fps=24, preview=False, frame=None):
    """frame: the scene as already read at this moment (the preview's reading of an edit), taken for the frame in place
    of reading it whole again; the shutter's ends are read as ever. motion None: as the scene asks at this frame
    (scene_motion; Render Animation has no switch of its own, the user, 2026-12-16)."""
    selection = lx.service.Selection()
    original = selection.GetTime()
    try:
        selection.SetTime(float(time))
        if motion is None:
            motion = scene_motion()
        from . import properties
        from .extra_geometry import attach
        import copy
        asset_controls=copy.deepcopy(properties.scene_settings().get('production',{}))
        def capture():
            value=host.snapshot(evaluated_geometry=evaluated);attach(value,asset_controls);return value
        # A copy: the motion is put into the scene returned, not into the reading handed in.
        snapshot = dict(frame) if frame is not None else capture()
        snapshot.pop('_evaluated_data',None);snapshot.pop('_full_capture',None)
        if motion:
            camera = snapshot['camera']
            length = max(0,float(camera.get('shutter_length',.5)))
            offset = float(camera.get('shutter_offset',0))
            endpoints = [offset-length/2, offset+length/2]
            if length:
                # Where nothing in the scene bends a mesh or makes one come and go, the meshes read at the frame hold
                # for the whole shutter: at its ends only where things stand is read (incremental.rigid), as when an
                # item is moved, not every mesh again: the same scene as reading them, in less time (a test interior
                # of 16 surfaces, 15.5 s to 10.6 s from opening; 7.7 s to 2.7 s read again).
                import modo
                from .incremental import rigid, item_matrices, follow_items
                document = modo.Scene()
                steady = rigid(document, snapshot)
                standing = item_matrices(document, snapshot) if steady else None
                samples = []
                for endpoint in endpoints:
                    selection.SetTime(float(time)+endpoint/fps)
                    if steady:
                        sample = host.snapshot(evaluated_geometry=evaluated, reuse_geometry=snapshot)
                        sample.pop('_full_capture', None)
                        follow_items(document, sample, standing)
                        attach(sample, asset_controls)
                        samples.append(sample)
                    else:
                        samples.append(capture())
                apply_motion(snapshot, samples[0], samples[1], endpoints, preview=preview)
                # Where the shutter's ends do not tell how a part moved between them, the moments between as well
                # (XPU2, MoonLightIPR).
                from . import motion_steps
                motion_steps.read(document, snapshot, float(time), endpoints, fps)
                snapshot['_external_motion_settings']=asset_controls
        return snapshot
    finally:
        selection.SetTime(original)


from .motion import apply_motion


def shutter_moves(snapshot, evaluated=False):
    """Whether anything moves during the shutter around now, for a snapshot just read with its meshes (the preview's
    reading, its evaluated data kept): the shutter's ends asked of where the items stand, as capture_frame does in a
    rigid scene, without reading the meshes again. None where that cannot be told so (a scene whose meshes may bend),
    for the motion-blurred reading to tell. A mesh edit to an interior of evaluated geometry had its meshes read twice,
    5.7 s, where once and the shutter's ends take 2.6 s."""
    import copy
    import modo
    from . import properties
    from .extra_geometry import attach
    from .incremental import rigid, item_matrices, follow_items
    from .motion import moves
    camera = snapshot['camera']
    length = max(0, float(camera.get('shutter_length', .5)))
    if not length:
        return False
    document = modo.Scene()
    if not rigid(document, snapshot):
        return None
    offset = float(camera.get('shutter_offset', 0))
    endpoints = [offset - length / 2, offset + length / 2]
    fps = float(document.fps)
    selection = lx.service.Selection()
    original = selection.GetTime()
    asset_controls = copy.deepcopy(properties.scene_settings().get('production', {}))
    standing = item_matrices(document, snapshot)
    samples = []
    try:
        for endpoint in endpoints:
            selection.SetTime(float(original) + endpoint / fps)
            sample = host.snapshot(evaluated_geometry=evaluated, reuse_geometry=snapshot)
            sample.pop('_full_capture', None)
            follow_items(document, sample, standing)
            attach(sample, asset_controls)
            samples.append(sample)
    finally:
        selection.SetTime(original)
    trial = dict(snapshot)
    attach(trial, asset_controls)
    apply_motion(trial, samples[0], samples[1], endpoints, preview=True)
    return moves(trial)


class Sequence(QtCore.QObject):
    def __init__(self, panel, directory, first, last, fps, motion=False, step=1, prefix="frame", missing=False, export_as=None, digits=None, engine=None,
                 keep_environment=False, through=None, premultiplied=None):
        super().__init__(panel)
        # The OpenEXR alpha chosen in Render Animation (output_dialog): True premultiplied (After Effects, Nuke), False
        # straight (Photoshop, Octane); None, nothing chosen, straight.
        self.premultiplied=None if premultiplied is None else bool(premultiplied)
        # The camera every frame is rendered through (Render Animation's own, host.through); None, the scene's.
        self.through=through or None
        # Keep the environment background (output_dialog): each frame saved opaque, the sky in it (render.py).
        self.keep_environment=bool(keep_environment)
        # The Render Animation window's engine: 'xpu' (MoonRay, never XPU2), 'xpu2' (XPU2 by name, render.xpu2_output),
        # or None, as the preferences say.
        self.engine = engine
        # Each frame in another picture type as well, beside its EXR (image_formats): {'type', 'quality'}, or None. With
        # 'only' it is saved in that type alone, and the type is what the sequence is planned by.
        self.export_as = export_as
        self.picture = export_as['type'] if export_as and export_as.get('only') else None
        if last < first or last-first > 100000 or not math.isfinite(fps) or fps<=0:
            raise ValueError('Invalid animation frame range or frame rate')
        if not isinstance(step,int) or step<1:
            raise ValueError('Frame step must be a positive integer')
        if not re.fullmatch(r'[A-Za-z0-9_-]+',prefix):
            raise ValueError('Output prefix must use letters, digits, underscores or hyphens')
        from .sequence_plan import DIGITS
        self.digits=DIGITS if digits is None else digits
        if not isinstance(self.digits,int) or not 1<=self.digits<=12:
            raise ValueError('Frame digits must be between 1 and 12')
        self.first,self.step,self.prefix=first,step,prefix
        self.total=len(range(first,last+1,step))
        self.panel, self.directory = panel, Path(directory)
        from .sequence_plan import plan,earlier_frames
        from .assets import file_hash,signature as asset_signature
        import modo
        filename=modo.Scene().filename
        source=[str(filename),file_hash(filename)] if filename and Path(filename).is_file() else ['unsaved',modo.Scene().renderItem.id]
        settings={k:v for k,v in panel._settings_values().items() if k not in ('display','preview_buffer','recovery','animation_output')}
        snapshot=panel._capture()
        self.signature=hashlib.sha256(json.dumps([source,settings,asset_signature(snapshot)],sort_keys=True).encode()).hexdigest()
        # What Render missing frames finds changed since the frames already there were rendered: said, not refused.
        self.notices=[]
        with host.through(self.through):  # the camera the frames are rendered through decides, as in capture_frame
            self.motion_started=scene_motion() if motion is None else bool(motion)
        self.pending_frames,self.completed=plan(self.directory,first,last,step,prefix,fps,self.motion_started,missing,settings.get('denoising',{}).get('final',True) and settings.get('denoising',{}).get('engine','off')!='off',self.signature,self.digits,self.picture,self.notices)
        # Frames of the sequence outside this range stay in its record.
        self.earlier=earlier_frames(self.directory,prefix,first,last,step) if missing else []
        self.directory.mkdir(parents=True,exist_ok=True)
        # motion None: each frame as the scene asks at it (capture_frame); what it asks at the start is recorded with the
        # sequence (its manifest's motion_blur, which Render missing frames compares).
        self.frame, self.last, self.fps, self.motion = first,last,fps,motion
        self.running = False
        if self.pending_frames:self.frame=self.pending_frames.pop(0)
        self.expected_output = None

    def start(self):
        global active
        if active is not None and active.running:
            raise ValueError('An animation render is already running')
        active = self
        self.running = True
        self.panel.renderer.finished.connect(self.finished)
        self.panel.renderer.failed.connect(self.failed)
        try:
            self.write_manifest('rendering')
        except OSError as exc:
            self.failed('Cannot create sequence manifest: '+str(exc))
            return
        # Its progress window, where it can be canceled (animation_progress).
        from . import animation_progress
        animation_progress.show(self)
        said=(' '+' '.join(self.notices)) if getattr(self,'notices',None) else ''
        if len(self.completed)==self.total:self.stop('complete');self.panel.status.setText('All sequence frames already exist.'+said)
        else:
            if self.completed:self.panel.status.setText('%d frame%s already there, kept; rendering the other %d.%s'%(len(self.completed),'' if len(self.completed)==1 else 's',self.total-len(self.completed),said))
            self.next_frame()

    def next_frame(self):
        if self.running:
            try:
                lx.eval('moonray.animationFrame')
            except Exception as exc:
                self.failed(str(exc))

    def capture(self):
        if not self.running:
            return
        from .sequence_plan import frame_name,let_go
        destination = self.directory/frame_name(self.prefix,self.frame,self.digits)
        # What a stopped render left of a frame saved only as a picture, which plan let by: it is rendered again.
        if self.picture:let_go(destination)
        if destination.exists():
            self.expected_output=destination.resolve()
            values=self.panel._settings_values()
            self.panel.renderer.resume_denoise(destination,self.panel.runtime_path(),values['denoising'],alpha='alpha' in (values.get('aovs') or []))
            return
        # Read as the engine takes the scene: undisplaced for MoonLightIPR, which displaces the meshes itself.
        with host.by_engine(self.panel._engine()),host.through(self.through):
            snapshot = capture_frame(self.frame/self.fps, self.panel._settings_values()['surface']==2,
                                     self.motion, self.fps)
        snapshot['frame']=self.frame;snapshot['fps']=self.fps
        # Where the camera and the meshes stand over the whole shot, read once: XPU2's texture overflow mode fits each
        # texture to the most any frame shows of it (texture_density), the same for every frame, so none changes size
        # from one frame to the next.
        if getattr(self,'texture_frames',None) is None:
            from .texture_density import frame_placements
            self.texture_frames=frame_placements(snapshot,self.first,self.last,self.fps,getattr(self,'step',1)) or {}
        if self.texture_frames:snapshot['_texture_frames']=self.texture_frames
        snapshot = self.panel._configure_snapshot(snapshot)
        if self.export_as:snapshot['_export_as']=dict(self.export_as)
        if getattr(self,'keep_environment',False):snapshot['_keep_environment']=True
        if getattr(self,'premultiplied',None) is not None:snapshot['_premultiplied']=self.premultiplied
        # Rendered by XPU2 where it renders the preview (render.xpu2_output); by XPU2 whatever renders the preview with
        # MoonRay (XPU2) as the engine, and by MoonRay with MoonRay (XPU).
        engine=getattr(self,'engine',None)
        if engine!='xpu':snapshot['_xpu2_output']='chosen' if engine=='xpu2' else True
        self.expected_output = destination.resolve()
        self.panel._submit(snapshot,str(destination))

    def finished(self, output):
        if not self.running or not output:
            return
        if self.expected_output is None or Path(output).resolve() != self.expected_output:
            self.failed('Received output from a different render; sequence stopped to protect frame numbering')
            return
        self.expected_output = None
        from .assets import file_hash
        from .denoising import sidecar
        if self.picture:
            entry=self._picture_only(output)
            if entry is None:return
        else:
            entry={'frame':self.frame,'file':output,'sha256':file_hash(output)}
            if sidecar(output).is_file():entry['denoised_sha256']=file_hash(sidecar(output))
        self.completed.append(entry)
        try:
            self.write_manifest('rendering')
        except OSError as exc:
            self.failed('Frame saved, but sequence manifest could not be updated: '+str(exc))
            return
        from . import animation_progress
        animation_progress.frame_done(self)
        # Stop After This Frame (animation_progress): this frame done, the rest left for Render missing frames.
        if self.pending_frames and animation_progress.stop_after_frame(self):
            said=animation_progress.stopped_text(self,'after')
            self.stop('canceled')
            self.panel.status.setText(said)
            return
        if not self.pending_frames:
            if not self.stop('complete'):
                self.panel.status.setText('Animation complete: %d frames'%len(self.completed))
        else:
            self.frame=self.pending_frames.pop(0)
            QtCore.QTimer.singleShot(0,self.next_frame)

    def _picture_only(self, output):
        """A frame saved only as a picture: its entry in the record, with the EXR it was made from let go of. A picture
        that was not written stops the sequence with the EXR kept, rather than go on rendering frames that are lost."""
        from .assets import file_hash
        from .image_formats import find
        from .sequence_plan import let_go
        shown=Path(output).with_suffix('.'+find(self.picture)[2])
        if not shown.is_file():
            self.failed('Frame %d could not be saved as %s; its EXR is kept: %s'%(self.frame,find(self.picture)[1],output))
            return None
        try:let_go(output)
        except OSError as exc:self.panel.status.setText('Frame %d is saved, but its EXR could not be removed: %s'%(self.frame,exc))
        return {'frame':self.frame,'file':str(shown),'sha256':file_hash(shown)}

    def write_manifest(self, status):
        from .sequence_plan import manifest_path
        path = manifest_path(self.directory,self.prefix)
        staged = path.with_suffix('.json.tmp')
        staged.write_text(json.dumps({'signature':self.signature,'status':status,'fps':self.fps,'first':self.first,'last':self.last,'step':self.step,'prefix':self.prefix,'digits':self.digits,'picture':self.picture,'motion_blur':self.motion if self.motion is not None else getattr(self,'motion_started',None),'total_frames':self.total,'frames':sorted(list(self.completed)+list(getattr(self,'earlier',[])),key=lambda value:value['frame'])},indent=2),encoding='utf-8')
        staged.replace(path)

    def failed(self, message):
        manifest_error = self.stop('failed')
        said = 'Animation stopped: '+message + ('; '+manifest_error if manifest_error else '')
        self.panel.status.setText(said)
        from . import animation_progress
        animation_progress.ended(self, 'failed', said)

    def stop(self, status='canceled'):
        global active
        if not self.running:
            return
        self.running = False
        self.expected_output = None
        if active is self:
            active = None
        self.panel.renderer.finished.disconnect(self.finished)
        self.panel.renderer.failed.disconnect(self.failed)
        # Its last frame done there is nothing to stop, and nothing to call stopped: XPU2 lets go of the scene's memory.
        if status=='complete':self.panel.renderer.session.stop()
        else:self.panel.renderer.stop()
        # The window's buttons said a render was going to the last: the render that ended under this sequence was still
        # its own when they were last set, and RT stayed greyed until another engine was chosen.
        if hasattr(self.panel,'_set_rendering'):self.panel._set_rendering(False)
        # Its progress window closed (a failure's stays, with the reason: failed).
        if status!='failed':
            from . import animation_progress
            animation_progress.ended(self, status)
        try:
            self.write_manifest(status)
        except OSError as exc:
            message = 'Could not save animation manifest: '+str(exc)
            self.panel.status.setText(message)
            return message


single_request=None
single_result=None

def capture_current(evaluated=False, frame=None):
    """The scene now, with where things are at the shutter's ends. Read here and not through moonray.captureMotion:
    Modo holds a command back while another is under way (its colour picker's, for one), and the preview waited on
    it without end, Modo still answering (2026-10-21). capture_frame puts the time back as it found it. frame: the scene
    as already read now, where it was (capture_frame)."""
    global single_request
    import modo
    if single_request is not None:raise ValueError('A motion capture is already running')
    moment=lx.service.Selection().GetTime();fps=float(modo.Scene().fps)
    single_request=True
    try:return capture_frame(moment,evaluated,True,fps,preview=True,frame=frame)
    finally:single_request=None
