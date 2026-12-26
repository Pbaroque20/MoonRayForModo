# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Display filters over the denoised beauty.

MoonRay runs a scene's display filters as it renders, over its beauty as it stands, noise and all, and the denoiser
had the beauty alone: a dwVintageFilter's film was developed from the noise, and the denoised picture had no film. The
user, 2026-12-22: "treat denoiser prior to the film grain when vintage filter is applied", "the denoiser shouldn't
denoise that grain". Where the denoiser has made its picture, each display filter that reads the beauty, itself or
through other filters, is run again over the denoised picture by modo_display_filters.exe: MoonRay's own filters, run
as MoonRay runs them (from the same beauty, its picture is MoonRay's own, bit for bit). The film's grain goes over the
clean picture, after the denoiser, and is not denoised. In the preview that picture is a buffer of its own beside the
render's, "dwVintageFilter + Denoise" (the user, 2026-12-24; entities.denoised_key); in a saved render it is in the
denoised file, the render's own in the render's."""
from pathlib import Path
from . import entities

PROGRAM = 'modo_display_filters.exe'
# The render outputs of the filters' pictures in the scene written for the program.
OUTPUT_PREFIX = '/modo/denoised/'


def program(runtime):
    """The program in this runtime, or None (a runtime before it)."""
    path = Path(runtime) / PROGRAM
    return path if path.is_file() else None


def is_beauty(name):
    return str(name).strip().lower() == 'beauty'


def read_by(entity):
    """What a display filter reads, by the names its inputs were given."""
    attributes = entities.catalog()[entity['class']]['attributes']
    return [value for key, value in sorted((entity.get('parameters') or {}).items())
            if attributes.get(key, {}).get('interface') == 'RENDEROUTPUT' and value]


def sources(snapshot):
    """Each display filter's buffer and the render outputs its picture is made from, through the filters it reads:
    {key: set of names}."""
    filters = entities.display_filters(snapshot)
    named = {}
    for entity in filters:
        named.setdefault(entity['name'], entity)
        named.setdefault(entity['identity'], entity)

    def walk(entity, seen):
        if entity['identity'] in seen:
            return set()
        seen = seen | {entity['identity']}
        found = set()
        for name in read_by(entity):
            other = named.get(name)
            found |= walk(other, seen) if other is not None else {name}
        return found
    return {entities.filter_key(entity): walk(entity, frozenset()) for entity in filters}


def remade(snapshot, others=False):
    """The buffers of the display filters made again over the denoised beauty: those made from the beauty, and from
    nothing else unless the render's other outputs are there to read (others)."""
    return [key for key, names in sources(snapshot).items()
            if any(is_beauty(name) for name in names) and (others or all(is_beauty(name) for name in names))]


def item_inputs(name, item):
    """What a display filter's item in Modo takes in: ((input, the name chosen for it), ...)."""
    return tuple((key, str(item.channel(entities.CHANNEL_PREFIX + key).get() or ''))
                 for key, attribute in sorted(entities.catalog()[name]['attributes'].items()) if attribute.get('interface') == 'RENDEROUTPUT')


def of_items(items):
    """A scene's display filters by name, with what they take in alone, from their items in Modo: (item name, item id, class,
    item_inputs) of each."""
    return [{'class': name, 'name': label, 'identity': identity, 'parameters': {key: value for key, value in inputs if value}}
            for label, identity, name, inputs in sorted(items)]


def buffers(items):
    """The preview's buffers of a scene's display filters, ((name, buffer), ...) by name: each filter's picture as the
    render makes it and, after it, the one over the denoised beauty where the filter is made from the beauty. items: as
    of_items takes them."""
    filters = of_items(items)
    try:
        over = remade({'entities': entities.completed_filters(filters, [])}, others=True)
    except (KeyError, ValueError):
        over = []
    result = []
    for entity in filters:
        key = entities.filter_key(entity)
        result.append((entity['name'], key))
        if key in over:
            result.append((entity['name'] + entities.DENOISED_NAME, entities.denoised_key(key)))
    return tuple(result)


def films(items):
    """The buffers, among those of a scene's display filters (items: as of_items takes them), of the films a preview can make
    itself (film_told)."""
    from .film_told import made
    try:
        return set(made(entities.completed_filters(of_items(items), [])))
    except (KeyError, ValueError):
        return set()


def variables(snapshot, width, height, output_file=None):
    """The scene's variables as the display filters read them, as the scene MoonRay renders has them (rdla): the frame
    (a film's grain moving from frame to frame), the image and its overscan windows (the grain's pixels) and the scene's
    scale (the depth of field filter). What filters read off the camera they carry themselves (entities.told_the_camera)."""
    from .rdla import overscan_lines
    frame = snapshot.get('frame')
    return ['SceneVariables {', '  ["scene_scale"] = 1,',
            *(['  ["frame"] = %d,' % max(0, int(round(float(frame))))] if frame is not None else []),
            '  ["image_width"] = %d,' % int(width), '  ["image_height"] = %d,' % int(height),
            *overscan_lines(snapshot, width, height, output_file), '}']


def reads_others(snapshot):
    """Whether a display filter made again over the denoised beauty also reads another of the render's outputs."""
    return bool(set(remade(snapshot, others=True)) - set(remade(snapshot)))


def scene_text(snapshot, width, height, keys, output_file=None):
    """A scene of the display filters alone, the render outputs they read, and the outputs of the pictures of the
    filters whose buffers are keys: all the program loads. width and height are the frame's, output_file the file
    of a render to one (its overscan)."""
    from .rdla import string
    from .working_space import configuration
    lines = variables(snapshot, width, height, output_file)
    with configuration(snapshot.get('asset_settings', {})):
        entities.emit_display_filters(snapshot, lines)
    for name in entities.filter_inputs(snapshot):
        lines += ['RenderOutput(%s) {' % string(entities.INPUT_PREFIX + name), '}']
    for entity in entities.display_filters(snapshot):
        key = entities.filter_key(entity)
        if key in keys:
            lines += ['RenderOutput(%s) {' % string(OUTPUT_PREFIX + key), '  ["result"] = 15,',
                      '  ["display_filter"] = %s(%s),' % (entity['class'], string('/modo/entity/' + entity['identity'])), '}']
    return '\n'.join(lines) + '\n'


def arguments(snapshot, scene, beauty, inputs, targets):
    """The program's arguments: the scene written by scene_text, the denoised beauty for the Beauty, the render's other
    outputs from inputs (the file MoonRay writes what the filters take in to, rdla.filter_inputs_file; None where it
    is not there), and each buffer's picture to targets ({key: file})."""
    args = [str(scene)]
    for index, name in enumerate(entities.filter_inputs(snapshot)):
        if is_beauty(name):
            args += ['--input', entities.INPUT_PREFIX + name, str(beauty), '-']
        elif inputs is not None:
            args += ['--input', entities.INPUT_PREFIX + name, str(inputs), 'input%d' % index]
    for key, target in targets.items():
        args += ['--output', OUTPUT_PREFIX + key, str(target)]
    return args


def steps(runtime, snapshot, width, height, beauty, inputs, folder, keys, output_file=None, name='denoised'):
    """The steps that make the pictures of the filters whose buffers are keys over the denoised beauty, in folder:
    [(program, arguments, a file it makes)], and {key: picture}. None where the runtime has no program for it."""
    tool = program(runtime)
    if tool is None or not keys:
        return None
    folder = Path(folder)
    scene = folder / (name + '-filters.rdla')
    scene.write_text(scene_text(snapshot, width, height, keys, output_file), encoding='utf-8')
    targets = {key: folder / ('%s-%s.exr' % (name, key)) for key in keys}
    return [(tool, arguments(snapshot, scene, beauty, inputs, targets), targets[keys[-1]])], targets


def channel(entity):
    """The channel a display filter's picture has in a render's EXR: its item's name (rdla), R, G and B under it."""
    return str(entity['name']).replace(',', ' ')


def saved_steps(runtime, snapshot, width, height, denoised, inputs, base, output_file):
    """For a render saved to a file with the denoiser on: the steps that add each display filter's picture made over
    the denoised beauty to the denoised file, under the channels it has in the render's own (the render's own keeps
    them as MoonRay made them). [(program, arguments, file made, the denoised file to keep should it fail)], or [].
    denoised is the file the denoiser's steps end with, inputs the file MoonRay writes the filters' other inputs to."""
    keys = remade(snapshot, others=True)
    tool = program(runtime)
    if not keys or tool is None:
        return []
    base = Path(base)
    made = steps(runtime, snapshot, width, height, denoised, inputs, base.parent, keys, output_file, base.name + '.denoised')
    if made is None:
        return []
    jobs, targets = made
    named = {entities.filter_key(entity): entity for entity in entities.display_filters(snapshot)}
    whole = base.with_suffix('.denoised-filters.exr')
    args = ['--no-autopremult', str(denoised)]
    for key in keys:
        layer = channel(named[key])
        args += [str(targets[key]), '--ch', 'R,G,B', '--chnames', ','.join('%s.%s' % (layer, c) for c in 'RGB'), '--chappend']
    merge = (Path(runtime) / 'oiiotool.exe', args + ['-d', 'float', '-o', str(whole)], whole)
    return [job + (Path(denoised),) for job in jobs + [merge]]


def size(path):
    """A picture's width and height, from its header (EXR or PFM), or None."""
    try:
        with open(str(path), 'rb') as stream:
            head = stream.read(65536)
    except OSError:
        return None
    if head[:2] in (b'PF', b'Pf'):
        try:
            width, height = head.split(b'\n', 2)[1].split()[:2]
            return int(width), int(height)
        except (IndexError, ValueError):
            return None
    if head[:4] != b'\x76\x2f\x31\x01':
        return None
    # The header's attributes: name, type, size, value; dataWindow is a box2i (xMin, yMin, xMax, yMax).
    import struct
    at = 8
    while at < len(head) and head[at] != 0:
        name_end = head.index(b'\0', at)
        type_end = head.index(b'\0', name_end + 1)
        length = struct.unpack_from('<i', head, type_end + 1)[0]
        value = type_end + 5
        if head[at:name_end] == b'dataWindow' and length == 16:
            x0, y0, x1, y1 = struct.unpack_from('<4i', head, value)
            return x1 - x0 + 1, y1 - y0 + 1
        at = value + length
    return None
