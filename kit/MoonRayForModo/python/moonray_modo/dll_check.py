# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Which DLL a runtime program could not start without, named for the artist and in Report a Problem (the user,
2026-12-22: "make the kit name the missing DLL in reports"). A tester's maketx.exe and oiiotool.exe exited at once with
0xC0000135 (Windows found no DLL they need), and the preview said only "Texture conversion failed for ...:", with
nothing after it: a program started without a window shows no Windows dialog naming the DLL.

Each program's imports are read from its own file (its PE import table: no tool of the runtime's own is needed, as one
may be what cannot start), and followed through the runtime's DLLs, each looked for where Windows looks: the program's
folder, Windows' own folders, then PATH (Windows' API sets, api-ms-win-*, are Windows' own). And the runtime's files
checked against what its build lists (build-manifest.json): one missing, removed by security software or an install
that did not finish, is named too."""
import json
import os
import struct
from pathlib import Path

# The exit codes of a program Windows could not start for a DLL, and what each means.
STARTUP = {
    0xC0000135: 'Windows found no DLL it needs',
    0xC0000139: 'a DLL it needs is another version than the one it was built with (an entry point is missing)',
    0xC000007B: 'a DLL it needs is not a 64-bit Windows DLL, or is damaged',
}
_IMPORTS = {}


def startup_failure(code):
    """What an exit code says of a program that could not start, or None for any other."""
    try:
        return STARTUP.get(int(code) & 0xffffffff)
    except (TypeError, ValueError):
        return None


def imports(path):
    """The DLLs a program or DLL names in its import table (loaded as it starts), read from the file's headers alone."""
    path = Path(path)
    try:
        stamp = path.stat()
    except OSError:
        return []
    key = (str(path).lower(), stamp.st_size, stamp.st_mtime_ns)
    if key in _IMPORTS:
        return _IMPORTS[key]
    names = []
    with path.open('rb') as f:
        def read(at, size):
            f.seek(at)
            return f.read(size)
        head = read(0, 4096)
        if head[:2] != b'MZ':
            return []
        pe = struct.unpack_from('<I', head, 0x3c)[0]
        coff = read(pe, 24)
        if coff[:4] != b'PE\0\0':
            return []
        sections, optional_size = struct.unpack_from('<H', coff, 6)[0], struct.unpack_from('<H', coff, 20)[0]
        optional = read(pe + 24, optional_size)
        magic = struct.unpack_from('<H', optional, 0)[0]
        directories = 112 if magic == 0x20b else 96
        if len(optional) < directories + 16:
            return []
        import_rva = struct.unpack_from('<I', optional, directories + 8)[0]
        table = read(pe + 24 + optional_size, 40 * sections)
        spans = [struct.unpack_from('<IIII', table, 40 * k + 8) for k in range(sections)]

        def offset(rva):
            for vsize, vaddr, rawsize, rawptr in spans:
                if vaddr <= rva < vaddr + max(vsize, rawsize):
                    return rawptr + rva - vaddr
            return None
        at = offset(import_rva) if import_rva else None
        while at is not None and len(names) < 512:
            entry = read(at, 20)
            if len(entry) < 20 or entry == b'\0' * 20:
                break
            name_at = offset(struct.unpack_from('<I', entry, 12)[0])
            if name_at is not None:
                name = read(name_at, 260).split(b'\0', 1)[0].decode('ascii', 'replace')
                if name:
                    names.append(name)
            at += 20
    _IMPORTS[key] = names
    return names


def missing(program, path=None):
    """The DLLs Windows would not find for program: [(dll, the file that needs it)], followed through the DLLs of the
    program's own folder (Windows' own resolve their own)."""
    program = Path(program)
    folder = program.parent
    windows = Path(os.environ.get('SystemRoot') or os.environ.get('windir') or r'C:\Windows')
    places = [folder, windows / 'System32', windows] + [Path(p) for p in (path if path is not None else os.environ.get('PATH', '')).split(os.pathsep) if p]
    seen, gone, todo = set(), [], [program]
    while todo:
        needing = todo.pop()
        for dll in imports(needing):
            key = dll.lower()
            if key in seen:
                continue
            seen.add(key)
            if key.startswith(('api-ms-win-', 'ext-ms-win-')):
                continue
            found = next((place / dll for place in places if (place / dll).is_file()), None)
            if found is None:
                gone.append((dll, needing.name))
            elif found.parent == folder:
                todo.append(found)
    return gone


