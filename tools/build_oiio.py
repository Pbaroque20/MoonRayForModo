# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""OpenImageIO for the runtime, without FFmpeg: built here with MSYS2's own tool (makepkg-mingw) from MSYS2's own source
package and recipe for the version the toolchain holds (mingw-w64-openimageio 3.1.17.0-3), the same compiler flags, patches
and options but these: FFmpeg and OpenCV off (OpenImageIO read movie files with FFmpeg, which MSYS2 builds under the GPL
3.0, and its oiiotool reached FFmpeg again through OpenCV's video module), and the Qt viewer, OpenGL and Python bindings,
which the runtime does not ship, off too. The same version as before, so MoonRay, XPU2, maketx and oiiotool's users need
no relinking; check_oiio_exports in swap_oiio.py holds it to every symbol they import. The user, 2026-12-20: "do the
rebuild without FFmpeg".

    build_oiio.py      writes build/oiio/bin (libOpenImageIO-3.1.dll, libOpenImageIO_Util-3.1.dll, oiiotool.exe,
                       maketx.exe) and build/oiio/build.json

Its inputs are pinned in patches/native-windows/oiio-sources.json and read from downloads/oiio-src (Git ignores it); the
source package's signature is checked with the toolchain's MSYS2 keyring. Nothing is downloaded: OpenImageIO's own
fetching of missing dependencies stays off (OpenImageIO_BUILD_MISSING_DEPS unset)."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
MSYS = ROOT / 'toolchain/msys64'
PINS = ROOT / 'patches/native-windows/oiio-sources.json'
OUT = ROOT / 'build/oiio'
SHIPPED = ('libOpenImageIO-3.1.dll', 'libOpenImageIO_Util-3.1.dll', 'oiiotool.exe', 'maketx.exe')
# What none of them may load any more.
PATCH = r'C:\Program Files\Git\usr\bin\patch.exe'
FORBIDDEN = re.compile(r'^(avcodec|avformat|avutil|avfilter|avdevice|swscale|swresample|postproc|libopencv)', re.I)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def _writable(remove, path, error):
    """rmtree's retry for what makepkg left read-only (its pkg folder)."""
    os.chmod(path, stat.S_IWRITE | stat.S_IREAD | stat.S_IEXEC)
    remove(path)


def unpack(archive, into):
    """A .tar.zst into a folder, with the toolchain's zstd and tar."""
    into.mkdir(parents=True, exist_ok=True)
    tar = into / '_unpack.tar'
    subprocess.run([str(MSYS / 'usr/bin/zstd.exe'), '-q', '-d', '-f', str(archive), '-o', str(tar)], check=True)
    subprocess.run([str(MSYS / 'usr/bin/tar.exe'), '-xf', tar.name], cwd=str(into), check=True)
    tar.unlink()


def recipe(text, deps):
    """MSYS2's PKGBUILD with this build's switches: each change must find its text exactly once."""
    changes = [('-DUSE_OPENCV=ON', '-DUSE_OPENCV=OFF'),
               ('-DUSE_OPENGL=ON', '-DUSE_OPENGL=OFF'),
               ('-DUSE_QT=ON', '-DUSE_QT=OFF'),
               ('-DUSE_FFMPEG=ON', '-DUSE_FFMPEG=OFF'),
               # Nothing fetched: robin-map from the pinned package, and a Git that cannot run, so that a dependency
               # OpenImageIO would otherwise clone from GitHub (BUILD_LOCAL missing) stops the build instead.
               ('      -DUSE_FREETYPE=ON \\\n',
                '      -DUSE_FREETYPE=ON \\\n      -DUSE_PYTHON=OFF \\\n      "-DRobinmap_ROOT=%s" \\\n'
                '      -DGIT_EXECUTABLE=C:/no-downloads/git.exe \\\n      -DOIIO_DOWNLOAD_MISSING_TESTDATA=OFF \\\n'
                # windres starts its preprocessor through cmd by its full path unquoted, and the toolchain's path holds
                # a space (C:/Users/Raphael Tobar): the same gcc -E -xc -DRC_INVOKED it would run, named plainly.
                '      "-DCMAKE_RC_FLAGS=--preprocessor=gcc.exe --preprocessor-arg=-E --preprocessor-arg=-xc '
                '--preprocessor-arg=-DRC_INVOKED" \\\n'
                % deps.as_posix()),
               # package() names each CMake file unquoted, which splits at the space in this folder's path.
               ('    sed -e "s|${PREFIX_WIN}|\\$\\{_IMPORT_PREFIX\\}|g" -i ${_f}',
                '    sed -e "s|${PREFIX_WIN}|\\$\\{_IMPORT_PREFIX\\}|g" -i "${_f}"'),
               ('    sed -e "s|${MINGW_PREFIX}|\\$\\{_IMPORT_PREFIX\\}|g" -i ${_f}',
                '    sed -e "s|${MINGW_PREFIX}|\\$\\{_IMPORT_PREFIX\\}|g" -i "${_f}"'),
               ('         "${MINGW_PACKAGE_PREFIX}-ffmpeg"\n', ''),
               ('         "${MINGW_PACKAGE_PREFIX}-opencv"\n', ''),
               ('pkgdesc="A library for reading and writing images, including classes, utilities, and applications (mingw-w64)"',
                'pkgdesc="OpenImageIO for MoonRay for Modo: MSYS2 recipe 3.1.17.0-3 without FFmpeg, OpenCV, Qt, OpenGL, Python"')]
    for old, new in changes:
        if text.count(old) != 1:
            raise ValueError('The recipe changed: %r found %d times' % (old, text.count(old)))
        text = text.replace(old, new)
    return text


def patches(text):
    """The patches prepare() applies, in its order (its comment lines left out)."""
    body = text[text.index('prepare() {'):]
    body = body[:body.index('\n}\n')]
    lines = [line for line in body.splitlines() if not line.strip().startswith('#')]
    return re.findall(r'(\S+\.patch)\b', '\n'.join(lines))


def imports(path):
    out = subprocess.run([str(MSYS / 'ucrt64/bin/objdump.exe'), '-p', str(path)], capture_output=True, text=True,
                         errors='replace').stdout
    return re.findall(r'DLL Name:\s*(\S+)', out)


def main():
    pins = json.loads(PINS.read_text(encoding='utf-8'))
    for key in ('openimageio', 'robin_map'):
        path = ROOT / pins[key]['file']
        if not path.is_file() or sha(path) != pins[key]['sha256']:
            raise SystemExit('%s is missing or not the pinned file: %s (%s)' % (key, path, pins[key]['url']))
    source = ROOT / pins['openimageio']['file']
    # The keyring by its MSYS path: MSYS's gpg started from Windows reads a Windows path as another, empty keyring.
    signature = subprocess.run([str(MSYS / 'usr/bin/gpg.exe'), '--homedir', '/etc/pacman.d/gnupg', '--verify',
                                str(source) + '.sig', str(source)], capture_output=True, text=True)
    if signature.returncode != 0 or 'Good signature' not in signature.stderr:
        raise SystemExit('The source package signature does not check:\n' + signature.stderr)
    for folder in ('recipe', 'deps', 'package', 'bin'):
        if (OUT / folder).exists():
            shutil.rmtree(OUT / folder, onexc=_writable)
    unpack(ROOT / pins['robin_map']['file'], OUT / 'deps')
    unpack(source, OUT / 'recipe')
    work = OUT / 'recipe' / 'mingw-w64-openimageio'
    build = work / 'PKGBUILD'
    build.write_bytes(recipe(build.read_text(encoding='utf-8'), OUT / 'deps' / 'ucrt64').encode('utf-8'))
    env = dict(os.environ, MSYSTEM='UCRT64', MINGW_ARCH='ucrt64', CHERE_INVOKING='1')
    for key in ('PYTHONHOME', 'PYTHONPATH'):
        env.pop(key, None)
    log = OUT / 'makepkg.log'

    def makepkg(flags, mode):
        with log.open(mode, encoding='utf-8') as out:
            return subprocess.run([str(MSYS / 'usr/bin/bash.exe'), '-lc',
                                   'cd "$(cygpath -u "$0")" && makepkg-mingw --nodeps --noconfirm --nocheck ' + flags,
                                   str(work)], env=env, stdout=out, stderr=subprocess.STDOUT).returncode

    # In three steps, as the toolchain has no patch program: makepkg checks and extracts the sources, the recipe's
    # patches go in as prepare() puts them, in its order and with its command (patch -Nbp1: GNU patch, here Git for
    # Windows' own, started on its own so that its MSYS runtime and the toolchain's never meet in one shell; git apply
    # refuses the 2014 patch GNU patch takes with a little fuzz), and makepkg builds and packages.
    if makepkg('--nobuild --noprepare --cleanbuild -f', 'w') != 0:
        raise SystemExit('makepkg-mingw could not extract the sources: see %s' % log)
    tree = work / 'src' / 'OpenImageIO-3.1.17.0'
    order = patches(build.read_text(encoding='utf-8'))
    if order != ['0000-workaround-ansidecl-h-PTR-define-conflict.patch', '0002-mingw-putenv.patch',
                 '0003-backport-compiled-fmt-option.patch', '5129.patch']:
        raise SystemExit('The recipe applies other patches now: %s' % order)
    for patch in order:
        done = subprocess.run([PATCH, '-Nbp1', '-i', str(work / patch)], cwd=str(tree), capture_output=True, text=True)
        with log.open('a', encoding='utf-8') as out:
            out.write('patch -Nbp1 -i %s\n%s%s' % (patch, done.stdout, done.stderr))
        if done.returncode != 0:
            raise SystemExit('%s does not apply: %s' % (patch, (done.stdout + done.stderr).strip()))
    if makepkg('--noextract --noprepare -f', 'a') != 0:
        raise SystemExit('makepkg-mingw failed: see %s' % log)
    said = log.read_text(encoding='utf-8', errors='replace')
    if re.search(r'Downloading local|Building local|Cloning ', said):
        raise SystemExit('The build tried to fetch a dependency: see %s' % log)
    made = sorted(work.glob('mingw-w64-ucrt-x86_64-openimageio-*.pkg.tar.zst'))
    if len(made) != 1:
        raise SystemExit('Expected one package, found: %s' % [p.name for p in made])
    unpack(made[0], OUT / 'package')
    (OUT / 'bin').mkdir()
    files = {}
    for name in SHIPPED:
        shutil.copy2(OUT / 'package/ucrt64/bin' / name, OUT / 'bin' / name)
        bad = [dll for dll in imports(OUT / 'bin' / name) if FORBIDDEN.match(dll)]
        if bad:
            raise SystemExit('%s still loads %s' % (name, ', '.join(bad)))
        files[name] = sha(OUT / 'bin' / name)
    licence = OUT / 'package/ucrt64/share/licenses/openimageio/LICENSE.md'
    shutil.copy2(licence, OUT / 'bin' / 'OpenImageIO-LICENSE.md')
    (OUT / 'build.json').write_text(json.dumps({
        'recipe': pins['openimageio']['recipe'], 'source_sha256': pins['openimageio']['sha256'],
        'robin_map_sha256': pins['robin_map']['sha256'], 'package': made[0].name, 'files': files}, indent=2) + '\n',
        encoding='utf-8')
    print('Built %s: %s' % (OUT / 'bin', ', '.join(SHIPPED)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
