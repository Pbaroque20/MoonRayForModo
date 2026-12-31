# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Serialize an ordered texture graph into native MoonRay maps."""
from . import textures
from .layers import BLENDS
from .coordinates import attribute as coordinate_attribute


WIRE_STEPS=4


# A WireframeMap reaches 0.75 of its line_width from an edge; Modo's Wireframe reaches its Line Width.
WIRE_REACH=0.75


def wire_share(width,soft,node,number,rgb):
    """How much of a Wireframe's line is at a point, as Modo and MoonLightIPR draw it: whole out to (1 - soft) of its
    reach, fading to nothing at its reach (width), soft its Transition Width. The mean of WIRE_STEPS hard WireframeMaps,
    their reaches stepped evenly across the soft band (Modo's render of the processing suite: at Transition Width 0.25
    the line darker than at 0.5, its reach the same, 2026-12-02)."""
    total=None
    for k in range(WIRE_STEPS):
        line=width/WIRE_REACH*(1.0-soft+soft*(k+0.5)/WIRE_STEPS)
        one=node('WireframeMap',{'raster':'false','line_width':number(max(line,0.0)),'line_color':rgb(1),'fill_color':rgb(0)})
        total=one if total is None else node('OpMap',{'operation':'0','op1':total,'op2':one})
    return node('OpMap',{'operation':'2','op1':total,'op2':rgb(1.0/WIRE_STEPS)})


class _Named(dict):
    """How an attribute's line begins, by its name."""

    def __missing__(self, key):
        from .rdla import string
        found = self[key] = '  [%s] = ' % string(key)
        return found


_NAMED = _Named()


# What a Material row does to the relief of the rows under it, as Modo's own renderer has it (tools/probe_cl_row_blend_bump.py, 2026-12-31).
# Bumps and normal maps: one that covers in full takes them away, whatever its Blend Mode; any other, at 95 % too, leaves them whole. A
# displacement goes by the row's opacity, whatever its Blend Mode. (Up to 0.6.6 they were blended as colours are: a row that multiplies
# multiplied two normals that lean nowhere into one that does.)
NORMALS,BUMPS=('normal','normalCoat'),('bump','coatBump')


def covers_whole(layer):
    """Whether a Material row covers what is under it in full: by its own opacity, and by that of every Group it is in."""
    return all(float(held.get('opacity',1))>=1 for held in [layer,*(layer.get('groups') or [])])


