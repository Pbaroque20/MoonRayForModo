# MoonLightIPR support audit (2026-12-07)

What MoonRay is given and MoonLightIPR is not, from the End-to-End Property Wiring Audit run again today with today's
code (`tools/soak/trace_properties.py`: `test-results/soak/trace/moonshine.json`, `moonray_items.json`,
`render_settings.json`), sorted by what MoonLightIPR needs to draw it:

- **No GPU change**: the kit can give MoonLightIPR something it already draws (a layer, a bake, a value folded into
  another, a mesh's own switches, the preview's display). MoonLightIPR's compile time stays as it is.
- **GPU change**: MoonLightIPR's GPU program needs a feature it does not have, which adds to its compile.
- **Not for MoonLightIPR**: settings of MoonRay's or XPU2's own sampling, files and threads, by design.

The trace counts a setting as reaching an engine when the scene that engine is given changes with it; whether the
picture shows it is the render sweep's question. Fixed in the trace today: a light's texture settings are traced with a
texture on the light (they read as gaps without one), and the MoonRay items' test scene has a frame rate (every item
errored without it).

Totals at the first run: MoonShine graph 425 (376 node inputs, 49 nodes as a source), MoonRay items 496, Render
Settings 73. After the no-GPU round below, the MoonShine graph's MoonLightIPR gaps are 356; the graph editor's marks
(`moonshine_support.json`) were made again from that run.

## No GPU change: done (2026-12-07, not yet committed)

| Area | What | How it is drawn now |
|---|---|---|
| Light pictures | gain, contrast, gamma, offset, saturation, temperature (TMI) on a light's texture | Applied to the picture as it is converted, in MoonRay's order (`picture_ops`). MoonRay applies them to the picture only, not the light's colour |
| EnvLight picture | placement (rotation, translation, coverage, repeats, mirroring, border) and its corrections | MoonRay renders the light through a latitude-longitude camera, and that picture is the environment (`env_light_bake.py`) |
| MoonShine displacement | SwitchDisplacement (64 inputs, MoonRay's count), CombineDisplacement scales and NormalDisplacement height multiplier wired to maps | The switch cycles 64; a mapped scale or multiplier is a multiply layer on the leaf's height (MoonRay multiplies the value by the map) |
| MoonShine projections | ProjectCylindricalMap and ProjectSphericalMap feeding an image (an image node's texcoord, or an ImageMap's input texture coordinates); Black Outside Projection | The kit's cylindrical and spherical projections about the node's projector, turned so each point gets MoonRay's coordinates (checked to 1e-14); black outside as the image's Reset edge |
| MoonShine material inputs | a map on Diffuse Transmission | A multiply layer on the back colour, after the colour's own layers |
| Colour Correct material | a map on Gain (hue, saturation and TMI at rest) | A multiply layer at the gain, as much as Mix, on the corrected colours |
| Layer and Mix materials | a map on a Layer material's Mask; a two-material Mix with a map on Mix (linear, RGB blending) | The bottom material whole with its textures, then the top one with its textures in a group masked by the map, at the node's own value (both materials' textures now show, not only the heavier's) |
| MoonShine attributes | UsdPrimvarReader_* (float, int, float3, normal, point, vector), AttributeMap (a primitive attribute, times its Color) | The mesh's vertex map of that name, as a Weight Map or RGB Vertex Map is drawn |
| MoonShine curvature | CurvatureMap (convex, concave, composite, all; scale, power, invert) | Worked out at each vertex of the mesh as MoonRay's 2H + K (cotangent mean curvature, angle-defect Gaussian, in world units), drawn as a vertex map: per vertex, where MoonRay works it out at each point |
| USD Preview Surface | UsdUVTexture read by the surface's UVs; normal | The texture is its image (it was baked at 512 pixels); a normal wired through a UsdUVTexture with scale 2 and bias -1 is a normal map. MoonRay reads no occlusion or displacement of a UsdPreviewSurface, so neither does MoonLightIPR |
| MoonShine normals | SwitchNormalMap with its choice wired to a map | Baked whole as a tangent-space normal map; its own choice cycles 64 as MoonRay's |
| Box and Sphere geometry | visibility switches, reverse normals, sphere cuts (z min/max, phi max) and MoonRay's UVs on the sphere | The mesh made as MoonRay makes the sphere (pole along z, MoonRay's z min/max of -1 and 1 are distances, not a share of the radius), switched as a Modo mesh |
| MoonRay camera items | depth of field, bokeh, shutter, stereo, tilt-shift | Already drawn; the trace tested them with depth of field off. A camera with depth of field on and no aperture made MoonLightIPR refuse the scene: it now renders sharp, as MoonRay does |

