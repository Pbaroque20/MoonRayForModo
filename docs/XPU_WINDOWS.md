# Native Windows XPU (0.2.1 development)

> **Added in 0.3.50.1.** A GPU render with many outputs has four times the room it had for what each ray owes them (`MOONRAY_MODO_CL1_POOL_SCALE`, 1 to 8, default 4; `patches/native-windows/cl1-pool-scale.patch`), and if that still fills, the preview begins the render again on the CPU and says so. The rest of this page is the record of the XPU port as it was made.
>
> **Since 0.5** previews that would render on the GPU go to XPU2 by default. MoonRay XPU, which this page describes, stays selectable in **Preferences > MoonRay > XPU2 > Rendering engine**.

MoonRay XPU runs ray intersections on an NVIDIA CUDA/OptiX GPU and shading on the
CPU. It is a hybrid mode; CPU AVX compatibility remains relevant. This integration
uses the existing material, geometry, texture, AOV and preview pipeline.

On the Render item's MoonRay tab, in its System group, choose **Rendering Mode >
XPU**. Vector and Scalar remain selectable. New scenes start in Auto, which
renders on the graphics card first where the runtime has its GPU program.
Store render settings in scene to preserve the selection. Preview and animation
use the same choice. Completion reports XPU active or a CPU fallback; Render Log
contains device identification, memory use and GPU ray utilization.

The GPU needs enough VRAM for acceleration structures and ray buffers. MoonRay
may fall back to CPU if GPU setup fails or runs out of memory. XPU inherits vector
mode limitations; upstream also documents limits on round Bezier curves and more
than two motion samples. Performance depends on scene size and workload. A small
preview can be slower because GPU setup has a fixed cost. No speedup is promised.

## Building locally

1. Run `python tools/setup_xpu.py` to fetch pinned official NVIDIA components into
   the project. Archive SHA-256 checksums and the OptiX revision are recorded in
   `patches/native-windows/xpu-sources.json`. No system driver is installed.
2. Run `python tools/apply_feature_patches.py` on the prepared source checkout.
3. Run `python tools/build_native.py --renderer --dsos --xpu --isa both`.
4. Run `python tools/stage_runtime.py --xpu --isa both --destination runtime/progressive-xpu`.
5. Run `python tools/check_xpu_render.py runtime/progressive-xpu` to check GPU utilization.
   For an AVX-only build, pass `--isa avx` to both build and staging.

## Progressive XPU and RealTime

The XPU runtime uses MoonRay's original [tile scheduler](https://github.com/OpenMoonRay/moonray/blob/eef67ae992b5037943a7716cca96ed443c36dcec/lib/rendering/rndr/TileScheduler.cc)
and work queue. The progressive loop releases the remaining passes after the
initial pass according to the upstream display-filter rules. Interactive
rendering uses the scene's progressive order. Batch uses Morton and checkpoint
rendering follows its own scene settings. Bucket Size and Important Parts First
leave XPU dispatch unchanged. CPU rendering keeps its grouped order.

The first drained pass seeds a clean preview. A sample weight can arrive
before its lighting, so the XPU session tracks outstanding work for each
8x8 film tile. This covers primary and secondary rays, shadow and presence
queries, and radiance until the film receives it. The session checks both
the outstanding count and the tile generation around each film snapshot.
It reuses the last complete tile if work was pending or a new pass touched
the tile during the copy. Legitimately black tiles can update as soon as
their work finishes. No pass barrier or brightness threshold is needed.

The completed frame and EXR use the full film. A camera change starts a fresh
history. This also applies when RealTime uses the XPU session.

### XPU tile progress

