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

**Current version: 0.7 — pre-production update.**

- **Characters move live in RT:** pull a joint, a morph or a deformer and the preview follows, in XPU2 and MoonLightIPR, while posing a heavy character stays smooth in Modo's own 3D view
- **Only what changes is drawn anew:** pull an object, a light or a joint, or press Undo, and the rest of the picture stays as clean as it was
- **The timeline plays live in RT,** and Render Booleans cut while you pull them
- **MoonLightIPR follows drags many times as fast,** with a temporal denoiser, and glass that stays clear
- **Scenes start sooner:** Sponza's first picture after a restart of the computer comes in 7 seconds instead of 41, and what you add to a scene shows up within a second or two
- **Large XPU2 renders show the whole picture first,** and the Diagnostics say how long another size would take
- **Modo stays quicker beside MoonRay,** and what MoonRay changes in Modo can be switched off in one place

[More on 0.7](docs/WHATS_NEW_07.md#new-in-07), with its fixes and how to update.

**Get it**

· [Download 0.7: the kit, the Windows runtime and the MoonRay content](https://github.com/Pbaroque20/MoonRayForModo/releases/tag/v0.7)

· [Installation instructions](docs/INSTALLATION.md)

**On this page**

· [Major features](#major-features)

· [What's new in 0.6](#whats-new-in-06) and [earlier versions](#earlier-versions)

· [MoonRay's features in the plugin](#moonrays-features-in-the-plugin) and [Modo's features in the plugin](#modos-features-in-the-plugin)

· [Known issues](#known-issues-in-07) and [limitations](#this-versions-current-limitations)

**For developers**

· [How it works: MoonRay on Windows, and the C++ adapter](docs/HOW_IT_WORKS.md)

· [Engineers' notes: where the plugin changes MoonRay](patches/native-windows/README.md)

Work on the next version goes on in the [MoonLightIPR branch](https://github.com/Pbaroque20/MoonRayForModo/tree/MoonLightIPR).

![The preview window in Modo: an attic full of toys, the Diagnostics at its right and the History of three renders below](docs/images/diagnostics-recommended.jpg)
<p align="right"><i>The preview window in Modo, with the History below the picture and the Diagnostics beside it</i></p>

## Major features

![Cellular automata scheduling in XPU2](docs/images/xpu2-cellular-scheduling.gif)

*Cellular automata scheduling in XPU2. Both CPU/GPU contribute asynchronously towards the image. Footage provided by Pixelwerk.*



https://github.com/user-attachments/assets/a8dbc13a-ab14-4112-a186-23514b1bdbe4

<p align="right"><i>XPU2 Rhea, realtime performance</i></p>

- **MoonRay XPU2**: a new hybrid renderer for previews. The processor and the graphics card work on the same picture at once, samples go where the picture is still noisy, and its pictures settle to MoonRay's own. Final renders come from MoonRay. *XPU2: Asynchronous Monte Carlo Path Tracer designed by Raphael Tobar. Not affiliated with or endorsed by DreamWorks Animation.* (Core architecture information can be found in [xpu2-foundation](https://github.com/Pbaroque20/xpu2-foundation).)
- **XPU2 Rhea** (new in 0.5.6): the realtime part of MoonRay XPU2, made to keep XPU2 smooth in any dense scene. Rhea keeps the light XPU2 renders on the scene's surfaces and projects it into each new view, so a camera move starts at once from a biased render and becomes XPU2's unbiased one as its samples come in, without avoiding MoonRay's expensive shaders. Its look since 0.6.4.2, Live materials, draws textures, metal, reflections and glass anew for every view. With XPU2 RT follows drags (Preview Preferences), every step of a viewport camera drag shows a picture. New in 0.6.6: lights, objects and an HDRI's rotation are followed as well, each with its shadows, and what was learned of the light stays when a light moves. New in 0.7: joints, morphs, Render Booleans and the timeline are followed too, and only what changes in the picture is drawn anew. *XPU2 Rhea: a surface radiance cache projector designed by Raphael Tobar. Not affiliated with or endorsed by DreamWorks Animation.*
- **Backplate and shadow catchers** (\*dwBackplate, new in 0.5.6.1): an HDRI and the photo shot with it, in one item. The HDRI lights the scene, the photo is seen behind it, in reflections and through glass, and the ground catches the scene's shadows; any mesh can be a shadow catcher. MoonRay, XPU2 and MoonLightIPR alike.
- **\*dwVintageCamera and \*dwVintageFilter** (new in 0.6.5): twenty vintage prime lenses traced through their glass, and film stocks with grain and halation, each with presets. MoonRay, XPU2 and MoonLightIPR show the same picture, with RT on too. New in 0.6.6: drags through the lens in XPU2 RT, and the glow of a hazy one at once.
- **History and Diagnostics** (new in 0.6.5): the last ten renders of a scene kept to compare two at a time, with their settings, time and noise, and settings recommended for a clean picture. New in 0.6.5.2: where the light comes from, bounce by bounce and lamp by lamp, and what holds it back, shown in the picture. New in 0.6.5.3: a crosshair and a note say what is there where you point.
- **Modo's tools in the preview** (new in 0.6.6): Move, Rotate, Scale and Transform have their handles in the picture, with your own hotkeys, action centers and the drop tool. A click selects the object or the light seen there.
- **Rhizome: rendering across machines** (MoonRay > Rhizome: Decentralized Rendering): a frame or a range rendered by XPU2 on every machine running a Rhizome node, machine to machine with no render server, and the picture comes out as one machine would render it. The same window starts a node, shows the machines at work and approves new ones. Two ways to set it up: Option 1, the kit installed on every machine; Option 2, head to headless nodes that need only the runtime folder ([Installation](docs/INSTALLATION.md#rendering-across-machines-with-rhizome)). Windows only. Confirmed by a user on 13 November 2026 between two computers: their main workstation (Ryzen 9 7950X, NVIDIA RTX 5090) and an AMD Ryzen Threadripper 1950X with an NVIDIA GTX 1080 Ti. That 1080 Ti is older than XPU2's GPU programs support, so the second machine renders its share on its processor (expected by design; not yet checked in that test's logs).
- **MoonLightIPR**: the plugin's own GPU preview engine (NVIDIA), which shows an approximation of MoonRay's picture moments after each edit. Since 0.5.4 it also makes final renders with the Render button, with its own AOVs and denoised beauty. New in 0.7: its drags are many times as fast, with a temporal denoiser, and it follows joints, Render Booleans and the timeline.
- **Smart Render** (XPU Only): MoonRay stops by itself once the picture is clean enough for the denoiser, and denoises it.
- **Safe Denoising**: stop a MoonRay render at any time and keep it, denoised. **Continue** takes it up where it stood.
- **Draft mode**: the scene as clean outlines, redrawn at once after a move, and while you drag. Press **Region** and drag to render just that part among the lines.
- **One dockable preview, three engines**: MoonRay for the full render, MoonRay LS for a quick low-sample look, and MoonLightIPR. **Important Parts First** renders the most detailed buckets before the plain ones.
- **MoonRay's own materials and items in Modo**: native MoonRay materials with a node graph editor, and 30 of MoonRay's lights, light filters, cameras, shapes and volumes as Modo items.
- **Modo scenes render in MoonRay**: Modo's lights, daylight, standard and Principled materials, textures, fur, curves, hair and instances are translated for you.
- **Compositor**: a node graph over a finished render's buffers, with nothing rendered again.
- **MoonRay scene and MaterialX import**: `.rdla` and `.rdlb` scenes come in whole; `.mtlx` materials become Shader Tree materials.
- **Outputs**: AOVs and light path expressions, one-click Cryptomatte, deep EXR, texture baking, and denoising with OptiX or Open Image Denoise.

\* Names with an asterisk are proposed candidates for extending MoonRay: classes written for this kit, not DreamWorks' own.

| | |
|---|---|
| ![A blue AC Cobra on a paved square, taken through a vintage lens](docs/images/vintage-lens-car.jpg) | ![A double rainbow in a rain curtain against a dark sky](docs/images/rainbow-double.png) |
| **\*dwVintageCamera**: an AC Cobra through a vintage lens | **\*dwRainVolume**: rain that makes its own rainbows |
| ![An orange coffee maker, the picture's corners darkened by the lens](docs/images/vintage-lens-coffee-maker.jpg) | ![A hero with a cape, in grainy black and white](docs/images/vintage-film-silver.jpg) |
| **\*dwVintageCamera**: the lens's vignette. Coffee maker by cekuhnen, CC BY | **\*dwVintageFilter**: the Silver monochrome film |
| ![The MoonShine graph editor with a material's nodes](docs/images/moonshine-editor.png) | ![The Compositor with a small graph](docs/images/compositor-window.png) |
| **The MoonShine graph editor** | **The Compositor**: a graph over a finished render |
| ![Glass and a coated material, in MoonRay and in MoonLightIPR](docs/images/moonlightipr-dwa_glass_coat.jpg) | ![Smart Render's noise reading during a render](docs/images/smart-render-noise.png) |
| **MoonLightIPR**: MoonRay (left), MoonLightIPR (right) | **Smart Render**: the noise falling, and where it will stop |
| <img alt="A MoonRay preview stopped part way, kept and denoised" src="https://github.com/user-attachments/assets/e06a1fc0-231d-4eac-8468-669d6f3e0ec3" /> | ![Draft with a region rendered among the lines](docs/images/preview-draft-region.png) |
| **Safe Denoising**: stopped part way, kept and denoised | **Draft mode**: a region rendered among the outlines |
| ![Modo's Fur material in MoonRay](docs/images/fur-extras.jpg) | ![Modern Hall, imported from MoonRay's scene files](docs/images/rdl-modern_hall.jpg) |
| **Modo's Fur material** rendered by MoonRay | **An imported MoonRay scene**: its own render (left), after the trip through Modo (right). Modern Hall by NewSee2l035, CC BY |

## What's new in 0.6

The newest, 0.7, is at the top of this page; all its notes, with their pictures, are in [What's new in 0.7](docs/WHATS_NEW_07.md). The versions of 0.6 open with a click, and all of their notes are in [What's new in 0.6](docs/WHATS_NEW_06.md); what was checked, and how, is in the [Parameter Soak Test results](docs/PARAMETER_SOAK_RESULTS.md).

<details>
<summary><b>0.6.6</b>: XPU2 RT follows your hand, an HDRI turned live, and Modo's own tools in the preview</summary>

- **XPU2 RT follows your hand while you drag:** up to five times as many pictures, shadows that move with what you drag, and a light you move no longer starts the picture over
- **Turn an HDRI and watch the light turn,** in the reflections too, while you drag its rotation
- **Vintage lenses in RT:** drags show the lens's bend, dark corners and haze, and a hazy lens has its soft glow at once
- **Modo's own Move, Rotate, Scale and Transform in the preview,** with your hotkeys, action centers and the drop tool; click a light in the picture to select it
- **MoonShine:** a whole texture set wired in one go, nodes dropped onto wires, one image for all fields, main inputs at the top
- **What you hide in Modo stays out of the picture,** and patterns set to *use reference space* stay in place on a bent mesh
- **Reset Render Settings,** and one look for all of the kit's windows

[All of 0.6.6](docs/WHATS_NEW_06.md#new-in-066)

</details>

<details>
<summary><b>0.6.5.3</b>: scenes keep their environment beside Octane or Cycles, and pictures with an alpha look as in Modo</summary>

- **Scenes keep their environment where Octane or Cycles is installed too:** the kit read the other renderer's settings as its own, and scenes you made or opened after the first came out black, clouds solid and spheres flat-sided
- **Pictures with an alpha channel look as they do in Modo:** HDRIs with odd alpha values no longer come out black, and see-through textures, leaves and decals have their right colours in every engine
- **Read a diagnostic image where you point:** a crosshair, and a note beside it with the noise, the samples or the light there

[All of 0.6.5.3](docs/WHATS_NEW_06.md#new-in-0653)

</details>

<details>
<summary><b>0.6.5.2</b>: Diagnostics shows where the light comes from, and heavy scenes open and move faster</summary>

- **Diagnostics shows where a picture's light comes from:** what each bounce and each lamp gives and what a limit cuts off, as pictures in the preview window too; set what you want and render once
- **Heavy scenes open and move faster:** with its textures converted, Sponza's first preview comes 16 seconds after you press RT where it took 27, converting them takes half as long, an edited mesh shows sooner, and Rhea follows the camera faster among many lamps
- **Light passes through clouds and air:** a texture on Dissolve no longer keeps the light from what is behind it
- **What you hide or switch off is out of the picture** as in Modo's own renderer: Groups, parents, hidden polygons
- **The kit checks its own files** after an update, says which are old or missing, and clears out what older versions left
- **Editing a heavy mesh no longer fills the memory,** and a scene Modo cannot evaluate no longer closes it

[All of 0.6.5.2](docs/WHATS_NEW_06.md#new-in-0652)

</details>

<details>
<summary><b>0.6.5.1</b>: dark places come out clean through a vintage lens</summary>

- **Dark places come out clean in XPU2 renders through a vintage lens:** no more black squares or blotches, and the denoiser leaves no grain on black things

[All of 0.6.5.1](docs/WHATS_NEW_06.md#new-in-0651)

</details>

<details>
<summary><b>0.6.5</b>: vintage lenses and film, the History, and settings recommended for a clean picture</summary>

- **Vintage lenses and film:** \*dwVintageCamera looks through twenty old prime lenses, traced through their glass, and \*dwVintageFilter develops the picture as film; both have presets and show in every preview
- **Lock film gate:** the picture takes the shape of the camera's film
- **History:** a scene's last ten renders to compare side by side, with their settings, time and noise
- **Diagnostics recommends settings for a clean picture,** with or without a denoiser, and tries them for you
- **Realtime keeps up with you:** up to twice as many pictures while you drag in Rhea, the whole view at once in XPU2 RT, and materials, films and compositor graphs that change as you drag a value
- **Motion blur follows the way a part really takes** in XPU2 and MoonLightIPR: propellers, rolling wheels, curved flights
- **The MoonShine graph editor and the Compositor look cleaner:** drag images in from Explorer, and drag numbers up and down
- **Rigged and deformed meshes follow in the preview, Save Checkpoints works again,** and 34 more fixes

[All of 0.6.5](docs/WHATS_NEW_06.md#new-in-065)

</details>

<details>
<summary><b>0.6.4.2</b>: Rhea's Live materials, faster loading, and an end to CUDA error 719</summary>

- **XPU2 no longer fails with CUDA error 719 when little RAM is free:** its own limit on RAM kept the graphics driver from the memory it needs, whatever the card
- **Live materials, Rhea's new look:** sharp textures, reflections that move with the camera and no blotches while you move a scene in XPU2 RT
- **Camera drags follow the mouse on heavy scenes,** and when you let go XPU2 comes in over the whole view, in five passes
- **Heavy scenes load several times faster:** a car of 10 million polygons is read in 37 s, where it took 157, and in 5 s after it was saved again
- **XPU2 and MoonLightIPR share one reading of the scene:** switching between them no longer holds Modo
- **MoonLightIPR shows display filters,** and with a denoiser on, filters go over the denoised picture
- **Report a Problem quotes the graphics driver** on why a GPU program failed

[All of 0.6.4.2](docs/WHATS_NEW_06.md#new-in-0642)

</details>

<details>
<summary><b>0.6.4.1</b>: tries again after a graphics card error, and curves follow Modo's Curves panel</summary>

- **XPU2 tries again after a graphics card error,** with larger GPU stacks (LGS on the status line), rather than leave the scene to MoonRay XPU
- **Another scene ends the last scene's renderers at once,** so that two scenes never share the graphics card
- **Curves follow everything in Modo's Curves panel:** Render Curves, Curve Radius in meters or pixels, its gradients, Start and End, Render Curve as Polygons and the Refinement Angle
- **Turning an environment picture by dragging lands** in XPU2 RT and MoonLightIPR, as a typed value does
- **Report a Problem sends the scene too,** and says where XPU2 failed
- **A runtime program that cannot start names the DLL it lacks,** and says when a file was left from an older runtime
- **The MoonRay Object tab has no Curves section:** curves follow Modo's Curves panel, overrides or not; hair keeps its strand settings in the Hair section

[All of 0.6.4.1](docs/WHATS_NEW_06.md#new-in-0641)

</details>

<details>
<summary><b>0.6.4</b>: fog, ice clouds, iridescent clouds and haze, and a progress window for animations</summary>

- **Atmospherics:** fog and clouds with glories and coronas (\*dwFogVolume), ice clouds with halos, sundogs and arcs (\*dwIceCloud), iridescent clouds (\*dwIridescentCloud), haze of dust or smoke, and moonbows by moonlight, each with presets
- **Render Animation:** a progress window you can cancel from (OK once it is done), the camera you choose, the preview's engine, and a question before it overwrites frames already there
- **The preview window has its own camera**, with camera navigation in the picture, and focus that shows its distance as you hover
- **Saving pictures:** Save Image as JPEG, or as a PNG with straight or premultiplied alpha; transparent backgrounds without a black halo in Photoshop, and no light rim where depth of field softens an edge
- **XPU2 takes more:** heavier scenes, as much geometry as the graphics card holds, scenes up to 100 km across, and scenes that name no camera
- **MoonRay and XPU2 for AVX2 processors** (System > Preferences > MoonRay > Processor), sharing the AVX build's files; OpenImageIO built without FFmpeg; every library of the runtime credited
- **Package for Render**, **fur that grows 17 to 29 times faster**, **wheels that blur along their arc**, and **Double Sided as in Modo**

[All of 0.6.4](docs/WHATS_NEW_06.md#new-in-064)

</details>

<details>
<summary><b>0.6.3.4.1</b>: the environment is never silently lost, and Dome Lights render</summary>

- **The environment never silently lost:** previews start fresh when another scene is rendered, an unreadable environment picture is made again, and the Render Log says why an environment is missing
- **Modo Dome Lights render** in every engine, by their colour, strength and picture
- **An HDRI's bright sun no longer speckles the picture**, and the three engines agree on it; MoonLightIPR's background gradient is smooth beside a picture
- **Rhea always ends on XPU2's picture**, and its status counts only what it has learned

[All of 0.6.3.4.1](docs/WHATS_NEW_06.md#new-in-06341)

</details>

<details>
<summary><b>0.6.3.4</b>: camera drags keep up on heavy scenes, and Report a Problem</summary>

- **Camera drags keep up on heavy scenes:** XPU2 RT follows a drag of a million-polygon scene with five to ten pictures a second, and letting go no longer holds Modo, so you can go straight from orbiting to panning
- **MoonLightIPR refines after a drag every time**, and **Hold at first samples** (Preview Preferences) keeps each change at its first samples until you Alt-click the picture or Modo's 3D view
- **MoonLightIPR reads the scene once:** no more 3-second pauses when the camera comes close to a texture, RT is switched on again or the Texture Manager is opened
- **Mesh Lights of any size, in every engine**, their shapes read many times faster; a MoonRay MeshLight with no Geometry shines from its Prototype
- **The rainbow in the right place** in XPU2 and MoonRay with the camera turned, and **Fit to Camera** for the rain curtain
- **Report a Problem** (MoonRay menu): a failed render reported on GitHub, with its logs, from your browser
- **Fixes:** hidden meshes come back in the preview when shown again; XPU2 takes a Volume Quality of 0 and keeps its shaders in a cache of its own; DwaBaseMaterial starts at Roughness 0.5 again; Invert on Image nodes is a checkbox

[All of 0.6.3.4](docs/WHATS_NEW_06.md#new-in-0634)

</details>

<details>
<summary><b>0.6.3.3</b>: sharp Render Boolean cuts, and ocean presets</summary>

- **Sharp Render Boolean cuts:** the cut face follows the part exactly, thin walls and corners included; where cut parts overlap the smaller fills the overlap, or the larger with **Reverse Mesh Priority**
- **Render Booleans and rounded edges update fast:** moving a Render Boolean or a part it cuts takes a fraction of a second on complex CAD parts; XPU2 takes it as a change to the scene, and MoonLightIPR follows the drag live
- **XPU2 shows heavy scenes sooner:** a scene with heavy subdivision or displacement shows its first picture within seconds, renders and animations too, and goes on to full detail without starting again
- **\*dwOcean presets:** a Preset popup starts a sea from Calm to Storm, a long swell, a lake or a tropical lagoon
- **Rounded Edge Width in your units**: millimetres, centimetres, metres, inches, microns or feet; type "5 mm" and the field turns to it
- **The preview fits its window** (Fit to window, the new default), and **Convert to MoonShine Network** for the materials selected in the Shader Tree (right-click)

[All of 0.6.3.3](docs/WHATS_NEW_06.md#new-in-0633)

</details>

<details>
<summary><b>0.6.3.2</b>: the Rounded Edge Overhaul</summary>

- **Rounded Edge Overhaul:** rounded edges look right on CAD models, drawn in the shading in every engine, without dark bands, or notches at the corners of n-gons
- **Highlights Only** for an object's rounded edges: they catch the light in their reflections, without darkening toward a face in shadow
- **Transfer Modo Rounded Edges Values to MoonRay Meshes** (MoonRay menu): Modo's materials' rounded edges onto each mesh's MoonRay tab
- **Rounded edges come from the MoonRay tab alone**, not from Modo's material Rounded Edge Width
- **Car windows render as glass again**, where glass modelled as two surfaces showed as a mirror
- **Rounded edges need nothing prepared**: nothing is baked for them, and the crease where two separate meshes meet is no longer rounded
- **XPU2 holds larger scenes** on the graphics card

[All of 0.6.3.2](docs/WHATS_NEW_06.md#new-in-0632)

</details>

<details>
<summary><b>0.6.3.1</b>: XPU2's final renders no longer restart</summary>

- **XPU2's final renders no longer restart** partway from a coarse picture: Render, renders to a file and animation frames start with the full scene
- **XPU2 renders scenes with more than 256 textures**, where it left them to MoonRay XPU
- **Texture-driven replicators** stay in XPU2 when a copy's placement comes out undefined: that copy is left out

[All of 0.6.3.1](docs/WHATS_NEW_06.md#new-in-0631)

</details>

<details>
<summary><b>0.6.3</b>: rain with rainbows, rounded edges, overlapping glass, and render booleans</summary>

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

[All of 0.6.3](docs/WHATS_NEW_06.md#new-in-063)

</details>

<details>
<summary><b>0.6.2</b>: MoonLightIPR's glass and coats as MoonRay's</summary>

- MoonLightIPR's glass and coats as MoonRay's: rough glass no longer milky inside, coated glass and paint as bright as in MoonRay
- MoonLightIPR draws more of MoonRay's scene: an independent clearcoat normal, a metal's edge colour, more light, camera and MoonShine settings
- Assign Selected to MoonRay Material Group: Assign Material to Selected puts an existing material on the selection
- every MoonRay camera's and light's own tab shows its controls again

[All of 0.6.2](docs/WHATS_NEW_06.md#new-in-062)

</details>

<details>
<summary><b>0.6.1</b>: MoonRay's lights are Modo's own lights</summary>

- MoonRay's lights are Modo's own lights, driven by Modo's light controls
- XPU2 renders light filters and IES lights on the graphics card
- XPU2 Rhea: XPU2 comes in from the centre of the view after a drag, cell by cell; no long re-preparation after big orbits
- Render Animation can keep the environment background in the beauty
- quicker previews and drags; MoonLightIPR follows the scene's bounces (water drops on a can no longer black)

[All of 0.6.1](docs/WHATS_NEW_06.md#new-in-061)

</details>

<details>
<summary><b>0.6</b>: the Pre-Production Checks update: every setting checked in every engine</summary>

- Every setting the plugin exposes was checked in MoonRay, XPU2 and MoonLightIPR by Parameter Soak Testing, and what the checks found is fixed.
- Modo's Tiles, Waveforms and 13 more Enhance: Modo textures look as Modo draws them.
- Every Modo procedural is a MoonShine node with its own picture.
- Triplanar projection works in every engine.
- MoonRay shows the Camera Background.
- From 0.6 the plugin, MoonLightIPR, XPU2, XPU2 Rhea and Rhizome are under the **Apache License 2.0**.

[All of 0.6](docs/WHATS_NEW_06.md#modos-textures-as-modo-draws-them)

</details>

## Earlier versions

Each version has its own notes and pictures.

**[0.5](docs/WHATS_NEW_05.md)**

- [0.5.7.1](docs/WHATS_NEW_05.md#new-in-0571): Rhea's vector look while you drag, glass that renders through, and a faster XPU2 on older processors
- [0.5.7](docs/WHATS_NEW_05.md#new-in-057): Shader Tree to MoonShine and back, IES lights, and a sparser, faster Rhea
- [0.5.6.3](docs/WHATS_NEW_05.md#new-in-0563): textures out of Modo's memory, new graph nodes, and XPU2 shaders that compile in half the time
- [0.5.6.2](docs/WHATS_NEW_05.md#new-in-0562): glitter in MoonLightIPR, and glitter crashes fixed
- [0.5.6.1](docs/WHATS_NEW_05.md#new-in-0561): the Backplate, shadow catchers on any mesh, and sparkling metallic paint
- [0.5.6](docs/WHATS_NEW_05.md#new-in-056): XPU2 Rhea for dense scenes, clean EXR edges, and a tilt-shift camera
- [0.5.5.1.2](docs/WHATS_NEW_05.md#new-in-05512): Draft View at interactive speed
- [0.5.5.1.1](docs/WHATS_NEW_05.md#new-in-05511): two crashes fixed, and Shader Tree masks as in Modo
- [0.5.5.1](docs/WHATS_NEW_05.md#new-in-0551): batch scene conversion, buffer choices, and more of Modo rendered as Modo does
- [0.5.5](docs/WHATS_NEW_05.md#new-in-055): heavy scenes start in seconds, and the Ocean Plane
- [0.5.4.3.1](docs/WHATS_NEW_05.md#new-in-05431): faster Rhizome exports, oceans that match, and a colour picker in the graph editor
- [0.5.4.3](docs/WHATS_NEW_05.md#new-in-0543): oceans in the MoonShine graph, and the graph editor in a viewport
- [0.5.4.2](docs/WHATS_NEW_05.md#new-in-0542): a hotfix for the Camera Background with MoonRay's EnvLight
- [0.5.4.1](docs/WHATS_NEW_05.md#new-in-0541): a hotfix for MoonLightIPR and realtime
- [0.5.4](docs/WHATS_NEW_05.md#new-in-054): rendering across machines with Rhizome, and Modo's Processing textures
- [0.5.3.2](docs/WHATS_NEW_05.md#new-in-0532): fire, fluids and faster volumes: VDB and Alembic sequences
- [0.5.3.1](docs/WHATS_NEW_05.md#new-in-0531): mesh lights, fur, checkers and heavy scenes: fixes and speed
- [0.5.3](docs/WHATS_NEW_05.md#new-in-053): lighter on memory, and XPU2 on several graphics cards and processors
- [0.5.2.2](docs/WHATS_NEW_05.md#new-in-0522): a hotfix for Smart Render, Safe Denoising and Draft
- [0.5.2.1](docs/WHATS_NEW_05.md#new-in-0521): XPU2 in half the graphics card's memory
- [0.5.2](docs/WHATS_NEW_05.md#new-in-052): XPU2 renders Modo's procedural textures, fur, animations and moving objects
- [0.5.1](docs/WHATS_NEW_05.md#new-in-051): graph editor presets, multi-part EXRs, and a car paint
- [0.5](docs/WHATS_NEW_05.md#moonray-xpu2): MoonRay XPU2, the processor and the graphics card at work on one picture

**[0.4](docs/WHATS_NEW_04.md)**

- [0.4.3.1](docs/WHATS_NEW_04.md#new-in-0431): large scenes read faster, and adding geometry no longer stops the preview
- [0.4.3](docs/WHATS_NEW_04.md#new-in-043): scenes load far faster before a render starts
- [0.4.2.1](docs/WHATS_NEW_04.md#new-in-0421): a hotfix: the graph editor's Live material preview
- [0.4.2](docs/WHATS_NEW_04.md#new-in-042): MoonRay's display filters and cameras, Cryptomatte, and export to MoonRay's scene files
- [0.4.1](docs/WHATS_NEW_04.md#new-in-041): the toon material, and ramps edited with the mouse
- [0.4](docs/WHATS_NEW_04.md#new-in-04): Smart Render, the Compositor and MoonLightIPR Playblast

**0.3**

- [0.3.51](docs/WHATS_NEW_0351.md): Safe Denoising with Continue, and hair, fog and clouds in MoonLightIPR
- [0.3.50](docs/WHATS_NEW_0350.md): the MoonLightIPR preview, the graph editor, and MoonRay's scenes and MaterialX imported

## Currently implemented

- Native Windows rendering: CPU/AVX and NVIDIA XPU, with XPU → Vector → Scalar fallback.
- Interactive preview: dockable window, live updates, draft and region rendering, a colour probe, worker-tile/bucket overlays, the quick MoonRay LS engine, and the realtime MoonLightIPR GPU engine with playblasts.
- Materials: native MoonRay materials with their own forms, a visual node editor, material preview, and MaterialX import.
- Modo scene translation: standard and Principled materials, image textures, normal/bump maps, procedurals, lights, daylight, environments, subdivisions, instances, replicators, curves and hair—with the limits below.
- MoonRay items: lights, light filters, cameras, analytic shapes and volumes with their own properties.
- Render outputs: configurable AOVs, Cryptomatte surface categories, buffer switching, deep EXR, texture baking, a compositor over the finished buffers, and denoising (OptiX or Open Image Denoise) that survives a stopped render.
- Workflow tools: ACES/sRGB/OCIO view transforms and LUTs, animation output and recovery controls, an asset library with MoonRay's example scenes, and RDL scene import.

## Known issues in 0.7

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

- **Windows and Modo 16.1v9 only.** XPU and MoonLightIPR need an NVIDIA GPU, and so does XPU2 except with its Devices preference set to the processor only. They have been tested on an RTX 3090 and by testers on other NVIDIA cards; XPU2 renders on the processor where the card is older than an RTX 20 series. 32 GB of RAM recommended for XPU2: compiling its shaders takes up to about 21 GB on its own, or about 12 GB one part at a time, which a computer with 16 GB may not manage; they can be compiled with Modo closed ([Installation](docs/INSTALLATION.md#compiling-xpu2-shaders-without-opening-modo)).
- **MoonLightIPR is an approximation.** It matches MoonRay closely on many scenes but not all; [moonlightipr/README.md](moonlightipr/README.md) says how closely, scene by scene, and what it leaves out.
- **Modo parity is partial.** Only Modo's own lights and standard/Principled materials are matched. Blinn and Ashikhmin highlights are matched to Modo's by measurement (the lobe, roughness and strength that came closest to Modo's own renders), closely once the roughness is 0.2 or more and loosely below that; a roughness driven by an image is matched the same way. A Modo material's smoothing angle is followed, except on a mesh of more than 300,000 faces, which is smoothed all over and named in a notice. Under Principled, Modo's diffuse brightens with roughness and MoonRay's does not. Anisotropy runs along the material's UV map, with its strength fitted to Modo's renders. Rough environment reflections come out dimmer in MoonRay. Specular Tint, Flatness and a reflection amount apart from specular have nothing like them in MoonRay's material and are named in a notice. Modo's cylinder lights are left out, with a notice; MoonRay's own cylinder light and volume items stand in. Modo's own group light linking is translated but experimental; check it against Modo.
- **MaterialX is a supported subset**: Standard Surface, OpenPBR and glTF surfaces made of images, maths, mixes, remaps, UV transforms and MoonRay's own maps. Nodes outside that subset are not read.
- **RDL import leaves a few things out**, and names each in its report. This comes with the format: an RDL file is MoonRay's own description of a scene, and it can hold things Modo has nothing to turn them into. MoonRay item kinds with no Modo counterpart, ways of instancing Modo cannot express (instances read from a point file, some instancing methods), and render outputs Modo's settings have no place for are left out and named, rather than turned into something that would render differently. Motion, values and words that differ face by face or point by point, subdivision creases and meshes filled with fog do come in.
- **Geometry**: some instancing, motion, subdivision, UV-projection and normal-map cases differ from Modo. A mesh that mixes polygon kinds or needs per-polygon projection is read the slower way. A shadow a coarse mesh casts on itself, as a torus's on the inside of its hole, follows its faces, in MoonRay and MoonLightIPR alike; subdivision smooths it.
- **Cryptomatte**: mattes are picked in the preview and named on objects and materials; the compositor's Cryptomatte node works on finished MoonRay renders.
- **Preview**: some edits still need the whole scene read again; the compositor works on finished MoonRay renders, not on MoonLightIPR's. Safe Denoising and Continue are for the MoonRay engine, XPU2 included.

### MoonRay's features in the plugin

Comparison audit between MoonRay 2026.29.1's source and the current plugin.

<details>
<summary>Open the table of MoonRay's features</summary>

| MoonRay feature | Plugin | Notes |
|---|:---:|---|
| CPU rendering (scalar and vector) | ![yes](docs/images/feature-yes.svg) | AVX build |
| XPU rendering on the graphics card | ![yes](docs/images/feature-yes.svg) | NVIDIA only. XPU2, the plugin's own GPU renderer (new in 0.5), renders previews by default, and Render to a File and animations; new in 0.5.5, it renders deep EXRs and Safe Denoising with Continue itself (deep EXRs of scenes with volumes stay with MoonRay). XPU2 takes about half the graphics card memory it did before 0.5.2.1. XPU2 needs a third of the texture memory, and less of the card; it renders on every NVIDIA card in the machine and every processor, past 64 threads, with each card and processor switched on or off in Preferences > MoonRay > XPU2 > Device Management, and its workers and texture memory placed by NUMA node on two-socket and many-die machines. Compile XPU2 Shaders compiles only the kinds of card that are not up to date, and names a new one. New in 0.5.5.1: Render Animation chooses MoonRay (XPU), MoonRay (XPU2) or MoonLightIPR for its frames, whichever renders the preview; and XPU2 renders scenes with dozens of 4K textures to the end, where they stalled after its first passes and went over to MoonRay XPU, and readies them sooner. With it, Compile XPU2 Shaders once more. New in 0.5.6: XPU2 RT draws a camera move at once with Rhea, from what XPU2 has already rendered, and XPU2's own picture fades in over it (every step of a drag with XPU2 RT follows drags); XPU2 previews start sooner. With it, Compile XPU2 Shaders once more. New in 0.5.6.3: the processor and the graphics card give the same picture, and the same from one render to the next; Compile XPU2 Shaders goes one module at a time by itself where memory is short. With it, Compile XPU2 Shaders once more. New in 0.5.7: XPU2 Rhea keeps its light sparsely, finely only where it changes and as smooth gradients between, faster, also in its cache on disk; XPU2's light fades in over Rhea's picture area by area; Rhea outlines, a preference (on by default), draws black outlines over Rhea's picture. New in 0.5.7.1: on processors without FMA (before 2013), XPU2's processor share about 2.3× faster, its picture matching the graphics card's far more closely; Rhea no longer flashes a coarse picture where it knows the view. With it, Compile XPU2 Shaders once more. New in 0.6.1: XPU2 renders light filters on the graphics card, so scenes with IES lights or light filters no longer render on the processor alone; after a drag, XPU2's picture comes in over Rhea's cell by cell from the centre of the view, each cell fading in once done; Rhea uses every processor thread but one. With it, Compile XPU2 Shaders once more. New in 0.6.2: a scene with no meshes stays in XPU2; Light and Material Samples go up to 16. With it, Compile XPU2 Shaders once more. New in 0.6.3: animations render to the end at any size in XPU2; Compile XPU2 Shaders takes about half as long. With it, Compile XPU2 Shaders once more. New in 0.6.3.1: Generation Samples 8 by default, about twice as fast for nearly the same picture, and OpenQMC sampling on; final renders no longer restart from a coarse picture; scenes with more than 256 textures stay in XPU2. New in 0.6.3.2: scenes with many rounded edges where meshes meet stay in XPU2. New in 0.6.4.2: XPU2's limit on RAM no longer counts the graphics card's memory, which ended it with CUDA error 719 where little RAM was free; Rhea draws in Live materials, its new look, and hands over to XPU2 in five passes over the whole view; heavy scenes start sooner. Its light and bounce samples after the first bounce are drawn from [OpenQMC](https://github.com/AcademySoftwareFoundation/openqmc), the Academy Software Foundation's sampling library, by default since 0.6.3.1; the pixel, lens, shutter and first-hit samples come from XPU2's own evenly spread (Sobol) sampler, with OpenQMC on or off. |
| Progressive rendering, and region rendering | ![yes](docs/images/feature-yes.svg) | The preview window, and the graph editor's MoonRay Widget. The widget renders under MoonRay LS, which is quicker. The widget renders with XPU2, at 1024 to 4096 samples, with a Scale for the ball. New in 0.5.5.1: a preview of any size shows as it renders (4K ones stayed black until done), its pictures' memory said in the MoonRay Terminal and, when large, among the notices; and MoonLightIPR's realtime can follow a drag of the camera or of items as it happens (Preview Preferences, Follow drags, off by default), each step at one sample a pixel, keyed items in scenes with motion blur among them, the preview saying so when Modo keeps it from following; a preview of any size is shown in the window itself too (a 4K one said "Cannot display buffer"). New in 0.5.5.1: under XPU2, Show Handoff Tiles (the preview window's Options) fills the tiles the GPU handed to the processor (orange) and those holding provisional samples (blue), half see-through, until they are rendered in full. New in 0.5.5.1.1: over renders only, not over realtime. New in 0.6.5: the preview keeps a scene's last ten renders in its History, to compare split or by their difference. New in 0.6.6: XPU2 RT follows drags of lights, objects and an environment picture's rotation, with their shadows and reflections. New in 0.7: a region drawn while RT runs goes on from the picture that is there, and the timeline plays live in RT. |
| Cameras: perspective, orthographic, fisheye, spherical, dome | ![yes](docs/images/feature-yes.svg) | MoonRay camera items, or Modo's camera. A Modo camera converted to any of them in its place (animation kept), and changed back to a Modo camera; a Camera Sequence keying cameras to ranges of frames, and MoonRay cameras that are Modo cameras, looked through in the viewport by their lens with Modo's resolution gate. A MoonRay camera sees as near as a Modo camera unless Near is set, and a new one starts where the render camera stands. dw Perspective and Orthographic cameras take the Modo camera's lens, edited in its own tabs. New in 0.5.6: a tilt-shift camera, \*dwTiltShiftCamera, whose lens tilts to lean the plane of focus, to keep a whole receding ground sharp or for the miniature look (a Source Override, on by default). New in 0.6.2: every MoonRay camera's own tab shows its controls again, the tilt-shift camera's lens tilt and tilt direction among them. New in 0.6.5: \*dwVintageCamera, twenty vintage prime lenses traced through their glass, with presets and a film gate the picture can follow, in every engine. |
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
| Fog, haze and clouds with glories, coronas and halos | ![yes](docs/images/feature-yes.svg) | New in 0.6.4: \*dwFogVolume (fog, cloud or a haze of dust, smoke, sea salt or sulfate: a glory around your shadow, a corona about the sun, a fogbow), \*dwIceCloud (the 22 and 46 degree halos; with settling crystals, sundogs and arcs) and \*dwIridescentCloud (iridescent edges near the sun), with presets, by the sun or the moon |
| Rain volume with rainbows | ![yes](docs/images/feature-yes.svg) | New in 0.6.3: \*dwRainVolume, rain whose drops make the primary and secondary rainbows from their own optics; Infinite Depth, Hide Drops, Feather and Rainbow Bands. New in 0.6.3.4: the bows where MoonLightIPR draws them in XPU2 and MoonRay too, with the camera turned, and Fit to Camera sizes the curtain to the camera's frame. |
| Motion blur | ![yes](docs/images/feature-yes.svg) | Final renders and previews, with moving lights blurred too. New in 0.5.5: every engine, realtime included, blurs whenever the Motion Blur of the camera rendered through (the Camera Sequence's for the frame, a MoonRay camera chosen, else the render camera) or of the render settings is on, and the Preview Preferences' switches are gone; MoonLightIPR shows fast-turning parts where they stand at the frame, blurred along their turn. XPU2 traces moving objects on the GPU, subdivision surfaces that move or change shape among them. MoonLightIPR playblasts show it when it is active. New in 0.6.5: in XPU2 and MoonLightIPR a part blurs along the way it really takes, by as many moments as the camera's Rotation Motion Keys, or more where it turns further; MoonRay and MoonRay XPU go by the shutter's two ends. |
| Depth of field | ![yes](docs/images/feature-yes.svg) | A polygon or disc bokeh, by sides and angle, or an image. MoonRay's two bokeh weight settings, which it does not use, are marked as having no effect. With the Modo camera's lens, a bokeh image turns bokeh on. New in 0.5.5.1: MoonLightIPR's alpha and its other AOVs are blurred by depth of field as its picture is. New in 0.6.5: an area light the camera sees stands in its place through it in Vector and XPU modes as well (a Source Override, on by default). |
| DWA materials (base, metal, fabric, skin, layer, mix and the rest) | ![yes](docs/images/feature-yes.svg) | Two Sided and Color Correct take the other DWA materials as their inputs, and a layer or two-sided material missing an input no longer crashes MoonRay. New in 0.5.6.2: their glitter (metallic flakes) in MoonLightIPR, each flake where MoonRay puts it, and dense glitter no longer crashing MoonRay's Vector and XPU modes. New in 0.5.7: Shader Tree to MoonShine makes plain Modo materials DWA materials too, so the graph editor opens on them; MoonShine to Shader Tree turns them back into Modo materials and texture layers. |
| Hair, toon and USD Preview Surface materials | ![yes](docs/images/feature-yes.svg) | Toon edges smooth on coarse meshes, and toon renders that denoise cleanly, each a preference; a new toon material is brightest facing the light |
| Switch and Ray Switch materials | ![yes](docs/images/feature-yes.svg) | In the node editor |
| Maps, normal maps and displacement nodes | ![yes](docs/images/feature-yes.svg) | In the node editor, with a Bump node turning a height image into the normal (a Source Override, on by default), and the Shader Tree's Displacement and Stencil layers. Since 0.5.4.3: Ocean and Ocean Foam nodes, wind-driven waves and their foam for a Vector Displacement, fitted to the mesh by Tiles Across (a Source Override, on by default). New in 0.5.5: MoonLightIPR splits a displaced mesh finely near the camera and coarsely far from it, within the same number of triangles. New in 0.5.6.3: a displaced mesh read as modeled is cut finely enough to show its relief, by Modo's Displacement Rate and Minimum Edge Length, within a triangle budget (a large displaced plane rendered flat, or ran out of memory read as Modo evaluated geometry); Smooth Positions followed in every engine; displaced hard edges stay sharp, as Modo shades them (a Source Override, on by default); picking one tile of a UDIM set in an Image node uses the whole set (`hero_color.1002.exr` with its siblings becomes `hero_color.<UDIM>.exr`). New in 0.6.1: an image node names its image in its header; View > Show Support For no longer marks the Bump node as not drawn by MoonLightIPR, which draws it. New in 0.6.5: images are dragged in from Explorer, and one left at First UV map takes the UV map that covers the material's polygons. New in 0.6.6: Texture Set wires a list of images by their names; a node dropped on a wire goes in between; *use reference space* keeps a pattern in place on a deformed mesh, in MoonRay and XPU2; XPU2 renders ProjectTriplanarMap, ProjectTriplanarNormalMap and ProjectCameraMap. |
| Switch displacement | ![yes](docs/images/feature-yes.svg) | In the node editor |
| Display filters (colour correct, toon, halftone and the rest) | ![yes](docs/images/feature-yes.svg) | All 18, as MoonRay items; each a preview buffer and an EXR channel. New in 0.6.4.2: MoonLightIPR's preview shows them too, but for those that read an output it does not make (Shadow); with a denoiser on, a filter that reads the beauty goes over the denoised picture, in the preview and in saved files. New in 0.6.5: \*dwVintageFilter, film stocks with grain and halation, with RT on too; with a denoiser on, the buffer list has each filter as rendered and over the denoised picture. |
| Uniform and adaptive sampling, light sampling, bounce limits, clamping | ![yes](docs/images/feature-yes.svg) | Render Settings. Settings a sampling mode does not use are greyed, and MoonRay LS samples adaptively or uniformly, chosen in Preview Preferences. New in 0.5.6.1: every Render Setting is also a channel of the Render item, listed, filtered, keyed and linked in the Channels viewport. With many lights, Light Sampling: Adaptive with Light Quality 0 renders much faster. New in 0.6.5: Diagnostics recommends sampling settings from a render's own noise. |
| Shadow terminator fix, Russian roulette, roughness clamp, texture blur, same noise every frame, tile order | ![yes](docs/images/feature-yes.svg) | Render Settings |
| Volume quality and overlap settings | ![yes](docs/images/feature-yes.svg) | |
| Volume attenuation and contribution factors | ![yes](docs/images/feature-yes.svg) | Render Settings, Volumes, with the phase attenuation factor; MoonLightIPR follows them |
| Pixel filters: box, cubic and quadratic B-spline | ![yes](docs/images/feature-yes.svg) | Also Gaussian, Triangle and Blackman-Harris, added by the plugin |
| Adaptive tessellation by screen error | ![yes](docs/images/feature-yes.svg) | Displacement Tessellation in Render Settings, following Modo's Displacement Rate, or per object. New in 0.5.6.3: adaptive for every displaced mesh, never finer than Modo's Minimum Edge Length. |
| Global switches: displacement, subsurface, shadows, lights seen by the camera, geometry resolution, dicing camera | ![yes](docs/images/feature-yes.svg) | Render Settings, Global Switches. New in 0.6.6: MoonLightIPR follows Lights Seen by the Camera. |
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

</details>

### Modo's features in the plugin

Comparison audit between Modo 16.1v9 and the current plugin: what of a Modo scene MoonRay renders as Modo does.

<details>
<summary>Open the table of Modo's features</summary>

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
| Render and Visible of items, their parents and Groups | ![yes](docs/images/feature-yes.svg) | New in 0.6.5.2: as in Modo's own renderer, for objects and lights alike, checked against 728 of its renders: a Group set not to render hides what is in it, a parent only with No (Hide Children). Polygons you hide stay out of the picture in scenes that render Modo evaluated geometry. New in 0.6.6: what H or Render Hide Selected hides stays out in every scene, polygons and Undo included. |
| Instances and replicators | ![yes](docs/images/feature-yes.svg) | Replicators through Modo's evaluated geometry. New in 0.5.5: a replicator's hidden prototype stays hidden, and replicators no longer stop MoonLightIPR's preview with a motion blur error; a camera move among moving replicators no longer reads the scene again; XPU2 renders displaced copies that change shape, each as MoonRay shows it, at the shutter's close; copies over particles blur along their own particle when particles are born or die during the shutter |
| Deformed and animated meshes | ![yes](docs/images/feature-yes.svg) | Through Modo's evaluated geometry. New in 0.6.5: with RT on, a mesh follows a joint, a deformer or a falloff once you let go of it. New in 0.6.6: a pattern set to use reference space bends with the mesh. New in 0.7: with RT on, the mesh follows while you pull the joint, morph or deformer, in XPU2 and MoonLightIPR. |
| Alembic | ![yes](docs/images/feature-yes.svg) | Loaded as Modo meshes with streaming deformers, or as Alembic Streaming Meshes, moving over time with motion blur; read from the file itself, so fluids whose faces change render and blur along their velocities; Alembic Curves and Point Clouds untested |
| Curves, hair and Modo's Fur material | ![partly](docs/images/feature-partly.svg) | New in 0.6.4.1: a mesh's curves follow everything in its Curves panel as in Modo, MoonRay object overrides or not (Render Curves, Curve Radius in meters or pixels, Radius Gradient, Twist Gradient, Curve Start and End, Render Curve as Polygons with its Sides, Curve Refinement Angle); a Twist Gradient on a polygon tube that bends turns a little differently at its bends; hair grown from curves keeps its strand settings in the MoonRay Object tab's Hair section. Fur follows its guides (Direction, Direction + Length, Shape, Range and Clump, with Guide Range and Guide Length), its vector map and its width map; a guide's Blend Amount and Modo's Hair Material are not read |
| Weight and colour vertex maps | ![partly](docs/images/feature-partly.svg) | As values MoonRay's materials read, and the Shader Tree's Weight Map Texture layer, with weight maps; not in a scene with replicators or masks by item, Part or Selection Set. A notice names a weight map lost that way. New in 0.5.6: only the maps a material reads are sent, so a rig's bone weights no longer slow MoonRay down. |
| Modo's volume items | ![partly](docs/images/feature-partly.svg) | Rendered from a VDB file attached in the MoonRay controls |
| Blobs and particles | ![partly](docs/images/feature-partly.svg) | A mesh's loose points render as points. New in 0.5.6.3: Blob items as smooth surfaces around their particles and Sprite items as soft puffs of fog, in every engine, with motion blur; a few of their settings are left out with a notice; a Blob lit like a mesh, or unlit as Modo renders it (Light Links, Emitters and Volumes). |
| **The viewport's tools** | | |
| Move, Rotate, Scale and Transform, action centers, selecting | ![yes](docs/images/feature-yes.svg) | New in 0.6.6: in the preview's picture as in Modo's viewport, with RT or Draft on, by your own hotkeys; each drag is one Undo. |
| **Rendering** | | |
| Network rendering across machines | ![partly](docs/images/feature-partly.svg) | New in 0.5.4: not Modo's own network rendering, but Rhizome, which renders the frame or a range with XPU2 on every machine running a Rhizome node. Windows only |

</details>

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
- Modo's cylinder lights.
- Glass under Blinn and Ashikhmin, which lets through more light in Modo.
- The Shader Tree effects still left out (Modo has 218).
- Modo 17.1 on Windows, then macOS.
- Broader validation: more GPUs and drivers, clean-machine installs, very large scenes, recovery under load, and colour matching.

Each of these, and what MoonRay documents that the plugin has no control for yet (Alembic and USD procedurals, Arras and more), is in the [issue tracker](https://github.com/Pbaroque20/MoonRayForModo/issues).

**Production readiness:** this is a pre-production release, not a production-certified build. Some users have confirmed it works. Each release note says what was and was not checked.

Detailed implementation notes and recorded checks are in [docs](docs/). Plugin licensing is in [LICENSE](LICENSE); MoonRay and bundled assets retain their respective licenses. The plugin, with MoonLightIPR, XPU2, XPU2 Rhea and Rhizome, is under the Apache License 2.0 from release 0.6 (MIT before; see [NOTICE](NOTICE)). MoonLightIPR, the GPU preview engine, was created by Raphael Tobar; it is not a DreamWorks Animation product and is not affiliated with or endorsed by DreamWorks Animation (see [moonlightipr/NOTICE.md](moonlightipr/NOTICE.md)).
