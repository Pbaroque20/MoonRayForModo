# What's next

## After 0.6.5.1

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
- **A scene opened again shows its first preview sooner:** the kit keeps its reading of a scene's geometry, but a scene not saved since the kit's render settings became channels was read anew at every opening. Sponza's first picture comes after 6.6 seconds where it took 12.
- **Notices say when an import left your environment out:** *Light it only as the RDL scene is lit*, on by default in the MoonRay import, turns Modo's environment off for the whole scene, so that it looks as it did where it came from. That was said once, in the import's own report, and an environment added later stayed out of the picture without a word. *Notices* now says so for as long as it holds, and where to turn it on again (*Use Modo Environments*, in Render Settings > Lighting).
- **Notices say why clouds turn solid, and why a subdivided object keeps flat sides:** *Presence* at 0 (*Render Settings > Bounces*) makes every see-through surface solid, and *Limit Geometry Resolution* with its limit at 1 leaves subdivision surfaces uncut, whatever their level. Each is now named in *Notices*, with what it holds back.
- **The MoonRay import says which Render Settings it changes:** an imported scene brings its own, and they hold for the whole Modo scene, objects you add later included. Its report now lists each one with the value it had before.
- **Report a Problem lists the Render Settings you changed**, each with the kit's own value beside it.
- **Fixed:** *Estimate subdivision density from angle* (an object's MoonRay tab) could leave a subdivided object with the flat sides of its cage, where its *Target face angle* was as wide as the bend between them. It now always cuts each side at least once.
- **Fixed:** *Notices* said that no lights were visible in a scene lit by MoonRay's own lights or by a Dome Light.
