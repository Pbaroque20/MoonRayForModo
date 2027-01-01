# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Native strands, points and file-backed VDB volumes; no proxy polygon shells."""
import json,math,re
from pathlib import Path
from .rdla import IDENTITY,string,number,vector,node_matrix,array,many_vectors


def vectors(values,kind='Vec3'):
    """A long list of vectors as text: all at once where there are many, which is what hair is."""
    whole=many_vectors(values,kind) if len(values)>1000 else None
    return whole if whole is not None else array(vector(v,kind) for v in values)

def asset_frame(path,frame):
    # A run of # is a fixed-width frame field (e.g. smoke.####.vdb).
    return re.sub(r'#+',lambda m:('%0*d'%(len(m.group()),int(frame))),str(path))

GRADIENT_SAMPLES=17


def _gradient(item,name,neutral=1.0):
    """A gradient channel of an item (Modo's Radius Gradient on a mesh: a scale along the curve, from 0 at its start to
    1 at its end) as GRADIENT_SAMPLES values evenly along it, read as Modo evaluates it now, without writing to the
    scene; None where it is 1 all along (Modo's default: the radius alone) or cannot be read. Its filter takes the place
    along the curve first (tools/probe_cl_modo_curves.py: keys of 1 at the start and 0.2 at the end read 1, 0.875, 0.6,
    0.2 at 0, 1/4, 1/2 and 1)."""
    import lx
    try:
        raw=item._item
        read=lx.object.ChannelRead(lx.object.Scene(raw.Context()).Channels(None,lx.service.Selection().GetTime()))
        gradient=lx.object.GradientFilter(read.ValueObj(raw,raw.ChannelLookup(name)))
        samples=[float(gradient.Evaluate(k/(GRADIENT_SAMPLES-1.0),0.0)) for k in range(GRADIENT_SAMPLES)]
    except Exception:
        return None
    if not all(math.isfinite(v) for v in samples) or all(abs(v-neutral)<1e-9 for v in samples):return None
    return [max(0.0,v) for v in samples] if neutral==1.0 else samples


def modo_curves(item):
    """A mesh item's own Curves settings in Modo, which decide where it has no MoonRay object overrides, as they do in
    Modo's renderer: Render Curves (off by default: no curve of the mesh renders), Curve Radius (5 cm) in Meters or in
    Pixels (as wide on the picture at any distance), Radius Gradient (the radius scaled along each curve), Curve Start and
    End (the part of each curve that renders, 0 to 1 along it). A tester, 2026-12-21: changing them changed nothing, and
    the curves rendered with Render Curves off, at 1 mm."""
    from .host import channel
    render=bool(channel(item,'curves',0))
    return dict(render=render,radius=max(0.0,float(channel(item,'radius',.05))),
                pixels=str(channel(item,'radUnit','meters'))=='pixels',start=float(channel(item,'start',0.0)),
                end=float(channel(item,'end',1.0)),gradient=_gradient(item,'radGrad'),
                polygons=bool(channel(item,'polygons',0)),sides=max(3,int(channel(item,'sides',8))),
                twist=_gradient(item,'rotGrad',0.0) if render else None,refine=refinement(item) if render else REFINE_DEGREES)


# Modo's Curve Refinement Angle (Properties > Curves) when it cannot be read: as a mesh never given one reads (UNSET_ANGLE).
REFINE_DEGREES=4.99999985454646


def refinement(item):
    """A mesh's Curve Refinement Angle, in degrees: how far a spline may turn between the points it is drawn through.
    It is the mesh's, set by mesh.curveAngle on the selected mesh; read here through the layer service's queries, which
    select nothing (tools/probe_cl_curve_angle.py: 5 by default, a mesh set otherwise read as set)."""
    import lx
    try:
        index=lx.eval('query layerservice layer.index ? {%s}'%item.id)
        value=float(lx.eval('query layerservice layer.curveAngle ? %s'%index))
        return value if math.isfinite(value) and value>0 else REFINE_DEGREES
    except Exception:
        return REFINE_DEGREES


def spans_refined(curve,degrees):
    """A spline drawn as Modo draws it by its Curve Refinement Angle (tools/probe_cl_curve_refinement.py): each span between
    its points cut evenly into refine_pieces(degrees) pieces, whatever its shape. curve: Modo's (lx.object.Curve), its
    parameter even along each span."""
    def at(param):
        curve.SetParam(min(1.0,max(0.0,param)));return list(curve.Position())
    # Its spans: its spline pieces (SplineCount; BendCount counts twice as many on a curve, 8 for 5 points).
    try:spans=int(curve.SplineCount())
    except Exception:spans=int(curve.BendCount())
    spans=max(1,spans);pieces=refine_pieces(degrees)
    return [at((span+j/float(pieces))/spans) for span in range(spans) for j in range(pieces)]+[at(1.0)]


# What a mesh never given a Curve Refinement Angle reads (5 degrees as Modo keeps it, in single precision): Modo cuts
# its splines 29 pieces a span then, where one set to 5 is cut 36 (tools/probe_cl_curve_refinement.py).
UNSET_ANGLE=4.99999985454646


def refine_pieces(degrees):
    """The pieces Modo cuts each span of a spline into for a Curve Refinement Angle (degrees): as many times as it goes
    into 180, at least 3 (2 -> 90, 5 -> 36, 7 -> 25, 40 -> 4, 89 -> 3, measured on three splines alike); a mesh's angle
    never set, 29."""
    if degrees is None or abs(float(degrees)-UNSET_ANGLE)<1e-9:return 29
    return max(3,int(180.0/max(1e-6,float(degrees))+1e-9))


def _minus(a,b):return (a[0]-b[0],a[1]-b[1],a[2]-b[2])
def _dot(a,b):return a[0]*b[0]+a[1]*b[1]+a[2]*b[2]
def _cross(a,b):return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def _unit(v):
    n=math.sqrt(_dot(v,v))
    return (v[0]/n,v[1]/n,v[2]/n) if n>1e-12 else None


def _turned(v,axis,angle):
    """v turned about a unit axis by angle (Rodrigues)."""
    c,s=math.cos(angle),math.sin(angle);d=_dot(axis,v)*(1.0-c);x=_cross(axis,v)
    return (v[0]*c+x[0]*s+axis[0]*d,v[1]*c+x[1]*s+axis[1]*d,v[2]*c+x[2]*s+axis[2]*d)


def first_normal(tangent):
    """The direction of a tube's first ring's first point, as Modo takes it: world X made square to the curve, or Y where
    the curve runs along X (tools/probe_cl_curve_tube_shape.py: +Y along X, +X along Y, Z and the diagonal)."""
    for axis in ((1.0,0.0,0.0),(0.0,1.0,0.0)):
        d=_dot(axis,tangent)
        if abs(d)<0.999999:
            made=_unit((axis[0]-d*tangent[0],axis[1]-d*tangent[1],axis[2]-d*tangent[2]))
            if made is not None:return made
    return (0.0,0.0,1.0)


def tube(points,sides,radius_at,twist_at,u):
    """A strand as Modo's Render Curve as Polygons makes it (tools/probe_cl_curve_tube_shape.py, its render cache): a
    ring of sides+1 points at each point of the strand (the last on the first, for the UVs' seam), its first point's
    direction first_normal at the start and carried along without turning, a ring at a bend in the plane halfway between
    the two directions and widened to keep the tube's width, turned by the Twist Gradient (radians, from that direction
    toward tangent x it); a fan at each end around a point on the first point of its ring. Normals each point's own, out
    from the strand (the ends' fan points' along it); UVs (Modo's: the radius, then the length along, 0 to 1).
    radius_at(point, along), twist_at(along). Returns (vertices, faces, normals, uvs), the last two a point each; None
    where the strand has no length."""
    kept=[tuple(points[0])]
    for p in points[1:]:
        if _unit(_minus(p,kept[-1])) is not None:kept.append(tuple(p))
    if len(kept)<2:return None
    tangents=[_unit(_minus(b,a)) for a,b in zip(kept,kept[1:])]
    normals_of=[first_normal(tangents[0])]
    for before,after in zip(tangents,tangents[1:]):
        axis=_unit(_cross(before,after))
        angle=math.acos(max(-1.0,min(1.0,_dot(before,after))))
        normals_of.append(_turned(normals_of[-1],axis,angle) if axis is not None else normals_of[-1])
    lengths=[0.0]
    for a,b in zip(kept,kept[1:]):lengths.append(lengths[-1]+math.dist(a,b))
    total=lengths[-1] or 1.0
    vertices,normals,uvs,faces,rings=[],[],[],[],[]
    last=len(kept)-1
    for i,point in enumerate(kept):
        along=lengths[i]/total
        j=min(i,last-1) if i in (0,last) else i-1
        t,n=tangents[j],normals_of[j]
        b=_cross(t,n)
        miter=_unit((t[0]+tangents[i][0],t[1]+tangents[i][1],t[2]+tangents[i][2])) if 0<i<last else None
        radius=radius_at(point,along);phi=twist_at(along)
        rings.append(len(vertices))
        for k in range(sides+1):
            a=phi-2.0*math.pi*(k%sides)/sides
            d=(n[0]*math.cos(a)+b[0]*math.sin(a),n[1]*math.cos(a)+b[1]*math.sin(a),n[2]*math.cos(a)+b[2]*math.sin(a))
            if miter is not None and abs(_dot(t,miter))>1e-9:
                s=_dot(d,miter)/_dot(t,miter);d=(d[0]-t[0]*s,d[1]-t[1]*s,d[2]-t[2]*s)
            offset=(d[0]*radius,d[1]*radius,d[2]*radius)
            vertices.append((point[0]+offset[0],point[1]+offset[1],point[2]+offset[2]))
            normals.append(_unit(offset) or n);uvs.append((u,along))
        if i==0:
            start=len(vertices);vertices.append(vertices[rings[0]]);normals.append((-t[0],-t[1],-t[2]));uvs.append((u,0.0))
    end=len(vertices);vertices.append(vertices[rings[-1]]);normals.append(tangents[-1]);uvs.append((u,1.0))
    for a,b in zip(rings,rings[1:]):
        for k in range(sides):faces+=[[a+k+1,a+k,b+k],[a+k+1,b+k,b+k+1]]
    for k in reversed(range(sides)):faces.append([rings[0]+k,rings[0]+k+1,start])
    for k in reversed(range(sides)):faces.append([rings[-1]+k+1,rings[-1]+k,end])
    return vertices,faces,normals,uvs


