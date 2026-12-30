# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""MoonRay's own scene objects as Modo items: lights, light filters, cameras, shapes and volumes.

An entity is a locator that carries a MoonRay class name and the attributes the user has set,
in the item's MoonRay tag. Unset attributes keep MoonRay's defaults. This module holds the
schema, reads the items, writes them into the RDLA scene, and says which of them MoonLightIPR
can show. Only collect() touches Modo.
"""
import json
import math
from functools import lru_cache
from pathlib import Path

ITEM_TYPE = 'moonray.entity'      # the first, generic item; kept so that scenes holding it still load
TYPE_PREFIX = 'moonray.'           # each class has its own item type: moonray.EnvLight, ...
CHANNEL_PREFIX = 'mr_'             # keeps MoonRay's attribute names clear of the locator's own channels
# The last fault in drawing each kind of MoonRay item in the viewport (lxserv/moonray_entities, vitm_Draw), for probes:
# drawing never raises, so a fault would otherwise only show as a shape missing.
DRAW_FAULTS = {}
VECTORS = {'Rgb': ('color', '.R', '.G', '.B'), 'Vec2f': ('xy', '.X', '.Y'), 'Vec3f': ('xyz', '.X', '.Y', '.Z')}
CLASS_KEY, PARAMETERS_KEY = 'entity_class', 'entity_parameters'
IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
SIZES = {'Rgb': 3, 'Rgba': 4, 'Vec2f': 2, 'Vec3f': 3, 'Vec4f': 4}
CONSTRUCTORS = {'Rgb': 'Rgb', 'Rgba': 'Rgba', 'Vec2f': 'Vec2', 'Vec3f': 'Vec3', 'Vec4f': 'Vec4'}
# The lights MoonLightIPR shows, with the snapshot keys their sizes go under.
PREVIEW_LIGHTS = {'DistantLight': {'angular_extent': 'angle'}, 'SphereLight': {'radius': 'radius'},
                  'RectLight': {'width': 'width', 'height': 'height', 'spread': 'spread'}, 'DiskLight': {'radius': 'radius'},
                  'SpotLight': {'lens_radius': 'radius', 'outer_cone_angle': 'cone'},
                  'CylinderLight': {'radius': 'radius', 'height': 'height'}, 'PortalLight': {'width': 'width', 'height': 'height'}}


# What a newly added item starts with where MoonRay's own defaults show nothing. MoonRay divides a
# light's intensity by its area, so its default of 1 is close to black, and its default sphere
# of radius 1 swallows whatever stands near it.
STARTING = {'EnvLight': {'modo_replace_environment': True, 'visible_in_camera': 1},   # 1 is force on: seen behind the scene
            'SphereLight': {'intensity': 50.0, 'radius': .1}, 'RectLight': {'intensity': 50.0},
            'DiskLight': {'intensity': 50.0, 'radius': .5}, 'SpotLight': {'intensity': 50.0, 'lens_radius': .05},
            'CylinderLight': {'intensity': 50.0, 'radius': .05}, 'MeshLight': {'intensity': 50.0},
            # A new camera is edited as any Modo camera is, in its own Camera tab. Off, as in scenes from before, it
            # renders by the MoonRay lens values in its dw tab.
            'PerspectiveCamera': {'modo_lens': True}, 'OrthographicCamera': {'modo_lens': True}, 'TiltShiftCamera': {'modo_lens': True}}
# The MoonRay cameras that can take their lens from the Modo camera they are (modo_lens).
MODO_LENS_CAMERAS = ('PerspectiveCamera', 'OrthographicCamera', 'TiltShiftCamera')
# The perspective cameras: MoonRay's own, and the tilt-shift camera the plugin adds to it (tools/port_tilt_shift.py),
# which is one with a lens that can tilt (lens_tilt, tilt_direction) and the film offset as its shift.
PERSPECTIVE_CAMERAS = ('PerspectiveCamera', 'TiltShiftCamera', 'VintageCamera')
# What the tilt-shift camera has that a perspective camera has not, left out where it is written as one (camera_lines).
TILT_ATTRIBUTES = ('lens_tilt', 'tilt_direction')


def uses_modo_lens(item, name):
    """Whether a MoonRay camera takes its lens from Modo's own camera channels."""
    if name not in MODO_LENS_CAMERAS:
        return False
    try:
        return bool(item.channel(CHANNEL_PREFIX + 'modo_lens').get())
    except (TypeError, ValueError, AttributeError, LookupError, RuntimeError):
        return False


@lru_cache(maxsize=1)
def catalog():
    return json.loads(Path(__file__).with_name('entity_catalog.json').read_text(encoding='utf-8'))


def classes(category=None):
    return sorted(name for name, entry in catalog().items() if category in (None, entry['category']))


def typed(value, spec):
    """Check one authored value against its attribute; return it in the form that is stored."""
    kind = spec['type']
    if kind == 'SceneObject*':
        if not isinstance(value, str) or not value.strip():
            raise ValueError('Expected the name of a MoonRay item')
        return value.strip()
    if kind in ('SceneObjectVector', 'SceneObjectIndexable'):
        names = value if isinstance(value, list) else [value]
        if not names or not all(isinstance(v, str) and v.strip() for v in names):
            raise ValueError('Expected the names of MoonRay items')
        return [v.strip() for v in names]
    if kind.endswith('Vector'):
        if not isinstance(value, list):
            raise ValueError('Expected a list')
        return [typed(v, dict(spec, type=kind[:-6])) for v in value]
    if kind == 'Bool':
        if type(value) is not bool:
            raise ValueError('Expected true or false')
        return value
    if kind == 'String':
        if not isinstance(value, str):
            raise ValueError('Expected text')
        return value
    if kind in SIZES:
        if not isinstance(value, list) or len(value) != SIZES[kind]:
            raise ValueError('Expected %d components' % SIZES[kind])
        return [typed(v, {'type': 'Float'}) for v in value]
    if kind not in ('Float', 'Double', 'Int', 'Long') or type(value) not in (float, int) or not math.isfinite(value):
        raise ValueError('Expected a finite ' + kind)
    if kind in ('Int', 'Long') and int(value) != value:
        raise ValueError('Expected a whole number')
    if 'enum' in spec and int(value) not in spec['enum'].values():
        raise ValueError('Unknown choice')
    return int(value) if kind in ('Int', 'Long') else float(value)


def validate(name, parameters):
    if name not in catalog():
        raise ValueError('Unknown MoonRay class: ' + str(name))
    if not isinstance(parameters, dict):
        raise ValueError('MoonRay item parameters must be an object')
    attributes = catalog()[name]['attributes']
    result = {}
    for key, value in parameters.items():
        if key not in attributes:
            raise ValueError('Unknown %s attribute: %s' % (name, key))
        result[key] = typed(value, attributes[key])
    return result


def starting(name):
    """What a newly added item of a class starts with: the values above, with a light's intensity as the MoonRay page
    of Modo's Preferences has it."""
    held = dict(STARTING.get(name, {}))
    # A display filter starts on the pictures it needs: the beauty, or the passes it is made for.
    held.update(FILTER_INPUTS.get(name, {}))
    if name in VIEWED_CAMERAS:
        held['near'] = CAMERA_NEAR
    if 'intensity' in held:
        try:
            from .preferences import Preferences
            held['intensity'] = max(0.0, float(Preferences().get('light_intensity')))
        except Exception:
            pass
    return held


def item_type(name):
    return TYPE_PREFIX + name


def display(name):
    """A class as the user sees it: dwEnvLight, for DreamWorks, as the kit names its other MoonRay things; the kit's own
    (dwOcean, dwBackplate) named as the others in the MoonRay tab (the user, 2026-12-09)."""
    if catalog().get(name, {}).get('source') == 'kit':
        return {'OceanPlaneGeometry': 'dwOcean', 'BackplateEnvironment': 'dwBackplate', 'FogVolume': 'dwFogVolume',
                'IceCloudVolume': 'dwIceCloud', 'IridescentCloudVolume': 'dwIridescentCloud'}.get(name, name)
    return 'dw' + name


# The classes written for this kit, proposed candidates for extending MoonRay and not DreamWorks' own (the user, 2026-12-19 and
# 2026-12-29: "should be made clear with the asterisk"): titled with one wherever the kit names the class. An item's own
# name has none: files are named by it.
PROPOSED = ('BackplateEnvironment', 'FogVolume', 'IceCloudVolume', 'IridescentCloudVolume', 'OceanPlaneGeometry', 'RainVolume',
            'TiltShiftCamera', 'VintageCamera', 'VintageFilter')


def titled(name):
    """A class as the kit's texts name it: *dwOcean, a proposed one, dwEnvLight, one of DreamWorks'."""
    return ('*' if name in PROPOSED else '') + display(name)


# The Source Overrides the kit's own items are part of, by the catalog's "override": the switch and its name in
# MoonRay Source Overrides.
OVERRIDES = {'ocean': ('ocean', 'Ocean nodes in MoonShine graphs'), 'backplate': ('backplate', 'Backplate environments'),
             'rainbow': ('rainbow', 'Rainbows in rain')}


def override_off(name):
    """Why an item of a class cannot be added, where the Source Override it is part of is off; None where it can."""
    held = OVERRIDES.get(catalog().get(name, {}).get('override'))
    if not held:
        return None
    from . import native
    if getattr(native, held[0])():
        return None
    return 'The %s is part of %s: turn it on in MoonRay Source Overrides first.' % (titled(name), held[1])


def rainbow_table():
    """The water drops' optics a rain volume scatters by (rainbow/mie_tables.cpp), shipped with the kit."""
    return (Path(__file__).resolve().parents[2] / 'assets' / 'rainbow_phase.bin').as_posix()


def ice_halo_table():
    """Randomly oriented hexagonal ice crystals' optics an ice cloud scatters by (rainbow/ice_halo_tables.cpp: the 22 and
    46 degree halos), in the rain table's format, its sizes the crystals' shapes; shipped with the kit."""
    return (Path(__file__).resolve().parents[2] / 'assets' / 'ice_halo_phase.bin').as_posix()


# dwFogVolume's Particles past water (the user, 2026-12-16: coloured haze and sunsets): each its own table
# (rainbow/mie_tables.cpp haze mode: its extinction and albedo per colour), shipped with the kit.
HAZES = {1: 'dust', 2: 'smoke', 3: 'salt', 4: 'sulfate'}


def haze_table(kind):
    """The table a haze of one kind (HAZES' names) scatters by, in the kit's assets."""
    return (Path(__file__).resolve().parents[2] / 'assets' / ('haze_%s_phase.bin' % kind)).as_posix()


def ice_halo_maps():
    """Oriented ice crystals' maps (rainbow/halo_maps.cpp: plates and columns settled level, for each sun height and
    wobble), shipped with the kit."""
    return (Path(__file__).resolve().parents[2] / 'assets' / 'ice_halo_maps.bin').as_posix()


def replaces_environment(scene):
    """Whether a MoonRay environment light is set to stand in for Modo's own environments: one that is on, and whose
    picture (where it names one) is a file there to read. One whose picture is missing or empty lit nothing and left the
    scene with no environment at all, in every engine, its reflections and refractions black, Modo's environment's
    intensity no help (a tester, 2026-12-15): Modo's environments are kept then, and the Render Log says why."""
    found = [e for e in checked(scene) if e['class'] == 'EnvLight' and e.get('parameters', {}).get('modo_replace_environment')
             and value(e, 'on')]
    standing = [e for e in found if _picture_there(value(e, 'texture'))]
    if found and not standing:
        try:
            from .environment_diagnosis import _say
            _say(('unread envlight',) + tuple(str(value(e, 'texture')) for e in found),
                 'Safeguard: %s set to replace Modo\'s environment, but its picture cannot be read (%s): Modo\'s environment is '
                 'kept in its place.' % (', '.join(str(e.get('name') or e.get('identity')) for e in found),
                                          ', '.join(str(value(e, 'texture')) for e in found)))
        except Exception:
            pass
    return bool(standing)


def _picture_there(texture):
    """Whether an environment light's picture can be read: none named (its colour alone), or a file that is there and
    not empty (a UDIM set's name, its first tile)."""
    if not texture:
        return True
    try:
        path = Path(str(texture))
        if '<UDIM>' in path.name:
            return any(path.parent.glob(path.name.replace('<UDIM>', '1???')))
        return path.is_file() and path.stat().st_size > 0
    except (OSError, ValueError):
        return False


def kept_environments(environments):
    """What a MoonRay environment light replacing Modo's leaves of the environments: the Render Settings camera
    background alone (background.apply's backdrop), which only the camera sees."""
    return [e for e in environments if e.get('backdrop')]


def hint_name(label):
    """A popup choice as Modo stores it: no spaces or punctuation."""
    import re
    return re.sub(r'[^A-Za-z0-9]+', '_', label).strip('_').lower() or 'choice'


def channels(name):
    """How each attribute of a class is held on its Modo item, in attribute order.

    Returns (attribute, channel name, kind, default, choices). kind is boolean, integer, float,
    color, xy, xyz or string; choices are (value, popup name) pairs for an integer shown as a
    popup. default is MoonRay's where the schema gives one, otherwise a neutral value, and an
    attribute still at its default is left out of the scene so MoonRay keeps its own.
    """
    result = []
    for key, spec in sorted(catalog()[name]['attributes'].items()):
        kind, default, choices = spec['type'], spec.get('default'), None
        if kind == 'Bool':
            plan, default = 'boolean', bool(default)
        elif kind in ('Int', 'Long'):
            plan, default = 'integer', int(default or 0)
            if 'enum' in spec:
                choices, used = [], set()
                for label, number in sorted(spec['enum'].items(), key=lambda entry: entry[1]):
                    internal = hint_name(label)
                    while internal in used:
                        internal += '_'
                    used.add(internal)
                    choices.append((int(number), internal))
                if default not in [number for number, _ in choices]:
                    default = choices[0][0]
        elif kind in ('Float', 'Double'):
            plan, default = 'float', float(default or 0)
        elif kind in VECTORS:
            plan, default = VECTORS[kind][0], [float(v) for v in (default or [0.0] * SIZES[kind])]
        else:
            # Text, file paths, the names of other MoonRay items, and lists typed as [a, b, c].
            plan, default = 'string', ''
        result.append((key, CHANNEL_PREFIX + key, plan, default, choices))
    return result


INTERFACES = {'DISPLAYFILTER': 'displayfilter', 'LIGHT': 'light', 'LIGHTFILTER': 'lightfilter', 'CAMERA': 'camera', 'GEOMETRY': 'geometry', 'VOLUME': 'volume',
              # What a display filter takes in: one of the render's outputs, or another display filter.
              'RENDEROUTPUT': 'renderoutput'}
# Lengths, angles and sizes cannot be negative; MoonRay's schema seldom says so itself.
NEVER_NEGATIVE = ('radius', 'width', 'height', 'distance', 'angular_extent', 'cone_angle', 'near', 'far', 'focal', 'spread')


def choice_labels(name, key):
    """(value, popup name, label) for an attribute with named values, in value order."""
    spec = catalog()[name]['attributes'][key]
    internal = dict(next(choices for k, _, _, _, choices in channels(name) if k == key))
    return [(number, internal[number], label if name=='VintageCamera' and key=='lens_model' else ' '.join(word.capitalize() for word in label.replace('_', ' ').split()))
            for label, number in sorted(spec['enum'].items(), key=lambda entry: entry[1])]


# Attributes nobody should have to type. Each is shown as a list to choose from, or not at all.
VDB_GRIDS = ('density_grid', 'emission_grid', 'velocity_grid', 'density_grid_name')
# Names MoonRay matches up between items: shown as the names already in use, with a way to add one.
LABELS = ('label', 'shadow_receiver_label')
# What cannot be chosen from anything in a Modo scene, or is given to MoonRay some other way:
# a camera inside a medium, a map shader by name, the parts of a mesh light, and shadow exclusion's own syntax.
UNSHOWN = ('medium_geometry', 'medium_material', 'map_shader', 'texture_map', 'parts', 'shadow_exclusion_mappings',
           # A rain volume's way of scattering where it shows no rainbow (the override off): MoonRay's own.
           'fallback_anisotropy',
           # A rain volume's iridescent cloud droplets, which dwIridescentCloud sets (cloud_as_rain).
           'edge_drop_radius', 'core_drop_radius', 'cloud_depth_file', 'core_depth',
           # A rain volume's oriented ice crystals, which dwIceCloud sets (ice_as_rain).
           'halo_maps', 'halo_plates', 'halo_columns', 'halo_wobble')
# Hidden for one class alone. dwFogVolume's Hide Droplets (the user, 2026-12-19: "for fogvolume we should remove hide
# droplets because turning it off turns off the haze/glory/etc effect"): a fog's glory, corona, fogbow and haze are its
# droplets' own light, so hiding them hid the effect too; it renders with them always (fog_as_rain). The channel stays,
# for scenes saved with it.
UNSHOWN_FOR = {'FogVolume': ('hide_drops',)}


# Image attributes chosen among Modo's images (Clips), a file chosen being loaded there too.
CLIP_IMAGES = {('BackplateEnvironment', 'hdri'), ('BackplateEnvironment', 'plate')}


def presentation(name, key):
    """How an attribute is shown in its item's properties, so that none is a box to type in.

    'choice' named values; 'pick' one other item; 'list' several other items; 'ramp' one of the three
    lists of a ramp, which the ramp editor edits together; 'file' a file chosen in a dialog; 'grid' a
    grid of the item's VDB file; 'label' a name shared between items; 'material' a material of the scene;
    'uv' a UV map of the scene; 'hidden' not shown; 'channel' the item's own channel, which is a number,
    a colour or a switch.
    """
    spec = catalog()[name]['attributes'][key]
    kind = spec['type']
    if key in UNSHOWN or key in UNSHOWN_FOR.get(name, ()):
        return 'hidden'
    if any(key in ramp[1:] for ramp in RAMPS.get(name, [])):
        return 'ramp'
    if 'enum' in spec and kind in ('Int', 'Long'):
        return 'choice'
    category = reference_category(spec)
    if category:
        return 'pick' if kind == 'SceneObject*' else 'list'
    if kind.startswith('SceneObject') or kind.endswith('Vector'):
        return 'hidden'
    if kind == 'String':
        # The Backplate's photo and HDRI: one of Modo's loaded images, or a file loaded into Modo's images as it is
        # chosen ('clip').
        if (name, key) in CLIP_IMAGES:
            return 'clip'
        # MoonRay marks most of its file attributes as such, but not all.
        if spec.get('filename') or key.endswith(('_image', '_map', '_file_name')):
            return 'file'
        if key in VDB_GRIDS:
            return 'grid'
        if key in LABELS:
            return 'label'
        if key == 'modo_material':
            return 'material'
        if key == 'uv_attribute':
            return 'uv'
        return 'hidden'
    return 'channel'


def vdb_pattern(path):
    """A VDB file that is one of a numbered sequence (its siblings differ only in the number before .vdb) as the
    sequence's name, a run of # for the frame (one # where the numbers are not padded, as EmberGen writes them);
    the file itself otherwise."""
    import re
    source = Path(path)
    found = re.match(r'^(.*?)(\d+)(\D*)$', source.stem)
    if not found:
        return str(path)
    head, number, tail = found.groups()
    padded = len(number) > 1 and number.startswith('0')
    shape = re.compile('^' + re.escape(head) + r'(\d+)' + re.escape(tail + source.suffix) + '$', re.IGNORECASE)
    try:
        others = [held.name for held in source.parent.iterdir() if held.name != source.name and shape.match(held.name)]
    except OSError:
        return str(path)
    if not others:
        return str(path)
    return str(source.with_name(head + '#' * (len(number) if padded else 1) + tail + source.suffix))


def vdb_grids(path):
    """The names of the grids in an OpenVDB file, read from its header; none if it cannot be read. A sequence's (a #
    in its name) from its first file."""
    import struct
    if '#' in Path(path).name:
        frames = vdb_sequence(path)
        if not frames:
            return []
        from .extra_geometry import asset_frame
        path = asset_frame(path, frames[0])
    try:
        with open(path, 'rb') as stream:
            def number(code):
                size = struct.calcsize(code)
                return struct.unpack(code, stream.read(size))[0]

            def text():
                return stream.read(number('<I')).decode('utf-8', 'replace')
            if stream.read(8) != b' BDV\x00\x00\x00\x00':
                return []
            version = number('<I')
            if version >= 211:
                stream.read(8)                      # the library's version
            offsets = bool(number('<B')) if version >= 212 else False
            if 220 <= version < 222:
                stream.read(1)                      # compression, held per file in these versions
            stream.read(36)                         # the file's identifier
            for _ in range(number('<I')):           # the file's own notes: name, type, value
                text(); text(); stream.read(number('<I'))
            names = []
            for _ in range(min(number('<i'), 256)):
                name = text()
                text()                              # the grid's type
                if version >= 216:
                    text()                          # the grid it is an instance of
                stream.read(16)
                end = number('<q')
                # Two grids of one name are told apart by a suffix after a separator.
                names.append(name.split('\x1e')[0])
                if not offsets:
                    break
                stream.seek(end)
            return [n for i, n in enumerate(names) if n and n not in names[:i]]
    except (OSError, struct.error, ValueError, UnicodeError):
        return []


def reference_category(spec):
    """The kind of MoonRay item an attribute names, if it names one at all."""
    if not spec['type'].startswith('SceneObject'):
        return None
    key = spec['name']
    # Some attributes do not declare what they point at; their names do.
    named = ('lightfilter' if key == 'light_filters' else 'camera' if key.endswith('camera') or key == 'projector'
             else 'volume' if key.endswith('volume') else None)
    return INTERFACES.get(spec.get('interface')) or named


def limits(name, key):
    """The lowest and the highest a number may be, None where there is no such limit. The ranges in MoonRay's schema are
    slider ranges, not limits, so only a floor of zero is taken from them or from what the attribute measures. The
    vintage camera's and filter's are limits: MoonRay ended at an f-number outside its camera's ("VintageCamera requires
    f/1.4 to f/16", the user, 2026-12-24)."""
    entry = catalog()[name]
    spec = entry['attributes'][key]
    if spec['type'] not in ('Float', 'Double') or key == 'offset_radius':
        return None, None
    if entry.get('source', '').startswith('vintage/') and ('min' in spec or 'max' in spec):
        return spec.get('min'), spec.get('max')
    measured = any(key == word or key.endswith('_' + word) for word in NEVER_NEGATIVE)
    return 0.0 if measured or spec.get('min') == 0 else None, None


