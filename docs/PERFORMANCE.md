# How fast it is, and what stands between it and 60 pictures a second

A tally of what has been measured up to December 31, 2026, and of the places where time can still be won. The goal is a picture every 16.7 ms, 60 a second, while something is dragged.

**The computer:** an RTX 3090, a processor of 2013 with 12 threads (Core i7-4930K), 64 GB of memory, the scenes on a hard disk. Measured in Modo's window where nothing else is said. Every figure is measured, none estimated. A star (\*) marks a class of this kit's own, proposed as an extension of MoonRay.

## While you drag, in RT

| What is pulled | Scene and picture | Pictures a second | A step takes | Still to gain |
|---|---|---|---|---|
| A lamp, Rhea | Coffee maker, 800 x 1000 | 16 to 17 | 32 ms outside Modo | 4 times |
| The camera, Rhea, through a \*dwVintageCamera | Coffee maker, 800 x 1000 | 14 |  | 4 times |
| A lamp, MoonLightIPR | Coffee maker, 800 x 1000 | 13.6 | 57 ms | 4 times |
| The camera, MoonLightIPR | AC Cobra, 1920 x 1080 | 12 to 13 (2 before December 30) | 70 to 73 ms | 5 times |
| An object, MoonLightIPR | Coffee maker, 800 x 1000 | 11.2 | 61 ms | 5 times |
| The camera, Rhea | AC Cobra, 1920 x 1080 | 8.2 | 105 ms | 7 times |
| The HDRI turned, Rhea | AC Cobra, 1920 x 1080 | 7.4 |  | 8 times |
| Anything XPU2 draws itself (where Rhea steps aside) | 1920 x 1080 | 5 to 8 | 120 to 200 ms | 9 times |
| The camera, Rhea | Sponza, 827 x 827 | 5 to 6 | 131 ms | 11 times |
| A material's value, Rhea | AC Cobra | 4.3 |  | 14 times |
| A Render Boolean, Rhea | A model of 30 parts, 1920 x 1598 | 4 | 177 ms | 15 times |
| A large part pulled through Render Booleans, Rhea | The same | 2 | 261 ms | 30 times |

MoonRay itself (XPU, Vector, Scalar) follows no drag: it renders once you let go.

**Between the renderer and your eyes** there is more: the kit looks at Modo's scene every 30 ms in a drag, and a finished picture waits another 25 to 35 ms for Modo's window to paint it. On the AC Cobra a MoonLightIPR picture is seen 143 ms after the look that began it, though it takes 70 to 73 itself.

**The first picture of a drag** comes after 70 to 80 ms, outside Modo, and after 240 ms in the first drag of a session.

**The shorter the picture's sides, the more pictures:** the AC Cobra's camera takes Rhea 49 ms a step at 1080 x 608, outside Modo, and 105 at 1920 x 1080 in its window.

## After you let go, and after an edit

| What | Scene | Time to the picture |
|---|---|---|
| The last step's picture, after the release | Render Booleans, 1920 x 1598 | there at once |
| XPU2's own picture, after the release | the same | 2.3 s |
| All five passes of XPU2 after a drag | AC Cobra, 1080 x 608 | 8 s |
| A colour changed, Rhea | AC Cobra | 0.6 to 0.7 s |
| A layer switched, a node connected, a conversion to MoonShine | AC Cobra | 3.6 to 5 s in XPU2, 0.3 to 0.5 in MoonLightIPR |
| A value in the Compositor | AC Cobra, 1920 x 1080 | 0.2 s |
| Another picture size, RT | Lamborghini, 20 million triangles | 1.3 s (7.3 before December 31) |
| RT switched on after a Render | Lamborghini | 9 to 12 s |

## Opening a scene, to the first picture in RT

| Scene | Its files read lately | After a restart |
|---|---|---|
| Sponza, XPU2 RT | 6.7 s | 7.1 s (41 in 0.6.6) |
| Sponza, MoonLightIPR | 8.3 s | 8.7 s (17 in 0.6.6) |
| AC Cobra, XPU2 RT | 5.6 s | 9.2 s (16 in 0.6.6) |

