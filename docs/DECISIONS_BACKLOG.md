# Decisions backlog

Findings from Parameter Soak Testing (and related work) that need the user's decision before anything is done. Newest
first. Each item says what was found, the options, and what is recommended. Nothing here has been changed without a
decision; work that needed none is in `docs/PARAMETER_SOAK_RESULTS.md`.

## Open

### 18. Modo's own half second while a joint is turned: should the kit help with it? (2027-01-01): decided, Option B with a setting ("it should be automatic, this should be a setting in moonray system prefs")
Turn a joint by hand in Modo's 3D view, and Modo redraws the character's whole skin at each step. With a dragon of a million triangles that
takes half a second, with RT on or off. The preview waits until you let go now, as you asked, but that alone does not make Modo's view faster.
Modo has a setting that does: *Defer Meshop Evaluation*, in its Preferences under *Defaults > Procedural Modeling*. With it on, Modo's view
shows the joints alone until you let go: 35 to 38 pictures a second beside RT, instead of 2. It is Modo's own preference, and it holds for every
scene, so the kit has left it alone. What's Next tells of it.
- **Option A (recommended):** the kit notices when Modo takes more than a quarter of a second for each step of a joint, and says so once, with
  a button that switches the setting on.
- **Option B:** the kit switches it on by itself while RT follows a joint, and back once you let go. Nothing to press, but Modo's view then
  behaves differently without your having asked for it.
- **Option C:** leave it to the tip in the notes.

### 17. A Render right after RT: from what RT has read, or from the scene read anew? (2026-12-31): decided, Option A ("yes build it that way")
When you press *Render*, the kit reads the whole scene from Modo again. That is on purpose: a render is right even where RT should have
missed a change. With the Lamborghini it holds Modo for about 10 seconds, with the AC Cobra for one. Since today a scene that has not been
changed since it was saved is spared that, because what RT has read is then proven to be the same. But mostly you press Render after
you have changed something in RT, and then the scene is read whole. RT has been told of each of those changes as you made it, and shows them.
- **Option A (recommended):** the first Render after RT goes on from what RT has read, and starts about 10 seconds sooner in a scene like the
  Lamborghini. Press Render once more, and the scene is read anew, as now, should something ever look out of date.
- **Option B:** leave it: once anything has changed, every Render reads the scene anew. Slower, and the safest.

### 16. A hazy lens in RT: its lamps' glow smooth, or as white specks? (2026-12-30): decided, Option A ("yes do the smooth glow in RT")
Haze, dust and diffusion filters on a \*dwVintageCamera send part of the light elsewhere in the picture. With a lamp in the frame
that is a halo and a veil over everything, and your finished, denoised renders have it. XPU2 RT shows it as white specks: in your
coffee maker, with haze at 10, one ray in several hundred meets the lamp, and that one is 240 times as bright as white. Rhea's
drags now have what the lens spreads of everything else, and leave out the glow of such small bright things, so that nothing jumps
when you let go. They could show all of it, without any grain, for a millisecond. XPU2's picture at rest would then get its
glow the same way: its rays go straight through the lens, and what the lens spreads is worked out from the picture itself.
- **Option A (recommended):** do that in RT, in drags and at rest. No white specks, and the halo is there from the first moment, as
  the finished render will have it. Finished renders stay as they are, ray by ray. It wants a round of its own, and your eyes.
- **Option B:** leave it: specks at rest, no halo in drags.

### 15. What you hide with H: out of the render in every scene? (2026-12-29): decided, Option A ("let's do this")
Modo's own renderer leaves out whatever *Hide* or *Render Hide Selected* hid: objects, copies, lights, and single polygons. The
kit does the same in scenes that render *Modo evaluated geometry* (its lights and copies aside). In the others, *As modeled* and
*Smooth subdivision*, it renders what is hidden all the same, as it always has. Polygons can be told from the mesh itself. Hidden
objects cannot be asked for: Modo tells nobody which they are, so the kit would have to note each Hide command as it runs.
- **Option A (recommended):** follow Modo everywhere, polygons first, then objects, copies and lights. What is hidden in the
  viewport is then out of the picture, in previews and in final renders.
- **Option B:** leave it. Whoever hides things only to get at others keeps seeing the whole scene in the preview.

