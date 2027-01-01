# Images in the documents

Most of these pictures were made while 0.3.50.1 was being checked; the MoonRay Source Overrides' come from the checks in `patches/native-windows/README.md`. They were made on one machine (RTX 3090), at small sizes and low sample counts: they are there to show what was compared, not to show the renderer at its best. The noise in them is the sample count.

\* Names with an asterisk are proposed candidates for extending MoonRay: classes written for this kit, not DreamWorks' own.

## Imported MoonRay scenes (`rdl-*.jpg`)

Each shows a scene rendered by MoonRay from its own files on the left, and on the right the same scene after **Import MoonRay Scene (RDL)** brought it into Modo and the plugin wrote it back out for MoonRay. Both at 400 pixels wide, 36 samples a pixel. Made by `tools/check_rdl_import.py --compare`.

The scenes are from [MoonRay's published example scenes](https://docs.openmoonray.org/getting-started/test-scenes/), which are the pbrt-v3 versions curated by Benedikt Bitterli ([Rendering Resources](https://benedikt-bitterli.me/resources/)), converted to RDL by DreamWorks:

| Picture | Scene | Author | License |
|---|---|---|---|
| `rdl-bedroom.jpg` | Bedroom | SlykDrako | CC0 |
| `rdl-contemporary_bathroom.jpg` | Contemporary Bathroom | Mareck | CC0 |
| `rdl-glass-of-water.jpg` | Glass of Water | aXel | CC0 |
| `rdl-veach-bidir.jpg` | Veach, Bidir Room | Benedikt Bitterli | CC0 |
| `rdl-veach-mis.jpg` | Veach, MIS | Benedikt Bitterli | CC0 |
| `rdl-coffee_maker.jpg` | Coffee Maker | cekuhnen | CC BY |
| `rdl-country_kitchen.jpg` | Country Kitchen | Jay-Artist | CC BY |
| `rdl-modern_hall.jpg` | Modern Hall | NewSee2l035 | CC BY |
| `rdl-salle_de_bain.jpg` | Salle de bain | nacimus | CC BY |
| `rdl-the_wooden_staircase.jpg` | The Wooden Staircase | Wig42 | CC BY |

`rdl-test-curves.jpg` and `rdl-test-multi-level-instances.jpg` are two of the test scenes in MoonRay's own source (`testdata`), which is under the Apache License 2.0.

## The graph editor, curves and car paint flakes

- `graph-editor.png`, `graph-editor-materialx.png`: the material graph editor in Modo 16.1v9, with a MoonRay material and with the Car Paint from [AMD's GPUOpen MaterialX Library](https://matlib.gpuopen.com/main/materials/all) (MIT License or public domain). The material preview in the editor's corner uses the MoonRay Widget model, whose notice the editor shows.
- `curves-tubes.jpg`: curves on a mesh rendered as tubes, MoonRay on the left and MoonLightIPR on the right, from `tools/probe_curves.py`.
- `materialx-flakes.jpg`: the same Car Paint close up, MoonRay on the left and MoonLightIPR on the right, from `tools/render_materialx.py`.
- `materialx-flakes-preview.png`: that material in the preview window with each engine, from `tools/probe_materialx.py`.

## Others

- `preview-window.png`: the MoonRay Preview window in Modo 16.1v9, rendering The Wooden Staircase (Wig42, CC BY) after import. The yellow squares are the tiles being worked on.
- `view-transforms.jpg`: one linear render of Modern Hall (NewSee2l035, CC BY) shown three ways: plain sRGB, ACES (sRGB display), and highlight compression + sRGB.
- `moonlightipr-*.jpg`: the same scene in MoonRay on the left and MoonLightIPR on the right, from `tools/compare_moonlightipr.py`. The scenes are built by that script.

## MaterialX materials (`moonlightipr-materialx-*.jpg`)

Five materials from [AMD's GPUOpen MaterialX Library](https://matlib.gpuopen.com/main/materials/all), imported with **Import MaterialX Material** and put on a ball: MoonRay on the left, MoonLightIPR on the right. Car Paint, TH Wood Table, Pale Pink Carrara Marble, Indigo Palm Wallpaper and Fresco Decor Wallpaper. The library publishes its materials under the MIT License or as public domain; four of the five files carry the MIT terms in the file itself. Made by `tools/render_materialx.py`.

![Car Paint](moonlightipr-materialx-Car_Paint.jpg)
![TH Wood Table](moonlightipr-materialx-TH_Wood_Table.jpg)
![Pale Pink Carrara Marble](moonlightipr-materialx-Pale_Pink_Carrara_Marble.jpg)
![Indigo Palm Wallpaper](moonlightipr-materialx-Indigo_Palm_Wallpaper.jpg)
![Fresco Decor Wallpaper](moonlightipr-materialx-Fresco_Decor_Wallpaper.jpg)

## All ten example scenes

Left of each pair: MoonRay's render from the scene's own files. Right: after import into Modo.

![Bedroom](rdl-bedroom.jpg)
![Contemporary Bathroom](rdl-contemporary_bathroom.jpg)
![Country Kitchen](rdl-country_kitchen.jpg)
![Salle de bain](rdl-salle_de_bain.jpg)
![Modern Hall](rdl-modern_hall.jpg)
![Coffee Maker](rdl-coffee_maker.jpg)
![Glass of Water](rdl-glass-of-water.jpg)
![The Wooden Staircase](rdl-the_wooden_staircase.jpg)
![Veach, Bidir Room](rdl-veach-bidir.jpg)
![Veach, MIS](rdl-veach-mis.jpg)

## MoonLightIPR: subdivision

![A subdivided cage, in MoonRay and in MoonLightIPR](moonlightipr-subdivision.jpg)

## PBR validity (`pbr-validity-*.jpg`)

The dragon test scene rendered by XPU2 in the preview window with Preferences > MoonRay > Renderer > Diagnostics > PBR validity output on, 1280 x 720 at 16 samples a pixel average: `pbr-validity-dragon.jpg` is the beauty beside the PBR validity picture, `pbr-validity-window.jpg` the whole window. MoonRay XPU's validity picture is the same. Made by `tools/probe_pbr_validity_shots.py`.

## 0.5.2.x pictures

- `graph-editor-groups.webp`: a DwaBaseMaterial node in the graph editor with its inputs in folding groups, beside Properties.
- `Leaf.webp`: a tree's leaves rendered in XPU2 once its graphics card memory was halved in 0.5.2.1 (32 GB and a crash before, 20 GB after). Picture by Pixelwerk.
- `xpu2-bokeh-image.jpg`: eight lights 20 m away with focus at 8 m, through the hexagonal bokeh image of a user's scene; MoonRay (scalar) left, XPU2 right, 1,024 samples a pixel. Total light within 0.2 %, each shape's centre within a tenth of a pixel.
- `xpu2-texture-memory-grass.jpg`: a 960 x 540 crop at full size of a grass scene with 8K maps; XPU2 holding its textures in floats (4 GB on the card) left, in a third of the memory (1.4 GB) right.

## 0.5.3.1 pictures

- `mesh-lights-engines.jpg`: two Modo Mesh Lights with shown Prototypes facing the floor (a square of two quads; an octagon beside a quad and a triangle), radiance 3, Visible to Camera on, lighting a grey ball; Modo's own render top left, MoonRay (vector) top right, XPU2 bottom left, MoonLightIPR bottom right (tools/probe_mesh_light_all_engines.py).
- `preview-preferences-realtime-xpu.png`: the preview window's Preview Preferences, with Realtime with standard XPU (Off, On the processor, On the graphics card) and PBR validity under Diagnostics.

## Toon lines with gaps (`toon-line-gaps-*.png`)

`toon-line-gaps-head.png`, `-face` and `-shoulder` by Ironic3D, a tester, used with credit: a toon head rendered before the Toon lines without gaps override, its lines doubled and dashed. `toon-line-gaps-head.png` is the whole picture, `toon-line-gaps-face.png` and `toon-line-gaps-shoulder.png` close-ups. Shown in `patches/native-windows/README.md`. `toon-line-gaps-fixed.png` is the patch's result: the material ball's toon lines alone (Output Mode set to lines), whole with the override on.

## MoonLightIPR's AOVs, fireflies and Roughness Clamp (`moonlightipr-aovs.jpg`, `moonlightipr-fireflies-dragon.jpg`, `roughness-clamp-engines.jpg`)

Made by `tools/make_readme_images_1111.py` from a tester's dragon scene (a DwaRefractiveMaterial dragon on a floor, a sun and a gradient sky) and from the Roughness Clamp check's renders (`tools/check_moonlightipr_roughness_clamp.py`, rough gold balls among near-mirror metal). The dragon at 960 x 540 and 1024 samples a pixel in MoonLightIPR, its AOVs shown at half size; the clamp's at 960 x 540, MoonRay at its check's samples and MoonLightIPR at 2048.

## Convert to MoonRay Rect Light (`convert-rect-light.jpg`)

Made by `tools/make_readme_images_1111.py rect_light` from `tools/probe_cl_light_convert.py`'s two captures of one scene: a box on a floor lit by a warm area light alone (2 x 0.5, radiance 12, the sky black), before and after the conversion, each rendered by MoonRay at 640 x 360. They differ by 0.0014 on average, the samples' noise.

## A VDB shape in the viewport (`vdb-viewport-point-cloud.webp`)

A screenshot from Modo by the plugin's author: JangaFX's EmberGen explosion in the MoonRay preview, and its VDB shape in the viewport as its box and point cloud.

## The Rhizome window (`rhizome-window.png`)

A screenshot of the Rhizome window in Modo, taken by the GUI test `tools/probe_rhizome_window.py`: a two-frame job of a test scene rendered by a master and two nodes on one machine.

## The History, motion blur and XPU2 RT's start (`history-split.jpg`, `history-diagnostics.jpg`, `motion-blur-paths.jpg`, `xpu2-rt-start.jpg`)

The preview window in Modo 16.1v9 with Bedroom (SlykDrako, CC0), imported from the example scenes above. Two XPU2 renders at 1280 x 720, the second with NVIDIA's denoiser; and XPU2 RT's pictures after an edit of a material, once begun the old way (`XPU2_SESSION_STEP_COARSE=1`) and once as it is now. The propeller, the wheel and the ball are shapes made for the picture and rendered by XPU2, first from the shutter's two ends alone and then with the moments between them.

## The editors' look (`moonshine-look.png`, `compositor-look.png`)

The MoonShine graph editor and the Compositor with a small graph each, before and after 0.6.4.2's look was changed.

## The windows' look (`dialogs-look.png`)

*Render Animation* as 0.6.5.3 draws it and as it is now, drawn by `tools/check_dialog_look.py` with Modo's own style (the folder is made up).

## Light through Dissolve (`dissolve-light.jpg`)

Three balls one in another, made for this check with pictures of its own: the ground, clouds by a picture on *Dissolve*, and air by a gradient over the incidence angle on *Dissolve*. Rendered by XPU2 as 0.6.5.1 wrote the scene, and as it is written now.

## Diagnostics (`diagnostics-light.jpg`, `diagnostics-set.png`, `diagnostics-note.jpg`)
The preview window in Modo with a coffee maker lit by three area lights (named for these pictures), rendered by XPU2 at 640 x 800 with 16 generation samples. The first has *Measure Light* done and the left light's picture clicked, with *Geometry* folded. The second is the panel's top after *Set All*, and after *Re-render with Recommended* (32 samples). As the window drew them, cut to size. The third is the same scene with its noise and the left light's picture clicked; the notes are Modo's own where they stood beside the mouse, the crosshairs are drawn in, as a window's picture holds neither.

## Finer images in Diagnostics (`diagnostics-finer.png`)

A part of a coffee maker's noise image as the preview window in Modo drew it, with a dot for 8 x 8 pixels as in 0.6.5.3 and with one for 4 x 4. One XPU2 render of 800 x 1000 pixels with 16 generation samples.

## Shadows while you drag (`drag-shadows.jpg`)

The Coffee Maker (cekuhnen, CC BY) pushed 2 cm a step across its table in XPU2's realtime, drawn by Rhea at 800 x 1000 pixels: the eighth step without and with the shadows of the drag, and the picture XPU2 finished after it.

## Reset Render Settings (`reset-render-settings.png`)

The top of the Render item's MoonRay form in Modo 16.1v9, in a new scene with Material Samples raised.

## Installed files (`check-installed-files.png`)

The *Check Installed Files* window as it reads after an update from 0.6.3.4, with six of the files that update leaves behind and a script of the artist's own beside the kit's (an example: the list is made up, its file names are real).

## Film shapes (`film-gate-shapes.jpg`)

The garden of `experiments/dwVintageCamera/garden.py` through \*dwVintageCamera's *Twin-Lens Reflex* preset, rendered by MoonRay XPU from one place on three sizes of film, each as wide in pixels as the others and as tall as *Lock film gate* makes it.

## Vintage lenses and film (`vintage-lens-*.jpg`, `vintage-film-silver.jpg`)

Renders with 0.6.5's \*dwVintageCamera and \*dwVintageFilter. The spaceship is from the preview window: the *Swirly Portrait* preset (Helios-44-2 58.6 mm f/2) in MoonLightIPR's realtime. The coffee maker is cekuhnen's (CC BY), from the example scenes above. `vintage-lens-car-close.jpg` is two places of `vintage-lens-car.jpg`, four times enlarged.

## The preview window in 0.6.5 (`preview-in-modo.jpg`, `diagnostics-recommended.jpg`)

Screenshots of Modo 16.1v9, without its title bar: two renders parted by the *Split* line, with the History and the Diagnostics; and a render made again with the settings the Diagnostics recommended.

## Black squares through a vintage lens (`xpu2-dark-squares.jpg`)

The coffee maker (cekuhnen, CC BY) through a \*dwVintageCamera, rendered by XPU2 and denoised: with 0.6.5's reading of the noise on the left, with 0.6.5.1's on the right.

## Overlapping glass (`dielectric-priority.jpg`)

A glass cube and a glass ball that overlap, made for this check and rendered by MoonLightIPR, with *Dielectric Priority* on and off.

## An iridescent cloud (`iridescent-cloud.jpg`)

A \*dwIridescentCloud close to the sun, rendered by MoonLightIPR.

## The editors (`moonshine-editor.png`, `compositor-window.png`)

The MoonShine graph editor and the Compositor as they look since 0.6.5, from the pictures under *The editors' look* above.

## The transform handles (`transform-handles.jpg`)

On the left the preview window in Modo, the coffee maker (cekuhnen, CC BY) in XPU2 RT with the Move tool on, cut from
`tools/probe_rhea_drag.py`'s picture; on the right each tool's handles drawn by `tools/check_transform_handles.py`, one of them under the
pointer.

## A lamp dragged (`light-drag-warm.jpg`)

The coffee maker (cekuhnen, CC BY) in XPU2 RT at 661 x 826, without a denoiser: the eighth step of its lamp's drag, with the light cache
emptied at each step and with it left standing (rhea/DESIGN.md 60), and the finished picture with the lamp in that place.

## A lamp dragged through a vintage lens (`vintage-lens-drag.jpg`)

The coffee maker (cekuhnen, CC BY) through a \*dwVintageCamera with haze, dust and a lens hood, in XPU2 RT at 661 x 826: the ninth step of its
lamp's drag as XPU2 drew it alone, and as Rhea draws it through the lens (rhea/DESIGN.md 62).

## The Texture Set window, a node on a wire, an image field's menu and a node's inputs (`texture-set.png`, `node-on-wire.png`, `one-image-all-fields.png`, `main-inputs-first.png`)

Drawn with the graph editor of `tools/check_graph_drop_images.py` and images made for it; the inputs also with 0.6.5.3's editor.

## An HDRI turned in a drag (`hdri-turned.jpg`)

An AC Cobra in XPU2's realtime, drawn by Rhea at 1080 x 608 outside Modo: the third, seventh and tenth step of its HDRI's rotation, five degrees
each and 0.15 s apart. Cut to the windscreen and the bonnet, and made smaller.

## Lights selected in the picture (`select-lights.jpg`)

The coffee maker (cekuhnen, CC BY) in MoonLightIPR's realtime, in the preview window in Modo at 550 x 687, after 14 seconds: its lamp clicked,
then the machine, a third of a second after each click. Cut to the picture and made smaller.

## The scene's items in the Diagnostics (`select-from-diagnostics.png`)

Drawn with the stand-in scene of `tools/check_takes.py`.

## Only what you pull (`only-what-changes.jpg`)

The AC Cobra in XPU2's RT with Rhea, 1280 x 720, its steering wheel turned by 24 degrees in six steps, outside Modo; the sixth step's picture. On the left
with `XPU2_SESSION_RHEA_STAYS=0`, as it was before, on the right as it is now. Cut to 1120 x 630 and made smaller. Nothing of it is touched up.

## A clean start (`clean-start.jpg`)

The AC Cobra in XPU2's RT with Rhea, 1280 x 720, outside Modo, one second after its first picture. On the left the build installed before this, XPU2's
first samples and, where it had not been yet, the mean colour of what lies about a place; on the right Rhea's picture, which stands now until XPU2
has been everywhere. Made smaller.

## Glass in a drag (`glass-in-drags.jpg`)

The coffee maker (cekuhnen, CC BY) in MoonLightIPR's realtime, in the preview window in Modo at 800 x 1000: the same moment of its camera's
drag, on the left with two smooth surfaces to a path, as up to 0.6.6, on the right with eight. Cut to the machine and made smaller.

## Time at another size (`time-at-another-size.png`)

That part of the Diagnostics as the kit's own widget draws it, outside Modo, for a render that was measured: a car of 20 million triangles by
XPU2 at 1920 x 1080 in 46.6 s. The same scene took 188 s at 3840 x 2160.

## Changes to Modo's Behaviour (`changes-to-modo.png`)

That group of MoonRay's page in Modo's Preferences, as Modo 16.1 draws it; cut out of the window.

## The Terminal's steps (`terminal-steps.png`)

The MoonRay Terminal in Modo 16.1 as RT is switched on over Intel's New Sponza, a courtyard of 113 meshes, copied from the screen in the moment the scene
had been read whole from Modo. The lines shown are those with *scene* in them (*Filter lines*).

## Reference space (`reference-space.png`)

A cylinder of Modo's (2 m high, 48 sides) bent by a morph map, its material's *ProjectTriplanarMap* showing a checker on X and Z
at a scale of 2.6, sent through the kit and rendered by MoonRay on the processor at 560 x 520: on the left without
*use reference space* (vectorized), on the right with it (scalar). Cut to the bent column.

## A light pulled (`light-pulled.jpg`)

The coffee maker (cekuhnen, CC BY) in XPU2's RT with Rhea at 661 x 826 on an RTX 3090, outside Modo, its sphere light pulled 24 cm in six steps: the
sixth step's picture as the whole view was drawn at each (`XPU2_SESSION_RHEA_STAYS_LAMPS=0`), and with the picture standing. Cut to the machine.
