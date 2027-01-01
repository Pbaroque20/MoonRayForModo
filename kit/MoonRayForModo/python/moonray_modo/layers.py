# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Ordered Modo texture-layer sampling; no changes to the scene."""
import types
from pathlib import Path
from . import textures
from .mask_types import tag_kind

BLENDS = {'normal':0, 'multiply':1, 'add':2, 'subtract':3, 'screen':4, 'divide':5, 'difference':6, 'darken':7, 'lighten':8, 'overlay':9, 'hardlight':10, 'exclusion':11, 'softlight':12, 'colordodge':13, 'colorburn':14}

def ordered_items(parent):
    """Yield visible Shader Tree order (top to bottom), preserving group scopes."""
    # Child enumeration follows the shading stack in the opposite direction
    # from the displayed rows. Normalize siblings here, not the flattened tree:
    # collect, material_stack and evaluated assignment all expect top-first.
    for item in reversed(list(parent.children())):
        yield item
        yield from ordered_items(item)

# The Shader Tree as found once for one reading of the scene (held_tree): each material's stack walked the whole tree
# again with Modo's calls, and asked each layer's siblings for its mask's target, so that a scene of many materials and
# layers took materials times layers to read at every edit of one of them.
_HELD = None
_DEPTH = 0


class held_tree:
    """While a reading of the scene lasts (host.snapshot), which changes nothing in it: the tree's order, its layer
    masks' targets and what stands above its Base Shader are found once and kept."""
    def __enter__(self):
        global _HELD, _DEPTH
        if _DEPTH == 0:
            _HELD = {}
        _DEPTH += 1
        return self

    def __exit__(self, *args):
        global _HELD, _DEPTH
        _DEPTH = max(0, _DEPTH - 1)
        if _DEPTH == 0:
            _HELD = None
        return False


def ordered(render):
    """list(ordered_items(render)), found once while held_tree holds."""
    if _HELD is None:
        return list(ordered_items(render))
    key = ('ordered', render.id)
    if key not in _HELD:
        _HELD[key] = list(ordered_items(render))
    return _HELD[key]


class Rows:
    """The Shader Tree's rows from the top (ordered), what each is called and where it stands, which of them a material's tag has and which mask another. A
    material's stack is made of a few rows, and went through all of them some five times, asking Modo's Python for each one's name: 40,000 times at every
    reading of the AC Cobra, which has 51 materials and 146 rows (2027-01-01)."""
    def __init__(self, render):
        self.items = ordered(render)
        self.names = [item.id for item in self.items]
        self.places = {name: place for place, name in enumerate(self.names)}
        self._tags = self._masks = None

    def tagged(self, tag):
        """The places, from the top, of the rows that a material of this tag may wear: those its masks give that tag, and those they give none (material_tag)."""
        if self._tags is None:
            self._tags = {}
            for place, item in enumerate(self.items):
                try:
                    self._tags.setdefault(material_tag(item, texture=True), []).append(place)
                except ValueError:
                    pass
        return sorted(self._tags.get('', []) + (self._tags.get(tag, []) if tag != '' else []))

    def masks(self, channel):
        """The names of the rows that mask another, each with that one's (layer_mask_target), from the top."""
        if self._masks is None:
            held = ((name, layer_mask_target(item, channel)) for name, item in zip(self.names, self.items))
            self._masks = [(name, target) for name, target in held if target]
        return self._masks


def rows(render):
    """Rows(render), made once while held_tree holds."""
    if _HELD is None:
        return Rows(render)
    key = ('rows', render.id)
    if key not in _HELD:
        _HELD[key] = Rows(render)
    return _HELD[key]


def above_shader(render):
    """The items at the top of the Shader Tree that sit above its topmost Base Shader, which Modo does not apply to
    any surface (render outputs, which are not layers, aside)."""
    if _HELD is not None:
        key = ('above', render.id)
        if key not in _HELD:
            _HELD[key] = _above_shader(render)
        return _HELD[key]
    return _above_shader(render)


def _above_shader(render):
    children = list(render.children())  # bottom first
    shaders = [i for i, item in enumerate(children) if item.type == 'defaultShader']
    if not shaders:
        return set()
    return {item.id for item in children[max(shaders) + 1:] if item.type not in ('renderOutput', 'defaultShader')}


