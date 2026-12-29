# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Takes: the finished renders of the preview window, kept to be looked at beside one another.

Each has its picture with all its buffers, the render settings it was made with, how long it took, how many samples its pixels
had and how noisy it is (render_noise). The last ten of a scene are kept until the scene is closed, or Modo; fewer where they
come to more than 4 GB, or the drive has little room. They are the program's, not a window's: a preview window made anew, as a
workspace switched to makes one, has them all.

Plain Python, nothing of Modo's or Qt's: takes_view shows them, panel makes them."""
import math
import os
import shutil
import tempfile
import threading
from pathlib import Path

MOST = 10
# What they may take on the drive together, and the share of the room there is on it.
BYTES = 4 * 1024 ** 3
SHARE = 0.2
PREFIX = 'MoonRayTakes-'
ENGINES = {'moonray': 'MoonRay', 'moonray_ls': 'MoonRay LS', 'xpu2': 'XPU2', 'moonlightipr': 'MoonLightIPR'}
UNKNOWN = '-'

# ---- the settings that make a picture what it is, or its time: by the names Render Settings has them under
COMPARED = ('XPU Sampling', 'XPU2 Sampling', 'MoonLightIPR', 'Bounces', 'Volumes', 'Noise and Filtering', 'Global Switches',
            'Denoising', 'Lighting', 'Camera Background', 'Geometry', 'System')
# Of the system's, those that change a picture or its time.
SYSTEM = ('execution_mode', 'threads', 'bucket_size')
# What another engine's renders have nothing of.
FOREIGN = {'moonray': ('XPU2 Sampling', 'MoonLightIPR'), 'moonray_ls': ('XPU2 Sampling', 'MoonLightIPR'), 'xpu2': ('MoonLightIPR',),
           'moonlightipr': ('XPU Sampling', 'XPU2 Sampling', 'Noise and Filtering')}
# Said together, as an engine takes them (Take.sampling): how it samples, how many samples a pixel, at what noise it stops.
SAMPLING = ('sampling_mode', 'samples', 'min_adaptive_samples', 'max_adaptive_samples', 'target_adaptive_error', 'xpu2_samples',
            'xpu2_noise', 'moonlightipr_render_samples')
# Names that say little apart from their group.
NAMED = {'Bounces': 'Bounces: ', 'Volumes': 'Volumes: ', 'MoonLightIPR': 'MoonLightIPR: ', 'XPU2 Sampling': 'XPU2: ', 'Camera Background': 'Background: '}


def fields(engines=()):
    """(group, setting) of each setting compared, but those none of these engines has."""
    from . import scene_settings
    found = []
    for group, _, entries in scene_settings.GROUPS:
        if group not in COMPARED or (engines and all(group in FOREIGN.get(engine, ()) for engine in engines)):
            continue
        for entry in entries:
            if entry['kind'] in ('button', 'command') or (group == 'System' and entry['key'] not in SYSTEM):
                continue
            found.append((group, entry))
    return found


def label(group, entry):
    before = NAMED.get(group, '')
    return entry['label'] if entry['label'] + ': ' == before else before + entry['label']


def same(one, other):
    """Whether two values of a setting are the same, as far as anyone can set it."""
    if isinstance(one, float) or isinstance(other, float):
        try:
            return math.isclose(float(one), float(other), rel_tol=1e-6, abs_tol=1e-9)
        except (TypeError, ValueError):
            return False
    if isinstance(one, (list, tuple)) and isinstance(other, (list, tuple)):
        return len(one) == len(other) and all(same(a, b) for a, b in zip(one, other))
    return one == other


def words(settings, entry):
    """A setting's value as its control shows it."""
    from . import scene_settings
    value = scene_settings.get(settings, entry)
    if entry['kind'] == 'choice':
        return str(entry['choices'][value][0])
    if entry['kind'] == 'bool':
        return 'On' if value else 'Off'
    if entry['kind'] == 'hex':
        return scene_settings.rgb_to_hex(value)
    if entry['kind'] == 'float':
        return '%g' % round(value, 4)
    if entry['kind'] == 'file':
        return Path(value).name or UNKNOWN
    return str(value) or UNKNOWN


