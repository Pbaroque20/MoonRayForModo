# How it works: MoonRay on Windows, and the C++ adapter

*For developers. Written November 27, 2026.*

![The first stable prototype of MoonRay for Modo, September 30, 2026](images/first-prototype-2026-09-30.png)

*Where it started: the first stable prototype, September 30, 2026 ("Native Windows · Prototype 0.1"). MoonRay, built
natively for Windows, renders a sphere and a wall from Modo's scene into a floating preview window, with live updates,
a few render settings, Render EXR and Export scene; its status line still called the material translation
"approximate".*

MoonRay is DreamWorks' production renderer, released as OpenMoonRay for Linux. MoonRay for Modo runs it natively on
Windows, inside a Modo session, without USD or Hydra. Three pieces make that work:

1. **MoonRay built for Windows** from OpenMoonRay's own source, with a set of pinned patches.
2. **The kit's own scene writer**, which turns Modo's scene into MoonRay's scene format and talks to the renderer as a
   separate process.
3. **The C++ adapter** (`MoonRayGeometry.lx`), a native Modo plugin the kit calls for everything that would be too slow
   in Python: reading meshes, Modo's evaluated geometry, the Shader Tree, environments.

## 1. MoonRay built for Windows

### The toolchain: GCC, not MSVC

OpenMoonRay is written for GCC and Clang on Linux. Rather than rewrite it for Microsoft's compiler, it is built with
**MinGW-w64 GCC (MSYS2's UCRT64 environment)**, which keeps the compiler dialect, intrinsics and build rules the code
expects while producing ordinary Windows executables and DLLs. Nothing runs under WSL, Cygwin or a Linux VM.

- The toolchain lives in the repository folder (`toolchain/msys64`), with CMake, Ninja and ISPC 1.31.
- The libraries MoonRay needs come from MSYS2's packages: Boost, TBB, Embree 4, OpenVDB, OpenImageIO, OpenEXR, Lua,
  jemalloc. Their exact versions are recorded in `patches/native-windows/installed-packages.txt`.
- Two shims cover most of MoonRay's POSIX assumptions without touching its source: **winpthreads** for pthreads and
  **dlfcn-win32** for `dlopen`/`dlsym`.
- On first use the kit checks Windows for AVX2 support and saves the corresponding choice in
  **MoonRay > General > Processor > CPU instruction set**. The paired AVX2 renderer uses `core-avx2` and
  ISPC `avx2-i32x8`. The root AVX renderer uses `ivybridge` and ISPC `avx1-i32x8`. A manual choice of
  AVX or a fallback after an AVX2 startup failure persists until you select AVX2 again.

`tools/build_native.py --renderer --dsos` configures, builds and tests; `tools/stage_runtime.py` gathers the binaries
and every DLL they load into the runtime folder, with checksums. [AVX_BUILD.md](AVX_BUILD.md) has the commands.

### The patches

The source is OpenMoonRay at pinned commits. `patches/native-windows/sources.json` names each repository, its commit,
its base patch and the patch's SHA-256, so the build can be reproduced. A repository's base patch holds the Windows build:

| Repository | Base patch | Size |
|---|---|---|
| moonray | `moonray.patch` | 72 files, about 530 lines added |
| scene_rdl2 | `scene_rdl2.patch` | 46 files, about 440 lines |
| mcrt_denoise | `mcrt_denoise.patch` | 4 files |
| cmake_modules | `cmake_modules.patch` | 3 files |

Every change of the plugin's own is a patch of its own in `patches/native-windows/features`, 60 of them, applied after
the bases in `features/series.json`'s order: each Source Override below, and the Windows build's pieces that a script
made. MoonShine has no base patch, for its changes are all the plugin's own. `tools/apply_feature_patches.py` applies
them all to clean checkouts of the commits.

The Windows build's changes, in the base patches and those pieces, are portability:

- **Memory.** Linux's aligned allocation (`posix_memalign`, aligned `new`) goes through scene_rdl2's own
  `alignedMalloc`/`alignedFree`. A frame buffer keeps its aligned deleter when it is shared. Windows gives a thread a
  1 MB stack where Linux gives 8 MB, and some of MoonRay's per-thread buffers (about 2.8 MB) moved to the heap,
  allocated once and 64-byte aligned. NUMA allocation and thread affinity use Windows' calls (one processor group, up
  to 64 logical processors, in MoonRay itself; XPU2 uses every group).
