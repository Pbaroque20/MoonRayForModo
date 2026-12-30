# What's next

## After 0.6.5.3

- **Move, rotate and scale in the preview:** with *RT* or *Draft* on, Modo's transform tools show their handles in the picture too. Your own hotkeys work there, and so do the ones for the action centers and the drop tool. Drag a handle, hold *Ctrl* to go in steps, press *Esc* to put it back. Each drag is one Undo, as in Modo. *Options > Transform Handles in RT and Draft* turns them off.

  ![The Move tool's handles on a coffee maker in the preview, and those of all four tools](images/transform-handles.jpg)
  <p align="right"><i>Moving a coffee maker in XPU2 RT, and the handles of Move, Rotate, Scale and Transform. Coffee maker by cekuhnen, CC BY.</i></p>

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

- **Smoother drags in XPU2 RT:** cameras, lights and objects follow your hand much more closely. The lamp of a coffee maker scene shows 16 pictures a second while you move it, where it was 3, and the camera of a heavy car scene 8 at 1920 × 1080, where it was 5. Drags start sooner as well: the first picture comes in about half the time, also while the picture is still refining. And when you let go, the picture stays sharp, where parts of it used to blur for a moment.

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

- **What you hide in Modo stays out of the picture:** objects, copies, lights and polygons hidden with *H* or *Render Hide Selected* are left out of the preview and of renders in every engine, as in Modo's own renderer. Undo and Redo are followed too. Modo shows everything hidden with *H* again when it opens a scene. Only polygons hidden with *Render Hide Selected* are saved as hidden, so a scene that has some now renders without them.
- **Big scenes start sooner:** the kit works out the smoothed normals of heavy meshes itself, on every core of the processor. Modo hands them over one after another.

- **Reset Render Settings:** a button at the top of the Render item's MoonRay tab puts every setting there back to its default, as in a new scene, along with any keys and channel links on them. The Render Camera, light links, light path expressions and texture sizes stay as they are. One Undo brings the old settings back. It also cures a scene that kept odd values from a kit before 0.6.5.3 used beside Octane or Cycles.

  ![The top of the MoonRay tab, with the Reset Render Settings button above the Camera and XPU Sampling groups](images/reset-render-settings.png)
  <p align="right"><i>The button is greyed while there is nothing to reset.</i></p>

- **Select lights in the picture:** with *Camera Navigation in RT and Draft* on, in the preview window's *Options*, click a light you see in the picture to select it, as you do with objects. For lights the camera doesn't see, right-click a spot and choose *Select Light Here*: it finds the light whose highlight is there, or the one that lights that spot the most.

  ![A coffee maker in the preview, its lamp selected on the left, the machine on the right](images/select-lights.jpg)
  <p align="right"><i>Selected with a click: the lamp, and the machine. Coffee maker by cekuhnen, CC BY.</i></p>

- **Select from Diagnostics:** the objects, lights and volumes listed under *Scene* light up under the pointer, and a click selects them in Modo. *Shift* adds to the selection, *Ctrl* takes away. Objects and lights also show their orange outline in the picture.

  ![The scene's objects and lights in the Diagnostics, one of them lit under the pointer](images/select-from-diagnostics.png)
  <p align="right"><i>The object under the pointer lights up; a click selects it in Modo.</i></p>

- **Finer images in Diagnostics:** the noise and sample images have a dot for every 4 × 4 pixels, where it was 8 × 8. The light images of *Measure Light* are twice as fine with XPU2 and one and a half times with MoonRay, so that button takes a few seconds longer. The noise and sample images now appear as soon as a render ends; for a picture of 1920 × 1080 they used to take a second more.

  ![A part of a coffee maker's noise image, coarse on the left and finer on the right](images/diagnostics-finer.png)
  <p align="right"><i>A part of a noise image, before (left) and now.</i></p>

- **One look for every window:** the windows opened from the MoonRay menu, their questions and progress bars, and the preview's *Options* and right-click menus now look like the MoonShine and Compositor editors. Long windows are sorted under headings, and the main button is the orange one.

  ![The Render Animation window in 0.6.5.3 and now](images/dialogs-look.png)
  <p align="right"><i>Render Animation, before and after.</i></p>

- **The kit's own MoonRay items keep their asterisk:** \*dwOcean, \*dwVintageCamera and the others that are proposed candidates for extending MoonRay, not DreamWorks' own classes, have it in their tabs, tooltips and notices too, as in the menu.

- **Fixed:** a mesh that holds nothing but curves stopped a scene set to *As modeled* from rendering at all. This came with 0.6.4.2.
- **Fixed:** XPU2 renders materials with a *ProjectTriplanarMap*, a *ProjectTriplanarNormalMap* or a *ProjectCameraMap*. It used to leave the whole scene to MoonRay XPU. Your graphs stay as they are.

- **Fixed:** nodes set to *use reference space* work, in MoonRay and in XPU2. Projections, noises, gradients, ramps and UV transforms then follow the mesh's own shape, so a pattern stays in place on a mesh that a deformer bends. These surfaces used to come out pink or black, and XPU2 left the scene to MoonRay XPU.

  ![A bent column with a checker pattern: on the left the pattern cuts through it, on the right it bends with it](images/reference-space.png)
  <p align="right"><i>A pattern projected on a bent column, without and with "use reference space".</i></p>

- **Fixed:** a render goes on when you maximize the preview's viewport and when you put it back. Modo makes the viewport anew each time, and the kit used to start over with an empty preview.
- **Fixed:** clicking an object in the preview answers at once in heavy scenes. The first click near a mesh of millions of polygons could take many seconds, and such a mesh got no orange outline.
- **Fixed:** a light you move under XPU2 RT shows in the picture while you move it, not only once you let go.
- **Fixed:** a light that the camera sees in front of an object vanished from XPU2 RT while something was dragged.
- **Fixed:** what you see through glass came out black or in blocks while something was dragged in XPU2 RT.
- **Fixed:** a mesh whose material has a *Dielectric Priority* lost the smoothing angle set in its material.
- **Fixed:** the *Geometry* section of the Diagnostics said "Faces rendered: 0" after a render by MoonRay.
- **Fixed:** the *MoonLightIPR Texture Manager* listed the color management's configuration file as one of the scene's textures.
- **Fixed:** the graph editor marks *OpenVdbMap* as a node that XPU2 leaves to MoonRay XPU.
- **Fixed:** the question that *Clear Caches* asks was cut off at the right.
- **Fixed:** MoonLightIPR shows lights in the picture when *Lights Seen by the Camera* is on in the render settings, as MoonRay and XPU2 do.
