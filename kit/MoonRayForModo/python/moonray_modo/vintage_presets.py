# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""dwVintageCamera's and dwVintageFilter's presets (the user, 2026-12-24: "we need to now have presets for the vintage
cameras and vintagefilters"), after dwOcean's and the atmospherics' (ocean_presets.py, atmosphere_presets.py): three
Preset popups, each at the head of the settings it sets, undoably, a starting point to change from.

- 'lens' (moonray.lens.preset), dwVintageCamera's Vintage optics: one of its lenses with the aperture, the film's width and
  height and the state of its glass that show what the lens is for. Where the camera stands, its focus, front filters, hood,
  iris angle and exposure are the shot's, and left as they are; so is Lock film gate, the shape of the render (on, the
  picture takes the shape of the preset's film at once). RGB dispersion is left too: no preset is made of it, because even
  the lens that lays red and blue the farthest apart (Lowenthal Telephoto, 44 um on the film toward its sides) shows it as
  two pixels in a picture 1920 wide, for a good deal of coloured noise.
- 'glass' (moonray.glass.preset), dwVintageFilter's Front filter: what is held in front of the lens. It shows where a
  dwVintageCamera names the filter in one of its Front filter slots.
- 'film' (moonray.film.preset), dwVintageFilter's Film: a stock with the exposure, grain and halation of a look. A small
  film is small by its Film width, its grain and halation as large in the picture as they are on so little film. Which
  picture it develops, how the grain moves and its seed are left as they are.

Glass and film are one item's, and each popup leaves the other's settings alone."""
from . import entities


def _lens(prime, aperture, film=(36.0, 24.0), corrected=0.0, haze=0.0, dust=0.0):
    """A lens preset's settings, all of them each time: a preset chosen after another leaves nothing of it."""
    return dict(lens_model=[name for name, _, _ in entities.VINTAGE_PRIMES].index(prime), dof=True, dof_aperture=aperture,
                film_width_aperture=film[0], modo_film_height=film[1], vignette_compensation=corrected, lens_haze=haze, lens_dust=dust)


def _glass(tint=(1.0, 1.0, 1.0), diffusion=0.0, profile=0, thickness=0.0, reflection=1.0, ring=0.0, depth=0.0):
    return dict(transmission=tint, diffusion=diffusion, diffusion_profile=profile, glass_thickness=thickness, glass_spacing=5.0,
                reflection_scale=reflection, ghosts=True, ring_diameter=ring, mount_depth=depth)


BYPASS, WARM, SILVER, PORTRA, EKTAR, GOLD = range(6)  # dwVintageFilter's stocks (vintage/film.py)
STANDARD, BROAD, TIGHT = range(3)                     # and its diffusion profiles


def _film(stock, exposure=0.0, grain=0.025, size=35.0, halation=0.12, spread=150.0, width=0.0):
    return dict(stock=stock, exposure=exposure, grain=grain, grain_size_um=size, halation=halation, halation_um=spread,
                film_width_mm=width, mix=1.0)


