# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The light at a point of the picture (Select Light Here, a click with Camera Navigation on): the one seen shining there, else one whose
middle is close by, else the one that lights what is there the most.

Most lights stand outside the picture, or are not seen by the camera: that last look is what finds them, from a lit place or from the
highlight they leave on it. It is an estimate of the kit's own, from where the lights stand, their sizes, colours and strengths, and
whether something stands between: no render is made for it. Works on a captured scene, as focus.py, whose rays it uses."""
import math

from . import focus
from .selection_outline import placed, projector

# A light whose middle falls this near the point clicked, in pixels of the window, is meant: a point light is a pixel or two.
REACH = 14
# What a place is taken for where its light is weighed: a grey surface under a thin clear coat, for the highlights.
GREY, COAT = 0.4, 0.05
# How far from the mirror's way a highlight is looked for, in degrees.
GLOSS = 4.0
# Kinds of light that stand somewhere, and the axis each shines along or stands on is its own -Z (a cylinder's, its Y).
STANDING = ('RectLight', 'DiskLight', 'SphereLight', 'SpotLight', 'CylinderLight', 'PortalLight', 'MeshLight')


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _unit(v):
    length = math.sqrt(_dot(v, v))
    return [c / length for c in v] if length > 0 else [0.0, 0.0, 0.0]


def _owner(mesh):
    return mesh.get('source_item') or str(mesh.get('identity') or '').split('|')[0]


def _lit(light, mesh):
    """A mesh that shines, as a light: its shape the mesh, its area near enough the half of its box's, for how bright it is."""
    from .selection_outline import placed as put
    low, high = focus._box_of(mesh['vertices']) or ([0.0] * 3, [0.0] * 3)
    matrix = [float(v) for v in (mesh['instances'][0] if mesh.get('instances') else mesh.get('matrix') or focus.IDENTITY)]
    x, y, z = ((high[k] - low[k]) * math.sqrt(_dot(matrix[4 * k:4 * k + 3], matrix[4 * k:4 * k + 3])) for k in range(3))
    return dict(light, mesh=mesh, shape={'vertices': mesh['vertices'], 'faces': mesh['faces'], 'matrix': matrix}, matrix=matrix,
                middle=put([(low[k] + high[k]) / 2 for k in range(3)], matrix), area=max(1e-9, x * y + y * z + z * x))


def lights(scene):
    """The scene's lights, Modo's and MoonRay's alike: each its item's identity, name, kind, place (matrix), size, colour, strength and
    whether the camera sees it; one that is a mesh of the scene, that mesh. Its strength is spread over its size, as MoonRay does, but
    where even is False."""
    from . import entities
    meshes = [mesh for mesh in scene.get('meshes') or [] if mesh.get('vertices') and mesh.get('faces')]
    everywhere, found = entities.lights_seen(scene), []
    controls = (scene.get('production') or {}).get('lights') or {}
    for light in scene.get('lights') or []:
        kind = (controls.get(light.get('identity')) or {}).get('kind') or light['kind']
        light = dict(light, kind=kind, matrix=entities.round_light(kind, light.get('matrix') or focus.IDENTITY), even=True,
                     seen=entities.seen_by_camera(scene, light))
        if kind == 'MeshLight' and light.get('shape'):
            low, high = focus._box_of(light['shape']['vertices']) or ([0.0] * 3, [0.0] * 3)
            light['middle'] = placed([(low[k] + high[k]) / 2 for k in range(3)], light['matrix'])
        found.append(light)
    for entity in scene.get('entities') or []:
        if (entities.catalog().get(entity['class']) or {}).get('category') != 'light' or not entities.value(entity, 'on'):
            continue
        kind = entity['class']
        shown = entities.value(entity, 'visible_in_camera')
        light = {'identity': entity['identity'], 'name': entity['name'], 'kind': kind, 'color': entities.value(entity, 'color') or [1.0, 1.0, 1.0],
                 'intensity': float(entities.value(entity, 'intensity') or 0) * 2.0 ** float(entities.value(entity, 'exposure') or 0),
                 'matrix': entities.round_light(kind, entity.get('matrix') or focus.IDENTITY),
                 'even': bool(entities.value(entity, 'normalized')) if kind not in ('EnvLight', 'MeshLight') else kind == 'MeshLight',
                 'seen': shown is not None and (int(shown) == 1 or (int(shown) == 2 and everywhere))}
        light.update({target: float(entities.value(entity, key) or 0) for key, target in entities.PREVIEW_LIGHTS.get(kind, {}).items()})
        if kind in ('RectLight', 'DiskLight'):
            light['sides'] = int(entities.value(entity, 'sidedness') or 0)      # (1 shines from its back, 2 from both)
        if kind == 'MeshLight':     # (it shines from the mesh it names)
            named = entity['parameters'].get('geometry')
            mesh = next((m for m in meshes if named and named in (m.get('name'), _owner(m))), None)
            if mesh is None:
                continue
            light = _lit(light, mesh)
        found.append(light)
    objects, taken = (scene.get('production') or {}).get('objects') or {}, {id(light['mesh']) for light in found if light.get('mesh')}
    for mesh in meshes if objects else ():
        lit = objects.get(_owner(mesh)) or {}
        if lit.get('mesh_light') and id(mesh) not in taken:
            found.append(_lit({'identity': _owner(mesh), 'name': mesh.get('name') or _owner(mesh), 'kind': 'MeshLight', 'even': True, 'seen': True,
                               'color': lit.get('light_color') or [1.0, 1.0, 1.0], 'intensity': float(lit.get('light_intensity', 1))}, mesh))
    replaced = any(light['kind'] == 'EnvLight' for light in found) and entities.replaces_environment(scene)
    for environment in [] if replaced else scene.get('environments') or []:
        if environment.get('identity'):
            colours = [environment[key] for key in ('zenith', 'nadir', 'color') if environment.get(key)] or [[1.0, 1.0, 1.0]]
            found.append({'identity': environment['identity'], 'name': environment.get('name') or 'the environment', 'kind': 'EnvLight',
                          'color': [sum(c[k] for c in colours) / len(colours) for k in range(3)], 'intensity': float(environment.get('intensity', 1)),
                          'matrix': focus.IDENTITY, 'even': False, 'seen': bool(environment.get('camera', True))})
    return found


