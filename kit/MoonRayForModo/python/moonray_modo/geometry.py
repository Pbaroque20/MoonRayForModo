# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Non-destructive per-object normals and bounded subdivision density estimate."""
import math
from . import options

def unit(v):
    length=math.sqrt(sum(x*x for x in v))
    return [x/length for x in v] if length>1e-20 else [0.,0.,0.]

def topology(vertices,faces):
    weighted=[];edges={}
    for fi,face in enumerate(faces):
        n=[0.,0.,0.]
        for a,b in zip(face,face[1:]+face[:1]):
            p,q=vertices[a],vertices[b]
            n[0]+=(p[1]-q[1])*(p[2]+q[2])
            n[1]+=(p[2]-q[2])*(p[0]+q[0])
            n[2]+=(p[0]-q[0])*(p[1]+q[1])
            edges.setdefault(tuple(sorted((a,b))),[]).append(fi)
        weighted.append(n)
    return weighted,[unit(n) for n in weighted],edges

_SMOOTHED={}
# How many meshes' smoothed normals are kept.
SMOOTHED_KEPT=4096
import threading
_SMOOTHED_LOCK=threading.Lock()

def estimated_resolution(bend,settings):
    """The mesh_resolution a cage that bends by bend degrees at most is given for its Target Face Angle, up to its level's.
    Control-cage bending predicts density, not limit-surface convergence. 2 at least, each edge cut once: at 1 MoonRay
    does not cut a subdivision surface at all, and a sphere of 24 sides, which bends 15 degrees a face, kept its 24 flat
    sides at any target of 15 degrees or more."""
    return min(2**settings['level'],max(2,math.ceil(bend/settings['tessellation_angle'])))


def prepare(mesh):
    settings=options.object_values(mesh.get('geometry_settings',{}))
    # Materials that say how their own polygons are smoothed, where the object's overrides do not say so for the whole
    # mesh and the mesh brings no normals of its own.
    declared=mesh.get('material_smoothing') or {}
    by_material=bool(declared) and not mesh.get('subdivision') and not mesh.get('normals') and not (settings['override'] and (settings['normal_override'] or not settings['smooth']))
    if not settings['override'] and not by_material: return mesh
    result=dict(mesh)
    if settings['override']:result['smooth']=settings['smooth']
    smooth=by_material or (settings['override'] and settings['normal_override'] and settings['smooth'] and not mesh.get('subdivision'))
    if not settings['override']:
        settings=dict(settings,angular_tessellation=False)
    angular=settings['angular_tessellation'] and mesh.get('subdivision') and not mesh.get('evaluated_geometry')
    if mesh.get('subdivision') and not mesh.get('evaluated_geometry'):
        result['adaptive_error']=(settings['adaptive_error'] or 2.0) if settings['dynamic_tessellation'] else settings['adaptive_error']
        if 'instances' in mesh: result['adaptive_error']=0.0
    if not (smooth or angular): return result
    # Normals worked out for a mesh are kept by what the mesh holds: it is drawn again at every edit of something else.
    kept=None
    if by_material and not settings['override']:
        from .scene_digest import content
        kept=(content(mesh['vertices']),content(mesh['faces']),content(mesh['face_materials']) if mesh.get('face_materials') else mesh.get('material',''),
              tuple(sorted(declared.items())))
        if kept in _SMOOTHED:
            result['normals']=_SMOOTHED[kept];return result
    # By the geometry adapter where it can (rows.smooth_normals, over all of the machine's threads, Python's lock let
    # go); else here, a corner at a time.
    from . import rows
    if by_material:
        tags=mesh.get('face_materials')
        limit=lambda tag:math.cos(math.radians(declared.get(tag,180.0)))
        if tags:
            from . import face_tags
            native_limits=face_tags.each(tags,limit)
        else:
            native_limits=[limit(mesh.get('material',''))]*len(mesh['faces'])
    else:
        native_limits=None
    made=rows.smooth_normals(mesh['vertices'],mesh['faces'],native_limits,math.cos(math.radians(settings['smoothing_angle'])))
    if made is not None:
        corners,bend=made
        if angular:result['mesh_resolution']=estimated_resolution(bend,settings)
        if smooth:
            result['normals']=corners
            if kept is not None:
                with _SMOOTHED_LOCK:
                    if len(_SMOOTHED)>=SMOOTHED_KEPT:_SMOOTHED.pop(next(iter(_SMOOTHED)),None)
                    _SMOOTHED[kept]=corners
        return result
    faces=[list(f) for f in mesh['faces']]
    weighted,normals,edges=topology(mesh['vertices'],faces)
    adjacency={};bend=0.;threshold=math.cos(math.radians(settings['smoothing_angle']))
    limits=None
    if by_material:
        # Each polygon's own limit: its material's angle, or everything (as MoonRay smooths) where its material says nothing.
        tags=mesh.get('face_materials') or [mesh.get('material','')]*len(faces)
        limits=[math.cos(math.radians(declared.get(tag,180.0))) for tag in tags]
    for (a,b),neighbours in edges.items():
        # Boundary/nonmanifold edges are always sharp.
        if len(neighbours)!=2: continue
        i,j=neighbours
        dot=max(-1.,min(1.,sum(x*y for x,y in zip(normals[i],normals[j]))))
        bend=max(bend,math.degrees(math.acos(dot)))
        # Between two materials the sharper of their two limits holds.
        if dot>=(max(limits[i],limits[j]) if limits is not None else threshold)-1e-10:
            for vertex in (a,b):
                adjacency.setdefault((vertex,i),[]).append(j)
                adjacency.setdefault((vertex,j),[]).append(i)
    if angular:result['mesh_resolution']=estimated_resolution(bend,settings)
    if smooth:
        cache={};corners=[]
        for fi,face in enumerate(faces):
            for vertex in face:
                key=(vertex,fi)
                if key not in cache:
                    connected={fi};pending=[fi]
                    while pending:
                        for other in adjacency.get((vertex,pending.pop()),[]):
                            if other not in connected: connected.add(other);pending.append(other)
                    normal=unit([sum(weighted[f][axis] for f in connected) for axis in range(3)])
                    for f in connected: cache[(vertex,f)]=normal
                corners.append(cache[key])
        result['normals']=corners
        if kept is not None:
            # Asked from the thread that makes a scene ready for MoonLightIPR as well as from Modo's own.
            with _SMOOTHED_LOCK:
                # Room for every mesh of a large scene: written in the same order each time, a cache smaller than the
                # scene let each mesh go just before it was asked for again (a car's 73 meshes, 64 s at every write).
                if len(_SMOOTHED)>=SMOOTHED_KEPT:_SMOOTHED.pop(next(iter(_SMOOTHED)),None)
                _SMOOTHED[kept]=corners
    return result


