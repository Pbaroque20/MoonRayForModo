# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Render the same snapshots in MoonRay and MoonLightIPR and report how far apart they are.

Usage: compare_moonlightipr.py <moonray-runtime> [scene ...]
Run outside Modo after tools/build_moonlightipr.py. Each scene isolates one kind of light over
plain materials, so a brightness difference points at that light's translation. Images and
report.json go to build/moonlightipr/compare.
"""
import json
import math
import os
import pathlib
import struct
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'kit/MoonRayForModo/python')]
from moonray_modo import moonlightipr_scene, native, rdla
import check_moonlightipr_session as fixture

WIDTH, HEIGHT = fixture.WIDTH, fixture.HEIGHT
# Quicker, rougher comparisons (a draft, as Smart Render's Draft level stops at) with MOONLIGHTIPR_COMPARE_SAMPLES and
# MOONRAY_COMPARE_GRID (the side of MoonRay's grid of samples a pixel).
MOONLIGHTIPR_SAMPLES = int(os.environ.get('MOONLIGHTIPR_COMPARE_SAMPLES', 2048))
MOONRAY_GRID = int(os.environ.get('MOONRAY_COMPARE_GRID', 6))
BLOCK = 20


def aimed(position, target):
    """A light at position whose local -Z axis, the emitting one, points at target."""
    return fixture.look_at(position, target)


def write_ppm_file(path, width, height, pixel):
    path.write_bytes(('P6\n%d %d\n255\n' % (width, height)).encode()
                     + bytes(round(255 * min(1.0, max(0.0, v))) for y in range(height) for x in range(width) for v in pixel(x / width, 1 - (y + .5) / height)))


def test_images(folder):
    """Small images with an obvious orientation: where u and v grow must show in the render."""
    images = {name: folder / (name + '.ppm') for name in ('colour', 'roughness', 'normal', 'stripes')}
    checker = lambda u, v: (int(u * 8) + int(v * 8)) % 2
    write_ppm_file(images['colour'], 256, 256, lambda u, v: [.9 * u + .05, .15 + .7 * checker(u, v), .9 * v + .05])
    write_ppm_file(images['roughness'], 256, 256, lambda u, v: [.08 + .8 * (int(u * 6) % 2)] * 3)
    def bumps(u, v):
        x, y = math.sin(u * 16 * math.pi) * .45, math.sin(v * 16 * math.pi) * .45
        z = math.sqrt(max(0.0, 1 - x * x - y * y))
        return [x * .5 + .5, y * .5 + .5, z * .5 + .5]
    write_ppm_file(images['normal'], 256, 256, bumps)
    write_ppm_file(images['stripes'], 256, 256, lambda u, v: [.2 + .8 * (int(v * 10) % 2), .5, .3])
    return {name: str(path) for name, path in images.items()}


def textured(folder):
    """The fixture scene with texture coordinates, and the layers each material path understands."""
    images = test_images(folder)
    scene = fixture.snapshot()
    scene.update(environments=[], render_settings={'sampling_mode': 0, 'max_depth': 4})
    ground, ball, cube = (dict(mesh) for mesh in scene['meshes'])
    segments, rings = 96, 48
    ground['uvs'] = [[0, 0], [0, 8], [8, 8], [8, 0]]
    ball['uvs'] = [uv for r in range(rings) for s in range(segments)
                   for uv in ([s / segments, 1 - r / rings], [(s + 1) / segments, 1 - r / rings],
                              [(s + 1) / segments, 1 - (r + 1) / rings], [s / segments, 1 - (r + 1) / rings])]
    cube['uvs'] = [uv for _ in cube['faces'] for uv in ([0, 0], [1, 0], [1, 1], [0, 1])]
    ball['material'] = 'ball'
    cube['face_materials'] = ['cube'] * 6
    scene['meshes'] = [ground, ball, cube]
    image = lambda name, srgb: {'path': images[name], 'srgb': srgb}
    # Plain dictionaries render through UsdPreviewSurface.
    simple = dict(scene, materials={
        '': {'color': [.5, .5, .5], 'roughness': .6, 'textures': {'diffCol': image('colour', True)}},
        'ball': {'color': [.8, .8, .8], 'roughness': .5, 'textures': {'rough': image('roughness', False)}},
        'cube': {'color': [.6, .6, .65], 'roughness': .35, 'textures': {'normal': image('normal', False)}}})

    # Material stacks, which is how the Shader Tree arrives, render through DwaBaseMaterial.
    def row(identity, color, roughness, layers=(), metallic=0.0, opacity=1.0, **extra):
        return {**extra, 'name': identity, 'base_layer_id': identity, 'shader': 'DwaBaseMaterial', 'standard_material': True,
                'color': color, 'raw_color': color, 'diffuse_amount': 1.0, 'roughness': roughness, 'metallic': metallic,
                'specular': [.04] * 3, 'raw_specular': [1, 1, 1], 'specular_amount': .04, 'emission': [0, 0, 0],
                'raw_emission': [1, 1, 1], 'emission_amount': 0.0, 'ior': 1.5, 'layer_opacity': opacity, 'layer_blend': 'normal',
                'material_groups': [], 'layers': list(layers)}
    def layer(identity, effect, name, srgb, **extra):
        return dict({'identity': identity, 'kind': 'imageMap', 'effect': effect, 'path': images[name], 'srgb': srgb,
                     'color_space': 'sRGB' if srgb else 'raw', 'opacity': 1.0, 'blend': 'normal', 'invert': False, 'groups': [],
                     'absolute_groups': [], 'coordinate_key': 'modo_uv_test', 'image_channel': 'ignore', 'tile_u': 'repeat',
                     'tile_v': 'repeat', 'corrections': {'gamma': 1.0, 'brightness': 1.0, 'contrast': 1.0}}, **extra)
    stacked = dict(scene, meshes=[dict(mesh, uv_sets={'modo_uv_test': mesh['uvs']}) for mesh in scene['meshes']])
    plain = {'': {'material_stack': [row('ground', [.5, .5, .5], .6)]},
             'ball': {'material_stack': [row('ball', [.8, .25, .1], .3)]},
             'cube': {'material_stack': [row('cube', [.1, .3, .7], .35, metallic=1.0)]},
             'gold': {'material_stack': [row('gold', [1, .77, .34], .2, metallic=1.0)]}}
    layered = {'': {'material_stack': [row('ground', [.5, .5, .5], .6, [layer('g1', 'diffCol', 'colour', True)])]},
               # Two rows: a tinted multiply over a colour image, and a roughness image.
               'ball': {'material_stack': [row('ball', [.8, .8, .8], .5, [
                   layer('b1', 'diffCol', 'colour', True),
                   layer('b2', 'diffCol', 'stripes', True, blend='multiply', opacity=.7),
                   layer('b3', 'rough', 'roughness', False)])]},
               # A half-transparent material row over another one.
               'cube': {'material_stack': [row('under', [.8, .1, .1], .6), row('cube', [.1, .3, .8], .2, opacity=.5)]},
               'gold': {'material_stack': [row('gold', [1, .77, .34], .2, metallic=1.0)]}}
    # Lobes beyond diffuse and specular, under a sky so there is something to see through the glass.
    def lobes(ball, cube):
        return dict(stacked, _environment=0.6, materials={
            '': {'material_stack': [row('ground', [.5, .5, .5], .6, [layer('g1', 'diffCol', 'colour', True)])]},
            'ball': {'material_stack': [ball]}, 'cube': {'material_stack': [cube]},
            'gold': {'material_stack': [row('gold', [1, .77, .34], .2, metallic=1.0)]}})
    glass = lobes(row('ball', [.8, .8, .8], .05, transmission=1.0, transmission_color=[.75, .95, .85], refraction_roughness=0.0),
                  row('cube', [.7, .08, .06], .6, clearcoat=1.0, clearcoat_roughness=.05))
    sheer = lobes(row('ball', [.8, .8, .8], .1, transmission=.8, transmission_color=[.9, .8, .6], thin_geometry=True),
                  row('cube', [.2, .5, .8], .5, presence=.5))
    # Masks, a group and a bump map: a striped mask decides where the ball's upper material row
    # shows, the cube's image sits in a half-opaque group, and the ground is embossed.
    group = [{'id': 'group1', 'opacity': .5, 'blend': 'normal', 'invert': False}]
    masks = dict(stacked, materials={
        '': {'material_stack': [row('ground', [.5, .5, .5], .6, [layer('g1', 'diffCol', 'colour', True),
                                                               layer('g2', 'bump', 'roughness', False)], bump_strength=.03)]},
        'ball': {'material_stack': [row('under', [.85, .15, .1], .6),
                                    row('over', [.1, .3, .85], .25, [layer('m1', 'layerMask', 'roughness', False, mask_target='over')])]},
        'cube': {'material_stack': [row('cube', [.8, .8, .8], .5, [layer('c1', 'diffCol', 'colour', True, groups=group, absolute_groups=group)])]},
        'gold': {'material_stack': [row('gold', [1, .77, .34], .2, metallic=1.0)]}})
    # Light that scatters beneath the surface, fully on the ball and half on the cube.
    skin = lobes(row('ball', [.85, .6, .5], .45, subsurface_amount=1.0, subsurface_distance=.35, subsurface_color=[1, .45, .3]),
                 row('cube', [.5, .8, .6], .5, subsurface_amount=.5, subsurface_distance=.2, subsurface_color=[.6, 1, .7]))
    # Harder cases of the same: light that travels further beneath the surface than the things are wide, as in a
    # berry or a candle; the same lit from behind, where what shows is what came through; and MoonRay's other two
    # ways of working the scattering out.
    far = lobes(row('ball', [.8, .25, .2], .3, subsurface_amount=1.0, subsurface_distance=2.5, subsurface_color=[1, .3, .25]),
                row('cube', [.9, .85, .7], .4, subsurface_amount=1.0, subsurface_distance=1.5, subsurface_color=[1, .8, .5]))
    behind = dict(far, _environment=0.05, lights=[dict(identity='back', name='Back', kind='SphereLight', color=[1, .95, .9], intensity=400.0,
                                                         radius=.4, matrix=aimed([0.5, 2.5, -5.0], [0, .8, 0]))])
    dipole = lobes(row('ball', [.85, .6, .5], .45, subsurface_amount=1.0, subsurface_distance=.35, subsurface_color=[1, .45, .3], subsurface_model=1),
                   row('cube', [.5, .8, .6], .5, subsurface_amount=1.0, subsurface_distance=.2, subsurface_color=[.6, 1, .7], subsurface_model=1))
    walk = lobes(row('ball', [.85, .6, .5], .45, subsurface_amount=1.0, subsurface_distance=.35, subsurface_color=[1, .45, .3], subsurface_model=2),
                 row('cube', [.5, .8, .6], .5, subsurface_amount=1.0, subsurface_distance=.2, subsurface_color=[.6, 1, .7], subsurface_model=2))
    # A specular lobe stretched along texture u on the ball and across it on the cube.
    brushed = lobes(row('ball', [.9, .9, .9], .4, metallic=1.0, anisotropy=.8), row('cube', [.9, .6, .3], .4, metallic=1.0, anisotropy=-.8))
    # Glass that takes its colour from the depth crossed, and glass that splits colours.
    deep = lobes(row('ball', [.8, .8, .8], .02, transmission=1.0, transmission_color=[.25, .7, .45], absorption_distance=.6),
                 row('cube', [.8, .8, .8], .02, transmission=1.0, transmission_color=[.8, .3, .2], absorption_distance=1.5))
    prism = lobes(row('ball', [.8, .8, .8], .02, transmission=1.0, dispersion_abbe=4.0),
                  row('cube', [.8, .8, .8], .02, transmission=1.0, dispersion_abbe=4.0))
    # Patterns the plugin computes rather than reads: a checker, noise, a gradient looked up by
    # a driver image, and the curves a layer can put on its value.
    def made(identity, effect, kind, **extra):
        return dict(layer(identity, effect, 'colour', False), kind=kind, **extra)
    ramp = {'input': 'driverA', 'positions': [i / 256 for i in range(257)],
            'colors': [[i / 256, .2 + .6 * abs(math.sin(i / 256 * 9)), 1 - i / 256] for i in range(257)]}
    patterns = dict(stacked, meshes=[dict(mesh, uv_sets={'modo_uv_test': [[u * 6, v * 6] for u, v in mesh['uvs']]}) if mesh['name'] == 'Ball' else mesh
                                     for mesh in stacked['meshes']], materials={
        '': {'material_stack': [row('ground', [.5, .5, .5], .6, [made('g1', 'diffCol', 'checker', color1=[.1, .1, .1], color2=[.9, .8, .6])])]},
        'ball': {'material_stack': [row('ball', [.8, .8, .8], .4, [
            made('b1', 'diffCol', 'noise', color1=[.9, .2, .1], color2=[.1, .3, .9], octaves=4, lacunarity=2.0, persistence=.5, bias=.35, gain=.7)])]},
        'cube': {'material_stack': [row('cube', [.8, .8, .8], .5, [
            layer('c1', 'driverA', 'roughness', False), made('c2', 'diffCol', 'gradient', gradient=ramp),
            layer('c3', 'rough', 'roughness', False, bias=.3, gain=.65, corrections={'gamma': 1.8, 'brightness': .9, 'contrast': 1.2})])]},
        'gold': {'material_stack': [row('gold', [1, .77, .34], .2, metallic=1.0)]}})
    # One image per unit square of the ground's coordinates.
    for number, tint in ((1001, (.9, .2, .2)), (1002, (.2, .9, .2)), (1011, (.2, .3, .9)), (1012, (.9, .8, .2))):
        write_ppm_file(folder / ('tile.%d.ppm' % number), 64, 64, lambda u, v, tint=tint: [c * (.35 + .65 * ((int(u * 4) + int(v * 4)) % 2)) for c in tint])
    tiled = dict(simple, meshes=[dict(mesh, uvs=[[0, 0], [0, 2], [2, 2], [2, 0]]) if mesh['name'] == 'Ground' else mesh for mesh in simple['meshes']],
                 materials=dict(simple['materials'], **{'': {'color': [.5, .5, .5], 'roughness': .6, 'textures': {
                     'diffCol': {'path': str(folder / 'tile.<UDIM>.ppm'), 'srgb': True}}}}))
    # Native MoonRay materials, as Assign MoonShine Material makes them: their own attributes
    # decide the look, not the Modo material they sit on.
    def native(identity, shader, **parameters):
        return dict(row(identity, [.5, .5, .5], .4), native_shader=shader, native_parameters=parameters)
    natives = lobes(native('ball', 'DwaBaseMaterial', albedo=[.1, .7, .2], roughness=.2),
                    native('cube', 'DwaMetalMaterial', metallic_color=[.95, .6, .4], roughness=.3))
    natives['materials']['gold'] = {'material_stack': [native('gold', 'DwaBaseMaterial', albedo=[.8, .8, .8], roughness=.6,
                                                              show_clearcoat=True, clearcoat_roughness=.05, show_emission=True, emission=[.2, .05, 0.0])]}
    # MoonRay's skin material: light scattering beneath it on the ball, and the same under a film of moisture on the cube.
    skins = lobes(native('ball', 'DwaSkinMaterial', albedo=[.85, .6, .5], roughness=.45, scattering_radius=.35, scattering_color=[1, .45, .3]),
                  native('cube', 'DwaSkinMaterial', albedo=[.8, .55, .45], roughness=.5, scattering_radius=.15, scattering_color=[1, .5, .35],
                         show_moisture=True, moisture_roughness=.1))
    # MoonRay's fuzz: velvet (fuzz over diffuse) on the ball, and DwaBaseMaterial with its fuzz switched on on the cube.
    velvet = lobes(native('ball', 'DwaVelvetMaterial_v2', albedo=[.35, .03, .06], fuzz_albedo=[1.0, .55, .6]),
                   native('cube', 'DwaBaseMaterial', albedo=[.1, .2, .5], roughness=.5, show_fuzz=True, fuzz_roughness=.4,
                          fuzz_albedo=[.9, .9, .9]))
    # MoonRay's toon material: its diffuse light banded by its ramp alone, and with its toon highlight as well.
    toon_flat = lobes(native('ball', 'DwaToonMaterial', albedo=[.9, .5, .3], diffuse_model=1, show_specular=False),
                      native('cube', 'DwaToonMaterial', albedo=[.3, .6, .9], diffuse_model=1, show_specular=False))
    toon = lobes(native('ball', 'DwaToonMaterial', albedo=[.9, .5, .3], diffuse_model=1, specular_model=2),
                 native('cube', 'DwaToonMaterial', albedo=[.3, .6, .9], diffuse_model=1, specular_model=2))
    # A broad toon highlight: a ramp that ends lit, read at half its scale (HairToonMaterial's second highlight by default).
    toon_broad = lobes(native('ball', 'DwaToonMaterial', albedo=[.9, .5, .3], diffuse_model=1, specular_model=2,
                              toon_specular_values=[1.0, .75, .25, 1.0], toon_specular_ramp_input_scale=.5),
                       native('cube', 'DwaToonMaterial', albedo=[.3, .6, .9], diffuse_model=1, specular_model=2,
                              toon_specular_values=[1.0, .75, .25, 1.0], toon_specular_ramp_input_scale=.5))
    # MoonRay's iridescence: the hue wheel between two colours over a dark metal's highlight on the ball, and the default
    # rainbow ramp, blended in HSV, over the cube's clear coat; then a dielectric's highlight with the hue turned the other
    # way and weaker face on, and glass.
    iridescent = lobes(native('ball', 'DwaMetalMaterial', metallic_color=[.15, .15, .2], roughness=.25, iridescence=1.0,
                              iridescence_primary_color=[0.0, .2, 1.0], iridescence_secondary_color=[1.0, .3, 0.0],
                              iridescence_thickness=2.0, iridescence_exponent=1.5),
                       native('cube', 'DwaBaseMaterial', albedo=[.05, .05, .08], roughness=.5, show_clearcoat=True, clearcoat_roughness=.1,
                              iridescence=.8, iridescence_apply_to=1, iridescence_color_control=1, iridescence_ramp_interpolation_mode=1))
    iridescent_dielectric = lobes(native('ball', 'DwaBaseMaterial', albedo=[.05, .05, .05], roughness=.15, iridescence=1.0,
                                         iridescence_flip_hue_direction=True, iridescence_primary_color=[1.0, 0.0, .5],
                                         iridescence_secondary_color=[0.0, 1.0, .5], iridescence_at_0_incidence=.2),
                                  native('cube', 'DwaRefractiveMaterial', roughness=.05, iridescence=1.0, iridescence_thickness=3.0))
    # MoonRay's glitter: a blue car paint (DwaBaseMaterial, clear coat, two flake colours) on the ball, a gold metal with
    # white flakes on the cube; sparse flakes a few pixels wide, then dense ones under a pixel (the stochastic flakes
    # lobe); then the paint with hue, saturation and value variation in reference space. Rendered by MoonRay in scalar
    # mode, as its vector mode overflowed its stack on dense flakes.
    def paint(**extra):
        return native('ball', 'DwaBaseMaterial', **dict(dict(albedo=[.02, .05, .25], roughness=.4, show_clearcoat=True, clearcoat=1.0,
                                                             show_glitter=True, glitter=1.0, glitter_space=4, glitter_size_A=.02, glitter_size_B=.02,
                                                             glitter_roughness_A=.06, glitter_roughness_B=.06, glitter_density=20.0,
                                                             glitter_style_B_frequency=1.0, glitter_color_A=[.8, .85, 1.0],
                                                             glitter_color_B=[.6, .7, 1.0]), **extra))
    def gold(**extra):
        return native('cube', 'DwaMetalMaterial', **dict(dict(metallic_color=[.604, .357, .071], metallic_edge_color=[1.0, .698, .396],
                                                              roughness=.3, show_clearcoat=True, show_glitter=True, glitter_space=4,
                                                              glitter_size_A=.02, glitter_size_B=.02, glitter_density=20.0), **extra))
    glitter_sparse = dict(lobes(paint(), gold()), _exec_mode='scalar')
    glitter_dense = dict(lobes(paint(glitter_size_A=.006, glitter_size_B=.006, glitter_density=60.0),
                               gold(glitter_size_A=.006, glitter_size_B=.006, glitter_density=60.0)), _exec_mode='scalar')
    glitter_varied = dict(lobes(paint(glitter_space=5, glitter_color_hue_variation=.3, glitter_color_saturation_variation=.4,
                                      glitter_color_value_variation=.3, glitter_seed=7),
                                gold(glitter_space=5, glitter_randomness=.9, glitter_layering_mode=1)), _exec_mode='scalar')
    # The paint in reference space on a ball bent out of shape, its rest positions the round ball's (MoonRay's ref_P, as
    # the kit sends a deformed mesh's base points): its flakes stay on the same spots of the surface as it bends.
    def bent(scene):
        meshes = []
        for mesh in scene['meshes']:
            if mesh.get('identity') == 'ball':
                rest = mesh['vertices']
                mesh = {key: value for key, value in mesh.items() if key != 'normals'}
                mesh.update(vertices=[[x + .35 * y * y, y * 1.15, z] for x, y, z in rest],
                            point_attributes=dict(mesh.get('point_attributes') or {}, ref_P={'kind': 'vec3', 'values': rest}))
            meshes.append(mesh)
        return dict(scene, meshes=meshes)
    glitter_deformed = bent(dict(lobes(paint(glitter_space=5), gold(glitter_space=5)), _exec_mode='scalar'))
    # Skin thin enough for light to come through: the ball lit mostly from behind lets it pass, with and without scattering.
    thin = lobes(native('ball', 'DwaSkinMaterial', albedo=[.8, .55, .45], roughness=.5, diffuse_transmission_color=[.9, .35, .25]),
                 native('cube', 'DwaSkinMaterial', albedo=[.8, .55, .45], roughness=.5, diffuse_transmission_color=[.6, .6, .6],
                        diffuse_transmission_blending_behavior=0, scattering_radius=.1, scattering_color=[1, .5, .35]))
    thin['lights'] = [{'kind': 'SphereLight', 'identity': 'behind', 'name': 'Behind', 'color': [1, 1, 1], 'intensity': 150.0, 'radius': .4,
                       'matrix': fixture.placed(0, 3.0, -5.0)}]
    # Modo's Blinn and Ashikhmin shading models, as the plugin hands them on: a Beckmann highlight at part strength.
    def strong(identity, color, roughness, strength):
        made = row(identity, color, roughness, _beckmann=True, _specular_strength=strength)
        return dict(made, specular=[.5] * 3, specular_amount=.5, specular_fresnel=0.0)
    models = lobes(strong('ball', [.6, .3, .15], .36, .59), strong('cube', [.2, .4, .6], .44, .81))
    # A native material whose inputs read images wired in its graph, as the graph editor and the
    # material's form make them: no Shader Tree image layer is involved.
    from moonray_modo import nodes as graph_nodes
    def wired(identity, **images_by_input):
        graph = graph_nodes.new('DwaBaseMaterial', {'roughness': .5})
        for index, (key, (name, srgb)) in enumerate(images_by_input.items()):
            graph['nodes']['image%d' % index] = {'type': 'image', 'parameters': {'file': images[name], 'srgb': srgb}, 'inputs': {}}
            graph['nodes']['surface']['inputs'][key] = 'image%d' % index
        return dict(native(identity, 'DwaBaseMaterial', roughness=.5), node_graph=graph, node_override=True)
    mapped = lobes(wired('ball', albedo=('colour', True)), wired('cube', albedo=('colour', True), roughness=('roughness', False)))
    mapped['meshes'] = [dict(mesh) for mesh in mapped['meshes']]
    for mesh in mapped['meshes']:
        # The image nodes read the primary UVs, baked under the name each node asks for.
        keys = {graph_nodes.image_descriptor(node)['coordinate_key'] for material in mapped['materials'].values()
                for row_ in material.get('material_stack', [material]) if row_.get('node_graph')
                for node in row_['node_graph']['nodes'].values() if node['type'] == 'image'}
        if mesh.get('uvs'):
            # Over the sets the mesh has: the ground's own layer reads one of those, and without it each engine
            # draws the ground its own way.
            mesh['uv_sets'] = dict(mesh.get('uv_sets') or {}, **{key: list(mesh['uvs']) for key in keys})
    # A node graph's displacement: the ball raised by a NormalDisplacement node whose height is the striped image, by 0.1
    # of it above 0.2.
    lifted = wired('ball', albedo=('colour', True))
    lifted['node_graph']['nodes'].update(
        heights={'type': 'image', 'parameters': {'file': images['stripes'], 'srgb': False}, 'inputs': {}},
        lift={'type': 'NormalDisplacement', 'inputs': {'height': 'heights'}, 'parameters': {'height_multiplier': .1, 'zero_value': .2}})
    lifted['node_graph']['displacement'] = 'lift'
    def with_uvs(made):
        # The image nodes read the primary UVs, baked under the name each node asks for.
        made['meshes'] = [dict(mesh) for mesh in made['meshes']]
        keys = {graph_nodes.image_descriptor(node)['coordinate_key'] for material in made['materials'].values()
                for row_ in material.get('material_stack', [material]) if row_.get('node_graph')
                for node in row_['node_graph']['nodes'].values() if node['type'] == 'image'}
        for mesh in made['meshes']:
            if mesh.get('uvs'):
                mesh['uv_sets'] = dict(mesh.get('uv_sets') or {}, **{key: list(mesh['uvs']) for key in keys})
        return made
    graph_displaced = with_uvs(lobes(lifted, wired('cube', albedo=('colour', True))))
    # The other displacement nodes. The ball: the stripes along the normal combined with the bumpy normal map's colours
    # taken as vectors in tangent space. The cube: a switch choosing the second of two heights.
    def displaced_by(identity, extra, output):
        made = wired(identity, albedo=('colour', True))
        made['node_graph']['nodes'].update(extra)
        made['node_graph']['displacement'] = output
        return made
    picture = lambda name: {'type': 'image', 'parameters': {'file': images[name], 'srgb': False}, 'inputs': {}}
    combined = displaced_by('ball', {
        'stripes_h': picture('stripes'), 'bumps_v': picture('normal'),
        'up': {'type': 'NormalDisplacement', 'inputs': {'height': 'stripes_h'}, 'parameters': {'height_multiplier': .1, 'zero_value': .2}},
        'push': {'type': 'VectorDisplacement', 'inputs': {'vector': 'bumps_v'}, 'parameters': {'factor': .05}},
        'both': {'type': 'CombineDisplacement', 'inputs': {'input_1': 'up', 'input_2': 'push'}, 'parameters': {'operation': 0}}}, 'both')
    switched = displaced_by('cube', {
        'rough_h': picture('roughness'), 'stripes_h': picture('stripes'),
        'first': {'type': 'NormalDisplacement', 'inputs': {'height': 'stripes_h'}, 'parameters': {'height_multiplier': .1}},
        'second': {'type': 'NormalDisplacement', 'inputs': {'height': 'rough_h'}, 'parameters': {'height_multiplier': .08}},
        'pick': {'type': 'SwitchDisplacement', 'inputs': {'displacement0': 'first', 'displacement1': 'second'}, 'parameters': {'choice': 1}}}, 'pick')
    displacement_nodes = with_uvs(lobes(combined, switched))
    # A vector in object space: the ball pushed by the bumpy map's colours as they are, less a half.
    pushed = displaced_by('ball', {
        'bumps_v': picture('normal'),
        'push': {'type': 'VectorDisplacement', 'inputs': {'vector': 'bumps_v'}, 'parameters': {'factor': .08, 'source_space': 1}}}, 'push')
    displacement_object = with_uvs(lobes(pushed, wired('cube', albedo=('colour', True))))
    # Nodes that are not images, which MoonLightIPR has MoonRay bake: a ramp over the ball, and on
    # the cube a checker put through a colour correction.
    def node_graph(identity, extra, wires):
        graph = graph_nodes.new('DwaBaseMaterial', {'roughness': .5})
        graph['nodes'].update(extra)
        graph['nodes']['surface']['inputs'].update(wires)
        return dict(native(identity, 'DwaBaseMaterial', roughness=.5), node_graph=graph, node_override=True)
    ramp = {'ramp': {'type': 'RampMap', 'inputs': {}, 'parameters': {
        'space': 2, 'ramp_type': 0, 'positions': [0.0, .5, 1.0], 'colors': [[.9, .1, .1], [.1, .8, .2], [.1, .2, .9]], 'interpolations': [1, 1, 1]}}}
    tinted = {'check': {'type': 'checker', 'inputs': {}, 'parameters': {'color1': [.1, .1, .1], 'color2': [.9, .9, .9], 'scale': [4, 4]}},
              'tint': {'type': 'multiply', 'inputs': {'in1': 'check'}, 'parameters': {'in2': [1.0, .6, .2]}}}
    fade = {'fade': {'type': 'GradientMap', 'inputs': {}, 'parameters': {
        'space': 4, 'start': [0.0, -1.0, 0.0], 'end': [0.0, 1.0, 0.0], 'color_A': [.9, .5, .1], 'color_B': [.1, .3, .9], 'falloff_type': 2}}}

    def projected(scene):
        """Give the meshes the coordinates of nodes laid out in space, as the plugin does when it
        reads a scene from Modo: one set per mesh, and a mesh placed several times once per place."""
        from moonray_modo import coordinates
        found = coordinates.descriptors(scene['materials'])
        spatial = {key: layer for key, layer in found.items() if layer.get('projection', 'uv') != 'uv'}
        meshes = []
        for mesh in scene['meshes']:
            places = mesh.get('instances') or [mesh.get('matrix', fixture.placed(0, 0, 0))]
            for index, place in enumerate(places):
                copy_ = {k: v for k, v in mesh.items() if k not in ('instances', 'instance_ids')}
                copy_.update(matrix=place, identity='%s|%d' % (mesh['identity'], index), uv_sets=dict(mesh.get('uv_sets') or {}))
                for key, layer in spatial.items():
                    copy_['uv_sets'][key] = [uv for face in mesh['faces'] for uv in coordinates.face(layer, [mesh['vertices'][v] for v in face], [], place)]
                meshes.append(copy_)
        return dict(scene, meshes=meshes)
    # A ramp laid out in the world on the ball and a gradient in its own space on the cube;
    # then a checker put through a multiply, which reads the UVs.
    baked = projected(lobes(node_graph('ball', ramp, {'albedo': 'ramp'}), node_graph('cube', fade, {'albedo': 'fade'})))
    baked_uv = lobes(node_graph('ball', dict(ramp, ramp=dict(ramp['ramp'], parameters=dict(ramp['ramp']['parameters'], space=6))), {'albedo': 'ramp'}),
                     node_graph('cube', tinted, {'albedo': 'tint'}))
    # The same images as Shader Tree layers, to set the wired ones against.
    layered_maps = lobes(row('ball', [1, 1, 1], .5, [layer('lb', 'diffCol', 'colour', True)]),
                         row('cube', [1, 1, 1], .5, [layer('lc', 'diffCol', 'colour', True), layer('lr', 'rough', 'roughness', False)]))
    # And as Shader Tree layers over the same native material, which leaves only the route the image takes.
    native_layer_maps = lobes(dict(native('ball', 'DwaBaseMaterial', roughness=.5), layers=[layer('nb', 'diffCol', 'colour', True)]),
                              dict(native('cube', 'DwaBaseMaterial', roughness=.5), layers=[layer('nc', 'diffCol', 'colour', True), layer('nr', 'rough', 'roughness', False)]))
    # A Blinn material whose roughness an image drives: the image goes through the curve measured for Blinn.
    blinn = dict(stacked, materials=dict(layered, ball={'material_stack': [row('ball', [.8, .8, .8], .36, [layer('b3', 'rough', 'roughness', False)],
                                                                              shading_model='blinn', raw_roughness=.35, _beckmann=True, _specular_strength=.52)]}))
    # Shader Tree displacement: the ball raised by a striped image and the cube by another, by 0.1 at most, as Modo's
    # Displacement Distance; MoonRay tessellates them to its own measure, MoonLightIPR splits them evenly.
    displaced = lobes(row('ball', [.8, .8, .8], .4, [layer('d1', 'displace', 'stripes', False)], displacement_distance=.1),
                      row('cube', [.6, .6, .65], .4, [layer('d2', 'displace', 'roughness', False)], displacement_distance=.1))
    # The same, the displaced ball sliding sideways while the shutter is open: its shape is blurred, displaced at both ends.
    moving = dict(displaced, motion_steps=[-.25, .25], meshes=[
        dict(mesh, vertices_close=[[x + .4, y, z] for x, y, z in mesh['vertices']]) if mesh.get('identity') == 'ball' else mesh
        for mesh in displaced['meshes']])
    # Shader Tree stencils: the surface taken away where the image is white, the ball by sharp stripes, the cube by soft ones.
    stenciled = lobes(row('ball', [.8, .25, .1], .4, [layer('s1', 'stencil', 'roughness', False)]),
                      row('cube', [.1, .3, .7], .4, [layer('s2', 'stencil', 'stripes', False)]))
    # A map on a metal's colour (metallic_color), which MoonLightIPR left out (a tester's red metal stayed red under its
    # texture): on the ball a red DwaBaseMaterial wholly metal, on the cube the same half metal; then the same over an
    # albedo map, and a DwaMetalMaterial; then a metallic that is a map of its own.
    def metal(identity, shader, params, **images_by_input):
        graph = graph_nodes.new(shader, dict(params))
        for index, (key, (name, srgb)) in enumerate(images_by_input.items()):
            graph['nodes']['image%d' % index] = {'type': 'image', 'parameters': {'file': images[name], 'srgb': srgb}, 'inputs': {}}
            graph['nodes']['surface']['inputs'][key] = 'image%d' % index
        return dict(native(identity, shader, **params), node_graph=graph, node_override=True)
    red = dict(albedo=[.8, .1, .1], metallic_color=[.8, .1, .1], roughness=.3)
    metal_maps = with_uvs(lobes(metal('ball', 'DwaBaseMaterial', dict(red, metallic=1.0), metallic_color=('colour', True)),
                                metal('cube', 'DwaBaseMaterial', dict(red, metallic=.5), metallic_color=('colour', True))))
    metal_albedo_maps = with_uvs(lobes(metal('ball', 'DwaBaseMaterial', dict(red, metallic=.5), albedo=('stripes', True), metallic_color=('colour', True)),
                                       metal('cube', 'DwaMetalMaterial', dict(metallic_color=[.8, .1, .1], roughness=.3), metallic_color=('colour', True))))
    metal_metallic_maps = with_uvs(lobes(metal('ball', 'DwaBaseMaterial', dict(red), metallic=('roughness', False), metallic_color=('colour', True)),
                                         metal('cube', 'DwaBaseMaterial', dict(red), albedo=('stripes', True), metallic=('roughness', False),
                                               metallic_color=('colour', True))))
    return {'metal_color_maps': metal_maps, 'metal_color_albedo_maps': metal_albedo_maps, 'metal_color_metallic_maps': metal_metallic_maps,
            'stenciled': stenciled, 'displaced': displaced, 'displaced_moving': moving, 'graph_displaced': graph_displaced,
            'displacement_nodes': displacement_nodes, 'displacement_object': displacement_object, 'rough_image_blinn': blinn, 'graph_baked': baked, 'graph_baked_uv': baked_uv, 'graph_maps': mapped, 'layer_maps': layered_maps, 'native_layer_maps': native_layer_maps, 'native_materials': natives, 'dwa_skin': skins, 'modo_models': models, 'dwa_skin_thin': thin, 'textures_simple': simple, 'dwa_plain': dict(stacked, materials=plain), 'dwa_layers': dict(stacked, materials=layered),
            'dwa_glass_coat': glass, 'dwa_thin_presence': sheer, 'dwa_masks': masks, 'dwa_subsurface': skin, 'velvet': velvet, 'iridescence': iridescent, 'iridescence_dielectric': iridescent_dielectric, 'glitter': glitter_sparse, 'glitter_dense': glitter_dense, 'glitter_varied': glitter_varied, 'glitter_deformed': glitter_deformed, 'toon_diffuse': toon_flat, 'toon': toon, 'toon_broad': toon_broad, 'sss_far': far, 'sss_backlit': behind, 'sss_dipole': dipole, 'sss_random_walk': walk,
            'dwa_anisotropy': brushed, 'dwa_absorption': deep, 'dwa_dispersion': prism, 'dwa_patterns': patterns, 'udim': tiled}


def quarters_image(folder):
    """A picture whose four quarters are told apart by colour, and its top from its bottom by a white bar near the top:
    for telling which way round and which way up a projector throws it."""
    width, height = 256, 256
    def pixel(u, v):     # v runs upwards
        if .8 < v < .9 and .2 < u < .8:
            return [1.0, 1.0, 1.0]
        return [(.1, .1, .9), (.9, .8, .1)][u > .5] if v < .5 else [(.9, .15, .1), (.1, .8, .2)][u > .5]
    path = folder / 'quarters.pfm'
    rows = [struct.pack('<%df' % (width * 3), *[c for x in range(width) for c in pixel((x + .5) / width, (y + .5) / height)]) for y in range(height)]
    path.write_bytes(('PF\n%d %d\n-1.0\n' % (width, height)).encode() + b''.join(rows))
    return str(path)


def sky_image(folder):
    """A latitude-longitude sky whose sides are told apart by colour, with one bright patch."""
    width, height = 512, 256
    def pixel(u, v):     # v runs upwards, as MoonRay reads the file
        up = v * 2 - 1
        tint = [(.9, .25, .2), (.2, .8, .3), (.2, .35, .95), (.9, .8, .2)][int(u * 4) % 4]
        base = [.25 + .5 * max(0.0, up)] * 3 if up > 0 else [.12, .1, .08]
        color = [b * (.5 + .5 * t) for b, t in zip(base, tint)]
        if (u - .62) ** 2 + ((v - .78) * .5) ** 2 < .0006:
            color = [60.0, 55.0, 45.0]
        return color
    path = folder / 'sky.pfm'
    rows = [struct.pack('<%df' % (width * 3), *[c for x in range(width) for c in pixel((x + .5) / width, (y + .5) / height)]) for y in range(height)]
    path.write_bytes(('PF\n%d %d\n-1.0\n' % (width, height)).encode() + b''.join(rows))
    return str(path)


def tuft():
    """A head of hair: strands that leave a ball and fall, each a line through nine points."""
    import random
    chance = random.Random(7)
    vertices, counts = [], []
    for _ in range(2500):
        # Where on the upper part of the ball the strand grows from, and the way it leaves.
        z, turn = chance.uniform(-.1, 1.0), chance.uniform(0, 2 * math.pi)
        ring = math.sqrt(1 - z * z)
        out = [ring * math.cos(turn), z, ring * math.sin(turn)]
        point, way = [.9 * out[0], 1.6 + .9 * out[1], .9 * out[2]], [v + chance.uniform(-.15, .15) for v in out]
        for step in range(9):
            vertices.append(list(point))
            way = [way[0] * .8, way[1] * .8 - .35, way[2] * .8]
            length = math.sqrt(sum(v * v for v in way)) or 1.0
            point = [p + .16 * v / length for p, v in zip(point, way)]
        counts.append(9)
    return {'kind': 'curves', 'identity': 'head|curves|hair', 'source_item': 'head', 'name': 'Head', 'material': 'hair', 'curve_type': 0,
            'matrix': fixture.placed(0, 0, 0), 'vertices': vertices, 'counts': counts, 'radius': .012}


def vdb_ball(folder):
    """A small VDB file made by the runtime's own grid tool: a ball of fog with a hole off to one side."""
    path = folder / 'ball.vdb'
    if not path.is_file():
        runtime = native.find_runtime(os.environ['MOONRAY_MODO_RUNTIME'])
        subprocess.run([str(runtime / 'modo_vdb_grid.exe'), '--ball', str(path)], env=native.environment(runtime), check=True)
    return str(path)