def layer_mask_target(layer,channel):
    if _HELD is not None:
        key=('mask',layer.id)
        if key not in _HELD:_HELD[key]=_layer_mask_target(layer,channel)
        return _HELD[key]
    return _layer_mask_target(layer,channel)


def _layer_mask_target(layer,channel):
    if channel(layer,'effect','')!='layerMask' or not layer.parent:return ''
    siblings=list(reversed(list(layer.parent.children())))
    index=next((i for i,item in enumerate(siblings) if item.id==layer.id),-1)
    return siblings[index-1].id if index>0 else ''


def material_tag(item, texture=False):
    """The material tag a Shader Tree item's masks give it ('' for none, None where two differ), found once for each item
    while held_tree holds: each material's stack asked it of every layer again (1,108 times for 23 stacks on a tester's
    scene)."""
    if _HELD is None:
        return _material_tag(item, texture)
    key = ('material_tag', item.id)
    if key not in _HELD:
        try:
            _HELD[key] = (True, _material_tag(item, texture))
        except ValueError as exc:
            _HELD[key] = (False, exc)
    found, value = _HELD[key]
    if not found:
        raise value
    return value


def _material_tag(item, texture=False):
    from .host import channel
    tag = None
    parent = item.parent
    while parent and parent.type != 'polyRender':
        if not channel(parent, 'enable', 1):
            return None
        if parent.type != 'mask':
            raise ValueError('unsupported shader parent ' + parent.type)
        kind, value = tag_kind(channel(parent, 'ptyp', '')), channel(parent, 'ptag', '')
        if kind == 'material' and value:
            if tag is not None and tag != value:
                return None  # Intersection of two different material tags is empty.
            tag = value
        elif kind not in ('','material') or value:
            raise ValueError('mask requires Modo evaluated membership (type=%r, tag=%r)' % (kind,value))
        parent = parent.parent
    return tag if tag is not None else ''


def tag_within(mask):
    """The material tag of what is in a mask, as material_tag has it of each layer there."""
    return _material_tag(types.SimpleNamespace(parent=mask))


def texture_groups(layer, channel, stop_type='polyRender'):
    """Capture outer-to-inner scopes without flattening group masks or opacity. Found once for each layer while held_tree
    holds (with the plugin's own channel reader), each caller given its own copy."""
    from . import host
    if _HELD is None or channel is not host.channel:
        return _texture_groups(layer, channel, stop_type)
    key = ('texture_groups', layer.id, stop_type)
    if key not in _HELD:
        _HELD[key] = _texture_groups(layer, channel, stop_type)
    held = _HELD[key]
    return None if held is None else [dict(group) for group in held]


def _texture_groups(layer, channel, stop_type='polyRender'):
    result = []
    parent = layer.parent
    while parent and parent.type != stop_type:
        if not channel(parent, 'enable', 1) or not channel(parent, 'render', 1):
            return None
        if parent.type != 'mask':
            raise ValueError('unsupported shader parent ' + parent.type)
        blend = channel(parent, 'blend', 'normal')
        # A blend mode the plugin has not (Normal Multiply) is drawn as Normal, and said (left_out.group_blends): one such
        # group stopped the whole scene being read.
        if blend not in BLENDS:blend='normal'
        result.append({'id':parent.id, 'opacity':float(channel(parent,'opacity',1)), 'blend':blend,'invert':bool(channel(parent,'invert',False))})
        parent = parent.parent
    return list(reversed(result))


