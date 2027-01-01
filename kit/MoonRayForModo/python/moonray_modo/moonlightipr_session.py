# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A private MoonLightIPR GPU preview process, fed acknowledged and coalesced scene snapshots."""
import os
import tempfile
from functools import lru_cache
from pathlib import Path
from PySide2 import QtCore
from .threads import forgotten
from . import disk_work, moonlightipr_scene, moonlightipr_steps, native, warming
from . import terminal

EXECUTABLE = 'moonlightipr_session.exe'
PROGRAM = 'MoonLightIPRKernel.ptx'
# The device program for a scene seen through a dwVintageCamera's glass, of the few there are the one that serves any
# (tools/compile_moonlightipr_variants.py, LENS).
GLASS_PROGRAM = 'MoonLightIPRKernel_f255.ptx'


def directory(runtime):
    """MoonLightIPR ships in the runtime's moonlightipr folder; a development build can be named instead."""
    supplied = os.environ.get('MOONRAY_MODO_MOONLIGHTIPR', '')
    if supplied:
        return Path(supplied)
    # MoonLightIPR does not depend on the MoonRay build, so the copy bundled with the kit
    # serves any other runtime the user selects.
    # It does depend on the plugin, whose scenes it reads: another runtime may carry the MoonLightIPR of another
    # version, which would refuse them. So the kit's own copy is the one used wherever there is one.
    bundled = Path(__file__).resolve().parents[2] / 'runtime' / 'moonlightipr'
    selected = Path(runtime) / 'moonlightipr'
    if (Path(runtime) / 'modo-avx2.json').is_file() and not supported(selected):
        selected = Path(runtime).parent / 'moonlightipr'
    return bundled if supported(bundled) else selected


_SUPPORTED = set()


def supported(directory):
    """MoonLightIPR needs its executable, its device program and the CUDA runtime side by side. A folder found to have
    them is remembered: looked for at every scene sent, the files were a few milliseconds of each step of a drag."""
    directory = Path(directory)
    if str(directory) in _SUPPORTED:
        return True
    found = (directory / EXECUTABLE).is_file() and (directory / PROGRAM).is_file() and any(directory.glob('cudart64_*.dll'))
    if found:
        _SUPPORTED.add(str(directory))
    return found


def traces_glass(directory):
    """Whether the MoonLightIPR of a folder traces a dwVintageCamera's lens glass by glass (GLASS_PROGRAM). One without that
    program draws a thin lens as wide in its place, which stands where the film does (renderer.cpp, Impl::lensKernel)."""
    return bool(directory) and (Path(directory) / GLASS_PROGRAM).is_file()


def rejected(reason):
    """What the window says of a scene MoonLightIPR rejected: plainly, where the graphics card ran out of memory."""
    words = (reason or '').lower()
    if 'out of memory' in words or 'memory allocation' in words or 'cudaerrormemoryallocation' in words:
        return ('MoonLightIPR ran out of graphics card memory for this scene, even with its textures made smaller. '
                'Choose MoonRay to render it, or close other programs using the graphics card.')
    return 'MoonLightIPR rejected the scene' + (': ' + reason if reason else '') + '. Open Render Log for details.'


# The most steps of a drag told ahead of the session's answers.
STEPS_AHEAD = 24
# What a session is told a dwVintageFilter's film with ("film modo-film-v1 ..."): it stands in a program that knows it, as the word a
# drag's step is told with does (moonlightipr_steps.WORD).
FILMS = b'modo-film-v1'
# And one that makes an image ready for the card by itself (prepare_image) says so in how it is used.
PREPARES = b'--prepare <srgb>'
# One that puts every sample into a region of the picture, what is rendered kept, is told of it with this word (Session.region).
REGIONS = b'modo-region-v1'
# One that denoises a drag's pictures by the help of the one before each where it is told to, with this word (Session._tell_temporal).
TEMPORAL = b'modo-temporal-v1'


@lru_cache(maxsize=4)
def _words(path, changed, size):
    program = Path(path).read_bytes()
    return frozenset(word for word in (FILMS, PREPARES, REGIONS, TEMPORAL, moonlightipr_steps.WORD, moonlightipr_steps.CUTS, moonlightipr_steps.POSES)
                     if word in program)


def _knows(directory, word):
    """Whether the MoonLightIPR of a folder knows a word: read off the program, once."""
    program = Path(directory) / EXECUTABLE

    def look():
        try:
            held = program.stat()
            return _words(str(program), held.st_mtime_ns, held.st_size)
        except OSError:
            return frozenset()
    return word in disk_work.known(('moonlightipr words', str(program)), look)


def shows_film(directory):
    """Whether the MoonLightIPR of this folder puts its pictures through a dwVintageFilter's film itself (Session.film).
    The pictures of one built before it go through a program of their own (live_filters)."""
    return _knows(directory, FILMS)


def takes_steps(directory):
    """Whether it takes a drag's steps as where things now stand alone (moonlightipr_steps); each is packed whole for one built before it.
    MOONRAY_MODO_IPR_STEPS=0: so for any, to compare."""
    return os.environ.get('MOONRAY_MODO_IPR_STEPS') != '0' and _knows(directory, moonlightipr_steps.WORD)


def takes_cuts(directory):
    """Whether a drag of Render Booleans, or of a part they cut, goes to it as such steps too (moonlightipr_steps._cuts).
    MOONRAY_MODO_IPR_CUTS=0: not, to compare."""
    return takes_steps(directory) and os.environ.get('MOONRAY_MODO_IPR_CUTS') != '0' and _knows(directory, moonlightipr_steps.CUTS)


