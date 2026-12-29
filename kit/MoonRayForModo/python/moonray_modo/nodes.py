# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Scene-owned node graphs compiled to the installed MoonRay shaders."""
import copy
import math
from . import shader_library,coordinates,map_library

MAPS={
 'constant':{'value':('Rgb',[.5,.5,.5])},
 'texcoord':{'index':('Int',0),'uv_map':('String','')},
 'swizzle':{'in':('Rgb',[0,0,0]),'channels':('String','rgb'),'index':('Int',0)},
 'combine':{'in1':('Float',0),'in2':('Float',0),'in3':('Float',0)},
 'clamp':{'in':('Rgb',[0,0,0]),'low':('Rgb',[0,0,0]),'high':('Rgb',[1,1,1])},
 'image':{'file':('String',''),'srgb':('Bool',True),'color_space':('String',''),'uv_map':('String',''),'scale':('Vec2f',[1,1]),'channel':('Int',0),'texcoord':('Vec3f',[0,0,0]),'uaddressmode':('String','periodic'),'vaddressmode':('String','periodic'),'default':('Rgb',[0,0,0]),'filtertype':('String','linear'),'invert':('Bool',False),
           # An image sequence (shader_tree_clips): file is its pattern (seq.[####].png), the frame's file found as the scene is read.
           'sequence':('Bool',False),'first_frame':('Int',1),'last_frame':('Int',1),'start_frame':('Int',0),'end_behavior':('String','hold')},
 'multiply':{'in1':('Rgb',[1,1,1]),'in2':('Rgb',[1,1,1])},
 'add':{'in1':('Rgb',[0,0,0]),'in2':('Rgb',[0,0,0])},
 'subtract':{'in1':('Rgb',[0,0,0]),'in2':('Rgb',[0,0,0])},
 'divide':{'in1':('Rgb',[1,1,1]),'in2':('Rgb',[1,1,1])},
 'mix':{'bg':('Rgb',[0,0,0]),'fg':('Rgb',[1,1,1]),'mix':('Float',.5)},
 'checker':{'color1':('Rgb',[0,0,0]),'color2':('Rgb',[1,1,1]),'scale':('Vec2f',[8,8])},
 'normalmap':{'in':('Rgb',[.5,.5,1]),'linear':('Bool',True),'scale':('Float',1),'basis_mode':('Int',0),'uv_map':('String',''),'basis_scale':('Vec2f',[1,1]),'basis_rotation':('Float',0),'basis_offset':('Vec2f',[0,0])},
 # A bump map: a height (an image, mostly) turned into a shading normal, as a Shader Tree Bump layer with the
 # material's Bump Amplitude; step, where it is not 0, is how far apart in UV the height is read.
 'bump':{'height':('Float',0),'amplitude':('Float',.005),'step':('Float',0),'normal':('Rgb',[.5,.5,1])},
 # The kit's helper nodes for what a Shader Tree layer does (shader_tree_transfer makes them; they are in the node list
 # under Modo Shader Tree). Modo Blend: one layer laid over what is beneath it, by Modo's blend modes, its opacity and
 # a mask, as the kit's ModoTextureMap lays Shader Tree layers (graph.bindings).
 'modo_blend':{'bg':('Rgb',[0,0,0]),'fg':('Rgb',[1,1,1]),'blend':('Int',0),'opacity':('Float',1),'mask':('Float',1)},
 # Modo Procedural: a Modo procedural texture through the object (Modo's Solid projection), as the kit's
 # ModoProceduralMap draws a Shader Tree procedural layer; or, with a gradient, a Modo Gradient layer as the kit's ramp
 # draws it (gradients.emit), its Input wired to what it reads where that is a channel beneath it.
 'modo_procedural':{'pattern':('Int',0),'type':('Int',0),'settings':('FloatVector',[0.0]*22+[.5,.5]),'color1':('Rgb',[0,0,0]),
                    'color2':('Rgb',[1,1,1]),'alpha1':('Float',1),'alpha2':('Float',1),
                    'rows':('FloatVector',[1.0,0,0,0, 0,1.0,0,0, 0,0,1.0,0]),'output':('Int',0),'process':('Bool',False),
                    'input':('Rgb',[0,0,0]),'gradient':('String','')},
 # Modo Projection: texture coordinates laid on as a Shader Tree layer's Texture Locator lays them (UV with its repeats,
 # offset and turn, Planar, Cubic, Spherical, Cylindrical or Front), worked out on the meshes as the kit works them out
 # for Shader Tree layers (coordinates), and read back by the image wired to it.
 'modo_projection':{'projection':('String','uv'),'uv_map':('String',''),'axis':('Int',2),
                    'locator_matrix':('FloatVector',[1.0,0,0,0, 0,1.0,0,0, 0,0,1.0,0, 0,0,0,1.0]),
                    'uv_matrix':('FloatVector',[1.0,0,0,0,1.0,0]),'rotation':('Float',0),'scale':('Vec2f',[1,1])},
 # An Environment's graph (shader_tree_environment): its output, and what its Shader Tree layers become, laid over one
 # another by Modo Blend nodes. The kit composes them into the environment's picture as it composes the layers
 # (environment_layers), for MoonRay, XPU2 and MoonLightIPR alike; they draw nothing on a surface.
 'modo_environment':{'color':('Rgb',[0,0,0])},
 'modo_environment_image':dict({'file':('String',''),'color_space':('String','(default)'),'alpha':('String','use'),'swizzling':('Bool',False),
                                'rgba':('String','use'),'gamma':('Float',1),'brightness':('Float',1),'contrast':('Float',1),'low':('Float',0),
                                'high':('Float',1),'flip_red':('Bool',False),'flip_green':('Bool',False),'flip_blue':('Bool',False),
                                'invert':('Bool',False)},**{
     'locator':('String',''),'projection':('String','spherical'),'axis':('Int',1),
     'locator_matrix':('FloatVector',[1.0,0,0,0, 0,1.0,0,0, 0,0,1.0,0, 0,0,0,1.0]),'wrap':('Vec2f',[1,1]),'uv_rotation':('Float',0),
     'uv_matrix':('FloatVector',[1.0,0,0,0,1.0,0]),'tile_u':('String','repeat'),'tile_v':('String','repeat'),'hardness':('Float',0),
     'random_offset':('String','none')}),
 'modo_environment_sky':{'type':('String','grad4'),'zenith':('Rgb',[.12,.29,.66]),'sky':('Rgb',[.75,.84,1]),'ground':('Rgb',[.33,.3,.27]),
                         'nadir':('Rgb',[.12,.1,.08]),'sky_exponent':('Float',4),'ground_exponent':('Float',4),'sun':('String',''),
                         'normalize':('Bool',False),'gamma':('Float',1),'albedo':('Rgb',[.2,.2,.2]),'disc':('Float',1),
                         'inscatter':('Float',0),'invert':('Bool',False)},
 'modo_environment_procedural':{'kind':('String','grid'),'pattern':('String','square'),'width':('Float',.1),'transition':('Float',0),
                                'bias':('Float',.5),'gain':('Float',.5),'color1':('Rgb',[0,0,0]),'color2':('Rgb',[1,1,1]),
                                'alpha1':('Float',1),'alpha2':('Float',1),'invert':('Bool',False),
     'locator':('String',''),'projection':('String','spherical'),'axis':('Int',1),
     'locator_matrix':('FloatVector',[1.0,0,0,0, 0,1.0,0,0, 0,0,1.0,0, 0,0,0,1.0]),'wrap':('Vec2f',[1,1]),'uv_rotation':('Float',0),
     'uv_matrix':('FloatVector',[1.0,0,0,0,1.0,0]),'tile_u':('String','repeat'),'tile_v':('String','repeat'),'hardness':('Float',0),
     'random_offset':('String','none')},
}
ENVIRONMENT_NODES=('modo_environment','modo_environment_image','modo_environment_sky','modo_environment_procedural')
MODO_BLENDS=('Normal','Multiply','Add','Subtract','Screen','Divide','Difference','Darken','Lighten','Overlay','Hard Light','Exclusion',
             'Soft Light','Color Dodge','Color Burn')
MODO_PROJECTIONS=('uv','planar','cubic','spherical','cylindrical','front')
# The Modo Texture node: one Shader Tree layer, as Modo shows it (modo_texture).
from . import modo_texture as _texture
MAPS[_texture.KIND]=_texture.schema()
MODO_NODES=(_texture.KIND,'modo_blend','modo_procedural','modo_projection')+ENVIRONMENT_NODES
# Masks, vertex maps, falloffs and drivers as nodes (shader_tree_masks).
from . import shader_tree_masks as _masks
MAPS.update(_masks.SCHEMAS)
MODO_NODES=MODO_NODES+_masks.NODES
NORMAL_NODES=('normalmap','bump')
# The ocean (ocean.py): a vector texture of the waves, wired into a Vector Displacement node's Vector, and its foam as a
# map, both made from the same settings. Neither reaches an engine as itself: expand_ocean() makes them images of the
# tile the kit works out for the frame.
from . import ocean as _ocean
_OCEAN_TYPES={'repeat':'Vec2f','fit_to_mesh':'Bool','tiles_across':'Float','resolution':'Int','wind_speed':'Float','wind_direction':'Float',
              'wave_height':'Float','choppiness':'Float','small_waves':'Float','wind_alignment':'Float','against_wind':'Float',
              'depth':'Float','seed':'Int','time_scale':'Float','time_offset':'Float','loop':'Float','foam_threshold':'Float','cascades':'Bool',
              'swell_height':'Float','swell_length':'Float','swell_direction':'Float','crest_start':'Float'}