# (name, what it is, its settings) for each popup, in its order. The name and what it is show in the popup: ASCII, as the
# forms are.
PRESETS = {
    'lens': (
        ('Swirly Portrait', 'Helios-44-2, 58.6 mm, wide open at f/2: the background swirls around the subject and the corners '
                            'darken.', _lens('Helios-44-2', 2.0)),
        ('Classic Portrait', 'Sonnar, 85 mm at f/2: the background melts away, lit almost evenly into the corners.', _lens('Sonnar', 2.0)),
        ('Victorian Portrait', 'Petzval portrait lens, 100 mm at f/3.5, a little hazy: sharp in the middle, dissolving toward the '
                               'edges.', _lens('Petzval Portrait', 3.5, haze=0.4)),
        ('Available Light', 'JP Fast Gauss, 50 mm wide open at f/1.4: a thin plane of focus, lights as large discs, dark corners.',
         _lens('JP Fast Gauss', 1.4)),
        ('Everyday Fifty', 'DE Extended Gauss, 50 mm at f/5.6, half its falloff corrected: a plain, sharp normal lens.',
         _lens('DE Extended Gauss', 5.6, corrected=50.0)),
        ('Street', 'JP Retrofocus, 35 mm at f/8: a wide view, nearly all of it in focus.', _lens('JP Retrofocus', 8.0)),
        ('Landscape', 'Dagor, 32 mm at f/16, most of its falloff corrected: sharp from near to far.', _lens('Dagor', 16.0, corrected=75.0)),
        ('Aerial Survey', 'Topogon, 24 mm at f/6.3, made for mapping from the air: very wide, its corners three stops darker.',
         _lens('Topogon', 6.3)),
        ('Long Lens', 'Lowenthal telephoto, 135 mm at f/4.5: near and far drawn together, a soft background.',
         _lens('Lowenthal Telephoto', 4.5)),
        ('Folding Camera', 'Tessar, 50 mm at f/4.5, with the light haze and dust of an old uncoated lens.',
         _lens('Tessar', 4.5, haze=0.6, dust=0.2)),
        ('Twin-Lens Reflex', 'US TLR Triplet, 85 mm at f/3.5 on 6 x 6 roll film (56 x 56 mm): turn on Lock film gate for a square '
                             'picture.', _lens('US TLR Triplet', 3.5, film=(56.0, 56.0))),
        ('Super 35 Cinema', 'JP Double Gauss, 55 mm at f/2.8 on a 24.9 x 18.7 mm cine frame, half its falloff corrected.',
         _lens('JP Double Gauss', 2.8, film=(24.9, 18.7), corrected=50.0)),
        ('Attic Find', 'Heliar, 75 mm at f/3.5, never cleaned: haze and dust lie over the picture and turn its blacks grey. '
                       'Noisier: use more samples.', _lens('Heliar', 3.5, haze=10.0, dust=3.0)),
    ),
    'glass': (
        ('No Glass', 'Nothing in front of the lens.', _glass()),
        ('Light Diffusion', 'A few fine particles in the glass: a gentle glow around lights.', _glass(diffusion=1.0)),
        ('Soft Focus', 'A strong diffuser: a glow over the whole picture, detail kept beneath it.', _glass(diffusion=4.0)),
        ('Mist', 'Finer particles that scatter wide: contrast falls and shadows lift, as in thin fog.', _glass(diffusion=8.0, profile=BROAD)),
        ('Halos', 'Coarser particles that scatter close: tight halos around lights, the rest left clear.', _glass(diffusion=8.0, profile=TIGHT)),
        ('Warm Diffusion', 'Amber glass that diffuses: warm skin, glowing lights.', _glass(tint=(1.0, 0.89, 0.70), diffusion=2.5)),
        ('Warming', 'Pale amber glass: takes the blue out of shade and overcast light.', _glass(tint=(1.0, 0.92, 0.78))),
        ('Cooling', 'Pale blue glass: lamplight nearer white, daylight colder.', _glass(tint=(0.78, 0.89, 1.0))),
        ('Yellow for Black and White', 'With a black and white film: blue skies a little darker, clouds clearer. Takes 0.2 stops of light.',
         _glass(tint=(1.0, 0.90, 0.15))),
        ('Orange for Black and White', 'With a black and white film: dark skies, bright skin and brick. Takes 0.9 stops of light: '
                                       "raise the film's Exposure by as much.", _glass(tint=(1.0, 0.45, 0.05))),
        ('Red for Black and White', 'With a black and white film: skies almost black, red things almost white. Takes 1.6 stops of light: '
                                    "raise the film's Exposure by as much.", _glass(tint=(1.0, 0.08, 0.02))),
        ('Uncoated Glass', 'A plain 2 mm plate without coating: faint ghosts of very bright lights, such as headlamps at night.',
         _glass(thickness=2.0)),
        ('Step-Down Ring', 'A 26 mm ring in front of the lens, no glass in it: darker corners, and lights cut to lemon shapes toward them.',
         _glass(ring=26.0, depth=20.0)),
    ),
    'film': (
        ('Warm Negative', 'A made-up colour film: warm, gentle contrast, fine grain.', _film(WARM)),
        ('Soft Portrait', 'Portra 400 a stop over, as many portrait photographers expose it: open shadows, pale soft colour.',
         _film(PORTRA, exposure=1.0, grain=0.02, size=30.0, halation=0.10)),
        ('Vivid Landscape', 'Ektar 100: deeper colour than Portra or Gold, very fine grain.',
         _film(EKTAR, grain=0.012, size=20.0, halation=0.06, spread=120.0)),
        ('Family Album', 'Gold 200, a little over: yellow warmth, visible grain, a glow around lights.',
         _film(GOLD, exposure=0.3, grain=0.04, size=40.0, halation=0.18)),
        ('Neon Night', 'Portra 400 with nothing on its back to stop the light: red glows around every lamp and sign.',
         _film(PORTRA, exposure=0.5, grain=0.05, size=45.0, halation=0.6, spread=260.0)),
        ('Super 8 Home Movie', 'Gold 200 on a 5.8 mm wide frame: grain and glow as large as on film so small.',
         _film(GOLD, exposure=0.3, grain=0.07, size=14.0, halation=0.25, spread=50.0, width=5.8)),
        ('Fine Silver', 'Black and white: smooth tones, hardly any grain.', _film(SILVER, grain=0.012, size=25.0, halation=0.05, spread=120.0)),
        ('Reportage', 'Black and white pushed in the developer: brighter, with coarse grain.',
         _film(SILVER, exposure=0.7, grain=0.09, size=50.0, halation=0.15)),
        ('16 mm Newsreel', 'Black and white on a 10.3 mm wide frame: coarse grain, glowing lights.',
         _film(SILVER, exposure=0.3, grain=0.08, size=18.0, halation=0.25, spread=70.0, width=10.3)),
        ('No Film', 'The picture as the camera gives it: for a filter that is only glass.', _film(BYPASS)),
    ),
}
# Each popup's class, command (lxserv/moonray_vintage_presets.py) and the group of its form it heads.
CLASSES = {'lens': 'VintageCamera', 'glass': 'VintageFilter', 'film': 'VintageFilter'}
COMMANDS = {'lens': 'moonray.lens.preset', 'glass': 'moonray.glass.preset', 'film': 'moonray.film.preset'}
GROUPS = {'lens': 'Vintage optics', 'glass': 'Front filter', 'film': 'Film'}
_LEAVES = {'lens': 'Its focus, front filters, hood, exposure, RGB dispersion and Lock film gate are left as they are.',
           'glass': 'It shows where a *dwVintageCamera names this filter as a front filter; the film below is left as it is.',
           'film': "The preview shows the film in this filter's buffer, in plain sRGB whatever the view. The glass, film input, grain motion "
                   'and seed are left as they are.'}


