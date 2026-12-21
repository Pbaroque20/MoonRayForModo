# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The runtime's open-source libraries, cited in THIRD_PARTY.md: each MSYS2 package whose programs or libraries the
runtime ZIP ships (MoonRay's runtime with its AVX2 build and MoonLightIPR, and XPU2's runtime), with its version, license,
upstream and files, from the package records of the toolchain they were installed from.

    third_party_runtime.py <runtime> <runtime-xpu2>            lists what THIRD_PARTY.md does not cite (exit 1 if any)
    third_party_runtime.py <runtime> <runtime-xpu2> --write    writes the section into THIRD_PARTY.md and the kit's copy

The release packager (package_development_release.py) refuses a runtime that ships a package the section does not name
at the version shipped. The user, 2026-12-20, when the AVX2 build stopped packing its own copies: "we also need to have
this as third-party citation"."""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGES = ROOT / 'toolchain/msys64/var/lib/pacman/local'
HEADING = '## Runtime libraries'
NOTICES = (ROOT / 'THIRD_PARTY.md', ROOT / 'kit/MoonRayForModo/THIRD_PARTY.txt')
SOURCES = 'https://repo.msys2.org/mingw/sources/'


def _record(folder):
    record, key = {}, None
    for line in (folder / 'desc').read_text(encoding='utf-8', errors='replace').splitlines():
        if line.startswith('%') and line.endswith('%'):
            key = line.strip('%')
            record[key] = []
        elif line and key:
            record[key].append(line)
    return record


def packages(*folders, db=PACKAGES):
    """{library: {'package', 'version', 'license', 'url', 'files'}} for each installed package one of the folders' .dll
    or .exe files came from (by its name in the package's bin), the files sorted by name."""
    owner = {}
    for folder in sorted(Path(db).iterdir()):
        listing = folder / 'files'
        if not listing.is_file():
            continue
        for line in listing.read_text(encoding='utf-8', errors='replace').splitlines():
            if '/bin/' in line and line.lower().endswith(('.dll', '.exe')):
                owner.setdefault(line.rsplit('/', 1)[1].lower(), folder)
    found = {}
    for root in folders:
        for path in sorted(Path(root).rglob('*')):
            folder = owner.get(path.name.lower()) if path.is_file() else None
            if folder is None:
                continue
            record = _record(folder)
            base = record.get('BASE', record['NAME'])[0]
            entry = found.setdefault(base[len('mingw-w64-'):] if base.startswith('mingw-w64-') else base, {
                'package': base, 'version': record['VERSION'][0], 'url': (record.get('URL') or [''])[0],
                'license': ' '.join(word.replace('spdx:', '') for word in record.get('LICENSE', ['see its license file'])).strip(),
                'files': set()})
            entry['files'].add(path.name)
            if path.name.lower() == 'libopenimageio-3.1.dll' and not _loads_ffmpeg(path):
                entry['built_here'] = True
    for entry in found.values():
        entry['files'] = sorted(entry['files'], key=str.lower)
        if entry.pop('built_here', False):
            entry['version'] += ', built here without FFmpeg and OpenCV'
    return dict(sorted(found.items()))


def _loads_ffmpeg(path):
    """Whether an OpenImageIO library loads FFmpeg: MSYS2's does, the one tools/build_oiio.py builds does not."""
    import subprocess
    out = subprocess.run([str(ROOT / 'toolchain/msys64/ucrt64/bin/objdump.exe'), '-p', str(path)], capture_output=True,
                         text=True, errors='replace').stdout
    return 'avcodec' in out.lower()


# Under the GPL as shipped, by hand: a package's record does not say it alone (lcms2's and lz4's name the GPL for parts
# not shipped, x264's says custom), with the packages that load each (named where they ship).
GPL = (('ffmpeg', 'the GPL 3.0 or later as MSYS2 builds it', ('openimageio',)),
       ('x264', 'GPL 2.0 or later', ('ffmpeg', 'libheif')),
       ('x265', 'GPL 2.0 or later', ('ffmpeg', 'libheif')),
       ('xvidcore', 'GPL 2.0 or later', ('ffmpeg',)),
       ('vid.stab', 'GPL 2.0 or later', ('ffmpeg',)),
       ('zvbi', 'GPL 2.0 or later in part', ('ffmpeg',)),
       ('openal', 'GPL 2.0 or later as MSYS2 records it', ('ffmpeg',)),
       ('jbigkit', 'GPL 2.0', ('libtiff',)))
