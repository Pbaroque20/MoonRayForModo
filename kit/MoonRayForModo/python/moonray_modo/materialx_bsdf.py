# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MaterialX BSDF closure graphs, read as the Standard Surface they come closest to.

Some files build a look from MaterialX's own closures (oren_nayar_diffuse_bsdf, conductor_bsdf, dielectric_bsdf,
sheen_bsdf, joined by mix, layer and add, ending in a surface node) rather than from a surface shader. The importer
translates Standard Surface, so each such surface is rewritten as one before it is translated:

- a diffuse closure gives the base, a conductor the metal (its artistic_ior colours, or the colour its IOR gives
  head on), a dielectric under nothing the specular (and transmission when it transmits);
- a dielectric layered on top gives the coat, sheen on top the sheen;
- a mix blends the two sides' inputs by its mix; a mix with an empty closure (a dielectric of no weight) is a
  covering of that much, and a covering layered over something blends over it by that much;
- what is still uncovered at the surface is its opacity.

The few nodes such files use around them that the importer has no node for are made from others here: ln of
constants is worked out, tiledimage is an image with a UV scale, and viewdirection is the camera's forward
direction (materialx_geometry). What is approximated is listed, so the import can say so.
"""
import math
import xml.etree.ElementTree as ET

CLOSURES = ('oren_nayar_diffuse_bsdf', 'burley_diffuse_bsdf', 'conductor_bsdf', 'dielectric_bsdf', 'generalized_schlick_bsdf',
            'sheen_bsdf', 'layer', 'add', 'mix', 'surface')
# Standard Surface's inputs this makes, their types and the value each starts at for a closure that does not set it.
FIELDS = {
    'base': ('float', 0.0), 'base_color': ('color3', [0.8, 0.8, 0.8]), 'diffuse_roughness': ('float', 0.0),
    'metalness': ('float', 0.0), 'specular': ('float', 0.0), 'moonray_metallic_edge_color': ('color3', [1.0, 1.0, 1.0]),
    'specular_roughness': ('float', 0.2), 'specular_IOR': ('float', 1.5),
    'transmission': ('float', 0.0), 'transmission_color': ('color3', [1.0, 1.0, 1.0]),
    'coat': ('float', 0.0), 'coat_color': ('color3', [1.0, 1.0, 1.0]), 'coat_roughness': ('float', 0.1), 'coat_IOR': ('float', 1.5),
    'sheen': ('float', 0.0), 'sheen_color': ('color3', [1.0, 1.0, 1.0]), 'sheen_roughness': ('float', 0.3),
    'normal': ('vector3', None), 'coat_normal': ('vector3', None)}
# What MoonRay takes as a value only (not a texture).
VALUES = ('specular_IOR', 'coat_IOR')
CLEAR = ('coat', 'coat_color', 'coat_roughness', 'coat_IOR', 'coat_normal', 'sheen', 'sheen_color', 'sheen_roughness')


def constant(ref):
    return ref[0] == 'v'


def value_text(value):
    return ', '.join(repr(float(v)) for v in value) if isinstance(value, list) else repr(float(value))


def parse(kind, text):
    parts = [float(p) for p in text.replace(',', ' ').split()]
    if kind in ('float', 'integer'):
        return parts[0] if parts else 0.0
    return parts


class Lowering:
    def __init__(self, document, notes):
        self.document = document
        self.notes = notes
        self.used = {e.get('name') for e in document.iter() if e.get('name')}
        self.serial = 0

    # Values: ('v', type, value) for a constant, ('n', type, node, output) for a connection.
    def name(self):
        self.serial += 1
        name = '__modo_closure_' + str(self.serial)
        while name in self.used:
            self.serial += 1
            name = '__modo_closure_' + str(self.serial)
        self.used.add(name)
        return name

    def node(self, parent, category, kind, inputs):
        made = ET.SubElement(parent, category, name=self.name(), type=kind)
        for port, ref in inputs.items():
            self.attach(made, port, ref)
        return ('n', kind, made.get('name'), None)

    def attach(self, element, port, ref):
        if ref[0] == 'v':
            text = str(int(ref[2])) if ref[1] == 'integer' else value_text(ref[2])
            ET.SubElement(element, 'input', name=port, type=ref[1], value=text)
        else:
            made = ET.SubElement(element, 'input', name=port, type=ref[1], nodename=ref[2])
            if ref[3]:
                made.set('output', ref[3])

    def read(self, element, port, kind, default):
        """An input of a node as a value: its connection, its value, or the default."""
        found = element.find("input[@name='%s']" % port) if element is not None else None
        if found is not None and found.get('nodename'):
            return ('n', found.get('type', kind), found.get('nodename'), found.get('output'))
        if found is not None and found.get('nodegraph'):
            return ('n', found.get('type', kind), found.get('nodegraph'), found.get('output'))
        if found is not None and found.get('interfacename'):
            raise ValueError('MaterialX closure inputs from an interface are not supported (' + element.get('name', '') + '.' + port + ')')
        if found is not None and 'value' in found.attrib:
            return ('v', found.get('type', kind), parse(found.get('type', kind), found.get('value')))
        return None if default is None else ('v', kind, default)

    def broadcast(self, ref, kind):
        """A value as this type: a float made a colour, a colour taken as it is."""
        if ref is None or ref[1] == kind or kind == 'float' or ref[1] != 'float':
            return ref
        if constant(ref):
            return ('v', kind, [float(ref[2])] * 3)
        return self.node(self.parent, 'convert', kind, {'in': ref})

    def lerp(self, a, b, m, kind):
        if m is None or (constant(m) and m[2] == 0):
            return a
        if constant(m) and m[2] == 1:
            return b
        if a is None or b is None:
            return a if b is None else b
        if a == b:
            return a
        if constant(a) and constant(b) and constant(m):
            t = float(m[2])
            if isinstance(a[2], list):
                return ('v', kind, [x + (y - x) * t for x, y in zip(a[2], b[2])])
            return ('v', kind, a[2] + (b[2] - a[2]) * t)
        return self.node(self.parent, 'mix', kind, {'bg': a, 'fg': b, 'mix': m})

    def multiply(self, a, b, kind='float'):
        if constant(a) and a[2] == 1:
            return b
        if constant(b) and b[2] == 1:
            return a
        if constant(a) and constant(b):
            return ('v', kind, a[2] * b[2])
        return self.node(self.parent, 'multiply', kind, {'in1': a, 'in2': b})

    def complement(self, m):
        if constant(m):
            return ('v', 'float', 1.0 - m[2])
        return self.node(self.parent, 'subtract', 'float', {'in1': ('v', 'float', 1.0), 'in2': m})

    def roughness(self, element, default):
        """MaterialX closures take the GGX alpha (a vector2); Standard Surface its square root."""
        ref = self.read(element, 'roughness', 'vector2', [default * default] * 2)
        if constant(ref):
            alpha = ref[2][0] if isinstance(ref[2], list) else ref[2]
            return ('v', 'float', math.sqrt(max(0.0, alpha)))
        if ref[1] in ('vector2', 'vector3', 'color3'):
            ref = self.node(self.parent, 'extract', 'float', {'in': ref, 'index': ('v', 'integer', 0)})
        return self.node(self.parent, 'sqrt', 'float', {'in': ref})

    # Slabs: {'fields': {input: value}, 'cover': value, 'clear': bool}, or None for no closure at all.
    def slab(self, key, trail=()):
        if key in trail or len(trail) > 64:
            raise ValueError('MaterialX closure cycle at ' + key)
        element = self.elements.get(key)
        if element is None:
            raise ValueError('Missing MaterialX closure ' + key)
        trail = trail + (key,)
        category = element.tag
        one = ('v', 'float', 1.0)
        if category in ('oren_nayar_diffuse_bsdf', 'burley_diffuse_bsdf'):
            weight = self.read(element, 'weight', 'float', 1.0)
            if constant(weight) and weight[2] == 0:
                return None
            fields = {'base': weight, 'base_color': self.broadcast(self.read(element, 'color', 'color3', [0.18] * 3), 'color3'),
                      'diffuse_roughness': self.read(element, 'roughness', 'float', 0.0)}
            normal = self.read(element, 'normal', 'vector3', None)
            if normal:
                fields['normal'] = normal
            return {'fields': fields, 'cover': one, 'clear': False}
        if category in ('conductor_bsdf', 'generalized_schlick_bsdf'):
            weight = self.read(element, 'weight', 'float', 1.0)
            if constant(weight) and weight[2] == 0:
                return None
            if category == 'generalized_schlick_bsdf':
                reflectivity = self.read(element, 'color0', 'color3', [1.0] * 3)
                edge = self.read(element, 'color90', 'color3', [1.0] * 3)
            else:
                reflectivity, edge = self.conductor_colours(element)
            fields = {'base': weight, 'metalness': one, 'specular': one, 'base_color': self.broadcast(reflectivity, 'color3'),
                      'moonray_metallic_edge_color': self.broadcast(edge, 'color3'), 'specular_roughness': self.roughness(element, 0.2)}
            normal = self.read(element, 'normal', 'vector3', None)
            if normal:
                fields['normal'] = normal
            return {'fields': fields, 'cover': one, 'clear': False}
        if category == 'dielectric_bsdf':
            weight = self.read(element, 'weight', 'float', 1.0)
            if constant(weight) and weight[2] == 0:
                return None
            fields = {'coat': weight, 'coat_color': self.broadcast(self.read(element, 'tint', 'color3', [1.0] * 3), 'color3'),
                      'coat_roughness': self.roughness(element, 0.2), 'coat_IOR': self.read(element, 'ior', 'float', 1.5)}
            normal = self.read(element, 'normal', 'vector3', None)
            if normal:
                fields['coat_normal'] = normal
            mode = element.find("input[@name='scatter_mode']")
            return {'fields': fields, 'cover': one, 'clear': True, 'transmits': mode is not None and 'T' in mode.get('value', '')}
        if category == 'sheen_bsdf':
            weight = self.read(element, 'weight', 'float', 1.0)
            if constant(weight) and weight[2] == 0:
                return None
            fields = {'sheen': weight, 'sheen_color': self.broadcast(self.read(element, 'color', 'color3', [1.0] * 3), 'color3'),
                      'sheen_roughness': self.read(element, 'roughness', 'float', 0.3)}
            return {'fields': fields, 'cover': one, 'clear': True}
        if category == 'mix':
            fg = self.slab_of(element, 'fg', trail)
            bg = self.slab_of(element, 'bg', trail)
            m = self.read(element, 'mix', 'float', 0.0)
            if fg is None and bg is None:
                return None
            if fg is None or bg is None:
                kept, share = (bg, self.complement(m)) if fg is None else (fg, m)
                return dict(kept, cover=self.multiply(kept['cover'], share))
            if fg['clear'] != bg['clear']:
                fg, bg = self.opaque(fg), self.opaque(bg)
            return self.blend(bg, fg, m)
        if category == 'add':
            a = self.slab_of(element, 'in1', trail)
            b = self.slab_of(element, 'in2', trail)
            if a is None or b is None:
                return a if b is None else b
            if b['clear'] and not a['clear']:
                return self.over(b, a)
            if a['clear'] and not b['clear']:
                return self.over(a, b)
            self.notes.append(element.get('name', 'add') + ': two closures added, read as half of each')
            return self.blend(self.opaque(a), self.opaque(b), ('v', 'float', 0.5))
        if category == 'layer':
            top = self.slab_of(element, 'top', trail)
            base = self.slab_of(element, 'base', trail)
            if base is None:
                return top
            if top is None:
                return base
            return self.over(top, self.opaque(base))
        raise ValueError('Unsupported MaterialX closure: ' + category + ' (' + key + ')')

    def slab_of(self, element, port, trail):
        found = element.find("input[@name='%s']" % port)
        if found is None or not found.get('nodename'):
            if found is not None and found.get('nodegraph'):
                raise ValueError('MaterialX closures from a nodegraph output are not supported (' + element.get('name', '') + ')')
            return None
        return self.slab(self.prefix + found.get('nodename'), trail)

    def conductor_colours(self, element):
        """A conductor's colour head on and at the edge: artistic_ior's own, or what its IOR gives head on."""
        found = element.find("input[@name='ior']")
        if found is not None and found.get('nodename'):
            source = self.elements.get(self.prefix + found.get('nodename'))
            if source is None or source.tag != 'artistic_ior':
                raise ValueError('A conductor IOR is supported from artistic_ior or as a value (' + element.get('name', '') + ')')
            return (self.read(source, 'reflectivity', 'color3', [0.944, 0.776, 0.373]),
                    self.read(source, 'edge_color', 'color3', [0.998, 0.981, 0.751]))
        n = self.read(element, 'ior', 'color3', [0.271, 0.677, 1.316])
        k = self.read(element, 'extinction', 'color3', [3.609, 2.625, 2.292])
        if not (constant(n) and constant(k)):
            raise ValueError('A conductor IOR is supported from artistic_ior or as a value (' + element.get('name', '') + ')')
        nn = n[2] if isinstance(n[2], list) else [n[2]] * 3
        kk = k[2] if isinstance(k[2], list) else [k[2]] * 3
        f0 = [((a - 1) ** 2 + b * b) / ((a + 1) ** 2 + b * b) for a, b in zip(nn, kk)]
        return ('v', 'color3', f0), ('v', 'color3', [1.0, 1.0, 1.0])

    def opaque(self, slab):
        """A clear closure (a dielectric or sheen alone) read as a surface of its own: no base under it."""
        if slab is None or not slab['clear']:
            return slab
        f = slab['fields']
        fields = {'base': ('v', 'float', 0.0)}
        if 'coat' in f:
            fields.update(specular=f['coat'], specular_roughness=f['coat_roughness'],
                          specular_IOR=f['coat_IOR'])
            if 'coat_normal' in f:
                fields['normal'] = f['coat_normal']
            if slab.get('transmits'):
                fields.update(transmission=f['coat'], transmission_color=f['coat_color'])
        for name in ('sheen', 'sheen_color', 'sheen_roughness'):
            if name in f:
                fields[name] = f[name]
        return {'fields': fields, 'cover': slab['cover'], 'clear': False}

    def blend(self, a, b, m):
        """Each input of a and b, b's by m."""
        fields = {}
        for name in set(a['fields']) | set(b['fields']):
            kind, default = FIELDS[name]
            x, y = a['fields'].get(name), b['fields'].get(name)
            if kind == 'vector3' or name in VALUES:
                # Normals are not blended (MoonRay takes a normal map, not a mix of them), nor what MoonRay takes as a
                # value only: the first side's is kept.
                if x is not None and y is not None and x != y:
                    self.notes.append(name + ': two closures with different normals blended, the first one kept')
                fields[name] = y if x is None else x
                continue
            x = x if x is not None else ('v', kind, default)
            y = y if y is not None else ('v', kind, default)
            fields[name] = self.lerp(x, y, m, kind)
        return {'fields': fields, 'cover': self.lerp(a['cover'], b['cover'], m, 'float'), 'clear': a['clear'] and b['clear'],
                'transmits': a.get('transmits') or b.get('transmits')}

    def over(self, top, base):
        """top layered over base: a clear top coats it; a covering blends over it by how much it covers."""
        if top['clear']:
            fields = dict(base['fields'])
            for name, value in top['fields'].items():
                if name in ('coat', 'sheen'):
                    value = self.multiply(value, top['cover'])
                fields[name] = value
            return {'fields': fields, 'cover': base['cover'], 'clear': False}
        cover = top['cover']
        result = self.blend(base, dict(top, cover=('v', 'float', 1.0)), cover)
        result['cover'] = self.lerp(base['cover'], ('v', 'float', 1.0), cover, 'float')
        return result

    def normal(self, ref, port, trail=()):
        """A shading normal as MoonRay takes it, a normal map: normalmap as it is, normalize(add(a, b)) of two normal
        maps as their combination (CombineNormalMap). Anything else is left out, and said."""
        if ref is None or constant(ref) or len(trail) > 16:
            return None
        element = self.elements.get(self.prefix + ref[2])
        tag = element.tag if element is not None else ''
        if tag in ('normalmap', 'moonray_CombineNormalMap') or tag.endswith('NormalMap'):
            return ref
        if tag == 'normalize':
            return self.normal(self.read(element, 'in', 'vector3', None), port, trail + (ref[2],))
        if tag == 'add':
            a = self.normal(self.read(element, 'in1', 'vector3', None), port, trail + (ref[2],))
            b = self.normal(self.read(element, 'in2', 'vector3', None), port, trail + (ref[2],))
            if a and b:
                inputs = {'input_1': a, 'input_2': b}
                # A normal map's strength from a texture (MoonRay's normal map takes a value) moves to the combination's
                # dial for it, which takes a texture.
                for side, ref_side in (('1', a), ('2', b)):
                    held = self.elements.get(self.prefix + ref_side[2])
                    scale = held.find("input[@name='scale']") if held is not None and held.tag == 'normalmap' else None
                    if scale is not None and (scale.get('nodename') or scale.get('nodegraph')):
                        inputs['normal_map_%s_dial' % side] = self.read(held, 'scale', 'float', None)
                        held.remove(scale)
                return self.node(self.parent, 'moonray_CombineNormalMap', 'vector3', inputs)
            return a or b
        self.notes.append(port + ': ' + (tag or ref[2]) + ' is not a normal map, left out')
        return None

    def surface(self, parent, element, prefix):
        self.parent, self.prefix = parent, prefix
        self.elements = {prefix + e.get('name'): e for e in parent if e.get('name')}
        found = element.find("input[@name='bsdf']")
        slab = self.slab(prefix + found.get('nodename')) if found is not None and found.get('nodename') else None
        if element.find("input[@name='edf']") is not None:
            self.notes.append(element.get('name', 'surface') + ': emission (edf) left out')
        slab = self.opaque(slab) or {'fields': {'base': ('v', 'float', 0.0), 'specular': ('v', 'float', 0.0)}, 'cover': ('v', 'float', 0.0)}
        fields = dict(slab['fields'])
        fields.setdefault('specular', ('v', 'float', 0.0))
        fields.setdefault('base', ('v', 'float', 0.0))
        opacity = self.read(element, 'opacity', 'float', 1.0)
        opacity = self.multiply(opacity, slab['cover'])
        if not (constant(opacity) and opacity[2] == 1):
            fields['opacity'] = self.broadcast(opacity, 'color3')
        if 'coat' in fields:
            fields.setdefault('coat_roughness', ('v', 'float', 0.1))
        for port in ('normal', 'coat_normal'):
            if fields.get(port) is not None:
                fields[port] = self.normal(fields[port], port)
        # MoonRay takes these as values only: a constant node's value, or the start value (and said).
        for port in ('specular_IOR', 'coat_IOR'):
            ref = fields.get(port)
            if ref is None or constant(ref):
                continue
            source = self.elements.get(self.prefix + ref[2])
            held = self.read(source, 'value', 'float', None) if source is not None and source.tag == 'constant' else None
            if held is None or not constant(held):
                self.notes.append(port + ': connected, read as ' + str(FIELDS[port][1]))
                held = ('v', 'float', FIELDS[port][1])
            fields[port] = held
        name = element.get('name')
        for child in list(element):
            element.remove(child)
        element.tag = 'standard_surface'
        element.attrib.clear()
        element.set('name', name)
        element.set('type', 'surfaceshader')
        for port, ref in fields.items():
            if ref is not None:
                self.attach(element, port, ref)


