# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Conservative deltas for our generated RDLA, never for arbitrary user Lua."""
import re

OBJECT = re.compile(r'(\w+\("(?:\\.|[^"\\])*"\)|SceneVariables)\s*\{\s*$')
# A list the scene keeps in its binary file (rdlb.py): its name and fingerprint, in its place in the text.
BINARY = re.compile(r'^\s*-- rdlb \[("(?:\\.|[^"\\])*")\] (\w+)\s*$')
# A whole object on one line, as the helpers of a material are written (shader_library's OpMap limits, a ModoTextureMap).
ONE_LINE = re.compile(r'^\s*(\w+\("(?:\\.|[^"\\])*"\))\s*\{(.*)\}\s*$')
ENTRY = re.compile(r'^\s*\[("(?:\\.|[^"\\])*")\]\s*=\s*(.*?)\s*$')
# A value multiplied by what is connected to it: bind(<an object>, <a value>).
BOUND = re.compile(r'^bind\((\w+\("(?:\\.|[^"\\])*"\))\s*,\s*(.*)\)$')
ATTRIBUTE = re.compile(r'^\s*\[("(?:\\.|[^"\\])*")\]\s*=\s*(.*?)\s*,?\s*$')
STRINGS = re.compile(r'"(?:\\.|[^"\\])*"')
IDENTIFIERS = re.compile(r'\b[A-Za-z_][A-Za-z_0-9]*\b')
LITERALS = {'true','false','Rgb','Rgba','Vec2','Vec3','Vec4','Mat4','blur'}
# These affect layout/geometry representation; rebuild a clean scene context. (Not the picture's size: every session makes its
# next picture at the size the scene then has. Up to 0.6.4.2 a preview window made larger or smaller with RT on had the whole
# scene loaded again, seconds of a heavy one.)
STRUCTURAL = {'"vertices_by_index"',
              '"face_vertex_count"','"part_list"','"part_face_count_list"',
              '"part_face_indices"','"is_subd"','"sub_viewport"','"curves_vertex_count"','"curve_type"'}
# Read by the renderers when their acceleration structures are built (MoonRay's EmbreeAccelerator on a full rebuild,
# XPU2's prepare): a change to them as a value alone left the old rounding and cuts in place (the user, 2026-12-10:
# a material's Rounded Edge Width changed in a running preview did nothing, in every engine). A full load instead.
WHOLE = {'UserData("/modo/round_edges")', 'UserData("/modo/render_booleans")'}
# Render Booleans moved (the user, 2026-12-13: "do the incremental update for render booleans"): with booleans=True their
# description changes as a value, and a cut face's lists (its triangles and parts, made again at each move) as values
# too, in a block rdla marks as a cut face (CUT_FACE, its first line). Such a delta starts with LIVE: a session that
# reads Render Booleans again at each edit takes it (XPU2's preparation does); MoonRay reads them only as its structures
# are built, and is sent the whole scene (persistent._dispatch). A move of a Render Boolean or of a part it cuts reloaded
# the whole scene in every engine.
BOOLEANS = 'UserData("/modo/render_booleans")'
CUT_FACE = '-- render boolean cut face'
LIVE = '-- render booleans changed\n'


# What difference is told of a list that goes beside the change's text (change).
BESIDE = object()


def _plain(value):
    """Whether a value is written out whole: numbers, words and the constructors of values, no object and no local."""
    tokens=STRINGS.sub('',value)
    tokens=re.sub(r'(?<![A-Za-z_])[-+]?\d+(?:\.\d*)?(?:[eE][-+]?\d+)?','',tokens)
    return all(word in LITERALS for word in IDENTIFIERS.findall(tokens))


def _sendable(old, new):
    """Whether an attribute's new value can go as a change: a plain value for a plain value, or another value beside the
    same connection (a colour that an image is multiplied by)."""
    if _plain(old) and _plain(new):return True
    left,right=BOUND.match(old),BOUND.match(new)
    return bool(left and right and left.group(1)==right.group(1) and _plain(left.group(2)) and _plain(right.group(2)))


def _entries(inside):
    """The [name] = value pairs of an object written on one line, in order; None where it is not only that."""
    parts,depth,quoted,start,i=[],0,False,0,0
    while i<len(inside):
        c=inside[i]
        if quoted:
            if c=='\\':i+=1
            elif c=='"':quoted=False
        elif c=='"':quoted=True
        elif c in '({[':depth+=1
        elif c in ')}]':depth-=1
        elif c==',' and depth==0:parts.append(inside[start:i]);start=i+1
        i+=1
    parts.append(inside[start:])
    found=[ENTRY.match(part) for part in parts if part.strip()]
    return None if quoted or depth or not all(found) else [(entry.group(1),entry.group(2)) for entry in found]


def _one_line(old, new):
    """(the object, its changed [name] = value pairs) where two lines are the same object written on one line, with the
    same attributes and only values changed; None otherwise."""
    left,right=ONE_LINE.match(old),ONE_LINE.match(new)
    if not left or not right or left.group(1)!=right.group(1):return None
    before,after=_entries(left.group(2)),_entries(right.group(2))
    if before is None or after is None or [name for name,_ in before]!=[name for name,_ in after]:return None
    changed=[(name,value,was) for (name,was),(_,value) in zip(before,after) if was!=value]
    if any(name in STRUCTURAL or not _sendable(was,value) for name,value,was in changed):return None
    return right.group(1),[(name,value) for name,value,_ in changed]


def live(delta):
    """Whether a delta changes Render Booleans (difference's booleans=True): for a session that reads them again."""
    return bool(delta) and delta.startswith(LIVE)


