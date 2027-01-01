# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Conservative edit classification; unknown dependencies force a full capture."""
import importlib
import itertools

from . import shapes
# What every reading reads anew, nothing of the meshes or the materials made from it: an edit of one has the rest kept (classify). (A cylinder,
# dome, photometric or mesh light and a portal had the whole scene read for each value, up to 2026-12-31.)
LIGHTS={'camera','sunLight','pointLight','areaLight','spotLight','cylinderLight','photometryLight','domeLight','portal','meshLight','lightMaterial',
        'environment','envMaterial'}
# The lights a reading finds anew each time (host.snapshot's scene.items('light')), with their materials: one made or taken away asks nothing
# of the meshes, but for the mesh that a Mesh Light taken away shone from, which is a surface of the scene again (grown).
NEW_LIGHTS=frozenset(('sunLight','pointLight','areaLight','spotLight','cylinderLight','photometryLight','domeLight','portal','meshLight','lightMaterial'))
from . import face_tags
MATERIALS={'advancedMaterial','material.moonrayMoonShine','material.moonrayMaterialX','imageMap','constant','checker','noise','grid','dots','cellular','wood','weave','ripples','gradient','videoStill','imageFolder'}
# And of the Shader Tree: a material, the group it comes in, a texture and where it lies. They are read with the materials of the tags they
# are under (material_edit.touched).
SHADES=frozenset(MATERIALS|{'mask','txtrLocator'})
# What renders nothing by itself (the locator that a scene's first texture lies in is one): what is put in one is told of itself.
BARE=frozenset(('locator','groupLocator'))
# What a scene may gain or lose without being read whole (changes.Changes.new, gone; grown).
GROWS=NEW_LIGHTS|SHADES|BARE|{'mesh','meshInst'}


def grows(kind):
    return kind in GROWS or bool(kind) and _judged_as(kind) in GROWS


def arranges(kind):
    """Whether an item is one the Shader Tree's materials are made of, by where it is in it: a group, a material, a texture layer. (Where a
    texture lies is told by its place.)"""
    return bool(kind) and _judged_as(kind) in SHADES-{'txtrLocator','videoStill','imageFolder'}

def deformers(scene):
    """Whether the scene has anything that deforms a mesh. Where Modo cannot be asked, it is taken to have."""
    bent=deformed_meshes(scene)
    return bent is None or bool(bent)


def deformed_meshes(scene):
    """The meshes something in the scene bends (shapes.bent). None where Modo cannot be asked (then every mesh may be)."""
    return shapes.bent(scene)


def stands_by(mesh):
    """The item a mesh stands where it does by: its own, or the instance's, of an instance that is read as a mesh of its own (a texture is projected
    onto it from where it stands: host._snapshot). By its mesh's, every instance jumped onto it as it was moved."""
    return mesh.get('source_item') or mesh.get('instance_item') or mesh['identity'].split('|')[0]


def projected_items(cache):
    """The items of a reading's meshes whose materials are projected onto them from where they stand (not by UV), whose
    coordinates a move changes. None where the reading cannot tell."""
    try:
        from .coordinates import descriptors
        materials=cache.get('materials') or {}
        tags={tag for tag,material in materials.items() if any(d.get('projection','uv')!='uv' for d in descriptors({tag:material}).values())}
        if not tags:return set()
        return {mesh.get('source_item') or mesh['identity'].split('|')[0] for mesh in cache.get('meshes') or []
                if tags&face_tags.worn(mesh)}
    except Exception:return None


def environment_locator(item):
    """Whether a texture locator places only environment layers (an HDRI's rotation): moving it changes what lights
    the scene from around it, which is read at every update, and no mesh."""
    try:
        if item.type!='txtrLocator':return False
        layers=list(item.itemGraph('shadeLoc').reverse())
        if not layers:return False
        for layer in layers:
            parent=layer.parent
            while parent is not None and parent.type!='environment':
                if parent.type=='polyRender':return False
                parent=parent.parent
            if parent is None:return False
        return True
    except (RuntimeError,LookupError,AttributeError):return False


def environments_turned(scene, snapshot, located):
    """The environments of the scene sent last with the pictures these texture locators place standing where they now do, for a step of
    turning an HDRI (move_only's skies). None where a locator places more than environments' pictures, or turning one is more for the
    renderer than its light's place (environments.placement: layers placed apart, a gradient or a sky among them, another projection)."""
    from .environment_layers import whole
    from .environments import placement
    from .host import world_matrix
    from .textures import known_files
    if not all(environment_locator(scene.item(held)) for held in located):return None
    places={layer.id:world_matrix(scene.item(held)) for held in located for layer in scene.item(held).itemGraph('shadeLoc').reverse()}
    turned=set()

    def stands(entry):
        if entry.get('layer_identity') not in places or 'matrix' not in entry:return entry
        turned.add(entry['layer_identity'])
        return dict(entry,matrix=list(places[entry['layer_identity']]))
    result=[]
    with known_files():
        for environment in snapshot.get('environments') or []:
            before=len(turned)
            now=stands(environment) if environment.get('kind')!='stack' else dict(environment,layers=[stands(layer) for layer in environment.get('layers') or []])
            if len(turned)==before:result.append(environment);continue
            if placement(whole(now),True) is None:return None
            result.append(now)
    return result if turned else None


def touches_particles(scene, identities, cache):
    """Whether an edit moves or changes a Blob or Sprite, or what their particles come from or hang from
    (particles.particle_items, kept in the reading): their mesh and fog are then made again from a full reading."""
    held = set((cache or {}).get('particle_items') or ())
    if not held:
        return False
    try:
        for identity in identities:
            if identity in held:
                return True
            item = scene.item(identity)
            if item.type in ('translation', 'rotation', 'scale') and any(owner.id in held for owner in item.itemGraph('xfrmCore').forward()):
                return True
    except (RuntimeError, LookupError, AttributeError):
        return True
    return False


def _renders_curves(item):
    """Whether Modo's Render Curves is on for a mesh item."""
    try:return bool(item.channel('curves').get())
    except (LookupError,RuntimeError,AttributeError,TypeError):return False


def _judged_as(kind):
    """The type an edited item is judged by. A native material added from Add Layer has a type of its own; it is a material
    like the rest. MoonRay's display and light filters (a film, a Toon filter, a barn door), its volumes (a fog, a cloud, a
    rain) and its shapes (a *dwOcean, a ball) are as its lights are: read at each reading (entities.collect), nothing of the meshes or the
    materials made from them (but see _wears_anew). Another film chosen had the whole scene read again, 1.4 s of Modo's thread on a car
    (2026-12-26), and so had each value of a *dwIceCloud or a *dwOcean, up to 2026-12-31."""
    if kind.startswith('material.dw.') or kind=='material.mtlx':return 'advancedMaterial'
    if _category(kind) in ('displayfilter','lightfilter','volume','geometry'):return 'lightMaterial'
    return kind


def _category(kind):
    """What one of MoonRay's own items is, by its type; None for any other."""
    from .entities import TYPE_PREFIX,catalog
    return (catalog().get(kind[len(TYPE_PREFIX):]) or {}).get('category') if kind.startswith(TYPE_PREFIX) else None


def _wears_anew(scene,identities,cache):
    """Whether one of MoonRay's shapes among these items wears a material of Modo's that nothing rendered wore when the scene was read: it is not
    in what was read (host.snapshot hands on those that are worn)."""
    from .entities import TYPE_PREFIX,channels
    for identity in identities:
        try:item=scene.item(identity)
        except LookupError:continue
        if _category(item.type)!='geometry':continue
        tag=next((str(item.channel(channel).get() or '').strip() for key,channel,*_ in channels(item.type[len(TYPE_PREFIX):]) if key=='modo_material'),'')
        if tag and tag not in (cache.get('materials') or {}):return True
    return False


def _extras_stay(cache):
    """Whether the curves, loose points and fur of a reading can stay as they are, but for those of the items an edit concerns (extra_geometry.Kept)."""
    return not cache.get('extra_geometry') or cache.get('_extras_told') is not None


def _arranges_fur(scene,tree):
    """Whether what is arranged anew in the Shader Tree has a Fur material in it: what it grows on is its group's say."""
    for identity in tree:
        item=scene.item(identity)
        if item.type=='furMaterial' or item.type=='mask' and any(child.type=='furMaterial' for child in item.children(recursive=True)):return True
    return False


