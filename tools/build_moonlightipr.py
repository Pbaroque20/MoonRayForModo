# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Build the MoonLightIPR GPU preview module and, with --probe, run its standalone check."""
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
BIN = ROOT / 'toolchain/msys64/ucrt64/bin'
# (--build <folder>: elsewhere, for a worktree whose build folder is another checkout's.)
BUILD = pathlib.Path(sys.argv[sys.argv.index('--build') + 1]) if '--build' in sys.argv else ROOT / 'build/moonlightipr'
CUDART = ROOT / 'toolchain/xpu/cuda_cudart-windows-x86_64-12.8.90-archive/bin'
env = os.environ.copy()
env['PATH'] = os.pathsep.join([str(BIN), str(CUDART), env.get('PATH', '')])
for key in ('PYTHONHOME', 'PYTHONPATH'):
    env.pop(key, None)
BUILD.mkdir(parents=True, exist_ok=True)

def run(args, name):
    with (BUILD / (name + '.log')).open('w', encoding='utf-8') as log:
        log.write(subprocess.list2cmdline([str(x) for x in args]) + '\n')
        log.flush()
        completed = subprocess.run([str(x) for x in args], cwd=ROOT, env=env,
            stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
    output = (BUILD / (name + '.log')).read_text(encoding='utf-8', errors='replace')
    errors = [line for line in output.splitlines() if 'error' in line.lower() or 'FAILED:' in line]
    print('\n'.join(errors[:25]) if errors and completed.returncode else output[-3000:], flush=True)
    if completed.returncode:
        raise SystemExit(completed.returncode)

# ISPC Texture Compressor's kernels (src/texture_prep.cpp), for SSE2 up to AVX2, the best chosen as it runs; made again
# only where the kernel source is newer.
TEXCOMP = BUILD / 'texcomp'
KERNEL_ISPC = ROOT / 'upstream/ISPCTextureCompressor/ispc_texcomp/kernel.ispc'
if not (TEXCOMP / 'kernel_ispc.h').exists() or (TEXCOMP / 'kernel_ispc.h').stat().st_mtime < KERNEL_ISPC.stat().st_mtime:
    TEXCOMP.mkdir(parents=True, exist_ok=True)
    run([BIN / 'ispc.exe', '-O2', KERNEL_ISPC, '-o', TEXCOMP / 'kernel.o', '-h', TEXCOMP / 'kernel_ispc.h',
         '--target=sse2-i32x4,sse4-i32x4,avx1-i32x8,avx2-i32x8', '--opt=fast-math', '--pic', '--woff'], 'texcomp')
# A dwVintageFilter's film on the session's pictures (native-port/modo_film_image.h): its kernels, for the same processors;
# without fused multiply-adds, so that a film is the same on every one.
FILM = BUILD / 'film'
FILM_ISPC = [ROOT / 'vintage' / name for name in ('film_picture.ispc', 'film.isph')]
if not (FILM / 'film_picture_ispc.h').exists() or (FILM / 'film_picture_ispc.h').stat().st_mtime < max(p.stat().st_mtime for p in FILM_ISPC):
    FILM.mkdir(parents=True, exist_ok=True)
    run([BIN / 'ispc.exe', '-O2', FILM_ISPC[0], '-o', FILM / 'film_picture.o', '-h', FILM / 'film_picture_ispc.h',
         '--target=sse2-i32x4,sse4-i32x4,avx1-i32x8,avx2-i32x8', '--opt=disable-fma', '--pic', '--woff'], 'film')
if '--build-only' not in sys.argv or not (BUILD / 'build.ninja').exists():
    run([BIN / 'cmake.exe', '-S', ROOT / 'moonlightipr', '-B', BUILD, '-G', 'Ninja',
         '-DCMAKE_BUILD_TYPE=Release', '-DCMAKE_CXX_COMPILER=' + str(BIN / 'g++.exe'),
         '-DCMAKE_MAKE_PROGRAM=' + str(BIN / 'ninja.exe')], 'configure')
run([BIN / 'cmake.exe', '--build', BUILD, '--target', 'moonlightipr_probe', 'moonlightipr_session', 'modo_composite', 'transform_blend_test'], 'compile')
# Where a moving transform stands between the shutter's ends, checked before anything is rendered with it.
run([BUILD / 'bin/transform_blend_test.exe'], 'transform blend')
# The kernel without each set of its heavy features, for scenes that do not use them (compile_moonlightipr_variants.py).
run([sys.executable, ROOT / 'tools/compile_moonlightipr_variants.py', ROOT / 'moonlightipr/src/device/kernel.cu', BUILD / 'shaders'], 'kernel variants')
if '--probe' in sys.argv:
    images = BUILD / 'probe'
    images.mkdir(exist_ok=True)
    run([BUILD / 'bin/moonlightipr_probe.exe', BUILD / 'shaders/MoonLightIPRKernel.ptx', images], 'probe')
if '--session' in sys.argv:
    run([sys.executable, ROOT / 'tools/check_moonlightipr_session.py'], 'session')