def bindings(material, index, lines, glass=False, absorption=False, separate_masks=False, mask_state=None, group_mask=None):
    from .rdla import string, number, vector
    count = [0]
    def node(kind, attributes):
        name = '%s("/modo/graph/%d/%d")' % (kind,index,count[0]); count[0]+=1
        written = [name + ' {']
        for key, value in attributes.items():
            if value[:5] == 'bind(':
                unit = '1' if key in ('height','opacity','mask') or (kind=='RampMap' and key=='input') else ('Vec3(1, 1, 1)' if key=='input_texture_coordinates' else 'Rgb(1, 1, 1)')
                value = value[:-1] + ', ' + unit + ')'
            written.append(_NAMED[key] + value + ',')
        written.append('}')
        lines.extend(written)
        return 'bind(' + name + ')'
    def rgb(value):
        return vector(value if isinstance(value,(list,tuple)) else [value]*3,'Rgb')
    defaults = defaults_for(material)
    # Each material row's glow whole where no layer sets the luminous colour or amount on its own (glow_whole).
    whole_glow = glows_whole(material.get('layers') if material.get('layers') is not None else
                             [{'effect':key} for key in material.get('textures',{})])
    if whole_glow:glow_whole(defaults)
    if absorption:defaults.update(absorption_values(material))
    current = {key:rgb(value) for key,value in defaults.items()}
    from .compositing import Groups
    def group_blend(background, foreground, opacity, mask):
        attributes = {'background':background, 'foreground':foreground,
                      'blend':'0', 'opacity':number(opacity)}
        if mask is not None:
            attributes['mask'] = mask
        return node('ModoTextureMap', attributes)
    # Native material partitions share target masks and the enclosing mask value.
    pending_masks={} if mask_state is None else mask_state
    if group_mask is not None:current['groupMask']=group_mask
    # Groups with a Material row in them; those with one that covers in full.
    rows_in,covered=set(),set()
    def scoped_blend(background,foreground,group,mask,effect):
        if group.get('invert') and effect in textures.COLOR_EFFECTS:
            foreground=node('ModoTextureMap',{'background':rgb(1),'foreground':foreground,'blend':'3'})
        laid=effect in NORMALS or (effect in BUMPS and group['id'] in covered) or (effect=='displace' and group['id'] in rows_in)
        attributes={'background':background,'foreground':foreground,'blend':'0' if laid else str(BLENDS[group.get('blend','normal')]),'opacity':number(group.get('opacity',1))}
        external=pending_masks.get(group['id'])
        if external:mask=node('ModoTextureMap',{'background':mask,'foreground':external,'blend':'1'}) if mask else external
        if mask is not None:attributes['mask']=mask
        return node('ModoTextureMap',attributes)
    groups = Groups(current, group_blend, scoped_blend)
    layers = material.get('layers')
    if layers is None:
        layers = [dict(value,effect=key,kind=value.get('kind','imageMap')) for key,value in material.get('textures',{}).items()]
    for layer in layers:
        layer=dict(layer)
        prepared=prepared_layer(layer)
        if prepared is None:
            continue
        layer,solid=prepared
        groups.select(layer.get('groups', []))
        current, used = groups.current, groups.used
        effect = textures.EFFECT_ALIASES.get(layer['effect'], layer['effect'])
        if layer.get('kind')=='materialBase':
            source=layer['material']
            row_mask=pending_masks.pop(layer.get('identity'),None)
            base_values=defaults_for(source)
            if whole_glow:glow_whole(base_values)
            if absorption:base_values.update(absorption_values(source))
            covers=covers_whole(layer)
            rows_in.update(group['id'] for group in layer.get('groups',[]))
            if covers:covered.update(group['id'] for group in layer.get('groups',[]))
            for target,foreground in base_values.items():
                if target in {'groupMask','layerMask'}|textures.INTERNAL_EFFECTS:continue
                if target in NORMALS+BUMPS and not covers:continue
                if target=='displace' and target not in used and not any(target in held[2] for held in groups.stack) and \
                        not any(foreground if isinstance(foreground,(list,tuple)) else [foreground]):
                    # A row of no displacement over a stack with none yet starts none. Written, it gave MoonRay a
                    # displacement of nothing, and MoonRay subdivided the mesh for it: every surface with materials
                    # stacked in the Shader Tree rendered rounded and shaded unlike the same material alone.
                    continue
                if layer.get('invert') and target in textures.COLOR_EFFECTS:
                    foreground=[1-v for v in foreground] if isinstance(foreground,list) else 1-foreground
                blend='0' if target in NORMALS+BUMPS+('displace',) else str(BLENDS[layer.get('blend','normal')])
                current[target]=node('ModoTextureMap',{'background':current[target],'foreground':rgb(foreground),'blend':blend,'opacity':number(layer.get('opacity',1)),**({'mask':row_mask} if row_mask else {})})
                used.add(target)
            continue
        drawn=layer_over(layer,effect,solid,current,node,rgb,material,glass,absorption)
        if drawn is None:
            continue
        foreground,mask,blend=drawn
        single_mask=pending_masks.pop(layer.get('identity'),None)
        if single_mask:
            mask=node('ModoTextureMap',{'background':mask,'foreground':single_mask,'blend':'1'}) if mask else single_mask
        attributes = {'background':current[effect],'foreground':foreground,
                      'blend':str(BLENDS[blend]),'opacity':number(layer.get('opacity',1))}
        if mask:
            attributes['mask'] = mask
        if effect=='layerMask':
            attributes['background']=rgb(1)
            pending_masks[layer.get('mask_target','')]=node('ModoTextureMap',attributes)
            continue
        current[effect] = node('ModoTextureMap',attributes)
        used.add(effect)
    current, used = groups.finish()
    # Native material rows are emitted outside this channel graph. Preserve the
    # target mask for their BSDF compositor instead of leaving it pending.
    material_mask=pending_masks.pop(material.get('base_layer_id'),None)
    if material_mask and not separate_masks:
        current['groupMask']=node('ModoTextureMap',{'background':current['groupMask'],'foreground':material_mask,'blend':'1'}) if 'groupMask' in used else material_mask
        used.add('groupMask')
    if absorption:
        from .working_space import expression
        value=current['tranCol']
        value=value[:-1]+', Rgb(1,1,1))' if value.startswith('bind(') else value
        value=expression(value,'/modo/absorption/working/'+str(index),lines)
        if value.startswith('bind('):value=value.rsplit(', Rgb(1,1,1)',1)[0]+')'
        attenuation=node('ModoTextureMap',{'mode':'11','foreground':value,'background':current['absorptionDensity']})
        return {'transmissionColor':attenuation[:-1]+', Rgb(1,1,1))'}
    result = {}
    if material_mask and separate_masks:result['_rowMask']=material_mask[:-1]+', 1)'
    amounts = {'diffCol':'diffAmt', 'specCol':'specAmt', 'lumiCol':'lumiAmt'}
    for color_effect, amount_effect in amounts.items():
        if amount_effect in used:
            used.add(color_effect)
    for effect in sorted(used-textures.INTERNAL_EFFECTS-{'normal','normalCoat','coatBump','bump','diffAmt','specAmt','lumiAmt','dissolve','displace','stencil'}):
        value = current[effect]
        if effect in amounts:
            amount_effect = amounts[effect]
            if amount_effect in used or defaults[amount_effect] != 1:
                value = node('ModoTextureMap',{'background':value,'foreground':current[amount_effect],'blend':'1'})
        unit = 'Rgb(1, 1, 1)' if effect in textures.COLOR_EFFECTS else '1'
        result[textures.EFFECTS[effect]] = value[:-1] + ', ' + unit + ')'
    if 'specAmt' in used and material.get('shader') == 'DwaBaseMaterial':
        result['specularAmount'] = current['specAmt'][:-1] + ', 1)'
    if 'dissolve' in used:
        value = node('ModoTextureMap',{'background':rgb(1),'foreground':current['dissolve'],'blend':'3'})
        result['presence'] = value[:-1] + ', 1)'
    if 'stencil' in used:
        # A stencil takes the surface away where it is white, as Modo's does (checked against Modo's render), over any
        # dissolve.
        kept = node('ModoTextureMap',{'background':rgb(1),'foreground':current['stencil'],'blend':'3'})
        if 'dissolve' in used:kept = node('ModoTextureMap',{'background':value,'foreground':kept,'blend':'1'})
        result['presence'] = kept[:-1] + ', 1)'
    if 'displace' in used and DISPLACEMENT is not None:
        # The height the displacement layers make, and the material's Displacement Distance, noted for its
        # NormalDisplacement (rdla): a displacement is not an attribute of the material.
        DISPLACEMENT.append((current['displace'][:-1] + ', 1)', material.get('displacement_distance', .02)))
    for normal_effect,bump_effect,result_key in (('normal','bump','normal'),('normalCoat','coatBump','coatNormal')):
        if used & {normal_effect,bump_effect}:
            # The height is read a thousandth of the image to either side: of the image as its layer lays it on,
            # so the more it is tiled the nearer the readings are.
            tiled=1.0
            for layer in material.get('layers') or []:
                if textures.EFFECT_ALIASES.get(layer.get('effect'),layer.get('effect'))!=bump_effect or layer.get('projection','uv')!='uv':continue
                try:
                    from .coordinates import affine as placed
                    a=placed(layer)[0]
                    tiled=max(tiled,(a[0]*a[0]+a[2]*a[2])**.5,(a[1]*a[1]+a[3]*a[3])**.5)
                except (ValueError,TypeError,KeyError):pass
            result[result_key] = node('ModoTextureMap',{'mode':'1','normal':current[normal_effect],
                'height':current[bump_effect] if bump_effect in used else '0',
                **({'bump_step':number(.001/tiled)} if BUMP_STEP and tiled>1 and bump_effect in used else {}),
                'bump_strength':number(material.get('bump_strength',.005) if bump_effect in used else 0)})
    return result


