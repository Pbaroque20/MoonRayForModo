# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Undoable material assignment, called only by Modo commands."""
import uuid
import lx
import modo
from . import properties

def selected():
    return [i for i in modo.Scene().selected if properties.is_material(i)]

def above_base(scene,mask):
    """Where a new mask goes under the render item: over the Base Material and every other
    layer, just beneath the shaders. A layer lower down is covered by the Base Material."""
    # Modo has already put the new mask among the layers; it is not counted.
    layers=[layer for layer in scene.renderItem.children() if layer.id!=mask.id]
    for index,layer in enumerate(layers):
        if layer.type=='defaultShader':return index
    return len(layers)

def chosen_polygons(meshes):
    """The polygons the user has picked out on each mesh, by mesh: {mesh id: [polygon IDs]}. They are held by Modo's
    own ID for each, not by where it comes in the mesh: tagging a polygon can move it among the others.

    Empty unless Modo is in polygon selection mode and something is selected there. A selection left behind from
    earlier, while the user works with items or with vertices, is not one they are looking at and does not count."""
    try:
        if not lx.eval('select.typeFrom polygon;edge;vertex;item;pivot;center;ptag ?'):
            return {}
    except RuntimeError:
        return {}
    picked = {}
    for mesh in meshes:
        try:
            indices = [polygon.id for polygon in mesh.geometry.polygons.selected]
        except (AttributeError, LookupError, RuntimeError):
            indices = []
        if indices:
            picked[mesh.id] = indices
    return picked


def target():
    """In words, what an assignment made now would go on."""
    meshes=properties.selected_meshes()
    picked=chosen_polygons(meshes)
    if picked:
        count=sum(len(v) for v in picked.values());names=[mesh.name for mesh in meshes if mesh.id in picked]
        return 'the %d selected polygon%s of %s'%(count,'' if count==1 else 's',', '.join(names[:3])+(' and others' if len(names)>3 else ''))
    names=[mesh.name for mesh in meshes]
    return 'every polygon of '+', '.join(names[:3])+(' and others' if len(names)>3 else '') if names else ''


def names_in_use():
    """The names and material tags the Shader Tree already holds, which a new material should not repeat."""
    held=set()
    for item in modo.Scene().items('mask'):
        held.add(item.name)
        try:held.add(item.channel('ptag').get() or '')
        except (LookupError,RuntimeError,AttributeError):pass
    return held


def serial_name(wanted,taken,numbered=False):
    """A material name not in taken, numbered in brackets: the wanted name itself where it is free (unless numbered, as a
    default name is: DwaBaseMaterial (1)), else the next of its series (Brick (2), Brick (3)...). A name already numbered
    so continues its own series."""
    import re
    wanted=str(wanted).strip()
    found=re.match(r'^(.*\S) \((\d+)\)$',wanted)
    base=found.group(1) if found else wanted
    if not numbered and wanted not in taken:return wanted
    count=1 if numbered else 2
    while '%s (%d)'%(base,count) in taken:count+=1
    return '%s (%d)'%(base,count)


def material_mask(scene,name):
    """The Shader Tree group a material name belongs to: the material group tagging polygons with it, else the group so
    named; None where there is none."""
    groups=list(scene.items('mask'))
    for group in groups:
        try:
            if group.channel('ptyp').get()=='Material' and group.channel('ptag').get()==name:return group
        except (LookupError,RuntimeError,AttributeError):pass
    return next((group for group in groups if group.name==name),None)


