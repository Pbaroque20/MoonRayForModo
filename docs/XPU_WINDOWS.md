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

Choose **System Preferences > MoonRay > XPU > XPU scheduling**. The kit
remembers this preference on the current machine. A change takes effect on
the next native XPU render, restarting the persistent renderer if needed.
The Render Log identifies the selected schedule.

In **Render Settings > System > Bucket Order**, **Auto (scheduler default)**
chooses Morton for Linux XPU and Spiral square for Windows XPU and CPU.
The kit resolves Auto when writing progressive and checkpoint scene settings.
Changing the schedule leaves saved choices and keyed channel values alone.
The nine existing channel indices stay in place. Auto is the new index 9.

Older kits sometimes saved Spiral square when editing another render setting.
Those scenes are indistinguishable from an explicit choice of Spiral square,
so they keep that order until you select Auto. With Auto, an RDL import
keeps any authored progressive and checkpoint orders independently. A
manual Bucket Order selection overrides both.

| Interactive XPU | Windows (default) | Linux |
| --- | --- | --- |
| Native tiles | 8×8 pixels | 8×8 pixels |
| Scheduling | Groups tiles in 32, 64, 128 or 256 px buckets. Important Parts First can prioritize fine-pass tiles. | [Upstream tile order](https://github.com/OpenMoonRay/moonray/blob/eef67ae992b5037943a7716cca96ed443c36dcec/lib/rendering/rndr/TileScheduler.cc). Bucket Size and Important Parts First do not affect dispatch. |
| Activity | Samples currently occupied worker tiles about every 16.7 ms, independently of the image. | Collects all tiles touched since the previous activity update. |
| First indicators | Eligible immediately, including before the first beauty image. | Hidden until fewer than 10% of scheduled tiles were touched in an update. |
| Fade | Time-based, with a 120 ms rise and a 450 ms fade. | Four brightness levels advanced by successive tile reports. |
| Beauty preview | Latest completed pass, once its queues have drained. | The kit previews settled tiles up to twice per second by default. |

For command-line runs set `MOONRAY_MODO_XPU_SCHEDULING` to `windows` or
`linux`. Only `linux` selects native traversal. Windows batch groups the
scene's traversal by Bucket Size. Linux batch uses Morton order. Checkpoint
rendering uses the checkpoint order with the selected grouping. CPU keeps
its grouped order. XPU2 retains its scheduler and separate GPU indicators.

### Linux XPU preview updates

**System Preferences > MoonRay > Source Overrides > Linux XPU preview
updates** controls how often the viewer receives a beauty image when
**MoonRay > XPU > XPU scheduling** is set to **Linux**.

| Setting | Image updates | Persistent session environment |
| --- | --- | --- |
| Scene FPS | Follow the scene frame rate (24 fps fallback). | Both flags set to 0 |
| Progressive (2 fps, kit default) | Show the first available image, then refresh at most twice per second as samples arrive. | `MOONRAY_MODO_LINUX_XPU_LIMIT_PREVIEWS=1` |
| Completed passes only | Show images published at native queue drains. This can mean only the first preview and final result. | `MOONRAY_MODO_LINUX_XPU_COMPLETED_ONLY=1` |

The kit selects Progressive (2 fps) when there is no saved choice. This
only affects Linux XPU previews. Windows remains the default scheduler.
The old completed-pass checkbox maps to Progressive (2 fps) when enabled
and Scene FPS when disabled. An explicit choice in the menu takes priority.
A native process started directly without the kit or either flag still
uses Scene FPS. The completed-only flag takes priority if both flags are 1.

Changing the selection restarts an existing Linux XPU process on the next
submission. The Render Log reports the active policy. Limiting image updates
leaves the scene's tile activity cadence and progress reporting in place.
View changes, held images and the final image bypass the limit. Windows
scheduling, CPU, XPU2 and other render outputs are unaffected.

Linux releases native passes together after the first pass unless extra
boundaries are needed, for example for display filters. The last completed
preview and the final image can arrive together. Progressive (2 fps) reads
settled tiles between these boundaries without adding queue drains.

To time the effect, run the following commands in the project root with
an idle GPU and fresh output directories.

~~~powershell
python tools/check_xpu_progressive.py runtime/xpu-scheduling-choice test-results/linux-limited-check sphere --linux-limited --verify --camera --buckets --samples 5 --width 512 --height 512
python tools/benchmark_xpu_previews.py runtime/xpu-scheduling-choice test-results/linux-limited-bench --compare limited completed --blocks 1
python tools/check_xpu_progressive.py runtime/xpu-scheduling-choice test-results/linux-pass-check sphere --linux-completed-only --verify --camera --buckets --samples 4
python tools/benchmark_xpu_previews.py runtime/xpu-scheduling-choice test-results/linux-preview-bench --width 768 --height 768 --samples 3 --blocks 2
~~~

The preview check saves image arrival times in `preview-times.json` and
checks for changing intermediate images on longer sphere renders.
The benchmark compares Scene FPS with Completed passes only by default.
Use `--compare` to choose two of `periodic`, `limited` and `completed`.
It runs one excluded warm-up and four trials per block,
alternating ABBA and BAAB. It fixes Morton order, 24 fps and uniform
sampling. The sample argument is the square root of samples per pixel.
The reader acknowledges every shared RGB image and collects tile reports.
It skips intermediate PFM writes and pixel scans during timing. Each
trial uses a fresh native process, without the Modo UI. `trials.json`
records individual runs. `summary.json` compares median renderer MCRT
time and elapsed time to the final output notification.

On the i7-4930K AVX host, with eight threads and nine uniform samples
per pixel, these were the medians from 2026-12-19. Each pair of columns
lists Scene FPS first and Completed passes only second.

| RDL example | Trials per mode | MCRT (s) | Elapsed (s) | Images received |
| --- | ---: | ---: | ---: | ---: |
| sphere, 768 by 768 | 4 | 6.912 / 6.458 | 9.154 / 8.679 | 167 / 3 |
| box, 416 by 520 | 2 | 12.265 / 12.242 | 14.410 / 14.397 | 295 / 3 |

The reduction in elapsed time was 5.2% on the sphere. The box difference
was within run-to-run variation. Final EXRs varied slightly across runs.
In the first four trials of each scene, differences across policies were
comparable to repeat renders under one policy. These tests isolate the cost
of periodic shared-image updates on this machine. They do not measure
Modo's viewport repaint cost or predict a speedup for another scene.

In a separate AVX check of the staged kit on the 768 by 768 sphere,
two timed runs per policy gave median elapsed times of 8.45 s with
Progressive (2 fps) and 8.98 s with Completed passes only. They delivered
13 and 3 images respectively. The small trial count does not establish a
speed advantage. A separate 512 by 512 sphere check at 25 samples per
pixel delivered 18 successive images with 17 changes over 8.8 s. All
18 passed the interior black-pixel check. Moving the camera off the
sphere cleared the previous view.

### Progressive image safety

Both modes start from a drained pass. Sample weights can reach the film
before lighting, leaving temporary black wedges around active tiles.
Windows releases one progressive pass at a time and publishes an immutable
beauty buffer after the workers finish. A slow reader can skip intermediate
passes. A worker report alone never causes the viewer to read the live film.

Linux keeps the upstream pass release rules. With Scene FPS or Progressive
(2 fps), the session checks each tile's outstanding work and generation around a film
copy. It reuses the last complete tile if work was pending or the tile
changed during the copy. This covers primary and secondary rays, shadow
and presence queries, and radiance through delivery to the film.

Neither path rejects legitimately black pixels by brightness. The final
image and EXR use the full film. A camera change starts a fresh history.
These rules also apply when RealTime uses native XPU.

### XPU tile progress

**Show Buckets** enables the overlay. **Show Worker Tiles** switches between
individual 8×8 tiles and their grouped outlines without changing dispatch.
Windows worker and bucket outlines reach 100% opacity. Linux peaks at 20%.
Both use thin blue (#a9cdf2) edges. Adjacent tiles share one physical display
pixel at the brighter opacity, including corners.

Windows sends each occupied-worker sample as one `@@MODO_XPU_WORKERS`
packet. The viewer holds worker tiles for 120 ms and grouped buckets for
700 ms after the last sighting before fading. Revisits resume from the
displayed brightness. A 16 ms Qt timer repaints between reports. Slow
redraws can extend the fade so transitions remain visible.

Linux follows [RenderGui::showTileProgress](https://github.com/OpenMoonRay/moonray_gui/blob/c16b83d304046442138486d278ea475365e6b72c/cmd/moonray_gui/RenderGui.cc#L859).
The viewer collects `@@MODO_XPU_TILES` chunks until a packet shorter than
512 tiles ends the update. An empty packet terminates an exact multiple.
Each complete report, including an empty update, advances the four alpha
levels (51, 23, 15, 8 out of 255). A revisit returns to the brightest level.
Command-line batch reports activity independently of image updates.

Run these commands from the project root using new output directories.

```powershell
python tools/check_xpu_progressive.py runtime/xpu-scheduling-choice test-results/preview sphere box sphere2 rectangle --verify
python tools/check_xpu_progressive.py runtime/xpu-scheduling-choice test-results/preview curves multi-level-instances --width 320 --height 400 --samples 3
python tools/check_xpu_progressive.py runtime/xpu-scheduling-choice test-results/camera sphere --samples 3 --camera --verify --buckets
python tools/check_xpu_progressive.py runtime/xpu-scheduling-choice test-results/windows-order sphere --bottom-up --verify --scheduling windows
python tools/check_xpu_progressive.py runtime/xpu-scheduling-choice test-results/linux-order sphere --bottom-up --verify --scheduling linux
```

The harness records shared-memory images, the render log and EXR. With
`--buckets` it verifies bounds, duplicates and the expected report type.
Windows checks occupied-worker samples independently of the beauty and
traces completed pass revisions with `MOONRAY_MODO_TRACE_PASSES=1`. Linux
checks the initial coverage threshold and complete history packets paired
with images. CPU modes retain paired bucket and worker reports. The sphere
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