def moved_or_camera(scene, identities):
    """Whether an edit of these items moves something or is of a camera, Modo's or a MoonRay one: where a preview that fits its
    window takes the window's size anew (panel._fit_width)."""
    from .entities import TYPE_PREFIX,catalog
    for identity in identities:
        try:kind=scene.item(identity).type
        except LookupError:continue
        if kind in ('camera','translation','rotation','scale'):return True
        if kind.startswith(TYPE_PREFIX) and (catalog().get(kind[len(TYPE_PREFIX):]) or {}).get('category')=='camera':return True
    return False


def read_alone(scene, identities, cache):
    """Why these meshes of a reading as written cannot be read again by themselves; '' where they can."""
    try:
        for identity in identities:scene.item(identity)
    except LookupError:return 'a mesh that is gone'
    if not _extras_stay(cache) or touches_particles(scene,identities,cache):return 'curves, points or particles'
    return 'replicators' if scene.items('replicator',superType=False) else ''


def classify(scene, identities, cache, known=None):
    """What of the scene is to be read again for an edit of these items: True, nothing of the meshes; 'materials';
    'transforms', where the meshes stand; {'dirty_meshes': ...}, those meshes; False, all of it. cache: the reading kept.
    known: in a drag, what its steps so far were found to give another shape, by what they moved (shapes.reshaped): the steps
    after them, that move the same, take it from there."""
    GROWN[:]=[]
    if touches_particles(scene, identities, cache):
        return False
    # The Render item, of which Modo told the picture's size or a setting of the render (changes: anything else of it has the scene
    # read): no edit of a mesh or a material, unless they were read for a picture of that size.
    picture={identity for identity in identities if scene.item(identity).type=='polyRender'}
    if picture:
        if seen_by_size(scene, cache):return False
        identities=set(identities)-picture
        if not identities:return True
    types={_judged_as(scene.item(identity).type) for identity in identities}
    if _wears_anew(scene,identities,cache):return _all_of_it('a material that nothing else wears')
    if 'mesh' in types and types<=LIGHTS|MATERIALS|{'mesh'}:
        # Modo's evaluated geometry too, where each mesh's geometry is its own (own_geometry): the surfaces of the meshes
        # edited are read again, from themselves or from its render cache, the others kept (evaluated.capture); every
        # surface's placement, an instance's or a replica's among them, is read anew all the same. An interior's edit:
        # 2.5 s to read by the render cache; a car with channel modifiers and instances read whole at each edit, 28 s.
        evaluated=cache.get('_evaluated_data') is not None
        # A mesh with Modo's Render Curves on may have curves to render now that it had none (it was just switched on): Modo's render cache
        # makes them, and is asked for all of it.
        if evaluated and any(scene.item(identity).type=='mesh' and _renders_curves(scene.item(identity)) for identity in identities):return _all_of_it('a mesh rendered as curves')
        if not _extras_stay(cache):return _all_of_it('curves, points or particles')
        try:
            edited={identity for identity in identities if scene.item(identity).type=='mesh'}
            if evaluated:
                if not own_geometry(scene) and not _apart(scene,cache,edited):return _all_of_it('meshes that others shape')
            else:
                # (Read as written, a mesh is read with its instances: host.snapshot.)
                if scene.items('replicator',superType=False):return _all_of_it('replicators')
                noted=_noted(scene,cache)
                if noted is None:return _all_of_it('what shapes the meshes is not known')
                # And those that take their shape from one of them: a Wrap's from its cage, a mesh operation's.
                edited|=shapes.taking(noted,edited)
            # Meshes and lights alone: the Shader Tree is as it was, and its stacks' materials are kept. With layers or materials
            # edited beside them (another material on some polygons), theirs are read as an edit of them alone has them.
            layers={identity for identity in identities if _judged_as(scene.item(identity).type) in MATERIALS}
            return {'dirty_meshes':edited,'layers':layers} if layers else {'dirty_meshes':edited,'shading_kept':True}
        except (RuntimeError,LookupError,AttributeError) as exc:return _all_of_it('%s: %s'%(type(exc).__name__,exc))
    if types<=LIGHTS:return True
    # An environment image turned or moved: what is around the scene is read again, the meshes are kept (each step
    # of turning an HDRI read the whole scene again, seconds in a large one).
    try:
        if types<=LIGHTS|{'txtrLocator','translation','rotation','scale'} and 'txtrLocator' in types or types&{'translation','rotation','scale'}:
            located=[scene.item(identity) for identity in identities]
            owners=[o for item in located if item.type in ('translation','rotation','scale') for o in item.itemGraph('xfrmCore').forward()]
            places=[item for item in located if item.type=='txtrLocator']+[o for o in owners if o.type=='txtrLocator']
            others=[item for item in located if item.type not in LIGHTS|{'txtrLocator','translation','rotation','scale'}]+[o for o in owners if o.type!='txtrLocator' and o.type not in LIGHTS]
            if places and not others and all(environment_locator(item) for item in places):return True
    except (RuntimeError,LookupError,AttributeError):pass
    if types<=LIGHTS|MATERIALS:return 'materials'
    # How a texture is laid on, at its locator (its projection, its axis, its UV map, whether it repeats): the materials are read again, and of the
    # meshes those that wear one that asks for other places on the surface now (host.asked_of). Not where Modo displaces the meshes by a texture.
    if 'txtrLocator' in types and types<=LIGHTS|MATERIALS|{'txtrLocator'} and _extras_stay(cache) and not (cache.get('_evaluated_data') or {}).get('_modo_displaced'):
        return {'dirty_meshes':set(),'layers':None}
    if types<=LIGHTS|{'translation','rotation','scale'}:
        owners=[]
        try:
            moves=[]
            for identity in identities:
                item=scene.item(identity)
                if item.type not in LIGHTS:moves.append(identity);owners.extend(item.itemGraph('xfrmCore').forward())
            noted=_noted(scene,cache)
            # (A light or the camera may carry a falloff, or a joint, that shapes a mesh.)
            if owners and all(item.type in LIGHTS for item in owners) and (
                    noted is None or not noted['meshes'] or not shapes.reshaped(scene,dict(noted,driven=False),moves)):return True
            # Meshes read as Modo evaluates them stand where their items do, when that was found to be so at the
            # time they were read: moving one is then a matter of asking its item where it now is.
            plain=cache.get('_evaluated_data') is None
            # Any item moved (a mesh, a group, a locator, the root a whole car hangs from): what hangs from it moves
            # with it, and channel modifiers may move others, so every mesh that stands with its item is asked where
            # it now is (refresh_transforms). Read again from Modo, and only they: copies that stand with no item of
            # their own (a replicator's, _loose_items), meshes the move gives another shape (a joint of a rig, a falloff:
            # shapes.reshaped), and meshes textured from where they stand (a projection). Moving a part of a car with
            # instances read the whole car again, 28 s.
            if (plain or cache.get('_item_transforms')) and owners:
                again=set() if plain else set(cache.get('_loose_items') or ())
                projected=projected_items(cache)
                if projected is None:return False
                again|=projected
                if noted is None:return False
                held=frozenset(moves)
                changed=(known or {}).get(held)
                if changed is None:
                    changed=shapes.reshaped(scene,noted,moves)
                    if known is not None:known[held]=changed
                again|=changed
                if again:
                    # A scene read as written (not evaluated) reads its meshes again by item, the moved ones' places
                    # asked as well; an evaluated one has every surface's place from Modo with them.
                    return {'dirty_meshes':again,'placements':True}
                return 'transforms'
        except (RuntimeError,LookupError,AttributeError):return False
    # Texture locators can change baked coordinate data; mesh/deformer changes can
    # affect other items. They use the full path until dependency evidence exists.
    return False


# Why the last scene that gained or lost something (grown), or whose mesh was edited (classify), was read whole all the same, for the Render
# Log's drag line and the checks.
GROWN=[]


def _all_of_it(why):
    GROWN[:]=[why]
    return False


PLACES=frozenset(('translation','rotation','scale'))


def together(scene, identities, cache, known=None):
    """As classify, for edits of several kinds at once: something moved, a material and a mesh edited, as they gather while nothing follows the
    scene, or as one script makes them. Each kind is judged by itself, and one reading takes in what they ask for. (Judged as one, a part moved and
    its colour changed had the whole scene read.)"""
    found=classify(scene, identities, cache, known)
    if found is not False:return found
    kinds={}
    for identity in identities:
        kind=scene.item(identity).type
        kinds.setdefault('shading' if _judged_as(kind) in MATERIALS else 'place' if kind in PLACES else kind if kind in ('mesh','txtrLocator') else '',set()).add(identity)
    if len(kinds)<2:return False
    dirty,layers,shaded,placed,plain=set(),set(),False,False,True
    for those in kinds.values():
        found=classify(scene, those, cache, known)
        if found is False:return False
        if found is True:continue
        if found=='transforms':placed=True;continue
        shaded=shaded or found=='materials' or 'layers' in found
        if found=='materials':
            if layers is not None:layers|={identity for identity in those if _judged_as(scene.item(identity).type) in MATERIALS}
            continue
        plain=False;dirty|=set(found.get('dirty_meshes') or ());placed=placed or bool(found.get('placements'))
        if 'layers' in found:layers=None if layers is None or found['layers'] is None else layers|set(found['layers'])
    if plain and not (placed and shaded):return 'transforms' if placed else 'materials' if shaded else True
    made={'dirty_meshes':dirty}
    if placed:made['placements']=True
    made.update({'layers':layers} if shaded else {'shading_kept':True})
    return made


