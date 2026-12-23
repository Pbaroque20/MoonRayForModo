# SPDX-License-Identifier: Apache-2.0
"""Native MoonRay depth and color study. All blur comes from the camera."""
import argparse
import json
from math import sin, cos, sqrt, pi
from random import Random
import subprocess
from validate import render, filtered, pixels, runtime, out, bin_dir, chart, accessory_fields, models, preview as export_preview


PETAL_BANDS=42

def meadow_scene(rng,material,flower,grid,ball):
    rand=rng.uniform
    # Backlit flower, receding grass and near-point sources on a
    # 36 x 24 mm gate, like the adapted-lens references.
    petal_colors=[((.8,.10,.089),(1.,.77,.6)),
                  ((.85,.027,.069),(1.,.45,.39)),
                  ((.59,.019,.047),(.99,.23,.24))]
    for i,(base,tip) in enumerate(petal_colors):
        for k in range(PETAL_BANDS):
            ratio=k/(PETAL_BANDS-1)
            bloom=tuple(a+(b-a)*ratio**1.3 for a,b in zip(base,tip))
            material('b%d_%d'%(i,k),bloom)
    flower(-.027,.003,-.612,.040,1,1.13,-.46,-.05,True)
    flower(.063,-.03,-.772,.031,2,.56,.78,.048)
    flower(.026,.035,-1.16,.031,0,1,-.8,.06)
    flower(-.126,.048,-.932,.038,3,.17,.87,-.11)
    flower(-.108,-.06,-.752,.031,2,.62,.45,.09)
    flower(-.058,-.047,-.445,.028,3,-.5,.3,.1)
    for i,c in enumerate([(.006,.024,.031),(.011,.058,.043),(.075,.16,.042),
                          (.26,.23,.051),(.052,.18,.21),(.39,.038,.024),
                          (.22,.012,.018),(.064,.11,.16),(.065,.18,.21),
                          (1.18,.91,.58),(.50,.84,.88),(2.85,2.25,1.1),(4.,4.,3.9)]):
        material('m'+str(i),(0,0,0),c)
    # Sky through gaps in a distant canopy.
    ball(0,0,-12,7.7,'m0')
    for i in range(850):
        x,y=rand(-.28,.28),rand(-.19,.19)
        z=rand(2.3,3.9)
        d=((x-.038)**2+(y-.148)**2)**.5
        colors=[0,1,1,2,3,4,7] if d>.12 else [2,4,8,8,9,10]
        ball(x*z,y*z,-z,z*rand(.006,.023),'m'+str(rng.choice(colors)))
    for i in range(440):
        x,y=rand(-.26,.26),rand(-.15,.16)
        z=rand(.87,2.34)
        h=rand(.072,.31)
        lean=rand(-.073,.073)
        w=rand(.0007,.006)
        col=rng.choice([0,0,1,1,1,2,2,3])
        grid('m'+str(col),7,1,lambda t,v:(
            (x+lean*t*t+w*t*(v-.5))*z,(y-t*h)*z,-z))
        if i%9==1:
            ball(x*z,y*z,-z,z*rand(.003,.013),rng.choice(['m5','m6']))
    for i in range(74):
        x,y,z=rand(-.22,.22),rand(-.14,.14),rand(.94,1.67)
        ball(x*z,y*z,-z,z*rand(.0011,.0026),rng.choice(['m9','m10','m11','m12']))
    for i in range(53):
        x,y,z=rand(-.145,.145),rand(-.06,.095),rand(.55,.81)
        if -.087<x<.022 and y>-.05:continue
        tilt=rand(-.046,.046)
        def blade(t,v):
            return (x+tilt*t*t+.0009*t*(v-.5),y-.24*t,-z+.027*t)
        grid(rng.choice(['m0','m1','m2']),12,1,blade)
        grid('m9',12,1,lambda t,v:blade(t,.83+.17*v))
        ball(x,y,-z,rand(.00028,.0008),'m10')
    for x,y,z,dx in [(.014,.024,.606,.043),(.105,.06,.622,-.035),
                       (.079,.021,.591,-.042),(.042,-.015,.604,.008),
                       (-.091,.036,.572,.036),(-.101,.012,.62,.005)]:
        def stalk(t,v):
            return (x+dx*t*(1.75-.75*t)+(.00018+.00072*t)*v,y-.17*t,-z-.029*t)
        grid('m1',28,1,stalk)
        grid('m10',28,1,lambda t,v:stalk(t,.65+.35*v))
        ball(x,y,-z,.00047,'m11')