- **Loading shaders.** MoonRay loads each material, light and map as a DSO named for its scene class. On Windows each is
  a DLL built with the `.so.proxy` name MoonRay's loader looks for, and `rdl2_json_exporter` writes its class
  description at build time. C++ and ISPC shading code share one DLL, ray tracing, path tracing and render control
  another, so their dependencies resolve without Unix's lazy symbol lookup.
- **ISPC on Win64.** The Windows calling convention passed a vector mask through a 16-byte-aligned temporary, which
  faulted on ISPC's aligned AVX load; the mask is passed by an explicitly 32-byte-aligned pointer. ISPC's stack probe
  delegates to the GNU Windows guard-page probe.
- **The rest:** Windows paths and Unicode file names, endianness and fixed 64-bit sizes in the scene format, Lua's
  binary bytecode, a monotonic clock (the heat map's clock), process statistics, file-change polling, checkpoint file
  operations, and shutting worker threads down before Windows unloads the DLLs.
- **Left out:** Linux-only farm pieces (farm allocation, shared-memory farm transport, telnet debugging, Athena
  telemetry). Rendering across machines is the plugin's own Rhizome instead.

`patches/native-windows/README.md` explains each change whose reason is not plain from its diff.

### Fixes to MoonRay itself: Source Overrides

Separately from portability, the plugin fixes things in MoonRay that look wrong in a Modo scene, or adds what Modo has
and MoonRay lacks: mirrored meshes facing outward, VDB fire from temperature grids, a tilt-shift camera, displaced hard
edges staying sharp, and others (more than fifty so far). Each is a patch script (`tools/port_*.py`) behind a switch that
MoonRay reads at run time, and each is a checkbox under Preferences > MoonRay Source Overrides, on by default. Turned
off, MoonRay renders as its own source does, so plain upstream behaviour is always one click away.

## 2. From Modo to MoonRay without Hydra

USD's Hydra is a common way to hand a scene to a renderer. Modo has no Hydra host, so the plugin talks to MoonRay
directly, in MoonRay's own terms:

- **Reading the scene.** The kit reads Modo's scene in Python (`moonray_modo`): items, cameras, lights, the Shader
  Tree, Render Settings. Geometry and anything heavy comes through the C++ adapter (below).
- **Writing it.** `rdla.py` writes the scene in MoonRay's own format: RDLA, its Lua scene text, and RDLB, the binary
  arrays of points, normals and UVs beside it. Materials become MoonRay's shaders (DwaBaseMaterial and the rest, or a
  MoonShine graph); Modo's layers and procedurals become MoonRay maps, some of them the plugin's own.
- **Rendering it.** MoonRay runs as its own process, `moonray.exe`, MoonRay's command-line renderer. A patch adds a
  persistent mode (`MOONRAY_MODO_SESSION`, `native-port/persistent_session.inc`): the process stays up, takes each edit
  as a small delta of the scene rather than the whole scene again, and renders progressively. An edit that comes while a
  frame is being prepared waits for it and for its first picture (a second at most): MoonRay cannot go back to a scene
  whose preparation was broken off, and would have to load it whole again. The plugins a scene used stay loaded for as
  long as the process runs, since the graphics card's structures still refer to them while a scene is let go.
- **Seeing it.** Frames come back through shared memory to the MoonRay Preview, a Qt panel in Modo (Modo's CustomView,
  [CUSTOM_VIEW.md](CUSTOM_VIEW.md)), with line messages (`@@MODO_SESSION`) for progress and events. A render to a file
  writes EXRs as MoonRay does.

The plugin's two other engines take the same scene data the same way: **XPU2** (`moonray_xpu2.exe`, the plugin's own
GPU and processor renderer, which falls back to MoonRay's XPU when a scene needs what it lacks) and **MoonLightIPR**
(`moonlightipr_session.exe`, a small OptiX path tracer for previews). Each is a separate process; none runs inside
Modo's own memory, so a renderer that fails does not take Modo with it.

**Following a drag.** While the camera is dragged with XPU2 RT, each step sends the camera's place and nothing else. A step
XPU2 has not taken yet is written over by the next, so that it always goes on from where the mouse is. Every step's picture
is shown, unless a newer one came first, and XPU2 draws it through a table of the display's colours itself, so that Modo
only puts it on the screen. The scene stays as it was loaded: letting go sends the camera once more, not the scene.

