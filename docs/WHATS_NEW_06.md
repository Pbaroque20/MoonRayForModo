# What's new in 0.6, the Pre-Production Checks update

[0.6.6](#new-in-066) · [0.6.5.3](#new-in-0653) · [0.6.5.2](#new-in-0652) · [0.6.5.1](#new-in-0651) · [0.6.5](#new-in-065) · [0.6.4.2](#new-in-0642) · [0.6.4.1](#new-in-0641) · [0.6.4](#new-in-064) · [0.6.3.4.1](#new-in-06341) · [0.6.3.4](#new-in-0634) · [0.6.3.3](#new-in-0633) · [0.6.3.2](#new-in-0632) · [0.6.3.1](#new-in-0631) · [0.6.3](#new-in-063) · [0.6.2](#new-in-062) · [0.6.1](#new-in-061) · [0.6](#modos-textures-as-modo-draws-them)

All versions: [0.7](WHATS_NEW_07.md) · **0.6** · [0.5](WHATS_NEW_05.md) · [0.4](WHATS_NEW_04.md) · [0.3.51](WHATS_NEW_0351.md) · [0.3.50](WHATS_NEW_0350.md) · [front page](../README.md)

\* Names with an asterisk are proposed candidates for extending MoonRay: classes written for this kit, not DreamWorks' own.

0.6 is about **every setting working in every engine**, checked by Parameter Soak Testing in three parts. An **End-to-End Property Wiring Audit** changed each property the plugin exposes, each procedural texture channel, each MoonShine graph connection and each compositor node's settings and inputs, and traced it into MoonRay, XPU2 and MoonLightIPR. **Exhaustive Matrix / Combinatorial Testing** changed each procedural setting alone and with each setting it may wait on, against Modo's own pictures across its range. A **Differential Rendering Regression Suite** rendered scenes (materials, lights, cameras, render settings, geometry, animation, outputs, Source Overrides, Processing textures) in all three engines and judged them against each other, and against Modo's own render where Modo draws the same thing. What the checks found is fixed below. The full record, with what is still open, is in [Parameter Soak Test results](PARAMETER_SOAK_RESULTS.md).

**License change:** from 0.6, MoonRay for Modo, with MoonLightIPR, XPU2, XPU2 Rhea and Rhizome, is under the **Apache License 2.0** (it was MIT), the license MoonRay itself uses. Releases up to 0.5.7.1 stay under MIT. See LICENSE and NOTICE.

## New in 0.6.6

Install the new kit and runtime together, then choose **Compile XPU2 Shaders** once (MoonRay > XPU2), whichever version you come from: XPU2's graphics card programs changed. MoonLightIPR's prepare themselves, in about a minute the first time you use it.

#### XPU2 RT while you drag

- **Smoother drags in XPU2 RT:** cameras, lights and objects follow your hand much more closely. The lamp of a coffee maker scene shows 16 pictures a second while you move it, where it was 3, and the camera of a heavy car scene 8 at 1920 × 1080, where it was 5. Drags start sooner as well: the first picture comes in about half the time, also while the picture is still refining. And when you let go, the picture stays sharp, where parts of it used to blur for a moment.
- **Moving a light no longer starts XPU2 RT over:** the light it has already worked out stays, and only what the moved light changes is worked out again. The picture stays clean while you drag, and right after you let go. The same goes for a light's brightness, color and size.

  ![A coffee maker while its lamp is dragged, starting over and keeping its light, and the finished picture](images/light-drag-warm.jpg)
  <p align="right"><i>While the lamp is dragged: starting over at each step, and keeping the light. On the right the finished picture. Coffee maker by cekuhnen, CC BY.</i></p>

- **Turn an HDRI and watch the light turn in XPU2 RT:** drag the *Rotation* of an environment picture's Texture Locator, with the slider or the Transform tool, and the light, the reflections and the background follow your hand. They used to change only once you let go. This is for *XPU2 RT follows drags* in Preview Preferences.

  ![The bonnet and windscreen of an AC Cobra three times, with other reflections on them each time](images/hdri-turned.jpg)
  <p align="right"><i>Three steps of one drag: the HDRI turned by 15, 35 and 50 degrees.</i></p>

- **Shadows while you drag in XPU2 RT:** move an object or a light, and its shadows move with it. They start out a little grainy, leave a short trail and settle, as in games. Until now everything the move changed was shown with a rough estimate until you let go. This is for *XPU2 RT follows drags* in Preview Preferences.

  ![A coffee maker while it is dragged, before and now, and the finished picture](images/drag-shadows.jpg)
  <p align="right"><i>The coffee maker while it is dragged, in 0.6.5.3 and now; on the right the finished picture.</i></p>

- **Drags through a vintage lens in XPU2 RT:** with a \*dwVintageCamera, dragging the camera, a light or an object is now as quick and clean as with any other camera. The picture has the lens's bend, its dark corners and its haze from the first step on. What is out of focus is sharp while you drag, and turns soft once you let go.

  ![A coffee maker through a vintage lens while its lamp is dragged: coarse and grainy before, clean now](images/vintage-lens-drag.jpg)
  <p align="right"><i>A step of dragging the lamp, in 0.6.5.3 and now. Coffee maker by cekuhnen, CC BY.</i></p>

- **The glow of a hazy lens in RT:** haze, dust and diffusion filters on a \*dwVintageCamera now show their soft glow at once, in XPU2 RT and in MoonLightIPR's RT, while you drag and at rest. A lamp in the picture used to scatter white specks that took minutes to settle. Finished renders are as before.

#### The preview window

- **Move, rotate and scale in the preview:** with *RT* or *Draft* on, Modo's transform tools show their handles in the picture too. Your own hotkeys work there, and so do the ones for the action centers and the drop tool. Drag a handle, hold *Ctrl* to go in steps, press *Esc* to put it back. Each drag is one Undo, as in Modo. *Options > Transform Handles in RT and Draft* turns them off.

  ![The Move tool's handles on a coffee maker in the preview, and those of all four tools](images/transform-handles.jpg)
  <p align="right"><i>Moving a coffee maker in XPU2 RT, and the handles of Move, Rotate, Scale and Transform. Coffee maker by cekuhnen, CC BY.</i></p>

- **Select lights in the picture:** with *Camera Navigation in RT and Draft* on, in the preview window's *Options*, click a light you see in the picture to select it, as you do with objects. For lights the camera doesn't see, right-click a spot and choose *Select Light Here*: it finds the light whose highlight is there, or the one that lights that spot the most.

  ![A coffee maker in the preview, its lamp selected on the left, the machine on the right](images/select-lights.jpg)
  <p align="right"><i>Selected with a click: the lamp, and the machine. Coffee maker by cekuhnen, CC BY.</i></p>

- **Select from Diagnostics:** the objects, lights and volumes listed under *Scene* light up under the pointer, and a click selects them in Modo. *Shift* adds to the selection, *Ctrl* takes away. Objects and lights also show their orange outline in the picture.

  ![The scene's objects and lights in the Diagnostics, one of them lit under the pointer](images/select-from-diagnostics.png)
  <p align="right"><i>The object under the pointer lights up; a click selects it in Modo.</i></p>

- **Finer images in Diagnostics:** the noise and sample images have a dot for every 4 × 4 pixels, where it was 8 × 8. The light images of *Measure Light* are twice as fine with XPU2 and one and a half times with MoonRay, so that button takes a few seconds longer. The noise and sample images now appear as soon as a render ends; for a picture of 1920 × 1080 they used to take a second more.

  ![A part of a coffee maker's noise image, coarse on the left and finer on the right](images/diagnostics-finer.png)
  <p align="right"><i>A part of a noise image, before (left) and now.</i></p>

#### The MoonShine graph editor

- **Texture sets in MoonShine:** *Node > Texture Set* takes a list of images and works out from their names what each one is for: color, roughness, metallic, normal, displacement and so on. Change any of them in the list, press *Create Nodes*, and they are in the graph, connected to your material. Do it again with another set and the same nodes get the new images.

  ![The Texture Set window with five images and the inputs they go to](images/texture-set.png)
  <p align="right"><i>Images of a rock, each with the input its name says.</i></p>

- **Quicker wiring in MoonShine:** drag a wire from a node's output, let go over empty canvas, and a list opens with the nodes that can take it. The one you pick comes in connected. Drag a node onto a wire, such as a color correction, and it goes in between once you let go; the wire lights up first. Double-click a wire to choose a node for it.

  ![A color correction held over a wire, which is lit, and connected in between](images/node-on-wire.png)
  <p align="right"><i>A color correction dropped on the wire between an image and its material.</i></p>

- **One image for all fields:** right-click an image field on a node that has several, such as the six sides of a *ProjectTriplanarMap*, to use its image in all of them or only in the empty ones.

  ![The menu of an image field, with "Use This Image in All Image Fields"](images/one-image-all-fields.png)
  <p align="right"><i>Right-click an image field of a ProjectTriplanarMap.</i></p>

- **Main inputs first:** MoonShine's nodes list what they work on at the top, such as *input* on a color correction or the image on an image node. Numbered inputs come in counting order.

  ![A ColorCorrectMap node, before and now: its "input" is at the top](images/main-inputs-first.png)
  <p align="right"><i>A color correction's inputs, in 0.6.5.3 and now.</i></p>

#### Scenes, settings and windows

- **What you hide in Modo stays out of the picture:** objects, copies, lights and polygons hidden with *H* or *Render Hide Selected* are left out of the preview and of renders in every engine, as in Modo's own renderer. Undo and Redo are followed too. Modo shows everything hidden with *H* again when it opens a scene. Only polygons hidden with *Render Hide Selected* are saved as hidden, so a scene that has some now renders without them.
- **Big scenes start sooner:** the kit works out the smoothed normals of heavy meshes itself, on every core of the processor. Modo hands them over one after another.
- **Reset Render Settings:** a button at the top of the Render item's MoonRay tab puts every setting there back to its default, as in a new scene, along with any keys and channel links on them. The Render Camera, light links, light path expressions and texture sizes stay as they are. One Undo brings the old settings back. It also cures a scene that kept odd values from a kit before 0.6.5.3 used beside Octane or Cycles.

  ![The top of the MoonRay tab, with the Reset Render Settings button above the Camera and XPU Sampling groups](images/reset-render-settings.png)
  <p align="right"><i>The button is greyed while there is nothing to reset.</i></p>

- **One look for every window:** the windows opened from the MoonRay menu, their questions and progress bars, and the preview's *Options* and right-click menus now look like the MoonShine and Compositor editors. Long windows are sorted under headings, and the main button is the orange one.

  ![The Render Animation window in 0.6.5.3 and now](images/dialogs-look.png)
  <p align="right"><i>Render Animation, before and after.</i></p>

- **The kit's own MoonRay items keep their asterisk:** \*dwOcean, \*dwVintageCamera and the others that are proposed candidates for extending MoonRay, not DreamWorks' own classes, have it in their tabs, tooltips and notices too, as in the menu.

#### Fixed in renders

- **Patterns stay in place on a bent mesh:** nodes set to *use reference space* work, in MoonRay and in XPU2. Projections, noises, gradients, ramps and UV transforms then follow the mesh's own shape, so a pattern stays in place on a mesh that a deformer bends. These surfaces used to come out pink or black, and XPU2 left the scene to MoonRay XPU.

  ![A bent column with a checker pattern: on the left the pattern cuts through it, on the right it bends with it](images/reference-space.png)
  <p align="right"><i>A pattern projected on a bent column, without and with "use reference space".</i></p>

- **Three more projections in XPU2:** it renders materials with a *ProjectTriplanarMap*, a *ProjectTriplanarNormalMap* or a *ProjectCameraMap*. It used to leave the whole scene to MoonRay XPU. Your graphs stay as they are.
- **Meshes of curves alone render:** one stopped a scene set to *As modeled* from rendering at all. This came with 0.6.4.2.
- **Dielectric Priority keeps the smoothing angle:** a mesh whose material has one lost the smoothing angle set in its material.
- **Lights Seen by the Camera in MoonLightIPR:** it shows lights in the picture when *Lights Seen by the Camera* is on in the render settings, as MoonRay and XPU2 do.

#### Fixed in the preview

- **Maximize the preview during a render:** the render goes on when you maximize the preview's viewport and when you put it back. Modo makes the viewport anew each time, and the kit used to start over with an empty preview.
- **A click answers at once in heavy scenes.** The first click near a mesh of millions of polygons could take many seconds, and such a mesh got no orange outline.
- **A light you move under XPU2 RT shows in the picture** while you move it, not only once you let go.
- **Lights in the picture stay there:** one that the camera sees in front of an object vanished from XPU2 RT while something was dragged.
- **Glass stays clear:** what you see through it came out black or in blocks while something was dragged in XPU2 RT.
- **Faces are counted after a render by MoonRay:** the *Geometry* section of the Diagnostics said "Faces rendered: 0" after a render by MoonRay.
- **The MoonLightIPR Texture Manager lists textures alone:** it listed the color management's configuration file as one of the scene's textures.
- **OpenVdbMap in the graph editor:** it is marked as a node that XPU2 leaves to MoonRay XPU.
- **Clear Caches' question fits its window:** it was cut off at the right.

## New in 0.6.5.3

**Coming from 0.6.5.2, install the new kit alone:** the runtime and the content are the same, and there is nothing to compile. Coming from an older version, install the new kit and runtime together. From 0.6.5 or 0.6.5.1 your graphics driver prepares Rhea's light and MoonLightIPR by itself, about a minute for each the first time you use it; from an older one, choose **Compile XPU2 Shaders** once (MoonRay > XPU2).

- **Scenes keep their environment where Octane or Cycles is installed too:** the kit could read the other renderer's settings in place of its own, in any scene you made or opened after the first, even the same one closed and opened again. Scenes came out black, clouds solid and subdivided spheres flat-sided. They render right again as soon as you open them. If you changed a Render Setting while this happened and saved the scene, look at these six, which may have stayed at an odd value (the kit's own in brackets): *Material Samples* 16 (2), MoonLightIPR's *Render Samples* 1 (300), the volumes' *Quality* 1 (0.5), *Pixel Filter Width* 0.1 (3), *Geometry Resolution Limit* 1 (1024) and *Subdivision Level* 1 (3). Scenes you packaged for a render or exported meanwhile have to be written again.
- **Pictures with an alpha channel look as they do in Modo:** an EXR environment with odd values in its alpha came out black. Where the alpha hides nothing, the environment is now used at its full size, so the background is sharper too. On materials, see-through parts of EXR textures were too bright, those of PNG and TGA ones too dark, and leaves and decals had a dark rim. MoonLightIPR left the alpha of EXR textures out, and took the colour of an *Image* node that was set to one channel or to the alpha. Pictures with see-through parts are converted once more as you open a scene, all others stay as they are.
- **Read a diagnostic image where you point:** with one of *Diagnostics*' images in the preview window, the mouse becomes a crosshair, and a note beside it says what is there: the noise and the samples, how much of the light a lamp or a bounce gives, or what a limit cuts off.

  ![Two diagnostic images of a coffee maker in the preview window, each with a crosshair and a note beside it: "Noise 16, 19 samples a pixel" in the noise, and "Left Light: 79 % of the light that falls here" in the light of a lamp.](images/diagnostics-note.jpg)
  <p align="right"><i>The noise, and the light of one lamp, where the mouse points</i></p>

## New in 0.6.5.2

Install the new kit and runtime together. Coming from 0.6.5 or 0.6.5.1 there is nothing to compile: your graphics driver prepares Rhea's light and MoonLightIPR by itself, about a minute for each the first time you use it. Coming from an older version, choose **Compile XPU2 Shaders** once (MoonRay > XPU2).

#### Diagnostics

- **Diagnostics shows where a picture's light comes from, and what holds it back:** it has two panes now. *Samples & Bounces* lists each bounce limit beside the kit's default. *Scene* has the geometry with its heaviest objects, the lights, and the fog, clouds and VDB files. What spoils a picture stands in red, such as *Presence* at 0, which makes clouds solid. *Measure Light* tells the rest with two or three small renders, about a second each: how much of the light each kind of bounce and each lamp gives, and how much a limit cuts off, with the setting that brings it back. For renders by XPU2 and MoonRay.
- **See it in the picture:** *Diagnostics* has small pictures of where the noise is, where bounces bring light, where a limit cuts it off, and where each light falls. Click one and it fills the preview window, in the render's own place; click it again and the render is back. They are temporary: none is saved, and none is made while *Diagnostics* is closed.

  ![The preview window with the Diagnostics at its right. Under Lights stand three small pictures with their shares, and the one that is clicked fills the window: a coffee maker in shades of blue, brightest where the light from the left falls.](images/diagnostics-light.jpg)
  <p align="right"><i>Where the light from the left falls, and how much each of the three gives</i></p>

- **Set what you want, then render once:** each recommendation has a *Set* button in place of *Try It*, and *Set All* marks them all. Nothing changes in your scene until *Re-render with Recommended* puts it all in, in one step, and renders. *Revert Changes* puts those settings back as they were; what you changed by hand meanwhile stays.

  ![The top of the Diagnostics twice. Before: a recommendation framed in orange, its Set button lit, and Re-render with Recommended ready to press. After: what the new render took and how clean it is, beside the first.](images/diagnostics-set.png)
  <p align="right"><i>Set, and what came of it after the re-render</i></p>

  ![The preview window with an attic full of toys and the Diagnostics at its right: as recommended, the render took 2 m 53 s instead of 6 m 50 s](images/diagnostics-recommended.jpg)
  <p align="right"><i>An attic, rendered again as recommended: 2 m 53 s in place of 6 m 50 s</i></p>

#### Faster

- **Heavy scenes open sooner:** in scenes that render *Modo evaluated geometry*, Modo had to prepare the whole scene a second time only to list its surfaces. The kit lists them itself now, and lays the meshes down for the renderer on several processor cores. The first time you open Sponza with its textures already converted, the first preview comes 16 seconds after you press RT, where it took 27. With RT on, a mesh you edit there shows after one to three seconds, where it took four.
- **Textures are converted in half the time:** before its first render, each image is converted once. Normal, roughness and other maps of 8 bits were stored with 32 bits a channel; now they keep their 8, as colour images do already. Sponza's 92 images take 56 seconds where they took 108, and 2.5 GB on disk in place of 5.5. Bump and displacement maps are stored as before, and images converted by an earlier version are used as they are. The switch is *8-bit textures kept 8-bit*, under *MoonRay Source Overrides* in the preferences.
- **Rhea follows the camera faster, most of all among many lamps:** a step of a drag through Sponza, a hall with 21 lamps and 3.3 million faces, takes 128 ms where it took 157, and one round the AC Cobra 48 where it took 52 (an RTX 3090 with a six-core processor of 2013). Rhea's light cache fills sooner too: all of that view of Sponza in 27 seconds after a drag, where it took 77. After the update your graphics driver prepares Rhea's light once more, for about a minute.
- **XPU2 RT clears up sooner where there are several lamps:** the same cleanness in two fifths of the time in Sponza, and in two thirds of it around a coffee maker lit by three. Finished renders ask the lamps for as much as before.
- **A scene opened again shows its first preview sooner:** the kit keeps its reading of a scene's geometry, but a scene not saved since the kit's render settings became channels was read anew at every opening. Sponza's first picture comes after 7 seconds where it took 12.
- **Editing a heavy mesh no longer fills the memory:** the kit held on to every earlier version of it until Modo was closed. With RT on, 14 edits of a mesh of 250,000 polygons took 650 MB; now they take 80, and it stays there. An earlier version goes as soon as nothing uses it, and so does a scene you have closed.

#### What renders

- **Light passes through textures on Dissolve:** a planet under its clouds and air was black. With a texture on *Dissolve* (a cloud picture, a gradient at a planet's rim), what lies behind the see-through parts was shown, but no light reached it. Light now passes wherever a texture on *Dissolve* takes a surface away, in every engine, in previews and in final renders. *Automatic Presence Shadows* (Preferences > MoonRay > Renderer) had looked for *Stencil* textures and a plain *Dissolve Amount* alone; it now sees these too, as well as the Presence of a MoonRay material and every material stacked in the Shader Tree.

  ![A planet with clouds and air: black before, its lands and clouds in sunlight now](images/dissolve-light.jpg)
  <p align="right"><i>Clouds by a picture on Dissolve, air by a gradient on Dissolve: 0.6.5.1 and now. XPU2.</i></p>

- **See-through gradients in MoonLightIPR:** it showed such air solid. A gradient on *Dissolve* that goes by the angle you look from (*Incidence Angle* and the other sampled inputs), or by distance or slope, is now followed there too, and so is a picture on *Dissolve* laid on by *Triplanar*.
- **Render and Visible as in Modo's own renderer:** the item list's *Render* and *Visible* settings now mean what they do in Modo's own renderer, for objects and lights alike. A Group set to *Render: No* hides what is in it, where the kit had rendered it all the same. An object under a parent set to *Render: No* still renders, as in Modo; *Visible: No (Hide Children)* on the parent is what hides it.
- **Hidden polygons stay hidden:** in scenes that render *Modo evaluated geometry*, polygons you hide stay out of the picture, as in Modo's own renderer, and a running preview follows *Hide Unselected* in the item list, *Render Hide Selected* and *Render Unhide* as well.
- **No flat sides from a wide target angle:** *Estimate subdivision density from angle* (an object's MoonRay tab) could leave a subdivided object with the flat sides of its cage, where its *Target face angle* was as wide as the bend between them. It now always cuts each side at least once.

#### The kit and its messages

- **The kit checks its own install:** an update cannot write over a file that is still in use, and what stays behind is of the version before, which can spoil renders in ways that are hard to trace. After each update the kit now compares its files with the release's own list, by itself and beside your work, and says in *Notices* which are old or missing and what to do. *Report a Problem* says the result too.
- **Check the kit's files yourself, and clear out old ones:** *Installed Files*, a new section on the MoonRay page of Modo's Preferences (*System > Preferences*), says what the last check found, and *Check Installed Files...* goes through all of them while you wait (it is in the About window too). It names each file that is stale or missing, and those an older version left behind: an update takes nothing away, and Modo loads every form and command it still finds in the kit's folder. *Remove Leftovers...* moves those to the Recycle Bin. A file the kit does not know may be your own, and is left alone.

  ![The Check Installed Files window: six files left over from an older version, and one that may be the artist's own](images/check-installed-files.png)
  <p align="right"><i>What an older version left behind, and a script of the artist's own.</i></p>

- **Notices say why clouds turn solid, and why a subdivided object keeps flat sides:** *Presence* at 0 (*Render Settings > Bounces*) makes every see-through surface solid, and *Limit Geometry Resolution* with its limit at 1 leaves subdivision surfaces uncut, whatever their level. Each is now named in *Notices*, with what it holds back.
- **Notices say when an import left your environment out:** *Light it only as the RDL scene is lit*, on by default in the MoonRay import, turns Modo's environment off for the whole scene, so that it looks as it did where it came from. That was said once, in the import's own report, and an environment added later stayed out of the picture without a word. *Notices* now says so for as long as it holds, and where to turn it on again (*Use Modo Environments*, in Render Settings > Lighting).
- **The MoonRay import says which Render Settings it changes:** an imported scene brings its own, and they hold for the whole Modo scene, objects you add later included. Its report now lists each one with the value it had before.
- **Report a Problem lists the Render Settings you changed**, each with the kit's own value beside it.
- **Modo no longer closes over a scene it cannot evaluate:** it closed by itself when a preview read a scene whose Alembic curves had lost their file, as after a move to another computer. The kit now names the item and the missing file instead. With RT on, the preview comes back by itself once you delete the item, or at your next edit after the file is back. (After any scene it could not read, RT stayed on but followed nothing until you switched it off and on.)
- **No false notice about lights:** *Notices* said that no lights were visible in a scene lit by MoonRay's own lights or by a Dome Light.

## New in 0.6.5.1

Install the new kit and runtime together. XPU2's graphics card programs are the same as 0.6.5's: if you compiled them for 0.6.5 there is nothing to compile. Coming from an older version, choose **Compile XPU2 Shaders** once (MoonRay > XPU2).

- **Black squares, blotches and grain in the dark parts of XPU2 renders:** 0.6.5 still left them in some pictures taken through a \*dwVintageCamera with haze or dust, above all with a high *Halt at Noise*. The lens's haze lays a faint glow over the whole picture, and XPU2 took dark places that had caught little but the glow for finished; the denoiser then kept the marks as if they were part of the scene. XPU2 now measures the noise of dark places as it does that of bright ones and stops when both are equally clean, so such a render takes longer: about a quarter longer in the scene this was found in. The graphics card and the processor, rendering together, now judge the picture by all of their samples. There is nothing to compile.

  ![A coffee maker through a vintage lens, rendered by XPU2: with black squares in its dark parts on the left, clean on the right](images/xpu2-dark-squares.jpg)
  <p align="right"><i>The same render in 0.6.5 (left) and in 0.6.5.1 (right). Coffee maker by cekuhnen, CC BY</i></p>

- **Grain on black things after the OptiX denoiser:** in pictures XPU2 or MoonRay took through a \*dwVintageCamera it left faint grain and squares there: the haze made the surface colours the denoiser goes by noisy, and it printed that noise into the picture. They are now cleaned first, where they are noisy (*Denoiser cleans its guides first* in Preferences, on by default). Fine textures stay as they were.

## New in 0.6.5

Install the new kit and runtime together. XPU2's graphics card programs changed: choose **Compile XPU2 Shaders** once after updating (MoonRay > XPU2), whichever version you come from. Rhea's look and MoonLightIPR's view through a \*dwVintageCamera compile small programs of their own by themselves the first time you use them, in half a minute to a minute.

#### Vintage lenses and film

- **\*dwVintageCamera:** a camera of twenty vintage prime lenses traced through their glass (MoonRay > Add MoonRay Item > Cameras > \*dwVintageCamera): the Helios-44-2 58.6 mm f/2, Cooke Triplet V 35 mm, Tessar 50 mm, Sonnar 85 mm, Dagor 32 mm, Petzval Portrait 100 mm, Topogon 24 mm, Heliar 75 mm, Lowenthal Telephoto 135 mm, a 35 mm retrofocus, Japanese and German designs from 28 to 105 mm, and two triplets for a twin-lens reflex, each with its own focal length, widest aperture, iris blades and falloff. The US TLR Triplet 85 mm f/3.5 is fitted by eye to photographs taken through a Ciro-Flex's lens; the 120 mm f/3.5 is an imagined longer one, for a tighter view. Both focus from 0.91 m (three feet): for a 6 × 6 frame, set the film width to 56 mm and render a square picture. Set the aperture, from f/1.4 to f/16, and the focus from the film, or click what is to be sharp with the preview window's Focus tool; add haze and dust on the glass, up to four front filters (tinted, diffusing or thick glass, with their rings and mounts) and a lens hood; correct the vignetting; and trace red, green and blue apart for colour fringes.
- **\*dwVintageFilter:** a display filter (MoonRay > Add MoonRay Item > Display Filters) that develops the picture as film: Warm negative, Silver monochrome, Portra 400, Ektar 100 or Gold 200, with grain (locked, per frame or evolving) and halation.

| | |
|---|---|
| <img width="460" alt="The deck and tower of a grey spaceship in the dark, soft toward the edges, through a Helios lens" src="images/vintage-lens-spaceship.jpg" /> | <img width="460" alt="A blue AC Cobra on a paved square, taken through a vintage lens" src="images/vintage-lens-car.jpg" /> |
| *Swirly Portrait: a Helios-44-2 58.6 mm f/2, in MoonLightIPR's realtime* | *An AC Cobra through a vintage lens* |
| <img width="460" alt="An orange coffee maker, the picture's corners darkened by the lens" src="images/vintage-lens-coffee-maker.jpg" /> | <img width="460" alt="A hero with a cape, in grainy black and white" src="images/vintage-film-silver.jpg" /> |
| *A coffee maker, with the lens's vignette. Scene by cekuhnen, CC BY* | *\*dwVintageFilter's Silver monochrome film* |

  ![Two places on the edge of the Cobra, four times enlarged: colour fringes along its bright edges, and film grain over the paint](images/vintage-lens-car-close.jpg)
  <p align="right"><i>Close up on the Cobra's edge: the lens parts red, green and blue, and the film lays its grain over them</i></p>

- **The lens and the film in every preview:** XPU2, MoonLightIPR and MoonRay all trace the glass and show the same picture, so what you set on the lens shows in the preview at once. All three show the film as well, with RT on and while you drag: choose it in the preview's buffer list, and going between the film and the Beauty starts nothing again. To move around through this camera, MoonLightIPR is the quickest, at about 11 pictures a second in a heavy still life with an RTX 3090. Rhea draws from a single point and cannot look through the glass, so XPU2 draws those moves itself, there at one or two pictures a second. While you move, in XPU2 and MoonLightIPR, the colour fringes rest, so that the quick picture has its true colours instead of red, green and blue grain; they are back when you let go. At rest, XPU2's RT has less coloured grain on even surfaces seen through such a lens. As with a real lens, whose glass moves away from the film to focus close, the picture is a little tighter than Modo's viewport: through the 85 mm triplet by 5% focused at 4 m, 10% at 2 m and 22% at 1 m.
- **Presets for the vintage camera and filter:** a Preset popup now heads the settings of \*dwVintageCamera and \*dwVintageFilter, so that you can start from a look. The camera has thirteen, each a lens set up for what it is good at: Swirly Portrait, Classic Portrait, Victorian Portrait, Available Light, Everyday Fifty, Street, Landscape, Aerial Survey, Long Lens, Folding Camera, Twin-Lens Reflex (on 6 × 6 film: render a square picture), Super 35 Cinema and Attic Find (hazy, dusty glass). The filter has two popups. Its Front filter has thirteen glasses to put in front of the lens, among them diffusion, mist, warming and cooling glass, yellow, orange and red for black and white film, and a step-down ring. Its Film has ten looks, among them Soft Portrait (Portra 400), Vivid Landscape (Ektar 100), Neon Night, Super 8 Home Movie, Reportage and 16 mm Newsreel. Choosing one sets the lens, glass or film at once, as one undo, and leaves what belongs to the shot alone: the focus, the hood, which filters are on the lens, the film input and how the grain moves. Change any setting after, and the popup shows Custom.

  ![The thirteen presets of \*dwVintageCamera, each with its lens's name and f-number, over the same garden](images/vintage-lens-presets.jpg)
  <p align="right"><i>*dwVintageCamera's thirteen presets, the same flower through each</i></p>

  ![The thirteen Front filter presets of \*dwVintageFilter, over the same garden](images/vintage-front-filters.jpg)
  <p align="right"><i>*dwVintageFilter's glasses for the front of the lens</i></p>

  ![The ten Film presets of \*dwVintageFilter, over the same garden](images/vintage-films.jpg)
  <p align="right"><i>*dwVintageFilter's ten films</i></p>

- **Lock film gate on \*dwVintageCamera:** the render can now take the shape of the camera's film. In the camera's *Film gate* section, set the film's width and height in millimeters and turn on *Lock film gate*. The picture keeps the width you render at, and its height follows the film: 1920 wide on 36 x 24 mm film is 1920 x 1280, and 6 x 6 film (56 x 56 mm) gives a square. The preview, renders, animations and exports all follow, and so does the frame in Modo's viewport. The lens presets set the film's height too, so with the lock on *Twin-Lens Reflex* makes the picture square at once.

  ![The same flower through one lens from one place, on 36 x 24, 52.5 x 23 and 56 x 56 mm film: each picture has its film's shape](images/film-gate-shapes.jpg)
  <p align="right"><i>Lock film gate: one lens from one place, on three shapes of film</i></p>

- **A film over the denoised picture has its own entry:** with a denoiser chosen in Render Settings, each display filter made from the Beauty is in the preview's buffer list twice. *\*dwVintageFilter* is the film as rendered, noise and all; *\*dwVintageFilter + Denoise* is the same film over the denoised picture, with the render's noise gone and the film's own grain kept. Switch between them at any time, in MoonRay, XPU2 and MoonLightIPR; the compositor offers both as inputs. While a picture renders you see the film as rendered, and the denoised one takes its place when the denoiser is done; with RT on in MoonRay XPU, that is once the picture is at rest. With RT on in XPU2 both entries show the same picture, as XPU2's is a clean one already. In 0.6.4.2 the one entry changed from the first to the second by itself. If a compositor graph of yours takes a filter and you want it over the denoised picture, as it was there, choose the *+ Denoise* one as its input.
- **A film is shown as the print it is:** a film stock has a contrast, a highlight roll-off and colors of its own, and with ACES on top it came out too dark and flat. A \*dwVintageFilter's picture is now shown in plain sRGB whatever view you choose, and saved so by Save Image and Export AOVs, while the beauty and every other buffer keep your view. The foot of the preview window then says *sRGB (film)*. With the stock on Bypass the filter is glass alone, and follows your view like the rest. In the compositor, a film you wire in is first taken back through your view, so it looks the same in the Composite as by itself, and adds, blurs and glows as light does beside the other buffers. An OpenEXR holds the film's own numbers: in another program, look at that layer in plain sRGB.
- **Film changes show at once, and while you drag:** with RT on in XPU2 or MoonLightIPR, choose another film stock, or change its exposure, grain or halation, and you see it in a few hundredths of a second, made from the picture you already have. Nothing is read or rendered again. Drag a value and the picture follows. The filter's glass in front of a \*dwVintageCamera's lens is part of the render, so a change of that still renders. An edit of any other display filter, or of a light filter, no longer has the whole scene read again; with a car in it, that held Modo for more than a second.

#### History and Diagnostics

- **History: compare your renders side by side:** press **History** above the picture and a row opens under it. Every render you finish is kept there with its settings, its time, its samples and how noisy it is. Click one to look at it. Right-click it for *Set as A* or *Set as B*: the two stand in the **Compare** section at the right of the row, with **Split** and **Difference** above them. If you choose neither, A is the render before and B is the newest. Drag the line of Split across the picture, or take it by either end to turn it, and hold Shift for steps of 15 degrees. The keys A and B show each render alone, with the pointer over the picture. **Diagnostics** lists beside the picture what differs: the settings, which render was quicker and which is cleaner. *Use A's Settings* and *Use B's Settings* put that render's settings back into your scene, and Undo takes them out again. The last ten renders of a scene are kept until you close it, and *Remove Others* lets go of all but A and B. Their pictures are temporary files: *Temporary images* in Preview Preferences shows where they are and how much room they take, and *Erase Images* beside it deletes them all, with whatever a Modo that crashed left there. RT and Rhea add nothing by themselves: *Keep Picture* puts what you see now in the History, also a render you stopped. MoonRay XPU, Vector, Scalar and LS and XPU2 say how noisy a render is in the unit of Target Error, so a lower number is cleaner; MoonLightIPR says its time and samples.

  ![Two renders of a bedroom in the preview window: a noisy one left of a slanted line, a clean one right of it, and the History row below](images/history-split.jpg)
  <p align="right"><i>Two renders from the History: 5 samples a pixel left of the line, 18 and a denoiser right of it. Bedroom by SlykDrako, CC0</i></p>

  ![The preview docked in Modo: two renders of a zombie parted by a slanted line, the Diagnostics beside them and the History below](images/preview-in-modo.jpg)
  <p align="right"><i>Docked in Modo: two renders parted by the line, with the Diagnostics beside them and the History below</i></p>

- **What to set for a clean picture:** *Diagnostics*, in the History, also recommends settings for the render you are looking at, worked out from how noisy each part of it is. Say first whether a denoiser will clean the picture up, with *No Denoiser* or *Denoised*: with one, about a quarter of the samples will do. Each recommendation names the settings, says why, and what time and noise to expect. *Try It* puts it into your scene and renders it, and then shows what came of it beside the render before. Undo takes it out again. Under the list, a small map of each render shows where it is noisy: grey is clean, and the brighter the amber, the noisier. Hold the pointer over a map for the numbers. Renders by XPU2 and by MoonRay XPU, Vector and Scalar have recommendations; those by MoonRay LS and MoonLightIPR have none.

  ![The preview window with Diagnostics open: what is recommended, the readings of both renders and a small map of the noise in each](images/history-diagnostics.jpg)
  <p align="right"><i>Diagnostics for the same two renders</i></p>

#### Realtime and the preview window

- **Quicker drags in Rhea, and quicker XPU2 renders:** in Rhea's Live materials you see up to twice as many pictures while you drag: on a car scene with an RTX 3090, 11 to 14 a second where there were 6 to 7, and closer behind your hand. XPU2's own renders of two car scenes take a sixth to a quarter less time. The pictures are the same. XPU2 now works out the layers of a Modo material that are one colour all over as the scene loads, not again at every ray, and the more plain layers your materials have, the more it saves.
- **XPU2 RT shows the whole view at once:** where Rhea does not draw it (with motion blur on, through a \*dwVintageCamera, or with XPU2 chosen as XPU2 RT's engine), RT now begins with the whole view, coarse for a moment, and sharpens from there, when you switch it on and after each edit. It used to fill in from a few small squares: in the same test scene all of the view is there after 0.14 seconds, where a third of it was after 0.6.

  ![A bedroom in the preview, 2 and 4.4 seconds after an edit: a few small squares of it before, the whole room now](images/xpu2-rt-start.jpg)
  <p align="right"><i>XPU2 RT after an edit, at the same moments, on a room of 1.5 million polygons with an RTX 3090</i></p>

- **Quicker XPU2 previews at large sizes:** making the pictures you watch held the graphics card up, more so the larger the preview. In a simple test scene at 1920 x 1080 with an RTX 3090, RT without Rhea now comes to rest in 9.6 seconds instead of 13.2, with a film shown it takes a quarter less time too, and a render whose picture you watch a tenth less. The finished pictures are the same.
- **Material edits show at once, and while you drag:** with RT on, an edit of a material now reads and sends that material alone, not every material in the scene. On a car scene in XPU2 Rhea, a new color shows after about 0.6 seconds where it took more than five, and Rhea keeps its light cache. Drag a color or a slider, a layer's opacity among them, and you see it change as you go, about four pictures a second there; before, nothing showed until you let go. Switching a texture layer on or off no longer makes Modo wait either. What the material throws on its surroundings follows when you release the mouse. MoonLightIPR shows a dragged color or slider as well, with *Follow drags* on (Preview Preferences). An edit that changes how a material is built, such as a layer switched on or a node connected, still loads the scene again.
- **Your view stays as it is with RT on:** opening the History, or a line of the status coming and going, no longer renders the picture again. With *Fit to window*, RT takes the new size of the view the next time you move the camera or an object. That and a resize of the preview window no longer load the scene again in XPU2 and MoonRay XPU, which took seconds in a heavy scene.
- **Move the camera and pick objects in Draft too:** with *Camera Navigation in RT and Draft* on, in the preview window's Options, drag with Alt in the outlines to move the camera, as with RT on: Alt turns it, Alt+Shift pans, Alt+Ctrl dollies. A left click selects the object under the pointer, in Draft and in RT, and now highlights the material you clicked as well, in the item list and the Shader Tree. Shift-click adds both to what is selected, and Ctrl-click takes them out.
- **Rhea says when its light cache is warming:** from the moment RT comes on in XPU2 Rhea, or a light changes, the status under the picture reads *Warming light cache* until XPU2 has finished its first whole picture. From then on it says how much of the view Rhea knows, as before.
- **Notices keep up with your edits:** a notice about a camera, a light or a MoonRay item goes as soon as you put its cause right; some stayed until the whole scene was read again. And when a picture is dark because a \*dwVintageCamera is stopped down with *Physical exposure* on (f/16 lets in 1/64 of the light of f/2), the notices now say so, and what to change.

#### Motion blur

- **Motion blur follows the way a part really takes:** in XPU2 and MoonLightIPR, a fast propeller, a rolling wheel or something flying along a curve now blurs along its own path while the shutter is open. It was worked out from two moments alone, when the shutter opens and when it closes. A propeller three quarters of a turn on was blurred a quarter of a turn the wrong way, one a whole turn on stood still, and a fast-rolling wheel left its axle. The kit now looks up the moments in between in Modo, for the parts that need it: as many as the camera's *Rotation Motion Keys* (MoonRay tab, 16), and more by itself where a part turns further. MoonRay and MoonRay XPU still go by the two moments.

  ![A propeller, a rolling wheel and a ball thrown in an arc: at the frame, blurred as before, and blurred as now](images/motion-blur-paths.jpg)
  <p align="right"><i>Before, the propeller blurred the wrong way round, the ball's path bent down and the wheel sank through the floor</i></p>

- **Turning parts are lit as they turn in XPU2:** a propeller or a flat blade was lit all the way round as it stood when the shutter opened, too bright on one side and too dark on the other. MoonRay always had it right.
- **XPU2's Motion vectors have their full length:** with the camera's *Rotation Motion Blur* on, as it is by default, those of moving objects came out about fifteen times too short, so motion blur added in a compositor hardly showed.

#### The MoonShine graph editor and the Compositor

- **A cleaner look for the MoonShine graph editor and the Compositor:** both windows now have the same dark panels, with light text that is easy to read. A value you have changed shows in blue, and one that a wire gives is grey, with its name in the wire's color. What is selected or switched on is amber. Each node in the lists has a dot in the color of its wires, the grid stays crisp however far you zoom, and the Compositor's *Add* menu is in groups. The ramp window, the color picker, the menus and the questions match.

  ![The MoonShine graph editor, before and after](images/moonshine-look.png)

  ![The Compositor, before and after](images/compositor-look.png)
  <p align="right"><i>The MoonShine graph editor and the Compositor, before and after</i></p>

- **Drag images into the MoonShine graph:** drag image files from Explorer straight into the MoonShine Graph Editor, docked or in its own window. Let them go on empty canvas to add them, on an image node to replace its image, or on an input to connect them; what would take the image lights up as you hold it there. A color is read as color and a roughness as data, a normal map comes in through a Normal Map node, and the tiles of a UDIM set become one node. Your files stay where they are, and Ctrl+Z takes the images off again.
- **The Compositor keeps up with you:** change a value in the compositor graph and the picture follows at once; drag a value and the picture moves with it, in the preview and in the small viewer beside the graph. Each edit used to go through files on your disk, and with RT on the whole scene was read again for it, though a compositor graph changes nothing in a render: on a 1920 × 1080 picture of a car that was two to three seconds an edit, and Modo stood still for up to one of them. It now takes about a fifth of a second, and Modo is not held up. Ctrl+Z in the graph is as quick. The finished picture is the same as before.
- **Drag the Compositor's settings, as in MoonShine:** drag left or right on any number of a node to change it, with Ctrl held for finer steps and Shift for coarser ones, and the picture follows. Its sliders move the picture while you drag them, not only when you let go. A colour now has a swatch beside its numbers: click it for the colour picker, or Shift-drag it to make the colour brighter or darker; the colour shown on a Colour node in the graph does the same. However long a drag is, one Ctrl+Z takes it back, also right after it.

#### Scenes

- **A scene that is one huge mesh loads sooner:** a very large mesh is now read by all of your processor's cores, not by one. A spaceship of 3.6 million polygons in a single mesh is read from Modo in about 23 seconds where it took 44, and in 3 seconds instead of 19 after you edit it, on a 12-thread processor. Scenes made of many meshes were read that way already and load as before.
- **Fit to Camera brings the curtain to your camera:** press it on a \*dwRainVolume, \*dwFogVolume or \*dwIceCloud and the curtain comes in front of the render camera, turned to face it and filling its frame, wherever it stood. Your camera stays as you set it. The button used to ask you to turn the camera when the curtain was behind it or edge-on. The curtain keeps its depth and its distance from the camera, and moves farther away only where the camera would be inside it.

#### Fixed in renders

- **Save Checkpoints works again:** with it on, in Render Settings, a render to a file stopped at once with an error in any scene that has a mesh. A render cut short, by a crash or by *Stop*, now goes on from its last checkpoint when you render the same scene to the same file, also after you have opened the scene again. If the scene has changed since then, the message says what changed (the camera, the materials, the samples). A finished render removes its `.recovery` folder, so you can edit the scene and render to the same file again.
- **Continue ends as the whole render would have:** with a display filter in the scene, XPU2 began again from the start when you pressed Continue, and MoonRay's finished picture came out a little too dark, after Continue and after an interrupted final render was resumed. Continue also began again if the preview window had changed size since, even by a pixel or two.
- **Black squares in the dark parts of an XPU2 render:** where light reaches a pixel only now and then, XPU2 could take a small square of the picture for finished before any light had been found in it, and the denoiser kept the square as if it were detail. XPU2 now looks at the squares around it before it stops, and goes on where they are still finding light.
- **XPU2 stops where a picture is clean:** it took the edge of an object or a smooth gradient for noise, and went on there with as many samples as it was allowed, though nothing more could come of it. A render told to stop at a noise (*Halt at Noise*, with samples to spare) is done far sooner: two test scenes took 6 and 8 seconds, where XPU2 was still at work after 45. A render held to its samples looks as it did.
- **Lights seen through a lens stay in place:** in MoonRay XPU and MoonRay Vector, an area light the camera sees now stands in its place through depth of field, a \*dwVintageCamera, an orthographic or a stereo camera. MoonRay looks for such a light from the middle of the camera, so it stood a little to one side, and an orthographic camera could miss it altogether. A light in front of a partly see-through surface no longer shows at half its brightness, and one behind such a surface is seen through it, in XPU2 as well. MoonRay Scalar always had this right. If you want MoonRay's own way back, switch off *Lights seen through a lens stay in place* in the MoonRay Source Overrides (Preferences, MoonRay).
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
- **Drags that Rhea does not draw show the whole view:** with motion blur on, through a \*dwVintageCamera, or with XPU2 chosen as XPU2 RT's engine, you see all of it as you move, coarse at first and finer as soon as you pause. In a heavy scene the view stood still until you let go.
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
- **Presets for the atmospherics:** \*dwFogVolume, \*dwIceCloud, \*dwIridescentCloud and \*dwRainVolume have a Preset popup at the head of their settings, as \*dwOcean has: Thick Fog, Morning Fog, Glory and Fogbow, Mist, Desert Dust, Wildfire Smoke, Sea Haze and Smog; 22 Degree Halo, Sundogs, Sun Pillar, Tangent Arcs, Halo Display and Thick Cirrus; Iridescent Edges, Iridescent Patches, Lenticular, Thin Veil and Pileus Cap; Light Shower, Moderate Rain, Heavy Downpour, Distant Shower, Supernumerary Bows, Drizzle and Fogbow. Each sets what the phenomenon is made of (droplet or crystal sizes and shapes, how they fall, visibility, rain rate) in one undo; where the item stands, its size, sun, Infinite Depth and Feather are left as they are. The popup shows Custom once a setting is changed.
- **The denoiser keeps metallic flakes and more fur detail by default:** in new scenes, and scenes that never set them, Keep Metallic Flakes is on (it only acts where a material has Glitter) and Keep Fine Detail is More, half of the strands' rendered detail put back over the denoised fur. Scenes that set either keep their choice.
- **Important Parts First greys out under Linux XPU scheduling:** with XPU scheduling set to Linux in the Preferences, MoonRay XPU renders in MoonRay's own tile order and does not use Important Parts First, so the setting is greyed in XPU or Auto mode. Under Windows scheduling, or in Vector or Scalar mode, it can be turned on.
- **Infinite Depth stays behind the sea:** a \*dwFogVolume, \*dwIceCloud or \*dwRainVolume with Infinite Depth is part of the sky, so whatever stands in front of it hides it, an infinite \*dwOcean included. Its glory, fogbow, halo or rainbow was drawn over the water, at full strength, wherever the sea lay inside or beyond the curtain's box. In MoonRay, XPU2 and MoonLightIPR alike.
- **The kit's own MoonRay items start with \* in the menu:** in Add MoonRay Item, \*dwBackplate, \*dwTiltShiftCamera, \*dwOcean, \*dwRainVolume, \*dwFogVolume, \*dwIceCloud and \*dwIridescentCloud have an asterisk before their names: they are proposals written for this kit, not DreamWorks' own MoonRay classes. Their tooltips say so.
- **\*dwIridescentCloud shows a VDB file you choose:** picking its file sets Shape to VDB File and sizes the cloud to about a kilometre across, unless you have sized it yourself. A cloud made as built-in patches stayed at the size of the file's own units, a few metres of cloud kilometres away, and seemed not to render.
- **\*dwFogVolume has no Hide Droplets:** a fog's glory, corona, fogbow and haze are its droplets' own light, so hiding the droplets hid them too. A fog now always renders with them; \*dwRainVolume keeps the setting.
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
- **Atmospherics**, a new group under MoonRay > Add MoonRay Item, for the sky's own effects: \*dwRainVolume moves there, beside three new items.
- **\*dwFogVolume:** fog or cloud of water droplets, by their size in micrometres and how far you see through it. Seen with the sun behind you, it shows a **glory**, coloured rings around your shadow on the fog; looking toward the sun, a **corona**, coloured rings about the sun; and a white fogbow. It picks or makes its sun when you create it, as \*dwRainVolume does.

  ![A glory (left): coloured rings about the point opposite the sun in a fog of 10 micrometre droplets; a corona (right): coloured rings about the sun seen through the same fog](images/rain-volume-glory-corona.png)

- **\*dwIceCloud:** a thin cloud of ice crystals that makes **halos** about the sun: the 22 degree halo, red on its inside with the sky darker within it, and, with compact crystals, the fainter 46 degree halo. Its crystals can be flat plates, compact prisms or long columns. Created, it stands between the camera and the sun, where its halos show.

  ![An ice cloud before the sun: the bright 22 degree halo, red on its inner edge, and the faint 46 degree halo around it](images/ice-cloud-halos.png)

- **\*dwIridescentCloud:** a cloud whose water droplets grow from small at its edges to larger in its core, so that near the sun its edges show **iridescence**: pastel pinks and greens in bands that follow the cloud's edges, as in a cap cloud over a storm cloud. Its shape is **built-in patches**, thin, broken patches of cloud as altocumulus and lenticular clouds are; a **built-in pileus**, a thin cap draped over a dome, as over a rising storm tower, smooth or, with Softness lowered, heaped in billows the size of Patch Size, its droplets growing in from its edge so that its colours fill the cap in long bands about the sun; or an OpenVDB file of your own (EmberGen, Houdini, Blender). The built-in ones are made for you from their width, thickness, patch size, coverage, softness, stretch and seed. Its droplet sizes at the edge and the core, how deep the core is in metres, and how far you see through it are its own too; made, it starts with built-in patches a kilometre across, asks for its sun and stands toward it. Colours show best in a thin cloud a few degrees beside a sun hidden behind another cloud, or just out of the picture; droplets of 1 to 2 micrometres spread them furthest from the sun.

  ![A thin cloud near the sun, its edges in bands of pink, green and gold](images/iridescent-cloud.jpg)
  <p align="right"><i>*dwIridescentCloud near the sun, in MoonLightIPR</i></p>

- **Sundogs and arcs:** \*dwIceCloud's new Crystal Orientation lets its crystals settle as they fall, as real ones do: flat plates make **sundogs** either side of the sun, the **circumzenithal arc** (a vivid rainbow-coloured smile high above the sun) and the parhelic circle; long columns make the **upper tangent arc** (a gull wing on top of the 22 degree halo) and the supralateral arc. Plates and Columns gives both. Oriented Share sets how many settle, so the 22 degree halo can stay with them, and Wobble how far they tilt: little gives sharp sundogs. The arcs move with the sun's height, as in the sky.

  ![An ice cloud of plates and columns under a sun 15 degrees up: the 22 degree halo with a sundog either side on the white parhelic circle, the upper tangent arc's gull wing on top of the halo, the supralateral arc above, and the rainbow-coloured circumzenithal arc high over the sun](images/ice-cloud-sundogs-arcs.png)

- **Haze:** \*dwFogVolume's new Particles choice makes it a haze of dust, smoke, sea salt or sulfate instead of water, with particles from 0.02 to 5 micrometres. Its colour comes from the particles themselves: fine smoke reddens the sun and leaves the sky above it blue, for smoky and wildfire sunsets; dust gives a tan, pastel horizon and a wide glow about the sun; smoke and dust also absorb some light, so their haze is darker and browner than sea salt's.
- **Moonbows and lunar coronas:** the sun picker of every atmospheric item now reads Sun or Moon. Pick a dim directional light as the moon, and rain, fog, ice and iridescent clouds show their bows, coronas and halos by moonlight, as faint as that light.
- \*dwRainVolume's drops can also be as small as cloud droplets (Rain Rate 0), with the same glory and corona.
- Fit to Camera sizes \*dwFogVolume's and \*dwIceCloud's curtains too.

Rendered in MoonRay and XPU2, and \*dwIridescentCloud in MoonLightIPR too.

## New in 0.6.3.4.1

- **Rhea always ends on XPU2's picture:** a tester saw Rhea's first look (Radiance projection, just after switching from XPU2 RT) stay on screen while XPU2's frame finished underneath, until the camera moved. The frame now always ends on XPU2's finished picture, and if Rhea had to step in, the Render Log says why (Report a Problem sends it with the report).
- **Rhea's status tells what it really knows:** "of the view known" counts only what Rhea has learned. Starting cold it said "100% of the view known" from the first second; it now starts at 0% and rises as XPU2 teaches it.
- **The environment never silently lost:** a tester's MoonRay and MoonLightIPR renders went on without their environment light, with no error, after a larger scene had been opened, until Modo was restarted. The renderers kept loaded between previews now start fresh when another scene is rendered, and an environment's picture that cannot be read is made again (or the scene is lit by its average colour); each time, the Render Log says so (Report a Problem sends it).
- **Why an environment is missing, said:** where a scene has an environment and none reaches the renderers, the Render Log says why for each (not render-visible, replaced by a MoonRay environment light, no layer drawn). A MoonRay environment light set to replace Modo's environment no longer leaves the scene with none when its picture is missing: Modo's environment is kept, and the Render Log says so.
- **Modo Dome Lights render:** a Modo Dome Light lights the scene in every engine, beside the environment as in Modo, by its colour and strength, and by its picture where it has one (an Image Map of Light Color on it, laid Spherical). It was skipped ("Skipped unsupported light").
- **An HDRI's bright sun no longer speckles the picture:** an environment or Dome Light picture laid by any projection but plain Spherical along Y is shrunk into the environment's composed map, and around a very bright sun the shrinking rang below zero. MoonRay drew it as black and white speckles, XPU2 rendered the scene darker and MoonLightIPR brighter. It is now clamped at zero, and the three engines agree.
- **MoonLightIPR's background gradient smooth beside a picture:** with an environment picture or a textured Dome Light, a gradient environment beside it showed bands in MoonLightIPR. It is smooth again.

## New in 0.6.3.4

- **The rainbow in the right place in every engine:** with the camera turned away from the scene's axes, XPU2 and MoonRay's final renders drew a Rain Volume's curtain, and its rainbow, off to one side (as far as the camera was turned), and a feathered curtain faded in the wrong place. All three engines now draw it where MoonLightIPR does.
- **Fit to Camera**, under \*dwRainVolume's curtain size: one click sizes the curtain to fill the render camera's frame and centres it in the view, keeping its distance, depth and facing. The bows stay where they are in the sky; the curtain now shows them across the whole frame, with Feather fading out at its edges.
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

  ![The same section cut before (left: ribs and steps rounded off) and now (right: sharp)](images/render-booleans-exact-cut.png)
  <p align="right"><i>The same section cut in 0.6.3.2 (left: ribs and steps rounded off) and now (right)</i></p>

- **Render Booleans and rounded edges update fast:** hiding, showing or editing parts no longer works out every cut and every rounded edge again; only what changed is. Moving a Render Boolean, or a part it cuts, recuts only what moved, in a fraction of a second on complex CAD parts where it took seconds, and XPU2 takes the move as a change to the scene instead of loading it all again. MoonLightIPR follows a drag of one live; MoonRay and XPU2's realtime update when you let go.
- **XPU2 shows heavy scenes sooner:** a scene with heavy subdivision or displacement shows its first picture within seconds, in realtime and in renders and animations too, and goes on to full detail without starting again.
- **\*dwOcean presets:** a Preset popup at the top of the Ocean settings starts a sea from Calm, Light Breeze, Open Sea, Rough Sea, Storm, Long Swell, Lake or Tropical Lagoon: the wind, waves, swell, foam, colours and roughness set at once, ready to change. Ctrl+Z undoes it.

  ![The eight \*dwOcean presets, from Calm to Storm, a long swell, a lake and a tropical lagoon](images/dwocean-presets.png)
  <p align="right"><i>*dwOcean's eight presets, each as it starts</i></p>

- **Rounded Edge Width in your units:** the width shows in millimetres, centimetres, metres, inches, microns or feet, chosen per object with Width Unit. Type a number in Modo's Default Unit, or a number with its own unit (5 mm, 0.2 in): Width Unit turns to the unit you typed in.
- **Preview fits its window:** Preview Preferences > Realtime preview resolution > Fit to window (the default where none was chosen) renders the realtime preview as large as the preview window shows it, never larger than the render, and again when the window is made larger or smaller: a 5K scene no longer needs its preview size tuned by hand.
- **Convert the selection to MoonShine:** right-click a material or a material group in the Shader Tree > Convert to MoonShine Network, or MoonRay > Shader Tree -> MoonShine (Selected): only the materials selected, or every material in a selected group, are converted; the rest of the Shader Tree stays as it is, and the material's properties show the result at once.
- **Fixes:** Select Mesh Here picks the right part through an orthographic camera (it took the ground) and through Render Booleans' cuts; a Render Boolean dragged with realtime on no longer stops the preview ("Render unavailable"); in XPU2 a part moved under a Render Boolean is cut where it now stands, and a Render Boolean that only grazes a part no longer leaves the scene to MoonRay; material names with accented letters (Glänzend) no longer stop Evaluated geometry from being read.

Install the new kit and runtime together. Coming from 0.6.3.2, XPU2's shaders need no compiling again; from an earlier release, choose **Compile XPU2 Shaders** once more (MoonRay > XPU2).

## New in 0.6.3.2

- **Rounded Edge Overhaul:** an object's rounded edges are now drawn in its shading, in every engine, for CAD models above all: each edge catches the light as a fillet does and a corner as a ball, lights past the edge reach it and its reflections wrap around it, while the mesh, its textures and its outline stay as modelled. Gone are the dark bands along rounded edges (in MoonRay's graphics card mode, XPU, along every one), and the notches and streaks at the tight corners of n-gons, where the rounding is wider than their little edges. MoonRay renders rounded edges in XPU mode as on the processor.

  ![A cube rounded by its MoonRay tab beside a cube modelled with rounded edges, under a low sun](images/rounded-edges-shading-vs-real.jpg)
  <p align="right"><i>Rounded Edge Width on the MoonRay tab (left) and a mesh modelled with fillets (right)</i></p>

  ![A block whose caps are n-gons with tiny rounded corners: rounded, and sharp](images/rounded-edges-ngons.jpg)
  <p align="right"><i>n-gon caps with corners tighter than the rounding: rounded (left), sharp (right)</i></p>

- **Transfer Modo Rounded Edges Values to MoonRay Meshes** (MoonRay menu): Modo's Rounded Edge Width, Angle and Same Surface Only, set on materials, written to the MoonRay tab of every mesh they are on, or taken off the MoonRay tab again; for the selected meshes or all of them. A mesh whose materials round differently takes the widest. Modo's materials are left as they are, and Ctrl+Z undoes it.
- **Highlights Only** (Rounded Edges on an object's MoonRay tab): the rounded edges show in the highlights only. Each edge catches the light in its reflections as a fillet does, while its diffuse shading keeps the face's own normal, so the edges never darken toward a face in shadow; for CAD models in studio light. Off, an edge shades as a fillet in light and shade alike.

  ![The same rounded cube with Highlights Only off and on](images/rounded-edges-highlights-only.jpg)
  <p align="right"><i>Highlights Only off (left) and on (right): on, the edges catch the light without darkening toward the shadowed side</i></p>

- **XPU2's final renders always start with the full scene:** the switch Coarse first picture in renders (Preferences > MoonRay > XPU2) is gone. Realtime keeps its quick first picture.
- **Rounded edges come from the MoonRay tab alone:** an object's edges round only where its MoonRay tab's Rounded Edge Width is set. Modo's own Rounded Edge Width on materials is no longer read, so scenes whose materials carry it (often imported ones) no longer round edges that nobody asked for.
- **Car windows and other glass modelled as two surfaces render as glass again**, where they showed as mirrors. The switch **Open sheets refract alike from both sides** (Preferences > MoonRay), new in 0.6.3, is now off by default, for everyone, whatever 0.6.3 had stored: turn it on only for glass made of a single sheet, such as a pane, a leaf or an insect's wing. For one object alone, tick Thin Geometry on its material (MoonShine - Modo Controls) and leave the switch off.
- **Rounded edges need nothing prepared:** nothing is baked or kept in the cache for them, so a scene with many rounding meshes starts at once. The crease where two separate meshes meet is no longer rounded (0.6.3 baked a fillet there); model one where it is wanted.
- **XPU2 holds larger scenes:** big meshes go to the graphics card in pieces, and textures are made smaller only when they are what ran out of room, where XPU2 shrank them four times over and could leave the scene to MoonRay XPU.

Install the new kit and runtime together, then **Compile XPU2 Shaders** once more (MoonRay > XPU2): XPU2's graphics card programs changed with the rounded edges.

## New in 0.6.3.1

- **XPU2 renders about twice as fast by default:** Generation Samples (Render Settings > XPU2 Sampling) now starts at 8 instead of 16, which looks nearly the same in about half the time (pictured under 0.6.3 below). Scenes saved with their own Generation Samples keep them. OpenQMC sampling (Preferences) was also switched on in this release.

  *Correction (December 2026): earlier notes credited OpenQMC with less noise, and with 8 samples looking like 16. Measured against converged references, it made no difference to XPU2's noise. XPU2's own sampler already spreads the samples that matter most evenly (the pixel, the lens, the shutter and the first bounce); OpenQMC only changed the later bounces, where it did not help. MoonRay XPU never used OpenQMC, and already spreads its first three bounces evenly.*

  ![XPU2's sunlit room at 16 samples a pixel: OpenQMC off, OpenQMC on and both bounces drawn jointly leave the same noise (100%, 100% and 99% of the error off), beside a 2304-sample reference](images/xpu2-openqmc-room-comparison.png)
  <p align="right"><i>XPU2, a sunlit room at 16 samples a pixel: OpenQMC off, on, both bounces drawn jointly (a test), and the 2304-sample reference</i></p>

  ![XPU2's HDR-lit stage at 16 samples a pixel: OpenQMC off and on leave the same noise (100% and 102% of the error off), beside a 2304-sample reference](images/xpu2-openqmc-stage-comparison.png)
  <p align="right"><i>XPU2, an HDR-lit stage at 16 samples a pixel: OpenQMC off, on, and the 2304-sample reference</i></p>

- **XPU2's final renders no longer restart:** Render, renders to a file and animation frames start with the full scene, where XPU2 rendered a coarse picture almost to the end and then started again. Realtime keeps its quick first picture. This is the switch **Coarse first picture in renders** (Preferences > MoonRay > XPU2), off by default: leave it off and renders do not restart. Turn it on only if you want a quicker first picture and don't mind the render starting over once.
- **XPU2 renders scenes with more than 256 textures**, where it left them to MoonRay XPU.
- **Texture-driven replicators:** a copy whose placement comes out undefined is left out, where XPU2 left the whole scene to MoonRay XPU ("Singular instance transform").

Install the new kit and runtime together. XPU2's graphics card programs did not change: there is no need to compile XPU2 shaders again after 0.6.3.

## New in 0.6.3

- **Rain Volume:** rain that makes **rainbows**, the primary bow and the fainter secondary with its colours reversed, from the drops' own optics. It comes as a thin rain curtain facing the sun it picks, or makes, when you create it. Rendered in MoonRay and XPU2.

  ![A double rainbow in a rain curtain against a dark sky: the bright primary bow inside, the fainter secondary outside with its colours reversed](images/rainbow-double.png)

  ![A rainbow arcing across a daylight sky over the sea](images/rainbow-daylight.png)

- **Rounded edges:** Modo's Rounded Edge Width renders as truly rounded edges, in light, shadow and reflections, with no bevelling of the mesh, so n-gons round too. Width, angle and Same Surface Only can be set per object on its MoonRay tab.

  ![A rounded cube under a low sun: the plugin's rounded edges (left) beside a cube modelled with rounded edges (right)](images/rounded-edges-virtual-vs-real.jpg)

  Where two rounding meshes meet or cross, the crease between them is rounded too, as Modo rounds it: each mesh's shape near the meeting is baked once into the cache folder, and the renderers fill the crease with a fillet of the rounding width that follows each mesh's own rounded edges.

- **Dielectric Priority** (the object's MoonRay tab): overlapping glass and water, such as a drink in a glass, render as one, the higher priority taking the overlap. On with Render Settings > Overlapping Dielectrics.

  ![A glass ball and a glass cube that overlap: on the left the ball ends where the cube begins, on the right it shows as a dark ball inside the cube](images/dielectric-priority.jpg)
  <p align="right"><i>Two pieces of glass that overlap, with Dielectric Priority on (left) and off (right)</i></p>

- **Render booleans:** a Render Boolean item cuts meshes at render time, in every engine.

  ![Render booleans: a sphere with a wedge cut out, a block of cheese with round holes, and a sphere cut by a cylinder, their cut faces shaded and casting the cut shadows](images/render-booleans.webp)

- **A chosen denoiser applies in every engine**: there is no separate Denoise Preview switch.
- The Ocean and Backplate items are **\*dwOcean** and **\*dwBackplate** on the MoonRay tab.
- **The graph editor's Save Preset** asks where to save the preset.
- **Rain Volume's Rainbow Bands:** show both bows, only the lower (the primary), or only the higher (the secondary). A Rain Volume with no sun to make its rainbow says so when you render.
- **Rain Volume's curtain, three new controls:**
  - **Infinite Depth:** the curtain behaves as if it went on forever, like part of the sky. The rainbow shows at the strength an endless curtain gives, whatever the curtain's depth, and what is behind the rain stays clear.
  - **Hide Drops:** the raindrops are not seen, only the bows' colours: no grey haze, no white glow inside the bow, nothing behind the rain dimmed.
  - **Feather:** the rain and its rainbow fade out softly toward the curtain's sides, top and bottom, instead of stopping at a hard edge.

  ![The Rain Volume's curtain six ways: rain with its rainbow; feathered at its edges; with Infinite Depth; with Hide Drops, the bows alone; Hide Drops feathered; and Infinite Depth with Hide Drops](images/rain-curtain-modes.png)
- **Render booleans' cut faces** take the material the boolean is given, Local Shader and Use Surface included.
- **XPU2 Rhea's hybrid look**, the new default. Rhea is what the preview shows while XPU2 is still working, during a camera move and before XPU2's render comes in. It had two styles: its radiance projection, the scene's lighting as XPU2 has already rendered it, close to the final picture but only where XPU2 has seen the view; and the vector gradient, each object a smooth shaded gradient in its own colour, ready anywhere at once. The hybrid look uses both: the lit picture where Rhea has seen the view, the gradient where it has not (a part of the scene just turned into view), the two fading into each other, the lit picture spreading as XPU2 renders more.
- **Realtime in scenes of heavy replicators:** after a camera orbit, XPU2 gets the update in about 2 seconds, where it took up to 15.
- **XPU2 renders very small instances**, such as thousands of tiny replicated jellyfish, that it refused as broken before.
- **MaterialX files built from BSDF closures** import as one MoonRay material each, such as a glazed ceramic with gold and dust.
- **UDIM texture sets render on Windows**, and MoonLightIPR draws node textures over them tile by tile.
- **Export AOVs** keeps the environment in the beauty when the render kept it, in the denoised beauty of a multilayer EXR too.
- **XPU2 animations render to the end:** a long animation no longer stops partway with XPU2 handing the rest to MoonRay XPU ("ended unexpectedly"), nor goes over to MoonRay XPU at HD sizes or on ocean scenes ("GPU launch backpressure"). Each frame starts from that frame's own scene.
- **Open meshes refract alike from both sides** (a MoonRay Source Override, on by default): a glass plane, a leaf or an insect's wing made of a single sheet bends and reflects light the same seen from either side, as Thin Geometry glass does. Before, its back bent light as if it were leaving solid glass, and at a glancing angle showed only a dark reflection. Closed glass, such as a bottle or a drink, and nearly closed glass, such as a ball open at its poles, is as before, and a Two Sided texture still tells the back from the front. In MoonRay, XPU2 and MoonLightIPR.
- **Rounded edges:** the rounding follows the surface's smoothing, so where a rounded edge meets smooth-shaded faces there is no visible seam. The width, angle and Same Surface Only set on an object's MoonRay tab take effect, and changing a material's Rounded Edge Width updates the preview at once.
- **Render booleans** leave alone a mesh whose material has Enable Surface Clipping off, as Modo's clipping does.
- **Compile XPU2 Shaders** takes about half as long.
- **OpenQMC sampling (XPU2)**, in Preferences, off by default: XPU2 draws its light and bounce samples after the first bounce from OpenQMC's sequence, where it drew them at random. Up to the first bounce (the pixel, the lens, the shutter, the first hit's light and bounce samples) XPU2 already spreads its samples evenly with its own Sobol sampler, with OpenQMC on or off. Generation Samples 8 looks nearly the same as 16 in about half the time. *Correction (December 2026): earlier notes said OpenQMC leaves less noise at the same samples, and credited it with Generation Samples 8 looking like 16; measured against a converged reference, OpenQMC makes no measurable difference to XPU2's noise, with light straight from an environment or bounced about a sunlit room. XPU2 already draws the samples that make most of the noise (the pixel position, the lens, the shutter time and the first hit's light and bounce directions) from its own evenly spread, Owen-scrambled Sobol sequence. OpenQMC, an Owen-scrambled Sobol sequence too, replaces only the plain random numbers XPU2 draws for the light and bounce directions after the first bounce, one pair a bounce, unlinked to the bounces before it, so whole paths come out no more evenly spread than random ones. Drawing the first two bounces together from one OpenQMC point (a test) changed nothing either. MoonRay XPU never used OpenQMC, and has no such gap: MoonRay spreads the pixel position (PMJ02), the lens and the light and bounce directions of the first three bounces (progressive Poisson-disk tables) evenly, and draws at random only past them, so OpenQMC would not be expected to lower its noise either.*

  ![Four P-51 Mustangs over the sea in XPU2 with OpenQMC: Generation Samples 16 in 39 seconds, 12 in 32 seconds and 8 in 21 seconds, all but the same](images/xpu2-openqmc-generations-16-12-8.jpg)


**Install** the new kit and runtime together, then **Compile XPU2 Shaders** once more (MoonRay > XPU2): XPU2's graphics card programs changed.

## New in 0.6.2

- **MoonLightIPR's rough glass** counts each pass through the glass, in and out, as a glossy bounce, as MoonRay does: folded rough glass, such as a glass dragon, is no longer filled with a milky light where MoonRay and XPU2 show it dark.

  ![Rough glass balls in MoonLightIPR: before 0.6.2 (top), milky where light passed through the glass again and again; now (bottom), dark as MoonRay draws them](images/rough-glass-before-after.jpg)

- **MoonLightIPR's coats** as MoonRay's: a MoonRay glass or paint with its clearcoat on is dimmed and bent by the coat, so coated glass is no longer a third brighter than in MoonRay, and a coated paint matches too, with Clearcoat Bending on or off.

- **MoonLightIPR draws more of MoonRay's scene:** an independent clearcoat normal and its dial; a metal's edge colour; RGB to Normal Map; each light's shadow near and far distances, ray termination lights, two-sided and reversed rect and disk lights, and a spot's falloff curve, aspect ratio and focal plane; a spherical camera seen from inside with an offset radius, and a DomeMaster3D interocular distance map. Also drawn now: a light picture's gain, contrast, gamma, offset, saturation and temperature; an EnvLight's picture placement; MoonShine displacement switches and scales; cylindrical and spherical projections; maps on Diffuse Transmission and on a Colour Correct's gain; Layer and Mix material masks; primvar and attribute readers; Curvature Map; USD textures; Switch Normal Map; a MoonRay Box's and Sphere's switches. A camera with depth of field and no aperture renders sharp, where MoonLightIPR refused the scene.
- **Assign Selected to MoonRay Material Group** (the MoonRay menu, and M where it is given the key; it was Assign MoonShine Material to Mesh): **Assign Material to Selected** puts a material the scene already has on the selected polygons or meshes, as Modo's Polygon Set Material does, without making a new one. It is greyed out unless the name is an existing material group, and naming one shows that material's colour.
- **Every MoonRay camera's and light's own tab** (\*dwTiltShiftCamera, dwPerspectiveCamera, the MoonRay lights...) **shows its controls again**, such as the tilt-shift camera's lens tilt and tilt direction. They had gone missing since the cameras and lights became Modo items.
- **XPU2:** a scene with no meshes no longer goes over to MoonRay XPU; Light and Material Samples go up to 16.
- **The graph editor** marks the inputs MoonLightIPR does not draw orange, with a restricted sign.

  ![A MoonShine material's inputs in the graph editor, those MoonLightIPR does not draw in orange with a restricted sign](images/graph-editor-not-drawn.png)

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

## Modo's textures as Modo draws them

- **Enhance: Modo Tiles** are laid by their own **X Repeats and Y Repeats** (24 by 12 to the unit by default), through the object too, and each tile is whole unless **Regions** is on. Before, every tile was five to ten times too large and a random grey. Against Modo's own pictures, 12 of the 31 Tiles now match closely, where 2 did.

  ![Tiles Checks and Bricks: Modo (left of each pair) and the plugin (right), before (left column) and now (right column)](images/parameter-soak/tiles-against-modo.jpg)

- **Enhance: Modo Waveforms** bend the value beneath them, as Modo's do: Ramp gives back what is under it, Gamma darkens it, Sine turns it into waves. They were drawn as stripes of their own. Their curves follow Modo's to within 3% on average for 15 of the 16 Waveforms, with **Invert, Reverse, Repeat and Triangle**.
- **Enhance: Modo Geometric** Box, Linear, Corners, Circular, Polygon, Ring, Dimples, Grid, Radial and Spiral repeat as Modo's do, with Modo's soft bands. They were drawn one shape to a square metre.
- **A notice for settings that need a switch:** some Enhance: Modo settings do nothing until another is set, and Modo's form does not say so (Cellular's Octaves, Frequency and Increment need Fractalize on; a texture's noise Seed, Octaves, Scale and Detail need its Magnitude). A render that changes one while its switch is off now names it in its notices. All of them are listed in [Procedural settings that need a switch](PROCEDURAL_SWITCHES.md).
- **Enhance: Modo Rounded Tile** renders: it was black in every engine. Its **Distrib**, and Diamond Deck's, fade the tiles to the Back colour as in Modo.
- **More Enhance: Modo textures match or come close to Modo's own pictures**: Caustic, Crackle, Wires, ArtDeco, Electric, Pebbles, Marble Vein, Dented, Peened, DinoSkin, Disease, Monster, Planet, Terra, Windows (black before), Rings, Nurnies, Geometric Cubic and Iris, the Panels (eight times too large before) and Tiles Spots (white before), TarTan, Diamond Deck, Bricks, Paving, Basket, Cubes, TriHexes, Lattice, Fish Scales, Shingles and Parquet. Frequency, Increment, Max Freq, Latitude and Peel Width now change them as in Modo, where they did nothing. **Leather** is Modo's overlapping soft lines, and follows its Magnitude and Octaves; **Peened**'s dents stay round and Magnitude draws them out, as in Modo; **UVLEDs** is Modo's level meter, not a board of dots.

  ![Fifteen Enhance: Modo textures: Modo (left of each pair) beside the plugin (right)](images/parameter-soak/procedurals-against-modo.jpg)

- **EasyGrad** reads what is beneath it as Modo does, so a colour beneath lands on the same part of its gradient, and its cusps are read in their own order as Modo's are (a cusp moved past another no longer reorders the colours). **RegionalHSV** gives a region the same colour in every engine.
- **The Weight Map Texture with Color on** shows the map's colours, as Modo does.
- **The Process texture's Bias and Gain** are followed in every engine, as Modo works them out: a grey made lighter or darker as a whole, a colour's weaker channels more than its strongest.
- **Wireframe** lines are as wide as Modo's in every engine, soften inward over their **Transition Width** as Modo's do, follow their **Bias** and **Gain**, and XPU2 no longer draws a line across each quad.
- **13 Enhance: Modo textures** that rendered black or wrong (Leather, Frog Skin, Scratches, Scruffed, Diamond Deck, Counter, Water Surf, Space...) now look as Modo draws them.
- **Solid procedural textures on a floor at height 0** are no longer grainy in MoonRay. A surface lying exactly on one of a pattern's whole planes flickered from side to side of it in MoonRay alone; XPU2 and MoonLightIPR drew it clean.

  ![A Plaid procedural on a floor: before (top), MoonRay grainy beside XPU2 and MoonLightIPR; now (bottom), all three alike](images/parameter-soak/procedural-grain.jpg)

## MoonShine graph editor

- **View > Show Support For** marks the nodes and inputs an engine does not draw (MoonLightIPR at first, or MoonRay or XPU2), with what it does instead under the pointer. The graph is the same for every engine.
- **Modo's procedurals as nodes**: each is created from the node list, shows a picture of what it makes, and lists Modo's own settings under Modo's names: switches as switches, seeds, octaves and counts as whole numbers, choices as menus.
- **Double-click an image node's picture** to choose its image file.

## MoonRay

- **8-bit textures are read by the sRGB curve**, as Modo reads them, in MoonRay and XPU2. MoonRay used a 2.2 power, which made the darkest tones of a JPEG or 8-bit PNG a little darker (9% at 60 of 255) and moved the colours of a gradient laid over one. A Source Override, on by default.
- **The Camera Background shows in MoonRay** (Render Settings > Camera Background, a colour or an image). MoonRay rendered it black where XPU2 and MoonLightIPR showed it. A Source Override, on by default.
- **Cookie filters and IES lights** no longer turn the lit area black in MoonRay's vector and XPU modes. A Source Override, on by default.
- **Thin glass shadows** work on Shader Tree materials too.
- **Texture Locator projections** (Planar, Cubic, Cylindrical, Spherical and Front) are worked out at each point in MoonRay and XPU2: no seam on a spherical or cylindrical one, and a curved projection is true on a coarse mesh. A Source Override, on by default.
- **Motion blur renders with fur**, and each frame of an animation has its own noise.

## XPU2 Rhea

- **Rhea's learning is off XPU2's render path.** While you drag, Rhea keeps its smooth vector view; when you let go, XPU2's picture fades in over it. Rhea used to learn from XPU2 between XPU2's passes, holding XPU2 up; it now learns once, when the frame ends or is stopped. It also stops reshaping its picture once XPU2's covers the view, and draws its own picture only while it is on screen. Drags are unchanged.

## XPU2

- **Pictures larger than 8 megapixels** (a 3000 × 3000 render) are rendered by XPU2 itself, up to Modo's 16384 a side. They went to MoonRay XPU.
- **Fur on a moving skin with motion blur** is rendered by XPU2; it went to MoonRay XPU.
- A **Region** render settles along the region's border in XPU2, where the tiles there kept sampling.

## MoonLightIPR

- A **Modo Mesh Light** lights at its full strength; it lit at a few percent.
- A **MoonRay Rect Light's Spread** narrows its light as in MoonRay.
- Follows a **MoonRay camera's** Inside Out, Zenith Mode, pixel aspect, clipping planes and a DomeMaster3D camera's stereo eye.
- Follows **each lobe switch of a MoonRay light** (Visible Diffuse, Glossy, Mirror Reflection and Transmission), and a mirror's reflection of a light follows its Visible Mirror Reflection.
- **Glass at Total bounces 0** is dark, as in MoonRay and XPU2.
- A converted **Shader Tree material inside a masked group** keeps its specular, where a can's label turned into a mirror.
- **Texture Manager**: each texture's realtime size (Default, Fit to preview, 2048, 4096, Full) past the scene's 1024 cap, and **On demand** sizes.
- **Specular Amount layers** are followed.
- A **USD Preview Surface in the specular workflow** reflects its Specular Color, as in MoonRay: white is a full mirror-like reflection, 4% the usual glossy look, colours in between tint the reflection.

## Materials, lights and the rest

- **A checker edge on to its planar projection** (a floor under a Z projection) is the two colours' average, as Modo draws it, in every engine.
- **Triplanar projection** now works on surfaces in MoonRay, XPU2 and MoonLightIPR: an image laid on from three sides, blended by the way the surface faces, with Blending Hardness, as Modo draws it.
- **Shader Tree to MoonShine** and **MoonShine to Shader Tree** no longer darken a material, and no longer stop on Modo's "Item Channel Value" dialog.
- **Assign MoonRay Material (M)** lists the scene's materials. A new one's group is named after its kind (DwaBaseMaterial, then DwaBaseMaterial (2)), its material dwa_material. A name already in use asks: Replace that material, on its polygons and meshes too, or Create the next number, or Cancel.
- The **Normal Map** node has a **Linear** switch, on by default: it reads its image as linear data whatever the image node says (normal maps left sRGB darkened surfaces).
- **Displacement Tessellation: Follow Modo** takes Modo's own displaced meshes; Uniform and Fixed dicing give MoonRay the plain mesh and its displacement.
- A light that is disabled or deleted from a **Light Link** renders without it, as in Modo, and is named in the render's notices, in all three engines.
- An object **linked to the environment** is lit by a MoonRay EnvLight that replaces Modo's environment, in MoonRay and XPU2 as in MoonLightIPR; it was left unlit.
- **Object ID** output keeps each pixel's closest sample, so its IDs match the Cryptomatte manifest.
- **Curves and hair from line meshes** render with Surface: Modo evaluated geometry.
- A material's **Smoothing Angle** change is picked up by the geometry cache.
- The **lens link** between a MoonRay camera and Modo's keeps the later of two edits.
- In the docked MoonShine graph, **Node Inputs** is now **Properties**, as in the full graph editor.

## Left for a later 0.6 point release

The checks found a few things still to do. They are listed here so nothing is hidden; each will come in a 0.6.x release.

- **Some Enhance: Modo texture settings are not followed yet**, in every engine: **Full 3D** (61 textures), **Regions** (30), **Mix** (Crumpled, DinoSkin, FrogSkin, Scratches, Rain), the Geometric textures' **Triangle** and **Repeat**, **X and Y Repeats** on the Panels textures and Windows, **Swap UV**, **Center**, the Rivets textures' **All In**, **Corners**, **Diagonals** and **Uprights**, the Counter textures' clock settings and **Draw Unlit**, the UV LEDs' animation settings, Tiler's and Wall's **Normalize**, and the colour variation of Modo's Checker, Dots and Grid. Each draws as with the setting at its default.
- **Two accepted differences** between the engines: very rough, strong highlights (MoonLightIPR is nearer Modo than MoonRay there), and an Ocean Plane's sun glint, which MoonLightIPR shows and MoonRay softens.
- **The wiring audit cannot yet follow a few routes by itself** (27 render settings that act only on a final render or a displaced mesh, and 67 MoonRay item attributes in its small test scene); these are checked by rendering instead.

Install the new kit and runtime together, and **Compile XPU2 Shaders once more**.
