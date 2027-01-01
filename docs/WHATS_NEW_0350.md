# What's new in 0.3.50.1 and 0.3.50.2

All versions: [0.7](WHATS_NEW_07.md) · [0.6](WHATS_NEW_06.md) · [0.5](WHATS_NEW_05.md) · [0.4](WHATS_NEW_04.md) · [0.3.51](WHATS_NEW_0351.md) · **0.3.50** · [front page](../README.md)

A summary of what changed since the packaged 0.3.49 kit. 0.3.50.1 was released on October 9,
2026, and 0.3.50.2 the same day with one fix, marked below. Most of it was checked in a separate test copy of Modo 16.1v9 driven by scripts, and
parts of it in everyday use; where something was only checked by script, or not at all, the
notes below say so. The notes were written as the work went, so a later entry sometimes
overtakes an earlier one; where it does, the earlier one says so.

## MoonLightIPR, a GPU preview engine

*0.3.50.1 and 0.3.50.2 show this engine as "MoonLight". It is MoonLightIPR from the next version on, in the plugin and in the source, so that it is not taken for Moonlight, DreamWorks' renderer before MoonRay.*

MoonLightIPR is a small OptiX path tracer that previews the scene on an NVIDIA GPU. It
approximates MoonRay: one fixed material model stands in for MoonRay's shaders, and output
renders always use MoonRay. Choose it in the preview window's engine popup.

It shows Modo and MoonRay lights (including cylinder, portal and mesh lights), textured
rectangle lights, decay, intensity and colour-ramp light filters, layered and physical-sky
environments, subsurface, anisotropy, dispersion, absorption in glass, gradient, checker and
noise layers, depth of field, Modo subdivision, and the Dwa surface materials' own attributes.
Motion blur applies to Render, not to IPR updates. Curves and hair are shown as tubes, and
imported MaterialX graphs as their nodes say (both added later in this version; see Curves and
MaterialX below). Volumes and the remaining light filters are not shown; the Notices list in
the preview window says what a render left out.

[moonlightipr/README.md](../moonlightipr/README.md) has the comparisons with MoonRay and the build steps.

![Lights that are not normalized, in MoonRay and in MoonLightIPR](images/moonlightipr-entity_unnormalized.jpg)
<p align="right"><i>MoonRay (left) and MoonLightIPR (right): a rect, a disk and a sphere light</i></p>

![A subdivided cage, in MoonRay and in MoonLightIPR](images/moonlightipr-subdivision.jpg)
<p align="right"><i>A subdivided cage, in both</i></p>

![Many lights, in MoonRay and in MoonLightIPR](images/moonlightipr-many_lights.jpg)
*MoonRay on the left, MoonLightIPR on the right: nine sphere and rect lights of different power.*

## MoonRay's own items

**MoonRay > Add MoonRay Item** adds MoonRay's lights, light filters, cameras, shapes and
volumes as Modo items, 30 classes in all, named with a dw prefix (dwEnvLight). Their
attributes are Modo channels with native controls; popups choose a light's filters, a portal's
environment and a shape's volume; ramps have an editor; and each item draws a wireframe proxy
in the viewport. A dwEnvLight can replace Modo's environments, and a camera item can render in
place of the Modo camera.

## The preview window

The window is now a viewer, with everything else moved out of it.

![The MoonRay Preview window in Modo, rendering an imported MoonRay scene](images/preview-window.png)
<p align="right"><i>The preview window of 0.3.50, with The Wooden Staircase (by Wig42, CC BY)</i></p>

- One toolbar: Render/Stop, IPR, engine, buffer, exposure, Region, Focus and an Options menu.
- **Render and Stop are one button.** IPR is a choice of how Render behaves: with it on,
  Render keeps following the scene until Stop, and Stop leaves the choice on.
- **Render settings are on the Render item.** Select Render in the Shader Tree, or use
  MoonRay > Render Settings: sampling, bounces, denoising, lighting, camera background,
  geometry, region, outputs, display, output renders and system. They save with the scene as
  they are edited.
- **Preferences** (MoonRay folder, preview size, IPR limits and similar) are in their own
  dialog, kept per machine.