def stacked(base, path, tag):
    """The fixture with its ball wearing a captured stack, images left out and the top row red, under a sky."""
    material = json.loads(pathlib.Path(path).read_text(encoding='utf-8'))['materials'][tag]
    rows = [dict(row, layers=[], textures={}) for row in material['material_stack']]
    rows[-1] = dict(rows[-1], raw_color=[.8, .1, .1], color=[.8 * rows[-1].get('diffuse_amount', 1), .1, .1])
    # MOONLIGHTIPR_TEST_STACK_ROWS changes rows for an experiment: a JSON list, one object of values for each row.
    for row, values in enumerate(json.loads(os.environ.get('MOONLIGHTIPR_TEST_STACK_ROWS', '[]'))):
        rows[row] = dict(rows[row], **values)
    worn = dict(material, layers=[], textures={}, material_stack=rows)
    return dict(base, _environment=.6, lights=fixture.snapshot()['lights'],
                materials=dict(base['materials'], stacked=worn),
                meshes=[dict(mesh, material='stacked') if mesh.get('identity') == 'ball' else mesh for mesh in base['meshes']])


def scenes(folder):
    base = fixture.snapshot()
    base.update(lights=[], environments=[], render_settings={'sampling_mode': 0, 'max_depth': 4})
    turn = math.radians(40)
    sky = {'kind': 'image', 'name': 'Sky image', 'intensity': 1.2, 'path': sky_image(folder), 'srgb': False, 'color_space': 'raw',
           'camera': True, 'indirect': True, 'reflection': True, 'refraction': True,
           'matrix': [math.cos(turn), 0, -math.sin(turn), 0, 0, 1, 0, 0, math.sin(turn), 0, math.cos(turn), 0, 0, 0, 0, 1]}
    lamp = dict(identity='lamp', name='Lamp', color=[1, .95, .85])
    # Enough lights that MoonLightIPR samples one per bounce instead of all of them.
    many = [dict(lamp, identity='lamp%d' % i, kind='SphereLight' if i % 2 else 'RectLight', color=[1, .5 + .1 * (i % 4), .3 + .1 * (i % 5)],
                 intensity=6.0 + 9.0 * (i % 3), radius=.25, width=.8, height=.5,
                 matrix=aimed([-4.5 + 1.2 * i, 4.0 + .4 * (i % 3), 2.0 + (i % 2)], [-3 + .8 * i, .5, 0])) for i in range(9)]
    # A layered environment: a gradient with a colour multiplied over it; and a physical sky.
    seen = {'camera': True, 'indirect': True, 'reflection': True, 'refraction': True}
    row = {'effect': 'envColor', 'groups': [], 'opacity': 1.0, 'blend': 'normal', 'invert': False}
    gradient = dict(row, kind='grad4', zenith=[.2, .4, .9], sky=[.6, .75, 1], ground=[.3, .25, .2], nadir=[.1, .1, .1],
                    sky_exponent=4, ground_exponent=4, layer_identity='e1')
    layered = dict(seen, kind='stack', name='Layered', intensity=1.0, identity='env', layers=[
        gradient, dict(row, kind='color', color=[1, .7, .5], blend='multiply', opacity=.6, layer_identity='e2')])
    daylight = dict(seen, kind='stack', name='Daylight', intensity=1.0, identity='env', layers=[
        dict(gradient, kind='physical', sun_direction=[.4, .6, .5], normalize=False, sky_gamma=1.0, haze=1.0, ground_albedo=[.2, .2, .2])])
    # A lit panel, which is an object in the scene.
    panel = {'name': 'Panel', 'identity': 'panel', 'vertices': [[-.8, 0, -.5], [.8, 0, -.5], [.8, 0, .5], [-.8, 0, .5]],
             'faces': [[0, 1, 2, 3]], 'material': '', 'smooth': False, 'matrix': aimed([-1, 4, 2.5], [0, .5, 0])}
    emitting = dict(base, meshes=base['meshes'] + [panel],
                    production={'objects': {'panel': {'mesh_light': True, 'light_intensity': 60.0, 'light_color': [1, .85, .7]}}})
    return {'image_environment': dict(base, environments=[sky]), 'many_lights': dict(base, lights=many), **textured(folder),
        # MoonRay light items with what MoonLightIPR applies to them: a decay and a tint on one
        # light and a colour ramp on another; a picture on a rect light; a box that is a mesh light.
        'entity_filters': dict(base, entities=[
            {'identity': 'f_decay', 'name': 'Decay', 'class': 'DecayLightFilter', 'parameters': {'falloff_far': True, 'far_start': 4.5, 'far_end': 7.5}},
            {'identity': 'f_tint', 'name': 'Tint', 'class': 'IntensityLightFilter', 'parameters': {'color': [1.0, .6, .3], 'intensity': 1.5}},
            {'identity': 'f_ramp', 'name': 'Ramp', 'class': 'ColorRampLightFilter', 'matrix': fixture.placed(0, 0, 0), 'parameters': {
                'begin_distance': 4.0, 'end_distance': 9.0, 'distances': [0.0, .5, 1.0], 'colors': [[1, .1, .1], [.1, 1, .1], [.1, .1, 1]],
                'interpolation_types': [1, 4, 1]}},
            {'identity': 'l_key', 'name': 'Key', 'class': 'SphereLight', 'matrix': fixture.placed(-3, 4, 2),
             'parameters': {'intensity': 60.0, 'radius': .3, 'light_filters': ['Decay', 'Tint']}},
            {'identity': 'l_fill', 'name': 'Fill', 'class': 'RectLight', 'matrix': aimed([3, 5, 3], [1, .5, 0]),
             'parameters': {'intensity': 60.0, 'width': 1.5, 'height': 1.0, 'light_filters': ['Ramp']}}]),
        # The filters that shape a light: a rod that reddens what stands in it, barn doors that cut the light to an opening,
        # and a picture thrown from where the light is.
        'filter_rod': dict(base, _environment=.15, entities=[
            {'identity': 'f_rod', 'name': 'Rod', 'class': 'RodLightFilter', 'matrix': fixture.placed(.9, .6, .4),
             'parameters': {'width': 1.6, 'height': 2.2, 'depth': 1.8, 'radius': .2, 'edge': .6, 'color': [1.0, .15, .1]}},
            {'identity': 'l_key', 'name': 'Key', 'class': 'RectLight', 'matrix': aimed([-2, 5, 4], [0, .5, 0]),
             'parameters': {'intensity': 90.0, 'width': 1.5, 'height': 1.0, 'light_filters': ['Rod']}}]),
        'filter_barn': dict(base, _environment=.15, entities=[
            {'identity': 'f_barn', 'name': 'Doors', 'class': 'BarnDoorLightFilter', 'matrix': fixture.placed(0, 0, 0),
             'parameters': {'projector_width': .5, 'projector_height': .3, 'edge': .25, 'radius': .3, 'size_left': .1, 'rotation': 20.0}},
            {'identity': 'l_key', 'name': 'Key', 'class': 'RectLight', 'matrix': aimed([-2, 5, 4], [0, .5, 0]),
             'parameters': {'intensity': 120.0, 'width': .4, 'height': .4, 'light_filters': ['Doors']}}]),
        # MoonRay draws a cookie rightly in its scalar mode only, in this build.
        'filter_cookie': dict(base, _environment=.15, _exec_mode='scalar', entities=[
            {'identity': 'f_cookie', 'name': 'Slide', 'class': 'CookieLightFilter_v2', 'matrix': aimed([-2, 5, 4], [0, .5, 0]),
             'parameters': {'texture': quarters_image(folder), 'projector_focal': 40.0, 'projector_film_width_aperture': 24.0}},
            {'identity': 'l_key', 'name': 'Key', 'class': 'RectLight', 'matrix': aimed([-2, 5, 4], [0, .5, 0]),
             'parameters': {'intensity': 160.0, 'width': .4, 'height': .4, 'light_filters': ['Slide']}}]),
        # The same filters with what each can be told besides: a rod that fades over its edge by a ramp of its own, a
        # cookie thrown from a camera item and blurred with distance, and a VDB filter blurred and its densities remapped.
        'filter_rod_ramp': dict(base, _environment=.15, entities=[
            {'identity': 'f_rod', 'name': 'Rod', 'class': 'RodLightFilter', 'matrix': fixture.placed(.9, .6, .4),
             'parameters': {'width': 1.2, 'height': 1.6, 'depth': 1.2, 'radius': .1, 'edge': 1.4, 'color': [1.0, .15, .1],
                            'ramp_in_distances': [0.0, .3, .6, 1.0], 'ramp_out_distances': [0.0, .9, .2, 1.0], 'ramp_interpolation_types': [1, 1, 1, 1]}},
            {'identity': 'l_key', 'name': 'Key', 'class': 'RectLight', 'matrix': aimed([-2, 5, 4], [0, .5, 0]),
             'parameters': {'intensity': 90.0, 'width': 1.5, 'height': 1.0, 'light_filters': ['Rod']}}]),
        'filter_cookie_blur': dict(base, _environment=.15, _exec_mode='scalar', entities=[
            {'identity': 'c_slide', 'name': 'Lantern', 'class': 'PerspectiveCamera', 'matrix': aimed([-2, 5, 4], [0, .5, 0]),
             'parameters': {'focal': 45.0, 'film_width_aperture': 24.0}},
            {'identity': 'f_cookie', 'name': 'Slide', 'class': 'CookieLightFilter_v2', 'matrix': fixture.placed(0, 0, 0),
             'parameters': {'texture': quarters_image(folder), 'projector': 'Lantern', 'blur_near_distance': 4.0, 'blur_midpoint': 6.0, 'blur_far_distance': 8.0,
                            'blur_near_value': 0.0, 'blur_mid_value': .04, 'blur_far_value': .15}},
            {'identity': 'l_key', 'name': 'Key', 'class': 'RectLight', 'matrix': aimed([-2, 5, 4], [0, .5, 0]),
             'parameters': {'intensity': 160.0, 'width': .4, 'height': .4, 'light_filters': ['Slide']}}]),
        'filter_vdb_remap': dict(base, _environment=.15, entities=[
            {'identity': 'f_vdb', 'name': 'Gobo', 'class': 'VdbLightFilter', 'matrix': fixture.placed(.4, .6, .3, 1.6),
             'parameters': {'vdb_map': vdb_ball(folder), 'density_grid_name': 'density', 'vdb_interpolation_type': 1, 'color_tint': [.1, .3, .9], 'blur_value': .25,
                            'density_remap_inputs': [0.0, .3, 1.0], 'density_remap_outputs': [1.0, 0.0, .8], 'density_remap_interpolation_types': [1, 1, 1]}},
            {'identity': 'l_key', 'name': 'Key', 'class': 'RectLight', 'matrix': aimed([-2, 5, 4], [0, .5, 0]),
             'parameters': {'intensity': 90.0, 'width': 1.5, 'height': 1.0, 'light_filters': ['Gobo']}}]),
        # A VDB light filter: the ball of fog as a grid that lets light through where it is full and none where it is empty.
        'filter_vdb': dict(base, _environment=.15, entities=[
            {'identity': 'f_vdb', 'name': 'Gobo', 'class': 'VdbLightFilter', 'matrix': fixture.placed(.4, .6, .3, 1.6),
             'parameters': {'vdb_map': vdb_ball(folder), 'density_grid_name': 'density', 'vdb_interpolation_type': 1, 'color_tint': [.9, .2, .1]}},
            {'identity': 'l_key', 'name': 'Key', 'class': 'RectLight', 'matrix': aimed([-2, 5, 4], [0, .5, 0]),
             'parameters': {'intensity': 90.0, 'width': 1.5, 'height': 1.0, 'light_filters': ['Gobo']}}]),
        # MoonRay's own cameras, standing where the scene's camera is, with a light and a sky to see by.
        **{name: dict(base, _environment=0.5, entities=[
            {'identity': 'l_key', 'name': 'Key', 'class': 'SphereLight', 'matrix': fixture.placed(-3, 4, 2), 'parameters': {'intensity': 60.0, 'radius': .3}},
            {'identity': 'c_lens', 'name': 'Lens', 'class': kind, 'matrix': base['camera']['matrix'],
             'parameters': dict(lens, modo_render_camera=True)}])
           for name, kind, lens in (('fisheye_camera', 'FisheyeCamera', {}),
                                    ('fisheye_equidistant', 'FisheyeCamera', {'mapping': 1, 'format': 1, 'fov': 140.0}),
                                    ('spherical_camera', 'SphericalCamera', {}))},
        'entity_textured_light': dict(base, entities=[
            {'identity': 'l_panel', 'name': 'Panel', 'class': 'RectLight', 'matrix': aimed([0, 2.2, 3.5], [0, .8, 0]),
             'parameters': {'intensity': 40.0, 'width': 3.0, 'height': 1.5, 'texture': test_images(folder)['colour']}}]),
        # A picture on each other kind of light, which MoonRay lays out differently for each.
        **{'textured_' + kind.lower(): dict(base, entities=[
            {'identity': 'l_pictured', 'name': 'Pictured', 'class': kind, 'matrix': matrix,
             'parameters': dict(values, texture=test_images(folder)['colour'])}])
           for kind, matrix, values in (
               ('SphereLight', fixture.placed(0, 2.2, 3.0), {'intensity': 40.0, 'radius': .8}),
               ('DiskLight', aimed([0, 2.2, 3.5], [0, .8, 0]), {'intensity': 40.0, 'radius': 1.2}),
               ('SpotLight', aimed([0, 6, 4], [0, .5, 0]), {'intensity': 80.0, 'lens_radius': .05, 'outer_cone_angle': 50.0, 'inner_cone_angle': 40.0}),
               ('CylinderLight', aimed([0, 2.4, 3.2], [0, .8, 0]), {'intensity': 40.0, 'radius': .4, 'height': 3.0}),
               ('DistantLight', fixture.look_at([0, 0, 0], [-.3, -.6, -.5]), {'intensity': 3.0, 'angular_extent': 40.0}))},
        # A distant light whose brightness is not divided by the size of its disc.
        'distant_unnormalized': dict(base, entities=[
            {'identity': 'u_sun', 'name': 'Sun', 'class': 'DistantLight', 'matrix': fixture.look_at([0, 0, 0], [-.3, -.6, -.5]),
             'parameters': {'color': [900.0, 850.0, 800.0], 'angular_extent': 6.0, 'normalized': False}}]),
        'entity_mesh_light': dict(base, meshes=base['meshes'] + [panel], entities=[
            {'identity': 'l_lamp', 'name': 'Glow', 'class': 'MeshLight', 'parameters': {'intensity': 60.0, 'color': [1.0, .85, .7], 'geometry': 'Panel'}}]),
        # Subdivision surfaces: the cube rounded off, and a second one with two creased edges and an open top.
        'subdivision': dict(base, lights=fixture.snapshot()['lights'], _environment=.3, meshes=[
            base['meshes'][0], base['meshes'][1],
            dict(base['meshes'][2], subdivision=True, subdivision_level=3, smooth=True),
            dict(base['meshes'][2], identity='cube2', name='Cube2', subdivision=True, subdivision_level=3, smooth=True,
                 faces=base['meshes'][2]['faces'][:3] + base['meshes'][2]['faces'][4:], face_materials=['red'] * 5,
                 creases=[[0, 1, 10.0], [1, 3, 2.0]], matrix=fixture.placed(-4.6, .8, 1.5, .8))]),
        'layered_environment': dict(base, environments=[layered]),
        'physical_sky': dict(base, environments=[daylight]),
        'cylinder_light': dict(base, lights=[dict(lamp, kind='CylinderLight', intensity=60.0, radius=.15, height=2.5, matrix=aimed([-1, 4, 2], [0, .5, 0]))]),
        'portal_light': dict(base, _environment=1.0, lights=[dict(lamp, kind='PortalLight', intensity=12.0, width=3.0, height=2.0, matrix=aimed([1, 5, 3], [0, .5, 0]))]),
        'mesh_light': emitting,
        # MoonRay's own items: a tinted environment, a sphere light, and a box and a ball as shapes.
        'entities': dict(base, entities=[
            {'identity': 'e_env', 'name': 'Sky', 'class': 'EnvLight', 'matrix': fixture.placed(0, 0, 0), 'parameters': {'color': [.4, .5, .7], 'intensity': .6}},
            {'identity': 'e_key', 'name': 'Key', 'class': 'SphereLight', 'matrix': fixture.placed(-1, 5, 3), 'parameters': {'intensity': 50.0, 'radius': .4, 'color': [1.0, .9, .8]}},
            {'identity': 'e_box', 'name': 'Block', 'class': 'BoxGeometry', 'matrix': fixture.placed(-4.2, .6, 1.5), 'parameters': {'size': [1.2, 1.2, 1.2], 'modo_material': 'red'}},
            {'identity': 'e_ball', 'name': 'Globe', 'class': 'SphereGeometry', 'matrix': fixture.placed(4.3, .7, 1.8), 'parameters': {'radius': .7, 'modo_material': 'blue'}}]),
        # MoonRay's own cameras set to render, each from a place of its own: a perspective one lower and to the side with
        # a longer lens, an orthographic one from above and in front, and a dome.
        'camera_item': dict(base, lights=fixture.snapshot()['lights'], entities=[
            {'identity': 'c_persp', 'name': 'Side', 'class': 'PerspectiveCamera', 'matrix': aimed([5, 1.5, 7], [0, .5, 0]),
             'parameters': {'focal': 40.0, 'film_width_aperture': 24.0, 'modo_render_camera': True}}]),
        'camera_ortho': dict(base, lights=fixture.snapshot()['lights'], entities=[
            {'identity': 'c_ortho', 'name': 'Plan', 'class': 'OrthographicCamera', 'matrix': aimed([0, 6, 8], [0, .5, 0]),
             'parameters': {'film_width_aperture': 9.0, 'modo_render_camera': True}}]),
        'camera_dome': dict(base, lights=fixture.snapshot()['lights'], entities=[
            {'identity': 'c_dome', 'name': 'Dome', 'class': 'DomeMaster3DCamera', 'matrix': aimed([0, 1.5, 6], [0, .5, 0]),
             'parameters': {'FOV_horizontal_angle': 160.0, 'FOV_vertical_angle': 90.0, 'modo_render_camera': True}}]),
        # Lights whose brightness is not spread over their size, as scenes made elsewhere for MoonRay often have them.
        'entity_unnormalized': dict(base, entities=[
            {'identity': 'u_rect', 'name': 'Window', 'class': 'RectLight', 'matrix': aimed([-2, 4, 3], [0, .5, 0]), 'parameters': {'color': [3.0, 3.0, 3.0], 'width': 2.0, 'height': 1.2, 'normalized': False}},
            {'identity': 'u_disk', 'name': 'Lamp', 'class': 'DiskLight', 'matrix': aimed([3, 3, 2], [0, .5, 0]), 'parameters': {'color': [6.0, 5.0, 4.0], 'radius': .5, 'normalized': False}},
            {'identity': 'u_ball', 'name': 'Bulb', 'class': 'SphereLight', 'matrix': fixture.placed(0, 4, -1), 'parameters': {'color': [8.0, 8.0, 8.0], 'radius': .3, 'normalized': False}}]),
        'depth_of_field': dict(base, lights=fixture.snapshot()['lights'], _environment=.3,
                               camera=dict(base['camera'], dof=True, f_stop=.3, focus_distance=6.5)),
        'bokeh_blades': dict(base, lights=fixture.snapshot()['lights'], _environment=.3,
                             camera=dict(base['camera'], dof=True, f_stop=.3, focus_distance=11.0, iris_blades=5, iris_rotation=.3)),
        'sun': dict(base, lights=fixture.snapshot()['lights']),
        # A sun the camera sees as a disc in the sky, low ahead and three degrees wide.
        'sun_disc': dict(base, _environment=.2, lights=[dict(fixture.snapshot()['lights'][0], angle=3.0, camera_visible=True, intensity=1.0,
                                                           matrix=fixture.look_at([0, 0, 0], [-.15, -.02, 1.0]))]),
        # The same sun, whose disc the camera sees in a colour and a width of its own, as the disc of a physical sky is.
        'sun_disc_seen': dict(base, _environment=.2, lights=[dict(fixture.snapshot()['lights'][0], angle=1.0, intensity=1.0,
                                                                matrix=fixture.look_at([0, 0, 0], [-.15, -.02, 1.0]),
                                                                disc={'radiance': [12.0, 6.0, 2.0], 'angle': 4.0})]),
        # Curves: MoonRay's own curve geometry against MoonLightIPR's tubes. Thick tapered strands on the ground and a few leaning ones.
        'curves': dict(base, lights=fixture.snapshot()['lights'], _environment=.3, meshes=[base['meshes'][0]], extra_geometry=[
            {'kind': 'curves', 'identity': 'strands|curves|gold', 'source_item': 'strands', 'name': 'Strands', 'material': 'gold', 'curve_type': 0,
             'matrix': fixture.placed(0, 0, 0),
             'vertices': [[-3 + .5 * i + .05 * j * j * math.sin(i), .25 * j, .3 * math.cos(i * 1.7) + .04 * j * j * math.cos(i)]
                          for i in range(13) for j in range(9)],
             'counts': [9] * 13, 'radii': [.12 * (1 - j / 8.0) ** .7 for i in range(13) for j in range(9)]},
            {'kind': 'curves', 'identity': 'rods|curves|red', 'source_item': 'rods', 'name': 'Rods', 'material': 'red', 'curve_type': 0,
             'matrix': fixture.placed(0, 0, 1.6), 'radius': .08,
             'vertices': [[-2.5 + i, .08 + .6 * j, .3 * j] for i in range(6) for j in range(3)], 'counts': [3] * 6}]),
        # Hair: a head of strands in MoonRay's hair material, dark and fair, lit from in front and from behind.
        **{'hair_' + name: dict(base, lights=fixture.snapshot()['lights'] + [
               dict(lamp, identity='rim', kind='SphereLight', intensity=120.0, radius=.3, matrix=fixture.placed(1.5, 3.0, -4.0))], _environment=.3,
               meshes=[base['meshes'][0]], materials=dict(base['materials'], hair={
                   'color': [.5, .5, .5], 'roughness': .4, 'native_shader': 'HairMaterial_v3', 'native_parameters': dict(values, hair_color=colour)}),
               extra_geometry=[tuft()])
           for name, colour, values in (('dark', [.25, .12, .05], {}), ('fair', [.85, .7, .45], {'primary_specular_roughness': .3}),
                                        # Glints of an elliptical fibre, a layered cuticle, and washed-out light passing straight through.
                                        ('glint', [.45, .25, .1], {'show_hair_glint': True, 'glint_roughness': .5}),
                                        ('glint_even', [.45, .25, .1], {'show_hair_glint': True, 'glint_min_twists': 0.0, 'glint_max_twists': 0.0}),
                                        ('cuticle', [.45, .25, .1], {'fresnel_type': 2, 'cuticle_layer_thickness': .8}),
                                        ('pale_through', [.6, .3, .1], {'direct_transmission_saturation': .2}))},
        # MoonRay's hair toon: the hair colour under one toon highlight (its default), under three of different tints,
        # and under a highlight read off the fibre's own reflection (Toon_Hair).
        **{'hair_toon' + name: dict(base, lights=fixture.snapshot()['lights'] + [
               dict(lamp, identity='rim', kind='SphereLight', intensity=120.0, radius=.3, matrix=fixture.placed(1.5, 3.0, -4.0))], _environment=.3,
               meshes=[base['meshes'][0]], materials=dict(base['materials'], hair={
                   'color': [.5, .5, .5], 'roughness': .4, 'native_shader': 'HairToonMaterial', 'native_parameters': dict(values, hair_color=[.45, .25, .1])}),
               extra_geometry=[tuft()])
           for name, values in (('', {}), ('_none', {'specular_1_show': False}),
                                ('_second', {'specular_1_show': False, 'specular_2_show': True, 'specular_2_tint': [.3, 1, .3], 'specular_2_ramp_input_scale': .5}),
                                ('_two', {'specular_2_show': True, 'specular_2_tint': [.3, 1, .3], 'specular_2_ramp_input_scale': .5}),
                                ('_three', {'specular_1_tint': [1, .3, .3], 'specular_2_show': True, 'specular_2_tint': [.3, 1, .3],
                                            'specular_2_ramp_input_scale': .5, 'specular_3_show': True, 'specular_3_tint': [.3, .3, 1],
                                            'specular_3_ramp_input_scale': 2.0, 'specular_3_intensity': .5}),
                                ('_fibre', {'specular_1_model': 3, 'specular_1_roughness': .3, 'specular_1_positions': [0.0, .05, .3, 1.0],
                                            'specular_1_values': [0.0, 0.0, 1.0, 1.0]}))},
        # Strands that are half there, and a strand that moves while the shutter is open.
        'curves_presence': dict(base, lights=fixture.snapshot()['lights'], _environment=.3, meshes=[base['meshes'][0]],
                                materials=dict(base['materials'], sheer={'color': [.8, .2, .1], 'roughness': .5, 'metallic': 0, 'presence': .5}),
                                extra_geometry=[{'kind': 'curves', 'identity': 'rods|curves|sheer', 'source_item': 'rods', 'name': 'Rods', 'material': 'sheer',
                                                 'curve_type': 0, 'matrix': fixture.placed(0, 0, 1.6), 'radius': .2, 'round': True,
                                                 'vertices': [[-2.5 + i, .2 + .9 * j, .3 * j] for i in range(6) for j in range(3)], 'counts': [3] * 6}]),
        # Fog: a block of it between the camera and the scene, lit by the sun and a lamp, thin and thick and coloured.
        **{'fog_' + name: dict(base, lights=fixture.snapshot()['lights'] + [
               dict(lamp, identity='side', kind='SphereLight', intensity=80.0, radius=.3, matrix=fixture.placed(-3.0, 2.5, 2.5))], _environment=.3,
               entities=[{'identity': 'v_fog', 'name': 'Mist', 'class': 'BaseVolume', 'parameters': values},
                         {'identity': 'g_block', 'name': 'Cloud', 'class': 'BoxGeometry', 'matrix': fixture.placed(0, 1.6, 2.5),
                          'parameters': {'size': [2.6, 2.6, 2.6], 'modo_volume': 'Mist'}}])
           for name, values in (('thin', {'attenuation_intensity': .4}), ('thick', {'attenuation_intensity': 2.5}),
                                ('coloured', {'attenuation_intensity': 1.2, 'attenuation_color': [1.0, .6, .3], 'diffuse_color': [.5, .7, 1.0], 'anisotropy': .4}))},
        # The thick block again with light let scatter in it three times.
        'fog_bounces': dict(base, lights=fixture.snapshot()['lights'] + [
               dict(lamp, identity='side', kind='SphereLight', intensity=80.0, radius=.3, matrix=fixture.placed(-3.0, 2.5, 2.5))], _environment=.3,
               render_settings=dict(base['render_settings'], max_volume_depth=3),
               entities=[{'identity': 'v_fog', 'name': 'Mist', 'class': 'BaseVolume', 'parameters': {'attenuation_intensity': 2.5}},
                         {'identity': 'g_block', 'name': 'Cloud', 'class': 'BoxGeometry', 'matrix': fixture.placed(0, 1.6, 2.5),
                          'parameters': {'size': [2.6, 2.6, 2.6], 'modo_volume': 'Mist'}}]),
        # A VDB volume: a ball of fog with a hole in it, thicker toward its middle, from a file MoonRay reads itself.
        **{'vdb_' + name: dict(base, lights=fixture.snapshot()['lights'] + [
               dict(lamp, identity='side', kind='SphereLight', intensity=80.0, radius=.3, matrix=fixture.placed(-3.0, 2.5, 2.5))], _environment=.3, _exec_mode='scalar' if values.get('_scalar') else 'auto',
               extra_geometry=[dict(values, kind='vdb', identity='smoke|vdb', source_item='smoke', name='Smoke', file=vdb_ball(folder),
                                    matrix=fixture.placed(0, 1.5, 2.5))])
           for name, values in (('thin', {'density': 1.0}), ('thick', {'density': 6.0, 'volume_color': [.6, .75, 1.0], 'anisotropy': .5}),
                                # The same ball with the light its emission grid gives off: a glowing core off to one side.
                                # MoonRay draws a volume that gives off light in its scalar mode only, in this build.
                                ('glow', {'density': 2.0, 'emission_grid': 'emission', 'emission': 3.0, '_scalar': True}))},
        # The thick ball again with light let scatter in it four times, which is what brightens a cloud from inside.
        'vdb_bounces': dict(base, lights=fixture.snapshot()['lights'] + [
               dict(lamp, identity='side', kind='SphereLight', intensity=80.0, radius=.3, matrix=fixture.placed(-3.0, 2.5, 2.5))], _environment=.3,
               render_settings=dict(base['render_settings'], max_volume_depth=4),
               extra_geometry=[dict(kind='vdb', identity='smoke|vdb', source_item='smoke', name='Smoke', file=vdb_ball(folder), density=6.0,
                                    matrix=fixture.placed(0, 1.5, 2.5))]),
        # Two balls of fog that overlap, one behind the other from the lamp: each shadows the other and the ground.
        'vdb_two': dict(base, lights=fixture.snapshot()['lights'] + [
               dict(lamp, identity='side', kind='SphereLight', intensity=80.0, radius=.3, matrix=fixture.placed(-3.0, 2.5, 2.5))], _environment=.3,
               extra_geometry=[dict(kind='vdb', identity=name + '|vdb', source_item=name, name=name, file=vdb_ball(folder), density=4.0,
                                    matrix=fixture.placed(x, 1.5, 2.5)) for name, x in (('near', -.7), ('far', .5))]),
        # A cloud from a VDB file of one's own, named in MOONLIGHTIPR_TEST_VDB, standing over the scene.
        **({'vdb_cloud': dict(base, lights=fixture.snapshot()['lights'], _environment=.6, extra_geometry=[
               {'kind': 'vdb', 'identity': 'cloud|vdb', 'source_item': 'cloud', 'name': 'Cloud', 'file': os.environ['MOONLIGHTIPR_TEST_VDB'],
                'density': 4.0, 'matrix': fixture.placed(0, 2.2, 1.5, .8)}])} if os.environ.get('MOONLIGHTIPR_TEST_VDB') else {}),
        # Light links: the ball lit by the warm sphere light alone, the cube by the cool rect light and the environment,
        # the ground by everything; then Modo's own group links, the sphere light kept off the ball.
        **{'light_links' + suffix: dict(base, _environment=.25, lights=[
               dict(lamp, identity='warm', kind='SphereLight', intensity=60.0, radius=.4, color=[1, .7, .4], matrix=fixture.placed(-2, 4, 3)),
               dict(lamp, identity='cool', kind='RectLight', intensity=60.0, width=2.0, height=1.0, color=[.4, .6, 1], matrix=aimed([2.5, 4, 2], [0, .5, 0]))],
               **links) for suffix, links in (
               ('', {'production': {'objects': {'ball': {'link_enabled': True, 'lights': ['warm']},
                                                'cube': {'link_enabled': True, 'lights': ['cool', '__environment__']}}}}),
               ('_modo_groups', {'native_light_links': {'lights': {'warm': {'mode': 'exclude', 'members': ['ball']}}, 'materials': {}}}))},
        # A stack of material rows of different specular amounts, as Modo makes one (a can's label, a shiny metal under
        # a dull print): the ball wears it, taken from a captured scene (MOONLIGHTIPR_TEST_STACK, a snapshot's file and
        # material) with its images left out and its top row red.
        **({'specular_stack': stacked(base, *os.environ['MOONLIGHTIPR_TEST_STACK'].rsplit('|', 1))}
           if os.environ.get('MOONLIGHTIPR_TEST_STACK') else {}),
        # A scene captured in Modo (tools/probe_cl_scene_materials.py writes one), named in MOONLIGHTIPR_TEST_SNAPSHOT.
        **({'snapshot': json.loads(pathlib.Path(os.environ['MOONLIGHTIPR_TEST_SNAPSHOT']).read_text(encoding='utf-8'))}
           if os.environ.get('MOONLIGHTIPR_TEST_SNAPSHOT') else {}),
        'uniform_sky': dict(base, _environment=1.0),
        'gradient_sky': dict(base, environments=fixture.snapshot()['environments']),
        'sphere_light': dict(base, lights=[dict(lamp, kind='SphereLight', intensity=60.0, radius=.4, matrix=fixture.placed(-1, 5, 3))]),
        'rect_light': dict(base, lights=[dict(lamp, kind='RectLight', intensity=60.0, width=2.0, height=1.0, matrix=aimed([2, 5, 3], [0, .5, 0]))]),
        'disk_light': dict(base, lights=[dict(lamp, kind='DiskLight', intensity=60.0, radius=.7, matrix=aimed([-3, 4, 2], [0, .5, 0]))]),
        'spot_light': dict(base, lights=[dict(lamp, kind='SpotLight', intensity=80.0, radius=.05, cone=50.0, soft_edge=8.0, matrix=aimed([0, 6, 4], [0, .5, 0]))]),
        # An object hidden from one kind of ray and seen by the rest: each is in the picture only as far as it is seen.
        **{'seen_' + name: dict(base, _environment=.3, meshes=[base['meshes'][0], dict(base['meshes'][1], visibility=flags)] + base['meshes'][2:],
                                lights=[dict(lamp, kind='SpotLight', intensity=80.0, radius=.05, cone=50.0, soft_edge=8.0, matrix=aimed([0, 6, 4], [0, .5, 0]))])
           for name, flags in (('not_by_camera', [False, True, True, True, True, True]), ('no_shadow', [True, True, True, True, True, False]),
                               ('by_camera_only', [True, False, False, False, False, False]), ('shadow_only', [False, False, False, False, False, True]))},
    }