def prepared_layer(layer):
    """(the layer as drawn, its pattern through the object or None) of a Shader Tree layer read by layers.collect:
    a procedural with no 3D map baked to an image first; None for one the runtime cannot draw (graph.bindings, and
    the Modo Texture node, draw the rest by layer_over)."""
    layer=dict(layer)
    from .procedurals import map_available
    solid = layer.get('solid_map') if layer.get('solid_map') and map_available() else None
    if solid is None and str(layer.get('kind','')).startswith('val.'):
        # An Enhance: Modo pattern has nothing to fall back on in a runtime without ModoProceduralMap.
        return None
    if layer.get('procedural') and solid is None:
        from .procedurals import bake
        path,alpha_path=bake(layer['procedural'])
        layer.update(kind='imageMap',path=str(path),procedural_alpha=str(alpha_path),image_channel='ignore',srgb=False,color_space='raw',bias=.5,gain=.5)
    return layer,solid


def triplanar_over(layer,effect,solid,current,node,rgb,material,glass,absorption):
    """A layer laid on by Triplanar (Modo's, measured on its renders: tools/fit_surface_triplanar.py): the layer drawn
    three times, once on each plane (ModoProjectionMap projection 6, its plane's coordinates), and the three added up,
    each times its plane's weight by the surface's facing there (the same map, output 1). Its mask likewise."""
    from .coordinates import per_point_attributes
    planes=[dict(layer,triplanar_plane=i) for i in range(3)]
    weights=[]
    for plane in planes:
        projected=per_point_attributes(dict(plane,triplanar_output=1))
        if not projected:
            raise ValueError('Triplanar needs the MoonRay Source Override "Texture Locator projections at each point" '
                             'and a runtime with the kit\'s ModoProjectionMap')
        weights.append(node('ModoProjectionMap',projected))
    drawn=[layer_over(plane,effect,solid,current,node,rgb,material,glass,absorption) for plane in planes]
    if any(d is None for d in drawn):
        return None
    def added(values):
        total=None
        for value,weight in zip(values,weights):
            term=node('OpMap',{'operation':'2','op1':value,'op2':weight})
            total=term if total is None else node('OpMap',{'operation':'0','op1':total,'op2':term})
        return total
    masks=[d[1] for d in drawn]
    return (added([d[0] for d in drawn]),added(masks) if all(m is not None for m in masks) else None)+tuple(drawn[0][2:])


