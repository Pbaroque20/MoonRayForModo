# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Pure Python scene serializer. Does not import or change the Modo scene."""
import math
import os
import re
from functools import lru_cache
from . import options, textures, outputs, __version__
from . import face_tags, rdlb, primitive_attributes, rows
from .scene_delta import CUT_FACE
from .serialization import ByLists, array as _kept
from array import array as numbers
from itertools import chain, groupby

# Whether the last realtime preview's scene had a mesh cut coarser than at rest (moonlightipr_detail): the preview
# window then sends it again with fine detail once it is left alone.
LAST_REFINABLE = False
# Whether the last realtime preview's scene (cut from a held dicing camera, _dicing_held) diced any mesh by the screen
# (an adaptive error): only then does a view at rest far from that camera need its meshes cut anew (panel._refine_detail).
# A sea is diced evenly from the held camera, the same from every view.
LAST_CUT_BY_VIEW = False

IDENTITY = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]
# How many names a material's native shaders' maps have to themselves (scene_text's native_index).
NATIVE_SPAN = 1000000
# The environment seen from the camera directly, past cut-outs (straight <Ts>) or through glass alone (mirror or glossy
# transmission), the part of a render's colour that its alpha leaves out where glass is see-through
# (tools/port_glass_alpha.py).
GLASS_SKY_LPE = "C(<TS>|<TG>|<Ts>)*<L.'modo_environment'>"
# And the Environment lighting beside it: past at least one bounce that is not through glass or a cut-out.
GLASS_LIT_LPE = "C(<TS>|<TG>|<Ts>)*(<R.>|<TD>|<V.>).*<L.'modo_environment'>"



def _expanded_for_links(scene):
    """The items whose instances are written each a mesh of its own (geometry.render_meshes) for their light links: those
    MoonRay's Light Links set (production objects), and, where Modo's own light links are on (native_light_links),
    the instances of a mesh placed by items other than the mesh's own: a Modo mesh instance is an item of its own, in
    its own groups. A replicator's copies are its own item's, linked as it is, so they stay its instances: every
    instance in the scene was split for Modo's links before, a replicator's 2,652 copies of 7 meshes going to XPU2 as
    as many meshes, past its geometry count (the user's scene, 2026-12-16)."""
    from .lighting import owner
    found={identity for identity,v in scene.get('production',{}).get('objects',{}).items()
           if v.get('link_enabled') or v.get('shadow_exclude') or v.get('light_filters') or v.get('mesh_light')}
    if scene.get('native_light_links',{}).get('lights'):
        for mesh in scene.get('meshes',[]):
            placed={str(v).split('|')[0] for v in mesh.get('instance_ids',[])}
            if placed-{owner(mesh)}:found|=placed
    return found

def number(value):
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("Scene contains a non-finite number")
    return format(value, '.12g')


def string(value):
    value = value if value.__class__ is str else str(value)
    if '<UDIM>' in value and os.name == 'nt':
        # MoonRay's Windows port lists a UDIM set's tiles with Windows separators (UdimTexture getUdimFilenames: the
        # folder joined to each file's name) and finds a tile by comparing that list with the path as written: written
        # with '/', no tile matched and every tile was missing (magenta). The user, 2026-12-09, a node over a UDIM set
        # in MoonLightIPR; MoonRay's own renders of a UDIM set were missing their tiles the same way.
        value = value.replace('/', '\\')
    return _string(value)


# The characters of an ASCII text written as numbers (_string), as the byte loop below writes them; but for the newline,
# taken first, they are rare.
_CONTROLS = re.compile('[\x00-\x1f\x7f]')


@lru_cache(maxsize=1 << 18)   # a scene from Modo can name a hundred thousand objects
def _string(value):
    # RDLA is Lua, not JSON; escape UTF-8 bytes, not JSON unicode escapes. The same names are written at every
    # render of a scene, thousands of them, so each is worked out once.
    if value.isascii():
        # By whole-text replacements, not a byte at a time: the rounded edges' and booleans' descriptions are tens of
        # megabytes (a byte at a time, 2 s for each 12 MB at every update that changed them; str.translate, 35 s for 95).
        escaped = value.replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\010')
        if _CONTROLS.search(escaped):
            escaped = _CONTROLS.sub(lambda found: '\\%03d' % ord(found.group()), escaped)
        return '"' + escaped + '"'
    out = []
    for byte in value.encode('utf-8'):
        if byte == 34:
            out.append('\\"')
        elif byte == 92:
            out.append('\\\\')
        elif 32 <= byte < 127:
            out.append(chr(byte))
        else:
            out.append('\\%03d' % byte)
    return '"' + ''.join(out) + '"'


def vector(values, kind='Vec3'):
    expected = 2 if kind == 'Vec2' else (4 if kind in ('Vec4', 'Rgba') else 3)
    if len(values) != expected:
        raise ValueError("Invalid vector dimension")
    return '%s(%s)' % (kind, ', '.join(number(v) for v in values))


_MAT4 = 'Mat4(' + ', '.join(['%.12g'] * 16) + ')'


def matrix(values):
    if len(values) != 16:
        raise ValueError("Transform must contain 16 values")
    # The sixteen at once (the same text as number() gives each), where all are finite: a scene from Modo has a
    # transform for every one of its tens of thousands of meshes. Anything else goes number by number, which says
    # what is wrong.
    try:
        held = tuple(map(float, values))
        if math.isfinite(math.fsum(held)):
            return _MAT4 % held
    except (TypeError, ValueError, OverflowError):
        pass
    return 'Mat4(%s)' % ', '.join(number(v) for v in values)


def _hard_edges():
    """Whether displaced polygon meshes keep their hard edges (native.displaced_hard_edges, a MoonRay Source Override)."""
    from .native import displaced_hard_edges
    return displaced_hard_edges()


def polygon_normals(vertices, faces):
    """Each polygon's normal (Newell's, of unit length; up where it has no area) at each of its corners, in order."""
    found = []
    for face in faces:
        x = y = z = 0.0
        count = len(face)
        for k in range(count):
            a, b = vertices[face[k]], vertices[face[(k + 1) % count]]
            x += (a[1] - b[1]) * (a[2] + b[2])
            y += (a[2] - b[2]) * (a[0] + b[0])
            z += (a[0] - b[0]) * (a[1] + b[1])
        length = math.sqrt(x * x + y * y + z * z)
        normal = [x / length, y / length, z / length] if length > 0 else [0.0, 1.0, 0.0]
        found.extend([normal] * count)
    return found


def turns_in_shutter(node):
    """Whether a node turns, scales or shears while the shutter is open (its matrix and matrix_close differ in more
    than their place). MoonRay then places each of its points along the arc between the shutter's ends, as an instance
    whose transform is turned there (use_rotation_motion_blur: a slerp on the CPU, 64 keys on the GPU), where by default
    it bakes the points in the world at the two ends and moves them along the straight line between: a wheel turning a
    quarter of a turn shrank toward its middle halfway through and its edge smeared (the user, 2026-12-17: "at 1/500 it
    should be an arc")."""
    if 'matrix_close' not in node:
        return False
    first, last = node.get('matrix', IDENTITY), node['matrix_close']
    return any(abs(float(first[k]) - float(last[k])) > 1e-9 for k in (0, 1, 2, 4, 5, 6, 8, 9, 10))


def rotation_lines(mesh, scene):
    """A mesh's rotation motion blur lines: where it turns while the shutter is open and the camera rendered through
    has Rotation Motion Blur on (camera_motion), use_rotation_motion_blur, and its Rotation Motion Keys as
    curved_motion_blur_sample_count, MoonRay's own count of a mesh's motion samples (2 to 129), which XPU2 takes as its
    steps along the arc and MoonRay XPU's Source Override as its keys."""
    from .camera_motion import KEYS, ROTATION, values
    camera = values({key: (scene.get('camera') or {})[key] for key in (ROTATION, KEYS) if key in (scene.get('camera') or {})})
    if not camera[ROTATION] or not turns_in_shutter(mesh):
        return []
    return ['    ["use_rotation_motion_blur"] = true,', '    ["curved_motion_blur_sample_count"] = %d,' % camera[KEYS]]


def node_matrix(node):
    first = matrix(node.get('matrix',IDENTITY))
    return 'blur(%s, %s)' % (first,matrix(node['matrix_close'])) if 'matrix_close' in node else first


def camera_delta(scene):
    """The render camera's place alone as a scene edit (its node_xform, as scene_text writes it): for a drag step that
    moves only the camera, the edit sent without writing the whole scene again and comparing it with the last (the
    user, 2026-11-22: "it's not drag fast in modo"; a car's steps wrote its whole text, its meshes' fingerprints, each
    time). A MoonRay camera item rendered through (entities.render_camera) as its own class; None for one a viewport does
    not look through (a bake camera)."""
    from . import entities
    from .camera import SPHERICAL
    try:chosen=entities.render_camera(scene)
    except Exception:return None
    if chosen:
        # The spherical camera made for a Modo camera of Spherical Map or Spherical VR (host.spherical_camera), put
        # where the drag moved the camera (incremental.move_only): its place alone, as a perspective one's.
        camera=scene.get('camera') or {}
        if chosen.get('identity')==str(camera.get('identity'))+SPHERICAL and chosen.get('class')=='SphericalCamera' and 'matrix' in chosen:
            return 'SphericalCamera("/modo/camera") {\n  ["node_xform"] = %s,\n}\n'%node_matrix(chosen)
        # A MoonRay camera item rendered through, moved by the drag (incremental.move_only): its place alone, under the
        # class entities.camera_lines writes it as. Chosen to render through, it is not the scene's camera (Modo's render
        # camera), whose id it does not share. A bake camera is left to the whole scene.
        if 'matrix' in chosen and chosen.get('class') in entities.VIEWED_CAMERAS:
            kind=chosen['class']
            if kind=='TiltShiftCamera' and not entities.tilt_shift():kind='PerspectiveCamera'
            return '%s("/modo/camera") {\n  ["node_xform"] = %s,\n}\n'%(kind,node_matrix(chosen))
        return None
    camera=scene.get('camera') or {}
    if 'matrix' not in camera:return None
    orthographic=camera.get('projection','persp')=='ortho'
    return '%s("/modo/camera") {\n  ["node_xform"] = %s,\n}\n'%('OrthographicCamera' if orthographic else 'PerspectiveCamera',node_matrix(camera))


def size_delta(width,height):
    """The picture's size alone as a scene edit, as scene_text writes it. A step of a drag carries it beside the camera's place:
    its first is where a preview that fits its window takes the window's size anew (panel._fit_width), and a newer step takes
    the place of one still waiting to be sent."""
    return 'SceneVariables {\n  ["image_width"] = %d,\n  ["image_height"] = %d,\n}\n'%(int(width),int(height))


def array(values):
    return '{' + ', '.join(values) + '}'


def many_vectors(values,kind):
    """A long list of vectors as text, written without a step of Python for each number: a heavy mesh has millions.
    The same text as vector() gives for each. Anything out of the ordinary is left to vector(), which says what is wrong."""
    from itertools import chain
    size = 2 if kind == 'Vec2' else (4 if kind in ('Vec4', 'Rgba') else 3)
    try:
        # One sum finds a number that is not finite, or a vector of the wrong size, among them all.
        if sum(map(len, values)) != size * len(values) or not math.isfinite(math.fsum(chain.from_iterable(values))):
            return None
        template = kind + '(' + ', '.join(['%.12g'] * size) + ')'
        return '{' + ', '.join(map(template.__mod__, map(tuple, values))) + '}'
    except (TypeError, ValueError, OverflowError):
        return None


def vector_array(values,kind='Vec3'):
    cached = _kept
    def write():
        whole = many_vectors(values,kind) if len(values) > 1000 else None
        return whole if whole is not None else array(vector(v,kind) for v in values)
    return cached(kind,values,write)

# Each mesh's faces by material (_parts_of), kept while its list of materials and the materials it names are the same:
# made anew at every write, a car's multi-material meshes were walked face by face at every realtime edit, and the
# binary file's cache, which knows a list by the list itself, never found them.
_PARTS = {}
face_tags.BESIDE.append(_PARTS)


# An instancer's displaced reference: at most this many splits of a face's edge, and this many triangles in all (shared
# by every placement); a moving realtime preview at most the coarse splits.
INSTANCED_SPLITS, INSTANCED_TRIANGLES, INSTANCED_COARSE_SPLITS = 256, 4000000, 32


def quads_alone(faces):
    """Whether every face has four corners. MoonRay's even tessellation (adaptive_error 0) gives a triangle among quads a
    degenerate edge as many points as the others, and its displacement there came out as walls and shards metres high (an
    Ocean Plane's centre, before it was made of quads: the user's dragon, 2026-11-23); diced by the screen, the same
    mesh is whole."""
    if getattr(faces, 'uniform', 0):
        return faces.uniform == 4
    held = rows.counts(faces)
    if held is not None:
        return not len(held) or (min(held) == 4 and max(held) == 4)
    return all(len(face) == 4 for face in faces)


