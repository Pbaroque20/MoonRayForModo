# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""What to set for a picture as clean as it needs to be, in no more time than that takes.

Worked out from one finished render (takes.Take): how noisy each of its spots is and how many samples it had (render_noise.Spots).
Noise falls with the square root of the samples, and a render's time grows with them, so that one render says how many samples
every spot of it needs for the noise asked for, what that takes, and which of its settings stood in the way. Measured on renders
of 4, 16 and 64 samples a pixel: the time of an adaptive render came out a tenth to a fifth above what each of them foretold.

How clean a picture has to be is another matter with a denoiser and without one: the preview window asks which is meant.

Plain Python, nothing of Modo's or Qt's: takes_view shows it."""
import math
from . import takes, xpu2_sampling

# The noise to aim for, in Target Error's unit. Without a denoiser: MoonRay's own Target Error, and XPU2's Halt at Noise.
CLEAN = 10.0
# With one, twice that, a quarter of the samples: a denoised picture of this noise stood nearer to a render of 1024 samples a pixel than
# an undenoised one of CLEAN did, but for its noisiest spots (two scenes, OptiX and Open Image Denoise alike).
DENOISED = 20.0
# XPU2 goes on with a part of the picture to half of Halt at Noise, while the parts about it go on (async_adaptive.h, Survive): told to
# stop at 20 it brought two scenes' pictures to 9, at 40 to 15. MoonRay stops a part as soon as it is under Target Error.
HALT = 2.0
# The fewest samples a pixel each takes: MoonRay's Minimum Samples, and XPU2's first look.
LEAST, XPU2_LEAST = 16, 5
# A generation of XPU2's is a number of samples, not as many as a part of the picture lacks.
ROOM = 1.25
# A spot's own reading is one throw of the dice: a render stopped at a noise has one spot in a hundred this much over it.
LEEWAY = 1.25
FEW = 0.02
# How much longer a sample takes in a render that shares them out than the forecast from another render has it.
DEARER = 1.15
# What a change has to save of the time to be worth the asking.
WORTH = 0.8
# From this many lights on, picking a few of them at each point pays (Light Sampling, Adaptive).
MANY_LIGHTS = 16
# A spot this many times as noisy as those round it is a stray bright sample's.
LONE = 4.0


# The Diagnostics' two panes (the user, 2026-12-28: "samples and bounces could share one pane, while the rest could be in other"), and
# what each is about: what is recommended in it (Advice.about), and its sections on the scene (facts.Section.key).
PANES = {'samples': ('samples', 'bounces'), 'scene': ('geometry', 'lights', 'volumes')}


class Advice:
    """One thing to change: the settings that go together ([(setting's key, value as its control has it)]), why, and what is
    expected of it, each None where it cannot be told. (Its noisiest spot is not foretold: that one is chance, and came out up to
    twice what the others are brought to.) about: what it is about, one of those of PANES."""

    def __init__(self, changes, reason, seconds=None, noise=None, about='samples'):
        self.changes, self.reason = list(changes), reason
        self.seconds, self.noise = seconds, noise
        self.about = about


def of(pane, found):
    """Those of some advices that stand in a pane."""
    return [one for one in found if one.about in PANES[pane]]


def mark(one):
    """What tells one advice from the others for its render: what it changes, and to what."""
    return tuple((key, repr(value)) for key, value in one.changes)


def together(chosen):
    """Several advices as the one that is rendered with: of a limit that two of them raise, the higher value. What was expected of each holds
    for that one alone, not for all of them at once."""
    if len(chosen) == 1:
        return chosen[0]
    changes = {}
    for one in chosen:
        for key, value in one.changes:
            changes[key] = max(changes[key], value) if key in changes and not isinstance(value, (bool, str)) else value
    return Advice(changes.items(), '')


def denoises(take):
    """Whether a render's settings have a denoiser over it."""
    return bool(take.settings) and take.settings['denoising']['engine'] != 'off'


def aim(take, denoised):
    """The noise a render is to come to."""
    settings = take.settings
    if take.engine == 'xpu2':
        planned = xpu2_sampling.plan(settings)
        own = planned['noise'] if planned['generations'] else 0.0
        # (Its default is no choice of anyone's.)
        return goal(own / HALT if denoised or own < 0.9 * CLEAN else 0.0, denoised)
    return goal(settings['render']['target_adaptive_error'] if take.sampling[0] == 'Adaptive' else 0.0, denoised)


def _entry(key):
    from . import scene_settings
    return next(entry for entry in scene_settings.FIELDS if entry['key'] == key)


def _group(key):
    from . import scene_settings
    return next(group for group, _, entries in scene_settings.GROUPS for entry in entries if entry['key'] == key)


def friendly(samples):
    """The next of 1, 2, 3, 4, 6, 8, 12, 16, 24 ... as people set them."""
    power = 1
    while power < samples:
        if power > 1 and power * 3 // 2 >= samples:
            return power * 3 // 2
        power *= 2
    return power


def goal(own, denoised):
    """The noise to aim for: the scene's own (own: 0 for none) where it is one for that purpose."""
    if denoised:
        return own if DENOISED <= own <= 4 * DENOISED else DENOISED
    return own if 0 < own <= 1.5 * CLEAN else CLEAN


def forecast(spots, noise, low, high):
    """What a render that stops each spot at this noise comes to, with no fewer samples a pixel than low and no more than high:
    (samples a pixel on average, the noise over its spots). The noise is what is left where high is reached; elsewhere a spot
    stops as soon as it is under it, a little below."""
    total = count = squares = 0.0
    for error, samples in zip(spots.noise, spots.samples):
        if not samples > 0:
            continue
        count += 1
        if not error == error:
            total += low
            continue
        needed = min(high, max(low, samples * (error / noise) ** 2))
        left = error * math.sqrt(samples / needed)
        total += needed
        squares += left * left
    return (total / count, math.sqrt(squares / count)) if count else (0.0, 0.0)


def noisier(spots, noise):
    """The share of a picture's spots that are noisier than this, by more than chance."""
    told = [error for error in spots.noise if error == error]
    return sum(error > noise * LEEWAY for error in told) / len(told) if told else 0.0


def strays(spots):
    """How many spots stand alone, far noisier than those round them: a bright sample here and there (fireflies)."""
    across, up, noise = spots.across, spots.up, spots.noise
    found = 0
    for y in range(1, up - 1):
        for x in range(1, across - 1):
            here = noise[y * across + x]
            if not here > LONE * CLEAN:
                continue
            around = sorted(value for value in (noise[(y + j) * across + x + i] for j in (-1, 0, 1) for i in (-1, 0, 1) if i or j) if value == value)
            if len(around) == 8 and here > LONE * around[4]:
                found += 1
    return found


def _share(part):
    """'most of the picture', 'a third of the picture'."""
    if part >= 0.95:
        return 'The whole picture is'
    if part >= 0.6:
        return 'Most of the picture is'
    if part >= 0.4:
        return 'About half of the picture is'
    if part >= 0.15:
        return 'A part of the picture (%d %%) is' % round(100 * part)
    return 'A small part of the picture (%d %%) is' % max(1, round(100 * part))


def _number(value):
    return takes.number_words(value)


def _denoiser(take, denoised, chosen):
    """The denoiser turned on or off, for what is aimed at: [(key, value)]. chosen: the one to turn on ('optix', 'oidn_cpu')."""
    from . import scene_settings
    if denoised == denoises(take):
        return []
    return [('denoiser', [value for _, value in scene_settings.DENOISERS].index(chosen if denoised else 'off'))]


def _seconds(take, samples):
    """How long a render of this many samples a pixel takes, by this one: samples that go where they are lacking cost a little more."""
    return DEARER * take.seconds * samples / take.samples if take.seconds and take.samples else None


def _wanted(take, noise, halt, few, low, high):
    """Whether a render has to go on for longer, and what one that is brought to this noise comes to: (more, share of it that is too
    noisy, samples a pixel). None for more where it is right as it is."""
    over = noisier(take.spots, noise)
    more = over > few or noisier(take.spots, halt) > FEW
    needed = forecast(take.spots, noise, low, high)[0]
    return (True if more else False if needed < WORTH * take.samples else None), over, needed


def _why(more, over, noise, denoised, stopped):
    """The reason in words. stopped: it was held to its samples, though it was told to go on to a lower noise."""
    if more:
        said = '%s noisier than %s, %s.' % (_share(over), _number(noise), 'as much as a denoiser cleans up well' if denoised else 'the noise of a clean picture')
        return said + (' It ran out of samples before it got there.' if stopped else '')
    if denoised:
        return 'A denoiser makes as good a picture of a noise of %s as of a lower one. This render went on for longer than that takes.' % _number(noise)
    return 'Most of the picture is cleaner than %s, the noise of a clean picture: each part of it can stop as it gets there.' % _number(noise)


def _xpu2(take, denoised, changes):
    """XPU2's Generation Samples and Halt at Noise."""
    settings, spots = take.settings, take.spots
    planned = xpu2_sampling.plan(settings)
    if planned['camera']:
        # (A bake camera, or a pixel sample map: every pixel the same number, Pixel Samples squared.)
        return None
    own, wanted = planned['noise'] if planned['generations'] else 0.0, aim(take, denoised)
    halt = wanted * HALT
    more, over, needed = _wanted(take, wanted, halt, 0.1, XPU2_LEAST, 16384)
    if more is None:
        return None
    # What its samples were worth: a generation's cost more than those every pixel has, and the time is what is kept to.
    held = not own or noisier(spots, own) > FEW
    worth = max(1.0, planned['average'] / take.samples) if held else 1.0
    budget = min(16384, max(16, friendly(needed * worth * ROOM)))
    made = []
    if more and planned['average'] < budget:
        made.append(('xpu2_samples', budget))
    if not own or not 0.9 < own / halt < 1.1:
        made.append(('xpu2_noise', halt))
    if not made:
        return None
    limit = min(16384, max(budget, planned['average'], settings['xpu2_generations'].get('most') or 16 * max(budget, planned['average'])))
    needed, noise = forecast(spots, wanted, XPU2_LEAST, limit)
    return Advice(changes + made, _why(more, over, wanted, denoised, own and own < 1.1 * halt), _seconds(take, needed), noise)


def _moonray(take, denoised, changes):
    """MoonRay's Sampling, Target Error and Minimum and Maximum Samples."""
    render, spots = take.settings['render'], take.spots
    adaptive = take.sampling[0] == 'Adaptive'
    wanted = aim(take, denoised)
    low = min(LEAST, render['min_adaptive_samples']) if adaptive else LEAST
    more, over, needed = _wanted(take, wanted, wanted, FEW, low, 4096)
    if more is None:
        return None
    made = [] if adaptive else [('sampling_mode', 1)]
    if not 0.9 < render['target_adaptive_error'] / wanted < 1.1:
        made.append(('target_adaptive_error', wanted))
    if render['min_adaptive_samples'] > low:
        made.append(('min_adaptive_samples', low))
    # As many as its noisiest spot needs, where it may not have them now.
    most = max((samples * (error / wanted) ** 2 for error, samples in zip(spots.noise, spots.samples) if error == error and samples > 0), default=0.0)
    limit = render['max_adaptive_samples']
    if limit < min(most, 4096):
        limit = min(4096, friendly(most))
        made.append(('max_adaptive_samples', limit))
    if not made:
        return None
    needed, noise = forecast(spots, wanted, low, limit)
    return Advice(changes + made, _why(more, over, wanted, denoised, adaptive and render['target_adaptive_error'] < 1.1 * wanted), _seconds(take, needed), noise)


def recommend(take, denoised, denoiser='optix', cores=0):
    """What to change for a clean picture, best first ([Advice]), and a sentence for where there is nothing to say of it ('' where
    there is). denoised: with a denoiser over it. denoiser: the one this computer is to use. cores: its processor's threads."""
    if take.settings is None:
        return [], ''
    if take.engine not in ('xpu2', 'moonray'):
        # (MoonRay LS says how noisy it is, but takes few samples of its own, whatever Render Settings have.)
        why = 'is a quick look with samples of its own' if take.engine == 'moonray_ls' else 'keeps no reading of its noise'
        return [], '%s %s. Render with MoonRay XPU2 or MoonRay for settings to be recommended.' % (take.name, why)
    if take.measuring:
        return [], 'The noise of this render is being worked out.'
    if take.spots is None or not take.samples:
        return [], take.trouble or 'There is no reading of this picture\'s noise. Press Render for one.'
    settings, render, found = take.settings, take.settings['render'], []
    changes = _denoiser(take, denoised, denoiser)
    note = ''
    if take.engine == 'moonray' and settings['denoising']['smart'] != 'off' and denoised:
        note = 'Smart Render stops this render by itself, once it is clean enough for the denoiser.'
        sampling = None
    else:
        if take.engine == 'moonray' and settings['denoising']['smart'] != 'off':
            changes = changes + [('smart_render', 0)]
        sampling = (_xpu2 if take.engine == 'xpu2' else _moonray)(take, denoised, changes)
    if sampling is not None:
        found.append(sampling)
    elif changes:
        found.append(Advice(changes, 'The picture is clean enough for a denoiser as it is.' if denoised else 'The picture is clean enough without one.',
                            take.seconds, take.noise))
    if take.lights >= MANY_LIGHTS and not render['light_sampling_mode']:
        found.append(Advice([('light_sampling_mode', 1), ('light_sampling_quality', 0.0)],
                            'The scene has %d lights, and each is sampled at every point. Adaptive picks a few by what they add there: about three times as fast on a '
                            'scene of 59 lights, with somewhat different noise.' % take.lights, about='lights'))
    lone = strays(take.spots) if not render['sample_clamping_value'] else 0
    if lone >= 5:
        found.append(Advice([('sample_clamping_value', 10.0)],
                            'There are %d lone bright spots (fireflies), which more samples take long to clear. The clamp holds back the few samples that make them.' % lone))
    if cores and 0 < settings['threads'] < cores:
        found.append(Advice([('threads', 0)], 'The render may use %d of this processor\'s %d threads. 0 uses them all.' % (settings['threads'], cores)))
    if not found and not note:
        note = 'As clean as it needs to be%s, and in no more time than it takes.' % (' for a denoiser' if denoised else '')
    return found, note


def _figures(before, seconds, noise, worst=None):
    """A render's time and noise beside another's, in a sentence or two. before: the other, a take. worst: its noisiest spot's, None
    for a render yet to be made."""
    said = []
    if seconds and before.seconds:
        ratio = seconds / before.seconds
        said.append('about as long, %s' % takes.time_words(seconds) if 0.9 < ratio < 1.1 else '%s instead of %s' % (takes.time_words(seconds), takes.time_words(before.seconds)))
    if noise is not None and before.noise is not None:
        spot = worst is not None and _number(worst) != _number(before.worst)
        said.append(('the same noise, %s' % _number(noise) if _number(noise) == _number(before.noise) else 'noise %s instead of %s' % (_number(noise), _number(before.noise)))
                    + (', at the worst spot %s instead of %s' % (_number(worst), _number(before.worst)) if spot else ''))
    return '; '.join(said)


def expected(take, advice):
    """What is expected of an advice, in a sentence; '' where nothing can be said."""
    said = _figures(take, advice.seconds, advice.noise)
    return 'Expected: %s.' % said if said else ''


def outcome(before, after, advice):
    """What came of it: the render made with what was advised (after) beside the one it was advised for (before)."""
    # (A picture of another size takes another time.)
    said = _figures(before, after.seconds if after.size == before.size else None, after.noise, after.worst)
    if not said:
        return ''
    foreseen = ' About %s was expected.' % takes.time_words(advice.seconds) if advice.seconds and after.seconds and not 0.8 < after.seconds / advice.seconds < 1.25 else ''
    return 'It took %s.%s' % (said, foreseen) if after.seconds and before.seconds and after.size == before.size else 'It has %s.' % said


def lines(take, advice):
    """What an advice changes, as [(setting, its value in the render, the value advised)], in words."""
    from . import scene_settings
    held = apply(take.settings, advice)
    after = scene_settings.complete(held)
    return [(takes.label(_group(key), _entry(key)), takes.words(take.settings, _entry(key)), takes.words(after, _entry(key))) for key, _ in advice.changes]


def apply(stored, advice):
    """A scene's stored settings with what is advised in them; stored is left as it is."""
    from . import scene_settings
    held = scene_settings._clone(stored)
    for key, value in advice.changes:
        scene_settings.put(held, _entry(key), value)
    return held


def made_with(take, advice):
    """Whether a render was made with what was advised."""
    from . import scene_settings
    wanted = scene_settings.complete(apply(take.settings, advice))
    return all(takes.same(scene_settings.get(take.settings, _entry(key)), scene_settings.get(wanted, _entry(key))) for key, _ in advice.changes)
