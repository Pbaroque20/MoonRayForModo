# SPDX-License-Identifier: Apache-2.0
"""Native MoonRay depth and color study. All blur comes from the camera."""
import argparse
import json
from math import sin, cos, sqrt, pi
from random import Random
import subprocess
from validate import render, filtered, pixels, kit, out, bin_dir, chart, accessory_fields
from profiles import models

def garden(width,samples,stop,model,*,study=False):
    rng=Random(407)
    rand=rng.uniform
    a=[f'''SceneVariables {{
    ["image_width"]={width}, ["image_height"]={2*width//3}, ["scene_scale"]=1,
    ["enable_dof"]=true, ["pixel_samples"]={samples}, ["sampling_mode"]=0,
    ["max_depth"]=0, ["light_samples"]=1, ["bsdf_samples"]=1,
}}
VintageCamera("film") {{
    {'["node_xform"]=Mat4(1,0,0,0,0,1,0,0,0,0,1,0,-.026,.009,0,1),' if study else ''}
    ["near"]=0.001, ["dof_focus_distance"]=0.605, ["dof_aperture"]={stop},
    {f'["lens_model"]={model},' if model else ''}
}}
local sun=DistantLight("sun") {{
    ["node_xform"]=Mat4(.8,0,.6,0,.36,.8,-.48,0,-.48,.6,.64,0,0,0,0,1),
    ["angular_extent"]=3, ["intensity"]=1.72, ["color"]=Rgb(1,.83,.63),
}}
local lights=LightSet("sky") {{sun}}
local dark=LightSet("dark") {{}}
local shapes,assignments={{}},{{}}
local function put(s,m,l)
    table.insert(shapes,s)
    table.insert(assignments,{{s,"",m,l,undef(),undef(),undef(),undef()}})
end''']
    meshes={}
    def material(name,c,glow=None):
        glow=glow or tuple(x*y for x,y in zip(c,(.22,.28,.39)))
        a.append(f'local {name}=UsdPreviewSurface("{name}") {{["diffuseColor"]=Rgb{c}, ["emissiveColor"]=Rgb{glow}, ["roughness"]=.68, ["ior"]=1.15,}}')
    def grid(mat,n,m,point):
        vs,faces=meshes.setdefault(mat,([],[]))
        for i in range(n+1):
            for j in range(m+1):
                k=len(vs)
                vs.append('Vec3(%.7g,%.7g,%.7g)'%point(i/n,j/m))
                if i*j:faces.append('%d,%d,%d,%d'%(k-m-2,k-1,k,k-m-1))
    def ball(x,y,z,r,mat):
        a.append(f'put(SphereGeometry("s{len(a)}") {{["radius"]={r},["node_xform"]=Mat4(1,0,0,0,0,1,0,0,0,0,1,0,{x},{y},{z},1)}},{mat},dark)')
    def seed(mat,x,y,z,r):
        grid(mat,4,6,lambda u,v:(x+r*sin(pi*(.01+.98*u))*cos(v*2*pi),
                                 y+r*sin(pi*(.01+.98*u))*sin(v*2*pi),z+r*cos(pi*(.01+.98*u))))
    material('jade',(.026,.16,.108))
    material('leaf',(.096,.25,.09))
    material('core',(.22,.055,.008))
    material('gold',(.96,.42,.018),(.24,.062,.003))
    material('sunny',(1.,.74,.126),(.38,.16,.01))
    for i,c in enumerate([(.96,.76,.68),(.92,.48,.41),(.85,.13,.13),(.66,.037,.083),(.96,.29,.17)]):
        material('p'+str(i),c)
    # A curved stem and pleated, scalloped ray florets around a golden disk.
    def flower(x,y,z,r,color,angle,tilt,lean,detailed=False):
        def frame(u,v,w):
            return (x+u*cos(angle)-v*sin(angle)*cos(tilt)+w*sin(angle)*sin(tilt),
                    y+u*sin(angle)+v*cos(angle)*cos(tilt)-w*cos(angle)*sin(tilt),
                    z+v*sin(tilt)+w*cos(tilt))
        def stem(t,b):
            return (x+lean*t*t+.012*sin(t*5)+r*.026*cos(b*2*pi),y-.39*t,
                    z-.006-.1*t+r*.026*sin(b*2*pi))
        grid('jade',24,8,stem)
        for i in range(4):
            bx,by,bz=stem(.11+i*.075,.5)
            side=(-1)**i
            grid('leaf',13,5,lambda u,v:(bx+side*r*u*1.35,by+r*(.48*u+.32*sin(3*u)+.18*sin(pi*u)*(v-.5)),
                                         bz+r*(.35*u-.22*abs(v-.5)*sin(pi*u))))
        for i in range(10):
            phi=2*pi*i/10+rand(-.06,.06)
            reach=rand(.83,1.12)
            bend=rand(-.22,.22)
            def petal(t,v):
                b=2*v-1
                w=(.021+.376*sin(2.28*t)**.8)*b
                h=.09+t*reach-(.12*b*b+.037*cos(10*b)+.014*sin(19*b))*t**6
                depth=.033+.14*t+.09*b*b*t+.04*b*t+(.015*sin(13*b+phi)+.007*sin(30*b))*t+bend*t*t
                return frame(r*(h*cos(phi)-w*sin(phi)),r*(h*sin(phi)+w*cos(phi)),r*depth)
            grid('p'+str(color+(i%3==0 and color<4)),18 if detailed else 9,30 if detailed else 10,petal)
        grid('core',9,24,lambda u,v:frame(.22*r*u*cos(2*pi*v),.22*r*u*sin(2*pi*v),r*(.17-.073*u*u)))
        count=215 if detailed else 48
        for i in range(count):
            d=sqrt(i/count)
            loc=frame(.212*r*d*cos(i*2.4),.212*r*d*sin(i*2.4),r*(.18-.065*d*d+rand(-.012,.012)))
            seed('gold' if rng.random()<.66 else 'sunny',*loc,r*rand(.012,.022)*(1 if detailed else 2))
    flower(-.038,.009,-.614,.054,0,.72,-.4,-.08,True)
    flower(.099,-.047,-.793,.050,2,1,-.84,.068)
    flower(.105,.089,-1.12,.041,1,-.6,.55,-.08)
    flower(-.176,-.074,-.87,.063,3,-.83,-.8,-.06)
    flower(.01,-.162,-1.22,.069,0,.7,.4,.1)
    flower(.066,-.089,-.437,.044,2,-.4,.54,.08)
    for i in range(52):
        x,y,z=rand(-.52,.52),rand(-.46,-.06),rand(-2.1,-.84)
        lean=rand(-.19,.19)
        grid('jade' if i%3 else 'leaf',10,3,lambda t,b:(x+t*lean+.023*(b-.5)*sin(pi*t),y-.44*t,z+.04*sin(b*pi)))
    for name,(vs,faces) in meshes.items():
        a.append('put(RdlMeshGeometry("mesh%s") {["vertex_list_0"]={%s},["vertices_by_index"]={%s},["face_vertex_count"]={%s},["smooth_normal"]=true,["is_subd"]=false},%s,lights)'%
                 (name,','.join(vs),','.join(faces),','.join(['4']*len(faces)),name))
    material('night',(0,0,0),(.006,.022,.041))
    a.append('put(RdlMeshGeometry("skyline") {["vertex_list_0"]={Vec3(-8,-8,-9),Vec3(8,-8,-9),Vec3(8,8,-9),Vec3(-8,8,-9)},["vertices_by_index"]={0,1,2,3},["face_vertex_count"]={4},["is_subd"]=false},night,dark)')
    for i,c in enumerate([(1,.41,.103),(.18,.66,.74),(.06,.25,.2),(.25,.17,.094),(.05,.13,.24)]):
        for j,g in enumerate([.19,.55,1.6,4.5]):
            material('glow%d%d'%(i,j),(0,0,0),tuple(k*g for k in c))
    for i in range(290):
        z=rand(1.35,6.7)
        k=rng.choice([0,0,1]) if i<54 else rng.choice([2,2,3,4])
        j=rng.randrange(1,4) if i<54 else rng.randrange(2)
        ball(rand(-.3,.3)*z,rand(-.2,.21)*z,-z,z*rand(.004,.014 if i<54 else .039),'glow%d%d'%(k,j))
    # Continue the same backdrop beyond the original 58.6 mm framing.
    for i in range(900):
        x,y=rand(-.56,.56),rand(-.38,.38)
        radius=rand(.006,.034)
        if abs(x)<.293+radius and abs(y)<.201+radius:continue
        z=rand(1.8,6.7)
        k=rng.choice([0,1]) if i%6==0 else rng.choice([2,3,4])
        j=rng.randrange(1,4) if i%6==0 else rng.randrange(2)
        ball(x*z,y*z,-z,z*(radius*.4 if i%6==0 else radius),'glow%d%d'%(k,j))
    if study or models[model][1]<32:
        # Extend the backdrop for 24 mm. Preserve all existing sphere positions.
        for i in range(1900):
            x,y=rand(-.86,.86),rand(-.60,.60)
            radius=rand(.006,.034)
            if abs(x)<.56+radius and abs(y)<.38+radius:continue
            z=rand(1.8,6.7)
            k=rng.choice([0,1]) if i%6==0 else rng.choice([2,3,4])
            j=rng.randrange(1,4) if i%6==0 else rng.randrange(2)
            ball(x*z,y*z,-z,z*(radius*.4 if i%6==0 else radius),'glow%d%d'%(k,j))
    return '\n'.join(a+['GeometrySet("set")(shapes)','Layer("layer")(assignments)'])

