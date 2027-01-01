# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Native Windows renderer discovery and subprocess configuration."""
import contextlib
import contextvars
import os
import sys
import time
import json
import tempfile
from pathlib import Path


# A failed fast runtime stays disabled even in tools without Modo's settings store.
_AVX_ONLY = set()


def set_cpu_instruction_set(value, store=None):
    """Save the usable choice. An explicit AVX2 selection also retries a previously failed build."""
    from .cpu_isa import avx2_supported
    value = 'avx2' if value == 'avx2' and avx2_supported() else 'avx'
    if store is None:
        try:
            from PySide2 import QtCore
            store = QtCore.QSettings('MoonRayForModo', settings_name())
        except (ImportError, AttributeError):
            return value
    store.setValue('cpu_isa', value)
    settings_forget('cpu_isa')
    _DEFAULT_RUNTIME.clear()
    if value == 'avx2':
        _AVX_ONLY.clear()
    # A repaired or newly staged variant may have been unavailable a moment ago.
    for key in list(_RECENT):
        if key[0] == 'isa':
            _RECENT.pop(key, None)
    return value


def cpu_instruction_set():
    """AVX unless the user has chosen AVX2 (General > Processor), which is then kept for them; AVX again where the
    processor lacks AVX2 or the AVX2 build failed to start. The user, 2026-12-19: "make the avx build default since it
    works for everyone. if a user turns it on, then it'll save for that user" (it was AVX2 wherever the processor
    had it)."""
    from .cpu_isa import avx2_supported
    try:
        saved = settings_value('cpu_isa')
    except (ImportError, AttributeError):
        # Native command-line tools can run without Qt: the default.
        return 'avx'
    if saved == 'avx' or (saved == 'avx2' and avx2_supported()):
        return saved
    return set_cpu_instruction_set('avx')


def _isa_failure(code):
    # None means QProcess.FailedToStart. Other eligible failures are the Windows
    # illegal-instruction, invalid-image, missing DLL/entry point and DLL init statuses.
    # A scene failure, cancellation or GPU error must retain its normal handling.
    return code is None or (code & 0xffffffff) in (0xc000001d, 0xc000007b, 0xc0000135, 0xc0000139, 0xc0000142)


def _remember_avx(failed):
    _AVX_ONLY.add(failed)
    set_cpu_instruction_set('avx')
    # Refresh an open General page without opening a dialog or loading Modo in CLI tools.
    notifications = sys.modules.get(__package__ + '.property_notifications')
    if notifications is not None:
        notifications.notify()


def retry_avx(runtime, code):
    if not _isa_failure(code):
        return None
    from .cpu_isa import portable_root
    runtime = Path(runtime)
    root = portable_root(runtime)
    if root == runtime:
        return None
    _remember_avx(runtime)
    return root


def xpu2_program():
    """Select the CPU build independently of XPU2's GPU and device settings."""
    from .cpu_isa import select_xpu2, XPU2_AVX
    directory = xpu2_runtime()
    exe = select_xpu2(directory, prefer_avx2=cpu_instruction_set() == 'avx2')
    return directory / XPU2_AVX if exe in _AVX_ONLY else exe


def retry_xpu2_avx(program, code):
    """Retry only an AVX2 session, without triggering the separate XPU2-to-MoonRay fallback."""
    from .cpu_isa import XPU2_AVX, XPU2_AVX2
    if not program or not _isa_failure(code):
        return False
    program = Path(program)
    if program.name.lower() != XPU2_AVX2 or not (program.parent / XPU2_AVX).is_file():
        return False
    _remember_avx(program)
    return True


def find_runtime(root):
    root = Path(root).expanduser()
    candidates = [root, root / 'bin']
    if root.name.lower() == 'moonray.exe':
        candidates.insert(0, root.parent)
    if candidates[0].name.lower() == 'avx2':
        # A saved preference may point inside a variant removed by an upgrade.
        candidates.append(candidates[0].parent)
    from . import disk_work
    for directory in candidates:
        if disk_work.there(directory / 'moonray.exe'):
            from .cpu_isa import select
            isa = cpu_instruction_set()
            selected = _recent(('isa', str(directory), isa),
                               lambda: select(directory.resolve(), prefer_avx2=isa == 'avx2'))
            return selected.parent if selected in _AVX_ONLY else selected
    raise ValueError('Select the Windows MoonRay folder containing moonray.exe.')


# What a few looks at the runtime's files and PATH's folders found, kept a few seconds (_recent): asked anew at every pass
# of a render, every step of a drag XPU2 RT follows is one (a camera step every ~0.1 s), and each asked the disk some 70
# times, about 24 ms a step on Modo's thread and seconds where the disk was busy (the user's Render Boolean scene,
# 2026-12-18). Those files and folders do not change while Modo runs; the preferences are read anew each time. After those
# seconds they are looked at again on a thread (disk_work), what was found before standing until then.
_RECENT = {}
RECENT_SECONDS = 5.0


def _recent(key, compute):
    import time
    held = _RECENT.get(key)
    if held is None:
        held = _RECENT[key] = (time.monotonic(), compute())
    elif time.monotonic() - held[0] >= RECENT_SECONDS:
        _RECENT[key] = (time.monotonic(), held[1])

        def renew():
            try:
                value = compute()
            except Exception:
                _RECENT.pop(key, None)      # asked again where it is needed, and what is wrong said there
            else:
                if key in _RECENT:          # (else forgotten meanwhile: set_cpu_instruction_set)
                    _RECENT[key] = (time.monotonic(), value)
        from . import disk_work
        disk_work.later(renew)
    return held[1]


def folders_only(path):
    """PATH with only its folders: MoonRay looks through every entry of it for moonray.exe as it starts, and stops with
    "directory iterator cannot open directory: Not a directory" at an entry that is a file (a tester's PATH named
    c:\\Windows\\System32\\cmd.exe). Entries that are not there are dropped too; the order is kept."""
    return _recent(('folders_only', path), lambda: _folders_only(path))


def _folders_only(path):
    kept = []
    for entry in path.split(os.pathsep):
        try:
            if entry.strip() and Path(os.path.expandvars(entry.strip().strip('"'))).is_dir():
                kept.append(entry)
        except (OSError, ValueError):
            pass
    return os.pathsep.join(kept)


# What is asked of the settings where that is noted (settings_asked), in this thread: {setting: as stored}.
_SETTINGS_ASKED = contextvars.ContextVar('moonray_settings_asked', default=None)


@contextlib.contextmanager
def settings_unasked():
    """Settings asked for inside are not noted (settings_asked): those a program is started with, or a Preferences looks
    after itself by. Noted, a kept reading went by the kit's installation and by every one of MoonRay's switches."""
    token = _SETTINGS_ASKED.set(None)
    try:
        yield
    finally:
        _SETTINGS_ASKED.reset(token)