def _shape_met(shape, eye, direction):
    """Where a ray meets a Mesh Light's shape: a mesh of its own, among none of the scene's."""
    held = dict(shape, matrix=shape.get('matrix') or focus.IDENTITY)
    held.pop('instances', None)
    kept = {key: focus._HELD[key] for key in focus._HELD}
    try:
        focus._HELD.update(scene=None, boxes={}, chunks={}, runs={}, placed={}, table=None)
        found = focus.along({'meshes': [held]}, eye, direction)
    finally:
        focus._HELD.update(kept)
    return found[0] if found else None


def meets(light, eye, direction):
    """How far along a ray a light's shape is, or None where the ray misses it, or it stands nowhere."""
    kind = light['kind']
    if kind == 'MeshLight':
        return _shape_met(light['shape'], eye, direction) if light.get('shape') else None
    back = focus.inverse(light['matrix']) if kind in STANDING else None
    if back is None:
        return None
    moved = [eye[k] - light['matrix'][12 + k] for k in range(3)]
    o = [moved[0] * back[k] + moved[1] * back[3 + k] + moved[2] * back[6 + k] for k in range(3)]
    d = [direction[0] * back[k] + direction[1] * back[3 + k] + direction[2] * back[6 + k] for k in range(3)]
    if kind in ('SphereLight', 'CylinderLight'):
        # (A cylinder's side alone, about its own Y, no caps: as it shines.)
        across = (0, 2) if kind == 'CylinderLight' else (0, 1, 2)
        a, b = sum(d[k] * d[k] for k in across), sum(o[k] * d[k] for k in across)
        c = sum(o[k] * o[k] for k in across) - light['radius'] ** 2
        inside = b * b - a * c
        if a <= 1e-24 or inside < 0:
            return None
        for t in ((-b - math.sqrt(inside)) / a, (-b + math.sqrt(inside)) / a):
            if t > 1e-6 and (kind == 'SphereLight' or abs(o[1] + t * d[1]) <= light['height'] / 2):
                return t
        return None
    if abs(d[2]) < 1e-18:
        return None
    t = -o[2] / d[2]
    x, y = o[0] + t * d[0], o[1] + t * d[1]
    there = x * x + y * y <= light['radius'] ** 2 if 'width' not in light or kind in ('DiskLight', 'SpotLight') else (
        abs(x) <= light['width'] / 2 and abs(y) <= light['height'] / 2)
    return t if t > 1e-6 and there else None


def shown(light, eye, direction):
    """How far along the camera's ray a light is seen, None where it is not: its shape, on the side it shines from. (A softbox between the
    camera and what it lights has its back to us: it is in no picture, and took every click behind it.)"""
    far = meets(light, eye, direction) if light['seen'] else None
    shines = _shines(light)
    return far if far is None or shines is None or _dot(direction, shines) < 0 else None


