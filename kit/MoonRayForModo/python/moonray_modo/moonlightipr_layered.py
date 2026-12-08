# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's combining materials in MoonLightIPR: DwaLayerMaterial, DwaMixMaterial and DwaSwitchMaterial as one surface,
as MoonRay itself makes them (moonshine dwabase Blending.cc): the materials they combine are blended setting by setting
(blendParameters, a lerp by the mask or mix, colours in the Blend Color Space), then shaded as one material. A Switch is
the material it chooses. DwaTwoSidedMaterial is its front material here, its back a material of its own (two_sided) that the kernel gives the back of each face (MATERIAL_TWO_SIDED).

Only what is set on the nodes is blended: a texture wired into the mask or mix is read at the value the node holds, and
a texture wired into one of the materials shows on the material that weighs most (the graph is re-rooted there). Each is
named in MoonLightIPR's notices."""
import colorsys

COMBINING = ('DwaLayerMaterial', 'DwaMixMaterial', 'DwaSwitchMaterial', 'DwaTwoSidedMaterial', 'SwitchMaterial', 'RaySwitchMaterial',
             'DwaAdjustMaterial', 'DwaColorCorrectMaterial', 'HairColorCorrectMaterial')
# The colours MoonRay's colour corrections change in the material beneath (DWABASE_applyColorCorrectParameters): its
# settings of these names, as the material reads them.
CORRECTED = ('fuzz_albedo', 'metallic_color', 'metallic_edge_color', 'warp_color', 'weft_color', 'transmission_color', 'albedo',
             'diffuse_transmission', 'hair_color', 'hair_diffuse_front_color', 'hair_diffuse_back_color', 'toon_specular_tint',
             'scattering_color', 'scattering_radius', 'iridescence_primary_color', 'iridescence_secondary_color')
COLOURS = ('color', 'raw_color', 'emission', 'raw_emission', 'fuzz_color', 'transmission_color', 'subsurface_color')
DEPTH = 16


def _parameters(graph, identity, source):
    """A node's settings, with what the form holds for the graph's output (native_parameters) over the node's own."""
    node = graph['nodes'][identity]
    params = dict(node.get('parameters') or {})
    if identity == graph['root']:
        params.update(source.get('native_parameters') or {})
    return params


def _value(kind, params, key):
    from . import node_defaults, shader_library
    if key in params:
        return params[key]
    attribute = shader_library.catalog()[kind]['attributes'].get(key)
    try:
        return node_defaults.value(attribute) if attribute else None
    except ValueError:
        return None


def _interpolated(mix, mode, multiplier):
    """DwaMixMaterial's interpolateMix."""
    import math
    mix = mix * multiplier
    if mode == 1:
        mix = math.floor(mix)
    elif mode == 2:
        mix = math.floor(mix + 0.5)
    elif mode == 3:
        two_pi = 2.0 * math.pi
        mix = (math.sin((mix + 0.5) * two_pi) + (mix + 0.5) * two_pi) / two_pi - 0.5
    if abs(int(mix + 0.5) - mix) < 1e-4:
        mix = float(int(mix + 0.5))
    return mix