def layer_over(layer,effect,solid,current,node,rgb,material=None,glass=False,absorption=False):
    """A Shader Tree layer drawn as graph.bindings draws it, before it is laid over what is beneath it: (its
    foreground, its mask or None, its blend mode), or None for a layer left out. current: each channel's value
    beneath it (bindings' own, or what a Modo Texture node is wired to); node, rgb: bindings' writers."""
    from .rdla import string, number, vector
    material=material or {}
    if layer.get('projection')=='triplanar' and 'triplanar_plane' not in layer and solid is None:
        return triplanar_over(layer,effect,solid,current,node,rgb,material,glass,absorption)
    if absorption and effect=='tranCol' and layer.get('absorption_distance',material.get('absorption_distance',0))<=0:return None
    if effect not in textures.EFFECTS:
        raise ValueError('Unsupported image effect: '+effect)
    if glass and effect in ('specCol','specAmt','coatAmt','coatRough','metallic'):
        return None
    kind = layer.get('kind','imageMap')
    mask = None
    coordinates = None
    if layer.get('coordinate_key') and effect not in ('normal','normalCoat','bump','coatBump'):
        # A Texture Locator projection worked out at each point MoonRay shades (native.surface_projections); else the
        # coordinates baked at the corners.
        from .coordinates import per_point_attributes
        projected = per_point_attributes(layer)
        coordinates = node('ModoProjectionMap', projected) if projected else node('AttributeMap', {
            'primitive_attribute_name':string(coordinate_attribute(layer['coordinate_key'])),
            'primitive_attribute_type':'1', 'warn_when_unavailable':'true', 'default_value':'Rgb(0,0,0)'})
    normal_basis=None
    named_basis=layer.get('coordinate_key') if effect in ('normal','normalCoat','bump','coatBump') else None
    if named_basis:
        # With the layer's own placement of the UVs (its tiling and turn): on a subdivision surface MoonRay
        # does not say how a named map changes across the surface, and this is what it changes by.
        from .coordinates import affine as placed
        coordinates=node('ModoTextureMap',{'mode':'12','uv_name':string(coordinate_attribute(named_basis)),
                                           **({'uv_affine':vector(placed(layer)[0],'Vec4')} if layer.get('projection','uv')=='uv' else {})})
    if effect in ('normal','normalCoat','bump','coatBump') and kind!='constant' and not coordinates:
        from .coordinates import affine
        matrix,offset=affine(layer)
        normal_basis=matrix
        coordinates=node('ModoTextureMap',{'mode':'12','uv_affine':vector(matrix,'Vec4'),'uv_offset':vector(offset,'Vec2')})
    if solid is not None:
        # Worked out through the object at each point, as Modo's Solid projection has it (ModoProceduralMap).
        held={'pattern':str(solid['pattern']),'type':str(solid['type']),'settings':'{'+', '.join(number(v) for v in solid['settings'])+'}',
              'color1':rgb(solid['color1']),'color2':rgb(solid['color2']),'alpha1':number(solid['alpha1']),'alpha2':number(solid['alpha2']),
              **{'row%d'%index:vector(row,'Vec4') for index,row in enumerate(solid['rows'])}}
        if solid.get('process'):
            # A process (Enhance: Modo's RegionalHSV) makes its colour from what is beneath it.
            held['input']=current[effect]
        foreground=node('ModoProceduralMap',dict(held,output='0'))
        if solid['alpha1']!=1 or solid['alpha2']!=1:
            mask=node('ModoProceduralMap',dict(held,output='1'))
    elif kind=='gradient':
        from .gradients import emit as emit_gradient
        foreground=emit_gradient(layer['gradient'],current,node,rgb)
        if 'alpha' in layer['gradient']:
            mask=emit_gradient(dict(layer['gradient'],colors=[[v]*3 for v in layer['gradient']['alpha']]),current,node,rgb)
    elif kind=='constant':
        foreground = rgb(layer['value'])
    elif kind=='wireframe':
        # Modo's Wireframe: MoonRay's WireframeMap, its lines as wide as Modo's in the scene's units.
        wire=layer['wireframe']
        soft=float(wire.get('soft',0))
        if soft<=0:
            lines={'raster':'false','line_width':number(wire['width']/WIRE_REACH)}
            foreground=node('WireframeMap',dict(lines,line_color=rgb(wire['color1']),fill_color=rgb(wire['color2'])))
            if wire['alpha1']!=1 or wire['alpha2']!=1:
                mask=node('WireframeMap',dict(lines,line_color=rgb(wire['alpha1']),fill_color=rgb(wire['alpha2'])))
        else:
            # Its edge softened over Transition Width, as Modo's and MoonLightIPR's: MoonRay's WireframeMap is hard, so
            # the share of the line at a point is the mean of WIRE_STEPS of them, their widths stepped across the soft
            # band, and the two colours mixed by it.
            share=wire_share(float(wire['width']),soft,node,number,rgb)
            # Its Bias and Gain shape the soft edge, as Modo's do (Bias 0.25 a lighter line, Gain none on the whole).
            if wire.get('bias',.5)!=.5:
                share=node('RemapMap',{'input':share,'midpoint_bias':number(wire['bias'])})
            if wire.get('gain',.5)!=.5:
                share=node('ModoTextureMap',{'mode':'8','foreground':share,'distance':number(wire['gain'])})
            def mixed(one,two):
                one,two=[float(v) for v in one],[float(v) for v in two]
                scaled=node('OpMap',{'operation':'2','op1':share,'op2':rgb([a-b for a,b in zip(one,two)])})
                return node('OpMap',{'operation':'0','op1':scaled,'op2':rgb(two)})
            foreground=mixed(wire['color1'],wire['color2'])
            if wire['alpha1']!=1 or wire['alpha2']!=1:
                mask=mixed([wire['alpha1']]*3,[wire['alpha2']]*3)
    elif kind in ('checker','noise'):
        foreground = node('ModoTextureMap', {'mode':str(2 if kind=='checker' else 3),
            'background':rgb(0), 'foreground':rgb(1),
            'scale':vector([1,1] if coordinates else layer.get('scale',[1,1]),'Vec2'),
            **({'coordinates':coordinates,'use_coordinates':'true'} if coordinates else {}),
            'octaves':str(layer.get('octaves',4)),'lacunarity':number(layer.get('lacunarity',2)),
            'persistence':number(layer.get('persistence',.5))})
        if layer.get('bias',.5)!=.5:
            foreground=node('RemapMap',{'input':foreground,'midpoint_bias':number(layer['bias'])})
        if layer.get('gain',.5)!=.5:
            foreground=node('ModoTextureMap',{'mode':'8','foreground':foreground,'distance':number(layer['gain'])})
        if layer.get('alpha1',1)!=1 or layer.get('alpha2',1)!=1:
            mask=node('ModoTextureMap',{'background':rgb(layer.get('alpha1',1)),'foreground':rgb(layer.get('alpha2',1)),'opacity':foreground})
        foreground=node('ModoTextureMap',{'background':rgb(layer['color1']),'foreground':rgb(layer['color2']),'opacity':foreground})
    else:
        source_channel = layer.get('image_channel','use' if layer.get('use_alpha') else 'ignore')
        if source_channel not in ('use','ignore','only','red','green','blue'):
            raise ValueError('Unsupported image channel: '+str(source_channel))
        prepared = textures.prepare(layer['path'],layer.get('srgb',False),color_space=layer.get('color_space',''),
                                    native8=textures.COLOURS if effect in textures.HEIGHTS else True,
                                    alpha=textures.FILLED if source_channel in ('use','only') else textures.PLAIN)
        tile_modes = {'repeat':0, 'edge':1, 'mirror':2, 'reset':3}
        tile_u = layer.get('tile_u', 'repeat' if layer.get('repeat',True) else 'edge')
        tile_v = layer.get('tile_v', tile_u)
        if tile_u not in tile_modes or tile_v not in tile_modes:
            raise ValueError('Unsupported texture repeat mode')
        coverage = None
        wrapped = tile_u != 'repeat' or tile_v != 'repeat'
        if wrapped:
            if '<UDIM>' in layer['path']:
                raise ValueError('UDIM tile addressing requires Repeat on both axes')
            wrapping = {'scale':vector([1,1] if coordinates else layer.get('scale',[1,1]),'Vec2'),
                        'tile_u':str(tile_modes[tile_u]), 'tile_v':str(tile_modes[tile_v])}
            if coordinates:
                wrapping.update(coordinates=coordinates,use_coordinates='true')
            if 'reset' in (tile_u,tile_v):
                coverage = node('ModoTextureMap',dict(wrapping,mode='6'))
            coordinates = node('ModoTextureMap',dict(wrapping,mode='5'))
        # An 8-bit sRGB image kept 8-bit is turned linear by MoonRay as it reads it (textures.native_gamma).
        attributes = {'texture':string(prepared),'gamma':textures.native_gamma(prepared),
            'wrap_around':'false' if wrapped else 'true',
            'scale':vector([1,1] if coordinates else layer.get('scale',[1,1]),'Vec2')}
        if coordinates:
            attributes.update(texture_coordinates='2', input_texture_coordinates=coordinates)
        alpha = node('ImageMap',dict(attributes,alpha_only='true'))
        if layer.get('procedural_alpha'):
            mask=node('ImageMap',dict(attributes,gamma='0',texture=string(textures.prepare(layer['procedural_alpha'],False,color_space='raw'))))
        if source_channel == 'use':
            mask = alpha
        if coverage:
            mask = node('ModoTextureMap',{'background':mask,'foreground':coverage,'blend':'1'}) if mask else coverage
        if source_channel == 'only':
            foreground = alpha
        else:
            foreground = node('ImageMap',attributes)
            # Colours that come multiplied by the alpha (textures.multiplied) are divided by it here, and the alpha then
            # applied once, as the layer is blended.
            foreground = node('ModoTextureMap',{'background':foreground,'foreground':alpha if source_channel=='use' and textures.multiplied(layer['path'],prepared) else rgb(1),'blend':'5'})
            flips = [bool(layer.get('flip_'+c)) for c in ('red','green','blue')]
            if any(flips):
                foreground = node('ModoTextureMap',{'background':foreground,
                    'foreground':rgb([-1 if flip else 1 for flip in flips]),'blend':'1'})
                foreground = node('ModoTextureMap',{'background':foreground,
                    'foreground':rgb([1 if flip else 0 for flip in flips]),'blend':'2'})
            if source_channel in ('red','green','blue'):
                foreground = node('ModoTextureMap',{'mode':'7','foreground':foreground,
                    'component':str(('red','green','blue').index(source_channel))})
    if layer.get('corrections'):
        from .texture_controls import emit as correct
        foreground=correct(foreground,layer['corrections'],node,number)
    # Bias and gain only where they are set: both clamp to 0 to 1 (RemapMap's clamp, ModoTextureMap's layerGain),
    # so written at a half they would cut an HDR image's brights, unlike the corrections (texture_controls.emit).
    if kind not in ('checker','noise') and layer.get('bias',.5)!=.5:
        foreground=node('RemapMap',{'input':foreground,'midpoint_bias':number(layer['bias'])})
    if kind not in ('checker','noise') and layer.get('gain',.5)!=.5:
        foreground=node('ModoTextureMap',{'mode':'8','foreground':foreground,'distance':number(layer['gain'])})
    if layer.get('invert'):
        foreground = node('ModoTextureMap',{'background':rgb(1),'foreground':foreground,'blend':'3'})
    if effect in ('normal','normalCoat') and named_basis:
        foreground=node('ModoTextureMap',{'mode':'13','foreground':foreground,'uv_name':string(coordinate_attribute(named_basis)),'tile_u':str({'repeat':0,'edge':1,'mirror':2,'reset':3}.get(layer.get('tile_u'),0)),'tile_v':str({'repeat':0,'edge':1,'mirror':2,'reset':3}.get(layer.get('tile_v'),0))})
    elif effect in ('normal','normalCoat') and normal_basis is not None:
        foreground=node('ModoTextureMap',{'mode':'13','foreground':foreground,'uv_affine':vector(normal_basis,'Vec4'),'uv_offset':vector(offset,'Vec2'),'tile_u':str({'repeat':0,'edge':1,'mirror':2,'reset':3}.get(layer.get('tile_u'),0)),'tile_v':str({'repeat':0,'edge':1,'mirror':2,'reset':3}.get(layer.get('tile_v'),0))})
    blend = layer.get('blend','normal')
    if blend=='normalblend' and effect in ('normal','normalCoat'):
        # Reoriented normal mapping: preserve both tangent-space directions.
        t=node('OpMap',{'operation':'0','op1':current[effect],'op1_factor':'2','op2':rgb([-1,-1,0])})
        u=node('OpMap',{'operation':'2','op1':foreground,'op2':rgb([-2,-2,2])})
        u=node('OpMap',{'operation':'0','op1':u,'op2':rgb([1,1,-1])})
        dot=node('OpMap',{'operation':'8','op1':t,'op2':u})
        z=node('ModoTextureMap',{'mode':'7','foreground':t,'component':'2'})
        factor=node('ModoTextureMap',{'background':dot,'foreground':z,'blend':'5'})
        n=node('OpMap',{'operation':'2','op1':t,'op2':factor})
        n=node('OpMap',{'operation':'1','op1':n,'op2':u})
        n=node('OpMap',{'operation':'10','op1':n})
        foreground=node('OpMap',{'operation':'0','op1':n,'op1_factor':'.5','op2':rgb(.5)})
        blend='normal'
    if blend not in BLENDS:
        raise ValueError('Unsupported blend: '+blend)
    return foreground,mask,blend