def assign(shader=None, kind='advancedMaterial', name=None, color=None, smoothing=None, angle=40.0, replace=False):
    """Give the selected meshes a MoonRay material of their own. With polygons selected, in polygon mode, only those
    polygons take it and the rest of each mesh keeps what it had; otherwise every polygon of each selected mesh does.
    Its polygons are tagged, as Modo's Polygon Set Material tags them, a whole mesh too: an item mask has every reading
    of the scene go through Modo's render cache (host.snapshot), which made one material on one sphere slow a large
    scene's preview to seconds an edit (2026-10-21). Geometry made in the mesh later keeps the tag it is made with.

    name is what the material and its polygon tag are called, as with Modo's own Polygon Set Material. color goes to
    the material's main colour. smoothing, where it is given, has this material say how its polygons are smoothed:
    False for flat, True for smooth within angle degrees."""
    scene=modo.Scene()
    # Without a named shader it is a DwaBaseMaterial, edited through that material's own form.
    shader=shader or 'DwaBaseMaterial'
    meshes=properties.selected_meshes()
    if not meshes:
        raise ValueError('Select one or more meshes first.')
    # Validate all meshes before changing anything.
    for mesh in meshes:
        if not len(mesh.geometry.polygons):
            raise ValueError('Mesh has no polygons: '+mesh.name)
    picked=chosen_polygons(meshes)
    if picked:
        # Only the meshes that have polygons picked out are touched.
        meshes=[mesh for mesh in meshes if mesh.id in picked]
    tag='MoonShine_'+uuid.uuid4().hex[:12]
    existing=material_mask(scene,name) if name and replace else None
    if existing is not None:
        # Replace (the user chose it, material_editor.choose): this material takes the place of the one of that name, in
        # its group and under its polygon tag, so the polygons and meshes that have it have this one; the group's other
        # layers (textures...) stay. Modo's undo brings the old one back.
        mask=existing
        tag=mask.channel('ptag').get() or name
        for child in list(mask.children()):
            if child.type=='advancedMaterial':
                scene.removeItems(child)
    else:
        if name:
            # Called by its name, as Modo's own materials are, where no other material has taken it.
            tag=serial_name(name,names_in_use())
        mask=scene.addItem('mask',name=tag if name else 'MoonShine - '+meshes[0].name+(' (%d polygons)'%sum(len(v) for v in picked.values()) if picked else ''))
        mask.setParent(scene.renderItem,above_base(scene,mask))
        mask.channel('ptyp').set('Material'); mask.channel('ptag').set(tag)
    material=scene.addItem(kind,name='MoonShine Material')
    material.setParent(mask,0)
    held={'shader':'DwaBaseMaterial','thin_geometry':False,'moonshine_override':True,'native_shader':shader,'native_parameters':{}}
    if color is not None:
        from .material_editor import colour_attribute
        from . import shader_library
        key=colour_attribute(shader)
        if key:held['native_parameters']=shader_library.validate(shader,{key:[float(v) for v in color]})
    else:
        # It starts on Modo's diffuse (material_diffuse).
        from .material_diffuse import colour_key,diffuse
        key=colour_key(shader)
        if key:held.update(native_parameters={key:diffuse(material)},diffuse_linked=True)
    if smoothing is not None:
        held.update(smoothing=bool(smoothing),smoothing_angle=max(0.0,min(180.0,float(angle))))
    # The values a material of this kind starts with where MoonRay's own do not suit (node_defaults.NEW_STARTS: a
    # Refractive material clear, at roughness 0).
    from .node_defaults import NEW_STARTS
    if NEW_STARTS.get(shader):
        held['native_parameters']=dict(NEW_STARTS[shader],**(held.get('native_parameters') or {}))
    properties.write(material,held)
    if color is not None:
        # Modo's own viewport shows the material by this.
        try:material.channel('diffCol').set(tuple(float(v) for v in color))
        except (LookupError,RuntimeError,AttributeError,TypeError):pass
    material.channel('diffAmt').set(1)
    material.channel('rough').set(.35)
    tag_polygons(meshes,picked,tag)
    # Named for what it is; the mask above it already says MoonShine. One made by name (M: Assign MoonRay Material) is
    # dwa_material in its group, whatever its kind (the user, 2026-12-03); the group carries the name.
    material.name='dwa_material' if name else shader
    if name and existing is None:mask.name=tag
    scene.select(material)
    return material


def tag_polygons(meshes,picked,tag):
    """Tag the picked polygons of each mesh (chosen_polygons), or every polygon of a mesh with none picked, with a
    material tag."""
    for mesh in meshes:
        if mesh.id in picked:
            # Each picked polygon is found again by its ID and tagged through the mesh's own accessor.
            with mesh.geometry as geometry:
                accessor=lx.object.Polygon(geometry.internalMesh.PolygonAccessor())
                tagger=lx.object.StringTag(accessor)
                for identity in picked[mesh.id]:
                    accessor.Select(identity)
                    tagger.Set(lx.symbol.i_POLYTAG_MATERIAL,tag)
            continue
        with mesh.geometry as geometry:
            # By index: stepping through the polygons while tagging them passed one over.
            for index in range(len(geometry.polygons)):
                geometry.polygons[index].materialTag=tag
        missed=[index for index in range(len(mesh.geometry.polygons)) if mesh.geometry.polygons[index].materialTag!=tag]
        if missed:
            with mesh.geometry as geometry:
                for index in missed:geometry.polygons[index].materialTag=tag