def in_view(scene, light):
    """Whether the camera sees a light shining where its middle is, whatever may stand before it."""
    eye = scene['camera'].get('matrix', focus.IDENTITY)[12:15]
    middle = light.get('middle') or light['matrix'][12:15]
    shines = _shines(light)
    return bool(light['seen']) and (shines is None or _dot([middle[k] - eye[k] for k in range(3)], shines) < 0)


def rim(light, eye=None, steps=40):
    """Points of the world round a light's shape, as they are seen from eye: for its outline in the picture."""
    kind, matrix = light['kind'], light['matrix']
    turn = [2 * math.pi * k / steps for k in range(steps)]
    if kind == 'SphereLight':
        middle = matrix[12:15]
        radius = light['radius'] * math.sqrt(_dot(matrix[0:3], matrix[0:3]))
        away = _unit([eye[k] - middle[k] for k in range(3)]) if eye else [0.0, 0.0, 1.0]
        side = _unit([away[1], -away[0], 0.0] if abs(away[2]) < 0.9 else [0.0, away[2], -away[1]])
        up = [away[1] * side[2] - away[2] * side[1], away[2] * side[0] - away[0] * side[2], away[0] * side[1] - away[1] * side[0]]
        return [[middle[k] + radius * (math.cos(a) * side[k] + math.sin(a) * up[k]) for k in range(3)] for a in turn]
    if kind in ('RectLight', 'PortalLight'):
        x, y = light['width'] / 2, light['height'] / 2
        local = [(-x, -y, 0), (x, -y, 0), (x, y, 0), (-x, y, 0)]
    elif kind == 'CylinderLight':
        r, y = light['radius'], light['height'] / 2
        local = [(r * math.cos(a), end, r * math.sin(a)) for end in (-y, y) for a in turn]
    elif kind in ('DiskLight', 'SpotLight'):
        local = [(light['radius'] * math.cos(a), light['radius'] * math.sin(a), 0) for a in turn]
    else:
        return []
    return [placed(p, matrix) for p in local]


def outline(scene, light, size, least=9):
    """The outline of a light's shape where it stands in the picture (size its width and height in pixels), as the points of a polygon, a
    ring about its middle where it is no larger than that; None for one that stands nowhere, or behind the camera."""
    camera = scene['camera']
    project = projector(camera, scene['width'], scene['height'])
    if light['kind'] not in STANDING:
        return None
    middle = project(light.get('middle') or light['matrix'][12:15])
    points = rim(light, camera.get('matrix', focus.IDENTITY)[12:15])
    if camera.get('projection', 'persp') != 'ortho':
        # (One that reaches behind the camera, as far as it is before it.)
        eye, back = camera.get('matrix', focus.IDENTITY)[12:15], _unit(camera.get('matrix', focus.IDENTITY)[8:11])
        before = [(p, -_dot([p[k] - eye[k] for k in range(3)], back)) for p in points]
        near = 1e-3 * max([1e-6] + [d for _, d in before])
        points = [p for p, d in before if d > near] + [[a[k] + (da - near) / (da - db) * (b[k] - a[k]) for k in range(3)]
                                                        for a, da in before if da > near for b, db in before if db <= near]
    held = lambda v: max(-1e5, min(1e5, round(v, 2)))
    points = sorted({(held(p[0] * size[0]), held(p[1] * size[1])) for p in (project(q) for q in points) if p is not None})
    if len(points) > 2 and max(points[-1][0] - points[0][0], max(p[1] for p in points) - min(p[1] for p in points)) >= 2 * least:
        def half(run):      # (the hull of them: every such shape is convex)
            out = []
            for p in run:
                while len(out) > 1 and (out[-1][0] - out[-2][0]) * (p[1] - out[-2][1]) - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0]) <= 0:
                    out.pop()
                out.append(p)
            return out[:-1]
        return half(points) + half(points[::-1])
    if middle is None:
        return None
    turn = [2 * math.pi * k / 32 for k in range(32)]
    return [(middle[0] * size[0] + least * math.cos(a), middle[1] * size[1] + least * math.sin(a)) for a in turn]


def within(shape, size):
    """Whether any of an outline's line passes through the picture (size its width and height in pixels)."""
    for (x0, y0), (x1, y1) in zip(shape, shape[1:] + shape[:1]):
        low, high = 0.0, 1.0      # (how much of this side of it: Liang and Barsky's clipping)
        for start, run, most in ((x0, x1 - x0, size[0]), (y0, y1 - y0, size[1])):
            if run:
                first, last = sorted((-start / run, (most - start) / run))
                low, high = max(low, first), min(high, last)
            elif not 0 <= start <= most:
                low, high = 1.0, 0.0
        if low <= high:
            return True
    return False


