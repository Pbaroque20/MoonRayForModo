# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Bundle only the new native build and its resolved native DLL dependencies."""
from pathlib import Path
import hashlib
import json
import os
import re
import shutil
import subprocess
import argparse
import sys

root = Path(__file__).resolve().parents[1]
tools = root / 'toolchain/msys64/ucrt64/bin'
parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--destination', type=Path, default=root / 'runtime/native-avx')
parser.add_argument('--xpu',action='store_true')
parser.add_argument('--isa', choices=('avx','avx2','both'),
                    help='By default stage both on AVX2, or AVX on an AVX-only build host')
args=parser.parse_args()
sys.path.insert(0, str(root / 'kit/MoonRayForModo/python'))
from moonray_modo.cpu_isa import avx2_supported
isa = args.isa or ('both' if avx2_supported() else 'avx')
if isa == 'both':
    for variant in ('avx','avx2'):
        subprocess.run([sys.executable, __file__, '--isa', variant, '--destination', str(args.destination)]
                       + (['--xpu'] if args.xpu else []), check=True)
    raise SystemExit(0)
build = root / ('build/native-renderer-' + isa)
destination = args.destination.resolve()
cache=(build/'CMakeCache.txt').read_text(encoding='utf-8')
built_xpu='MOONRAY_USE_OPTIX:BOOL=ON' in cache
if args.xpu!=built_xpu: raise ValueError('Staging mode must match the renderer build (--xpu for an XPU build)')
if args.xpu and destination==(root/'runtime/native-avx').resolve(): raise ValueError('Use a separate XPU runtime destination')
if isa == 'avx2':
    if 'MODO_ISA:STRING=avx2' not in cache:
        raise ValueError('Expected an AVX2 build')
    if not (destination / 'moonray.exe').is_file():
        raise ValueError('Stage the AVX fallback at the destination first.')
    if args.xpu != (destination / 'shaders/OptixGPUPrograms.ptx').is_file():
        raise ValueError('Both runtime builds must have the same XPU support.')
    destination = destination / 'avx2'
elif 'MODO_ISA:STRING=avx2' in cache:
    raise ValueError('The fallback must use an AVX build.')
if not (build / 'bin/moonray.exe').is_file():
    raise SystemExit('The native renderer has not been built yet.')
# OpenImageIO, oiiotool and maketx built without FFmpeg (tools/build_oiio.py), found before the toolchain's MSYS2 build,
# which loads FFmpeg (GPL 3.0) and OpenCV's video module for movie files no one reads.
oiio = root / 'build/oiio/bin'
if not (oiio / 'libOpenImageIO-3.1.dll').is_file():
    raise SystemExit('Build OpenImageIO without FFmpeg first: tools/build_oiio.py')
search = [build / 'bin', build / 'log4cplus/bin', oiio, tools]
if args.xpu: search.append(root/'toolchain/xpu/cuda_cudart-windows-x86_64-12.8.90-archive/bin')
available = {path.name.lower(): path for directory in reversed(search)
             for path in directory.iterdir() if path.is_file()}
destination.mkdir(parents=True, exist_ok=True)
marker = destination / 'modo-avx2.json'
if isa == 'avx' and marker.exists():
    raise ValueError('Stage the AVX fallback at the runtime root, outside avx2/.')
# Invalidate an older fast sibling when replacing either side of the pair.
fast_marker = marker if isa == 'avx2' else destination / 'avx2' / 'modo-avx2.json'
if fast_marker.is_file():
    fast_marker.unlink()
manifest_path = destination / 'build-manifest.json'
previous = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.is_file() else {}
# Re-staging must never preserve a validation marker from an older binary.
validation = destination / 'validated-render.json'
if validation.exists():
    validation.unlink()
# Fail packaging rather than ship examples whose constructors cannot load.
for name in ('SphereGeometry.dll','SphereGeometry.so.proxy','BoxGeometry.dll','BoxGeometry.so.proxy'):
    if not (build/'bin'/name).is_file():
        raise ValueError('Rebuild the MoonShine geometry library before staging: '+name)