def collect(scene, materials, warnings, baked_effects=(), layer_filter=None, material_key=None, only=None):
    """only: the layers of these material tags alone (an edit of theirs, material_edit)."""
    from .host import channel, color
    from .material_edit import say_of
    tree = rows(scene.renderItem)
    items, positions = tree.items, tree.places
    ignored = above_shader(scene.renderItem)
    told = set()
    wanted = range(len(items)) if layer_filter is None else sorted({positions[name] for name in layer_filter if name in positions})
    for place in reversed(wanted): # Modo's upper rows are applied last.
        layer = items[place]
        if layer_filter is None:say_of(warnings, None)
        top = layer
        while ignored and top.parent is not None and top.parent.id != scene.renderItem.id:
            top = top.parent
        if top.id in ignored:
            # Modo shades nothing with a layer above the Base Shader (seen in its own renders): neither is it here.
            if top.id not in told and (layer.type != 'renderOutput'):
                told.add(top.id)
                warnings.append('%s is above the Base Shader, where Modo does not apply it; it is left out too. Move it below the Base Shader.' % top.name)
            continue
        if only is not None:
            # An edit's own layers, before anything is asked of the others; one whose tag cannot be told goes on to be said.
            try:
                if material_tag(layer,texture=True) not in only:continue
            except ValueError:pass
        if not channel(layer,'enable',1) or not channel(layer,'render',1):
            continue
        if channel(layer,'effect','') in baked_effects:
            # In the geometry already: Modo's displacement, in meshes Modo displaced (evaluated). Noted on the material,
            # whose meshes then take their normals from the displaced points (evaluated.meshes).
            if material_key in materials:
                noted = materials[material_key].setdefault('baked_effects', [])
                if channel(layer,'effect','') not in noted:
                    noted.append(channel(layer,'effect',''))
            continue
        from .procedurals import ENHANCE, SURFACE_KINDS
        # Modo's Gabor and Poisson noise are drawn through the object as Enhance: Modo's patterns are.
        SOLID_ONLY = ('val.noise.gabor', 'val.noise.poisson')
        if layer.type not in ('imageMap','constant','checker','noise','grid','dots','gradient','cellular','wood','weave','ripples') and layer.type not in ENHANCE \
                and layer.type not in SURFACE_KINDS and layer.type not in SOLID_ONLY:
            from . import properties
            # A render output says what Modo's own renderer writes; it is not a layer of any material.
            # A kind of material the plugin does not read has a notice of its own (left_out.unread_material).
            from .left_out import UNREAD_MATERIALS
            if not properties.is_material(layer) and layer.type not in UNREAD_MATERIALS and layer.type not in ('defaultShader','mask','envMaterial','renderOutput','furMaterial') and channel(layer,'effect',None) is not None:
                try:
                    scope=material_key if layer_filter is not None else material_tag(layer,texture=True)
                    if layer_filter is None:say_of(warnings, scope)
                    if scope in materials and texture_groups(layer,channel) is not None:
                        warnings.append('Layer %s (%s): no Shader Tree translator for effect %s; use a MoonShine graph or baked image.'%(layer.name,layer.type,channel(layer,'effect','')))
                except ValueError:pass
            continue
        try:
            if layer_filter is None:
                tag = material_tag(layer, texture=True)
            else:
                # Render Cache has already resolved selection membership.
                tag = material_key
            if tag is None or (only is not None and tag not in only):
                continue
            if layer_filter is None:say_of(warnings, tag)
            if tag not in materials:
                raise ValueError('mask has no translated base material')
            groups = texture_groups(layer, channel)
            if groups is None:
                continue
            base = materials[tag].get('base_layer_id')
            if base in positions:
                base_groups = texture_groups(items[positions[base]], channel)
                if base_groups is None:
                    continue
                # The common material scope owns its mask; nested texture-only
                # scopes consume theirs locally when composited into that scope.
                common = 0
                while common < min(len(groups), len(base_groups)) and groups[common]['id'] == base_groups[common]['id']:
                    common += 1
                groups = groups[common:]
            mask_target=layer_mask_target(layer,channel)
            base_scope_ids={group['id'] for group in (texture_groups(items[positions[base]],channel) or [])} if base in positions else set()
            if base in positions and place > positions[base] and mask_target!=base and mask_target not in base_scope_ids:
                # An upper material replaces this layer's channels.
                warnings.append('Layer %s is below its material and is overridden. Move it above the material in the same Shader Tree group.' % layer.name)
                continue
            effect = channel(layer,'effect','')
            effect = textures.EFFECT_ALIASES.get(effect, effect)
            if effect not in textures.EFFECTS:
                raise ValueError('unsupported effect '+effect)
            blend = channel(layer,'blend','normal')
            if blend not in BLENDS and not (effect in ('normal','normalCoat') and blend=='normalblend'):
                raise ValueError('unsupported blend '+blend)
            node = {'identity':layer.id,'kind':layer.type, 'effect':effect, 'opacity':float(channel(layer,'opacity',1)),
                    'blend':blend, 'uv_map':'', 'invert':bool(channel(layer,'invert',0)), 'groups':groups, 'absolute_groups':texture_groups(layer,channel) or []}
            if effect=='layerMask':
                node['mask_target']=mask_target
            if effect in ('normal','normalCoat') and (blend not in ('normal','normalblend') or layer.type != 'imageMap'):
                raise ValueError('normal maps require an image and Normal or Normal Map Blend blending')
            is_color = effect in textures.COLOR_EFFECTS or effect in ('normal','normalCoat')
            if layer.type == 'gradient':
                from .gradients import capture
                node['gradient']=capture(layer,channel,is_color)
                if node['gradient'].get('input') in ('@texture_value','@held'):
                    if node['gradient']['input']=='@held':
                        at=node['gradient']['held']
                    else:
                        # Texture Value: the Value of the layer beneath, as measured against Modo's renders
                        # (tools/probe_gui_gradient_texture_value.py): over a Constant, the gradient at its Value.
                        beneath=(materials[tag].get('layers') or [])[-1:]
                        if not beneath or beneath[0].get('kind')!='constant' or 'texture_value' not in beneath[0]:
                            raise ValueError('a Gradient on Texture Value is followed over a Constant layer directly beneath it')
                        at=beneath[0]['texture_value']
                    from .gradients import sample
                    held=node.pop('gradient')
                    node['kind']='constant'
                    node['value']=sample(held,at)
                    if 'alpha' in held:
                        node['opacity']*=sample(dict(held,colors=[[a]*3 for a in held['alpha']]),at)[0]
                elif 'texture' in node['gradient']:
                    # Texture U or V: the mesh is read with the layer's UV map, as for an image (texture_uv).
                    node['uv_map']=node['gradient']['texture']['uv_map']
                warnings.append('Gradient '+layer.name+': evaluated at 257 samples over input 0..1; outside values clamp. Exact curve and discontinuity parity is unverified.')
            elif layer.type == 'constant':
                node['value'] = color(layer,'color',(0,0,0)) if is_color else [float(channel(layer,'value',1))]*3
                # Its own Value (beside its colour), which a Gradient on Texture Value above it reads.
                node['texture_value'] = float(channel(layer,'value',1))
            elif layer.type in SURFACE_KINDS:
                # These need no texture locator: they take what is beneath them, or the surface itself.
                from . import procedurals
                if layer.type == 'val.Process_EasyGrad.RJJ':
                    node['kind'] = 'gradient'
                    node['gradient'] = procedurals.easygrad(layer,channel,color,is_color,effect)
                    warnings.append('EasyGrad '+layer.name+': a gradient over the brightness of what is beneath it; Modo equivalence is unverified.')
                elif layer.type == 'val.Process_RegionalHSV.RJJ':
                    node['solid_map'] = procedurals.regional(layer,channel,color)
                    node['procedural'] = None
                    warnings.append('RegionalHSV '+layer.name+': each colour beneath it given its own at random; Modo equivalence is unverified.')
                elif layer.type.startswith('val.Waveforms_') and layer.type.endswith('.RJJ'):
                    # Enhance: Modo's Waveforms: a curve of the value beneath them (pattern 420 on), as Modo draws them.
                    node['solid_map'] = procedurals.waveform_process(layer,channel)
                    node['procedural'] = None
                elif layer.type == 'process':
                    # Modo's own Process: hue, saturation, value and hue shift on the colour beneath (pattern 401).
                    node['solid_map'],_ = procedurals.modo_process(layer,channel)
                    node['procedural'] = None
                elif layer.type == 'vmapTexture':
                    node['kind'] = 'gradient'
                    node['gradient'] = procedurals.vertex_map(layer,channel,color,is_color)
                elif layer.type == 'variationTexture':
                    # Modo's Variation Texture: a random number for each mesh item, through the layer's own gradient.
                    data,unfollowed = procedurals.variation(layer,channel,color,is_color)
                    if data is None:
                        warnings.append('Variation Texture '+layer.name+': its source '+unfollowed+' is not followed yet; Item, Mesh Part and Particle are. The layer is left out.')
                        continue
                    node['kind'] = 'gradient'
                    node['gradient'] = data
                elif layer.type == 'occlusion':
                    # Modo's Occlusion: how open each point is, worked out over the scene (occlusion.apply), as a weight.
                    node['kind'] = 'gradient'
                    node['gradient'] = procedurals.occlusion(layer,channel,color,is_color)
                    warnings.append('Occlusion '+layer.name+": worked out at the mesh's points rather than at each pixel; within about 0.03 of Modo where the mesh is fine enough.")
                elif layer.type == 'tensionTexture':
                    # Modo's Tension: how the surface has stretched or folded from its base mesh at each point (tension.apply).
                    node['kind'] = 'gradient'
                    node['gradient'] = procedurals.tension(layer,channel,color,is_color)
                elif layer.type == 'val.RTCurvature':
                    node['kind'] = 'gradient'
                    node['gradient'] = procedurals.curvature(layer,channel,is_color)
                    warnings.append('Curvature '+layer.name+': measured from the normals of the surface, triangle by triangle in MoonLightIPR; Modo equivalence is unverified.')
                else:
                    node['kind'] = 'wireframe'
                    node['wireframe'] = procedurals.wireframe(layer,channel,color,is_color)
            else:
                connected = layer.itemGraph('shadeLoc').forward()
                locator = next((i for i in connected if i.type=='txtrLocator'),None)
                if not locator:
                    raise ValueError('missing Texture Locator')
                projection = channel(locator,'projType','uv')
                solid_map = None
                if projection=='none' and layer.type!='imageMap':
                    # Solid, as Modo starts a procedural layer: the pattern runs through the object. MoonRay works it
                    # out so, at each point (procedurals.solid, ModoProceduralMap), as is MoonLightIPR's; a pattern
                    # with no such map is laid flat from six sides, which is the nearest to it.
                    from .procedurals import solid
                    from .host import world_matrix
                    solid_map = solid(layer,channel,color,is_color,world_matrix(locator),channel(locator,'projAxis',2))
                    projection='cubic'
                    if not solid_map:warnings.append('Layer %s: Solid projection laid on as Cubic.'%layer.name)
                    # A setting changed while the switch it needs is still off (procedural_switches: Octaves without
                    # Fractalize, a noise's Seed while its Magnitude is 0...): said, as nothing in Modo's form says it.
                    from .procedural_switches import notice as switch_notice
                    said = switch_notice(layer.type,lambda key,default:channel(layer,key,default),layer.name)
                    if said and said not in warnings:warnings.append(said)
                if (layer.type in ENHANCE or layer.type in SOLID_ONLY) and not solid_map:
                    raise ValueError(('Gabor and Poisson noise are' if layer.type in SOLID_ONLY else 'Enhance: Modo textures are')+' drawn with a Solid projection')
                if projection not in ('uv','planar','spherical','cylindrical','cubic','front','triplanar'):
                    raise ValueError('unsupported projection '+projection)
                node['projection'] = projection
                if projection=='triplanar':
                    # Three planar images blended by the surface's facing (ModoProjectionMap projection 6), as Modo's
                    # renders have it; its Blending Hardness sharpens the blend.
                    node['triplanar_hardness'] = float(channel(locator,'triplanarBlending',0) or 0)
                node['uv_map'] = channel(locator,'uvMap','') if projection=='uv' else ''
                if projection=='uv' and not node['uv_map']:
                    raise ValueError('choose a named UV map')
                if channel(locator,'randOffset','none') != 'none':
                    raise ValueError('random UV offsets are not translated')
                node['uv_matrix'] = [float(channel(locator,k,v)) for k,v in
                    zip(('m00','m01','m02','m10','m11','m12'),(1,0,0,0,1,0))]
                node['rotation'] = float(channel(locator,'uvRotation',0))
                node['scale'] = [float(channel(locator,'wrapU',1)),float(channel(locator,'wrapV',1))]
                if projection!='uv':
                    from .host import world_matrix
                    node['locator_matrix'] = world_matrix(locator)
                    node['axis'] = channel(locator,'projAxis','z')
                    # A Solid pattern is drawn at each point (solid_map), not from the corners' coordinates.
                    if not solid_map:
                        warnings.append('Locator projection is baked at polygon corners; curved projections require sufficient mesh detail: '+layer.name)
                from .group_scale import texture as scale_texture
                scale_texture(layer,node,channel)
                from .coordinates import key
                node['coordinate_key'] = key(node)
                if layer.type == 'imageMap':
                    clip = next((i for i in connected if i.type=='videoStill'),None)
                    sequence = None
                    if clip is None:
                        # An image sequence: the still of the scene's frame (shader_tree_clips).
                        from .shader_tree_clips import sequence_clip
                        clip,sequence = sequence_clip(connected,channel)
                    folder = None if clip else next((i for i in connected if i.type=='imageFolder'),None)
                    tile_set = None
                    if folder is not None:
                        # Modo's own UDIM set (an FBX import's): an Image Folder of one image a tile, each with its
                        # tile's number. Without Use UDIM, its first image alone is laid on, with a note.
                        clips = sorted((i for i in folder.children() if i.type=='videoStill'),key=lambda i:int(channel(i,'udim',1001)))
                        if not clips:
                            raise ValueError('the Image Folder '+folder.name+' has no images')
                        clip = clips[0]
                        if channel(locator,'useUDIM',0):
                            tile_set = textures.folder_tiles([(int(channel(i,'udim',1001)),channel(i,'filename','')) for i in clips],getattr(scene,'filename',None))
                        elif len(clips)>1:
                            warnings.append('Layer %s: Use UDIM is off; only the first image of %s is laid on.'%(layer.name,folder.name))
                    if not clip:
                        raise ValueError('requires a still image or a <UDIM> filename')
                    from .texture_controls import capture
                    node['corrections'] = capture(layer, channel)
                    source_channel = channel(layer,'rgba','use') if channel(layer,'swizzling',0) else channel(layer,'alpha','use')
                    if source_channel not in ('use','ignore','only','red','green','blue'):
                        raise ValueError('unsupported image channel '+str(source_channel))
                    # The clip's own Alpha off: its alpha is not used (shader_tree_clips).
                    from .shader_tree_clips import layer_channel
                    source_channel = layer_channel(clip,channel,source_channel)
                    node['image_channel'] = source_channel
                    node['flip_blue'] = bool(channel(layer,'blueInv',0))
                    node['flip_red'] = bool(channel(layer,'redInv',0))
                    node['flip_green'] = bool(channel(layer,'greenInv',0))
                    tile = channel(locator,'tileU','repeat')
                    tile_v = channel(locator,'tileV','repeat')
                    if tile_set:
                        # Each tile lies in its own square of the UVs; the layer's repeat modes play no part (an FBX
                        # import leaves them on Reset).
                        tile = tile_v = 'repeat'
                    if tile not in ('repeat','edge','mirror','reset') or tile_v not in ('repeat','edge','mirror','reset'):
                        raise ValueError('unsupported image repeat mode')
                    node.update(tile_u=tile,tile_v=tile_v,repeat=tile==tile_v=='repeat')
                    if tile_set:
                        path,recovered = tile_set[0],False
                    else:
                        path,recovered = textures.resolve_scene_source(channel(clip,'filename',''),getattr(scene,'filename',None))
                    if recovered:
                        warnings.append('Relocated texture resolved for '+layer.name+': '+str(path))
                    if '<UDIM>' in path.name and (tile!='repeat' or tile_v!='repeat'):
                        raise ValueError('UDIM tile addressing requires Repeat on both axes')
                    files = textures.tile_facts(path)
                    if not files:
                        raise ValueError('missing image '+str(path))
                    space = channel(clip,'colorspace','(default)')
                    node.update(color_space=space if effect in textures.COLOR_EFFECTS else 'raw',path=str(textures.asset_path(path)),mtime=max(changed for _,_,changed in files),size=sum(size for _,size,_ in files),
                        tile_signature=files,
                        srgb=effect not in ('normal','normalCoat','bump','coatBump') and (space=='sRGB' or
                            (space=='(default)' and effect in textures.COLOR_EFFECTS and path.suffix.lower() not in ('.exr','.hdr','.tx'))),
                        use_alpha=source_channel=='use')
                    from .shader_tree_clips import note
                    note(node,clip,channel,layer,sequence,node['path'])
                elif layer.type in ENHANCE or layer.type in SOLID_ONLY:
                    # Enhance: Modo's patterns, and Modo's Gabor and Poisson noise, are drawn through the object by
                    # MoonRay and MoonLightIPR alike.
                    node['solid_map']=solid_map
                    node['procedural']=None
                    # Checked against Modo's own pictures (the procedural sweep, 2026-12-01): no notice of its own.
                elif layer.type in ('grid','dots','cellular','wood','weave','ripples'):
                    from .procedurals import capture
                    if solid_map:node['solid_map']=solid_map
                    try:node['procedural']=capture(layer,channel,color,is_color)
                    except ValueError:
                        # A pattern only the 3D map draws (Grid's and Dots' Cube): MoonLightIPR has none of it.
                        if not solid_map:raise
                        node['procedural']=None
                    if node['procedural'] and node['procedural']['kind'] in ('grid','dots') and node.get('projection') in ('uv','planar'):
                        # Modo turns and wraps a Grid's or Dots' UVs about their middle, and a Planar one's Wraps do
                        # nothing (tools/probe_cl_surface_procedurals.py); the plugin's UV transform turns and scales
                        # about 0: the baked pattern is moved to make up for it (procedurals.uv_offset).
                        from .procedurals import uv_offset
                        if node['projection']=='planar':node['scale']=[1.0,1.0]
                        offset=uv_offset(node.get('rotation',0),node.get('scale',[1,1]))
                        if offset:node['procedural']['offset']=offset
                    # Checked against Modo's renders (tests/test_surface_procedurals.py, the procedural sweep): no notice.
                else:
                    node.update(color1=color(layer,'color1',(0,0,0)) if is_color else [float(channel(layer,'value1',0))]*3,
                                color2=color(layer,'color2') if is_color else [float(channel(layer,'value2',1))]*3)
                    node.update(alpha1=float(channel(layer,'alpha1',1)),alpha2=float(channel(layer,'alpha2',1)))
                    node['bias'] = float(channel(layer,'bias',.5))
                    node['gain'] = float(channel(layer,'gain',.5))
                    if solid_map:node['solid_map']=solid_map
                    if layer.type=='checker' and not solid_map and (channel(layer,'type','square')!='square' or channel(layer,'variation',0)):
                        raise ValueError('only unvaried square checkers are supported')
                    if layer.type=='noise':
                        if not solid_map and (channel(layer,'type','fractal')!='fractal' or any(channel(layer,k,0) for k in ('flowNoise','angle','smoothTops'))):
                            raise ValueError('only static fractal noise is supported')
                        if solid_map and any(channel(layer,k,0) for k in ('flowNoise','angle','smoothTops')):
                            warnings.append('Noise %s: Flow Noise, Angle and Smooth Tops are not drawn.'%layer.name)
                        node.update(octaves=int(channel(layer,'freqs',4)),lacunarity=float(channel(layer,'freqRatio',2)),
                                    persistence=float(channel(layer,'ampRatio',.5)))
                        if not solid_map:
                            warnings.append('Noise uses a MoonRay UV fractal approximation, not the exact Modo pattern: '+layer.name)
            material = materials[tag]
            uv = node['uv_map']
            if uv and (effect in ('normal','normalCoat','bump','coatBump') or not material.get('uv_map')):
                material['uv_map'] = uv
            material.setdefault('layers',[]).append(node)
            # Keep source metadata available to existing callers and live digests.
            material.setdefault('textures',{})[effect] = node
        except (ValueError,LookupError,OSError) as exc:
            warnings.append('Layer %s: %s.' % (layer.name,exc))