MAPS['ocean']={key:(_OCEAN_TYPES[key],value) for key,value in _ocean.DEFAULTS.items()}
MAPS['ocean_foam']=dict(MAPS['ocean'])
MAPS['ocean_crest']=dict(MAPS['ocean'])
OCEAN_NODES=('ocean',)+_ocean.MASK_NODES
OCEAN_COMMENTS={
    'tiles_across':'How many tiles cover the mesh across its U, where Fit to Mesh is on: 10 lays ten tiles across it, whatever its size; as many along V as keep them square. The waves scale with the mesh.',
    'repeat':"How many 80 m tiles across the surface's UVs, where Fit to Mesh is off (a 400 m plane with UVs 0 to 1: 5 for waves of their true size).",
    'fit_to_mesh':"Lays the tiles on by the meshes the material is on: Tiles Across of them across the mesh, the whole sea scaled to them, whatever the mesh's size, its UVs and its scale. Off, Repeat lays 80 m tiles.",
    'resolution':'Points across one tile: more is finer detail. 64, 128, 256, 512 or 1024.',
    'wind_speed':'The wind, in metres a second: it sets how big the waves are and how long the longest ones are.',
    'wind_direction':'Where the wind blows, in degrees from U towards V.',
    'wave_height':"The waves' height, times a fully developed sea's for this wind (1: about 2 m from trough to crest at 10 m/s).",
    'choppiness':'How far the crests are pushed together sideways, sharpening them; 0 keeps them round.',
    'small_waves':'Waves shorter than this, in metres, fade out.',
    'wind_alignment':'How closely the waves follow the wind: more makes them run in lines across it.',
    'against_wind':'What is left of the waves running against the wind (0 to 1).',
    'depth':"The water's depth in metres; 0 is deep water. Shallow water slows the long waves.",
    'seed':'Another seed, another sea with the same settings.',
    'time_scale':"The ocean's time is the scene's times this, plus the offset.",
    'time_offset':"Seconds added to the ocean's time.",
    'loop':'Seconds after which the waves repeat, for a looping animation; 0 never.',
    'foam_threshold':'Foam where the surface is squeezed below this (1 is untouched): more makes more foam.',
    'cascades':"Breaks up the waves' repetition: the sea over four tiles of unrelated sizes, each turned its own way and holding its own lengths of wave, so that its pattern never repeats in sight. Off, one tile, which repeats.",
    'swell_height':"A swell: one long, regular wave running through the sea, as from a storm far away, this high from trough to crest in metres; 0 for none. The sea's Choppiness sharpens its crests too.",
    'swell_length':"The swell's length from crest to crest, in metres. Longer swells run faster, as real ones do.",
    'crest_start':"Ocean Crest only: its mask starts where the surface stands this share of the waves' height up (0 to under 1), rising to 1 at their highest. Lower lights more of each wave.",
    'swell_direction':"Where the swell runs, in degrees from U towards V, as Wind Direction: the same angle runs with the wind's waves."}

from .math_nodes import SCHEMAS as MATH_SCHEMAS
MAPS.update(MATH_SCHEMAS)

def specs(kind):
    from . import procedural_nodes
    if procedural_nodes.is_kind(kind): return procedural_nodes.specs(kind)
    if kind in shader_library.catalog(): return shader_library.catalog()[kind]['attributes']
    if kind in map_library.catalog():return map_library.catalog()[kind]['attributes']
    if kind not in MAPS: raise ValueError('Unsupported node type: '+str(kind))
    result={key:{'name':key,'type':value[0],'default_value':value[1],
                  'flags':'FLAGS_BINDABLE' if key not in ('file','srgb','linear','color_space','uv_map','scale','channel','channels','index','doclamp','uaddressmode','vaddressmode','default','filtertype','basis_mode','basis_scale','basis_rotation','basis_offset','amplitude','step','sequence','first_frame','last_frame','start_frame','end_behavior') and not (kind in MODO_NODES and key not in ('bg','fg','opacity','mask','input')+_masks.BINDABLE.get(kind,())+((('bg','mask','input')) if kind==_texture.KIND else ()) and (kind,key)!=('modo_environment','color')) and not (kind=='modo_mask') else ''} for key,value in MAPS[kind].items()}
    if kind=='normalmap':
        result['linear']['comment']=("Reads the image feeding it as linear data, whatever its own sRGB switch says, as Modo "
                                     "asks to when a texture is set to Normal: a normal map read as sRGB bends every normal "
                                     "and darkens surfaces at grazing angles. Off: the image as its node reads it.")
        result['basis_mode']['enum']={'Connected image UVs':0,'Explicit UV basis':1,'Primary shading basis':2}
        result['basis_rotation']['comment']='UV basis rotation in degrees; used only with Explicit UV basis.'
    if kind=='image':
        result['sequence']['comment']="File is an image sequence's pattern, its frame number as a run of # in brackets (seq.[####].png): each frame reads its own file, as Modo's image sequence clip does."
        result['start_frame']['comment']='The scene frame at which the sequence shows its First Frame.'
        result['end_behavior']['comment']="Before and after its frames: hold (the first and last), repeat or pingpong, as Modo's End Behavior."
    if kind=='modo_blend':
        result['blend']['enum']={name:i for i,name in enumerate(MODO_BLENDS)}
        result['bg']['comment']='What is beneath: the channel as the layers under this one leave it.'
        result['fg']['comment']='The layer: an image, a procedural, a colour.'
        result['opacity']['comment']="The layer's opacity, 0 to 1, as a Shader Tree layer's."
        result['mask']['comment']="Where the layer is laid on: its image's alpha, a Layer Mask. Times the opacity."
    if kind=='modo_procedural':
        from . import procedurals
        # Modo's own patterns, every Enhance: Modo texture, the Waveforms (as processes, 420 on), Process (401) and
        # RegionalHSV (400): each by its name, its number as modo_patterns.h has it.
        found=dict(procedurals.PATTERNS)
        found.update({kind:number for kind,(number,_,_) in procedurals.ENHANCE.items() if isinstance(kind,str)})
        found.update({'val.Waveforms_%s.RJJ (process)'%name:420+i for i,name in enumerate(procedurals.WAVEFORMS)})
        found.update({'process':401,'val.Process_RegionalHSV.RJJ':400})
        result['pattern']['enum']=found
        result['output']['enum']={'Colour':0,'Alpha':1}
        result['settings']['comment']="The pattern's own settings, as the kit reads them from a Shader Tree layer (procedurals.MAP_SETTINGS); the last two are its bias and gain."
        result['rows']['comment']="The texture's place: three rows that take a point of the world into the texture's space (its Texture Locator's)."
        result['input']['comment']='For a process or a gradient on a channel: the channel beneath, which it reads.'
        result['gradient']['comment']='A Modo Gradient layer, as the kit reads one (gradients.capture), in place of a pattern.'
    if kind=='modo_projection':
        result['projection']['enum']={name.title():name for name in MODO_PROJECTIONS}
        result['axis']['enum']={'X':0,'Y':1,'Z':2}
        result['locator_matrix']['comment']="The Texture Locator's world matrix (Planar, Cubic, Spherical, Cylindrical)."
        result['uv_matrix']['comment']="The locator's UV transform (a b c d e f: u' = a u + b v + c, v' = d u + e v + f), then Rotation (radians) and Scale."
    if kind in _masks.NODES:_masks.annotate(kind,result)
    if kind==_texture.KIND:
        _texture.annotate(result)
        for key in ('opacity',):result[key]['flags']=''
    if kind in ENVIRONMENT_NODES:
        from .shader_tree_environment import describe
        describe(kind,result)
    if kind=='bump':
        result['normal']['comment']='A normal map beneath the bump (an image read as a normal map), as a Shader Tree Normal layer under a Bump layer.'
        result['height']['comment']='The height: wire a greyscale image (or any texture) here; white is raised, black is sunk.'
        result['amplitude']['comment']="How high white stands above black, in scene units, as Modo's Bump Amplitude (5 mm by default)."
        result['step']['comment']='How far apart in UV the height is read; 0 reads it a thousandth of the UVs apart.'
    if kind in OCEAN_NODES:
        # Settings, not inputs: the tile is worked out from them before the render.
        for key,spec in result.items():
            spec['flags']='';spec['comment']=OCEAN_COMMENTS[key]
        result['resolution']['enum']={str(n):n for n in _ocean.RESOLUTIONS}
    return result


def category(kind):
    if kind in shader_library.catalog(): return 'material'
    if map_library.catalog().get(kind,{}).get('type')=='Displacement':return 'displacement'
    return 'normal' if kind in NORMAL_NODES or map_library.catalog().get(kind,{}).get('type')=='NormalMap' else 'map'


def connectable(kind,key):
    spec=specs(kind)[key]
    return (spec['type']=='SceneObject*' and spec.get('interface','') in ('INTERFACE_MAP','INTERFACE_NORMALMAP','INTERFACE_MATERIAL','INTERFACE_DWABASELAYERABLE','INTERFACE_HAIRLAYERABLE','INTERFACE_DISPLACEMENT')) or 'FLAGS_BINDABLE' in spec.get('flags','')


def drawn(graph,shown,identity):
    """The node the graph editor draws for identity, given the node as effective() made it (shown): a Modo procedural as
    its own kind, with its own settings and inputs, as the graph holds it. Drawn as the Modo Procedural node effective()
    turns it into, it had that node's Input socket, which its own kind has not: the socket's colour was looked up there,
    and the node "could not be drawn" (the user, 2026-12-02: listed, but no node made)."""
    held=(graph.get('nodes') or {}).get(identity)
    from . import procedural_nodes
    return held if isinstance(held,dict) and procedural_nodes.is_kind(held.get('type')) else shown


def drawn_nodes(graph):
    """Every node as the graph editor draws and lists it (drawn): its settings panel lists a Modo procedural's own
    settings, as Modo's form has them, not the Modo Procedural node it becomes (pattern, a list of settings, rows...)."""
    return {identity:drawn(graph,node,identity) for identity,node in effective(graph)['nodes'].items()}


def title(kind):
    """A node kind's name on its node and in its settings: a Modo procedural by Modo's name (Organic - Cellular)."""
    from . import procedural_nodes
    return procedural_nodes.label(kind) if procedural_nodes.is_kind(kind) else kind


def setting_label(kind,key):
    """An input's or setting's name as the editor shows it: the label its spec gives (a procedural's, as Modo's form)."""
    try:label=specs(kind).get(key,{}).get('label')
    except Exception:label=None
    return label or key.replace('_',' ')


