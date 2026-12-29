# What's next

## After 0.6.5.2

- **Fixed: black scenes, without their environment, where Octane or Cycles is installed too.** The kit could read the other renderer's settings in place of its own, and then did so in every new scene until Modo was restarted. It also made clouds solid and subdivided spheres flat-sided. These scenes render right again as soon as they are opened. If you changed a Render Setting while this happened and saved the scene, look through its Render Settings once: a few may have stayed at odd values, such as *Subdivision Level* at 1.
- **Fixed: pictures with an alpha channel look as they do in Modo.** An EXR environment with odd values in its alpha came out black. Where the alpha hides nothing, the environment is now used at its full size, so the background is sharper too. On materials, see-through parts of EXR textures were too bright, those of PNG and TGA ones too dark, and leaves and decals had a dark rim. MoonLightIPR left the alpha of EXR textures out, and took the colour of an *Image* node that was set to one channel or to the alpha.
