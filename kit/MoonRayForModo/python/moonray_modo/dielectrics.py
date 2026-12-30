# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Overlapping dielectrics: glass, water and other see-through materials that overlap, such as a drink in a glass, by
each object's Dielectric Priority (its MoonRay tab, options.OBJECT dielectric_priority) while Render Settings >
Overlapping Dielectrics is on (options.RENDER overlapping_dielectrics). The user, 2026-12-07: a Render Settings switch
whose tip points to the object tab, a per-object priority in the MoonRay tab, in all three engines.

It is MoonRay's own material priority ("Simple Nested Dielectrics in Ray Traced Images"): 0 is none; otherwise where two
overlap, the lower number is what is there and a surface of the other met inside it is passed through, the ray bending
by the index of what it goes from and into. The priority is the material's, so an object given one wears its own copy
of each of its materials, shared with the others given the same.

MoonRay draws it in its scalar mode only (render.scalar_only); XPU2 and MoonLightIPR draw it themselves."""

from . import face_tags, options

# What a material given a priority holds it under (rdla writes it as MoonRay's "priority").
KEY = 'dielectric_priority'


def on(settings):
    """Whether Overlapping Dielectrics is on in these render settings."""
    try:
        return bool(options.render_values(settings or {})['overlapping_dielectrics'])
    except (KeyError, TypeError, ValueError):
        return True


def priority_of(mesh):
    try:
        return max(0, int((mesh.get('geometry_settings') or {}).get('dielectric_priority', 0)))
    except (TypeError, ValueError):
        return 0


def apply(result, warnings):
    """Give the materials of each object with a Dielectric Priority that priority: a copy of each, tagged with it, worn
    by the objects given the same. Returns the number of objects given one. The switch is read where the scene is
    written (the render settings join the scene after it is read): rdla_lines, used, the engines' own."""
    materials = result.setdefault('materials', {})
    given = 0
    for mesh in result.get('meshes') or []:
        priority = priority_of(mesh)
        if not priority:
            continue

        def own(tag):
            tag = tag or ''
            mine = '%s|priority%d' % (tag, priority)
            if mine not in materials:
                base = materials.get(tag)
                materials[mine] = dict(base if isinstance(base, dict) else {}, **{KEY: priority})
            return mine
        mesh['material'] = own(mesh.get('material'))
        # (A face left out of the render is worn by nothing: its tag stays as it is.)
        worn = lambda tag: tag if face_tags.hidden(tag) else own(tag)
        if mesh.get('face_materials'):
            names, places = face_tags.run(mesh['face_materials'])
            mesh['face_materials'] = face_tags.listed([worn(tag) for tag in names], places)
        if mesh.get('material_smoothing'):
            # How each of them smooths its faces goes with it: left under the names they had, the mesh was smoothed all over.
            mesh['material_smoothing'] = {worn(tag): angle for tag, angle in mesh['material_smoothing'].items()}
        given += 1
    if given:
        result['_dielectrics'] = given
    return given


def used(snapshot):
    """Whether the scene has any material given a priority while the switch is on (MoonRay then renders in its scalar
    mode)."""
    return on(snapshot.get('render_settings')) and any(isinstance(material, dict) and material.get(KEY) for material in (snapshot.get('materials') or {}).values())


def priorities(materials, settings):
    """{tag: priority} of the materials given one, while the switch is on in settings."""
    if not on(settings):
        return {}
    return {tag: int(material[KEY]) for tag, material in (materials or {}).items() if isinstance(material, dict) and material.get(KEY)}


def rdla_lines(materials, string, settings=None):
    """MoonRay's priority on each material given one, while the switch is on."""
    if not on(settings):
        return []
    return ['if materials[%s] then materials[%s] { ["priority"] = %d } end' % (string(tag), string(tag), int(material[KEY]))
            for tag, material in sorted(materials.items()) if isinstance(material, dict) and material.get(KEY)]