LOADERS = {'openimageio': 'OpenImageIO, to read movie files', 'ffmpeg': 'FFmpeg', 'libheif': 'libheif, for HEIF pictures',
           'libtiff': 'libtiff, for TIFF pictures'}


def _gpl(found):
    named = []
    for name, licence, loaders in GPL:
        if name in found:
            by = [LOADERS[n] for n in loaders if n in found]
            named.append('%s (%s%s)' % (name, licence, '; loaded by ' + ' and '.join(by) if by else ''))
    return named


def section(found):
    gpl = _gpl(found)
    ours = [name for name, entry in found.items() if 'built here' in entry['version']]
    lines = [HEADING, '',
             "The runtime ZIP's programs (MoonRay's AVX and AVX2 builds, XPU2, MoonLightIPR and the kit's helper programs) load",
             'the open-source libraries below. They are MSYS2 UCRT64 packages (https://packages.msys2.org), installed unchanged:',
             'this project did not write or modify them%s. Each keeps its own license, which this project\'s Apache License 2.0 does'
             % (', but for OpenImageIO, which this project builds with MSYS2\'s own tool, recipe and source for the same version,'
                ' FFmpeg and OpenCV left out, so that it no longer loads FFmpeg (GPL 3.0) for movie files the plugin never reads'
                ' (`tools/build_oiio.py`, its sources pinned in `patches/native-windows/oiio-sources.json`)' if ours else ''),
             'not change. Their license texts ship in `runtime/licenses/msys2-ucrt64/`, and each package\'s record (version, upstream,',
             'license) in `runtime/provenance/msys2/`. MSYS2 publishes the source of every version listed at',
             SOURCES + ' as `mingw-w64-<library>-<version>.src.tar.zst`, with its build recipe at',
             'https://github.com/msys2/MINGW-packages.',
             '',
             'Some are under the GNU LGPL, and these under the GNU GPL: %s.' % '; '.join(gpl) if gpl else
             'Some are under the GNU LGPL; none is under the GNU GPL.',
             '',
             "MoonRay's AVX2 build uses the AVX build's copies of these libraries: the runtime ZIP holds each file once, and the",
             'kit copies them beside the AVX2 renderer the first time it uses it (`runtime/avx2/modo-avx2-shared.json` lists them).',
             '',
             'This list is made from the packaged files by `tools/third_party_runtime.py`; the release packager refuses a runtime',
             'that ships a library missing from it.',
             '',
             '| Library | Version | License | Upstream | Files |',
             '| --- | --- | --- | --- | --- |']
    for name, entry in found.items():
        lines.append('| %s | %s | %s | %s | %s |' % (name, entry['version'], entry['license'].replace('|', '/'), entry['url'],
                                                      ', '.join(entry['files'])))
    return '\n'.join(lines) + '\n'


def replace(text, new):
    """text with its runtime libraries section new, put before ## MoonLightIPR where it has none."""
    if HEADING + '\n' in text:
        start = text.index(HEADING + '\n')
        end = text.find('\n## ', start)
        return text[:start] + new + ('\n' + text[end + 1:] if end >= 0 else '')
    start = text.index('\n## MoonLightIPR\n') + 1
    return text[:start] + new + '\n' + text[start:]


def missing(found, text):
    """The packages of found that text does not cite at their version: 'name version'."""
    rows = text[text.index(HEADING + '\n'):] if HEADING + '\n' in text else ''
    return ['%s %s' % (name, entry['version']) for name, entry in found.items()
            if '| %s | %s |' % (name, entry['version']) not in rows]


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('runtime', type=Path)
    parser.add_argument('xpu2_runtime', type=Path)
    parser.add_argument('--write', action='store_true')
    args = parser.parse_args()
    found = packages(args.runtime, args.xpu2_runtime)
    if args.write:
        text = replace(NOTICES[0].read_text(encoding='utf-8'), section(found))
        for path in NOTICES:
            path.write_bytes(text.encode('utf-8'))
        print('%d libraries, %d files cited in %s' % (len(found), sum(len(e['files']) for e in found.values()),
                                                        ', '.join(p.relative_to(ROOT).as_posix() for p in NOTICES)))
        return 0
    lacking = missing(found, NOTICES[0].read_text(encoding='utf-8'))
    print('\n'.join(lacking) if lacking else 'every library is cited (%d)' % len(found))
    return 1 if lacking else 0


if __name__ == '__main__':
    sys.exit(main())