def leaves(graph, identity, source, note, weight=1.0, depth=0, space=None, changes=()):
    """The plain materials a combining one comes to, each with its weight and the changes the materials over it make to
    it (a colour correction, an adjustment), outermost first: [(identity, weight, changes)], and the colour space the
    outermost blend asks for (0 RGB, 1 HSV, 2 HSL)."""
    node = graph['nodes'].get(identity)
    if node is None or depth > DEPTH:
        return [], space
    kind = node.get('type')
    if kind not in COMBINING:
        return [(identity, weight, tuple(changes))], space
    params = _parameters(graph, identity, source)
    inputs = node.get('inputs') or {}
    if space is None and kind in ('DwaLayerMaterial', 'DwaMixMaterial'):
        space = int(_value(kind, params, 'blend_color_space') or 0)
    parts = []
    if kind in ('DwaColorCorrectMaterial', 'HairColorCorrectMaterial'):
        # Its input with its colours corrected (applyColorCorrections), as much as its mix.
        on = bool(_value(kind, params, 'on') if _value(kind, params, 'on') is not None else True)
        wired = [k for k in ('mix', 'hue_shift', 'saturation', 'gain', 'TMI') if k in inputs]
        change = ('correct', on, float(_value(kind, params, 'mix') or 0.0), float(_value(kind, params, 'hue_shift') or 0.0),
                  float(_value(kind, params, 'saturation') if _value(kind, params, 'saturation') is not None else 1.0),
                  float(_value(kind, params, 'gain') if _value(kind, params, 'gain') is not None else 1.0),
                  bool(_value(kind, params, 'TMI_enabled')), list(_value(kind, params, 'TMI') or [0.0, 0.0, 0.0]))
        _, _, mix, hue, saturation, gain, tmi_on, _ = change
        if wired == ['gain'] and on and abs(hue) < 1e-9 and abs(saturation - 1.0) < 1e-9 and not tmi_on:
            # A map on the gain alone: the colours times the gain times the map (MoonRay's evalFloat), mixed by Mix over
            # the colours as they were. A multiply layer of the map at the gain, as much as the mix, on each corrected
            # colour (gain_maps); the node's own correction then changes nothing. Shown at its value up to the wiring
            # audit, 2026-12-07.
            change = ('gain_map', identity, gain, min(1.0, max(0.0, mix)))
        elif wired:
            note('a texture wired into a Color Correct material\'s %s, shown at its value' % ', '.join(wired))
        child = inputs.get('input_material') or inputs.get('input_hair_material')
        return (leaves(graph, child, source, note, weight, depth + 1, space, tuple(changes) + (change,)) if child else ([], space))
    if kind == 'DwaAdjustMaterial':
        # Its input with its diffuse, specular or clearcoat turned off where asked.
        on = bool(_value(kind, params, 'on') if _value(kind, params, 'on') is not None else True)
        change = ('adjust', on, bool(_value(kind, params, 'disable_diffuse')), bool(_value(kind, params, 'disable_specular')),
                  bool(_value(kind, params, 'disable_clearcoat')))
        if 'emission' in inputs:
            note('an Adjust material\'s added emission')
        child = inputs.get('input_material')
        return (leaves(graph, child, source, note, weight, depth + 1, space, tuple(changes) + (change,)) if child else ([], space))
    if kind == 'RaySwitchMaterial':
        # What camera rays see: its camera material, else its default one. Bounces see the same here.
        chosen = inputs.get('camera_ray_material') or inputs.get('default_material')
        if any(inputs.get(k) for k in ('indirect_diffuse_ray_material', 'indirect_glossy_ray_material', 'indirect_mirror_ray_material')):
            note('a Ray Switch material\'s materials for bounces, shown as its camera material')
        parts = [(chosen, 1.0)] if chosen else []
    elif kind == 'SwitchMaterial':
        choice = int(_value(kind, params, 'choice') or 0)
        chosen = inputs.get('material%d' % choice)
        if not chosen:
            note('a Switch material choosing an input with nothing wired in')
            return [], space
        parts = [(chosen, 1.0)]
    elif kind == 'DwaLayerMaterial':
        mask = float(_value(kind, params, 'mask') if _value(kind, params, 'mask') is not None else 1.0)
        if 'mask' in inputs:
            # What is wired there, where it is the same everywhere (a converted Shader Tree material's subsurface split
            # in a masked group: 0 on both sides of the mask); else the node's own Mask value.
            from .moonlightipr_materials import expression_average
            constant = expression_average(graph, inputs['mask'])
            if constant is not None:
                mask = sum(constant) / 3.0
            else:
                note('a texture wired into a Layer material\'s mask, shown at its Mask value')
        mask = min(1.0, max(0.0, mask))
        # MoonRay: lerp(B, A, mask), A the foreground.
        parts = [(inputs.get('material_A'), mask), (inputs.get('material_B'), 1.0 - mask)]
    elif kind == 'DwaMixMaterial':
        if 'mix' in inputs:
            note('a texture wired into a Mix material\'s mix, shown at its Mix value')
        connected = sorted((int(k[len('material'):]), v) for k, v in inputs.items()
                           if k.startswith('material') and k[len('material'):].isdigit() and v)
        materials = [v for _, v in connected]
        if not materials:
            return [], space
        count = len(materials)
        remap = bool(_value(kind, params, 'remap_mix_to_inputs') if _value(kind, params, 'remap_mix_to_inputs') is not None else True)
        multiplier, top = (count - 1, 1.0) if remap else (1, float(count - 1))
        mix = min(top, max(0.0, float(_value(kind, params, 'mix') or 0.0)))
        mix = _interpolated(mix, int(_value(kind, params, 'mix_interpolation') or 0), multiplier)
        first = min(count - 1, max(0, int(mix)))
        share = mix - first
        parts = [(materials[first], 1.0 - share)]
        if first + 1 < count and share > 0:
            parts.append((materials[first + 1], share))
    elif kind == 'DwaSwitchMaterial':
        choice = int(_value(kind, params, 'choice') or 0)
        chosen = inputs.get('material%d' % choice)
        if not chosen:
            note('a Switch material choosing an input with nothing wired in')
            return [], space
        parts = [(chosen, 1.0)]
    else:  # DwaTwoSidedMaterial: its front here; its back a material of its own (two_sided), read by the kernel.
        if not inputs.get('front_material') or not inputs.get('back_material'):
            note('a Two-Sided material with one side wired, shown with it on both sides')
        parts = [(inputs.get('front_material') or inputs.get('back_material'), 1.0)]
    found = []
    for child, share in parts:
        if child and share > 0:
            more, space = leaves(graph, child, source, note, weight * share, depth + 1, space, changes)
            found += more
    return found, space


