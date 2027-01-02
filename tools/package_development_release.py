# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Package a development kit/runtime with integrity checks, not render validation."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import zipfile
import xml.etree.ElementTree as ET

ROOT=Path(__file__).resolve().parents[1]
def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
    return h.hexdigest()

# cpu_isa.SHARED, written here and read by the kit.
SHARED='modo-avx2-shared.json'
# The AVX2 runtime's own markers and listings, never taken from the AVX runtime even where they match.
AVX2_OWN={'build-manifest.json','modo-avx2.json','modo-session.json',SHARED,'modo-avx2-shared.done'}

def shared_with_avx(runtime):
    """The files of runtime/avx2 the AVX runtime holds byte for byte, by their path in avx2: their SHA-256."""
    avx2=runtime/'avx2';shared={}
    if not (avx2/'modo-avx2.json').is_file():return shared
    for p in sorted(avx2.rglob('*')):
        if not p.is_file() or p.name in AVX2_OWN or '__pycache__' in p.parts:continue
        name=p.relative_to(avx2).as_posix();twin=runtime/name
        if twin.is_file() and twin.stat().st_size==p.stat().st_size:
            sha=digest(p)
            if digest(twin)==sha:shared[name]=sha
    return shared

def runtime_list(archive,version):
    """The files of a packed Windows runtime, as the list packed with them names them."""
    with zipfile.ZipFile(archive) as held:
        return json.loads(held.read('MoonRayForModo/MoonRayForModo-'+version+'-windows-runtime-manifest.json'))['files']

