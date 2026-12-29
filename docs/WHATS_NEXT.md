# What's next

## After 0.6.5.3

- **Reset Render Settings:** a button at the top of the Render item's MoonRay tab puts every setting there back to its default, as in a new scene, along with any keys and channel links on them. The Render Camera, light links, light path expressions and texture sizes stay as they are. One Undo brings the old settings back. It also cures a scene that kept odd values from a kit before 0.6.5.3 used beside Octane or Cycles.

  ![The top of the MoonRay tab, with the Reset Render Settings button above the Camera and XPU Sampling groups](images/reset-render-settings.png)
  <p align="right"><i>The button is greyed while there is nothing to reset.</i></p>

- **Fixed:** a render goes on when you maximize the preview's viewport and when you put it back. Modo makes the viewport anew each time, and the kit used to start over with an empty preview.
- **Fixed:** clicking an object in the preview answers at once in heavy scenes. The first click near a mesh of millions of polygons could take many seconds, and such a mesh got no orange outline.
- **Fixed:** XPU2 renders materials with a *ProjectTriplanarMap* or a *ProjectTriplanarNormalMap*. It used to leave the whole scene to MoonRay XPU, and asked for the nodes' newer versions. The graph keeps the nodes it has.
