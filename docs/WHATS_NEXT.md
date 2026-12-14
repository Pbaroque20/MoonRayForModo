# What's next

## 0.6.3.3

- **dwOcean presets:** a Preset popup at the top of the Ocean settings starts a sea from Calm, Light Breeze, Open Sea, Rough Sea, Storm, Long Swell, Lake or Tropical Lagoon: the wind, waves, swell, foam, colours and roughness set at once, ready to change. Ctrl+Z undoes it.
- **Sharp Render Boolean cuts:** where a Sphere, Cube, Cylinder or Cone Render Boolean cuts a mesh open, the cut face now follows the mesh exactly: thin walls, ribs, steps and corners stay sharp instead of looking rounded, like a subdivided surface. Where cut parts overlap (a cable modelled through its seal), the smaller part's cut face fills the overlap, with no flicker between the two; **Reverse Mesh Priority** on the Render Boolean gives it to the larger.

  ![The same section cut before (left: ribs and steps rounded off) and now (right: sharp)](images/render-booleans-exact-cut.png)

- **Rounded Edge Width in your units:** the width shows in millimetres, centimetres, metres, inches, microns or feet, chosen per object with Width Unit. Type a number in Modo's Default Unit, or a number with its own unit (5 mm, 0.2 in): Width Unit turns to the unit you typed in.
- **Faster updates with Render Booleans and rounded edges:** hiding, showing or editing parts no longer works out every cut and every rounded edge again; only what changed is. Moving a Render Boolean, or a part it cuts, now recuts only what moved, in a fraction of a second on complex CAD parts where it took seconds, and XPU2 takes the move as a change to the scene instead of loading it all again. Dragging one updates the preview when you let go, in every engine, Follow drags or not.
- **Preview fits its window:** Preview Preferences > Realtime preview resolution > Fit to window (the default where none was chosen) renders the realtime preview as large as the preview window shows it, never larger than the render, and again when the window is made larger or smaller: a 5K scene no longer needs its preview size tuned by hand.
- **Convert the selection to MoonShine:** right-click a material or a material group in the Shader Tree > Convert to MoonShine Network, or MoonRay > Shader Tree -> MoonShine (Selected): only the materials selected, or every material in a selected group, are converted; the rest of the Shader Tree stays as it is, and the material's properties show the result at once.
- **Fixes:** Select Mesh Here picks the right part through an orthographic camera (it took the ground) and through Render Booleans' cuts; a Render Boolean dragged with realtime on no longer stops the preview ("Render unavailable"); material names with accented letters (Glänzend) no longer stop Evaluated geometry from being read.

## 0.6.4

- **Atmospherics**, a new group under MoonRay > Add MoonRay Item, for the sky's own effects: dwRainVolume moves there, beside two new items.
- **dwFogVolume:** fog or cloud of water droplets, by their size in micrometres and how far you see through it. Seen with the sun behind you, it shows a **glory**, coloured rings around your shadow on the fog; looking toward the sun, a **corona**, coloured rings about the sun; and a white fogbow. It picks or makes its sun when you create it, as dwRainVolume does.

  ![A glory (left): coloured rings about the point opposite the sun in a fog of 10 micrometre droplets; a corona (right): coloured rings about the sun seen through the same fog](images/rain-volume-glory-corona.png)

- **dwIceCloud:** a thin cloud of ice crystals that makes **halos** about the sun: the 22 degree halo, red on its inside with the sky darker within it, and, with compact crystals, the fainter 46 degree halo. Its crystals can be flat plates, compact prisms or long columns. Created, it stands between the camera and the sun, where its halos show.

  ![An ice cloud before the sun: the bright 22 degree halo, red on its inner edge, and the faint 46 degree halo around it](images/ice-cloud-halos.png)

- dwRainVolume's drops can also be as small as cloud droplets (Rain Rate 0), with the same glory and corona.

Rendered in MoonRay and XPU2.
