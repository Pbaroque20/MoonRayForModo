# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Put the OpenImageIO built without FFmpeg (tools/build_oiio.py, build/oiio/bin) into a runtime folder, and take out
the libraries nothing there loads any more (FFmpeg, OpenCV's and everything only they loaded).

    swap_oiio.py <folder> [<folder> ...] [--backup DIR] [--dry]

Each folder is a runtime as staged or installed: runtime, runtime/avx2 or runtime-xpu2. For each:

- every symbol the folder's programs and libraries import from libOpenImageIO-3.1.dll and libOpenImageIO_Util-3.1.dll
  must be exported by the new ones, or nothing is changed;
- OpenImageIO's two libraries, oiiotool.exe and maketx.exe, where the folder has them, are replaced (a new file put in
  place, never written through: staged files may be hard links into other runtimes);
- what no longer loads is moved into the backup, not deleted: the files the folder's programs and libraries imported,
  directly or not, before the swap and do not after (the libraries nothing imported, which are loaded by name, stay);
- build-manifest.json (hashes, entries gone) and xpu2-runtime.json's library list follow.

The user, 2026-12-20: "do the rebuild without FFmpeg"."""
import argparse
import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
OBJDUMP = ROOT / 'toolchain/msys64/ucrt64/bin/objdump.exe'
BUILT = ROOT / 'build/oiio/bin'
LIBRARIES = ('libOpenImageIO-3.1.dll', 'libOpenImageIO_Util-3.1.dll')
PROGRAMS = ('oiiotool.exe', 'maketx.exe')
FORBIDDEN = re.compile(r'^(avcodec|avformat|avutil|avfilter|avdevice|swscale|swresample|postproc|libopencv)', re.I)
BINARY = ('.exe', '.dll', '.so', '.proxy')


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def dump(path):
    return subprocess.run([str(OBJDUMP), '-p', str(path)], capture_output=True, text=True, errors='replace').stdout


def imported(text):
    """{library (lower case): [symbol names]} of an objdump -p listing."""
    found, current = {}, None
    for line in text.splitlines():
        named = re.match(r'\s*DLL Name:\s*(\S+)', line)
        if named:
            current = found.setdefault(named.group(1).lower(), [])
            continue
        if current is not None:
            # vma, hint, name; binutils 2.4x put an ordinal column (<none> where imported by name) before the hint.
            entry = re.match(r'\s+[0-9a-f]+\s+(?:<none>\s+|\d+\s+)?[0-9a-f]+\s+(\S+)\s*$', line)
            if entry:
                current.append(entry.group(1))
            elif not line.strip() or 'Hint/Ord' in line or 'vma:' in line:
                continue
            else:
                current = None
    return found


def exported(text):
    names, inside = set(), False
    for line in text.splitlines():
        if '[Ordinal/Name Pointer] Table' in line:
            inside = True
            continue
        if inside:
            # [n] name, or in binutils 2.4x [n] +base[m] hint name under an Ordinal Hint Name heading.
            entry = re.match(r'\s*\[\s*\d+\]\s+(?:\+base\[\s*\d+\]\s+[0-9a-f]+\s+)?(\S+)', line)
            if entry:
                names.add(entry.group(1))
            elif line.strip() and 'Ordinal' not in line:
                inside = False
    return names


class Folder:
    def __init__(self, path):
        self.path = Path(path)
        self.files = {p.name.lower(): p for p in self.path.iterdir() if p.is_file() and p.name.lower().endswith(BINARY)}
        self.imports = {}

    def read(self, names=None):
        for name in names or self.files:
            self.imports[name] = imported(dump(self.files[name]))

    def closure(self, roots):
        seen, todo = set(), list(roots)
        while todo:
            name = todo.pop()
            if name in seen or name not in self.files:
                continue
            seen.add(name)
            todo += [n for n in self.imports.get(name, {}) if n in self.files]
        return seen


def swap(path, backup, dry=False):
    folder = Folder(path)
    built = {name.lower(): BUILT / name for name in LIBRARIES + PROGRAMS}
    replaced = [name for name in built if name in folder.files]
    if not replaced:
        print('%s: holds no OpenImageIO, left as it is' % path)
        return []
    folder.read()
    # Every symbol imported from OpenImageIO by anything here, against what the new build exports.
    for library in LIBRARIES:
        wanted = {}
        for name, table in folder.imports.items():
            for symbol in table.get(library.lower(), []):
                wanted.setdefault(symbol, name)
        offered = exported(dump(BUILT / library))
        lacking = sorted(set(wanted) - offered)
        if lacking:
            raise SystemExit('%s: the new %s lacks %d symbols the runtime imports, e.g. %s (by %s): nothing changed'
                             % (path, library, len(lacking), lacking[0], wanted[lacking[0]]))
        print('%s: %d symbols imported from %s, all exported by the new one' % (path, len(wanted), library))
    imported_by_any = {n for table in folder.imports.values() for n in table}
    roots = [name for name in folder.files if name not in imported_by_any or name.endswith(('.exe', '.so', '.proxy'))]
    before = folder.closure(roots)
    for name in replaced:
        folder.imports[name] = imported(dump(built[name]))
    after = folder.closure(roots)
    gone = sorted(before - after - set(roots))
    print('%s: replaces %s; %d libraries no longer load (%.0f MB)' % (path, ', '.join(folder.files[n].name for n in replaced),
          len(gone), sum(folder.files[n].stat().st_size for n in gone) / 2**20))
    still = sorted(n for n in after if FORBIDDEN.match(n))
    if still:
        raise SystemExit('%s: still loads %s after the swap: nothing changed' % (path, ', '.join(still)))
    if dry:
        print('  ' + ' '.join(folder.files[n].name for n in gone))
        return gone
    backup.mkdir(parents=True, exist_ok=True)
    for name in replaced:
        target = folder.files[name]
        shutil.copy2(target, backup / target.name)
        staged = target.with_name(target.name + '.swap-new')
        shutil.copy2(built[name], staged)
        os.replace(staged, target)
    for name in gone:
        os.replace(folder.files[name], backup / folder.files[name].name)
    manifest = folder.path / 'build-manifest.json'
    if manifest.is_file():
        shutil.copy2(manifest, backup / manifest.name)
        entries = json.loads(manifest.read_text(encoding='utf-8'))
        for name in gone:
            entries.pop(name, None)
        for name in replaced:
            if name in entries:
                entries[name] = {'source': str(built[name]), 'sha256': sha(folder.files[name])}
        new = manifest.with_name(manifest.name + '.swap-new')
        new.write_text(json.dumps(entries, indent=2), encoding='utf-8')
        os.replace(new, manifest)
    xpu2 = folder.path / 'xpu2-runtime.json'
    if xpu2.is_file():
        shutil.copy2(xpu2, backup / xpu2.name)
        data = json.loads(xpu2.read_text(encoding='utf-8'))
        data['libraries'] = [n for n in data.get('libraries', []) if n.lower() not in gone]
        new = xpu2.with_name(xpu2.name + '.swap-new')
        new.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
        os.replace(new, xpu2)
    return gone


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('folders', nargs='+', type=Path)
    parser.add_argument('--backup', type=Path)
    parser.add_argument('--dry', action='store_true')
    args = parser.parse_args()
    if not all((BUILT / name).is_file() for name in LIBRARIES + PROGRAMS):
        raise SystemExit('Build OpenImageIO first: tools/build_oiio.py')
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    base = args.backup or ROOT / 'backups' / ('oiio-swap-' + stamp)
    for index, folder in enumerate(args.folders):
        swap(folder, base / ('%d-%s' % (index, folder.resolve().name)), args.dry)
    if not args.dry:
        print('Backups in', base)
    return 0


if __name__ == '__main__':
    sys.exit(main())