### 14. Less grain through a lens that parts the colours? (2026-12-27)
With *RGB dispersion* on, each ray through a \*dwVintageCamera carries one of the three colours, in turn. Of a pixel's 16 samples
one colour gets six and the others five, so that even a plain wall has faint red, green and blue grain. Weighing each colour by the
samples it really had takes that away. XPU2's RT does it since today: its frames have few samples and nothing is made from them
afterwards. Finished renders do not yet. Tried on XPU2's renders of your coffee maker with the Helios-44-2 at f/4 and no lens hood:
in the cleanest fifth of the picture the noise was a third at 4 samples a pixel, half at 16 and three quarters at 64; where the
picture is noisy anyway nothing changed. Through the lens you chose there, whose hood takes most of the rays, it brings next to
nothing. In a render it touches what is saved, how it is taken up again and how machines' shares are added up.
- **Option A (recommended):** after 0.6.5, for XPU2's renders and MoonLightIPR, with a round of tests of its own. MoonRay would keep
  its grain, or get a Source Override later.
- **Option B:** leave it at RT: a finished render has the same grain in all three engines.

### 13. Denoised Beauty in XPU2 RT: back in the list? (2026-12-27)
On 22 November you had it taken out of XPU2's realtime: its first passes came out as blotches. While checking drags I found a
fault of XPU2's own from 29 October on: it enlarged such early pictures twice, so that they were striped and showed the wrong
part of the view. That may be some of what you saw. It is mended, and the pictures come far quicker: in my test scene at
1920 x 1080 a clean picture 0.3 to 0.4 seconds after a move, and a frame at rest in 20 seconds instead of 80. Nobody sees any of
it today, as the kit does not offer the view there.
- **Option A (recommended):** offer it where XPU2 draws RT itself (motion blur, a \*dwVintageCamera, or XPU2 chosen as RT's engine)
  and a Denoiser is chosen, picked by hand; Beauty stays what RT starts with. Rhea keeps its own look. It wants a round on your
  scenes first.
- **Option B:** leave RT with the beauty and the films.

### 12. XPU2 RT at rest: begin with the whole view, coarse, or with squares as now? (2026-12-27): decided, Option A ("yes do the coarse start for XPU2 RT"; the default since)
Where XPU2 draws RT itself, a drag now begins with the whole view, one pixel in sixteen, and refines it. A frame at rest (RT
switched on, or an edit) still fills in from a few small squares, each stretched over what is missing: in my test scene at
1920 x 1080, 13% of the view after a quarter of a second and a third of it after 0.6. On 30 October you had an earlier coarse
start taken out, because it flashed as scanlines before it settled. This one starts from a grid of 4 x 4 pixels, not lines, and
looks like a rough picture that sharpens.
- **Option A (recommended):** begin at rest as in a drag.
- **Option B:** leave it as it is. (To see it so: set the environment variable `XPU2_SESSION_STEP_COARSE` to 1 and start Modo.)

### 11. Motion sub-samples: the camera's one control, or one of their own? (2026-12-27)
XPU2 and MoonLightIPR now blur a part along the way it really takes while the shutter is open. Each part that needs it is
placed at as many moments as the camera's *Rotation Motion Keys* says (16), and at more where it would turn further than
12 degrees from one to the next. I used that control because every camera already has it and it asks for the same thing. With
MoonRay XPU it keeps its old meaning: the steps of a turning part, not of one that flies along a curve.
- **Option A (recommended):** keep the one control. Its tooltip says what it does in each engine.
- **Option B:** a *Motion Sub-samples* of its own beside it, for XPU2 and MoonLightIPR alone, greyed out where MoonRay
  renders: finer control, one more number to understand.

### 10. XPU2 and a material whose layers change: loaded whole, or as a change? (2026-12-26)
A material's colour or number reaches XPU2 as a change. A layer switched on or off, or a node connected, still loads the whole
scene: on the AC Cobra Modo is held for 0.2 s, the first new picture comes after 3.6 to 5 s, and Rhea's light cache begins
anew. MoonLightIPR shows the same edit after 0.3 to 0.5 s. A way to send it as a change is worked out, not written.
- **Option A (recommended):** write it, after 0.6.5. It touches how XPU2 names a material's nodes and how the kit compares two
  versions of a scene, so it wants a round of testing of its own.
- **Option B:** leave it: such edits are rarer than pulling a value.

### 9. Windows Defender took one of my XPU2 builds for a virus (2026-12-27)
At 05:02 Defender put a `moonray_xpu2.exe` I had just built into quarantine as `Trojan:Win32/Bearfoos.A!ml`, a guess of its
machine learning ("!ml"), not a known virus. The compiler and all 22 libraries were those of earlier builds, which scan clean, and so
did the build's own object files; the file itself could not be read any more. I restored nothing, allowed nothing and added no
exclusion. Every program built, staged or installed since scans clean. Our programs carry no signature, which makes such
guesses likelier, and a tester's Defender could make one about a release: XPU2 would then be reported as missing.
- **Option A (recommended):** go on scanning every program before it is installed or packaged, and send a file to Microsoft as a
  false alarm if a release is ever flagged. Costs nothing.
- **Option B:** sign the programs with a code signing certificate of yours: fewer such alarms, at a yearly price, and
  Windows builds up its trust in a new certificate only over time.

### 8. An Ocean Plane's sun glint: MoonLightIPR shows one MoonRay does not (2026-12-03): decided, Option A (accepted; the judge notes that cell, tools/soak/judge.py ACCEPTED)
The geometry sweep's Ocean Plane with waves (frame 9) matches in 91% of its tiles; MoonLightIPR alone shows a bright,
striped sun glint in one corner, which lifts the cell's mean to 1.24x MoonRay's. MoonRay is given the ocean's shorter
waves as a normal map (the Source Override "Ocean split", on by default), which its texture filtering smooths at a
distance; MoonLightIPR displaces every wave as geometry, so the sun catches the small facets there.
- **Option A (recommended):** accept it as the two ways of drawing a sea (a judge note on that cell).
- **Option B:** give MoonLightIPR the same split (long waves displaced, short ones as a normal map): the engines agree,
  at the cost of a normal-map path for seas in MoonLightIPR.

### 7. Very rough, strong highlights: MoonLightIPR brighter than MoonRay, Modo between (2026-12-03): decided, Option A (accepted; the judge notes the two cells, tools/soak/judge.py ACCEPTED)
The materials sweep's roughness series (Specular 100%) is the last materials difference: MoonLightIPR's cells read
brighter than MoonRay's as roughness rises. Cell means against Modo's own render of the frame (round 51):

| Roughness | Modo | MoonRay, XPU2 | MoonLightIPR |
|---|---|---|---|
| 0.6 | 0.560 | 0.494 | 0.581 |
| 0.95 | 0.411 | 0.317 | 0.451 |

MoonRay is darker because its rough highlight gets no energy compensation here: DwaBase takes that compensation from
the refraction's index, and a Modo material's (opaque) refraction index is 1.0, which compensates nothing. I tried a
Source Override that uses the reflection's index instead where no light goes through: MoonRay then read 0.645 and 0.788,
far brighter than Modo, so it was taken back out. MoonLightIPR's compensation (from the reflection's own index, as
MoonRay's lobe would have it without the transmission) lands nearest Modo of the three.
- **Option A (recommended):** accept it: MoonLightIPR stays nearest Modo; the judge notes the two roughness 0.95 cells
  (form and converted) as a known MoonRay difference rather than a MoonLightIPR fault.
- **Option B:** MoonLightIPR follows MoonRay (no compensation where the refraction index is 1): the engines agree, and
  both sit about a quarter under Modo at roughness 0.95.
- **Option C:** fit a compensation to Modo's own renders of the series in all three engines (a Source Override in
  MoonRay and XPU2): closest to Modo, the most work.