def names(kind):
    return [name for name, _, _ in PRESETS[kind]]


def internal(name):
    """A preset's name for Modo's commands. Never a number first: Modo could take '16_mm_newsreel' for entry 16."""
    made = name.lower().replace(' ', '_').replace('-', '_')
    return 'film_' + made if made[0].isdigit() else made


def described(kind, name):
    return next(text for preset, text, _ in PRESETS[kind] if preset == name)


def values(kind, name):
    """A preset's settings, by attribute."""
    return dict(next(settings for preset, _, settings in PRESETS[kind] if preset == name))


def channels(kind, name):
    """A preset as the item's channels: (channel, value) each, a colour as its three channels."""
    spec = entities.catalog()[CLASSES[kind]]['attributes']
    held = []
    for key, value in values(kind, name).items():
        made = spec[key]['type']
        base = entities.CHANNEL_PREFIX + key
        if made in entities.VECTORS:
            held += [(base + suffix, float(part)) for suffix, part in zip(entities.VECTORS[made][1:], value)]
        elif made == 'Bool':
            held.append((base, bool(value)))
        elif made in ('Int', 'Long'):
            held.append((base, int(value)))
        else:
            held.append((base, float(value)))
    return held


def matching(kind, read):
    """The preset an item's settings are (read(channel) gives its channel's value), or None: changed since, they are its own."""
    for name in names(kind):
        try:
            if all(abs(float(read(channel)) - float(value)) < 1e-4 for channel, value in channels(kind, name)):
                return name
        except (TypeError, ValueError, KeyError, LookupError, AttributeError, RuntimeError):
            continue
    return None


def tip(kind):
    """The popup's tooltip: what the presets do and what they leave alone."""
    what = {'lens': 'a lens with the aperture, film size and glass to try it with', 'glass': 'what is held in front of the lens',
            'film': 'a film stock with its exposure, grain and halation'}[kind]
    return ('A starting point: %s, set below at once (one undo). %s Change any setting after; the popup then shows Custom.'
            % (what, _LEAVES[kind]))