@settings_unasked()
def environment(directory):
    directory = Path(directory)
    env = dict(os.environ)
    # MoonRay's two-stage EXR writer consults TMPDIR (not Windows TEMP).
    env['TMPDIR'] = tempfile.gettempdir()
    # Where a renderer keeps what it makes once and uses again: the Cache folder of the preferences (cache_folder).
    from .cache_folder import root as cache_root
    env['MOONRAY_MODO_CACHE'] = str(cache_root())
    env['REZ_MOONRAY_ROOT'] = _recent(('resolved', str(directory)), lambda: str(directory.resolve()))
    env['PATH'] = str(directory) + os.pathsep + folders_only(env.get('PATH', ''))
    # A paired AVX2 renderer must never pick up plugins from its AVX parent.
    dsos = [directory / 'rdl2dso', directory]
    if directory.name.lower() != 'avx2':
        dsos[1:1] = [directory.parent / 'rdl2dso', directory.parent / 'lib' / 'rdl2dso']
    env['RDL2_DSO_PATH'] = _recent(('dsos', str(directory)), lambda: os.pathsep.join(str(p) for p in dsos if p.is_dir()))
    # Toon materials lit by their smooth normals, not cut into steps along a coarse mesh's faces: read by MoonRay as it
    # starts (a runtime without the patch ignores it).
    env['MOONRAY_MODO_TOON_TERMINATOR'] = '1' if toon_terminator() else '0'
    # And a clean albedo of toon materials for the denoiser's guide (toon_albedo).
    env['MOONRAY_MODO_TOON_ALBEDO'] = '1' if toon_albedo() else '0'
    # The denoiser (denoise.exe, started with this environment too) cleans its guides first (denoise_clean_guides).
    env['MOONRAY_MODO_DENOISE_CLEAN_GUIDES'] = '1' if denoise_clean_guides() else '0'
    # And fog in Cryptomatte, with what lies behind it covered only as much as shows through (crypto_volumes).
    env['MOONRAY_MODO_CRYPTO_VOLUMES'] = '1' if crypto_volumes() else '0'
    # The fog in front of a see-through surface in alpha (fog_alpha), and each Cryptomatte sample counted once
    # (crypto_once).
    env['MOONRAY_MODO_FOG_ALPHA'] = '1' if fog_alpha() else '0'
    env['MOONRAY_MODO_CRYPTO_ONCE'] = '1' if crypto_once() else '0'
    # The preview's display filters made of a tile once its light is in, in vector and XPU modes (settled_filters).
    env['MOONRAY_MODO_SETTLED_FILTERS'] = '1' if settled_filters() else '0'
    # A light seen by a camera ray past every surface, in light path expressions (camera_light_lpe).
    env['MOONRAY_MODO_CAMERA_LIGHT_LPE'] = '1' if camera_light_lpe() else '0'
    # A mesh its placement mirrors, with normals of its own, no longer black (mirrored_meshes).
    env['MOONRAY_MODO_MIRRORED_MESHES'] = '1' if mirrored_meshes() else '0'
    # A VDB's emission grid of single values (temperature, flames) glowing grey (scalar_emission).
    env['MOONRAY_MODO_SCALAR_EMISSION'] = '1' if scalar_emission() else '0'
    # Shadow catchers: a surface that shows the backplate darkened by the shadows on it (backplate).
    env['MOONRAY_MODO_SHADOW_CATCHER'] = '1' if backplate() else '0'
    # Glass in alpha: the sky seen through glass alone is see-through (glass_alpha).
    env['MOONRAY_MODO_GLASS_ALPHA'] = '1' if glass_alpha() else '0'
    # Dense glitter flakes in Vector and XPU renders without a stack overflow (flake_caches).
    env['MOONRAY_MODO_FLAKE_CACHES'] = '1' if flake_caches() else '0'
    # Glass and mirrors limited by Mirror / Refraction bounces alone, not by Total (mirror_outside_total).
    env['MOONRAY_MODO_MIRROR_OUTSIDE_TOTAL'] = '1' if mirror_outside_total() else '0'
    # Open meshes (a plane, a wing) refract the same from both sides (open_mesh_refraction).
    env['MOONRAY_MODO_OPEN_MESH_REFRACTION'] = '1' if open_mesh_refraction() else '0'
    # Thin glass lets light through to its shadows (thin_glass_shadows).
    env['MOONRAY_MODO_THIN_GLASS_SHADOWS'] = '1' if thin_glass_shadows() else '0'
    # A tilt-shift camera's lens tilted, its plane of focus leaning (tilt_shift).
    env['MOONRAY_MODO_TILT_SHIFT'] = '1' if tilt_shift() else '0'
    # Rain volumes scattering by water drops' optics, which makes rainbows (rainbow).
    env['MOONRAY_MODO_RAINBOW'] = '1' if rainbow() else '0'
    # Render Boolean items cut the surfaces they overlap, by signed distance fields (booleans).
    env['MOONRAY_MODO_BOOLEANS'] = '1' if booleans() else '0'
    # Overlapping glass and liquids by each object's Dielectric Priority in XPU2 and MoonLightIPR (dielectrics).
    env['MOONRAY_MODO_DIELECTRICS'] = '1' if dielectrics() else '0'
    # Modo's rounded edges, from the sharp edges the scene carries for each rounding mesh (round_edges).
    env['MOONRAY_MODO_ROUND_EDGES'] = '1' if round_edges() else '0'
    # A displaced polygon mesh's hard edges shaded sharp, as in Modo (displaced_hard_edges).
    env['MOONRAY_MODO_DISPLACED_HARD_EDGES'] = '1' if displaced_hard_edges() else '0'
    # A light seen by the camera alone is seen: Camera Background Color and Image (camera_only_lights).
    env['MOONRAY_MODO_CAMERA_ONLY_LIGHTS'] = '1' if camera_only_lights() else '0'
    # The lights a camera ray sees are looked for from where the ray starts, a lens's point too (lens_lights).
    env['MOONRAY_MODO_LENS_LIGHTS'] = '1' if lens_lights() else '0'
    # A cookie filter (and an IES profile) with no blur lights as it should, not NaN (cookie_unblurred).
    env['MOONRAY_MODO_COOKIE_UNBLURRED'] = '1' if cookie_unblurred() else '0'
    # MoonRay XPU's keys along a turning part's arc: 0, its own 64, until a render gives the camera's (rotation_keys).
    env['MOONRAY_MODO_ROTATION_KEYS'] = '0'
    # A moving part turned about the turn's own axis, not about its origin (rotation_axis).
    env['MOONRAY_MODO_ROTATION_AXIS'] = '1' if rotation_axis() else '0'
    # The Wireframe output 0 to 1 through Dissolve in vector and XPU modes (wireframe_presence).
    env['MOONRAY_MODO_WIREFRAME_PRESENCE'] = '1' if wireframe_presence() else '0'
    # An 8-bit texture turned linear by the sRGB curve, as Modo does, not a power of 2.2 (srgb_curve).
    env['MOONRAY_MODO_SRGB_CURVE'] = '1' if srgb_curve() else '0'
    # PATH entries that are not folders passed over as MoonRay looks for itself (dso_search).
    env['MOONRAY_MODO_DSO_SEARCH'] = '1' if dso_search() else '0'
    # The four overrides of tools/port_source_switches.py, each read by MoonRay as it starts.
    env['MOONRAY_MODO_USD_SPECULAR'] = '1' if usd_specular() else '0'
    env['MOONRAY_MODO_OPAQUE_ALPHA'] = '1' if opaque_alpha() else '0'
    env['MOONRAY_MODO_TRANSMISSION_ROUGHNESS'] = '1' if transmission_roughness() else '0'
    env['MOONRAY_MODO_AUTO_XPU'] = '1' if auto_xpu() else '0'
    env['MOONRAY_MODO_XPU_SCHEDULING'] = xpu_scheduling()
    previews = linux_xpu_previews()
    env['MOONRAY_MODO_LINUX_XPU_COMPLETED_ONLY'] = '1' if previews == 'completed' else '0'
    env['MOONRAY_MODO_LINUX_XPU_LIMIT_PREVIEWS'] = '1' if previews == 'limited' else '0'
    # A child process must not load Modo's Python/Qt libraries into MoonRay.
    for key in ('PYTHONHOME', 'PYTHONPATH', 'QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH', 'MOONRAY_MODO_SESSION', 'MOONRAY_MODO_GENERATION', 'MOONRAY_MODO_COMMAND'):
        env.pop(key, None)
    return env


def arguments(scene, output, threads=0, mode='vectorized'):
    if mode not in ('scalar', 'vector', 'vectorized', 'xpu', 'auto'):
        raise ValueError('Unsupported execution mode')
    args = ['-in', str(Path(scene).resolve()), '-out', str(Path(output).resolve()),
            '-exec_mode', mode]
    args.append('-info')
    threads = render_threads(threads)
    if threads > 0:
        args += ['-threads', str(threads)]
    return args


def low_latency():
    """Whether renders leave Modo room to work (on by default): MoonRay runs below Modo's priority, and, where it is to
    take all the processor, one thread is left over. Measured with a stand-in for Modo's own work beside a render on
    12 threads: as before, it got 93 of its 600 frames in ten seconds, one in twenty over 120 ms late; with MoonRay
    below normal priority, 597, one in twenty at most 11 ms."""
    return _switch('low_latency', 'MOONRAY_MODO_LOW_LATENCY')


def render_threads(threads):
    """The threads MoonRay is told to use: as set, or all but one (low_latency) where it is to take all of them."""
    threads = int(threads)
    if threads > 0 or not low_latency():
        return threads
    cores = os.cpu_count() or 1
    return cores - 1 if cores > 4 else 0


def lower_priority(pid):
    """A renderer the plugin started, below normal priority (low_latency), so that Modo comes first: a render then uses
    what the processor has to spare. Windows only; True where it was lowered."""
    if os.name != 'nt' or not pid or not low_latency():
        return False
    try:
        import ctypes
        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x0200, False, int(pid))   # PROCESS_SET_INFORMATION
        if not handle:
            return False
        try:
            return bool(kernel.SetPriorityClass(handle, 0x4000))   # BELOW_NORMAL_PRIORITY_CLASS
        finally:
            kernel.CloseHandle(handle)
    except (OSError, AttributeError, ValueError):
        return False


_DEFAULT_RUNTIME = {}


def default_runtime():
    supplied = os.environ.get('MOONRAY_MODO_RUNTIME', '')
    if supplied:
        try:
            return str(find_runtime(supplied))
        except ValueError:
            return supplied
    # Looked for once: the kit's runtime does not change while Modo runs (a kit is installed with Modo closed), and the
    # panel asked at every tick, its files looked at on disk each time (2026-12-08).
    if 'found' not in _DEFAULT_RUNTIME:
        _DEFAULT_RUNTIME['found'] = _default_runtime()
    return _DEFAULT_RUNTIME['found']


def _default_runtime():
    installed_config = Path(__file__).resolve().parents[2] / 'runtime.json'
    if installed_config.is_file():
        try:
            return str(find_runtime(json.loads(installed_config.read_text(encoding='utf-8'))['directory']))
        except (OSError, ValueError, KeyError, TypeError):
            pass
    # Source checkout layout and conventional adjacent runtime folder.
    here = Path(__file__).resolve()
    for parent in here.parents:
        for candidate in (parent / 'runtime/native-avx', parent / 'runtime', parent / 'MoonRayRuntime'):
            try:
                return str(find_runtime(candidate))
            except ValueError:
                pass
    return ''


def tool(name, first=None):
    """A program of MoonRay's runtime (maketx.exe, oiiotool.exe) where it is: in first, where given, then the runtime
    chosen in Preview Preferences, then the kit's own (default_runtime), each folder with the folder above it and its
    bin, as releases lay them out. A tester whose kit named a folder that had moved was told to reinstall while the
    program stood in the runtime they had chosen. Raises ValueError naming the folders looked in."""
    roots = [first] if first else []
    try:
        from PySide2 import QtCore
        roots.append(QtCore.QSettings('MoonRayForModo', settings_name()).value('runtime', ''))
    except Exception:
        pass
    roots.append(default_runtime())
    looked = []
    for root in roots:
        if not root:
            continue
        root = Path(str(root)).expanduser()
        if root.name.lower() == 'moonray.exe':
            root = root.parent
        for folder in (root, root / 'bin', root.parent):
            if str(folder) in looked:
                continue
            looked.append(str(folder))
            if (folder / name).is_file():
                if name == 'moonray.exe':
                    return find_runtime(folder) / name
                return folder / name
    raise ValueError('%s was not found in the MoonRay runtime (looked in %s). Choose the MoonRay folder in Preview '
                     'Preferences, or reinstall the kit.' % (name, '; '.join(looked) or 'no runtime is set'))


_INSTALLATION=[]


_KIT_ROOT=[]


