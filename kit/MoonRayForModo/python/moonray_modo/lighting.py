# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Native light linking, emitter overrides and filter assignments."""
import re
from .rdla import string,number,vector,node_matrix,array
from .working_space import color as working_color

LIGHT_KINDS=('','DistantLight','SphereLight','RectLight','SpotLight','DiskLight','CylinderLight','PortalLight','MeshLight')

def _light_triangles_natively(vertices,faces):
    """light_triangles' triangles of faces the geometry adapter read (rows.Faces), cut by the adapter as they are cut
    here (polygons.triangulate: every face, an n-gon ear-clipped by the same rules), as rows.Faces of triangles; None
    where it cannot (lists, no adapter). A Python loop over the Christmas Tree's light string (306,176 polygons) took
    seconds at its first reading (2026-12-14)."""
    from array import array
    from hashlib import blake2b
    from . import rows
    from .polygons import triangulate
    if rows.corners(faces) is None:return None
    made=triangulate(vertices,faces,False)
    if made is None:return None
    places,_,sizes,run=made
    picked=rows.gather(run,4,places)
    if picked is None or (len(sizes) and (rows.least(sizes)!=3 or rows.most(sizes)!=3)):return None
    corners=array('i');corners.frombytes(picked.tobytes())
    counts=array('i',[3])*len(sizes)
    mark=blake2b(memoryview(corners),digest_size=16).hexdigest()
    return rows.Faces(corners,counts,'light-triangles:'+mark)


def light_triangles(vertices,faces):
    """A mesh light's faces as triangles, each three corners into vertices. MoonRay never cuts a mesh light's geometry
    (it is outside the layer), and reads its corners in steps of three, or four where it thinks the mesh quads: a face
    of another size shifts every face after it, so that an n-gon, or quads beside triangles, shine from triangles that
    are not the mesh's (tools/probe_mesh_light_all_engines.py). Cut here, every face is read as it is. An n-gon is
    ear-clipped as the kit cuts one for rendering (polygons.ear_clip), any other face fanned."""
    native=_light_triangles_natively(vertices,faces)
    if native is not None:return native
    from .polygons import ear_clip
    out=[]
    for face in faces:
        if len(face)<3:continue
        clipped=ear_clip([vertices[i] for i in face]) if len(face)>4 else None
        if clipped:out+=[[face[a],face[b],face[c]] for a,b,c in zip(clipped[0::3],clipped[1::3],clipped[2::3])]
        else:out+=[[face[0],face[k],face[k+1]] for k in range(1,len(face)-1)]
    return out

# Mesh lights past this many polygons are named in the preview's status bar (the user, 2026-12-14: "when a mesh reaches
# beyond the 500,000 cap, make this clear in the status bar for the user to know, and tell the user which mesh/meshes is
# breaking that threshold"). No cap: they light as any, their shapes read and sent with every whole reading.
HEAVY_LIGHT_POLYGONS=500000


def heavy_lights(scene):
    """The mesh lights past HEAVY_LIGHT_POLYGONS polygons, [(what to call it, polygons)]: a Modo Mesh Light by its
    Prototype's polygons, a mesh emitting by its Object controls by its own (all its parts)."""
    found=[]
    for light in scene.get('lights') or []:
        shape=light.get('shape')
        if light.get('kind')!='MeshLight' or not shape:continue
        count=len(shape.get('faces') or ())
        if count>HEAVY_LIGHT_POLYGONS:
            prototype=shape.get('prototype_name')
            found.append(('%s (its Prototype %s)'%(light.get('name') or light.get('identity'),prototype) if prototype else str(light.get('name') or light.get('identity')),count))
    objects=(scene.get('production') or {}).get('objects') or {}
    emitting={}
    for mesh in scene.get('meshes') or []:
        identity=owner(mesh)
        if not objects.get(identity,{}).get('mesh_light'):continue
        name,count=emitting.get(identity,(mesh.get('name') or identity,0))
        emitting[identity]=(name,count+len(mesh.get('faces') or ()))
    found+=[(str(name),count) for name,count in emitting.values() if count>HEAVY_LIGHT_POLYGONS]
    return found