# Whether the runtime being written for knows bump_step: set by rdla.scene_text from the scene it is given, and off
# for any that does not say so, since a MoonRay that does not know an attribute refuses the scene.
BUMP_STEP = False

# While a material is written (rdla), the Shader Tree displacements its layers make, in the order they are written:
# the last, the topmost, is the one MoonRay is given. None when no material is being written.
DISPLACEMENT = None


def zero_height(binding, lines):
    """Whether a displacement's height (a binding written into lines) is zero everywhere: layers that only blend black
    over black (a layer whose image is missing is black). Modo moves nothing then, and MoonRay would still tessellate
    every mesh of the material at its mesh resolution and make its normals anew for it."""
    import re
    if binding.strip() in ('0', '0.0'):
        return True
    global _BODIES
    if _BODIES is None or _BODIES[0] is not lines or _BODIES[1] != len(lines):
        _BODIES = (lines, len(lines), _bodies(lines))
    bodies = _BODIES[2]
    seen = {}

    def zero(node):
        if node in seen:
            return seen[node]
        seen[node] = False
        klass, attributes = bodies.get(node, (None, None))
        if klass != 'ModoTextureMap':
            return False
        for attribute in attributes:
            pair = re.match(r'\["(\w+)"\]\s*=\s*(.+?),?$', attribute)
            if not pair:
                return False
            key, value = pair.groups()
            if key in ('blend', 'opacity'):
                continue
            if key not in ('background', 'foreground'):
                return False  # an image, a pattern or a setting of its own: not known to be black
            bound = re.match(r'bind\(\w+\("([^"]+)"\)', value)
            if bound:
                if not zero(bound.group(1)):
                    return False
            elif value.strip() not in _ZERO:
                return False
        seen[node] = True
        return True

    bound = re.match(r'\s*bind\(\w+\("([^"]+)"\)', binding)
    return bool(bound) and zero(bound.group(1))