def tube_meshes(item,strands,shape,matrix):
    """A mesh's strands as Modo's polygon tubes (tube), one mesh of the kit's a material (as host reads one), its
    normals and UVs a face corner each."""
    sides=int(shape['polygons']);width_at=shape.get('width_at') or (lambda point,along:shape['root'])
    twist=shape.get('twist')
    twist_at=(lambda along:along_gradient(twist,along)) if twist else (lambda along:0.0)
    groups={}
    for points,tag,_ in strands:
        made=tube(points,sides,width_at,twist_at,shape.get('u',shape['root']))
        if made is None:continue
        group=groups.setdefault(tag,{'vertices':[],'faces':[],'normals':[],'uvs':[]})
        base=len(group['vertices'])
        group['vertices']+=made[0];group['faces']+=[[base+v for v in face] for face in made[1]]
        group['normals']+=made[2];group['uvs']+=made[3]
    result=[]
    for tag,group in groups.items():
        corners=[v for face in group['faces'] for v in face]
        mesh={'name':item.name,'identity':item.id+'|tube|'+tag,'source_item':item.id,'vertices':[list(v) for v in group['vertices']],
              'faces':group['faces'],'matrix':matrix,'material':tag,'normals':[list(group['normals'][v]) for v in corners],
              'uvs':[list(group['uvs'][v]) for v in corners],'uv_sets':{},'smooth':True,'subdivision':False,'subdivision_level':1,
              'object_override':False,'geometry_settings':{}}
        # Widths of so many pixels hold for where the camera stood: a camera move alone reads them again (incremental).
        if shape.get('pixels'):mesh['screen_radius']=True
        result.append(mesh)
    return result


def along_gradient(samples,along):
    """A gradient sampled evenly (_gradient) at a place along the curve, 0 to 1, between its samples."""
    at=min(1.0,max(0.0,float(along)))*(len(samples)-1)
    low=min(int(at),len(samples)-2)
    return samples[low]+(samples[low+1]-samples[low])*(at-low)


def pixel_footprint(scene):
    """How Modo's Curve Radius in pixels becomes a width in the scene: a function of a point in the world giving the
    width one pixel of the picture covers there, as the render camera sees it (by the point's depth in front of a
    perspective camera; the same everywhere for an orthographic one). None where the camera cannot be read."""
    from .host import channel,picture_size,rendered_camera,world_matrix
    from .camera import framing,ortho_width as seen_across
    from . import properties
    try:
        camera=rendered_camera(scene)
        width,height=picture_size(scene,camera)
        render=scene.renderItem
        pixel_aspect=float(channel(render,'pAspect',1))
        if channel(camera,'resOverride',0):pixel_aspect=float(channel(camera,'pAspect',pixel_aspect))
        aperture_x,_=framing(width,height,float(channel(camera,'apertureX',.036)),float(channel(camera,'apertureY',.024)),
                             pixel_aspect,channel(camera,'filmFit','fill'))
        focal=max(1e-9,float(channel(camera,'focalLen',.05)))
        if channel(camera,'projType','persp')=='ortho':
            across=float(properties.read(camera).get('ortho_width',seen_across(aperture_x,channel(camera,'focusDist',4),focal)))
            return lambda point:across/width
        matrix=world_matrix(camera)
    except (LookupError,RuntimeError,TypeError,ValueError,AttributeError):
        return None
    eye=matrix[12:15];back=matrix[8:11]
    # Modo's camera looks down its own -Z: a point's depth is how far in front of it the point stands.
    return lambda point:max(1e-6,-sum((point[i]-eye[i])*back[i] for i in range(3)))*aperture_x/focal/width


def widths(scene,item,shape,warnings):
    """The width of each point of a mesh's curves by Modo's settings (modo_curves): its Curve Radius in pixels made a
    width where the point stands (pixel_footprint), and its Radius Gradient along the curve."""
    from .host import world_matrix
    from .coordinates import transform
    gradient,pixels=shape.get('gradient'),shape.get('pixels')
    footprint=pixel_footprint(scene) if pixels is not None else None
    if pixels is not None and footprint is None:
        warnings.append('The Curve Radius of %s is in pixels, and the render camera could not be read to size it: 1 mm.'%item.name)
    matrix=world_matrix(item)
    def width_at(point,along):
        radius=pixels*footprint(transform(point,matrix)) if footprint is not None else shape['root']
        return radius*along_gradient(gradient,along) if gradient else radius
    return width_at


# A vertex of a line polygon lying on Curve Start or End, within this fraction of the line's length, counts as on it.
SNAP=1e-6


def span(strand,start,end,line=False,polygons=False):
    """The part of a strand from start to end (0 to 1 of its length): Modo's Curve Start and End. None where nothing of
    it is left. A spline is cut where Start and End fall. A line polygon (line) keeps whole segments, never part of one,
    as Modo does (the user, 2026-12-22, "has the curve controls been checked": tools/probe_cl_curve_start_end.py read
    Modo's tubes, tools/probe_cl_curve_start_end_render.py measured its pictures; tests/fixtures/modo_curve_start_end.json):
    by each vertex's fraction of the line's length, from the first at or past Start to, round, the first at or past End,
    and as polygons (Render Curve as Polygons) the last at or before End, one segment at least."""
    if start<=0.0 and end>=1.0:return strand
    lengths=[0.0]
    for a,b in zip(strand,strand[1:]):lengths.append(lengths[-1]+math.dist(a,b))
    total=lengths[-1]
    if total<=0.0 or end<=start:return None
    if line:
        fractions=[length/total for length in lengths]
        first=next((k for k,f in enumerate(fractions) if f>=start-SNAP),None)
        if first is None:return None
        if polygons:last=max([k for k,f in enumerate(fractions) if f<=end+SNAP]+[first+1])
        else:last=next((k for k,f in enumerate(fractions) if f>=end-SNAP),len(strand)-1)
        return [tuple(p) for p in strand[first:last+1]] if first<last<len(strand) else None
    low,high=max(0.0,start)*total,min(1.0,end)*total
    def at(length):
        for k in range(1,len(lengths)):
            if lengths[k]>=length or k==len(lengths)-1:
                piece=lengths[k]-lengths[k-1]
                t=0.0 if piece<=0 else min(1.0,max(0.0,(length-lengths[k-1])/piece))
                return tuple(strand[k-1][i]+(strand[k][i]-strand[k-1][i])*t for i in range(3))
        return tuple(strand[-1])
    kept=[at(low)]+[tuple(p) for p,length in zip(strand,lengths) if low<length<high]+[at(high)]
    return kept if len(kept)>=2 else None


def curve_shape(item,settings):
    """How a mesh's curves render: as Modo's own Curves settings on the mesh item have them (modo_curves), MoonRay object
    overrides or not (the user, 2026-12-22: the MoonRay Object tab's Curves section removed, "it's redundant since we can
    just use modo's curves panel"). With the overrides' Grow Hair from Curves they are guides, and hair is grown from them
    with the Hair section's strands (its widths, envelope, roundness and UVs); the guides render only with Render Guides
    Too. None where nothing of its curves is rendered."""
    from . import options,properties
    values=options.object_values(properties.read(item))
    own=modo_curves(item)
    if values['override'] and values['hair']:
        # A spline guide followed as finely as any curve: the render settings' samples, Modo's Curve Refinement Angle.
        shape=dict(root=values['curve_root_width']/2000.0,tip=values['curve_tip_width']/2000.0,envelope=float(values['curve_envelope']),
                   samples=int(settings.get('curve_samples',8)),uv=values['curve_uv'],round=values['curve_round'],basis=0,refine=own['refine'])
        shape['hair']={key[5:]:values[key] for key in values if key.startswith('hair_')}
        return shape
    if not own['render']:return None
    # Round: Modo's curves are tubes, not ribbons that turn to face the camera.
    shape=dict(root=own['radius'],tip=own['radius'],envelope=1.0,samples=int(settings.get('curve_samples',8)),uv=True,round=True,basis=0)
    if own['start']>0.0 or own['end']<1.0:shape['span']=(own['start'],own['end'])
    if own['pixels']:shape.update(pixels=own['radius'],root=.001,tip=.001)
    if own['gradient'] is not None:shape['gradient']=own['gradient']
    # Render Curve as Polygons: Modo's tubes of so many sides (tube_meshes), turned by the Twist Gradient, with its UVs.
    if own['polygons']:shape.update(polygons=own['sides'],twist=own['twist'],u=own['radius'])
    shape['refine']=own['refine']
    return shape


# Hair that has been grown, kept by what it was grown from: growing it takes seconds, and nothing about it
# changes until its guides, its scalp or its settings do.
GROWN={}
# The grown strands back in their mesh's own space, and the curve geometry made of them, kept so that a scene read
# again with its hair as it was hands on the very same lists. What comes after knows a list it has seen by which
# list it is, and does not go through a hundred thousand points to find that nothing moved.
PLACED={}
BATCHED={}
SCALPS={}


def scalp_triangles(scene,identity):
    """A mesh's surface as triangles in the world, as it stands deformed."""
    import lx,modo
    from .host import world_matrix
    from .coordinates import transform
    try:item=scene.item(identity)
    except LookupError:return None
    if item.type!='mesh':return None
    mesh=modo.meshgeometry.MeshProvider.meshFromMeshChannel(item._item,'deformed')
    matrix=world_matrix(item)
    fast=scalp_natively(mesh,matrix)
    if fast is not None:return fast
    points=lx.object.Point(mesh.PointAccessor());polygons=lx.object.Polygon(mesh.PolygonAccessor())
    places={};triangles=[]
    for i in range(mesh.PolygonCount()):
        polygons.SelectByIndex(i)
        count=polygons.VertexCount()
        if count<3:continue
        corners=[]
        for v in range(count):
            point=polygons.VertexByIndex(v);place=places.get(point)
            if place is None:
                points.Select(point);place=places[point]=tuple(transform(list(points.Pos()),matrix))
            corners.append(place)
        triangles+=[(corners[0],corners[k],corners[k+1]) for k in range(1,count-1)]
    return triangles


class Triangles:
    """A scalp's triangles (scalp_triangles), as the adapter made them: nine doubles a triangle in one run (flat), read
    as the list of three (x, y, z) corners each they stand for."""
    __slots__=('flat',)

    def __init__(self,flat):self.flat=flat

    def __len__(self):return len(self.flat)//9

    def __bool__(self):return len(self.flat)>0

    def __iter__(self):
        numbers=self.flat.tolist()
        return iter([(tuple(numbers[k:k+3]),tuple(numbers[k+3:k+6]),tuple(numbers[k+6:k+9])) for k in range(0,len(numbers),9)])

    def __getitem__(self,index):return list(self)[index]