- **Cryptomatte** for objects and for materials is always in the buffer list; choosing one the
  scene does not output adds it and renders. MoonRay only.
- **Focus** sets the render camera's focus distance to the surface under a click in the image.
- **Time remaining** now works for persistent previews: the renderer reports its progress with
  each update.
- Pixels a worker was writing while a preview picture was taken keep their last settled value.
  This reduced stray light and dark pixels in early passes; it has not been confirmed to remove
  every such mark.
- One-off tools (asset report, packaging, relinking, named outputs, colour spaces, light links)
  are in the MoonRay menu.

The window's viewport is called MoonRay Preview. The experimental adapter for Modo's native
PView was removed: Modo cannot host an external renderer there.

## Materials

- **Assign MoonShine Material to Mesh** makes a native MoonRay material, a DwaBaseMaterial
  unless another is chosen, placed above the Base Material so that it takes effect.
- **MoonRay's materials are in the Shader Tree's Add Layer list**, under MoonRay Materials.
  A material added this way was at first passed over at render time; that is fixed, and it
  now renders.
- A native material has **its own properties form**, with a control for each attribute, that
  opens in front when the material is selected. Edits show in the preview with either engine.
- **Open Graph Editor** on that form opens the same material as a node graph. The separate
  MoonShine Material Override layer is no longer offered in the menus; override layers in
  existing scenes keep working.

- After 0.3.50.2: **with polygons selected, a material goes on those polygons only.** In polygon
  mode, Assign MoonShine Material to Mesh (and Import MaterialX Material) gives the material to
  the selected polygons and leaves the rest of the mesh wearing what it had; several materials
  can share a mesh this way. With nothing selected there, or in item mode, the whole mesh takes
  it as before.