def parse_list(text, kind):
    """A list typed into a text field: [1, 2, 3] as before, or just 1 2 3; colours and vectors
    as 1 0 0; 0 1 0 or as numbers in a row."""
    import re
    text = text.strip()
    if text.startswith('['):
        return json.loads(text)
    element = kind[:-6]
    if element == 'String':
        return [part.strip() for part in text.split(',') if part.strip()]
    if element == 'Bool':
        words = [w.lower() for w in re.split(r'[\s,;]+', text) if w]
        if not all(w in ('true', 'false', '1', '0', 'on', 'off') for w in words):
            raise ValueError('expected on or off values')
        return [w in ('true', '1', 'on') for w in words]
    def numbers(part):
        return [float(w) for w in re.split(r'[\s,]+', part.strip()) if w]
    if element in SIZES:
        size = SIZES[element]
        if ';' in text:
            return [numbers(part) for part in text.split(';') if part.strip()]
        flat = numbers(text)
        if len(flat) % size:
            raise ValueError('expected %d numbers for each entry' % size)
        return [flat[i:i + size] for i in range(0, len(flat), size)]
    values = numbers(text.replace(';', ' '))
    return [int(v) for v in values] if element in ('Int', 'Long') and all(v == int(v) for v in values) else values


def from_channels(name, read, said=None):
    """The attributes the user has changed, from read(channel name) for each of the item's channels. said: a list told of
    each number that was above or below what its attribute takes (limits), and is brought within it."""
    attributes = catalog()[name]['attributes']
    parameters = {}
    for key, channel, plan, default, choices in channels(name):
        spec = attributes[key]
        if plan in ('color', 'xy', 'xyz'):
            value = [float(read(channel + suffix)) for suffix in VECTORS[spec['type']][1:]]
            changed = any(abs(a - b) > 1e-9 for a, b in zip(value, default))
        elif plan == 'string':
            text = str(read(channel) or '').strip()
            changed = bool(text)
            if not changed:
                continue
            if spec['type'] in ('String', 'SceneObject*'):
                value = text
            elif spec['type'].startswith('SceneObject'):
                value = [part.strip() for part in text.split(',') if part.strip()]
            else:
                try:
                    value = parse_list(text, spec['type'])
                except ValueError as exc:
                    raise ValueError('%s must be a list such as 1 2 3 (%s)' % (key, exc))
        else:
            value = read(channel)
            low, high = limits(name, key)
            if low is not None or high is not None:
                # The form keeps such numbers within their limits; one set some other way is brought back.
                given = float(value)
                value = given if low is None else max(given, low)
                value = value if high is None else min(value, high)
                if said is not None and high is not None and abs(value - given) > 1e-4:
                    said.append('%s is %g, outside %g to %g: %g is used' % (spec.get('label', key), given, low, high, value))
            if choices and isinstance(value, str):
                # Modo hands a popup back by name.
                value = {internal: number for number, internal in choices}.get(value, default)
            value = bool(value) if plan == 'boolean' else int(value) if plan == 'integer' else float(value)
            changed = value != default if plan != 'float' else abs(value - default) > 1e-9
        if changed:
            parameters[key] = value
    return validate(name, parameters)


def is_entity(item):
    from . import properties
    return bool(properties.read(item).get(CLASS_KEY))


def collect(scene, warnings):
    """Read every MoonRay item in the Modo scene that is set to render."""
    from . import properties
    from .host import render_visible, world_matrix
    result = []
    # Each class has an item type whose channels are its attributes; a camera class, a package on Modo's camera.
    for name in classes():
        for item in items_of(scene, name):
            try:
                if name == 'MeshLight' and prototype_light(item):
                    # Read as a Modo Mesh Light, by its Prototype (host.snapshot).
                    continue
                if render_visible(item):
                    from . import primitive_attributes
                    said = []
                    held = {'identity': item.id, 'name': item.name, 'class': name, 'matrix': world_matrix(item),
                            'parameters': from_channels(name, lambda channel: item.channel(channel).get(), said),
                            'attributes': primitive_attributes.read(item)}
                    warnings.extend('%s: %s.' % (item.name, what) for what in said)
                    if uses_modo_lens(item, name):
                        # Its lens as the Modo camera's own properties have it, read as a Modo camera is rendered, and
                        # its shutter as the scene's (host.snapshot gives the scene this camera's Blur Length and Offset).
                        from .camera_convert import lens
                        own = {key: held_value for key, held_value in held['parameters'].items() if key not in ('mb_shutter_open', 'mb_shutter_close')}
                        taken = lens(item, name)
                        # A bokeh image is the MoonRay camera's own, which Modo has nothing like: chosen, the bokeh is
                        # its shape, whatever Modo's Iris Blades say (which turned the bokeh on only from three, and
                        # left the image unused below that).
                        if own.get('bokeh_image') and 'bokeh' in taken:
                            taken['bokeh'] = True
                        held['parameters'] = validate(name, dict(own, **taken))
                    drawn = name
                    if name in NATIVE_LIGHTS and item.type == NATIVE_LIGHTS[name]:
                        # A MoonRay light made a Modo light: its size, and for the kinds in MODO_LOOK its strength,
                        # colour and Visible to Camera, as the Modo light's own controls have them (modo_light_values).
                        # An area light's Shape picks Rect or Disk, as Modo draws it (the user, 2026-12-05).
                        drawn = area_class(name, item)
                        if drawn != name:
                            attributes = catalog()[drawn]['attributes']
                            held['class'] = drawn
                            held['parameters'] = {k: v for k, v in held['parameters'].items() if k in attributes}
                        physical = None
                        if drawn == 'DistantLight':
                            from .sun import physical as physical_sun, matrix as sun_matrix
                            physical = physical_sun(item)
                            if physical is not None:
                                # A sun placed by date and time stands where Modo puts it, its colour and strength Modo's.
                                held['matrix'] = sun_matrix(item)
                        taken = modo_light_values(drawn, modo_light_reader(item), physical)
                        held['parameters'] = validate(drawn, dict(held['parameters'], **taken))
                    # An uneven scale from a parent, or the scale tool's just put into the light's size.
                    scaled = SCALED_UNEVENLY.pop(item.id, None) or round_light(drawn, held['matrix']) is not held['matrix']
                    if scaled and round_note(item.name, drawn) not in warnings:
                        warnings.append(round_note(item.name, drawn))
                    # Maps wired into its values, as a MoonRay scene brought in had them (block binds them).
                    bindings = properties.read(item).get('map_bindings')
                    if bindings:
                        held['bindings'] = bindings
                    result.append(held)
            except (ValueError, LookupError, RuntimeError, AttributeError, TypeError) as exc:
                warnings.append('MoonRay item %s: %s.' % (getattr(item, 'name', '?'), exc))
    # The first, generic item kept its class and values in a tag; plain locators may carry one too.
    items = []
    for kind in (ITEM_TYPE, 'locator'):
        try:
            items += list(scene.items(kind, superType=False))
        except (LookupError, RuntimeError, TypeError):
            pass
    for item in items:
        try:
            settings = properties.read(item)
            name = settings.get(CLASS_KEY)
            if not name or not render_visible(item):
                continue
            result.append({'identity': item.id, 'name': item.name, 'class': name, 'matrix': world_matrix(item),
                           'parameters': validate(name, settings.get(PARAMETERS_KEY, {}))})
        except (ValueError, LookupError, RuntimeError) as exc:
            warnings.append('MoonRay item %s: %s.' % (getattr(item, 'name', '?'), exc))
    return completed_filters([located(entity, getattr(scene, 'filename', None), warnings) for entity in result], warnings)


def located(entity, scene_filename, warnings):
    """An item's files where they are on this machine. A scene brought from another machine names them where they
    were there (a light's texture under the author's own folders, which Modo's packaging does not gather): one moved
    along with the scene is found next to it, as images are (textures.resolve_scene_source), and one that is nowhere
    is left out, said, as a material's missing texture is, rather than handed to MoonRay, which draws a light whose
    texture it cannot open in its colour for a missing texture, pink."""
    from .textures import resolve_scene_source, source_tiles
    attributes = catalog()[entity['class']]['attributes']
    parameters = dict(entity['parameters'])
    for key, held in entity['parameters'].items():
        if not attributes.get(key, {}).get('filename') or not isinstance(held, str) or not held.strip():
            continue
        try:
            path, _ = resolve_scene_source(held, scene_filename)
            found = bool(source_tiles(path))
        except (OSError, ValueError):
            path, found = held, False
        if found:
            parameters[key] = str(path).replace('\\', '/') if str(path) != held else held
        else:
            del parameters[key]
            note = 'File not found, %s rendered without it: %s' % (entity['name'], held)
            if note not in warnings:
                warnings.append(note)
    return dict(entity, parameters=parameters) if parameters != entity['parameters'] else entity


def value(entity, key):
    """An attribute as authored, or MoonRay's default when it was left alone."""
    if key == 'focal' and entity['class'] == 'VintageCamera':
        return vintage_prime(value(entity, 'lens_model'))[1]
    if key in entity['parameters']:
        return entity['parameters'][key]
    return catalog()[entity['class']]['attributes'].get(key, {}).get('default')


def texture_transform(entity):
    """A MoonRay light's texture settings beside its picture, MoonRay's defaults where left alone: rotation (degrees),
    translation and coverage (u, v), repeats and mirroring in u and v, and the border colour (white)."""
    def pair(key, default):
        held = value(entity, key)
        try:
            return [float(held[0]), float(held[1])]
        except (TypeError, ValueError, IndexError):
            return list(default)
    border = value(entity, 'texture_border_color')
    try:
        border = [float(c) for c in border][:3]
    except (TypeError, ValueError):
        border = [1.0, 1.0, 1.0]
    return {'rotation': float(value(entity, 'texture_rotation') or 0.0), 'translation': pair('texture_translation', (0.0, 0.0)),
            'coverage': pair('texture_coverage', (1.0, 1.0)), 'reps_u': float(value(entity, 'texture_reps_u') or 1.0),
            'reps_v': float(value(entity, 'texture_reps_v') or 1.0), 'mirror_u': bool(value(entity, 'texture_mirror_u')),
            'mirror_v': bool(value(entity, 'texture_mirror_v')), 'border': border if len(border) == 3 else [1.0, 1.0, 1.0]}


PICTURE_CORRECTIONS = ('gamma', 'contrast', 'saturation', 'gain', 'offset', 'temperature')


def picture_corrections(entity):
    """A light's colour corrections of its picture, as authored or MoonRay's defaults: {name: [r, g, b]}."""
    found = {}
    attributes = catalog()[entity['class']]['attributes']
    for key in PICTURE_CORRECTIONS:
        if key not in attributes:
            continue
        held = value(entity, key)
        try:
            found[key] = [float(v) for v in held][:3] if isinstance(held, (list, tuple)) else [float(held)] * 3
        except (TypeError, ValueError):
            continue
    return found


def checked(scene):
    """The scene's entities, validated again: a snapshot may come from a file or another version. A light's own Presence
    Shadows is not written while Automatic Presence Shadows decides them (presence_shadows)."""
    from .presence_shadows import automatic
    decided = automatic()
    result = []
    for entity in scene.get('entities', []):
        parameters = validate(entity['class'], entity.get('parameters', {}))
        if decided and catalog()[entity['class']].get('category') == 'light':
            parameters = {key: value for key, value in parameters.items() if key != 'presence_shadows'}
        if entity['class'] == 'VdbGeometry':
            parameters = resolve_vdb(parameters, scene)
            if parameters is None:  # a sequence's file, outside its frames, not held
                continue
            # A file that is not there (left out where it is read, located, which says so: "File not found"): the shape
            # left out with it. MoonRay draws nothing for it; XPU2 refused the whole scene and gave it to XPU (a report,
            # 2026-12-07).
            model = parameters.get('model') or ''
            from .textures import source_tiles
            if not model or not source_tiles(str(model)):
                continue
        result.append(dict(entity, parameters=parameters))
    return result


# ---- VDB sequences and blackbody fire ------------------------------------------------------------

def vdb_sequence(pattern):
    """The frames a VDB sequence has on disk (a run of # in its file name for the frame), in order; none for one file."""
    import re
    path = Path(pattern)
    if '#' not in path.name:
        return []
    found = re.match(r'^(.*?)(#+)(.*)$', path.name)
    head, width, tail = found.group(1), len(found.group(2)), found.group(3)
    digits = r'(\d{%d,})' % width if width > 1 else r'(\d+)'
    shape = re.compile('^' + re.escape(head) + digits + re.escape(tail) + '$', re.IGNORECASE)
    frames = []
    try:
        for held in path.parent.iterdir():
            matched = shape.match(held.name)
            if matched:
                frames.append(int(matched.group(1)))
    except OSError:
        return []
    return sorted(set(frames))


def vdb_frame_file(pattern, frame, hold):
    """A VDB sequence's file at a frame; outside its frames its first or last where held, else None."""
    from .extra_geometry import asset_frame
    if '#' not in Path(pattern).name:
        return pattern
    wanted = asset_frame(pattern, frame)
    if Path(wanted).is_file():
        return wanted
    frames = vdb_sequence(pattern)
    if not frames:
        return wanted  # said missing where it is read
    if frames[0] <= frame <= frames[-1]:
        # A gap in the sequence: the frame before it.
        return asset_frame(pattern, max(f for f in frames if f <= frame))
    if not hold:
        return None
    return asset_frame(pattern, frames[0] if frame < frames[0] else frames[-1])


# Blackbody copies made this session, by what they were made from.
_BLACKBODY = {}


def vdb_blackbody(path, grid, kelvin):
    """The VDB file with "modo_blackbody" added: its float grid's temperatures as the colours a hot body glows
    (native-port/modo_vdb_grid.cpp --blackbody), in the working space. Made once for a file as it stands and kept."""
    import hashlib
    import subprocess
    from . import native
    from .cache_folder import root as cache_root
    from .working_space import enabled, TO_AP1
    source = Path(path)
    stat = source.stat()
    matrix = [v for row in TO_AP1 for v in row] if enabled() else None
    key = repr((str(source.resolve()), stat.st_size, stat.st_mtime_ns, grid, round(float(kelvin), 3), matrix, 'blackbody-v1'))
    if key in _BLACKBODY and Path(_BLACKBODY[key]).is_file():
        return _BLACKBODY[key]
    target = cache_root() / 'VDB' / (hashlib.sha256(key.encode()).hexdigest()[:32] + '.vdb')
    if not target.is_file() or not target.stat().st_size:
        tool = Path(native.default_runtime()) / 'modo_vdb_grid.exe'
        if not tool.is_file():
            raise OSError('this runtime has no VDB tool for blackbody colours (modo_vdb_grid.exe)')
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.with_suffix('.part')
        command = [str(tool), '--blackbody', str(source), grid, repr(float(kelvin)), str(staged)] + ([repr(v) for v in matrix] if matrix else [])
        done = subprocess.run(command, env=native.environment(native.default_runtime()), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), timeout=600)
        if done.returncode or not staged.is_file():
            raise ValueError(done.stdout.decode(errors='replace').strip()[-300:] or 'the blackbody colours could not be made')
        staged.replace(target)
    _BLACKBODY[key] = str(target)
    return str(target)


def vdb_sequenced(parameters):
    """Whether a VDB shape reads a sequence of files, one a frame: MoonRay's own static unticked (its geometry changes
    between frames), or a file named with # for the frame; with VDB sequences switched on (native.vdb_sequences)."""
    from .native import vdb_sequences
    if not vdb_sequences():
        return False
    static = parameters.get('static', True)
    return (static is not None and not bool(static)) or '#' in Path(str(parameters.get('model') or '')).name


def resolve_vdb(parameters, scene):
    """A VDB shape's file as the frame and its fire need it: with static unticked (vdb_sequenced), the numbered file for
    the scene's frame (and its frame offset), none outside its frames unless held; with blackbody colour
    (native.vdb_blackbody), a copy of the file whose added "modo_blackbody" grid is the emission grid's temperatures in
    colour. The kit's own settings go no further; MoonRay, XPU2 and MoonLightIPR read what this gives."""
    model = parameters.get('model') or ''
    if not model:
        return parameters
    resolved = dict(parameters)
    if vdb_sequenced(parameters):
        # The numbered files beside the one chosen (a name with # is a sequence as it is).
        if '#' not in Path(model).name:
            model = vdb_pattern(model)
        frame = int(scene.get('frame', 0) or 0) + int(parameters.get('modo_frame_offset', 0) or 0)
        found = vdb_frame_file(model, frame, bool(parameters.get('modo_sequence_hold', False)))
        if found is None:
            return None
        # The frame's own file is what MoonRay reads: to it the shape is static, as it is to XPU2, which refuses static
        # unticked and gave the scene to XPU (a tester's report: the sequence fell back, a static file did not).
        resolved.pop('static', None)
    else:
        found = model
    resolved['model'] = found
    grid = parameters.get('emission_grid') or ''
    if grid and parameters.get('modo_blackbody') and Path(found).is_file():
        from .native import vdb_blackbody as switched_on
        if switched_on():
            try:
                resolved['model'] = vdb_blackbody(found, grid, parameters.get('modo_blackbody_kelvin', 3000.0) or 3000.0)
                resolved['emission_grid'] = 'modo_blackbody'
            except (OSError, ValueError) as problem:
                print('MoonRay: blackbody colours for %s were not made (%s); its fire glows grey' % (Path(found).name, problem))
    return resolved


# ---- Ramps -------------------------------------------------------------------------------------

# The attributes that together make one ramp, per class: (label, positions, values, interpolations).
# MoonRay holds each ramp as three lists of equal length.
RAMPS = {'ColorRampLightFilter': [('Colour ramp', 'distances', 'colors', 'interpolation_types')],
         'RodLightFilter': [('Falloff ramp', 'ramp_in_distances', 'ramp_out_distances', 'ramp_interpolation_types')],
         'VdbLightFilter': [('Density remap', 'density_remap_inputs', 'density_remap_outputs', 'density_remap_interpolation_types')],
         'BaseVolume': [('Attenuation ramp', 'attenuation_distances', 'attenuation_colors', 'attenuation_interpolations'),
                        ('Density ramp', 'density_distances', 'densities', 'density_interpolations'),
                        ('Diffuse ramp', 'diffuse_distances', 'diffuse_colors', 'diffuse_interpolations')]}
INTERPOLATIONS = ('None', 'Linear', 'Exponential Up', 'Exponential Down', 'Smooth', 'Catmull-Rom', 'Monotone Cubic')


def ramp_eval(positions, values, interpolations, x):
    """A ramp at x, by MoonRay's rules: the span's interpolation is that of its left stop, and
    outside the stops the end values hold. Values are numbers or lists of them. The two cubic
    modes are both drawn as a Catmull-Rom curve through the stops."""
    order = sorted(range(len(positions)), key=lambda i: positions[i])
    stops = [positions[i] for i in order]
    listed = isinstance(values[0], (list, tuple))
    held = [list(values[i]) if listed else [values[i]] for i in order]
    modes = [interpolations[i] for i in order]
    def out(value):
        return value if listed else value[0]
    if x <= stops[0]:
        return out(held[0])
    if x >= stops[-1]:
        return out(held[-1])
    left = max(i for i in range(len(stops)) if stops[i] <= x)
    span = stops[left + 1] - stops[left]
    if span <= 0:
        return out(held[left])
    u = (x - stops[left]) / span
    mode = modes[left]
    if mode >= 5:
        before, after = held[max(left - 1, 0)], held[min(left + 2, len(held) - 1)]
        a, b = held[left], held[left + 1]
        return out([.5 * ((2 * b0) + (-a0 + c0) * u + (2 * a0 - 5 * b0 + 4 * c0 - d0) * u * u + (-a0 + 3 * b0 - 3 * c0 + d0) * u ** 3)
                    for a0, b0, c0, d0 in zip(before, a, b, after)])
    weight = (0.0 if mode == 0 else u if mode == 1 else u * u if mode == 2 else 1 - (1 - u) ** 2 if mode == 3
              else math.sin(u * math.pi / 2))
    return out([a + weight * (b - a) for a, b in zip(held[left], held[left + 1])])


def ramp_lists(entity, positions, values, interpolations, fallback):
    """One ramp's three lists as authored; MoonRay's fallback when they are missing or do not match."""
    lists = [entity['parameters'].get(key) for key in (positions, values, interpolations)]
    if not all(lists) or len({len(v) for v in lists}) != 1:
        return fallback
    return lists


# ---- Light filters -----------------------------------------------------------------------------

def inverse_rows(matrix):
    """Rows that take a world point into an item's own space: three of (x, y, z, offset)."""
    from .coordinates import inverse
    inv = inverse(matrix)
    return [[inv[0 * 4 + i], inv[1 * 4 + i], inv[2 * 4 + i], inv[12 + i]] for i in range(3)]