**Following an edit.** An edit is sorted by what it can change (`incremental.classify`). A light, a camera, a film or a Toon
filter has the scene around the meshes read again; a material has its own Shader Tree entries read and no other's
(`material_edit.py`); a move, the places of what moved, and the meshes it gives another shape. Those are found in Modo's
*deformers* graph, which leads from a joint, a falloff or a mesh operation to the mesh it shapes (`shapes.py`): a joint turned has
the meshes it bends read again and no other, and a character moved with all its joints none. Only an edit that can change anything
at all, such as a material switched off, has the scene read whole. A material's value that is dragged goes to the renderer step by step in the same way. A film's own
settings are no edit of the render at all where the preview's session makes the film itself (XPU2, MoonLightIPR): it is told of
them alone and develops the picture it has again (`film_told.set_anew`, `panel._films_alone`).

**The disk.** Modo stands still for as long as its own thread waits, and a look at a file that takes no time on a quiet disk takes
a tenth to a third of a second on one that Windows is scanning. So nothing asks the disk on that thread while you edit or drag:
an edit takes the scene's image files as they were found when it was read, and a thread beside it watches them and has the scene
read again when one is saved anew (`textures.known_files`); the runtime's own files are remembered, and files no longer needed
are deleted on a thread (`disk_work.py`).

## 3. The C++ adapter (`MoonRayGeometry.lx`)

Python is fine for a scene's structure, and too slow for its geometry: reading a 200,000-polygon mesh a polygon at a
time through Modo's Python API took seconds. The adapter is a native Modo plugin, in `native-modo/`, that does that
work in C++ inside Modo's process.

### How it is loaded

- It is an ordinary Modo plugin (`.lx`, a DLL), built with the project's GCC against the Modo SDK (build 661446;
  the SDK is not in the repository, see `native-modo/README.md`). It lives in the kit's `bin` folder, so Modo loads it
  at start-up and gives it its SDK services. It registers no servers: `initialize()` is empty.
- The kit's Python then loads the same file with `ctypes` (`evaluated.py`, `native.py`). Windows hands back the module
  already loaded, with Modo's services already in it, and Python calls its exported C functions directly.
- It exports about sixty `MR_*` functions. Each takes plain arguments (strings, numbers, file paths) and returns JSON
  text or long rows of binary numbers. Nothing of Modo's C++ objects crosses into Python.
- Every export is optional to the kit: where an adapter is older or missing, the kit falls back to its Python code and
  says so. Each feature that changes what an export returns carries a version (for example
  `MR_environment_projections_version`), so the kit knows which it is talking to.

### What it does

| Area | Exports | What for |
|---|---|---|
| Meshes | `MR_mesh_file`, `MR_triangulate`, `MR_vertex_maps`, `MR_subdivision_creases`, `MR_smooth_normals` | A whole mesh in one call: points, polygons, UV and weight maps, creases, normals. A 139,000-polygon mesh went from 4.8 s to 1.4 s. |
| Whole scenes | `MR_scene_meshes`, `MR_mesh_digests` | All of a scene's meshes at once, on all of the processor's threads: cut into triangles as Modo's renderer cuts them, or fingerprinted, to know which changed. |
| Evaluated geometry | `MR_geometry_snapshot_binary` and the other `MR_geometry_*` | Modo's render cache, the geometry as Modo's own renderer sees it after deformers, replicators, Scene Proxies and displacement: a small JSON naming the surfaces, and their numbers as binary rows the JSON points into. |
| Places | `MR_item_places` | Where many items stand, in one call: what each step of a drag asks in a scene with mesh instances or channel modifiers. |
| Joints | `MR_skin`, `MR_skins_points` | The points of a character that joints bend, worked out at each step of a pull without Modo's own evaluation: 2 ms for a dragon of 80,000 points, where Modo takes 50 to 60. |
| Listeners | `MR_doorman` | Modo tells its listeners of every channel that changes and every command that is run. The adapter hands on to each part of the kit only what it waits for: 4 ms a step for 400 items moved at once, where it was 26. |
| Writing | `MR_folded`, `MR_pack_mesh` | The plain colours of a material worked out as its scene is written, and a mesh cut and laid out for MoonLightIPR on several threads. |
| A list of surfaces | `MR_surface_list` | Which surfaces a scene has and how each is shaded, worked out without the render cache where every mesh was read straight |
| Shading | `MR_shader_stacks`, `MR_procedural_bake` | The Shader Tree's layers for each surface, and Modo's procedural textures baked where MoonRay has no counterpart. |
| Environments | `MR_environment_layers`, `MR_environment_blend`, `MR_environment_projected` | Gradients, physical skies, procedurals and images in any projection, laid out as the latitude-longitude picture MoonRay lights with. |
| Displacement | `MR_smooth_split*` | A displaced cage split onto Modo's Smooth Positions surface. |
| Curves and fur | `MR_curve_*`, `MR_fur_surface` | Curves, splines and Modo's fur as MoonRay strands. |
| Viewport | `MR_ocean_preview_*`, `MR_vdb_preview_*` | Points and outlines drawn in Modo's own viewport (an Ocean Plane's waves, a VDB's bounds). |
| Arithmetic | `MR_uv_transform`, `MR_gather`, `MR_least`, `MR_most` and others | Work on the binary rows in the same order of operations as the kit's Python, built without multiply-add contraction, so a scene comes out byte for byte the same whichever does the work. |

