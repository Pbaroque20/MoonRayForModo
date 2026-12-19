# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Run the built native renderer component tests without rebuilding."""
from pathlib import Path
import argparse
import os
import subprocess
import sys

root = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--isa', choices=('avx', 'avx2'), default='avx')
args = parser.parse_args()
sys.path.insert(0, str(root / 'kit/MoonRayForModo/python'))
from moonray_modo.cpu_isa import avx2_supported
if args.isa == 'avx2' and not avx2_supported():
    raise SystemExit('The AVX2 tests require a processor with AVX2 support.')
build = root / ('build/native-renderer-' + args.isa)
bin_dir = root / 'toolchain/msys64/ucrt64/bin'
environment = os.environ.copy()
environment['PATH'] = os.pathsep.join([str(build / 'bin'), str(build / 'log4cplus/bin'),
                                     str(bin_dir), environment.get('PATH', '')])
if 'MOONRAY_USE_OPTIX:BOOL=ON' in (build / 'CMakeCache.txt').read_text(encoding='utf-8'):
    cudart = root / 'toolchain/xpu/cuda_cudart-windows-x86_64-12.8.90-archive/bin'
    environment['PATH'] = str(cudart) + os.pathsep + environment['PATH']
result = subprocess.run([str(bin_dir / 'ctest.exe'), '--test-dir', str(build), '--output-on-failure'],
                        env=environment, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        creationflags=subprocess.CREATE_NO_WINDOW)
(build / 'test.log').write_text(result.stdout, encoding='utf-8')
print(result.stdout)
raise SystemExit(result.returncode)
