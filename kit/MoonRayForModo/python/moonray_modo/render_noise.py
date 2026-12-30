# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""How noisy a finished render is, and how many samples its pixels had, from what the renderer knows of it.

MoonRay and XPU2 keep every second sample of a pixel apart from the rest ("beauty aux") and stop sampling a pixel once the two
halves agree well enough: that is Target Error. The same comparison made of the finished picture says how noisy it is, in the
same unit, whether it was sampled adaptively or not: over each 8 by 8 pixels, as MoonRay does it (a "spot" here); the noise of a
render is the root mean square over its spots, and the noise at its worst spot.

The Diagnostics show it as a picture as well, in dots finer than a spot (Spots.fine; the user, 2026-12-29: "a bit of a higher-res").

The sums over a picture's dots are XPU2's own, which hands them over as it ends a render (the user, 2026-12-29: "you can add gpu readings
directly"); the geometry adapter reads them out of MoonRay's files (dots.files). Without either, an older XPU2 or no adapter, the kit's image
tool makes them, in a process of its own: a second for 1920 by 1080. Nothing of Modo's or Qt's."""
import array
import math
import subprocess
import sys
from pathlib import Path

# The error MoonRay's adaptive sampling compares with Target Error, from the mean of a spot's pixels (its film's own numbers).
UNIT = 64 * 10000 / math.sqrt(64 * ((815.0 * 1967.0) / 4))
SPOT = 8
# How many dots of the pictures stand across a spot, and how many dots a picture has at most. It is looked at in a window: a render of
# 3840 by 2160 has as many spots as one of 1920 by 1080 has such dots.
FINE, MOST = 2, 1 << 18
# What is asked of the renderer, as (channel, result): the samples of each pixel, and the sum of every second one of them.
OUTPUTS = (('weight', 11), ('beauty_aux', 12))
# A render of a fixed number of samples has the second only where MoonRay is told it may be resumed, which it refuses without
# the alpha's as well. It then also writes some of a scene's outputs with more in them (changes_outputs).
RESUMABLE = (('alpha_aux', 14),)
# How XPU2 is asked for the dots themselves (aov_plan.h): an output that is not active, which MoonRay and an older XPU2 pass over. Then the
# file with the others is not written, unless MoonRay renders the scene in XPU2's place.
DOTS = '/modo/readings/dots'


def changes_outputs(outputs):
    """Whether one of these outputs ({key: attributes}) is written otherwise by a render that may be resumed: a light's visibility
    with its two counts, and one that takes the closest sample with its depth."""
    for attributes in outputs.values():
        if attributes.get('result') == 9 or attributes.get('math_filter') == 5:
            return True
    return False


def plan(snapshot, outputs, xpu2=False):
    """How the readings are asked for with a render: 'beside' (two outputs more), 'resumable' (three, and MoonRay told that the
    render may be resumed) or None where they cannot be had without changing one of the render's own outputs."""
    from . import options
    if xpu2 or options.render_values(snapshot.get('render_settings', {}))['sampling_mode'] == 2:
        return 'beside'
    return None if changes_outputs(outputs) else 'resumable'


def tells_noise(how, snapshot, xpu2=False):
    """Whether the readings that came with a render say how noisy it is. MoonRay keeps no second half of a render of a fixed number
    of samples, unless it was told that the render may be resumed: asked of XPU2 beside the picture, and rendered by MoonRay in its
    place, they say how many samples there were and no more."""
    from . import options
    return how == 'resumable' or xpu2 or options.render_values(snapshot.get('render_settings', {}))['sampling_mode'] == 2


def lines(readings):
    """The scene's text for them (rdla): readings is {'file', 'how'}. As the scene variables' part and the outputs' part."""
    how, path = readings['how'], str(readings['file']).replace('\\', '/')
    variables = ['  ["resumable_output"] = true,'] if how == 'resumable' else []
    outputs = []
    for name, result in OUTPUTS + (RESUMABLE if how == 'resumable' else ()):
        outputs += ['RenderOutput("/modo/readings/%s") {' % name, '  ["file_name"] = "%s",' % path, '  ["channel_name"] = "%s",' % name,
                    '  ["channel_format"] = 0,', '  ["compression"] = 1,', '  ["result"] = %d,' % result, '}']
    return variables, outputs


def dots_lines(asked):
    """The scene's text that asks XPU2 for a render's dots: asked is (the file they go to, how many stand across a spot), or None."""
    if not asked:
        return []
    path, fine = asked
    return ['RenderOutput("%s") {' % DOTS, '  ["active"] = false,', '  ["file_name"] = "%s",' % str(path).replace('\\', '/'),
            '  ["channel_name"] = "%d",' % fine, '}']


def fineness(width, height):
    """How many dots stand across a spot in the pictures of a render of this size: one, a dot for a spot, where there is no adapter to work
    them out, or where the spots are many enough."""
    from . import dots
    across, up = (width + SPOT - 1) // SPOT, (height + SPOT - 1) // SPOT
    return FINE if across * up * FINE ** 2 <= MOST and dots.here() else 1


def steps(beauty, readings, width, height, folder, fine=1):
    """The image tool's arguments, and the two small pictures they make, so many dots across a spot: the errors of a dot's pixels with
    how many of them could be compared and the light in the half kept apart, and its samples with how many of its pixels had any."""
    folder = Path(folder)
    half, spots, taken = str(folder / 'half.tif'), str(folder / 'spots.pfm'), str(folder / 'taken.pfm')
    luma = '--chsum:weight=.299,.587,.114'
    across, up = (width + SPOT - 1) // SPOT, (height + SPOT - 1) // SPOT
    # The spots are counted from the picture's lower left corner, as the renderer's tiles are.
    whole = '%dx%d+0-%d' % (across * SPOT, up * SPOT, up * SPOT - height)
    small = ['--crop', whole, '--origin', '+0+0', '--fullpixels', '--resize:filter=box', '%dx%d' % (across * fine, up * fine), '-d', 'float', '-o']
    arguments = [
        str(readings), '--ch', 'weight,weight,weight', '--fixnan', 'black', '--label', 'N',
        # How many of a pixel's samples are in the half kept apart: the whole part of n/2. The tool has nothing that rounds
        # down, but writes whole numbers to the nearest.
        '--mulc', '0.5', '--subc', '0.25', '--divc', '65535', '-d', 'uint16', '-o', half, '--pop',
        '-d', 'float', half, '--mulc', '65535', '--label', 'H', '--pop',
        str(beauty), '--ch', 'R,G,B', '--fixnan', 'black', '--label', 'B', '--pop',
        str(readings), '--ch', 'beauty_aux.R,beauty_aux.G,beauty_aux.B', '--fixnan', 'black', 'N', '--mul', '--label', 'ON', '--pop',
        # The mean of the other samples against the mean of these.
        'B', 'N', '--mul', 'ON', '--sub', 'N', 'H', '--sub', '--div', 'ON', 'H', '--div', '--absdiff', luma,
        'B', luma, '--powc', '0.5', '--div', '--mulc', '%.6f' % UNIT,
        # A pixel of one sample, or of none (outside a region), has nothing to compare.
        'H', '--ch', '0', '--clamp:min=0:max=1', '--label', 'M', '--mul', 'M', '--chappend', 'ON', luma, '--chappend'] + small + [
        spots, '--pop', 'N', '--ch', '0', 'N', '--ch', '0', '--clamp:min=0:max=1', '--label', 'K', '--chappend', 'K', '--chappend'] + small + [taken]
    return arguments, (spots, taken)


def read_spots(path):
    """A small picture steps() makes: its width, its height and its numbers, three a dot, the bottom row first."""
    return _pictures(path, 1)[0]


def _pictures(path, count):
    """So many of them, one after the other in one file."""
    found = []
    with open(str(path), 'rb') as stream:
        for _ in range(count):
            kind = stream.readline().strip()
            width, height = (int(part) for part in stream.readline().split())
            scale = float(stream.readline())
            numbers = array.array('f')
            numbers.frombytes(stream.read(width * height * 12))
            if kind != b'PF' or len(numbers) != width * height * 3:
                raise ValueError('The noise reading is not a picture of three channels')
            if (scale < 0) != (sys.byteorder == 'little'):
                numbers.byteswap()
            found.append((width, height, numbers))
        if stream.read(1):
            raise ValueError('The noise reading is not a picture of three channels')
    return found


class Spots:
    """A render spot by spot, the bottom row first: across and up of them, the noise of each (not a number where it has none to
    tell) and its samples a pixel, of those that had any. size: how many pixels one is across. fine: the same in smaller ones, for its
    pictures (Spots), or None. What is reckoned with a render's noise goes by the spots: they are what its sampling goes by."""
    __slots__ = ('across', 'up', 'noise', 'samples', 'size', 'fine')

    def __init__(self, across, up, noise, samples, size=SPOT, fine=None):
        self.across, self.up, self.noise, self.samples, self.size, self.fine = across, up, noise, samples, size, fine


def by_spot(across, up, spots, taken):
    """The Spots of a render, from the numbers of the two small pictures; None where it has no noise to tell (figures)."""
    if not any(light > 0 for light in spots[2::3]):
        return None
    nothing = float('nan')
    return Spots(across, up, array.array('f', (error / compared if compared > 0 else nothing for error, compared in zip(spots[0::3], spots[1::3]))),
                 array.array('f', (samples / pixels if pixels > 0 else 0.0 for samples, pixels in zip(taken[0::3], taken[1::3]))))


def figures(spots, taken):
    """The noise over all the spots, the noise at the worst one and the samples a pixel, of those that had any: each None where it
    is not known. A pixel of one sample has no noise to tell, and neither has a picture with nothing in the half kept apart: XPU2
    writes one where it was stopped before it knew the halves of most pixels. From the numbers of the two small pictures."""
    squares = count = worst = 0.0
    halves = any(light > 0 for light in spots[2::3])
    for error, compared in zip(spots[0::3], spots[1::3]):
        if not (halves and error == error and compared > 0):
            continue
        noise = error / compared
        squares += noise * noise
        count += 1
        worst = max(worst, noise)
    pixels = sum(taken[1::3])
    return {'noise': math.sqrt(squares / count) if count else None, 'worst': worst if count else None, 'samples': sum(taken[0::3]) / pixels if pixels else None}


def worked_out(across, up, spots, taken, fine=1):
    """The figures of a render with 'spots', its Spots, from the numbers of the two small pictures: across by up dots, fine across a spot."""
    from . import dots
    across, up = across // fine, up // fine
    found = dots.noise(spots, taken, across, up, fine)
    if found is None:
        return dict(figures(spots, taken), spots=by_spot(across, up, spots, taken))
    told, noise, samples, fine_noise, fine_samples, known = found
    smaller = Spots(across * fine, up * fine, fine_noise, fine_samples, SPOT // fine) if fine > 1 else None
    return dict(zip(('noise', 'worst', 'samples'), known), spots=Spots(across, up, noise, samples, fine=smaller) if told else None)


def handed(path, fine):
    """The figures of a render with 'spots', its Spots, from the dots XPU2 made of it (dots_lines), fine across a spot."""
    (across, up, spots), (_, _, taken) = _pictures(path, 2)
    return worked_out(across, up, spots, taken, fine)


def measure(runtime, beauty, readings, width, height, folder, environment=None, started=None):
    """The figures of a render, from its beauty and the file with its readings, with 'spots', its Spots. folder: an empty one of the
    caller's, for what the tool writes. started: told the process, so that it can be ended (a window closed meanwhile)."""
    from . import dots
    fine = fineness(width, height)
    found = dots.files(beauty, readings, width, height, fine)
    if found is not None:
        return worked_out((width + SPOT - 1) // SPOT * fine, (height + SPOT - 1) // SPOT * fine, *found, fine)
    arguments, made = steps(beauty, readings, width, height, folder, fine)
    # Behind whatever the machine is doing: nobody waits for it.
    process = subprocess.Popen([str(Path(runtime) / 'oiiotool.exe')] + arguments, env=environment, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, creationflags=0x08000000 | 0x00004000 if sys.platform == 'win32' else 0)
    if started is not None:
        started(process)
    said = process.communicate()[0]
    if process.returncode or not all(Path(path).is_file() for path in made):
        raise ValueError('The noise could not be worked out: ' + said.decode('utf-8', errors='replace').strip()[-400:])
    (across, up, spots), (_, _, taken) = (read_spots(path) for path in made)
    return worked_out(across, up, spots, taken, fine)
