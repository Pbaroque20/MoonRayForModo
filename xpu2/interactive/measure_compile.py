# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What XPU2's main GPU module costs OptiX to compile, variant by variant (the compile-time refactor of 2026-12-10).

measure_compile.py --runtime <runtime-xpu2 of a build> --out <folder> [variant ...]

A variant is a set of the XPU2_MEASURE_* switches (round_xpu2.h, async_gpu.cu) and OptiX levels: module 0's program
(async_gpu.cu) is compiled by NVRTC with build_async.py's own flags plus the variant's, put into a copy of the runtime,
and compiled by OptiX alone (XPU2_COMPILE_MODULES=0) with its disk cache off, so every variant compiles from nothing.
Prints and writes (results.json) each variant's seconds. Never installs anything."""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from build_async import FAST_FLAGS, HEADERS  # noqa: E402
from gpu_build import compile_ptx  # noqa: E402

ROOT = HERE.parents[1]
# The main module's own flags, as build_async.py compiles it.
MAIN = ['-DXPU2_MATERIAL_MODULE=1', '-DXPU2_LIGHT_MODULE=1', '-DXPU2_LOBE_MODULE=1', '-DXPU2_EXTRAS_MODULE=1',
        '-DXPU2_VOLUME_MODULE=1']
VARIANTS = {
    'today': ([], {}),
    'refactor': ([], {}),  # the source as it is now, kept apart from today's (the baseline before the refactor)
    'no-rounds': (['-DXPU2_MEASURE_NO_ROUNDS'], {}),
    'no-blends': (['-DXPU2_MEASURE_NO_BLENDS'], {}),
    'no-pocket': (['-DXPU2_MEASURE_NO_POCKET'], {}),
    'no-booleans': (['-DXPU2_MEASURE_NO_BOOLEANS'], {}),
    'level2': ([], {'XPU2_OPTIX_LEVELS': '0:2'}),
    'level1': ([], {'XPU2_OPTIX_LEVELS': '0:1'}),
}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--runtime', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('variants', nargs='*', default=list(VARIANTS))
    a = p.parse_args()
    a.out.mkdir(parents=True, exist_ok=True)
    results_file = a.out / 'results.json'
    results = json.loads(results_file.read_text(encoding='utf-8')) if results_file.is_file() else {}
    for name in a.variants:
        flags, env_extra = VARIANTS[name]
        folder = a.out / name
        if folder.exists():
            shutil.rmtree(folder)
        (folder / 'ptx').mkdir(parents=True)
        began = time.perf_counter()
        ptx, _ = compile_ptx(ROOT, folder / 'ptx', 'async_gpu.cu', HEADERS, FAST_FLAGS + MAIN + flags)
        nvrtc = time.perf_counter() - began
        runtime = folder / 'runtime-xpu2'
        shutil.copytree(a.runtime, runtime)
        shutil.copyfile(ptx, runtime / 'async_gpu.ptx')
        env = dict(os.environ, XPU2_COMPILE_MODULES='0', OPTIX_CACHE_MAXSIZE='0', XPU2_SHADER_MARKS=str(folder / 'marks'),
                   **env_extra)  # own marks: an earlier build's mark of the same programs would skip the compile
        began = time.perf_counter()
        r = subprocess.run([str(runtime / 'moonray_xpu2.exe'), '--compile-shaders'], env=env, capture_output=True, text=True,
                           timeout=7200)
        wall = time.perf_counter() - began
        log = r.stdout + r.stderr
        (folder / 'compile.log').write_text(log, encoding='utf-8')
        found = re.search(r'OptiX module 0 compiled at ([\d.]+) s', log)
        results[name] = {'optix_module0_s': float(found.group(1)) if found else None, 'wall_s': round(wall, 1),
                         'nvrtc_s': round(nvrtc, 1), 'ptx_lines': sum(1 for _ in open(ptx, encoding='utf-8', errors='replace')),
                         'flags': flags, 'env': env_extra, 'exit': r.returncode}
        results_file.write_text(json.dumps(results, indent=1), encoding='utf-8')
        shutil.rmtree(runtime)
        print('%-12s module 0 %s s (wall %.0f s, PTX %d lines)' % (name, results[name]['optix_module0_s'], wall,
                                                                     results[name]['ptx_lines']), flush=True)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