def shown_items(scene):
    """The meshes and the instances of meshes that Modo renders now, by identity (host.render_visible)."""
    from .host import render_visible
    return frozenset(item.id for kind in ('mesh','meshInst') for item in scene.items(kind,superType=False) if render_visible(item))


def grown(scene, identities, cache, new, gone, known=None, seen=False, tree=()):
    """What is to be read again where items were made or taken away (new, gone: their identities and what they are, changes.Changes.consume)
    beside an edit of others: as classify has it, with the meshes that are new, and those gone, among its dirty_meshes. A light made read a
    car's scene whole, 1.4 s of Modo's thread (2026-12-31). seen: something was hidden or shown again: the meshes that are rendered now and were
    not (the kept reading's _shown_items) are as new ones, those the other way round as gone. tree: what of the Shader Tree is arranged anew
    (changes.Changes._arranged): all materials are read again, and of the meshes those that one asks for something else (host.asked_of). A layer
    pulled over another had the scene read whole, 1.1 s for a car and 9 for the DeLorean."""
    GROWN[:]=[]
    others=sorted(kind for kind in set(new.values())|set(gone.values()) if not grows(kind))
    if others:return _all_of_it('a %s'%', '.join(others))
    if _wears_anew(scene,new,cache):return _all_of_it('a material that nothing else wears')
    new,gone=({identity:_judged_as(kind) for identity,kind in held.items()} for held in (new,gone))
    if seen:
        try:
            before=cache.get('_shown_items')
            if before is None:return _all_of_it('what was rendered before is not known')
            now=shown_items(scene)
            for held,those in ((new,now-before),(gone,before-now)):
                for identity in those:held.setdefault(identity,scene.item(identity).type)
        except (RuntimeError,LookupError,AttributeError) as exc:return _all_of_it('%s: %s'%(type(exc).__name__,exc))
    tree=set(tree)-set(new)-set(gone)
    meshes={identity for held in (new,gone) for identity,kind in held.items() if kind in ('mesh','meshInst')}
    # What a Mesh Light taken away shone from: a surface of the scene again.
    back={shape['prototype'] for light in cache.get('lights') or () for shape in [light.get('shape')] if shape and light.get('identity') in gone and shape.get('prototype')}-set(gone)
    meshes|=back
    shades={identity for held in (new,gone) for identity,kind in held.items() if kind in SHADES}
    try:
        # The places of what is new are read with it.
        others=set()
        for identity in set(identities)-set(new)-tree:
            item=scene.item(identity)
            owners=item.itemGraph('xfrmCore').forward() if item.type in ('translation','rotation','scale','transform') else ()
            if not owners or not all(owner.id in new for owner in owners):others.add(identity)
        rest=together(scene,others,cache,known) if others else True
        if rest is False:return _all_of_it('an edit beside it: %s%s'%(', '.join(sorted(others)[:4]),': '+GROWN[0] if GROWN else ''))
        made=(dict(rest) if isinstance(rest,dict) else {'placements':True} if rest=='transforms' else {'layers':{
            identity for identity in others if _judged_as(scene.item(identity).type) in MATERIALS}} if rest=='materials' else {'shading_kept':True})
        if shades:
            # Where a texture lies, and the image it shows, are its layer's.
            layers={identity for identity in shades-set(gone) if new[identity] not in ('txtrLocator','videoStill','imageFolder')}
            shown=set()
            for identity in shades-set(gone)-layers:
                try:item=scene.item(identity)
                except LookupError:continue      # (an image as the scene of the images has it)
                those={layer.id for layer in item.itemGraph('shadeLoc').reverse()}-set(new)
                if those and new[identity]=='txtrLocator':return _all_of_it('a texture lies elsewhere')
                shown|=those
            if cache.get('_evaluated_data') is not None:
                under=_under(scene,cache['_evaluated_data'],layers,shades&set(gone))
                if under is None:return _all_of_it('a layer under no material tag')
                meshes|=under-set(gone)
            # The materials of the tags these are under. (Of one that is gone, that cannot be asked: all of them.)
            made.pop('shading_kept',None)
            made['layers']=None if shades&set(gone) else set(made.get('layers') or ())|layers|shown
        if tree:
            # (A particle's place may be a texture's say.)
            if not _extras_stay(cache) or cache.get('particle_items') or _arranges_fur(scene,tree):return _all_of_it('fur, or particles')
            if cache.get('_evaluated_data') is not None:
                within=tree|{child.id for identity in tree if scene.item(identity).type=='mask' for child in scene.item(identity).children(recursive=True)}
                under=_under(scene,cache['_evaluated_data'],within,within)
                if under is None:return _all_of_it('a layer under no material tag')
                meshes|=under-set(gone)
            made.pop('shading_kept',None);made['layers']=None
        if not meshes:
            if not shades and not tree:return rest
            made.setdefault('dirty_meshes',set())
            return made
        # One mesh more or fewer is read as an edited one is (classify), under the same conditions.
        evaluated=cache.get('_evaluated_data') is not None
        if not _extras_stay(cache) or touches_particles(scene,set(new),cache) or set(gone)&set(cache.get('particle_items') or ()):return _all_of_it('curves, points or particles')
        if evaluated and not own_geometry(scene):
            # What bends or makes the meshes of this scene does so to those made or read again here only by a link, which is told of.
            bent=deformed_meshes(scene)
            if bent is None or bent&meshes:return _all_of_it('meshes that others shape')
        if not evaluated and scene.items('replicator',superType=False):return _all_of_it('replicators')
        if evaluated and any(kind=='mesh' and _renders_curves(scene.item(identity)) for identity,kind in new.items()):return _all_of_it('a mesh rendered as curves')
        of=set()
        if not evaluated:
            # Read as written, a mesh carries its instances: theirs are listed anew (host.instances_again), and it is read only where it was
            # not there to be instanced, or each instance is a mesh of its own (a texture projected onto it from where it stands).
            of,held,alone=_instanced(scene,cache,new,gone)
            meshes={identity for identity in meshes if (new.get(identity) or gone.get(identity))=='mesh'}|back
            again={identity for identity in of if identity not in held or identity in alone}
            meshes|=again;of-=meshes
        made['dirty_meshes']=set(made.get('dirty_meshes') or ())|meshes
        if of:made['instances_of']=of
        return made
    except (RuntimeError,LookupError,AttributeError) as exc:return _all_of_it('%s: %s'%(type(exc).__name__,exc))


def _under(scene,data,layers,gone):
    """The items of an evaluated reading (its data) whose surfaces have these new layers in their stacks, or had one of those gone; None where
    that cannot be told. Modo lists a surface's layers as it is read: those kept have the ones of then."""
    from .layers import material_tag,tag_within
    tags=set()
    for identity in layers:
        item=scene.item(identity)
        try:tag=tag_within(item) if item.type=='mask' else material_tag(item,texture=True)
        except ValueError:return None
        if tag=='':return None
        tags.add(tag)
    return {surface['source_item'] for surface in data['surfaces'] if surface.get('source_material',surface.get('material')) in tags
            or not gone.isdisjoint(surface.get('source_layers') or surface.get('layers') or ())}


def instance_source(instance):
    """The mesh an instance is of, through the instances it may be of. ValueError where that is no one mesh."""
    source, visited = instance, set()
    while source.type == 'meshInst':
        if source.id in visited:
            raise ValueError('cyclic instance source')
        visited.add(source.id)
        links = source.itemGraph('source').forward()
        if len(links) != 1:
            raise ValueError('missing or ambiguous source')
        source = links[0]
    if source.type != 'mesh':
        raise ValueError('source is not a mesh')
    return source


def _instanced(scene,cache,new,gone):
    """(the meshes that instances made or taken away are of, the meshes a reading as written holds, those of them whose instances are meshes of
    their own in it)."""
    of,held,alone=set(),set(),set()
    for mesh in cache.get('meshes') or []:
        identity,*more=mesh['identity'].split('|')
        held.add(identity)
        if len(more)>2:alone.add(identity)
        named={name.split('|')[0] for name in mesh.get('instance_ids') or ()}|set(more[2:])
        if named&set(gone):of.add(identity)
    for identity,kind in new.items():
        if kind=='meshInst':
            try:of.add(instance_source(scene.item(identity)).id)
            except ValueError:pass      # (of no one mesh: said where it is read, and not rendered)
    return of,held,alone