def sampling(engine, settings, snapshot=None, gathering=None, realtime=False):
    """How a render was sampled, as (how, samples a pixel asked for, the noise it stops at): what its engine made of its
    settings. snapshot: the scene as it was rendered, whose settings a low sample render has cut down. gathering: the samples
    MoonLightIPR was given. realtime: as realtime following the scene has it."""
    from . import options
    snapshot = snapshot or {}
    if engine == 'moonlightipr':
        return 'MoonLightIPR', str(gathering or settings.get('moonlightipr', {}).get('render_samples', UNKNOWN)), UNKNOWN
    render = options.render_values(snapshot.get('render_settings') or settings.get('render') or {})
    if engine == 'xpu2':
        from . import xpu2_sampling
        planned = xpu2_sampling.plan(settings, realtime=realtime)
        if planned['generations']:
            return 'Generations', '%d%s' % (planned['average'], '' if planned['exact'] else ' on average'), '%g' % planned['noise'] if planned['noise'] else UNKNOWN
        return 'Uniform', str(planned['average']), UNKNOWN
    if render['sampling_mode'] == 2:
        return 'Adaptive', '%d to %d' % (render['min_adaptive_samples'], render['max_adaptive_samples']), '%g' % render['target_adaptive_error']
    return 'Uniform', str(snapshot.get('_pixel_samples') or int(settings.get('samples', 1)) ** 2), UNKNOWN


# ---- what else of a scene may be another from one take to the next
PARTS = (('camera', 'the camera'), ('lights', 'the lights'), ('materials', 'the materials'), ('objects', 'the objects'), ('filters', 'the display filters'),
         ('time', 'the frame'))
_OF_SCENE = {'camera': 'camera', 'dicing_camera': None, 'lights': 'lights', 'environments': 'lights', 'materials': 'materials',
             'native_materials': 'materials', 'meshes': 'objects', 'extra_geometry': 'objects', 'render_booleans': 'objects', 'frame': 'time'}
_OF_ENTITY = {'camera': 'camera', 'light': 'lights', 'lightfilter': 'lights', 'displayfilter': 'filters'}


# Settings that are worked into the scene as it is read (scene_setup.configure): between two takes that differ in one of them, what
# they are worked into says nothing more.
_WORKED_IN = {'lights': ('Lighting', 'Camera Background'), 'objects': ('Geometry',)}
# A list longer than this is known by a digest of its own.
_LONG = 64


def scene_parts(scene):
    """What tells a scene's camera, lights, materials, objects and display filters from another scene's: a digest of each. Its
    large lists are known by their own (scene_digest.brief), one object at a time: on a thread beside Modo's, it holds Python for
    no longer than one takes."""
    import hashlib
    import json
    from . import entities, scene_digest
    made = {name: hashlib.blake2b(digest_size=16) for name, _ in PARTS}

    def add(name, value):
        made[name].update(json.dumps(scene_digest.brief(value, _LONG), sort_keys=True, default=str).encode('utf-8'))
    for key, name in _OF_SCENE.items():
        held = scene.get(key)
        if name is None or held in (None, [], {}):
            continue
        for value in held if isinstance(held, list) else [held]:
            add(name, value)
    catalog = entities.catalog()
    for entity in scene.get('entities') or []:
        add(_OF_ENTITY.get(catalog.get(entity.get('class'), {}).get('category'), 'objects'), entity)
    return {name: held.hexdigest() for name, held in made.items()}


def lights(scene):
    """How many lights a scene has."""
    from . import entities
    catalog = entities.catalog()
    return len(scene.get('lights') or []) + sum(catalog.get(entity.get('class'), {}).get('category') == 'light' for entity in scene.get('entities') or [])


def changed_parts(one, other):
    """In words, what of the scene changed between two takes: ['the camera', 'the lights']."""
    if not one.parts or not other.parts:
        return []
    apart = {group for group, entry in fields() if words(one.settings, entry) != words(other.settings, entry)}
    return [said for name, said in PARTS if one.parts.get(name) != other.parts.get(name) and not apart.intersection(_WORKED_IN.get(name, ()))]


def listed(names):
    """'the camera, the lights and the objects'."""
    names = list(names)
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1] if names else ''


