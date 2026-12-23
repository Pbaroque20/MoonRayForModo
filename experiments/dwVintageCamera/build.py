# SPDX-License-Identifier: Apache-2.0
"""Isolated Windows experiment. Reuse prebuilt MoonRay objects read-only.
No release kit, native checkout, ordinary Ninja target or live Modo file is changed.
"""
from pathlib import Path
import argparse
import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from embed import folder as lab, out, embed
from profiles import models, labels
import film

root=lab.parents[1]
bin_dir=root/'toolchain/msys64/ucrt64/bin'
src=root/'upstream/openmoonray/moonray/moonray'
pbr=src/'lib/rendering/pbr'
os.environ['PATH']=str(bin_dir)+os.pathsep+os.environ['PATH']

# key, RDL type, default, UI label, tooltip
settings=[
    ('lens_model','Int',0,'Lens model','Select a prime. For a 6x6 frame with the US TLR triplets, set film width to 56 mm and render square.'),
    ('vignette_compensation','Float',0.,'Vignette compensation (%)','Correct 0 to 100 percent of bare-lens falloff in stops. Excludes filters and hood.'),
    ('hood_length','Float',0.,'Hood length (mm)','Absorbing hood outside the last mount. Zero disables the hood.'),
    ('hood_rear_diameter','Float',52.,'Hood base diameter (mm)','Clear opening at the lens or outermost filter ring.'),
    ('hood_front_diameter','Float',0.,'Hood mouth diameter (mm)','Zero matches the base for a straight tube. Larger values flare out.'),
    ('lens_haze','Float',0.,'Haze coverage (%)','Microdroplet projected area in percent. Use 0 to 10.'),
    ('lens_dust','Float',0.,'Dust coverage (%)','Mineral dust projected area in percent. Use 0 to 10.'),
    ('iris_rotation','Float',0.,'Iris angle (degrees)','Rotation of the selected lens blades when stopped down.'),
    ('physical_exposure','Bool',False,'Physical exposure','Retain aperture light loss relative to f/2. Otherwise compensate for nominal f-number.'),
    ('lens_dispersion','Bool',False,'RGB dispersion','Trace a stratified wavelength band per sample. Use high sample counts with adaptive sampling off.'),
]
def swap(t,a,b):
    if t.count(a)!=1: raise ValueError('Source drift around '+a[:90])
    return t.replace(a,b)
def save(p,s):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_bytes(s.encode('utf8'))
def save_modified(p,s):
    # Keep upstream copyright and license headers on each altered copy.
    prefix='#' if p.suffix=='.py' else '//'
    save(p,prefix+' Modified by experiments/dwVintageCamera/build.py for the experimental vintage optics kit.\n'+s)
def read(p):return p.read_text(encoding='utf8')