### Other native tools

A few jobs run as small programs of their own in the runtime, called by the kit when needed: `modo_particles` (Blob and
Sprite shapes), `modo_vdb_grid` (a VDB read into a block for MoonLightIPR), the ocean's wave tiles, `lxo2rdl` (Convert
LXO to RDL without Modo), the Alembic, fur and hair readers. Each is built with the same toolchain and staged with
the runtime.

## 4. The C++ adapter in depth

### Building it

`tools/build_modo_bridge.py` compiles every file in `native-modo/` into one DLL with the project's g++:
`-std=c++17 -shared -O2 -ffp-contract=off`, against the Modo SDK's headers and its `common` wrappers (`cwrap.cpp`,
`util.cpp`), plus meshoptimizer's simplifier (MIT, v0.22) for `simplify.cpp`. It links `libgcc` and `libstdc++`
statically, so the `.lx` needs no MinGW DLLs beside it and cannot pick up another C++ runtime from Modo's folder. The
script writes `build.json` next to the binary with the SDK build, the SHA-256 of the SDK's version header and of the
plugin itself, so a staged adapter can always be traced to what made it. The adapter only ever talks to Modo, never to
MoonRay; the renderer's build (section 1) is separate.

### Living in Modo's process

- **Two loads, one module.** Modo loads `bin/MoonRayGeometry.lx` at start-up like any plugin and calls its
  `initialize()`, which adds one command of its own (below): the load itself is what connects the SDK's wrappers to Modo's
  global services.
  When the kit's Python then opens the same path with `ctypes.CDLL`, Windows returns the module already in memory, so
  every export finds Modo's services ready. Loaded by Python alone, outside Modo's plugin loader, they would not be there.
- **Modo's objects cross as addresses.** Python passes an SDK object it already holds (a mesh, an item, a scene) as the
  raw address from `__peekobj__()`, and the C++ side wraps that address in the SDK's own `CLxUser_*` class. Python
  keeps the object alive for the length of the call; the C++ side never keeps it beyond.
- **Modo's main thread.** Every export that touches Modo's objects runs on the thread Python called it from, Modo's
  main thread, since Modo's scene is not safe to read from elsewhere. Meshes are the exception: that thread makes the
  accessors and waits, while others read with them, each made known to Modo by the SDK's thread service (`crew.h`). A
  heavy mesh is read by several threads at once, and a scene's meshes several at a time, each by one thread. Before a
  mesh's normals are asked for on a thread, the main thread readies it (below). Exports that only work on numbers
  (`MR_gather`, `MR_finite`, `MR_uv_transform`) touch nothing of Modo's.
- **Python's lock.** `ctypes.CDLL` lets go of Python's global lock during each call, so a long native step (a big mesh,
  a render cache) does not stop the kit's Python threads.