def instanced_resolution(mesh, scene, width, held, detail, error):
    """The even mesh_resolution of a displaced instancer's reference: its mean edge, at its nearest placement, cut to
    about error pixels; never under the level's own (held), within INSTANCED_SPLITS and INSTANCED_TRIANGLES."""
    import math
    from . import moonlightipr_detail
    camera = scene.get('dicing_camera') or scene.get('camera') or {}
    try:
        pixels = moonlightipr_detail.edge_pixels(mesh, camera, width)
    except Exception:
        return held
    want = int(math.ceil(pixels / max(float(error), 0.25)))
    faces = max(1, len(mesh['faces']))
    most = min(INSTANCED_COARSE_SPLITS if detail == 'coarse' else INSTANCED_SPLITS,
               max(1, int(math.sqrt(INSTANCED_TRIANGLES / (2.0 * faces)))))
    return max(held, min(want, most))


def _parts_of(face_materials, materials):
    """{material tag: [its faces]}, a face whose tag names no material under '', those left out of the render under HIDDEN."""
    known = tuple(sorted(tag for tag in face_tags.worn({'face_materials': face_materials}) if tag in materials)) if face_materials else ()
    key = (id(face_materials), known)
    held = _PARTS.get(key)
    if held is not None and held[0] is face_materials:
        return held[1]
    parts = face_tags.parts(face_materials, set(known))
    if parts is None:
        # A run of faces of one material at a time: Modo's polygons mostly come so, and a run is counted and numbered
        # without a step of Python for each face.
        parts, chosen, face_index = {}, set(known), 0
        for face_tag, run in groupby(face_materials):
            limit = face_index + len(list(run))
            parts.setdefault(face_tag if face_tag in chosen else face_tags.HIDDEN if face_tags.hidden(face_tag) else '', []).extend(range(face_index, limit))
            face_index = limit
    if len(_PARTS) >= 4096:
        _PARTS.clear()
    _PARTS[key] = (face_materials, parts)
    return parts


def encoder(kind, source):
    """How one heavy list goes into the binary file: (what makes its bytes, the type they are read as)."""
    # Lists as Modo handed them over (rows.Rows, rows.Faces) go as the numbers they came in: the same bytes.
    if kind == 'vec3' or kind == 'vec2':
        size = 3 if kind == 'vec3' else 2
        held = rows.numbers(source, size)
        if held is None:
            # Rows of doubles (a curve's UVs, extra_geometry._shaped_natively): as 32-bit floats, as float_list makes them.
            doubles = rows.numbers(source, size, 'd')
            held = numbers('f', doubles) if doubles is not None else None
        encode, value_type = (lambda: rdlb.float_list(source if held is None else held, size)), (rdlb.VEC3F_VECTOR if size == 3 else rdlb.VEC2F_VECTOR)
    elif kind == 'indices':
        held = rows.corners(source)
        encode, value_type = (lambda: rdlb.int_list(numbers('l', chain.from_iterable(source)) if held is None else held)), rdlb.INT_VECTOR
    elif kind == 'counts':
        held = rows.counts(source)
        encode, value_type = (lambda: rdlb.int_list(numbers('l', map(len, source)) if held is None else held)), rdlb.INT_VECTOR
    elif kind == 'rgb':
        held = rows.numbers(source, 3)
        encode, value_type = (lambda: rdlb.float_list(source if held is None else held, 3)), rdlb.RGB_VECTOR
    elif kind == 'floats':
        # A run of 32-bit floats (cryptomatte.ids) as it is.
        encode, value_type = (lambda: rdlb.float_list(source, 1)), rdlb.FLOAT_VECTOR
    elif kind == 'float':
        # A weight map read by the adapter (rows.Singles) goes as its run of numbers.
        held = rows.numbers(source, 1)
        encode, value_type = (lambda: rdlb.float_list(numbers('f', (v[0] for v in source)) if held is None else held)), rdlb.FLOAT_VECTOR
    elif kind == 'string':
        encode, value_type = (lambda: rdlb.string_list(str(v[0]) for v in source)), rdlb.STRING_VECTOR
    elif kind == 'part_faces':
        # The faces as one run where the adapter sorted them (face_tags.Parts).
        encode, value_type = (lambda: rdlb.int_list(source.run if isinstance(source, face_tags.Parts)
                                                    else numbers('l', chain.from_iterable(source.values())))), rdlb.INT_VECTOR
    else:
        raise ValueError('Unknown heavy list ' + kind)
    return encode, value_type


def _heavy_line(name, attribute, kind, source, written, klass='RdlMeshGeometry', indent='    '):
    """One heavy list of a mesh (or of its UserData): as text in the scene, or (while rdlb.collecting) in its binary
    file instead."""
    encode, value_type = encoder(kind, source)
    # The list's text for a later change (scene_delta), from this list itself: the caller's `written` reads its loop's
    # variables when it is called, by when they name the scene's last mesh.
    fingerprint = rdlb.heavy(klass, name, attribute, value_type, source, kind, encode, '%s(%s)' % (klass, string(name)),
                             lambda kind=kind, source=source: _list_text(kind, source))
    if fingerprint is not None:
        return ['%s-- rdlb ["%s"] %s' % (indent, attribute, fingerprint) if fingerprint else '%s-- rdlb ["%s"]' % (indent, attribute)]
    return ['%s["%s"] = %s,' % (indent, attribute, written())]


def visibility_lines(visibility, indent='    '):
    """What sees a mesh, as MoonRay's flags (Modo's six: the camera, indirect light, reflections, refractions, subsurface, shadows)."""
    camera, indirect, reflection, refraction, _, shadow = visibility
    return ['%s["%s"] = %s,' % (indent, attribute, 'true' if value else 'false') for attribute, value in (
        ('visible_in_camera', camera), ('visible_shadow', shadow),
        ('visible_diffuse_reflection', indirect), ('visible_diffuse_transmission', indirect),
        ('visible_glossy_reflection', reflection), ('visible_mirror_reflection', reflection),
        ('visible_glossy_transmission', refraction), ('visible_mirror_transmission', refraction))]


def _list_text(kind, source):
    """The text of one heavy list, as the scene would hold it. Those whose change is structural (a mesh's corners,
    counts and parts) too: a Render Boolean's cut face's may change from one scene to the next (scene_delta.CUT_FACE),
    any other mesh's change is refused before its text is asked for."""
    if kind in ('vec3', 'vec2', 'rgb'):
        return vector_array(source, {'vec3': 'Vec3', 'vec2': 'Vec2', 'rgb': 'Rgb'}[kind])
    if kind == 'floats':
        return array(number(v) for v in source)
    if kind == 'float':
        return array(number(v[0]) for v in source)
    if kind == 'string':
        return array(string(str(v[0])) for v in source)
    if kind == 'indices':
        return mesh_array(source)
    if kind == 'counts':
        return mesh_array(source, True)
    if kind == 'part_faces':
        return array(str(f) for v in source.values() for f in v)
    return None


def mesh_array(values,counts=False):
    cached = _kept
    # map and chain run through a heavy mesh's faces without a step of Python for each corner.
    return cached('counts' if counts else 'indices',values,lambda:array(map(str,map(len,values))) if counts else array(map(str,chain.from_iterable(values))))

# Meshes cut apart by apart(), kept by the lists they were cut from: the pieces' own lists must stay the same from one
# render to the next for their text to be reused.
_APART = ByLists(64)


def double_sided(material):
    """Whether a material is Modo's Double Sided (host: dblSided; the topmost of a stack decides). A material that does not
    say (a scene not read from Modo's materials) is: it renders from both sides, as everything did before."""
    if not isinstance(material, dict):
        return True
    stack = material.get('material_stack')
    if stack:
        material = stack[-1]
    return bool(material.get('double_sided', True))


def sidedness_followed(scene):
    """Whether materials' Double Sided decides how faces are seen (Render Settings, Double Sided Always off); on, the
    default, every face is seen from both sides as before."""
    try:
        return not int((scene.get('render_settings') or {}).get('double_sided_always', 1))
    except (TypeError, ValueError):
        return False


def single_sided(mesh, materials):
    """Whether a mesh renders single-sided (MoonRay's side_type 1, tools/port_sidedness.py: its back faces unseen by the
    camera, their shadows cast): none of the materials it wears is Double Sided. A fog's mesh never is."""
    tags = face_tags.worn(mesh)
    found = [materials.get(tag) for tag in tags]
    if any(isinstance(m, dict) and (m.get('volume_only') or m.get('moonray_volume')) for m in found):
        return False
    return bool(found) and not any(double_sided(m) for m in found)


def apart(meshes, filled):
    """Give every part of a mesh that holds a volume a mesh of its own.

    MoonRay stops (an access violation as the render begins) when a volume is assigned to one part of a mesh of
    several parts, as when one glass ball with an absorption depth shares a mesh with other balls. A mesh that is
    all one material with that volume renders, so each such part is written out as that. filled is the set of
    material tags that carry a volume. Faces left out of the render count as a part here."""
    result = []
    for mesh in meshes:
        tags = mesh.get('face_materials')
        inside = sorted(tag for tag in face_tags.worn(mesh) if tag in filled) if tags else []
        if not inside or len(face_tags.run(tags)[0]) < 2 or len(tags) != len(mesh['faces']):
            result.append(mesh)
            continue
        lists = (mesh['faces'], tags, mesh['vertices'])
        key = (*map(id, lists), tuple(inside))
        held = _APART.get(key, lists)
        if held is None:
            held = (_pieces(mesh, inside),)
            _APART.put(key, lists, held[0])
        for own, changed in held[0]:
            result.append(dict(mesh, **changed) if own is None else dict({k: v for k, v in mesh.items() if k != 'face_materials'}, **changed))
    return result


def _pieces(mesh, inside):
    """What changes in a mesh for each piece of it: first what is left, then one piece for each tag in inside."""
    faces, tags = mesh['faces'], mesh['face_materials']
    starts, total = [], 0
    for face in faces:
        starts.append(total)
        total += len(face)
    corner_lists = {key: mesh[key] for key in ('uvs', 'normals') if mesh.get(key) and len(mesh[key]) == total}
    sets = {key: values for key, values in (mesh.get('uv_sets') or {}).items() if len(values) == total}

    def piece(chosen, own):
        # Only the points the piece uses, renumbered: a subdivision surface must not be handed points no face holds.
        order, used = {}, []
        cut = []
        for index in chosen:
            face = []
            for vertex in faces[index]:
                if vertex not in order:
                    order[vertex] = len(used)
                    used.append(vertex)
                face.append(order[vertex])
            cut.append(face)
        corners = [corner for index in chosen for corner in range(starts[index], starts[index] + len(faces[index]))]
        changed = {'faces': cut, 'vertices': [mesh['vertices'][v] for v in used]}
        if 'vertices_close' in mesh and len(mesh['vertices_close']) == len(mesh['vertices']):
            changed['vertices_close'] = [mesh['vertices_close'][v] for v in used]
        for key, values in corner_lists.items():
            changed[key] = [values[c] for c in corners]
        if mesh.get('uv_sets') is not None:
            changed['uv_sets'] = {key: [values[c] for c in corners] for key, values in sets.items()}
        # Vertex maps: a value for each point, cut to the piece's own points, and for each corner, to its corners.
        if mesh.get('point_attributes'):
            changed['point_attributes'] = {name: dict(held, values=[held['values'][v] for v in used]) for name, held in mesh['point_attributes'].items()}
        if mesh.get('corner_attributes'):
            changed['corner_attributes'] = {name: dict(held, values=[held['values'][c] for c in corners])
                                            for name, held in mesh['corner_attributes'].items() if len(held['values']) == total}
        if mesh.get('creases'):
            changed['creases'] = [(order[a], order[b], sharpness) for a, b, sharpness in mesh['creases'] if a in order and b in order]
        if mesh.get('corners'):
            changed['corners'] = [(order[a], sharpness) for a, sharpness in mesh['corners'] if a in order]
        if own is None:
            changed['face_materials'] = [tags[index] for index in chosen]
        else:
            # One material throughout, and a name of its own among the scene's shapes.
            changed.update(material=own, identity=str(mesh.get('identity', mesh.get('name', ''))) + '|volume|' + own)
        return own, changed
    rest = [index for index, tag in enumerate(tags) if tag not in inside]
    made = [piece(rest, None)] if any(not face_tags.hidden(tags[index]) for index in rest) else []
    return made + [piece([index for index, tag in enumerate(tags) if tag == own], own) for own in inside]


def dicing_lines(scene, entity_camera, lines):
    """The camera MoonRay works adaptive tessellation out for, written into lines where it is not the render camera;
    what the scene variables name it by, or None."""
    from . import entities
    chosen = scene.get('dicing_camera')
    if not chosen:
        return None
    if 'entity' in chosen:
        found = [e for e in entities.checked(scene) if e['identity'] == chosen['entity'] and entities.catalog()[e['class']]['category'] == 'camera']
        if not found or (entity_camera and entity_camera['identity'] == chosen['entity']):
            return None
        name, body = entities.block(entities.checked(scene), found[0])
        lines += body
        return name
    orthographic = chosen.get('projection', 'persp') == 'ortho'
    if not orthographic and chosen.get('focal_mm', 0) <= 0:
        raise ValueError('The dicing camera\'s focal length must be positive')
    lines += ['local dicing = %s("/modo/dicing_camera") {' % ('OrthographicCamera' if orthographic else 'PerspectiveCamera'),
              '  ["node_xform"] = %s,' % node_matrix(chosen),
              *([] if orthographic else ['  ["focal"] = %s,' % number(chosen['focal_mm'])]),
              '  ["horizontal_film_offset"] = %s,' % number(chosen.get('film_offset', [0, 0])[0]),
              '  ["vertical_film_offset"] = %s,' % number(chosen.get('film_offset', [0, 0])[1]),
              '  ["pixel_aspect_ratio"] = %s,' % number(chosen.get('pixel_aspect', 1)),
              '  ["film_width_aperture"] = %s,' % number(chosen.get('ortho_width', 1) if orthographic else chosen['film_mm']),
              '  ["near"] = 0.001,', '}']
    return 'dicing'


