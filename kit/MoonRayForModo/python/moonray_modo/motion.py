# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Match shutter samples by identity before publishing a motion snapshot."""
import math

IDENTITY=[1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1]


def indexed(nodes, label):
    result={}
    for node in nodes:
        key=node.get('identity',node.get('name'))
        if key is None or key in result:
            raise ValueError('Motion blur requires unique '+label+' identities')
        result[key]=node
    return result


def instances(mesh):
    identities=mesh.get('instance_ids',[])
    transforms=mesh.get('instances',[])
    if len(identities)!=len(transforms) or len(set(identities))!=len(identities):
        raise ValueError('Motion blur requires one unique identity per instance transform')
    return dict(zip(identities,transforms))


def same_surface(sample, original):
    """Whether a mesh read at a shutter's end is the frame's surface, its points one for one: the same faces, or the same
    faces listed in another order, or the same quads cut along their other diagonals. Modo's render cache can list a
    deforming mesh's polygons in another order, or split a quad by its other diagonal, as the mesh bends during the
    shutter; its points still match one for one, so the frame's faces serve at the ends (probe_cl_instanced_deforming_
    displaced: a bending slab, its polygons listed in another order at the shutter's close, was refused its blur)."""
    from collections import Counter
    faces,held=sample['faces'],original['faces']
    if len(sample['vertices'])!=len(original['vertices']):return False
    if faces==held:return True
    if len(faces)!=len(held):return False
    rows=faces if isinstance(faces,list) else faces[:]
    kept=held if isinstance(held,list) else held[:]

    def turned(face):
        # A face the same whichever corner it is listed from.
        face=list(face);k=face.index(min(face)) if face else 0
        return tuple(face[k:]+face[:k])
    if Counter(map(turned,rows))==Counter(map(turned,kept)):return True
    # A quad's two triangles (listed one after the other) cut along the other diagonal: the same four points.
    if len(kept)%2 or any(len(f)!=3 for f in rows) or any(len(f)!=3 for f in kept):return False
    def quads(faces):
        return Counter(frozenset(faces[k])|frozenset(faces[k+1]) for k in range(0,len(faces),2))
    found=quads(kept)
    return all(len(q)==4 for q in found) and quads(rows)==found


def face_values(mesh, key):
    """Each face's value of a per-face list (face_materials), by the face itself (whichever corner it is listed from)."""
    faces=mesh['faces'] if isinstance(mesh['faces'],list) else mesh['faces'][:]
    out={}
    for face,value in zip(faces,mesh.get(key) or ()):
        face=list(face);k=face.index(min(face)) if face else 0
        out[tuple(face[k:]+face[:k])]=value
    return out


def alike(one, other):
    """Whether two transforms are the same but for their last digits."""
    return len(one)==len(other) and all(abs(a-b)<=1e-6*max(1.0,abs(b)) for a,b in zip(one,other))


def moves(scene):
    """Whether anything in a snapshot captured with motion blur moves during the shutter: the camera, a mesh, its
    instances or points, a light, a MoonRay item, curves or points. A part back where it was as the shutter closes (a
    propeller a whole turn on) moves as well: it stands elsewhere at the frame, or at a moment between (motion_steps)."""
    def differs(node, key, closing):
        return closing in node and node[closing] != node.get(key)
    if differs(scene.get('camera', {}), 'matrix', 'matrix_close') or differs(scene.get('camera', {}), 'focal_mm', 'focal_mm_close'):
        return True
    for node in list(scene.get('meshes', [])) + list(scene.get('lights', [])) + list(scene.get('entities', [])) + list(scene.get('extra_geometry', [])):
        if differs(node, 'matrix', 'matrix_close') or differs(node, 'vertices', 'vertices_close') or differs(node, 'instances', 'instances_close'):
            return True
        if node.get('matrix_steps') or node.get('instances_steps') or 'matrix_frame' in node:
            return True
        if any(not alike(a, b) for a, b in zip(node.get('instances_frame') or (), node.get('instances') or ())):
            return True
    return False