- **What Modo gives up on.** Where something fails deep inside Modo, its code jumps (C's `longjmp`) to where it last said it
  would take such failures up, over every frame between, C++'s and Python's alike. Modo says so around every command it
  runs; asked by the kit's Python instead, with Python's lock let go, the jump went over Python too, which then found
  itself without its lock and ended Modo. One item its render cache cannot be made over was enough, as Alembic curves whose
  file is gone. So the adapter makes its calls into Modo that evaluate a scene within a command, `moonray.adapter.call`
  (`guard.h`): quiet and internal, it stands in no history and leaves Undo and Redo as they are. The jump ends there, and
  the reading fails with a message (`evaluated.given_up`). While a mouse button is held, or where Modo runs no command, the
  call is made as it is.
- **Quitting.** `cleanup()`, which Modo calls as it unloads plugins, releases anything still held from Modo (the live
  render cache, below) while Modo's services still stand.

### The calling rules

Every export is plain C (`extern "C" __declspec(dllexport)`), so `ctypes` calls it with no binding layer:

- **Arguments** are numbers, pointers to arrays the caller owns, and UTF-8 strings (paths, lists of item names joined
  by newlines).
- **Errors** come back as a string: null when the call worked, else a pointer to what went wrong, held in a
  `static thread_local std::string` that stays valid until that thread's next call. C++ exceptions never cross the
  boundary; each export catches them and turns them into that message, which the kit raises and shows in its notices.
- **Small answers** come back the same way, as JSON text.
- **Large answers** go to a file whose path Python chose, or into buffers Python allocated after asking for the sizes.
- **Answers in several parts** use a handle: `MR_smooth_split` returns a pointer to its result, `MR_smooth_split_sizes`
  gives each part's size, Python allocates arrays of those sizes, `MR_smooth_split_geometry` fills them, and
  `MR_smooth_split_free` deletes the result. Nothing allocated on one side is freed on the other.

### Handing geometry over

Building a Python object for every point of a heavy scene was the slowest part of a reading and cost gigabytes of
Modo's memory (on a car: 47 s of a 190 s preview start). So geometry comes back as **rows**, long runs of 32-bit
numbers written as they are:

- `MR_geometry_snapshot_binary(time, displaced, json_path, rows_path)` writes two files. The JSON names each surface,
  its item, material and part, its instances and their matrices, and for each segment (points, polygons, UV sets,
  normals, motion) an offset and a length into the rows file.
- Python reads the rows file once, and the kit's `Rows` and `Faces` (`rows.py`) are views onto slices of it. Whatever
  only passes the data on (the binary scene file, the scene's digest, MoonLightIPR's packer) passes the slice as it
  is; lists are made only where something walks the values one by one, and then once.
- The older all-JSON `MR_geometry_snapshot_file` is still exported for an adapter that has nothing newer.

`MR_mesh_file` does the same for a mesh read directly rather than through the render cache: from the `lx.object.Mesh`
Python holds, one file of points, surface polygons with their material tags, and every corner's UV values and first
vertex normal.

### Evaluated geometry: Modo's render cache

Deformers, replicators, Scene Proxies, generated surfaces and Modo's own displacement exist only as Modo's renderer
sees them. The adapter reads them from **Modo's render cache** (`render_cache.cpp`):

- **A cache made for each reading,** with Modo's full update, evaluates the scene at its current time. For motion blur
  the same cache is updated, unforced, to each end of the shutter, which evaluates only what time changes. A cache made
  without the full update crashed now and then; forcing the second update evaluated the whole scene again.
- **Borrowed references.** The cache's accessors return objects it still owns. The adapter wraps them without taking
  ownership (`take()` released references the cache still needed), and keeps each prototype's own object rather than
  an instance's wrapper, which can carry the same ID without the segments.
- **Partial readings.** `MR_geometry_snapshot_some` loads segments only for the items named. Every other surface comes
  back marked `kept`, with only its item, material and part, and the kit takes its data from the reading before. Loading
  every surface had been most of a reading after one mesh changed (1.24 s of 2.15 s on an interior of 25 meshes).
- **Points and pivots.** The cache gives a surface's points about its item's pivot, and puts the pivot into the surface's
  matrix. The adapter undoes both: the points are the mesh's own, and the matrix is the item's world matrix. So a mesh
  with a pivot can be followed by its item as it is dragged, and a pivot moved leaves the points kept from before right.
- **Scene Proxies.** A proxy's surfaces are shaded from the scene the proxy loads, whose Shader Tree Python cannot list.
  The adapter notes, for each such surface, which scene its shading comes from, and hands that scene to a listener the
  kit registered (`MR_geometry_foreign_catcher`), from the same render cache: asking with a second render cache, made
  and released, left Modo crashing as it quit.
- **The live cache** (`MR_geometry_live_*`) is an experiment, off unless `MOONRAY_MODO_LIVE_CACHE=1`: one render cache
  kept between readings and updated by Modo, with a listener noting which items changed. It is read only when the
  listener has seen every item asked for change and Modo is not mid-update; anything else falls back to a cache made
  anew, so a render never fails on its account. Modo did not hand back an edited mesh's segments from it, which is why
  it stays off.

### Plain meshes: read from themselves

Most of what the render cache does on a scene's first reading is cut its meshes into triangles, on one thread: 50 s of
114 on a car of 213 meshes and ten million triangles. A mesh that Modo does not displace has nothing in the cache that is
not in the mesh as Modo evaluates it, with what its rig, its falloffs and its mesh operations make of it, so the kit reads it
from there (`scene_meshes.py`, and `MR_scene_meshes` in `scene_meshes.cpp`; only what Modo's own *deform* items bend, an MDD file
or a mix of morphs, is left to the cache), and asks the cache only for what it alone knows:

- **Each mesh is readied on Modo's main thread:** its evaluated surface is made, its material groups counted, and one
  normal asked for. The order matters. At a mesh's first normal Modo decides how its material groups smooth, by the
  groups it has counted by then, and looks at the item its sampler has in hand, of which there is one for the whole
  program: asked for on a thread while another mesh was being sampled, that normal crashed Modo.
- **The normals of a mesh with Modo's ordinary smoothing are the kit's own work** (`native-modo/smoothing.h`), on all threads:
  readying a mesh was what a first reading waited for, as Modo smooths one mesh after another on its main thread (4.4 to 4.9 of
  the 6.2 s Sponza's meshes took). Modo's rule, found by comparing corner by corner: a polygon's normal is the cross product at
  its first corner, and it goes by the topmost material of the Shader Tree that is for it, of those that are on and in groups that
  are on. Where a point's polygons all go by one material and each lies within its Smoothing Angle of the first of them, all are
  averaged, one vote each; else, for each corner, those within the angle of its own polygon's material. Another smoothing
  weighting, normal method or crease, Smoothing under 100 %, a normal map, subdivided polygons and materials masked by item stay
  Modo's. `tools/probe_cl_own_normals.py` holds the two against each other; `MOONRAY_MODO_OWN_NORMALS=0` leaves all of them to Modo.
- **Threads then read plain polygons,** each mesh by one: its points, a normal at every corner, every UV map.
  They cut a polygon as Modo does (`Cutter`): along the axis its first corner faces most, one ear after another, always
  from the first corner on. A polygon whose cut hangs on rounding is left to Modo.
- **A mesh that is most of the scene's work is read by all of them,** a thousand polygons at a time, once one thread has
  asked for each of its normals. Modo works a normal out when it is first asked for, and that has to be one thread's doing:
  where twelve asked first, 9 corners of 21 million came out wrong, and it took them twice as long.
- **Modo's sampler cuts the rest** (`ILxTableauSurface`): subdivision surfaces, and those polygons, for which it is let into
  the boxes alone that hold the first corner of one. Modo samples one surface at a time, whichever thread asks. With the
  Render item's Adaptive Subdivision on (it is off in a new scene) the renderer cuts subdivision surfaces by their size in
  the view, and meshes with any are left to the render cache. A spaceship that is one mesh of 3.6 million polygons is read in
  23 s since these two, where it took 44, and in 3 where it took 19 once it is edited.
- **The surfaces are listed without the cache too** (`MR_surface_list` in `surface_list.cpp`, `surface_list.py`): where they
  stand, under which Shader Tree layers, with which UV maps. Modo evaluates all of a scene's geometry once more to make its
  cache, 7 of the 9 s of Sponza's first reading, and the list is all that was left to ask it for. The rules are the cache's
  own, as it was found to list (`tools/probe_cl_surface_list.py` holds the one against the other, field by field). A mesh has
  a surface for each material, part and selection set a group mask names (`scene_meshes.splitting`); a mask for several items
  goes by the first of them. A mesh's surfaces come by their tags, where Modo has them by where the names of their materials
  lie in its memory, another order each time it is started.
- **What renders is what Modo's own renderer shows** (`host.render_visible`, lights included): an item's own *Render* where it
  says something, for that item alone and not for what is under it; else what a Group it is in says there, the first in the
  Groups list where several do, and a Group in a Group as the one it is in; else the item's own *Visible*, and at Default
  whether anything above it is set to *No (Hide Children)*. A Group's *Visible* is for the viewports. Held against Modo's
  pictures in 728 cases by `tools/probe_cl_rendered.py`. Polygons that are hidden (*Hide*, which marks them) or render hidden
  (*Render Hide Selected*, a tag saved with the scene) are left out of a mesh read straight, as the cache leaves them out, and
  change nothing beside them (`hidden.h`).
- **What the list does not cover is left to the cache** (`MR_geometry_snapshot_but`): replicators, Scene Proxies, fur, meshes
  not read straight, an item of a kind not known to make no surface, a scene in which one of Modo's Hide commands was run
  (they change no channel, `changes.hiding`). A mesh the cache lists otherwise than it was read, by its tags or by its box, or
  under a displacement layer, is loaded from it instead, so what the kit does not foresee there costs time and not a wrong
  picture. Meshes a displacement layer may reach, going by the masks it is in and the tags they bear, are left to the cache
  from the start. A layer that is off, or in a mask that is, displaces nothing.
- **An edited mesh** is read the same way. Where its surfaces are those it had, and every mesh and instance was found to
  stand with its item, nothing is listed at all: the items say where each stands now. Else the list is made anew with the
  other meshes kept, and it names those of them that have to be read again as well: where a mask was made for a tag of
  theirs, or a texture asks for a UV map they came without. A replicator's copies stand on a mesh's points and with no item,
  so a scene with a replicator asks the cache for its places again.

Reading on many threads asks more of Modo than its render cache does. No scene is known to end Modo by it, but one that
did would do so each time it is opened. So a file says that a reading is under way (`unfinished.py`); where Modo is gone
before it ends, that scene is read by the render cache alone from then on, and after a second such scene every scene is,
until the adapter is another. Report a Problem says so. `MOONRAY_MODO_STRAIGHT_MESHES=0` reads every scene so, `1` none;
`MOONRAY_MODO_SURFACE_LIST=0` has the cache list the surfaces always.

**What a whole reading is at is said in the MoonRay Terminal** (`scene_steps.py`), a line for each step as it begins, and at the
end how long it all took and which steps took most of it. Modo's thread is busy meanwhile, and no timer comes round: so the
Terminal's window, where it is open, is painted there and then with each line. Nothing else of Modo's runs in between. What goes on
beside Modo is said too: a scene that is compressed and kept, and what is read ahead while Modo opens one.

### Motion blur: moments between the shutter's ends

A reading asks Modo for each part twice more than the frame: where it stands as the shutter opens and as it closes. An
engine turns it from one to the other the shorter way round, which is wrong for a propeller three quarters of a turn on, for
one a whole turn on (it stands still), for what speeds up on the way, and for what flies along a curve. For XPU2 and
MoonLightIPR the kit reads more (`motion_steps.py`), where it has to:

- **One question finds the parts that need it.** Each part whose ends differ is asked for once more, at 29 % of the shutter,
  a share at which no whole number of turns looks like none. If either engine's own way between the ends leads anywhere else,
  or misses where the part stands at the frame, by more than a hundredth of its size or of its way, it needs its moments. The
  two engines go different ways: XPU2 turns a part about the point that moves least, MoonLightIPR goes by way of the frame's
  place.
- **As many moments as the camera's Rotation Motion Keys,** spread evenly over the shutter, and more where a part would turn
  further than 12 degrees from one to the next. They are world matrices as Modo has them (`WorldMatrix` at that time), so
  expressions, rigs and paths are in them.
- **They travel beside the two ends,** which stay as they were for MoonRay: in the scene file as a `UserData` that MoonRay does
  not look at, `/modo/xpu2/motion` and the geometry's name; in MoonLightIPR's scene after each placement.
- **Not covered:** a part that stands in the same place as the shutter opens, at the frame and as it closes is taken to stand
  still, as one that turns exactly twice in the shutter does. Asking for every still item of a scene as well would cost more
  than it is worth. What is evaluated point by point (a rig's skin, copies Modo's replicators place) keeps its two ends.

### Keeping meshes between readings

`MR_mesh_digest` fingerprints a mesh: its points, its polygons (kind, corners, every tag) and the values of every map,
on points, corners and edges. The kit's geometry cache (`geometry_cache.py`) keeps surfaces on disk from earlier
readings and takes one again only while its mesh still digests the same, so an unchanged mesh is not evaluated again.
`MR_mesh_digests` takes the fingerprints of all of a scene's meshes in one call, several meshes at a time, and counts
what each one's polygons are, so that nothing walks them again to look for curves. A car of 213 meshes and 11.7 million
points is looked over in 1.3 to 3.3 s, where it took 8 to 15 one mesh after another.

### While Modo opens a scene

Modo opens a scene on one thread, a 374 MB one for 37 s, and tells the kit's scene listener only at the end. A command
listener hears of `scene.open` as it begins (`opening.py`), with the file's name. From then on a thread of the kit's own
takes the file's digest, which a kept reading is found by, and reads the reading last kept for that file through once, at
the disk's lowest priority, so that Windows holds it in memory by the time the first preview asks for it. Then comes what
a renderer read from the disk when it last started on that scene.

Once Windows has a scene's files in memory a start takes no time over them to speak of. After a restart of the computer they
come from the disk, and a hard disk takes a hundredth of a second to look for each piece. So `read_ahead.py` lists what a
start waits for, in the order of what each second of reading saves it, and the adapter reads the list in one call
(`read_ahead.cpp`, `MR_read_ahead`), each file no further than it is needed:

- **XPU2's compiled programs.** The graphics driver keeps them in one file, `optix7cache.db`, with those of every release
  before, and reads a program of 50 MB in pieces of 64 KB. The adapter follows the file's own lists (it is an SQLite file)
  to the programs used within a day of the last one: 200 MB of 756, in a few long runs.
- **The textures' ends.** A `.tx` holds its picture at every size, the full one first. A renderer opens it by going from the
  directory of one size to the next, through the whole file: 0.24 s a texture on a hard disk, one texture after another.
  What realtime reads, the sizes up to 1024 pixels, is the file's last tenth or less (163 MB of the 2.5 GB of Sponza's 92),
  read in one go with the directories before it.
- **XPU2's other files**, as it noted them: its program, the lights' pictures, and the tessellations it kept, which it packs:
  the AC Cobra's take 313 MB instead of 806, and are unpacked by several threads as they are read.
- **The larger sizes of the textures**, which a render may want.

The textures are noted beside the scene file's other notes whenever a renderer is started on the scene, and MoonLightIPR's
images, packed meshes and kernels where it is the one; a scene saved under another name takes its notes along. A renderer
started before the list is read through, or on a scene with nothing noted, has the rest of what it waits for read beside it
at the disk's usual priority. Nothing is kept by the kit: the bytes are read and let go of, no more than 6 GB of them or a
third of the memory free. `MOONRAY_MODO_READ_AHEAD=0` has none read, for comparisons.

### The same numbers either way

Some exports duplicate work the kit's Python can also do, such as a texture layer's UV transform and the binary
scene's number encoding (`rows_math.cpp`). They do it in the same order of operations as the Python, built without
fused multiply-adds, so a scene written with the adapter is byte for byte the scene written without it. Every cache and
digest stays valid whichever path made it, and tests can compare the two exactly.

Writing a scene, the adapter also looks a mesh's numbers over (corners within its points, normals that are numbers) and
puts the lists into the memory XPU2 reads them from, on several threads and with Python's lock let go (`MR_join`,
`rows.together`). A list of floats goes there from the reading itself (`rdlb.Held`): it is not copied on the way, and is
named in the scene's text by the mark the adapter made of it as it read the mesh.