def scalp_natively(mesh,matrix):
    """scalp_triangles() by the geometry adapter: the mesh read whole (mesh_reader), its points taken into the world and
    its polygons fanned in one call (projections.cpp), the same numbers. None where it cannot, or where the mesh has
    curves or lines, which the walk here counts among its polygons."""
    import ctypes
    from array import array as packed
    from . import mesh_reader,rows
    native=rows._native()
    if native is None or not hasattr(native,'MR_fan_triangles'):return None
    whole=mesh_reader.read(mesh)
    if whole is None or whole.lines:return None
    points=packed('d',whole.vertices.data if hasattr(whole.vertices,'data') else (v for p in whole.vertices for v in p))
    corners,counts=whole.indices,whole.counts
    total=sum(max(0,c-2) for c in counts)
    out=packed('d',bytes(72*total))
    try:matrix_in=(ctypes.c_double*16)(*[float(v) for v in matrix])
    except (TypeError,ValueError):return None
    if len(matrix_in)!=16:return None
    pointer=ctypes.c_void_p;function=native.MR_fan_triangles;address=rows._address
    function.restype=ctypes.c_int
    function.argtypes=[pointer,ctypes.c_longlong,pointer,pointer,ctypes.c_longlong,pointer,pointer]
    if function(address(points) if len(points) else None,len(points)//3,address(corners) if len(corners) else None,
                address(counts) if len(counts) else None,len(counts),ctypes.addressof(matrix_in),address(out) if total else None):
        return None
    return Triangles(out)


def _triangle_numbers(triangles):
    """A scalp's triangles as one run of doubles: the run itself where the adapter made them."""
    import itertools
    from array import array as packed
    if isinstance(triangles,Triangles):return triangles.flat
    return packed('d',itertools.chain.from_iterable(itertools.chain.from_iterable(triangles or [])))


