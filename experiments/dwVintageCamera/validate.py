# SPDX-License-Identifier: Apache-2.0
"""Test the experimental or integrated camera, optics and native renders without Modo."""
import argparse
import array
import json
import math
import os
from pathlib import Path
import subprocess
import sys

from build import lab, root, out, kit, bin_dir, embed, sha
# An explicit runtime exercises the integrated kit without replacing the
# original experiment or changing the user's render preferences.
integrated=os.environ.get('VINTAGE_TEST_RUNTIME')
if integrated:
    kit=root/'kit/MoonRayForModo'
    runtime=Path(integrated).resolve()
    sys.path.insert(0,str(root))
    from vintage.profiles import models, labels
else:
    runtime=kit/'runtime'
    from profiles import models, labels

sys.path.insert(0,str(kit/'python'))

def check(ok, message):
    if not ok:
        raise RuntimeError(message)

def bridge():
    from moonray_modo import native, rdla, entities
    # The fixture imports the source kit. Import our isolated modules FIRST.
    sys.path.insert(0,str(root/'tests'))
    from test_tilt_shift import scene
    check(Path(rdla.__file__).resolve().is_relative_to(kit),'Loaded the wrong kit')
    if not integrated:
        check(native.configured_runtime({}) in (runtime,runtime/'avx2'),'Wrong experimental runtime')
    attrs=entities.catalog()['VintageCamera']['attributes']
    slots={k:attrs[k]['default'] for k in entities.lens_inputs('VintageCamera')}
    lens=entities.modo_lens('VintageCamera',slots.__getitem__)
    check(abs(lens['focalLen']-.0586)<1e-8 and abs(lens['apertureX']-.036)<1e-8,'Modo viewport lens')
    check(attrs['lens_model']['enum']==labels and attrs['lens_model']['default']==0,'Lens selectors disagree')
    choices=entities.choice_labels('VintageCamera','lens_model')
    check({label:i for i,_,label in choices}==labels,'Wrong popup choices')
    expected=('Helios-44-2','Cooke Triplet V','Tessar','Sonnar','Dagor','Petzval Portrait',
              'Topogon','Heliar','Lowenthal Telephoto','Retrofocus',
              'JP Retrofocus','JP Fast Gauss','JP Double Gauss','JP Compact Telephoto',
              'DE Aspheric Wide','DE Compact Triplet','DE Extended Gauss','DE Compound Triplet')
    expected+=('US TLR Triplet','US TLR Triplet (scaled)')
    check(tuple(m[0] for m in models[:len(expected)])==expected,'Lens IDs changed for existing scenes')
    for i,(name,focal,wide,*_) in enumerate(models):
        slots['lens_model']=i
        lens=entities.modo_lens('VintageCamera',slots.__getitem__)
        check(abs(lens['focalLen']-focal*.001)<1.e-8,'Incorrect viewport focal length for '+name)
        s=scene(kind='VintageCamera')
        item=s['entities'][0]
        item['parameters']={'modo_render_camera':True,'lens_model':i}
        view=entities.camera_view(s['camera'],item,s['camera']['matrix'],lambda message:None)
        check(view['focal_mm']==focal and view['f_stop']==max(2.,wide),'Incorrect default preview for '+name)
        item['parameters']['dof_aperture']=1.4
        view=entities.camera_view(s['camera'],item,s['camera']['matrix'],lambda message:None)
        check(view['f_stop']==wide,'Wrong maximum aperture for '+name)
        text=rdla.scene_text(s,96,64,3,0.,'out.exr')
        if i:check(f'["lens_model"] = {i}' in text,'Missing RDLA selection for '+name)
        check('["dof_aperture"] = 1.4' in text,'Missing fast aperture for '+name)
    for enabled in (False,True):
        s=scene(kind='VintageCamera')
        p={'modo_render_camera':True,'lens_dust':1.,'lens_haze':.8,'dof_focus_distance':1.2,
           'dof_aperture':4.,'iris_rotation':16.,'physical_exposure':True,'lens_dispersion':True,
           'vignette_compensation':50.,'hood_length':20.,'hood_rear_diameter':46.,'hood_front_diameter':60.}
        if not enabled:p['dof']=False
        s['entities'][0]['parameters']=p
        notes=[]
        view=entities.camera_view(s['camera'],s['entities'][0],s['camera']['matrix'],notes.append)
        check(notes and view['focal_mm']==58.6 and view['film_mm']==36.,'Framing fallback')
        s['materials']['']['emission']=[1.,.8,.4]
        text=rdla.scene_text(s,96,64,3,0.,'out.exr')
        check('local camera = VintageCamera("/modo/camera")' in text,'Missing camera')
        check(('["enable_dof"] = true' in text)==enabled,'DOF toggle')
        for k in p:
            if k not in ('modo_render_camera','dof'):
                check('["'+k+'"]' in text,'Missing '+k)
    forms=(kit/'entities.cfg').read_text(encoding='utf8')
    check('dwVintageCamera' in forms and 'dwVintageFilter' in forms,'Missing camera or filter form')
    for key in ('hood_length','hood_front_diameter','hood_rear_diameter','vignette_compensation',
                'ring_diameter','mount_depth'):
        check('$mr_'+key+' ?' in forms,'Missing control '+key)
    check(entities.starting('VintageFilter')['input']=='Beauty','Film input default')
    links=('front_filter','front_filter_2','front_filter_3','front_filter_4')
    for key in links:
        check(entities.reference_category(attrs[key])=='displayfilter','Missing glass picker '+key)
        check(f'<atom type="Label">{attrs[key]["label"]}</atom>' in forms,'Missing filter control '+key)
    for attr,n in [('stock',6),('diffusion_profile',3),('grain_motion',3)]:
        check([i for i,_,_ in entities.choice_labels('VintageFilter',attr)]==list(range(n)),'Choices '+attr)
    s=scene(kind='VintageCamera')
    s['entities'][0]['parameters']={'modo_render_camera':True,'front_filter':'Glass','front_filter_2':'Adapter',
                                    'front_filter_3':'Glass','front_filter_4':'Adapter'}
    s['entities'].append({'class':'VintageFilter','identity':'plate','name':'Glass',
                          'parameters':{'input':'Beauty','diffusion':2.,'stock':3,'transmission':[1.,.9,.8],
                                        'grain_motion':2,'grain_period':4,'diffusion_profile':1,
                                        'glass_thickness':2.,'halation_um':200.,'grain_size_um':45.}})
    s['entities'].append({'class':'VintageFilter','identity':'adapter','name':'Adapter',
                          'parameters':{'input':'Beauty','stock':0,'ring_diameter':32.,'mount_depth':20.}})
    linked=rdla.scene_text(s,96,64,3,0.,'out.exr')
    for key,ref in zip(links,('plate','adapter','plate','adapter')):
        check(f'["{key}"] = VintageFilter("/modo/entity/{ref}")' in linked,'Incorrect stack link '+key)
    for key in ('ring_diameter','mount_depth'):
        check('["'+key+'"]' in linked,'Missing mount control '+key)
    for key in ('grain_motion','grain_period','diffusion_profile','glass_thickness','halation_um','grain_size_um'):
        check('["'+key+'"]' in linked,'Missing filter control '+key)
    check('["front_filter"] = VintageFilter("/modo/entity/plate")' in linked and
          '["display_filter"] = VintageFilter("/modo/entity/plate")' in linked and
          '["input"] = RenderOutput("/modo/displayfilter/input/Beauty")' in linked,
          'Incomplete vintage filter export')
    s['entities'][1]['class']='ClampDisplayFilter'
    s['entities'][1]['parameters']={'input':'Beauty'}
    try:
        entities.camera_lines(s,s['entities'][0])
    except ValueError as exc:
        check('front_filter' in str(exc),'Wrong filter link error')
    else:
        raise RuntimeError('Camera accepted an incompatible display filter')
    for rt in (runtime,runtime/'avx2'):
        if not rt.is_dir():continue
        manifest=json.loads((rt/'build-manifest.json').read_text())
        for n in ('librendering_rndr.dll','VintageCamera.dll','VintageCamera.so.proxy','VintageFilter.so','VintageFilter.so.proxy'):
            check(sha(rt/n)==manifest[n.lower()]['sha256'],'Manifest mismatch: '+str(rt/n))
            if n in ('VintageCamera.dll','VintageCamera.so.proxy'):
                # A kit-only restage can leave an older menu in the native RDL class.
                binary=(rt/n).read_bytes()
                for label in labels:
                    check(label.encode('utf8')+b'\0' in binary,'Missing lens label '+label+' in '+str(rt/n))
    print('Kit, export, bypass and binary hashes passed')
    return text