### What is kept, and for how long

An unchanged mesh comes back from a reading as the same lists, and what was worked out for them is found by those very
lists: their encodings and fingerprints, an n-gon's cut, repaired normals, rounded edges (`serialization.small`, `array`
and `ByLists`). A scene read whole again brings other lists of the same numbers: smoothed normals and lighter meshes are
found by what the lists hold (`ByContent`). Such an answer holds its lists weakly, so an edited mesh's earlier numbers go as
soon as the reading that had them does, and take their answers along.

A plain Python list cannot be held so. What is kept by a mesh's face tags or its instances' IDs is left behind once a newer
reading no longer has them and they add up (`face_tags.prune`), what is worked out from an evaluated reading's lists after
one more reading (`evaluated._new_round`), and all of it when the scene closes (`evaluated.forget`).

A new store that holds a mesh's lists belongs to one of these. `LetGo` in `tests/test_writer_rows.py` writes a scene after
each of several edits, marked as a followed preview is (`_geometry_revision`, without which nothing is kept), and looks for
what is still there.

Modo keeps something of its own as well. Once a mesh's surface was asked for its groups (`BinCount`, which `Mesh::prepare`
asks before the first normal, and must), some 24 bytes a polygon stay behind for that version of the mesh until the scene
closes, whatever the kit lets go. In Modo's window that is lost in what its undo and its views take.

### Versions and fallbacks

The kit never assumes which adapter it has:

- Before calling an export, Python looks it up. A missing one means an older adapter, and the kit takes its Python path
  or an older export, which every feature has; the notices say when the adapter is why something is slower or left out.
- Where an export's meaning changes, it carries a version export (for example `MR_environment_projections_version`),
  and the kit checks the number before trusting the result.
- Staged builds are recorded by hash, so a test or a bug report can say exactly which adapter was running.

### Drawing in the viewport

The Ocean Plane's waves and a VDB's outline are drawn in Modo's own viewport by the adapter. The kit loads the data once
under a name (`MR_ocean_preview_load`), and on each redraw passes Modo's stroke-drawing object to
`MR_ocean_preview_draw`, which only borrows it for that call. Points get sparser with distance and stop past a set
range, so a sea to the horizon costs the same to draw as a small one.

### What it was built around

- An external-render adapter for Modo's PView was built first and removed in 0.3.50: Modo would not show an external
  renderer's pixels there. The preview is the kit's own Qt panel.
- Everything about a reading comes from that reading's one render cache; a second cache made to ask one question
  crashed Modo at quit on scenes with proxies.
- Whatever is kept between calls is released in `cleanup()`, before Modo's services go.
