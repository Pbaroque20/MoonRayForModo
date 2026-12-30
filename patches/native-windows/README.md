# Patches to OpenMoonRay for the native Windows build

These patches are applied to OpenMoonRay's own source to build MoonRay natively on Windows with MinGW-w64 (UCRT64)
for the MoonRay for Modo plugin. This file explains the ones whose reason is not obvious from the diff.

\* Names with an asterisk are proposed candidates for extending MoonRay: classes written for this kit, not DreamWorks' own.

## The patches

- `features/progressive-xpu.moonray.patch` captures native XPU beauty images only
  when a pass has finished. `native-port/modo_pass_preview.h` shares a completed
  image with the session without exposing the film while it changes.
- `features/native-tile-history.moonray.patch` enables the native XPU tile
  order for Auto and passes the render context to the CLI reporter.
  `native-port/xpu_tile_progress.h` collects the tile history for the CLI
  and persistent session in Linux mode. Its viewer advances four brightness
  levels on complete history reports.
- `features/xpu-scheduling-choice.moonray.patch` selects grouped Windows
  traversal by default or Linux traversal with
  `MOONRAY_MODO_XPU_SCHEDULING=linux`. The choice covers the scheduler
  factory, batch order and fine-pass prioritization. The Windows reporter
  samples occupied workers independently of the time-based viewer fade.
- `features/xpu-completed-passes.moonray.patch` limits interactive Windows
  XPU to one progressive pass at a time. The session reads only completed
  beauty images. Linux retains periodic framebuffer updates protected by
  the per-tile checks in `features/xpu-preview-tiles.moonray.patch`.
- `features/infinite-curtain-sky.moonray.patch` tells the rain curtains' overlay
  (`native-port/modo_rainbow.cc`, `rainbow/rain_overlay.h`) whether the ray met
  nothing (`ray.geomID == -1`, `Scene::intersectRay`'s own test). An Infinite
  Depth curtain is part of the sky: only such a ray gains its light, so what
  stands in front, an infinite \*dwOcean among them, hides it. Under the Rainbow
  override's switch, as the overlay is.
- `features/cross-isa.cmake_modules.patch` permits cross-building the AVX2 DSOs
  without running the target metadata exporter on a processor that lacks AVX2.
- `features/instance-indices.moonray.patch` records the existing lower-bound
  check from `tools/port_instance_indices.py` so the series reproduces the build.

- `<repository>.patch` is each repository's base patch: the Windows build itself, its portability changes.
  `sources.json` names each repository, its commit and its base patch. MoonShine has none, for its changes are all
  the plugin's own.
- `features/` holds every change of the plugin's own as a patch of its own: the MoonRay Source Overrides and the rest,
  including the Windows build's changes that a script made. They apply after the bases, in `features/series.json`'s
  order, each on top of those before it. Each is named after its change and its repository
  (`toon-terminator.moonray.patch`), and `series.json` names the script that made it, or the commit where none did.
- Until 2026-12-18 the changes were edits that scripts (`tools/port_*.py`) made to the source tree, kept as one patch
  per repository. `tools/split_native_patches.py` split them into the patches above, giving each line to the script
  that made it, and checked that the bases and the patches rebuild the source tree byte for byte.
- `tools/apply_feature_patches.py` applies them all to a clean checkout of each commit, or those a source tree lacks;
  `--verify` checks that a tree is exactly its patches. A new change goes into a patch of its own at the end of the
  series, not into the tree by a script.
- `cl1-pool-scale.patch` is the CL1 pool scale change alone, for the one-library rebuild. In the series it is
  `features/cl1-pool-scale.moonray.patch`.

## How MoonRay reads the switches of MoonRay Source Overrides

Each change below whose heading names a `MOONRAY_MODO_<NAME>` variable is behind that switch, which MoonRay (or
`denoise.exe`) reads once as it starts. A switch is off only when its variable is `0`; unset, it is on. The kit always
sets each one to `1` or `0` from its preference (`native.environment`), so in Modo the preferences decide; a
`moonray.exe` started by hand, for a headless render or on a farm, renders as Modo does by default. Off, MoonRay does
as its source does. Before 2026-11-17 a switch was on only when set to `1`, so a render started by hand had every one
off; `tools/port_switches_default_on.py` turns that reading into the new one in a tree patched before then.

## Switches on the Source Overrides page that change no source

Ten switches on Preferences > MoonRay Source Overrides are the plugin's own, with no patch behind them. Each is on
by default; off does as MoonRay itself does.

- **Low-latency rendering**: MoonRay runs below Modo's priority and leaves one processor thread free.
- **Load geometry as binary**: the scene's geometry goes to MoonRay as a binary file beside the scene text.
- **N-gons triangulated cleanly**: flat polygons of more than four corners are cut along their outline (ear clipping),
  the same triangles for MoonRay and MoonLightIPR.
- **Blur moving lights**: a light that moves during the shutter has its motion blur switch (`mb`) set.
- **Display filters given the inputs they need**: a display filter missing an input takes the one it starts on, with a
  notice, and one that cannot be given it is left out rather than drawn pink.
- **Bump node in MoonShine graphs**: the MoonShine graph's Bump node turns a height (an image or any texture) into a
  shading normal, as the plugin's Shader Tree Bump layers do (its own ModoTextureMap in height mode, with a bump
  strength). MoonRay has no node of its own for it; off, the node leaves the normal flat.
- **VDB fire coloured by its temperature**: a VDB shape set to blackbody colour glows in the colours of its emission
  grid's temperatures. The kit adds an RGB grid, `modo_blackbody`, to a cached copy of the file
  (`native-port/modo_vdb_grid.cpp --blackbody`: Planck's law over the CIE 1931 matching functions, Wyman, Sloan and Shirley's
  fit, linear Rec.709 or the working space, at a luminance of one, times the grid's value; below 800 K, 800 K's deep red),
  and points MoonRay, XPU2 and MoonLightIPR at it (`entities.resolve_vdb`). MoonRay has no blackbody of its own; off, the
  fire glows in its incandescence gain mult's one colour.
- **VDB sequences when static is unticked**: a VDB shape with MoonRay's own `static` unticked (its geometry changes
  between frames) reads the numbered files beside the one chosen, the one for each frame, with a frame offset and the
  volume hidden or held outside its frames (`entities.vdb_sequenced`, `resolve_vdb`). Off, MoonRay reads the one file.
- **Environment images in every projection** (`MOONRAY_MODO_ENVIRONMENT_PROJECTIONS` outside Modo): an environment
  image or procedural laid by any of Modo's Texture Locator projections renders as Modo renders it. MoonRay's EnvLight
  reads a latitude-longitude picture only, so the kit lays the layer into the environment's composed latitude-longitude
  map (`environment_projections.py`; the geometry adapter's `MR_environment_projected` in
  `native-modo/environment_blend.cpp`, the same arithmetic): Planar, Cylindrical, Cubic, Box, Light Probe (an angular
  map), Triplanar (with its Blending Hardness), Spherical along X or Z or on an unevenly sized locator, Solid (laid as
  Cubic for an image), and UV Map, Implicit UV and Front Projection, which in Modo's own renders show the image's one
  colour at (0, 0) in an environment. Each was read from Modo's renders (`tools/probe_cl_environment_projections.py`,
  an image whose colour is its own coordinates seen by a spherical camera) with the locator's turn, size, wraps, UV
  rotation and repeat modes as Modo applies them to a direction, and compared with MoonRay's render in six perspective
  views (`tools/check_environment_projections.py`). MoonRay, XPU2 and MoonLightIPR show the composed map, so all three
  agree with no change of their own. A picture shrunk into the map is clamped at zero (`environment_layers.CLAMPED`,
  0.6.3.4.1): oiiotool's resize filter rang below zero around a very bright sun (-889 beside an 8K HDRI's 16,000),
  which MoonRay drew as speckles. A Modo Dome Light's picture is laid the same way. Off, such a layer is left out with the notice it had before ("environment images
  require Spherical projection"). The plain Spherical image along Y is unchanged either way.
- **Imported Alembic meshes read from their files**: a mesh Modo's own Alembic import streams (an `AlembicMesh` item, or a
  mesh with an `ABCStreamingDeformer`, beside an `AlembicFile` item) is read again from the .abc by the kit's reader (`native-port/modo_abc_reader.cpp`,
  `extra_geometry.imported_alembic`), with the file's points, faces and velocities. Modo hands a render a mesh of fixed
  size stretched to the file's, without velocities; off, that mesh is rendered as Modo gives it.

## `moonray.patch`: `lib/rendering/mcrt_common/Clock.h`, the heat map's clock on Windows

### What MoonRay does

The heat map output ("time per pixel", `RenderOutput` result `RESULT_HEAT_MAP`) adds up, for every pixel, the time
spent shading the rays that land in it. The time is measured by `mcrt_common::Clock`, an RAII wrapper around
`clock_gettime()`, started and stopped around each batch of work in `RayHandlers.cc`, `ShadeBundleHandler.cc`,
`XPURayHandlers.cc` and `RenderFramePasses.cc` (through `MCRT_COMMON_CLOCK_OPEN`). Its default clock is
`CLOCK_THREAD_CPUTIME_ID`, the calling thread's CPU time. The batches are short, typically tens to hundreds of
microseconds each.

