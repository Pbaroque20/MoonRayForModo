# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Generate filtered native Modo forms from the material catalog."""
import json
import sys
import types
from pathlib import Path
import xml.etree.ElementTree as ET
root=Path(__file__).resolve().parents[1]
kit=root/'kit/MoonRayForModo'
catalog=json.loads((kit/'python/moonray_modo/material_catalog.json').read_text(encoding='utf-8'))
# The package imports Modo's modules on the way in; none is used to say which inputs take an image.
for name in ('modo','lx','lxifc','lxu'):sys.modules.setdefault(name,types.ModuleType(name))
sys.path.insert(0,str(kit/'python'))
from moonray_modo import graph_images  # noqa: E402
config=ET.Element('configuration');attributes=ET.SubElement(config,'atom',type='Attributes')
def atom(parent,kind,text): ET.SubElement(parent,'atom',type=kind).text=str(text)
def control(parent,command,label,tip=''):
    item=ET.SubElement(parent,'list',type='Control',val='cmd '+command)
    atom(item,'Label',label)
    if tip: atom(item,'Tooltip',tip)
for i,shader in enumerate(['']+sorted(catalog)):
    if not shader: continue
    sheet=ET.SubElement(attributes,'hash',type='Sheet',key='MoonRayNative%d:sheet'%i)
    atom(sheet,'Label',shader);atom(sheet,'Layout','properties')
    atom(sheet,'FilterCommand','moonray.material.filter'+str(i))
    groups={}
    # The inputs an image can be wired to (graph_images.offered): each has its image's Invert under it, the image
    # node's own in MoonShine (lxserv/moonray_material_forms, moonray.material.invert<i>_<j>), greyed with no image
    # (the user, 2026-12-21: "show the invert option in the modo properties form reflecting what we have in moonshine,
    # at all places where invert is available ... i mean the moonray material param").
    texturable=graph_images.offered(shader)
    for j,(key,spec) in enumerate(sorted(catalog[shader]['attributes'].items())):
        if spec['type']=='SceneObject*' and key not in texturable: continue
        group=spec.get('group','Parameters')
        if group not in groups:
            section=ET.SubElement(sheet,'list',type='Control',val='sub MoonRay_'+shader+'_'+str(len(groups))+':sheet')
            atom(section,'Label',group);atom(section,'ShowLabel',1)
            groups[group]=section
        if spec['type']!='SceneObject*':
            control(groups[group],'moonray.material.param%d_%d ?'%(i,j),spec.get('label',key),
                    str(spec.get('comment',''))+' Default: '+str(spec.get('default',''))+'. Blank/Default uses native value. Arrays and vectors use JSON [x, y, z].')
        if key in texturable:
            control(groups[group],'moonray.material.invert%d_%d ?'%(i,j),str(spec.get('label',key))+' invert',
                    "Invert this input's image: one less its value, as the image node's Invert in the graph editor. Greyed with no image on it")
ET.indent(config)
ET.ElementTree(config).write(str(kit/'material_properties.cfg'),encoding='utf-8',xml_declaration=True)
print('Generated forms for',len(catalog),'native material types')
