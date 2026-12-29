# What's next

## After 0.6.5.1

- **The kit checks its own install:** an update cannot write over a file that is still in use, and what stays behind is of the version before, which can spoil renders in ways that are hard to trace. After each update the kit now compares its files with the release's own list, by itself and beside your work, and says in *Notices* which are old or missing and what to do. *Check Files* in the About window does it at any time, and *Report a Problem* says the result.
- **Fixed:** a planet under its clouds and air was black. With a texture on *Dissolve* (a cloud picture, a gradient at a planet's rim), what lies behind the see-through parts was shown, but no light reached it. Light now passes wherever a texture on *Dissolve* takes a surface away, in every engine, in previews and in final renders. *Automatic Presence Shadows* (Preferences > MoonRay > Renderer) had looked for *Stencil* textures and a plain *Dissolve Amount* alone; it now sees these too, as well as the Presence of a MoonRay material and every material stacked in the Shader Tree.

  ![A planet with clouds and air: black before, its lands and clouds in sunlight now](images/dissolve-light.jpg)
  <p align="right"><i>Clouds by a picture on Dissolve, air by a gradient on Dissolve: 0.6.5.1 and now. XPU2.</i></p>

- **Fixed:** MoonLightIPR showed such air solid. A gradient on *Dissolve* that goes by the angle you look from (*Incidence Angle* and the other sampled inputs), or by distance or slope, is now followed there too, and so is a picture on *Dissolve* laid on by *Triplanar*.
- **Notices say when an import left your environment out:** *Light it only as the RDL scene is lit*, on by default in the MoonRay import, turns Modo's environment off for the whole scene, so that it looks as it did where it came from. That was said once, in the import's own report, and an environment added later stayed out of the picture without a word. *Notices* now says so for as long as it holds, and where to turn it on again (*Use Modo Environments*, in Render Settings > Lighting).
- **Notices say why clouds turn solid, and why a subdivided object keeps flat sides:** *Presence* at 0 (*Render Settings > Bounces*) makes every see-through surface solid, and *Limit Geometry Resolution* with its limit at 1 leaves subdivision surfaces uncut, whatever their level. Each is now named in *Notices*, with what it holds back.
- **The MoonRay import says which Render Settings it changes:** an imported scene brings its own, and they hold for the whole Modo scene, objects you add later included. Its report now lists each one with the value it had before.
- **Report a Problem lists the Render Settings you changed**, each with the kit's own value beside it.
- **Fixed:** *Estimate subdivision density from angle* (an object's MoonRay tab) could leave a subdivided object with the flat sides of its cage, where its *Target face angle* was as wide as the bend between them. It now always cuts each side at least once.
- **Fixed:** *Notices* said that no lights were visible in a scene lit by MoonRay's own lights or by a Dome Light.