# Nor without MoonRay's display filters (and its switch displacement), which scenes may name.
for name in ('ColorCorrectDisplayFilter.so','ToonDisplayFilter.so','SwitchDisplacement.so'):
    if not (build/'bin'/name).is_file() or not (build/'bin'/(name+'.proxy')).is_file():
        raise ValueError('Build moonshine_displayfilter_library before staging: '+name)
pending = [build / 'bin/moonray.exe', build / 'bin/rdl2_convert.exe']
if isa == 'avx2':
    pending.append(build / 'bin/modo_cpu_isa.exe')
# These are standalone tools built by the kit scripts, independent of MoonRay's ISA.
# Some are accessed relative to the renderer directory rather than via PATH.
for name in ('modo_abc_reader.exe', 'modo_fur_grow.exe', 'modo_hair_grow.exe', 'modo_occlusion.exe',
             'modo_particles.exe', 'modo_vdb_grid.exe', 'sdf_bake.exe'):
    helper = root / 'build/native-avx/bin' / name
    if not helper.is_file() and isa == 'avx2':
        helper = destination.parent / name
    if helper.is_file():
        pending.append(helper)
if (build/'bin/modo_rdl_import.exe').is_file(): pending.append(build/'bin/modo_rdl_import.exe')
if (build/'bin/modo_display_stream.exe').is_file(): pending.append(build/'bin/modo_display_stream.exe')
# MoonRay's display filters over pictures already made (native-port/modo_display_filters.cpp).
if (build/'bin/modo_display_filters.exe').is_file(): pending.append(build/'bin/modo_display_filters.exe')
if (build/'bin/denoise.exe').is_file(): pending.append(build/'bin/denoise.exe')
pending.append(oiio / 'maketx.exe')
pending.append(oiio / 'oiiotool.exe')
pending += [path for path in (build / 'bin').iterdir()
            if path.suffix.lower() in ('.dll', '.so', '.proxy')]
pending += list(tools.glob('*OpenImageDenoise*cpu*.dll'))
# Preserve and revalidate the previously resolved dependency closure. Unchanged
# imports need not be inspected by launching objdump again for every DLL.
# Never let a cached dependency override the current build or cross an ISA boundary.
pending += [available[name.lower()] for name in previous if name.lower() in available and
            Path(name).suffix.lower() in ('.exe','.dll','.so','.proxy')]
manifest = {}
system = Path(os.environ['SystemRoot']) / 'System32'
while pending:
    source = pending.pop()
    key = source.name.lower()
    if key in manifest:
        continue
    target = destination / source.name
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    old = previous.get(key, {})
    if old.get('source') == str(source) and old.get('sha256') == digest and target.is_file():
        if hashlib.sha256(target.read_bytes()).hexdigest() == digest:
            manifest[key] = old
            continue
    shutil.copy2(source, target)
    manifest[key] = {'source': str(source), 'sha256': digest}
    output = subprocess.check_output([str(tools / 'objdump.exe'), '-p', str(source)],
        text=True, errors='replace', creationflags=subprocess.CREATE_NO_WINDOW)
    for name in re.findall(r'DLL Name:\s*(\S+)', output):
        dependency = available.get(name.lower())
        if dependency:
            pending.append(dependency)
        elif name.lower().startswith(('api-ms-win-', 'ext-ms-win-')) or (system / name).is_file():
            continue
        else:
            raise RuntimeError('Missing native DLL dependency: ' + name + ' required by ' + source.name)
# A runtime staged over an older one keeps the older one's libraries (previous, above): FFmpeg's among them, from when
# OpenImageIO loaded it. Stage into a new folder then.
ffmpeg = sorted(name for name in manifest if name.startswith(('avcodec', 'avformat', 'avutil', 'swscale', 'libopencv')))
if ffmpeg:
    raise SystemExit('The staged runtime holds ' + ', '.join(ffmpeg) + ', carried from an older staging: stage into a new folder')