def effective(graph):
    if not isinstance(graph,dict) or graph.get('version')!=1: raise ValueError('Unsupported node graph version')
    result=copy.deepcopy(graph)
    if not isinstance(result.get('nodes'),dict) or len(result['nodes'])>1000: raise ValueError('Node graph requires at most 1000 nodes')
    # Modo's procedural textures as graph nodes (procedural_nodes): each the Modo Procedural node its Shader Tree reader
    # makes, which every engine draws.
    from . import procedural_nodes
    for identity,node in list(result['nodes'].items()):
        if isinstance(node,dict) and procedural_nodes.is_kind(node.get('type')):
            result['nodes'][identity]=procedural_nodes.expand(node)
    for node in result['nodes'].values():
        # An Ocean node's Size, which it no longer has (ocean.FITTED_SIZE): left out of graphs saved with it.
        if node.get('type') in OCEAN_NODES and isinstance(node.get('parameters'),dict):node['parameters'].pop('size',None)
        # A switch's first input was once kept as its unnumbered name (input), which MoonRay does not have: input0.
        try:schema=specs(node['type'])
        except Exception:continue
        for group in ('parameters','inputs'):
            if node.get(group):node[group]=shader_library.numbered(schema,node[group]) if group=='parameters' else {
                (k+'0' if k not in schema and k+'0' in schema else k):v for k,v in node[group].items()}
    for override in result.get('overrides',[]):
        if not override.get('enabled',True): continue
        node=result['nodes'].get(override.get('node'))
        if node is None: raise ValueError('Override target is missing')
        for key,value in override.get('parameters',{}).items():
            node.setdefault('parameters',{})[key]=value
            node.setdefault('inputs',{}).pop(key,None)
        for key,value in override.get('inputs',{}).items():
            if value is None: node.setdefault('inputs',{}).pop(key,None)
            else: node.setdefault('inputs',{})[key]=value
    return linear_normal_images(result)


def linear_normal_images(graph):
    """A Normal Map node's image read as linear data where its Linear switch is on (as it is unless turned off): the
    image node's sRGB off and its colour space raw, for MoonRay, XPU2 and MoonLightIPR alike (the user, 2026-12-01:
    normal maps left sRGB gave black outlines at the Fresnel angle; Modo asks to make a texture linear when it is set to
    Normal). graph is effective()'s own copy."""
    for node in graph['nodes'].values():
        if node.get('type')!='normalmap' or not (node.get('parameters') or {}).get('linear',True):continue
        source=normal_image(graph,(node.get('inputs') or {}).get('in'))
        if source.get('type')=='image':
            params=source.setdefault('parameters',{})
            params['srgb']=False
            params['color_space']='raw'
    return graph


def has_ocean(scene):
    """Whether any material of a snapshot has an Ocean node, whose waves move with the time."""
    for material in (scene.get('materials') or {}).values():
        for row in (material.get('material_stack') or [material]) if isinstance(material,dict) else ():
            graph=row.get('node_graph') if isinstance(row,dict) else None
            if isinstance(graph,dict) and any(isinstance(n,dict) and n.get('type') in OCEAN_NODES for n in (graph.get('nodes') or {}).values()):
                return True
    return False


def expand_ocean(graph):
    """The graph as the engines take it: each Ocean node an image of the ocean tile's displacement (red the push along U,
    green the height, blue the push along V), for a Vector Displacement node's Vector in tangent space (its default), each
    Ocean Foam node an image of its foam, read through the surface's UVs that many tiles across (ocean.py). A Vector
    Displacement fed by an Ocean node gets the bound padding the waves need, where its own is less. An Ocean node set as
    the displacement output itself, as graphs before 2026-11-13 had it, is still a VectorDisplacement of its own. The tile is the frame's while a scene is written (ocean.CONTEXT); otherwise only its name is
    known, and an image not made yet reads as nothing. Off in MoonRay Source Overrides (native.ocean), the ocean is flat.
    graph is an effective() graph, changed in place and returned."""
    members=graph.get('nodes',{})
    oceans=[key for key,node in members.items() if node.get('type') in OCEAN_NODES]
    if not oceans:return graph
    from .native import ocean as ocean_switch
    on=ocean_switch()
    # A foam node with no settings of its own follows the graph's Ocean node (the first, by name).
    leading=next((members[key].get('parameters') or {} for key in sorted(oceans) if members[key].get('type')=='ocean'),{})
    for key in oceans:
        node=members[key];own=node.get('parameters') or {}
        # A mask node with no wave settings of its own (Crest Start at most) follows the Ocean node's waves.
        mask=node['type'] in _ocean.MASK_NODES
        crest_node=node['type']=='ocean_crest'
        value=_ocean.settings(dict(leading,**own) if mask and not set(own)-set(_ocean.CREST_KEYS) else own)
        # The sea's tiles: four of unrelated sizes where Cascades is on (ocean.cascade_values), each its share of the
        # waves, else the one; each made for the frame (ocean.tile).
        parts=_ocean.cascade_values(value) if on else [value]
        foam_node=node['type']=='ocean_foam'
        # The swell (ocean.swell_values), first, its tile added to the displacement and its crests to the crest mask; it
        # has no foam of its own. The finest tile stays last, for the split below.
        if on and not foam_node:parts=_ocean.swell_values(value)+parts
        images=[]
        for part in parts:
            displacement,foam,slope=_ocean.tile(part) if on else (None,None,None)
            # MoonRay's own ImageMap of the tile, read as it is (no sRGB, no alpha: the kit's image node divided by an alpha
            # these images have not, which threw the sea out of view and put foam everywhere), repeated across the
            # surface's first UV map: a cascade's tile the sea's repeats times as many of it as fit in one of the sea's.
            ratio=_ocean.FITTED_SIZE/float(part['size'])
            path=str(_ocean.crest_tile(part,value) if crest_node and on else foam if foam_node else displacement or '')
            image=({'type':'ImageMap','parameters':{'texture':path,'gamma':0,'wrap_around':True,
                                                    'scale':[r*ratio for r in value['repeat']]},'inputs':{}}
                   if on else {'type':'constant','parameters':{'value':[0.0,0.0,0.0]},'inputs':{}})
            if on and part.get('turn'):
                # The cascade's tiles turned on the surface, about 0 (ocean.TURNS); its pushes are written turned back.
                image['parameters'].update(rotation_angle=float(part['turn']),rotation_center=[0.0,0.0])
            # The surface's slope beside it, which MoonRay does not read (it splits the surface as finely as the pixels)
            # and MoonLightIPR's shading does, for waves finer than a mesh's vertices are apart (moonlightipr_materials).
            if on and not mask:image['_slope']=str(slope)
            images.append((part,image))
        if on and not mask:
            # Told how finely MoonRay dices its surfaces (ocean.spaced, for MoonRay's scene only): split_ocean gives MoonRay
            # the waves it can follow as the displacement, the rest as a normal map. Of the cascades, the finest is split
            # (its tile is a fraction of the sea's, so its spacing is a larger share of it); the longer ones it can dice.
            part,image=images[-1]
            spacing=float(node.get('_spacing') or 0.0)*_ocean.FITTED_SIZE/float(part['size'])
            cycles=_ocean.cutoff(spacing,value['resolution'])
            if cycles:image['_split']={'value':part,'cycles':cycles}
        if len(images)==1:
            image=images[0][1]
        else:
            # The cascades together: their displacements added, their foams screened (a + (1 - a) b, never above 1).
            names=[]
            for index,(part,held) in enumerate(images):
                name=key+'__cascade%d'%index
                while name in members:name+='_'
                members[name]=held;names.append(name)
            top=names[0]
            for index,name in enumerate(names[1:],1):
                joined=key+'__together%d'%index
                while joined in members:joined+='_'
                members[joined]=({'type':'mix','parameters':{'bg':[0.0,0.0,0.0],'fg':[1.0,1.0,1.0],'mix':0.0},'inputs':{'bg':top,'mix':name}}
                                 if mask else {'type':'add','parameters':{},'inputs':{'in1':top,'in2':name}})
                top=joined
            image=members.pop(top)
        if mask:
            members[key]=dict(image,position=node.get('position'))
            if len(images)>1:
                # A Mix the foam drives (the water's colour, its roughness): a Mix for each cascade's foam over the one
                # before, which is the screened foam's (bg + (fg - bg)(1 - (1-a)(1-b)...)) and what MoonLightIPR draws
                # as rows without baking the graph; the screened node stays for anything else that reads the foam.
                tiles=[name for name in members if name.startswith(key+'__cascade') and members[name].get('type')=='ImageMap']
                for user_key,user in list(members.items()):
                    if user.get('type') not in ('mix','lerp') or (user.get('inputs') or {}).get('mix')!=key:continue
                    params=dict(user.get('parameters') or {});inputs=dict(user.get('inputs') or {})
                    below=inputs.get('bg')
                    for index,tile_key in enumerate(tiles):
                        last=index==len(tiles)-1
                        step=user_key if last else user_key+'__foam%d'%index
                        while not last and step in members:step+='_'
                        wired={'mix':tile_key}
                        if below is not None:wired['bg']=below
                        if 'fg' in inputs:wired['fg']=inputs['fg']
                        members[step]=dict(user,parameters=dict(params,mix=0.0),inputs=wired) if last else \
                            {'type':user['type'],'parameters':dict(params,mix=0.0),'inputs':wired}
                        below=step
            continue
        # Fitted to a mesh (ocean.fitted): the sea made at its Size, scaled whole to the tiles laid on the mesh.
        scale=float(node.get('_scale',1.0)) if on else 1.0
        if not (scale>0 and math.isfinite(scale)):scale=1.0
        reach=_ocean.reach(value)*scale if on else 0.0
        if graph.get('displacement')!=key:
            # A vector texture: the tile itself, and room for the waves in the Vector Displacements it feeds.
            members[key]=dict(image,position=node.get('position'))
            # An Ocean Plane's fade toward the horizon, for MoonRay's scene (fade_ocean).
            if node.get('_fade'):members[key]['_fade']=node['_fade']
            for other in members.values():
                if other.get('type')=='VectorDisplacement' and (other.get('inputs') or {}).get('vector')==key:
                    held=other.setdefault('parameters',{})
                    factor=float(str(held.get('factor',1.0)).rstrip('f') or 1.0)
                    if scale!=1.0:held['factor']=factor*scale
                    if float(str(held.get('bound_padding',0.0)).rstrip('f') or 0.0)<reach*abs(factor):held['bound_padding']=reach*abs(factor)
            continue
        tile=key+'__ocean_tile'
        while tile in members:tile+='_'
        members[tile]=image
        # Red the push along U, green the height, blue the push along V (tnb: tangent, normal, bitangent).
        members[key]={'type':'VectorDisplacement','position':node.get('position'),
                      'parameters':{'source_space':0,'tangent_space_style':0,'factor':scale if on else 0.0,
                                    'bound_padding':reach},
                      'inputs':{'vector':tile} if on else {}}
    return graph