def _within(before, after, index, done, owner, cut, booleans):
    """The object the line at index is part of (None: of none) and whether that is a cut face's block: looked up from the
    line back to the last that opens or closes an object, or to the one done before, after which owner and cut stood."""
    faced=False
    for i in range(index,done,-1):
        line=after[i]
        if line.rstrip().endswith('{'):
            opened=OBJECT.search(line)
            if opened:return opened.group(1),faced
        if i==index:continue
        line=line.strip()
        if line in ('}', '})'):return None,False
        if booleans and line==CUT_FACE and before[i]==after[i]:faced=True
    return owner,cut or (faced and owner is not None)


def difference(previous, current, heavy=None, why=None, booleans=False):
    """Return changed attribute blocks, or None when a full scene load is needed (why, a list where given: the reason
    added to it, for the log).

    Identical structure/line positions prove object declarations and connections
    have not changed. Only self-contained values may enter the delta; expressions
    referencing Lua locals, bindings, or different scene objects force a reload. A list kept in the scene's binary
    file whose fingerprint changed enters the delta as text, from heavy(object, name) (rdlb.Sink.text_of); BESIDE from it:
    the list goes beside the text (change).
    booleans: Render Booleans' description and cut faces may change (above); the delta then starts with LIVE.
    """
    def no(reason, line=None):
        if why is not None:why.append(reason+(': %s'%line.strip()[:160] if line else ''))
        return None
    before,after=previous.splitlines(),current.splitlines()
    if len(before)!=len(after):return no('its text has %d lines, the one before %d'%(len(after),len(before)))
    owner=None
    cut=False  # the block is a cut face's (CUT_FACE, booleans alone)
    changed=False  # a change only booleans lets through
    changes={}
    done=-1  # the last line looked at, after which owner and cut stand
    # The lines that differ are found first, and only what they are part of is looked up: each of a car's 20,000 lines
    # was looked at for the one that a colour changed.
    for index in [i for i,(old,new) in enumerate(zip(before,after)) if old!=new]:
        old,new=before[index],after[index]
        owner,cut=_within(before,after,index,done,owner,cut,booleans)
        done=index
        if BINARY.match(old) or BINARY.match(new):
            left,right=BINARY.match(old),BINARY.match(new)
            if owner is None or not left or not right or left.group(1)!=right.group(1):return no('a list of the binary file changed place',new)
            if right.group(1) in STRUCTURAL:
                if not cut:return no('%s %s changed'%(owner,right.group(1)))
                changed=True
            if heavy is None:return no('%s %s (in the binary file) changed'%(owner,right.group(1)))
            value=heavy(owner,right.group(1)[1:-1])
            if value is None:return no('%s %s (in the binary file) could not be read'%(owner,right.group(1)))
            if value is not BESIDE:changes.setdefault(owner,[]).append('  [%s] = %s,'%(right.group(1),value))
        elif owner in WHOLE and not (booleans and owner==BOOLEANS):
            return no('%s changed (read as structures are built)'%owner)
        else:
            # An object on a line of its own (a layered material's colour is one's value): loaded whole for it, a car's
            # paint was seen 5 s after its colour changed, its light cache gone (2026-12-26).
            small=_one_line(old,new) if owner is None else None
            if small and small[0] not in WHOLE:
                changes.setdefault(small[0],[]).extend('  [%s] = %s,'%entry for entry in small[1]);continue
            left,right=ATTRIBUTE.match(old),ATTRIBUTE.match(new)
            if owner is None or not left or not right or left.group(1)!=right.group(1):return no('%s: a line that is not a value changed'%(owner or 'the scene'),new)
            if right.group(1) in STRUCTURAL:
                if not cut:return no('%s %s changed'%(owner,right.group(1)))
                changed=True
            if owner==BOOLEANS:changed=True
            value=right.group(2).rstrip(',').strip()
            if not _sendable(left.group(2).rstrip(',').strip(),value):return no('%s %s is not a plain value'%(owner,right.group(1)))
            changes.setdefault(owner,[]).append('  [%s] = %s,'%(right.group(1),value))
        if new.strip() in ('}', '})'):owner=None;cut=False
    return (LIVE if changed else '')+'\n'.join(owner+' {\n'+'\n'.join(values)+'\n}' for owner,values in changes.items())+'\n'


def change(previous, current, sink=None, beside=False, why=None, booleans=False, grown=None, clashing=None):
    """(what changed from one scene text to the next, as difference has it; the long lists that go beside it, or None). sink:
    the rdlb.Sink the next one was written with. beside: whether the session takes a change's lists as a binary scene beside
    its text (persistent.takes_lists), the numbers as they lie in memory: a character's two meshes, posed, took
    0.14 s to write as text and XPU2 0.4 s to read (2026-12-27), of the 2 s until they were seen.
    grown: for a session that takes a change told object by object (scene_objects: something new in the scene, or gone), what earlier ones took
    away; clashing: the names that stand for another kind of object now are added to it, for a text that names them anew."""
    if not beside or sink is None:
        return difference(previous,current,sink.text_of if sink is not None else None,why,booleans),None
    lists=[]
    def heavy(owner,attribute):
        if (owner,attribute) not in sink.lists:return sink.text_of(owner,attribute)
        lists.append((owner,attribute));return BESIDE
    delta=difference(previous,current,heavy,why,booleans)
    if delta is None and grown is not None:
        from . import scene_objects
        try:return scene_objects.grown(previous,current,sink,grown)
        except scene_objects.Unclear as unclear:
            if why is not None:why[:]=[str(unclear.args[0])[:200]]
            if clashing is not None and len(unclear.args)>1:clashing.extend(unclear.args[1])
    return delta,(sink.only(lists) if delta is not None and lists else None)