def seen_by_size(scene,cache):
    """Whether what was read of the meshes hangs on the picture's size: a texture thrown onto them from the camera (a Front
    projection), Modo's subdivision cut by the view, or its displacement, cut by pixels. Where it cannot be told, it does."""
    from .geometry_cache import cut_by_view
    from .coordinates import descriptors
    try:
        if cut_by_view(scene) or (cache.get('_evaluated_data') or {}).get('_modo_displaced'):return True
        return any(held.get('projection')=='front' for tag,material in (cache.get('materials') or {}).items() for held in descriptors({tag:material}).values())
    except Exception:return True


def _noted(scene,cache):
    """What the reading kept (cache) noted of what shapes its meshes (shapes.note), or, where it noted nothing, what shapes
    them now, unmarked. None where Modo cannot say: any mesh may be shaped by anything."""
    return cache['_shapes'] if '_shapes' in cache else shapes.note(scene,marked=False)


def moves_sky(scene,identities,cache):
    """Whether an edit turns or changes the sun of a physically based sky. That sky is painted from where its sun is,
    so each step of such an edit paints the whole sky again; a drag of it is shown when the button comes up."""
    suns={layer.get('sun_identity') for environment in (cache or {}).get('environments',[]) for layer in environment.get('layers',[]) if layer.get('kind')=='physical'}-{None}
    if not suns:return False
    try:
        for identity in identities:
            if identity in suns:return True
            item=scene.item(identity)
            if item.type in ('translation','rotation','scale') and any(owner.id in suns for owner in item.itemGraph('xfrmCore').forward()):return True
    except (RuntimeError,LookupError,AttributeError):pass
    return False


def surroundings(snapshot):
    """What lights the scene from all around, as something to compare: Modo's environments with their layers, where
    a sky's sun stands, and MoonRay's own environment lights. Each change to it has the preview make and load the
    whole environment again, which a drag cannot keep up with."""
    import json
    lights=[entity for entity in snapshot.get('entities') or [] if entity.get('class') in ('EnvLight','PortalLight')]

    def still(value):
        # Where they stand at the shutter's close left out: a scene read with motion blur (realtime switched on) and one
        # read sharp (a step of a drag) are the same surroundings. Compared with it, the first drag after RT came on
        # waited for the release, as though its environment had changed.
        if isinstance(value,dict):return {key:still(held) for key,held in value.items() if not key.endswith('_close')}
        if isinstance(value,list):return [still(held) for held in value]
        return value
    return json.dumps(still([snapshot.get('environments') or [],lights]),sort_keys=True,default=str)


def transform_targets(scene,identities):
    """Known transform owners and descendants; unknown/instanced dependencies retain the full refresh."""
    if not identities:return None
    try:
        if scene.items('meshInst',superType=False) or scene.items('replicator',superType=False):return None
        if shapes.driven(scene):return None
        # A Scene Proxy's surfaces are the render cache's, placed by it: read again whole.
        if scene.items('proxy',superType=False):return None
        result=set()
        for identity in identities:
            item=scene.item(identity)
            if item.type in LIGHTS:continue
            if item.type not in ('translation','rotation','scale'):return None
            owners=list(item.itemGraph('xfrmCore').forward())
            if not owners:return None
            for owner in owners:
                result.add(owner.id)
                result|=shapes.below(owner)
        return result
    except (RuntimeError,LookupError,AttributeError):return None


# Items that neither bend a mesh nor make one come and go as time passes: meshes, lights, the camera, locators and
# their transforms, groups, the Shader Tree and MoonRay's own items and materials (read again at each moment in any case).
STEADY={'mesh','locator','groupLocator','translation','rotation','scale','transform','txtrLocator','mask','shaderFolder',
        'defaultShader','renderOutput','polyRender','render','actionclip','group','scene','videoStill','imageFolder'}|LIGHTS|MATERIALS

# Items that make no mesh's geometry either, whose part in where things stand is asked again at every moment with the
# items (world_matrix): a transform of another kind (shear), Modo's nodes for rigs (assembly, schmNode), a camera's match,
# a target, and mesh instances, each standing where its own item does (stands_with_items) and followed by it
# (follow_items). Channel modifiers (cm...) are taken with them: what they drive of where an item stands is read with it.
# A tester's car, converted from another renderer, held 83 shears, 51 schematic nodes, ~110 channel modifiers and three
# instanced tyres: each end of the shutter read it whole (8-9 s each), three readings at every edit in MoonLightIPR's realtime.
FOLLOWED={'shear','assembly','schmNode','CameraMatch','targetLocator','meshInst'}


def standing(scene,snapshot):
    """How the meshes of a snapshot read as Modo evaluates it stand: (whether they can be followed by their items at
    all, the items whose copies stand where no item of theirs does). A mesh, or an instance (of its own item, a
    meshInst), that stands where its item does is drawn where its item now stands; copies Modo generates, which are no
    item's (a replicator's), are read again from Modo when anything moves. A fur's strands, grown from their mesh,
    stand with it as well, and are moved with it (refresh_transforms); other extra geometry is not taken to."""
    from .host import world_matrix
    try:
        extra=snapshot.get('extra_geometry') or []
        if any(item.get('kind') not in ('curves','points') or not item.get('source_item') for item in extra):return False,set()
        where,loose={},set()

        def stands(held,identity):
            if identity not in where:where[identity]=world_matrix(scene.item(identity))
            return bool(held) and len(held)==16 and all(abs(a-b)<=1e-5*max(1.0,abs(b)) for a,b in zip(held,where[identity]))
        for mesh in list(snapshot['meshes'])+list(extra):
            if mesh.get('volumetric'):continue
            if 'instances' in mesh:
                named=mesh.get('instance_ids') or []
                if len(named)!=len(mesh['instances']):return False,set()
                for held,identity in zip(mesh['instances'],named):
                    if not stands(held,identity.split('|')[0]):loose.add(identity.split('|')[0])
                continue
            identity=stands_by(mesh)
            if not stands(mesh.get('matrix'),identity):loose.add(identity)
        return bool(where),loose
    except Exception:return False,set()


def stands_with_items(scene,snapshot):
    """Whether each mesh of a snapshot read as Modo evaluates it stands where its item does (standing): then where its
    item now stands is where it is to be drawn."""
    followed,loose=standing(scene,snapshot)
    return followed and not loose


def steady(scene):
    """Whether nothing in the scene deforms a mesh, simulates, generates or copies one: every item is of a STEADY or
    FOLLOWED kind, or a channel modifier. A mesh's geometry is then its own, and no other's depends on it: from one
    moment to another only where items stand changes. Where Modo cannot be asked, it is taken not to be so."""
    try:
        import lx
        service=lx.service.Scene()
        kinds=[service.ItemTypeLookup(name) for name in ('light','textureLayer')]
        if deformers(scene):return False
        for item in scene.iterItems():
            kind=item.type
            if kind in STEADY or kind in FOLLOWED or kind.startswith(('material.','moonray.','cm')) or any(item.TestType(each) for each in kinds):continue
            return False
        return True
    except Exception:return False


# Kinds of item that make no mesh's geometry, beside the steady ones: in a scene read as Modo's evaluated geometry,
# what they do is where things stand, read anew at every reading (own_geometry). Channel modifiers (cm...) drive channels.
NEUTRAL={'assembly','schmNode','shear','CameraMatch','meshInst','replicator','camera','targetLocator'}


def own_geometry(scene):
    """Whether, in a scene read as Modo's evaluated geometry, each mesh's geometry is its own: nothing deforms one, and
    every item is of a kind that makes none (steady kinds, channel modifiers, instances, replicators). A kind not known
    to make none is taken to make some, and the scene is read whole. Where Modo cannot be asked, it is taken not to be so."""
    try:
        import lx
        service=lx.service.Scene()
        kinds=[service.ItemTypeLookup(name) for name in ('light','textureLayer')]
        if deformers(scene):return False
        for item in scene.iterItems():
            kind=item.type
            if kind in STEADY or kind in NEUTRAL or kind.startswith(('material.','moonray.','cm')) or any(item.TestType(each) for each in kinds):continue
            return False
        return True
    except Exception:return False