### 6. MoonRay's tiny sun shows through glass far brighter than it should (2026-12-02): decided, Option A (the render settings sweep's sun 0.5 degrees; noted as MoonRay's artifact)
In the render settings sweep's glass cell (environment off), MoonRay and XPU2 show a bright spot near the middle of the
glass ball; MoonLightIPR does not. It is the Directional Light (0.01 degrees across) seen along a path that bounces
inside the ball (it goes when Mirror / Refraction is 3, and with the light off). MoonRay tests whether a ray meets the
sun's disc by comparing a cosine against the cosine of the disc's half-angle, which for 0.01 degrees is exactly 1 in
floating point (MoonRay's own comment in DistantLight.cc admits the accuracy loss): the disc is treated as several times
wider than it is, at the brightness of the true disc, so the spot carries some 20 times the light it should. XPU2 copies
MoonRay. MoonLightIPR finds no light on that path even with a 2 degree sun (an exact disc test changed nothing, and was
taken back out). The three remaining render settings failures (glass frames 74 and 75, Mirror depth 8) are this spot.
- **Option A (recommended):** accept it: a judge note that a sun under about 0.1 degrees seen through glass is MoonRay's
  artifact, and the sweep's sun made 0.5 degrees so the glass cell tests glass.
- **Option B:** a Source Override that tests the disc exactly in MoonRay and XPU2 (the spot then nearly vanishes there too).
- **Option C:** follow MoonRay's widened disc in MoonLightIPR (still leaves the multi-bounce path to find).

### 5. Rhea's learning on a background thread? (2026-12-01)
You asked the 0.6 notes to say Rhea's learning was sent to a background thread. In the code on MoonLightIPR, Rhea's
learning was taken off XPU2's render path (9f71020d): after a release it learns once, when the frame ends or is
stopped, instead of between XPU2's passes. It still runs on the session's own thread; no separate background thread
does it. The 0.6 notes say what the code does.
- **If a background-thread version exists** (another session or build), tell me where and I will bring it in and
  document it.
- **If not:** I can move the end-of-frame learning onto a low-priority worker (Rhea already has one, used by its
  benchmark), so the next frame starts without waiting for it.

### 1. Leftover Rhea test switches in your Windows user environment (2026-12-01): decided, the kit's own defaults (progressive hand-over and sparse cache, both on); the two variables are yours to remove (the line below), as my removing them was refused
`XPU2_SESSION_RHEA_PROGRESSIVE=0` and `XPU2_SESSION_RHEA_SPARSE=1` are set for your Windows account. The first makes Rhea
use its older region-by-region fade after a release (slower to show XPU2's whole picture than today's default); the
second turns on the sparse radiance cache. Every Modo you start, and every test harness started from this machine,
inherits them.
- **Recommended:** remove `XPU2_SESSION_RHEA_PROGRESSIVE` (PowerShell, then restart Modo):
  `[Environment]::SetEnvironmentVariable('XPU2_SESSION_RHEA_PROGRESSIVE', $null, 'User')`
- Keep or remove `XPU2_SESSION_RHEA_SPARSE` as you intended it.
- Until then my Rhea measurements force the default path themselves.
- Both are gone from your account (looked up 2026-12-27): nothing left to do.

### 4. MoonRay's Wireframe output adds up through dissolved surfaces (2026-12-01): decided, Option A (Source Override "Wireframe through Dissolve", XPU2 matching; the vector path weights it by presence as scalar mode does)
On a surface with Dissolve (presence below 1), MoonRay's Wireframe output adds the edges of what is seen through it to
its own: the regression suite's dissolve cell (Dissolve 60%) reads up to 1.6 where a wireframe is 0 to 1. Everything else stays
within 0 to 1. It is upstream MoonRay's way (pbr/core/Aov.cc, the wireframe taken at each hit), not the kit's.
- **Option A (recommended):** a Source Override (on by default, as the other MoonRay fixes) that keeps the wireframe at
  the most of its hits, so it stays 0 to 1; XPU2 to match.
- **Option B:** leave it as MoonRay has it; the regression suite then expects it on dissolved cells.

### 3. Exported scenes point into the texture cache (2026-12-01): decided, Option A (Convert LXO to RDL and its command line collect textures beside each scene by default, 044073f0)
A scene written by Export as MoonRay Scene (and every regression suite capture) names its textures in the kit's cache
(`%LOCALAPPDATA%\MoonRayForModo\Textures\<hash>.tx`). After the cache is cleared (Clear Cache in the Cache folder
preferences) or moved, such a scene renders those textures as missing (magenta in XPU2). Found when most regression suite captures had
lost their textures overnight.
- **Option A (recommended):** Export as MoonRay Scene copies the converted textures it uses into a folder beside the scene
  and names them there, so an exported scene stands on its own (Package already does this for a whole package).
- **Option B:** keep as is, and have Export say that its textures live in the cache.
- The regression suite judge now reports such a capture as stale instead of judging magenta pictures, either way.

### 2. When the 0.6 work goes to main (2026-12-01): settled, merged on your word (main eda44c7d, 130654b9)
Everything is on MoonLightIPR (pushed). `codex/native-avx-modo` (main) holds released work only, and you said 0.6 is to be
tested before publishing. Options: merge into main at the 0.6 release (as before), or earlier.
- **Recommended:** at the 0.6 release, after your testing of the 0.6 test kit.