def split_ocean(graph,output):
    """An expanded graph as MoonRay takes an Ocean node told how finely MoonRay dices (expand_ocean's _split): the
    Vector Displacement it feeds reads the long waves only, and for the surface output the material's Input Normal, where
    nothing else feeds it, the shorter waves as a normal map (ocean.make_split). Changed in place and returned."""
    members=graph.get('nodes',{})
    for key,node in list(members.items()):
        held=node.get('_split')
        if not held:continue
        coarse,fine=_ocean.split_tile(held['value'],held['cycles'])
        # The Vector Displacements it feeds: straight, or through the adds that join an ocean's cascades.
        def reaches(source,depth=0):
            if source==key:return True
            held_node=members.get(source) or {}
            return depth<8 and held_node.get('type')=='add' and any(reaches(s,depth+1) for s in (held_node.get('inputs') or {}).values())
        fed=[k for k,other in members.items() if other.get('type')=='VectorDisplacement' and reaches((other.get('inputs') or {}).get('vector'))]
        if graph.get('displacement') not in fed:continue
        params=dict(node.get('parameters') or {})
        long_key=key+'__long'
        members[long_key]={'type':'ImageMap','parameters':dict(params,texture=str(coarse)),'inputs':{}}
        for other in list(members.values()):
            inputs=other.get('inputs') or {}
            for name,source in list(inputs.items()):
                if source==key and (other.get('type')=='add' or other.get('type')=='VectorDisplacement'):inputs[name]=long_key
        root=members.get(graph.get('root'))
        if output!='displacement' and root and 'input_normal' in specs(root['type']) and not (root.get('inputs') or {}).get('input_normal'):
            # MoonRay's own ImageNormalMap, in the frame of the surface's normal and its U: the same picture as the kit's
            # Normal Map node, at about half its cost a sample.
            mapped=key+'__short_normal'
            turned={'rotation_angle':params['rotation_angle'],'rotation_center':list(params.get('rotation_center',[0.0,0.0]))} \
                if params.get('rotation_angle') else {}
            if _ocean.normal_map_available():
                # The kit's ModoOceanNormalMap over an ImageMap of the tile, turned as its tile is: it keeps every mirror
                # reflection above the horizon, as on a real sea (MoonRay's ImageNormalMap let the ripples tip some
                # below it), at the strength that matches MoonLightIPR's sea (ocean.SHORT_WAVES_DIAL).
                image=key+'__short_image'
                members[image]={'type':'ImageMap','inputs':{},'parameters':dict({'texture':str(fine),'gamma':0,'wrap_around':True,
                                'scale':list(params.get('scale',[1.0,1.0]))},**turned)}
                members[mapped]={'type':'ocean_normal','inputs':{'input':image},'parameters':{'horizon':_ocean.HORIZON,'dial':_ocean.SHORT_WAVES_DIAL}}
            else:
                members[mapped]={'type':'ImageNormalMap','inputs':{},'parameters':dict({'tangent_space_normal_texture':str(fine),
                                 'wrap_around':True,'normal_encoding':0,'scale':list(params.get('scale',[1.0,1.0]))},**turned)}
            root.setdefault('inputs',{})['input_normal']=mapped
    return graph


def fade_ocean(graph):
    """An expanded graph as MoonRay takes an Ocean Plane's sea (expand_ocean's _fade, ocean_plane.fade): from where a
    pixel spans more wave than it can show, toward the horizon, its waves and its short waves' tilt fading out and its
    water growing rougher (ocean_plane.FADE_ROUGHNESS). MoonRay and XPU2 read the far waves whole, and the horizon went
    to dark speckle and a black line; MoonLightIPR averages each pixel's waves, and its far sea is a soft sheen of the
    sky, as this makes it. The fade follows the rows of the picture, not the metres: it is the start's distance over
    each point's (as far down the picture as the angle under the horizon goes), so it spreads evenly over the rows to
    the horizon; in metres it gathered in the last few rows, a band. A GradientMap gives the distance along the view
    over the ground (a share of _fade's far), an OpMap divides the start's share by it, another keeps it at most 1.
    Changed in place and returned."""
    members=graph.get('nodes',{})
    fades=[(key,node['_fade']) for key,node in list(members.items()) if node.get('_fade')]
    def fresh(name):
        while name in members:name+='_'
        return name
    for key,fade in fades:
        distance,share,faded=fresh(key+'__distance'),fresh(key+'__share'),fresh(key+'__fade')
        # The distance along the view, as a share of far: a hair above 0 at the camera, so the share below never divides
        # by nothing.
        members[distance]={'type':'GradientMap','inputs':{},'parameters':{'space':2,'start':list(fade['origin']),'end':list(fade['end']),
                           'falloff_type':2,'falloff_exponent':1.0,'color_A':[1e-4]*3,'color_B':[1.0]*3}}
        members[share]={'type':'OpMap','inputs':{'op2':distance},'parameters':{'operation':3,'op1':[float(fade['ratio'])]*3}}
        members[faded]={'type':'OpMap','inputs':{'op1':share},'parameters':{'operation':5,'op2':[1.0]*3}}
        def reaches(source,depth=0):
            if source==key:return True
            held=members.get(source) or {}
            return depth<8 and held.get('type') in ('add','multiply') and any(reaches(s,depth+1) for s in (held.get('inputs') or {}).values())
        for name,other in list(members.items()):
            inputs=other.get('inputs') or {}
            if other.get('type')=='VectorDisplacement' and reaches(inputs.get('vector')):
                held=fresh(name+'__faded')
                members[held]={'type':'multiply','parameters':{},'inputs':{'in1':inputs['vector'],'in2':faded}}
                inputs['vector']=held
            elif other.get('type')=='ocean_normal' and inputs.get('input'):
                held=fresh(name+'__faded')
                members[held]={'type':'mix','parameters':{'bg':[0.5,0.5,1.0],'fg':[0.5,0.5,1.0],'mix':0.0},
                               'inputs':{'fg':inputs['input'],'mix':faded}}
                inputs['input']=held
        root=members.get(graph.get('root'))
        if root is not None and fade.get('roughness') is not None:
            # The water rougher where its waves fade: the far sea a soft sheen, as each pixel's waves averaged are.
            inputs=root.setdefault('inputs',{})
            near=float((root.get('parameters') or {}).get('roughness',0.03) or 0.03)
            held=fresh(key+'__far_roughness')
            members[held]={'type':'mix','parameters':{'bg':[float(fade['roughness'])]*3,'fg':[near]*3,'mix':0.0},
                           'inputs':dict({'mix':faded},**({'fg':inputs['roughness']} if inputs.get('roughness') else {}))}
            inputs['roughness']=held
        members[key].pop('_fade',None)
    return graph


def rendered(graph):
    """What of a graph a render sees: its effective nodes that the output or the displacement reach, without where they
    stand in the editor or their labels. Moving a node, or adding one wired to nothing, leaves it as it was, and the
    preview has nothing to render again (a tester's preview restarted at each of them)."""
    result=effective(graph)
    members=result.get('nodes',{})
    reached=set()
    pending=[key for key in (result.get('root'),result.get('displacement')) if key in members]
    while pending:
        key=pending.pop()
        if key in reached:continue
        reached.add(key)
        for source in (members[key].get('inputs') or {}).values():
            if isinstance(source,str) and source in members:pending.append(source)
    kept={key:{k:v for k,v in members[key].items() if k not in ('position','label')} for key in reached}
    return {'root':result.get('root'),'displacement':result.get('displacement'),'nodes':kept}


# Each material's form as last rendered or about to be written over (material_form), by item identity: the graph editor
# puts a material's form here before it writes the material, so the preview can tell that write needs no new picture.
FORMS={}


def material_form(settings):
    """A material's MoonRay settings (properties.read) as a render sees them: each graph as rendered() has it."""
    import json
    settings=dict(settings)
    for key in ('node_graph','materialx_graph'):
        if settings.get(key):settings[key]=rendered(settings[key])
    return json.dumps(settings,sort_keys=True,default=str)


def validate(graph):
    g=expand_ocean(effective(graph));nodes=g['nodes']
    root=g.get('root')
    if root not in nodes or category(nodes[root]['type'])!='material': raise ValueError('Choose a surface material as graph output')
    if g.get('displacement') and (g['displacement'] not in nodes or category(nodes[g['displacement']]['type'])!='displacement'):
        raise ValueError('Choose a Displacement node for the displacement output')
    for identity,node in nodes.items():
        if not isinstance(identity,str) or not identity: raise ValueError('Invalid node identity')
        schema=specs(node['type'])
        for key,value in node.get('parameters',{}).items():
            if key not in schema: raise ValueError(node['type']+' has no input '+key)
            shader_library.typed(value,schema[key])
        for key,source in node.get('inputs',{}).items():
            if key not in schema or not connectable(node['type'],key): raise ValueError('Input is not connectable: '+key)
            if source not in nodes: raise ValueError('Missing connected node: '+str(source))
            source_kind=nodes[source]['type'];output=category(source_kind);spec=schema[key]
            if spec['type']=='SceneObject*':
                interface=spec.get('interface','')
                if output=='material':
                    if not shader_library.compatible(source_kind,interface): raise ValueError('Incompatible material input: '+key)
                elif output=='displacement':
                    if interface!='INTERFACE_DISPLACEMENT':raise ValueError('Displacement output requires a Displacement socket')
                elif output=='normal':
                    if interface!='INTERFACE_NORMALMAP': raise ValueError('Normal output requires a NormalMap input')
                elif interface!='INTERFACE_MAP': raise ValueError('Map must connect to a Map or bindable numeric/color input')
            elif output!='map': raise ValueError('Expected a texture/value node at '+key)
    complete=set()
    def visit(identity,trail):
        if identity in trail: raise ValueError('Node graph contains a cycle')
        if len(trail)>100: raise ValueError('Node graph exceeds 100 connection levels')
        if identity in complete: return
        for source in nodes[identity].get('inputs',{}).values(): visit(source,trail+(identity,))
        complete.add(identity)
    for identity in nodes: visit(identity,())
    return g


