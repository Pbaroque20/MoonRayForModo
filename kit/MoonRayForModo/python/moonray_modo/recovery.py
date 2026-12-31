# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Stable native checkpoints outside temporary renderer workspaces.

Beside the picture, in <output>.recovery: MoonRay's checkpoint of each file and manifest.json, which says what they belong to. The
next render to the same file goes on from them where the scene is the one they were saved for, also in another session of Modo;
where it is another, it is refused and says what differs. Once the picture is written whole they are let go of (done)."""
import json,math
from pathlib import Path
from .scene_digest import HEAVY,brief
from .sequence_plan import valid_exr

# How far apart two numbers may be and still be the same one, of the larger of them. Modo holds a value set in this session in eight
# bytes and writes four to its file: opened again, an angle of 40 degrees is 39.9999988 and a turned item's zero is 4e-8. Taken for
# another scene, a render cut short with Modo was refused in the next session, which is what its checkpoint is for.
NEAR=1e-6
# What of a scene is not of its picture: how it is looked at, what was said while it was read, and marks of this session's reading.
# Nor whether the graphics card or the processor renders it: a render the card fails is begun again on the processor, by the kit itself,
# and goes on from what was saved.
APART=('recovery','display','preview_buffer','_denoise_guides','warnings','_notices_again','_extras_told','_left_out','_geometry_revision','_materials_read','execution_mode')

def values(settings):
    result={'enabled':settings.get('enabled',False),'resume':settings.get('resume',True),'minutes':settings.get('minutes',1.0)}
    if type(result['enabled']) is not bool or type(result['resume']) is not bool:raise ValueError('Invalid checkpoint setting')
    if type(result['minutes']) not in (int,float) or not math.isfinite(result['minutes']) or not .1<=result['minutes']<=1440:raise ValueError('Checkpoint interval must be 0.1–1440 minutes')
    return result

def prepare(snapshot,destination,width,height,samples,environment,runtime):
    settings=values(snapshot.get('recovery',{}))
    if not settings['enabled']:return None
    destination=Path(destination).resolve();folder=destination.with_name(destination.name+'.recovery');folder.mkdir(parents=True,exist_ok=True)
    clean={k:v for k,v in snapshot.items() if k not in APART}
    assets={}
    def scan(value):
        if isinstance(value,dict):
            # (A mesh's points, faces and the tag of each face name no files, and are millions.)
            for key,child in value.items():
                if key not in HEAVY:scan(child)
        elif isinstance(value,list):
            for child in value:scan(child)
        elif isinstance(value,str) and len(value)<4096:
            try:
                path=Path(value)
                if path.is_absolute() and path.is_file():assets[str(path)]=[path.stat().st_size,path.stat().st_mtime_ns]
                elif '<UDIM>' in value:
                    from .textures import source_tiles
                    for path in source_tiles(value).values():assets[str(path)]=[path.stat().st_size,path.stat().st_mtime_ns]
            except (OSError,ValueError):pass
    scan(clean)
    executable=Path(runtime)/'moonray.exe'
    # What the checkpoint belongs to: the scene, a mesh's points and faces by their digests, being runs of numbers that json does not
    # write. (It was given them as they are: from 0.5 to 0.6.4.2 a render to a file with Save Checkpoints on ended with "Object of type
    # Rows is not JSON serializable" in every scene with a mesh.)
    belongs=json.dumps({'scene':brief(clean),'render':{'size':[width,height],'samples':samples,'environment':environment,'files':assets,
                        'renderer':[str(executable),executable.stat().st_mtime_ns]}},sort_keys=True,default=str)
    manifest=folder/'manifest.json';checkpoint=folder/'frame.exr'
    guides={key:folder/('guide-'+key+'.exr') for key in snapshot.get('_denoise_guides',{})}
    expected=[checkpoint,*guides.values()]
    existing=[path for path in expected if path.exists()]
    # (A render stopped before anything was saved leaves its manifest alone, which holds nothing up.)
    if manifest.exists() and existing:
        saved=json.loads(manifest.read_text(encoding='utf-8'))
        other=differing(saved.get('belongs'),json.loads(belongs))
        if other:raise ValueError('Recovery data belongs to different scene/settings/assets%s. Choose another output filename or move its .recovery folder aside.'%(' (%s)'%', '.join(other) if other!=[''] else ''))
    elif not manifest.exists() and any(folder.iterdir()):raise ValueError('Recovery folder has no manifest; choose another output filename')
    if existing and not settings['resume']:raise ValueError('A checkpoint already exists. Enable Resume matching checkpoint or choose another output filename.')
    if existing and (len(existing)!=len(expected) or not all(valid_exr(path) for path in expected)):raise ValueError('Incomplete checkpoint files; preserve or move the .recovery folder before retrying')
    staged=manifest.with_suffix('.tmp');staged.write_text('{"output": %s, "files": %s,\n"belongs": %s}'%(json.dumps(str(destination)),json.dumps([str(p) for p in expected]),belongs),encoding='utf-8');staged.replace(manifest)
    return {'file':str(checkpoint),'guides':{k:str(v) for k,v in guides.items()},'resume':bool(existing),'minutes':settings['minutes']}

def same(before,now):
    """Whether two readings of a value are one: a number but for its last digits (NEAR), one of a vector, a colour or a matrix's row
    against the largest there; whole numbers and all else exactly."""
    if isinstance(before,dict) and isinstance(now,dict):
        return before.keys()==now.keys() and all(same(held,now[key]) for key,held in before.items())
    if isinstance(before,list) and isinstance(now,list):
        if len(before)!=len(now):return False
        if float in map(type,before) and all(type(held) in (int,float) for held in before+now):
            wide={3:3,4:4,9:3,12:4,16:4}.get(len(before),1)
            return all(_near(before[at:at+wide],now[at:at+wide]) for at in range(0,len(before),wide))
        return all(same(first,second) for first,second in zip(before,now))
    if float in (type(before),type(now)) and type(before) in (int,float) and type(now) in (int,float):return _near([before],[now])
    return type(before) is type(now) and before==now

def _near(before,now):
    if not all(map(math.isfinite,before+now)):return before==now
    room=NEAR*max(map(abs,before+now))
    return all(abs(first-second)<=room for first,second in zip(before,now))

def differing(before,now):
    """What of the scene, or of how it is rendered, is another than what a checkpoint was saved for, by name: [] for nothing, ['']
    where the checkpoint does not say (one of an earlier version)."""
    if not isinstance(before,dict) or not all(isinstance(before.get(part),dict) for part in now):return ['']
    return sorted({key.strip('_').replace('_',' ') for part in now for key in before[part].keys()|now[part].keys()
                   if key not in before[part] or key not in now[part] or not same(before[part][key],now[part][key])})

def done(recovery,destination):
    """This picture is written whole: what was saved on the way to it is let go of, and its folder where nothing else is in it. Kept,
    the next render to the same file was refused once anything in the scene had been edited."""
    destination=Path(destination).resolve();folder=destination.with_name(destination.name+'.recovery')
    if not recovery or Path(recovery['file']).parent!=folder:return
    for path in (recovery['file'],*recovery['guides'].values(),folder/'filter-inputs.exr',folder/'manifest.json'):
        try:Path(path).unlink()
        except OSError:pass
    try:folder.rmdir()
    except OSError:pass

def attributes(recovery,key=None):
    if not recovery:return {}
    path=recovery['guides'][key] if key is not None else recovery['file']
    return {'checkpoint_file_name':path,'resume_file_name':path if recovery['resume'] else ''}