def filter_records(entities, names, owner, warnings, within=()):
    """The light filters named on a light, as MoonLightIPR applies them: an intensity scale, a
    decay over distance, or a colour ramp. The kinds it cannot apply are named in warnings. within holds the Combine
    filters this list is inside, so that one holding itself is not followed round."""
    from .working_space import color as working_color
    records = []
    if isinstance(names, str):
        names = [part.strip() for part in names.split(',') if part.strip()]
    for name in names or ():
        found = [e for e in entities if name in (e['name'], e['identity']) and catalog()[e['class']]['category'] == 'lightfilter']
        if len(found) != 1:
            warnings.append('%s names light filter %s, which is %s.' % (owner, name, 'missing' if not found else 'the name of several items'))
            continue
        entity = found[0]
        kind = entity['class']
        if not value(entity, 'on'):
            continue
        if kind == 'CombineLightFilter':
            # The filters it holds, joined by its mode: multiplied, the least, the most, added or the first less the rest.
            if entity['identity'] in within:
                warnings.append('%s holds itself; MoonLightIPR leaves it out.' % entity['name'])
                continue
            held = entity['parameters'].get('light_filters') or []
            records.append({'kind': 'combine', 'mode': int(value(entity, 'mode')),
                            'children': filter_records(entities, held, owner, warnings, tuple(within) + (entity['identity'],))})
        elif kind == 'IntensityLightFilter':
            scale = [c * float(value(entity, 'intensity')) * 2 ** float(value(entity, 'exposure')) for c in working_color(value(entity, 'color'))]
            if value(entity, 'invert'):
                scale = [1 / c if c else c for c in scale]
            if value(entity, 'light_path_selection'):
                warnings.append('MoonLightIPR applies %s to every light path.' % entity['name'])
            records.append({'kind': 'intensity', 'scale': scale})
        elif kind == 'DecayLightFilter':
            records.append({'kind': 'decay', 'near': bool(value(entity, 'falloff_near')), 'far': bool(value(entity, 'falloff_far')),
                            'distances': [float(value(entity, key)) for key in ('near_start', 'near_end', 'far_start', 'far_end')]})
        elif kind == 'ColorRampLightFilter':
            begin, end = float(value(entity, 'begin_distance')), float(value(entity, 'end_distance'))
            if begin >= end:
                begin, end = 0.0, 1.0
            stops, colors, modes = ramp_lists(entity, 'distances', 'colors', 'interpolation_types', [[0.0, 1.0], [[1, 1, 1], [0, 0, 0]], [1, 1]])
            records.append({'kind': 'ramp', 'directional': value(entity, 'mode') == 1, 'mirror': value(entity, 'wrap_mode') == 1,
                            'rows': inverse_rows(entity.get('matrix', IDENTITY)) if value(entity, 'use_xform') else None,
                            'begin': begin, 'end': end, 'intensity': float(value(entity, 'intensity')),
                            'density': min(1.0, max(0.0, float(value(entity, 'density')))),
                            'positions': stops, 'colors': colors, 'interpolations': modes})
        elif kind == 'RodLightFilter':
            records.append(rod_record(entity.get('matrix', IDENTITY), *(float(value(entity, key)) for key in ('width', 'height', 'depth', 'radius', 'edge')),
                                      [c * float(value(entity, 'intensity')) for c in working_color(value(entity, 'color'))],
                                      float(value(entity, 'density')), bool(value(entity, 'invert')),
                                      ramp_lists(entity, 'ramp_in_distances', 'ramp_out_distances', 'ramp_interpolation_types', None)))
        elif kind == 'BarnDoorLightFilter':
            if int(value(entity, 'pre_barn_mode')) != 2:
                warnings.append('MoonLightIPR leaves out what %s does to light before it reaches the doors.' % entity['name'])
            records.append(barn_record(None if value(entity, 'use_light_xform') else entity.get('matrix', IDENTITY),
                                       {side: float(value(entity, 'size_' + side)) for side in ('left', 'bottom', 'right', 'top')},
                                       float(value(entity, 'projector_width')), float(value(entity, 'projector_height')),
                                       float(value(entity, 'radius')), float(value(entity, 'edge')),
                                       {side: float(value(entity, 'edge_scale_' + side)) for side in ('left', 'bottom', 'right', 'top')},
                                       float(value(entity, 'projector_focal_distance')), float(value(entity, 'rotation')),
                                       working_color(value(entity, 'color')), float(value(entity, 'density')), bool(value(entity, 'invert')),
                                       int(value(entity, 'projector_type')) == 1, int(value(entity, 'mode')) == 1))
        elif kind == 'VdbLightFilter':
            if not value(entity, 'vdb_map'):
                continue
            # What its densities are remapped to: MoonRay's ramp, stretched to the ranges given where that is asked.
            remap = ramp_lists(entity, 'density_remap_inputs', 'density_remap_outputs', 'density_remap_interpolation_types', None)
            if remap is not None and value(entity, 'density_rescale_enable'):
                low, high = float(value(entity, 'density_remap_input_min')), float(value(entity, 'density_remap_input_max'))
                out_low, out_high = float(value(entity, 'density_remap_output_min')), float(value(entity, 'density_remap_output_max'))
                if low >= high:
                    low, high = 0.0, 1.0
                if out_low >= out_high:
                    out_low, out_high = 0.0, 1.0
                remap = [[v * (high - low) + low for v in remap[0]], [v * (out_high - out_low) + out_low for v in remap[1]], remap[2]]
            records.append({'kind': 'vdb', 'file': str(value(entity, 'vdb_map')), 'grid': str(value(entity, 'density_grid_name') or ''), 'matrix': entity.get('matrix', IDENTITY),
                            'tint': working_color(value(entity, 'color_tint')), 'invert': bool(value(entity, 'invert_density')), 'remap': remap,
                            'blur': max(0.0, float(value(entity, 'blur_value'))), 'round': int(value(entity, 'blur_type')) == 1})
        elif kind == 'CookieLightFilter_v2':
            if not value(entity, 'texture'):
                continue
            # Thrown from its own place, or from a camera item's: that camera's place, focal length and film.
            placed, focal, film, aspect, flat = (entity.get('matrix', IDENTITY), float(value(entity, 'projector_focal')), float(value(entity, 'projector_film_width_aperture')),
                                                 float(value(entity, 'projector_pixel_aspect_ratio')), int(value(entity, 'projector_type')) == 1)
            named = entity['parameters'].get('projector')
            if named:
                cameras = [e for e in entities if named in (e['name'], e['identity']) and e['class'] in PERSPECTIVE_CAMERAS + ('OrthographicCamera',)]
                if len(cameras) != 1:
                    warnings.append('MoonLightIPR does not apply %s: its projector %s is not one perspective or orthographic camera item (%s on %s).' % (kind, named, entity['name'], owner))
                    continue
                camera = cameras[0]
                placed, flat = camera.get('matrix', IDENTITY), camera['class'] == 'OrthographicCamera'
                film = float(value(camera, 'film_width_aperture'))
                if not flat:
                    focal = float(value(camera, 'focal'))
                aspect = float(value(camera, 'pixel_aspect_ratio') or 1.0)
            records.append(cookie_record(placed, str(value(entity, 'texture')), focal, film, aspect,
                                         float(value(entity, 'density')), bool(value(entity, 'invert')), int(value(entity, 'outside_projection')), flat,
                                         [float(value(entity, key)) for key in ('blur_near_distance', 'blur_midpoint', 'blur_far_distance', 'blur_near_value', 'blur_mid_value', 'blur_far_value')],
                                         int(value(entity, 'blur_type')) == 1))
        else:
            warnings.append('MoonLightIPR does not apply %s (%s on %s).' % (kind, entity['name'], owner))
    return records


def rod_record(matrix, width, height, depth, radius, edge, color, density, invert, fade=None):
    """MoonRay's RodLightFilter: a box with rounded corners, in whose own space a point's distance from it is taken."""
    return {'kind': 'rod', 'rows': inverse_rows(matrix), 'corner': [abs(width) / 2, abs(height) / 2, abs(depth) / 2], 'radius': radius, 'edge': max(0.0, edge),
            'color': [float(c) for c in color], 'density': min(1.0, max(0.0, density)), 'invert': invert, 'fade': fade}


# MoonRay turns a barn door half way round its x axis, as it does its lights: the doors then face the way the light shines.
TURNED = [1.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0, 0.0, -1.0, 0.0, 0.0, 0.0, 0.0, 1.0]


def barn_record(matrix, sizes, width, height, radius, edge, edge_scales, focal, rotation, color, density, invert, orthographic, physical):
    """MoonRay's BarnDoorLightFilter: an opening with rounded corners in front of a projector. matrix is the filter's
    own place, or None where it goes with the light, whose place is then put in when the light is packed."""
    wide, high = max(width, 1e-5) + sizes['left'] + sizes['right'], max(height, 1e-5) + sizes['bottom'] + sizes['top']
    least = min(wide, high)
    corner, soft = radius * least / 2, edge * least
    centre = [(sizes['right'] - sizes['left']) / 2, (sizes['top'] - sizes['bottom']) / 2]
    half = [(wide - 2 * corner) / 2, (high - 2 * corner) / 2]
    return {'kind': 'barn', 'matrix': matrix, 'low': [centre[0] - half[0], centre[1] - half[1]], 'high': [centre[0] + half[0], centre[1] + half[1]],
            'radius': corner, 'edges': [1 / max(1e-9, corner + soft * edge_scales[side]) for side in ('left', 'bottom', 'right', 'top')],
            'focal': max(focal, .1), 'rotation': rotation, 'color': [float(c) for c in color], 'density': min(1.0, max(0.0, density)),
            'invert': invert, 'orthographic': orthographic, 'physical': physical}


def barn_rows(record, light_matrix):
    """Rows that take a point of the scene into a barn door's projector space, which looks along +z."""
    import math
    from .coordinates import inverse
    placed = record['matrix']
    if placed is None:
        # With the light: where the light stands and the way it faces, without its size.
        placed = list(light_matrix)
        for axis in range(3):
            length = math.sqrt(sum(v * v for v in placed[axis * 4:axis * 4 + 3])) or 1.0
            placed[axis * 4:axis * 4 + 3] = [v / length for v in placed[axis * 4:axis * 4 + 3]]
    # The half turn first, then the place; and the doors' own turn about the way they face, before either.
    angle = math.radians(record['rotation'])
    twist = [math.cos(angle), math.sin(angle), 0.0, 0.0, -math.sin(angle), math.cos(angle), 0.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 0.0, 1.0]
    def product(a, b):
        return [sum(a[row * 4 + k] * b[k * 4 + column] for k in range(4)) for row in range(4) for column in range(4)]
    whole = product(TURNED, placed)
    inv = inverse(whole)
    rows = [[inv[0 * 4 + i], inv[1 * 4 + i], inv[2 * 4 + i], inv[12 + i]] for i in range(3)]
    # MoonRay turns the point about z by the doors' rotation before it is projected.
    turned = [[twist[0] * a + twist[4] * b for a, b in zip(rows[0], rows[1])], [twist[1] * a + twist[5] * b for a, b in zip(rows[0], rows[1])], rows[2]]
    return turned


def cookie_record(matrix, texture, focal, film, aspect, density, invert, outside, orthographic, blur=None, round_blur=False):
    """MoonRay's CookieLightFilter_v2 thrown from its own place: rows give a point's place across the picture, up
    it, and what both are divided by. The projector looks along its own -z."""
    rows = inverse_rows(matrix)
    focal, film, aspect = max(focal, .1), max(film, .01), aspect or 1.0
    if orthographic:
        # Across four half-widths of film, whatever the distance; in front of the projector is where -z is above nothing.
        across, up = 1 / (2 * film), aspect / (2 * film)
        made = [[across * v for v in rows[0]], [up * v for v in rows[1]], [0.0, 0.0, 0.0, 1.0]]
        made[0][3] += .5
        made[1][3] += .5
        front = [-v for v in rows[2]]
    else:
        scale = focal / film
        made = [[scale * a - .5 * c for a, c in zip(rows[0], rows[2])], [scale * aspect * b - .5 * c for b, c in zip(rows[1], rows[2])], [-v for v in rows[2]]]
        front = None
    return {'kind': 'cookie', 'rows': made, 'front': front, 'texture': texture, 'density': min(1.0, max(0.0, density)), 'invert': invert,
            'white': outside == 1, 'edgeless': outside == 2, 'place': [float(v) for v in matrix[12:15]], 'blur': blur or [0.0, .5, 1.0, 0.0, 0.0, 0.0],
            'round': round_blur}


# ---- Mesh lights -------------------------------------------------------------------------------

def prototype_light(item):
    """Whether a Modo Mesh Light carrying MoonRay's MeshLight package names no mesh as its geometry: it then shines from
    its Prototype, as a Modo Mesh Light does (host.snapshot reads it so, by prototype_light_values), not as a MoonRay item
    (collect leaves it out). A tester's Christmas tree (2026-12-14): such a light, its Prototype the string of bulbs, gave
    no light in any engine ("needs the name of one Modo mesh as its geometry"), so the bulbs were dark in XPU2 and Rhea."""
    try:
        if item.type != NATIVE_LIGHTS['MeshLight'] or class_of(item) != 'MeshLight':
            return False
        parameters = from_channels('MeshLight', lambda channel: item.channel(channel).get())
        return not str(parameters.get('geometry') or '').strip()
    except Exception:
        return False


def prototype_light_values(item):
    """What a prototype_light shines by, MoonRay's own as a MeshLight keeps them (MODO_LOOK leaves it out): (its intensity
    times two to its exposure, its colour, whether the camera sees it: unless Visible in Camera is forced off, 0)."""
    entity = {'class': 'MeshLight', 'name': item.name,
              'parameters': from_channels('MeshLight', lambda channel: item.channel(channel).get())}
    intensity = float(value(entity, 'intensity')) * 2 ** float(value(entity, 'exposure'))
    return intensity, [float(c) for c in value(entity, 'color')], int(value(entity, 'visible_in_camera')) != 0


def lights_seen(scene):
    """Whether the camera sees every light that does not say otherwise (Lights Seen by the Camera, MoonRay's lights_visible_in_camera)."""
    try:
        return bool(int(float((scene.get('render_settings') or {}).get('lights_visible_in_camera') or 0)))
    except (TypeError, ValueError):
        return False


def seen_by_camera(scene, light):
    """Whether the camera sees a light of the scene as read, as MoonRay has it: forced on (camera_visible; Modo's Visible to Camera), or
    left to the scene's own switch (lights_seen) and not forced off (camera_hidden)."""
    return bool(light.get('camera_visible')) or (lights_seen(scene) and not light.get('camera_hidden'))


def mesh_lights(scene, warnings=None):
    """Hand each MeshLight item to the mesh it names.

    MoonRay's MeshLight emits only from a real mesh, so the item names a Modo mesh. The plugin
    already knows how to make a mesh emit, from its Object controls; this fills those in from
    the item's colour, intensity and exposure and takes the item out of the list, so the rest
    of the export and MoonLightIPR treat it as any other emitting mesh.
    """
    lit = [e for e in scene.get('entities', []) if e['class'] == 'MeshLight']
    if not lit:
        return scene
    warnings = [] if warnings is None else warnings
    production = dict(scene.get('production', {}))
    objects = dict(production.get('objects', {}))
    for entity in checked({'entities': lit}):
        label, target = entity['name'], entity['parameters'].get('geometry', '')
        if not value(entity, 'on'):
            continue
        owners = {mesh.get('source_item') or str(mesh.get('identity', '')).split('|')[0] for mesh in scene.get('meshes', [])
                  if target and target in (mesh.get('name'), mesh.get('source_item'), str(mesh.get('identity', '')).split('|')[0])}
        if len(owners) != 1:
            warnings.append('Mesh light %s needs the name of one Modo mesh as its geometry%s.' % (label, ', not %s' % target if target else ''))
            continue
        if entity['parameters'].get('light_filters') or entity['parameters'].get('map_shader'):
            warnings.append('Mesh light %s is exported without its light filters and map shader.' % label)
        owner = owners.pop()
        # The mesh is seen shining unless the item's Visible in Camera is forced off (0).
        objects[owner] = dict(objects.get(owner, {}), mesh_light=True, light_color=value(entity, 'color'),
                              light_seen=int(value(entity, 'visible_in_camera')) != 0,
                              # Its six lobe switches as authored, for MoonRay (lighting.py), and as MoonLightIPR's kinds.
                              light_lobes={'visible_' + lobe: bool(value(entity, 'visible_' + lobe))
                                           for _, pair in LOBE_PAIRS for lobe in pair},
                              light_hidden=hidden_bits(lobes_seen(entity, label, warnings, split=True)),
                              light_intensity=float(value(entity, 'intensity')) * 2 ** float(value(entity, 'exposure')))
    production['objects'] = objects
    return dict(scene, production=production, entities=[e for e in scene['entities'] if e['class'] != 'MeshLight'])


# ---- Viewport proxies --------------------------------------------------------------------------

def proxy(name, number):
    """The wireframe that stands for an item in the viewport, in the item's own space.

    number(attribute) gives the current value of one of the class's numeric attributes. Returns
    a list of ('circles', [(centre, normal scaled to the radius), ...]), ('boxes', [(corner,
    opposite corner), ...]), ('lines', [point, point, ...]) in pairs, and ('strip', [points]).
    MoonRay's flat lights and its cameras face down their local -Z axis; a cylinder light
    stands along Y.
    """
    category = catalog()[name]['category']
    def rectangle(width, height, z=0.0):
        x, y = width / 2, height / 2
        return [(-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z), (-x, -y, z)]
    def arrow(length, x=0.0, y=0.0):
        head = length * .2
        return [(x, y, 0), (x, y, -length), (x, y, -length), (x + head * .4, y, -length + head),
                (x, y, -length), (x - head * .4, y, -length + head)]
    def arc(radius, plane, steps=16):
        """Half a circle over the top: in the XY plane, or the ZY plane."""
        points = [(math.cos(math.pi * i / steps) * radius, math.sin(math.pi * i / steps) * radius) for i in range(steps + 1)]
        return [(a, b, 0.0) if plane == 'xy' else (0.0, b, a) for a, b in points]
    if name == 'OceanPlaneGeometry':
        # Four tiles each way, a line between each, and the up mark: the sea itself reaches the horizon.
        size = max(number('tile_size'), 1e-3)
        lines = []
        for k in range(-2, 3):
            lines += [(k * size, 0, -2 * size), (k * size, 0, 2 * size), (-2 * size, 0, k * size), (2 * size, 0, k * size)]
        return [('lines', lines + [(0, 0, 0), (0, size * .25, 0)])]
    if name == 'BackplateEnvironment':
        # Its ground, Ground Size across, under a dome for the HDRI, and a mark for up.
        half = max(number('ground_size'), 1e-3) / 2
        ground = [(-half, 0, -half), (half, 0, -half), (half, 0, half), (-half, 0, half), (-half, 0, -half)]
        return [('strip', ground), ('circles', [((0, 0, 0), (0, half, 0))]), ('strip', arc(half, 'xy')), ('strip', arc(half, 'zy')),
                ('lines', [(0, 0, 0), (0, half * .25, 0)])]
    if name == 'SphereLight':
        r = max(number('radius'), 1e-4)
        return [('circles', [((0, 0, 0), (r, 0, 0)), ((0, 0, 0), (0, r, 0)), ((0, 0, 0), (0, 0, r))])]
    if name == 'EnvLight':
        # A dome: the horizon, two arcs over the top, and a mark for up.
        return [('circles', [((0, 0, 0), (0, 1, 0))]), ('strip', arc(1.0, 'xy')), ('strip', arc(1.0, 'zy')),
                ('lines', [(0, 1, 0), (0, 1.25, 0)])]
    if name == 'DistantLight':
        return [('circles', [((0, 0, 0), (0, 0, .25))]),
                ('lines', arrow(1.0) + arrow(.8, .18, 0) + arrow(.8, -.18, 0) + arrow(.8, 0, .18) + arrow(.8, 0, -.18))]
    if name in ('RectLight', 'PortalLight'):
        w, h = max(number('width'), 1e-4), max(number('height'), 1e-4)
        shapes = [('strip', rectangle(w, h)), ('lines', arrow(min(w, h) * .5))]
        if name == 'PortalLight':
            # An opening rather than a surface: crossed corner to corner.
            shapes.append(('lines', [(-w / 2, -h / 2, 0), (w / 2, h / 2, 0), (-w / 2, h / 2, 0), (w / 2, -h / 2, 0)]))
        return shapes
    if name == 'DiskLight':
        r = max(number('radius'), 1e-4)
        return [('circles', [((0, 0, 0), (0, 0, r))]), ('lines', arrow(r))]
    if name == 'SpotLight':
        lens = max(number('lens_radius'), 1e-4)
        reach = 1.0
        def spread(angle):
            return lens + reach * math.tan(math.radians(min(max(angle, 0.0), 170.0)) / 2)
        wide = spread(number('outer_cone_angle'))
        # The outer cone, and inside it the ring where the falloff begins.
        full = spread(min(number('inner_cone_angle'), number('outer_cone_angle')))
        return [('circles', [((0, 0, 0), (0, 0, lens)), ((0, 0, -reach), (0, 0, wide)), ((0, 0, -reach), (0, 0, max(full, 1e-4)))]),
                ('lines', [(lens, 0, 0), (wide, 0, -reach), (-lens, 0, 0), (-wide, 0, -reach),
                           (0, lens, 0), (0, wide, -reach), (0, -lens, 0), (0, -wide, -reach)])]
    if name == 'CylinderLight':
        r, half = max(number('radius'), 1e-4), max(number('height'), 1e-4) / 2
        return [('circles', [((0, half, 0), (0, r, 0)), ((0, -half, 0), (0, r, 0))]),
                ('lines', [(r, -half, 0), (r, half, 0), (-r, -half, 0), (-r, half, 0), (0, -half, r), (0, half, r), (0, -half, -r), (0, half, -r)])]
    if name == 'BoxGeometry':
        x, y, z = (max(number('size.' + axis), 1e-4) / 2 for axis in 'XYZ')
        return [('boxes', [((-x, -y, -z), (x, y, z))])]
    if name in ('RainVolume', 'FogVolume', 'IceCloudVolume'):
        # Its own curtain of rain, bank of fog or sheet of ice cloud (rain_curtain).
        x, y, z = (max(number('modo_size.' + axis), 1e-4) / 2 for axis in 'XYZ')
        return [('boxes', [((-x, -y, -z), (x, y, z))])]
    if name == 'SphereGeometry':
        r = max(number('radius'), 1e-4)
        return [('circles', [((0, 0, 0), (0, r, 0)), ((0, 0, 0), (0, 0, r))])]
    if name == 'RodLightFilter':
        x, y, z = (max(number(key), 1e-4) / 2 for key in ('width', 'height', 'depth'))
        return [('boxes', [((-x, -y, -z), (x, y, z))])]
    if name == 'BarnDoorLightFilter':
        return [('strip', rectangle(max(number('projector_width'), 1e-4), max(number('projector_height'), 1e-4))), ('lines', arrow(.5))]
    if category == 'camera':
        # A viewing pyramid down -Z, with a mark for which way is up.
        w, h, d = .5, .28, .8
        far = rectangle(w * 2, h * 2, -d)
        return [('strip', far), ('lines', [point for corner in far[:4] for point in ((0, 0, 0), corner)]
                                 + [(-w * .3, h, -d), (0, h * 1.5, -d), (0, h * 1.5, -d), (w * .3, h, -d)])]
    if category == 'geometry':
        return [('boxes', [((-.5, -.5, -.5), (.5, .5, .5))])]
    if category == 'displayfilter':
        # Works on the picture, not in the scene: nothing to draw.
        return []
    # Filters and volumes with no shape of their own: a small diamond.
    s = .2
    return [('strip', [(s, 0, 0), (0, s, 0), (-s, 0, 0), (0, -s, 0), (s, 0, 0)]), ('strip', [(0, s, 0), (0, 0, s), (0, -s, 0), (0, 0, -s), (0, s, 0)])]


# The MoonRay cameras that are Modo cameras: Modo's own camera item with the class's attributes added as a package
# (camera_package), so that Modo's viewport lists them, looks through them by their lens and draws their resolution
# gate as it does for any camera. The bake camera is not: it renders from a mesh's UVs and has no view.
VIEWED_CAMERAS = ('DomeMaster3DCamera', 'FisheyeCamera', 'OrthographicCamera', 'PerspectiveCamera', 'SphericalCamera', 'TiltShiftCamera', 'VintageCamera')
CAMERA_PACKAGE_PREFIX = 'moonray.cameraKind.'
CAMERA_NEAR = 0.001


def camera_package(name):
    """The package that makes a Modo camera a MoonRay camera of this class."""
    return CAMERA_PACKAGE_PREFIX + name


# The MoonRay lights that are Modo lights, as the cameras are (the user, 2026-12-05: "make them a native type like
# modo's and not locators"): Modo's own light item of the kind named, with the class's attributes added as a package
# (light_package), so that Modo draws, selects and sizes it as any light of its kind. Its size is Modo's channels'
# (modo_light_size), so the viewport shows what renders; for the kinds in MODO_LOOK its strength, colour and Visible
# to Camera are Modo's too (modo_light_values); the rest are MoonRay's.
NATIVE_LIGHTS = {'RectLight': 'areaLight', 'DiskLight': 'areaLight', 'SphereLight': 'pointLight', 'SpotLight': 'spotLight',
                 'DistantLight': 'sunLight', 'CylinderLight': 'cylinderLight', 'MeshLight': 'meshLight',
                 'EnvLight': 'domeLight', 'PortalLight': 'portal'}