def chart(width,samples,settings,*,flat=False,focus=None):
    # Distances from the film plane in metres. The centre is a focus target.
    h=2*width//3
    if focus is None:focus=1000000 if flat else 0.85
    lines=[f'''SceneVariables {{
    ["image_width"]={width}, ["image_height"]={h},
    ["scene_scale"]=1.0, ["enable_dof"]=true,
    ["pixel_samples"]={samples}, ["sampling_mode"]=0,
}}
VintageCamera("helios") {{
    ["near"]=0.001, ["dof_focus_distance"]={focus},
    {settings}
}}
local white=UsdPreviewSurface("white") {{
    ["diffuseColor"]=Rgb(0,0,0), ["emissiveColor"]=Rgb(1,1,1),
}}
local source=UsdPreviewSurface("source") {{
    ["diffuseColor"]=Rgb(0,0,0), ["emissiveColor"]=Rgb(10,10,10),
}}
local lights=LightSet("lights") {{}}
local shapes={{}}
local assignments={{}}''']
    def ball(x,y,z,r,material):
        lines.append(f'''do
    local s=SphereGeometry("s{len(lines)}") {{
        ["radius"]={r}, ["node_xform"]=Mat4(1,0,0,0,0,1,0,0,0,0,1,0,{x:.7f},{y:.7f},{-z},1),
    }}
    table.insert(shapes,s)
    table.insert(assignments,{{s,"",{material},lights,undef(),undef(),undef(),undef()}})
end''')
    if flat:
        # Fill the frame within SphereGeometry's default +/-1 z limits.
        ball(0,0,1,.8,'white')
    else:
        for y in range(-3,4):
            for x in range(-5,6):
                if abs(x)>1 or abs(y)>1:
                    ball(x*.257,y*.257,5,.020,'source')
        ball(0,0,.874,.024,'white')
        # A row of small markers centred on the nominal plane.
        for x in range(-3,4):
            ball(x*.014,-.037,.85,.002+.00035*(x+3),'white')
    lines+=['GeometrySet("set")(shapes)','Layer("layer")(assignments)']
    return '\n'.join(lines)+'\n'