def fold(document):
    """ln of constants worked out (the importer has no node for ln); any other ln is reported."""
    for parent in [document] + list(document.findall('nodegraph')):
        named = {e.get('name'): e for e in parent if e.get('name')}

        def value(name, trail=()):
            element = named.get(name)
            if element is None or name in trail or len(trail) > 64:
                return None
            def port(p, default=None):
                found = element.find("input[@name='%s']" % p)
                if found is None:
                    return default
                if found.get('nodename'):
                    return value(found.get('nodename'), trail + (name,))
                if 'value' in found.attrib:
                    v = parse(found.get('type', 'float'), found.get('value'))
                    return v if isinstance(v, list) else [v] * 3
                return None
            tag = element.tag
            if tag == 'constant':
                return port('value')
            if tag in ('convert', 'dot'):
                return port('in')
            if tag in ('add', 'subtract', 'multiply', 'divide'):
                a, b = port('in1', [0.0] * 3 if tag in ('add', 'subtract') else [1.0] * 3), port('in2', [0.0] * 3 if tag in ('add', 'subtract') else [1.0] * 3)
                if a is None or b is None:
                    return None
                if tag == 'divide' and any(abs(y) < 1e-12 for y in b):
                    return None
                return [{'add': x + y, 'subtract': x - y, 'multiply': x * y, 'divide': x / y if y else 0}[tag] for x, y in zip(a, b)]
            if tag in ('ln', 'exp'):
                a = port('in', [1.0] * 3 if tag == 'ln' else [0.0] * 3)
                if a is None or (tag == 'ln' and any(x <= 0 for x in a)):
                    return None
                return [math.log(x) if tag == 'ln' else math.exp(x) for x in a]
            return None

        for element in list(parent):
            if element.tag != 'ln':
                continue
            result = value(element.get('name'))
            if result is None:
                raise ValueError('MaterialX ln is supported of constant values only (' + element.get('name', '') + ')')
            kind = element.get('type', 'float')
            for child in list(element):
                element.remove(child)
            element.tag = 'constant'
            ET.SubElement(element, 'input', name='value', type=kind, value=value_text(result[0] if kind == 'float' else result))
    return document


