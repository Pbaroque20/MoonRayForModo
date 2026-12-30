# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What a render's scene has in it and what of it is held back, for the preview window's Diagnostics: its bounces of light, its
geometry, its lights and its volumes (the user, 2026-12-28).

gather() reads it from the scene as it was rendered, once, on a thread, and the take keeps it when it lets go of the scene. sections()
makes the lines that are shown: of that, of what the renderer counted (Counted: XPU2 and MoonRay both tell what they cut the scene's
polygons into), and of what a small measuring render found each light and each kind of bounce to give (light_shares), where there
was one.

Plain Python, nothing of Modo's or Qt's: facts_view shows it."""
import math
import re
from collections import namedtuple

# A line: its key, its name, what stands in the columns after it, a tip, how it is meant ('' as any, 'changed' not as the kit ships
# it, 'cut' something is lost by it, 'quiet' beside the point), and the item of the scene it names, as Modo knows it ('' for none).
Row = namedtuple('Row', 'key name cells tip state item', defaults=('',))
# Lines under column heads (none: no heads), and what is said below them, (words, 'cut' or '').
Table = namedtuple('Table', 'heads rows')
Section = namedtuple('Section', 'key title tables notes')

# The limits of Render Settings > Bounces: (setting, the kind of bounce).
BOUNCES = (('max_depth', 'total'), ('max_diffuse_depth', 'diffuse'), ('max_glossy_depth', 'glossy'), ('max_mirror_depth', 'mirror'),
           ('max_volume_depth', 'volume'), ('max_hair_depth', 'hair'), ('max_presence_depth', 'presence'), ('max_subsurface_per_path', 'subsurface'))
# Any scene has these; the others where something in it takes them.
ALWAYS = ('total', 'diffuse', 'glossy', 'mirror')
# What MoonLightIPR takes no limit of from Render Settings.
NOT_IPR = ('hair', 'presence')
# The settings of Render Settings > Volumes that are always listed; the others where they are not as the kit ships them.
VOLUMES = ('volume_quality', 'volume_shadow_quality', 'volume_illumination_samples')
MORE_VOLUMES = ('volume_indirect_samples', 'volume_opacity_threshold', 'volume_overlap_mode', 'volume_attenuation_factor',
                'volume_contribution_factor', 'volume_phase_attenuation_factor')
LIGHTS = {'DistantLight': 'Distant', 'SphereLight': 'Point', 'RectLight': 'Area', 'DiskLight': 'Disk', 'SpotLight': 'Spot',
          'CylinderLight': 'Cylinder', 'MeshLight': 'Mesh', 'PortalLight': 'Portal', 'EnvLight': 'Environment'}
# How many objects and lights are listed by name.
HEAVIEST, LISTED = 6, 12
# What a limit cuts off is said from this share of the picture's light on, or where a part of the picture loses this much.
CUT, CUT_HERE = 0.02, 0.2
# A light that gives less than this has next to nothing to do with the picture.
NOTHING = 0.0005


def measured_by(engine):
    """Whether an engine can tell where the light of its pictures comes from (light_shares): by light path expressions."""
    return engine in ('xpu2', 'moonray')


# ---- in words
def number(value):
    """1,234; from a hundred thousand on 412 K, 1.24 M."""
    value = int(round(value))
    if value < 100000:
        return format(value, ',')
    size, letter = next((size, letter) for size, letter in ((1e9, 'B'), (1e6, 'M'), (1e3, 'K')) if value >= size)
    part = value / size
    return '%s %s' % ('%.2f' % part if part < 10 else '%.1f' % part if part < 100 else '%.0f' % part, letter)


def percent(share):
    if share <= 0:
        return '0 %'
    if share < 0.001:
        return '< 0.1 %'
    return '%.1f %%' % (100 * share)


def length(metres):
    """2 km, 12.5 m, 35 cm, 4 mm."""
    metres = abs(float(metres))
    for size, unit in ((1000.0, 'km'), (1.0, 'm'), (0.01, 'cm')):
        if metres >= 0.9995 * size:
            return '%s %s' % ('%.3g' % (metres / size), unit)
    return '%.3g mm' % (metres * 1000)


def few(names, most=3):
    """'a, b, c and 4 more'."""
    names = [str(name) for name in names]
    return ', '.join(names[:most]) + (' and %d more' % (len(names) - most) if len(names) > most else '')


def many(count, one, several=None):
    return '%s %s' % (number(count), one if count == 1 else several or one + 's')


# ---- read from the scene
def limits(scene, settings):
    """The render settings the scene was rendered with: its own (a low sample render's are cut down)."""
    from . import options
    return options.render_values(scene.get('render_settings') or (settings or {}).get('render') or {})


def _worn(scene):
    """The materials something in the scene wears: {tag: material}."""
    from . import face_tags
    materials, tags = scene.get('materials') or {}, set()
    for mesh in scene.get('meshes') or ():
        tags.add(mesh.get('material', ''))
        if mesh.get('face_materials') is not None:
            tags.update(face_tags.worn(mesh))
    for entry in scene.get('extra_geometry') or ():
        tags.add(entry.get('material', ''))
    return {tag if tag in materials else '': materials[tag if tag in materials else ''] for tag in tags if tag in materials or '' in materials}


def _beneath(material):
    """Whether light goes beneath a material's surface."""
    from .presence_shadows import made_of
    for one in made_of(material):
        try:
            if float(one.get('subsurface_amount') or 0) > 0:
                return True
        except (TypeError, ValueError):
            pass
        if any(str(key).startswith('subs') for key in one.get('textures') or {}) or 'Skin' in str(one.get('native_shader') or ''):
            return True
    return False


def _tag(tag):
    return str(tag) or 'the default material'


def _bounces(scene, render, worn, volumes):
    from .presence_shadows import cuts_out
    through = sorted(_tag(tag) for tag, material in worn.items() if cuts_out(material))
    kinds = set(ALWAYS)
    if through:
        kinds.add('presence')
    if any(_beneath(material) for material in worn.values()):
        kinds.add('subsurface')
    if volumes:
        kinds.add('volume')
    if any(entry.get('kind') == 'curves' for entry in scene.get('extra_geometry') or ()):
        kinds.add('hair')
    return {'limits': {kind: int(render[key]) for key, kind in BOUNCES}, 'kinds': [kind for _, kind in BOUNCES if kind in kinds], 'through': through}


def _item(identity):
    """The item of Modo's that something of a scene is, by the identity it was given: its first part."""
    return str(identity or '').split('|')[0]


def _owner(entry):
    return str(entry.get('source_item') or _item(entry.get('identity')))


def triangles(polygons, corners, resolution=1):
    """The triangles polygons are cut into: at a subdivision surface's resolution (how many pieces each edge is cut into), or as they are."""
    if resolution < 2:
        return max(0, corners - 2 * polygons)
    return corners * resolution * resolution // 2


def _geometry(scene, settings, render):
    """Its objects, most triangles first, and what limits keep from them."""
    from . import face_tags, options, rows
    most = int(render['max_geometry_resolution']) if render['enable_max_geometry_resolution'] else 0
    objects, flat, held, by_view, evaluated, curved = {}, [], [], False, False, False
    for mesh in scene.get('meshes') or ():
        if mesh.get('volumetric') or not mesh.get('faces'):
            continue
        entry = objects.setdefault(_owner(mesh), {'name': str(mesh.get('name') or 'a mesh'), 'polygons': 0, 'triangles': 0, 'placed': 0, 'level': 0, 'strands': 0})
        polygons, corners = len(mesh['faces']), rows.corner_count(mesh['faces'])
        left_out = face_tags.gone(mesh)
        if left_out is not None:
            sizes = rows.counts(mesh['faces']) or [len(face) for face in mesh['faces']]
            polygons, corners = left_out.count(0), sum(size for size, out in zip(sizes, left_out) if not out)
        placed = len(mesh['instances']) if 'instances' in mesh else 1
        resolution = 1
        if mesh.get('subdivision') and not mesh.get('evaluated_geometry'):
            curved = True
            level = int(mesh.get('subdivision_level', 3))
            entry['level'] = max(entry['level'], level)
            resolution = 2 ** level
            if most and most < resolution:
                (flat if most == 1 else held).append(entry['name'])
                resolution = most
            own = options.object_values(mesh.get('geometry_settings', {}))
            by_view = by_view or bool(render['displacement_tessellation'] or (own['override'] and own['adaptive_error']))
        evaluated = evaluated or bool(mesh.get('evaluated_geometry'))
        entry['polygons'] += polygons
        entry['triangles'] += placed * triangles(polygons, corners, resolution)
        # (An object of several materials may be several meshes, each placed as often.)
        entry['placed'] = max(entry['placed'], placed)
    strands = points = 0
    for held_entry in scene.get('extra_geometry') or ():
        kind = held_entry.get('kind')
        if kind not in ('curves', 'points'):
            continue
        # (Fur grown into a file says how many fibres are in it.)
        count = int(held_entry.get('fur_fibres') or len(held_entry.get('counts') or ())) if kind == 'curves' else len(held_entry.get('vertices') or ())
        placed = len(held_entry['instances']) if held_entry.get('instances') else 1
        entry = objects.setdefault(_owner(held_entry), {'name': str(held_entry.get('name') or 'hair'), 'polygons': 0, 'triangles': 0, 'placed': placed,
                                                        'level': 0, 'strands': 0})
        entry['strands'] += placed * count
        if kind == 'curves':
            strands += placed * count
        else:
            points += placed * count
    listed = sorted(objects.items(), key=lambda pair: (-(pair[1]['triangles'] + pair[1]['strands']), pair[1]['name']))
    once = lambda names: list(dict.fromkeys(names))
    return {'objects': [dict(entry, identity=identity) for identity, entry in listed[:4 * HEAVIEST]], 'count': len(objects),
            'placed': sum(entry['placed'] - 1 for entry in objects.values() if entry['placed'] > 1),
            'polygons': sum(entry['polygons'] for entry in objects.values()), 'triangles': sum(entry['triangles'] for entry in objects.values()),
            'strands': strands, 'points': points, 'limit': most, 'flat': once(flat), 'held': once(held), 'by_view': by_view, 'curved': curved,
            # (Modo's own geometry though Render Settings ask for the kit's: a replicator or the like needs it for the whole scene.)
            'evaluated': evaluated and int((settings or {}).get('surface') or 0) != 2, 'lighter': bool(scene.get('_geometry_detail'))}


def _shines(colour):
    try:
        return any(float(part) > 0 for part in colour)
    except (TypeError, ValueError):
        return True


def _lights(scene, settings, render):
    """Its lights as (what light_shares knows it by, name, kind, item), and those that were left out as (name, why, item)."""
    from . import entities
    found, dark = [], [tuple(entry) for entry in scene.get('_left_out') or ()]
    production = scene.get('production') or {}
    environments = scene.get('environments') or []
    try:
        catalog = entities.catalog()
        own = [entity for entity in entities.checked(scene) if catalog[entity['class']]['category'] == 'light']
        if entities.replaces_environment(scene):
            environments = entities.kept_environments(environments)
    except (KeyError, TypeError, ValueError):
        own = []
    fill = float((settings or {}).get('environment') or 0)
    if fill > 0 and not (own and environments is not scene.get('environments')):
        found.append(('fill', 'Uniform Fill Light', 'EnvLight', ''))
    for index, environment in enumerate(environments):
        name, item = str(environment.get('name') or 'Environment'), _item(environment.get('identity'))
        if not float(environment.get('intensity', 1) or 0) > 0:
            dark.append((name, 'its intensity is 0', item))
            continue
        found.append(('environment:%d' % index, name, 'EnvLight', item))
    for index, light in enumerate(scene.get('lights') or ()):
        identity = str(light.get('identity', index))
        kind = ((production.get('lights') or {}).get(identity) or {}).get('kind') or light.get('kind', '')
        name, item = str(light.get('name') or identity), _item(light.get('identity'))
        if not float(light.get('intensity', 1) or 0) > 0 or not _shines(light.get('color', [1])):
            dark.append((name, 'its radiance is 0' if _shines(light.get('color', [1])) else 'its colour is black', item))
            continue
        found.append((identity, name, kind, item))
    for entity in own:
        name, item = str(entity.get('name') or entity['identity']), _item(entity['identity'])
        if not entities.value(entity, 'on'):
            dark.append((name, 'switched off', item))
        elif not float(entities.value(entity, 'intensity') or 0) > 0 and entity['class'] != 'PortalLight':
            dark.append((name, 'its intensity is 0', item))
        else:
            found.append((str(entity['identity']), name, entity['class'], item))
    names = {_owner(mesh): mesh.get('name') for mesh in scene.get('meshes') or ()}
    for identity, held in (production.get('objects') or {}).items():
        if held.get('mesh_light') and identity in names:
            found.append((str(identity), str(names[identity] or identity), 'MeshLight', _item(identity)))
    return {'lights': found, 'left_out': dark, 'samples': int(render['light_samples']), 'adaptive': bool(render['light_sampling_mode']),
            'shadows': bool(render['enable_shadowing'])}


def _box(vertices, matrix):
    """The size of points placed by a matrix: along the item's own axes, each by that axis's scale."""
    from . import rows
    if not len(vertices):
        return None
    low, high = rows.bounds(vertices) or (None, None)
    if low is None:
        low, high = ([side(vertex[axis] for vertex in vertices) for axis in range(3)] for side in (min, max))
    return _scaled([high[axis] - low[axis] for axis in range(3)], matrix)


def _scaled(size, matrix):
    flat = [float(value) for row in matrix for value in (row if isinstance(row, (list, tuple)) else [row])] if matrix else []
    if len(flat) != 16:
        return [float(value) for value in size]
    return [float(size[axis]) * math.sqrt(sum(flat[4 * axis + column] ** 2 for column in range(3))) for axis in range(3)]


def _volumes(scene):
    """What fills space in it: (name, kind, size as (x, y, z) or None, a file's name or '', item)."""
    from pathlib import Path
    from . import entities, particles, volumetrics
    found = []
    for mesh in scene.get('meshes') or ():
        if mesh.get('volumetric'):
            owner = _owner(mesh)
            found.append((str(mesh.get('name') or 'Fog'), 'Fog of a light' if mesh.get('source_item') else 'Environment fog', _box(mesh['vertices'], mesh.get('matrix')), '',
                          owner[len(volumetrics.PREFIX):] if owner.startswith(volumetrics.PREFIX) else owner))
    materials, curtains = scene.get('materials') or {}, set()
    try:
        catalog = entities.catalog()
        known = [entity for entity in entities.checked(scene) if not str(entity['identity']).startswith(volumetrics.PREFIX)]
    except (KeyError, TypeError, ValueError):
        catalog, known = {}, []
    for entity in known:
        kind = entity['class']
        if catalog[kind]['category'] == 'volume':
            curtains.add(entity['identity'])
            size = _scaled(entities.value(entity, 'modo_size'), entity.get('matrix')) if 'modo_size' in catalog[kind]['attributes'] else None
            found.append((str(entity.get('name') or kind), 'dw' + kind.replace('Volume', ''), size, '', _item(entity['identity'])))
        elif kind == 'VdbGeometry':
            found.append((str(entity.get('name') or kind), 'VDB', None, Path(str(entities.value(entity, 'model') or '')).name, _item(entity['identity'])))
    for entry in scene.get('extra_geometry') or ():
        if entry.get('kind') == 'vdb':
            sprite = str(entry.get('identity', '')).startswith(particles.PREFIX)
            found.append((str(entry.get('name') or 'VDB'), 'Particles' if sprite else 'VDB', None, '' if sprite else Path(str(entry.get('file') or '')).name, _owner(entry)))
    return found


def gather(scene, settings):
    """Everything sections() needs of a scene (host.snapshot, as it was rendered) and its render settings (scene_settings.complete)."""
    render, worn, volumes = limits(scene, settings), _worn(scene), _volumes(scene)
    return {'bounces': _bounces(scene, render, worn, volumes), 'geometry': _geometry(scene, settings, render), 'lights': _lights(scene, settings, render),
            'volumes': {'volumes': volumes, 'settings': {key: render[key] for key in VOLUMES + MORE_VOLUMES}, 'bounces': int(render['max_volume_depth'])}}


# ---- what the renderer counted
class Counted:
    """A renderer's own count of what it renders: the triangles drawn, every copy's counted (None where it is not told: MoonRay), and
    held (of MoonRay, faces of three or four corners); the hairs and curves; the points; how much memory they take, in MB, or None; and
    by geometry, named by the item each belongs to."""
    __slots__ = ('triangles', 'held', 'curves', 'points', 'megabytes', 'by_item')

    def __init__(self, triangles, held, curves, points, megabytes, by_item):
        self.triangles, self.held, self.curves, self.points, self.megabytes, self.by_item = triangles, held, curves, points, megabytes, by_item

    def __eq__(self, other):
        return isinstance(other, Counted) and all(getattr(self, key) == getattr(other, key) for key in self.__slots__)


# MoonRay's table of what it rendered, at a render's end (RenderStatistics.cc): '... | /modo/mesh/4 109566 64085 0 0 0'. (Its lines
# come with a carriage return.)
_TABLE = re.compile(r'\| (/\S+) +(\d+) +(\d+) +(\d+) +(\d+) +(\d+)[ \r]*$', re.M)
_MEMORY = re.compile(r'\| Geometry memory += ([\d.]+) ([KMGT]?)B')


def counted_log(log, owners=None):
    """A Counted from the words of a MoonRay render that has ended, or None where its table is not in them. owners: as of counted."""
    begins = log.rfind('- Geometry Statistics -')
    ends = log.find('- Geometry Statistics Summary -', begins)
    if begins < 0 or ends < 0:
        return None
    faces = curves = 0
    by_item = {}
    for name, here, _, hairs, _, _ in _TABLE.findall(log[begins:ends]):
        faces, curves = faces + int(here), curves + int(hairs)
        item = (owners or {}).get(name, '')
        if item and int(here):
            by_item[item] = by_item.get(item, 0) + int(here)
    memory = _MEMORY.findall(log)
    megabytes = round(float(memory[-1][0]) * {'': 1e-6, 'K': 1 / 1024, 'M': 1, 'G': 1024, 'T': 1024 * 1024}[memory[-1][1]]) if memory else None
    return Counted(None, faces, curves, 0, megabytes, by_item)


def counted(line, owners=None):
    """A Counted from the line XPU2 writes (@@MODO_XPU2 GEOMETRY, xpu2_session.cc), or None where it cannot be read. owners: {a geometry's
    name in the scene: the item's}."""
    head, *rest = str(line).split(' | ')
    try:
        drawn, held, curves, _, points, megabytes, _ = (int(part) for part in head.split())
        by_item = {}
        for part in rest:
            here, _, name = part.split(' ', 2)
            name = (owners or {}).get(name.strip(), '')
            if name:
                by_item[name] = by_item.get(name, 0) + int(here)
    except ValueError:
        return None
    return Counted(drawn, held, curves, points, megabytes, by_item)


# ---- the lines shown
def _entry(key):
    from . import scene_settings
    return next(entry for entry in scene_settings.FIELDS if entry['key'] == key)


def _default(key):
    from . import options
    return options.RENDER[key][0]


def _plain(key, value):
    entry = _entry(key)
    if entry['kind'] == 'choice':
        return str(next((words for words, held in entry['choices'] if held == value), value))
    if entry['kind'] == 'bool':
        return 'On' if value else 'Off'
    return '%g' % round(value, 4)


ADDS = 'What it adds: the share of the picture\'s light that comes by at least one bounce of this kind and would be missing without it. The shares overlap: ' \
       'light that was bounced by a mirror and by a wall is counted with both.'
PAST = 'What it cuts off: light that takes more bounces of this kind than the limit lets it, as a share of the picture\'s.'


def cut(kind, shares):
    """How much light a kind's limit cuts off, as (over the picture, where it is most) where that is worth saying, else None."""
    past = shares.past.get(kind) if shares else None
    return past if past and (past[0] >= CUT or past[1] >= CUT_HERE) else None


def bounces(facts, engine='', shares=None):
    held, rows, notes = facts['bounces'], [], []
    heads = ('Limit', 'Default') + (('Adds', 'Cut off') if shares else ())
    total = held['limits']['total']
    for key, kind in BOUNCES:
        if kind not in held['kinds'] or (engine == 'moonlightipr' and kind in NOT_IPR):
            continue
        limit, default = held['limits'][kind], _default(key)
        tip = [_entry(key).get('tip') or '']
        cells, state = [str(limit), str(default)], '' if limit == default else 'changed'
        if kind in ('diffuse', 'glossy', 'mirror', 'volume') and limit > total:
            tip.append('Total ends a path after %s of any kind, so that this limit is not reached.' % many(total, 'bounce'))
        if shares:
            adds, past = shares.adds.get(kind), shares.past.get(kind)
            cells += [percent(adds) if adds is not None else '', percent(past[0]) if past else '']
            if adds is not None:
                tip.append(ADDS)
            if past:
                tip.append(PAST + (' Where it is most, %s of the light there.' % percent(past[1]) if past[1] > past[0] else ''))
            elif kind in ('diffuse', 'glossy', 'mirror') and limit >= total and adds:
                tip.append('What goes past this limit goes past Total\'s too, and is counted there.')
            if cut(kind, shares):
                state = 'cut'
        if kind == 'presence' and limit == 0:
            state = 'cut'
            notes.append(('See-through surfaces are solid (%s): Presence is at 0, which lets no ray pass one.' % few(held['through']), 'cut'))
        rows.append(Row(kind, _entry(key)['label'], tuple(cells), ' '.join(part if part.endswith('.') else part + '.' for part in tip if part), state))
    if shares and shares.direct is not None:
        notes.append(('%s of the picture\'s light is seen directly, %s comes straight from the lights, and %s has bounced.'
                      % (percent(shares.seen), percent(shares.direct), percent(shares.adds.get('total', 0.0))), ''))
    return Section('bounces', 'Bounces', (Table(heads, tuple(rows)),), tuple(notes))


def geometry(facts, count=None):
    held, notes = facts['geometry'], []
    rows = [Row('objects', 'Objects', (number(held['count']),), 'Objects with polygons, hair or points in them.', '')]
    if held['placed']:
        rows.append(Row('placed', 'Copies of them', (number(held['placed']),), 'Instances, and what replicators place: each shares its original\'s geometry.', ''))
    rows.append(Row('polygons', 'Polygons', (number(held['polygons']),), 'As the scene has them, before anything is subdivided. Copies are not counted.', ''))
    if count and count.triangles is None:
        rows.append(Row('faces', 'Faces rendered', (number(count.held),), 'What MoonRay cut them into, by its own count: faces of three or four corners. A copy shares its '
                        'original\'s.', ''))
    elif count:
        rows.append(Row('triangles', 'Triangles rendered', (number(count.triangles),), 'What the renderer cut them into, by its own count, each copy\'s counted. It holds %s: '
                        'copies share theirs.' % number(count.held), ''))
    elif held['triangles']:
        about = 'up to ' if held['by_view'] and held['curved'] else ''
        rows.append(Row('triangles', 'Triangles rendered', (about + number(held['triangles']),), 'By each object\'s subdivision level, each copy\'s counted.'
                        + (' Subdivision surfaces are cut by their size in the picture, so there may be fewer.' if about else ''), ''))
    if held['strands']:
        rows.append(Row('strands', 'Hairs and curves', (number(held['strands']),), '', ''))
    if held['points']:
        rows.append(Row('points', 'Points', (number(held['points']),), '', ''))
    if count and count.megabytes is not None:
        rows.append(Row('memory', 'Memory', ('%s MB' % format(count.megabytes, ',') if count.megabytes else 'under 1 MB',), 'What the geometry takes, by the renderer\'s own count.', ''))
    heaviest = []
    size = lambda entry: count.by_item.get(entry['identity'], entry['triangles']) if count and count.by_item else entry['triangles']
    for entry in sorted(held['objects'], key=lambda entry: (-(size(entry) + entry['strands']), entry['name']))[:HEAVIEST]:
        here = size(entry)
        what = many(entry['strands'], 'hair') if entry['strands'] > here else number(here)
        tip = [many(entry['polygons'], 'polygon')] if entry['polygons'] else []
        if entry['level']:
            tip.append('Subdivision Level %d' % entry['level'])
        if entry['placed'] > 1:
            tip.append('placed %s times' % number(entry['placed']))
        limited = entry['name'] in held['flat'] or entry['name'] in held['held']
        heaviest.append(Row(entry['identity'], entry['name'], (str(entry['level']) if entry['level'] else '', what), (', '.join(tip) + '.') if tip else '', 'cut' if limited else '',
                            entry['identity']))
    if held['flat']:
        notes.append(('%s keep%s the flat sides of the cage: Limit Geometry Resolution is on, at 1.' % (few(held['flat']), 's' if len(held['flat']) == 1 else ''), 'cut'))
    if held['held']:
        notes.append(('%s %s cut less finely than %s Subdivision Level asks: Limit Geometry Resolution is on, at %d.' % (
            few(held['held']), 'is' if len(held['held']) == 1 else 'are', 'its' if len(held['held']) == 1 else 'their', held['limit']), 'cut'))
    if held['evaluated']:
        notes.append(('Modo\'s own geometry is rendered, as something in the scene (a replicator, or the like) needs it: Surfaces and Subdivision Level change nothing here.', ''))
    if held['lighter']:
        notes.append(('This is a picture of the realtime preview, which cuts objects less finely than a render, and draws dense ones lighter.', ''))
    tables = [Table((), tuple(rows))]
    if heaviest:
        tables.append(Table(('Level', 'Faces' if count and count.triangles is None and count.by_item else 'Triangles'), tuple(heaviest)))
    return Section('geometry', 'Geometry', tuple(tables), tuple(notes))


def lights(facts, shares=None):
    held, notes = facts['lights'], []
    found = list(held['lights'])
    given = shares.lights if shares else {}
    if shares:
        found.sort(key=lambda light: -given.get(light[0], -1.0))
    rows = []
    for identity, name, kind, item in found[:LISTED]:
        share = given.get(identity)
        rows.append(Row(identity, name, (LIGHTS.get(kind, kind),) + ((percent(share) if share is not None else '',) if shares else ()), '',
                        'quiet' if share is not None and share < NOTHING else '', item))
    if len(found) > LISTED:
        rest = [given[identity] for identity, *_ in found[LISTED:] if identity in given]
        rows.append(Row('more', '%d more' % (len(found) - LISTED), ('',) + ((percent(sum(rest)) if rest else '',) if shares else ()), few([name for _, name, *_ in found[LISTED:]], 12), 'quiet'))
    if shares:
        if shares.others is not None:
            rows.append(Row('others', 'Lights not told apart', ('', percent(shares.others)), 'The scene has more lights than are measured one by one.', 'quiet'))
        if shares.shining:
            rows.append(Row('shining', 'Shining surfaces', ('', percent(shares.shining)), 'Luminous materials, and fire and other volumes that shine.', ''))
    tables = [Table(('Kind', 'Gives') if shares else ('Kind',), tuple(rows))] if rows else []
    if not found:
        notes.append(('No light is in this scene but what shines by itself.' if not held['left_out'] else 'Every light of this scene is left out.', 'cut' if held['left_out'] else ''))
    elif held['shadows']:
        each, count = held['samples'] ** 2, len(found)
        if held['adaptive'] and count > 1:
            notes.append(('Light Sampling is Adaptive: a few of the lights are picked at each point.', ''))
        else:
            notes.append(('Shadow rays at each point a sample meets: %s (%s, %s of each).' % (number(each * count), many(count, 'light'), many(each, 'sample')), ''))
    if held['left_out']:
        tables.append(Table(('Left out',), tuple(Row('out:%d' % index, name, (why,), '', 'quiet', item) for index, (name, why, item) in enumerate(held['left_out'][:LISTED]))))
        if len(held['left_out']) > LISTED:
            notes.append(('%d more are left out.' % (len(held['left_out']) - LISTED), ''))
    return Section('lights', 'Lights', tuple(tables), tuple(notes))


def volumes(facts, engine='', shares=None):
    held, notes, rows = facts['volumes'], [], []
    if not held['volumes']:
        return Section('volumes', 'Volumes', (), (('No fog, cloud or other volume is in this scene.', ''),))
    for index, (name, kind, size, file, item) in enumerate(held['volumes'][:LISTED]):
        rows.append(Row('volume:%d' % index, name, (kind,), '\n'.join(part for part in (' x '.join(length(side) for side in size) if size else '', file) if part), '', item))
    if len(held['volumes']) > LISTED:
        rows.append(Row('more', '%d more' % (len(held['volumes']) - LISTED), ('',), few([name for name, *_ in held['volumes'][LISTED:]], 12), 'quiet'))
    tables = [Table(('Kind',), tuple(rows))]
    settings = []
    for key in VOLUMES + MORE_VOLUMES:
        value, default = held['settings'][key], _default(key)
        changed = not math.isclose(float(value), float(default), rel_tol=1e-5, abs_tol=1e-9)
        if key in VOLUMES or changed:
            dark = key == 'volume_illumination_samples' and not value
            settings.append(Row(key, _entry(key)['label'], (_plain(key, value), _plain(key, default)), _entry(key).get('tip') or '', 'cut' if dark else 'changed' if changed else ''))
    tables.append(Table(('Set to', 'Default'), tuple(settings)))
    if not held['settings']['volume_illumination_samples']:
        notes.append(('No light falls on the volumes: Light Samples is at 0 (Render Settings > Volumes).', 'cut'))
    if shares and shares.volumes is not None:
        said = '%s of the picture\'s light comes by way of a volume.' % percent(shares.volumes)
        lost = cut('volume', shares)
        if lost:
            said += ' The Volume bounce limit (%d) cuts %s off.' % (held['bounces'], percent(lost[0]))
        notes.append((said, 'cut' if lost else ''))
    return Section('volumes', 'Volumes', tuple(tables), tuple(notes))


def sections(facts, engine='', count=None, shares=None):
    """The four sections of a render. count: what its renderer counted (Counted). shares: what was measured of it (light_shares.Shares)."""
    if not facts:
        return ()
    return (bounces(facts, engine, shares), geometry(facts, count), lights(facts, shares), volumes(facts, engine, shares))


# ---- what to change
def advice(facts, engine='', shares=None):
    """What of a scene is lost by a limit, and the setting that gives it back: [advice.Advice], the plainest first."""
    from .advice import Advice
    found, held, shape = [], facts['bounces'], facts['geometry']
    if 'presence' in held['kinds'] and held['limits']['presence'] == 0 and engine != 'moonlightipr':
        found.append(Advice([('max_presence_depth', _default('max_presence_depth'))],
                            'See-through surfaces are solid (%s): the Presence limit is 0, which lets no ray pass one.' % few(held['through']), about='bounces'))
    if shape['flat'] or shape['held']:
        names = shape['flat'] or shape['held']
        found.append(Advice([('enable_max_geometry_resolution', False)],
                            ('Subdivision surfaces keep the flat sides of their cage (%s): Limit Geometry Resolution is on, at 1.' % few(names)) if shape['flat'] else
                            'Limit Geometry Resolution (%d) cuts subdivision surfaces less finely than their level asks (%s).' % (shape['limit'], few(names)), about='geometry'))
    if facts['volumes']['volumes'] and not facts['volumes']['settings']['volume_illumination_samples']:
        found.append(Advice([('volume_illumination_samples', _default('volume_illumination_samples'))],
                            'No light falls on the scene\'s volumes: Light Samples is at 0 (Render Settings > Volumes).', about='volumes'))
    # The limits that were measured to cut light off, the one that takes the most first. (What Presence takes at 0 is said above.)
    solid = {'presence'} if held['limits']['presence'] == 0 else set()
    lost = sorted(((cut(kind, shares), key, kind) for key, kind in BOUNCES if kind in held['kinds'] and kind not in solid and cut(kind, shares)), key=lambda one: -one[0][0])
    for (over, here), key, kind in lost[:2]:
        limit = held['limits'][kind]
        changes = [(key, min(64, limit + 2))]
        if kind == 'total':
            # The kinds that went as far as Total let them, and no further by a limit of their own, go on with it.
            changes += [(other, limit + 2) for other, name in BOUNCES if name in ('diffuse', 'glossy', 'mirror') and limit <= held['limits'][name] < limit + 2]
        elif limit + 2 > held['limits']['total']:
            changes.append(('max_depth', min(64, limit + 2)))
        found.append(Advice(changes, 'The %s limit (%d) cuts off %s of the picture\'s light%s. More bounces take longer.' % (
            _entry(key)['label'], limit, percent(over), ', and %s where it is most' % percent(here) if here >= 1.5 * over else ''), about='bounces'))
    return found