def takes_poses(directory):
    """Whether a drag of joints, or of anything that bends meshes, goes to it as such steps too: their points alone (moonlightipr_steps._poses).
    MOONRAY_MODO_IPR_POSES=0: not, to compare."""
    return takes_cuts(directory) and os.environ.get('MOONRAY_MODO_IPR_POSES') != '0' and _knows(directory, moonlightipr_steps.POSES)


def takes_region(directory):
    """Whether it refines a region of the picture with what is rendered kept (Session.region); one built before it renders a region by itself."""
    return _knows(directory, REGIONS)


def used_kernels_list():
    """Where MoonLightIPR writes down the kernels this machine's scenes have used, beside OptiX's cache of them."""
    cache = os.environ.get('OPTIX_CACHE_PATH') or os.path.join(os.environ.get('LOCALAPPDATA', ''), 'MoonRayForModo', 'OptixCache')
    return Path(cache) / 'MoonLightIPRKernels.txt'


def program_cache():
    """OptiX's cache of those kernels, a file of the graphics driver's (read ahead with a scene's images: read_ahead)."""
    return str(used_kernels_list().with_name('optix7cache.db'))


def _own_environment(folder):
    """What the program of this folder is started with: Modo's Python and Qt libraries are not its own."""
    env = dict(os.environ)
    for key in ('PYTHONHOME', 'PYTHONPATH', 'QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH'): env.pop(key, None)
    env['PATH'] = str(folder) + os.pathsep + env.get('PATH', '')
    return env


def prepare_image(runtime, path, srgb):
    """An image that is made for the session (moonlightipr_materials.Compiler.texture) compressed for the graphics card, its smaller copies with
    it, and kept beside its file (.mlt), by MoonLightIPR's program in a process of its own that needs no card: else the session does it when a
    scene brings the image, the picture standing still meanwhile. False where that program is an older one, or could not."""
    import subprocess
    from .conversions import priority
    folder = directory(runtime if runtime is not None else native.default_runtime())
    if not _knows(folder, PREPARES):
        return False
    done = subprocess.run([str(folder / EXECUTABLE), '--prepare', '1' if srgb else '0', str(path)], cwd=str(folder), env=_own_environment(folder),
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120,
                          creationflags=0x08000000 | priority())
    return done.returncode == 0


def warm_up(runtime=None):
    """Compile, in the background, the MoonLightIPR kernels this machine's scenes have used into OptiX's cache, ahead
    of the preview: after a kit install that changed them, or a driver update, the first preview of each kind of scene
    waited a minute or more for its kernel. The session's --warm (half the processor's threads, at normal priority so that
    a busy machine still lets it finish, one at a time, stopping under 6 GB of free memory) finds the cached ones at once, so it is cheap where nothing
    changed. It gives way while the mouse is down in Modo (warming). Only where MoonLightIPR has been used here (the list is there): a user of other engines is not charged
    for it. The process, or None where it was not started."""
    import subprocess
    # MOONRAY_MODO_MOONLIGHTIPR_WARM=0: none (test runs of Modo).
    if os.environ.get('MOONRAY_MODO_MOONLIGHTIPR_WARM') == '0' or not used_kernels_list().is_file():
        return None
    try:
        folder = directory(runtime if runtime is not None else native.default_runtime())
    except (OSError, ValueError, TypeError):
        return None
    if not supported(folder):
        return None
    try:
        return warming.started(subprocess.Popen([str(folder / EXECUTABLE), '--warm', str(folder / PROGRAM)], cwd=str(folder), env=_own_environment(folder),
                                                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                                creationflags=0x00000008 | 0x08000000))  # detached, no window
    except OSError:
        return None


# What the preview says while a scene is made ready for longer than a second, where the Scene cache is not what it is
# doing (cache_folder.CACHING and LOADING say when it is).
PREPARING = 'Preparing the MoonLightIPR scene'


def overdue(process, run):
    """End a process told to quit that has not, if it is still that run (run: its process ID when told): a QProcess is
    started again for the next run, which must not be ended by the last one's deadline."""
    if process.state() != QtCore.QProcess.NotRunning and process.processId() == run:
        process.kill()