# ---- numbers as they are read at a glance
def time_words(seconds):
    if seconds is None:
        return UNKNOWN
    if seconds < 9.95:
        return '%.1f s' % seconds
    whole = int(round(seconds))
    if whole < 60:
        return '%d s' % whole
    if whole < 3600:
        return '%d m %02d s' % divmod(whole, 60)
    return '%d h %02d m' % (whole // 3600, whole % 3600 // 60)


def number_words(value):
    """A noise or a count of samples: whole from ten up, and where it is whole."""
    if value is None:
        return UNKNOWN
    return '%d' % round(value) if value >= 9.95 or abs(value - round(value)) < 0.05 else '%.1f' % value


class Take:
    """One render kept. frame: its pictures, as the window's buffers hold a render (buffer_cache): folder, files {buffer: file},
    linear {buffer: (width, height, float RGB)} for those in memory, stored {buffer: (width, height, file of those numbers)},
    runtime and snapshot; the very frame the window shows, while it does."""

    def __init__(self, number, scene, frame, engine, settings, **held):
        self.number, self.scene, self.frame, self.engine, self.settings = number, scene, frame, engine, settings
        self.sampling = held.get('sampling') or (UNKNOWN,) * 3
        self.size = held.get('size')
        # Seconds from the moment the rendering got under way, and with the scene made ready before it.
        self.seconds, self.whole = held.get('seconds'), held.get('whole')
        self.samples, self.noise, self.worst = held.get('samples'), None, None
        # The noise is still being worked out.
        self.measuring = False
        self.parts = {}
        # Spot by spot, its noise and its samples (render_noise.Spots), how many lights its scene has, and what is recommended for it
        # without a denoiser and with one ({denoised: advice.recommend}), once all that is known.
        self.spots, self.lights, self.advised = None, 0, None
        # What it was rendered with: (the take that was advised, the advice), and which advices for itself are set (advice.mark).
        self.tried, self.chosen = None, set()
        # What is in its scene (facts.gather), what the renderer counted of it (facts.Counted) and what was measured of its light
        # (light_shares.Shares), with what went wrong there; what of the scene a limit takes away (facts.advice); and the number the
        # session with its scene loaded has the render under (persistent.Session.measurable).
        self.facts, self.counted, self.shares, self.shares_trouble, self.losses, self.serial = None, None, None, '', [], None
        self.name = held.get('name') or ENGINES.get(engine, engine)
        # A picture kept with Keep Picture, of realtime or of a render that was stopped.
        self.by_hand = bool(held.get('by_hand'))
        # A picture that came drawn, without its numbers: (its buffer, the window's image of it).
        self.drawn = held.get('drawn')
        self.thumbnail = None
        # What its pictures take on the drive, and the room there was on it then.
        self.bytes, self.free = 0, None
        # Why its noise could not be worked out.
        self.trouble = ''
        # Chosen as A: let go of last.
        self.held = False

    def lines(self):
        """What its card says under its number."""
        # As they were counted, else as they were asked for.
        samples = number_words(self.samples) if self.samples is not None else self.sampling[1]
        return ['' if samples == UNKNOWN else samples if samples.endswith('average') else '%s sample%s' % (samples, '' if samples == '1' else 's'),
                time_words(self.seconds) + (', stopped' if self.by_hand else '') if self.seconds is not None else 'kept by hand' if self.by_hand else '',
                'noise ' + number_words(self.noise) if self.noise is not None else 'noise ...' if self.measuring else '']

    def tip(self):
        """All that is known of it, for its card."""
        said = ['Render %d: %s%s' % (self.number, self.name, ', %d x %d' % tuple(self.size) if self.size else '')]
        if self.sampling[0] != UNKNOWN:
            said.append('%s sampling, %s samples a pixel%s' % (self.sampling[0], self.sampling[1], ', target %s' % self.sampling[2] if self.sampling[2] != UNKNOWN else ''))
        if self.seconds is not None:
            said.append('%s %s%s' % ('Stopped after' if self.by_hand else 'Rendered in', time_words(self.seconds), ' (%s with the scene made ready)' % time_words(self.whole)
                                     if self.whole is not None and self.whole - self.seconds >= 1 else ''))
        if self.samples is not None:
            said.append('%s samples a pixel on average' % number_words(self.samples))
        if self.worst is not None:
            said.append('Noise %s on average, %s at the worst spot (in the unit of Target Error; lower is cleaner)' % (number_words(self.noise), number_words(self.worst)))
        return '\n'.join(said)

    def has(self, key):
        frame = self.frame or {}
        return any(key in (frame.get(kind) or {}) for kind in ('files', 'linear', 'stored')) or bool(self.drawn and self.drawn[0] == key)


def rows(one, other):
    """Two takes side by side, as (label, the one's words, the other's, which is better: 0, 1 or None, tip), in two parts: the
    settings that differ, and what came of them."""
    settings = []

    def add(name, first, second, tip=''):
        if first != second:
            settings.append((name, first, second, None, tip))
    add('Rendered by', one.name, other.name)
    if one.size and other.size:
        add('Picture size', *('%d x %d' % tuple(take.size) for take in (one, other)))
    # (What XPU2's generations stop at has a name of its own in Render Settings.)
    for place, name in enumerate(('Sampling', 'Samples a pixel', 'Halt at noise' if one.engine == other.engine == 'xpu2' else 'Target error')):
        add(name, one.sampling[place], other.sampling[place])
    if one.settings and other.settings:
        for group, entry in fields((one.engine, other.engine)):
            if entry['key'] not in SAMPLING:
                add(label(group, entry), words(one.settings, entry), words(other.settings, entry), entry.get('tip') or '')
    results = []

    def result(name, attribute, said, tip, lower=True):
        first, second = (getattr(take, attribute) for take in (one, other))
        texts = [said(value) for value in (first, second)]
        better = None if not lower or None in (first, second) or texts[0] == texts[1] else 0 if first < second else 1
        results.append((name, texts[0], texts[1], better, tip))
    result('Render time', 'seconds', time_words, 'From the moment the rendering got under way: the scene being made ready before it is left out.')
    result('Samples, average', 'samples', number_words, 'Samples a pixel, over the whole picture.', lower=False)
    result('Noise, average', 'noise', number_words, 'Over the whole picture, in the unit of Target Error. Lower is cleaner.')
    result('Noise, worst spot', 'worst', number_words, 'The noisiest 8 by 8 pixels of the picture, in the unit of Target Error. Lower is cleaner.')
    return settings, results


def changes(before, after, engines=()):
    """(group, setting) of the settings compared that two scenes' settings, complete, do not share."""
    from . import scene_settings
    return [(group, entry) for group, entry in fields(engines) if not same(scene_settings.get(before, entry), scene_settings.get(after, entry))]


def said(before, after, then=''):
    """The settings that two scenes' settings do not share, in words: 'Bounces: Presence 0 (16), ...', the value in before (and the word
    then) behind each; '' where they are the same. A file chosen is said to be, not which."""
    return ', '.join('%s chosen' % label(group, entry) if entry['kind'] in ('file', 'text') else
                     '%s %s (%s%s)' % (label(group, entry), words(after, entry), words(before, entry), then) for group, entry in changes(before, after))


def put_back(stored, take):
    """A scene's stored settings with those of a take in their place, but for what its engine has nothing of: (what to store
    {name: value}, [(label, now, then)]), both empty where the scene has them all already."""
    from . import scene_settings
    held = scene_settings._clone(stored)
    before = scene_settings.complete(stored)
    # Twice: one setting may put another out as it goes on (Smart Render and Safe Denoising).
    for _ in range(2):
        for _, entry in changes(scene_settings.complete(held), take.settings, (take.engine,)):
            scene_settings.put(held, entry, scene_settings.get(take.settings, entry))
    after = scene_settings.complete(held)
    changed = [(label(group, entry), words(before, entry), words(after, entry)) for group, entry in changes(before, after, (take.engine,))]
    return ({name: value for name, value in held.items() if name not in stored or stored[name] != value} if changed else {}), changed


def taken_back(stored, before, after):
    """A scene's stored settings without what one change of them did (before, after: all of them on either side of it, complete), as
    put_back gives them. A setting that is something else by now, changed by hand or taken back already, stays as it is."""
    from . import scene_settings
    held, now = scene_settings._clone(stored), scene_settings.complete(stored)
    entries = [(group, entry) for group, entry in changes(before, after) if same(scene_settings.get(now, entry), scene_settings.get(after, entry))]
    for _ in range(2):
        for _, entry in entries:
            scene_settings.put(held, entry, scene_settings.get(before, entry))
    then = scene_settings.complete(held)
    changed = [(label(group, entry), words(now, entry), words(then, entry)) for group, entry in entries]
    return ({name: value for name, value in held.items() if name not in stored or stored[name] != value} if changed else {}), changed


# What showing a kept picture asks of the scene it is of (buffer_cache._display_of, film_view, outputs.display_kind).
LIGHT = ('asset_settings', 'custom_aovs', 'aovs', 'denoising', 'render_settings', 'display', 'width', 'height', 'preview_buffer', '_pixel_samples', '_ipr',
         '_realtime', '_xpu2', '_draft')


def light(snapshot):
    """What of a scene a kept picture needs to be shown, without its meshes and materials."""
    if snapshot.get('_light'):
        return snapshot
    from . import entities
    catalog = entities.catalog()
    held = {key: snapshot[key] for key in LIGHT if key in snapshot}
    held['entities'] = [entity for entity in snapshot.get('entities') or [] if catalog.get(entity.get('class'), {}).get('category') == 'displayfilter']
    held['_light'] = True
    return held


def owner_gone(folder):
    """Whether a temporary folder named for the program that made it (<name>-<process id>-...) was left behind by one that has
    ended."""
    parts = Path(folder).name.split('-')
    if len(parts) < 3 or not parts[1].isdigit() or int(parts[1]) == os.getpid():
        return False
    if os.name != 'nt':
        try:
            os.kill(int(parts[1]), 0)
        except ProcessLookupError:
            return True
        except OSError:
            pass
        return False
    import ctypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    kernel.OpenProcess.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32)
    kernel.CloseHandle.argtypes = (ctypes.c_void_p,)
    kernel.GetExitCodeProcess.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32))
    process = kernel.OpenProcess(0x1000, 0, int(parts[1]))
    if not process:
        # 87: there is no such process. Any other answer, one that may not be looked at, is a process.
        return ctypes.get_last_error() == 87
    try:
        code = ctypes.c_uint32()
        return bool(kernel.GetExitCodeProcess(process, ctypes.byref(code))) and code.value != 259
    finally:
        kernel.CloseHandle(process)


