# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Build the native geometry adapter (MoonRayGeometry.lx) using the user-supplied Modo SDK.

The PView preview adapter this once also built is gone: Modo cannot host an external
renderer in its native PView. --geometry-only is still accepted, and is now the only mode.
"""
import hashlib
import argparse
import json
import os
from pathlib import Path
import subprocess
root=Path(__file__).resolve().parents[1]
sdk=root/'upstream/modo-sdk-661446/LXSDK_661446'
meshopt=root/'upstream/meshoptimizer/src'
compiler=root/'toolchain/msys64/ucrt64/bin/g++.exe'
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output-dir',type=Path,default=root/'build/modo-bridge')
parser.add_argument('--geometry-only',action='store_true')
parser.add_argument('--skip-tests',action='store_true')
args=parser.parse_args()
folder=args.output_dir.resolve(); folder.mkdir(parents=True,exist_ok=True)
binary='MoonRayGeometry.lx'
env=os.environ.copy(); env['PATH']=str(compiler.parent)+os.pathsep+env.get('PATH','')
command=[str(compiler),'-std=c++17','-shared','-O2','-ffp-contract=off','-D_WIN32','-D_WIN64','-DWIN32',
    '-static','-static-libgcc','-static-libstdc++','-I'+str(sdk/'include'),'-I'+str(meshopt),
    str(root/'native-modo/geometry_bridge.cpp'),str(root/'native-modo/render_cache.cpp'),str(root/'native-modo/guard.cpp'),str(root/'native-modo/mesh_reader.cpp'),str(root/'native-modo/mesh_digest.cpp'),str(root/'native-modo/live_window.cpp'),str(root/'native-modo/kept_runs.cpp'),str(root/'native-modo/rows_math.cpp'),str(root/'native-modo/read_ahead.cpp'),str(root/'native-modo/smooth_normals.cpp'),str(root/'native-modo/environment_blend.cpp'),str(root/'native-modo/fur_reader.cpp'),str(root/'native-modo/triangulate.cpp'),str(root/'native-modo/vertex_maps.cpp'),str(root/'native-modo/subdivision_creases.cpp'),str(root/'native-modo/projections.cpp'),str(root/'native-modo/curves.cpp'),str(root/'native-modo/simplify.cpp'),str(root/'native-modo/shader_stacks.cpp'),str(root/'native-modo/vdb_viewport.cpp'),str(root/'native-modo/ocean_viewport.cpp'),str(root/'native-modo/procedural_bake.cpp'),str(root/'native-modo/smooth_split.cpp'),str(root/'native-modo/round_transfer.cpp'),str(root/'native-modo/scene_meshes.cpp'),str(root/'native-modo/surface_list.cpp'),str(root/'native-modo/places.cpp'),str(root/'native-modo/doorman.cpp'),str(root/'native-modo/constant_maps.cpp'),str(root/'native-modo/skin.cpp'),str(root/'native-modo/pick.cpp'),str(root/'native-modo/dots.cpp'),str(root/'native-modo/readings.cpp'),
    # meshoptimizer's simplifier (MIT, upstream/meshoptimizer, v0.22), for simplify.cpp.
    *[str(meshopt/name) for name in ('allocator.cpp','indexgenerator.cpp','simplifier.cpp')],
    str(sdk/'common/cwrap.cpp'),str(sdk/'common/util.cpp'),
    # What MoonRay's files are unpacked with (MIT, the runtime's libdeflate), for readings.cpp; and what a scene's reading is kept
    # packed by (BSD, the runtime's zstd; libdeflate's checksums), for kept_runs.cpp.
    str(compiler.parents[1]/'lib/libdeflate.a'),str(compiler.parents[1]/'lib/libzstd.a'),
    '-o',str(folder/binary)]
with (folder/'build.log').open('w') as log:
    result=subprocess.run(command,env=env,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
print((folder/'build.log').read_text(errors='replace')[-7000:])
if result.returncode: raise SystemExit(result.returncode)
(folder/'build.json').write_text(json.dumps({'sdk_build':661446,
    'image_scaling_tests_passed':False, 'geometry_only':True,
    'sdk_version_sha256':hashlib.sha256((sdk/'include/lxversion.h').read_bytes()).hexdigest(),
    'plugin_sha256':hashlib.sha256((folder/binary).read_bytes()).hexdigest()},indent=2))
print('Built native Modo geometry adapter')