LIGHT_PACKAGE_PREFIX = 'moonray.lightKind.'


def light_package(name):
    """The package that makes a Modo light a MoonRay light of this class."""
    return LIGHT_PACKAGE_PREFIX + name


def native_type(name):
    """The Modo item type a MoonRay class is made as (a camera, or a light of the kind its class is), or None where it
    is an item of its own type."""
    return 'camera' if name in VIEWED_CAMERAS else NATIVE_LIGHTS.get(name)


def package_of(name):
    """The package that makes a Modo item a MoonRay item of this class, or None."""
    return camera_package(name) if name in VIEWED_CAMERAS else light_package(name) if name in NATIVE_LIGHTS else None


def channel_owner(name):
    """What a class's channels are named under in item.channel commands (owner$channel): the Modo item type a camera or
    a light is made as (camera, areaLight...), its own item type for the rest. Not the package: Modo does not take a
    package's name there ("command argument parsing failed"), and every control of a dw camera's or light's tab that
    reads a channel was missing from its form, from when they became Modo items (2026-10-18 cameras, 2026-12-05 lights)
    until 2026-12-07: a dwTiltShiftCamera's tab showed no lens tilt."""
    return native_type(name) or item_type(name)


def class_of(item):
    """The MoonRay class an item is, or None: by its item type (moonray.<Class>), or, for a Modo camera or light, by
    the MoonRay package it carries."""
    try:
        kind = item.type
    except Exception:
        return None
    if kind.startswith(TYPE_PREFIX) and kind[len(TYPE_PREFIX):] in catalog():
        return kind[len(TYPE_PREFIX):]
    for name in VIEWED_CAMERAS + tuple(NATIVE_LIGHTS):
        if native_type(name) != kind:
            continue
        try:
            if item.PackageTest(package_of(name)):
                return name
        except Exception:
            return None
    return None


def items_of(scene, name):
    """The scene's items of a MoonRay class: of its item type, and for a camera or light class the Modo items that
    carry its package (and those of its item type from before, until they are made Modo items on loading)."""
    found = []
    try:
        found += list(scene.items(item_type(name), superType=False))
    except (LookupError, RuntimeError, TypeError):
        pass
    native = native_type(name)
    if native:
        try:
            found += [item for item in scene.items(native, superType=False) if class_of(item) == name]
        except (LookupError, RuntimeError, TypeError):
            pass
    return found


def make_item(scene, name, label):
    """A new item of a MoonRay class: a Modo camera or light with the class's package where it is made as one,
    otherwise an item of the class's type. Call inside a command."""
    native = native_type(name)
    if native:
        item = scene.addItem(native, name=label)
        item.PackageAdd(package_of(name))
        if name in NATIVE_LIGHTS:
            # The kit's starting values (a light's size and strength), on the Modo light's own controls.
            set_modo_light_size(item, name, dict(defaults(name), **starting(name)))
        return item
    return scene.addItem(item_type(name), name=label)


def defaults(name):
    """A class's attributes at MoonRay's own defaults (those it has one for)."""
    return {key: spec['default'] for key, spec in catalog()[name]['attributes'].items() if spec.get('default') is not None}


def modo_light_size(name, read):
    """A MoonRay light made a Modo light: its size as MoonRay takes it, from the Modo light's own channels (read(channel)
    gives one), so that it renders as Modo draws it. Angles are radians in Modo, degrees in MoonRay."""
    import math

    def value(channel, otherwise):
        try:
            got = read(channel)
            return float(got) if got is not None else otherwise
        except Exception:
            return otherwise
    if name in ('RectLight', 'PortalLight'):
        return {'width': max(.001, value('width', 1.0)), 'height': max(.001, value('height', 1.0))}
    if name == 'DiskLight':
        # An ellipse's width and height: MoonRay's disk is round, as wide as their mean.
        return {'radius': max(.001, .25 * (value('width', 2.0) + value('height', 2.0)))}
    if name == 'SphereLight':
        return {'radius': max(.001, value('radius', 1.0))}
    if name == 'CylinderLight':
        return {'radius': max(.001, value('radius', 1.0)), 'height': max(.001, value('length', 1.0))}
    if name == 'SpotLight':
        outer = min(179.0, max(.01, math.degrees(value('cone', math.radians(60.0)))))
        return {'outer_cone_angle': outer, 'inner_cone_angle': max(0.0, outer - 2.0 * math.degrees(value('edge', 0.0))),
                'lens_radius': max(.001, value('radius', 1.0))}
    if name == 'DistantLight':
        return {'angular_extent': max(.01, math.degrees(value('spread', math.radians(.53))))}
    return {}


# The MoonRay lights whose strength, colour and Visible to Camera are the Modo light's own controls (Radiance, the light
# material's Light Colour, Visible to Camera), as their size is (the user, 2026-12-05): the Modo kinds whose Radiance the
# kit has a measure for (light_units). A cylinder, dome, mesh light and portal keep MoonRay's Intensity and Color.
MODO_LOOK = ('RectLight', 'DiskLight', 'SphereLight', 'SpotLight', 'DistantLight')
LOOK_KEYS = ('intensity', 'color', 'visible_in_camera')
MATERIAL = 'material:'   # a reader's channel on the light's light material (modo_light_reader)


def light_material(item):
    return next((child for child in item.children() if child.type == 'lightMaterial'), None)


def give_light_material(item, name, colour=None):
    """A Modo light's light material, made under it where it has none, its Light Colour the MoonRay colour given (else the
    one the light carries on its own channel, else white). A light given a type by Change Type (a MoonRay light of the
    item type from before, made a Modo light as its scene opens) or made by a script has none, and Modo's Light Colour then
    did nothing to it (the user, 2026-12-07: "this is critical"). Call inside a command. Returns the material."""
    found = light_material(item)
    if found is not None:
        return found
    if colour is None:
        held = next((channel for key, channel, _, _, _ in channels(name) if key == 'color'), None) if name in catalog() else None
        try:
            colour = [float(item.channel(held + suffix).get()) for suffix in VECTORS['Rgb'][1:]] if held else None
        except Exception:
            colour = None
    import modo
    material = modo.Scene().addItem('lightMaterial')
    material.setParent(item)
    for axis, part in zip('RGB', colour if isinstance(colour, (list, tuple)) and len(colour) == 3 else (1.0, 1.0, 1.0)):
        try:
            material.channel('lightCol.' + axis).set(float(part))
        except Exception:
            pass
    return material


def lacking_light_material(scene):
    """The MoonRay lights made Modo lights (by their package) whose colour is the Modo light's (MODO_LOOK) and which have
    no light material: those to give one (give_light_material) as a scene opens."""
    found = []
    for name in MODO_LOOK:
        try:
            items = scene.items(NATIVE_LIGHTS[name])
        except Exception:
            continue
        for item in items:
            try:
                if class_of(item) in MODO_LOOK and light_material(item) is None:
                    found.append(item)
            except Exception:
                continue
    unique = {}
    for item in found:
        unique.setdefault(item.id, item)
    return list(unique.values())


def modo_light_reader(item):
    """read(channel) for modo_light_values: the Modo light's channels, and its light material's as MATERIAL + name."""
    material = []

    def read(channel):
        if channel.startswith(MATERIAL):
            if not material:
                material.append(light_material(item))
            return material[0].channel(channel[len(MATERIAL):]).get() if material[0] is not None else None
        return item.channel(channel).get()
    return read


def area_class(name, item):
    """An area light's MoonRay class as its Shape has it: Rectangle a RectLight, Ellipse a DiskLight."""
    if name not in ('RectLight', 'DiskLight') or item.type != 'areaLight':
        return name
    try:
        return 'DiskLight' if str(item.channel('shape').get()) == 'ellipse' else 'RectLight'
    except Exception:
        return name


def modo_light_values(name, read, physical=None):
    """What a MoonRay light made a Modo light takes from the Modo light's own controls: its size (modo_light_size) and,
    for the kinds in MODO_LOOK, its intensity (from Radiance, by light_units, as a plain Modo light is rendered), colour
    and visible_in_camera (Visible to Camera: 1, force on; off, 2, MoonRay's use default, as a plain Modo light). physical: (colour, radiance) of a sun placed by date and
    time (sun.physical), which Modo works out itself."""
    taken = modo_light_size(name, read)
    if name not in MODO_LOOK:
        return taken

    def value(channel, otherwise):
        try:
            got = read(channel)
            return float(got) if got is not None else otherwise
        except Exception:
            return otherwise
    from .light_units import intensity
    colour = [value(MATERIAL + 'lightCol.' + axis, None) for axis in 'RGB']
    if any(part is None for part in colour):
        # No light material (a MoonRay light of the item type from before made a Modo light by Change Type, which gives
        # it none): the MoonRay colour it still carries on its own channel, else white. Read as white, the coffee maker of
        # MoonRay's examples, saved with 0.6 and opened again, had its lights of colour 2 at half their strength in every
        # engine (the user, 2026-12-07: "the lights are darker than before").
        held = next((channel for key, channel, _, _, _ in channels(name) if key == 'color'), None)
        own = [value(held + suffix, None) for suffix in VECTORS['Rgb'][1:]] if held else [None] * 3
        colour = [c if c is not None else (o if o is not None else 1.0) for c, o in zip(colour, own)]
    radiance = value('radiance', 1.0)
    if physical:
        colour, radiance = list(physical[0]), float(physical[1])
    shape = 'ellipse' if name == 'DiskLight' else 'rectangle'
    size = {'width': value('width', 1.0), 'height': value('height', 1.0)}
    taken.update(intensity=max(0.0, intensity(NATIVE_LIGHTS[name], radiance, size, shape)), color=colour,
                 visible_in_camera=1 if value('visCam', 0.0) else 2)
    return taken


def native_size_keys(name):
    """The MoonRay attributes a light made a Modo light takes from the Modo light's controls (modo_light_values): its
    form leaves them out. None for any other class."""
    return tuple(modo_light_values(name, lambda channel: None)) if name in NATIVE_LIGHTS else ()


def set_modo_light_size(item, name, parameters):
    """The other way: a Modo light's size channels set from a MoonRay light's values (a light made, or one of the item
    type from before made a Modo light as its scene loads). Call inside a command."""
    import math

    def put(channel, number):
        try:
            item.channel(channel).set(number)
        except Exception:
            pass
    held = dict(defaults(name), **{key: held for key, held in (parameters or {}).items() if held is not None})
    if name in ('RectLight', 'PortalLight'):
        put('shape', 'rectangle')
        put('width', float(held.get('width', 1.0)))
        put('height', float(held.get('height', 1.0)))
    elif name == 'DiskLight':
        put('shape', 'ellipse')
        put('width', 2.0 * float(held.get('radius', 1.0)))
        put('height', 2.0 * float(held.get('radius', 1.0)))
    elif name == 'SphereLight':
        put('radius', float(held.get('radius', 1.0)))
    elif name == 'CylinderLight':
        put('radius', float(held.get('radius', 1.0)))
        put('length', float(held.get('height', 1.0)))
    elif name == 'SpotLight':
        outer = float(held.get('outer_cone_angle', 60.0))
        inner = float(held.get('inner_cone_angle', 30.0))
        put('cone', math.radians(outer))
        put('edge', math.radians(max(0.0, (outer - inner) / 2.0)))
        put('radius', float(held.get('lens_radius', 1.0)))
    elif name == 'DistantLight':
        put('spread', math.radians(float(held.get('angular_extent', .53))))
    if name in MODO_LOOK:
        # Its strength as the Modo Radiance that gives it (light_units is in proportion to Radiance), its colour on the
        # light material, and Visible to Camera on where MoonRay's forces it on.
        from .light_units import intensity
        shape = 'ellipse' if name == 'DiskLight' else 'rectangle'
        size = {'width': float(item.channel('width').get()) if name in ('RectLight', 'DiskLight') else 1.0,
                'height': float(item.channel('height').get()) if name in ('RectLight', 'DiskLight') else 1.0}
        per_radiance = intensity(NATIVE_LIGHTS[name], 1.0, size, shape)
        if per_radiance > 0:
            put('radiance', float(held.get('intensity', 1.0)) / per_radiance)
        put('visCam', 1 if int(held.get('visible_in_camera', 0) or 0) == 1 else 0)
        colour = held.get('color')
        # Made where it has none (Change Type, a script), so that its Light Colour is there to drive it.
        try:
            material = give_light_material(item, name, colour if isinstance(colour, (list, tuple)) and len(colour) == 3 else None)
        except Exception:
            material = light_material(item)
        if material is not None and isinstance(colour, (list, tuple)) and len(colour) == 3:
            for axis, part in zip('RGB', colour):
                try:
                    material.channel('lightCol.' + axis).set(float(part))
                except Exception:
                    pass


def stand_like(item, camera):
    """A new camera where another stands and facing as it faces: under the same parent, with the same place and turn.
    At the origin a new camera was inside whatever stands there, and rendered its dark inside. Call inside a command."""
    import modo
    if camera.parent is not None:
        item.setParent(camera.parent)
    source, target = modo.LocatorSuperType(camera), modo.LocatorSuperType(item)
    target.position.set(source.position.get())
    target.rotation.set(source.rotation.get())


def modo_cameras(scene):
    """The scene's Modo cameras that are not MoonRay cameras."""
    return [item for item in scene.items('camera', superType=False) if class_of(item) is None]
# The widest view Modo's perspective viewport shows a fisheye, spherical or dome camera with.
WIDEST_VIEW = 150.0
# Modo's own lens for those, in metres: a 36 mm film, as Modo's cameras start with.
MODO_FILM = .036


# dwVintageCamera's primes: name, focal length (mm) and widest f-number, by lens_model (vintage/profiles.py; kept in
# step by vintage/generate.py --kit).
VINTAGE_PRIMES = (('Helios-44-2', 58.6, 2.0), ('Cooke Triplet V', 35.0, 7.7), ('Tessar', 50.0, 4.5), ('Sonnar', 85.0, 2.0), ('Dagor', 32.0, 8.0), ('Petzval Portrait', 100.0, 3.5), ('Topogon', 24.0, 6.3), ('Heliar', 75.0, 3.5), ('Lowenthal Telephoto', 135.0, 4.5), ('Retrofocus', 35.0, 2.5), ('JP Retrofocus', 35.0, 2.8), ('JP Fast Gauss', 50.0, 1.4), ('JP Double Gauss', 55.0, 1.8), ('JP Compact Telephoto', 105.0, 2.8), ('DE Aspheric Wide', 28.0, 2), ('DE Compact Triplet', 45.0, 2.8), ('DE Extended Gauss', 50.0, 1.4), ('DE Compound Triplet', 80.0, 2.8), ('US TLR Triplet', 85.0, 3.5), ('US TLR Triplet (scaled)', 120.0, 3.5))


# The nearest each focuses, in metres from its film, where that is not half a metre: the telephoto as far as its glass
# moves, the twin-lens reflexes' as their mounts have it (vintage/helios.h, setup; profiles.py, min_focus).
VINTAGE_NEAREST = {8: .575, 18: .9144, 19: .9144}


def vintage_prime(index):
    index = int(index)
    if not 0 <= index < len(VINTAGE_PRIMES):
        raise ValueError('Unknown VintageCamera lens_model')
    return VINTAGE_PRIMES[index]


def vintage_nearest(entity):
    """The nearest a dwVintageCamera's lens focuses, in metres from its film."""
    return VINTAGE_NEAREST.get(int(value(entity, 'lens_model')), .5)


def lens_inputs(name):
    """The attributes modo_lens() reads for a camera class."""
    if name == 'VintageCamera':
        # A prime has no focal length of its own: its lens model's.
        return ('lens_model', 'film_width_aperture', 'modo_film_height', 'horizontal_film_offset', 'vertical_film_offset')
    return {'PerspectiveCamera': ('focal', 'film_width_aperture', 'horizontal_film_offset', 'vertical_film_offset'),
            'TiltShiftCamera': ('focal', 'film_width_aperture', 'horizontal_film_offset', 'vertical_film_offset'),
            'OrthographicCamera': ('film_width_aperture', 'horizontal_film_offset', 'vertical_film_offset'),
            'FisheyeCamera': ('fov',), 'SphericalCamera': ('min_longitude', 'max_longitude'),
            'DomeMaster3DCamera': ('FOV_horizontal_angle',)}.get(name, ())


def modo_lens(name, number, target=1.0):
    """The Modo camera channels that frame Modo's viewport as a MoonRay camera of this class frames its picture.

    number(attribute) is the camera's value of one of lens_inputs(name); target is the Modo camera's own Target
    Distance, which sets an orthographic view's width with its focal length and film. A perspective camera's focal
    length and film width are MoonRay's in millimetres; an orthographic one's film width is the view's width in the
    scene. Fisheye, spherical and dome cameras show as a perspective view as wide across as theirs, up to
    WIDEST_VIEW: Modo's viewport cannot bend the picture as they do. Returns focalLen, apertureX, offsetX and offsetY
    in metres, filmFit and projType, as Modo names them."""
    lens = {'filmFit': 'horizontal', 'projType': 'persp', 'offsetX': 0.0, 'offsetY': 0.0}
    if name in PERSPECTIVE_CAMERAS:
        film = max(1e-3, number('film_width_aperture'))
        lens.update(focalLen=(vintage_prime(number('lens_model'))[1] if name == 'VintageCamera' else max(1e-3, number('focal'))) / 1000.0, apertureX=film / 1000.0,
                    offsetX=number('horizontal_film_offset') / 1000.0, offsetY=number('vertical_film_offset') / 1000.0)
        if name in GATED_CAMERAS:
            lens['apertureY'] = max(1e-3, number('modo_film_height')) / 1000.0
        return lens
    if name == 'OrthographicCamera':
        # Modo's orthographic view is its film times its target distance over its focal length across.
        width, focal = max(1e-6, number('film_width_aperture')), .05
        aperture = width * focal / max(1e-6, target)
        lens.update(projType='ortho', focalLen=focal, apertureX=aperture,
                    offsetX=number('horizontal_film_offset') * aperture / width, offsetY=number('vertical_film_offset') * aperture / width)
        return lens
    across = {'FisheyeCamera': lambda: number('fov'), 'SphericalCamera': lambda: number('max_longitude') - number('min_longitude'),
              'DomeMaster3DCamera': lambda: number('FOV_horizontal_angle')}[name]()
    across = max(1.0, min(WIDEST_VIEW, abs(across)))
    lens.update(focalLen=MODO_FILM / 2 / math.tan(math.radians(across) / 2), apertureX=MODO_FILM)
    return lens


# The cameras whose picture can take the shape of their film (Lock film gate), what that is worked out from, and the Modo
# camera's own channels it is put into, with which a Modo camera has a resolution of its own (its pixels' shape is not among
# them: a Modo camera takes the Render item's).
GATED_CAMERAS = ('VintageCamera',)
GATE_INPUTS = ('modo_lock_gate', 'pixel_aspect_ratio')
GATE_CHANNELS = ('resOverride', 'resX', 'resY')


def gated(number, own, width):
    """GATE_CHANNELS as a camera's film gate has them. own: the channels as the camera's Camera tab has them; width: the
    Render item's, for a camera without a resolution of its own. As they are where Lock film gate is off."""
    if not number('modo_lock_gate'):
        return dict(own)
    from .camera import gate_height
    wide = max(1, int(own['resX'] if own['resOverride'] else width))
    return {'resOverride': 1, 'resX': wide,
            'resY': gate_height(wide, max(1e-3, number('film_width_aperture')), max(1e-3, number('modo_film_height')),
                                max(1e-3, number('pixel_aspect_ratio')))}


# The items whose size Modo's scale tool is put into (scaled_size): each size channel and the scale it takes, by the
# item's own axes. A light keeps its own way of facing: a disk, rect or spot lies across X and Y, a cylinder stands
# along Y.
SCALED_SIZES = {'RectLight': {'width': 'x', 'height': 'y'}, 'PortalLight': {'width': 'x', 'height': 'y'},
                'DiskLight': {'radius': 'xy'}, 'SpotLight': {'lens_radius': 'xy'}, 'SphereLight': {'radius': 'xyz'},
                'CylinderLight': {'radius': 'xz', 'height': 'y'}, 'SphereGeometry': {'radius': 'xyz'},
                'RodLightFilter': {'width': 'x', 'height': 'y', 'depth': 'z'},
                'BoxGeometry': {'size.X': 'x', 'size.Y': 'y', 'size.Z': 'z'},
                'RainVolume': {'modo_size.X': 'x', 'modo_size.Y': 'y', 'modo_size.Z': 'z'},
                'FogVolume': {'modo_size.X': 'x', 'modo_size.Y': 'y', 'modo_size.Z': 'z'},
                'IceCloudVolume': {'modo_size.X': 'x', 'modo_size.Y': 'y', 'modo_size.Z': 'z'}}


def scaled_size(name, values, scale):
    """The size channels of a MoonRay item of class name with its scale (sx, sy, sz) put into them: each multiplied by
    the scale along its axis, or by the mean (geometric) of the scales across a round one. None where the item has no
    such size, or the scale mirrors it, which turns a light the other way and is left as a scale."""
    axes = SCALED_SIZES.get(name)
    if not axes or min(scale) <= 0:
        return None
    by = dict(zip('xyz', (float(v) for v in scale)))
    result = {}
    for key, along in axes.items():
        factor = 1.0
        for axis in along:
            factor *= by[axis]
        result[key] = float(values[key]) * factor ** (1.0 / len(along))
    return result


def proxy_inputs(name):
    """The numeric attributes proxy() asks for, as (asked name, channel name)."""
    wanted = {'SphereLight': ['radius'], 'RectLight': ['width', 'height'], 'PortalLight': ['width', 'height'], 'DiskLight': ['radius'],
              'SpotLight': ['lens_radius', 'outer_cone_angle', 'inner_cone_angle'], 'CylinderLight': ['radius', 'height'], 'SphereGeometry': ['radius'],
              'RodLightFilter': ['width', 'height', 'depth'], 'BarnDoorLightFilter': ['projector_width', 'projector_height'],
              'OceanPlaneGeometry': ['tile_size'], 'BackplateEnvironment': ['ground_size']}.get(name, [])
    inputs = [(key, CHANNEL_PREFIX + key) for key in wanted]
    if name == 'BoxGeometry':
        inputs = [('size.' + axis, CHANNEL_PREFIX + 'size.' + axis) for axis in 'XYZ']
    if name in ('RainVolume', 'FogVolume', 'IceCloudVolume'):
        inputs = [('modo_size.' + axis, CHANNEL_PREFIX + 'modo_size.' + axis) for axis in 'XYZ']
    return inputs


