# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Asynchronous native renderer lifecycle; no Modo API calls here."""
from pathlib import Path
import shutil
import tempfile
import time
import uuid
from PySide2 import QtCore
from . import terminal
from .threads import forgotten
from . import native, rdla, options, denoising, outputs
from .progress import Progress, duration
from .buffer_cache import BufferCache
from .persistent import Session, supported as persistent_supported, saves as persistent_saves, refusal as xpu2_refusal, takes, takes_lists, taken_away, tell_not_kept
from .moonlightipr_session import Session as MoonLightIPRSession, supported as moonlightipr_supported, directory as moonlightipr_directory, shows_film as moonlightipr_shows_film

MOONLIGHTIPR_STATUS = 'MoonLightIPR (GPU preview, approximate)'
MOONLIGHTIPR_SAMPLES = 256
# A step of a drag MoonLightIPR follows (panel._live_tick, the scene marked _drag): its first sample alone, flat out, and
# then nothing more until the next step, so that each step is shown at once and Modo is left its drag; once the mouse is
# let go, the scene is sampled to the end as any other.
DRAG_SAMPLES = 1
# How the lines begin that a renderer's session says of a drag's steps and its pictures (_consume_log).
STEPS_ALONE = ('@@MODO_SESSION ', '@@MODO_LIVE ', '@@MODO_SHARED ')
# How long after an Alt-click a new MoonLightIPR picture refines rather than holding at its first samples (Hold at first
# samples): the detail pass comes a second after an edit, and a click in the 3D view may be taken for a move.
REFINE_KEEP = 2.0
# How long a session waits for the other session of its renderer, ended as it was chosen, to be gone from the graphics
# card before it starts all the same (Renderer._clear_to_start).
WAIT_FOR_END = 10.0


COOKIE='A light with a cookie filter'
# A VDB made with the kit's MoonRay items (Load VDB File) whose emission grid is set: XPU2 draws its fire rightly, so it
# renders the scene where chosen, and MoonRay, should XPU2 leave it the scene, does so in scalar (as for COOKIE). A
# tester's volcano: a 16K diffuse map sent it from XPU2 to MoonRay XPU, whose fire then failed.
VDB_ITEM='A VDB with an emission grid'
DIELECTRICS='Overlapping glass and liquids (Dielectric Priority)'


def scalar_only(snapshot):
    """What in a scene this build of MoonRay draws rightly only in its scalar mode, in words, or None. A VDB volume
    that gives off light stops its vector and GPU modes; a cookie filter leaves pixels that are not numbers in them."""
    if any(entry.get('kind')=='vdb' and entry.get('emission_grid') and float(entry.get('emission',1))>0 for entry in snapshot.get('extra_geometry',[])):
        return 'A VDB volume with an emission grid'
    if any(entity.get('class')=='VdbGeometry' and (entity.get('parameters') or {}).get('emission_grid') for entity in snapshot.get('entities',[])):
        return VDB_ITEM
    lights=(snapshot.get('production') or {}).get('lights',{})
    if any(isinstance(held,dict) and held.get('cookie_file') for held in lights.values())             or any(str(entity.get('class','')).startswith('CookieLightFilter') for entity in snapshot.get('entities',[])):
        return COOKIE
    # A Photometric light's IES profile is drawn by cookie filters (ies_lights).
    if any(isinstance(light,dict) and light.get('ies') for light in snapshot.get('lights',[])):
        return COOKIE
    # Overlapping dielectrics: MoonRay's material priority is its scalar path tracer's alone (dielectrics.py).
    from . import dielectrics
    if dielectrics.used(snapshot):
        return DIELECTRICS
    return None


def xpu2_output(snapshot):
    """Whether a render to files is XPU2's, in the session that renders the preview and shown as it comes: asked for by
    Render to a File and Render Animation (_xpu2_output), where XPU2 is chosen and the execution mode leaves it to the
    graphics card. It writes the scene's outputs as MoonRay does, a deep image too (one XPU2 does not make, a scene with
    volumes', goes to MoonRay through its fall-back); checkpoints are MoonRay's alone. A Render Animation with MoonRay
    (XPU2) as its engine (_xpu2_output 'chosen') is XPU2's whatever renders the preview and whatever the execution mode,
    where the kit holds XPU2; with MoonRay (XPU) it asks for none (animation.Sequence)."""
    chosen=snapshot.get('_xpu2_output')=='chosen'
    return bool(snapshot.get('_xpu2_output') and (native.xpu2_available() if chosen else native.xpu2())
                and (chosen or snapshot.get('execution_mode','auto') in ('xpu','auto'))
                and scalar_only(snapshot) in (None,COOKIE,VDB_ITEM) and not (snapshot.get('recovery') or {}).get('enabled'))


def binary_sessions(runtime):
    """Whether this runtime's loaded MoonRay reloads a scene from its text and its geometry's binary file."""
    from . import disk_work
    try:return bool(disk_work.record(Path(runtime)/'modo-session.json').get('scene_files'))
    except TypeError:return False


def _clear_outputs(base):
    """The files a render of the session wrote under this name deleted (on a thread: disk_work)."""
    for path in base.parent.glob(base.name+'*'):
        try:path.unlink()
        except OSError:pass


def deep_beside(path):
    """Where the deep EXR of a render goes: beside it, under its name."""
    path=Path(path);return path.with_name(path.stem+'.deep.exr')


# How long after a move of the camera sent alone the whole scene is looked over (Renderer._check_moved), in milliseconds.
CHECK_MOVED=1500
# An edit is waited for on Modo's thread, at most so many milliseconds, where the one before it was written in no more than this,
# in seconds (Renderer._begin_pass).
QUICK=.05;QUICK_WAIT=70
# So long for something new in the scene or gone from it (Renderer.added): it comes alone, not as one of many steps, and Modo has all its
# views to draw again after it, a third of a second with a car.
ADDED=.2;ADDED_WAIT=250
# And so long, however long the one before it took, where Modo is only about to draw those views (added: 'ahead', panel._look_at_added): once it
# does, the word that the text is written waits for a second or two behind a heavy mesh.
AHEAD_WAIT=600


class SceneWriter(QtCore.QThread):
    """A snapshot written as MoonRay's scene text away from Modo's own thread, for a scene that is being followed.
    The snapshot is plain data and writing it asks Modo nothing, so Modo is free to move its view meanwhile."""

    def __init__(self, arguments, path, context, generation, parent=None, applied=None, moved=False, check=False, beside=False, grown=None):
        super().__init__(parent)
        self.arguments, self.path, self.context, self.generation = arguments, path, context, generation
        # moved: the camera alone may have moved since the scene applied (camera_text tells). check: the text alone, to compare
        # with the one a move was sent as (Renderer._check_moved).
        self.moved, self.check = moved, check
        # beside: the session takes a change's long lists beside its text (persistent.takes_lists). grown: and what is new or gone object by
        # object, those it had gone before (persistent.taken_away).
        self.beside, self.grown = beside, grown
        self.outcome = None
        # How long it took to write, in seconds (Renderer._begin_pass).
        self.took = None
        self.applied, self.prepared = applied, None
        # What a drag's step moved, where that is all it changed (scene_moves.learn): the steps after it are those places alone.
        self.places = None
        # Set when something newer was asked for before this was written.
        self.abandoned = False

    @forgotten
    def run(self):
        began = time.perf_counter()
        try:
            self._write()
        except Exception as exc:
            self.outcome = (None, str(exc) or type(exc).__name__)
        self.took = time.perf_counter() - began

    def _write(self):
        from .scene_delta import change, difference
        from .scene_moves import learn, settled
        if self.check:
            from . import rdlb
            with rdlb.collecting():
                self.outcome = (rdla.scene_text(*self.arguments), '')
            return
        if self.moved:
            from . import camera_text
            text = camera_text.moved(self.applied, self.arguments)
            delta = camera_text.with_place(difference(self.applied['text'], text), self.arguments) if text is not None else None
            if delta is not None:
                self.prepared = dict(base=self.applied, delta=delta, delta_bytes=delta.encode('utf-8'), full_bytes=text.encode('utf-8'),
                                     heavy=None, binary=None, again=self.arguments, moved=True)
                self.outcome = (text, '')
                return
        if native.binary_geometry() and self.context and binary_sessions(self.context[0].get('runtime')):
            # The loaded MoonRay takes a scene as its text and a binary file of its geometry's lists (rdlb.py),
            # when it is started and when it reloads: the text in the binary file's place holds each list's
            # fingerprint, so a changed list is a change to the text, and the change carries the list as text.
            from . import rdlb, text_numbers
            for named_anew in (False, True):
                with rdlb.collecting() as sink:
                    text = rdla.scene_text(*self.arguments)
                # Render Booleans' changes let through, marked (scene_delta.LIVE): the session decides (persistent._dispatch).
                clashing = []
                delta, lists = change(self.applied['text'], text, sink, self.beside, booleans=True, grown=self.grown, clashing=clashing) if self.applied else (None, None)
                # (A material that is made otherwise now, written again under other names.)
                if named_anew or not clashing or not text_numbers.anew(self.arguments[0], clashing):
                    break
            delta = settled(delta, self.applied, self.arguments[0])
            binary = sink.pieces() if sink.objects else None
            # The lists as text (the binary file's), kept with the delta: a delta made again against a newer scene
            # (persistent._dispatch) carries a changed list as this one does, rather than loading the scene again.
            heavy = sink.text_of
        else:
            text = rdla.scene_text(*self.arguments)
            delta = settled(difference(self.applied['text'], text, booleans=True), self.applied, self.arguments[0]) if self.applied else None
            binary = lists = sink = None
            heavy = None
        self.prepared = dict(base=self.applied, delta=delta, full_bytes=text.encode('utf-8'), heavy=heavy,
                             delta_bytes=delta.encode('utf-8') if delta is not None else None, binary=binary,
                             lists=lists, sink=sink, again=self.arguments)
        if delta and not lists and self.arguments[0].get('_xpu2_drag'):
            self.places = learn(delta, self.arguments[0])
        if binary is None and not self.applied and native.binary_geometry():
            # A MoonRay that reloads from text alone still starts with the geometry as binary; later changes
            # are found against the full text, as before.
            from . import rdlb
            with rdlb.collecting() as sink:
                split = rdla.scene_text(*self.arguments)
            if sink.objects:
                self.prepared['split'] = (split.encode('utf-8'), sink.pieces())
        self.path.write_bytes(self.prepared['full_bytes'])
        self.outcome = (text, '')