Rows the trace still lists that are its own setup, not gaps: a map on a Combine's scale with nothing wired beneath it,
a Layer's mask or a Mix's mix with no materials, a Colour Correct with no material, a Switch Normal Map with no inputs.
No engine's picture changes with these; MoonRay counts because its scene text changes.

## No GPU change: open

| Area | What | Why open |
|---|---|---|
| Colour Correct material | maps on hue shift, saturation, TMI, mix, or a gain map beside them | Not a single multiply: each would need its own picture of the corrected colours |
| Adjust material | a map on its added emission | Left as it is |
| USD Preview Surface | a map on specularColor (specular workflow) | MoonRay turns the colour into a metal share and colour, not a straight line from the map: shown at the map's average |
| MoonShine projections as sources | a projection node wired straight to a colour (its coordinates as a colour) | Rare; not drawn |
| Box and Sphere | Side Type single-sided | Needs the ray to cull back faces (a GPU change): said in a notice |
| Display filters | ColorCorrect, Clamp, Remap, Constant, Op, Ramp, RgbToFloat, RgbToHsv, Discretize, Convolution, Halftone, Over, Blend, Image; DofDisplayFilter | Would be new operations in the compositor's image-tool path over MoonLightIPR's buffers. Several (Halftone, hue shifts, the depth of field) have no image-tool equivalent: a project of its own, to be decided |
| Render Settings | Lights Seen by the Camera, Displacement, Subsurface Scattering, Shadows, Texture Blur, Geometry Resolution Limit; AOV ticks | Kept MoonRay-only by the decision of 2026-11-30 (MoonLightIPR keeps its own simple controls and its own AOVs): to be decided |
| Ocean Plane geometry | its 48 settings | With the open items below |

## GPU change

Moved here from the no-GPU list after looking at MoonLightIPR's GPU program: diffuse roughness (no diffuse roughness in
its shading at all), an independent clearcoat normal map (the coat takes only a scaled copy of the main normal), the
triplanar projection nodes (six pictures, each side's own placement, MoonRay's transition-width blend), a portal
light's picture.

| Area | What |
|---|---|
| Normals in render space | RgbToNormalMap fed a plain colour, NormalToRgbMap as a colour, TransformNormalMap render to tangent, DistortNormalMap, ProjectPlanar/Triplanar/Camera normal maps |
| Material features | diffuse roughness, independent clearcoat normal, crease attenuation, clearcoat thickness and attenuation colour, fuzz normal, shading tangent maps, metallic edge colour, Fabric's warp and weft, Skin's moisture normal |
| Projections | ProjectTriplanarMap (v1, v2, UDIM) |
| Non-photoreal | DwaToonMaterial (54 inputs), HairToonMaterial (90), ToonMap, ToonDisplayFilter, HairMap, HairColumnMap, HairColorPresetsMap |
| View-dependent maps | DirectionalMap, LODMap, TwoSidedMap, ProjectCameraMap, TransformSpaceMap, AxisAngleMap, DeformationMap, OpenVdbMap |
| Ray switching | RaySwitchMaterial |
| Lights | spread, sidedness, min/max shadow distance, ray termination, spot falloff type, aspect ratio and focal plane, a light's motion blur, presence shadows, transmission lobe switches, a portal light's picture |
| Light filters | Cookie (v1, v2), BarnDoor, Rod, Intensity, Combine, ColorRamp, VDB. XPU2's GPU light filters (light_filter_core.h) could be shared |
| Cameras | Spherical zoom offsets and offset radius, DomeMaster head tilt map |
| Volumes | BaseVolume's ramps, attenuation and diffuse depth ranges, emission colour; VdbVolume's multipliers |
| Display filters | Shadow, TangentSpace (need outputs MoonLightIPR does not make) |
| Render Settings | Pixel Filter and its width |
| Geometry | single-sided Side Type |

### Ranked by the compile time each would add, smallest first

From the 0.5.6.1 compile study: the cost is inlined code in the hot paths (shading, the direct-light loop, the layer
loop); code run once per camera ray, or in one place, adds little. `__noinline__` is ruled out (12-20% slower renders).
A feature can go in a kernel variant compiled only for scenes that use it, as fog and subsurface already are.
Estimates from where the code would sit, not measurements.

