# SPDX-License-Identifier: Apache-2.0
"""Shared RDL and Modo definitions for the experimental VintageFilter."""
import json
import subprocess
from pathlib import Path
from stocks import stock_header

files=('VintageFilter.so','VintageFilter.so.proxy')
slots={}
for i in range(1,5):
    key='front_filter' if i==1 else f'front_filter_{i}'
    slots[key]=dict(name=key,type='SceneObject*',interface='DISPLAYFILTER',
                    label='Front filter' if i==1 else f'Front filter {i}',group='Vintage optics',
                    comment='Link dwVintageFilter items in order from lens to scene. Empty slots are skipped.')
attributes={
    'input':dict(type='SceneObject*',interface='RENDEROUTPUT',label='Film input',
                 comment='Linear RGB. Use Beauty unless chaining display filters.'),
    'transmission':dict(type='Rgb',default=[1.,1.,1.],group='Front filter',label='Glass transmission',
                        comment='RGB transmission from 0 to 1. Link from a dwVintageCamera to enable.'),
    'diffusion':dict(type='Float',default=0.,min=0.,max=10.,group='Front filter',label='Diffusion (%)',
                     comment='Particle area coverage, 0 to 10 percent. Requires a dwVintageCamera link.'),
    'diffusion_profile':dict(type='Int',default=0,enum={'Standard':0,'Broad':1,'Tight':2},
                 group='Front filter',label='Diffusion profile',comment='Particle distribution for Mie scattering.'),
    'glass_thickness':dict(type='Float',default=0.,min=0.,max=12.,group='Front filter',label='Glass thickness (mm)',
                 comment='Zero preserves the thin sheet. Positive thickness enables refraction and Fresnel losses.'),
    'glass_spacing':dict(type='Float',default=5.,min=.1,max=100.,group='Front filter',label='Lens gap (mm)',
                 comment='Air gap from the front lens or preceding mount lip to this glass.'),
    'ring_diameter':dict(type='Float',default=0.,min=0.,max=500.,group='Front filter',label='Ring opening (mm)',
                 comment='Clear inner diameter. Zero disables clipping by the ring.'),
    'mount_depth':dict(type='Float',default=0.,min=0.,max=100.,group='Front filter',label='Mount depth (mm)',
                 comment='Lip extending beyond the glass toward the scene. Also spaces the next filter or hood.'),
    'reflection_scale':dict(type='Float',default=1.,min=0.,max=1.,group='Front filter',label='Surface reflection',
                 comment='Multiplier on Fresnel reflection, from ideal antireflection to uncoated glass.'),
    'ghosts':dict(type='Bool',default=True,group='Front filter',label='Trace ghosts',
                 comment='Include internal round trips and the reflection from the front lens element.'),
    'stock':dict(type='Int',default=1,enum={'Bypass':0,'Warm negative':1,'Silver monochrome':2,
                 'Portra 400':3,'Ektar 100':4,'Gold 200':5},
                 group='Film',label='Film stock',comment='Bypass leaves the optical filter active.'),
    'exposure':dict(type='Float',default=0.,min=-8.,max=8.,group='Film',label='Exposure (stops)',
                    comment='Applied before halation and the stock curve.'),
    'grain':dict(type='Float',default=.025,min=0.,max=.2,group='Film',label='Grain',
                 comment='Seeded grain, strongest in the midtones.'),
    'film_width_mm':dict(type='Float',default=0.,min=0.,max=250.,group='Film',label='Film width (mm)',
                 comment='Zero reads the active camera gate. Fallback is 36 mm. Positive values override the width.'),
    'grain_size_um':dict(type='Float',default=35.,min=1.,max=500.,group='Film',label='Grain spacing (microns)',
                 comment='Pitch of the grain pattern on film. Subpixel grain is averaged.'),
    'grain_motion':dict(type='Int',default=0,enum={'Locked':0,'Per frame':1,'Evolving':2},
                 group='Film',label='Grain motion',comment='Locked, independent exposures, or continuous changes.'),
    'grain_period':dict(type='Int',default=1,min=1,group='Film',label='Frames per pattern',
                 comment='Hold or blend between consecutive patterns over this many frames.'),
    'halation_um':dict(type='Float',default=150.,min=1.,max=1000.,group='Film',label='Halation sigma (microns)',
                 comment='Standard deviation of the returned light on the film plane.'),
    'seed':dict(type='Int',default=17,group='Film',label='Grain seed',
                comment='Use the same seed for repeatable grain.'),
    'halation':dict(type='Float',default=.12,min=0.,max=1.,group='Film',label='Halation',
                    comment='Spread bright exposures into nearby pixels before development.'),
    'mix':dict(type='Float',default=1.,min=0.,max=1.,group='Film',label='Film mix',
               comment='Zero passes through the input unchanged.')
}
for key,spec in attributes.items():
    spec['name']=key