class Renderer(QtCore.QObject):
    notices = QtCore.Signal(object)
    # What the preview's pictures take in memory at the render's size: a notice, or None (picture_memory).
    picture_memory = QtCore.Signal(object)
    buckets = QtCore.Signal(object)
    workers = QtCore.Signal(object)
    image_ready = QtCore.Signal(str)
    image_object = QtCore.Signal(object)
    status = QtCore.Signal(str)
    failed = QtCore.Signal(str)
    # Why XPU2 left the preview to MoonRay XPU, '' once it takes it again: kept among the notices (panel), where a
    # tester could not read the line that flashed by nor find it in the Render Log.
    xpu2_fell_back = QtCore.Signal(str)
    finished = QtCore.Signal(str)
    # A render stopped by hand that had nothing saved to finish with.
    stopped = QtCore.Signal()
    kept = QtCore.Signal(bool)
    # Smart Render: the picture has become clean enough for the denoiser. With how noisy it read.
    settled_clean = QtCore.Signal(float)
    # MoonLightIPR reads a texture set to On demand finer than it was given: the scene to be read and packed again.
    texture_demand = QtCore.Signal()
    progress = QtCore.Signal(int,str)
    # Another scene came up in Modo, and the processes kept for the last one were ended (_scene_switched): which.
    scene_left = QtCore.Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.buffers=BufferCache(self)
        self.buffers.image_ready.connect(self.image_ready.emit)
        self.buffers.image_object.connect(self.image_object.emit)
        self.buffers.notice.connect(self.status.emit)
        self.session=Session(self)
        # Set once MoonRay's GPU mode has run out of room on a scene: renders then go to the CPU, where it has not
        # been seen to, until the user chooses an execution mode again.
        self.cpu_fallback=False;self.pool_warnings=0;self.fallback_mode=None
        self.buffers.selected.connect(self._select_view)
        self.session.output.connect(self._consume_log)
        self.session.ready.connect(self._persistent_ready)
        self.session.image.connect(self._persistent_image)
        self.session.memory_image.connect(self._persistent_memory)
        self.session.acknowledged.connect(self._persistent_applied)
        self.session_files={}
        # Modo ending while a scene is being written: the thread is let finish, not cut off under it.
        application=QtCore.QCoreApplication.instance()
        if application is not None:application.aboutToQuit.connect(self._quitting)
        # Reference cycles are collected on Modo's main thread from now on, never on one of the kit's worker threads.
        from . import main_thread_gc;main_thread_gc.install()
        self.session.failed.connect(self._session_failed)
        self.session.status.connect(self.status.emit)
        # A fallback to MoonRay XPU, or XPU2 taking the scene again: the render settings form looks again, for MoonRay's
        # sampling settings to be editable while MoonRay renders the preview (xpu2_sampling.active).
        self.session.fallback.connect(self._xpu2_fallback)
        self.session.notice.connect(self._session_notice)
        self.session_serial=0;self.gather=None
        self.using_session=False
        # How long the last edit took to write, in seconds (_begin_pass).
        self.write_took=0
        # A render to files under way in the session, whose own process is not self.process.
        self.session_output=False
        # Approximate GPU preview; final frames never use it.
        self.moonlightipr=MoonLightIPRSession(self);self.moonlightipr.of_the_preview=True
        self.moonlightipr.output.connect(self._consume_log)
        self.moonlightipr.ready.connect(self._moonlightipr_ready)
        self.moonlightipr.memory_image.connect(self._moonlightipr_memory)
        self.moonlightipr.acknowledged.connect(self._moonlightipr_under_way)
        self.moonlightipr.warnings.connect(self._moonlightipr_said)
        # A display filter's buffer while MoonLightIPR renders: its pictures through the filter (live_filters).
        from .live_filters import LiveFilters
        from .moonlightipr_aovs import kind as moonlightipr_kind
        self.live_filters=LiveFilters(self,lambda picture:self.moonlightipr.aov(moonlightipr_kind(picture),picture))
        self.live_filters.made.connect(self._moonlightipr_filtered)
        self.buffers.making=self._moonlightipr_making
        self.live_filters.said.connect(self._moonlightipr_filter_said)
        self.moonlightipr.failed.connect(self.failed.emit)
        self.moonlightipr.status.connect(self.status.emit)
        self.moonlightipr.compiling.connect(self._moonlightipr_compiling)
        self.moonlightipr.texture_demand.connect(self.texture_demand.emit)
        # While MoonLightIPR compiles a kernel for the first time: the status line says so, with how long it has taken.
        self.moonlightipr_compile=None
        self.moonlightipr_compile_tick=QtCore.QTimer(self);self.moonlightipr_compile_tick.setInterval(1000)
        self.moonlightipr_compile_tick.timeout.connect(self._moonlightipr_compile_status)
        self.moonlightipr_serial=0
        self.using_moonlightipr=False
        self.moonlightipr_frame=None
        # The film the session makes of its own pictures (film_told), by its buffer; '' while none is looked at. The numbers
        # of the picture it is made of, until the film's come; whether it is shown in plain sRGB, not the scene's view; and
        # whether it was chosen, or put away, after Stop (_film_looked).
        self.film_key='';self.film_beauty=None;self.film_srgb=False;self.film_late=False
        # A film shown another way (its exposure dragged): the display's table for it once it is left alone a moment.
        self.film_tables=QtCore.QTimer(self);self.film_tables.setSingleShot(True);self.film_tables.setInterval(400)
        self.film_tables.timeout.connect(self._film_table_due)
        for signal in (self.buffers.image_ready,self.buffers.image_object,self.buffers.notice):
            signal.connect(self._moonlightipr_flush)
        self.process = QtCore.QProcess(self)
        self.process.started.connect(lambda: native.lower_priority(self.process.processId()))
        # MoonRay named by the mode it renders in (native.engine_name): MoonRay Vector, Scalar, XPU or Auto.
        terminal.watch(self.process, lambda: 'Denoiser' if self.phase == 'denoise' else native.engine_name(getattr(self, 'engine_mode', None)))
        self.process.setProcessChannelMode(QtCore.QProcess.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._exited)
        self.process.errorOccurred.connect(self._error)
        self.directory = tempfile.TemporaryDirectory(prefix=rdla.RENDERS)
        self.pending = None
        self.active = None
        self.canceled = False
        self.closed = False
        self.log = ''
        self.bucket_partial = ''
        self.backend_status = 'CPU'
        self.backend_log = ''
        self.phase = 'render'
        self.generation = 0
        self.timeout_seconds = 0
        self.watchdog = QtCore.QTimer(self)
        self.watchdog.setSingleShot(True)
        self.watchdog.timeout.connect(self._timed_out)
        self.process.started.connect(self._started)
        self.progress_state=None
        # How long the last render took (_progress_end), and what is asked of the renderer of its noise (_ask_readings).
        self.took=(None,0.0);self.readings=None
        # What the renderer kept loaded last said it renders with: said as it starts, not again for each render (backend_status).
        self.backend_known=''
        self.progress_timer=QtCore.QTimer(self)
        self.progress_timer.setInterval(500)
        self.progress_timer.timeout.connect(self._progress_tick)
        self.finished.connect(lambda output:self._progress_end(True))
        self.failed.connect(lambda message:self._progress_end(False))
        # The scene the processes were last given (scene_watch.identity) and its name: another current in Modo, they are
        # ended (_scene_switched), looked at twice a second while one runs, and as each render is asked for (submit).
        self.scene=None;self.scene_name=''
        # Renders to files of its owner's own making (the preview window's Render Animation and playblasts) count as
        # one: they go on (Panel._output_busy).
        self.output_elsewhere=lambda:False
        self.scene_timer=QtCore.QTimer(self);self.scene_timer.setInterval(500)
        self.scene_timer.timeout.connect(self._look_at_scene);self.scene_timer.start()
        # A move of the camera sent alone (camera_text), looked over once the view rests (_check_moved); and whether something
        # else of the scene was found to follow its camera.
        self.moved_held=None;self.checker=None;self.follows_camera=False
        self.moved_timer=QtCore.QTimer(self);self.moved_timer.setSingleShot(True);self.moved_timer.setInterval(CHECK_MOVED)
        self.moved_timer.timeout.connect(self._check_moved)
        # Neither session starts its process while the other's is still on the graphics card (_clear_to_start).
        self._start_waits={}
        self.session.clear_to_start=lambda:self._clear_to_start(self.session)
        self.moonlightipr.clear_to_start=lambda:self._clear_to_start(self.moonlightipr)

    def _progress_tick(self):
        if self.progress_state:
            value,label=self.progress_state.display(self.phase)
            self.progress.emit(value,label)

    def output_busy(self):
        """Whether a render to files is asked for or under way."""
        return bool(self.pending and self.pending.get('output')) or bool(self.active and self.active.get('output') and
                                                                          (self.session_output or self.process.state()!=QtCore.QProcess.NotRunning))

    def _progress_end(self,success):
        self.session_output=False
        self.buckets.emit(None)
        self.progress_timer.stop()
        if self.progress_state:
            elapsed=self.progress_state.clock()-self.progress_state.started
            # What the render took, for its take: as the renderer says, else from the moment it got under way (None: it never
            # said so); and with the scene made ready before that.
            began,said=self.progress_state.under_way,self.progress_state.said
            self.took=(said if said is not None else None if began is None else self.progress_state.clock()-began,elapsed)
            # XPU2 paused under Safe Denoising, kept to be continued (_keep_xpu2_saves): paused where it stood, not complete.
            if success and getattr(self,'pass_xpu2',False) and getattr(self,'draining',False) and getattr(self,'resumable',None):
                self.progress.emit(int(round(self.progress_state.percent or 0)),'Paused · Elapsed '+duration(elapsed));return
            self.progress.emit(100 if success else 0,('Complete' if success else 'Stopped')+' · Elapsed '+duration(elapsed))

    def _started(self):
        self.watchdog.stop()
        if self.timeout_seconds>0:
            self.watchdog.start(min(2147483647,int(self.timeout_seconds*1000)))

    def _timed_out(self):
        if self.closed or self.canceled:
            return
        self.stop()
        self.failed.emit('Render exceeded the configured time limit; it was stopped. Completed outputs were preserved.')

    def submit(self, snapshot, runtime, width, height, samples, environment, threads, output=None, linear_preview=False, persistent_preview=True, engine='moonray', resume=False):
        # resume: take up the preview that was last stopped under Safe Denoising where it stood, in place of starting
        # anew. It is the caller's to know that the scene is the same one.
        if not output and not (resume and getattr(self,'resumable',None)):
            self.resumable=None;resume=False
        if self.closed:
            raise ValueError('Renderer is closed')
        if engine not in ('moonray','moonlightipr'):
            raise ValueError('Unknown preview engine')
        # Another scene than the one the processes running were given: they are ended before this render begins.
        from . import scene_watch
        self._scene_switched(*scene_watch.current())
        runtime = native.find_runtime(runtime)
        moonlightipr = engine=='moonlightipr' and not output and not linear_preview
        # MoonLightIPR denoises when its denoised beauty is the buffer chosen in the window, with its own denoiser.
        # (The window says so before it hands the scene over: a scene read earlier and used again says what was
        # chosen when it was read.)
        # MoonLightIPR makes the beauty, its denoised picture (sent as the beauty), and the AOV looked at where it
        # gathers that one (moonlightipr_aovs).
        if moonlightipr:
            from .moonlightipr_aovs import AOVS as MOONLIGHTIPR_AOVS
            wanted=snapshot.get('preview_buffer','beauty')
            # A display filter's buffer stays chosen: it is made here from MoonLightIPR's pictures (live_filters).
            if wanted not in MOONLIGHTIPR_AOVS and not self._filtering(wanted):snapshot=dict(snapshot,preview_buffer='beauty')
        if not output and not linear_preview:
            # MoonRay's realtime (CPU, XPU or XPU2) shows its picture as it renders: no word on buffers to come.
            self.buffers.quiet=bool(snapshot.get('_realtime') or snapshot.get('_ipr'))
            chosen,shown=snapshot.get('preview_buffer','beauty'),snapshot.get('display',{})
            # A render with the same buffer shown the same way has nothing to choose: choosing converts the picture
            # already up once more, dropping the conversion under way, and the new one then waits behind that. Each step
            # of a followed drag is a render: its pictures waited 100 to 1200 ms to be shown, converted again two to six
            # times (the user's drags, 2026-12-16; it was done for drafts alone before).
            # The renderer is still told which buffer is looked at (a session started anew knows none).
            # But MoonLightIPR, with the scene itself (_begin_moonlightipr): its denoised picture comes under the beauty's name, and asked
            # for the beauty here, it sent that, undenoised, before every step of a drag, and was asked for the denoised one after it.
            self._told_with_the_scene=moonlightipr
            try:
                if not (chosen==self.buffers.key and dict(shown)==self.buffers.display):
                    self.buffers.select(chosen,shown)
                else:self._select_view(chosen)
            finally:self._told_with_the_scene=False
            self.buffers.expect(runtime,snapshot)
            if moonlightipr:self._moonlightipr_display_table(snapshot,shown)
            elif snapshot.get('_realtime') and native.xpu2_renders(snapshot.get('execution_mode','auto')):self._moonlightipr_display_table(snapshot,shown,runtime)
        self.buckets.emit(None)
        self.bucket_partial = ''
        self.generation += 1
        request = dict(snapshot=snapshot, runtime=runtime, width=width, height=height, generation=self.generation,
                       samples=samples, environment=environment, threads=threads, output=output,
                       linear_preview=linear_preview, moonlightipr=moonlightipr, resume=bool(resume),
                       # A safe render is rendered by the MoonRay kept loaded where that one can save as it renders,
                       # and so is shown as it comes on; else by a MoonRay of its own, shown at each save.
                       # A render to files goes to it where XPU2 makes it (xpu2_output), else to a MoonRay of its own.
                       persistent=bool((xpu2_output(snapshot) and not self.cpu_fallback and persistent_supported(runtime)) if output else
                                       (persistent_preview and not moonlightipr and not linear_preview and persistent_supported(runtime)
                                        and (not denoising.settings(snapshot.get('denoising',{}))['safe'] or persistent_saves(runtime) or native.xpu2_renders(snapshot.get('execution_mode','auto'))
                                            # The material widget, which XPU2 renders whatever the preview's choice.
                                            or getattr(self.session,'always_xpu2',False)))))
        if persistent_preview and not output and not moonlightipr and not linear_preview:tell_not_kept(snapshot,runtime)
        # New edits replace queued work; stale images never reach the panel.
        self.pending = request
        # A stop that was still waiting for MoonRay to save is over: this render is not one being stopped.
        self.settling=False;self.settle_wanted=None;self.gather=None
        if not request['persistent']:self.session.stop()
        # One renderer at a time holds the GPU and the scene.
        if not moonlightipr:self.moonlightipr.release()
        if self.process.state() != QtCore.QProcess.NotRunning:
            self.canceled = True
            self.process.kill()
        else:
            self._begin_pending()

    def step(self,snapshot,before):
        """The next step of a drag under XPU2 RT, of the camera alone or of what the step before it moved, handed over as that one was
        (before: the scene it was submitted with): its pass with the camera, or the lights and objects (scene_moves), where they now
        are, nothing else of it looked at again. False where there is no such pass to go on from: the step is submitted, as any
        render is.

        Submitted, each had all that a render is begun with worked out anew (the settings five times over, the runtime's files,
        the buffers, a process's environment): 20 ms of Modo's own thread, which the panel leaves to Modo for twice as long
        after it (LIVE_REST), so that a step went at every second look alone, eight a second (the user's Cobra, 2026-12-23)."""
        if getattr(self,'using_moonlightipr',False):return self._moonlightipr_step(snapshot,before)
        active,session=self.active,self.session
        last=(self.__dict__.get('drag_steps') or {}).get(self.session_serial)
        applied=getattr(session,'applied',None)
        if (self.closed or self.canceled or self.pending or not active or not self.using_session or self.phase!='render' or not applied
                or last is None or not snapshot.get('_xpu2_drag') or getattr(self,'writer',None) is not None
                or getattr(self,'writer',None) is not None or getattr(self,'gather',None) is not None
                or self.process.state()!=QtCore.QProcess.NotRunning or not getattr(session,'xpu2_active',False)):
            return False
        again=(getattr(session,'latest',None) or {}).get('again')      # (what it was prepared as is let go once it is applied)
        if not again:return False
        serial,places=self.__dict__.get('moves') or (None,None)
        lists=None
        if last.get('_camera_delta') and snapshot.get('_camera_delta'):delta=snapshot['_camera_delta'];places=None
        elif places is not None and serial==self.session_serial and places.alone(before,snapshot):delta,lists=places.edit(snapshot) or (None,None)
        else:delta=None
        if not delta:return False
        # What the two scenes differ in (each made from the one before it, all else the same objects): what moved.
        moved={key:value for key,value in snapshot.items() if before.get(key) is not value}
        scene=dict(last,**moved)
        # (The size too, the step before's: a step that takes the place of one still waiting must hold all that one did.)
        prepared=dict(base=applied,delta=delta+rdla.size_delta(*again[1:3]),delta_bytes=None,full_bytes=None,heavy=None,binary=None,
                      again=(scene,)+tuple(again[1:]),absolute=True,written=applied.get('written') or applied.get('again'),places=places,lists=lists)
        if not session.step(self.session_serial+1,prepared):return False
        self.session_serial+=1;self.generation+=1
        if places is not None:self.moves=(self.session_serial,places)
        self.active=dict(active,snapshot=dict(active['snapshot'],**moved),generation=self.generation)
        self.log=self._held_notes();self.backend_log='';self.bucket_partial=''
        if self.progress_state:self.progress_state.generation=self.session_serial
        self.session_files[self.session_serial]=self.current_base
        steps=self.drag_steps;steps[self.session_serial]=scene
        for old in sorted(steps)[:-16]:del steps[old]
        self._started()
        return True

    def refines_region(self,engine,runtime,mode='auto'):
        """Whether realtime by this engine puts every sample into a region that is drawn, with what is rendered kept (region): MoonLightIPR's, and
        XPU2's. Where MoonRay itself renders realtime, or a program from before that, a region is rendered by itself."""
        if engine=='moonlightipr':
            from .moonlightipr_session import takes_region
            return takes_region(moonlightipr_directory(native.find_runtime(runtime)))
        if not native.xpu2_renders(mode) or getattr(self.session,'xpu2_refused',None):return False
        says=self.session.__dict__.get('_takes')      # (none: not started yet, and the kit's own takes it)
        return not says or 'region' in says

    def region(self,where):
        """The part of realtime's picture that takes every sample from now on (left, top, right, bottom, 0 to 1 from its upper left corner; None: all of
        it), with what is rendered so far kept: for the picture there is, and for those that come (refines_region)."""
        self.region_now=where=tuple(float(v) for v in where) if where else None
        if getattr(self,'using_moonlightipr',False):self.moonlightipr.region(where)
        self.session.region(where)

    def _moonlightipr_step(self,snapshot,before):
        """The next step of a drag that MoonLightIPR follows, handed over as the one before it was (step): the scene that one was submitted
        with, and in it what has moved since; its size, its samples, the buffer looked at and how it is shown stay. Submitted, each took
        15 ms of Modo's thread, 12 of them for what had not changed: with the rest after it, fifteen steps a second (2026-12-31)."""
        active,session=self.active,self.moonlightipr
        if (self.closed or self.canceled or self.pending or session is None or not active or active.get('output') or not snapshot.get('_drag')
                or not active['snapshot'].get('_drag') or getattr(self,'moonlightipr_compile',None) is not None
                or self.process.state()!=QtCore.QProcess.NotRunning):return False
        held=active['snapshot'];moved={key:value for key,value in snapshot.items() if before.get(key) is not value}
        # What was made over for the render (one object alone: solo) and moves would have to be again.
        if any(held.get(key) is not before.get(key) for key in moved):return False
        scene=dict(held,**moved)
        if not session.step(dict(scene,_flat_out=True),self.moonlightipr_serial+1):return False
        self.moonlightipr_serial+=1;self.generation+=1
        self.active=dict(active,snapshot=scene,generation=self.generation)
        return True

    def resume_denoise(self,output,runtime,settings,alpha=False):
        from .postprocess import recover,through_glass
        runtime=native.find_runtime(runtime);engine=denoising.settings(settings)['engine'];guides=recover(output,engine)
        self.generation+=1;self.canceled=False;self.pending=None;self.using_session=False
        self.active={'output':str(output),'runtime':runtime,'snapshot':{'denoising':settings},'generation':self.generation}
        self.image_path=Path(output);self.original_published=True;self.current_base=Path(self.directory.name)/uuid.uuid4().hex
        self.post_jobs=denoising.jobs(runtime,self.image_path,self.current_base,engine,guides,denoising.settings(settings)['detail'],alpha,through_glass(output));self.denoise_result=self.post_jobs[-1][2]
        self.progress_state=Progress();self.progress_timer.start()
        env=QtCore.QProcessEnvironment()
        for key,value in native.environment(runtime).items():env.insert(key,value)
        self.process.setProcessEnvironment(env);self._next_post()

    def settle(self):
        """Stop a preview as though it had come to its end: what is rendered so far is the finished picture, sent
        whole and reported as finished, so that what follows a render (the denoiser among it) follows this too.
        Returns whether that could be asked for; where it could not, stop() is what there is."""
        if self.closed or self.canceled or not self.active or self.active.get('output') or not getattr(self,'using_moonlightipr',False):
            return False
        if not self.moonlightipr.finish():
            return False
        self.pending = None
        return True

    def moonlightipr_hold(self):
        """The mouse pressed while MoonLightIPR samples a preview: it stops where it stands (a drag goes no further
        than the first samples of each of its steps). Returns whether a render was held."""
        if self.closed or self.canceled or not self.active or self.active.get('output') or not getattr(self,'using_moonlightipr',False):
            return False
        return self.moonlightipr.hold()

    def moonlightipr_resume(self):
        """The mouse let go having moved nothing: the preview held is sampled on from where it stopped. Not one held at
        its first samples (Hold at first samples): Alt-click takes that up (moonlightipr_refine), not any click."""
        if self.closed or self.canceled or not self.active or not getattr(self,'using_moonlightipr',False):
            return False
        if self.moonlightipr_first_held():
            return False
        return self.moonlightipr.resume()

    def keep_progress(self):
        """Before a MoonRay preview is stopped: have MoonRay, kept loaded, hand over the beauty and the denoiser's
        two guides as they stand, so that a render stopped part way is kept and can be denoised. Returns whether
        that is under way; `kept` then tells how it went, with the render stopped."""
        if (self.closed or self.canceled or not self.active or self.active.get('output') or getattr(self,'using_moonlightipr',False)
                or not getattr(self,'using_session',False) or self.active['snapshot'].get('_ipr') or getattr(self,'phase','')!='render'
                or not (getattr(self,'denoise_guides',None) or (getattr(self,'pass_xpu2',False) and getattr(self,'safe_files',None)))
                or getattr(self,'gather',None) is not None or self.buffers.progressive is None):
            return False
        # Each is taken five times over, and the middle value of the last three used for each pixel. A pixel MoonRay
        # is adding to as its picture is taken is caught part way, too dark, and the denoiser would smear it into a
        # mark. MoonRay holds such a pixel at what it last showed, but the first picture of a buffer has nothing
        # earlier to hold it at, and the second may hold it at the first: so those two are let go by. The beauty is
        # asked for last, so as to be the newest.
        from .persistent import holds,drains
        from .native import drain_tiles
        # A MoonRay Source Override (Preferences): off, the render is stopped as MoonRay's own stop does, below.
        if drain_tiles() and drains(self.active['runtime']) and self.session.drain():
            # A MoonRay that can finish with what it has in hand does so: the tiles its workers are on are rendered
            # to the end, with the light of their samples, and the frame ends as a finished one, every buffer of
            # it written. Nothing is left dark or coarse, and what follows is what follows any finished render.
            self.pending=None;self.passes=[];self.draining=True
            return True
        # The pictures asked for below are the render's own: a film XPU2's realtime makes of them is put away until they are in.
        if getattr(self,'film_key',''):self._film_looked('');self.session.look_through('')
        # The guides, with the fur matte and the flakes' light where this render makes them (Keep Fine Detail, Keep
        # Metallic Flakes), and the beauty last.
        views=['denoise_albedo','denoise_normal']+['denoise_'+key for key in ('fine','flakes') if key in (self.denoise_guides or {})]+['beauty']
        # And, after the beauty, its Alpha and Environment background where the render makes them: the picture kept is
        # then saved with its alpha as a finished one is (Save Image's PNG, Export AOVs). Kept with only the beauty and
        # the guides, a MoonRay XPU render stopped part way (by hand, or by Smart Render) had no alpha to save, where
        # XPU2, which finishes its frame, had (the user, 2026-12-21: "xpu moonray didn't save alpha but switched to xpu2
        # and the dialogue popped up"). Not waited for: what came of the rest is kept without them (_gathered).
        extra=[key for key in ('alpha','environment_background') if key in (getattr(self,'preview_files',None) or {})]
        views+=extra
        self.gather=gather={'want':[view for view in views for _ in range(5)],'got':{},'needed':set(views)-set(extra)}
        self.pending=None
        if holds(self.active['runtime']):
            # A MoonRay that can hand over several views at one asking hands each over once, with no waiting on the
            # host between them. Three rounds of them, for the middle to be taken, took twice as long and left the
            # denoised picture no cleaner.
            gather['want']=list(views);gather['held']=True
            if self.session.hold(gather['want']):
                QtCore.QTimer.singleShot(12000,lambda:self._gathered(gather,False))
                return True
            gather['want']=[view for view in views for _ in range(5)];gather['held']=False
        self.session.select_view(gather['want'][0])
        QtCore.QTimer.singleShot(12000,lambda:self._gathered(gather,False))
        return True

    def _gathered(self,gather,whole):
        if getattr(self,'gather',None) is not gather:return
        self.gather=None
        done=False
        # Out of time with the beauty and the guides all in, only the alpha or the Environment background still to
        # come: kept without them, as before they were asked for.
        if not whole and gather.get('needed') and gather['needed']<=set(gather['got']):whole=True
        if whole and not self.closed and not self.canceled and self.active:
            done=self.buffers.keep({key:taken[-3:] for key,taken in gather['got'].items()},self.active['runtime'],self.active['snapshot'],self.backend_status)
        self.session.select_view('beauty')
        if not self.closed:
            # The views handed over, the process kept for the next preview (Session.pause).
            self.stop(keep=True)
            if getattr(self,'pass_xpu2',False) and self._filtering(self.buffers.key):self._select_view(self.buffers.key)
            self.kept.emit(done)

    def keep_wait(self):
        """How long a stop that keeps the picture (keep_progress) is waited for before the render is ended outright, in
        milliseconds. XPU2 paused under Safe Denoising first finishes the work in hand and lets a save under way finish,
        then saves where it stands: every checkpoint file and where its generations stood. Two balls at 1280 x 720 with
        28 outputs took 17 seconds (14 of them the work in hand, on the processor's workers), past the 16 given to any
        stop: the render was ended with its save half written, nothing kept to continue. Given two minutes, or on a big
        picture with many outputs what three saves take, at about a quarter of a second a file and million pixels
        (denoising.safe_minutes), and 30 seconds more."""
        if not (self.active and getattr(self,'pass_xpu2',False) and getattr(self,'safe_files',None)):return 16000
        pixels=int(self.active.get('width') or 0)*int(self.active.get('height') or 0)
        return int(1000*max(120,30+3*.25*len(self.safe_files)*pixels/1e6))

    def settle_moonray(self):
        """Stop MoonRay where it stands and finish with the picture it last saved, where safe denoising had it save
        one. Returns whether that is under way: the render then ends as any other does, or reports stopped if
        nothing had been saved yet."""
        loaded=getattr(self,'using_session',False)
        # XPU2 is stopped by draining instead (keep_progress): it saves where it stands first, its picture the whole of it.
        if self.active and getattr(self,'pass_xpu2',False):return False
        if (self.closed or self.canceled or not self.active or getattr(self,'using_moonlightipr',False)
                or not getattr(self,'safe_files',None) or getattr(self,'phase','')!='render'
                or not (self.session.running() if loaded else self.process.state()!=QtCore.QProcess.NotRunning)):
            return False
        # The MoonRay kept loaded can hand over its picture as it stands: before its first save, that is what is
        # kept, in place of nothing.
        if loaded and not getattr(self,'safe_whole',False) and not getattr(self,'safe_written',None):return False
        self.stopped_at=time.monotonic()
        self.settling=True;self.pending=None;self.watchdog.stop()
        # MoonRay may be part way through saving, and a file cut short is no picture. Between saves, with a whole
        # save made, it is ended at once and that save is the render. Part way through one, or before the first,
        # it is ended the moment the save is whole; or after a wait, should that not come.
        self.settle_wanted=set()
        # The wait is for this stop alone: a later one is not cut short by it.
        self.settle_serial=serial=getattr(self,'settle_serial',0)+1
        between=getattr(self,'safe_whole',False) and not getattr(self,'safe_written',None)
        QtCore.QTimer.singleShot(0 if between else 20000,lambda:self._settle_now() if self.settle_serial==serial else None)
        return True

    def _settle_now(self):
        if getattr(self,'settling',False) and getattr(self,'settle_wanted',None) is not None:
            self.settle_wanted=None
            if getattr(self,'using_session',False):
                # The MoonRay kept loaded is ended, and what it last saved is finished with as its render.
                # Not from within the reading of its own output, which is where the last save is heard of.
                def ended():
                    if self.closed or not getattr(self,'settling',False):return
                    self.session.stop()
                    self.session.process.waitForFinished(3000)
                    self._exited(1,QtCore.QProcess.CrashExit)
                QtCore.QTimer.singleShot(0,ended)
            elif self.process.state()!=QtCore.QProcess.NotRunning:self.process.kill()

    def _safe_key(self,path):
        """What a file of a render is, apart from which render it is of: the end of its name."""
        name=Path(path).name;base=self.current_base.name
        return name[len(base):] if name.startswith(base) else name

    def _promote_safe(self):
        """Put the pictures MoonRay last saved where its finished files would be, and keep them aside for the
        render to be taken up again from. False if any is missing."""
        import os
        from .sequence_plan import valid_exr
        pairs=[(path,Path(denoising.safe_name(path))) for path in self.safe_files]
        if not pairs or not all(valid_exr(saved) for _,saved in pairs):return False
        try:
            kept={}
            if not self.active.get('output'):
                if getattr(self,'resume_directory',None) is None:self.resume_directory=tempfile.TemporaryDirectory(prefix='MoonRayResume-')
                stamp=uuid.uuid4().hex[:8]
                for path,saved in pairs:
                    aside=Path(self.resume_directory.name)/(stamp+self._safe_key(path))
                    shutil.copyfile(str(saved),str(aside));kept[self._safe_key(path)]=str(aside)
            for path,saved in pairs:os.replace(str(saved),str(path))
        except OSError:return False
        # What was kept before is let go of, now that there is something newer.
        for old in (getattr(self,'resumable',None) or {}).values():
            try:Path(old).unlink()
            except OSError:pass
        self.resumable=kept or None
        return True

    def _keep_xpu2_saves(self):
        """What XPU2 saved of a render paused under Safe Denoising, kept aside as MoonRay's saves are (_promote_safe):
        each checkpoint file, and the .xpu2resume beside the one that has it. Left where XPU2 wrote them, they went
        with the render's other files once the next render was under way (_persistent_applied), before XPU2 had read
        them, and Continue rendered from the start. Returns the kept files by what each is (_safe_key), or None where
        a file is missing or XPU2 saved no .xpu2resume."""
        saved={self._safe_key(path):Path(denoising.safe_name(path)) for path in self.safe_files}
        if not saved or not all(path.is_file() for path in saved.values()):return None
        if not any(Path(str(path)+'.xpu2resume').is_file() for path in saved.values()):return None
        try:
            if getattr(self,'resume_directory',None) is None:self.resume_directory=tempfile.TemporaryDirectory(prefix='MoonRayResume-')
            stamp=uuid.uuid4().hex[:8];kept={}
            for key,path in saved.items():
                aside=Path(self.resume_directory.name)/(stamp+key)
                shutil.copyfile(str(path),str(aside))
                # XPU2 finds where its generations stood beside the file it is told to resume from (resume_file_name).
                resume=Path(str(path)+'.xpu2resume')
                if resume.is_file():shutil.copyfile(str(resume),str(aside)+'.xpu2resume')
                kept[key]=str(aside)
        except OSError:return None
        # What an earlier pause kept, which this render took up, is let go of now that there is something newer.
        for old in (getattr(self,'resumable_before',None) or {}).values():
            for path in (Path(old),Path(old+'.xpu2resume')):
                try:path.unlink()
                except OSError:pass
        self.resumable_before=None
        return kept

    def stop(self, keep=False, quiet=False):
        """keep: a preview stopped by hand (Stop, RT off, a render kept as it stands): MoonRay or XPU2 is kept loaded and
        idle, its scene and GPU structures held for the next preview (Session.pause), where Keep MoonRay loaded between
        previews is on; else, and for a failure or a stall, it is ended as before. MoonLightIPR pauses either way.
        quiet: nothing said on the status line (end_all: the window says what it needs to)."""
        self.settling=False;self.settle_wanted=None;self.gather=None
        self._progress_end(False)
        self.watchdog.stop()
        self.pending = None
        from .preferences import Preferences
        if not (keep and Preferences().get('persistent_preview') and self.session.pause()):
            self.session.stop()
        self.moonlightipr.stop()
        self.canceled = True
        if self.process.state() != QtCore.QProcess.NotRunning:
            self.process.kill()
        if not quiet:self.status.emit('Stopped')

    def kit_note(self, text):
        """An event of the kit's own (a safeguard that stepped in), in the Render Log and the MoonRay Terminal: written
        into the log shown now, and held for the next render's, whose start clears the log (the user, 2026-12-15: "add
        the diagnostic so that when it triggers it'll fire the event in the render log"). Report a Problem sends both."""
        from . import terminal
        terminal.note('Preview', text)
        line = 'MoonRay for Modo: ' + text + '\n'
        # At the head of the log shown now, which its trimming keeps (_logged): XPU2 writes 64 KB of the log in
        # seconds, and a note at its top was gone before the render ended.
        log, head = getattr(self, 'log', ''), getattr(self, '_kit_head', '')
        if not log.startswith(head):
            head = ''
        self._kit_head = head + line
        self.log = self._kit_head + log[len(head):]
        self._notes_held = (getattr(self, '_notes_held', []) + [line])[-20:]

    def _logged(self, text):
        """The renderer's words added to the log, its last 64 KB kept after the kit's notes at its head (kit_note)."""
        head = getattr(self, '_kit_head', '')
        if not self.log.startswith(head):
            head = self._kit_head = ''
        self.log = head + (self.log[len(head):] + text)[-65536:]

    def _held_notes(self):
        """The kit's notes made since the last render began (kit_note), to begin the next render's log with."""
        held, self._notes_held = getattr(self, '_notes_held', []), []
        # And the environment's safeguard, as the scene was written (environments._guarded).
        try:
            from . import environments, terminal
            for text in environments.take_events():
                terminal.note('Preview', text)
                held.append('MoonRay for Modo: ' + text + '\n')
        except Exception:
            pass
        # The head of the next render's log, kept there as its log is trimmed (_logged).
        self._kit_head = ''.join(held)
        return self._kit_head

    def running_processes(self):
        """The processes of this renderer running now, by name: the MoonRay or XPU2 kept loaded, MoonLightIPR, and a
        render (or denoise) of its own."""
        names=[]
        if self.session.running():names.append(self.session.engine_name())
        if self.moonlightipr.running():names.append('MoonLightIPR')
        if self.process.state()!=QtCore.QProcess.NotRunning:names.append('MoonRay')
        return names

    def end_all(self):
        """Every process of this renderer ended at once, killed rather than asked to quit, what it was rendering
        stopped where it stands (the picture shown so far stays): another scene is current in Modo (_scene_switched),
        or the scene closed (Panel._scene_closed). Returns the names of those that were running. XPU2's and Rhea's
        caches on disk are written to a part file renamed into place (cpu_scene.h, rhea_cache.h): a kill loses at most
        the one being written, and never leaves half of one."""
        names=self.running_processes()
        self.live_filters.end();self.buffers.compositor.end()
        if not names:return []
        # Nothing is said on the status line (the user, 2026-12-22: "keep the status session indications silent, it's
        # too verbose"): a render under way is stopped where it stands, and one kept loaded and idle simply ended.
        if self.pending is not None or self.progress_timer.isActive() or self.process.state()!=QtCore.QProcess.NotRunning:
            self.stop(quiet=True)
        else:
            self.session.stop()
        self.moonlightipr.end_now()
        return names

    def _look_at_scene(self):
        """Twice a second, while a process of this renderer runs: is the scene open in Modo the one it was given?"""
        if self.closed or not self.running_processes():return
        try:
            from .host import command_running
            if command_running():return   # a scene being opened is looked at once it is open
            from . import scene_watch
            self._scene_switched(*scene_watch.current())
        except Exception:
            pass

    def _scene_switched(self,now,name=''):
        """Another scene is current in Modo than the one this renderer's processes were given (one opened, made, or
        switched to among those open; told apart by scene_watch.identity, not by name): every process is ended now
        (end_all), so that none still holds the last scene on the graphics card while the next is rendered (the user,
        2026-12-22: "if the user changes scenes, any session process should get killed", "this is to mitigate gpu
        issues"). A render to files goes on, its scene looked at again once it is done. Said in one line of the Render
        Log, not on the status line (the user: "keep the status session indications silent"), and told the window
        (scene_left)."""
        if now is None:return
        if self.scene is None or now==self.scene:
            self.scene,self.scene_name=now,name;return
        if self.output_busy() or self.output_elsewhere():return
        last=self.scene_name
        self.scene,self.scene_name=now,name
        self.__dict__.pop('known_moves',None)
        ended=self.end_all()
        if not ended:return
        words=' and '.join(ended)
        self.kit_note('Safeguard: another scene is current (%s, after %s): %s ended.'%(name or 'unnamed',last or 'unnamed',words))
        self.scene_left.emit(words)

    def _clear_to_start(self,starting):
        """Whether starting (the session or MoonLightIPR) may start its process now: not while the other is still
        running, on the graphics card beside it (the user, 2026-12-22: "make sessions not overlap"). The other, told to
        quit as this one was chosen (submit) or still going, is ended outright here, and starting tries again a tenth of
        a second later (its _launch); not gone in WAIT_FOR_END seconds, starting starts all the same, and the Render Log
        says so."""
        others=[other for other in (self.session,self.moonlightipr) if other is not starting and other.running()]
        if not others:
            self._start_waits.pop(id(starting),None);return True
        for other in others:other.end_now()
        since=self._start_waits.setdefault(id(starting),time.monotonic())
        if time.monotonic()-since<WAIT_FOR_END:return False
        self._start_waits.pop(id(starting),None)
        names=' and '.join('MoonLightIPR' if other is self.moonlightipr else other.engine_name() for other in others)
        self.kit_note('Safeguard: %s still ran %d s after it was ended; the next renderer starts beside it.'%(names,int(WAIT_FOR_END)))
        return True

    def _begin_pending(self):
        if self.closed or not self.pending:
            return
        if getattr(self, 'writer', None) is not None:
            # A scene is being written for the render this one replaces: this one begins when that is done with. (A drag's step is
            # sent first, and the newest goes on from it: each given up for the next, none was seen while the hand moved in a
            # scene that takes longer to write than a step to come.)
            if not (self.pending['snapshot'].get('_xpu2_drag') and self.writer.context and self.writer.context[1].get('_xpu2_drag')):
                self.writer.abandoned = True
            return
        self.active, self.pending = self.pending, None
        self.film_late = False
        # (MoonLightIPR writes nothing there: not looked through at each step of a drag it follows.)
        if not self.session.running() and not (getattr(self,'using_moonlightipr',False) and self.active['moonlightipr']):
            for path in Path(self.directory.name).iterdir():
                if path.is_file():path.unlink()
        self.canceled = False
        self.draining = False
        # Whether XPU2 renders it is known once its pass begins (_begin_pass).
        self.pass_xpu2 = False
        self.progress_state=Progress()
        self.progress_timer.start()
        # Smart Render watches a MoonRay preview's picture as it comes on (not one that follows the scene, nor an
        # output, nor MoonLightIPR's, nor MoonRay LS's (_ipr), nor RT's (_realtime): the user, 2026-12-21, "smart
        # render/safe denoise should not apply to RT XPU moonray and moonray LS").
        self.smart=None
        try:
            level=denoising.settings(self.active['snapshot'].get('denoising',{}))['smart']
            # Not while XPU2 renders the preview: Smart Render is MoonRay's.
            if level!='off' and not self.active['output'] and not self.active['moonlightipr'] and not self.active.get('linear_preview') and not self.active['snapshot'].get('_ipr') \
                    and not self.active['snapshot'].get('_realtime') \
                    and not native.xpu2_renders(self.active['snapshot'].get('execution_mode','auto')):
                from .smart_render import Watch
                self.smart=Watch(level,time.monotonic)
        except (ValueError,KeyError) as exc:
            self.status.emit('Smart Render is not applied: %s'%exc)
        was=getattr(self,'using_moonlightipr',False)
        self.using_moonlightipr=self.active['moonlightipr']
        if self.using_moonlightipr:
            self._begin_moonlightipr();return
        # The film MoonLightIPR made of its pictures is not this renderer's.
        if was and getattr(self,'film_key',''):self._film_looked('')
        target = int(self.active['samples'])
        adaptive=options.render_values(self.active['snapshot'].get('render_settings',{}))['sampling_mode']==2
        # One render, as MoonRay's own command makes it: no quick passes in front of it, each begun from nothing. MoonRay
        # itself goes over the picture coarse to fine under adaptive sampling, and tile by tile under uniform.
        self.passes = [target]
        # The estimate of the time left is of the whole render: it is told what passes there are, by their samples.
        self.progress_state.plan([side*side for side in self.passes],adaptive)
        self.log = self._held_notes()
        self.bucket_partial = ''
        self._begin_pass(self.active['generation'])

    def _begin_moonlightipr(self):
        """Hand the snapshot to the GPU preview; it accumulates and publishes frames itself."""
        request=self.active
        self.passes=[];self.log=self._held_notes();self.bucket_partial='';self.backend_log=''
        self.phase='render';self.using_session=False;self.gpu_error=False
        self.original_published=False;self.post_jobs=[];self.denoise_result=None
        # With the graphics card it runs on, where the machine says which.
        card=native._gpu()
        self.backend_status='MoonLightIPR active (%s, approximate)'%card if card else MOONLIGHTIPR_STATUS
        self.moonlightipr_frame=None
        self._progress_tick()
        directory=moonlightipr_directory(request['runtime'])
        if not moonlightipr_supported(directory):
            self.failed.emit('This runtime has no MoonLightIPR GPU preview (expected in '+str(directory)+'). Choose MoonRay as the preview engine.');return
        # While its GPU program compiles (_moonlightipr_compiling), the line keeps saying so: a render handed over again
        # meanwhile waits behind the same compile, and "Rendering" between the compile's ticks made the two take turns
        # (the user's video, 2026-12-12). "Rendering" comes once the compile is done.
        if getattr(self,'moonlightipr_compile',None) is not None:self._moonlightipr_compile_status()
        else:self.status.emit('Rendering · '+self.backend_status)
        self.moonlightipr_serial+=1
        # MoonLightIPR denoises when its denoised beauty, or a display filter over it, was the buffer chosen as the render
        # was asked for, and then has both pictures: the denoised one and the beauty as it is rendered. Which is shown is
        # the buffer chosen.
        from .entities import over_denoised
        self.moonlightipr_denoises=bool(getattr(self,'moonlightipr_wanted',False)) or over_denoised(self.buffers.key)
        # Kept for the label beside the picture, which says how many samples a pixel it gathers.
        once=getattr(self,'moonlightipr_once',None)
        # A step of a drag: its first samples alone (DRAG_SAMPLES), flat out, the picture then held until the next step.
        drag=bool(request['snapshot'].get('_drag'))
        self.moonlightipr_gathering=DRAG_SAMPLES if drag else (getattr(self,'moonlightipr_samples',None) or once
                                     or getattr(self,'moonlightipr_preview_samples',None) or MOONLIGHTIPR_SAMPLES)
        # A Render (realtime off) gathers all its samples, flat out: neither paced nor stopped once clean.
        # And has each image at its full size, where realtime's are fitted to 1024 (moonlightipr_materials).
        if drag:snapshot=dict(request['snapshot'],_flat_out=True)
        else:snapshot=dict(request['snapshot'],_flat_out=True,_full_textures=True) if once and not getattr(self,'moonlightipr_samples',None) else request['snapshot']
        # (A region is realtime's: a render of one has it in its camera.)
        self.moonlightipr.region(self.__dict__.get('region_now') if snapshot.get('_following') else None)
        self.moonlightipr.submit(snapshot,directory,request['width'],request['height'],request['environment'],self.moonlightipr_serial,self.moonlightipr_gathering,
                                 denoise=self.moonlightipr_denoises,runtime=request['runtime'])
        # The picture sent: the denoised one where the list names Denoised Beauty (moonlightipr_wanted, said by the panel
        # once its list is settled for this render), else the beauty; an AOV chosen is sent in its place. Not by the
        # buffer chosen here, which is the beauty for both, the denoised picture coming under the beauty's name.
        if not self._moonlightipr_look(self.buffers.key):
            self.moonlightipr.view(self.moonlightipr_denoises or self.buffers.key not in ('beauty', 'denoised_beauty'))
            # And gathers the AOV looked at, where it is one of its own.
            from .moonlightipr_aovs import kind
            self.moonlightipr.aov(kind(self.buffers.key),self.buffers.key)
        # A scene read with the shutter's ends for the motion vectors, motion blur off: held at the frame's own moment
        # of the shutter (its ends are frames before and after it), the motion kept for the vectors.
        steps=request['snapshot'].get('motion_steps') or []
        held=len(steps)==2 and not getattr(self,'moonlightipr_blur',False) and not getattr(self,'moonlightipr_samples',None)
        moment=(-float(steps[0])/(float(steps[1])-float(steps[0]))) if held and float(steps[1])>float(steps[0]) else 0.5
        self.moonlightipr.vectors(held,min(1.0,max(0.0,moment)))

    def _filtering(self,key):
        """Whether a buffer is a display filter's picture, as the render has it or over the denoised beauty."""
        from .entities import filter_buffer
        return filter_buffer(key) is not None

    def _moonlightipr_film(self,key):
        """What MoonLightIPR's session is told of the film a buffer holds, which it then makes of its pictures itself
        (Session.film); '' where that is no film, or not the session's to make: one built before it could (shows_film), or one
        let go of, with its pictures."""
        session=self.moonlightipr
        if not self.active or not self._filtering(key) or not (session.latest or (session.running() and not session.stopping)):return ''
        if not moonlightipr_shows_film((session.latest or {}).get('directory') or session.directory):return ''
        return self._film_told(key)

    def _moonlightipr_look(self,key,again=False,drawn=True):
        """The buffer now looked at, where it is a display filter's: MoonLightIPR sends the picture it is made from, the
        denoised one for the filter over the denoised beauty (entities.over_denoised: the film's grain goes over the
        denoised picture, as MoonRay's does), and that goes through the filter (live_filters); a dwVintageFilter's film the
        session makes itself, as it sends it (_moonlightipr_film). again: where it was another buffer before, the picture
        there is goes through it now (not at each edit, which says again what is looked at). drawn: False has a film of the
        session's come in numbers alone, at once (Export AOVs). Returns whether it was a filter's."""
        film,before=self._moonlightipr_film(key),getattr(self,'film_key','')
        if film or before:self._film_looked(film.split(' ')[0])
        from .entities import over_denoised
        denoised=over_denoised(key)
        if film:
            self.live_filters.choose(None)
            self.moonlightipr.view(denoised);self.moonlightipr.aov(0,'')
            self.moonlightipr.film(film if drawn else film.split(' table=')[0])
            return True
        self.moonlightipr.film('')
        if not self._filtering(key) or not self.active:
            self.live_filters.choose(None)
            return False
        # (Not for a film the session was making until now: it has been let go of, and what it made is there.)
        again=again and key not in (self.live_filters.key,before)
        self.live_filters.choose(key,self.active['snapshot'],self.active['runtime'])
        self.moonlightipr.view(denoised)
        from .moonlightipr_aovs import kind
        picture=self.live_filters.begin()
        self.moonlightipr.aov(kind(picture),picture)
        if again:
            # From the beauty shown last, where there is one, at once: a render stopped has no other to send. Not from the
            # rendered one for the denoised, nor the other way about: both come under the beauty's name.
            held=(self.buffers.progressive_frames.get('beauty') or {}).get('linear',{}).get('beauty')
            if held and picture=='beauty' and getattr(self,'moonlightipr_beauty_denoised',None)==denoised:
                self.live_filters.take((self.moonlightipr_serial,'beauty')+tuple(held))
            self.moonlightipr.again()
        return True

    def _moonlightipr_making(self,key):
        """Whether MoonLightIPR is about to show this display filter's picture (live_filters): choosing one after its render had
        ended said "Selected output will be available after a preview...", which stood over the film shown a moment later."""
        return bool(self.using_moonlightipr and self.live_filters.key==key and not self.live_filters.refused) or self._film_made(key)

    def _film_told(self,key):
        """What the session developing its own pictures is told of the film a buffer holds (film_told.line); '' where it is
        no film a preview can make."""
        active=getattr(self,'active',None)
        # (A draft's lines are shown as they are drawn.)
        if not active or not self._filtering(key) or active['snapshot'].get('_draft'):return ''
        from . import film_told
        snapshot,runtime=active['snapshot'],active['runtime']
        try:
            if film_told.of(snapshot,key) is None:return ''
            shown=self.buffers._display_of(snapshot,key)
            self.film_srgb=shown!=self.buffers._display_of(snapshot)
            # Made at once for a film just chosen; for another exposure of the one looked at, only once that is left alone:
            # until then the film's numbers come, and are converted as any picture's are.
            table=self._display_table(shown,runtime,make=self.film_key!=key)
            if table is False:self.film_tables.start()
            else:self.film_tables.stop()
            return film_told.line(snapshot,key,table or None)
        except (KeyError,OSError,TypeError,ValueError):return ''

    def films_apart(self):
        """Whether the preview's render is made without the scene's films: none is among its outputs, and one that is looked at is
        developed by its session from the pictures it has (film_told). A film set otherwise is then no edit of the render's."""
        if self.closed or self.canceled or self.pending or not self.active or self.active.get('output') or getattr(self,'writer',None) is not None:return False
        if self._filtering(self.buffers.key) and not self._film_made(self.buffers.key):return False
        if self.using_moonlightipr:return self.moonlightipr.running() and not self.moonlightipr.stopping
        from .entities import FILTER_PREFIX
        return bool(self.using_session and self.session.running() and not any(key.startswith(FILTER_PREFIX) for key in getattr(self,'preview_files',None) or ()))

    def films_set(self):
        """The films of the scene shown (active) are set otherwise: the session is told of the one looked at."""
        if self._filtering(self.buffers.key):self._select_view(self.buffers.key)

    def _film_table_due(self):
        """The display has been left alone: the table for the film looked at made, and the session told of it."""
        if self.closed or not self.film_key or not getattr(self,'active',None):return
        try:self._display_table(self.buffers._display_of(self.active['snapshot'],self.film_key),self.active['runtime'])
        except (KeyError,TypeError,ValueError):return
        self._select_view(self.buffers.key)

    def _film_looked(self,key):
        """The session makes this film of its pictures from now on, named by its buffer ('': none)."""
        # What is on screen was drawn by the session, which draws what is now looked at in its turn. Not one that is gone: then
        # what is held of the buffer is shown. Nor may one stopped have anything to draw; what it has comes after that.
        session=self.moonlightipr if self.using_moonlightipr else self.session
        if self.canceled or not session.running():self.buffers.ready_shown=False
        if key!=self.film_key:self.film_key,self.film_beauty,self.film_late=key,None,self.canceled

    def _film_made(self,key):
        """Whether a buffer is the film the session makes: over the beauty or the denoised one, whichever that is. XPU2's
        realtime picture is the clean one for both; and one over the denoised beauty is looked for as the filter's own
        until it has come (buffer_cache._start)."""
        from .entities import filter_buffer
        film=getattr(self,'film_key','')
        return bool(film) and filter_buffer(key)==filter_buffer(film)

    def _film_shown(self,snapshot):
        """The film's picture came drawn, ready to be shown (display8_film): it is what is on screen from now on."""
        self.buffers.displayed=dict(key=self.film_key,film=self.film_srgb,files={},linear={},snapshot=snapshot,runtime=self.active['runtime'],
                                    backend=self.backend_status)

    def _film_beside(self,serial,key,width,height,pixels):
        """What is kept beside a picture that came as numbers, while the session makes a film: beside the film's, the picture it
        was made from, which came just before it. None for that one, which is only kept: shown, it would have had the film
        there was before it shown again."""
        if key=='beauty':
            self.film_beauty=(serial,width,height,pixels);return None
        held=self.film_beauty
        return {'beauty':held[1:]} if key==self.film_key and held and held[:3]==(serial,width,height) else {}

    def _display_table(self,display,runtime,make=True):
        """The table a session draws pictures through (display_table) for this way of showing them, or None: looked up once
        for each display and runtime, not at each step of a drag (5 ms a step: the processor's command and its files read
        again). make: False has one not looked up yet left so (False)."""
        import json
        from .display_table import table
        from .moonlightipr_materials import cache_folder
        key=(json.dumps(display,sort_keys=True,default=str),str(runtime))
        known=self.__dict__.setdefault('_display_tables',{})
        if key not in known:
            if not make:return False
            if len(known)>=8:known.clear()
            known[key]=table(display,runtime,cache_folder())
        return known[key]

    def _moonlightipr_filtered(self,packet):
        """A display filter's picture (live_filters), shown as MoonLightIPR's own are, the beauty it was made from kept with
        it: what choosing Beauty shows at once, and Export AOVs writes."""
        if not self._moonlightipr_shown(packet):return
        self.moonlightipr_frame=packet
        self._moonlightipr_flush()

    def _moonlightipr_said(self,warnings):
        self._moonlightipr_warnings=list(warnings)
        self.notices.emit(list(warnings))

    def _moonlightipr_filter_said(self,text):
        """Why a display filter shows the beauty, among the scene's notices."""
        said=getattr(self,'_moonlightipr_warnings',[])
        self.status.emit(text)
        if not any(text==held for held in said):self.notices.emit(list(said)+[text])

    def _moonlightipr_shown(self,packet):
        """Whether a frame is for showing: of the scene last asked for or, while newer edits wait their turn (a drag), of
        one before it, never older than one already shown. Stopped, the one shown last alone, through a film chosen since,
        or as it was before the film that is put away."""
        newest=getattr(self,'moonlightipr_newest',0)
        if self.canceled and not (packet[0]==newest and (getattr(self,'film_key','') or getattr(self,'film_late',False))):return False
        return not self.closed and self.using_moonlightipr and newest<=packet[0]<=self.moonlightipr_serial

    def _moonlightipr_display_table(self,snapshot,shown,xpu2=None):
        """The display table MoonLightIPR, or XPU2 RT (xpu2: the runtime), draws a followed drag's pictures through
        (display_table), for the display as the preview converts its pictures: made once for each display setting."""
        try:
            display=dict(shown,working_space=snapshot.get('asset_settings',{}).get('working_space','rec709'))
            if display['working_space']=='acescg' and display.get('view')=='ocio' and display.get('source')=='Linear Rec.709 (sRGB)':display['source']='ACEScg'
            runtime=xpu2 or (self.active['runtime'] if getattr(self,'active',None) else None)
            if runtime is None or (self.moonlightipr is None and not xpu2):return
            made=self._display_table(display,runtime)
            # None while a display filter is looked at: a drag's steps then come as numbers, for the filter, not drawn.
            ready='' if self._filtering(self.buffers.key) else str(made) if made else None
            if xpu2:self.session.show_through(ready)
            else:self.moonlightipr.display_table=ready
        except Exception:pass

    def _moonlightipr_memory(self,packet):
        if not self._moonlightipr_shown(packet):return
        self._picture_seen(('moonlightipr',packet[0]),packet[2],packet[3])
        film=getattr(self,'film_key','')
        if packet[1].startswith('display8_'):
            # A drag's step sent ready to draw (display_table), or any picture with a film the session makes (_moonlightipr_film):
            # shown at once, not converted. Not one of either kind that was on its way as the other was chosen.
            if (packet[1]=='display8_film')!=bool(film):return
            self.moonlightipr_frame=None;self.moonlightipr_newest=packet[0]
            if film:self._film_shown(self.active['snapshot'])
            self.buffers.show_ready(packet[2],packet[3],packet[4])
            self.frames_shown=getattr(self,'frames_shown',0)+1
            if film:self._moonlightipr_hold_first(packet[0])
            return
        if packet[1]=='beauty':self.moonlightipr_beauty_denoised=bool(getattr(self.moonlightipr,'denoised_view',True))
        if film:
            # The picture's own numbers, kept until the film's come (_film_beside).
            beside=self._film_beside(*packet)
            if beside is None:return
            packet=tuple(packet)+(beside,)
        if film or not self.live_filters.take(packet):
            self.moonlightipr_frame=packet
            self._moonlightipr_flush()
        self._moonlightipr_hold_first(packet[0])

    def _moonlightipr_hold_first(self,serial):
        """Preview Preferences > Hold at first samples (moonlightipr/hold_first; the user, 2026-12-15: "when let go the
        renderer doesn't continue accumulating pixel samples, it freezes at its lowest pixel sample, but when the user
        alt-click, the renderer will start accumulating"): a realtime picture (not Render's, not a drag's step) held at
        its first frame, until moonlightipr_refine."""
        # Once a picture: refined by Alt-click, its next frames are not held again (moonlightipr_first_seen).
        if (not getattr(self,'moonlightipr_hold_wanted',False) or serial!=self.moonlightipr_serial
                or getattr(self,'moonlightipr_first_seen',None)==serial or getattr(self,'moonlightipr_once',None) is not None
                or getattr(self,'moonlightipr_gathering',None)==DRAG_SAMPLES or not self.active or self.active.get('output')):
            return
        # Nor a picture begun just after an Alt-click (REFINE_KEEP): the click's own picture, made again by the detail
        # pass a second after an edit or by the click in the 3D view taken for a move, refines as the click asked; held,
        # the refine "tries to start but reverts back to hold at first sample" (the user, 2026-12-15).
        if time.monotonic()<getattr(self,'moonlightipr_refine_until',0.0):
            self.moonlightipr_first_seen=serial
            return
        if self.moonlightipr.hold():
            self.moonlightipr_first=self.moonlightipr_first_seen=serial
            self.status.emit('Held at its first samples · Alt-click the picture to refine it')

    def moonlightipr_refine(self):
        """Alt-click on the picture: a realtime picture held at its first samples (Hold at first samples) sampled on to
        the end. Returns whether one was."""
        if (self.closed or self.canceled or not getattr(self,'using_moonlightipr',False)
                or getattr(self,'moonlightipr_first',None)!=self.moonlightipr_serial):
            return False
        self.moonlightipr_first=None
        self.moonlightipr_refine_until=time.monotonic()+REFINE_KEEP
        if self.moonlightipr.resume():
            self.status.emit('Refining · '+self.backend_status)
            return True
        return False

    def moonlightipr_first_held(self):
        """Whether the picture now is held at its first samples (Hold at first samples), for Alt-click alone to take up."""
        return getattr(self,'moonlightipr_first',None)==getattr(self,'moonlightipr_serial',None) and getattr(self,'using_moonlightipr',False)

    def _moonlightipr_flush(self,*args):
        """Show the newest frame once the display is free, so the final one is never dropped."""
        packet=self.moonlightipr_frame
        if packet is None or not self._moonlightipr_shown(packet):return
        if self.buffers.busy():return # retried when the conversion in flight reports back
        self.moonlightipr_frame=None
        serial,key,width,height,pixels=packet[:5]
        self.moonlightipr_newest=serial
        try:
            self.buffers.publish_memory(key,width,height,pixels,self.active['runtime'],self.active['snapshot'],self.backend_status,
                                        beside=packet[5] if len(packet)>5 else None)
            self.frames_shown=getattr(self,'frames_shown',0)+1
        except (ValueError,OSError) as exc:self.status.emit('Progressive display skipped: '+str(exc))

    def _moonlightipr_compiling(self,compiling):
        """MoonLightIPR's kernel for this kind of scene is not in OptiX's cache (the first preview of it after an install):
        compiling it keeps the preview waiting, so the status line says so, and for how long, until it is done."""
        if compiling:
            self.moonlightipr_compile=time.monotonic();self.moonlightipr_compile_tick.start();self._moonlightipr_compile_status()
            return
        self.moonlightipr_compile=None;self.moonlightipr_compile_tick.stop();self._moonlightipr_under_way()
        if self.using_moonlightipr and not self.closed and not self.canceled:self.status.emit('Rendering · '+self.backend_status)

    def _moonlightipr_under_way(self,serial=None):
        """MoonLightIPR has this scene on the card, or has compiled what it needed first (None): it renders from now on (took)."""
        state=self.progress_state
        if state and self.using_moonlightipr and (serial is None or serial==self.moonlightipr_serial):state.under_way=state.clock()

    def _moonlightipr_compile_status(self):
        if self.moonlightipr_compile is None:return
        from .progress import duration
        self.status.emit('MoonLightIPR is compiling its GPU program for this kind of scene (first time only, a minute or two), %s so far; the preview starts when it is done'
                         %duration(time.monotonic()-self.moonlightipr_compile))

    def _moonlightipr_ready(self,serial):
        if self.closed or self.canceled or not self.using_moonlightipr or serial!=self.moonlightipr_serial:return
        self.live_filters.done(serial)
        self.finished.emit('')

    def _begin_pass(self, generation):
        if self.closed or self.canceled or self.active['generation'] != generation:
            return
        request = self.active
        self.sample_grid = self.passes.pop(0)
        self.current_base = Path(self.directory.name) / uuid.uuid4().hex
        scene = self.current_base.with_suffix('.rdla')
        self.image_path = self.current_base.with_suffix('.exr')
        self.phase = 'render'
        self.using_session=request['persistent']
        self.session_output=bool(self.using_session and request['output'])
        self.progress_state.reset_pass()
        self._progress_tick()
        self.original_published=False
        self.recovery=None
        self.post_jobs=[]
        self.denoise_result=None
        self.backend_log = ''
        self.gpu_error = False
        mode=request['snapshot'].get('execution_mode','auto')
        self.pool_warnings=0
        if self.cpu_fallback and mode!=self.fallback_mode:
            # The user has chosen a mode since: theirs is tried again.
            self.cpu_fallback=False
        if self.cpu_fallback and mode in ('auto','xpu'):
            mode='vectorized'
        # A Render Animation that asked for XPU2 by name (xpu2_output, 'chosen'): this session's, whatever renders the
        # preview (persistent.Session.xpu2_chosen), and in XPU2's mode whatever the execution mode says.
        named=bool(request.get('persistent') and request['output'] and request['snapshot'].get('_xpu2_output')=='chosen')
        self.session.output_xpu2=named
        if named and mode not in ('xpu','auto'):mode='auto'
        # Two things this build of MoonRay draws rightly in its scalar mode only.
        slow=scalar_only(request['snapshot'])
        self.moonray_mode=None
        # A scene seen through a dwVintageCamera whose glass the kit's XPU2 does not trace is written for MoonRay from the
        # start, which renders it in XPU2's place: the first was written for XPU2, with Rhea's outputs among MoonRay's, and
        # the whole scene loaded again for the next. And for XPU2 from the start once it is seen through another camera.
        from .entities import seen_through_vintage
        refused=xpu2_refusal(self.session,seen_through_vintage(request['snapshot']))
        xpu2_takes=bool(request.get('persistent') and mode in ('xpu','auto') and self.session.xpu2_chosen() and not refused)
        if mode!='scalar' and slow in (COOKIE,VDB_ITEM) and xpu2_takes:
            # XPU2 draws a cookie rightly: it renders the scene, and MoonRay, should XPU2 leave it the scene, does so in
            # scalar. Forced to scalar before, the cookie kept XPU2 out altogether and the preview crawled.
            self.moonray_mode='scalar'
        elif mode!='scalar' and slow:
            mode='scalar'
            request['snapshot'].setdefault('warnings',[]).append(slow+" is rendered in MoonRay's scalar mode, which is slower: its vector and GPU modes do not draw it rightly in this build.")
        self.backend_status={'auto':'Auto requested (XPU → Vector → Scalar)','xpu':'XPU requested','vectorized':'Vector requested','vector':'Vector requested','scalar':'Scalar requested'}[mode]
        self.buffer_key = 'beauty'
        self.buffer_path = self.current_base.with_suffix('.buffer.exr')
        snapshot = dict(request['snapshot'],preview_buffer=self.buffer_key,execution_mode=self.moonray_mode or mode)
        # XPU2 renders it where it is chosen, the mode is XPU or Auto and it has not left this
        # session to MoonRay.
        snapshot['_xpu2']=bool(request.get('persistent') and mode in ('xpu','auto') and self.session.xpu2_chosen() and not refused)
        # Held for this pass: its snapshot is this copy, not the request's (self.active), which never has the mark. Read
        # from the request, a stop under Safe Denoising never asked XPU2 to save, nor kept what it saved (keep_progress,
        # _exited), and Continue rendered from the start.
        self.pass_xpu2=snapshot['_xpu2']
        # The film looked at, which XPU2's realtime makes of its own pictures: told with this render's scene and settings, or put
        # away where another renders it, or it is no film of the scene now.
        if self.film_key or (self.pass_xpu2 and snapshot.get('_realtime') and self._filtering(self.buffers.key)):self._select_view(self.buffers.key)
        # Its text's meshes and materials keep their numbers while the scene is open, for the session to be told of what is new alone
        # (text_numbers, scene_delta.grown).
        if snapshot['_xpu2']:
            from . import scene_watch
            snapshot['_numbers']='scene %s'%scene_watch.identity()
        # XPU2 RT (Rhea): realtime that XPU2 renders with Rhea chosen takes Rhea's outputs (rdla.rhea_lines) in a file
        # of their own beside the preview's; anything else has none.
        snapshot.pop('_rhea_outputs',None)
        if snapshot['_xpu2'] and snapshot.get('_realtime') and not request['output'] and native.xpu2_rt_engine()=='rhea':
            snapshot['_rhea_outputs']=str(self.current_base.with_suffix('.rhea.exr'))
        native.told(snapshot,request['runtime'])
        # A render's alone: a scene written to be rendered elsewhere has its moving instances as any MoonRay reads them.
        snapshot['_paired_instance_motion']=native.pairs_instance_motion(request['runtime'])
        if not request['output'] and not request.get('linear_preview'):
            # Realtime renders the beauty and the buffer looked at (outputs.preview): asked with the buffer the request
            # names, not the beauty this render's own picture is read from, which left realtime with the beauty alone
            # whatever was chosen (PBR validity among them). A film XPU2 makes of its realtime pictures is made of the beauty:
            # the scene is the same with it and without.
            asked=dict(snapshot,preview_buffer='beauty' if self.film_key else request['snapshot'].get('preview_buffer','beauty'))
            self.preview_files={key:self.current_base.with_suffix('.'+key+'.exr') for key in outputs.preview(asked)}
            self.buffer_path=self.preview_files['beauty']
            snapshot['preview_buffer_files']={key:str(path) for key,path in self.preview_files.items()}
            snapshot.pop('preview_buffer_file',None)
        else:
            snapshot.pop('preview_buffer_file',None)
            snapshot.pop('preview_buffer_files',None)
        self.denoise_guides={}
        snapshot.pop('_denoise_guides',None)
        try:
            use_denoise=denoising.enabled(snapshot,bool(request['output']),request.get('linear_preview',False))
            looked=dict(snapshot,preview_buffer=request['snapshot'].get('preview_buffer','beauty'))
            if denoising.guides_required(looked,bool(request['output']),request.get('linear_preview',False)):
                # With fur, hair or curves in the scene, a third: how much of each pixel is those, so that the
                # denoised picture can keep them as they were rendered.
                fine=any(entry.get('kind')=='curves' for entry in snapshot.get('extra_geometry',[]))
                # Keep Metallic Flakes, with glitter in the scene: a fourth, the light its flakes reflect, which the
                # denoiser is given apart (denoising.flake_steps).
                flakes=denoising.keeps_flakes(snapshot)
                snapshot['_denoise_guides']={key:str(self.current_base.with_suffix('.denoise-'+key+'.exr')) for key in ('albedo','normal')+(('fine',) if fine else ())+(('flakes',) if flakes else ())}
                self.denoise_guides=snapshot['_denoise_guides']
            if use_denoise:
                if request['output'] and denoising.sidecar(request['output']).exists(): raise ValueError('Denoised output already exists: '+str(denoising.sidecar(request['output'])))
                self.post_jobs=denoising.jobs(request['runtime'],self.image_path if request['output'] else self.buffer_path,self.current_base,denoising.settings(snapshot['denoising'])['engine'],snapshot['_denoise_guides'],denoising.settings(snapshot['denoising'])['detail'],
                                            alpha=bool(request['output'] and 'alpha' in (snapshot.get('aovs') or [])),glass=denoising.through_glass(snapshot))
                self.denoise_result=self.post_jobs[-1][2]
                from . import entities
                if request['output'] and entities.display_filters(snapshot):
                    # A render saved to a file: its display filters' pictures made again over the denoised beauty, in
                    # the denoised file (denoised_filters). The preview's are made in its buffers, once the pass is kept.
                    from . import denoised_filters
                    self.post_jobs+=denoised_filters.saved_steps(request['runtime'],snapshot,request['width'],request['height'],self.denoise_result,
                                                                 rdla.filter_inputs_file(self.image_path),self.current_base,self.image_path)
                    self.denoise_result=self.post_jobs[-1][2]
            if mode=='xpu' and not native.supports_xpu(request['runtime']):
                raise ValueError('The selected runtime has no XPU GPU program/CUDA runtime. Choose the XPU runtime or CPU mode.')
            snapshot.pop('_deep_file',None);self.deep_path=None
            if request['output'] and (snapshot.get('deep') or {}).get('enabled'):
                if snapshot.get('_recovery') or (snapshot.get('recovery') or {}).get('enabled'):
                    snapshot.setdefault('warnings',[]).append('A deep EXR is not written while checkpoints are being saved; turn one of the two off.')
                else:
                    self.deep_path=self.current_base.with_suffix('.deep.exr');snapshot['_deep_file']=self.deep_path.as_posix()
            if request['output']:
                from .recovery import prepare as prepare_recovery
                self.recovery=snapshot['_recovery']=prepare_recovery(snapshot,request['output'],request['width'],request['height'],self.sample_grid,request['environment'],request['runtime'])
            # Safe denoising: MoonRay saves each file it is writing every few seconds, to be finished with on Stop.
            self.safe_files=[];snapshot.pop('_safe',None)
            # XPU2's too: it saves between its sampling generations and where a stop leaves it, which Continue takes up.
            # Not MoonRay LS's (_ipr), nor RT's with MoonRay XPU (_realtime, not XPU2): a picture that follows the scene
            # is never one to finish from what was saved (the user, 2026-12-21: "smart render/safe denoise should not
            # apply to RT XPU moonray and moonray LS").
            xpu_rt=bool(snapshot.get('_realtime')) and not snapshot.get('_xpu2')
            if denoising.settings(snapshot.get('denoising',{}))['safe'] and not snapshot.get('_ipr') and not xpu_rt and not snapshot.get('_recovery') and not request.get('linear_preview'):
                data=self.current_base.with_suffix('.resume-data.exr')
                snapshot['_safe']={'data':str(data)}
                self.safe_written=set();self.safe_whole=False;self.safe_tail='';self.saved_at=None;self.kept_behind=None
                self.safe_files=([Path(self.image_path)] if request['output'] else [Path(path) for path in self.preview_files.values()])+[Path(path) for path in self.denoise_guides.values()]+[data]+self._saved_inputs(request,snapshot)
                snapshot['_safe']['minutes']=self.safe_minutes=denoising.safe_minutes(len(self.safe_files),request['width'],request['height'])
                if request.get('resume') and getattr(self,'resumable',None):
                    # Each file is taken up from what was saved of it, known by the end of its name.
                    held={path:self.resumable.get(self._safe_key(path)) for path in self.safe_files}
                    if all(saved and Path(saved).is_file() for saved in held.values()):
                        snapshot['_safe']['resume']={str(path):str(saved) for path,saved in held.items()}
                # What was kept is spent on this render: there is something to continue again only if this one is
                # stopped in its turn. It is held on to in case this one is stopped before it has saved anything.
                self.resumable_before,self.resumable=getattr(self,'resumable',None),None
            self._ask_readings(request,snapshot)
            arguments = (snapshot, request['width'], request['height'], self.sample_grid, request['environment'],
                         str(self.image_path) if request['output'] else None)
            applied=getattr(self.session,'applied',None)
            if (self.using_session and snapshot.get('_camera_delta') and applied and getattr(self.session,'xpu2_active',False)
                    and self.session.running() and not request['output']):
                # An XPU2 RT drag's step that moved the camera alone (panel, rdla.camera_delta): its edit is the camera's
                # place, handed over as it is (persistent: absolute), the scene neither written again nor compared with the
                # last (the user, 2026-11-22: "it's not drag fast in modo"). The scene text kept as the one applied: the
                # release, written whole, brings it up to date (and anything that follows the camera, a dicing camera).
                # The picture's size goes with it: a drag's first step may take another (panel._fit_width).
                prepared=dict(base=applied,delta=snapshot['_camera_delta']+rdla.size_delta(request['width'],request['height']),delta_bytes=None,
                              full_bytes=None,heavy=None,binary=None,
                              again=arguments,absolute=True,written=applied.get('written') or applied.get('again'),places=applied.get('places'))
                self._pass_ready(request,snapshot,scene,mode,applied['text'],prepared=prepared)
                return
            if (self.using_session and snapshot.get('_xpu2_drag') and applied and getattr(self.session,'xpu2_active',False)
                    and getattr(self.session,'sent',None) is None and self.session.running() and not request['output']):
                # The first step of a drag of lights or objects, nothing but places another since: those places alone, as every step
                # after it (scene_moves.Known), the scene neither written nor compared.
                from .scene_moves import Known
                stood=applied.get('written') or applied.get('again')
                try:places=self.__dict__.setdefault('known_moves',Known()).find(stood,arguments,applied.get('places'),applied.get('text'))
                except (LookupError,TypeError,ValueError):places=None      # (written whole, which says what is wrong with it)
                if places is None and snapshot.get('render_booleans') and takes(self.session,'cuts'):
                    # Of Render Booleans: where they stand and their cut faces alone (cut_steps).
                    from .cut_steps import begun
                    try:places=begun(stood,arguments,applied.get('text'),applied.get('places'))
                    except (LookupError,TypeError,ValueError,OSError):places=None
                if places is None and takes(self.session,'poses'):
                    # Of joints: the points of the meshes they bend, and where what hangs from them stands (pose_steps).
                    from .pose_steps import begun as bent
                    try:places=bent(stood,arguments,applied.get('text'),applied.get('places'))
                    except (LookupError,TypeError,ValueError):places=None
                moved,lists=(places.edit(snapshot) if places is not None else None) or (None,None)
                if moved:
                    prepared=dict(base=applied,delta=moved+rdla.size_delta(request['width'],request['height']),delta_bytes=None,full_bytes=None,
                                  heavy=None,binary=None,again=arguments,absolute=True,written=stood,places=places,lists=lists)
                    self._pass_ready(request,snapshot,scene,mode,applied['text'],prepared=prepared)
                    self.moves=(self.session_serial,places)
                    return
            if self.using_session:
                # A render by the MoonRay kept loaded, which is what follows a scene: its text is written on a
                # thread of its own, and the pass goes on from _written when that is done.
                # A move of the camera alone at rest (the panel's _moved_alone) under XPU2: from the text applied, where it can be.
                moved=bool(snapshot.get('_moved_alone') and applied and not self.follows_camera and getattr(self.session,'xpu2_active',False)
                           and self.session.running() and not request['output'])
                from . import camera_text
                if moved and len(applied.get('text') or '')<=camera_text.AT_ONCE:
                    # Sent here, in a few milliseconds: written on a thread, it waited for Modo to have drawn its own view at
                    # the new place before it could go (0.36 s on a car).
                    step=camera_text.step(applied,arguments)
                    if step is not None:
                        text,delta=step
                        self._hold_moved(request,arguments,text)
                        self._pass_ready(request,snapshot,scene,mode,text,prepared=dict(
                            base=applied,delta=delta,delta_bytes=delta.encode('utf-8'),full_bytes=text.encode('utf-8'),heavy=None,binary=None,
                            again=arguments,moved=True,absolute=self._after_steps()))
                        return
                self.writer = SceneWriter(arguments, scene, (request, snapshot, scene, mode), generation, self, applied=self.session.applied, moved=moved,
                                          beside=takes_lists(self.session), grown=taken_away(self.session))
                self.writer.finished.connect(self._written)
                self.writer.start()
                # An edit written in a moment (as the one before it was) goes on from here: the word that the thread is done waits
                # until Modo has drawn its own view anew, a fifth of a second after a character's joint is turned (2026-12-27).
                added=self.__dict__.pop('added',False)
                quick,wait=(float('inf'),AHEAD_WAIT) if added=='ahead' else (ADDED,ADDED_WAIT) if added else (QUICK,QUICK_WAIT)
                if self.session.applied and self.write_took<=quick and self.writer.wait(wait):
                    self._written()
                return
            if native.binary_geometry():
                # The geometry's heavy lists go in a binary file beside the text (rdlb.py): MoonRay reads them as
                # bytes, not as millions of numbers of text, and the picture is the same.
                from . import rdlb
                with rdlb.collecting(fingerprints=False) as sink:
                    text = rdla.scene_text(*arguments)
                scene.write_text(text, encoding='utf-8')
                if sink.objects:
                    sink.write(scene.with_suffix('.rdlb'))
            else:
                text = rdla.scene_text(*arguments)
                scene.write_text(text, encoding='utf-8')
        except Exception as exc:
            self.failed.emit(str(exc));return
        self._pass_ready(request, snapshot, scene, mode, text)

    def hold_work(self,on):
        """An edit told of by Modo (on), or looked at with nothing of it to send (off): the preview session's work at rest waits
        meanwhile (persistent.Session.hold_work). An edit still being written keeps the hold until it is sent, and the mouse, still
        down with nothing sent since (pressed), keeps it too: a look at the scene between the press and the first move ended it."""
        if on or (getattr(self,'writer',None) is None and not self.pending and not self._press_stands()):self.session.hold_work(on)

    def _press_stands(self):
        """Whether the mouse went down and nothing has been sent since."""
        return self.__dict__.get('press_at') is not None and self.press_at==self.__dict__.get('session_serial')

    def pressed(self,first=False,pull=False):
        """The mouse went down in Modo (first; pull: where something may be pulled, not to turn the view; 'cut': a Render Boolean), or is still down: the preview
        session told (persistent.Session.press), and its work at rest waits until something is sent or the mouse let go (let_go). What the
        graphics card has in hand cannot be taken back, and a drag's first picture waited for the piece begun between the press and the
        first move, up to a third of a second."""
        if first:self.press_at=self.session_serial
        # (Held first: a session that draws ahead for a pull goes back to its work where it is not.)
        if self._press_stands():self.session.hold_work(True)
        self.session.press((pull or False) if first else None)

    def let_go(self):
        """The mouse let go, or down for so long that no drag is coming."""
        if self.__dict__.pop('press_at',None) is not None:self.hold_work(False)

    def _quitting(self):
        for worker in (getattr(self, 'writer', None), getattr(self, 'checker', None)):
            if worker is not None:
                worker.abandoned = True
                worker.wait(5000)

    def _after_steps(self):
        """Whether a move at rest follows a drag's steps alone, the one XPU2 stands at or one still on its way to it: the move's
        change, which holds the camera's place (camera_text.with_place), is then right whichever step XPU2 has reached, and goes
        as it is (persistent._dispatch: absolute). Not where anything else is on its way: compared again with what was applied."""
        sent,applied=getattr(self.session,'sent',None),getattr(self.session,'applied',None)
        return bool(sent.get('drag')) if sent else bool(applied and applied.get('drag'))

    def _hold_moved(self,request,arguments,text):
        """A move of the camera alone was sent as this text: looked over once the view rests (_check_moved)."""
        self.moved_held=dict(request=request,arguments=arguments,text=text);self.moved_timer.start()

    def _check_moved(self):
        """After a move of the camera sent alone (camera_text), the view at rest: the whole scene written on a thread of its own
        and compared with the text sent. Where they differ something else of the scene follows its camera (a texture projected
        through it): the scene is rendered again as written whole, and its later moves are written whole too, until
        something else of it is edited."""
        held=self.moved_held
        if held is None or self.closed or self.canceled or self.pending or self.active is not held['request']:return
        if getattr(self,'writer',None) is not None or self.checker is not None:
            self.moved_timer.start();return
        checker=self.checker=SceneWriter(held['arguments'],None,None,None,self,check=True)
        checker.finished.connect(self._moved_checked)
        checker.start(QtCore.QThread.LowPriority)

    def _moved_checked(self):
        checker=self.checker
        if checker is None:return
        if not checker.wait(0):
            QtCore.QTimer.singleShot(5,self._moved_checked);return
        self.checker=None
        text,error=checker.outcome or (None,'')
        arguments=checker.arguments;checker.deleteLater()
        held=self.moved_held
        if held is None or held['arguments'] is not arguments:return  # moved again since: looked over in its turn
        self.moved_held=None
        if self.closed or text is None or text==held['text']:return
        self.follows_camera=True
        if self.canceled or self.pending or getattr(self,'writer',None) is not None or self.active is not held['request']:return
        self.kit_note('Something in this scene follows its camera: the scene is written whole after a move.')
        self.generation+=1
        self.pending=dict(held['request'],generation=self.generation)
        self._begin_pending()

    def _written(self):
        worker = getattr(self, 'writer', None)
        if worker is None:
            return
        # finished may arrive while the thread is still unwinding: it is kept until it has ended.
        if not worker.wait(0):
            QtCore.QTimer.singleShot(5, self._written);return
        self.writer = None
        # (How long a scene took to write whole says nothing of the edit after it.)
        self.write_took = worker.took if worker.applied else 0
        text, error = worker.outcome or (None, 'The scene was not written')
        worker.deleteLater()
        if self.closed:
            return
        if worker.abandoned or self.canceled or not self.active or self.active.get('generation') != worker.generation:
            # Something newer was asked for meanwhile, or the render was stopped: what was asked for takes its turn.
            if self.pending and self.process.state() == QtCore.QProcess.NotRunning:
                self._begin_pending()
            else:self.hold_work(False)
            return
        if error:
            self.hold_work(False);self.failed.emit(error);return
        if (worker.prepared or {}).get('moved'):
            worker.prepared['absolute']=self._after_steps()
            self._hold_moved(worker.context[0],worker.arguments,text)
        else:
            self.moved_held=None;self.moved_timer.stop()
            # An edit of something else: what followed the camera may be gone with it.
            if not worker.context[1].get('_moved_alone'):self.follows_camera=False
        self._pass_ready(*worker.context, text, prepared=worker.prepared)
        self.moves = (self.session_serial, worker.places) if worker.places is not None else None
        # What a drag moved is known to the next one of the same (scene_moves.Known), until anything else of the scene is another.
        from .scene_moves import Known
        known = self.__dict__.setdefault('known_moves', Known())
        if worker.places is not None and worker.applied:
            known.keep(worker.places, worker.applied.get('written') or worker.applied.get('again'), worker.arguments)
        elif not worker.arguments[0].get('_xpu2_drag'):
            known.look_over((worker.applied or {}).get('places'), (worker.prepared or {}).get('delta'), worker.arguments)
            known.trim(worker.arguments)
        # A drag's newer step, asked for while this one was written.
        if self.pending and self.pending['snapshot'].get('_xpu2_drag'):
            request, self.pending = self.pending, None
            if not self.step(request['snapshot'], self.active['snapshot']):
                self.pending = request
                self._begin_pending()

    def _pass_ready(self, request, snapshot, scene, mode, text, prepared=None):
        """The pass's scene is written: MoonRay is given it."""
        # Textures found missing while it was written are among its notices now: shown with the others.
        if snapshot.get('_missing_textures'):self.notices.emit([])
        try:
            bucket_size=options.render_values(snapshot.get('render_settings',{}))['bucket_size']
            # (Of a render that the session does not make, and of what is made of a picture after it. A drag's step is neither: what there is stays, 2 ms of
            # its picture's way.)
            if not (self.using_session and snapshot.get('_xpu2_drag')):
                env = QtCore.QProcessEnvironment()
                for key, value in native.environment(request['runtime']).items():
                    env.insert(key, value)
                env.insert('MOONRAY_MODO_BUCKETS','1')
                env.insert('MOONRAY_MODO_BUCKET_SIZE',str(bucket_size))
                # The render camera's Rotation Motion Keys for MoonRay XPU (native.rotation_keys_value).
                env.insert('MOONRAY_MODO_ROTATION_KEYS',native.rotation_keys_value(snapshot))
                self.process.setProcessEnvironment(env)
                self.process.setWorkingDirectory(self.directory.name)
                self.process.setProgram(str(request['runtime'] / 'moonray.exe'))
            self.engine_mode=mode
            sampling=options.render_values(snapshot.get('render_settings',{}))
            if not self.using_session:
                args=native.arguments(scene, self.image_path, request['threads'],mode)
                if Path(scene).with_suffix('.rdlb').is_file():
                    args[2:2]=['-in', str(Path(scene).with_suffix('.rdlb').resolve())]
                self.process.setArguments(args)
            label=('Adaptive rendering, %d–%d SPP, error %g' % (sampling['min_adaptive_samples'],sampling['max_adaptive_samples'],sampling['target_adaptive_error'])) if sampling['sampling_mode']==2 else ('Rendering %d samples/pixel' % (self.sample_grid**2))
            if snapshot.get('_ipr'):label='LS · '+label
            # XPU2 renders the preview: how XPU2 samples it, as the picture's line says it.
            from . import xpu2_sampling
            if (not request.get('output') or snapshot.get('_xpu2')) and mode in ('xpu','auto') and xpu2_sampling.active():
                try:label='Rendering · '+xpu2_sampling.words({'samples':self.sample_grid,'render':sampling,'xpu2_generations':snapshot.get('xpu2_generations') or {}},realtime=bool(snapshot.get('_realtime')))
                except Exception:pass
                # Realtime by Rhea: Rhea's own line alone (how much of the view it knows, whether it is learning), not
                # XPU2's sampling (the user, 2026-11-24: during drags, only the Rhea learning percentage).
                if snapshot.get('_realtime') and native.xpu2_rt_engine()=='rhea':
                    said=str(self.backend_status or '')
                    self.status.emit(said if native.says_rhea(said) else 'XPU2 Rhea')
                    label=None
            if label is not None:self.status.emit(label+' · '+self.backend_status)
            if self.using_session:
                self.session_serial+=1
                # Only this render's own progress lines count towards its estimate.
                if self.progress_state:self.progress_state.generation=self.session_serial
                self.session_files[self.session_serial]=self.current_base
                if snapshot.get('_xpu2_drag'):
                    # A drag's step: its picture is shown with its own camera, whenever it comes (_picture_snapshot).
                    steps=self.__dict__.setdefault('drag_steps',{});steps[self.session_serial]=snapshot
                    for old in sorted(steps)[:-16]:del steps[old]
                elif not (snapshot.get('_moved_alone') or (prepared or {}).get('moved')):
                    # Anything but the camera's rest after it (an edit, another scene): no step's picture is shown any more.
                    self.__dict__.pop('drag_steps',None)
                self._started()
                self.session.submit(text,request['runtime'],request['threads'],mode,self.session_serial,bucket_size,prepared=prepared,
                                    important=bool(options.render_values(snapshot.get('render_settings',{}))['important_first']),
                                    moonray_mode=getattr(self,'moonray_mode',None),drag=bool(snapshot.get('_xpu2_drag')))
            else:
                self.process.start()
        except Exception as exc:
            self.failed.emit(str(exc))

    def _xpu2_fallback(self,reason):
        """XPU2 left the preview to MoonRay XPU, or took it again: the Render item's form greys or frees MoonRay's own
        sampling settings by it (moonray_render_settings, xpu2_sampling.active)."""
        try:
            from . import property_notifications
            property_notifications.notify()
        except Exception:pass
        # Said where it can be read: among the notices, and as a line of its own at the end of the Render Log.
        if reason:
            self.backend_log+='\n\n=== XPU2 left this scene to MoonRay XPU: %s ===\n'%reason
            if getattr(self,'film_key',''):
                # Its realtime was seen through a film, which MoonRay is to render: once the session is done with what it reads.
                self._film_looked('');self.session.look_through('')
                QtCore.QTimer.singleShot(0,self._film_by_moonray)
        self.xpu2_fell_back.emit(reason or '')

    def _film_by_moonray(self):
        """The render handed over again with the film looked at among its outputs, as MoonRay's realtime has the buffer looked at
        (outputs.preview): written for XPU2, which makes the film itself, the scene has the beauty alone."""
        if self.closed or self.canceled or self.pending or not self.active or not self.using_session or not self._filtering(self.buffers.key):return
        scene={key:value for key,value in self.active['snapshot'].items() if key not in ('_camera_delta','_xpu2_drag','_moved_alone')}
        self.generation+=1
        self.pending=dict(self.active,snapshot=dict(scene,preview_buffer=self.buffers.key),generation=self.generation)
        self._begin_pending()

    def _session_failed(self,message):
        """The preview's MoonRay ended. Where its GPU mode failed (MoonRay's GPU tracing now and then reads memory it
        should not in the loaded preview session, whatever the scene: about one render in ten here, never on the CPU),
        the render is begun again on the CPU, as when the GPU runs out of room; anything else is said as it is."""
        mode=(getattr(self,'active',None) or {}).get('snapshot',{}).get('execution_mode','auto')
        if self.gpu_error and not self.cpu_fallback and mode in ('auto','xpu') and getattr(self,'active',None)                 and not self.closed and not self.canceled:
            self.cpu_fallback=True
            QtCore.QTimer.singleShot(0,lambda:self._fall_back_to_cpu("MoonRay's GPU mode failed on this render; rendering it on the CPU instead"))
            return
        self.failed.emit(message)

    def _session_notice(self,said):
        """Something the session says of the picture: on the status line for now, among the notices for as long as it shows."""
        self.status.emit(said)
        if getattr(self,'active',None):
            warnings=self.active['snapshot'].setdefault('warnings',[])
            if said not in warnings:warnings.append(said)
        self.notices.emit([said])

    def _fall_back_to_cpu(self,reason='The GPU ran out of room for this scene with all its buffers; rendering it on the CPU instead'):
        if self.closed or self.canceled or not getattr(self,'active',None):
            self.cpu_fallback=False;return
        self.fallback_mode=self.active['snapshot'].get('execution_mode','auto')
        self.status.emit(reason)
        said=reason+'. Renders stay on the CPU until an execution mode is chosen again in Render Settings.'
        self.active['snapshot'].setdefault('warnings',[]).append(said)
        # Among the notices too: the status line soon moves on to the render's progress.
        self.notices.emit([said])
        self.generation+=1
        self.pending=dict(self.active,generation=self.generation)
        if self.using_session:
            # Asked for in another mode, the session ends its process and starts one anew.
            self._begin_pending()
        elif self.process.state()!=QtCore.QProcess.NotRunning:
            self.canceled=True
            self.process.kill()
        else:
            self._begin_pending()

    def _read(self):
        text = self.process.readAllStandardOutput().data().decode('utf-8', errors='replace')
        self._consume_log(text)

    def _consume_log(self,text):
        from .buckets import parse,route
        # Preserve a split line verbatim in the log. Fast-path only whole reports.
        reports_only=not self.bucket_partial and text.endswith('\n')
        lines=(self.bucket_partial+text).split('\n')
        self.bucket_partial=lines.pop()[-65536:]
        has_reports=False
        for line in lines:
            packet=parse(line)
            if packet is None:
                if line.strip():reports_only=False
                continue
            has_reports=True
            if not self.closed and not self.canceled and self.phase=='render':
                expected=self.session_serial if self.using_session else 0
                if packet[0]==expected:
                    # The tiles, the workers' squares, XPU2's GPU cells and its handed-on tiles (buckets.route).
                    signal,value=route(line,packet)
                    getattr(self,signal).emit(value)
        # Worker-only updates need no log, progress or execution-mode rescan.
        if has_reports and reports_only:return
        self._logged(text)
        # (Nor does what a session says of a drag's steps and their pictures, three or four times each: it tells of nothing that is looked for below, which
        # reads through the last 16 KB again.)
        if not self.bucket_partial and text.endswith('\n') and all(line.startswith(STEPS_ALONE) for line in lines if line):
            self.backend_log=(self.backend_log+text)[-16384:];return
        # (A small render the Diagnostics asked for, of a picture that is finished: nothing it says is of the picture.)
        if self.__dict__.get('using_session') and self.session.__dict__.get('measuring'):return
        if self.phase=='render' and getattr(self,'safe_files',None) and self.active and not self.closed and not self.canceled:
            # A safe render's saves are followed as MoonRay reports them: which files of the save now being made
            # are written, and whether a whole save has been made yet.
            self.safe_tail=(getattr(self,'safe_tail','')+text)[-32768:]
            lines=self.safe_tail.splitlines(True)
            self.safe_tail=lines.pop() if lines and not lines[-1].endswith('\n') else ''
            names={Path(denoising.safe_name(path)).name for path in self.safe_files};whole=False
            for line in lines:
                if not line.startswith('Wrote: '):continue
                name=Path(line[7:].strip()).name
                if name not in names:continue
                self.safe_written.add(name)
                if self.safe_written>=names:
                    self.safe_written=set();self.safe_whole=whole=True;self.saved_at=time.monotonic()
            saved=Path(denoising.safe_name(self.buffer_path))
            if whole and not self.active.get('output') and not getattr(self,'settling',False) and not self.using_session and saved.is_file():
                # A safe render is a MoonRay of its own, which shows nothing until a pass ends: each save of the
                # beauty is shown as it is made, so that the picture is seen to come on.
                try:self.buffers.publish({'beauty':str(saved)},self.active['runtime'],self.active['snapshot'],self.backend_status,partial=True)
                except (ValueError,OSError):pass
            # Waiting to stop: it is ended the moment the save it was making is whole.
            if whole and getattr(self,'settling',False) and getattr(self,'settle_wanted',None) is not None:self._settle_now()
        if self.phase=='render':
            if self.progress_state: self.progress_state.feed(text)
            self.backend_log=(self.backend_log+text)[-16384:]
            if any(term in self.backend_log for term in ('optixLaunch() failure','cudaStreamSynchronize() error')):
                self.gpu_error=True
            # In GPU mode MoonRay keeps what each ray in flight owes every output in a store of fixed size. A scene with
            # many outputs and adaptive sampling can fill it; MoonRay then warns without end and at last stops with an
            # error. The CPU modes do not hold rays that way, so the render is begun again there.
            self.pool_warnings+=text.count("Couldn't allocate a CacheLine")
            if (self.pool_warnings>200 or 'timed out whilst trying to allocate a CacheLine' in text) and not self.cpu_fallback \
                    and getattr(self,'active',None) and not self.closed and not self.canceled:
                # Not from in here, where the renderer's own output is being read: once this has returned.
                self.cpu_fallback=True
                QtCore.QTimer.singleShot(0,self._fall_back_to_cpu)
            selected=native.execution_status(self.backend_log)
            if selected:self.backend_known=selected
            if selected and selected!=self.backend_status:
                self.backend_status=selected
                # Rhea's line alone: that it is cold, or how much of the view it knows and whether it is learning.
                self.status.emit(selected if native.says_rhea(selected) else 'Rendering · '+selected)

    def _persistent_applied(self,serial):
        # Acknowledgement means older native output files are no longer in use.
        for old in list(self.session_files):
            if old>=serial:continue
            from . import disk_work
            disk_work.later(_clear_outputs,self.session_files.pop(old))

    def _xpu2_film(self,key):
        """What XPU2's session is told of the film a buffer holds, for its realtime to be seen through (film.txt); '' where that
        is no film, or not XPU2's to make: MoonRay's realtime, and any render, has a scene's display filters as outputs."""
        active=getattr(self,'active',None)
        if (not active or not self._filtering(key) or active.get('output') or active.get('moonlightipr') or not active['snapshot'].get('_realtime')
                or not getattr(self,'pass_xpu2',False) or not native.xpu2_shows_film()):return ''
        from .entities import filter_buffer,seen_through_vintage
        # (Left to MoonRay since the pass began; or stopped, and the session gone with its picture.)
        if xpu2_refusal(self.session,seen_through_vintage(active['snapshot'])) or (self.canceled and not self.session.running()):return ''
        # The film over the denoised beauty is the same one: XPU2's realtime picture is the clean one, and grain goes over it.
        return self._film_told(filter_buffer(key))

    def _select_view(self,key):
        if getattr(self,'using_moonlightipr',False):
            if getattr(self,'_told_with_the_scene',False):return
            # MoonLightIPR has its beauty and its denoised picture both: it sends the one now chosen. An AOV of its own
            # it gathers from then on, rendering again from the start (moonlightipr_aovs).
            if self._moonlightipr_look(key,again=True):return
            from .moonlightipr_aovs import kind
            self.moonlightipr.aov(kind(key),key)
            if not kind(key):self.moonlightipr.view(key!='beauty')
            return
        # A film XPU2's realtime is seen through: its session goes on making the beauty, and develops it.
        film=self._xpu2_film(key)
        self._film_looked(film.split(' ')[0]);self.session.look_through(film)
        if film:
            self.session.select_view('beauty');return
        if key=='denoised_beauty' and not native.xpu2():return # Post-process result, not a native render output.
        snapshot=self.active['snapshot'] if getattr(self,'active',None) else {}
        if outputs.display_kind(snapshot,key)=='cryptomatte':
            self.status.emit('Cryptomatte ID colors become available when the current pass completes.')
            return # Cryptomatte requires every ID/coverage channel, not a 3-float snapshot.
        self.session.select_view(key)

    def _picture_seen(self,render,width,height):
        """A picture of a render arrived: what pictures this size take in memory said in the Terminal when the size is
        new, and among the notices while they are large (picture_memory)."""
        try:
            watch=getattr(self,'picture_watch',None)
            if watch is None:
                from .picture_memory import Watch
                watch=self.picture_watch=Watch()
            line,said,changed=watch.seen(render,width,height)
            if line:
                from . import terminal
                terminal.note('Preview',line)
            if changed:self.picture_memory.emit(said)
        except Exception:pass

    def _picture_snapshot(self,serial,width,height):
        """The scene a picture of the loaded renderer is shown as; None: not shown.

        The render under way alone, and not while a pass's scene is being written: what the loaded MoonRay reports then is of
        the render that pass replaces (the pass has its files named already and has not been handed over yet). But a step of a
        drag XPU2 follows (_xpu2_drag) is shown whenever its picture comes, unless a newer one was: the same scene, a little
        behind the mouse. Left out as soon as the next step was sent, half of a drag's pictures were never seen, and where one
        took longer than the steps are apart (0.12 s) none was, the view standing still until well after the mouse was let go
        (the user's Cobra, 2026-12-23: "it's rather choppy on camera drag, it doesn't even rotate")."""
        if self.closed or not self.using_session or not self.active:return None
        step=self.__dict__.get('drag_steps',{}).get(serial)
        if self.canceled:
            # Stopped, its session at rest: the picture last shown alone, developed with a film chosen since, or as it was
            # before the film that is put away.
            looked=getattr(self,'film_key','') or getattr(self,'film_late',False)
            return (step or self.active['snapshot']) if looked and serial==getattr(self,'shown_serial',None) else None
        if (step is not None and serial>=getattr(self,'shown_serial',0) and self.gather is None and
                (self.active['snapshot'].get('_xpu2_drag') or (width,height)==(self.active.get('width'),self.active.get('height')))):return step
        if serial!=self.session_serial or getattr(self,'writer',None) is not None:return None
        return self.active['snapshot']

    def _persistent_memory(self,packet):
        serial,key,width,height,pixels=packet
        snapshot=self._picture_snapshot(serial,width,height)
        if snapshot is None:return
        self.shown_serial=serial
        for other in [k for k in self.__dict__.get('drag_steps',{}) if k<serial]:del self.drag_steps[other]
        self._picture_seen(('session',serial),width,height)
        gather=self.gather;film=getattr(self,'film_key','')
        if key.startswith('display8_'):
            # A drag's step XPU2 drew through the display's table (Session.show_through), or any picture of its realtime with the
            # film looked at (Session.look_through): shown at once, not converted. Not one of either kind that was on its way as
            # the other was chosen.
            if gather is None and (key=='display8_film')==bool(film):
                if film:self._film_shown(snapshot)
                self.buffers.show_ready(width,height,pixels)
                self.frames_shown=getattr(self,'frames_shown',0)+1
            return
        if gather is not None:
            # Being stopped: the pictures asked for are taken as they come, one after another, and not shown.
            if key==gather['want'][0]:
                gather['got'].setdefault(key,[]).append((width,height,pixels));gather['want'].pop(0)
                if gather['want'] and gather['want'][0]!=key and not gather.get('held'):self.session.select_view(gather['want'][0])
                if not gather['want']:self._gathered(gather,True)
            return
        beside=self._film_beside(serial,key,width,height,pixels) if film else {}
        if beside is None:return
        try:self.buffers.publish_memory(key,width,height,pixels,self.active['runtime'],snapshot,self.backend_status,beside=beside)
        except (ValueError,OSError) as exc:self.status.emit('Progressive display skipped: '+str(exc))
        # Smart Render: is the beauty clean enough yet? Only while the render is under way.
        smart=getattr(self,'smart',None)
        if smart is not None and key=='beauty' and not self.passes and self.phase=='render':
            try:
                if smart.look(width,height,pixels):self.settled_clean.emit(float(smart.noise))
            except Exception as exc:
                # The render goes on to its end as without Smart Render: said, not passed over in silence.
                self.smart=None;self.status.emit('Smart Render stopped watching: %s: %s'%(type(exc).__name__,exc))

    def _persistent_image(self,serial,key,path):
        # While a pass's scene is being written, what the loaded MoonRay reports is of the render that pass replaces:
        # the pass has its files named already and has not been handed over yet.
        if self.closed or self.canceled or not self.using_session or serial!=self.session_serial or getattr(self,'writer',None) is not None:return
        try:self.buffers.publish({key:path},self.active['runtime'],self.active['snapshot'],self.backend_status,partial=True)
        except (ValueError,OSError) as exc:self.status.emit('Progressive display skipped: '+str(exc))

    def _persistent_ready(self,serial):
        # While a pass's scene is being written, what the loaded MoonRay reports is of the render that pass replaces:
        # the pass has its files named already and has not been handed over yet.
        if self.closed or self.canceled or not self.using_session or serial!=self.session_serial or getattr(self,'writer',None) is not None:return
        self._exited(0,QtCore.QProcess.NormalExit)

    def _retry_avx(self, code):
        if self.phase != 'render' or self.using_session or not self.active:
            return False
        runtime = native.retry_avx(self.active['runtime'], code)
        if runtime is None:
            return False
        # Keep the scene, command line, bucket options and GPU mode. Replace all
        # renderer-specific environment paths together with the executable.
        self.active['runtime'] = runtime
        env = self.process.processEnvironment()
        for key, value in native.environment(runtime).items():
            env.insert(key, value)
        self.process.setProcessEnvironment(env)
        self.process.setProgram(str(runtime / 'moonray.exe'))
        # Windows QProcess finishes clearing the previous handles after emitting
        # FailedToStart. Starting inside that signal can lose the next finished event.
        request = self.active

        def restart():
            if not self.closed and not self.canceled and self.active is request:
                self.process.start()

        QtCore.QTimer.singleShot(0, restart)
        return True

    def _error(self, error):
        if self.closed or self.canceled:
            return
        if error == QtCore.QProcess.FailedToStart:
            if self._retry_avx(None):
                return
            self.failed.emit('Cannot start '+('denoising tool' if self.phase=='denoise' else 'render tool')+': '+self.process.errorString()+(' Original EXR was preserved.' if getattr(self,'original_published',False) else ''))

    def _ask_readings(self,request,snapshot):
        """How noisy the picture is in the end, asked of the renderer with a render that becomes a take (takes, render_noise): two or
        three outputs in a file of their own, or, under Safe Denoising, the file that is saved for Continue, which has the same
        in it. XPU2 is asked for what is made of them, too, which it hands over itself (dots). Not with what follows the scene, a draft
        or a render to files."""
        snapshot.pop('_readings',None);snapshot.pop('_dots',None);self.readings=None
        if request['output'] or request.get('linear_preview') or snapshot.get('_realtime') or snapshot.get('_draft') or snapshot.get('_drag') or self.passes:return
        from . import render_noise
        if snapshot.get('_xpu2'):snapshot['_dots']=(str(self.current_base.with_suffix('.readings.dots')),render_noise.fineness(request['width'],request['height']))
        if snapshot.get('_safe'):
            self.readings={'file':snapshot['_safe']['data'],'how':'resumable','dots':snapshot.get('_dots')};return
        try:how=render_noise.plan(snapshot,outputs.preview(snapshot),xpu2=bool(snapshot.get('_xpu2')))
        except (KeyError,TypeError,ValueError):how=None
        if how:self.readings=snapshot['_readings']={'file':str(self.current_base.with_suffix('.readings.exr')),'how':how,'dots':snapshot.get('_dots')}
        else:snapshot.pop('_dots',None)

    def _exited(self, code, exit_status):
        self.watchdog.stop()
        self._read()
        self.buckets.emit(None)
        if self.closed:
            return
        if self.canceled:
            self._begin_pending()
            return
        # XPU2 stopped by hand under Safe Denoising: it saved where it stood before draining (its .xpu2resume beside its
        # checkpoint files): those are what Continue takes it up from.
        if (getattr(self,'draining',False) and self.active and getattr(self,'pass_xpu2',False) and not self.active.get('output')
                and getattr(self,'safe_files',None)):
            kept=self._keep_xpu2_saves()
            if kept:self.resumable=kept
        if getattr(self,'settling',False):
            # Stopped by hand under safe denoising: what MoonRay last saved is the render, and it ends as one.
            self.settling=False;self.settle_wanted=None
            if code==0 and exit_status==QtCore.QProcess.NormalExit:
                # MoonRay came to the end of its pass by itself while the stop was waiting: its own files are the
                # render, whole, and nothing saved part way is put in their place. No further pass follows.
                self.passes=[]
            elif self._promote_safe():
                code,exit_status=0,QtCore.QProcess.NormalExit;self.passes=[]
                # How long before the stop the picture now kept was saved: what was rendered since is not in it.
                if getattr(self,'saved_at',None) is not None and getattr(self,'stopped_at',None) is not None:
                    self.kept_behind=max(0.0,self.stopped_at-self.saved_at)
            else:
                self.resumable=getattr(self,'resumable_before',None)
                self.canceled=True;self._progress_end(False);self.status.emit('Stopped');self.stopped.emit();return
        if (code != 0 or exit_status != QtCore.QProcess.NormalExit) and self._post_fallen_back():
            code,exit_status=0,QtCore.QProcess.NormalExit
        if code != 0 or exit_status != QtCore.QProcess.NormalExit:
            if self._retry_avx(code):
                return
            status = code & 0xffffffff
            message = ('Denoising' if self.phase=='denoise' else 'Buffer conversion' if self.phase=='convert' else 'MoonRay') + ' failed (0x%08X). Open Render Log for details.' % status
            if status == 0xC000001D:
                message = ('MoonRay used an unsupported CPU instruction. This Windows runtime needs '
                           'a CPU-compatible rebuild. No render was produced.')
            if self.original_published: message+=' Original EXR preserved at '+str(self.active['output'])
            self.failed.emit(message)
            return
        if self.phase=='denoise':
            if (not self.post_expected.is_file() or self.post_expected.stat().st_size<16) and not self._post_fallen_back():
                self.failed.emit('Denoising did not produce an output; original render preserved.');return
            if self.post_jobs: self._next_post();return
            self.phase='postdone'
            if self.active['output']:
                try: self._publish(self.denoise_result,denoising.sidecar(self.active['output']))
                except OSError as exc: self.failed.emit('Cannot save denoised beauty; original EXR preserved: '+str(exc));return
                # The denoiser's guides kept beside the frame (postprocess.preserve) were only for making this copy after a
                # stop; now that it is made they go, rather than leave a .postprocess folder beside every frame.
                from .postprocess import release
                release(self.active['output'])
            # Keep the original beauty available for comparison.
        if self.phase=='render' and self.gpu_error:
            self.failed.emit('GPU execution failed. Open Render Log for details or select CPU (AVX).')
            return
        if self.phase=='render' and self.post_jobs:
            if not self.active['output'] and not self.active.get('linear_preview'):
                try:
                    self.buffers.publish(dict(self.preview_files,beauty=self.buffer_path,**{'denoise_'+k:v for k,v in self.denoise_guides.items()}),self.active['runtime'],self.active['snapshot'],self.backend_status,readings=self.readings)
                except Exception as exc:
                    self.failed.emit('Cannot retain original preview buffers: '+str(exc));return
            if self.active['output']:
                try:
                    self._publish(self.image_path,Path(self.active['output']));self.original_published=True
                    from .postprocess import preserve
                    preserve(self.active['output'],self.denoise_guides,denoising.settings(self.active['snapshot']['denoising'])['engine'],
                             denoising.through_glass(self.active['snapshot']))
                except OSError as exc: self.failed.emit('Cannot save original EXR: '+str(exc));return
            self._next_post();return
        if self.phase in ('render','postdone') and not self.active['output'] and not self.active.get('linear_preview'):
            try:
                files=dict(self.preview_files,beauty=self.buffer_path,**{'denoise_'+k:v for k,v in self.denoise_guides.items()})
                if self.phase=='postdone' and self.denoise_result:
                    files['denoised_beauty']=self.denoise_result
                self.buffers.publish(files,self.active['runtime'],self.active['snapshot'],self.backend_status,filter_inputs=self._filter_inputs(),readings=self.readings)
                if self.phase=='postdone':self.buffers.frame['denoise_engine']=denoising.settings(self.active['snapshot']['denoising'])['engine']
            except Exception as exc:
                if self.active['snapshot'].get('_realtime') and 'missing rendered buffer' in str(exc).lower():
                    # A realtime frame overtaken before it was written (a fast drag under XPU2 Rhea said "missing
                    # rendered buffer: beauty" and the preview stopped): the last picture stays and realtime goes on.
                    self._preview_pass_finished()
                    return
                self.failed.emit('Cannot retain preview buffers: '+str(exc));return
            self._preview_pass_finished()
            return
        if not self.image_path.is_file() or self.image_path.stat().st_size < 16:
            self.failed.emit('MoonRay exited without a valid output image. Open Render Log for details.')
            return
        if self.active['output']:
            destination = Path(self.active['output'])
            try:
                if not self.original_published: self._publish(self.image_path,destination)
                deep=getattr(self,'deep_path',None)
                if deep is not None and deep.is_file():self._publish(deep,deep_beside(destination))
                self.deep_path=None
            except OSError as exc:
                self.failed.emit('Cannot save render: '+str(exc));return
            # The compositor's picture of the render, written beside it. A graph that cannot be made of this render
            # (it takes a buffer the render has not) is said so, and the render stands all the same.
            graph=self.active['snapshot'].get('compositor')
            if graph:
                try:
                    from .composite_output import write
                    denoised=getattr(self,'denoise_result',None) if self.phase=='postdone' else None
                    written=write(self.active['runtime'],graph,destination,denoised,scene=self.active['snapshot'],said=self.status.emit)
                    if written is not None:self.log+='Composite written: '+str(written)+'\n'
                except Exception as exc:
                    self.status.emit('The composite was not written: '+str(exc))
            # The picture in the type it was asked for, from the EXR MoonRay wrote, which is kept beside it with every
            # output: as the preview shows it, for the types of a picture to look at.
            asked=self.active['snapshot'].get('_export_as')
            if asked:
                try:
                    from .image_formats import convert,find
                    target=Path(asked['path']) if asked.get('path') else destination.with_suffix('.'+find(asked['type'])[2])
                    # The denoised picture where there is one: the render's own is its noisy original.
                    denoised=denoising.sidecar(destination)
                    convert(self.active['runtime'],asked['type'],denoised if self.phase=='postdone' and denoised.is_file() else destination,target,self.active['snapshot'].get('display'),asked.get('quality',92),
                            alpha='alpha' in (self.active['snapshot'].get('aovs') or []) and not self.active['snapshot'].get('_keep_environment'),background=destination)
                    self.log+='Saved as '+str(target)+'\n'
                except Exception as exc:
                    self.status.emit('The %s copy was not written: %s'%(asked.get('type'),exc))
            # A Toon filter's lines alone with their own alpha, in the EXR itself (issue 134), once the composite and the
            # copies above have read the lines as MoonRay wrote them (white on black).
            try:
                from .toon_lines import add_alpha
                given=add_alpha(self.active['runtime'],destination,self.active['snapshot'])
                if given:self.log+='Toon lines given their alpha: '+', '.join(given)+'\n'
            except Exception as exc:
                self.status.emit('The Toon lines were not given their alpha: '+str(exc))
            self._show_output(destination)
            # Premultiplied where Render Animation's OpenEXR alpha says so (the Render button's is straight): the sky seen past
            # the surfaces taken out of the beauty's colour, and its denoised copy's, once the composite, the copies and the
            # preview above have what MoonRay wrote. Over a visible sky After Effects showed a halo at soft edges.
            # Render Animation's Keep the environment background: the frame as it rendered, the sky in it, opaque.
            if self.active['snapshot'].get('_keep_environment'):
                try:
                    from .image_formats import keep_environment
                    runtime=self.active['runtime'];denoised=denoising.sidecar(destination)
                    if keep_environment(runtime,destination):self.log+='The environment kept in the beauty: opaque\n'
                    if denoised.is_file() and keep_environment(runtime,denoised):self.log+='The environment kept in the denoised beauty\n'
                except Exception as exc:
                    self.status.emit('The OpenEXR was left with its alpha: '+str(exc))
                self._recovery_done(destination)
                self.finished.emit(str(destination))
                return
            try:
                from .image_formats import take_out_environment,background_of
                runtime=self.active['runtime'];denoised=denoising.sidecar(destination)
                chosen=self.active['snapshot'].get('_premultiplied')
                if take_out_environment(runtime,destination,premultiplied=chosen):self.log+='The environment taken out of the beauty: premultiplied alpha\n'
                if denoised.is_file():
                    sky=background_of(runtime,destination)
                    if sky and take_out_environment(runtime,denoised,sky,premultiplied=chosen):self.log+='The environment taken out of the denoised beauty\n'
            except Exception as exc:
                self.status.emit('The OpenEXR was left with the environment in its colour: '+str(exc))
            self._recovery_done(destination)
            self.finished.emit(str(destination))
            return
        self.image_ready.emit(str(self.image_path))
        self._preview_pass_finished()

    def _recovery_done(self,destination):
        """What this render's checkpoints saved is let go of, once its picture is written whole (recovery.done)."""
        held=getattr(self,'recovery',None)
        if held:
            from .recovery import done
            done(held,destination)

    def _show_output(self,destination):
        """A render to files is done. The session showed it as it came: its files are let go of, frame after frame adding
        to them otherwise. A MoonRay of its own hands over nothing as it renders: the file is shown now it is whole."""
        if self.using_session:
            for path in Path(self.directory.name).iterdir():
                if path.is_file() and path.name.startswith(self.current_base.name):
                    try:path.unlink()
                    except OSError:pass
        elif self.buffers.key=='beauty':
            try:self.buffers.publish({'beauty':destination},self.active['runtime'],self.active['snapshot'],self.backend_status,partial=True)
            except (ValueError,OSError) as exc:self.status.emit('The finished picture is not shown: '+str(exc))

    def _preview_pass_finished(self):
        if self.using_session:
            # BufferCache owns copies, independent of native/frame file lifetime.
            for path in Path(self.directory.name).iterdir():
                if path.is_file() and not path.name.startswith(self.current_base.name):
                    try:path.unlink()
                    except OSError:pass
        if self.passes:
            generation=self.active['generation']
            QtCore.QTimer.singleShot(0,lambda:self._begin_pass(generation))
        else:self.finished.emit('')

    @staticmethod
    def _publish(source,destination):
        destination=Path(destination)
        # The render's Cryptomatte in its own file (cryptomatte.own_file_wanted), where MoonRay wrote one beside it, goes
        # beside the picture too.
        from .cryptomatte import own_file
        pairs=[(Path(source),destination)]
        if Path(own_file(source)).is_file() and Path(source)!=destination:pairs.append((Path(own_file(source)),Path(own_file(destination))))
        for origin,target in pairs:
            staged=target.with_name(target.name+'.'+uuid.uuid4().hex+'.tmp')
            try:
                shutil.copyfile(str(origin),str(staged));staged.replace(target)
            finally:
                if staged.exists(): staged.unlink()

    def _filter_inputs(self):
        """The file MoonRay wrote what the preview's display filters take in to (rdla.display_filter_lines), or None."""
        try:
            from .entities import FILTER_PREFIX
            first=next((path for key,path in getattr(self,'preview_files',{}).items() if key.startswith(FILTER_PREFIX)),None)
            return rdla.filter_inputs_file(first) if first else None
        except Exception:return None

    def _saved_inputs(self,request,snapshot):
        """The file with what this render's display filters take in, as a list, to be saved and taken up with the render's other files:
        empty where no filter is rendered, or none takes anything in."""
        try:
            from .entities import filter_inputs
            if not filter_inputs(snapshot):return []
            path=rdla.filter_inputs_file(self.image_path) if request['output'] else self._filter_inputs()
            return [Path(path)] if path else []
        except Exception:return []

    def _post_fallen_back(self):
        """A step after the denoiser that may fail without the denoised picture failing (the display filters made again
        over it, denoised_filters) has: the denoised picture made before it is the result, and the steps after it are
        dropped. False where the step was not one that may."""
        fallback=getattr(self,'post_fallback',None)
        if self.phase!='denoise' or fallback is None or not Path(fallback).is_file():return False
        self.post_jobs=[];self.post_fallback=None;self.post_expected=Path(fallback);self.denoise_result=Path(fallback)
        self.status.emit('The display filters were not made over the denoised beauty; it is saved without them. Open Render Log for details.')
        return True

    def _next_post(self):
        job=self.post_jobs.pop(0)
        program,args,self.post_expected=job[:3]
        # What stands for the result should this step fail: a step that may (denoised_filters.saved_steps), or None.
        self.post_fallback=job[3] if len(job)>3 else None
        self.phase='denoise';self.process.setProgram(str(program));self.process.setArguments(args)
        self.status.emit('Denoising linear beauty...');self.process.start()

    def close(self):
        if self.closed:
            return
        self.closed = True
        # Kept, so that the session is let quit of itself below (Session.close), not killed first.
        self.stop(keep=True)
        self.moved_timer.stop()
        for worker in (getattr(self, 'writer', None), self.checker):
            if worker is not None:
                worker.abandoned = True;worker.wait(5000)
        self.session.close()
        self.moonlightipr.close()
        self.live_filters.close()
        self.buffers.close()
        if self.process.state() != QtCore.QProcess.NotRunning:
            self.process.waitForFinished(2000)
        if self.process.state() == QtCore.QProcess.NotRunning:
            self.directory.cleanup()
