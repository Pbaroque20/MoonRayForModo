# Procedural settings that need a switch

Some settings of Modo's Enhance: Modo textures do nothing until another setting is turned on or set. Modo's form does
not say so. Here is each one, as MoonRay, XPU2 and MoonLightIPR draw them; a render that changes such a setting while
what it waits on is still at its default names it in its notices.

The most common:

- **Magnitude** (the texture's noise): its **Seed, Octaves, Scale and Detail** take effect only once Magnitude is other than 0.
- **Fractalize** (Cellular and others): **Octaves, Frequency and Increment** take effect only with Fractalize on.
- **Octaves**: where a texture starts with one, its **Frequency and Increment** take effect only with Octaves above 1.

| Texture | Settings | Take effect only with |
|---|---|---|
| Cellular | Amplitude Ratio, Frequency Ratio | Frequencies above 1 |
| Noise | Amplitude Ratio, Frequency Ratio, Frequencies | Type Fractal or Turbulence |
| Geometric - Box | Detail, Noise Type, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Circular | Detail, Noise Type, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Corners | Detail, Noise Type, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Cubic | Detail, Noise Type, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Dimples | Detail, Noise Type, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Grid | Detail, Noise Type, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Iris | Detail, Noise Type, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Linear | Detail, Noise Type, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Polygon | Detail, Noise Type, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Radial | Detail, Noise Type, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Ring | Detail, Noise Type, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - RndLinear | Detail, Noise Type, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Spiral | Detail, Noise Type, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Star | Detail, Noise Type, Octaves, Scale, Seed | Magnitude other than 0 |
| Noise - MarbleVein | Frequency, Increment | Octaves above 1 |
| Noise - VectorBozo | Frequency, Octaves | Fractalize on |
| Organic - ArtDeco | Frequency, Increment | Octaves other than 0 |
| Organic - Caustic | Frequency, Increment | Octaves above 1 |
| Organic - Cellular | Frequency, Increment, Octaves | Fractalize on |
| Organic - Crackle | Octaves | Fractalize on |
| Organic - Crackle | Fractalize | Octaves above 1 |
| Organic - Electric | Frequency, Increment | Octaves other than 0 |
| Organic - Fire | Speed | Time other than 0 |
| Organic - Wires | Frequency, Increment | Octaves above 1 |
| Panels - Peel | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Panels - Peel | Peel Width | Noise Type Lattice or Value |
| Panels - Plates | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Panels - RivetRust | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Panels - Rivets | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Panels - Rust | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Panels - Smear | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Skins - Camo | Gain | Levels above 3 |
| Skins - Crumpled | Gain | Levels above 3 |
| Skins - Disease | Frequency, Increment | Octaves above 1 |
| Skins - Pastella | Gain | Levels above 3 |
| Space - Nurnies | Frequency, Increment | Octaves other than 0 |
| Tiles - Basket | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Basket | Thread A Freq | Thread A Amp other than 0 |
| Tiles - Basket | Thread B Freq | Thread B Amp other than 0 |
| Tiles - BathTile | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - BathTile | Distrib, Seed, Stagger | Regions on |
| Tiles - Bricks | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Bricks | Distrib, Seed | Regions on |
| Tiles - Checks | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Checks | Distrib, Seed | Regions on |
| Tiles - Cornerless | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Cornerless | Distrib, Seed | Regions on |
| Tiles - Cubes | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - DashLine | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - DiamondDeck | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - FishScales | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - FishScales | Distrib, Seed | Regions on |
| Tiles - HexTile | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - HexTile | Distrib, Seed | Regions on |
| Tiles - Lattice1 | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Lattice2 | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Lattice3 | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Mosaic | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Mosaic | Distrib | Regions on |
| Tiles - OctTile | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - OctTile | Distrib, Seed, Stagger | Regions on |
| Tiles - Parquet | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Parquet | Distrib, Seed | Regions on |
| Tiles - Paving | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Paving | Distrib | Regions on |
| Tiles - Plaid | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Planks | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Planks | Distrib | Regions on |
| Tiles - Ribs | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Ribs | Distrib, Seed | Regions on |
| Tiles - Shingles | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Shingles | Distrib, Seed | Regions on |
| Tiles - Spots | Bias, Distrib, Gain, Magnitude, Seed, Stagger, X Repeats, Y Repeats | Regions on |
| Tiles - Stamped | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Stamped | Distrib, Seed, Stagger | Regions on |
| Tiles - Tacos | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Tacos | Distrib, Seed | Regions on |
| Tiles - TarTan | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Tiler | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Tiler | Distrib, Seed | Regions on |
| Tiles - TriChecks | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - TriChecks | Distrib, Seed | Regions on |
| Tiles - TriHexes | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - TriTile | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - TriTile | Distrib, Seed | Regions on |
| Tiles - Wall | Detail, Noise Seed, Noise Type, Octaves, Scale | Magnitude other than 0 |
| Tiles - Wall | Distrib | Regions on |
| Poisson Noise | Amplitude Ratio, Frequency Ratio | Frequencies above 1 |

Found by the Exhaustive Matrix / Combinatorial Testing (`tools/soak/effect_check.py`): each setting changed in turn through the
pattern code all three engines share, and again with each other setting that could hold it back turned on or raised.