def _corrected(colour, hue, saturation, gain, tmi_on, tmi, mix):
    """MoonRay's applyColorCorrections on one colour, then the mix and the clamp to 0..1."""
    original = [float(c) for c in colour]
    c = list(original)
    if abs(hue) > 1e-9:
        h, s, v = colorsys.rgb_to_hsv(*c)
        c = list(colorsys.hsv_to_rgb((h + hue) % 1.0, s, v))
    if abs(saturation - 1.0) > 1e-9:
        y = c[0] * 0.212671 + c[1] * 0.715160 + c[2] * 0.072169
        c = [y + (x - y) * saturation for x in c]
    c = [x * gain for x in c]
    if tmi_on:
        t, m, i = (float(x) for x in tmi)
        scale = 2.0 ** i
        r = (6.0 * scale + 2.0 * m - 3.0 * t) / 6.0
        g = (3.0 * scale - 2.0 * m) / 3.0
        c = [c[0] * r, c[1] * g, c[2] * (r + t)]
    c = [o + (x - o) * mix for o, x in zip(original, c)]
    return [min(1.0, max(0.0, x)) for x in c]


def changed(kind, params, changes):
    """A plain material's settings with the changes the materials over it make, innermost first, as MoonRay applies them."""
    params = dict(params)
    for change in reversed(changes):
        if change[0] == 'correct':
            _, on, mix, hue, saturation, gain, tmi_on, tmi = change
            if not on or mix <= 0:
                continue
            for key in CORRECTED:
                value = _value(kind, params, key)
                if isinstance(value, (list, tuple)) and len(value) == 3:
                    params[key] = _corrected(value, hue, saturation, gain, tmi_on, tmi, min(1.0, mix))
        elif change[0] == 'adjust':
            _, on, no_diffuse, no_specular, no_coat = change
            if not on:
                continue
            if no_diffuse:
                params['albedo'] = [0.0, 0.0, 0.0]
                held = _value(kind, params, 'diffuse_transmission')
                if held is not None:
                    params['diffuse_transmission'] = [0.0, 0.0, 0.0] if isinstance(held, (list, tuple)) else 0.0
            if no_specular:
                params['specular'] = 0.0
            if no_coat:
                params['clearcoat'] = 0.0
    return params


def _blend_colour(a, b, t, space):
    """colorSpaceLerp: from a to b by t, in RGB, HSV or HSL."""
    if space == 1:
        ha, hb = colorsys.rgb_to_hsv(*a), colorsys.rgb_to_hsv(*b)
        return list(colorsys.hsv_to_rgb(*[x + (y - x) * t for x, y in zip(ha, hb)]))
    if space == 2:
        ha, hb = colorsys.rgb_to_hls(*a), colorsys.rgb_to_hls(*b)
        return list(colorsys.hls_to_rgb(*[x + (y - x) * t for x, y in zip(ha, hb)]))
    return [x + (y - x) * t for x, y in zip(a, b)]


def _number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _lerp(key, a, b, t, space):
    """a to b by t where both are a setting MoonRay blends (a number, a colour, a vector); else None."""
    if key in COLOURS and isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b) == 3:
        return _blend_colour([float(x) for x in a], [float(x) for x in b], t, space)
    if isinstance(a, float) and _number(b) or isinstance(b, float) and _number(a):
        return float(a) + (float(b) - float(a)) * t
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)) and len(a) == len(b) and all(map(_number, list(a) + list(b))):
        return [float(x) + (float(y) - float(x)) * t for x, y in zip(a, b)]
    return None