def sources(work):
    d=src/'dso/camera/PerspectiveCamera'
    code=read(d/'PerspectiveCamera.cc').replace('PerspectiveCamera','VintageCamera')
    code=swap(code,'#include "attributes.cc"','#include "attributes.cc"\n#include "vintage_profiles.h"')
    code=swap(code,'float focal = get(attrFocalKey, t);','float focal = float(helios::profile(get(profile_lens_model)).focal);')
    save_modified(work/'VintageDso.cc',code)
    a=read(d/'attributes.cc')
    for old,new in [('30.0f','58.6f'),('24.0f','36.0f'),('"dof", false','"dof", true'),
                    ('"dof_aperture", 8.0f','"dof_aperture", 2.0f'),('"dof_focus_distance", 0.0f','"dof_focus_distance", 2.0f')]:
        a=swap(a,old,new)
    fields=body=''
    for key,spec in film.slots.items():
        fields+=f'    rdl2::AttributeKey<rdl2::SceneObject*> profile_{key};\n'
        body+=f'    profile_{key} = sceneClass.declareAttribute<rdl2::SceneObject*>("{key}", rdl2::FLAGS_NONE, rdl2::INTERFACE_DISPLAYFILTER, {{}});\n'
        body+=f'    sceneClass.setGroup("Vintage optics", profile_{key});\n'
        body+=f'    sceneClass.setMetadata(profile_{key}, "label", "{spec["label"]}");\n'
    for key,kind,default,label,helptext in settings:
        fields+=f'    rdl2::AttributeKey<rdl2::{kind}> profile_{key};\n'
        flags=', rdl2::FLAGS_ENUMERABLE' if key=='lens_model' else ''
        body+=f'    profile_{key} = sceneClass.declareAttribute<rdl2::{kind}>("{key}", {json.dumps(default)}{flags});\n'
        if key=='lens_model':
            for choice,number in labels.items():
                body+=f'    sceneClass.setEnumValue(profile_lens_model, {number}, "{choice}");\n'
        body+=f'    sceneClass.setMetadata(profile_{key}, "label", "{label}");\n'
        body+=f'    sceneClass.setMetadata(profile_{key}, rdl2::SceneClass::sComment, "{helptext}");\n'
        body+=f'    sceneClass.setGroup("Vintage optics", profile_{key});\n'
    a=swap(a,'RDL2_DSO_ATTR_DECLARE\n','RDL2_DSO_ATTR_DECLARE\n'+fields)
    a=swap(a,'    // Grouping the attributes for Torch',body+'    // Grouping the attributes for Torch')
    save_modified(work/'attributes.cc',a)
    base=pbr/'camera'
    h=read(base/'PerspectiveCamera.h').replace('PerspectiveCamera','VintageCamera')
    h=swap(h,'#pragma once','#pragma once\n#include "helios.h"')
    h=swap(h,'private:\n','''private:
    float sampleScale=1.f;
    helios::Lens mLens;
    float mmPerUnit=1000.f;
    void configureLens();
''')
    h=swap(h,'#include "ProjectiveCamera.h"','#include <moonray/rendering/pbr/camera/ProjectiveCamera.h>')
    save_modified(work/'VintageCamera.h',h)
    c=read(base/'PerspectiveCamera.cc').replace('PerspectiveCamera','VintageCamera')
    c=swap(c,'#include "VintageCamera.h"','#include "VintageCamera.h"\n#include "primary.h"')
    c=swap(c,'    ProjectiveCamera::updateImpl(world2render);','    ProjectiveCamera::updateImpl(world2render);\n    configureLens();')
    c=c[:c.index('void\nVintageCamera::createDOFRay')]+c[c.index('void\nVintageCamera::createSimpleRay'):]
    c=swap(c,'return getRdlCamera()->get(sFocalKey);','''const auto cam=getRdlCamera();
    const auto key=cam->getSceneClass().getAttributeKey<rdl2::Int>("lens_model");
    return float(helios::profile(cam->get(key)).focal);''')
    c=swap(c,'} // namespace pbr','#include "vintage_ray.inc"\n} // namespace pbr')
    save_modified(work/'VintageCamera.cc',c)
    scene=read(pbr/'core/Scene.cc')
    scene=swap(scene,'#include <moonray/rendering/pbr/camera/TiltShiftCamera.h>','#include <moonray/rendering/pbr/camera/TiltShiftCamera.h>\n#include "VintageCamera.h"')
    scene=swap(scene,'    if (className == "PerspectiveCamera") {','''    if (className == "VintageCamera") {
        return std::unique_ptr<Camera>(new VintageCamera(rdlCamera));
    }
    if (className == "PerspectiveCamera") {''')
    save_modified(work/'Scene.cc',scene)
    integ=read(pbr/'integrator/PathIntegrator.cc')
    integ=swap(integ,'    camera->createRay(&ray,','''    helios::primary={uint32_t(pixelX)+65536u*uint32_t(pixelY),uint32_t(subpixelIndex),1,1,1};
    camera->createRay(&ray,''')
    integ=swap(integ,'    pv.pathThroughput = scene_rdl2::math::Color(1.f);','''    pv.pathThroughput = scene_rdl2::math::Color(helios::primary.red,helios::primary.green,helios::primary.blue);''')
    save_modified(work/'PathIntegrator.cc','#include "primary.h"\n'+integ)