| Rank | Item | Where it goes | Expected hit |
|---|---|---|---|
| 1 | Pixel filter and width; spherical camera zoom offsets and offset radius; DomeMaster head tilt | camera ray generation only | negligible |
| 2 | Light min/max shadow distance; ray termination; transmission lobe switches | a few comparisons on the shadow ray and light flags | negligible |
| 3 | Light sidedness; spot falloff type, aspect ratio and focal plane | a sign test and a falloff formula in each light's evaluation | very small |
| 4 | Metallic edge colour; crease attenuation | a few terms in the Fresnel and diffuse | small |
| 5 | Render-space normals (plain RGB to Normal, Normal to RGB, Transform Normal render to tangent) | one more decode mode in the normal layer | small |
| 6 | Rect light spread | the rect light's sampling, inside the direct-light loop | small to moderate |
| 7 | A light's own motion blur | the light's matrix per sample | small to moderate |
| 8 | Clearcoat thickness and attenuation colour | absorption in the coat lobe | moderate |
| 9 | View-dependent maps: Directional, Two-Sided, LOD, Transform Space, Axis Angle, Camera projection | new layer kinds in the hot layer loop | moderate. Could go in a variant |
| 10 | Shading tangent maps; fuzz normal; Skin moisture normal | another per-pixel frame or normal channel in shading | moderate |
| 11 | Triplanar and planar normal-map projections; Distort Normal | several normal look-ups blended | moderate |
| 12 | Volume ramps, depth ranges, emission colour; VDB volume multipliers | fog kernel only | moderate, only scenes with volumes pay |
| 13 | Ray Switch material | a different material per ray kind | moderate to large |
| 14 | Light filters | direct-light loop; could share XPU2's `light_filter_core.h` | large. Should go in a variant |
| 15 | OpenVdbMap; Deformation map | VDB grids and rest positions from surface shading | large |
| 16 | Fabric's warp and weft | a new lobe model | large |
| 17 | Toon material, Hair Toon material, Toon map | new non-photoreal shading models | largest. Must go in a variant |

Not ranked above, added after: diffuse roughness (a term in the diffuse, small), an independent clearcoat normal (a
normal channel, like 10), the triplanar projection nodes (like 11), single-sided geometry (a ray flag, negligible).

Ranks 1 to 5, done 2026-12-07 (scene form 'i', not yet committed; each checked by a render against its plain scene):

| Rank | Done | Left out |
|---|---|---|
| 1 | SphericalCamera Inside Out with an offset radius (such a camera was not drawn); DomeMaster3D interocular distance map | Pixel filter: a render setting, MoonRay-only by the 2026-11-30 decision (kept 2026-12-07). Spherical zoom offsets were already drawn. DomeMaster's head tilt map MoonRay itself does not read (its code is under `#if 0`) |
| 2 | Shadow min/max distance (each light's shadow ray, from the lit point); ray termination lights (lit nowhere but where a transmission path runs out of bounces, unblocked; not seen by the camera); diffuse transmission and mirror transmission as their own visibility switches | An EnvLight's shadow distances |
| 3 | Two-sided and reversed rect and disk lights; a spot's falloff curve (none, linear, ease in, ease out, ease in/out), aspect ratio and focal plane distance | Sphere and cylinder sidedness (a notice) |
| 4 | A metal's edge colour (metallic_edge_color, the edge of the Gulbrandsen conductor Fresnel MoonLightIPR already used with a white edge) | Crease attenuation: the random walk's first direction narrowed by the surface's principal curvatures at the hit, which MoonLightIPR's hits do not carry; a larger change than ranked |
| 5 | RgbToNormalMap fed a colour or an image: a direction in render space, the shading normal | NormalToRgbMap as a colour; TransformNormalMap render to tangent |

The glass crossing also changed: how much light enters glass, and which way it bends, now follow the smoothed normal as
MoonRay's transmission lobe does (MoonRay bends the normal for its reflections alone). It did not remove the milky
halo a tester saw in a glass dragon in MoonLightIPR and not XPU2 (2026-12-07). That came from rough glass (the
dragon's is at MoonRay's default roughness, 0.5): MoonRay counts each crossing of it, in and out, as a glossy bounce
(Glossy bounces, 2 by default), and MoonLightIPR counted it against Total alone, so light went on through the folds
where MoonRay's had stopped. Counted as MoonRay counts it, a row of three rough glass balls went from 1.81x MoonRay's
to 0.99x. The coat over glass and over paint was brought to MoonRay's the same day (coated glass 1.35x to 1.00x,
coated paint 1.03x to 1.00x).

## Not for MoonLightIPR

Render Settings: Sampling, Pixel Samples, Minimum and Maximum Samples, Target Error, Light Sampling and Quality, Light,
Material and Subsurface Samples, XPU2's Generation Samples, First Look, Halting Rule, Halt at Noise and CPU Workers,
Russian Roulette, Clamp From Bounce, the volume quality and sample settings, Presence and Transparency thresholds,
Same Noise Every Frame, EXR compression and parts, Rendering Mode, CPU Threads, Bucket Order. MoonLightIPR has its own
samples and clamps (Render Settings > MoonLightIPR). Items' ray epsilons and bake voxel settings, which are MoonRay's
own precision, also stay out.

## Open items already listed in the soak results

Rect light spread, light links leaving a light out, Modo mesh lights, nested glass, fur length and the ocean plane
(`docs/PARAMETER_SOAK_RESULTS.md`): after the GPU ranks 1 to 5, at the user's word (2026-12-07).