def kit_root():
    """The kit's folder, resolved once: resolving it was a fifth of what a drag's steps cost Modo's thread (XPU2 RT's
    drags in Modo, 2026-11-21: 395 path resolutions in 44 ticks), and a kit is installed with Modo closed."""
    if not _KIT_ROOT:_KIT_ROOT.append(Path(__file__).resolve().parents[2])
    return _KIT_ROOT[0]


def installation_id():
    """The installed kit's own mark (runtime.json), read once: a kit is installed with Modo closed. Read at every
    Preferences made, it was a file opened a few times at each step of a drag. A kit without the file (one installed
    by copying, as the personal kit is) is marked '' once, not looked for again at every step."""
    if _INSTALLATION:return _INSTALLATION[0]
    path=kit_root()/'runtime.json'
    try:
        found=json.loads(path.read_text(encoding='utf-8')).get('installation_id','')
    except (OSError,ValueError,TypeError,AttributeError):
        found=''
    _INSTALLATION.append(found)
    return found


def supports_xpu(directory):
    directory=Path(directory)
    return (directory/'shaders/OptixGPUPrograms.ptx').is_file() and any(directory.glob('cudart64_*.dll'))


def default_execution_mode(directory):
    return 'auto'


def _gpu():
    try:
        from . import hardware
        return hardware.gpu()
    except Exception:return ''


def _cpu():
    try:
        from . import hardware
        return hardware.cpu()
    except Exception:return ''


# Rhea's state while its light cache is cold: from RT on, or a light changed, until phase one and phase two have both been
# through (the user, 2026-12-25: 'when Rhea is cold, the status indicator should say "Warming light cache"').
RHEA_COLD='Warming light cache'


def says_rhea(status):
    """Whether a status (execution_status's) is Rhea's own line, shown as it is."""
    return str(status or '').startswith(('Rhea',RHEA_COLD))


def execution_status(log):
    """Read selection and fallback in log order; preparation is not GPU confirmation."""
    result=None
    for line in log.splitlines():
        line=line.lower()
        if 'executing a scalar render' in line: result='Scalar active (%s)'%(_cpu() or 'CPU')
        elif 'executing a vectorized render' in line: result='Vector active (%s)'%(_cpu()+' / AVX' if _cpu() else 'CPU / AVX')
        elif 'executing an xpu render' in line: result='XPU initializing'
        # With what it is running on, where the machine says: the first NVIDIA card and the processor.
        if 'gpu: setup complete' in line: result='XPU active (%s + %s)'%(_gpu() or 'NVIDIA GPU',_cpu() or 'CPU')
        if 'falling back to cpu' in line: result='Vector active (CPU fallback — see Render Log)'
        if 'xpu2 preview session' in line: result='XPU2 active (%s + %s)'%(_gpu() or 'NVIDIA GPU',_cpu() or 'CPU')
        # XPU2 RT (Rhea): the session says which renders each frame when it changes (xpu2_session.cc rheaFits).
        if 'moonray xpu2: realtime by rhea' in line and not says_rhea(result):
            result='XPU2 Rhea active (%s + %s)'%(_gpu() or 'NVIDIA GPU',_cpu() or 'CPU')
        elif "moonray xpu2: frames by xpu2 alone" in line: result='XPU2 active (%s + %s)'%(_gpu() or 'NVIDIA GPU',_cpu() or 'CPU')
        # Rhea's own line (xpu2_session.cc rheaStatus), in place of XPU2's status while Rhea renders realtime (the user,
        # 2026-11-22: "there should be an indicator in the status bar. This would replace the XPU2 render status"): how much
        # of the view its store knew, whether XPU2 is teaching it now, and whether it is cold (RHEA_COLD).
        elif line.startswith('@@modo_xpu2 rhea '):
            parts=line.split()
            try:known,learning=int(parts[2]),parts[3]=='1'
            except (IndexError,ValueError):continue
            result=RHEA_COLD if parts[4:5]==['1'] else 'Rhea · %d%% of the view known%s'%(known,' · learning' if learning else '')
    # XPU2 with safe GPU stacks (use_xpu2_safe_stacks, after a GPU program failed), said for as long as it renders with
    # them: the notice of the failure went with its frame (the user, 2026-12-22: "add it to the status line"), as LGS,
    # larger GPU stacks ("you can make the larger gpu stacks shorter by writing out LGS").
    if result and _SAFE_STACKS and (result.startswith('XPU2') or says_rhea(result)):
        result+=' · LGS'
    return result


def supports_paired_instance_motion(directory):
    """Trust only the exact geometry binaries recorded by runtime staging."""
    root=Path(directory).resolve()
    try:
        signature=tuple((p.stat().st_size,p.stat().st_mtime_ns) for p in
                        (root/'modo-instance-motion.json',root/'RdlInstancerGeometry.dll',root/'librendering_geom.dll'))
    except OSError:return False
    return _paired_instance_capability(str(root),signature)


def pairs_instance_motion(directory):
    """supports_paired_instance_motion as it was found a few seconds ago, for a render's every pass."""
    return _recent(('paired', str(directory)), lambda: supports_paired_instance_motion(directory))


from functools import lru_cache
@lru_cache(maxsize=8)
def _paired_instance_capability(directory,signature):
    import hashlib
    root=Path(directory)
    try:
        data=json.loads((root/'modo-instance-motion.json').read_text(encoding='utf-8'))
        if data.get('version')!=1:return False
        for name in ('RdlInstancerGeometry.dll','librendering_geom.dll'):
            if hashlib.sha256((root/name).read_bytes()).hexdigest()!=data['sha256'][name]:return False
        return True
    except (OSError,ValueError,KeyError,TypeError):return False


def configured_runtime(settings):
    """Apply installed-runtime changes even when importing before opening Preview."""
    stamp = installation_id()
    if stamp and settings.value('runtime_installation') != stamp:
        settings.setValue('previous_runtime', settings.value('runtime', ''))
        settings.setValue('runtime', default_runtime())
        settings.setValue('runtime_installation', stamp)
        settings_forget()
    return find_runtime(str(settings.value('runtime', default_runtime())))


_CRYPTO_LIBS=('libscene_rdl2.dll','librendering_rndr.dll')
def _qt_there():
    """Whether PySide is, where the preview's settings are stored with it. Looked up where it is loaded: an import goes through PySide's own hook each time."""
    if getattr(sys.modules.get('PySide2'), 'QtCore', None) is not None:
        return True
    try:
        from PySide2 import QtCore  # noqa: F401
    except ImportError:
        return False
    return True


def _switch(key, variable, default=True):
    """One of MoonRay's preferences in Modo that MoonRay reads as it starts, on by default (or as default says). Outside
    Modo, from its environment variable as it stands, the default when that is not set."""
    if not _qt_there():
        return os.environ.get(variable, '1' if default else '0') == '1'
    value = settings_value(key, default)
    return str(value).lower() in ('true', '1')


def toon_terminator():
    """Whether toon materials are lit by their smooth normals on coarse meshes."""
    return _switch('toon_terminator', 'MOONRAY_MODO_TOON_TERMINATOR')


def ipr_drag_size():
    """How large MoonLightIPR draws a followed drag's pictures, as its session is told (MOONLIGHTIPR_QUARTER): '1' at half their width and
    height, enlarged as they are denoised, '0' whole, '' as the session finds each drag (the preferences' Drag pictures)."""
    told = os.environ.get('MOONLIGHTIPR_QUARTER')
    if told is not None:
        return told
    return {'full': '0', 'half': '1'}.get(str(_setting('moonlightipr/drag_size', 'auto')), '')


def ipr_temporal():
    """Whether MoonLightIPR denoises a followed drag's pictures by the help of the one before each (the preferences' Temporal denoiser)."""
    told = os.environ.get('MOONLIGHTIPR_TEMPORAL')
    if told is not None:
        return told == '1'
    return _setting('moonlightipr/temporal_denoiser', False) in (True, 'true', 1, '1')


def rotation_keys():
    """Whether MoonRay XPU places a part turning while the shutter is open at the render camera's Rotation Motion Keys
    along its arc (patches/native-windows/features/rotation-keys.patch; camera_motion), as XPU2 does. Off is MoonRay as its source has it: 64
    keys whatever the camera says. MoonRay on the CPU follows the arc exactly either way."""
    return _switch('rotation_keys', 'MOONRAY_MODO_ROTATION_KEYS_ON')


def rotation_axis():
    """Whether a part that turns while the shutter is open turns about the turn's own axis (patches/native-windows/features/rotation-axis.patch),
    in MoonRay (CPU and XPU) and XPU2. Off is MoonRay as its source has it: it turns about its own origin while that
    origin slides along a straight line, so a part modelled with its origin off the axle (a wheel's rim) swings out of
    place. MoonLightIPR turns parts about their middle either way."""
    return _switch('rotation_axis', 'MOONRAY_MODO_ROTATION_AXIS')


def rotation_keys_value(snapshot):
    """MOONRAY_MODO_ROTATION_KEYS for a render of snapshot: its camera's Rotation Motion Keys where the switch is on,
    else 0 (MoonRay's own 64)."""
    if not rotation_keys():
        return '0'
    from .camera_motion import KEYS, values
    camera = (snapshot or {}).get('camera') or {}
    return str(values({KEYS: camera[KEYS]} if KEYS in camera else {})[KEYS])


def light_motion():
    """Whether a light that moves during the shutter is blurred: MoonRay moves one only when its own mb switch is on,
    which it leaves off, and the plugin then sets it (MoonLightIPR follows the same choice)."""
    return _switch('light_motion', 'MOONRAY_MODO_LIGHT_MOTION')


def toon_albedo():
    """Whether MoonRay's albedo output gives a toon material its own colour: the denoiser's guide, which is otherwise
    full of bright specks on toon surfaces, and the denoised picture as noisy as the render."""
    return _switch('toon_albedo', 'MOONRAY_MODO_TOON_ALBEDO')