def heavy_lights_notice(found):
    """What the notices say of heavy_lights(scene)'s mesh lights, one line for all of them."""
    named=', '.join('%s, %s polygons'%(name,format(count,',')) for name,count in found)
    return ('%s past %s polygons: %s. It still lights, but its shape is read and sent with the scene at every whole '
            'reading, which slows the preview. A lighter mesh as its shape renders faster.'%(
                'A mesh light is' if len(found)==1 else '%d mesh lights are'%len(found),format(HEAVY_LIGHT_POLYGONS,','),named))


# A shape's triangles (light_triangles), kept by its lists while they are the same lists (an n-gon is cut by where its
# points stand): the scene written again (a move, a light's colour) finds them, and with them the binary file's lists
# made from them (serialization.array, kept by the very list). The newest few.
_TRIANGLES={}


def shape_triangles(shape):
    vertices,faces=shape['vertices'],shape['faces']
    held=_TRIANGLES.get((id(vertices),id(faces)))
    if held is not None and held[0] is vertices and held[1] is faces:return held[2]
    triangles=light_triangles(vertices,faces)
    while len(_TRIANGLES)>=8:_TRIANGLES.pop(next(iter(_TRIANGLES)))
    _TRIANGLES[(id(vertices),id(faces))]=(vertices,faces,triangles)
    return triangles


def dropped_link_notice(identity,lights):
    """What the render says when a light named in a Light Link is not there (disabled, hidden or deleted): it drops
    out of the link, as in Modo, and the object keeps its other linked lights."""
    return 'Light Links of %s: %s %s not in the render (disabled or deleted), left out of the link.' % (
        identity, ', '.join(sorted(lights)), 'is' if len(lights) == 1 else 'are')


def owner(geometry):
    return geometry.get('source_item') or str(geometry.get('identity','')).split('|')[0]

def mesh_camera(settings):
    """Effective native emitter and underlying surface camera visibility."""
    mode=settings.get('mesh_camera_mode','auto')
    if mode not in ('auto','emitter','surface','hidden'):
        raise ValueError('Unknown mesh light camera appearance: '+str(mode))
    glowing=bool(settings.get('light_seen',True)) if mode=='auto' else mode=='emitter'
    return glowing, not glowing and mode!='hidden'