def _apart(scene,cache,edited):
    """Whether these meshes may be read again by themselves in a scene read as Modo's evaluated geometry in which others are bent: nothing bends or
    makes these, no mesh takes its shape from one of them, and every item is of a kind that makes no surface of its own (surface_list)."""
    from .surface_list import BEGINNINGS,FAMILIES,KINDS
    noted=_noted(scene,cache)
    if noted is None or edited&set(noted['meshes']) or shapes.taking(noted,edited):return False
    try:
        import lx
        service,families=lx.service.Scene(),[]
        for name in FAMILIES:
            try:families.append(service.ItemTypeLookup(name))
            except LookupError:pass      # (no such type in this Modo)
        for item in scene.iterItems():
            kind=item.type
            if kind in STEADY or kind in NEUTRAL or kind in KINDS or kind.startswith(BEGINNINGS) or any(item.TestType(each) for each in families):continue
            return False
        return True
    except Exception:return False


def rigid(scene,snapshot):
    """Whether the meshes of a snapshot hold at any other moment, only moved with their items: nothing in the scene
    deforms a mesh, simulates, generates or copies one (steady), no texture is projected from where a mesh stands, and
    each mesh, and each instance, stands where its own item does. A reading at another moment, for the ends of the
    shutter, is then a matter of asking where the items stand (follow_items), as when an item is moved: not of reading
    every mesh again. Where Modo cannot be asked, it is taken not to be so."""
    try:
        if not steady(scene):return False
        from .coordinates import descriptors
        if any(d.get('projection','uv')!='uv' for d in descriptors(snapshot.get('materials') or {}).values()):return False
        return stands_with_items(scene,snapshot)
    except Exception:return False


def animated(scene,identities):
    """Whether any channel of these items is animated (keyed, or driven by an envelope): a move of items none of whose
    channels is cannot make anything move during the shutter. Where Modo cannot be asked, they are taken to be."""
    try:
        for identity in identities or ():
            item=scene.item(identity)
            if any(channel.isAnimated for channel in item.channels()):return True
        return False
    except Exception:return True


def _instance_items(mesh):
    """The items an instanced mesh's instances are placed by, one for each (instance_ids: "item|0"), or none where
    they are not each named."""
    named=mesh.get('instance_ids') or []
    return [name.split('|')[0] for name in named] if 'instances' in mesh and len(named)==len(mesh['instances']) else []


def item_matrices(scene,snapshot):
    """Where the items of a snapshot's meshes now stand, by item: each mesh's own, and each of its instances' own."""
    from .host import world_matrix
    where={}
    for mesh in snapshot['meshes']:
        # Volumetric fog is placed anew at every reading (volumetrics.capture), where its light and the camera stand.
        if mesh.get('volumetric'):continue
        for identity in [stands_by(mesh)]+_instance_items(mesh):
            if identity not in where:where[identity]=world_matrix(scene.item(identity))
    return where


def follow_items(scene,snapshot,before):
    """A rigid snapshot (rigid) at another moment: each mesh where its item then stands, and each instance where its
    own item then does. One whose item stands where it did (before: item_matrices then) keeps the place it was read
    with, as reading it again would give it."""
    from .ocean_plane import lift
    now=item_matrices(scene,snapshot)
    for mesh in snapshot['meshes']:
        if mesh.get('volumetric'):continue
        identity=stands_by(mesh)
        # An Ocean Plane's mesh takes its item's height alone (ocean_plane.lift).
        if now[identity]!=before.get(identity):mesh['matrix']=lift(now[identity]) if mesh.get('_ocean_plane') else now[identity]
        items=_instance_items(mesh)
        if items:
            # A new list: the meshes of a reading at another moment are copies of the frame's, their lists the same.
            mesh['instances']=[held if now[item]==before.get(item) else now[item] for held,item in zip(mesh['instances'],items)]


# Of the last time (refresh_transforms): whom it asked where they stand, for the next to ask them all at once; and, for each place held against where its
# item was said to stand, what it took, for a step that says the same of it.
_LAST={'whom':(),'took':{}}


def _standing(snapshot,loose=()):
    """The items that refresh_transforms asks for where it cannot tell which of them a move reaches: what each mesh, each copy and all else of a
    snapshot stands with."""
    whom={}
    for mesh in snapshot.get('meshes') or ():
        if mesh.get('volumetric') or mesh.get('boolean_face'):continue
        if 'instances' not in mesh:whom[stands_by(mesh)]=None;continue
        whom.update((identity.split('|')[0],None) for identity in mesh.get('instance_ids') or ())
        if '|' in mesh['identity'] and not mesh.get('source_item') and mesh.get('matrix'):whom[mesh['identity'].split('|')[0]]=None
    for item in snapshot.get('extra_geometry') or ():whom[item.get('source_item') or item['identity'].split('|')[0]]=None
    return tuple(identity for identity in whom if identity not in loose)


def ready(scene,snapshot,loose=()):
    """What the first step of a pull has to find out of a scene, and the steps after it know by then, found while nothing is pulled: the names in each of
    its parts (_named_in), and where all of it stands, which has the plug-in loaded that says so at once. And the modules that a step is written with. The
    first pull in a session had Modo wait for these, 50 ms of the user's Cobra, where the hand has nothing to go by yet.

    In pieces, one at a time (the panel goes on with them while nothing is pulled): at once, they held Modo for 70 ms with the 382 meshes of Sponza."""
    for name in ('scene_moves','scene_objects','motion_steps','pose_steps','cut_steps','places'):
        importlib.import_module('.'+name,__package__);yield name
    for name,value in list(snapshot.items()):
        if name in NOT_NAMED or (_NAMED.get(name) or (None,))[0] is value:continue
        found=set()      # (as _named_in has them, an entry of the part after another)
        for key,entry in value.items() if isinstance(value,dict) else enumerate(value) if isinstance(value,(list,tuple)) else ((None,value),):
            if not (isinstance(value,dict) and key in _GEOMETRY):_names(entry,found);yield name
        _NAMED[name]=(value,frozenset(found))
    from . import places
    whom=_standing(snapshot,loose);yield 'whom'
    if len(whom)>1:places.read(scene,whom)
    _LAST['whom']=whom


def reach(scene,identities,known=None):
    """What a move of these transforms reaches: all they carry (shapes.carried), the texture locators among it, and the items that are to be asked
    where they now stand (transform_targets; None: every one). known: in a drag, what its steps so far were found to reach; those after them move the
    same, and what hangs from what stays as it is meanwhile (the panel lets go of it where Modo tells otherwise). A rig's joints were walked through
    four times a step."""
    key=('reach',frozenset(identities));found=(known or {}).get(key)
    if found is None:
        carried=shapes.carried(scene,identities)
        found=carried,{held for held in carried if scene.item(held).type=='txtrLocator'},transform_targets(scene,identities) if identities else set()
        if known is not None:known[key]=found
    return found


def all_told(known,identities):
    """Whether a drag's steps so far (known) found all that a move of these reaches. Not where an expression or a modifier may carry it further, to the camera
    as well."""
    found=(known or {}).get(('reach',frozenset(identities)))
    return bool(found) and found[2] is not None


_PULLS=itertools.count(1)


def pull_of(known,identities):
    """For the steps of one drag: a number of its own, and all that it moves, one to a line (skins.at_once). None where that cannot be told."""
    if not all_told(known,identities):return None
    key=('pull',frozenset(identities))
    if key not in known:known[key]=(next(_PULLS),'\n'.join(sorted(known['reach',key[1]][0])).encode('utf-8'))
    return known[key]


