# Procedural settings that need a switch

Some settings of Modo's Enhance: Modo textures do nothing until another setting is turned on or set. Modo's form does
not say so. Here is each one, as MoonRay, XPU2 and MoonLightIPR draw them; a render that changes such a setting while
its switch is off names it in its notices.

The most common:

- **Magnitude** (the texture's noise): its **Seed, Octaves, Scale and Detail** take effect only once Magnitude is other than 0.
- **Fractalize** (Cellular, Crackle and others): **Octaves, Frequency and Increment** take effect only with Fractalize on.

| Texture | Settings | Take effect only with |
|---|---|---|
| Geometric - Box | Detail, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Circular | Detail, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Corners | Detail, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Cubic | Detail, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Dimples | Detail, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Grid | Detail, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Iris | Detail, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Linear | Detail, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Polygon | Detail, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Radial | Detail, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Ring | Detail, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - RndLinear | Detail, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Spiral | Detail, Octaves, Scale, Seed | Magnitude other than 0 |
| Geometric - Star | Detail, Octaves, Scale, Seed | Magnitude other than 0 |
| Noise - VectorBozo | Frequency, Octaves | Fractalize on |
| Organic - Cellular | Frequency, Increment, Octaves | Fractalize on |
| Organic - Crackle | Octaves | Fractalize on |
| Organic - Fire | Speed | Time other than 0 |
| Panels - Peel | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Panels - Plates | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Panels - RivetRust | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Panels - Rivets | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Panels - Rust | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Panels - Smear | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Basket | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Basket | Thread A Freq | Thread A Amp other than 0 |
| Tiles - Basket | Thread B Freq | Thread B Amp other than 0 |
| Tiles - BathTile | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Bricks | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Checks | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Cornerless | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Cubes | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - DashLine | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - DiamondDeck | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - FishScales | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - HexTile | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Lattice1 | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Lattice2 | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Lattice3 | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Mosaic | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - OctTile | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Parquet | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Paving | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Plaid | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Planks | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Ribs | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Shingles | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Spots | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Stamped | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Tacos | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - TarTan | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Tiler | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - TriChecks | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - TriHexes | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - TriTile | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |
| Tiles - Wall | Detail, Noise Seed, Octaves, Scale | Magnitude other than 0 |

Found by the wiring test's effect check (2026-12-01): each setting changed in turn through the pattern code all three engines share, and again with each switch turned over.
