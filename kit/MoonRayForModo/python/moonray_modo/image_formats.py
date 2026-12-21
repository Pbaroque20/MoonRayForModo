# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The picture file types the plugin saves: the render's own OpenEXR, and the standard types a picture is passed on in.

MoonRay always writes OpenEXR. A render or an output saved in another type is converted from it by the image tool:
the types that hold a picture to look at (8 and 16 bits a channel) take it as the preview shows it, through the view
transform; those that hold numbers (OpenEXR, 32-bit TIFF) keep the render's own linear values."""
from pathlib import Path

# (what it is called in a file's name, what it is called, its extension, its numbers, whether it holds the picture as
# shown rather than the render's linear values)
FORMATS = (
    ('exr32', 'OpenEXR, 32-bit float (linear)', 'exr', 'float', False),
    ('exr16', 'OpenEXR, 16-bit half (linear)', 'exr', 'half', False),
    ('png8', 'PNG, 8-bit', 'png', 'uint8', True),
    ('png16', 'PNG, 16-bit', 'png', 'uint16', True),
    ('jpg', 'JPEG, 8-bit', 'jpg', 'uint8', True),
    ('tif8', 'TIFF, 8-bit', 'tif', 'uint8', True),
    ('tif16', 'TIFF, 16-bit', 'tif', 'uint16', True),
    ('tif32', 'TIFF, 32-bit float (linear)', 'tif', 'float', False),
    ('tga', 'Targa, 8-bit', 'tga', 'uint8', True),
)
# The extensions each type is known by in a file's name, for the one a file dialog was given.
EXTENSIONS = {'exr': 'exr32', 'png': 'png8', 'jpg': 'jpg', 'jpeg': 'jpg', 'tif': 'tif8', 'tiff': 'tif8', 'tga': 'tga'}


def find(key):
    """A type by its key: (key, label, extension, numbers, shown). Unknown keys are refused."""
    for held in FORMATS:
        if held[0] == key:
            return held
    raise ValueError('Unknown picture type: %s' % key)


def from_path(path, fallback='exr32'):
    """The type a file's name asks for by its extension."""
    return EXTENSIONS.get(Path(path).suffix.lower().lstrip('.'), fallback)


def name_filter():
    """The file dialog's list of types, OpenEXR first."""
    seen, filters = set(), []
    for key, label, extension, numbers, shown in FORMATS:
        if extension in seen:
            continue
        seen.add(extension)
        patterns = ' '.join('*.' + e for e, k in EXTENSIONS.items() if find(k)[2] == extension)
        filters.append('%s (%s)' % (label.split(',')[0], patterns))
    return ';;'.join(filters)


def picture_filters():
    """The file dialog's list for a render's picture: OpenEXR, and each other type by its own name, so that the one
    picked says how many bits as well. Returns (the filter, {its entries: the type each is})."""
    entries = {'OpenEXR (*.exr)': 'exr32'}
    for key, label, extension, numbers, shown in FORMATS:
        if extension != 'exr':
            entries['%s (*.%s)' % (label, extension)] = key
    return ';;'.join(entries), entries


def holds_alpha(key):
    """Whether a type keeps a picture's alpha beside its colour: all but JPEG, and OpenEXR is copied whole."""
    return find(key)[2] in ('png', 'tif', 'tga')


