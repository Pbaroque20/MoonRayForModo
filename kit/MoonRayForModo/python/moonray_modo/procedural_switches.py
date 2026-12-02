"""Procedural settings that take effect only once another is set (the render notice, layers.collect), as the effect
check found them through modo_patterns.h (2026-12-01): each Enhance: Modo texture, each of its settings that does nothing
until a switch is turned over, with Modo's default for each. Made from the check's results; docs/PROCEDURAL_SWITCHES.md lists
the same."""

# Switches that are on or off; the rest (Magnitude, Time, a thread's amplitude) count once they are not 0.
TOGGLES = ('Fractalize', 'Regions', 'Absolute', 'Stagger')
# kind -> {setting: (switch, setting's Modo default, switch's Modo default)}
NEEDS = {
    'val.Geometric_Box.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Circular.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Corners.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Cubic.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Dimples.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Grid.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Iris.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Linear.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Polygon.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Radial.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Ring.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_RndLinear.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Spiral.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Star.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Noise_VectorBozo.RJJ': {
        'Frequency': ('Fractalize', 1.0, 0.0),
        'Octaves': ('Fractalize', 4.0, 0.0),
    },
    'val.Organic_Cellular.RJJ': {
        'Frequency': ('Fractalize', 2.0, 0.0),
        'Increment': ('Fractalize', 0.5, 0.0),
        'Octaves': ('Fractalize', 3.0, 0.0),
    },
    'val.Organic_Crackle.RJJ': {
        'Octaves': ('Fractalize', 1.0, 0.0),
    },
    'val.Organic_Fire.RJJ': {
        'Speed': ('Time', 1.0, 0.0),
    },
    'val.Panels_Peel.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Panels_Plates.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Panels_RivetRust.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Panels_Rivets.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Panels_Rust.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Panels_Smear.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Basket.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'ThreadAFreq': ('ThreadAAmp', 0.0, 0.0),
        'ThreadBFreq': ('ThreadBAmp', 0.0, 0.0),
    },
    'val.Tiles_BathTile.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Bricks.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Checks.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Cornerless.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Cubes.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_DashLine.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_DiamondDeck.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_FishScales.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_HexTile.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Lattice1.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Lattice2.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Lattice3.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Mosaic.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_OctTile.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Parquet.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Paving.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Plaid.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Planks.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Ribs.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Shingles.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Spots.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Stamped.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Tacos.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_TarTan.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Tiler.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_TriChecks.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_TriHexes.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_TriTile.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Wall.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
}


def words(name):
    """A channel's name as words (NoiseSeed: Noise Seed, ThreadAAmp: Thread A Amp)."""
    import re
    return ' '.join(re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+', name)) or name


def title(kind):
    """An Enhance: Modo texture's name as Modo heads its settings (val.Organic_Cellular.RJJ: Organic - Cellular)."""
    return kind.replace('val.', '').replace('.RJJ', '').replace('_', ' - ', 1)


def notice(kind, value, label=None):
    """The render notice for a layer of this kind: the settings it changed from Modo's default whose switch is still as
    Modo starts it, grouped by switch; None where there are none. value(channel, default) reads the layer."""
    found = {}
    for setting, (switch, default, switch_default) in sorted(NEEDS.get(kind, {}).items()):
        try:
            if abs(float(value(setting, default)) - default) <= 1e-6:
                continue
            if abs(float(value(switch, switch_default)) - switch_default) > 1e-6:
                continue
        except (TypeError, ValueError):
            continue
        found.setdefault(switch, []).append(words(setting))
    if not found:
        return None
    parts = []
    for switch, settings in sorted(found.items()):
        listed = settings[0] if len(settings) == 1 else ', '.join(settings[:-1]) + ' and ' + settings[-1]
        state = ('%s on' % words(switch)) if switch in TOGGLES else ('%s other than 0' % words(switch))
        parts.append('%s %s effect only with %s' % (listed, 'takes' if len(settings) == 1 else 'take', state))
    return '%s%s: %s.' % (title(kind), (' (%s)' % label) if label else '', '; '.join(parts))
