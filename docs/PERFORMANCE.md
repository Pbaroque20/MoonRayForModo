# How fast it is, and what stands between it and 60 pictures a second

A tally of what has been measured up to December 31, 2026, and of the places where time can still be won. The goal is a picture every 16.7 ms, 60 a second, while something is dragged.

**The computer:** an RTX 3090, a processor of 2013 with 12 threads (Core i7-4930K), 64 GB of memory, the scenes on a hard disk. Measured in Modo's window where nothing else is said. Every figure is measured, none estimated. A star (\*) marks a class of this kit's own, proposed as an extension of MoonRay.

## While you drag, in RT

With *Move the picture with the camera* switched on (Preview Preferences; off by default) the preview moves the last picture along with the camera until the renderer has the next one, so in a camera drag you see more views than pictures: the last column.

| What is pulled | Scene and picture | Pictures a second | Views a second |
|---|---|---|---|
| The camera, MoonLightIPR, through a \*dwVintageCamera | Coffee maker, 800 x 1000 | 29 to 30 (13 before December 31) | 50 |
| A lamp, MoonLightIPR | Coffee maker, 800 x 1000 | 27 (13.6 before December 31) | |
| An object, MoonLightIPR | Coffee maker, 800 x 1000 | 27 (11 before December 31) | |
| The camera, MoonLightIPR | AC Cobra, 1920 x 1080 | 19 to 20 (2 before December 30) | 33 |
| A lamp, Rhea | Coffee maker, 800 x 1000 | 16 to 17 | |
| The camera, Rhea, through a \*dwVintageCamera | Coffee maker, 800 x 1000 | 14 | 41 |
| A Render Boolean, MoonLightIPR | A model of 14 parts, 1920 x 1598 | 13 (1.6 before December 31) | |
| The camera, Rhea | AC Cobra, 1920 x 1080 | 10 to 11, 8 to 9 in the first drag after opening (7 earlier on December 31) | 29 |
| The HDRI turned, Rhea | AC Cobra, 1920 x 1080 | 7.4 | |
| Anything XPU2 draws itself (where Rhea steps aside) | 1920 x 1080 | 5 to 8 | |
| The camera, Rhea | Sponza, 827 x 827 | 5 to 6 | not measured |
| A material's value, Rhea | AC Cobra | 4.3 | |
| A Render Boolean, Rhea | A model of 30 parts, 1920 x 1598 | 4 | |
| A large part pulled through Render Booleans, Rhea | The same | 2 | |

MoonRay itself (XPU, Vector, Scalar) follows no drag: it renders once you let go.

**Between the renderer and your eyes** there is more: the kit looks at Modo's scene every 30 ms in a drag, and a finished picture waits for Modo's window to paint it. On the AC Cobra a MoonLightIPR picture is seen 51 ms after the look that began it, where it was 126. With *Move the picture with the camera* on, the view itself is only 13 to 15 ms behind the camera.

**The first picture of a drag** comes after 70 to 80 ms.

**The shorter the picture's sides, the more pictures:** the AC Cobra's camera takes Rhea 49 ms a step at 1080 x 608, outside Modo, and 91 at 1920 x 1080 in its window.

## After you let go, and after an edit