def denoise_clean_guides():
    """Whether Open Image Denoise cleans the albedo and normal guides first and trusts them (cleanAux), in the
    denoiser of MoonRay's runtime (tools/port_denoise_overrides.py). MoonRay's own uses them as rendered and trusts
    them less, leaving more of the render's noise on textured, bumpy and see-through surfaces. For OptiX the kit cleans
    the albedo of a picture taken through a vintage lens, where it is noisy (denoising.cleaned_guide)."""
    return _switch('denoise_clean_guides', 'MOONRAY_MODO_DENOISE_CLEAN_GUIDES')


def crypto_volumes():
    """Whether fog has mattes of its own in MoonRay's Cryptomatte, and what lies behind it is covered only as much
    as shows through. MoonRay's own leaves fog out, and covers what lies behind it whole."""
    return _switch('crypto_volumes', 'MOONRAY_MODO_CRYPTO_VOLUMES')


def fog_alpha():
    """Whether fog in front of a partly see-through surface is in the picture's alpha. MoonRay's own leaves it out
    there, so that fog in front of a pane against the sky is less opaque than it looks."""
    return _switch('fog_alpha', 'MOONRAY_MODO_FOG_ALPHA')


def camera_light_lpe():
    """Whether a light a camera ray sees past every surface reaches light path expressions, as in MoonRay's scalar mode.
    MoonRay's vector and XPU modes lose it, so that the Environment background output is black. With it on, a PNG,
    TIFF or Targa has the visible environment taken out of its soft edges before its colour is divided by alpha."""
    return _switch('camera_light_lpe', 'MOONRAY_MODO_CAMERA_LIGHT_LPE')


def pbr_validity():
    """Whether renders hold MoonRay's PBR validity output (Preferences > MoonRay > Diagnostics, off by default): green where
    a material's albedo, glass index or metal reflectivity is physically plausible, red where it is not."""
    try:
        from PySide2 import QtCore
    except ImportError:
        return os.environ.get('MOONRAY_MODO_PBR_VALIDITY', '0') == '1'
    return str(QtCore.QSettings('MoonRayForModo', settings_name()).value('pbr_validity', False)).lower() in ('true', '1')


def mirrored_meshes():
    """Whether a mesh its placement mirrors (a negative scale) is turned outward again (tools/port_mirrored_meshes.py).
    MoonRay keeps the faces' order as it moves the vertices, so the mirror turns their winding inward while the mesh's own
    normals stay outward: such a mesh renders black, and one without normals of its own a little wrong. XPU2 follows it."""
    return _switch('mirrored_meshes', 'MOONRAY_MODO_MIRRORED_MESHES')


def scalar_emission():
    """Whether a VDB's emission grid of single values (a temperature or flames grid, as EmberGen, Houdini and Blender write
    them) glows grey, coloured by the volume's incandescence gain mult (tools/port_scalar_emission.py). MoonRay takes only
    an RGB grid and refuses one of single values, so such a fire gives off no light. XPU2 follows it."""
    return _switch('scalar_emission', 'MOONRAY_MODO_SCALAR_EMISSION')


def tilt_shift():
    """Whether MoonRay has a tilt-shift camera (tools/port_tilt_shift.py): TiltShiftCamera, a perspective camera whose lens
    tilts, so that its plane of focus leans (Scheimpflug's rule), and shifts. Off is MoonRay as its source has it, which
    has none: the camera is written as a PerspectiveCamera with the same lens and shift, focused square to the view.
    XPU2 and MoonLightIPR follow it."""
    return _switch('tilt_shift', 'MOONRAY_MODO_TILT_SHIFT')


def rainbow():
    """Whether MoonRay has rain volumes that make rainbows (tools/port_rainbow.py, native-port/volumes/ModoRain): a
    RainVolume's drops scatter the light by Mie theory, per colour channel (rainbow/rainbow_phase.h), so that the sun
    behind the camera shows the bow at 42 degrees, the second at 51 and the dark band between. Off is MoonRay as its
    source has it: every volume scatters by one Henyey-Greenstein lobe, the same for each colour, and a rain volume is a
    grey haze. XPU2 and MoonLightIPR follow it."""
    return _switch('rainbow', 'MOONRAY_MODO_RAINBOW')


def booleans():
    """Whether MoonRay renders Modo's Render Boolean items (tools/port_booleans.py, render_booleans.py): each cuts away
    the surfaces it overlaps as the scene renders, measured by a signed distance field (a primitive's exact one, or a
    mesh's baked on a grid), and the cut shows its inside (the cutter's surface, turned inward, where it is within the mesh
    cut). Off is MoonRay as its source has it, which has no such thing: a Render Boolean cuts nothing."""
    return _switch('booleans', 'MOONRAY_MODO_BOOLEANS')


def dielectrics():
    """Whether XPU2 and MoonLightIPR render overlapping glass and liquids by each object's Dielectric Priority (kit
    dielectrics.py, xpu2/interactive/dielectric_core.h, MoonLightIPR's mediaStep): MoonRay's material priority, which
    MoonRay's own source draws in its scalar mode alone. Off is their source as it has it: priorities are left out, and
    the overlaps render as they are modelled; MoonRay keeps its own, in scalar mode."""
    return _switch('dielectrics', 'MOONRAY_MODO_DIELECTRICS')


def round_edges():
    """Whether Modo's rounded edges render (its materials' Rounded Edge Width, Angle and Round Same Surface Only;
    round_edges.py, rounding/round_core.h, tools/port_round_edges.py): near a sharp edge the shading turns as across a
    circular fillet between its faces. Off is MoonRay as its source has it: every edge as sharp as the mesh. MoonRay, XPU2
    and MoonLightIPR."""
    return _switch('round_edges', 'MOONRAY_MODO_ROUND_EDGES')


def displaced_hard_edges():
    """Whether a displaced polygon mesh keeps its hard edges sharp, as Modo shades them (tools/port_displaced_hard_edges.py).
    MoonRay drops a displaced mesh's own normals and shades it smooth all over from the displaced shape, so a box's
    edges come out round. With it each edge Modo's smoothing angle makes hard is shaded hard after the displacement,
    which is unchanged (the surface stays closed). XPU2 and MoonLightIPR follow it."""
    return _switch('displaced_hard_edges', 'MOONRAY_MODO_DISPLACED_HARD_EDGES')


def camera_only_lights():
    """Whether a light seen by the camera alone shows (tools/port_camera_only_lights.py). MoonRay tests what a camera ray
    sees of a light against the light's lobe visibility, so a light with Visible in Camera on and every other
    visibility off is never seen: the kit's Camera Background (Color or Image) is such a light, and rendered black.
    XPU2 and MoonLightIPR show it either way."""
    return _switch('camera_only_lights', 'MOONRAY_MODO_CAMERA_ONLY_LIGHTS')


def lens_lights():
    """Whether a light the camera sees in front of a surface is looked for from where the camera's ray starts
    (tools/port_lens_lights.py). MoonRay's vector and XPU modes look from the middle of the camera, so through depth of
    field, a dwVintageCamera, an orthographic or a stereo camera the light stands beside its place, and before a half
    see-through surface it can have half its brightness. MoonRay Scalar is right either way; XPU2 is right through a lens
    either way and follows this past a see-through surface."""
    return _switch('lens_lights', 'MOONRAY_MODO_LENS_LIGHTS')


def cookie_unblurred():
    """Whether a cookie filter with no blur takes no blur offset (tools/port_cookie_unblurred.py). MoonRay moves each
    cookie lookup by a random pair times the blur radius, and draws the pair only for a filter with blur: with none
    (the defaults, and every IES profile, which the kit gives MoonRay as a cookie) the pair is whatever memory held, and
    the light came out NaN where it reached. XPU2 and MoonLightIPR were right either way."""
    return _switch('cookie_unblurred', 'MOONRAY_MODO_COOKIE_UNBLURRED')


def wireframe_presence():
    """Whether MoonRay's Wireframe output is weighted by presence in vector and XPU modes, as in scalar mode
    (tools/port_wireframe_presence.py). Those modes wrote a dissolved surface's wireframe at its whole share of the
    pixel and what was seen through it added its own: up to 1.6 through Dissolve 60%, where a wireframe is 0 to 1."""
    return _switch('wireframe_presence', 'MOONRAY_MODO_WIREFRAME_PRESENCE')


def surface_projections():
    """Whether a Shader Tree or graph image laid on by a Texture Locator projection (Planar, Cubic, Cylindrical, Spherical,
    Front) is read at coordinates MoonRay works out at each point it shades (the kit's ModoProjectionMap), as Modo lays
    it: no seam to mend on a spherical or cylindrical one, and a curved projection true on a coarse mesh. Off, or with a
    runtime that has no ModoProjectionMap, the coordinates are baked at the polygons' corners, as before. XPU2 works
    them out at each point too."""
    if not _switch('surface_projections', 'MOONRAY_MODO_SURFACE_PROJECTIONS'):
        return False
    try:
        return (Path(default_runtime()) / 'ModoProjectionMap.so').is_file()
    except Exception:
        return False


def srgb_curve():
    """Whether MoonRay turns an 8-bit texture linear by the sRGB curve, as Modo and MoonLightIPR do
    (tools/port_srgb_curve.py). MoonRay's Image Map raises it to a power of 2.2: 9% darker at 60/255, and a gradient over
    the texture (EasyGrad) carries the difference further. XPU2 follows it."""
    return _switch('srgb_curve', 'MOONRAY_MODO_SRGB_CURVE')


def eight_bit_textures():
    """Whether an 8-bit sRGB image is kept 8-bit for MoonRay, linearized as MoonRay reads it (its Image Map's gamma), as
    MoonRay itself takes 8-bit textures (textures.native_gamma), in a quarter of the memory. Off: made 32-bit float and
    linearized beforehand, as before. XPU2 follows it; MoonLightIPR makes its own images."""
    return _switch('eight_bit_textures', 'MOONRAY_MODO_EIGHT_BIT_TEXTURES')


