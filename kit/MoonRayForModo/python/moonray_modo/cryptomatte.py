# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Stable MurmurHash3 object IDs and standard Cryptomatte EXR metadata."""
import json,struct
from .rdla import string,number,array

def hash32(text):
    data=text.encode('utf-8');h=0
    def rot(v,n):return ((v<<n)|(v>>(32-n)))&0xffffffff
    for i in range(0,len(data)-3,4):
        k=int.from_bytes(data[i:i+4],'little');k=k*0xcc9e2d51&0xffffffff;k=rot(k,15);k=k*0x1b873593&0xffffffff
        h^=k;h=rot(h,13);h=(h*5+0xe6546b64)&0xffffffff
    tail=data[len(data)//4*4:]
    if tail:
        k=int.from_bytes(tail,'little');k=k*0xcc9e2d51&0xffffffff;k=rot(k,15);k=k*0x1b873593&0xffffffff;h^=k
    h^=len(data);h^=h>>16;h=h*0x85ebca6b&0xffffffff;h^=h>>13;h=h*0xc2b2ae35&0xffffffff;h^=h>>16
    return h

def bits(value):
    """An ID as the bits of the float it is written as: one that would be no number, or too small for one, is moved off."""
    value&=0xffffffff;exponent=(value>>23)&255
    return value^(1<<23) if exponent in (0,255) else value


def as_float(value):
    return struct.unpack('<f',struct.pack('<I',bits(value)))[0]


def float_id(name):
    return as_float(hash32(name))


def own(scene,category,key):
    """The Cryptomatte name and ID an object (by item) or a material (by tag) is given, {'name', 'id'}; empty where none."""
    if category=='material':
        material=(scene or {}).get('materials',{}).get(key,{})
        # A material made of layers is called what its top-most layer given a name is.
        for held in [material]+list(reversed(material.get('material_stack') or [])):
            if held.get('crypto_name') or held.get('crypto_id'):return {'name':held.get('crypto_name') or '','id':int(held.get('crypto_id') or 0)}
        return {}
    return ((scene or {}).get('cryptomatte_objects') or {}).get(str(key).split('|')[0]) or {}


def value(label,category,scene,key):
    """The ID a matte is written with: the number it is given, else the hash of its name, as the bits of its float."""
    number=int(own(scene,category,key).get('id') or 0) if key is not None else 0
    return bits(number if number>0 else hash32(label))

def enabled(scene):return any(v.get('kind')=='cryptomatte' for v in scene.get('custom_aovs',[]))

def multiple(scene):return sum(v.get('kind')=='cryptomatte' for v in scene.get('custom_aovs',[]))>1


def userdata_set(geometry,lines,scene,instances=False):
    cats=('object','material','asset') if multiple(scene) else (category(scene),)
    return [userdata(geometry,lines,cat,scene,instances) for cat in cats if not (instances and cat=='material')]


def instance_userdata(geometry,lines,scene):
    return ', '.join(userdata_set(geometry,lines,scene,instances=True))


def category(scene):
    return next((v.get('category','object') for v in scene.get('custom_aovs',[]) if v.get('kind')=='cryptomatte'),'object')


def volumes():
    """Whether fog has mattes of its own (MoonRay with the plugin's patch, and the preference on)."""
    from .native import crypto_volumes
    return crypto_volumes()


def owner_of(geometry,identity=None):
    from .lighting import owner
    return identity or owner(geometry)


def name(geometry,category='object',scene=None,identity=None):
    item=owner_of(geometry,identity)
    # Fog given no material is its own matte in the material category, not the scene's base material.
    if category=='material' and not geometry.get('material') and (geometry.get('kind')=='vdb' or geometry.get('volume')):category='object'
    if category=='material':return material_name(geometry.get('material',''),scene)
    if category=='asset':return (scene or {}).get('production',{}).get('objects',{}).get(item.split('|')[0],{}).get('asset_label') or item
    return own(scene,'object',item).get('name') or geometry.get('name','Object')+' ['+item+']'


def material_name(tag,scene):
    given=own(scene,'material',tag).get('name')
    if given:return given
    material=(scene or {}).get('materials',{}).get(tag,{})
    name=material.get('name')
    return (name+' ['+tag+']') if name else tag or 'Base Material'


def entries(geometry,category='object',scene=None,instances=False):
    """The mattes a geometry makes in a category, [(name, ID, what it is of)]: the item for an object, the material's tag
    for a material, and None for an asset, which has no ID of its own to give."""
    if instances:
        keys=[str(identity) for identity in geometry.get('instance_ids',[])]
        return [(name(geometry,category,scene,key),value(name(geometry,category,scene,key),category,scene,key),key) for key in keys]
    if category=='material':
        fog=not geometry.get('material') and (geometry.get('kind')=='vdb' or geometry.get('volume'))
        if not fog:
            tags=geometry.get('face_materials') or [geometry.get('material','')]
            # One entry a polygon, of a few materials: each named and hashed once (a car's 1.5 million polygons
            # were hashed one by one, 50 s of each scene written).
            known={tag:(material_name(tag,scene),value(material_name(tag,scene),'material',scene,tag),tag) for tag in set(tags)}
            return [known[tag] for tag in tags]
        category='object'
    key=owner_of(geometry) if category=='object' else None
    label=name(geometry,category,scene)
    return [(label,value(label,category,scene,key),key)]


def labels(geometry,category='object',scene=None,instances=False):
    if instances:return [name(geometry,category,scene,str(identity)) for identity in geometry.get('instance_ids',[])]
    if category=='material' and geometry.get('face_materials'):
        known={tag:material_name(tag,scene) for tag in set(geometry['face_materials'])}
        return [known[tag] for tag in geometry['face_materials']]
    return [name(geometry,category,scene)]


# A mesh's IDs by its faces' materials (ids), kept while its list of materials and what each is named are the same.
_IDS={}


def ids(geometry,category='object',scene=None,instances=False):
    """The IDs a geometry is written with in a category, one a face (material) or instance or one in all, as 32-bit
    floats. A mesh's faces' material IDs are made from its few materials and kept by its list of them: made a face at a
    time at every write, with each face's name, they took seconds of a car's writes."""
    from array import array as packed
    tags=geometry.get('face_materials') if category=='material' and not instances else None
    fog=not geometry.get('material') and (geometry.get('kind')=='vdb' or geometry.get('volume'))
    if tags and not fog:
        table={tag:as_float(value(material_name(tag,scene),'material',scene,tag)) for tag in dict.fromkeys(tags)}
        key=(id(tags),tuple(sorted(table.items())))
        held=_IDS.get(key)
        if held is not None and held[0] is tags:return held[1]
        made=packed('f',map(table.__getitem__,tags))
        if len(_IDS)>=4096:_IDS.clear()
        _IDS[key]=(tags,made)
        return made
    found=entries(geometry,category,scene,instances)
    if not found:raise ValueError('Cryptomatte instances require stable identities')
    return packed('f',(as_float(held) for _,held,_ in found))


def userdata(geometry,lines,category='object',scene=None,instances=False):
    values=ids(geometry,category,scene,instances)
    import hashlib
    key='modo_'+category+'_id' if multiple(scene or {}) else 'modo_object_id'
    # Named by what it holds: the same IDs are the same object, however many meshes have them.
    path='/modo/crypto/'+hashlib.blake2b(values.tobytes()+key.encode()+(b'|instances' if instances else b''),digest_size=12).hexdigest()
    rate=0 if instances else 3 if len(values)>1 else 1
    # The values as a heavy list (rdla._heavy_line): in the binary file beside the scene where it is written, not as a
    # face's number of text each.
    from .rdla import _heavy_line
    lines+=['UserData(%s) {'%string(path),'  ["float_key"] = %s,'%string(key),
            *_heavy_line(path,'float_values_0','floats',values,lambda:array(number(v) for v in values),'UserData','  '),
            '  ["rate"] = %d,'%rate,'}']
    return 'UserData(%s)'%string(path)


def distinct(geometry,category,scene,instances):
    """entries(), each matte once: a mesh's faces of one material are one matte."""
    if category=='material' and not instances and geometry.get('face_materials'):
        fog=not geometry.get('material') and (geometry.get('kind')=='vdb' or geometry.get('volume'))
        if not fog:
            return [(material_name(tag,scene),value(material_name(tag,scene),'material',scene,tag),tag) for tag in dict.fromkeys(geometry['face_materials'])]
    return entries(geometry,category,scene,instances)


def mattes(geometries,category,scene):
    """Every matte the geometries make in a category, {name: ID}: what the manifest lists and the preview picks from."""
    found={}
    for g in geometries:
        if g.get('kind')=='vdb' and not volumes():continue
        for label,held,_ in distinct(g,category,scene,'instances' in g and category!='material'):found[label]=held
    return found


def owners(geometries,category,scene):
    """What each matte is of, {name: [item or material tag]}: what clicking it selects in Modo."""
    found={}
    for g in geometries:
        for label,_,key in distinct(g,category,scene,'instances' in g and category!='material'):
            if key is not None and key not in found.setdefault(label,[]):found[label].append(key)
    return found


def header(name,manifest):
    """The standard Cryptomatte header of a layer called name, [(key, value)]: what every reader (Nuke, Fusion, ProEXR
    and Exr-IO in Photoshop) looks for to know the layer for a Cryptomatte and to name its mattes."""
    prefix='cryptomatte/'+('%08x'%hash32(name))[:7]+'/'
    fields={'name':name,'hash':'MurmurHash3_32','conversion':'uint32_to_float32','manifest':json.dumps(manifest,separators=(',',':'),sort_keys=True)}
    return [(prefix+key,value) for key,value in fields.items()]


def manifest(geometries,category,scene):
    """Every matte of a category by name, as the hex of its ID: a Cryptomatte header's manifest."""
    return {label:'%08x'%held for label,held in mattes(geometries,category,scene).items()}


def snapshot_manifest(snapshot,category):
    """The manifest of a category for the scene a preview was rendered from."""
    snapshot=snapshot or {}
    return manifest(list(snapshot.get('meshes') or [])+list(snapshot.get('extra_geometry') or []),category,snapshot)


def export_name(category):
    """What a saved Cryptomatte's layer is called: one a category (CryptoObject, CryptoMaterial, CryptoAsset), so that
    several can share one file."""
    return 'Crypto'+str(category or 'object').capitalize()


def export_channels(names,name):
    """A Cryptomatte's channels as a saved file gives them, [(new name, channel)]: its ranks (Cryptomatte00.R and on)
    under the layer's own name; the channels MoonRay keeps only to take a render up again (CryptoS) left out."""
    return [(name+channel[len('Cryptomatte'):],channel) for channel in names if channel.startswith('Cryptomatte')]


def own_file(rendered):
    """Where a render to file keeps its Cryptomatte with "Cryptomatte in Its Own File" on: beside the picture,
    shot.cryptomatte.0030.exr for shot.0030.exr (denoising.beside)."""
    from .denoising import beside
    return beside(rendered,'cryptomatte')


def kept_in(rendered):
    """The file that holds a render's Cryptomatte: its own file where one was written, else the render itself."""
    from pathlib import Path
    own=own_file(rendered)
    return own if Path(own).is_file() else Path(rendered)


def own_file_wanted(scene,safe=False,recovery=False):
    """Whether a render to file writes its Cryptomatte to its own file: asked for (Output Renders > Cryptomatte in Its
    Own File), or the picture's compression is lossy. A Cryptomatte's IDs are exact numbers, which a lossy compression
    changes: in a DWAB picture of 12 objects a tester's Photoshop found 1,530 mattes, every changed number one more.
    MoonRay compresses all of a file alike, so its own file, losslessly. Not with checkpoints or Safe Denoising, which
    take a render up again from its one file (and make the picture lossless): there it stays in the picture."""
    from .options import LOSSY_COMPRESSIONS
    held=scene.get('exr') or {}
    lossy=int(held.get('compression',1)) in LOSSY_COMPRESSIONS
    if not held.get('cryptomatte_file') and not lossy:return False
    if safe or recovery:
        if not held.get('cryptomatte_file'):return False
        scene.setdefault('warnings',[]).append('The Cryptomatte stays in the render\'s EXR: checkpoints and Safe Denoising take a render up again from its one file.')
        return False
    return True


def metadata(geometries,lines,crypto=False,scene=None,category_override=None):
    from .working_space import label, chromaticities
    asset_settings=(scene or {}).get('asset_settings',{})
    names=['MoonRayForModo/workingSpace','chromaticities'];types=['string','chromaticities']
    values=[label(asset_settings),chromaticities(asset_settings)]
    if crypto:
        cat=category_override or category(scene or {})
        for key,value in header('Cryptomatte',manifest(geometries,cat,scene)):names.append(key);types.append('string');values.append(value)
        names.append('MoonRayForModo/cryptomatteCategory');types.append('string');values.append(cat)
    path='/modo/outputMetadata'+('/'+category_override if category_override else '')
    lines.append('Metadata('+string(path)+') '+array(array(string(v) for v in row) for row in zip(names,types,values)))