class Packer(QtCore.QThread):
    """A snapshot made into what the session reads, away from Modo's own thread: the snapshot is plain data, and
    making it into bytes asks Modo nothing. Modo is then free to move its view while a followed edit is on its way."""

    def __init__(self, request, known, path, parent=None):
        super().__init__(parent)
        self.request, self.known, self.path = request, set(known), path
        self.outcome = None
        # What a drag's steps are laid over this scene by (moonlightipr_steps), once it is packed.
        self.placed = moonlightipr_steps.Placed(request['snapshot'], request['environment'], request['runtime'])
        # The files the scene is made of, for the next time it is opened (read_ahead): its images as they are made for the session,
        # and its meshes as they are kept packed.
        self.files = []
        # Set when the scene is no longer wanted by the time it is ready: stopped, or the process gone.
        self.abandoned = False

    @forgotten
    def run(self):
        import time
        # When the packing began and ended (the drag report: moonlightipr_session._packed).
        self.began = time.perf_counter(); self.ended = None
        request = self.request
        try:
            from .serialization import WRITING
            from .cache_folder import noting
            from .textures import collect_files
            with WRITING, collect_files(self.files), noting(self.files):
                payload, keys, warnings = moonlightipr_scene.pack(request['snapshot'], request['width'], request['height'],
                    request['environment'], self.known, request['samples'], request['denoise'], request['runtime'], placed=self.placed)
            from .entities import seen_through_vintage, traced_vintage
            # (The first of the three asks little; the last checks every item of the scene.)
            if seen_through_vintage(request['snapshot']) and not traces_glass(request['directory']) and traced_vintage(request['snapshot']):
                warnings = warnings + ["MoonLightIPR draws the *dwVintageCamera's lens as a thin one: its runtime has no program that traces the glass (%s)." % GLASS_PROGRAM]
            self.path.write_bytes(payload)
            self.ended = time.perf_counter()
            self.outcome = (keys, warnings, '')
        except Exception as exc:
            # Said with its kind and where it was raised: a missing key alone read "273" (a report, 2026-12-07), nothing
            # to tell what was missing where.
            import traceback
            frames = traceback.extract_tb(exc.__traceback__)
            where = ' (%s line %d, %s)' % (frames[-1].filename.replace('\\', '/').rsplit('/', 1)[-1], frames[-1].lineno, frames[-1].name) if frames else ''
            said = str(exc)
            self.outcome = (None, None, '%s%s%s' % (type(exc).__name__, ': ' + said if said else '', where))
            try:
                import sys
                print('MoonLightIPR scene not made ready:\n' + ''.join(traceback.format_exception(type(exc), exc, exc.__traceback__)), file=sys.stderr)
            except Exception:
                pass