def _normal(mesh, face, number):
    """The way a mesh's face looks, in the world."""
    points = [mesh['vertices'][index] for index in list(mesh['faces'][face])]
    matrix = [float(v) for v in (mesh['instances'][number] if 'instances' in mesh else mesh.get('matrix', focus.IDENTITY))]
    points = [placed(p, matrix) for p in points]
    out = [0.0, 0.0, 0.0]
    for a, b in zip(points, points[1:] + points[:1]):      # (Newell's: any polygon's)
        out = [out[0] + (a[1] - b[1]) * (a[2] + b[2]), out[1] + (a[2] - b[2]) * (a[0] + b[0]), out[2] + (a[0] - b[0]) * (a[1] + b[1])]
    return _unit(out)


def _blocked(scene, point, way, before, light=None):
    """Whether something of the scene, but for the light itself, stands between a point and so far along a way from it."""
    found = focus.along(scene, point, way, but=(light or {}).get('mesh'))
    return found is not None and found[0] < before


def _shines(light):
    """The way a flat light shines, its own -Z (Sidedness: its back, or both sides); None for one that shines all round."""
    if light['kind'] not in ('RectLight', 'DiskLight', 'SpotLight', 'PortalLight') or light.get('sides') == 2:
        return None
    return _unit([v if light.get('sides') == 1 else -v for v in light['matrix'][8:11]])


def _area(light):
    """A light's surface, in the world."""
    matrix, kind = light['matrix'], light['kind']
    x, y = (math.sqrt(_dot(matrix[k:k + 3], matrix[k:k + 3])) for k in (0, 4))
    if kind in ('RectLight', 'PortalLight'):
        return light['width'] * x * light['height'] * y
    if kind in ('DiskLight', 'SpotLight'):
        return math.pi * light['radius'] ** 2 * x * y
    if kind == 'SphereLight':
        return 4 * math.pi * (light['radius'] * x) ** 2
    if kind == 'CylinderLight':
        return 2 * math.pi * light['radius'] * x * light['height'] * y
    return float(light.get('area') or 1.0)


def _spots(light, point):
    """A few places on a light, for what stands between."""
    middle = light.get('middle') or light['matrix'][12:15]
    edge = rim(light, point, 4)
    return [middle] + [[middle[k] + 0.6 * (p[k] - middle[k]) for k in range(3)] for p in edge[:4]]


def given(scene, light, point, normal, mirror):
    """What a light gives a place, before what stands between: (its light there on a grey surface, its highlight's), each with the ways to
    look along for something between, [(the way, how far)]."""
    bright = max(0.0, float(light['intensity'])) * max(0.0, sum(light['color'][:3]) / 3.0)
    if bright <= 0:
        return (0.0, []), (0.0, [])
    kind = light['kind']
    if kind == 'EnvLight':
        ways = [_unit([normal[k] + 0.9 * side[k] for k in range(3)]) for side in ((0, 0, 0), (1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, 0, 1), (0, 0, -1))]
        return (GREY * bright, [(way, math.inf) for way in ways if _dot(way, normal) > 0.05]), (COAT * bright, [(mirror, math.inf)])
    if kind == 'DistantLight':
        toward = _unit(light['matrix'][8:11])
        lit = GREY / math.pi * bright * max(0.0, _dot(normal, toward))
        near = _dot(mirror, toward) >= math.cos(math.radians(light.get('angle', 0.5) / 2 + GLOSS))
        return (lit, [(toward, math.inf)]), (COAT * bright if near else 0.0, [(toward, math.inf)])
    if kind == 'PortalLight':
        return (0.0, []), (0.0, [])     # (the environment's own light, let in)
    area, shines = max(1e-9, _area(light)), _shines(light)
    radiance = bright / (math.pi * area) if light['even'] else bright
    spots = _spots(light, point)
    lit, ways = 0.0, []
    for spot in spots:
        gap = [spot[k] - point[k] for k in range(3)]
        far = math.sqrt(_dot(gap, gap))
        if far < 1e-9:
            continue
        way = [c / far for c in gap]
        facing = max(0.0, _dot(normal, way))
        # (All round, it shows a quarter of its surface to any side.)
        turned = 0.25 if shines is None else max(0.0, -_dot(way, shines))
        if kind == 'SpotLight' and turned < math.cos(math.radians(min(179.0, light.get('cone', 45.0)) / 2)):
            turned = 0.0
        if facing * turned > 0:
            lit += GREY / math.pi * radiance * area * facing * turned / max(far * far, area / math.pi)
            ways.append((way, far * 0.999))
    # Its highlight: seen in a coat along the mirror's way, or close beside it.
    side = _unit([mirror[1], -mirror[0], 0.0] if abs(mirror[2]) < 0.9 else [0.0, mirror[2], -mirror[1]])
    up = [mirror[1] * side[2] - mirror[2] * side[1], mirror[2] * side[0] - mirror[0] * side[2], mirror[0] * side[1] - mirror[1] * side[0]]
    spread, seen = math.tan(math.radians(GLOSS)), []
    for a, b in ((0, 0), (1, 0), (-1, 0), (0, 1), (0, -1)):
        way = _unit([mirror[k] + spread * (a * side[k] + b * up[k]) for k in range(3)])
        far = meets(light, point, way)
        if far is not None and (shines is None or _dot(way, shines) < 0):
            seen.append((way, far * 0.999))
    return (lit / max(1, len(spots)), ways), (COAT * radiance * len(seen) / 5.0, seen)


