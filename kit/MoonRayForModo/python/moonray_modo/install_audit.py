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
stands among the preview's notices until it is put right, and in Report a Problem; Check Installed Files, in Modo's Preferences
(MoonRay) and the About window, does it at any time (the user, 2026-12-28: "a function in system prefs for moonray where the
user can do a file audit to check if there's any stale files in the installed kit"). A clean answer is kept (kept_answers) for
as long as the lists stay as they were, so that later starts look at nothing. A kit without the lists of its own version, or of
a later build than they are, was not installed from a release and is left alone; one that a development build was put into with
lists of its own is gone through like a release.

An update also takes nothing away. What a later version no longer has stays in the folder, and Modo loads every form and every
command it finds there: Check Installed Files names what is left over too, and deletes it when told to (the user,
2026-12-28: "can't we remove leftover files"). The lists of older versions stay beside this one's and say what was theirs: only
that is taken away. What is in no list may be the artist's own."""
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
# And what an older version may have left: the forms and the commands, which Modo loads as it starts, and the kit's own code.
MODOS = (('', ('.cfg',)), ('lxserv', ('.py',)))
CODE = (('python/moonray_modo', ('.py',)), ('scripts', ('.py',)))
# The kit's own that later versions have no more, for a folder whose older lists are gone.
RETIRED = tuple('python/moonray_modo/%s.py' % name for name in (
    'curve_tubes', 'drafts', 'moonlight_materials', 'moonlight_scene', 'moonlight_session', 'native_preview', 'package_runner', 'package_sequence'))
# How long after the preview opens the files' contents are read, and how long a render may hold that up (seconds).
SETTLED = 20.0
HELD_UP = 300.0
# Releases that changed the kit alone: their Windows runtime is, file for file, that of the version named here, and whoever has
# that one installs the new kit and nothing else (the user, 2026-12-29: "on the tester's end, they only need to update the kit?").
# tools/package_development_release.py packs no other runtime with a release that is in it.
SAME_RUNTIME = {'0.6.5.3': '0.6.5.2'}
BLOCK = 1 << 20
# What kept_answers knows a clean answer by.
ANSWER = 'installed files'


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


def _plain(name):
    """Whether a name of a list stays within the kit's folder."""
    return not any(part in ('', '.', '..') or ':' in part or '\\' in part for part in name.split('/'))


def read(path):
    """A list as {'version', 'build', 'development' (made as a development build was put in, not for a release), 'files': {path in
    the kit's folder: (SHA-256, bytes)}}; None where it cannot be read."""
    try:
        held = json.loads(Path(path).read_text(encoding='utf-8'))
        files = {name[len(FOLDER):]: (str(entry['sha256']), int(entry['bytes'])) for name, entry in held['files'].items()
                 if name.startswith(FOLDER) and name[len(FOLDER):] not in OWN and _plain(name[len(FOLDER):])}
        return {'version': str(held['version']), 'build': int(held.get('build') or 0), 'development': held.get('status') == 'development',
                'files': files} if files else None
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
    """The list of the Windows runtime installed in a folder: this version's, else the newest there; None where there is none. The
    one of an older version that is this version's too (SAME_RUNTIME) is given as this version's."""
    there = {held: path for (part, held), path in lists(folder).items() if part == WINDOWS}
    if not there:
        return None
    listed = read(there[version] if version in there else there[max(there, key=lambda held: tuple(map(int, held.split('.'))))])
    if listed and listed['version'] == SAME_RUNTIME.get(version):
        listed['version'] = version
    return listed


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
    'different', 'unread' (paths in the kit's folder), 'extra' (what is there and in no list of this version), 'from' ({one of
    those: the older version it is left over from, '' where that is not known}), 'elsewhere' (the runtime in use, where it is not
    the kit's own), 'runtime' (the Windows runtime's version, where it is another than the kit's), 'build' (of a development
    build, else 0), 'contents'}. contents False: by the files' sizes alone. each(done, of all): told as it goes; pause(): called
    between blocks; stop(): true to leave off, with None."""
    root = Path(root) if root else kit_root()
    listed = wanted(root, chosen, version)
    if listed is None:
        return None
    files, elsewhere, other = listed
    kit = released(root, version)
    found = {'version': version or kit_version(), 'checked': 0, 'missing': [], 'different': [], 'unread': [], 'extra': [],
             'elsewhere': str(elsewhere) if elsewhere is not None else '', 'runtime': other, 'contents': bool(contents),
             'build': kit['build'] if kit and kit['development'] else 0}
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
    found['extra'], found['from'] = extra(root, files, elsewhere, found['version'], set(wrong(found) + found['unread']), contents)
    return found


def older(root, version):
    """What the lists of other versions name, as {path: (the newest version that has it, SHA-256, bytes)}."""
    had = {}
    for (part, held), path in sorted(lists(root).items(), key=lambda entry: tuple(map(int, entry[0][1].split('.')))):
        listed = read(path) if held != version else None
        for name, (sha, size) in (listed['files'] if listed else {}).items():
            had[name] = (held, sha, size)
    return had


def extra(root, files, elsewhere=None, version='', bad=(), contents=True):
    """What is in the kit's folders and in no list of this version, as (paths, {path: the older version it is left over from}): the
    forms, commands, code, programs and plug-ins that nobody listed, and whatever else an older version brought and is still as
    it brought it. bad: the files known to be wrong."""
    from . import cpu_isa, plugin_folder
    runtime = Path(elsewhere) if elsewhere is not None else Path(root) / 'runtime'
    scanned = FOLDERS + tuple({plugin_folder.named(root)}.difference(FOLDERS))    # (the release's own: bin/<version>)
    place = lambda name: runtime / name[len(RUNTIME):] if name.startswith(RUNTIME) else Path(root) / name
    known = {name.lower() for name in files}
    skipped = ()
    if AVX2 + cpu_isa.SHARED in files:
        try:
            # The AVX2 renderer's shared files, whether or not they were put in. They are in no list of the release: where what names
            # them is not this version's own, nothing is said of that folder.
            if AVX2 + cpu_isa.SHARED in bad:
                raise ValueError(AVX2)
            own = json.loads(place(AVX2 + cpu_isa.SHARED).read_text(encoding='utf-8'))['files']
            known |= {(AVX2 + name).lower() for name in own}
        except (OSError, ValueError, KeyError, TypeError):
            skipped = (AVX2,)
    known |= {name.lower() for name in OWN}
    judged = lambda name: name.lower() not in known and not name.startswith(skipped)
    left = []
    for folder, endings in MODOS + CODE + tuple((folder, PROGRAMS) for folder in scanned):
        within = folder + '/' if folder else ''
        if not any(name.startswith(within) if folder else '/' not in name for name in files):
            continue    # nothing is said of it: no list for it here
        try:
            names = sorted(entry.name for entry in os.scandir(str(place(within))) if entry.is_file())
        except OSError:
            continue
        left += [within + name for name in names if name.lower().endswith(endings) and judged(within + name)]
    had, listed = older(root, version), {name.split('/')[0] for name in files if '/' in name} | {''}
    versions = {name.lower(): held for name, (held, sha, size) in had.items()}
    versions.update({name.lower(): versions.get(name.lower(), '') for name in RETIRED})
    there = {name.lower() for name in left}
    for name, (held, sha, size) in sorted(had.items()):
        if name.lower() in there or not judged(name) or name.rpartition('/')[0].split('/')[0] not in listed:
            continue
        try:
            # (Changed since, it is somebody's own.)
            if os.stat(str(place(name))).st_size == size and (not contents or digest(place(name)) == sha):
                left.append(name)
        except OSError:
            continue
    return left, {name: versions[name.lower()] for name in left if name.lower() in versions}


def leftovers(found):
    """Those that can be taken away: what an older version is known to have installed, in the kit's own folder."""
    return [name for name in found['extra'] if name in found['from'] and not (found['elsewhere'] and name.startswith(RUNTIME))] if found else []