# ---- RDLA --------------------------------------------------------------------------------------

def reference(entities, name, interface, owner):
    """The RDLA expression for another MoonRay item, named as the user typed it."""
    if interface == 'RENDEROUTPUT':
        # Another display filter, or else one of the render's outputs, written for the filters as input_output().
        found = [e for e in entities if name in (e['name'], e['identity']) and catalog()[e['class']]['category'] == 'displayfilter']
        if len(found) == 1:
            return '%s(%s)' % (found[0]['class'], _string('/modo/entity/' + found[0]['identity']))
        if len(found) > 1:
            raise ValueError('%s refers to %s, which is the name of more than one display filter' % (owner, name))
        return 'RenderOutput(%s)' % _string(INPUT_PREFIX + name)
    # A dwVintageCamera's front filter slots take dwVintageFilter items alone (vintage/film.py).
    if interface == 'DISPLAYFILTER':
        entities = [e for e in entities if e['class'] == 'VintageFilter']
    category = {'LIGHT': 'light', 'LIGHTFILTER': 'lightfilter', 'CAMERA': 'camera', 'GEOMETRY': 'geometry', 'VOLUME': 'volume'}.get(interface)
    found = [e for e in entities if name in (e['name'], e['identity'])
             and (category is None or catalog()[e['class']]['category'] == category)]
    if len(found) != 1:
        raise ValueError('%s refers to %s, which is %s' % (owner, name, 'not a MoonRay item of the right kind' if not found
                                                         else 'the name of more than one MoonRay item'))
    return '%s(%s)' % (found[0]['class'], _string('/modo/entity/' + found[0]['identity']))


def _string(text):
    from .rdla import string
    return string(text)


def literal(entities, entity, key, authored):
    from .rdla import number, string
    from .working_space import color as working_color
    spec = catalog()[entity['class']]['attributes'][key]
    kind = spec['type']
    owner = entity['name'] + '.' + key
    if kind == 'SceneObject*':
        return reference(entities, authored, spec.get('interface'), owner)
    if kind in ('SceneObjectVector', 'SceneObjectIndexable'):
        return '{' + ', '.join(reference(entities, name, spec.get('interface'), owner) for name in authored) + '}'
    def one(item, kind):
        if kind == 'Bool':
            return 'true' if item else 'false'
        if kind == 'String':
            if spec.get('filename') and item:
                from . import textures
                textures.register(item)
            return string(item)
        if kind in CONSTRUCTORS:
            # A light's colour is lit in the working space, like every other light's.
            if kind == 'Rgb' and key == 'color' and catalog()[entity['class']]['category'] == 'light':
                item = working_color(item)
            return CONSTRUCTORS[kind] + '(' + ', '.join(number(v) for v in item) + ')'
        return number(item)
    if kind.endswith('Vector'):
        return '{' + ', '.join(one(v, kind[:-6]) for v in authored) + '}'
    return one(authored, kind)


# The lights MoonRay switches off under an uneven scale (LocalParamLight::updateTransforms), and the axes across which each
# is round. RectLight takes an uneven scale into its size. An uneven scale reaches these from a parent: the scale tool's
# own goes into their size (scaled_size), by the same mean.
ROUND_LIGHTS = {'DiskLight': (0, 1), 'SpotLight': (0, 1), 'SphereLight': (0, 1, 2), 'CylinderLight': (0, 1, 2)}


# The round lights Modo's scale tool has just scaled unevenly, by item id, each with its name and class, for the next reading
# of the scene to say so: the scale itself is gone by then, put into the light's size.
SCALED_UNEVENLY = {}


def uneven_across(name, scale):
    """Whether a scale (sx, sy, sz) differs across a round light, where it can only be taken by its mean."""
    if name not in ROUND_LIGHTS:
        return False
    by = dict(zip('xyz', (float(v) for v in scale)))
    return any(max(by[axis] for axis in along) - min(by[axis] for axis in along) > 0.0001 for along in SCALED_SIZES[name].values() if len(along) > 1)


def round_note(item_name, name):
    """The notice for a round light given an uneven scale."""
    note = '%s stays round: MoonRay has no uneven scale for a %s, so the scale is averaged.' % (item_name, display(name))
    return note + ' A %s has Width and Height.' % display('RectLight') if name == 'DiskLight' else note


def round_light(name, matrix):
    """A round light's matrix with an uneven scale made even, as MoonRay can render it: the mean of its scales across
    the light, and its axes square to the way it faces. Any other matrix comes back as it is."""
    across = ROUND_LIGHTS.get(name)
    if not across or not matrix:
        return matrix
    rows = [[float(v) for v in matrix[at:at + 3]] for at in (0, 4, 8)]
    lengths = [math.sqrt(sum(v * v for v in row)) for row in rows]
    dot = lambda a, b: sum(p * q for p, q in zip(a, b))
    if (max(lengths) - min(lengths) <= 0.0001 and abs(dot(rows[0], rows[1])) <= 0.0001 and abs(dot(rows[0], rows[2])) <= 0.0001
            and abs(dot(rows[1], rows[2])) <= 0.0001) or min(lengths) <= 0:
        return matrix
    z = [v / lengths[2] for v in rows[2]]
    x = [v - dot(rows[0], z) * w for v, w in zip(rows[0], z)]
    x = [v / math.sqrt(dot(x, x)) for v in x]
    y = [v - dot(rows[1], z) * w - dot(rows[1], x) * u for v, w, u in zip(rows[1], z, x)]
    y = [v / math.sqrt(dot(y, y)) for v in y]
    scale = math.exp(sum(math.log(lengths[axis]) for axis in across) / len(across))
    return [v * scale for v in x] + [0.0] + [v * scale for v in y] + [0.0] + [v * scale for v in z] + [0.0] + [float(v) for v in matrix[12:16]]


def block(entities, entity, extra=()):
    """The lines that define one entity: its place, then what the user set."""
    from .rdla import node_matrix, string
    name = '%s(%s)' % (entity['class'], string('/modo/entity/' + entity['identity']))
    lines = [name + ' {']
    if catalog()[entity['class']]['placed']:
        # Where it stands, or, moving during the shutter, where it stands as it opens and as it closes.
        lines.append('  ["node_xform"] = %s,' % node_matrix(dict(matrix=round_light(entity['class'], entity.get('matrix', IDENTITY)), **(
            {'matrix_close': round_light(entity['class'], entity['matrix_close'])} if entity.get('matrix_close') else {}))))
        from .native import light_motion
        if entity.get('matrix_close') and catalog()[entity['class']]['category'] == 'light' and 'mb' not in entity['parameters']                 and light_motion():
            # MoonRay moves a light during the shutter only when the light says so.
            lines.append('  ["mb"] = true,')
    lines += ['  [%s] = %s,' % (string(key), text) for key, text in extra]
    # Maps wired into its values: each map's nodes are written before the item, and the value is bound to the map,
    # which MoonRay then scales by the value.
    maps, bound = [], {}
    for key, held in sorted((entity.get('bindings') or {}).items()):
        if key not in catalog()[entity['class']]['attributes']:
            continue
        from .nodes import emit_map
        bound[key] = emit_map(held, '/modo/entity/%s/map/%s' % (entity['identity'], key), maps)
    for key, authored in sorted(entity['parameters'].items()):
        if not key.startswith('modo_'):
            text = literal(entities, entity, key, authored)
            lines.append('  [%s] = %s,' % (string(key), 'bind(%s, %s)' % (bound[key], text) if key in bound else text))
    for key in sorted(set(bound) - set(entity['parameters'])):
        spec = catalog()[entity['class']]['attributes'][key]
        unit = 'Rgb(1, 1, 1)' if spec['type'] == 'Rgb' else '1'
        lines.append('  [%s] = bind(%s, %s),' % (string(key), bound[key], unit))
    return name, maps + lines + ['}']


def seen_through_vintage(scene):
    """Whether the scene is rendered through a dwVintageCamera, which MoonRay renders in the place of an XPU2 that does not
    trace its glass (persistent.refusal)."""
    return any(e.get('class') == 'VintageCamera' and (e.get('parameters') or {}).get('modo_render_camera') for e in scene.get('entities') or ())


def traced_vintage(scene):
    """The dwVintageCamera the scene is rendered through with its glass traced (Trace vintage optics), or None."""
    entity = render_camera(scene)
    return entity if entity is not None and entity['class'] == 'VintageCamera' and value(entity, 'dof') else None


def vintage_darkness(scene):
    """What is said of a dwVintageCamera whose own settings leave the picture dark (the user, 2026-12-25, of a black one: "not
    sure why its dark"), or None. With Physical exposure on its light goes by its f-number squared, f/2's being the picture as
    it is lit (vintage/helios.h, pupilSample): f/16 has a sixty-fourth of it. Said from three stops on."""
    entity = traced_vintage(scene)
    if entity is None or not value(entity, 'physical_exposure'):
        return None
    wide = vintage_prime(value(entity, 'lens_model'))[2]
    low, high = limits('VintageCamera', 'dof_aperture')
    stop = max(wide, min(high, max(low, float(value(entity, 'dof_aperture')))))
    share = lambda number: (number / 2.0) ** 2
    if share(stop) < 8:
        return None
    remedy = 'Open the aperture (a smaller f-number), or switch Physical exposure off.' if share(wide) < 8 else \
        'Its lens opens no further than f/%g: switch Physical exposure off.' % wide
    return '%s: with Physical exposure on, f/%g lets in 1/%d of the light of f/2, so the picture is dark. %s' % (
        entity.get('name') or 'dwVintageCamera', stop, round(share(stop)), remedy)


def light_power(scene):
    """What the lights that MoonRay brightens by the scene's scale are multiplied by, for that scale being given as metres.

    A scene brought in from MoonRay keeps the scale it was made with (scene_variables: 0.01, a unit a centimetre, where its
    file said none). A dwVintageCamera's glass is real millimetres and what stands before it in Modo is in metres: at 0.01
    its 35 mm lens was three and a half metres long, the whole scene within it, and the picture black (a report,
    2026-12-24). MoonRay is told metres for it (rdla.py), and a normalized light, whose brightness goes by that scale
    squared (LightUtil.h), is given here what it had: 1 for every other scene and camera."""
    if traced_vintage(scene) is None:
        return 1.0
    from .moonlightipr_scene import scene_scale_of
    return scene_scale_of(scene) ** -2


def emit_lights(scene, lines, refs=None):
    """Light filters, then the lights that may use them, into the scene's light table. refs, where given, is told
    each light by its item, for an object's Light Links to name it."""
    entities = checked(scene)
    power = light_power(scene)
    # A camera a filter throws its picture from is written too: named only, MoonRay would stand a camera of its own
    # making at the middle of the scene.
    thrown = {entity['parameters'].get('projector') for entity in entities if catalog()[entity['class']]['category'] == 'lightfilter'} - {None, ''}
    for entity in entities:
        if catalog()[entity['class']]['category'] == 'camera' and thrown & {entity['name'], entity['identity']}:
            lines += block(entities, entity)[1]
    for entity in entities:
        if catalog()[entity['class']]['category'] == 'lightfilter':
            lines += block(entities, entity)[1]
    for entity in entities:
        if catalog()[entity['class']]['category'] == 'light':
            if power != 1 and value(entity, 'normalized') and value(entity, 'apply_scene_scale'):
                entity = dict(entity, parameters=dict(entity['parameters'], intensity=value(entity, 'intensity') * power))
            name, body = block(entities, entity)
            lines += body + ['table.insert(lights, %s)' % name]
            if refs is not None:
                refs.setdefault(entity['identity'], []).append(name)


# ---- Display filters ---------------------------------------------------------------------------
# Image operations MoonRay does over its render outputs as it renders. A filter takes in outputs of the render, by
# name (the beauty, an AOV, an output of the Outputs window), or other filters; each filter is a picture of its own,
# written as a render output: a buffer of the preview and a channel of the final EXR.
INPUT_PREFIX = '/modo/displayfilter/input/'
FILTER_PREFIX = 'displayfilter_'
# A display filter's picture over the denoised beauty is a buffer of its own beside the one the render makes (the user,
# 2026-12-24: "for denoised version, we should add another denoiser pass, something like dwVintageFilter + Denoise"): what
# its key begins with, and what its name in the preview's list ends with.
DENOISED_PREFIX = 'denoised_'
DENOISED_NAME = ' + Denoise'


# The inputs MoonRay refuses a display filter without (each filter's source says "Missing ..." and draws nothing,
# which the preview shows as pink), with the render output each starts on. None where no output of the render is
# that picture (a tangent space filter's dPds), which the artist must give it.
FILTER_INPUTS = {
    # dwVintageFilter develops the picture from Beauty unless chained (vintage/film.py).
    'VintageFilter': {'input': 'Beauty'},
    'BlendDisplayFilter': {'input1': 'Beauty', 'input2': 'Beauty'},
    'OpDisplayFilter': {'input1': 'Beauty', 'input2': 'Beauty'},
    'ClampDisplayFilter': {'input': 'Beauty'}, 'ColorCorrectDisplayFilter': {'input': 'Beauty'},
    'ConvolutionDisplayFilter': {'input': 'Beauty'}, 'DiscretizeDisplayFilter': {'input': 'Beauty'},
    'HalftoneDisplayFilter': {'input': 'Beauty'}, 'RemapDisplayFilter': {'input': 'Beauty'},
    'RgbToFloatDisplayFilter': {'input': 'Beauty'}, 'RgbToHsvDisplayFilter': {'input': 'Beauty'},
    'ImageDisplayFilter': {'input': 'Beauty'}, 'RampDisplayFilter': {'input': 'Beauty'},
    'DofDisplayFilter': {'input': 'Beauty', 'depth': 'Camera depth'},
    'OverDisplayFilter': {'input_top': 'Beauty', 'input_bottom': 'Beauty', 'alpha': 'Alpha'},
    'ShadowDisplayFilter': {'occluded': 'Direct diffuse', 'unoccluded': 'Diffuse without shadows (shadow pass)'},
    'TangentSpaceDisplayFilter': {'input': 'Beauty', 'N': 'Shading normal', 'dPds': None},
    'ToonDisplayFilter': {'input_albedo': 'Albedo', 'input_depth': 'Camera depth', 'input_diffuse': 'Direct diffuse',
                          'input_glossy': 'Direct glossy', 'input_normal': 'Shading normal'},
}
# Those MoonRay draws nothing without; the others above only start on a picture.
FILTER_NEEDS = {'ShadowDisplayFilter': (), 'RampDisplayFilter': (), 'ImageDisplayFilter': ()}


def filter_inputs_completed():
    """The MoonRay Source Override that gives a display filter the inputs MoonRay refuses it without."""
    try:
        from .preferences import Preferences
        return bool(Preferences().get('filter_inputs'))
    except Exception:
        return True


def toon_lines_apart():
    """The MoonRay Source Override that lets a Toon display filter give its lines apart from its shading."""
    try:
        from .preferences import Preferences
        return bool(Preferences().get('toon_lines_apart'))
    except Exception:
        return True


def toon_close_gaps():
    """The MoonRay Source Override that closes the gaps down the middle of a Toon display filter's lines."""
    try:
        from .preferences import Preferences
        return bool(Preferences().get('toon_close_gaps'))
    except Exception:
        return True


def toon_smooth_lines():
    """The MoonRay Source Override that smooths a Toon display filter's lines along their direction (issue 134)."""
    try:
        from .preferences import Preferences
        return bool(Preferences().get('toon_smooth_lines'))
    except Exception:
        return True


def toon_ink_color():
    """The MoonRay Source Override that draws a Toon display filter's lines in its Ink Color (issue 134)."""
    try:
        from .preferences import Preferences
        return bool(Preferences().get('toon_ink_color'))
    except Exception:
        return True


def completed_filters(entities, warnings):
    """The entities, each display filter with every input MoonRay needs: one left empty takes the output it starts
    on, said in a notice; a filter missing one with nothing to take is left out, said, rather than drawn pink."""
    result = []
    complete = filter_inputs_completed()
    for entity in entities:
        if entity['class'] == 'ToonDisplayFilter' and entity['parameters'].get('output_mode') and not toon_lines_apart():
            # The MoonRay Source Override is off: the shading with its lines, as MoonRay itself gives it.
            entity = dict(entity, parameters={k: v for k, v in entity['parameters'].items() if k != 'output_mode'})
        if entity['class'] == 'ToonDisplayFilter' and 'ink_color' in entity['parameters'] and not toon_ink_color():
            # The MoonRay Source Override is off: black lines, as MoonRay draws them.
            entity = dict(entity, parameters={k: v for k, v in entity['parameters'].items() if k != 'ink_color'})
        if entity['class'] == 'ToonDisplayFilter' and toon_close_gaps():
            entity = dict(entity, parameters=dict(entity['parameters'], close_line_gaps=True))
        if entity['class'] == 'ToonDisplayFilter' and toon_smooth_lines():
            entity = dict(entity, parameters=dict(entity['parameters'], smooth_lines=True))
        inputs = FILTER_INPUTS.get(entity['class'])
        if not complete or not inputs or catalog()[entity['class']]['category'] != 'displayfilter':
            result.append(entity)
            continue
        parameters, missing = dict(entity['parameters']), []
        for key in FILTER_NEEDS.get(entity['class'], tuple(inputs)):
            if parameters.get(key):
                continue
            if inputs[key] is None:
                missing.append(key)
                continue
            parameters[key] = inputs[key]
            warnings.append('Display filter %s had no %s input; it takes %s. Choose another in its Properties.' % (entity['name'], key, inputs[key]))
        if missing:
            warnings.append('Display filter %s is left out: it needs its %s input, which no output of the render gives. '
                            'Set it in its Properties.' % (entity['name'], ', '.join(missing)))
            continue
        result.append(dict(entity, parameters=parameters) if parameters != entity['parameters'] else entity)
    return result


def display_filters(scene):
    """The scene's display filters the runtime has (all of them, where it is not said which it has)."""
    available = scene.get('_display_filter_classes')
    return [e for e in checked(scene) if catalog()[e['class']]['category'] == 'displayfilter' and (available is None or e['class'] in available)]


def missing_display_filters(scene):
    """The scene's display filters the runtime does not have, by item name."""
    available = scene.get('_display_filter_classes')
    if available is None:
        return []
    return [e['name'] for e in checked(scene) if catalog()[e['class']]['category'] == 'displayfilter' and e['class'] not in available]


def output_names(custom_aovs=()):
    """The render's outputs a display filter can take in, as they are offered: the beauty, the AOVs, then the
    outputs of the Outputs window (the Cryptomattes are no picture to filter)."""
    from . import options
    return (['Beauty'] + [label for label, _, _ in options.AOVS.values()]
            + [v['name'] for v in custom_aovs if v.get('kind') != 'cryptomatte' and v.get('name')])


def input_attributes(name, custom_aovs=()):
    """The RenderOutput attributes of an output a display filter takes in, by the name it was picked by."""
    from . import options, outputs
    if name.lower() == 'beauty':
        return {'result': 0}
    for key, (label, attributes, _) in options.AOVS.items():
        if name in (key, label):
            return dict(attributes)
    for entry in outputs.values(list(custom_aovs)):
        if entry['name'] == name and entry['kind'] != 'cryptomatte':
            attributes = outputs.attributes(entry)
            for key in ('file_part', 'channel_name', 'channel_format'):
                attributes.pop(key, None)
            return attributes
    raise ValueError('A display filter takes in %s, which is no output of the render' % name)


def filter_inputs(scene):
    """The outputs the scene's display filters take in, by name, in a steady order."""
    filters = display_filters(scene)
    names = {e['name'] for e in filters} | {e['identity'] for e in filters}
    used = []
    for entity in filters:
        attributes = catalog()[entity['class']]['attributes']
        for key, authored in sorted(entity['parameters'].items()):
            if attributes[key].get('interface') == 'RENDEROUTPUT' and authored not in names and authored not in used:
                used.append(authored)
    return used


def lines_colour(entity):
    """The ink colour of a Toon display filter that gives its lines alone (Output Mode Lines only: white on black, how
    much of each pixel the lines cover), or None for any other filter. Saved, its picture is the lines in that colour
    with what they cover as alpha (issue 134). Black where the Toon lines in a colour override is off."""
    if entity.get('class') != 'ToonDisplayFilter':
        return None
    parameters = entity.get('parameters') or {}
    try:
        if int(parameters.get('output_mode') or 0) != 1 or not toon_lines_apart():
            return None
    except (TypeError, ValueError):
        return None
    colour = parameters.get('ink_color') if toon_ink_color() else None
    try:
        values = [float(v) for v in (colour.split() if isinstance(colour, str) else colour)][:3] if colour is not None else []
    except (TypeError, ValueError):
        values = []
    return tuple(values) if len(values) == 3 else (0.0, 0.0, 0.0)


def ink_lines(snapshot, key):
    """lines_colour of the display filter whose buffer is key, or None."""
    for entity in (snapshot or {}).get('entities') or []:
        if entity.get('class') == 'ToonDisplayFilter' and filter_key(entity) == filter_buffer(key):
            return lines_colour(entity)
    return None


def filter_key(entity):
    """The buffer a display filter is in the preview."""
    import re
    return FILTER_PREFIX + re.sub(r'[^A-Za-z0-9]+', '_', entity['identity'])


def denoised_key(key):
    """The buffer of a display filter's picture over the denoised beauty, key being the one the render makes."""
    return DENOISED_PREFIX + key


def over_denoised(key):
    """Whether a buffer is a display filter's picture over the denoised beauty."""
    return str(key).startswith(DENOISED_PREFIX + FILTER_PREFIX)


def filter_buffer(key):
    """The buffer the render makes of the display filter whose picture a buffer is, whether that one or the one over the
    denoised beauty; None for any other buffer."""
    key = str(key)
    if over_denoised(key):
        return key[len(DENOISED_PREFIX):]
    return key if key.startswith(FILTER_PREFIX) else None


def filter_output(entity):
    """The RenderOutput attributes that make a display filter's picture."""
    from .outputs import Raw
    return {'result': 15, 'display_filter': Raw('%s(%s)' % (entity['class'], _string('/modo/entity/' + entity['identity'])))}


def lens(scene):
    """The lens of the camera the scene is rendered through, as the display filters that read the camera take it: its film's
    width and focal length in mm, its f-stop and its focus distance. None for a camera with no such lens (an orthographic,
    fisheye or spherical one)."""
    entity = render_camera(scene)
    if entity is not None:
        if entity['class'] not in PERSPECTIVE_CAMERAS:
            return None
        return tuple(float(value(entity, key)) for key in ('film_width_aperture', 'focal', 'dof_aperture', 'dof_focus_distance'))
    camera = scene.get('camera') or {}
    if camera.get('projection', 'persp') == 'ortho':
        return None
    return tuple(float(camera.get(key, default)) for key, default in (('film_mm', 36.0), ('focal_mm', 50.0), ('f_stop', 4), ('focus_distance', 4)))