def dso_search():
    """Whether MoonRay, looking along PATH for moonray.exe as it starts (tools/port_dso_search.py), passes over entries
    that are files or cannot be read, and stops at the first folder holding it. MoonRay's own goes through all of PATH,
    since it compares names without their .exe, and stops with "directory iterator cannot open directory: Not a
    directory" at an entry that is a file. The kit gives MoonRay a PATH of folders only (folders_only) either way."""
    return _switch('dso_search', 'MOONRAY_MODO_DSO_SEARCH')


def crypto_once():
    """Whether each Cryptomatte sample is counted once in MoonRay's vector and XPU modes, where MoonRay's own now
    and then counts a pixel's surface twice."""
    return _switch('crypto_once', 'MOONRAY_MODO_CRYPTO_ONCE')


def settled_filters():
    """Whether MoonRay makes the preview's display filters (a film, a halftone, toon lines) of a tile once all of the tile's light
    is in, in its vector and XPU modes: with XPU at each pass's end, with the beauty of that pass, in vector mode as the
    tile comes to rest. MoonRay's own makes a tile's as soon as its camera rays are sent off, their light still on the
    way: dark squares until the pass after (the user, 2026-12-24: "also XPU seems to leave black squares")."""
    return _switch('settled_filters', 'MOONRAY_MODO_SETTLED_FILTERS')


def usd_specular():
    """Whether a UsdPreviewSurface material in the specular workflow reflects its specular colour; MoonRay's own gives
    that workflow no highlight at all."""
    return _switch('usd_specular', 'MOONRAY_MODO_USD_SPECULAR')


def opaque_alpha():
    """Whether an image with no alpha channel reads as opaque in a texture's alpha; MoonRay's own reads it as 0."""
    return _switch('opaque_alpha', 'MOONRAY_MODO_OPAQUE_ALPHA')


def transmission_roughness():
    """Whether a Dwa material's independent transmission roughness is kept when its surface is mirror smooth;
    MoonRay's own then makes the transmission mirror sharp as well."""
    return _switch('transmission_roughness', 'MOONRAY_MODO_TRANSMISSION_ROUGHNESS')


def scheduling_value(value):
    """Only the explicit Linux choice bypasses the Windows grouping."""
    return 'linux' if value == 'linux' else 'windows'


def xpu_scheduling():
    """Machine preference for native XPU. Command-line tools can select it without Qt."""
    try:
        value = settings_value('xpu_scheduling', 'windows')
    except (ImportError, AttributeError):
        value = os.environ.get('MOONRAY_MODO_XPU_SCHEDULING')
    return scheduling_value(value)


DEFAULT_LINUX_XPU_PREVIEWS = 'limited'


def linux_xpu_previews_from_env(env):
    if env.get('MOONRAY_MODO_LINUX_XPU_COMPLETED_ONLY') == '1':
        return 'completed'
    limited = env.get('MOONRAY_MODO_LINUX_XPU_LIMIT_PREVIEWS')
    if limited in ('0', '1'):
        return 'limited' if limited == '1' else 'periodic'
    return DEFAULT_LINUX_XPU_PREVIEWS


def linux_xpu_previews():
    # Session.submit applies changes on the next Linux XPU request only.
    try:
        value = settings_value('linux_xpu_previews')
        if value in ('periodic', 'limited', 'completed'):
            return value
        # Preserve an explicitly disabled legacy override as Scene FPS.
        if value is None and str(settings_value('linux_xpu_completed_only')).lower() in ('false', '0'):
            return 'periodic'
        return DEFAULT_LINUX_XPU_PREVIEWS
    except (ImportError, AttributeError):
        return linux_xpu_previews_from_env(os.environ)


def auto_xpu():
    """Whether MoonRay's Auto execution mode starts with XPU, falling back where the scene needs what XPU lacks;
    MoonRay's own starts Auto in vector mode."""
    return _switch('auto_xpu', 'MOONRAY_MODO_AUTO_XPU')


def ngon_ears():
    """Whether a flat polygon of more than four corners is ear-clipped whatever its size and whichever way its first
    corners turn (polygons.py), and handed to MoonRay so cut (polygons.cut_mesh), as MoonLightIPR draws it. MoonRay's
    own cut fans one whose first three corners turn against it, or whose area is under a millionth of a square unit, as
    CAD outlines often are: the fan's triangles then lie over each other and the face shows torn."""
    return _switch('ngon_ears', 'MOONRAY_MODO_NGON_EARS')


def bump_node():
    """Whether the MoonShine graph's Bump node bumps (nodes.py, moonlightipr_materials.graph_layers): a height turned
    into the material's normal by the kit's ModoTextureMap, as a Shader Tree Bump layer is. MoonRay has no node of its
    own that does this; off, the node leaves the normal flat."""
    return _switch('bump_node', 'MOONRAY_MODO_BUMP_NODE')


def environment_projections():
    """Whether an environment image or procedural laid by any of Modo's Texture Locator projections (planar, cylindrical,
    cubic, box, light probe, triplanar, a spherical one along X or Z, and the UV, implicit UV and front projections that
    show one colour) renders as Modo renders it (environment_projections.py): the kit lays it into the environment's
    latitude-longitude map, which MoonRay, XPU2 and MoonLightIPR then show. MoonRay's environment light reads a
    latitude-longitude image alone; off, such a layer is left out with a notice, as before."""
    return _switch('environment_projections', 'MOONRAY_MODO_ENVIRONMENT_PROJECTIONS')


def ocean():
    """Whether the MoonShine graph's Ocean and Ocean Foam nodes make an ocean (ocean.py, nodes.expand_ocean): Tessendorf's
    FFT waves worked out by the kit for each frame and given to MoonRay as a VectorDisplacement and images. MoonRay has no
    ocean of its own; off, the surface stays flat and the foam is none."""
    return _switch('ocean', 'MOONRAY_MODO_OCEAN')


def backplate():
    """Whether the kit's Backplate item renders (backplate.py): an HDRI lighting the scene and a backplate photo seen by the
    camera and in reflections, projected onto a ground that catches the shadows (MOONRAY_MODO_SHADOW_CATCHER in MoonRay).
    Off, Backplate items are left out of renders, and Make as Shadow Catcher does nothing."""
    return _switch('backplate', 'MOONRAY_MODO_SHADOW_CATCHER')


def ocean_split():
    """Whether MoonRay is given an Ocean node's waves split (ocean.spaced, nodes.split_ocean): the waves its dicing can
    follow as the displacement, the shorter ones as a normal map over them, as MoonLightIPR shades what its vertices
    cannot follow. Off is MoonRay as its source has it: the whole tile displaces a surface diced at the subdivision
    level's resolution, its small waves lost and its shorter crests creased."""
    return _switch('ocean_split', 'MOONRAY_MODO_OCEAN_SPLIT')


def vdb_blackbody():
    """Whether a VDB shape set to blackbody colour glows in the colours of its temperature grid (entities.resolve_vdb,
    native-port/modo_vdb_grid.cpp --blackbody): the kit adds a colour grid to a copy of the file. MoonRay has no blackbody
    of its own; off, the fire glows grey, coloured by the volume's incandescence gain mult."""
    return _switch('vdb_blackbody', 'MOONRAY_MODO_VDB_BLACKBODY')


def vdb_sequences():
    """Whether a VDB shape with MoonRay's static unticked reads the numbered files beside the one chosen, the one for
    each frame (entities.vdb_sequenced, resolve_vdb), with its frame offset and hold. MoonRay reads one file whatever
    static says; off, as it does."""
    return _switch('vdb_sequences', 'MOONRAY_MODO_VDB_SEQUENCES')


def alembic_import():
    """Whether a mesh Modo's own Alembic import streams (File > Import) is read again from its file by the kit
    (extra_geometry.imported_alembic), with the file's points, faces and velocities. Modo hands a render a mesh of fixed
    size stretched to the file's, without velocities, so a fluid mesh whose faces change renders torn and unblurred;
    off, that mesh is rendered as Modo gives it."""
    return _switch('alembic_import', 'MOONRAY_MODO_ALEMBIC_IMPORT')


# What MoonRay is called in the MoonRay Terminal, by the execution mode it was started in.
ENGINE_NAMES = {'vectorized': 'MoonRay Vector', 'vector': 'MoonRay Vector', 'scalar': 'MoonRay Scalar', 'xpu': 'MoonRay XPU',
                'auto': 'MoonRay Auto'}


# What MoonRay is called in the MoonRay Terminal, by the execution mode it was started in.
ENGINE_NAMES = {'vectorized': 'MoonRay Vector', 'vector': 'MoonRay Vector', 'scalar': 'MoonRay Scalar', 'xpu': 'MoonRay XPU',
                'auto': 'MoonRay Auto'}


def engine_name(mode):
    """MoonRay named by its execution mode (ENGINE_NAMES): MoonRay Vector, MoonRay Scalar, MoonRay XPU or MoonRay Auto."""
    return ENGINE_NAMES.get(str(mode or '').lower(), 'MoonRay')


def source_switches():
    """The MoonRay Source Overrides MoonRay reads as it starts: a session started with others is started again."""
    return (toon_terminator(), toon_albedo(), crypto_volumes(), fog_alpha(), crypto_once(), settled_filters(), camera_light_lpe(), mirrored_meshes(), scalar_emission(), tilt_shift(), rainbow(), booleans(), dielectrics(), round_edges(), dso_search(), backplate(), glass_alpha(), flake_caches()) + (mirror_outside_total(), thin_glass_shadows(), open_mesh_refraction()) + (displaced_hard_edges(), camera_only_lights(), lens_lights(), cookie_unblurred(), wireframe_presence(), srgb_curve(), rotation_keys(), rotation_axis()) + tuple(
        globals()[key]() for key in ('usd_specular', 'opaque_alpha', 'transmission_roughness', 'auto_xpu')) + (xpu2(), xpu2_chain(), __import__('moonray_modo.devices', fromlist=['state']).state(),
        # XPU2 started again with another Rhea radiance cache (Preferences), which it reads as it starts.
        xpu2_rhea_cache(),
        # And with another XPU2 RT engine, read as it starts too: without it, Rhea chosen after XPU2 RT left the session on
        # XPU2's frames while the kit said Rhea (the user, 2026-12-04).
        xpu2_rt_engine())