### Why that fails on Windows

On Linux, `CLOCK_THREAD_CPUTIME_ID` is accurate to nanoseconds, so each short batch is measured as it is.

On Windows, a thread's CPU time is only advanced when the scheduler's clock interrupt fires, every 15.625 ms (1/64
second) by default. `clock_gettime(CLOCK_THREAD_CPUTIME_ID)`, as the MinGW-w64 winpthreads library provides it, reads
that tick-based count. So a batch that does not straddle a tick is measured as exactly 0, and one that does is
measured as one whole tick, 15.625 ms, whatever it really took.

In the heat map that gives almost nothing. Measured on the same 160 × 120 render of a lit triangle (16 samples per
pixel, scalar mode), before and after this patch:

| | Before (`CLOCK_THREAD_CPUTIME_ID`) | After (`CLOCK_MONOTONIC`) |
|---|---|---|
| Distinct values in the heat map | 3 | 6,812 |
| Pixels reading exactly 0 | 85.6% | 0% |
| Other pixels | exactly 0.015625 s or 0.03125 s (one or two ticks) | from 0.000148 s up, in fine steps |

Before the patch, the heat map is black with scattered white dots, which are the batches that happened to straddle a
tick. It shows where the clock ticked, not where the render spent its time.

### The change

On Windows only (`#ifdef _WIN32`), `Clock`'s default clock is `CLOCK_MONOTONIC`, which winpthreads backs with
`QueryPerformanceCounter`, a counter with sub-microsecond resolution. Other platforms keep
`CLOCK_THREAD_CPUTIME_ID`, unchanged. `Clock` is used only for the heat map, so nothing else is affected.

### What it changes in meaning, and what upstream might prefer

`CLOCK_MONOTONIC` measures elapsed time between start and stop on the same thread, not CPU time. The two differ only
when the thread is preempted or blocked inside a measured batch. In a render, where the render threads are busy
shading, that is rare, and the heat map's purpose (showing which pixels are expensive relative to others) is kept.

An exact Windows equivalent of thread CPU time at high resolution exists: `QueryThreadCycleTime`, which counts the
thread's CPU cycles. It would need a conversion from cycles to seconds and a Windows-specific code path in `Clock`.
If OpenMoonRay supports Windows upstream, that, or this patch's simpler monotonic clock, is needed for the heat map
to mean anything there.

### How it was checked

- The same scene was rendered before and after, in scalar and XPU modes, and the heat map channel compared (numbers
  above).
- Every other output is unchanged: the display filter check, and a toon scene compared between MoonRay and the
  plugin's own preview renderer, give the same results as before the patch.

## `features/toon-terminator.moonray.patch`: toon materials on coarse smooth-shaded meshes (`MOONRAY_MODO_TOON_TERMINATOR`)