# What the temporary folder of a window's renders begins with (render.Renderer.directory).
RENDERS = 'MoonRayForModo-'


def _filter_inputs_folder():
    import tempfile
    from pathlib import Path
    return Path(tempfile.gettempdir()) / 'MoonRayForModo' / 'display-filter-inputs'


def filter_inputs_file(target):
    """Where the outputs display filters take in are written: MoonRay writes every output it renders, and these are
    no part of what was asked for. Beside a picture that is written to a window's own folder, under the name of its render, so
    that it goes when the render's files do; for any other, a file of the temporary folder."""
    import hashlib
    from pathlib import Path
    target = Path(target)
    if target.parent.name.startswith(RENDERS):
        return target.with_name(target.name.split('.')[0] + '.filter-inputs.exr')
    folder = _filter_inputs_folder()
    folder.mkdir(parents=True, exist_ok=True)
    return folder / (hashlib.sha1(str(target).encode('utf-8')).hexdigest()[:16] + '.exr')


def clear_filter_inputs(days=1.0):
    """What renders left in the temporary folder, deleted once it is a day old: until 0.6.4.2 every render with a display filter
    left a file there that nothing took away."""
    import time
    try:
        left = list(_filter_inputs_folder().iterdir())
    except OSError:
        return
    for path in left:
        try:
            if path.is_file() and time.time() - path.stat().st_mtime > days * 86400:
                path.unlink()
        except OSError:
            pass


def display_filter_lines(scene, lines, target, kept=None):
    """The scene's display filters, and the outputs they take in, for a picture written to target. kept: gives the lines that
    say what a file is saved as while the render goes on, and what it is taken up from."""
    from . import entities
    entities.emit_display_filters(scene, lines)
    inputs = filter_inputs_file(target)
    for index, name in enumerate(entities.filter_inputs(scene)):
        attributes = entities.input_attributes(name, scene.get('custom_aovs', []))
        lines += ['RenderOutput(%s) {' % string(entities.INPUT_PREFIX + name), '  ["file_name"] = %s,' % string(str(inputs)), *(kept(inputs) if kept else []),
                  '  ["channel_name"] = %s,' % string('input%d' % index), '  ["channel_format"] = 0,', '  ["compression"] = 1,']
        lines += ['  [%s] = %s,' % (string(attr), string(value) if isinstance(value, str) else ('true' if value else 'false') if isinstance(value, bool) else number(value))
                  for attr, value in attributes.items()]
        lines.append('}')


def _default_tile_order(scene):
    """Only native XPU with Linux scheduling defaults to MoonRay's Morton traversal."""
    from . import native
    mode = scene.get('execution_mode', 'auto')
    if not scene.get('_xpu2') and (mode == 'xpu' or (mode == 'auto' and native.auto_xpu())):
        if native.xpu_scheduling() == 'linux':
            return options.MORTON
    return options.SPIRAL_SQUARE


def scene_text(scene, width=640, height=360, samples=2, environment=0.15, output_file=None):
    # Ocean nodes' tiles are made for the frame being written (ocean.writing): the scene's time, in seconds.
    from . import ocean
    with ocean.writing(scene.get('time') or 0.0):
        # Their repeats fitted to the meshes they are on, where Fit to Mesh is on (ocean.fitted).
        # Instanced seas' scale in their mesh's points, as MoonRay displaces them in the mesh's own space (instance_scale;
        # seas alone, meshes wearing an Ocean node).
        from . import instance_scale
        return _configured_scene_text(ocean.spaced(ocean.fitted(instance_scale.baked(scene))), width, height, samples, environment, output_file)


def _configured_scene_text(scene, width=640, height=360, samples=2, environment=0.15, output_file=None):
    # Its own name: called _scene_text as the writer below is, it was replaced by it (2026-11-12 to 11-14), and scenes
    # were written without these settings, their textures converted one after another.
    from . import graph as graph_
    graph_.BUMP_STEP = bool(scene.get('_bump_step'))
    from .serialization import revision
    from .scene_references import configuration as reference_configuration
    from .working_space import configuration as working_configuration
    from .serialization import WRITING
    with WRITING,working_configuration(scene.get('asset_settings',{})),reference_configuration(scene),textures.configuration(scene.get("asset_settings",{})),revision(scene.get("_geometry_revision")):
        found=[]
        from . import conversions
        # The scene's textures are converted side by side, and all are done before the scene is handed on.
        from .coordinates import aliasing
        with textures.noting_missing(found),conversions.together(),aliasing():
            text=_scene_text(scene,width,height,samples,environment,output_file)
        if found:
            # Said once for each texture, with the scene's other notices.
            said=['Texture not found, rendered without it: '+path for path in found]
            held=scene.setdefault('warnings',[])
            held.extend(line for line in said if line not in held)
            scene['_missing_textures']=found
        return text

def material_volume(material):
    """The MoonRay volume item a material is filled with, and whether it is that volume alone: (name, only), the
    topmost layer of a stack that names one having the last word. ('', False) for none."""
    for layer in reversed((material or {}).get('material_stack') or [material or {}]):
        if layer.get('moonray_volume'):
            return str(layer['moonray_volume']), bool(layer.get('volume_only'))
    return '', False


def overscan_margin(scene, width, height, output_file):
    """How many pixels a render to a file goes past the frame on each side, across and up: Modo's camera overscan
    (1 for none) makes the picture that many times larger, the frame in its middle. A preview shows the frame alone."""
    scale = float((scene.get('camera') or {}).get('overscan', 1.0) or 1.0)
    if not output_file or scale <= 1.0 or not math.isfinite(scale):
        return 0, 0
    return int(round(int(width) * (scale - 1.0) / 2.0)), int(round(int(height) * (scale - 1.0) / 2.0))


def overscan_lines(scene, width, height, output_file):
    """MoonRay's windows for overscan: the frame stays the picture's display window, and the region rendered reaches
    past it on every side; the EXR keeps the frame as its display window and the rest as its data."""
    across, up = overscan_margin(scene, width, height, output_file)
    if not (across or up):
        return []
    width, height = int(width), int(height)
    return ['  ["aperture_window"] = {0, 0, %d, %d},' % (width, height),
            '  ["region_window"] = {%d, %d, %d, %d},' % (-across, -up, width + across, height + up)]


