# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Explicit MaterialX subset translation; no external code or shader execution."""
import copy
from pathlib import Path
import xml.etree.ElementTree as ET
from . import nodes,shader_library,map_library

STANDARD={'base_color':'albedo','metalness':'metallic','diffuse_roughness':'diffuse_roughness',
          'specular':'specular','specular_roughness':'roughness','specular_IOR':'refractive_index',
          'specular_anisotropy':'anisotropy','transmission':'transmission','transmission_color':'transmission_color',
          'coat':'clearcoat','coat_roughness':'clearcoat_roughness','coat_IOR':'clearcoat_refractive_index',
          'emission_color':'emission','normal':'input_normal','thin_walled':'thin_geometry',
          'sheen':'fuzz','sheen_color':'fuzz_albedo','sheen_roughness':'fuzz_roughness',
          'coat_color':'clearcoat_attenuation_color','coat_normal':'independent_clearcoat_normal',
          # A conductor closure's edge colour (materialx_bsdf), which Standard Surface has no input for alone.
          'moonray_metallic_edge_color':'metallic_edge_color'}
TYPES={'float':'Float','integer':'Int','boolean':'Bool','color3':'Rgb','vector2':'Vec2f','vector3':'Vec3f','filename':'String','string':'String'}


def json_text(value):
    import json
    return json.dumps(value,sort_keys=True)


def parse_value(element):
    kind=element.get('type');text=element.get('value','')
    if kind in ('string','filename'): return text
    if kind=='boolean':
        if text not in ('true','false','0','1'): raise ValueError('Invalid MaterialX boolean')
        return text in ('true','1')
    if kind=='integer': return int(text)
    if kind=='float':
        value=float(text)
        if element.get('unittype')=='angle' or element.get('unit') in ('radian','degree'):
            if element.get('unit')=='radian':
                import math
                value=math.degrees(value)
            elif element.get('unit','degree')!='degree':raise ValueError('Unsupported MaterialX angle unit')
        return value
    if kind in ('color3','vector2','vector3'): return [float(v.strip()) for v in text.split(',')]
    raise ValueError('Unsupported MaterialX value type: '+str(kind))