**Show Buckets** and **Show Worker Tiles** display the 8x8 film tiles that
submitted primary rays. The [upstream GUI](https://github.com/OpenMoonRay/moonray_gui/blob/c16b83d304046442138486d278ea475365e6b72c/cmd/moonray_gui/RenderGui.cc#L859)
reads this activity once per displayed snapshot. The XPU session follows
that cadence (scene FPS with a 24 fps fallback and 1 ms tolerance). It begins
drawing when fewer than 10% of scheduled tiles are active. Each update ends
with a packet shorter than 512 tiles, including an empty packet for an exact
multiple. The viewer waits for that packet before showing any new outlines.

The Modo viewer eases blue outlines (#a9cdf2) toward 20% opacity over 120 ms.
It offsets large batches of new outlines in report order by up to 36 ms to
avoid a simultaneous flash. Worker tiles begin fading 160 ms after the last
activity and grouped buckets after 200 ms. Both ease out over 180 ms.
Revisits resume at the displayed brightness. A 16 ms Qt timer requests
repaints between reports. A full transition needs at least six paints, so
a slow redraw can extend these times. Each edge is one physical display
pixel wide at any zoom. Adjacent tiles share an edge at the brighter of
their two opacities, including corners. The viewer composites these lines
once over the image. Scheduling and saved images are unchanged.

With **Show Worker Tiles** off, Bucket Size groups outlines for display only.
Command-line batch has no intermediate beauty transport, so it still reports
activity separately. XPU2 keeps its separate worker and GPU indicators.

Run these commands from the project root using new output directories.

```powershell
python tools/check_xpu_progressive.py runtime/progressive-xpu test-results/preview sphere box sphere2 rectangle --verify
python tools/check_xpu_progressive.py runtime/progressive-xpu test-results/preview curves multi-level-instances --width 320 --height 400 --samples 3
python tools/check_xpu_progressive.py runtime/progressive-xpu test-results/camera sphere --samples 3 --camera --verify --buckets
python tools/check_xpu_progressive.py runtime/progressive-xpu test-results/bottom-up sphere --bottom-up --verify
```

The harness records the shared-memory frames, render log and EXR. With
`--buckets` it checks the initial coverage threshold, tile bounds, duplicate
tiles and complete packets paired with images. Each row in `buckets.json` records elapsed
milliseconds, generation, snapshot number and distinct tile count. CPU-only
modes retain their paired bucket and worker reports. The sphere
check counts black or invalid red-channel values inside a lit rectangle on the
yellow sphere. The camera test moves the sphere out of view in the same session
and checks for a genuinely black image. The rectangle example intentionally
assigns a different `displayColor` to each of its two triangles.

## Incremental builds

Each ISA has a build directory shared by CPU and XPU configurations. Omitting
`--xpu` reconfigures the build for CPU. Staging checks for matching modes and
requires a separate destination for an XPU runtime.

CUDA 12.8 NVRTC compiles the OptiX PTX program without requiring MSVC/nvcc as the
host compiler. Host C++ remains MinGW, using the CUDA runtime C ABI and the Windows
OptiX loader. Device-only standard-header shims cover the small set needed by the
upstream curve intersectors. IEEE infinity constants preserve their bit patterns.
OptiX 7.6 matches this pinned MoonRay source's API. The PTX target is compute 7.5;
the NVIDIA driver compiles it for the installed GPU. Windows driver capability
checks replace Linux /sys lookups. Statistics use a deterministic locale fallback.

Runtime staging includes cudart, the PTX program and applicable NVIDIA notices.
The NVIDIA components retain their own licenses; the plugin's Apache 2.0 license does
not relicense them. The upstream renderer remains Apache 2.0. Releases ship this runtime
as a ZIP beside the kit, and as a Modo package (.lpk).

Reference: https://docs.openmoonray.org/user-reference/execution-modes/

## Local check, October 1, 2026

The 128 x 128 standalone fixture completed on the RTX 3090 (driver 580.97),
with no CPU fallback. GPU bundled intersection utilization was 99.90%; GPU
occlusion utilization was 100.00%. The float EXR had finite, nonblack RGB pixels,
with no NaN or infinity values. The first attempt exposed a statistics-locale
crash after rendering; the rebuilt runtime passed after fixing that fallback.
This checks basic XPU execution, not full-scene parity or a performance benchmark.
Modo scene/UI interaction and broader scene coverage remain untested.