def deleted(path):
    """Delete a file for good; whether it could be: not while it is in use."""
    try:
        os.unlink(str(path))
        return True
    except OSError:
        return False


def clear(root, found, delete=deleted, each=None):
    """Delete the leftovers of older versions (the user, 2027-01-01: "remove leftovers should also be permanent deletions, why
    keep them?"): each is a file a release installed and this version does not use. With them goes what Python made of them, the folders that are empty then, and at last the older versions' own lists, which are of no
    more use. Returns (the leftovers taken away, those that could not be); found is brought up to date. each(done, of all)."""
    root, gone, kept = Path(root), [], []
    names = leftovers(found)
    for number, name in enumerate(names):
        path = root / name
        (gone if not path.exists() or delete(path) else kept).append(name)
        if name.endswith('.py') and name in gone:
            for made in (path.parent / '__pycache__').glob(path.stem + '.*.pyc'):
                delete(made)
        if each is not None:
            each(number + 1, len(names))
    for folder in sorted({parent for name in gone for parent in (root / name).parents if root in parent.parents}, key=lambda held: -len(held.parts)):
        try:
            folder.rmdir()    # (an empty one alone)
        except OSError:
            pass
    found['extra'] = [name for name in found['extra'] if name not in gone]
    found['from'] = {name: held for name, held in found['from'].items() if name not in gone}
    if gone and not found['from'] and not found['elsewhere']:
        there = lists(root)
        for (part, held), path in there.items():
            if held != found['version'] and (part, found['version']) in there:
                delete(path)
    return gone, kept