def render(rt,directory,mode,name,width,samples,settings,rdl=None,*,flat=False,height=None):
    from moonray_modo import native
    infile=directory/(name+'.rdla')
    exr=directory/(name+'.exr')
    log=directory/(name+'.log')
    infile.write_text(rdl or chart(width,samples,settings,flat=flat),encoding='utf8')
    exr.unlink(missing_ok=True)
    cmd=[rt/'moonray.exe',*native.arguments(infile,exr,threads=8,mode=mode)]
    # Concurrent renderer processes can collide on the temporary output
    # permission check. Each test mode already has its own output directory.
    env=native.environment(rt)
    tmp=str(directory.resolve())
    env.update(TEMP=tmp,TMP=tmp,TMPDIR=tmp)
    with log.open('w') as f:
        p=subprocess.run(cmd,env=env,cwd=directory,stdout=f,stderr=subprocess.STDOUT,
                         creationflags=subprocess.CREATE_NO_WINDOW,timeout=420)
    check(p.returncode==0 and exr.is_file(),'Render failed, inspect '+str(log))
    info=log.read_text(errors='replace')
    if mode=='xpu':
        check('Executing an xpu render' in info and 'GPU bundled intersection ray utilization' in info,'Expected XPU, inspect '+str(log))
    return pixels(exr,width,flat,height=height)

