# XPU2's scene indexer: classification, routing and incremental updates

The scene index (`../indexed_scene.h`, `../rdl_scene_index.h`, `../rdl_replica.h`) captures every RDL object and
attribute of a Modo session incrementally, and the router (`routing_index.h`) keeps a decision per entity, redone only
for what an edit touched. The classifier (`entity_classes.h`) gives each object its device class, shown in the
session's log. The plan builder (`cpu_scene.h`, `cpu::prepare`) stays the final check of every attribute, refusing a
scene at the first thing XPU2 does not render, and the GPU leaves a whole scene to the CPU for what its programs lack
and no stand-in can take (`async_gpu.h`, `cpuOnly`).

This note began as the plan to finish it. It keeps that plan and what each step came to; the list at the end says
where they stand.

## 1. Classification per entity

Each entity (geometry, instance, material, map, light, light filter, volume, displacement, camera) gets:

| Field | Meaning |
|---|---|
| support | `Fallback` (XPU2 does not render it: the scene goes to MoonRay XPU), `Cpu` (the CPU lane alone), `Both` |
| evidence | the conformance identity: the XPU2 feature and the comparison that verified it (for example `volume.vdb:vs1`) |
| families | the GPU feature families it needs (DwaBase, layers, hair, glitter, toon, subsurface, image maps, procedural maps, curves, points, motion, volumes, light filters, ...) |
| cost | a relative cost per hit on each device, from measured shading times per family |

The rules are the plan builder's admission, made per object so both use one source of truth: the class and attribute
checks, map bindings and their programs, and the GPU capability table (what the GPU programs implement, which is
what `cpuOnly` refuses today, family by family).

A material is classified by the shading families its BSDF tree and map graph use, so a scene with one glitter
material and many DwaBase ones is not judged by the glitter.

## 2. Routing by device

- **GPU programs by family.** The plan: the GPU program built from the families the scene's `Both` entities use,
  the map interpreter split into a function per map type and the families moved into separate modules, so that a
  scene compiles only what it uses. Built so far: nine modules, all linked into every pipeline (Order, step 5).
- **Deferral to the CPU.** An entity classified `Cpu` is in the GPU scene as a stand-in: a bounding primitive (a
  VDB's box, a mesh left to the CPU by the card's budget) or a flag on a light or material. A GPU sample that meets
  one stops and is handed to the CPU lane, which renders that sample whole from its identity (pixel, index, frame).
  Every sample's random numbers come from its identity, so the CPU's result is the one the GPU would have made; no
  path state crosses devices, and the GPU's partial work for it is dropped (its film never sees it). The CPU lane's
  retry queue takes these samples.
