# What's next

## After 0.6.5

- **Fixed:** the black squares, blotches and grain that 0.6.5 still left in the dark parts of some XPU2 renders, seen through a dwVintageCamera with haze or dust, above all with a high *Halt at Noise*. The lens's haze lays a faint glow over the whole picture, and XPU2 took dark places that had caught little but the glow for finished; the denoiser then kept the marks as if they were part of the scene. XPU2 now measures the noise of dark places as it does that of bright ones and stops when both are equally clean, so such a render takes longer: about a quarter longer in the scene this was found in. The graphics card and the processor, rendering together, now judge the picture by all of their samples. There is nothing to compile.
- **Fixed:** the OptiX denoiser left faint grain and squares on black things in pictures XPU2 or MoonRay took through a dwVintageCamera: the haze made the surface colours the denoiser goes by noisy, and it printed that noise into the picture. They are now cleaned first, where they are noisy (*Denoiser cleans its guides first* in Preferences, on by default). Fine textures stay as they were.
