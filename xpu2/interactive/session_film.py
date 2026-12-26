# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A dwVintageFilter's film on the pictures of XPU2's session (native-port/modo_film_image.h): what it is made from, and its
kernels, for build_session.py."""
import subprocess
from pathlib import Path

from fallback import environment

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
# Beside the session's own sources and native-port's headers.
SOURCES = tuple(ROOT / n for n in ('vintage/film.isph', 'vintage/film_picture.ispc', 'vintage/film_picture.h', 'vintage/film_settings.h',
                                   'vintage/VintageStocks.h', 'moonlightipr/session/display_lut.h')) + (HERE / 'session_film.py',)


def film_kernels(source, out, isa):
    """film_picture.ispc by the development tree's ISPC, for one kind of processor, as the session is; without fused
    multiply-adds, so that a film is the same on every one. Its object, and the flag that finds its header."""
    source, out = Path(source).resolve(), Path(out).resolve()
    out.mkdir(exist_ok=False)
    tools = source / 'toolchain/msys64/ucrt64/bin'
    target = {'avx': 'avx1-i32x8', 'avx2': 'avx2-i32x8'}[isa]
    done = subprocess.run([str(tools / 'ispc.exe'), '-O2', str(ROOT / 'vintage/film_picture.ispc'), '-o', str(out / 'film_picture.o'),
                           '-h', str(out / 'film_picture_ispc.h'), '--target=' + target, '--opt=disable-fma', '--pic', '--woff'],
                          env=environment(tools, out), capture_output=True, text=True, errors='replace', creationflags=subprocess.CREATE_NO_WINDOW)
    if done.returncode:
        raise RuntimeError("ISPC failed on the film: " + done.stderr[-800:])
    return [out / 'film_picture.o'], ['-I' + str(out)]