def binary_geometry():
    """Whether scenes are handed to MoonRay with their geometry's heavy lists as binary (rdlb.py), on by default:
    much quicker to load, the same picture."""
    return _switch('binary_geometry', 'MOONRAY_MODO_BINARY_GEOMETRY')


def drain_tiles():
    """Whether a render stopped by hand, or by Smart Render, finishes the tiles MoonRay's workers are on and ends there
    as a finished frame (the plugin's change to MoonRay, tools/port_drain.py). Off, it is stopped as MoonRay's own stop
    does: at once, the picture kept as it stands, dark or coarse where tiles were being worked on."""
    return _switch('drain_tiles', 'MOONRAY_MODO_DRAIN')


# The preview's settings as last read (settings_value), each kept SETTINGS_FRESH seconds: read from Windows' registry
# at every call, a read took about 8 ms, and the panel's timers and a scene's writing made hundreds of them, which held
# a realtime camera move in a scene of heavy replicators back by seconds (2026-12-08). A write through the kit
# (settings_store) lets go of what is kept at once; one made elsewhere is seen within SETTINGS_FRESH.
SETTINGS_FRESH = 0.5
# While a mouse button is held (a drag: interaction.dragging), up to this long: a step of a camera drag on the Christmas
# Tree came every 0.3 s or so, past SETTINGS_FRESH, and each read every setting from the registry again (3.5 ms each,
# 0.35 s of a 6 s drag; 2026-12-14). Nothing the kit writes is missed: settings_store lets go of what it wrote at once.
SETTINGS_DRAG_FRESH = 10.0
_SETTINGS_HELD = {}
_MISSING = object()


# And for this long after the mouse is let go: the check a released drag reads (panel._live_tick) came 1.5 s after the
# release and read every setting from the registry again (0.4 s of Modo's thread, 2026-12-14).
SETTINGS_AFTER_DRAG = 5.0
_HELD_AT = [None]


def _mouse_held():
    """Whether a mouse button is held (interaction.dragging), where the kit's interaction module is loaded, or was
    within SETTINGS_AFTER_DRAG seconds."""
    interaction = sys.modules.get(__package__ + '.interaction') if __package__ else None
    try:
        if interaction is not None and interaction.dragging():
            _HELD_AT[0] = time.monotonic()
            return True
    except Exception:
        pass
    return _HELD_AT[0] is not None and time.monotonic() - _HELD_AT[0] < SETTINGS_AFTER_DRAG


_STAMPS = {}
STAMP_FRESH = 0.05


def _store_stamp(QtCore, name, key, now):
    """When Windows' registry was last written where a setting is kept, or None where that does not tell whether the setting
    is still what it was read as: a test's stand-in for QSettings, no registry, or written a moment ago (the time goes by
    ticks of some 16 ms: a second write in the same one leaves it as it was)."""
    if getattr(QtCore.QSettings, '__module__', '') != 'PySide2.QtCore':
        return None
    group = key.rpartition('/')[0]
    found = _STAMPS.get((name, group))
    if found is None or now - found[0] >= STAMP_FRESH:
        try:
            import winreg
            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, '\\'.join(['Software', 'MoonRayForModo', name] + group.split('/') * bool(group))) as opened:
                    stamp = winreg.QueryInfoKey(opened)[2]
            except FileNotFoundError:
                stamp = 0  # nothing of it is stored yet
            if (time.time() + 11644473600) * 1e7 - stamp < 1e6:
                stamp = None
        except (ImportError, OSError):
            stamp = None
        found = _STAMPS[(name, group)] = (now, stamp)
    return found[1]


def settings_value(key, default=None):
    """One of the preview's settings (the store settings_name names), kept for SETTINGS_FRESH seconds, and from then on for as
    long as nothing is written where it is stored (_store_stamp): each read of the registry through QSettings takes half a
    millisecond of Modo's thread, and an edit of a material asked for 27."""
    # PySide's QtCore, looked up in sys.modules, and time and sys imported once with the module: imported at each call,
    # through PySide's import hook, they cost about 2 ms a read.
    pyside = sys.modules.get('PySide2')
    QtCore = getattr(pyside, 'QtCore', None) if pyside is not None else None
    if QtCore is None:
        from PySide2 import QtCore
    name = settings_name()
    now = time.monotonic()
    # Kept by the store's kind too: a test's stand-in for QSettings is never answered with what the real one held.
    place = (id(QtCore.QSettings), name, key)
    held = _SETTINGS_HELD.get(place)
    if held is not None and now - held[0] >= SETTINGS_FRESH and held[2] is not None and held[2] == _store_stamp(QtCore, name, key, now):
        held = _SETTINGS_HELD[place] = (now, held[1], held[2])
    if held is None or (now - held[0] >= SETTINGS_FRESH and (now - held[0] >= SETTINGS_DRAG_FRESH or not _mouse_held())):
        stamp = _store_stamp(QtCore, name, key, now)  # asked before the value: a write between the two is seen by the next
        found = QtCore.QSettings('MoonRayForModo', name).value(key, None)
        held = (now, _MISSING if found is None else found, stamp)
        if len(_SETTINGS_HELD) >= 4096:
            _SETTINGS_HELD.clear()
        _SETTINGS_HELD[place] = held
    asked = _SETTINGS_ASKED.get()
    if asked is not None:
        asked[key] = _as_stored(held[1])
    return default if held[1] is _MISSING else held[1]


def _as_stored(value):
    """A setting's value to compare with another day's: None where none is stored (its default then holds)."""
    return None if value is _MISSING else str(value).lower()


def setting_stored(key):
    """How a setting stands, as settings_asked notes it."""
    return _as_stored(settings_value(key, _MISSING))


@contextlib.contextmanager
def settings_asked():
    """What this thread asks of the preview's settings inside, as {setting: how it stood}: what a reading of the scene goes
    by besides the scene itself (scene_reading.read)."""
    before, asked = _SETTINGS_ASKED.get(), {}
    token = _SETTINGS_ASKED.set(asked)
    try:
        yield asked
    finally:
        _SETTINGS_ASKED.reset(token)
        if before is not None:
            before.update(asked)


def settings_forget(key=None):
    """Let go of what is kept of a setting (of all, with no key): it is read again from the store at its next read."""
    if key is None:
        _SETTINGS_HELD.clear()
    else:
        name = settings_name()
        for place in [place for place in _SETTINGS_HELD if place[1:] == (name, key)]:
            _SETTINGS_HELD.pop(place, None)


def settings_name():
    """Where the preview's settings are kept. A test copy of Modo is given a name of its own, so that what a test
    sets (its runtime above all) is never what the user's own Modo reads while the test runs."""
    return os.environ.get('MOONRAY_MODO_PREFERENCES') or 'NativePreview'


def supports_pixel_filters(directory):
    """Whether this runtime's MoonRay has the Gaussian, Triangle and Blackman-Harris pixel filters."""
    import json
    try:return bool(json.loads((Path(directory)/'modo-session.json').read_text(encoding='utf-8')).get('pixel_filters'))
    except (OSError,ValueError,TypeError,AttributeError):return False

def display_filter_classes(directory):
    """The display filters this runtime's MoonRay has: each is a plugin of its own, and an older runtime has one or none."""
    from . import entities
    return list(_recent(('display_filters', str(directory)),
                        lambda: sorted(name for name in entities.classes('displayfilter') if (Path(directory)/(name+'.so')).is_file())))

def glass_alpha():
    """Whether what the camera sees through glass alone to the sky is see-through in the alpha (tools/port_glass_alpha.py):
    a car's windows against the sky. MoonRay counts glass as opaque as paint; off, it does so again."""
    return _switch('glass_alpha', 'MOONRAY_MODO_GLASS_ALPHA')


def flake_caches():
    """Whether MoonRay's glitter, where many flakes fall in a pixel (fine or dense flakes, metallic paint from afar),
    keeps its flake caches off the render threads' stack in Vector and XPU modes (tools/port_flake_caches.py). They made
    a 2.8 MB stack frame, more than a Windows thread's 2 MB, and the render ended with a stack overflow; off, they are on
    the stack again."""
    return _switch('flake_caches', 'MOONRAY_MODO_FLAKE_CACHES')


def mirror_outside_total():
    """Whether bounces through smooth glass and off mirrors go on past Total bounces (max_depth), up to Mirror /
    Refraction, each following one way (reflected or refracted) chosen at random (tools/port_mirror_outside_total.py).
    MoonRay stops them at Total, which (4 unless changed) ended rays inside thick or layered glass, black; off, it does
    so again. MoonRay and XPU2 (MoonLightIPR counts its bounces its own way)."""
    return _switch('mirror_outside_total', 'MOONRAY_MODO_MIRROR_OUTSIDE_TOTAL')


def open_mesh_refraction():
    """Whether a single open sheet (a mesh with an open edge that encloses next to nothing: a plane, a wing) refracts the
    same from both sides, as thin geometry's index of refraction has it (tools/port_open_mesh_refraction.py). MoonRay
    takes a hit on a surface's back as light leaving the solid it bounds, which a sheet has not: hit from behind it bent
    and reflected otherwise, and past about 40 degrees reflected everything, dark. Closed and nearly closed meshes are
    as before. MoonRay, XPU2 and MoonLightIPR. Off by default since 0.6.3.2 (the user's Hyundai: glass modelled as two
    surfaces with no rim between them, a car's windows, is open and encloses next to nothing too, and turned to mirrors)."""
    # Stored as open_sheet_refraction since 0.6.3.2: what 0.6.3 stored as open_mesh_refraction (on, as it was then, for
    # anyone who had touched it) no longer holds, so every installation starts with it off (Preferences lets it go).
    return _switch('open_sheet_refraction', 'MOONRAY_MODO_OPEN_MESH_REFRACTION', default=False)