def told_the_camera(entity, scene):
    """A display filter that would read the camera, told here what it reads there: a dwVintageFilter the film's width (its
    grain and halation are sized by it; 36 mm where the camera has none), a depth of field filter the lens. XPU2 runs the
    filters where there is no camera to read (aov_display.h), as does the program that runs them over finished pictures
    (denoised_filters): the grain was 36 mm film's, and the depth of field filter ended XPU2 ("Assertion `camera' failed",
    0.6.4.1 and before)."""
    parameters = entity['parameters']
    if entity['class'] == 'VintageFilter' and not parameters.get('film_width_mm'):
        held = lens(scene)
        if held:
            return dict(entity, parameters=dict(parameters, film_width_mm=min(250.0, held[0])))
    if entity['class'] == 'DofDisplayFilter' and parameters.get('use_camera_attributes', True):
        held = lens(scene)
        # A camera with none of these (MoonRay stops at one): the filter's own settings.
        read = dict(zip(('focal_length', 'aperture', 'focus_distance'), held[1:])) if held else {}
        return dict(entity, parameters=dict(parameters, use_camera_attributes=False, **read))
    return entity


def emit_display_filters(scene, lines):
    """Every display filter of the scene, each as it was set, told what it would read off the camera (told_the_camera)."""
    entities = checked(scene)
    for entity in entities:
        if catalog()[entity['class']]['category'] == 'displayfilter':
            lines += block(entities, told_the_camera(entity, scene))[1]


# A dwVintageCamera's places for filters in front of its lens.
FRONT_FILTERS = ('front_filter', 'front_filter_2', 'front_filter_3', 'front_filter_4')
# What its glass is made from, and that of each dwVintageFilter in front of it (vintage/vintage_ray.inc, configureLens).
VINTAGE_LENS = ('lens_model', 'dof_aperture', 'dof_focus_distance', 'lens_haze', 'lens_dust', 'iris_rotation', 'vignette_compensation',
                'hood_length', 'hood_rear_diameter', 'hood_front_diameter', 'physical_exposure', 'lens_dispersion')
VINTAGE_GLASS = ('ring_diameter', 'mount_depth', 'diffusion', 'glass_thickness', 'glass_spacing', 'reflection_scale', 'transmission',
                 'diffusion_profile', 'ghosts')


def vintage_lens(entity, among, note):
    """A dwVintageCamera's lens for a renderer that is not given the scene as text (MoonLightIPR: moonlightipr_scene.vintage_lens):
    its VINTAGE_LENS settings, and under 'filters' the VINTAGE_GLASS of each dwVintageFilter in front of it, found among the
    scene's items, in the order the light meets them. note(what) is told of a filter that is not there."""
    held = {key: value(entity, key) for key in VINTAGE_LENS}
    low, high = limits('VintageCamera', 'dof_aperture')
    held.update(dof_aperture=min(high, max(low, float(held['dof_aperture']))), filters=[])
    for name in filter(None, map(entity['parameters'].get, FRONT_FILTERS)):
        found = [e for e in among if e['class'] == 'VintageFilter' and name in (e['name'], e['identity'])]
        if len(found) == 1:
            held['filters'].append({key: value(found[0], key) for key in VINTAGE_GLASS})
        else:
            note('the front filter %s, %s,' % (name, 'the name of more than one' if found else 'which is not a *dwVintageFilter'))
    return held


# An output that is never rendered, for the picture a dwVintageFilter wants and one that is only glass has no use for.
NO_PICTURE = '/modo/displayfilter/none'


def emit_front_filters(scene, lines):
    """The dwVintageFilters in front of the lens the scene is rendered through, each as it was set, for a text that writes no
    display filter (a preview that shows another buffer). Only named by the camera, they were made up by MoonRay with
    nothing set, and the glass did nothing until the film itself was looked at (2026-12-24)."""
    camera = traced_vintage(scene)
    if camera is None:
        return
    worn = {camera['parameters'].get(key) for key in FRONT_FILTERS} - {None, ''}
    entities = checked(scene)
    held = [e for e in entities if e['class'] == 'VintageFilter' and worn & {e['name'], e['identity']}]
    if held:
        lines += ['RenderOutput(%s) {' % _string(NO_PICTURE), '  ["active"] = false,', '}']
    from .film_told import SETTINGS
    for entity in held:
        # Without its picture: that may be another filter's, which is not written here either. Nor what its film is set to, no part
        # of the glass: another stock leaves this text as it is (panel._films_alone).
        glass = dict(entity, parameters={key: v for key, v in entity['parameters'].items() if key != 'input' and key not in SETTINGS})
        lines += block(entities, glass, (('input', 'RenderOutput(%s)' % _string(NO_PICTURE)),))[1]


def shadow_receiver_references(scene, identities):
    """References to the actual exported geometry for native receiver targets."""
    from .rdla import string
    result = []
    if not identities:
        return result
    for entity in checked(scene):
        if entity['identity'] not in identities or catalog()[entity['class']]['category'] != 'geometry':
            continue
        kind = entity['class']
        if entity['parameters'].get('modo_volume') and kind in ('BoxGeometry', 'SphereGeometry'):
            kind = 'RdlMeshGeometry'
        result.append('%s(%s)' % (kind, string('/modo/entity/' + entity['identity'])))
        if entity.get('attributes'):
            result.append('RdlInstancerGeometry(%s)' % string('/modo/entity/%s/holder' % entity['identity']))
    return result


def volume_shapes(scene):
    """MoonRay boxes and spheres that hold a volume, as Cryptomatte names them (cryptomatte.labels)."""
    return [{'name': entity['name'], 'identity': entity['identity'], 'material': entity['parameters'].get('modo_material', ''),
             'volume': True} for entity in checked(scene)
            if entity['parameters'].get('modo_volume') and entity['class'] in ('BoxGeometry', 'SphereGeometry')]


def emit_geometry(scene, materials, lines, crypto=False):
    """Volume shaders, then the shapes, each assigned its material and whatever fills it."""
    from .rdla import string
    entities = checked(scene)
    for entity in entities:
        if catalog()[entity['class']]['category'] == 'volume':
            # A rain volume reads its drops' optics from the kit's table (Rainbows in rain), wherever it is installed.
            extra = (('rainbow_table', string(str(rainbow_table()))),) if entity['class'] == 'RainVolume' and 'rainbow_table' not in entity['parameters'] else ()
            if entity['class'] == 'RainVolume':
                # Its curtain and sun, for Infinite Depth, Hide Drops and Feather (rain_overlay); an iridescent cloud's
                # frame is its depth block's unit cube (cloud_as_rain).
                from .rdla import vector
                held = rain_overlay(entity, scene.get('lights') or [])
                if entity.get('cloud', {}).get('to_unit'):
                    held['curtain_to_local'] = entity['cloud']['to_unit']
                extra += (('curtain_to_local', '{%s}' % ', '.join('%r' % float(v) for v in held['curtain_to_local'])),
                          ('curtain_half', vector(held['curtain_half'])), ('sun_direction', vector(held['sun_direction'])),
                          ('sun_irradiance', vector(held['sun_irradiance'], 'Rgb')))
            lines += block(entities, entity, extra)[1]
    for entity in entities:
        # An iridescent cloud (cloud_as_rain): its VDB where the item stands, filled with its droplets.
        if not (entity['class'] == 'RainVolume' and entity.get('cloud', {}).get('model')):
            continue
        from .rdla import node_matrix
        name = 'VdbGeometry(%s)' % string('/modo/entity/%s/cloud' % entity['identity'])
        lines += [name + ' {', '  ["model"] = %s,' % string(entity['cloud']['model']),
                  '  ["density_grid"] = %s,' % string(entity['cloud']['density_grid']),
                  '  ["node_xform"] = %s,' % node_matrix(dict(matrix=entity.get('matrix', IDENTITY), **(
                      {'matrix_close': entity['matrix_close']} if entity.get('matrix_close') else {}))), '}',
                  'table.insert(geometries, %s)' % name,
                  'table.insert(assignments, {%s, "", (objectLightSets[%s] or lightSet), %s})' % (
                      name, string(entity['identity']), reference(entities, entity['name'], 'VOLUME', entity['name'] + '.cloud'))]
    for entity in rain_curtains(entities):
        # A rain volume's own curtain (rain_curtain): a mesh where the item stands, filled with the rain, no surface.
        from .rdla import node_matrix
        vertices, faces = rain_curtain(entity)
        name = 'RdlMeshGeometry(%s)' % string('/modo/entity/%s/curtain' % entity['identity'])
        lines += [name + ' {', '  ["node_xform"] = %s,' % node_matrix(dict(matrix=entity.get('matrix', IDENTITY), **(
                      {'matrix_close': entity['matrix_close']} if entity.get('matrix_close') else {}))),
                  '  ["vertex_list_0"] = {%s},' % ', '.join('Vec3(%r, %r, %r)' % tuple(float(v) for v in vertex) for vertex in vertices),
                  '  ["vertices_by_index"] = {%s},' % ', '.join(str(index) for face in faces for index in face),
                  '  ["face_vertex_count"] = {%s},' % ', '.join(str(len(face)) for face in faces),
                  '  ["is_subd"] = false,', '}',
                  'table.insert(geometries, %s)' % name,
                  'table.insert(assignments, {%s, "", (objectLightSets[%s] or lightSet), %s})' % (
                      name, string(entity['identity']), reference(entities, entity['name'], 'VOLUME', entity['name'] + '.curtain'))]
    for entity in entities:
        if catalog()[entity['class']]['category'] != 'geometry':
            continue
        held = []
        if entity.get('attributes'):
            # What the shape carries for its material to read.
            from . import primitive_attributes
            held = primitive_attributes.emit('/modo/entity/%s/attribute' % entity['identity'], [entity['attributes']], lines)
        name, body = block(entities, entity)
        if entity['parameters'].get('modo_volume') and entity['class'] in ('BoxGeometry', 'SphereGeometry'):
            # MoonRay fills a mesh with a volume but not its own box or sphere, in which nothing shows. A shape that
            # holds one is therefore written as the mesh of that shape.
            from .rdla import node_matrix
            vertices, faces = box(value(entity, 'size')) if entity['class'] == 'BoxGeometry' else sphere(float(value(entity, 'radius')))
            name = 'RdlMeshGeometry(%s)' % string('/modo/entity/' + entity['identity'])
            body = [name + ' {', '  ["node_xform"] = %s,' % node_matrix(dict(matrix=entity.get('matrix', IDENTITY), **(
                        {'matrix_close': entity['matrix_close']} if entity.get('matrix_close') else {}))),
                    '  ["vertex_list_0"] = {%s},' % ', '.join('Vec3(%r, %r, %r)' % tuple(float(v) for v in vertex) for vertex in vertices),
                    '  ["vertices_by_index"] = {%s},' % ', '.join(str(index) for face in faces for index in face),
                    '  ["face_vertex_count"] = {%s},' % ', '.join(str(len(face)) for face in faces),
                    '  ["is_subd"] = false,', '}']
            if crypto:
                # The fog's IDs, read by MoonRay for its mattes (cryptomatte.volumes).
                from . import cryptomatte
                if cryptomatte.volumes():
                    shape = next(s for s in volume_shapes(scene) if s['identity'] == entity['identity'])
                    body.insert(-1, '  ["primitive_attributes"] = {%s},' % ', '.join(cryptomatte.userdata_set(shape, lines, scene)))
        tag = entity['parameters'].get('modo_material', '')
        if tag not in materials:
            tag = ''
        owner=string(entity['identity'])
        linked_light='(objectLightSets[%s] or materialLightSets[%s] or lightSet)' % (owner,string(tag))
        parts = [name, '""', 'materials[%s]' % string(tag), linked_light]
        if entity['parameters'].get('modo_volume') and not entity['parameters'].get('modo_material'):
            # A shape that holds a volume and was given no material is the volume alone: with the scene's
            # default surface on it, a cloud renders as the solid box it sits in.
            parts = [name, '""', linked_light]
        if entity['parameters'].get('modo_volume'):
            parts.append(reference(entities, entity['parameters']['modo_volume'], 'VOLUME', entity['name'] + '.volume'))
        lines += body + ['table.insert(geometries, %s)' % name, 'table.insert(assignments, {%s})' % ', '.join(parts)]
        for table in ('objectShadowSets','objectShadowReceiverSets','objectLightFilterSets'):
            linked='(%s[%s] or %s[%s])' % (table,owner,table.replace('object','material',1),string(tag))
            lines.append('if %s then table.insert(assignments[#assignments], %s) end' % (linked,linked))
        if held:
            # MoonRay's own shapes take such values only from an instancer, so the shape is given one that puts it
            # once where it stands. A shape an instancer repeats is not in the picture a second time on its own.
            holder = 'RdlInstancerGeometry(%s)' % string('/modo/entity/%s/holder' % entity['identity'])
            lines += [holder + ' {', '  ["method"] = 2,', '  ["references"] = {%s},' % name, '  ["use_reference_xforms"] = true,',
                      '  ["use_reference_attributes"] = true,', '  ["xform_list"] = {Mat4(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)},',
                      '  ["primitive_attributes"] = {%s},' % ', '.join(held), '}',
                      'table.insert(geometries, %s)' % holder, 'table.insert(assignments, {%s, "", nil, %s})' % (holder,linked_light)]
            for table in ('objectShadowSets','objectShadowReceiverSets','objectLightFilterSets'):
                linked='(%s[%s] or %s[%s])' % (table,owner,table.replace('object','material',1),string(tag))
                lines.append('if %s then table.insert(assignments[#assignments], %s) end' % (linked,linked))


def render_camera(scene):
    """The camera entity the scene is rendered through, if one says so."""
    chosen = [e for e in checked(scene) if catalog()[e['class']]['category'] == 'camera' and e['parameters'].get('modo_render_camera')]
    if len(chosen) > 1:
        raise ValueError('More than one MoonRay camera is set to render: ' + ', '.join(e['name'] for e in chosen))
    return chosen[0] if chosen else None


def camera_lines(scene, entity):
    """The scene's camera, as this entity: the shutter comes from the scene, the rest from the item."""
    from .rdla import number, string
    entities = checked(scene)
    steps = scene.get('motion_steps', [-.25, .25])
    shutter = [(key, number(steps[i])) for key, i in (('mb_shutter_open', 0), ('mb_shutter_close', -1)) if key not in entity['parameters']]
    # As near as a Modo camera sees (rdla.py): left at MoonRay's 1, what is nearer than a metre was cut away, and a camera
    # inside that metre of a surface looked at its dark inside, a black picture.
    if entity['class'] in VIEWED_CAMERAS and 'near' not in entity['parameters']:
        shutter = shutter + [('near', number(CAMERA_NEAR))]
    target = entity['parameters'].get('geometry')
    if entity['class'] == 'BakeCamera' and not any(target in (e['name'], e['identity']) and catalog()[e['class']]['category'] == 'geometry' for e in entities):
        # What it bakes is a Modo mesh, which the scene's text names only once the meshes are written.
        from .bake import placeholder
        entity = dict(entity, parameters={key: held for key, held in entity['parameters'].items() if key != 'geometry'})
        shutter = shutter + [('geometry', placeholder(target or ''))]
    if entity['class'] == 'BakeCamera' and not entity['parameters'].get('normal_map'):
        # MoonRay's bake camera only forgets a normal map it never had when it is given a name that differs from
        # none; left with none, it reads one that is not there and stops. A name with no file behind it is asked
        # for, not found, and the surface's own normals are used, which is what no normal map means.
        shutter = shutter + [('normal_map', string('modo-no-normal-map'))]
    kind = entity['class']
    if kind == 'TiltShiftCamera' and not tilt_shift():
        # The MoonRay Source Override off: MoonRay as its source has it, which has no tilt-shift camera. A perspective
        # camera in its place, with the same lens and shift, its plane of focus square to the view.
        kind = 'PerspectiveCamera'
        entity = dict(entity, parameters={key: held for key, held in entity['parameters'].items() if key not in TILT_ATTRIBUTES})
    lines = block(entities, entity, shutter)[1]
    # The rest of the scene file knows the camera by this name.
    lines[0] = 'local camera = %s(%s) {' % (kind, string('/modo/camera'))
    return lines


def tilt_shift():
    """Whether a tilt-shift camera renders as one: the MoonRay Source Override (native.tilt_shift), on unless switched off."""
    from .native import tilt_shift as switched
    return switched()


# ---- MoonLightIPR ------------------------------------------------------------------------------

def camera_view(camera, entity, matrix, note, among=()):
    """The scene's camera as MoonLightIPR is to look through a MoonRay camera item: from the item's own place, by its own
    lens and settings. None for a camera it has no reading of. note(what) records what is left out; among: the scene's items,
    for those the camera names."""
    import math
    name = entity['class']
    view = dict(camera, matrix=matrix, dof=False, film_offset=[0.0, 0.0], pixel_aspect=1.0, projection_values=[0.0, 0.0, 0.0, 0.0])
    view.pop('matrix_close', None)
    view.pop('focal_mm_close', None)
    if name == 'VintageCamera':
        # Its lens, which MoonLightIPR traces glass by glass as MoonRay does. The rest of the view is the prime's framing, all
        # there is with Trace vintage optics off, and a thin lens as wide, which a MoonLightIPR that does not trace glass
        # draws in its place (moonlightipr_session.traces_glass).
        if value(entity, 'dof'):
            view['vintage'] = vintage_lens(entity, among, note)
        wide = vintage_prime(value(entity, 'lens_model'))[2]
        entity = dict(entity, parameters=dict(entity['parameters'], bokeh=False, bokeh_angle=0., stereo_view=0,
                                              dof_aperture=max(wide, value(entity, 'dof_aperture'))))
    # Its clipping planes, as MoonRay is given them (camera_lines: near as near as a Modo camera sees unless set).
    if 'near' in catalog()[name]['attributes']:
        view.update(near=float(entity['parameters'].get('near', CAMERA_NEAR)), far=float(value(entity, 'far')))
    if entity.get('matrix_close'):
        # Moving while the shutter is open (motion.apply_motion), where the item stands as it closes, as MoonRay blurs
        # it (block's node_xform): the spherical camera made for a Modo Spherical Map or VR camera did not blur here.
        view['matrix_close'] = list(entity['matrix_close'])
    if name in PERSPECTIVE_CAMERAS + ('OrthographicCamera',):
        film = float(value(entity, 'film_width_aperture'))
        offset = [float(value(entity, 'horizontal_film_offset')), float(value(entity, 'vertical_film_offset'))]
        view.update(film_offset=offset, pixel_aspect=float(value(entity, 'pixel_aspect_ratio')))
        if name == 'OrthographicCamera':
            # As wide as its film, in the scene's units.
            view.update(projection='ortho', ortho_width=film)
            return view
        view.update(projection='persp', focal_mm=float(value(entity, 'focal')), film_mm=film)
        if value(entity, 'dof'):
            # MoonRay's dof_aperture is an f-stop, as Modo's is.
            view.update(dof=True, f_stop=float(value(entity, 'dof_aperture')), focus_distance=float(value(entity, 'dof_focus_distance')),
                        iris_blades=int(value(entity, 'bokeh_sides')) if value(entity, 'bokeh') else 0,
                        iris_rotation=math.radians(float(value(entity, 'bokeh_angle'))))
            if value(entity, 'bokeh') and entity['parameters'].get('bokeh_image'):
                # Its shape is the image's (moonlightipr_scene.bokeh_values), turned as the blades are.
                view['bokeh_image'] = str(entity['parameters']['bokeh_image'])
            if name == 'TiltShiftCamera' and float(value(entity, 'lens_tilt')) and tilt_shift():
                # Its tilted lens: the plane of focus leans as MoonRay's TiltShiftCamera leans it (moonlightipr_scene).
                view.update(lens_tilt=float(value(entity, 'lens_tilt')), tilt_direction=float(value(entity, 'tilt_direction')))
        eye = int(value(entity, 'stereo_view') or 0)
        if eye in (1, 2):
            # The eye it renders, moved to as MoonRay moves it (stereo.placed).
            view['stereo'] = {'eye': 'left' if eye == 1 else 'right', 'interocular': float(value(entity, 'stereo_interocular_distance')),
                              'convergence': float(value(entity, 'stereo_convergence_distance'))}
        return view
    if name == 'DomeMaster3DCamera':
        # Its rays are a spherical camera's (DomeMaster3DCamera.cc): across and up the picture by its two fields of
        # view, about the middle. A flipped ray is the same picture mirrored.
        across = math.radians(float(value(entity, 'FOV_horizontal_angle'))) * (-1.0 if value(entity, 'flip_ray_x') else 1.0)
        up = math.radians(float(value(entity, 'FOV_vertical_angle'))) * (-1.0 if value(entity, 'flip_ray_y') else 1.0)
        eye = int(value(entity, 'stereo_view') or 0)
        if eye in (1, 2):
            # The eye it renders (moonlightipr_scene.dome_eye): off the middle by half the interocular distance, turned
            # with each ray about the up axis, its rays meeting the middle's at the convergence distance; the distance
            # scaled at each pixel by its interocular distance map's red (scene form 'i'). Its head tilt map MoonRay
            # itself does not read (DomeMaster3DCamera.cc keeps it under #if 0).
            view['dome_stereo'] = {'eye': 'left' if eye == 1 else 'right', 'flip_x': bool(value(entity, 'flip_ray_x')),
                                   'interocular': float(value(entity, 'stereo_interocular_distance')),
                                   'convergence': float(value(entity, 'stereo_convergence_distance'))}
            if entity['parameters'].get('interocular_distance_map_file_name'):
                view['dome_stereo']['separation_map'] = str(entity['parameters']['interocular_distance_map_file_name'])
        view.update(projection='spherical', projection_values=[up, -up / 2, across, -across / 2])
        if value(entity, 'zenith_mode'):
            # Zenith mode (DomeMaster3DCamera::createDirection): the dome looks up its own up axis. Its ray for a place
            # is the other mode's (x, y, z) as (x, z, -y) in the camera's space: the same picture through axes turned a
            # quarter about the right one, up becoming the back, the back down.
            view = turned(view, lambda right, up, back: (right, [-v for v in back], up))
        return view
    lens = camera_projection(entity)
    if lens is None:
        return None
    if lens.pop('inside_out', False):
        # Inside Out (SphericalCamera::createRayImpl) at no offset radius: each ray the other way, from the middle.
        # -d is d through axes turned half about the up axis (right and back reversed) with the latitude reversed.
        lens['projection_values'] = [-lens['projection_values'][0], -lens['projection_values'][1]] + lens['projection_values'][2:]
        view = turned(view, lambda right, up, back: ([-v for v in right], up, [-v for v in back]))
    view.update(lens)
    return view