def pixels(exr,width,flat=False,*,height=None):
    if height is None:height=width*2//3
    name=exr.stem
    cmd=[bin_dir/'oiiotool.exe','--dumpdata:empty=1',exr]
    dump=subprocess.check_output(cmd,timeout=90)
    data=array.array('f')
    for line in dump.splitlines():
        if line.lstrip().startswith(b'Pixel ('):
            channels=line.split(b'):',1)[1].split()
            if flat:
                check(len(channels)==4 and abs(float(channels[3])-1)<1.e-5,
                      'Expected opaque flat field: '+str(exr))
            data.extend(map(float,channels[:3]))
    check(len(data)==3*width*height and all(map(math.isfinite,data)) and max(data)>0,
          'Empty, invalid or incorrectly sized output: '+str(exr))
    print(name,'mean %.6g peak %.6g'%(sum(data)/len(data),max(data)),flush=True)
    return data

def filtered(rt,directory,mode,name,width,samples,scene,settings,*,front):
    # Preserve the linear camera output and develop the same samples in a
    # second file. Only the linked camera reads the glass parameters.
    film=directory/(name+'-film.exr')
    film.unlink(missing_ok=True)
    scene=scene.replace('SceneVariables {','SceneVariables { ["two_stage_output"]=false,',1)
    if front:
        scene=scene.replace('["near"]=0.001,','["near"]=0.001, ["front_filter"]=VintageFilter("plate"),',1)
        check('["front_filter"]' in scene,'No camera for plate test')
    scene+=f'''
local raw=RenderOutput("raw") {{
    ["result"]=0, ["file_name"]={json.dumps(str(directory/(name+'.exr')))}, ["channel_format"]=0,
}}
local plate=VintageFilter("plate") {{ ["input"]=raw, {settings} }}
RenderOutput("developed") {{
    ["result"]=15, ["display_filter"]=plate, ["file_name"]={json.dumps(str(film))}, ["channel_format"]=0,
}}
'''
    beauty=render(rt,directory,mode,name,width,samples,'',scene)
    check(film.is_file(),'Missing film output, inspect '+name+'.log')
    return beauty,pixels(film,width)

def filter_tests(rt,directory,mode):
    scene=chart(96,4,'')
    def test(label,settings='',front=False):
        return filtered(rt,directory,mode,'filter-'+label,96,4,scene,settings,front=front)
    def delta(a,b):return sum(abs(x-y) for x,y in zip(a,b))/len(a)
    raw,bypass=test('off','["stock"]=0, ["diffusion"]=5,')
    check(delta(raw,bypass)<1e-6,'Film bypass changed the input')
    linked,mono=test('silver','["stock"]=2,',True)
    check(delta(raw,linked)<1e-6,'Clear glass changed the camera')
    check(max(abs(x-y)+abs(x-z) for x,y,z in zip(mono[::3],mono[1::3],mono[2::3]))<1e-6,
          'Monochrome output is not neutral')
    warm,negative=test('warm','["grain"]=0, ["halation"]=0,')
    check(delta(raw,warm)<1e-6 and delta(raw,negative)>.001,'Film altered beauty or failed to develop')
    _,glow=test('glow','["grain"]=0, ["halation"]=1,')
    check(delta(negative,glow)>1e-5,'No halation')
    _,grain=test('grain','["grain"]=.12, ["halation"]=0,')
    check(delta(negative,grain)>1e-5,'No grain')
    glass,passthrough=test('glass','["mix"]=0, ["transmission"]=Rgb(1,.75,.25),',True)
    check(delta(glass,passthrough)<1e-6,'Zero mix changed optical input')
    for c,t in enumerate((1.,.75,.25)):
        check(abs(sum(glass[c::3])/sum(raw[c::3])-t)<.001,'Wrong glass transmission')
    diff,developed=test('both','["diffusion"]=5,',True)
    check(delta(raw,diff)>.001 and delta(diff,developed)>.001,'Missing diffusion or film')
    print('VintageFilter optical and film checks passed',flush=True)