def native(isa):
    build=root/'build'/('native-renderer-'+isa)
    work=out/isa
    work.mkdir(parents=True,exist_ok=True)
    sources(work)
    # Ninja supplies the actual compile flags, include search order, objects
    # and link libraries. Never execute its post-build copy commands.
    commands=json.loads(subprocess.check_output([bin_dir/'ninja.exe','-t','compdb','-x'],cwd=build))
    db={r['output'].replace('\\','/'):r['command'] for r in commands}
    rel=Path(os.path.relpath(work,build)).as_posix()
    def compile_one(job):
        suffix,name,inc=job
        matches=[s for s in db if s.endswith(suffix)]
        if len(matches)!=1:raise ValueError(str(matches))
        obj=matches[0]
        cmd=db[obj].split(' -MD ')[0]
        if cmd==db[obj]:raise ValueError('Unexpected dependency command')
        target=rel+'/'+name+'.obj'
        cmd+=f' -I"{inc.as_posix()}" -I"{lab.as_posix()}" -I..\\vintage-camera -o {target} -c {rel}/{name}.cc'
        print('Compiling',isa,name,flush=True)
        subprocess.run(cmd,executable=str(bin_dir/'g++.exe'),cwd=build,check=True)
        return (obj,target)
    jobs=[('rendering_pbr_objects.dir/core/Scene.cc.obj','Scene',pbr/'core'),
          ('rendering_pbr_objects.dir/integrator/PathIntegrator.cc.obj','PathIntegrator',pbr/'integrator'),
          ('rendering_pbr_objects.dir/camera/TiltShiftCamera.cc.obj','VintageCamera',pbr/'camera'),
          ('/TiltShiftCamera.dir/TiltShiftCamera.cc.obj','VintageDso',work),
          ('/TiltShiftCamera_proxy.dir/attributes.cc.obj','attributes',work)]
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        changes=list(pool.map(compile_one,jobs))
    film.compile_filter(build,work,db,bin_dir)
    for key,name,indices in [('librendering_rndr.dll','librendering_rndr.dll',[0,1,2]),
                             ('TiltShiftCamera.dll','VintageCamera.dll',[3]),
                             ('TiltShiftCamera.so.proxy','VintageCamera.so.proxy',[4])]:
        cmd=db['bin/'+key].split(' && ')[1]
        args=cmd.split(' -Wl,--major-image-version',1)[1]
        args='-Wl,--major-image-version'+args
        for j in indices:
            old,new=changes[j]
            args=swap(args,old,(old+' ' if j==2 else '')+new)
        if '&&' in args or '--out-implib' in args:raise ValueError('Unexpected link arguments')
        rsp=work/(name+'.rsp')
        save(rsp,args.replace('\\','/'))
        print('Linking',isa,name,flush=True)
        subprocess.run([bin_dir/'g++.exe','-O3','-DNDEBUG','-shared','-o',work/name,'@'+str(rsp)],cwd=build,check=True)

kit=out/'kit/MoonRayForModo'
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def stage_runtime(isa,baseline):
    suffix='avx2' if isa=='avx2' else ''
    src_rt=baseline/suffix
    rt=kit/'runtime'/suffix
    if not (src_rt/'shaders/OptixGPUPrograms.ptx').exists():raise RuntimeError('Stage the Windows XPU baseline first')
    if src_rt.resolve()==rt.resolve():raise ValueError('Baseline cannot be the experiment')
    work=out/isa
    manifest=json.loads(read(src_rt/'build-manifest.json'))
    print('Staging isolated runtime',isa,flush=True)
    rt.mkdir(parents=True,exist_ok=True)
    for n in ['librendering_rndr.dll','moonray.exe','libscene_rdl2.dll']:
        if manifest[n]['sha256']!=sha(root/'build'/('native-renderer-'+isa)/'bin'/n):
            raise ValueError('Re-stage the matching unmodified baseline for '+isa+': '+n)
    def ignore(path,names):
        return {'avx2','librendering_rndr.dll','build-manifest.json','modo-avx2.json'} if Path(path)==src_rt else set()
    def copy_if_changed(f,t):
        a,b=Path(f),Path(t)
        if not b.exists() or (a.stat().st_size,a.stat().st_mtime_ns)!=(b.stat().st_size,b.stat().st_mtime_ns):
            shutil.copy2(a,b)
        return str(t)
    shutil.copytree(src_rt,rt,dirs_exist_ok=True,ignore=ignore,copy_function=copy_if_changed)
    for name in ['librendering_rndr.dll','VintageCamera.dll','VintageCamera.so.proxy',*film.files]:
        shutil.copy2(work/name,rt/name)
        manifest[name.lower()]={'source':str(work/name),'sha256':sha(rt/name)}
    # The custom renderer has not passed production cryptomatte validation.
    marker=rt/'modo-crypto-categories.json'
    if marker.exists():
        info=json.loads(read(marker))
        info['render_validated']=False
        info['sha256']['librendering_rndr.dll']=manifest['librendering_rndr.dll']['sha256']
        save(marker,json.dumps(info,indent=2))
        manifest[marker.name]['sha256']=sha(marker)
    save(rt/'build-manifest.json',json.dumps(manifest,indent=2))
    if suffix:shutil.copy2(src_rt/'modo-avx2.json',rt/'modo-avx2.json')