The very first time a scene is opened, its textures are converted and its meshes prepared as well. Both are kept.

## Renders

| What | Scene | |
|---|---|---|
| XPU2, from pressing Render to the start of the rendering | Lamborghini, 3840 x 2160 | 20 s, 11 to 12 of them the kit's reading of the scene |
| XPU2, from there to the whole view, coarse | the same | 4 s |
| XPU2, the graphics card alone | Lamborghini, 1920 x 1080 | 0.8 million samples a second (0.5 before December 31) |
| MoonLightIPR at rest | AC Cobra, 1920 x 1080 | 41 ms a sample (88 before) |

## Where time can still be won in a drag

The middle column is what that part takes today, so that it is the most that could be won there.

| Where | What it takes today | What it would need |
|---|---|---|
| **Rhea: the light of each detail point** | 43 of the 105 ms of a step on the AC Cobra at 1920 x 1080: 440,000 points shaded anew though most show what they showed a step before | Points of the last picture used again where the same surface is still seen, moved to its new place. Render Booleans' drags have this since December 30, for a camera that stands still |
| **From the finished picture to your screen** | 25 to 35 ms: Modo's window paints when Modo gets to it | A picture window of the renderer's own, drawn from the graphics card without passing through Modo. The largest step for every engine, and the most work |
| **How often the kit looks at Modo** | every 30 ms in a drag, so that a step sets out 15 ms late on average | The same window reading the mouse itself |
| **Rhea: outlines, the light grid, handing the picture over** | about 50 ms at 1920 x 1598 for a model of 30 parts, on the processor | These steps on the graphics card |
| **XPU2: getting ready for a small change** | about 28 ms a step for a Render Boolean, 15 of them the plan of the whole scene | A plan brought up to date where something moved, not made anew |
| **MoonLightIPR: noise removal** | 25 to 29 of 73 ms on the AC Cobra: metallic flakes have it run twice | The flakes cleaned another way, or in the same run (10 to 14 ms) |
| **MoonLightIPR: bumps** | a bumped material's layers are worked out five times at each point; what that costs has not been measured | Only the layers the bump reads worked out again |
| **MoonLightIPR: the picture drawn through a \*dwVintageCamera** | 26 of 57 ms on the coffee maker, where the AC Cobra without one takes 2 | That part on the graphics card too, as the plain picture is since December 30 |
| **The first drag of a session** | 240 ms to its first picture, 130 of them memory set apart on the graphics card | That memory set apart when RT is switched on |
| **The first step of a drag that Render Booleans cut** | 1.5 s: the scene is read whole once | The new cut's place told to the renderer without a reading |
| **After a release in XPU2 RT** | up to 0.3 s: the renderer is told a second time, of the camera alone, and begins anew | The second message left out where nothing changed |

**Not in drags, but felt:**

| Where | What it takes today | What it would need |
|---|---|---|
| RT switched on after a Render | 9 to 12 s on the Lamborghini: the scene is loaded anew | The scene that is loaded kept, its settings changed |
| A layer switched, a node connected, a conversion to MoonShine in XPU2 | 3.6 to 5 s on the AC Cobra, and Rhea's light cache begins anew | The two scenes compared block by block, and the material alone sent |
| The halation of a \*dwVintageFilter | 310 of the film's 378 ms at 1840 x 1035 | One blur over the whole picture in place of one for each block |
| A light's picture read before anything else at opening | 1.9 s of a start of the Lamborghini | Read beside the rest |
| Hundreds of small files of prepared meshes | 14 ms each on a hard disk after a restart | One file for a scene |

## What this comes to

No single row brings 60 pictures a second. The two that count for every engine are the second and the third: a window of the renderer's own would save some 40 to 50 ms between your hand and the picture, whatever is drawn. After it, for Rhea it is points used again from the last picture, and for MoonLightIPR the noise removal and the drawing through a vintage lens.