def read(path, material_name=None):
    path=Path(path).resolve()
    from .materialx_document import load
    document,dependencies=load(path)
    from .materialx_definitions import normalize,select
    document=normalize(document)
    from .materialx_expand import expand
    document=expand(document)
    # An OpenPBR or glTF surface is read as the Standard Surface it comes closest to.
    from .materialx_surfaces import standardize
    left_out=standardize(document)
    # A surface built from MaterialX's own closures is read as the Standard Surface it comes closest to.
    from .materialx_bsdf import lower as lower_closures
    left_out+=lower_closures(document)
    # The surface's own normal and tangent, by name, before they are turned into the nodes that read them.
    geometric={}
    for parent in [document]+list(document.findall('nodegraph')):
        for child in parent:
            if child.tag in ('normal','tangent','bitangent') and child.get('name'):
                geometric[(parent.get('name','')+'/' if parent is not document else '')+child.get('name')]=child.tag
    from .materialx_geometry import lower
    document=lower(document)
    definitions={e.get('name'):e for e in document.findall('nodedef')}
    elements={};graphs={}
    for element in document:
        if element.tag=='nodegraph':
            prefix=element.get('name','');graphs[prefix]=element
            for child in element:
                if child.get('name'): elements[prefix+'/'+child.get('name')]=child
        elif element.get('name'): elements[element.get('name')]=element
    materials=[e for e in document if e.tag=='surfacematerial']
    if material_name:
        materials=[e for e in materials if e.get('name')==material_name]
    if len(materials)!=1: raise ValueError('Choose a document with exactly one surface material (or specify its name)')
    graph={'version':1,'nodes':{},'overrides':[],'materialx_left_out':left_out,'materialx_source':str(path),'materialx_version':document.get('version',''),'materialx_dependencies':dependencies}
    visiting=set();cache={};controls=[]
    def spoken(name):
        """UVScale_Flakes -> UV Scale Flakes; baseColor -> Base Color."""
        import re
        words=re.sub(r'(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])|_',' ',str(name)).split()
        return ' '.join(word if word.isupper() else word[:1].upper()+word[1:] for word in words)
    def interface(port,scope,trail=()):
        name=port.get('interfacename')
        if not name:return port
        if name in trail:raise ValueError('MaterialX interface cycle')
        group=graphs.get(scope)
        source=next((p for p in group.findall('input') if p.get('name')==name),None) if group is not None else None
        if source is None:raise ValueError('Missing MaterialX interface input '+name)
        value=copy.deepcopy(interface(source,scope,trail+(name,)));value.set('name',port.get('name',''));return value
    def resolve(port,scope,trail=()):
        port=interface(port,scope)
        if port.get('channels'):
            plain=copy.deepcopy(port);channels=plain.attrib.pop('channels');source=resolve(plain,scope,trail)
            return swizzle(source,channels)
        if port.get('nodegraph'):
            signature=(port.get('nodegraph'),port.get('output'))
            if signature in trail or len(trail)>100:raise ValueError('MaterialX graph output cycle')
            name=port.get('nodegraph');group=graphs.get(name)
            if group is None: raise ValueError('Missing MaterialX nodegraph '+name)
            outputs=group.findall('output')
            output=outputs[0] if len(outputs)==1 and not port.get('output') else next((child for child in outputs if child.get('name')==port.get('output','out')),None)
            if output is None: raise ValueError('Missing MaterialX graph output')
            return resolve(output,name,trail+(signature,))
        if 'value' in port.attrib:
            value=parse_value(port)
            if isinstance(value,(int,float)):value=[value]*3
            if isinstance(value,list) and len(value)==2:value=value+[0]
            if not isinstance(value,list) or len(value)!=3:raise ValueError('Only scalar and three-component graph values can feed a map')
            identity='n'+str(len(graph['nodes']));graph['nodes'][identity]={'type':'constant','parameters':{'value':value},'inputs':{},'position':[0,0]}
            return identity
        name=port.get('nodename')
        if not name: raise ValueError('Expected a MaterialX node connection')
        key=scope+'/'+name if scope and scope+'/'+name in elements else name
        if key not in elements: raise ValueError('Missing MaterialX node '+key)
        target=elements[key]
        if target.tag=='output' and target.get('nodegraph') and port.get('output'):
            alias=copy.deepcopy(target);alias.set('output',port.get('output'))
            return resolve(alias,scope,trail+((key,port.get('output')),))
        definition=select(target,definitions)
        category=definition.get('node',target.tag) if definition is not None else target.tag
        if category in ('separate2','separate3'):
            source_port=target.find("input[@name='in']")
            if source_port is None and definition is not None:source_port=definition.find("input[@name='in']")
            output=port.get('output','')
            names=('outx','outy') if category=='separate2' else (('outr','outg','outb') if source_port is not None and source_port.get('type')=='color3' else ('outx','outy','outz'))
            if output not in names:raise ValueError('Choose a valid '+category+' output: '+', '.join(names))
            signature=(key,output)
            if signature in trail:raise ValueError('MaterialX channel output cycle')
            if source_port is None:source_port=ET.Element('input',type='vector3',value='0,0,0')
            target_scope=key.rsplit('/',1)[0] if '/' in key else ''
            return swizzle(resolve(source_port,target_scope,trail+(signature,)), 'rgb'[names.index(output)])
        return translate(key)
    def source_tag(port,scope,depth=0):
        """The kind of node a connection ends at, followed through graph outputs and dots; None if it is a value."""
        if depth>100:return None
        if port.get('nodegraph'):
            name=port.get('nodegraph');group=graphs.get(name)
            if group is None:return None
            outputs=group.findall('output')
            output=outputs[0] if len(outputs)==1 and not port.get('output') else next((o for o in outputs if o.get('name')==port.get('output','out')),None)
            return source_tag(output,name,depth+1) if output is not None else None
        name=port.get('nodename')
        if not name:return None
        key=scope+'/'+name if scope and scope+'/'+name in elements else name
        target=elements.get(key)
        if target is None:return None
        if target.tag in ('dot','output'):
            inner=target if target.tag=='output' else target.find("input[@name='in']")
            return source_tag(inner,key.rsplit('/',1)[0] if '/' in key else '',depth+1) if inner is not None else None
        return geometric.get(key,target.tag)
    def swizzle(source,channels):
        if len(channels) not in (1,2,3) or any(c not in 'rgbxyz01' for c in channels):
            raise ValueError('MaterialX swizzles support RGB/XYZ, constants and up to three components')
        identity='n'+str(len(graph['nodes']))
        graph['nodes'][identity]={'type':'swizzle','parameters':{'channels':channels},'inputs':{'in':source},'position':[0,0]}
        return identity
    def translate(key):
        if key in visiting: raise ValueError('MaterialX connection cycle')
        if key in cache:return cache[key]
        if len(visiting)>100: raise ValueError('MaterialX graph exceeds 100 connection levels')
        visiting.add(key);element=elements[key];category=element.tag;scope=key.rsplit('/',1)[0] if '/' in key else ''
        if category=='output':
            result=resolve(element,scope);visiting.remove(key);cache[key]=result;return result
        definition=select(element,definitions)
        if definition is not None: category=definition.get('node',category)
        extra={}
        if category=='dot':
            # A dot passes its input on unchanged; files use it to name a value.
            source=element.find("input[@name='in']")
            if source is None:raise ValueError('MaterialX dot has nothing connected ('+key+')')
            result=resolve(source,scope);visiting.remove(key);cache[key]=result;return result
        operations={'power':6,'min':5,'max':4,'absval':15,'ceil':16,'floor':17,'modulo':18,'fract':19,'magnitude':20,'sin':21,'cos':22,'round':23,'acos':24,'normalize':10,'dotproduct':8,'crossproduct':7}
        if category in operations:
            kind='OpMap';mapping={'in':'op1','in1':'op1','in2':'op2'};extra={'operation':operations[category]}
        elif category=='invert':kind='OpMap';mapping={'in':'op2','amount':'op1'};extra={'operation':1,'op1':[1,1,1]}
        elif category=='remap':
            kind='RemapMap';mapping={'in':'input','inlow':'input_min_RGB','inhigh':'input_max_RGB','outlow':'output_min_RGB','outhigh':'output_max_RGB'};extra={'remap_method':1,'clamp_RGB':False}
        elif category=='mix':kind='lerp';mapping={'bg':'bg','fg':'fg','mix':'mix'}
        elif category=='standard_surface': kind='DwaBaseMaterial';mapping=STANDARD
        elif category.startswith('moonray_') and category[8:] in set(nodes.kinds()): kind=category[8:];mapping={k:k for k in nodes.specs(kind)}
        elif category=='texcoord':
            kind='texcoord';mapping={'index':'index'}
        elif category in nodes.MAPS: kind=category;mapping={k:k for k in nodes.specs(kind)}
        elif category=='constant': kind='constant';mapping={'value':'value'}
        elif category=='extract':kind='swizzle';mapping={'in':'in','index':'index'}
        elif category in ('combine2','combine3'):kind='combine';mapping={k:k for k in ('in1','in2','in3')}
        elif category=='clamp':kind='clamp';mapping={'in':'in','low':'low','high':'high'}
        else: raise ValueError('Unsupported MaterialX node: '+category+' ('+key+')')
        identity='n'+str(len(graph['nodes']));cache[key]=identity
        item={'type':kind,'parameters':dict(extra),'inputs':{},'position':[len(graph['nodes'])*240,0]};graph['nodes'][identity]=item
        # The file's own name for the node, and for what it offers to be adjusted: its named numbers and colours, and its images.
        named=key.rsplit('/',1)[-1]
        if category not in ('standard_surface',) and not named.startswith(('node_','onthefly_','__modo_')):item['label']=named
        if category=='constant' and 'label' in item:
            controls.append({'node':identity,'key':'value','label':spoken(named),'kind':'number' if element.get('type')=='float' else 'color' if element.get('type')=='color3' else 'vector'})
        elif kind=='image' and category=='image':
            controls.append({'node':identity,'key':'file','label':spoken(element.get('GLSLFX_usage') or named)+' image','kind':'file'})
        ports={p.get('name'):p for p in definition.findall('input')} if definition is not None else {}
        ports.update({p.get('name'):p for p in element.findall('input')})
        if category=='standard_surface':
            item['parameters'].update(show_emission=True,show_clearcoat=True,show_fuzz=True,use_independent_clearcoat_normal='coat_normal' in ports,
                albedo=[.8,.8,.8],metallic_color=[.8,.8,.8],roughness=.2,specular=1,
                refractive_index=1.5,clearcoat=0,clearcoat_roughness=.1,
                clearcoat_refractive_index=1.5,transmission=0,emission=[1,1,1])
        ports={name:interface(port,scope) for name,port in ports.items()}
        if category=='standard_surface':
            # Exporters wire the surface's own normal and tangent to these inputs to say "the default". That is
            # what an unconnected input already means, so such a connection is left out.
            for name,geometric in (('tangent','tangent'),('normal','normal'),('coat_normal','normal')):
                if name in ports and source_tag(ports[name],scope)==geometric:del ports[name]
            if 'coat_normal' not in ports:item['parameters']['use_independent_clearcoat_normal']=False
        for name,port in ports.items():
            from .materialx_standard import SPECIAL
            if category=='standard_surface' and name in SPECIAL|{'base','emission'}:continue
            if not any(attr in port.attrib for attr in ('value','nodename','nodegraph','interfacename')): continue
            if kind=='image' and name in ('layer','framerange','frameoffset','frameendaction'):
                neutral={'layer':'','framerange':'','frameoffset':0,'frameendaction':'constant'}[name]
                if 'value' in port.attrib and parse_value(port)==neutral:continue
                raise ValueError('MaterialX image '+name+' requires image sequence/layer extraction, which is not implemented')
            if name not in mapping: raise ValueError('Unsupported MaterialX input '+category+'.'+str(name))
            target=mapping[name]
            if port.get('nodename') or port.get('nodegraph') or port.get('interfacename'):
                item['inputs'][target]=resolve(port,scope)
            elif 'value' in port.attrib:
                value=parse_value(port)
                if isinstance(value,bool) and nodes.specs(kind)[target]['type']=='Float':value=float(value)
                if port.get('channels'):
                    original=value if isinstance(value,list) else [value]*3
                    value=[float(c) if c in '01' else original['rgbxyz'.index(c)%3] for c in port.get('channels')]
                    if len(value)==1:value=value[0]
                if kind=='constant' and isinstance(value,(int,float)): value=[value]*3
                if kind=='constant' and isinstance(value,list) and len(value)==2:value=value+[0]
                if (kind=='image' and name=='file') or 'FLAGS_FILENAME' in nodes.specs(kind)[target].get('flags',''):
                    prefix=element.get('fileprefix',document.get('fileprefix',''))
                    value=str((path.parent/prefix/value).resolve()) if value else ''
                if nodes.specs(kind)[target]['type'] in ('Rgb','Vec3f') and isinstance(value,(int,float)): value=[value]*3
                if nodes.specs(kind)[target]['type'] in ('Rgb','Vec3f') and isinstance(value,list) and len(value)==2:value=value+[0]
                item['parameters'][target]=value
        if category=='extract':
            component=int(item['parameters'].pop('index',0))
            if not 0<=component<3:raise ValueError('MaterialX extract index must be 0, 1 or 2')
            item['parameters']['channels']='rgb'[component]
        if kind=='image' and not category.startswith('moonray_'):
            space=element.get('colorspace',document.get('colorspace',''))
            file_port=ports.get('file')
            if file_port is not None: space=file_port.get('colorspace',space)
            item['parameters']['color_space']=space
            item['parameters']['srgb']=space in ('srgb_texture','sRGB')
            if element.get('type','color3')=='float': item['parameters']['channel']=1
            elif element.get('type','color3')=='vector2':
                filtered='n'+str(len(graph['nodes']))
                graph['nodes'][filtered]={'type':'swizzle','parameters':{'channels':'rg0'},'inputs':{'in':identity},'position':[0,200]}
                identity=filtered;cache[key]=identity
            elif element.get('type','color3') not in ('color3','vector3'): raise ValueError('Only float/color3/vector2/vector3 images are supported')
        if category=='standard_surface':
            # Metal tint follows unweighted base_color; diffuse base weight is separate.
            item['parameters']['metallic_color']=copy.deepcopy(item['parameters'].get('albedo',[.8,.8,.8]))
            if 'albedo' in item['inputs']: item['inputs']['metallic_color']=item['inputs']['albedo']
            for weight,color,target,default in [('base','base_color','albedo',1),('emission','emission_color','emission',0)]:
                port=ports.get(weight)
                if port is None or not any(a in port.attrib for a in ('value','nodename','nodegraph','interfacename')):
                    if weight=='emission': item['inputs'].pop(target,None);item['parameters'][target]=[0,0,0]
                    continue
                if port.get('interfacename'): raise ValueError('MaterialX interface inputs require expansion before import')
                connected=bool(port.get('nodename') or port.get('nodegraph'))
                amount=None if connected else parse_value(port)
                if amount==1: continue
                multiply='n'+str(len(graph['nodes']))
                mult={'type':'multiply','parameters':{'in1':item['parameters'].pop(target,[1,1,1]),'in2':[amount]*3 if amount is not None else [1]*3},'inputs':{},'position':[0,200]}
                if target in item['inputs']: mult['inputs']['in1']=item['inputs'].pop(target)
                graph['nodes'][multiply]=mult
                if connected: mult['inputs']['in2']=resolve(port,scope)
                item['inputs'][target]=multiply
        if category=='standard_surface':
            from .materialx_standard import apply
            identity=apply(item,ports,graph,lambda port:resolve(port,scope),parse_value,identity)
            cache[key]=identity
        visiting.remove(key)
        return identity
    surface=materials[0].find("input[@name='surfaceshader']")
    if surface is None: raise ValueError('MaterialX surface material has no surfaceshader input')
    graph['root']=resolve(surface,'')
    displacement=materials[0].find("input[@name='displacementshader']")
    if displacement is not None:graph['displacement']=resolve(displacement,'')
    # Numbers and colours first, then the images, each kind in the file's order; one row for each image file.
    seen={};listed=[]
    for control in sorted(controls,key=lambda c:c['kind']=='file'):
        if control['node'] not in graph['nodes']:continue
        mark=(control['label'],json_text(graph['nodes'][control['node']].get('parameters',{}).get(control['key']))) if control['kind']=='file' else control['node']
        if mark in seen:
            # The same picture read at several places is one thing to choose; the others follow it.
            if control['node']!=seen[mark]['node']:seen[mark].setdefault('also',[]).append(control['node'])
            continue
        seen[mark]=control;listed.append(control)
    graph['controls']=listed
    nodes.validate(graph)
    # A file says what is wired to what, not where; set the nodes out so the graph can be read.
    return nodes.arrange(graph)


