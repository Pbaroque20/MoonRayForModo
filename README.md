# MoonRay for Modo

[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](LICENSE) [![Release](https://img.shields.io/github/v/release/Pbaroque20/MoonRayForModo?include_prereleases&label=release)](https://github.com/Pbaroque20/MoonRayForModo/releases/latest)

<img width="2048" height="829" alt="Screenshot_2026-10-15_174857" src="https://github.com/user-attachments/assets/0330c515-5e3a-4388-802b-200e814cd811" />
<p align="right"><i>Technik Tom by Pixelwerk, with MoonLightIPR active</i></p><br>

MoonRay for Modo integrates DreamWorks’ open-source MoonRay renderer with **Modo 16.1v9 on Windows**, running natively without WSL. Developed by Raphael Tobar w/ AI-Assistance.

The plugin includes CPU, XPU and XPU2 rendering, a dockable live preview with a second GPU preview engine, native MoonRay materials with a graph editor, Shader Tree translation, MoonRay's own lights and other items, MaterialX and RDL scene import, AOVs, and denoising.

**Built on MoonRay [2026.29.1](https://github.com/dreamworksanimation/openmoonray/releases/tag/v2026.29.1)** (OpenMoonRay's latest release; MoonRay 18.4), with the plugin's own patches for Windows and the preview.

<img width="2000" alt="Four P-51 Mustangs over snowy mountains, rendered with MoonLightIPR" src="docs/images/pixelwerk-mustangs.jpg" />
<p align="right"><i>By Pixelwerk: motion blur, depth of field, VDB volumetrics, metallic and textured surfaces, with an HDRI spherical light, in MoonLightIPR</i></p><br>

<!-- <img width="2000" alt="Four P-51 Mustangs flying over snowy mountains, animated, rendered with MoonLightIPR" src="docs/images/pixelwerk-mustangs.gif" /> -->
https://github.com/user-attachments/assets/f3b70dc8-7ed7-4852-a1da-95a195f7121a
<p align="right"><i>Also by Pixelwerk: the Mustangs in flight, an animation rendered in MoonLightIPR</i></p><br>

**Current version: 0.6.5.3 — pre-production hotfix.**

- **Scenes keep their environment where Octane or Cycles is installed too:** the kit read the other renderer's settings as its own, and scenes you made or opened after the first came out black, clouds solid and spheres flat-sided
- **Pictures with an alpha channel look as they do in Modo:** HDRIs with odd alpha values no longer come out black, and see-through textures, leaves and decals have their right colours in every engine
- **Read a diagnostic image where you point:** a crosshair, and a note beside it with the noise, the samples or the light there

**0.6.5.2 brought:**

- **Diagnostics shows where a picture's light comes from:** what each bounce and each lamp gives and what a limit cuts off, as pictures in the preview window too; set what you want and render once
- **Heavy scenes open and move faster:** with its textures converted, Sponza's first preview comes 16 seconds after you press RT where it took 27, converting them takes half as long, an edited mesh shows sooner, and Rhea follows the camera faster among many lamps
- **Light passes through clouds and air:** a texture on Dissolve no longer keeps the light from what is behind it
- **What you hide or switch off is out of the picture** as in Modo's own renderer: Groups, parents, hidden polygons
- **The kit checks its own files** after an update, says which are old or missing, and clears out what older versions left
- **Editing a heavy mesh no longer fills the memory,** and a scene Modo cannot evaluate no longer closes it

**0.6.5.1 brought:**

- **Dark places come out clean in XPU2 renders through a vintage lens:** no more black squares or blotches, and the denoiser leaves no grain on black things

**0.6.5 brought:**

- **Vintage lenses and film:** dwVintageCamera looks through twenty old prime lenses, traced through their glass, and dwVintageFilter develops the picture as film; both have presets and show in every preview
- **Lock film gate:** the picture takes the shape of the camera's film
- **History:** a scene's last ten renders to compare side by side, with their settings, time and noise
- **Diagnostics recommends settings for a clean picture,** with or without a denoiser, and tries them for you
- **Realtime keeps up with you:** up to twice as many pictures while you drag in Rhea, the whole view at once in XPU2 RT, and materials, films and compositor graphs that change as you drag a value
- **Motion blur follows the way a part really takes** in XPU2 and MoonLightIPR: propellers, rolling wheels, curved flights
- **The MoonShine graph editor and the Compositor look cleaner:** drag images in from Explorer, and drag numbers up and down
- **Rigged and deformed meshes follow in the preview, Save Checkpoints works again,** and 34 more fixes

**0.6.4.2 brought:**

- **XPU2 no longer fails with CUDA error 719 when little RAM is free:** its own limit on RAM kept the graphics driver from the memory it needs, whatever the card
- **Live materials, Rhea's new look:** sharp textures, reflections that move with the camera and no blotches while you move a scene in XPU2 RT
- **Camera drags follow the mouse on heavy scenes,** and when you let go XPU2 comes in over the whole view, in five passes
- **Heavy scenes load several times faster:** a car of 10 million polygons is read in 37 s, where it took 157, and in 5 s after it was saved again
- **XPU2 and MoonLightIPR share one reading of the scene:** switching between them no longer holds Modo
- **MoonLightIPR shows display filters,** and with a denoiser on, filters go over the denoised picture
- **Report a Problem quotes the graphics driver** on why a GPU program failed

**0.6.4.1 brought:**

- **XPU2 tries again after a graphics card error,** with larger GPU stacks (LGS on the status line), rather than leave the scene to MoonRay XPU
- **Another scene ends the last scene's renderers at once,** so that two scenes never share the graphics card
- **Curves follow everything in Modo's Curves panel:** Render Curves, Curve Radius in meters or pixels, its gradients, Start and End, Render Curve as Polygons and the Refinement Angle
- **Turning an environment picture by dragging lands** in XPU2 RT and MoonLightIPR, as a typed value does
- **Report a Problem sends the scene too,** and says where XPU2 failed
- **A runtime program that cannot start names the DLL it lacks,** and says when a file was left from an older runtime
- **The MoonRay Object tab has no Curves section:** curves follow Modo's Curves panel, overrides or not; hair keeps its strand settings in the Hair section

**0.6.4 brought:**

- **Atmospherics:** fog and clouds with glories and coronas (dwFogVolume), ice clouds with halos, sundogs and arcs (dwIceCloud), iridescent clouds (dwIridescentCloud), haze of dust or smoke, and moonbows by moonlight, each with presets
- **Render Animation:** a progress window you can cancel from (OK once it is done), the camera you choose, the preview's engine, and a question before it overwrites frames already there
- **The preview window has its own camera**, with camera navigation in the picture, and focus that shows its distance as you hover
- **Saving pictures:** Save Image as JPEG, or as a PNG with straight or premultiplied alpha; transparent backgrounds without a black halo in Photoshop, and no light rim where depth of field softens an edge
- **XPU2 takes more:** heavier scenes, as much geometry as the graphics card holds, scenes up to 100 km across, and scenes that name no camera
- **MoonRay and XPU2 for AVX2 processors** (System > Preferences > MoonRay > Processor), sharing the AVX build's files; OpenImageIO built without FFmpeg; every library of the runtime credited
- **Package for Render**, **fur that grows 17 to 29 times faster**, **wheels that blur along their arc**, and **Double Sided as in Modo**

**0.6.3.4.1 brought:**

- **The environment never silently lost:** previews start fresh when another scene is rendered, an unreadable environment picture is made again, and the Render Log says why an environment is missing
- **Modo Dome Lights render** in every engine, by their colour, strength and picture
- **An HDRI's bright sun no longer speckles the picture**, and the three engines agree on it; MoonLightIPR's background gradient is smooth beside a picture
- **Rhea always ends on XPU2's picture**, and its status counts only what it has learned

**0.6.3.4 brought:**

- **Camera drags keep up on heavy scenes:** XPU2 RT follows a drag of a million-polygon scene with five to ten pictures a second, and letting go no longer holds Modo, so you can go straight from orbiting to panning
- **MoonLightIPR refines after a drag every time**, and **Hold at first samples** (Preview Preferences) keeps each change at its first samples until you Alt-click the picture or Modo's 3D view
- **MoonLightIPR reads the scene once:** no more 3-second pauses when the camera comes close to a texture, RT is switched on again or the Texture Manager is opened
- **Mesh Lights of any size, in every engine**, their shapes read many times faster; a MoonRay MeshLight with no Geometry shines from its Prototype
- **The rainbow in the right place** in XPU2 and MoonRay with the camera turned, and **Fit to Camera** for the rain curtain
- **Report a Problem** (MoonRay menu): a failed render reported on GitHub, with its logs, from your browser
- **Fixes:** hidden meshes come back in the preview when shown again; XPU2 takes a Volume Quality of 0 and keeps its shaders in a cache of its own; DwaBaseMaterial starts at Roughness 0.5 again; Invert on Image nodes is a checkbox

**0.6.3.3 brought:**

- **Sharp Render Boolean cuts:** the cut face follows the part exactly, thin walls and corners included; where cut parts overlap the smaller fills the overlap, or the larger with **Reverse Mesh Priority**
- **Render Booleans and rounded edges update fast:** moving a Render Boolean or a part it cuts takes a fraction of a second on complex CAD parts; XPU2 takes it as a change to the scene, and MoonLightIPR follows the drag live
- **XPU2 shows heavy scenes sooner:** a scene with heavy subdivision or displacement shows its first picture within seconds, renders and animations too, and goes on to full detail without starting again
- **dwOcean presets:** a Preset popup starts a sea from Calm to Storm, a long swell, a lake or a tropical lagoon
- **Rounded Edge Width in your units**: millimetres, centimetres, metres, inches, microns or feet; type "5 mm" and the field turns to it
- **The preview fits its window** (Fit to window, the new default), and **Convert to MoonShine Network** for the materials selected in the Shader Tree (right-click)

**0.6.3.2 brought:**

- **Rounded Edge Overhaul:** rounded edges look right on CAD models, drawn in the shading in every engine, without dark bands, or notches at the corners of n-gons
- **Highlights Only** for an object's rounded edges: they catch the light in their reflections, without darkening toward a face in shadow
- **Transfer Modo Rounded Edges Values to MoonRay Meshes** (MoonRay menu): Modo's materials' rounded edges onto each mesh's MoonRay tab
- **Rounded edges come from the MoonRay tab alone**, not from Modo's material Rounded Edge Width
- **Car windows render as glass again**, where glass modelled as two surfaces showed as a mirror
- **Rounded edges need nothing prepared**: nothing is baked for them, and the crease where two separate meshes meet is no longer rounded
- **XPU2 holds larger scenes** on the graphics card

**0.6.3.1 brought:**

- **XPU2's final renders no longer restart** partway from a coarse picture: Render, renders to a file and animation frames start with the full scene
- **XPU2 renders scenes with more than 256 textures**, where it left them to MoonRay XPU
- **Texture-driven replicators** stay in XPU2 when a copy's placement comes out undefined: that copy is left out

**0.6.3 brought:**

- **Rounded edges:** Modo's Rounded Edge Width renders as truly rounded edges in light, shadow and reflections, n-gons included, set per object on its MoonRay tab; where two rounding meshes meet, the crease between them rounds too
- **Rain Volume:** rain that makes rainbows, the primary bow and the secondary, from the drops' own optics; its curtain can be endless, like part of the sky (Infinite Depth), show the bows alone without the rain (Hide Drops), and fade out softly at its edges (Feather)
- **Dielectric Priority:** overlapping glass and water, such as a drink in a glass, render as one
- **Render booleans** in every engine; a chosen denoiser applies in every engine
- **XPU2 Rhea's hybrid look** (the default until 0.6.4.2): while XPU2 works, the preview shows the lighting it has already rendered where it has seen the view, and a smooth shaded gradient where it has not, the two fading together
- realtime orbits in heavy replicator scenes reach XPU2 in about 2 seconds
- **XPU2 animations render to the end**, at any size; open meshes (a glass plane, a wing) refract alike from both sides
- MaterialX files built from BSDF closures import; UDIM sets render on Windows; Export AOVs keeps the environment in the beauty

| | |
|---|---|
| ![A double rainbow in a rain curtain against a dark sky](docs/images/rainbow-double.png) | ![A rainbow across a daylight sky over the sea](docs/images/rainbow-daylight.png) |
| ![A rounded cube under a low sun: the plugin's rounded edges beside a cube modelled with rounded edges](docs/images/rounded-edges-virtual-vs-real.jpg) | ![Render booleans: a sphere with a wedge cut out, a block of cheese with round holes, and a sphere cut by a cylinder, cut at render time](docs/images/render-booleans.webp) |

![The Rain Volume's curtain six ways: rain with its rainbow; feathered at its edges; with Infinite Depth; with Hide Drops, the bows alone; Hide Drops feathered; and Infinite Depth with Hide Drops](docs/images/rain-curtain-modes.png)

More in [What's new in 0.6](docs/WHATS_NEW_06.md#new-in-063).

**0.6.2 brought:**

- MoonLightIPR's glass and coats as MoonRay's: rough glass no longer milky inside, coated glass and paint as bright as in MoonRay
- MoonLightIPR draws more of MoonRay's scene: an independent clearcoat normal, a metal's edge colour, more light, camera and MoonShine settings
- Assign Selected to MoonRay Material Group: Assign Material to Selected puts an existing material on the selection
- every MoonRay camera's and light's own tab shows its controls again

**0.6.1 brought:**

- MoonRay's lights are Modo's own lights, driven by Modo's light controls
- XPU2 renders light filters and IES lights on the graphics card
- XPU2 Rhea: XPU2 comes in from the centre of the view after a drag, cell by cell; no long re-preparation after big orbits
- Render Animation can keep the environment background in the beauty
- quicker previews and drags; MoonLightIPR follows the scene's bounces (water drops on a can no longer black)

**0.6 was the Pre-Production Checks update:**

- Every setting the plugin exposes was checked in MoonRay, XPU2 and MoonLightIPR by Parameter Soak Testing, and what the checks found is fixed.
- Modo's Tiles, Waveforms and 13 more Enhance: Modo textures look as Modo draws them.
- Every Modo procedural is a MoonShine node with its own picture.
- Triplanar projection works in every engine.
- MoonRay shows the Camera Background.
- From 0.6 the plugin, MoonLightIPR, XPU2, XPU2 Rhea and Rhizome are under the **Apache License 2.0**.

**Earlier releases:**

- **0.5.7.1** brought:
  - **XPU2 Rhea's vector look**, which draws each object as a smooth gradient while the camera moves and settles into Rhea's own colours at rest
  - glass that renders through where Total bounces ran out, and thin glass that lets light through to its shadow
  - MoonLightIPR lighting through glass and dark metals as MoonRay does
  - XPU2 about 2.3× faster on processors without FMA
- **0.5.7** brought:
  - every Shader Tree texture into MoonShine, plain Modo materials as MoonShine materials and **MoonShine to Shader Tree** to go back
  - photometric (IES) lights
  - a faster, smoother **XPU2 Rhea** with its own outlines
- **0.5.6.3** brought:
  - **Shader Tree to MoonShine**, which moves a scene's Shader Tree textures into MoonShine graphs so Modo no longer holds the images
  - HDRIs and spherical cameras that face as in Modo
  - adaptive displacement with sharp hard edges
  - Blobs and Sprites
  - XPU2 shaders that compile in half the memory and render faster
- **0.5.6.2** brought **glitter to MoonLightIPR**.
- **0.5.6.1** brought the **Backplate**, an HDRI and the photo shot with it in one item, with **shadow catchers** in every engine.
- **0.5.6** brought **XPU2 Rhea**, the realtime part of MoonRay XPU2, which keeps XPU2 smooth in dense scenes, from a biased first picture to its unbiased render. The plugin is no longer experimental.
- **0.5** brought:
  - **MoonRay XPU2**, a new GPU renderer for previews in which the processor and the graphics card work on the same picture at once, now the default
  - realtime that keeps up with heavy scenes and a Scene cache
  - Modo's procedural textures worked out through the object, 145 of Modo's Enhance textures among them
  - Modo's light volumetrics and fog
  - MoonLightIPR starting in seconds

  Install the new runtime with it.

· [Download 0.6.5.3: the kit, the Windows runtime and the MoonRay content](https://github.com/Pbaroque20/MoonRayForModo/releases/tag/v0.6.5.3)

· [Installation instructions](docs/INSTALLATION.md) 

· [How it works: MoonRay on Windows, and the C++ adapter](docs/HOW_IT_WORKS.md) (for developers)

· [What's new in 0.6, the Pre-Production Checks update](docs/WHATS_NEW_06.md) and its [Parameter Soak Test results](docs/PARAMETER_SOAK_RESULTS.md)

· [What's new in 0.5](docs/WHATS_NEW_05.md) 

· [What's new in 0.4 to 0.4.3.1](docs/WHATS_NEW_04.md) 

· [MoonRay's features in the plugin](#moonrays-features-in-the-plugin) 

· [Modo's features in the plugin](#modos-features-in-the-plugin) 

· [Engineers' notes: where the plugin changes MoonRay](patches/native-windows/README.md)

Work on the next version goes on in the [MoonLightIPR branch](https://github.com/Pbaroque20/MoonRayForModo/tree/MoonLightIPR).

![The MoonRay Preview window in Modo, rendering an imported MoonRay scene](docs/images/preview-window.png)

*The preview window in Modo 16.1v9, rendering The Wooden Staircase (by Wig42, CC BY) after it was imported from MoonRay's own scene files.*

## Major features

![Cellular automata scheduling in XPU2](docs/images/xpu2-cellular-scheduling.gif)

*Cellular automata scheduling in XPU2. Both CPU/GPU contribute asynchronously towards the image. Footage provided by Pixelwerk.*

- **MoonRay XPU2**: a new hybrid renderer for previews. The processor and the graphics card work on the same picture at once, samples go where the picture is still noisy, and its pictures settle to MoonRay's own. Final renders come from MoonRay. *XPU2: Asynchronous Monte Carlo Path Tracer designed by Raphael Tobar. Not affiliated with or endorsed by DreamWorks Animation.* (Core architecture information can be found in [xpu2-foundation](https://github.com/Pbaroque20/xpu2-foundation).)
- **XPU2 Rhea** (new in 0.5.6): the realtime part of MoonRay XPU2, made to keep XPU2 smooth in any dense scene. Rhea keeps the light XPU2 renders on the scene's surfaces and projects it into each new view, so a camera move starts at once from a biased render and becomes XPU2's unbiased one as its samples come in, without avoiding MoonRay's expensive shaders. Its look since 0.6.4.2, Live materials, draws textures, metal, reflections and glass anew for every view. With XPU2 RT follows drags (Preview Preferences), every step of a viewport camera drag shows a picture. *XPU2 Rhea: a surface radiance cache projector designed by Raphael Tobar. Not affiliated with or endorsed by DreamWorks Animation.*
- **Backplate and shadow catchers** (new in 0.5.6.1): an HDRI and the photo shot with it, in one item. The HDRI lights the scene, the photo is seen behind it, in reflections and through glass, and the ground catches the scene's shadows; any mesh can be a shadow catcher. MoonRay, XPU2 and MoonLightIPR alike.
- **dwVintageCamera and dwVintageFilter** (new in 0.6.5): twenty vintage prime lenses traced through their glass, and film stocks with grain and halation, each with presets. MoonRay, XPU2 and MoonLightIPR show the same picture, with RT on too.
- **History and Diagnostics** (new in 0.6.5): the last ten renders of a scene kept to compare two at a time, with their settings, time and noise, and settings recommended for a clean picture. New in 0.6.5.2: where the light comes from, bounce by bounce and lamp by lamp, and what holds it back, shown in the picture. New in 0.6.5.3: a crosshair and a note say what is there where you point.
- **Rhizome: rendering across machines** (MoonRay > Rhizome: Decentralized Rendering): a frame or a range rendered by XPU2 on every machine running a Rhizome node, machine to machine with no render server, and the picture comes out as one machine would render it. The same window starts a node, shows the machines at work and approves new ones. Two ways to set it up: Option 1, the kit installed on every machine; Option 2, head to headless nodes that need only the runtime folder ([Installation](docs/INSTALLATION.md#rendering-across-machines-with-rhizome)). Windows only. Confirmed by a user on 13 November 2026 between two computers: their main workstation (Ryzen 9 7950X, NVIDIA RTX 5090) and an AMD Ryzen Threadripper 1950X with an NVIDIA GTX 1080 Ti. That 1080 Ti is older than XPU2's GPU programs support, so the second machine renders its share on its processor (expected by design; not yet checked in that test's logs).
- **MoonLightIPR**: the plugin's own GPU preview engine (NVIDIA), which shows an approximation of MoonRay's picture moments after each edit. Since 0.5.4 it also makes final renders with the Render button, with its own AOVs and denoised beauty.
- **Smart Render** (XPU Only): MoonRay stops by itself once the picture is clean enough for the denoiser, and denoises it.
- **Safe Denoising**: stop a MoonRay render at any time and keep it, denoised. **Continue** takes it up where it stood.
- **Draft mode**: the scene as clean outlines, redrawn at once after a move, and while you drag. Press **Region** and drag to render just that part among the lines.
- **One dockable preview, three engines**: MoonRay for the full render, MoonRay LS for a quick low-sample look, and MoonLightIPR. **Important Parts First** renders the most detailed buckets before the plain ones.
- **MoonRay's own materials and items in Modo**: native MoonRay materials with a node graph editor, and 30 of MoonRay's lights, light filters, cameras, shapes and volumes as Modo items.
- **Modo scenes render in MoonRay**: Modo's lights, daylight, standard and Principled materials, textures, fur, curves, hair and instances are translated for you.
- **Compositor**: a node graph over a finished render's buffers, with nothing rendered again.
- **MoonRay scene and MaterialX import**: `.rdla` and `.rdlb` scenes come in whole; `.mtlx` materials become Shader Tree materials.
- **Outputs**: AOVs and light path expressions, one-click Cryptomatte, deep EXR, texture baking, and denoising with OptiX or Open Image Denoise.

| | |
|---|---|
| ![Glass and a coated material, in MoonRay and in MoonLightIPR](docs/images/moonlightipr-dwa_glass_coat.jpg) | ![Smart Render's noise reading during a render](docs/images/smart-render-noise.png) |
| **MoonLightIPR**: MoonRay (left), MoonLightIPR (right) | **Smart Render**: the noise falling, and where it will stop |
| <img alt="A MoonRay preview stopped part way, kept and denoised" src="https://github.com/user-attachments/assets/e06a1fc0-231d-4eac-8468-669d6f3e0ec3" /> | ![Draft with a region rendered among the lines](docs/images/preview-draft-region.png) |
| **Safe Denoising**: stopped part way, kept and denoised | **Draft mode**: a region rendered among the outlines |
| ![The material graph editor with a MoonRay material](docs/images/graph-editor.png) | ![Modo's Fur material in MoonRay](docs/images/fur-extras.jpg) |
| **The graph editor**, with a MoonRay material | **Modo's Fur material** rendered by MoonRay |
| ![The compositor](docs/images/compositor-editor.png) | ![Modern Hall, imported from MoonRay's scene files](docs/images/rdl-modern_hall.jpg) |
| **The compositor**: the beauty graded, vignetted and sharpened | **An imported MoonRay scene**: its own render (left), after the trip through Modo (right). Modern Hall by NewSee2l035, CC BY |

## New in 0.6.5.3

**Coming from 0.6.5.2, install the new kit alone:** the runtime and the content are the same, and there is nothing to compile. Coming from an older version, install the new kit and runtime together. From 0.6.5 or 0.6.5.1 your graphics driver prepares Rhea's light and MoonLightIPR by itself, about a minute for each the first time you use it; from an older one, choose **Compile XPU2 Shaders** once (MoonRay > XPU2).

- **Scenes keep their environment where Octane or Cycles is installed too:** the kit could read the other renderer's settings in place of its own, in any scene you made or opened after the first, even the same one closed and opened again. Scenes came out black, clouds solid and subdivided spheres flat-sided. They render right again as soon as you open them. If you changed a Render Setting while this happened and saved the scene, look at these six, which may have stayed at an odd value (the kit's own in brackets): *Material Samples* 16 (2), MoonLightIPR's *Render Samples* 1 (300), the volumes' *Quality* 1 (0.5), *Pixel Filter Width* 0.1 (3), *Geometry Resolution Limit* 1 (1024) and *Subdivision Level* 1 (3). Scenes you packaged for a render or exported meanwhile have to be written again.
- **Pictures with an alpha channel look as they do in Modo:** an EXR environment with odd values in its alpha came out black. Where the alpha hides nothing, the environment is now used at its full size, so the background is sharper too. On materials, see-through parts of EXR textures were too bright, those of PNG and TGA ones too dark, and leaves and decals had a dark rim. MoonLightIPR left the alpha of EXR textures out, and took the colour of an *Image* node that was set to one channel or to the alpha. Pictures with see-through parts are converted once more as you open a scene, all others stay as they are.
- **Read a diagnostic image where you point:** with one of *Diagnostics*' images in the preview window, the mouse becomes a crosshair, and a note beside it says what is there: the noise and the samples, how much of the light a lamp or a bounce gives, or what a limit cuts off.

  ![Two diagnostic images of a coffee maker in the preview window, each with a crosshair and a note beside it: "Noise 16, 19 samples a pixel" in the noise, and "Left Light: 79 % of the light that falls here" in the light of a lamp.](docs/images/diagnostics-note.jpg)
  <p align="right"><i>The noise, and the light of one lamp, where the mouse points</i></p>

## New in 0.6.5.2

Install the new kit and runtime together. Coming from 0.6.5 or 0.6.5.1 there is nothing to compile: your graphics driver prepares Rhea's light and MoonLightIPR by itself, about a minute for each the first time you use it. Coming from an older version, choose **Compile XPU2 Shaders** once (MoonRay > XPU2).

#### Diagnostics

- **Diagnostics shows where a picture's light comes from, and what holds it back:** it has two panes now. *Samples & Bounces* lists each bounce limit beside the kit's default. *Scene* has the geometry with its heaviest objects, the lights, and the fog, clouds and VDB files. What spoils a picture stands in red, such as *Presence* at 0, which makes clouds solid. *Measure Light* tells the rest with two or three small renders, about a second each: how much of the light each kind of bounce and each lamp gives, and how much a limit cuts off, with the setting that brings it back. For renders by XPU2 and MoonRay.
- **See it in the picture:** *Diagnostics* has small pictures of where the noise is, where bounces bring light, where a limit cuts it off, and where each light falls. Click one and it fills the preview window, in the render's own place; click it again and the render is back. They are temporary: none is saved, and none is made while *Diagnostics* is closed.

  ![The preview window with the Diagnostics at its right. Under Lights stand three small pictures with their shares, and the one that is clicked fills the window: a coffee maker in shades of blue, brightest where the light from the left falls.](docs/images/diagnostics-light.jpg)
  <p align="right"><i>Where the light from the left falls, and how much each of the three gives</i></p>

- **Set what you want, then render once:** each recommendation has a *Set* button in place of *Try It*, and *Set All* marks them all. Nothing changes in your scene until *Re-render with Recommended* puts it all in, in one step, and renders. *Revert Changes* puts those settings back as they were; what you changed by hand meanwhile stays.

  ![The top of the Diagnostics twice. Before: a recommendation framed in orange, its Set button lit, and Re-render with Recommended ready to press. After: what the new render took and how clean it is, beside the first.](docs/images/diagnostics-set.png)
  <p align="right"><i>Set, and what came of it after the re-render</i></p>

#### Faster

- **Heavy scenes open sooner:** in scenes that render *Modo evaluated geometry*, Modo had to prepare the whole scene a second time only to list its surfaces. The kit lists them itself now, and lays the meshes down for the renderer on several processor cores. The first time you open Sponza with its textures already converted, the first preview comes 16 seconds after you press RT, where it took 27. With RT on, a mesh you edit there shows after one to three seconds, where it took four.
- **Textures are converted in half the time:** before its first render, each image is converted once. Normal, roughness and other maps of 8 bits were stored with 32 bits a channel; now they keep their 8, as colour images do already. Sponza's 92 images take 56 seconds where they took 108, and 2.5 GB on disk in place of 5.5. Bump and displacement maps are stored as before, and images converted by an earlier version are used as they are. The switch is *8-bit textures kept 8-bit*, under *MoonRay Source Overrides* in the preferences.
- **Rhea follows the camera faster, most of all among many lamps:** a step of a drag through Sponza, a hall with 21 lamps and 3.3 million faces, takes 128 ms where it took 157, and one round the AC Cobra 48 where it took 52 (an RTX 3090 with a six-core processor of 2013). Rhea's light cache fills sooner too: all of that view of Sponza in 27 seconds after a drag, where it took 77. After the update your graphics driver prepares Rhea's light once more, for about a minute.
- **XPU2 RT clears up sooner where there are several lamps:** the same cleanness in two fifths of the time in Sponza, and in two thirds of it around a coffee maker lit by three. Finished renders ask the lamps for as much as before.
- **A scene opened again shows its first preview sooner:** the kit keeps its reading of a scene's geometry, but a scene not saved since the kit's render settings became channels was read anew at every opening. Sponza's first picture comes after 7 seconds where it took 12.
- **Editing a heavy mesh no longer fills the memory:** the kit held on to every earlier version of it until Modo was closed. With RT on, 14 edits of a mesh of 250,000 polygons took 650 MB; now they take 80, and it stays there. An earlier version goes as soon as nothing uses it, and so does a scene you have closed.

#### What renders

- **Light passes through textures on Dissolve:** a planet under its clouds and air was black. With a texture on *Dissolve* (a cloud picture, a gradient at a planet's rim), what lies behind the see-through parts was shown, but no light reached it. Light now passes wherever a texture on *Dissolve* takes a surface away, in every engine, in previews and in final renders. *Automatic Presence Shadows* (Preferences > MoonRay > Renderer) had looked for *Stencil* textures and a plain *Dissolve Amount* alone; it now sees these too, as well as the Presence of a MoonRay material and every material stacked in the Shader Tree.

  ![A planet with clouds and air: black before, its lands and clouds in sunlight now](docs/images/dissolve-light.jpg)
  <p align="right"><i>Clouds by a picture on Dissolve, air by a gradient on Dissolve: 0.6.5.1 and now. XPU2.</i></p>

- **See-through gradients in MoonLightIPR:** it showed such air solid. A gradient on *Dissolve* that goes by the angle you look from (*Incidence Angle* and the other sampled inputs), or by distance or slope, is now followed there too, and so is a picture on *Dissolve* laid on by *Triplanar*.
- **Render and Visible as in Modo's own renderer:** the item list's *Render* and *Visible* settings now mean what they do in Modo's own renderer, for objects and lights alike. A Group set to *Render: No* hides what is in it, where the kit had rendered it all the same. An object under a parent set to *Render: No* still renders, as in Modo; *Visible: No (Hide Children)* on the parent is what hides it.
- **Hidden polygons stay hidden:** in scenes that render *Modo evaluated geometry*, polygons you hide stay out of the picture, as in Modo's own renderer, and a running preview follows *Hide Unselected* in the item list, *Render Hide Selected* and *Render Unhide* as well.
- **No flat sides from a wide target angle:** *Estimate subdivision density from angle* (an object's MoonRay tab) could leave a subdivided object with the flat sides of its cage, where its *Target face angle* was as wide as the bend between them. It now always cuts each side at least once.

#### The kit and its messages

- **The kit checks its own install:** an update cannot write over a file that is still in use, and what stays behind is of the version before, which can spoil renders in ways that are hard to trace. After each update the kit now compares its files with the release's own list, by itself and beside your work, and says in *Notices* which are old or missing and what to do. *Report a Problem* says the result too.
- **Check the kit's files yourself, and clear out old ones:** *Installed Files*, a new section on the MoonRay page of Modo's Preferences (*System > Preferences*), says what the last check found, and *Check Installed Files...* goes through all of them while you wait (it is in the About window too). It names each file that is stale or missing, and those an older version left behind: an update takes nothing away, and Modo loads every form and command it still finds in the kit's folder. *Remove Leftovers...* moves those to the Recycle Bin. A file the kit does not know may be your own, and is left alone.

  ![The Check Installed Files window: six files left over from an older version, and one that may be the artist's own](docs/images/check-installed-files.png)
  <p align="right"><i>What an older version left behind, and a script of the artist's own.</i></p>

- **Notices say why clouds turn solid, and why a subdivided object keeps flat sides:** *Presence* at 0 (*Render Settings > Bounces*) makes every see-through surface solid, and *Limit Geometry Resolution* with its limit at 1 leaves subdivision surfaces uncut, whatever their level. Each is now named in *Notices*, with what it holds back.
- **Notices say when an import left your environment out:** *Light it only as the RDL scene is lit*, on by default in the MoonRay import, turns Modo's environment off for the whole scene, so that it looks as it did where it came from. That was said once, in the import's own report, and an environment added later stayed out of the picture without a word. *Notices* now says so for as long as it holds, and where to turn it on again (*Use Modo Environments*, in Render Settings > Lighting).
- **The MoonRay import says which Render Settings it changes:** an imported scene brings its own, and they hold for the whole Modo scene, objects you add later included. Its report now lists each one with the value it had before.
- **Report a Problem lists the Render Settings you changed**, each with the kit's own value beside it.
- **Modo no longer closes over a scene it cannot evaluate:** it closed by itself when a preview read a scene whose Alembic curves had lost their file, as after a move to another computer. The kit now names the item and the missing file instead. With RT on, the preview comes back by itself once you delete the item, or at your next edit after the file is back. (After any scene it could not read, RT stayed on but followed nothing until you switched it off and on.)
- **No false notice about lights:** *Notices* said that no lights were visible in a scene lit by MoonRay's own lights or by a Dome Light.

## New in 0.6.5.1

Install the new kit and runtime together. XPU2's graphics card programs are the same as 0.6.5's: if you compiled them for 0.6.5 there is nothing to compile. Coming from an older version, choose **Compile XPU2 Shaders** once (MoonRay > XPU2).

- **Black squares, blotches and grain in the dark parts of XPU2 renders:** 0.6.5 still left them in some pictures taken through a dwVintageCamera with haze or dust, above all with a high *Halt at Noise*. The lens's haze lays a faint glow over the whole picture, and XPU2 took dark places that had caught little but the glow for finished; the denoiser then kept the marks as if they were part of the scene. XPU2 now measures the noise of dark places as it does that of bright ones and stops when both are equally clean, so such a render takes longer: about a quarter longer in the scene this was found in. The graphics card and the processor, rendering together, now judge the picture by all of their samples. There is nothing to compile.
- **Grain on black things after the OptiX denoiser:** in pictures XPU2 or MoonRay took through a dwVintageCamera it left faint grain and squares there: the haze made the surface colours the denoiser goes by noisy, and it printed that noise into the picture. They are now cleaned first, where they are noisy (*Denoiser cleans its guides first* in Preferences, on by default). Fine textures stay as they were.

## New in 0.6.5

Install the new kit and runtime together. XPU2's graphics card programs changed: choose **Compile XPU2 Shaders** once after updating (MoonRay > XPU2), whichever version you come from. Rhea's look and MoonLightIPR's view through a dwVintageCamera compile small programs of their own by themselves the first time you use them, in half a minute to a minute.

#### Vintage lenses and film

- **dwVintageCamera:** a camera of twenty vintage prime lenses traced through their glass (MoonRay > Add MoonRay Item > Cameras > dwVintageCamera): the Helios-44-2 58.6 mm f/2, Cooke Triplet V 35 mm, Tessar 50 mm, Sonnar 85 mm, Dagor 32 mm, Petzval Portrait 100 mm, Topogon 24 mm, Heliar 75 mm, Lowenthal Telephoto 135 mm, a 35 mm retrofocus, Japanese and German designs from 28 to 105 mm, and two triplets for a twin-lens reflex, each with its own focal length, widest aperture, iris blades and falloff. The US TLR Triplet 85 mm f/3.5 is fitted by eye to photographs taken through a Ciro-Flex's lens; the 120 mm f/3.5 is an imagined longer one, for a tighter view. Both focus from 0.91 m (three feet): for a 6 × 6 frame, set the film width to 56 mm and render a square picture. Set the aperture, from f/1.4 to f/16, and the focus from the film, or click what is to be sharp with the preview window's Focus tool; add haze and dust on the glass, up to four front filters (tinted, diffusing or thick glass, with their rings and mounts) and a lens hood; correct the vignetting; and trace red, green and blue apart for colour fringes.
- **dwVintageFilter:** a display filter (MoonRay > Add MoonRay Item > Display Filters) that develops the picture as film: Warm negative, Silver monochrome, Portra 400, Ektar 100 or Gold 200, with grain (locked, per frame or evolving) and halation.
- **The lens and the film in every preview:** XPU2, MoonLightIPR and MoonRay all trace the glass and show the same picture, so what you set on the lens shows in the preview at once. All three show the film as well, with RT on and while you drag: choose it in the preview's buffer list, and going between the film and the Beauty starts nothing again. To move around through this camera, MoonLightIPR is the quickest, at about 11 pictures a second in a heavy still life with an RTX 3090. Rhea draws from a single point and cannot look through the glass, so XPU2 draws those moves itself, there at one or two pictures a second. While you move, in XPU2 and MoonLightIPR, the colour fringes rest, so that the quick picture has its true colours instead of red, green and blue grain; they are back when you let go. At rest, XPU2's RT has less coloured grain on even surfaces seen through such a lens. As with a real lens, whose glass moves away from the film to focus close, the picture is a little tighter than Modo's viewport: through the 85 mm triplet by 5% focused at 4 m, 10% at 2 m and 22% at 1 m.
- **Presets for the vintage camera and filter:** a Preset popup now heads the settings of dwVintageCamera and dwVintageFilter, so that you can start from a look. The camera has thirteen, each a lens set up for what it is good at: Swirly Portrait, Classic Portrait, Victorian Portrait, Available Light, Everyday Fifty, Street, Landscape, Aerial Survey, Long Lens, Folding Camera, Twin-Lens Reflex (on 6 × 6 film: render a square picture), Super 35 Cinema and Attic Find (hazy, dusty glass). The filter has two popups. Its Front filter has thirteen glasses to put in front of the lens, among them diffusion, mist, warming and cooling glass, yellow, orange and red for black and white film, and a step-down ring. Its Film has ten looks, among them Soft Portrait (Portra 400), Vivid Landscape (Ektar 100), Neon Night, Super 8 Home Movie, Reportage and 16 mm Newsreel. Choosing one sets the lens, glass or film at once, as one undo, and leaves what belongs to the shot alone: the focus, the hood, which filters are on the lens, the film input and how the grain moves. Change any setting after, and the popup shows Custom.

  ![The thirteen presets of dwVintageCamera, each with its lens's name and f-number, over the same garden](docs/images/vintage-lens-presets.jpg)
  <p align="right"><i>dwVintageCamera's thirteen presets, the same flower through each</i></p>

  ![The thirteen Front filter presets of dwVintageFilter, over the same garden](docs/images/vintage-front-filters.jpg)
  <p align="right"><i>dwVintageFilter's glasses for the front of the lens</i></p>

  ![The ten Film presets of dwVintageFilter, over the same garden](docs/images/vintage-films.jpg)
  <p align="right"><i>dwVintageFilter's ten films</i></p>

- **Lock film gate on dwVintageCamera:** the render can now take the shape of the camera's film. In the camera's *Film gate* section, set the film's width and height in millimeters and turn on *Lock film gate*. The picture keeps the width you render at, and its height follows the film: 1920 wide on 36 x 24 mm film is 1920 x 1280, and 6 x 6 film (56 x 56 mm) gives a square. The preview, renders, animations and exports all follow, and so does the frame in Modo's viewport. The lens presets set the film's height too, so with the lock on *Twin-Lens Reflex* makes the picture square at once.

  ![The same flower through one lens from one place, on 36 x 24, 52.5 x 23 and 56 x 56 mm film: each picture has its film's shape](docs/images/film-gate-shapes.jpg)
  <p align="right"><i>Lock film gate: one lens from one place, on three shapes of film</i></p>

- **A film over the denoised picture has its own entry:** with a denoiser chosen in Render Settings, each display filter made from the Beauty is in the preview's buffer list twice. *dwVintageFilter* is the film as rendered, noise and all; *dwVintageFilter + Denoise* is the same film over the denoised picture, with the render's noise gone and the film's own grain kept. Switch between them at any time, in MoonRay, XPU2 and MoonLightIPR; the compositor offers both as inputs. While a picture renders you see the film as rendered, and the denoised one takes its place when the denoiser is done; with RT on in MoonRay XPU, that is once the picture is at rest. With RT on in XPU2 both entries show the same picture, as XPU2's is a clean one already. In 0.6.4.2 the one entry changed from the first to the second by itself. If a compositor graph of yours takes a filter and you want it over the denoised picture, as it was there, choose the *+ Denoise* one as its input.
- **A film is shown as the print it is:** a film stock has a contrast, a highlight roll-off and colors of its own, and with ACES on top it came out too dark and flat. A dwVintageFilter's picture is now shown in plain sRGB whatever view you choose, and saved so by Save Image and Export AOVs, while the beauty and every other buffer keep your view. The foot of the preview window then says *sRGB (film)*. With the stock on Bypass the filter is glass alone, and follows your view like the rest. In the compositor, a film you wire in is first taken back through your view, so it looks the same in the Composite as by itself, and adds, blurs and glows as light does beside the other buffers. An OpenEXR holds the film's own numbers: in another program, look at that layer in plain sRGB.
- **Film changes show at once, and while you drag:** with RT on in XPU2 or MoonLightIPR, choose another film stock, or change its exposure, grain or halation, and you see it in a few hundredths of a second, made from the picture you already have. Nothing is read or rendered again. Drag a value and the picture follows. The filter's glass in front of a dwVintageCamera's lens is part of the render, so a change of that still renders. An edit of any other display filter, or of a light filter, no longer has the whole scene read again; with a car in it, that held Modo for more than a second.

#### History and Diagnostics

- **History: compare your renders side by side:** press **History** above the picture and a row opens under it. Every render you finish is kept there with its settings, its time, its samples and how noisy it is. Click one to look at it. Right-click it for *Set as A* or *Set as B*: the two stand in the **Compare** section at the right of the row, with **Split** and **Difference** above them. If you choose neither, A is the render before and B is the newest. Drag the line of Split across the picture, or take it by either end to turn it, and hold Shift for steps of 15 degrees. The keys A and B show each render alone, with the pointer over the picture. **Diagnostics** lists beside the picture what differs: the settings, which render was quicker and which is cleaner. *Use A's Settings* and *Use B's Settings* put that render's settings back into your scene, and Undo takes them out again. The last ten renders of a scene are kept until you close it, and *Remove Others* lets go of all but A and B. Their pictures are temporary files: *Temporary images* in Preview Preferences shows where they are and how much room they take, and *Erase Images* beside it deletes them all, with whatever a Modo that crashed left there. RT and Rhea add nothing by themselves: *Keep Picture* puts what you see now in the History, also a render you stopped. MoonRay XPU, Vector, Scalar and LS and XPU2 say how noisy a render is in the unit of Target Error, so a lower number is cleaner; MoonLightIPR says its time and samples.

  ![Two renders of a bedroom in the preview window: a noisy one left of a slanted line, a clean one right of it, and the History row below](docs/images/history-split.jpg)
  <p align="right"><i>Two renders from the History: 5 samples a pixel left of the line, 18 and a denoiser right of it. Bedroom by SlykDrako, CC0</i></p>

- **What to set for a clean picture:** *Diagnostics*, in the History, also recommends settings for the render you are looking at, worked out from how noisy each part of it is. Say first whether a denoiser will clean the picture up, with *No Denoiser* or *Denoised*: with one, about a quarter of the samples will do. Each recommendation names the settings, says why, and what time and noise to expect. *Try It* puts it into your scene and renders it, and then shows what came of it beside the render before. Undo takes it out again. Under the list, a small map of each render shows where it is noisy: grey is clean, and the brighter the amber, the noisier. Hold the pointer over a map for the numbers. Renders by XPU2 and by MoonRay XPU, Vector and Scalar have recommendations; those by MoonRay LS and MoonLightIPR have none.

  ![The preview window with Diagnostics open: what is recommended, the readings of both renders and a small map of the noise in each](docs/images/history-diagnostics.jpg)
  <p align="right"><i>Diagnostics for the same two renders</i></p>

#### Realtime and the preview window

- **Quicker drags in Rhea, and quicker XPU2 renders:** in Rhea's Live materials you see up to twice as many pictures while you drag: on a car scene with an RTX 3090, 11 to 14 a second where there were 6 to 7, and closer behind your hand. XPU2's own renders of two car scenes take a sixth to a quarter less time. The pictures are the same. XPU2 now works out the layers of a Modo material that are one colour all over as the scene loads, not again at every ray, and the more plain layers your materials have, the more it saves.
- **XPU2 RT shows the whole view at once:** where Rhea does not draw it (with motion blur on, through a dwVintageCamera, or with XPU2 chosen as XPU2 RT's engine), RT now begins with the whole view, coarse for a moment, and sharpens from there, when you switch it on and after each edit. It used to fill in from a few small squares: in the same test scene all of the view is there after 0.14 seconds, where a third of it was after 0.6.

  ![A bedroom in the preview, 2 and 4.4 seconds after an edit: a few small squares of it before, the whole room now](docs/images/xpu2-rt-start.jpg)
  <p align="right"><i>XPU2 RT after an edit, at the same moments, on a room of 1.5 million polygons with an RTX 3090</i></p>

- **Quicker XPU2 previews at large sizes:** making the pictures you watch held the graphics card up, more so the larger the preview. In a simple test scene at 1920 x 1080 with an RTX 3090, RT without Rhea now comes to rest in 9.6 seconds instead of 13.2, with a film shown it takes a quarter less time too, and a render whose picture you watch a tenth less. The finished pictures are the same.
- **Material edits show at once, and while you drag:** with RT on, an edit of a material now reads and sends that material alone, not every material in the scene. On a car scene in XPU2 Rhea, a new color shows after about 0.6 seconds where it took more than five, and Rhea keeps its light cache. Drag a color or a slider, a layer's opacity among them, and you see it change as you go, about four pictures a second there; before, nothing showed until you let go. Switching a texture layer on or off no longer makes Modo wait either. What the material throws on its surroundings follows when you release the mouse. MoonLightIPR shows a dragged color or slider as well, with *Follow drags* on (Preview Preferences). An edit that changes how a material is built, such as a layer switched on or a node connected, still loads the scene again.
- **Your view stays as it is with RT on:** opening the History, or a line of the status coming and going, no longer renders the picture again. With *Fit to window*, RT takes the new size of the view the next time you move the camera or an object. That and a resize of the preview window no longer load the scene again in XPU2 and MoonRay XPU, which took seconds in a heavy scene.
- **Move the camera and pick objects in Draft too:** with *Camera Navigation in RT and Draft* on, in the preview window's Options, drag with Alt in the outlines to move the camera, as with RT on: Alt turns it, Alt+Shift pans, Alt+Ctrl dollies. A left click selects the object under the pointer, in Draft and in RT, and now highlights the material you clicked as well, in the item list and the Shader Tree. Shift-click adds both to what is selected, and Ctrl-click takes them out.
- **Rhea says when its light cache is warming:** from the moment RT comes on in XPU2 Rhea, or a light changes, the status under the picture reads *Warming light cache* until XPU2 has finished its first whole picture. From then on it says how much of the view Rhea knows, as before.
- **Notices keep up with your edits:** a notice about a camera, a light or a MoonRay item goes as soon as you put its cause right; some stayed until the whole scene was read again. And when a picture is dark because a dwVintageCamera is stopped down with *Physical exposure* on (f/16 lets in 1/64 of the light of f/2), the notices now say so, and what to change.

#### Motion blur

- **Motion blur follows the way a part really takes:** in XPU2 and MoonLightIPR, a fast propeller, a rolling wheel or something flying along a curve now blurs along its own path while the shutter is open. It was worked out from two moments alone, when the shutter opens and when it closes. A propeller three quarters of a turn on was blurred a quarter of a turn the wrong way, one a whole turn on stood still, and a fast-rolling wheel left its axle. The kit now looks up the moments in between in Modo, for the parts that need it: as many as the camera's *Rotation Motion Keys* (MoonRay tab, 16), and more by itself where a part turns further. MoonRay and MoonRay XPU still go by the two moments.

  ![A propeller, a rolling wheel and a ball thrown in an arc: at the frame, blurred as before, and blurred as now](docs/images/motion-blur-paths.jpg)
  <p align="right"><i>Before, the propeller blurred the wrong way round, the ball's path bent down and the wheel sank through the floor</i></p>

- **Turning parts are lit as they turn in XPU2:** a propeller or a flat blade was lit all the way round as it stood when the shutter opened, too bright on one side and too dark on the other. MoonRay always had it right.
- **XPU2's Motion vectors have their full length:** with the camera's *Rotation Motion Blur* on, as it is by default, those of moving objects came out about fifteen times too short, so motion blur added in a compositor hardly showed.

#### The MoonShine graph editor and the Compositor

- **A cleaner look for the MoonShine graph editor and the Compositor:** both windows now have the same dark panels, with light text that is easy to read. A value you have changed shows in blue, and one that a wire gives is grey, with its name in the wire's color. What is selected or switched on is amber. Each node in the lists has a dot in the color of its wires, the grid stays crisp however far you zoom, and the Compositor's *Add* menu is in groups. The ramp window, the color picker, the menus and the questions match.

  ![The MoonShine graph editor, before and after](docs/images/moonshine-look.png)

  ![The Compositor, before and after](docs/images/compositor-look.png)
  <p align="right"><i>The MoonShine graph editor and the Compositor, before and after</i></p>

- **Drag images into the MoonShine graph:** drag image files from Explorer straight into the MoonShine Graph Editor, docked or in its own window. Let them go on empty canvas to add them, on an image node to replace its image, or on an input to connect them; what would take the image lights up as you hold it there. A color is read as color and a roughness as data, a normal map comes in through a Normal Map node, and the tiles of a UDIM set become one node. Your files stay where they are, and Ctrl+Z takes the images off again.
- **The Compositor keeps up with you:** change a value in the compositor graph and the picture follows at once; drag a value and the picture moves with it, in the preview and in the small viewer beside the graph. Each edit used to go through files on your disk, and with RT on the whole scene was read again for it, though a compositor graph changes nothing in a render: on a 1920 × 1080 picture of a car that was two to three seconds an edit, and Modo stood still for up to one of them. It now takes about a fifth of a second, and Modo is not held up. Ctrl+Z in the graph is as quick. The finished picture is the same as before.
- **Drag the Compositor's settings, as in MoonShine:** drag left or right on any number of a node to change it, with Ctrl held for finer steps and Shift for coarser ones, and the picture follows. Its sliders move the picture while you drag them, not only when you let go. A colour now has a swatch beside its numbers: click it for the colour picker, or Shift-drag it to make the colour brighter or darker; the colour shown on a Colour node in the graph does the same. However long a drag is, one Ctrl+Z takes it back, also right after it.

#### Scenes

- **A scene that is one huge mesh loads sooner:** a very large mesh is now read by all of your processor's cores, not by one. A spaceship of 3.6 million polygons in a single mesh is read from Modo in about 23 seconds where it took 44, and in 3 seconds instead of 19 after you edit it, on a 12-thread processor. Scenes made of many meshes were read that way already and load as before.
- **Fit to Camera brings the curtain to your camera:** press it on a dwRainVolume, dwFogVolume or dwIceCloud and the curtain comes in front of the render camera, turned to face it and filling its frame, wherever it stood. Your camera stays as you set it. The button used to ask you to turn the camera when the curtain was behind it or edge-on. The curtain keeps its depth and its distance from the camera, and moves farther away only where the camera would be inside it.

#### Fixed in renders

- **Save Checkpoints works again:** with it on, in Render Settings, a render to a file stopped at once with an error in any scene that has a mesh. A render cut short, by a crash or by *Stop*, now goes on from its last checkpoint when you render the same scene to the same file, also after you have opened the scene again. If the scene has changed since then, the message says what changed (the camera, the materials, the samples). A finished render removes its `.recovery` folder, so you can edit the scene and render to the same file again.
- **Continue ends as the whole render would have:** with a display filter in the scene, XPU2 began again from the start when you pressed Continue, and MoonRay's finished picture came out a little too dark, after Continue and after an interrupted final render was resumed. Continue also began again if the preview window had changed size since, even by a pixel or two.
- **Black squares in the dark parts of an XPU2 render:** where light reaches a pixel only now and then, XPU2 could take a small square of the picture for finished before any light had been found in it, and the denoiser kept the square as if it were detail. XPU2 now looks at the squares around it before it stops, and goes on where they are still finding light.
- **XPU2 stops where a picture is clean:** it took the edge of an object or a smooth gradient for noise, and went on there with as many samples as it was allowed, though nothing more could come of it. A render told to stop at a noise (*Halt at Noise*, with samples to spare) is done far sooner: two test scenes took 6 and 8 seconds, where XPU2 was still at work after 45. A render held to its samples looks as it did.
- **Lights seen through a lens stay in place:** in MoonRay XPU and MoonRay Vector, an area light the camera sees now stands in its place through depth of field, a dwVintageCamera, an orthographic or a stereo camera. MoonRay looks for such a light from the middle of the camera, so it stood a little to one side, and an orthographic camera could miss it altogether. A light in front of a partly see-through surface no longer shows at half its brightness, and one behind such a surface is seen through it, in XPU2 as well. MoonRay Scalar always had this right. If you want MoonRay's own way back, switch off *Lights seen through a lens stay in place* in the MoonRay Source Overrides (Preferences, MoonRay).
- **First UV map finds the map the polygons use:** an image in a MoonShine graph whose UV map is left at *First UV map* renders without naming one. If the mesh's first UV map by name was empty (a mesh often has an unused *Texture* map beside its real one) or covered only part of the mesh, the render stopped with *Missing UV values for*, or the image showed as one flat color: a picture for the anisotropy of a DwaMetalMaterial, for example. The image now takes the UV map that covers the material's polygons, the first by name if several do, and the metal's brushing follows the same map. Polygons without any UVs render with a notice that names the mesh.
- **Composites of a display filter are saved:** a compositor graph that takes a display filter's picture, such as a film or a Toon filter's lines, now has its composite written beside a render saved to a file or an animation's frames. It was left out before, with a note that the render had no such buffer. In the preview, a Composite that takes a filter over the denoised picture is now made from that, and no longer keeps the noisy one.
- **Render Animation with MoonLightIPR follows each camera's resolution:** a camera with a wider resolution of its own than the Render item's gave smaller frames.
- **No files left in Windows' temporary folder:** a render with a display filter left one behind each time. What earlier versions left there is cleared when you open the preview.

#### Fixed in the preview

- **Posed and deformed meshes follow with RT on:** a mesh now follows whatever gives it its shape. Turn a joint of a rigged character, move a Bend or a falloff, or move an object that another is merged with, and the preview shows the new shape. Until now the mesh kept its old one, even after RT was stopped and started, until you switched its *Render* setting. Only the meshes concerned are read again: a rigged dragon shows its new pose in XPU2 about a second and a half after you let go. During a drag you see its first step, and the rest when you let go.
- **An object you move stays where you put it:** in MoonLightIPR with *Follow drags* on, an object you had dragged went back to where the drag began as soon as you edited a material or a light. In scenes whose materials are masked to an item, a group or a selection set, that happened in every engine, after any move followed by an edit of a material.
- **A busy hard disk no longer holds up your edits:** while Windows was scanning, defragmenting or copying files, Modo could stand still for ten seconds at each edit with RT on, because the kit looked up every texture file of the scene again each time. It now keeps what it found, and still notices by itself when you save a texture anew from another program.
- **A changed exposure shows at once:** Modo read the whole scene again each time, and stood still for a second or more with a car in it.
- **A Smoothing Angle changed with RT on shows:** the objects kept their old smoothing until something else had the scene read again.
- **Material values show as you drag them in MoonRay's own realtime:** with RT on in MoonRay XPU, Vector or Scalar, every step had MoonRay load the whole scene again, so nothing was seen until you let go, and the preview could end with *Persistent MoonRay exited (0xC0000409)*.
- **Drags that Rhea does not draw show the whole view:** with motion blur on, through a dwVintageCamera, or with XPU2 chosen as XPU2 RT's engine, you see all of it as you move, coarse at first and finer as soon as you pause. In a heavy scene the view stood still until you let go.
- **Rhea begins in the style you chose:** it always began in Live materials, and changed to yours only at your first edit.
- **Photo scans worn as luminosity drag smoothly in Rhea:** a scene whose surfaces give off all their light themselves is now drawn by the graphics card during a drag. The processor drew it, at about three pictures a second.
- **The buffer and the exposure you choose stay as you drag:** with RT on, the ones before them came back at the first move. Export AOVs in MoonLightIPR no longer gives the denoised beauty in place of the raw one, or the other way round. A display filter's picture larger than about 5.6 megapixels is shown, and no longer dropped.
- **Another camera in the preview's list shows at once:** with RT on in XPU2 or MoonRay XPU, the old view stayed if nothing had been edited since the last picture.
- **Every buffer shows in MoonRay XPU's realtime:** choosing any but the Beauty (Normal, Depth, a display filter, the Composite) stopped the preview with *Unknown preview buffer*. Each now shows and follows your scene.
- **Camera moves with a display filter in the scene:** XPU2 no longer prepares the whole scene again each time you move the camera with RT on.
- **Display filters show no dark squares while they render:** in MoonRay XPU and MoonRay Vector, the filter was laid over parts of the picture whose light had not come back from the graphics card yet. It is now laid over at the end of each pass, once all the light is in, and the render takes no longer. Finished pictures and files were always right. The switch is *Display filters wait for the light* in Preferences > MoonRay Source Overrides, on by default.
- **Display filters in MoonLightIPR no longer make Modo stall:** each picture went to the filter and back through files on your disk, and on a hard disk Modo stood still for up to two seconds at a time, worst in a large preview. The pictures now stay in memory. If the program that makes the filters ever stops answering, it is started again, and after three tries the beauty is shown with a notice.
- **Draft with a denoiser chosen:** Draft no longer says *Cannot denoise cached beauty: 'denoise_albedo'*. Its outlines are not denoised. A denoiser chosen after a render that was made without one now says that the picture has to be rendered again for it.
- **Open Preview always brings the preview back:** if another view had taken its place in the MoonRay Preview window, for example through *Use Graph Editor in Current Viewport*, Modo kept the window that way, and most of the MoonRay menu only said *Failed*.
- **The preview says when XPU2 is not used:** where the kit's own files do not belong together (one was replaced without the other), it rendered with MoonRay XPU and said nothing. It now says so, why, and what to do.

#### Fixed for cameras and Undo

- **An animated camera keeps its animation:** when you move it in the preview window, the move is now a key at the current time, as it is in a viewport. It used to hide all the camera's keys, so that the camera stood still through the whole animation. *Fit to Camera* now does the same for a curtain whose place or size is animated.
- **One Undo for a whole drag:** one *Undo* takes back a whole drag of the camera in the preview window, with RT on and in Draft. It took back a small piece of the drag at a time, and a long drag filled Modo's list of undos.
- **One Undo for a camera's settings:** one *Undo* takes back a change to a camera's focal length, f-stop or focus distance, also one made with the preview window's Focus tool, and brings back a camera you deleted. The kit left an empty step after each of them, so Undo had to be pressed twice. (A MoonRay camera that uses the Modo camera's lens still takes two, because the setting is changed in both places.)
- **MoonRay items can have an animated scale:** the kit puts the scale of a box, a fog or a curtain into its size as soon as you let go, and wrote over the keys as it did so, which left the item standing still. A scale with keys is now left as it is, and is rendered. After an *Undo* of a scale, *Redo* works again.
- **The Focus tool sets the distance your camera uses:** on a MoonRay camera with a lens of its own (*Use the Modo camera's lens* off), it set Modo's Focus Distance, which that camera does not read, and the picture stayed as it was.

#### Fixed in exported scenes

- **Scenes with more than one Cryptomatte export:** Convert LXO to RDL, Package for Render and Rhizome stopped with *Multiple Cryptomatte categories require a matching category-enabled runtime*, though MoonRay writes several in one render. The scenes they write also keep a Gaussian, Triangle or Blackman-Harris pixel filter, which came out as Cubic B-spline, and read a tiled bump image as finely as your preview does.
- **RDLA + RDLB reads back in MoonRay:** with *Load geometry as binary* switched off, Convert LXO to RDL wrote a scene MoonRay could not read when a part's name had quotes in it, or the scene had Render Booleans.

## New in 0.6.4.2

Install the new kit and runtime together. XPU2's graphics card programs are the same as 0.6.4's and 0.6.4.1's: no need to compile XPU2 Shaders again. Rhea's new look has one small program of its own, which compiles by itself the first time Rhea runs, in about half a minute; until then the processor draws in its place.

#### XPU2 and graphics card errors

- **XPU2 no longer stops with CUDA error 719 when little RAM is free:** XPU2 keeps a limit on its own memory, so that it cannot fill the computer's RAM. Windows counts what a graphics card holds for a program as that program's memory, so the limit also kept NVIDIA's driver from the memory XPU2's programs need on the card, however much the card had free. With 16 GB of 64 free as XPU2 started, every scene on a tester's RTX 4090 ended in error 719 and went to MoonRay XPU, whatever the driver; an RTX 3090 does the same with that limit, there with OptiX error 7900. It has been so since 0.5. The limit is on RAM alone now. XPU2 also asks for that memory before it draws anything, and where the driver truly has none, it says so in plain words. If you set the environment variable `XPU2_SESSION_MEMORY_MB` to get around the error, delete it: it still limits XPU2's RAM.
- **Report a Problem says why the graphics card failed:** a GPU program that fails gives XPU2 only a number (CUDA error 719, "an unspecified launch failure"). NVIDIA's driver writes the reason to Windows' event log, and the report now quotes it, with the times of the last week's failures, what OptiX and the driver said, how much memory Windows can still give out, and whether Windows' hardware-accelerated GPU scheduling is on. XPU2's second try after such a failure starts step by step, so that the report names the step that failed.
- **Two graphics card errors had each other's names:** XPU2 called error 714, a hardware stack error, a misaligned address, and 716, a misaligned address, a stack error.

#### XPU2 RT with Rhea

- **Live materials, Rhea's new look:** while you move a scene with MoonRay XPU2 RT, its textures, metal, paint, reflections and glass are drawn anew for every view on the graphics card, and Rhea keeps the light that falls on each surface. The moving picture is much closer to the finished one: textures stay sharp, reflections move with the camera, outlines are smooth, and the blotches and the pink and red marks on metal are nearly all gone. It is the default. Preview Preferences > Rhea style has it beside Hybrid, the default until now, which shows more pictures a second in heavy scenes, and the two other styles. If you had chosen Radiance projection or Vector gradient, it stays chosen. A scene the graphics card cannot render is drawn as Hybrid.
- **Camera drags follow the mouse on heavy scenes:** an AC Cobra with 2,500 textures shows 23 pictures a second in the Hybrid look, where it showed 7, and 9 in Live materials (1080 × 608, RTX 3090). Every step's picture is shown, where one was dropped if the mouse had moved on since, which left a scene slower than the mouse standing still until the button was let go. A step takes Modo under a thousandth of a second, where it took 20.
- **Rhea hands over to XPU2 in five passes:** when the camera comes to rest, XPU2's light comes over the whole view at once, in five passes that each fade in over the last, the centre first. Before, one area after another waited for all of its samples. The first pass covers the view after about 1.6 s, where the last area took 11.9, and the picture is finished in 8.6 s, where it took 13.5 (the same car, RT Sample % 30). The finished picture is the same.
- **Moves and edits show sooner:** the first picture after a camera move comes in about 0.4 s, where it took 2, and most of that is Modo drawing its own viewport. A material's edit shows after about a second, where it took 3: XPU2 makes again only the materials an edit reached, gives up what it does at rest as soon as an edit comes, and leaves the processor to Modo while the kit reads the edit. RT off and on again shows Rhea's picture after 0.4 s, where it took 1.7.
- **Rhea's denoised view keeps moving:** with a denoiser on, every picture waited for the one being denoised, up to 0.8 s. They come as they are made now, and the car's view is finished in 9 s, where it took 14.6.
- **A scene is prepared once:** the first camera move after loading could have XPU2 prepare the whole scene again and Rhea learn its surfaces anew, and letting go of a drag could send the whole scene a second time. A camera move now changes the camera alone.
- **A texture still on the disk holds nothing up:** a texture's detail that has not been read yet shows a level coarser until it is there, and what was drawn with it is rendered again in full. On a hard disk busy with something else, a new drag could wait up to a second for it.
- **Letting go of a drag where it began** no longer leaves the drag's last picture, of another view, beside XPU2's until XPU2 has covered it.
- **Rhea's surface cache on disk is used again:** the cache a session leaves on disk was never read back by the next session's first scene.

#### Loading scenes

- **Heavy scenes are read several times faster the first time:** the kit reads a scene's meshes straight from Modo on all of the processor's cores, where Modo's render cache cut them into triangles on one. A car of 10 million polygons (a 374 MB scene, i7-4930K) takes 37 s, where it took 157, and a scene of one mesh of 7 million triangles 65 s, where it took 104. A scene that was read before and has been saved since takes 5 s, where it took 42: only the meshes that changed are read again. Subdivision surfaces are still cut by Modo's own sampler, one at a time, and what deformers bend, displacement layers move or replicators copy still comes from the render cache, so scenes made mostly of those gain less.
- **A heavy scene is read once:** MoonRay XPU2 and MoonLightIPR now take the same reading of a scene. Before, switching from one to the other read it all again, and Modo stood still while it did: 89 s for the same car, and 0.1 s now. A scene opened again with nothing changed since comes back from the Scene cache at the next start of Modo, a scene in which Modo counts changes of its own as it opens it too.
- **Realtime starts much sooner on heavy scenes:** a car of 81 meshes shows its first picture 4.5 s after RT is turned on with Rhea, where it took 15, and 4.3 s with MoonLightIPR, where it took 8.2 (i7-4930K, RTX 3090).
- **XPU2 starts sooner on heavy scenes:** from the scene handed to it to its first picture takes 3 s on the car of 10 million polygons, where it took 5.7. It reads the scene, the tessellations it kept and the lights' pictures on all of the processor's cores. A large picture on a light with colour corrections is ready in 1 to 1.5 s, where it took 8 to 13.
- **What a start needs is in memory by then:** while Modo opens a scene, the kit has Windows read what the preview will ask for: the scene as it was last read, and the files XPU2 read for it the last time. After the computer's restart, XPU2 waited 12 s for them on a hard disk with the same car. They are read at the lowest priority, behind Modo's own reading, and only where there is memory to spare.

#### Display filters

- **MoonLightIPR shows display filters:** choose a display filter's buffer (Toon, Color Correct, Halftone and the others) while MoonLightIPR is the preview, and its picture goes through the filter as it renders, during drags too, over the denoised picture when a denoiser is chosen. They are MoonRay's own filters. A filter that also reads the depth, normals, albedo, alpha, position or motion vectors gets MoonLightIPR's. Toon reads its Diffuse and Glossy, which hold direct and indirect light together where MoonRay's hold direct light, and a notice says so. A filter that reads something MoonLightIPR does not make (Shadow, for one) shows the beauty, and a notice says what it lacks. Save Image and Export AOVs save them.
- **Display filters go over the denoised picture:** with a denoiser chosen, a display filter that reads the Beauty, directly or through other filters, is made again over the denoised beauty once the denoiser is done, with MoonRay's own filter. Before, it was made from the noisy render, and the denoised picture had no filter at all. In the preview, the filter's buffer shows the renderer's own picture while the pass renders and the filter over the denoised beauty when it is done. A render saved to a file with the denoiser on now has the filter's picture in its denoised file too, under the channels it has in the render's own file (Grade.R, Grade.G, Grade.B for a filter named Grade).
- **A Depth of Field display filter no longer ends XPU2:** one that takes its lens from the camera, as it does by default, stopped XPU2, and MoonRay XPU took the preview over. The kit now gives the filter the camera's lens itself.
- **Display filters are quicker in XPU2:** they are spread over all of the processor's threads.

#### Fixes

- **A kept scene comes back through the camera you chose:** in 0.6.4 and 0.6.4.1, a saved scene that the preview had shown through one camera could come back through it after you chose another in the preview's camera list and turned RT off and on. An export could be made through the wrong camera the same way. A scene read before is now taken back only for the camera it was read for, and only while the preferences it was read with (Stacked Environments, for one) stand as they did.
- **Meshes with a pivot keep up and stay in place:** a mesh whose item has a pivot was read again whenever anything in the scene moved, and one whose pivot was moved after the scene had been read could stand beside its place at the next whole reading. It now follows its item like any other. A texture laid out in object space on such a mesh is laid out from the mesh's own origin, as on the others.
- **A furry mesh stays whole when something else is edited:** where a mesh and the fur on it had the same material, an edit of another mesh could show one of the two in the other's place in the preview.
- **An image on a drive that is not ready no longer stops a scene:** where a scene names an image on a drive letter that is there but empty, such as a card reader's, the whole scene could not be read. The image is now taken as missing, like any other that is not there.
- **No picture converter left behind when Modo crashes:** the small program that converts the preview's pictures for display (modo_display_stream.exe) could stay in memory after a crash of Modo, doing nothing. It now always ends.

## New in 0.6.4.1

Install the new kit and runtime together. XPU2's graphics card programs are the same as 0.6.4's: no need to compile XPU2 Shaders again.

- **The MoonRay Object tab has no Curves section:** a mesh's curves, splines and line polygons render as Modo's own Curves settings on the Mesh item have them, with MoonRay object overrides on or off. Before, turning the overrides on switched a mesh's curves to the tab's own Curves section, which rendered them as 2 mm tubes whatever Modo's Render Curves said. A scene that rendered its curves that way: turn on Render Curves in the mesh's Curves settings and set its Curve Radius. Hair grown from curves keeps the settings of its strands, now in the Hair section and kept as a saved scene has them: Strand Width at Root and at Tip, Strand Envelope, Round Strands and Strand UVs along Length. The guides render only with Render Guides Too. An imported MoonRay scene's curves now turn on Render Curves, as wide as they were (a taper becomes a Radius Gradient), and a Bezier or B-spline curve comes in as the path it takes.
- **A runtime program that cannot start says which DLL it lacks:** where MoonRay, maketx, oiiotool or MoonLightIPR could not start for a DLL, the preview said only "Texture conversion failed for ...:" or "exited (0xC0000135)", Windows showing nothing for a program with no window. Now the message, the MoonRay Terminal and Report a Problem name the DLLs not found and the file that needs them, and say when that file is left from an older runtime: a tester's update to 0.6.4, made while Modo was open, kept 0.6.3's OpenImageIO, which asks for FFmpeg's DLLs, gone from 0.6.4, and no texture could be converted. Report a Problem also has a Runtime row: whether MoonRay, maketx and oiiotool would start, and any file the runtime's build lists that is not there. Close Modo before installing a runtime.
- **Another scene ends the renderers of the last one:** opening, making or switching to another scene in Modo now ends at once every renderer the preview kept loaded for the scene before (MoonRay, XPU2 and Rhea, MoonLightIPR, and the Graph Editor's material preview), so that the last scene is never left on the graphics card while the next one renders. Before, the renderer of the last scene stayed loaded until the next render, and was then given up to 10 seconds to quit. A render to files and Render Animation go on, as before. The preview also never has two of its renderers on the graphics card at once: switching between MoonLightIPR and MoonRay waits for the one before to be gone. Scenes are now told apart by a number of their own rather than by their name and render item, which every new scene shares: switching between two open scenes could keep what was read of the one for the other. The Render Log says each time it steps in.
- **Report a Problem sends the scene too:** a report now has a Scene section, the scene in numbers (meshes and polygons, materials, texture maps and their files' size on disk, lights, volumes, the picture's size; no item's name). Package the Scene puts the scene, as MoonRay and XPU2 render it, in a ZIP beside the report, with its textures or without them for a smaller file, with no path of your computer left in it. Email Report opens your e-mail program with a message to the plugin's author, the report saved and its folder open to attach it and the scene (one too large for e-mail is shared by a link). Nothing leaves your computer unless you send it.
- **XPU2 tries again after a graphics card error:** where one of XPU2's GPU programs fails (CUDA error 700 to 719; a tester's RTX 4090 left two scenes to MoonRay XPU with error 719), XPU2 starts again with larger GPU stacks, which it keeps for the rest of the Modo session, before it leaves the scene to MoonRay XPU, and a notice says so. Its log gives the GPU stack sizes it uses on the card, and Report a Problem says when the larger ones are on.
- **Curves follow Modo's own Curves settings:** a mesh's curves, splines and line polygons render as Modo renders them, by everything in the Mesh item's Curves panel: Render Curves, Curve Radius (in meters, or in pixels: as wide on the picture near or far), Radius Gradient, Twist Gradient, Curve Start and End, Render Curve as Polygons with its Sides (Modo's own tubes, with its UVs and ends), and the Curve Refinement Angle (how finely splines are drawn), in MoonRay, XPU, XPU2 and MoonLightIPR. On a line polygon, Curve Start and End keep whole segments, as Modo does, rather than cutting partway along one; a spline is cut where they fall. A tester found that changing them changed nothing: the curves rendered even with Render Curves off, always 1 mm wide. A scene whose curves rendered without Render Curves needs it switched on.
- **Problem reports that say where XPU2 failed:** when XPU2 leaves a scene to MoonRay XPU because of a graphics card error, it now says which error in words and which of its programs ran last (for example "CUDA error 719 (an unspecified launch failure, after XPU2's path tracing)"). Report a Problem keeps XPU2's own last lines in a section of their own, and leaves out MoonRay's tile lists and repeated blocks that filled the logs before.
- **Turning an environment picture by dragging lands:** dragging an environment picture's rotation (its Texture Locator's Rotation, with the Properties slider or the Transform tool) in XPU2 RT or MoonLightIPR redrew the preview but kept the old rotation, even after letting go; only a typed value turned it. The new rotation now shows once you let go, as a typed one does.

## New in 0.6.4

Install the new kit and runtime together, then choose **Compile XPU2 Shaders** once (MoonRay > XPU2): XPU2's graphics card programs changed.

- **The AVX2 build shares the AVX build's files:** the libraries and helper programs the two builds have in common are in the runtime once, so the AVX2 build adds about 200 MB to the download rather than about 360 MB; the kit copies them beside the AVX2 build the first time it renders with it, a second or two, once. Installed, the runtime takes the same room as before.
- **XPU2 renders scenes that name no camera:** a scene that does not say which camera and layer it renders through (as MoonRay's example scenes do not) now renders in XPU2 through its first camera and first layer, as MoonRay chooses them. XPU2 handed such a scene to MoonRay, its log saying "Perspective camera required" though the camera was one. Scenes saved from Modo always name them.
- **OpenImageIO without FFmpeg:** OpenImageIO, which MoonRay, XPU2 and the kit's image tools read and write pictures and textures with, is now built for the plugin from the same version's source, with FFmpeg and OpenCV left out. It loaded them only to read movie files, which the plugin never reads, and FFmpeg as it was built is under the GNU GPL. The runtime holds 89 fewer libraries (FFmpeg, GStreamer, OpenCV's and their own: audio codecs, network streaming, even a speech recogniser), about 300 MB less installed and some 80 MB less to download, and MoonRay and XPU2 no longer load them each time they start. Every image format reads and writes as before, and textures convert the same; a movie file (.mp4, .mov) can no longer be read as a picture.
- **The runtime's libraries are credited one by one:** the third-party notices (THIRD_PARTY.txt) now list every open-source library the runtime ships (123 of them, from OpenImageIO, Embree and Open Image Denoise to zlib) with its version, license, home page and files, which of them are under the GNU GPL, and where their sources are published.
- **Render Animation has a progress window you can cancel from:** while an animation renders (MoonRay, XPU2 or MoonLightIPR), a window beside Modo shows the frame being rendered and how many are done, the frame's own progress, the time taken and about how long is left, and the output folder (Open Folder). Cancel stops it at once, after asking: the frames finished are kept, and Render missing frames takes it up from there. Stop After This Frame lets the frame being rendered finish first. The window closes when the animation is done, and says why where it fails.
- **Save Image saves JPEG, and asks about a PNG's alpha:** the preview window's Save Image (right-click the picture) now saves a JPEG as well as a PNG. Saving the beauty as a PNG asks whether to embed its alpha: Straight (the colour kept whole and the background transparent, with clean edges, as Photoshop and web pages show a PNG), Premultiplied (the colour multiplied by the alpha, black where nothing was rendered, for compositing applications that expect it) or No alpha (the picture as the preview shows it, the environment in it). It remembers your answer for the next save. This works in MoonLightIPR too, which before saved only the picture as shown.
- **Invert on a presence image works in MoonLightIPR:** an image wired to a material's presence in MoonShine with its Invert ticked looked the same in MoonLightIPR as with it off, so pressing Invert seemed to do nothing, where MoonRay and XPU2 turned the cut-out over. MoonLightIPR now follows it. And with Follow drags on, an edit to a material's graph made while the mouse button was still down (Invert clicked on an image node, for example) was never rendered at all: MoonLightIPR now renders it once the button is let go.
- **Invert in a material's Properties:** each input that takes an image now has an Invert checkbox under it, both in a MoonRay material's own Properties and in the MoonRay parameters of a Modo Material. It is the image node's own Invert in MoonShine: ticking it in either place shows in the other. It is greyed where no image is on the input.
- **No light rim round soft edges in pictures saved with alpha:** where depth of field softened an edge in front of a light the camera sees, such as an area light behind the subject, a picture saved with straight or premultiplied alpha had a light rim round it over a new background, in every engine. The alpha left such lights out, but only the environment was taken out with it. Lights the camera sees past every surface are now part of the Environment background, so they come out cleanly with the sky.
- **Render Animation's window can be closed when it is over:** once every frame is rendered it says so, and its Cancel becomes OK; canceled, it says how many frames were kept, and its button becomes Close.
- **Render Animation asks before overwriting:** with frames of the same name already in the folder (and Render missing frames off), it asks to Overwrite them or Cancel, where before it refused. Overwritten frames go to the Recycle Bin.
- **A MoonRay XPU render stopped part way keeps its alpha:** stopped by hand or by Smart Render, a MoonRay XPU preview kept only its beauty and the denoiser's guides, so Save Image and Export AOVs had no alpha to save with it (XPU2, which finishes its picture on Stop, had). It now keeps its Alpha and Environment background too, where the render makes them, and Save Image asks about the PNG's alpha as it does for a finished render.
- **Smart Render and Safe Denoising stay out of quick previews:** neither applies to MoonRay LS or to RT with MoonRay on the standard XPU any more: RT could be stopped by Smart Render or save its picture for Safe Denoising as it went. In the picture's right-click menu both are greyed there, saying why, and the foot of the picture no longer names them.
- **Safe Denoising is On or Off in the picture's menu:** the right-click menu no longer picks a denoiser for it: Safe Denoising denoises with the Denoiser chosen in Render Settings. With that set to Off, On is greyed and says to choose one first.
- **The preview keeps its engine when you switch workspaces:** switching to another workspace and back made the preview window anew on MoonRay, even with MoonLightIPR chosen. It now opens on the engine you last chose in that Modo session (a new session still opens on the engine named in Preferences). Realtime is not switched on by it: that is still the RT button's.
- **The preview follows Hide and Unhide:** hiding items (Hide Selected, Hide Unselected, Invert Hidden) or showing them again (Unhide) changes no setting Modo tells of, so the preview did not notice: shown again, meshes could stay out of it, even with RT restarted, until a mesh's Render was switched. Each of those commands now makes the preview read the scene again. With Surfaces set to Modo evaluated geometry, hidden items are left out as in Modo's own renders.
- **XPU2 keeps heavier scenes:** the room XPU2 keeps free for Windows, Modo and the graphics card when it prepares a scene's geometry is 6 GB on a 64 GB machine, where it was 14.4 GB beyond everything already in use: a scene that fit easily in the RAM free could go to MoonRay XPU on pressing Render ("Prepared geometry budget ... of 256 MB").
- **XPU2 writes its files with room to spare:** a render that ended at XPU2's memory ceiling could have its OpenEXR files refused memory as they were written, leaving the beauty corrupt and denoising failing on it. While files are written the ceiling now rises by the RAM the machine has free, less a reserve for Windows and Modo, and goes back after; a file that still cannot be written is reported, not passed on corrupt.
- **Presets for the atmospherics:** dwFogVolume, dwIceCloud, dwIridescentCloud and dwRainVolume have a Preset popup at the head of their settings, as dwOcean has: Thick Fog, Morning Fog, Glory and Fogbow, Mist, Desert Dust, Wildfire Smoke, Sea Haze and Smog; 22 Degree Halo, Sundogs, Sun Pillar, Tangent Arcs, Halo Display and Thick Cirrus; Iridescent Edges, Iridescent Patches, Lenticular, Thin Veil and Pileus Cap; Light Shower, Moderate Rain, Heavy Downpour, Distant Shower, Supernumerary Bows, Drizzle and Fogbow. Each sets what the phenomenon is made of (droplet or crystal sizes and shapes, how they fall, visibility, rain rate) in one undo; where the item stands, its size, sun, Infinite Depth and Feather are left as they are. The popup shows Custom once a setting is changed.
- **The denoiser keeps metallic flakes and more fur detail by default:** in new scenes, and scenes that never set them, Keep Metallic Flakes is on (it only acts where a material has Glitter) and Keep Fine Detail is More, half of the strands' rendered detail put back over the denoised fur. Scenes that set either keep their choice.
- **Important Parts First greys out under Linux XPU scheduling:** with XPU scheduling set to Linux in the Preferences, MoonRay XPU renders in MoonRay's own tile order and does not use Important Parts First, so the setting is greyed in XPU or Auto mode. Under Windows scheduling, or in Vector or Scalar mode, it can be turned on.
- **Infinite Depth stays behind the sea:** a dwFogVolume, dwIceCloud or dwRainVolume with Infinite Depth is part of the sky, so whatever stands in front of it hides it, an infinite dwOcean included. Its glory, fogbow, halo or rainbow was drawn over the water, at full strength, wherever the sea lay inside or beyond the curtain's box. In MoonRay, XPU2 and MoonLightIPR alike.
- **The kit's own MoonRay items start with \* in the menu:** in Add MoonRay Item, dwBackplate, dwTiltShiftCamera, dwOcean, dwRainVolume, dwFogVolume, dwIceCloud and dwIridescentCloud read \*dwOcean and so on: they are proposals written for this kit, not DreamWorks' own MoonRay classes. Their tooltips say so.
- **dwIridescentCloud shows a VDB file you choose:** picking its file sets Shape to VDB File and sizes the cloud to about a kilometre across, unless you have sized it yourself. A cloud made as built-in patches stayed at the size of the file's own units, a few metres of cloud kilometres away, and seemed not to render.
- **dwFogVolume has no Hide Droplets:** a fog's glory, corona, fogbow and haze are its droplets' own light, so hiding the droplets hid them too. A fog now always renders with them; dwRainVolume keeps the setting.
- **XPU scheduling, Windows or Linux:** System > Preferences > MoonRay > XPU > XPU scheduling chooses how MoonRay XPU lays out its work. Windows, the default, groups the small tiles by Bucket Size and follows Important Parts First; Linux uses MoonRay's own tile order. The choice is kept on each computer. Render Settings > System > Bucket Order has a new Auto, the order that suits the scheduling chosen, and Source Overrides > Linux XPU preview updates sets how often the preview updates with Linux scheduling.
- **XPU2 renders 16 samples a pixel by default again:** Render Settings' Generation Samples starts at 16, as it did before XPU2 used OpenQMC sampling. With OpenQMC, 8 were as clean as 16 in about half the time; without it, 8 were noisier. A scene that set its own Generation Samples keeps them.
- **Render Animation with MoonLightIPR and a Denoiser finishes again:** with the preview window on MoonLightIPR and a Denoiser chosen in Render Settings, Render Animation stopped at the first frame ("MoonLightIPR sent no denoised picture"). Each frame and its denoised picture are written again, whichever engine the preview is on.
- **MoonRay and XPU2 for AVX2 processors:** both now come in two builds, one for processors with AVX2 and one for older ones with AVX alone. AVX, which runs on every processor, is the default: choose AVX2 in System > Preferences > MoonRay > Processor > CPU instruction set to use it on a processor that has it, and it is kept for you. Where the processor lacks AVX2 or the AVX2 build does not start, the kit goes back to the AVX build by itself, XPU2 staying the engine; choose AVX2 again to retry. The graphics card and device settings stay as they are. Package for Render packs both: its render.bat uses the AVX2 build on a computer that has it, and goes back to the AVX build by itself where the AVX2 one does not start. It now also stops where MoonRay crashes, which it used to pass over.
- **MoonRay XPU previews fill in cleanly on Windows:** with MoonRay XPU (the processor and the graphics card together), the preview fills in in MoonRay's own tile order and passes, and no small tile shows part of its light before the rest has come: each keeps its last whole picture until its work is done. This holds in realtime too. Show Buckets and Show Worker Tiles draw the tiles being worked on as thin blue outlines that fade in and out. The finished frame and the EXRs saved are as before.
- **XPU2's OpenQMC sampling removed:** the preference (Preferences > MoonRay Source Overrides > OpenQMC sampling) and its code are gone. Measured against converged references it made no difference to XPU2's noise, and it has been off by default since 0.6.3.4.1. MoonLightIPR keeps its own OpenQMC sampling. Choose **Compile XPU2 Shaders** once after updating.
- **MoonLightIPR follows drags about twice as smoothly:** with Follow drags on (Preview Preferences), a drag shows about 9 to 10 pictures a second where it showed about 5: each step is shaded as a material preview while the camera moves, its picture drawn by the session itself, and the next step packed while the one before renders.
- **XPU2 RT (Rhea) shows reflections for the view you are looking from:** glossy surfaces reflect the environment as seen from the camera's new place, not as the cache saw them from another angle, on by default. The frame at rest finishes with XPU2's own picture, and Rhea's status counts only what its cache knows.
- **Replicators stay light with Modo's light links:** a scene with light links no longer writes every replicator copy as a mesh of its own, so a replicator of thousands of copies stays in XPU2 (one scene went from 1.56 GB of geometry to 10.7 MB). Copies whose textures are projected in the object's own space stay instances too.
- **XPU2 takes as much geometry as the graphics card holds:** its vertex and triangle limit follows the card's memory (about 70 million each on a 24 GB card) instead of a fixed 16 million, and where a scene still goes over, the message says by how much.
- **Fur grows 17 to 29 times faster, and only as much as the computer can render:** Modo's Fur material is grown on every processor core, so four million curly, clumped fibres take about 2 seconds where they took 38, with less memory. Where a Fur material asks for more fibres than the computer's free memory can render, the plugin grows as many as fit and says so in the notices ("Modo would grow N fibres; M are grown, the most this computer's memory renders"), instead of running the computer out of memory. Fur now falls in a different random arrangement than in earlier versions: the same amount, length and look, with each fibre in a new place.
- **Camera navigation in the preview window:** with RT on and Options > Camera Navigation in RT ticked, Alt-drag in the picture to tumble the camera around the selection, Alt+Shift to pan, Alt+Ctrl to dolly, as in a Modo viewport. Each move can be undone. A click in the picture selects the mesh under it, Shift-click adds it to the selection and Ctrl-click takes it out, as in a Modo viewport; the mesh clicked shows a thin orange outline that fades in and out. The pointer shows a pointing hand while you click, and the grabbing hand once you drag the picture. **Shift+A** fits the view to what is selected, as in a Modo viewport (the picture takes the keyboard when the pointer is over it). Navigating with XPU2 RT (Rhea) through a MoonRay camera chosen in the preview's camera list now follows the mouse as it does through the render camera, about as smoothly as MoonLightIPR: before, XPU2 rendered every step whole and the picture did not move until the mouse was let go. Each step of an XPU2 RT drag also holds Modo up less.
- **The preview window has its own camera:** its camera list picks the camera this preview looks through, the render camera or any other, without changing the scene's render camera, Render to a File or Render Animation. Camera navigation moves that camera.
- **Render Animation chooses its camera:** Render through renders every frame through the camera you pick, or through the render camera (and a Camera Sequence's cameras) as before; its camera line shows what that camera has on.
- **Transparent backgrounds without a black halo in Photoshop:** an OpenEXR render with alpha (Render, Render Animation with Keep environment background off, and MoonLightIPR's saved frames) now keeps the beauty's and the denoised beauty's colour as rendered, with their alpha making the background transparent, as Octane saves them. Opened in Photoshop, the background is transparent and soft edges are clean; before, the sky was taken out of the colour, the background was black, and edges laid over another picture showed a dark halo. Render Animation and Export AOVs now ask how to save it, with a new **OpenEXR alpha** choice: **Straight** for Photoshop (as Octane saves it), or **Premultiplied** for After Effects and Nuke, which read OpenEXR that way. Each window remembers the last choice, and opens on Straight the first time. Render, which has no such choice, saves Straight. The MoonRay Source Override **Premultiplied OpenEXR alpha**, which decided it before (it was on by default), is gone: the choice is made where you save.
- **Spinning wheels blur along their arc:** a part that turns while the shutter is open (a wheel, a propeller) now blurs around the circle it turns on, about the axis it really turns around, so a tyre's lettering smears into a ring at slow shutters and stays a short curved streak at fast ones. Before, MoonRay moved each point in a straight line across the shutter, so a fast wheel shrank toward its middle and its edge smeared, and with MoonRay's own rotation blur a rim modelled away from the axle flew off to one side. Motion blur with Evaluated geometry also no longer lands half a shutter early. Each camera's MoonRay tab has Rotation Motion Blur (on) and Rotation Motion Keys (16), the steps XPU2 sets a turning part at; two MoonRay Source Overrides, Rotation blur about the turn's axis and Rotation motion keys (MoonRay XPU, which otherwise uses its own 64), are on by default.
- **Focus shows the distance as you hover:** with the preview window's Focus tool armed, the distance to the surface under the pointer shows beside it as it moves, before you click. Picking a point (Focus, Focus Here, Select Mesh Here, Select Material Here) is also far quicker on heavy scenes: a million-triangle mesh answers in a few milliseconds where it took a second and a half, a scene of many CAD parts in about 6 milliseconds where it took up to half a second, and a pick right after the camera moves no longer reads the whole scene again first (it took 3 seconds on a 400,000-face scene). A pick also looks through the camera the picture shows: after Camera Navigation moved it, or with another camera chosen in the preview's camera list, it picked through the camera as it was when the scene was last read.
- **Package for Render:** MoonRay > Package for Render... writes the scene, or a range of its frames, into one folder to hand to someone else to render: as RDLA, RDLB or both, every file it reads (textures and UDIM tiles, fur, render boolean grids, volumes, light profiles) copied beside it and named by paths relative to the folder, a render.bat that renders it there with the Source Overrides as Modo sets them, and the MoonRay runtime too if you like. Check shows the flight check first: what goes in, how big it is, and anything missing. It replaces Package Render Scene and Package Animation: Current frame packs the frame you are on, and Frames packs a range with a step; render.bat skips frames already rendered, so a stopped render picks up where it left off.
- **Render Animation starts on the preview's engine:** its Engine opens set to what the preview window renders with (MoonRay as XPU2 or XPU, or MoonLightIPR), whatever the last animation used; pick another there if you want.
- **Double Sided as in Modo, if you want it:** Render Settings > Global Switches > Double Sided Always is on by default, so every face is seen from both sides as before. Turn it off and each material's Double Sided decides, in MoonRay, XPU2 and MoonLightIPR, as in Modo's own render: a face turned away from the camera is drawn only where its material is Double Sided, and casts its shadow either way.
- **XPU2 takes scenes up to 100 km across:** a large ocean or ground plane no longer sends the preview to MoonRay XPU ("Transformed vertex bound"); the limit was 10 km.
- **Fog and ice clouds around the camera show in MoonLightIPR:** a camera standing inside a fog's box saw none of it.
- **A missing picture looks the same in MoonLightIPR as in MoonRay:** where a node graph's image file is not on this computer, MoonLightIPR now shows the image node's Default (black unless you set it), as MoonRay and XPU2 do, instead of the material's own colour. A scene opened away from its textures no longer looks different from one engine to the next.
- **The preview no longer stops with "Access is denied"** during an XPU2 RT drag: a settings file the session was reading at that moment is now waited for.
- **Switching scenes no longer stops the preview:** opening another scene with RT on could end MoonLightIPR a few seconds later ("MoonLightIPR exited (0x0000F291)"), and MoonRay's and XPU2's session could stop the same way.
- **MoonRay > Reset Preview Window:** puts the preview window's settings back to their defaults, after saving them to a backup file, for a window stuck in a state it cannot show.
- **Clear Caches (Keep Shaders) and Clear All Caches,** in System > Preferences > MoonRay > Caches: the first empties every cache the kit keeps, the compiled GPU programs kept; the second clears those too (XPU2 then needs Compile XPU2 Shaders again).
- **Bake Selected Mesh to Texture: Include rounded edges,** to bake the rounding of the mesh's edges into the picture as the render shows it, or leave it out.
- **Render Animation blurs as Render does:** its Include motion blur switch is gone. Each frame has motion blur where Motion Blur is on on the camera rendered through at that frame, so a Camera Sequence can cut between blurred and sharp cameras. Render Settings no longer has a Motion Blur switch of its own, which blurred every camera: the camera decides, and for realtime the preview's Motion Blur in RT. A MoonRay scene brought in that blurs turns its camera's Motion Blur on. The window shows the camera the frames are rendered through, with its motion blur and depth of field, each camera of a Camera Sequence with its frames.
- **Motion Blur in RT** (preview Options menu): realtime's own motion blur switch, on by default. On, RT blurs where the scene asks for it; off, RT shows no motion blur while you work, and renders and animations still blur as the scene and its camera ask.
- **Atmospherics**, a new group under MoonRay > Add MoonRay Item, for the sky's own effects: dwRainVolume moves there, beside three new items.
- **dwFogVolume:** fog or cloud of water droplets, by their size in micrometres and how far you see through it. Seen with the sun behind you, it shows a **glory**, coloured rings around your shadow on the fog; looking toward the sun, a **corona**, coloured rings about the sun; and a white fogbow. It picks or makes its sun when you create it, as dwRainVolume does.

  ![A glory (left): coloured rings about the point opposite the sun in a fog of 10 micrometre droplets; a corona (right): coloured rings about the sun seen through the same fog](docs/images/rain-volume-glory-corona.png)

- **dwIceCloud:** a thin cloud of ice crystals that makes **halos** about the sun: the 22 degree halo, red on its inside with the sky darker within it, and, with compact crystals, the fainter 46 degree halo. Its crystals can be flat plates, compact prisms or long columns. Created, it stands between the camera and the sun, where its halos show.

  ![An ice cloud before the sun: the bright 22 degree halo, red on its inner edge, and the faint 46 degree halo around it](docs/images/ice-cloud-halos.png)

- **dwIridescentCloud:** a cloud whose water droplets grow from small at its edges to larger in its core, so that near the sun its edges show **iridescence**: pastel pinks and greens in bands that follow the cloud's edges, as in a cap cloud over a storm cloud. Its shape is **built-in patches**, thin, broken patches of cloud as altocumulus and lenticular clouds are; a **built-in pileus**, a thin cap draped over a dome, as over a rising storm tower, smooth or, with Softness lowered, heaped in billows the size of Patch Size, its droplets growing in from its edge so that its colours fill the cap in long bands about the sun; or an OpenVDB file of your own (EmberGen, Houdini, Blender). The built-in ones are made for you from their width, thickness, patch size, coverage, softness, stretch and seed. Its droplet sizes at the edge and the core, how deep the core is in metres, and how far you see through it are its own too; made, it starts with built-in patches a kilometre across, asks for its sun and stands toward it. Colours show best in a thin cloud a few degrees beside a sun hidden behind another cloud, or just out of the picture; droplets of 1 to 2 micrometres spread them furthest from the sun.
- **Sundogs and arcs:** dwIceCloud's new Crystal Orientation lets its crystals settle as they fall, as real ones do: flat plates make **sundogs** either side of the sun, the **circumzenithal arc** (a vivid rainbow-coloured smile high above the sun) and the parhelic circle; long columns make the **upper tangent arc** (a gull wing on top of the 22 degree halo) and the supralateral arc. Plates and Columns gives both. Oriented Share sets how many settle, so the 22 degree halo can stay with them, and Wobble how far they tilt: little gives sharp sundogs. The arcs move with the sun's height, as in the sky.

  ![An ice cloud of plates and columns under a sun 15 degrees up: the 22 degree halo with a sundog either side on the white parhelic circle, the upper tangent arc's gull wing on top of the halo, the supralateral arc above, and the rainbow-coloured circumzenithal arc high over the sun](docs/images/ice-cloud-sundogs-arcs.png)

- **Haze:** dwFogVolume's new Particles choice makes it a haze of dust, smoke, sea salt or sulfate instead of water, with particles from 0.02 to 5 micrometres. Its colour comes from the particles themselves: fine smoke reddens the sun and leaves the sky above it blue, for smoky and wildfire sunsets; dust gives a tan, pastel horizon and a wide glow about the sun; smoke and dust also absorb some light, so their haze is darker and browner than sea salt's.
- **Moonbows and lunar coronas:** the sun picker of every atmospheric item now reads Sun or Moon. Pick a dim directional light as the moon, and rain, fog, ice and iridescent clouds show their bows, coronas and halos by moonlight, as faint as that light.
- dwRainVolume's drops can also be as small as cloud droplets (Rain Rate 0), with the same glory and corona.
- Fit to Camera sizes dwFogVolume's and dwIceCloud's curtains too.

Rendered in MoonRay and XPU2, and dwIridescentCloud in MoonLightIPR too.

## New in 0.6.3.4.1

Install the new kit and runtime together. XPU2's programs are the same as 0.6.3.4's: no need to compile XPU2 Shaders again.

- **Rhea always ends on XPU2's picture:** a tester saw Rhea's first look (Radiance projection, just after switching from XPU2 RT) stay on screen while XPU2's frame finished underneath, until the camera moved. The frame now always ends on XPU2's finished picture, and if Rhea had to step in, the Render Log says why (Report a Problem sends it with the report).
- **Rhea's status tells what it really knows:** "of the view known" counts only what Rhea has learned. Starting cold it said "100% of the view known" from the first second; it now starts at 0% and rises as XPU2 teaches it.
- **The environment never silently lost:** a tester's MoonRay and MoonLightIPR renders went on without their environment light, with no error, after a larger scene had been opened, until Modo was restarted. The renderers kept loaded between previews now start fresh when another scene is rendered, and an environment's picture that cannot be read is made again (or the scene is lit by its average colour); each time, the Render Log says so (Report a Problem sends it).
- **Why an environment is missing, said:** where a scene has an environment and none reaches the renderers, the Render Log says why for each (not render-visible, replaced by a MoonRay environment light, no layer drawn). A MoonRay environment light set to replace Modo's environment no longer leaves the scene with none when its picture is missing: Modo's environment is kept, and the Render Log says so.
- **Modo Dome Lights render:** a Modo Dome Light lights the scene in every engine, beside the environment as in Modo, by its colour and strength, and by its picture where it has one (an Image Map of Light Color on it, laid Spherical). It was skipped ("Skipped unsupported light").
- **An HDRI's bright sun no longer speckles the picture:** an environment or Dome Light picture laid by any projection but plain Spherical along Y is shrunk into the environment's composed map, and around a very bright sun the shrinking rang below zero. MoonRay drew it as black and white speckles, XPU2 rendered the scene darker and MoonLightIPR brighter. It is now clamped at zero, and the three engines agree.
- **MoonLightIPR's background gradient smooth beside a picture:** with an environment picture or a textured Dome Light, a gradient environment beside it showed bands in MoonLightIPR. It is smooth again.

## New in 0.6.3.4

- **The rainbow in the right place in every engine:** with the camera turned away from the scene's axes, XPU2 and MoonRay's final renders drew a Rain Volume's curtain, and its rainbow, off to one side (as far as the camera was turned), and a feathered curtain faded in the wrong place. All three engines now draw it where MoonLightIPR does.
- **Fit to Camera**, under dwRainVolume's curtain size: one click sizes the curtain to fill the render camera's frame and centres it in the view, keeping its distance, depth and facing. The bows stay where they are in the sky; the curtain now shows them across the whole frame, with Feather fading out at its edges.
- **Mesh Lights of any size:** a Modo Mesh Light whose Prototype had more than 200,000 polygons gave no light at all. It now lights however many polygons it has, and its shape goes to MoonRay and XPU2 as compactly as any mesh. Past 500,000 polygons, the preview's status bar names the mesh light, since a shape that heavy slows the preview down.
- **MoonRay Mesh Lights shine from their Prototype:** a Modo Mesh Light made a MoonRay MeshLight with no mesh named as its Geometry gave no light at all, in any engine. It now shines from its Modo Prototype, by its MoonRay Intensity and Color.
- **Shown again, rendered again:** meshes hidden with their group (H) and then shown again stayed out of the preview, in every engine, until a mesh's Render setting was switched. They now come back as soon as they are shown.
- **Camera drags keep up in XPU2 RT on heavy scenes:** dragging the render camera in a scene of a million polygons no longer stalls Modo as the drag begins, and the preview now follows the drag with five to ten pictures a second, where it had shown nothing until the mouse was let go. Moving the camera item itself (with the Move tool, or a rig that carries it) is now as quick as navigating a viewport that looks through it. Letting go no longer holds Modo for seconds before the next drag can begin (8 seconds on a scene with a heavy Mesh Light), so you can go straight from orbiting to panning.
- **MoonLightIPR refines after a drag again:** with Follow drags on, letting go sometimes left the picture at its first samples (or refined it only after starting over); it now refines to the end every time.
- **Hold at first samples** (Preview Preferences, MoonLightIPR, off by default): realtime shows each change at its first samples and holds the picture there; Alt-click the picture, in the preview or in Modo's 3D view, to refine it.
- **MoonLightIPR reads the scene once:** it no longer reads the whole scene from Modo again when the camera comes close to a texture set to On demand (normal and bump maps start so), when RT is switched on again, or when the Texture Manager is opened; on a detailed car each held Modo about 3 seconds, and seemed to come at random during large orbits. Nor does it start its picture over several times as a change settles.
- **MoonLightIPR shows Mesh Lights of any size:** a Mesh Light past 50,000 triangles gave no light in MoonLightIPR; it now lights however many it has, as in the other engines. A heavy Mesh Light's shape is also read and measured many times faster, in every engine.
- **Report a Problem**, in the MoonRay menu, the preview's menu and its Render Log window, and as a Report... button beside Notices when a render fails: it gathers why the render failed, your setup and the end of the Render Log and the Terminal into a report you can read and change, then opens a new issue on the project's GitHub page in your browser, filled in, for you to send from your own account. Your user name, computer name and home folder are taken out of it.
- **Invert is a checkbox** on the Image and Environment Image nodes in the node editor, in place of an Off/On list.
- **DwaBaseMaterial starts at Roughness 0.5** again, MoonRay's own default; Refractive and the other materials still start smooth, at 0.
- **XPU2 takes a Volume Quality of 0** as MoonRay does (its coarsest steps), where the scene was handed to MoonRay XPU ("Invalid volume quality").
- **XPU2's shaders kept apart:** XPU2 keeps its compiled shaders in a cache of its own, so other programs that use the graphics card no longer push them out ("OptiX's shader cache no longer holds XPU2's GPU programs", and an hour's compile again). Compile XPU2 Shaders once after updating.

Install the new kit and runtime together, then choose **Compile XPU2 Shaders** once (MoonRay > XPU2): XPU2's programs changed for the rainbow, and its shaders now live in a cache of their own.

## New in 0.6.3.3

- **Sharp Render Boolean cuts:** where a Sphere, Cube, Cylinder or Cone Render Boolean cuts a mesh open, the cut face now follows the mesh exactly: thin walls, ribs, steps and corners stay sharp instead of looking rounded, like a subdivided surface. Where cut parts overlap (a cable modelled through its seal), the smaller part's cut face fills the overlap, with no flicker between the two; **Reverse Mesh Priority** on the Render Boolean gives it to the larger.

  ![The same section cut before (left: ribs and steps rounded off) and now (right: sharp)](docs/images/render-booleans-exact-cut.png)
  <p align="right"><i>The same section cut in 0.6.3.2 (left: ribs and steps rounded off) and now (right)</i></p>

- **Render Booleans and rounded edges update fast:** hiding, showing or editing parts no longer works out every cut and every rounded edge again; only what changed is. Moving a Render Boolean, or a part it cuts, recuts only what moved, in a fraction of a second on complex CAD parts where it took seconds, and XPU2 takes the move as a change to the scene instead of loading it all again. MoonLightIPR follows a drag of one live; MoonRay and XPU2's realtime update when you let go.
- **XPU2 shows heavy scenes sooner:** a scene with heavy subdivision or displacement shows its first picture within seconds, in realtime and in renders and animations too, and goes on to full detail without starting again.
- **dwOcean presets:** a Preset popup at the top of the Ocean settings starts a sea from Calm, Light Breeze, Open Sea, Rough Sea, Storm, Long Swell, Lake or Tropical Lagoon: the wind, waves, swell, foam, colours and roughness set at once, ready to change. Ctrl+Z undoes it.

  ![The eight dwOcean presets, from Calm to Storm, a long swell, a lake and a tropical lagoon](docs/images/dwocean-presets.png)
  <p align="right"><i>dwOcean's eight presets, each as it starts</i></p>

- **Rounded Edge Width in your units:** the width shows in millimetres, centimetres, metres, inches, microns or feet, chosen per object with Width Unit. Type a number in Modo's Default Unit, or a number with its own unit (5 mm, 0.2 in): Width Unit turns to the unit you typed in.
- **Preview fits its window:** Preview Preferences > Realtime preview resolution > Fit to window (the default where none was chosen) renders the realtime preview as large as the preview window shows it, never larger than the render, and again when the window is made larger or smaller.
- **Convert the selection to MoonShine:** right-click a material or a material group in the Shader Tree > Convert to MoonShine Network, or MoonRay > Shader Tree -> MoonShine (Selected): only the materials selected, or every material in a selected group, are converted; the rest of the Shader Tree stays as it is.
- **Fixes:** Select Mesh Here picks the right part through an orthographic camera and through Render Booleans' cuts; a Render Boolean dragged with realtime on no longer stops the preview ("Render unavailable"); in XPU2 a part moved under a Render Boolean is cut where it now stands, and a Render Boolean that only grazes a part no longer leaves the scene to MoonRay; material names with accented letters no longer stop Evaluated geometry from being read.

Install the new kit and runtime together. Coming from 0.6.3.2, XPU2's shaders need no compiling again; from an earlier release, choose **Compile XPU2 Shaders** once more (MoonRay > XPU2).

## New in 0.6.3.2

- **Rounded Edge Overhaul:** an object's rounded edges are now drawn in its shading, in every engine, for CAD models above all: each edge catches the light as a fillet does and a corner as a ball, lights past the edge reach it and its reflections wrap around it, while the mesh, its textures and its outline stay as modelled. Gone are the dark bands along rounded edges (in MoonRay's graphics card mode, XPU, along every one), and the notches and streaks at the tight corners of n-gons, where the rounding is wider than their little edges. MoonRay renders rounded edges in XPU mode as on the processor.

  ![A cube rounded by its MoonRay tab beside a cube modelled with rounded edges, under a low sun](docs/images/rounded-edges-shading-vs-real.jpg)
  <p align="right"><i>Rounded Edge Width on the MoonRay tab (left) and a mesh modelled with fillets (right)</i></p>

  ![A block whose caps are n-gons with tiny rounded corners: rounded, and sharp](docs/images/rounded-edges-ngons.jpg)
  <p align="right"><i>n-gon caps with corners tighter than the rounding: rounded (left), sharp (right)</i></p>

- **Transfer Modo Rounded Edges Values to MoonRay Meshes** (MoonRay menu): Modo's Rounded Edge Width, Angle and Same Surface Only, set on materials, written to the MoonRay tab of every mesh they are on, or taken off the MoonRay tab again; for the selected meshes or all of them. A mesh whose materials round differently takes the widest. Modo's materials are left as they are, and Ctrl+Z undoes it.
- **Highlights Only** (Rounded Edges on an object's MoonRay tab): the rounded edges show in the highlights only. Each edge catches the light in its reflections as a fillet does, while its diffuse shading keeps the face's own normal, so the edges never darken toward a face in shadow; for CAD models in studio light. Off, an edge shades as a fillet in light and shade alike.

  ![The same rounded cube with Highlights Only off and on](docs/images/rounded-edges-highlights-only.jpg)
  <p align="right"><i>Highlights Only off (left) and on (right): on, the edges catch the light without darkening toward the shadowed side</i></p>

- **XPU2's final renders always start with the full scene:** the switch Coarse first picture in renders (Preferences > MoonRay > XPU2) is gone. Realtime keeps its quick first picture.
- **Rounded edges come from the MoonRay tab alone:** an object's edges round only where its MoonRay tab's Rounded Edge Width is set. Modo's own Rounded Edge Width on materials is no longer read, so scenes whose materials carry it (often imported ones) no longer round edges that nobody asked for.
- **Car windows and other glass modelled as two surfaces render as glass again**, where they showed as mirrors. The switch **Open sheets refract alike from both sides** (Preferences > MoonRay), new in 0.6.3, is now off by default, for everyone, whatever 0.6.3 had stored: turn it on only for glass made of a single sheet, such as a pane, a leaf or an insect's wing. For one object alone, tick Thin Geometry on its material (MoonShine - Modo Controls) and leave the switch off.
- **Rounded edges need nothing prepared:** nothing is baked or kept in the cache for them, so a scene with many rounding meshes starts at once. The crease where two separate meshes meet is no longer rounded (0.6.3 baked a fillet there); model one where it is wanted.
- **XPU2 holds larger scenes:** big meshes go to the graphics card in pieces, and textures are made smaller only when they are what ran out of room, where XPU2 shrank them four times over and could leave the scene to MoonRay XPU.

Install the new kit and runtime together, then **Compile XPU2 Shaders** once more (MoonRay > XPU2): XPU2's graphics card programs changed with the rounded edges.

## New in 0.6.3.1

- **XPU2 renders about twice as fast by default:** Generation Samples (Render Settings > XPU2 Sampling) starts at 8 instead of 16: 8 looks nearly the same as 16 in about half the time. [OpenQMC](https://github.com/AcademySoftwareFoundation/openqmc) sampling (Preferences) is on. *Correction (December 2026): earlier notes said OpenQMC leaves less noise at the same samples, and credited it with Generation Samples 8 looking like 16; measured against a converged reference, OpenQMC makes no measurable difference to XPU2's noise, with light straight from an environment or bounced about a sunlit room. XPU2 already draws the samples that make most of the noise (the pixel position, the lens, the shutter time and the first hit's light and bounce directions) from its own evenly spread, Owen-scrambled Sobol sequence. OpenQMC, an Owen-scrambled Sobol sequence too, replaces only the plain random numbers XPU2 draws for the light and bounce directions after the first bounce, one pair a bounce, unlinked to the bounces before it, so whole paths come out no more evenly spread than random ones. Drawing the first two bounces together from one OpenQMC point (a test) changed nothing either. MoonRay XPU never used OpenQMC, and has no such gap: MoonRay spreads the pixel position (PMJ02), the lens and the light and bounce directions of the first three bounces (progressive Poisson-disk tables) evenly, and draws at random only past them, so OpenQMC would not be expected to lower its noise either.* Scenes saved with their own Generation Samples keep them.

  ![XPU2's sunlit room at 16 samples a pixel: OpenQMC off, OpenQMC on and both bounces drawn jointly leave the same noise (100%, 100% and 99% of the error off), beside a 2304-sample reference](docs/images/xpu2-openqmc-room-comparison.png)
  <p align="right"><i>XPU2, a sunlit room at 16 samples a pixel: OpenQMC off, on, both bounces drawn jointly (a test), and the 2304-sample reference</i></p>

  ![XPU2's HDR-lit stage at 16 samples a pixel: OpenQMC off and on leave the same noise (100% and 102% of the error off), beside a 2304-sample reference](docs/images/xpu2-openqmc-stage-comparison.png)
  <p align="right"><i>XPU2, an HDR-lit stage at 16 samples a pixel: OpenQMC off, on, and the 2304-sample reference</i></p>

- **XPU2's final renders no longer restart:** Render, renders to a file and animation frames start with the full scene, where XPU2 rendered a coarse picture almost to the end and then started again. Realtime keeps its quick first picture. This is the switch **Coarse first picture in renders** (Preferences > MoonRay > XPU2), off by default: leave it off and renders do not restart. Turn it on only if you want a quicker first picture and don't mind the render starting over once.
- **XPU2 renders scenes with more than 256 textures**, where it left them to MoonRay XPU.
- **Texture-driven replicators:** a copy whose placement comes out undefined is left out, where XPU2 left the whole scene to MoonRay XPU ("Singular instance transform").

## New in 0.6.3

- **Rounded edges:** Modo's Rounded Edge Width renders as truly rounded edges in light, shadow and reflections, n-gons included, without bevelling the mesh; width, angle and Same Surface Only per object on its MoonRay tab; where two rounding meshes meet, the crease between them rounds too.
- **Rain Volume:** rain that makes rainbows, the primary bow and the secondary, from the drops' own optics. Its curtain can be endless, like part of the sky (Infinite Depth), show the bows alone without the rain (Hide Drops), and fade out softly at its edges (Feather); Rainbow Bands shows both bows or either one.
- **Dielectric Priority** (the object's MoonRay tab): overlapping glass and water, such as a drink in a glass, render as one.
- **Render booleans:** a Render Boolean item cuts meshes at render time, in every engine; the cut faces take the boolean's material, and a material with Enable Surface Clipping off is not cut.
- **Open sheets refract alike from both sides** (a Source Override, on by default): a glass plane, a leaf or an insect's wing made of one sheet looks the same from either side, where its back used to bend light as if leaving solid glass and show dark at glancing angles.
- **XPU2:** animations render to the end at any size, where a long one could stop partway and hand the rest to MoonRay XPU; Compile XPU2 Shaders takes about half as long; Rhea's hybrid look is the default; realtime orbits in heavy replicator scenes reach XPU2 in about 2 seconds; very small instances render. OpenQMC sampling, a preference (off by default), draws XPU2's light and bounce samples after the first bounce from OpenQMC's sequence instead of at random. *Correction (December 2026): earlier notes said OpenQMC leaves less noise at the same samples, and credited it with Generation Samples 8 looking like 16; measured against a converged reference, OpenQMC makes no measurable difference to XPU2's noise, with light straight from an environment or bounced about a sunlit room. XPU2 already draws the samples that make most of the noise (the pixel position, the lens, the shutter time and the first hit's light and bounce directions) from its own evenly spread, Owen-scrambled Sobol sequence. OpenQMC, an Owen-scrambled Sobol sequence too, replaces only the plain random numbers XPU2 draws for the light and bounce directions after the first bounce, one pair a bounce, unlinked to the bounces before it, so whole paths come out no more evenly spread than random ones. Drawing the first two bounces together from one OpenQMC point (a test) changed nothing either. MoonRay XPU never used OpenQMC, and has no such gap: MoonRay spreads the pixel position (PMJ02), the lens and the light and bounce directions of the first three bounces (progressive Poisson-disk tables) evenly, and draws at random only past them, so OpenQMC would not be expected to lower its noise either.*

  ![Four P-51 Mustangs over the sea in XPU2 with OpenQMC: Generation Samples 16 in 39 seconds, 12 in 32 seconds and 8 in 21 seconds, all but the same](docs/images/xpu2-openqmc-generations-16-12-8.jpg)
  <p align="right"><i>XPU2 with OpenQMC: Generation Samples 16 (39 s), 12 (32 s) and 8 (21 s)</i></p>

- **A chosen denoiser applies in every engine**; MaterialX files built from BSDF closures import; UDIM sets render on Windows; Export AOVs keeps the environment in the beauty.

Install the new kit and runtime together, then **Compile XPU2 Shaders** once more (MoonRay > XPU2).

## New in 0.6.2

- **MoonLightIPR's rough glass** counts each pass through the glass, in and out, as a glossy bounce, as MoonRay does: folded rough glass, such as a glass dragon, is no longer filled with a milky light where MoonRay and XPU2 show it dark.
- **MoonLightIPR's coats** as MoonRay's: a MoonRay glass or paint with its clearcoat on is dimmed and bent by the coat, so coated glass is no longer a third brighter than in MoonRay, and a coated paint matches too, with Clearcoat Bending on or off.
- **MoonLightIPR draws more of MoonRay's scene:** an independent clearcoat normal and its dial; a metal's edge colour; RGB to Normal Map; each light's shadow near and far distances, ray termination lights, two-sided and reversed rect and disk lights, and a spot's falloff curve, aspect ratio and focal plane; a spherical camera seen from inside with an offset radius, and a DomeMaster3D interocular distance map. Also drawn now: a light picture's gain, contrast, gamma, offset, saturation and temperature; an EnvLight's picture placement; MoonShine displacement switches and scales; cylindrical and spherical projections; maps on Diffuse Transmission and on a Colour Correct's gain; Layer and Mix material masks; primvar and attribute readers; Curvature Map; USD textures; Switch Normal Map; a MoonRay Box's and Sphere's switches. A camera with depth of field and no aperture renders sharp, where MoonLightIPR refused the scene.
- **Assign Selected to MoonRay Material Group** (the MoonRay menu, and M where it is given the key; it was Assign MoonShine Material to Mesh): **Assign Material to Selected** puts a material the scene already has on the selected polygons or meshes, as Modo's Polygon Set Material does, without making a new one. It is greyed out unless the name is an existing material group, and naming one shows that material's colour.
- **Every MoonRay camera's and light's own tab** (dwTiltShiftCamera, dwPerspectiveCamera, the MoonRay lights...) **shows its controls again**, such as the tilt-shift camera's lens tilt and tilt direction. They had gone missing since the cameras and lights became Modo items.
- **XPU2:** a scene with no meshes no longer goes over to MoonRay XPU; Light and Material Samples go up to 16.
- **The graph editor** marks the inputs MoonLightIPR does not draw orange, with a restricted sign.
- **New materials start at roughness 0.**

**Install** the new kit and runtime together, then **Compile XPU2 Shaders** once more (MoonRay > XPU2): XPU2's graphics card programs changed.

## New in 0.6.1

The first 0.6.1 release introduced regressions: its new XPU2/XPU2 Rhea features (the neural cache, half-resolution realtime, the release hold) made the renderer unstable on some graphics cards. It was withdrawn. This 0.6.1 is built on 0.6 again, without those features, with the fixes and additions below.

- **MoonRay's lights are Modo's own lights.** Rect and disk area lights, sphere, spot, distant (with Modo's Physical Sun), cylinder, mesh, environment dome and portal lights are Modo light items with MoonRay's settings, driven by the Modo light's own controls: Radiance, Light Colour and Visible to Camera. An area light's Shape makes it a rect or a disk light. Convert to MoonRay Light and Change to Modo Light are on every Modo light's right-click menu. MoonRay lights in scenes saved with earlier versions become Modo lights as the scene opens, with their colour and brightness, and Light Colour then changes them as it changes any Modo light.
- **XPU2 renders light filters on the graphics card.** A scene with IES lights or light filters no longer renders on the processor alone. A cookie read through a map shader and the VDB filter stay on the processor.
- **XPU2 Rhea after a drag:** XPU2's picture comes in cell by cell from the centre of the view outwards, each cell fading in once done, so you can see XPU2 working. Rhea leaves one processor thread free for Modo, and no longer learns during drags, which made them heavier. After a big orbit around a scene of many subdivision surfaces, Rhea no longer spends 8-11 seconds preparing the scene again before XPU2 starts.
- **Render Animation: Keep environment background in the beauty.** Saved frames look as they render, the environment in the beauty, where it came out black behind an alpha.
- **Quicker previews:** the preview's pictures are made ready on every processor core, about 2.7x quicker during drags. MoonLightIPR no longer stalls for seconds after you let go of a drag, nor for up to 12 seconds during drags with motion blur off.
- **MoonLightIPR camera drags** no longer flash back to where they began when you let go.
- **MoonLightIPR** previews scenes whose textures are tiled, such as the **bedroom** from the asset library, where it said it could not preview the scene.
- **Motion blur** renders a mesh with subdivision, where it refused the render, with a notice.
- **MoonLightIPR** follows the scene's bounce settings as MoonRay does, past 8: light caught between surfaces, such as **water drops on a can**, no longer runs out and comes out black.
- **MoonShine:** an image node's header names its image. Shader Tree to MoonShine no longer hangs on a material of many stacked layers. The Bump node is no longer marked as not drawn by MoonLightIPR.
- **Render Settings:** Light Sampling and Light Quality say that with many lights, Adaptive at quality 0 is much faster.
- **Light Links, Emitters and Volumes** opens on the item selected in Modo.
- Switching **XPU2 RT engine** between Rhea and XPU2 starts XPU2 again with the new choice.
- **Radiance projection** draws no outlines; outlines come with the Vector gradient style.

**Install** the new kit and runtime together, then **Compile XPU2 Shaders** once more (MoonRay > XPU2): XPU2's graphics card programs changed.

## New in 0.6, the Pre-Production Checks update

0.6 is about **every setting working in every engine**.

**License change:** from 0.6, MoonRay for Modo, with MoonLightIPR, XPU2, XPU2 Rhea and Rhizome, is under the **Apache License 2.0** (it was MIT), the license MoonRay itself uses. Releases up to 0.5.7.1 stay under MIT. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

#### The checks
Parameter Soak Testing checks every setting in all three engines:
- an **End-to-End Property Wiring Audit**: each property, procedural channel, MoonShine connection and compositor node traced into MoonRay, XPU2 and MoonLightIPR;
- **Exhaustive Matrix / Combinatorial Testing**: each procedural setting alone and with what it waits on;
- a **Differential Rendering Regression Suite**: scenes rendered in all three and judged against each other, and against Modo where Modo draws it.

#### Modo's textures as Modo draws them
- The **Tiles** are laid by their own X and Y Repeats, and each tile is whole unless Regions is on.
- The **Waveforms** bend the value beneath them, as in Modo, where they were drawn as stripes.
- 13 textures that rendered black or wrong look as Modo draws them.
- **Solid procedural textures** on a floor at height 0 are no longer grainy in MoonRay.
- The **Process** texture follows its **Bias and Gain**, as Modo works them out.
- **Texture Locator projections** (Planar, Cubic, Cylindrical, Spherical, Front) are worked out at each point in MoonRay and XPU2: no seam on a spherical or cylindrical one, and true on a coarse mesh (a Source Override, on by default).

#### MoonShine graph editor
- Every Modo procedural is a **node** of its own, with Modo's settings under Modo's names: switches as switches, seeds and counts as whole numbers, choices as menus.
- Each **node shows a picture** of what it makes.
- **Double-click an image node's picture** to choose its image file.
- **View > Show Support For** marks what an engine does not draw.

#### Materials
- **Triplanar projection** works on surfaces in every engine, blended as Modo blends it.
- **Assign MoonRay Material (M)** lists the scene's materials and starts from the material's kind, numbered (DwaBaseMaterial (1)). A name already in use asks: Replace it, on its polygons and meshes too, or take the next number.
- **Shader Tree to MoonShine** and back no longer darken a material or stop on a Modo dialog.
- **Thin glass shadows** work on Shader Tree materials.
- The **Normal Map** node reads its image as linear data.

#### MoonRay
- **MoonRay shows the Camera Background**.
- **Cookie filters and IES lights** no longer turn the lit area black in MoonRay's vector and XPU modes.
- **8-bit textures** are read by the sRGB curve, as Modo reads them.
- All three are Source Overrides, on by default.

#### XPU2 and Rhea
- **Rhea's learning is off XPU2's render path**: it learns once when a frame ends instead of between XPU2's passes.
- XPU2 renders **pictures larger than 8 megapixels** itself (a 3000 × 3000 render went to MoonRay XPU), and **fur on a moving skin** with motion blur.
- A **Region** render settles along the region's border in XPU2, where the tiles there kept sampling.

#### MoonLightIPR
- Follows a MoonRay camera's Inside Out, Zenith Mode, pixel aspect and clipping planes, each lobe switch of a MoonRay light, and glass at Total bounces 0.
- A **USD Preview Surface** in the specular workflow reflects its Specular Color, as in MoonRay.
- The **Texture Manager** sets each texture's realtime size.
- A converted **Shader Tree material inside a masked group** keeps its specular in MoonLightIPR, where a can's label turned into a mirror.

#### Scenes
- **Displacement Tessellation** can follow Modo's own displaced meshes.
- A light left out of a **Light Link** is named in the notices.

#### Left for a later 0.6 point release
- Some Enhance: Modo texture settings are not followed yet (Full 3D, Regions, Mix, Repeats on some textures and a few more): each draws as at its default.
- Two accepted differences between the engines: very rough strong highlights, and an Ocean Plane's sun glint.

More in [What's new in 0.6](docs/WHATS_NEW_06.md), and the full record of the checks, with pictures of every suite in the three engines and what is still open, in [Parameter Soak Test results](docs/PARAMETER_SOAK_RESULTS.md).

## New in 0.5.7.1

Rhea's vector look while you drag, glass that renders through, and a faster XPU2 on older processors.

#### XPU2 and Rhea
- **Rhea's vector look**: while the camera moves, each object is drawn as one smooth gradient in its own colours, highlights going toward white and far surfaces fading lighter, with or without outlines. Once the camera rests it settles into Rhea's own colours over 3 seconds, and XPU2's picture comes in all at once, as soon as it covers the whole view.
- **Rhea learns while you drag**: the parts of the view it does not know yet are rendered briefly between drag steps, so places you drag past come back already learned.
- **Rhea style** (Preview Preferences): *Vector gradient*, each object a clean gradient of its own colours with black outlines at every distance, or *Radiance projection*, the light Rhea has learned as it is, its outlines greying with distance. Outlines are always drawn; a change shows at the next picture.
- **Rhea follows items you move** as it follows the camera, no longer flashes a coarse picture where it already knows the view, and its vector look no longer draws **white bands and steps on glossy floors** (a coffee maker's floor, a sea), which also comes out closer to XPU2's colours.
- **Draft** draws its outlines finely from the first picture, with no blocky first pass.
- **XPU2 on older processors**: on a processor without FMA (Intel before 2013's Haswell, AMD before 2012's Piledriver), XPU2's processor share renders about **2.3× faster**, and its picture matches the graphics card's far more closely: one maths step it took from Windows was slow there and slightly wrong.
- For engineers studying XPU2: **XPU2 Bench**, an app that checks XPU2 against MoonRay XPU and times them on about 200 test scenes it makes itself (`xpu2/interactive`).

#### Glass, textures and lights (all three engines)
- **Glass renders through** where Total bounces ran out: thick or layered glass (a glass teapot, a watch crystal over its dial) is no longer black inside, with little more render time.
- **Thin glass lets light through to its shadow**.
- **8-bit textures** stay 8-bit, as MoonRay itself keeps them: a quarter of the memory of the float textures before.
- All three are Source Overrides, on by default.

#### MoonLightIPR
- Lights surfaces through glass as MoonRay does (a watch's dial under its crystal was up to three times darker).
- Its **dark metals** (black anodized, gunmetal) reflect as MoonRay's, where they were up to a third darker.
- Its **denoised picture no longer lets noise back in** where glass, caustics or small lights are still noisy.
- Its **Render Animation and Playblast frames save about 2.5× faster**.

#### Cameras, lights and dragging
- A **MoonRay camera's lens** channels and the Modo camera's now follow each other, and a drag looking through a MoonRay camera moves the picture as it goes, as through a Modo camera.
- **Lights and MoonRay items dragged** are followed as quickly as meshes, and under XPU2 RT a light dragged is seen moving, not only once it is let go.

#### Fixes
- **Fewer crashes with realtime on** when converting a light, switching a Shader Tree layer's effect or changing the render camera.
- Realtime with motion blur no longer refuses to start after a Render Animation ("Motion blur cannot change visibility").
- A preview no longer stops with "Render unavailable: _settled() missing 1 required positional argument" (from the crash fix above).

**Install** the new kit and runtime together (MoonLightIPR's scene changed), and **Compile XPU2 Shaders once more**. More in [What's new in 0.5](docs/WHATS_NEW_05.md#new-in-0571).

## New in 0.5.7

Shader Tree to MoonShine and back, IES lights, and a sparser, faster Rhea.

#### Materials
- **Shader Tree to MoonShine** now moves every texture layer into the graph, as a **Modo Texture** node with the layer's own settings, and makes plain Modo materials MoonShine materials too, so the graph editor opens on all of them.
- **MoonShine to Shader Tree** (MoonRay menu) puts it all back, carrying changes made in the graph onto the layers.
- **Open MoonShine Graph Editor** opens the graph editor in a window of its own.

#### Lights
- **Photometric (IES) lights** shine with their profiles, and a light's own image colours its light.

#### XPU2 and Rhea
- **Rhea** keeps its light sparsely and smoothly, and is faster; XPU2's light fades in over it area by area.
- **Rhea outlines** (on by default) draw black outlines over its picture.

#### Fixes
- MoonLightIPR follows Metallic Color maps.
- UDIM sets show as sets.
- A mesh with polygons of no area no longer sends XPU2 to MoonRay XPU.

**Install** the new kit and runtime, and **Compile XPU2 Shaders once more**. More in [What's new in 0.5](docs/WHATS_NEW_05.md#new-in-057).

## New in 0.5.6.3

Textures out of Modo's memory, new graph nodes, and XPU2 shaders that compile in half the time.

#### Materials and textures
- **Shader Tree to MoonShine** (MoonRay menu) moves a scene's Shader Tree images into its materials' MoonShine graphs, which keep only their file paths, so Modo no longer holds the images; or opens a scene that way, so its textures never load into Modo.
- New graph nodes come with it: Modo Blend, Modo Procedural, projections, Vertex Map, Modo Mask, Drivers, Occlusion, Curvature and more.

#### Environments and cameras
- An HDRI faces the way Modo shows it (check HDRI Rotation in older scenes).
- Environment images work in any projection.
- Spherical cameras are no longer mirrored.

| Before | Now |
|---|---|
| ![A Spherical camera before: Modo's render (top) and MoonRay's (bottom), MoonRay's the mirror image](docs/images/spherical-camera-before.png) | ![A Spherical camera now: Modo's render (top) and MoonRay's (bottom), the same](docs/images/spherical-camera-after.png) |

#### Geometry
- Displacement adapts to the camera, follows Smooth Positions and keeps hard edges sharp.
- Modo's Blobs and Sprites render.

#### XPU2
- XPU2's shaders compile in half the memory and half the time, and its GPU renders are up to about 15% faster.
- Compile XPU2 Shaders.cmd compiles them with Modo closed.

**Install** the new kit and runtime, and **Compile XPU2 Shaders once more**. More in [What's new in 0.5](docs/WHATS_NEW_05.md#new-in-0563).

## New in 0.5.6.2

Glitter in MoonLightIPR, and glitter crashes fixed.

#### MoonLightIPR
- **Glitter**: MoonRay's metallic flakes in the GPU preview, each flake where MoonRay puts it, staying put on meshes that bend, and kept sparkling by Keep Metallic Flakes.

  ![Glitter paint on two balls and a gold cube: MoonRay (left) and MoonLightIPR (right), the same flakes in the same places](docs/images/moonlightipr-glitter.jpg)

#### Fixes
- Fine or dense glitter no longer crashes MoonRay's Vector and XPU renders.
- XPU2 keeps scenes with Limit Geometry Resolution on.
- A shadow catcher stays one when its material is edited in realtime.

**Install** the new kit and runtime; coming from 0.5.6.1 there is no need to compile XPU2 Shaders again. More, with pictures, in [What's new in 0.5](docs/WHATS_NEW_05.md#new-in-0562).

## New in 0.5.6.1

The Backplate, shadow catchers on any mesh, and sparkling metallic paint.

#### Compositing
- The **Backplate**: an HDRI and the photo shot with it, in one item, the photo seen behind the scene, in reflections and through glass, on a ground that catches the scene's shadows, and in Modo's viewport.
- **Shadow catchers** on any mesh, in every engine, seen through glass and in reflections too.
- Glass and cut-outs are see-through in the alpha.

#### Materials
- **Keep Metallic Flakes** keeps fine metallic paint sparkling through the denoiser.

| | |
|---|---|
| ![A ball over a plain ground (left, lit as any surface), the ground as a shadow catcher (middle: its colour exactly, darkened only by the shadow) and as a matte (right: the shadow alone in the alpha, laid over a checkerboard)](docs/images/shadow-catcher.png) | ![Paint, glass, thin glass, frosted glass, a half-present ball and a half-transmitting one, each laid over a checkerboard by its alpha: before (top), the glass as opaque as paint; now (bottom), see-through](docs/images/glass-alpha.png) |
| ![Blue and gold metallic paint at 4 samples: noisy, as denoised before (smooth, like plastic), with Keep Metallic Flakes, and a 144-sample reference](docs/images/keep-metallic-flakes.jpg) | ![The Channels viewport searching "clamp": the Render item lists MoonLightIPR's and MoonRay's Sample Clamp, Clamp From Bounce and Roughness Clamp](docs/images/render-settings-channels.png) |

#### Render Settings
- The Render Settings are channels of the Render item, found and keyed in the Channels viewport.

#### Also
- Cryptomatte ticks for XPU and XPU2, Rhea remembering what it has learned, spherical cameras, a Shader's visibility, stacked environments and front projection.
- MoonLightIPR's first preview after an install waits about half a minute, not one to two minutes.

**Install** the new runtime with it, and **Compile XPU2 Shaders once more**. More, with pictures, in [What's new in 0.5](docs/WHATS_NEW_05.md#new-in-0561).

## New in 0.5.6

XPU2 Rhea for dense scenes, clean EXR edges, and a tilt-shift camera.

#### XPU2 and Rhea
- **XPU2 Rhea**, the realtime part of MoonRay XPU2, keeps XPU2 smooth in any dense scene: a camera move starts at once from a biased render, made from the light XPU2 has already rendered on the surfaces, and becomes XPU2's unbiased render as its samples come in, without avoiding MoonRay's expensive shaders.
- With XPU2 RT follows drags, every step of a drag shows a picture too.
- XPU2 previews start sooner.

#### Output
- Renders saved as OpenEXR with alpha have clean edges in After Effects and Nuke.

#### MoonLightIPR
- Shows iridescence, bends clear coats as MoonRay does, and lights its Render as realtime under a large HDRI.

#### New
- A tilt-shift camera.
- **Links**, for meshes kept in .lxo files of their own, with stand-ins from the Asset Library.
- An Ocean Plane's waves, and your own sea planes', shown in the viewport.

#### Fixes
- Rigged meshes no longer slow MoonRay down.
- Modo's own UDIM sets render.
- Modo's evaluated geometry is displaced once.

**Install** the new runtime with it, and **Compile XPU2 Shaders once more**.

## New in 0.5.5.1.2

Draft View at interactive speed.

- Draft View draws at once and follows drags: an edit or a camera move shows in a fraction of a second, and moving an item or the camera is drawn while the mouse button is still held.
- Oceans no longer slow Draft down.

**Install**: only the kit changed. Coming from 0.5.5.1 or 0.5.5.1.1, there is no need to compile XPU2 Shaders again.

## New in 0.5.5.1.1

Two crashes fixed, and Shader Tree masks as in Modo.

#### Fixes
- Two crashes fixed: clicking a camera during a MoonLightIPR realtime preview, and quitting Modo after the asset library was opened.
- A soft Group Mask blends a material group into the one underneath without a white border, as in Modo.
- A surface with materials stacked in the Shader Tree is no longer rendered rounded.
- Show Handoff Tiles shows over renders only, not over realtime.

**Install**: only the kit changed. Coming from 0.5.5.1, there is no need to compile XPU2 Shaders again.

## New in 0.5.5.1

Batch scene conversion, buffer choices, and more of Modo rendered as Modo does.

#### Rendering and output
- **Convert LXO to RDL** turns the scene open now, or whole folders of scenes, into MoonRay scenes in the background.
- Render Animation chooses its engine.
- Render Settings decide which buffers render, for XPU and XPU2 and for MoonLightIPR, with Alpha alone ticked in a new scene.

#### MoonLightIPR
- Follows drags if you like, keeps its alpha in animation frames and through depth of field, lays a MoonRay light's picture as MoonRay does, and lets a material cover the bumps below it.

#### As in Modo
- Procedural bumps, Shader Tree groups masked to a Group, and orthographic cameras now render as in Modo.

#### XPU2
- Renders scenes with many large textures to the end.
- Previews of any size show as they render.
- Show Handoff Tiles shows where XPU2 hands work over.

**Install** both ZIPs (or the .lpk), then Compile XPU2 Shaders again.

## New in 0.5.5

Heavy scenes start in seconds, and the Ocean Plane.

#### Speed
- Heavy scenes start again in seconds, even after Modo restarts: the kit and XPU2 keep what they read in the Cache folder, and Stop keeps the renderer loaded for the next Start.
- Procedural textures and layered skies are made far faster.

#### XPU2
- A stopped XPU2 preview keeps its picture.
- XPU2 renders more scenes itself: instanced seas, displaced instances that change shape, missing textures and deep EXRs, with Safe Denoising's Pause and Continue.

#### Motion blur
- Motion blur follows the camera you render through, in every engine.
- MoonLightIPR shows fast-turning parts where they stand at the frame.
- Replicators blur along their particles.

#### Oceans
- The **Ocean Plane** puts a sea to the horizon in one step, with cascades, a swell, glowing crests and no more black patches in MoonRay and XPU2.

**Install** both ZIPs (or the .lpk), then Compile XPU2 Shaders again.

## New in 0.5.4.3.1

Faster Rhizome exports, oceans that match, and a colour picker in the graph editor.

#### Rhizome
- Exports heavy scenes in seconds rather than minutes, and its nodes render on the processor when their graphics card cannot.
- The installation guide sets Rhizome up with the kit on every machine or with headless nodes.

#### Oceans
- Ocean's small waves look the same in MoonRay and XPU2 as in MoonLightIPR.
- Oceans work in realtime and in instanced seas again.

#### Graph editor
- Has its own colour picker, and keeps a connected input's connection when its number is edited.

  ![The graph editor's colour picker](docs/images/colour-picker.webp)

**Install** both ZIPs (or the .lpk); the XPU2 shaders need no new compile.

## New in 0.5.4.3

Oceans in the MoonShine graph, and the graph editor in a viewport.

#### Oceans
- **Ocean and Ocean Foam** nodes in the MoonShine graph: Tessendorf's FFT waves, the same sea in MoonRay, XPU2 and MoonLightIPR, with an "Ocean at sunset" demo in the asset library.

  ![An ocean in the MoonShine graph, rendered by XPU2](docs/images/ocean-graph.webp)

#### Workflow
- The graph editor docked in a Modo viewport.
- Solo in the preview.

#### Output
- Cryptomatte kept exact beside a lossy EXR.
- Denoised fur keeps a share of its detail.

#### XPU2
- XPU2's light path AOVs match on either device.
- Cards older than an RTX 20 series are left to the processor, Rhizome nodes too.

**Install** both ZIPs (or the .lpk) and run Compile XPU2 Shaders again.

## New in 0.5.4.2

A hotfix for Render Settings > Camera Background with MoonRay's EnvLight.

- Black, Solid color and Image now hide an EnvLight from the camera too, which still lights the scene.
- They stay behind an EnvLight that replaces Modo's environments, where the background came out black.

**Install**: kit only. 0.5.4.1 users can unpack just the kit ZIP.

## New in 0.5.4.1

A hotfix for MoonLightIPR and realtime.

#### MoonLightIPR
- Follows an environment's visibility switches (Visible to Camera, Indirect, Reflection and Refraction Rays) and a MoonRay light's diffuse, glossy and mirror visibility.
- Renders solid colour backgrounds, whose scene failed to load.

#### Realtime
- Shows the buffer you look at, not only the beauty.
- Closing a scene switches RT off.

**Install**: it uses 0.5.4's runtime with MoonLightIPR's engine updated. Install both ZIPs (or the .lpk); the XPU2 shaders need no new compile.

## New in 0.5.4

Rendering across machines, and Modo's Processing textures.

#### Rhizome
- **Rhizome** renders a frame or a range with XPU2 on every machine running a Rhizome node, with no render server (MoonRay > Rhizome: Decentralized Rendering; Windows only).

  ![The Rhizome window in Modo: two frames rendered on the swarm by two nodes, the master's log showing the audit and each node's share](docs/images/rhizome-window.png)

#### Textures
- Modo's **Processing textures** render in MoonRay, XPU2 and MoonLightIPR: the Gradient's inputs, Occlusion, Variation, Tension and Process.
- 16K textures stay on XPU2.

#### MoonLightIPR
- Gathers AOVs for motion graphics (light passes, a shadow matte, motion vectors) and exports them.
- Has its own firefly clamps and Roughness Clamp, and renders with the Render button.

#### Rendering
- Scenes render **headless**, with MoonRay or XPU2, from the command line.
- Render missing frames continues a sequence.
- Convert to MoonRay Rect Light turns an area light into MoonRay's own.

**Install**: it comes with a new runtime. Install it, and **Compile XPU2 Shaders once more**. The full list is in [What's new in 0.5](docs/WHATS_NEW_05.md).

## New in 0.5.3.2

Fire, fluids and faster volumes: VDB fire from temperature grids and in its colours, VDB and Alembic sequences, imported Alembic fluids with motion blur, Scene Proxies with their own materials, and a cleaner, quicker MoonLightIPR. It comes with a new runtime: install it, and **Compile XPU2 Shaders once more**. The full list is in [What's new in 0.5](docs/WHATS_NEW_05.md).

- **Edits that change nothing leave realtime alone**: a value entered as it already is, in the graph editor or a MoonRay material's Properties (0 where it was 0, 0.3 where it was 0.30000000000000004), and Schematic work (workspaces, nodes added, moved or taken out) no longer start MoonLightIPR or XPU2's realtime again, nor read the scene whole.
- **One resolution for every realtime preview**: Preview Preferences' Realtime preview resolution now goes down to 1/8 and 1/16 of the render's, and MoonRay LS renders at it as MoonLightIPR and RT do. LS's own Width limit is gone, under which a tall picture stayed tall.
- **EV and gamma by dragging**: press anywhere on the preview window's EV or gamma field, its number or its arrows, and drag right or up for more, left or down for less; Ctrl for fine steps, Shift for coarse. A click on an arrow steps once; a click on the number lets you type. The picture follows exposure as it changes, where holding an arrow showed nothing until it stopped. The MoonShine graph's numbers drag the same way (a tester's report: their steps were 0.1 only, and the two arrows a few pixels apart): Ctrl drags in hundredths, and one drag is one undo.
- **MoonLightIPR clears its noise sooner**: the preview draws its samples from [OpenQMC](https://github.com/AcademySoftwareFoundation/openqmc), the Academy Software Foundation's sampling library, so each pixel's samples spread evenly instead of by chance. For the same noise it needs about half the samples where the light comes from lamps, an environment or fog, and fewer on VDB fog, hair, depth of field and glass. A sample takes up to about a tenth longer; the cleared picture is unchanged.
- **RT goes off after a MoonLightIPR Playblast**: once its frames are done, or it is stopped, RT says Off and one press follows the scene again. It stayed On with nothing updating until another engine was chosen.
- **Select a material from the picture**: right-click a surface in the preview window and choose Select Material Here: the material it wears is selected in Modo, found as Focus Here finds a surface's distance.
- **Toon lines in a colour, with their own alpha** (issue 134): a Toon filter's Ink Color draws its lines in any colour, the Compositor's Ink Lines node lays them over a picture, and lines saved or rendered alone keep their own alpha. A MoonRay Source Override, on by default.

  ![Toon lines in a colour over the shading](docs/images/toon-ink-color.png)

- **Toon lines smoothed**: outlines no longer step with the pixel grid. A MoonRay Source Override, on by default.

  ![Toon outlines smoothed along their direction](docs/images/toon-smooth-lines.png)

- **VDB fire from temperature or flames grids**: a VDB whose emission grid holds single values, as EmberGen, Houdini and Blender write fire, now glows in MoonRay, XPU2 and MoonLightIPR, coloured by the VDB volume's incandescence gain mult. MoonRay refused such a grid and left the whole VDB out. A MoonRay Source Override, on by default.

  ![JangaFX's free EmberGen explosion glowing from its flames grid: MoonRay left, XPU2's graphics card right](docs/images/vdb-fire-flames-grid.png)

- **Alembic fluids and other changing meshes**: set an object's Geometry file (production settings) to an .abc, and the kit reads its meshes itself each frame, even ones whose points and faces change, as a fluid mesher's do (Modo's own loader shows one frame of those), blurred along the file's velocities. A mesh that changes during the shutter no longer stops a render with "Motion blur requires stable topology".
- **VDB sequences**: untick a VDB shape's static (now beside its file) and the numbered files beside the one you chose (fire_1.vdb, fire_2.vdb...) play with the timeline, with a frame offset, and the volume hidden or held outside its frames.

  ![The EmberGen explosion as a VDB sequence, coloured by its temperature: frames 20, 45, 70 and 100, rendered on XPU2's graphics card](docs/images/vdb-fire-sequence.png)

- **Scene Proxies render with their own materials**: each proxy's geometry once, where it stands, shaded by the scene file it loads, as Modo renders it. Modo may crash as it quits with such a scene still open (Modo's own; your work and settings are kept).
- **Imported Alembic fluids blur**: a mesh brought in with File > Import of an .abc renders from the file itself, its own points and faces at each frame, blurred along the file's velocities. Modo's own import stretched one fixed mesh and had no velocities to blur a fluid mesher's mesh with.

  ![A fluid mesher's Alembic mesh at frames 90, 120, 150 and 180, its faces changing every frame, its drops blurred along the file's velocities, rendered on XPU2's graphics card](docs/images/alembic-fluid-frames.png)

- **VDB fire coloured by its temperature**: turn on a VDB shape's blackbody colour and choose its temperature grid as the emission grid: the fire glows deep red where it is cool, orange, then yellow-white where it is hottest, with kelvin at 1 to make it hotter or cooler. In MoonRay, XPU2 and MoonLightIPR. A MoonRay Source Override, on by default.

  ![The EmberGen explosion coloured by its temperature grid, rendered on XPU2's graphics card](docs/images/vdb-fire-blackbody.png)

- **MoonLightIPR keeps a VDB fire's colour**: an orange incandescence no longer glows white in the preview.
- **Glowing fog from maps on XPU2's graphics card**: a volume whose glow or colour comes from procedural maps (a gradient, a noise) renders on the card instead of the processor. Maps that read image files still glow on the processor.

  ![A fog box glowing orange to blue from a gradient map, rendered on XPU2's graphics card](docs/images/xpu2-mapped-glow.png)

- **Volumes render faster in XPU2**: VDB clouds and glowing fog render in about two thirds of the time on the graphics card, with the same picture.
- **A smaller XPU2 shader compile, with a memory meter**: Compile XPU2 Shaders takes 8 to 15 minutes and well under 12 GB, where it could climb past 40 GB. Preferences shows the free memory beside the button (enough, tight or not enough); the compile needs about 8 GB free to begin and stops itself before memory runs out.

## New in 0.5.3.1

A release of fixes and speed for scenes as Modo makes them: mesh lights, fur, checkers and heavy scenes, with a new runtime: install it, and **Compile XPU2 Shaders once more**. The full list is in [What's new in 0.5](docs/WHATS_NEW_05.md).

- **Mesh lights render as in Modo in every engine**: a Prototype's n-gons, or quads beside triangles, shine in their own shape in MoonRay and XPU2; a mesh emitting by its Object controls lights again; the shown Prototype is the light, not also a grey surface over it; a hidden Prototype gives no light, as in Modo. MoonLightIPR shows a Mesh Light that is Visible to Camera, and shines from the polygons' front only, as Modo and MoonRay do.

  ![Two Mesh Lights, a square and an octagon beside a quad and a triangle, lighting a ball: Modo, MoonRay, XPU2 and MoonLightIPR](docs/images/mesh-lights-engines.jpg)

- **A mesh light hidden from the camera still shows in reflections**: with Object controls' camera appearance at Hidden, other surfaces reflect the light cleanly, not blotched with the mesh's grey; MoonLightIPR follows that setting too.
- **Glowing volumes render on XPU2's graphics card**: a fog that glows (a MoonRay volume's emission) or a VDB fire (its emission grid) renders on the card with the rest of the scene, lighting the surfaces and the fog around it; before, one glowing volume sent the whole scene to the processor. Compile XPU2 Shaders once more after installing.
- **Bump node in the MoonShine graph**: under Normals and bump, a Bump node turns a greyscale height image into the material's normal, as a Shader Tree Bump layer does; Amplitude is how high white stands, in scene units. In every engine; a MoonRay Source Override (Bump node in MoonShine graphs), on by default.
- **Realtime preview resolution as a share of the render's**: Full, 1/2, 1/3 or 1/4 in Preview Preferences, in place of a width in pixels, under which a tall picture could stay at full size. A width chosen before becomes the nearest share.
- **Exported Cryptomattes open as Cryptomattes**: Export AOVs saves each with its mattes' names (CryptoObject, CryptoMaterial) and the header readers need, so Photoshop (with ProEXR or Exr-IO), Nuke and Fusion pick its mattes; several in one multilayer EXR no longer clash. Object and material Cryptomattes render together again (since 0.5.2.1 the kit refused them).
- **Checkers placed as in Modo**: a Checker's squares, through its texture locator, are the size, angle and colour Modo gives them in every engine (they were twice as large and turned).
- **A missing UV map is a notice, not a failed render**: a material whose texture reads a UV map the mesh has not (one set up on another mesh) rendered nothing, with "missing UV values"; those polygons now render with the map at 0, and a notice names the mesh, the map and the material.
- **PBR validity in Preview Preferences** too, the same switch as in Modo's Preferences.
- **Realtime with standard XPU: Off, On the processor or On the graphics card**: RT with the standard MoonRay XPU can now render on the card too, in Modo's Preferences and Preview Preferences alike.

  ![Preview Preferences: Realtime with standard XPU, and PBR validity under Diagnostics](docs/images/preview-preferences-realtime-xpu.png)

- **Heavy scenes start much sooner**: a 1.5-million-polygon car's first realtime picture came after about 2 min 20 s of preparing; it now comes in about 16 s. Smoothing by each material's smoothing angle is done in the kit's native code on all processor threads, Cryptomatte by material no longer hashes every polygon, and the mesh reader no longer makes Python lists of every point. Meshes of any size now take their material's Modo smoothing angle.
- **A scene's first realtime run is much quicker**: environment images are shrunk straight from the file, side by side (the car's three HDRs: 85 s to 15 s), and meshes whose textures lay out their own UVs, or whose materials use different UV maps, are read whole. Grey environment images are no longer black. An environment's layers are laid over one another in the kit's native code (the car's: 10 s to nothing), every mesh is read by the native adapter, and a mesh missing a UV map its texture reads is read whole too, with its notice (the car's reading: 7.1 s to 3.2 s).
- **Fur guides**: a Fur material's guides are followed in every engine, from curves on the fur's own mesh wearing its material or from a guide item, in Modo's modes: Direction, Direction + Length, Shape, Range and Clump, with Guide Range and Guide Length.
- **Fur vector and width maps**: a Fur material's Vector VMap grows each fibre along its vector, as long as it is (none where it is nothing), and its width map thins the fibres by its weight, in every engine.
- **Weight and colour maps, and creases, read at once**: a mesh's weight, RGB and RGBA maps, and a subdivided mesh's Subdivision weights, are read in the kit's native code in one call, not a point or an edge at a time (a mesh of 21,600 polygons and six maps: 1 s to 0.08 s; its creases: 0.3 s to 0.05 s). Planar, cubic, cylindrical and spherical texture projections are worked out there too (a mesh of 359,400 faces: 6 s to 0.5 s). Hair grown from guides is shaped there too, its scalp read at once and its strands kept as the grower made them (30,000 strands on a 399,000-triangle scalp: the scene read 8.4 s to 3 s, MoonLightIPR's packing 1.2 s to 0.1 s).

## New in 0.5.3

A release for its lighter use of memory and XPU2 on several devices, with a new runtime: install it, and **Compile XPU2 Shaders once more**. The full list is in [What's new in 0.5](docs/WHATS_NEW_05.md).

- **Look-dev is lighter on Modo**: graph editor changes no longer re-read the whole scene, hidden meshes' materials are left alone, and Low Value, High Value, gamma, brightness and contrast change without reloading the scene.
- **Wired inputs are locked in Properties**, and **a material node's inputs fold into groups** (Diffuse, Specular, Clearcoat ...), connected ones always shown.

  ![A DwaBaseMaterial node with Diffuse open and its other groups folded, beside the same groups in Properties](docs/images/graph-editor-groups.webp)

- **A material's lists come up quicker** in Properties and the graph editor, **switching networks keeps the graph editor open**, and **Remove Network** removes another material's network or a loose one, after asking.
- **A cookie light filter renders in XPU2**, at XPU2's speed, where it sent the whole render to MoonRay's slow scalar mode.
- **A bokeh image turns bokeh on**, and the dw camera fields Modo's camera drives are greyed while it does.

  ![Lights far out of focus through a hexagonal bokeh image, MoonRay left and XPU2 right](docs/images/xpu2-bokeh-image.jpg)

- **XPU2 needs a third of the texture memory**: a scene with a few 8K maps that went into texture overflow mode now holds 1.4 GB of textures on the graphics card, not 4 GB, with the same picture. **XPU2 also holds less of the card**: a scene with grass peaked at 9.7 GB rather than 10.9 GB (8.7 GB without subsurface).

  ![Grass, a crop at full size: XPU2 holding its textures in floats on the left, in a third of the memory on the right](docs/images/xpu2-texture-memory-grass.jpg)

- **Depth of field in XPU2 has even grain**: a light far out of focus showed a lattice inside its bokeh disc; the lens samples now have an order of their own and every sample sequence is Owen-scrambled, so the noise is MoonRay's kind.
- **A sliver triangle no longer sends an XPU2 frame to MoonRay**: a hit on a triangle too thin for its normal in single precision failed the sample, and with it the whole frame. The grass scene fell back to MoonRay every time on the processor alone and now and then with the graphics card.
- **XPU2 uses every graphics card and every processor**: a second or third NVIDIA card renders the same picture alongside the first, and a machine with more than 64 threads uses them all. A card that can't run OptiX's denoiser hands realtime denoising to one that can, or to Open Image Denoise on the processor. Tested in simulation only, as we have one card here.
- **Device Management**: under XPU2 in Preferences > MoonRay, lists the processor and every NVIDIA card XPU2 finds, each with its own switch, and compiles XPU2's shaders for each kind of card that is not up to date: a new kind of card shows as Out of date, naming it, and only it is compiled. It replaces the Devices choice on the XPU2 page.
- **XPU2 knows NUMA**: on two-socket workstations and many-die processors (Threadripper, EPYC, Xeons with Sub-NUMA Clustering), XPU2 puts its workers on every node, feeds each card from the node nearest it, and keeps texture tiles in the memory of the node that reads them. A node that runs short moves its tiles to another before letting any go. On a one-socket machine nothing changes. Tested in simulation only.
- **VDB volumes render on XPU2's graphics card**: a VDB cloud that did not glow was handed sample by sample to the processor; the card now samples its grids itself and marches it without a table of steps, about five times faster on a test cloud with the same picture. Glowing VDBs still render on the processor.
- **Mirrored meshes face outward**: a mesh with a negative scale and normals of its own rendered black in MoonRay and XPU2 (MoonRay's own behaviour), and one without them slightly wrong; a new MoonRay Source Override, on by default, turns them outward.
- **The graph editor does not restart the preview for nothing**: moving a node, or adding one wired to nothing, no longer renders the picture again.
- **A dw material's own roughness in MoonLightIPR**: a dw Metal or Base material's roughness was taken from Modo's Material Ref tab; it is now the material's own.
- **The MoonRay Widget renders with XPU2** (whatever the preview's choice), at the size it is shown, with 1024, 2048 or 4096 samples, and a **Scale** to size the ball in scene units for curvature and other procedurals.
- **A dwVdbVolume takes its VDB file**: adding one asks for the file, and its form has Load VDB File; the VDB shape that shows it is made for it.
- **PBR validity**, a diagnostic in Preferences > MoonRay > Renderer > Diagnostics: while it is on, MoonRay XPU's and XPU2's renders hold MoonRay's PBR validity output in place of the standard outputs, and the preview window shows it. Green is a plausible material, red one out of range, yellow in between: here the dragon's bright orange is just above the brightest plausible albedo. Off, the standard outputs come back.

  ![The dragon test scene, its beauty on the left and its PBR validity on the right: the floor green, the dragon yellow](docs/images/pbr-validity-dragon.jpg)

- **Realtime with MoonRay XPU, on the processor**: an opt-in in Preferences > MoonRay > XPU; with XPU2 off, RT then follows the scene with MoonRay and MoonRay LS.
- **After XPU2 hands a scene to MoonRay XPU**, MoonRay's sampling settings are no longer greyed: they are the ones used.
- **Modo no longer crashes as it quits**: with a graph editor open, or once the preview window or a material's properties had been used, Modo could end with an error on the way out. The kit no longer looks through all of Modo's windows to find its own, puts its open windows away first, and lets go of its scene listener properly.
- **Modo's Mesh Lights shine**: a Mesh Light gave no light in MoonRay, XPU2 or MoonLightIPR. It now shines from its Prototype mesh, shown or hidden, placed by the prototype or by the light as Use Prototype Transform says, with its radiance and colour, and seen by the camera when Visible to Camera is on.
- **Alembic streams in**: a file loaded as Alembic Streaming Meshes (Modo's Alembic Mesh items) now renders, moving over time and with motion blur, as files loaded as Modo meshes with streaming deformers already did. Alembic Curves and Point Clouds take the same path, though untested.
- **An environment no longer renders red**: a grey environment, saved as one channel since the texture memory work, lit the scene red in MoonRay and XPU2; images that light the scene keep three channels.

## New in 0.5.2.2

A hotfix to the kit alone: the runtime of 0.5.2.1 stays. The full list is in [What's new in 0.5](docs/WHATS_NEW_05.md).

- **Smart Render and Safe Denoising follow the renderer chosen:** switching Preferences > MoonRay > XPU2 to MoonRay XPU makes them editable at once, and they work in Vector and Scalar mode whichever renderer is chosen. Smart Render chosen with the Denoiser off sets one: OptiX with an NVIDIA graphics card, Open Image Denoise without.
- **Render over a draft renders at the first press**, where it had to be pressed again once Draft's lines were done.

## New in 0.5.2.1

A hotfix, with a new runtime ZIP: install both, and Compile XPU2 Shaders once more. The full list is in [What's new in 0.5](docs/WHATS_NEW_05.md).

- **XPU2 needs about half the graphics card's memory:** a simple scene went from about 11 GB to 4.5 GB, at the same speed and with the same picture, so XPU2 runs on smaller graphics cards.
- **Moving subdivision surfaces render in XPU2:** a moving mesh with adaptive subdivision, and copies of a subdivision mesh that changes shape during the shutter, no longer send the scene to MoonRay XPU.
- **Playblasts render flat out**, each frame as fast as the graphics card can.
- **dw Perspective and Orthographic cameras use the Modo camera's lens**, edited in the camera's own tabs.
- **Saved pictures keep their alpha:** Save Image and Export AOVs save the Beauty and the Denoised Beauty with it, and Export AOVs can save one multilayer OpenEXR.
- **A file in your Windows PATH no longer stops MoonRay**, where every preview and scene load failed with "directory iterator cannot open directory".

## New in 0.5.2

A hotfix, with a new runtime ZIP: install both, and Compile XPU2 Shaders once more. The full list is in [What's new in 0.5](docs/WHATS_NEW_05.md).

- **XPU2 renders Modo's procedural textures worked out through the object**, Enhance: Modo's patterns among them, with the patterns MoonRay and MoonLightIPR share. Such a scene used to go to MoonRay XPU.
- **Scenes with Modo's fur render in XPU2**: they stopped with "No Attribute named 'vertex_list_1'" and went to MoonRay XPU.
- **XPU2 renders moving objects on the GPU:** moving meshes, subdivision surfaces, instances, curves, fog and any number of moving lights, and points whether moving or still. Test scenes finished about 2.6 to 8.5 times sooner; a scene with nothing moving takes about 2 to 3% longer.
- **Render Animation and Render to a File render with XPU2**, each picture shown in the preview as it comes. **Render has motion blur**, from Render Settings or the Modo camera, and XPU2 realtime has it as a Preview Preference.
- **Alpha reaches every file that can hold it:** a denoised EXR, and a PNG, TIFF or Targa saved from a render. In those three, **soft edges no longer flare** in front of a visible environment.
- **Frames as JPEG, PNG, TIFF or Targa alone**, denoised when the render is. Denoised and composite frames keep their number last, frame digits are yours to choose, and several sequences can share a folder.
- **MoonRay cameras no longer render black up close**, and a new one starts where the render camera stands.
- **Round lights under an unevenly scaled parent stay on** and stay round, with a notice, in every engine.
- **The Environment background output has its picture.** A new MoonRay Source Override, on by default.
- **Fog no longer goes missing from XPU2's CPU samples**, and XPU2 no longer stalls on a second motion-blurred picture.
- **In the graph editor:** the marquee starts at once, and hues and angles have a slider. **In the compositor:** sliders on Blur, Glow, Sharpen and Median radius and Vignette.
- **Playblasts show motion blur**, Realtime Sample % starts at 30%, and notices name more of what is left out.

## New in 0.5.1

A hotfix, with a new runtime ZIP: install both, and Compile XPU2 Shaders once more. The full list is in [What's new in 0.5](docs/WHATS_NEW_05.md).

- **XPU2 fixes:** Subsurface Samples above 4, Material Samples of any count and Gaussian, Triangle and Blackman-Harris filters render. Render gives the samples you set, its progress climbing steadily, so a scene with heavy textures takes longer than it did, with a cleaner picture. A scene XPU2 hands to MoonRay XPU keeps its geometry.
- **Texture overflow mode:** where a scene runs out of memory as it loads, XPU2 compresses its textures, then makes them smaller if it must, and the preview says so.
- **Realtime on a heavy scene:** a first picture in seconds, and back in under a second after a mesh's detail is cut anew.
- **Weight Map Texture layers render**, in MoonRay, XPU2 and MoonLightIPR. Gradient and Curvature layers no longer stop halfway.
- **Multi-part EXRs**, by choice, and EXR channels by standard names.
- **MoonLightIPR's subsurface** follows a material's chosen model, and its colour is much closer to MoonRay's. Subdivided meshes no longer stretch its textures.
- **Glitter no longer turns a material pink.** Toon lines come out whole, and the Toon filter's Output Mode works under XPU2.
- **Automatic Presence Shadows** (Preferences > MoonRay > Renderer, off unless chosen): a label's cut-out parts no longer shade what lies under them.
- **In the graph editor:** presets, Samples for the material widget, and colours that match Modo's form. A Car paint material in the library.
- **Realtime Sample %** in the preview's preferences as well as Render Settings, and a build number in the About window.

## New in 0.5

A pre-production release, with a new runtime ZIP: install both. The full list is in [What's new in 0.5](docs/WHATS_NEW_05.md).

- **MoonRay XPU2**, the default GPU renderer for previews (MoonRay XPU is still a choice in Preferences > MoonRay > XPU2). Compile its shaders once on that page; its settings are in Render Settings > XPU2 Sampling, and realtime takes up camera, object and light changes at once.
- **Realtime that keeps up**: after the first reading the scene is never read whole again, and heavy scenes start much sooner.
- **A Scene cache** (Preferences): a prepared scene opens faster the next time.
- **Modo's procedural textures through the object**, with no baking and no UVs: Noise, Cellular, Checker, Grid, Dots, Wood, Weave, Ripples, Gabor and Poisson, and 145 of Modo's Enhance textures, in MoonRay and MoonLightIPR. Curvature and Wireframe too.
- **Modo's light volumetrics and environment fog** render.
- **Displacement follows Modo's Displacement Rate**, with far less geometry where a mesh is small on screen.
- **MoonLightIPR starts in seconds**, follows an edit at once, and matches MoonRay's brightness for lights that are not normalized.
- **MoonRay lights take the Scale tool**: width, height and radius follow the scale.
- **Cleaner denoising**, Toon lines apart from the shading, area lights seen by the camera, shadow rays in Light Links, and N-gons triangulated cleanly.

## New in 0.4.3.1

A hotfix: the kit alone changed (with its geometry adapter); the 0.4.3 runtime is the same.

- **Adding geometry while MoonLightIPR follows the scene no longer stops or freezes it.** Turning realtime on could wait on Modo without end (while Modo's colour picker was open, for one).
- **Modo's fur renders with Modo evaluated geometry**, where it stopped the render with "Polygon indices failed". Under motion blur in the preview, fur that cannot be followed through the shutter is shown still, with a notice.
- **Assign MoonRay Material on a whole mesh tags its polygons**, as Modo's Polygon Set Material does: its item mask slowed a large scene's preview to seconds an edit. Polygons made in the mesh later keep the tag they are made with.
- **Large scenes read faster**: Modo's texture projections are worked out several times faster and kept between readings (a test scene with fur and a 324,706-face mesh, 45 s to 13 s, then under 2 s an edit), and moving an item with fur on it is followed at once.

## New in 0.4.3

A critical performance update, with a new runtime ZIP: install both. The full list, with pictures, is in [What's new](docs/WHATS_NEW_04.md).

- **Scenes load far faster before a render starts**, in MoonRay and in MoonLightIPR: a mesh's long lists go to MoonRay in its own binary scene format, the geometry adapter joins the pieces Modo's render cache hands over into one per surface, and what was read of the scene is kept from one reading to the next. On a test interior, getting MoonRay ready went from about 107 seconds to 18.
- **Low-latency rendering**: MoonRay runs below Modo's priority and leaves a processor thread free, so Modo stays quick to use while it renders.
- **MoonLightIPR saves power**: it stops once the picture is clean, spreads a render over a few seconds, and no longer starts again for a change of frame alone.
- **MoonLightIPR draws more of a scene**: displacement (Shader Tree layers and every displacement node), stencils, light links, and a material stack's rows with their own shine.
- **Modo's materials nearer Modo's** in MoonRay: Shader Tree displacement and stencils, Principled sheen and highlights, anisotropy's strength, tinted and rough glass, and masks checked against Modo's renders.
- **Fixes**: replicators with motion blur, RDLB export leaving only what was asked for, a missing light picture left out with a notice.

## New in 0.4.2

0.4.2 came with a new runtime ZIP.

- **MoonRay's display filters** (all 18), **pixel filters**, **time per pixel**, **visibility** and **primitive attribute** outputs.
- **The compositor builds itself from passes or light groups**, takes a mask on its colour nodes, and runs on the graphics card.
- **Cryptomatte**: pick mattes in the preview, names and IDs on objects and materials, a Cryptomatte node, fog with mattes of its own.
- **MoonRay's cameras are Modo cameras**: looked through in the viewport with Modo's gate; a Modo camera converts in place; a Camera Sequence; stereo and overscan from Modo's camera.
- **Export as MoonRay Scene** (RDLA, RDLB or both), and more of a MoonRay scene comes in on import.
- **MoonLightIPR**: velvet, motion blur on by default, MoonRay's cameras, hair toon and fog; faster on most scenes.
- **Saving pictures**: PNG, JPEG, TIFF and Targa besides OpenEXR, a new Export AOVs window, and EXR compression.
- **Modo's own light linking reaches MoonRay**, HDRI environments turn quickly and match Modo, and glitter works in reference space.
- **Eleven MoonRay Source Overrides**: fixes to MoonRay's own source, each a checkbox in Preferences, on by default.
- **Colour**: an ACES 2.0 view beside ACES 1.3, and ACEScg scenes that render and look right.

## New in 0.4.1

- **MoonRay's toon material** starts as a toon material, and MoonLightIPR draws it.
- **Ramps are edited with the mouse**, and a material's ramp shows in the preview as you edit it.
- **The scene importer can import into a new scene**, and has a Close button.
- **Color management follows Modo's system preferences**, and what you choose in MoonRay is remembered.
- **MoonRay LS** shows and renders the beauty alone.

![A toon material, MoonRay left and MoonLightIPR right](docs/images/moonlightipr-toon.jpg)

*A toon material: MoonRay (left), MoonLightIPR (right).*

## New in 0.4

The full list, with pictures, is in [What's new in 0.4, 0.4.1 and 0.4.2](docs/WHATS_NEW_04.md).

**The preview window**

- **Three engines**: **MoonRay** for the full render; **MoonRay LS** for a quick low-sample render; **MoonLightIPR**, which updates after each edit once you press **RT Off** to switch realtime on.
- **Smart Render**: MoonRay stops by itself once the picture is clean enough for the denoiser, and denoises it.
- **Important Parts First**: the buckets with the most detail render before the plain ones.
- **Stop keeps a whole picture**, and **Denoised Beauty just works**: choose it in the buffer list.
- **The preview follows Modo's color management** by default, and names the view and LUT at the foot of the window.
- **Draft** redraws in about a third of a second after a move, and follows the scene by itself.

<img width="1299" height="883" alt="image" src="https://github.com/user-attachments/assets/2bcfd060-1089-4521-8469-5eef93aaf094" />

*MoonLightIPR activated. Paper Cheetah model by Raphael Tobar/Genoma*

**New tools**

- **Compositor**: a node graph over a finished render's buffers, in Options > Compositor. Nothing is rendered again.
- **MoonLightIPR Playblast**: renders an animation on the graphics card and plays it back.
- **File > Open reads MoonRay scenes** (`.rdla`, `.rdlb`), of any size.

![The compositor](docs/images/compositor-editor.png)

*The compositor: the beauty graded, given a vignette and sharpened.*

**Closer to Modo**

- **Modo fur without a limit**: every fibre Modo would grow, each as thick as the Fur material says.
- **Keep Fine Detail** when denoising: fur, hair and curves stay sharp over a denoised surface.
- **Bump and normal images show on subdivision surfaces**; an image layer's **Low Value and High Value** are followed.
- **Cellular, Wood, Weave and Ripples** layers render.
- **Hidden items stay hidden**: an item, or a light's material, with its eye off does not render.
- **MoonLightIPR is much closer to MoonRay** on layered materials, glass, coats and subsurface.

![Stopped the new way: an even picture](docs/images/stop-after-drain.png)

*Stopped part way: MoonRay finishes the tiles it is on, so nothing is left dark or blocky.*

## From 0.3.51

The full list is in [What's new in 0.3.51](docs/WHATS_NEW_0351.md).

**The preview window**

- **Draft**: the scene as clean outlines, with nothing rendered until you press **Region** and drag. Then only that part is rendered, among the lines.
- **Region** is a button you drag with; **R, G, B, A** show one channel; a **colour probe** follows the pointer; **EV** and **Gamma** reset with a click.
- **Export AOVs as Images** from the picture's right-click menu.

![Draft with a region rendered among the lines](docs/images/preview-draft-region.png)

*Draft, with a region rendered among the lines.*

**Rendering with MoonRay**

- **Safe Denoising**: stop a MoonRay render at any time and keep it, denoised. **Continue** then takes it up where it stood.
- **Bake Selected Mesh to Texture**, **deep EXR** output, more render settings and one-click outputs, and **light path presets**.
- **Mesh lights** are seen glowing; MoonRay light items can be **linked**; an object can cast **no shadow onto chosen objects**.

<img width="1191" height="527" alt="image" src="https://github.com/user-attachments/assets/abccced7-7f65-4eb1-99b4-b311f69e5257" />

*Stopped part way, kept and denoised, with Continue on offer.*

**The MoonLightIPR preview** (echoing DreamWorks' earlier rasterizer MoonLight; it was shown as "MoonLight" in 0.3.50)

- **Hair, skin and curves** shaded with MoonRay's own materials; **fog and VDB clouds**, with their glow.
- **Rod, barn door, cookie and VDB light filters**, textures on every kind of light, and **render regions**.

![Hair, MoonRay on the left and MoonLightIPR on the right](docs/images/moonlightipr-hair_dark.jpg)

*Hair in MoonRay (left) and in the MoonLightIPR preview (right).*

**Materials and scenes**

- **Modo's Fur material** grows fur, with its curls, clumps, kink, frizz and weight maps.
- **Blinn and Ashikhmin** highlights match Modo's, and a material's **smoothing angle** is followed.
- **MoonRay's materials in the Shader Tree's Add Layer list**; assign one to **selected polygons**; **OpenPBR and glTF** surfaces from MaterialX.
- **Imported MoonRay scenes** keep their light, shadow and shadow receiver sets.

![Modo's Fur material with curls, clumps and a weight map](docs/images/fur-extras.jpg)

*Modo's Fur material in MoonRay: curls, clumps with kink, and fur thinned by a weight map.*

**Working with the plugin**

- **The asset library shows pictures** of things to use, each with one button for what it is for.
- **MoonRay Content**: MoonRay's ten example scenes, as a third ZIP of the release that merges into the kit.
- **A MoonRay page in Modo's Preferences**, including having the M key open MoonRay's Assign Material.
- **Dense hair** grows and re-renders several times faster.

![The asset library with MoonRay's example scenes](docs/images/asset-library.png)

*The asset library, showing MoonRay's example scenes.*

## From 0.3.50

- **MoonLightIPR** (echoing DreamWorks' earlier rasterizer MoonLight), an approximate NVIDIA GPU preview engine, chosen in the preview window. It follows edits as they are made; output renders still use MoonRay. See [moonlightipr/README.md](moonlightipr/README.md).
- **MoonRay-specific items, added from the MoonRay menu**: 30 of MoonRay's own lights, light filters, cameras, shapes and volumes as Modo items (dwEnvLight, dwRectLight, dwSpotLight and the rest), each with its own properties form and a viewport proxy, for what Modo has no item for. VDB volumes load from a file.
- **Import MoonRay Scene (RDL)**: a MoonRay scene comes in whole. Meshes keep their transforms and are instanced, curves come in as curves, lights and other MoonRay objects become MoonRay items, materials keep their graphs, and the scene's settings and outputs go to the render settings. A scene in two files (`scene.rdlb` and `scene.rdla`) is read as one. All ten of MoonRay's published example scenes re-render as the same picture after a trip through Modo.
- **MaterialX import**: a `.mtlx` material becomes a material of its own kind in the Shader Tree, with controls for the values and images its file names.
- **Curves and hair**: a mesh's curves render as tubes or ribbons, with width, taper and UVs along the length; hair can be grown from guide curves, held to a scalp mesh. (In the releases MoonLightIPR draws them as tubes of polygons; on the branch they are true curves.)
- **Modo parity for lights, daylight and standard materials**: Modo's lights, physically based daylight (with its sun disc) and the standard material's specular, roughness and Fresnel are translated by measurement against Modo's own renderer.
- **A leaner preview window**: one toolbar with a single Render/Stop button, IPR, engine, buffer, exposure, region and a focus picker; render settings on the Render item; one-click Cryptomatte; a working time estimate.
- **MoonRay materials on objects, in place of material overrides**: select a mesh and assign a MoonRay material to it. Each is a material of its own kind with its own properties form. The separate MoonShine and MaterialX override layers of earlier versions are no longer offered; scenes that hold them still load and render.
- **A redesigned graph editor**: its own window that does not block Modo, a gridded canvas, compact nodes, an add-node search, and a proper control for every property, including ramps and a UV map chooser.
- **Editing that goes both ways, live**: a material can be edited in the graph editor, in its properties form or in the Shader Tree; a change in one shows in the others, and with IPR on the preview follows each change as it is made, without a re-read of the scene. MoonLightIPR follows lights, transforms and materials even while they are being dragged.
- **ACES by default**: the preview's view transform starts as ACES for an sRGB monitor, with no configuration file to find. Plain sRGB and others remain as choices.
- **Heavy scenes**: meshes of 5,000 polygons or more are read from Modo in one call by the native adapter, and written out for MoonRay several times faster. GPU renders with many outputs have four times the room they had, and fall back to the CPU rather than stop if that still runs out.

### The graph editor

![The material graph editor with a MoonRay material](docs/images/graph-editor.png)

*A MoonRay material in the graph editor: nodes to add on the left, the graph in the middle, and a control for every property of the selected node on the right. Edits here, in the material's form and in the Shader Tree show in each other, and IPR follows them.*

![The graph editor with an imported MaterialX material](docs/images/graph-editor-materialx.png)

*An imported MaterialX car paint. With no node selected the panel shows the material's own controls: the colours, numbers and images its file names.*

### Curves as tubes

![Curves rendered as tubes, in MoonRay and in MoonLightIPR](docs/images/curves-tubes.jpg)

*A mesh's curves, splines and line polygons rendered with a width at the root and at the tip: MoonRay on the left, MoonLightIPR on the right. The gold strands taper to a point; the red ones keep their width.*

### Imported MoonRay scenes, before and after

In each pair, MoonRay's render of the scene from its own files is on the left; on the right is the same scene after it was imported into Modo and rendered through the plugin. Small, low-sample test renders; [docs/images](docs/images/README.md) has the scenes' authors and licenses.

| | |
|---|---|
| ![Bedroom](docs/images/rdl-bedroom.jpg) | ![Country Kitchen](docs/images/rdl-country_kitchen.jpg) |
| Bedroom (SlykDrako, CC0) | Country Kitchen (Jay-Artist, CC BY) |
| ![Modern Hall](docs/images/rdl-modern_hall.jpg) | ![Contemporary Bathroom](docs/images/rdl-contemporary_bathroom.jpg) |
| Modern Hall (NewSee2l035, CC BY) | Contemporary Bathroom (Mareck, CC0) |

### Imported MaterialX materials

![A wood from a MaterialX library, in MoonRay and in MoonLightIPR](docs/images/moonlightipr-materialx-TH_Wood_Table.jpg)

*TH Wood Table from [AMD's GPUOpen MaterialX Library](https://matlib.gpuopen.com/main/materials/all), imported from its `.mtlx` file: MoonRay on the left, MoonLightIPR on the right.*

![Car paint flakes close up, in MoonRay and in MoonLightIPR](docs/images/materialx-flakes.jpg)

*The flakes of the library's Car Paint, close up: MoonRay on the left, MoonLightIPR on the right. The flakes are in the reflection, driven by the file's own flake textures.*

![The car paint in the preview window with each engine](docs/images/materialx-flakes-preview.png)

*The same material at a normal viewing distance in the preview window, with MoonRay and then MoonLightIPR chosen. MoonLightIPR's denoiser softens the flakes at this distance until the picture has gathered more samples.*

### View transforms

![One render shown as sRGB, ACES and highlight compression](docs/images/view-transforms.jpg)

*One linear render shown three ways: plain sRGB, ACES (the default), and highlight compression + sRGB. Modern Hall by NewSee2l035, CC BY.*

### MoonLightIPR beside MoonRay

![Lights that are not normalized, in MoonRay and in MoonLightIPR](docs/images/moonlightipr-entity_unnormalized.jpg)

*MoonRay on the left, MoonLightIPR on the right: a rect, a disk and a sphere light. [moonlightipr/README.md](moonlightipr/README.md) has more pairs and the measured differences.*

## Currently implemented

- Native Windows rendering: CPU/AVX and NVIDIA XPU, with XPU → Vector → Scalar fallback.
- Interactive preview: dockable window, live updates, draft and region rendering, a colour probe, worker-tile/bucket overlays, the quick MoonRay LS engine, and the realtime MoonLightIPR GPU engine with playblasts.
- Materials: native MoonRay materials with their own forms, a visual node editor, material preview, and MaterialX import.
- Modo scene translation: standard and Principled materials, image textures, normal/bump maps, procedurals, lights, daylight, environments, subdivisions, instances, replicators, curves and hair—with the limits below.
- MoonRay items: lights, light filters, cameras, analytic shapes and volumes with their own properties.
- Render outputs: configurable AOVs, Cryptomatte surface categories, buffer switching, deep EXR, texture baking, a compositor over the finished buffers, and denoising (OptiX or Open Image Denoise) that survives a stopped render.
- Workflow tools: ACES/sRGB/OCIO view transforms and LUTs, animation output and recovery controls, an asset library with MoonRay's example scenes, and RDL scene import.

## Known issues in 0.6.5.3

The ones you are most likely to meet:

- Very smooth highlights (roughness under about 0.2) are dimmer than Modo's: about three quarters as bright under GTR, less under Blinn and Ashikhmin.
- Under Principled, Modo's diffuse gets brighter with roughness and MoonRay's does not.
- Glass under Blinn and Ashikhmin lets through about 8% less light than Modo's, and a very strong anisotropy draws a shorter streak than Modo's.
- Hair in MoonLightIPR is close to MoonRay's but not exact, and its subsurface can have less red than MoonRay's on a strongly coloured material.
- A glowing VDB volume, or a light with a cookie filter, renders in MoonRay's slower scalar mode; the plugin switches for you and says so.
- A MoonRay EnvLight item the camera sees is not in an EXR's Environment background layer, so the soft edges in front of one still hold its light, and a plain "over" can look washed out there.
- Modo can crash as it quits with Scene Proxies in the scene (its own Convert to Proxy does the same); your work and settings are saved first.
- Closing the default Untitled scene from the outliner crashes Modo, with or without the plugin (Modo's own bug). Close it with File > Close instead, or open another scene first.
- Smart Render and Important Parts First work on MoonRay renders in the preview window, not on Render EXR or animations.
- XPU2 renders previews only after its shaders are compiled once (Preferences > MoonRay > XPU2 > Compile XPU2 Shaders, or Compile XPU2 Shaders.cmd in the kit folder with Modo closed); until then the preview says so. A scene XPU2 cannot render yet goes to MoonRay XPU.
- MoonLightIPR's first preview of a kind of scene not previewed before waits about half a minute after installing while its GPU programs compile (a little longer with glitter or iridescence); the status line says so.
- In MoonLightIPR a few glitter flakes seen at a grazing angle come out darker than MoonRay's, and glitter flake textures are drawn as plain flakes.
- Now and then, a preview with glitter in the GPU (XPU) mode fails on the graphics card; it is rendered on the CPU instead, with a notice.

- Shader Tree to MoonShine leaves displacement layers in the Shader Tree, and leaves a material whole where one of its layers cannot move; the summary names each and says why.
- Blob and Sprite settings Stretch, Size and Colour by a gradient, Dissolve, Position Offset and Texture Displacement are not followed yet; a notice names them.

Every open issue is in the [issue tracker](https://github.com/Pbaroque20/MoonRayForModo/issues). Found something else? Please report it there.

## This Version's Current Limitations

- **Windows and Modo 16.1v9 only.** XPU and MoonLightIPR need an NVIDIA GPU, and so does XPU2 except with its Devices preference set to the processor only. They have been tested on an RTX 3090 and by testers on other NVIDIA cards; XPU2 renders on the processor where the card is older than an RTX 20 series. 32 GB of RAM recommended for XPU2: compiling its shaders takes up to about 9 GB on its own; they can be compiled with Modo closed ([Installation](docs/INSTALLATION.md#compiling-xpu2-shaders-without-opening-modo)).
- **MoonLightIPR is an approximation.** It matches MoonRay closely on many scenes but not all; [moonlightipr/README.md](moonlightipr/README.md) says how closely, scene by scene, and what it leaves out.
- **Modo parity is partial.** Only Modo's own lights and standard/Principled materials are matched. Blinn and Ashikhmin highlights are matched to Modo's by measurement (the lobe, roughness and strength that came closest to Modo's own renders), closely once the roughness is 0.2 or more and loosely below that; a roughness driven by an image is matched the same way. A Modo material's smoothing angle is followed, except on a mesh of more than 300,000 faces, which is smoothed all over and named in a notice. Under Principled, Modo's diffuse brightens with roughness and MoonRay's does not. Anisotropy runs along the material's UV map, with its strength fitted to Modo's renders. Rough environment reflections come out dimmer in MoonRay. Specular Tint, Flatness and a reflection amount apart from specular have nothing like them in MoonRay's material and are named in a notice. Modo's cylinder, dome and photometric lights are left out, with a notice; MoonRay's own lights and volume items stand in. Modo's own group light linking is translated but experimental; check it against Modo.
- **MaterialX is a supported subset**: Standard Surface, OpenPBR and glTF surfaces made of images, maths, mixes, remaps, UV transforms and MoonRay's own maps. Nodes outside that subset are not read.
- **RDL import leaves a few things out**, and names each in its report. This comes with the format: an RDL file is MoonRay's own description of a scene, and it can hold things Modo has nothing to turn them into. MoonRay item kinds with no Modo counterpart, ways of instancing Modo cannot express (instances read from a point file, some instancing methods), and render outputs Modo's settings have no place for are left out and named, rather than turned into something that would render differently. Motion, values and words that differ face by face or point by point, subdivision creases and meshes filled with fog do come in.
- **Geometry**: some instancing, motion, subdivision, UV-projection and normal-map cases differ from Modo. A mesh that mixes polygon kinds or needs per-polygon projection is read the slower way. A shadow a coarse mesh casts on itself, as a torus's on the inside of its hole, follows its faces, in MoonRay and MoonLightIPR alike; subdivision smooths it.
- **Cryptomatte**: mattes are picked in the preview and named on objects and materials; the compositor's Cryptomatte node works on finished MoonRay renders.
- **Preview**: some edits still need the whole scene read again; the compositor works on finished MoonRay renders, not on MoonLightIPR's. Safe Denoising and Continue are for the MoonRay engine, XPU2 included.

### MoonRay's features in the plugin

Comparison audit between MoonRay 2026.29.1's source and the current plugin.

| MoonRay feature | Plugin | Notes |
|---|:---:|---|
| CPU rendering (scalar and vector) | ![yes](docs/images/feature-yes.svg) | AVX build |
| XPU rendering on the graphics card | ![yes](docs/images/feature-yes.svg) | NVIDIA only. XPU2, the plugin's own GPU renderer (new in 0.5), renders previews by default, and Render to a File and animations; new in 0.5.5, it renders deep EXRs and Safe Denoising with Continue itself (deep EXRs of scenes with volumes stay with MoonRay). XPU2 takes about half the graphics card memory it did before 0.5.2.1. XPU2 needs a third of the texture memory, and less of the card; it renders on every NVIDIA card in the machine and every processor, past 64 threads, with each card and processor switched on or off in Preferences > MoonRay > XPU2 > Device Management, and its workers and texture memory placed by NUMA node on two-socket and many-die machines. Compile XPU2 Shaders compiles only the kinds of card that are not up to date, and names a new one. New in 0.5.5.1: Render Animation chooses MoonRay (XPU), MoonRay (XPU2) or MoonLightIPR for its frames, whichever renders the preview; and XPU2 renders scenes with dozens of 4K textures to the end, where they stalled after its first passes and went over to MoonRay XPU, and readies them sooner. With it, Compile XPU2 Shaders once more. New in 0.5.6: XPU2 RT draws a camera move at once with Rhea, from what XPU2 has already rendered, and XPU2's own picture fades in over it (every step of a drag with XPU2 RT follows drags); XPU2 previews start sooner. With it, Compile XPU2 Shaders once more. New in 0.5.6.3: the processor and the graphics card give the same picture, and the same from one render to the next; Compile XPU2 Shaders goes one module at a time by itself where memory is short. With it, Compile XPU2 Shaders once more. New in 0.5.7: XPU2 Rhea keeps its light sparsely, finely only where it changes and as smooth gradients between, faster, also in its cache on disk; XPU2's light fades in over Rhea's picture area by area; Rhea outlines, a preference (on by default), draws black outlines over Rhea's picture. New in 0.5.7.1: on processors without FMA (before 2013), XPU2's processor share about 2.3× faster, its picture matching the graphics card's far more closely; Rhea no longer flashes a coarse picture where it knows the view. With it, Compile XPU2 Shaders once more. New in 0.6.1: XPU2 renders light filters on the graphics card, so scenes with IES lights or light filters no longer render on the processor alone; after a drag, XPU2's picture comes in over Rhea's cell by cell from the centre of the view, each cell fading in once done; Rhea uses every processor thread but one. With it, Compile XPU2 Shaders once more. New in 0.6.2: a scene with no meshes stays in XPU2; Light and Material Samples go up to 16. With it, Compile XPU2 Shaders once more. New in 0.6.3: animations render to the end at any size in XPU2; Compile XPU2 Shaders takes about half as long. With it, Compile XPU2 Shaders once more. New in 0.6.3.1: Generation Samples 8 by default, about twice as fast for nearly the same picture, and OpenQMC sampling on; final renders no longer restart from a coarse picture; scenes with more than 256 textures stay in XPU2. New in 0.6.3.2: scenes with many rounded edges where meshes meet stay in XPU2. New in 0.6.4.2: XPU2's limit on RAM no longer counts the graphics card's memory, which ended it with CUDA error 719 where little RAM was free; Rhea draws in Live materials, its new look, and hands over to XPU2 in five passes over the whole view; heavy scenes start sooner. Its light and bounce samples after the first bounce are drawn from [OpenQMC](https://github.com/AcademySoftwareFoundation/openqmc), the Academy Software Foundation's sampling library, by default since 0.6.3.1; the pixel, lens, shutter and first-hit samples come from XPU2's own evenly spread (Sobol) sampler, with OpenQMC on or off. |
| Progressive rendering, and region rendering | ![yes](docs/images/feature-yes.svg) | The preview window, and the graph editor's MoonRay Widget. The widget renders under MoonRay LS, which is quicker. The widget renders with XPU2, at 1024 to 4096 samples, with a Scale for the ball. New in 0.5.5.1: a preview of any size shows as it renders (4K ones stayed black until done), its pictures' memory said in the MoonRay Terminal and, when large, among the notices; and MoonLightIPR's realtime can follow a drag of the camera or of items as it happens (Preview Preferences, Follow drags, off by default), each step at one sample a pixel, keyed items in scenes with motion blur among them, the preview saying so when Modo keeps it from following; a preview of any size is shown in the window itself too (a 4K one said "Cannot display buffer"). New in 0.5.5.1: under XPU2, Show Handoff Tiles (the preview window's Options) fills the tiles the GPU handed to the processor (orange) and those holding provisional samples (blue), half see-through, until they are rendered in full. New in 0.5.5.1.1: over renders only, not over realtime. New in 0.6.5: the preview keeps a scene's last ten renders in its History, to compare split or by their difference. |
| Cameras: perspective, orthographic, fisheye, spherical, dome | ![yes](docs/images/feature-yes.svg) | MoonRay camera items, or Modo's camera. A Modo camera converted to any of them in its place (animation kept), and changed back to a Modo camera; a Camera Sequence keying cameras to ranges of frames, and MoonRay cameras that are Modo cameras, looked through in the viewport by their lens with Modo's resolution gate. A MoonRay camera sees as near as a Modo camera unless Near is set, and a new one starts where the render camera stands. dw Perspective and Orthographic cameras take the Modo camera's lens, edited in its own tabs. New in 0.5.6: a tilt-shift camera, dw Tilt-Shift Camera, whose lens tilts to lean the plane of focus, to keep a whole receding ground sharp or for the miniature look (a Source Override, on by default). New in 0.6.2: every MoonRay camera's own tab shows its controls again, the tilt-shift camera's lens tilt and tilt direction among them. New in 0.6.5: dwVintageCamera, twenty vintage prime lenses traced through their glass, with presets and a film gate the picture can follow, in every engine. |
| Stereo cameras | ![yes](docs/images/feature-yes.svg) | Modo's camera Stereo: one eye, or both with a red/cyan picture in Render EXR; MoonLightIPR shows the eye chosen, and the left for both |
| Overscan (rendering past the frame edge) | ![yes](docs/images/feature-yes.svg) | Modo's camera Overscan, or a MoonRay camera's own when it is rendered through, in final renders |
| Bake camera | ![yes](docs/images/feature-yes.svg) | Texture baking |
| Lights: rect, disk, sphere, spot, cylinder, distant, environment, mesh, portal | ![yes](docs/images/feature-yes.svg) | MoonRay light items, or Modo's lights. A round light under an uneven scale stays on and round, in every engine, and a notice says so. New in 0.5.5.1: MoonLightIPR lays a light's picture as MoonRay does, with Texture Reps U and V, Mirror U and V, Rotation, Translation, Coverage and Border Color on every light kind, rect and disc pictures the right way up. New in 0.6.1: MoonRay's lights are Modo's own lights (area, point, spot, directional, cylinder, mesh, dome and portal) with MoonRay's settings, sized, coloured and made brighter by the Modo light's own controls, as MoonRay cameras are Modo cameras; an area light's Shape makes it a rect or a disk light; lights in older scenes become them when the scene opens. Convert to MoonRay Light and Change to Modo Light are on every Modo light's right-click menu. New in 0.6.2: each MoonRay light's own tab shows its controls again. |
| Light visibility: visible in camera, diffuse, glossy and mirror reflection and transmission | ![yes](docs/images/feature-yes.svg) | On MoonRay's light items, EnvLight among them, in every engine. MoonLightIPR follows them since after 0.5.4 by three kinds of rays (diffuse, reflections, refractions): a pair set differently is seen by both, with a notice |
| Light filters: barn door, colour ramp, combine, cookie, decay, intensity, rod, VDB | ![yes](docs/images/feature-yes.svg) | A cookie filter renders in XPU2, where it sent the render to MoonRay's scalar mode. New in 0.6.1: XPU2 renders them on the graphics card (all but a cookie read through a map shader, and the VDB filter, which stay on the processor). |
| Light, shadow and light filter linking | ![yes](docs/images/feature-yes.svg) | MoonRay's own sets, and Modo's own Light Linking groups (include or exclude), which reach MoonRay Shadow receiver sets, and a shadow ray offset, in Light Links |
| Meshes, subdivision, curves, points, instancing | ![yes](docs/images/feature-yes.svg) | From Modo's geometry. Creases from Modo's Subdivision weights |
| Box and sphere shapes | ![yes](docs/images/feature-yes.svg) | |
| VDB volumes, base and cutout volumes | ![yes](docs/images/feature-yes.svg) | A VDB renders on XPU2's graphics card, glowing ones too, about five times faster; fire from a temperature or flames grid glows, in its blackbody colours where asked; numbered VDB files play as a sequence (static unticked); a dwVdbVolume asks for its VDB file |
| Fog, haze and clouds with glories, coronas and halos | ![yes](docs/images/feature-yes.svg) | New in 0.6.4: dwFogVolume (fog, cloud or a haze of dust, smoke, sea salt or sulfate: a glory around your shadow, a corona about the sun, a fogbow), dwIceCloud (the 22 and 46 degree halos; with settling crystals, sundogs and arcs) and dwIridescentCloud (iridescent edges near the sun), with presets, by the sun or the moon |
| Rain volume with rainbows | ![yes](docs/images/feature-yes.svg) | New in 0.6.3: dwRainVolume, rain whose drops make the primary and secondary rainbows from their own optics; Infinite Depth, Hide Drops, Feather and Rainbow Bands. New in 0.6.3.4: the bows where MoonLightIPR draws them in XPU2 and MoonRay too, with the camera turned, and Fit to Camera sizes the curtain to the camera's frame. |
| Motion blur | ![yes](docs/images/feature-yes.svg) | Final renders and previews, with moving lights blurred too. New in 0.5.5: every engine, realtime included, blurs whenever the Motion Blur of the camera rendered through (the Camera Sequence's for the frame, a MoonRay camera chosen, else the render camera) or of the render settings is on, and the Preview Preferences' switches are gone; MoonLightIPR shows fast-turning parts where they stand at the frame, blurred along their turn. XPU2 traces moving objects on the GPU, subdivision surfaces that move or change shape among them. MoonLightIPR playblasts show it when it is active. New in 0.6.5: in XPU2 and MoonLightIPR a part blurs along the way it really takes, by as many moments as the camera's Rotation Motion Keys, or more where it turns further; MoonRay and MoonRay XPU go by the shutter's two ends. |
| Depth of field | ![yes](docs/images/feature-yes.svg) | A polygon or disc bokeh, by sides and angle, or an image. MoonRay's two bokeh weight settings, which it does not use, are marked as having no effect. With the Modo camera's lens, a bokeh image turns bokeh on. New in 0.5.5.1: MoonLightIPR's alpha and its other AOVs are blurred by depth of field as its picture is. New in 0.6.5: an area light the camera sees stands in its place through it in Vector and XPU modes as well (a Source Override, on by default). |
| DWA materials (base, metal, fabric, skin, layer, mix and the rest) | ![yes](docs/images/feature-yes.svg) | Two Sided and Color Correct take the other DWA materials as their inputs, and a layer or two-sided material missing an input no longer crashes MoonRay. New in 0.5.6.2: their glitter (metallic flakes) in MoonLightIPR, each flake where MoonRay puts it, and dense glitter no longer crashing MoonRay's Vector and XPU modes. New in 0.5.7: Shader Tree to MoonShine makes plain Modo materials DWA materials too, so the graph editor opens on them; MoonShine to Shader Tree turns them back into Modo materials and texture layers. |
| Hair, toon and USD Preview Surface materials | ![yes](docs/images/feature-yes.svg) | Toon edges smooth on coarse meshes, and toon renders that denoise cleanly, each a preference; a new toon material is brightest facing the light |
| Switch and Ray Switch materials | ![yes](docs/images/feature-yes.svg) | In the node editor |
| Maps, normal maps and displacement nodes | ![yes](docs/images/feature-yes.svg) | In the node editor, with a Bump node turning a height image into the normal (a Source Override, on by default), and the Shader Tree's Displacement and Stencil layers. Since 0.5.4.3: Ocean and Ocean Foam nodes, wind-driven waves and their foam for a Vector Displacement, fitted to the mesh by Tiles Across (a Source Override, on by default). New in 0.5.5: MoonLightIPR splits a displaced mesh finely near the camera and coarsely far from it, within the same number of triangles. New in 0.5.6.3: a displaced mesh read as modeled is cut finely enough to show its relief, by Modo's Displacement Rate and Minimum Edge Length, within a triangle budget (a large displaced plane rendered flat, or ran out of memory read as Modo evaluated geometry); Smooth Positions followed in every engine; displaced hard edges stay sharp, as Modo shades them (a Source Override, on by default); picking one tile of a UDIM set in an Image node uses the whole set (`hero_color.1002.exr` with its siblings becomes `hero_color.<UDIM>.exr`). New in 0.6.1: an image node names its image in its header; View > Show Support For no longer marks the Bump node as not drawn by MoonLightIPR, which draws it. New in 0.6.5: images are dragged in from Explorer, and one left at First UV map takes the UV map that covers the material's polygons. |
| Switch displacement | ![yes](docs/images/feature-yes.svg) | In the node editor |
| Display filters (colour correct, toon, halftone and the rest) | ![yes](docs/images/feature-yes.svg) | All 18, as MoonRay items; each a preview buffer and an EXR channel. New in 0.6.4.2: MoonLightIPR's preview shows them too, but for those that read an output it does not make (Shadow); with a denoiser on, a filter that reads the beauty goes over the denoised picture, in the preview and in saved files. New in 0.6.5: dwVintageFilter, film stocks with grain and halation, with RT on too; with a denoiser on, the buffer list has each filter as rendered and over the denoised picture. |
| Uniform and adaptive sampling, light sampling, bounce limits, clamping | ![yes](docs/images/feature-yes.svg) | Render Settings. Settings a sampling mode does not use are greyed, and MoonRay LS samples adaptively or uniformly, chosen in Preview Preferences. New in 0.5.6.1: every Render Setting is also a channel of the Render item, listed, filtered, keyed and linked in the Channels viewport. With many lights, Light Sampling: Adaptive with Light Quality 0 renders much faster. New in 0.6.5: Diagnostics recommends sampling settings from a render's own noise. |
| Shadow terminator fix, Russian roulette, roughness clamp, texture blur, same noise every frame, tile order | ![yes](docs/images/feature-yes.svg) | Render Settings |
| Volume quality and overlap settings | ![yes](docs/images/feature-yes.svg) | |
| Volume attenuation and contribution factors | ![yes](docs/images/feature-yes.svg) | Render Settings, Volumes, with the phase attenuation factor; MoonLightIPR follows them |
| Pixel filters: box, cubic and quadratic B-spline | ![yes](docs/images/feature-yes.svg) | Also Gaussian, Triangle and Blackman-Harris, added by the plugin |
| Adaptive tessellation by screen error | ![yes](docs/images/feature-yes.svg) | Displacement Tessellation in Render Settings, following Modo's Displacement Rate, or per object. New in 0.5.6.3: adaptive for every displaced mesh, never finer than Modo's Minimum Edge Length. |
| Global switches: displacement, subsurface, shadows, lights seen by the camera, geometry resolution, dicing camera | ![yes](docs/images/feature-yes.svg) | Render Settings, Global Switches |
| Presence quality, Cryptomatte multi-presence, optimised hair sampling switch | ![yes](docs/images/feature-yes.svg) | In Render Settings. Automatic Presence Shadows, in Preferences, sets presence shadows by whether a material is cut out |
| AOVs: light path expressions, material AOVs | ![yes](docs/images/feature-yes.svg) | Ready-made, or type your own expression. The compositor adds the light passes or light groups and puts them back together, each with its own Grade; a probe shows each node's value at a pixel and keeps it as a note; the colour nodes take a mask. The Environment background output has its picture in vector and XPU modes. PBR validity, a diagnostic in Preferences > MoonRay > Renderer, takes the standard outputs' place and is shown in the preview while on. New in 0.5.5.1: the Render Settings decide the buffers. A tick in XPU and XPU2 Outputs (AOVs), which MoonRay XPU and XPU2 share, or in the new MoonLightIPR Outputs (AOVs), renders a buffer, lists it in the preview window and writes it to the EXR; Alpha alone is ticked in a new scene. |
| Time per pixel (where the render spent its time) | ![yes](docs/images/feature-yes.svg) | A preview buffer and an EXR channel |
| Depth, normal, position, UV, motion vector, wireframe and sample count outputs | ![yes](docs/images/feature-yes.svg) | Render Settings; each a preview buffer and an EXR channel |
| Visibility outputs (how much of each light reaches a point) | ![yes](docs/images/feature-yes.svg) | Every light or one light group, in the Outputs window |
| Primitive attribute outputs | ![yes](docs/images/feature-yes.svg) | A number or a colour, by the attribute's name, in the Outputs window |
| Cryptomatte | ![yes](docs/images/feature-yes.svg) | Fog, from a VDB or in a MoonRay box or sphere, has mattes of its own, and each sample is counted once in vector and XPU modes; names and IDs given on objects and materials; picking in the preview; a Cryptomatte node in the compositor. New in 0.5.6.1: Cryptomatte Objects and Materials ticks in Render Settings' XPU and XPU2 Outputs (AOVs) |
| Deep EXR | ![yes](docs/images/feature-yes.svg) | New in 0.5.5: from XPU2 too, on the processor and the graphics card alike, as MoonRay writes them |
| Checkpoints and resuming a render | ![yes](docs/images/feature-yes.svg) | Recovery, Safe Denoising and Continue. New in 0.5.5: Safe Denoising works when XPU2 renders: the Render button reads Pause, and Continue takes the render up from XPU2's own checkpoints. New in 0.6.5: Save Checkpoints works again (a render to a file stopped with an error in any scene with a mesh), and a render with a display filter is taken up where it stood. |
| EXR metadata | ![yes](docs/images/feature-yes.svg) | |
| Choice of EXR compression | ![yes](docs/images/feature-yes.svg) | All of MoonRay's, zip by default |
| Multi-part EXR | ![yes](docs/images/feature-yes.svg) | Each output in a part of its own, by choice |
| Picture types besides OpenEXR | ![yes](docs/images/feature-yes.svg) | PNG, JPEG, TIFF and Targa for a render to a file, animation frames and exported AOVs, the OpenEXR kept beside them. PNG, TIFF and Targa keep the render's alpha, as do Save Image and Export AOVs; Export AOVs can also save one multilayer OpenEXR. Animation frames can be saved in these types alone, with no EXR left beside them, and a saved picture comes from the denoised render where there is one. Soft edges no longer flare in PNG, TIFF and Targa with alpha and a visible environment. New in 0.5.5.1: MoonLightIPR's Render Animation frames keep their alpha too. New in 0.6.1: Render Animation's Keep environment background in the beauty saves each frame as it renders, the environment in it and no transparency; off, the beauty's background is black and transparent, ready to composite, as before. |
| Colour management: OCIO, ACES views, ACEScg working space | ![yes](docs/images/feature-yes.svg) | Modo's own OCIO configuration and colour spaces, any OCIO display and view, and ACES 1.3 and ACES 2.0 for an sRGB display; ACEScg scenes render and look right |
| Denoising (OptiX, Open Image Denoise) | ![yes](docs/images/feature-yes.svg) | The Denoiser set to Off is off everywhere, the denoised beauty and Smart Render included. Denoised and composite frames keep their number last: `frame.denoised.0001.exr`, `frame.composite.0001.exr`. A card that cannot run OptiX's denoiser hands XPU2's realtime denoising to one that can, or to Open Image Denoise on the processor. New in 0.5.6.1: Keep Metallic Flakes, so fine metallic paint keeps its sparkle instead of coming out smooth like plastic. |
| Primitive attributes (values a shape carries for its materials) | ![yes](docs/images/feature-yes.svg) | Per item or instance, and per point or per face from Modo's weight and colour vertex maps; imported from MoonRay scenes |
| RDL scene import | ![partly](docs/images/feature-partly.svg) | A few things left out, named in its report. Motion, creases, fog meshes and values by point or face come in, and instancers of any size, though past 20,000 copies only meshes do |
| RDL scene export (RDLA, RDLB or split) | ![yes](docs/images/feature-yes.svg) | MoonRay > Convert LXO to RDL, in the MoonRay menu and the preview's Options, to render with MoonRay on its own or on a farm: outputs, collected textures and each frame of the range optional. New in 0.5.5.1, in the place of Export as MoonRay Scene: the scene open now or many .lxo files at once, converted in the background while Modo goes on working, RDLB and split several times quicker with the geometry written straight to binary (a heavy car: 82 s to 16 s as RDLB); the kit's bin\lxo2rdl.exe does it from the command line or for scenes dropped on it |
| Arras: rendering spread over several machines | ![no](docs/images/feature-no.svg) | The plugin's own instead, new in 0.5.4: Rhizome (below) |
| Ocean waves, added by the plugin | ![yes](docs/images/feature-yes.svg) | New in 0.5.4.3: the MoonShine graph's Ocean and Ocean Foam nodes (Tessendorf's FFT waves, foam where the surface folds) as a Vector Displacement, the same sea in MoonRay, XPU2 and MoonLightIPR; Fit to Mesh sizes it to the mesh. A Source Override. New in 0.5.4.3.1: waves too short for MoonRay's dicing reach it as shading, as in MoonLightIPR, so Small Waves looks the same in every engine (a Source Override, on by default). New in 0.5.5: the Ocean Plane, a sea to the horizon set up the moment it is added, Cascades, the waves over four turned tiles so they no longer repeat in view, a Swell (height, length and direction), one long, regular wave running through the sea, and the Ocean Crest node, a mask of the highest crests for the light through them (the Ocean Plane glows by it); no more black patches on the water in MoonRay and XPU2 (the short waves through the plugin's own ocean normal map), and the Ocean Plane's horizon easing into a soft sheen of the sky there too, with a Horizon Fade setting; Roughness and Foam Roughness on the Ocean Plane. New in 0.5.5.1: MoonLightIPR follows a drag in a scene with a sea about seven times quicker New in 0.5.6: the Ocean Plane's waves shown in the viewport as points, deep blue in the troughs to light blue on the crests, moving with the timeline; the same points on a flat mesh wearing a material with an Ocean node, and on an Ocean Plane whose material tag names one. |
| Rendering across machines with Rhizome, added by the plugin | ![partly](docs/images/feature-partly.svg) | New in 0.5.4. MoonRay > Rhizome: Decentralized Rendering: XPU2 renders a frame or a range on every machine running a Rhizome node, P2P with no render server, the picture as one machine renders it. New in 0.5.4.3.1: the scene exported in seconds (geometry as binary), nodes on the processor when their graphics card cannot render, and headless nodes that need only the runtime folder (INSTALLATION). Windows only; confirmed by a user between two computers (a Ryzen 9 7950X with an RTX 5090, and a Threadripper 1950X whose GTX 1080 Ti is too old for XPU2's GPU programs, so it renders on its processor: expected by design, not yet checked in that test's logs), 13 November 2026. New in 0.5.5.1: each machine shows what it renders on (CPU and GPU, the GPU alone, or the CPU alone and why), and one that falls back to its processor gets a share it can do from its first frame |
| Hydra render delegate and USD procedurals | ![no](docs/images/feature-no.svg) | For USD applications; not part of Modo |

### Modo's features in the plugin

Comparison audit between Modo 16.1v9 and the current plugin: what of a Modo scene MoonRay renders as Modo does.

| Modo feature | Plugin | Notes |
|---|:---:|---|
| **Lights** | | |
| Directional light, with the physical sun | ![yes](docs/images/feature-yes.svg) |  |
| Point, spot and area lights | ![yes](docs/images/feature-yes.svg) | Their intensity measured against Modo per kind; new in 0.5.7: a light's own Shader Tree image colours its light, as in Modo |
| Mesh lights | ![yes](docs/images/feature-yes.svg) | A Mesh Light shines from its shown Prototype mesh, of any polygons (new in 0.6.3.4: past 200,000, and in MoonLightIPR past 50,000 triangles, it gave no light; the status bar names one past 500,000), in MoonRay, XPU2 and MoonLightIPR; a hidden Prototype gives no light, as in Modo, and a light hidden from the camera still shows in reflections |
| Cylinder, dome and photometric (IES) lights | ![partly](docs/images/feature-partly.svg) | Cylinder lights skipped, with a notice (dome lights too before 0.6.3.4.1); MoonRay's own cylinder and environment lights stand in. New in 0.5.7: photometric (IES) lights shine with their profiles, in every engine. New in 0.6.1: Convert to MoonRay Light turns a cylinder or dome light into MoonRay's cylinder or environment light in place New in 0.6.3.4.1: Modo Dome Lights render in every engine, by their colour, strength and Spherical picture, beside the environment as in Modo. |
| Light linking (Modo's groups, include or exclude) | ![partly](docs/images/feature-partly.svg) | Experimental, with a notice; check it against Modo |
| Light volumetrics, and fog | ![partly](docs/images/feature-partly.svg) | Point, spot and directional light volumetrics, and the environment's fog (new in 0.5); Layered fog has no falloff and a Base Shader's fog is left out, each with a notice; not yet compared with Modo's renders |
| **Environment** | | |
| Gradients, overcast and physical skies, constant colours and HDRI image layers | ![yes](docs/images/feature-yes.svg) | An HDRI turns as in Modo, and quickly. New in 0.5.5: layered skies with a physical sky or a procedural are made four times sharper, in a fraction of the time. New in 0.5.6.1: the Backplate item, an HDRI and the photo shot with it, the photo also shown in Modo's viewport behind the scene. New in 0.5.6.3: an HDRI faces the way Modo shows it (it was mirrored front to back, so HDRI Rotation turned it the wrong way); environment images in every projection, not only Spherical (a Source Override, on by default); environment Grid and Dots as Modo draws them, and triplanar procedurals; the Backplate's HDRI shown in Modo's viewport, turned by its rotation. New in 0.6.5.3: an HDRI with an alpha looks as in Modo whatever the alpha holds, at its full size where that hides nothing. |
| Visible to Camera, Indirect, Reflection and Refraction Rays | ![yes](docs/images/feature-yes.svg) | In every engine: an environment can light the scene unseen, or be seen only behind the scene or in reflections. MoonLightIPR follows all four since after 0.5.4; before, only Camera and Indirect. New in 0.5.6.1: environments one above another hide those under them for each kind of ray, as in Modo (they added up); Add as before in Preferences |
| **Cameras** | | |
| Perspective and orthographic cameras | ![yes](docs/images/feature-yes.svg) | With depth of field, motion blur, stereo and overscan; Film Roll, distortion and squeeze are not followed, and a notice names them. Motion Blur on the Modo camera turns on motion blur in renders (new in 0.5.5: on the camera rendered through, in every engine and in realtime). Edge Weighting is not followed, and a notice says so. New in 0.5.5.1: an orthographic camera is as wide as Modo shows it, at its Focus Distance (it went by the Target Distance, and came out zoomed), and MoonLightIPR follows its film offset. |
| Other camera projections | ![partly](docs/images/feature-partly.svg) | New in 0.5.6.1: Spherical Map and Spherical VR render through MoonRay's spherical camera, the view in the middle of the picture (VR as one picture, not a pair of eyes). New in 0.5.6.3: they face as in Modo (they were mirrored), during drags too. Cylindrical Map and Cylindrical VR are refused; MoonRay's fisheye, spherical and dome cameras in their place |
| **Materials** | | |
| Standard material: GTR, Blinn and Ashikhmin | ![partly](docs/images/feature-partly.svg) | Highlights matched by measurement; very smooth ones (roughness under 0.2) come out dimmer, as do rough reflections of the environment |
| Principled model | ![partly](docs/images/feature-partly.svg) | Sheen, and the highlight's rise toward the edge, fitted to Modo's renders; its diffuse does not brighten with roughness as Modo's does |
| Transparency, refraction and dispersion | ![partly](docs/images/feature-partly.svg) | Tinted and rough glass as Modo's, checked against its renders; glass under Blinn and Ashikhmin lets through about 8% less light than Modo's. New in 0.5.6.1: the sky seen through glass is see-through in the alpha (MoonRay counted glass as opaque as paint). New in 0.6.3: Dielectric Priority renders overlapping glass and water as one; a single open sheet of glass refracts alike from both sides (a Source Override, on by default) New in 0.6.3.2: Open sheets refract alike from both sides off by default, as glass of two surfaces with no rim, such as car windows, showed as a mirror. |
| Subsurface scattering, clearcoat, metallic, luminosity, dissolve | ![yes](docs/images/feature-yes.svg) | New in 0.5.7: MoonLightIPR follows Metallic Color maps. New in 0.6.5.2: light passes where a texture on Dissolve takes a surface away, in every engine. |
| Anisotropy | ![partly](docs/images/feature-partly.svg) | Along the material's UV map, its strength fitted to Modo's renders; a very strong anisotropy draws a shorter streak than Modo's |
| Specular Tint, Flatness, and a reflection amount apart from specular | ![no](docs/images/feature-no.svg) | MoonRay's material has nothing like them; named in a notice |
| Unreal, Unity, glTF and AxF materials | ![no](docs/images/feature-no.svg) | Nor Modo's Substance, Matcap, Cel, Halftone, Iridescence, Skin and Thin Film materials, each named in a notice. |
| **Shader Tree** | | |
| Image maps: UV and projections, UDIMs, Low and High values | ![partly](docs/images/feature-partly.svg) | UV, planar, cylindrical, spherical and cubic projections, a locator's worked out at the polygons' corners; Box, Front, Light Probe and Implicit UV projections, and image sequences, are left out with a notice. New in 0.5.6: UDIM tiles in an Image Folder with Use UDIM on, as an FBX import brings them in. New in 0.5.6.1: Front projection, from the render camera; and MoonLightIPR shows up to 64 placements of images in a scene, where it left out any past 8 New in 0.5.7: a UDIM set shows as a set in the graph editor and the material form, its first tile on its node; every texture layer moves into the MoonShine graph as a Modo Texture node with its own settings. New in 0.6: Triplanar projection in every engine, blended as Modo blends it; and a Texture Locator's planar, cubic, cylindrical, spherical and front projections worked out at each point in MoonRay and XPU2, with no seam (a Source Override, on by default). New in 0.6.5.3: an image's alpha as Modo takes it, in every engine: half-clear parts have their right colours, cut-outs no dark rim, and MoonLightIPR follows an EXR's. |
| Procedural textures | ![partly](docs/images/feature-partly.svg) | Constant, checker, noise, grid, dots, gradient, cellular, wood, weave, ripples, Gabor and Poisson noise, Curvature and Wireframe, EasyGrad and RegionalHSV, and 145 Enhance textures, worked out through the object (new in 0.5). New in 0.6: compared with Modo's own renders family by family (Parameter Soak Testing): the Tiles, Waveforms and Geometric textures and 13 more Enhance textures drawn as Modo draws them, and a notice for settings that need a switch; a few Enhance settings are not followed yet (Full 3D, Regions, Mix and others, listed in What's new in 0.6). The Processing textures (new in 0.5.4): the Gradient's inputs (Incidence Angle, Slope, Camera Distance, Distance, Screen and the rest), Occlusion, Variation, Tension and Process, within 0.01 to 0.03 of Modo's render; Surface Probe not. MoonRay XPU2 and MoonLightIPR shade them too. New in 0.5.5: Grid, Dots, Cellular, Wood, Weave and Ripples laid on by UVs or a projection are made in a fraction of the time, sharper, and at full size for a MoonLightIPR Render. New in 0.5.5.1: set to Bump, they draw their bump in MoonRay, XPU2 and MoonLightIPR, as in Modo (they drew flat). |
| Layer blend modes | ![partly](docs/images/feature-partly.svg) | All but Normal Multiply, which is left out; Normal Map Blend on normal maps only. A group mask set to Normal Multiply is drawn as Normal, with a notice, and no longer stops the scene reading. New in 0.5.5.1.1: a soft Group Mask blends a material group into the one underneath without a white border along its edge, as Modo does. |
| Bump and normal maps | ![yes](docs/images/feature-yes.svg) | New in 0.5.5.1: in MoonLightIPR a material covers the bumps and normal maps of the materials under it, as in Modo and MoonRay; and Modo's procedural textures set to Bump (Noise, Checker and the rest) show their bump in every engine. |
| Displacement and Stencil layers | ![yes](docs/images/feature-yes.svg) | Checked against Modo's renders. New in 0.5.5.1.1: a surface with materials stacked in the Shader Tree and no displacement is no longer subdivided for one (it rendered rounded). New in 0.5.6: with Surfaces set to Modo evaluated geometry, Modo's displaced meshes are no longer displaced a second time, and their bumps are lit. |
| Other texture effects (Modo has 218) | ![partly](docs/images/feature-partly.svg) | Colour, amount, roughness, bump, normal, coat, transmission, subsurface, dissolve, anisotropy, masks, displacement and stencil; reflection, sheen, Fresnel and the rest are left out with a notice |
| Rounded Edge Width | ![yes](docs/images/feature-yes.svg) | New in 0.6.3: truly rounded edges in light, shadow and reflections, in every engine, n-gons included, without bevelling the mesh; width, angle and Same Surface Only per object on its MoonRay tab. New in 0.6.3.2: drawn in the shading (the outline as modelled), MoonRay's XPU mode included, with Highlights Only; nothing baked, so the crease where two separate meshes meet is no longer rounded; set on the MoonRay tab alone, where MoonRay > Transfer Modo Rounded Edges Values to MoonRay Meshes copies Modo's material values. New in 0.6.3.3: the width in a unit of the object's choosing (mm, cm, m, in, µm, ft), typed in Modo's unit or with its own. |
| A Shader's visibility (Visible to Camera, Indirect, Reflection and Refraction Rays) | ![yes](docs/images/feature-yes.svg) | New in 0.5.6.1: a Shader above a surface's base Shader, with Control Visibility on, hides the surface from those rays in every engine, as in Modo: unseen by the camera, still in reflections |
| Shadow catcher | ![yes](docs/images/feature-yes.svg) | New in 0.5.6.1: Make as Shadow Catcher on an object's MoonRay tab, or the Backplate item's ground, in every engine: the object disappears, showing the environment behind it (or the Backplate's photo) darkened only by the shadows on it, the shadows in the alpha, seen through glass and in reflections too; with the environment hidden from the camera, the shadows alone in the alpha |
| Group masks by material, Part and Selection Set | ![yes](docs/images/feature-yes.svg) | Checked against Modo's render |
| Group masks by item | ![yes](docs/images/feature-yes.svg) | Checked against Modo's render. New in 0.5.5.1: a group masked to a Group of the Groups list shades that group's members only, in every engine (it went over everything). |
| **Geometry** | | |
| Meshes, subdivision and creases | ![yes](docs/images/feature-yes.svg) | A mirrored mesh (negative scale) faces outward, a Source Override on by default |
| Render and Visible of items, their parents and Groups | ![yes](docs/images/feature-yes.svg) | New in 0.6.5.2: as in Modo's own renderer, for objects and lights alike, checked against 728 of its renders: a Group set not to render hides what is in it, a parent only with No (Hide Children). Polygons you hide stay out of the picture in scenes that render Modo evaluated geometry. |
| Instances and replicators | ![yes](docs/images/feature-yes.svg) | Replicators through Modo's evaluated geometry. New in 0.5.5: a replicator's hidden prototype stays hidden, and replicators no longer stop MoonLightIPR's preview with a motion blur error; a camera move among moving replicators no longer reads the scene again; XPU2 renders displaced copies that change shape, each as MoonRay shows it, at the shutter's close; copies over particles blur along their own particle when particles are born or die during the shutter |
| Deformed and animated meshes | ![yes](docs/images/feature-yes.svg) | Through Modo's evaluated geometry. New in 0.6.5: with RT on, a mesh follows a joint, a deformer or a falloff once you let go of it. |
| Alembic | ![yes](docs/images/feature-yes.svg) | Loaded as Modo meshes with streaming deformers, or as Alembic Streaming Meshes, moving over time with motion blur; read from the file itself, so fluids whose faces change render and blur along their velocities; Alembic Curves and Point Clouds untested |
| Curves, hair and Modo's Fur material | ![partly](docs/images/feature-partly.svg) | New in 0.6.4.1: a mesh's curves follow everything in its Curves panel as in Modo, MoonRay object overrides or not (Render Curves, Curve Radius in meters or pixels, Radius Gradient, Twist Gradient, Curve Start and End, Render Curve as Polygons with its Sides, Curve Refinement Angle); a Twist Gradient on a polygon tube that bends turns a little differently at its bends; hair grown from curves keeps its strand settings in the MoonRay Object tab's Hair section. Fur follows its guides (Direction, Direction + Length, Shape, Range and Clump, with Guide Range and Guide Length), its vector map and its width map; a guide's Blend Amount and Modo's Hair Material are not read |
| Weight and colour vertex maps | ![partly](docs/images/feature-partly.svg) | As values MoonRay's materials read, and the Shader Tree's Weight Map Texture layer, with weight maps; not in a scene with replicators or masks by item, Part or Selection Set. A notice names a weight map lost that way. New in 0.5.6: only the maps a material reads are sent, so a rig's bone weights no longer slow MoonRay down. |
| Modo's volume items | ![partly](docs/images/feature-partly.svg) | Rendered from a VDB file attached in the MoonRay controls |
| Blobs and particles | ![partly](docs/images/feature-partly.svg) | A mesh's loose points render as points. New in 0.5.6.3: Blob items as smooth surfaces around their particles and Sprite items as soft puffs of fog, in every engine, with motion blur; a few of their settings are left out with a notice; a Blob lit like a mesh, or unlit as Modo renders it (Light Links, Emitters and Volumes). |
| **Rendering** | | |
| Network rendering across machines | ![partly](docs/images/feature-partly.svg) | New in 0.5.4: not Modo's own network rendering, but Rhizome, which renders the frame or a range with XPU2 on every machine running a Rhizome node. Windows only |

### Where the plugin changes MoonRay

Besides the patches that build MoonRay on Windows, the plugin changes MoonRay where it renders something wrongly or
slowly for an artist: more than fifty MoonRay Source Overrides (two of them new in 0.6.5), each a checkbox in Preferences (MoonRay, MoonRay Source Overrides;
Auto's is under XPU), on by default; off renders as MoonRay's source does. Low-latency rendering, geometry loaded as binary,
smooth toon edges on coarse meshes, toon materials that denoise cleanly, the denoiser's guides cleaned first, toon lines
without gaps and apart from the shading, display filters given the inputs they need, n-gons triangulated cleanly,
blurred moving lights, fog in Cryptomatte, fog in front of see-through surfaces in alpha, lights seen by the camera in light outputs, each Cryptomatte sample
counted once, a stopped render finishing the tiles in hand, UsdPreviewSurface's specular colour, images without alpha
read as opaque, rough glass under a smooth surface, Auto rendering on the graphics card first, ocean waves, and, new in 0.5.6, a tilt-shift camera and premultiplied OpenEXR alpha; new in 0.5.6.1, shadow catchers and glass in alpha; new in 0.5.6.2, dense glitter in Vector and XPU; new in 0.6.5, lights that stay in their place through a lens, and display filters made once their light is in. A few additions have no
switch, such as three more pixel filters. Those that change MoonRay's own code are described in the [engineers' notes](patches/native-windows/README.md).
New in 0.5.5.1, the overrides are on in `moonray.exe` and XPU2 started by hand too, on a farm or a Rhizome node; set a variable to `0` to turn one off.

![A coarse and a subdivided toon torus in MoonRay, each with the override off and on](docs/images/toon-edges-subdivided.png)

*Smooth toon edges on coarse meshes: MoonRay's toon steps along the faces of a coarse mesh, and still, more finely, on
a subdivided one (left); with the override, both are smooth (right).*

![A ball of fog in front of two boxes, the fog's matte, and the boxes' matte without and with fog in Cryptomatte](docs/images/crypto-volumes.png)

*Fog in Cryptomatte: the render, the fog's own matte, and the boxes' matte as MoonRay makes it, solid behind the fog
(bottom left), and with the override, faded where the fog hides the box (bottom right).*

## Still to implement

- More of Modo's material: the Principled model's diffuse (which brightens with roughness in Modo) and smooth highlights under every model.
- Modo's cylinder, dome and photometric lights.
- Glass under Blinn and Ashikhmin, which lets through more light in Modo.
- The Shader Tree effects still left out (Modo has 218).
- Modo 17.1 on Windows, then macOS.
- Broader validation: more GPUs and drivers, clean-machine installs, very large scenes, recovery under load, and colour matching.

Each of these, and what MoonRay documents that the plugin has no control for yet (Alembic and USD procedurals, Arras and more), is in the [issue tracker](https://github.com/Pbaroque20/MoonRayForModo/issues).

**Production readiness:** this is a pre-production release, not a production-certified build. Some users have confirmed it works. Each release note says what was and was not checked.

Detailed implementation notes and recorded checks are in [docs](docs/). Plugin licensing is in [LICENSE](LICENSE); MoonRay and bundled assets retain their respective licenses. The plugin, with MoonLightIPR, XPU2, XPU2 Rhea and Rhizome, is under the Apache License 2.0 from release 0.6 (MIT before; see [NOTICE](NOTICE)). MoonLightIPR, the GPU preview engine, was created by Raphael Tobar; it is not a DreamWorks Animation product and is not affiliated with or endorsed by DreamWorks Animation (see [moonlightipr/NOTICE.md](moonlightipr/NOTICE.md)).