def cleared(gone, kept):
    """What Remove Leftovers says it did."""
    parts = []
    if gone:
        parts.append('%s deleted.' % ('1 file was' if len(gone) == 1 else '%s files were' % format(len(gone), ',')))
        if loaded(gone):
            parts.append('Modo had loaded some of them as it started: start it again.')
    if kept:
        parts.append('%s could not be deleted, as something still uses %s: %s.' % (
            '1 file' if len(kept) == 1 else '%s files' % format(len(kept), ','), 'it' if len(kept) == 1 else 'them', _some(kept, 8)))
    return ' '.join(parts)


def loaded(names):
    """Those of these files that Modo loads as it starts, whether or not the kit has a use for them: its forms and its commands."""
    return [name for name in names if '/' not in name or name.startswith('lxserv/')]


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


def named(found):
    """What was installed, in words: a release, or a build of one's own."""
    return '%s build %d' % (found['version'], found['build']) if found.get('build') else found['version']


def standard(found):
    """What the files were compared with, in words."""
    return 'as installed with build %d' % found['build'] if found.get('build') else 'as released in %s' % found['version']


def notice(found, most=4):
    """What the preview says of an install that is not whole; '' where it is."""
    if not found or not (wrong(found) or found['runtime']):
        return ''
    version, bad = named(found), wrong(found)
    trouble = 'Renders can fail or come out wrong. '
    again = ('Close Modo, end any moonray or moonlightipr program the Task Manager still lists, and install %s again: copy the ZIP files\' folders, '
             'or start Modo and drop the package (.lpk) on it before anything renders.' % version)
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
    text = '%s of %s not %s' % (format(len(bad), ','), count, standard(found)) if bad else 'all %s %s' % (count, standard(found))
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


NO_LIST = 'This kit was not installed from a release (a development build, or no list of its files): there is nothing to compare it with.'


def _groups(found):
    """What is not as it should be, as (heading, files)."""
    modos, held = set(loaded(found['extra'])), found['from']
    mark = lambda names: [name + ' (Modo loads it as it starts)' if name in modos else name for name in sorted(names, key=lambda name: name not in modos)]
    versions = sorted(set(held.values()), key=lambda version: tuple(map(int, version.split('.'))) if version else ())
    return [(heading, names) for heading, names in (
        ('Stale: of another version', found['different']), ('Missing', found['missing']), ('Could not be read', found['unread']),
        *(('Left over from %s' % (version or 'an older version'), mark(name for name in found['extra'] if held.get(name) == version)) for version in versions),
        ('In no list, perhaps your own', mark(name for name in found['extra'] if name not in held))) if names]