def turned(view, axes):
    """The view with its camera's axes as axes(right, up, back) gives them (rows 0-2 of each matrix), its place kept."""
    def turn(matrix):
        matrix = [float(v) for v in matrix]
        right, up, back = axes(matrix[0:3], matrix[4:7], matrix[8:11])
        matrix[0:3], matrix[4:7], matrix[8:11] = list(right), list(up), list(back)
        return matrix
    return dict(view, **{key: turn(view[key]) for key in ('matrix', 'matrix_close') if view.get(key)})


def camera_projection(entity):
    """How MoonLightIPR is to look through a MoonRay camera item: a projection and its numbers, as
    MoonRay works them out, or None for a camera it has no reading of."""
    import math
    name = entity['class']
    if name == 'FisheyeCamera':
        return {'projection': 'fisheye', 'projection_values': [float(int(value(entity, 'mapping'))), float(int(value(entity, 'format'))),
                                                                float(value(entity, 'zoom')), math.radians(float(value(entity, 'fov'))) / 2]}
    if name == 'SphericalCamera':
        zoom = 30.0 / max(1e-6, float(value(entity, 'focal')))
        low, high = math.radians(float(value(entity, 'min_latitude'))), math.radians(float(value(entity, 'max_latitude')))
        middle = (low + high) / 2 + math.radians(float(value(entity, 'latitude_zoom_offset')))
        latitude = [zoom * (high - low), middle + (low - middle) * zoom]
        # Inside Out turns each ray about (camera_view); its offset radius, which MoonRay reads with Inside Out alone,
        # starts each ray that far out along its way, turned back: MoonLightIPR's camera does both (scene form 'i';
        # before it, such a camera was not drawn).
        inside_out = bool(value(entity, 'inside_out'))
        radius = float(value(entity, 'offset_radius') or 0) if inside_out else 0.0
        if [float(value(entity, key)) for key in ('min_latitude', 'max_latitude', 'min_longitude', 'max_longitude')] == [-90.0, 90.0, -180.0, 180.0]:
            # MoonRay keeps its earlier convention for the whole sphere: the view axis is in the
            # middle of the picture.
            low, high = -1.5 * math.pi, .5 * math.pi
        else:
            low, high = math.radians(float(value(entity, 'min_longitude'))), math.radians(float(value(entity, 'max_longitude')))
        middle = (low + high) / 2 + math.radians(float(value(entity, 'longitude_zoom_offset')))
        if radius and math.isfinite(radius):
            return {'projection': 'spherical', 'projection_values': latitude + [zoom * (high - low), middle + (low - middle) * zoom],
                    'inside_out_radius': radius}
        return {'projection': 'spherical', 'projection_values': latitude + [zoom * (high - low), middle + (low - middle) * zoom],
                **({'inside_out': True} if inside_out else {})}
    return None


def box(size):
    x, y, z = (v / 2 for v in size)
    vertices = [[sx * x, sy * y, sz * z] for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1)]
    return vertices, [[0, 1, 3, 2], [4, 6, 7, 5], [0, 4, 5, 1], [2, 3, 7, 6], [0, 2, 6, 4], [1, 5, 7, 3]]


def sphere(radius, segments=48, rings=24):
    vertices = [[radius * math.sin(math.pi * r / rings) * math.cos(2 * math.pi * s / segments), radius * math.cos(math.pi * r / rings),
                 radius * math.sin(math.pi * r / rings) * math.sin(2 * math.pi * s / segments)] for r in range(rings + 1) for s in range(segments)]
    faces = [[r * segments + s, r * segments + (s + 1) % segments, (r + 1) * segments + (s + 1) % segments, (r + 1) * segments + s]
             for r in range(rings) for s in range(segments)]
    return vertices, faces


def clipped_sphere(radius, zmin=-1.0, zmax=1.0, phi_max=360.0, segments=48, rings=24):
    """MoonRay's SphereGeometry as a mesh (geom prim Sphere): its pole along z, cut to zmin..zmax (held to the radius)
    and swept phi_max degrees from +x towards +y; its faces facing out; and its UVs, MoonRay's st (phi / phi max, and
    theta from the cut at zmin to the one at zmax), at each corner. Returns (vertices, faces, uvs)."""
    radius = abs(radius) or 1.0
    low, high = (max(-radius, min(radius, v)) for v in (min(zmin, zmax), max(zmin, zmax)))
    theta_min, theta_max = math.acos(low / radius), math.acos(high / radius)
    sweep = math.radians(max(0.0, min(360.0, phi_max)))
    if sweep <= 0 or theta_min <= theta_max:
        return [], [], []
    whole = sweep >= 2 * math.pi - 1e-9
    columns = max(3, int(round(segments * sweep / (2 * math.pi))))
    rows = max(1, int(round(rings * (theta_min - theta_max) / math.pi)))
    across = columns if whole else columns + 1
    vertices = []
    for r in range(rows + 1):
        theta = theta_min + (theta_max - theta_min) * r / rows
        for c in range(across):
            phi = sweep * c / columns
            vertices.append([radius * math.sin(theta) * math.cos(phi), radius * math.sin(theta) * math.sin(phi), radius * math.cos(theta)])
    faces, uvs = [], []
    for r in range(rows):
        for c in range(columns):
            nxt = (c + 1) % across
            # From theta_min up towards +z, and round with phi: (r, c), (r, c + 1), (r + 1, c + 1), (r + 1, c) faces out.
            faces.append([r * across + c, r * across + nxt, (r + 1) * across + nxt, (r + 1) * across + c])
            uvs += [(c / columns, r / rows), ((c + 1) / columns, r / rows), ((c + 1) / columns, (r + 1) / rows), (c / columns, (r + 1) / rows)]
    return vertices, faces, uvs


# MoonRay's geometry visibility switches as a Modo mesh's (moonlightipr_scene.seen_by): camera, indirect, reflection,
# refraction, subsurface, shadow, each on where any of MoonRay's switches for it is.
VISIBILITY = (('visible_in_camera',), ('visible_diffuse_reflection', 'visible_diffuse_transmission'),
              ('visible_glossy_reflection', 'visible_mirror_reflection'), ('visible_glossy_transmission', 'visible_mirror_transmission'),
              (), ('visible_shadow',))


def shape_settings(entity, mesh, label, warnings):
    """A Box or Sphere geometry's visibility, reversed normals and sidedness, on its mesh for MoonLightIPR."""
    params = entity.get('parameters') or {}

    def switch(key):
        held = params.get(key, True)
        return held.strip().lower() not in ('0', 'false') if isinstance(held, str) else bool(held)
    shown = [any(switch(key) for key in keys) if keys else True for keys in VISIBILITY]
    if not all(shown):
        mesh['visibility'] = shown
    if switch('reverse_normals') if 'reverse_normals' in params else False:
        mesh['faces'] = [list(reversed(face)) for face in mesh['faces']]
        if mesh.get('uvs'):
            corners, start, flipped = mesh['uvs'], 0, []
            for face in mesh['faces']:
                flipped += list(reversed(corners[start:start + len(face)]))
                start += len(face)
            mesh['uvs'] = flipped
    try:
        sided = int(float(params.get('side_type', 0)))
    except (TypeError, ValueError):
        sided = 0
    if sided == 1:
        warnings.append('MoonLightIPR draws %s two-sided (its Side Type is single-sided in MoonRay).' % label)


def even_fog(entities, name):
    """The volume of that name as an even fog: what it stops in a unit of distance, what of that it scatters on, what
    it gives off and which way it scatters. None unless it is a BaseVolume with one value all through, without ramps."""
    from .working_space import color as working_color
    rain = next((e for e in entities if name in (e['name'], e['identity']) and e['class'] == 'RainVolume'), None)
    if rain is not None:
        return rain_fog(rain)
    found = next((e for e in entities if name in (e['name'], e['identity']) and e['class'] == 'BaseVolume'), None)
    if found is None or value(found, 'use_attenuation_ramp') or value(found, 'use_diffuse_ramp') or found['parameters'].get('densities'):
        return None
    white = [1.0, 1.0, 1.0]
    stops = [float(v) for v in (value(found, 'attenuation_color') or white)]
    if value(found, 'invert_attenuation_color'):
        stops = [1.0 - v for v in stops]
    strength = float(value(found, 'attenuation_intensity')) * float(value(found, 'attenuation_factor'))
    return {'extinction': [max(0.0, v) * strength for v in working_color(stops)],
            'albedo': working_color([float(v) for v in (value(found, 'diffuse_color') or white)]),
            'emission': [v * float(value(found, 'emission_intensity')) for v in working_color([float(v) for v in (value(found, 'emission_color') or [0.0] * 3)])],
            'anisotropy': float(value(found, 'anisotropy') or 0.0)}


def rain_curtain(entity):
    """A rain volume's own curtain of rain (the user, 2026-12-09: the box in the entity, and thin): a box of its curtain
    size about where the item stands, (vertices, faces)."""
    size = [max(1e-4, float(v)) for v in (value(entity, 'modo_size') or [2000.0, 1000.0, 200.0])]
    return box(size)


def rain_overlay(entity, lights):
    """What a rain volume's curtain needs beyond its own settings (rainbow/rain_overlay.h; the user, 2026-12-10: Infinite
    Depth, Hide Drops and Feather): render space to the curtain's own (12 numbers, 3x4 rows, p' = R p + t), its half
    sizes, and toward its sun with the sun's irradiance (a MoonRay light is normalised: colour times intensity), the
    sun's colour in the working space. None for the sun where it has none (its overlay then shows nothing)."""
    from .render_booleans import inverse
    from .working_space import color as working_color
    matrix = [float(v) for v in (entity.get('matrix') or IDENTITY)]
    try:
        n = inverse(matrix)
    except ValueError:
        n = list(IDENTITY)
    # The kit's matrices take row vectors (p' = p M); the curtain's frame for a column vector is the inverse's transpose.
    to_local = [n[0], n[4], n[8], n[12], n[1], n[5], n[9], n[13], n[2], n[6], n[10], n[14]]
    size = [max(1e-4, float(v)) for v in (value(entity, 'modo_size') or [2000.0, 1000.0, 200.0])]
    sun, _ = rain_sun(entity, lights)
    direction, irradiance = (0.0, 1.0, 0.0), (0.0, 0.0, 0.0)
    if sun is not None:
        m = [float(v) for v in (sun.get('matrix') or IDENTITY)]
        z = (m[8], m[9], m[10])  # a directional light shines down its -Z: its +Z is toward the sun
        length = math.sqrt(sum(v * v for v in z)) or 1.0
        direction = tuple(v / length for v in z)
        intensity = float(sun.get('intensity', 1.0))
        irradiance = tuple(float(c) * intensity for c in working_color(sun.get('color', (1.0, 1.0, 1.0))))
    return {'curtain_to_local': to_local, 'curtain_half': [v / 2.0 for v in size], 'sun_direction': list(direction),
            'sun_irradiance': list(irradiance)}


def rain_curtains(entities):
    """The rain volumes that bring their own curtain: all but those a MoonRay box or sphere already holds (scenes made
    before the curtain, whose rain filled a separate box)."""
    held = {entity['parameters'].get('modo_volume') for entity in entities
            if entity['class'] in ('BoxGeometry', 'SphereGeometry') and entity['parameters'].get('modo_volume')}
    return [entity for entity in entities if entity['class'] == 'RainVolume' and not entity.get('cloud')
            and not ({entity['name'], entity['identity']} & held)]


def rain_sun(entity, lights):
    """The light a rain volume names as its sun among lights (each a dict with 'name' and 'kind'), and what is wrong if
    there is none to use: (light or None, warning or None)."""
    named = str(entity['parameters'].get('modo_sun') or '')
    label = entity['name']
    if not named:
        return None, '%s has no sun: choose the directional light that is the sun under Rain > Sun.' % label
    found = next((light for light in lights if light.get('name') == named), None)
    if found is None:
        return None, "%s's sun, %s, is not in the scene: choose another under Rain > Sun." % (label, named)
    if found.get('kind') not in ('sunLight', 'DistantLight', 'distant'):
        return None, "%s's sun, %s, is not a directional light: the rainbow needs one." % (label, named)
    return found, None


def rain_place(camera_matrix, sun_matrix, size, distance=1500.0):
    """Where a new rain curtain stands to show its rainbow: distance from the camera, across the ground from the sun,
    resting on the ground and facing the camera. ((x, y, z), turn about Y in radians), or None for a sun straight
    overhead. Matrices are Modo's rows (axes, then place); a directional light shines down its -Z."""
    away = (-float(sun_matrix[8]), -float(sun_matrix[10]))  # the way the light goes, across the ground
    length = math.hypot(*away)
    if length < 1e-6:
        return None
    ax, az = away[0] / length, away[1] / length
    x, z = float(camera_matrix[12]) + ax * distance, float(camera_matrix[14]) + az * distance
    # Its Z (its thin side) toward the camera: a turn about Y takes Z to (sin, 0, cos).
    return (x, float(size[1]) / 2, z), math.atan2(-ax, -az)


# The volumes that bring their own curtain (a box of modo_size where the item stands), which Fit to Camera sizes.
CURTAINS = ('RainVolume', 'FogVolume', 'IceCloudVolume')


def curtain_fit(curtain_matrix, size, camera, aspect):
    """A curtain brought before the camera, wherever it stood (the user, 2026-12-14: "a button to set the size of the
    volume to fit in a camera's frame"; 2026-12-26: "the curtain itself should just position itself to where the user
    already has the camera oriented"): in the middle of the frame, facing the camera, as wide and as high as the frame is
    there. Its depth stays, and its distance: along the view where the camera has it ahead, straight to it where not
    (behind the camera, or far off to a side), and never so near that the camera stands in it. A rainbow stays where it is
    in the sky (the sun places it), the curtain only showing it across the frame. camera as the reading has it
    (host.snapshot's: matrix, focal_mm, film_mm, film_offset, pixel_aspect, projection, ortho_width), aspect the picture's
    width over its height. (its world matrix there, its scale kept; [width, height, depth] in its own units)."""
    from .backplate import card, unit

    def dot(a, b):
        return sum(x * y for x, y in zip(a, b))

    def less(a, b):
        return [x - y for x, y in zip(a, b)]

    def length(v):
        return math.sqrt(dot(v, v))
    matrix = [float(v) for v in curtain_matrix]
    held = [float(v) for v in camera.get('matrix') or IDENTITY]
    # The camera's axes, square and right-handed whatever its scale: the curtain's, its +Z toward the camera.
    back = unit(held[8:11])
    up = unit([v - back[k] * dot(held[4:7], back) for k, v in enumerate(held[4:7])])
    right = [up[1] * back[2] - up[2] * back[1], up[2] * back[0] - up[0] * back[2], up[0] * back[1] - up[1] * back[0]]
    near, far = (card(camera, aspect, away)[0] for away in (0.0, 1.0))
    unit_deep = -dot(less(far[0], near[0]), back) or 1.0

    def frame(depth):
        """The frame's corners that deep before the camera, and their middle."""
        corners = [[a[k] + (b[k] - a[k]) * depth / unit_deep for k in range(3)] for a, b in zip(near, far)]
        return corners, [sum(corner[k] for corner in corners) / 4.0 for k in range(3)]
    eye = frame(0.0)[1]
    ahead = less(frame(1.0)[1], eye)  # (aside of the view's axis under a shifted film)
    there = less(matrix[12:15], eye)
    scale = [length(matrix[4 * row:4 * row + 3]) or 1.0 for row in range(3)]
    seen = dot(there, ahead) > 0.5 * length(there) * length(ahead)  # (within 60 degrees of the frame's middle)
    distance = -dot(there, back) if seen else length(there) / length(ahead)
    # Its near face a little before the camera, at the least.
    corners, where = frame(max(distance, 0.505 * float(size[2]) * scale[2], 1e-6))
    placed = [v * scale[0] for v in right] + [0.0] + [v * scale[1] for v in up] + [0.0] + [v * scale[2] for v in back] + [0.0]
    return placed + where + [1.0], [length(less(corners[1], corners[0])) / scale[0], length(less(corners[2], corners[1])) / scale[1],
                                    float(size[2])]


# Meteorological visibility: the distance at which a dark object's contrast falls to 2% (Koschmieder), ln(50) / extinction.
VISIBILITY_CONTRAST = 3.912


def fog_as_rain(entity):
    """A dwFogVolume (the user, 2026-12-11: Atmospherics) as the rain volume it renders as, in place: cloud and fog
    droplets by their radius in micrometres and their visibility in metres, Rain Rate 0, the rest (its fog bank, sun,
    feather, depth) as they are. MoonRay, XPU2 and MoonLightIPR then render it as any rain volume, the glory, corona and
    fogbow coming from the droplets' own optics (rainbow/rainbow_phase.bin's cloud sizes). Other entities are left alone."""
    if entity.get('class') == 'IceCloudVolume':
        return ice_as_rain(entity)
    if entity.get('class') == 'IridescentCloudVolume':
        return cloud_as_rain(entity)
    if entity.get('class') != 'FogVolume':
        return entity
    # Water droplets, or a haze's particles (Particles: dust, smoke, sea salt, sulfate), each kind its own table and sizes.
    try:
        kind = HAZES.get(int(value(entity, 'particles') or 0))
    except (TypeError, ValueError):
        kind = None
    low, high = (0.02, 5.0) if kind else (1.0, 25.0)
    radius_um = min(high, max(low, float(value(entity, 'droplet_radius'))))
    spread = max(0.0, float(value(entity, 'droplet_spread')))
    visibility = max(0.01, float(value(entity, 'visibility')))
    parameters = {k: v for k, v in entity['parameters'].items() if k not in ('droplet_radius', 'droplet_spread', 'visibility', 'particles')}
    parameters.update(rain_rate=0.0, density=1.0, drop_radius=radius_um / 1000.0, drop_spread=spread,
                      extinction=VISIBILITY_CONTRAST / visibility, hide_drops=False)
    if kind:
        parameters['rainbow_table'] = haze_table(kind)
        entity['haze'] = kind
    entity['class'] = 'RainVolume'
    entity['fog'] = True
    entity['parameters'] = parameters
    return entity


def ice_as_rain(entity):
    """A dwIceCloud (the user, 2026-12-11: ice halos) as the rain volume it renders as, in place: the ice table
    (ice_halo_table) in the drops' place, its crystals' shape where the drops' radius goes and their spread, its
    visibility as extinction, Rain Rate 0, no bow bands and nothing hidden (both read rain's bows); the rest as it is."""
    shape = min(10.0, max(0.05, float(value(entity, 'crystal_shape'))))
    spread = max(0.0, float(value(entity, 'shape_spread')))
    visibility = max(0.01, float(value(entity, 'visibility')))
    # Crystal Orientation (the user, 2026-12-16: sundogs, the circumzenithal arc, tangent arcs): the share of the crystals
    # settled level, as plates, columns or half each; the rest tumble.
    try:
        orientation = int(value(entity, 'crystal_orientation') or 0)
    except (TypeError, ValueError):
        orientation = 0
    share = min(1.0, max(0.0, float(value(entity, 'oriented_share') if value(entity, 'oriented_share') is not None else 0.5)))
    plates, columns = {1: (share, 0.0), 2: (0.0, share), 3: (share / 2.0, share / 2.0)}.get(orientation, (0.0, 0.0))
    own = ('crystal_shape', 'shape_spread', 'visibility', 'crystal_orientation', 'oriented_share', 'wobble')
    parameters = {k: v for k, v in entity['parameters'].items() if k not in own}
    parameters.update(rain_rate=0.0, density=1.0, drop_radius=shape, drop_spread=spread, extinction=VISIBILITY_CONTRAST / visibility,
                      rainbow_table=ice_halo_table(), rainbow_bands=0, hide_drops=False)
    if plates + columns > 0:
        wobble = min(12.0, max(1.0, float(value(entity, 'wobble') if value(entity, 'wobble') is not None else 2.0)))
        parameters.update(halo_maps=ice_halo_maps(), halo_plates=plates, halo_columns=columns, halo_wobble=wobble)
    entity['class'] = 'RainVolume'
    entity['ice'] = True
    entity['parameters'] = parameters
    return entity


def cloud_as_rain(entity):
    """A dwIridescentCloud (the user, 2026-12-16: iridescent clouds from the Mie table) as the rain volume it renders as,
    in place: its droplets from the edge's size at its outside to the core's Core Depth in (RainVolume's
    edge_drop_radius, core_drop_radius in millimetres; core_depth in metres over its depth block, cloud_depth_file),
    their spread, its visibility at density 1 as extinction, Rain Rate 0. Its VDB (file, density grid) goes in
    entity['cloud'], written as the VdbGeometry it fills (emit_geometry) in place of a curtain, with its depth block's
    frame (to_unit), which takes the curtain's place. With Shape at Built-in Patches or Built-in Pileus, the VDB is the
    shape the kit makes for its settings (cloud_patches.baked), in place of a file of one's own."""
    from . import cloud_patches
    edge = min(25.0, max(1.0, float(value(entity, 'edge_droplet_size'))))
    core = min(25.0, max(1.0, float(value(entity, 'core_droplet_size'))))
    visibility = max(0.01, float(value(entity, 'visibility')))
    own = ('model', 'static', 'density_grid', 'edge_droplet_size', 'core_droplet_size', 'core_droplet_depth', 'droplet_spread', 'visibility',
           'shape') + cloud_patches.SETTINGS
    parameters = {k: v for k, v in entity['parameters'].items() if k not in own}
    parameters.update(rain_rate=0.0, density=1.0, drop_radius=core / 1000.0, drop_spread=max(0.0, float(value(entity, 'droplet_spread'))),
                      extinction=VISIBILITY_CONTRAST / visibility, edge_drop_radius=edge / 1000.0, core_drop_radius=core / 1000.0,
                      core_depth=max(1e-3, float(value(entity, 'core_droplet_depth'))))
    model, grid = str(value(entity, 'model') or ''), str(value(entity, 'density_grid') or 'density')
    try:
        kind = cloud_patches.KINDS.get(int(value(entity, 'shape') or 0))
    except (TypeError, ValueError):
        kind = None
    if kind:
        import subprocess
        try:
            made = cloud_patches.baked(lambda key: value(entity, key), kind)
        except (OSError, ValueError, subprocess.SubprocessError):
            made = None
        model, grid = (str(made), cloud_patches.GRID) if made else ('', cloud_patches.GRID)
    entity['cloud'] = {'model': model.replace('\\', '/'), 'density_grid': grid}
    # Its depth (vdb_preview.depth_block, in metres at the item's scale) and the scene's space to the block's unit cube.
    matrix = [float(v) for v in (entity.get('matrix') or IDENTITY)]
    scale = [math.sqrt(sum(matrix[4 * r + k] ** 2 for k in range(3))) for r in range(3)]
    try:
        from . import vdb_preview
        held = None
        if entity['cloud']['model'] and kind in cloud_patches.RIM_KINDS:
            # The built-in pileus: in from its edge along the cap (the user, 2026-12-18: its colours should flood the
            # cloud, following its outline, not rings about the sun), where through the thin sheet all was edge.
            held = vdb_preview.rim_block(entity['cloud']['model'], cloud_patches.RIM_GRID, scale)
        if held is None and entity['cloud']['model']:
            held = vdb_preview.depth_block(entity['cloud']['model'], entity['cloud']['density_grid'], scale)
    except (OSError, ValueError):
        held = None
    if held:
        parameters['cloud_depth_file'] = str(held[0]).replace('\\', '/')
        entity['cloud']['to_unit'] = cloud_to_unit(matrix, held[1])
    entity['class'] = 'RainVolume'
    entity['parameters'] = parameters
    return entity


