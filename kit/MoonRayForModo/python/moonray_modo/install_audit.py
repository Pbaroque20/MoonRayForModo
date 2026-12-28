# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Whether the kit's files are those of its release, each compared by its SHA-256 (the user, 2026-12-28: "a file-hash
audit next release to make sure there arent any stale files that didn't install").

An update writes over the kit that is there, and Windows lets no file be written over while it is in use: a renderer still
loaded keeps its program and its libraries, Modo its own plug-in. What is left is two versions in one folder, which starts,
and goes wrong where nobody would look for it. A tester's 0.6.4 kept 0.6.3's libOpenImageIO-3.1.dll: neither the
environment's picture nor any texture could be read, on that machine alone.

Every release installs the lists of its files with them, one for the kit and one for the Windows runtime (LISTS, written by
tools/package_development_release.py). They are gone through once after each install, on a thread of its own: the files'
sizes at once, which tell nearly every file of another version, then their contents while nothing renders. What is found
stands among the preview's notices until it is put right, and in Report a Problem; the About window's Check Files does it at
any time. A clean answer is kept (kept_answers) for as long as the lists stay as they were, so that later starts look at
nothing. A kit without the lists of its own version, or of a later build than they are, was not installed from a release and
is left alone."""
import hashlib
import json
import os
import re
import threading
import time
from pathlib import Path

LISTS = re.compile(r'^MoonRayForModo-(\d+(?:\.\d+)*)-(kit|windows-runtime)-manifest\.json$')
KIT, WINDOWS = 'kit', 'windows-runtime'
# How the lists name the kit's own folder.
FOLDER = 'MoonRayForModo/'
BUILD = 'python/moonray_modo/BUILD.txt'
RUNTIME = 'runtime/'
AVX2 = 'runtime/avx2/'
# Installed with the kit and written again by it, or by Modo.
OWN = ('layout.cfg', 'runtime.json', 'moonray_keys.cfg')
# What could be loaded without being in a list: the programs and plug-ins of these folders.
PROGRAMS = ('.exe', '.dll', '.so', '.proxy', '.lx', '.ptx')
FOLDERS = ('bin', 'runtime', 'runtime/avx2', 'runtime/moonlightipr', 'runtime-xpu2')
# How long after the preview opens the files' contents are read, and how long a render may hold that up (seconds).
SETTLED = 20.0
HELD_UP = 300.0
BLOCK = 1 << 20


def kit_root():
    return Path(__file__).resolve().parents[2]


def kit_version():
    from . import __version__
    return __version__


def lists(folder):
    """The release lists in a folder: {(part, version): path}."""
    try:
        found = [(LISTS.match(name), name) for name in os.listdir(str(folder))]
    except OSError:
        return {}
    return {(match.group(2), match.group(1)): Path(folder) / name for match, name in found if match}


def read(path):
    """A list as {'version', 'build', 'files': {path in the kit's folder: (SHA-256, bytes)}}; None where it cannot be read."""
    try:
        held = json.loads(Path(path).read_text(encoding='utf-8'))
        files = {name[len(FOLDER):]: (str(entry['sha256']), int(entry['bytes'])) for name, entry in held['files'].items()
                 if name.startswith(FOLDER) and name[len(FOLDER):] not in OWN}
        return {'version': str(held['version']), 'build': int(held.get('build') or 0), 'files': files} if files else None
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def released(root, version=None):
    """The kit's own list, of the version it is; None where it was not installed from a release."""
    root = Path(root)
    path = lists(root).get((KIT, version or kit_version()))
    listed = read(path) if path else None
    try:
        # A development build put over a release: its files are newer than the list on purpose.
        if listed and listed['build'] and int((root / BUILD).read_text(encoding='ascii').strip()) > listed['build']:
            return None
    except (OSError, ValueError):
        pass
    return listed


def of_runtime(folder, version):
    """The list of the Windows runtime installed in a folder: this version's, else the newest there; None where there is none."""
    there = {held: path for (part, held), path in lists(folder).items() if part == WINDOWS}
    if not there:
        return None
    return read(there[version] if version in there else there[max(there, key=lambda held: tuple(map(int, held.split('.'))))])


def runtime_in_use(root, chosen=''):
    """The runtime folder renders use where it is not the kit's own (the MoonRay folder of the preferences); None where it is."""
    if not chosen:
        return None
    from .cpu_isa import portable_root
    folder = Path(str(chosen)).expanduser()
    if folder.name.lower() == 'moonray.exe':
        folder = folder.parent
    if not (folder / 'moonray.exe').is_file() and (folder / 'bin' / 'moonray.exe').is_file():
        folder = folder / 'bin'
    folder = portable_root(folder)
    own = Path(root) / 'runtime'
    try:
        same = os.path.samefile(str(folder), str(own))
    except OSError:
        same = os.path.normcase(os.path.abspath(str(folder))) == os.path.normcase(os.path.abspath(str(own)))
    return None if same or not (folder / 'moonray.exe').is_file() else folder


def shared(folder):
    """The AVX2 renderer's files that are the AVX renderer's own, which no download holds twice (cpu_isa.complete), as {path in
    the kit's folder: SHA-256}: all of them once they were put in, else those there are. folder: the runtime's."""
    from . import cpu_isa
    there = Path(folder) / 'avx2'
    try:
        files = json.loads((there / cpu_isa.SHARED).read_text(encoding='utf-8'))['files']
        whole = (there / cpu_isa.DONE).is_file()
        return {AVX2 + name: str(sha) for name, sha in files.items() if whole or (there / name).is_file()}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def digest(path, pause=None):
    held = hashlib.sha256()
    with open(str(path), 'rb') as f:
        for block in iter(lambda: f.read(BLOCK), b''):
            held.update(block)
            if pause is not None:
                pause()
    return held.hexdigest()


def wanted(root, chosen='', version=None):
    """What should be where, for a kit installed from a release: ({path in the kit's folder: (the file, its SHA-256, its bytes,
    None where not said)}, the runtime folder in use where it is not the kit's own, the version of the Windows runtime where it is
    another than the kit's); None for a kit that was not installed from one."""
    root, version = Path(root), version or kit_version()
    kit = released(root, version)
    if kit is None:
        return None
    files = {name: (root / name, sha, size) for name, (sha, size) in kit['files'].items()}
    elsewhere = runtime_in_use(root, chosen)
    own = of_runtime(root, version)
    # XPU2's folder is always the kit's; the rest of the runtime is where the preferences say.
    used, folder = (own, root / 'runtime') if elsewhere is None else (of_runtime(elsewhere.parent, version), elsewhere)
    other = ''
    for listed, mine in ((own, False), (used, True)):
        if listed is None:
            continue
        if listed['version'] != version:
            other = other or listed['version']
            continue
        for name, (sha, size) in listed['files'].items():
            if name.startswith(RUNTIME) == mine:
                files[name] = (folder / name[len(RUNTIME):] if mine else root / name, sha, size)
    if used is not None and used['version'] == version:
        for name, sha in shared(folder).items():
            files.setdefault(name, (folder / name[len(RUNTIME):], sha, None))
    return files, elsewhere, other


def audit(root=None, chosen='', contents=True, each=None, pause=None, stop=None, version=None):
    """What is not as released, or None for a kit that was not installed from a release: {'version', 'checked', 'missing',
    'different', 'unread' (paths in the kit's folder), 'extra' (programs and plug-ins nobody listed), 'elsewhere' (the
    runtime in use, where it is not the kit's own), 'runtime' (the Windows runtime's version, where it is another than the
    kit's), 'contents'}. contents False: by the files' sizes alone. each(done, of all): told as it goes; pause(): called
    between blocks; stop(): true to leave off, with None."""
    root = Path(root) if root else kit_root()
    listed = wanted(root, chosen, version)
    if listed is None:
        return None
    files, elsewhere, other = listed
    found = {'version': version or kit_version(), 'checked': 0, 'missing': [], 'different': [], 'unread': [], 'extra': [],
             'elsewhere': str(elsewhere) if elsewhere is not None else '', 'runtime': other, 'contents': bool(contents)}
    for number, (name, (path, sha, size)) in enumerate(sorted(files.items())):
        if stop is not None and stop():
            return None
        try:
            there = os.stat(str(path)).st_size
            if size is not None and there != size or contents and digest(path, pause) != sha:
                found['different'].append(name)
        except FileNotFoundError:
            found['missing'].append(name)
        except OSError:
            found['unread'].append(name)
        found['checked'] += 1
        if each is not None:
            each(number + 1, len(files))
    if not other:
        found['extra'] = extra(root, files, elsewhere)
    return found


def extra(root, files, elsewhere=None):
    """The programs and plug-ins that are in the kit's folders and in no list: an older version's, mostly."""
    from . import cpu_isa
    runtime = Path(elsewhere) if elsewhere is not None else Path(root) / 'runtime'
    known = {name.lower() for name in files}
    try:
        # (The AVX2 renderer's shared files, whether or not they were put in.)
        own = json.loads((runtime / 'avx2' / cpu_isa.SHARED).read_text(encoding='utf-8'))['files']
        known |= {(AVX2 + name).lower() for name in own}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    left = []
    for folder in FOLDERS:
        if not any(name.startswith(folder + '/') for name in files):
            continue    # nothing is said of it: no list for it here
        place = runtime / folder[len(RUNTIME):] if (folder + '/').startswith(RUNTIME) else Path(root) / folder
        try:
            names = sorted(entry.name for entry in os.scandir(str(place)) if entry.is_file())
        except OSError:
            continue
        left += [folder + '/' + name for name in names
                 if name.lower().endswith(PROGRAMS) and (folder + '/' + name).lower() not in known]
    return left


def wrong(found):
    """The files that are not as released, those not there first."""
    return found['missing'] + found['different'] if found else []


def whole(found):
    """Whether everything is there and of the one version."""
    return bool(found) and not wrong(found) and not found['unread'] and not found['runtime']


def mend(root, chosen, found):
    """Put back the AVX2 renderer's shared files among those not as released, from the AVX renderer beside it, which holds
    the same: cpu_isa.complete puts them in once and does not look again, so that no install would bring them back. True
    where it did."""
    from . import cpu_isa
    root = Path(root)
    folder = (runtime_in_use(root, chosen) or root / 'runtime')
    if not set(shared(folder)).intersection(wrong(found)):
        return False
    try:
        (folder / 'avx2' / cpu_isa.DONE).unlink()
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return cpu_isa.complete(folder / 'avx2')


def _some(names, most):
    return ', '.join(names[:most]) + (' and %d more' % (len(names) - most) if len(names) > most else '')


def notice(found, most=4):
    """What the preview says of an install that is not whole; '' where it is."""
    if not found or not (wrong(found) or found['runtime']):
        return ''
    version, bad = found['version'], wrong(found)
    trouble = 'Renders can fail or come out wrong. '
    again = 'Close Modo, end any moonray or moonlightipr program the Task Manager still lists, and install %s again.' % version
    if found['elsewhere'] and (found['runtime'] or bad and all(name.startswith(RUNTIME) for name in bad)):
        said = ('is of %s' % found['runtime'] if found['runtime'] else
                'is not whole: %d of its files are missing or of another version (%s)' % (len(bad), _some(bad, most)))
        return ('This kit is MoonRay for Modo %s, but the MoonRay folder chosen in the preferences, %s, %s. %sChoose the runtime '
                "folder inside the kit's own folder." % (version, found['elsewhere'], said, trouble))
    parts = []
    if found['runtime']:
        parts.append('its Windows runtime is of %s' % found['runtime'])
    if found['different']:
        one = len(found['different']) == 1
        parts.append('%d %s of another version (%s)' % (len(found['different']), 'file is' if one else 'files are', _some(found['different'], most)))
    if found['missing']:
        one = len(found['missing']) == 1
        parts.append('%d %s missing (%s)' % (len(found['missing']), 'file is' if one else 'files are', _some(found['missing'], most)))
    if found['runtime'] and not bad:
        return ('The kit is MoonRay for Modo %s, but %s. %sClose Modo and install the Windows runtime of %s too.'
                % (version, parts[0], trouble, version))
    return 'MoonRay for Modo %s is not installed whole: %s. %sA file in use during an update stays as it was. %s' % (
        version, ' and '.join(parts), trouble, again)


def said(found, most=12):
    """The same in a line for Report a Problem."""
    if not found:
        return 'no file list of this version here: not installed from a release'
    bad, count = wrong(found), format(found['checked'], ',')
    text = '%s of %s not as released in %s' % (format(len(bad), ','), count, found['version']) if bad else 'all %s as released in %s' % (count, found['version'])
    text += '' if found['contents'] else ' (by their sizes)'
    for label, names, some in (('of another version', found['different'], most), ('missing', found['missing'], most),
                               ('could not be read', found['unread'], 4), ('not part of this release', found['extra'], 6)):
        if names:
            text += '; %s: %s' % (label, _some(names, some))
    if found['runtime']:
        text += '; the Windows runtime is of %s' % found['runtime']
    if found['elsewhere']:
        text += '; the runtime in use is ' + found['elsewhere']
    return text


def told(found):
    """What Check Files says."""
    if not found:
        return 'This kit was not installed from a release (a development build, or no list of its files): there is nothing to compare it with.'
    if whole(found):
        text = 'Every one of the %s files is as released in %s.' % (format(found['checked'], ','), found['version'])
    else:
        text = notice(found, most=8) or 'Some files could not be read: %s.' % _some(found['unread'], 8)
    if found['extra']:
        text += '\n\nAlso there, and not part of this release: %s.' % _some(found['extra'], 8)
    if found['elsewhere']:
        text += '\n\nRenders use the runtime in %s.' % found['elsewhere']
    return text


# ---- After an install

_state = {'found': None, 'notice': ''}
_begun = threading.Lock()


def tell(found):
    """What was found last: for the preview's notices (current) and Report a Problem (last)."""
    _state.update(found=found, notice=notice(found))


def current():
    """What the preview is to say now: asked at every poll, so nothing is looked at."""
    return _state['notice']


def after_install(root=None, chosen='', busy=None, settled=SETTLED, sleep=time.sleep, version=None):
    """The files gone through once for each install, on the calling thread. busy(): whether something renders, which the
    reading of the files' contents waits for. Returns what was found."""
    from . import kept_answers
    root = Path(root) if root else kit_root()
    if released(root, version) is None:
        return None
    elsewhere = runtime_in_use(root, chosen)
    held = sorted(str(path) for folder in (root, elsewhere.parent if elsewhere else None) if folder for path in lists(folder).values())

    def look():
        found = audit(root, chosen, contents=False, version=version)
        if found is None:
            return None
        if mend(root, chosen, found):
            found = audit(root, chosen, contents=False, version=version)
        tell(found)
        waited = 0.0
        sleep(settled)
        while busy is not None and busy() and waited < HELD_UP:
            sleep(1.0)
            waited += 1.0
        # (A breath after each block leaves a hard disk to whoever else wants it. Not a thread of a lower priority: one that
        # holds Python's lock and is not run holds Modo up.)
        found = audit(root, chosen, pause=lambda: sleep(0.002), version=version)
        if found is not None and mend(root, chosen, found):
            found = audit(root, chosen, version=version)
        return found
    found = kept_answers.ask('installed files', kept_answers.stamp(held + [str(root / BUILD)], elsewhere or ''), look, whole)
    tell(found)
    return found


def begin(chosen='', busy=None):
    """after_install on a thread, once a Modo."""
    if not _begun.acquire(False):
        return

    def run():
        try:
            after_install(chosen=chosen, busy=busy)
        except Exception:
            pass    # Check Files and Report a Problem look for themselves
    threading.Thread(target=run, name='MoonRay installed files', daemon=True).start()


def report(chosen='', seconds=3.0):
    """What Report a Problem says of the files: what was found last, else what their sizes tell, looked at for as long as the
    report may wait for a disk."""
    if _state['found'] is None:
        found = []

        def look():
            try:
                found.append(audit(chosen=chosen, contents=False))
            except Exception:
                pass
        looking = threading.Thread(target=look, name='MoonRay installed files', daemon=True)
        looking.start()
        looking.join(seconds)
        if not found:
            return 'not gone through: the disk took longer than %d seconds' % seconds
        if found[0] is not None:
            tell(found[0])
    return said(_state['found'])