def kinds():
    from . import procedural_nodes
    return list(MAPS)+sorted(map_library.catalog())+sorted(shader_library.catalog())+sorted(procedural_nodes.kinds())


def projection_descriptor(node):
    """The coordinates a Modo Projection node lays on the meshes, as a Shader Tree layer's (layers.collect): a layer for
    coordinates.descriptors, with its coordinate key."""
    values=node.get('parameters',{})
    projection=str(values.get('projection','uv'))
    if projection not in MODO_PROJECTIONS:raise ValueError('Unknown Modo projection: '+projection)
    layer={'projection':projection,'uv_map':values.get('uv_map','') if projection=='uv' else '',
           'uv_matrix':[float(v) for v in values.get('uv_matrix',[1,0,0,0,1,0])],'rotation':float(values.get('rotation',0)),
           'scale':[float(v) for v in values.get('scale',[1,1])]}
    if projection!='uv':
        layer['locator_matrix']=[float(v) for v in values.get('locator_matrix',MAPS['modo_projection']['locator_matrix'][1])]
        layer['axis']=int(values.get('axis',2))
    layer['coordinate_key']=coordinates.key(layer)
    return layer


def new(shader='DwaBaseMaterial',parameters=None):
    return {'version':1,'root':'surface','nodes':{'surface':{'type':shader,'parameters':parameters or {},'inputs':{},'position':[300,50]}},'overrides':[]}


def image_descriptor(node):
    value=dict(node.get('parameters',{}))
    if node['type']=='texcoord' and not value.get('uv_map'):
        index=int(value.get('index',0))
        if index<0:raise ValueError('UV set index cannot be negative')
        value['uv_map']='@index:'+str(index)
    layer={'projection':'uv','uv_map':value.get('uv_map',''),'scale':value.get('scale',[1,1])}
    layer['coordinate_key']=coordinates.key(layer)
    return layer


class NotArithmetic(ValueError):
    """A node whose value cannot be worked out from the UVs by arithmetic alone."""


def worked_out(graph,identity,uv,maps,depth=0):
    """A node's value at one point of the UVs, where it is made of the UVs and numbers by arithmetic: the
    nodes that move, turn and scale texture coordinates. Notes which UV map is read in maps."""
    node=graph['nodes'].get(identity)
    if node is None or depth>200:raise NotArithmetic(identity)
    kind=node['type'];values=node.get('parameters',{});inputs=node.get('inputs',{})
    def three(value):
        if isinstance(value,(int,float)):return [float(value)]*3
        value=[float(v) for v in value]
        return (value+[0.0,0.0,0.0])[:3]
    def of(key):
        if key in inputs:return worked_out(graph,inputs[key],uv,maps,depth+1)
        if key in values:return three(values[key])
        default=MAPS.get(kind,{}).get(key)
        if default is None:raise NotArithmetic(kind+'.'+key)
        return three(default[1])
    if kind=='texcoord':
        maps.add(image_descriptor(node)['uv_map']);return [uv[0],uv[1],0.0]
    if kind=='constant':return of('value')
    if kind in ('add','subtract','multiply','divide'):
        a,b=of('in1'),of('in2')
        if kind=='divide' and any(abs(v)<1e-12 for v in b):raise NotArithmetic('division by nothing')
        return [{'add':x+y,'subtract':x-y,'multiply':x*y}[kind] if kind!='divide' else x/y for x,y in zip(a,b)]
    if kind=='combine':return [of('in1')[0],of('in2')[0],of('in3')[0]]
    if kind=='swizzle':
        source=of('in');channels=str(values.get('channels','rgb'))
        picked=[float(c) if c in '01' else source['rgbxyz'.index(c)%3] for c in channels]
        # One channel fills all three, as a float does where a colour is wanted.
        return picked*3 if len(picked)==1 else (picked+[0.0,0.0])[:3]
    if kind=='OpMap':
        operation=int(values.get('operation',0));a=of('op1')
        single={21:math.sin,22:math.cos,15:abs,16:math.ceil,17:math.floor}
        if operation in single:return [single[operation](v) for v in a]
        raise NotArithmetic('OpMap %d'%operation)
    if kind in ('rotate2d',):
        angle=math.radians(of('amount')[0]);a=of('in');c,s=math.cos(angle),math.sin(angle)
        return [c*a[0]+s*a[1],-s*a[0]+c*a[1],0.0]
    raise NotArithmetic(kind)


def uv_affine(graph,identity):
    """How a node moves, turns and scales the UVs, if that is all it does: (UV map, [a,b,c,d,e,f]) with
    u' = a u + b v + c and v' = d u + e v + f. None if it does anything else, or reads no UVs or two maps.

    The node is worked out at a few points and the answer checked at others, so any arrangement of
    arithmetic nodes that comes to such a move is recognised, whatever it is built from.
    """
    maps=set()
    try:
        origin=worked_out(graph,identity,(0.0,0.0),maps);along=worked_out(graph,identity,(1.0,0.0),maps);up=worked_out(graph,identity,(0.0,1.0),maps)
        if len(maps)!=1:return None
        matrix=[along[0]-origin[0],up[0]-origin[0],origin[0],along[1]-origin[1],up[1]-origin[1],origin[1]]
        for u,v in ((1.0,1.0),(.37,-2.5),(-4.0,.61)):
            got=worked_out(graph,identity,(u,v),maps)
            want=(matrix[0]*u+matrix[1]*v+matrix[2],matrix[3]*u+matrix[4]*v+matrix[5])
            if any(abs(g-w)>1e-6*(1+abs(w)) for g,w in zip(got,want)):return None
    except (NotArithmetic,ValueError,TypeError,KeyError,IndexError,ZeroDivisionError,OverflowError):
        return None
    if not all(math.isfinite(v) for v in matrix) or abs(matrix[0]*matrix[4]-matrix[1]*matrix[3])<1e-12:return None
    return next(iter(maps)),matrix


def wired_descriptor(graph,node):
    """The texture coordinates of an image whose UVs come through other nodes, where those nodes only move,
    turn and scale them: the plugin then puts the result on the meshes, as it does an image's own UV map.
    None if the nodes do more than that."""
    source=node.get('inputs',{}).get('texcoord')
    found=uv_affine(graph,source) if source else None
    if found is None:return None
    layer={'projection':'uv','uv_map':found[0],'uv_matrix':[round(v,9) for v in found[1]],'scale':[1,1]}
    layer['coordinate_key']=coordinates.key(layer)
    return layer


# MoonRay's numbering of the spaces a RampMap or GradientMap can be laid out in.
SPACE_RENDER,SPACE_WORLD,SPACE_OBJECT,SPACE_TEXTURE=0,2,4,6


def space_descriptor(node):
    """Where a RampMap or GradientMap laid out in space puts each point of a surface, as a
    planar projection whose coordinates the plugin bakes onto the meshes. A RampMap reads the x
    and y of the position; a GradientMap reads how far along the line from its start to its end
    the position is. None for a node that is laid out over the UVs or in a space MoonLightIPR cannot
    follow, which includes MoonRay's default: its render space is the camera's own, so a node
    laid out there moves over the surface with the camera.
    """
    values=node.get('parameters',{})
    if node['type'] not in ('RampMap','GradientMap'):return None
    space=int(values.get('space',0))
    if space not in (SPACE_WORLD,SPACE_OBJECT):return None
    if node['type']=='RampMap':
        # A planar projection gives x + .5 and y + .5 about its locator, so the locator sits at .5, .5.
        matrix=[1,0,0,0, 0,1,0,0, 0,0,1,0, .5,.5,0,1]
    else:
        start=[float(v) for v in values.get('start',[0,0,0])];end=[float(v) for v in values.get('end',[0,1,0])]
        along=[e-s for s,e in zip(start,end)]
        length=math.sqrt(sum(v*v for v in along))
        if length<1e-9:return None
        unit=[v/length for v in along]
        helper=[1.0,0,0] if abs(unit[0])<.9 else [0,1.0,0]
        side=[unit[1]*helper[2]-unit[2]*helper[1],unit[2]*helper[0]-unit[0]*helper[2],unit[0]*helper[1]-unit[1]*helper[0]]
        scale=math.sqrt(sum(v*v for v in side));side=[v/scale for v in side]
        up=[unit[1]*side[2]-unit[2]*side[1],unit[2]*side[0]-unit[0]*side[2],unit[0]*side[1]-unit[1]*side[0]]
        middle=[s+.5*a for s,a in zip(start,along)]
        # The locator's first axis is the whole line, so one unit along it is start to end.
        matrix=along+[0]+side+[0]+up+[0]+middle+[1]
    layer={'projection':'planar','axis':'z','locator_matrix':matrix,'uv_map':'','scale':[1,1]}
    if space==SPACE_OBJECT:layer['object_space']=True
    layer['coordinate_key']=coordinates.key(layer)
    return layer


# A graph's coordinate layers, by its content: every mesh wearing a material asks for its graph's (thousands on a
# scene from Modo), and checking the graph (validate) is the slow part.
_DESCRIPTORS={}


def descriptors(graph):
    import json
    try:key=json.dumps(graph,sort_keys=True)
    except (TypeError,ValueError):return _descriptors(graph)
    held=_DESCRIPTORS.get(key)
    if held is None:
        held=_descriptors(graph)
        if len(_DESCRIPTORS)>4096:_DESCRIPTORS.clear()
        _DESCRIPTORS[key]=held
    return copy.deepcopy(held)