def moonray(scene, runtime, folder, name):
    output = folder / (name + '_moonray.exr')
    text = rdla.scene_text(scene, WIDTH, HEIGHT, MOONRAY_GRID, scene.get('_environment', 0.0), str(output))
    source = folder / (name + '.rdla')
    # MoonRay takes minutes per scene on the CPU; keep its image while the scene text is unchanged.
    fresh = source.is_file() and source.read_text(encoding='utf-8') == text and output.with_suffix('.pfm').is_file()
    source.write_text(text, encoding='utf-8')
    for args in () if fresh else ([str(runtime / 'moonray.exe')] + native.arguments(source, output, 0, scene.get('_exec_mode', 'auto')),
                 [str(runtime / 'oiiotool.exe'), str(output), '--ch', 'R,G,B', '-d', 'float', '-o', str(output.with_suffix('.pfm'))]):
        done = subprocess.run(args, env=native.environment(runtime), cwd=str(folder), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              creationflags=subprocess.CREATE_NO_WINDOW)
        if done.returncode:
            raise RuntimeError('%s failed for %s:\n%s' % (pathlib.Path(args[0]).name, name, done.stdout.decode(errors='replace')[-2000:]))
    data = output.with_suffix('.pfm').read_bytes()
    header = data.split(b'\n', 3)
    if header[0] != b'PF' or header[1].split() != [str(WIDTH).encode(), str(HEIGHT).encode()]:
        raise RuntimeError('Unexpected MoonRay image for ' + name)
    values = struct.unpack(('<' if float(header[2]) < 0 else '>') + '%df' % (WIDTH * HEIGHT * 3), header[3])
    return values


