# \*dwVintageCamera · Vintage primes

\* Names with an asterisk are proposed candidates for extending MoonRay: classes written for this kit, not DreamWorks' own.

This experiment contains twenty lens profiles. IDs 18 and 19 are the [Ciro-Flex studies](#ciro-flex-and-120-roll-film). The shipping camera uses its own definitions in [vintage](../../vintage) and the generated Modo catalog. **Keep the experimental kit out of release packages.**

## Choose a lens

Add `moonray.entity.add VintageCamera` in Modo. Choose **Vintage optics → Lens model**, set the focus distance from the film plane and use native MoonRay. The default stays on the Helios for scenes that predate this selector. The model changes the glass, aperture limit, field of view and pupil of the same camera item. The camera stays in place.

| RDLA `lens_model` | Lens profile | Wide open | Elements / groups | Blades | Modeled transmission |
| ---: | --- | ---: | ---: | ---: | ---: |
| 0 | Helios-44-2 58.6 mm | f/2 | 6 / 4 | 8 | 0.820 |
| 1 | Cooke Triplet V 35 mm | f/7.7 | 3 / 3 | 12 | 0.726 |
| 2 | Tessar 50 mm | f/4.5 | 4 / 3 | 10 | 0.721 |
| 3 | Sonnar 85 mm | f/2 | 6 / 3 | 12 | 0.688 |
| 4 | Dagor 32 mm | f/8 | 6 / 2 | 12 | 0.819 |
| 5 | Petzval Portrait 100 mm | f/3.5 | 4 / 3 | 14 | 0.753 |
| 6 | Topogon 24 mm | f/6.3 | 4 / 4 | 10 | 0.595 |
| 7 | Heliar 75 mm | f/3.5 | 5 / 3 | 14 | 0.697 |
| 8 | Lowenthal Telephoto 135 mm | f/4.5 | 4 / 3 | 12 | 0.708 |
| 9 | Retrofocus 35 mm | f/2.5 | 6 / 5 | 8 | 0.560 |
| 10 | JP Retrofocus 35 mm | f/2.8 | 5 / 5 | 6 | 0.497 |
| 11 | JP Fast Gauss 50 mm | f/1.4 | 7 / 6 | 8 | 0.404 |
| 12 | JP Double Gauss 55 mm | f/1.8 | 6 / 5 | 6 | 0.437 |
| 13 | JP Compact Telephoto 105 mm | f/2.8 | 4 / 4 | 8 | 0.592 |
| 14 | DE Aspheric Wide 28 mm | f/2 | 9 / 8 | 8 | 0.306 |
| 15 | DE Compact Triplet 45 mm | f/2.8 | 3 / 3 | 6 | 0.674 |
| 16 | DE Extended Gauss 50 mm | f/1.4 | 7 / 6 | 8 | 0.397 |
| 17 | DE Compound Triplet 80 mm | f/2.8 | 6 / 3 | 10 | 0.658 |
| 18 | US TLR Triplet 85 mm | f/3.5 | 3 / 3 | 10 | 0.913 |
| 19 | US TLR Triplet (scaled) 120 mm | f/3.5 | 3 / 3 | 10 | 0.913 |

The default aperture remains f/2. For maximum aperture across all profiles, request f/1.4 and each lens will open to its own limit. For example, select `["lens_model"] = 11` with `["dof_aperture"] = 1.4` for the 50 mm Fast Gauss. Switching lenses preserves the requested f-number. Use f/8 for a common f-number. Physical exposure uses f/2 as its reference. All lenses stop down to f/16 and support the Mie populations for haze, dust and front diffusion.

Focus is measured from the film. The minimum is 0.5 m for most profiles, 0.574898 m for the 135 mm telephoto and 0.9144 m for the two TLR profiles. The camera solves Newton's lens equation for the smaller extension that brings the requested distance into paraxial focus. Closer requests clamp at the limit. At close range the extra extension narrows the field and reduces irradiance even when the nominal aperture is compensated.

### Optical sources and assumptions

These primes are **optical reconstructions**. Historical designs supply the starting dimensions and glass data. Focal length choices, blade counts, clear apertures and coatings are modeling assumptions. The old tables have some ambiguous digits, especially in the Retrofocus example.

- [H. D. Taylor, US 568052, Series V, Fig. 12](https://patents.google.com/patent/US568052A/en). The triplet uses the listed radii, lens thicknesses, air gaps, glass data and finished diameters. The prescription converts Taylor's surface signs into signed radii measured along the optical axis. The model assumes a stop at 0.058 in the original normalized units, behind the middle element.
- [W. Merte and E. Wandersleb, US 1849681, Fig. 1](https://patents.google.com/patent/US1849681A/en). The Tessar design uses the first example with a planar second surface. The diaphragm sits 4.2 units behind the fourth vertex. The f/4.5 barrel and clear radii are modeling choices. The old printed tables have ambiguous digits, so the working transcription in `profiles.py` is provisional.
- [L. Bertele, US 1998704, Example I](https://patents.google.com/patent/US1998704A/en). The Sonnar-type profile scales a nominal 100 mm f/2 design to 85 mm. It assumes the stop is 9 units behind the sixth vertex. The rear doublet, middle triplet and front singlet are traced as nine refractive interfaces.

- [C. P. Goerz and E. von Hoegh, US 528155, Fig. 3](https://patents.google.com/patent/US528155A/en). Two cemented triplets face a central stop. The second surface is concave in the drawing. Reading its radius as −54.324 mm yields 240.179 mm before scaling. The approximate Abbe numbers use a two-term Cauchy interpolation of the D and G′ indices. The clear radii near the stop are limited to avoid intersecting surfaces.
- [Petzval portrait prescription, Table 1.1](https://iopscience.iop.org/book/mono/978-0-7503-3099-2/chapter/bk978-0-7503-3099-2ch1). The von Rohr / Conrady dimensions give 99.927 mm before scaling. The assumed stop is 27 mm behind the first vertex. The ray tracer keeps the front doublet cemented and resolves the 0.7 mm air gap in the rear group.

- [R. Richter, US 2031792, Fig. 1](https://patents.google.com/patent/US2031792A/en). The Topogon uses two opposing pairs of menisci with the iris on the symmetry plane. The unscaled focal length is 66.038 mm. The working model limits the outer clear radii to 10.65 mm in patent units to keep the caps separated. Its strongly curved elements and narrow inner rims produce pronounced corner falloff on the 36 × 24 mm gate.
- [A. W. Tronnier, US 2645156](https://patents.google.com/patent/US2645156A/en). The Heliar uses two cemented doublets around a central negative element. The stop is 0.04625 units behind the fifth surface. The unscaled focal length is 1.00015. The central glass dispersion and the last element's thickness are approximate transcriptions.
- [H. Lowenthal, US 2703037](https://patents.google.com/patent/US2703037A/en). This telephoto has a cemented front doublet followed by two separated rear elements. The unscaled system gives 100.008 mm focal length and 37.460 mm back focus. The iris is placed 5 mm behind the front doublet in the original units.
- [P. Angénieux, US 2649022, Table I](https://patents.google.com/patent/US2649022A/en). The fast 35 mm Retrofocus is a fitted interpretation. The provisional transcription gave 102.69 mm focal length and 117.73 mm back focus. Holding the internal radii and gaps fixed, the front and rear radii were fitted from +180.48 and −55.20 to +147.20364545 and −53.39938969 to recover 100 mm and 105 mm respectively. The assumed stop is at 124.5 mm in the unscaled design. Matching these two distances does not uniquely determine aberrations.

`profiles.py` generates the native table and Modo menu in matching ID order. The unscaled paraxial focal lengths are 1.00169 in Taylor's units, 99.8143 mm for the Tessar and 100.0296 mm for the Bertele design. A single scale factor per prescription maps radius, thickness, clear aperture and stop position to the selected focal length. A neutral transmission estimate multiplies normal-incidence Fresnel transmission at each interface, including cemented boundaries. The original models omit coatings, absorption and angle dependence. The TLR profiles use an estimated coating loss. Helios retains its original transmission. The Mie model remains a separate, optional layer.

### Japanese optical designs

The JP profiles are independent optical reconstructions. Manufacturer names below identify the patent sources. These presets claim no affiliation with or endorsement by the manufacturers. Each preset uses numeric optical data and the same ray tracer as the earlier primes. There are no vendor profiles, logos, diagrams or lens photographs in this set.

- **10 · JP Retrofocus.** [Kazushi Hyakumura, Olympus Optical, US 4130349, embodiment 3](https://patents.google.com/patent/US4130349A/en). Five air-spaced elements. The diaphragm lies in the fourth gap at 0.816 in the original units. The unscaled focal length is 1.00035.
- **11 · JP Fast Gauss.** [Sadahiko Tsuji, Canon, US 4247171, embodiment 2](https://patents.google.com/patent/US4247171A/en). Seven elements including a cemented rear pair. The diaphragm at 0.400047 reproduces the specified paraxial entrance pupil position of 0.50245. The unscaled focal length is 1.00002 with back focus 0.70260.
- **12 · JP Double Gauss.** [Y. Takahashi, Asahi Kogaku, US 3817603, Table 1](https://patents.google.com/patent/US3817603A/en). The six-element system uses a high-index front group. The printed radii give an unscaled focal length of 99.724 mm. The 55 mm scale, f/1.8 limit and diaphragm at 34.37 mm in the source coordinates are modeling choices.
- **13 · JP Compact Telephoto.** [Sei Matsui, Nippon Kogaku, US 4303314, embodiment 1](https://patents.google.com/patent/US4303314A/en). Four separated elements with the stop in the long gap ahead of the rear element. The unscaled focal length is 100.017 mm. The simulation places the stop 33.5 mm behind the first vertex before scaling to 105 mm.

The clear radii and blade counts are estimates. As with the earlier profiles, the nominal transmission calculation omits antireflection coatings. Brightness, color and corner performance are predictions of these designs. They have not been matched to specimens of specific retail lenses.

![Four Japanese lens profiles on the garden scene](japanese-primes.png)

Run `garden.py --japanese --width 384 --samples 9` to reproduce the native XPU comparison at 81 samples per pixel. The camera stays at the same position, focused at 0.605 m. Each profile uses its widest aperture, nominal aperture compensation, and no additional glass, film processing or vignette compensation. The individual scene files, linear EXRs, PNGs and logs use the prefix `prime-` followed by the profile ID in `build/vintage-camera/tests/garden`.

### German optical designs

These four DE profiles reconstruct published optical designs. Manufacturer names identify sources and imply no endorsement. Each focal length is a chosen scale. The clear radii, stop positions and blade counts are estimates. Transmission assumes uncoated glass. Real examples may differ, particularly in corner brightness and out-of-focus highlights.

- **14 · DE Aspheric Wide.** [Erhard Glatzel, Carl Zeiss, US 3958864, example 20 and Fig. 13](https://patents.google.com/patent/US3958864A/en). This 79° design has nine elements. The stop sits 2.355 source units behind the first vertex. At 28 mm the paraxial back focus is 38.085 mm. The front of component VI, interface 14, uses the full sag `z(h) = h²/(2R) − 0.2853254 h⁴` with `R = −3.57110` in the patent's coordinates. The generator divides the fourth-order coefficient by the cube of the length scale. The tracer solves for the intersection, then refracts the ray using the analytic surface normal.
- **15 · DE Compact Triplet.** [Ernst Tronnier and Joachim Eggert, Voigtländer, US 3176582, numerical example](https://patents.google.com/patent/US3176582A/en). A negative middle element separates two positive singlets. The unscaled focal length is 100.015 mm. The iris is 26.3 mm behind the first vertex, between elements two and three, before scaling to 45 mm. Back focus is 37.331 mm after scaling.
- **16 · DE Extended Gauss.** [Karl-Heinrich Behrens and Erhard Glatzel, Carl Zeiss, US 3874771, Table 5](https://patents.google.com/patent/US3874771A/en). Seven elements form six groups. The stop lies 0.396 source units behind the front vertex. Scaling the design to 50 mm gives a back focus of 35.498 mm.
- **17 · DE Compound Triplet.** [Georg Knetsch, Ernst Leitz Wetzlar, US 3601474](https://patents.google.com/patent/US3601474A/en) and [DE 1936895](https://patents.google.com/patent/DE1936895A1/en). Three cemented doublets form the triplet. The stop lies between the first two doublets, 0.164 source units from the front. The 80 mm model has 56.001 mm back focus. The glass model uses the published e-line indices and Abbe numbers as approximations for its d-line inputs.

![Four German lens profiles on the garden scene](german-primes.png)

Run `garden.py --german --width 384 --samples 9` to render these four views with the same XPU settings, camera position and 0.605 m focus as the Japanese series. Each lens is wide open. Lens shading is left intact and no filters are fitted.

![Japanese and German 50 mm designs at f/1.4, with identical camera settings](gauss-50-comparison.png)

The two 50 mm renders use identical scenes except for `lens_model` (11 and 16). Compare the lights around the edges. The modeled German lens retains about 40% of center brightness in the full-frame corner wide open, compared with about 35% for the Japanese lens. At f/11 both reach about 85%.

### Ciro-Flex and 120 roll film

In a kit built with these profiles, add **\*dwVintageCamera** and choose **Vintage optics → Lens model → US TLR Triplet 85 mm f/3.5**. For the nominal 6 × 6 format, use a 56 mm film width, square output and square pixels. The lens menu preserves the current film width and output aspect ratio. Set focus to 1.2192 m for the four-foot study. **US TLR Triplet (scaled) 120 mm f/3.5** retains the original, longer experimental design.

The [1946 Ciro-Flex manual](https://www.butkus.org/chinon/ciro-flex/ciro-flex-splash.htm) identifies 120 as the film designation. The lower, coated f/3.5 Wollensak Velostigmat makes the exposure. The upper f/3.2 viewing lens serves the finder. The simulation traces only the taking lens. [Thomas Evans’s Ciro-Flex history, pp. 3–5](https://journal.graflex.org/journal-2016-01.pdf#page=3) identifies the 85 mm f/3.5 Velostigmat on Models B and C and describes the triplet construction. Model F used a different 83 mm f/3.2 Raptar. The 120 mm simulation is an imagined alternative, with the same three-foot focus limit and coating assumptions.

The original Wollensak surface data could not be verified. Both studies start from a later Eastman Kodak air-spaced triplet based on [Altman and von Halla, US 3057260, Fig. 2](https://patents.google.com/patent/US3057260A/en). The 120 mm version scales the original 100.233 mm transcription. Both assume ten iris blades and 1.5% reflection per coated surface. Six interfaces give about 91.3% nominal transmission. The pupil and compensation tables cover a 40 mm film radius, including the 39.60 mm corner.

**85 mm visual references**

The [Lens Bubbles Sony A7 photographs](https://oldlenses.blogspot.com/2016/12/wollensak-velostigmat-85mm-f35-from.html) show narrow rims on some defocused highlights and good central detail. The [yoyo31 Flickr album](https://www.flickr.com/photos/yoyo31/sets/72157626420000572/) includes a flower close-up with smoothly blended background foliage and distant masonry. These adapted digital shots guide the appearance qualitatively. Their framing, processing and lens condition leave the full 6 × 6 corners and amount of flare uncertain.

The 85 mm profile uses shorter air gaps (5.7 and 7.5 mm), a steeper fifth surface (132 mm radius), a stop at 24 mm and clear radii of 15, 14 and 15.5 mm, all in the source units of [profiles.py](profiles.py). The generator then scales the complete system to 85 mm. The probe checks focus spread at the center and 21.6 mm from the axis, plus the concentration of marginal rays near the edge of a defocused highlight. These are regression checks on the simulated rays.

The separate `--meadow` study uses a 36 × 24 mm gate and 0.55% lens haze to suggest the veiling light in the Sony shots. This is a scene choice using the existing Mie table. The lens keeps zero haze by default. Both scenes use original procedural geometry.

![85 mm at f/3.5, 36 mm film width, focus at four feet, 324 samples per pixel](velostigmat-85-meadow.png)

The left frame uses the original 85 mm triplet. The right frame uses the revised spacing, rear curvature and clear apertures. Both use a 56 mm square gate at f/3.5 and 289 samples per pixel.

![Original and revised 85 mm triplets in the same square-frame garden](velostigmat-85-comparison.png)

**Verification**

A matching optical drawing must identify the 85 mm f/3.5 taking lens and give its six radii, three glass thicknesses, air spaces, stop location and glass types. [Surplus Shed W1005](https://www.surplusshed.com/pages/item/W1005.html) contains original Wollensak drawings for Velostigmat lenses. Its public description does not identify this model. [Wollensak US 2769372](https://patents.google.com/patent/US2769372A/en) specifies four elements in three groups, so it cannot establish the triplet prescription. [Ciro US 2495355](https://patents.google.com/patent/US2495355) describes the focusing mechanism.

The [manual’s depth-of-field example](https://butkus.org/chinon/ciro-flex/ciroflex.pdf#page=7) with focus at 18 ft illustrates the approximation. Using the 85 mm model’s principal planes and an assumed 0.065 mm blur circle, paraxial estimates give 15.2–22.2 ft at f/4, close to the printed 15–22 ft. The same assumption gives 10.3–75.6 ft at f/16. The manual describes a wider zone at f/16. The calculation omits aberrations and diffraction. Treat it as a consistency check only.

![Ciro-Flex style triplet and longer 120 mm simulation at f/3.5 on a 56 mm square gate](ciro-flex-6x6.png)

The native MoonRay XPU comparison uses 100 samples per pixel and the same scene, focus, framing position and light for both lenses. No extra glass, film treatment or vignette compensation is applied. The probe estimates corner illumination on the 56 mm square at four feet.

| Profile | At f/3.5 | At f/11 |
| --- | ---: | ---: |
| 85 mm | 48.6% | 71.8% |
| 120 mm | 82.6% | 85.3% |

To check all twenty models with the repository toolchain and no Modo kit, leave `VINTAGE_TEST_RUNTIME` unset and run `python -B experiments/dwVintageCamera/validate.py --probe-only` from the repository root.

**Optional native test build**

For a MoonLightIPR checkout with the original eighteen models, the [integration patch](ciro-flex.patch) adds the two entries to the native camera, Modo menu and tests. Use a separate clean checkout. Skip this step if the two TLR profiles are already integrated.

```powershell
git apply --check experiments/dwVintageCamera/ciro-flex.patch
git apply experiments/dwVintageCamera/ciro-flex.patch
```

Rebuild the native AVX and XPU targets before staging. The environment variable below selects that runtime and the source kit for the study.

```powershell
$lab = "experiments\dwVintageCamera"
$py = ".\toolchain\msys64\ucrt64\bin\python.exe"
$env:VINTAGE_TEST_RUNTIME = Join-Path (Get-Location) "build\vintage-camera\velo-test-runtime"
& $py -B tools\stage_runtime.py --xpu --isa avx --destination $env:VINTAGE_TEST_RUNTIME
& $py -B "$lab\validate.py" --mode xpu --models 18 19
& $py -B "$lab\garden.py" --tlr --width 408 --samples 10
& $py -B "$lab\garden.py" --meadow --width 912 --samples 18
Remove-Item Env:VINTAGE_TEST_RUNTIME
```

### Preview color and exposure

The flower studies share a display adjustment of **-2/3 EV**. OpenImageIO multiplies the linear RGB values by `2 ** (-2/3)` before applying the sRGB transfer function once. The PNGs carry sRGB metadata. Comparison sheets place the encoded images side by side without a second transfer. The adjustment leaves the camera, film response and linear EXRs unchanged.

The Helios optical charts and flat-field tests use zero exposure adjustment. The falloff previews normalize the center to white. Use the linear EXRs for measurements. Run `python -B experiments/dwVintageCamera/test_previews.py` to verify the PNG tags and test both conversions on known linear values.

### Garden renders

The two Helios renders below use the same procedural 3D flowers and luminous spheres, focused at 0.605 m on 36 × 24 mm film. MoonRay XPU traced 169 samples per pixel at 720 × 480. Only the aperture changes.

| Helios at f/2 | Helios at f/4 |
| --- | --- |
| ![Helios wide open](helios-garden-f2.png) | ![Helios stopped down](helios-garden-f4.png) |

Reproduce the garden with `garden.py --model 0`. For a quicker comparison, render `--width 480 --samples 9` with each ID. The samples argument is the square root of the samples per pixel. The generator writes the RDLA, EXR, PNG and log to `build/vintage-camera/tests/garden`. The wide-angle backdrop was extended after the initial Helios pair. The comparison below keeps the camera position and focus fixed and uses each model's maximum aperture.

| Triplet 35 mm | Tessar 50 mm | Helios 58.6 mm | Sonnar 85 mm |
| --- | --- | --- | --- |
| ![Triplet](triplet-35.png) | ![Tessar](tessar-50.png) | ![Helios](helios-58.png) | ![Sonnar](sonnar-85.png) |

| Dagor 32 mm at f/8 | Petzval Portrait 100 mm at f/3.5 |
| --- | --- |
| ![Dagor wide view](dagor-32.png) | ![Petzval close view](petzval-100.png) |

### Four additional primes

![Topogon, Retrofocus, Heliar and Lowenthal at maximum aperture](vintage-primes.png)

Run `garden.py --primes --width 480 --samples 10`. The camera is at (−0.026, 0.009, 0) meters for every frame to keep the flower center in view at 135 mm. Focus is 0.605 m from the film. The extended background covers the 24 mm field. Each image uses 100 XPU samples per pixel, nominal aperture compensation, clean optics and no front glass or film processing. The XPU renders, scenes and logs are under `build/vintage-camera/tests/garden` with names starting with `prime-`.

### Lens vignetting

![Center-normalized flat fields through the first eighteen wide-open lenses](vintage-falloff-18.png)

The camera samples the visible pupil at every film position. The iris and the clear radius of each surface can clip that pupil. The sample weight also contains the fourth power of the image-side direction cosine. Together these produce lens-specific falloff before any filter.

**Vignette compensation (%)** adjusts each ray's weight using the bare lens at the selected aperture, focus and iris angle. Leave it at 0 for the lens's native falloff. At 50 the camera corrects half the loss in stops. At 100 it aims for constant brightness on a uniform field. The on-axis exposure, pupil shape and bokeh are unchanged. The correction excludes haze, dust, filters and the hood. Blocked rays still contribute zero.

With compensation enabled, camera setup integrates 256 deterministic pupil samples at each of 97 film heights from 0 to 24 mm. RGB dispersion uses separate tables per band. The lookup uses radial interpolation and holds the last value outside that range. The maximum gain is five stops. Expect more visible noise near strongly vignetted corners and small residual variations from the iris blades.

Run `garden.py --falloff --width 252 --samples 5` to render an opaque white emitter through each lens at its widest aperture. The historical sheets above use a 1/2.2 display exponent. New previews normalize each center patch to white and encode in sRGB. The linear EXRs retain the original radiance.

The table reports modeled corner brightness relative to the center for a 36 × 24 mm frame focused at 0.605 m. The optical probe integrates 512 samples at the exact center and corner (18, 12) mm. These values come from the model, before display conversion. Rounded clear apertures and inferred stop locations affect the results.

| Lens | Wide open | Corner at maximum aperture | Corner at f/11 |
| --- | ---: | ---: | ---: |
| Topogon 24 mm | f/6.3 | 8.6% | 18.4% |
| DE Aspheric Wide 28 mm | f/2 | 30.9% | 70.1% |
| Dagor 32 mm | f/8 | 31.6% | 47.9% |
| Cooke Triplet V 35 mm | f/7.7 | 21.6% | 36.9% |
| Retrofocus 35 mm | f/2.5 | 46.7% | 72.5% |
| JP Retrofocus 35 mm | f/2.8 | 61.9% | 69.6% |
| DE Compact Triplet 45 mm | f/2.8 | 57.3% | 75.9% |
| Tessar 50 mm | f/4.5 | 71.6% | 74.1% |
| JP Fast Gauss 50 mm | f/1.4 | 34.7% | 85.5% |
| DE Extended Gauss 50 mm | f/1.4 | 40.2% | 84.7% |
| JP Double Gauss 55 mm | f/1.8 | 62.5% | 85.4% |
| Helios-44-2 58.6 mm | f/2 | 39.9% | 85.2% |
| Heliar 75 mm | f/3.5 | 88.7% | 89.1% |
| DE Compound Triplet 80 mm | f/2.8 | 84.6% | 90.7% |
| Sonnar 85 mm | f/2 | 82.9% | 87.2% |
| Petzval Portrait 100 mm | f/3.5 | 73.7% | 92.0% |
| JP Compact Telephoto 105 mm | f/2.8 | 88.6% | 93.2% |
| Lowenthal Telephoto 135 mm | f/4.5 | 97.5% | 97.5% |

### Filter mounts and lens hoods

![Helios at f/2, bare, corrected and with two recessed rings](helios-accessories.png)

Run `garden.py --accessory-garden --width 360 --samples 11` for the native XPU comparison. The garden, framing, aperture, focus and sampling are identical. Only the middle image corrects lens falloff. The right image uses the same 32 mm adapter twice. Compare the blurred lights around the perimeter to see how the rings clip the pupil.

![Helios on a uniform field with lens compensation, one ring, two rings, a straight hood and a flared hood](vintage-accessories.png)

Run `garden.py --accessories --width 312 --samples 7` for these six native MoonRay images at f/2, 0.605 m focus and 49 samples per pixel. The historical sheet uses a single exposure and a 1/2.2 display exponent. New previews use the same exposure with sRGB encoding. Only the top middle panel uses compensation. The ring and hood examples deliberately exaggerate clipping. The linear EXRs, RDLA files and render logs are under `build/vintage-camera/tests/garden`.

| Helios at f/2 | Corner patches relative to center |
| --- | ---: |
| Bare lens | 43.81% |
| 100% compensation | 99.95% |
| One 32 mm ring with a 20 mm lip | 17.76% |
| Two identical rings | 0.11% |
| Straight 60 mm hood, 40 mm opening | 0.44% |
| Flared 60 mm hood, 40 to 80 mm opening | 43.81% |

These are linear averages over the four 13 × 13 corner patches divided by the 26 × 26 center mean. A patch includes points closer to the axis, so the bare result is higher than the exact corner in the lens table.

**Ring opening** is the clear inside diameter in millimeters. **Lens gap** positions the rear glass face relative to the objective's front vertex or the preceding mount lip. **Mount depth** extends the bore from the glass's front face toward the scene. Each slot adds its gap, glass thickness and lip depth to the assembly. Zero opening disables clipping by that ring. A positive depth still moves the next filter and hood forward.

For a step-down adapter, add a clear \*dwVintageFilter, leave thickness and diffusion at zero, set the opening to 32 mm and try 20 mm of depth. A second copy in the next slot pushes the outer opening farther from the lens. One ring can clip a small part of the pupil while two can black out the corners.

**Hood length** places an absorbing tube or cone on the front of the last mount, or directly at the objective when no filters are linked. A zero mouth diameter follows the base diameter. Try a 60 mm length with a 40 mm base, then expand the mouth to 80 mm. The hood tests both ends of each outgoing ray, including paths affected by Mie scattering and ghosts. It can cut stray light and vignette the frame. The walls have no reflections, scattering or diffraction of their own.

## \*dwVintageFilter

In the isolated kit, run `moonray.entity.add VintageFilter`. **Film input** starts on Beauty. The film output is an additional set of EXR channels named after the filter item. The film stage works with any camera.

For physical filters, link up to four items by name under **\*dwVintageCamera → Vintage optics → Front filter** through **Front filter 4**. The RDL names are `front_filter`, `front_filter_2`, `front_filter_3` and `front_filter_4`. Order runs from the lens toward the scene. Empty slots are skipped. Repeating a link inserts another copy of the same glass.

Keep **Trace vintage optics** and scene DOF on. Each linked item contributes its own transmission, diffusion, surfaces and mount to the camera rays. Its film controls still apply only to its display output. For an adapter or optical-only item use **Bypass** or zero **Film mix**. Unlink all four items and set **Hood length** to zero to remove the assembly.

### Film plane and animation

- Film width is in millimeters. At zero the filter reads the active camera gate for the vintage, perspective and tilt-shift cameras. Other cameras use 36 mm unless overridden. The full aperture width at render resolution sets the pixel pitch. The noise origin follows the region relative to the aperture. The model assumes square pixels.
- Grain spacing and halation sigma are in micrometers. On a 36 mm gate at 2400 pixels across, a pixel covers 15 µm. A sigma of 150 µm spans ten pixels there, or five pixels at half resolution. The halo kernel integrates Gaussian power over pixel bounds. Beyond 32 taps per side it groups intervals by mass and uses their centroids. Edges use clamped samples.
- Grain integrates a tent-interpolated pattern over each pixel. At more than 32 grain spacings per pixel, the model groups unresolved grains to bound cost and scales their amplitude for the area. In that case the pattern is statistically matched and individual grains can change.
- **Locked** keeps the seed fixed. **Per frame** advances to an independent pattern at each period boundary. **Evolving** blends adjacent patterns with variance compensation. Set Frames per pattern to 4 for independent patterns on frames 0 and 4 with transitions on frames 1 through 3. A period of 1 gives a new pattern at every integer frame in both moving modes. The RDL scene frame drives the pattern, so rendering out of order is repeatable. Path tracing noise is independent.

### Front glass and diffusion

| Profile | Median particle radius | Standard deviation of log radius | Particle index |
| --- | ---: | ---: | ---: |
| Standard | 3 µm | 0.25 | 1.55 |
| Broad | 1.2 µm | 0.36 | 1.55 |
| Tight | 9 µm | 0.22 | 1.515 |

The profiles are designed lognormal populations of transparent spheres in glass of index 1.50. Standard preserves the original population. Each profile has three RGB rows in `diffuser_mie.bin` (VDFMIE02, 295,068 bytes). The Mie solver integrates each population over radius and wavelength. Extinction is wavelength dependent, so equal coverage can also change throughput. Rebuild both tables with `build.py --recompute-mie`. These profiles have no commercial filter calibration.

Zero thickness preserves the original thin plate. Try 2 mm thickness and a 5 mm air gap. The direct ray refracts, travels through the glass and refracts back. Tint specifies transmittance for one normal pass and scales with relative path length. Surface reflection ranges from 0 for ideal antireflection to 1 for uncoated Fresnel reflectance. Even with ghost tracing disabled, the two interfaces reduce direct light. Axial direct power for clear uncoated glass is 0.9216.

For a finite plate, the ghost sampler traces up to two internal round trips and a single return off the surface directly behind it. This is the curved objective for the first slot or the preceding plate's front face when that glass is thick and reflective. It skips this return if the preceding slot is a thin sheet or has zero reflectivity. Ray differentials replay the selected paths and scatter directions. Reflections between parallel faces displace the ray. The curved objective can also redirect it. These faint contributions need sufficient camera samples.

Each plate has one scattering layer. Rays that miss the clear opening, hit the lip, become trapped or travel backward are discarded. Haze and dust use the original table with a separate random draw. The model omits nonadjacent returns, higher reflection orders, wavelength-dependent coatings and interference.

### Film stocks

The first three selections keep their original IDs. Warm negative and Silver monochrome are artistic curves. IDs 3 through 5 use Kodak daylight C-41 characteristic and sensitivity data. The experiment includes resampled readings in `stocks.py` and generates the response tables locally without downloads.

| Stock | Reference log₁₀ exposure in lux seconds | Manufacturer | Digitized plots |
| --- | ---: | --- | --- |
| Portra 400 | −1.44 | [Kodak E-4050](https://kodakprofessional.com/sites/default/files/2025-07/e4050.pdf) | [omaraw data](https://github.com/28allday/omaraw/tree/master/data/film/kodak-portra-400) |
| Ektar 100 | −0.84 | [Kodak E-4046](https://kodakprofessional.com/sites/default/files/2025-07/e4046.pdf) | [omaraw data](https://github.com/28allday/omaraw/tree/master/data/film/kodak-ektar-100) |
| Gold 200 | −1.14 | [Kodak E-7022](https://kodakprofessional.com/sites/default/files/wysiwyg/pro/resources/E7022%20Gold%20tech%20sheet.pdf) | [omaraw data](https://github.com/28allday/omaraw/tree/master/data/film/kodak-gold-200) |

Each layer has 41 Status M density readings at 0.1 log-exposure intervals centered on the reference exposure. Endpoints are held outside the plotted data. Sensitivity is sampled every 5 nm from 370 to 695 nm. The build integrates linear layer sensitivity against [CIE D65](https://doi.org/10.25039/CIE.DS.hjfjmt59) and three overlapping RGB basis functions, normalized to preserve neutral exposure. MoonRay supplies linear RGB at this stage. Different spectra with the same RGB therefore produce the same result.

Reference exposure maps to 18% gray for each stock, compensating ISO for comparisons. Base and fog are subtracted and the toe is held at minimum density up to its low point. The positive inversion uses a contrast of 1.9 with a soft shoulder. These print choices are artistic approximations. The measurements describe film negatives and do not specify scanner response, print paper or chemical variation.

The filter the kit ships ([vintage/stocks.py](../../vintage/stocks.py)) has moved on from this study's copy, whose strong reds come out orange, whose skin tones turn yellow and whose whites lean lavender. Three changes, the first two of which do not touch a gray:

- **The scene's red is sRGB's.** The red of the three Gaussian basis functions stands for (1.10, 0.15, −0.04) in linear sRGB, an orange, and gave the green-sensitive layer of Portra 15% of a pure red. The shipped primaries are a long-pass red and a short-pass blue with one smooth edge each, at 590.65 and 489.07 nm, and the green they leave. The edges are fitted so that the three are sRGB's own primaries under D65, by the CIE 1931 observer as [Wyman, Sloan and Shirley](https://research.nvidia.com/labs/rtr/publication/wyman2013simple/) fitted it. The green layer's part of a red is now 2.3%.
- **The layers hold each other back.** In a color negative, a layer's development restrains the layers around it (interimage). It keeps colors apart and does not show in curves exposed to gray. Its strength comes from the gamma ratios measured in [US 6,021,277, Table III](https://patents.google.com/patent/US6021277A/en), a layer's contrast exposed alone against its contrast in a gray: 1.49, 1.64 and 1.50 for one printing film and 1.15, 1.42 and 1.29 for the other. Kodak does not publish it for these stocks. Portra takes 65% of the first film's, Gold 80% and Ektar all of it, chosen inside the range measured.
- **Each layer's print answers that layer.** A negative's three layers rise at different rates, the blue-sensitive one the steepest, and color paper is made to answer them so that grays print gray. One contrast of 1.9 for all three printed whites lavender and shadows olive. The green layer keeps 1.9, and the red's and the blue's are fitted over three stops under the reference to four over it: 1.924 and 1.674 for Portra, 1.921 and 1.659 for Ektar, 1.948 and 1.78 for Gold. What tint is left in a gray is at most 0.007 in Oklab for Portra and 0.006 for Ektar, from 0.013 and 0.015, and 0.010 for Gold, from 0.014.

Over the 18 colors of a ColorChecker, the mean hue error falls from 11° to 5° in Oklab, and the mean chroma rises from 0.73 of the scene's to 0.99 for Portra, 1.07 for Gold and 1.19 for Ektar. The stock renders below are the study's, before these changes.

What the filter makes is a finished print, for plain sRGB: through ACES 1.3, its mid gray came out at 0.36 of the display in place of 0.46. The kit shows and saves it in plain sRGB whatever view is chosen, and takes it back through the view for the compositor ([film_view.py](../../kit/MoonRayForModo/python/moonray_modo/film_view.py)). In an ACEScg scene the layers read the scene's numbers as if they were sRGB's: grays are the same, and the ColorChecker's colors differ from the same scene in Rec.709 by 2 to 3° of hue on average, 9° at most, in a purplish blue.

### Matched Helios stock renders

![One Helios exposure, shown before film response and with three Kodak stocks](helios-stock-comparison.png)

Run `garden.py --model 0 --width 480 --samples 13 --stop 2 --stocks`. One 480 × 320 XPU render at 169 samples per pixel feeds all three film outputs. The camera output already includes a 2 mm uncoated plate, a 5 mm air gap, traced ghosts and Tight diffusion at 2% coverage. Each stock uses 45 µm grain spacing, grain amount 0.045, locked seed 17, halation sigma 180 µm and amount 0.25. All four panels share the same display exposure and sRGB encoding. Individual PNGs and linear EXRs are under `build/vintage-camera/tests/garden` with the prefix `garden-0-f2-480-stocks`.

### Earlier Helios comparison

These reference images predate the physical grain and halation controls. The same scene is available through `garden.py --model 0 --width 480 --samples 13 --stop 2 --filters`. The two XPU renders use the same scene, f/2 aperture, 0.605 m focus and 169 samples per pixel. Each render saves a linear camera EXR and a separate film EXR. The second render uses 4% particle coverage and RGB transmission (1, 0.89, 0.70). Both film outputs use Warm negative, grain 0.045, seed 17 and halation 0.32. The grain and diffusion are exaggerated to make them visible at preview size.

| Front filter | Camera output | Film output |
| --- | --- | --- |
| None | ![Clean](helios-clean.png) | ![Film only](helios-film.png) |
| Warm diffusion | ![Front filter only](helios-glass.png) | ![Both stages](helios-glass-film.png) |

## Helios checkpoint, 21 December

- The old circular stop radius was also the octagon's corner radius. That made the effective entrance area about 10% too small once the blades closed. For a marked f-number N, the model now matches the entrance area of a circle of diameter 58.6 mm / N. At infinity focus the compensated on-axis f/4 gain rose from 0.73845 to 0.82072. The f/2 gain stayed at 0.82347. This convention still needs checking against a measured lens.
- Each primary now searches the pupil once. The two ray differentials keep the sampled point on the rear vertex plane, the spectral band and the scatter deflection. On the 144 × 96 scalar chart at 36 samples per pixel, MoonRay's primary-ray generation time went from 1.603 to 0.525 seconds on the clean scene and 1.711 to 0.557 seconds with 5% haze. OpenImageIO found identical f/2 RGBA values before and after in both scenes. These are single-run camera timings on this host. A textured scene is still needed to evaluate filtering.
- Disabling camera or scene depth of field now skips lens setup. The native bypass test deliberately supplies an out-of-range aperture and haze with camera DOF disabled.

## Matching f/2 and f/4 charts

![XPU f/2 chart with a central target and off-axis highlights](helios-44-2-f2.png)

At **f/2**, the off-axis blur becomes tilted and narrower as the lens clips the pupil. The rebuilt camera matched the December 19 reference PNG pixel for pixel.

![XPU f/4 chart with smaller highlights and less corner clipping](helios-44-2-f4.png)

At **f/4** with exposure compensation, the background highlights shrink and the corner shapes are less stretched. The original focus and framing are unchanged.

Both charts used MoonRay XPU, AVX, 432 × 288, 144 samples per pixel, 36 × 24 mm film and 0.85 m focus. The central sphere's nearest point lies on the focus plane. The grid is at 5 m. The PNGs use sRGB encoding without image-space swirl, glow, lens masks or denoising. The f/4 highlights exceed display white, so measure brightness in the linear EXRs. These are model predictions. Comparison with a physical lens remains open.

## Rebuild and run the original research kit

These instructions describe the pre-integration checkout at `24860332` with this experiment added. On the current branch, use the [integrated study](#ciro-flex-and-120-roll-film) above. The historical build script expects upstream sources without the vintage camera patch.

Use PowerShell at the repository root. This incremental Windows build needs the project's UCRT64 toolchain, the upstream checkout and already built `build/native-renderer-avx` and `build/native-renderer-avx2` Ninja trees. The December 21 rebuild used a separate native XPU baseline under `build/vintage-camera/baseline` because the binaries in `runtime/xpu-scheduler` had different hashes. The builder prefers the local baseline when its manifest exists and otherwise uses `runtime/xpu-scheduler`. Pass `--baseline PATH` for another matching baseline. If only the AVX tree exists, use `--isa avx` when staging and building. A single-ISA rebuild leaves the other variant in place.

```powershell
$py = ".\toolchain\msys64\ucrt64\bin\python.exe"
$lab = ".\experiments\dwVintageCamera"
# Stage once, then repeat only when the underlying native binaries change.
& $py -B .\tools\stage_runtime.py --xpu --isa both --destination .\build\vintage-camera\baseline
& $py -B "$lab\build.py"
& $py -B "$lab\validate.py" --probe-only
& $py -B "$lab\validate.py" --mode scalar
& $py -B "$lab\validate.py" --mode vectorized
& $py -B "$lab\validate.py" --mode xpu
& $py -B "$lab\validate.py" --mode xpu --preview
& $py -B "$lab\validate.py" --mode xpu --models 6 7 8 9
& $py -B "$lab\validate.py" --mode xpu --models 10 11 12 13
& $py -B "$lab\validate.py" --mode xpu --models 14 15 16 17
& $py -B "$lab\garden.py" --japanese --width 384 --samples 9
& $py -B "$lab\garden.py" --german --width 384 --samples 9
& $py -B "$lab\garden.py" --falloff --width 252 --samples 5
& $py -B "$lab\validate.py" --mode xpu --accessories
& $py -B "$lab\garden.py" --accessories --width 312 --samples 7
& $py -B "$lab\garden.py" --primes --width 480 --samples 10
```

- The standalone test kit is `build/vintage-camera/kit/MoonRayForModo`. Keep it separate from normal installs. Its Modo identifiers overlap the production kit. Use a disposable Modo configuration with only this kit loaded for a future host test. The kit resolves its own native runtime and retains the existing CPU selection and fallback code. No live installation is required for validation.
- Select **\*dwVintageCamera** as render camera. The viewport uses the selected prime's nominal focal length. MoonLightIPR supplies approximate perspective framing and generic depth of field only. The glass and scattering run in native MoonRay. XPU2 is outside this experiment.
- `build.py --kit-only` regenerates just the kit scripts and forms. `--stage-only` copies previously built DLLs. Changes to optics, the prescription or the table require a full relink. The script checks baseline hashes and uses Ninja's compilation database for compiler flags and link inputs. It edits temporary copies of the camera, scene factory and integrator. The source substitutions check for drift. Review them on an upstream rebase.
- `validate.py --isa avx2` requires an AVX2 host. No silent fallback is allowed in this diagnostic command because the test must exercise the requested binary. Tests save RDLA, EXR and logs to `build/vintage-camera/tests/<isa>-<mode>`. The preview command writes matched `preview.png` (f/2) and `preview-f4.png` (compensated f/4) charts plus one wide-open chart per new profile. Compare them before replacing any reference PNG here.

## Controls and units

| Control | Default | Effect |
| --- | --- | --- |
| Lens model | Helios-44-2 | An integer ID selects one of the profiles above (IDs 18 and 19 require a build with the TLR profiles). |
| Vignette compensation | 0% | Correct 0–100% of the bare lens's falloff in stops. |
| Front filter 1–4 | Empty | Up to four \*dwVintageFilter links, nearest the lens first. Slot one retains its original name. |
| Lens gap | 5 mm | On each filter, 0.1–100 mm from the objective or preceding lip. |
| Ring opening | 0 mm | Clear diameter up to 500 mm. Zero leaves the opening unrestricted. |
| Mount depth | 0 mm | Lip extending 0–100 mm past the glass. |
| Hood length | 0 mm | Zero disables the hood. Maximum 300 mm. |
| Hood base diameter | 52 mm | Rear clear diameter from 0.1 to 500 mm. |
| Hood mouth diameter | 0 mm | Front clear diameter up to 500 mm. Zero follows the base. |
| Trace vintage optics | On | Both camera `dof` and scene `enable_dof` must be true. Switching off uses a pinhole at the selected focal length. |
| Film width | 36 mm | Height follows the output aspect. For the TLR study, choose 56 mm and a 1:1 image. |
| Aperture | f/2 | From the profile's maximum opening to f/16. Circular limit at full aperture, straight blades as the lens closes. |
| Focus from film | 2 m | Distance along the axis from the film. Minimum 0.5 m for most lenses, 0.575 m for the 135 mm telephoto and 0.9144 m for the TLR profiles. The camera transform denotes the film plane. RDL distances use scene units. |
| Iris angle | 0° | Turns the stopped-down iris. |
| Haze and dust | Both 0% | Independent projected particle area fractions in percent. Each is clamped to 0–10%. Start below 1%. |
| Physical exposure | Off | On retains aperture loss relative to f/2. Off compensates nominal f-number while retaining transmission and field falloff. |
| RGB dispersion | Off | Traces one of 610, 545 and 455 nm per path with compensation. Use uniform sampling in multiples of three samples per pixel. Expect increased color noise. |

Minimal camera in an existing RDLA scene with geometry and lighting

```lua
SceneVariables {
    ["scene_scale"] = 1.0, ["enable_dof"] = true,
    ["image_width"] = 720, ["image_height"] = 480,
}
VintageCamera("helios") {
    ["near"] = 0.001, ["dof_focus_distance"] = 0.85,
    ["dof_aperture"] = 2.0, ["lens_haze"] = 0.35, ["lens_dust"] = 0.1,
}
```

## Helios evidence and reconstruction

The [Helios-44 family data sheet, pp. 1–2](https://eugigufo.net/files/photovideo/lens/helios44.pdf) gives six elements in four groups, 39.80 mm first-to-last vertex spacing and clear front and rear diameters of 29.5 and 24.7 mm. The sheet reports a transmission of 0.82 specifically for the 44-2. [JAPB's example](https://japb.net/gear/gear-review-index/ds_helios-44-2/) documents the eight straight blades, f/2–16 and 0.5 m close focus.

| Paraxial quantity at 587.56 nm | Family target | Model |
| --- | ---: | ---: |
| Effective focal length | 58.60 mm | 58.60179 mm |
| Back vertex focal distance | 38.05 mm | 38.05243 mm |
| Front vertex focal distance | −34.25 mm | −34.25102 mm |

These three quantities are fit constraints. Their agreement does **not** establish a unique prescription. No verified 44-2 factory radii, glass melts, measured pupil shapes or coating curves were available. The reconstructed radii, spacings, glass indices, dispersion, 19.3 mm stop position and internal clear apertures are estimates. No 44-2 sample was measured. The 0.82 transmission is applied once as a neutral factor.

`fit.py` starts from a double-Gauss layout and minimizes a damped least-squares objective with the cardinal distances, air and glass clearances, axial and off-axis ray errors and shape priors. Running it overwrites `prescription.inc`. Review the changes before rebuilding. A later profile should supply its own prescription, mechanical limits and reference photographs.

## Optical path for the Helios

`helios.h` solves the first-order finite conjugates by moving the whole optical block. It traces backwards from film through ten spherical refracting interfaces with Snell's law. At setup, a parallel marginal ray at f/2 determines the circular barrel limit. For smaller openings the solver traces parallel rays through the front group at 587.56 nm. It adjusts the blade distance until the mean squared entrance radius over half a blade sector equals (58.6 mm / (2N))². The barrel clips the corners near f/2. This accounts for the front group's nonlinear mapping from the entrance pupil to the stop.

A chief-ray lookup and a radial search at each azimuth locate the visible part of the exit pupil. The sampler assumes that part is star-shaped about the chief ray. This needs rechecking for other designs. See [PBRT's realistic camera chapter](https://www.pbr-book.org/3ed-2018/Camera_Models/Realistic_Cameras) for the physical camera and radiometric background.

`vintage_ray.inc` recovers a disk sample from MoonRay's lens dimensions. Each polar slice of radius R contributes an area factor πR². The relative weight is `0.82 × 4 × Nref² × R² × cos⁴(theta) / b²`, where b is the film-to-rear-vertex distance, theta is the sensor-side angle and Nref is either the current f-number or 2. The full model runs on the CPU, including the X and Y ray differentials. XPU still uses the GPU for scene intersections. Only the main ray determines clipping. Neighbor rays extend the local optical mapping across blade edges for texture filtering. A failed refraction or backward differential uses the main ray, giving zero change along that axis.

`primary.h` carries the sample index and RGB weight across the existing void camera API in the same renderer DLL. The isolated integrator resets the thread-local state to white for every primary before ray creation and applies the resulting weight to path throughput. Check all AOVs, auxiliary camera rays and worker reuse before considering a production merge. A native camera-sample weight in the renderer API would make that contract explicit.

## Dedicated contamination table

`lens_mie.cpp` reuses the repository's sphere solver, water index and Planck weighting from `rainbow/mie_tables.cpp`. It generates separate lens populations with the forward peak intact. The atmospheric rain lookup and its forward truncation are unused.

| Model assumption | Haze | Dust |
| --- | --- | --- |
| Material in air | Water microdroplet proxy | Spherical mineral proxy |
| Median radius | 0.42 μm | 6 μm |
| Standard deviation of ln(radius) | 0.36 | 0.55 |
| Refractive index | Dispersive water, imaginary part 10⁻⁹ | 1.53 + 0.008i |

Each population uses 13 number-distribution samples spanning ±3 standard deviations with projected-area weighting. The generator combines 41 wavelengths from 380 to 780 nm, a 6504 K blackbody and approximate Gaussian RGB responses. These choices are engineering assumptions. They are independent of the Helios family data.

The 196,716-byte little-endian `helios_mie.bin` starts with `H44MIE01` and a 32-bit bin count. Six rows follow in haze RGB then dust RGB order. Each has Qext, Qsca and 4096 cumulative solid-angle masses as doubles. Bin boundary i is π(i/4096)². `embed.py` checks size, finite values, energy ordering and CDF monotonicity, then embeds the table in the renderer. Recompute with `build.py --recompute-mie`. The original SHA-256 is `4aed99f561d9c63c25d2a81a44f1378e26157bd5888700dcb962d8e7fe40be55`.

The model samples transmission, haze or dust in a thin effective layer at the front of the lens. It uses Beer extinction, single scattering, RGB probability compensation and a loss for backscatter. The two controls describe effective contamination. They cannot identify a particular specimen's residue, coating damage, internal haze or age. This layer omits substrate coupling, multiple scattering, individual resolved dust spots and diffraction. The front filter and film response are separate stages.

## Verification and next calibration session

- All four German profiles passed the AVX scalar, vectorized and XPU charts. The probe checks back focus, optical clearance, forward and reverse refraction, and the asphere’s sag, normal and clear aperture. The 14 earlier scalar charts reproduced every saved RGB value. Both AVX and AVX2 builds passed kit checks for all 18 labels. AVX2 rendering and live Modo remain untested.
- The Japanese profiles passed AVX scalar, vectorized and XPU chart tests. The probe checks their back focus, near-marginal rays in both directions, pupil clipping, dispersion, lens shading and compensation. The new aperture range also passed the scalar charts for lens IDs 1 through 9. AVX and AVX2 were built, with all 14 menu labels checked in both camera binaries and their proxies. Live Modo and AVX2 rendering remain untested.
- The experiment keeps the project's Apache 2.0 license. The build identifies changed copies of OpenMoonRay and Modo source files and retains their existing headers. The staged kit includes `LICENSE.txt`, `NOTICE.txt` and `THIRD_PARTY.txt`. Review third-party material separately before packaging a public release.

- Both builds include the new controls. The AVX scalar suite and the vectorized and XPU accessory checks passed. Three older vectorized single-filter scenes (tint, diffusion and a thick plate with ghosts) matched their original camera and developed images within 0.000001 per channel. AVX2 execution and live Modo remain untested.
- The standalone probe integrates 1536 pupil samples at the center and full-frame corner. With the aperture wide open, focus at 0.605 m and compensation at 100%, the largest residual across all eighteen primes was below 0.21% of the center. It also checks partial compensation at f/11 with dispersion, spacer order, clipping of direct and scattered light, adjacent reflections, and repeatable differentials through two different diffusers. The four-slot render checks the combined tint, including a repeated item. These are tests of the model, without physical calibration against a real filter mount.

- The earlier ten-profile checkpoint built both instruction sets. On the AVX host, the four new profiles passed the scalar, vectorized and XPU comparison charts, including the aperture limit and the perspective bypass. The native probe exercised all ten profiles. The generated kit's menu, exported values and runtime hashes were checked outside Modo. AVX2 execution and live Modo still need verification.

- The AVX scalar, vectorized and XPU suites passed for the physical filter build. In the flat-field check, averaging each 2 × 2 group of the 192 × 128 image reproduced the 96 × 64 grain pattern with a mean absolute difference of 5.35 × 10⁻⁸. Locked grain and the endpoint of a two-frame blend matched their references exactly. A separate non-neutral chart compared all three developed stocks against independent table lookups in each mode. The largest absolute channel error was below 1.9 × 10⁻⁷. These tests check the implementation against the model. A scanned film comparison remains open.

- The six-profile AVX build passed scalar, vectorized and XPU validation. The Dagor and Petzval passed the aperture clamp and pinhole comparisons. The largest pinhole mean absolute difference across those two profiles was below 0.000001. The preliminary Planar fit had excessive on-axis blur wide open and remains outside the selector.
- Filter checks cover the generated controls, RDL export, clear and tinted glass, diffusion, bypass, zero mix, all five active film choices, grain timing and physical scale. The optical probe tests direct and reflected power, lateral displacement, ghost paths and their differentials. At 4% coverage, the shares of sampled deflections within one degree in air were 10.07% for Standard, 4.43% for Broad and 54.16% for Tight. The generated front-filter picker accepts only VintageFilter items. The live Modo UI and AVX2 execution remain untested.

- The four-profile build passed the AVX scalar, vectorized and native XPU tests. Each new camera's pinhole image matched a PerspectiveCamera at the chosen focal length to below 0.000001 mean absolute RGB difference. The Triplet and Tessar also passed the wide-open clamp test. The Helios f/2 and f/4 EXRs passed OpenImageIO comparison against the pre-selector build.
- The profile probe checks focal length, glass clearance, axial focus and corner ray validity at the minimum distance, 0.605 m, 0.85 m and infinity. It covers maximum aperture, f/11 and f/16, including rays with dispersion, contamination and a 2 mm front filter. The chief-ray solver extrapolates from neighboring field heights because a fixed initial guess could miss the Triplet's small rear group. The Modo popup, exported lens IDs and approximate framing are tested outside the live host.
- `probe.cpp` checks the cardinal values, surface ordering, forward/reverse tracing, 0.5 m through distant focus, blade rotation, three-band sampling, scatter statistics and pupil validity at five apertures and four field heights. The f/2 model gives relative illumination 0.823 on axis and 0.254 at 21.63 mm image height at infinity. These are predictions.
- The probe also recovers the pupil boundary by projecting marginal rays onto the front vertex plane at infinity focus. The largest area error was 0.061% across nine apertures from f/2 to f/16 with a 13° blade rotation. Reverse traces at f/2, f/4 and f/16 returned to the sampled rear-plane point and neighboring film coordinates. A separate check verified the deflection of 363 scattered samples with RGB dispersion enabled.
- The 96 × 64 flat-field scene uses a white emitter that fills the frame. Scalar, vectorized and XPU runs agreed to six decimal places on these linear 8 × 8 patch means. All pixels had unit alpha. Comparing absolute brightness across stops catches the iris error that the f/4 exposure ratio alone missed.

| Setting | Center | Upper left |
| --- | ---: | ---: |
| f/2 compensated | 0.815473 | 0.325698 |
| f/4 compensated | 0.819870 | 0.689998 |
| f/4 physical | 0.204967 | 0.172499 |

- The largest relative difference between integrated Mie intensity and scattering efficiency was 0.00002433, about 0.00243%. This measures quadrature accuracy. It says nothing about the real lens's contamination.
- On the AVX Windows host, scalar, vectorized and XPU chart tests produced finite beauty EXRs. The f/4 physical-to-compensated ratio was 0.25. The native XPU bypass matched an equivalent PerspectiveCamera to under 0.000001 mean absolute RGB difference. The 5% haze and dust stress tests changed the XPU beauty by 0.01754 and 0.01222 mean absolute RGB respectively. The tester reads linear floats with OpenImageIO because display-range decoders can clip highlights.
- The generated Modo catalog, channels, viewport mapping, form, exported scene, runtime hashes and native render of the exported scene were checked without launching Modo. The existing tilt-shift and XPU scheduler suites passed 16 tests. The AVX2 binaries were built and their staged hashes checked. Windows reported no AVX2 support, so AVX2 execution remains open.
- Before release, photograph a documented 44-2 sample on full frame in linear RAW with lens corrections disabled. Record serial, focus from film, stop, sensor dimensions and light distances. Start with a flat field and a distortion grid. Then repeat the point-source chart at 0.5, 0.85, 2 m and infinity at f/2, f/2.8, f/4 and f/8. Measure pupil outlines, radial and tangential blur, focus shift, color displacement and brightness falloff. Reserve some distances for independent validation.
- Calibrate clean glass before adding haze. Measure angle-dependent veiling glare with an isolated bright source and dark surround. Fit particle parameters only against the residual. Confirm performance, adaptive sampling, texture filtering, alpha, AOVs, animated focus, live Modo and AVX2 on suitable hardware before deciding whether to ship.