def stock_response(rt,directory,mode):
    # Check all channels of a non-neutral scene against the build-time
    # tables. This also catches a changed C++/ISPC parameter layout.
    from stocks import STOCKS, positive_curve, exposure_row
    scene=chart(96,2,'').replace('Rgb(10,10,10)','Rgb(10,4,2)')
    outputs=[]
    for i,(_,_,density,sensitivity) in enumerate(STOCKS,3):
        settings=f'["stock"]={i}, ["grain"]=0, ["halation"]=0,'
        raw,film=filtered(rt,directory,mode,f'phys-color{i}',96,2,scene,settings,front=False)
        error=0.
        for c in range(3):
            curve=positive_curve(density[c])
            row=exposure_row(sensitivity[c])
            check(abs(curve[20]-.18)<1.e-8 and abs(sum(row)-1)<1.e-8,'Reference exposure')
            for offset in range(0,len(raw),3):
                v=sum(raw[offset+j]*row[j] for j in range(3))
                u=max(0.,min(40.,20+10*math.log10(max(1.e-8,v)/.18)))
                k=min(39,int(u))
                expected=curve[k]+(u-k)*(curve[k+1]-curve[k])
                error=max(error,abs(film[offset+c]-expected))
        print('Stock',i,'max channel error',error,flush=True)
        check(error<1.e-5,'Incorrect stock exposure or density lookup')
        check(all(sum(abs(a-b) for a,b in zip(film,old))/len(film)>1.e-4 for old in outputs),
              'Stock curves did not change')
        outputs.append(film)

