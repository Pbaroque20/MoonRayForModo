# SPDX-License-Identifier: Apache-2.0
"""Choose a complete Windows renderer before starting MoonRay or loading its DLLs."""
import ctypes
import functools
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
