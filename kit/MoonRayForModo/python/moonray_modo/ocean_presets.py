# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""dwOcean's presets (the user, 2026-12-12: "ocean presets for dwOcean so that users aren't lost as to how to use and have
a good starting presets"): the Preset popup at the head of its Ocean settings (moonray.ocean.preset) sets the sea's
settings at once, undoably, a starting point to change from.

The wind sets the sea: its heights are a fully developed sea's for the wind (Pierson-Moskowitz, ocean.py: significant
height 0.21 V^2 / g times Wave Height), so the presets go up Beaufort's scale by the wind (Calm 2.5 m/s to Storm
17 m/s), with the choppiness, foam, swell and roughness of each. Lake and Tropical Lagoon are shallow water (Depth)
under a light wind, their colours their own. Tuned by eye in MoonLightIPR from a camera 4 m above the water
(test-results/ocean-presets). Only the sea's own settings are set: the plane's (Detail, Horizon), the viewport's, its
material and the time are left as they are."""
from . import entities

CLASS = 'OceanPlaneGeometry'
DEEP = (0.004, 0.018, 0.026)    # the item's own water colour: deep open sea
CREST = (0.03, 0.15, 0.12)      # and its crest colour
# (name, what it is, its settings): the popup's order.
PRESETS = (
    ('Calm', 'Glassy water under a light air, over a low swell: sharp reflections and no foam.',
     dict(wind_speed=2.5, wave_height=0.6, choppiness=0.3, small_waves=0.12, wind_alignment=2.0, against_wind=0.3, depth=0.0,
          swell_height=0.5, swell_length=110.0, swell_direction=10.0, foam_threshold=0.1, roughness=0.03,
          water_color=DEEP, crest_color=CREST, crest_start=0.5, tile_size=80.0, cascades=True)),
    ('Light Breeze', 'Small waves with glassy crests (Beaufort 3), a gentle swell beneath.',
     dict(wind_speed=5.0, wave_height=1.0, choppiness=0.8, small_waves=0.05, wind_alignment=2.0, against_wind=0.3, depth=0.0,
          swell_height=0.6, swell_length=120.0, swell_direction=15.0, foam_threshold=0.35, roughness=0.05,
          water_color=DEEP, crest_color=CREST, crest_start=0.5, tile_size=80.0, cascades=True)),
    ('Open Sea', 'A moderate sea (Beaufort 5): waves about 2 m and scattered whitecaps.',
     dict(wind_speed=10.0, wave_height=1.0, choppiness=1.2, small_waves=0.05, wind_alignment=2.0, against_wind=0.3, depth=0.0,
          swell_height=1.0, swell_length=130.0, swell_direction=20.0, foam_threshold=0.62, roughness=0.08,
          water_color=DEEP, crest_color=CREST, crest_start=0.5, tile_size=80.0, cascades=True)),
    ('Rough Sea', 'A strong wind (Beaufort 7): waves about 4 m, steep crests and streaks of foam.',
     dict(wind_speed=14.0, wave_height=1.0, choppiness=1.35, small_waves=0.06, wind_alignment=2.5, against_wind=0.25, depth=0.0,
          swell_height=1.5, swell_length=160.0, swell_direction=20.0, foam_threshold=0.62, roughness=0.11,
          water_color=(0.005, 0.017, 0.022), crest_color=(0.03, 0.13, 0.11), crest_start=0.5, tile_size=80.0, cascades=True)),
    ('Storm', 'A gale (Beaufort 8): high, sharp waves with foam blown along them and grey-green water. Waves stand 6 m or '
              'more: keep the camera well above the water.',
     dict(wind_speed=17.0, wave_height=1.0, choppiness=1.45, small_waves=0.08, wind_alignment=3.0, against_wind=0.2, depth=0.0,
          swell_height=2.5, swell_length=220.0, swell_direction=25.0, foam_threshold=0.6, roughness=0.16,
          water_color=(0.008, 0.016, 0.018), crest_color=(0.04, 0.1, 0.09), crest_start=0.45, tile_size=80.0, cascades=True)),
    ('Long Swell', 'A light wind over a long, high swell from a storm far away: smooth rollers, as before a surf. The '
                   'rollers run along V; turn Swell Direction to face them to the camera.',
     dict(wind_speed=4.0, wave_height=1.0, choppiness=0.8, small_waves=0.04, wind_alignment=2.0, against_wind=0.3, depth=0.0,
          swell_height=3.0, swell_length=140.0, swell_direction=90.0, foam_threshold=0.3, roughness=0.05,
          water_color=DEEP, crest_color=(0.04, 0.18, 0.15), crest_start=0.4, tile_size=80.0, cascades=True)),
    ('Lake', 'A lake in a fresh breeze: short, choppy waves the shore keeps small, greenish water and no swell.',
     dict(wind_speed=8.0, wave_height=0.45, choppiness=1.2, small_waves=0.02, wind_alignment=1.5, against_wind=0.4, depth=6.0,
          swell_height=0.0, swell_length=120.0, swell_direction=0.0, foam_threshold=0.45, roughness=0.06,
          water_color=(0.008, 0.026, 0.012), crest_color=(0.05, 0.13, 0.04), crest_start=0.5, tile_size=40.0, cascades=True)),
    ('Tropical Lagoon', 'Shallow, clear turquoise water in a light breeze.',
     dict(wind_speed=4.5, wave_height=0.7, choppiness=0.8, small_waves=0.02, wind_alignment=2.0, against_wind=0.3, depth=2.0,
          swell_height=0.25, swell_length=60.0, swell_direction=10.0, foam_threshold=0.3, roughness=0.04,
          water_color=(0.02, 0.11, 0.12), crest_color=(0.08, 0.35, 0.3), crest_start=0.4, tile_size=60.0, cascades=True)),
)


def names():
    return [name for name, _, _ in PRESETS]


def described(name):
    return next(text for preset, text, _ in PRESETS if preset == name)


def values(name):
    """A preset's settings, by attribute."""
    return dict(next(settings for preset, _, settings in PRESETS if preset == name))


def channels(name):
    """A preset as the item's channels: (channel, value) each, a colour as its three channels."""
    spec = entities.catalog()[CLASS]['attributes']
    held = []
    for key, value in values(name).items():
        kind = spec[key]['type']
        base = entities.CHANNEL_PREFIX + key
        if kind in entities.VECTORS:
            held += [(base + suffix, float(part)) for suffix, part in zip(entities.VECTORS[kind][1:], value)]
        elif kind == 'Bool':
            held.append((base, bool(value)))
        elif kind in ('Int', 'Long'):
            held.append((base, int(value)))
        else:
            held.append((base, float(value)))
    return held


def matching(read):
    """The preset an item's settings are (read(channel) gives its channel's value), or None: changed since, they are its own."""
    for name in names():
        try:
            if all(abs(float(read(channel)) - float(value)) < 1e-4 for channel, value in channels(name)):
                return name
        except (TypeError, ValueError, KeyError, LookupError, AttributeError, RuntimeError):
            continue
    return None