_ZERO = {'0', '0.0', 'Rgb(0, 0, 0)', 'Rgb(0.0, 0.0, 0.0)'}
# The objects read from a scene's lines (zero_height), read again when more lines are written: the list, its length then,
# the objects.
_BODIES = None


def _bodies(lines):
    """Each object written in lines, by name: its class and its attribute lines."""
    import re
    bodies = {}
    name = None
    for line in '\n'.join(lines).splitlines():
        start = re.match(r'\s*(?:\w+\[[^\]]*\]\s*=\s*)?(\w+)\("([^"]+)"\)\s*\{\s*$', line)
        if start:
            name = start.group(2)
            bodies[name] = (start.group(1), [])
        elif name is not None:
            if line.strip() == '}':
                name = None
            else:
                bodies[name][1].append(line.strip())
    return bodies


def defaults_for(material):
    defaults = {**{key:0 for key in textures.INTERNAL_EFFECTS}, 'diffCol':material.get('color',[.5,.5,.5]),
        # Modo's own roughness, where the material's has been turned into that of MoonRay's lobe: the layers over it are Modo's too.
        'rough':material.get('raw_roughness',material.get('roughness',.4)),
        'metallic':material.get('metallic',0),'specCol':material.get('specular',[.04]*3),
        'lumiCol':material.get('emission',[0]*3),'coatAmt':material.get('clearcoat',0),
        'coatRough':material.get('clearcoat_roughness',.01),'tranAmt':material.get('transmission',0),
        'tranCol':material.get('transmission_color',[1]*3),'tranRough':material.get('refraction_roughness',0),
        'normal':[.5,.5,1], 'normalCoat':[.5,.5,1], 'coatBump':0, 'diffRough':material.get('diffuse_roughness',0), 'bump':0, 'layerMask':1, 'groupMask':1, 'aniso':material.get('anisotropy',0),
        'subsCol':material.get('subsurface_color',[1,1,1]), 'subsAmt':material.get('subsurface_amount',0),
        'diffAmt':material.get('diffuse_amount',1), 'specAmt':material.get('specular_amount',1),
        'lumiAmt':material.get('emission_amount',1), 'dissolve':1-material.get('presence',1),
        'displace':material.get('displacement_value',0), 'stencil':0}
    for effect, raw, amount in [('diffCol','raw_color','diffuse_amount'),
                                ('specCol','raw_specular','specular_amount'),
                                ('lumiCol','raw_emission','emission_amount')]:
        gain = material.get(amount, 1)
        defaults[effect] = material.get(raw, [v/gain if gain else 0 for v in defaults[effect]])
    defaults["ior"] = material.get("ior",1.5)
    return defaults


