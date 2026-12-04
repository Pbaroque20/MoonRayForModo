# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Independent camera background; surface lighting remains on scene environments."""
import math
from pathlib import Path

DEFAULTS={'mode':'environment','color':'#000000','image':'','intensity':1.0,'rotation':0.0}

def apply(scene, settings):
    values=dict(DEFAULTS,**settings);mode=values['mode']
    if mode=='environment': return
    if mode not in ('black','color','image'): raise ValueError('Unknown background mode')
    for environment in scene.get('environments',[]): environment['camera']=False
    # MoonRay's own environment lights too (EnvLight items): hidden from the camera, still lighting, in MoonRay XPU, XPU2
    # and MoonLightIPR alike, which all read the item's Visible in Camera (0: off).
    if scene.get('entities'):
        scene['entities']=[dict(e,parameters=dict(e.get('parameters') or {},visible_in_camera=0)) if e.get('class')=='EnvLight' else e
                           for e in scene['entities']]
    if mode=='black': return
    intensity=float(values['intensity'])
    if not math.isfinite(intensity) or intensity<0: raise ValueError('Invalid background intensity')
    # backdrop: the camera's background itself, which a MoonRay EnvLight replacing Modo's environments leaves in place
    # (entities.kept_environments): dropped with them, a Solid color came out black.
    entry={'camera':True,'indirect':False,'reflection':False,'refraction':False,'intensity':intensity,'name':'Camera background override',
           'backdrop':True}
    if mode=='color':
        text=values['color'].lstrip('#')
        if len(text)!=6: raise ValueError('Background color must be #RRGGBB')
        try: rgb=[int(text[i:i+2],16)/255 for i in (0,2,4)]
        except ValueError: raise ValueError('Background color must be #RRGGBB')
        entry.update(kind='constant',zenith=[c/12.92 if c<=.04045 else ((c+.055)/1.055)**2.4 for c in rgb])
    else:
        path=Path(values['image']).expanduser()
        if not path.is_file(): raise ValueError('Select a background environment image')
        angle=math.radians(float(values['rotation']))
        if not math.isfinite(angle): raise ValueError('Invalid background rotation')
        c,s=math.cos(angle),math.sin(angle)
        entry.update(kind='image',path=str(path.resolve()),mtime=path.stat().st_mtime_ns,size=path.stat().st_size,
                     srgb=path.suffix.lower() not in ('.exr','.hdr','.tx'),matrix=[c,0,-s,0,0,1,0,0,s,0,c,0,0,0,0,1])
        # Laid out as Modo shows an environment image, as the scene's own HDRIs are (environment_layout).
        from .environment_layout import laid_out
        entry=laid_out(entry)
    scene.setdefault('environments',[]).append(entry)