def project_matrix(values):
    """The projector's place (local to world, column-major as a locator's) of a MoonRay ProjectPlanarMap: its
    projection_matrix (mode 1), or its translate, rotate (degrees, X then Y then Z) and scale (mode 2, scaled, then
    turned, then moved). None for a projector item (mode 0) or another order, which MoonLightIPR does not follow."""
    mode=int(values.get('projection_mode',0))
    if mode==1:
        m=[float(v) for v in (values.get('projection_matrix') or [])]
        return m if len(m)==16 else None
    if mode!=2 or int(values.get('TRS_order',0))!=0 or int(values.get('rotation_order',0))!=0:return None
    t=[float(v) for v in values.get('translate',[0,0,0])];r=[math.radians(float(v)) for v in values.get('rotate',[0,0,0])]
    s=[float(v) for v in values.get('scale',[1,1,1])]
    cx,sx,cy,sy,cz,sz=math.cos(r[0]),math.sin(r[0]),math.cos(r[1]),math.sin(r[1]),math.cos(r[2]),math.sin(r[2])
    # X, then Y, then Z, as row vectors (MoonRay's Xform3d: rot *= rotate(x) then y then z).
    rx=[[1,0,0],[0,cx,sx],[0,-sx,cx]];ry=[[cy,0,-sy],[0,1,0],[sy,0,cy]];rz=[[cz,sz,0],[-sz,cz,0],[0,0,1]]
    mul=lambda a,b:[[sum(a[i][k]*b[k][j] for k in range(3)) for j in range(3)] for i in range(3)]
    rot=mul(mul(rx,ry),rz)
    rows=[[rot[i][j]*s[i] for j in range(3)] for i in range(3)]
    return rows[0]+[0]+rows[1]+[0]+rows[2]+[0]+t+[1]


# MoonRay's projection nodes as the kit's projections (coordinates.face, axis z: planar x + .5, y + .5; cylindrical
# u .5 + atan2(x, z) / 2 pi, v y + .5; spherical v .5 + asin(y / |p|) / pi).
PROJECT_KINDS={'ProjectPlanarMap':'planar','ProjectCylindricalMap':'cylindrical','ProjectSphericalMap':'spherical'}
# The kit's projector, as rows of MoonRay's, each (its row, its sign): MoonRay's cylinder and sphere start u at the
# projector's +x, running toward -z (0.5 acos(x / |xz|) / pi, flipped where z >= 0), and its sphere's v is 0 at +y
# (acos(y / |p|) / pi). The kit's points (z, y, -x) give the cylinder's; (z, -y, -x) the sphere's.
PROJECT_TURNS={'ProjectCylindricalMap':((2,1),(1,1),(0,-1)),'ProjectSphericalMap':((2,1),(1,-1),(0,-1))}


def project_descriptor(node):
    """Where a MoonRay ProjectPlanarMap, ProjectCylindricalMap or ProjectSphericalMap puts each point of a surface, the
    kit's planar, cylindrical or spherical projection about that projector (turned as PROJECT_TURNS says); None where
    MoonLightIPR does not follow it. The cylinder and sphere were left out (the wiring audit, 2026-12-07)."""
    kind=PROJECT_KINDS.get(node.get('type'))
    if kind is None:return None
    matrix=project_matrix(node.get('parameters',{}))
    if matrix is None:return None
    turn=PROJECT_TURNS.get(node['type'])
    if turn:matrix=[sign*matrix[row*4+k] for row,sign in turn for k in range(4)]+list(matrix[12:16])
    layer={'projection':kind,'axis':'z','locator_matrix':matrix,'uv_map':'','scale':[1,1]}
    layer['coordinate_key']=coordinates.key(layer)
    return layer


def _descriptors(graph):
    g=validate(graph)
    result=[image_descriptor(node) for node in g['nodes'].values() if node['type'] in ('image','texcoord') and 'texcoord' not in node.get('inputs',{})]
    result+=[layer for layer in (space_descriptor(node) for node in g['nodes'].values()) if layer]
    result+=[projection_descriptor(node) for node in g['nodes'].values() if node['type']=='modo_projection']
    result+=[layer for layer in (project_descriptor(node) for node in g['nodes'].values()) if layer]
    result+=[layer for layer in (_texture.descriptor(node.get('parameters')) for node in g['nodes'].values() if node['type']==_texture.KIND) if layer]
    # Images whose UVs are moved, turned or scaled by other nodes: MoonLightIPR reads them from the meshes.
    result+=[layer for layer in (wired_descriptor(g,node) for node in g['nodes'].values() if node['type']=='image' and 'texcoord' in node.get('inputs',{})) if layer]
    for node in g['nodes'].values():
        if node['type']=='normalmap':
            descriptor=normal_descriptor(node,g)
            if descriptor:result.append(descriptor)
    return result


def normal_descriptor(node,graph):
    """Per-node tangent bases; never replace another normal node's UV set."""
    import math
    p=node.get('parameters',{});mode=p.get('basis_mode',0)
    if mode not in (0,1,2):raise ValueError('Normal basis mode must be 0 (image), 1 (explicit UV), or 2 (primary)')
    if mode==2:return None
    if mode==1:
        offset=p.get('basis_offset',[0,0])
        layer={'projection':'uv','uv_map':p.get('uv_map',''),'scale':p.get('basis_scale',[1,1]),
               'rotation':math.radians(p.get('basis_rotation',0)),
               'uv_matrix':[1,0,offset[0],0,1,offset[1]]}
        layer['coordinate_key']=coordinates.key(layer)
        return layer
    source=normal_image(graph,node.get('inputs',{}).get('in'))
    if source.get('type')!='image':return None
    coord=source.get('inputs',{}).get('texcoord')
    if coord:
        if graph['nodes'].get(coord,{}).get('type')=='modo_projection':
            return projection_descriptor(graph['nodes'][coord])
        from .graph_coordinates import descriptor
        return descriptor(coord,graph)
    if authored_texcoord(source.get('parameters',{})):return None
    return image_descriptor(source)


# Nodes that change a normal map's colour point by point (its channels flipped, corrected), through which the image it
# reads is still the one whose UVs say which way it faces.
POINTWISE_NORMAL=('multiply','add','subtract','ColorCorrectGammaMap','ColorCorrectGainOffsetMap','ColorCorrectMap')
FIRST_INPUT={'multiply':'in1','add':'in1','subtract':'in1','ColorCorrectGammaMap':'input','ColorCorrectGainOffsetMap':'input','ColorCorrectMap':'input'}


def normal_image(graph,identity,depth=0):
    """The image node a normal map's colour comes from, through point-by-point nodes ({} where there is none)."""
    node=graph['nodes'].get(identity) or {}
    if node.get('type') in POINTWISE_NORMAL and depth<8:
        return normal_image(graph,(node.get('inputs') or {}).get(FIRST_INPUT[node['type']]),depth+1)
    return node


def authored_texcoord(params):
    """An image's own texcoord where one was typed in: its default, 0 0 0 (written with the node's other values by
    the graph editor), leaves the image on its UV map."""
    value=params.get('texcoord')
    return value if value is not None and any(float(v) for v in value) else None


def reads_missing(graph,identity,seen=None):
    """Whether a node, or anything feeding it, reads a texture that is not on this machine."""
    node=graph['nodes'].get(identity)
    seen=set() if seen is None else seen
    if node is None or identity in seen:return False
    seen.add(identity)
    name={'image':'file','ImageMap':'texture'}.get(node.get('type'))
    held=(node.get('parameters') or {}).get(name) if name else None
    if held and name=='file' and (node.get('parameters') or {}).get('sequence'):
        from .shader_tree_clips import file_of
        held=file_of(node['parameters'])
    if held:
        from .textures import missing
        if missing(held):return True
    return any(reads_missing(graph,source,seen) for source in (node.get('inputs') or {}).values())


def emit_map(graph,name,lines,library=None):
    """A map and what is wired into it, written for a MoonRay item's attribute to be bound to; its reference."""
    return emit({'node_graph':graph},name,[2000000000],lines,library or {},validated=False)


def converted_transmission(material,root,kind,refs):
    """Whether a graph's output material is a Shader Tree material converted to MoonShine (its graph keeps the
    conversion's record) whose Transmission nothing drives: emit then writes it through a map, as the Shader Tree's
    material is written."""
    graph=material.get('node_graph') or {}
    return root and kind=='DwaBaseMaterial' and 'transmission' not in refs and bool(graph.get('shader_tree_transfer'))


# The inputs that say how much there is of something: an image's alpha wired there is its own coverage, wired anywhere else a map
# like another (a roughness packed into it).
COVERAGE=('mask','opacity','mix','presence')


def covers(graph):
    """The images whose alpha is wired to a coverage in a graph, whatever nodes are between: {file}."""
    nodes,found,seen=graph['nodes'],set(),set()
    pending=[source for node in nodes.values() for key,source in (node.get('inputs') or {}).items() if key in COVERAGE]
    while pending:
        key=pending.pop()
        if key in seen or key not in nodes:continue
        seen.add(key);node=nodes[key]
        if node.get('type')=='image' and (node.get('parameters') or {}).get('channel')==4:found.add(str(node['parameters'].get('file','')))
        pending.extend((node.get('inputs') or {}).values())
    return found


