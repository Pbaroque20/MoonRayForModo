# How fast it is, and what stands between it and 60 pictures a second

A tally of what has been measured up to January 1, 2027, and of the places where time can still be won. The goal is a picture every 16.7 ms, 60 a second, while something is dragged.

**The computer:** an RTX 3090, a processor of 2013 with 12 threads (Core i7-4930K), 64 GB of memory, the scenes on a hard disk. Measured in Modo's window where nothing else is said. Every figure is measured, none estimated. A star (\*) marks a class of this kit's own, proposed as an extension of MoonRay.

## While you drag, in RT

| What is pulled | Scene and picture | Pictures a second |
|---|---|---|
| The camera, MoonLightIPR, through a \*dwVintageCamera | Coffee maker, 800 x 1000 | 29 to 30 (13 before December 31) |
| A lamp, MoonLightIPR | Coffee maker, 800 x 1000 | 27 (13.6 before December 31) |
| An object, MoonLightIPR | Coffee maker, 800 x 1000 | 27 (11 before December 31) |
| The camera, MoonLightIPR | AC Cobra, 1920 x 1080 | 35, 31 in the first drag after opening (2 before December 30) |
| The time, along Modo's timeline | A small scene whose camera, box and lamp move, 800 x 500 | 30 in XPU2's RT, 21 to 28 in MoonLightIPR (none before the release, up to December 31) |
| A lamp, Rhea | Coffee maker, 800 x 1000 | 16 to 17 |
| The camera, Rhea, through a \*dwVintageCamera | Coffee maker, 800 x 1000 | 14 |
| A Render Boolean, MoonLightIPR | A model of 14 parts, 1920 x 1598 | 13 (1.6 before December 31) |
| The camera, Rhea | AC Cobra, 1920 x 1080 | 15, 13 in the first drag after opening (7 earlier on December 31) |
| An object, Rhea | AC Cobra, one of its wipers, 1920 x 1080 | 13 to 15 (10 before January 1) |
| The camera, Rhea, once an object has been pulled | the same | 10 to 11 (5 before January 1) |
| A joint of a character, Rhea | A dragon of a million triangles | 25 to 28 by its shoulder, 16 to 23 by its head seen from near, pulled in the preview or in Modo's own view (none before the release, up to December 31) |
| A joint of a character, MoonLightIPR | the same dragon | 16 to 23 by its head seen from near, with fur on it 5 to 7 (none before the release, up to December 31) |
| The HDRI turned, Rhea | AC Cobra, 1920 x 1080 | 7.4 |
| Anything XPU2 draws itself (where Rhea steps aside) | 1920 x 1080 | 5 to 8 |
| The camera, Rhea | Sponza, 827 x 827 | 5 to 6 |
| A material's value, Rhea | AC Cobra | 4.3 |
| A Render Boolean, Rhea | A model of 30 parts, 1920 x 1598 | 4 to 6 |
| A large part pulled through Render Booleans, Rhea | The same | 2 |

MoonRay itself (XPU, Vector, Scalar) follows no drag: it renders once you let go.

**Between the renderer and your eyes** there was more, up to December 31: the kit looked at Modo's scene every 30 ms in a drag, and a finished picture waited up to 35 ms for Modo's window to paint it. Now the kit looks once for each picture, as late as it can, and the picture goes straight to the screen, without waiting for Modo.

**Modo's own view** keeps drawing meanwhile: 37 to 44 pictures a second beside Rhea on the AC Cobra, 28 while you bend the dragon in it.

**A joint turned by hand in Modo's own 3D view** is slow by itself: Modo redraws the dragon's whole skin at each step, 0.4 to 0.8 seconds depending on the view's shading, with RT on or off. Since January 1 the kit switches Modo's own *Defer Meshop Evaluation* on for a pull where Modo needs more than 0.15 seconds for a step, so that its view moves the joints alone and redraws the skin once you let go (*Use deferred meshops during joint transforms*, on MoonRay's page in Modo's Preferences). The preview shows the character bending meanwhile:

| The dragon's shoulder turned by hand in Modo's view | Modo's view, RT on | RT off | The preview |
|---|---|---|---|
| As Modo comes | 2 pictures a second | 2 | once you let go |
| With deferred meshops | 28 | 35 to 46 | 25 to 26 poses a second |

The head of the same dragon, seen from near in the preview docked in Modo's window, is the heaviest case measured: a step of Modo's takes 47 ms beside RT (64 to 70 earlier on January 1) and 31 with RT off, and the preview has 16 to 17 poses a second (11 to 12), 20 to 23 by its own handles (12 to 18).

Modo is at the mouse's place 45 ms after your hand there, where it was 150 behind: it is given the newest place alone, not each one on the way. Once you let go, the picture at rest is begun after a quarter of a second to a second.