def clear_left(names=(PREFIX, 'MoonRayBuffers-'), parent=None):
    """The folders of pictures left in the temporary folder by a Modo that ended without putting them away, deleted."""
    for folder in Path(parent or tempfile.gettempdir()).iterdir():
        if folder.name.startswith(names) and folder.is_dir() and owner_gone(folder):
            shutil.rmtree(str(folder), ignore_errors=True)


class Store:
    """The takes there are, oldest first. listeners are called with nothing whenever one is made, changed or let go of."""

    def __init__(self):
        self.takes = []
        self.listeners = []
        self.numbers = {}
        self.scenes = {}
        self.directory = None
        # Held while pictures go from one place to another (put_down, leave).
        self.moving = threading.Lock()

    def root(self):
        """A folder of its own, for pictures that no window's buffers keep any more."""
        if self.directory is None:
            self.directory = tempfile.TemporaryDirectory(prefix='%s%d-' % (PREFIX, os.getpid()))
        return Path(self.directory.name)

    def of(self, scene):
        return [take for take in self.takes if take.scene == scene]

    def tell(self):
        for listener in list(self.listeners):
            try:
                listener()
            except Exception:
                pass

    def holds(self, frame):
        """Whether these pictures are a take's."""
        return frame is not None and any(take.frame is frame for take in self.takes)

    def add(self, scene, frame, engine, settings, key=None, **held):
        """A render kept as the newest take of a scene (scene_watch.identity; key: scene_watch.key), and those past the last ten let
        go of."""
        self.numbers[scene] = self.numbers.get(scene, 0) + 1
        self.scenes[scene] = key
        take = Take(self.numbers[scene], scene, frame, engine, settings, **held)
        self.takes.append(take)
        while len(self.of(scene)) > MOST:
            self._let_go(self._oldest(self.of(scene)))
        self.tell()
        return take

    @staticmethod
    def _oldest(takes):
        """The first to go: the oldest that is not chosen as A, never the newest."""
        return next((take for take in takes[:-1] if not take.held), takes[0])

    def _let_go(self, take):
        if take in self.takes:
            self.takes.remove(take)
        folder = (take.frame or {}).get('folder')
        # One in a window's buffers goes with the next look through them (buffer_cache._prune).
        if folder and self.directory is not None and Path(folder).parent == Path(self.directory.name):
            from . import disk_work
            disk_work.later(shutil.rmtree, str(folder), True)
        take.frame = None

    def remove(self, *gone):
        for take in gone:
            self._let_go(take)
        self.tell()

    def drop(self, scene):
        """The takes of a scene that was closed."""
        gone = self.of(scene)
        for take in gone:
            self._let_go(take)
        self.numbers.pop(scene, None)
        self.scenes.pop(scene, None)
        if gone:
            self.tell()

    def closed(self, key):
        """A scene was destroyed (scene_watch.watch, which tells its key; its identity is gone by then)."""
        for scene in [scene for scene, held in self.scenes.items() if held is not None and held == key]:
            self.drop(scene)

    def clear(self):
        """All of them, as Modo ends."""
        for take in list(self.takes):
            take.frame = None
        self.takes = []
        self.numbers.clear()
        self.scenes.clear()
        if self.directory is not None:
            directory, self.directory = self.directory, None
            try:
                directory.cleanup()
            except OSError:
                pass

    def weigh(self, free=None):
        """What the takes come to, kept within what they may: the oldest let go of until it is, the newest never. free: the room
        on the drive, where it is known."""
        most = BYTES if free is None else min(BYTES, SHARE * (free + sum(take.bytes for take in self.takes)))
        gone = False
        while len(self.takes) > 1 and sum(take.bytes for take in self.takes) > most:
            self._let_go(self._oldest(self.takes))
            gone = True
        if gone:
            self.tell()
        return gone

    def folders(self):
        """The folders their pictures are in, which a window's buffers leave alone."""
        return {take.frame['folder'] for take in self.takes if take.frame and take.frame.get('folder')}

    def lighten(self, *current):
        """The scene each take is of let go of, but what showing its picture asks, for all whose picture is none of these any
        more: a car's meshes would stand in memory ten times."""
        for take in self.takes:
            frame = take.frame
            if frame is None or any(frame is held for held in current) or not frame.get('snapshot') or frame['snapshot'].get('_light'):
                continue
            frame['snapshot'] = light(frame['snapshot'])
            frame.pop('takes', None)
            if frame.get('linear'):
                from . import disk_work
                disk_work.later(self.put_down, frame)

    def put_down(self, frame):
        """A take's numbers held in memory written to files as they are, and let go of: ten renders of 1920 by 1080 with a denoised
        picture beside each would hold half a gigabyte. On a thread."""
        with self.moving:
            for key, (width, height, pixels) in list((frame.get('linear') or {}).items()):
                if not self.holds(frame):
                    return
                if key not in frame['files']:
                    folder = Path(frame['folder'])
                    folder.mkdir(parents=True, exist_ok=True)
                    path = folder / (key + '.numbers')
                    path.write_bytes(pixels)
                    frame['stored'] = dict(frame.get('stored') or {}, **{key: (width, height, path)})
                frame['linear'] = {other: held for other, held in frame['linear'].items() if other != key}

    def leave(self, root):
        """A window's buffers close: the takes in their folder (root) moved to one that stays."""
        root = Path(root)
        with self.moving:
            for take in list(self.takes):
                frame = take.frame
                if not frame or not frame.get('folder') or Path(frame['folder']).parent != root:
                    continue
                before = Path(frame['folder'])
                after = self.root() / before.name
                try:
                    if before.is_dir():
                        os.replace(str(before), str(after))
                except OSError:
                    try:
                        shutil.copytree(str(before), str(after))
                    except OSError:
                        self._let_go(take)
                        continue

                def moved(path):
                    return after / Path(path).name if Path(path).parent == before else path
                frame['files'] = {key: moved(path) for key, path in frame['files'].items()}
                frame['stored'] = {key: (width, height, moved(path)) for key, (width, height, path) in (frame.get('stored') or {}).items()}
                frame['folder'] = after


STORE = Store()