def emit(material,name,index,lines,library,output="root",validated=True):
    from .rdla import string,number,vector
    from .textures import prepare,missing,multiplied,note_missing,native_gamma,COLOURS,FILLED,PLAIN
    g=validate(material['node_graph']) if validated else effective(material['node_graph']);cache={}
    # MoonRay's own: an ocean split by how finely MoonRay dices it (split_ocean); MoonLightIPR keeps the tile whole.
    if validated:g=fade_ocean(split_ocean(g,output))
    # What a Bump node's height is made from: the bump reads it again at UVs a little to either side, which an image
    # follows only when it takes its UVs as the surface's own UVs move (ModoTextureMap mode 12), not as read off the mesh.
    bumped=set()
    pending=[n['inputs']['height'] for n in g['nodes'].values() if n.get('type')=='bump' and (n.get('inputs') or {}).get('height')]
    while pending:
        key=pending.pop()
        if key in bumped or key not in g['nodes']:continue
        bumped.add(key);pending.extend((g['nodes'][key].get('inputs') or {}).values())
    covering=covers(g)
    def definition(kind,path,attributes):
        lines.append('%s(%s) {'%(kind,string(path)))
        lines.extend('  [%s] = %s,'%(string(key),value) for key,value in attributes.items())
        lines.append('}')
        return '%s(%s)'%(kind,string(path))
    def literal(value,kind):
        if kind.endswith('Vector'): return '{'+', '.join(number(v) for v in value)+'}'
        if kind=='Bool': return 'true' if value else 'false'
        if kind=='String': return string(value)
        if isinstance(value,list): return vector(value,{'Rgb':'Rgb','Vec2f':'Vec2','Vec3f':'Vec3'}.get(kind,'Rgb'))
        return number(value)
    def binding(ref,kind):
        unit='Rgb(1,1,1)' if kind=='Rgb' else 'Vec3(1,1,1)' if kind=='Vec3f' else 'Vec2(1,1)' if kind=='Vec2f' else '1'
        return 'bind(%s, %s)'%(ref,unit)
    def node(identity):
        if identity in cache: return cache[identity]
        item=g['nodes'][identity];kind=item['type'];params=item.get('parameters',{});inputs=item.get('inputs',{})
        path=name+'/node/'+str(len(cache))+'_'+identity
        if kind=='ocean_normal':
            # The ocean's short waves for MoonRay (split_ocean): the kit's ModoOceanNormalMap over the tile's ImageMap.
            image=node(inputs['input'])
            ref=definition('ModoOceanNormalMap',path,{'input':binding(image,'Rgb'),'dial':number(params.get('dial',1.0)),
                                                      'horizon':number(params.get('horizon',_ocean.HORIZON))})
            cache[identity]=ref
            return ref
        schema=specs(kind)
        refs={key:node(source) for key,source in inputs.items()}
        if kind in shader_library.catalog():
            overrides={key:ref if schema[key]['type']=='SceneObject*' else binding(ref,schema[key]['type']) for key,ref in refs.items()}
            if converted_transmission(material,identity==g['root'],kind,refs):
                # A Shader Tree material converted to MoonShine (shader_tree_transfer) is drawn as the Shader Tree's:
                # its Transmission through a map, as the Shader Tree's layers give it. MoonRay sets a material's
                # transmission up from a bound input's default (1), and then lights a rough, strongly specular surface
                # as Modo does; a plain 0 left the converted material up to 2.5 times brighter (Modo's own render of
                # the materials soak's roughness series, 2026-12-02: 0.41 at roughness 0.95; the Shader Tree's 0.32,
                # the converted 0.79).
                held=definition('OpMap',path+'/transmission',{'operation':'0','op1':vector([float(params.get('transmission',0.0))]*3,'Rgb'),'op2':'Rgb(0, 0, 0)'})
                overrides['transmission']=binding(held,'Float')
            settings=dict(material if identity==g['root'] else {'color':[.5]*3},native_shader=kind,native_parameters=params)
            ref=shader_library.emit(settings,path,index,lines,library,authored_bindings=overrides)
        elif kind in map_library.catalog():
            ref=map_library.emit(kind,path,params,refs,definition)
        else:
            values={key:binding(refs[key],spec['type']) if key in refs else literal(params.get(key,spec['default_value']),spec['type']) for key,spec in schema.items()}
            if kind in MATH_SCHEMAS:
                from .math_nodes import emit as emit_math
                ref=emit_math(kind,path,params,refs,definition)
            elif kind=='image':
                descriptor=image_descriptor(item)
                uv=refs.get('texcoord')
                if uv is None and authored_texcoord(params):uv=definition('ConstantColorMap',path+'/authored_uv',{'color_value':vector(params['texcoord'],'Rgb')})
                if uv is None and identity in bumped:uv=definition('ModoTextureMap',path+'/uv',{'mode':'12','uv_name':string(coordinates.attribute(descriptor['coordinate_key']))})
                if uv is None:
                    # A Texture Locator projection worked out at each point (native.surface_projections); else baked.
                    projected=coordinates.per_point_attributes(descriptor)
                    if projected:uv=definition('ModoProjectionMap',path+'/uv',projected)
                if uv is None:uv=definition('AttributeMap',path+'/uv',{'primitive_attribute_name':string(coordinates.attribute(descriptor['coordinate_key'])),'primitive_attribute_type':'1','warn_when_unavailable':'true'})
                address={'periodic':0,'clamp':1,'mirror':2,'constant':3}
                u,v=params.get('uaddressmode','periodic'),params.get('vaddressmode','periodic')
                if u not in address or v not in address:raise ValueError('Unknown image address mode')
                if params.get('filtertype','linear')!='linear':raise ValueError('This image node supports linear filtering; choose a native ImageMap for other texture controls')
                filename=params.get('file','')
                # An image sequence: the frame's file (a scene read for a render has named it already, shader_tree_clips.framed_graph).
                if params.get('sequence'):
                    from .shader_tree_clips import file_of
                    filename=file_of(params)
                # A texture not on this machine is as no texture: the node's own default value, and a notice.
                if filename and missing(filename):
                    note_missing(filename);filename=''
                if not filename:
                    ref=definition('ConstantColorMap',path,{'color_value':values['default']})
                    cache[identity]=ref
                    return ref
                coverage=None
                if (u,v)!=('periodic','periodic'):
                    if '<UDIM>' in filename:raise ValueError('UDIM images require periodic address modes')
                    wrap={'coordinates':binding(uv,'Rgb'),'use_coordinates':'true','tile_u':str(address[u]),'tile_v':str(address[v])}
                    if 'constant' in (u,v):coverage=definition('ModoTextureMap',path+'/coverage',dict(wrap,mode='6'))
                    uv=definition('ModoTextureMap',path+'/wrapped',dict(wrap,mode='5'))
                # An 8-bit sRGB image kept 8-bit is turned linear by MoonRay as it reads it (textures.native_gamma).
                channel=params.get('channel',0)
                covers_itself=str(params.get('file','')) in covering
                prepared_image=prepare(filename,params.get('srgb',True),color_space=params.get('color_space',''),
                                       native8=COLOURS if identity in bumped or output=='displacement' else True,
                                       alpha=FILLED if covers_itself else PLAIN)
                attributes={'texture':string(prepared_image),'gamma':native_gamma(prepared_image),'texture_coordinates':'2','input_texture_coordinates':binding(uv,'Vec3f'),'wrap_around':'true' if (u,v)==('periodic','periodic') else 'false'}
                rgb=definition('ImageMap',path+'/rgb',attributes)
                alpha=definition('ImageMap',path+'/alpha',dict(attributes,alpha_only='true'))
                # Divided by the alpha where its colours come multiplied by it (textures.multiplied).
                ref=definition('ModoTextureMap',path,{'background':binding(rgb,'Rgb'),'foreground':binding(alpha,'Rgb') if covers_itself and multiplied(filename,prepared_image) else 'Rgb(1, 1, 1)','blend':'5'})
                if not 0<=channel<=4: raise ValueError('Image channel must be 0 (RGB), 1-3 (RGB components), or 4 (alpha)')
                if channel==4: ref=alpha
                elif channel: ref=definition('ModoTextureMap',path+'/component',{'mode':'7','foreground':binding(ref,'Rgb'),'component':str(channel-1)})
                # Invert, as a Shader Tree image layer's: one less the image's value.
                if params.get('invert'):ref=definition('ModoTextureMap',path+'/invert',{'background':'Rgb(1,1,1)','foreground':binding(ref,'Rgb'),'blend':'3'})
                if coverage:ref=definition('ModoTextureMap',path+'/default',{'background':values['default'],'foreground':binding(ref,'Rgb'),'mask':binding(coverage,'Float')})
            elif kind in ENVIRONMENT_NODES:
                raise ValueError('%s: an Environment graph node; it draws an environment, not a surface'%kind)
            elif kind=='modo_blend':
                blend=int(params.get('blend',0))
                if not 0<=blend<len(MODO_BLENDS):raise ValueError('Modo Blend: unknown blend mode %d'%blend)
                ref=definition('ModoTextureMap',path,{'background':values['bg'],'foreground':values['fg'],'blend':str(blend),
                                                      'opacity':values['opacity'],'mask':values['mask']})
            elif kind=='modo_procedural':
                ref=modo_procedural(params,values,refs,path,definition,binding)
            elif kind==_texture.KIND:
                ref=_texture.draw(params,refs,path,definition,binding)
            elif kind in _masks.NODES:
                ref=_masks.emit_node(kind,params,refs,path,definition,binding)
            elif kind=='modo_projection':
                descriptor=projection_descriptor(item)
                attribute_name=string(coordinates.attribute(descriptor['coordinate_key']))
                if identity in bumped:
                    # Read to either side of each point by a Bump node: the coordinates as the surface's own move.
                    extra={'uv_affine':vector(coordinates.affine(descriptor)[0],'Vec4')} if descriptor['projection']=='uv' else {}
                    ref=definition('ModoTextureMap',path,{'mode':'12','uv_name':attribute_name,**extra})
                else:
                    ref=definition('AttributeMap',path,{'primitive_attribute_name':attribute_name,'primitive_attribute_type':'1','warn_when_unavailable':'true',
                                                        'default_value':'Rgb(0,0,0)'})
            elif kind=='texcoord':
                ref=definition('AttributeMap',path,{'primitive_attribute_name':string(coordinates.attribute(image_descriptor(item)['coordinate_key'])),'primitive_attribute_type':'1','warn_when_unavailable':'true'})
            elif kind=='swizzle':
                channels=params.get('channels','rgb')
                if len(channels) not in (1,2,3) or any(c not in 'rgbxyz01' for c in channels):raise ValueError('Invalid component swizzle')
                if len(channels)==1:channels*=3
                elif len(channels)==2:channels+='0'
                components=[]
                for i,c in enumerate(channels):
                    component='Rgb(%s,%s,%s)'%(c,c,c) if c in '01' else binding(definition('ModoTextureMap',path+'/extract'+str(i),{'mode':'7','foreground':values['in'],'component':str('rgbxyz'.index(c)%3)}),'Rgb')
                    unit=[0,0,0];unit[i]=1
                    components.append(definition('ModoTextureMap',path+'/isolate'+str(i),{'background':component,'foreground':vector(unit,'Rgb'),'blend':'1'}))
                ref=definition('ModoTextureMap',path+'/sum01',{'background':binding(components[0],'Rgb'),'foreground':binding(components[1],'Rgb'),'blend':'2'})
                ref=definition('ModoTextureMap',path,{'background':binding(ref,'Rgb'),'foreground':binding(components[2],'Rgb'),'blend':'2'})
            elif kind=='combine':
                components=[]
                for i,key in enumerate(('in1','in2','in3')):
                    unit=[0,0,0];unit[i]=1
                    val=binding(refs[key],'Rgb') if key in refs else vector([params.get(key,0)]*3,'Rgb')
                    components.append(definition('ModoTextureMap',path+'/isolate'+str(i),{'background':val,'foreground':vector(unit,'Rgb'),'blend':'1'}))
                ref=definition('ModoTextureMap',path+'/sum01',{'background':binding(components[0],'Rgb'),'foreground':binding(components[1],'Rgb'),'blend':'2'})
                ref=definition('ModoTextureMap',path,{'background':binding(ref,'Rgb'),'foreground':binding(components[2],'Rgb'),'blend':'2'})
            elif kind=='clamp':
                low=definition('OpMap',path+'/low',{'operation':'4','op1':values['in'],'op2':values['low']})
                ref=definition('OpMap',path,{'operation':'5','op1':binding(low,'Rgb'),'op2':values['high']})
            elif kind=='constant': ref=definition('ModoTextureMap',path,{'foreground':values['value']})
            elif kind in ('multiply','add','subtract','divide'):
                ref=definition('ModoTextureMap',path,{'background':values['in1'],'foreground':values['in2'],'blend':str({'multiply':1,'add':2,'subtract':3,'divide':5}[kind])})
            elif kind=='mix': ref=definition('ModoTextureMap',path,{'background':values['bg'],'foreground':values['fg'],'opacity':values['mix']})
            elif kind=='checker': ref=definition('ModoTextureMap',path,{'mode':'2','background':values['color1'],'foreground':values['color2'],'scale':values['scale']})
            elif kind=='normalmap':
                normal=values['in']
                source=normal_image(g,item.get('inputs',{}).get('in'))
                # A texture not on this machine gives its node's default, black as a rule: as a normal that is a tilt, not
                # no normal, and it ruins the surface's reflections. The map is flat in its place (the notice is the image's).
                flat=reads_missing(g,item.get('inputs',{}).get('in'))
                if flat:normal=literal([.5,.5,1.0],schema['in']['type'])
                descriptor=None if flat else normal_descriptor(item,g)
                if descriptor:
                    p=source.get('parameters',{});address={'periodic':0,'clamp':1,'mirror':2,'constant':3}
                    corrected=definition('ModoTextureMap',path+'/uv_basis',{'mode':'13','foreground':normal,'uv_name':string(coordinates.attribute(descriptor['coordinate_key'])),'tile_u':str(address[p.get('uaddressmode','periodic')]),'tile_v':str(address[p.get('vaddressmode','periodic')])})
                    normal=binding(corrected,'Rgb')
                mapped=definition('ModoTextureMap',path+'/tangent',{'mode':'1','normal':normal,'normal_strength':values['scale']})
                ref=definition('ModoNormalMap',path,{'input':binding(mapped,'Vec3f')})
            elif kind=='bump':
                # As a Shader Tree Bump layer (graph.py): the height read to either side of each point, the slope
                # tipping the normal by the amplitude. A height from a texture not on this machine is flat.
                from . import graph as shader_tree
                amplitude=float(params.get('amplitude',.005))
                if not math.isfinite(amplitude):raise ValueError('Bump amplitude must be a number')
                # Off in MoonRay Source Overrides (native.bump_node), the node is flat, as MoonRay has no bump of its own.
                from .native import bump_node
                flat='height' not in refs or reads_missing(g,inputs['height']) or not bump_node()
                step=float(params.get('step',0) or 0)
                beneath='Rgb(0.5,0.5,1)'
                if 'normal' in refs and not reads_missing(g,inputs['normal']):
                    # A normal map beneath the bump: turned into the surface's own directions as a Normal Map node turns it.
                    beneath=values['normal']
                    descriptor=normal_descriptor({'type':'normalmap','parameters':{},'inputs':{'in':inputs['normal']}},g)
                    if descriptor:
                        p=normal_image(g,inputs['normal']).get('parameters',{});address={'periodic':0,'clamp':1,'mirror':2,'constant':3}
                        beneath=binding(definition('ModoTextureMap',path+'/uv_basis',{'mode':'13','foreground':beneath,'uv_name':string(coordinates.attribute(descriptor['coordinate_key'])),
                            'tile_u':str(address[p.get('uaddressmode','periodic')]),'tile_v':str(address[p.get('vaddressmode','periodic')])}),'Rgb')
                mapped=definition('ModoTextureMap',path+'/tangent',{'mode':'1','normal':beneath,
                    'height':values['height'],'bump_strength':number(0.0 if flat else amplitude),
                    **({'bump_step':number(step)} if step>0 and shader_tree.BUMP_STEP else {})})
                ref=definition('ModoNormalMap',path,{'input':binding(mapped,'Vec3f')})
        cache[identity]=ref
        return ref
    return node(g[output])