def refresh_transforms(scene,snapshot,identities=None,loose=(),found=None,known=None):
    """Each mesh of a snapshot where its item now stands (those of identities, the moved transforms, or every one where
    what follows a move cannot be told), an instance where its own item does. Copies that stand with no item of their
    own (loose: standing) keep the places they were read with: they are read again from Modo. found: what those reach, where it is known (reach). known: as
    there, of a drag: whom its steps ask."""
    from .host import world_matrix
    from .ocean_plane import lift
    from . import places
    targets=transform_targets(scene,identities) if found is None else found[2]
    if targets is None:whom=_LAST['whom'] or _standing(snapshot,loose)
    else:
        # Of all that a move carries, what something of the scene stands with: a head's sixty joints are no part of it, and were asked for at each step.
        key=('whom',frozenset(targets));whom=(known or {}).get(key)
        if whom is None:
            whom=sorted(targets.intersection(_standing(snapshot,loose)))
            if known is not None:known[key]=whom
    asked=places.read(scene,whom) if len(whom)>1 else {}
    taken,took=_LAST['took'],{};_LAST['took']=took

    def where(held,identity,shape=None):
        # Where the item stands, or the place it was read with where that is the same: Modo's render cache and the
        # item's world matrix differ in their last digits, and every mesh given a new matrix so had the renderer
        # prepare the whole scene again (a car's 335 objects for one part moved). shape: what of it the mesh takes.
        # A mesh of no item of Modo's keeps the place it was read with.
        if identity not in asked:
            try:asked[identity]=world_matrix(scene.item(identity))
            except LookupError:asked[identity]=None
        if asked[identity] is None:return held
        now=shape(asked[identity]) if shape else asked[identity]
        last=taken.get((identity,id(held)))
        if last is not None and last[0] is held and last[1]==now:took[identity,id(held)]=last;return last[2]
        gives=held if held and len(held)==16 and all(abs(a-b)<=1e-6*max(1.0,abs(b)) for a,b in zip(held,now)) else now
        took[identity,id(held)]=(held,now,gives)
        return gives
    def still(held,keys,placed,index=None):
        # A placement moved in a scene read with motion blur (a step of a drag from it): where it stands at the shutter's
        # close and at the frame (motion.apply_motion) made the same, the move shown sharp where it now is. Left as they
        # were, a drag of a keyed dragon was drawn from its frame placement, where the drag began, until the release.
        for key in keys:
            if key not in held:continue
            if index is None:held[key]=list(placed)
            elif isinstance(held[key],list) and index<len(held[key]):
                held[key]=list(held[key]);held[key][index]=list(placed)
        # And no moments of its shutter (motion_steps): it is sharp.
        if index is None:held.pop('matrix_steps',None)
        elif held.get('instances_steps'):held['instances_steps']=[None if k==index else steps for k,steps in enumerate(held['instances_steps'])]
    for mesh in snapshot['meshes']:
        if mesh.get('volumetric'):continue
        # A Render Boolean's cut face is no item of Modo's: placed anew with its mesh (render_booleans.again, panel). Asked
        # for its item, the preview stopped on a drag's release ("Render unavailable"; the user, 2026-12-13): a scene with
        # channel modifiers has every mesh placed again.
        if mesh.get('boolean_face'):continue
        if 'instances' in mesh:
            # Read as written, its mesh's own place too, which no renderer draws it by: the next whole reading has it so.
            own=mesh['identity'].split('|')[0]
            if '|' in mesh['identity'] and not mesh.get('source_item') and mesh.get('matrix') and own not in loose and (targets is None or own in targets):
                mesh['matrix']=where(mesh['matrix'],own)
            # An evaluated instance is named by its item and its place among that item's copies ("item|0").
            before=mesh['instances']
            mesh['instances']=[held if identity.split('|')[0] in loose else where(held,identity.split('|')[0])
                               for held,identity in zip(mesh['instances'],mesh['instance_ids'])]
            for index,(held,now) in enumerate(zip(before,mesh['instances'])):
                if now is not held:still(mesh,('instances_close','instances_frame'),now,index)
        else:
            identity=stands_by(mesh)
            if identity in loose:continue
            # An Ocean Plane's mesh takes its item's height alone (ocean_plane.lift): its rings stand under the camera.
            if targets is None or identity in targets:
                held=mesh.get('matrix')
                mesh['matrix']=where(held,identity,lift if mesh.get('_ocean_plane') else None)
                if mesh['matrix'] is not held:still(mesh,('matrix_close','matrix_frame'),mesh['matrix'])
    def extra(entries):
        placed=[]
        for item in entries:
            identity=item.get('source_item') or item['identity'].split('|')[0]
            if targets is None or identity in targets:
                held=item.get('matrix');item=dict(item,matrix=where(held,identity))
                if item['matrix'] is not held:still(item,('matrix_close','matrix_frame'),item['matrix'])
            placed.append(item)
        return placed
    snapshot['extra_geometry']=extra(snapshot.get('extra_geometry',[]))
    data=snapshot.get('_evaluated_data')
    if data is not None:
        # What is kept of the scene as Modo evaluated it (host._snapshot, evaluated_extras) at the same places: an edit of a
        # material makes the meshes from it again, and put a part that had been moved back where it was first read (2026-12-26).
        def surface(held):
            identity=held['source_item']
            if identity in loose or not (targets is None or identity in targets):return held
            now=where(held.get('matrix'),identity)
            return held if now is held.get('matrix') else dict(held,matrix=now)
        data=dict(data,surfaces=[surface(held) for held in data.get('surfaces') or ()])
        if '_lines' in data:data['_lines']=(extra(data['_lines'][0]),data['_lines'][1])
        snapshot['_evaluated_data']=data
    if targets is None:_LAST['whom']=tuple(asked)


def out_of_place(scene,snapshot,loose=()):
    """The last transforms of a followed drag looked at (panel._drag_settled): every mesh, instance and the camera of the
    scene sent last (snapshot) that stands with its item, against where its item now stands in Modo. None where all are
    in place; else (the scene with each of them where its item now stands, the identities moved), for a drag whose last
    step was not sent, or that moved what Modo did not tell of. An Ocean Plane's mesh is held at its item's height alone
    (ocean_plane.lift). Left as they are: volumes, copies that stand where no item does (loose), and what Modo cannot say."""
    from .host import world_matrix
    from .ocean_plane import lift
    asked={}

    def now(identity):
        if identity not in asked:asked[identity]=world_matrix(scene.item(identity))
        return asked[identity]

    def off(held,where):
        return not held or len(held)!=16 or any(abs(a-b)>1e-5*max(1.0,abs(b)) for a,b in zip(held,where))
    moved,meshes=set(),[]
    for mesh in snapshot.get('meshes') or []:
        try:
            if mesh.get('volumetric'):pass
            elif mesh.get('_ocean_plane'):
                identity=mesh.get('source_item') or mesh['identity'].split('|')[0]
                if mesh.get('matrix') and off(mesh['matrix'],lift(now(identity))):
                    moved.add(identity);mesh=dict(mesh,matrix=lift(now(identity)))
            elif 'instances' in mesh:
                named=mesh.get('instance_ids') or []
                if len(named)==len(mesh['instances']):
                    placed=[held if identity.split('|')[0] in loose or not off(held,now(identity.split('|')[0])) else now(identity.split('|')[0])
                            for held,identity in zip(mesh['instances'],named)]
                    if placed!=list(mesh['instances']):
                        moved.update(identity.split('|')[0] for held,identity,new in zip(mesh['instances'],named,placed) if new is not held)
                        mesh=dict(mesh,instances=placed)
            elif mesh.get('matrix'):
                identity=stands_by(mesh)
                if identity not in loose and off(mesh['matrix'],now(identity)):
                    moved.add(identity);mesh=dict(mesh,matrix=now(identity))
        except (RuntimeError,LookupError,AttributeError,TypeError):pass
        meshes.append(mesh)
    camera=snapshot.get('camera') or {}
    try:
        if camera.get('identity') and camera.get('matrix') and off(camera['matrix'],now(camera['identity'])):
            moved.add(camera['identity'])
            camera=dict(camera,matrix=now(camera['identity']))
            if 'matrix_close' in camera:camera['matrix_close']=list(camera['matrix'])
    except (RuntimeError,LookupError,AttributeError,TypeError):pass
    if not moved:return None
    return dict(snapshot,meshes=meshes,camera=camera),moved


# What each part of a scene sent names, beside its meshes, its extra geometry and its camera (move_only): the part itself, and the
# names in it. A part that is the same object is not walked again.
_NAMED={}


# Geometry held outside the meshes (a Mesh Light's Prototype shape, lights' 'shape': its 'vertices' and 'faces'): numbers
# alone, never a name. Walked, the Christmas Tree's light string (306,176 polygons) held Modo 1.8 s at a drag's first step
# (2026-12-14: "on a heavy scene like christmas tree ... camera drags update even quicker").
_GEOMETRY=frozenset(('vertices','faces'))


def _names(value,found):
    if isinstance(value,str):found.add(value.split('|')[0])
    elif isinstance(value,dict):
        for key,entry in value.items():
            if key not in _GEOMETRY:_names(entry,found)
    elif isinstance(value,(list,tuple)):
        for entry in value:
            if isinstance(entry,(str,dict,list,tuple)):_names(entry,found)


# What a snapshot holds of its items themselves, which is not looked through for their names.
NOT_NAMED=('meshes','extra_geometry','camera')


def _named_in(snapshot,aside=()):
    """The names in each part of a snapshot but its meshes, extra geometry and camera, and those left aside: a set a part. Found once
    while a part is the same object, as all but the lists that hold what a drag moves stay through it (move_only): a lamp's step
    walked the whole of the scene again, its list of lights being a new one each time."""
    out=[]
    for name,value in snapshot.items():
        if name in NOT_NAMED or name in aside:continue
        held=_NAMED.get(name)
        if held is None or held[0] is not value:
            found=set();_names(value,found)
            held=_NAMED[name]=(value,frozenset(found))
        out.append(held[1])
    return out