def check_same_runtime(archive,version,older_archive,older):
    """A release whose kit takes an older one's runtime for its own (install_audit.SAME_RUNTIME) holds the very same."""
    now,then=runtime_list(archive,version),runtime_list(older_archive,older)
    other=sorted(name for name in set(now)|set(then) if now.get(name)!=then.get(name))
    if other:raise ValueError('install_audit.SAME_RUNTIME says the runtime of %s is that of %s, but %d files differ: %s'%(version,older,len(other),', '.join(other[:5])))

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kit-only',action='store_true',help='Repackage the kit while retaining the already packaged runtime archive')
    parser.add_argument('--runtime',type=Path,required=True)
    parser.add_argument('--geometry',type=Path,required=True)
    parser.add_argument('--xpu2-runtime',type=Path,required=True,help="XPU2's runtime folder (an XPU2 session build's runtime-xpu2), packaged beside the runtime as runtime-xpu2")
    args=parser.parse_args()
    runtime=args.runtime.resolve();geometry=args.geometry.resolve();xpu2_runtime=args.xpu2_runtime.resolve()
    # XPU2's runtime as its build left it: its preview session, every GPU program and library its manifest names.
    xpu2_manifest=json.loads((xpu2_runtime/'xpu2-runtime.json').read_text(encoding='utf-8'))
    if digest(xpu2_runtime/'moonray_xpu2.exe')!=xpu2_manifest['executable_sha256']:raise ValueError('XPU2 runtime checksum mismatch: moonray_xpu2.exe')
    if 'avx2' in xpu2_manifest:
        for name in ('moonray_xpu2_avx2.exe','xpu2_geom_avx2.dll'):
            if digest(xpu2_runtime/name)!=xpu2_manifest['avx2'].get(name):
                raise ValueError('XPU2 AVX2 runtime checksum mismatch: '+name)
    for name,sha in xpu2_manifest['programs'].items():
        if digest(xpu2_runtime/name)!=sha:raise ValueError('XPU2 runtime checksum mismatch: '+name)
    missing=[name for name in xpu2_manifest['libraries'] if not (xpu2_runtime/name).is_file()]
    if missing:raise ValueError('XPU2 runtime lacks: '+', '.join(missing))
    # Every open-source library the runtime ships is cited in THIRD_PARTY.md, at the version shipped (third_party_runtime).
    import third_party_runtime
    uncited=third_party_runtime.missing(third_party_runtime.packages(runtime,xpu2_runtime),(ROOT/'THIRD_PARTY.md').read_text(encoding='utf-8'))
    if uncited:raise ValueError('THIRD_PARTY.md does not cite: '+', '.join(uncited)+'. Run tools/third_party_runtime.py --write')
    version=ET.parse(ROOT/'kit/MoonRayForModo/index.cfg').getroot().attrib['version']
    destination=ROOT/'dist'/('release-'+version);destination.mkdir(parents=True,exist_ok=True)
    revision=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    manifests = {}
    for directory in [runtime] + ([runtime/'avx2'] if (runtime/'avx2').is_dir() else []):
        if directory != runtime and not (directory/'modo-avx2.json').is_file():
            raise ValueError('Incomplete AVX2 staging. Re-stage both renderer variants before packaging.')
        manifest=json.loads((directory/'build-manifest.json').read_text(encoding='utf-8'))
        for name,entry in manifest.items():
            if digest(directory/name)!=entry['sha256']:raise ValueError('Runtime checksum mismatch: '+str(directory/name))
        manifests[(directory/'build-manifest.json').relative_to(runtime).as_posix()] = manifest
    # The About window's build number, stamped as the package is made.
    from build_number import FILE,number
    count=number()
    build=json.loads(geometry.with_name('build.json').read_text(encoding='utf-8'))
    if not build.get('geometry_only') or digest(geometry)!=build['plugin_sha256']:raise ValueError('Geometry adapter checksum mismatch')
    def package(filename,entries,generated):
        target=destination/filename;temporary=target.with_suffix('.tmp')
        hashes={}
        with zipfile.ZipFile(temporary,'w',zipfile.ZIP_DEFLATED,compresslevel=6,allowZip64=True) as archive:
            for name,path in sorted(entries.items()):
                if name in generated:continue
                archive.write(path,name);hashes[name]={'sha256':digest(path),'bytes':path.stat().st_size}
            for name,data in sorted(generated.items()):
                archive.writestr(name,data);hashes[name]={'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data)}
            # Installed with the files: the kit compares them with it after an update (install_audit). The build: a kit of a
            # later one is a development build, and is left alone.
            archive.writestr('MoonRayForModo/'+filename.replace('.zip','-manifest.json'),json.dumps({'version':version,'build':int(count),'revision':revision,'status':'pre-production','new_tests_run':False,'files':hashes},indent=2))
        temporary.replace(target)
        print(str(target),target.stat().st_size,flush=True)
        return target
    prefix='MoonRayForModo/'
    kit={prefix+p.relative_to(ROOT/'kit/MoonRayForModo').as_posix():p for p in (ROOT/'kit/MoonRayForModo').rglob('*') if p.is_file() and not {'__pycache__','bin'}&set(p.relative_to(ROOT/'kit/MoonRayForModo').parts) and p.suffix!='.pyc' and p.name not in ('runtime.json','development-install.json')}
    # What Modo loads stands in a folder of this version's own (bin/<version>), which the packaged index.cfg names: a package
    # (.lpk) is dropped on an open Modo, which holds the plug-in it loaded, and a file in use cannot be written over
    # (plugin_folder.py).
    own=prefix+'bin/'+version+'/'
    index=(ROOT/'kit/MoonRayForModo/index.cfg').read_text(encoding='utf-8')
    if index.count('<list type="AutoScan">bin</list>')!=1:raise ValueError('index.cfg does not name bin once as the folder of the plug-in')
    index=index.replace('<list type="AutoScan">bin</list>','<list type="AutoScan">bin/'+version+'</list>')
    kit[own+'MoonRayGeometry.lx']=geometry
    # The ocean's FFT (tools/build_ocean.py), shipped with the kit so that every artist has the fast one (ocean.library).
    ocean=ROOT/'build/native-avx/bin/modo_ocean.dll'
    if not ocean.is_file():raise ValueError('Build modo_ocean.dll first: tools/build_ocean.py')
    kit[own+'modo_ocean.dll']=ocean
    # The command-line LXO to RDL converter (tools/build_lxo2rdl.py), which finds the kit's export script from bin.
    lxo2rdl=ROOT/'build/native-avx/bin/lxo2rdl.exe'
    if not lxo2rdl.is_file():raise ValueError('Build lxo2rdl.exe first: tools/build_lxo2rdl.py')
    kit[prefix+'bin/lxo2rdl.exe']=lxo2rdl
    # The graph editor's live pictures of Modo procedural nodes (tools/build_procedural_preview.py, node_previews.library):
    # without it a node's picture is MoonRay's render alone and does not follow a value as it is dragged. The kit's own,
    # committed with it (the only file of bin in Git), so that the package holds what the release commit does.
    preview=ROOT/'kit/MoonRayForModo/bin/modo_procedural_preview.dll'
    if not preview.is_file():raise ValueError('modo_procedural_preview.dll is missing from the kit: tools/build_procedural_preview.py')
    kit[own+'modo_procedural_preview.dll']=preview
    # The Modo SDK's notice, for its C++ wrapper code compiled into MoonRayGeometry.lx (THIRD_PARTY.md): its license asks that
    # it go with every copy.
    kit[prefix+'bin/SDK-NOTICE.txt']=ROOT/'native-modo/SDK-NOTICE.txt'
    for source,name in [('LICENSE','LICENSE.txt'),('THIRD_PARTY.md','THIRD_PARTY.txt'),('docs/INSTALLATION.md','INSTALLATION.md'),('README.md','README.md')]:kit[prefix+name]=ROOT/source
    kit_file=package('MoonRayForModo-'+version+'-kit.zip',kit,{prefix+FILE:(count+'\n').encode('ascii'),prefix+'index.cfg':index.encode('utf-8')})
    rprefix=prefix+'runtime/'
    entries={rprefix+p.relative_to(runtime).as_posix():p for p in runtime.rglob('*') if p.is_file() and p.name!='build-manifest.json'}
    # The AVX2 renderer's files that are the AVX renderer's own, byte for byte (the third-party libraries, the helper
    # programs), are not packed twice: listed in avx2/modo-avx2-shared.json and copied in from the AVX runtime the first
    # time the kit chooses the AVX2 renderer (cpu_isa.complete). Some 200 MB of the download (2026-12-20).
    shared=shared_with_avx(runtime)
    for name in shared:entries.pop(rprefix+'avx2/'+name)
    # XPU2's runtime beside it, where the kit looks for it (native.xpu2_runtime).
    entries.update({prefix+'runtime-xpu2/'+p.relative_to(xpu2_runtime).as_posix():p for p in xpu2_runtime.rglob('*') if p.is_file() and '__pycache__' not in p.parts})
    # Include dependency notices as installed by their original package providers.
    for base,label in [(ROOT/'toolchain/msys64/ucrt64/share/licenses','msys2-ucrt64'),(ROOT/'toolchain/msys64/usr/share/licenses','msys2')]:
        if base.exists():
            for p in base.rglob('*'):
                if p.is_file():entries[rprefix+'licenses/'+label+'/'+p.relative_to(base).as_posix()]=p
    sources=json.loads((ROOT/'patches/native-windows/sources.json').read_text(encoding='utf-8'))
    roots={key:ROOT/value['path'] for key,value in sources['repositories'].items()}
    roots.update(openmoonray=ROOT/'upstream/openmoonray',ispc_runtime=ROOT/'upstream/ispc-runtime')
    for key,base in roots.items():
        for p in base.iterdir():
            if p.is_file() and any(word in p.name.upper() for word in ('LICENSE','COPYING','NOTICE','THIRD-PARTY')):
                entries[rprefix+'licenses/upstream/'+key+'/'+p.name]=p
    # oiio-sources.json: OpenImageIO's source and recipe, built here without FFmpeg (tools/build_oiio.py).
    for name in ('sources.json','xpu-sources.json','oiio-sources.json','installed-packages.txt'):
        entries[rprefix+'provenance/'+name]=ROOT/'patches/native-windows'/name
    entries[rprefix+'THIRD_PARTY.md']=ROOT/'THIRD_PARTY.md'
    # Installed package descriptions retain versions, upstream URLs and license IDs.
    for folder in (ROOT/'toolchain/msys64/var/lib/pacman/local').glob('mingw-w64-ucrt-x86_64-*'):
        if (folder/'desc').is_file():entries[rprefix+'provenance/msys2/'+folder.name+'.txt']=folder/'desc'
    generated={rprefix+path:json.dumps({name:{'sha256':entry['sha256'],'source':Path(entry['source']).name}
              for name,entry in manifest.items()},indent=2).encode() for path,manifest in manifests.items()}
    if shared:generated[rprefix+'avx2/'+SHARED]=json.dumps({'from':'..','files':shared},indent=2,sort_keys=True).encode()
    generated.update({rprefix+'provenance/SOURCES.txt':b'MSYS2 dependency source recipes: https://github.com/msys2/MINGW-packages\nPackage source/version metadata: msys2/ alongside this file.\nMoonRay port source and patches: https://github.com/Pbaroque20/MoonRayForModo\nPinned upstream source locations: sources.json\n'})
    runtime_file=destination/('MoonRayForModo-'+version+'-windows-runtime.zip')
    if args.kit_only:
        if not runtime_file.is_file():raise ValueError('Package the runtime before using --kit-only')
    else:runtime_file=package(runtime_file.name,entries,generated)
    import sys
    sys.path.insert(0,str(ROOT/'kit/MoonRayForModo/python'))
    from moonray_modo.install_audit import SAME_RUNTIME
    older=SAME_RUNTIME.get(version)
    if older:check_same_runtime(runtime_file,version,ROOT/'dist'/('release-'+older)/('MoonRayForModo-'+older+'-windows-runtime.zip'),older)
    instructions=destination/'INSTALLATION.md';instructions.write_bytes((ROOT/'docs/INSTALLATION.md').read_bytes())
    (destination/'SHA256SUMS.txt').write_text(''.join(digest(p)+'  '+p.name+'\n' for p in (kit_file,runtime_file,instructions)),encoding='utf-8')
    print('Package hashes written; no render or host tests run.',flush=True)

if __name__=='__main__':main()
