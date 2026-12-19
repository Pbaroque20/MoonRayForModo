# Native Windows AVX2 and AVX builds

The paired runtime keeps the AVX fallback at its root with AVX2 in `avx2/`.
Point Modo at the root. On first use, the kit asks Windows whether the
processor and OS support AVX2. It saves AVX2 when supported and AVX otherwise.
Change **CPU instruction set** under **System > Preferences > MoonRay >
General > Processor**. The choice applies across scenes starting with the
next render.

The kit checks the staged files and XPU compatibility before using AVX2.
If only the root runtime is available, the kit can still render with AVX.
On an AVX-only machine, selecting AVX2 silently returns the setting to AVX.
A Windows loader failure or illegal instruction in the AVX2 renderer also
silently retries the same job with AVX and saves AVX. That setting survives
restarts until you choose AVX2 again on supported hardware. It leaves the
rendering mode unchanged. Scene and GPU errors still appear as usual.

Package for Render includes both variants and checks the destination processor
before rendering. Launching the root `moonray.exe` directly always runs AVX.

## XPU2 in Modo

The same General preference selects the CPU build for XPU2 previews, XPU2 RT
(including Rhea) and XPU2 animation sessions. Changing it restarts an active
session on the next render, even with an AVX-only MoonRay runtime. This leaves
device selection, GPU programs and sampling settings alone.

The [XPU2 session builder](../xpu2/interactive/BUILDING.md) puts both versions
in one `runtime-xpu2` folder. A missing or mismatched AVX2 pair uses the AVX
executable. A Windows loader or illegal-instruction failure in an AVX2 session
retries the latest scene in XPU2 on AVX and saves the preference. A scene that
XPU2 cannot render still follows its usual fallback to MoonRay.

## Earlier AVX validation on the Core i7-4930K

The complete CPU renderer executable and its upstream shader DSOs compile and
link. Real scalar and vectorized renders pass on this AVX1-only CPU, with varied
image pixels and successful process exits. An invalid output path fails promptly.
Seven native component tests pass. Real Qt process cancellation, replacement
rendering, image delivery and temporary-file cleanup pass.

`native-port/moonshine/CMakeLists.txt` builds the real Moonshine DwaBaseMaterial
and its interpolation, projection, glitter and material libraries with the same
ISA flags as the rest of the build. Generated ISPC headers are staged explicitly
for Windows. The Moonshine changes are separate feature patches under
`patches/native-windows/features`.

Original adapter DSOs add ordered texture blending, tangent normal/bump evaluation
and the NormalMap interface needed by Moonshine. Before installing a new build,
run `validate_surface_updates.py` and `validate_glass.py --moonshine` in addition
to the existing renderer/glass checks. The installer checks these shader hashes.

The kit is installed under `%APPDATA%/Luxology/Kits/MoonRayForModo`.
The exact `C:/Program Files/Modo16.1v9/modo/modo.exe` opened its visible preview.
A real mesh move automatically produced a different rendered image. The test
uses a native Modo transform command because direct channel writes from a timer
are outside Modo's required edit context.

Evidence:
- `build/native-renderer-avx/{configure,compile,test}.log`
- `runtime/native-avx/validated-render.json`
- `test-results/live-process/report.json`
- `test-results/live-preview/report.json`

These are focused smoke and component tests, not the full upstream regression
suite or production scene-parity validation. The Modo scene translator remains
limited; see README. This is a Custom View integration, not an F9 renderer.

## Build and install

Run from this project with a Python 3.9+ interpreter. The installed Modo launcher
is `C:/Program Files/Modo16.1v9/modo/resrc/python3kit/extra64/modopython.bat`.

1. `tools/prepare_renderer.py` prepares project-local source dependencies.
   Apply the series with `python tools/apply_feature_patches.py` on an existing checkout.
2. `tools/build_native.py --renderer --dsos` configures, builds and tests.
   Use `--build-only` for incremental builds; Ninja regenerates when needed.
   `MOONRAY_BUILD_JOBS` overrides the default eight jobs.
   `--skip-tests` explicitly builds without running tests; this does not validate
   a release. See `CPU_FEATURE_CANDIDATE.md` for the separate development-install
   route used when the user requests installation while keeping tests deferred.
3. `tools/stage_runtime.py` stages native binaries and recursively resolved DLL
   imports under `runtime/native-avx`, with source paths and SHA-256 checksums.
   Both scripts default to `--isa both` on AVX2 hosts and `--isa avx` on older
   machines. Use `--isa both` explicitly to cross-build the pair. Staging
   `--isa avx2` alone requires a matching AVX root. Restaging AVX invalidates
   the fast sibling until it is staged again.
   Cross-building on AVX skips the optional JSON exporter that loads target
   DSOs and skips AVX2 tests. Run `python tools/test_native.py --isa avx2` on
   compatible hardware before shipping. See [XPU_WINDOWS.md](XPU_WINDOWS.md) for CUDA/OptiX builds.
