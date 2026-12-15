# What's next

## 0.6.3.4

- **The rainbow in the right place in every engine:** with the camera turned away from the scene's axes, XPU2 and MoonRay's final renders drew a Rain Volume's curtain, and its rainbow, off to one side (as far as the camera was turned), and a feathered curtain faded in the wrong place. All three engines now draw it where MoonLightIPR does.
- **Fit to Camera**, under dwRainVolume's curtain size: one click sizes the curtain to fill the render camera's frame and centres it in the view, keeping its distance, depth and facing. The bows stay where they are in the sky; the curtain now shows them across the whole frame, with Feather fading out at its edges.
- **Mesh Lights of any size:** a Modo Mesh Light whose Prototype had more than 200,000 polygons gave no light at all. It now lights however many polygons it has, and its shape goes to MoonRay and XPU2 as compactly as any mesh. Past 500,000 polygons, the preview's status bar names the mesh light, since a shape that heavy slows the preview down.
- **MoonRay Mesh Lights shine from their Prototype:** a Modo Mesh Light made a MoonRay MeshLight with no mesh named as its Geometry gave no light at all, in any engine. It now shines from its Modo Prototype, by its MoonRay Intensity and Color.
- **Shown again, rendered again:** meshes hidden with their group (H) and then shown again stayed out of the preview, in every engine, until a mesh's Render setting was switched. They now come back as soon as they are shown.
- **Camera drags keep up in XPU2 RT on heavy scenes:** dragging the render camera in a scene of a million polygons no longer stalls Modo as the drag begins, and the preview now follows the drag with five to ten pictures a second, where it had shown nothing until the mouse was let go. Moving the camera item itself (with the Move tool, or a rig that carries it) is now as quick as navigating a viewport that looks through it. Letting go no longer holds Modo for seconds before the next drag can begin (8 seconds on a scene with a heavy Mesh Light), so you can go straight from orbiting to panning.
- **MoonLightIPR refines after a drag again:** with Follow drags on, letting go sometimes left the picture at its first samples (or refined it only after starting over); it now refines to the end every time.
- **Hold at first samples** (Preview Preferences, MoonLightIPR, off by default): realtime shows each change at its first samples and holds the picture there; Alt-click the picture to refine it.
- **MoonLightIPR shows Mesh Lights of any size:** a Mesh Light past 50,000 triangles gave no light in MoonLightIPR; it now lights however many it has, as in the other engines. A heavy Mesh Light's shape is also read and measured many times faster, in every engine.
- **Report a Problem**, in the MoonRay menu, the preview's menu and its Render Log window, and as a Report... button beside Notices when a render fails: it gathers why the render failed, your setup and the end of the Render Log and the Terminal into a report you can read and change, then opens a new issue on the project's GitHub page in your browser, filled in, for you to send from your own account. Your user name, computer name and home folder are taken out of it.
- **DwaBaseMaterial starts at Roughness 0.5** again, MoonRay's own default; Refractive and the other materials still start smooth, at 0.
- **XPU2 takes a Volume Quality of 0** as MoonRay does (its coarsest steps), where the scene was handed to MoonRay XPU ("Invalid volume quality").
- **XPU2's shaders kept apart:** XPU2 keeps its compiled shaders in a cache of its own, so other programs that use the graphics card no longer push them out ("OptiX's shader cache no longer holds XPU2's GPU programs", and an hour's compile again). Compile XPU2 Shaders once after updating.

## 0.6.4

- **Atmospherics**, a new group under MoonRay > Add MoonRay Item, for the sky's own effects: dwRainVolume moves there, beside two new items.
- **dwFogVolume:** fog or cloud of water droplets, by their size in micrometres and how far you see through it. Seen with the sun behind you, it shows a **glory**, coloured rings around your shadow on the fog; looking toward the sun, a **corona**, coloured rings about the sun; and a white fogbow. It picks or makes its sun when you create it, as dwRainVolume does.

  ![A glory (left): coloured rings about the point opposite the sun in a fog of 10 micrometre droplets; a corona (right): coloured rings about the sun seen through the same fog](images/rain-volume-glory-corona.png)

- **dwIceCloud:** a thin cloud of ice crystals that makes **halos** about the sun: the 22 degree halo, red on its inside with the sky darker within it, and, with compact crystals, the fainter 46 degree halo. Its crystals can be flat plates, compact prisms or long columns. Created, it stands between the camera and the sun, where its halos show.

  ![An ice cloud before the sun: the bright 22 degree halo, red on its inner edge, and the faint 46 degree halo around it](images/ice-cloud-halos.png)

- dwRainVolume's drops can also be as small as cloud droplets (Rain Rate 0), with the same glory and corona.
- Fit to Camera sizes dwFogVolume's and dwIceCloud's curtains too.

Rendered in MoonRay and XPU2.
