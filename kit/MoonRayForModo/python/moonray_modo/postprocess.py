# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Persist denoising inputs when a completed beauty precedes its sidecar, until the sidecar is made."""
import json,shutil
from pathlib import Path
from .assets import file_hash

def preserve(output,guides,engine,glass=False):
    output=Path(output);folder=output.with_name(output.name+'.postprocess');folder.mkdir(parents=True,exist_ok=True)
    entries={}
    for key,path in guides.items():
        destination=folder/(key+'.exr');temporary=destination.with_suffix('.tmp');shutil.copyfile(path,str(temporary));temporary.replace(destination)
        entries[key]={'path':str(destination),'sha256':file_hash(destination)}
    data={'output_sha256':file_hash(output),'engine':engine,'glass':bool(glass),'guides':entries}
    temporary=folder/'manifest.tmp';temporary.write_text(json.dumps(data,indent=2),encoding='utf-8');temporary.replace(folder/'manifest.json')

def recover(output,engine):
    output=Path(output);manifest=output.with_name(output.name+'.postprocess')/'manifest.json'
    if not manifest.is_file():raise ValueError('Denoise inputs were not preserved for '+str(output))
    data=json.loads(manifest.read_text(encoding='utf-8'))
    if data['engine']!=engine or file_hash(output)!=data['output_sha256']:raise ValueError('Denoise recovery does not match the current beauty/denoiser')
    if not {'normal','albedo'}<=set(data['guides']):raise ValueError('Incomplete denoise recovery guides')
    for entry in data['guides'].values():
        if file_hash(entry['path'])!=entry['sha256']:raise ValueError('Denoise recovery guide has changed')
    return {k:v['path'] for k,v in data['guides'].items()}

def through_glass(output):
    """Whether the render was taken through a vintage lens (denoising.through_glass), as preserve was told."""
    return bool(json.loads((Path(output).with_name(Path(output).name+'.postprocess')/'manifest.json').read_text(encoding='utf-8')).get('glass'))

def release(output):
    """The denoiser's guides kept beside a render (preserve), let go of once its denoised copy is made: they were only for
    making that copy after a render stopped between the two. Nothing is said where they cannot be removed."""
    shutil.rmtree(str(Path(output).with_name(Path(output).name+'.postprocess')),ignore_errors=True)
