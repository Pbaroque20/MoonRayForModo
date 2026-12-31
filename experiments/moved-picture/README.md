# A picture moved on with the camera

Between two pictures of a camera drag, the last one is moved on itself to where the camera stands now, as headsets do it: smooth, and at once with the
hand, however long the renderer takes. It was part of the preview for a day (2026-12-31) and is kept here, because it may serve something else.

**Why it was taken out.** The user dragged the AC Cobra with it: "it is smooth", but "when you drag fast you lose some of the object for milliseconds,
and it is not comfortable". What the last picture did not show cannot be moved into view: the parts of a car that a fast drag brings in at the edge, or
out from behind something, are missing until the next picture has them. The preview painted three times as often for it as well, on Modo's own thread.

## How it works

1. **The renderer hands over how deep each pixel lies**, with its picture: two bytes a pixel, one over the depth as a share of the nearest's
   (`picture_depths.h`; the picture's key `display8z_...`). A picture at rest says it once by itself (`depths8z_...`), so that a drag can begin with it.
   XPU2's Rhea has the depths anyway (3 ms for 1920 x 1080 on the processor); MoonLightIPR works them out on the card.
2. **OpenGL draws the picture as seen from the camera's newest place** (`moved_picture.py`): each pixel's ray is followed through the depths, from the
   nearest on, to the first surface it meets. 0.2 to 0.4 ms. What nothing is known of is the mean of what lies along that edge, softer the further in.
3. **The renderer is led ahead** (`ahead`, `lead`): a step's picture is made for where the hand will be when it is on screen, by the way of the last
   tenth of a second. That took the missing strip in a quick turn from 28 % of the window to 10 with Rhea, from 12 to 4 with MoonLightIPR.

Only a perspective camera's pictures can be moved, a \*dwVintageCamera's as its glass sees it. A mirrored thing goes with its surface until the next
picture.

## What was measured

In Modo's window on an RTX 3090, the camera moved every 30 ms. A view is late by the time since the camera stood there.

| | Pictures a second | Different views a second | A view is late by |
|---|---|---|---|
| Rhea, the AC Cobra, 1920 x 1080 | 8 | 29 | 14 ms |
| Rhea, the coffee maker through its lens, 800 x 1000 | 20 | 41 | 15 ms |
| MoonLightIPR, the AC Cobra | 19 | 33 | 15 ms |
| MoonLightIPR, the coffee maker | 30 | 50 | 13 ms |

Held against the picture that came next: off by 5 to 9 of 255 (root mean square), where the last one, not moved, was off by 10 to 21.

## What it could be good for

- The same, with the renderer drawing a margin round the view, so that a fast drag has it in reserve: 10 % more on each side is about a fifth more work.
- A preview from another machine (Rhizome), where every picture comes late.
- A headset, or a stereo picture's second eye made from the first.
- The depths alone: the distance under the pointer, fog or focus laid over a finished picture.

## What is here

| File | Its place when it was in use |
|---|---|
| `moved_picture.py` | `kit/MoonRayForModo/python/moonray_modo/` |
| `picture_depths.h` | `native-port/` |
| `check_moved_picture.py` | `tools/` (tries the shader against pictures worked out from the same scene) |
| `test_moved_picture.py` | `tests/` |
| `put-back.patch` | what the kit and both renderers had of it: their hooks, the switch in the Preview Preferences (`drags/moved`), the tests that knew of it |

To have it again: put the four files in their places and `git apply experiments/moved-picture/put-back.patch`. The patch is of the commit that added this
folder; later changes may want settling by hand. Both renderers' programs are to be built anew; no card program changes.

(\* A class of this kit's own, proposed for MoonRay: it is not one of MoonRay's.)