def stage_kit():
    shutil.copytree(root/'kit/MoonRayForModo',kit,dirs_exist_ok=True,
        ignore=shutil.ignore_patterns('__pycache__','*.pyc','runtime','runtime-xpu2','runtime.json'))
    py=kit/'python/moonray_modo'
    cat=py/'entity_catalog.json'
    db=json.loads(read(cat))
    cam=json.loads(json.dumps(db['PerspectiveCamera']))
    cam['source']='experiments/dwVintageCamera/build.py'
    attrs=cam['attributes']
    for k in list(attrs):
        if k.startswith(('stereo_', 'bokeh')) or k in ('modo_lens','focal'):del attrs[k]
    attrs['film_width_aperture']['default']=36.
    attrs['dof'].update(default=True,label='Trace vintage optics',comment='Off uses a pinhole with the selected lens framing.')
    attrs['dof_aperture'].update(default=2.,min=1.4,max=16.,label='Aperture (f-number)',comment='Enter 1.4 to 16, with values below the lens minimum giving its widest opening.')
    attrs['dof_focus_distance'].update(default=2.,label='Focus from film (m)',comment='Minimum 0.5 m from film, about 0.575 m for the 135 mm telephoto and 0.9144 m for the US TLR triplets.')
    for name,kind,default,label,comment in settings:
        attrs[name]=dict(name=name,type=kind,default=default,label=label,comment=comment,group='Vintage optics')
    attrs['lens_model']['enum']=labels
    attrs.update(film.slots)
    for key,low,high in [('vignette_compensation',0.,100.),('hood_length',0.,300.),
                         ('hood_rear_diameter',.1,500.),('hood_front_diameter',0.,500.)]:
        attrs[key].update(min=low,max=high)
    db['VintageCamera']=cam
    db['VintageFilter']=dict(category='displayfilter',category_label='Display Filters',placed=False,
                             source='experiments/dwVintageCamera/film.py',attributes=film.attributes)
    save(cat,json.dumps(db,indent=2,sort_keys=True))
    p=py/'entities.py'
    t=read(p)
    t=swap(t,'FILTER_INPUTS = {',"FILTER_INPUTS = {\n    'VintageFilter': {'input': 'Beauty'},")
    t=swap(t,"INTERFACES = {","INTERFACES = {'DISPLAYFILTER': 'displayfilter', ")
    t=swap(t,"    category = {'LIGHT': 'light',", """    if interface == 'DISPLAYFILTER':
        entities = [e for e in entities if e['class'] == 'VintageFilter']
    category = {'LIGHT': 'light',""")
    t=swap(t,"' '.join(word.capitalize() for word in label.replace('_', ' ').split())",
           "label if name=='VintageCamera' and key=='lens_model' else ' '.join(word.capitalize() for word in label.replace('_', ' ').split())")
    for key in ('PERSPECTIVE_CAMERAS','VIEWED_CAMERAS'):
        line=next(s for s in t.splitlines() if s.startswith(key+' = '))
        t=swap(t,line,line[:-1]+", 'VintageCamera')")
    # Modo's camera-lens evaluation modifier reads exactly lens_inputs().
    # There is deliberately no editable focal length on this prime lens.
    t=swap(t,'def lens_inputs(name):',f'''VINTAGE_PRIMES = {tuple(m[:3] for m in models)!r}

def vintage_prime(index):
    index = int(index)
    if not 0 <= index < len(VINTAGE_PRIMES):
        raise ValueError('Unknown VintageCamera lens_model')
    return VINTAGE_PRIMES[index]

def lens_inputs(name):''')
    t=swap(t,"    return {'PerspectiveCamera': ('focal', 'film_width_aperture',",
           """    if name=='VintageCamera':
        return ('lens_model','film_width_aperture','horizontal_film_offset','vertical_film_offset')
    return {'PerspectiveCamera': ('focal', 'film_width_aperture',""")
    t=swap(t,"lens.update(focalLen=max(1e-3, number('focal')) / 1000.0,",
           "lens.update(focalLen=(vintage_prime(number('lens_model'))[1] if name=='VintageCamera' else max(1e-3, number('focal'))) / 1000.0,")
    t=swap(t,"    if key in entity['parameters']:\n        return entity['parameters'][key]",
           """    if key=='focal' and entity['class']=='VintageCamera':
        return vintage_prime(value(entity,'lens_model'))[1]
    if key in entity['parameters']:
        return entity['parameters'][key]""")
    # MoonLightIPR has no glass tracer. Its camera representation is for framing only.
    t=swap(t,"    name = entity['class']\n    view = dict(camera, matrix=matrix, dof=False,", """    name = entity['class']
    if name=='VintageCamera':
        prime,_,wide=vintage_prime(value(entity,'lens_model'))
        note(prime+' optics require native MoonRay. This view uses perspective framing.')
        entity=dict(entity,parameters=dict(entity['parameters'],bokeh=False,bokeh_angle=0.,stereo_view=0,
                                          dof_aperture=max(wide,value(entity,'dof_aperture'))))
    view = dict(camera, matrix=matrix, dof=False,""")
    save_modified(p,t)
    # The model popup is an integer input among the float lens channels.
    p=kit/'lxserv/moonray_entities.py'
    selector="                if (name,key)==('PortalLight','light'):category=('EnvLight','DistantLight')"
    t=swap(read(p),selector,selector+f"\n                if name=='VintageCamera' and key in {tuple(film.slots)!r}:category=('VintageFilter',)")
    save_modified(p,swap(t,'            number=lambda label:attributes.GetFlt(self.mod_cust_index(slots[label]))',
        '''            def number(label):
                index=self.mod_cust_index(slots[label])
                return attributes.GetInt(index) if label=='lens_model' else attributes.GetFlt(index)'''))
    # Keep global runtime preferences intact when testing the isolated kit.
    p=py/'native.py'
    t=read(p)
    i=t.index('def configured_runtime(settings):')
    j=t.index('\n_CRYPTO_LIBS',i)
    save_modified(p,t[:i]+"""def configured_runtime(settings):
    return find_runtime(kit_root() / 'runtime')

"""+t[j:])
    tools=out/'tools'
    tools.mkdir(exist_ok=True)
    shutil.copy2(root/'tools/generate_entity_forms.py',tools)
    subprocess.run([sys.executable,'-B',tools/'generate_entity_forms.py'],check=True)
    for item in ('dwVintageCamera','dwVintageFilter'):
        if item not in read(kit/'entities.cfg'):raise RuntimeError('No '+item+' form')
    save(kit/'EXPERIMENT.txt','dwVintageCamera experimental lens kit. See experiments/dwVintageCamera/NOTES.md.\n')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--isa',choices=['avx','avx2','both'],default='both')
    parser.add_argument('--stage-only',action='store_true')
    parser.add_argument('--kit-only',action='store_true')
    local_baseline=out/'baseline'
    parser.add_argument('--baseline',type=Path,
                        default=local_baseline if (local_baseline/'build-manifest.json').is_file()
                        else root/'runtime/xpu-scheduler',
                        help='Staged native XPU runtime matching the Ninja build')
    parser.add_argument('--recompute-mie',action='store_true')
    args=parser.parse_args()
    out.mkdir(exist_ok=True,parents=True)
    if args.recompute_mie:
        if args.stage_only or args.kit_only:parser.error('Rebuild after changing Mie tables')
        subprocess.run([bin_dir/'g++.exe','-std=c++17','-O3','-fopenmp',lab/'lens_mie.cpp','-o',out/'mie.exe'],check=True)
        subprocess.run([out/'mie.exe',lab/'helios_mie.bin'],check=True)
        subprocess.run([out/'mie.exe',lab/'diffuser_mie.bin','--diffuser'],check=True)
    embed()
    if not args.kit_only:
        for isa in (('avx','avx2') if args.isa=='both' else (args.isa,)):
            if not args.stage_only:native(isa)
            stage_runtime(isa,args.baseline.resolve())
    stage_kit()
    print('Experimental kit:',kit)
