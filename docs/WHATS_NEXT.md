# What's next

## 0.6.4

- **XPU2's OpenQMC sampling removed:** the preference (Preferences > MoonRay Source Overrides > OpenQMC sampling) and its code are gone. Measured against converged references it made no difference to XPU2's noise, and it has been off by default since 0.6.3.4.1. MoonLightIPR keeps its own OpenQMC sampling. Choose **Compile XPU2 Shaders** once after updating.
- **Render Animation blurs as Render does:** its Include motion blur switch is gone. Each frame has motion blur where Motion Blur is on in Render Settings, or on the camera rendered through at that frame, so a Camera Sequence can cut between blurred and sharp cameras. The window shows the camera the frames are rendered through, with its motion blur and depth of field, each camera of a Camera Sequence with its frames.
- **Motion Blur in RT** (preview Options menu): realtime's own motion blur switch, on by default. On, RT blurs where the scene asks for it; off, RT shows no motion blur while you work, and renders and animations still blur as the scene and its camera ask.
- **Atmospherics**, a new group under MoonRay > Add MoonRay Item, for the sky's own effects: dwRainVolume moves there, beside two new items.
- **dwFogVolume:** fog or cloud of water droplets, by their size in micrometres and how far you see through it. Seen with the sun behind you, it shows a **glory**, coloured rings around your shadow on the fog; looking toward the sun, a **corona**, coloured rings about the sun; and a white fogbow. It picks or makes its sun when you create it, as dwRainVolume does.

  ![A glory (left): coloured rings about the point opposite the sun in a fog of 10 micrometre droplets; a corona (right): coloured rings about the sun seen through the same fog](images/rain-volume-glory-corona.png)

- **dwIceCloud:** a thin cloud of ice crystals that makes **halos** about the sun: the 22 degree halo, red on its inside with the sky darker within it, and, with compact crystals, the fainter 46 degree halo. Its crystals can be flat plates, compact prisms or long columns. Created, it stands between the camera and the sun, where its halos show.

  ![An ice cloud before the sun: the bright 22 degree halo, red on its inner edge, and the faint 46 degree halo around it](images/ice-cloud-halos.png)

- dwRainVolume's drops can also be as small as cloud droplets (Rain Rate 0), with the same glory and corona.
- Fit to Camera sizes dwFogVolume's and dwIceCloud's curtains too.

Rendered in MoonRay and XPU2.