# OIDN's Windows module loader requests this unprefixed basename even in
# MinGW builds; keep the imported lib-prefixed binary and a loader alias.
oidn_cpu = tools/'libOpenImageDenoise_device_cpu.dll'
if oidn_cpu.is_file():
    alias='OpenImageDenoise_device_cpu.dll'
    shutil.copy2(oidn_cpu,destination/alias)
    manifest[alias.lower()]={'source':str(oidn_cpu),'sha256':hashlib.sha256(oidn_cpu.read_bytes()).hexdigest()}
if args.xpu:
    assets={'shaders/OptixGPUPrograms.ptx':build/'shaders/OptixGPUPrograms.ptx',
        'licenses/CUDA.txt':root/'toolchain/xpu/cuda_cudart-windows-x86_64-12.8.90-archive/LICENSE',
        'licenses/OptiX.txt':root/'toolchain/xpu/optix-dev/LICENSE.txt'}
    for name,source in assets.items():
        target=destination/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target)
        manifest[name]={'source':str(source),'sha256':hashlib.sha256(source.read_bytes()).hexdigest()}
# Capability is tied to the staged executable, so a mismatched runtime cannot hang
# waiting for a protocol it does not implement. This is packaging, not a render test.
executable=destination/'moonray.exe'
if b'MOONRAY_MODO_SESSION' in executable.read_bytes():
    capability=destination/'modo-session.json'
    image = executable.read_bytes()
    features = {'protocol': 1, 'scene_memory': True, 'command_memory': True,
                'progressive_preview': b'Modo native progressive preview' in image,
                'saves': b'Modo session: saving the picture as it renders' in image,
                'holds': b'Modo held snapshot' in image, 'drains': b'finishing with what is in hand' in image,
                'important': b'important.txt' in image, 'scene_files': b'Modo session: scene files' in image,
                'bump_step': b'attrBumpStep' in (destination/'ModoTextureMap.so').read_bytes(),
                'pixel_filters': b'blackman-harris' in (destination/'libscene_rdl2.dll').read_bytes(),
                'executable_sha256': hashlib.sha256(image).hexdigest()}
    capability.write_text(json.dumps(features,indent=2),encoding='utf-8')
    manifest['modo-session.json']={'source':str(capability),'sha256':hashlib.sha256(capability.read_bytes()).hexdigest()}
# Pair-array support is tied to both the instancer DSO and geometry library.
instancer=destination/'RdlInstancerGeometry.dll'
if instancer.is_file() and b'xform_list_close' in instancer.read_bytes():
    capability=destination/'modo-instance-motion.json'
    hashes={name:hashlib.sha256((destination/name).read_bytes()).hexdigest()
            for name in ('RdlInstancerGeometry.dll','librendering_geom.dll')}
    capability.write_text(json.dumps({'version':1,'sha256':hashes},indent=2),encoding='utf-8')
    manifest[capability.name]={'source':str(capability),'sha256':hashlib.sha256(capability.read_bytes()).hexdigest()}
# Category support requires matching scene schema, scalar/vector accumulation,
# and film/output libraries. Marker does not claim render validation.
crypto_libs=('libscene_rdl2.dll','librendering_rndr.dll','moonray.exe')
if all((destination/n).is_file() for n in crypto_libs) and b'Modo surface category: 0 primary deep ID' in (destination/crypto_libs[0]).read_bytes() and b'Cryptomatte category unavailable' in (destination/crypto_libs[1]).read_bytes():
    capability=destination/'modo-crypto-categories.json'
    hashes={n:hashlib.sha256((destination/n).read_bytes()).hexdigest() for n in crypto_libs}
    capability.write_text(json.dumps({'version':1,'surface_categories':['object','material','asset'],'volume_coverage':False,'render_validated':False,'sha256':hashes},indent=2),encoding='utf-8')
    manifest[capability.name]={'source':str(capability),'sha256':hashlib.sha256(capability.read_bytes()).hexdigest()}
if isa == 'avx2':
    metadata = json.dumps({'isa': 'avx2', 'xpu': args.xpu}, indent=2).encode()
    manifest[marker.name] = {'source': str(marker), 'sha256': hashlib.sha256(metadata).hexdigest()}
(destination / 'build-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
if isa == 'avx2':
    marker.write_bytes(metadata)
print('Staged', len(manifest), 'native binaries in', destination)