def write(graph,path):
    """Export explicit native NodeDefs; these require MoonRayForModo to render."""
    graph=nodes.validate(graph)
    document=ET.Element('materialx',version='1.38')
    kinds=sorted({node['type'] for node in graph['nodes'].values()})
    reverse={'Float':'float','Int':'integer','Bool':'boolean','Rgb':'color3','Vec2f':'vector2','Vec3f':'vector3','String':'string','SceneObject*':'surfaceshader'}
    def output_type(kind):
        return 'surfaceshader' if nodes.category(kind)=='material' else 'displacementshader' if nodes.category(kind)=='displacement' else 'vector3' if nodes.category(kind)=='normal' else 'color3'
    def input_type(kind,key,spec):
        if kind=='image' and key=='file' or 'FLAGS_FILENAME' in spec.get('flags',''): return 'filename'
        if spec['type']=='SceneObject*':
            if spec.get('interface')=='INTERFACE_NORMALMAP':return 'vector3'
            if spec.get('interface')=='INTERFACE_MAP':return 'color3'
            if spec.get('interface')=='INTERFACE_DISPLACEMENT':return 'displacementshader'
        return reverse.get(spec['type'])
    for kind in kinds:
        definition=ET.SubElement(document,'nodedef',name='ND_moonray_'+kind,node='moonray_'+kind)
        ET.SubElement(definition,'output',name='out',type=output_type(kind))
        for key,spec in nodes.specs(kind).items():
            xtype=input_type(kind,key,spec)
            if xtype: ET.SubElement(definition,'input',name=key,type=xtype)
    for identity,node in graph['nodes'].items():
        native=node['type'] in shader_library.catalog();kind=node['type']
        element=ET.SubElement(document,'moonray_'+kind,name=identity,type=output_type(kind))
        element.set('nodedef','ND_moonray_'+kind)
        schema=nodes.specs(kind)
        for key in sorted(set(node.get('parameters',{}))|set(node.get('inputs',{}))):
            spec=schema[key];xtype=input_type(kind,key,spec)
            if xtype is None: raise ValueError('MaterialX export does not support '+spec['type'])
            port=ET.SubElement(element,'input',name=key,type=xtype)
            if key in node.get('inputs',{}):
                source=node['inputs'][key]
                if output_type(graph['nodes'][source]['type'])!=xtype:
                    raise ValueError('MaterialX export requires matching socket types: '+kind+'.'+key+'. This graph can still be saved and rendered in Modo.')
                port.set('nodename',source)
            else:
                value=node['parameters'][key]
                if isinstance(value,dict): raise ValueError('External scene-material references must be replaced with graph nodes before MaterialX export')
                port.set('value',str(value).lower() if isinstance(value,bool) else ', '.join(str(v) for v in value) if isinstance(value,list) else str(value))
    output=ET.SubElement(document,'surfacematerial',name='MoonRayMaterial',type='material')
    ET.SubElement(output,'input',name='surfaceshader',type='surfaceshader',nodename=graph['root'])
    if graph.get('displacement'):ET.SubElement(output,'input',name='displacementshader',type='displacementshader',nodename=graph['displacement'])
    ET.indent(document)
    ET.ElementTree(document).write(str(path),encoding='utf-8',xml_declaration=True)


def inspect_document(path):
    """Compile each named material independently and report actual bridge limits."""
    from .materialx_document import load
    document,dependencies=load(path)
    result={'path':str(Path(path).resolve()),'dependencies':dependencies,'materials':[],
            'external_implementations':[{'name':e.get('name',''),'target':e.get('target',''),'file':e.get('file','')}
                                       for e in document.findall('implementation') if e.get('file')]}
    for element in document.findall('surfacematerial'):
        name=element.get('name','')
        try:
            graph=read(path,name)
            result['materials'].append({'name':name,'status':'translatable','nodes':len(graph['nodes'])})
        except (ValueError,KeyError,TypeError,OSError) as exc:
            result['materials'].append({'name':name,'status':'unsupported','reason':str(exc)})
    result['complete']=bool(result['materials']) and all(v['status']=='translatable' for v in result['materials'])
    return result
