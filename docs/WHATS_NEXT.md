# What's next

## 0.6.3.4.1

- **Rhea always ends on XPU2's picture:** a tester saw Rhea's first look (Radiance projection, just after switching from XPU2 RT) stay on screen while XPU2's frame finished underneath, until the camera moved. The frame now always ends on XPU2's finished picture, and if Rhea had to step in, the Render Log says why (Report a Problem sends it with the report).
- **Rhea's status tells what it really knows:** "of the view known" counts only what Rhea has learned. Starting cold it said "100% of the view known" from the first second; it now starts at 0% and rises as XPU2 teaches it.
- **The environment never silently lost:** a tester's MoonRay and MoonLightIPR renders went on without their environment light, with no error, after a larger scene had been opened, until Modo was restarted. The renderers kept loaded between previews now start fresh when another scene is rendered, and an environment's picture that cannot be read is made again (or the scene is lit by its average colour); each time, the Render Log says so (Report a Problem sends it).
- **Why an environment is missing, said:** where a scene has an environment and none reaches the renderers, the Render Log says why for each (not render-visible, replaced by a MoonRay environment light, no layer drawn). A MoonRay environment light set to replace Modo's environment no longer leaves the scene with none when its picture is missing: Modo's environment is kept, and the Render Log says so.
- **Modo Dome Lights render:** a Modo Dome Light lights the scene in every engine, beside the environment as in Modo, by its colour and strength, and by its picture where it has one (an Image Map of Light Color on it, laid Spherical). It was skipped ("Skipped unsupported light").
- **Correction: OpenQMC in XPU2:** earlier notes said XPU2's OpenQMC sampling leaves less noise at the same samples. Measured against a converged reference, it makes no measurable difference, with light straight from an environment or bounced about a sunlit room. XPU2 already draws the samples that make most of the noise (the pixel position, the lens, the shutter time and the first hit's light and bounce directions) from its own evenly spread, Owen-scrambled Sobol sequence. OpenQMC, an Owen-scrambled Sobol sequence too, replaces only the plain random numbers XPU2 draws for the light and bounce directions after the first bounce, one pair a bounce, unlinked to the bounces before it, so whole paths come out no more evenly spread than random ones. Drawing the first two bounces together from one OpenQMC point (a test) changed nothing either. MoonRay XPU never used OpenQMC, and has no such gap: MoonRay spreads the pixel position (PMJ02), the lens and the light and bounce directions of the first three bounces (progressive Poisson-disk tables) evenly, and draws at random only past them, so OpenQMC would not be expected to lower its noise either. The speed-up of 0.6.3.1 comes from Generation Samples 8, which looks nearly the same as 16 in about half the time. Pictures and render times are unchanged. MoonLightIPR's OpenQMC sampling, which draws all of its samples, is unaffected.

  ![XPU2's sunlit room at 16 samples a pixel: OpenQMC off, OpenQMC on and both bounces drawn jointly leave the same noise (100%, 100% and 99% of the error off), beside a 2304-sample reference](images/xpu2-openqmc-room-comparison.png)
  <p align="right"><i>XPU2, a sunlit room at 16 samples a pixel: OpenQMC off, on, both bounces drawn jointly (a test), and the 2304-sample reference</i></p>

  ![XPU2's HDR-lit stage at 16 samples a pixel: OpenQMC off and on leave the same noise (100% and 102% of the error off), beside a 2304-sample reference](images/xpu2-openqmc-stage-comparison.png)
  <p align="right"><i>XPU2, an HDR-lit stage at 16 samples a pixel: OpenQMC off, on, and the 2304-sample reference</i></p>

## 0.6.4

- **Atmospherics**, a new group under MoonRay > Add MoonRay Item, for the sky's own effects: dwRainVolume moves there, beside two new items.
- **dwFogVolume:** fog or cloud of water droplets, by their size in micrometres and how far you see through it. Seen with the sun behind you, it shows a **glory**, coloured rings around your shadow on the fog; looking toward the sun, a **corona**, coloured rings about the sun; and a white fogbow. It picks or makes its sun when you create it, as dwRainVolume does.

  ![A glory (left): coloured rings about the point opposite the sun in a fog of 10 micrometre droplets; a corona (right): coloured rings about the sun seen through the same fog](images/rain-volume-glory-corona.png)

- **dwIceCloud:** a thin cloud of ice crystals that makes **halos** about the sun: the 22 degree halo, red on its inside with the sky darker within it, and, with compact crystals, the fainter 46 degree halo. Its crystals can be flat plates, compact prisms or long columns. Created, it stands between the camera and the sun, where its halos show.

  ![An ice cloud before the sun: the bright 22 degree halo, red on its inner edge, and the faint 46 degree halo around it](images/ice-cloud-halos.png)

- dwRainVolume's drops can also be as small as cloud droplets (Rain Rate 0), with the same glory and corona.
- Fit to Camera sizes dwFogVolume's and dwIceCloud's curtains too.

Rendered in MoonRay and XPU2.
