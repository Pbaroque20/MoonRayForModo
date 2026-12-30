# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A set of images wired to a material at once (the user, 2026-12-30: "a helper wizard something like "parallel texturing" function
where you basically define an image list with a corresponding output and it'll generate the nodes for you, and/or connect them to
the output node").

What an image is for is guessed from its name, as the texture libraries and painting programs write them (rock_diff_4k.jpg,
Rocks011_2K_NormalGL.png, T_Rock_ORM.1001.png), and which of a shader's inputs that is; the window (texture_set_window) lets each be
chosen. The nodes are made by the graph editor. Nothing here touches Modo or Qt."""
import os
import re

from . import graph_images, nodes

# What a row can be for besides an input of the material: moving the surface, and nothing.
DISPLACEMENT, BUMP, NOTHING = '*displacement', '*bump', ''
# An image's use, the words that say so in its name, and what takes it: the first of these inputs that a shader has. Each may read
# one channel of the image (1 red, 2 green, 3 blue), or it turned about.
USES = {
    'Base color': (('basecolor', 'basecolour', 'basecol', 'albedo', 'alb', 'diffuse', 'diff', 'dif', 'color', 'colour', 'col', 'bc', 'd'),
                   ('albedo', 'diffuseColor', 'metallic_color', 'hair_color', 'color', 'diffuse_color')),
    'Roughness': (('roughness', 'rough', 'rgh', 'r'), ('roughness', 'primary_specular_roughness')),
    'Glossiness': (('glossiness', 'gloss', 'gls', 'smoothness', 'smooth'), ('roughness', 'primary_specular_roughness')),
    'Metallic': (('metallic', 'metalness', 'metalic', 'metal', 'mtl', 'm'), ('metallic',)),
    'Normal': (('normal', 'normals', 'normalgl', 'normaldx', 'normalogl', 'nrm', 'nor', 'norm', 'nml', 'n'), ('input_normal', 'normal')),
    'Height': (('height', 'heightmap', 'displacement', 'displace', 'disp', 'dsp', 'h'), (DISPLACEMENT,)),
    'Bump': (('bump', 'bmp'), (BUMP,)),
    'Opacity': (('opacity', 'opac', 'alpha', 'cutout'), ('presence', 'opacity')),
    'Emission': (('emission', 'emissive', 'emit', 'glow', 'selfillumination', 'e'), ('emission', 'emissiveColor')),
    'Transmission': (('transmission', 'transmissive', 'refraction'), ('transmission',)),
    'Subsurface': (('subsurface', 'sss', 'scattering', 'scatter'), ('scattering_color',)),
    'Specular': (('specular', 'spec', 'reflection', 'refl'), ('specular', 'specularColor')),
    'Clearcoat': (('clearcoat', 'coat'), ('clearcoat',)),
    'Clearcoat roughness': (('clearcoatroughness', 'coatroughness', 'coatrough'), ('clearcoat_roughness', 'clearcoatRoughness')),
    'Anisotropy': (('anisotropy', 'aniso', 'anisotropic'), ('anisotropy',)),
    'Fuzz': (('fuzz', 'sheen'), ('fuzz',)),
    'Ambient occlusion': (('ambientocclusion', 'occlusion', 'occ', 'ao'), ('occlusion',)),
    'Occlusion, roughness, metallic': (('orm', 'arm', 'occlusionroughnessmetallic'), (('roughness', 2), ('metallic', 3))),
    'Roughness and metallic': (('metallicroughness', 'metalroughness', 'metalrough'), (('roughness', 2), ('metallic', 3))),
}
WORDS = {word: use for use, (words, _) in USES.items() for word in words}
# What the inputs are called in the window, where their own names say it less well.
TITLES = {DISPLACEMENT: 'Displacement', BUMP: 'Bump', NOTHING: 'Not connected', 'albedo': 'Albedo (base color)', 'diffuseColor': 'Diffuse color (base color)',
          'metallic_color': 'Metallic color (base color)', 'input_normal': 'Normal', 'presence': 'Presence (opacity)'}
# What is said of some, in the window.
NOTES = {
    'Ambient occlusion': 'MoonRay works out where light is blocked by itself: this one is not needed.',
    'Glossiness': 'Read turned about, as roughness.',
    'Occlusion, roughness, metallic': 'Its green is the roughness and its blue the metallic.',
    'Roughness and metallic': 'Its green is the roughness and its blue the metallic.',
}
DIRECTX = "A DirectX normal map: its green points the other way, so bumps look like dents. Choose the set's OpenGL one if it has one."
SINGLE = {word for word in WORDS if len(word) == 1}


class Row:
    """An image, and what it is for: use (a name of USES, or '' where the name says none), and takers, the inputs that take it as
    [(input, channel, turned about)]."""

    def __init__(self, path, use='', takers=(), note=''):
        self.path, self.use, self.takers, self.note = path, use, list(takers), note

    def __repr__(self):
        return 'Row(%r, %r, %r)' % (os.path.basename(self.path), self.use, self.takers)


def words_of(path):
    """The words of a file's name, small, in their order: rock_BaseColor4K.1001.png is rock, base, color, 4k, 1001."""
    stem = os.path.splitext(os.path.basename(str(path).replace('\\', '/')))[0].replace('<UDIM>', ' ')
    stem = re.sub(r'([a-z0-9])([A-Z])', r'\1 \2', re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1 \2', stem))
    return [word.lower() for word in re.split(r'[^A-Za-z0-9]+', stem) if word]


def use_of(path):
    """What an image is for by its name: the last of its words that says so, two or three together before one (base color, ambient
    occlusion). One letter counts only as the last word of all but numbers and sizes (T_Rock_N). '' for none."""
    words = [word for word in words_of(path) if not re.fullmatch(r'\d+k?|udim|gl|dx|opengl|directx|srgb|linear|raw|acescg|var\d*|map|tex|texture', word)]
    for end in range(len(words), 0, -1):
        for start in range(max(0, end - 3), end):
            joined = ''.join(words[start:end])
            if joined in WORDS and (joined not in SINGLE or (end == len(words) and end > 1)):
                return WORDS[joined]
    return ''


def directx(path):
    words = words_of(path)
    return use_of(path) == 'Normal' and ('dx' in words or 'directx' in words or any(word.endswith('dx') and word.startswith('n') for word in words))


def inputs(kind):
    """A material's inputs that take an image, those of the common maps first: [(input, whether it is one of them)]."""
    first = graph_images.offered(kind)
    return [(key, True) for key in first] + [(key, False) for key in nodes.specs(kind) if key not in first and graph_images.takes_image(kind, key)]


def takers(use, kind):
    """The inputs of a material that take a use: [(input, channel, turned about)]; none where it has none."""
    if use not in USES:
        return []
    specs, out = nodes.specs(kind), []
    for wanted in USES[use][1]:
        key, channel = wanted if isinstance(wanted, tuple) else (wanted, 0)
        if key == BUMP and not any(graph_images.takes_normal(kind, name) for name in ('input_normal', 'normal') if name in specs):
            continue
        if key in (DISPLACEMENT, BUMP) or (key in specs and graph_images.takes_image(kind, key)):
            out.append((key, channel, use == 'Glossiness'))
            if not channel:
                break
    return out


def rows(paths, kind):
    """A Row for each image as its name says, no input given to two of them: what is turned about or shares its image gives way to
    an image of its own, a bump to a normal map, else the first is kept."""
    found = []
    for path in paths:
        use = use_of(path)
        found.append(Row(path, use, takers(use, kind), DIRECTX if directx(path) else NOTES.get(use, '')))
    claimed = {}
    for row in sorted(found, key=lambda row: (len(row.takers) > 1, any(turned for _, _, turned in row.takers), row.use == 'Bump')):
        row.takers = [taker for taker in row.takers if taker[0] not in claimed]
        for key, _, _ in row.takers:
            claimed[key] = row
        # A bump and a normal map go to the same input.
        for key, other in ((BUMP, 'input_normal'), ('input_normal', BUMP), (BUMP, 'normal'), ('normal', BUMP)):
            if key in claimed:
                claimed.setdefault(other, row)
    return found


def title(key):
    """An input in words, for the window."""
    return TITLES.get(key) or re.sub(r'([a-z])([A-Z])', r'\1 \2', key).replace('_', ' ').capitalize()
