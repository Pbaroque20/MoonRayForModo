"""Procedural settings that take effect only once another is set (the render notice, layers.collect), as the
wiring test's effect check found them through modo_patterns.h: each Enhance: Modo texture, each of its settings that
does nothing until another is set, with Modo's defaults. Made by tools/soak/make_procedural_switches.py from the
check's results; docs/PROCEDURAL_SWITCHES.md lists the same."""

# Switches that are on or off; the rest count once they are other than Modo's default (Magnitude above 0, Octaves above 1).
TOGGLES = ('Fractalize', 'Regions', 'Absolute', 'Stagger', 'Full3D')
# kind -> {setting: (the setting it waits on, the setting's Modo default, that one's Modo default)}
NEEDS = {
    'cellular': {
        'ampRatio': ('freqs', 0.5, 1.0),
        'freqRatio': ('freqs', 2.0, 1.0),
    },
    'noise': {
        'ampRatio': ('type', 0.5, '=fractal|turbulence'),
        'freqRatio': ('type', 2.0, '=fractal|turbulence'),
        'freqs': ('type', 4.0, '=fractal|turbulence'),
    },
    'val.Geometric_Box.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Circular.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Corners.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Cubic.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Dimples.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Grid.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Iris.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Linear.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Polygon.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Radial.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Ring.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_RndLinear.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Spiral.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Geometric_Star.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Magnitude', 500.0, 0.0),
    },
    'val.Noise_MarbleVein.RJJ': {
        'Frequency': ('Octaves', 2.0, 1.0),
        'Increment': ('Octaves', 0.5, 1.0),
    },
    'val.Noise_VectorBozo.RJJ': {
        'Frequency': ('Fractalize', 1.0, 0.0),
        'Octaves': ('Fractalize', 4.0, 0.0),
    },
    'val.Organic_ArtDeco.RJJ': {
        'Frequency': ('Octaves', 2.0, 0.0),
        'Increment': ('Octaves', 0.5, 0.0),
    },
    'val.Organic_Caustic.RJJ': {
        'Frequency': ('Octaves', 2.0, 1.0),
        'Increment': ('Octaves', 0.5, 1.0),
    },
    'val.Organic_Cellular.RJJ': {
        'Frequency': ('Fractalize', 2.0, 0.0),
        'Increment': ('Fractalize', 0.5, 0.0),
        'Octaves': ('Fractalize', 3.0, 0.0),
    },
    'val.Organic_Crackle.RJJ': {
        'Fractalize': ('Octaves', 0.0, 1.0),
        'Octaves': ('Fractalize', 1.0, 0.0),
    },
    'val.Organic_Electric.RJJ': {
        'Frequency': ('Octaves', 2.0, 0.0),
        'Increment': ('Octaves', 0.5, 0.0),
    },
    'val.Organic_Fire.RJJ': {
        'Speed': ('Time', 1.0, 0.0),
    },
    'val.Organic_Wires.RJJ': {
        'Frequency': ('Octaves', 2.0, 1.0),
        'Increment': ('Octaves', 0.5, 1.0),
    },
    'val.Panels_Peel.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'PeelWidth': ('NoiseType', 0.5, '=Lattice|Value'),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Panels_Plates.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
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
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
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
    'val.Skins_Camo.RJJ': {
        'Gain': ('Levels', 0.5, 3.0),
    },
    'val.Skins_Crumpled.RJJ': {
        'Gain': ('Levels', 0.5, 3.0),
    },
    'val.Skins_Disease.RJJ': {
        'Frequency': ('Octaves', 8.0, 1.0),
        'Increment': ('Octaves', 0.9, 1.0),
    },
    'val.Skins_Pastella.RJJ': {
        'Gain': ('Levels', 0.5, 3.0),
    },
    'val.Space_Nurnies.RJJ': {
        'Frequency': ('Octaves', 2.0, 0.0),
        'Increment': ('Octaves', 0.5, 0.0),
    },
    'val.Tiles_Basket.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'ThreadAFreq': ('ThreadAAmp', 0.0, 0.0),
        'ThreadBFreq': ('ThreadBAmp', 0.0, 0.0),
    },
    'val.Tiles_BathTile.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Regions', 500.0, 0.0),
        'Stagger': ('Regions', 0.0, 0.0),
    },
    'val.Tiles_Bricks.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Regions', 500.0, 0.0),
    },
    'val.Tiles_Checks.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Regions', 500.0, 0.0),
    },
    'val.Tiles_Cornerless.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Regions', 500.0, 0.0),
    },
    'val.Tiles_Cubes.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_DashLine.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_DiamondDeck.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_FishScales.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Regions', 500.0, 0.0),
    },
    'val.Tiles_HexTile.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Regions', 500.0, 0.0),
    },
    'val.Tiles_Lattice1.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Lattice2.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Lattice3.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Mosaic.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_OctTile.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Regions', 500.0, 0.0),
        'Stagger': ('Regions', 0.0, 0.0),
    },
    'val.Tiles_Parquet.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Regions', 500.0, 0.0),
    },
    'val.Tiles_Paving.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Plaid.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Planks.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Ribs.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Regions', 500.0, 0.0),
    },
    'val.Tiles_Shingles.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Regions', 500.0, 0.0),
    },
    'val.Tiles_Spots.RJJ': {
        'Bias': ('Regions', 0.5, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'Gain': ('Regions', 0.5, 0.0),
        'Magnitude': ('Regions', 0.0, 0.0),
        'Seed': ('Regions', 500.0, 0.0),
        'Stagger': ('Regions', 0.5, 0.0),
        'XRepeats': ('Regions', 1.0, 0.0),
        'YRepeats': ('Regions', 1.0, 0.0),
    },
    'val.Tiles_Stamped.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Regions', 500.0, 0.0),
        'Stagger': ('Regions', 0.0, 0.0),
    },
    'val.Tiles_Tacos.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Regions', 500.0, 0.0),
    },
    'val.Tiles_TarTan.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_Tiler.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Regions', 500.0, 0.0),
    },
    'val.Tiles_TriChecks.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Regions', 500.0, 0.0),
    },
    'val.Tiles_TriHexes.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.Tiles_TriTile.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
        'Seed': ('Regions', 500.0, 0.0),
    },
    'val.Tiles_Wall.RJJ': {
        'Detail': ('Magnitude', 1.0, 0.0),
        'Distrib': ('Regions', 1.0, 0.0),
        'NoiseSeed': ('Magnitude', 500.0, 0.0),
        'NoiseType': ('Magnitude', 'Perlin', 0.0),
        'Octaves': ('Magnitude', 3.0, 0.0),
        'Scale': ('Magnitude', 2.0, 0.0),
    },
    'val.noise.poisson': {
        'ampRatio': ('freqs', 0.5, 1.0),
        'freqRatio': ('freqs', 2.0, 1.0),
    },
}


