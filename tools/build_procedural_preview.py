# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Build modo_procedural_preview.dll, which draws a Modo procedural node's picture for the MoonShine graph editor at once
(native-port/maps/ModoProcedural/procedural_preview.cpp, from modo_patterns.h), so it follows a value while it is dragged.
The kit loads it into Modo's own Python (ctypes, node_previews.live) from its bin folder.

Usage: build_procedural_preview.py [kit bin folder to copy it into ...]   (the repository kit's bin by default)
The compiler is the toolchain's own; the library needs nothing beyond the C++ library, which is linked into it."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UCRT = ROOT / 'toolchain/msys64/ucrt64'
FOLDER = ROOT / 'native-port/maps/ModoProcedural'
SOURCE = FOLDER / 'procedural_preview.cpp'
TARGET = ROOT / 'build/native-avx/bin/modo_procedural_preview.dll'


def main():
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    # No fused multiply-add, as the engines' own builds of the patterns. Static runtime: the library loads in Modo with
    # nothing of the toolchain beside it.
    command = [str(UCRT / 'bin/g++.exe'), '-O2', '-std=c++17', '-ffp-contract=off', '-shared', '-I', str(FOLDER), str(SOURCE),
               '-o', str(TARGET), '-static', '-static-libgcc', '-static-libstdc++']
    env = dict(os.environ, PATH=str(UCRT / 'bin') + os.pathsep + os.environ.get('PATH', ''))
    done = subprocess.run(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if done.returncode:
        raise SystemExit(done.stdout.decode(errors='replace')[-4000:])
    print('Built', TARGET)
    for folder in sys.argv[1:] or [str(ROOT / 'kit/MoonRayForModo/bin')]:
        shutil.copy2(TARGET, Path(folder) / TARGET.name)
        print('Copied into', folder)


if __name__ == '__main__':
    main()