def modo_procedural(params,values,refs,path,definition,binding):
    """A Modo Procedural node as the Shader Tree's layer draws (graph.bindings): ModoProceduralMap through the object, or
    for a gradient the kit's ramp of what it reads."""
    from .rdla import number,vector
    gradient=params.get('gradient') or ''
    output=int(params.get('output',0))
    if gradient:
        import json
        from .gradients import emit as emit_gradient
        data=json.loads(gradient)
        if output==1:
            if 'alpha' not in data:return definition('ConstantColorMap',path,{'color_value':'Rgb(1, 1, 1)'})
            data=dict(data,colors=[[a]*3 for a in data['alpha']])
        count=[0]
        def node(kind,attributes):
            name=path+'/%d'%count[0];count[0]+=1
            held={}
            for key,value in attributes.items():
                if value.startswith('bind('):
                    unit='1' if key in ('height','opacity','mask') or (kind=='RampMap' and key=='input') else 'Rgb(1, 1, 1)'
                    value=value[:-1]+', '+unit+')'
                held[key]=value
            return 'bind(%s)'%definition(kind,name,held)
        rgb=lambda value:vector(value if isinstance(value,(list,tuple)) else [value]*3,'Rgb')
        current={data.get('input'):refs['input'] and 'bind(%s)'%refs['input']} if 'input' in refs and not str(data.get('input','')).startswith('@') else {}
        if not current and not str(data.get('input','')).startswith('@'):
            # The channel beneath is one value (no node wired): the gradient reads that.
            current={data.get('input'):values['input']}
        made=emit_gradient(data,current,node,rgb)
        return made[len('bind('):-1]
    settings=[float(v) for v in params.get('settings',MAPS['modo_procedural']['settings'][1])]
    rows=[float(v) for v in params.get('rows',MAPS['modo_procedural']['rows'][1])]
    if len(rows)%4:raise ValueError('Modo Procedural: its rows are four numbers each')
    held={'pattern':str(int(params.get('pattern',0))),'type':str(int(params.get('type',0))),'settings':'{'+', '.join(number(v) for v in settings)+'}',
          'color1':values['color1'],'color2':values['color2'],'alpha1':values['alpha1'],'alpha2':values['alpha2'],'output':str(output),
          **{'row%d'%i:vector(rows[4*i:4*i+4],'Vec4') for i in range(len(rows)//4)}}
    if params.get('process') and 'input' in refs:held['input']=values['input']
    return definition('ModoProceduralMap',path,held)


def from_material(item):
    from . import properties
    from .host import material_values
    settings=properties.read(item)
    if settings.get('native_shader'): return new(settings['native_shader'],settings.get('native_parameters',{}))
    value=material_values(item)
    # Use the same supported constants as the existing DwaBase translation.
    parameters={'albedo':value['color'],'roughness':value['roughness'],'metallic':value['metallic'],
                'metallic_color':value['color'],'refractive_index':value['ior'],'transmission':value['transmission'],
                'transmission_color':value['transmission_color'],'presence':value['presence'],
                'show_emission':True,'emission':value['emission'],'show_clearcoat':True,
                'clearcoat':value['clearcoat'],'clearcoat_roughness':value['clearcoat_roughness'],
                'thin_geometry':value['thin_geometry']}
    shader_library.validate('DwaBaseMaterial',parameters)
    return new('DwaBaseMaterial',parameters)


def arrange(graph):
    """Lay a graph out to be read: the output at the right, what feeds each node in the column to its left,
    and each column in the order its nodes are reached, so that wires cross as little as a simple rule allows.
    Nodes that feed nothing go in a row beneath. Changes the nodes' positions in place and returns the graph."""
    members=graph.get('nodes',{})
    roots=[key for key in (graph.get('root'),graph.get('displacement')) if key in members]
    depth={}
    order=[]
    def reach(key,level,trail):
        if key not in members or key in trail:return
        if key not in depth:order.append(key)
        if depth.get(key,-1)>=level:return
        depth[key]=level
        for name in sorted(members[key].get('inputs',{})):
            reach(members[key]['inputs'][name],level+1,trail|{key})
    for key in roots:reach(key,0,frozenset())
    def height(key):
        # A node shows a header and up to six of its inputs.
        return 44+20*min(6,max(1,len(members[key].get('inputs',{}))+1))+24
    columns={}
    for key in order:columns.setdefault(depth[key],[]).append(key)
    for level,keys in columns.items():
        total=sum(height(key) for key in keys)
        y=-total/2.0
        for key in keys:
            members[key]['position']=[-260.0*level,round(y)]
            y+=height(key)
    loose=[key for key in members if key not in depth]
    lowest=max([members[key]['position'][1]+height(key) for key in order] or [0])
    for index,key in enumerate(loose):
        members[key]['position']=[-260.0*(index%8),lowest+80+180*(index//8)]
    return graph
