# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Build sdf_bake.exe (booleans/sdf_bake.cpp: a mesh's signed distance grid, for render booleans) into
build/native-avx/bin, linked statically so that it runs from a runtime folder with nothing beside it."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BIN = ROOT / 'toolchain/msys64/ucrt64/bin'
out = ROOT / 'build/native-avx/bin/sdf_bake.exe'
out.parent.mkdir(parents=True, exist_ok=True)
env = dict(os.environ, PATH=str(BIN) + os.pathsep + os.environ.get('PATH', ''))
done = subprocess.run([str(BIN / 'g++.exe'), '-O2', '-fopenmp', '-std=c++17', '-Wall', '-static', str(ROOT / 'booleans/sdf_bake.cpp'), '-o', str(out)],
                      env=env, capture_output=True, text=True)
print(done.stdout + done.stderr)
if done.returncode:
    sys.exit(done.returncode)
print('Built', out)