def _scene_text(scene, width=640, height=360, samples=2, environment=0.15, output_file=None):
    """Serialize a snapshot to an RDLA scene. samples is MoonRay's grid side."""
    if not 16 <= int(width) <= 16384 or not 16 <= int(height) <= 16384:
        raise ValueError("Image dimensions must be between 16 and 16384")
    if not 1 <= int(samples) <= 64:
        raise ValueError("Pixel sample grid must be between 1 and 64")
    from . import entities
    # A MeshLight item makes the mesh it names emit, through the same settings as Object controls.
    scene = entities.mesh_lights(scene)
    # A realtime preview (its _geometry_detail, from the preview window) cuts its meshes by their size on screen, from a
    # dicing camera held while the view moves little, unless the scene names one of its own (moonlightipr_detail).
    detail = scene.get('_geometry_detail')
    if detail and not scene.get('dicing_camera') and scene.get('camera'):
        from .moonlightipr_detail import held_dicing
        scene = dict(scene, dicing_camera=held_dicing(scene['camera'], scene.get('meshes', []), bool(scene.get('_detail_keep'))),
                     _dicing_held=True)
    if entities.replaces_environment(scene):
        # A MoonRay environment light set to replace Modo's: neither the Modo environments nor
        # the preview environment light are written; the camera background chosen in Render Settings is.
        scene = dict(scene, environments=entities.kept_environments(scene.get('environments', [])))
        environment = 0
    camera = scene['camera']
    dof = bool(camera.get('dof', False))
    if dof and (camera.get('f_stop', 4) <= 0 or camera.get('focus_distance', 4) <= 0):
        raise ValueError('Depth of field requires positive f-stop and focus distance')
    orthographic = camera.get('projection','persp') == 'ortho'
    if not orthographic and (camera['focal_mm']<=0 or camera.get('focal_mm_close',camera['focal_mm'])<=0):
        raise ValueError('Camera focal length must be positive at both shutter endpoints')
    if orthographic and camera.get('ortho_width',1)<=0:
        raise ValueError('Orthographic width must be positive')
    if camera.get('pixel_aspect',1)<=0:
        raise ValueError('Camera pixel aspect must be positive')
    from . import stereo
    film_offset=camera.get('film_offset',[0,0])
    if len(film_offset)!=2:
        raise ValueError('Camera film offset must have two components')
    focal = number(camera['focal_mm']) if not orthographic else None
    if not orthographic and 'focal_mm_close' in camera:
        focal='blur(%s, %s)' % (focal,number(camera['focal_mm_close']))
    lines = ['-- MoonRayForModo %s; scene units are meters' % __version__,
             'local camera = %s("/modo/camera") {' % ('OrthographicCamera' if orthographic else 'PerspectiveCamera'),
             '  ["node_xform"] = %s,' % node_matrix(camera),
             *([] if orthographic else ['  ["focal"] = %s,' % focal]),
             '  ["horizontal_film_offset"] = %s,' % number(film_offset[0]),
             '  ["vertical_film_offset"] = %s,' % number(film_offset[1]),
             '  ["pixel_aspect_ratio"] = %s,' % number(camera.get('pixel_aspect',1)),
             '  ["film_width_aperture"] = %s,' % number(camera.get('ortho_width',1) if orthographic else camera['film_mm']),
             '  ["dof"] = %s,' % ('true' if dof else 'false'),
             '  ["dof_aperture"] = %s,' % number(camera.get('f_stop', 4)),
             '  ["dof_focus_distance"] = %s,' % number(camera.get('focus_distance', 4)),
             '  ["bokeh"] = %s,' % ('true' if camera.get('iris_blades', 0) >= 3 else 'false'),
             '  ["bokeh_sides"] = %d,' % max(0, int(camera.get('iris_blades', 0))),
             '  ["bokeh_angle"] = %s,' % number(math.degrees(camera.get('iris_rotation', 0))),
             '  ["mb_shutter_open"] = %s,' % number(scene.get('motion_steps',[-.25,.25])[0]),
             '  ["mb_shutter_close"] = %s,' % number(scene.get('motion_steps',[-.25,.25])[-1]),
             '  ["near"] = 0.001,',
             # A stereo camera's eye (stereo.lines): none for one that renders from the middle.
             *stereo.lines(camera, scene), '}',
             'local lights = {}', 'local geometries = {}', 'local assignments = {}']
    entity_camera=entities.render_camera(scene)
    if entity_camera:
        # A MoonRay camera item set to render takes the place of the Modo camera.
        lines[1:lines.index('}')+1]=entities.camera_lines(scene,entity_camera)
        # Its own depth of field switches MoonRay's on (enable_dof), as the Modo camera's does: a camera item with its
        # lens its own (modo_lens off) rendered sharp, and a tilt-shift camera's tilt shows only with it.
        if entity_camera['class'] in entities.PERSPECTIVE_CAMERAS + ('OrthographicCamera',) and entities.value(entity_camera, 'dof'):
            dof=True
    dicing=dicing_lines(scene,entity_camera,lines)
    from . import geometry, lighting
    from . import cryptomatte
    crypto=bool((output_file or scene.get('preview_buffer_files')) and cryptomatte.enabled(scene))
    placed=[]
    render_meshes=list(geometry.render_meshes(scene.get('meshes',[]),expand_instances=_expanded_for_links(scene)))
    # Named UV sets that are their meshes' own UVs: read from modo_primary_uv by the materials written below, and not
    # written again with the meshes (coordinates.aliased_keys).
    from . import coordinates as coordinates_
    coordinates_.alias(render_meshes)
    multi_crypto=crypto and cryptomatte.multiple(scene)
    if multi_crypto and not scene.get('_crypto_categories'):
        raise ValueError('This scene has more than one Cryptomatte, and the MoonRay in use writes one in a render. Keep one of them '
                         "in the scene's outputs, or choose the kit's own runtime as the MoonRay folder in the preferences")
    # Fog, from a VDB or in a MoonRay box or sphere, is in the mattes as MoonRay with the plugin's patch has it.
    matted=render_meshes+scene.get('extra_geometry',[])+(entities.volume_shapes(scene) if crypto and cryptomatte.volumes() else [])
    # Cryptomatte in Its Own File (Output Renders): its outputs, and the object IDs they are made from, in a file beside
    # the picture with a header of their own; the picture's header has no manifest.
    crypto_apart=bool(output_file and crypto and cryptomatte.own_file_wanted(scene,scene.get('_safe'),scene.get('_recovery')))
    if output_file:
        cryptomatte.metadata(matted,lines,crypto and not multi_crypto and not crypto_apart,scene)
        if multi_crypto:
            for cat in ('object','material','asset'):
                cryptomatte.metadata(matted,lines,True,scene,cat)
        elif crypto_apart:
            cryptomatte.metadata(matted,lines,True,scene,cryptomatte.category(scene))
    lighting.emit(scene,render_meshes,float(environment),lines)
    # Keep material handles in a table to avoid Lua's local variable limit.
    lines.append('local materials = {}')
    materials = dict(scene.get('materials', {}))
    materials.setdefault('', {'color': [0.5, 0.5, 0.5], 'roughness': 0.4, 'metallic': 0})
    # What would crash MoonRay, mended and named (as the plugin does before a render; this keeps any other writer safe).
    from .shader_library import mend
    materials,native_library=mend(materials,scene.get('native_materials',{}),scene.setdefault('warnings',[]))
    from . import absorption
    from .clay import material as clay_material
    clay=clay_material(scene.get('_clay_preview'))
    media = {tag:None if clay else absorption.medium(material) for tag,material in materials.items()}
    # Each material's number (text_numbers), and the running one its native shaders' maps are named by: each material's its own, so that
    # one more material renames none of the others'.
    from . import text_numbers
    number_of = dict(zip(sorted(materials), text_numbers.of_materials(scene, sorted(materials))))
    native_index = [1000000000]
    # Each material's Shader Tree displacement, (height, distance), for its NormalDisplacement below.
    shader_displacement = {}
    from . import constant_maps, graph as graph_module, material_text
    around = material_text.circumstances()
    noted = None
    written = len(lines)

    def fold():
        """The last material's maps that come to one colour everywhere given way to it (constant_maps): one that is no stack, whose lines
        material_text has not had so already."""
        nonlocal written
        lines[written:] = constant_maps.folded(lines[written:], [height for height, _ in noted[1]] if noted else ())
        written = len(lines)
    for tag, material in sorted(materials.items()):
        fold()
        index = number_of[tag]
        native_index[0] = 1000000000 + index * NATIVE_SPAN
        # What the Shader Tree's displacement layers make, noted by graph.bindings as each material is written (the
        # loop goes on early in places, so the last material's is taken at the start of the next, and after it).
        if noted and noted[1]:shader_displacement[noted[0]] = noted[1][-1]
        noted = (tag, [])
        graph_module.DISPLACEMENT = noted[1]
        if clay:material=dict(clay)
        if material.get('material_stack'):
            material_text.emit_stack([absorption.surface(child) for child in material['material_stack']],tag,index,lines,native_library,native_index,around)
            written = len(lines)
            continue
        if material.get('node_graph'):
            from .nodes import emit as emit_graph
            ref=emit_graph(material,'/modo/nodes/%s'%index,native_index,lines,native_library)
            lines.append('materials[%s] = %s'%(string(tag),ref))
            continue
        if material.get('native_shader'):
            from .shader_library import emit as emit_native
            ref = emit_native(material,'/modo/native/%s'%index,native_index,lines,native_library)
            lines.append('materials[%s] = %s'%(string(tag),ref))
            continue
        material = absorption.surface(material)
        bindings = {}
        from .textures import EFFECT_ALIASES
        effects = {EFFECT_ALIASES.get(key,key) for key in material.get('textures', {})} | {
            EFFECT_ALIASES.get(layer['effect'], layer['effect']) for layer in (material.get('layers') or [])}
        glass = (material.get('transmission', 0) > 0 or material.get('presence', 1) < 1 or
                 'dissolve' in effects or any(k.startswith('tran') for k in effects))
        from .graph import bindings as graph_bindings
        moonshine = glass or material.get('dispersion_abbe',0)>0 or material.get('shader') == 'DwaBaseMaterial' or bool({'aniso','subsCol','subsAmt','normalCoat','coatBump','diffRough'} & effects) or material.get('subsurface_amount',0)>0 or material.get('diffuse_roughness',0)>0
        if moonshine:
            material = dict(material,shader='DwaBaseMaterial')
        bindings = graph_bindings(material, index, lines, glass and not moonshine)
        if moonshine:
            from .moonshine import emit
            emit(material, tag, index, bindings, lines)
            continue
        bindings.pop('layerMask',None)
        from .working_space import color as working_color,surface as working_surface
        material=dict(material)
        for key in ('color','emission','specular','transmission_color'):
            if key in material:material[key]=working_color(material[key])
        bindings=working_surface(bindings,'/modo/material/'+str(index),lines,{'diffuseColor','specularColor','emissiveColor','transmissionColor'})
        if glass:
            lines += ['materials[%s] = ModoGlassMaterial("/modo/material/%s") {' % (string(tag), index),
                      '  ["transmission"] = %s,' % number(material.get('transmission', 0)),
                      '  ["transmissionColor"] = %s,' % vector(material.get('transmission_color', [1, 1, 1]), 'Rgb'),
                      '  ["ior"] = %s,' % number(material.get('ior', 1.5)),
                      '  ["roughness"] = %s,' % number(material.get('roughness', 0)),
                      '  ["refractionRoughness"] = %s,' % number(material.get('refraction_roughness', 0)),
                      '  ["presence"] = %s,' % number(material.get('presence', 1)),
                      '  ["diffuseColor"] = %s,' % vector(material['color'], 'Rgb'),
                      '  ["emissiveColor"] = %s,' % vector(material.get('emission', [0, 0, 0]), 'Rgb')]
            for attribute, binding in bindings.items():
                lines.append('  [%s] = %s,' % (string(attribute), binding))
            lines.append('}')
            continue
        lines += ['materials[%s] = UsdPreviewSurface("/modo/material/%s") {' % (string(tag), index),
                  '  ["diffuseColor"] = %s,' % vector(material['color'], 'Rgb'),
                  '  ["roughness"] = %s,' % number(material.get('roughness', 0.4)),
                  '  ["metallic"] = %s,' % number(material.get('metallic', 0)),
                  '  ["emissiveColor"] = %s,' % vector(material.get('emission', [0, 0, 0]), 'Rgb'),
                  '  ["ior"] = %s,' % number(material.get('ior', 1.5)),
                  '  ["opacity"] = %s,' % number(material.get('opacity', 1)),
                  '  ["clearcoat"] = %s,' % number(material.get('clearcoat', 0)),
                  '  ["clearcoatRoughness"] = %s,' % number(material.get('clearcoat_roughness', .01))]
        if 'specular' in material and not material.get('metallic', 0):
            lines += ['  ["useSpecularWorkflow"] = 1,',
                      '  ["specularColor"] = %s,' % vector(material['specular'], 'Rgb')]
        for attribute, binding in bindings.items():
            lines.append('  [%s] = %s,' % (string(attribute), binding))
        lines.append('}')
    fold()
    if noted and noted[1]:shader_displacement[noted[0]] = noted[1][-1]
    graph_module.DISPLACEMENT = None
    displacement_tags=set()
    lines.append('local displacements = {}')
    for tag,material in sorted(materials.items()):
        index=number_of[tag]
        native_index[0]=1000000000+index*NATIVE_SPAN+NATIVE_SPAN//2
        # The topmost explicit displacement assignment wins across material layers.
        source=next((m for m in reversed(material.get('material_stack',[material])) if m.get('node_graph',{} ) and m['node_graph'].get('displacement')),None)
        if source:
            from .nodes import emit as emit_graph
            ref=emit_graph(source,'/modo/displacement/%d'%index,native_index,lines,native_library,output='displacement')
            lines.append('displacements[%s] = %s'%(string(tag),ref));displacement_tags.add(tag)
        elif shader_displacement.get(tag) and shader_displacement[tag][1] and not graph_module.zero_height(shader_displacement[tag][0], lines):
            # Displacement layers in the Shader Tree: the surface moved along its normal by their height times the
            # material's Displacement Distance, as Modo moves it.
            raised,distance=shader_displacement[tag]
            lines += ['displacements[%s] = NormalDisplacement("/modo/displacement/shader/%d") {' % (string(tag), index),
                      '  ["height"] = %s,' % raised, '  ["height_multiplier"] = %s,' % number(distance), '}']
            displacement_tags.add(tag)
    lines.append('local volumes = {}')
    written = len(lines)
    for tag,material in sorted(media.items()):
        index=number_of[tag]
        if material is not None:
            if material.get('stack_medium'):
                from .material_groups import merged
                from .graph import bindings as volume_bindings
                attenuation=volume_bindings(merged(material['stack_medium']),900000000+index,lines,absorption=True)['transmissionColor']
            else:
                distance = material['absorption_distance']
                from .working_space import color as working_color
                sigma = [-math.log(max(1e-6,min(1,float(c))))/distance for c in working_color(material.get('transmission_color',[1,1,1]))]
                attenuation = vector(sigma,'Rgb')
                color_layers = absorption.color_layers(material)
                color_maps = {k:v for k,v in material.get('textures',{}).items() if textures.EFFECT_ALIASES.get(k,k)=='tranCol'}
                if any(absorption.effect(v)=='tranCol' for v in color_layers) or color_maps:
                    from .graph import bindings as volume_bindings
                    mapped = volume_bindings(dict(material,layers=color_layers if 'layers' in material else None,textures=color_maps),900000000+index,lines)
                    from .working_space import expression as working_expression
                    mapped['transmissionColor']=working_expression(mapped['transmissionColor'],'/modo/absorption/working/'+str(index),lines)
                    name = '/modo/absorption/map/%d'%index
                    lines += ['ModoTextureMap(%s) { ["mode"] = 4, ["foreground"] = %s, ["distance"] = %s }' %
                              (string(name),mapped['transmissionColor'],number(distance))]
                    attenuation = 'bind(ModoTextureMap(%s), Rgb(1,1,1))'%string(name)
            lines += ['volumes[%s] = BaseVolume(%s) {' % (string(tag),string('/modo/absorption/%d'%index)),
                      '  ["diffuse_color"] = Rgb(0,0,0),',
                      '  ["attenuation_color"] = %s,' % attenuation,
                      '  ["attenuation_intensity"] = 1,', '  ["attenuation_factor"] = 1,',
                      '  ["match_diffuse"] = false,', '  ["invert_attenuation_color"] = false,', '}']
    # (A solid that stops light alike all through is then written so, and MoonRay need not march through it.)
    lines[written:] = constant_maps.folded(lines[written:])
    # A material filled with a MoonRay volume item: that item's shader, over any absorption of Modo's; a material that is
    # the volume alone has no surface, as MoonRay renders a mesh given a volume and no material.
    entity_list = entities.checked(scene)
    for tag, material in sorted(materials.items()):
        name, only = material_volume(material)
        if name:
            lines.append('volumes[%s] = %s' % (string(tag), entities.reference(entity_list, name, 'VOLUME', material.get('name') or tag)))
            if only:
                lines.append('materials[%s] = nil' % string(tag))
    lines += ['local objectShadowReceiverSets = {}', 'local materialShadowReceiverSets = {}',
              'local function assign(g, part, tag, owner)',
              '  local a = {g, part}',
              # A material that is a volume alone has no surface, and so none here.
              '  if materials[tag] then table.insert(a, materials[tag]) end',
              '  table.insert(a, objectLightSets[owner] or materialLightSets[tag] or (nativeLightSets[owner] and nativeLightSets[owner][tag]) or lightSet)',
              '  if objectLightFilterSets[owner] or materialLightFilterSets[tag] then table.insert(a, objectLightFilterSets[owner] or materialLightFilterSets[tag]) end',
              '  if objectShadowSets[owner] or materialShadowSets[tag] then table.insert(a, objectShadowSets[owner] or materialShadowSets[tag]) end',
              '  if objectShadowReceiverSets[owner] or materialShadowReceiverSets[tag] then table.insert(a, objectShadowReceiverSets[owner] or materialShadowReceiverSets[tag]) end',
              '  if displacements[tag] then table.insert(a, displacements[tag]) end',
              '  if volumes[tag] then table.insert(a, volumes[tag]) end',
              '  table.insert(assignments, a)', 'end']
    from . import geometry
    render_meshes = apart(render_meshes, {tag for tag, medium in media.items() if medium is not None})
    # Modo's Double Sided, per material (single_sided): a mesh wearing both kinds is written as pieces, the Double Sided
    # materials' faces each a piece of their own, the rest single-sided.
    followed = sidedness_followed(scene)
    doubles = {tag for tag, material in (scene.get('materials') or {}).items() if double_sided(material)}
    def mixed(mesh):
        if not followed:
            return False
        tags = face_tags.worn(mesh) if mesh.get('face_materials') else frozenset()
        return bool(tags & doubles) and bool(tags - doubles)
    render_meshes = [piece for mesh in render_meshes for piece in (apart([mesh], doubles) if mixed(mesh) else [mesh])]
    from . import reference_points
    resting = reference_points.tags(scene.get('materials'))
    if resting:
        facing = reference_points.facing(scene.get('materials'))
        turned = lambda mesh: reference_points.with_rest_normals(mesh) if (face_tags.worn(mesh) | {mesh.get('material', '')}) & facing else mesh
        render_meshes = [turned(reference_points.with_rest(mesh)) if reference_points.on(mesh, resting, scene['materials']) else mesh for mesh in render_meshes]
    # The number each is written by.
    mesh_numbers = text_numbers.of_meshes(scene, render_meshes)
    # The objects an object casts no shadow onto, as MoonRay's shadow receiver set: the meshes of those objects, which
    # are known by their numbers among the meshes about to be written.
    receiver_records = [('object', identity, settings) for identity, settings in sorted(scene.get('production', {}).get('objects', {}).items())]
    receiver_records += [('material', tag, value.get('rdl_layer_links', {})) for tag, value in sorted(scene.get('materials', {}).items())]
    for prefix, identity, settings in receiver_records:
        spared = set(settings.get('shadow_receivers') or [])
        if not spared:
            continue
        found = [place for place, held in zip(mesh_numbers, render_meshes) if held.get('faces') and 'instances' not in held
                 and (held.get('source_item') or str(held.get('identity', '')).split('|')[0]) in spared]
        receivers = ['RdlMeshGeometry("/modo/mesh/%d")' % place for place in found]
        receivers += entities.shadow_receiver_references(scene, spared)
        if receivers:
            lines.append('%sShadowReceiverSets[%s] = ShadowReceiverSet(%s) { ["geometries"] = %s }' % (prefix, string(identity), string('/modo/shadowReceivers/' + ('material/' if prefix == 'material' else '') + identity),
                                                                                    array(receivers)))
    # The objects that join in a material's subsurface light, as MoonRay's trace set on the material: by default only
    # the surface wearing the material does, which leaves a seam where two objects of one body meet.
    from .shader_library import catalog as shader_catalog
    for tag, material in sorted((scene.get('materials') or {}).items()):
        joined = set(material.get('sss_trace_set') or []) if isinstance(material, dict) else set()
        if not joined or 'sss_trace_set' not in shader_catalog().get(material.get('native_shader') or '', {}).get('attributes', {}):
            continue
        found = [place for place, held in zip(mesh_numbers, render_meshes) if held.get('faces') and 'instances' not in held
                 and (held.get('source_item') or str(held.get('identity', '')).split('|')[0]) in joined]
        if found:
            lines.append('materials[%s] { ["sss_trace_set"] = TraceSet(%s)(%s) }' % (string(tag), string('/modo/traceSet/' + tag),
                         array('{RdlMeshGeometry("/modo/mesh/%d"), ""}' % place for place in found)))
    # Shadow catchers (backplate.py, Make as Shadow Catcher): the material a catcher wears says so, for MoonRay's integrator
    # (tools/port_shadow_catcher.py). Only to a MoonRay that knows the attributes: one that does not refuses the scene.
    from .native import shadow_catcher_runtime
    catching = sorted((tag, material['shadow_catcher']) for tag, material in materials.items()
                      if isinstance(material, dict) and material.get('shadow_catcher'))
    if catching and shadow_catcher_runtime():
        for tag, held in catching:
            lines.append('if materials[%s] then materials[%s] { ["modo_shadow_catcher"] = true, ["modo_shadow_strength"] = %s, '
                         '["modo_shadow_matte"] = %s } end' % (string(tag), string(tag), number(float(held.get('strength', 1.0))),
                                                              'true' if held.get('matte') else 'false'))
    # Overlapping dielectrics (dielectrics.py): MoonRay's priority on the materials of objects given one.
    from .dielectrics import rdla_lines as dielectric_lines
    lines += dielectric_lines(materials, string, scene.get('render_settings'))
    # MoonRay's limit to geometry resolution, which it leaves to whatever makes the geometry: here, the plugin, for the
    # resolution it tessellates subdivision surfaces and displacement at.
    held_render = options.render_values(scene.get('render_settings', {}))
    resolution_cap = held_render['max_geometry_resolution'] if held_render['enable_max_geometry_resolution'] else None
    # A realtime preview's cut of each mesh (moonlightipr_detail): subdivided and displaced ones tessellated by MoonRay to
    # the pixels it says, dense ones made lighter (simplify.py).
    cuts, lighter = {}, {}
    if detail:
        from . import ahead, moonlightipr_detail, simplify
        global LAST_REFINABLE
        # Instanced meshes cut where they are seas alone (moonlightipr_detail.plan, ocean.wears_ocean).
        from .ocean import ocean_tags as _sea_tags, wears_ocean as _wears_ocean
        _seas = _sea_tags(scene.get('materials'))
        # Each mesh's size, and each dense one made lighter, a few at a time (ahead.each): one after another they were most of a
        # car's writing, whose 213 meshes were cut the same as last time (3.4 s of 5.6).
        ahead.each(moonlightipr_detail.extent, [held for held in render_meshes if held.get('faces') and held.get('vertices') and 'instances' not in held])
        cuts, LAST_REFINABLE = moonlightipr_detail.plan(render_meshes, scene.get('dicing_camera') or scene['camera'], width, detail,
            lambda held: bool((face_tags.worn(held) | {held.get('material', '')}) & displacement_tags),
            lambda held: _wears_ocean(held, scene.get('materials'), _seas))
        dense = [held for held in render_meshes if (cuts.get(id(held)) or {}).get('simplify')]
        made = ahead.each(lambda held: simplify.polygon_mesh(held, cuts[id(held)]['simplify']['triangles'], cuts[id(held)]['simplify']['error']), dense)
        lighter = {id(held): found for held, found in zip(dense, made) if found is not None}
    # The seas' materials (ocean.ocean_tags): an instanced sea's reference is diced for its nearest placement
    # (instanced_resolution); any other instancer as before, at its level's.
    from .ocean import ocean_tags, wears_ocean, OCEAN_TRIANGLES
    sea_tags = ocean_tags(scene.get('materials'))
    # Displaced meshes cut by the screen at Modo's Displacement Rate (Follow Modo, or a fixed dicing camera), as Modo cuts
    # them: as finely as their shared budget allows (displacement_budget.shared_resolution), never coarser than their
    # level's; within Modo's Minimum Edge Length, the shortest edge it splits to. At the level's 8 alone a 10 m ground of
    # one polygon came out flat where Modo's was rough (tools/probe_cl_displaced_plane.py). Uniform keeps the level's.
    from . import displacement_budget
    min_edge = float(scene.get('displacement_min_edge') or 0.0)
    shared_resolution = displacement_budget.shared_resolution(
        render_meshes, lambda held: bool((face_tags.worn(held) | {held.get('material', '')}) & displacement_tags),
        lambda held: wears_ocean(held, scene.get('materials'), sea_tags)) if held_render['displacement_tessellation'] else None
    by_view = False  # a mesh diced by the screen (LAST_CUT_BY_VIEW)
    # (Here and not in the loop: an import within a function goes through PySide's hook in Modo, and a setting is looked up. Asked for each
    # mesh, they were a sixth of a car's writing.)
    from . import native, polygons
    from .coordinates import aliased, PRIMARY_UV
    from .rows import repaired_normals
    from .serialization import small
    ears = native.ngon_ears()
    for index, mesh in zip(mesh_numbers, render_meshes):
        cut = cuts.get(id(mesh))
        mesh = lighter.get(id(mesh), mesh)
        if cut and mesh.get('subdivision') and not mesh.get('adaptive_error') and 'instances' not in mesh:
            mesh = dict(mesh, adaptive_error=cut['pixels'])
        elif mesh.get('subdivision') and not mesh.get('adaptive_error') and 'instances' not in mesh and held_render['displacement_tessellation']:
            # A subdivision surface with no screen error of its own follows the scene's Displacement Tessellation too:
            # Modo's Displacement Rate (or the Adaptive Error Override), as for a displaced polygon mesh.
            mesh = dict(mesh, adaptive_error=held_render['displacement_adaptive_error'] or float(scene.get('displacement_rate', 1.0)))
        if not mesh.get('subdivision') and mesh.get('faces'):
            # N-gons cut here, as MoonLightIPR cuts them (polygons.cut_mesh), with "N-gons triangulated cleanly" on:
            # MoonRay is handed the same triangles. A subdivision surface keeps its n-gons, which its limit surface needs.
            if ears:
                polygons.follow(True)
                mesh = polygons.cut_mesh(mesh)
        vertices = mesh['vertices']
        faces = mesh['faces']
        if not faces:
            continue
        def checked(faces=faces, vertices=vertices, mesh=mesh):
            # All the corners at once where they are all whole numbers within the points: the usual case. Otherwise
            # face by face, which says which mesh is wrong. Faces as Modo handed them over (rows.Faces) are whole
            # numbers by their kind, their corners and counts looked over as they came.
            held = rows.corners(faces)
            if held is not None:
                # Through the adapter (MR_least, MR_most), the corners read unsigned so one pass looks at both ends: a
                # car's meshes looked over by Python's min and max took nearly two seconds of a Rhizome export.
                uniform = getattr(faces, 'uniform', 0)
                counts = rows.counts(faces)
                furthest = rows.reach(held)
                if (uniform or (rows.least(counts) if len(counts) else 3)) >= 3 and (not len(held) or (
                        furthest < len(vertices) if furthest is not None else min(held) >= 0 and max(held) < len(vertices))):
                    return ''
            if min(map(len, faces)) >= 3:
                corners = list(chain.from_iterable(faces))
                if set(map(type, corners)) == {int} and min(corners) >= 0 and max(corners) < len(vertices):
                    return ''
            for face in faces:
                if len(face) < 3 or any(type(v) is not int or v < 0 or v >= len(vertices) for v in face):
                    raise ValueError('Invalid face in ' + mesh['name'])
            return ''
        # Looked over once for as long as the mesh's lists stay the same ones, as their text is written once.
        small('checked:%d' % len(vertices), faces, checked)
        tag = mesh.get('material', '')
        if tag not in materials:
            tag = ''
        face_materials = mesh.get('face_materials')
        parts = {}
        if face_materials is not None:
            if len(face_materials) != len(faces):
                raise ValueError('Face materials must match the face count')
            parts = _parts_of(face_materials, materials)
        subdivision = bool(mesh.get('subdivision', False))
        displaced=bool(({tag}|set(parts)) & displacement_tags)
        if displaced and not mesh.get('subdivision'):
            settings=options.object_values(mesh.get('geometry_settings',{}))
            # The object's own screen error; else, as the scene's Displacement Tessellation says, Modo's Displacement Rate
            # (or the Adaptive Error Override) or none (uniform). An instancer's reference is tessellated once for all its
            # instances, so it stays uniform.
            if settings['adaptive_error']:error=settings['adaptive_error']
            elif cut and 'instances' not in mesh:
                # Realtime: the cut's target on screen, not the cut's pixels after its triangle budget. That budget
                # counts a displaced mesh split evenly all over (MoonLightIPR's way); MoonRay dices by the screen, finely
                # only where the mesh is near, and a large sea came out at 18 pixels where a render dices at 1, its waves
                # flattened. Once the preview is left alone (fine), as the render; while it moves (coarse), at most 2.
                from .moonlightipr_detail import COARSE_PIXELS
                rendered=held_render['displacement_adaptive_error'] or float(scene.get('displacement_rate',1.0))
                error=min(cut['pixels'],COARSE_PIXELS if detail=='coarse' else rendered)
            elif 'instances' in mesh or held_render['displacement_tessellation']==0:error=0.0
            else:error=held_render['displacement_adaptive_error'] or float(scene.get('displacement_rate',1.0))
            mesh=dict(mesh,adaptive_error=error)
        level = mesh.get('subdivision_level', 3)
        if type(level) is not int or not 1 <= level <= 5:
            raise ValueError('Subdivision level must be an integer between 1 and 5')
        if mesh.get('ocean_resolution') and displaced and mesh.get('adaptive_error') and 'mesh_resolution' not in mesh:
            # An ocean diced by the screen, a little finer than the level's 8 (ocean.spaced, ocean_resolution): its waves
            # too short for it reach MoonRay as a normal map (nodes.split_ocean).
            mesh = dict(mesh, mesh_resolution=mesh['ocean_resolution'])
            if scene.get('_dicing_held') and 'instances' not in mesh and wears_ocean(mesh, scene.get('materials'), sea_tags) \
                    and len(faces) * mesh['ocean_resolution'] ** 2 * 2 <= OCEAN_TRIANGLES and (subdivision or quads_alone(faces)):
                # Realtime's sea (wears_ocean, from a dicing camera held through its moves): diced evenly at that
                # resolution, within the seas' budget. Diced by the screen, it was tessellated anew each time realtime took
                # a new dicing camera at rest (moonlightipr_detail.rested); evenly, it is the same from every view, and
                # shaped once while realtime follows the scene. As fine as the screen's dicing comes near the camera,
                # where it stops at that resolution. Renders dice it by the screen as before. A polygon mesh with triangles
                # among its quads stays diced by the screen (quads_alone).
                mesh = dict(mesh, adaptive_error=0.0)
        if displaced and mesh.get('instances') and not mesh.get('adaptive_error') and 'mesh_resolution' not in mesh \
                and wears_ocean(mesh, scene.get('materials'), sea_tags):
            # An instanced sea's reference is diced once, evenly, for all its placements (no screen error): as finely as
            # its nearest placement needs at the scene's displacement rate, within a budget of triangles. At the
            # level's 8 a tester's sea of sixteen instanced 27 m planes was split 0.2 m apart and its waves flattened.
            # Only a sea: given to every displaced instancer, a tester's floor of 17 placed tiles came out at 256, past
            # the 64 XPU2 takes, and the whole scene went to MoonRay XPU.
            mesh = dict(mesh, mesh_resolution=instanced_resolution(mesh, scene, width, 2 ** level, detail,
                        held_render['displacement_adaptive_error'] or float(scene.get('displacement_rate', 1.0))))
        if (subdivision or displaced) and not wears_ocean(mesh, scene.get('materials'), sea_tags):
            # The most MoonRay may cut it to: cut by the screen, as finely as the shared budget allows (a moving realtime
            # preview at most the coarse splits) and never finer than Modo's Minimum Edge Length lets its edges be
            # split; any mesh it tessellates never past DISPLACED_TRIANGLES at the most it can make. Seas keep their
            # own budget (ocean.py).
            held = mesh.get('mesh_resolution', 2 ** level)
            if displaced and mesh.get('adaptive_error') and 'instances' not in mesh and 'mesh_resolution' not in mesh:
                shared = shared_resolution
                if shared and detail == 'coarse':
                    shared = min(shared, INSTANCED_COARSE_SPLITS)
                fitted = displacement_budget.adaptive_resolution(mesh, held, shared, min_edge)
            else:
                fitted = displacement_budget.resolution(held, mesh)
            if fitted != held:
                mesh = dict(mesh, mesh_resolution=fitted)
        if displaced and not subdivision and scene.get('displacement_smooth', True) and mesh.get('smooth', True) \
                and not wears_ocean(mesh, scene.get('materials'), sea_tags):
            # Modo's Smooth Positions (on by default): a displaced polygon cage cut onto a smooth surface, not its flat
            # faces. MoonRay has no such setting: it is handed the cage split onto that surface, and cuts it as many
            # times less finely (smooth_positions). Cut from its flat faces, a 16-sided column came out faceted, with dark
            # ticks along its edges, where Modo's is round.
            from . import smooth_positions
            held = mesh.get('mesh_resolution', 2 ** level)
            split = smooth_positions.splits(mesh, min(held, resolution_cap or held))
            if split > 1:
                mesh = dict(smooth_positions.refine(mesh, split), mesh_resolution=smooth_positions.resolution(held, split))
                vertices, faces = mesh['vertices'], mesh['faces']
                face_materials = mesh.get('face_materials')
                if face_materials is not None:
                    parts = _parts_of(face_materials, materials)
        user_data = cryptomatte.userdata_set(mesh,lines,scene) if crypto else []
        named_uvs=dict(mesh.get('uv_sets',{}))
        if named_uvs:
            if not mesh.get('uvs'):
                from .coordinates import fallback_uvs
                mesh=dict(mesh,uvs=fallback_uvs(faces))
            # A set that is the mesh's own UVs is read from modo_primary_uv (coordinates.aliased_keys): written once.
            left_out=aliased()
            named_uvs={key:values for key,values in named_uvs.items() if key not in left_out}
            named_uvs[PRIMARY_UV]=mesh['uvs']
        for uv_index, (uv_name, values) in enumerate(sorted(named_uvs.items())):
            if len(values) != rows.corner_count(faces):
                raise ValueError('Named UV set must match polygon corners: '+uv_name)
            name = '/modo/mesh/%d/uv/%d' % (index,uv_index)
            lines += ['UserData(%s) {' % string(name),
                      '  ["vec2f_key"] = %s,' % string(uv_name),
                      '  ["rate"] = 6,',
                      *_heavy_line(name, 'vec2f_values_0', 'vec2', values, lambda: vector_array(values, 'Vec2'), 'UserData', '  '),
                      '}']
            user_data.append('UserData(%s)' % string(name))
        # The mesh's weight and colour maps (vertex_maps), for its materials to read by their names: MoonRay's rate 4
        # for a value at each point, 6 for one at each corner of each face.
        for source, rate, count in (('point_attributes', 4, len(vertices)), ('corner_attributes', 6, rows.corner_count(faces))):
            for map_index, (map_name, held) in enumerate(sorted((mesh.get(source) or {}).items())):
                values = held['values']
                if len(values) != count:
                    raise ValueError('Vertex map %s of %s does not match its %s' % (map_name, mesh['name'], 'points' if rate == 4 else 'polygon corners'))
                # A colour, a vector (a colour map holding one: vertex_maps.as_vectors), or a number.
                word = {'color': 'color', 'vec2': 'vec2f', 'vec3': 'vec3f', 'string': 'string'}.get(held['kind'], 'float')
                written = lambda values=values, word=word: (vector_array(values, 'Rgb') if word == 'color' else vector_array(values, 'Vec2') if word == 'vec2f'
                           else vector_array(values, 'Vec3') if word == 'vec3f' else array(string(str(v[0])) for v in values) if word == 'string'
                           else array(number(v[0]) for v in values))
                name = '/modo/mesh/%d/map/%s/%d' % (index, source, map_index)
                kind = {'color': 'rgb', 'vec2f': 'vec2', 'vec3f': 'vec3', 'string': 'string'}.get(word, 'float')
                lines += ['UserData(%s) {' % string(name), '  [%s] = %s,' % (string(word + '_key'), string(map_name)),
                          # MoonRay's words are string_values, without the _0 the numbers have.
                          '  ["rate"] = %d,' % rate,
                          *_heavy_line(name, word + ('_values' if word == 'string' else '_values_0'), kind, values, written, 'UserData', '  '),
                          '}']
                user_data.append('UserData(%s)' % string(name))
        instance_values = []
        if mesh.get('instance_attributes') and len(mesh['instance_attributes']) == len(mesh.get('instances') or []):
            # One value for each instance, on the instancer.
            instance_values = primitive_attributes.emit('/modo/instances/%s/attribute' % index, mesh['instance_attributes'], lines)
        elif mesh.get('attributes') and 'instances' not in mesh:
            user_data += primitive_attributes.emit('/modo/mesh/%s/attribute' % index, [mesh['attributes']], lines)
        if (subdivision or displaced) and mesh.get('adaptive_error'):
            by_view = True
        lines += ['do', '  local geometry = RdlMeshGeometry("/modo/mesh/%s") {' % index,
                  # A Render Boolean's cut face: its lists may change from one scene to the next (scene_delta.CUT_FACE).
                  *(['    ' + CUT_FACE] if mesh.get('boolean_face') else []),
                  '    ["node_xform"] = %s,' % node_matrix(mesh),
                  # Turning while the shutter is open (a wheel): its points follow the arc, not the straight line between
                  # the shutter's ends (turns_in_shutter), at the camera's Rotation Motion Keys (camera_motion).
                  *rotation_lines(mesh, scene),
                  *_heavy_line('/modo/mesh/%s' % index, 'vertex_list_0', 'vec3', vertices, lambda: vector_array(vertices)),
                  *_heavy_line('/modo/mesh/%s' % index, 'vertices_by_index', 'indices', faces, lambda: mesh_array(faces)),
                  *_heavy_line('/modo/mesh/%s' % index, 'face_vertex_count', 'counts', faces, lambda: mesh_array(faces, True)),
                  '    ["is_subd"] = %s,' % ('true' if subdivision else 'false'),
                  *(['    ["mesh_resolution"] = %d,' % min(mesh.get('mesh_resolution',2 ** level), resolution_cap or 2 ** 31)] if subdivision or displaced else []),
                  *(['    ["adaptive_error"] = %s,' % number(mesh['adaptive_error'])] if (subdivision or displaced) and 'adaptive_error' in mesh else []),
                  '    ["smooth_normal"] = %s,' % ('true' if mesh.get('smooth', True) else 'false'),
                  # Modo's Double Sided off (single_sided): its back faces unseen by the camera (tools/port_sidedness.py).
                  *(['    ["side_type"] = 1,'] if followed and single_sided(mesh, scene.get('materials') or {}) else [])]
        if 'vertices_close' in mesh:
            if len(mesh['vertices_close']) != len(vertices):
                raise ValueError('Motion samples must have equal vertex counts')
            lines += _heavy_line('/modo/mesh/%s' % index, 'vertex_list_1', 'vec3', mesh['vertices_close'],
                                 lambda: vector_array(mesh['vertices_close']))
        if user_data:
            lines.append('    ["primitive_attributes"] = %s,' % array(user_data))
        creases = mesh.get('creases', [])
        if creases:
            if not subdivision:
                raise ValueError('Creases require subdivision geometry')
            for a,b,sharpness in creases:
                if type(a) is not int or type(b) is not int or a == b or min(a,b)<0 or max(a,b)>=len(vertices) or sharpness<0:
                    raise ValueError('Invalid subdivision crease')
            lines += ['    ["subd_crease_indices"] = %s,' % array(str(v) for edge in creases for v in edge[:2]),
                      '    ["subd_crease_sharpnesses"] = %s,' % array(number(edge[2]) for edge in creases)]
        corners = mesh.get('corners', []) if subdivision else []
        if corners:
            # Points made sharp: Modo's subdivision weight on a point, as MoonRay's corner sharpness.
            if any(type(a) is not int or not 0 <= a < len(vertices) or sharpness < 0 for a, sharpness in corners):
                raise ValueError('Invalid subdivision corner')
            lines += ['    ["subd_corner_indices"] = %s,' % array(str(a) for a, _ in corners),
                      '    ["subd_corner_sharpnesses"] = %s,' % array(number(sharpness) for _, sharpness in corners)]
        emitting = scene.get('production',{}).get('objects',{}).get(lighting.owner(mesh),{})
        if emitting.get('mesh_light') and not lighting.mesh_camera(emitting)[1]:
            # A mesh light is the light itself, which lies exactly on the mesh, and other surfaces see it in their
            # reflections whether the camera sees it or not: were the mesh seen too, each ray would find one or the
            # other by chance, and the light would come out blotched with the mesh's own grey. So the mesh is seen by
            # nothing, and still casts its shadow in other lights; the camera sees the light or, hidden, nothing.
            mesh = dict(mesh, visibility=[False, False, False, False, False, (mesh.get('visibility') or [True] * 6)[5]])
        if 'visibility' in mesh:
            lines += visibility_lines(mesh['visibility'])
        # How far from this object's surface its shadow and other rays start (Light Links, Emitters and Volumes);
        # 0 leaves MoonRay's own.
        for key in ('shadow_ray_epsilon', 'ray_epsilon'):
            offset = float(emitting.get(key) or 0)
            if offset > 0:
                lines.append('    [%s] = %s,' % (string(key), number(offset)))
        for source, attribute, kind in [('uvs', 'uv_list', 'Vec2'), ('normals', 'normal_list', 'Vec3')]:
            values = mesh.get(source, [])
            if source == 'normals' and (subdivision or not mesh.get('smooth', True)):
                # A displaced flat-shaded polygon mesh: each polygon's own normal at its corners, so that every edge of
                # it stays hard once displaced (the Source Override native.displaced_hard_edges; MoonRay drops a
                # displaced mesh's normals for its shading either way, so nothing else changes).
                if subdivision or not displaced or not _hard_edges():
                    continue
                values = polygon_normals(vertices, faces)
            if values and source == 'normals':
                # No normal of no length, and none not a number, whichever way the mesh's normals were made (rows).
                values = repaired_normals(values, faces, vertices)
            if values:
                if len(values) != rows.corner_count(faces):
                    raise ValueError('Face-varying %s must match the corner count' % source)
                lines += _heavy_line('/modo/mesh/%s' % index, attribute, kind.lower(), values,
                                     lambda: vector_array(values, kind))
        if parts:
            lines += ['    ["part_list"] = %s,' % array(string('part%d' % i) for i in range(len(parts))),
                      '    ["part_face_count_list"] = %s,' % array(str(len(v)) for v in parts.values()),
                      *_heavy_line('/modo/mesh/%s' % index, 'part_face_indices', 'part_faces', parts,
                                   lambda: array(str(f) for v in parts.values() for f in v))]
        lines += ['  }']
        if scene.get('production',{}).get('objects',{}).get(lighting.owner(mesh),{}).get('mesh_light'):
            # MoonRay refuses a MeshLight whose geometry is also in the layer, so the light gets its own copy.
            # Its own lists, written out: a copy of the mesh's lines would hold only pointers to the mesh's entries in
            # the binary file (rdlb), which name the mesh, and leave the light without points. And its faces as
            # triangles: MoonRay reads a mesh light's corners in steps of one size (lighting.light_triangles).
            # (Without the faces left out of the render: a light has no part of its geometry that does not shine.)
            left_out=face_tags.gone(mesh)
            shape=[face for face,out in zip(faces,left_out) if not out] if left_out is not None else faces
            if not subdivision:shape=lighting.light_triangles(vertices,shape)
            copied=['    ["node_xform"] = %s,' % node_matrix(mesh),'    ["vertex_list_0"] = %s,' % vector_array(vertices),
                    *(['    ["vertex_list_1"] = %s,' % vector_array(mesh['vertices_close'])] if 'vertices_close' in mesh else []),
                    '    ["vertices_by_index"] = %s,' % array(str(int(i)) for face in shape for i in face),
                    '    ["face_vertex_count"] = %s,' % array(str(len(face)) for face in shape),
                    '    ["is_subd"] = %s,' % ('true' if subdivision else 'false'),
                    *(['    ["mesh_resolution"] = %d,' % min(mesh.get('mesh_resolution',2 ** level), resolution_cap or 2 ** 31)] if subdivision else []),
                    '  }']
            lines += ['  RdlMeshGeometry("/modo/meshLight/geometry/%s") {' % index]+copied
        # The mesh and the material tags it wears, for the textures' density on screen (texture_density).
        placed.append((mesh, set(parts) - {face_tags.HIDDEN} if parts else {tag}))
        if parts:
            for part_index, face_tag in enumerate(parts):
                if face_tag == face_tags.HIDDEN:
                    continue    # a part no material is given: the renderers leave its faces out
                lines.append('  assign(geometry, %s, %s, %s)' %
                             (string('part%d' % part_index), string(face_tag),string(lighting.owner(mesh))))
        else:
            lines.append('  assign(geometry, "", %s, %s)' % (string(tag),string(lighting.owner(mesh))))
        if mesh.get('matrix_steps') and 'instances' not in mesh:
            # Where the shutter's ends do not tell its way, its moments between them, for XPU2 (motion_steps).
            from . import motion_steps
            lines += motion_steps.lines('/modo/mesh/%s' % index, [], [mesh['matrix_steps']])
        if mesh.get('instance_transform_motion') and mesh.get('instances'):
            from .instance_motion import emit as emit_instance_motion
            emit_instance_motion(mesh,index,tag,scene,crypto,lines)
        elif 'instances' in mesh:
            if mesh['instances']:
                instance_crypto=cryptomatte.instance_userdata(mesh,lines,scene) if crypto else None
                lines += ['  local instances = RdlInstancerGeometry("/modo/instances/%s") {' % index,
                          *(['    ["primitive_attributes"] = {%s},'%', '.join(([instance_crypto] if instance_crypto else [])+instance_values)] if instance_crypto or instance_values else []),
                          '    ["method"] = 2,',
                          '    ["references"] = {geometry},',
                          '    ["use_reference_xforms"] = false,',
                          '    ["use_reference_attributes"] = true,',
                          # Kept by the list itself (serialization.array): a replicator's 133814 placements were written
                          # anew at every realtime camera move, 2 s of each in a tester's jellies (2026-12-08).
                          '    ["xform_list"] = %s,' % _kept('instance_xforms', mesh['instances'], lambda: array(matrix(m) for m in mesh['instances'])),
                          *(['    ["velocities"] = %s,'%array(vector(v) for v in mesh['instance_velocities']),
                             '    ["evaluation_frame"] = %s,'%number(mesh['instance_evaluation_frame'])] if 'instance_velocities' in mesh else []),
                          '  }', '  table.insert(geometries, instances)',
                          '  assign(instances, "", %s, %s)' % (string(tag),string(lighting.owner(mesh)))]
                if mesh.get('instances_steps'):
                    from . import motion_steps
                    lines += motion_steps.lines('/modo/instances/%s' % index, *motion_steps.of_copies(mesh['instances_steps']))
        else:
            lines.append('  table.insert(geometries, geometry)')
        lines.append('end')
    if scene.get('_dicing_held'):
        global LAST_CUT_BY_VIEW
        LAST_CUT_BY_VIEW = by_view
    from .extra_geometry import emit as emit_extra
    emit_extra(scene,materials,lines,crypto)
    entities.emit_geometry(scene,materials,lines,crypto)
    boolean_names = None
    if scene.get('render_booleans'):
        # Render Boolean items (render_booleans.py): which meshes each cuts and their cut faces, by their names here (a
        # mesh may be split into several, each its own name).
        from . import render_booleans
        boolean_names = {}
        for place, mesh in zip(mesh_numbers, render_meshes):
            identity = str(mesh.get('identity', ''))
            for key in {identity, identity.split('|')[0]}:
                boolean_names.setdefault(key, []).append('/modo/mesh/%d' % place)
        render_booleans.emit(scene, boolean_names, lines)
    # Rounded edges (round_edges.py): the rounding meshes' sharp edges, by their names here.
    from . import round_edges
    round_names = {}
    for place, mesh in zip(mesh_numbers, render_meshes):
        identity = str(mesh.get('identity', ''))
        for key in {identity, identity.split('|')[0]}:
            round_names.setdefault(key, []).append('/modo/mesh/%d' % place)
    round_edges.emit(scene, round_names, lines)
    lines += ['GeometrySet("/modo/geometrySet")(geometries)',
              'local layer = Layer("/modo/layer")(assignments)', 'SceneVariables {',
              '  ["camera"] = camera,', '  ["layer"] = layer,', *(['  ["dicing_camera"] = %s,' % dicing] if dicing else []),
              '  ["scene_scale"] = 1,',
              '  ["fps"] = %s,'%number(scene.get('fps',24)),
              # The frame, which MoonRay (and XPU2, a whole number) draws each frame's noise from unless Same Noise Every
              # Frame is on: unwritten, every frame was frame 0, the same noise all through an animation (the animation
              # soak, 2026-11-30).
              *(['  ["frame"] = %d,' % max(0, int(round(float(scene['frame']))))] if scene.get('frame') is not None else []),
              '  ["texture_cache_size"] = %d,'%max(64,min(131072,int(scene.get('asset_settings',{}).get('texture_cache_mb',4000)))),
              '  ["image_width"] = %d,' % int(width), '  ["image_height"] = %d,' % int(height),
              *overscan_lines(scene, width, height, output_file),
              '  ["pixel_samples"] = %d,' % int(samples),
              '  ["enable_motion_blur"] = %s,' % ('true' if scene.get('motion_steps') else 'false'),
              '  ["motion_steps"] = %s,' % array(number(v) for v in scene.get('motion_steps',[-.25,.25])),
              '  ["enable_dof"] = %s,' % ('true' if dof else 'false'),
              # Renderer already writes into its private temp folder and atomically
              # publishes the finished EXR; avoid a second OS-specific staging layer.
              '  ["two_stage_output"] = false,']
    if crypto:lines.append('  ["deep_id_attribute_names"] = '+array(string('modo_'+cat+'_id') for cat in (('object','material','asset') if multi_crypto else ('object',)))+',')
    missing=entities.missing_display_filters(scene)
    if missing:
        # A MoonRay without the filter's plugin would not render at all: the filter is left out, and said.
        scene.setdefault('warnings',[]).append('This runtime has no plugin for the display filter%s %s; its MoonRay is older. Left out.'
                                               % ('s' if len(missing)>1 else '',', '.join(missing)))
    from .presence_shadows import render_values as presence_render_values
    for key, value in presence_render_values(scene).items():
        if key=='pixel_filter' and value in options.NEWER_PIXEL_FILTERS and not scene.get('_pixel_filters'):
            # A MoonRay without that filter would quietly use a box filter: its own default is used, and said.
            scene.setdefault('warnings',[]).append('This runtime has no %s pixel filter; its MoonRay is older. Cubic B-spline is used.'
                                                   % options.NEWER_PIXEL_FILTERS[value])
            value=1
        if key in options.OWN:pass
        elif key in options.BOOLS:
            lines.append('  [%s] = %s,' % (string(key), 'true' if value else 'false'))
        else:
            lines.append('  [%s] = %s,' % (string(key), number(value)))
        if key=='batch_tile_order':
            if value == options.AUTO_TILE_ORDER:
                value = _default_tile_order(scene)
            lines.extend('  [%s] = %s,'%(string(name),number(value)) for name in options.TILE_ORDER_ATTRIBUTES)
    deep=scene.get('_deep_file') if output_file else None
    if deep:
        held=scene.get('deep') or {}
        lines += ['  ["deep_format"] = %d,'%(1 if int(held.get('format',0))==1 else 0),
                  '  ["deep_curvature_tolerance"] = %s,'%number(max(0.0,min(180.0,float(held.get('curvature',45.0))))),
                  '  ["deep_z_tolerance"] = %s,'%number(max(0.0,float(held.get('z',2.0)))),
                  '  ["deep_vol_compression_res"] = %d,'%max(1,min(1000,int(held.get('volume',10))))]
    recovery=scene.get('_recovery') if output_file else None
    if recovery:
        lines += ['  ["checkpoint_active"] = true,','  ["resumable_output"] = true,','  ["checkpoint_bg_write"] = false,',
                  '  ["checkpoint_interval"] = %s,'%number(recovery['minutes']),
                  '  ["resume_render"] = %s,'%('true' if recovery['resume'] else 'false')]
    # Safe denoising: the picture so far is saved every few seconds, beside each file MoonRay is to write, so that
    # a render stopped by hand has a whole picture to be finished with.
    safe = None if recovery else scene.get('_safe')
    if safe:
        # What is saved can be taken up again: MoonRay is told to save what it needs for that, and, where this render
        # is one being continued, to begin from what was saved of it before.
        lines += ['  ["checkpoint_active"] = true,', '  ["checkpoint_bg_write"] = false,', '  ["checkpoint_interval"] = %s,' % number(safe['minutes']),
                  '  ["resumable_output"] = true,', '  ["resume_render"] = %s,' % ('true' if safe.get('resume') else 'false')]
    # How noisy the finished picture is, for the preview window's takes: the renderer's own readings, in a file of their own.
    readings = None if output_file or recovery or safe else scene.get('_readings')
    if readings:
        from . import render_noise
        lines += render_noise.lines(readings)[0]
    def kept(path):
        from .denoising import safe_name
        if not safe:
            return []
        before = (safe.get('resume') or {}).get(str(path))
        return ['  ["checkpoint_file_name"] = %s,' % string(safe_name(path))] + (['  ["resume_file_name"] = %s,' % string(str(before))] if before else [])
    def kept_inputs(path):
        """What the display filters take in is saved with the rest, under a name of its own. Without one it went to MoonRay's
        default, checkpoint.exr in the folder the renderer runs in, and with it, under XPU2, where the render stood: a render
        that was stopped was begun anew (to 0.6.4.2)."""
        if not recovery:
            return kept(path)
        from pathlib import Path
        saved = Path(recovery['file']).with_name('filter-inputs.exr')
        return ['  ["checkpoint_file_name"] = %s,' % string(str(saved))] + (['  ["resume_file_name"] = %s,' % string(str(saved))] if recovery['resume'] and saved.is_file() else [])
    region = scene.get('region')
    if region is not None:
        if len(region) != 4 or any(not math.isfinite(float(v)) for v in region):
            raise ValueError('Render region requires four finite bounds')
        left, top, right, bottom = map(float, region)
        if not (0 <= left < right <= 1 and 0 <= top < bottom <= 1):
            raise ValueError('Render region must have positive width/height within the image')
        # UI bounds use top-left coordinates, native sub_viewport uses bottom-left.
        bounds = [math.floor(left*width), math.floor((1-bottom)*height),
                  math.ceil(right*width), math.ceil((1-top)*height)]
        # With overscan, MoonRay counts the region from the corner of the larger picture.
        across, up = overscan_margin(scene, width, height, output_file)
        bounds = [bounds[0]+across, bounds[1]+up, bounds[2]+across, bounds[3]+up]
        lines.append('  ["sub_viewport"] = %s,' % array(str(v) for v in bounds))
    # Scene variables the scene holds beyond the plugin's own settings, as a scene brought in from MoonRay does: each
    # has the last word over what the plugin would have written for it.
    for key, value in sorted((scene.get('scene_variables') or {}).items()):
        # Auto keeps imported RDL orders. An explicit Modo choice overrides both.
        if key in options.TILE_ORDER_ATTRIBUTES and held_render['batch_tile_order'] != options.AUTO_TILE_ORDER:
            continue
        if not isinstance(key, str) or not key.replace('_', '').isalnum() or not isinstance(value, (bool, int, float)):
            continue
        # A dwVintageCamera's lens is sized in metres, as Modo's scene is; the lights keep what they had (light_power).
        if key == 'scene_scale' and entities.traced_vintage(scene):
            continue
        opening = len(lines) - 1 - lines[::-1].index('SceneVariables {')
        lines[opening:] = [line for line in lines[opening:] if not line.startswith('  [%s] = ' % string(key))]
        lines.append('  [%s] = %s,' % (string(key), ('true' if value else 'false') if isinstance(value, bool) else str(value) if isinstance(value, int) else number(value)))
    lines.append('}')
    if output_file:
        selected = scene.get('aovs', ['alpha'])
        if any(key not in options.AOVS for key in selected):
            raise ValueError('Unknown AOV')
        # With alpha, what of each pixel is the environment seen past the surfaces: a picture with straight alpha is
        # saved with it taken out, or its soft edges flare (image_formats.with_alpha).
        from .native import camera_light_lpe, pbr_validity
        if 'alpha' in selected and camera_light_lpe():
            selected = list(selected) + ['environment_background']
        # PBR validity, a diagnostic switched on in the preferences (Diagnostics): while it is on it takes the standard
        # outputs' place in every render, MoonRay XPU's and XPU2's alike, the beauty kept beside it for the picture.
        if pbr_validity():
            selected = ['pbr_validity']
        render_outputs = [('beauty', {'result': 0}, '')]
        render_outputs += [(key, options.AOVS[key][1], options.AOVS[key][2]) for key in dict.fromkeys(selected)]
        from .native import glass_alpha
        if glass_alpha():
            # With glass see-through in the alpha (tools/port_glass_alpha.py), the sky seen through glass alone is
            # environment background too, which a picture with straight alpha takes out as the sky seen directly.
            glass = {'environment_background': GLASS_SKY_LPE, 'environment_lighting': GLASS_LIT_LPE}
            render_outputs = [(key, dict(attrs, lpe=glass[key]) if key in glass else attrs, name)
                              for key, attrs, name in render_outputs]
        # An ID is a pattern of bits, not an amount: averaged over a pixel's samples it came out a few bits (or an
        # exponent) off the Cryptomatte manifest's (soak outputs, 2026-12-01), so each pixel keeps its closest sample's.
        if crypto:render_outputs.append(('object_id',{'result':4,'primitive_attribute':'modo_object_id','primitive_attribute_type':0,'math_filter':5},'modo_object_id'))
        render_outputs += [(v['name'],outputs.attributes(v,multi_crypto),v['name']) for v in outputs.values(scene.get('custom_aovs',[]))]
        # Each display filter's picture is a channel of the EXR, named after its item; what the filters take in goes
        # to a file of its own, out of the way.
        if entities.display_filters(scene):
            display_filter_lines(scene, lines, output_file, kept_inputs)
            render_outputs += [(entities.filter_key(e), entities.filter_output(e), e['name']) for e in entities.display_filters(scene)]
        if (scene.get('exr') or {}).get('multipart'):
            render_outputs=outputs.in_parts(render_outputs)
        if recovery:
            # MoonRay needs sample weights and odd-sample beauty/alpha to resume.
            # Keep these in the primary EXR part alongside the regular beauty AOV.
            present={attrs.get('result') for _,attrs,_ in render_outputs}
            for name,result in (('weight',11),('beauty_aux',12),('alpha_aux',14)):
                if result not in present:
                    render_outputs.append(('__recovery_'+name,{'result':result},'__recovery_'+name))
            # OIIO invents names for unnamed multipart EXRs. MoonRay's resume
            # reader requires exact part names, so name the primary part explicitly.
            used_parts={attrs.get('file_part','') for _,attrs,_ in render_outputs}
            primary_part='__modo_main'
            while primary_part in used_parts:primary_part+='_'
            render_outputs=[(name,dict(attrs,file_part=attrs.get('file_part') or primary_part),channel)
                            for name,attrs,channel in render_outputs]
        from .recovery import attributes as recovery_attributes
        # The final EXR's compression, the same for every output that goes into it, as MoonRay asks.
        held=scene.get('exr') or {}
        compression=int(held.get('compression',1))
        if compression not in [value for _,value in options.EXR_COMPRESSIONS]:raise ValueError('Unknown EXR compression')
        if compression in options.LOSSY_COMPRESSIONS and (recovery or safe):
            # A render taken up again needs back exactly what it saved.
            scene.setdefault('warnings',[]).append('A lossy EXR compression cannot be used with checkpoints or Safe Denoising; zip is used.')
            compression=1
        packing=['  ["compression"] = %d,'%compression]
        if compression in (8,9):packing.append('  ["exr_dwa_compression_level"] = %s,'%number(max(0.0,float(held.get('dwa_level',85.0)))))
        for key, attributes, channel in render_outputs:
            crypto_category=next((v.get('category','object') for v in scene.get('custom_aovs',[]) if v.get('name')==key and v.get('kind')=='cryptomatte'),None)
            metadata_path='/modo/outputMetadata'+('/'+crypto_category if multi_crypto and crypto_category else '')
            target=output_file;compressed=packing
            if crypto_apart and (crypto_category is not None or key=='object_id'):
                # Cryptomatte in its own file: this output beside the picture, with the Cryptomatte's header, compressed
                # losslessly (zip) whatever the picture's compression, its IDs being exact numbers.
                target=cryptomatte.own_file(output_file)
                metadata_path='/modo/outputMetadata/'+(crypto_category or cryptomatte.category(scene))
                attributes={k:v for k,v in attributes.items() if k!='file_part'}
                compressed=['  ["compression"] = 1,']
            attributes=dict(attributes,**recovery_attributes(recovery))
            attributes=dict(channel_format=0,**attributes) if 'channel_format' not in attributes else attributes
            lines += ['RenderOutput(%s) {' % string('/modo/aov/' + key),
                      '  ["file_name"] = %s,' % string(str(target)), *kept(target),
                      *(['  ["channel_name"] = %s,' % string(channel)] if 'channel_name' not in attributes else []),
                      '  ["exr_header_attributes"] = Metadata('+string(metadata_path)+'),',
                      *compressed]
            lines += ['  [%s] = %s,' % (string(attr), (value if isinstance(value,outputs.Raw) else string(value)) if isinstance(value,str) else ('true' if value else 'false') if isinstance(value,bool) else number(value))
                      for attr, value in attributes.items()]
            lines.append('}')
    if deep:
        # The beauty again, as a deep image in a file of its own: a deep and a flat image cannot share one.
        lines += ['RenderOutput("/modo/deep/beauty") {','  ["file_name"] = %s,'%string(str(deep)),'  ["output_type"] = "deep",','  ["result"] = 0,','}']
    preview_files=scene.get('preview_buffer_files',{})
    if not preview_files and scene.get('preview_buffer_file'):
        preview_files={scene.get('preview_buffer','beauty'):scene['preview_buffer_file']}
    if not output_file:
        # A display filter is shown: the filters are written, with what they take in.
        if any(key.startswith(entities.FILTER_PREFIX) for key in preview_files):
            display_filter_lines(scene, lines, next(path for key, path in preview_files.items() if key.startswith(entities.FILTER_PREFIX)), kept_inputs)
        else:
            entities.emit_front_filters(scene, lines)
        for key,path in preview_files.items():
            # Each asked for by its own name: realtime has the beauty and the buffer looked at alone (outputs.preview), and
            # the scene names the beauty whichever that is (render._begin_pass). Asked as the scene names it, every other
            # buffer ended MoonRay's realtime with "Unknown preview buffer" (0.6.4.2 and before).
            available=outputs.preview(dict(scene,preview_buffer=key))
            if key not in available:raise ValueError('Unknown preview buffer')
            if not path:raise ValueError('Missing preview buffer output path')
            lines += ['RenderOutput(%s) {'%string('/modo/preview/'+key),
                      '  ["file_name"] = %s,'%string(str(path)), *kept(path),
                      '  ["channel_format"] = 0,', '  ["compression"] = 1,']
            attributes={k:v for k,v in available[key].items() if k!='channel_format'}
            for attr,value in attributes.items():
                lines.append('  [%s] = %s,'%(string(attr),(value if isinstance(value,outputs.Raw) else string(value)) if isinstance(value,str) else ('true' if value else 'false') if isinstance(value,bool) else number(value)))
            lines.append('}')
    from .denoising import FLAKES_LPE
    for key,path in scene.get('_denoise_guides',{}).items():
        attributes=({'result':7,'material_aov':'albedo'} if key=='albedo'
                    # The matte of fur, hair and curves: a number those carry and nothing else does.
                    else {'result':4,'primitive_attribute':'modo_fine','primitive_attribute_type':0} if key=='fine'
                    # Keep Metallic Flakes: the light glitter's flakes reflect to the camera (denoising.flake_steps).
                    else {'result':8,'lpe':FLAKES_LPE} if key=='flakes'
                    else {'result':3,'state_variable':2})
        if recovery:
            from .recovery import attributes as recovery_attributes
            attributes.update(recovery_attributes(recovery,key))
        # In a preview a guide is named as the buffers are, so that MoonRay kept loaded can hand it over as it
        # stands when the render is stopped part way.
        lines += ['RenderOutput(%s) {' % string(('/modo/denoise/' if output_file else '/modo/preview/denoise_')+key),
                  '  ["file_name"] = %s,' % string(path), *kept(path), '  ["channel_format"] = 0,', '  ["compression"] = 1,']
        for attr,value in attributes.items(): lines.append('  [%s] = %s,' % (string(attr),(value if isinstance(value,outputs.Raw) else string(value)) if isinstance(value,str) else ('true' if value else 'false') if isinstance(value,bool) else number(value)))
        lines.append('}')
    if scene.get('_rhea_outputs') and not output_file:
        lines += rhea_lines(scene['_rhea_outputs'])
    # XPU2's sampling generations: its render settings in a preview or a render to files it makes, as a UserData that XPU2
    # reads (cpu_scene.h: 1, on, samples, spend exactly, noise target, first generation, most samples, CPU workers,
    # realtime: the preview following the scene with RT on, panel.py; path guiding, always on: the user, 2026-12-09, "let's
    # have path guiding the default on and remove the switch in the UI") and MoonRay leaves alone.
    generation=scene.get('xpu2_generations')
    if generation and (not output_file or scene.get('_xpu2')):
        # On: they are whenever XPU2 renders the preview, and only XPU2 reads them (xpu2_sampling). Form 2: they
        # rule, a scene's adaptive sampling being MoonRay's alone (cpu_scene.h).
        from . import xpu2_sampling
        xpu2_sampling.CAMERA[0]=xpu2_sampling.camera_kind(entity_camera)
        values=[2,1,xpu2_sampling.budget(generation,samples,bool(scene.get('_realtime'))),1 if generation.get('spend')=='samples' else 0,
                float(generation.get('noise',0.0)),int(generation.get('seed',0)),xpu2_sampling.most_samples(generation,samples,bool(scene.get('_realtime'))),1 if generation.get('cpu',True) else 0,
                1 if scene.get('_realtime') else 0,1]
        lines += ['UserData("/modo/xpu2/generations") {','  ["float_key"] = "xpu2_generations",',
                  '  ["float_values_0"] = {%s},' % ', '.join('%g' % v for v in values),'}']
    if safe and safe.get('data'):
        # What MoonRay needs beside the pictures themselves to take a render up again: how much each pixel has had,
        # the halves of the beauty and the alpha it compares, and the alpha. Kept in a file of their own, so that
        # nothing the user asked for is added to.
        for name, result in (('weight', 11), ('beauty_aux', 12), ('alpha_aux', 14), ('alpha', 1)):
            lines += ['RenderOutput(%s) {' % string('/modo/safe/' + name), '  ["file_name"] = %s,' % string(safe['data']), *kept(safe['data']),
                      '  ["channel_name"] = %s,' % string(name), '  ["channel_format"] = 0,', '  ["compression"] = 1,', '  ["result"] = %d,' % result, '}']
    if readings:
        lines += render_noise.lines(readings)[1]
    if scene.get('_dots') and (readings or safe) and not output_file:
        from .render_noise import dots_lines
        lines += dots_lines(scene['_dots'])
    if entity_camera and entity_camera['class'] == 'BakeCamera':
        from .bake import resolve
        resolve(lines, render_meshes, mesh_numbers)
    # How many texels across each texture its meshes can show on screen: XPU2's texture overflow mode steps each down
    # to that before it compresses or shrinks anything (texture_density, host_texture.h).
    # Only where XPU2 renders it (its sampling settings written above): MoonRay has no use for them. Not for realtime,
    # whose textures are 1024 pixels a side at most on the card as they are, whatever the view.
    if generation and (not output_file or scene.get('_xpu2')) and not scene.get('_realtime'):
        try:
            from . import texture_density
            # An animation's (animation.Sequence): the most over its frames, the same for each of them.
            lines += texture_density.user_data(texture_density.needs('\n'.join(lines), placed, scene.get('dicing_camera') or scene['camera'], width,
                                                                     scene.get('_texture_frames')))
        except Exception:
            pass
    if scene.get('_realtime') and scene.get('_posed'):
        from . import pose_steps
        lines += pose_steps.note(scene, zip(mesh_numbers, render_meshes))
    text = '\n'.join(shared_locals(lines)) + '\n'
    if boolean_names is not None:
        render_booleans.noted(text, boolean_names)  # for the steps of a drag of one (cut_steps)
    return text


