# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A scene read out of Modo made ready to render with the scene's MoonRay settings: its render settings, outputs,
display, environment and light multipliers and surfaces. Shared by the preview window and Export as MoonRay Scene,
which needs no preview window open."""

# An object's rounded edges (its MoonRay tab; round_edges.py), which need no object overrides.
ROUND_KEYS = ('round_width', 'round_width_unit', 'round_angle', 'round_same_surface', 'round_highlights')


def without_override(settings):
    """An object's MoonRay tab settings with its object overrides off: none, so dormant settings leave the scene as it
    was, but its rounded edges where its Rounded Edge Width is set (they need no overrides; they were dropped here, so
    the tab's rounding never reached a renderer)."""
    held = settings or {}
    kept = {'override': False}
    try:
        width = float(held.get('round_width') or 0.0)
    except (TypeError, ValueError):
        width = 0.0
    if width > 0.0:
        kept.update({key: held[key] for key in ROUND_KEYS if key in held})
    return kept


def values():
    """The scene's MoonRay settings, complete, as the preview window reads them (the beauty as the buffer shown)."""
    from . import properties, scene_settings
    try:
        from . import modo_color
        modo_color.refresh()
    except Exception:
        pass
    try:
        stored = properties.scene_settings()
    except Exception:
        stored = {}
    held = scene_settings.complete(stored)
    held['preview_buffer'] = 'beauty'
    return held


def shown(values):
    """How the scene's pictures are shown (display.values): its display settings, in its working space."""
    from .display import values as display_values
    display = display_values(dict(values['display'],working_space=values['asset_settings'].get('working_space','rec709')))
    if display['working_space']=='acescg' and display['view']=='ocio' and display['source']=='Linear Rec.709 (sRGB)':display['source']='ACEScg'
    return display


def configure(scene, values):
    scene['render_settings'] = values['render']
    scene['scene_variables'] = values['scene_variables']
    # The compositor's graph goes with the scene so that a render to a file can write its composite beside it.
    scene['compositor'] = values['compositor']
    scene['aovs'] = values['aovs']
    # A Blob set to render as Modo does (Light Links, Emitters and Volumes > Blob lighting) is lit by no light but the
    # environment, its light links set so for every engine (particles.blob_lighting).
    from .particles import blob_lighting
    scene['production']=blob_lighting(scene.get('meshes',[]),values['production'])
    scene['asset_settings']=values['asset_settings']
    from .extra_geometry import attach as attach_geometry
    attach_geometry(scene,values['production'])
    # An object set to cast no shadow (Light Links, Emitters and Volumes): its meshes and strands are not seen by
    # shadow rays, in MoonRay and MoonLightIPR alike.
    from .lighting import owner
    objects=(values['production'] or {}).get('objects',{})
    if any(v.get('cast_shadows') is False for v in objects.values()):
        for key in ('meshes','extra_geometry'):
            held=[]
            for geometry in scene.get(key,[]):
                if objects.get(owner(geometry),{}).get('cast_shadows') is False:
                    visibility=list(geometry.get('visibility') or [True]*6)
                    visibility[5]=False
                    geometry=dict(geometry,visibility=visibility)
                held.append(geometry)
            scene[key]=held
    scene['custom_aovs']=values['custom_aovs']
    scene['recovery']=values['recovery']
    # Kept out of a scene that does not ask for it, so that a checkpoint saved before still matches.
    if values['deep']['enabled']:scene['deep']=values['deep']
    # Likewise the EXR's compression, where it is not MoonRay's zip, and its parts.
    if values['exr']!={'compression':1,'dwa_level':85.0,'multipart':False,'cryptomatte_file':False}:scene['exr']=values['exr']
    scene['preview_buffer'] = values['preview_buffer']
    # MoonLightIPR's own firefly controls (moonlightipr_scene), apart from MoonRay's in render_settings.
    own = values.get('moonlightipr') or {}
    scene['_moonlightipr_clamp_depth'] = int(own.get('clamp_depth', 1))
    # The Texture Manager's sizes for MoonLightIPR's realtime (moonlightipr_textures), where any are set.
    # Normal and bump maps have a default of their own (On demand unless set: moonlightipr_textures.RELIEF_DEFAULT).
    from .moonlightipr_textures import RELIEF_DEFAULT
    if own.get('texture_sizes') or own.get('texture_default', 1024) != 1024 or own.get('texture_default_relief', RELIEF_DEFAULT) != RELIEF_DEFAULT:
        scene['_moonlightipr_textures'] = {'texture_sizes': dict(own.get('texture_sizes') or {}),
                                           'texture_default': own.get('texture_default', 1024),
                                           'texture_default_relief': own.get('texture_default_relief', RELIEF_DEFAULT)}
    for key, name in (('sample_clamp', 'sample_clamping_value'), ('roughness_clamp', 'roughness_clamping_factor')):
        scene['_moonlightipr_' + key] = float(own.get(key, values['render'].get(name, 0.0)))
    if 'sample_clamp' not in own:
        # MoonRay's clamp followed: as MoonRay applies it, to each of a path's split samples (moonlightipr_scene.path_clamp).
        from .moonlightipr_scene import path_clamp
        scene['_moonlightipr_sample_clamp'] = path_clamp(values['render'])
    scene['execution_mode'] = values['execution_mode']
    # XPU2's sampling generations, written into a preview's scene for XPU2 (rdla.py).
    scene['xpu2_generations'] = values['xpu2_generations']
    scene['denoising'] = values['denoising']
    scene['display'] = shown(values)
    if scene['display']['working_space']=='acescg':
        scene['warnings'].append('ACEScg color boundaries are enabled. Native spectral presets and volume color grids must be authored for this working space; color parity is not yet validated.')
    if values['region_enabled']:
        scene['region'] = values['region']
    if not values['modo_environment']:
        # The kit's own doing, not the artist's: the MoonRay import, lighting its scene as it was, turns the environment off for
        # the whole scene, and said so in its report alone. One added later stayed out of the picture without a word.
        from .properties import environment_left_out
        if scene.get('environments') and environment_left_out():
            scene['warnings'].append("Modo's environment is not rendered: the MoonRay import turned it off, as the scene it brought in has "
                                     'none of its own. Turn on Use Modo Environments (MoonRay > Render Settings > Lighting) to see it.')
        scene['environments']=[]
    from .properties import reset_light
    said=reset_light(values)
    if said:scene['warnings'].append(said)
    for environment in scene.get('environments',[]):
        environment['intensity'] *= values['environment_multiplier']
    from .background import apply as apply_background
    apply_background(scene,values['background'])
    for light in scene['lights']:
        light['intensity'] *= values['light_multiplier']
    for mesh in scene['meshes']:
        if mesh.get('object_override'):
            continue
        # Dormant UI settings must not change the rendered-scene digest. The object's rounded edges need no object
        # overrides (round_edges.py reads them after this): kept where its Rounded Edge Width is set.
        if 'geometry_settings' in mesh:mesh['geometry_settings']=without_override(mesh['geometry_settings'])
        if values['surface'] == 1:
            mesh['subdivision'] = True
        mesh['subdivision_level'] = values['subdivision_level']
    if values['surface'] == 1:
        scene['warnings'].append('Smooth subdivision rounds all exported meshes, including sharp edges.')
    # A limit of 1 leaves a subdivision surface uncut, whatever its level says: MoonRay sets its cage's corners on the
    # surface and joins them by flat sides. A scene brought in from MoonRay may bring such a limit with it.
    if values['render'].get('enable_max_geometry_resolution') and int(values['render'].get('max_geometry_resolution') or 0) == 1:
        flat = list(dict.fromkeys(str(mesh.get('name') or 'a mesh') for mesh in scene['meshes'] if mesh.get('subdivision')))
        if flat:
            scene['warnings'].append('Subdivision surfaces keep the flat sides of their cage (%s): Limit Geometry Resolution is on, at 1. '
                                     'Raise the Geometry Resolution Limit, or turn it off (MoonRay > Render Settings).'
                                     % (', '.join(flat[:3]) + (' and %d more' % (len(flat) - 3) if len(flat) > 3 else '')))
    # No bounce left for see-through surfaces: MoonRay takes each as wholly there, whatever cuts it out. A tester's planets
    # (2026-12-28) had their clouds and air solid so, and looked for the cause among their textures.
    if int(values['render'].get('max_presence_depth', 16)) == 0:
        from .presence_shadows import cuts_out
        solid = [str(tag) for tag, material in (scene.get('materials') or {}).items() if cuts_out(material)]
        if solid:
            scene['warnings'].append('See-through surfaces are solid (%s): Presence is at 0 in Render Settings > Bounces, which lets no ray '
                                     'pass one. Raise it to see through them (16 unless changed).'
                                     % (', '.join(solid[:3]) + (' and %d more' % (len(solid) - 3) if len(solid) > 3 else '')))
    # A mesh light with no mesh, or a name several meshes share, lights nothing in either engine: say so.
    from . import entities
    entities.mesh_lights(scene,scene['warnings'])
    return scene
