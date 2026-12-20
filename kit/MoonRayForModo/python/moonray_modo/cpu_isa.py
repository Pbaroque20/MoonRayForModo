# SPDX-License-Identifier: Apache-2.0
"""Choose a complete Windows renderer before starting MoonRay or loading its DLLs."""
import ctypes
import functools
import hashlib
import json
import os
import shutil
import threading
from pathlib import Path


@functools.lru_cache(maxsize=1)
def avx2_supported():
    if os.name != 'nt':
        return False
    try:
        # Windows checks extended processor state support as well as the CPU feature.
        return bool(ctypes.windll.kernel32.IsProcessorFeaturePresent(40))  # PF_AVX2_INSTRUCTIONS_AVAILABLE
    except (AttributeError, OSError):
        return False


def portable_root(directory):
    """Keep the AVX fallback when packaging a runtime selected on an AVX2 machine."""
    directory = Path(directory)
    if directory.name.lower() == 'avx2' and (directory.parent / 'moonray.exe').is_file():
        return directory.parent
    return directory


def _ready(directory, xpu):
    # Written last by staging, invalidated when either side of the pair is replaced.
    try:
        marker = json.loads((directory / 'modo-avx2.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return False
    if not isinstance(marker, dict) or marker.get('isa') != 'avx2' or marker.get('xpu') is not xpu:
        return False
    required = ('moonray.exe', 'librendering_rndr.dll', 'libscene_rdl2.dll', 'modo-session.json')
    return all((directory / name).is_file() for name in required) and (
        (directory / 'shaders/OptixGPUPrograms.ptx').is_file() == xpu)


# The AVX2 runtime's files that are the AVX runtime's own, byte for byte (third-party libraries, helper programs): left
# out of the download and listed in SHARED (tools/package_development_release.py), and put back from the AVX runtime
# beside it the first time the AVX2 runtime is chosen (complete), once, a second or so. Copies, not hard links: a release
# extracted over an older one (INSTALLATION.md asks for a fresh folder, not everyone does) writes into the files it
# replaces, and a file shared before and the AVX2 build's own now would be written through its link into the AVX runtime
# too. The user, 2026-12-20: "if we can cut download by not re-duplicating AVX libraries" (188 files, 370 MB of the AVX2
# runtime's 646, some 200 MB of the runtime download). DONE holds the listing's checksum once every file is in place, so
# later looks read one small file.
SHARED = 'modo-avx2-shared.json'
DONE = 'modo-avx2-shared.done'


def _digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def complete(directory):
    """Whether the AVX2 runtime in directory is whole: each file its SHARED listing names, missing or not as listed, put
    back from the AVX runtime above it (checked against the listing). True where it lists none; False where one cannot
    be put back (the AVX runtime then renders)."""
    directory = Path(directory)
    try:
        listing = (directory / SHARED).read_bytes()
    except OSError:
        return True
    stamp = hashlib.sha256(listing).hexdigest()
    try:
        if (directory / DONE).read_text(encoding='utf-8').strip() == stamp:
            return True
    except OSError:
        pass
    try:
        files = json.loads(listing.decode('utf-8'))['files']
        if not isinstance(files, dict):
            return False
    except (ValueError, KeyError, TypeError, UnicodeDecodeError):
        return False
    for name, sha in sorted(files.items()):
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts or not isinstance(sha, str):
            return False
        target, source = directory / relative, directory.parent / relative
        try:
            if target.is_file() and _digest(target) == sha:
                continue
            if not source.is_file() or _digest(source) != sha:
                return False
            target.parent.mkdir(parents=True, exist_ok=True)
            staged = target.with_name('%s.%d-%d.partial' % (target.name, os.getpid(), threading.get_ident()))
            try:
                shutil.copy2(source, staged)
                os.replace(staged, target)
            finally:
                if staged.exists():
                    staged.unlink()
        except OSError:
            return False
    try:
        (directory / DONE).write_text(stamp, encoding='utf-8')
    except OSError:
        pass
    return True


def select(directory, prefer_avx2=True):
    """Honor saved paths to either member of a pair, including on an AVX-only host."""
    root = portable_root(directory)
    use_avx2 = prefer_avx2 and avx2_supported()
    xpu = (root / 'shaders/OptixGPUPrograms.ptx').is_file()
    if (root / 'modo-avx2.json').is_file():
        if use_avx2 and complete(root) and _ready(root, xpu):
            return root
        raise ValueError('This AVX2 runtime is incomplete or unsupported. Choose the AVX runtime folder.')
    if use_avx2 and complete(root / 'avx2') and _ready(root / 'avx2', xpu):
        return root / 'avx2'
    return root


# Both XPU2 sessions use the same PTX, tables, proxies and reference DLLs.
# A partially copied AVX2 pair must not run alongside an older fallback.
XPU2_AVX = 'moonray_xpu2.exe'
XPU2_AVX2 = 'moonray_xpu2_avx2.exe'
XPU2_GEOM_AVX2 = 'xpu2_geom_avx2.dll'


@functools.lru_cache(maxsize=8)
def _matches(path, size, mtime_ns, expected):
    # Cache by file revision, including a replacement made during a Modo session.
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest() == expected


def select_xpu2(directory, prefer_avx2=True):
    """Return the session executable. Older kits have only the AVX executable."""
    directory = Path(directory)
    base = directory / XPU2_AVX
    if not prefer_avx2 or not avx2_supported():
        return base
    try:
        manifest = json.loads((directory / 'xpu2-runtime.json').read_text(encoding='utf-8'))
        pair = manifest['avx2']
        for path, sha in ((base, manifest['executable_sha256']),
                          (directory / XPU2_AVX2, pair[XPU2_AVX2]),
                          (directory / XPU2_GEOM_AVX2, pair[XPU2_GEOM_AVX2])):
            info = path.stat()
            if not isinstance(sha, str) or not _matches(path, info.st_size, info.st_mtime_ns, sha):
                return base
    except (OSError, KeyError, TypeError, ValueError):
        return base
    return directory / XPU2_AVX2