4. `tools/validate_renderer.py` checks scalar and vectorized images and failure
   cleanup. It creates the validation marker only on full success.
5. `tools/validate_live_process.py` runs the real Qt process lifecycle check.
6. With Modo closed, `tools/install_moonlightipr.py` installs this kit, backs up any
   prior copy of it, and moves files the repository no longer has into the backup.
7. `tools/launch_installed_probe.py` opens the exact Modo 16.1v9 executable and
   creates a separate test scene for the live-edit check.

`tools/test_native.py` reruns built native component tests without rebuilding.
The build driver changes PATH only for child processes and records build logs.
The scene-only build uses `--scene` and a separate build directory.

## AVX and Windows implementation

The AVX2 build uses GCC `-march=core-avx2` and ISPC `avx2-i32x8`. The
fallback uses `-march=ivybridge -mno-avx2 -mno-fma` and ISPC `avx1-i32x8`.
Both keep eight lanes and use `-ffp-contract=off` for C++.
The project-local UCRT64
toolchain is under `toolchain/msys64`; MSYS2 supplies build tools only.

Port changes cover aligned allocation/free, Windows paths and loader handling,
endian conversion, fixed-width 64-bit scene serialization, Lua binary bytecode,
thread affinity, native NUMA allocation, address-based wait/notify, monotonic
time, process statistics, file-change polling and checkpoint file operations.

C++/ISPC shading objects share a Windows DLL; ray tracing, PBR and render-control
objects share another to resolve dependencies without Unix dynamic lookup.
Native sampling tables use COFF objects. Generated shader headers and proxy
import libraries have explicit build paths.

The Win64 ISPC mask ABI passes an explicitly 32-byte-aligned mask pointer.
GCC's implicit by-reference vector argument otherwise used a 16-byte-aligned
temporary, which faulted on an ISPC aligned AVX load. The native mask probe and
real vectorized render verify this fix.

Framebuffer ownership retains the aligned deleter when constructing shared
storage. Render shutdown releases and joins worker services before Windows DLL
detach, including failure paths. These fixes are covered by allocation and real
render/failed-output checks.

The official ISPC print runtime is compiled with Clang. The stack-probe adapter
delegates to the real GNU Windows guard-page probe; a component test checks
register and stack preservation. `tools/repair_ispc_cmake.py` fixes the local
CMake GNU archive rule; `tools/ispc_launcher.py` repairs dependency-path escaping
for directories containing spaces.

The Windows affinity implementation supports one processor group (up to 64
logical processors). Unicode path parity and checkpoint/interruption end-to-end
behavior are not fully validated. Optional Unix farm allocation, shared-memory
farm transport, telnet debugging and Athena telemetry are excluded. Local
rendering statistics remain enabled.

## Source preservation and distribution

`patches/native-windows/sources.json` records source URLs, pinned commits and
base patch checksums. `installed-packages.txt` records dependency versions.
Each repository's base patch holds the Windows build. Every change of the
plugin's own, the MoonRay Source Overrides and the rest, is a patch of its own
in `features/`, applied after the bases in `features/series.json`'s order.
`tools/apply_feature_patches.py` applies them to the pinned clean revisions, or
those a checkout lacks. `tools/export_native_patches.py` records the commits and
checks that the source checkouts are exactly their patches; a new change goes
into a feature patch. Do not also apply `configurable-x86-isa.patch`, which
overlaps them.

The local package cache retains dependency downloads. Rolling package repositories
may not supply identical versions later. A fresh-machine bootstrap and
cross-machine deployment remain unverified. Local staging records 315 native
binaries; its manifest is in `runtime/native-avx/build-manifest.json`.

The glass adapter is maintained in `native-port/materials/ModoGlass`, with C++
and AVX ISPC implementations using MoonRay's coupled dielectric BSDFs. The
`moonray_desktop_renderer` target builds it and its proxy; `stage_runtime.py`
includes both. Run `validate_glass.py` after staging and before installing the
kit. Installation checks the validated glass module hashes as well as the renderer.

## Earlier community runtime

The downloaded community Windows runtime crashed at an AVX2 integer instruction
inside `rendering_pbr.dll`, including in scalar mode. It is not used by the new
installed kit. Earlier failure reports are retained separately from the
successful source-build reports.

Sources: [MoonRay](https://github.com/OpenMoonRay/openmoonray),
[ISPC v1.31.0](https://github.com/ispc/ispc/tree/v1.31.0),
[MSYS2](https://www.msys2.org/).
