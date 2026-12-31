# What's next

## After 0.6.6

- **Scenes start quickly after a restart of the computer too:** the first picture used to wait while the disk looked for a scene's textures, meshes and compiled shaders piece by piece. Now the kit reads what the first picture needs while Modo opens the scene. With Sponza, whose textures take 2.5 GB, on a hard disk, XPU2 RT switched on a few seconds after the scene has opened shows its first picture in 7 seconds instead of 41, and MoonLightIPR in 9 instead of 17. It works for every scene you have rendered before, also saved under a new name, and is part of the *Scene cache* (Preferences).
- **Kept meshes take less than half the room on the disk:** XPU2 keeps a scene's subdivided and displaced meshes, so that the scene starts sooner the next time. They are packed now: the AC Cobra's take 313 MB instead of 806. After a restart of the computer its first picture comes in about 9 seconds instead of 16, with RT switched on a few seconds after the scene has opened. The meshes kept so far stay good, and are packed by themselves while the preview rests.
- **Fixed:** in 0.6.6 the sample count beside MoonLightIPR's picture could stay at the first sample (1 / 256 ps) while the picture went on rendering, most often in a Render after RT had been switched off. Switching *Region* or *Draft* off could then bring back that first, noisy picture too.