def cloud_to_unit(matrix, rows):
    """The scene's space to a depth block's unit cube (12 numbers, 3x4 rows for column vectors, as curtain_to_local):
    through the item's matrix and the block's rows (unit cube to the grid's space), both the kit's row-vector matrices
    (p' = p M), inverted."""
    from .render_booleans import inverse
    def times(a, b):
        return [sum(a[4 * i + k] * b[4 * k + j] for k in range(4)) for i in range(4) for j in range(4)]
    try:
        n = times(inverse([float(v) for v in matrix]), inverse([float(v) for v in rows]))
    except ValueError:
        n = list(IDENTITY)
    return [n[0], n[4], n[8], n[12], n[1], n[5], n[9], n[13], n[2], n[6], n[10], n[14]]


def ice_place(camera_matrix, sun_matrix, distance=3000.0):
    """Where a new ice cloud stands to show its halos: distance from the camera toward the sun, facing the camera.
    ((x, y, z), (turn about X, turn about Y, 0) in radians, Modo's XYZ order). Matrices are Modo's rows (axes, then
    place); a directional light shines down its -Z, so toward it is its +Z."""
    toward = [float(sun_matrix[8]), float(sun_matrix[9]), float(sun_matrix[10])]
    length = math.sqrt(sum(v * v for v in toward))
    if length < 1e-6:
        return None
    toward = [v / length for v in toward]
    where = tuple(float(camera_matrix[12 + k]) + toward[k] * distance for k in range(3))
    # Its Z (its thin side) toward the camera: X then Y takes Z to (cos a sin b, -sin a, cos a cos b).
    back = [-v for v in toward]
    return where, (-math.asin(max(-1.0, min(1.0, back[1]))), math.atan2(back[0], back[2]), 0.0)


def rain_fog(entity):
    """A RainVolume as an even fog (MoonLightIPR): white, its extinction by its rain rate (Marshall and Palmer, as
    rainbow/rainbow_phase.h's marshallPalmerExtinction) or as set, and, with Rainbows in rain on, its drops (rain: the
    rate, drop radius and spread, and the table) for MoonLightIPR to scatter by; it takes the drops' forward peak out of
    the extinction as MoonRay's RainVolume does. Off: it scatters by its fallback anisotropy."""
    import math
    rate, density = float(value(entity, 'rain_rate')), max(0.0, float(value(entity, 'density')))
    if rate > 0.0:
        lam = 4.1 * max(1e-3, rate) ** -0.21
        sigma = 2.0 * 0.25 * math.pi * 8000.0 * 2.0 / lam ** 3 * 1e-6 * density
    else:
        sigma = max(0.0, float(value(entity, 'extinction'))) * density
    fog = {'extinction': [sigma] * 3, 'albedo': [1.0, 1.0, 1.0], 'emission': [0.0, 0.0, 0.0],
           'anisotropy': float(value(entity, 'fallback_anisotropy'))}
    from .native import rainbow
    if rainbow():
        fog['anisotropy'] = 0.0
        fog['rain'] = {'rate': rate, 'radius': float(value(entity, 'drop_radius')), 'spread': max(0.0, float(value(entity, 'drop_spread'))),
                       'table': entity['parameters'].get('rainbow_table') or rainbow_table(),
                       'bands': max(0, min(2, int(value(entity, 'rainbow_bands') or 0))),
                       # Infinite Depth, Hide Drops and Feather (rainbow/rain_overlay.h); its curtain is added where it is
                       # its own (preview: rain_overlay).
                       'infinite': bool(value(entity, 'infinite_depth')), 'hide': bool(value(entity, 'hide_drops')),
                       'feather': min(1.0, max(0.0, float(value(entity, 'feather') or 0.0)))}
        # Oriented ice crystals (dwIceCloud's Crystal Orientation, ice_as_rain): their shares, wobble and maps.
        plates, columns = (max(0.0, float(entity['parameters'].get(k) or 0.0)) for k in ('halo_plates', 'halo_columns'))
        if plates + columns > 0 and entity['parameters'].get('halo_maps'):
            fog['rain']['halo'] = {'plates': plates, 'columns': columns, 'maps': entity['parameters']['halo_maps'],
                                   'wobble': float(entity['parameters'].get('halo_wobble') or 2.0)}
    return fog


def emitting_area(name, light):
    """What MoonRay divides a normalized light's brightness by: pi times its surface, or for a distant light the squared
    sine of its disc's radius. None for a kind of light this is not worked out for."""
    import math
    if name in ('RectLight', 'PortalLight'):
        size = light['width'] * light['height']
    elif name in ('DiskLight', 'SpotLight'):
        size = math.pi * light['radius'] ** 2
    elif name == 'SphereLight':
        size = 4 * math.pi * light['radius'] ** 2
    elif name == 'CylinderLight':
        size = 2 * math.pi * light['radius'] * light['height']
    elif name == 'DistantLight':
        # MoonRay divides a normalized distant light by the squared sine of its disc's radius, and nothing else.
        return math.sin(min(math.radians(max(1e-3, light['angle'])) / 2, math.pi / 2)) ** 2
    else:
        return None
    return math.pi * size if size > 1e-12 else None


LOBE_PAIRS = (('indirect', ('diffuse_reflection', 'diffuse_transmission')),
              ('reflection', ('glossy_reflection', 'mirror_reflection')),
              ('refraction', ('glossy_transmission', 'mirror_transmission')))


def lobes_seen(entity, label, warnings, split=False):
    """A MoonRay light's six lobe switches (visible_diffuse_*, visible_glossy_*, visible_mirror_*) by the kinds of rays
    MoonLightIPR tells apart: diffuse light ('indirect'), glossy reflections ('glossy'), mirror reflections ('mirror') and
    refractions ('refraction', glossy and mirror alike); 'reflection' is glossy or mirror, for an environment's reflected
    map. Diffuse light follows Visible Diffuse Reflection (Visible Diffuse Transmission, which only see-through diffuse
    surfaces use, goes with it, with a notice where it differs); a refraction pair set differently is seen, with a notice.
    Each reflection switch was paired with the other before, so Visible Glossy Reflection or Visible Mirror Reflection
    off alone, and Visible Diffuse Reflection off alone, changed nothing (soak lights, 2026-12-01). A class without the
    switches is seen by all. split (a light's, from scene form 'i'): diffuse transmission ('diffuse_through'), glossy
    transmission ('glossy_through') and mirror transmission ('mirror_through') each its own, with no notice."""
    attributes = catalog()[entity['class']]['attributes']
    seen = {lobe: bool(value(entity, 'visible_' + lobe)) if 'visible_' + lobe in attributes else True
            for _, pair in LOBE_PAIRS for lobe in pair}
    if split:
        return {'indirect': seen['diffuse_reflection'], 'glossy': seen['glossy_reflection'], 'mirror': seen['mirror_reflection'],
                'reflection': seen['glossy_reflection'] or seen['mirror_reflection'],
                'refraction': seen['glossy_transmission'] or seen['mirror_transmission'],
                'diffuse_through': seen['diffuse_transmission'], 'glossy_through': seen['glossy_transmission'],
                'mirror_through': seen['mirror_transmission']}

    def differ(first, second, how):
        if seen[first] != seen[second]:
            warnings.append('MoonLightIPR shows %s to %s and %s rays alike: Visible %s and Visible %s differ, so %s.'
                            % (label, first.replace('_', ' '), second.replace('_', ' '),
                               first.replace('_', ' ').title(), second.replace('_', ' ').title(), how))
    differ('diffuse_reflection', 'diffuse_transmission', 'both follow Visible Diffuse Reflection')
    differ('glossy_transmission', 'mirror_transmission', 'both see it')
    return {'indirect': seen['diffuse_reflection'], 'glossy': seen['glossy_reflection'], 'mirror': seen['mirror_reflection'],
            'reflection': seen['glossy_reflection'] or seen['mirror_reflection'],
            'refraction': seen['glossy_transmission'] or seen['mirror_transmission']}


def hidden_bits(shown):
    """The engine's bits for the kinds of rays a light is hidden from (shared.h HIDDEN_FROM_*): 1 diffuse light,
    2 glossy reflections, 4 glossy refractions, 8 mirror reflections, 16 diffuse transmission, 32 mirror refractions.
    Where the glossy and mirror switches are not told apart, 'reflection' stands for both, and 'refraction' for both
    refractions; where diffuse transmission is not told apart, it follows diffuse light. Before scene form 'i' both
    refractions were bit 4 and diffuse transmission went with diffuse light (the GPU ranks, 2026-12-07)."""
    glossy, mirror = shown.get('glossy', shown.get('reflection', True)), shown.get('mirror', shown.get('reflection', True))
    indirect = shown.get('indirect', True)
    glossy_through = shown.get('glossy_through', shown.get('refraction', True))
    mirror_through = shown.get('mirror_through', shown.get('refraction', True))
    diffuse_through = shown.get('diffuse_through', indirect)
    return ((0 if indirect else 1) | (0 if glossy else 2) | (0 if glossy_through else 4) | (0 if mirror else 8)
            | (0 if diffuse_through else 16) | (0 if mirror_through else 32))


def light_extras(entity, name, label, warnings):
    """What scene form 'i' gives MoonLightIPR of a MoonRay light beyond its shape and colour (the GPU ranks, 2026-12-07):
    its shadow distances (min/max_shadow_distance, from the lit point), whether it is a ray termination light, its
    sidedness (a rect or disc: reverse shines from its back, 2-sided from both), and a spot's falloff curve, aspect ratio
    and focal plane. {key: value}, defaults left out."""
    attributes = catalog()[name]['attributes']
    out = {}
    for key, target in (('min_shadow_distance', 'shadow_near'), ('max_shadow_distance', 'shadow_far')):
        if key in attributes:
            held = float(value(entity, key) or 0.0)
            if math.isfinite(held) and held > 0:
                out[target] = held
    if 'ray_termination' in attributes and value(entity, 'ray_termination'):
        out['ray_termination'] = True
    if 'sidedness' in attributes:
        sided = int(value(entity, 'sidedness') or 0)
        if name in ('RectLight', 'DiskLight'):
            if sided == 1:
                out['reverse'] = True
            elif sided == 2:
                out['two_sided'] = True
        elif sided:
            warnings.append('MoonLightIPR shows %s shining outward only: its Sidedness is drawn on rect and disk lights.' % label)
    if name == 'SpotLight':
        out['falloff_type'] = max(0, min(4, int(value(entity, 'angle_falloff_type'))))
        aspect = float(value(entity, 'aspect_ratio') or 1.0)
        if math.isfinite(aspect) and aspect > 0 and aspect != 1.0:
            out['aspect'] = aspect
        focal = float(value(entity, 'focal_plane_distance'))
        if math.isfinite(focal):
            out['focal_plane'] = focal
    return out


def preview(scene, warnings):
    """The snapshot with its entities turned into what MoonLightIPR draws: ordinary lights,
    environments and meshes. What has no counterpart there is named in warnings."""
    from .working_space import color as working_color
    entities = scene.get('entities')
    if not entities:
        return scene
    lights, environments, meshes = list(scene.get('lights', [])), list(scene.get('environments', [])), list(scene.get('meshes', []))
    materials = dict(scene.get('materials', {}))
    extra = list(scene.get('extra_geometry', []))
    scene = mesh_lights(scene, warnings)
    skipped = {}
    camera = scene['camera']
    entities_checked = checked(scene)
    if replaces_environment(scene):
        # A MoonRay environment light set to replace Modo's leaves only itself and its kind, and the camera background.
        environments = kept_environments(environments)
    curtains = {entity['identity'] for entity in rain_curtains(entities_checked)}
    for entity in entities_checked:
        name, label, matrix = entity['class'], entity['name'], entity.get('matrix', IDENTITY)
        category = catalog()[name]['category']
        if category == 'light':
            if not value(entity, 'on'):
                continue
            intensity = float(value(entity, 'intensity')) * 2 ** float(value(entity, 'exposure'))
            color = value(entity, 'color')
            filters = filter_records(entities_checked, entity['parameters'].get('light_filters'), label, warnings)
            for record in [r for r in filters if r['kind'] == 'intensity']:
                # A plain scale needs nothing from the renderer.
                color = [c * s for c, s in zip(color, record['scale'])]
            filters = [r for r in filters if r['kind'] != 'intensity']
            if name == 'EnvLight':
                asked = int(value(entity, 'visible_in_camera'))
                shown = dict(lobes_seen(entity, label, warnings), camera=asked == 1 or (asked == 2 and lights_seen(scene)))
                texture = value(entity, 'texture')
                if texture:
                    if color != [1.0, 1.0, 1.0]:
                        warnings.append('MoonLightIPR shows the image of %s without its colour tint.' % label)
                    # Placed as MoonRay places it (moonray_light): its own matrix, without the half turn a Modo
                    # environment image is given (moonlightipr_scene.environment_section).
                    # Its picture's placement and colour corrections, made by MoonRay as MoonLightIPR's environment is
                    # packed (env_light_bake: the light rendered through a latitude-longitude camera).
                    from .env_light_bake import changes as env_changes
                    environments.append(dict(shown, kind='image', name=label, identity=entity['identity'], path=texture, matrix=matrix,
                                             intensity=intensity * sum(color) / 3, moonray_light=True,
                                             srgb=Path(texture).suffix.lower() not in ('.exr', '.hdr', '.tx'),
                                             moonray_bake=env_changes(entity.get('parameters') or {})))
                else:
                    environments.append(dict(shown, kind='constant', name=label, identity=entity['identity'], zenith=color, nadir=color,
                                             intensity=intensity))
                continue
            if name not in PREVIEW_LIGHTS:
                skipped.setdefault(name, []).append(label)
                continue
            light = {'kind': name, 'identity': entity['identity'], 'name': label, 'color': color, 'intensity': intensity, 'matrix': matrix,
                     'filters': filters}
            # The kinds of rays it is hidden from, by MoonRay's lobe switches (a portal shows the environment: none).
            hidden = hidden_bits(lobes_seen(entity, label, warnings, split=True)) if name != 'PortalLight' else 0
            if hidden:
                light['hidden_from'] = hidden
            light.update(light_extras(entity, name, label, warnings))
            if entity.get('matrix_close'):
                light['matrix_close'] = entity['matrix_close']
            # Visible in Camera forced on (1): the camera sees it shining; forced off (0), never. Left to the scene, it goes by Lights
            # Seen by the Camera (seen_by_camera).
            if name != 'PortalLight' and 'visible_in_camera' in catalog()[name]['attributes']:
                light['camera_visible'] = int(value(entity, 'visible_in_camera')) == 1
                light['camera_hidden'] = int(value(entity, 'visible_in_camera')) == 0
            if name != 'PortalLight' and value(entity, 'texture'):
                light['texture'] = value(entity, 'texture')
                # How MoonRay lays that picture across the light: its repeats, mirroring, turn, offset, coverage and
                # the colour past its edge (Light.cc's texture_* attributes, ImageDistribution).
                light['texture_transform'] = texture_transform(entity)
                # The colour corrections MoonRay makes to that picture (gamma, contrast, saturation, gain, offset,
                # temperature: pbr ImageDistribution), made as MoonLightIPR converts it (moonlightipr_materials.picture_ops).
                light['picture_corrections'] = picture_corrections(entity)
            if filters and name == 'DistantLight':
                warnings.append('MoonLightIPR applies only intensity filters to distant light %s.' % label)
            light.update({target: float(value(entity, key)) for key, target in PREVIEW_LIGHTS[name].items()})
            # Whether MoonRay brightens it by the scene's scale, as a normalized light does by default.
            if 'apply_scene_scale' in catalog()[name]['attributes']:
                light['scene_scaled'] = bool(value(entity, 'apply_scene_scale'))
            # MoonLightIPR draws each kind of light the usual way for its kind: its brightness spread over its size, except
            # for a portal. A light set the other way is given the brightness that comes to the same thing.
            usual = name != 'PortalLight'
            if bool(value(entity, 'normalized')) != usual and usual and name != 'DistantLight':
                # Not normalized, MoonRay takes its colour and intensity as the light's radiance, whatever its size and
                # whether it applies the scene scale (LightUtil.h); MoonLightIPR is told to do the same. Scaling it by pi
                # times its size made it pi times too bright where it does not apply the scene scale.
                light['radiance'] = True
            elif bool(value(entity, 'normalized')) != usual:
                size = emitting_area(name, light)
                if size is None:
                    warnings.append('MoonLightIPR shows %s with the usual normalization for its kind.' % label)
                else:
                    light['intensity'] = intensity * size if usual else intensity / size
            if name == 'SpotLight':
                light['soft_edge'] = max(0.0, light['cone'] - float(value(entity, 'inner_cone_angle'))) / 2
            lights.append(light)
        elif name in ('BoxGeometry', 'SphereGeometry'):
            uvs = None
            if name == 'BoxGeometry' or entity['parameters'].get('modo_volume'):
                vertices, faces = box(value(entity, 'size')) if name == 'BoxGeometry' else sphere(float(value(entity, 'radius')))
            else:
                # As MoonRay makes it: about its z axis, cut to its z range and its sweep, with MoonRay's UVs.
                vertices, faces, uvs = clipped_sphere(float(value(entity, 'radius')), float(value(entity, 'zmin')),
                                                      float(value(entity, 'zmax')), float(value(entity, 'phi_max')))
            mesh = {'name': label, 'identity': entity['identity'], 'vertices': vertices, 'faces': faces, 'matrix': matrix,
                    'material': entity['parameters'].get('modo_material', ''), 'smooth': name == 'SphereGeometry'}
            if uvs is not None:
                mesh['uvs'] = uvs
            # Its geometry settings, as a Modo mesh's (the wiring audit, 2026-12-07: they reached MoonRay alone).
            shape_settings(entity, mesh, label, warnings)
            if entity.get('matrix_close'):
                mesh['matrix_close'] = entity['matrix_close']
            if entity['parameters'].get('modo_volume'):
                # A shape that holds a fog and has no material is the fog alone, which MoonLightIPR draws when it is
                # the same all through.
                fog = even_fog(entities_checked, entity['parameters']['modo_volume'])
                if fog is None or entity['parameters'].get('modo_material'):
                    skipped.setdefault('volumes', []).append(label)
                    continue
                mesh['material'] = '|volume|' + entity['identity']
                materials[mesh['material']] = {'color': [0.0, 0.0, 0.0], 'roughness': 1.0, 'metallic': 0, '_volume': fog}
            meshes.append(mesh)
        elif name == 'VdbGeometry':
            # A VDB file with the volume shader that says what its fog stops and scatters.
            shader = next((e for e in entities_checked if e['name'] == entity['parameters'].get('modo_volume') and e['class'] == 'VdbVolume'), None)
            if shader is None or not value(entity, 'model'):
                skipped.setdefault('volumes', []).append(label)
                continue
            stops = [float(v) for v in (value(shader, 'opacity_gain_mult') or [1.0, 1.0, 1.0])]
            extra.append({'kind': 'vdb', 'identity': entity['identity'], 'name': label, 'file': value(entity, 'model'), 'matrix': matrix,
                          'density_grid': value(entity, 'density_grid') or 'density', 'emission_grid': value(entity, 'emission_grid') or '',
                          'density': sum(stops) / 3, 'volume_color': [float(v) for v in (value(shader, 'color_mult') or [1.0, 1.0, 1.0])],
                          'anisotropy': float(value(shader, 'anisotropy') or 0.0),
                          'emission': sum(float(v) for v in (value(shader, 'incandescence_gain_mult') or [1.0, 1.0, 1.0])) / 3,
                          # Its colour too: an orange incandescence, averaged, glowed white in MoonLightIPR.
                          'emission_color': working_color([float(v) for v in (value(shader, 'incandescence_gain_mult') or [1.0, 1.0, 1.0])])})
        elif name == 'RainVolume' and entity['identity'] in curtains:
            # A rain volume's own curtain (rain_curtain), the rain all through it as an even fog.
            fog = even_fog(entities_checked, entity['identity'])
            if fog is None:
                skipped.setdefault('volumes', []).append(label)
                continue
            vertices, faces = rain_curtain(entity)
            if fog.get('rain'):
                # Its curtain and sun (rainbow/rain_overlay.h): an overlay's, or a feathered rain's fade.
                fog['rain']['curtain'] = rain_overlay(entity, scene.get('lights') or [])
                if fog['rain'].get('feather') and not (fog['rain'].get('infinite') or fog['rain'].get('hide')):
                    warnings.append('MoonLightIPR shows %s with hard edges: its Feather shows there with Infinite Depth or Hide Drops on; '
                                    'MoonRay and XPU2 feather the rain itself.' % label)
            mesh = {'name': label, 'identity': entity['identity'] + '/curtain', 'vertices': vertices, 'faces': faces, 'matrix': matrix,
                    'material': '|volume|' + entity['identity'], 'smooth': False}
            if entity.get('matrix_close'):
                mesh['matrix_close'] = entity['matrix_close']
            materials[mesh['material']] = {'color': [0.0, 0.0, 0.0], 'roughness': 1.0, 'metallic': 0, '_volume': fog}
            meshes.append(mesh)
        elif category == 'displayfilter':
            continue
        elif category in ('lightfilter', 'volume'):
            # A filter shows through the lights that name it, and a volume in the shape that holds it; what cannot be
            # applied is said there.
            continue
        elif category == 'camera':
            if entity['parameters'].get('modo_render_camera'):
                # The view is from the item, through its own kind of lens.
                view = camera_view(scene['camera'], entity, matrix, lambda what: warnings.append('MoonLightIPR leaves out %s of %s.' % (what, label)),
                                   entities_checked)
                if view is None:
                    warnings.append('MoonLightIPR looks through the Modo camera, not %s.' % label)
                else:
                    camera = view
        else:
            skipped.setdefault(name, []).append(label)
    # Its display filters are run over its pictures (live_filters): what is said is of those it cannot, or not quite.
    from . import moonlightipr_filters
    warnings.extend(moonlightipr_filters.notices(scene))
    for name, labels in sorted(skipped.items()):
        warnings.append('MoonLightIPR does not show %s (%s).' % (name, ', '.join(labels[:6]) + (' ...' if len(labels) > 6 else '')))
    return dict(scene, camera=camera, lights=lights, environments=environments, meshes=meshes, materials=materials, extra_geometry=extra, entities=[])
