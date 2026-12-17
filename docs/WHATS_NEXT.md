# What's next

## 0.6.4

- **XPU2's OpenQMC sampling removed:** the preference (Preferences > MoonRay Source Overrides > OpenQMC sampling) and its code are gone. Measured against converged references it made no difference to XPU2's noise, and it has been off by default since 0.6.3.4.1. MoonLightIPR keeps its own OpenQMC sampling. Choose **Compile XPU2 Shaders** once after updating.
- **MoonLightIPR follows drags about twice as smoothly:** with Follow drags on (Preview Preferences), a drag shows about 9 to 10 pictures a second where it showed about 5: each step is shaded as a material preview while the camera moves, its picture drawn by the session itself, and the next step packed while the one before renders.
- **XPU2 RT (Rhea) shows reflections for the view you are looking from:** glossy surfaces reflect the environment as seen from the camera's new place, not as the cache saw them from another angle, on by default. The frame at rest finishes with XPU2's own picture, and Rhea's status counts only what its cache knows.
- **Replicators stay light with Modo's light links:** a scene with light links no longer writes every replicator copy as a mesh of its own, so a replicator of thousands of copies stays in XPU2 (one scene went from 1.56 GB of geometry to 10.7 MB). Copies whose textures are projected in the object's own space stay instances too.
- **XPU2 takes as much geometry as the graphics card holds:** its vertex and triangle limit follows the card's memory (about 70 million each on a 24 GB card) instead of a fixed 16 million, and where a scene still goes over, the message says by how much.
- **Double Sided as in Modo, if you want it:** Render Settings > Global Switches > Double Sided Always is on by default, so every face is seen from both sides as before. Turn it off and each material's Double Sided decides, in MoonRay, XPU2 and MoonLightIPR, as in Modo's own render: a face turned away from the camera is drawn only where its material is Double Sided, and casts its shadow either way.
- **XPU2 takes scenes up to 100 km across:** a large ocean or ground plane no longer sends the preview to MoonRay XPU ("Transformed vertex bound"); the limit was 10 km.
- **Fog and ice clouds around the camera show in MoonLightIPR:** a camera standing inside a fog's box saw none of it.
- **The preview no longer stops with "Access is denied"** during an XPU2 RT drag: a settings file the session was reading at that moment is now waited for.
- **Switching scenes no longer stops the preview:** opening another scene with RT on could end MoonLightIPR a few seconds later ("MoonLightIPR exited (0x0000F291)"), and MoonRay's and XPU2's session could stop the same way.
- **MoonRay > Reset Preview Window:** puts the preview window's settings back to their defaults, after saving them to a backup file, for a window stuck in a state it cannot show.
- **Clear Caches (Keep Shaders) and Clear All Caches,** in System > Preferences > MoonRay > Caches: the first empties every cache the kit keeps, the compiled GPU programs kept; the second clears those too (XPU2 then needs Compile XPU2 Shaders again).
- **Bake Selected Mesh to Texture: Include rounded edges,** to bake the rounding of the mesh's edges into the picture as the render shows it, or leave it out.
- **Render Animation blurs as Render does:** its Include motion blur switch is gone. Each frame has motion blur where Motion Blur is on in Render Settings, or on the camera rendered through at that frame, so a Camera Sequence can cut between blurred and sharp cameras. The window shows the camera the frames are rendered through, with its motion blur and depth of field, each camera of a Camera Sequence with its frames.
- **Motion Blur in RT** (preview Options menu): realtime's own motion blur switch, on by default. On, RT blurs where the scene asks for it; off, RT shows no motion blur while you work, and renders and animations still blur as the scene and its camera ask.
- **Atmospherics**, a new group under MoonRay > Add MoonRay Item, for the sky's own effects: dwRainVolume moves there, beside three new items.
- **dwFogVolume:** fog or cloud of water droplets, by their size in micrometres and how far you see through it. Seen with the sun behind you, it shows a **glory**, coloured rings around your shadow on the fog; looking toward the sun, a **corona**, coloured rings about the sun; and a white fogbow. It picks or makes its sun when you create it, as dwRainVolume does.

  ![A glory (left): coloured rings about the point opposite the sun in a fog of 10 micrometre droplets; a corona (right): coloured rings about the sun seen through the same fog](images/rain-volume-glory-corona.png)

- **dwIceCloud:** a thin cloud of ice crystals that makes **halos** about the sun: the 22 degree halo, red on its inside with the sky darker within it, and, with compact crystals, the fainter 46 degree halo. Its crystals can be flat plates, compact prisms or long columns. Created, it stands between the camera and the sun, where its halos show.

  ![An ice cloud before the sun: the bright 22 degree halo, red on its inner edge, and the faint 46 degree halo around it](images/ice-cloud-halos.png)

- **dwIridescentCloud:** a cloud from an OpenVDB file (EmberGen, Houdini, Blender) whose water droplets grow from small at its edges to larger in its core, so that near the sun its edges show **iridescence**: pastel pinks and greens in bands that follow the cloud's edges, as in a cap cloud over a storm cloud. Its droplet sizes at the edge and the core, how deep the core is in metres, and how far you see through it are its own; made, it asks for its VDB file and its sun, stands toward the sun and is sized about a kilometre across. Colours show best in a thin cloud a few degrees beside a sun hidden behind another cloud.
- **Sundogs and arcs:** dwIceCloud's new Crystal Orientation lets its crystals settle as they fall, as real ones do: flat plates make **sundogs** either side of the sun, the **circumzenithal arc** (a vivid rainbow-coloured smile high above the sun) and the parhelic circle; long columns make the **upper tangent arc** (a gull wing on top of the 22 degree halo) and the supralateral arc. Plates and Columns gives both. Oriented Share sets how many settle, so the 22 degree halo can stay with them, and Wobble how far they tilt: little gives sharp sundogs. The arcs move with the sun's height, as in the sky.

  ![An ice cloud of plates and columns under a sun 15 degrees up: the 22 degree halo with a sundog either side on the white parhelic circle, the upper tangent arc's gull wing on top of the halo, the supralateral arc above, and the rainbow-coloured circumzenithal arc high over the sun](images/ice-cloud-sundogs-arcs.png)

- **Haze:** dwFogVolume's new Particles choice makes it a haze of dust, smoke, sea salt or sulfate instead of water, with particles from 0.02 to 5 micrometres. Its colour comes from the particles themselves: fine smoke reddens the sun and leaves the sky above it blue, for smoky and wildfire sunsets; dust gives a tan, pastel horizon and a wide glow about the sun; smoke and dust also absorb some light, so their haze is darker and browner than sea salt's.
- **Moonbows and lunar coronas:** the sun picker of every atmospheric item now reads Sun or Moon. Pick a dim directional light as the moon, and rain, fog, ice and iridescent clouds show their bows, coronas and halos by moonlight, as faint as that light.
- dwRainVolume's drops can also be as small as cloud droplets (Rain Rate 0), with the same glory and corona.
- Fit to Camera sizes dwFogVolume's and dwIceCloud's curtains too.

Rendered in MoonRay and XPU2, and dwIridescentCloud in MoonLightIPR too.