def told(found, most=100):
    """What Check Installed Files says: each file that is not as it should be on a line of its own, and what to do about it."""
    if not found:
        return NO_LIST
    count = format(found['checked'], ',')
    if whole(found):
        parts = ['Every one of the %s files is %s.' % (count, standard(found))]
        if not found['extra']:
            parts[0] += ' None is stale or missing, and nothing is left over from an older version.'
    elif found['runtime'] or found['elsewhere'] and wrong(found):
        parts = [notice(found)]
    else:
        parts = ['%s of the %s files are not %s.' % (format(len(wrong(found) + found['unread']), ','), count, standard(found))
                 if len(wrong(found) + found['unread']) != 1 else 'One of the %s files is not %s.' % (count, standard(found))]
    for heading, names in _groups(found):
        parts.append('%s (%s):\n%s' % (heading, format(len(names), ','), '\n'.join('    ' + name for name in names[:most] + (
            ['and %s more' % format(len(names) - most, ',')] if len(names) > most else []))))
    if wrong(found) and not found['runtime'] and not found['elsewhere']:
        parts.append('A file in use during an update stays as it was, and renders can fail or come out wrong. Close Modo, end any moonray or '
                     'moonlightipr program the Task Manager still lists, and install %s again.' % named(found))
    if found['from']:
        parts.append('An update takes nothing away, so what an older version had can still be there. This version has no use for it: '
                     'Remove Leftovers deletes it.')
    if len(found['from']) < len(found['extra']):
        parts.append("What is in no list is left alone. If you did not put it there, delete it from the kit's folder while Modo is closed.")
    if found['elsewhere'] and not notice(found):
        parts.append('Renders use the runtime in %s.' % found['elsewhere'])
    return '\n\n'.join(parts)


def line(chosen=''):
    """The same in a few words, for Modo's Preferences: what was found last, by this Modo or one before it. Asked whenever the page
    is drawn, so the disk is looked at once a Modo at the most."""
    found = _state['found']
    if found is None:
        if _state.get('line') is None:
            root = kit_root()
            try:
                held = kept(root, chosen)
                _state['line'] = summed(held) if held else 'Not checked yet' if released(root) else 'Not a release: no list of its files'
            except Exception:
                _state['line'] = 'Not checked yet'
        return _state['line']
    return summed(found)


def summed(found):
    """What was found, in a few words: its field has room for some 45 letters."""
    if whole(found) and not found['extra']:
        return 'All %s %s' % (format(found['checked'], ','), standard(found))
    unknown = [name for name in found['extra'] if name not in found['from']]
    parts = ['%s %s' % (format(len(names), ','), words) for names, words in (
        (found['different'], 'stale'), (found['missing'], 'missing'), (found['unread'], 'unreadable'), (found['from'], 'left over'),
        (unknown, 'in no list')) if names]
    return ', '.join(parts + (['runtime of %s' % found['runtime']] if found['runtime'] else []))


# ---- After an install

_state = {'found': None, 'notice': '', 'line': None}
_begun = threading.Lock()


def tell(found):
    """What was found last: for the preview's notices (current), Report a Problem (last) and Modo's Preferences (line)."""
    _state.update(found=found, notice=notice(found), line=None)


def current():
    """What the preview is to say now: asked at every poll, so nothing is looked at."""
    return _state['notice']


def _stamp(root, chosen, version=None):
    """What an answer about the files hangs on: their lists and the kit's build."""
    from . import kept_answers
    elsewhere = runtime_in_use(root, chosen)
    held = sorted(str(path) for folder in (root, elsewhere.parent if elsewhere else None) if folder for path in lists(folder).values())
    return kept_answers.stamp(held + [str(root / BUILD)], elsewhere or '')


def remember(found, root=None, chosen=''):
    """What was found by hand: told as after an install, and where it is a clean answer kept for the next Modo."""
    tell(found)
    if whole(found):
        from . import kept_answers
        kept_answers.keep(ANSWER, _stamp(Path(root or kit_root()), chosen), found)


def kept(root, chosen=''):
    """What was found by a Modo before this one, where nothing was installed since; None where nothing is kept."""
    from . import kept_answers
    return kept_answers.kept(ANSWER, _stamp(Path(root), chosen))


def after_install(root=None, chosen='', busy=None, settled=SETTLED, sleep=time.sleep, version=None):
    """The files gone through once for each install, on the calling thread. busy(): whether something renders, which the
    reading of the files' contents waits for. Returns what was found."""
    from . import kept_answers
    root = Path(root) if root else kit_root()
    if released(root, version) is None:
        return None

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
    found = kept_answers.ask(ANSWER, _stamp(root, chosen, version), look, whole)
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
