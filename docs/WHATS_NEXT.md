# What's next

## 0.6.3.2, a pre-production hotfix

In the works on the MoonLightIPR branch, not released yet: the current version is [0.6.3.1](../README.md).

- **Rounded Edge Overhaul:** an object's rounded edges are now drawn in its shading, in every engine, for CAD models above all: each edge catches the light as a fillet does and a corner as a ball, lights past the edge reach it and its reflections wrap around it, while the mesh, its textures and its outline stay as modelled. Gone are the dark bands along rounded edges (in MoonRay's graphics card mode, XPU, along every one), and the notches and streaks at the tight corners of n-gons, where the rounding is wider than their little edges. MoonRay renders rounded edges in XPU mode as on the processor.
- **Transfer Modo Rounded Edges Values to MoonRay Meshes** (MoonRay menu): Modo's Rounded Edge Width, Angle and Same Surface Only, set on materials, written to the MoonRay tab of every mesh they are on, or taken off the MoonRay tab again; for the selected meshes or all of them. A mesh whose materials round differently takes the widest. Modo's materials are left as they are, and Ctrl+Z undoes it.
- **Highlights Only** (Rounded Edges on an object's MoonRay tab): the rounded edges show in the highlights only. Each edge catches the light in its reflections as a fillet does, while its diffuse shading keeps the face's own normal, so the edges never darken toward a face in shadow; for CAD models in studio light. Off, an edge shades as a fillet in light and shade alike.
- **XPU2's final renders always start with the full scene:** the switch Coarse first picture in renders (Preferences > MoonRay > XPU2) is gone. Realtime keeps its quick first picture.
- **Rounded edges come from the MoonRay tab alone:** an object's edges round only where its MoonRay tab's Rounded Edge Width is set. Modo's own Rounded Edge Width on materials is no longer read, so scenes whose materials carry it (often imported ones) no longer round edges, or prepare rounding where meshes meet, that nobody asked for.
- **Car windows and other glass modelled as two surfaces render as glass again**, where they showed as mirrors. The switch **Open sheets refract alike from both sides** (Preferences > MoonRay), new in 0.6.3, is now off by default, for everyone, whatever 0.6.3 had stored: turn it on only for glass made of a single sheet, such as a pane, a leaf or an insect's wing. For one object alone, tick Thin Geometry on its material (MoonShine - Modo Controls) and leave the switch off.
- **XPU2 keeps scenes with many rounded edges where meshes meet**, where it ran out of memory, shrank the scene's textures four times over and left the scene to MoonRay XPU.
- **Rounded edges where meshes meet are prepared far faster, and render faster:** only where two meshes' surfaces really touch, where every pair whose bounds overlapped was prepared over the whole overlap, all of it at once on every processor thread. The Hyundai N Vision 74 scene's preparation went from 7.7 GB to 1.4 GB, about 30 seconds the first time and 2 seconds after. The old preparations in the cache folder's Booleans folder are no longer used and can be deleted.

Install the new kit and runtime together, then **Compile XPU2 Shaders** once more (MoonRay > XPU2): XPU2's graphics card programs changed with the rounded edges.

## 0.6.4

- **Atmospherics**, a new group under MoonRay > Add MoonRay Item, for the sky's own effects: dwRainVolume moves there, beside two new items.
- **dwFogVolume:** fog or cloud of water droplets, by their size in micrometres and how far you see through it. Seen with the sun behind you, it shows a **glory**, coloured rings around your shadow on the fog; looking toward the sun, a **corona**, coloured rings about the sun; and a white fogbow. It picks or makes its sun when you create it, as dwRainVolume does.

  ![A glory (left): coloured rings about the point opposite the sun in a fog of 10 micrometre droplets; a corona (right): coloured rings about the sun seen through the same fog](images/rain-volume-glory-corona.png)

- **dwIceCloud:** a thin cloud of ice crystals that makes **halos** about the sun: the 22 degree halo, red on its inside with the sky darker within it, and, with compact crystals, the fainter 46 degree halo. Its crystals can be flat plates, compact prisms or long columns. Created, it stands between the camera and the sun, where its halos show.

  ![An ice cloud before the sun: the bright 22 degree halo, red on its inner edge, and the faint 46 degree halo around it](images/ice-cloud-halos.png)

- dwRainVolume's drops can also be as small as cloud droplets (Rain Rate 0), with the same glory and corona.

Rendered in MoonRay and XPU2.
