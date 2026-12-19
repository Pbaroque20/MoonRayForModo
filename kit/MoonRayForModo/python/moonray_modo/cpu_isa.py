# SPDX-License-Identifier: Apache-2.0
"""Choose a complete Windows renderer before starting MoonRay or loading its DLLs."""
import ctypes
import functools
import hashlib
import json
import os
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


def select(directory, prefer_avx2=True):
    """Honor saved paths to either member of a pair, including on an AVX-only host."""
    root = portable_root(directory)
    use_avx2 = prefer_avx2 and avx2_supported()
    xpu = (root / 'shaders/OptixGPUPrograms.ptx').is_file()
    if (root / 'modo-avx2.json').is_file():
        if use_avx2 and _ready(root, xpu):
            return root
        raise ValueError('This AVX2 runtime is incomplete or unsupported. Choose the AVX runtime folder.')
    if use_avx2 and _ready(root / 'avx2', xpu):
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