def named_elsewhere(snapshot):
    """Every string a snapshot holds outside its meshes, extra geometry and camera (identities among them): an item
    named there (a light, a texture locator, a MoonRay item, a dicing camera) renders by more than its matrix."""
    return frozenset().union(*_named_in(snapshot))


def named_among(snapshot,identities,aside=()):
    """Those of some items that a snapshot names elsewhere (named_elsewhere), but for the parts left aside."""
    if not identities:return set()
    parts=_named_in(snapshot,aside)
    return {identity for identity in identities if any(identity in names for names in parts)}


# Parts of a scene sent that name items only as who they are, never by where they stand, or that are the items' own
# records made new by a drag (placed_records): a light's light links, an object's settings and Cryptomatte name, a
# MoonRay item naming another (a filter its light, a mesh light its mesh: written from that one's record).
NAMES_ONLY=('lights','entities','asset_owners','production','native_light_links','cryptomatte_objects','motion_policies','warnings','_notices_again','_extras_told','_left_out')


def named_by_place(snapshot,identities,aside=()):
    """Those of some items that a snapshot names outside its meshes, extra geometry and camera and outside NAMES_ONLY (and what else is
    left aside): named there (a texture locator, an environment's sun, a scene reference, a dicing camera), an item renders by more
    than its matrix."""
    return named_among(snapshot,identities,NAMES_ONLY+tuple(aside))


def placed_records(scene,snapshot,result,identities,camera):
    """The records of the moved items (identities) that are only their place, made new in result: a Modo light, a MoonRay
    item, a geometry file's owner. The set placed; None where one is not only its place: a Mesh Light (its Prototype's
    shape), a sun placed by its Sun Position channels (host.snapshot sets its matrix from them), the camera's own."""
    from .host import world_matrix
    placed=set()

    def moved(record):
        place=world_matrix(scene.item(record['identity']))
        return dict(record,matrix=place,**({'matrix_close':list(place)} if 'matrix_close' in record else {}))
    lights=snapshot.get('lights') or []
    for light in lights:
        if light.get('identity') in identities:
            if light.get('kind')=='MeshLight' or light.get('shape') is not None:return None
            if light.get('kind')=='DistantLight':
                try:
                    if scene.item(light['identity']).channel('sunPos').get():return None
                except (AttributeError,LookupError,RuntimeError,TypeError):return None
            placed.add(light['identity'])
    if placed:
        result['lights']=[moved(light) if light.get('identity') in placed else light for light in lights]
    entities=result.get('entities') or snapshot.get('entities') or []
    mine={entity.get('identity') for entity in entities if entity.get('identity') in identities and entity.get('identity')!=camera}
    if mine:
        result['entities']=[moved(entity) if entity.get('identity') in mine else entity for entity in entities]
        placed|=mine
    owners=snapshot.get('asset_owners') or {}
    theirs={identity for identity in owners if identity in identities}
    if theirs:
        result['asset_owners']=dict(owners,**{identity:dict(owners[identity],matrix=world_matrix(scene.item(identity))) for identity in theirs})
        placed|=theirs
    return placed


def at_time(scene,snapshot,loose=(),cuts=False,poses=(),quick=True):
    """The scene sent last (snapshot) where all of it stands at the moment Modo now shows, for the time pulled along the timeline: the camera, every mesh,
    light and MoonRay item, and the points of what something bends (poses: those mesh items, pose_steps). Nothing else of it is read: what else a moment
    brings (a colour that is keyed, an image of a sequence, particles, a sea) comes with the reading once the mouse is let go. None where the scene
    cannot be told so: a dicing camera, whose every place cuts the meshes anew."""
    from .host import world_matrix
    from . import places
    camera=snapshot.get('camera') or {};identity=camera.get('identity')
    if not identity:return _refused('no camera')
    try:
        result=dict(snapshot)
        entities=snapshot.get('entities') or []
        lit=[light['identity'] for light in snapshot.get('lights') or [] if light.get('identity') and light.get('kind')!='MeshLight' and light.get('shape') is None]
        own=[entity['identity'] for entity in entities if entity.get('identity')]
        asked=places.read(scene,[identity]+lit+own)
        def where(name):
            if name not in asked:
                try:asked[name]=world_matrix(scene.item(name))
                except (LookupError,RuntimeError):asked[name]=None
            return asked[name]
        def moved(record,place):
            held=record.get('matrix')
            if place is None or held and len(held)==16 and all(abs(a-b)<=1e-6*max(1.0,abs(b)) for a,b in zip(held,place)):return record
            return dict(record,matrix=list(place),**({'matrix_close':list(place)} if 'matrix_close' in record else {}))
        result['camera']=moved(camera,where(identity))
        if result['camera'] is not camera and snapshot.get('dicing_camera'):return _refused('dicing camera')
        def stands(light):
            # (A sun placed by its Sun Position is where the hour has it, which its item does not say.)
            if light.get('kind')!='DistantLight':return True
            try:return not scene.item(light['identity']).channel('sunPos').get()
            except (AttributeError,LookupError,RuntimeError,TypeError):return False
        lights=[moved(light,where(light['identity'])) if light.get('identity') in lit and stands(light) else light for light in snapshot.get('lights') or []]
        if any(a is not b for a,b in zip(lights,snapshot.get('lights') or [])):result['lights']=lights
        from .camera import SPHERICAL,spherical_place
        def placed(entity):
            name=str(entity.get('identity') or '')
            if name==identity+SPHERICAL:return moved(entity,spherical_place(result['camera']['matrix'],entity.get('spherical_vr','min_longitude' not in entity.get('parameters',{}))))
            return moved(entity,where(name)) if name else entity
        those=[placed(entity) for entity in entities]
        if any(a is not b for a,b in zip(those,entities)):result['entities']=those
        meshes=snapshot.get('meshes') or []
        result['meshes']=[dict(mesh) for mesh in meshes]
        refresh_transforms(scene,result,None,loose=loose)
        if poses:
            from .pose_steps import posed
            result['meshes']=posed(scene,result['meshes'],poses,quick=quick)
            if result['meshes'] is None:return _refused('a pose whose points cannot be had')
        # (What stands where it stood is the very record it was: a step says nothing of it.)
        result['meshes']=[held if len(held)==len(now) and all(now.get(key) is value for key,value in held.items()) else now for held,now in zip(meshes,result['meshes'])]
        if all(a is b for a,b in zip(meshes,result['meshes'])):result['meshes']=meshes
        if cuts and snapshot.get('render_booleans'):
            from .render_booleans import followed
            followed(result,{cutter['identity']:world_matrix(scene.item(cutter['identity'])) for cutter in snapshot['render_booleans']},cuts==COME_AND_GO)
        return result
    except (RuntimeError,LookupError,AttributeError,KeyError,TypeError) as exc:return _refused(type(exc).__name__+': '+str(exc))


MOVES=('translation','rotation','scale','transform')
# move_only's cuts, for a renderer whose steps may have cut faces that the scene it holds has not.
COME_AND_GO='come and go'


# Why move_only last declined a drag, for probes and the Render Log.
REFUSED=[]


def _refused(why):
    REFUSED[:]=[why]
    return None


def camera_moves_only(scene,snapshot,identities):
    """Where the camera of a snapshot now stands, when every item edited (identities) is one of its own transforms: an edit
    that moves the camera alone, nothing else in the scene. None for any other edit, the camera's own settings too."""
    from .host import world_matrix
    identity=(snapshot.get('camera') or {}).get('identity')
    if not identity or not identities:return None
    # Curves as wide as so many pixels (Modo's Curve Radius in pixels) are as wide as that from where the camera stood.
    if any(entry.get('screen_radius') for entry in list(snapshot.get('extra_geometry') or [])+list(snapshot.get('meshes') or [])):return None
    try:
        for held in identities:
            item=scene.item(held)
            if item.type not in ('translation','rotation','scale'):return None
            owners=list(item.itemGraph('xfrmCore').forward())
            if not owners or any(owner.id!=identity for owner in owners):return None
        return world_matrix(scene.item(identity))
    except (RuntimeError,LookupError,AttributeError):return None