def blend(surfaces, space=0):
    """Surfaces [(surface, weight)] as one, as MoonRay's blendParameters lerps them: numbers and colours by weight (a
    chain of MoonRay's two-way blends, each by its share of the weight so far); switches, models and the rest from the
    one that weighs most."""
    surfaces = [(s, w) for s, w in surfaces if s is not None and w > 0]
    if not surfaces:
        return None
    result = dict(max(surfaces, key=lambda sw: sw[1])[0])
    current, held, blended = dict(surfaces[0][0]), surfaces[0][1], set()
    for surface, weight in surfaces[1:]:
        t = weight / (held + weight)
        for key, value in surface.items():
            made = _lerp(key, current.get(key), value, t, space)
            if made is not None:
                current[key] = made
                blended.add(key)
        held += weight
    for key in blended:
        result[key] = current[key]
    return result


BACK = 'back'


def two_sided(materials):
    """Each material that is a DwaTwoSidedMaterial with both sides wired: a material of its own added for its back (its
    tag and BACK), the graph re-rooted at the back material. Returns {front tag: back tag}; materials is changed."""
    found = {}
    for tag, material in list(materials.items()):
        stack = material.get('material_stack')
        source = stack[-1] if stack else material
        graph = source.get('node_graph') or {}
        try:
            root = graph['nodes'][graph['root']]
        except (KeyError, TypeError):
            continue
        inputs = root.get('inputs') or {}
        if root.get('type') != 'DwaTwoSidedMaterial' or not inputs.get('front_material') or not inputs.get('back_material'):
            continue
        back = inputs['back_material']
        if back not in graph['nodes']:
            continue
        rerooted = dict(source, node_graph=dict(graph, root=back), native_shader=graph['nodes'][back].get('type'),
                        native_parameters=dict(graph['nodes'][back].get('parameters') or {}))
        rerooted.pop('material_stack', None)
        materials[tag + BACK] = rerooted
        found[tag] = tag + BACK
    return found


def surface(source, note, native_surface):
    """A combining material at the root of source's node graph as one surface, and source re-rooted at the material
    that weighs most (its textures, its native shader). (None, source) where it comes to nothing MoonLightIPR draws."""
    graph = source.get('node_graph') or {}
    try:
        found, space = leaves(graph, graph['root'], source, note)
    except (KeyError, TypeError, ValueError):
        return None, source
    made = []
    for identity, weight, changes in found:
        node = graph['nodes'][identity]
        drawn = native_surface(node.get('type'), changed(node.get('type'), _parameters(graph, identity, source), changes), note)
        if drawn is None:
            note('%s inside a combining material' % node.get('type'))
        made.append((drawn, weight, identity))
    drawn = [(s, w) for s, w, _ in made if s is not None]
    result = blend(drawn, space or 0)
    if result is None:
        return None, source
    heaviest = max(((w, i) for s, w, i in made if s is not None))[1]
    # The Color Correct gain maps over the material that weighs most, laid on as its layers (gain_maps); a lighter
    # material's are not.
    maps = [change[1:] for identity, _, changes in found if identity == heaviest for change in changes if change[0] == 'gain_map']
    if any(change[0] == 'gain_map' for identity, _, changes in found if identity != heaviest for change in changes):
        note("a texture wired into a Color Correct material's gain over a lighter material, shown at its value")
    others = [i for s, w, i in made if s is not None and i != heaviest and (graph['nodes'][i].get('inputs') or {})]
    if others:
        note('textures wired into the lighter materials of a combining material')
    regraphed = dict(graph, root=heaviest)
    rerooted = dict(source, node_graph=regraphed, native_shader=graph['nodes'][heaviest].get('type'),
                    native_parameters=_parameters(graph, heaviest, source))
    if maps:
        rerooted['_gain_maps'] = maps
    return result, rerooted


# The channels whose colours a Color Correct material changes (CORRECTED, as MoonLightIPR draws them).
GAIN_CHANNELS = ('diffCol', 'tranCol', 'subsCol', '_backCol')