LUMINOUS = ('lumiCol', 'lumiAmt')


def glows_whole(layers):
    """Whether a material's (or a stack's) rows can be blended by their glow whole: no layer sets the Luminous Color
    or the Luminous Amount on its own, which would need the two apart."""
    from . import textures
    return not any(textures.EFFECT_ALIASES.get(layer.get('effect'),layer.get('effect')) in LUMINOUS
                   for layer in layers or () if layer.get('kind')!='materialBase')


def glow_whole(defaults):
    """A material row's glow as one colour, its Luminous Color times its Luminous Intensity, at an amount of 1: the
    same glow on its own, and blended by a mask or an opacity as Modo blends it. Blended apart and multiplied after,
    Modo's own material (white at Intensity 0) under one of the car's imported ones (black at Intensity 1) glowed a
    quarter white where a Group Mask was half on (a tester's tyre: a white border along a soft mask's edge)."""
    amount=defaults.get('lumiAmt',1)
    colour=defaults.get('lumiCol',[0,0,0])
    defaults['lumiCol']=[c*amount for c in colour] if isinstance(colour,(list,tuple)) else colour*amount
    defaults['lumiAmt']=1
    return defaults


def absorption_values(material):
    from .absorption import enabled
    active=enabled(material)
    return {'tranCol':material.get('transmission_color',[1,1,1]) if active else [1,1,1],
            'absorptionDensity':1/material['absorption_distance'] if active else 0}