def existing_material(scene,name):
    """The material group of a material the scene already has by this name (its polygon tag or its group's name), and
    the MoonRay material in it: (mask, material item or None); (None, None) where there is no such material."""
    mask=material_mask(scene,name) if name else None
    if mask is None:return None,None
    try:
        if mask.channel('ptyp').get()!='Material':return None,None
    except (LookupError,RuntimeError,AttributeError):
        return None,None
    material=None
    for child in mask.children():
        if properties.is_material(child):material=child;break
        if material is None and child.type=='advancedMaterial':material=child
    return mask,material


def existing_look(scene,name):
    """What the Assign MoonShine Material dialog shows of an existing material: its kind of MoonRay material (None for a
    plain Modo material) and its main colour, linear; None where the scene has no material of that name."""
    mask,material=existing_material(scene,name)
    if mask is None:return None
    shader,colour=None,None
    if material is not None:
        values=properties.read(material) if properties.is_material(material) else {}
        shader=values.get('native_shader') if values.get('moonshine_override',True) else None
        from .material_editor import colour_attribute
        key=colour_attribute(shader) if shader else None
        found=(values.get('native_parameters') or {}).get(key) if key else None
        if isinstance(found,(list,tuple)) and len(found)>=3:
            colour=[float(v) for v in found[:3]]
        else:
            # Its colour as Modo shows it in the viewport (a plain Modo material, or one whose colour is a texture).
            try:colour=[float(v) for v in material.channel('diffCol').get()][:3]
            except (LookupError,RuntimeError,AttributeError,TypeError):colour=None
    return {'shader':shader,'color':colour}


def assign_existing(name):
    """Put a material the scene already has on the selected polygons (in polygon mode), or on every polygon of the
    selected meshes: their polygons take its tag. Nothing is made and the material is not changed."""
    scene=modo.Scene()
    mask,_=existing_material(scene,name)
    if mask is None:
        raise ValueError('There is no material named "%s".'%name)
    tag=mask.channel('ptag').get() or name
    meshes=properties.selected_meshes()
    if not meshes:
        raise ValueError('Select one or more meshes first.')
    picked=chosen_polygons(meshes)
    if picked:
        meshes=[mesh for mesh in meshes if mesh.id in picked]
    tag_polygons(meshes,picked,tag)
    return mask


def import_materialx(path):
    """Put the material of a MaterialX file on the selected meshes, as a MoonRay material with the file's graph."""
    from pathlib import Path
    from . import materialx
    from .material_override import synchronize
    # Read first: a file that cannot be followed leaves the scene as it was.
    graph=materialx.read(path)
    material=assign(graph['nodes'][graph['root']]['type'],properties.MATERIALX_TYPE)
    load_materialx(material,path,graph)
    # The group it sits in says what it is, as the material's own type does.
    try:material.parent.name='MaterialX - '+material.name
    except (AttributeError,LookupError,RuntimeError):pass
    return material


def load_materialx(material,path,graph=None):
    """Give a MaterialX material the material of a file: its graph, its controls and its name."""
    from pathlib import Path
    from . import materialx
    from .material_override import synchronize
    graph=graph or materialx.read(path)
    settings=properties.read(material)
    settings.update(shader='DwaBaseMaterial',moonshine_override=True,native_shader=graph['nodes'][graph['root']]['type'],node_graph=graph)
    properties.write(material,synchronize(settings,graph))
    material.name=Path(path).stem
    if graph.get('materialx_left_out'):
        # An OpenPBR or glTF surface says a few things the material it becomes has no word for.
        try:
            import lx
            lx.out('MoonRay: %s was imported without %s'%(Path(path).name,', '.join(graph['materialx_left_out'])))
        except Exception:pass
    return material


def active(item):
    if item.type=='material.moonrayMoonShine':
        from .material_override import enabled
        return enabled(properties.read(item))
    return item.type!='material.moonrayMaterialX' or bool(properties.read(item).get('materialx_override'))
