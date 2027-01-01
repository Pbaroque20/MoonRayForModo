# Rhea: a probe tracer on XPU2

*Research note, 2026-11-19. Local branch only. Named Rhea by the user on 2026-11-19 (it was Sol earlier that day, and the working name "Bregman" before).*

**Where it stands.** Sections 1 to 7 are the first two steps (the two phases, the frame cache, OpenQMC). Section 8 is
the third: Rhea's indexer, which handles geometry instead of shading, and reconstructs the visible surface in geometric
passes that converge within a tolerance. It replaces the fixed probe lattice of 2.1 and the rasterized region buffer of
section 5. The shading changes come next.

XPU2 renders every pixel by full Monte Carlo paths. This engine keeps XPU2's asynchronous architecture (CPU and GPU on
one picture, cells, broker, identity-derived samples) and its port of MoonRay's shaders, and changes the light
transport into two phases:

1. **Probes.** A particle leaves a pixel of a lattice bound to the render resolution, hits the scene, queries the
   lights there, scans the connected mesh around its hit ring by ring, and returns its position's radiance through a
   virtual reconstruction of that geometry.
2. **Refinement.** Monte Carlo paths leave the camera only into the regions phase 1 marked, take the secondary bounces
   that reach what is outside the camera's frame, and refine phase 1's radiance.