Applied by `tools/port_toon_terminator.py`. Active unless MoonRay is started with `MOONRAY_MODO_TOON_TERMINATOR=0`
(the plugin's preference, on by default); with it 0 MoonRay renders exactly as its source does.

### What MoonRay does

On a smooth-shaded polygon mesh (`smooth_normal`, or a subdivision surface) MoonRay shades with the interpolated
normals, but treats the surface as its flat faces in two places:

- Light culling: for a reflection-only BSDF, light from behind the face's geometric normal is dropped before the lobe
  sees it (`PathIntegrator.cc`, the culling normal; `DistantLight.cc` and the other lights' `sample`;
  `BsdfSlice::getSurfaceFlags`). Every `shadow_terminator_fix` mode also fades light by the geometric normal
  (`BsdfSlice::computeShadowTerminatorFix`).
- Shadow rays start on the flat face (`isRayOccluded`), so near the terminator they hit the neighbouring faces.

### Why it shows with toon

A Lambertian lobe is close to black where the geometric and shading normals part, so the face-shaped cut is not seen.
`DwaToonMaterial`'s toon diffuse (`ToonBsdfLobe`) is lit to the edge of its ramp, so its lit band ends in steps, one
per face, smaller under subdivision but still there. `prevent_light_culling` removes the culling, but not the fade or
the self-shadowing.

![Four renders of the coarse torus: as MoonRay renders it, without light culling and fade, without shadows, and with shadow rays started further out](../../docs/images/toon-edges-why.png)

*The torus as MoonRay renders it (1); without light culling and the geometric-normal fade, still stepped (2); with shadows off, smooth (3); with shadow rays started 0.3 out, smooth (4). The steps come from shadow rays starting on the flat faces.*

### The change

1. The toon diffuse lobe is made spherical, as `prevent_light_culling` makes it, and cuts light off by its own shading
   normal instead of being faded by the geometric one (`BsdfBuilder`, `BsdfToon`, scalar and ISPC; the ISPC side reads
   the switch from a global set once from C++, which assumes one ISPC target, as this build has).
2. At a hit on `DwaToonMaterial`, the triangle, quad and subdivision meshes record how far the smooth surface the
   vertex normals describe lies above the flat face (Hanika, "Hacking the Shadow Terminator", Ray Tracing Gems II,
   2021): `Intersection::mModoSmoothOffset`, a new field in the structure's existing padding, so its size and the
   C++/ISPC layout check are unchanged. Shadow rays toward a light near the terminator start from there: fully when the
   light is at or behind the face, fading out by the time it is 0.1 (in cosine) above it
   (`PathIntegratorMultiSampler.cc` and `.ispc`). Other materials record nothing. Instanced copies are left as they are.

### How it was checked

A torus of 24 × 12 quads with `DwaToonMaterial` under a low distant light (`test-results/issue-129/make_repro.py`):
stepped with the switch off, smooth with it on, in scalar, vector and XPU modes. The same scene with `DwaBaseMaterial`
renders identically with the variable on and off in scalar mode, and within the run-to-run variation of vector and XPU
modes (two renders with it off differ as much).

![A coarse and a subdivided toon torus in MoonRay, each with the switch off and on](../../docs/images/toon-edges-subdivided.png)

*Coarse and subdivided, with the switch off (left) and on (right). Subdivision makes the steps smaller without removing them.*

![A close-up of the lit band, stepped with the switch off and smooth with it on](../../docs/images/toon-edges-closeup.png)

*Close up on the coarse torus.*

## `features/toon-terminator.moonray.patch`: a toon material's albedo output (`MOONRAY_MODO_TOON_ALBEDO`)

Applied by `tools/port_toon_terminator.py`, behind a switch of its own (the plugin's preference, on by default).

### What MoonRay does

The `albedo` material AOV (`Aov.cc` and `Aov.ispc`, `computeAlbedo`) averages `f / pdf` over each lobe's BSDF samples.
For a lobe whose `f` carries the cosine and whose samples are drawn by the cosine, that is its albedo.

### Why it fails for toon

`ToonBsdfLobe` is deliberately flat: its `f` is `albedo × ramp / 2π`, with no cosine, but it is sampled by the
cosine (`pdf = cos / π`). Each sample is then `albedo × ramp / (2 cos)`, which grows without bound towards grazing
directions. On a toon torus at 4 samples a pixel the AOV reaches 202,000 in scalar mode (its true values are under 1).
The denoisers take this AOV as their albedo guide; a guide full of bright specks is read as detail, and the denoised
toon surface comes out as noisy as it was rendered. Clamping or median-filtering the guide afterwards does not recover
it.

### The change

With the switch on, a `ToonBsdfLobe` (`BSDF_LOBE_TOON` in ISPC) contributes its own `albedo()`, the Lambertian
albedo it inherits, the same for every sample. Other lobes are unchanged.

### How it was checked

The toon torus of `test-results/issue-129/make_repro.py` with the albedo and normal guides: the guide stays within the
material's colour (0.9, 0.5, 0.3) in scalar and vector modes, and Open Image Denoise then cleans the toon surface as
it does a `DwaBaseMaterial` one (`test-results/issue-129/check_albedo.py`).

![A toon render, denoised with the switch off and on](../../docs/images/toon-denoise.png)

*The render, then denoised with the switch off (as noisy as rendered: the albedo guide is full of specks) and on.*

## `features/denoise-overrides.mcrt_denoise.patch`: the denoiser cleans its guides first (`MOONRAY_MODO_DENOISE_CLEAN_GUIDES`)

Applied by `tools/port_denoise_overrides.py`, behind the preference "Denoiser cleans its guides first", on by default.
The plugin starts `denoise.exe` with the same environment as MoonRay, so the switch reaches it.

### What MoonRay does

`OIDNDenoiserImpl` hands Open Image Denoise the albedo and normal guides as rendered, and leaves `cleanAux` off: the
guides are taken to be noisy, and the denoiser trusts them less.

### Why that fails

At a preview's sample counts the guides are close to clean (a material's albedo and a surface's normal change little
from sample to sample), but trusted less, they help less: on textured, bumpy and see-through surfaces the denoiser
keeps more of the render's noise and blurs what the guides would have kept. Open Image Denoise's own documentation
advises cleaning the guides with filters of their own and setting `cleanAux` for the best quality.

### The change

With the switch on, each guide is cleaned first by an `RT` filter of its own, in place, and the beauty's filter is
told the guides are clean (`cleanAux`). Off, the guides are used as rendered. OptiX has no such mode: with it the switch
changes nothing in `denoise.exe`. The kit itself cleans the albedo guide for OptiX where a picture was taken through a
`*dwVintageCamera`'s traced glass, whose haze makes that guide noisy, and only where it is noisy (`denoising.cleaned_guide`):
OptiX printed the guide's noise into the picture. The switch turns that off as well.

### How it was checked

MoonRay renders at 16 samples a pixel, denoised by `denoise.exe -mode oidn_cpu` as the plugin runs it, against the
same scenes at 1,024 (8-bit RMS of the displayed picture): a translucent, scaled dragon on a floor 3.58 to 3.27 (4.77
to 4.36 a stop brighter); a glass, a mirror and a skin ball 2.30 to 1.67 where their highlights show, level (2.17,
2.21) at an exposure that clips them. Tried and left out on the same pictures: pulling fireflies down before
denoising helped only by flattening bright highlights' edges, which would dim a thin rim light too; giving OptiX's HDR
model the picture's brightness (`optixDenoiserComputeIntensity`), and OptiX's AOV model, each gave a picture identical to
MoonRay's own (OptiX measures the brightness itself when it is not given one).

## `features/crypto-volumes.moonray.patch`: volumes in Cryptomatte (`MOONRAY_MODO_CRYPTO_VOLUMES`)

Applied by `tools/port_crypto_volumes.py`, behind a switch of its own (the plugin's preference, on by default).

### What MoonRay does

Cryptomatte records the surface a camera ray, or a presence continuation of it, hits (`PathIntegrator.cc`,
`computeRadianceRecurse0`; in vector and XPU modes `ShadeBundleHandler.cc` and `Film.cc`), at the ray's full pixel
weight. Volumes on the way are never recorded, and `computeRadianceVolume` is called with `cryptomatteFlags = 0`.

### Why that fails

A cloud, smoke or fog has no matte. And a surface behind a thick volume has as much coverage as one in the clear, so
where a volume lies in front of a surface the coverages in a pixel add up to more than the volume and surface hide
together; where it lies in front of nothing they add up to less than the pixel's alpha (by 0.60 in the test below).

### The change

- As the frame starts (`PathIntegrator::update`), each layer assignment that holds a volume shader is mapped to the
  Cryptomatte IDs on its geometry's `primitive_attributes` UserData: the first `deep_id_attribute_names` entry, and
  the plugin's `modo_material_id` and `modo_asset_id`. `VdbGeometry` declares `primitive_attributes` for this; it reads
  nothing else from it (`ModoCryptoVolumes.h`).
- At the end of `computeRadianceVolume` for a camera ray (depth 0, lobe type 0; scalar, vector and XPU all march
  volumes there), the `VolumeProperties` steps of the march are walked: each step's share of the opacity, by luminance
  of its extinction as MoonRay's own volume surface depth has it, goes to the step's assignment (the densest volume in
  it). Each volume is recorded once per ray with `addSampleVector` (which locks the pixel), with that share times the
  ray's pixel weight as coverage, at the depth its share is centred on, facing the camera, with the volume's light as
  its beauty. A ray stopped by the transmittance threshold gives what is left to the last volume.
- What shows through the volumes so far is kept for the surface the ray then hits, and for presence surfaces after it:
  per thread for a scalar camera sample, and in `CryptomatteData` for vector and XPU, where `mPresenceDepth` gives up
  16 bits to a 16-bit `mVolumeFront` (the struct is at its 64-byte bound). Those surfaces are recorded at their weight
  times it, and a presence continuation ray inherits it.

### How it was checked

A VDB ball of fog with a hole, in front of two boxes on a floor, with an object Cryptomatte and with all three
categories, rendered in scalar, vector and XPU modes (`test-results/crypto-volumes`): with the switch on, every
pixel's coverage equals its alpha (to 1e-4) in every category and mode, and the fog's matte has the ball's shape and
hole; with the switch off, the output is MoonRay's (no fog matte; coverage short of alpha by up to 0.60).

A partly see-through pane behind the fog shows a separate issue in MoonRay's alpha, not changed here: past a presence
surface, the alpha (`transparency = (1 - presence) * presenceTransparency` in `computeRadianceRecurse0`) leaves out the
volume in front, so with fog of 0.60 in front of a 0.4 pane against the sky MoonRay's alpha is 0.40 where the fog and
pane hide 0.76. The coverage is 0.76.

![A ball of fog in front of two boxes, the fog's matte, and the boxes' matte without and with the switch](../../docs/images/crypto-volumes.png)

*The check scene at 16 samples a pixel (vector): the render, the fog's own matte, and the boxes' matte with the switch off (bottom left, solid behind the fog) and on (bottom right, faded where the fog hides the box).*

## `features/fog-alpha.moonray.patch`: fog in front of a see-through surface in alpha (`MOONRAY_MODO_FOG_ALPHA`)

Applied by `tools/port_fog_alpha.py`, behind a switch of its own (the plugin's preference, on by default).

### What MoonRay does

In scalar mode, `computeRadiancePresence` sets a presence surface's transparency to
`(1 - presence) * presenceTransparency`. The cutout branch of `computeRadianceRecurse0` just above multiplies by the
volume's transmittance alpha ("We also multiply by the volume's transmittanceAlpha"); the presence branch does not. In
vector and XPU modes a camera path's alpha is the sum of its entries (`fillBundledRadiance`; the miss branches of
`RayHandlers.cc` and `XPURayHandlers.cc`): a surface after a volume counts its pixel weight in full, and the volume's
opacity is counted only for a ray that misses.

### Why that fails

Where the fog's own opacity is not counted, fog in front of a presence surface is missing from alpha. Fog hiding 0.60
in front of a pane of presence 0.4 against the sky gives an alpha of 0.40, where the two hide 0.60 + 0.40 x 0.4 = 0.76.
The picture composites thinner than it renders.

### The change

- Scalar: the presence transparency is multiplied by `reduceTransparency(vt.mTransmittanceAlpha)`, as the cutout's is.
- Vector and XPU: `PathVertex` gains `modoFogFront` (1 at the camera: how much of what lies behind the volumes passed
  so far shows through) and `modoFogPending` (0 at the camera: those volumes' opacity not yet counted). RayState's ISPC
  padding gives up the 8 bytes (`RAY_STATE_MEMBERS_PAD` 28 to 20, 76 to 68). After a camera ray's volumes are marched,
  `pending += pathPixelWeight * front * (1 - transmittance)` and `front *= transmittance`. A camera ray's alpha entry is
  `pending + front * MoonRay's alpha`; a miss, a hit light or a hit on geometry with no material counts `pending`
  alone. A presence continuation keeps `pending` only when the surface it leaves has presence 0 (it is not shaded and
  so counts nothing). A cutout counts `pending` and nothing behind it.
- Without the switch the two floats stay 1 and 0, and every alpha is MoonRay's.

### How it was checked

The fog ball of the Cryptomatte check with a pane of presence 0.4 between it and the boxes
(`test-results/fog-alpha`), scalar, vector and XPU: with the switch on, every pixel's alpha equals the sum of its
Cryptomatte coverages (0.0000 worst difference; 0.76 at the pane against the sky); off, MoonRay's (0.36 worst). Colour
is unchanged: identical in scalar, and in vector within the run-to-run noise of two renders with the switch off. In a
scene without a presence surface the alpha is unchanged.

![A pane behind fog against the sky, with its alpha as MoonRay makes it and with the switch on](../../docs/images/fog-alpha.png)

*A pane of presence 0.4 with fog in front of it and sky behind (left); its alpha with the switch off, the pane alone (middle), and on, the fog counted in front of the pane (right). 16 samples a pixel, scalar.*

## `features/camera-light-lpe.moonray.patch`: a light the camera sees, in light path outputs (`MOONRAY_MODO_CAMERA_LIGHT_LPE`)

Applied by `tools/port_camera_light_lpe.py`, behind a switch of its own (the plugin's preference, on by default).

### What MoonRay does

The miss handlers in vector and XPU modes (`RayHandlers.cc` and its copy, `XPURayHandlers.cc`) declare two variables again inside
their branches: `hitLight`, so that the one the light path code asks is always null, and `lpeStateId` in that code's case 1, so
that the state it accumulates with stays -1. A light a camera ray sees past every surface reaches no light output. Scalar mode has
it right. `C<L.'modo_environment'>`, the kit's Environment background output, was black in vector and XPU modes.

### The fix

The light seen is kept, and the transition to it made, where the camera ray's state is valid. Both handlers need it: with
`RayHandlers.cc` alone, an XPU render's tiles have the output only where they fell back to the CPU, in blocks.

### What the plugin does with it

With Alpha on, a render also holds the Environment background. A PNG, TIFF or Targa has it taken out before its colour is divided by
alpha (`image_formats.with_alpha`): a soft edge is part surface and part environment while alpha counts the surface alone, so
that dividing clipped those edges to white. On a test soft edge of alpha 0.125, the stored colour went from 1.0 to 0.80 on XPU2 and
0.81 on XPU, against 0.81 and 0.82 with the environment hidden from the camera. An EXR keeps its colour as rendered, and holds
the channel for a compositor. A MoonRay EnvLight item has no such label, so soft edges in front of one are not helped.

XPU2 follows the switch (`modoSwitches` 8). Off, MoonRay is as its source has it, and pictures are as they were.

## `features/mirrored-meshes.moonray.patch`: mirrored meshes face outward (`MOONRAY_MODO_MIRRORED_MESHES`)

Applied by `tools/port_mirrored_meshes.py`, behind a switch of its own (the plugin's preference, on by default).

### What MoonRay does

`PolygonMesh::transformPrimitive` moves a mesh's vertices by its `node_xform` with its faces in the order given, so a placement
that mirrors the mesh (a negative scale) turns every face's winding over: Embree's geometric normal, from the winding, points
inward. The mesh's own normals go through the inverse transpose and keep pointing out. At a hit MoonRay turns both normals to
the side the ray came from by the geometric one, and the shading normal ends up facing away from the camera: a mirrored mesh
with vertex normals renders black (a tester's Modo scenes). One without them is shaded by smooth normals made from the
turned-over faces, and comes out slightly wrong.

### The fix

`PolyMesh` and `OpenSubdivMesh` reverse the orientation of a mirrored mesh as they tessellate (`reverseOrientation`, which
`reverse_normals` uses), so its winding is outward again; a mesh both mirrored and set to `reverse_normals` is not reversed.
Its own normals are negated for `reverse_normals` alone, as before; smooth normals `PolyMesh` makes from a mirrored mesh's faces
are negated where they are made (in `initAttributesAndDisplace`, after any displacement), as the mirror turned them over.

A cube of quads, lit from one side, mirrored and beside the same cube with the mirror baked into its vertices:

| | MoonRay as it is | With the switch | Mirror in the vertices |
|---|---|---|---|
| quads, with normals | 0.0 (black) | 62.03 | 62.03 |
| quads, without normals | 32.45 | 42.36 | 42.36 |
| triangles, with normals | 0.0 (black) | 62.02 | 62.03 |
| triangles, without normals | | 41.11 | 41.11 |

XPU2 follows the switch (`modoSwitches` 16: the same winding reversal of a mirrored mesh it bakes; mirrored instances were
already right) and gives the same values within its noise. Off, MoonRay is as its source has it, and pictures are as they were.

## `features/dso-search.scene_rdl2.patch`: MoonRay starts with any PATH (`MOONRAY_MODO_DSO_SEARCH`)

Applied by `tools/port_dso_search.py`, behind a switch of its own (the plugin's preference, on by default).

### What MoonRay does

As it starts, `DsoFinder::guessDsoPath` reads each PATH entry as a folder, looking for `moonray.exe` so as to find the scene
classes beside it. It checks only that an entry exists, so an entry that is a file stops MoonRay before any scene is read: a
tester whose PATH named `c:\Windows\System32\cmd.exe` got "filesystem error: directory iterator cannot open directory: Not a
directory" on every preview and every `.rdla`. It compares names without their extension with `moonray.exe`, which never
matches on Windows, so it always reads the whole of PATH. `SceneContext::loadAllSceneClasses` reads `RDL2_DSO_PATH` the same way.

### The fix

Entries that are not folders, or cannot be read, are passed over without throwing, and `moonray.exe` is matched by its whole name,
so the look stops at the first folder holding it (the kit puts its runtime first). Checked with `cmd.exe` in PATH: MoonRay's own
stops with the error above; with the switch on, the scene renders.

### What the plugin does with it

The kit also hands MoonRay a PATH of folders only (`native.folders_only`), so a runtime without this patch starts too. Off,
MoonRay is as its source has it.

## `features/crypto-once.moonray.patch`: each Cryptomatte sample counted once (`MOONRAY_MODO_CRYPTO_ONCE`)

Applied by `tools/port_crypto_once.py`, behind a switch of its own (the plugin's preference, on by default).

### What MoonRay does

In vector and XPU modes a camera path reaches the film as several radiance entries, which film threads can add at once.
`Film::addSampleBundleHandlerHelper` gives the path's surface its Cryptomatte coverage with the first of them: it reads
the path's `CryptomatteData::mIsFirstSample`, adds the sample, then clears the flag.

### Why that fails

Two threads that read the flag before either clears it both add the coverage. Now and then every sample of a pixel is
counted twice, and its mattes add up to twice its alpha (coverage 2.0 for an opaque surface).

### The change

With the switch on, the flag is read and cleared in one atomic exchange (`modoTakeFirstSample`, `ModoCryptoOnce.h`),
so one entry alone adds the coverage. Off, MoonRay's read then clear.

### How it was checked

Vector renders of the fog Cryptomatte scene at 480 x 270 and one sample a pixel, counting pixels whose coverage goes
over 1: 2 of 16 renders without this switch had one (one with fog in Cryptomatte on, one with it off); then 2 of 54
off and none of 54 on. A rare race is not proven gone by this, but the exchange leaves no
window for it.

## `features/drain.moonray.patch`: a stopped render finishing the tiles in hand (Stop finishes the tiles in hand)

Applied by `tools/port_drain.py`. The plugin's preference "Stop finishes the tiles in hand" (on by default) decides
whether the plugin asks for it; off, MoonRay is stopped as its own source stops it.

### What MoonRay does

A render can be stopped at once (cancelled), which leaves the samples then in flight unpaid: the tiles the workers
were on stay dark or coarse in the picture. Or it can be stopped at the end of a pass, which may be most of the render
away.

### Why that fails for a preview

When a preview is stopped by hand, or by Smart Render once its picture is clean enough, the picture is kept and
denoised. Stopped at once, it has dark and coarse patches where the hard tiles were, which the denoiser smears.

### The change

`RenderDriver::requestDrain` (reached through `RenderContext::requestDrain`, which the plugin's persistent session
calls when asked): the workers take no new tiles, the tiles in hand are rendered to the end, the queues are drained as
at the end of any pass, and the frame ends there as a finished one, every buffer written. It does nothing unless asked.

### How it was checked

A preview stopped part way with the switch on and with it off: on, the session is asked to drain and the frame ends as
a finished one; off, the plugin does not ask, and stops as MoonRay's own stop does
(`tools/probe_drain_override.py`).

## `features/usd-specular.moonray.patch`: UsdPreviewSurface's specular colour (`MOONRAY_MODO_USD_SPECULAR`)

Applied by `tools/port_source_switches.py`, behind a switch of its own (the plugin's preference "UsdPreviewSurface
specular colour", on by default).

### What MoonRay does

With `useSpecularWorkflow` set, UsdPreviewSurface adds no highlight at all: its source says "We can't support this until
we implement Schlick fresnel so do nothing for now."

### Why that fails

A material made in the specular workflow, as USD and MaterialX assets often are, renders as if it had no reflection.

### The change

`BsdfBuilder::addSchlickReflection` (a GGX lobe, or a mirror when the roughness is 0, with Schlick's Fresnel from the
`specularColor` at normal incidence) is added in that workflow, in the scalar and vector code. Off, nothing is added.

### How it was checked

A ball in the specular workflow under a rectangle light, rendered with the switch on and off: on, it has its highlight;
off, none (mean difference 47 across the picture).

## `features/opaque-alpha.moonray.patch`: an image without alpha reads as opaque (`MOONRAY_MODO_OPAQUE_ALPHA`)

Applied by `tools/port_source_switches.py`, behind the preference "Images without alpha are opaque", on by default.

### What MoonRay does

`BasicTexture`, and `UdimTexture` for an image named with `<UDIM>`, sample through OpenImageIO, whose fill value for a
channel the image does not have is 0. An image with three channels has an alpha of 0 wherever a material reads it.

### Why that fails

An `ImageMap` with `alpha_only`, or anything taking a texture's alpha as a mask or presence, reads an ordinary RGB image as
fully transparent. The plugin's image layers also recover unassociated colour by dividing by the image's alpha
(`ModoTextureMap` blend 5), so a colour read through such an image is multiplied by a million: a `<UDIM>` tile set lit a
whole scene white until `UdimTexture` had the change too.

### The change

The fill is 1 for every quality level of the texture, in `BasicTexture` and in every tile of a `UdimTexture`: a missing
alpha channel is opaque, as `ImageMap`'s alpha-only mode documents. Off, OpenImageIO's 0.

### How it was checked

An `ImageMap` with `alpha_only` on a three-channel texture as a ball's albedo: white with the switch on, black with it off.

## `features/transmission-roughness.moonshine.patch`: rough glass under a mirror smooth surface (`MOONRAY_MODO_TRANSMISSION_ROUGHNESS`)

Applied by `tools/port_source_switches.py`, behind the preference "Rough glass under a smooth surface", on by default.

### What MoonRay does

`DwaBaseLayerable::createLobes` builds a mirror reflection and mirror refraction pair whenever the surface roughness is 0,
even when `use_independent_transmission_roughness` gives the transmission a roughness of its own.

### Why that fails

Frosted glass under a polished surface (roughness 0, transmission roughness above 0) refracts as clear glass.

### The change

The mirror pair is used only when the transmission is also mirror smooth, or there is none; otherwise the microfacet
lobes, which take the transmission roughness. Off, MoonRay's test on the surface roughness alone.

### How it was checked

A smooth glass ball with a transmission roughness of 0.6 in front of a small bright light: with the switch on the light
seen through the ball is blurred, off it is sharp (mean difference 22).

## `features/auto-xpu.moonray.patch`: Auto renders on the graphics card first (`MOONRAY_MODO_AUTO_XPU`)

Applied by `tools/port_source_switches.py`, behind the preference "Auto renders on the graphics card first", on by
default. It is in Preferences > MoonRay > XPU (graphics card), not on the Source Overrides page.

### What MoonRay does

`RenderContext::startFrame` starts the Auto execution mode in vector mode. The XPU branch is in the source, commented out
("Uncomment the following to have AUTO mode start with XPU").

### Why the plugin changes it

On a machine with a supported graphics card, Auto then renders on it, which is much quicker; a scene with something XPU
does not support still falls back (`allowUnsupportedXPUFeatures` is false).

### The change

Upstream's own branch, taken with the switch on. Off, Auto starts in vector mode as MoonRay's source does.

### How it was checked

The same scene in Auto: MoonRay's log says "Executing an XPU render since execution mode was set to auto." with the switch
on, and "Executing a vectorized render since execution mode was set to auto." with it off.

## `features/scalar-emission.moonray.patch`: VDB fire from temperature or flames grids (`MOONRAY_MODO_SCALAR_EMISSION`)

Applied by `tools/port_scalar_emission.py`, behind a switch of its own (the plugin's preference, on by default).

### What MoonRay does

`VdbVolume::initEmissionSampler` (`lib/rendering/geom/prim/VdbVolume.cc`) takes only an RGB grid (`openvdb::VectorGrid`) as a
VDB's emission grid. Any other is refused at load with `Emission grid: "flames" is not an RGB grid.`, and the whole VDB
geometry is dropped from the render, smoke included. EmberGen, Houdini and Blender write their `temperature`, `flames` and
`heat` grids as single values (float grids), so none of their fire glows: a tester's EmberGen explosion rendered as an
empty floor.

### The fix

A float emission grid is read and made into an RGB grid of the same shape (its topology copied, tiles kept as tiles), each
value v as (v, v, v), its background and transform kept (`modoGreyGrid`). From there MoonRay goes on as with an RGB grid:
the emission sampler, its distribution, the emission sample rate. The VDB volume's `incandescence_gain_mult` gives the glow
its colour and strength.

JangaFX's free Midair Explosion (frame 40, emission grid `flames`, incandescence gain mult (24, 9, 2.4)), 480 x 300, 16
samples a pixel:

| | MoonRay as it is | With the switch |
|---|---|---|
| MoonRay (scalar) | the VDB dropped: an empty floor | the fire, lighting the floor (691 s) |
| XPU2, graphics card | | the same picture (116 s) |
| XPU2, processor | | the same picture (969 s) |

XPU2 follows the switch (`xpu2_geom.cc` makes the grid by the same steps, for the card, the host and the emission
distribution); its average matches MoonRay's within 0.001%, the card's and the processor's pictures within 0.007 a pixel.
The MoonLightIPR preview follows it too: its single-number grid is expanded to grey colours once (`moonlightipr_volumes.py`).
Off, MoonRay is as its source has it.

## `features/tilt-shift.moonray.patch`: a tilt-shift camera (`MOONRAY_MODO_TILT_SHIFT`)

Applied by `tools/port_tilt_shift.py`, behind a switch of its own (the plugin's preference, on by default).

### What MoonRay does

MoonRay has no tilt-shift camera. `PerspectiveCamera` focuses on a plane square to the view, `dof_focus_distance` away
(`getFocusPlaneHitPoint`), and its film offset moves the picture without turning the camera, which is a tilt-shift
lens's shift. A tilt-shift lens can also tilt against the film, which swings the plane of focus (Scheimpflug's rule):
a slanting street sharp from near to far, or only a narrow band of the picture sharp, the miniature look.

### The change

A new camera class, `TiltShiftCamera`, written by the port from `PerspectiveCamera` itself, so the two stay alike:

- `dso/camera/TiltShiftCamera`: `PerspectiveCamera`'s DSO, with `lens_tilt` and `tilt_direction` (degrees) declared
  after every attribute the two share (so those are laid out as in `PerspectiveCamera`), and the film offsets labelled
  as the lens's shift.
- `lib/rendering/pbr/camera/TiltShiftCamera.{h,cc}`: `PerspectiveCamera`'s code with its own attribute keys. Its depth of
  field rays meet a tilted plane of focus (`getTiltedFocusPlaneHitPoint`): through the point the focus distance down the
  view, leaning about a hinge line f / sin(tilt) from the axis on the side `tilt_direction` points to (below the camera
  at 0, to its right at 90), so that its slope from the camera is focus distance * sin(tilt) / f (Merklinger's hinge
  rule), f in the scene's units as `ProjectiveCamera` turns the focal length's millimetres into them.
- `pbr/core/Scene.cc` makes one for the class; the build lists both.

With no tilt, or with the switch off (`MOONRAY_MODO_TILT_SHIFT=0`), the plane's sum is `getFocusPlaneHitPoint`'s, step
for step: a tilt-shift camera's picture is byte for byte its perspective camera's (640 x 400 renders of rows of boxes,
checked). Off, the plugin also writes the camera as a `PerspectiveCamera` (same lens and shift, no tilt), which is
MoonRay as its source has it. The tilt shows only with depth of field on. XPU2 tilts the plane by the same sums
(`cpu_scene.h` reads the class and works its plane out as `updateImpl` does; `camera_core.h`'s `perspectiveRay` meets
it), and MoonLightIPR too (`moonlightipr_scene.lens_focus_tilt`, the kernel's `lensRay`). Its runtime holds
`TiltShiftCamera.dll` and `TiltShiftCamera.so.proxy`, and the rebuilt `librendering_rndr.dll`.

## `features/displaced-hard-edges.moonray.patch`: displaced hard edges stay sharp (`MOONRAY_MODO_DISPLACED_HARD_EDGES`)

Applied by `tools/port_displaced_hard_edges.py` (after `tools/port_mirrored_meshes.py`), behind a switch of its own (the
plugin's preference, on by default).

### What MoonRay does

`PolyMesh::initAttributesAndDisplace` drops a displaced polygon mesh's own normals. It makes smooth normals for its points,
displaces each point once along its own (so the surface stays closed), then smooths the shading normals again over the
displaced shape. An edge the mesh had hard (Modo's smoothing angle: its corner normals differ there) shades round: a displaced
box's edges look like a pillow's, where Modo keeps them sharp.

### The fix

The displacement is unchanged. Afterwards each tessellated face corner gets a shading normal of its own where the faces about
its point disagreed as given (their input corner normals more than about a degree apart): the normalized sum of the displaced
faces' normals (`PolyMeshCalcNv`'s own, in its order) over the faces that agreed with that corner's. Every other corner keeps
its point's normal bit for bit, and a mesh with no hard edge renders as before. `QuadMesh` and `TriMesh` read the corners'
normals at a hit, weighed as MoonRay weighs its points' normals (`Interpolator::interpolateVertices`), and for the toon
terminator and curvature (`get*Attributes`). Reversed and mirrored meshes turn their corners over with their faces. The
corners live last in `PolyMesh`, after every member MoonRay has. The rule is written once, in `native-port/modo_hard_edges.h`
(copied into the tree as `geom/prim/ModoHardEdges.h`). The kit writes each polygon's own normal at its corners for a displaced
flat-shaded polygon mesh, so every edge of it stays hard. Subdivision surfaces are not changed.

XPU2 makes the same corners from the same faces in `xpu2_geom.dll` (it includes `native-port/modo_hard_edges.h`: its runtime
loads the pinned reference MoonRay's geometry library, which this patch does not reach) and hands them over as face corner
normals. MoonLightIPR displaces each point once as before, then splits the drawn points where their corners disagree and
shades each side on its own (`hardEdgeVertices`, scene form `e`).

A box of 2.4 m sides, displaced 5 cm by an image, Modo's 40 degree smoothing (`tools/probe_cl_hard_edges.py` and
`tools/probe_cl_smooth_render.py`, `PROBE_SHAPES=box`): with the switch, the pixels that change lie along the box's edges
alone, in all three engines (2.4% of MoonRay's picture), the faces bit for bit as before, and no edge opens. MoonRay and XPU2
differ by the same amount with the switch on as off (their sampling alone). Off, MoonRay is as its source has it.

## `features/mirror-outside-total.moonray.patch`: glass and mirrors past Total bounces (`MOONRAY_MODO_MIRROR_OUTSIDE_TOTAL`)

Applied by `tools/port_mirror_outside_total.py`, behind a switch of its own (the plugin's preference, on by default).

### What MoonRay does

`computeRadianceRecurse` (scalar) and `PathIntegratorBundled.ispc` (vector and XPU) end a path's indirect lighting once its
ray depth reaches `max_depth`, and the ray depth counts every bounce, a pass through smooth glass included. Total bounces (4
unless changed) so cut glass off before Mirror / Refraction (`max_mirror_depth`) did: a ray through a glass teapot crosses
four surfaces to pass one wall, more at its base, and ended inside the glass, black; a tester's watch dial went black under
its crystal's layers. Raising Mirror / Refraction alone changed nothing; raising Total too made glass slow, as MoonRay follows
every lobe at every hit (at least one sample a lobe), reflection and refraction, so a path doubles at each surface.

### The fix

A path that has reached Total goes on through mirror and refraction lobes alone, up to Mirror / Refraction, and at each such
hit follows one of them, chosen at random in proportion to the luminance of its sample's throughput, that throughput divided
by its chance (`PathIntegratorMultiSampler.cc` and `.ispc`, a hash of the pixel, its sample, the depth and the sequence for
the choice, `core/ModoMirrorDepth.h`). Diffuse and glossy bounces stop at Total as before; before Total nothing changes.

Four nested glass spheres, Total 4, 200x200 at 4x4 samples: off, the middle 0.111 in 2.2 s; on, Mirror / Refraction 8, 0.894
in 4.5 s (scalar) or 3.4 s (vector), against 0.893 from MoonRay with Total raised to 12 (every lobe followed, 22 s), the mean
difference 0.014 (noise); at 16, 5.5 s. A first version that only left mirror bounces out of Total, every lobe still
followed, took 21.8 s at 8 and did not finish at 16. XPU2 picks its lobe the same way (`async_integrator.h`, a pass over the
hit's mirror lobes first) and matches (0.894). MoonLightIPR follows one way at each surface already: a smooth or thin glass
crossing goes on past Total up to Mirror / Refraction, which the kit now hands it (scene form `f`). Off, MoonRay is as its
source has it.

## `features/thin-glass-shadows.moonray.patch`: light through thin glass to its shadows (`MOONRAY_MODO_THIN_GLASS_SHADOWS`)

Applied by `tools/port_thin_glass_shadows.py`, behind a switch of its own (the plugin's preference, on by default).

### What MoonRay does

Shadow rays stop at any surface but one less than wholly present (presence shadows, `accumulateRayPresence`): glass casts as
dark a shadow as paint, and what lies under it is lit only by bounced light, which never finds a small light and which
DwaBaseMaterial takes through glass only with Casts Caustics on. A tester's watch crystal left its dial in shadow.

### The fix

A shadow ray that meets a material with Thin Geometry on takes it as present only as far as it does not let light through:
its presence times 1 - transmission x the luminance of its transmission colour x (1 - metallic), its values as set (not
through a map); its attributes are looked up by name once per material class a thread (any class with `thin_geometry` and
`transmission`). Only shadow rays that go through presence take this road; the kit turns presence shadows on where the scene
has such glass (Automatic Presence Shadows, `presence_shadows.py`). Solid glass is as before.

A thin glass pane (80% transmission, light blue) over a floor beside an opaque board: the floor under the pane 0.22 off, about
0.45 on (open floor 0.50), the board's shadow unchanged, the same render time; scalar and vector alike. XPU2
(`dwaTreePresence`, `MatModoThinGlassShadows`) and MoonLightIPR (its presence any-hit, `thinGlassShadows`) do the same:
XPU2 0.24 to 0.50 against MoonRay's 0.24 to 0.49. Off, MoonRay is as its source has it.

## `features/toon-lines.moonshine.patch`: toon lines without gaps (`close_line_gaps`)

A new attribute of `ToonDisplayFilter`, behind the preference "Toon lines without gaps", on by default; with it off the
plugin does not write the attribute and the filter renders as MoonRay's own.

### What MoonRay does

The edge detectors answer on either side of a crease and next to nothing at its middle, and `saturate` makes that no ink:
a line comes out as two, with the surface showing between them, broken into dashes by the pixels' staircase. More samples
only clean it.

A toon head as a tester rendered it before the change: the outline and the creases of the face come out doubled and
dashed, the surface showing through the middle of each line. Images by Ironic3D.

![A toon-shaded head on a grey floor, its outline and the lines of its face drawn by a Toon display filter (image by Ironic3D)](../../docs/images/toon-line-gaps-head.png)

![Close up of the face: the lines of the ear, nose and mouth are two thin lines with the skin between them, broken into dashes (image by Ironic3D)](../../docs/images/toon-line-gaps-face.png)

![Close up of the shoulder's outline: a dashed light line runs inside the black ink (image by Ironic3D)](../../docs/images/toon-line-gaps-shoulder.png)

### The change

Near an edge (the nine pixels around this one not on one surface), a pixel takes the most of, along each of four axes, the
lesser line of its two neighbours. The depth and normal inputs' window widens by 2 to give the neighbours their kernels.

The result: with the switch on, the lines come out whole, one solid stroke along each edge, here the lines alone
(Output Mode set to lines), white on black, on the material ball.

![The material ball's toon lines alone, white on black, each edge one solid unbroken line](../../docs/images/toon-line-gaps-fixed.png)

## `features/toon-lines.moonshine.patch`: toon lines apart from the shading (`output_mode`)

A new attribute of `ToonDisplayFilter`, behind the preference "Toon lines apart from the shading", on by default; with it
off the plugin does not write the attribute and the filter renders as MoonRay's own.

### What MoonRay does

`ToonDisplayFilter` multiplies its cel shading by its ink, `result * min(inkD, inkN)`: the lines and the shading come out
as one picture.

### Why the plugin changes it

Artists composite toon lines over the shading themselves (a colour, a width, a different weight per shot), which needs the
lines as a picture of their own.

### The change

`output_mode`: 0, shading and lines (MoonRay's); 1, the lines alone, as much white as there is ink on black; 2, the shading
without its lines. Two Toon filters, one of each, are two buffers of the preview and two channels of the EXR.

### How it was checked

Built (`ninja bin/ToonDisplayFilter.so bin/ToonDisplayFilter.so.proxy` in `build/native-renderer-avx`), and rendered by
`tools/check_toon_lines.py`: each Output Mode's Toon channel, with and without closing the gaps.

## `features/toon-lines.moonshine.patch`: toon lines in a colour (`ink_color`)

A new attribute of `ToonDisplayFilter`, behind the preference "Toon lines in a colour", on by default; with it off the
plugin does not write the attribute and the lines are black, as MoonRay draws them. Asked in issue 134.

### What MoonRay does

The ink only darkens: `result * ink` makes every line black. A tester laying the lines over the beauty took the lines
alone (white on black), inverted them and multiplied, and could not fade them without showing white.

### The change

`ink_color` (black by default): where Output Mode draws the shading with its lines, each pixel is the shading where there
is no ink and the ink's colour where there is, `result * ink + ink_color * (1 - ink)`; black ink is MoonRay's own picture.
The lines alone stay white on black: they are the lines' cover, a matte.

Kit side (not MoonRay's source, so no switch): the Compositor's Ink Lines node lays a colour over a picture through such a
matte, Mix fading the lines towards the picture beneath; and a buffer of the lines alone is saved as the lines in their Ink
Color with their cover as alpha (premultiplied in OpenEXR, straight in PNG, TIFF and Targa).

The material ball with red ink:

![The material ball's cel shading with its lines drawn in red](../../docs/images/toon-ink-color.png)

### How it was checked

Built (`ninja bin/ToonDisplayFilter.so` in `build/native-renderer-avx`, a runtime on PATH) and rendered three times on the
material ball: black ink, red ink, and the lines alone. Where there is no ink the red render matches the black one within
3e-6, and where there is, the shading plus red as much as the lines cover, within 6e-5; the lines alone stay white on
black. The Ink Lines node gives the same values from the compositor program, the image tool and the probe's arithmetic
(`tests/test_toon_ink_lines.py`).

## `features/toon-lines.moonshine.patch`: toon lines smoothed (`smooth_lines`)

A new attribute of `ToonDisplayFilter`, behind the preference "Toon lines smoothed", on by default; with it off the plugin
does not write the attribute and the lines are as MoonRay draws them. Asked in issue 134.

### What MoonRay does

An outline comes from depth. The jump in depth across a silhouette is far over any threshold, so each pixel of an outline
is all ink or none, and the outline steps with the pixel grid along every curve. Lines from normals, which change
gradually, are already soft.

### The change

Where the line changes within the nine pixels around a pixel, the line (with its gaps closed, where that is on) is worked
out over the 7 x 7 pixels around it and blended along its own direction, as FXAA does a picture's edges: two and four taps
read between pixels along the line, up to four pixels long, the four-tap result kept unless it leaves the range of the
pixel and its corners. A step becomes as much ink as the line covers there; a line's inside and its straight runs stay as
they were. The depth and normal inputs' window widens by 6 to give the 7 x 7 pixels their kernels. Elsewhere nothing more
is read.

The material ball's lines alone, close up: Laplacian of Gaussian above and Sobel below, as MoonRay draws them on the left
and smoothed on the right.

![Close-ups of the material ball's toon outline, stepped on the left and smooth on the right, for two edge detectors](../../docs/images/toon-smooth-lines.png)

### How it was checked

Built and rendered on the material ball (512 x 512, 8 samples) with each detector, with and without the switch: the
lines' total ink changes by under 1% (14,281 to 14,201 with Laplacian of Gaussian), and the render takes no longer.

### A final render's lines with their alpha (kit side, no switch)

MoonRay writes a display filter's picture as R, G and B alone. Once a render to a file is written (after its composite and
any copy in another type, which read the lines as MoonRay wrote them), the channels of each Toon filter set to Lines only
become its lines in its Ink Color, premultiplied, with `<name>.A` what they cover, in whichever part of the EXR holds them
(`toon_lines.py`). The other channels, parts, headers, data types and compression are kept; a file whose lines have an
alpha already is left alone. Checked on a three-part EXR with a Cryptomatte header and a half-float lines part, and on a
single-part one: alpha equal to the lines' cover (within half-float rounding), colour the ink times it.

## `cl1-pool-scale.patch`: a larger store for rays in flight (no switch)

The change is `features/cl1-pool-scale.moonray.patch` in the series too, which the build applies; the file alone is
kept for the one-library rebuild (`tools/install_moonlightipr.py`).

`ThreadLocalState.cc` gives each thread four times MoonRay's store of CacheLine1 items, about 4 GB of address space at 16
threads, touched only as it is used. In XPU mode, with many render outputs and adaptive sampling, MoonRay's own size runs
out and the render stops with "timed out whilst trying to allocate a CacheLine1". It changes no picture, so it is not a
MoonRay Source Override; `MOONRAY_MODO_CL1_POOL_SCALE` sets another multiple, from 1 (MoonRay's own) to 8.


## `features/camera-only-lights.moonray.patch`: the camera background seen (`MOONRAY_MODO_CAMERA_ONLY_LIGHTS`)

Behind the preference "Camera Background seen in MoonRay", on by default (`tools/port_camera_only_lights.py`).

### What MoonRay does

A camera ray looks for the lights it sees among those with Visible in Camera on (`Scene::intersectVisibleLight`,
`Scene::pickVisibleLights`), then tests each against the ray's lobe mask (`LightUtil.cc` `isLightActive`). A light whose
every lobe visibility is off fails that test. The kit's camera background (Render Settings > Camera Background: Color or
Image) is such a light: an EnvLight the camera sees that lights nothing. MoonRay drew it black where XPU2 and
MoonLightIPR show it.

### The change

`pbr/core/ModoCameraLights.h`: a camera ray's mask carries a bit of its own (`1 << 30`), and `isLightActive` lets a light
in the visible set through for such a ray whatever its lobe visibility. Lighting rays are as before. With
`MOONRAY_MODO_CAMERA_ONLY_LIGHTS=0` the bit is not set and nothing changes.

### How it was checked

Built (`ninja bin/librendering_rndr.dll` in `build/native-renderer-avx`) and rendered the render-settings soak frames with
a red camera background: the gaps between the tiles are red with the switch on and black with it off
(`tests/test_camera_only_lights.py` for the port itself).

## `features/cookie-unblurred.moonray.patch`: cookie filters and IES lights without blur (`MOONRAY_MODO_COOKIE_UNBLURRED`)

Behind the preference "Cookie filters and IES lights without blur", on by default (`tools/port_cookie_unblurred.py`).

### What MoonRay does

`CookieLightFilter_v2::eval` (and its ISPC copy) moves each lookup by a random pair times the blur radius. MoonRay draws
the pair only for a filter that asks for samples (a blur above 0), so with no blur, the default and every IES profile the
kit writes as a cookie, the pair is whatever memory held. NaN times 0 is NaN. In vector and XPU modes about 45,000 of a
lights frame's 2.56 million pixels were not finite; scalar mode happened to hold zeros.

### The change

`lightfilter/ModoCookieUnblurred.h`: where the blur radius is 0 the offset is 0 and the pair is not read, in C++ and in
ISPC (through `CPP_modoCookieUnblurred`). With `MOONRAY_MODO_COOKIE_UNBLURRED=0` MoonRay reads the pair as before.

### How it was checked

Built with the change above, and the lights soak frame rendered in scalar, vector and XPU modes, counting pixels that are
not finite (`tests/test_cookie_unblurred.py` for the port itself).

## `features/rotation-axis.patch`: rotation blur about the turn's axis (`MOONRAY_MODO_ROTATION_AXIS`)

Behind the preference "Rotation blur about the turn's axis", on by default. A feature patch of its own,
`features/rotation-axis.patch`, applied by `tools/apply_feature_patches.py` (`features/series.json`).

### What MoonRay does

A mesh with `use_rotation_motion_blur`, and every moving instance, is placed over the shutter by `MotionTransform::eval`:
both transforms decomposed, the turn slerped and the translation lerped. The part turns about its own origin while that
origin slides along the straight line between its two places. A part modelled with its origin off the axle (a wheel's
rim, spokes and hub) therefore swings out of place: at 1/50 s a rim turning 91 degrees flew off to one side of its tyre.

### The change

`MotionTransform::initialize()` finds the point of the part's own space that moves least between its two transforms:
the least squares solution of `q (L1 - L0) = p0 - p1`, held toward the origin, which for a turn is the point of the turn's
axis nearest the origin (any rigid motion is a turn about one axis and a slide along it). `eval()` then places the part
so that this point slides along its straight line while the part turns about it. A part that only slides is placed as
before. MoonRay XPU's keys come from `eval()`, so they follow too. With `MOONRAY_MODO_ROTATION_AXIS=0` MoonRay places
it as before. XPU2 does the same (`turnAxis` in `xpu2/interactive/cpu_scene.h`).

### How it was checked

The pivot maths against a true rotation of a point on a part whose origin is off the axle (exact mid-shutter, where the
lerped origin was 0.57 units out), and the tyre renders at 1/50 to 1/500 s.

## `features/rotation-keys.patch`: MoonRay XPU's keys along a turning part's arc (`MOONRAY_MODO_ROTATION_KEYS`)

Behind the preference "Rotation motion keys", on by default. A feature patch of its own, `features/rotation-keys.patch`,
applied by `tools/apply_feature_patches.py` (`features/series.json`).

### What MoonRay does

A mesh with `use_rotation_motion_blur` (which the kit writes on a mesh that turns while the shutter is open, where the
render camera's Rotation Motion Blur is on) becomes an instance whose transform MoonRay slerps over the shutter. On the
CPU, Embree follows that slerp exactly. OptiX can only lerp between a motion transform's keys, so MoonRay XPU sets the
transform at a fixed 64 keys along the arc (`OptixGPUInstance::sNumMotionKeys`) and lerps between them, whatever the
scene asks.

### The change

`OptixGPUInstance::numMotionKeys()` reads `MOONRAY_MODO_ROTATION_KEYS` once: a count from 2 to 129 is the number of keys;
unset, 0 or out of bounds is 64, as MoonRay has it. The keys array holds up to 129. The kit sets the variable to the
render camera's Rotation Motion Keys (the camera's MoonRay tab, default 16), the count XPU2 also takes, from the mesh's
`curved_motion_blur_sample_count`, as its steps along the arc; with the preference off it sets 0.

### How it was checked

A tyre turning 182 degrees a frame, rendered at shutters of 1/50 to 1/500 s, its lettering smeared along the arc
(`tests/test_render_cache_shutter.py` for the kit side).

## `features/wireframe-presence.moonray.patch`: the Wireframe output through Dissolve (`MOONRAY_MODO_WIREFRAME_PRESENCE`)

Behind the preference "Wireframe through Dissolve", on by default (`tools/port_wireframe_presence.py`).

### What MoonRay does

A camera ray that meets a partly present surface (Dissolve, presence below 1) goes on through it. Scalar mode
(`PathIntegrator`) writes the surface's state outputs at its presence share of the pixel and what is behind at the rest.
Vector and XPU modes (`ShadeBundleHandler`) write them before the surface's presence is known, at its whole share, and
what is behind adds its own: the Wireframe output, 0 to 1 elsewhere, read up to 1.6 through Dissolve 60% in the soak's
outputs frame.

### The change

`core/ModoWireframePresence.h` and `aovScaleWireframe` (`core/Aov.cc`): in the vector path the Wireframe entry of a hit's
state outputs is multiplied by the surface's presence before it is queued, as scalar mode weights it. The other state
outputs are left as MoonRay has them. With `MOONRAY_MODO_WIREFRAME_PRESENCE=0` MoonRay writes it as before. XPU2 does
the same (`async_integrator.h`, `Config::wireframePresence`).

### How it was checked

Built with the change above, and the outputs soak frame rendered in vector and XPU modes: the Dissolve cell's Wireframe
stays within 0 to 1 (`tests/test_wireframe_presence.py` for the port itself).

## `features/srgb-curve.moonray.patch`: 8-bit textures by the sRGB curve (`MOONRAY_MODO_SRGB_CURVE`)

Behind the preference "8-bit textures by the sRGB curve", on by default (`tools/port_srgb_curve.py`).

### What MoonRay does

An Image Map or UDIM texture (`BasicTexture`, `UdimTexture`) with gamma on or auto and an 8-bit file raises each
filtered red, green and blue to a power of 2.2. Modo, MoonLightIPR and the kit's own conversion to float use the sRGB
curve. The two differ most in the dark: 60/255 reads 0.0415 by the power and 0.0452 by the curve; 200/255 reads 0.586
and 0.577. Since the kit keeps 8-bit sRGB images 8-bit for MoonRay (`eight_bit_textures`), every such image goes through
it. The processing soak's checker beneath an EasyGrad, whose gradient multiplies a step of its input six and a half
times, put MoonRay's and XPU2's colours 0.07 off Modo's.

### The change

`shading/ModoSrgbCurve.h` (`modoSrgbCurve`, `modoEightBitLinear`): the four places in `BasicTexture.cc` and
`UdimTexture.cc` turn the channel linear by the sRGB curve (a straight line below 0.04045, a 2.4 power above), 0 at and
below 0. With `MOONRAY_MODO_SRGB_CURVE=0` they raise it to 2.2 as before. XPU2 does the same step for step
(`texture_core.h` `eightBitLinear`, a Binding gamma of 2).

### How it was checked

`tests/test_srgb_curve.py` for the port and XPU2's matching code; the processing soak's EasyGrad cells against Modo's
own render (round 49).

## `features/open-mesh-refraction.moonray.patch`: open meshes refract alike from both sides (`MOONRAY_MODO_OPEN_MESH_REFRACTION`)

Applied by `tools/port_open_mesh_refraction.py`, behind a switch of its own (the plugin's preference, on by default).

### What MoonRay does

`initIntersectionPhase1` (`geom/IntersectionInit.cc`) takes a ray that meets a surface's geometric normal head on as entering
the solid the surface closes, and one that meets its back as leaving it; a refractive material then takes its index of
refraction the other way round (`Ior.h`: from glass to air). Right for a closed mesh. An open mesh (a single plane, an
insect's wing, a leaf) closes nothing: seen from behind it bent and reflected light otherwise than from its front, and past
about 40 degrees reflected everything (total internal reflection), dark. Two planes, one flipped, refracted differently, and a
mosquito's wing was dark from one side (the user, 2026-12-11).

### The fix

As a mesh's intersection structure is made (`rt/EmbreeAccelerator.cc createPolyMeshInBVH`), it is looked at once: an edge
one face alone borders, its vertices told apart by place (the first motion step's), so a vertex split at a UV seam or a hard
edge opens nothing, makes it open, if it is a sheet: what it encloses about its vertices' middle is under 0.04 x its
area^1.5 (a flat sheet 0, a strip curved 30 degrees 0.02; a glass ball open at its poles 0.094 and a room missing a wall
0.07 stay solids, as an early version that took any open edge turned such a ball's back into an entry and drew it wrong)
(`geom/prim/ModoOpenSurface.h`, a flag on `Primitive`). Each hit on it carries a new
intersection flag, `ModoOpenSurface` (bit 12, in `Intersection.h` and `Intersection.isph`), and the index of refraction
(`ShaderIor` in `Ior.h`, `ShaderIor_init` in `Ior.isph`) takes such a surface as thin geometry, from either side: MoonRay's
own comment there calls thin geometry "non-manifold, not water-tight". Whether the hit is entering is left as MoonRay has
it, so a Two Sided map, fuzz, an outer specular coat, render booleans and subsurface still tell the back from the front.
Closed meshes are as MoonRay has them. XPU2 (`cpu::openSurface`, `State::openSurface` read in `shaderIor`) and MoonLightIPR
(`openSurfaceOf`; `kernel.cu` takes no hit on an open mesh's back as light leaving glass) do the same.

Two glass panels of one quad each, the right one's face flipped, before red stripes (`tools/probe_gui_engine_picture.py`,
`PROBE_SCENE=flipped_planes`): off, the stripes seen through the flipped panel bend otherwise than through the other; on,
the two panels look the same in MoonRay and XPU2, and the unflipped panel is as before (MoonRay on against off: mean
difference 0.000003). A first version (never released) made such hits entering outright, which also turned a Two Sided
map's back colour into its front one and changed render booleans; `tools/port_open_mesh_refraction.py` takes it back out.
Off, MoonRay is as its source has it.

## `features/settled-filters.moonray.patch`: display filters of a tile once its light is in (`MOONRAY_MODO_SETTLED_FILTERS`)

A patch of its own, by no script, behind a switch of its own (the plugin's preference, on by default). With it go
`native-port/modo_tile_work.h`, `modo_pass_preview.h`, `modo_output_picture.h` and the session (`persistent_session.inc`).

### What MoonRay does

While a frame renders, a worker that has sent a tile's camera rays off marks the tile (`requestTileUpdate`) and runs the
display filters on it at once (`runDisplayFiltersTile`, end of `renderTile`), from a copy of the whole picture. At the end
of a pass the filters run again on the tiles still marked (`runDisplayFiltersEndOfPass`).

### Why that fails

In vector mode a tile's light is then still in the ray, shade and radiance queues, and in XPU mode on the graphics card.
The tile was filtered dark, or as the pass before had it, and its mark was gone, so the end of the pass left it alone: dark
squares, up to a whole pass long (the user, 2026-12-24). In XPU mode most tiles of the first passes were. Two more:

- the run at a pass's end stops one tile short (`getTiles()->size() - 1u`): the picture's last tile, at the top right, has
  its filters from the run in `renderTile` alone. The run for files (`RenderContext::runDisplayFiltersBatch`) takes them all.
- the marks are bits of a `std::vector<bool>`, which all workers set at once (`DisplayFilterDriver`'s `mUpdateMask`): 64
  tiles share a word, and one's mark is lost now and then. That tile keeps an older film for a pass, or for good: a finished
  preview in vector mode had one tile of 2,000 up to 0.11 off.

### The change

In a preview session, with the switch on:

- XPU: no filters in `renderTile`; at each pass's end, all queues empty (`renderPasses`, where the beauty is snapshot for
  the session), every tile is marked and filtered, and the beauty and the picture of the buffer the session shows are
  handed over together. Coarse and fine passes are not run together while there are filters (`clampPasses`), so each has an end.
- Vector: the tile's outstanding work is counted as in XPU mode (`ModoTileWork`: its rays and shadow rays are now counted
  in both modes, and so are the entries of the AOV queue), and only tiles with none left are filtered: by one worker at a
  time, ten times a second at most and in a quarter of its time, for the whole picture is copied first. At each pass's end
  every tile is filtered.
- the last tile is filtered too.

Scalar mode finishes a tile's light before it filters it, and is as MoonRay has it, but for the last tile. A render to a
file filters its finished picture in one run of its own, as before. Off, MoonRay is as its source has it. The other
buffers a session shows (diffuse, normals and the rest) wait for their light too, whatever the switch says: that is the
session's own code, not MoonRay's.

### How it was checked

A scene of 2,000 tiles with a film, in a preview session. XPU: every film of a render, tile by tile, against the film made
afresh from the beauty shown with it (`modo_display_filters.exe`): not one value apart, but in two of the coarse passes,
where MoonRay fills in the beauty and the filters' input by two rules of its own. Vector: the finished film is that of the
finished beauty in every tile, and half way through the preview is nearly twice as near the finished picture as before
(0.15 against 0.24 after four seconds of twelve). The render takes as long as before in both (960 x 1200 in XPU mode: 17.2
and 16.8 s with the switch on, 17.2 and 16.5 s off). `tests/test_settled_filters.py` holds the patch and the switch.

## `features/lens-lights.moonray.patch`: visible lights where a lens shows them (`MOONRAY_MODO_LENS_LIGHTS`)

Behind the preference "Lights seen through a lens stay in place", on by default (`tools/port_lens_lights.py`).

### What MoonRay does

A camera ray that meets a surface may pass a light the camera sees (Visible in Camera) on its way there. Vector and XPU modes
look for it after the ray has been moved to the surface (`PathIntegratorBundled.ispc`), and take the origin of render space
for where the ray started. That is where a pinhole camera stands. Scalar mode looks from the ray's own start.

### Why that fails

- **Rays that start elsewhere.** With depth of field or a \*dwVintageCamera a ray starts at a point of the lens, with an
  orthographic camera at its own place on the image plane, with a stereo camera at the eye. The light stood in the wrong
  place: in a coffee maker scene through a Helios 44-2 at f/5.5, six pixels of 280 to the left, its edge 34 to 48 percent too
  bright. An orthographic camera did not show the light at all.
- **Partly see-through surfaces.** Such a surface makes two rays of one. Its own takes the presence's share of a light in
  front of it, the one that goes on should take the rest, and looked for it no further away than its own length from the
  surface to the next, or, meeting nothing more (`RayHandlers.cc`, `XPURayHandlers.cc`), from the surface on. A light before
  a half see-through card came out at half its brightness, and one behind the card could be missed.

### The change

`core/ModoLensLights.h`: the light is looked for from where the ray's path started, the see-through surfaces it came through
counted in (`PathVertex::pathDistance`), as far as what it met. A path from render space's origin keeps exactly that origin.
With `MOONRAY_MODO_LENS_LIGHTS=0` MoonRay looks as before. XPU2 had copied one part of this, for a ray that goes on from a
see-through surface, and follows the same switch.

### How it was checked

`tools/check_lens_lights.py <runtime>` renders an area light through depth of field, an orthographic and a stereo camera, and
past half see-through cards (before the light, behind it, behind it with nothing further back), in vector and XPU mode, and
compares each picture with scalar mode's by blocks of 8 x 8 pixels. The light's own radiance is 1. With the switch on no block is
more than 0.001 apart. Off, blocks are up to 0.14 apart with depth of field, 0.5 past the cards, and 1 through the other two
cameras. Through a pinhole camera without cards, on and off give the same picture to the last bit. The coffee maker through its
Helios, 64 samples a pixel in both modes, against XPU2's picture of 1,024: the light's edge, 35 to 48 percent too bright before,
is within the noise, and the means are 0.4 percent apart. `tests/test_lens_lights.py` holds the patch and the switch.