def same_layout(original, a, b):
    """Whether two shutter samples hold the same points and strands as the frame's, in counts: what lets a sample with
    no IDs be followed by its order."""
    size = len(original.get('vertices') or [])
    return (len(a.get('vertices') or []) == size and len(b.get('vertices') or []) == size and size > 0
            and a.get('counts') == original.get('counts') == b.get('counts'))


def apply_motion(scene, start, end, endpoints, preview=False):
    """preview: strands or points that cannot be followed through the shutter (no IDs to match them by, as with Modo's
    fur) are shown still, where they are at the frame, with a notice, rather than the render refused."""
    if len(endpoints)!=2 or not all(math.isfinite(float(value)) for value in endpoints) or endpoints[0]>=endpoints[1]:
        raise ValueError('Motion blur requires two finite, increasing shutter endpoints')
    # Work on copies so an incompatible sample cannot leave half-mutated state.
    camera=dict(scene['camera'])
    for sample in (start,end):
        if sample['camera'].get('identity')!=camera.get('identity') or sample['camera'].get('projection','persp')!=camera.get('projection','persp'):
            raise ValueError('Motion blur cannot switch cameras or projection types during the shutter')
    camera.update(matrix=start['camera']['matrix'],matrix_close=end['camera']['matrix'])
    if camera.get('projection','persp')=='persp':
        camera.update(focal_mm=start['camera']['focal_mm'],focal_mm_close=end['camera']['focal_mm'])
    warnings=list(scene.get('warnings',[]))
    def frozen(label, center, a, b, keys):
        if any(a.get(key)!=center.get(key) or b.get(key)!=center.get(key) for key in keys):
            warning=label+' changes during the shutter; these controls use the frame-time value.'
            if warning not in warnings: warnings.append(warning)
    frozen('Camera settings',scene['camera'],start['camera'],end['camera'],
           ('film_offset','film_mm','pixel_aspect','ortho_width','f_stop','focus_distance','iris_blades','iris_rotation'))
    expanded=[]
    for category in ('meshes','lights'):
        center=indexed(scene.get(category,[]),category)
        first=indexed(start.get(category,[]),category)
        last=indexed(end.get(category,[]),category)
        if set(center)!=set(first) or set(center)!=set(last):
            affected=set(center)^set(first) | set(center)^set(last)
            if category!='meshes' or any(scene.get('motion_policies',{}).get(str(i).split('|')[0],'auto')=='strict' for i in affected):
                raise ValueError('Motion blur cannot export changing '+category+' identities')
            warnings.append('Changing mesh membership uses frame-time visibility; births/deaths inside the shutter are not integrated.')
        outputs=[]
        for identity,original in center.items():
            a,b=first.get(identity,original),last.get(identity,original)
            policy=scene.get('motion_policies',{}).get(str(identity).split('|')[0],'auto')
            changing=category=='meshes' and any(not same_surface(v,original) for v in (a,b))
            # An Alembic mesh the kit reads (extra_geometry.alembic_scene_meshes): its file's velocities blur it, the
            # shutter's ends reading the same sample or another.
            if category=='meshes' and original.get('_alembic') and policy in ('auto','velocity'):
                changing=True
            if changing and policy in ('auto','velocity'):
                # A mesh rebuilt during the shutter (a fluid mesher's): its frame's mesh, its points moved along their
                # velocities to the shutter's ends, where it has one a point; else still, where it is at the frame.
                velocity=original.get('velocities') or []
                fps=float(scene.get('fps',24))
                if len(velocity)==len(original['vertices']) and math.isfinite(fps) and fps>0:
                    moved=lambda t:[[p[k]+v[k]*t/fps for k in range(3)] for p,v in zip(original['vertices'],velocity)]
                    node=dict(original,vertices=moved(endpoints[0]),vertices_close=moved(endpoints[1]))
                    node.pop('velocities',None)
                    node.update(matrix=a.get('matrix',IDENTITY),matrix_close=b.get('matrix',IDENTITY))
                    outputs.append(node)
                    warning=str(original.get('name',identity))+' changes its points and faces during the shutter; it is blurred along its velocities.'
                else:
                    outputs.append(dict(original))
                    warning=str(original.get('name',identity))+' changes its points and faces during the shutter and has no velocities; it renders where it is at the frame, without motion blur.'
                if warning not in warnings:warnings.append(warning)
                continue
            if changing and policy=='freeze':
                outputs.append(dict(original));warnings.append('Frame-time topology used without deformation blur: '+str(identity));continue
            node=dict(original)
            node.update(matrix=a.get('matrix',IDENTITY),matrix_close=b.get('matrix',IDENTITY))
            if category=='meshes' and original.get('matrix') is not None and (node['matrix']!=node['matrix_close'] or not alike(original['matrix'],node['matrix'])):
                # Where it stands at the frame as well (MoonLightIPR): a part turning about another's centre (a car's
                # wheel's spokes) stands neither on the line between its ends nor turned halfway about its own origin.
                node['matrix_frame']=list(original['matrix'])
            if category=='lights':
                if a['kind']!=node['kind'] or b['kind']!=node['kind']:
                    raise ValueError('Motion blur cannot change a light type')
                frozen('Light '+str(identity),original,a,b,('color','intensity','angle','radius','width','height','cone','soft_edge'))
                outputs.append(node)
                continue
            for sample in (a,b):
                if not same_surface(sample,node):
                    raise ValueError('Motion blur requires stable topology: '+str(identity))
                reordered=sample['faces']!=node['faces']
                if sample.get('visibility')!=node.get('visibility'):
                    # What a mesh is seen by cannot be blurred, a renderer taking one set of flags for the shutter. A
                    # tester's watch crystal, after a Render Animation: "Motion blur cannot change visibility:
                    # mesh262|evaluated_material_3|0", and the preview refused until realtime was started once without
                    # motion blur, which read the scene afresh. The frame's reading was the stale one, kept by realtime
                    # from before: where both ends of the shutter (read now) agree, theirs are taken; where they do not,
                    # the frame's. A notice either way.
                    if a.get('visibility')==b.get('visibility'):
                        node['visibility']=list(a.get('visibility') or [])
                        warning='%s: what it is seen by read again from the shutter (the reading kept for the frame was older).'%(original.get('name') or identity)
                    else:
                        warning='%s: what it is seen by changes during the shutter; as at the frame.'%(original.get('name') or identity)
                    if warning not in warnings:warnings.append(warning)
                # Whether a mesh is subdivided, and how far, cannot be blurred either: a renderer takes one level for the
                # shutter. A user's mosquito scene (2026-12-05): "Render unavailable: Motion blur cannot change
                # subdivision_level: mesh016|True|...". As with visibility above, where both ends of the shutter (read now)
                # agree, theirs are taken (the reading kept for the frame was older); where they do not, the frame's. A
                # notice either way, the render not refused.
                for key in ('subdivision','subdivision_level'):
                    if sample.get(key)==node.get(key):continue
                    if a.get(key)==b.get(key):
                        node[key]=a.get(key)
                        warning='%s: its subdivision read again from the shutter (the reading kept for the frame was older).'%(original.get('name') or identity)
                    else:
                        warning='%s: its subdivision changes during the shutter; as at the frame.'%(original.get('name') or identity)
                    if warning not in warnings:warnings.append(warning)
                for key in ('material','face_materials'):
                    if key=='face_materials' and reordered and sample.get(key) and node.get(key):
                        # Faces listed in another order: each face's material looked up by the face itself.
                        if face_values(sample,key)!=face_values(node,key):
                            raise ValueError('Motion blur cannot change '+key+': '+str(identity))
                        continue
                    if sample.get(key)!=node.get(key) and not (key=='face_materials' and reordered):
                        raise ValueError('Motion blur cannot change '+key+': '+str(identity))
                if ('instances' in sample)!=('instances' in node):
                    raise ValueError('Motion blur cannot change instance structure')
            frozen('Mesh attributes '+str(identity),original,a,b,('uvs','uv_sets','normals','creases'))
            node.update(vertices=a['vertices'],vertices_close=b['vertices'])
            if 'instances' in node:
                cm,am,bm=instances(original),instances(a),instances(b)
                if set(cm)!=set(am) or set(cm)!=set(bm):
                    # Copies that are not there at an end of the shutter (Modo's render cache can give a replicator
                    # fewer of them a moment from the frame, though nothing moves) are held where they are at the
                    # frame for that end; those there only at an end are left out, as the frame has them not.
                    am={key:am.get(key,cm[key]) for key in cm};bm={key:bm.get(key,cm[key]) for key in cm}
                    warning='Some copies of '+str(original.get('name',identity))+' come and go during the shutter; those are shown still, where they are at the frame.'
                    if warning not in warnings:warnings.append(warning)
                # MoonRay supports per-instance linear velocity. Keep the shared
                # prototype when scale/rotation/shear are constant over the shutter.
                stable=all(all(math.isclose(am[key][i],bm[key][i],rel_tol=1e-8,abs_tol=1e-10) for i in range(16) if i not in (12,13,14)) for key in cm)
                if stable:
                    fps=float(scene.get('fps',24));span=endpoints[1]-endpoints[0]
                    if not math.isfinite(fps) or fps<=0:raise ValueError('Motion requires positive finite FPS')
                    node.update(instances=[am[key] for key in cm],instances_close=[bm[key] for key in cm],
                        instance_ids=list(cm),instance_velocities=[[(bm[key][i]-am[key][i])*fps/span for i in (12,13,14)] for key in cm],
                        instance_evaluation_frame=endpoints[0],matrix=list(IDENTITY))
                    node['instances_frame']=[list(cm[key]) for key in cm]
                    node.pop('matrix_close',None);node.pop('matrix_frame',None);outputs.append(node);continue
                # One small instancer per moving transform shares the same mesh
                # prototype; parent node_xform supplies full affine shutter samples.
                node.update(instances=[am[key] for key in cm],instances_close=[bm[key] for key in cm],
                    instance_ids=list(cm),instance_transform_motion=True,matrix=list(IDENTITY))
                # Each placement at the frame as well (MoonLightIPR), as for a mesh placed alone (matrix_frame).
                node['instances_frame']=[list(cm[key]) for key in cm]
                node.pop('matrix_close',None);node.pop('instance_velocities',None);node.pop('matrix_frame',None)
                outputs.append(node)

            else:
                outputs.append(node)
        if category=='meshes': expanded=outputs
        else: lights=outputs
    # MoonRay's own items (its lights, cameras and shapes) where they stand when the shutter opens and closes.
    placed_at={key:{entity.get('identity'):entity.get('matrix') for entity in sample.get('entities',[])} for key,sample in (('open',start),('close',end))}
    moved=[]
    for entity in scene.get('entities',[]):
        opening=placed_at['open'].get(entity.get('identity'));closing=placed_at['close'].get(entity.get('identity'))
        if opening and closing and opening!=closing:entity=dict(entity,matrix=opening,matrix_close=closing)
        moved.append(entity)
    if scene.get('entities'):scene['entities']=moved
    extras=[]
    center=indexed(scene.get('extra_geometry',[]),'curves/points');first=indexed(start.get('extra_geometry',[]),'curves/points');last=indexed(end.get('extra_geometry',[]),'curves/points')
    affected=set(center)^set(first) | set(center)^set(last)
    if any(scene.get('motion_policies',{}).get(str(i).split('|')[0],'strict')=='strict' for i in affected):raise ValueError('Motion blur requires stable curve/particle identities')
    if affected:warnings.append('Particle/strand membership uses frame-time visibility; births/deaths inside the shutter are not integrated.')
    for identity,original in center.items():
        a,b=first.get(identity,original),last.get(identity,original)
        if original.get('kind')=='vdb':
            # VDB deformation comes from its velocity grid; density uses frame time.
            extras.append(dict(original,matrix=a.get('matrix',IDENTITY),matrix_close=b.get('matrix',IDENTITY)))
            if (a.get('file')!=original.get('file') or b.get('file')!=original.get('file')) and not original.get('velocity_grid'):warnings.append('Animated VDB density uses the frame-time grid; shutter motion requires its velocity grid.')
            continue
        policy=scene.get('motion_policies',{}).get(str(identity).split('|')[0],'auto')
        if policy=='velocity':
            velocity=original.get('velocities',[])
            if len(velocity)!=len(original['vertices']):raise ValueError('Velocity topology mode requires one velocity per point/strand vertex: '+str(identity))
            fps=float(scene.get('fps',24))
            if fps<=0:raise ValueError('Motion requires positive FPS')
            points=lambda t:[[p[k]+v[k]*t/fps for k in range(3)] for p,v in zip(original['vertices'],velocity)]
            value=dict(original,vertices=points(endpoints[0]),vertices_close=points(endpoints[1]));value.pop('velocities',None);extras.append(value);continue
        if policy=='freeze':extras.append(dict(original));continue
        from .geometry_ids import align
        try:a,b=align(original,a),align(original,b)
        except ValueError:
            if policy=='auto' and original.get('ids') is None and a.get('ids') is None and b.get('ids') is None and same_layout(original,a,b):
                # No IDs, and the same strands and points at both ends (Modo's fur, made the same way every frame): followed
                # by their order. A render with fur and motion blur stopped here before (the animation soak, 2026-11-30).
                node=dict(original,matrix=a.get('matrix',IDENTITY),matrix_close=b.get('matrix',IDENTITY),vertices=a['vertices'],vertices_close=b['vertices'])
                extras.append(node);continue
            if not preview and policy!='auto':raise
            # Their own shapes held as at the frame, but moved with their item through the shutter where it moves (fur on
            # a moving skin): rigidly blurred, not still.
            moved=a.get('matrix') is not None and b.get('matrix') is not None and a.get('matrix')!=b.get('matrix')
            warning='Strands or points of '+str(original.get('name',identity))+' have no IDs to follow through the shutter; '+(
                'they move with their item, their own shapes held.' if moved else ('the preview shows them still.' if preview else 'they render still.'))
            if warning not in warnings:warnings.append(warning)
            extras.append(dict(original,matrix=a['matrix'],matrix_close=b['matrix']) if moved else dict(original));continue
        if len(a['vertices'])!=len(original['vertices']) or len(b['vertices'])!=len(original['vertices']) or a.get('counts')!=b.get('counts'):raise ValueError('Motion blur requires stable curve/point topology')
        node=dict(original,matrix=a.get('matrix',IDENTITY),matrix_close=b.get('matrix',IDENTITY),vertices=a['vertices'],vertices_close=b['vertices'])
        extras.append(node)
    owners={}
    for identity,owner in scene.get('asset_owners',{}).items():
        if identity not in start.get('asset_owners',{}) or identity not in end.get('asset_owners',{}):raise ValueError('Volume/asset owner changed during the shutter')
        owners[identity]=dict(owner,matrix=start['asset_owners'][identity]['matrix'],matrix_close=end['asset_owners'][identity]['matrix'])
    scene.update(extra_geometry=extras,asset_owners=owners)
    frozen('Materials and environments',scene,start,end,('materials','environments'))
    scene.update(camera=camera,meshes=expanded,lights=lights,motion_steps=list(endpoints),warnings=warnings)
