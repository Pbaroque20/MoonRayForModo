# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Native Windows/AVX source-build experiment, with reproducible command logs."""
import os
import argparse
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
BIN = ROOT / 'toolchain/msys64/ucrt64/bin'
renderer = '--renderer' in sys.argv
scene = '--scene' in sys.argv or renderer
parser = argparse.ArgumentParser(add_help=False)
parser.add_argument('--isa', choices=('avx', 'avx2', 'both'))
options, rest = parser.parse_known_args()
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo.cpu_isa import avx2_supported
can_run_avx2 = avx2_supported()
# Build the portable runtime first. On capable build machines produce both by default.
isa = options.isa or ('both' if can_run_avx2 else 'avx')
if isa == 'both':
    for variant in ('avx', 'avx2'):
        subprocess.run([sys.executable, __file__, '--isa', variant, *rest], check=True)
    raise SystemExit(0)
print('Building MoonRay for ' + isa.upper(), flush=True)
BUILD = ROOT / (('build/native-renderer-' if renderer else 'build/native-') + isa)
env = os.environ.copy()
env['PATH'] = os.pathsep.join([str(BIN), str(BUILD / 'bin'), str(BUILD / 'log4cplus/bin'), env.get('PATH', '')])
if '--xpu' in sys.argv:
    # The bucket probe loads rendering_rndr.dll and its CUDA runtime before staging.
    cudart = ROOT / 'toolchain/xpu/cuda_cudart-windows-x86_64-12.8.90-archive/bin'
    env['PATH'] = str(cudart) + os.pathsep + env['PATH']
for key in ('PYTHONHOME', 'PYTHONPATH', 'QT_PLUGIN_PATH', 'QT_QPA_PLATFORM_PLUGIN_PATH'):
    env.pop(key, None)
BUILD.mkdir(parents=True, exist_ok=True)
# OpenMoonRay's generated include directories normally use POSIX-style symlinks.
# Pre-create the equivalent local junctions on Windows without requiring developer mode.
links = [('scene-rdl2', 'scene_rdl2')] if scene else []
if renderer:
    links.extend([('mcrt-denoise', 'mcrt_denoise'), ('moonray', 'moonray')])
for folder, package in links:
    target = BUILD / folder / 'lib'
    link = BUILD / folder / 'include' / package
    if not link.is_dir():
        target.mkdir(parents=True, exist_ok=True)
        link.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive', '-Command',
                        'New-Item -ItemType Junction -Path $env:MR_LINK -Target $env:MR_TARGET -ErrorAction Stop | Out-Null'],
                       env=dict(env, MR_LINK=str(link), MR_TARGET=str(target)), check=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)


def run(args, name):
    with (BUILD / (name + '.log')).open('w', encoding='utf-8') as log:
        log.write(subprocess.list2cmdline([str(x) for x in args]) + '\n')
        log.flush()
        completed = subprocess.run([str(x) for x in args], cwd=ROOT, env=env,
            stdout=log, stderr=subprocess.STDOUT, creationflags=subprocess.CREATE_NO_WINDOW)
    output = (BUILD / (name + '.log')).read_text(encoding='utf-8', errors='replace')
    errors = [line for line in output.splitlines() if 'error:' in line or 'Error ' in line or 'FAILED:' in line]
    print('\n'.join(errors[:25]) if errors else output[-3000:], flush=True)
    if completed.returncode:
        raise SystemExit(completed.returncode)

if renderer:
    driver = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/rndr/RenderFrame.cc'
    if 'modoTileWork' not in driver.read_text(encoding='utf-8'):
        raise SystemExit('Apply the native Windows patches first with tools/apply_feature_patches.py')
    run([sys.executable, ROOT / 'tools/port_crypto_categories.py'], 'port-crypto-categories')
    run([sys.executable, ROOT / 'tools/port_instance_motion.py'], 'port-instance-motion')
    run([sys.executable, ROOT / 'tools/port_instance_indices.py'], 'port-instance-indices')
    run([sys.executable, ROOT / 'tools/port_persistent.py'], 'port-persistent')
    run([sys.executable, ROOT / 'tools/port_runtime_paths.py'], 'port-runtime-paths')
    run([sys.executable, ROOT / 'tools/port_buckets.py'], 'port-buckets')

configure_args = [BIN / 'cmake.exe', '-S', ROOT / 'native-port', '-B', BUILD, '-G', 'Ninja',
     '-DMOONRAY_SKIP_DSO_JSON=' + ('ON' if isa == 'avx2' and not can_run_avx2 else 'OFF'),
     '-DMODO_ISA=' + isa, '-DCMAKE_BUILD_TYPE=Release', '-DCMAKE_C_COMPILER=' + str(BIN / 'gcc.exe'),
     '-DCMAKE_CXX_COMPILER=' + str(BIN / 'g++.exe'), '-DCMAKE_ISPC_COMPILER=' + str(BIN / 'ispc.exe'),
     '-DCMAKE_MAKE_PROGRAM=' + str(BIN / 'ninja.exe'),
     '-DCMAKE_RC_FLAGS=--preprocessor=gcc --preprocessor-arg=-E --preprocessor-arg=-xc --preprocessor-arg=-DRC_INVOKED',
     '-DBUILD_SCENE_RDL2=' + ('ON' if scene else 'OFF'),
     '-DBUILD_MOONRAY=' + ('ON' if renderer else 'OFF'),
     '-DMOONRAY_WINDOWS_XPU=' + ('ON' if '--xpu' in sys.argv else 'OFF'),
     '-DCMAKE_POLICY_VERSION_MINIMUM=3.5']
cache=(BUILD/'CMakeCache.txt').read_text(encoding='utf-8') if (BUILD/'CMakeCache.txt').is_file() else ''
xpu_matches=('MOONRAY_WINDOWS_XPU:BOOL=ON' in cache)==('--xpu' in sys.argv)
cross_matches = ('MOONRAY_SKIP_DSO_JSON:BOOL=ON' in cache) == (isa == 'avx2' and not can_run_avx2)
if '--build-only' not in sys.argv or not cross_matches or not (BUILD / 'build.ninja').exists() or not xpu_matches:
    run(configure_args, 'configure')
targets = ['moonray_avx_probe', 'moonray_ispc_mask_probe'] + (['rdl2_print', 'moonray_codec_probe', 'moonray_platform_probe'] if scene else [])
if renderer:
    if '--dsos' in sys.argv:
        targets.append('rdl2_convert')
    targets.extend(['moonray_desktop_renderer' if '--dsos' in sys.argv else 'moonray', 'moonray_desktop_probe', 'moonray_embree_probe', 'moonray_bucket_probe'])
jobs = os.environ.get('MOONRAY_BUILD_JOBS', '8')
run([BIN / 'cmake.exe', '--build', BUILD, '--parallel', jobs, '--target'] + targets + ['--', '-k', '20'], 'compile')
if isa == 'avx2' and not can_run_avx2:
    print('Cross-built AVX2 on an AVX host. Run CTest on AVX2 hardware before release.', flush=True)
elif '--skip-tests' not in sys.argv:
    run([BIN / 'ctest.exe', '--test-dir', BUILD, '--output-on-failure'], 'test')
else:
    print('Build completed; tests explicitly deferred.', flush=True)