After a joint is turned by *Undo* or a typed value, the new pose is in the preview after 0.15 to 0.4 seconds (before: about 0.6 in XPU2's RT, 1.7 in MoonLightIPR). After a pull by hand it takes as long, from the moment Modo has finished its own last step.

**The first picture of a drag** of the camera or a lamp comes after 70 to 80 ms. Of an object pulled, one of the AC Cobra's wipers at 1920 x 1080, it comes 90 to 145 ms after you begin to move in XPU2's RT with Rhea, whether you press long before you move or not (290 to 330 before January 1, and 520 for the first pull after opening a scene), 60 to 70 in MoonLightIPR. In the Lamborghini at 3840 x 2160: 165 to 172 ms (400 before), but 1.1 to 1.5 s while RT is still at its first picture. Of a Render Boolean on the model of 30 parts: after about 0.4 s (0.6 to 0.9 before). Most of what XPU2 needs for a pull is ready before you press.

**The shorter the picture's sides, the more pictures:** the AC Cobra's camera takes Rhea 49 ms a step at 1080 x 608, outside Modo, and 91 at 1920 x 1080 in its window.

**With no preview open** the kit costs Modo little since January 1: a step of 400 items moved at once takes Modo 74 ms, 70 with nothing of the kit listening. It was 96, as Modo told the kit of every change, also of those it has no use for (measured without Modo's window).

## After you let go, and after an edit

| What | Scene | Time to the picture |
|---|---|---|
| The last step's picture, after the release | Render Booleans, 1920 x 1598 | there at once |
| XPU2's own picture, after the release | the same | 2.3 s |
| All five passes of XPU2 after a drag | AC Cobra, 1080 x 608 | 8 s |
| XPU2 done with what a pulled object changed | AC Cobra, one of its wipers, 1920 x 1080 | 4 s, and with the rest, where the picture was not done as the drag began, after 10 (everything anew before January 1, 15.5 s outside Modo) |
| A colour changed, Rhea | AC Cobra | 0.6 to 0.7 s |
| A layer switched off, and on again | AC Cobra, 1920 x 1080 | 2.1 and 1.0 s in XPU2 (5.8 and 3.5 before December 31), 1.2 and 0.4 in MoonLightIPR |
| A noise put on its tyres, which have instances | the same | 3.7 s in XPU2, 2.3 in MoonLightIPR (over a minute before) |
| A value in the Compositor | AC Cobra, 1920 x 1080 | 0.2 s |
| Another picture size, RT | Lamborghini, 20 million triangles | 1.3 s (7.3 before December 31) |
| A light added | AC Cobra, 1920 x 1080 | 1.1 s in XPU2 (5.7 before), 0.5 in MoonLightIPR (1.8 before) |
| A cube added | the same | 1.0 s in XPU2 (5.7), 0.8 in MoonLightIPR (1.8) |
| A mesh of 120,000 triangles copied | the same | 2.0 s in XPU2 (7.7), 1.0 in MoonLightIPR (3.6), while Modo is still drawing its own views of it |
| An instance of a mesh | the same | 1.0 s in XPU2 (2.4 in the afternoon of December 31), 0.5 in MoonLightIPR |
| A material of its own given to that cube | the same | 2.1 s in XPU2 (8.1), 1.3 in MoonLightIPR (7.9), 0.8 of it Modo's own command |
| A light deleted | the same | 0.7 s in XPU2 (5.7), 0.4 in MoonLightIPR (1.8) |
| RT switched on after a Render | Lamborghini, 3840 x 2160 | 2.1 s (9.2 before December 31) |
| Render pressed after edits in RT: how long Modo is held | Lamborghini, AC Cobra | 0.5 and 0.3 s (2.5 and 1.2 before December 31) |

## Opening a scene, to the first picture in RT

| Scene | Its files read lately | After a restart |
|---|---|---|
| Sponza, XPU2 RT | 6.7 s | 7.1 s (41 in 0.6.6) |
| Sponza, MoonLightIPR | 8.3 s | 8.7 s (17 in 0.6.6) |
| AC Cobra, XPU2 RT | 5.6 s | 9.2 s (16 in 0.6.6) |
| AC Cobra, MoonLightIPR, until it has the scene | 4.8 s (5.7 before the evening of January 1) | not measured |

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
| **Rhea: the light of each detail point** | 38 of the 59 ms of a step on the AC Cobra at 1920 x 1080 (outside Modo): 440,000 points, each shaded anew. 15 of them are materials with textures, 11 for what you see directly and 4 for reflections; the rest is tracing, and looking up the light | Points of the last picture used again where the same surface is still seen. Measured on December 31: for the directly seen ones a third of those 11 ms at the most, with their textures up to half a pixel off, and sharp reflections would trail a step behind |
| **The first step of a pull, Rhea**, done January 1 | 0.06 s, as the steps after it (0.1 to 0.25 before). It was the view drawn once as it was, for the others to be held against, and memory given back to Windows | The view drawn as the mouse goes down, where the kit can tell that something may be pulled |
| **The first step of a drag of a Render Boolean**, done January 1 | 0.18 to 0.27 s, as the next ones (0.33 to 0.45 before) | The light of the whole view, which the steps after it use again, ready as the mouse goes down. In a heavy model the card may still have 0.2 s of other work in hand then |
| **XPU2: getting ready for a cut** | 26 of the 119 ms of a step, 9 of them the plan of the whole scene (14 before the evening of December 31) | The rest of the plan brought up to date as well: what has not changed is taken over from the step before, but still looked through |
| **MoonLightIPR: joints**, done January 1 | 31 ms from a step to its picture, a dragon of a million triangles; they waited until the mouse was let go | The way XPU2 has for them since December 31: the points alone, the surface worked out on the graphics card |

**Not in drags, but felt:**

| Where | What it takes today | What it would need |
|---|---|---|
| A mesh edited that is itself drawn as curves, in a scene read as Modo evaluates it (with replicators, for one) | the scene is read whole, 1 s on the AC Cobra, 10 on the Lamborghini | Its curves asked of Modo by themselves |
| A Fur material, or its group, moved in the Shader Tree | the same | The fur of that material alone grown anew |

## What this comes to

No single row brings 60 pictures a second. The way from your hand to the picture is as short as this kit can make it since the evening of December 31; what is left is the drawing itself. For Rhea that is the light of the detail points, for MoonLightIPR the samples, their noise removal and the drawing through a vintage lens.