def source():
    lines=['#include <scene_rdl2/scene/rdl2/rdl2.h>','using namespace scene_rdl2::rdl2;',
           'RDL2_DSO_ATTR_DECLARE_NS(VintageFilter_attr)']
    body=['RDL2_DSO_ATTR_DEFINE(DisplayFilter)']
    for key,spec in attributes.items():
        kind=spec['type']
        name='VintageFilter_attr::attr_'+key
        lines.append(f'AttributeKey<{kind}> attr_{key};')
        if key=='input':
            args='FLAGS_NONE, INTERFACE_RENDEROUTPUT | INTERFACE_DISPLAYFILTER, {}'
        elif kind=='Rgb':
            args='Rgb(1.f,1.f,1.f)'
        else:
            args=json.dumps(spec['default'])+(', FLAGS_ENUMERABLE' if 'enum' in spec else '')
        body.append(f'{name}=sceneClass.declareAttribute<{kind}>("{key}", {args});')
        for label,i in spec.get('enum',{}).items():
            body.append(f'sceneClass.setEnumValue({name},{i},"{label}");')
        for prop in ('label','comment','min','max'):
            if prop in spec:
                body.append(f'sceneClass.setMetadata({name},"{prop}","{spec[prop]}");')
        if 'group' in spec:
            body.append(f'sceneClass.setGroup("{spec["group"]}",{name});')
    return '\n'.join(lines+body+['RDL2_DSO_ATTR_END','using namespace VintageFilter_attr;',''])

def compile_filter(build,work,db,bin_dir):
    # Borrow only the ABI, compiler flags and link libraries of a stock filter.
    lab=Path(__file__).resolve().parent
    stock_header(work)
    (work/'VintageAttributes.cc').write_text(source(),encoding='utf8')
    def find(suffix):
        obj,=[s for s in db if s.endswith(suffix)]
        return obj,db[obj]
    def cpp(suffix,name,src):
        obj,cmd=find(suffix)
        flags,sep,_=cmd.partition(' -MD ')
        if not sep:raise RuntimeError('Unexpected filter compile command')
        target=(work/name).as_posix()
        subprocess.run(flags+f' -I"{work.as_posix()}" -o "{target}" -c "{src.as_posix()}"',
                       executable=str(bin_dir/'g++.exe'),cwd=build,check=True)
        return obj,target

    isp,cmd=find('/ConvolutionDisplayFilter.ispc.obj')
    flags,sep,_=cmd.partition(' -M -MT ')
    if not sep:raise RuntimeError('Unexpected filter ISPC command')
    target=(work/'VintageFilter.ispc.obj').as_posix()
    subprocess.run(flags+f' -o "{target}" --emit-obj "{lab.as_posix()}/VintageFilter.ispc"'
                   f' -h "{work.as_posix()}/VintageFilter_ispc_stubs.h"',cwd=build,check=True)
    impl=cpp('/ConvolutionDisplayFilter.cc.obj','VintageFilter.cc.obj',lab/'VintageFilter.cc')
    proxy=cpp('/ConvolutionDisplayFilter_proxy.dir/attributes.cc.obj','VintageAttributes.obj',work/'VintageAttributes.cc')
    # This DSO passes parameters in a struct. It needs no ISPC attribute accessors.
    unused,_=find('/ConvolutionDisplayFilter.dir/attributesISPC.cc.obj')
    for name,changes in zip(files,([(isp,target),impl,(unused,None)],[proxy])):
        cmd=db['bin/'+name.replace('VintageFilter','ConvolutionDisplayFilter')].split(' && ')[1]
        args=cmd[cmd.index('-Wl,--major-image-version'):].replace('\\','/')
        for old,new in changes:
            if args.count(old)!=1:raise RuntimeError('Unexpected filter link inputs: '+old)
            args=args.replace(old,f'"{new}"' if new else '')
        rsp=work/(name+'.rsp')
        rsp.write_text(args,encoding='utf8')
        subprocess.run([bin_dir/'g++.exe','-O3','-DNDEBUG','-shared','-o',work/name,'@'+str(rsp)],
                       cwd=build,check=True)