def tiled(document, notes):
    """tiledimage as an image with its tiling as the UV scale."""
    for element in document.iter('tiledimage'):
        element.tag = 'image'
        element.attrib.pop('nodedef', None)
        for port in list(element.findall('input')):
            name = port.get('name')
            if name == 'uvtiling':
                port.set('name', 'scale')
                port.set('type', 'vector2')
            elif name in ('uvoffset', 'realworldimagesize', 'realworldtilesize'):
                if 'value' in port.attrib and all(float(v) == (0.0 if name == 'uvoffset' else 1.0)
                                                  for v in port.get('value').replace(',', ' ').split()):
                    element.remove(port)
                    continue
                notes.append(element.get('name', 'tiledimage') + ': ' + name + ' left out')
                element.remove(port)
    return document


def lower(document):
    """Rewrite every closure-built surface of a MaterialX document as a Standard Surface, in place. Returns what was
    approximated or left out."""
    notes = []
    fold(document)
    tiled(document, notes)
    lowering = Lowering(document, notes)
    for parent in [document] + list(document.findall('nodegraph')):
        for element in list(parent):
            if element.tag == 'surface' and element.get('type', 'surfaceshader') == 'surfaceshader':
                lowering.surface(parent, element, '')
    if any(e.tag == 'viewdirection' for e in document.iter()):
        notes.append("viewdirection: read as the camera's forward direction")
    return notes