def strongest(scene, found, point, normal, view):
    """The light that lights a place the most as it is seen from where view came, (the light, whether by its highlight); None where none
    reaches it. The likeliest first: one is weighed only while it could still give more than the best so far."""
    mirror = [view[k] - 2 * _dot(view, normal) * normal[k] for k in range(3)]
    start = [point[k] + 1e-4 * max(1.0, max(abs(c) for c in point)) * normal[k] for k in range(3)]
    asked = [(light, given(scene, light, start, normal, mirror)) for light in found]
    asked.sort(key=lambda one: -(one[1][0][0] + one[1][1][0]))
    best, most = None, 0.0
    for light, parts in asked:
        if parts[0][0] + parts[1][0] <= most:
            break
        through = []
        for amount, ways in parts:
            open_ways = sum(1 for way, far in ways if not _blocked(scene, start, way, far, light)) if amount > 0 else 0
            through.append(amount * open_ways / len(ways) if ways else 0.0)
        if sum(through) > most:
            best, most = (light, through[1] > through[0]), sum(through)
    return best


def at(scene, u, v, size, seen_only=False):
    """The light at (u, v) of the picture, size its width and height in pixels of the window: (the light, how it was found: 'there',
    'near', 'highlight' or 'lights'), or None. seen_only: only one the camera sees, and only where it is (a click, which else selects
    the mesh there)."""
    # (A mesh that shines is a mesh to a click.)
    found = [light for light in lights(scene) if not seen_only or (light['seen'] and not light.get('mesh'))]
    if not found:
        return None
    eye, direction = focus.ray(scene['camera'], scene['width'], scene['height'], u, v)
    met = focus.hit(scene, u, v, placed=True)
    depth = met[0] if met else math.inf
    # The nearest seen there, in front of what is there.
    ahead = [(t, index) for index, light in enumerate(found) for t in [shown(light, eye, direction)] if t is not None and t <= depth * 1.0001]
    if ahead:
        return found[min(ahead)[1]], 'there'
    itself = next((light for light in found if met and light.get('mesh') is met[1]), None)
    if itself is not None:
        return itself, 'there'
    # One close by, not behind anything. (A sun by the way it shines from.)
    project, close = projector(scene['camera'], scene['width'], scene['height']), []
    for index, light in enumerate(found):
        if light['kind'] == 'DistantLight':
            if met:
                continue
            place = [eye[k] + 1e6 * _unit(light['matrix'][8:11])[k] for k in range(3)]
        elif light['kind'] in STANDING:
            place = light.get('middle') or light['matrix'][12:15]
        else:
            continue
        spot = project(place)
        if spot is None:
            continue
        off = math.hypot((spot[0] - u) * size[0], (spot[1] - v) * size[1])
        if off > REACH:
            continue
        way = [place[k] - eye[k] for k in range(3)]
        far = math.sqrt(_dot(way, way))
        if light['kind'] == 'DistantLight' or not _blocked(scene, eye, _unit(way), far * 0.999, light):
            close.append((off, index))
    if close:
        return found[min(close)[1]], 'near'
    if seen_only:
        return None
    if not met:
        # Nothing there but what is behind the scene.
        behind = [light for light in found if light['kind'] == 'EnvLight']
        return (next((light for light in behind if light['seen']), behind[0]), 'there') if behind else None
    view = _unit(direction)
    point = [eye[k] + direction[k] * depth for k in range(3)]
    normal = _normal(met[1], met[2], met[3])
    if _dot(normal, view) > 0:
        normal = [-c for c in normal]
    best = strongest(scene, found, point, normal, view)
    return (best[0], 'highlight' if best[1] else 'lights') if best else None