| What | Scene | Time to the picture |
|---|---|---|
| The last step's picture, after the release | Render Booleans, 1920 x 1598 | there at once |
| XPU2's own picture, after the release | the same | 2.3 s |
| All five passes of XPU2 after a drag | AC Cobra, 1080 x 608 | 8 s |
| A colour changed, Rhea | AC Cobra | 0.6 to 0.7 s |
| A layer switched off, and on again | AC Cobra, 1920 x 1080 | 2.1 and 1.0 s in XPU2 (5.8 and 3.5 before December 31), 1.2 and 0.4 in MoonLightIPR |
| A noise put on its tyres, which have instances | the same | 3.7 s in XPU2, 2.3 in MoonLightIPR (over a minute before) |
| A value in the Compositor | AC Cobra, 1920 x 1080 | 0.2 s |
| Another picture size, RT | Lamborghini, 20 million triangles | 1.3 s (7.3 before December 31) |
| A light added | AC Cobra, 1920 x 1080 | 1.1 s in XPU2 (5.7 before), 0.6 in MoonLightIPR (1.8 before) |
| A cube added | the same | 1.0 s in XPU2 (5.7), 0.8 in MoonLightIPR (1.8) |
| A mesh of 120,000 triangles copied | the same | 3.3 s in XPU2 (7.7), 2.7 in MoonLightIPR (3.6), 1.5 of it Modo drawing its own views |
| A material of its own given to that cube | the same | 2.7 s in XPU2 (8.1), 2.2 in MoonLightIPR (7.9), 0.8 of it Modo's own command |
| A light deleted | the same | 0.7 s in XPU2 (5.7), 0.4 in MoonLightIPR (1.8) |
| RT switched on after a Render | Lamborghini, 3840 x 2160 | 2.1 s (9.2 before December 31) |
| Render pressed after edits in RT: how long Modo is held | Lamborghini, AC Cobra | 0.5 and 0.3 s (2.5 and 1.2 before December 31) |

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
| XPU2, the same after RT, nothing changed since the scene was saved | the same | 1.5 s until XPU2 has the scene (5.2 before December 31), 0.8 to make it ready |
| XPU2, from there to the whole view, coarse | the same | 4 s |
| XPU2, the graphics card alone | Lamborghini, 1920 x 1080 | 0.8 million samples a second (0.5 before December 31) |
| MoonLightIPR at rest | AC Cobra, 1920 x 1080 | 41 ms a sample (88 before) |

## Where time can still be won in a drag

The middle column is what that part takes today, so that it is the most that could be won there.

| Where | What it takes today | What it would need |
|---|---|---|
| **Rhea: the light of each detail point** | 48 of the 91 ms of a step on the AC Cobra at 1920 x 1080: 440,000 points shaded anew though most show what they showed a step before. The processor does its share meanwhile | Points of the last picture used again where the same surface is still seen, moved to its new place. Render Booleans' drags have this since December 30, for a camera that stands still |
| **From the finished picture to your screen** | up to 35 ms: Modo's window paints when Modo gets to it | A picture window of the renderer's own, drawn from the graphics card without passing through Modo. The largest step for every engine, and the most work |
| **How often the kit looks at Modo** | every 30 ms in a drag, so that a step sets out 15 ms late on average | The same window reading the mouse itself |
| **Rhea: outlines, the light grid, handing the picture over** | about 50 ms at 1920 x 1598 for a model of 30 parts, on the processor | These steps on the graphics card |
| **XPU2: getting ready for a small change** | about 28 ms a step for a Render Boolean, 15 of them the plan of the whole scene | A plan brought up to date where something moved, not made anew |
| **MoonLightIPR: noise removal** | 25 to 29 of the 53 ms that a picture at its full size takes on the AC Cobra: metallic flakes have it run twice. At half its size the whole picture takes 21 | The flakes cleaned another way, or in the same run (10 to 14 ms) |
| **MoonLightIPR: bumps** | a bumped material's layers are worked out five times at each point; what that costs has not been measured | Only the layers the bump reads worked out again |
| **The first step of a drag that Render Booleans cut** | 1.5 s: the scene is read whole once | The new cut's place told to the renderer without a reading |

**Not in drags, but felt:**

| Where | What it takes today | What it would need |
|---|---|---|
| A Mesh Light added, a \*dwOcean edited, anything added in a scene with curves, fur or particles | the scene is read whole, 1 s on the AC Cobra, 10 on the Lamborghini | Each kind read by itself as well |
| A heavy mesh copied | 1.5 s on the AC Cobra: Modo draws its own views of it first, and the preview's window waits with them | A picture window of the renderer's own |
| The halation of a \*dwVintageFilter | 310 of the film's 378 ms at 1840 x 1035 | One blur over the whole picture in place of one for each block |
| A light's picture read before anything else at opening | 1.9 s of a start of the Lamborghini | Read beside the rest |
| Hundreds of small files of prepared meshes | 14 ms each on a hard disk after a restart | One file for a scene |

## What this comes to

No single row brings 60 pictures a second. The two that count for every engine are the second and the third: a window of the renderer's own would save some 40 to 50 ms between your hand and the picture, whatever is drawn. After it, for Rhea it is points used again from the last picture, and for MoonLightIPR the noise removal and the drawing through a vintage lens.
