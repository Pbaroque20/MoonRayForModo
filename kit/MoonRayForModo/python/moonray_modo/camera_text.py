# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A move of the camera alone, as the scene's text: the text a loaded session holds with the camera's new place and this
render's file names in it, in place of the whole scene written again (a car's took 0.4 s of every move at rest, beside 0.3 s
for the geometry's binary file nobody read). What else of a scene may follow its camera (a texture projected through it, a
sea's rings) is found by writing the whole scene after all, a moment after the move was sent (render.Renderer._check_moved)."""
import re
from pathlib import Path

# What a snapshot holds of its render alone (file names, notices, how its picture is shown), which is not in what the scene
# looks like.
OF_THE_RENDER = ('display', 'preview_buffer_files', '_rhea_outputs', '_denoise_guides', 'warnings', '_notices_again', '_extras_told', '_left_out', '_missing_textures', '_moved_alone')


def base(snapshot):
    """The name this render's files begin with (render._begin_pass: current_base), or None."""
    files = snapshot.get('preview_buffer_files') or {}
    named = next(iter(files.values()), None) or snapshot.get('_rhea_outputs')
    return Path(str(named)).name.split('.')[0] if named else None


def _files(snapshot, name):
    """The files' part of a snapshot, by the names' endings alone."""
    return repr([snapshot.get('preview_buffer_files'), snapshot.get('_rhea_outputs'), snapshot.get('_denoise_guides')]).replace(name, '')


def _placed(before, after):
    """Whether two records are the same but for where they stand."""
    return before is after or {k: v for k, v in before.items() if k != 'matrix'} == {k: v for k, v in after.items() if k != 'matrix'}


def _records(before, after):
    """Whether the scene's MoonRay items are the same but for the place of the camera rendered through: a MoonRay camera item
    chosen in the preview's camera list, or the spherical camera made for a Modo camera (host.spherical_camera), stands
    among them."""
    old, new = before.get('entities') or [], after.get('entities') or []
    if len(old) != len(new):
        return False
    changed = [(a, b) for a, b in zip(old, new) if a is not b and a != b]
    if not changed:
        return True
    from . import entities
    from .camera import SPHERICAL
    identity = str((after.get('camera') or {}).get('identity'))
    through = {str((entities.render_camera(after) or {}).get('identity')), identity, identity + SPHERICAL}
    return all('matrix_close' not in a and 'matrix_close' not in b and str(b.get('identity')) in through and _placed(a, b) for a, b in changed)


def alone(before, after):
    """Whether two snapshots differ in the place of the camera rendered through alone (and in what is of the render: file
    names, notices)."""
    held, moved = before.get('camera') or {}, after.get('camera') or {}
    if 'matrix' not in moved or 'matrix_close' in moved or 'matrix_close' in held or not _placed(held, moved):
        return False
    names = (set(before) | set(after)) - set(OF_THE_RENDER) - {'camera', 'entities'}
    missing = object()
    return (all(before.get(name, missing) is after.get(name, missing) or before.get(name, missing) == after.get(name, missing) for name in names)
            and _records(before, after))


# A scene's text up to this long (a car's: half a million) is given a move of the camera on Modo's own thread, in a few
# milliseconds (step); a longer one on the writing thread.
AT_ONCE = 8_000_000


def source(applied):
    """The arguments the text a session holds was written from (rdla.scene_text's): a drag's steps send the camera's place
    alone and keep the text there was before the drag (render.Renderer._begin_pass, persistent: written)."""
    return (applied or {}).get('written') or (applied or {}).get('again')


def with_place(delta, arguments):
    """A move's change with the camera's place in it, and the picture's size, even where the two texts have them the same: after a
    drag's steps the session's camera is not where its text says, and let go where the drag began it would stay at the last
    step; nor is its picture the size the text says where the drag's first step gave it another (panel._fit_width)."""
    from . import rdla
    if delta is None:
        return None
    placed = rdla.camera_delta(arguments[0])
    delta = delta if placed.split('\n')[0] in delta else delta + placed
    return delta if '["image_width"]' in delta else delta + rdla.size_delta(arguments[1], arguments[2])


def step(applied, arguments):
    """A move of the camera alone, ready to send: the scene's text and the change to it, which is what scene_delta.difference
    finds between the two texts (with_place); None as moved. The blocks a move touches are compared alone: the camera's, and
    those that name this render's files."""
    text = moved(applied, arguments)
    if text is None:
        return None
    from . import rdla
    from .scene_delta import difference
    owner = rdla.camera_delta(arguments[0]).split('\n')[0]
    was, now = _touched(applied['text'], base(source(applied)[0]), owner), _touched(text, base(arguments[0]), owner)
    delta = with_place(difference(was, now), arguments) if was is not None and now is not None else None
    return (text, delta) if delta is not None else None


def _opening(text, owner):
    """Where the lines begin that open the owner's block (a local of the text's own before it or not)."""
    places, at = [], text.find(owner)
    while at >= 0:
        begins = text.rfind('\n', 0, at) + 1
        if re.fullmatch(r'(?:local \w+ = )?', text[begins:at]) and text[at + len(owner):at + len(owner) + 1] in ('\n', ''):
            places.append(begins)
        at = text.find(owner, at + 1)
    return places


def _touched(text, name, owner):
    """The blocks of a scene's text that the owner's line begins or that hold the name; None where one is not a block as the
    scene writes them: a line that is not set in and opens it, and a brace of its own that closes it."""
    blocks, at = {}, 0
    places = _opening(text, owner)
    while True:
        at = text.find(name, at)
        if at < 0:
            break
        begins = text.rfind('\n', 0, at) + 1
        while begins and text[begins] in ' \t':
            begins = text.rfind('\n', 0, begins - 1) + 1
        places.append(begins)
        at = text.find('\n}', at)
        if at < 0:
            return None
    for begins in places:
        ends = text.find('\n}', begins)
        if ends < 0 or not text[begins:text.index('\n', begins)].rstrip().endswith('{'):
            return None
        blocks[begins] = text[begins:ends] + '\n}'
    return '\n'.join(blocks[begins] for begins in sorted(blocks)) + '\n'


def moved(applied, arguments):
    """The scene's text for these arguments (rdla.scene_text's) where they differ from those the session's scene (applied) was
    written from in the camera's place alone; None where anything else may differ, or the text is not as expected."""
    before = source(applied)
    text = (applied or {}).get('text')
    if not before or not text or tuple(before[1:]) != tuple(arguments[1:]):
        return None
    old, new = base(before[0]), base(arguments[0])
    if not old or not new or _files(before[0], old) != _files(arguments[0], new) or not alone(before[0], arguments[0]):
        return None
    from . import rdla
    delta = rdla.camera_delta(arguments[0])
    if not delta:
        return None
    # rdla.camera_delta: the camera's block with its node_xform alone, as the whole text writes that line.
    owner, line = delta.split('\n')[0], delta.split('\n')[1].strip()
    blocks = _opening(text, owner)
    if len(blocks) != 1:
        return None
    end = text.find('\n}', blocks[0])
    at = text.find('["node_xform"] = ', blocks[0], end)
    if end < 0 or at < 0:
        return None
    stop = text.index('\n', at)
    made = (text[:at] + line + text[stop:]).replace(old, new)
    if arguments[0].get('render_booleans'):
        from . import render_booleans
        names = render_booleans.names_in(text)
        if names is not None:
            render_booleans.noted(made, names)      # (each mesh is called in it as it was)
    return made