BLOCK_LOCAL = re.compile(r'^(\s+)local ([A-Za-z_]\w*)( = .*)$')


def shared_locals(lines):
    """Each mesh, instancer and shape is written in a block of its own with locals of its own (local geometry = ...),
    and Lua counts every one of them against the whole scene: past 32767 MoonRay refuses the scene ("too many local
    variables"). The blocks' names are declared once, at the top, and each block sets them instead; as the blocks run
    one after another, each still sees only what it set."""
    names = []
    # (The few lines that may be one found first: a car's scene has 20,000.)
    for index in [i for i, line in enumerate(lines) if 'local ' in line]:
        found = BLOCK_LOCAL.match(lines[index])
        if found:
            if found.group(2) not in names:
                names.append(found.group(2))
            lines[index] = found.group(1) + found.group(2) + found.group(3)
    return (['local ' + ', '.join(names)] if names else []) + lines


# XPU2 RT (Rhea)'s outputs (rhea/rhea_realtime.h): the light emitted and the direct light at the first hit (light path
# expressions), the first hit's albedo, and the nearest and farthest first-hit depths among a pixel's samples (the state
# variable depth, math filters min and max), which verify its probes. In one file of their own, written at a realtime
# frame's end as every output is.
RHEA_OUTPUTS = (('rhea_emission', {'result': 8, 'lpe': 'C[<L.>O]'}),
                ('rhea_direct', {'result': 8, 'lpe': 'C[DGS][<L.>O]'}),
                ('rhea_albedo', {'result': 7, 'material_aov': 'albedo'}),
                # The light reflected diffusely at the first hit, every bounce after (rhea/DESIGN.md 35): the store keeps it
                # beside each cell, and its highlights' reflectance (the colour less it), for Rhea Draft's vector look.
                ('rhea_diffuse', {'result': 8, 'lpe': 'CD[DSG]*[<L.>O]'}),
                ('rhea_depth_min', {'result': 3, 'state_variable': 11, 'math_filter': 2}),
                ('rhea_depth_max', {'result': 3, 'state_variable': 11, 'math_filter': 3}))


def rhea_lines(path):
    lines = []
    for name, attributes in RHEA_OUTPUTS:
        lines += ['RenderOutput(%s) {' % string('/' + name), '  ["file_name"] = %s,' % string(str(path)),
                  '  ["channel_name"] = %s,' % string(name), '  ["channel_format"] = 0,', '  ["compression"] = 1,']
        lines += ['  [%s] = %s,' % (string(k), string(v) if isinstance(v, str) else number(v)) for k, v in attributes.items()]
        lines.append('}')
    return lines