def convert(runtime, key, source, target, display=None, quality=92, alpha=False, background=None):
    """Write the picture of a render saved at source as target, in a type, from its beauty, with its alpha where alpha is
    asked for and the type holds it. background: the render's own file, whose Environment background is taken out where
    it has one (a denoised source has its beauty and alpha alone). Raises RuntimeError where the image tool could not."""
    import subprocess
    from . import native
    runtime = Path(runtime)
    if background and alpha and holds_alpha(key):
        from .composite_output import channel_names
        if BACKGROUND[0] not in channel_names(runtime, background):
            background = None
    done = subprocess.run([str(runtime / 'oiiotool.exe')] + (with_alpha(key, source, target, display, background) if alpha and holds_alpha(key) else arguments(key, 'beauty', source, target, display, quality)),
                          env=native.environment(runtime), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if done.returncode or not Path(target).is_file():
        raise RuntimeError(done.stdout.decode('utf-8', errors='replace')[-300:])
    return Path(target)


BACKGROUND = ('environment_background.R', 'environment_background.G', 'environment_background.B')
BEAUTY = ('R', 'G', 'B')


def without_environment(parts, source, target, background=None):
    """The image tool's arguments that rewrite a render's OpenEXR premultiplied, as the type is read (After Effects, Nuke):
    in the part that holds the beauty with its alpha (R, G, B and A), its colour less the Environment background, at
    least 0, so that its colour goes to 0 with its alpha. Every other channel, part, data type, the header and the
    compression stay as they were; the Environment background stays as its own channels, for a compositor to lay the sky
    back. parts: each part's (name, data type) (composite_output.channel_layout). background: where the Environment
    background is when the file has none of its own (a denoised copy holds R, G, B and A alone), as (file, part, its three
    channels). None where there is nothing to take out.

    MoonRay's beauty holds the environment the camera sees past every surface, and its alpha the surfaces alone: over a
    visible sky a soft edge's colour was part sky (a grey sky: red 7.5 over alpha where the surface's is 2.2), and After
    Effects reading it premultiplied laid that sky over whatever was beneath, a light halo plainest over black."""
    args, changed = ['--no-autopremult'], False
    kinds = []
    for index, part in enumerate(parts):
        names = [name for name, _ in part]
        here = all(name in names for name in BEAUTY + ('A',))
        own = all(name in names for name in BACKGROUND)
        if here and (own or background is not None) and not changed:
            changed = True
            sky = [str(source), '--subimage', str(index), '--ch', ','.join(BACKGROUND)] if own else \
                [str(background[0]), '--subimage', str(background[1]), '--ch', background[2]]
            # Another beauty beside it with its own alpha (Export AOVs' multilayer file: denoised_beauty.R, G, B and A)
            # has the same sky in it, and is taken out the same (the user, 2026-12-09: with Keep environment background
            # off, neither the beauty nor the denoised beauty has the background).
            others = [tuple(prefix + c for c in BEAUTY) for prefix in sorted({name[:-1] for name in names if name.endswith('.A')})
                      if 'beauty' in prefix.lower() and all(prefix + c in names for c in BEAUTY)]
            taken = set(BEAUTY).union(*others)
            rest = [name for name in names if name not in taken]
            args += [str(source), '--subimage', str(index), '--ch', ','.join(BEAUTY)] + sky + ['--chnames', ','.join(BEAUTY), '--sub', '--clamp:min=0']
            for layer in others:
                args += [str(source), '--subimage', str(index), '--ch', ','.join(layer)] + sky + ['--chnames', ','.join(layer), '--sub',
                         '--clamp:min=0', '--chappend']
            args += [str(source), '--subimage', str(index), '--ch', ','.join(rest), '--chappend', '--ch', ','.join(names)]
            # The colour's channels as they were: worked out, they would be written as 32-bit float.
            kinds = [item for name, kind in part for item in ('-d', '%s=%s' % (name, kind))]
        else:
            args += [str(source), '--subimage', str(index)]
        if index:
            args += ['--siappend']
    if not changed:
        return None
    return args + kinds + ['-o', str(target)]


def take_out_environment(runtime, path, background=None, premultiplied=None):
    """A render's OpenEXR saved at path made premultiplied in place (without_environment), where premultiplied says so:
    the OpenEXR alpha chosen where it is saved (Render Animation, Export AOVs). None, nothing chosen (the Render button),
    is Straight, as MoonRay writes it. A Source Override, "Premultiplied OpenEXR alpha", decided it until those windows
    let each save choose (the user, 2026-12-20: "we need to remove that flag because now the user can choose how to
    export via what kind of alpha"). Returns whether it was changed. Raises RuntimeError where the image tool could not;
    the file is then left as it was."""
    import subprocess
    import uuid
    from . import native
    from .composite_output import channel_layout
    if not premultiplied:
        return False
    path = Path(path)
    staged = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp.exr')
    args = without_environment(channel_layout(runtime, path), path, staged, background)
    if args is None:
        return False
    try:
        done = subprocess.run([str(Path(runtime) / 'oiiotool.exe')] + args, env=native.environment(runtime), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=600, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if done.returncode or not staged.is_file():
            raise RuntimeError(done.stdout.decode('utf-8', errors='replace')[-300:])
        staged.replace(path)
    finally:
        if staged.exists():
            staged.unlink()
    return True


def opaque(parts, source, target):
    """The image tool's arguments that rewrite a render's OpenEXR opaque: in the part that holds the beauty with its alpha
    (R, G, B and A), its alpha 1 everywhere and its colour as MoonRay wrote it, the visible environment in it, as the
    render looked while it rendered (Render Animation's Keep the environment background). Every other channel, part,
    data type, the header and the compression stay as they were. None where there is no alpha to fill."""
    args, changed, kinds = ['--no-autopremult'], False, []
    for index, part in enumerate(parts):
        names = [name for name, _ in part]
        if not changed and all(name in names for name in BEAUTY + ('A',)):
            changed = True
            args += [str(source), '--subimage', str(index), '--ch', ','.join('A=1.0' if name == 'A' else name for name in names)]
            kinds = [item for name, kind in part for item in ('-d', '%s=%s' % (name, kind))]
        else:
            args += [str(source), '--subimage', str(index)]
        if index:
            args += ['--siappend']
    if not changed:
        return None
    return args + kinds + ['-o', str(target)]


def keep_environment(runtime, path):
    """A render's OpenEXR saved at path made opaque in place (opaque): the environment kept in its colour, its alpha 1,
    in place of the premultiplied file (take_out_environment). Returns whether it was changed. Raises RuntimeError where
    the image tool could not; the file is then left as it was."""
    import subprocess
    import uuid
    from . import native
    from .composite_output import channel_layout
    path = Path(path)
    staged = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp.exr')
    args = opaque(channel_layout(runtime, path), path, staged)
    if args is None:
        return False
    try:
        done = subprocess.run([str(Path(runtime) / 'oiiotool.exe')] + args, env=native.environment(runtime), stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, timeout=600, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if done.returncode or not staged.is_file():
            raise RuntimeError(done.stdout.decode('utf-8', errors='replace')[-300:])
        staged.replace(path)
    finally:
        if staged.exists():
            staged.unlink()
    return True


def background_of(runtime, path):
    """Where a render's OpenEXR holds its Environment background, as (file, part, its three channels), for a copy of it
    that holds none (without_environment's background); None where it has none."""
    from .composite_output import channel_parts
    for index, names in enumerate(channel_parts(runtime, path)):
        if all(name in names for name in BACKGROUND):
            return (str(path), index, ','.join(BACKGROUND))
    return None


def with_alpha(key, source, target, display=None, background=None, alpha=None, premultiplied=False):
    """The image tool's arguments that write a beauty with its alpha. These types keep colour apart from alpha: the
    render's is divided by it first, in linear, and the view transform then applies to the colour alone. Where the
    alpha is 0 the colour stays as it is. background: a file holding the Environment background, which is taken out
    first: a soft edge is part surface, part visible environment, and alpha counts the surface alone, so that dividing
    the two made the edge flare; or (file, its three channels). Colour where the alpha is 0 is then black.

    alpha: (file, channel) where the alpha is a file of its own, as a preview's outputs are, and the colour is then the
    first three channels of source; otherwise source's R, G, B and A, as the render's own file has them.

    premultiplied: the colour as shown multiplied by the alpha after all that (the preview window's Save Image, a PNG
    with premultiplied alpha): black where nothing was rendered, its edges darkened, as a compositor that takes pictures
    as premultiplied reads them. Stored as it is: the file is told its alpha is not to be multiplied in again. The colour
    is held to what the file can show (0 to 1) first: a bright edge over 1 multiplied by its alpha was more than its
    alpha (a test ball's edges, up to 27 of 255 over), which no premultiplied picture is."""
    key, label, extension, numbers, shown = find(key)
    colour = 'R,G,B' if alpha is None else '0,1,2'
    taken = [str(source), '--ch', 'A'] if alpha is None else [str(alpha[0]), '--ch', str(alpha[1]), '--chnames', 'A']
    if background:
        held, channels = (background, ','.join(BACKGROUND)) if isinstance(background, (str, Path)) else background
        args = ['--no-autopremult', str(source), '--fixnan', 'black', '--ch', colour, '--chnames', 'R,G,B', str(held), '--fixnan', 'black',
                '--ch', channels, '--chnames', 'R,G,B', '--sub', '--clamp:min=0'] + taken + ['--chappend', '--unpremult', '--ch', '0,1,2']
    elif alpha is None:
        args = ['--no-autopremult', str(source), '--fixnan', 'black', '--ch', 'R,G,B,A', '--unpremult', '--ch', '0,1,2']
    else:
        args = ['--no-autopremult', str(source), '--fixnan', 'black', '--ch', colour, '--chnames', 'R,G,B'] + taken + ['--chappend', '--unpremult', '--ch', '0,1,2']
    if shown:
        from .display import arguments as view
        args += view(display or {})
    return args + taken + ['--chappend'] + (['--clamp:min=0:max=1', '--premult'] if premultiplied else []) + [
        '-d', numbers, '--attrib:type=int', 'oiio:UnassociatedAlpha', '1', '-o', str(target)]


def lines_with_alpha(key, source, colour, target, display=None):
    """The image tool's arguments that write a Toon display filter's lines alone (white on black: how much of each pixel
    they cover) as lines of one colour with that cover as their alpha (issue 134): a layer to lay over the beauty. An
    OpenEXR keeps the colour premultiplied, as renders are; PNG, TIFF and Targa the colour itself, through the view, with
    the alpha beside it."""
    key, label, extension, numbers, shown = find(key)
    paint = ','.join('%.6g' % float(c) for c in colour)
    cover = ['--no-autopremult', str(source), '--fixnan', 'black', '--ch', '0', '--clamp:min=0:max=1']
    if extension == 'exr':
        return cover + ['--ch', '0,0,0,0', '--chnames', 'R,G,B,A', '--mulc', paint + ',1', '-d', numbers, '-o', str(target)]
    args = cover + ['--ch', '0,0,0', '--chnames', 'R,G,B', '--mulc', '0', '--addc', paint]
    if shown:
        from .display import arguments as view
        args += view(display or {})
    return args + cover + ['--chnames', 'A', '--chappend', '-d', numbers, '--attrib:type=int', 'oiio:UnassociatedAlpha', '1', '-o', str(target)]


def exr_with_alpha(key, source, alpha, target):
    """The image tool's arguments that write a beauty and its alpha (file, channel) as one OpenEXR: R, G, B and A, the
    colour premultiplied as the render made it."""
    numbers = find(key)[3]
    return [str(source), '--ch', '0,1,2', '--chnames', 'R,G,B', str(alpha[0]), '--ch', str(alpha[1]), '--chnames', 'A', '--chappend',
            '-d', numbers, '-o', str(target)]


def layer_names(key, names, beauty=False):
    """A buffer's channels as a layer of a multilayer OpenEXR: the beauty as R, G, B (and A), the rest under their own
    name, render_albedo's R as albedo.R. A Cryptomatte keeps the names its readers look for."""
    if beauty:
        return ['RGBA'[i] if i < 4 else '%s.%s' % (key, name) for i, name in enumerate(names)]
    return ['%s.%s' % (key, name.rsplit('.', 1)[-1]) for name in names]


def header_arguments(attributes):
    """The image tool's arguments that write string attributes (key, value) into a file's header, word for word: the
    tool otherwise works out anything in braces, and a Cryptomatte's manifest is all braces."""
    attributes = list(attributes)
    if not attributes:
        return []
    return ['--evaloff'] + [item for key, value in attributes for item in ('--sattrib', key, value)] + ['--evalon']


def cryptomatte(source, channels, attributes, target):
    """The image tool's arguments that save a Cryptomatte: channels are (new name, channel) of export_channels, written
    at full precision, with its header (cryptomatte.header), without which no reader takes it for one."""
    if Path(str(target)).suffix.lower() != '.exr':
        raise ValueError('a Cryptomatte is saved as OpenEXR only: its IDs are numbers the other types cannot hold')
    if not channels:
        raise ValueError('the Cryptomatte buffer holds no Cryptomatte channels')
    return ([str(source), '--ch', ','.join('%s=%s' % pair for pair in channels)] + header_arguments(attributes)
            + ['-d', 'float', '-o', str(target)])


def multilayer(key, layers, target, attributes=()):
    """The image tool's arguments that write several buffers into one OpenEXR, each a layer: layers are (file, the
    channels taken from it, their names in the file written, whether they must stay 32-bit float). The beauty's alpha
    is a layer of its own channel, A, after the beauty. attributes, (key, value), go into its header: a Cryptomatte's."""
    numbers = find(key)[3]
    args, kept, written = [], [], set()
    for index, (source, channels, names, exact) in enumerate(layers):
        # A name already written gets the buffer's file name in front, so that no layer hides another.
        names = [name if name not in written else '%s.%s' % (Path(source).stem, name) for name in names]
        written.update(names)
        args += [str(source), '--ch', ','.join(channels), '--chnames', ','.join(names)] + (['--chappend'] if index else [])
        if exact:
            kept += names
    return (args + ['-d', numbers] + [item for name in kept for item in ('-d', '%s=float' % name)] + header_arguments(attributes)
            + ['-o', str(target)])


def linear(key):
    return not find(key)[4]


def arguments(key, kind, source, target, display=None, quality=95):
    """The image tool's arguments that write a buffer of a kind (outputs.display_kind) in a type: as shown, for the types
    of a picture to look at, or its own values, for the linear ones. A Cryptomatte keeps every channel at full
    precision, which only OpenEXR can hold."""
    key, label, extension, numbers, shown = find(key)
    if kind == 'cryptomatte':
        if extension != 'exr':
            raise ValueError('a Cryptomatte is saved as OpenEXR only: its IDs are numbers the other types cannot hold')
        return [str(source), '-d', 'float', '-o', str(target)]
    if not shown:
        if extension == 'exr':
            return [str(source), '-d', numbers, '-o', str(target)]
        return ['--no-autopremult', str(source), '--fixnan', 'black', '--ch', '0,1,2', '-d', numbers, '-o', str(target)]
    from .buffers import conversion
    args = conversion(kind, source, target, display)
    # The display conversion writes 8 bits; the type says how many, and a JPEG how finely.
    at = args.index('-d')
    args[at + 1] = numbers
    if extension == 'jpg':
        args[at:at] = ['--compression', 'jpeg:%d' % max(1, min(100, int(quality)))]
    return args


def frame_arguments(beauty, target, alpha=None, sky=None, premultiplied=False, picture=None):
    """The image tool's arguments (after the tool and --no-autopremult) that write a MoonLightIPR frame in one run:
    beauty (a PFM of its colour), alpha and sky (PFMs of its alpha and Environment background, or None) as one OpenEXR at
    target (R, G, B, A, environment_background.R, G and B), its colour less the background where premultiplied; then, read
    back from it, picture (key, path, display, quality): the picture type asked for, with its alpha (straight, the
    background taken out unless the EXR is premultiplied already) where the type holds it."""
    if premultiplied and alpha is not None and sky is not None:
        args = [str(beauty), str(sky), '--ch', '0,1,2', '--sub', '--clamp:min=0']
    else:
        premultiplied = False
        args = [str(beauty)]
    if alpha is not None:
        args += [str(alpha), '--ch', 'R', '--chnames', 'A', '--chappend']
        if sky is not None:
            args += [str(sky), '--ch', '0,1,2', '--chnames', ','.join(BACKGROUND), '--chappend']
    args += ['-o', str(target)]
    if picture is not None:
        key, shown, display, quality = picture
        if alpha is not None and holds_alpha(key):
            args += with_alpha(key, target, shown, display, background=target if sky is not None and not premultiplied else None)
        else:
            # A type without alpha shows the frame as rendered, the sky in it: from its colour itself, which the EXR's no
            # longer is once premultiplied.
            args += arguments(key, 'beauty', beauty, shown, display, quality)
    return args