- **Cells by suitability.** The work grid's cells start on the device suited to what they see: a cheap first-hit pass
  (the camera rays of one sample a tile) gives each tile the entities it sees first; a tile whose entities are `Cpu`
  or cheaper on the CPU starts CPU-owned. Ownership then follows the deferral rate: a cell whose GPU samples mostly
  defer flips to the CPU (the existing ownership flips, with deferrals counted as the CPU's).
- **Scene mode.** Any `Fallback` entity sends the scene to MoonRay XPU, with the entity and the reason, decided as
  the edit arrives instead of after a failed plan.

## 3. Incremental updates end to end

The router's change set (entities added, removed, changed, and those affected through dependencies) goes to the
renderer with the frame:

- unchanged meshes, tessellations, grids, images and light tables are reused (as today, by signature), and the
  renderer is told which ones changed instead of finding out;
- the CPU's Embree scene and the GPU's acceleration structures are rebuilt per changed mesh (instances: their
  transforms only), not rebuilt whole; today unchanged meshes keep theirs and a changed one is built again, never
  refitted;
- material, light and filter records are rewritten in place where their layout allows;
- the RDLB file is written only for MoonRay's fallback, not on every edit.

## 5 in detail: the GPU program in modules

What the compile looks like now (build 74, OptiX 7.6, optimization level 3): two modules of about 10 MB of PTX each
(uniform and adaptive frames, nearly the same code), compiled in parallel, each one task on one thread for over half
an hour and about 13 GB. Marking the path tracer's big pieces `__noinline__` shrank NVRTC's work and the PTX's largest
function (integratePaths 30.8k to 12k instructions), but not OptiX's: it compiles a module's call graph as a whole.

1. **One program** for uniform and adaptive frames (the launch's adaptive flag): half the compile's CPU and memory,
   the same wall time (done, build 76).
2. **Test builds at a low optimization level** (`XPU2_OPTIX_LEVEL`, its own shader mark): GPU correctness tests
   without the hour.
3. **Families as callables in their own modules.** OptiX compiles each module on its own task, in parallel, and never
   inlines a callable into its caller. A direct callable cannot trace rays (OptiX 7.6), so the split follows what
   traces:
   - direct callables (shading, no rays): the map interpreter (a callable per map family), the material's
     parameters (resolveDwaTree, blendParameters, the hair and glitter blends), the BSDF's sample and eval per lobe
     family (base, hair, glitter, toon), the camera's ray (cameraSampleAt), the material AOVs;
   - continuation callables (they trace): subsurface (diffusion and random walk), volumes (their radiance and
     transmittance);
   - the raygen module keeps the path loop, light sampling and the traces.
   On the CPU the same calls are plain calls. Each module is compiled once and kept in OptiX's cache. Not built
   yet: a scene's pipeline linking only the modules its families use (the indexer's families, step 1), so that a new
   scene compiles at most the modules it adds; today all nine link into every pipeline.

   Done so far, in PTX instructions (whole, build 76 was 238k in one module):

   | Module | Callables | Build 78 | Build 81 | Next (written) |
   |---|---|---|---|---|
   | path tracer | (raygen, misses, hits) | 145k | 60k | 60k |
   | material | a hit's Bsdf, a material's presence | 85k | 85k | 12k |
   | maps | the map interpreter | 57k | 57k | 57k |
   | lights | shapes sampled, intersected, evaluated | - | 12k | 12k |
   | lobes | lobes evaluated, sampled, their albedo | - | 36k | 36k |
   | volumes | volume radiance, subsurface, shadow transmittance (continuation callables) | - | 50k | 50k |
   | DwaBase resolve | a tree's layers blended | - | - | 29k |
   | DwaBase lobes | a resolved material's lobes, glitter | - | - | 51k |

   OptiX at build 79 (four modules, the path tracer 134k): 17 of 19 compile tasks in 12 s, then the path tracer's
   module alone on one thread, past 30 minutes and 25 GB, as the whole program did before: the cost is one large
   module's, so the split continues until no module is large. Two things learned on the way: a module of callables is compiled
   relocatable (`-rdc`), or NVRTC drops its entry points; and with the materials gone NVRTC inlined 34 helpers it
   had kept as single calls (the module grew to 292k), so the big helpers are marked out of line (X2_CALL, now
   defined beside X2_HD in sample_stream.h).

## 6 in detail: where an edit's time goes now

An edit makes the plan again (meshes, grids, images and light tables reused by signature), then the CPU's Embree
scene whole, the GPU's every acceleration structure (GpuLane::prepare built a GAS per mesh, reusing none, until the steps below) and a new
renderer. First steps: the GPU lane and the CPU scene keep each mesh's acceleration structure and uploaded buffers by
its MeshData (the plan builder hands an unchanged mesh's same shared object to the next plan), rebuilding only the
instance structures; the renderer keeps its ownership and lane rate across an edit of the same image size.

## 7. Scheduling: the whole picture first, important parts, rights of passage

What a preview showed before (build 86, the Modo scene of 264 classes at 1280x720, 16 samples): every chunk 4
samples, and a CPU worker finishing a cell before it moved on, so parts of the picture went to 16 samples while the
rest was black, and the whole frame was seen only once a quarter of its samples were in. The grid now (session 90):

- **Progressive order.** A uniform frame's sample ranges grow 1, 1, 2, then the chunk size, and no chunk is handed to
  a device past the least-sampled range of the cells it works without a right of passage (its frontier: its reserved
  cells and the open ones), so the faster device is never held back by the slower one's cells. The frontier moves
  when a range is handed out, not when it is done. The pictures fill the pixels no sample has reached from the finest
  level of a pyramid of averages that covers them (display only, as MoonRay's coarse passes).
- **Important parts first** (MoonRay's, `tools/port_important.py`): the pictures score each cell by the mean difference
  of its pixels' tones from their neighbours'; the cells above the mean stay their owner's (the indexer's choice,
  section 2) and may run a range ahead of the frontier; the rest are open to either device, the most important first.
  Scored at most once a second (without a watch, from pictures made for it alone).
- **Rights of passage.** A device enters a cell the other has reserved when that cannot hold the frame up: the CPU
  when one of its chunks ends well before the GPU would get through its reserved work, or when the GPU has not
  claimed for four launch windows (a latency gap); the GPU when the CPU's reserved work outlasts four of its windows,
  in a cell it would not mostly defer (the indexer's p of at least 0.2). Before the lanes' rates are measured, always.
- **Launches that fill the GPU.** A launch is sized from the GPU's measured rate (about 10 ms of work), the rate
  measured only on launches of 65,536 samples or more. A slow first launch (textures still landing, the Modo scene's
  heavy materials) made the next ones small, small ones were never measured, and the size stuck at a few thousand
  samples, a fraction of the launch's 65,536 threads: the Modo scene ran at 200,000 samples a second. Launches are now
  never below two samples a thread (session 92): that scene 74 s to 20.9 s on the GPU alone, 62 s to 19.3 s on both.
- **Cellular GPU workers.** The GPU's broker takes each launch as shares of 32 workers, each in a cell and moving by
  the same rules as a CPU worker (finish, own reserved cells, open cells, passage; neighbours first). The launch
  itself runs all at once; only where its work comes from is cellular. The outlines show them in their own colour.

## 8. Partial shading

A GPU sample that needs a fine-detail tile not yet resident is finished from the texture's nearest level up that is
on the card (the levels of 128 pixels a side or less always are; since 2026-11-14 the larger ones load on demand too,
and before then levels 1 and up were always resident), its tile
asked for as before. It is provisional: its value goes to the GPU's provisional film, not the film, and a record of
it (pixel, index, pass, missing tile, value) to the host. Either lane renders it again in full: the CPU lane at once
(it has every level in RAM), or the GPU once the tile has landed; its provisional value then leaves the provisional
film, and the full sample enters the film and the AOVs. The pictures show the provisional samples; the frame's end
has none left (audited), so the image stays MoonRay's. A provisional sample is not counted in its adaptive pass until
it is done in full, so the error trees never judge a low-fidelity pixel. A drain (Stop) hands out no new chunks but
renders the provisional samples in full first, then ends the frame. Never in the GPU's pass chain.

Compile time: with partial shading the maps module's OptiX compile went from 10 s to 7, then 34 and 40 minutes, its
PTX the same size each time, whether the coarser read was a retry loop, inline in each texel fetch, or a direct
callable. What those builds shared: OptiX calls in the map callable (optixGetLaunchIndex for the thread's mark, then
optixDirectCall). The textures now carry the thread's mark from where the raygen's thread is known, and the sink reads
a parent texel as a plain function (session 94).

## 9. Material-coherent shading on the GPU: ruled out

The Modo scene above, at 640x360 on the GPU alone: 1.1 s with no bounce, 6.4 s with one, 12.6 s with four; its
subsurface makes no difference. Its 264 classes carry 489 map nodes, and a bounce ray meets any of them: a warp's
threads then run their different materials' maps one after another. MoonRay XPU queues hits by material and shades a
queue at a time (on the CPU); XPU2 is to do the same on the GPU: a bounce's hits written out, sorted by material, and
shaded in order, with the path's state in memory between the stages (a wavefront), exactly as the megakernel shades.

On hold from 2026-10-25, then ruled out on 2026-11-01: the GPU lane stays one kernel, with no wavefront in any
form, its simplicity being what makes it work. Why it was held: those timings came from the launches that did not fill the GPU (section 7). With full launches
(session 96, the same scene, 640x360, beauty only): depth 0 1.24 s, 1 3.43 s, 2 4.72 s, 4 5.01 s; a bounce costs 1.8x
the first hit, not 5x. And the scene has two materials (its layer gives each of its two meshes one layered subsurface
material; the 489 map nodes are inside them), so sorting by material would group threads into at most two sets. The
GPU profile (XPU2_PROFILE: rays, shadow rays, materials, presence, volume crossings, the rest, as shares of the
samples' clock ticks) is to say where a bounce's time goes before anything is built; a scene of many materials is to
be profiled too. The profile (session 97, 640x360, GPU only): shadow rays 68% of the samples' clock ticks at depth 0
and 55% at depth 4, rays 4% and 16%, materials 9% and 11%, the rest 20% and 17%. Sorting by material could reach a
tenth of the time at most: on this scene the lights' shadow rays are the work (two lights, several samples a hit).
Where a sample would stop to be sorted: after the trace of a bounce ray, before its volumes and
shading (the loop-carried state: the pending stack, top, radiance, alpha, the Cryptomatte marks and events, the AOV
values, the backend's texture-miss flag; the camera and time are made again from the sample's identity).

## 10. Shadow rays: a bounce stands for its BSDF sample's shadow ray

What can be cut without changing MoonRay's estimator: not the light samples, the BSDF samples, their weights or a
Russian roulette (each changes the picture's noise); shadow rays of a sample with no contribution are skipped already,
as MoonRay skips them. A BSDF sample that reaches a light and goes on as a bounce traces two rays the same way from the
same point: the shadow ray, then the bounce. The bounce's nearest hit answers the shadow ray's question (occluded
exactly when it is nearer than the shadow ray's end), so the light's contribution is held on the bounce (Pending::held)
and settled when it is traced, in both lanes. Not where the two could differ: presence shadows, ray termination
lights, shadow linking, a minimum shadow distance, a toon shadow origin, volumes, or a bounce type whose occluders are
not the shadow rays' (Config::shadowReuse, from the meshes' visibility; XPU2_SESSION_SHADOW_REUSE=0 turns it off).

The Modo scene (session 98, 640x360, GPU only, beauty): shadow rays a sample 12.21 to 6.01 (light samples' 5.28,
BSDF samples' 6.93 to 0.73), rays for hits 7.20 either way; 5.01 s to 4.76 s. The bounces got dearer: shadow rays went
from 55% of the samples' clock ticks to 38%, rays for hits from 16% to 28%: a shadow ray traced the same way just
before had brought the acceleration structure's nodes into the caches. Full size, both lanes, every output: 19.8 s to
18.7 s. The pictures with and without it agree to rounding (21 outputs within 0.0005, mean ratio 1.0000).

The GPU round on session 98 found one place it did not: a bounce that meets a surface of partial presence goes on
through it as a copy of itself, and the copy settled the held light a second time (sw-textures, presence maps: block
error 0.0033 to 0.0116, mean ratio 1.0007). The light is settled at the first surface the bounce meets, where its
shadow ray would have stopped (presence shadows off: a shadow ray sees no presence), and the ray going on through it
holds nothing (session 99).

## 11. Sampling generations: one sampler for uniform and adaptive

Asked 2026-10-25: in uniform renders the plain background got as many samples as the dragon, where they could have
gone; and one generational sampler in place of uniform and adaptive. Every XPU2 frame now runs by the cellular
generations (async_adaptive.h Cellular); the scene's sampling mode picks only when it ends.

- Uniform (cpu::Plan::sampleBudget, cpu_scene.h): every pixel is seeded with an eighth of its samples (16 at least);
  the seed's steady rate (its passes after the first, which go out together) prices uniform's samples as uniform's
  time. Where the first pass ended past half way to the seed's end (its texture tiles still loading), that time says nothing,
  and all the seed's samples over all its time price it: the car, at 16 a pixel, had stopped at 10.7 after 64.9 s, at 100%
  from 35 s; now 18.9 in 111 s at the same rate, past 16 because the seed's rate includes the first tiles' loading. Each generation
  after, the target is the error every tile would come down to if the samples that time left
  buys, at the last generation's rate (uniform's where the seed's passes ended together), were spent (a tile's error falls as the square root of its samples); tiles above
  it sample the next pass, the furthest above first if the pass would buy more than the time left. The frame ends when
  the time is up, at most twice uniform's samples and 16 times its samples a pixel. spp stays uniform's (ray
  differentials, progress). Not with a pixel sample map, a bake camera, or at 16 samples a pixel or fewer.
- Adaptive: as before, its target error, its min samples the seed and its max the most.
- A tile's two halves over the tile's light (Halves, Cellular::judge; 2026-12-27). A pixel's error is over the root of the
  light its own samples found, so where light is seldom found (a lens's haze, a narrow hood over it, a soft shadow) a pixel
  that has missed it reads clean, up to three times too clean on the dark parts of a coffee maker's picture: tiles stopped by
  luck beside others at 100 samples, and a denoiser kept them as black squares. So a tile is judged as a whole too. D is the
  sum over its pixels of the squares of how far the even samples' mean is from the odd ones' (luma), A the sum of the
  pixels' luma: sqrt(n D / A) is the tile's noise at one sample, which does not fall for want of light. At n samples
  the tile's error is at least .798 (an even spread's mean size over its root mean square) times that noise over sqrt(n), the
  noise averaged over the 3 x 3 tiles about it (one tile's own reading is a guess from 64 pixels) and never under .7 of the
  tile's own. The mean of the pixels' errors stands where it is larger: it judges the bright parts, as before. A half's mean
  counts for no more than white, or a spark no samples would settle took them all.
  That picture (800 x 1000, Halt at Noise 40), its films at 5 to 71 samples a pixel run through the rule and held against
  256: an 8x8 block's light was off by 48 to 122 ten-thousandths in ten parts of it, now by 45 to 56; 915 blocks of 12,500
  had half the samples of neighbours like them or fewer, now none; 27.5 -> 35.0 samples a pixel. Forty-seven made pictures
  at the same setting: 25.5 -> 27.0 samples, 74 -> 70. Dearer: strong rare sparks on a dim wall, 16.8 -> 37.9.
  It took the place of three questions put to a tile's lit pixels on 2026-12-26 and -27 (has it found its light yet, by its
  neighbours' chances of light, beside brighter tiles, under a glow), each of which knew one way of missing light.
  The films come to the host with every generation for it, the card alone included: 68 bytes a pixel.
- The two halves (pairPlace, async_integrator.h, 2026-12-27): a pixel's error is its even samples against its odd ones, as
  MoonRay's. The Sobol sequence puts every second point into the same half of the pixel, so at a level edge or a slope the
  halves differed for good: an edge's tile took all the samples it may (256 where 8 do), and the noise read there stayed
  (60 against a true 15 after 32 samples). The two samples of a pair now change places by chance. The set of samples is the
  same one, so a picture of an even number of samples is too; what the halves say falls as the root of the samples and is
  never less than what a pixel is off by (test_xpu2_halves.py). The path tracer's program compiles anew.
- Both, with a GPU: the CPU lane takes chunks too (open cells, 4 samples of a tile: milliseconds, so no generation waits
  on it), and a pixel's error is worked out from the samples of both (Adaptive::judged, adaptive::jointError): the card's
  sums, odd sums and counts cross with its errors, 68 bytes a pixel, which takes no time that shows (a scene at 1920 x 1080
  and at 3840 x 2160). Until 2026-12-27 the lanes' own errors were pooled by their counts, sqrt(nG^2 eG^2 + nC^2 eC^2) / n.
  Where one lane alone has found a pixel's light that reads as little as half of the error, for the lane's is over the root
  of its own light, not of the pixel's: the coffee maker above had 136 dark blocks with both, 94 with either alone.
- Test switches: XPU2_SESSION_UNIFORM_BUDGET=0 (exact uniform, for the rounds against MoonRay's uniform renders),
  XPU2_SESSION_ADAPTIVE_CPU=0 (the GPU takes every adaptive chunk), XPU2_SESSION_ADAPTIVE=trees (MoonRay's trees).
- The kit's render settings (the XPU2 Sampling group, scene_settings.py): Generation Samples (a pixel on average; 0:
  Pixel Samples squared), First Look (0: an eighth, 16 at least), Halting Rule (as long as uniform would take, or
  exactly the samples), Halt at Noise (Target Error's units; 0: none), Most Samples (0: 16 times the average), CPU
  Workers. A preview's scene carries them as UserData("/modo/xpu2/generations") {2, on, samples, spend exactly, noise,
  first, most, CPU, realtime} (rdla.py; MoonRay leaves it alone; never in a final render's), which prepare reads
  (cpu_scene.h). Form 2 says they rule: a scene's adaptive sampling is then MoonRay's alone (form 1 left an adaptive
  scene its own minimum, maximum and target error). The session's log says what a frame got ("XPU2: generations:
  first ..., most ...").

His dragon scene at 640x360, display error (8-bit RMS) against 1,024 samples a pixel:

| | time | picture | noisiest quarter | calmest half |
|---|---|---|---|---|
| uniform, 64 a pixel | 17.5 s | 3.96 | 7.20 | 0.20 |
| generations, 64 | 18.5 s | 3.45 | 6.20 | 0.46 |
| uniform, 256 | 68.6 s | 1.80 | 3.28 | 0.07 |
| generations, 256 | 72.5 s | 1.47 | 2.60 | 0.29 |

At equal samples (the first build) generations took 67% longer: the dragon's samples (subsurface, rough transmission)
cost several times the walls'; uniform's distribution run through generation passes costs only 5% more than uniform
(the waits between generations), hence the time budget. The CPU lane rendered 5.4% of the samples (uniform: 2.4%).
Against MoonRay's uniform references (gl-base, sw-textures, cut-front, pt-static) every block error is within the noise
floor and the mean ratios are as before. A scene whose samples get cheaper as it goes (sw-textures, its textures
loading) ends earlier than uniform would (11.2 s for 14.9 s).

## 12. Scene preparation

His dragon scene (a displaced PolyMesh, 8.4 million vertices after MoonRay's tessellation) took 14.3 s from the scene's
arrival to "scene ready", and every edit (a camera moved) as long again. The session's log now says where it goes
("XPU2: prepared: ...", "within the plan", "tessellation: ...", "GPU scene prepared"):

- 3.4 s were need()'s messages, made for every one of 33 million tessellated indices (o.getName()+...) though used only
  on failure: X2_NEED makes them on failure alone, in the twenty loops over a mesh's elements.
- Reading the tessellation (3.8 s with the checks) and the polygon mesh (1.2 s) one element after another: in parallel
  (parallelRange; the mesh in two passes, which halves of each face make a triangle, then each face's triangles where
  the ones before it end, the same order). xpu2_geom.dll's buffers after MoonRay's tessellation over TBB (0.6 s to
  0.13 s). The rendered picture is the same to the bit (session 105 against 115).
- MoonRay's own tessellation is 5.2 s of what is left (its displacement about half, over 12 threads at about two busy).
- A displaced mesh MoonRay tessellates was never kept across edits (!objectDisplaced): now kept while the mesh, each
  part's displacement and its maps through and through (deepSignature), which displacement is whose and polyvertices
  stay the same; the CPU's Embree scenes are taken over where no mesh changed (CpuScene::sameGeometry).

First preparation 14.3 s to 9.6 s; a camera moved 9.7 s to 0.21 s; a displacement edited (its mesh alone tessellated,
the CPU scene built again) 1.7 s. A frame after a camera move on kept geometry against a fresh one: block error 0.0006,
mean ratio 1.0000 (MoonRay tessellated in the first camera's render space).

## 13. Realtime

The kit's preview window has an RT switch beside the engine (MoonLightIPR, or MoonRay where XPU2 renders the
preview); Render renders once. With RT on the preview follows the scene at the realtime preview size, and the
generations' UserData carries realtime (its ninth value, cpu_scene.h):

- A camera moved alone (Scene::onlyCameraDirty) keeps the plan, the CPU scene and the GPU's scene: cpu::updateCamera
  makes the camera and render space again and the GPU gets its configuration (GpuLane::updateCamera): 0.1 ms, where
  preparing took 0.21 s. A scene with adaptive tessellation, light filters, a pixel sample map or a bake camera, or
  whose shutter changed, prepares as before; a mapped volume's settings are worked out again at the new place.
- A realtime frame is the GPU's alone, with launches sized to about 15 ms of the GPU's rate across frames (rateHint), and
  its pictures every 33 ms.
- Every realtime frame XPU2 draws itself starts coarse, at rest, after an edit and in a drag (motion blur, a \*dwVintageCamera (\* a class proposed for
  MoonRay, not DreamWorks' own), or
  XPU2 as XPU2 RT's engine; Rhea draws the others) (2026-12-27): the first generation goes over the view in
  three passes, one pixel in each 4 x 4, then the others of one in each 2 x 2, then the rest (`firstLevel`,
  `RenderOptions::coarseFirst`). The first picture waits for the first of them, half a second at most; a pixel without a
  sample shows the one of its block that was sampled first (`sampled`, xpu2_session.cc); a step is stopped once a picture of it
  is out and a newer one waits. Before, a step's first picture had samples in 2 to 8% of the view, or none, and it was the
  only one; a frame at rest had them in 14% after 0.9 s, where it now shows the view whole after 0.14 s and every pixel of it
  after 0.34 s (a field of boxes, 1920 x 1080). Where the whole first sample is a matter of an instant (640 x 360 of it) the first
  picture has it all already, and nothing coarse is seen. XPU2_SESSION_STEP_COARSE: 2 is this, 1 a drag's steps and their release
  alone, 0 none. (An earlier start, a quarter of the pixels then the rest, flashed as scanlines before it settled and is off since
  2026-10-30: XPU2_SESSION_RT_SPARSE=1.)
- Through a \*dwVintageCamera whose lens parts the colours (lens_dispersion) a ray has one of the three, at three times its
  light: a coarse picture was made of red, green and blue blocks. A drag's steps trace every ray through the glass as the middle
  colour sees it and give it all three (`lenstrace::Table::rays`, `cpu::lensRays`, `Plan::plainLens`; MoonLightIPR's steps too,
  scene_loader.cpp); the release parts them again, also where nothing else moved. XPU2_SESSION_STEP_PLAIN_LENS=0 leaves the
  steps as the release. And in every picture on the way, a pixel with one to three samples shows the colours it has at their
  own light and takes the others from the nearest pixels that have them (`Renderer::joinColours`). In realtime every
  pixel's colours are weighed by the samples that had them, the finished frame's too: of four samples one colour has two, which
  was red, green and blue grain on a plain wall (noise in the smoothest fifth of the coffee maker's picture without a hood 0.050
  instead of 0.083, at 18 samples a pixel). Other frames' film, and so their finished picture and what is saved, is not touched
  (docs/DECISIONS_BACKLOG.md, 14).
- The pictures of XPU2's own frames are made on a thread beside the feeder, as Rhea's are (`picturesAside`), at most four a
  second between passes, but for a drag's step, which ends with its picture; XPU2_SESSION_RT_ASIDE=0 makes them on the
  feeder's, where the card waits for each. Their memory is kept from frame to frame (`PictureRoom`), and the film's arrays
  are zeroed as they are first used (`ZeroPages`). A field of boxes at 1920 x 1080 (RTX 3090): a drag's step 0.38 to 0.14 s
  (set up 12 ms, samples 65, the picture's copy 6, making it 21, handing it on 2, stopping 11: XPU2_SESSION_LAUNCH_LOG=1
  prints these for each frame); at rest with 8 samples a pixel 13.2 to 9.6 s, with a film looked through (16 samples) 23.7 to
  17.7 s. The files a render writes are the same.
- Not used by the 0.5 kit, which under XPU2 offers no Denoised Beauty in realtime and writes no guides for it
  (`panel.py` `_offer_denoised`, `denoising.py`); the session keeps the capability, and the measurements below are
  its record. Pictures with Denoised Beauty chosen are denoised in the session (RealtimeDenoiser, on a thread of its own): OptiX's
  denoiser (GpuLane::Denoiser, its HDR model on a stream of its own at the highest priority) with the kit's guides, the
  albedo denoised on its own first (as the kit's "Denoiser cleans its guides first"; this dragon's albedo differs from
  sample to sample) and the normals in camera space. A picture some of whose pixels have no sample yet is denoised at
  half its size and shown at its own: filled from their neighbours, those pixels read to OptiX as detail, and it left
  such a picture all but as it was (a mean change of 0.0001 against 0.03 once every pixel had a sample). The frame's
  last picture is denoised too, and the kit keeps it as the frame's until its own denoiser makes one from the files.
  Open Image Denoise on the CPU was tried first: 0.24 s for a 640 by 360 picture at its fast quality on six cores, and
  as long again for each guide it cleans. (From 2026-10-29 to 2026-12-27 every such half-size picture but a session's first
  was enlarged twice: striped, and of the wrong part of the view. A coarse start's first picture is denoised at a quarter,
  each size with a denoiser of its own: setting one up anew took 0.5 s. At 1920 x 1080 a drag's step is out in 0.3 to 0.4 s, and
  a frame of 16 samples at rest takes 19.6 s where it took 80.)

His dragon at 640 by 360: a camera move's first picture 125-160 ms after it arrives, raw; denoised 195-300 ms, OptiX
taking 65-70 ms while the path tracer has the GPU (5.5 ms on its own), the half-size pictures included. Diagnostics:
XPU2_SESSION_RT_GUIDES (clean, raw, normal, none), XPU2_SESSION_RT_SHOW (color, albedo, normal: the denoiser's input
shown), XPU2_SESSION_RT_DEBUG (each picture's intensity and change), XPU2_SESSION_RT_DENOISE=0, XPU2_SESSION_RT_PRIORITY=0.

Added 2026-10-27: **realtime's textures at most 1280 pixels a side.** A realtime plan reads each texture from its first
mip level no wider or taller than 1280 (`texture::Pyramid::view`, `XPU2_SESSION_RT_TEXTURE_SIDE`, 0 = whole); what the
plan works out from textures (displacement) still reads them whole, and other plans are unchanged. On the car at
960x540: fine-detail tiles sent up 137,404 to 8,368 (2.8 GB to 206 MB of the card), the card's peak 17.9 to 14.6 GB,
the session 11.3 to 10.0 GB. The frame took as long (about 59 s): realtime's GPU is underused (570 launches of about
15 ms, the CPU a third of the samples), which is what to work on next.

## 14. His Modo scenes (9 Spheres, Dose, Interior) and the Source Overrides

Recorded at the time: exported headless with the test kit then installed (modo_cl, test-results/xpu2-cl), each was
refused before drawing:

- A displacement on fur (9 Spheres): MoonRay displaces meshes alone (PolyMesh, OpenSubdivMesh); on curves and points it
  is now left out as there, not refused.
- Fur again, 2 November (9 Spheres): `meshHasMotion`, asked of every geometry since the preparation's speed-up (34332c0), read
  mesh motion lists `ModoFurGeometry` does not have, and threw. It reads only the lists a class has.
- A procedural layer (9 Spheres): `ModoProceduralMap` is newer than the reference runtime, so its scene did not load, and it had no
  map node. It has both (`build_session.py`, `shade_mapnodes.h`). 9 Spheres from a fresh export of the 0.5.2 kit: 67 s at 1280x960
  and 16 samples, no fallback.
- A signed texture (−1 to 0.74, a displacement map): texels below zero are kept (host_texture.h, texture_core.h's
  texel), as MoonRay's sampler keeps them; non-finite ones are still refused.
- Named UV sets (Dose, Interior): ModoTextureMap's modes 12 and 13 read uv_name's primitive attribute and
  modo_primary_uv, moved by st's offset along the set's st derivatives (primPartials), or uv_affine where the geometry
  gives none (a subdivision surface, State::subdivision), as ModoTextureMap.cc does; a hit without them gives the
  neutral result. The keys follow the map's attributes (map_admission.h).
- Far coordinates (Interior: u −1068, a set tiled a thousand times): beyond ±1024 repeats they are wrapped into the
  first (clamped near the edge for a clamped texture) rather than refused; nearer ones as before.
- Interior's displaced triangle meshes (XPU2's own displacement, mesh_displacement.h): each vertex over the machine's
  threads (12.3 s to 3.7 s), and kept across edits as MoonRay-tessellated ones are (displacementKey "triangles:N").

Against MoonRay's vector renders at reduced size, 64 samples a pixel, uniform: Dose (400 x 500) mean ratio 1.0006,
9.1 s against 46 s; Interior (512 x 340) 1.0003, 51 s against 193 s; 9 Spheres (640 x 480) 0.9993, 183 s against 177 s
with ball8's displacement off in both. MoonRay renders 9 Spheres black: ball8's displacement (a subdivision sphere
displaced through a named UV set's AttributeMap) engulfs the camera; XPU2 draws the sphere in place. 9 Spheres is slow
in XPU2 because ball6's absorption volume is textured (FamilyVolumesMapped, not in GpuFamilies): 3.6 million of its
19.7 million samples go to the CPU.

Source Overrides: XPU2 follows the toon terminator and albedo, Cryptomatte volumes, fog alpha, lights seen by the camera in light outputs (`MOONRAY_MODO_CAMERA_LIGHT_LPE`), opaque alpha,
transmission roughness and USD specular; counts each Cryptomatte sample once by construction (no shared flag to race);
the scene-level ones (display filter inputs, toon lines apart, light motion) arrive in the scene. Low-latency rendering
(async::lowLatency, from the process's priority class the kit lowers, or XPU2_SESSION_LOW_LATENCY): no thread raised
above the process's priority (the GPU feeder and the trees' pool give way to Modo) and a CPU thread left free besides
the feeder's. Realtime's guide cleaning follows "Denoiser cleans its guides first" (MOONRAY_MODO_DENOISE_CLEAN_GUIDES).
Diagnostic: XPU2_SESSION_DEBUG_FAILURES names the CPU lane's first failed shadings and texture lookups.

## 15. Textured volumes on the GPU, the texture cache's budget, displacements' attributes

- **Textured volumes.** A mapped BaseVolume whose maps give its attenuation alone (9 Spheres' absorbing ball6) has its
  extinction baked into a dense grid; the GPU now holds those grids (LaunchParams::volumeGrids, the NanoVDB ones left
  null) and samples them as the host does (the nearest voxel, volume_grid.h), and volume::gpuRenders is the one rule
  for what the GPU renders and what it defers (VDB, mapped colour, emission or anisotropy still go to the CPU lane).
  FamilyVolumesMapped joins GpuFamilies. His live 9 Spheres preview (1280 x 960, 16 samples): unfinished after 400 s
  with 5.2 million samples deferred and the GPU idle from 90 s on, now 104 s with none deferred.
- **The fine-detail cache's budget** (GpuLane::fineBudget): what the scene's level-0 tiles need, up to the card's free
  memory less a fifth of the card (1.5 GB at least) for the frame and Modo's viewport, never below 256 MB, measured at
  each preparation (XPU2_SESSION_FINE_BUDGET_MB fixes it); was 512 MB. The allocation cap is the card's own memory
  where it exceeds 20 GB.
- **Displacements read the mesh's primitive attributes.** MoonRay fills a displacement's state with what its
  displacement's attribute table asks for; the proxies XPU2 displaces through had none, so a named UV set read in a
  displacement read nothing and 9 Spheres' ball8 moved evenly. xpu2_geom.dll now gives each displacement a table of
  the control mesh's attributes and hands their values to displaceWith (X2SubdDisplaceAttrFn), whose state holds them
  as the hit's, without st derivatives as MoonRay's displacement state (subdivision and PolyMesh both).
- **Test with the kit's Source Overrides.** Run without its environment, an image without alpha reads alpha 0 (not
  MOONRAY_MODO_OPAQUE_ALPHA's one): ball8's displacement divides by that alpha and engulfs the camera, and MoonRay and
  XPU2 both render 9 Spheres black. compare.py takes --env for both renderers. With the kit's overrides, at 640 x 480
  and 64 samples a pixel: 9 Spheres 64 s against MoonRay's 176 s (mean ratio 0.9997), Dose 9.5 s against 43 s (1.0006).
- **Pinned host memory follows the machine.** His Dose preview (1600 x 2000, 26 outputs, adaptive) fell back with
  "GPU staging/residency budget": the frame's pinned readbacks outgrew a fixed 2 GB, and MoonRay XPU, rendering in
  XPU2's place, left the can out (MoonRay XPU's own doing). The pinned cap is now a quarter of the machine's memory,
  between 2 and 16 GB (GlobalMemoryStatusEx), and the refusal names the memory and its use. Reproduced from his live
  preview scene (its text, with a binary file of identical fingerprints written headless), it renders whole.

## 16. The tessellation handler: geometry by device, levels and their cache

Added 2026-10-26 (sessions 143-151).

Memory had a failsafe (the session's job-object ceiling, a geometry budget from free RAM and the card) but no answer
for a scene whose geometry is honestly large. Textures are streamed by level; geometry cannot be, the same way: a
coarser level changes what a ray hits (silhouettes, contact, displaced detail), not only how sharp a lookup is, and a
ray finds only what its acceleration structure already holds. So the handler distributes whole meshes and keeps
MoonRay's own levels, and the image stays MoonRay's.

1. **Estimate before tessellating** (done, session 144). A displaced mesh MoonRay tessellates uniformly is sized from
   its faces and mesh resolution (about r x r times its triangles, 18 bytes a triangle with its share of vertices)
   before its tessellation runs: one the machine cannot hold is refused at once (a 4.5 M-triangle tyre at resolution 8:
   2.8 s, where the budget check after tessellating took 30 s).
2. **Route by device** (done, session 144). Two budgets: RAM's refuses the scene (geometryBudget), the card's routes it
   (gpuGeometryBudget, cpu::routeMeshes). Past the card's, the largest meshes' data (a shared instance's once) is left
   to the CPU lane alone (Mesh::cpuOnly): on the GPU a stand-in box, a sample that meets it rendered by the CPU from its
   identity. Forced on the displaced-tyre test scene (every tyre the CPU's): display error 1.16 against MoonRay, as
   before; the 1.24 GB scene the card refused now renders.
3. **MoonRay's adaptive tessellation.** MoonRay dices by the dicing camera where adaptive_error > 0 (OpenSubdivMesh,
   PolyMesh); XPU2 tessellates through MoonRay's code, so it has the same rule and the same image. The kit can map
   Modo's displacement rate to adaptive_error, so both renderers make far less geometry where the mesh is small on
   screen. Done (session 145, kit render setting Adaptive Displacement, pixels, 0 = uniform as before; an object's own
   Subdivision Screen Error wins; instances stay uniform, MoonRay tessellating a shared reference once): a displaced
   polygon mesh is camera-dependent in XPU2 as a subdivision surface was (a camera move tessellates it again). Four
   displaced tyres at resolution 8: 351 MB of geometry uniform, 7 MB at 2 pixels; XPU2 24.1 s to 14.9 s, MoonRay 13.1 s to
   7.8 s; the same display error against MoonRay either way.
4. **A cache of levels.** Tessellations kept on disk by mesh signature, displacement key and level (a mesh resolution,
   or an adaptive dicing camera's bucket), so a scene opened again, a session restarted or a camera returned to reuses
   them instead of tessellating again. The routing sees whichever level the scene uses. Done (sessions 145-146:
   geometryKey, loadGeometry, saveGeometry; %LOCALAPPDATA%/MoonRayForModo/xpu2-geometry, 20 GB, written on threads the
   session joins before it ends): the 32 M-triangle displaced tyre's second session read 1.46 GB in place of tessellating,
   meshes and tessellation 11.2 s to 0.83 s, the scene ready at 4.3 s in place of 16.2 s, the picture the same (oiiotool
   diff PASS). The key holds the tessellation DLL's size and time: a new build makes its own. It also holds each
   texture file's size and time, read once while the session leases the file (texture::File::stamp) and the DLL's
   once a process: read again for each mesh piece, they took 18-30 s of Sponza's preparation (382 pieces, 184 textures,
   2026-11-18), cache hit or not.
   Packed since 2026-12-30 (`kept_meshes.h`, `packed_runs.h`): a hard disk took ten seconds for the AC Cobra's 806 MB. Each
   array goes in runs of 4 MB (zstd at its quickest, with its checksum), as it is or with its numbers' bytes sorted, whichever
   leaves less of its first megabyte: what stands at triangles' corners packs best as it is, what stands at vertices sorted. One
   thread reads a file, and whichever has nothing else to do unpacks a run. The Cobra's take 313 MB, Sponza's 96 of 357; the
   tessellations and their keys are the same as before. The Cobra's first picture in Modo's window, realtime switched on six
   seconds after the scene was open: 16.4 s to 9.2 with nothing of it in memory, 5.5 to 5.6 with all of it there. A file kept
   before is read as ever, and packed while the session rests (atRest: a second after its picture is done, until a command
   comes). A session that ends writes what is left as it is, so that it ends no later than it did. A packed file ends with its
   magic number once more: one cut short, or left with noughts by a machine that went down, is let go of and its mesh made again.
5. **Tighter stand-ins.** Done as boxes round runs of 128 of the mesh's own triangles (session 145), not an inflated
   coarse level: an offset shell is hard to make enclose a displaced surface everywhere (open edges, negative heights,
   subdivision bulging past its cage), and a ray slipping through would lose a hit; every triangle is inside its box.
   Forced routing on the displaced tyres: 56.9 s to 48.4 s, the same picture. Superseded plan:
   **Coarse levels as stand-ins.** A cached coarse level, pushed out along its normals by the displacement's largest
   height so that it encloses the fine surface, in place of the box: far fewer GPU samples handed to the CPU for a
   mesh left to it, the CPU still rendering each on the full mesh.

Checked: the card's 11 GB peak on the routed scene was not the deferred samples' queue (a fixed ring of 4 M entries in
pinned host memory); the lane's own device memory was 2.2 GB, the rest the driver's around launches and builds.
## 17. Scene preparation, second round: textures on demand, the canonical copy held once, geometry in memory

Added 2026-10-26 (sessions 152-156). On the car scene (Lamborghini, small overlay, 1 GB of geometry) a preview took
32 s from the scene's arrival to "scene ready". Most of it was the same gigabyte copied again and again, and every
texture decoded whole before the first sample. The image is unchanged by all of it: CPU-only and GPU-only renders
against the build before are 0.00 display error, and a live edit (200 texture opacities changed during a render)
gives the same two frames as the build before.

1. **Textures' finest level on demand** (`host_texture.h` `Pyramid::loadTile`, `texture_core.h` `Mip::load`). Levels 1
   and up are still decoded as the scene is prepared; level 0 starts with no pages, and a page is decoded, through a
   shared OpenImageIO ImageCache, the first time a lookup or the GPU's tile cache asks for it, with the same values
   the whole level gave. The GPU's tile cache decodes the tiles it is asked for side by side before it sends them up
   (`async_gpu.h`, `commitTiles`). Texture pyramids 18.4 s to 5.0 s; the session's RAM 12.3 to 10.1 GB; the first
   frame's render a little longer (2.8 s to 4.3 s) as tiles are decoded while it runs; the finished picture 54.2 s to
   38.9 s. `XPU2_SESSION_EAGER_TEXTURES=1` decodes every level at once, as before.
2. **The canonical copy held once** (`../rdl_scene_index.h`, `../indexed_scene.h`, `canonical_session.h`). Vectors whose
   values lie in memory as their codec writes them (whole numbers, floats, RDL's vectors and colours with no padding)
   are encoded and decoded as one block, the same bytes. The index keeps an attribute as captured, once
   (`SceneIndex::same`, `Buffer::ready`), with the capture's bytes moved in rather than copied (three copies of each
   byte before). The replica as an RDLB file, which nothing read, is no longer written (`XPU2_SESSION_CANONICAL_FILE=1`
   writes it). Capture 4.2 s to 0.8 s, index 3.5 s to 1.9 s, replica 4.2 s to 1.3 s, the file's 10 s gone; the session
   1.4 GB smaller.
3. **The geometry's binary scene in shared memory** (`xpu2_session.cc`, `readBinaryMemory`). The host may name the RDLB
   it hands over `modo-memory-rdlb:<length>:<name>`, a mapping it holds, which XPU2 reads as MoonRay reads the file
   (`BinaryReader::fromBytes`). The gigabyte no longer goes to the disk and back; XPU2's own load was only about 2 s,
   so what it saves is the host's write. The reference renderer is still handed the file.

The car's "scene ready" went from 32 s to 19.2 s. What is left: the plan's meshes and materials (about 7.5 s), its
objects (3 s) and texture pyramids (5 s).

## 18. Visibility-first geometry (2026-11-26)

The user asked for "a form of just in time rendering for geometry": what the camera sees at full detail first,
everything else as stand-ins, the rest refined while he looks, the final picture XPU2's exactly. Built on the coarse
first pass (`coarse_geometry.h`, ASYNC.md "First load"), in `visibility_first.h`, `cpu_scene.h` (`Limits::fullDetail`)
and `xpu2_session.cc` (`RefineJob`, `startRefining`, `takeStage`, `promoteSeen`). Host code alone: no GPU program changed.

1. **Visible.** Once the coarse plan is on screen, 32,400 camera rays (one every 4 pixels each way at 960x540,
   `XPU2_SESSION_VISIBLE_STRIDE`) are traced on its CPU scene, 7 ms over six threads; the geometries their first hits
   meet are the ones in the frame and not behind anything.
2. **Stand-ins.** The refine job makes a plan of its own first: a coarse plan whose seen geometries are tessellated as
   the full plan's (`Limits::fullDetail`; the coarse tessellation switch is set per geometry, the tessellation cache read
   and written for them), the rest the coarse plan's stand-ins taken over as they are (a coarse mesh may be reused by a
   coarse plan, and is not made lighter again). The frame takes it in as it takes the coarse plan (`takeStage`: the
   renderer and the card's scene made again, the camera moved meanwhile applied), its pictures held until they are as
   far on as the coarse pass's (`hideBelow`).
3. **Refined.** The full plan is then made from that plan (its full-detail meshes kept), and the frame renders on it
   from its start, as after the coarse pass: neither plan's samples reach the film. A camera moved before the full plan
   is begun casts again on what renders then (`promoteSeen`); stand-ins it newly sees get another such plan first.
   A drag's steps now start the job as well (it used to wait for the release).

Skipped where it cannot pay: when no stand-in is seen or every one is (the full plan straight away), and in every scene
the coarse pass skips (`Scene::heavyTessellation`: under about 2 M tessellated triangles, plain meshes).
`XPU2_SESSION_VISIBLE_FIRST=0` turns it off.

Found on the way: MoonRay hands each thread its update-phase state by the order it first asks (as many as its TBB
threads, then four more, then its assertion ends the process), and oneTBB lets its workers go with the last thread that
used them. The session tessellated from threads that come and go, so the shipped XPU2 ended (0xC0000409,
`getFrameUpdateTLS overflowIdx < MAX_OVERFLOW_POOL_SIZE`) on a scene of four displaced subdivision surfaces at its first
displacement edit, and at its coarse first pass's full plan. xpu2_geom.dll now tessellates on one thread of its own for
the process's life (`onGeometryThread`; `XPU2_GEOM_THREAD=0` on the caller's, as before), which keeps TBB's workers too.

Measured on a test scene (twelve subdivision spheres at resolution 48, 11.9 M triangles, four displaced; three in view,
three behind a wall, three behind the camera, three off to the sides), XPU2 RT with Rhea at 960x540, from the scene's
arrival: first picture 0.9-1.0 s either way; the camera's geometry at full detail 2.2-2.4 s (before: only with all of it,
4.4 s); all of it 4.6-4.9 s (4.4 s before: one plan more, its CPU scene and card upload); the frame at rest 23.4-24.7 s
both. The pictures at rest are the same to the bit as with it off, after a camera move during it, after a drag, and
after displacement edits (against a fresh session). Test files: test-results/xpu2-visibility-first.

Follow-ups (2026-11-26, test files test-results/xpu2-followups):

- **Gated on the tessellation cache.** With a warm cache the coarse pass made everything at full detail later than the
  full plan alone (the plan coarse, then a visible-first plan, then the full plan, each with its CPU scene and upload). A
  coarse plan now reads the cache as the full plan does (`coarseCacheGate`, cpu_scene.h): a mesh found there at full
  detail is kept so (not made lighter), and where it held every mesh the plan would have made coarse, the plan is the
  full plan and no coarse pass is rendered ("coarse first pass left out"). A cache miss is tessellated coarse as before,
  and not written. Plain meshes are read from the cache in a coarse plan too (the same data; made lighter after).
  `XPU2_SESSION_COARSE_CACHE_GATE=0`: as before. The test scene, warm cache, XPU2 RT with Rhea: everything at full
  detail at its first picture, 2.0 s from the start (6.5 s with the coarse pass, visibility first included); the frame
  at rest 15.1 s instead of 18.0 s. GPU-only final pictures (XPU2_SESSION_MODE=1) the same to the bit as the staged
  runtime's, with the gate off, and cold.
- **And where nearly every mesh is there** (2026-12-23, the AC Cobra: 112 of its 114 tessellated meshes in the cache).
  One mesh missing had the whole scene prepared three times: coarse, visible first, full. Two causes. An instance that
  shares another's mesh was counted as made coarse, and marked what the cache held at full detail a stand-in (`sharedHit`
  now left out). And a missing mesh that is light is tessellated at full detail in the coarse plan itself, up to 2,000,000
  triangles a plan (`XPU2_SESSION_COARSE_LIGHT`, 0: none), estimated from its control faces and resolution, a displaced
  mesh's counted four times. The log says how many: "coarse first pass left out: its 114 meshes are at full detail (2 made
  now, the others from the tessellation cache)".
- **The outputs' order goes with the plan** (`aov::Plan::order`). The refine job makes the full plan on its own thread,
  which did not know the order the session's outputs were asked for in: its plan listed them in another, the next camera
  move read "not the camera alone: the outputs changed besides their files", and the whole scene was prepared again, once,
  at the first release after loading. Rhea's surface cache was dropped with it.
- **Abandoned on quit.** The refine job's preparation ends before its next geometry once the job is let go
  (`cpu::Limits::cancel`, `cpu::Cancelled`; set by `~RefineJob`: the session's quit, a scene loaded anew, a texture
  overflow's new start), never inside a tessellation, so xpu2_geom's thread is never left in a MoonRay call. Quitting a
  cold-cache session stopped in its coarse pass: 57 ms to stop the job, out 0.5 s after DONE (3.1 s before, the whole
  full plan made first). `takeRefined` still waits for it whole.
- **Through glass.** The cast goes on straight behind a surface whose material may be seen through
  (`cpu::seeThroughMaterial`: glass, refractive or dielectric classes, transmission above 0, presence or opacity below 1,
  a map on them; through layered and switched inputs), up to four surfaces (`XPU2_SESSION_VISIBLE_THROUGH`, 1: first
  hits alone). The test scene with its wall as glass: 6 of 12 stand-ins in view (3 behind the glass) instead of 3, for
  under 10 ms of rays; the final picture the same to the bit either way.

Renders and their first picture (2026-12-13, test files test-results/xpu2-blend; a dragon of 175,288 control triangles,
displaced, subdivided to 5.6 M, 1280x720 at 16 samples, RTX 3090, cold cache):

- **Renders take the coarse pass too.** Since 2026-12-11 they had waited for the full scene (the coarse frame rendered
  nearly to its end and then started again). The full frame's pictures now go on from the coarse pass's, mixed with them
  until they come as far (`carryOn`, `blendUntil`), so no picture seems to start again. The coarse pass renders on the
  card alone (with no card, on half the processor's threads): rendered on both, the full geometry took 73 s instead of 36.
- **Control-cage stand-ins.** A subdivision surface's stand-in in a coarse plan is its control cage as a plain mesh
  (`cage`, cpu_scene.h), not displaced, made lighter where dense (`coarseMesh`), not MoonRay's subdivision at a quarter
  of its resolution: that took 10.5 s of the coarse plan's 11 (one geometry thread), and the full plan began after it.
  The coarse plan now takes 1.1 s. `XPU2_SESSION_COARSE_CAGE=0`: as before.
- **Launches cut short.** The coarse pass stops when the full geometry is ready, and the card's launches out finished
  first: 11.8 s of them (about 22K samples a second, two launches of 131K to 242K samples queued). A frame with
  `RenderOptions::cutShortOnCancel` (the coarse pass) keeps one launch out, and its stop pushes that launch's claim
  counters past its items from a stream of their own (`GpuLane::cutShort`), its threads ending after the samples in hand:
  0.98 s. The write is sent at once (`cuEventQuery`): Windows' display driver held it in its batch until the launch had
  ended. The next frame's `begin` clears the state behind the cut in the lane's stream.

From the scene's arrival, against 0.6.3.2: first picture 3.6 s (43.4 s); the full frame begun at 41.8 s (40.0 s), as fast
from there within about 5%. The same scene at 320x180 rendered to its end: the final picture the same to the bit
(test-results/xpu2-blend/end-new and end-installed), done 3 s sooner.

Render Booleans moved as changes (2026-12-14, the user: "do the incremental update for render booleans"; test files
test-results/booleans-drag; a tester's scene of 30 CAD parts, 683 K triangles, a rounding mesh, one Render Boolean):

- **The kit's delta.** A move of a Render Boolean, or of a part it cuts, reloaded the whole scene in every engine
  (scene_delta: the cutters' UserData read as structures are built; a cut face's lists structural). Now the kit lets
  both through as values (scene_delta's booleans, a cut face's block marked by rdla), keeps each cut face's place while
  it is empty (a placeholder seen by nothing, render_booleans._slots), and sends such a change to XPU2 alone (LIVE;
  MoonRay is sent the whole scene). XPU2 prepares again with its meshes kept: the CPU's scene taken over with the cut
  faces alone made again (50-75 ms), the card's 0.15 s; scene ready in 0.42-0.65 s a move (3 s and a 200 MB parse).
- **Rounded edges read once.** Their description (cpu_scene.h, the "/modo/round_edges" UserData) is kept with its
  scene and fields while its text is the same: reading it again took 1.3 s of each preparation's 1.9 s.
- **A moved part's cut on the CPU.** A part moved after the scene was made is an instance of its data placed anew
  (placedAnew). Embree hands a filter the ray in an instance's own space, and the CPU lane's boolean filter cut that
  part where it had stood, in its tiles alone; the hit point now goes through the instance's transform. Six moves sent
  mid-frame, then rendered to the end: the same picture as the last scene loaded whole (0.00% mean, worst 16x16 block
  0.0003 a pixel; 3.8% on the CPU lane before the fix).

## 19. The start on all threads (2026-12-24)

A car of 10.3 million triangles (213 meshes, 548 MB of arrays, 1,827 textures, 13 lights that show four pictures of 6 to
10 million texels) had its first picture 5.7 s after the session started, with everything kept that is kept between
sessions (shaders, tessellations; i7-4930K, RTX 3090). Six of its steps worked on one thread:

- **The binary scene read record by record** (`binary_records.h`). A record is one object with its values, written once by
  the kit (`rdlb.py`), and MoonRay makes objects on any thread, so each record goes to a BinaryReader of its own with a
  manifest of one record, the heaviest first. 0.74 s to 0.34 s.
- **The canonical copy** (`../rdl_scene_index.h`). Attributes are read side by side and put down in the order they were
  found, so the edits are the same ones in the same order; the replica's are checked and set object by object, an object's
  own one after another. A value written as one block is checked by its length alone, where it was copied to be let go.
  Capture 0.50 s to 0.13 s, replica 0.68 s to 0.22 s. The index between them (0.25 s) is as it was.
- **The lights' pictures side by side** (`cpu_scene.h`, `lightPictures`). All that the scene's lights show and the session
  does not hold are read and tabulated before the lights are, up to four at a time, no more than 168 million texels together
  (`room.h`). One that cannot be read is left to its light, which says so as before.
- **A picture's own rows** (`build::eachRow`): flipping, correcting, weighing and tabulating a level, a row at a time on
  every thread. The four pictures 1.19 s to 0.35 s; one of that size with colour corrections 7.8-13.4 s to 1.0-1.5 s.
- **Kept tessellations read beside the plan** (`cpu_scene.h`, `KeptReads`). The plan reads the head of a mesh's file, which
  is all it goes by, and leaves its arrays to up to eight threads; it waits for them once every mesh has been gone through.
  The meshes' step 0.73 s to 0.38 s. A file cut short is found out then, after its mesh was planned: it is let go and the
  scene prepared again without it, so that it costs time and never a mesh.
- **The processor's meshes** (`async_cpu.h`, `makeOwn`). Each mesh's own Embree tree is made side by side, the heaviest
  first, no more than four million triangles at a time (`room.h`). The processor's scene 0.80 s to 0.35 s, beside the
  graphics card's lane.

First picture 5.7 s to 3.0 s. What is left of it: the scene's text 0.2 s, the index 0.25, the lights' pictures 0.37 and the
GPU programs out of OptiX's cache 1.0 beside each other, the picture itself 0.3. Beginning the graphics card's lane with the
process, before the scene is read, was tried: 0.1 s sooner, for a context that has to change hands (it belongs to the thread
that feeds it). Not kept.

**From a disk.** All of that is with the files in the system's memory. After the machine's restart they come from the disk,
and from a hard disk the same start waited 11 s for 519 MB of kept tessellations and 5.5 s for the lights' pictures, read by
several threads at once from different places. The pictures are read through one after another first (`build::bringIn`; a
file found in memory is left at its first block). For the rest a session writes down what its start read, a file a line, in
the file `XPU2_SESSION_FILES_NOTE` names (`noteFiles`): its program and libraries, its GPU programs, the kept tessellations,
the lights' pictures, OptiX's cache. The kit reads those through the next time Modo opens the scene, while Modo is at it
(`opening.py`).

**Small files in one** (2026-12-31). Most prepared meshes of a scene of many parts are small files, and a hard disk takes 14 ms to
come to each, whatever is in it. So the ones that list names of up to 1 MB (24 of them at least, 256 MB together at most) are written
once more into one file beside the list, `<the list>.meshes` (`KeptBundle`): each one's key and length, then the files as they are. The
kit reads it through in one go, and the session looks for a mesh there before it goes to its own file. One that is spoiled in it is known
as it would be in its own (every run has its checksum): it is read from its own file, and the bundle is let go of and made anew. Its
memory is given back once the session rests.

**A picture by every thread** (2026-12-31, `light_image_build.h`, `readTiled`). OpenImageIO unpacks a file's tiles one after another
whatever number of threads it is given, so a scene's one HDRI of 8192 x 4096 took 1.4 s beside eleven idle cores. As many readers of the
same file, each with its own rows of tiles, take 0.23 s for the same numbers. Not before the file is in memory (`bringIn`): twelve
readers at once have a hard disk run from one to the other, and three files read so from the disk itself came later than before.

Nothing in it changes a value. The edits and the replica have the same digests as before on this car and on the AC Cobra;
the lights' tables are the same bytes in 18 cases (three pictures, each in the four ways a light lays it out, turned, and
colour corrected); and both cars rendered to the end on the graphics card, as finals (`XPU2_SESSION_MODE=1`, no path
guiding), are the same to the bit.
Realtime's finished pictures are not the same to the bit from one run to the next of one build either.

A session without the kit's switches works out whether each mesh is an open sheet (`openSurface`, 3.4 s of this car on one
thread): time a start with `MOONRAY_MODO_OPEN_MESH_REFRACTION=0`, as the kit has it unless it is turned on.

## 20. Layers worked out once (2026-12-25)

The kit writes a Modo material as some eighty maps: one for each effect a Shader Tree layer can have, most of them one colour
laid over another, and between them corrections that correct nothing (a gamma of 1, a gain of 1). XPU2 ran each of them at
every hit. On the user's AC Cobra that was 6,488 maps, and reading materials was what two thirds of a hit's time went on, in
XPU2's own frames as in Rhea's drags (../../rhea/DESIGN.md 56).

`MapProgramBuilder` (`map_admission.h`) now asks three things of a map as it is bound, once, while the scene is prepared:

- **Has it one value everywhere** (`constant`)? It is run by its own code at a hit whose place, directions and coordinates are
  no numbers at all (NaN). What comes back as a number did not come of any of them. A map that needs a picture, an attribute of
  the mesh or a table is none. The material then holds the value itself, as if it had been typed in, and has no map there.
- **Does it hand on another as it came** (`under`)? A gamma of 1; a gain of 1 with no offset; a layer that multiplies or divides
  by 1, adds or takes away 0, or covers nothing; one that covers all, whose own colour is another map. That map is bound in its
  place. Only where nothing is lost by it: the attribute's own colour, which a bound map is multiplied by, must be white, and a
  correction whole (mix 1) and the same for each channel.
- **Is it the alpha of a file that has none** (`noAlpha`)? Then it is 1 (or 0, as `modoOpaqueAlpha` has it) all over, as
  `texture::texelChannels` fills it. The file's channels are read from its head, its texels not at all: a picture whose alpha
  alone was asked for is no longer loaded.

A normal map that is flat stays a map (each Modo material carries two, bumped or not). It is not the same as none: MoonRay bends
a normal that comes of a map where what it mirrors would lie below the surface (`adaptNormal`), and leaves a surface's own as it
is. Dropped, the Cobra's windscreen, whose normals are strongly smoothed, came out 0.3% darker.

Layers that read each other in a circle are refused by name ("map cycle"), not followed.

On the Cobra 447 maps are left to run at a hit's material: those that read a picture and what is mixed with them, and the flat
normals. 17 of its 24 Modo materials have nothing but those. Its render through, 16 samples at 1080x608 on an RTX 3090, takes
25.7 s where it took 33.8, and reads half the texture tiles (a picture used by its alpha alone, which it has none of, is not read
any more). The log says both numbers (`XPU2: maps: N run at each hit's material, M worked out once`). `XPU2_SESSION_FOLD_MAPS=0`
runs every map as it is written.

**It changes no picture.** The Cobra's render came out the same to the last bit both ways; so did a scene of 36 cards, one for
each kind of layer above and for each near miss (a gamma of 1 mixed by half, a gain by channel, an offset below nothing, an
opacity over 1, an alpha that is corrected or does not wrap).

What still asks every map at every hit: UsdPreviewSurface's own bindings, volumes, displacement, light filters and the extra
AOVs.

## 21. Materials sent alone (2026-12-26)

An edit of a material made the card's whole scene again: 0.22 s on the user's AC Cobra, for some kilobytes of new values. Now, where
nothing but materials was edited since that scene was made (and the camera moved, which it follows anyway), the materials' records,
the pool their maps' values lie in, the volumes' records and the configuration are sent and the rest stays: 1 to 2 ms
(`GpuLane::updateMaterials`). The picture is the same to the last bit as that of the scene loaded whole with the edit in it.

**When it is not enough.** `materialsMisfit` says why, and the log repeats it ("made again for a material's edit (...)"): other
meshes or textures than the card holds, a deeper stack of maps or glitter where the card's programs were set up without, or the
pool made anew. Then the scene is made again as before. `XPU2_SESSION_MATERIALS_ALONE=0` does that for every edit.

**The pool keeps its places.** A material kept from the plan before keeps its values where they lay, and an edited one's are put at
the end: 2 KB an edit. Past twice its size when made whole and a million floats more, it is made anew. For that a paint's flakes had
to be left out of the count: their table (half a megabyte) was put in again with every step of a colour pulled, and after three or four
steps the pool, and with it the card's scene, was made anew. There is one table a seed and randomness now (`Plan::flakeTables`), and
one of each AOV label table (`Plan::labelTables`).

**A crash found on the way.** Textures are asked for by tile: a hit puts its request in a list on the card, whose length is counted
in `DeviceState::requestTail`. When the scene was made again the list was a new one and the count the old, so the next frame's
landing read as many requests as the last scene had made from a list that held none, and ended the session with an access violation.
The count now starts again with the list (`prepareTextures`). The gap is an old one; what showed it was a colour pulled in quick steps,
whose fifth or so ended the session.

## 22. A mesh given another shape (2026-12-27)

A joint turned, a morph, an animated frame: the points of a mesh change and nothing else. XPU2 did for it all it does for a new
mesh. A tester's rigged dragon (two subdivision surfaces of 39,500 and 38,100 faces, mesh resolution 8, Subdivision Screen Error 1)
took 3.0 s from an edit to a scene ready to trace. It takes 1.0 s now, and the picture is the same to the last bit.

**What the net alone decides is kept** (`subd_keep.h`). Two thirds of MoonRay's `tessellate` go into the edge and vertex tables,
OpenSubdiv's refinement and its patches. Points have no part in them. `xpu2_geom.dll` keeps them for each net it has met (faces,
indices, creases, corners, holes, the face-varying channels' indices, scheme and boundary rules) and hands them to the next
tessellation of the same net. The function that uses them is MoonRay's own: `build_geom.py` takes it out of `OpenSubdivMesh.cc` and
replaces the few statements that make those tables; the build stops, and names the statement, where one is not found exactly once. All
that reads points is called in the library as before. The edges' adaptive counts, which do read points, are worked out in pieces side
by side for meshes of 2,048 faces and more.

- *Where*: on the library's one geometry thread alone. With `XPU2_GEOM_THREAD=0` nothing is kept.
- *How much*: `XPU2_SESSION_SUBD_KEEP_MB`, 1,024 unless set, the net used longest ago let go first; nothing while the machine's
  memory is four fifths full. The dragon's two nets take about 450 MB.
- *Off*: `XPU2_SESSION_SUBD_KEEP=0` is MoonRay's function as it stands. `check` runs both and compares what they made.
  `check_subd_keep.py` does that on nets made to be hard (creases, holes, corners, bilinear, several channels, motion, a fisheye
  camera): 132 comparisons, none different.

**Is it an open sheet?** (`open_surface.h`). The refraction override asks that of every mesh, and it was answered with two hash maps
over all its triangles: 0.57 s of the 0.65 s in which the processor took a posed dragon over. First comes what the triangles
enclose, one pass over them, which settles most open meshes. Only then are the edges looked at, sorted in arrays by their lower
vertex. 0.02 s, and the same answers.

**The cache on disk keeps a few shapes of a mesh** (`mesh_shapes.h`). Each pose was written to it (71 MB for the dragon), and noted as
a file to read when the scene is opened again: an afternoon of posing would have pushed every other scene's tessellations out of its
20 GB. Of the shapes that took under 2 s to make, a mesh keeps this session's last eight, so that an undo still finds the one before
(ready in 0.4 s). One that another has followed before the disk came to it is not written at all. What took longer is kept as ever. The
note names each mesh's newest file alone.

What is left of the second: tessellating the points 0.48 s, taking the meshes in 0.16 s, the processor's trees 0.12 s, the card's scene
0.22 s.

**An edit's points come as the numbers they are.** The kit wrote the dragon's 80,900 points into the change as text, 4 MB of it (0.14 s),
and `Scene::apply` read them back (0.39 s). XPU2 now says as it starts what it takes, `@@MODO_XPU2 TAKES lists`. The kit then leaves an
edit's long lists out of the text and hands them over beside it, behind a bar: `modo-memory:…|modo-memory-rdlb:…`, a binary scene that
holds the changed lists alone, on objects the scene has. 0.02 s, and the pictures are the same to the last bit. A session that has not
said so gets text (MoonRay's own, an XPU2 of before).

An edit is also sent before Modo draws. It is written on a thread of its own, and the word that the thread is done waits until Modo has
drawn its own view anew, 0.2 s after a joint is turned. Where the edit before it took no more than 50 ms to write, the kit waits for it
on the spot (`render.QUICK`). Both together: a pose of the dragon is ready to trace 1.3 s after the edit, 2.1 s before.

## 23. Moments between the shutter's ends (2026-12-27)

A geometry has two motion samples. From them alone a part turns the shorter way between two places, evenly: wrong for a propeller
three quarters of a turn on, for a wheel that rolls fast, for what flies along a curve. The kit gives such a part its places at even
moments of the shutter, as Modo has them (`motion_steps.py`), in a `UserData` named `/modo/xpu2/motion` and the geometry's own name.

**Read once a scene** (`motionSteps`), kept in the plan's `MotionParams::given`, by geometry and, for an instancer, by copy.
`stepAt` gives a place at any time: a moment as it was given, or between two moments as between two ends (`turnedAt`). A mesh placed
alone takes one time step a moment (`meshMotionSteps`), a copy the same (`instanceSteps`, in place of its seventeen). Its `UserData` is
part of the mesh's signature, so other moments make it anew and the same ones keep it.

**A part that turns is shaded as it turns.** Its points went along the arc, but the normals it was given stayed as they were when the
shutter opened: a flat blade was lit all the way round as it stood then. A box turned 90 degrees was 0.26 away from the mean of 48 still
pictures of it, in light of 0.6; MoonRay is 0.0016 away. Three things changed:

- *Normals the mesh was given* turn with it: `MeshData::turns` holds nine numbers a time step (`addTurn`: the inverse transpose from the
  opening's placement to the step's), and both lanes put the ray's own into the hit's `normalToWorld` (`shade::turnNormals`). A mesh with
  them reads as an instance of itself that is placed where it is.
- *Normals made of the points* (smooth normals, a displaced mesh's) are made at every step.
- *Derivatives, polygon corners and motion vectors* are those of the two steps about the ray's time (`stepShading`). The motion vectors
  had been taken between the first two of the sixteen steps, and came out a fifteenth of their length.

**Checked by** `tools/check_motion_steps.py` ([VALIDATING.md](VALIDATING.md)): fifteen parts, each within 0.006 of the mean of its
stills, on the processor and on the card. The shutter's ends tell the way of the first; by its ends alone, each of the other
fourteen is 0.07 to 0.38 away.

## 24. Realtime's lamps (2026-12-28)

A pass of realtime took what its first hits' shadow rays took: `light_samples` squared to every lamp, as the scene asks for a finished
render. In Sponza, with 21 lamps and a sun, that is 72 shadow rays a sample against 24 others. `realtimeLights` (`cpu_scene.h`) changes
the plan of a realtime frame alone, XPU2's own and what it renders for Rhea:

- *two lamps or more*: one ray to each;
- *sixteen or more*: one ray to one of them, chosen by how much each could give (the light trees at quality 0), and one to each light
  that is in no tree, the sky and the sun.

Time to the same noise against before, a pixel / after 4 x 4 (512 x 512, the card alone, against pictures of 267 samples and more). In
bold what realtime does now, measured in realtime; the two other figures of Sponza and the coffee maker are from 4 and 16 samples a pixel:

| | lamps | one ray each | one of them chosen |
| --- | --- | --- | --- |
| Sponza | 21 | .82 / .84 | **.39 / .42** |
| a car lit by eight like lamps | 8 | **.84 / .86** | 1.40 / 1.26 |
| the coffee maker | 3 | **.66 / .65** | .59 / .58 |
| the AC Cobra under its sky | 0 | .99 / 1.00 | 1.06 / 1.07 |

Among a few like lamps the choice costs more noise than it saves time, so it starts at sixteen, where the kit's own advice recommends
*Adaptive* for finished renders too (`advice.MANY_LIGHTS`). A scene with no lamps, or one, stays as it says. The mean of the picture is
the same within .3 %. `XPU2_SESSION_RT_LIGHTS=<n>,<m>` sets the two limits; `0` leaves the lamps as the scene says.

## 25. Render Booleans' cuts sent alone (2026-12-30)

A Render Boolean moved, or a part it cuts, made the card's whole scene again, 0.41 s for a connector of 30 parts, and Rhea learn all its light
anew. What such an edit changes is little: the description of the cutters (the UserData `/modo/render_booleans`), the cut faces, a few hundred
triangles each, and where a part stands. The kit names the cut faces in that description, a line `made <name>` each, which every other
reader passes over; by them an edit is known for one of cuts alone (`Scene::onlyCutsDirty`), and where the plan then has the same meshes as
before, each with its material (`sameMeshes`), it is a `cutEdit`:

- *the card* takes the new cut faces, the trees over all meshes, the lights' records and the cutters, and keeps the rest, its textures with
  every tile among them (`GpuLane::updateCuts`: 3 to 12 ms). It says why where it cannot, as `updateMaterials` does, and the scene is made again.
- *Rhea* keeps its light (rhea/DESIGN.md 66).
- *the disk* keeps no cut face: each step of a drag left 14 files in the cache of kept meshes (`cutFaces`, `cpu_scene.h`).
- *the plan* takes what it read of a geometry from the plan before where the edit did not reach it (`geometryRead`, 2026-12-31): which
  buffers its attributes have, and its faces by the rows of the layer their parts have. Both were half of the connector's plan at each
  step, 11.5 ms then and 9 now. It goes for any edit that leaves a geometry alone, as the materials do (`keptMaterials`).

That it can be sent such steps in a drag XPU2 says as it starts: `@@MODO_XPU2 TAKES lists cuts` (22). `XPU2_SESSION_CUTS_ALONE=0` makes the card's
scene again for each; `XPU2_SESSION_RHEA_KEEP_CUTS=0` has the light learned anew.

## 26. Renders at large sizes, and what a volume costs (2026-12-30)

The user: "we need to account for xpu2 performance on larger resolutions. textures stream in at first and at high resolutions, both cpu/gpu
stalls for more than 30 seconds to a minute", to be tried on their Lamborghini (335 meshes, 20 million triangles, 74 materials, 18 textures of up
to 6144 pixels). At 3840 x 2160 the processor and the card did stand idle, for 52 s with the files cold, but before the first sample: the kit
read Modo's scene whole for the new size (15 s: geometry_cache.PICTURE now), and 318 small files of kept meshes came one by one from a hard disk
(23 s; under half a second where the kit has read them ahead). The bus had little to do with it, 506 MB of texture tiles in all. After that it
was slow throughout, 0.43 million samples a second on the card (an RTX 3090) from the first second to the last.

**A volume anywhere made every ray pay** (`paths::volumesAhead`). The car has one, the absorbing glass of a lamp. Each stretch of every path and
each light's ray called a volume program of its own (a continuation callable, which puts away all that the path tracer holds and traces the
volumes' meshes), and a bounce no longer stood for its shadow ray (10): 10.6 shadow rays a sample for 3.8. Without that glass the same view ran
at 0.91 million samples a second. Now each ray is first held against boxes round the volumes' meshes (`cpu::volumeBoxes`, eight at the most, in
the frame's settings): one whose line goes past them all crosses no volume and starts in none, so that nothing is called for it and its bounce
stands for it again. The picture is the same: what is left out had nothing to say. A ray that meets a mesh goes through the box round the part of
it that it meets, so with fewer meshes than boxes they lie round parts of them (`cpu::partBoxes`: the triangles halved where that leaves the
least to go through, worked out once for a mesh). At 1920 x 1080 the card alone went from 0.50 to about 0.8 million samples a second, the volume
programs from three tenths of its time to one, the shadow rays from 10.7 a sample to 4.9. With exactly the same samples
(`XPU2_SESSION_UNIFORM_BUDGET=0`, `XPU2_SESSION_TILES_BESIDE=0`) the picture is the same to the last bit, and on the AC Cobra, which has two
volumes, to a float's rounding. A mesh whose placing moves in the shutter leaves the boxes unknown, and every ray asks, as before. This one is in
the path tracer's card program, which has to be compiled once.

**The first seconds of a large render:**

- *Texture tiles beside the frame* (`GpuLane::landHeld`, as realtime has them: rhea/DESIGN.md 54). Each launch waited for every tile asked for so
  far, 2.5 s of the first 14 with the files in memory, 3 s for the first launch alone from the disk. The card goes on now with a level coarser,
  and those samples are rendered again as their tiles come. They are read a part at a time, the oldest asked for first, as many as a quarter of a
  second brings. The picture is the one with every tile waited for, to the last bit (210,032 samples made again on that car).
- *A launch is counted in samples.* It was sized in chunks as though each held 256, where one of the first pass holds 64: half a sample for each
  of the card's threads, a fifth of that pass's time lost.
- *Coarse first* (`RenderOptions::coarseFirst`, as realtime's frames begin): from two million pixels on, a render shows the whole view in pixels
  of 4 x 4 after its first launches, then of 2 x 2, then each. The samples are the same, in another order. Not where the state is saved to be
  taken up again, whose passes are counted from the first. A render puts its passes out together, so that no launch waits for one before it, and
  each worker finishes its cell before it goes on: the grid has to keep the passes in order (`Grid::passesInOrder`), all of one before any of the
  next, in whatever cell a device may take it. Without that the coarse start was one inside each cell alone, and this car stood in flat blocks
  for more than half a minute, as it had cell by cell before.

**After:** in Modo's window, that car at 3840 x 2160: the whole of it in the first picture, 4.3 s after the render starts. From pressing Render
to that start it is 20 s with the files in memory, 11 to 12 of them the kit's reading of the scene.

`XPU2_SESSION_TILES_BESIDE` 2 (1: beside realtime's frames alone; 0: every tile waited for), `XPU2_SESSION_RENDER_COARSE=0`,
`XPU2_SESSION_LAUNCH_SAMPLES` (2 for each thread). `XPU2_SESSION_TILE_LOG=1` says each batch of tiles, and what each second of a frame went to.

**Tried and not kept:** larger launches (4, 8 and 16 samples a thread: the same rate or a little less, and every picture and stop later); the
volumes' tree over the volumes' meshes alone, every other mesh left out of it and not only masked (30.0 % of the card's time for 29.4: the calls
are the cost, not the walk).

## 27. What is new in a scene, or gone from it, told object by object (2026-12-31)

The user: "let's also mitigate lags when a scene item is added in RT, such as lights and other meshes". Only an edit of values went to the scene
that is loaded (22). A light added to the AC Cobra writes other lines, so the kit read the scene whole, XPU2 loaded it whole, and the plan, both
devices' scenes and Rhea's light were made anew: 5.7 s until the light was seen.

**The change** (the kit's `scene_objects.py`, `scene_objects.h` here) is the new text without the statements that are in both. Before it stand
lines that say what no text can say of a scene that is loaded, for RDLA adds to a set and sets values, but takes nothing away and puts nothing
back:

```
-- scene objects changed
--! gone "<name>"                   an object that is in the scene no more
--! rows "<name>"                   a geometry out of the layer and the geometry sets, to be put in again as the text has it
--! emptied "<name>"                a set, to be filled again
--! unset "<name>" "<attribute>"    an attribute at its default, with nothing connected
```

An object goes by its name, so each keeps its own from text to text: a mesh and a material have a number for as long as realtime follows the
scene, not their place among the others (`text_numbers.py`), and each material numbers what it is made of in a range of its own. The lists that
changed go beside the text as a binary scene, as an edit's do. For a car it is 10 to 17 KB in place of 250, found in 4 to 11 ms.

XPU2 says that it takes such changes as it starts, `@@MODO_XPU2 TAKES lists cuts objects`. What the kit does not understand is sent whole
(`scene_objects.Unclear`); what XPU2 cannot make is answered with `@@MODO_SESSION WHOLE <id>`, and the kit sends the scene.
`scene_objects_check.cc` makes such a change to a loaded scene and holds the two scenes against each other, object by object and row by row, with
the new text loaded fresh.

**What goes on with what it has** (`Scene::byObjects`):

- *The plan* goes on from the one before, as after any edit: the meshes, materials and textures that stand are the same ones.
  `Scene::findObjects` finds each mesh of the one among the meshes of the other. A mesh of more than one material is so many pieces, and each
  goes by its part (`meshPieces`). They went by the number of their row in the layer, which moves up once a row before it is taken out: one layer
  switched off on the Cobra's tyres had 75 of its 135 meshes made anew, 3.7 s, and none of them was found among those kept on the disk, whose
  keys had the numbers in them as well.
- *The processor* keeps each mesh's own tree and makes the one over them all anew (`CpuScene::Others`): 8 to 25 ms with a car, 0.6 s made whole.
  In realtime, whose scene is in two levels.
- *The card* keeps its meshes, its textures with every tile among them and its films (`GpuLane::updateObjects`): 3 to 6 ms, 26 with a mesh of
  120,000 triangles to be made. It says why where it cannot, and its scene is made again. What it is told of each mesh by its place,
  `sendMeshLists` sends: a list left out there is read past its end once a mesh is added (CUDA error 700).
- *Rhea* keeps its light (rhea/DESIGN.md 68).

**From a render to realtime, and back**, is told the same way. Meshes are cut otherwise there, and there are other outputs, so the card's scene
is made again, with the meshes it has. What it used to wait for:

- *The processor's scene.* It is another one there, in two levels for realtime and in one for a render, which is traced faster in it. It is made
  on a thread of its own while the card takes its scene (`Scene::cpuBeside`, `takeCpu`).
- *The pictures of lights*, 384 MB of an HDRI. They stay on the card (`GpuLane::cardPictures_`), and so does the launch threads' memory where it
  is large enough, 1.9 GB.
- *The picture's memory on the host*, over a gigabyte of locked pages at 3840 x 2160, a quarter of a second to be had. It stays where the size
  does (`GpuLane::hostFilm`).
- *The picture before.* One that was stopped, realtime's or a render's, is finished with all its outputs for as long as nothing else is asked
  for. Once a command waits it is let go, and its files with it, as far as they are written (`writeOutputs`, unwanted): seven of them took 2.5 s
  at that size.

**After**, in Modo's window, a car of 20 million triangles at 3840 x 2160: RT switched on after a render shows its first picture after 2.1 s, 9.2
before; the card's scene is made in 0.5 to 0.6 of that. A render pressed after realtime has its scene 1.5 s after the press, 5.2 before.

The pictures are the same: of six such changes to the Cobra, each picture was, to the last bit, the one of the new text loaded fresh.

`XPU2_SESSION_OBJECTS_ALONE=0`: the card's scene made whole for each. `XPU2_SESSION_CPU_BESIDE=0`: the processor's scene first, then the card's.
In the kit, `MOONRAY_MODO_OBJECTS=0`: every such change sent as a whole scene.


## 28. A pose followed live (2026-12-31)

The user, with a joint of a dragon in hand: "rhea shouldn't compute so much and it should only read that transform hierarchy. there is a lag, and
if we can get this as immediate feedback instead of a fade in". A pose was an edited mesh like any other: Modo's thread read the bent meshes
whole (0.35 s), the drag waited for the mouse to be let go, MoonRay's tessellation ran again (1.4 s, section 22's tables kept), and the new scene
faded in.

**A pose moves points and nothing else.** Faces, texture coordinates, materials and every face's cut stand. So a step is the bent meshes' points
as Modo now has them, a binary scene of `vertex_list_0` beside an all but empty text (`pose_steps.py`), and where the things that hang from the
joint now are. Modo has bent them for its own view by then: asked again they cost nothing (24 ms for the dragon's 80,800 points where they are
asked first), and are copied out by the adapter (`MR_mesh_points`). The kit reads neither faces, maps, normals nor tags, and works out no digest
but the points' own.

**The surface is two sums away from its cage.** With the faces fixed, OpenSubdiv's refinement is a fixed mix of the cage's points, and each
vertex a fixed mix of its patch's (`subd_recipe.h`, made of the tables that `subd_keep.h` keeps and of where on the net the last tessellation put
its vertices). `x2SubdRecipe` hands that over: for each patch point beside the cage's own the cage points it is mixed of, for each vertex its
patch and a row of 162 numbers, equal rows once (850 for the dragon's 838,806 vertices): the shares of its 20 points in its place, in the
directions along u and v, in how those two turn, and in the directions at the patch's middle, and whether each is flipped. What the texture
coordinates make of the two directions (`dpds`, `dpdt`) stands as well, four numbers a vertex. `PoseRecipe::surface` adds it all up on ten
threads.

- *Where the two directions all but coincide* (the tip of a claw, a quad with an edge of no length) their cross says nothing. MoonRay takes the
  normal from how they turn there, and the directions from the patch's middle (`evalLimitSurface`), and so does a recipe
  (`PoseRecipe::coinciding`): 1,392 of the dragon's normals, for which its second mesh was refused at first.
- *Which meshes*: those the kit names in the `UserData` `/modo/xpu2/posed` (`string_values`), the ones a deformer of Modo's bends
  (`shapes.bent`). Their recipes are made on a thread as soon as a full plan is there (`Scene::keepBase`), and each one that can be followed is
  told: `@@MODO_XPU2 POSES <geometry>`. The kit sends poses of no other.
- *Proven before it is used*: a recipe has to give back the very mesh it was made of, places within a ten-thousandth of its size and normals
  within 2.5 degrees, or it is not used (`PoseRecipe::of`). Faces narrower than a ten-thousandth of the mesh are not asked: their normals are
  rounding, MoonRay's too, which adds them up in the camera's space.
- *Not on the disk*: a bent mesh's tessellations are neither written to the cache nor taken from it. Each pose is another, met once, and from the
  disk a mesh comes without its recipe.
- *A polygon mesh* is no surface of a cage: its points are its own, and with them come its normals (`MeshData::poly`, `posePolygons`). The kit
  makes those of the new points as the scene's text has them made, by the angle each material smooths to, a normal for each corner
  (`pose_steps.normals_of`), and sends both lists. Where the text has none, XPU2 smooths the points itself as it did at rest. Triangles of no area
  at rest stay left out till the release. A mesh that brings normals of Modo's own (a vertex normal map) is read again at the release.
- *A displaced surface* (2027-01-01) is the smooth one with each vertex moved off it. How far, and its normal, stay what they were in the
  directions of the smooth surface there (`PoseRecipe::lifts`, eight numbers a vertex), so that a pose has the bumps it had, turned with the skin.
  A step does no more. The release makes the normals and the directions along u and v of the triangles themselves, as MoonRay does after it has
  displaced a mesh (`faceAnew`, `OpenSubdivMesh::displaceMesh`): the same picture as one tessellated in that pose. Only a displacement straight
  out of the surface is taken so, and a recipe that does not give back the mesh it was made of is not used, as ever.
- *Not taken so*: one in motion, an instance's, a displaced mesh of plain polygons, and a mesh Modo shapes by operations alone. They wait for the
  release as before.

**It goes the way of an object that moves** (`Scene::onlyPlacementsDirty`): the plan is the last full one with the bent meshes' data in the new
pose. `PosedMeshes` uses two or three copies of each mesh in turn, so that what a pose does not change is copied once. In a drag's steps the
processor's trees are left as they are: nothing asks them while the card draws. The release makes them (0.14 s), and that is all it does: no
tessellation, no new scene, the picture on screen stands.

**On the card.** Where Rhea's light is shaded there too, nobody on the processor asks for a dragged pose, and the sums are done on the card
(`pose/async_pose.ptx`, two plain CUDA programs, `posePoints` and `poseVertices`; `GpuLane::poseHere`): the recipe's tables go up once, a step
sends the cage's points, 1 MB for the dragon where its surface is 60. Triangles and texture coordinates stay, and the mesh's own tree is built
anew in place, quickly during a drag and tightly at the release, which has the processor's numbers. The two agree but for the last bit: frames of
the dragon differ by a few millionths on average. Without the program (`posesHere`) the processor does it, as above.

**What grows on it turns with it** (2027-01-01, `strand_roots.h`). Modo's fur is strands of its own in the scene, grown on the skin as that was read,
and a pose that came without them left them standing in the air. Each strand is held by the triangle of its skin that its root lies next to: where
on it, and every point of the strand in that triangle's own directions, along one side, across it and out of it. The next pose has the strand as
long as it was and leaning as it did (`poseStrands`; `RootedStrands` beside the recipes, worked out on a thread as they are: 150,000 strands on
1.4 million triangles in 0.9 s). The boxes that the card's tree of them is made of follow (`poseBoxes`). The kit says which fur grows on which mesh
(`/modo/xpu2/rooted`, pairs of names), XPU2 which it can turn, with the meshes' own word (`POSES`). Rhea has boxes round the skin that bent, as far
out as its longest strand reaches (`Bent::reach`). Curves that are a mesh's own (a line, a spline) are bent by the joint itself, and not by a skin:
such a mesh waits for the release.

`XPU2_SESSION_POSES=0`: every pose tessellated anew, as any edited mesh. In a drag of four seconds in
Modo's window (the dragon again: two meshes, a million vertices) the first two steps copy the meshes, 40 and 33 ms; after them nothing is left
to make ready, and the card has the points, the normals and both trees in 6 to 9 ms.

## Order

As of 2026-10-30, where it could be checked against the code:

1. Classifier from the admission rules, with the GPU capability table; decisions shown in the session's log. Done
   (`entity_classes.h`).
2. Scene mode from the decisions; the plan builder keeps its checks as assertions. The mode is worked out and logged
   ("MoonRay XPU2 routing", `xpu2_session.cc`); the plan builder still refuses by itself.
3. Deferral to the CPU (GPU stand-ins, deferral status, the CPU lane's retry queue), replacing `cpuOnly`. Done for
   stand-ins; `cpuOnly` remains for shadow linking, lobe light sets, glowing volumes whose maps read image textures, and of
   the light filters the first version's cookie and the VDB one (the others are the card's too since 2026-12-06). Points, and
   geometry and lights in motion, are the GPU's since sessions 211-213 (`XPU2_GPU_MOTION_OFF` defers them again, to
   compare).
4. Cell seeding by suitability and ownership by deferral rate. Done (`device_suit.h`; deferred samples count as the
   CPU's in the ownership flips).
5. GPU program families as separate modules, compiled on demand. Nine modules, done (`build_async.py`); linking and
   compiling per scene by its families, not done.
6. The change set to the renderer: partial rebuilds of the scene on both devices. In part: a camera or a move
   without a rebuild where it can (`GpuLane::updateCamera`, `GpuLane::updatePlacements`), unchanged meshes kept.