def move_only(scene,snapshot,identities,camera_moved=False,loose=(),camera_matrix=None,watched=None,skies=False,cuts=False,poses=(),quick=False,known=None):
    """The scene sent last (snapshot) with only where things stand made new, for a drag that moves the camera rendered
    through or items that hang meshes: the transforms moved (identities) and every mesh and camera they carry asked
    where they now stand, nothing else read; a light or MoonRay item it moves is given its new place too (placed_records).
    None where the drag may change anything more: an item it moves is named where its place matters (a texture locator,
    a sky's sun, a scene reference: named_by_place), is a light placed by more than its matrix (a Mesh Light, a sun by
    its Sun Position), is a volume or a dicing camera, or Modo moves more than can be told (instances, replicators,
    channel modifiers; transform_targets). watched: the camera navigated (the panel's _camera_moved), when it is a MoonRay
    camera item chosen to render through rather than the scene's camera (Modo's render camera). skies: an environment's picture
    turned is a move as well (environments_turned), for a renderer that takes it as one. cuts: a Render Boolean moved is one too, or
    a part it cuts, the cut faces made again where they now stand (render_booleans.followed), for a renderer that takes those;
    COME_AND_GO: for one that takes cut faces the scene sent has not. poses: the mesh items these moves bend (a joint's), their points read
    anew (pose_steps; quick: a step, by their skins where they have one), for a renderer that takes those alone. known: what the drag's steps so far
    were found to reach (reach). Reading a heavy car again for
    each step of a camera drag held Modo ~150 ms a step; this asks it only for matrices."""
    from .host import world_matrix
    camera=snapshot.get('camera') or {}
    identity=camera.get('identity')
    if not identity:return _refused('no camera')
    try:
        for held in identities:
            if scene.item(held).type not in MOVES:return _refused('not a move: '+scene.item(held).type+'')
        # What the moved transforms carry: their items and all that hangs from them. Where Modo may move more than that
        # (instances, replicators, channel modifiers: transform_targets cannot tell), every mesh is asked where it now
        # stands, as a move read the usual way does; what else they carry must still be only meshes and the camera.
        found=reach(scene,identities,known);carried,located,targets=found
        if identities and not carried:return _refused('what moves cannot be told')
        # A texture locator moved or turned (an environment picture's rotation, a projected texture's place): what it
        # places is read anew, not where it stands. The scene records an environment's rotation as numbers, not by the
        # locator's name, so named_by_place below did not catch it: each step of turning an HDRI went out with the
        # environment as it was, XPU2 RT redrawing the same light, and the release too, until a value was typed (a
        # tester, 2026-12-21: "It doesn't pick up the changes when dragging, but when entering values they are used").
        # Its new place among them is what a step of it is, for XPU2 RT (the user, 2026-12-30: "see if you can make the environment
        # hdri rotations also draggable instead of updating on release").
        environments=environments_turned(scene,snapshot,located) if located and skies else None
        if located and environments is None:return _refused('a texture locator')
        if targets is None:targets=carried
        if identity in targets:camera_moved=True
        # A dicing camera may be the camera moved, which tessellates the meshes from where it stands.
        if camera_moved and snapshot.get('dicing_camera'):return _refused('dicing camera')
        targets=set(targets)-{identity}-located
        cutters={str(cutter.get('identity')) for cutter in snapshot.get('render_booleans') or ()}&targets if cuts else set()
        targets-=cutters
        # An item named elsewhere in the scene: refused where that names it by where it stands (named_by_place: a texture
        # locator, an environment's sun); else its own record (a light, a MoonRay item) is given its new place below.
        # Up to 0.5.7.1 any light or MoonRay item dragged was refused, each step read the usual way: lights and MoonRay
        # items dragged slowly, and under XPU2 RT not at all until the release (the user, 2026-11-29).
        # (What the Render Booleans cut is named with them, and is followed with cuts.)
        named=named_among(snapshot,targets);by_place=named_by_place(snapshot,named,('render_booleans',) if cuts else ())
        if by_place:return _refused('named elsewhere: '+','.join(sorted(by_place)[:4]))
        meshes=snapshot.get('meshes') or []
        if any(mesh.get('volumetric') and (mesh.get('source_item') or mesh['identity'].split('|')[0]) in targets for mesh in meshes):return _refused('a volume')
        if targets&set(snapshot.get('particle_items') or ()):return _refused('particles')
        # A Render Boolean, or what it cuts, moved: its cut faces are worked out anew (render_booleans.again), which a
        # move alone does not do; with cuts, below.
        cutting=set()
        for cutter in snapshot.get('render_booleans') or ():
            cutting.update([str(cutter.get('identity')),str(cutter.get('surface'))]+[str(cut).split('|')[0] for cut in cutter.get('cuts') or ()])
        if targets&cutting and not cuts:return _refused('a Render Boolean or what it cuts')
        result=dict(snapshot)
        if environments is not None:result['environments']=environments
        # A MoonRay camera item chosen to render through (camera_choice) is not the scene's camera, which stays Modo's
        # render camera: the viewport navigated through it moves its own record (entities.render_camera), which every
        # engine renders through, and leaves the Modo camera where it stands. Its place was put on the Modo camera
        # before, and the picture stayed where the drag began until the release (the user, 2026-11-29).
        if camera_moved and watched and watched!=identity:
            entities=snapshot.get('entities') or []
            if not any(entity.get('identity')==watched for entity in entities):return _refused('the camera navigated is not in the scene sent')
            place=list(camera_matrix) if camera_matrix else world_matrix(scene.item(watched))
            result['entities']=[dict(entity,matrix=list(place),**({'matrix_close':list(place)} if 'matrix_close' in entity else {}))
                                if entity.get('identity')==watched else entity for entity in entities]
            camera_moved=False
        # camera_matrix: where a viewport navigated through the camera looks from, before Modo moves the camera itself.
        if camera_moved:
            result['camera']=dict(camera,matrix=list(camera_matrix) if camera_matrix else world_matrix(scene.item(identity)))
            # Read with motion blur, it stands there at the shutter's close too: the step is shown sharp (refresh_transforms).
            if 'matrix_close' in camera:result['camera']['matrix_close']=list(result['camera']['matrix'])
            # A Modo camera of Spherical Map or Spherical VR renders through the spherical camera made for it
            # (host.spherical_camera): it goes where the camera now stands, or every engine kept showing where it was.
            # Read with motion blur, it stands there at the shutter's close too, as the camera does (a step shown sharp).
            from .camera import SPHERICAL,spherical_place
            def placed(entity):
                place=spherical_place(result['camera']['matrix'],entity.get('spherical_vr','min_longitude' not in entity.get('parameters',{})))
                return dict(entity,matrix=place,**({'matrix_close':list(place)} if 'matrix_close' in entity else {}))
            if any(entity.get('identity')==identity+SPHERICAL for entity in snapshot.get('entities') or ()):
                result['entities']=[placed(entity) if entity.get('identity')==identity+SPHERICAL else entity for entity in snapshot['entities']]
            # A MoonRay camera item rendered through is written from its own record (entities.render_camera: MoonRay's
            # and XPU2's camera_lines, MoonLightIPR's camera_view), not from the scene's camera: it goes where the camera
            # now stands too. Only the Modo camera moved with a drag before; through a MoonRay camera every engine kept
            # showing where the drag began until the mouse was let go (the user, 2026-11-29).
            if any(entity.get('identity')==identity for entity in snapshot.get('entities') or ()):
                place=result['camera']['matrix']
                result['entities']=[dict(entity,matrix=list(place),**({'matrix_close':list(place)} if 'matrix_close' in entity else {}))
                                    if entity.get('identity')==identity else entity for entity in result.get('entities') or snapshot['entities']]
        if named and placed_records(scene,snapshot,result,named,identity) is None:return _refused('a light placed by more than its matrix')
        # (With a Render Boolean alone, every mesh all the same where Modo may move more than can be told: found.)
        if targets or (cutters and found[2] is None):
            result['meshes']=[dict(mesh) for mesh in meshes]
            refresh_transforms(scene,result,identities,loose=loose,found=found if identities else None,known=known)
        if poses:
            from .pose_steps import posed
            result['meshes']=posed(scene,result.get('meshes') or (),poses,quick=quick,pull=pull_of(known,identities) if quick else None)
            if result['meshes'] is None:return _refused('a pose whose points cannot be had')
        if cuts and snapshot.get('render_booleans') and (cutters or any((mesh.get('source_item') or mesh['identity'].split('|')[0]) in targets for mesh in meshes)):
            from .render_booleans import followed
            # (A part that is not cut and cannot be told so either goes as anything else does: cut once it is let go of.)
            if not followed(result,{cutter:world_matrix(scene.item(cutter)) for cutter in cutters},cuts==COME_AND_GO) and (cutters or targets&cutting):
                return _refused('a cut the scene has no place for')
        return result
    except (RuntimeError,LookupError,AttributeError,KeyError,TypeError) as exc:return _refused(type(exc).__name__+': '+str(exc))