def render_meshes(meshes, expand_instances=False):
    """Expand only explicit opt-outs and camera-adaptive subdivision instances."""
    from . import ahead
    ahead.wait()    # the meshes still being made ready behind the reading (prepare finds their normals kept)
    for mesh in meshes:
        settings=options.object_values(mesh.get('geometry_settings',{}))
        dynamic=settings['override'] and settings['dynamic_tessellation'] and mesh.get('subdivision') and not mesh.get('evaluated_geometry')
        affected=bool({str(v).split('|')[0] for v in mesh.get('instance_ids',[])} & expand_instances) if isinstance(expand_instances,set) else expand_instances
        split=affected or (settings['override'] and (not settings['share_instances'] or dynamic))
        if split and 'instances' in mesh:
            transforms=mesh['instances'];ids=mesh.get('instance_ids',list(range(len(transforms))))
            if len(ids)!=len(transforms): raise ValueError('Instance IDs must match transform count')
            if 'instances_close' in mesh and len(mesh['instances_close'])!=len(transforms):raise ValueError('Instance shutter transforms must match')
            for index,(identity,transform) in enumerate(zip(ids,transforms)):
                value=dict(mesh,source_item=str(identity).split('|')[0],matrix=transform,name=mesh['name']+' / '+str(identity),identity=str(mesh.get('identity',mesh['name']))+'|'+str(identity))
                if 'instances_close' in mesh:value['matrix_close']=mesh['instances_close'][index]
                if (mesh.get('instances_steps') or [None]*len(transforms))[index]:value['matrix_steps']=mesh['instances_steps'][index]
                for key in ('instances','instance_ids','instances_close','instances_steps','instance_velocities','instance_evaluation_frame','instance_transform_motion'):value.pop(key,None)
                yield prepare(value)
        else:
            yield prepare(mesh)
