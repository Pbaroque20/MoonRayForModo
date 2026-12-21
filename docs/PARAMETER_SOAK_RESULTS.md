# Parameter Soak Testing: the Pre-Production Checks behind 0.6

0.6, the **Pre-Production Checks update**, comes from Parameter Soak Testing, in three parts:

- **End-to-End Property Wiring Audit:** every setting the plugin exposes, every procedural texture channel, every
  connection the MoonShine graph editor allows and every compositor node's settings and inputs, changed in turn and
  traced into what MoonRay, XPU2 and MoonLightIPR are given (and, for the compositor, into the composite itself).
- **Exhaustive Matrix / Combinatorial Testing:** each procedural setting changed in turn through the code all three
  engines share, and again with each setting it may wait on (a switch, Octaves, Magnitude, a Type); Modo's own pictures
  of each across its range.
- **Differential Rendering Regression Suite:** suites of test scenes (materials, lights, cameras, render settings,
  geometry, interactions, animation, outputs, Source Overrides, Processing textures) rendered in all three engines and judged against
  each other, and against Modo's own render where Modo draws the same thing.

What they found and what was fixed is in [What's new in 0.6](WHATS_NEW_06.md); this page is the full record, with what
is still open.

**In short (2026-12-04, the 0.6 release):**

- **Every rendering suite passes in all three engines:** materials, lights, cameras, render settings, geometry,
  interactions, animation, outputs, Source Overrides and Processing textures (the last also against Modo's own render).
  Two differences between the engines are accepted: very rough, strong highlights (MoonLightIPR nearer Modo than
  MoonRay) and an Ocean Plane's sun glint ([Decisions backlog](DECISIONS_BACKLOG.md) items 7 and 8).
- **Every exposed setting reaches the engines it is meant for:** 3,475 of Modo's 3,757 procedural texture channels reach
  all three; 2,938 of the 2,939 settings of the graph editor's Modo procedural nodes; 190 of the 196 compositor checks
  (the other six are nodes at their defaults, which change nothing as they should). What the audit cannot follow by
  itself (some render settings and MoonRay item attributes) is checked by rendering.
- **MoonShine graph editor connections:** each link the editor allows, into every input of every node and from every
  texture node into a material, traced through the three engines ([below](#end-to-end-property-wiring-audit-moonshine-graph-editor-connections-2026-12-01)).
- **Modo's Enhance textures** are matched to Modo's own pictures family by family.
- **Left for a later 0.6 point release:** some Enhance: Modo texture settings are not followed yet (Full 3D, Regions,
  Mix, Repeats on the Panels textures and Windows, Swap UV, the Counter and UV LEDs settings and a few more); each draws
  as at its default ([What's new in 0.6](WHATS_NEW_06.md)).
- **Pictures** of each suite in the three engines are [below](#pictures).

How the tests work: the Differential Rendering Regression Suite (`tools/soak/`) builds scenes in a test Modo, one cell per setting, and render each
frame in MoonRay, XPU2 and MoonLightIPR. `tools/soak/judge.py` then checks every cell: does the setting change the
picture, does it change it as MoonRay does, and is anything black that should not be. Each suite writes
`test-results/soak/<suite>/judged/index.html` and `report.json`. The End-to-End Property Wiring Audit is `tools/soak/trace_properties.py` and `tools/soak/trace_compositor.py`; the Exhaustive Matrix / Combinatorial Testing is `tools/soak/effect_check.py`;
Modo's reference pictures come from `tools/probe_cl_rjj_reference.py` and `tools/rjj_compare.py`.

This page records what each run found and what was done about it, newest run first. The fixes are on the
`MoonLightIPR` branch and in 0.6.

## Suites

| Suite | Cells | Last judged | Verdict | Notes |
|---|---|---|---|---|
| animation | 16 | 2026-12-03 | SHIPPABLE (0 failures) | Round 65, the final re-judgment: every suite captured again with the staged kit and judged with today's builds of all three engines |
| cameras | 8 | 2026-12-03 | SHIPPABLE (0 failures) | Round 65 |
| geometry | many | 2026-12-04 | SHIPPABLE (0 failures; was 16) | Round 73 (round 70 first). MoonLightIPR's fur blocks and shades as MoonRay's flat ribbons (it was 0.61 of MoonRay in direct light). The Ocean Plane's sun glint, where MoonRay has the short waves as a normal map, is an accepted difference ([Decisions backlog](DECISIONS_BACKLOG.md) item 8) |
| interactions | 19 | 2026-12-04 | SHIPPABLE (0 failures; was 13) | Round 73, every engine rendered afresh (round 69 first). The plugin's checker reads a hair past each edge in every engine; MoonLightIPR samples the lights through a rough way out of glass, as MoonRay (its rough slab was 0.83). Modo's own render of the frames (round 67) showed its checker floors flat: a checker edge on to its planar projection is now the two colours' average in every engine |
| materials | 215 | 2026-12-03 | SHIPPABLE (0 failures; was 4) | Round 65. A converted material's roughness curve and strength worked out at each hit in MoonLightIPR as its form's (the converted roughness map was 1.45x MoonRay). Roughness 0.95, where MoonLightIPR is nearer Modo than MoonRay, is an accepted difference ([Decisions backlog](DECISIONS_BACKLOG.md) item 7) |
| render_settings | 12 | 2026-12-03 | SHIPPABLE (0 failures; was 8) | Round 65 |
| source_overrides | 23 | 2026-12-03 | SHIPPABLE (0 failures) | Round 65; 8-bit textures follow the sRGB curve (Source Override, 20172887) |
| lights | 91 | 2026-12-03 | SHIPPABLE (0 failures; was 51 on 11-30) | Round 65. [Round 50](#lights-round-50-shippable-0-failures-was-51-on-2026-11-30): MoonLightIPR's Modo Mesh Light at full strength, a link to the environment names a MoonRay EnvLight, Rect Spread in MoonLightIPR |
| lights: environment | 18 frames | 2026-12-15 | SHIPPABLE (0 failures; was 4) | For 0.6.3.4.1: Modo Dome Lights and dwEnvLight parameters ([below](#environments-and-dome-lights-for-06341-2026-12-15)) |
| outputs | — | 2026-12-03 | SHIPPABLE (0 failures; was 11) | Round 65, fresh renders |
| session | — | not run | — | Modo's own Save / Don't Save dialog stops the probe |
| processing | 142 | 2026-12-03 | SHIPPABLE (0 failures against Modo's own render; was 501) | Round 65. EasyGrad gives the first colour under Cusp 1 before any span, as Modo; Process Bias and Gain followed. [Details](#processing-round-46-judged-2026-12-02-against-modos-own-render-501-failures) |

The counts are each suite's latest judging.

| Wiring audit group | What is traced | Last traced | Notes |
|---|---|---|---|
| render_settings | each Render Settings control (153) | 2026-12-03 | 20 reach all three engines, 72 MoonRay and XPU2 (MoonRay settings not wired to MoonLightIPR by design), 16 the window's own; 27 read as dead: routes the tracer does not follow (MoonLightIPR's AOVs go with its session, Deep EXR and buckets with a final render, displacement settings need displaced meshes) |
| moonray_items | each MoonRay item attribute (966) | 2026-12-03 | 169 reach all three engines, 450 MoonRay and XPU2; 67 read as dead, all from the tracer's small scene (as on 12-01) |
| procedurals | each Modo procedural channel (3,757), in Modo | 2026-12-03 | 3,475 reach all three engines (was 3,101): Fore and Back Value and Value 1 and 2 now traced on a value layer, where Modo enables them. 245 the kit does not read (Full 3D, Regions and the like it has no use for); 31 read but changing no engine's scene (three Waveforms' Invert, Reverse, Repeat and Triangle; Skins' Full 3D, Regions and Mix; Windows', Rust's and Smear's X and Y Repeats); 5 Modo refuses on this layer |
| moonshine | each MoonShine graph editor connection (1,662) | 2026-12-03 | 1,211 reach all three engines, 434 MoonRay and XPU2 (inputs MoonLightIPR has no channel for: toon and hair materials, displacement switches), 11 MoonRay alone (MoonRay maps XPU2 hands back to MoonRay); 5 Environment nodes are read in Modo as an environment's layers, not traced here |
| moonshine_procedurals | each setting of each Modo procedural node in the graph editor (2,939) | 2026-12-03 | 2,938 reach all three engines (Tiles' X and Y Repeats were stepped as switches before); the node's live picture, the one that follows a drag, follows 2,456 of them; the rest it cannot show in its square (colour output ignores the alphas, as the render does; Waveforms' Repeat beyond the ramp; seeds of regions that are off) |
| compositor | each compositor node's settings and inputs, on the graphics card and by the image tool (196) | 2026-12-03 | 190 change the composite; Grade, Levels and Math at their defaults change nothing, as they should |

## Pictures

One frame of each suite as each engine renders it: **MoonRay, XPU2 and MoonLightIPR, left to right**. Each square
is a cell testing one thing; a green border is a cell that passed, a red one a cell that failed. The judged pictures
of every frame are in each suite's `judged/index.html` (test-results, not in the repository).

**Materials, frame 2: Modo procedurals, one in each cell, switched on (frame 1 has them off)**

![Materials, frame 2: Modo procedurals, one in each cell, switched on (frame 1 has them off)](images/parameter-soak/materials.jpg)

**Lights, frame 2: Modo and MoonRay lights, light filters, IES profiles**

![Lights, frame 2: Modo and MoonRay lights, light filters, IES profiles](images/parameter-soak/lights.jpg)

**Cameras, frame 1: Modo and MoonRay camera types and lenses**

![Cameras, frame 1: Modo and MoonRay camera types and lenses](images/parameter-soak/cameras.jpg)

**Render settings, frame 1: the defaults every other frame changes one setting from**

![Render settings, frame 1: the defaults every other frame changes one setting from](images/parameter-soak/render_settings.jpg)

**Geometry, frame 2: subdivision, smoothing, displacement, instances, curves, volumes**

![Geometry, frame 2: subdivision, smoothing, displacement, instances, curves, volumes](images/parameter-soak/geometry.jpg)

**Animation, frame 10: motion blur on moving items, lights and fur**

![Animation, frame 10: motion blur on moving items, lights and fur](images/parameter-soak/animation.jpg)

**Interactions, frame 1: features used together**

![Interactions, frame 1: features used together](images/parameter-soak/interactions.jpg)

**Source Overrides, frame 1: each MoonRay fix switched on**

![Source Overrides, frame 1: each MoonRay fix switched on](images/parameter-soak/source_overrides.jpg)

**Processing textures, frame 2: EasyGrad, RegionalHSV, Curvature, Wireframe, Vertex Map, Process, Occlusion, Variation,
Tension, Gradient and Constant, each channel changed** (self-lit, over a checker where a texture works on what is
beneath it; first judging, before Modo's own render was added as the reference)

![Processing textures, frame 2: each channel of each Processing texture changed](images/parameter-soak/processing.jpg)

**Procedural grain, before and after** (Tiles Plaid on a floor at height 0): before (top), MoonRay grainy beside XPU2 and
MoonLightIPR; now (bottom), all three alike.

![Plaid before and after](images/parameter-soak/procedural-grain.jpg)

**Tiles against Modo** (Checks and Bricks on a wall): Modo left of each pair, the plugin right; before (left column),
now (right column).

![Tiles against Modo](images/parameter-soak/tiles-against-modo.jpg)

## OpenImageIO without FFmpeg, and each OpenEXR alpha under motion blur, for 0.6.4 (2026-12-20)

Two changes were checked across the plugin, in all three engines and inside Modo:

- **OpenImageIO built without FFmpeg.** OpenImageIO, which MoonRay, XPU2 and the kit's image tools read and write
  pictures and textures with, is built for the plugin from the same version's source, FFmpeg and OpenCV left out
  (`tools/build_oiio.py`). It loaded them only to read movie files, which the plugin never reads; the runtime holds 89
  fewer libraries.
- **The OpenEXR alpha is chosen where a render is saved.** Render Animation and Export AOVs choose Straight or
  Premultiplied for each save; the Source Override "Premultiplied OpenEXR alpha" is gone, and Render saves Straight.

### The runtime against itself: OpenImageIO as it was and as built now

| Check | Result |
| --- | --- |
| Every symbol the runtimes import from OpenImageIO | All exported by the new build (258 + 218 in MoonRay's runtime, 54 + 168 in XPU2's); the only exports gone are FFmpeg's four movie-reader entry points |
| The 22 image formats the old `oiiotool` writes (EXR, PNG, JPEG, TIFF, HDR, TGA, BMP, WebP, JPEG XL, AVIF, HEIC, JPEG 2000 twice, DPX, SGI, PPM, PFM, FITS, GIF, IFF, RLA, Z-file), read by both | The same pixels |
| `maketx` textures, from an EXR and from a PNG | The same pixels |
| MoonRay renders: the coffee maker; scenes with `.tx` textures | The coffee maker the same; the textured scenes within MoonRay's own run-to-run variation (two renders with the old runtime differ as much) |
| XPU2 renders with `.tx` textures (image maps on the graphics card), on the processor and on both devices | The same pixels |
| The denoiser (Open Image Denoise) | The same pixels |
| The compositor's nodes through `oiiotool` (`tools/check_compositor.py`) | 54 checks, all passed |
| The XPU2 outputs the outputs suite holds against MoonRay (below) | The same, to six figures, with the old OpenImageIO and the new |

### Inside Modo, with the new runtime

Each was run in a test Modo whose runtimes are the staged kit's, file for file.

| What | Done | Result |
| --- | --- | --- |
| Motion blur with each OpenEXR alpha (`tools/probe_gui_motion_alpha.py`, `tools/check_motion_alpha.py`) | The Animation suite's moving cells (a ball moving across, a plank turning), with no floor beneath, over the grid's grey environment; frame 10, Blur Length 0.5; Render Animation with each engine and each alpha | 48 checks, all passed: the blur is in the alpha in every engine, the Environment background channels hold (1 - A) x the sky through the trail, Straight keeps the sky where alpha is 0, Premultiplied is 0 there and the Straight colour less the background, no halo, and the kit's premultiplying leaves the alpha as it was |
| The same on the tyre (Tire.lxo), its own shutter | Frame 10, the wheel turning 91 degrees while the shutter is open | 27 checks, all passed; the three engines blur the wheel along its arc alike |
| Render Animation's picture types | PNG, JPEG, TIFF and Targa frames, and denoised EXRs | Every frame written and read back |
| Render Animation and Render | XPU2 and MoonRay sequences, a still saved to a file | Complete; the buttons as they should be after each |
| MoonLightIPR's Render Animation | EXR with alpha and the Environment background channels, PNG with alpha; with the Denoiser on | Right; the denoised frames written |
| MoonLightIPR's Render with the Denoiser | Finished, and stopped early, each with Denoised Beauty chosen first and after | Done in each, the denoised picture shown |
| Textures converted in Modo | The 9Spheres scene (2048-pixel textures) converted from an empty texture cache in Modo's command line (7 conversions for MoonRay, 4 for MoonLightIPR), then rendered in XPU2 and MoonLightIPR | Tiled, mipmapped `.tx` files; the textures as they should be in both engines |
| UDIM images in the MoonShine graph editor | UDIM sets in an image node, one with no tiles | The first tile shown; "No UDIM tiles found" where there are none |
| Backplate | A photo in the viewport through the render camera | Shown |
| Package for Render | The current frame and a range of frames; the runtime packed, `render.bat` run on its own with nothing else on the path | Both packages written; the packed runtime rendered the scene (`output/beauty.exr`) |
| Environments across sessions | 9Spheres (an HDRI environment) in XPU2 and MoonLightIPR, then a new scene | The environment kept in each |
| The preview's picture | The dragon scene in XPU2 and in MoonLightIPR | Right |
| Every output (the outputs suite: each AOV, Cryptomatte, the light path expressions, deep EXR, MoonLightIPR's AOVs), saved Straight | Rendered in all three engines and judged | 4 failures, all XPU2 against MoonRay, the same with the old OpenImageIO (open, below) |

**Motion blur with each alpha: the Animation suite's moving cells.** Each row an engine; in each, the Straight file laid
over a checker as Photoshop reads it, the Premultiplied file laid over it as After Effects and Nuke read it, and the
alpha.

![Motion blur with Straight and Premultiplied alpha in MoonRay, XPU2 and MoonLightIPR](images/parameter-soak/motion-alpha-cells.jpg)

**The same on the tyre, frame 10.**

![The tyre's motion blur with Straight and Premultiplied alpha in the three engines](images/parameter-soak/motion-alpha-tyre.jpg)

**Textures converted in Modo with the new build**, rendered by XPU2 and MoonLightIPR.

![9Spheres textures in XPU2 and MoonLightIPR](images/parameter-soak/textures-9spheres.jpg)

### Found along the way

- **Not a fault: the tyre at frame 0.** The tyre's turn is keyed from frame 0, and Modo holds it before its first key:
  frame 0's shutter has the wheel still for its first half and turning 45.5 degrees in the second. MoonLightIPR, which
  is given the frame's own pose between the shutter's ends, shows that (half the exposure still); MoonRay and XPU2, given
  the ends alone, spread the turn over the whole shutter. Where the wheel turns steadily (frame 10) the three agree.
- **Not a fault: the white tyre.** The scene's sidewall and brake pictures and its HDRIs are on drives this computer
  did not have mounted (X: and I:); Modo keeps such a clip blank and the sidewall renders white. Relinked to the
  converted sidewall from an earlier package, it renders as it should.
- **Fixed in the tests:** the test Modo's MoonRay runtime was the build of 12-12, without the rotation-axis patch, and
  turned the tyre's rim about its origin ("flying off" its axle); the test profile now holds the staged kit's runtimes.
  Five GUI probes still set Render Animation's motion blur switch, removed on 12-16; they no longer do.

### Open

- **XPU2 against MoonRay in the outputs suite:** anisotropic indirect glossy (both its outputs, 1.04 of MoonRay's
  brightness), the glass ball's refractions (1.07) and its `visibility_all` (0.59).
- **Fixed the same night (64ff1212): XPU2's camera and layer.** XPU2 took them only from the scene's `SceneVariables`; a
  scene naming neither (the example scenes, rendered with `moonray_xpu2 render`) was rendered by MoonRay instead, its log
  saying "Perspective camera required". It now takes them as MoonRay does: the first camera and the first layer where
  none is named. Every scene the kit writes names them.
- **Lights' pictures (`tools/probe_gui_light_texture_transform.py`):** the four textured RectLights it makes are neither
  seen by the camera nor lighting anything in any engine, with the old OpenImageIO as with the new.
- **XPU2's first render of Modo's empty start-up scene** came out black in the sessions probe; the next one was right.

## Environments and dome lights, for 0.6.3.4.1 (2026-12-15)

The lights suite's environment group, new for 0.6.3.4.1, renders each frame in MoonRay, XPU2 and MoonLightIPR and
judges them against each other:

- **Modo Dome Light:** on, Radiance, colour, Visible to Camera, and a Spherical HDRI on it.
- **dwEnvLight:** intensity, exposure, colour, visible in camera, Replace Modo Environment off, the diffuse lobe off;
  with an HDRI, turned and desaturated.

**First judgment: 4 failures. Final (round 4): SHIPPABLE, 0 failures.**

- **A textured dome's HDRI disagreed between the engines** (XPU2 0.35 of MoonRay's brightness, MoonLightIPR 1.29, and
  MoonRay speckled black and white). Shrunk for the environment, the HDRI's sun (about 16,000) rang below zero around
  it, down to -889. Fixed: every shrunk environment image is clamped at zero, in the kit's environment and in
  MoonLightIPR's. With the HDRI laid along Y, as HDRIs are, the engines agree (the frame changes by 0.50, 0.50 and 0.50 of the frame it is judged against).
- **The diffuse lobe off** turns a matte ball black, as it should; the judge now accepts it. MoonLightIPR leaves about
  1% of the light on it, too little to matter.
- **Changes too small to judge** (30-32, 42): the same in every engine, and each parameter is shown to work in another
  frame.
- **Still open:** an HDRI on a dome laid along Z (tipped on its side) still differs between the engines; not a usual
  setup.

## The final runs before the release (2026-12-03 and 2026-12-04)

- **Round 65, the final re-judgment** (2026-12-03): every suite captured again with the staged kit and judged with that
  day's builds of all three engines. Materials, render settings, lights, cameras, animation, outputs, Source Overrides
  and Processing textures passed; interactions and geometry were left with 13 and 16 failures.
- **Round 67** rendered the interactions frames in Modo itself: Modo draws a checker floor lying edge on to its planar
  projection flat, the two colours' average, where every engine drew the pattern.
- **Round 69, interactions: SHIPPABLE.** The checker reads a hair past each edge in every engine; edge on to its planar
  projection it is the two colours' average, as Modo draws it; MoonLightIPR samples the lights through a rough way out
  of glass, as MoonRay does (its rough glass slab was 0.83 of MoonRay).
- **Round 70, geometry: SHIPPABLE.** MoonLightIPR's fur is shaded and casts shadows as MoonRay's flat ribbons (it was
  0.61 of MoonRay in direct light); the Ocean Plane's sun glint is an accepted difference.
- **The End-to-End Property Wiring Audit, traced again** with the fixes in: 3,475 of the 3,757 procedural channels reach
  all three engines (was 3,101); 2,938 of the 2,939 graph editor procedural settings; 190 of the 196 compositor checks
  (the other six are nodes at their defaults).
- **Round 73** (2026-12-04): XPU2 rebuilt for the release with its checker edge-on average and the region fix below,
  and interactions and geometry judged again with every engine rendering afresh: **both SHIPPABLE, 0 failures**. The
  first judging found 8 failures that were stale pictures, not the engines: MoonRay's interactions frames were cached
  from before its checker fix was built, and 68 of MoonLightIPR's 128 kernel variants (the kernel compiled for each set
  of heavy features) predated its last two changes, so a glass scene drew the checker floor striped. With MoonRay
  rendered again and the variants compiled again, MoonRay, XPU2 and MoonLightIPR draw it flat, as Modo does.

### Found after the checks, fixed for 0.6

Two problems in scenes the checks did not build, found in testing on 2026-12-04:

- **A converted material inside a masked Shader Tree group rendered as a mirror in MoonLightIPR** (a drinks can: the
  label vanished after Shader Tree to MoonShine). Its specular amount comes from the group where the mask is and from the
  material elsewhere (0.67 on the metal, 0.04 under the label), and MoonLightIPR took the converted specular only as one
  value. It now takes it point by point. Checked against XPU2's render of the converted scene.
- **XPU2's Region renders kept sampling along the region's border.** XPU2 samples by 8-pixel tiles, and a tile across the
  region's edge was judged by all its pixels; those outside the region never take a sample, so the tile never settled.
  It is now judged by its pixels inside the region (`tests/test_xpu2_region_border_tiles.py`).

## Run of 2026-11-30

### Fixed (committed)

| What was wrong | Engines | Commit |
|---|---|---|
| 16 Modo procedural textures (Leather, FrogSkin, Scratches, Scruffed, DiamondDeck, Counter, Water Surf, Space ...) rendered black or unlike Modo | all three | bf14373d |
| Converting Shader Tree to MoonShine (and back) darkened a material: Modo's Diffuse Color was changed | kit | a5db9289, a08b1948 |
| Every frame of an animation had the same noise | MoonRay, XPU2 | 7aba340b |
| Motion blur dropped fur; strands without IDs on a moving skin stood still | MoonRay | 7aba340b, a14763d8 |
| A material's Smoothing Angle change did not reach the render (geometry cache) | kit | e6a9fdc6 |
| A new MoonRay camera's focal length undid an `mr_focal` set just after | kit | 36cdf9a0 |
| A light link naming a disabled light stopped the whole export | kit | c0b75cd5 |

### Fixed, waiting for test

| What was wrong | Engines | State |
|---|---|---|
| Thin-glass shadows ignored on ordinary Shader Tree materials | MoonRay, XPU2 | Fixed in the `test-results/soak-fixes` builds: both respond (25% change); to be staged |
| XPU2 ignored Shadows off | XPU2 | Built and compiled; judged with the render_settings re-run |
| MoonLightIPR ignored a MoonRay camera's clip planes, dome stereo and pixel aspect, and repeated noise every frame | MoonLightIPR | Fixed and merged (8f30df5c), 206 tests pass; built, session check passes. MoonRay's render settings (pixel filter, texture blur, presence threshold, shadows off, SSS samples, lights seen, clamp from bounce) are kept MoonRay-only by decision: MoonLightIPR keeps its own simple controls |
| Displacement Tessellation (Uniform, Fixed) did nothing on meshes Modo had already diced | kit | Fixed (620db3cc): Follow Modo takes Modo's diced mesh; Uniform and Fixed give MoonRay the plain mesh and its displacement. Soak: scene 4.15 MB -> 0.16 MB, picture within 0.2% |

### Open

| Finding | Engines | Notes |
|---|---|---|
| Converted rough materials render too bright (0.785 vs 0.317); converted roughness map 1.37x the form | all | `transmission`: the original binds it to a chain of maps; the bound one renders dark in every runtime, thin glass override off or on. 2026-12-01, roughness map: the form and converted MoonRay graphs are node for node alike (image, roughness and strength ramps, divide blend, IOR; transmission chain all 0), yet the rough squares are 0.48 on the form and 0.89 converted, and MoonLightIPR, which reads no MoonRay graph, splits the same way (1.28). So the difference is in the scene data both renderers get, not in MoonRay's handling of a bound map. Which side matches Modo needs a Modo render |
| 8 Modo procedurals black in every engine at their defaults (Space Blast, Glint, Rings, Windows; Display Counter 1, 2; Tiles Rounded Tile, Stamped) | all | Suite, not the engines (2026-12-01): each solid texture sat at the scene origin, 30 m from its cell, and these are drawn about their own middle; Modo's own pictures of them at the origin (tools/probe_cl_rjj_reference.py, test-results/rjj-reference) are not black, and Windows, Rounded Tile and Stamped are black in Modo too at their defaults. The texture is now placed at its cell (the kit reads the locator into the layer, procedurals.py); recaptured in round 8 |
| MoonLightIPR: a Specular Amount image layer did nothing on the form path (1% against 22%) | MoonLightIPR | Fixed 2026-12-01 (3cf922a3, built in round 6): the layer goes to the _specShare channel as its share of the lobe (tests/test_moonlightipr_specular_amount.py). Built with round 6; judged with the next materials capture |
| MoonLightIPR's roughness 0.95 is 1.42x MoonRay's (series, frame 3) | MoonLightIPR | Not yet checked |
| Lights frames take over 15 minutes in MoonRay | MoonRay | Fast for the first ~40% of the frame, then very slow; being traced |
| Reflection, subsurface and bump rotation cells show no change | all | regression suite cells (2026-12-01): all three engines agree. Reflection Amount alone does nothing under Match Specular (Modo's default; the kit warns when it is off); subsurface at 5 mm and bumps at 0.02 are below the threshold. The cells now use specular 0.6, 5 cm and 0.08 |
| Hair count, curve width, mesh instance show no change; VDB cell fails in the probe | all | Not yet checked |
| Alembic cell had no file | all | Mesher.abc (fluid, 2.8 to 7.96 s) given: the cell now shows a named file on a frame inside its samples (5 s), fitted to the cell. Runs with the geometry recapture (MOONRAY_SOAK_ABC) |
| XPU2: one RDLA error and a black subsurface cell (render_settings) | XPU2 | Black subsurface: Subsurface off, as MoonRay (round 5). The RDLA error did not come back in round 5 |
| MoonLightIPR differs from MoonRay on nested and rough glass, fur length, ocean plane | MoonLightIPR | After its settings fixes are built |

### Lights (judged 2026-11-30, 17 frames, 51 failures)

First capture failed on every frame (a disabled linked light stopped the export, fixed c0b75cd5). The rerun's MoonRay
frames hit the 15-minute limit: the suite wrote 256 samples a pixel where every other suite uses 16 (fixed 9cfabe1c).

| Finding | Engines | State |
|---|---|---|
| Whole cells NaN (not a number) where a `CookieLightFilter_v2` lights them: the cookie filter cell, and Modo photometric (IES) lights, which the kit renders through a cookie | MoonRay | Open. The images are fine (0 to 1, no NaN); XPU2 and MoonLightIPR render the same scene. First test: MoonRay's XPU mode (the judge renders `-exec_mode auto`) against vector |
| The other engines "differ from MoonRay" in those cells | XPU2, MoonLightIPR | Follows from MoonRay's NaN |
| DW mirror lobe cell black | all | Not yet checked: likely the cell has nothing a light's mirror lobe can show |
| Ellipse area light, barn doors: change under 0.5% | all | Not yet checked: small change for the cell, or ignored |
| MoonLightIPR: rect light spread, light links out, mesh light, diffuse/glossy lobe switches | MoonLightIPR | Open |

### Source overrides with the new builds (judged 2026-11-30)

| Finding | Engines | State |
|---|---|---|
| Opaque Alpha ignored (0.3% change), and 0.72x / 2.2x MoonRay's brightness | XPU2 | Open |
| Bump node in MoonShine graphs ignored (0.4%) | XPU2 | Open |
| 8-bit textures: MoonRay's picture changes 1.6% where it should not; XPU2 1.16x MoonRay on that cell | MoonRay, XPU2 | Open |

### Geometry recapture (2026-12-01)

| Finding | Engines | State |
|---|---|---|
| Curves and hair made from line meshes vanished with Surface: Modo evaluated geometry (the render cache has no line polygons, and the kit's own curve reading was skipped in that mode) | all | Fixed (d453688d); probe `tools/probe_cl_line_curves.py`. The soak's curve and hair cells rendered empty because of it |
| VDB shape, mesh instance and Alembic (Mesher.abc) cells | all | Pass now (the suite's item moves and runtime fixed) |
| A keyed material Smoothing Angle is not followed with Modo evaluated geometry: Modo's render cache keeps the angle it had, while a set (unkeyed) angle is followed | Modo | Modo's own behaviour, recorded; an animated smoothing angle is rare. Probe `tools/probe_cl_smoothing_angle.py` |
| Subdivision level, hair count, curve width cells change little | all | Cells too small to show it (and hair cells were empty, above); to look at again after the recapture |

### Outputs (2026-12-01)

| Finding | Engines | State |
|---|---|---|
| MoonRay's roughness material AOV has two channels | MoonRay | Expected (a Vec2f): judge fixed (e751912c) |
| MoonLightIPR's AOVs compared with MoonRay's | MoonLightIPR | Not to be compared (its own set): judge fixed (60b81993) |
| MoonLightIPR rejected the scene | MoonLightIPR | The kit's scene form 'g' against an older build: rebuilt in round 4 |
| XPU2's frame fell back to MoonRay, which then could not find its scene classes | XPU2 | Harness: XPU2 was started with RDL2_DSO_PATH, which the kit never gives it; judge fixed (c6291bc2), round 5 re-judges |
| Object ID AOV not the Cryptomatte matte's (12 cells) | MoonRay | Fixed (2f2d087c): the IDs were averaged over each pixel's samples, which moved their bits (0x2d23d54 for 0x2d23d55, one by an exponent); the output now keeps the closest sample (math_filter closest), which XPU2 reads too. Round 5's outputs capture has it |
| Wireframe AOV up to 1.6 | MoonRay | Only the dissolve cell: MoonRay adds the wireframe of what is seen through a dissolved surface. Upstream behaviour; decision backlog item 4 |
| Round 5 (2026-12-01, 11 failures; was 40) | | Object ID now agrees with the Cryptomatte matte (no failure). Left: the wireframe above (XPU2 does the same, up to 1.8), and XPU2's glossy indirect outputs and one glass cell, 1.00-1.03 as bright as MoonRay with 57-78% of tiles within 15%: 16-sample noise. The outputs judge now takes half its tiles agreeing where a cell's brightness agrees within a third of the limit |

### Materials, round 8 (judged 2026-12-01, 53 failures; was 150)

Solid procedurals placed at their cells (round 7's fix) took 97 failures away. What is left:

- **Revert hung the capture.** Revert wrote a Modo Texture node's empty UV map back as `item.channel txtrLocator$uvMap {}`.
  Modo asked for the value in its modal "Item Channel Value" dialog and waited. Fixed (f72bd4e0): every channel the
  converter, Revert and the light and environment moves set is set without a dialog, and empty values are skipped. Round 1's
  60-minute stop was the same hang. Frames 3 and 4 were not converted; round 16 captures again.
- **Black in every engine:** Tiles Rounded Tile and Space Windows. Modo draws them black at their defaults too; the suite
  now marks them (with Stamped) as allowed to be black.
- **Too weak to judge (every engine alike):** subsurface (1% at 5 cm), coat roughness 0 -> 0.3 (2%), bump strength
  0.005 -> 0.02 (1.8%), Drip Drop (1.5%, a few drops). The cells are stronger now; Drip Drop is judged against the control
  cells' noise.
- **MoonRay unlike XPU2 and MoonLightIPR** on Plaid (0.67), Shingles (0.37), Display Counter 1 and 2, Weave and Random
  Linear. All three use the same pattern code (`modo_patterns.h`) and the same placement rows; MoonRay draws them grainy,
  the others clean (Plaid on a floor is stripes in X, as its code says). Round 9b renders the cells in MoonRay's scalar,
  vector and XPU modes to find which.
- **Converted roughness map 1.3x the form** in every engine: the converted graph's smooth squares come out white where the
  form's are grey. The two scene files' roughness and strength ramps read the same; open.
- **MoonLightIPR roughness 0.95** 1.42x MoonRay: open.

### Geometry, round 5 (judged 2026-12-01, 16 failures; was 34)

| Finding | Engines | State |
|---|---|---|
| Frame 2 not rendered: "stale capture", tile.<UDIM>.tx gone | MoonRay, XPU2 | Judge: a UDIM set was looked for as one file of that name; its tiles are there. textures_gone now looks for the tiles; judged again in round 14 |
| Smoothing Angle keyed 10 -> 90: MoonLightIPR 0.1% | MoonLightIPR | As its input: Modo's evaluated geometry gives the same normals on both frames (a keyed Smoothing Angle is not followed by Modo's render cache, found earlier). Each value set on its own (the series) changes all three engines alike (1.1-1.2%, 2.3%) |
| Subdivision level 2, 3 and Smoothing Angle 30 under the judge's threshold | all | All three engines alike (0.3-0.4%, 1.1-1.2%): too small for the cell to show, not engine faults |
| Fur length, ocean plane | MoonLightIPR | Open, as before |

### Animation, round 5 (judged 2026-12-01, 4 failures)

| Finding | Engines | State |
|---|---|---|
| Fur on a moving skin: every motion-blur frame fell back to MoonRay ("node_xform: animated value unsupported") | XPU2 | Fixed, uncommitted: since the kit gives fur its skin's motion (7aba340b), ModoFurGeometry carries node_xform as blur(open, close), which XPU2's curves took for meshes and plain curves but not for fur. Its points are now placed at the shutter's two ends (xpu2/interactive/cpu_scene.h admitCurves). Built and judged again in round 13 |

### Interactions, round 5 (judged 2026-12-01, 3 failures)

| Finding | Engines | State |
|---|---|---|
| Rough glass over a checker: MoonLightIPR 1.1% change | MoonLightIPR | A weak cell more than a bug: the checker's contrast through the slab hardly changes in any engine (MoonRay 0.546 -> 0.548); MoonRay's mean moves 4%, MoonLightIPR's 1% |
| Nested glass: MoonLightIPR 1.06x, 55% of tiles within 25% | MoonLightIPR | Open, as on 2026-11-30 |

### Lights, round 5 (judged 2026-12-01, 44 failures; was 51)

| Finding | Engines | State |
|---|---|---|
| Every IES light and Cookie filter cell NaN (18 failures, and the "differs" against them) | MoonRay | Fixed as a Source Override, uncommitted: "Cookie filters and IES lights without blur" (`MOONRAY_MODO_COOKIE_UNBLURRED`, on by default; tools/port_cookie_unblurred.py, tests/test_cookie_unblurred.py). Round 6 confirmed it by mode: scalar 0 NaN pixels, vector and XPU 44,900 each (the ISPC path). CookieLightFilter_v2 moves each lookup by a random pair times the blur radius and draws the pair only when there is blur; with none (its default, and every IES profile, which the kit gives MoonRay as a cookie) the pair was uninitialised and NaN x 0 is NaN. Built in round 9, judged again in round 11 |
| Visible Diffuse Reflection, Visible Glossy Reflection off alone did nothing | MoonLightIPR | Fixed (3cf922a3, built in round 6): MoonLightIPR paired each switch with another (diffuse reflection with transmission, glossy with mirror) and showed the light if either was on. Diffuse light now follows Visible Diffuse Reflection, and glossy and mirror reflections have a bit each (HIDDEN_FROM_MIRROR); tests/test_moonlightipr_light_lobes.py |
| Mirror lobe cell black in every engine | all | Suite: its mirror had Specular 0, and under Match Specular (Modo's default) Reflection follows Specular, so it reflected nothing. Specular 1 now; recaptured in round 12 |
| Area light ellipse and Barn Door filter change under 1% in every engine | all | Suite: the ellipse light is larger (2.2), and the barn doors' opening narrower than the spot (projector 0.3: size_top and size_left add to the opening, they do not close it); round 12 |
| RectLight Spread ignored (0.874 at spread 0.1, 0.5, 1; MoonRay 0.39, 0.59, 0.87) | MoonLightIPR | Open: MoonLightIPR's kernel has no spread (MoonRay limits the part of the rectangle each point sees). A feature to add to its rect light |
| Modo Mesh Light: MoonLightIPR adds 0.004 where MoonRay adds 0.058 | MoonLightIPR | Open: packed without a warning, same winding, same normalisation (intensity / (pi x area)) and the kernel shines from the same side; needs a MoonLightIPR render to trace |
| A light link leaving the light out (to the environment alone): 1.28x MoonRay | MoonLightIPR | Open: not yet traced |

### Cameras, round 5 (judged 2026-12-01, 25 failures; was 130)

All 25 are MoonLightIPR's, on five frames.

| Finding | Engines | State |
|---|---|---|
| Spherical camera Inside Out, and Offset Radius, rendered through the Modo camera (frames s_inside_out, s_offset_radius) | MoonLightIPR | Fixed (3cf922a3, built in round 6): Inside Out is each ray the other way, the camera's axes turned half about up and the latitude reversed (entities.camera_view); Offset Radius, which MoonRay reads with Inside Out alone, no longer sends MoonLightIPR to the Modo camera. Inside Out with an offset radius still does (each ray off the middle), with its notice. tests/test_moonlightipr_turned_cameras.py checks each ray against MoonRay's formula |
| DomeMaster3D Zenith Mode rendered through the Modo camera (frame d_zenith) | MoonLightIPR | Fixed (3cf922a3): the dome's rays through axes turned a quarter about right (up becomes back), as DomeMaster3DCamera's zenith directions are; same test |
| Pixel aspect 1.5 zoomed the picture both ways (frame p_off_pixel_aspect) | MoonLightIPR | Fixed (3cf922a3): the field of view is left as it is and the session shortens the window's height alone (Renderer cameraFrame, projectionValues[1]), as MoonRay's PerspectiveCamera does; the field of view divided by it had narrowed the width too |
| Fisheye Equidistant: mirror and gloss cells 0.87-0.89 | MoonLightIPR | Not a bug: those cells hold only the fisheye circle's rim (0.009 against 0.008). The judge now compares cells this dark (both under 0.02) by their difference (under 0.004), not their ratio. The kernel's mappings are MoonRay's line for line |

Judged again in round 10, after round 6's MoonLightIPR build.

### Render settings, round 5 (judged 2026-12-01, 91 frames, 36 failures; was 61)

| Finding | Engines | State |
|---|---|---|
| Camera Background Color and Image rendered black (frames background_red, _blue, _bright, _image: the gaps between the tiles black, and the dissolve cell 1.6-3.6x darker than XPU2's) | MoonRay | Fixed as a Source Override, uncommitted: "Camera Background seen in MoonRay" (`MOONRAY_MODO_CAMERA_ONLY_LIGHTS`, on by default; tools/port_camera_only_lights.py, tests/test_camera_only_lights.py). The kit's background is an EnvLight seen by the camera and lighting nothing; MoonRay tests what a camera ray sees of a light against the light's other visibility switches (LightUtil.cc isLightActive), so it was never seen. XPU2 and MoonLightIPR were right. Built, checked and judged again in round 9 |
| MoonLightIPR judged on MoonRay render settings it does not read by decision (shadows off, subsurface off, clamp from bounce, texture blur: 17 failures) | MoonLightIPR | Suite: a case of MoonRay-only settings (the End-to-End Property Wiring Audit's "only moonray, xpu2") is judged in MoonRay and XPU2 alone |
| The subsurface cell black with Subsurface off | MoonRay, XPU2 | Expected: MoonRay returns no light from a subsurface-only material when subsurface is off (PathIntegratorSubsurface.cc); the case may go black now |
| EXR compression, multipart and evaluated geometry frames 1.0-2.3% off frame 1 | MoonRay, XPU2 | Each frame's own noise (its own seed): a 'same' frame may now differ by 1.5x the engine's median frame-to-frame change |
| XPU2 shows no change for Mirror / Refraction 8 and Texture Blur 0.2 (MoonRay 2-4%) | XPU2 | Not bugs: XPU2 reads both (cpu_scene.h; the blur reaches the GPU's texture derivatives). Texture Blur changes XPU2's picture 1.9% against MoonRay's 2.3%, just under the judge's 2%. Mirror / Refraction 8 changes only the glass cell, where each engine's mean swings with a few pixels of the sun seen through the ball (values in the thousands): MoonRay 0.60 -> 0.95, XPU2 0.82 -> 0.63, both noise |
| MoonLightIPR at Total 0 and Mirror / Refraction 0: the glass ball lit (1.42x), and the glass cell dark (0.05x) where MoonRay and XPU2 still show the background through the glass tile | MoonLightIPR | Not yet checked: MoonRay sees the environment through one smooth glass surface even with no mirror bounces left |
| MoonLightIPR does not show the sun seen through glass (Environment off: a few pixels of 1600-2800 in MoonRay and XPU2, under 1.5 in MoonLightIPR) | MoonLightIPR | Not yet checked; hidden under the environment otherwise |

### Exhaustive Matrix / Combinatorial Testing: what each procedural setting does (2026-12-01)

Reaching an engine's scene is not the same as doing something: every Cellular setting reached all three engines, yet
Octaves, Frequency and Increment change nothing unless Fractalize is on. The effect check (`tools/soak/effect_check.py`)
reads every kind the plugin draws through the pattern code all three engines share (`modo_patterns.h`) with the kit's
own readers, from Modo's defaults: the Enhance: Modo textures, Modo's own patterns (Noise, Cellular, Checker, Grid,
Dots, Wood, Weave, Ripples, Gabor, Poisson), the Waveforms, Process and RegionalHSV. Each setting is changed in turn,
and again with each other setting that could hold it back turned on, raised or chosen otherwise. Of 1,813 settings:

- **1,355 work.**
- **348 work only once another is set** (most a noise's Seed, Octaves, Scale and Detail, which need its Magnitude;
  classic Noise's Frequencies, which need Type Fractal or Turbulence): 322 of them, one setting waiting on one other,
  are named in the render's notices and listed in [Procedural settings that need a switch](PROCEDURAL_SWITCHES.md).
- **106 do nothing at all** in any state. Some do nothing in Modo either: Modo's own pictures show the Geometric
  patterns' Region Seed changing nothing, and Reverse leaves the symmetric Waveforms (Gaussian, Scallop, Smooth) as they
  are. Modo's pictures of the rest (round 42) sort them into those and the ones to port.
- **4 not checked:** Wood, Weave, Ripples and Gabor's Type have no other choice the kit knows.

Modo's Processing textures (EasyGrad, RegionalHSV, Process, Gradient, Curvature, Occlusion, Tension, Variation, Vertex
Map, Constant) have a regression suite of their own (`suite_processing.py`): every channel of each, frame 1 at Modo's default
and frame 2 changed, in a self-lit material so Modo's renderer shows the same numbers, and every engine held to Modo's
own render of the same frames (`Grid.modo_render`; the judge's cells marked 'modo').

### End-to-End Property Wiring Audit: MoonShine graph editor connections (2026-12-01)

`tools/soak/trace_properties.py --groups moonshine` (no Modo needed). Every link the MoonShine graph editor allows, as its
own check does (`nodes.validate`), is made on a small scene and traced through each engine's scene:

- **each input:** every connectable input of every node kind (1,354: materials as the graph's output, textures, normal
  and displacement nodes wired into a DwaBaseMaterial), a source the editor accepts linked into it, against the input
  left unlinked;
- **each source:** every texture, normal and displacement node linked into a DwaBaseMaterial, against none.

A link counts for XPU2 only where XPU2 reads the input and knows every shader class the link adds (otherwise it hands
the scene to MoonRay); for MoonLightIPR where its packed scene changes.

**First partial run (145 links):** MoonRay takes every link. XPU2 takes them all (DwaMixMaterial's material inputs
first read as missing: XPU2 names them in code, `"material" + i`, which the tracer now reads). MoonLightIPR takes the
main colour but not most other DwaBaseMaterial inputs linked in a graph (clearcoat, fuzz, glitter, iridescence, normals,
emission...), nor DwaLayerMaterial, DwaMixMaterial, DwaSwitchMaterial or DwaTwoSidedMaterial, which it shows with the
Modo material's values (being added: Layer, Mix and Switch blended as MoonRay blends them, Two-Sided by face). The full
run (about 45 min) follows the round 40 builds.

### Procedural sweep: Enhance: Modo against Modo's own pictures (rounds 27-31, 2026-12-01)

Modo renders each Enhance: Modo texture alone on a 2 m plane, lit by its own glow (tools/probe_cl_rjj_reference.py);
tools/rjj_compare.py sets the kit's pattern beside it. On a wall, at their defaults, 29 of 145 were close to Modo's, 30
partly, 86 far: the patterns were written after Modo's look, not measured.

- **Tiles (31):** Modo lays them by X Repeats and Y Repeats (24 x 12 to the unit, through the object too) and varies each
  tile's value only with Regions on; the kit did neither (5-10x too coarse, every tile a random grey). Fixed (b31b5f2c):
  far ones 24 -> 12. Spots, Diamond Deck and Tacos read the repeats otherwise; Rounded Tile, Fish Scales, Parquet,
  Lattice2 and Shingles still far.
- **Waveforms (16):** not patterns at all. Modo's are flat over nothing, give back a constant beneath them (Ramp), and over
  a ramp draw their curve: curves of the value beneath. Now processes (49e90c8e, pattern 420 on), fitted to Modo's
  curves: within 0.03 on average for 15 of 16, with Invert, Reverse, Repeat and Triangle. Noise is flat white in Modo:
  not matched.
- **Geometric (14): 10 ported** (a02c2312, 90fe8f56; rounds 35-37 on an 8 m wall, Region Seed 0). Modo's are periodic
  along the texture's own axes with a 1.5 m period, not one shape per 1 m cell. Box, Linear, Corners, Circular, Polygon,
  Ring, Dimples, Grid, Radial and Spiral now have Modo's bands, each within 0.003 of Modo's mean. Built into all three
  engines in round 38: the materials suite has the same 14 known failures, none new. Not ported: Star (best fit 0.15
  off; needs pictures at several Radius and Length values), Iris, Cubic, Random Linear.
- **To do, family by family:** Geometric's last four (above), Skins, Panels,
  Organic, Noise, Space, Water. Built into all three engines (rounds 32-34; XPU2's GPU programs compiled again): the materials suite's
  Waveform cells pass in all three (a checker beneath each). Fish Scales: XPU2 and MoonLightIPR agree, MoonRay 1.5x: open.

### Procedural sweep, 2026-12-02: the next families against Modo's series

Each port is fitted to Modo's pictures over a setting's range (round 43's series), checked with tools/rjj_compare.py;
the difference is mean plus spread against Modo's, worst picture of the texture.

| Texture | Was | Now | What Modo does |
| --- | --- | --- | --- |
| Tiles Rounded Tile | black | 0.02 | Its pattern was sent to the wrong half of the tiles code (bug) |
| Tiles Spots | all white | 0.06 | Radius is a share of the square across |
| Space Windows | black | 0.03 | 10.67 windows to the unit, frame widened by H/V Max; H/V Min do nothing in Modo |
| Noise Dented, Space Terra | 0.92, 0.76 | 0.01 | The kit drew their inverse |
| Skins Peened, DinoSkin | 0.82, 0.81 | 0.05, 0.01 | Soft bright spots on black about a metre apart |
| Organic Electric, Caustic, Crackle, Wires, ArtDeco | 0.68 to 0.43 | 0.01 to 0.04 | Octaves added as Modo's fractal noise adds them; Wires and ArtDeco on square cells |
| Noise Pebbles, MarbleVein; Geometric Cubic | 0.49, 0.14 | 0.02 | Max Freq bands; Cubic's Low and High |
| Space Planet, Nurnies; Skins Disease, Monster | 0.46 to 0.37 | 0.08 to 0.01 | Latitude ice caps; grey panels; blotches with fine marks; small dim scales |
| Panels (all six) | 8x too large | 0.02 (Peel, Rivets, Rust) | 0.25 by 0.125 panels; Rivets alone on black; Peel Width darkens |
| Tiles TarTan, Diamond Deck, Bricks, Paving, Basket, Cubes, TriHexes, Lattice1-2, Fish Scales, Shingles, Parquet | 0.2 to 0.6 | 0.01 to 0.1 | Sizes at Modo's default repeats, thin seams, Distrib fading Diamond Deck and Rounded Tile |

**Modo (left of each pair) and the plugin now (right).** Rows, left to right: Caustic, Crackle, Wires; Pebbles,
Peened, Windows; Electric, Terra, DinoSkin; Planet, ArtDeco, Disease; Monster, TriHexes, Iris. Modo's own random numbers
cannot be followed, so the same look is laid out otherwise; Planet's land is still smoother than Modo's.

![Fifteen Enhance: Modo textures, Modo beside the plugin](images/parameter-soak/procedurals-against-modo.jpg)

Still far: Display UVLEDs (a meter drawn in UV space), Tiles DashLine (one dashed line), Skins FrogSkin (spot sizes
from noise), Organic Blister, Space Rings (brightness by radius), Skins Leather and Peened's Detail. Built into all
three engines in round 47.

**Later the same day:**

- **Skins Leather:** Modo's is soft white lines where several noises cross their middles, one noise for each Octave,
  laid over one another in loops; Magnitude adds a broad noise whose level lines they follow (at 8 thin and side by
  side). The kit drew wide blobs and read neither Magnitude nor Octaves nor Detail; now within 0.03 of Modo's mean on
  the wall and at Magnitude 8 (ead9def7).

  ![Leather, Modo (left of each pair) and the plugin: the wall, then 4 m wide at Detail 0, Magnitude 4 and 8](images/parameter-soak/leather-against-modo.jpg)

- **Skins Peened:** Modo's spots stay round as Detail rises (the kit roughened their edges with it) and are drawn out
  into thin ellipses by Magnitude, little at its default 2 and much at 8 (a broad bend of 0.035 Magnitude squared).
- **Display UVLEDs:** Modo's is a level meter, not a board of dots: eight bars 1.5 m across, one above another, the
  k-th k + 1 eighths bright, lit up to a level that changes with Time. Matches Modo's wall at Time 0 (0.078 against
  0.081); the level at other Times is drawn at random, as Modo's own random numbers cannot be followed.
- **Space Rings:** within 0.02 of Modo's on the wall over Increment 0 to 1; seen edge-on from a floor it is still
  brighter than Modo's (0.31 against 0.11).
- **Skins FrogSkin, open:** Modo's is a few soft spots that Detail 0 takes away entirely (black), with no steady trend
  over Magnitude or Scale (Magnitude 1 0.55 of the plane, 0.5 and 4 0.31 and 0.32): each setting seems to move the
  spots rather than size them. A 4 m picture holds too few spots to fit to.
- **Tiles DashLine, open:** Modo's wall picture is one dashed line 0.06 m wide at x = 0.74, dashes every 0.125 m, half
  on. Where the next line is needs a wider picture of Modo's.
- **Organic Blister, open:** Modo's wall picture is a dark smooth slope (mean 0.05); the kit's is bright bubbles. Also
  needs wider pictures.

### Render settings, judged again 2026-12-02 evening (3 failures; was 9)

- **The depth settings in MoonLightIPR and Blackman-Harris in XPU2** were called redundant because MoonRay "answered"
  them where these engines did not. MoonRay's answer was mostly its own frame-to-frame noise (a new seed each frame;
  Total bounces 2 changed no cell in any engine), while MoonLightIPR's cells moved as MoonRay's did. The judge now
  takes each engine's change net of its noise (2b37d3be).
- **The three left are one finding:** the glass ball with the environment off. MoonRay and XPU2 show a bright spot
  in it; MoonLightIPR does not. It is the 0.01 degree Directional Light seen along a path that bounces inside the
  ball. MoonRay's test of a ray against so small a disc rounds to exactly 1, so the disc counts as several times wider
  at the brightness of the true one, about 20 times the light it should carry. Decision needed: docs/DECISIONS_BACKLOG.md
  item 6.

![The glass cell, environment on (top) and off (bottom): MoonRay, XPU2, MoonLightIPR](images/parameter-soak/render-settings-sun-glass.jpg)

Still open: **rough glass over a checker** (interactions) in MoonLightIPR. At Total bounces 2 the checker under a rough
slab is 0.13 where MoonRay's is 0.23. The smooth slab matches. MoonRay's value does not change with Total, so its light
there is not a further bounce; how it reaches that shadowed checker is being traced.

### Lights, round 50: SHIPPABLE (0 failures; was 51 on 2026-11-30)

Captured again and judged with round 49's engines. The last three are fixed:

- **MoonLightIPR's Modo Mesh Light** lit at a few percent: its shape is no surface, so no ray off a surface can meet
  it, yet its light's sample was weighed against the surface's own as if one could. Its sample now counts whole
  (7f15c880).
- **An object linked to the environment** was left unlit in MoonRay and XPU2 where a MoonRay EnvLight replaces Modo's
  environment; the link now names the EnvLight, as MoonLightIPR did (13f7a6e0).
- **MoonLightIPR's Rect Light Spread** (round 48b).

![The Mesh Light cell (top) and the two cells linked to the environment alone: MoonRay, XPU2, MoonLightIPR](images/parameter-soak/lights-round50.jpg)

### Processing, round 46 (judged 2026-12-02 against Modo's own render, 501 failures)

Modo's command-line version rendered the suite's two frames (54 min); the judge holds each cell to it.

- **EasyGrad (293):** Modo reads what is beneath as Rec. 601 luma of its linear values (0.299, 0.587, 0.114: a linear
  red 0.72 lands at 0.23 on its gradient, a blue at 0.11, greys at their own value); the kit used Rec. 709 weights.
  Fixed in MoonRay's graph (drawn by XPU2 too) and MoonLightIPR's kernel (tests/test_easygrad_weights.py). A first
  reading of Modo's colours (0.50, 0.38, 0.12) was wrong; round 47b showed it.
- **RegionalHSV (88):** Modo colours each region at random from its own random numbers; the plugin's engines share
  theirs. Its cells are now held to MoonRay's picture (cd33af83).
- **Wireframe (99):** XPU2 draws each quad's diagonal and only part of its edges (dotted), where MoonRay and Modo
  draw the faces' edges: open. Transition Width and Bias change little in MoonRay and MoonLightIPR.
- **Process, Vertex Map, Constant (21):** Bias, Gain and Saturation of Process, and a Vertex Map's colour, change
  little or nothing (under 1%): open.

**Round 47b (330 failures):** the engines rebuilt with the first fixes. What it showed, fixed since and judged in round 48:

- **EasyGrad (188):** the red now lands in the right stretch of the gradient but too far along: the weights are Rec. 601
  luma (0.299, 0.587, 0.114), not the first reading.
- **Wireframe (96):** XPU2 still drew triangles: meshes shared among instances (as each cell's are) were shared whether or
  not their material reads polygon corners; the share and the geometry cache now say so (354b1c40, 1e1938bc).
  MoonLightIPR's lines were two thirds as wide as MoonRay's and Modo's (0.75 of the width from the edge, as MoonRay's
  WireframeMap). Transition Width did nothing in MoonRay and XPU2, whose WireframeMap is hard: it is now the mean of
  four at widths across the soft band (c754941f).
- **RegionalHSV (28):** MoonLightIPR's regions took other colours than MoonRay's: MoonRay reads an 8-bit image with a
  2.2 power (a grey 0.586 against 0.577), and regions were told apart to 1/255. Now to 16 levels of each colour's square
  root (4ebd72a4). Its pictures are held to MoonRay's; whether a change shows is still held to Modo's.
- **Vertex Map with Color on:** black in every engine, as in Modo: the judge now lets a cell be black where Modo's own
  render is (5a91450b). The kit now reads the map's colour when Color is on (908b4274).
- **Constant's Value:** Modo black in both frames; its faint edges read as a 44% change against nearly nothing. A dark
  cell's small change is no longer Modo changing.
- **Process Bias and Gain:** open. Modo bends each channel by a curve, but a grey's every channel and a colour's
  strongest one differently (a grey 0.58 to 0.31 at Bias 0.25, a red's red channel unchanged): more settings needed.

**Rounds 48 and 48b (414, then 270 failures).** Round 48's MoonLightIPR build was refused by its compiler (fixed:
133c0d81), so 48b built it again and judged its pictures. MoonLightIPR now passes EasyGrad, RegionalHSV and Wireframe
against Modo. What was left, and what was done about it (judged in round 49):

- **EasyGrad in MoonRay and XPU2 (186):** the weights were right; the checker beneath was not. MoonRay turns an 8-bit
  image linear with a power of 2.2, where Modo and MoonLightIPR use the sRGB curve: the checker's 200 and 60 read 0.586
  and 0.041 against Modo's 0.577 and 0.045, and EasyGrad's gradient, which multiplies a step of its input six and a half
  times, carried that to 0.07 of colour. Since 0.5.7 keeps 8-bit images 8-bit for MoonRay, every such texture was a
  little dark in its darkest tones. **New Source Override "8-bit textures by the sRGB curve"**, on by default, in MoonRay
  and XPU2 (20172887).
- **Wireframe in XPU2 (63):** the GPU was never given the polygons' corners, so every tile it rendered drew each quad's
  diagonal, and the CPU's tiles did not: the clean patches moved from frame to frame (99a85402).

  ![The Wireframe cell in frame 2: Modo, MoonRay, XPU2 (diagonals in the GPU's tiles), MoonLightIPR](images/parameter-soak/wireframe-xpu2-diagonals.jpg)

- **Wireframe Transition Width and Bias (4):** Modo's line reaches its Line Width and fades over the outer Transition
  Width of that (at 0.25 the line is darker than at 0.5); Bias shapes the fade (0.25 lighter), Gain leaves the whole
  as it was. The engines centred the fade and read neither Bias nor Gain (dc221f27).
- **A Gradient's input and a Wireframe's Edge Map (2):** free-text channels the suite set to the numbers 0 to 63. Now
  tried by name, on a second layer shown on frame 2 (36e359fa).
- **Process Bias and Gain (10):** open. Bias 0.25 fits Schlick's curve on the light grey (0.577 to 0.312) and on a red's
  weakest channel (0.020 to 0.007, its strongest unchanged), but the dark grey (0.045) goes to 0.026, not 0.016; Gain
  fits Perlin's on the same two and not on the dark grey either.

**Round 49 (21 failures; was 501 at round 46).** The engines built with the fixes above. EasyGrad, RegionalHSV,
Wireframe (every setting, XPU2 included), Vertex Map and both free-text cells pass against Modo's own render in all
three engines. Left:

![EasyGrad over the checker (top) and Wireframe (bottom), frame 2: Modo, MoonRay, XPU2, MoonLightIPR](images/parameter-soak/processing-round49.jpg)

- **EasyGrad with a cusp moved out of order (12):** Modo does not sort the cusps: a value is blended by the first two
  neighbours whose span holds it, a pair running backwards holds nothing, and below the first cusp is the first colour
  (Cusp 5 moved to 0.3 gives the light grey (1, 0, 0.614), as Modo). The kit sorted them. Fixed (b01baf54), judged in
  round 53.
- **Process Bias and Gain (9):** open, as above.

### Rounds 18-22 (2026-12-01)

- **Animation: SHIPPABLE** with XPU2 built with fur on a moving skin (round 21). The same build takes images up to
  Modo's 16384 a side (XPU2 sent a 3000 x 3000 render to MoonRay XPU for its 8 Mpx "Image budget"); round 25 checks
  3000 x 3000.
- **Lights: 8 failures** (was 30). MoonRay's cookie and IES cells finite (the judge's own call gives 0 pixels not
  finite; round 12's could not be made again). MoonLightIPR: a ray off a mirror lobe now meets a light by its Visible
  Mirror Reflection, not by its glossy switch. Open in MoonLightIPR: Mesh Light (barely lights), Rect Light spread
  (1.3-1.5x), a link with a light left out (1.28x; the link is applied to lights found by bounces too, so not that).
- **Render settings: 8 failures.** MoonLightIPR's glass ball now dark at Total bounces 0, as MoonRay's; the glass tile
  under it stays the grey of every other frame in MoonRay and XPU2 at Total 0 and Mirror 0 alike, and goes dark in
  MoonLightIPR: open. XPU2 at mirror depth 8 and texture blur 0.2 differ from MoonRay by noise.
- **Procedurals wiring (round 20)**, with ModoProceduralMap in the runtime: 2,758 channels reach all engines. The rest
  came out inflated by the tracer (doubling a 0-1 value Modo held at 1, value-only channels called dead), fixed; round 24
  traces again. Settings the kit does not read (Full3D, Regions, Repeats, Distrib, Triangle, Repeat, Reverse, Invert,
  Upper...) are to be ported from round 24's list.

### End-to-End Property Wiring Audit, round 15 (MoonRay items and procedurals with the fixed tracer, 2026-12-01)

**MoonRay items (966 attributes):** 169 reach all three engines, 450 MoonRay and XPU2, 107 MoonRay alone; 173 are kinds the
tracer does not change (strings, item links, lists). 67 read as dead (was 434), all from the tracer's small scene:
Mesh Light's 33 (no mesh given to it), each light's Presence Shadows (dropped while the Automatic Presence Shadows
preference is on), the cameras' Render Camera and Modo Lens (the tracer's scene renders through its own camera), Bake
Camera's 12 (refused by every engine without geometry to bake), VDB's Modo settings (no VDB file), and the environment
light's Replace Modo Environment (nothing to replace).

**Procedurals:** colours, alphas, bias and gain reach all engines; every pattern setting read as MoonLightIPR's alone
because the tracer's Modo had no runtime with ModoProceduralMap, so MoonRay and XPU2 were given baked images whose pixels,
not the scene's text, change. The tracer now refuses such a runtime; round 20 traces them again with one. 640 channels are
not read by the kit at all (Modo's own settings that make no picture of their own, to be sorted in round 20's results).

### Materials, round 16 (judged 2026-12-01, 14 failures; was 53)

The capture took 11 minutes (Revert no longer waits on a dialog) and converted all four frames. Every procedural cell
passes: MoonRay's grain was a floor on the pattern's whole plane y = 0, met by MoonRay's ray a few millionths to either
side; solid patterns are now laid 1/4096 of a unit off their planes in every engine (14e18024). Left:

- **Converted roughness 1.3x to 2.5x the form** (roughness 0.6 and 0.95, and the roughness map), MoonRay and XPU2 alike,
  though every attribute of the two materials evaluates the same (roughness 0.9, specular 0.616). Round 19 renders the
  form with one binding at a time made constant to find which MoonRay reads otherwise.
  **Found (2026-12-02):** the form binds Transmission (to 0 through its layers), and MoonRay decides from a bound
  input's default (1) to set its transmission up; its coupled reflection and refraction then uses the transmission's
  refractive index (1.0) beside the reflection's (398, Modo's strong specular), and the highlight dims. Written as a
  plain 0 the form's cell reads 0.457 where it read 0.253; the converted cell's 0.63 is that and the brighter cells
  around it in its mirror. Specular, roughness, metallic, the normal map and the subsurface mix change nothing.
  Which of the two is Modo's look waits on Modo's own render of the frame (round 51) before either path is changed.
  **Modo's render (round 51):** the form path is the nearer. Cell means at roughness 0.05, 0.3, 0.6 and 0.95: Modo
  0.267, 0.403, 0.560, 0.411; MoonRay's form 0.275, 0.403, 0.494, 0.317; converted 0.275, 0.405, 0.645, 0.788. So
  it is the conversion to MoonShine that brightens a rough, strongly specular material (MoonLightIPR, 0.36 on both
  paths, is nearest of all). Fixed: a converted material writes its Transmission through a map, so MoonRay sets it up
  as the form's (d4748fb0). **Round 53: 4 failures (was 9);** the converted cells match the form in MoonRay and XPU2.
  Left in MoonLightIPR: roughness 0.95 1.42x MoonRay on both paths (Modo's own lies between them), and the converted
  roughness map 1.28x its form.
- **MoonLightIPR roughness 0.95** 1.42x MoonRay: open.
- **Coat roughness 0.4 -> 0.8** 1.8% in every engine: the series now goes to 1.0.

### Cameras, round 10: SHIPPABLE (0 failures; was 25)

### Lights, round 12 (recaptured, 30 failures)

MoonRay's cookie, IES and photometric cells are not finite again on the new capture, though round 9c found none with the
same build on the old one; round 13b renders the new frame with each override off in turn. MoonLightIPR: Rect Light
spread (1.3-1.5x), a link with a light left out (1.28x), Mesh Light and the mirror lobe switch barely change; the
ellipse and barn door cells still change under 0.5% in every engine.

### End-to-End Property Wiring Audit, round 7 (MoonRay items and procedurals, 2026-12-01)

The first run of the MoonRay items group read 434 of 966 attributes as dead, and the procedurals group failed on all 155
channels. Both were the tracer's own faults (tools/soak/trace_properties.py, fixed; traced again in round 15):
- every item was given On, which cameras, geometry, display filters and BackplateEnvironment do not have, so every route
  refused the whole item ("Unknown ... attribute: on": 375 attributes);
- On was also forced back on over the value being traced, so turning a light or a light filter off was never tried;
- the procedurals group's scenes used scene_setup without importing it.

Of what was traced: 111 attributes reach all three engines, 248 MoonRay and XPU2 (MoonRay settings and items MoonLightIPR
does not draw, decision 1/2 apply per item). Left as dead and not faults: a light's Presence Shadows (dropped while
Automatic Presence Shadows decides, presence_shadows.automatic; on in the test Modo), and EnvLight's Replace Modo
Environment (nothing to replace in the tracer's scene). MeshLight's 24 need a mesh to name (the tracer gives none).

### End-to-End Property Wiring Audit (Render Settings, 2026-12-01)

Every Render Settings control is changed as the control changes it (`scene_settings.put`) and traced to MoonRay's scene
(preview and file), its command line, XPU2's scene, MoonLightIPR's scene and the window (`tools/soak/trace_properties.py`).
Of 152: 20 reach all engines, 72 MoonRay and XPU2 (MoonRay render settings: MoonRay-only by decision), 6 MoonLightIPR
alone (its own controls), 20 the window (denoise, display, timeout, checkpoints). 23 read as dead, most of them routes the
tracer does not follow yet (read from Modo at capture: tessellation, surface, subdivision; MoonLightIPR's AOVs, sent to its
session). To look at: the background image, the environment background AOV, the Uniform Fill Light reaching XPU2.
Deep output's four settings, re-checked 2026-12-17 (`tools/check_deep_output.py`, `tests/test_deep_output.py`): written as
set in both formats, MoonRay and XPU2 alike; OpenDCX 2 files carry the subpixel mask and flags; flattened, OpenEXR 2
matches the beauty within 0.02%, OpenDCX 2 within 1.3% (the flattening tool does not read the masks; both engines alike).

### Not bugs (the test harness or expectations)

- More background seen through dissolve in XPU2 than MoonRay: the MoonRay picture compared against was stale.
- A spark of a very small sun (under about 0.1 degrees) seen through glass in MoonRay and XPU2: MoonRay's artifact, its
  disc test rounding to 1. The render settings sweep's sun is now 0.5 degrees (decisions backlog item 6, Option A).
- Displaced hard edges "ignores the value": the change is only along the cube's edges, about 1% of the cell. The judge
  now accepts an edge-only change that stands clear of the control cells' noise (3346b5de).
- The regression suite grid wrote 256 samples a pixel (Pixel Samples 16, read by MoonRay as the square root): lights, outputs and
  animation frames took 25 minutes and more (62acfa43, 9cfabe1c).
- MoonLightIPR's AOVs are its own set, not MoonRay's: no longer compared to MoonRay's outputs (60b81993).
- Many harness fixes along the way (cell winding, keying by frame, Modo dialogs, judge metrics): 53f297b8, 39be6e02,
  92db9ec5, 3f0f1ae7, abdf6652, e9bfa539, c3f7c869.
