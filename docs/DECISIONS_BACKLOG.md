# Decisions backlog

Findings from Parameter Sweep Testing (and related work) that need the user's decision before anything is done. Newest
first. Each item says what was found, the options, and what is recommended. Nothing here has been changed without a
decision; work that needed none is in `docs/PARAMETER_SWEEP_RESULTS.md`.

## Open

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