def thin_glass_shadows():
    """Whether glass with Thin Geometry on lets light through to the shadow it casts, as much as it lets through
    (transmission x its transmission colour), by MoonRay's presence shadows (tools/port_thin_glass_shadows.py;
    presence_shadows turns them on where the scene has such glass). MoonRay's glass casts as dark a shadow as paint; off,
    it does so again."""
    return _switch('thin_glass_shadows', 'MOONRAY_MODO_THIN_GLASS_SHADOWS')


def shadow_catcher_runtime(directory=None):
    """Whether the runtime's MoonRay has shadow catchers (tools/port_shadow_catcher.py): its scene library declares
    modo_shadow_catcher on every material, and one without it refuses a scene that sets it. Off with the switch."""
    if not backplate():
        return False
    try:
        library = tool('libscene_rdl2.dll', directory)
        stat = library.stat()
    except (ValueError, OSError):
        return False
    if not _declares(str(library), stat.st_size, stat.st_mtime_ns, b'modo_shadow_catcher'):
        return False
    # XPU2 reads the same scene with its own runtime's scene library (runtime-xpu2, xpu2/interactive/build_session.py):
    # one older than the catchers drops the attributes with a warning and renders the ground as a plain emissive
    # surface. While XPU2 renders, both must have them.
    if directory is None and xpu2():
        library = xpu2_runtime() / 'libscene_rdl2.dll'
        try:
            stat = library.stat()
        except OSError:
            return False
        return _declares(str(library), stat.st_size, stat.st_mtime_ns, b'modo_shadow_catcher')
    return True


@lru_cache(maxsize=8)
def _declares(path, size, mtime, word):
    """Whether a library holds a name. The compiler may keep a long name in 16-byte pieces (modo_shadow_catcher as
    'modo_shadow_catc' and its last bytes stored apart), so its first 16 bytes count too."""
    try:
        data = Path(path).read_bytes()
    except OSError:
        return False
    return word in data or (len(word) > 16 and word[:16] in data)


def supports_bump_step(directory):
    """Whether this runtime's texture plugin reads a tiled bump image as finely as it is tiled (its bump_step)."""
    import json
    try:return bool(json.loads((Path(directory)/'modo-session.json').read_text(encoding='utf-8')).get('bump_step'))
    except (OSError,ValueError,TypeError,AttributeError):return False

def supports_crypto_categories(directory):
    """Whether this runtime's MoonRay writes more than one Cryptomatte in a render: its libraries are asked, which hold the
    name of the attribute the other mattes are read from where they were built with them (the crypto-categories patches). By
    the hashes in a record beside them (modo-crypto-categories.json) before: a library built anew and put in without its new
    hash had every scene with two Cryptomattes refused, though it writes them (the user, 2026-12-25)."""
    root=Path(directory).resolve()
    try:signature=tuple((p.stat().st_size,p.stat().st_mtime_ns) for p in (root/n for n in _CRYPTO_LIBS))
    except OSError:return False
    return _crypto_capability(str(root),signature)

@lru_cache(maxsize=8)
def _crypto_capability(directory,signature):
    # Read once for the files as they stand (200 MB), not once in every Modo, on its own thread, as RT came on. A no is not
    # kept from one Modo to the next: a file that could not be read just then is no answer.
    from . import kept_answers
    return bool(kept_answers.ask('several cryptomattes '+directory,kept_answers.stamp([],signature),lambda:_crypto_inside(directory),bool))

def _crypto_inside(directory):
    try:return all(b'modo_material_id' in (Path(directory)/n).read_bytes() for n in _CRYPTO_LIBS)
    except OSError:return False


def told(scene, directory):
    """The scene, told what the MoonRay in this folder can do (rdla asks): whether it writes more than one Cryptomatte in a
    render, reads a tiled bump image as finely as it is tiled, has the newer pixel filters, and which display filters it
    has. Every writer of a whole scene tells it: a render, and what is written to be rendered elsewhere (Convert LXO to
    RDL, Package for Render, Rhizome). Those did not until 2026-12-25: a scene with two Cryptomattes was refused there, as
    if MoonRay could not write them, and a Gaussian pixel filter became a cubic one."""
    # (Asked at every pass of a render, each step of a drag among them.)
    said = _recent(('told', str(directory)), lambda: dict(
        _crypto_categories=supports_crypto_categories(directory), _bump_step=supports_bump_step(directory),
        _pixel_filters=supports_pixel_filters(directory), _display_filter_classes=display_filter_classes(directory)))
    scene.update(said, _display_filter_classes=list(said['_display_filter_classes']))
    return scene


# XPU2: its own runtime beside the kit's, chosen in Preferences > MoonRay > XPU2.
def xpu2_runtime():
    """XPU2's runtime: its preview session (moonray_xpu2.exe), GPU programs and the libraries it was built with."""
    return kit_root() / 'runtime-xpu2'


def _setting(key, default):
    return settings_value(key, default) if _qt_there() else default


_XPU2_AVAILABLE=[]


def xpu2_available():
    """Whether the kit holds XPU2's renderer, whichever renders the preview: a Render Animation can ask for it by name.
    Looked at once (a kit is installed with Modo closed): asked at every tick of a drag."""
    if not _XPU2_AVAILABLE:_XPU2_AVAILABLE.append((xpu2_runtime() / 'moonray_xpu2.exe').is_file())
    return _XPU2_AVAILABLE[0]


# XPU2's program for the graphics card that traces a dwVintageCamera's lens (xpu2/interactive/async_lens.cu).
XPU2_LENS_PROGRAM = 'lens/async_lens.ptx'


def xpu2_traces_glass():
    """Whether the kit's XPU2 traces a dwVintageCamera's lens itself: its runtime's record (xpu2-runtime.json) names the
    program that does. One built before it did knows no such camera, and MoonRay renders what is seen through one in its
    place (persistent.vintage_optics)."""
    return _recorded(xpu2_runtime(), XPU2_LENS_PROGRAM)


@lru_cache(maxsize=8)
def _recorded(runtime, program):
    """Whether the record an XPU2 runtime was built with names this GPU program. Read once, as xpu2_available looks once."""
    try:return program in (json.loads((runtime / 'xpu2-runtime.json').read_text(encoding='utf-8'))['programs'] or ())
    except (OSError, ValueError, KeyError, TypeError):return False


def xpu2():
    """Whether XPU2 renders the preview where MoonRay would render on the graphics card: on by default (release 0.5,
    asked 2026-10-28); a choice of MoonRay XPU in the preferences is kept."""
    return str(_setting('xpu2/renderer', 'xpu2')) == 'xpu2' and xpu2_available()


def xpu2_renders(mode='auto'):
    """Whether XPU2 renders a preview in this execution mode: chosen in the preferences, and the mode XPU or Auto. In
    Vector or Scalar mode MoonRay renders it on the processor, with Smart Render and Safe Denoising."""
    return str(mode or 'auto') in ('xpu', 'auto') and xpu2()


def xpu2_chain():
    """Whether XPU2 makes an adaptive render's passes on the graphics card: quicker, without the outlines of the work,
    which are known only where the passes are made on the processor. On unless the user has turned it off."""
    return str(_setting('xpu2/adaptive_chain', 'true')).lower() in ('true', '1')


def xpu2_devices():
    """Which devices XPU2 renders with: 'both' (the processor and the graphics cards, the default), 'gpu' or 'cpu', by
    the devices switched on in Preferences > MoonRay > XPU2 > Device Management (devices.py)."""
    from . import devices
    return devices.mode()


def xpu2_rt_cap():
    """Realtime Adaptive Sampling Cap (Preferences > MoonRay > Preview Window): the most samples a pixel realtime takes
    under XPU2, 0 for none; 30 unless the user has chosen otherwise."""
    value = str(_setting('xpu2/rt_cap', '30'))
    return int(value) if value in ('30', '60') else 0


def xpu2_rt_engine():
    """XPU2 RT's engine (Preferences: XPU2 RT engine): 'rhea' (the default) or 'xpu2'."""
    value = str(_setting('xpu2/rt_engine', 'rhea')).lower()
    return value if value in ('rhea', 'xpu2') else 'rhea'


def xpu2_rhea_cache():
    """Where XPU2 RT (Rhea) keeps what it has learned of a scene for realtime turned on again (Preferences: Rhea radiance
    cache): 'memory' (the default; gone when the scene closes) or 'disk' (a file a scene in the Cache folder's Rhea
    folder, read again after Modo is restarted)."""
    value = str(_setting('xpu2/rhea_cache', 'memory')).lower()
    return value if value in ('memory', 'disk') else 'memory'


# Rhea's looks as Preferences stores them (Rhea style), and as its session is told each (persistent.write_outlines).
RHEA_STYLES = {'live': 'live', 'blend': 'hybrid', 'vanilla': 'vanilla', 'vector': 'vector'}


def rhea_style_stored(value):
    """The Rhea style a stored value stands for: Live materials, the default, where it is none of today's. 'hybrid' was the
    default from 2026-12-09 to 2026-12-23 and stored by every OK of Preferences, so it says nothing of a choice: today's
    default as well (the user, of the new look: "yes make the new look the default"). Hybrid chosen since is 'blend'."""
    value = str(value or '').lower()
    return value if value in RHEA_STYLES else 'live'


def xpu2_rhea_style():
    """Rhea's look (Preferences: Rhea style), as its session is told it: 'live' (the default since 2026-12-23), the light
    alone kept in the radiance cache and the materials drawn for each view, or 'hybrid' where the graphics card cannot;
    'hybrid', the radiance cache where Rhea knows the view and the vector gradient without outlines where it does not;
    'vector', its vector gradient with outlines at full strength; or 'vanilla', the radiance cache as it is, without
    outlines."""
    return RHEA_STYLES[rhea_style_stored(_setting('xpu2/rhea_style', 'live'))]