def preview(folder,key):
    # MoonRay names a standalone filter's three channels .R, .G, .B.
    # Selecting "R" by name silently produced black pixels for that file.
    subprocess.run([bin_dir/'oiiotool.exe',folder/(key+'.exr'),'--ch','0,1,2','--chnames','R,G,B',
                    '--powc','.454545','-d','uint8','-o',folder/(key+'.png')],check=True)

def mosaic(folder,name,width,frames,layout='2x2'):
    """Lay out the native PNGs at 1:1 with labels below each frame."""
    size=max(12,min(26,width//26))
    height=2*width//3
    cmd=[bin_dir/'oiiotool.exe']
    for key,label in frames:
        cmd.extend([folder/(key+'.png'),'--pattern','constant:color=0.067,0.074,0.085',
                    f'{width}x{height+2*size+4}','3','--paste','+0+0',
                    f'--text:x=12:y={height+3*size//2}:size={size}:color=0.95,0.94,0.9',label])
    cmd.extend(['--mosaic:pad=4',layout,'-d','uint8','-o',folder/(name+'-comparison.png')])
    subprocess.run(cmd,check=True)

def stock_mosaic(folder,name,width,model):
    mosaic(folder,name,width,[(name,models[model][0]+'   /   Camera output'),
                              (name+'-portra-400','Portra 400'),(name+'-ektar-100','Ektar 100'),
                              (name+'-gold-200','Gold 200')])

def accessory_garden(folder,width,samples):
    # Same shot, aperture and display transfer for all three exposures.
    base=garden(width,samples,2,0)
    frames=[]
    for tag,label,camera,plate in [
            ('bare','Helios 58.6 mm   f/2','',''),
            ('corrected','100% lens compensation','["vignette_compensation"]=100,',''),
            ('stack','Two 32 mm rings','["front_filter_2"]=VintageFilter("plate"),',
             '["ring_diameter"]=32, ["mount_depth"]=20,')]:
        key=f'garden-accessory-{tag}-{width}'
        scene=base.replace('["near"]=0.001,','["near"]=0.001, '+camera,1)
        filtered(kit/'runtime',folder,'xpu',key,width,samples,scene,'["stock"]=0, '+plate,front=bool(plate))
        preview(folder,key)
        frames.append((key,label))
    mosaic(folder,'garden-accessories-'+str(width),width,frames,'3x1')

def accessory_study(folder,width,samples):
    frames=accessory_fields(kit/'runtime',folder,'scalar',width,samples)
    for key,_ in frames:preview(folder,key)
    mosaic(folder,'accessories-'+str(width),width,frames,'3x2')

def falloff_study(folder,width,samples):
    # Image a uniform emitter through each lens alone. Normalize only
    # the display copies so exposure differences do not hide the falloff.
    frames=[]
    height=2*width//3
    for i in sorted(range(len(models)),key=lambda j:models[j][1]):
        name,focal,wide,*_=models[i]
        key=f'falloff-{i}-{width}'
        settings=f'["lens_model"]={i}, ["dof_aperture"]={wide},'
        scene=chart(width,samples,settings,flat=True,focus=.605)
        data=render(kit/'runtime',folder,'scalar',key,width,samples,'',scene,flat=True)
        center=sum(data[3*(y*width+x)] for y in range(height//2-4,height//2+4)
                   for x in range(width//2-4,width//2+4))/64
        subprocess.run([bin_dir/'oiiotool.exe',folder/(key+'.exr'),'--ch','R,G,B',
                        '--mulc',str(1/center),'--powc','.454545','-d','uint8','-o',folder/(key+'.png')],check=True)
        frames.append((key,f'{name}  {focal:g} mm  f/{wide:g}'))
    rows=3 if len(frames)>14 else 2
    columns=(len(frames)+rows-1)//rows
    mosaic(folder,'falloff-'+str(width),width,frames,f'{columns}x{rows}')

def prime_study(folder,width,samples,selection=(6,9,7,8),title='primes'):
    # One film position, aimed to retain the flower center at 135 mm.
    frames=[]
    for i in selection:
        model,focal,wide,*_=models[i]
        key=f'prime-{i}-{width}'
        scene=garden(width,samples,wide,i,study=True)
        render(kit/'runtime',folder,'xpu',key,width,samples,'',scene)
        preview(folder,key)
        frames.append((key,f'{model}   /   {focal:g} mm    f/{wide:g}'))
    mosaic(folder,title+'-'+str(width),width,frames)

def stock_study(folder,name,scene,width,samples):
    """Develop the exact same linear samples through three film stocks."""
    scene=scene.replace('SceneVariables {','SceneVariables { ["two_stage_output"]=false,',1)
    scene=scene.replace('["near"]=0.001,','["near"]=0.001, ["front_filter"]=VintageFilter("portra-400"),',1)
    scene+=f'''
local raw=RenderOutput("raw") {{
    ["result"]=0, ["file_name"]={json.dumps(str(folder/(name+'.exr')))}, ["channel_format"]=0,
}}
'''
    keys=[]
    for i,stock in enumerate(('portra-400','ektar-100','gold-200'),3):
        key=name+'-'+stock
        keys.append(key)
        path=folder/(key+'.exr')
        path.unlink(missing_ok=True)
        scene+=f'''
VintageFilter("{stock}") {{
    ["input"]=raw, ["stock"]={i}, ["grain"]=.045, ["grain_size_um"]=45, ["halation"]=.25,
    ["halation_um"]=180, ["glass_thickness"]=2, ["glass_spacing"]=5, ["ghosts"]=true,
    ["diffusion"]=2, ["diffusion_profile"]=2,
}}
RenderOutput("{stock}-output") {{
    ["result"]=15, ["display_filter"]=VintageFilter("{stock}"),
    ["file_name"]={json.dumps(str(path))}, ["channel_format"]=0,
}}
'''
    render(kit/'runtime',folder,'xpu',name,width,samples,'',scene)
    preview(folder,name)
    for key in keys:
        pixels(folder/(key+'.exr'),width)
        preview(folder,key)

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--width',type=int,default=720)
    parser.add_argument('--samples',type=int,default=13,help='Square root of samples per pixel')
    parser.add_argument('--stop',type=float,nargs='+')
    parser.add_argument('--model',type=int,default=0,choices=range(len(models)))
    studies=parser.add_mutually_exclusive_group()
    studies.add_argument('--accessory-garden',action='store_true',help='Compare Helios correction and stacked rings in the garden')
    studies.add_argument('--accessories',action='store_true',help='Compare Helios lens correction, rings and hoods')
    studies.add_argument('--falloff',action='store_true',help='Compare native lens shading against a uniform emitter')
    studies.add_argument('--primes',action='store_true',help='Render Topogon, Retrofocus, Heliar and Lowenthal')
    studies.add_argument('--japanese',action='store_true',help='Compare four Japanese patent designs wide open')
    studies.add_argument('--german',action='store_true',help='Compare four German patent designs wide open')
    studies.add_argument('--filters',action='store_true',help='Develop the same scene with and without a front filter')
    studies.add_argument('--stocks',action='store_true',help='Compare the three Kodak stocks on the same exposure')
    args=parser.parse_args()
    folder=out/'tests/garden'
    folder.mkdir(parents=True,exist_ok=True)
    if args.primes or args.japanese or args.german or args.falloff or args.accessories or args.accessory_garden:
        if args.stop or args.model:parser.error('Lens comparisons use a fixed set of lenses at maximum aperture')
        if args.width<24:parser.error('Use at least 24 pixels for a lens comparison')
        if args.japanese or args.german:
            ids,title=((14,15,16,17),'german') if args.german else ((10,11,12,13),'japanese')
            prime_study(folder,args.width,args.samples,ids,title)
            raise SystemExit(0)
        if args.accessories:study=accessory_study
        elif args.accessory_garden:study=accessory_garden
        else:study=prime_study if args.primes else falloff_study
        study(folder,args.width,args.samples)
        raise SystemExit(0)
    wide=models[args.model][2]
    for stop in args.stop or ([2,4] if args.model==0 else [wide]):
        if not wide<=stop<=16:parser.error(f'Use f/{wide:g} to f/16 for this lens')
        name='garden-%d-f%g-%d'%(args.model,stop,args.width)
        scene=garden(args.width,args.samples,stop,args.model)
        if args.stocks:
            stock_study(folder,name+'-stocks',scene,args.width,args.samples)
            stock_mosaic(folder,name+'-stocks',args.width,args.model)
        elif args.filters:
            for front in (False,True):
                key=name+('-glass' if front else '-clear')
                settings='["diffusion"]=4, ["transmission"]=Rgb(1,.89,.70), ["stock"]=1, ["grain"]=.045, ["halation"]=.32,'
                filtered(kit/'runtime',folder,'xpu',key,args.width,args.samples,scene,settings,front=front)
                preview(folder,key)
                preview(folder,key+'-film')
        else:
            render(kit/'runtime',folder,'xpu',name,args.width,args.samples,'',scene)
            preview(folder,name)