class Session(QtCore.QObject):
    output = QtCore.Signal(str)
    ready = QtCore.Signal(int)
    memory_image = QtCore.Signal(object)
    # A drag's step is on the screen, how many seconds it took and how long it had been waited for; and when it was taken up (drag_pace).
    stepped = QtCore.Signal(int, float, float)
    taken = QtCore.Signal(int, float)
    acknowledged = QtCore.Signal(int)
    warnings = QtCore.Signal(object)
    failed = QtCore.Signal(str)
    status = QtCore.Signal(str)
    # True while OptiX compiles a kernel its cache does not hold (the first preview of a kind of scene after an install),
    # nothing shown till it is done; False once it is.
    compiling = QtCore.Signal(bool)
    # A texture set to On demand in the Texture Manager is now read finer than it was given (moonlightipr_textures):
    # the scene is to be packed again.
    texture_demand = QtCore.Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.process = QtCore.QProcess(self)
        terminal.watch(self.process, 'MoonLightIPR', resident=True)
        self.process.setProcessChannelMode(QtCore.QProcess.MergedChannels)
        self.process.readyReadStandardOutput.connect(self._read)
        self.process.finished.connect(self._exit)
        self.process.errorOccurred.connect(self._error)
        self.workspace = tempfile.TemporaryDirectory(prefix='MoonLightIPRSession-')
        self.root = Path(self.workspace.name)
        self.latest = None; self.sent = None; self.current = None; self.directory = None; self.toon = None; self.glass = None
        self.held_pack = None
        # The scene last sent whole, which a drag's steps are laid over (moonlightipr_steps.Placed), and whether the session takes them.
        self.whole = None; self.takes_steps = self.takes_cuts = self.takes_poses = False
        # The steps told and not yet answered, by their number: they are told as they are made, and the session takes the newest.
        self.steps = {}
        # Mesh keys the running process is known to hold; their data is not sent again.
        self.known = set()
        self.partial = ''; self.stopping = False; self.closed = False
        # (generation, samples a pixel) of the newest frame the session said it was sending.
        self.samples_now = None
        # The AOV the session gathers (moonlightipr_aovs): its number and the buffer key its frames come under.
        self.aov_now = (0, 'none')
        # The film the beauty goes through (film); None until the first.
        self.film_now = None
        # Held at one moment of the shutter (motion vectors without blur), and that moment.
        self.vectors_now = (0, 0.5)
        # The part of the picture that takes every sample (region), None for all of it.
        self.region_now = None
        # The scene being made ready on another thread, if one is.
        self.packer = None
        self.packer_poll = QtCore.QTimer(self); self.packer_poll.setSingleShot(True); self.packer_poll.setInterval(5)
        self.packer_poll.timeout.connect(self._packed)
        # Finer versions of images being made beside the preview, which goes on without them (conversions.BESIDE): looked at now and then.
        self.finer_poll = QtCore.QTimer(self); self.finer_poll.setSingleShot(True); self.finer_poll.setInterval(250)
        self.finer_poll.timeout.connect(self._finer)
        self.finer_looks = 0
        # Modo ending while a scene is being made ready: the thread is let finish, not cut off under it.
        application = QtCore.QCoreApplication.instance()
        if application is not None: application.aboutToQuit.connect(self._quitting)
        from .idle_release import IdleRelease
        self.idle = IdleRelease(self, self._release_idle, lambda: self.running() and not self.stopping and self.sent is None and self.latest is None and self.packer is None)
        # Whether its process may start now: told by the renderer that runs it, so that two of its processes are never on
        # the graphics card at once (render.Renderer._clear_to_start).
        self.clear_to_start = lambda: True

    def running(self): return self.process.state() != QtCore.QProcess.NotRunning

    def submit(self, snapshot, directory, width, height, environment, generation, samples=256, denoise=True, runtime=None):
        """runtime is the MoonRay folder whose oiiotool converts textures."""
        self.idle.cancel()
        # Its materials keep their places while the scene is open (text_numbers.places), in the steps of a drag as well (step).
        from . import scene_watch
        snapshot = dict(snapshot, _numbers='scene %s' % scene_watch.identity())
        # (What something bends is packed for poses where its program takes them.)
        if '_posed' in snapshot and not takes_poses(directory): del snapshot['_posed']
        request = dict(snapshot=snapshot, directory=Path(directory), width=width, height=height, environment=environment,
                       id=generation, samples=samples, denoise=denoise, runtime=runtime)
        self.latest = self.asked = request
        # The toon and glass-in-alpha switches are read by MoonLightIPR only as it starts: it starts again.
        if self.running() and (request['directory'] != self.directory or native.toon_terminator() != self.toon
                               or native.glass_alpha() != self.glass or native.thin_glass_shadows() != self.thin_glass
                               or native.mirror_outside_total() != self.mirror_past
                               or native.open_mesh_refraction() != self.open_refraction
                               or native.ipr_drag_size() != self.drag_size):
            self.stopping = True; self.process.kill(); return
        if self.stopping: return
        if not self.running(): self._launch()
        else:
            self._tell_temporal()
            if self.sent is None: self._dispatch()

    def _tell_temporal(self):
        """The preferences' Temporal denoiser, to a session that is running: from its next picture on, nothing loaded again."""
        now = native.ipr_temporal()
        if now == getattr(self, 'temporal', now) or not _knows(self.directory, TEMPORAL): return
        self.temporal = now
        self.process.write(b'temporal ' + TEMPORAL + (b' 1\n' if now else b' 0\n'))

    def step(self, snapshot, generation):
        """A drag's next step, asked for as the one before it was (submit): as large, with its samples, by its runtime (render.Renderer.step).
        False where that was no step, or this process takes none: it is submitted, as any scene is."""
        before = getattr(self, 'asked', None)
        if (before is None or not before['snapshot'].get('_drag') or self.closed or self.stopping or not self.running()
                or not getattr(self, 'takes_steps', False)): return False
        numbered = {key: before['snapshot'][key] for key in ('_numbers',) if key in before['snapshot']}
        self.latest = self.asked = dict(before, snapshot=dict(snapshot, **numbered), id=generation)
        if self.sent is None: self._dispatch()
        return True

    def _launch(self):
        request = self.latest
        if not request or self.closed or self.running(): return
        # The MoonRay or XPU2 of the same renderer still ending (killed as this was chosen) is waited for, this one tried
        # again a moment later: never two on the graphics card at once.
        if not self.clear_to_start():
            self._launch_later(); return
        self.partial = ''; self.sent = None; self.known = set(); self._drop_held(True); self.directory = request['directory']
        self.whole = None; self.takes_steps = takes_steps(self.directory); self.takes_cuts = takes_cuts(self.directory); self.takes_poses = takes_poses(self.directory); self.steps = {}
        self.toon = native.toon_terminator()
        self.glass = native.glass_alpha()
        self.thin_glass = native.thin_glass_shadows()
        self.mirror_past = native.mirror_outside_total()
        self.open_refraction = native.open_mesh_refraction()
        self.drag_size = native.ipr_drag_size()
        self.temporal = native.ipr_temporal()
        # A scene made ready for the process before this one left out what that one held.
        self._abandon()
        self._begun = False
        env = QtCore.QProcessEnvironment.systemEnvironment()
        # A child process must not load Modo's Python/Qt libraries.
        for key in ('PYTHONHOME', 'PYTHONPATH', 'QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH'): env.remove(key)
        env.insert('PATH', str(self.directory) + ';' + env.value('PATH', ''))
        # Toon materials lit by their smooth normals on coarse meshes, as MoonRay is (native.toon_terminator).
        env.insert('MOONRAY_MODO_TOON_TERMINATOR', '1' if self.toon else '0')
        # Glass in alpha, as MoonRay has it (native.glass_alpha, tools/port_glass_alpha.py).
        env.insert('MOONRAY_MODO_GLASS_ALPHA', '1' if self.glass else '0')
        # Thin glass lets light through to its shadows (native.thin_glass_shadows, tools/port_thin_glass_shadows.py).
        env.insert('MOONRAY_MODO_THIN_GLASS_SHADOWS', '1' if self.thin_glass else '0')
        # Smooth glass past Total bounces (native.mirror_outside_total, tools/port_mirror_outside_total.py).
        env.insert('MOONRAY_MODO_MIRROR_OUTSIDE_TOTAL', '1' if self.mirror_past else '0')
        # Open meshes refract alike from both sides (native.open_mesh_refraction, tools/port_open_mesh_refraction.py).
        env.insert('MOONRAY_MODO_OPEN_MESH_REFRACTION', '1' if self.open_refraction else '0')
        # How large a drag's pictures are drawn (native.ipr_drag_size, moonlightipr_session.cpp's DragSize).
        env.insert('MOONLIGHTIPR_QUARTER', self.drag_size)
        # And whether each is denoised by the help of the one before it (native.ipr_temporal).
        env.insert('MOONLIGHTIPR_TEMPORAL', '1' if self.temporal else '0')
        if getattr(self, 'of_the_preview', False):
            from . import live_window
            live_window.tell(env)
        self.process.setProcessEnvironment(env); self.process.setWorkingDirectory(str(self.root))
        self.process.setProgram(str(self.directory / EXECUTABLE))
        self.process.setArguments([str(self.directory / PROGRAM)])
        self.status.emit('Starting MoonLightIPR GPU preview')
        self.process.start()
        if self.region_now: self._tell_region()
        self._dispatch()

    def _quitting(self):
        if self.packer is not None:
            self.packer.abandoned = True; self.packer.wait(5000)

    def _abandon(self):
        if self.packer is not None: self.packer.abandoned = True

    def _dispatch(self):
        """Begin making the newest scene ready. One packed at a time, and one sent: a newer one waits in latest. The
        next is packed while the one sent is applied and rendered (held in held_pack, sent the moment it is applied),
        against the meshes the session will know by then: one after the other, a drag's step took its packing (about
        50 ms), the session's applying (20) and its rendering (20) end to end, about ten steps a second (2026-12-16)."""
        request = self.latest
        if not request or self.packer is not None or getattr(self, 'held_pack', None) is not None: return
        if self._step(request): return
        self.latest = None
        known = self.sent['keys'] if self.sent is not None and self.sent.get('keys') is not None else self.known
        self.packer = Packer(request, known, self.root / ('%d.mls' % request['id']), self)
        self.packer.finished.connect(self._packed)
        from . import drag_timing
        self.packer.asked = drag_timing.now()
        self.packer.start()
        if self.__dict__.pop('ahead', False):
            # Modo is about to draw its own views of something new, which would hold the word that this is packed for a second or two (render.AHEAD_WAIT).
            from .render import AHEAD_WAIT
            if self.packer.wait(AHEAD_WAIT): self._packed(); self._push(); return
        # A scene made ready for longer than a second says what it is doing: caching, where the Scene cache did not
        # hold its meshes (a heavy scene's first load, or new meshes); loading from the cache, where all it asked for
        # was kept; else preparing it.
        from . import cache_folder
        worker, missed, found = self.packer, cache_folder.missed(), cache_folder.found()

        def said():
            if self.packer is not worker or self.closed:
                return
            self.status.emit(cache_folder.CACHING if cache_folder.missed() > missed
                             else cache_folder.LOADING if cache_folder.found() > found else PREPARING)
        QtCore.QTimer.singleShot(1000, said)

    def _step(self, request):
        """A drag's step told as that alone, where the session holds the scene it is a step of (moonlightipr_steps): made in a moment, here, with
        no file and no thread, and told at once. The session passes over those a newer one has overtaken by the time it is done with the
        picture before. True: told, or waiting in latest for the scene it belongs to to be applied."""
        whole = getattr(self, 'whole', None)
        if whole is None or not self.takes_steps or not request['snapshot'].get('_drag') or not self.running() or self.stopping: return False
        from . import drag_timing
        began = drag_timing.now()
        try:
            told = moonlightipr_steps.step(whole, request['snapshot'], request['width'], request['height'], request['environment'],
                                           request['samples'], request['denoise'], request['runtime'], cuts=self.takes_cuts, poses=self.takes_poses)
        except (ValueError, KeyError, TypeError, RuntimeError, OSError):
            told = None     # packed whole, it says what is wrong with it
        if told is None: return False
        # (Nor many of them ahead of a session that does not answer.)
        if self.sent is not None or len(self.steps) >= STEPS_AHEAD: return True
        drag_timing.add('pack', drag_timing.now() - began)
        self.latest = None
        self.steps[request['id']] = dict(request, written=drag_timing.now())
        if self.takes_cuts: self._tell(request, 'step %d %s %d %d' % (request['id'], moonlightipr_steps.CUTS.decode('ascii'), whole.id, len(told)), told)
        else: self._tell(request, 'step %d %s %d %s' % (request['id'], moonlightipr_steps.WORD.decode('ascii'), whole.id, told.hex()))
        self._push()
        return True

    def _push(self):
        """What was written for the session goes to it now. Qt sends it only once Modo's thread comes back to its events, behind a move of the mouse
        or a picture of Modo's own view, 10 to 40 ms in a drag; and after something new in the scene, behind Modo's drawing of that."""
        if self.__dict__.get('_pushing') or not self.running(): return
        self._pushing = True        # (Qt may read what the session says meanwhile, which may have the next one written)
        try: self.process.waitForBytesWritten(5)
        finally: self._pushing = False

    def _step_answered(self, generation, applied):
        """The session took a step up, or passed it over for a newer one (applied); or could not lay it over its scene, which has that one and
        those after it packed whole."""
        step = self.steps.pop(generation)
        if applied:
            from . import drag_timing
            drag_timing.add('apply', drag_timing.now() - step['written']); self.acknowledged.emit(generation)
        else:
            if self.whole is not None: self.whole.refused = True
            if self.latest is None and generation == self.current: self.latest = {key: value for key, value in step.items() if key != 'written'}
        self._dispatch()

    def _packed(self):
        worker = self.packer
        if worker is None: return
        # finished may arrive while the thread is still unwinding: it is kept until it has ended.
        if not worker.wait(0):
            self.packer_poll.start(); return
        self.packer_poll.stop()
        self.packer = None
        request, path = worker.request, worker.path
        # A drag's step: before its packing began, the packing, and after it ended (drag_timing).
        from . import drag_timing
        asked, began, ended = getattr(worker, 'asked', None), getattr(worker, 'began', None), getattr(worker, 'ended', None)
        if asked is not None and began is not None and ended is not None:
            now = drag_timing.now()
            drag_timing.add('pack_wait', began - asked); drag_timing.add('pack', ended - began); drag_timing.add('pack_handover', now - ended)
        keys, warnings, error = worker.outcome or (None, None, 'The scene was not made ready')
        worker.deleteLater()
        if self.closed: return
        if worker.abandoned or self.stopping or not self.running():
            disk_work.remove(path)
            if not self.stopping: self._dispatch()
            return
        if error:
            self.failed.emit('MoonLightIPR cannot preview this scene: ' + error); return
        from .conversions import BESIDE
        if BESIDE.busy() and not self.finer_poll.isActive(): self.finer_looks = 0; self.finer_poll.start()
        if not self.__dict__.get('_begun'):
            # The first scene of a process: its files noted for the next time Modo opens it, and read beside the process.
            self._begun = True
            from . import read_ahead
            read_ahead.started(files=dict.fromkeys([program_cache()] + worker.files))
        if self.sent is not None:
            # Packed while the one before is applied: sent once it is (_read).
            self.held_pack = (request, path, keys, warnings, worker.placed)
            return
        self._send(request, path, keys, warnings, worker.placed)

    def _finer(self):
        """The scene packed again (texture_demand) once the finer images it goes on without are made: all of them, or, where there are many, those
        made so far every four seconds."""
        from .conversions import BESIDE
        if self.closed: return
        self.finer_looks += 1
        busy = BESIDE.busy()
        if (not busy or self.finer_looks % 16 == 0) and BESIDE.made(): self.texture_demand.emit()
        if busy: self.finer_poll.start()

    def _drop_held(self, again):
        """A scene packed while the one before was applied, let go: packed against meshes a new process does not hold.
        again: packed anew in its turn, where no newer scene waits."""
        held, self.held_pack = getattr(self, 'held_pack', None), None
        if held is None: return
        disk_work.remove(held[1])
        if again and self.latest is None: self.latest = held[0]

    def _send(self, request, path, keys, warnings, placed=None):
        """Hands a packed scene to the session. placed: what a drag's steps are laid over it by."""
        if self.closed or self.stopping or not self.running():
            disk_work.remove(path)
            return
        self.warnings.emit(warnings)
        self.whole = placed
        if placed is not None: placed.id = request['id']
        from . import drag_timing
        self._tell(request, 'scene %d %s' % (request['id'], path))
        self.sent = dict(request, keys=keys, path=path, written=drag_timing.now())

    def _tell(self, request, line, beside=b''):
        """Tells the session of a scene, whole or as a step (line, and the bytes after it), and what is looked at of it."""
        # The AOV looked at, said before every scene: a session newly started has not been told, and one told already
        # passes it over.
        self.process.write(('aov %d %s\n' % self.aov_now).encode('utf-8'))
        self.process.write(('vectors %d %.6f\n' % self.vectors_now).encode('utf-8'))
        # The display table a followed drag's pictures are drawn through (display_table), said before every scene as the
        # AOV is: the session reads it once.
        table = getattr(self, 'display_table', None)
        # An empty one lets go of it: a display filter is looked at, and has to have the drag's pictures as numbers.
        if table is not None: self.process.write(('display 0 %s\n' % table).encode('utf-8'))
        # And the film they go through (film).
        if getattr(self, 'film_now', ''): self._tell_film()
        self.process.write((line + '\n').encode('utf-8') + beside)
        self.current = request['id']
        # A step of a drag (render.DRAG_SAMPLES): its one frame comes after the next step is sent, so it is shown even
        # though replaced (_read), never older than a frame shown already.
        if (request.get('snapshot') or {}).get('_drag'):
            steps = self.__dict__.setdefault('drag_steps', [])
            steps.append(request['id'])
            del steps[:-STEPS_AHEAD - 1]
        # The picture looked at is said again with every scene: a session newly started has not been told.
        self.process.write(b'view 0 denoised\n' if getattr(self, 'denoised_view', True) else b'view 0 beauty\n')

    def _room(self, line):
        """Where a picture ready to draw is copied to (picture_room), let go of as one comes that is not."""
        room = self.__dict__.get('room')
        if ' display8_' not in line:
            if room is not None: room.let_go()
            return None
        if room is None:
            from .picture_room import Room
            room = self.room = Room()
        return room

    def _read(self):
        """The session's output: frames, events, and what it says of a scene."""
        text = self.process.readAllStandardOutput().data().decode('utf-8', errors='replace')
        self.output.emit(text)
        self.partial += text
        while '\n' in self.partial:
            line, self.partial = self.partial.split('\n', 1)
            if line.startswith(('@@MODO_SHARED ', '@@MODO_LIVE ')):
                try:
                    from .shared_image import receive, shown as live
                    from . import drag_timing
                    reading = drag_timing.now()
                    # (One on the screen already, in a window of its own, is only told of: live_window.)
                    packet = live(line) if line.startswith('@@MODO_LIVE ') else receive(line, self.process.processId(), self._room(line))
                    drag_timing.add('read', drag_timing.now() - reading)
                    # A frame of a scene that has since been replaced is acknowledged but not shown, but for a step of a
                    # drag's, its only frame, sent once the next step is on its way (drag_steps): shown unless a newer
                    # frame has been. And the one shown last comes again through another film, or without one, as the next
                    # scene loads, or once stopped (film).
                    shown = getattr(self, 'frame_shown', -1)
                    fresh = (packet[0] == self.current or (packet[0] in getattr(self, 'drag_steps', ()) and packet[0] > shown)
                             or (packet[0] == shown and getattr(self, 'film_now', None) is not None))
                    if not self.stopping and not self.closed and fresh:
                        self.frame_shown = max(shown, packet[0])
                        self.memory_image.emit(packet)
                except (ValueError, OSError) as exc:
                    # A frame already taken back (shared_image.Withdrawn) is passed over without a word: newer ones follow.
                    from .shared_image import Withdrawn
                    if not isinstance(exc, Withdrawn): self.status.emit('MoonLightIPR frame skipped: ' + str(exc))
                continue
            # What the session says of a scene: its textures made smaller to fit the card, or why it was rejected.
            if line.startswith('MoonLightIPR textures: '):
                said = line[len('MoonLightIPR textures: '):].strip()
                # Kept whole in the computer's memory (out of core), or, where that refused them, made smaller.
                self.status.emit(('MoonLightIPR textures: ' + said if 'computer' in said else 'MoonLightIPR shows textures ' + said) + '.')
                continue
            if line.startswith('MoonLightIPR scene rejected: '):
                self.rejection = line[len('MoonLightIPR scene rejected: '):].strip()
                continue
            if not line.startswith('@@MODO_SESSION '): continue
            parts = line.strip().split()
            if len(parts) == 4 and parts[1] == 'SAMPLES':
                # The samples a pixel of the frame about to come, for the label under the picture.
                try: self.samples_now = (int(parts[2]), int(parts[3]))
                except ValueError: pass
                continue
            if len(parts) == 4 and parts[1] == 'TAKEN':
                try: self.taken.emit(int(parts[2]), float(parts[3]))
                except ValueError: pass
                continue
            if len(parts) in (4, 5) and parts[1] == 'STEP':
                try: self.stepped.emit(int(parts[2]), float(parts[3]) / 1000, float(parts[4]) / 1000 if len(parts) > 4 else 0.0)
                except ValueError: pass
                continue
            if len(parts) >= 4 and parts[1] == 'DEMAND':
                # What the camera read each image at (the Texture Manager's On demand).
                try:
                    from .moonlightipr_textures import take_demand
                    if take_demand([int(v) for v in parts[4:]]):
                        self.texture_demand.emit()
                except (ValueError, IndexError):
                    pass
                continue
            if len(parts) != 3: continue
            try: generation = int(parts[2])
            except ValueError: continue
            if parts[1] in ('COMPILING', 'COMPILED'):
                self.compiling.emit(parts[1] == 'COMPILING')
                continue
            if self.stopping or self.closed: continue
            if parts[1] in ('APPLIED', 'FAILED') and generation in self.steps:
                self._step_answered(generation, parts[1] == 'APPLIED')
            elif parts[1] in ('APPLIED', 'FAILED') and self.sent and generation == self.sent['id']:
                sent, self.sent = self.sent, None
                disk_work.remove(sent['path'])      # (on Modo's thread, up to 0.25 s a step with the disk busy)
                if parts[1] == 'APPLIED':
                    from . import drag_timing
                    if sent.get('written') is not None: drag_timing.add('apply', drag_timing.now() - sent['written'])
                    self.known = sent['keys']; self.acknowledged.emit(generation)
                    # The next, packed meanwhile, sent at once.
                    held, self.held_pack = getattr(self, 'held_pack', None), None
                    if held is not None: self._send(*held)
                else:
                    self.whole = None
                    # Packed against meshes the session did not take: packed again, unless a newer one waits.
                    held, self.held_pack = getattr(self, 'held_pack', None), None
                    if held is not None:
                        disk_work.remove(held[1])
                        if self.latest is None: self.latest = held[0]
                    self.failed.emit(rejected(getattr(self, 'rejection', '')))
                self._dispatch()
            elif parts[1] == 'DONE' and not self.latest and generation == self.current:
                # A render done has nothing to hold (hold).
                self.done = generation
                self.idle.arm()
                self.ready.emit(generation)
        self.partial = self.partial[-65536:]

    def _error(self, error):
        if error == QtCore.QProcess.FailedToStart and not self.stopping and not self.closed:
            self.sent = None; self._drop_held(False)
            self.failed.emit('Cannot start MoonLightIPR: ' + self.process.errorString())

    def _exit(self, code, status):
        self.idle.cancel()
        self._read()
        self.sent = None; self.known = set(); self._drop_held(True)
        # What was being made ready for this process is made ready again for the next, which holds nothing yet.
        if self.packer is not None and not self.packer.abandoned:
            self.packer.abandoned = True
            if self.latest is None: self.latest = self.packer.request
        if self.stopping:
            self.stopping = False
            if self.latest and not self.closed: self._launch()
        elif not self.closed:
            # A session Windows could not start: which DLL it lacked (dll_check), where Windows showed nothing.
            from .dll_check import explain
            why = explain(code, self.process.program())
            self.failed.emit(why or 'MoonLightIPR exited (0x%08X). Refresh to start a new session; see Render Log.' % (code & 0xffffffff))

    def view(self, denoised):
        """Say which picture of a denoised scene is looked at: the denoised one, or the beauty as it is rendered.
        The session has both all the while and sends the one asked for, at once."""
        self.denoised_view = bool(denoised)
        if self.running() and not self.stopping and not self.closed:
            self.process.write(('view %d %s\n' % (self.current or 0, 'denoised' if denoised else 'beauty')).encode('utf-8'))

    def aov(self, kind, key):
        """Look at an AOV (moonlightipr_aovs), its frames sent under key; 0 for the beauty. Every AOV is gathered beside
        the beauty from the start, so the session sends it at once, rendering nothing again."""
        now = (int(kind), str(key) if kind else 'none')
        if now == self.aov_now: return
        self.aov_now = now
        if self.running() and not self.stopping and not self.closed:
            self.process.write(('aov %d %s\n' % now).encode('utf-8'))

    def film(self, told):
        """Have the beauty, or the denoised one where that is looked at (view), go through a dwVintageFilter's film before it is
        sent (told: film_told.line; '' for none), and the picture there is as well, at once. It comes drawn (display8_film) and,
        once no other has come for a moment, in numbers: its own first, then the film's, under the film's buffer. For a
        session that can (shows_film)."""
        if told == (getattr(self, 'film_now', None) or ''): return
        self.film_now = told
        if self.running() and not self.stopping and not self.closed: self._tell_film()

    def region(self, where):
        """Every sample into a region of the picture from now on (its left, top, right and bottom, 0 to 1 from the picture's upper left corner; None: the
        whole picture again), with what is rendered so far kept, there and about it. The picture there is goes on with it, done or not, and
        those that come have it. For a session that takes one (takes_region)."""
        where = tuple(float(v) for v in where) if where else None
        if where == self.region_now: return
        self.region_now = where
        if self.running() and not self.stopping and not self.closed:
            self._tell_region()
            self.done = None; self.idle.cancel()
            self._push()

    def _tell_region(self):
        where = ' %.5f %.5f %.5f %.5f' % self.region_now if self.region_now else ''
        self.process.write(b'region ' + REGIONS + where.encode('ascii') + b'\n')

    def _tell_film(self):
        self.process.write(b'film ' + FILMS + (' %s\n' % self.film_now).encode('utf-8'))

    def again(self):
        """Have the picture looked at sent once more, as it stands: a display filter just chosen is made from it."""
        if self.running() and not self.stopping and not self.closed:
            self.process.write(('aov %d %s\n' % self.aov_now).encode('utf-8'))

    def vectors(self, held, moment=0.5):
        """Hold the scenes that follow at one moment of the shutter (0 its opening, 1 its closing): the motion vectors
        without motion blur. Said with the next scene."""
        self.vectors_now = (1 if held else 0, float(moment))

    def hold(self):
        """Stop sampling where the render stands, its picture kept: the mouse is pressed, and a drag is shown at its
        first samples alone (render.DRAG_SAMPLES). resume takes it up again where nothing was moved. Returns whether
        a render under way was held: none is where none was sent, or the last one is done or still waits its turn. The graphics card is
        woken for the drag that may come, whether or not there was anything to hold."""
        if self.running() and not self.stopping and not self.closed and getattr(self, 'takes_steps', False): self.process.write(b'wake\n'); self._push()
        if (not self.running() or self.stopping or self.closed or self.current is None or self.latest is not None
                or self.packer is not None or getattr(self, 'done', None) == self.current):
            return False
        self.held = self.current
        self.process.write(b'pause\n'); self._push()
        return True

    def resume(self):
        """Sample on from where hold stopped, the scene unchanged (the mouse let go having moved nothing). Returns
        whether it did: not where another scene has been asked for since, which is sampled to the end of its own."""
        held, self.held = getattr(self, 'held', None), None
        if (held is None or held != self.current or not self.running() or self.stopping or self.closed
                or self.latest is not None or self.packer is not None):
            return False
        self.process.write(('continue %d\n' % held).encode('utf-8'))
        return True

    def finish(self):
        """Stop sampling and have what is rendered so far sent as the finished picture. Returns whether there is a
        render under way to finish; if there is, ready is reported as at the end of any render."""
        self.latest = None; self._abandon()
        if not self.running() or self.stopping or self.closed or self.current is None or self.sent is not None:
            return False
        self.process.write(('finish %d\n' % self.current).encode('utf-8'))
        return True

    def stop(self):
        """Stop sampling but keep the process and its loaded meshes, so the next preview starts at once."""
        self.latest = self.asked = None; self.current = None; self._abandon()
        if self.running() and not self.stopping:
            self.process.write(b'pause\n')
            self.idle.arm()

    def _release_idle(self):
        self.release()
        self.status.emit("Idle MoonLightIPR released its GPU memory. Cached images are kept; the next render reloads the scene.")

    def end_now(self):
        """Ended at once, killed rather than asked to quit (release), and not started again after it: another scene is
        current in Modo (render.Renderer._scene_switched), or another process of its renderer is to start
        (Renderer._clear_to_start)."""
        self.idle.cancel()
        self.latest = self.asked = None; self.sent = None; self.current = None; self._drop_held(False); self._abandon()
        if self.running(): self.stopping = True; self.process.kill()

    def _launch_later(self):
        def again():
            try:
                if not self.closed: self._launch()
            except RuntimeError: pass   # deleted meanwhile
        QtCore.QTimer.singleShot(100, again)

    def release(self, grace=5000):
        """End the process and free the GPU, for when another renderer takes over or its scene closes: told to quit,
        and ended outright if it has not within grace milliseconds."""
        self.idle.cancel()
        self.latest = self.asked = None; self.sent = None; self.current = None; self._drop_held(False); self._abandon()
        if not self.running(): return
        self.stopping = True
        if self.process.write(b'quit\n') < 0:
            self.process.kill(); return
        # Ended outright only if it is still the run told to quit (overdue): the process object is kept for the next run,
        # which a scene switch starts at once (the safeguard, panel._fresh_engines_for_scene), and the kill meant for the
        # last run ended that one 5 s in, as "MoonLightIPR exited (0x0000F291)" (the user's Cobra, 2026-12-16).
        process = self.process
        QtCore.QTimer.singleShot(grace, lambda run=process.processId(): overdue(process, run))

    def close(self):
        self.closed = True; self.release(2000)
        if self.packer is not None: self.packer.wait(5000)
        if self.running(): self.process.waitForFinished(2000)
        if self.running(): self.process.kill(); self.process.waitForFinished(2000)
        if not self.running(): self.workspace.cleanup()