def xpu2_rhea_outlines():
    """Whether Rhea draws its own outlines over its picture: with the Vector gradient style alone (Preferences: Rhea
    style; the user, 2026-12-05: "outlines were not supposed to be on radiance projection style, only on vector
    gradient"). No switch of their own (the user, 2026-12-03); a Rhea outlines switch left off before is not read."""
    # The hybrid look (the user, 2026-12-09) is told "on" too: Rhea's lit fills where the store has nothing, which it
    # draws with the vector look; Rhea itself draws no lines in it (rhea/object_warp.h, Options::hybrid). So is Live
    # materials, which is drawn as the hybrid look where the graphics card cannot shade it.
    return xpu2_rhea_style() in ('vector', 'hybrid', 'live')


def xpu2_follow_drags():
    """Whether XPU2 RT follows a drag of the viewport's camera step by step (Preferences: XPU2 RT follows drags)."""
    return str(_setting('xpu2/follow_drags', 'false')).lower() in ('true', '1')


def xpu2_shows_film():
    """Whether the kit's XPU2 develops its realtime pictures with a dwVintageFilter's film itself (film_told): its runtime's
    record (xpu2-runtime.json, build_session.py) says so. The realtime of one built before it is the beauty alone."""
    return _film_recorded(xpu2_runtime())


@lru_cache(maxsize=4)
def _film_recorded(runtime):
    """Whether an XPU2 runtime's record names the film. Read once, as xpu2_available looks once."""
    try:return bool(json.loads((runtime / 'xpu2-runtime.json').read_text(encoding='utf-8')).get('film'))
    except (OSError, ValueError, AttributeError):return False


# XPU2's safe GPU stacks (async_gpu.h's GpuLane::safeStacks: each stack half as large again, whole in every scene): on
# after one of its GPU programs failed (persistent.py's fallback), for the rest of this Modo session, so that every XPU2
# started after it has them.
_SAFE_STACKS = False


def gpu_program_failed(reason):
    """Whether XPU2 left a scene because one of its GPU programs failed: CUDA error 700 to 719, as gpu_lane.h's
    Driver::check says it ("CUDA error 719 (an unspecified launch failure, after XPU2's path tracing)"), what a GPU stack
    too small for the card ends in; or the same failure met by OptiX first ("OptiX error 7900 (CUDA failed)", and 7050, a
    launch that failed). A driver without the memory for the stacks is none of these: XPU2 asks it before it launches
    anything (async_gpu.h's holdStacks) and says so, for larger stacks would only ask for more. That was what a tester's
    RTX 4090 left its scenes to MoonRay XPU for, as error 719 (December 2026)."""
    import re
    text = str(reason or '')
    found = re.search(r'CUDA error (\d+)', text)
    return bool(found) and 700 <= int(found.group(1)) <= 719 or bool(re.search(r'OptiX error (?:7050|7900)\b', text))


def xpu2_safe_stacks():
    """Whether XPU2 starts with safe GPU stacks (use_xpu2_safe_stacks)."""
    return _SAFE_STACKS


def use_xpu2_safe_stacks():
    """XPU2 started with safe GPU stacks from now on, in this Modo session."""
    global _SAFE_STACKS
    _SAFE_STACKS = True


def xpu2_environment(runtime):
    """What XPU2's session starts with over environment(runtime): its own libraries and scene classes first, and the
    kit's MoonRay named for what XPU2 leaves to it."""
    root = xpu2_runtime()
    return {'PATH': str(root) + os.pathsep + environment(runtime)['PATH'], 'RDL2_DSO_PATH': str(root),
            'REZ_MOONRAY_ROOT': str(root), 'MOONRAY_XPU2_MOONRAY': str(Path(runtime) / 'moonray.exe'),
            'XPU2_SESSION_CHAIN': '1' if xpu2_chain() else '0',
            # XPU2 RT's engine: Rhea's frames where the scene lets them (rhea/rhea_realtime.h), else XPU2's.
            'XPU2_SESSION_RT_ENGINE': xpu2_rt_engine(),
            # Rhea's outlines and style (Preferences: Rhea style) are told as each frame begins (persistent.write_outlines,
            # draft.txt), so ticking them shows at once; XPU2's picture fades in over Rhea's either way.
            'XPU2_SESSION_RHEA_DRAFT': '0', 'XPU2_SESSION_RHEA_DRAFT_XPU2': '1',
            # Rhea's radiance cache (rhea/rhea_cache.h): in memory or on disk, in the Cache folder's Rhea folder.
            'XPU2_SESSION_RHEA_CACHE': xpu2_rhea_cache(),
            'XPU2_SESSION_RHEA_CACHE_FOLDER': str(__import__('moonray_modo.cache_folder', fromlist=['rhea_folder']).rhea_folder()),
            # Its devices (Preferences > MoonRay > XPU2 > Device Management): 2 both, 1 the graphics cards, 0 the processor,
            # and which cards and processor groups where some are off.
            'XPU2_SESSION_MODE': {'both': '2', 'gpu': '1', 'cpu': '0'}[xpu2_devices()],
            **__import__('moonray_modo.devices', fromlist=['environment']).environment(),
            # XPU2's tessellations kept in the cache folder as the Scene cache says (cache_folder).
            'XPU2_SESSION_GEOMETRY_CACHE': '1' if __import__('moonray_modo.cache_folder', fromlist=['scene_cache']).scene_cache() else '0',
            # Safe GPU stacks after a GPU program failed (use_xpu2_safe_stacks).
            **({'XPU2_SAFE_STACKS': '1'} if _SAFE_STACKS else {})}


def xpu2_shaders_log():
    """Where Compile XPU2 Shaders writes how it is going."""
    return Path(os.environ.get('LOCALAPPDATA', tempfile.gettempdir())) / 'MoonRayForModo' / 'xpu2-shaders.log'


_shaders_asked = [0.0, None]


def _xpu2_shaders_stamp():
    """What the answer of moonray_xpu2 --shaders-compiled hangs on (xpu2_session.cc's shaderStamp), as text: the program and its
    GPU programs, the graphics driver, the marks Compile XPU2 Shaders left, and the settings that name other ones. A card of
    another kind put in under the same driver is not among them: the session itself says so as it starts (makeLane)."""
    from . import kept_answers
    root = xpu2_runtime()
    marks = os.environ.get('XPU2_SHADER_MARKS')
    marks = Path(marks) if marks else Path(os.environ.get('LOCALAPPDATA', tempfile.gettempdir())) / 'MoonRayForModo' / 'xpu2-shaders'
    driver = Path(os.environ.get('SystemRoot', r'C:\Windows')) / 'System32' / 'nvcuda.dll'
    named = sorted((key, value) for key, value in os.environ.items() if key.startswith(('XPU2_', 'OPTIX_')))
    return kept_answers.stamp([root / 'moonray_xpu2.exe'] + sorted(root.glob('*.ptx')) + sorted(root.glob('*/*.ptx')) + [driver] +
                              sorted(marks.glob('*.compiled')), named, xpu2_devices())


def xpu2_shaders_state():
    """Where XPU2's shaders stand by its runtime's marks (moonray_xpu2 --shaders-compiled), asked at most every few seconds:
    ('current', ''), ('stale', why they are out of date, which may be '') or ('none', ''). Only current ones render (persistent),
    and otherwise the preview says where to compile them. That they are current is kept from one Modo to the next while the files
    it hangs on stand as they were (kept_answers): asking starts a program, which held Modo about half a second as RT came on."""
    import time
    if time.monotonic() - _shaders_asked[0] < 5 and _shaders_asked[1] is not None:
        return _shaders_asked[1]
    from . import kept_answers
    result = tuple(kept_answers.ask('xpu2 shaders ' + str(xpu2_runtime()), _xpu2_shaders_stamp(), _xpu2_shaders_asked,
                                    lambda answer: answer[0] == 'current'))
    _shaders_asked[0], _shaders_asked[1] = time.monotonic(), result
    return result


def _xpu2_shaders_asked():
    import subprocess
    exe = xpu2_runtime() / 'moonray_xpu2.exe'
    env = dict(os.environ)
    env.update(xpu2_environment(default_runtime()))
    for key in ('PYTHONHOME', 'PYTHONPATH', 'QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH'):
        env.pop(key, None)
    try:
        done = subprocess.run([str(exe), '--shaders-compiled'], cwd=str(exe.parent), env=env, capture_output=True,
                              timeout=30, creationflags=0x08000000)
        said = done.stdout.decode('utf-8', 'replace')
        return ('current', '') if done.returncode == 0 else ('stale', said.partition('out of date')[2].strip(' :\r\n')) if done.returncode == 4 else ('none', '')
    except (OSError, subprocess.SubprocessError):
        return ('none', '')


def xpu2_shaders_compiled():
    """Whether XPU2's shaders are compiled for these programs and this graphics driver (xpu2_shaders_state)."""
    return xpu2_shaders_state()[0] == 'current'


def xpu2_shaders_unavailable():
    """What a preview says when XPU2 is chosen and its shaders are not ready."""
    return XPU2_OUT_OF_DATE if xpu2_shaders_state()[0] == 'stale' else XPU2_NOT_COMPILED


# What a preview says when XPU2 is chosen and its shaders are not compiled: nothing is rendered.
XPU2_NOT_COMPILED = ("Render unavailable: MoonRay XPU2's shaders not compiled. "
                     "System > Preferences > MoonRay > XPU2 > Device Management > Compile XPU2 Shaders.")
XPU2_OUT_OF_DATE = ("Render unavailable: MoonRay XPU2's shaders out of date. "
                    "System > Preferences > MoonRay > XPU2 > Device Management > Compile XPU2 Shaders.")
