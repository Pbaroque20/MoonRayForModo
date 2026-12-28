# What's next

## After 0.6.5.1

- **Fixed:** a planet under its clouds and air was black. With a texture on *Dissolve* (a cloud picture, a gradient at a planet's rim), what lies behind the see-through parts was shown, but no light reached it. Light now passes wherever a texture on *Dissolve* takes a surface away, in every engine, in previews and in final renders. *Automatic Presence Shadows* (Preferences > MoonRay > Renderer) had looked for *Stencil* textures and a plain *Dissolve Amount* alone; it now sees these too, as well as the Presence of a MoonRay material and every material stacked in the Shader Tree.

  ![A planet with clouds and air: black before, its lands and clouds in sunlight now](images/dissolve-light.jpg)
  <p align="right"><i>Clouds by a picture on Dissolve, air by a gradient on Dissolve: 0.6.5.1 and now. XPU2.</i></p>

- **Fixed:** MoonLightIPR showed such air solid. A gradient on *Dissolve* that goes by the angle you look from (*Incidence Angle* and the other sampled inputs), or by distance or slope, is now followed there too, and so is a picture on *Dissolve* laid on by *Triplanar*.