def whole_stacks(candidates, held=None):
    """{material id: False for a material whose graph holds its whole stack, True for each material such a graph covers}.
    held, a dict: filled with {such a material's id: the identities of the layers its graph's nodes stand for}."""
    from . import properties, material_override
    found = {}
    for item in candidates:
        try:
            settings = properties.peek(item)
        except Exception:
            continue
        graph = settings.get('node_graph') if material_override.enabled(settings) else None
        meta = (graph or {}).get('shader_tree_transfer') or {}
        if meta.get('whole'):
            found[item.id] = False
            if held is not None:
                held[item.id] = {str((node.get('shader_tree') or {}).get('layer')) for node in (graph.get('nodes') or {}).values()
                                 if isinstance(node, dict) and node.get('shader_tree')}
            for identity in meta.get('covers') or ():
                found.setdefault(identity, True)
    return found


def material_stack(scene, candidates, warnings, tag, membership=None, baked_effects=()):
    """Partition channel layers at material boundaries, then emit bottom to top. baked_effects: layers whose effect is
    already in the geometry (Modo's displacement, in meshes Modo displaced), left out as collect leaves them."""
    from .host import material_values, channel
    tree = rows(scene.renderItem)
    positions = tree.places
    candidates = sorted(candidates, key=lambda item:positions[item.id])
    result = []
    captured_group_masks=set()
    # A MoonShine graph Move Shader Tree Textures made of a material's whole stack on its surfaces (its own row, the
    # materials beneath and over it, their layers, its masks: shader_tree_scene): it stands for those rows, whole.
    in_graphs={}
    covered=whole_stacks(candidates, in_graphs)
    for index, base in reversed(list(enumerate(candidates))):
        if covered.get(base.id):
            continue
        value = material_values(base, warnings)
        value['shader'] = 'DwaBaseMaterial'
        value['material_groups'] = texture_groups(base, channel) or []
        if covered.get(base.id) is False:
            # The stack is in its graph: what is beneath it is covered, its own opacity and groups are in the graph.
            result = []
            value.update(material_groups=[], layer_opacity=1.0, layer_blend='normal', layer_invert=False)
        allowed = set()
        upper = positions[candidates[index-1].id] if index else -1
        own = positions[base.id]
        for place in tree.tagged(tag) if membership is None else [positions[name] for name in membership if name in positions]:
            if upper < place < own:
                allowed.add(tree.names[place])
        scope_ids={group['id'] for group in value['material_groups']}
        for name,target in tree.masks(channel):
            if membership is not None and name not in membership:continue
            if target==base.id:allowed.add(name)
            elif target in scope_ids and name not in captured_group_masks:
                allowed.add(name);captured_group_masks.add(name)
            elif name in captured_group_masks:allowed.discard(name)
        # Layers its whole-stack graph draws (a layer above its groups left on for other materials, say) are not laid on again.
        allowed-=in_graphs.get(base.id,set())
        collect(scene, {tag:value}, warnings, baked_effects=baked_effects, layer_filter=allowed, material_key=tag)
        graph_material=value.get("node_override") and (value.get("node_graph") or value.get("native_shader"))
        if not graph_material and result and value.get('layer_opacity',1)==1 and value.get('layer_blend','normal')=='normal' \
                and not value['material_groups'] and not any(layer.get('effect') in ('groupMask','layerMask') for layer in value.get('layers',[])) \
                and not any(layer.get('effect') in ('groupMask','layerMask') for row in result for layer in row.get('layers',[])):
            # A plain Modo material over the stack, whole and unmasked, covers everything below it as Modo renders it:
            # what is under it, its textures with it, is not handed on. A tester's grey material at the top of the
            # Shader Tree left every texture below it for XPU2 to load, and its texture memory overflowed.
            result=[]
        if graph_material:
            masked=any(layer.get('effect') in ('groupMask','layerMask') for layer in value.get('layers',[]))
            groups_opaque=all(g.get('opacity',1)==1 and g.get('blend','normal')=='normal' and not g.get('invert') for g in value['material_groups'])
            inherited_masks=any(layer.get('effect') in ('groupMask','layerMask') for row in result for layer in row.get('layers',[]))
            if value.get('layer_opacity',1)==1 and not masked and not inherited_masks and groups_opaque and not value['material_groups']:
                result=[] # An opaque override can discard the hidden lower stack.
            elif not result:
                result.append({'color':[.5]*3,'shader':'DwaBaseMaterial','name':'Default surface'})
        result.append(value)
    return result