def gain_maps(source, note, runtime):
    """The layers of the Color Correct gain maps over source's material (surface's _gain_maps): for each, the map as a
    multiply layer at the gain, as much as the mix, on each corrected colour."""
    from .moonlightipr_materials import graph_layers
    made = []
    for identity, gain, mix in source.get('_gain_maps') or ():
        if mix <= 0:
            continue
        found = graph_layers(source, note, runtime, displacement=identity, wanted='gain', as_effect='diffCol')
        if len(found) != 1:
            if found:
                note("a Color Correct material's gain made of several maps, shown at its value")
            continue
        corrections = dict(found[0].get('corrections') or {})
        corrections['brightness'] = float(corrections.get('brightness', 1.0)) * gain
        corrections.setdefault('contrast', 1.0)
        corrections.setdefault('gamma', 1)
        for effect in GAIN_CHANNELS:
            made.append(dict(found[0], effect=effect, blend='multiply', opacity=mix, corrections=corrections,
                             identity='%s:gain:%s' % (identity, effect)))
    return made


# The notes surface() makes of a mask or mix map that masked_rows draws.
MASK_NOTES = ("a texture wired into a Layer material's mask, shown at its Mask value",
              "a texture wired into a Mix material's mix, shown at its Mix value",
              'textures wired into the lighter materials of a combining material')


def masked_rows(source, note, native_surface, runtime):
    """A DwaLayerMaterial whose mask a map makes (or a DwaMixMaterial of two materials, mixed linearly by a map) as
    material rows MoonLightIPR blends at each point: its bottom material whole with its own textures, then its top one
    with its textures in a group masked by the map, at the node's own Mask (MoonRay's evalFloat: the value times the
    map; blendParameters: lerp(B, A, mask)). Layers for the compiler, or None where this does not apply (no map, a
    constant one, a colour space other than RGB, a combining material beneath). Up to the wiring audit (2026-12-07) the
    mask was taken at its value, and only the heavier material's textures were drawn."""
    from .moonlightipr_materials import expression_average, graph_layers
    graph = source.get('node_graph') or {}
    try:
        root = graph['root']
        node = graph['nodes'][root]
    except (KeyError, TypeError):
        return None
    kind, inputs = node.get('type'), node.get('inputs') or {}
    params = _parameters(graph, root, source)
    if kind == 'DwaLayerMaterial' and inputs.get('mask'):
        key, bottom, top = 'mask', inputs.get('material_B'), inputs.get('material_A')
        held = _value(kind, params, 'mask')
        amount = float(held if held is not None else 1.0)
    elif kind == 'DwaMixMaterial' and inputs.get('mix'):
        connected = [v for _, v in sorted((int(k[len('material'):]), v) for k, v in inputs.items()
                                          if k.startswith('material') and k[len('material'):].isdigit() and v)]
        if len(connected) != 2 or int(_value(kind, params, 'mix_interpolation') or 0) != 0:
            return None
        key, (bottom, top) = 'mix', connected
        amount = float(_value(kind, params, 'mix') or 0.0)
    else:
        return None
    if int(_value(kind, params, 'blend_color_space') or 0) != 0 or expression_average(graph, inputs[key]) is not None:
        return None
    if any(graph['nodes'].get(leaf, {}).get('type') in COMBINING or leaf not in graph['nodes'] for leaf in (bottom, top)):
        return None
    mask = graph_layers(source, note, runtime, displacement=root, wanted=key, as_effect='layerMask')
    if len(mask) != 1:
        return None
    group = {'id': '%s:%s' % (root, key), 'blend': 'normal', 'opacity': min(1.0, max(0.0, amount))}
    made = []
    for leaf, groups in ((bottom, []), (top, [group])):
        values = _parameters(graph, leaf, source)
        drawn = native_surface(graph['nodes'][leaf].get('type'), values, note)
        if drawn is None:
            return None
        if groups:
            made.append(dict(mask[0], effect='layerMask', mask_target=group['id'], blend='normal', opacity=1.0, groups=[],
                             identity='%s:%s:mask' % (root, key)))
        made.append({'kind': 'materialBase', 'identity': '%s:row' % leaf, 'effect': 'diffCol', 'material': drawn, 'opacity': 1.0,
                     'groups': groups, 'blend': 'normal', 'invert': False})
        rooted = dict(source, node_graph=dict(graph, root=leaf), native_shader=graph['nodes'][leaf].get('type'), native_parameters=values)
        made += [dict(layer, groups=groups) for layer in graph_layers(rooted, note, runtime)]
    return made