The reconstructions are Bregman Voronoi diagrams (Boissonnat, Nielsen, Nock, *Bregman Voronoi diagrams*, DCG 2010; "the
paper" below, sections cited as §) whose lifted space is built over the camera frame.

## 1. Where each phase runs in XPU2's pipeline

What XPU2 already gives, unchanged (`xpu2/manual/README.md`):

| XPU2 part | File | Used by |
|---|---|---|
| Scene to plan: meshes as positions + triangle indices, materials, lights, camera | `cpu_scene.h` (`cpu::Plan`, `cpu::MeshData`) | both phases; the scan reads `MeshData` |
| CPU lane: Embree scene and `CpuBackend::trace` (geom, prim, u, v, point, normal) | `async_cpu.h` | phase 1's probe hits |
| The shared integrator: MoonRay's estimator, lights, BSDFs, maps, DwaBase | `async_integrator.h`, `shade_*.h`, `light_*.h` | both phases' radiance |
| Async frame: grid, cells, broker, CPU and GPU lanes, merged film | `async_render.h`, `async_grid.h`, `async_gpu.h` | both phases' sampling |
| Per-pixel sample counts on both devices (a pixel with index >= its count is skipped) | `Plan::pixelSamples`, `integratePaths` | which pixels each phase samples |
| Depth limits per frame (`maxDepth` 0: light samples and BSDF samples to lights at the first hit only) | `Plan::maxDepth`, `mixed::Config` | phase 1's direct light |
| Light path expression AOVs (MoonRay's LPE state machines) | `aov_plan.h` | separating direct from indirect in phase 2 |

So both phases can be **XPU2 frames with different plans**, rendered by the unchanged CPU and GPU lanes at once; no
new GPU program is needed for the first prototype:

- **Phase 1, direct light at the probes:** an XPU2 frame whose plan has `maxDepth = 0` and `pixelSamples` = k at the
  probe pixels, 0 elsewhere. The CPU and GPU share it by cells as usual.
- **Phase 1, scan and reconstruction:** new host code (`rhea/`), run on the CPU lane's pool while the frame's GPU
  work drains; the reconstruction is per pixel arithmetic (section 3.3), cheap on either device.
- **Phase 2:** an XPU2 frame with the scene's own depth limits and `pixelSamples` = n inside phase 2's regions, 0
  outside, with an LPE AOV for the first hit's direct light so the indirect part is `beauty - direct` per sample.

Later, for speed: phase 1 as a mode of the GPU program (the probe trace, the scan over a CSR adjacency on the card and
the per-pixel diagram in one launch) and phase 2 skipping first-hit light samples where phase 1 is trusted. Both change
device code and need a shader compile (8 to 15 minutes, 4 to 11 GB on an RTX 3090).

## 2. Phase 1: probes

### 2.1 The lattice

One probe per s x s block of pixels (s = 1 is a probe a pixel), at a jittered position drawn from XPU2's sample
identity, so a probe is the same probe on either device. k samples a probe (camera jitter inside its pixel, light and
BSDF samples).

### 2.2 Direct light

At the hit, MoonRay's own direct estimator: light samples and BSDF samples combined by MIS, light sets, the light tree,
presence, the material's lobes, exactly as XPU2 computes it at a path's first vertex (`integratePaths` with
`maxDepth = 0`). Its result is the probe's radiance L_i; its first-hit AOVs (position, normal, depth, albedo) and the
host's own trace give the hit record (geom, prim, P_i, N_i).

### 2.3 The radial topological scan: what it reads

**On the host** a mesh is `cpu::MeshData`: `positions` (`std::vector<V3>`), `triangles` (`{a, b, c}` indices, after
MoonRay's tessellation and displacement), shading `normals` and `uvs` at a rate. Triangles share vertices by index, so
connectivity is there, but no adjacency is stored. The scan builds, once per mesh and kept while the mesh's signature
is unchanged (as XPU2 keeps tessellations):

- vertices **welded by position** (MoonRay's tessellation splits a vertex where its uv or normal differs, which would cut
  the rings at every seam), then a CSR vertex-to-triangle incidence and a triangle-to-triangle edge adjacency:
  about 3 x 4 bytes a triangle plus 4 bytes a vertex.

**On the card** the GPU lane already holds each mesh's positions and triangles (OptiX's build inputs and the arrays
`geometryHit` reconstructs hits from). The CSR arrays would be uploaded beside them, one more buffer a mesh.

**The scan** from probe i: a breadth-first walk from its hit triangle over edge-adjacent triangles, ring by ring,
keeping triangles that face the camera and project into the probe's window (its block and the eight around it), up to
R rings or K triangles. It yields the probe's **patch**: triangles of the same connected surface, exactly. Rings stop
at mesh borders and silhouettes, and never jump to another object however close it is.

### 2.4 What the probe returns

The patch is the virtual geometry; its use depends on the reading the user chooses (section 5, question B).

## 3. The reconstruction: Bregman Voronoi diagrams over the camera frame

### 3.1 The lifting map: the camera frame as the hyperplane

Let x = (x1, x2) be raster coordinates of the camera frame and d the depth along the view axis. Lift a camera-space
point P to

    L(P) = (x(P), w(P)),   w = 1 / d.

L is a projective map (in homogeneous coordinates (X, Y, Z, 1) -> (X, Y, 1, -Z)), so **planes go to planes**: the
plane n . P = c becomes the hyperplane w = <a, x> + b of R^3, with a and b from n, c and the camera's
`rasterToCamera` (for a perspective camera, P = d r(x) with r affine in x, so w = n . r(x) / c). The visible surface
becomes the graph of a function W over the frame, and the frame itself is the hyperplane w = 0 of the lifted space
(depth at infinity), onto which every diagram below projects (the paper's Proj_X, §3.2).

A probe at frame point p_i with lifted height w_i = W(p_i) and normal N_i has the tangent hyperplane

    H_i(x) = w_i + <x - p_i, a_i>,   a_i = grad W(p_i) from N_i,

which is the paper's H_q (eq. 5) for the generator F = W. The probe's own hit gives both w_i and a_i: nothing else
about W is needed to build the diagram.

### 3.2 Which generator

The paper needs F strictly convex. W is not convex everywhere: it is convex where the visible surface folds away from
the camera (a room's corner seen from inside: W = max of the two walls' hyperplanes) and concave where it bulges
toward it (a ball's visible cap). The generator is therefore **F = s W, with s = +1 or -1 by local convexity**, read
from the probes themselves: for two neighbouring probes, the divergence

    D(p_j || p_i) = s (w_j - H_i(p_j))

must be >= 0 both ways for the choice of s. Both signs non-negative with s = +1: convex; with s = -1: concave; mixed or
large: a saddle, a silhouette or two different surfaces. With F = s W:

    D_F(x || p_i) = s (W(x) - H_i(x)),

the gap in inverse depth, at pixel x, between the visible surface and probe i's tangent plane: how badly probe i's
plane predicts pixel x. On a plane it is exactly 0.

### 3.3 Diagram, triangulation, and a bound

- **First-type BVD = maximization diagram of the H_i** (§4.2): cell(i) = { x : s H_i(x) >= s H_j(x) for all j }. It is
  affine (§3.1, Lemma 3) and equals a power diagram (Theorem 4) of circles centred at a_i with radii
  r_i^2 = |a_i|^2 + 2 (s w_i - <p_i, a_i>) (as s scales F). On the GPU it is computed per pixel as an argmax over the
  probes of the 3 x 3 window, which is the maximization diagram rasterized; ties on a plane go to the nearest probe.
- **Bregman Delaunay triangulation** (§5.1, Theorem 11): the lower convex hull of the lifted probes (p_i, s w_i)
  projected onto the frame; its dual is the diagram above. It interpolates the probes' radiance.
- **The sandwich.** For convex F, every tangent lies below F (Lemma 1) and every chord above it, so over the probes'
  hull

      max_i H_i(x)  <=  F(x)  <=  BDT(x)          (in s-scaled inverse depth)

  and the gap g(x) = BDT(x) - max_i H_i(x) bounds the reconstruction's depth error at x (world units: about d^2 g).
  A probe pair whose divergences have the wrong sign, or a large g, marks where the reconstruction cannot be trusted.

The scan's patches add what the probes cannot: which probes lie on the same connected surface (a Delaunay edge is kept
for interpolation only when each end's patch reaches the other's triangle), and, inside a patch, the exact W
(the patch's triangles are exact pieces of W's graph, being planes).

## 4. Phase 2: regions and refinement

A pixel goes to phase 2's **refine** set when any of these holds:

1. no probe's patch covers it (its frame position is outside every patch footprint of its window);
2. its Delaunay triangle joins probes not on one connected patch (a silhouette, contact, two objects);
3. the sandwich gap g or the probe divergences exceed a tolerance (curvature too high for the lattice);
4. the probes of its triangle disagree in radiance by more than their own noise (a shadow edge, a highlight).

Every pixel phase 1 detected (a probe's cell holds geometry) also receives phase 2's **indirect** samples: full XPU2
paths, of which phase 2 keeps the part past the first hit's direct light (`beauty - direct LPE`, per sample). That part
carries the secondary bounces to everything, the objects outside the frame included. Pixels whose cell is empty
(the background) get no phase 2 samples beyond the probes'.

## 5. Combining the phases, and the questions for the user

**Bias.** Phase 2's paths are XPU2's, so its beauty is unbiased wherever it samples. Phase 1's interpolated direct light
is not: it is exact at the probes and biased between them by the reconstruction (texture detail and shadow edges between
probes). Options:

- (a) **Split by path space.** Final = phase 1 direct (trusted pixels) + phase 2 indirect (everywhere detected); phase 2's
  full beauty in the refine set. The only bias is phase 1's interpolation in trusted pixels, which the test measures.
- (b) **Progressive.** Phase 1's estimate counts as m virtual samples and phase 2's samples accumulate on it:
  consistent (bias -> 0 as samples grow), biased at a finite count.
- (c) **Control variate.** Phase 2 also evaluates phase 1's prediction for each of its own samples and adds the
  difference: unbiased everywhere it samples, at the price of a phase 2 sample in every pixel.

**Decided by the user, 2026-11-19:** A1 (the inverse-depth lift), B1 (shading reuse), and for the bias: "the indirect
light is where I want phase 1's bias to transform into an unbiased convergence". Also: "this subdivision into regions
can be stored/based on Z-depth information from the radial topological scan".

What the prototype does with them:

- **The region buffer is the scans' depths.** Each probe's patch is rasterized over its window as lifted depth (w is
  affine over a lifted triangle, so the blend is exact). Per pixel: the visible inverse depth W(x) (the nearest patch
  surface), the probes whose patch is that surface there (same depth), the cell's probe (smallest |W(x) - H_i(x)|, the
  divergence of 3.2 read exactly, not bounded) and the Bregman Delaunay triangle of those probes. Region borders are
  where the measured depths of the scanned surfaces part, never where probes merely look alike.
- **The combination** (a reading of the user's words, to confirm):

      final(x) = B(x) + m(x) / (m(x) + n(x)) * (R1(x) - D(x))

  B and D are phase 2's beauty and first-hit direct light at x (n(x) samples), R1 phase 1's reconstruction, m(x) the
  samples phase 1 counts as (0 where the region buffer does not trust it). The indirect light, B - D, is phase 2's
  alone and unbiased from its first sample; the direct light is phase 1's where trusted, its bias falling as
  m / (m + n) while phase 2's paths, which carry the indirect light, accumulate: biased at a finite count, consistent.
  Every pixel gets n(x) >= 1, so nothing phase 1 missed stays unsampled.

**Second step, asked for on 2026-11-19 after the first results:** phase 1 as a cache for phase 2's bounces, and OpenQMC in
phase 2. Both are in XPU2's shared integrator (`async_integrator.h`), so they run on the CPU and the GPU alike, and both
are off unless the engine's phase 2 sets them (`mixed::Config::frameCache`, `qmcDepth`):

- **The frame cache.** A bounce (depth 1 or more) whose hit P lifts onto a pixel phase 1 trusts, at that pixel's
  visible inverse depth (within 2%) and on the side the camera sees, takes phase 1's radiance C there and stops with
  probability 1 - p; with probability p it goes on as before, its throughput divided by p, and adds -C (1 - p) / p.
  The expectation is the continued path's for any C (a control variate chosen by Russian roulette), so the cache adds
  no bias: a poor C (a glossy surface seen from elsewhere, indirect light C lacks)
  costs variance only. This is the reading of "the indirect light is where phase 1's bias transforms into an unbiased
  convergence" that the first results pointed to: phase 1's biased radiance serves the indirect light, and the roulette
  makes its use unbiased. Bounces into what the frame does not see (the floor under the camera, the back of a ball) go
  on as plain paths: "secondary bounces to reach objects outside the camera's frame".
- **OpenQMC.** Past the first hit (where XPU2 already stratifies with its own Owen-scrambled Sobol), a vertex's light and
  BSDF samples' two directions come from OpenQMC's Owen-scrambled Sobol sampler (the headers MoonLightIPR vendors), one
  domain a branch and bounce, the branch being XPU2's deterministic tree address, so the same choice in every sample of
  a pixel is stratified across them. Built only with `XPU2_OPENQMC` (the engine's build); XPU2's own builds are unchanged.

**The readings that were offered** (kept for the record):

- **A. The hyperplane.** (A1, recommended) the camera frame is the domain, the lift is inverse depth (3.1), each probe's
  tangent plane is H_i and the generator is the visible surface itself, signed by local convexity (3.2): exact for planes,
  the cells mean "whose plane predicts this pixel best". (A2) a fixed analytic generator over the frame, for example
  squared Euclidean on (x, w) or Burg entropy (-log d, Itakura-Saito) on depth, so cells shrink with distance: simpler,
  no convexity test, but the cells no longer follow the surface's planes. (A3) the frame's plane in world space as the
  tangent hyperplane H_q at the camera of a generator over world space: D_F(P || camera) is then only a depth-like
  distance and gives no partition of the frame; noted, not recommended.
- **B. The virtual reconstruction.** (B1, recommended for the first prototype) **shading reuse**: sparse probes (s = 2 to
  4), the reconstruction spreads their direct light to the pixels of their cells and Delaunay triangles, phase 2 adds
  indirect light everywhere and full paths where the reconstruction is not trusted. Saves light samples and shadow rays;
  its cost is bias at texture and shadow detail. (B2) **frame-space transport**: a probe a pixel (s = 1); the
  reconstruction of the whole frame (probes' diagram plus the scans' hidden, connected parts) is the geometry that
  phase 1's near-field bounces are traced against without the scene's BVH, and phase 2's rays are only for what leaves it
  (objects outside the frame, hidden ones). Closer to screen-space global illumination done on a proper surface; more
  work, and its gain is fewer and shorter phase 2 paths rather than fewer light samples.
- **C. Bias policy:** (a), (b) or (c) above.

## 6. Is it sound? What holds, and what does not yet

Holds:

- The lift is exact: inverse depth over the frame sends every plane to a hyperplane, so a probe's tangent plane is the
  paper's H_q and the maximization diagram is a first-type BVD (§4.2) and a power diagram (Theorem 4).
- Both phases are XPU2 frames on both devices with per-pixel sample counts and depth limits XPU2 already reads; each
  probe is a sample defined by its identity, so it is the same on either device.

Does not hold yet, and what the design does about it:

1. **W is not convex everywhere.** The BVD's guarantees (every cell non-empty and holding its site, the Delaunay
   duality) need a strictly convex generator. Signed by local convexity, the diagram is a BVD inside convex or
   concave regions only; across a change of sign, a saddle or a silhouette it is a power diagram with no Bregman
   meaning, so those pixels go to phase 2. On a plane F is affine, all divergences are 0 and every tangent ties: the tie
   goes to the nearest probe.
2. **The reconstruction approximates radiance, not geometry.** The mesh is known exactly and a primary ray is cheap on
   an RTX card; what phase 1 truly approximates is the light between probes (texture, shadow edges, view-dependent
   highlights). The diagram makes that reuse follow surfaces and topology, which helps, but cannot make interpolated
   light right. The speed-up is irradiance caching's trade: fewer light samples and shadow rays against bias at detail.
3. **"Only the regions phase 1 detected" never repairs what phase 1 missed.** A thin object between probes would never
   be sampled: a bias that does not shrink with time. Either every pixel has some chance of a phase 2 sample, or the
   probes cover every pixel (s = 1).
4. **Phase 1 then phase 2 is a wait,** against XPU2's rule that no device waits. The sound form is per cell: a cell's
   phase 2 may start once the probes of its 3 x 3 window are in, which the cellular grid can express. The first
   prototype runs the phases in sequence and says so.
5. **Time savings need device code.** Phase 2 as an unchanged XPU2 frame still computes first-hit direct light it then
   discards; the gain appears only when the integrator skips first-hit light samples in trusted pixels (a GPU program
   change, one shader compile).

## 7. Prototype and measurements

Test scene: `MoonRayForModo-xpu2/test-results/overflow/scene.rdla` (320 x 240, `pixel_samples` 8, which is 64 samples a
pixel; floor, wall, three displaced UV spheres with DwaBase materials and a 2 MB `.tx`, an environment light and a rect
light, `max_depth` 5, `max_diffuse_depth` 0), and the same with `max_diffuse_depth` 2.

The prototype's first two steps (the fixed lattice, rasterized patches, a brute-force Bregman Delaunay triangulation
per window), built against XPU2's headers, ran both phases as XPU2 frames on the unchanged CPU and GPU lanes: no GPU
program change. Its one change to XPU2 is host-side: the sample audit lets a pixel planned no sample take none
(`async_render.h`), which no plan of XPU2's own makes.

Results, pictures and what they say: `RESULTS.md`. In short, the first step did not beat XPU2 at equal time (12%
slower without diffuse bounces, about 1.7 times with them); the trusted reconstruction was as good as XPU2 at 36 to 64
samples a pixel and the bias vanished on average; the losses were sparse-frame overhead on XPU2's grid and, with
indirect light, the noise phase 1 does not touch.

## 8. Rhea's indexer: geometry, not shading (third step, 2026-11-19)

The user's direction: "repurpose the indexer to handle not shading, but geometry". Two observations: the indexer is
"responsible to virtualize the geometry between the devices", and "the virtual geometry is reconstructed by the radial
topology in geometric passes ... it will start coarse, then it will refine itself within a variance ... convergence but
on the topological/geometric level". Then the shading changes.

**Decided by the user:** the virtual geometry is the **visible surface only** (the meshes stay in each device's ray
structures, so paths and their bounces stay exact), and the geometric variance is the **sandwich gap**, with the radial
scans deciding connectivity, silhouettes and saddles, where the bound does not hold.

### 8.1 What XPU2's indexer does, and what Rhea's does instead

XPU2's indexer (`xpu2/interactive/INDEXER.md`) classifies every scene object by the shading families it needs
(`entity_classes.h`), routes it to the devices that can render it (`routing_index.h`), and seeds each cell of the work
grid on the device that renders what it sees best, from a first-hit probe (`device_suit.h`). Its unit is the
material; its question is "which device shades this?".

Rhea's indexer (`virtual_surface.h`) asks "what surface does the camera see, and how well do the probes know it?":

| | XPU2's indexer | Rhea's indexer |
|---|---|---|
| Index | objects by shading family and device class | meshes as clusters of 128 triangles with their bounds, and their welded topology once a probe stands on them (`GeometryIndex`) |
| First-hit probe | four camera rays a tile, to weigh devices | the probes themselves: a quadtree of camera rays, each with its radial scan |
| Output | a device owner per cell | the virtual surface: sites (probes) and quads, one small piece |
| Shared between devices | decisions; every card holds every mesh | the piece, which any device evaluates per pixel without the meshes (`pack`, `SurfaceView`, `evaluate`) |

Both indexes are kept across frames by the plan's mesh objects, as XPU2 keeps tessellations: clusters are made once
(0.003 s for the test scene's 1,177 clusters), topologies the first time a probe stands on a mesh.

### 8.2 Geometric passes

1. **Pass 0, coarse.** Probes at the corners of a lattice of stride s0 (8, 16 or 32 pixels). Each probe's camera ray is
   traced on the CPU (Embree, `CpuBackend`), and its mesh scanned ring by ring (`scan.h`) over a window of its quads'
   size: the patch's triangles and the patch's **boundary**, the edges where the surface ends inside the window (a
   border of the mesh, or a silhouette where it turns away from the camera).
2. **Each quad is tested** (below). A quad that converged is a leaf. One that has not splits in four: new probes at its
   edges' middles and its centre, shared with its neighbours, traced and scanned in the next pass.
3. **Down to the finest stride** (min_stride, 2 pixels). What has not converged there stays untrusted: phase 2 renders
   it whole.

Like sampling, the passes converge: each pass resolves more of the frame (section 8.5's numbers), and a realtime preview
could show the surface after each pass.

### 8.3 When a quad has converged

Its reconstruction is the Bregman Delaunay interpolation of its four probes: one of the quad's two diagonals, the one
whose lifted edge is lower (`quadDiagonal`, the lower hull of section 3.3 on four sites), and the plane of each half.
It has converged within the tolerance when the reconstruction is the visible surface over the quad and a margin of
the pixel filter's reach:

1. **Connected.** Every probe's scan reached every other probe's triangle: one connected surface.
2. **No end inside.** No probe's patch boundary crosses the quad: no silhouette, border or hole.
3. **The sandwich gap** under the tolerance (relative inverse depth) at every pixel: for a convex piece the surface
   lies between the probes' tangent planes and the Delaunay interpolation (`sandwichGap`); a saddle, where the bound
   does not hold, counts the spread of all of them.
4. **No crease.** The scanned triangles over the quad, clipped to each half, lie within the tolerance of its plane on
   either side: a crease or a saddle's relief between the probes. A mesh is piecewise planar, so checking the clipped
   triangles' corners is exact.
5. **Nothing in front.** No other geometry lies in front of the reconstruction over the quad: the indexer's clusters
   whose bounds reach the quad nearer than its farthest point, then their triangles, clipped at the camera's near plane
   and to each half (`liftClipped`, `departs`). This is what catches an object smaller than the quad that no probe hit.

A quad whose four probes all missed has converged as background when no cluster's triangles reach it.

### 8.4 The piece

`pack` writes the virtual surface as one block: a header, the sites (pixel, hit, tangent plane, inverse depth, phase 1's
radiance; 36 bytes each) and the quads (corners, children, state, diagonal, the halves' planes; 56 bytes each).
`evaluate` reads only that block: it walks the quadtree from the root grid to the pixel's leaf and returns the leaf's
state, inverse depth, Bregman Voronoi cell (the corner whose plane predicts the pixel best) and phase 1's radiance
interpolated over the Delaunay half. It is plain code over arrays, as a GPU thread would run it. The engine's region
pass is exactly this, from the packed bytes, which makes the per-pixel buffers of the first steps unnecessary.

Today the piece is evaluated on the host and the frame cache handed to the GPU is still made per pixel from it; the GPU
evaluating the piece itself (and a Rhizome node receiving it as one more piece of the swarm's memory, named by its hash)
belongs to the shading step.

### 8.5 What it replaced, and what is open

Gone from the engine: the fixed lattice, the nine overlapping depth tiles per pixel, the brute-force triangulation per
window and mask behind locks, the per-pixel silhouette pass, and eight classes folded into the leaf states. The region
pass went from 37 ms to 2 ms, the probes from 19,200 to 1,754 (s0 16), and geometry is exact within the tolerance on
every converged pixel. Numbers and pictures: `RESULTS.md` section 6.

Open, for the shading step: the radiance between coarse probes (a converged wall quad of 16 pixels interpolates its
light over 16 pixels: the geometry is right, the shadow gradient is not quite); dense launches for both phases; the
probe frame's and phase 2's fixed costs; the piece on the GPU. Also open: T-junctions between leaves of different
levels (a coarse leaf's edge interpolates only its own corners, so its light can step against the finer neighbours'),
and the passes running on the GPU.

## 9. The shading step (2026-11-19)

The user's go: "start the shading step". After the geometry (section 8), the time was in the frames' shape on XPU2's
grid, and the error in the light between coarse probes.

### 9.1 Dense frames: per-tile depth and gather tiles (XPU2)

XPU2's grid published every 8 x 8 tile's chunks up to the frame's samples a pixel; a sample past a pixel's own count
was a claim the GPU skipped. Two changes, each used only where a plan asks for it:

- **Per-tile depth** (`async_grid.h` `GridOptions::tileSpp`, set by `async_render.h` whenever a plan has its own counts
  per pixel): a tile's chunks stop at the most any of its pixels takes, so a few 32-sample silhouette pixels no longer
  make every tile 32 deep. Cells no longer hold the same chunks in every range, so the progressive frontier reads each
  cell's ranges from where they start in its queue (`Cell::rangeStart`); for XPU2's own frames that is where it read
  them before. Host only. `async_grid_test.cc` checks it (every pixel gets exactly its tile's samples, tiles with none).
- **Gather tiles** (`Plan::gather`, `mixed::Config::gather`, `chunkPixel`): a plan may list each tile's 64 pixels. A
  probe frame packs its probes 64 to a tile, the tiles spread over the grid's cells. One line in the GPU's feed and one
  in the CPU lane read the list (a GPU program change); XPU2's own plans have none. The indexer's first-hit seeding is
  skipped for gathered frames, whose tiles are not the image's.

A sample is still defined by its pixel and index, so these frames render exactly the samples they did before.

### 9.2 Light passes, the light's curvature, and what paid

- **Light passes** (`VirtualSurface::refineLight`, option `light_passes`): after the probe frame, a quad whose geometry
  converged splits where its light bends more than `light_tol` between its probes, estimated from the light's second
  difference across each corner's neighbours at the quad's stride (an eighth of it, relative to the quad's light, is
  linear interpolation's error). Its children go through a geometric pass and the next probe frame lights their new
  probes alone, up to `light_passes` times. Built and measured: at a tolerance that catches the bias (0.2%) the test
  mostly chases the probes' own noise (a probe's second difference carries about a third of its noise), so it costs
  five times the probes and extra frames for what more samples a probe give cheaper. Off by default.
- **The curvature term** (`VirtualSurface::curvature`, options `curvature`, `curv_span`): measured against a converged
  direct-light reference, the probes are unbiased and the reconstruction is darker by 0.07% at s0 8 and 0.2% at s0 16:
  linear interpolation sits on the chords of a light that bends. The piece now carries each quad's curvature (d2L/dx2,
  d2L/dy2, from its corners' second differences) and `evaluate` adds the second-order term,
  -1/2 sum_k b_k (Lxx dx_k^2 + Lyy dy_k^2). Measured over neighbours one stride away it triples the reconstruction's
  noise; over four strides (32 pixels at s0 8) it halves the bias at the same noise. On by default, span 4.
- **More samples a probe.** Probes are few and a probe frame is dense now, so 64 samples a probe (and m0 128, phase 1
  counted as 128 samples) cost 12 ms and take a quarter off the error.
- **Phase 2 gathered by sample count** (option `gather2`): no gain over per-tile depth. Off.

### 9.3 What is left

- **One frame.** Geometry (15 ms, CPU) and two frames (41 ms probes, 94 ms phase 2). With the radiance-edge rule moved
  to the combination, phase 2's counts depend on geometry alone, so probes and phase 2 can be one frame: either a depth
  limit per pixel in the integrator (probe pixels direct only; a GPU program change) or probe pixels rendered as
  ordinary full paths whose direct-light outputs are the probes. Expected saving: a frame's fixed cost, about 15 to 20 ms.
- **Silhouettes** now hold the largest share of the error: phase 2's own noise in the 5% of pixels that never converge.
- **Indirect light** is still phase 2's alone, and with diffuse bounces Rhea still trails XPU2.
- T-junctions between leaves of different levels; the piece on the GPU; the passes on the GPU.

## 10. One frame: a depth limit per pixel (2026-11-19)

The user's choice: "go with the per-pixel depth limit". The engine was renamed Rhea the same day.

- **XPU2** (`Plan::fullSamples`, `mixed::Config::fullSamples`, `integratePaths`): each pixel's samples that are full
  paths; a sample past them stops at the first hit (max_depth 0 for that sample alone). The one place the integrator
  reads the depth limit now reads the sample's own. XPU2's plans have none.
- **The frame.** The geometric passes give every pixel its state, and so its n(x) full paths (the radiance-edge rule,
  the one rule that needs light, moved after the frame, where it only lowers phase 1's weight). A probe's pixel takes
  probe_spp more samples past its n(x), first hit only. The frame's pixels are gathered by their total samples
  (Plan::gather), so a tile's pixels take the same number.
- **What comes back.** The direct-light outputs (C[<L.>O] + C[DGS][<L.>O]) average all N(x) samples of a pixel: D, from
  the full paths' first hits and the probe samples alike. That is the probe's light at its pixel. The beauty's mean is
  (n (D + I) + (N - n) D) / N, so the indirect light I = N (beauty - D) / n comes from the full paths alone. Then the
  region pass runs with the probes' light, and
      final = I + (1 - k) D + k R1,   k = m / (m + N),
  which without probe samples (N = n) is the two-frame combination. It holds while a first-hit-only sample's beauty is
  its direct-light outputs (true on the test scene: probe/direct 1.0001); subsurface or volume light at the first hit
  would need its own expression in D.
- **Devices.** A gathered frame skips the indexer's suitability seeding (its tiles are not the image's), so cells start
  as a checkerboard and the CPU lane takes deep probe and silhouette tiles at about ten times the GPU's cost a sample:
  the frame waits for it. The default is the GPU alone for shading (`mode=1`); the CPU does the geometry. On this scene
  XPU2 itself is fastest on the GPU alone too.
- **Kept for what needs the probes' light first:** light passes and the frame cache still run phase 1 in frames of its
  own (`one_frame=0` forces it).

## 11. The CPU's part: pipelined frames (2026-11-19)

The user asked what the CPU can contribute, since Rhea is built on XPU2 (whose CPU lane shares the picture with the
GPU), and then: "build the pipelining". On the test scene the CPU lane renders a sample about ten times slower than
the RTX 3090 (section 10), so sharing pixels gains little and can hold a frame's end up. Its part is the work that suits
it: the geometry (the indexer, the probes' traces, the scans, the quads' tests: irregular, branching walks) and the
frame's bookkeeping (the region pass, the combination). XPU2's deferral path (samples the GPU cannot render) stays as it
is, for scenes that need it.

**The pipeline** (`rhea_engine.cc`, option `frames`; `orbit` swings the camera's yaw over the run, `seq_xpu2` times XPU2
on the same path): three frame slots turn round. While the GPU renders frame k, one CPU thread finishes frame k - 1
(the probes' light from its direct-light outputs, the region pass, the combination) and prepares frame k + 1 (its
geometric passes, states, samples and plan). The camera moves by its own transform each frame (render space stays,
as XPU2's camera-only updates keep it).

**Threads.** The pipelined CPU work runs on a pool of its own, 4 threads below normal priority (`seq_threads`,
`LowPriorityWork`, one pool for each thread count and priority). On all 12 threads at normal priority it slowed the
GPU's frames by 7 to 35 ms (the renderer's own host work shares the cores; its feeder already runs at the highest
priority), and the pipeline lost on the scene with diffuse bounces.

## 12. Diffuse bounces: probes that carry the whole light (2026-11-19)

The user: "find out and fix it" (why Rhea trailed XPU2 with diffuse bounces).

**What it was not.** Not the frame's shape: XPU2's launch trace (now in the report, `phase2_launch_trace`) shows Rhea's
frame in 5 large launches, as XPU2's 9 spp frame, with the GPU busy throughout; the progressive order off, larger
chunks, or no gathering all made it slower.

**What it was.** The samples' economics. Rhea's samples cost about what XPU2's do, but it did not save enough of them:
with diffuse bounces the error is the indirect light's noise, which only phase 2 reduced, so trusted pixels needed 8
full paths against XPU2's 9, and the probes (64 samples each) and silhouettes (32) cost more than the sample saved.

**The fix.** Diffuse indirect light is smooth, what interpolating probes handles best (irradiance caching's
observation). With `probe_full` the probes' extra samples are full paths: phase 1 reconstructs the beauty, and phase 2
corrects it,
    final = B + k (R1 - B),   k = m / (m + N),
B the pixel's beauty over its N samples. It stays consistent as before: k falls as phase 2's samples grow, and the
reconstruction's bias with it. Default: whole-light probes where the scene bounces diffusely (`max_diffuse_depth` > 0),
with phase 2 at 2 samples in converged pixels and 16 elsewhere; direct-light probes otherwise, at 4 and 32 (without
diffuse bounces whole-light probes cost about 10% more and gain nothing). This changes the split chosen at the start
(phase 2 alone carrying the indirect light) where diffuse bounces exist; `probe_full=0` restores it.

What it trades: per-pixel noise for low-frequency error. The reconstruction's error is smooth (faint blotches at the
probes' spacing, ten times magnified in the error image), so the relative MSE falls twelve-fold while the 8 x 8 block
error stays about XPU2's at 9 samples a pixel.

## 13. Frames that accumulate: jitter, and phase 1's weight over frames (2026-11-19)

The user: "jitter the probes across frames", so that the reconstruction's blotches become noise that frames average.

- **Jitter** (`jitter`, `SurfaceOptions::ox, oy`, the piece's header): each frame's root lattice offset within a stride
  by the R2 sequence, and its samples drawn afresh (`Plan::seed` + 7919 k); frame 0 keeps both, so it is the single
  frame's picture. `evaluate` finds the root quad from the offset.
- **What it showed.** Averaging finished frames, jittered or not, gave the same error at every count to 64 frames: the
  blotches were the probes' noise, which fresh seeds already average, and what stayed (a darkening of 0.02%) is
  one-signed: linear interpolation of light that bends sits on the same side of it wherever the probes are, so moving
  them cannot average it away.
- **What was wrong instead:** averaging finished frames keeps phase 1's weight m / (m + N) at every count, so its bias
  never fades, against the bias policy chosen at the start. **The convergent accumulation** (`accumulate`): each
  pixel's beauty and direct light (times their samples), its samples (all, and full paths), phase 1's reconstruction
  and weight summed over K frames and combined once, as one frame is, with phase 1 counting as mean(m) K^p samples
  against phase 2's sum. p = 1 is averaging; p < 1 lets phase 1's weight, and its bias, fall as phase 2's samples pile
  up (p = 0.5 by default: p = 0 removes the bias fastest but leaves phase 2's noise).
- Jitter and the convergent accumulation together take a little more of the darkening (0.99989 against 0.99981 at 64
  frames with diffuse bounces) for 5 to 8% of a frame and a third more per-pixel error: jitter stays an option, off.

## 14. Scenes of many meshes: convergence by coverage (2026-11-20)

The user: "start with fix 1" (after Sponza, RESULTS.md section 12).

- **Coverage** (`VirtualSurface::covered`, option `coverage`, on): a quad whose probes are not on one connected mesh, or
  whose patches stopped short or are crossed by a mesh's border, still converges where the four patches together cover
  every pixel centre of it and its margin, whatever their meshes. The tests after it hold the covering triangles to the
  reconstruction (each patch on its own mesh now) and allow nothing else in front, so the covering surface is the
  visible one: one connected mesh was sufficient, never necessary.
- **Probe samples where they are read** (`VirtualSurface::usedSites`): in one frame, only the corners of converged
  leaves take a probe's extra samples; a probe that stands where nothing converged gets its pixel's samples alone. On
  Sponza that halved the frame; on the test scene it saved a fifth (silhouette probes' pixels lose their extra direct
  samples, a little noise).

## 15. The floor (2026-11-20)

The user: "start with the floor": where little of the frame converges, Rhea renders as XPU2 does, so that it is never
worse than XPU2.

- **The test:** after the first geometric pass, the share of the frame its root quads converged
  (`VirtualSurface::firstPassArea`). Below `floor_area` (30%) the passes stop (`floored`), no probe takes samples, and
  the frame is XPU2's own: `floor_spp` samples every pixel (9 by default, the counts these tests compare XPU2 at), no
  sample map, no gather tiles, phase 1's weight 0. The first pass separates the scenes plainly: 92% on the test scene,
  8% on Sponza.
- **In a sequence** the test runs each frame, and pipelined the first pass is the CPU's work under the GPU's previous
  frame: the floor then costs nothing.
- What it does not do: give the floored frame what Rhea could have reconstructed in its 8%. A partial floor (probes
  only in the regions that converge) would; the first pass's quads say where.

## 16. Demodulated light: dividing out the surface's colour (2026-11-20)

The user: "divide out the surface colour" (irradiance caching's practice): probes interpolate light, not texture.

- **Colour:** the frame's albedo output (MoonRay's material AOV `albedo`, `RenderOutput("/rhea_albedo")`, added by
  `run_rhea.py`) at the first hit, averaged over each pixel's samples, probes' included. In one frame it is known for
  every pixel when the reconstruction runs.
- **The light interpolated** (`evaluate`): each corner's light divided by its colour (per channel, never by less than the
  floor 0.02), interpolated, and multiplied by the pixel's colour; plain radiance where a corner or the pixel is darker
  than the floor (metal, emitters, the sky). The curvature term and the radiance-edge rule read the same demodulated
  light (`VirtualSurface::lightOf`), so a texture's edge is not a light edge.
- **Option `demod`** (on): one frame and sequences. What it does not do: a surface whose light is not its colour times
  an irradiance (specular, emission) is scaled by the colour ratio between probes; the weight m / (m + N) is what
  corrects it.

## 17. Phase 2 capped: convergence at rest (2026-11-20)

The user: "the convergence should happen at rest, and phase 2 dominates, so then we should make phase two limited to
1-2 samples".

- **The cap** (`phase2_max`, 2): phase 2's samples a pixel in a frame, at most, whatever the probes say (`n_lo`, `n_hi`,
  `n_bg` and the floor's `floor_spp` all clipped to it). A frame then costs about what XPU2's 2 samples cost, while the
  camera moves.
- **At rest** the frames accumulate (section 13): phase 2's samples pile up and phase 1's weight fades as
  mean(m) K^p against them. With frames this cheap the weight phase 1 starts with (`m0`) and how it fades (`accum_power`)
  decide the picture: a weight that stays too long keeps the interpolation's bias after the noise has gone.

## 18. Persistent probes (2026-11-20)

The user: "it would also be faster if the probes are persistent instead of recomputing each frame", "since the probes
are persistent and reconstruct the geometry, there shouldnt be extra probes where geometry has already been discovered"
(frame by frame). The reconstruction triangulates the persistent probes; a probe's light fades older samples when the
camera moves; the GPU's own camera rays verify the reconstruction (`persist`, `rhea/persistent.h`).

- **A probe** is a point on a plan mesh's triangle (mesh, triangle, barycentrics, its point) with its light and colour
  summed over the frames it was sampled in, times their samples.
- **Each frame, before the GPU** (the CPU, pipelined under the last frame): the known probes are lifted onto the new
  camera's frame and kept where a camera ray at their raster point still meets their own triangle (a CPU ray each: what
  lies in front of a probe is what hides it). New probes go only where the last frame asked for them: an 8 x 8 cell
  (`cell`) whose verification failed, or one that holds no probe and did not meet sky. One a cell a frame, at a pixel
  jittered by the frame, never within 2 pixels (`spacing`) of another.
- **The triangulation:** the frame's probes by their raster points, Delaunay (`rhea/delaunay.h`: Delaunator's sweep-hull
  insertion with Lawson flips, ISC license), then flipped to the Bregman Delaunay triangulation of the
  inverse-depth lift: a convex quad takes the diagonal of the lower hull (`quadDiagonal`), a few passes. Where a
  triangle's sandwich gap over its pixels passes the tolerance, a probe goes at its centre and the triangulation is made
  again (`gap_passes`, 2). This is the quadtree's geometric convergence (section 2) on points that stay: a surface
  already resolved takes no new probe.
- **Samples:** a new probe's pixel takes `probe_spp` samples, a known one's `keep_spp` (4); phase 2 the cap's (section
  17): `n_lo` inside triangles whose gap passed, `n_hi` elsewhere, `n_bg` in sky cells.
- **After the frame:** each probe in it takes its pixel's light and colour, the sums first faded by `fade` (0.95) when
  the camera has moved, so light that depends on the view follows. 0.8 was tried first: a moving camera's probes then
  hold about 20 samples, and their noise showed as block error (RESULTS.md 16). A probe takes nothing where its pixel's
  depths say the samples met more than its own surface (`clean_absorb`: the probe's tangent plane holds the pixel's
  depth min and max, as in the verification below): a kept probe can come to lie in a pixel across an edge. The
  reconstruction interpolates each pixel's light over its triangle, demodulated as section 16, and its inverse depth is
  the triangle's plane.
- **Verification on the GPU:** phase 2's own camera rays carry it. Two depth outputs (`/rhea_depth_min`,
  `/rhea_depth_max`: the state variable depth with the min and max math filters) hold the nearest and farthest first hit
  among the pixel's samples. A pixel passes where both lie within the triangle's plane over the pixel's footprint,
  widened by the tolerance, or where no triangle is and no sample hit. A pixel that fails takes no phase 1 this frame
  (m 0) and asks for a probe in its cell for the next. The radial scans and the CPU's exactness tests (coverage,
  creases, occluders) have no part: what a pixel sees is what the GPU's samples meet.
- **The combination** is section 12's or 7's with the latest reconstruction as phase 1; accumulated frames take it as it
  stands now (its probes' sums already hold the frames before).
- **A moving camera** is a yaw in the camera's own space: XPU2's camera holds render space beside its node transform
  (`render2World`, `world2render` and its 3 x 4 form, which the depth outputs and the perspective rays' directions go
  through), and the sequence turns all of them, as XPU2's camera-only update does.
- **Defaults by mode:** with persistent probes phase 1 counts as `m0` 32 samples and its weight does not grow over
  accumulated frames (`accum_power` 0): a probe's sums already hold the frames before (RESULTS.md 16).
- What it does not do yet: a fade by how far a probe's light departs from its mean (not a fixed rate), pruning probes
  that have left the frame for good, a floor, moving geometry (a probe is a point on a triangle at rest).

## 19. Falling back to XPU2: gracefully (2026-11-20)

The user: "the fallback from Rhea to XPU2 RT should be graceful, not restarts", and Rhea may "serve biased-dominant at
first since that can be cheap on gpu".

- Biased-dominant first is what the combination does: in one frame phase 1 counts as `m0` samples against phase 2's 2,
  and as phase 2's samples pile up at rest its weight m / (m + N) falls, the picture converging to the unbiased one.
- Phase 2's samples are XPU2's own samples. A fallback, of a pixel, a region or the frame, is phase 1's weight going
  to 0, faded over frames, while phase 2's sample sums carry on: never a buffer reset or a frame-wide switch of engines.
  Coming back fades the weight in.
- Persistent probes already fall back so, pixel by pixel: a pixel the verification fails, or whose triangle is not
  trusted, takes m 0 that frame, and the accumulated weight is the mean over frames. The quadtree mode's whole-frame
  floor (section 15) is the abrupt kind: the floor that ships fades instead.
- **In the kit** (the user, for when it goes in): an opt-in in the preview preferences under XPU2 RT, "XPU2 RT
  (Rhea)", XPU2 RT staying the default; it follows drags; probes live in a session-only cache (never on disk) keyed by
  mesh: on a light or material edit their light fades and their places stay, on a mesh's geometry edit its probes go,
  a memory budget evicts the probes unseen longest, and a probe's point is made again each frame from its triangle and
  barycentrics, so moving and deforming meshes carry their probes.
- **Cameras** (the user: "rhea should practically support all camera features as in moonlightIPR"). Today the lift is
  a still pinhole perspective camera's. Depth of field and motion blur already fall back pixel by pixel (the
  verification fails where lens or shutter samples meet different surfaces) and gain nothing there until phase 1 is
  blurred by the circle of confusion or the motion; an orthographic camera needs its own lift (depth, not inverse
  depth, is linear across a plane); spherical and dome cameras keep the triangulation but rest on the verification
  alone, planes no longer staying planes in the picture.

## 20. The denoiser (2026-11-20)

The user: "the virtual surface should work as a denoiser's guide as well".

- **The denoiser** is the kit's realtime one: XPU2's `GpuLane::Denoiser`, OptiX's HDR model with albedo and normal
  guides, the albedo cleaned first (the kit's default), its inputs prepared as `xpu2_session.cc`'s realtime picture
  prepares them (colour clamped at 0, albedo to [0, 1]). Option `denoise` (with `seq_ref`): each scored frame, Rhea's
  and XPU2's, written as `dn-<variant>-<frame>`.
- **The guides:** the albedo output; the normal output (`/rhea_normal`, the state variable N, as the kit's
  `denoise_normal`) as it is, and projected onto the camera's axes as the kit's realtime does; and the virtual surface's
  normals: each probe's mesh triangle's normal in camera space, facing the camera, interpolated over the
  reconstruction's triangle where the frame's verification held, the normal output's elsewhere.
- **Variants:** XPU2's frame and Rhea's with each normal guide; Rhea's with the virtual surface's normals; Rhea's left as
  it is where phase 1 held (trusted and verified), denoised elsewhere.
- What the measurements say (RESULTS.md 17): a denoiser removes fine noise, and Rhea's interpolation turns noise into
  blotches the size of its triangles, which a denoiser keeps as picture. A guide that only marks edges cannot change
  that; where the virtual surface can serve a denoiser is in time: telling which of the last frames' samples still
  belong to a pixel (RESULTS.md 18, Open).

## 21. XPU2 RT (Rhea) in the kit (2026-11-20)

The user: "let's now bring Rhea into the kit for testing. We'll use it as the default XPU2 RT engine, as we noted it'll
gracefully switch to old XPU2 in areas that Rhea has issues with. It should have "follow drag" option like
MoonLightIPR, and like old XPU2 realtime it should only have beauty and denoised beauty"; "the status indicator should
say XPU2 Rhea active when realtime is on".

- **The engine** (`rhea/rhea_realtime.h`, `rhea::Realtime`): section 18's persistent probes as a class the XPU2 session
  runs. `prepare` makes a frame's plan from the session's (its camera current): the field's probes, the sample map (the
  cap's phase 2, probes' extra samples), gather tiles, the first hit alone past phase 2's samples, sampling generations
  off (a sample map is read only without them). `finish` makes the frame's picture and sums it with the frames since the
  camera last moved, as XPU2's result (rgba, counts, AOV values the sums'), so the session publishes, denoises and writes
  it as its own. At rest phase 2's samples a frame double each frame up to 32, so the sums gather at XPU2's pace.
  `rhea_engine.cc realtime=1` runs the class on the test paths: the same scores as the engine's own runs (RESULTS.md).
- **In the session** (`xpu2_session.cc`): with `XPU2_SESSION_RT_ENGINE=rhea` a realtime frame (the kit's RT) is Rhea's
  frames in place of XPU2's one render: short frames until a command comes (each drag step, each edit), a stop (Pause:
  the picture in hand), or phase 2's samples reach the frame's samples a pixel. The probes live across frames: a camera
  move keeps them, any other edit, or other geometry (a coarse first pass's full plan), forgets them. A scene Rhea does
  not take (`rhea::unsupported`: not a perspective camera, depth of field, motion blur, a sample map, the outputs
  missing) is XPU2's frame as before, and so is anything not realtime. The session says which renders each frame when
  it changes; the kit's status reads it: "XPU2 Rhea active" or "XPU2 active".
- **In the kit:** Preferences, under XPU2 RT Sample %: XPU2 RT engine (Rhea, the default, or XPU2) and XPU2 RT follows
  drags (off by default, as MoonLightIPR's Follow drags). `render.py` gives a realtime scene XPU2 renders with Rhea
  chosen Rhea's five outputs (`rdla.rhea_lines`, a file of their own). The views are XPU2 RT's: Beauty and Denoised
  Beauty (`panel._limit_buffers`, unchanged). Followed drags poll the viewport's camera as MoonLightIPR's do and send
  each step as a move of the camera alone (`incremental.move_only`), rendered as it comes; the drag's end is read the
  usual way at the release.
- **Its XPU2:** Rhea's frames need XPU2's per-tile depth, gather tiles and first-hit-only samples (section 9, 10), so
  the kit's XPU2 GPU programs are this branch's: Compile XPU2 Shaders once more after installing.
- Not yet: the CPU's part pipelined under the GPU's frame (section 11; here it runs in turn), the probes kept by mesh
  across edits (the session-only cache). The cameras: section 22.

## 22. Rhea's cameras (2026-11-20)

The user: "work on getting camera features compatible with rhea" (as MoonLightIPR draws them: perspective with depth of
field and bokeh, orthographic, spherical, fisheye and dome, and motion blur).

- **The view** (`rhea/view.h`, `rhea::View`, the persistent probes' camera; the quadtree keeps bvd.h's Frame): where a
  trace-space point lands in the picture and its lifted depth w, the chief ray through a pixel (XPU2's own
  `cameraSampleAt` at the lens' centre and the shutter's open), and a probe's tangent plane in the lifted space.
  - Perspective: Frame's lift, from the camera's focal point (a stereo eye's, where perspectiveRay starts), w = 1 / depth.
  - Orthographic: the picture is affine in camera space, so a plane stays a plane in (x, y, depth); w = 1 - depth / K,
    K twice the farthest depth the scene's bounds reach from the camera, so w falls as depth grows and stays in (0, 1].
  - Spherical, fisheye and dome (directional): a point's place is found from the camera's own rays by Gauss-Newton,
    from where the probe was last seen (or a coarse grid of the picture's rays); w = 1 / distance; tangent planes by
    the lifts of points a pixel apart on the probe's triangle. No plane stays a plane here: the GPU's verification is
    what holds the reconstruction to the picture.
  - Raster places are the picture's own: a render region's offset is taken out, as XPU2's rays put it in.
- **Depth of field and motion blur** keep the pinhole at the lens' centre and the shutter's open. Where a pixel's
  samples meet more than the triangle's plane holds (out of focus on a slanted surface, moving), its verification fails
  and it is XPU2's samples alone; in focus and still, it is Rhea's.
- **Verification** compares the depth outputs through the camera's own w (1 / depth, or 1 - depth / K).
- **Cells that keep failing** (out of focus, moving, an edge) take no new probe once they hold four (`maxPerCell`):
  more probes do not help there, and depth of field otherwise filled the frame with them.
- **Phase 1's light summed by its weight.** At rest each frame adds phase 1's weight and its light times that weight;
  the combination's light is their ratio. With the latest reconstruction and the weight of all frames, a pixel that
  verified in some frames and not the latest took the weight of those frames and the latest reconstruction's light, 0
  where it does not verify: out of focus, where verification comes and goes, the picture went 1.2% dark.
- **One sequence at rest** (`Plan::sampleBase`, XPU2): each pixel's samples in a frame at rest continue those it had
  (the frame's index plus its base, the seed held), so that the frames' samples stratify together as one frame's
  would. Drawn afresh each frame (a new seed, indices from 0), five frames of 2, 4, 8, 16 and 32 samples were noisier
  than XPU2's 32 in one go wherever phase 1 is not used. The sample map and the depth limit still read the frame's own
  index. Empty, XPU2's frames are as they were.
- **Directional cameras' phase 1 counts 8 samples** (`m0Directional`), not 32: their light interpolated over triangles
  the lens bends carries a one-signed bias that at 32 showed against XPU2's at the same samples (RESULTS.md 18).
- Refused (XPU2's frames as before): a bake camera, a dome's stereo eyes, an inside-out spherical camera.
- Tried and left off: a pixel verifies only where its alpha is whole (misses leave no depth). It held back probes that
  were right on the wide cameras, and the out-of-focus bias it was meant for was the summing above.

## 23. Slanted surfaces, and the frame's samples at rest (2026-11-20)

The user: "i think with the issue with Sponza is that Rhea needs another plane that can handle slanted planes. We can
create another virtualized plane to triangulate the angle".

- **Sponza in XPU2's session** (192 x 108, a realtime frame of 32): Rhea runs on it now (the quadtree's first pass had
  converged 8% and floored): 93% of the picture verified, phase 1 in 13%. Of the pixels verified, a triangle's
  sandwich gap held back 46 to 51% edge on (|N.z| under 0.1) and 22% face on; a light edge, 5 to 10% edge on and 37%
  face on (`rhea/tools/slant_study.py`).
- **The surface's own plane** (`FieldOptions::slant`, `planeLight`): a triangle's geometric fit judged along its
  surface's normal, the gap's tolerance in the lifted depth tol / cos (the surface's angle to the camera, at most 20
  times); and its light interpolated over the surface, each corner weighted by its w (perspective-correct). On Sponza
  the gap's share edge on fell from 51% to 46%, the rest as it was; on the cameras it is neutral but for the spherical
  camera's block error (1.69e-4 to 1.62e-4 with the light over the surface). Kept: they are right, and cost nothing.
  The gaps that remain on Sponza's slanted surfaces are geometry (bricks, tiles, arches meeting), not the lift's
  magnification.
- **The frame's samples at rest** (`RealtimeOptions::target`): at rest no pixel takes more phase 2 samples than it lacks
  of the frame's. The doubling frames had overshot to about 62 a pixel (the last of five doubling the cost for 2), so
  the cameras' table (RESULTS.md 18) compared Rhea at about 62 with XPU2 at 32; corrected there.
- **Each Rhea frame in the MoonRay Terminal**: its probes' time and count, the renderer's, the render's (launches, GPU
  samples, fine-detail tiles, provisional samples), the finish's. On Sponza the CPU's part is 0.02 s a frame; the first
  frame carries the new probes' 64 samples and the textures' first reads.

## 24. XPU2 renders the camera at rest (2026-11-21)

The user: "let XPU2 handle the camera at rest, and Rhea handle drags and camera moves".

- **A camera move** (a camera-only edit, probes in hand): one frame of Rhea's for where the camera now is, shown as soon
  as it lands (`rhea::Realtime::prepare`, `finish`).
- **Then, the camera at rest:** XPU2's own realtime frame (its sampling generations: its samples where the noise is),
  each of its pictures folded into Rhea's sums as it comes (`merge`): its samples full paths, its direct light its
  outputs'. Rhea's part (phase 1 and its own samples) fades as (1 - fraction)^2, so the frame begins as Rhea's picture
  and ends as XPU2's own, exactly (kept whole, Rhea's few even samples stood beside XPU2's in pixels its generations had
  left early, and the frame ended a little noisier). No restart either way: a move during XPU2's frame stops it and the
  next frame is Rhea's.
- **The probes learn from XPU2** (`absorbRest`): its frame's light as far as it came (a move may stop it; on a heavy
  scene the first may never end before a drag), each pixel's samples its weight, goes into the probes, so the next move
  begins with probes lit by many samples at no cost of the GPU's. A probe with no light yet takes a new probe's samples
  in Rhea's next frame.
- **A new scene, or an edit other than the camera** (the probes forgotten): the probes placed for the camera on the CPU
  (`place`, no frame of Rhea's), XPU2's frame, and the probes lit by it.

- **Probes, how many** (the user: "would it be performant if the probes were culled if at most one probe reached a mesh,
  so that there aren't redundant reconstructions from each probe hitting the same mesh?"). A probe is a sample of
  light as much as of geometry, and light varies over a mesh (shadows, falloff): one a mesh would light each mesh
  evenly. Their cost: about 0.02 s of the CPU's a frame and 5 to 10% of a moving frame's GPU samples on the test scene;
  on Sponza's first frame, before XPU2 lit them, 111k of the frame's 152k samples (1,734 new probes at 64). Planned:
  probes pruned where their neighbours already predict their light (flat, evenly lit regions keep few), and fewer
  samples for probes born in a move now that XPU2's frames at rest light the rest.
- **The probes' budget** (`RealtimeOptions::probeShare`, 0.5): a frame's probe samples at most half of phase 2's, the
  known probes' keepSpp first, the new or unlit ones sharing the rest (never fewer than keepSpp nor more than probeSpp).
  On Sponza a drag begun before XPU2's first frame at rest had lit the probes found 2,114 of them unlit, at 64 samples
  each: 135k of the frame's 176k samples, 8.5 s, longer than the drag's steps, so no frame of Rhea's was ever shown.
- **Textures as the card holds them** (`Plan::residentTextures`, XPU2): a camera move's frame asks for no fine-detail
  tile; a texel whose tile is not on the card is read from the nearest level up that is (the coarse levels always
  are: a texture's average colour, or a few dozen texels across), as the sample's own, nothing rendered again. Once
  XPU2's frames at rest have brought a texture's tiles, a move shows them. The user: "the textures on first phase is too
  heavy, it should just get the average color of the texture which would be of lower quality, then the textures can
  stream in once standard XPU2 realtime kicks in". On Sponza's first frame 147k tiles had streamed and 153k provisional
  samples were rendered again. The demodulated light keeps the probes right whichever detail lit them: a move's frame
  divides out the coarse colour, XPU2's the fine.

## 25. Rhea's virtual planes: three perpetual layers (2026-11-21)

The user: "there should be a virtual plane that is camera resolution size that is behind any geometry. This can be
calculated by the z-buffer"; "so Rhea concerning the virtualized planes, theres the back plane, and the slanted plane
(s) (to capture left-right grazing angles), and the front hyperplane. these need to be perpetual components to capture
any scene for its first pass".

Rhea's virtual geometry becomes three layers, each there from a scene's first pass, each pixel taken by the one that
holds for it (the GPU's verification decides):

- **The front hyperplane:** the lifted space (x, y, w) where the probes' tangent planes are hyperplanes and their
  Bregman Delaunay triangulation lives (sections 2, 18): surfaces facing the camera, near and middle.
- **The slanted planes:** surfaces at grazing angles, left and right (walls running away from the camera), each
  triangulated in its own plane's coordinates, where its probes are not foreshortened: a pixel's ray meets the plane,
  its light interpolated over the plane's triangles in world space. On Sponza the front hyperplane's gap holds back half
  of the edge-on pixels it verifies (section 23).
- **The back plane:** camera resolution, behind all geometry, made from the z-buffer (the depth outputs): each pixel's
  depth and light. On a camera move each pixel is reprojected by its depth into the new view and kept where the new
  frame's depths say it is still what the pixel sees: distant objects and the background, too small or too far for
  probes, have per-pixel light from the first frame on.

**As built** (`rhea/planes.h`, wired into `Realtime::finish` and `absorbRest`; RESULTS.md section 20). A pixel of a camera
move's frame takes phase 1 from the first layer that holds for it, front, then slanted, then back, each judged by the
frame's own depths:

- **The front hyperplane:** as before (trusted and verified).
- **The slanted planes** (`PlanarLayer`): the frame's probes joined along the front triangulation's edges where their
  normals agree within 3 degrees and each lies on the other's plane (within the tolerance times its depth); a region of
  three probes or more is triangulated in its own plane's coordinates (two axes in the plane), its triangles kept to
  sides of at most 4 cells (a region's triangulation spans its convex hull, whose long sides cross what the region does
  not hold), drawn into the picture nearest first. A pixel takes its plane where the front triangle failed for its
  geometry (a gap, the verification, none), never where it was refused for its light (a light edge: a plane's larger
  triangle has corners that agree across the shadow), and only where its depths lie on the plane (`planeHolds`). Its light
  is the corners', demodulated, perspective-correct over the plane. None for spherical, fisheye and dome cameras (a
  plane does not lift to a plane). Its light counts for a quarter of the probes' (`planarWeight`): against the
  reference it was 2 to 3 times better than the pixels' own samples, and on Sponza 4 to 22% bright in some frames.
- **The back plane** (`BackPlane`): camera resolution, a pixel each where the picture met one surface (its nearest and
  farthest depths within twice the tolerance): the light its surface reflects (the beauty less the emission output: a
  light seen in front of a wall has no depth of its own, and kept as the wall's it went with the wall on a move, a
  white blob where the light no longer was), not demodulated (glossy light divided by a dark colour and multiplied by
  another came back 2 to 3 times too bright, and the frame at rest's fine texture beats a move's coarse one), its weight
  the samples behind it. A camera move's frame looks it up from its own depths (`gather`): each pixel's point found
  where it lay in the stored view, its light blended bilinearly from the four stored pixels about it that saw that
  surface (lifted depths within reach), with the pixel's own emission added; the first version lifted each stored point
  to the pixel it landed in, its texture and edges up to half a pixel off, and its light was half as good. The frame's
  samples then fold into what it found (faded by 0.95 for the move), and XPU2's frame at rest folds its samples into the
  same camera's: the back plane gathers samples over the frames as the probes do. Weight: its samples, at most m0.
- **Fewer probes:** a cell any layer holds asks for no new probe (`quietNeed`), the start of the user's culling question
  (section 24): the planes take over where the front triangulation would have asked for more probes.

The CPU's part grows by the planes (about 20 ms a frame on the test scene at 320 x 240): on a scene whose moves come 0.3
s apart that is XPU2's samples given up; on Sponza (4 s) nothing. The perspective and orthographic cameras find a
pixel's point from its depth without a camera ray.

## 26. Drags (2026-11-21)

The user: "right now on camera drag, xpu2 realtime sometimes fails and falls back to XPU. Rhea just doesn't update fast
enough even on simple scenes".

**The fallback** was a crash of Rhea's: the back plane's store read its prior light through a null pointer where there
was none (XPU2's first frame of a scene, or the first after an edit, run to its end before any camera move), and the
session ended (0xC0000005 reading 0x30); the kit then renders the preview with MoonRay XPU. The harness had never let
such a frame end (each test's first move stopped it); a drag begun from a picture at rest does.

**Too slow.** A frame of Rhea's is shown only once it has landed: on the test scene 0.2 s at 640 x 360 and 1.15 s at
1280 x 720 (22,000 probes at 8-pixel cells), while the kit sends a drag's steps about 60 ms apart (panel.py's timer), so
during a drag no frame of Rhea's was ever shown; a step's first picture came 2.5 to 5 times later than XPU2's alone.
Three changes:

- **The warp** (`Realtime::warpTo`): each camera move first shows the last picture moved into the new view, each pixel
  lifted by its own depth output and the nearest kept, the holes a move opens filled from the farthest neighbour (what
  lay behind), its outputs moved with it and its depth outputs the new view's (so that it can be moved again). No GPU
  work: 17 to 23 ms at 640 x 360, 64 to 75 ms at 1280 x 720. Not for spherical, fisheye and dome cameras (their lift is a
  search a pixel). XPU2's pictures of the move fold into it (`mergeWarp`) where their depths hold its points, the warp
  counting as 8 samples (a filled hole as 2) and fading as XPU2's frame goes on. A frame a move stops gives no picture
  of its own: the session keeps the last one it published.
- **No frame of Rhea's while dragging:** a move that comes before Rhea's last frame would have landed (or whose frame
  the move stopped) goes to XPU2's frame at once, with the warp; the probes and the back plane still learn from XPU2's
  frames. Rhea's own frame stays for moves far enough apart that it lands (Sponza's).
- **The drag's next step looked for before the GPU** (`dragHold`, 80 ms): within a drag (Rhea's frame for the last move
  stopped by this one, until XPU2's frame ends or runs longer than Rhea's would; or a move begun within 0.15 s of the
  last) the warp is shown and the next step waited for a moment; when it comes, nothing of the GPU's has begun, where a
  frame begun took 0.2 s to stop at 720p. Steps then go through every 80 ms at 640 x 360 and at 1280 x 720 alike (the
  kit's 60 ms and the session's own), each with its picture 10 ms (640 x 360) or 37 ms (720p) after it. A move on its own
  goes to the GPU at once: held, the test scene's moves 0.33 s apart lost a quarter of XPU2's time and doubled their
  error. The time between moves alone does not tell a drag: once one step goes to the GPU its stop spaces the next
  past any threshold, and the drag stays slow (0.22 s a step at 720p).
- **Probe cells by the picture's size** (`cellsByPicture`): the cell grows with the square root of the pixels over 320 x
  240's, so 1,100 probes at 1280 x 720 where there had been 22,000 (placing them 0.06 s, not 0.12).
- **No copies of the picture:** the warp's picture and the last one published are Realtime's own vectors, swapped, not
  copied (70 MB a picture at 720p with its outputs).

**Pruning** (the user's culling question; `ProbeField::prune`): after a move's frame, a probe whose neighbours all lie on
its plane (its star closed) goes dormant where their light, fitted linearly over the picture, gives its own within its
noise (twice the standard error from the spread of the lights it took), never past 10% nor short of 3%; its neighbours
wait for the next frame. A dormant probe takes no samples and no place in the triangulation but holds its cell (no new
probe there), and wakes where its cell's verification fails or the reconstruction at its point departs from its light.
On the test scene it puts 130 to 250 probes to sleep a frame, on Sponza 0 to 12 (its probes' light too noisy to judge);
the pictures are the same with it and without (RESULTS.md section 21): at these sizes the probes' samples are a few
thousand of a frame's hundreds of thousands, so it saves little yet.

**Rhea's own frame, cheaper** (a separate move's: drags take none). At 1280 x 720 it had taken 0.73 to 0.82 s (0.1 s
placing probes, 0.35 s of the GPU's, 0.32 s of the CPU's after), now 0.53 s; on Sponza 3.1 s, now 2.0:

- the CPU's passes over the pixels a row at a time on the field's threads (the outputs read, the verification a cell
  row a task, the layers, the reflected light, the picture), where they had been one thread's;
- the sums since the camera moved kept from move to move (written by the first frame, not allocated and zeroed: 200 MB
  a move at 720p), the outputs kept as the frame's own floats, not summed in doubles and divided again;
- the gather tiles' order by a counting sort (samples a pixel are small numbers), not n log n over every pixel;
- one sample a pixel where the probes' triangle holds (`trustedSpp`, two before): 0.95 million samples, not 1.7, at
  720p; on Sponza 46,000, not 62,000, and the frame landing a second sooner gave XPU2's frame after it the time.

**The kit on Modo's thread** (XPU2 RT's drags in Modo, `tools/probe_rhea_drag.py`): each step's render asked for took
45 ms of Modo's thread, a third of it finding the kit's folder again and again (395 path resolutions in 44 ticks: the
kit's mark, `runtime.json`, looked for at every Preferences made where the kit has none, as the personal kit has none;
XPU2's runtime looked for at every tick). Both are now found once (`native.kit_root`, `installation_id`,
`xpu2_available`): a kit is installed with Modo closed.

## 27. The geometry cache for realtime (2026-11-21)

The user: "there should be a geometry cache so that realtime is improved". XPU2 had one (`cpu_scene.h`: a tessellated
mesh kept on disk in the Cache folder's `xpu2-geometry`, by a key of what shaped it), for displaced meshes and plain ones.
Modo's realtime preview kept almost none of a scene's subdivision surfaces: 9Spheres' nine meshes were tessellated again
at every start, one kept. Two rules had left them out:

- **Subdivision without displacement** was in neither rule (the first asked for displacement, the second refused
  subdivision): now in the first, keyed apart (`subdivision|` and its piece).
- **A dicing camera** refused every mesh: Modo's preview names one wherever the scene's displacement tessellation is
  fixed (`host.py`: the render camera, or the one chosen, held at the dicing frame), and the key held only the render
  camera's frustums. The dicing camera shapes only adaptive tessellation; an adaptive mesh's key now holds its frustums
  too, made by the same function the tessellation takes them from (`dicingFrustums`), so that the two cannot differ.

The pictures with the cache, without it, and from it (a dicing camera added to the exported 9Spheres, 16 samples,
640 x 480) are the same to the bit. In Modo the second start reuses 8 of 9 meshes (the first had saved 9), tessellation
1.6 -> 0.5 s; one displaced mesh is saved again at every start (something in its key changes between runs: not looked
into). `XPU2_SESSION_GEOMETRY_CACHE_SAY=1` says each mesh's way past the cache.

Not done: the GPU programs (3.5 to 4.4 s of a start in Modo, after the scene's preparation) cannot be made beside it on
another thread: their lane must be made by the thread that feeds it (made so, the session fell back: "GPU context
requires feeder owner"); the preparation would have to move instead, and MoonRay's tessellation takes few threads it did
not start.

## 28. Drag pictures as a mesh gradient (2026-11-21)

The user's video of a drag (a glass dragon over a sea, Denoised Beauty): the first phase "does look visually awful". The
pictures showed three faults of the warp (section 26), each its own:

- **The environment went black.** A pixel that met nothing has no depth, and the warp moved pixels by their depths.
- **Each warp was the next one's source.** A drag's steps come faster than XPU2's frame stops, so nearly every picture
  of a drag was a warp of a warp: what one step lost (the environment, what a move uncovered, a hole the three passes
  left) the next could not move again, and a long drag ended black with a few strips of XPU2's samples.
- **Blocks and facets.** Pixels moved one by one leave gaps where a surface grows; the farthest neighbour filled them, a
  warp of that again, into a mosaic. And the session's denoiser took the pixels XPU2 had not sampled yet as gaps and
  filled them from XPU2's few samples around (`realtimePicture`), throwing the warp away there.

The user's direction: the blotches "could be even more sparse, and look more like a mesh gradient, since we are now
accepting that textures should be represented as averaged colors on first phase"; "color interpolations between the
direct light information, and the thresholds between elevations determine how much a color should interpolate to its
next point" - "cleaner first phases, approximating vector mesh gradients".

So the warp now moves a mesh (`mesh_warp.h`), made once from the picture it moves:

- **Points, sparse where the picture is smooth.** Cells of 16 pixels at 1280 x 720 (scaled with the picture, a power of
  two), halved wherever the depth jumps inside, down to a pixel. A jump between neighbours: the lifted depth (inverse
  depth: affine across a plane, so a grazing floor is no jump) off the line through the two pixels before it by more
  than `warpJump` (3%) of itself, from both sides; the environment against a surface, always.
- **Each point the colour around it, over its own surface.** As far as its coarsest cell reaches (half a 16-pixel cell
  for a coarse corner, a pixel or two at an edge), tent-weighted; a neighbour counts fully while its depth is within
  `warpSoft` (1%) of the point's plane, less and less up to `warpJump`, not at all past it: the elevations' threshold
  deciding how far a colour reaches toward the next point. Textures come out averaged, as phase 1 has them.
- **Drawn as triangles into the new view**, the colours interpolated across them (Gouraud: a mesh gradient), the
  nearest surface winning. The environment's points move as directions (far past the scene), so a turn moves the sky.
- **What no triangle covers** (what lay behind a surface, past the picture's edges, a crack between cells of two sizes)
  is filled from the farthest around it, coarse to fine (push-pull: each coarser level keeps the farthest of its four and
  the mean colour of those as far; then a pixel still empty takes the coarser level's colour bilinearly).

The warp's source is the last picture rendered: Rhea's frame, or XPU2's picture once its samples reach 95% of the pixels
(`warpKeepCoverage`); a warp, or a picture mostly made of one, never is (`warpChain` off). A pixel the warp shows in a
picture of XPU2's is no gap to the denoiser. In the Beauty view Rhea's frame and XPU2's pictures folded into Rhea's or
into the warp, while its frame is short of half, are denoised as pictures with gaps are (`XPU2_SESSION_RHEA_DENOISE`);
the warp, already smooth, and XPU2's frame at rest are shown as they are.

Switches: `XPU2_SESSION_RHEA_WARP_MESH` (0: pixel by pixel), `_WARP_CELL`, `_WARP_JUMP`, `_WARP_SOFT`, `_WARP_CHAIN`
(1: as before), `_DENOISE`, `_DENOISE_BELOW`.

## 29. The completion fade (2026-11-22)

The user's design: "whatever is completed in XPU2 shading, that finished buffer should fade in, not show gpu/cpu
squares, but composite into the first phase", with five conditions - a completion signal (finished means a region has
its target samples, not some samples; pixels with few stay as the preview), a feathered fade of 100 to 200 ms, a move
invalidating what the old camera had in flight, the regions where the warp is worst finished first, and a decision on
denoising. And: if the warp with the completion fade looks good, most of sections 3, 8, 18 and 25 (the probes, their
indexer, their persistence, the planes) are off the critical path - the ablation's question.

What XPU2 gave: its realtime frame lays its samples over the whole picture in rounds (the seed, 16 to 19 samples a
pixel in four or five passes, then adaptive passes over the tiles still noisy), and with no noise target no tile drops
out early. "Finished" was the frame's end, everywhere at once; the squares were the devices' cells landing a pass at
different times.

- **Regions** (`Realtime::warpRegions`): the picture's 64-pixel cells (the work grid's) ranked by the warp's doubt over them
  - a pixel the fill made counts 1, an edge or a mixed pixel 0.5, the detail the mesh's average took away (the taps'
  luminance spread over their mean) up to 0.5 - and split into regions of as many cells each (a sixth of the cells, 4 to
  16 regions; `XPU2_SESSION_RHEA_REGIONS`).
- **XPU2's regional seed** (`RenderOptions::regionalBatch`, `async_render.h`): the seed's passes become one pass a region,
  each the whole seed over that region's tiles, in order, at most two out at once; the adaptive passes after them as
  ever. A region is finished when its pass retires - every sample of its seed in the film (`Renderer::retiredPasses`).
  Host code only: the GPU programs are unchanged.
- **The fade** (the session): a finished region's alpha rises over `fadeSeconds` (0.15 s, smoothstep;
  `XPU2_SESSION_RHEA_FADE_SECONDS`); the tiles' alphas blurred twice by [1 2 1] each way and spread bilinearly, an
  unfinished tile's pixels held at 0 (the feather goes inward: no unfinished sample shows). Pictures every 40 ms while
  the frame runs, every 30 ms after it until the last region has faded in. XPU2's picture over the warp by alpha
  (`Realtime::completeWarp`); the end is XPU2's own picture, exactly.
- **A move** stops the frame (its regions and samples in flight with it); the fade is the frame's own; a picture is the
  next warp's source only once 95% of it is wholly XPU2's.
- **Denoising**: in the Beauty view the finished regions fade in raw, as XPU2 RT shows them (denoised while fading and
  raw after, they would pop noisy); in Denoised Beauty the whole picture, warp and regions, goes through the denoiser.

`XPU2_SESSION_RHEA_COMPLETION=0`: XPU2's samples blended into the warp as they come (mergeWarp, section 28). The
completion fade applies where the warp is the picture's first phase (no frame of Rhea's: a drag, or no probes).

**In Modo (2026-11-22).** The user tried it: "probes off is better and the fade works, though the fade in should know
when XPU2's grid has been fully loaded so the fade is seamless" - then, with that, "there's no fade". Three things:

- **Once the grid is in** (`XPU2_SESSION_RHEA_FADE_WHOLE`, on): one fade over the whole picture once every region's
  seed is in, from the warp to XPU2's picture, 0.2 s. Probes are off by default (`XPU2_SESSION_RHEA_PROBES=1` brings
  them back).
- **A camera move that makes the plan again** (the user's dragon over a displaced sea: "not the camera alone: geometry
  tessellated for the camera") had reset Rhea as any edit does, the warp's last picture with it: no warp, so no first
  phase to fade from. The session now knows the edit was the camera's alone (`Scene::cameraEdit`) and forgets only the
  probes (`Realtime::resetProbes`); Rhea's own reset on other geometry keeps the picture too.
- **The fade's own clock.** XPU2 hands a picture over every 0.25 to 0.4 s on that scene, and a 0.2 s fade went from one
  to the next in a step. Once the grid is in, a thread shows the blend every 30 ms, XPU2's pictures only updating the
  latest it blends into. In Denoised Beauty the denoiser (one picture in about 0.25 s with XPU2's frame on the card) ran
  at each step: XPU2's picture is now denoised once, held (`Picture::hold`), and the denoised picture on screen
  cross-faded into it every 30 ms. On the dragon (640 x 360): Beauty 4 pictures across the fade, Denoised Beauty 6
  (relMSE to the frame's end 0.129, 0.112, 0.073, 0.035, 0.011, 0.002), where one picture had stood between before.

**Pictures of whole passes (2026-11-22).** "There shouldn't be black grid XPU2 iterations, that should be hidden until
they're done and there's another fade." XPU2 hands over a picture only once every pass sent out has completed
(`RenderOptions::passPictures`, `Renderer::picturedPasses`): the next adaptive pass waits until the picture of the ones
before it is taken, so none shows a pass part way. The first (the seed's regions all in) fades in over the warp, each
later one over the one before, on the fades' own thread; Denoised Beauty denoises each once and cross-fades. On the
dragon (640 x 360) a frame faded four times, nothing between. `XPU2_SESSION_RHEA_PASS_PICTURES=0`: XPU2's pictures as
they come.

**The release.** "The fade should also occur on mouse release as well when XPU2 realtime takes over." Modo tells of a
viewport's camera once the mouse is let go: the kit sends the camera where it already stands. That edit changed nothing,
but the session took it as a new scene and Rhea's picture went with it. An edit that changes no object now leaves the
scene as it was (`Scene::apply`); a frame with no move after one stopped short (`rheaUnfinished`) keeps the warp, its fade
starting from what is on screen (`Realtime::screenAsWarp`), and a phase one the release stopped part way is finished
first ("rhea should finish its phase one then have xpu2 gracefully follow").

## 30. Drag pictures from colours on the surfaces (2026-11-22)

The user: "currently the color interpolations are screen-space, but it would be better if the interpolations are
object-space, so that there aren't any gaps when the user tries to look behind the model. i'm thinking whichever
projection occurs is done is a radial vignette view, so that the computation is only where the user cares, and the
reprojection gracefully ends outside of this vignette"; and "during drag, the reconstructions should be streamed. the
user should be able to see the radial topology updating in realtime". `rhea/object_warp.h`:

- **The store** (`ObjectStore`): every picture kept as the warp's source adds its colours to cubes on the surfaces it
  shows (trace space, a sparse hash; a finest cube three of that picture's pixels wide, and three coarser sizes; kept by
  the side the surface faces), weighted by the pixel's samples. Positions from the picture's own depth output: no rays.
  Silhouette pixels (the environment, or two depths, in them) add nothing; the environment's pixels go to a map of
  directions. Pictures from other views add to it, so the far side of the model is there once a picture has shown it.
- **A move's picture** (`ObjectWarp`): the CPU lane's scene (Embree) gives each ray its first hit on the meshes as they
  are, coloured from the store (trilinear between cubes, coarser where the finer have none). A grid of rays, its stride
  from a budget inside the vignette (60,000), interpolated where its four corners are one smooth surface; a cell that is
  not takes a ray a pixel. Outside the vignette (75% of the half diagonal, its soft edge a quarter of that) a grid four
  times sparser, its light falling to 0.6 at the corners. What the store has nothing for is filled from the grid around
  it, its doubt 1 (the completion fade's regions take it first).
- **Streamed**: the coarse grid's picture first, then the fine grid in three rings of equal area from the centre out,
  each shown as it lands; the next move stops it.
- On the dragon (640 x 360): the picture in 0.061 s, the first in 0.009 s, 65,857 rays (15,368 at edges, every two pixels
  in the vignette), 12% of them unknown to the store. The coarse picture and the vignette's outside show the coarse grid's
  steps at silhouettes, and the sea seen at a grazing angle comes out in blocks (cubes sized by the old view's pixels).
- `XPU2_SESSION_RHEA_OBJECT_SPACE=0`: the mesh gradient. `XPU2_SESSION_RHEA_VIGNETTE` (0: the whole picture),
  `_VIGNETTE_SOFT`, `_VIGNETTE_DIM`, `_RAYS`, `_RINGS`, `_STORE_SCALE`.

**Grazing surfaces, finer cells, a soft coarse grid, the albedo composite (2026-11-22).** Build 45 showed the coarse
grid's steps along silhouettes, and the sea seen toward the horizon in blocks: a pixel there is far longer along the
surface than across it, and cubes sized by its width left gaps between them. A cube's size now follows a pixel's length
along its surface (one over the cosine between the normal and the ray, at most 8: `_GRAZING`), at the store and at the
lookup; the finest cube is two pixels wide, not three; the coarse grid's picture is blurred over about its step. On the
dragon (640 x 360) the store then knew every ray (12% unknown before), the picture took 0.077 s (first 0.020 s), and it
came close to XPU2's own: the sea's waves, the scales, clean silhouettes.
The user's composite ("re-use those buffers, like z-depth and albedo, with a composite to get cleaner first phases"):
`XPU2_SESSION_RHEA_STORE_ALBEDO=1` keeps each cube's colour, albedo and emission, and the albedo again in cubes half as
wide; a hit's colour is the fine albedo times the cube's light (colour less emission, over albedo), emission added back.
On the dragon it looked all but the same as the colours alone and took 0.196 s (first picture 0.075 s), the store three
times the cells: off by default, to try where textures carry the detail.

**No vignette, no camera effects, FXAA (2026-11-22).** "Much cleaner, we can remove vignette": the fine grid now covers
the whole picture (its stride from the same ray budget), the coarse grid's blurred picture first, then the rings out to
the corners; the vignette's switches are gone. "Rhea phase one should also bypass camera effects ... just depth of field
turned off": phase one's rays are the chief rays (the lens' centre, the shutter's open), so its edges are sharp whatever
XPU2's lens does; where the store has nothing for a hit (a silhouette the lens blurred adds nothing to it), the gap is
filled from its own kind only (surfaces from surfaces, the environment from the environment) and an edge pixel takes the
nearest corner on its own surface, where the environment had bled into the dragon's blurred head as a glow. A lookup
also tries six sizes up before it gives up (two before). "Is it possible for rhea phase 1 to have screen-space
anti-aliasing?": the finished picture goes through FXAA's quality pass (Fxaa, object_warp.h), about 12 ms on the dragon at
640 x 360 (0.091 s against 0.079 s for the picture, 79,535 rays); `XPU2_SESSION_RHEA_AA=0` turns it off.

**Black blocks after a release, the ocean once (2026-11-22).** The user's video: after a drag and its release XPU2's first
pictures showed, black where its first pass had not come yet, and the ocean was worked out again. The kit's realtime for
MoonRay cuts its meshes anew once the view rests far enough from the dicing camera it held through the drag
(moonlightipr_detail.rested: a turn of 60 degrees, or a quarter nearer or farther), and a cut anew is the whole scene sent
again: XPU2 prepared it all, the sea's ocean with it, and Rhea, taking it as a new scene, had nothing to fade from. Two
fixes: Rhea keeps what it last showed through a reset (`Realtime::keepScreen`), and a frame with nothing to warp fades
XPU2's frame in over it for that camera (`screenWarp`; `XPU2_SESSION_RHEA_EDIT_FADE=0`: XPU2's pictures as they come);
any XPU2 picture shown as it is has its unsampled pixels filled from those around (never black). And the kit cuts anew at
rest only where its last scene diced a mesh by the screen (`rdla.LAST_CUT_BY_VIEW`): a realtime sea is diced evenly from
the held camera, the same from every view, so on the dragon scene a release sends nothing and the ocean is worked out
once. On the dragon a whole scene sent again faded four times from the picture on screen, no pixel dark.

**Phase one's speed (2026-11-22).** "Wouldn't it make the first phase more efficient if the direct lighting contribution
were flattened into a 256-color index?": the colours are a small part of its time (the store is about 5 MB on the
dragon), and a palette of HDR light would band the smooth sea and sky; the time was in the rays, the store's lookups
and the passes over the picture. Phase one now has every processor (it comes before XPU2's frame; Rhea's cap of 8 was the
probes' beside it), counts its rays a row at a time (an atomic a ray had every thread on one cache line), keeps its grids
and buffers from step to step, and zeroes the warp picture's outputs only where another warp wrote them. Rays go four at a
time (Embree's packets) where the scene is triangles alone (`XPU2_SESSION_RHEA_PACKETS=0`: one at a time); on the dragon
that made no difference, the rays' time being mostly the store's lookups. On the dragon (640 x 360) a move's picture took
0.056 s (0.079 before), its first picture 0.007 s (0.019): coarse rays 1.2 ms, coarse picture 5.4 ms, the rings' rays
13.6 ms, their pictures 9.2 ms, FXAA 2.3 ms, and 16 ms the session's showing the three pictures before the last. The first
move after a scene's load took 0.086 s (its buffers made).
Then: a ring's picture carries its colour alone (its depth outputs, strided through 18 MB, only in the finished one); the
view the kit shows is looked up once a phase one (each lookup read its view.txt); a ring's picture the kit has no room
for yet is left out; and the finished picture waits for the kit, 50 ms at most - it takes one picture at a time, and a
ring's picture not yet taken had kept the finished one out (one move in a run showed three of its four). The store's
lookups keep a thread's last eight cells at each size (neighbouring rays meet them again). On the dragon a move's
picture took 0.051 to 0.056 s (0.056 before): the lookups' memo gave nothing measurable; showing the three ring pictures
12 to 16 ms, mostly the hand-over itself (a new shared mapping each picture, written whole). Every picture of each move
reached the kit.
The hand-over itself (native-port/modo_shared_image.h, the XPU2 session's and MoonRay's): once the kit has taken a
picture, the next of its size goes into the same mapping, announced again under its name, where each picture had a new
mapping, its pages made anew. The kit reads a picture whole before it acknowledges it, so none is written over while it
reads; one not taken in five seconds is never written again. On the dragon every one of a run's 82 pictures went through
one mapping, each move's four pictures all different, and showing the ring pictures took 9.4 to 10.6 ms (12 to 16 ms):
a move's picture 0.047 to 0.051 s.

**Smooth fills, coarse answers interpolated, the first look (2026-11-22).** The user's video of a car on a studio
backdrop: "clean up much of the splotchy backgrounds ... in coarse areas where the shading is unpredictable, that should
just be handed over to an auto-color interpolation ... it should be first a color interpolation then generate the
coarse-smooth area". The blocks were the push-pull's: a gap took its coarser texel's colour whole. The grid's nodes and the
sky's map now fill by a weighted pull-push (`pullPush`, after The Lumigraph's): each texel short of a whole weight takes
the rest from the coarser level, interpolated bilinearly. And the store's answer is trusted where it came from the
point's own size or the next (a curved scale's few cells are its detail), or from up to three sizes coarser with at least
15% of the cells about the point holding colour; a coarse answer from fewer cells (a block) weighs little, the colour
interpolated from the trusted nodes around it first, the coarse cells counting only where none is near. Trusting only
answers with 30% of their cells (build 53) took a third of the dragon's rays and softened its scales. On the dragon 9 to 11%
of the rays went to the interpolation, the picture as detailed as before, 0.049 s a move.
"When RT gets turned on first, it doesn't use Rhea": the first frame had no picture to move, and XPU2's first pictures
showed as they came. Phase one now has a first look with the store empty: the hits' material colours (the CPU's material,
`CpuBackend::material`), lit from the camera, clay where a material has next to no diffuse colour (glass, water, metal:
black in it), the environment mid grey; XPU2's passes fade in over it as after a move (`XPU2_SESSION_RHEA_FIRST_LOOK=0`:
off). On the dragon it came in 0.022 s, the dragon and the sea in clay.

**A camera move's first picture ahead of the GPU (2026-11-22).** "It's supposed to be realtime ... a camera move in that
car scene takes about 2-3 seconds to update." On the Hyundai test car (1.9M polygons, 640 x 360, both devices,
headless) the session took a camera move in 0.5 ms and Rhea drew it in 0.05 s, but only after XPU2's running frame had
stopped: a stop waited for the GPU's launches out (a launch is at least a sample for each of its 65,536 threads, about
0.9 s on that scene at 72,000 samples a second), 0.25 to 1.3 s; the CPU's workers stopped at once. Launches of an eighth
stopped in 0.18 to 0.3 s but halved the scene's throughput (its frame 71 -> 153 s): left as they were. Instead a Rhea
frame's stop leaves its GPU launches to finish behind it (`RenderOptions::abandonOnCancel`); the next camera move's phase one
is drawn from the CPU's scene right after the move is applied, before any of the GPU's work (`rheaEarlyPhaseOne`, shown as it
is in the beauty or the denoised beauty: the denoiser is the GPU's); then the GPU's launches out are drained (`drainGpu`) and
it takes the new camera. A move sent to its first picture: 0.30 to 1.36 s before, 0.037 to 0.049 s after.
Realtime frames' CPU workers also stop between two samples (renderChunk's cancel); renders finish their chunks as before,
and no XPU2 render's sampling or speed changes. `XPU2_SESSION_RHEA_EARLY=0`: phase one after the GPU again.
XPU2's seed on that scene takes 29 s: Rhea's picture stands that long after a move before XPU2's first fade.

## 31. Drags: phase one alone, its first hits on the card (2026-11-22)

The user: "if we remove phase 2, and have Rhea phase 1 use both gpu/cpu, i think that's where we need to go" (no XPU2
during drags, XPU2 after the release), then "we need to make this drag-fast now that we have both cpu/gpu working in phase 1".

- **The drag's steps marked:** the kit sends each step of a drag XPU2 RT follows with a fifth command line, "drag"
  (`panel` marks the scene `_xpu2_drag`, `persistent` writes the line for XPU2 alone); the release comes without it.
  For a step, the session shows phase one ahead of the GPU and holds there until the next command, no XPU2 renderer made
  (dropping and making one cost about 20 ms each way a step on the car); the card's camera alone follows. The release
  (an edit that changed nothing) makes the renderer, and XPU2's frame fades in over phase one's picture. Held at most
  `XPU2_SESSION_RHEA_DRAG_WAIT` (5 s): the mouse held still that long is a camera at rest. `XPU2_SESSION_RHEA_DRAG_ALONE=0`:
  XPU2's frame after each step as before.
- **First hits on the card:** XPU2's launch mode 5 (`async_gpu.cu` `firstHit`, `GpuLane::firstHits`, its begin and end)
  traces the host's rays, each hit the path tracer's own (`GpuBackend::trace`); the store's lookups stay on the CPU's
  threads. Used where the card's scene is the CPU's (the same meshes), it renders all of it, and nothing of a frame is
  out; else the CPU traces as before. The fine grid's rays, every ring's, go in one launch once the first picture is out.
  `XPU2_SESSION_RHEA_GPU_HITS=0`: the CPU's hits. XPU2's own renders are the same speed (the dragon at 640 x 360, two
  rounds: realtime 15.2-16.5 s against build 59's 15.2-16.8 s, a render 5.65-6.40 s against 5.52-5.74 s).
- **A drag's step's pictures:** its coarse picture and its finished one, the fine grid drawn as one ring (the rings unseen:
  one fill, one picture pass). `XPU2_SESSION_RHEA_DRAG_RINGS=1`: the rings, shown, as before.
- **Lookups:** a lookup climbs at most `lookupUp` (5) sizes from the point's own (`XPU2_SESSION_RHEA_LOOKUP_UP`, -1 all).
  A per-thread cache of the cubes found (empty ones too) made the shading slower, not faster: the cost is the eight
  corners' averaging at two or three sizes, not the table's probes. Not kept.
- The car (1.9M polygons, 640 x 360), a drag of 30 steps 0.6 degrees apart, 50 ms between: phase one 51 ms a step (build
  62, the card or not alike: its rays were not the cost) -> 35 ms (build 66: the card's hits, one ring, two pictures);
  the CPU's hits 49-52 ms there. Its first picture 8 to 9 ms, 12 to 13 ms after the step was applied. Where it goes now:
  rays made 3 ms, the card 4 ms, shading 8 ms, fills 1.4 ms, coarse picture 6 ms, finished picture 5 ms, FXAA 2.5 ms,
  shown 2.4 ms.

## 32. Regions, the head start, learning while dragging, the depth-aware fill (2026-11-22)

- **Regions as they finish** (the user: "the fade in should be smarter, filling in batches of areas instead of waiting for
  the buckets to refine"): XPU2's seed regions, least sure first, fade in as each finishes (`XPU2_SESSION_RHEA_FADE_WHOLE=1`:
  the whole grid at once). On the car the first came 2.9 s after the release (the whole seed: 13 to 29 s).
- **The head start** (`Realtime::headStart`): XPU2's picture with phase one's colour counted as up to 8 samples where
  phase one is sure, dropped where the two part by more than XPU2's noise allows over 3 x 3 pixels; let go over the fade
  at the frame's end, which is XPU2's own. On the glossy car it switched itself off almost everywhere (the store holds
  reflections seen from elsewhere): no gain there; it is for matte surfaces.
- **Learning as samples come** (`Realtime::learn`; "it learns but it does it slowly"): each pixel's new samples at every
  pass, twice a second, and as a frame stops or ends, whatever share they cover; no longer from the kept picture at the
  next move (95% coverage asked, phase one's own colours in it). A drag's step whose view the store knew too little of
  (`XPU2_SESSION_RHEA_FILL_UNKNOWN`, 0.3) starts XPU2's frame at once; a launch on the car (0.9 s) outlasts a 0.25 s step,
  so the stopped frame's GPU samples are harvested by the next command (`rheaHarvest`: the card's film read back after the
  drain, resolved as XPU2 resolves it, learned with that frame's camera). Behind the car and back: the view known on the
  way back 74-77%, 50-53% without the harvest.
- **The status line:** `@@MODO_XPU2 RHEA <known%> <learning>` (and whether the store is cold, section 55); the kit says "Rhea · 81% of the view known · learning" in
  place of XPU2's status, and the picture's line "Rhea" in place of XPU2's sampling.
- **A camera drag's release** is a move alone in the kit (no scene read, hash or text), as its steps were.
- **The depth-aware fill** (`pullPushDepth`, from the research's Bregman divergence in lifted inverse depth): the surfaces'
  unknown nodes take colour only from sources near their own depth (`XPU2_SESSION_RHEA_DEPTH_FILL`, 0.06; 0 the plain fill),
  falling back to the plain fill where none is near. Behind the car the body's silhouette stays sharp against the floor
  and the spoiler stays apart from the body, where the plain fill smeared them; fills 2 -> 5 ms a step.
- **Coarse to fine** (`ObjectWarp::Options::adaptive`; "do the adaptive sampling", the research's refinement within a
  variance): where the fine grid is drawn as one ring (a drag's step), a block of 4 x 4 fine cells whose corners (the coarse
  grid's nodes) are one smooth surface of about one colour (each channel within 6% of their mean brightness) is
  interpolated, another split once in four, each part interpolated or traced whole (`XPU2_SESSION_RHEA_ADAPTIVE=0`: off;
  `XPU2_SESSION_RHEA_ADAPT_COLOUR`). The car's drag: 40,400 rays a step where there were 69,400 (25,000 nodes
  interpolated), the store's lookups 7.9 -> 5.7 ms, the picture the same (relative difference 0.00001 to 0.00003); the
  step itself 35 -> 34 ms, the rest of the saving spent on its second batch of rays and its choosing (one thread). What a
  step costs now is mostly its pictures: coarse 5 ms, finished 4.7 ms, FXAA 2.2 ms, handing over 2.3 ms.
- **The coarse picture in one pass:** each pixel a cubic B-spline over the 4 x 4 coarse nodes about it, where it was
  bilinear then two box blurs each way at the picture's size (5 -> 3.5 ms on the car); the adaptive pass's interpolation in
  parallel, each part owning its inside and its top and left sides. The car's drag: the first picture 11 ms after the step,
  phase one 27.5 to 30 ms by its own clock (33.5 ms the session's median), the pictures as build 72's (1e-5).

## 33. The screen's fade in (2026-11-26)

The user: "have the light cache in rhea fade in as well". Phase one drawn from the radiance cache (`rhea_cache.h`: the
store taken back when realtime is turned on again, or an edit undone) snapped onto the screen, over the RT-off picture or
the edit's. Now a command that is not a camera move (an edit, realtime turned on, the store taken back) and whose phase
one is drawn ahead of the GPU cross-fades from the picture on screen to its pictures (`FadingShared` in
`xpu2_session.cc`): every picture published during the fade is the session's own blended with the picture last handed
over (read back from the shared mapping, same view and size) by smoothstep(elapsed / seconds), and a ticker publishes the
last one again about 60 times a second as time goes, then as it is: the screen ends on the session's picture bit for
bit. Host code only. The session's own state (the warp, `shownCopy`, the denoised picture kept) stays its pictures as
made, so XPU2's completion fade (section 29) runs under it unchanged. A camera move or a drag's step ends a fade under
way (drags as before); a different view or size ends it too.

- `XPU2_SESSION_RHEA_CACHE_FADE`: the fade's seconds (0.4; 0 off, pictures shown at once as before).
- The test scene, RT on, RT off, RT on again (527,524 cells taken back): the fade begun at phase one's first picture,
  13 pictures handed over in 0.44 s (2 of the session's blended, 10 again by the ticker, the last as it is), the blend's
  fitted weight 0, 0.02, 0.10, 0.17, 0.25, 0.38, 0.51, 0.63, 0.75, 0.83, 0.96, 1. Drag steps: no fade.
- A frame's DONE waits for a fade under way (`FadingShared::settle`): the ticker published up to the fade's length after
  a short frame's DONE, and the kit takes DONE as the frame's end (render.py `_persistent_ready`; persistent.py still
  shows a later picture of the same frame, but the render job has ended by then). A command come meanwhile ends the fade
  at once on the session's picture (where the kit has taken the one before). `XPU2_SESSION_SAY_PICTURE_HASH=1`: each
  frame's end says the hash of the last picture handed over and of the session's own last one.

## 35. Drag pictures measured; view-dependent light (2026-11-27)

The user, after the point store (section 34, a prototype on another branch, not kept): four improvements, in order, each
measured against fixed baselines and kept behind a switch of its own, on by default only where it measured better.

**The measure** (`test-results/rhea-improve`, git-ignored: `rhea_compare.py`, from the point store's `points_compare.py`).
The two test scenes of sections 31 and 32 had lost their textures to the kit's texture cache (magenta in every picture).
They were exported again with headless Modo (modo_cl, a private profile and a private cache folder: `export_scenes.py`),
and the original scenes' texture paths pointed at the new textures (`relink.py`; the car's tyre mask made again as sRGB,
its environment the kit's current stack of its three HDRs): the same cameras, meshes and drags as before. A run is the
harness's drag from a picture at rest (XPU2's realtime frame at 32 samples to its end, then 30 steps 50 ms apart, each
phase one alone, `--drag`), 640 x 360, each phase one dumped (`XPU2_SESSION_RHEA_PHASE1_DUMP`); the reference is XPU2's
own realtime frame of steps 10, 20 and 30 at 64 samples, the lens's blur off. Error: relMSE, over all pixels and over the
pixels split by phase one's depths into silhouettes and creases (and their neighbours), grazing surfaces, and the rest
(plain). Cases: the car (`drag30`), behind the car (`behind`: the view turns to what the picture at rest never showed),
and the dragon over the sea (`orbit`). Timing: a step's picture ahead of the GPU, phase one's own clock, its lookups
(shading), and the store's size.

The baselines (build of b7ddd9ed with the dump alone):

| | car | behind the car | dragon |
|---|---|---|---|
| relMSE, all | 0.276 | 2.148 | 0.233 |
| plain | 0.317 | 2.118 | 0.403 |
| silhouettes and creases | 0.922 | 8.563 | 0.230 |
| grazing | 0.107 | 1.023 | 0.301 |
| view known | 91.1% | 55.0% | 63.4% |
| pixels filled | 12.2% | 55.9% | 21.7% |
| a step, ahead of the GPU | 35.4 ms | 36.2 ms | 37.5 ms |
| phase one | 28.5 ms | 29.9 ms | 31.0 ms |
| its lookups | 5.4 ms | 4.9 ms | 6.0 ms |
| store | 36.5 MB | 36.5 MB | 10.0 MB |

(With the textures back the numbers are lower than section 34's magenta ones: car 0.381, dragon 0.268.) Runs of one build
differ by about 0.001 (the store learns at the frame's pass ends, whose timing varies).

**View-dependent light** (the user: "today the store keeps one colour per patch and facing bin, so a reflection learned
from one view is shown unchanged from another"). `XPU2_SESSION_RHEA_SPECULAR` (off), with the output `/rhea_diffuse`
(LPE `CD[DSG]*[<L.>O]`: the light reflected diffusely at the first hit, every bounce after; XPU2 takes MoonRay's LPEs as
they are). Not in the kit's realtime outputs yet (rdla.py): the harness adds it (`extra-diffuse.rdla`).

- **What the store keeps:** beside each cell (a parallel table, `ObjectStore::Table::extras`, made only once a picture
  with the diffuse output is learned, so that a store without it keeps its old size and speed) the diffuse light, and
  from the pixels whose reflected light was known their specular light (the pixel's colour less its emission and diffuse
  light) and that reflected light.
- **The reflected light** (`ObjectStore::reflectedAt`, the same at learning and at a lookup): the hit's shading normal
  (CpuBackend::surfaceState), the mirror direction, then either the reflected ray traced (`XPU2_SESSION_RHEA_SPEC_TRACE`
  -> `specTrace`: the store's colour where it meets a surface, cells twice the hit's footprint or as wide as the blur at
  its distance) or not (the default: the environment lights' radiance in that direction, whatever stands in the way), the
  environment filtered over `XPU2_SESSION_RHEA_SPEC_BLUR` radians (0.15; its texture's mip). Learning traces each learned
  pixel's own first hit (Realtime::learn, the CPU lane's scene) for its normal.
- **A new view's colour:** where at least `XPU2_SESSION_RHEA_SPEC_SHARE` (0.3) of a cell's weight knew its reflection,
  its specular light is made again: colour - specular + (specular / reflected then) x (reflected now), each channel, the
  ratio (the reflectance as that view saw it, Fresnel and the lobe's albedo in it) at most `XPU2_SESSION_RHEA_SPEC_MAX`
  (1.5; more is no mirror's: light through glass, a lobe far rougher than the blur), else the colour as it was.

## 36. Learning ahead of the camera (2026-11-27)

The user: "behind the car, 55% of the view had never been seen. Rhea only learns what it has shown." While the camera is
still, a share of the card's time goes to cheap frames from nearby views, the store learning from them as from XPU2's
own frames. `XPU2_SESSION_RHEA_LEARN_AHEAD` (`rheaLearnAhead`, the session).

- **When:** once XPU2's frame at rest has ended (DONE) and no command waits: never during XPU2's own frame. At most
  `XPU2_SESSION_RHEA_AHEAD_VIEWS` (6) frames a rest, once a rest.
- **Which views:** turned about the vertical through the point the camera looks at (the middle ray's first hit), by
  25, 50, 80, 115, 150 and 180 degrees each way; each scored by the share of a 32 x 18 grid of first hits (CPU) the store
  does not know, times 1.5 toward the way the camera last turned (0.75 away), over 1 + the turn / 180 degrees (nearer
  first). Views the store knows to 95% are skipped.
- **The frames:** the plan copied with the camera moved (`rheaPlaceCamera`: render space the camera's, as
  cpu::updateCamera makes it for a still camera; geometry tessellated for the camera kept, as a drag keeps it), the CPU
  scene taken over for it and back, the card's camera with it; `XPU2_SESSION_RHEA_AHEAD_SPP` samples a pixel (1), both
  devices; learned (Realtime::learn) as a frame of XPU2's is, but each pixel held to twice the median luminance of its
  eight neighbours and to twice the frame's 99th percentile (`XPU2_SESSION_RHEA_AHEAD_DESPECKLE`, 2: a sample's
  fireflies on the glossy car reached 34 where the reference's brightest pixel was 4.8, and a cell kept them), and into
  cells `XPU2_SESSION_RHEA_AHEAD_COARSER` (2) sizes coarser than its pixels' (four times as wide: a sample's noise
  averaged over sixteen times the pixels). The session's renderer is made again for its next frame; a mapped volume's
  settings are made again at the ahead camera, as cpu::updateCamera makes them.
- **Never delaying a step:** a command stops an ahead frame at once (its GPU launches left to finish behind it, as a
  stopped frame's, `abandonOnCancel`): the step's phase one is drawn first (on the CPU's hits while the launches are out),
  then the launches drained, their samples harvested into the store (`rheaHarvest`), and the card's camera put back.

Measured: the harness's drag after 15 s at rest (`--rest 15`, a harness option added for this), the frame at rest and
its controls the same build without the switch, all with the defaults of sections 37 and 38. On the car the six frames
took 9.7 to 10 s (1.6 s each), the views chosen in 20 ms; behind the car they turned 50, 80, 180, -25, -150 and -50
degrees (53 to 79% of each unknown), and 1.38 million pixels went into the store:

| | car | behind the car | dragon |
|---|---|---|---|
| relMSE all, at rest alone | 0.219 | 2.063 | 0.230 |
| relMSE all, learned ahead | 0.155 | 0.942 | 0.323 |
| plain | 0.242 -> 0.202 | 2.109 -> 1.085 | 0.412 -> 0.580 |
| silhouettes and creases | 0.858 -> 0.331 | 3.882 -> 1.260 | 0.224 -> 0.288 |
| grazing | 0.084 -> 0.037 | 1.420 -> 0.263 | 0.285 -> 0.404 |
| view known | 89.2% -> 95.2% | 53.4% -> 83.4% | 67.1% -> 80.0% |
| a step (median) | 35 -> 54 ms | 48 -> 57 ms | 39 -> 53 ms |
| store | 36.5 -> 37.0 MB | 36.5 -> 37.0 MB | 10 -> 37 MB |

- Before the luminance ceiling (only the neighbours' median), a few fireflies a frame made behind the car 6.99 (plain
  8.95) and the car 0.396; with no despeckling and the pixels' own cell sizes, 194. Four samples a pixel and three
  views (about the same time, before the ceiling): 24.2.
  Cells three sizes coarser (`_AHEAD_COARSER=3`): behind the car 1.116 (two: 0.942).
- **Off by default.** Behind the car and on the car's own drag it is the largest gain of the four (-54%, -29%: the door
  gap, the wheel arch, the tyre and the floor beside it are drawn from what XPU2 saw from there, where the fill had
  guessed), but the dragon is 40% worse (its glass and the sea seen through and in it, at a sample a pixel, stay noisy
  even four times as wide), the backdrop behind the car is blotchy where XPU2's one sample of its indirect light lands
  (visible in `png/car-behind-step20-s6-rest-behind-s7-ahead-behind.png`), and a step costs 10 to 20 ms more (the card's
  lookups climb through the larger store's coarser cells: its hits and lookups 5.3 -> 21 ms on the car). What it needs
  before it is on: more samples where a view's first look is noisy (glass, indirect-lit walls), or its colours held to
  the coarser sizes only where they are noisy; the step cost looked into.
- Timing in this machine's runs varied with other work on it (some runs' steps took 400 to 900 ms throughout, the card
  included): the medians above are from runs whose steps were steady, and the harness's 15 s at rest let the card's
  clocks fall (a drag after it began slower in the controls too).

## 37. The store on the graphics card (2026-11-27)

The user: "the first-hit rays run on the GPU (launch mode 5) but the store lookups run on the CPU, about 6 ms a step,
plus the picture handover. Keep a GPU copy of the store, updated incrementally as it learns, and do the lookups beside
the first hits on the card." `XPU2_SESSION_RHEA_GPU_STORE`.

- **One layout, one arithmetic** (`xpu2/interactive/rhea_store_core.h`, compiled by both the session and NVRTC): the
  store's cell (`rheastore::Entry`: its place, size, side, object and the ten sums; 72 bytes as before), the view-dependent
  sums beside it (`rheastore::Extra`, section 35), the hash that places a cell, and a ray's lookup at its first hit
  (`lookupHit`: the normal turned toward the camera as rhea::View::toward turns it, the footprint from the hit's depth,
  the sizes climbed and the trilinear means as ObjectStore::means takes them, in doubles). ObjectStore's table is now
  made of these cells, so the card's copy is its slots as they lie in memory.
- **Kept up to date:** the table marks each page of 4,096 slots it writes (learning, harvests, ahead frames); before a
  phase one that uses the card the session sends the marked pages, or the whole table where it grew or was replaced
  (`ObjectStore::cardChanges`, `GpuLane::rheaStoreSync`), then the view's lookup settings (`GpuLane::rheaStoreView`: the
  camera's matrix and focal point, the pixel angle, the store's options).
- **Beside the first hits:** launch mode 5 (`async_gpu.cu` `firstHit`) looks each hit up after tracing it
  (`LaunchParams::rheaStore`, `firstLooks`), and its lookups come back with its hits (`GpuLane::firstHits`, `firstHitsBegin`,
  `firstHitsEnd`). ObjectWarp takes them in place of its own lookups (`cardStore`, a node's `look`); the CPU still makes
  what the card does not: the environment's colour, the first look, the albedo composite's finer table (not on the card:
  with `XPU2_SESSION_RHEA_STORE_ALBEDO` the CPU looks up), the specular light made again. Where the card does not take
  the rays (a frame's launches out, a scene not all on it), the CPU traces and looks up as before.
- **GPU programs changed:** `async_gpu_abi.h` (two pointers at the end of LaunchParams), `async_gpu.cu` (mode 5) and the
  new header in `build_async.py`'s list. XPU2's own launches never read the new fields (null), and its path tracing is
  unchanged; the shaders must be compiled again (1,431 s here, at most 19.4 GB).

Measured (relMSE, all pixels; the rest of each run's numbers in `test-results/rhea-improve/score-*.json`):

| | car | behind the car | dragon | lookups a step (car, dragon) |
|---|---|---|---|---|
| baseline | 0.276 | 2.148 | 0.233 | 5.3, 5.9 ms |
| reflected ray traced (`SPEC_TRACE=1`) | 0.468 | 1.271 | 0.337 | 41, 158 ms |
| the environment alone, blur 0.15 (default once on) | 0.608 | 1.458 | 0.181 | 39, 212 ms |
| the environment alone, blur 0.4 | 0.608 | - | - | 36 ms |

**Off by default.** It helps where the view is far from those the store learned from (behind the car, -41% and -32%;
the glass dragon and the sea, whose light is all reflection and refraction of the sky: -22% with the environment alone)
and harms the car's own drag (+70%, +120%), whose views are near the one it learned from: there the colour as seen is
already right, and making its reflection again brings in what the reflected light leaves out (the studio's walls in the
way of the environment, the paint's lobe far blurrier than a mirror's), the silhouettes worst (0.92 -> 2.59). And it is
slow on the CPU: the shading normal and the environment's filtered texture at every specular node (tens of thousands a
step), 7 to 35 times the lookups' time. What would make it pay: the view-dependent part weighed by how far the view has
turned from the views a cell learned from (a mean learned direction a cell, not kept yet), and the environment
prefiltered once into a small map (the sky map's way) instead of filtered at every node; on the card beside the first
hits (section 37) it would cost little.

The extra output adds nothing to the pictures with the switch off (the car: the same error to the last digit). The
parallel table (extras) keeps the store at its old size and speed when the switch is off (the first version, one cell
of 20 sums, made the car's store 36.5 -> 56.5 MB and its lookups 5.4 -> 7.0 ms with the switch off).

Measured (medians over each drag's steps after its first; back to back, the same build):

| | car, CPU lookups | car, card | dragon, CPU lookups | dragon, card |
|---|---|---|---|---|
| lookups (the CPU's shading of the hits) | 6.1 ms | 1.4 ms | 6.3 ms | 1.8 ms |
| phase one | 27.9 ms | 26.7 ms | 29.9 ms | 27.5 ms |
| a step, ahead of the GPU | 34 ms | 34 ms | 36 ms | 34 ms |
| relMSE, all | 0.276 | 0.276 | 0.233 | 0.214 |

The pictures are the same: phase one's dumps of steps 1 to 20 agree to the fourth decimal with the CPU's lookups (the
dragon's step 30 differs by the drag's own run-to-run variance: which steps a fill frame of XPU2's taught, section 32;
another run with the card's lookups gave 0.233). The lookups' 4.5 ms mostly move into the card's launch, which traces
and looks up together; the step gains 1 to 2 ms. Sending the store: the whole table at a drag's first step (36 MB on the
car, 10.9 ms with the view's settings), then only what learning changed (nothing during a drag). **On by default**
(`XPU2_SESSION_RHEA_GPU_STORE=0`: the CPU's lookups). XPU2 with Rhea off is unchanged: its realtime frame of the dragon
(8 samples) is the same to the bit with the earlier GPU programs and with these, the GPU lane alone and the CPU lane alone
each (the two lanes differ from each other in 13% of the values, by at most 0.031, with the earlier programs as with
these).
## 38. Edges by object and crease (2026-11-27)

The user: "the first-hit pass knows which object and triangle each ray hit. Use that in the interpolation, adaptive pass
and fills so colour does not blend across object boundaries. Silhouette and crease error is the highest."

- **Cells of one object each** (`XPU2_SESSION_RHEA_STORE_OBJECTS` -> ObjectStore::Options::byObject): a cell's key holds
  its object (the hit's geometry plus one), so that a tyre's colour and the floor's under it, a panel's and the one beside
  it, never share a cell or a trilinear blend. Learning traces each learned pixel's chief ray for its object (the CPU
  lane's scene; a pixel whose hit is not at its depth output's depth adds nothing of an object: 0), and a lookup asks for
  its hit's object's cells alone.
- **Grid corners on one surface** (`XPU2_SESSION_RHEA_OBJECT_EDGES` -> ObjectWarp::Options::objectEdges): a cell of the
  fine grid is interpolated only where its four corners are of one object and their normals within
  `XPU2_SESSION_RHEA_CREASE_COS` (0.8) of each other (else a ray a pixel), in the drawing and in the adaptive pass; an
  edge pixel the store has nothing for takes its own object's nearest corner; and the fills take a node's colour from its
  own object's nodes first (pullPushDepth's ids: each coarser texel carrying the object most of its colour came from,
  others weighing a fiftieth).

Measured (relMSE; times medians):

| | car | behind the car | dragon |
|---|---|---|---|
| baseline: all / plain / silhouettes / grazing | 0.276 / 0.317 / 0.922 / 0.107 | 2.148 / 2.118 / 8.563 / 1.023 | 0.233 / 0.403 / 0.230 / 0.301 |
| cells by object | 0.219 / 0.242 / 0.858 / 0.084 | 2.063 / 2.109 / 3.882 / 1.420 | 0.247 / 0.447 / 0.230 / 0.301 |
| corners, adaptive pass and fills by object and crease, alone | 0.329 / 0.415 / 0.891 / 0.076 | - | - |
| both | 0.207 / 0.246 / 0.776 / 0.040 | 2.133 / 2.167 / 3.880 / 1.443 | 0.253 / 0.472 / 0.230 / 0.299 |
| a step / lookups, baseline | 34 / 5.3 ms | 35 / 4.7 ms | 37 / 5.9 ms |
| a step / lookups, cells by object | 34 / 6.2 ms | 37 / 6.1 ms | 37 / 6.6 ms |
| a step / lookups, both | 40 / 8.9 ms | 40 / 7.9 ms | 41 / 8.6 ms |

- **Cells by object: on by default.** The car's error falls by a fifth, its silhouettes and creases by 7%, behind the
  car its silhouettes by 55% (the floor's colour no longer runs up the body's lower edge from cells they shared); the
  dragon's plain surfaces are 11% worse (0.403 -> 0.447, the same in two builds; its silhouettes and grazing sea
  unchanged; why is not looked into yet). Learning's traces cost 108 ms over the
  car's whole frame at rest (each learned pixel's chief ray; 8,357 of them met another depth than their samples, kept
  with their object). A store kept under the other setting is not read back (rhea_cache.h: the store's shape holds it).
- **Corners, adaptive pass and fills by object and crease: off by default.** With the cells by object it takes the
  car's silhouettes down a further 10% and its grazing floor by half (0.084 -> 0.040), but alone it is worse (0.329),
  behind the car its grazing
  is 40% worse, the dragon's plain surfaces 17%, and a step costs 6 ms more (more rays a pixel at every object's
  outline and crease). The triangle (the hit's primitive) is not used: neighbouring nodes on one smooth mesh are on
  different triangles everywhere, so it says nothing of a crease that the normals do not say better.

**The defaults now** (sections 35 to 38): the store on the card and cells by object on; view-dependent light, learning
ahead, and corners by object and crease off, each behind its switch. With them (the same harness, no rest):

| | car | behind the car | dragon |
|---|---|---|---|
| relMSE all, baseline -> now | 0.276 -> 0.219 | 2.148 -> 2.065 | 0.233 -> 0.247 |
| silhouettes and creases | 0.922 -> 0.858 | 8.563 -> 3.886 | 0.230 -> 0.229 |
| a step (median) | 34 -> 31 ms | 35 -> 33 ms | 37 -> 34 ms |
| lookups | 5.3 -> 1.2 ms | 4.7 -> 1.3 ms | 5.9 -> 2.0 ms |
| store | 36.5 MB | 36.5 MB | 10 MB |

Reproduce: `test-results/rhea-improve/rhea_compare.py` (drag, reference, score), `table.py`, `triptych.py`;
`export_scenes.py` and `relink.py` for the scenes' textures; `check_exact.py` for XPU2's own frames with Rhea off.

## 39. Smooth light, sharp texture: phase one's light smoothed over its surfaces (2026-11-27)

The user: Rhea's radiance-cache colours should look "as close to a vector representation as possible": smooth colour
gradients, like mesh gradients, with no blotches or grid creases. `XPU2_SESSION_RHEA_SMOOTH`.

- **The light, not the texture:** the fine grid's nodes (a drag's step: the adaptive pass, one ring) each carry the
  cells' albedo at their hit (the store's albedo sums, section 16's demodulation; the card's lookup returns it with the
  colour: `rheastore::Look::albedo`). A node's light is its colour over that albedo (each channel, the albedo held to at
  least 0.02) where the albedo's luminance is at least 0.02; a darker surface (black paint, glass, metal) is smoothed as
  its colour. After smoothing the light is multiplied by the node's albedo again, so texture at the nodes stays as it was.
- **The filter** (`rheastore::smoothNode`, `rhea_store_core.h`): an a-trous pass (Dammertz and others, 2010) over the
  grid with the B3 spline's 5 x 5 weights at steps 1, 2, 4 (`XPU2_SESSION_RHEA_SMOOTH_PASSES`, 3), each neighbour also
  weighed by its object (another: none), its demodulation (the same kind only), its lifted depth
  (exp(-(dw / (`_SMOOTH_DEPTH` 0.02 x w))^2)), its normal (cosine to the power `_SMOOTH_NORMAL`, 32; facing away: none),
  and its light (exp(-(dl / (`_SMOOTH_LIGHT` 0.25 x mean luminance))^2): a shadow's edge is a large step in light and
  stays). Silhouette and crease pixels are traced a ray each as before and not smoothed.
- **On the card:** launch mode 6 (`async_gpu.cu` `smoothPass`, `GpuLane::rheaSmooth`): the nodes and their light up,
  one launch a pass (a thread a node), the light back; the CPU runs the same function on its threads where the card does
  not take it (`XPU2_SESSION_RHEA_SMOOTH_CARD=0`: always the CPU).

Measured (`test-results/rhea-improve`, the harness of section 35 with two smoothness measures on plain surfaces:
blotch, the error's mid frequencies (a 4-pixel blur of it less a 16-pixel one, over the reference's local light
squared: blotches and grid creases, not the reference's own noise or broad offsets); grad, the gradient energy of the
picture blurred over 2 pixels against the reference's (below 1: smoother than XPU2's picture). The current defaults
(store on the card, cells by object) against each switch; times medians):

| | car | behind the car | dragon |
|---|---|---|---|
| relMSE all, default / smoothed | 0.182 / 0.181 | 2.129 / 2.101 | 0.278 / 0.283 |
| silhouettes and creases | 0.406 / 0.414 | 3.645 / 3.612 | 0.232 / 0.266 |
| blotch | 0.0215 / 0.0203 | 0.0828 / 0.0761 | 0.0728 / 0.0768 |
| grad | 0.67 / 0.62 | 0.13 / 0.11 | 0.50 / 0.55 |
| the smoothing (card) | 2.7 ms | 2.5 ms | 2.4 ms |
| the smoothing (CPU, `_SMOOTH_CARD=0`) | 60 ms | | |

**Off by default.** It does what it is for where the light is the blotch (the car's body and floor, behind the car:
blotch 6 to 8% less, the gradients smoother), but the error hardly moves, and on the dragon (its scales a crease every
few pixels, its glass light of all directions) the silhouettes are 15% worse and the blotch 5%. It costs 2.4 to 2.7 ms on
the card (three passes over about 58,000 nodes, their copies each way included), over the 1 to 2 ms aimed at; on the
CPU 60 ms. Rhea Draft (section 42) uses it, its lines the guide.

## 40. XPU2's samples filtered before they are stored (2026-11-27)

`XPU2_SESSION_RHEA_SAMPLE_FILTER` (Realtime::filterSamples, in learn before the store's add).

- **Each pixel's noise:** from the film's odd samples' sums (`RenderResult::odd`, the adaptive sampling's own error
  estimate): half the difference between the odd and even samples' mean luminance is about the standard deviation of
  the pixel's mean; where the film has none, its light over the square root of its count.
- **Merged by variance:** each learned pixel's colour becomes the inverse-variance weighted mean of the pixels within
  `XPU2_SESSION_RHEA_FILTER_RADIUS` (2) on its surface (depth within the jump, its object where learning traced it),
  each also by a Gaussian of distance and of their luminance difference over `_FILTER_RANGE` (2) times their joint noise:
  a difference larger than the noise explains (a texture, a shadow's edge) is kept.
- **Weighed by noise:** its weight in the store scaled by 1 / (1 + (noise / (`_FILTER_NOISE` 0.1 x its light))^2).

Measured (as section 39):

| | car | behind the car | dragon |
|---|---|---|---|
| relMSE all, default / filtered | 0.182 / 0.086 | 2.129 / 1.156 | 0.278 / 0.195 |
| plain | 0.239 / 0.103 | 2.036 / 1.343 | 0.552 / 0.301 |
| silhouettes and creases | 0.406 / 0.203 | 3.645 / 0.948 | 0.232 / 0.224 |
| grazing | 0.039 / 0.035 | 2.381 / 0.383 | 0.302 / 0.265 |
| blotch | 0.0215 / 0.0232 | 0.0828 / 0.0646 | 0.0728 / 0.0562 |
| a step (median) | 37 / 39 ms | 38 / 39 ms | 48 / 44 ms |
| filtering, a frame at rest's learning | | | 0.42 s in all (dragon) |
| both switches | 0.084 | 1.140 | 0.195 |

**On by default.** The largest gain of these rounds: the error falls by a third to a half on every case, silhouettes
included (a lone noisy pixel at an edge no longer stands for its cell), the store's size unchanged, a drag's step as
before (the filtering is in learning, beside XPU2's frame, not in the step). The car's blotch is 8% higher (cells
smoother but their light a little flatter across a panel); the dragon's and behind the car's lower.

Pictures of both switches: `test-results/rhea-smooth/<case>-step<10|20|30>.png`, each the current default | smoothed |
filtered | both | XPU2's reference.

## 41. XPU2's light as it comes: progressive by default (2026-11-27)

The user: "Rhea takes too long to show all of its light samples, the older progressive/incremental way was better".
`XPU2_SESSION_RHEA_PROGRESSIVE` (on; 0: the completion fade of section 29, region by region).

- **Each pixel XPU2's samples so far over phase one** (`Realtime::progressive`): phase one's colour counts as m prior
  samples, m = `_PROGRESSIVE_PRIOR` (8) x its confidence (1 - doubt, at least 0.25) x max(`_PROGRESSIVE_KEEP` 0.25,
  exp(-(part / allowed)^2)), where part is the relative difference of the two pictures' 3 x 3 luminance and allowed
  `_PROGRESSIVE_PART` (3) / sqrt(samples there): where they part by more than XPU2's noise explains (a highlight the
  store holds as seen from elsewhere, a shadow moved) phase one lets go fast; elsewhere it fades as the count grows.
- **A pixel of few samples** shows its sampled 3 x 3 neighbours' mean as much as its own (`_PROGRESSIVE_SPREAD`, 4
  samples' worth): the first generations' noise spread, not shown as specks. A pixel XPU2 has not reached shows phase
  one's colour. No region waits for its seed.
- **The frame ends on XPU2's own picture**, bit for bit (the last picture, and the one kept, is the film itself).
- The session says "XPU2's light on X% of the view" (the share where XPU2's samples outweigh phase one).

Measured (`test-results/rhea-improve/progressive_compare.py`: a drag of 30 steps, the mouse's release, every picture of
XPU2's frame after it kept; relMSE against XPU2's 64-sample reference of the last step; two runs each, means):

| | car, progressive | car, regions | dragon, progressive | dragon, regions |
|---|---|---|---|---|
| error 1 s after the release | 0.31 | 0.40 | 0.24 | 0.32 |
| 2 s | 0.16 | 0.38 | 0.15 | 0.27 |
| 5 s | 0.12 | 0.37 | 0.016 | 0.18 |
| 10 s | 0.037 | 0.37 | 0.0035 | 0.030 |
| XPU2's light on 50% / 90% of the view | 10.1 / 18.1 s | 12.2 / 26.2 s | | 6.6 / 9.1 s |
| flicker (mean change between pictures, first 2 s) | 0.029 | 0.014 | 0.37 | 0.004 |
| the frame's last picture | XPU2's own, identical across runs and modes | | | |

Pictures: `test-results/rhea-progressive/car-strip.png`, `dragon-strip.png`.

**On by default.** The error 2 to 10 s after a release falls by half to ten times; on the car the regions' fade had
barely begun at 10 s.

**Open: the dragon's release flickers** (0.37 against 0.004). Its release makes the scene again (geometry tessellated
for the camera), which drops the warp; the picture on screen is then taken as the warp (`screenWarp`). The last drag
steps whose XPU2 frame stopped before its film had a picture left the kept screen at an older camera, so the release
showed XPU2's first pictures raw. The session now keeps the published picture for those steps (and for a step held then
stopped), so the kept screen is the release's camera; not yet measured (the user, 2026-11-27: flicker skipped for now).

## 42. Rhea's outlines (2026-11-27 to 28)

The user: "draft mode gives the edge work, and the interpolated shading would give it its colors"; "rhea's draft could be
black lines". First built as the kit's Draft turned into Rhea's under XPU2 RT; the user, 2026-11-28: "Draft is supposed to
be the same as before unconnected to Rhea ... Rhea is supposed to have its own outlines". So Draft is MoonLightIPR's as it
was, and the outlines are Rhea's own: **Preferences > MoonRay > XPU2 > Rhea outlines**, on by default (the kit passes
`XPU2_SESSION_RHEA_DRAFT=1` and `XPU2_SESSION_RHEA_DRAFT_XPU2=1`).

- **The lines** (`rheastore::draftEdge`, `ObjectWarp::findLines`; on the card, launch mode 7): rays a little apart meet
  nothing and something, two objects, a crease (normals' cosine under `lineCrease`, 0.82), or a surface and another part in
  front of it. A pixel's coverage from 2 x 2 fixed places (`XPU2_SESSION_RHEA_DRAFT_SAMPLES`), the rays one pixel apart at
  1100 wide (`_DRAFT_WIDTH`; MoonLightIPR's two were too thick for the user), the ink black (`_DRAFT_LINE`).
- **The colours**: the smoothing of section 39 always on under the outlines, stopped at the lines (a node on a line keeps
  its light: its mark was cleared by the demodulation's flag until 2026-11-28, so light was smoothed across lines).
- **What the store does not know**: a flat fill, its albedo under a soft light times its object's light (the mean of that
  object's known nodes' light over albedo; the view's median where the object is unknown yet), eased from view to view;
  a pixel's own ray filled the same way (`fillLight`). Lit by one, a bright room's unknown wall was near black; lit by the
  view's mean, a white sofa lit a dark wooden floor white.
- **XPU2 over it**: the lines are on Rhea's picture only, so they fade out as XPU2's picture comes in (section 41, 44).

Measured before the fills' fix (`test-results/rhea-improve/draft_compare.py`; lines' share of the picture, and the share
of one step's line pixels with a line within 2 pixels at the next): car 8.4%, 97.6%; dragon 5.0%, 98.0%; interior 11.8%,
84% (its slatted wall a line every few pixels). Pictures `test-results/rhea-draft/<case>-step<10|20|30>.png`.

## 43. The sparse radiance cache (2026-11-28)

The user (2026-11-27): smooth the cache's colours "as close to a vector representation" as can be, sparse where the light is
smooth. `XPU2_SESSION_RHEA_SPARSE`, **on by default** since the user found it worked and Rhea faster (2026-11-28; 0: the
dense store of section 37).

- **Slopes (Hermite records, first order).** Beside each cell (`rheastore::Grad`, 18 floats) the weighted sums of its
  pixels' places in it (d, cell units from its middle), d d' and d times their colour. A lookup reads each of the eight
  cells about a point as its mean plus its least-squares slope times the way from its pixels' centroid
  (`rheastore::cellColour`: the 3 x 3 spread regularised by 0.01, a surface's pixels having none across it; the change held
  to the mean either way), then trilinear as before: a few cells give a gradient, not steps.
- **Density where the light changes.** A pixel is added from the coarsest of the four sizes down; a finer cell is made
  only where the coarser one, of `_SPARSE_MIN` (2) weight at least, does not foresee its colour within `_SPARSE_TOLERANCE`
  (8%, relative to the brighter of the two; three times that for a pixel of few samples). Cells already made keep learning.
  Lookups climbed to coarser sizes where the finer had none already (section 37), so nothing else changed for them.
- **Both devices.** `cellColour` is one function in `rhea_store_core.h`; the slopes go to the card with the cells
  (`rheaStoreSync`, the pages written since the last sending) and its lookups (launch mode 5) use them.
- **The disk cache** (file form 3) keeps each table's records beside its cells: the slopes, and the view-dependent light
  that form 2 had left out (a store read back had no specular parts). Form 2 is still read.
  `rhea/tools/store_cache_test.cc` writes a sparse store and reads it back cell by cell.

Not measured against the dense store by the harness: the user tested it in Modo (2026-11-28, "the sparse points works and
rhea is faster").

## 44. XPU2's cells fade in by coverage (2026-11-28)

The user: "the GPU grid doesn't seem to fade in like before". Section 41's blend is each pixel's own: a pixel XPU2 has
sampled went over to XPU2's colour while its neighbours were still phase one's, and phase one's prior could be as little as
half a sample (8 x a quarter confidence x a quarter kept), so XPU2's cells showed as a grid. Now phase one's prior is held
up to 1 + `progressiveCoverHold` (8) times where XPU2 has sampled little of the pixel's neighbourhood (a square
`progressiveCover` (8) pixels from it each way at 1280 wide, scaled with the picture; a summed-area table), as
(1 - its share)^2: XPU2 fades in across an area, and once the area is covered the blend is section 41's.
`XPU2_SESSION_RHEA_PROGRESSIVE_COVER` (0: off) and `_COVER_HOLD`. Not measured by the harness (the user tested it).

## 45. The vector look, its settling, and the outlines faded (2026-11-28 to 29)

The user: "how can we get the radiance data look more like a vector gradient?"; highlights "eliminative instead of
additive"; then "most of the colors look muddy and no real difference between them", "we need the shadows to look
blurrier", "get brighter as surfaces move away", and "an intermediary step between rhea and unbiased xpu2 where rhea's
vector slowly fades into what we similarly had with the radiance cache, and the unbiased fades in". Paper for missing
data was tried and refused ("looks really bad"); a drag's first picture fading in was tried at 0.15 and 0.3 s and found
"too intrusive" (`XPU2_SESSION_RHEA_DRAG_FADE_IN`, 0 by default).

- **The diffuse light.** The kit's realtime scene has `/rhea_diffuse` (LPE `CD[DSG]*[<L.>O]`, rdla.py RHEA_OUTPUTS):
  the store keeps section 35's diffuse light beside its cells.
- **Each object one gradient** (`ObjectWarp::Options::vector`, `XPU2_SESSION_RHEA_DRAFT_VECTOR`, on; with outlines
  or without): its light L(d) = c0 + c1 dx + c2 dy + c3 dz, fitted by least squares to its known nodes, refitted with
  the nodes far off the first fit weighed less, the normal's terms damped, the sums eased from view to view (half the
  last view's). d is the normal; for an object seen as it is, the mirror direction. Seen as it is: its albedo under
  0.05, or its diffuse light under a quarter of its colour (glass, water, metal: MoonRay's albedo output for them is
  near white, so their diffuse light over it came out black). An object is shaded one way, the way most of its nodes
  are (`vectorDark`): by their own guess a few nodes of the sea with an albedo just over 0.05 took its near empty
  diffuse gradient and came out black (479 nodes found by `XPU2_SESSION_RHEA_VECTOR_DEBUG`, a dump of the fine grid).
  A gradient is held within the light its object was seen with, at least `vectorFloor` (0.35) of its mean; an object
  with too little of its own takes its kind's gradient across the scene (object 0).
- **Its colour**: the light as one grey (its luminance), its contrast (`vectorContrast`, 1.4) about the object's own
  mean (about the view's made the glass dragon black), times the object's colour; saturation `vectorSaturation` (1.3);
  glass and metal lifted to at least `vectorGlass` (0.75) of a white surface's light; bands where asked.
- **Highlights**: where the store's colour rises above the gradient by `highlightFrom` (0.3) of the brighter of the
  view's light and the gradient, the colour goes toward paper (`paper`, 1), from trusted nodes only (confidence over
  a half): light taken away toward white, not added. A per-node reflection traced cost 128 ms a step and was dropped.
- **Depth**: past the view's median depth surfaces lift toward paper (`vectorLift`, 0.6, whole at `lineFade` times the
  median); the outlines fade out over the same span (`lineFade`, 3). The outlines are black at half opacity
  (`lineOpacity`, `XPU2_SESSION_RHEA_DRAFT_OPACITY`).
- **Blur**: a Gaussian over the fine grid's nodes (`vectorBlur`, sigma 3 nodes) on the colour over the albedo, within
  an object, at about its depth (lifted depth within a tenth), not across a crease (`vectorBlurCrease`, 0.82) or a
  line: shadows and highlights soften, textures and scales stay.
- **Settling at rest** (`vectorMix`): after a move, Rhea's picture is drawn again at each tenth of
  `XPU2_SESSION_RHEA_DRAFT_SETTLE` (3 s; it was 1) with more of the store's own colours, and the outlines less, while XPU2's
  samples fade in over it (`XPU2_SESSION_RHEA_DRAFT_XPU2`, on); the next move starts from the vector look again.
- **The outlines' preference** is told as each frame begins (draft.txt, written by the kit's persistent session at
  each render), not as a setting XPU2 starts with: ticking it shows at the next picture.
- **Measured** on the dragon test drag: the step's phase one about 50 ms, as before. The harness's error against
  XPU2's reference does not apply to a stylised picture; pictures were judged instead.

## 46. XPU2 all at once, and learning while the user drags (2026-11-29)

- **XPU2's picture all at once** (the user: "since rhea has that 1 second radiance cache overlay, we can have the
  unbiased render come all at once instead of progressive"; "at its first whole pass"; "during the 3 seconds when xpu2's
  picture is able"). At rest, XPU2 renders from the camera's stop on; every picture shown is Rhea's (settling from the
  vector look into the store's colours, now over 3 s: `XPU2_SESSION_RHEA_DRAFT_SETTLE`) until every pixel has XPU2's
  samples, then XPU2's crossfades in over it in one go (`XPU2_SESSION_RHEA_WHOLE_FADE`, 0.3 s), during the settle or
  after it, and refines in place. XPU2's samples and its frame's last picture are as before (XPU2's own, bit for bit);
  only what is shown before the end changes. `XPU2_SESSION_RHEA_WHOLE=0`: section 41's blend as samples come.
- **Learning while the user drags** (the user: "rhea learn as the user drags around the scene"; "xpu2 could still send
  out radiance bounces only during drag and rhea will pick that up"; "the learning burst must be in areas that are not
  learned"). A drag's step, its phase one on screen, held the card idle until the next command. There now, once a step,
  a burst of XPU2's samples (`rheaLearnDrag`): only the step's pixels the store did not know or doubted past a half
  (`Realtime::unknownSamples`, a pixel sample map: the others' tiles do nothing), at the ahead frames' samples a pixel,
  despeckled and into coarser cells; never shown; for at most `XPU2_SESSION_RHEA_DRAG_LEARN_MS` (40) or until the next
  command. Stopped by a command, its launches finish behind it and are harvested after the next step's phase one (as an
  ahead frame's); stopped by its budget, drained and harvested at once. None where the step knew every pixel.
  `XPU2_SESSION_RHEA_DRAG_LEARN=0`: off. Not measured yet (the harness run was stopped): the store's known share after a
  drag and the steps' time with it on and off.

## 47. XPU2's release as quick as XPU2 RT alone (2026-12-01)

The user, from a tester: XPU2 RT alone reached its last picture sooner than Rhea; "on drag, the vectorized view is kept but
on release the timing into unbiased would be as fast as normal xpu2 rt so the unbiased image fades in once it gets loaded.
if it takes longer then the inbetween radiance cache that fades in between can fill that gap". With XPU2's picture all at
once (section 46), nothing of Rhea's is done between XPU2's launches that XPU2 alone would not do:

- **The store learns once**, from what XPU2 rendered when the frame ends or a move stops it, not at each pass or twice a
  second (`XPU2_SESSION_RHEA_LEARN_DURING=1`: as before).
- **The settle's re-warps stop** once XPU2's whole picture is in.
- **Rhea's picture is made only while it is shown**: before XPU2's first whole pass and through the crossfade, not at each of
  XPU2's pictures after.

Drags are as before. Measuring it found the user's own environment set `XPU2_SESSION_RHEA_PROGRESSIVE=0` (and
`_SPARSE=1`), leftover test switches that ran the older regions' fade (section 29) in his Modo and in every harness started
from it; the first measurement (car 55.8 s against XPU2 alone 64.8 s, dragon 15.4 against 13.2) was of that path, not
this one. Not yet measured on this path.

## 48. Textures posterized in the vector look (2026-12-02)

The user: "for rhea, i was thinking the user could see atleast some texture detail instead of a pure vector shape", then "a
posterized 2d sdf preview during rhea". The vector look took each node's albedo from the CPU's simple material (one colour,
or a texture bound straight to the diffuse colour), and only at the grid's nodes: a tiled floor or a decal was one flat tone.

- **The bake** (`posterized.h`): a material's diffuse colour sampled over its surface coordinates by XPU2's own shading
  (`CpuBackend::diffuseAt`: a hit on the material, its (s, t) replaced) at 128 x 128, reduced by k-means to at most 4
  colours, and one signed distance field kept per colour at 64 x 64 (exact distances, Felzenszwalb's, at the 128 samples,
  averaged down: edges to about a sixth of a texel). A lookup takes each field bilinearly; the highest is the region, blended
  with the runner-up over the pixel's own footprint: hard edges magnified, no stair steps minified. Bake 0.1 s, a lookup
  80 ns (`tools/posterized_test.cc`).
- **When**: a material is met while shading (a seed hit kept), baked at the start of the next picture (two a picture at
  most), forgotten when the plan changes. A material with one colour over its coordinates (no texture by them) is kept as
  none and keeps its albedo as before.
- **Nodes** take the posterized colour at their hit's (s, t) as their albedo (adaptive interpolated nodes at the corners'
  interpolated (s, t)); the vector look multiplies it by its shade as before.
- **Pixels between nodes** (the fine grid's smooth cells, one material): the posterized colour at the interpolated (s, t)
  less the corners' albedo, times how much of an albedo the vector look shows there (`Node::gain`: the shade, less the
  highlight's and the distance's lift toward paper, less the settling into the cache's colours), saturated as the vector look
  is. A cell over a seam of its coordinates (spread over a quarter) keeps the nodes' colours.

Switches: `XPU2_SESSION_RHEA_POSTER` (0: off), `_POSTER_SIZE` (64), `_POSTER_LEVELS` (4). Not yet seen in Modo.

## 49. View-dependent light on by default; a lit first look measured and left off (2026-12-16)

The user: "with Rhea, I was thinking to take the shadows to be done cheaper, and specular/reflections to just use cheap
screen space reflections, while the albedo/diffuse stays as normal", then "get rhea looking and performing state of the
art" and "if we can smoothen the radiance cache as well would be great".

**The harness again** (`test-results/rhea-harness`, git-ignored): the scenes of sections 31 to 35 had gone with the
worktree that held them. The Hyundai and the dragon over the sea exported again at 640 x 360
(`tools/probe_cl_scene_export_xpu2.py`); their drags made by `make_steps.py` (the camera turned about the vertical through
the point its line of sight comes nearest the origin: the car 1.5 degrees a step, behind the car 4, the dragon 1.5, 30
steps); `rhea_compare.py` (the point store's `points_compare.py`, its log pattern brought up to the session's line, which
now ends "; specular made again"). The reference: XPU2's own realtime frame of steps 10, 20 and 30 at 64 samples. Runs are
deterministic: three runs of each setting behind the car agreed to the third decimal. Rhea's picture of a step matches
its own step's reference best (step 10 against references 8 to 13: 0.85, 0.68, 0.28, 0.46, 0.56, 0.64).

**Reflections** (relMSE, all pixels; steps 10 / 20 / 30):

| | off (as before) | the environment (`SPECULAR`) | traced into the store (`SPEC_TRACE`) |
|---|---|---|---|
| car | 0.353 (0.36 / 0.36 / 0.34) | **0.307** (0.28 / 0.37 / 0.28) | 0.334 |
| behind the car | 3.994 (0.34 / 0.55 / 11.1) | **0.725** (0.28 / 0.55 / 1.34) | 4.190 |
| dragon | 2.011 | **1.922** | 1.923 (phase one 75 ms, 67 the others) |

**`XPU2_SESSION_RHEA_SPECULAR` on by default.** The cells keep each surface's specular light and the light reflected
toward the view that saw it (section 35); the specular light is made again for each view from the environment in the
mirror direction. Behind the car, turned 120 degrees, the glossy body's highlights seen from the other side were shown
where they no longer were (step 30: 11.1). Traced into the store the reflections are no better, and slower: the store's
colour where the mirror ray lands is a surface's light toward another view, not toward this one. Screen-space
reflections were not built: they would reflect only what is in the picture, which the store's own colour already
reaches and measured no better.

**A lit first look** (`XPU2_SESSION_RHEA_FIRST_LIGHT`, off): a surface the store does not know took its albedo lit by
the scene's lights, the environment one of them, a shadow ray a sample (`ObjectWarp::firstLit`; `_SAMPLES`, `_PICK`),
in place of the first look's albedo lit from the camera and, during a drag, the light filled in from the known around it.
The first look alone changed nothing (it is the very first picture only); every view's unknown surfaces lit so, the car
0.307, behind the car **1.672** (step 30: 4.18), the dragon 1.928. The car's dark paint is nearly all reflection: its
diffuse light by one sample a light was further from XPU2 than a neighbour's light. Off. Shadows are otherwise XPU2's,
learned: during a drag phase one traces no shadow rays to make cheaper.

**Smoothing** (section 39) did not run in these drags: the fine grid is drawn in three rings, and the smoothing is in
the one-ring adaptive pass alone; with one ring (`XPU2_SESSION_RHEA_RINGS=1`) its other condition was not met either
("smoothed in 0.00 ms"), and where it runs it is on the CPU (60 ms a pass) here.

**The cache smoothed by what it has learned** (`XPU2_SESSION_RHEA_CACHE_SMOOTH=<samples>`, off): a lookup's trilinear
cells at a size give the share of their weight they lack of that many samples to the sizes above (`rheastore::means`,
`ObjectStore::means`; `View::smoothSamples`, in the place of a pad). Measured on the build without OpenQMC (relMSE: all,
plain surfaces, edges, grazing):

| | off | 1 | 2 | 4 | 16 |
|---|---|---|---|---|---|
| car | 0.307 / 0.247 / 1.61 / 0.67 | 0.304 / 0.249 / 1.52 / 0.57 | 0.345 / 0.302 / 1.32 / 0.50 | 0.379 / 0.340 / 1.30 / 0.48 | 0.409 / 0.371 / 1.35 / 0.48 |
| behind the car | 0.462 / 0.391 / 1.85 / 1.04 | 0.455 / 0.388 / 1.78 / 0.98 | 0.478 / 0.426 / 1.56 / 0.87 | 0.502 / 0.458 / 1.45 / 0.81 | 0.527 / 0.487 / 1.41 / 0.79 |
| dragon | 1.924 | 1.932 | | 1.930 | 1.968 |

Edges and grazing surfaces, where a fine cell has few samples, gain up to a fifth and a quarter; plain surfaces lose:
there a fine cell's few samples are the light's own detail (a contact shadow, a falloff), which the coarser sizes blur.
At one sample everything moves about 1%, the car and behind it better, the dragon worse. **Off by default**; a smoothing
that tells noise from detail (each cell's variance, not its count) is what would be worth having on.


## 50. The cache keeps the light alone; reflections and glass belong to the view (2026-12-23)

The user: "can you look into Rhea and see where we can decouple reflections/specular on mirrors/glass so that they don't
get baked into the albedo/diffuse. and second, is there a way so that the radiance cache can look non-blotchy but
interpolated, almost in a gaussian, except for textures?", then "in some instances Rhea previews can look jaggy" and "the
environmental reflections were diminished because there were some specular artifacting as well, like pink/red artifacts
that wouldn't go away" (the quarter strength of 2026-12-18).

**Where reflections got into the cells.** A cell held the surface's whole colour. Section 49 made its specular light
again for each view, but: (a) on glass the ratio passed `specMax`, and the colour as seen was kept; (b) so was a cell's
under `specShare` of whose weight knew its reflection; (c) the "reflected" light was the environment's alone, by nothing
blocked, so a surface that had reflected a red panel learned "I am reddish" for good: the pink, red and blue marks on
metal (about 700 a picture on the machine, with every texture in place); (d) the slopes and the finer cells worked on
that colour; (e) MoonRay's `albedo` output counts specular lobes in.

**Now** (`XPU2_SESSION_RHEA_LIGHT`; off then, the default look since section 54): a cell holds the diffuse light over the surface's own diffuse colour
(`Realtime::lightOf`: the `/rhea_diffuse` output's new samples over the colour read from the material, `matter.h`). Each
view makes its colours itself (`ObjectWarp::lightNode`): the diffuse colour at the hit times the light, the glow, what the
mirror direction meets (`meets`), what lies behind glass, and the lamps. Textures and reflections never go through the
cells, so the cells can be smooth.

**The light smooth** (`ObjectStore::publish`): a cell's difference from the coarser light around it counts by Wiener's
rule, signal / (signal + noise), the noise its samples' own (`lightNoise`), over its 27 neighbours by a Gaussian. Slopes
go the same way, so a lookup is one gradient; a shadow's edge stands out of the noise and stays.

**Broad reflections** (rougher than `MatterBroad`, 0.25). Car paint, brushed metal and most plastic have little or no
diffuse light: what they show is a broad reflection, and one ray along the mirror direction misses the small bright lamps
a wide lobe gathers. `RoughSky` holds the environment blurred once a roughness by GGX's shape (Karis 2013); `spread` sends
a few rays over the lobe for what stands in the way; `glints` takes the lamps by multiple importance sampling. A node's
rays are one of sixteen phases (`phaseOf`), and `wideGrid` smooths the light found (not the surface's colour) as far as
its mirror directions part by the lobe's own width. At 0.15 polished metal was taken for broad, and a chrome shaft broke
into steps.

**Surfaces no picture has shown** (a reflection's floor beside a car): their object's mean light was that of the strip in
the car's shadow, and doors were black. `guessLight` works it out from the environment past shadow rays and the lamps;
`guessAt` keeps it by place (a patch some eight pixels wide, blended over the eight about a hit). A ray a hit was a grain
on everything dark; kept by place it went, and the car's picture took 0.44 s in place of 0.98.

**Tried and dropped: a learned correction.** Cells of "what XPU2 found over what a view would guess" for broad
reflections, to hold them to the truth. Whole drags were better without: the car 0.059 against 0.065, the machine 0.325
against 0.380.

**The view's own first hits** no picture has shown (a backdrop just uncovered as the camera turns) took a flat grey. They
take the same estimate now (`lightFirst`, `XPU2_SESSION_RHEA_LIGHT_FIRST`, 1), eased into the light learned beside them
(`guessBeside`, over the fade's nodes), the material's own colour and texture on it, so that what is not learned yet is
lit about right in place of grey.

**Outlines** (`XPU2_SESSION_RHEA_EDGE_RAYS`; 4 wherever this look is drawn): pixels on an outline take that many more rays for what they meet alone,
each with the colour of the nearest pixel of that surface, in the place of FXAA.

**Measured** in the kit's hybrid look, whole drags at 640 x 360 (relMSE to XPU2's finished picture: all, plain
surfaces, edges, grazing; blotch: how far neighbouring points of one surface part, fine and broad; marks: pixels of a
colour the reference has not):

| | all | surfaces | edges | grazing | blotch fine / broad | marks |
|---|---|---|---|---|---|---|
| car, before | 0.577 | 0.550 | 1.22 | 0.50 | 0.164 / 0.315 | 96 |
| car, now | **0.078** | 0.049 | 0.87 | 0.12 | 0.060 / 0.069 | 0 |
| behind the car, before | 0.944 | 0.872 | 3.66 | 1.37 | 0.153 / 0.311 | 71 |
| behind the car, now | **0.101** | 0.079 | 0.62 | 0.12 | 0.066 / 0.072 | 0 |
| dragon, before | 0.752 | 0.758 | 1.67 | 1.30 | 0.216 / 0.206 | 1 |
| dragon, now | **0.305** | 0.532 | 0.66 | 0.29 | 0.194 / 0.173 | 12 |
| machine, before | 0.356 | 0.328 | 0.84 | 0.44 | 0.174 / 0.298 | 706 |
| machine, now | **0.132** | 0.114 | 0.37 | 0.27 | 0.128 / 0.188 | 286 |

Reflections at full strength without this (`SPEC_STRENGTH=1` on the old cells) gave the car 2.58 and the machine 0.50:
the quarter strength of 2026-12-18 was the better half of a bad pair, for the marks were in the cells and not in the
reflection.

**What it costs, and where it goes next.** On this processor phase one takes 0.3 s on the car and 1.0 s on the machine, in
place of 0.09 (one session at a time). The graphics card shades 33 and 7
million surface points a second in these scenes against some 0.2 million here, so its place is there: the light nodes
made by a program of their own (`async_rhea.cu`), this version kept for when there is none. `sample_stream.h`'s own
`fminf`/`fmaxf` (Windows' are calls) took 29% off all shading here, bit for bit the same.

**Left over.** White specks on bumpy plastic seen at a steep angle: the bump's grain is finer than a pixel, and one ray a
pixel takes one facet's mirror direction and Fresnel. Bump finer than a pixel should count as roughness (Toksvig 2005);
that wants the surfaces made first and the reflections after, as the card's version will do. Rings of brushed metal and
thin ribs keep some noise.

**Switches** (`XPU2_SESSION_RHEA_`): `LIGHT` (section 54), `LIGHT_NOISE` 2, `LIGHT_STRENGTH` 1, `LIGHT_BOUNCES` 1, `LIGHT_PANES` 5,
`LIGHT_NARROW` 0.25, `LIGHT_LOBES` 6, `LIGHT_GLINTS` 1, `LIGHT_SPREAD` 4, `LIGHT_GLINT` 0.08, `LIGHT_WIDE` 4,
`LIGHT_PLAIN` 0.35, `LIGHT_CONTRAST` 0.12, `LIGHT_GUESS` 32, `LIGHT_FIRST` 1, `LIGHT_SHOW`; `EDGE_RAYS` 4.

## 51. A drag's step on a heavy car, and the car made once (2026-12-23)

The user, with the new look (section 50) on the AC Cobra: "it's rather choppy on camera drag, it doesn't even rotate. it
looks amazing though", then "the car shouldn't be reconstructed after its first load". Their drag was in the kit's own log:
steps of 0.65 to 0.87 s, one picture shown in the first drag and none in the second.

**Every picture came too late to be shown.** The kit sends a step each 100 to 120 ms and showed a picture only if it was the
latest step's. A step longer than that had each of its pictures dropped: a drag that never turned. A drag's picture is now
shown whichever of its steps it is of (`persistent.py`, `render.py`), placed by that step's camera, and a release where only
the camera moved goes as that move alone, the whole scene written behind it, to check.

**The car made again at the first release.** The scene's outputs came in another order from the full plan than from the
first, coarse one (`aov_plan.h`), which read as "not the camera alone: the outputs changed besides their files": everything
was prepared again and the surface cache dropped. The order is kept with the plan now. A scene whose meshes are in the
tessellation cache, or light enough to make at once, has no coarse pass at all (INDEXER.md section 16's follow-ups).

**What a step does on the processor.** A coarse grid, the picture from it (left out where the cache knows the view: the
finished one is a moment behind), then the fine grid where neighbours part, then a ray for each pixel of a cell that is not
one smooth surface, then the outlines. Made cheaper with nothing to see: the coarse picture where it is not needed; outlines
between surfaces of much the same colour (`EDGE_CONTRAST` 0.04), which take no rays of their own; and every second detail
pixel shaded, the ones between taking their neighbours' colour where those are of one surface and within 12%
(`STEP_HALF`, `STEP_AGREE`). Leaving the detail pixels out altogether is no answer: the wheels' spokes, the tyres' lettering
and the vents fall apart, and those are what the eye follows in a turn. A step went from 0.65 s to 0.49: turning, and still
far from smooth. The rest is the shading itself, and that is the graphics card's (section 52).

## 52. The new look shaded on the graphics card (2026-12-23)

Section 51 left a step of the Cobra's drag at 0.49 s, nearly all of it the light alone's points shaded on the processor
(section 50: what the mirror direction meets, what lies behind glass, the lamps). They are shaded on the card now, by the
same source: `rhea_light_core.h`, compiled into the renderer and into a ray generation program of its own,
`async_rhea.cu`, which calls XPU2's materials, lobes and lights as its path tracer does. XPU2's own programs are untouched.

**One place that traces.** OptiX makes the code around each `optixTrace` anew, with everything alive across it. The first
version followed the processor's: a function for the mirror's hit, one for the glass's, one for a lamp's shadow, one for a
lobe's directions, about 35 places in all once inlined, and OptiX took over six minutes to compile it. The core is a loop
now: a point (`Point`) keeps the rays it still wants (`ways`, eight at most), `nextRay` gives the next one, `take` does all
that is done with a hit. One place traces, one asks for a shadow, one reads a material: 25 s, once, on a thread of its own
beside the session (the processor shades meanwhile) or with Compile XPU2 Shaders; from the cache on disk after that. A
thread done with its point takes the next (`L.next`), so a mirror behind three panes does not hold up its neighbours.
The processor runs the same loop with `LIGHT_CORE` 1, to check the one against the other.

**A call costs its longest point.** Points go to the card in calls: asks out (12 bytes a point), a launch, the parts back
(128 bytes: the light, what it is multiplied by, what is added, the hit). A point's rays go one after another, so a call of
2,700 points lasts nearly as long as one of 41,000. The coarse grid and the three rounds of fine nodes chosen from it
(adaptive: right for the processor) cost more than the whole fine grid does in one call, so that is what a step asks for
now (`LIGHT_WHOLE`), its every fourth node standing for the coarse grid. Two calls a step then: the grid, and the pixels
of the cells that are not one smooth surface.

**What a reflection or glass shows is read as XPU2's paths read it** past the camera (`PathIndirectGlossy`): a texture's
nearest texel at the ray's level, not up to 56 of them. 5 ms less a step; and the bumps of a paint seen through the
windscreen at full sharpness, one ray a pixel, were black specks.

**The outlines' rays** go by the same program (`Launch::met`): a place out (12 bytes), the object, depth and facing back
(20), where a whole ray and a whole hit went before (100 and 72) and took longer to copy than to trace. 57,000 rays in 1.0
ms; a step's outlines took 6 to 21 ms, now 4 to 5.

**The background is looked up, not learned** (`BACKDROP`). The store keeps the environment as the pictures showed it in a
map of 256 by 128, so a photograph behind a car (the Cobra stands on a paved square) was a blur from the first step of a drag
until XPU2's cells came back over it. Where a ray of the camera meets nothing, the lights the camera sees are asked for that
direction at the pixel's own width (`ObjectStore::beyond`, XPU2's `visibleLightRadiance`), by the processor while the card
shades: no time of the step's own. The map still where a volume lies before them (a ray into the volumes' own Embree scene,
for those that pass their box), for rain, and for a lens that blurs them by more than three pixels. Where a direction lies in
the photograph (two arcs of a circle a pixel) is worked out at the grid's nodes and drawn between them (`SkyPlaces`), but at
its poles and seam: 17.9 to 9.4 ms beside the card.

**The rest of a step** was the processor waiting, or doing one thing at a time. While the card shades the detail pixels it
makes every other pixel from the grid (`ringTogether`); the card's answers are read where they arrive, not copied out; the
smoothing of broad reflections (`wideGrid`) goes over 32 bytes a node in place of 330, the fade toward a gradient
(`hybridFadeGrid`) over 8; the outlines' search compares directions made one long beforehand; the picture is turned into the
kit's and written into the shared memory by every thread; its depth outputs, which a drag does not show, are written when
something asks (`layDepths`). Two mistakes found on the way: every output of the picture was zeroed at each step (the flag
that says it is not needed was cleared just before it was read), and each mesh's mean colour (`Plain`) was learned again for
every view.

The environment blurred for broad reflections (`RoughSky`), once, at the first picture: eight sums at a time, 1.05 to 0.18 s.

**Between two steps.** The picture on screen was kept after each step, for the release that might follow it (34 MB copied,
10 ms): it is kept now once the next command is read and ends the drag. An output renamed by a release stayed marked as
edited, and each later step planned the outputs anew (3 ms): now where an edit names one (`outputsTold`). A frame at rest that came to its end as the drag
began wrote its last picture and its files first (0.39 s, the longest wait of a drag): it counts as stopped, as it would
have a moment sooner.

**From the hand to the picture.** In Modo a picture came 270 ms after the camera it shows had been handed over, for a step of
about 100. What lay between was not XPU2's drawing:

- A step sent while XPU2 drew the one before it waited for that one's end, and was as old as a step when it was begun. A
  command not taken yet is written over by the next now (`session_channel.replace`, under a lock the session makes,
  `modo_scene_memory.h`; a camera's step holds the whole of what it sets, so none is missed).
- The kit handed each step over as it would any render: 20 ms of Modo's own thread (settings read five times over, the
  runtime's files, a process's environment), after which it leaves Modo alone for twice as long, so that a step went at every
  second look. A further step is the pass before it with the camera's new place (`panel._step_on`, `Renderer.step`,
  `Session.step`): half a millisecond.
- A picture came as floats (6 ms to read) and was turned into the display's colours by the kit's converter (35 ms, on all
  twelve threads, against the next step). XPU2 draws a drag's pictures through the display's table itself (1 ms; the table
  MoonLightIPR's drags use, `display.txt` in the session's folder, `display_lut.h`), and they are shown as they come: within 1
  of 255 of the converter's, 99.99% of the time (at most 5). A display filter looked at takes the numbers, as before.

**The picture let go of.** Whether a command moves the camera was told by the camera of XPU2's last frame, which in a drag is
the one from before it. A drag let go exactly where it began kept its last step's picture, of another view, with XPU2's
finished regions over it. It is told by the camera of the picture on screen now (`rheaStepShown`), and a step of that very
camera draws nothing: the release begins XPU2's frame at once.

**Against the finished picture.** Section 50 was measured on Rhea's own scenes. On the Cobra a drag's last step was set
beside XPU2's picture of the same camera, and only once XPU2 had said it was finished: at rest most of what shows for a while
is still Rhea's, and a comparison with that proves nothing (made once, and believed for a day). Its body paint, a dark blue
metal with glitter flakes under a clear coat, came out nearly chrome: twice the red and green on the bonnet. What was wrong,
the same for both devices (`rhea_light_core.h`, `matter.h`):

- **How much a reflection gives back** was `lobeAlbedo`, MoonRay's figure for choosing samples. Under a coat it is asked with
  the view from outside, where the coat bends it: Fresnel's white edge far too early. Now the lobe's own samples tell, four
  about its middle, weight by density (`givenBack`).
- **How wide it is.** A coat spreads what comes out of the metal under it: half as wide again seen straight on, three times
  along the slant at 70 degrees. In the coat's own narrow mirror the wing, in the shade, showed a dark spot and was black; the
  finished picture gathers the bright sky from far about. The spread is read off the same four samples, as the round lobe of
  the same area, and a metal under a coat is a broad reflection (`mirror[1]`) from roughness .12 on.
- **Flakes.** On a camera's ray XPU2 looks for the one flake a point lies on, and a pixel's many samples even them out. One
  ray a pixel gave white specks and black ones. A paint with flakes and no textures (`Plan::flaked`) is read as a path past
  the camera reads it: all flakes as one sheen of their mean colour.
- **A cell far coarser than asked for** lit whatever fell into it: a sunlit sliver of a seat, seen once, the whole seat. For
  what a ray sent on meets, a cell's light counts in full near the size asked for and fades out at some five sizes above it
  (`toldAt`), the traced estimate (`guess`) taking over.
- **The sky indoors.** A surface's last or faint reflection took the open sky without asking what stands in the way: the
  floor of the car, 9% of it, went white. It takes as much of the sky as the place's own light tells of now (`openAt`). And
  where the sky alone lights a scene, what blocks it is taken to be lit as the place itself is and to give two fifths of
  that back, not a third of every object's mean light, most of them out in the sun.
- **What is its reflections alone** (a metal, a paint) has a ray sent for them however faint, behind glass too: the mirror
  hanging over the scuttle shows in it again.
- **Two objects in one cell of the grid** are never drawn between its nodes, even of one depth and brightness: paint against
  rubber had teeth two pixels deep along the whole gap. Nor is one object that faces two ways there (`creaseCos`): a wheel's
  spokes, one mesh with its rim and a hand before it, came out as blocks four pixels wide. 1 to 2 ms a step.

**Numbers** (i7-4930K, RTX 3090; the user's view of the Cobra, 1080 x 608; the middle of a drag's steps). A step: 487 ms on
the processor, 134 on the card at first, 60 before the colours were put right, 66 after: of the 5, half are the paint's own
samples, half the rays for faint reflections; read only where they matter they cost the same, for it is the bonnet and what
lies behind the windscreen that need them. A drag's last step against XPU2's finished picture of its camera (relMSE): .89,
.43 with the paint's own samples, .13 now. Section 50's drags: car .078 to .076, behind it .101 to .066, dragon .305 to .259,
machine .132 to .093; the usual look as it was. In Modo a drag of four seconds showed one picture, and another none; it shows
27 and 39, 137 to 168 ms behind the hand. In the usual look 14 steps a second, each drawn twice, 70 to 77 ms behind (it was 7
pictures a second), MoonLightIPR at the same view 8 pictures a second, 269 ms behind.

**Switches** (`XPU2_SESSION_RHEA_`): `LIGHT_CARD` 1 (0: the processor), `LIGHT_CORE` 0 (1: the processor by the card's
source), `LIGHT_WHOLE` 1 (0: the coarse grid first, the fine one as it asks), `BACKDROP` 1 (0: the learned map).

**Left over.** The card sleeps once XPU2 has finished its picture at rest, and the first step of a drag then takes about
0.3 s while its clocks come up; the user's power settings are not ours to change. (Cameras given by a map of rays,
`Camera::map`: baking ones and a dome's two eyes. Rhea draws neither, in any look.)

## 53. Phase two in five passes (2026-12-23)

The user: "for phase 2 rhea, lets split this phase into xpu2 subphases, like iterative passes by 5. So right now, it reaches
up to 30 percent by default, but from that 30 percent, lets split this into five smaller passes." The 30 percent is RT Sample
%: of 16 Generation Samples, five a pixel. Section 29 gave a region all of them at once, region after region: on the user's
Cobra (1080 x 608, 16 regions) the picture's edges waited 11.8 s for any of XPU2's light.

**A share of the seed at a time** (`RenderOptions::regionalRounds`, `Adaptive::regional`): pass p of the frame is region
p % regions' share p / regions of its samples, so every region has its first sample before any has its second. At most as
many passes as the seed has samples. Larger Generation Samples: the seed's passes first, XPU2's adaptive generations after.

**What is shown** (`phase_two.h`, a part of its own, tested alone). A region shows its last pass that is whole; the next one's
samples stay hidden until all of them are in, then it fades to them over half a second (the user, 2026-11-22: no "black grid
iterations"). Rhea's picture R stands in for the samples still to come: with c of n in, X their mean,

    shown = (c X + m R) / (c + m),   m = min(8, n - c) x confidence

so each of five passes lets go of a fifth of it, and the last is XPU2's own. With section 29's constant 8 the passes would
have shown 11 to 38% of XPU2's light, and the end the rest in one step. c is smooth over the picture (the regions' samples blurred
over their tiles), so a region a pass ahead of its neighbour has no edge.

The confidence is Rhea's own (its doubt), and less where the two pictures part grossly, a highlight the cache holds as seen
from elsewhere: past 1.7 times as bright, none at three times. It took three tries to look right:

- told over 3 x 3 pixels, all or nothing, as section 29's: single pixels of the Cobra's windscreen let go among others that
  did not, dark specks all over it from the second pass on;
- over 7 x 7 pixels, averaged over as many again, and held to what XPU2's samples allowed so far (3 / sqrt(samples)): no
  specks, but stricter from pass to pass, so the car's seat, a third too bright in the cache, let go in patches at the third;
- the same with a tolerance that does not tighten: a moderate difference goes a fifth a pass, as all of the picture does.

**Full launches** (`RenderOptions::fullLaunches`). The first version was slower, 17.6 s for 13.0. A launch lasts as long as
its slowest path however little it holds (here 40 to 80 ms), and realtime's went out 2.5 to 4 times too small: sized by chunks
of four samples a pixel, where a pass of one sample has chunks of one. Before the passes too: 41,000 samples a launch, on a
card that runs 65,536 paths at once. Now a region's share is one launch, what the card does in 0.15 s, one to two samples a
thread, and one is out at a time: it completes the pass, the copy of the film for its picture goes right behind it, and a stop
has one launch to cut short, not two. The regions are as many as that makes of the passes' own samples (of 16 a pixel the
five passes hold five, XPU2's generations after them the rest), 2 to 16, here 8.

| samples a launch | launches | the card's work | samples a second |
| ---: | ---: | ---: | ---: |
| 16,000 | 203 | 16.8 s | 0.19 M |
| 41,000 (before) | 80 | 11.5 s | 0.29 M |
| 66,000 | 50 | 7.9 to 8.7 s | 0.38 to 0.42 M |
| 82,000 (now) | 40 | 7.1 to 7.7 s | 0.43 to 0.47 M |
| 131,000 | 25 | 6.3 s | 0.52 M |
| 149,000 | 22 | 6.5 s | 0.51 M |

A drag begun meanwhile waits for the launch that is out: at two samples a thread up to 0.25 s, for a picture done 0.3 s sooner,
and the drag is what is felt. At one a thread its first picture comes 0.02 s sooner, and phase two is done 0.9 s later.

**Pictures beside the feeder** (`RenderOptions::picturesAside`, `Watch::tick` and `turn`). The thread that feeds the card made
each picture too: the film merged, the outputs resolved, the store taught, the fades drawn, half a second on one core, 34
pictures in 13 s. They are made on a thread of their own, that work split over the processor's threads and the processor's own
film left out while it holds no sample (200 MB copied a picture). What needs the card's context (the store sent to it) stays
with the feeder (`turn`). The store learns on a thread beside that one, twice a second at most, or a fade went by in one step of
0.33 s. And in the denoised view each picture asked whether the denoiser had failed, and was answered once the picture in hand
was done (0.24 s a picture where 0.09 was the work; 4 s at a session's first, OptiX's denoiser being made): it has a flag of
its own now (`RealtimeDenoiser::error`). Before the passes that wait was the feeder's.

**Texture tiles read beside the pictures** (`GpuLane::landHeld`). A tile the card asks for was read from the disk by the thread
that feeds it, before its next launch, and by a drag's step before it handed its picture over. On a hard disk busy for another
program ten tiles held the picture 0.65 s, and a stop went unseen for 0.4. They are read on threads of their own now, the card
going on with the next level up, as it does for a tile not there yet, and sent up by a later call. A frame that ends has them
all: samples taken a level up are rendered again in full as ever.

**Stopped** by the next drag: what is on screen is kept as Rhea's picture, and serves as a move's source only as far as every
pass is in and faded to (`PhaseTwo::complete`), so a picture of one sample a pixel never does. But where there is no other, a scene's first picture:
then it is that, as it was seen, Rhea's first look where XPU2 had not come yet, with how far each place is (`completeWarp`). It was XPU2's film until
2027-01-01, which is black beside the regions begun, and so was most of every picture of such a drag.

**Numbers** (i7-4930K, RTX 3090; the user's view of the Cobra, 1080 x 608, five samples a pixel, after a drag):

| | before | five passes |
| --- | ---: | ---: |
| the first pass (before: the last region) covers the view | 11.9 s | 1.6 s |
| XPU2's light on half the view | 8.0 s | 1.4 s |
| done | 13.5 s | 8.6 s |
| pictures shown; the longest wait between two | 33; 0.75 s | 146; 0.22 s |
| the largest change from one picture to the next | 1.1% | 0.3% |
| off the finished picture after 2, 4, 6, 8 s | 8.1, 7.5, 6.0, 5.0% | 7.1, 5.3, 2.7, 0.0% |
| the denoised view: done; the longest wait | 14.6 s; 0.77 s | 9.0 s; 0.27 s |
| after a drag of eight steps: done | 13.4 s | 9.3 s |
| RT Sample % 100 (sixteen samples a pixel): done | 19.8 s | 16.5 to 17.5 s |
| a new drag's first picture, 0.6 to 3.5 s into it | 0.14 to 0.23 s | 0.15 to 0.31 s |

The finished picture is the same (relMSE 0.0000 against section 29's, plain and denoised). What it costs is the last row: a new
drag waits for one fuller launch, some 0.08 s more on a quiet disk; on a busy one it no longer waits for a tile (0.5 to 1.0 s).

**Switches** (`XPU2_SESSION_RHEA_`): `PASSES` 5 (1: section 29's way), `FULL_LAUNCHES` 1, `REGIONS`, `FADE_SECONDS` 0.5.
`XPU2_SESSION_TILES_BESIDE` 1 (0: every tile waited for). `XPU2_SESSION_LAUNCH_LOG=1`: each launch, its samples and its time on
the card.

## 54. Live materials, the default look (2026-12-23)

The user, after a day with the light alone (sections 50 and 52) on their Cobra: "this is amazing, Rhea is performing so
well", and "yes make the new look the default". Preferences call it **Live materials**, first in Rhea style; Hybrid,
Radiance projection and Vector gradient are there to choose as before.

**Told as the other styles are** (`draft.txt`: "on live"), so another style shows with the next command and nothing is
loaded again. The session settles the look once a command, before anything is drawn for it (`rheaSetLook`), by the style
and by the scene alone: it cannot change from one step of a drag to the next.

**Where it is not drawn** (`rheaLightNot`, its reason in the log): the hybrid look is, wherever the card would not shade
it. That is where the processor alone renders, there is no card, meshes or objects are the processor's alone, the scene's
lights are (`GpuLane::cpuOnly`), or the card's program could not be made. The processor can draw it (section 52), but took
0.49 s for a step of the Cobra's drag that takes it 0.07 in the hybrid look. `XPU2_SESSION_RHEA_LIGHT`: 1 on the processor
too, 0 never.

**Two kinds of cells.** One look's cells hold colours, the other's the light alone, and either read as the other is wrong by
the surface's own colour. Where the look changes, the store goes aside under its scene's key (`StoreCache::park`) and
the next one starts empty; one kept is taken back by its own kind only, in memory now as on disk before (`shapeFlags`).

**Hair and fur.** The look had been tried on cars. On a scene of many materials (skin, glass, metals, a lamp, a half present
veil, smoke, a tuft of 4,000 hairs) all held but the hair: a smooth dark lump, its lobes taken for the wide mirrors they are
and smoothed over the tuft as those are. What comes out of a tuft has been from strand to strand and has the colour the hair
was given (its absorption is made from that colour to that end), so hair is a surface of that colour here (`hairColour`),
and the light in its cells is all that is seen of it over the colour, its highlights in it (`Matter::hair`, `lightOf`): no
diffuse output has it. Strands show again, as bright as XPU2 has them. A strand the store does not know is lit as its object
is on the side it faces, never by rays sent about it (`strandsAt`; fur, hair and grass alike): through all the strands
beside it those took the card from 90 ms a step to between 170 and 400.

**What lies beside is not a surface's own.** Twelve seconds' rest where the back of the user's Cobra shows, then a drag, and
the car was purple, with a pink block about the badge on its boot lid. The paint is a metal: no diffuse colour, all of its
blue in its reflections. Where a surface has no diffuse colour but its pixel has diffuse light, that light was kept as the
object's colour as seen (section 50, for skin). Along the badge's rim that was the badge's, red and white; the paint's other
pixels have none and taught nothing, so those few were all there was, for their cell and, by the way it faces, for the
whole body. The grey blocks on the scuttle and the doors were white seats and trim, in the same way. Now only a material
whose light comes from under its surface keeps a colour as seen, and only it asks for one (`Matter::under`). In that view
39% of the drag's pixels were more than a tenth from XPU2's finished picture; now 16% are.

The same mixture hid in the light itself. It is a pixel's diffuse light over its diffuse colour, read at its middle, and a
black pixel with a corner of white in it has some forty times its light: along an edge of a texture all its neighbours are
as wrong, so none holds it back (section 50's fireflies stand alone). So a pixel darker by n times than the brightest beside
it on its surface counts 1 / (1 + 0.04 (n² - 1)): half for five times, a sixty-fifth for forty (`lightClean`,
`XPU2_SESSION_RHEA_LIGHT_BESIDE`). Divided by the mean colour of the pixels about it instead, as was tried first, light was
wrong wherever one thing stands before another: a blue ball, seen past a white one's rim, was learned there by the white
one's colour as well, and was dark over all that the white one uncovered as the view turned.

**A stored "hybrid"** was the default from 2026-12-09, and every OK of Preferences stores every setting, so it tells nothing
of a choice: it reads as the default of today. Hybrid chosen since is stored as "blend". Vector gradient and Radiance
projection stay as chosen.

## 55. Cold and warm, and a card kept waiting (2026-12-25)

The user, of a drag begun too soon after realtime came on: "you have to let Rhea do a full render phase 1 and 2 so the
radiance cache would warm", and "when Rhea is cold, the status indicator should say "Warming light cache"".

**Cold** is a store that no whole frame of XPU2's has taught since it was last emptied: as a scene is opened, a light or
the geometry edited (its key changes), another Rhea style chosen, the cache flushed. **Warm** is once a realtime frame at
rest has come to its own end. An edit of materials alone keeps the store, and stays warm; a store put by that had been
taught whole is warm when it is taken back (`rheaTaught`), one read from the disk always. The session says it with each
line (`@@MODO_XPU2 RHEA <known percent> <learning> <cold>`), the first before the first picture of an emptied store; the
kit shows "Warming light cache" for as long as the last of the three is 1 (`native.RHEA_COLD`), else the share known. What
stood there before was wrong at just that time: the live look's first picture counts all that its rays met, so a store
with nothing in it was "90% of the view known".

**The card waited for the processor.** A step of a drag puts its launch in the card's queue, does the processor's part (the
outlines, the light put together, the denoiser's guides), then waits for the card. On Windows a launch may lie in the
driver until something asks after it, which nothing did before that wait: the two ran one after the other. Asking once,
straight after the launch, sends it off (`rheaLaunch`, `firstHitsBegin`; `cutShort` did so already).

Outside Modo that took a step on the user's Cobra from 76 to 57 ms, and the card's answer from 17 ms after its work to 1. In Modo's
own window it is no gain: 8.0 and 8.8 pictures a second before, 7.8 and 8.2 after; on a wider view 6.0 to 7.0 and 6.2 to
6.8 over two runs each. There the answer came 3 to 4 ms after the work in both builds: something else in Modo sends the
launch off. It stays for doing no harm. A step in the window is some 100 ms, 80 of them the card at work, two thirds of that
on the 100,000 to 150,000 detail pixels: fewer of those, not a better order, is what would make a drag quicker.

**A store that never gets a cell.** Where every surface gives off its light and reflects none (a photo scan worn as
luminosity), XPU2's frames teach the store the surroundings alone. It was then not empty (`ObjectStore::empty`), but had no
cell to send the card, so the card's side had no store, and the processor shaded every step: 0.3 to 0.5 s each for some
110,000 detail pixels. Whether there are cells to send is what is asked now (`cardSlots().empty()`): the card shades such a
scene as it shades any other whose store is still empty.

## 56. A drag's step in little over half the time (2026-12-25)

The user: "I think we can speed up performance if the lights were actually light probe proxies (similar to game engines), in
order to save compute time during realtime drags." Measured before anything was changed: a step of a drag on their AC Cobra, both
phases finished, is 97 ms outside Modo, 72 of them the card at work on some 180,000 points; and of a point's time two thirds go
on reading materials (1.8 of them: its own, and what its reflections meet), not on lights. That scene is lit by its environment,
which costs next to nothing. So it is the materials that were made cheap; probes for reflections would come after them.

**Layers worked out once.** Of the 6,488 maps the kit writes for the Cobra's materials 447 are left to run at a hit. The others are
worked out as the scene is prepared, in XPU2 itself, so its own frames gain too (../xpu2/interactive/INDEXER.md 20). 97 ms to 75.

**Materials looked up by their angle** (`by_angle.h`; `rhea_light_core.h` ByAngle, angleMatter, angled). A material with nothing
to read at a hit looks another way only as it is seen at another angle: its Fresnel. It is shaded once by its own code at 65
cosines, seen from outside and from inside, as a table on the card, and a hit on it is two entries and what lies between. The
processor, which shades the outlines and the first picture after RT goes on, reads the same tables. 75 ms to 57; 0.2 materials
a point are left to read.

- *Which.* No maps, or flat normal maps alone (`readsNothing`: each Modo material has two); no hair, points or rounded edges; a
  DwaBase or UsdPreviewSurface material. A mesh that is an open sheet has another table than a closed one of the same material,
  for what goes through it.
- *Whether the angle is all there is to it is tried.* Each entry is made at three places, turned another way in each. Where they
  do not agree within a sixth there is no table and the hits are shaded as ever. A metal brushed one way is refused outright.
- *Lamps.* A point the view sees itself, with a lamp to be seen in a reflection that is not sharp, is still shaded whole: the
  lamp's glint is made from the material's lobes, which a table does not have.
- *Kept* until a material is another (`update` goes by the records, not by the plan, which a moved camera makes anew). Made in
  14 ms for the Cobra's 23.

**A coated paint's roughness jumped.** One patch of paint came out up to 14 of 255 less blue than before. `givenBack` works out how
rough a reflection is from four samples about its middle, laid along the lobe's own axes, and those lie as chance has it: two
neighbouring spots of one paint, seen at one angle, were 0.31 and 0.42 rough, wherever one of the four fell below the horizon. A
table's entry is the mean of twelve such readings, a quarter of a right angle apart at each place, and has no jumps. In XPU2's
finished picture that patch is less blue still: the table is the nearer one.

**Tried, and not kept.**
- *Every second detail pixel*, those between made from their neighbours where they agree: 2 ms at most now that a point is cheap,
  for a second call to the card and 200 lines.
- *The store looked up in single precision*: lookups are 2 to 4 % of the time, not the fifth they were taken for.
- *Fewer threads a launch, points taken by the batch, the nearest texel instead of a filtered one*: slower, or no quicker.
- *The four samples laid in the plane of the view*, to be rid of the jumps where a material is still read whole: no nearer to the
  finished picture.

**In Modo's own window** (1080x608, both phases finished, two drags each, builds in turn, on an i7-4930K and an RTX 3090): 5.8 and
6.2 pictures a second became 11.5 and 11.5, 208 ms behind the hand became 129; from closer by, 7.5 became 12.8 and 14.5. The Cobra
lit by eight lamps: a step of 72 ms became 53. A scene of one of each kind of material, whose floor is textured and whose fur has
no table: 128 became 120. The first picture after RT goes on, which the processor shades: 1.2 s became 0.7. The pictures are as
near to XPU2's finished one as they were.

Switches: `XPU2_SESSION_RHEA_LIGHT_ANGLES=0` (no tables), `XPU2_SESSION_FOLD_MAPS=0` (every map run at every hit).

## 57. A material's value edited, and pulled (2026-12-26)

The user: "we need to fix the delay in Compositor, where a preview update takes about 1-2 seconds. Seems like it's an unnecessary
scene read by Modo, and also material updates/changes". On their AC Cobra a colour's first new picture stood 5.4 s after the edit,
since the kit sent the car whole again and the store began from nothing; and while a colour was pulled nothing of it was seen. What
the kit does about it is in `material_edit.py`, `material_text.py` and `host.material_step`; what the card's scene does, in
../xpu2/interactive/INDEXER.md 21. This is the session's part.

**A single edit is drawn as a drag's step is.** The first picture of an edit went through three rings and a fade of 0.4 s from the
picture before it, so that a new colour was whole 0.9 s after the edit had come. Now: one ring, no fade, the store's letting go of
the edited objects (`ObjectStore::forget`, 35 ms on the Cobra) after the picture instead of before it. 0.36 s. The fade stays where
the light cache is taken back and where realtime comes on. `XPU2_SESSION_RHEA_EDIT_FADE=0.4` brings it back for edits.

**A value pulled** (the kit marks each step `drag`, as it does a camera's) is phase one alone for each step, finished before the
next is taken up. Of XPU2's own nothing is made for it: no scene for the card, no frame. The light in the store stands meanwhile
(`Realtime::materialsEdited`): it was gathered with the old colour, and what a red door throws on the floor goes on being red until
the mouse is let go. The objects pulled are gathered over the steps (`rheaPulled`), and the release, a command without the mark, lets
go of their light once, brings the card's scene up to date and starts XPU2's frame.

**Which materials the card shades by.** The light program read the materials of the card's scene, which is XPU2's and follows after
the first picture. So for an edited material whose maps are read at a hit, that first picture still had the old look. The light
program is now given the plan's own materials, in buffers of their own (`GpuLane::rheaMaterials`). Where the plan's ask for something
the card's scene does not hold (another texture, a deeper stack of maps), the processor shades a pull's steps, and a single edit
waits for the card's scene instead (`rheaCardFirst`): that is the sooner of the two.

**Where the store holds a colour as seen** (skin; `ObjectStore::showsColourOf`), it lets go before the picture: the old look would
be shown from the store itself.

Outside Modo, on the Cobra at 1080x608: a textured material's edit whole after 0.36 s where it took 0.91, a pull's steps 200 to 275 ms
each, and the picture after the release the same as that of the last value edited in one go. In Modo's own window: a colour after 0.6 to
0.7 s, 13 pictures while one is pulled for three seconds where there were 2, and none before the kit's part. What spaces the steps
there is no longer the session but the rest the kit leaves Modo between two looks at the scene.

## 58. A drag among many lamps (2026-12-28)

The user, for the round towards 1.0: "improving Rhea RT performance. This will be stress-tested on Sponza". That hall has 3.3 million
faces, 28 materials with maps, 21 point lamps, a sun and a sky. With both phases finished, a step of a drag at 827 x 827 took 157 ms
outside Modo (i7-4930K, RTX 3090), 107 of them the card's.

**Lamps in reflections were half of a point's time.** `nextGlint` looked for each lamp along up to sixteen directions of each lobe, and
each question to a lobe was a call into another of XPU2's programs: some two hundred a point. Now:

- *What a lamp could add at the most is worked out first* (`lampIn`, a round lamp or a sun in a lobe of plain facets): the lobe's answer
  were its facets to stand as near to its middle as the lamp's nearest edge allows, with none of them in another's shadow. Lamps that
  together stay under a hundredth of the point's known light (`Settings::glintLeast`) are passed over. No such limit is told of a lamp
  that the surface's own horizon cuts.
- *A lamp small against the lobe* (seen under less than a tenth of the lobe's width) is looked for along its middle alone. A direction
  over the lobe as good as never finds it.
- *The common lobes are asked by their own functions* (`lobeAsked`, `lobeWay`, `lobeWhole`), the general one's numbers to the last bit.

`XPU2_SESSION_RHEA_LIGHT_GLINT_LEAST=0` looks for every lamp along every direction.

**Outlines find their pixel nearest first** (`coverEdges`). Each of an outline pixel's sixteen rays takes the colour of the pixel nearby
that shows the same surface; the nine about it are looked at from the nearest on, until none left can be better. Where none of them shows
it, the sixteen around them are looked at too: a ray that finds none is shaded on the processor, at the price of a thousand found.

**Broad reflections are smoothed eight nodes at a time** (`wide_light.h`, AVX): each figure in a row of its own, the plain loop's
numbers to the last bit.

**What XPU2 renders for the store asks the lamps for less** ([INDEXER.md](../xpu2/interactive/INDEXER.md) 24): the light cache of a view
in Sponza is whole after 29 s where it took 99 (the session alone, the textures in memory). After a drag's end it took 27 s where it had
taken 77, on the trial before the last.

A step, the quickest of three replays or more: Sponza 157 ms to 128 (the card's part 107 to 86, outlines 18 to 12, rings 12 to 7), the
AC Cobra 52 to 48. The Cobra's pictures are as near to the release's as two runs of the release are to each other. Sponza's are a little
further, in its faintest highlights: .0022 a pixel, two runs of the release .0015.

**What holds a launch is one point in a hundred.** Where the store has nothing yet, a point's light is estimated from 24 rays to the sky
and one to each lamp, one after another. Among threads that read materials each of these rays waits 0.7 ms, so such points end 13 ms after
the last point was taken up. The same rays in a launch of their own take 0.8 ms in all.

**Tried, and not kept.**
- *The slow points put off into a second launch*: 183 ms against 128. Their materials are read twice, and the second launch has a tail of
  its own.
- *The points that cost most first; a loop within the loop for shadow rays; fewer registers; the volumes' programs left out; fewer
  threads a launch*: no quicker, each measured in turn with the others.
- *XPU2's own shadow rays gathered and sent from one loop*: the graphics driver was still compiling after 47 minutes, with 23.5 GB of
  memory. The path tracer as it is takes it 19 to 27.

## 59. Shadows for what the store has not learned (2026-12-30)

The user: "for improving Rhea, we can have shadows like what they have in games, where it's sort of dithered/ghostly when moved. Not
sure what's that called, but it apparently highly performant". It is called stochastic shadows with temporal accumulation: a ray or two a
pixel to lamps taken by chance, and what they tell kept from picture to picture. Between pictures a shadow is dithered where it is new,
and leaves a ghost where it was.

**Where they are used.** Only where the store has nothing. A camera's drag is mostly over places it knows (88 % of Sponza's, step by
step). A lamp or an object that moves empties it, and then every step of the drag is an estimate.

**What the estimate was.** A patch of eight to sixteen pixels: 24 rays spread about its normal, one to the middle of each lamp, and a
third of the mean light of whatever object a ray met. A sun's shadow came in blocks, the shade was 39 % too dark in Sponza, and one ray
to a lamp's middle has no soft edge.

**How it works now** (`rhea_light_core.h`, from *Told* on; `XPU2_SESSION_RHEA_LIGHT_SHADOWS`).
- *Its own launch, ahead of the points'* (`__raygen__rheaShadows`). It reads no material, so its threads stay together: 22 ms a step for
  370,000 pixels in Sponza, 1 for 75,000 before the coffee maker (58: the same rays among threads that read materials each waited 0.7 ms).
- *What a place asks:* a ray to each of up to two suns; some to the other lamps, each as often as it would light the place with nothing
  in its way (`lampAbout`) and to a place on it by chance; some about the normal, for the sky and for the surfaces around. A surface met
  has the store's light, or what is told of that very place, or else one ray more to one lamp. The light goes on from there as often
  as the scene's *Diffuse* bounces allow (`onward`).
- *What is kept is how much of the lamps' light comes*, not the light (Heitz, Hill and McGuire 2018, "Combining Analytic Direct
  Illumination and Stochastic Shadows"). What they would give with nothing in the way is worked out at each point, without noise.
- *Kept by place* (`Told`), in cubes as wide as two pixels and more, by the way the face looks and the object it is of, on the object
  where it moves. Every size is told; a place is read from the finest that is sure enough of it, by how its rays differed. So a shadow's
  edge is sharp once a few pictures have told of it, and smooth before. What comes from about a place is also read from a finer cube
  where that parts from the wider one by more than chance, from the finest only where it is darker (`farOf`).
- *When something moves* half of what a cube held stays, up to a few rays' worth (`SunKept`, `LampKept`, `FarKept`): the ghost, gone after
  a few steps.
- *A sun in the environment's picture* is found (`rough_sky.h`, `sunIn`): the brightest spot, no wider than 8 degrees, that gives more
  than 15 % of all that a surface facing it gets. It is asked as a sun, and the rest of the picture without it.

**Never fed back.** What the rays told is the drag's alone: the store learns from XPU2's samples, as ever.

**An object that moves is drawn by the card.** Its steps were the processor's, since the card's scene still had the object where it was. The
card's instances are now put in their places before the first phase (`placedOnCard`): with the AC Cobra turned as a whole, about 300 ms a
step before and 90 to 125 now.

**A lamp that is pulled is seen while it is pulled.** The kit sent its steps as edits for XPU2 to render, and each stopped the one before
it. They are a drag's now. XPU2 waits until the mouse has rested for a quarter of a second (`XPU2_SESSION_RHEA_MOVE_WAIT`), the samples of
the picture it was at are not learned (they are of the lamp where it was), and no key is made for a store that the next step empties.

**The lamps the camera sees stay in the picture** (`lamps_seen.h`). A drag's picture is of the surfaces its rays meet, so a softbox
before a backdrop vanished while anything was pulled. XPU2 lays such a lamp's light over what stands behind it; so does the first phase
now: eight by eight pixels at a time, 4 ms for three softboxes that fill a third of 800 x 1000 pixels, and none while neither the camera
nor a lamp moves.

**Measured** (i7-4930K, RTX 3090; outside Modo, a compile beside it at idle priority). Sponza at 827 x 827, its sun turned 3 degrees a step:
247 ms a step, 248 before; the first picture after 112, before 78. Against 32 samples of XPU2 the picture has 1.08 of its light where it
had 0.84; blocks of pixels are off by .050 where it was .085 (the mean square), and the darkest third of the picture is 17 % too bright
where it was 39 % too dark: what is left of the leak below. A camera's drag there: 140 to 148 ms, 149 before.

**Tried, and not kept.**
- *The light itself told of a cube*, or its share against `lampAbout`'s word alone: a smooth body between three wide lamps was mottled like
  leather, though nothing shaded it. Which part of a lamp a ray goes to changes what it brings more than its shadow does. The share is now
  told against the same rays' own light.
- *A finer cube only once it is sure of itself:* with the open sky seen by one ray in twenty, a cube of 32 pixels is not sure for a long
  time, and the one of 128 has the light of the open court in it. Under Sponza's eaves and in the windows of its gallery the shade was twice
  as bright as it should be, 41 % too bright over the darkest third of the picture. (Not the bounces, as thought at first: bounding them
  changed nothing there.)
- *A finer cube wherever it parts from the wider one:* 22 %, but of a few rays two may find the sky by chance, and an open wall gets grain (0.06 to
  0.19 in tests/test_rhea_shadows.py, `eaves`). *The cubes of 32 pixels alone:* no grain, but 31 %; the gallery's windows are narrower.
  That a cube is darker by chance is much rarer where the light comes by a few bright rays, so the finest ones are trusted in that.
- *A size of cube taken once it had so many rays* (96 about the normal): too few beside a bright lamp, more than enough before a plain
  wall. Now by how much the rays differed.
- *The store asked for at every size by the rays about the normal*: a place it has nothing of goes through all of them, and a few such
  points held a launch up for 7 ms. One cell, of four sizes.

## 60. The warm cache kept while a lamp is dragged (2026-12-30)

The user: "is it possible to decouple rhea's warming up cache with light drags? the moving light would screen over the already projected
radiance". Light adds up, so it is: a lamp's own part taken out of the light there is, and put back where the lamp is now.

**What it was.** A cell of the store holds one sum, the light of everything. A lamp moved made it wrong everywhere, so each step emptied
the store, all of the view was an estimate (59), and after the release Rhea was cold: "Warming light cache", until XPU2 had been over the
view again.

**How it works now** (`Realtime::lampsChanged`, `Settings::stood`; `XPU2_SESSION_RHEA_LIGHT_STANDS`).
- *The store is set apart, not emptied*, with the lamps it was learned under. Its copy on the card goes with it (`GpuLane::rheaStands`):
  none of it is sent again.
- *A place it knows* has that light, less what the changed lamps gave it then, and with what they give it now. Both are told by the rays of
  59, by the same random numbers: where a lamp has hardly moved the two hardly differ, and a drag begins from the picture on screen.
- *What is told of the lamps as they were stays* from step to step, in a table of its own: they do not move. Always from the light that
  was learned, never from the step before, so nothing adds up.
- *What the change does to the light from about a place* is told by the rays about it: at the surface each meets, the lamps as they are less
  the lamps as they were, and what is told of that place's own change.
- *A surface seen in a mirror alone, and hair*: as much of the lamp comes now as came then.
- *XPU2's samples* teach a store of their own from the release on. Where it has no cell yet, the light that stands goes on. Once it has four
  samples a pixel, or a whole frame's, it is the light that stands for the next lamp pulled.

Any setting of a lamp will do: its place, its size, its brightness and color. Not the environment, a portal, or more than eight lamps at
once: the store goes then, as before.

**The rest where the lamp gave most of the light** (`RestKind`, `restOf`). What stood at a place less a lamp's part is small beside what a
cell is off by where that lamp gave nearly all of it: once the lamp had moved on, dark specks stayed on the backdrop. There the rest is the
mean about the place, over cubes of 8 or of 32 pixels.

**Glass** (`goesOn`, `oneMore`). A lamp's shadow ray ends at glass, in the path tracer too: what stands behind it is lit by paths that go
out through it and come to a lamp. The rays about a place do that now, and the view's own go on to the place behind the glass, which had no
light in a drag, or had it in patches (the user: "there also seems be shadow artifacting inside the coffemaker as well"). Two of the path
tracer's own limits are kept to, or the light is another:
- through glass a path goes on past the scene's bounces in all, as far as its mirror bounces (`mirrorOutsideTotal`): the plate under the jar
  lies behind four surfaces, and ended by the first limit no light came to it at all (.06 where .27 is right);
- a path brings no more than the clamp lets it, the colour of the place in it and the number of paths it is one of. A small lamp is met by
  one ray in two hundred, and brings that one a lot: held too loosely, the plate was .67.

**Measured** (i7-4930K, RTX 3090; the user's coffee maker at 661 x 826, its lamp pulled .04 m a step, steps .12 s apart; the last step
against 47 samples a pixel of XPU2 with the lamp where it ends).

| | pixels off by | blocks of 12 | light | darkest third | a step |
|---|---|---|---|---|---|
| the shadows of 59 | .0219 | .0146 | .966 | .998 | 64 ms |
| the lamp put on the card before the first picture, the store emptied | .0141 | .0090 | .964 | .942 | 67 ms |
| the store left standing | .0126 | .0067 | .991 | .997 | 91 ms |

The time is not in the new part: with all of it left out of the card's program a step took as long. It is what a look into a full store
costs, which a camera's drag pays as well (75 to 86 ms here).

A second pull of the lamp 2.5 s after the first is off by .0061 (blocks) against the picture that follows it, a turn of the camera by 24
degrees right after a pull by .0109.

**Why so.** From the light that was learned, not each step from the one before it: what one is off by would stay in all that follow. And
added, not laid over the picture as a screen, as the question had it: light adds up, and where the lamp has gone something is to be taken
away.

## 61. A drag's step in less than half the time (2026-12-30)

The user: "see if there can be any more latency improvements to Rhea". In Modo's window a step of the coffee maker's lamp (800 x 1000) took 126
ms and a picture came to the screen 25 to 35 ms after it. The time was looked for by the clock first: `XPU2_SESSION_STEP_LAPS=1` tells each part
of a step, from the kit's command to the picture handed over, with nothing between them (`StepLaps`).

**The looks into the store in floats** (`rhealight::storeAt`, `cellMeans`, `cellLight`). They were the processor's, in doubles, of which a
graphics card made for games does one in the time of sixty-four floats (the RTX 3090: 0.56 against 35.6 TFLOPS); a cell's light by its slope (43)
took thirty divisions. Where a place lies among the cells is worked out once now, in whole numbers: 65536ths of the finest cell (`partsOf`), from
which each size's cell and the way between two come by shifts (`between`). The camera's place is kept in two floats a coordinate, so that a scene
100 km from the middle has the same cells. The store's own look (`rheastore::lookupHit`) is as it was: it is in card programs that everybody
would have to compile again. 180,000 looks into random cells, for three kinds of camera, at the middle, 1 km and 100 km out, find the same cells,
and light the same to 6 in a million as a mean, 3 in a thousand at the most.

**A point's rays, the brightest first** (`Point::Most`, `Least`; `GuessBeyond`). A launch lasts as long as its longest point's rays, one after
another: 2,279 points of the coffee maker took longer than 47,000, and with glass left out the 50,000 of a step's details took 5 ms in place of
14, for a few in the jar that sent 22 rays each. A point is held to sixteen now. Which sixteen matters: the last way found was the next one
followed, and a limit cut off what lies behind the jar; by how much of the point's light each would bring, what is left out is the least of it.
(Ten were too few: the plate under the jar is seen with fourteen, and lost the light on the glass before it.) Beyond the view's own hit a way
that would bring less than a fiftieth is not followed. And what is met in a mirror or behind glass, where nothing is known of its light, asks for
it with eight rays, not thirty-two.

**What a launch pays for**, a part of the work left out at a time (the user's AC Cobra, its camera dragged; ms on the card, at one and the same
clock):

| | the grid's 41,000 points | the details' 158,000 |
|---|---|---|
| all of it | 9.4 | 15.4 |
| no material read: grey | 5.5 | 7.3 |
| no look into the store | 7.7 | 12.0 |
| the view's own hits alone, with all they ask for | 3.7 | 4.7 |

The view's own points are cheap for what they are: those beside each other ask for the same. What they show in turn is not. Each ray meets
another surface, and thirty-two threads that go in step do thirty-two things one after another. So
- *what brings little of a point's light* (`Point::Faint`, under .15 of it: what paint shows of the paving, or a pane) meets surfaces in their
  mean colours, as a broad reflection's rays did already; chrome, and what is seen through glass, reads them in full;
- *the details' points go to the card in the order of their materials* (`rankMeshes`, `sortDetails`), by what their cell's corners show, those
  that are read at each hit first: a fourteenth less;
- *what is told of the eight cubes about a place* (59) is asked for all at once (`toldAbout`): it lies beside each one's key, one wait for memory
  in place of eight.

**What a step made anew, and need not.**
- *The outputs of its picture*, zero but for its depths, were made zero at every step, 40 to 60 MB: the picture changes places with the one
  before it, and the note that it was clean stayed behind. It goes along now (`Realtime::Laid`).
- *The picture before it* was kept at every step, its depths written out and read back, for a warp that a store with cells in it never makes. It
  is kept once a command comes that wants it (`drawsOverLast`).
- *A lamp's step* started everything over, not the light alone (`startAnew`): 23 MB given back and asked for again, and each lamp the camera sees
  looked for anew, three softboxes that had not moved (`LampsSeen`: each is kept until it or the camera moves).

**The processor's part.** With the card's launches down to 20 ms of a lamp's step, the rest was the processor's 28, none of it for one thing.
- *Each look over the grid* was 11 MB of memory, 35,000 nodes of 330 bytes, and a step took fifteen of them, three on one thread alone (what is
  to be filled in, faded, estimated: nothing, where the store knows the view). What the picture needs of a node is 64 bytes, taken out once
  (`Bare`), and the one rule of a smooth cell reads those (`smoothBare`).
- *The picture beside the details*, made while the card is at them, took longer than the card: each of 540,000 pixels looked its cell's four
  corners up anew. It is made a cell's row at a time now, of the smooth cells alone; the others' pixels come from the card.
- *Outlines* were looked for at every pixel. There are none but in a cell that is not smooth and beside one (`edgesAbout`).
- *The threads* (`Pool`): a pass was over once each of twelve had been woken and heard from, 0.05 ms of it, 0.2 after a rest, some thirty times a
  step. It is over with its last item now, and a thread looks out for the next pass for 0.06 ms before it goes to sleep.

**Card and processor asleep** (`GpuLane::stir`, `turnCores`; `XPU2_SESSION_WAKE=0` turns all of it off). With nothing to do for some seconds an
RTX 3090 goes down to a tenth of its clock, and whatever it is given then, it stays there for 0.24 s before it comes up: a drag's first launch
took all of that. The kit tells the session as the mouse goes down anywhere in Modo (`Channel.press`; the session waits for it as it waits for a
command), and the card clears memory until the first step comes.

And in the drag itself. A step has the card busy a third of the time, or less, and the processor as well. Half a second into a drag that was too
little for the card's driver, which took its clock down by a third, up again and down, and for Windows: what took twelve threads 1.9 ms took them
5. The quicker the steps became, the more of them were slow; the car's step had not gained anything from all of the above, by the clock on the
wall. Between two steps, and for a second and a half after one, the session clears memory on the card now and gives each core a turn of a fifth
of a millisecond at a time, too short to be in Modo's way (`XPU2_SESSION_STIR`, `_STIR_CORES`). Only so long: kept awake whenever realtime is on,
the card alone would draw 60 to 130 W for nothing.

**On Modo's thread.** A followed drag is looked at as soon as Modo tells of a move, no closer than 30 ms apart (it was every 60 ms), and its
picture is painted as it comes, not after Modo's timers and the mouse's moves. While steps go one from another the scene's settings are not read
(they were at every look and for every picture), and of the scene's parts only the one that is new is searched for the moved item's name.

A pull at the preview's own handles painted them, and the words beside the pointer, at each of the mouse's moves. In about half of the runs that
took 10 ms each: the same scene in the same window is painted in 1.4 ms or in 6 to 7, from run to run, while everything the kit works out takes
the same. With 125 moves a second nothing was left of Modo's thread for the pictures that were ready: 7 a second, with a step every 48 ms. All of
a pull goes at the drag's pace now (`TransformTool._step`, 30 ms): 17 a second in the slow way too.

**The release** was drawn as any view at rest is: in rings from the middle out, over the coarse picture. The first of them was shown, all beside
the middle blurred, after the sharp picture of the drag's last step, and the whole of it took 0.22 to 0.25 s. It is drawn in one go now, as a
step is (`rheaAtOnce`): 0.07 s, and XPU2's first samples are seen 0.2 s sooner.

**Measured** (i7-4930K, RTX 3090).

| | before | now |
|---|---|---|
| the coffee maker's lamp, 661 x 826, outside Modo | 91 ms a step | 32 |
| the AC Cobra's camera, 1080 x 608, outside Modo | 67 | 49 |
| the lamp in Modo's window, 800 x 1000 | 126 ms a step, 5.8 pictures a second | 46 to 48 ms, 16 to 17 |
| the car's camera in Modo's window, 1920 x 1080 | 127 ms, 5.2 | 105 ms, 8.2 |

**Why not** the grid's colours for the details beside an outline, whose surface its nodes show (tried: an eighth of the card's time on the car, a
sixth on the coffee maker). They are a few pixels off, and right under the coffee maker, where the floor is darkest, a pixel took the light from
where it is not: dashes along its foot. Nor one ray for all that are left past the limit, as often as each brings its share: the jar's sides were
dithered.

**Nor** the grid's own points sorted likewise, by what each place showed a step ago (half a millisecond more, not less: in blocks as they lie
they are nearer to each other), nor the store's cells eight at once as well (2 ms more on the car: they are over twice as large as what is told
of a cube).

**A word on comparing.** Until both were kept awake, a run of eight steps was mostly quick ones and a run of twelve mostly slow ones, and half a
morning's comparisons said nothing but that. What a hundred thousand plain hits cost tells the two apart: 0.36 ms, or 0.56.

**Why not** keep the card's answers from step to step, with the camera still: what a point meets and what the store has there do not change while
a lamp is pulled, and are most of what a launch works out. It would take a table as large as the picture and rules for what lets go of it.
(A Render Boolean's drags have such a table since: 66. A lamp's do not.)

## 62. Rhea through a vintage lens (2026-12-30)

The user's saved coffee maker is seen through a \*dwVintageCamera (\*: one of the kit's own classes, proposed as an extension of MoonRay), and
there Rhea stepped aside: "the camera's vintage lens, which Rhea's view from one point cannot follow". XPU2 drew those drags itself, coarse
first, and none of 50 to 61 reached them.

**It has such a point** (`rhea::LensView`, lens_view.h). The rays through the middle of the iris, one for each place on the film, all cross the
lens's axis at its pupil, 22 to 116 mm ahead of the film. Over a whole picture that place wanders by 4 mm at the most, for all twenty of the
camera's lenses. So the view is a pinhole's that stands there, and what the lens adds is told by a place's distance from its middle alone:
- *where it bends the place to*: a curve of four numbers through 48 such rays, off by less than a tenth of a pixel in 1920;
- *how much light comes through*: the mean over the open iris, a table of 25 steps, a channel each (the glass passes red, green and blue unlike).
  With 0.3 to 0.8 of the light in the middle and as little as a tenth of that in a corner, this is half of what such a lens looks like.

Against the lens's own middle ray, in a picture 960 wide: half a pixel off at the most for what is nearer than 3 m, 0.14 beyond.

**Where it goes in.** `View` keeps the film's own camera space, and so every depth XPU2 writes; its focal point is the pupil, and a raster place
is bent on its way to a ray or a point and straightened on its way back (`View::ray`, `pointAt`, `lift`). The card is sent the curve, for the
places it is asked for (`throughLens`); its camera is an ordinary one, and no other program knows of any of this. A picture Rhea draws is dimmed
as its last step (`throughGlass`), and what XPU2's pictures teach has that taken out first (`lightOf`, `ObjectStore::add`): the store holds the
light that is there, whatever it is looked at through.

**What haze, dust and filters spread** is laid over the picture (`LensGlow`, lens_glow.h): 63.

**Three traps.** A near plane inside the lens (1 mm from the film, in the user's scene) lies behind the pupil: a ray that begins there begins at
less than nothing, which the card takes for no ray at all, and the picture was black but for the lamp. A ray that meets no haze and no dust is
the *first* of the lens's random numbers at nought, not at one: with any haze set, the ray that was to measure the lens was scattered. And the
light's table takes the same places of the iris for every place of the picture, or what a mean over a few hundred rays is off by shows as rings.

**What a drag does not show.** What is out of focus is sharp until the mouse is let go, as with any camera, and colours do not part toward the
corners. That is XPU2's, from the first pass after.

**Measured** (the user's coffee maker through its lens, haze 10, dust 3, a hood of 50 mm). In Modo's window, 800 x 1000, the lamp pulled: 1.4
pictures a second when XPU2 drew it alone, 14 now, a step in 53 to 55 ms; outside Modo, 661 x 826, 38 ms, and the camera 32. The last step beside
the finished picture, the lens clean: .98 of its light, the orange .470 and .470, the lamp itself 334 and 334.

## 63. A hazy lens in realtime: its glow worked out from the picture (2026-12-30)

Haze, dust and a filter on a \*dwVintageCamera's lens turn part of the light aside: haze at 10 and dust at 3, the user's own, three rays in ten.
Ray by ray that is a grain that hardly ends where a lamp is in the picture. One ray in several hundred meets the lamp, 240 times as bright as
white in the user's coffee maker: white specks at rest for as long as anybody looks, where a finished, denoised render has a halo and lifted
blacks. Rhea's drags, whose light has no grain, could show all of it at once, but it was gone when the mouse was let go. The user: "yes do the
smooth glow in RT".

**Clean rays** (`lenstrace::Table::clear`, `Plan::clearLens`). A realtime plan's rays go through the same glass with nothing on it: no haze, no
dust, no diffusion, no light back and forth between a filter and the lens. Both lanes trace the block they are given, so that no program on the
card is another one. What Rhea learns and draws has the clean lens's falloff alone (62), and its pictures, XPU2's and those between the two are
of one kind. `XPU2_SESSION_RT_GLOW=0`: ray by ray, as a render.

**The glow** (`LensGlow`, lens_glow.h) comes over each picture as it is handed over (`FadingShared::spreads`), the last thing but a film: in the
window, its display bytes, a denoised picture and a frame's file. Where the light goes is measured from the lens itself, once (`LensView`): 1,536
rays a colour for each thing that turns them (the particles on the lens, each filter's, a filter's glass that sends them back), each against the
same ray left alone, into 24 rings by how far they land. A ray belongs to the first thing that turns it, and takes what comes after as any ray
does: with a strong filter behind the haze one in eleven is turned twice. The hood and the filters' rings are kept apart: they stop what comes
from a place in the corner, but nothing the glass turns there from the middle. It goes far, so a coarse picture tells it: 32 cells along the
longer side, each one's light sent to all the others and laid over the picture smoothly.

**Against the lens's own rays:** a lamp in the dark, 40,000 rays a place, 25 places, five lenses: 7.5 per cent apart on average, much of it the
rays' own noise; an evenly lit picture: half a per cent. Beside a finished render of the user's coffee maker (100 samples a pixel, its lamp next
to the machine) RT at rest has 1.00 of the light of the whole picture, .97 to 1.02 at nine places of ten, and 1.16 right beside the lamp, where
the cells are coarse; a drag's last step has .98 of it.

**MoonLightIPR's realtime** has it from the same two headers: the kit marks its scenes (`SCENE_GLOW`), its session gives the renderer the clean
block and lays the glow over the picture it reads back, after its denoiser and before a film. 64 samples against 4,096 ray by ray: 1.01 of the
light, blocks of 60 pixels 4.6 per cent apart on average.

**What it does not have.** What lies beside the picture is taken for what its edge has, without its lamps: a lamp just out of the frame veils a
finished render and not RT. And it goes the same way from everywhere, measured from the picture's middle.

**Tried first:** a drag's glow without its lamps, so that nothing would jump at the release, no cell counting for more than eight times the
average one. It is not needed any more.


## 64. The first picture of a drag (2026-12-30)

The user: "investigate the 'two things are still slow: the first picture takes about 0.3 seconds after you start to drag, and the Cobra is heavy
at that size'". The steps of a drag had become quick (61); its first one waited for what stood before it. Eight drags of the coffee maker's lamp
through its lens, each begun at another moment of the frame at rest, outside Modo: the first picture after 100 to 434 ms, 266 in the middle, the
ones after it 40 ms. In Modo's window, three drags one after another: 258, 298 and 736 ms from the first move of the mouse. Where it went, one
thing behind another:

**What the card had in hand.** The frame at rest goes out in full launches (53), one sample a thread at the most: 73,000 to 120,000 samples, 0.07
to 0.56 s through the lens, by how much of them is glass. A stop has long cut them short (`GpuLane::cutShort`: the launch's claim counter pushed
past its items), but with a sample a thread there is nothing left to claim, and the launch ran to its end. Now a path looks at that counter too,
where its material is shaded, or a shadow ray of its passes glass (`async_material.cu`, `cutShort`): past every item it is set aside there, as one whose texture is not on the card
yet, which reaches no film and which nobody runs again (`cut_`). The material's program is a module of its own (INDEXER.md): that look costs
nothing that could be measured, and three seconds of compiling, once; in the path tracer it would have been a quarter of an hour. XPU2's own
realtime frames are cut the same way (`RenderOptions::cutOnCancel`).

**What it was given meanwhile.** A press in the picture holds the frame at rest (`Session.hold_work`), but the kit's next look at the scene, 30 to
60 ms on and with nothing told yet, ended the hold, and the piece begun then was in the way of the first move. The hold stands now from the
press, in Modo's own viewports too, until something is sent or the mouse is let go, two seconds at most (`Renderer.pressed`, `let_go`).

**The scene written whole.** The first step was written and compared with the text the session holds, to learn from it what the drag moves
(`scene_moves.learn`): 50 to 100 ms of Modo's thread for a coffee maker, 0.4 s for a car. It is told from the two scenes now
(`scene_moves.supposed`): each light and object that stands elsewhere, found in that text where it stood, to the letter. Not where something is
named after it, as a light's filters are, or goes by a sun's direction: those are written whole as before. What a drag moved is known to the
next one (`Known`), and the release, written whole, is looked over for anything that went with it.

**What was put away first.** A stopped frame's picture was copied twice with all its outputs, 50 MB each at 800 x 1000 and 130 at 1920 x 1080, for
the frame that goes on from it or fades in over it; the first step of a drag does neither, and skips them (`ModoSceneCommand::step` says that one
waits). Others have them on every thread. The learning from the last picture looks up while it reads what each pixel is made of
(`lightMatterOf`; 0.2 s once a view). And the 8 MB table a drag's pictures are drawn through is read before one begins, 34 ms.

**The learning, and what it learned on its way to the card.** Of what was slow only now and then: at the end of a long rest three drags in four
waited 0.3 to 0.5 s, once 0.98. The learning's last part, the cells made ready to be looked up (`ObjectStore::publish`), took 0.2 s at a
million cells and never looked up from it: it does now, cells it has not come to being made with the next picture's (`toShow`), and its first
half, one thread's walk over all of them, is every thread's. And the store went to the card with every picture learned from: each teaches a
little everywhere, so that was all of it, 288 MB once a second, behind the launch that ran, the frame's feeder waiting 0.1 to 0.4 s; stopped by
a drag it began again from nothing. It goes once it has learned a quarter more, a room of 16 MB at a time between launches, through
page-locked memory filled on several threads (8 GB a second where it was 4), and what has gone stays (`rheaStoreSync`, `rheaStoreAhead`). A drag's
first step goes by what the card has, where that is half of what is learned or more (`rheaCardMost`), and the rest follows behind its picture.
Also in the middle of a sending: a cell not come to yet is there as it was the time before. The two slowest of seven starts, 305 and 436 ms,
were the rest of one waited for, 193 and 240 MB. Only a store sent anew, as after it has grown, has to be there whole.

**After:** outside Modo, four drags of the lamp: 244 ms the first of a session, 130 of them the light set apart on the card for the first time
(60), then 77, 79 and 69, the last after nine seconds at rest; the steps after them 41. In Modo's window, with a build before the learning
looked up and the store went between launches: 199, 140 and 178 ms. The build that has all of it has not been timed there.

**The Cobra at 1920 x 1080.** 94 ms a step outside Modo, 105 in its window, and nothing in it is wasted: 440,000 pixels that the smooth cells do
not tell (outlines, detail, glints) are asked for one by one, 85 billionths of a second each whether there are 440,000 or 220,000. *Realtime
preview resolution* has the answer already: with *Fit to window* the picture has the pixels the window shows.

**Tried and not kept:** every second of those pixels asked for, as on a chequered board, each one between made of the two across from each other
that show one surface and differ least. 78 ms for 94, the light the same to a thousandth, and the edges jagged: the windscreen's frame, the
wheel's arch, the lines of the bonnet. Asking for the edges after all would have left 10 ms of the 16.

## 65. An environment's picture turned in a drag (2026-12-30)

The user: "see if you can make the environment hdri rotations also draggable instead of updating on release". An environment is a light like
another to the session: with its picture's rotation pulled in Modo (its Texture Locator's), a step is that light's `node_xform` alone. The plan
takes it in 0.3 ms (`cpu::updateLights`), the store lets go of the light it had learned, and phase one draws the step by rays of its own (59),
what is mirrored from the picture as it stands. All that kept it from being seen was the kit, which held such a step back for the release, and
one thing here.

**What a step waited for.** 251 ms round the AC Cobra at 1080 x 608, and 200 of them were the environment blurred anew for rough surfaces
(50: `RoughSky`, 256 x 128 texels gathered for each of six roughnesses, and the sun in it looked for). Lights that are turned are the same
lights. Where all of the environment's are as they were but for one turn that they share (`turnedAlone`), what was made of them is turned
(`turnBy`, 4 ms), each time from what was made, so that nothing is blurred twice. Read between its texels once more, such a map is
off by 3 % of its light at the most, texel by texel, against one made anew, 1.4 % as a whole, and the sun is where it is
(tests/test_rhea_shadows.py).

**After:** 51 ms a step at that size, the pictures off by .0008 from those with the environment blurred anew, their light within .07 %. In
Modo's window at 1920 x 1080, beside a compile, 7.4 pictures a second where it was 3.3: about what a drag of the camera shows there (61).

**In the kit** (`incremental.environments_turned`, `environments.placement`): a plain picture, and one in layers that turn as one with it. Not a
gradient or a sky among them, which stand upright, layers placed apart, or another projection than the spherical one: those are baked anew for
each turn and wait for the release, as before.

**The light learned is let go of at each step**, as it was at the release. Of a lamp, the light that stands is kept but for what the lamp
gave (60); an environment gives nearly all there is, and from everywhere.

## 66. A Render Boolean pulled (2026-12-30)

The user: "next we need to improve latency for render booleans, we can either ignore compute during a drag of a render boolean object and update
on release, or have the geometry update in realtime if possible". A drag of one waited for the mouse to be let go, and then the new cut was seen
4.3 to 4.9 s later (a tester's connector: 30 parts, 683,000 triangles, 14 of the parts cut; 1920 x 1598, in Modo's window). Of these the kit had
0.4 to 1.2, the card's scene made anew 0.4, and the rest, some 3 s, was Rhea learning all its light again.

**What a cutter changes.** The holes are cut ray by ray, so that a cutter that moves costs nothing there. What is made again is what shows inside
it, the cut faces, a few hundred triangles for each part. Everything else stands where it stood. So the edit is told for what it is
(`Scene::onlyCutsDirty`, xpu2/interactive/INDEXER.md 25), and

- *the light the store has learned stays* (`Realtime::cutsEdited`). It is the light of places, and nearly all of them are as they were. What a
  cut uncovers has none yet and is lit by rays (59). Through the drag what was told of the surfaces stays too; with the release all of it counts
  for less beside what XPU2 finds from then on (`ObjectStore::forget`), for a cut lets light in where there was none;
- *the card takes the cut alone* (`GpuLane::updateCuts`): the new triangles, the trees over all the meshes, the cutters. 3 to 12 ms where the
  scene made anew took 410.

**What a step then waited for.** 384 ms outside Modo, and 227 of them were some 800,000 points lit on the card, though the light of nearly all of
them was known. They read their materials: each surface of that model has 55 to 100 procedural maps, and a launch lasts as long as its slowest
threads. (Without the cutters' own test at each hit those points took a third less, without the edges' rounding the same.) Few of them show
anything else than a step before. So the card's answers are kept from step to step while the camera stands still (`ObjectWarp::Answers`): the
card is asked first what each place shows and no more (`rheaMet`, no material read, 7 ms for all of them with their way there and back), and a
place that shows the same surface, as deep and facing the same way, keeps its answer. Two kinds are asked for again all the same: those seen
chiefly in a mirror or through a pane, at every step; and one in four of those whose light is an estimate, by turns, the new one going half into
the old.

The picture's memory was given back and asked for anew at every step as well, 90 MB, 24 ms with its going; it stays now, as a lamp's does (61).

**After:** in Modo's window, the same model and picture, the light warm: a cutter pulled shows 4 pictures a second, a step 177 ms; a large part
pulled through the cutters 2, a step 261 ms (the first step of such a drag has the scene read once and takes 1.5 s). The last step's picture is
there when the mouse is let go of, and XPU2's own comes 2.3 s after.

**Tried:** one in eight of all places again at each step, those in mirrors as well. Two estimates side by side were seen as dots along the edges
of what had changed, and so was a chrome rod's reflection where it moved, a row of teeth.

**In the kit** (`cut_steps`, `render_booleans.followed`): a step is the cutters' places and the cut faces alone, as a light's is its place. The
cut faces are worked out together by the running `sdf_bake.exe`, side by side on all threads, in 14 to 24 ms where one after another took 114 to
220. One mesh more would have the scene loaded anew, so that places are kept ready, empty and seen by nothing, for the 64 parts nearest to each
cutter. A part pulled through a cutter goes the same way, and costs more a step the larger it is in the picture: all that it shows is another
surface than a step before. A cutter whose surface is a mesh still waits for the release: its cut faces are kept by a field baked for each place.

The release is sent once. The reading that checks it had each cut face with two settings that a step's had not (every mesh is given them as it is
read), took the scene for another and had it drawn a second time, 0.4 s after the first.

## 67. The picture that moves with the camera (2026-12-31, taken out the same day)

Between two pictures of a camera drag the preview moved the last one on itself, by how deep each pixel of it lies: 29 different views of the AC Cobra a
second where Rhea draws 10. The user dragged it: smooth, but in a fast drag "you lose some of the object for milliseconds, and it is not
comfortable". The code, what it took of the kit and of both renderers, and what was measured are in experiments/moved-picture.

## 68. Something new in the scene, or gone from it (2026-12-31)

The user: "let's also mitigate lags when a scene item is added in RT, such as lights and other meshes". A light made in Modo was seen in Rhea's
picture 5.7 s later (the AC Cobra, 1920 x 1080, in Modo's window), a copy of its largest mesh after 7.9. The kit read the scene whole, XPU2
loaded it whole, and Rhea learned all its light again.

**What XPU2 is told.** What is new, what is changed and what is gone, object by object (the kit's `scene_objects.py`, xpu2/interactive/INDEXER.md
27), so that each part of it goes on with what it has: the plan with its meshes, materials and lights, the processor with each mesh's own tree
(`CpuScene::Others`), the card with its meshes and textures (`GpuLane::updateObjects`, 3 to 6 ms, 26 with a mesh of 120,000 triangles to be
made).

**What Rhea keeps.** `Scene::findObjects` holds the meshes of the two plans against each other: one that has the same geometry in the same place
stands.

- *Meshes, instances and materials came or went, the lamps are what they were* (`Realtime::objectsEdited`): the store's light stays. Its cells go
  by each object's number among the plan's meshes, which one mesh more shifts, so they are numbered anew (`ObjectStore::renumber`); what is gone,
  or stands elsewhere, takes its cells along, and an object in another material the colours it was seen in. What is new has none and is lit by
  rays (59). All of it counts for less beside what XPU2 finds from then on, as after a Render Boolean's cut (66): a new object throws a shadow
  and sends light back.
- *Lamps alone came or went* (`Realtime::lampsChanged`): a lamp that is new is told as one that was dark, one that is gone as one that is dark
  now, by the rays that tell of a lamp that is dragged (60). Each is known by its name, for its number may be another one's now. One that is gone
  lit what every light lights, or the light is learned anew: which objects it lit by a link cannot be asked any more.
- *Both at once*: learned anew.

**The card first.** The picture is drawn on the card, with what is new on it, where the processor drew it before, and in one go, as an edit's is:
0.2 s to the finished one. In rings from the middle out, as a view is drawn at rest, it was soft round the edges for a tenth of a second. Where
realtime goes on from a render the card is first too: at 3840 x 2160 the processor was 6 s about that picture, and the card's scene, made in half
a second, waited for it.

**After**, in Modo's window, the AC Cobra at 1920 x 1080, seconds from the command to the first picture with it:

| | Before | Now |
|---|---|---|
| A light | 5.7 | 1.1 |
| A cube | 5.7 | 1.0 |
| A copy of the largest mesh, 120,000 triangles | 7.7 | 3.3 |
| An instance of it | 6.6 | 1.9 |
| A material of its own for the cube | 8.1 | 2.7 |
| A MoonRay RectLight | 5.9 | 1.2 |
| The cube hidden | 5.7 | 1.1 |
| The light deleted | 5.7 | 0.7 |
| The instance deleted | 5.6 | 0.8 |
| The copy deleted | 5.5 | 1.0 |

A second and more of a copy's time is Modo's own: it draws its own views of the new mesh first, and the preview's window waits with them.

**A trap.** The card has a list of which volume each mesh bounds, one place a mesh. Left at its old length with a mesh added, a path read past
its end, took what it found for a volume and the card gave up (CUDA error 700). `GpuLane::sendMeshLists` has every such list; a new one belongs
there.

`XPU2_SESSION_RHEA_KEEP_OBJECTS=0`: the light learned anew. `XPU2_SESSION_OBJECTS_ALONE=0`: the card's scene made whole.

## 69. The processor and the card at work together (2026-12-31)

The user's tally of what stands between a drag and 60 pictures a second had one row for Rhea: 440,000 detail pixels of the AC Cobra at 1920 x
1080, each with its light worked out on the card (52). A step there was two launches with the processor's work around them, one behind the other.
After the second launch 56 MB of answers came down (5 ms), were made into pixels (8 ms), the outlines were smoothed (7) and the picture copied
and handed over (6), all while the card had nothing to do; and for 25 of the launch's 38 ms the processor waited.

**Now the answers come while the launch runs.** The card writes them one after another as they are done, with the number of the point beside each
(`Launch::which`), and counts how many of each block of 8,192 are written. A stream of its own looks at the counts and fetches the blocks that
are whole; whichever thread waits for one does the fetching, one at a time (landing.h, tried in tests/test_rhea_landing.py with a card made up).
The first 90,000 are there when the processor has done the smooth part of the picture, and the last pixel is laid 1.4 ms after the launch.

**Three things had to be found out for that.**

- *Nothing may stand behind the launch in its own stream.* The two counters and the readback of texture tiles that a launch ends with were copied
  right behind it. Under Windows' driver one copy that waits there for a launch holds up every other copy, whatever its stream: with 64 bytes
  behind a kernel of 65 ms not one small copy of another stream came before its end, and without them 2,129. An event is all that may stand
  there; the rest is asked for once it is over. (`CUDA_DEVICE_MAX_CONNECTIONS` changes nothing.)
- *Each answer in its point's place is of no use.* Nearly every block then holds a point that takes ten rays through three textured materials,
  and the first was whole 31 ms into the launch.
- *The counts go on from launch to launch* (`RheaLight::blocksWere`). Set to nought at each, they would have to be waited for in the launch's own
  stream before the other could look at them. After a launch that failed they do begin anew (2027-01-01): what it has counted since is not known, and
  they would stand as the next one's are to once it is done, whose answers were then taken for there before the first of them was. A test found it on a
  busy machine, its card slow to begin.

**The picture is painted while it is drawn.** Each pixel goes through the kit's view transform as soon as its colour stands
(`ObjectWarp::paint`), an outline's again once it is smoothed. All of them after everything else was 7 ms at that size, at a time when the card
had nothing to do. (A lens that spreads light needs the whole picture first: there it stays the last thing, 63.) And the drawing is no longer
laid out by fours for whoever might read it later, 33 MB more: that is done when somebody does (`Realtime::layDepths`, `coloursDue`), which is at
the release.

**After**, in Modo's window, milliseconds of a step of the car's camera drag at 1920 x 1080:

| | Before | Now |
|---|---|---|
| The grid's light | 15.0 | 14.0 |
| Its smoothing, and which pixels need more | 12.0 | 11.6 |
| The details' light | 56.6 | 48.2 |
| The details laid | 8.5 | 0 |
| The outlines | 7.9 | 8.2 |
| The last copy | 3.2 | 0.2 |
| Handed over | 10.6 | 3.3 |
| All of it | 121.2 | 91.0 |

**The next drag starts without a pause.** A drag that began while XPU2 was still refining the view had its first picture, and then nothing for
0.6 s: the session learned light from the film of the frame it had just stopped (`rheaHarvest`), and the steps that had come meanwhile waited.
That film stays on the card for as long as no frame begins, and none does during a drag. So it is learned from once the hand has rested for 0.12
s, or at the release, there beside the refining, on threads of its own (`BesideWork`: a pool does one job at a time, and learned by the pictures'
own threads it held them up by 1.5 s). It gives way to a command all through. Of a view the store knows well it is not learned at all: one sample
more tells nothing there. In a corner of Sponza seen for the first time, for three seconds, it left a tenth less noise in the next drag's
pictures. What a drag's own bursts saw (`rheaLearnDrag`) is learned at the next step as before, now on all threads.

Three drags one after another in the car's scene, 3 s between them, new pictures a second:

| | First | Second | Third |
|---|---|---|---|
| Before | 6.9 | 6.8 | 7.1 |
| Now | 8.4 | 10.5 | 10.5 |

The first is slower for a reason of Modo's: after a scene is opened its own view builds the meshes as it draws them, 5 to 9 cores for a tenth of
a second at a time, for some three seconds of camera moves. Measure the second.

**How to measure it.** The probe took photographs of the preview's window during the drag, to say how bright it was, and each held the card up
for 40 ms: three of the seven slowest steps were its own. `MOONRAY_PROBE_GRABS=0 MOONRAY_PROBE_DRAGS=3` for a drag that is timed.

**Proven**: every answer fetched a second time after the launch and held against what had come during it, 12 million of them in the car, the
coffee maker and Sponza: none was another, none came twice.

**Tried and dropped.**

- A step's picture drawn at half its size each way and enlarged by OptiX's model for that, as MoonLightIPR does: 72 ms for the 93, and the far
  edge of a fender became a twisted rope, the reflections on a door speckles. MoonLightIPR hands that model a picture with a ray at another place
  in each pixel and what it hits; Rhea's has one straight through every pixel's middle, and its steps are taken for the picture's own.
- The card's answers written straight into the computer's memory, which needs no copy at all and is documented: each small write goes over the
  bus by itself. The launch took 80 ms for 38, the outlines' 70 for 0.7.
- More than one launch for the details, so that the first ones' answers come early: a thread is with a point for 5 ms, and each launch ends with
  the card half empty for as long.

`XPU2_SESSION_RHEA_LANDING=0`: the answers after the launch, each in its point's place. `XPU2_SESSION_RHEA_COLOURS_LATER=0`: the picture laid out
at each step. `XPU2_SESSION_RHEA_PAINT=0`: painted once it is whole. `XPU2_SESSION_RHEA_HARVEST_LATER=0`: the stopped frame's film learned from
at a drag's first step.

## 70. A drag that leaves Modo its turns (2026-12-31)

The user: "let's also try to decouple the viewport drag from the preview window, it stutters while the preview in updating in realtime", and of a
joint pulled: "if we can get this as immediate feedback instead of a fade in". Modo draws its own view on one thread, by OpenGL, on the same
graphics card. Four things of ours stood in its way, and it in ours.

**The card's turns.** Windows gives a card to one program's work at a time, and under this driver a launch of ours runs to its end before Modo's
view gets any (hardware scheduling is off by default on Windows 10, and the priority of a process changes nothing). XPU2's launches at rest take
up to 0.18 s. So *a press frees the card at once* (`GpuLane::leaveOff`). The refining is stopped in the middle of its launch: the counter its
threads take their work from is set past the end, and each path is cut at its next surface. Nothing is lost by it: the samples begun are put by
as those are that wait for the processor, and taken up again (`Rest`, `goOn`) should the mouse be let go with nothing moved. The kit says that the
mouse is down for as long as it is.

*Tried and taken out: Rhea's light in pieces.* The launch of the details' light takes 38 ms at 1920 x 1080, and Modo's view needs two or three
turns of the card for a picture. So each thread of it was to leave off after 6 ms, and the next launch to go on with what it had in hand. This was
built that evening and thought to be at work, and was not: the clock it went by was asked for only in a scene with a heat map. With that put
right, the light went in four pieces and took 48 ms for 41, Rhea showed 50 to 54 pictures in four seconds for 51 to 61, and Modo's own view 145
to 172 for 149 to 174. So it goes whole. What made Modo's view smoother is the rest of this section.

**Modo's turns.** Windows hands a program its timers and its painting last, after every message of the mouse. Where Modo takes 50 ms for each
move (it bends a dragon anew), the next move waits by then, and neither the kit's looks at the drag nor its pictures ever had a turn: seven looks
in 2.5 s of the user's own drag. Between two such moves the kit takes a turn now, for what was posted to its own objects (`drag_turns.py`; until
2027-01-01 it was Qt's turn for all but the mouse and the keyboard, which took the mouse's moves off Windows' queue all the same: section 76).

**The pictures' way to the screen.** A finished picture was announced to Modo's thread, copied by it and painted by it, up to 35 ms after it was
made. It goes to a window of its own now (`native-modo/live_window.cpp`): the renderer writes it into memory that a thread of the plug-in's reads
(`modo_live_picture.h`, three slots, the newest wins), and that thread draws it with a graphics device of its own and hands it to Windows'
compositor. Modo's thread is only told that there was one. The window lies over the preview's for as long as the mouse is held, right above the
window it covers a part of, and the mouse goes through it (it is a part of that window itself since January 1: section 76). What the preview
paints over its picture, the handles, an outline, the render's
numbers, is laid over as a picture that changes only as they do. Let go, the preview goes on from the last picture. Where the picture is not
looked at as it came (two compared, one channel, a gamma), and where there is no Direct3D 11 device, the preview paints as before.
`MOONRAY_MODO_LIVE_WINDOW=0`: always.

**Something new in the scene** has the same wait at rest. Modo draws a mesh of 120,000 triangles that was copied in its own views first, two
seconds of its thread, and the renderer had its picture long before. So the kit looks at what is new before Modo draws it (`panel._look_added`),
waits up to 0.6 s for its text so that it is sent before that too, and puts the window up *beside* the usual way (`wanted` 2): the renderer hands
its picture to the preview as ever, and draws it into the window as well (`FadingShared::showBeside`; MoonLightIPR `drawnInto`). It goes with the
first picture that reaches the preview.

**When the drag is looked at.** Every 30 ms, whatever the renderer was at: a step set out from where the mouse had been 15 ms before on average,
and two looks in three went for nothing where a step takes 90, 4 ms of Modo's thread each. The kit looks once for each picture now, as late as it
can, so that the step is there as the renderer turns to it (`drag_pace.py`). For that each renderer says when it took a step up, by the clock
that all of Windows' programs have (`@@MODO_SESSION TAKEN`), how long it took it, and how long it had waited for it (`STEP`): the kit hears of
all this 10 to 40 ms late, once Modo's thread comes to it, and timed by when it heard, MoonLightIPR fell from 28 pictures of the AC Cobra a
second to 23, each step a little too late. A shorter step than those before it is believed at once, a longer one by halves: the first of a drag
takes twice as long as the others, and a look that comes too soon costs nothing. `tests/test_drag_pace.py` has a hand, a renderer and a kit that
is hard of hearing, by a clock of their own. (Since January 1 each look asks for what the renderer has said: section 77.)

In Modo's window, an RTX 3090 and a processor of 2013:

| | Before | Now |
|---|---|---|
| A joint of a dragon turned for 4 s (two meshes, a million vertices): new pictures | none before the release | 38 |
| Modo's own view of it meanwhile, pictures a second | 23 to 27 | 23 to 24 |
| The AC Cobra's camera, Modo's own view beside Rhea, pictures a second | 25 to 28 | 33 to 37 |
| The same, Rhea's pictures a second | 10.5 | 11 |
| The same, MoonLightIPR's | 20 | 35 |
| A mesh of 120,000 triangles copied: its picture after | 4.0 s | 2.0 s |
| From a finished picture to the screen | up to 35 ms, on Modo's thread | none of its thread |

`MOONRAY_MODO_LIVE_WINDOW=0`: as before, to compare.

## 71. A view drawn on the graphics card, whole (2026-12-31)

The user: "lets move grid outlines and handoff to the graphics card". A step of a drag was two launches of the light on the card (52) with the
processor's work before, between and after them. On the AC Cobra at 1920 x 1080 that was 52 ms of the card's and 32 of the processor's, and while
the one was at it the other had nothing to do: the grid's points made into nodes, their broad light smoothed, the cells told apart, the outlines
found and smoothed, the picture painted and copied.

All of it is done where the light's answers lie now (`xpu2/interactive/async_step.cu`, twenty-seven plain CUDA kernels; `step_card.h` launches
them; `ObjectWarp::cardStep` hands the view over). The answers of a step, 64 MB, never cross the bus: one picture ready to draw does, 8 MB. In
their order:

| On the card | In the processor's way |
|---|---|
| the grid's points asked for, once a size of picture; the light's launch | `shadeTogether` |
| nodes of the answers; their broad light smoothed in four passes; what the store has seen eased into what it has not; the estimated light of the few between, a launch of their own | `takeLit`, `WideLight`, `hybridFadeGrid`, `guessTogether` |
| each node's colour, which cells are one smooth surface, and where an outline may be | `lightColour`, `smoothBare`, `edgesAbout` |
| the details' points; the light's second launch | `ringTogether` |
| the smooth cells' pixels, the details' own, lamps before them and a lens over all | `ringTogether`, `LampsSeen::over`, `throughGlass` |
| the outlines found, their rays (a launch of hits alone), each ray's colour from the pixel about it that shows the same | `coverEdges` |
| the display's table | `DisplayTable::row` |

**What the processor still does**, most of it while the card is at the light:
- *the details' list in the order of their materials* (`sortDetails`, 0.3 ms), from the cells the card found;
- *the environment behind the picture*. Where a cell sees it at a corner, its pixels' colours are looked up as before (`ObjectStore::beyond`,
  `SkyPlaces`) and sent. A pixel that sees it through a gap with none of its cell's corners there is asked for by itself;
- *the few rays of outlines whose surface no pixel about them shows* (fifty to seventy a step of the Cobra). A launch lasts as long as its
  longest point's rays one after another, 6 ms for those fifty; twelve threads with nothing else to do have them in under 1.

**A Render Boolean's drag** has its answers kept from step to step (66), and has them on the card now: a place asks by rays alone what it shows,
and one that shows what it did is left as it lies. Nothing of it goes over the bus either.

**Brought home only when asked for.** What the processor reads of a picture (its colours, how far each is trusted, its depths) is fetched once
somebody does (`Realtime::home`): XPU2's frame after the release, which folds it in; a picture that is not shown through the display's table.
Through a lens that spreads light (63) the picture comes home at each step, for its glow is worked out from the whole of it there.

**Its memory**, a quarter of a gigabyte at 1920 x 1080, is asked for as the mouse goes down (`StepCard::warm`): at the drag's first step it took
0.2 s. A card that has none left gives back what this had of it and is not asked again (`fits`), for the textures have more use for it; the
processor draws from there on.

**Left to the processor whole:** a scene with a material that the card does not read (told once, in words), a part of the light looked at alone,
any look but the live materials.

**Proven** with both ways drawing the same views one after the other (`XPU2_SESSION_RHEA_PICTURE_CHECK=1`, or a folder to have both pictures in):
the Cobra's drag at 1920 x 1080 is 0.03 to 0.05 of 255 apart on average, one pixel in a thousand by more than 4, all of these behind the
windscreen, where the light is an estimate by rays that are others at each drawing. `tests/test_rhea_step_card.py` has the kernels run on the
processor, CUDA's own words taken away, against `wide_light.h`, `display_lut.h` and a picture with sixty-four places a pixel.

One step of the Cobra's camera, both ways on one build one after the other (an RTX 3090 and a processor of 2013, outside Modo), in ms:

| | The processor | The card |
|---|---|---|
| the grid's light | 16.0 | 10.9 |
| its nodes, the broad light smoothed and eased in, the cells told apart | 12.8 | 1.7 |
| the details' light | 45.6 | 39.2 |
| the smooth cells' pixels and the details' own | beside it | 1.4 |
| outlines | 7.9 | 2.1 |
| painted, handed over | 0.8 | 1.5 |
| in all, with what goes before and after | 84.4 | 58.6 |

A cutter pulled through a model of 30 parts at 1920 x 1598, its answers kept: 250 and 187. In Modo's window: 57 to 62 pictures of the Cobra in a
drag of four seconds, 50 in the first one after opening (about 44 and 36 before), with Modo drawing its own view 37 to 44 times a second beside
it (33 to 37); the cutter 4 to 6 pictures a second (4); a joint of the dragon 38 to 40 in four seconds, as before, for its time goes into the
pose and its tree.

Tried and left out: the points that took longest a step ago begun first, so that none is left alone on the card at the end. 42.5 ms for the
details' light, 40.8 without.

`XPU2_SESSION_RHEA_PICTURE_CARD=0`: by the processor, as before, and so it is where the kernels' file is missing or the driver refuses it.
Nothing of this is a shader: OptiX compiles no more than it did, and the driver makes these kernels in 0.45 s, the first time.

## 72. Parts of the picture refined alone (2026-12-31)

The user: "drawing a region mid-RT doesn't need RT to be stopped and restarted but should keep what was rendered and thus refines the region from
what was drawn". The Region tool took realtime off: a region went into the scene as its `sub_viewport`, so that one drawn was an edit, and the
picture there was went with it.

A region is no edit now. The kit writes it beside the scene (`region.txt`) and says so by a command of its own, `region`, which has nothing of
the scene in it (`persistent.Session.region`); XPU2 says that it takes one as it starts (`@@MODO_XPU2 TAKES … region`). It stops the frame under
way where it stands, in 20 to 50 ms, and begins another of the region's pixels alone.

**What such a frame is** (`RenderOptions::only`, `goesOn`; async_render.h). Its tiles are the region's, a bit a pixel, and no other tile ever
takes a sample. It goes on from the film as the last frame left it, the card's in its place and the processor's handed on: each pixel from the
samples it has, the next one the next of its sequence. There is no seed to take: the tiles are judged by the film from the first pass on, as any
generation judges them. A pixel has no more samples in the end than the picture may have (the user, of MoonLightIPR's: it "went over the 256
pixel sample limit when region view was turned on"): the realtime cap, 30 unless chosen otherwise, where the picture as a whole stops at a few.
The noise it stops at is a quarter of the picture's, for what is looked at closely is to be clean.

**What is seen** is the region, as where one is rendered by itself: the preview window leaves out what lies about it (`viewer.set_region`; the
user: "it should filter out what is outside of that region"), which waits as it was until the region is taken away. Realtime stays on throughout,
with MoonRay's own as well, which begins the region anew.

**What is in the picture** (`Realtime::partsOver`). What was there stays, and a pixel goes over to XPU2's samples as new ones come: n of them
against the four that Rhea's picture counts for. Where the picture on screen is a finished one of XPU2's own, it counts for as many samples as it
has; that comes to the same as going on from its film. The film is not there any more then, for Rhea uses the card at rest to learn of other
views (53), which begins another film. With a region set it does not. The store learns from the samples that are new.

**In a new view** (a camera let go, an edit) Rhea draws all of it, as ever, and XPU2 then refines the region alone. Where XPU2 draws by itself,
it has one sample of the whole view first. **The region taken away**, the whole picture goes on, or stays as it is where it was done.

MoonLightIPR has the same from its squares of eight pixels (moonlightipr/README.md).

**Proven** on the Cobra at 1280 x 720, a region of 7 % drawn into the finished picture: the next picture 0.27 s after it, the region cleaner from
picture to picture, and around it not one number another.

## 73. Only what changed (2026-12-31)

The user: "we need to also have Rhea update smarter. Instead of a radial update from center, it should update only those regions that are
actually dirty. so a full camera drag would have the whole frame updated, but a deformation/joint change shouldn't do this". A thing pulled or a
joint turned let go of all the light the store had learned, so that the whole picture was Rhea's estimate at each step, and XPU2's to refine from
the middle out once the mouse was up, for a wing that lies in a tenth of it.

**The picture stands, and the light does.** With the camera where it is, what was on the screen stays there, and the store keeps what it knows.
Three things are to be found out at each step: what the thing that is pulled changes of the light of a place, where the picture is another for
it, and which points need not be looked at at all.

**What it changes of the light** (`rhea_light_core.h` spotMoved, farMoved, movedLight). The card has the scene as it was when the drag began
beside the one that is (`GpuLane::keepBefore`; nothing is copied, a step makes trees and tables of its own and the old ones are held). Round what
moved lie boxes, where it is and where it was, up to eight of each: of a few things several each, one round each part of them as they lie along
their longest side (`partsOf`; round a wiper that lies aslant one box is nearly all air), of many that lie together one (`movedSince`), of a mesh
that bends four round the runs of its triangles that lie otherwise (`stepBent`, on the card, which alone knows where they lie). A place that has
light from the store asks for no more than what is another:

- Of its lamps only those that one of the boxes may stand before, or did (`mayStandBefore`). Each of their rays is asked for only where it comes
  by a box, in the scene whose box that is, and in the other where it found something in its way. What is told is the difference.
- The light from about it goes by rays to the boxes themselves, each box by how much of that light it may take, each ray by how likely it was:
  what such a ray meets in one scene less what it meets in the other (`comesAlong`). Where all of them together could change less than a part in
  a hundred, which nobody sees, nothing is asked, so that most of a picture sends no ray at all beside the view's own. How much that could be is
  told by each box's faces as they are seen from the place (`shownOf`): by the ball round a box a third of the Cobra's picture was near a wiper,
  by the boxes a fiftieth is.

The cubes that this is told in are those of a pulled lamp's (60), with kinds of their own. What moved has no light of its own there and is lit by
rays, as anything the store does not know; a part of a mesh that bends which lies where it lay is not that (`standsHere`).

**Where the picture is another** (`stepWas`, `stepOnto`). As the drag begins Rhea draws the view once as it is, which is kept and not shown. Each
step's picture is held against that one. Each point says whether what moved has to do with it (`Touched`), in a reflection or through glass
(`Mirrors`), and whether it may stand between the place and a lamp (`Near`).

- Without the first the pixel is the screen's own. (Held against each other alone the two differed wherever a light is estimated, which is
  another at each drawing: the Cobra's seats, behind its windscreen, shimmered as a wiper was pulled.)
- With it, it is the screen's in the measure that Rhea's is less than it was, or more by as much as hers is more: a shadow keeps what XPU2 has
  drawn in the picture. A point whose own light alone is another brings what it was (`Stood`), for a pixel drawn between four nodes then may be
  looked at by itself now, and a pattern on the surface told by the two of them would be drawn twice.
- In a reflection that is clearly another it goes over into Rhea's: the picture's has the thing in it, as sharp as it was. The pixels beside such
  a one go with it, for the finished picture's outline of a thing lies over both.
- Where another place is seen (the thing itself, or what it lay before) it is Rhea's, and a pixel about that, for an outline's pixel has some of
  both. What moved says so of itself, whatever it is made of (`standsHere`): one that only glows, or is black, has no light to tell by, and left
  pieces of itself behind.

What is Rhea's in it comes in the picture's own tone (`toneOf`): as light, and of the tint, that the picture is beside hers where both show what
looks like it within 16 pixels and nothing is another, the pixels of a cell by the same ones. Where there is none of that, a thing in a place of
its own, it is lighter or darker by as much as all of that object was (`tones`, a sum an object made with the first view), by a quarter at the
most and with no say in its colours: an object's parts can be of any, and the plate a coffee jug had stood on, red for the light that comes
through it, turned orange by the tone of its rim. Her cabin is greyer than XPU2's and her mirror brighter: what the steering wheel had hidden
stood in the seat as a grey band, and the rear-view mirror turned light as a wiper came into it. And where a shadow may have been (`Near`) and
the picture about a pixel lies off that tone, it is the soft rim of one that hers has with a hard edge: hers then too (`offTone`).

A wiper's shadow is narrower than the four pixels between two nodes, and was dashes along those it fell on. With no more than `NearMost` nodes
that what moved may shade, or be seen in, every pixel of their cells is looked at; of a larger thing's shadow those where it ends, told by how
much of their light the nodes about a cell have left (`uneven`).

**Which points need not be looked at** (`Trails`). In that first view each point leaves the ways that its light came along: from the eye, from
there by its mirror, through glass and on, and what each of them came to. As long as what moved comes by none of them, could not stand before a
lamp of any place they came to, and could not change the light from about it by more than is looked at, the point shows what it did (`stays`): no
ray is sent, no material read, nothing looked up. One that was touched and is no more is looked at once again. So a step costs what the thing
touches of the picture, not the picture. 48 bytes a way, 781,000 of them for the Cobra at 1280 x 720, 37 MB; a card with no room for them does
without.

**What is estimated stands too** (`Settings::once`). Of much that is seen behind glass or in a mirror the store knows nothing, and a few rays
tell of its light (59): another number at each drawing. Held against each other, two drawings of a wall behind a glass block had patches of light
on it, and the floor before it a pale square. So what was told as the first view was drawn stays as it is, in a table of its own on the card
(`RheaPlace::once`), for as long as the thing is pulled; such a place asks for no more than one that the store knows, what is another of it, and
a point of it brings the light it had as well (`Stood`, in the store's place).

Three things that are seen in such places alone. What was told of by fewer than 24 rays, and came to less than a third of its object's own light
by the way it faces, is lit in part by that (`estimated`): where the wheel's rim turns away from the eye two or three rays had come to nothing. A
pixel there under a third as light as both beside it, of the same thing, takes their mean (`lone`): a ray that grazes an edge behind glass shows
what lies past it, and no outline's rays are sent for that. And a broad reflection goes by five ways over its lobe, the same five for each pixel
(`Point::Fan`): by the mirror's way alone, which is enough for what a mirror shows of it, the wheel's rim was all that the flaked paint of the
dashboard under it had to reflect, and took the blue out of it.

**Overlapping dielectrics** hold in Rhea's own rays as they do in the path tracer's (`overlapAt`, `dielectric_core.h`): a way keeps which media
it is inside of, two at the most, each by a mesh that wears it. Water that reaches into the wall of its glass showed the whole of itself there
while anything was pulled, and ended where it should when the mouse was up.

**Let go**, XPU2 has the tiles to do where a pixel is to be seen to be another, by more than a part in a hundred, or may be (`TouchedMaybe`: what
is narrow may lie between two nodes, where the pixels there were not looked at one by one), and the tiles beside those: a frame of parts of the
picture (72), over what is on the screen. The rest stays as it is, with the samples it has. The store keeps its light but for the cells of what
moved, and all of it counts for less beside what is found from here on, as
after a Render Boolean's edit (66): the next camera drag begins with a warm cache. The cells are taken out where they lie, only the runs of full
slots that lose one laid in again, and the rest held to less on every thread (`ObjectStore::forget`, `takeOut`): laid out anew and published
again, as it was, a store of 724,000 cells held the first picture after the release up for 0.72 s, and now for 0.018.

**A picture that was not done yet** is the rule and no exception: XPU2 takes eight seconds or ten over the Cobra at rest, and who puts things in
their places pulls again after two or three. Then there was nothing that the rest could be left as, and all of the view was refined from nothing
after all, from the middle out. Now the film of the frame that the pull stopped is kept, what the processor has of it (`Renderer::leaves`) and
the card's where it lies, for a step of Rhea's draws into tables of its own (`GpuLane::filmIs`). At rest the next frame has it (`takes`,
`filmGoesOn`), but for the tiles to do anew, whose pixels are as before a first sample: set so run by run of tiles. One frame takes those tiles
alone, and a second then goes on with all of the picture, each pixel with the next sample of its sequence, up to as many as the picture is asked
for with those it had (`withThoseBefore`). At the end of that it is the film's wherever there is a sample, and nothing of Rhea's is left in it
(`partsOver`, all). A pull that stops either of them finds the film, and the tiles still to do, where they were.

**What an edit is of** (`Scene::told`, `objects::named`). An object that was edited stays marked so until the scene is prepared whole, for the
canonical copy has yet to take it in, and by those marks it was told what an edit is. So once anything had been pulled every step of the camera
was an edit of that thing too, for which the store was put by and each place asked for its light anew (the Cobra at 1920 x 1080 in Modo's window:
a picture every 0.21 s, for 0.10), and once the camera had moved every pull of an object was a move of the camera too, and the picture did not
stand. Each change says in its own text which objects it is of, and by that it is judged. The plan is made of the base plan with every move
since, as it was.

**Through a lens with depth of field** (2027-01-01; `stepSpread`, `blurred`) the picture has some of a thing as far about it as that is out of
focus, and hers, which is sharp, has not. So as far about what moved, by the nearer of the two things seen there, the lens and its depth, the
picture is drawn anew as well. What the thing uncovers is taken over as much of a disk as it is blurred, from the picture itself where that stands
and from hers where the thing was, so that it goes over into the background beside it; the thing that is pulled stays sharp, as Rhea has all
things in a drag. The light that changes on something out of focus changes over that disk too: the edge of a shadow is as soft as what it falls
on. The tone (`toneOf`) keeps to a quarter off what all of the object has, for beside a lamp out of focus the picture has the lamp's own light in
it. A lens whose plane of focus is tilted is drawn whole. `XPU2_SESSION_RHEA_STAYS_BLURRED=0`: every such view is.

**Drawn whole as before** is a view where fog or smoke moves, one that the processor draws, and any but the beauty. (A lamp pulled: 74.)

| The AC Cobra's wiper pulled, on an RTX 3090, outside Modo | The whole view, as before | What changes |
|---|---|---|
| a step's picture, 1280 x 720 | 44 to 48 ms | 35 to 42 ms |
| a step's picture, 1920 x 1080 | 70 to 74 ms | 46 to 50 ms |
| done after the release, 1280 x 720 | 7.9 s | 3.7 s |
| of the 14,400 tiles XPU2 has to refine | all | 1,833 |

`XPU2_SESSION_RHEA_STAYS=0`: all of the picture at each step, as before; `XPU2_SESSION_RHEA_TRAILS=0`: the picture stands, and every point of the
view is looked at. `tests/test_rhea_stands.py` has a plate moved over a floor; `tests/test_rhea_step_card.py` the kernels, and a shadow that
moves over a faint pattern; `tests/test_rhea_unfinished.py` a picture that goes on; `tests/test_told_changes.py` what an edit says it is of.

## 74. The picture stands while a lamp is pulled (2027-01-01)

A lamp pulled had the view drawn whole at each step (60), in Rhea's look, and XPU2 began anew from the middle out at the release, though the lamp
may light a corner of a hall, or move by a hand's breadth under three others. Now what it does not change stays, as it does when a thing is pulled
(73), and by the same means: the view drawn once as the drag begins, each step held against that one, the store's light where it is, the estimates
that were made then kept (`Settings::once`).

**What it changes** is what 60 tells: the lamps as they are less the lamps as they were, by the same rays, and what that does to the light from
about a place. A place's light is another where that comes to more than half a part in a hundred of it (`another`, `Settings::lampSeen`); else the
point shows what it did, to the last bit.

**What need not be asked** (`lampsReach`). The most that a lamp can give a place is told by how much it shines and how far off it is, whichever
way the place faces and whatever stands between them; a wall near by gives on no more of it than that. Where the lamps that were pulled come to
less than is seen, then and now, no ray is sent. By the ways that a point's light came along (`Trails`; each leg keeps how much light falls where it
ends) such a point is not looked at at all, unless one of those ways meets a lamp that was pulled, or something that shows lamps in a broad
reflection lies at the end of one (`lampsAlong`, `lampsGlint`).

**How it is laid on the picture** (`stepOnto`, `Args::pulled`). Under a thing that moves most of the picture is as it was, and its tone could be
read where nothing is another. A lamp changes the light of everything it reaches, but the picture that stands and hers of then were lit alike: so
the tone is that of all that looked like it did near by, and hers of now, in that tone, is what the picture would be. Where the light is a little
another the picture itself stays, lighter or darker by as much; from a tenth on hers comes in, and beside such a pixel too, for the rim of a shadow
is softer in the picture than in hers, and a line of it would stay where the shadow was. The lamp itself, where it is seen, is hers to the last bit,
and so is the environment behind it. About it, and about its image in something smooth, the finished picture has a halo that hers has not: 24 pixels
about where it was and where it is are hers, in the tone of what lies beyond them.

**Let go**, XPU2 has the tiles to do that are another by a part in a hundred, as in 73, and the rest goes on from its samples. The light learned is
set apart with the lamps it was learned under, as in 60 (`stillOver`): it stands until XPU2 has been over the view again.

**Measured** (RTX 3090, outside Modo; the coffee maker at 661 x 826, off the picture that XPU2 has where the pull ends, on average).

| | each step drawn whole | the picture stands |
|---|---|---|
| its sphere light pulled 24 cm in six steps | .0232, 35 to 55 ms a step | .0173, 37 to 52 ms |
| its jug pulled through the vintage lens, five steps | .0185, 47 to 62 ms | .0081, 53 to 62 ms |
| the first step of each | 148 and 79 ms | 209 and 250 ms: the view is drawn twice |

That light lights nearly all of the view, so that it is the picture that gains here and not the time: 92 of 100 tiles are another at the release, and where
more than three in four are, XPU2 takes the picture as a whole again.

Not so: an environment, a portal, more than eight lamps at once, and a lamp pulled again before the store has learned of it where it is; those are
drawn as in 60. `XPU2_SESSION_RHEA_STAYS_LAMPS=0`: every lamp is.


## 75. The view that a pull is held against, drawn as the mouse goes down (2027-01-01)

Each picture of a pull is held against Rhea's view as it was before (73). That one was drawn with the pull's first step, before the step's own:
for the coffee maker's lamp 107 of its 209 ms, where the steps after it take 40. The hand has nothing to go by until that first picture is there.

But the hand needs a tenth of a second and more from pressing the button to moving anything, and what has to be drawn is known by then: the view
as it is. The kit tells of the press (it has since 61), and now of whether something may be pulled by it: one of Modo's transform tools is on and
something is selected, or the press is on one of the handles in the preview, and Alt, which turns the view, is not held (`panel._may_pull`; an
event beside the press's own, `session_channel.Channel.press`). The session draws that view at once (`stillAhead`), and the pull's first step
finds it there, if the scene is still the one it was drawn of (`still.ahead`). Anything else that comes lets it go. Any other click leaves the
card to Modo's own view, which a click that selects something waits for.

**At rest** there is nothing more to it. **While XPU2 refines the picture**, which is most of the time, the frame has to stop for it, as it would
for the first step. Where the button is let go and nothing was pulled, the frame goes on: its film is taken up with every sample it has, by the
way that the rest of a picture goes on once what was pulled in it is done (73). What is on the screen stays there meanwhile. It is XPU2's picture
and not the view drawn ahead, which is why that one is dropped before the frame begins again. Three such clicks in the middle of a frame of the
Cobra, and the finished picture was the one without them, to the last digit.

**Two waits that this brought to light**, both for a pull that begins as a picture has just been finished. The picture's output files were
written first, 0.6 s at 1280 x 720 and 1.2 s at 1920 x 1080, and a step that came then waited for them. They are given up for it now, as they are
for *Stop*, and written with the next picture, or again once the mouse is let go. And the session, keeping the card awake for one press, did not
listen for the next.

**A Render Boolean** gets another view ready (`cutsAhead`). Its steps take the light of every place that shows what it showed from the step
before (66), and the first had none to take it from: half of that step was the light of the whole view. So the view as it is is drawn with its
light kept. The kit tells of such a press apart from others (`_cut`): a cutter is selected, or something that one cuts.

**What else the first step paid for.** In the session, memory: with it the finished picture and the one on screen go, with all their outputs, and
were given back to Windows, 8 to 26 ms at 1280 x 720. Their memory stays for the next ones now, as the warp's did (`Realtime::picturesGone`); the
release's first picture, which had to ask for it again, comes 16 ms sooner, and each step of a pulled colour 6. In the kit, four things:

- A mesh's texture coordinates are an object of their own in the scene's text, named after it. The check whether a step moves one thing and
  nothing else (`scene_moves.supposed`) took any such name for something that goes with the mesh, a light's filter being one, and every mesh with
  texture coordinates had the scene written and compared whole at its first pull: 80 ms of Modo's thread on the car.
- A session's first pull asked Modo for all items one by one, loaded the plug-in that answers for all at once and three modules, and gathered the
  names in the scene's parts. All of this is found while nothing is pulled (`incremental.ready`, a little at each look that has nothing to do after a
  reading).
- That check read the scene's text through for each of a cutter's cut faces, 3 MB of it 56 times, before it said that a Render Boolean is no such
  thing: 60 ms. It looks at all else that may be another first, and reads the text once for each name. And each step of a cutter looked for the
  program that works the cut faces out on the disk once for every one of them, 8 ms.
- Each first step read the scene's settings ten times over, and worked out what other processes are started with. They are read once (`_submit`),
  and the rest is looked at with the scene that is sent once the mouse is let go.

**Measured** (RTX 3090, outside Modo, the button down 0.2 s before the first move; both ways by turns on one build):

| the first step of a pull | the view drawn with it | drawn ahead | the steps after it |
|---|---|---|---|
| AC Cobra at 1280 x 720, a wiper: the first pull after the scene was opened | 270 ms | 90 | 42 to 69 |
| the same, a later one | 131 and 156 | 60 | 42 to 44 |
| coffee maker at 661 x 826: its lamp | 96 | 48 | 35 to 37 |
| its jug | 171 | 72 | 46 to 54 |
| its jug through the vintage lens, the first pull and a later one | 117 and 139 | 97 and 70 | 45 to 81 |
| the car's wiper, as the last picture's files were being written | 449 | 71 | 44 to 46 |
| a Render Boolean on the model of 30 parts (66), 1920 x 1598 | 306 | 134 | 138 to 170 |

The finished pictures are the same.

**In Modo's window**, the button down 0.2 s before the first move, the first picture after that move: of the car's wiper at 1920 x 1080 88 ms at
a session's first pull, 94 and 97 at the next ones (520, and 289 to 332, before all of this; with all but the view drawn ahead 308, 242 and 263).
The kit's first look takes 17 to 21 ms of it (25 to 38, and 115 the first time). Of a Render Boolean 0.28 to 0.51 s, 0.4 on average (0.53 to 0.71
with its light not ready): where XPU2 is still refining the picture as the button goes down, the piece of work that the card has in hand, 0.23 s
of that model's materials, is waited for. MoonLightIPR shows the wiper's first picture after 61 to 70 ms (64 to 80). A hand on Modo's own rotate
tool, at a dragon's shoulder: the kit tells of the press by itself, and the view is there at the first step of each pull.

`XPU2_SESSION_RHEA_VIEW_AHEAD=0`: drawn with the first step, as before.

**A camera's drag** has nothing to be made ready: each of its steps is a whole view. Its first one had waited for two things all the same, which
a pull that stops XPU2's work pays for as well:

- XPU2's film of the frame it had stopped went back to Windows, 23 to 63 ms at 1920 x 1080. It goes on a thread of its own now (`filmGone`).
- The outputs of the picture were made noughts of, where XPU2's had been, on every thread, 18 ms. A drag's step shows its beauty alone, so that
  is left until the step is on the screen (`Realtime::layAhead`), or until somebody reads them.

Outside Modo the first step of a camera's drag that stops XPU2's work takes 69 to 75 ms now (99 to 134 before; 58 to 66 for the later ones), and
the first step of a session's first pull 71 to 74 (about 220).

*Tried, and not kept:* all large pieces of memory that the session lets go of kept for whoever asks next, and not given back to Windows (new and
delete of its own). By itself that is 0.1 s for each 256 MB. But what a frame needs again is kept by those who need it by now: with 1.5 GB held,
no step came sooner. *And the card woken as the pointer nears something.* After some seconds of rest an RTX 3090 needs 0.2 to 0.35 s of work to
come up from its idle clock, whatever it is given, and the button is down for less; but with Modo open, whose own views it draws, it is not that
far down even after twelve.

*On measuring:* about one pull in five runs at half the card's speed for its first two or three steps, whether the session keeps the card busy
before it or not, and however long the button was down. Everything else on the screen is drawn by the same card.

**Before the button goes down** (later the same day). Some views take longer than the hand: the user's Lamborghini at 3840 x 2160 had its own
ready after 0.5 to 0.75 s, Sponza's after 0.15 to 0.25, and a hand that moves as it presses waits for any of them. What a pull needs of the view
as it is, though, is known long before anybody presses anything. So it is drawn earlier still:

- *right after what was pulled is let go*, with the release's first picture on the screen and before XPU2 goes on refining it
  (`stillAhead(true)`);
- *before a frame of the whole view begins*, where the store knows more than such a frame teaches it (`viewKnown`): most pulls come while XPU2 is
  still at the picture, which goes on for 15 s in the Cobra and for 30 to 50 in those two, after the camera has moved for one;
- *as a picture is finished* (`readyAtRest`), where the view is not there by then. Before the picture's files are written: the processor is half
  a second and more at those, by whose end the card had gone down to a quarter of its speed. Of the kind that was pulled last: a Render Boolean's
  with its light kept.

Nobody waits for it, so it must not be in anybody's way. It goes to the card in launches of 262,144 points (`Given::piece`): the Lamborghini's in
one had the card for 0.45 s, and Modo's own views with it. Between two of them it is given up for whatever is asked for (`Given::leaves`). And it
takes nothing from the frame that goes on behind it: it is drawn by the card or not at all (`Realtime::viewForCard`), and the picture, its depths
and what is told of them are what they were.

XPU2 refines the picture on the screen meanwhile, so that one can no longer be laid under the view as it is drawn. It is laid there once it is
wanted, as the button goes down or with the first step (`StepCard::putUnder`; `Realtime::screens` counts the pictures kept, and tells whether it
is another).

*It holds for the light that it was drawn with* (`stillThere`). What differs between that view and a step is laid on the picture, and has to be
the scene's and not the store's. XPU2 teaches the store while it refines, and the card was sent that light each time it had learned a quarter
more: a pull 4 s into a frame then had 3,848 of the Cobra's 32,400 tiles to refine, and not 2,786. While the view is there it is sent only once
it has doubled (`rheaStoreAhead`), which the first step of a camera's drag has always been content with; so a view drawn before a frame lasts to
its end. And one of another light is drawn again as the button goes down.

*At rest* the release gives as many tiles back to XPU2 as with a view drawn at each press: 2,924, 3,464, 4,039 and 4,331 at four pulls one after
another, for 2,959, 3,457, 4,035 and 4,388. (A drag of the camera after it shows the inside of the car a little otherwise, 1.3 % of its light in
the mean: what is told of each place's shadows goes on with each view that is drawn. Held against XPU2's own picture it is neither nearer nor
farther off.) `XPU2_SESSION_RHEA_VIEW_EARLY=0`: not before the press.

*Not halfway through a session's first frame* either, whose light is another every few seconds. It was tried: XPU2 left off as it does for a
press, and went on to the same picture, to the last digit. But the rest of a picture comes whole pass by whole pass, and nothing new was on the
screen for two seconds.

**In Modo's window**, the car's wiper at 1920 x 1080 pulled by a hand that moves as it presses (the button down 0.03 to 0.05 s before): the first
picture 118 to 129 ms after the first move, and 141 to 242 with the view drawn at the press. The Lamborghini, its preview at 3840 x 2160: 165 and
172 ms, for 403 before. In the middle of a session's first frame, where the view is drawn at the press as before, it still takes 1.1 to 1.5 s
there.

**What one command moves** (Undo, a value typed in, a nudge) is a pull of one step that is let go of at once, and is drawn as one now
(`movedAtOnce`). As any other edit it had let go of all the light that the store had learned: 51 s of Sponza's, for a lamp that was put back to
where it had been. `XPU2_SESSION_RHEA_STAYS_AT_ONCE=0`: so.

## 76. A joint in Modo's own view, and the preview in a recording (2027-01-01)

The user: "let's have joint deformations in modo's viewport update preview window on release, but the deformations done directly within the
preview window should stay the same. the joint deformations in preview window works great in realtime but the modo viewport changes chugs on
drag"; and a little later: "it's the skin deformation redraw".

It is. Pulled by the handles in the preview's picture, a joint leaves Modo's own views as they are until it is let go. Pulled in one of those,
each step has Modo draw the bent skin anew there: 0.45 to 0.8 s of its thread for a dragon of 80,000 points, with RT off as well. To bend it is a
twentieth of that (`MeshStackEvaluate`, 17 to 35 ms); the rest are the buffers of the view: texture coordinates and tangents (half of it in
*Shaded*), normals, triangles. By shading, a step takes 0.8 s in *Shaded* and *Texture*, 0.45 in the test profile's (*Advanced OpenGL*, the other
meshes as wires), 0.38 in *Solid* and *Vertex Map*; smoothing off, or no wires over it, changes nothing.

**Modo's redraw is put off where it is slow** (`deferred_meshops.py`; the user: "it should be automatic, this should be a setting in moonray
system prefs to use deferred meshops"). Modo's own preference *Defer Meshop Evaluation* (`defeval.deferDeformers`) has it move the joints alone
and leave the skin as it was until they are let go. It holds for every scene and for all that shapes a mesh, so it is not left on: a light
character bends in the view as ever. The steps of a pull are timed from the press on, by the moves of the mouse and by a timer, whichever is
heard first: a hand at rest is no slow step, nor is a row of quick ones that leaves a timer no turn. Where two take Modo longer than 0.15 s and
what is pulled shapes a mesh (by the graph of deformers, 1 to 2 ms at the press), the preference goes on in the middle of the pull and off again
after it, half a millisecond each, and nothing is drawn anew for that. A mesh found slow has it from the first step of its next pull on. Tried in
Modo with the dragon: 22 pictures a second over the first pull, its first second as slow as ever, 40 to 42 in the next ones, 36 to 37 beside RT.
*Use deferred meshops during joint transforms* on MoonRay's page in Modo's Preferences (*Changes to Modo's Behaviour*); where the artist has Modo's
preference on, nothing is touched.

**The preview follows it there too** (the user, an hour later: "now can the deferred meshops for joints update the preview window as fast as
directly controlling through the preview window"). With the redraw put off there is room for it beside Modo's view. Four things were in the way:

1. *The preview's turns.* The kit took its turn between two moves of the mouse from Qt (`processEvents`, all but the mouse and the keyboard). Qt
   takes the mouse's moves off Windows' queue for that too and keeps each for later, where Windows makes one of however many there are. Modo fell
   behind the hand by 16 to 20 of them in three seconds, and worked each of them off after the release. A turn is now what was posted to this
   program's own objects (`sendPostedEvents`): the renderer's words, short timers, painting.
2. *Moves that wait in Qt.* What Qt takes off that queue goes into one of its own and is handed on in one go. Three moves waited there at any time,
   40 ms of Modo's view each. In a heavy pull Modo is handed the newest alone (`newer_waits`, by Qt's own look at that queue, which its Gui library
   has: `peekWindowSystemEvent`). A tool that turns a joint goes by where the mouse is, not by its way there. Modo is at the hand's place 45 ms after
   the hand, where it was 150.
3. *The preference off too soon.* It was switched off as the button came up. The moves that waited still had the heavy skin drawn for each then, ten
   seconds in all. It goes off once Modo was handed the release and has drawn the new skin (`Watch._drawn`).
4. *The old skin.* While its redraw is put off, and until it has drawn its view after the release, Modo gives out the skin of before the pull to
   whoever asks for the bent mesh. The preview went back to the old pose with it, and the kit's own skins, held against it, were let go of as
   wrong. The release waits for that now (`settling`), 0.2 to 0.3 s.

Each move that Modo has had is looked at right after it (`_look_after_a_move`), before its view is drawn for it, if the renderer is done with its
step by then. Where Modo does draw the skin at each step, with deferred meshops switched off, the preview waits for the release
(`panel.left_to_modo`): the first look at a pull finds that it bends meshes and does no more to them (`_bends`: a joint, a morph, a falloff), and
from then on nothing is asked of Modo and nothing is sent, and XPU2, told of the press, has stopped refining: the graphics card is Modo's. A joint
turned for the first time is told of as something new, its rotation: then the tool and what is selected say it (`_may_bend`), or the scene would
be read whole in the middle of the pull. Draft has the same rule.

**Let go, the pose is shown at once.** Read as any edit, the meshes were taken from Modo whole and cut anew, and faded in after a second and a
half. Their points alone go now, as in a pull that was followed, and so do those of a joint that a command turns (*Undo*, a value typed). Sent as
a release the first picture still took 0.6 s: the scene's whole text is written for that, and XPU2 gets ready to refine what changed. So the pose
goes ahead as the pull's only step (`only`), and the release follows once that one is on the screen (`_step_awaited`; sent right behind it, XPU2
left the step for it). The picture is put up past Modo (`_shown_beside`), which has its skin to draw first. MoonLightIPR has the same: for a
release it packs the whole scene, 1.5 s for the dragon, and nothing of the new pose was seen before.

In Modo's window, the dragon's shoulder turned by hand in Modo's view beside XPU2's RT, an RTX 3090 and a processor of 2013:

| | Before | Now |
|---|---|---|
| Modo's view, pictures a second | 2 | 17 to 20 (RT off: 35 to 43) |
| The preview's poses a second meanwhile | 2 | 16 to 17 (by its own handles about 20); MoonLightIPR 16 to 17 either way |
| From the hand to Modo | | 45 ms |
| From the release to the picture at rest being begun | | 0.25 to 1 s |
| A joint turned by a command: the new pose in the preview after | 0.57 to 0.64 s | 0.15 to 0.36 s |
| The same in MoonLightIPR | 1.6 to 1.7 s | 0.24 to 0.42 s |

**The preview in a recording.** The user's recording had the preview black for as long as a drag went on, joints and camera alike, though not the
screen ("this only happens when recording the screen"). OBS's *Window Capture* copies Modo's window and nothing else, and a drag's pictures were
in a window of their own above it (section 70), the preview beneath painting nothing. That window is a part of the one that holds the preview
now, as Modo's viewports are (`MR_live_within`), and its pictures go into the surface that such a window shares with its parts (a swap chain that
copies, which DXGI calls the bitblt model): whoever copies, records or shares Modo's window has them. They still need no turn of Modo's thread:
with that asleep for half a second, 16 more pictures were shown and were there in the copy.

Windows has the input of two threads go together where the window of one is in the other's. So it is made while nobody pulls (`Live.ready`), is
disabled, so that no input is ever for it, and its thread never asks for any. Where it is not there yet, or the window that holds the preview
would paint over its parts, a drag has it above, as before. `MOONRAY_MODO_LIVE_WINDOW=above`: always so; `0`: no such window at all.

## 77. What a step costs Modo's thread (2027-01-01)

The user's own pulls of the dragon's head in Modo's view had 6 to 7 poses a second in the preview, where section 76's tests had 16 to 17. My
guess was their layout: with the preview docked in Modo's main window, Modo would put that whole window together anew at each step. The user:
"see if this is the case".

It is not. Tried in a test Modo with a copy of their saved layout (the preview docked above a *Shaded* view with the skeleton), and in the same
one with the preview in a window of its own over the same place: a step of Modo's takes 57.6 ms docked and 58.6 not, and 24 either way with RT
off. Modo does put its whole window on the screen once a step (1.1 times docked, 1.05 not), for its own 3D view is drawn through it; Qt's part in
that is too small to be found among 1600 looks at the thread. Two other things made the difference. The head seen from near, with the 130 items
it carries and the skeleton about it, takes 64 to 70 ms a step where the shoulder seen from afar takes 48. And my test suite had run beside their
pulls: at idle priority, but on the other half of each of the processor's cores, which makes everything 1.45 times as long. (So no suite while
they try something.)

Of each such step 31 ms are Modo's own, as with RT off. The kit had 26, all of it Python but for the skins. Where they went, found by looking at
the thread's Python from beside (`pylooks`), and what became of it:

| | Before | Now |
|---|---|---|
| The skins, asked for one by one, every joint of each | 5.7 ms | 1.9 |
| The handles in the preview's picture, which follow the joint | 4.9 | 1.7 |
| Timers made for the next look (`QTimer.singleShot`) | 1.8 | 0.3 |
| What was asked again at each look: whether XPU2 follows, whether the camera blurs what moves, where it stands | 2.5 | 0.2 |
| The renderer's words, and the step handed to it | 2.9 | 1.7 |
| Every event of Modo's through two filters in Python | 1.1 | 0.1 |
| The panel's own clock (settings, memory, the numbers on the picture) | 0.9 | none |
| In all | 26.2 | 10.9 |

- *The skins* (`MR_skins_points`, native-modo/skin.cpp). The bending was never the cost: 2.3 ms on one thread for 80,000 points, 1.2 by AVX, to
  the last bit the same. Asking Modo where 250 joints stand was 2.1 ms, for the body and for the teeth and claws each, and waiting for threads
  that had begun late beside a busy renderer another 2.2. Now all the meshes of a step are asked for in one call, each joint once; from a pull's
  second step on, the joints that it moves alone (`incremental.pull_of`: known where nothing drives them but the joints above them); and
  whichever of the system's threads is free helps, none that has not begun is waited for. Held against asking for every joint in 48 steps of
  eight joints: the same points to the last bit, and 5.5e-8 of the mesh's size off Modo's own, as before.
- *The handles.* Forty questions of Modo ten times a second (its tool, the selection, the action center, the work plane) are asked once while a
  button is down; the rings' 300 places are worked out without a list and four loops for each, 1.47 ms before and 0.30 now, at the same places to
  1e-10 of a pixel.
- *Timers.* PySide makes a timer and ties it up at each `singleShot`, half a millisecond. Two are kept instead and started again.
- *Filters.* A filter of events on Qt's application has PySide make Python objects of every event of everything there is, 45 a step. What the kit
  wants to hear of is the mouse, which Qt hands to the window first: the filters are at Modo's windows now (`drag_turns.Ears`).
- *The step's memory.* Windows clears each page of a new shared memory as it is written to, which took as long as writing the skin there. A
  drag's steps use those again that the session has read (`persistent.Room`).
- *The viewport's camera* was looked at in each step, in case the mouse navigates it. Where a step was made of something else and all that it
  reaches is known, it stands.
- *What the renderer says.* A step goes out once the one before it has been taken up. The renderer says so at once, but Qt reads what a program
  says only where its thread waits for something to do, and in a quick pull it never does: the next move of the mouse, or the next timer, is
  there before. So Modo's thread heard of it up to 80 ms late, and the renderer, done with a step after 30, was left without one: with the steps
  cheaper than before, a pull by the handles sent 55 and had 35 shown. (Tried without Modo: a thread that has always something to do hears
  nothing of a program for as long as that lasts, 1.5 s in the trial.) Each look at a pull asks first now what there is (`drag_pace.hear`,
  QProcess' `waitForReadyRead(0)`, 0.04 ms where there is nothing), from a timer's slot alone, as what it hears may end the following.

In Modo's window, the user's layout, the head seen from near, an RTX 3090 and a processor of 2013:

| The dragon's head | Before | Now |
|---|---|---|
| A step of Modo's, pulled in its own view beside XPU2's RT (RT off: 31 ms) | 64 to 70 ms | 47 |
| XPU2's RT, poses a second meanwhile | 11 to 12 | 16 to 17 |
| The same by the preview's handles | 12 to 18 | 20 to 23 |
| MoonLightIPR, poses a second beside Modo's view | 10 to 13, 8 to 9 of them shown | 16 to 17 |
| The same by the preview's handles | 11 to 15 | 23 |
| Its shoulder seen from afar, the preview in a window of its own: a step of Modo's beside XPU2's RT (RT off: 18 ms) | 48 ms | 33 |
| Poses a second meanwhile, and by the preview's handles | 18, 20 | 25 to 26, 27 to 28 |

**Which of the kit's Python ought to be C++.** The user asked that next. Looked for in two ways: every function that goes through numbers in
loops (181), and by the clock, where the time of reading, writing and packing four scenes goes. Most of the 181 run once for a thing that is made
once (a tube's cage, a ramp's picture), take a few thousand numbers (Smart Render's look at the noise), or are the Python way kept beside a
native one. What was worth it:

| | Before | Now |
|---|---|---|
| The kit's dozen listeners, told of every channel and every command of Modo's, in any scene, with no preview open (`native-modo/doorman.cpp`): 400 items moved at once | 26 ms a step | 4 |
| The skins of a step, asked for in one call | 4.0 ms | 2.0 |
| Weights of edges looked for in the AC Cobra's 108 meshes, none of which has any | 0.73 s | 0.02 |
| The Cobra read whole, nothing kept of it | 1.7 s | 1.4 |
| The same written for the renderer again with nothing kept of it (a preview keeps its materials' lines from one writing to the next) | 0.42 s | 0.15 |
| The same packed for MoonLightIPR's first picture | 1.3 s | 0.55 |

In most of it Python was not slow for being Python, but for doing something again or by the way: texture coordinates made lists of pairs, each
run of a mesh's numbers put on behind the others with all of them copied, a material's rows looked for among all of the tree's, its plain maps
worked out at every writing. What is left of a reading is spread thin: Modo's own Python, asked for items, channels and names one by one, and the
native parts themselves. Edges are not for several threads: asked for by their points by several at once, each with accessors of its own as they
may for points and polygons, Modo ended.

The user: "get the last two in c++". What was largest of the first writing and of the packing is: the maps of a material that come to one colour (`MR_folded`,
native-modo/constant_maps.cpp) and a polygon mesh cut and laid out for MoonLightIPR, on several threads (`MR_pack_mesh`, triangulate.cpp). Both give what
Python gives, to the letter and to the byte (`tests/test_written_natively.py`), and leave to it what they do not read as it does.