def emit(scene,meshes,environment,lines):
    controls=scene.get('production',{});light_controls=controls.get('lights',{});objects=controls.get('objects',{})
    refs={};environment_refs=[]
    if environment>0:
        ref='EnvLight("/modo/environment")';environment_refs.append(ref)
        lines.append('table.insert(lights, %s { ["intensity"] = %s, ["label"] = "modo_environment" })'%(ref,number(environment)))
    from .environments import emit as emit_environments
    emit_environments(scene.get('environments',[]),lines)
    environment_refs += ['EnvLight(%s)'%string('/modo/environment/scene/%d'%i) for i in range(len(scene.get('environments',[])))]
    portal_refs=([environment_refs[0]] if environment>0 else [])+['EnvLight(%s)'%string('/modo/environment/scene/%d'%i) for i,e in enumerate(scene.get('environments',[])) if e.get('indirect',True)]
    refs['__environment__']=environment_refs
    for i,environment_item in enumerate(scene.get('environments',[])):
        if environment_item.get('identity'):refs[environment_item['identity']]=['EnvLight(%s)'%string('/modo/environment/scene/%d'%i)]
    from .entities import light_power
    power=light_power(scene)
    for index,light in enumerate(scene.get('lights',[])):
        identity=light.get('identity',str(index));settings=light_controls.get(identity,{});kind=settings.get('kind') or light['kind']
        if kind not in LIGHT_KINDS:raise ValueError('Unsupported light: '+kind)
        name='/modo/light/'+identity;ref='%s(%s)'%(kind,string(name));refs[identity]=[ref]
        from .entities import round_light
        placed=dict(light,**{key:round_light(kind,light[key]) for key in ('matrix','matrix_close') if light.get(key)})
        # MoonRay brightens these by the scene's scale, but for a scene seen through a dwVintageCamera (entities.light_power).
        strength=light['intensity'] if power==1 or kind in ('DistantLight','PortalLight') else light['intensity']*power
        attrs={'node_xform':node_matrix(placed),'color':vector(working_color(light['color']),'Rgb'),'intensity':number(strength)}
        if kind=='MeshLight':
            # A Modo Mesh Light: its Prototype's shape (host.mesh_light_shape), a geometry of the light's own that is in no
            # layer (MoonRay refuses a MeshLight whose geometry is), placed where the light says.
            shape=light.get('shape')
            if not shape:raise ValueError('Mesh light %s has no shape'%light.get('name',identity))
            geometry='RdlMeshGeometry(%s)'%string(name+'/geometry')
            # Cut into triangles once (a large prototype's take a second or more), and its points and triangles in the
            # scene's binary file where one is written, as any mesh's are (rdla._heavy_line): as text, a 500,000-polygon
            # prototype was 54 MB of the scene, and each engine read it as text (the user, 2026-12-14: "send the
            # light's shape as binary like any other mesh").
            from .rdla import _heavy_line
            vertices,triangles=shape['vertices'],shape_triangles(shape)
            path=name+'/geometry'
            lines += ['%s {'%geometry,'  ["node_xform"] = %s,'%node_matrix({'matrix':shape['matrix']}),
                      *_heavy_line(path,'vertex_list_0','vec3',vertices,lambda:array(vector(v) for v in vertices),'RdlMeshGeometry','  '),
                      *_heavy_line(path,'vertices_by_index','indices',triangles,lambda:array(str(int(i)) for face in triangles for i in face),'RdlMeshGeometry','  '),
                      *_heavy_line(path,'face_vertex_count','counts',triangles,lambda:array('3' for face in triangles),'RdlMeshGeometry','  '),
                      '  ["is_subd"] = false,','  ["smooth_normal"] = false,','}']
            attrs={'geometry':geometry,'color':attrs['color'],'intensity':attrs['intensity']}
        # MoonRay moves a light during the shutter only when the light says so.
        if kind!='MeshLight' and light.get('matrix_close') and light['matrix_close']!=light.get('matrix'):
            from .native import light_motion
            if light_motion():attrs['mb']='true'
        label=settings.get('label','')
        if label:
            if not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*',label):raise ValueError('Light group labels must use letters, numbers and underscores')
            attrs['label']=string(label)
        if kind=='DistantLight':attrs['angular_extent']=number(light.get('angle',.5))
        # Shadow rays toward this light (Light Links, Emitters and Volumes): where shadows begin and end, and whether
        # they respect presence. MoonRay's own where left alone.
        for key in ('min_shadow_distance','max_shadow_distance'):
            if float(settings.get(key) or 0)>0:attrs[key]=number(float(settings[key]))
        from .presence_shadows import automatic as presence_automatic
        if int(settings.get('presence_shadows',2)) in (0,1) and not presence_automatic():attrs['presence_shadows']=str(int(settings['presence_shadows']))
        # A sun that shows in the sky as a disc.
        if light.get('camera_visible'):attrs['visible_in_camera']='1'
        # A sun whose disc is drawn apart leaves mirrors to that disc, so that they show it once.
        if kind=='DistantLight' and light.get('disc'):attrs.update(visible_mirror_reflection='false',visible_mirror_transmission='false')
        if kind in ('SphereLight','DiskLight','CylinderLight'):attrs['radius']=number(max(.001,light.get('radius',.05)))
        if kind=='CylinderLight':attrs['height']=number(light.get('height',1))
        if kind in ('RectLight','PortalLight'):attrs.update(width=number(light.get('width',1)),height=number(light.get('height',1)))
        if kind=='PortalLight':
            target=settings.get('portal_environment','')
            selected=[ 'EnvLight(%s)'%string('/modo/environment/scene/%d'%i) for i,e in enumerate(scene.get('environments',[])) if e.get('identity')==target and e.get('indirect',True)] if target else portal_refs
            if len(selected)!=1:raise ValueError('Choose one active lighting environment for this portal in Lighting controls')
            attrs['light']=selected[0]
        if kind=='SpotLight':
            cone=light.get('cone',45);attrs.update(outer_cone_angle=number(cone),inner_cone_angle=number(max(0,cone-2*light.get('soft_edge',0))),lens_radius=number(light.get('radius',.001)))
        # A Modo light's Shader Tree image laid across it (light_images): its picture, as MoonRay lays a light's texture.
        if light.get('texture') and kind!='MeshLight':
            from .textures import register
            attrs['texture']=string(register(light['texture']).replace('\\','/'))
        from .light_filters import emit as emit_filters
        filters=emit_filters(settings,light,scene,name,lines)
        if light.get('ies'):
            # A Photometric light's IES profile, as cookie projectors about it (ies_lights).
            from .ies_lights import emit as emit_ies
            filters+=emit_ies(light,name,lines)
        if settings.get('filter_enabled'):
            f='IntensityLightFilter(%s)'%string(name+'/intensity')
            lines.append('%s { ["intensity"] = %s, ["exposure"] = %s, ["color"] = %s }'%(f,number(settings.get('filter_intensity',1)),number(settings.get('filter_exposure',0)),vector(working_color(settings.get('filter_color',[1,1,1])),'Rgb')));filters.append(f)
        if settings.get('decay_enabled'):
            start=float(settings.get('near_start',0));end=float(settings.get('near_end',0));far=float(settings.get('far_start',10));stop=float(settings.get('far_end',20))
            if not 0<=start<=end<=far<stop:raise ValueError('Light decay distances require 0 <= near start <= near end <= far start < far end')
            f='DecayLightFilter(%s)'%string(name+'/decay')
            lines.append('%s { ["falloff_near"] = %s, ["falloff_far"] = true, ["near_start"] = %s, ["near_end"] = %s, ["far_start"] = %s, ["far_end"] = %s }'%(f,'true' if end>start else 'false',number(start),number(end),number(far),number(stop)));filters.append(f)
        if filters:attrs['light_filters']=array(filters)
        lines.append('table.insert(lights, %s {'%ref)
        lines.extend('  [%s] = %s,'%(string(k),v) for k,v in attrs.items())
        lines.append('})')
        if kind=='DistantLight' and light.get('disc'):
            # The sun's disc as the camera sees it: a light of its own, which lights nothing and is seen by the camera and in
            # mirrors alone (MoonRay shows the camera no light that mirrors may not see), of the colour Modo's renderer gives the disc rather than the colour the sun lights the scene with.
            seen='DistantLight(%s)'%string(name+'/disc');refs[identity].append(seen)
            shown=dict(node_xform=attrs['node_xform'],color=vector(working_color(light['disc']['radiance']),'Rgb'),intensity='1',normalized='false',
                       angular_extent=number(light['disc']['angle']),visible_in_camera='1')
            shown.update(('visible_'+way,'false') for way in ('diffuse_reflection','diffuse_transmission','glossy_reflection','glossy_transmission'))
            lines.append('table.insert(lights, %s {'%seen)
            lines.extend('  [%s] = %s,'%(string(k),v) for k,v in shown.items())
            lines.append('})')
    from .text_numbers import of_meshes
    for index,mesh in zip(of_meshes(scene,meshes),meshes):
        identity=owner(mesh);settings=objects.get(identity,{})
        if not settings.get('mesh_light'):continue
        if 'instances' in mesh:raise ValueError('Mesh light '+mesh['name']+' requires instance sharing to be disabled in Object controls')
        ref='MeshLight(%s)'%string('/modo/meshLight/'+str(index));refs.setdefault(identity,[]).append(ref)
        label=settings.get('light_label','')
        if label and not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*',label):raise ValueError('Invalid mesh light group label')
        # A MoonRay MeshLight item's lobe switches turned off, as it has them (entities.mesh_lights).
        lobes=''.join(', [%s] = false'%string(k) for k,v in sorted((settings.get('light_lobes') or {}).items()) if not v)
        lines.append('table.insert(lights, %s { ["geometry"] = RdlMeshGeometry("/modo/meshLight/geometry/%d"), ["color"] = %s, ["intensity"] = %s, ["label"] = %s, ["visible_in_camera"] = %d%s })'%(ref,index,vector(working_color(settings.get('light_color',[1,1,1])),'Rgb'),number(settings.get('light_intensity',1) if power==1 else settings.get('light_intensity',1)*power),string(label),
            # Seen by the camera, the mesh looks as it is: a surface giving off light. MoonRay's own default hides every light.
            1 if mesh_camera(settings)[0] else 0,lobes))
    from .entities import emit_lights
    # MoonRay light items may be named in an object's Light Links as Modo's lights are.
    items={}
    emit_lights(scene,lines,items)
    # A MoonRay EnvLight item lights as an environment (one that replaces Modo's is the only one there), so a link to
    # the environment names it too, as in MoonLightIPR: an object linked to the environment alone was left unlit in
    # MoonRay and XPU2 (the lights soak's link cells, 2026-12-02).
    refs['__environment__']=list(dict.fromkeys(refs['__environment__']+[ref for values in items.values() for ref in values if ref.startswith('EnvLight(')]))
    lines += ['local lightSet = LightSet("/modo/lightSet")(lights)','local objectLightSets = {}','local objectShadowSets = {}','local objectLightFilterSets = {}']
    if any(entry.get('lit_by_environment') is False for entry in scene.get('extra_geometry',[])):
        # Every light but the environments, for what Modo lights by its lights alone (a Sprite's fog: particles).
        direct=[ref for key,values in list(refs.items())+list(items.items()) if key!='__environment__' for ref in values if not ref.startswith('EnvLight(')]
        lines.append('local directLightSet = LightSet("/modo/lightSet/direct")(%s)'%array(dict.fromkeys(direct)))
    from . import entities
    known_entities = entities.checked(scene)
    known = dict(items, **refs)
    material_links = {tag: value.get('rdl_layer_links', {}) for tag, value in scene.get('materials', {}).items()}
    lines += ['local materialLightSets = {}', 'local materialShadowSets = {}', 'local materialLightFilterSets = {}']
    for prefix, records in (('object', objects), ('material', material_links)):
        for identity, settings in sorted(records.items()):
            def selected(key):
                # A linked light that is disabled (or hidden from the render) is simply not there, as in Modo:
                # the object keeps its other linked lights, and the render goes on.
                keys=settings.get(key,[])
                gone=[k for k in keys if k not in known]
                if gone:
                    note=dropped_link_notice(identity,gone)
                    if note not in scene.setdefault('warnings',[]):scene['warnings'].append(note)
                return list(dict.fromkeys(ref for k in keys if k in known for ref in known[k]))
            if settings.get('link_enabled'):
                lines.append('%sLightSets[%s] = LightSet(%s)(%s)' %
                             (prefix, string(identity), string('/modo/links/' + ('material/' if prefix == 'material' else '') + identity), array(selected('lights'))))
            if settings.get('shadow_exclude'):
                lines.append('%sShadowSets[%s] = ShadowSet(%s)(%s)' %
                             (prefix, string(identity), string('/modo/shadows/' + ('material/' if prefix == 'material' else '') + identity), array(selected('shadow_exclude'))))
            if settings.get('light_filters'):
                filters = [entities.reference(known_entities, name, 'LIGHTFILTER', identity + '.light_filters')
                           for name in dict.fromkeys(settings['light_filters'])]
                lines.append('%sLightFilterSets[%s] = LightFilterSet(%s)(%s)' %
                             (prefix, string(identity), string('/modo/lightFilters/' + ('material/' if prefix == 'material' else '') + identity), array(filters)))

    from .native_light_links import emit as emit_native_links
    emit_native_links(scene,meshes,refs,environment_refs,lines)
