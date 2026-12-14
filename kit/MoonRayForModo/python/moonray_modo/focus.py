# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Find how far from the camera the surface under a point of the preview is.

The material there as well (hit), to select it in Modo. Works on a captured scene, the same one the preview was rendered from, so it sees instances
and evaluated geometry as rendered. Pure Python: one ray against every triangle, with a box
test per mesh placement first.
"""
import math

IDENTITY = [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0]


def ray(camera, width, height, u, v):
    """Where the ray through (u, v), 0..1 from the image's top left, starts and its direction, as MoonRay's camera makes
    it (rdla: film_width_aperture, the film offsets, the pixel aspect): a perspective camera's from its eye; an
    orthographic one's (projection 'ortho', ortho_width across) all parallel, each from its own point of the camera's
    plane. Taken from the eye through a perspective lens, an orthographic camera's rays went elsewhere but at the
    middle of the picture, and Select Mesh Here took what they met: the ground under a part (a tester's scene,
    2026-12-13). The direction advances one unit along the view axis, so a distance along it is a depth from the camera."""
    matrix = [float(value) for value in camera.get('matrix', IDENTITY)]
    orthographic = camera.get('projection', 'persp') == 'ortho'
    across = float(camera.get('ortho_width') or 1.0) if orthographic else float(camera['film_mm'])
    offset = camera.get('film_offset') or [0.0, 0.0]
    aspect = float(camera.get('pixel_aspect') or 1.0)
    half = across / 2.0
    # The film's window, its offsets in the film's own units; MoonRay divides the whole height by the pixel aspect.
    x = (2.0 * u - 1.0) * half + float(offset[0])
    y = ((1.0 - 2.0 * v) * half * height / max(1, width) + float(offset[1])) / aspect
    # Rows of the matrix are the basis vectors; the camera looks down its local -Z axis.
    if orthographic:
        return [matrix[12 + a] + x * matrix[a] + y * matrix[4 + a] for a in range(3)], [-matrix[8 + a] for a in range(3)]
    focal = float(camera['focal_mm'])
    return matrix[12:15], [(x * matrix[a] + y * matrix[4 + a]) / focal - matrix[8 + a] for a in range(3)]


def inverse(m):
    """The inverse of the 3 x 3 part of a placement, or None if it is flat."""
    a, b, c, d, e, f, g, h, i = m[0], m[1], m[2], m[4], m[5], m[6], m[8], m[9], m[10]
    det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g)
    if abs(det) < 1e-18 or not math.isfinite(det):
        return None
    return [(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det,
            (f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det,
            (d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det]


def box_hit(origin, direction, low, high, nearest):
    start, end = 0.0, nearest
    for k in range(3):
        if abs(direction[k]) < 1e-12:
            if origin[k] < low[k] or origin[k] > high[k]:
                return False
            continue
        one, two = (low[k] - origin[k]) / direction[k], (high[k] - origin[k]) / direction[k]
        if one > two:
            one, two = two, one
        start, end = max(start, one), min(end, two)
        if start > end:
            return False
    return True


def depth(scene, u, v):
    """Depth of the nearest surface under (u, v), or None where there is none."""
    found = hit(scene, u, v)
    return found[0] if found else None


def hit(scene, u, v, placed=False):
    """The nearest surface under (u, v): (its depth, the mesh, the index of its face in the mesh's faces), or None
    where there is none. The face says what material is there (its tag in the mesh's face_materials). placed: the index
    of the mesh's placement (its instances, 0 for a mesh placed once) at the end as well."""
    eye, direction = ray(scene['camera'], scene['width'], scene['height'], u, v)
    nearest = math.inf
    struck = None
    kept = _boolean_filter(scene, eye, direction)
    for mesh in scene.get('meshes', []):
        vertices, faces = mesh.get('vertices') or [], mesh.get('faces') or []
        if not vertices or not faces:
            continue
        low = [min(p[k] for p in vertices) for k in range(3)]
        high = [max(p[k] for p in vertices) for k in range(3)]
        for number, placement in enumerate(mesh['instances'] if 'instances' in mesh else [mesh.get('matrix', IDENTITY)]):
            m = [float(value) for value in placement]
            back = inverse(m)
            if back is None:
                continue
            # A point is placed as p . R + T, so the ray goes into the mesh's own space by the inverse.
            moved = [eye[k] - m[12 + k] for k in range(3)]
            o = [moved[0] * back[k] + moved[1] * back[3 + k] + moved[2] * back[6 + k] for k in range(3)]
            d = [direction[0] * back[k] + direction[1] * back[3 + k] + direction[2] * back[6 + k] for k in range(3)]
            if not box_hit(o, d, low, high, nearest):
                continue
            ox, oy, oz = o
            dx, dy, dz = d
            for index, face in enumerate(faces):
                a = vertices[face[0]]
                ax, ay, az = a[0], a[1], a[2]
                for n in range(1, len(face) - 1):
                    b, c = vertices[face[n]], vertices[face[n + 1]]
                    e1x, e1y, e1z = b[0] - ax, b[1] - ay, b[2] - az
                    e2x, e2y, e2z = c[0] - ax, c[1] - ay, c[2] - az
                    px, py, pz = dy * e2z - dz * e2y, dz * e2x - dx * e2z, dx * e2y - dy * e2x
                    det = e1x * px + e1y * py + e1z * pz
                    if -1e-14 < det < 1e-14:
                        continue
                    tx, ty, tz = ox - ax, oy - ay, oz - az
                    s = (tx * px + ty * py + tz * pz) / det
                    if s < 0.0 or s > 1.0:
                        continue
                    qx, qy, qz = ty * e1z - tz * e1y, tz * e1x - tx * e1z, tx * e1y - ty * e1x
                    w = (dx * qx + dy * qy + dz * qz) / det
                    if w < 0.0 or s + w > 1.0:
                        continue
                    t = (e2x * qx + e2y * qy + e2z * qz) / det
                    if 1e-6 < t < nearest and (kept is None or kept(mesh, t)):
                        nearest, struck = t, (mesh, index, number)
    if struck is None:
        return None
    return (nearest,) + (struck if placed else struck[:2])


def _boolean_filter(scene, eye, direction):
    """Render Booleans (render_booleans): whether a hit at depth t on a mesh is there as rendered, or None where the
    scene has none. A mesh a cutter cuts is not there inside the cutter; a cut face (boolean_owner, the mesh it is of) is
    there outside its mesh's other cutters and, where it is not exact (boolean_exact), inside its mesh. Not so, a pick
    went on to select the surface a cutter had taken away, or a cut face, which Modo has no item for."""
    cutters = [c for c in scene.get('render_booleans') or [] if c.get('cuts')]
    if not cutters:
        return None
    from .render_booleans import inside_cutter, inside_mesh
    cut_by = {}
    for cutter in cutters:
        for identity in cutter['cuts']:
            cut_by.setdefault(identity, []).append(cutter)
    meshes = {mesh.get('identity'): mesh for mesh in scene.get('meshes') or []}

    def kept(mesh, t):
        if mesh.get('boolean_empty'):
            return False  # an empty cut face's placeholder, seen by nothing (render_booleans._slots)
        point = [eye[k] + direction[k] * t for k in range(3)]
        owner = mesh.get('boolean_owner')
        if owner is None:
            return not any(inside_cutter(c, point) for c in cut_by.get(mesh.get('identity'), []))
        if any(inside_cutter(c, point) for c in cut_by.get(owner, []) if c.get('identity') != mesh.get('boolean_cutter')):
            return False
        whole = meshes.get(owner)
        return bool(mesh.get('boolean_exact')) or whole is None or inside_mesh(whole, point)
    return kept