# Modo's own labels of its classic patterns' channels, where the channel's name is not them.
LABELS = {'freqs': 'Frequencies', 'freqRatio': 'Frequency Ratio', 'ampRatio': 'Amplitude Ratio', 'type': 'Type'}
KINDS = {'noise': 'Noise', 'cellular': 'Cellular', 'checker': 'Checker', 'grid': 'Grid', 'dots': 'Dots', 'wood': 'Wood',
         'weave': 'Weave', 'ripples': 'Ripples', 'val.noise.gabor': 'Gabor Noise', 'val.noise.poisson': 'Poisson Noise'}


def words(name):
    """A channel's name as Modo labels it (NoiseSeed: Noise Seed, ThreadAAmp: Thread A Amp, freqs: Frequencies)."""
    import re
    if name in LABELS:
        return LABELS[name]
    made = ' '.join(re.findall(r'[A-Z]+(?![a-z])|[A-Z]?[a-z]+|[0-9]+', name)) or name
    return made[:1].upper() + made[1:]


def title(kind):
    """An Enhance: Modo texture's name as Modo heads its settings (val.Organic_Cellular.RJJ: Organic - Cellular)."""
    if kind in KINDS:
        return KINDS[kind]
    return kind.replace('val.', '').replace('.RJJ', '').replace('_', ' - ', 1)


def state(switch, switch_default):
    """What the setting waited on must be: Fractalize on, Magnitude other than 0, Octaves above 1, Type Fractal."""
    if isinstance(switch_default, str) and switch_default.startswith('='):
        return '%s %s' % (words(switch), ' or '.join(c.title() for c in switch_default[1:].split('|')))
    if switch in TOGGLES:
        return '%s %s' % (words(switch), 'on' if not switch_default else 'off')
    if switch_default == 0:
        return '%s other than 0' % words(switch)
    return '%s above %g' % (words(switch), switch_default)


def notice(kind, value, label=None):
    """The render notice for a layer of this kind: the settings it changed from Modo's default while what each waits on
    is still as Modo starts it, grouped; None where there are none. value(channel, default) reads the layer."""
    found = {}
    for setting, (switch, default, switch_default) in sorted(NEEDS.get(kind, {}).items()):
        try:
            if isinstance(default, str):
                if str(value(setting, default)) == default:
                    continue
            elif abs(float(value(setting, default)) - default) <= 1e-6:
                continue
            if isinstance(switch_default, str) and switch_default.startswith('='):
                if str(value(switch, '')) in switch_default[1:].split('|'):
                    continue
            elif abs(float(value(switch, switch_default)) - switch_default) > 1e-6:
                continue
        except (TypeError, ValueError):
            continue
        found.setdefault((switch, switch_default), []).append(words(setting))
    if not found:
        return None
    parts = []
    for (switch, switch_default), settings in sorted(found.items()):
        listed = settings[0] if len(settings) == 1 else ', '.join(settings[:-1]) + ' and ' + settings[-1]
        parts.append('%s %s effect only with %s' % (listed, 'takes' if len(settings) == 1 else 'take', state(switch, switch_default)))
    return '%s%s: %s.' % (title(kind), (' (%s)' % label) if label else '', '; '.join(parts))