def physical_filters(rt,directory,mode):
    def shot(name,w=96,frame=0,flat=True,front=False,gate=None,**options):
        # A uniform field isolates grain from the camera sampling pattern.
        settings='["dof"]=false,' if flat else ''
        if gate is not None:settings+=f'["film_width_aperture"]={gate},'
        text=chart(w,2,settings,flat=flat).replace('SceneVariables {',
              'SceneVariables { ["frame"]='+str(frame)+', ["lock_frame_noise"]=true,',1)
        arguments=''.join(f'["{k}"]={json.dumps(v)},' for k,v in options.items())
        return filtered(rt,directory,mode,'phys-'+name,w,2,text,arguments,front=front)
    def diff(a,b):return sum(abs(x-y) for x,y in zip(a,b))/len(a)
    def downsample(a,w):
        return [sum(a[3*((2*y+j)*(2*w)+2*x+i)+c] for i in range(2) for j in range(2))*.25
                for y in range(w*2//3) for x in range(w) for c in range(3)]
    grain=dict(stock=2,grain=.09,grain_size_um=210,halation=0)
    _,low=shot('grain',**grain)
    _,high=shot('grain2x',w=192,**grain)
    _,held=shot('locked',frame=7,**grain)
    _,new=shot('next',frame=1,grain_motion=1,**grain)
    _,half=shot('evolving',frame=1,grain_motion=2,grain_period=2,**grain)
    _,again=shot('evolved',frame=2,grain_motion=2,grain_period=2,**grain)
    print('Grain mean errors (2x, locked, per-frame, midpoint, endpoint)',
          diff(low,downsample(high,96)),diff(low,held),diff(low,new),diff(low,half),diff(new,again),flush=True)
    check(diff(low,downsample(high,96))<.0001,'Grain scale changed with resolution')
    check(diff(low,held)<1.e-6 and diff(low,new)>.002,'Locked or per-frame grain failed')
    check(diff(again,new)<1.e-6 and diff(low,half)<diff(low,new) and diff(new,half)>.001,
          'Temporal interpolation failed')
    _,step=shot('period-step',frame=4,grain_motion=1,grain_period=4,**grain)
    _,hold=shot('period-hold',frame=3,grain_motion=1,grain_period=4,**grain)
    check(diff(step,new)<1.e-6 and diff(hold,low)<1.e-6,'Period or out-of-order frame failed')
    _,auto=shot('auto-gate',gate=18,**grain)
    _,override=shot('override',film_width_mm=18,**grain)
    check(diff(auto,override)<1.e-6 and diff(low,auto)>.002,'Camera gate or film override failed')
    clean,small=shot('halation-small',flat=False,halation=1,halation_um=10,grain=0)
    _,large=shot('halation-large',flat=False,halation=1,halation_um=800,grain=0)
    _,narrow=shot('halation-gate',flat=False,halation=1,halation_um=400,film_width_mm=18,grain=0)
    check(diff(small,large)>1.e-5 and diff(large,narrow)<1.e-6,'Physical halation width failed')
    _,wide=shot('halation-wide',flat=False,halation=1,halation_um=800,film_width_mm=6,grain=0)
    check(diff(wide,large)>1.e-5,'Wide halation kernel failed')
    stock_response(rt,directory,mode)
    base,ghost=shot('plate',flat=False,front=True,glass_thickness=2.,glass_spacing=6.,
                    diffusion_profile=2,diffusion=3.,ghosts=True,stock=0)
    check(diff(base,clean)>.001 and diff(base,ghost)<1.e-6,'Plate / stock bypass')
    print('Physical filter checks passed',flush=True)

def stack_test(rt,directory,mode):
    # Distinct tints catch missing or duplicated slots in the native reader.
    settings='''["front_filter_2"]=VintageFilter("green"),
                ["front_filter_3"]=VintageFilter("blue"),
                ["front_filter_4"]=VintageFilter("plate"),'''
    extra='''
VintageFilter("green") { ["input"]=RenderOutput("raw"), ["transmission"]=Rgb(1,.6,1), ["stock"]=0, }
VintageFilter("blue") { ["input"]=RenderOutput("raw"), ["transmission"]=Rgb(1,1,.4), ["stock"]=0, }
'''
    reference=render(rt,directory,mode,'stack-clear',48,3,'',flat=True)
    raw,_=filtered(rt,directory,mode,'stack-rgb',48,3,chart(48,3,settings,flat=True)+extra,
                   '["stock"]=0, ["transmission"]=Rgb(.8,1,1),',front=True)
    for c,t in enumerate((.8*.8,.6,.4)):
        ratio=sum(raw[c::3])/sum(reference[c::3])
        check(abs(ratio-t)<.0001,'Incorrect filter stack transmission')
    print('Four-slot transmission passed',flush=True)

def accessory_fields(rt,directory,mode,width=96,samples=5):
    """Compare the lens, mechanical apertures and correction at fixed exposure."""
    frames=[]
    height=2*width//3
    ring='["ring_diameter"]=32, ["mount_depth"]=20,'
    hood='["hood_length"]=60, ["hood_rear_diameter"]=40,'
    def shot(tag,label,camera='',plate='',outer=''):
        name=f'accessory-{tag}-{width}'
        if outer:camera+=' ["front_filter_4"]=VintageFilter("outer"),'
        scene=chart(width,samples,camera,flat=True,focus=.605)
        if outer:
            scene+='VintageFilter("outer") { ["input"]=RenderOutput("raw"), ["stock"]=0, '+outer+' }\n'
        raw,bypass=filtered(rt,directory,mode,name,width,samples,scene,'["stock"]=0, '+plate,front=bool(plate))
        check(max(abs(x-y) for x,y in zip(raw,bypass))<1.e-5,'Film bypass changed '+tag)
        frames.append((name,label))
        # Average all four corners over the same fraction of the gate.
        r=max(2,width//24)
        center=sum(raw[3*(y*width+x)] for x in range(width//2-r,width//2+r)
                   for y in range(height//2-r,height//2+r))/(4*r*r)
        edge=sum(raw[3*(y*width+x)] for i in range(r) for j in range(r)
                 for x in (i,width-1-i) for y in (j,height-1-j))/(4*r*r)
        print(tag,'center %.5f  corner/center %.5f'%(center,edge/center),flush=True)
        return center,edge/center
    base,bare=shot('bare','Helios 58.6 mm   f/2')
    fixed,full=shot('corrected','100% lens compensation','["vignette_compensation"]=100,')
    single,lip=shot('ring','32 mm opening   20 mm lip',plate=ring)
    double,stack=shot('stack','Two 32 mm rings',plate=ring,outer=ring)
    tube,straight=shot('tube','60 mm hood   40 mm opening',hood)
    cone,flared=shot('flared','60 mm hood   40 to 80 mm',hood+' ["hood_front_diameter"]=80,')
    check(.3<bare<.6 and abs(full-1)<.08,'Bare lens compensation')
    check(all(abs(c/base-1)<.03 for c in (fixed,single,double,tube,cone)),'Accessory blocked axial rays')
    check(0<=stack<lip<bare*.8,'Ring order or mount depth')
    check(0<=straight<flared*.6 and abs(flared-bare)<.05,'Hood geometry')
    return frames

def flat_fields(rt,directory,mode):
    # Comparing two exposures at f/4 cannot detect an undersized iris.
    # Compare absolute linear response across apertures against the
    # nominal transmission and keep coverage separate from throughput.
    w,h=96,64
    for stop,physical in [(2,False),(4,False),(4,True)]:
        name='flat_f%d'%stop+('_physical' if physical else '')
        settings=f'["dof_aperture"]={stop}, ["physical_exposure"]={json.dumps(physical)},'
        data=render(rt,directory,mode,name,w,6,settings,flat=True)
        def patch(left,top):
            return sum(data[(y*w+x)*3+c] for y in range(top,top+8)
                       for x in range(left,left+8) for c in range(3))/(8*8*3)
        center=patch(w//2-4,h//2-4)
        corner=patch(0,0)
        expected=.82*((2/stop)**2 if physical else 1)
        print(name,'center %.6f corner %.6f'%(center,corner),flush=True)
        check(abs(center/expected-1)<.02,'Wrong on-axis transmission: '+name)
        check(0<corner<center*.92,'Missing optical falloff: '+name)

def model_charts(rt,directory,mode,selection=None):
    # Use identical scene geometry. The focal length must follow the
    # selected prime even if the user disables the optical path.
    for i,(name,focal,wide,*_) in enumerate(models[1:],1):
        if selection is not None and i not in selection:continue
        key='model%d'%i
        choice=f'["lens_model"]={i},'
        def shot(label,settings,rdl=None):
            return render(rt,directory,mode,key+label,96,3,settings,rdl)
        opened=shot('-wide',choice+'["dof_aperture"]=1.4,')
        if wide>1.4:
            explicit=shot('-limit',choice+f'["dof_aperture"]={wide},')
            error=sum(abs(x-y) for x,y in zip(opened,explicit))/len(opened)
            check(error<.001,'Aperture clamping changed the pupil samples for '+name)
        if wide<2:
            default=shot('-default',choice)
            check(sum(abs(x-y) for x,y in zip(opened,default))/len(opened)>.001,
                  'Fast aperture has no effect for '+name)
            physical=shot('-physical',choice+f'["dof_aperture"]={wide}, ["physical_exposure"]=true,')
            check(abs(sum(physical)/sum(opened)-(2/wide)**2)<.002,'Fast aperture exposure for '+name)
        bypass=shot('-bypass',choice+'["dof"]=false,')
        target=chart(96,3,f'["focal"]={focal}, ["film_width_aperture"]=36, ["dof"]=false,')
        control=shot('-perspective','',target.replace('VintageCamera("helios")','PerspectiveCamera("helios")'))
        error=sum(abs(x-y) for x,y in zip(bypass,control))/len(control)
        check(error<.0001,'Wrong pinhole framing for '+name)
        check(sum(abs(x-y) for x,y in zip(opened,bypass))/len(opened)>.001,'Missing optics for '+name)
        print(name,'pinhole mean absolute difference',error,flush=True)

def preview(folder,key,*,gain=1.):
    """Convert linear MoonRay RGB once. Never leave a linear tag on display pixels."""
    # Standalone filters can use .R, .G, .B, so select by position first.
    subprocess.run([bin_dir/'oiiotool.exe','--colorconfig','ocio://default',
                    folder/(key+'.exr'),'--ch','0,1,2','--chnames','R,G,B',
                    '--mulc',str(gain),'--colorconvert','lin_rec709_scene','srgb_rec709_scene',
                    '--attrib','colorInteropID','srgb_rec709_scene',
                    '-d','uint8','-o',folder/(key+'.png')],check=True)

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--mode',choices=['scalar','vectorized','xpu'],default='xpu')
    parser.add_argument('--isa',choices=['avx','avx2'],default='avx')
    parser.add_argument('--preview',action='store_true',help='Render Helios at f/2 and f/4 and each new lens wide open')
    parser.add_argument('--probe-only',action='store_true',help='Check the optics without loading the Modo kit')
    parser.add_argument('--accessories',action='store_true',help='Only test the bridge, optics and accessory flat fields')
    parser.add_argument('--models',type=int,nargs='+',choices=range(1,len(models)),
                        help='Run the optical probe and only the requested non-Helios comparison charts')
    args=parser.parse_args()
    if integrated and len(models)<20:
        parser.error('The integrated profile table lacks the TLR entries. See NOTES.md or unset VINTAGE_TEST_RUNTIME for the standalone probe.')
    directory=out/'tests'/(args.isa+'-'+args.mode)
    directory.mkdir(exist_ok=True,parents=True)
    if not integrated:embed()
    exe=directory/'probe.exe'
    subprocess.run([bin_dir/'g++.exe','-std=c++17','-O3',*(['-DVINTAGE_KIT'] if integrated else []),'-I',out,lab/'probe.cpp','-o',exe],check=True)
    with (directory/'probe.log').open('w') as f:
        subprocess.run([exe],stdout=f,check=True)
    print('Optical checks passed')
    if args.probe_only:return
    exported=bridge()
    rt=runtime
    if args.isa=='avx2':
        from moonray_modo import cpu_isa
        check(cpu_isa.avx2_supported(),'CPU lacks AVX2')
        rt=rt/'avx2'
    if args.models:
        model_charts(rt,directory,args.mode,args.models)
        print('PASS',directory,'models',args.models)
        return
    if args.preview:
        shots=[('preview',''),('preview-f4','["dof_aperture"]=4,')]
        shots.extend((f'preview-model{i}',f'["lens_model"]={i}, ["dof_aperture"]={models[i][2]},')
                     for i in range(1,len(models)))
        for name,settings in shots:
            render(rt,directory,args.mode,name,432,12,settings)
            preview(directory,name)
        return
    stack_test(rt,directory,args.mode)
    accessory_fields(rt,directory,args.mode)
    if args.accessories:
        print('PASS',directory,'accessories')
        return
    filter_tests(rt,directory,args.mode)
    physical_filters(rt,directory,args.mode)
    render(rt,directory,args.mode,'exported',96,3,'',exported)
    perspective=chart(144,6,'["dof"]=false, ["focal"]=58.6, ["film_width_aperture"]=36,').replace(
        'VintageCamera("helios")','PerspectiveCamera("helios")')
    control=render(rt,directory,args.mode,'perspective',144,6,'',perspective)
    images={}
    for name,settings in [
            ('clean',''),('haze','["lens_haze"]=5,'),('dust','["lens_dust"]=5,'),
            ('stopped','["dof_aperture"]=4,'),('exposure','["dof_aperture"]=4, ["physical_exposure"]=true,'),
            ('dispersion','["lens_dispersion"]=true,'),
            ('bypass','["dof"]=false, ["dof_aperture"]=1, ["lens_haze"]=5,')]:
        images[name]=render(rt,directory,args.mode,name,144,6,settings)
    for a,b in [('clean','haze'),('clean','dust'),('dust','haze'),('clean','dispersion'),
                ('stopped','clean'),('bypass','clean')]:
        delta=sum(abs(x-y) for x,y in zip(images[a],images[b]))/len(images[a])
        print(a,b,'RGB mean absolute difference %.7g'%delta)
        check(delta>1.e-5,'No response: '+a+' '+b)
    pinhole=sum(abs(x-y) for x,y in zip(images['bypass'],control))/len(control)
    print('Bypass vs PerspectiveCamera mean absolute difference',pinhole)
    check(pinhole<.0001,'Pinhole projection or throughput differs')
    ratio=sum(images['exposure'])/sum(images['stopped'])
    print('f/4 physical / compensated energy',ratio)
    check(abs(ratio-.25)<.002,'Wrong photometric scaling')
    flat_fields(rt,directory,args.mode)
    model_charts(rt,directory,args.mode)
    print('PASS',directory)

if __name__=='__main__':main()