def runtime_gaps(runtime):
    """The files a runtime's build lists (build-manifest.json, its AVX2 one too) that are not in it."""
    gaps = []
    root = Path(runtime)
    for manifest in (root / 'build-manifest.json', root / 'avx2' / 'build-manifest.json'):
        try:
            listed = json.loads(manifest.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        here = {p.name.lower() for p in manifest.parent.iterdir() if p.is_file()}
        prefix = '' if manifest.parent == root else 'avx2/'
        gaps += [prefix + name for name in sorted(listed) if name.lower() not in here and '/' not in name]
    return gaps


def stale(folder, names):
    """Of the named files of a runtime folder, those its build lists (build-manifest.json) with other contents: older
    files an update left, as one made while Modo was open leaves the DLLs Modo holds. A tester's runtime kept 0.6.3's
    libOpenImageIO-3.1.dll, which needs FFmpeg's avcodec-63.dll, after the update to 0.6.4 had taken FFmpeg out."""
    import hashlib
    try:
        listed = json.loads((Path(folder) / 'build-manifest.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    older = []
    for name in names:
        entry = listed.get(name.lower())
        path = Path(folder) / name
        if not entry or not path.is_file():
            continue
        digest = hashlib.sha256()
        with path.open('rb') as f:
            for block in iter(lambda: f.read(1 << 20), b''):
                digest.update(block)
        if digest.hexdigest() != entry.get('sha256'):
            older.append(name)
    return older


def explain(code, program, path=None):
    """In words, why a program that exited with code could not start, naming the DLLs Windows did not find (and a file
    left from an older runtime that asks for them); '' where code is not a failure to start."""
    reason = startup_failure(code)
    if not reason:
        return ''
    program = Path(program)
    try:
        gone = missing(program, path)
    except OSError as exc:
        gone, failed = [], str(exc)
    else:
        failed = ''
    if gone:
        named = '; '.join('%s (needed by %s)' % (dll, by) for dll, by in gone[:6]) + (' ...' if len(gone) > 6 else '')
        older = stale(program.parent, sorted({by for _, by in gone}))
        if older:
            return ('%s could not start: %s. Not found: %s. But %s %s not the file this runtime was built with: left from an '
                    'older version by an update (one made while Modo was open keeps the files Modo holds). Close Modo and '
                    'install the runtime again.' % (program.name, reason, named, ', '.join(older), 'is' if len(older) == 1 else 'are'))
        return ('%s could not start: %s. Not found: %s. It belongs in %s: close Modo and install the runtime again (security '
                'software may have removed it).' % (program.name, reason, named, program.parent))
    return ('%s could not start (0x%08X): %s, though every DLL it names was found by name%s. Close Modo and install the '
            'runtime again.' % (program.name, int(code) & 0xffffffff, reason, (' (%s)' % failed) if failed else ''))


def runtime_check(programs):
    """Whether Windows would start a runtime's programs, in a line for Report a Problem: each one's DLLs not found (with
    a file left from an older runtime that asks for them), and the files its build lists that are not there; '' where
    nothing is wrong."""
    said, folders = [], []
    for program in programs:
        program = Path(program)
        if not program.is_file():
            said.append('%s is not in the runtime' % program.name)
            continue
        if program.parent not in folders:
            folders.append(program.parent)
        gone = missing(program)
        if gone:
            older = stale(program.parent, sorted({by for _, by in gone}))
            said.append('%s would not start: not found %s%s' % (
                program.name, ', '.join('%s (needed by %s)' % pair for pair in gone[:4]) + (' ...' if len(gone) > 4 else ''),
                ('; %s left from an older runtime' % ', '.join(older)) if older else ''))
    for folder in folders:
        gaps = runtime_gaps(folder)
        if gaps:
            said.append('not in the runtime though its build lists them: %s' % (', '.join(gaps[:8]) + (' ...' if len(gaps) > 8 else '')))
    return '; '.join(said)