- After 0.3.50.2: **assigning a material asks what Modo's own Polygon Set Material asks.** A
  name (the material's kind unless one is typed, told apart if taken), the kind of MoonRay
  material, a colour, and how its polygons are smoothed: flat, or smooth where neighbours meet
  within an angle, 40 degrees to begin with as in Modo. The name is also the polygon tag. A
  material that says how its polygons are smoothed is followed by both engines; one that does
  not leaves the mesh smoothed as before. The object's own MoonRay overrides, and normals a mesh
  brings itself, come first. There is no control for the angle after assignment yet.

## The material graph editor

- A window of its own that does not block Modo, so it can stay open on another monitor. Save
  and Apply are undoable.

  ![The material graph editor with a MoonRay material](images/graph-editor.png)
  <p align="right"><i>A MoonRay material: nodes to add on the left, the graph in the middle, and the selected node's properties on the right</i></p>

  ![The graph editor with an imported MaterialX material](images/graph-editor-materialx.png)
  <p align="right"><i>An imported MaterialX car paint, with the material's own controls</i></p>

- A gridded canvas without scroll bars. Middle-drag or Alt-drag pans, the wheel zooms, F frames
  the selection and A everything.
- Compact nodes coloured by kind, showing a few inputs with the rest a click away; wires take
  the colour of what they carry.
- Tab or a double-click opens an add-node search. Dragging an input's wire to empty canvas adds
  the node that feeds it. Ctrl+D duplicates; Delete works on several nodes; nodes snap to the
  grid.
- Properties are controls that stay in place: switches, named choices, numbers, colours with a
  swatch, vectors, and text that says what belongs in it. A line under the list describes the
  property under the pointer. A node's UV map is chosen from the maps of the meshes the
  material is on.
- A list of the scene's graph materials, each named with what it belongs to, switches the
  editor between them.

- A ramp is edited as a ramp: a RampMap's positions, colours and blends, and the same three
  lists on the materials that carry a ramp, are one row showing the ramp, which opens the ramp
  editor.

## Curves and hair

- A mesh's curves, splines and line polygons render as round tubes. All of a mesh's strands of
  one material are a single curve geometry, line polygons are read as they stand, and the long
  lists are written once and kept, so thousands of strands cost little more than one mesh.

  ![Curves rendered as tubes, in MoonRay and in MoonLightIPR](images/curves-tubes.jpg)
  <p align="right"><i>Curves with a width at the root and at the tip: MoonRay (left), MoonLightIPR (right)</i></p>

- The controls are on the mesh's MoonRay tab, under its object overrides: whether curves
  render, the width at root and tip, the envelope between them, samples per bend for splines,
  and UVs that run along each strand by length.
- MoonLightIPR draws the same curves, as tubes of polygons.
- Curves can be guides that hair is grown from. On the object overrides: the mesh the hair
  grows on, strands per guide, the width of a cluster and how far it closes toward its tip,
  variation in length, and a seed. Hair grows around each guide, as locks, or between guides,
  as fur. Every root is held to the surface of the scalp mesh; a strand that finds no surface
  within reach stays on its guide and is counted in a notice. The same seed grows the same
  hair on every frame.

## Daylight

- Modo's physically based daylight is followed from a table of Modo's own renders of it, over
  sun height and haze: the sky, its brightness clamp and gamma, the ground's colour and the
  blend to it below the horizon. Half the sky is within 1% of Modo's and nine tenths of it
  within 1 to 7%.
- A sun placed by date and time takes the colour and strength Modo gives it, following its
  clamp, gamma, thinning and haze.
- A sun turned by hand now lights its sky from where it stands.
- The sun of a physical sky shows as a disc of Modo's solar disc size, in both engines.

## Lights and materials against Modo

- Modo's directional, point, area and spot lights are given to MoonRay at the strength they
  have in Modo. Before, a directional light was 3 times too bright, a point light 13 times too
  dim, an area light wrong by its size, and a spot light faced away and gave no light.
- A Modo material's specular amount now reaches MoonRay: none means no highlight. Before, every
  standard material reflected 4% whatever it was set to.
- A Modo material is a metal only under its Principled shading model, as in Modo. Under that
  model its specular amount is a share of 8% and its diffuse colour shows in full, as Modo
  renders it.
- Modo's Fresnel setting is followed: at none, a material reflects the same at every angle, as
  it does in Modo; at full it rises toward the edge as Modo's does.
- MoonLightIPR weights its specular layer as MoonRay does, so the two agree on Modo's materials
  and on a MoonRay material whose specular is below 1 (scene format MLSA).
- A standard material's highlight has the shape of Modo's own (GGX) unless it is stretched by
  anisotropy. Roughness then means the same in both: highlights agree to about 1% from
  roughness 0.15 up.

## MaterialX

- MoonRay > Import MaterialX Material... puts a MaterialX file's material on the selected meshes
  as a MoonRay material with the file's graph. Files written by material libraries now read:
  the nodes that only pass a value on, and the surface's own normal and tangent wired in to
  mean the default.
- An imported graph is set out in columns from its output back, and the graph editor's View
  menu can arrange any graph the same way.
- A material from a MaterialX file is a kind of its own in the Shader Tree, MaterialX Material,
  with its own tab: load its file, or open its controls and graph. It is also in Add Layer,
  under MoonRay Materials, to be given a file afterwards.
- A MoonRay material added from Add Layer now renders. It was passed over before.
- An imported material has controls of its own: the numbers and colours its file names (a
  paint colour, a UV scale, a roughness range) and its images, each chosen once however many
  nodes read it. They are the graph editor's properties while no node is selected.

  ![Car paint flakes close up, in MoonRay and in MoonLightIPR](images/materialx-flakes.jpg)
  <p align="right"><i>The flakes of a library's Car Paint, close up: MoonRay (left), MoonLightIPR (right)</i></p>

  ![The car paint in the preview window with each engine](images/materialx-flakes-preview.png)
  <p align="right"><i>The same paint in the preview window, with MoonRay and then MoonLightIPR</i></p>

- MoonLightIPR shows such materials as their nodes say: UVs that nodes move, turn or scale, and
  arithmetic between images (one blended into another through a third, an image brought into
  a range, masks taken away) at the images' own sharpness. A wood, a marble, two wallpapers
  and a car paint from a library agree with MoonRay on 72 to 100% of the picture.
- MoonLightIPR's denoiser keeps more of a texture. It is given the light without the surface
  colour, so a printed pattern is not its to smooth, and as samples gather a growing share of
  the picture's own detail is kept beside it. `tools/check_moonlightipr_denoise.py` measures it.
- Import RDL Scene brings a MoonRay scene in whole. Meshes keep their transforms and are
  instanced, not copied, however deeply the scene's instancers nest; curves come in as curves;
  lights, light filters, volumes, MoonRay's own shapes and its other cameras become MoonRay
  items holding every attribute the scene set; materials come in with their graphs and
  displacement, as their own kind in the Shader Tree; image size, sampling, depths and render
  outputs go to the render settings. A scene in two files, scene.rdlb and scene.rdla, is read
  as one. What has no home in Modo is listed before anything is made. By default the result is
  lit only as the RDL scene is lit. `tools/check_rdl_import.py` renders a scene before and
  after its trip through Modo: five of MoonRay's six test scenes and all ten of its published
  example scenes come back the same picture. A large import shows how far it has come and can
  be stopped, which takes back what it had made.
- Heavy scenes are read far sooner. The plugin's native adapter hands over a mesh of 5,000
  polygons or more in one call, such a mesh is put together whole where it is of the usual
  kind, and its long lists are written out for MoonRay without a step for each number. A
  bedroom of 121 MB as MoonRay's own file is read in 14 seconds and written out in 16.
- The scene's settings keep MoonRay scene variables the plugin has no control for; an imported
  scene's arrive there and are written back out, so that it renders with what it was made with.
- A texture already in MoonRay's .tx form, with nothing to change in its colours, is used as
  it is and no longer converted again.
  ![Bedroom, from MoonRay's files and after import](images/rdl-bedroom.jpg)
  ![The Wooden Staircase, from MoonRay's files and after import](images/rdl-the_wooden_staircase.jpg)
  ![Curves, from MoonRay's files and after import](images/rdl-test-curves.jpg)
  ![Nested instancers, from MoonRay's files and after import](images/rdl-test-multi-level-instances.jpg)

  *Left of each pair: MoonRay's render from the scene's own files. Right: after import into Modo.
  Bedroom (SlykDrako, CC0), The Wooden Staircase (Wig42, CC BY), and two of MoonRay's own test
  scenes. The other eight example scenes, before (left) and after (right):*

| | |
|---|---|
| ![Country Kitchen, before and after import](images/rdl-country_kitchen.jpg) | ![Modern Hall, before and after import](images/rdl-modern_hall.jpg) |
| *Country Kitchen (Jay-Artist, CC BY)* | *Modern Hall (NewSee2l035, CC BY)* |
| ![Contemporary Bathroom, before and after import](images/rdl-contemporary_bathroom.jpg) | ![Salle de Bain, before and after import](images/rdl-salle_de_bain.jpg) |
| *Contemporary Bathroom (Mareck, CC0)* | *Salle de Bain (nacimus, CC BY)* |
| ![A coffee maker, before and after import](images/rdl-coffee_maker.jpg) | ![A glass of water, before and after import](images/rdl-glass-of-water.jpg) |
| *Coffee Maker (cekuhnen, CC BY)* | *Glass of Water (aXel, CC0)* |
| ![Veach, bidirectional room, before and after import](images/rdl-veach-bidir.jpg) | ![Veach, multiple importance sampling, before and after import](images/rdl-veach-mis.jpg) |
| *Veach, Bidir Room (Benedikt Bitterli, CC0)* | *Veach, MIS (Benedikt Bitterli, CC0)* |

- An item can carry values for its material to read (MoonRay's primitive attributes), each
  instance its own; an imported scene's per-shape and per-instance colours arrive this way.
  There is no form for them yet. A value that differs from face to face is not held.
- A mesh's curves can be round tubes (Round Curves), and a line's points can be the control
  points of a Bezier or B-spline curve that MoonRay draws (Line Points Are).
- A material that cannot be blended with others, such as a hair material, now renders when it
  is over the base material. It was refused before.
- A scene's view transform starts as ACES (sRGB display): the ACES 1.0 SDR view for an sRGB
  monitor, from the configuration OpenColorIO carries, with no file to find. Plain sRGB, linear
  light shown as an sRGB monitor expects it, is the next choice, and highlight compression is
  still there. A scene that has its view stored keeps it.
  ![One render shown as sRGB, ACES and highlight compression](images/view-transforms.jpg)

  *The same linear render as plain sRGB, as ACES, and with highlight compression.*
- With a preview denoiser on, a finished MoonRay preview shows the denoised picture even where
  the preview was opened, or the render begun, before the buffer list had been set to it.
- A GPU (XPU) render of a scene with many outputs and adaptive sampling no longer stops with
  "timed out whilst trying to allocate a CacheLine1". MoonRay's store for what rays in flight
  owe each output is four times its former size in the rebuilt renderer library (about 4 GB
  of address space, used only as needed); MOONRAY_MODO_CL1_POOL_SCALE sets another size, from
  1 to 8 times the original. Should the store still fill, the render begins again on the CPU
  and says so, and stays there until an execution mode is chosen again.
- **0.3.50.2:** a glass material with an absorption depth on one part of a mesh of several
  parts (one ball among others in the same mesh) no longer stops MoonRay as the render begins.
  MoonRay cannot take a volume on one part of a mesh, so the plugin writes that part out as a
  mesh of its own. A map wired to a material's index of refraction, which MoonRay takes as a
  number only, is no longer sent, which removes a warning for each material from the log.
- A scene with an imported MaterialX material is read in a fraction of the time. Its texture
  coordinates were worked out again for every polygon, which stopped Modo for seconds on a small
  mesh and for minutes on a dense one, each time the preview read the scene.
- IPR no longer reads the whole scene again every 15 seconds unless asked to, in the preview's
  preferences. It is for procedural items that do not announce their changes.
  ![A marble from a MaterialX library, in MoonRay and in MoonLightIPR](images/moonlightipr-materialx-Pale_Pink_Carrara_Marble.jpg)
  ![A wood from a MaterialX library, in MoonRay and in MoonLightIPR](images/moonlightipr-materialx-TH_Wood_Table.jpg)
  ![A wallpaper from a MaterialX library, in MoonRay and in MoonLightIPR](images/moonlightipr-materialx-Fresco_Decor_Wallpaper.jpg)

  *Pale Pink Carrara Marble, TH Wood Table and Fresco Decor Wallpaper from [AMD's GPUOpen MaterialX Library](https://matlib.gpuopen.com/main/materials/all), imported and rendered in
  MoonRay (left) and MoonLightIPR (right).*
- A MoonRay material set to metal now renders as one. Its metallic setting never reached
  MoonRay before.

## Outputs

- A new scene outputs the object Cryptomatte, so the first render already holds the mattes.

## Known gaps

- A ground colour other than mid-grey tints the physical sky only approximately.
- MoonRay takes what a surface reflects out of its diffuse light; Modo adds the two. A surface
  seen edge on, such as far ground, is therefore up to a fifth darker in MoonRay.
- A rough surface reflects less of its surroundings in MoonRay than in Modo, down to a third at
  full roughness, though its highlights from lights agree.
- A reflective material (30% and up) with Fresnel at full rises less toward the edge in MoonRay.
- Modo's separate reflection amount, with Match Specular off, is not followed.
- A spot light matches Modo on its axis and dims off it by the cosine of the angle.
- Curves in MoonLightIPR are tubes of four or eight sides, not true curves.

- Curves and hair wear the ordinary surface shader in MoonLightIPR; there is no hair shading model
  or skin there yet, and no volumes.
- An RDL import leaves out motion, values that differ face by face, subdivision creases,
  authored normals and light linking, and names each in its report. Opening a large scene's
  files takes minutes, with no progress shown, before the import proper begins.
- The values an item carries for its material (primitive attributes) have no form.
- With a preview denoiser on, one order of working left the preview on Beauty when the render
  finished; that is fixed, but the case first reported was not reproduced, so it may not be
  the only one.
- The import's progress bar and Stop button were not watched in the dialog.
- The sections of the Render item's form all start expanded.
- The package was run from an empty folder with a bare environment, on the machine that built
  it. It was not installed on a clean machine, and XPU and MoonLightIPR were run on one GPU.
