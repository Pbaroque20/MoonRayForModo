# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""The atmospherics' presets (the user, 2026-12-19: "we need to have presets for the other atmospherics", after dwOcean's,
ocean_presets.py): a Preset popup at the head of dwFogVolume's, dwIceCloud's, dwIridescentCloud's and dwRainVolume's own
settings (moonray.fog.preset, moonray.ice.preset, moonray.iridescent.preset, moonray.rain.preset) sets what the
phenomenon is made of at once, undoably, a starting point to change from.

Each preset is what makes the phenomenon in nature: the droplets' or particles' sizes, how alike they are and how far one
sees through them for fog and haze (their glory, corona and fogbow, or a haze's colour, from the particles' own optics);
the crystals' shape, how they fall and wobble for ice halos; the droplets growing from a cloud's edge to its core for
iridescence; and the rain's rate, or its drops' size and spread, for rainbows. Only those are set: where the item stands
and how big its box is, its sun, Infinite Depth, Hide Drops, Feather and the bake settings are left as they are, and a
dwIridescentCloud's VDB file too."""
from . import entities

# (name, what it is, its settings) for each class: the popup's order.
PRESETS = {
    'FogVolume': (
        ('Thick Fog', 'A dense fog that hides everything past a few dozen metres; any glory is faint.',
         dict(particles=0, droplet_radius=10.0, droplet_spread=0.2, visibility=60.0)),
        ('Morning Fog', 'Radiation fog at dawn: small droplets, a soft glory and corona, 250 m visibility.',
         dict(particles=0, droplet_radius=6.0, droplet_spread=0.15, visibility=250.0)),
        ('Glory and Fogbow', 'A thin, fresh fog of droplets nearly alike: with the sun behind the camera, the glory\'s '
                             'coloured rings about the point opposite the sun and a white fogbow about it.',
         dict(particles=0, droplet_radius=10.0, droplet_spread=0.05, visibility=700.0)),
        ('Mist', 'Thin mist of larger droplets, 1.5 km visibility.',
         dict(particles=0, droplet_radius=15.0, droplet_spread=0.3, visibility=1500.0)),
        ('Desert Dust', 'Dust haze: grey-brown, the sun dimmed and whitened, 3 km visibility.',
         dict(particles=1, droplet_radius=1.5, droplet_spread=0.5, visibility=3000.0)),
        ('Wildfire Smoke', 'Fine smoke: the sun reddened through it, the haze bluish from the side and browner where thick.',
         dict(particles=2, droplet_radius=0.15, droplet_spread=0.4, visibility=2500.0)),
        ('Sea Haze', 'Marine haze of sea salt: grey-white toward the horizon, 12 km visibility.',
         dict(particles=3, droplet_radius=0.8, droplet_spread=0.5, visibility=12000.0)),
        ('Smog', 'Sulfate haze over a city: yellow-brown low down, the sun reddened.',
         dict(particles=4, droplet_radius=0.25, droplet_spread=0.4, visibility=6000.0)),
    ),
    'IceCloudVolume': (
        ('22 Degree Halo', 'A cirrostratus of tumbling compact crystals: the 22 degree ring about the sun, red inside, and '
                           'the faint 46 degree halo.',
         dict(crystal_shape=1.0, shape_spread=0.5, crystal_orientation=0, oriented_share=0.5, wobble=2.0, visibility=5000.0)),
        ('Sundogs', 'Flat plates settling level: bright sundogs either side of the sun, the circumzenithal arc above it with '
                    'a low sun, and the 22 degree halo from the rest.',
         dict(crystal_shape=0.2, shape_spread=0.4, crystal_orientation=1, oriented_share=0.5, wobble=1.5, visibility=5000.0)),
        ('Sun Pillar', 'Plates that wobble as they fall: a column of light above and below a low sun.',
         dict(crystal_shape=0.1, shape_spread=0.3, crystal_orientation=1, oriented_share=0.9, wobble=8.0, visibility=4000.0)),
        ('Tangent Arcs', 'Long columns settling level: arcs touching the 22 degree halo above and below the sun.',
         dict(crystal_shape=3.0, shape_spread=0.3, crystal_orientation=2, oriented_share=0.6, wobble=1.5, visibility=5000.0)),
        ('Halo Display', 'Plates and columns together: sundogs, tangent arcs, the circumzenithal arc and both halos.',
         dict(crystal_shape=1.0, shape_spread=0.8, crystal_orientation=3, oriented_share=0.6, wobble=1.5, visibility=4000.0)),
        ('Thick Cirrus', 'A thicker, whiter ice cloud: the halo faint through it.',
         dict(crystal_shape=1.0, shape_spread=0.5, crystal_orientation=0, oriented_share=0.5, wobble=2.0, visibility=1500.0)),
    ),
    'IridescentCloudVolume': (
        ('Iridescent Edges', 'For any shape, a VDB cloud\'s too: small, alike droplets at the edges growing toward the '
                             'core, so pastel bands follow the cloud\'s edges near the sun.',
         dict(edge_droplet_size=3.0, core_droplet_size=12.0, core_droplet_depth=150.0, droplet_spread=0.05, visibility=1500.0)),
        ('Iridescent Patches', 'Thin altocumulus patches near the sun, their edges in pastel colours.',
         dict(shape=1, edge_droplet_size=4.0, core_droplet_size=12.0, core_droplet_depth=100.0, droplet_spread=0.1, visibility=2000.0,
              patch_width=1000.0, patch_thickness=80.0, patch_size=150.0, coverage=0.5, softness=0.5, stretch=1.5)),
        ('Lenticular', 'Long lens-shaped clouds with smooth edges, coloured along their rims.',
         dict(shape=1, edge_droplet_size=3.0, core_droplet_size=10.0, core_droplet_depth=150.0, droplet_spread=0.05, visibility=1500.0,
              patch_width=2000.0, patch_thickness=120.0, patch_size=500.0, coverage=0.3, softness=0.3, stretch=4.0)),
        ('Thin Veil', 'A wide, thin, almost unbroken veil: soft colours across it near the sun.',
         dict(shape=1, edge_droplet_size=3.0, core_droplet_size=8.0, core_droplet_depth=200.0, droplet_spread=0.08, visibility=4000.0,
              patch_width=2000.0, patch_thickness=40.0, patch_size=300.0, coverage=0.9, softness=0.8, stretch=2.0)),
        ('Pileus Cap', 'A broad cap of tiny droplets over a rising cloud, bright bands of colour across it about the sun.',
         dict(shape=2, edge_droplet_size=1.0, core_droplet_size=2.0, core_droplet_depth=2000.0, droplet_spread=0.05, visibility=1250.0,
              patch_width=3600.0, patch_thickness=300.0, patch_size=400.0, coverage=0.7, softness=0.4, stretch=2.0)),
    ),
    'RainVolume': (
        ('Light Shower', 'Light rain, 1 mm an hour: a faint bow.',
         dict(rain_rate=1.0, density=1.0, drop_radius=0.5, drop_spread=0.3, extinction=0.001, rainbow_bands=0)),
        ('Moderate Rain', 'Moderate rain, 5 mm an hour: a clear bow and the fainter second bow outside it.',
         dict(rain_rate=5.0, density=1.0, drop_radius=0.5, drop_spread=0.3, extinction=0.001, rainbow_bands=0)),
        ('Heavy Downpour', 'Heavy rain, 25 mm an hour: a bright bow in a dense, grey curtain.',
         dict(rain_rate=25.0, density=1.0, drop_radius=0.5, drop_spread=0.3, extinction=0.001, rainbow_bands=0)),
        ('Distant Shower', 'A shower kilometres off, thinned by the distance: the bow over the landscape.',
         dict(rain_rate=5.0, density=0.4, drop_radius=0.5, drop_spread=0.3, extinction=0.001, rainbow_bands=0)),
        ('Supernumerary Bows', 'Drops nearly alike, 0.25 mm: fainter pink and green bows just inside the first.',
         dict(rain_rate=0.0, density=1.0, drop_radius=0.25, drop_spread=0.05, extinction=0.0008, rainbow_bands=0)),
        ('Drizzle', 'Small drops, 0.1 mm: a wider, paler bow.',
         dict(rain_rate=0.0, density=1.0, drop_radius=0.1, drop_spread=0.3, extinction=0.002, rainbow_bands=0)),
        ('Fogbow', 'Fog-sized drops, 0.02 mm: a broad white bow, and a glory about the point opposite the sun.',
         dict(rain_rate=0.0, density=1.0, drop_radius=0.02, drop_spread=0.2, extinction=0.006, rainbow_bands=0)),
    ),
}
# Each class's command (lxserv/moonray_atmosphere_presets.py) and the group of its form the popup heads.
COMMANDS = {'FogVolume': 'moonray.fog.preset', 'IceCloudVolume': 'moonray.ice.preset',
            'IridescentCloudVolume': 'moonray.iridescent.preset', 'RainVolume': 'moonray.rain.preset'}