def garden(width,samples,stop,model,*,study=False,square=False,meadow=False):
    rng=Random(407)
    rand=rng.uniform
    gate='["film_width_aperture"]=56,' if square else ''
    if meadow:
        gate='["film_width_aperture"]=36, ["lens_haze"]=.55,'
    a=[f'''SceneVariables {{
    ["image_width"]={width}, ["image_height"]={width if square else 2*width//3}, ["scene_scale"]={1.2192/.605 if square or meadow else 1},
    ["enable_dof"]=true, ["pixel_samples"]={samples}, ["sampling_mode"]=0,
    ["max_depth"]=0, ["light_samples"]=1, ["bsdf_samples"]=1,
}}
VintageCamera("film") {{
    {'["node_xform"]=Mat4(1,0,0,0,0,1,0,0,0,0,1,0,-.026,.009,0,1),' if study else ''}
    ["near"]=0.001, ["dof_focus_distance"]=0.605, ["dof_aperture"]={stop},
    {f'["lens_model"]={model},' if model else ''}
    {gate}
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
            if detailed and meadow:
                for k in range(PETAL_BANDS):
                    grid('b%d_%d'%(i%3,k),1,44,lambda u,v:petal((u+k)/PETAL_BANDS,v))
            else:
                grid('p'+str(color+(i%3==0 and color<4)),18 if detailed else 9,30 if detailed else 10,petal)
        grid('core',9,24,lambda u,v:frame(.22*r*u*cos(2*pi*v),.22*r*u*sin(2*pi*v),r*(.17-.073*u*u)))
        count=215 if detailed else 48
        for i in range(count):
            d=sqrt(i/count)
            loc=frame(.212*r*d*cos(i*2.4),.212*r*d*sin(i*2.4),r*(.18-.065*d*d+rand(-.012,.012)))
            seed('gold' if rng.random()<.66 else 'sunny',*loc,r*rand(.012,.022)*(1 if detailed else 2))
    def emit_meshes():
        for name,(vs,faces) in meshes.items():
            a.append('put(RdlMeshGeometry("mesh%s") {["vertex_list_0"]={%s},["vertices_by_index"]={%s},["face_vertex_count"]={%s},["smooth_normal"]=true,["is_subd"]=false},%s,lights)'%
                     (name,','.join(vs),','.join(faces),','.join(['4']*len(faces)),name))
    def finish():
        return '\n'.join(a+['GeometrySet("set")(shapes)','Layer("layer")(assignments)'])
    if meadow:
        meadow_scene(rng,material,flower,grid,ball)
        emit_meshes()
        return finish()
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
    emit_meshes()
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
    return finish()

# A shared display exposure keeps the flower studies directly comparable.
# Apply it before the sRGB transfer, without changing any rendered samples.
def preview(folder,key):
    export_preview(folder,key,gain=2**(-2/3))

def mosaic(folder,name,width,frames,layout='2x2',*,height=None):
    """Lay out the native PNGs at 1:1 with labels below each frame."""
    size=max(12,min(26,width//26))
    if height is None:height=2*width//3
    cmd=[bin_dir/'oiiotool.exe']
    for key,label in frames:
        cmd.extend([folder/(key+'.png'),'--pattern','constant:color=0.067,0.074,0.085',
                    f'{width}x{height+2*size+4}','3','--paste','+0+0',
                    f'--text:x=12:y={height+3*size//2}:size={size}:color=0.95,0.94,0.9',label])
    # Tiles and labels already contain display values. Only set the output tags.
    cmd.extend(['--mosaic:pad=4',layout,'--iscolorspace','srgb_rec709_scene',
                '--attrib','colorInteropID','srgb_rec709_scene',
                '-d','uint8','-o',folder/(name+'-comparison.png')])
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
        filtered(runtime,folder,'xpu',key,width,samples,scene,'["stock"]=0, '+plate,front=bool(plate))
        preview(folder,key)
        frames.append((key,label))
    mosaic(folder,'garden-accessories-'+str(width),width,frames,'3x1')

def accessory_study(folder,width,samples):
    frames=accessory_fields(runtime,folder,'scalar',width,samples)
    for key,_ in frames:export_preview(folder,key)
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
        data=render(runtime,folder,'scalar',key,width,samples,'',scene,flat=True)
        center=sum(data[3*(y*width+x)] for y in range(height//2-4,height//2+4)
                   for x in range(width//2-4,width//2+4))/64
        export_preview(folder,key,gain=1/center)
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
        render(runtime,folder,'xpu',key,width,samples,'',scene)
        preview(folder,key)
        frames.append((key,f'{model}   /   {focal:g} mm    f/{wide:g}'))
    mosaic(folder,title+'-'+str(width),width,frames)

def tlr_study(folder,width,samples):
    # Film-to-subject distance is four feet. Rescale the whole scene so
    # that its original focus plane (0.605 scene units) stays on the flower.
    frames=[]
    for i in (18,19):
        model,focal,wide,*_=models[i]
        key=f'tlr-{i}-{width}'
        scene=garden(width,samples,wide,i,study=True,square=True)
        render(runtime,folder,'xpu',key,width,samples,'',scene,height=width)
        preview(folder,key)
        frames.append((key,f'{model}   /   {focal:g} mm    f/{wide:g}'))
    mosaic(folder,'tlr-'+str(width),width,frames,'2x1',height=width)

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
    render(runtime,folder,'xpu',name,width,samples,'',scene)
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
    studies.add_argument('--tlr',action='store_true',help='Compare the 85 and 120 mm TLR simulations on a square 56 mm gate')
    studies.add_argument('--meadow',action='store_true',help='Test the 85 mm at f/3.5 on a 36 x 24 mm gate with 0.55% haze')
    studies.add_argument('--german',action='store_true',help='Compare four German patent designs wide open')
    studies.add_argument('--filters',action='store_true',help='Develop the same scene with and without a front filter')
    studies.add_argument('--stocks',action='store_true',help='Compare the three Kodak stocks on the same exposure')
    args=parser.parse_args()
    if (args.tlr or args.meadow) and len(models)<20:
        parser.error('The selected kit lacks the TLR profiles. See the Ciro-Flex build instructions in NOTES.md.')
    folder=out/'tests/garden'
    folder.mkdir(parents=True,exist_ok=True)
    if args.meadow:
        if args.model or args.stop:parser.error('The meadow study uses the 85 mm triplet at f/3.5')
        folder=out/'tests/meadow'
        folder.mkdir(parents=True,exist_ok=True)
        key=f'velostigmat-85-meadow-{args.width}'
        scene=garden(args.width,args.samples,3.5,18,meadow=True)
        render(runtime,folder,'xpu',key,args.width,args.samples,'',scene)
        preview(folder,key)
        raise SystemExit(0)
    if args.primes or args.japanese or args.german or args.tlr or args.falloff or args.accessories or args.accessory_garden:
        if args.stop or args.model:parser.error('Lens comparisons use a fixed set of lenses at maximum aperture')
        if args.width<24:parser.error('Use at least 24 pixels for a lens comparison')
        if args.tlr:
            tlr_study(folder,args.width,args.samples)
            raise SystemExit(0)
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
                filtered(runtime,folder,'xpu',key,args.width,args.samples,scene,settings,front=front)
                preview(folder,key)
                preview(folder,key+'-film')
        else:
            render(runtime,folder,'xpu',name,args.width,args.samples,'',scene)
            preview(folder,name)
