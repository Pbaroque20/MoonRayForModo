# What's next

## After 0.6.5.1

- **Diagnostics shows where a picture's light comes from, and what holds it back:** it has two panes now. *Samples & Bounces* lists each bounce limit beside the kit's default. *Scene* has the geometry with its heaviest objects, the lights, and the fog, clouds and VDB files. What spoils a picture stands in red, such as *Presence* at 0, which makes clouds solid. *Measure Light* tells the rest with two or three small renders, about a second each: how much of the light each kind of bounce and each lamp gives, and how much a limit cuts off, with the setting that brings it back. For renders by XPU2 and MoonRay.
- **See it in the picture:** *Diagnostics* has small pictures of where the noise is, where bounces bring light, where a limit cuts it off, and where each light falls. Click one and it fills the preview window, in the render's own place; click it again and the render is back. They are temporary: none is saved, and none is made while *Diagnostics* is closed.

  ![The preview window with the Diagnostics at its right. Under Lights stand three small pictures with their shares, and the one that is clicked fills the window: a coffee maker in shades of blue, brightest where the light from the left falls.](images/diagnostics-light.jpg)
  <p align="right"><i>Where the light from the left falls, and how much each of the three gives</i></p>

- **Set what you want, then render once:** each recommendation has a *Set* button in place of *Try It*, and *Set All* marks them all. Nothing changes in your scene until *Re-render with Recommended* puts it all in, in one step, and renders. *Revert Changes* puts those settings back as they were; what you changed by hand meanwhile stays.

  ![The top of the Diagnostics twice. Before: a recommendation framed in orange, its Set button lit, and Re-render with Recommended ready to press. After: what the new render took and how clean it is, beside the first.](images/diagnostics-set.png)
  <p align="right"><i>Set, and what came of it after the re-render</i></p>

- **The kit checks its own install:** an update cannot write over a file that is still in use, and what stays behind is of the version before, which can spoil renders in ways that are hard to trace. After each update the kit now compares its files with the release's own list, by itself and beside your work, and says in *Notices* which are old or missing and what to do. *Report a Problem* says the result too.
- **Check the kit's files yourself, and clear out old ones:** *Installed Files*, a new section on the MoonRay page of Modo's Preferences (*System > Preferences*), says what the last check found, and *Check Installed Files...* goes through all of them while you wait (it is in the About window too). It names each file that is stale or missing, and those an older version left behind: an update takes nothing away, and Modo loads every form and command it still finds in the kit's folder. *Remove Leftovers...* moves those to the Recycle Bin. A file the kit does not know may be your own, and is left alone.

  ![The Check Installed Files window: six files left over from an older version, and one that may be the artist's own](images/check-installed-files.png)
  <p align="right"><i>What an older version left behind, and a script of the artist's own.</i></p>

- **Fixed:** a planet under its clouds and air was black. With a texture on *Dissolve* (a cloud picture, a gradient at a planet's rim), what lies behind the see-through parts was shown, but no light reached it. Light now passes wherever a texture on *Dissolve* takes a surface away, in every engine, in previews and in final renders. *Automatic Presence Shadows* (Preferences > MoonRay > Renderer) had looked for *Stencil* textures and a plain *Dissolve Amount* alone; it now sees these too, as well as the Presence of a MoonRay material and every material stacked in the Shader Tree.

  ![A planet with clouds and air: black before, its lands and clouds in sunlight now](images/dissolve-light.jpg)
  <p align="right"><i>Clouds by a picture on Dissolve, air by a gradient on Dissolve: 0.6.5.1 and now. XPU2.</i></p>

- **Fixed:** MoonLightIPR showed such air solid. A gradient on *Dissolve* that goes by the angle you look from (*Incidence Angle* and the other sampled inputs), or by distance or slope, is now followed there too, and so is a picture on *Dissolve* laid on by *Triplanar*.
- **Rhea follows the camera faster, most of all among many lamps:** a step of a drag through Sponza, a hall with 21 lamps and 3.3 million faces, takes 128 ms where it took 157, and one round the AC Cobra 48 where it took 52 (an RTX 3090 with a six-core processor of 2013). Rhea's light cache fills sooner too: all of that view of Sponza in 27 seconds after a drag, where it took 77. After the update your graphics driver prepares Rhea's light once more, for about a minute.
- **XPU2 RT clears up sooner where there are several lamps:** the same cleanness in two fifths of the time in Sponza, and in two thirds of it around a coffee maker lit by three. Finished renders ask the lamps for as much as before.
- **A scene opened again shows its first preview sooner:** the kit keeps its reading of a scene's geometry, but a scene not saved since the kit's render settings became channels was read anew at every opening. Sponza's first picture comes after 7 seconds where it took 12.
- **Notices say when an import left your environment out:** *Light it only as the RDL scene is lit*, on by default in the MoonRay import, turns Modo's environment off for the whole scene, so that it looks as it did where it came from. That was said once, in the import's own report, and an environment added later stayed out of the picture without a word. *Notices* now says so for as long as it holds, and where to turn it on again (*Use Modo Environments*, in Render Settings > Lighting).
- **Notices say why clouds turn solid, and why a subdivided object keeps flat sides:** *Presence* at 0 (*Render Settings > Bounces*) makes every see-through surface solid, and *Limit Geometry Resolution* with its limit at 1 leaves subdivision surfaces uncut, whatever their level. Each is now named in *Notices*, with what it holds back.
- **The MoonRay import says which Render Settings it changes:** an imported scene brings its own, and they hold for the whole Modo scene, objects you add later included. Its report now lists each one with the value it had before.
- **Report a Problem lists the Render Settings you changed**, each with the kit's own value beside it.
- **Fixed:** *Estimate subdivision density from angle* (an object's MoonRay tab) could leave a subdivided object with the flat sides of its cage, where its *Target face angle* was as wide as the bend between them. It now always cuts each side at least once.
- **Fixed:** *Notices* said that no lights were visible in a scene lit by MoonRay's own lights or by a Dome Light.