GROUPS = {'FogVolume': 'Fog', 'IceCloudVolume': 'Ice', 'IridescentCloudVolume': 'Cloud', 'RainVolume': 'Rain'}


def names(cls):
    return [name for name, _, _ in PRESETS[cls]]


def described(cls, name):
    return next(text for preset, text, _ in PRESETS[cls] if preset == name)


def values(cls, name):
    """A preset's settings, by attribute."""
    return dict(next(settings for preset, _, settings in PRESETS[cls] if preset == name))


def channels(cls, name):
    """A preset as the item's channels: (channel, value) each."""
    spec = entities.catalog()[cls]['attributes']
    held = []
    for key, value in values(cls, name).items():
        kind = spec[key]['type']
        base = entities.CHANNEL_PREFIX + key
        if kind == 'Bool':
            held.append((base, bool(value)))
        elif kind in ('Int', 'Long'):
            held.append((base, int(value)))
        else:
            held.append((base, float(value)))
    return held


def matching(cls, read):
    """The preset an item's settings are (read(channel) gives its channel's value), or None: changed since, they are its
    own. A preset that leaves a setting alone (Iridescent Edges, a cloud's shape) matches whatever it is; of two that
    match, the one that sets more."""
    found, most = None, -1
    for name in names(cls):
        try:
            held = channels(cls, name)
            if all(abs(float(read(channel)) - float(value)) < 1e-4 for channel, value in held) and len(held) > most:
                found, most = name, len(held)
        except (TypeError, ValueError, KeyError, LookupError, AttributeError, RuntimeError):
            continue
    return found


def tip(cls):
    """The popup's tooltip: what the presets are and what they leave alone."""
    return ('A starting point: ' + ', '.join(names(cls)[:-1]) + ' or ' + names(cls)[-1] + ' sets what it is made of below at '
            'once (one undo). Where it stands, its size, sun, Infinite Depth and Feather are left as they are. Change any '
            'setting after; the popup then shows Custom.')