def grown(scene,item,strands,settings,warnings):
    """The strands of a mesh whose curves are guides: the hair grown from them on its scalp."""
    import hashlib,itertools
    from array import array as packed
    from . import hair
    from .host import world_matrix
    from .coordinates import transform,inverse
    triangles=scalp_triangles(scene,settings['scalp']) if settings['scalp'] else None
    if triangles is None:
        warnings.append('Hair on %s: choose the mesh it grows on (Hair Scalp) and its roots will be held to that surface; until then they follow the guides alone.'%item.name)
    matrix=world_matrix(item);back=inverse(matrix)
    guides=[[transform(list(p),matrix) for p in strand] for strand,_,_ in strands]
    held=hashlib.sha1()
    for part in (packed('d',itertools.chain.from_iterable(itertools.chain.from_iterable(guides))),packed('q',[len(g) for g in guides]),
                 _triangle_numbers(triangles),
                 packed('d',[settings['mode'],settings['count'],settings['width'],settings['clump'],settings['length'],settings['seed']])):
        held.update(part.tobytes());held.update(b'|')
    key=held.digest()
    # Each strand keeps its guide's material, and goes back into the mesh's own space, where its curves are.
    placed=(key,tuple(float(v) for v in matrix),tuple(tag for _,tag,_ in strands),bool(settings['guides']))
    if placed not in PLACED:
        if len(PLACED)>=8:PLACED.pop(next(iter(PLACED)))
        # The runtime's own program grows the same hair many times faster, and puts it back in the mesh's space itself.
        from . import hair_native
        fast=hair_native.grow(guides,triangles,settings['mode'],settings['count'],settings['width']/2000.0,settings['clump'],settings['length'],settings['seed'],
                              [float(v) for v in back])
        if fast is not None:
            local,adrift=fast
        else:
            if key not in GROWN:
                if len(GROWN)>=8:GROWN.pop(next(iter(GROWN)))
                # The scalp's grid is kept by its triangles: a guide moved, or a setting changed, leaves the scalp as it was.
                surface=None
                if triangles:
                    shape=hashlib.sha1(_triangle_numbers(triangles).tobytes()).digest()
                    if shape not in SCALPS:
                        if len(SCALPS)>=4:SCALPS.pop(next(iter(SCALPS)))
                        SCALPS[shape]=hair.Scalp(triangles)
                    surface=SCALPS[shape]
                GROWN[key]=hair.grow(guides,surface,settings['mode'],settings['count'],
                                     settings['width']/2000.0,settings['clump'],settings['length'],settings['seed'])
            children,adrift=GROWN[key]
            # The matrix written out: this runs once for every point of every strand.
            a,b,c,_,d,e,f,_,g,h,i,_,x,y,z,_=(float(v) for v in back)
            local=[[[p[0]*a+p[1]*d+p[2]*g+x,p[0]*b+p[1]*e+p[2]*h+y,p[0]*c+p[1]*f+p[2]*i+z] for p in child] for child in children]
        per=max(1,settings['count'])
        grown_strands=[(child,strands[min(len(strands)-1,index//per)][1],None) for index,child in enumerate(local)]
        PLACED[placed]=((list(strands) if settings['guides'] else [])+grown_strands,adrift)
    made,adrift=PLACED[placed]
    if adrift:
        warnings.append('Hair on %s: %d of %d guides %s too far from the scalp, and the hair of %s grows from the guide itself. Start each guide on the surface.'%(item.name,adrift,len(guides),'starts' if adrift==1 else 'start','it' if adrift==1 else 'them'))
    return made


def polylines(mesh,polygons,points,id_tag,item):
    """Strands that are already lines: their points as they stand, with nothing to evaluate.
    This is how hair guides and imported strands arrive, thousands at a time. Without those hidden in Modo, which its own
    renderer neither draws nor grows fur by."""
    import lx,lxu.utils
    from .host import polygon_hidden
    tags=lx.object.StringTag(polygons);positions={};found=[];hidden=polygon_hidden(polygons,tags)
    code=lxu.utils.lxID4(id_tag) if id_tag else None
    for i in range(mesh.PolygonCount()):
        polygons.SelectByIndex(i)
        if lxu.utils.decodeID4(polygons.Type())!='LINE' or hidden():continue
        strand=[]
        for v in range(polygons.VertexCount()):
            point=polygons.VertexByIndex(v);place=positions.get(point)
            if place is None:
                points.Select(point);place=positions[point]=list(points.Pos())
            strand.append(place)
        if len(strand)<2:continue
        found.append((strand,strand_tag(tags,lx.symbol.i_POLYTAG_MATERIAL),strand_id(tags,code,item)))
    return found


def sampled(mesh,polygons,samples,id_tag,item,lines,refine=None):
    """Strands drawn as splines, read off Modo's own evaluation of each curve. Modo lists the
    line polygons among its curves too; those keep the points they have. refine: Modo's Curve Refinement Angle (degrees),
    the splines sampled finely and drawn through the points where they turn by more than it (refined)."""
    import lx,lxu.utils
    from .host import polygon_hidden
    kinds=[];hidden=polygon_hidden(polygons,lx.object.StringTag(polygons))
    for i in range(mesh.PolygonCount()):
        polygons.SelectByIndex(i);kind=lxu.utils.decodeID4(polygons.Type())
        if kind in ('CURV','BEZR','BSPL','LINE') and (kind!='LINE' or polygons.VertexCount()>1):kinds.append('' if hidden() else kind)
    group=lx.object.CurveGroup(lx.service.Mesh().CurveGroupFromMesh(mesh,((1.,0.,0.,0.),(0.,1.,0.,0.),(0.,0.,1.,0.),(0.,0.,0.,1.))))
    code=lxu.utils.lxID4(id_tag) if id_tag else None;found=[]
    # The curves come in the order of their polygons; if they do not match up, evaluate them all.
    ordered=group.Count()==len(kinds);ready=iter(lines)
    for i in range(group.Count()):
        if ordered and not kinds[i]:continue    # hidden in Modo
        if ordered and kinds[i]=='LINE':
            found.append(next(ready));continue
        curve=lx.object.Curve(group.ByIndex(i))
        if refine:strand=spans_refined(curve,refine)
        else:
            count=max(2,min(4096,int(samples)*max(1,curve.BendCount())))
            strand=[]
            for j in range(count+1):curve.SetParam(j/count);strand.append(list(curve.Position()))
        tags=lx.object.StringTag(curve)
        found.append((strand,strand_tag(tags,lx.symbol.i_POLYTAG_MATERIAL),strand_id(tags,code,item)))
    return found


def strand_tag(tags,code):
    try:return tags.Get(code) or ''
    except (LookupError,RuntimeError):return ''


def strand_id(tags,code,item):
    if code is None:return None
    try:stable=tags.Get(code)
    except (LookupError,RuntimeError):raise ValueError('Strand is missing its persistent ID tag: '+item.name)
    if not stable:raise ValueError('Strand ID tag is empty: '+item.name)
    return str(stable)


def batches(identity,name,strands,shape,material,matrix):
    """All of a mesh's strands of one material as a single curve geometry: one list of points,
    one count per strand. MoonRay builds one acceleration structure for the lot, which is what
    makes thousands of hairs cost little more than one mesh."""
    groups={}
    scales=shape.get('scales')
    for index,(strand,tag,stable) in enumerate(strands):
        groups.setdefault(material or tag,[]).append((strand,stable,scales[index] if scales else 1.0))
    # A width of each point of its own (width_at: Modo's Curve Radius in pixels, or its Radius Gradient), worked out here.
    width_at=shape.get('width_at')
    result=[];tapered=abs(shape['root']-shape['tip'])>1e-12 or bool(scales) or width_at is not None
    for tag,members in groups.items():
        vertices=[];counts=[];radii=[];uvs=[];ids=[]
        shaped=_shaped_natively(members,shape,tapered) if (tapered or shape['uv']) and width_at is None else None
        if shaped is not None:
            # Lengths, radii and UVs for every point by the geometry adapter (curves.cpp); the strands' points as they are.
            radii,uvs,vertices=shaped
            counts=[len(strand) for strand,_,_ in members]
            ids=[stable for _,stable,_ in members if stable is not None]
        for index,(strand,stable,scale) in enumerate(members if shaped is None else ()):
            vertices+=strand;counts.append(len(strand))
            if stable is not None:ids.append(stable)
            if not (tapered or shape['uv']):continue
            # How far along the strand each point is, by length rather than by count.
            lengths=[0.0]
            for a,b in zip(strand,strand[1:]):lengths.append(lengths[-1]+math.dist(a,b))
            total=lengths[-1] or 1.0;across=(index+.5)/len(members)
            for length,point in zip(lengths,strand):
                along=length/total
                if width_at is not None:radii.append(width_at(point,along)*scale)
                elif tapered:radii.append((shape['root']+(shape['tip']-shape['root'])*along**shape['envelope'])*scale)
                if shape['uv']:uvs.append([across,along])
        entry=dict(kind='curves',identity=identity+'|curves|'+tag,source_item=identity,name=name,vertices=vertices,counts=counts,
                   radius=radii[0] if width_at is not None and radii else shape['root'],curve_type=0,material=tag,matrix=matrix)
        # Widths of so many pixels hold for where the camera stood: a camera move alone reads them again (incremental).
        if shape.get('pixels'):entry['screen_radius']=True
        # Lines whose points are the control points of a smooth curve go to MoonRay as that curve, where there are
        # points enough for one: four for a B-spline, four and then three more at a time for a Bezier.
        basis=shape.get('basis',0)
        if basis==2 and all(c>=4 for c in counts) or basis==1 and all(c>=4 and (c-1)%3==0 for c in counts):entry['curve_type']=basis
        if shape.get('round'):entry['round']=True
        if tapered:entry['radii']=radii
        if shape['uv']:entry['uvs']=uvs
        if ids:entry['ids']=ids
        result.append(entry)
    return result


def _shaped_natively(members,shape,tapered):
    """batches()'s radii (a list), UVs and points (rows.Rows of doubles: the strands' points one after another, as
    they were) for one batch, by the geometry adapter in one call: the same numbers. None where it cannot (no adapter,
    a point not of three numbers)."""
    import ctypes,itertools
    from array import array as packed
    from hashlib import blake2b
    from . import rows
    native=rows._native()
    if native is None or not hasattr(native,'MR_curve_shape') or not members:return None
    try:
        counts=packed('i',(len(strand) for strand,_,_ in members))
        # Strands the hair grower handed over (hair_native.Strand) are copied from its run of numbers as they are.
        from .hair_native import Strand
        points=packed('d')
        for strand,_,_ in members:
            if isinstance(strand,Strand):points.extend(strand.numbers())
            else:points.extend(itertools.chain.from_iterable(strand))
        scales=packed('d',(float(scale) for _,_,scale in members))
        root,tip,envelope=float(shape['root']),float(shape['tip']),float(shape['envelope'])
    except (TypeError,ValueError,OverflowError):return None
    total=sum(counts)
    if len(points)!=3*total or not total:return None
    radii=packed('d',bytes(8*total)) if tapered else packed('d')
    uvs=packed('d',bytes(16*total)) if shape['uv'] else packed('d')
    address=rows._address;pointer=ctypes.c_void_p
    function=native.MR_curve_shape
    function.restype=ctypes.c_int
    function.argtypes=[pointer,pointer,ctypes.c_longlong,pointer,ctypes.c_double,ctypes.c_double,ctypes.c_double,ctypes.c_int,ctypes.c_int,pointer,pointer]
    if function(address(points),address(counts),len(counts),address(scales),root,tip,envelope,1 if tapered else 0,1 if shape['uv'] else 0,
                address(radii) if tapered else None,address(uvs) if shape['uv'] else None):
        return None
    return ((radii.tolist() if tapered else []),(rows.Rows(uvs,2,'curve-uvs:'+blake2b(memoryview(uvs),digest_size=16).hexdigest()) if shape['uv'] else []),
            rows.Rows(points,3,'curve-points:'+blake2b(memoryview(points),digest_size=16).hexdigest()))


# The text of the long lists of a curve geometry, kept by what is in them: thousands of strands
# are slow to write out and are the same from one render to the next.
WRITTEN={}
SEEN={}


def written(kind,values,write):
    import hashlib,itertools
    from array import array as packed
    # A list seen before, the very same one, is not read through again.
    seen=SEEN.get((kind,id(values)))
    if seen is not None and seen[0] is values and seen[1]==len(values):return seen[2]
    flat=values if not values or not isinstance(values[0],(list,tuple)) else itertools.chain.from_iterable(values)
    key=(kind,len(values),hashlib.sha1(packed('d',flat).tobytes()).digest())
    if key not in WRITTEN:
        if len(WRITTEN)>=32:WRITTEN.pop(next(iter(WRITTEN)))
        WRITTEN[key]=write()
    if len(values)>4096:
        if len(SEEN)>=32:SEEN.pop(next(iter(SEEN)))
        SEEN[(kind,id(values))]=(values,len(values),WRITTEN[key])
    return WRITTEN[key]


def fur_runtime():
    """The runtime to grow fur with, where it has both the program that grows it and a MoonRay that reads the file
    it writes: the one the preview is set to. None where it has not, and fur is grown in Python."""
    try:
        from . import fur_native
        from .preferences import Preferences
        runtime=Preferences().get('runtime')
        if runtime and fur_native.program(runtime) is not None and fur_native.reads(runtime):return runtime
    except Exception:pass
    return None


GUIDE_TAGS={'material':'MATR','part':'PART','selection set':'PICK','pick':'PICK'}


def fur_guides(scene,item,mesh,polygons,points,layer,wanted):
    """A Fur material's guides, each the points of one curve from its root, in the space of the mesh the fur grows on.
    Modo takes them (tools/probe_cl_fur_guides.py) from the curves of that mesh that wear the fur's material (Use
    Guides from Base Surface), or from the curves of the mesh its Item names (the Fur material's shadeLoc link); with
    a Polygon Tag set, from the curves with that tag alone."""
    import lx,modo
    from .host import channel,world_matrix
    from . import coordinates
    if str(channel(layer,'guides','none') or 'none')=='none':return []
    tag=str(channel(layer,'guideTag','') or '');kind=GUIDE_TAGS.get(str(channel(layer,'guideType','') or '').lower(),'MATR')

    def curves(source_mesh,source_polygons,source_points,owner,only):
        found=[]
        for strand,material,_ in polylines(source_mesh,source_polygons,source_points,None,owner):
            found.append((strand,material))
        if tag:
            # The curves of the chosen tag: read again by that tag where it is not their material.
            if kind!='MATR':
                import lxu.utils
                from .host import polygon_hidden
                tags=lx.object.StringTag(source_polygons);chosen=[];hidden=polygon_hidden(source_polygons,tags)
                for i in range(source_mesh.PolygonCount()):
                    source_polygons.SelectByIndex(i)
                    # The curves polylines() keeps, in its order.
                    if lxu.utils.decodeID4(source_polygons.Type())!='LINE' or hidden() or source_polygons.VertexCount()<2:continue
                    try:value=tags.Get(lxu.utils.lxID4(kind)) or ''
                    except (LookupError,RuntimeError):value=''
                    chosen.append(tag in value.split(';') if kind=='PICK' else value==tag)
                return [strand for (strand,_),keep in zip(found,chosen) if keep]
            return [strand for strand,material in found if material==tag]
        return [strand for strand,material in found if only is None or material==only]
    if channel(layer,'guideSurf',1):
        return curves(mesh,polygons,points,item,wanted or None)
    try:sources=[i for i in layer.itemGraph('shadeLoc').forward() if i.type=='mesh']
    except (LookupError,RuntimeError,AttributeError):sources=[]
    if not sources:return []
    source=sources[0]
    held=modo.meshgeometry.MeshProvider.meshFromMeshChannel(source._item,'deformed')
    strands=curves(held,lx.object.Polygon(held.PolygonAccessor()),lx.object.Point(held.PointAccessor()),source,None)
    # From the guides' item into the fur's mesh.
    into=coordinates.inverse(world_matrix(item));out_of=world_matrix(source)
    return [[coordinates.transform(coordinates.transform(p,out_of),into) for p in strand] for strand in strands]


def fur_surface_native(item,mesh,layer,wanted,read,warnings):
    """fur_entries' reading of a mesh's fur by the geometry adapter (fur_reader): (triangles, each one's material, the
    maps by what they vary, the guides), as the reading here gives them; None where the adapter cannot. Guides of an
    Item of their own are read by fur_guides, a few curves of another mesh."""
    from . import fur,fur_reader
    from .host import channel
    names,whats=[],[]
    for key,what in fur.WEIGHTS.items():
        try:named=read(key)
        except Exception:named=''
        if named:names.append(named);whats.append(what)
    try:vector=read('vectorMap') or ''
    except Exception:vector=''
    mode=str(channel(layer,'guides','none') or 'none')
    on_surface=mode!='none' and bool(channel(layer,'guideSurf',1))
    tag=str(channel(layer,'guideTag','') or '');kind=GUIDE_TAGS.get(str(channel(layer,'guideType','') or '').lower(),'MATR')
    got=fur_reader.read(mesh,wanted,names,vector,on_surface,tag,kind)
    if got is None:return None
    varied={}
    for named,what in zip(names,whats):
        if got['weights'].get(named) is None:
            warnings.append('Fur on %s: the weight map %s that its %s follows was not found, and is left out.'%(item.name,named,what));continue
        varied[what]=got['weights'][named]
    if vector:
        if got['vector'] is None:warnings.append('Fur on %s: the vector map %s it follows was not found, and is left out.'%(item.name,vector))
        else:varied['vector']=got['vector']
    guides=got['guides'] if on_surface else []
    if mode!='none' and not on_surface:
        guides=fur_guides(None,item,mesh,None,None,layer,wanted)
    return got['triangles'],got['worn'],varied,guides


# The scene whose fur is being grown (its list of notices) and the points of fur grown for it so far.
FUR_SPENT=[None,0]


def fur_entries(scene,item,mesh,polygons,points,warnings):
    """The fur of a mesh that wears one of Modo's Fur materials, as curve geometry: one for each Fur material that is
    on any of its polygons."""
    import lx,lxu.utils
    from . import fur
    from .host import channel,world_matrix
    try:layers=list(scene.items('furMaterial'))
    except (LookupError,RuntimeError,TypeError):return []
    made=[]
    for layer in layers:
        mask=layer.parent if layer.parent is not None and layer.parent.type=='mask' else None
        if not channel(layer,'enable',1) or (mask is not None and not channel(mask,'enable',1)):continue
        wanted=''
        if mask is not None:
            # Which polygons the group is for: those of a material tag, of chosen items, or all.
            if channel(mask,'ptyp','') not in ('Material',''):continue
            wanted=channel(mask,'ptag','') or ''
            if wanted=='(all)':wanted=''
            from .mask_types import mask_items, covered
            targets=mask_items(mask)
            if targets and all(item.id not in covered(target) for target in targets):continue
        read=lambda key,layer=layer:layer.channel(key).get()
        # The surface, its maps and its guides read by the geometry adapter in one call (fur_reader); where it cannot,
        # a polygon and a point at a time here.
        native=fur_surface_native(item,mesh,layer,wanted,read,warnings)
        if native is not None:
            triangles,worn,varied,guides=native
            if not len(triangles):continue
        else:
            from .host import polygon_hidden
            tags=lx.object.StringTag(polygons);places={};faces=[];hidden=polygon_hidden(polygons,tags);bald=[]
            for i in range(mesh.PolygonCount()):
                polygons.SelectByIndex(i)
                if lxu.utils.decodeID4(polygons.Type()) not in ('FACE','SUBD','PSUB') or polygons.VertexCount()<3:continue
                if wanted and strand_tag(tags,lx.symbol.i_POLYTAG_MATERIAL)!=wanted:continue
                corners=[]
                for v in range(polygons.VertexCount()):
                    point=polygons.VertexByIndex(v)
                    if point not in places:
                        points.Select(point);places[point]=tuple(points.Pos())
                    corners.append(point)
                faces.append((corners,strand_tag(tags,lx.symbol.i_POLYTAG_MATERIAL)));bald.append(hidden())
            if all(bald):continue
            # The surface's normal at each point: its faces' normals together, so fur on a round thing stands out all round.
            normals={}
            for corners,_ in faces:
                x=y=z=0.0
                for k,point in enumerate(corners):
                    a,b=places[point],places[corners[(k+1)%len(corners)]]
                    x+=(a[1]-b[1])*(a[2]+b[2]);y+=(a[2]-b[2])*(a[0]+b[0]);z+=(a[0]-b[0])*(a[1]+b[1])
                for point in corners:
                    held=normals.get(point,(0.0,0.0,0.0));normals[point]=(held[0]+x,held[1]+y,held[2]+z)
            for point,(x,y,z) in normals.items():
                size=math.sqrt(x*x+y*y+z*z) or 1.0;normals[point]=(x/size,y/size,z/size)
            # (No fur grows on a hidden polygon; it still turns the normals beside it.)
            faces=[face for face,out in zip(faces,bald) if not out]
            triangles=[(places[c[0]],places[c[k]],places[c[k+1]],normals[c[0]],normals[c[k]],normals[c[k+1]]) for c,_ in faces for k in range(1,len(c)-1)]
            # Each fibre takes the material of the polygon it stands on.
            worn=[tag for c,tag in faces for k in range(1,len(c)-1)]
            # The weight maps the Fur material names, which vary the fur across the surface: a point with no weight has none.
            varied={}
            for key,what in fur.WEIGHTS.items():
                try:named=read(key)
                except Exception:named=''
                if not named:continue
                try:
                    maps=lx.object.MeshMap(mesh.MeshMapAccessor());maps.SelectByName(lx.symbol.i_VMAP_WEIGHT,named);map_id=maps.ID()
                    storage=lx.object.storage('f',1);weights={}
                    for point in places:
                        points.Select(point)
                        weights[point]=float(storage.get()[0]) if points.MapEvaluate(map_id,storage) else 0.0
                except (LookupError,RuntimeError,TypeError):
                    warnings.append('Fur on %s: the weight map %s that its %s follows was not found, and is left out.'%(item.name,named,what));continue
                varied[what]=[(weights[c[0]],weights[c[k]],weights[c[k+1]]) for c,_ in faces for k in range(1,len(c)-1)]
            # Its vector map (Vector VMap, Modo's VECT kind): each fibre grows along the vector at its root, as long as it is,
            # and none where it is nothing (tools/probe_cl_fur_maps.py). A point without a value has none.
            try:named=read('vectorMap')
            except Exception:named=''
            if named:
                try:
                    maps=lx.object.MeshMap(mesh.MeshMapAccessor());maps.SelectByName(lx.symbol.i_VMAP_VECTOR,named);map_id=maps.ID()
                    storage=lx.object.storage('f',3);vectors={}
                    for point in places:
                        points.Select(point)
                        vectors[point]=tuple(float(v) for v in storage.get()) if points.MapEvaluate(map_id,storage) else (0.0,0.0,0.0)
                    varied['vector']=[(vectors[c[0]],vectors[c[k]],vectors[c[k+1]]) for c,_ in faces for k in range(1,len(c)-1)]
                except (LookupError,RuntimeError,TypeError):
                    warnings.append('Fur on %s: the vector map %s it follows was not found, and is left out.'%(item.name,named))
            # Its guides, where it follows them: none found, it grows as if it did not, and says so.
            guides=fur_guides(scene,item,mesh,polygons,points,layer,wanted)
        if str(channel(layer,'guides','none') or 'none')!='none' and not guides:
            warnings.append("Fur on %s follows guides, but none were found: guides are curves wearing the fur's material on the mesh "
                            '(Use Guides from Base Surface), or the curves of the guide Item.'%item.name)
        left=fur.unread(read)
        if left:warnings.append('Fur on %s is grown without %s, which the plugin does not read from a Fur material.'%(item.name,', '.join(left)))
        alone={'fur_only':wanted} if channel(layer,'furOnly',0) else {}
        # Where the runtime can grow fur itself and read it from a file, every fibre Modo would grow is grown, and
        # none of them passes through here: the entry names the file.
        from . import fur_native
        runtime=fur_runtime()
        grown=None
        if runtime is not None:
            tags=sorted(set(worn));numbers={tag:index for index,tag in enumerate(tags)}
            # As much fur as this machine's memory renders: the memory free, less what the fur grown so far for the
            # same scene takes (FUR_SPENT, kept by the scene's list of notices).
            if FUR_SPENT[0] is not warnings:FUR_SPENT[:]=[warnings,0]
            grown=fur_native.grow(triangles,fur.settings(read),varied,[numbers[tag] for tag in worn],0,runtime,guides,
                                  points=fur_native.budget(spent=FUR_SPENT[1]))
        if grown is not None:
            FUR_SPENT[1]+=grown['points']
            if grown['capped']:
                warnings.append("Fur on %s: Modo would grow %s fibres; %s are grown, the most this computer's memory renders. It is thinner fur than Modo's."
                                %(item.name,format(grown['wanted'],','),format(grown['grown'],',')))
            for number,(path,fibres,points) in sorted(grown['files'].items()):
                made.append(dict(kind='curves',identity=item.id+'|fur|'+layer.id+'|curves|'+tags[number],source_item=item.id,name=item.name,
                                 vertices=[],counts=[],radius=grown['root'],curve_type=0,material=tags[number],matrix=world_matrix(item),
                                 fur_file=str(path),fur_fibres=fibres,fur_points=points,**alone))
            continue
        strands,root,tip,asked,stands,widths=fur.kept(triangles,fur.settings(read),varied,guides)
        if asked>fur.MOST:
            warnings.append('Fur on %s: Modo would grow %s fibres; %s are grown, the most this runtime grows. It is thinner fur than Modo\'s.'%(item.name,format(asked,','),format(len(strands),',')))
        if not strands:continue
        shape=dict(root=root,tip=tip,envelope=1.0,samples=8,uv=True,round=False,basis=0)
        # Each fibre's width, where a width map varies it: its radii scaled by the map's weight at its root.
        if 'width' in varied:shape['scales']=widths
        kept=(item.id+'|fur|'+layer.id,item.name,root,tip,wanted,tuple(world_matrix(item)))
        held=BATCHED.get(kept)
        if held is None or held[0] is not strands:
            if len(BATCHED)>=8:BATCHED.pop(next(iter(BATCHED)))
            held=BATCHED[kept]=(strands,batches(item.id+'|fur|'+layer.id,item.name,[(strand,worn[at],None) for strand,at in zip(strands,stands)],shape,'',world_matrix(item)))
        # The fur is its mesh's, for what lights it and what it is called. Where the Fur material asks for the
        # surface it grows from to be left out (Remove Base Surface), the entry says of which material's polygons.
        made+=[dict(entry,source_item=item.id,**alone) for entry in held[1]]
    return made


def without_fur_bases(meshes,extras,warnings):
    """meshes without the surfaces that fur marked Remove Base Surface grows from: Modo renders the fur and not the
    surface under it. A mesh is left out where all of it wears that Fur material's group; where only some of its
    polygons do, it is kept whole and that is said."""
    bare={}
    for entry in extras or []:
        if 'fur_only' in entry:bare.setdefault(entry.get('source_item'),set()).add(entry['fur_only'])
    if not bare:return meshes
    from . import face_tags
    kept=[];said=set()
    for mesh in meshes:
        source=str(mesh.get('identity','')).split('|')[0]
        tags=bare.get(source)
        if tags is None:kept.append(mesh);continue
        worn=face_tags.worn(mesh)
        if '' in tags or worn<=tags:continue
        kept.append(mesh)
        if worn&tags and source not in said:
            said.add(source)
            warnings.append('Fur on %s: its base surface is kept, since only part of the mesh wears the Fur material.'%mesh.get('name',source))
    return kept


def owner(entry):
    """The item an entry of the extra geometry is of."""
    return str(entry.get('source_item') or str(entry.get('identity','')).split('|')[0])


class Kept:
    """What the reading before had of curves, points and fur, by the item each is of (entries), and what it said of each of these (told), for
    an edit's reading: all of it but the items edited, made or taken away, and those whose own hang on one of them, stays (again: these alone
    are read). Up to 2026-12-31 a scene that had any was read whole for a cube added to it, a second for a car and ten for a heavy one."""

    def __init__(self,entries,told,again):
        self.entries={};self.told=told or {};self.again=set(again)
        for entry in entries or ():
            # (A file's, attached to an item, is attached anew: attach.)
            if not entry.get('_external_asset'):self.entries.setdefault(owner(entry),[]).append(entry)

    @classmethod
    def beside(cls,scene,changed,before):
        """Of the reading before, where these items are other ones now; None where it does not say what it said of each."""
        if before.get('_extras_told') is None:return None
        kept=cls(before.get('extra_geometry'),before['_extras_told'],changed)
        # (Render Curve as Polygons' tubes are among the meshes, as wide as so many pixels too.)
        kept.again|=hanging(scene,set(changed),kept.entries)|{owner(mesh) for mesh in before.get('meshes') or () if mesh.get('screen_radius')}
        return kept

    def of(self,item):
        """An item's entries, each a record of its own as a reading makes it, and what was said of them."""
        return [dict(entry) for entry in self.entries.get(item,())],list(self.told.get(item,()))


def hanging(scene,changed,entries):
    """Of the items that have curves or fur (entries, by item), those whose are other ones where the items changed are: hair grown on one of
    them, the fur of a material that follows the curves of one. And curves as wide as so many pixels, which hang on where the camera stands."""
    from . import options,properties
    from .host import channel
    found={item for item,those in entries.items() if any(entry.get('screen_radius') for entry in those)}
    if not changed:return found
    for identity in set(entries)-changed-found:
        try:values=options.object_values(properties.read(scene.item(identity)))
        except LookupError:continue
        if not values['override'] or not values['hair'] or not values['hair_scalp']:continue
        scalp=str(values['hair_scalp'])
        try:scalp=scene.item(scalp).id
        except LookupError:pass
        if scalp in changed:found.add(identity)
    furred={item for item,those in entries.items() if any('|fur|' in str(entry.get('identity','')) for entry in those)}-changed
    for layer in scene.items('furMaterial') if furred else ():
        if str(channel(layer,'guides','none') or 'none')=='none' or channel(layer,'guideSurf',1):continue
        if changed&{source.id for source in layer.itemGraph('shadeLoc').forward()}:return found|furred
    return found


def furs(scene,warnings,meshes,kept=None,told=None):
    """The fur of every mesh that wears a Fur material, for a scene whose surfaces Modo itself worked out (it does
    so where a material group is tied to an item): Modo hands over the surfaces and not the fibres. A mesh that
    comes out of that in one material of its own has its fur in it, which is how the fur of an item's own group is
    coloured. kept, told: as collect has them."""
    import lx,modo
    from .host import render_visible
    # No Fur material in the scene, no fur: not a mesh of it need be asked for its polygons.
    try:
        if not list(scene.items('furMaterial')):return []
    except (LookupError,RuntimeError,TypeError):return []
    worn={}
    for mesh in meshes:worn.setdefault(mesh.get('source_item') or str(mesh.get('identity','')).split('|')[0],set()).add(mesh.get('material',''))
    # How many items wear each material, counted once: each item's union of all the others' was 335 x 335 identities
    # asked of Modo for a car's every reading (0.35 s), for a fur it did not have.
    wearers={}
    for used in worn.values():
        for material in used:wearers[material]=wearers.get(material,0)+1
    made=[]
    for item in scene.items('mesh',superType=False):
        if kept is not None and item.id not in kept.again:
            entries,said=kept.of(item.id);warnings.extend(said)
            # (In the material its polygons are tagged with, as it was read: which of them are the item's own is asked below, of all of the scene.)
            entries=[dict(entry,material=str(entry['identity']).rsplit('|curves|',1)[-1]) for entry in entries if '|fur|' in str(entry.get('identity',''))]
        elif render_visible(item):
            mesh=modo.meshgeometry.MeshProvider.meshFromMeshChannel(item._item,'deformed')
            polygons=lx.object.Polygon(mesh.PolygonAccessor());points=lx.object.Point(mesh.PointAccessor())
            before=len(warnings);entries=fur_entries(scene,item,mesh,polygons,points,warnings);said=warnings[before:]
        else:continue
        if told is not None and said:told.setdefault(item.id,[]).extend(said)
        if not entries:continue
        # Its own: the materials no other item is in. Modo names them itself here, not after the polygons' tags.
        own=worn.get(item.id,set())
        alone={material for material in own if wearers.get(material,0)==1} or own
        for entry in entries:
            if len(alone)==1:entry['material']=next(iter(alone))
            made.append(entry)
    return made


# A mesh of more polygons than this is asked of the native reader before its polygons are walked for curves (collect).
WALK_LIMIT=20000


def collect(scene,warnings,controls,tubes=None,kept=None,told=None):
    """The curves, loose points and fur of the scene's meshes. tubes: the reading's meshes, which Render Curve as Polygons' are added to. kept
    (Kept): the items it does not name to be read again have theirs from the reading before. told: is given what is said of each item's."""
    from .host import render_visible
    objects=controls.get('objects',{});result=[]
    for item in scene.items('mesh',superType=False):
        # (One hidden or shown since is among those read again.)
        if kept is not None and item.id not in kept.again:found,said=kept.of(item.id);warnings.extend(said)
        elif render_visible(item):before=len(warnings);found=_of_mesh(scene,item,warnings,objects.get(item.id,{}),tubes);said=warnings[before:]
        else:continue
        if told is not None and said:told.setdefault(item.id,[]).extend(said)
        result+=found
    return result


def regrown(scene,reading,items):
    """A reading's curves, points and fur, and what was said of each item's, with those of these items anew, as Modo now has their meshes: of a joint
    pulled the preview has only the skin's new points, and turns the strands with it (pose_steps.grown)."""
    had,told=reading.get('extra_geometry') or [],reading.get('_extras_told')
    if told is None or not any(owner(entry) in items for entry in had):return had,told
    from . import properties
    said={}
    return collect(scene,[],properties.scene_settings().get('production',{}),kept=Kept(had,told,items),told=said),said


def _of_mesh(scene,item,warnings,settings,tubes):
    """One mesh item's (collect)."""
    import lx,modo,lxu.utils
    from .host import world_matrix,first_map
    result=[]
    mesh=modo.meshgeometry.MeshProvider.meshFromMeshChannel(item._item,'deformed')
    polygons=lx.object.Polygon(mesh.PolygonAccessor());points=lx.object.Point(mesh.PointAccessor())
    from .host import polygon_hidden
    splines=lines=0;point_ids=set();hidden=polygon_hidden(polygons,lx.object.StringTag(polygons))
    # A heavy mesh the scene reader has just found to hold only surface polygons has no curves or loose points to look for.
    from . import mesh_reader
    known=mesh_reader.SURFACES_ONLY.get(item.id)==(mesh.PolygonCount(),mesh.PointCount())
    alone=None if known else mesh_reader.faces_alone(mesh)
    if alone:mesh_reader.SURFACES_ONLY[item.id]=(mesh.PolygonCount(),mesh.PointCount());known=True
    if not known and alone is None and mesh.PolygonCount()>WALK_LIMIT:
        # Not read yet (a reading of Modo's evaluated geometry reads no mesh itself): the native reader says in one go
        # whether a heavy mesh has any line or curve polygons, before a walk over each of them in Python.
        whole=mesh_reader.read(mesh)
        if whole is not None and not whole.lines and not whole.small:
            mesh_reader.SURFACES_ONLY[item.id]=(mesh.PolygonCount(),mesh.PointCount());known=True
    for i in range(0 if known else mesh.PolygonCount()):
        polygons.SelectByIndex(i);kind=lxu.utils.decodeID4(polygons.Type())
        if kind in ('CURV','BEZR','BSPL','LINE','OPNT') and hidden():continue
        splines+=kind in ('CURV','BEZR','BSPL');lines+=kind=='LINE'
        if kind=='OPNT':point_ids.update(int(polygons.VertexByIndex(v)) for v in range(polygons.VertexCount()))
    shape=curve_shape(item,settings)
    if (splines or lines) and shape is not None:
        id_tag=settings.get('strand_id_tag','')
        if id_tag and (len(id_tag)!=4 or not id_tag.isascii()):raise ValueError('Strand ID tag must contain four characters')
        try:
            strands=polylines(mesh,polygons,points,id_tag,item)
            # The line polygons' own point lists, which the splines' reading keeps (sampled): Curve Start and End keep
            # whole segments of these (span).
            lines_read={id(strand) for strand,_,_ in strands}
            if splines:strands=sampled(mesh,polygons,shape['samples'],id_tag,item,strands,shape.get('refine'))
        except (LookupError,RuntimeError,TypeError,AttributeError) as exc:
            raise ValueError('Cannot read evaluated curves for '+item.name+': '+str(exc))
        if shape.get('span'):
            cut=lambda strand:span(strand,*shape['span'],line=id(strand) in lines_read,polygons=bool(shape.get('polygons')))
            strands=[(kept,tag,stable) for kept,tag,stable in ((cut(strand),tag,stable) for strand,tag,stable in strands) if kept]
        if shape.get('pixels') is not None or shape.get('gradient') is not None:
            shape=dict(shape,width_at=widths(scene,item,shape,warnings))
        if shape.get('polygons'):
            # Render Curve as Polygons: Modo's own tubes, as meshes (tubes: the reading's meshes, read as written). Read
            # as Modo evaluates the scene, its render cache gives them already (tools/probe_cl_curve_polygons.py), and
            # the curves were there twice: nothing more is made of them here then.
            if tubes is not None:tubes.extend(tube_meshes(item,strands,shape,world_matrix(item)))
            return result
        if shape.get('hair'):
            # A cluster left at no width is sized from its guides, a sixth of their length across; and no strand is so
            # thick that the strands of a cluster run into one another, which is what made a lock look like one rod.
            growing=dict(shape['hair'])
            if growing['width']<=0:
                lengths=[sum(math.dist(a,b) for a,b in zip(points,points[1:])) for points,_,_ in strands if len(points)>1]
                growing['width']=1000.0*(sum(lengths)/len(lengths) if lengths else 0.06)/6.0
            strands=grown(scene,item,strands,growing,warnings)
            apart=growing['width']/1000.0/(12.0*math.sqrt(max(1,growing['count'])))
            shape=dict(shape,root=min(shape['root'],apart),tip=min(shape['tip'],apart))
        if shape.get('hair'):
            # Hair that grew as it did before is the geometry it was before: the same lists, not new ones alike.
            kept=(item.id,item.name,tuple(sorted((k,v) for k,v in shape.items() if k!='hair')),settings.get('material',''),tuple(world_matrix(item)))
            held=BATCHED.get(kept)
            if held is None or held[0] is not strands:
                if len(BATCHED)>=8:BATCHED.pop(next(iter(BATCHED)))
                held=BATCHED[kept]=(strands,batches(item.id,item.name,strands,shape,settings.get('material',''),world_matrix(item)))
            made=[dict(entry) for entry in held[1]]
        else:
            made=batches(item.id,item.name,strands,shape,settings.get('material',''),world_matrix(item))
        from . import primitive_attributes
        carried=primitive_attributes.read(item)
        for entry in made:
            if carried:entry['attributes']=carried
        result+=made
    try:result+=fur_entries(scene,item,mesh,polygons,points,warnings)
    except (LookupError,RuntimeError,TypeError,AttributeError,ValueError) as exc:warnings.append('Fur on %s could not be read: %s'%(item.name,exc))
    if not mesh.PolygonCount() or point_ids or settings.get('points'):
        vertices=[];stable=[];id_name=settings.get('point_id_map','')
        id_map=first_map(mesh,lx.symbol.i_VMAP_WEIGHT,id_name) if id_name else None
        if id_name and id_map is None:raise ValueError('Missing point ID weight map: '+id_name)
        storage=lx.object.storage();storage.setType('f');storage.setSize(1)
        for i in range(mesh.PointCount()):
            points.SelectByIndex(i)
            if settings.get('points') or not mesh.PolygonCount() or int(points.ID()) in point_ids:
                vertices.append(list(points.Pos()))
                if id_map is not None:
                    if not points.MapValue(id_map,storage):raise ValueError('Point has no persistent ID value: '+item.name)
                    raw=storage.get();value=raw[0] if isinstance(raw,(list,tuple)) else raw
                    if not math.isfinite(value) or int(value)!=value or abs(value)>16777216:raise ValueError('Point IDs must be exact float integers within +/-16777216')
                    stable.append(int(value))
        if vertices:result.append(dict(kind='points',identity=item.id+'|points',source_item=item.id,name=item.name,vertices=vertices,radius=float(settings.get('radius',.001)),material=settings.get('material',''),matrix=world_matrix(item)))
        if vertices and id_map is not None:
            if len(set(stable))!=len(stable):raise ValueError('Duplicate point IDs: '+item.name)
            result[-1]['ids']=stable
    return result

# Alembic meshes read this session, by file, its state and the time of the sample read.
ALEMBIC={}


def alembic_meshes(path,seconds,runtime=None):
    """An Alembic file's meshes at a time (the sample at or before it), as native-port/modo_abc_reader.cpp --meshes reads
    them: each a dict of its name, its world matrix (sixteen numbers, rows), its sample's time and its first and last,
    its points, its velocities (units a second; none where the file has none) and its faces, each turned to Modo's
    winding. Read again only for another sample of the file."""
    import struct,subprocess,tempfile,os
    from array import array
    from . import native
    source=Path(path)
    stat=source.stat()
    runtime=Path(runtime or native.default_runtime())  # (a string where the runtime is named)
    tool=runtime/'modo_abc_reader.exe'
    if not tool.is_file():raise OSError('this runtime has no Alembic reader (modo_abc_reader.exe)')
    handle,staged=tempfile.mkstemp(suffix='.mab2');os.close(handle)
    try:
        done=subprocess.run([str(tool),'--meshes',str(source),repr(float(seconds)),staged],env=native.environment(runtime),
                            stdout=subprocess.PIPE,stderr=subprocess.STDOUT,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0),timeout=600)
        if done.returncode:raise ValueError(done.stdout.decode(errors='replace').strip()[-300:] or 'the Alembic file could not be read')
        data=Path(staged).read_bytes()
    finally:
        try:os.remove(staged)
        except OSError:pass
    if data[:4]!=b'MAB2':raise ValueError('the Alembic reader gave nothing it can use')
    at=4;count=struct.unpack_from('<I',data,at)[0];at+=4
    found=[]
    for _ in range(count):
        length=struct.unpack_from('<I',data,at)[0];at+=4
        name=data[at:at+length].decode('utf-8','replace');at+=length
        matrix=list(struct.unpack_from('<16f',data,at));at+=64
        sample,first,last=struct.unpack_from('<3f',data,at);at+=12
        points,faces,indices,moving=struct.unpack_from('<4I',data,at);at+=16
        def floats(n):
            nonlocal at
            values=array('f');values.frombytes(data[at:at+4*n]);at+=4*n;return values
        def ints(n):
            nonlocal at
            values=array('i');values.frombytes(data[at:at+4*n]);at+=4*n;return values
        p=floats(3*points);v=floats(3*points) if moving else None
        counts=ints(faces);corners=ints(indices)
        vertices=[[p[3*i],p[3*i+1],p[3*i+2]] for i in range(points)]
        velocities=[[v[3*i],v[3*i+1],v[3*i+2]] for i in range(points)] if v is not None else []
        polygons=[];k=0
        for n in counts:
            polygons.append(list(corners[k:k+n]));k+=n
        found.append(dict(name=name,matrix=matrix,sample=sample,first=first,last=last,vertices=vertices,velocities=velocities,faces=polygons))
    return found


def alembic_scene_meshes(path,seconds,owner,identity,name,material,runtime=None):
    """The kit's meshes for an Alembic file at a time, placed by the object it hangs on (owner: its world matrix):
    none outside the file's samples. Kept by file and sample: a shutter's ends often read the same one."""
    def product(a,b):
        return [sum(a[4*r+k]*b[4*k+c] for k in range(4)) for r in range(4) for c in range(4)]
    read=alembic_meshes_cached(path,seconds,runtime)
    made=[]
    for held in read:
        if not held['first']-1e-6<=seconds<=held['last']+1e-6:continue  # not yet there, or gone
        made.append(dict(name=name+' '+held['name'],identity=identity+'|abc|'+held['name'],vertices=held['vertices'],faces=held['faces'],
                         matrix=product(held['matrix'],owner),material=material or '',normals=[],uvs=[],subdivision=False,
                         subdivision_level=1,smooth=True,visibility=[True]*6,velocities=held['velocities'],_alembic=True))
    return made


def attach(scene,settings):
    # Controls refer to stable item IDs. File geometry can be attached to a locator.
    from .host import world_matrix
    import modo,lx
    # Modo's time only where the scene names no frame: a default given to get() is worked out whatever the scene holds,
    # and outside Modo (the wiring test, a command-line export) there is no Modo to ask.
    frame=scene['frame'] if 'frame' in scene else round(lx.service.Selection().GetTime()*float(modo.Scene().fps))
    if '_external_motion_settings' in scene:
        if scene['_external_motion_settings']!=settings:raise ValueError('Geometry asset settings changed after shutter capture; capture the frame again')
        return
    values=[value for value in scene.get('extra_geometry',[]) if not value.get('_external_asset')]
    meshes=[mesh for mesh in scene.get('meshes',[]) if not mesh.get('_alembic')]
    for identity,entry in settings.get('objects',{}).items():
        path=entry.get('geometry_file','')
        if not path:continue
        path=Path(asset_frame(path,frame)).expanduser().resolve()
        if not path.is_file():raise ValueError('Missing geometry asset: '+str(path))
        try:item=modo.Scene().item(identity)
        except LookupError:raise ValueError('Geometry asset owner no longer exists: '+identity)
        transform=scene.get('asset_owners',{}).get(identity,{'matrix':world_matrix(item)})
        if path.suffix.lower()=='.abc':
            # Its meshes at the frame's time, the kit's own (Modo's loader does not play one whose faces change).
            fps=float((scene['fps'] if 'fps' in scene else modo.Scene().fps))
            meshes.extend(alembic_scene_meshes(path,float(frame)/fps,transform['matrix'],identity,item.name,entry.get('material','')))
            continue
        if path.suffix.lower()=='.vdb':
            value=dict(entry,kind='vdb',file=str(path),identity=identity+'|vdb',source_item=identity,name=item.name,**transform)
        else:
            data=json.loads(path.read_text(encoding='utf-8'))
            if data.get('kind') not in ('curves','points'):raise ValueError('Geometry JSON needs kind curves or points')
            value=dict(data,identity=identity+'|external',source_item=identity,name=item.name,**transform,file=str(path),material=entry.get('material') or data.get('material',''))
        value['_external_asset']=True
        if value['kind'] in ('curves','points') and 'ids' in value:
            from .geometry_ids import align
            align(value,value)
        values.append(value)
    scene['extra_geometry']=values
    scene['meshes']=imported_alembic(meshes,frame,float((scene['fps'] if 'fps' in scene else modo.Scene().fps)),scene.setdefault('warnings',[]))


def alembic_path(text):
    """An Alembic File item's filePath as a path: Modo writes 'C:Users/...', its drive without the slash after it."""
    import re
    text=str(text or '').strip()
    if re.match(r'^[A-Za-z]:[^/\\]',text):text=text[:2]+'/'+text[2:]
    return Path(text)


def alembic_seconds(seconds,mode,offset,speed,first,last):
    """The file's time for the scene's, as Modo's Alembic streaming plays it: started at the offset, at the speed; looped
    or bounced within the file's samples where its mode says so, else as it comes (none outside the samples)."""
    at=float(offset)+float(seconds)*float(speed)
    span=float(last)-float(first)
    mode=str(mode or '').lower()
    if span>0 and 'loop' in mode:
        at=float(first)+(at-float(first))%span
    elif span>0 and ('pong' in mode or 'bounce' in mode):
        k=(at-float(first))%(2*span)
        at=float(first)+(k if k<=span else 2*span-k)
    return at


def alembic_match(name,read):
    """Of an Alembic file's meshes, the one Modo's mesh item of this name streams: the file's one mesh, or the one whose
    path has the name among its parts ('xf' for /xf/StormMesh), or 'parent: mesh' as a static import names them."""
    if len(read)==1:return read[0]
    found=[held for held in read if name in held['name'].strip('/').split('/') or
           name.replace(': ','/') in held['name'] or name==held['name']]
    return found[0] if len(found)==1 else None


def imported_alembic(meshes,frame,fps,warnings=None):
    """Meshes Modo's own Alembic import streams, read again from the file by the kit (alembic_scene_meshes): File > Import
    makes either an Alembic Mesh item (Alembic Streaming Meshes) or a mesh item with an Alembic streaming deformer, each
    beside the Alembic File item that names the file. Modo hands the render cache a mesh of fixed size stretched to the
    file's, without the file's velocities, so a fluid mesh's changing faces could not be blurred (a tester's Mesher.abc,
    2026-11-08). Their material, visibility and flags are kept; a mesh the kit cannot read from its file is left as Modo
    gives it, with a notice why (warnings). Switched off in Preferences (native.alembic_import)."""
    from . import native
    if not native.alembic_import():return meshes
    import modo
    from .host import world_matrix
    # Outside Modo (the wiring test, a scene made from a saved capture) there is no import to read: the meshes as given.
    if not hasattr(modo,'Scene'):return meshes
    document=modo.Scene()
    notices=warnings if warnings is not None else []
    def notice(text):
        if text not in notices:notices.append(text)
    # What streams a mesh, and the items its timing is read from, first found first: an Alembic Mesh item's own, then its
    # file's; a deformer's own.
    streamed=[]
    for kind in ('AlembicMesh','ABCStreamingDeformer'):
        try:found=list(document.items(kind))
        except Exception:found=[]
        for source in found:
            try:
                if kind=='AlembicMesh':streamed.append((source,[source]))
                elif int(source.channel('enable').get()):
                    streamed.extend((item,[source]) for item in source.itemGraph('deformers').forward() if item.type=='mesh')
            except Exception:continue
    if not streamed:return meshes
    replaced={}
    for item,timing in streamed:
        files=[sibling for sibling in (item.parent.children() if item.parent else document.items('AlembicFile')) if sibling.type=='AlembicFile']
        if len(files)!=1:
            notice('%s comes from an Alembic file the kit cannot tell (%s beside it); it renders as Modo gives it.'%(item.name,'no Alembic File item' if not files else 'several Alembic File items'))
            continue
        path=alembic_path(files[0].channel('filePath').get())
        if not path.is_file():
            notice('%s: its Alembic file %s is not there; it renders as Modo gives it.'%(item.name,path))
            continue
        timing=timing+[files[0]]
        def value(name,default):
            for held in timing:
                try:return held.channel(name).get()
                except Exception:continue
            return default
        try:offset,speed=float(value('timeOffset',0.0)),float(value('timeSpeed',1.0))
        except (TypeError,ValueError):offset,speed=0.0,1.0
        replaced[item.id]=(item,path,value('timeMode',''),offset,speed)
    if not replaced:return meshes
    kept=[];made={}
    scalar=(bool,int,float,str)
    for mesh in meshes:
        owner=str(mesh.get('identity','')).split('|')[0]
        if owner not in replaced or mesh.get('_alembic'):
            kept.append(mesh);continue
        if owner in made:continue  # Modo's mesh in further material parts: the file's mesh is one, under the first's material
        item,path,mode,offset,speed=replaced[owner]
        try:
            # Read at the time as it plays straight on: which mesh is Modo's, and its samples' span to loop within.
            plain=float(offset)+float(frame)/fps*float(speed)
            held=alembic_match(item.name,alembic_meshes_cached(path,plain))
            if held is None:
                notice('%s: the kit cannot tell which mesh of %s it is; it renders as Modo gives it.'%(item.name,path.name))
                kept.append(mesh);continue
            seconds=alembic_seconds(float(frame)/fps,mode,offset,speed,held['first'],held['last'])
            found=[m for m in alembic_scene_meshes(path,seconds,world_matrix(item),owner,item.name,mesh.get('material',''))
                   if m['identity'].endswith('|abc|'+held['name'])]
        except (OSError,ValueError) as problem:
            notice('%s: its Alembic file could not be read (%s); it renders as Modo gives it.'%(item.name,problem))
            kept.append(mesh);continue
        flags={k:v for k,v in mesh.items() if isinstance(v,scalar) and k not in ('identity','name','material','subdivision','subdivision_level','smooth')}
        if mesh.get('visibility') is not None:flags['visibility']=list(mesh['visibility'])
        if isinstance(mesh.get('geometry_settings'),dict):flags['geometry_settings']=dict(mesh['geometry_settings'])
        made[owner]=[dict(m,**flags) for m in found]
        kept.extend(made[owner])
    return kept


def alembic_meshes_cached(path,seconds,runtime=None):
    """alembic_meshes kept by file and sample time: a shutter's ends often read the same one."""
    source=Path(path);stat=source.stat()
    key=(str(source.resolve()),stat.st_size,stat.st_mtime_ns,round(float(seconds),6))
    read=ALEMBIC.get(key)
    if read is None:
        if len(ALEMBIC)>8:ALEMBIC.clear()
        read=ALEMBIC[key]=alembic_meshes(source,seconds,runtime)
    return read

# Hair glints' numbers for each strand, by how many strands there are (each strand's is its place's).
SCATTER={}


def emit(scene,materials,lines,crypto=False):
    from .lighting import owner
    from .working_space import color as working_color
    for index,entry in enumerate(scene.get('extra_geometry',[])):
        path='/modo/extra/'+entry['identity'];kind=entry['kind'];tag=entry.get('material','');tag=tag if tag in materials else ''
        attrs={'node_xform':node_matrix(entry)}
        # The long lists of strands and points: lines of their own, in the binary file beside the scene where it is
        # written (rdla._heavy_line), as a mesh's are; written as text on the object's one line, each was formatted again
        # at every write.
        heavy=[]
        if kind=='vdb':
            shader='VdbVolume(%s)'%string(path+'/volume');gain=max(0,float(entry.get('density',1)));emission=max(0,float(entry.get('emission',1)));anisotropy=float(entry.get('anisotropy',0))
            if not -1<=anisotropy<=1:raise ValueError('Volume anisotropy must be between -1 and 1')
            lines.append('%s { ["opacity_gain_mult"] = Rgb(%s,%s,%s), ["color_mult"] = %s, ["incandescence_gain_mult"] = Rgb(%s,%s,%s), ["anisotropy"] = %s }'%(shader,number(gain),number(gain),number(gain),vector(working_color(entry.get('volume_color',[1,1,1])),'Rgb'),number(emission),number(emission),number(emission),number(anisotropy)))
            attrs.update(model=string(entry['file']),density_grid=string(entry.get('density_grid','density')),emission_grid=string(entry.get('emission_grid','')),velocity_grid=string(entry.get('velocity_grid','')),velocity_scale=number(entry.get('velocity_scale',1)))
            constructor='VdbGeometry'
        elif entry.get('fur_file'):
            # Fur the runtime grew into a file: MoonRay reads its fibres from there.
            constructor='ModoFurGeometry';attrs['file']=string(str(entry['fur_file']).replace('\\','/'))
            if entry.get('round'):attrs['curves_subtype']='1'
        else:
            vertices=entry['vertices'];radii=entry.get('radii',[entry.get('radius',.001)])
            if not vertices:continue
            if not isinstance(radii,list):raise ValueError('Geometry radii must be an array')
            from .serialization import small
            # Looked over once for as long as it is the same list.
            if not small('radii-checked',radii,lambda:not any(not math.isfinite(float(r)) or r<0 for r in radii) and any(r>0 for r in radii)):
                raise ValueError('Curve/point radii must be nonnegative with at least one positive radius')
            if kind=='points' and len(radii)==1:radii=radii*len(vertices)
            counts=entry.get('counts',[])
            allowed={1,len(vertices),len(counts)} if kind=='curves' else {len(vertices)}
            if len(radii) not in allowed:raise ValueError('Radius count does not match geometry')
            constructor='RdlPointGeometry' if kind!='curves' else 'RdlCurveGeometry'
            from .rdla import _heavy_line
            heavy+=_heavy_line(path,'vertex_list_0','vec3',vertices,lambda:written('points',vertices,lambda:vectors(vertices)),constructor)
            heavy+=_heavy_line(path,'radius_list','floats',radii,lambda:written('radii',radii,lambda:'{'+', '.join(map('%.12g'.__mod__,radii))+'}'),constructor)
            for key,target in (('vertices_close','vertex_list_1'),('velocities','velocity_list_0')):
                if key in entry:
                    if len(entry[key])!=len(vertices):raise ValueError('Motion data does not match geometry vertices')
                    moving=entry[key]
                    heavy+=_heavy_line(path,target,'vec3',moving,lambda moving=moving:vectors(moving),constructor)
            if kind=='curves':
                curve_type=int(entry.get('curve_type',0))
                if not small('counts-checked:%d:%d'%(curve_type,len(vertices)),counts,lambda:sum(counts)==len(vertices) and not any(type(c)!=int or c<(2 if curve_type==0 else 4) or (curve_type==1 and (c-1)%3) for c in counts)) or curve_type not in (0,1,2):
                    raise ValueError('Invalid curve counts or interpolation')
                attrs.update(curves_vertex_count=written('counts',counts,lambda:array(str(c) for c in counts)),curve_type=str(curve_type))
                # MoonRay's own default is a ribbon that faces the view.
                if entry.get('round'):attrs['curves_subtype']='1'
                if entry.get('uvs'):
                    if len(entry['uvs']) not in (len(counts),len(vertices)):raise ValueError('Curve UVs must have one entry per strand or per point')
                    uvs=entry['uvs']
                    heavy+=_heavy_line(path,'uv_list','vec2',uvs,lambda:written('uvs',uvs,lambda:vectors(uvs,'Vec2')),constructor)
        if 'visibility' in entry:
            camera,indirect,reflection,refraction,subsurface,shadow=entry['visibility']
            for key,value in [('visible_in_camera',camera),('visible_shadow',shadow),('visible_diffuse_reflection',indirect),('visible_diffuse_transmission',indirect),('visible_glossy_reflection',reflection),('visible_mirror_reflection',reflection),('visible_glossy_transmission',refraction),('visible_mirror_transmission',refraction)]:attrs[key]='true' if value else 'false'
        carried=[]
        from .cryptomatte import userdata_set,volumes
        if crypto and (kind!='vdb' or volumes()):
            carried=list(userdata_set(entry,lines,scene))
        if entry.get('attributes') and kind=='curves':
            from . import primitive_attributes
            carried+=primitive_attributes.emit(path+'/attribute',[entry['attributes']],lines)
        if kind=='curves' and not entry.get('fur_file'):
            # MoonRay's hair glints turn with a number that is each strand's own, which it reads from the strands as
            # scatter_tag; without it a hair material with glints renders as an error.
            held=materials.get(tag) or {};held=(held.get('material_stack') or [held])[-1]
            if held.get('native_shader')=='HairMaterial_v3' and (held.get('native_parameters') or {}).get('show_hair_glint'):
                from .moonlightipr_curves import chance
                # Each strand's number, kept for as many strands as there are.
                scatter=SCATTER.get(len(counts))
                if scatter is None:
                    if len(SCATTER)>=16:SCATTER.clear()
                    scatter=SCATTER[len(counts)]=', '.join('%.6f'%chance(i) for i in range(len(counts)))
                lines+=['UserData(%s) {'%string(path+'/scatter'),'  ["float_key"] = "scatter_tag",','  ["float_values_0"] = {%s},'%scatter,'}']
                carried.append('UserData(%s)'%string(path+'/scatter'))
        if kind=='curves' and not entry.get('fur_file'):
            # Curves say they are fine: the matte of fur, hair and curves by which a denoised picture keeps its
            # fibres is this number, seen by the camera. (Fur read from a file says so for itself.)
            lines+=['UserData(%s) {'%string(path+'/fine'),'  ["float_key"] = "modo_fine",','  ["float_values_0"] = {1},','}']
            carried.append('UserData(%s)'%string(path+'/fine'))
        if carried:attrs['primitive_attributes']=array(carried)
        if heavy:
            lines += ['do','  local g = %s(%s) {'%(constructor,string(path)),*['    [%s] = %s,'%(string(k),v) for k,v in attrs.items()],*heavy,'  }','  table.insert(geometries, g)']
        else:
            lines += ['do','  local g = %s(%s) { %s }'%(constructor,string(path),', '.join('[%s] = %s'%(string(k),v) for k,v in attrs.items())),'  table.insert(geometries, g)']
        if kind=='vdb':
            # Fog Modo lights by its lights alone (a Sprite's) is lit by every light but the environments (lighting.emit).
            fallback='directLightSet or lightSet' if entry.get('lit_by_environment') is False else 'lightSet'
            lines += ['  local a = {g, "", %s, objectLightSets[%s] or (nativeLightSets[%s] and nativeLightSets[%s][%s]) or %s}'%(shader,string(owner(entry)),string(owner(entry)),string(owner(entry)),string(tag),fallback),'  if objectShadowSets[%s] then table.insert(a, objectShadowSets[%s]) end'%(string(owner(entry)),string(owner(entry))),'  table.insert(assignments,a)']
        else:lines.append('  assign(g, "", %s, %s)'%(string(tag),string(owner(entry))))
        lines.append('end')
