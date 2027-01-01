# MoonLightIPR

*Updated December 4, 2026. Every release since 0.3.50.1 ships MoonLightIPR, 0.6 the latest; what is added after a release is on the `MoonLightIPR` branch first. Sections that record a check keep the date it was made.*

Created by Raphael Tobar. Released under the [Apache License 2.0](LICENSE) from release 0.6 (releases up to 0.5.7.1 were under the MIT License). MoonLightIPR is not a DreamWorks
Animation product and is not affiliated with, sponsored by or endorsed by DreamWorks Animation;
it is a separate renderer that previews what MoonRay will render. See [NOTICE.md](NOTICE.md).

MoonLightIPR is the name of the preview engine everywhere: in the plugin, in these documents, and
in the source, where files, folders, the C++ namespace and the session executable are
`moonlightipr`. The name echoes MoonLight, the rasterization renderer DreamWorks used before
MoonRay; the two are otherwise unrelated. Releases 0.3.50.1 and 0.3.50.2 showed it as
"MoonLight" and shipped it in a `moonlight` folder; the full name is used from then on so that
the one is not taken for the other.

MoonLightIPR (it echoes DreamWorks' earlier rasterizer MoonLight) is a small standalone OptiX path tracer intended as an interactive preview
engine beside MoonRay. It does not touch MoonRay's renderer. It is an approximation:
one fixed uber-shader replaces MoonRay's materials, and final frames always come from
MoonRay. It ships with every release since 0.3.50.1, in the runtime's `moonlightipr` folder, and is
chosen in the preview window's engine popup. `tools/install_moonlightipr.py` adds a newer
build to an installed kit during development.

![A glass ball and a clearcoated cube, in MoonRay and in MoonLightIPR](../docs/images/moonlightipr-dwa_glass_coat.jpg)

*MoonRay on the left, MoonLightIPR on the right. Every pair on this page is laid out that way and comes from `tools/compare_moonlightipr.py`.*

## Where it stands

- It is used inside Modo: choose MoonLightIPR in the preview window's engine list and press
  RT Off, which then reads RT On. It follows light, transform and material edits, updating
  when a drag is let go; with Follow drags on in the Preview Preferences it follows a drag of
  the camera or of items as it happens, each step at one sample a pixel, and samples to the end
  once the mouse is let go. Press the button again to switch realtime off.
- The buffer list offers Beauty, which is the default, and Denoised Beauty; it holds both, so
  changing between them renders nothing again. The AOVs below are turned on in Render Settings'
  own MoonLightIPR AOV section and shown in the same list.
- Render and Render Animation can use it too (the Engine choice): each frame at the render's resolution, to the Render
  samples, with full-size textures, written as EXRs. New in 0.6.1: with Render Animation's Keep environment background in
  the beauty, each frame is written as it renders, the environment in it and no alpha.
- It draws Modo's standard and Principled materials, MoonRay's Dwa surface materials (glitter included),
  material stacks from the Shader Tree, imported MaterialX graphs, MoonRay's own light
  items, curves and hair, subdivision surfaces, displacement, oceans, Blobs and Sprites, a Backplate and
  shadow catchers, depth of field and motion blur.
- It shades hair as MoonRay's hair material does, reads MoonRay's skin material, draws curves as
  curves, and draws fog: even fog in a MoonRay box or sphere, and VDB volumes from their files.
- Besides the beauty it makes Diffuse, Glossy, Emission, Environment background, Alpha, Camera depth,
  Shading normal, World position, Albedo, Motion vectors and a Shadow matte; Cryptomatte and the other buffers need MoonRay.
- The first time a kind of scene is drawn (plain, subsurface, fog...) its program is compiled for the card: about 26 to
  50 s on an RTX 3090, said in the status line, and kept by the driver after that. The session starts compiling the
  plain one in the background as soon as it starts.
- Agreement with MoonRay is measured, scene by scene, further down. It is close on
  lights and plain materials and looser on layered materials and glass.

## What exists

- Textures (`src/texture_prep.cpp`, `TextureDesc`, `PreparedTexture`): each picture goes to the card as a mip chain, BC7 for 8-bit pictures (sRGB kept as BC7 sRGB) and BC6H for floats that fit it (none negative or past a half's range, alpha 1), by Intel's ISPC Texture Compressor on every core; sizes not a multiple of four stay uncompressed with full mips, and the packer's gradients (MLF1) stay as they are. The session keeps each prepared picture beside the packer's file as `<file>.mlt` and reads it from there the next time. A picture that is a colour in one place and a height in another is needed decoded from sRGB and as it is: the one made second is kept as `<file>.2.mlt`. The kernel reads a mip level by the camera ray's cone (`Hit::coneWidth`, `coneSpread`, `footprint`, worked out in `resolveMaterial` for a material with layers, and `tex2DGrad` in `sampleImage`); bounce rays read level 0. Where the pictures would not fit on the card the largest are kept in pinned mapped host memory and read by the texture unit through a pitch-2D texture object (`TextureDesc::hostResident`), so the kernel has no branch for them; `MOONLIGHTIPR_TEXTURES_IN_MEMORY=1` forces every picture there and `MOONLIGHTIPR_TEXTURE_PREP=plain` or `mips` leaves out compression (tests). The kit gives a Render and Render Animation full-size pictures (`_full_textures`), realtime pictures 1024 across. On the test scenes the card's time is within 0-3% of before; on Grass the 8K maps went from 256 MB to 89 MB each.
- `include/moonlightipr/moonlightipr.h`: the host API. Triangle meshes, instances, a
  material table, a latitude-longitude environment and a pinhole camera go in;
  accumulated and denoised linear RGB come out.
- `src/renderer.cpp`: CUDA buffers, one acceleration structure per mesh under a single
  instance layer, the OptiX pipeline, and the OptiX denoiser guided by albedo and normal.
- `src/device/kernel.cu`: a progressive megakernel, one sample per pixel per launch.
  Lambert diffuse under a GGX specular lobe, using the UsdPreviewSurface metallic
  workflow (`baseColor`, `metallic`, `roughness`, `ior`, `emission`). The environment
  is importance sampled and combined with BSDF sampling. Depth defaults to 4 bounces
  with Russian roulette. Since then: a weight on the specular lobe and a conductor's
  Fresnel, so that Modo's and MoonRay's materials keep their own balance; refraction,
  clearcoat, subsurface, anisotropy, absorption and dispersion; and a distant light whose
  disc the camera can see, for the sun of a physical sky.
- AOVs, for motion graphics (`AovPass` and `AovSlot` in `src/device/shared.h`), in every kernel with nothing for the beauty to carry. The four light passes are rendered in place of the beauty (`params.aovPass`): at the first surface the camera sees, only the lobes of the pass carry the light on (`onlyLobes`, in `directLight` and the reflection sampled), refraction or a subsurface walk ends a pass that is not theirs, and emission and the background are what the camera sees of them alone. The geometry AOVs are gathered beside the beauty by a program of their own (`__raygen__aovs`), launched after each sample while they are wanted. Gathered alongside instead, by the light passes' bookkeeping or the geometry written inside the beauty's program, they cost the beauty 7% to 43% with the AOVs off; as they are, the beauty's time is within a few percent, the noise of the measurement, on eight test scenes.
- Motion vectors (`AOV_MOTION`, in `__raygen__aovs`): the first hit taken back through its instance's transform at the sample's moment and placed by the transforms at the shutter's two ends (`params.instanceMotion`), each seen through the camera at that end (`params.cameraOpen`, `params.cameraClose`), in pixels. `Renderer::setMotionHeld` keeps a scene at one moment of its shutter for vectors without blur (the session's `vectors` command).
- `src/device/qmc.h`: where a path's random numbers come from. The camera's draws and the first four bounces'
  come from OpenQMC's Owen-scrambled Sobol sampler (`third_party/openqmc`, v0.7.1), so a pixel's samples
  spread over each choice evenly instead of by chance; further draws come from the hashed LCG stream that
  was used for all of them before (November 8, 2026). Each bounce is a domain of its own, and so is each part
  of it (the lights a surface is lit by, its BSDF, each step through a gridded fog, each scattering in fog,
  each try of a diffusion profile), so the same choice draws from the same dimensions in every sample. A
  random walk's steps keep the old stream: a domain for each cost more than it gained. Building with
  `-DML_QMC=0` gives the old stream alone. Measured against 2,048-sample renders of `tools/compare_moonlightipr.py`'s
  scenes, at 64 samples it leaves about 35 to 40% less noise where light comes from lamps, an environment or even
  fog (about half the samples for the same noise), 15 to 25% less on a VDB fog, diffusion subsurface, hair and
  depth of field, 10% on glass and 3% on a random walk, for up to 10% more time a sample (15% in a VDB fog,
  none on some scenes). The converged pictures match the old stream's to within 0.01% in brightness. OpenQMC's blue-noise variants were tried
  and left out: about 5% less noise once blurred, for 20% more time.
- From 64 samples on the denoiser is given the light without the surface colour: the picture is
  divided by the albedo, denoised and multiplied back, so that a printed pattern is not smoothed
  away. A picture of fewer samples is given to it as it is: divided, its edges came back as rows of
  bright and dark dots, for a pixel there has the colour of one surface and light of both (a drag's
  picture of the coffee maker is off by 4.4 of 255 from a finished one now, 6.5 before, its edges by
  18 and 29). From 32 samples on a growing share of the picture's own detail is kept beside the
  denoised one (half at 256 samples, four fifths from 1024). `tools/check_moonlightipr_denoise.py`
  measures what it keeps. The divide, the multiply and a drag's picture as it is shown are
  worked out on the card (`src/picture/picture.cu`, `src/card_picture.h`); where a driver
  refuses that program the processor does it, as `MOONLIGHTIPR_PICTURES_HOST=1` has it do.
- `probe/moonlightipr_probe.cpp`: renders a built-in scene, times samples and the
  material, transform and camera edit paths, and writes images.
- `session/`: `moonlightipr_session.exe`, a long-lived process. It reads packed scenes
  named on standard input and publishes frames through the same `@@MODO_SHARED`
  shared-memory mailbox and `@@MODO_SESSION` events as the persistent MoonRay session.
- `kit/.../moonray_modo/moonlightipr_scene.py`: packs the plugin's scene snapshot, the
  same dictionary `rdla.py` serializes, into that binary scene. It imports nothing
  from Modo.
- `kit/.../moonray_modo/moonlightipr_session.py`: the Qt class that owns the process,
  with the signals of `persistent.Session`.
- `render.py` and `panel.py`: an engine popup in the preview window's toolbar, saved as
  a user preference. With MoonLightIPR selected, preview requests go to the session and
  its frames reach the preview through the normal buffer and display path, at the
  preview size and with its own pixel samples (Options > Preview Preferences). Its warnings
  are added to the window's Notices. Output renders always use MoonRay. The preview
  material choices in the Options menu are honoured.

## Matching MoonRay

The shading and path rules are taken from MoonRay's sources rather than tuned by eye:

- The lobes follow `UsdPreviewSurface`: a GGX lobe with exact dielectric Fresnel, a
  conductor of the base colour weighted by `metallic`, and Lambert diffuse beneath,
  attenuated the way `OneMinusRoughFresnel` does it (on the view direction, blending
  to normal incidence with roughness).
- Diffuse and glossy bounces are counted separately against `max_diffuse_depth` and
  `max_glossy_depth`, within `max_depth`.
- With more than four sphere, rect, disk and spot lights, each bounce samples one of
  them, chosen in proportion to its power, instead of all of them.
- Any single light sample brighter than the scene's Sample Clamping value after the first bounce is scaled down, as
  MoonRay's `sample_clamping_value` does. This is what removes sparkling
  caustics.

`tools/compare_moonlightipr.py <moonray-runtime>` renders seven scenes in both
renderers, each isolating one kind of light over plain materials, and reports the
brightness ratio overall and per 20-pixel tile. MoonRay's images are kept while a
scene's text is unchanged, since each takes a minute or more on the CPU. Results on
October 6, 2026 against `xpu-paths-0349-candidate` (MoonLightIPR 2048 samples, MoonRay
36):

| Scene | MoonLightIPR / MoonRay | Tiles within 10% |
|---|---|---|
| Sun | 1.007 | 93% |
| Uniform sky | 1.011 | 96% |
| Gradient sky | 1.001 | 86% |
| Sphere light | 1.012 | 96% |
| Rect light | 1.009 | 95% |
| Disk light | 1.006 | 95% |
| Spot light | 1.005 | 91% |

![Nine lights of different power](../docs/images/moonlightipr-many_lights.jpg)

*Nine sphere and rect lights of different power.*

Three more scenes cover textures and the two ways a material reaches MoonRay:

| Scene | MoonLightIPR / MoonRay | Tiles within 10% |
|---|---|---|
| An environment image, turned 40 degrees | 0.983 | 100% |
| Textures on plain materials (`UsdPreviewSurface`): colour, roughness and normal maps | 1.000 | 98% |
| Material stacks without textures (`DwaBaseMaterial`) | 0.995 | 91% |
| Material stacks with layers (`DwaBaseMaterial`): multiply blend, a half-opaque material row | 1.001 | 98% |
| A glass ball and a clearcoated cube under a sun and sky | 1.043 (0.979 with coat bending, 2026-11-21) | 92% (95%) |
| A thin tinted ball and a half-present cube | 1.013 | 93% |
| Nine sphere and rect lights of different power | 0.998 | 98% |
| A masked material row, a half-opaque group and a bump map | 1.003 | 97% |

A third set, added October 7, 2026, covers what was translated last (MoonLightIPR 2048
samples, MoonRay 36):

| Scene | MoonLightIPR / MoonRay | Tiles within 10% |
|---|---|---|
| Cylinder light | 1.005 | 95% |
| Portal light in front of a uniform environment | 1.004 | 97% |
| Mesh light (a lit panel) | 1.014 | 85% |
| Depth of field, disc lens | 1.010 | 96% |
| Depth of field, five-blade lens | 1.010 | 97% |
| Layered environment (a gradient with a colour multiplied over it) | 1.006 | 97% |
| Physical sky | 1.006 | 93% |
| Subsurface scattering, full on a ball and half on a cube (October 13) | 0.981 | 95% |
| Anisotropy, along and across texture u | 0.990 | 98% |
| Absorption inside glass | 1.022 | 96% |
| Dispersion (Abbe number 4) | 1.054 | 88% |
| Checker, noise, a gradient and layer curves | 1.012 | 89% |

![Depth of field](../docs/images/moonlightipr-depth_of_field.jpg)

*Depth of field through a disc lens.*

![A physical sky](../docs/images/moonlightipr-physical_sky.jpg)

*A physical sky.*

In the last scene the checker, the noise and the gradient agree by eye; the stripes where
the curves push roughness to about 0.9 are paler in MoonRay. Roughness above 0.6 on
material stacks has not been compared in isolation. Motion blur has no comparison yet:
it was checked only for running and for returning to the still image afterwards.

Four things MoonRay itself got wrong came to light here, in the plugin's translation
rather than in MoonLightIPR. Three are fixed on this branch:

- Mesh lights lit nothing. MoonRay refuses a `MeshLight` whose geometry is also in the
  render layer; `rdla.py` now gives the light its own copy of the geometry.
- Gradient layers rendered blank. MoonRay's `RampMap` takes at most 20 points and the
  plugin sent 257; `gradients.py` now keeps the 10 MoonRay evaluates, and MoonLightIPR shows the same 10.
- Dispersion was never switched on. `DwaBaseMaterial` ignores the Abbe number unless
  `use_dispersion` is set; `moonshine.py` now sets it.
- UDIM tiles did not load in the comparison: MoonRay reported every tile missing although
  the files were there, and drew its error colour. This looks like the Windows port's
  tile search and was not pursued, so UDIM in MoonLightIPR is unverified against MoonRay.

Texture orientation, sRGB decoding, blending and normal mapping agree with MoonRay to
about 1% region by region on the plain-material path.

Material stacks are what the Shader Tree produces, and they render through
`DwaBaseMaterial`, which differs from `UsdPreviewSurface` in two ways MoonLightIPR now
follows. It dims diffuse under the specular lobe by the full Fresnel term rather than
softening it with roughness. And its specular lobe is Beckmann, not GGX: a stack binds
every channel, anisotropy included, and the plugin selects the Beckmann model whenever
anisotropy is bound. Both shaders also add back the light lost between facets
(Kelemen 2001, as in Kulla and Conty 2017) once roughness passes one half;
MoonLightIPR computes the same albedo tables at start-up, and they agree with MoonRay's
to a few percent.

Since October 7 the plugin chooses GGX for Modo's standard materials unless anisotropy is
set, and MoonLightIPR follows whichever the material uses.

A bare ground plane under the sun isolates these. Through `DwaBaseMaterial` it now
matches MoonRay to three decimal places at roughness 0.3 and 0.6, a black plastic
matches to four, a blue metal at roughness 0.35 shows no sun glint in either, and a
grey metal at roughness 0.6 is within 1 to 4%. Through `UsdPreviewSurface` the plastic
matches to four decimal places and the metals to 1 to 3%. Before these three rules
the stack scene without textures was 17% too bright, and the layered one had 35% of
its tiles within 10% where it now has 61%.

The figures for `DwaBaseMaterial` in the tables above are of October 12, 2026, after one more
rule of MoonRay's was matched: on a path that has already bounced off something diffuse,
`DwaBaseMaterial` leaves out its specular, outer specular, metallic and transmission parts
altogether unless `casts_caustics` is set, so that by bounced light a shiny surface is
plain diffuse and what is beneath the highlight is not dimmed by it. MoonLightIPR kept the
highlight there: the unlit side of a ball on a lit, shiny ground was 83% as bright as
MoonRay's, and is now 101%. Before, the stack scene without textures had 64% of its tiles
within 10%, the layered one 61%, the masked one 54% and the patterns 56%.

Two more, the same day, for glass and coats. `DwaBaseMaterial` gives its transmission lobe the
transmission colour itself, so light is tinted at every crossing of a solid's surface, in as
out; MoonLightIPR tinted it going in only, and a tinted glass ball was 10% brighter than
MoonRay's whatever lit it (now 1%). And under a clearcoat that bends light, which is
`clearcoat_bending`'s default, what lies beneath is dimmed by the coat's reflection of the
light going in and again of the light coming out, less what the coat turns back down and
the layer beneath sends up again (`UnderClearcoatBsdfLobe`); MoonLightIPR had the first of
those only. A coated cube was 9% brighter than MoonRay's and is now 7%: the rest is not
accounted for. Before, the glass and coat scene had 66% of its tiles within 10%.

The rest was the bending itself (2026-11-21): MoonRay works the lobes under a bending coat
out between the view and the light bent into the coat, and widens what comes back out by
the light's cosine outside over inside, over the coat's index squared. Seen at a grazing
angle, the highlight beneath is that of a steeper one, and much dimmer. MoonLightIPR now
does the same (`bendAbout`, `throughCoat` in kernel.cu), and draws that highlight's samples
bent too; the face of a dark coated cube seen edge-on had been 24% brighter than MoonRay's
and is now within 1%, with or without iridescence on the coat. `clearcoat_bending` off
keeps the coat straight (`MATERIAL_COAT_STRAIGHT`). What is still short: the highlight of a
small sun on a smooth surface, coated or not (on a gold ball of roughness 0.2, a sixth of
MoonRay's), which 0.5.5.1 had too.

What is left in the full scenes is mostly near shadow edges and in glass, where the
two renderers resolve noise and clamped bounce light differently, and has not been
broken down further.

Before these rules were matched the sun scene was 9% too bright, with shadows near
the metal balls twice as bright. The test scenes use only plain and metallic
materials on simple shapes; they say nothing about textures, layered materials or
anything else the packer reports as approximated.

Later comparisons, October 8 and 9, 2026:

| Scene | MoonLightIPR / MoonRay | Picture within 10% |
|---|---|---|
| Rect, disk and sphere lights whose brightness is not spread over their size (`normalized` off) | 1.010 | 97% |
| MoonRay's own items: a tinted environment, a sphere light, a box and a ball | 1.014 | 96% |
| Portal light, run again | 1.004 | 97% |
| Five MaterialX materials from a library (a wood, a marble, two wallpapers, a car paint), on a ball | not recorded | 92 to 100% on four, 72% on the car paint |

![Lights that are not normalized](../docs/images/moonlightipr-entity_unnormalized.jpg)

*A rect, a disk and a sphere light with `normalized` off, after the fix described next.*

Lights with `normalized` off were drawn far too dim until October 9: MoonLightIPR treated every
light as normalized. It now takes such a light's colour and intensity as its radiance, as MoonRay does,
which is what brought a hallway lit by large windows level with MoonRay.

![A wood from a MaterialX library](../docs/images/moonlightipr-materialx-TH_Wood_Table.jpg)
![A wallpaper from a MaterialX library](../docs/images/moonlightipr-materialx-Indigo_Palm_Wallpaper.jpg)
![A car paint from a MaterialX library](../docs/images/moonlightipr-materialx-Car_Paint.jpg)

*TH Wood Table, Indigo Palm Wallpaper and Car Paint from [AMD's GPUOpen MaterialX Library](https://matlib.gpuopen.com/main/materials/all) (MIT License or public domain), MoonRay left, MoonLightIPR right.*

The car paint's flakes are in its reflection, not its colour, so the denoiser softens them
at low sample counts; they sharpen as the picture gathers samples.

Later comparisons, October 20 and 21, 2026:

| Scene | MoonLightIPR / MoonRay | Picture within 10% |
|---|---|---|
| Light links: two lights, each object lit by some of them, set in Object controls | 1.005 | 97% |
| Light links from Modo's own groups (a light kept off the balls) | 0.964 | 94% |
| A can's label: a dull print over shiny metal under a clear coat, on a ball | 1.006 | 94% |
| Shader Tree displacement: a ball and a cube raised by images | 0.993 | 92% |
| The same, the ball moving while the shutter is open | 0.994 | 92% |
| A node graph's NormalDisplacement from an image | 1.006 | 99% |
| Combine, Switch and Vector (tangent space) displacement nodes | 0.999 | 90% |
| A Vector displacement node in object space | 1.008 | 83% |
| Shader Tree stencils cutting a ball and a cube | 1.040 | 71% |

![Light links, MoonRay left and MoonLightIPR right](../docs/images/moonlightipr-light-links.jpg)

*Light links: the balls lit by a warm sphere light alone, the cube by a cool panel and the environment.*

![Displacement, MoonRay left and MoonLightIPR right](../docs/images/moonlightipr-displacement.jpg)

*Shader Tree displacement. A displaced mesh is split evenly into four, up to 400,000 triangles, and each vertex moved by
the material's layers, read on the GPU as shading reads them. MoonRay tessellates a polygon cube coarsely, so its
ridges barely show there; the balls agree.*

![Displacement nodes, MoonRay left and MoonLightIPR right](../docs/images/moonlightipr-displacement-nodes.jpg)

*A node graph's displacement: Normal and Vector nodes are read from up to four channels, and Combine and Switch nodes
join them, at each vertex, as MoonRay's own nodes do.*

![Stencils, MoonRay left and MoonLightIPR right](../docs/images/moonlightipr-stencil.jpg)

*Stencils cut the same places. Seen through the cuts, the inside of a ball is lit more in MoonLightIPR than in MoonRay,
which is most of the difference in brightness.*

## Using it in Modo

With the release installed there is nothing to set up: choose **MoonLightIPR** in the preview
window's engine popup and press RT Off. The rest of this section is for development builds.


`python tools/install_moonlightipr.py` adds a built MoonLightIPR to the installed kit: the
session into the kit's `runtime/moonlightipr`, plus the kit's Python modules, commands,
forms and assets. It backs up what it replaces under `backups/`, leaves the rest of
the kit alone, and refuses to run while Modo is open.

The plugin looks for MoonLightIPR in a `moonlightipr` folder inside the selected MoonRay
runtime, and falls back to the copy in the kit's own runtime:

    python tools/stage_moonlightipr.py --destination runtime/<name>/moonlightipr

For development, the `MOONRAY_MODO_MOONLIGHTIPR` environment variable names a staged
folder instead. Then choose **MoonLightIPR** in the preview window's engine popup and press
RT Off; it follows the scene until the button is pressed again. Motion blur follows the
render camera's Motion Blur (or the render settings'), as MoonRay's does; since 0.5.5 it has no preference of its own.

Edits cost what the design intends: a camera or material change only restarts
accumulation, a transform change rebuilds the instance layer, and only a new mesh
builds a mesh structure. Meshes are keyed by content. The packer caches each
triangulation while the snapshot keeps its vertex lists, and a scene sent to a
running session leaves out the data of meshes it already holds.

## What the packer translates

| Snapshot | MoonLightIPR |
|---|---|
| Perspective camera matrix, focal length, film width | Pinhole camera with the same horizontal field of view |
| Meshes, instances, per-polygon material tags | Triangles, n-gons cut along their outline; authored normals on smooth unsubdivided meshes, otherwise area-weighted or faceted |
| Material `color`, `metallic`, `roughness`, `ior`, `emission` | The uber-shader's starting values |
| `transmission`, `transmission_color`, `refraction_roughness`, `ior`, `thin_geometry` | Refraction through the surface in place of diffuse, tinted at each crossing of a solid's surface, bent at both faces of a solid or passed straight through a thin sheet. Glass casts an opaque shadow to light sampling; light reaches what is behind it through bounce rays, as in MoonRay |
| `clearcoat`, `clearcoat_roughness` | A second GGX lobe on top. For material stacks it takes its reflection out of the layers beneath, as `DwaBaseMaterial`'s outer specular does; for plain materials it is added, as in `UsdPreviewSurface` |
| `presence` (and dissolve layers) | Each camera, bounce and shadow ray passes through with that probability, in an any-hit test that only scenes with such a material pay for |
| Material stacks and their layers on colour, colour amount, roughness, metallic, emission, emission amount, normal, transmission amount, colour and roughness, coat amount and roughness, dissolve, anisotropy, subsurface amount and colour, and the four driver channels | A layer stack per material: material rows, constants, images, gradients, checker and noise patterns, procedurals worked out through the object with a Solid projection (baked flat with others), and grid and dots procedurals, with the plugin's 15 blend modes and normal map blending, opacity, invert, channel flips, single-channel picks, alpha as mask, gamma, contrast, brightness, bias and gain, and the four tiling modes. Groups blend their rows as one, with their own opacity, blend mode and group mask, up to 4 deep; layer masks scale the row, material row or group they target. Constant rows are worked out by the packer until a channel gets a row that varies, so a material without images costs the GPU no layers |
| `subsurface_amount`, `subsurface_distance`, `subsurface_color` | Burley's normalized diffusion, MoonRay's default model, worked out as MoonRay's integrator works it out: where the light comes out is looked for from points drawn from the profile, projected along the normal or across it and weighed by all three ways; what is found is made up to what a flat surface would give, so small and thin shapes keep their light; and light is looked for through the solid on a far side that faces away. The dipole model is shown the same way. The random walk model is followed through the solid as MoonRay follows it (its colour-to-scattering fit, its one unscattered crossing, and its steered walk), and with the material's own model, colour and limit per path; bounced light is less tinted by the scattering colour than in MoonRay |
| `anisotropy` and the anisotropy angle | The Beckmann lobe narrowed along or across a tangent measured from texture u of the primary coordinates, with `DwaBaseMaterial`'s roughness rule |
| `absorption_distance` | The surface stops tinting; light crossing the solid keeps its transmission colour per that depth |
| `dispersion_abbe` | Each refraction picks red, green or blue with MoonRay's weights and bends by that colour's index |
| UDIM image sets | One texture per tile, looked up by the unit square the coordinates fall in |
| OCIO texture and environment colour spaces, input colour rules, the ACEScg working space | Images go through the configured OCIO config to linear, as the plugin's `maketx` step does; material colours are computed in Rec.709 and taken to the working space on the GPU, environment images by `oiiotool`. Not tested: no OCIO config was at hand |
| Bump layers and `bump_strength` | The height's slope tilts the shading normal, with the plugin's own formula and step; normal and bump maps combine. The MoonShine graph's Bump node too: its height as a Bump layer at the node's amplitude, and a Modo Texture node's normal map beneath it (a normal from other textures is named in a notice) |
| Image files | Converted once by the runtime's `oiiotool` to a Targa (or a float PFM for `.exr`, `.hdr`, `.tx`), cached in the kit's Cache folder (`MoonLightIPR`), 1024 pixels a side for realtime and full size for a Render, and read by the session, which compresses them for the card (BC7 or BC6H, with mips: see Textures above); sRGB images are decoded on the GPU |
| Native MoonRay materials (`native_shader`, `native_parameters`), from Assign MoonShine Material or a material graph's output node | `DwaBaseMaterial`, `DwaMetalMaterial`, `DwaSolidDielectricMaterial`, `DwaRefractiveMaterial` and `DwaEmissiveMaterial` are read from their own attributes, with MoonRay's defaults where unset: albedo, metallic and its colour, roughness, index, the specular, transmission, clearcoat and emission switches and values, presence, anisotropy, scattering radius and colour, dispersion, and the Beckmann or GGX choice. Fuzz is drawn, and so is iridescence: the specular or clear coat reflection tinted by angle, from the hue wheel between its two colours or from its ramp, as MoonRay's IridescenceBsdfLobe tints it (iridescence.py works the colours out as a table, the kernel reads it by the half vector's angle; a kernel without it is made for scenes that have none). Glitter (metallic flakes) is drawn as MoonRay's Glitter draws it: its Worley flake search, up to four macro flakes as lobes about their own normals and the rest as its stochastic flakes lobe, colours, density, size, randomness, mask and layering, under the coat too; flakes stay put on a bending mesh by its rest positions, and Keep Metallic Flakes keeps their sparkle through the denoiser (2026-11-25). Maps wired into a graph are named in the notices (their constant values are shown). Other native shaders are shown with the Modo material's values. A green `DwaBaseMaterial`, a copper `DwaMetalMaterial` and a clearcoated, glowing one compare at 0.996 with 94% of tiles within 10% |
| Subdivision surfaces, their level and creases | The control cage goes to the session, which runs that many rounds of Catmull-Clark: open edges and the corners of open meshes stay sharp, as MoonRay's default boundary rule has them, and a crease stays sharp for as many rounds as its sharpness. Texture coordinates are smoothed with the surface, a seam kept as an open edge, as MoonRay's default. Capped at 3,000,000 quads. A rounded cube and a creased open one compare at 1.004 with 95% of tiles within 10% |
| Texture coordinates | Up to 8 coordinate sets per scene, taken from the per-projection sets the capture already bakes, stored per triangle corner |
| An environment image | Converted once to a 1024 x 512 linear float image and importance sampled, facing as Modo shows it (from 0.5.6.3; it was mirrored front to back before) and turned by the locator; one image for lighting and one behind the scene. An image in another projection than latitude-longitude (cubic, light probe, planar and the rest) is laid out as latitude-longitude by the plugin first, as for MoonRay (a Source Override) |
| Layered environments, physical skies and environment procedurals | Composed by the geometry adapter (`MR_environment_projections_version`), Grid, Dots and triplanar procedurals as Modo draws them, then treated as an image; a MoonRay Environment Light item is placed by its own matrix, as MoonRay places it |
| Preview environment intensity; constant and gradient environments | One summed lighting map, and a separate camera background that honours each environment's camera and lighting visibility (MoonRay hides the preview environment light from the camera) |
| Distant lights | Uniform disc with MoonRay's normalization (`1 / sin^2` of the angular radius) and its direction convention, both read from `DistantLight.cc` |
| Sphere, rect, disk and spot lights | The same shapes, one-sided where MoonRay's are, with its default normalization (`color * intensity / (pi * area)`) and the spot's focal-plane falloff with the ease-in-out curve. They light the scene and show in reflections, and to the camera where Visible in Camera is on |
| Cylinder lights | The side of a cylinder along local Y, sampled evenly, with the same normalization |
| Portal lights | A rectangle that shows the lighting environment times its own colour and intensity (MoonRay does not normalize a portal); the environment then lights the scene only through portals. All lighting environments pass through; MoonRay wants one chosen |
| Mesh lights (Object controls) | The object's triangles emit from both faces, chosen by area, normalized by the total area; the object is seen shining, as MoonRay shows a light that is visible to the camera, unless that is switched off. Up to 50,000 triangles, not instanced |
| A surface's visibility to the camera, indirect light, reflections, refractions and shadows | Each instance carries a mask and each ray asks for its kind. Light a scattered ray comes upon is stopped by what casts shadows, as in MoonRay, whatever the ray itself goes on to meet. Checked on four scenes (hidden from the camera; no shadow; camera only; shadow only): 96 to 100% of the picture within 10% of MoonRay. Visibility to subsurface light is not told apart. |
| Depth of field, f-stop, focus distance, iris blades and rotation | MoonRay's lens: radius from the focal length and f-stop, a disc or a polygon |
| A snapshot captured with motion blur (`motion_steps`, `matrix_close`, `instances_close`, `vertices_close`) | Each sample renders the whole scene at one moment of the shutter, spread evenly over it: the camera and instance transforms are blended, and meshes that change shape are blended and refitted. Lights move too: each light's pose when the shutter closes is blended in (mesh lights stay still). The panel captures such a snapshot whenever the render camera's Motion Blur, or the render settings', is on: for Render Preview, and while the scene is followed, once an edit is let go |
| Working colour space | The same conversion `rdla.py` applies to colours |
| MoonRay items (`entities`, from **MoonRay > Add MoonRay Item**) | New in 0.6.1: MoonRay's lights are Modo's own light items with MoonRay's settings, drawn as before, their size, colour and strength from the Modo light's own controls (as MoonRay is given them). `dwEnvLight` becomes a constant or image environment, and can replace Modo's own; distant, sphere, rect, disk, spot, cylinder and portal lights become the lights above; a rect light's texture is shown across it; `dwBoxGeometry` and `dwSphereGeometry` become meshes; a `dwMeshLight` makes the Modo mesh it names emit. Intensity, decay, colour ramp, rod, barn door, cookie and VDB light filters are applied (also those set in Lighting controls), and textures on every kind of light. Combine filters are drawn, but for one inside another that does not multiply; that and what else has no counterpart are named in the notices. Compared with MoonRay: an environment, a sphere light, a box and a ball 1.014 (96% of tiles within 10%); decay, tint and ramp filters 1.009 (97%); a textured rect light 1.014 (93%); a mesh light item 1.014 (85%) |

Everything else is reported in the packer's warnings rather than dropped silently: a Modo Principled sheen, a light's shadow distances, fog lit by every light,
the alpha of baked procedural layers, layers on channels the shader lacks (specular
colour, coat normals, diffuse roughness), native shaders other than the Dwa surface ones, a third environment image (shown as uniform grey), and the film offset of a camera other than a perspective one. A render region is rendered alone, with the rest left black.

Added to what is translated since the table was written:

- **Curves** (a mesh's curves, splines and line polygons, and hair grown from guides): true
  curves on the GPU, with the object's width and taper and each strand's UV. The line through a
  strand's points is round straight segments with rounded joints; B-spline and Bezier strands are
  round cubic segments. Unless the object asks for round tubes they are lit as MoonRay's default
  strand is, a flat ribbon facing each ray (91% of tiles within a tenth of MoonRay). A partly
  absent material is honoured on them, and they blur when they move or change shape during the
  shutter.
  ![Curves, MoonRay left and MoonLightIPR right](../docs/images/moonlightipr-curves.jpg)
- **Hair**: on curves, `HairMaterial_v3` is a hair fibre with MoonRay's four lobes (light
  reflected off the fibre, passed through it, reflected once inside it, and the rest), by the
  formulas of MoonRay's own hair code and its rules for each lobe's roughness and offset. Hair
  colour can be textured. Glints (with each strand's own twist), the saturation of direct
  transmission and the layered cuticle Fresnel are drawn too: 76%, 77% and 78% of tiles within
  a tenth. `HairDiffuseMaterial` is its colour on a matte strand. Measured on
  a head of 2,500 strands: brightness 1.02 of MoonRay's, 77% (dark) and 80% (fair) of tiles
  within a tenth.
  ![Hair, MoonRay left and MoonLightIPR right](../docs/images/moonlightipr-hair_dark.jpg)
- **Toon**: `DwaToonMaterial` is read as itself, with its diffuse ramp and its toon highlight worked out by MoonRay's
  own rules (`BsdfToon.cc`), the highlight found from the lights alone and weighed as MoonRay weighs it. Brightness
  1.00, 99% of tiles within a tenth, with and without the highlight (October 13). Not drawn: a stretched highlight,
  its indirect reflections, a ramp extended into the unlit side, and cubic ramp blends (read as straight ones).
  With "Smooth toon edges on coarse meshes" on (MoonRay Source Overrides in Preferences; `MOONRAY_MODO_TOON_TERMINATOR`,
  as MoonRay is patched for it), the toon diffuse is lit by its smooth normals on a coarse mesh and its shadow rays
  start from the smooth surface, so its lit band has no steps along the faces; off, it is cut by the faces as
  MoonRay's own (October 15).
  ![A toon material, MoonRay left and MoonLightIPR right](../docs/images/moonlightipr-toon.jpg)
- **Hair toon**: `HairToonMaterial` is its hair colour lit as a strand (as `HairDiffuseMaterial` is) under up to three
  toon highlights, each by MoonRay's own rules: a surface's toon highlight (Toon_Surface, its default) with glass's
  Fresnel, or one whose ramp is read at how bright the fibre's first reflection is (Toon_Hair). Each dims what is under
  it as MoonRay's highlights do. Over the hair, each colour within about 3% of MoonRay's, with one, two and three
  highlights and with Toon_Hair (October 15). Not drawn: subsurface scattering on hair, separate front and back hair
  colours, a stretched highlight and indirect reflections.
  ![Hair toon with three highlights, MoonRay left and MoonLightIPR right](../docs/images/moonlightipr-hair_toon.jpg)
- **Skin**: `DwaSkinMaterial` is read as itself: albedo, scattering beneath the surface,
  moisture as a clear coat, and diffuse light passing through to the far side (diffuse
  transmission, on every Dwa surface material). Brightness 0.98, 95% of tiles within a tenth;
  with light passing through, 1.03 and 99% (October 13). Light beneath the surface is looked for
  across the surface and through the solid as MoonRay looks for it, which lights thin ears from
  behind by scattering.
- **Velvet (fuzz)**: MoonRay's `DwaVelvetMaterial_v2`, and `DwaBaseMaterial` with Show Fuzz, as MoonRay's
  FabricVelvetBsdfLobe: sin(N, H) to the power of one over the roughness (fuzz coverage + 0.05), normalized by
  MoonRay's table, softened by one more cosine; the lobes beneath lose what the fuzz reflects (its albedo table, by
  the fuzz colour unless its fibres absorb). Its samples are the diffuse lobe's. The tables are DreamWorks'
  (`src/device/velvet_tables.h`, Apache-2.0; see NOTICE.md). Not drawn: a fuzz normal of its own.
- **Volumes**: a `BaseVolume` with constant values, on a MoonRay box or sphere shape that has
  no material, is an even fog: it dims and tints what is behind it, scatters the lights' light
  once (MoonRay's default) with its anisotropy, glows with its emission, and thins shadows.
  Brightness 1.03 to 1.04, 80 to 89% of tiles within a tenth. The camera or a light may stand
  inside it. Not drawn: volumes with ramps, and a volume inside a shape that also has a surface
  material. A mesh MoonRay fills with an even volume is the same fog, bounded by its faces (box of
  fog on a floor: brightness 1.018, tiles 1.8% apart on average). Where a face of the fog lies in
  the plane of a surface, as its bottom on the floor, the ray looks again for a surface there before
  crossing, so the surface is not missed in stripes.
- **VDB volumes**: a Modo volume item with a VDB file, or a `VdbGeometry` item with a `VdbVolume`,
  is fog as thick at each place as the file's density grid says. The runtime's `modo_vdb_grid`
  reads the grid once into a plain block of at most 192 cells along an edge, which the session
  holds as a 3D picture; density, colour and anisotropy are the item's. Light scatters in it once,
  and it shadows and is shadowed. Against MoonRay: brightness 1.00 to 1.02, 79 to 92% of tiles
  within a tenth. It glows by its emission grid, and VDB volumes may overlap. Not drawn: motion
  from a velocity grid.
  ![A VDB cloud, MoonRay left and MoonLightIPR right](../docs/images/moonlightipr-vdb_cloud.jpg)
  ![Fog, MoonRay left and MoonLightIPR right](../docs/images/moonlightipr-fog_coloured.jpg)
- **Volume bounces**: with Volume bounces above 1, light in fog bounces again as MoonRay works it out
  (after Wrenninge), each further bounce stopped less, adding less and thrown more evenly, by the scene's
  volume attenuation, contribution and phase attenuation factors (Render Settings, Volumes). On a cloud at four
  bounces, brightness 1.00 with MoonRay's defaults and with all three at 0.2 (October 16).

  ![A cloud at four volume bounces with the default factors and with all three at 0.2, MoonRay left and MoonLightIPR right](../docs/images/volume-factors.png)
- **Pictures on lights**: sphere, disk, spot, cylinder and distant lights show their texture as
  rect lights did, each laid out as MoonRay lays it (91 to 95% of tiles within a tenth). A
  distant light with `normalized` off is as bright as MoonRay makes it (98%). Rect, disk,
  cylinder and distant lights are sampled where their picture is bright, which takes the noise
  out of a mostly dark picture; sphere and spot lights are sampled evenly.
  ![A picture on a sphere light](../docs/images/moonlightipr-textured_spherelight.jpg)
- **Modo's shading models**: a Blinn or Ashikhmin material is a Beckmann highlight at the roughness and
  strength that came closest to Modo's own renders, and a rough GTR one is weakened as Modo's is
  (`tools/probe_shading_models.py`, `tools/check_shading_models.py`). Against Modo a highlight alone
  is as bright to within one or two per cent for Blinn from a roughness of 0.2, Ashikhmin from 0.35
  and GTR from 0.7; smoother highlights stay dimmer than Modo's.
- **Imported MaterialX graphs**: UVs that nodes move, turn or scale, and arithmetic between
  images (one blended into another through a third, an image brought into a range, masks
  taken away), as a layer stack at the images' own sharpness.
- **The specular amount** of Modo's standard material and the Principled material's metallic
  and F0, as a weight on the specular lobe, as the plugin now sends them to MoonRay.
- **The sun of a physical sky**: the camera, and mirrors, see a disc of Modo's width in the colour
  Modo's own renderer gives it, which Disc In-Scatter changes; the disc lights nothing, and the sun
  light goes on lighting the scene as before. The colour is read from a table measured in Modo
  over sun height, haze and five amounts of in-scatter (`tools/probe_modo_disc.py`,
  `tools/build_modo_disc.py`); with Clamp Sky Brightness the disc's strongest part is 1. MoonRay
  is given the same disc as a second distant light.
  ![The sun's disc in a physical sky](../docs/images/moonlightipr-sun_disc.jpg)
- **Lights that are not normalized**, as described above.
- **Cameras**: Modo's orthographic camera, and MoonRay's own camera items set to render, each from the item's own
  place: a perspective camera with its focal length, film width, depth of field and bokeh; an orthographic one;
  a dome (a spherical camera by MoonRay's own formula, flips included); fisheye and spherical as before. Pixel aspect,
  a dome's stereo eyes and its zenith mode are not drawn. Against MoonRay: 1.00 to 1.01, 95 to 99% of tiles
  within a tenth (October 14).
- **Film offset and stereo eyes** (October 16): a perspective camera's film offset moves the middle of the picture as
  MoonRay's window does (scene form `H`). A stereo eye, of Modo's camera or a MoonRay perspective camera item, is drawn
  as MoonRay places it: the camera moved sideways by half the interocular distance and its film the other way, by that
  half times the focal length over the convergence distance; a camera set to both eyes shows the left. Each eye against
  MoonRay's: 0.0047 mean difference in tiles, against 0.018 for the other eye.
  ![An orthographic camera item, MoonRay left and MoonLightIPR right](../docs/images/moonlightipr-camera_ortho.png)
- **The tilt-shift camera** (2026-11-21): the kit's `TiltShiftCamera` (`tools/port_tilt_shift.py`, a MoonRay Source
  Override) leans the plane of focus by Merklinger's hinge rule. The packer sends the lean as two numbers, the focus
  plane's slope along the camera's right and up (`lens_focus_tilt`, focus distance times the sine of the tilt over the
  focal length in scene units, turned by the tilt direction; scene form `Y`), and `lensRay` meets each ray with that
  plane, through the point the focus distance down the view, in place of the square one. At 50 mm f/1.4 on a table-top
  street, untilted, tilted to lay the plane along the ground, tilted the other way for a miniature band, and turned
  sideways, MoonRay, XPU2 and MoonLightIPR draw the same plane of focus, and their means agree to 0.0002.
- **Shadow catchers** (2026-11-24): a material the kit marks `shadow_catcher` (`backplate.py`; MoonRay's
  `tools/port_shadow_catcher.py`) carries `MATERIAL_SHADOW_CATCHER` and its strength (scene form `Z`). Met past the
  camera it is its emission alone, unlit, and the path ends. Met by the camera it is (1 - strength) of its emission plus
  strength times its emission times the share of its light samples' unshadowed contributions that their shadow rays let
  through, per channel (`catcherShare`, from `directLight`'s samples, unclamped; lit by nothing, 1), and nothing bounces
  off it. As a matte (`MATERIAL_CATCHER_MATTE`) it shows no colour, and the alpha AOV holds strength times the shadowed
  share by luminance. A ground of emission (0.2, 0.4, 0.6) under a red ball and a sun: 0.1999, 0.3996, 0.5988 in the
  open, 0.001 to 0.012 in the ball's shadow (0.10, 0.20, 0.31 at half strength); the matte's alpha 0.001 open, 0.989
  in shadow. Scenes without a catcher render byte for byte as before.
- **Glass in alpha** (2026-11-24): as MoonRay's (`tools/port_glass_alpha.py`, `MOONRAY_MODO_GLASS_ALPHA`, unset on; the
  kit passes it as it starts the session, and starts it again when it changes). A camera path that has gone only
  through glossy or mirror transmission (glass, thin, frosted; cut-outs as before) and leaves the scene takes its
  throughput (mean of its colours) off the alpha, and the sky it finds goes to the Environment background pass rather
  than the glass's; reflections stay opaque. The beauty's program leaves the amount in the alpha slot's fourth number for
  the AOV program, launched after it, to take off (`seenThroughGlass`); a pixel that has seen glass keeps its alpha where
  the beauty takes no more samples. Against a sky of 1: glass 0.071 (MoonRay 0.078), thin 0.081, frosted 0.088, presence
  0.5 0.76 (0.75), solid 1; background = 1 - alpha and background + the other passes = beauty. Transmission 0.5 comes to
  0.58 against MoonRay's 0.77: MoonLightIPR leaves a solid through a plain interface, where MoonRay's material scatters
  half of it diffusely again. Off, glass is opaque as before; scenes without glass render byte for byte as before.
- **Displacement as fine as MoonRay's** (2026-11-24, kit only): a displaced mesh is split no finer than MoonRay dices it,
  at most `mesh_resolution` pieces an edge (2 to the Subdivision Level; a subdivided cage has its level's share already;
  seas as before), where it was split to 2 pixels an edge: a skin's pores and a jaw's outline came out strong and sharp
  where MoonRay's were soft (a tester's DwaSkinMaterial head). And a MoonShine material's (a native row's) Shader Tree
  displacement layers are read, as MoonRay reads them: before, such a skin was not displaced at all. On a made-up head
  (`test-results/moonlightipr-displacement-skin`): the outline's shift along the jaw within 0.1-0.3 px of MoonRay's
  (16.1 against 16.2 px), and the fine relief over the cheek 0.003-0.015 against MoonRay's 0.004-0.017, where it was
  0.06-0.10.
- **No bright lines along a skin's ridges** (2026-11-24): the diffusion's look through the solid for a far side (an ear's
  back, a leaf's) goes within 45 degrees of straight down, where it went within 85: nearly along the surface, it came out
  through the next fold, a jaw or a ridge, and added that light to what the probes across the surface had already made
  up to a flat surface's. On the made-up head lit by the sky, MoonLightIPR stood up to 9% (subdivided) and 35%
  (polygons) above MoonRay in thin lines along the ridge; now 2.5% and 5%. sss_far, sss_backlit, dwa_skin,
  dwa_skin_thin and dwa_subsurface against MoonRay are as before (sss_far 94.4% of tiles within 10%, sss_backlit 91.1%);
  scenes without subsurface render byte for byte as before.
- **64 coordinate slots** (2026-11-24, scene form `b`): every Shader Tree image's own repeat, offset, turn or projection
  is a coordinate set of its own (`coordinates.key`), and the scene had 8 for all its materials; the 9th on was left out
  with a notice. The Cobra's texture locators make about a dozen, and its tyre sidewalls (offset u -1) went untextured
  until the chassis, whose materials took slots first, was hidden: what a tester read as the card running out of memory.
  Now 64 (`UV_SLOTS`, `UV_SLOT_COUNT`, the kit's `UV_SLOTS`; form `a` had 32; packed meshes `PACKED_FORM` 3); the notice
  for any past them names what a set is. Each mesh's slot table is the last field of `DeviceMesh` (256 bytes of it on the
  card, and 256 bytes a mesh in each scene sent), so the fields every hit reads stay together. Of 70 layers each with its
  own repeat, 64 show and the other 6 are named in the notice. Separately, an image the card refuses on upload, which the room reckoned before
  the geometry did not foresee, is kept whole in the computer's memory with a line said for it, where the scene used to
  be refused (`MOONLIGHTIPR_TEXTURES_REFUSED=1` simulates it for tests). Scenes otherwise render byte for byte as before.

Since the 0.5.6.2 release (2026-11-26, for 0.5.6.3):

- **Adaptive displacement**: "As modeled" displacement is cut to what the camera sees (the kit's `displacement_budget.py`),
  so Modo's default Min Edge Length and Displacement Rate no longer blow up a large displaced plane. A displaced
  polygon mesh is welded, each point displaced once, so no cracks open along its edges; all displaced meshes together
  keep within a total (each keeps `DISPLACED_TRIANGLES`, 400,000, while there are at most 15; more share it). Smooth
  Positions is followed: the cage is split and smoothed as Modo smooths it before displacement.
- **Displaced hard edges stay sharp** (a Source Override, scene form `e`): each point is still displaced once, then the
  points are split at the mesh's hard edges so each side shades over its own faces, as Modo shows them.
- **Blobs and Sprites**: a Blob is a mesh made from its particles and drawn as any mesh; a Sprite is fog in puffs, lit by
  the lights alone (not the environment), casting no shadow, as Modo draws it (scene form `d`).
- **Cameras**: Modo's Spherical Map and Spherical VR cameras face as in Modo (they were mirrored), during drags too.

In 0.5.7 and 0.5.7.1:

- **Photometric (IES) lights** shine with their profiles, a light's own Shader Tree image colours its light, and Metallic
  Color maps are followed.
- **Glass past Total bounces** and **light through thin glass** (Source Overrides, on by default, as in MoonRay and XPU2):
  smooth glass and mirrors go on past Total bounces up to Mirror / Refraction, one way at each surface, and thin glass lets
  light through to its shadow.
- **Light through glass after a bounce** is no longer cut by MoonRay's Sample Clamp as if the path were one of MoonRay's
  split samples (a watch dial under its crystal was 0.17 against MoonRay's 0.49; now 0.49).
- **Metals** rise from their colour to white toward the edge as MoonRay's conductors do: the conductor flag (32) was never
  read, and dark metals took Schlick's curve and were up to a third darker than MoonRay from the side.
- **Denoised Beauty** keeps of the picture as rendered only what each small square's measured noise allows, and frames
  of Render Animation and Playblast save about 2.5x faster (one run of the image tool a frame).

In 0.6, the Pre-Production Checks update (each found by Parameter Soak Testing against MoonRay, see
[Parameter Soak Test results](../docs/PARAMETER_SOAK_RESULTS.md), unless said):

- **Rough glass**: the lights are sampled through a rough way out of a solid (`lightThrough`: next-event estimation with
  the Beckmann pdf of the exit, weighed against the continuing path by the power heuristic, whole when no bounce is left),
  and the path goes on non-sharp. A rough glass slab was 0.83 of MoonRay; now it agrees.
- **Fur** is MoonRay's flat ribbons: a hit is the closest approach to the strand's middle line within its segment and
  radius, and shadows and bounces leave from the strand's centre plus 1.5 radii, as MoonRay's epsilon hint has it. It was
  0.61 of MoonRay in direct light.
- **Converted Shader Tree materials** work out their roughness curve and specular strength at each hit, as the Shader
  Tree form does (the converted roughness map was 1.45x MoonRay); inside a masked group, where the specular amount itself
  varies, the amount is baked and laid on as each point's share of the lobe (the `_specShare` channel), where the
  material rendered as a mirror (found in testing, not by the checks). A Layer material masked by a value the same on
  both sides of its mask takes that value.
- **Modo's Checker edge on to its planar projection** is the two colours' average, as Modo draws it (a degenerate UV
  triangle says so), and reads a hair past each edge as the other engines do.
- **Lights and cameras**: a Modo Mesh Light lights at full strength (it lit at a few percent); a MoonRay Rect Light's
  Spread; each lobe switch of a MoonRay light; a MoonRay camera's Inside Out, Zenith Mode, pixel aspect, clipping planes
  and a DomeMaster3D camera's stereo eye; glass at Total bounces 0 is dark.
- **Materials**: a USD Preview Surface in the specular workflow reflects its Specular Color; Specular Amount layers are
  followed; the Texture Manager sets each texture's realtime size.
- **A second camera** chosen in the preview is the one rendered through, in realtime and for Focus, where realtime
  restarted in a loop and Focus measured from the first camera (reported, not found by the checks).
- **License**: Apache License 2.0, with an SPDX header on every source file.

## Build

MoonLightIPR uses the pinned CUDA 12.8 and OptiX 7.6 components that `tools/setup_xpu.py`
fetches for the XPU renderer, and the project's MinGW toolchain. NVRTC compiles the
device program, so no host CUDA compiler is needed. An NVIDIA RTX GPU is required.

    python tools/build_moonlightipr.py --probe --session

This configures `build/moonlightipr` and builds `moonlightipr_probe.exe`,
`moonlightipr_session.exe` and `shaders/MoonLightIPRKernel.ptx` with its feature variants. `--probe` runs the
standalone probe. `--session` runs `tools/check_moonlightipr_session.py`, which packs a
snapshot, drives the session as the plugin will, and checks progressive frames,
edits, a rejected scene and shutdown. Images and logs go to `build/moonlightipr`.

`python tools/stage_moonlightipr.py` copies the session, its device program and the
CUDA runtime DLL into one folder (`build/moonlightipr/stage` by default), which is the
layout `moonlightipr_session.supported()` expects. The session links statically and
needs no MinGW DLLs. `tools/check_moonlightipr_qt_session.py` then exercises the Qt
class; it needs a Python with PySide2, such as Modo's bundled interpreter.

## Local check, October 6, 2026

The probe passed on the RTX 3090 at 960 x 540 with a 196,610-triangle instanced scene:
about 1.0 ms per sample, 7 ms to denoise and read back, and about 1 ms from a
material, transform or camera edit to the next sample. The one-time pipeline setup
took 1.8 s. The images showed correct shadows, reflections and denoising by eye.
This is one small scene; it is not a benchmark and says nothing yet about real Modo
scenes or about agreement with MoonRay.

The session check passed with a hand-built snapshot (a ground plane, an instanced
ball and a faceted cube with per-polygon materials, a sun and a gradient sky) at
960 x 540. A camera, material or transform edit packed in under 1 ms, sent about
1.3 KB instead of the 169 KB full scene, and showed its first denoised frame 20 to
50 ms later; 256 samples took about 0.47 s. A 262,000-triangle mesh packed in 0.4 s,
once. The frames looked right by eye. The Qt class passed under Modo 16.1v9's
Python 3.9 and PySide2, outside Modo: of five edits submitted in a burst, only the
first and the last were applied and only the last was rendered to completion.

`tools/check_moonlightipr_renderer.py` passed under the same interpreter with the
`xpu-paths-0349-candidate` runtime supplying display conversion: two previews
through the plugin's `Renderer` completed on one session, 10 of 14 frames were
displayed (the rest arrived while a conversion was running), the finished frame was
always shown, and an unsupported light reached the notices.

That was the state on October 6. Since then MoonLightIPR has been used inside Modo on real
scenes, the comparisons with MoonRay above were made, and isolated-Modo tests drive the
panel with it (`tools/probe_curves_preview.py`, `tools/probe_materialx.py`, `tools/probe_hair.py`).

## Update latency

What happens between an edit and the next frame, measured outside Modo on a
200,000-quad mesh:

| Step | Before | Now |
|---|---|---|
| Panel change detection (`_digest`, twice per update) | 12.4 s each | 0.1 ms; 0.34 s the first time a mesh is seen |
| Pack after a camera, material or transform edit | 0.7 ms | about 1 ms |
| Pack after a full recapture of unchanged geometry | 2.0 s | 0.07 s |
| First pack of the mesh | 2.0 s | 1.3 s |

The panel used to stream the whole snapshot, every vertex included, through
Python's JSON encoder to decide whether anything changed. `scene_digest.py` hashes
each geometry list once and remembers it by identity; this serves MoonRay previews
too. The packer keys triangulations by the same content hashes, so a recapture into
new lists reuses them. Stop now pauses the session and keeps its meshes loaded;
only switching the preview engine to MoonRay, or closing the panel, ends it.

Capturing the scene from Modo happens before any of this. As of 0.3.50.1 a mesh of 5,000
polygons or more is read from Modo in one call by the plugin's native adapter: a
139,000-polygon test went from 4.8 s to 1.4 s. A scene with an imported MaterialX material
used to stall this step for minutes, which is fixed; the whole scene is also no longer read
again every 15 seconds while IPR runs.

With MoonLightIPR selected the panel looks for changes every 60 ms and renders an edit once the
mouse button is let go. In a drag it follows (*Follow drags*) it looks once for each picture.

### A drag's steps, 2026-12-30

The camera pulled in Modo's window with *Follow drags* on, a car of 36 million triangles at
1920 x 1080 on an RTX 3090, Denoised Beauty with Keep Metallic Flakes:

| What a picture waited for | Before | Now |
|---|---|---|
| The scene packed for the step | 43.6 ms | 1.0 ms |
| One sample a pixel | 84 ms, and 9.5 for the geometry AOVs | 38 to 43 ms |
| Divided by the surface colour, denoised, multiplied back | 244 ms | 25 to 29 ms |
| Read from the card and drawn | 95 ms | 2.2 ms |
| Pictures a second | 2.0 | 12 to 13 |

### A joint's steps, 2027-01-01

A mesh that a joint, a morph or a falloff bends used to come whole with every step: subdivided by the processor, packed, and its structure built
anew, 4.6 s for a dragon of a million vertices, so that the picture waited for the mouse to be let go. Subdivision is a fixed mix of the cage's
points, though, round by round. The session keeps which points and how much of each as it subdivides a mesh that something bends
(`SurfaceRecipe`, `surface_recipe.h`), and a step brings the cage's points alone (`modo-pose-v1`, 1 MB for that dragon). Three small programs on
the card make the surface and its normals of them (`posedRound`, `posedFaces`, `posedFacing` in `picture.cu`), and the structure is refitted in
place, built anew every 32 steps and at the release. Fur turns with the skin it grows on, by the same rule as XPU2's
(`xpu2/interactive/strand_roots.h`, `posedStrands`).

| The dragon's wing turned, RTX 3090 | Before | Now |
|---|---|---|
| A step's cage, subdivided and built | 4.6 s, at the release | 5 ms |
| From a step to its picture | | 31 ms |

The same pose packed whole is the same picture, 0.00004 apart on average. `MOONRAY_MODO_IPR_POSES=0` has the kit send such meshes whole, at the
release, as before.

- *Materials without the rows that change nothing* (`moonlightipr_materials.plain_groups`). A Shader
  Tree material in groups came to the card as some twenty rows, all but none to three of them one
  colour over another, and every row is worked out at every hit. A group laid on normally, whole and
  without a mask now stands for the rows in it, so that those of one colour are worked out as the
  scene is packed. This was the most of a sample, at rest too: 88 ms a sample before, 41 now.
- *A step says only what moved* (`moonlightipr_steps.py`, `SceneLoader::step`): the camera, the placings
  and the lights, laid over the scene sent last. `MOONRAY_MODO_IPR_STEPS=0` sends the scene whole.
- *The picture stays on the card* until it is drawn (`card_picture.h`), and is drawn straight into the
  memory the window reads.
- *A picture is shown though the next step already waits*, and steps that wait behind a newer one are
  passed over. Before, a quick drag had each finished picture thrown away for the next step.
- *The card is kept awake* between two steps: with little to do it falls to a tenth of its speed.
  `MOONLIGHTIPR_STIR=0` leaves it to itself.

`MOONLIGHTIPR_STEP_LOG=1` says of each step what its picture waited for.

### Render Booleans in a drag, and pictures at half their size, 2026-12-31

Dragged in Modo's window on the same card, three seconds each; the time is from the look at Modo to the
picture. The CAD assembly is of 14 parts, a sphere cutting them.

| | Before | Now |
|---|---|---|
| The assembly's cutter, 1920 x 1598 | 1.6 pictures a second, 1607 ms | 13.3, 100 ms |
| The AC Cobra's camera, 1920 x 1080 | 10.7, 126 ms | 20.3, 51 ms |
| The coffee maker's camera through a hazy vintage lens, 800 x 1000 | 13.0, 77 ms | 29.2, 43 ms |

- *A step says what a cut changed.* After the lights a step may name the cut faces made for it: their
  meshes, which placement each belongs to, and the cuts themselves (`moonlightipr_steps.Placed.cut`,
  `StepCuts` in `scene_loader.h`). Before, any drag of a cutter, or of a part one cuts, packed the
  scene whole at every step. `MOONRAY_MODO_IPR_CUTS=0` does that still, to compare.
- *Raw bytes.* Such a step is `step <n> modo-cuts-v1 <whole> <count>` and `<count>` bytes after the
  line. A session looks for no other form where its program does not hold the word: an older one gets
  `modo-step-v1`, in hexadecimal, and the scene whole where something is cut.
- *`sdf_bake.exe` makes a cutter's own shape* from its numbers, 285 bytes in place of its polygons.
- *Rounded edges are read by `std::from_chars`*, 50 ms in place of a second, and kept where a step
  leaves the parts as they were.
- *Pictures at half their width and height* (`Renderer::setQuarter`, `DragSize`): a drag's picture of a
  quarter of the pixels, enlarged by OptiX's own denoiser as it cleans it (`UPSCALE2X`, with the
  surfaces' colours and normals at the small size). The CAD scene took 163 ms a picture and takes 53,
  the AC Cobra at Full HD 53 and 21. Against 64 samples a pixel both are as far off (0.032 and 0.030,
  root mean square); fine seams are softer and a car paint's flakes rest until the release, whose
  first picture is a whole one. Chosen at a drag's first step where a whole picture would take over
  30 ms; the preferences' *Drag pictures* says always or never. Not for an AOV or through a film.
- *What a hazy lens spreads is laid over a drag's picture on the card* (`SpreadLight`,
  `rhea/lens_glow.h`): the picture's cells are added up there, the few hundred sums sent to each other
  on the processor, and laid over it as it is drawn. The picture went to the processor and back for it,
  25 ms of the coffee maker's 49; now 2, and the same picture to the last byte.
- *The kit hands a drag's further steps on by a short way* (`render.Renderer._moonlightipr_step`), as it
  does under XPU2 RT: what has not changed is not worked out again. 15 ms of Modo's thread a step
  became 5, and the kit leaves Modo twice as long as it took, so a step goes at every look at Modo
  and no longer at every second one. Modo is looked at as soon as it tells of a move.
- *A picture is copied once*, from the session's memory into an image the preview draws as it is (the
  kit's `picture_room`), and is on screen 3 ms after.
- `tools/check_moonlightipr_session_steps.py` holds each kind of step against the scene packed whole
  with things there: nine of nine the same to the last bit.

### Something new in the scene, or gone from it, 2026-12-31

A light, a mesh, a copy, an instance or a material made while realtime runs, one taken away, hidden, or brought back by Undo, had the kit read the
whole scene again. It reads now what is new and what is gone, and the rest stays as it was read (`incremental.grown`, `changes.Changes`); the session
keeps every mesh it has on the card, as before. In Modo's window, the AC Cobra at 1920 x 1080 on an RTX 3090, seconds from the command to the first
picture with it:

| | Before | Now |
|---|---|---|
| A light | 1.8 | 0.6 |
| A cube | 1.8 | 0.8 |
| A copy of the largest mesh, 120,000 triangles | 3.6 | 2.7 |
| An instance of it | 3.0 | 1.7 |
| A material of its own for the cube | 7.9 | 2.2 |
| A MoonRay RectLight | 2.0 | 0.6 |
| The cube hidden | 2.6 | 0.7 |
| The light deleted | 1.8 | 0.4 |
| The instance deleted | 1.7 | 0.5 |
| The copy deleted | 1.7 | 0.7 |

What is left of a copy's time is mostly Modo's own: it draws its own views of the new mesh first.

*A material keeps its place* (`text_numbers.places`). A mesh is sent with its faces' materials by their places in the scene's table. Numbered by their
order alone, one more moved the others along, and all of a car's meshes were sent and built again for a cube's material, 4 s of the session's time.
Now each keeps the place it was given first for as long as the scene is open, in a drag's steps as well, and the next new one takes the place of one
that is gone.

*A kernel that is ready stands in for one that is not* (`src/ready_kernels.h`). The render kernel is compiled for the features a scene uses, and OptiX
takes one to three minutes over a set it has not met on this computer. A glass given to a mesh, or the last light taken away, could be such a set, and
the preview stood still for a minute. Now the smallest compiled kernel that has all the features and others besides draws in the meantime: the same
picture, up to half as fast. The exact one is compiled in a process of its own (`moonlightipr_session --warm <kernel> <features>`, below normal
priority) and draws from the next scene on. Which ones are ready is written down beside OptiX's cache (`MoonLightIPRCompiled.txt`), each with a mark
of its text and of the driver, as either being another has it compiled again. The kit's warm-up compiles the kernel with every feature last, so that
there is always one to stand in. `MOONLIGHTIPR_EXACT_KERNEL=1` waits for the exact one, as before; `MOONRAY_MODO_MOONLIGHTIPR_WARM=0` compiles
nothing beside a preview.

*A finer image is made beside the preview.* Where the camera reads an image finer than it was given (`DEMAND`, the Texture Manager's *On demand*), or
its size is set there, the kit converts it anew. The scene was packed only once that was done: a layer switched on again was seen 5.6 s later, as its
images were wanted at 2048 pixels and more for the first time. The scene goes on with the largest version there is now, and is packed again once the
finer one is made (`conversions.BESIDE`, `Compiler.texture`, `Session._finer`). Compressing it for the card, which held the picture still for half a
second an image, is done there as well, by `moonlightipr_session --prepare <srgb> <file> [...]`, which needs no card.

The materials that are kept from one pack to the next (`_materials_compiled`) went by the scene and its settings alone. What the card asks for is neither
of the two, so an image got finer only once a material was edited, and the list of which image each slot of `DEMAND` is was empty after every pack
that took them over: from 0.6.4 to 0.6.6. They go by it now, and the list is kept with them (`moonlightipr_textures.wanted_now`, `slots_held`).

### A region refined from what is there, 2026-12-31

With realtime on, a region drawn in the preview window takes every sample from then on and is all that is shown (the window leaves out the rest:
`viewer.set_region`); what is rendered stays, in it and about it. Before, realtime was switched off, and the region began from nothing.

`region modo-region-v1 <left> <top> <right> <bottom>` tells the session (0 to 1 from the upper left corner; without numbers, the whole picture
again), and `Renderer::setFocus` the renderer. It goes by the squares of 8 pixels that the clean ones are judged by. All that a launch renders
has one sample count (`LaunchParams::sample`), so once a region is set the squares have their counts each: of those that are wanted the ones with
the fewest samples go first, until they have as many as the next, and then together. A launch passes the others over as it does clean ones. No
kernel changed for it.

- A new picture with a region set has one sample everywhere first, so that there is one when the region is taken away, and the region takes the rest.
- A region has no more samples than the picture may have (*RT pixel samples*). Squares that were clean enough for the whole picture go on to that
  limit where they are looked at closely.
- The region taken away, the rest of the picture goes on from where it stood.

On the Cobra, drawn at 20 samples: outside the region not one square changed meanwhile, and at the end the squares outside are those of a plain
render of 32 samples, bit for bit, the squares inside those of a plain render of as many as they have.
`tests/test_region_in_rt.py` runs the counting by itself.

### The flakes, the bumps and the way to the screen, the evening of 2026-12-31

- *The flakes of a drag's picture are cleaned by a small filter of our own* (`pictureSpread`, `Renderer::setPassing`).
  Metallic flakes have a picture denoised twice, once without them and once for them alone, 25 to 29 of the 53 ms
  that a whole picture of the AC Cobra took. While the mouse is held the second of these is a filter of 5 x 5 pixels
  run at steps of 1 and 3, which mixes only what lies on the same surface by its normal and its colour. The picture
  at rest, the first after the release among them, has them denoised as before.
- *A bump works out the rows it reads, and no others* (`src/layer_use.h`). The slope of a height is found by working
  the material out at four points around the hit. Each row of a material carries marks now that say whether a bump
  goes by it, whether its height is one of its slopes, and whether the surface is there at all (presence); the four,
  and a ray that only asks whether a leaf is there, pass over all others. `tests/test_layer_use.py` holds the marked
  way against the whole one on 20,000 materials made up by chance: the same numbers, to the last bit. What it wins
  goes by the material: the AC Cobra's drags are as quick with it as without (143 and 142 pictures in four seconds).
- *The picture goes to the screen past Modo's own thread*, into a window that lies over the preview while the mouse
  is held (`rhea/DESIGN.md`, section 70), and the drag is looked at once for each picture, as late as it can be:
  every step says when it was taken up (`@@MODO_SESSION TAKEN`), how long it took and how long it was waited for (`STEP`).
- *A step leaves for the session as it is written* (`MoonLightIPRSession._push`). Qt hands a command to a program only
  once its own thread comes back to its events, in a drag behind a move of the mouse or a picture of Modo's own view.

The camera of the AC Cobra pulled in Modo's window, 1920 x 1080 on an RTX 3090: 35 pictures a second, where the
afternoon of the same day had 20.3. 28 of them came with the window and 23 with a first, deaf form of the timing.

### Pictures of a drag that go by the one before, 2026-12-31

The user: "have temporal denoiser as a switch in preview prefs"; the next day: "let's make temporal denoising default to on in the kit". On unless it is
switched off (*Temporal denoiser*, `native.ipr_temporal`); told to a session that runs
by `temporal modo-temporal-v1 <0 or 1>`, so that nothing is loaded again, and to one that starts by `MOONLIGHTIPR_TEMPORAL`.

- *OptiX's temporal models* take the place of the two that clean a drag's pictures: `TEMPORAL_UPSCALE2X` for those at half their size, `TEMPORAL` for whole
  ones (`Renderer::setTemporal`, `goBy`). Beside the picture each is given the one it made before and where every pixel was in that.
- *Where a pixel was* (`pictureFlow`): the kernel leaves with the guides how deep the surface lies and which instance it is of (their fourth numbers, which the
  denoiser passes over). By the camera as it was then, and for a thing that is pulled by the way back from where it stands now to where it stood
  (`waysBack`), that gives the place to a part of a pixel. A picture that was passed over is no harm: both are of the last one that was made.
- *It begins afresh* where more is another than the view and where things stand: a light, a cut, a new scene, the release. The light of a moment ago would
  linger in the picture else.
- *What it gives is calm.* Against pictures of the same steps rendered longer each is as near as without it. But over a slow drag of the AC Cobra's camera,
  24 steps, what differs from one picture to the next is a quarter less at half size (0.51 of 255 in place of 0.68), and 7 % less for whole pictures (1.01
  for 1.08), where the paint's flakes stand as they were rendered. It costs 3 ms a picture at 1920 x 1080 on an RTX 3090.

`tests/test_moonlightipr_follow_drags.py` holds the places against a camera and things moved by chance.

## Known gaps in the hookup

- MoonLightIPR makes the beauty, Denoised Beauty and the AOVs listed above; Cryptomatte and the other
  buffers need MoonRay, and choosing one says so.
- With the ACES or an OCIO view transform the picture goes through a slower display path
  than plain sRGB; its cost during fast IPR updates has not been measured.
- Viewport navigation reaches MoonLightIPR when the mouse button comes up, unless Follow drags is
  on in the Preview Preferences (off by default), which follows each step of a drag.

![A moving cube and a moving spot light, MoonRay left and MoonLightIPR right](../docs/images/moonlightipr-motion.png)

*Motion blur of a moving cube and of a moving spot light: MoonRay on the left, MoonLightIPR on the right (October 15).*

## Not done yet

- Volumes with ramps, and a VDB volume's motion from a velocity grid.
- The layer features listed above as reported; a Combine light filter inside another that does not multiply.
- Moving mesh lights and light filters during the shutter, and a measured comparison of motion blur with MoonRay (moving objects, instances and lights were compared by eye on October 15).
- A test of OCIO colour spaces, and of UDIM against a MoonRay that loads the tiles.
- Comparison against MoonRay on scenes captured from Modo. Most comparisons above use
  scenes built by `tools/compare_moonlightipr.py`.