def moonlightipr(scene, session, name):
    payload, keys, warnings = moonlightipr_scene.pack(scene, WIDTH, HEIGHT, scene.get('_environment', 0.0), session.known,
                                                   MOONLIGHTIPR_SAMPLES, denoise=False, runtime=session.runtime)
    session.send(payload)
    result = session.wait()
    if result['event'] != 'DONE':
        raise RuntimeError('MoonLightIPR rejected the scene')
    session.known = keys
    (session.folder / (name + '_moonlightipr.pfm')).write_bytes(('PF\n%d %d\n-1.0\n' % (WIDTH, HEIGHT)).encode() + result['pixels'])
    return struct.unpack('<%df' % (WIDTH * HEIGHT * 3), result['pixels']), warnings


def blocks(values):
    """Mean luminance of BLOCK x BLOCK tiles, which averages away sampling noise."""
    columns, rows = WIDTH // BLOCK, HEIGHT // BLOCK
    sums = [0.0] * (columns * rows)
    for y in range(rows * BLOCK):
        row = values[y * WIDTH * 3:(y + 1) * WIDTH * 3]
        for x in range(columns * BLOCK):
            sums[(y // BLOCK) * columns + x // BLOCK] += .2126 * row[x * 3] + .7152 * row[x * 3 + 1] + .0722 * row[x * 3 + 2]
    return [v / (BLOCK * BLOCK) for v in sums]


def write_ppm(path, left, right):
    """MoonRay on the left, MoonLightIPR on the right, under the same exposure."""
    encode = lambda v: round(255 * (12.92 * v if v <= .0031308 else 1.055 * v ** (1 / 2.4) - .055))
    rows = []
    for y in reversed(range(HEIGHT)):
        rows.append(bytes(encode(min(1.0, max(0.0, v))) for image in (left, right) for v in image[y * WIDTH * 3:(y + 1) * WIDTH * 3]))
    path.write_bytes(('P6\n%d %d\n255\n' % (WIDTH * 2, HEIGHT)).encode() + b''.join(rows))


def main():
    runtime = native.find_runtime(sys.argv[1])
    folder = fixture.BUILD / 'compare'
    folder.mkdir(parents=True, exist_ok=True)
    os.environ['MOONRAY_MODO_RUNTIME'] = str(runtime)     # the texture converters come from this runtime
    chosen = scenes(folder)
    if len(sys.argv) > 2:
        chosen = {name: chosen[name] for name in sys.argv[2:]}
    session = fixture.Session(folder)
    session.runtime = runtime
    report = {}
    try:
        for name, scene in chosen.items():
            reference = moonray(scene, runtime, folder, name)
            preview, warnings = moonlightipr(scene, session, name)
            if not all(math.isfinite(v) for v in reference) or not all(math.isfinite(v) for v in preview):
                raise RuntimeError('Non-finite pixels in ' + name)
            a, b = blocks(reference), blocks(preview)
            lit = [(x, y) for x, y in zip(a, b) if x > 1e-3] or [(1.0, 0.0)]
            ratios = sorted(y / x for x, y in lit)
            entry = {'mean_ratio': sum(b) / max(sum(a), 1e-12), 'median_tile_ratio': ratios[len(ratios) // 2],
                     'tiles_within_10_percent': sum(1 for r in ratios if .9 <= r <= 1.1) / len(ratios),
                     'moonray_mean': sum(a) / len(a), 'moonlightipr_mean': sum(b) / len(b), 'warnings': warnings}
            report[name] = entry
            write_ppm(folder / (name + '_moonray_left_moonlightipr_right.ppm'), reference, preview)
            print('%-13s MoonLightIPR/MoonRay brightness %.3f (median tile %.3f), %3.0f%% of tiles within 10%%'
                  % (name, entry['mean_ratio'], entry['median_tile_ratio'], 100 * entry['tiles_within_10_percent']), flush=True)
        session.process.stdin.write(b'quit\n')
        session.process.stdin.flush()
        session.process.wait(timeout=10)
    finally:
        if session.process.poll() is None:
            session.process.kill()
    (folder / 'report.json').write_text(json.dumps({'runtime': str(runtime), 'scenes': report}, indent=2), encoding='utf-8')


if __name__ == '__main__':
    main()
