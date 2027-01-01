// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The asynchronous renderer's GPU lane, host side (spec §10, §13).
//
// One CUDA stream carries everything in order: chunk uploads into the mailbox
// ring, launches, readbacks of each launch's state, and tile-cache updates.
// Two launches stay queued so the GPU never waits for the host, and the host
// never waits for the GPU: it polls events (ARC-01).
//
// Texture residency follows the memory rule: VRAM holds each texture's
// coarsest levels (those no larger than host_texture.h's residentSide()) for
// the session, and a bounded cache of the tiles of every larger level, the
// finest included, loaded on demand from host RAM (which reads them from their
// files as first sampled) and evicted least recently used. A sample that needs a tile that is not resident
// parks in the GPU's bounded queue, its tile is requested once, and a later
// launch runs it again on the GPU after the tile has landed (MEM-04, MEM-05).
// With partial shading such a sample is finished from the texture's next level
// up instead, kept apart in the provisional film, and rendered again in full by
// the CPU lane or by a later launch once the tile has landed (async_render.h).
#pragma once
#include "async_adaptive.h"
#include "async_gpu_abi.h"
#include "pose_abi.h"
#include "rhea_store_core.h"
#include "rhea_light_core.h"
#include "landing.h"
#include "aov_deep.h"
#include <chrono>
#include "gpu_lane.h"
#include "multi_device.h"
#include <psapi.h>
#include <condition_variable>
#include <cstdio>
#include <cstdlib>
#include <deque>
#include <functional>
#include <future>
#include <mutex>
#include <optional>
#include <set>
#include <stdexcept>
#include <thread>
#include <unordered_map>

namespace xpu2::interactive::async {

struct GpuOptions {
    bool profileChain = false;         // time the pass chain's stages on the device (a diagnostic)
    size_t fineBudget = 0;  // VRAM for fine-detail tiles (0: from the card's free memory and the scene's needs)
    U32 launchThreads = 1u << 16;      // fixed grid size of every render launch
    U32 maxChunksPerLaunch = 65536;    // (a coarse start's hold four samples each: RenderOptions::coarseFirst)
    U32 ringChunks = 1u << 18;         // mailbox ring capacity, in chunks: three launches' and more
    // Called as the programs compile: OptiX compile tasks done so far, and those known to remain.
    std::function<void(unsigned done, unsigned waiting)> compileProgress;
    // The program's map module (async_maps.cu), called by the material module's callables, and its light and lobe
    // modules (async_lights.cu, async_lobes.cu) and volume module (async_volumes.cu), called by the path tracer: a
    // program built in modules has them all.
    std::string mapsPtx, lightsPtx, lobesPtx, volumesPtx;
    // The volume module again with the volumes' map program in its march (XPU2_VOLUME_MAPS_MODULE): bound in place of
    // the plain one only for a scene with volumes whose maps the card runs.
    std::string volumeMapsPtx;
    // The DwaBase modules (async_dwa.cu, async_dwalobes.cu), called by the material module's callables.
    std::string dwaPtx, dwaLobesPtx;
    // The extras module (async_extras.cu): the camera's ray and the AOVs' accumulation, called by the path tracer.
    std::string extrasPtx;
    // The lens module (async_lens.cu): a VintageCamera's ray through its lens, in place of the extras module's camera for a
    // scene that has one, and compiled for the first such scene (GpuLane::programFor). None: the CPU renders those alone.
    std::string lensPtx;
    // Rhea's light alone (async_rhea.cu): a program of its own, linked to the others' modules (GpuLane::RheaLight). None: the
    // CPU shades it.
    std::string rheaPtx;
    // A mesh given another pose (async_pose.cu), plain CUDA kernels; empty: the processor works poses out and sends them.
    std::string posePtx;
    // A view drawn by Rhea on the card from its points' light on (async_step.cu, step_card.h), plain CUDA kernels too; empty: the processor draws it.
    std::string stepPtx;
    int device = 0;  // the graphics card, CUDA's numbering (multi_device.h)
    int lane = 0;    // its place among the lanes, the first 0 (multi_device.h's simulation switches)
    int node = -1;   // the NUMA node nearest the card, -1 where there is one or it is not known (gpu::cardNode)
};


// What the host learns when a launch has finished.
struct Completion {
    U64 chunks = 0, items = 0, parkedRun = 0, refinesRun = 0;
    U64 samples = 0;  // the samples of its chunks, as the host counted them at launch
    bool left = false;  // it left off before its end (GpuLane::leaveOff): fewer of them are done
    U32 errors = 0;
    double deviceSeconds = 0;  // the launch's own duration, timed on the GPU
};

// A CUDA event that records time, for measuring launches on the device itself:
// the host's view of a launch includes however late it noticed the completion.
struct TimingEvent {
    gpu::Driver& d;
    CUevent value = nullptr;
    explicit TimingEvent(gpu::Driver& driver) : d(driver) { gpu::Driver::check(d.cuEventCreate_p(&value, CU_EVENT_DEFAULT)); }
    ~TimingEvent() { if (value) d.cuEventDestroy_v2_p(value); }
    TimingEvent(const TimingEvent&) = delete;
};

// XPU2's own OptiX disk cache. OptiX's shared one (%LOCALAPPDATA%\NVIDIA\OptixCache) holds every OptiX program on the
// machine, other renderers' and MoonLightIPR's kernels among them, under one size limit, and lets the least recently used
// go past it: XPU2's programs (some 120 MB) could go, and an hour's compile with them (a tester, 2026-12-14: "OptiX's
// shader cache no longer holds XPU2's GPU programs"). Kept apart, %LOCALAPPDATA%\MoonRayForModo\xpu2-optix-cache, with
// room for 2 to 4 GB (XPU2's own older programs go first). OPTIX_CACHE_PATH and OPTIX_CACHE_MAXSIZE still rule, as OptiX
// has them. The shader marks name it (xpu2_session.cc shaderStamp).
inline std::string optixCacheFolder() {
    if (const char* chosen = std::getenv("OPTIX_CACHE_PATH"); chosen && *chosen) return chosen;
    const char* local = std::getenv("LOCALAPPDATA");
    return std::string(local ? local : ".") + "\\MoonRayForModo\\xpu2-optix-cache";
}

class GpuLane {
public:
    gpu::Driver driver;
    // The GPU program's modules: the path tracer's, then its callables' (material, maps, lights, lobes, volumes, DwaBase
    // resolve, DwaBase lobes, extras), and the mapped volume module (VolumeMapsModule, bound in place of the volume
    // module where a scene needs it).
    static constexpr int ModuleCount = 10;
    static constexpr int VolumeModule = 5, VolumeMapsModule = 9;

    // ptx renders every frame (async_gpu.cu: one program for uniform and adaptive frames); materialPtx, its material
    // module (async_material.cu: the material callables; none: the program shades materials itself);
    // chainPtx holds the adaptive pass chain's CUDA kernels (async_adaptive.cu;
    // none: adaptive passes are made on the host).
    explicit GpuLane(const std::string& ptx, const std::string& materialPtx = {}, const std::string& chainPtx = {},
                     GpuOptions options = {})
        : driver(options.device), options_(options) {
        if (options_.lensPtx.empty()) lensNever() = true;
        driver.deviceCap = 20ull << 30;
        {
            // The allocation cap: the card's own memory where it has more than that.
            size_t freeBytes = 0, totalBytes = 0;
            if (memoryInfo(freeBytes, totalBytes) && totalBytes > driver.deviceCap) driver.deviceCap = totalBytes;
        }
        driver.pinnedCap = 2ull << 30;
        {
            // Pinned (page-locked) host memory, the frame's readbacks and pictures: an eighth of the machine's, between
            // 2 and 8 GB (a fixed 2 GB refused his Dose preview: 1600 x 2000 with 26 outputs). Memory Windows cannot page
            // out: much more of it leaves the machine nothing to page to (a quarter, 16 GB, was the cap when a heavy
            // scene froze his machine).
            MEMORYSTATUSEX status{};
            status.dwLength = sizeof status;
            if (GlobalMemoryStatusEx(&status))
                driver.pinnedCap = std::clamp<size_t>(size_t(status.ullTotalPhys / 8), 2ull << 30, 8ull << 30);
        }
        try {
            ox(optixInit());
            OptixDeviceContextOptions context{};
            gpu::optixListen(context);
            ox(optixDeviceContextCreate(driver.context, &context, &optix_));
            // Its own disk cache (optixCacheFolder). Where that cannot be made OptiX turns its cache off, which would compile
            // for an hour at every start: OptiX's shared one again, as before.
            if (optixDeviceContextSetCacheLocation(optix_, optixCacheFolder().c_str()) == OPTIX_SUCCESS) {
                optixDeviceContextSetCacheDatabaseSizes(optix_, size_t(2) << 30, size_t(4) << 30);
            } else {
                std::printf("MoonRay XPU2: its shader cache could not be made in %s: OptiX's shared cache holds its programs\n",
                            optixCacheFolder().c_str());
                const char* local = std::getenv("LOCALAPPDATA");
                optixDeviceContextSetCacheLocation(optix_, (std::string(local ? local : ".") + "\\NVIDIA\\OptixCache").c_str());
                optixDeviceContextSetCacheEnabled(optix_, 1);
            }
            OptixModule modules[ModuleCount]{};
            const std::string* sources[ModuleCount] = {&ptx, &materialPtx, &options_.mapsPtx, &options_.lightsPtx, &options_.lobesPtx,
                                                       &options_.volumesPtx, &options_.dwaPtx, &options_.dwaLobesPtx, &options_.extrasPtx,
                                                       &options_.volumeMapsPtx};
            compileModules(sources, modules);
            programs_[0].create(*this, modules);
            program_ = &programs_[0];
            single_ = true;
            if (!chainPtx.empty()) {
                gpu::Driver::check(driver.cuModuleLoadData_p(&chain_.module, chainPtx.c_str()));
                gpu::Driver::check(driver.cuModuleGetFunction_p(&chain_.errors, chain_.module, "chainErrors"));
                gpu::Driver::check(driver.cuModuleGetFunction_p(&chain_.trees, chain_.module, "chainTrees"));
                gpu::Driver::check(driver.cuModuleGetFunction_p(&chain_.masks, chain_.module, "chainMasks"));
                gpu::Driver::check(driver.cuModuleGetFunction_p(&chain_.compact, chain_.module, "chainCompact"));
            }
            gpu::Driver::check(driver.cuStreamCreate_p(&stream_, CU_STREAM_NON_BLOCKING));

            for (auto& p : params_) {
                p.host = pinned(sizeof(LaunchParams));
                p.device = device(sizeof(LaunchParams));
                p.done = std::make_shared<gpu::Event>(driver);
            }
            for (auto& r : readbacks_) r.state = pinned(sizeof(DeviceState));
            ring_ = device(size_t(options_.ringChunks) * sizeof(Chunk));
            state_ = device(sizeof(DeviceState));
            for (auto& s : staging_) s = pinned(size_t(options_.maxChunksPerLaunch) * sizeof(Chunk));
            // Partial shading: each launch thread's mark, the provisional samples' ring (pinned: the host reads it
            // after a launch) and each launch slot's provisional samples to render again (pinned: the device reads them).
            // The launch width by the card: a power of two under the threads its multiprocessors hold at once (2^16 on
            // a 3090), never more than options_.launchThreads, so a card as large or larger launches as before and a
            // smaller one is as full. prepare narrows it further where the card has no room for its scratch.
            {
                CUdevice dev;
                gpu::Driver::check(driver.cuDeviceGet_p(&dev, driver.ordinal));
                int sms = 0, perSm = 0;
                if (driver.cuDeviceGetAttribute_p(&sms, CU_DEVICE_ATTRIBUTE_MULTIPROCESSOR_COUNT, dev) == CUDA_SUCCESS &&
                    driver.cuDeviceGetAttribute_p(&perSm, CU_DEVICE_ATTRIBUTE_MAX_THREADS_PER_MULTIPROCESSOR, dev) == CUDA_SUCCESS &&
                    sms > 0 && perSm > 0) {
                    U32 width = std::min(MinLaunchThreads, options_.launchThreads);
                    while (width < options_.launchThreads && U64(width) * 2 < U64(sms) * U64(perSm)) width *= 2;
                    options_.launchThreads = width;
                }
                // XPU2_SESSION_LAUNCH_THREADS caps it (a power of two from MinLaunchThreads), to measure a narrower launch.
                if (const char* cap = std::getenv("XPU2_SESSION_LAUNCH_THREADS"))
                    while (options_.launchThreads > MinLaunchThreads && options_.launchThreads > U32(std::max(0, std::atoi(cap))))
                        options_.launchThreads /= 2;
                cardThreads_ = options_.launchThreads;
            }
            lowFlags_ = device(size_t(options_.launchThreads) * sizeof(U32));
            refines_ = pinned(size_t(refineCapacity_) * sizeof(Refine));
            for (auto& r : refineIn_) r = pinned(size_t(RefineInCapacity) * sizeof(Refine));
            driver.drain();  // startup only
        } catch (...) {
            cleanup();
            throw;
        }
    }
    ~GpuLane() {
        for (auto& f : followers_) {  // each in its own context
            f->useQuietly();
            f.reset();
        }
        useQuietly();
        cleanup();
    }
    // The multi-device extension (multi_device.h). The lanes of the other graphics cards follow this one: each takes
    // the scene, its edits and each frame's tables as this one does (forward), and its film is added into this one's
    // host copy as that lands; the renderer claims and launches on each itself (async_render.h). Every lane is made
    // and used on the one feeder thread, each call in its own context (use). With no follower nothing here runs.
    void follow(std::unique_ptr<GpuLane> lane) {
        lane->countsWithErrors_ = true;
        followers_.push_back(std::shared_ptr<GpuLane>(std::move(lane)));
        countsWithErrors_ = true;
        use();
    }
    const std::vector<std::shared_ptr<GpuLane>>& followers() const { return followers_; }
    // Whether the film comes to the host with an adaptive frame's errors, for the renderer to work them out from it and from what
    // other devices rendered (async_render.h Adaptive::judged). A follower's always does.
    void filmWithErrors(bool on) { filmRead_ = on, countsWithErrors_ = on || !followers_.empty(); }
    // Every card's film as it came with the errors last asked for.
    void errorFilms(std::vector<adaptive::Film>& films) const {
        const auto add = [&](const GpuLane& lane) {
            films.push_back({static_cast<const double*>(lane.errorSums_->host()), static_cast<const double*>(lane.errorOdd_->host()),
                             static_cast<const U32*>(lane.errorCounts_->host())});
        };
        add(*this);
        for (const auto& f : followers_) add(*f);
    }
    // This lane's context current on the calling thread.
    void use() const { gpu::Driver::check(driver.cuCtxSetCurrent_p(driver.context)); }
    // The same, saying nothing: a lane let go after a GPU program failed (CUDA error 719) has its context broken, and its
    // destructor may not throw.
    void useQuietly() const noexcept {
        if (driver.context) driver.cuCtxSetCurrent_p(driver.context);
    }
    // Safe stacks: every GPU stack half as large again, the hand-set floors doubled, and the continuation stack whole in
    // every scene (no fitStack). OptiX measures the stacks on the card the programs run on, but it understates the maps
    // callable's (24 bytes for some 1.1 KB of frames on an RTX 3090) and may another's on another card or driver, where a
    // stack too small ends a launch in CUDA error 700 to 719: a tester's RTX 4090 (driver 617.42) failed with 719 in two
    // scenes (2026-12-21). XPU2_SAFE_STACKS=1: the kit starts XPU2 again with it after such a failure, once in a Modo
    // session (persistent.py): CUDA's state after it is the whole process's, and a GPU lane made anew in the same process
    // failed again (a stack made too small, XPU2_TEST_STACK_BYTES: error 700 again 385 s later). Each byte a thread costs
    // some 200 KB of a 4090's memory (the driver keeps a stack for every hardware thread): a few GB more than fitted stacks.
    static std::atomic<bool>& safeStacks() {
        static std::atomic<bool> on{std::getenv("XPU2_SAFE_STACKS") != nullptr && std::getenv("XPU2_SAFE_STACKS")[0] == '1'};
        return on;
    }
    int card() const { return driver.ordinal; }
    int lane() const { return options_.lane; }
    int node() const { return options_.node; }
    GpuLane(const GpuLane&) = delete;

    // Bytes of scratch per launch thread: a Bsdf, the pending rays and the DwaBase parameter slots
    // the scene's material trees need (GpuBackend::bsdf, pending, dwaSlots).
    // A glitter scratch (shade_glitter.h) follows when a material has glitter (glitterOffset).
    static size_t scratchStride(unsigned dwaSlots, bool glitter = false) {
        return glitterOffset(dwaSlots) + (glitter ? (sizeof(shade::GlitterScratch) + 15) & ~size_t(15) : 0);
    }
    static size_t glitterOffset(unsigned dwaSlots) {
        return ((sizeof(shade::Bsdf) + 15) & ~size_t(15)) + ((sizeof(paths::Pending) * paths::MaxPending + 15) & ~size_t(15)) +
               dwaSlots * ((sizeof(shade::DwaParams) + 15) & ~size_t(15));
    }
    // Uploads a scene: acceleration structures, geometry, materials, the
    // resident mip levels and an empty fine-detail cache. Startup work.
    // What the GPU programs do not render yet (the session then renders the scene on the CPU alone), or empty.
    static std::string cpuOnly(const cpu::PlanView& plan) {
        if (!plan->lightMotion.empty() && !motionOnGpu()) return "lights in motion";
        // Light filters run on the card (async_gpu_device.h), all but a cookie read through a map shader (version 1) and a
        // VDB filter, whose lookups are the CPU lane's alone.
        for (const auto& f : plan->filters) {
            if (f.kind == lights::FilterCookie) return "cookie light filters (version 1)";
            if (f.kind == lights::FilterVdb) return "VDB light filters";
        }
        if (lensNever().load() && surface::tracesLens(plan->camera)) return "the camera's lens (its program for the card is not there)";
        if (!plan->shadowLinks.empty()) return "shadow linking";
        if (!plan->lobeLightSetBits.empty()) return "lobe light sets";
        // Emissive volumes light every surface (their emissive regions are light sources, volume_emission.h): a GPU
        // sample that does not cross one would still miss its light, so a glowing volume the GPU does not render (one
        // whose maps read image textures: volume_core.h's mapsOnHost) leaves none to the GPU. The others' regions go
        // to the card (uploadRegions), mapped ones' maps run there too (GpuVolumeMaps).
        if (!plan->emissiveRegions.empty()) {
            if (!volume::GpuEmission) return "emissive volumes";
            const volume::Grids host{plan->volumeGridViews.data(), U32(plan->volumeGridViews.size()), nullptr, 0.0f};
            for (const auto& r : plan->emissiveRegions)
                if (r.volume >= plan->volumes.size() || !volume::gpuRenders(plan->volumes[r.volume], host)) return volume::GpuVolumeMaps ? "emissive volumes whose maps read image textures" : "emissive volumes with mapped emission";
        }
        // Volumes the GPU does not render are stand-ins (standIn): their samples are deferred to the CPU lane.
        return {};
    }
    // Whether the lens module is not to be had: this build came without it, or it would not compile (lensReady).
    static std::atomic<bool>& lensNever() {
        static std::atomic<bool> never{false};
        return never;
    }
    // A launch thread's records of lights in motion at the sample's time (GpuBackend::movedLight): however many move, the
    // card holds this many a thread.
    static constexpr size_t MovedLightSlots = 16;
    // The narrowest launch prepare makes for a card short of memory.
    static constexpr U32 MinLaunchThreads = 8192;
    // XPU2_GPU_MOTION_OFF: points, geometry and lights in motion left to the CPU lane, as before the GPU rendered them, to compare.
    static bool motionOnGpu() {
        static const bool on = std::getenv("XPU2_GPU_MOTION_OFF") == nullptr;
        return on;
    }
    // A mesh the GPU programs do not render, or one the card's budget left to the CPU lane (cpu::routeMeshes): its samples
    // go to the CPU lane. Points shared by an instance's transform are one: the point program reads them in world space.
    static bool standIn(const cpu::Mesh& mesh) {
        const auto& m = *mesh.data;
        const bool moving = !m.steps.empty() || !m.curveSteps.empty();
        return mesh.cpuOnly || (m.points && mesh.instance) || ((moving || m.points) && !motionOnGpu());
    }
    // Whether the GPU hands samples to the CPU lane: stand-in meshes, or volumes its programs do not render (mapped
    // colour, emission or anisotropy; grids not on the card: volumeCrossings defers them), which need the CPU lane and the deferred samples' ring.
    // Each follower in its context, then this lane's again. Between frames (the scene, its edits, a frame's begin) a
    // follower that fails is let go and the others go on (forwardOrDrop); within a frame its failure is the frame's
    // (forward), which goes to the fallback as any GPU failure does.
    template <class F>
    void forwardOrDrop(F&& call) {
        for (size_t i = 0; i < followers_.size();) {
            try {
                followers_[i]->use();
                {
                    multi::OnNode near(followers_[i]->node());
                    call(*followers_[i]);
                }
                ++i;
            } catch (const std::exception& e) {
                std::printf("MoonRay XPU2: graphics card %d left out: %s\n", followers_[i]->card(), e.what());
                std::fflush(stdout);
                followers_[i]->use();
                followers_.erase(followers_.begin() + std::ptrdiff_t(i));
            }
        }
        use();
    }
    template <class F>
    void forward(F&& call) {
        try {
            for (const auto& f : followers_) {
                f->use();
                call(*f);
            }
        } catch (...) {
            use();
            throw;
        }
        use();
    }
    // Whether the errors may be asked for now: a launch slot free on every card (requestErrors takes one on each).
    bool canAsk() const {
        if (followers_.empty()) return true;
        if (!paramsFree()) return false;
        for (const auto& f : followers_)
            if (!f->paramsFree()) return false;
        return true;
    }
    bool standIns() const { return scene_.standInTraversable != 0 || scene_.defersVolumes; }
    // The samples the GPU deferred since the last call, for the CPU lane.
    void takeDeferred(std::vector<Parked>& out) {
        out.insert(out.end(), deferredOut_.begin(), deferredOut_.end());
        deferredOut_.clear();
    }
    // The frame's configuration (mixed::config: the camera, render space, the integrator's settings) on the device, with
    // the bokeh image, pixel sample map and bake camera maps it points to, held in a list of their own: made again alone
    // for a camera-only edit (updateCamera).
    std::vector<gpu::B> configKeep_;
    // Path guiding's table on this device (guide_core.h), kept from frame to frame and cleared with each configuration:
    // a camera move moves render space, so what was learned is in the wrong places.
    gpu::B guideCells_;
    void uploadConfig(const cpu::PlanView& plan) {
        configKeep_.clear();
        auto config = mixed::config(plan);
        if (config.guide.cells) {
            const size_t bytes = size_t(config.guide.mask + 1) * sizeof(guide::Cell);
            if (!guideCells_ || guideCells_->bytes < bytes) guideCells_ = device(bytes);
            memset32(guideCells_->pointer, 0u, bytes / 4);
            config.guide.cells = reinterpret_cast<guide::Cell*>(guideCells_->pointer);
        }
        {
            // The camera's bokeh image, bake camera maps and lens (camera_core.h) with device pointers.
            auto keep = [&](const void* host, size_t bytes) {
                B b = upload(host, bytes);
                configKeep_.push_back(b);
                return b->pointer;
            };
            if (plan->bokehImage && config.camera.bokehImage) {
                const lights::ImageData& data = *plan->bokehImage;
                lights::Image view = data.view;
                view.pixels = reinterpret_cast<const float*>(keep(data.pixels.data(), data.pixels.size() * sizeof(float)));
                view.cdf = reinterpret_cast<const float*>(keep(data.cdf.data(), data.cdf.size() * sizeof(float)));
                view.guide = reinterpret_cast<const U32*>(keep(data.guide.data(), data.guide.size() * sizeof(U32)));
                view.dists = reinterpret_cast<const lights::Dist1D*>(keep(data.dists.data(), data.dists.size() * sizeof(lights::Dist1D)));
                view.levels = reinterpret_cast<const lights::ImageLevel*>(keep(data.levels.data(), data.levels.size() * sizeof(lights::ImageLevel)));
                config.camera.bokehImage = reinterpret_cast<const void*>(keep(&view, sizeof(view)));
            }
            if (!plan->pixelSamples.empty())
                config.pixelSamples = reinterpret_cast<const U32*>(keep(plan->pixelSamples.data(), plan->pixelSamples.size() * sizeof(U32)));
            if (!plan->gather.empty())
                config.gather = reinterpret_cast<const U32*>(keep(plan->gather.data(), plan->gather.size() * sizeof(U32)));
            if (!plan->fullSamples.empty())
                config.fullSamples = reinterpret_cast<const U32*>(keep(plan->fullSamples.data(), plan->fullSamples.size() * sizeof(U32)));
            config.residentTextures = plan->residentTextures ? 1u : 0u;
            if (!plan->sampleBase.empty())
                config.sampleBase = reinterpret_cast<const U32*>(keep(plan->sampleBase.data(), plan->sampleBase.size() * sizeof(U32)));
            // Rhea's phase 1 radiance over the frame (mixed::Config::frameCache).
            if (config.frameCache)
                config.frameCache = reinterpret_cast<const float*>(keep(plan->frameCache->data(), plan->frameCache->size() * sizeof(float)));
            if (plan->cameraMap && config.camera.map) {
                const auto& data = *plan->cameraMap;
                surface::CameraMap view = data.view;
                auto floats = [&](const std::vector<float>& v) {
                    return v.empty() ? nullptr : reinterpret_cast<const float*>(keep(v.data(), v.size() * sizeof(float)));
                };
                view.positions = floats(data.positions);
                view.normals = floats(data.normals);
                view.normalMap = floats(data.normalMap);
                config.camera.map = reinterpret_cast<const void*>(keep(&view, sizeof(view)));
            }
            // A lens is one block that points nowhere (vintage/lens_trace.h).
            if (plan->lens && config.camera.map) {
                const auto& lens = plan->lens->rays(plan->plainLens, plan->clearLens);
                config.camera.map = reinterpret_cast<const void*>(keep(lens.data(), lens.size() * sizeof lens[0]));
            }
        }
        scene_.config = upload(&config, sizeof(config));
    }

public:
    // A camera-only edit (the session's fast path, realtime): the plan is the one prepared, with only its camera, render
    // space and render origin made again (cpu::updateCamera), and its picture's size where that is another: its films are
    // then made again (resizeFilms). Its configuration goes to the device; the rest stays.
    void updateCamera(const cpu::PlanView& plan) {
        if (!followers_.empty()) forwardOrDrop([&](GpuLane& f) { f.updateCamera(plan); });
        const bool resized = otherSize(*plan);
        plan_ = plan;
        // The volumes' records again: a mapped one's settings at the render origin, where the camera now is.
        if (scene_.volumes && !plan->volumes.empty()) {
            scene_.volumes = upload(plan->volumes.data(), plan->volumes.size() * sizeof(volume::Shader));
            uploadRainOverlays(*plan);  // the rain curtains drawn as overlays, moved with them
            uploadRegions(*plan);
        }
        uploadConfig(plan);
        if (resized) resizeFilms(*plan);
    }
    bool otherSize(const cpu::Plan& plan) const { return !plan_ || plan_->width != plan.width || plan_->height != plan.height; }
    // The films of a plan kept at another size (makeFilms), nothing of a frame's out: the ones held go first, so that the card
    // never has to hold both. What was free as the scene was prepared follows them (fineCacheTooBig: not another program's doing).
    void resizeFilms(const cpu::Plan& plan) {
        size_t before = 0, after = 0, total = 0;
        const bool known = freeAfterPrepare_ && memoryInfo(before, total);
        driver.drain();
        makeFilms(plan);
        driver.drain();
        if (known && memoryInfo(after, total)) freeAfterPrepare_ = after >= before ? freeAfterPrepare_ + (after - before) : freeAfterPrepare_ - std::min(freeAfterPrepare_, before - after);
    }
    // A placement-only edit (the session's fast path, realtime): the plan is the one prepared with some meshes placed
    // anew (cpu::placeMoved), its lights and camera as they now are (cpu::updateLights, cpu::updateCamera). Each mesh's
    // structure, buffers and textures stay; the moved meshes' instances and records, the top trees over the instances
    // and the lights' records go again. False where it cannot (a moved stand-in or curve, a light whose tables are not
    // on the card), and the lane is as it was: prepare the plan then.
    // A mesh in another pose (MeshData::posedFrom) too, its points sent and its tree made anew; passing: for a drag's step, quickly rather than
    // tightly.
    bool updatePlacements(const cpu::PlanView& plan, bool passing = false) {
        if (!followers_.empty()) {  // a follower that cannot is prepared again with the rest (the caller's prepare)
            bool all = true;
            forwardOrDrop([&](GpuLane& f) { all = f.updatePlacements(plan, passing) && all; });
            if (!all) return false;
        }
        if (!plan_ || !scene_.traversable || plan->meshes.size() != plan_->meshes.size() || instances_.size() != plan->meshes.size() ||
            meshAttributesHost_.size() != plan->meshes.size() || geometryHost_.size() != plan->meshes.size())
            return false;
        std::vector<unsigned> moved, posed, rooted;  // (rooted: fur, in the pose of its skin)
        for (unsigned i = 0; i < plan->meshes.size(); ++i) {
            const auto &x = plan_->meshes[i], &y = plan->meshes[i];
            if (x.visibility != y.visibility || x.volume != y.volume || x.singleSided != y.singleSided ||
                x.material != y.material || x.cpuOnly != y.cpuOnly)
                return false;
            if (x.data != y.data) {
                const cpu::MeshData* rest = cpu::restOf(y.data.get());
                if (rest != cpu::restOf(x.data.get()) || standIn(x) || standIn(y) || x.instance || y.instance || y.volume >= 0 || y.data->points ||
                    !y.data->steps.empty() || !y.data->curveSteps.empty())
                    return false;
                (y.data->curveBasis ? rooted : posed).push_back(i);
                continue;
            }
            if (x.instance == y.instance && std::memcmp(x.objectToWorld, y.objectToWorld, sizeof x.objectToWorld) == 0) continue;
            if (standIn(y) || y.data->curveBasis || standIn(x) || !y.data->steps.empty()) return false;
            if (meshCache_.find(y.data.get()) == meshCache_.end()) return false;
            moved.push_back(i);
        }
        std::vector<lights::Light> deviceLights;
        if (!lightsHere(*plan, deviceLights)) return false;
        const bool resized = otherSize(*plan);
        const cpu::PlanView was = plan_;
        plan_ = plan;
        std::set<const cpu::MeshData*> sent;
        for (unsigned i : posed) {
            const auto& e = plan->meshes[i];
            const auto& rest = e.data->posedFrom ? e.data->posedFrom : e.data;
            if (meshCache_.find(rest.get()) == meshCache_.end()) meshCache_.emplace(rest.get(), meshOnCard(rest));  // (let go of since)
            if (e.data->posedFrom && sent.insert(e.data.get()).second) poseOnCard(e.data, passing);
            const MeshEntry& here = meshCache_.at(e.data.get());
            instances_[i].traversableHandle = here.handle;
            geometryHost_[i] = here.geometry;
            moved.push_back(i);
        }
        for (unsigned i : moved) placeOnCard(i, plan->meshes[i]);
        for (unsigned i : rooted) strandsOnCard(i, plan->meshes[i].data, passing);
        if (!posed.empty()) {
            // (The pose before leaves the cache: its buffers wait for the next but one.)
            for (unsigned i : posed)
                if (const auto& gone = was->meshes[i].data; gone->posedFrom && !sent.count(gone.get())) meshCache_.erase(gone.get());
            scene_.geometry = upload(geometryHost_.data(), geometryHost_.size() * sizeof(mixed::Geometry));
        }
        if (!moved.empty() || !rooted.empty()) {
            buildTops(*plan);
            scene_.meshAttributes = upload(meshAttributesHost_.data(), meshAttributesHost_.size() * sizeof(shade::MeshAttributes));
        }
        posesMade_ = sent.size() + rooted.size();
        uploadLights(*plan, deviceLights);
        // Other booleans or rounding: their tables, and the surfaces' any-hit flags again (buildTops).
        // The same booleans (cpu_scene.h keeps them while the kit's text is the same) are sent again only where the
        // meshes they cut came to other places in the plan (a mesh shown or hidden before them).
        const bool otherBooleans = plan->booleans.get() != booleansSent_ || !sameRoles(plan->booleanRoles, booleanRolesSent_);
        const bool reflag = otherBooleans || plan->rounds.get() != roundsSent_;
        if (otherBooleans) uploadBooleans(*plan);
        if (plan->rounds.get() != roundsSent_) uploadRounds(*plan);
        if (reflag && moved.empty() && rooted.empty()) buildTops(*plan);
        updateVolumes(*plan);
        uploadConfig(plan);
        if (resized) resizeFilms(*plan);
        placementsMoved_ = moved.size();
        return true;
    }
    size_t placementsMoved_ = 0, posesMade_ = 0;  // what the last such edit moved, and the meshes it posed
    // The scene as the card has it now, held for as long as things in it are pulled (rhea/DESIGN.md 73): Rhea's light asks it what they change. Nothing is
    // copied: each step makes trees and tables of its own, and these stay. False: there is no scene to hold.
    bool keepBefore() {
        letBefore();
        if (!plan_ || !scene_.traversable || !scene_.geometry || !scene_.meshAttributes || geometryHost_.size() != plan_->meshes.size()) return false;
        before_.plan = plan_, before_.top = scene_.traversable, before_.geometry = scene_.geometry, before_.attributes = scene_.meshAttributes;
        before_.meshes = geometryHost_, before_.keep = tops_;
        for (const auto& [mesh, entry] : meshCache_) before_.keep.insert(before_.keep.end(), entry.keep.begin(), entry.keep.end());
        for (const auto& [mesh, placed] : placedKeep_) before_.keep.insert(before_.keep.end(), placed.begin(), placed.end());
        return true;
    }
    void letBefore() {
        for (B& b : before_.keep) rheaOutgrown_.push_back(std::move(b));  // (given back when nothing is out that could read them)
        for (B* b : {&before_.geometry, &before_.attributes})
            if (*b) rheaOutgrown_.push_back(std::move(*b));
        before_ = Before{}, things_ = Things{};
    }
    bool hasBefore() const { return before_.plan != nullptr; }
    // What is another of its things since: a byte a mesh (0 it stands, 1 it moved, 2 it has another pose), the boxes round those that moved, where they
    // are and where they were, at most so many of each, and which meshes have another pose: where these lie the card alone knows (StepCard::things).
    struct Moved {
        std::vector<unsigned char> which;
        std::vector<rhealight::Bounds> now, was;
        std::vector<unsigned> bent;
    };
    bool movedSince(Moved& to, size_t most) {
        to = Moved{};
        if (!before_.plan || !plan_ || before_.plan->meshes.size() != plan_->meshes.size()) return false;
        to.which.assign(plan_->meshes.size(), 0);
        std::vector<unsigned> which;
        for (unsigned i = 0; i < plan_->meshes.size(); ++i) {
            const cpu::Mesh &x = before_.plan->meshes[i], &y = plan_->meshes[i];
            const bool bent = x.data != y.data;
            if (!bent && x.instance == y.instance && std::memcmp(x.objectToWorld, y.objectToWorld, sizeof x.objectToWorld) == 0) continue;
            if (y.volume >= 0) return false;  // (fog or smoke that moves: Rhea's picture has none of it to tell by)
            if (bent) to.which[i] = 2, to.bent.push_back(i);
            else to.which[i] = 1, which.push_back(i);
        }
        // (A few things have a box for each part of them: round a wiper that lies aslant one box is nearly all air.)
        const unsigned parts = which.empty() ? 1u : std::max(1u, unsigned(most / which.size()));
        for (const unsigned i : which) boxesOf(plan_->meshes[i], parts, to.now), boxesOf(before_.plan->meshes[i], parts, to.was);
        // Those that lie together have one box: the largest parted in two at the middle of its longest side, until there are as many as there is room for.
        const auto join = [](rhealight::Bounds& a, const rhealight::Bounds& b) {
            for (int k = 0; k < 3; ++k) a.lo[k] = std::min(a.lo[k], b.lo[k]), a.hi[k] = std::max(a.hi[k], b.hi[k]);
        };
        struct Lot {
            std::vector<unsigned> of;
            rhealight::Bounds now, was;
            bool whole = false;
        };
        const auto lotOf = [&](std::vector<unsigned> of) {
            Lot l;
            l.now = to.now[of[0]], l.was = to.was[of[0]], l.whole = of.size() < 2;
            for (const unsigned k : of) join(l.now, to.now[k]), join(l.was, to.was[k]);
            l.of = std::move(of);
            return l;
        };
        const auto side = [](const rhealight::Bounds& b, int k) { return b.hi[k] - b.lo[k]; };
        const auto longest = [&](const rhealight::Bounds& b) { return side(b, 0) >= side(b, 1) ? side(b, 0) >= side(b, 2) ? 0 : 2 : side(b, 1) >= side(b, 2) ? 1 : 2; };
        std::vector<Lot> lots;
        if (!to.now.empty() && most) {
            std::vector<unsigned> all(to.now.size());
            std::iota(all.begin(), all.end(), 0u);
            lots.push_back(lotOf(std::move(all)));
        }
        while (!lots.empty() && lots.size() < most) {
            size_t at = lots.size();
            for (size_t k = 0; k < lots.size(); ++k)
                if (!lots[k].whole && (at == lots.size() || side(lots[k].now, longest(lots[k].now)) > side(lots[at].now, longest(lots[at].now)))) at = k;
            if (at == lots.size()) break;
            const int axis = longest(lots[at].now);
            const float middle = lots[at].now.lo[axis] + lots[at].now.hi[axis];
            std::vector<unsigned> low, high;
            for (const unsigned k : lots[at].of) (to.now[k].lo[axis] + to.now[k].hi[axis] < middle ? low : high).push_back(k);
            if (low.empty() || high.empty()) {
                lots[at].whole = true;
                continue;
            }
            lots[at] = lotOf(std::move(low)), lots.push_back(lotOf(std::move(high)));
        }
        to.now.clear(), to.was.clear();
        for (const Lot& l : lots) to.now.push_back(l.now), to.was.push_back(l.was);
        return true;
    }
    // The boxes round so many parts of a mesh in its own space, as they lie along its longest side; one that holds nothing is not among them.
    static std::vector<std::array<float, 6>> partsOf(const cpu::MeshData& d, unsigned many) {
        constexpr float None = std::numeric_limits<float>::infinity();
        const std::array<float, 6> none{None, None, None, -None, -None, -None};
        const auto take = [](std::array<float, 6>& to, const float* p, float round) {
            for (int k = 0; k < 3; ++k) to[k] = std::min(to[k], p[k] - round), to[k + 3] = std::max(to[k + 3], p[k] + round);
        };
        // (each(a part's points, how many, how round): a triangle's, a curve's span's or a point's own)
        const auto pieces = [&d](const auto& each) {
            const float* points[4];
            float round[4] = {0, 0, 0, 0};
            if (d.curveBasis) {
                const size_t all = d.curvePoints.size() / 4;
                for (size_t k = 0; k < all; ++k) {
                    // (From one control point to the next three, whichever span they are of: none of a span's lies outside.)
                    const size_t last = std::min(all, k + 4);
                    for (size_t j = k; j < last; ++j) points[j - k] = &d.curvePoints[4 * j], round[j - k] = d.curvePoints[4 * j + 3];
                    each(points, last - k, round);
                }
            } else if (!d.pointRadius.empty() || d.triangles.empty())
                for (size_t k = 0; k < d.positions.size(); ++k) points[0] = &d.positions[k].x, round[0] = k < d.pointRadius.size() ? d.pointRadius[k] : 0.0f, each(points, size_t(1), round);
            else
                for (const cpu::Tri& t : d.triangles) points[0] = &d.positions[t.a].x, points[1] = &d.positions[t.b].x, points[2] = &d.positions[t.c].x, each(points, size_t(3), round);
        };
        std::array<float, 6> all = none;
        pieces([&](const float* const* p, size_t n, const float* round) {
            for (size_t k = 0; k < n; ++k) take(all, p[k], round[k]);
        });
        if (many < 2 || !(all[0] <= all[3])) return {all};
        int axis = 0;
        for (int k = 1; k < 3; ++k)
            if (all[k + 3] - all[k] > all[axis + 3] - all[axis]) axis = k;
        const float per = float(many) / std::max(all[axis + 3] - all[axis], 1e-30f);
        std::vector<std::array<float, 6>> out(many, none);
        pieces([&](const float* const* p, size_t n, const float* round) {
            float middle = 0;
            for (size_t k = 0; k < n; ++k) middle += p[k][axis] / float(n);
            auto& to = out[size_t(std::clamp((middle - all[axis]) * per, 0.0f, float(many - 1)))];
            for (size_t k = 0; k < n; ++k) take(to, p[k], round[k]);
        });
        out.erase(std::remove_if(out.begin(), out.end(), [](const auto& b) { return !(b[0] <= b[3]); }), out.end());
        return out;
    }
    // The boxes round so many parts of a mesh where it stands, a little larger than they are, for what a hit on it may be off by.
    void boxesOf(const cpu::Mesh& m, unsigned many, std::vector<rhealight::Bounds>& to) {
        const auto entry = meshCache_.find(m.data.get());
        std::vector<std::array<float, 6>> made;
        auto& own = entry != meshCache_.end() ? entry->second.boxes : made;
        if (own.empty() || (entry != meshCache_.end() && entry->second.boxesOf != many)) {
            own = partsOf(*m.data, many);
            if (entry != meshCache_.end()) entry->second.boxesOf = many;
        }
        for (const auto& box : own) to.push_back(placed(box, m));
    }
    static rhealight::Bounds placed(const std::array<float, 6>& own, const cpu::Mesh& m) {
        constexpr float None = std::numeric_limits<float>::infinity();
        rhealight::Bounds b;
        for (int k = 0; k < 3; ++k) b.lo[k] = own[k], b.hi[k] = own[k + 3];
        if (m.instance && own[0] <= own[3]) {
            const float* t = m.objectToWorld;
            for (int i = 0; i < 3; ++i) b.lo[i] = None, b.hi[i] = -None;
            for (int k = 0; k < 8; ++k)
                for (int i = 0; i < 3; ++i) {
                    const float at = own[k & 1 ? 3 : 0] * t[i] + own[k & 2 ? 4 : 1] * t[3 + i] + own[k & 4 ? 5 : 2] * t[6 + i] + t[9 + i];
                    b.lo[i] = std::min(b.lo[i], at), b.hi[i] = std::max(b.hi[i], at);
                }
        }
        float side = 0, away = 0;
        for (int i = 0; i < 3; ++i) side = std::max(side, b.hi[i] - b.lo[i]), away = std::max({away, std::fabs(b.lo[i]), std::fabs(b.hi[i])});
        const float more = 1e-4f * side + 1e-5f * away + 1e-6f;
        for (int i = 0; i < 3; ++i) b.lo[i] -= more, b.hi[i] += more;
        return b;
    }
    // A plan's lights with their tables' places on the card; false where one of them is not there.
    bool lightsHere(const cpu::Plan& plan, std::vector<lights::Light>& deviceLights) const {
        deviceLights = plan.lights;
        for (auto& l : deviceLights) {
            if (l.mesh) {
                const auto found = lightTables_.find(l.mesh);
                if (found == lightTables_.end()) return false;
                l.mesh = static_cast<const lights::MeshLightData*>(found->second);
            }
            if (l.image) {
                const auto found = lightTables_.find(l.image);
                if (found == lightTables_.end()) return false;
                l.image = static_cast<const lights::Image*>(found->second);
            }
        }
        return true;
    }
    // A mesh the card holds (meshCache_) where the plan has it: its instance and its attributes' record.
    void placeOnCard(unsigned i, const cpu::Mesh& e) {
        OptixInstance& inst = instances_[i];
        std::memset(inst.transform, 0, sizeof inst.transform);
        inst.transform[0] = inst.transform[5] = inst.transform[10] = 1;
        shade::MeshAttributes& a = meshAttributesHost_[i];
        a = meshCache_.at(e.data.get()).attributes;
        if (!e.instance) return;
        for (int r = 0; r < 3; ++r) {
            inst.transform[4 * r + 0] = e.objectToWorld[0 + r];
            inst.transform[4 * r + 1] = e.objectToWorld[3 + r];
            inst.transform[4 * r + 2] = e.objectToWorld[6 + r];
            inst.transform[4 * r + 3] = e.objectToWorld[9 + r];
        }
        a.instance = e.instance;
        for (int k = 0; k < 12; ++k) a.objectToWorld[k] = e.objectToWorld[k];
        for (int k = 0; k < 9; ++k) a.normalToWorld[k] = e.normalToWorld[k];
        for (int k = 0; k < 12; ++k) a.worldToObject[k] = e.worldToObject[k];
        if (!e.instancePrims.empty()) {
            auto prims = upload(e.instancePrims.data(), e.instancePrims.size() * sizeof(shade::PrimAttr));
            auto data = upload(e.instancePrimData.data(), std::max<size_t>(e.instancePrimData.size(), 1) * sizeof(float));
            a.instancePrims = reinterpret_cast<const shade::PrimAttr*>(prims->pointer);
            a.instancePrimData = reinterpret_cast<const float*>(data->pointer);
            a.instancePrimCount = U32(e.instancePrims.size());
            placedKeep_[i] = {prims, data};
        }
    }
    // The volumes of another plan of the scene prepared, the same ones: a moved one's record (its grids' transforms, its
    // settings at the render origin, where the camera now is), and its baked grid where it was made again.
    void updateVolumes(const cpu::Plan& plan) {
        if (!scene_.volumes || plan.volumes.empty()) return;
        scene_.volumes = upload(plan.volumes.data(), plan.volumes.size() * sizeof(volume::Shader));
        uploadRainOverlays(plan);  // the rain curtains drawn as overlays, moved with them
        bool regrid = plan.volumeGridViews.size() != gridsSent_.size();
        for (size_t k = 0; !regrid && k < gridsSent_.size(); ++k) regrid = gridHeld(plan.volumeGridViews[k]) != gridsSent_[k];
        // Or another rain table (a rain volume's rate or drops changed).
        regrid = regrid || plan.rainbowViews.size() != rainbowsSent_.size();
        for (size_t k = 0; !regrid && k < rainbowsSent_.size(); ++k) regrid = plan.rainbowViews[k].theta != rainbowsSent_[k];
        if (regrid) uploadGrids(plan);
        uploadRegions(plan);  // a moved glowing volume's regions where it is
    }
    // The records of a plan's materials as its meshes wear them, one a mesh (prepareOwn's).
    static void wornMaterials(const cpu::Plan& plan, std::vector<shade::MaterialRecord>& records, std::vector<surface::Lambert>& plain) {
        records.assign(plan.meshes.size(), shade::MaterialRecord{});
        plain.assign(plan.meshes.size(), surface::Lambert{});
        for (size_t i = 0; i < plan.meshes.size(); ++i) {
            const cpu::Mesh& mesh = plan.meshes[i];
            if (mesh.material == ~0u || standIn(mesh)) continue;
            records[i] = plan.materialRecords.at(mesh.material);
            plain[i] = plan.materials.at(mesh.material);
        }
    }
    template <class T>
    static bool sameBytes(const std::vector<T>& a, const std::vector<T>& b, size_t count) {
        return a.size() >= count && b.size() >= count && (!count || std::memcmp(a.data(), b.data(), count * sizeof(T)) == 0);
    }
    // Whether the materials of another plan of the scene prepared ask for nothing the card has not: the same textures, room
    // in each thread's scratch for the deepest of them, and the pool of their values beginning with the one prepared, as an
    // edited plan's does (cpu::prepare), so that whatever else points into it (a light's maps, a filter's) finds its own there.
    // Null where they do; else what does not fit. others: its meshes may be others, or more or fewer (updateObjects).
    const char* materialsMisfit(const cpu::Plan& plan, bool others = false) const {
        if (!plan_ || plan_->materialPool.empty()) return "no materials on the card";
        if (!others && plan.meshes.size() != plan_->meshes.size()) return "other meshes";
        if (plan.textures != plan_->textures) return "other textures";
        if (plan.subsurface && !plan_->subsurface) return "the first material with light under its surface";
        if (plan.dwaSlots > plan_->dwaSlots || plan.mapRegisters > plan_->mapRegisters) return "a deeper material than the card has room for";
        if (plan.glitter != plan_->glitter) return "glitter";
        if (!sameBytes(plan.materialPool, plan_->materialPool, plan_->materialPool.size())) return "every material's values made anew";
        return nullptr;
    }
    // An edit of materials alone (the session tells: nothing else of the scene was edited since the plan prepared, but the
    // camera): their records go, and the configuration. Its meshes and lights stay, its films, and its textures with every
    // tile read so far: a scene prepared whole began again without one, and each edit of a material read them all anew. Null
    // once done; else what the card has not or cannot take so, the lane as it was: prepare the plan then. Called with nothing
    // of a frame's out.
    const char* updateMaterials(const cpu::PlanView& plan) {
        if (!followers_.empty()) {  // a follower that cannot is prepared again with the rest (the caller's prepare)
            const char* any = nullptr;
            forwardOrDrop([&](GpuLane& f) {
                if (const char* why = f.updateMaterials(plan)) any = why;
            });
            if (any) return any;
        }
        if (!plan_ || !scene_.traversable || !scene_.meshMaterials) return "no scene on the card";
        if (const char* why = materialsMisfit(*plan)) return why;
        if (const char* why = otherFrame(*plan)) return why;
        const cpu::Plan& was = *plan_;
        if (plan->booleans.get() != booleansSent_ || !sameRoles(plan->booleanRoles, booleanRolesSent_) || plan->rounds.get() != roundsSent_)
            return "Render Booleans or rounded edges";
        for (size_t i = 0; i < plan->meshes.size(); ++i) {
            const auto &x = was.meshes[i], &y = plan->meshes[i];
            if (x.data != y.data || x.visibility != y.visibility || x.volume != y.volume || x.singleSided != y.singleSided || x.material != y.material ||
                x.cpuOnly != y.cpuOnly || x.instance != y.instance || x.instancePrimData != y.instancePrimData ||
                std::memcmp(x.objectToWorld, y.objectToWorld, sizeof x.objectToWorld) != 0)
                return "a mesh changed";
        }
        std::vector<shade::MaterialRecord> records;
        std::vector<surface::Lambert> plain;
        wornMaterials(*plan, records, plain);
        const bool resized = otherSize(*plan);
        plan_ = plan;
        sendMaterials(*plan, records, plain);
        updateVolumes(*plan);
        uploadConfig(plan);
        if (resized) resizeFilms(*plan);
        driver.drain();
        uploads_.clear();
        return nullptr;
    }
    void sendMaterials(const cpu::Plan& plan, const std::vector<shade::MaterialRecord>& records, const std::vector<surface::Lambert>& plain) {
        rheaMatter_.on = false;
        scene_.materials = upload(plain.data(), plain.size() * sizeof(surface::Lambert));
        scene_.meshMaterials = upload(records.data(), records.size() * sizeof(shade::MaterialRecord));
        scene_.materialPool = upload(plan.materialPool.data(), plan.materialPool.size() * sizeof(float));
        if (plan.walkSequences && !scene_.walkSequences)  // (the first material that scatters by a random walk)
            scene_.walkSequences = upload(plan.walkSequences->data(), plan.walkSequences->size() * sizeof(float));
    }
    // What of another plan of the scene prepared the card's records were made for, and an edit of a part of it leaves: null where all of
    // it is as it was. others: its lights may be more or fewer.
    const char* otherFrame(const cpu::Plan& plan, bool others = false) const {
        const cpu::Plan& was = *plan_;
        if (plan.volumes.size() != was.volumes.size() || mapsVolumes(plan) != volumeMaps_) return "other volumes";
        if (plan.adaptive != was.adaptive || plan.realtime != was.realtime) return "another frame";
        if (plan.maxPresenceDepth != was.maxPresenceDepth || plan.aovPrimKeys != was.aovPrimKeys) return "other attributes or presence";
        if ((!others && plan.lights.size() != was.lights.size()) || plan.lightMotion.size() != was.lightMotion.size() ||
            plan.filterLists.size() != was.filterLists.size())
            return "other lights";
        return nullptr;
    }
    // An edit of Render Booleans alone (the session tells: nothing else of the scene was edited since the plan prepared): the cut faces'
    // new triangles, the places of what was moved with them, the trees over all the meshes, the lights' records and the cutters go. The
    // rest stays, its textures with every tile read so far, its films. The whole scene made again took 0.41 s for a few small meshes.
    // Null once done; else what the card has not or cannot take so, the lane as it was: prepare the plan then. Called with nothing of a
    // frame's out.
    const char* updateCuts(const cpu::PlanView& plan) {
        if (!followers_.empty()) {  // a follower that cannot is prepared again with the rest (the caller's prepare)
            const char* any = nullptr;
            forwardOrDrop([&](GpuLane& f) {
                if (const char* why = f.updateCuts(plan)) any = why;
            });
            if (any) return any;
        }
        const size_t meshes = plan->meshes.size();
        if (!plan_ || !scene_.traversable || !scene_.meshMaterials || !scene_.geometry) return "no scene on the card";
        if (const char* why = materialsMisfit(*plan)) return why;
        if (const char* why = otherFrame(*plan)) return why;
        if (instances_.size() != meshes || meshAttributesHost_.size() != meshes || geometryHost_.size() != meshes) return "other meshes";
        const auto plain = [](const cpu::Mesh& e) {  // triangles that stand still, the card's own
            return !standIn(e) && e.volume < 0 && e.material != ~0u && !e.data->points && !e.data->curveBasis && !e.data->gate && e.data->steps.empty();
        };
        std::vector<unsigned> made, placed;
        for (unsigned i = 0; i < meshes; ++i) {
            const auto &x = plan_->meshes[i], &y = plan->meshes[i];
            if (x.material != y.material || x.volume != y.volume || x.cpuOnly != y.cpuOnly || x.singleSided != y.singleSided) return "a mesh of another kind";
            const bool same = x.data == y.data;
            if (same && x.visibility == y.visibility && x.instance == y.instance && std::memcmp(x.objectToWorld, y.objectToWorld, sizeof x.objectToWorld) == 0)
                continue;
            if (!plain(x) || !plain(y) || (same && meshCache_.find(y.data.get()) == meshCache_.end())) return "a mesh the card holds otherwise";
            (same ? placed : made).push_back(i);
        }
        std::vector<lights::Light> deviceLights;
        if (!lightsHere(*plan, deviceLights)) return "a light's tables";
        std::vector<shade::MaterialRecord> records;
        std::vector<surface::Lambert> lambert;
        wornMaterials(*plan, records, lambert);
        const bool resized = otherSize(*plan);
        const cpu::PlanView was = plan_;
        plan_ = plan;
        for (unsigned i : made) {
            const auto& e = plan->meshes[i];
            auto here = meshCache_.find(e.data.get());
            if (here == meshCache_.end()) here = meshCache_.emplace(e.data.get(), meshOnCard(e.data)).first;
            instances_[i].traversableHandle = here->second.handle;
            geometryHost_[i] = here->second.geometry;
            placed.push_back(i);
        }
        for (unsigned i : placed) {
            placeOnCard(i, plan->meshes[i]);
            instances_[i].visibilityMask = plan->meshes[i].visibility & 0xffu;
        }
        // The meshes that went leave the cache, and what an edit like this one had made of them the card.
        for (unsigned i : made) {
            const cpu::MeshData* gone = was->meshes[i].data.get();
            if (std::none_of(plan->meshes.begin(), plan->meshes.end(), [&](const cpu::Mesh& e) { return e.data.get() == gone; })) meshCache_.erase(gone);
        }
        scene_.geometry = upload(geometryHost_.data(), geometryHost_.size() * sizeof(mixed::Geometry));
        scene_.meshAttributes = upload(meshAttributesHost_.data(), meshAttributesHost_.size() * sizeof(shade::MeshAttributes));
        sendMaterials(*plan, records, lambert);
        buildTops(*plan);
        uploadLights(*plan, deviceLights);
        if (plan->booleans.get() != booleansSent_ || !sameRoles(plan->booleanRoles, booleanRolesSent_)) uploadBooleans(*plan);
        if (plan->rounds.get() != roundsSent_) uploadRounds(*plan);
        updateVolumes(*plan);
        uploadConfig(plan);
        if (resized) resizeFilms(*plan);
        driver.drain();
        uploads_.clear();
        cutsMade_ = made.size();
        return nullptr;
    }
    size_t cutsMade_ = 0;  // the meshes the last such edit made on the card
    // An edit after which the scene has other meshes, lights or materials than the one prepared, most of them the same ones (something added to
    // it, something gone, another material worn): what the card has of those stays, each in its place among them now, what is new is made, and
    // the trees over them all, the lights' records and the materials' go again. Its textures stay with every tile read so far, and its films.
    // Null once done; else what the card has not or cannot take so, the lane as it was: prepare the plan then. Called with nothing of a frame's
    // out.
    const char* updateObjects(const cpu::PlanView& plan) {
        if (!followers_.empty()) {  // a follower that cannot is prepared again with the rest (the caller's prepare)
            const char* any = nullptr;
            forwardOrDrop([&](GpuLane& f) {
                if (const char* why = f.updateObjects(plan)) any = why;
            });
            if (any) return any;
        }
        if (!plan_ || !scene_.traversable || !scene_.meshMaterials || !scene_.geometry) return "no scene on the card";
        if (const char* why = materialsMisfit(*plan, true)) return why;
        if (const char* why = otherFrame(*plan, true)) return why;
        const size_t were = plan_->meshes.size(), meshes = plan->meshes.size();
        if (!meshes || instances_.size() != were || meshAttributesHost_.size() != were || geometryHost_.size() != were) return "other meshes";
        if (scene_.meshMotion || scene_.standInTraversable) return "meshes in motion, or the processor's";
        if (!plan->filterLists.empty()) return "light filters";
        if (!plan->diffuseMaps.empty() || !plan->emissionMaps.empty()) return "a mesh's own maps";
        std::multimap<const cpu::MeshData*, unsigned> held;
        for (unsigned i = 0; i < were; ++i) held.emplace(plan_->meshes[i].data.get(), i);
        std::vector<int> from(meshes, -1);  // where curves and points were, whose records are taken as they are
        std::vector<unsigned> made;
        for (unsigned i = 0; i < meshes; ++i) {
            const auto& e = plan->meshes[i];
            if (standIn(e) || !e.data->steps.empty()) return "a mesh the card holds otherwise";
            if (e.data->points || e.data->curveBasis) {
                const auto range = held.equal_range(e.data.get());
                for (auto k = range.first; k != range.second && from[i] < 0; ++k) {
                    const auto& x = plan_->meshes[k->second];
                    if (x.visibility == e.visibility && x.volume == e.volume && x.instance == e.instance && !e.instance) from[i] = int(k->second);
                }
                if (from[i] < 0) return "curves or points the card has not";
            } else if (meshCache_.find(e.data.get()) == meshCache_.end()) {
                if (e.volume >= 0 || e.material == ~0u || e.data->gate) return "a mesh the card holds otherwise";
                made.push_back(i);
            }
        }
        std::vector<lights::Light> deviceLights;
        if (!lightsHere(*plan, deviceLights)) return "a light's tables";
        std::vector<shade::MaterialRecord> records;
        std::vector<surface::Lambert> lambert;
        wornMaterials(*plan, records, lambert);
        const bool resized = otherSize(*plan);
        plan_ = plan;
        for (unsigned i : made) {
            const auto& data = plan->meshes[i].data;
            if (meshCache_.find(data.get()) == meshCache_.end()) meshCache_.emplace(data.get(), meshOnCard(data));
        }
        std::vector<OptixInstance> instances(meshes);
        std::vector<shade::MeshAttributes> attributes(meshes);
        std::vector<mixed::Geometry> geometry(meshes);
        for (unsigned i = 0; i < meshes; ++i) {
            const auto& e = plan->meshes[i];
            OptixInstance& inst = instances[i];
            if (from[i] >= 0) {
                inst = instances_[size_t(from[i])], attributes[i] = meshAttributesHost_[size_t(from[i])], geometry[i] = geometryHost_[size_t(from[i])];
            } else {
                const MeshEntry& entry = meshCache_.at(e.data.get());
                inst.traversableHandle = entry.handle;
                inst.visibilityMask = e.material != ~0u ? (e.visibility & 0xffu) : 0u;
                inst.flags = e.singleSided ? OPTIX_INSTANCE_FLAG_NONE : OPTIX_INSTANCE_FLAG_DISABLE_TRIANGLE_FACE_CULLING;
                geometry[i] = entry.geometry;
            }
            inst.instanceId = i;
        }
        instances_.swap(instances), meshAttributesHost_.swap(attributes), geometryHost_.swap(geometry);
        auto placedBefore = std::move(placedKeep_);  // (what the instances before carried: held until the new ones are there)
        placedKeep_.clear();
        for (unsigned i = 0; i < meshes; ++i)
            if (from[i] < 0) placeOnCard(i, plan->meshes[i]);
        // The meshes that went leave the cache, and what an edit like this one had made of them the card.
        std::set<const cpu::MeshData*> used;
        for (const auto& e : plan->meshes) used.insert(e.data.get());
        for (auto k = meshCache_.begin(); k != meshCache_.end();) k = used.count(k->first) ? std::next(k) : meshCache_.erase(k);
        scene_.geometry = upload(geometryHost_.data(), geometryHost_.size() * sizeof(mixed::Geometry));
        scene_.meshAttributes = upload(meshAttributesHost_.data(), meshAttributesHost_.size() * sizeof(shade::MeshAttributes));
        sendMaterials(*plan, records, lambert);
        buildTops(*plan);
        uploadLights(*plan, deviceLights);
        // (Each mesh's part in Render Booleans and in rounding goes by its place, and so do all these: which volume it bounds, its label for the
        // outputs, its maps. A list left as long as it was had a car's paths read past its end, and the card gave up.)
        sendMeshLists(*plan);
        if (plan->booleans || booleansSent_) uploadBooleans(*plan);
        if (plan->rounds || roundsSent_) uploadRounds(*plan);
        updateVolumes(*plan);
        uploadConfig(plan);
        if (resized) resizeFilms(*plan);
        driver.drain();
        uploads_.clear();
        objectsMade_ = made.size();
        return nullptr;
    }
    size_t objectsMade_ = 0;  // the meshes the last such edit made on the card
    // What the card is told of each mesh by its place among them, beside its geometry, its attributes, its material and its lights.
    void sendMeshLists(const cpu::Plan& plan) {
        if (!plan.volumes.empty()) {
            std::vector<int> meshVolumes;
            for (const auto& mesh : plan.meshes) meshVolumes.push_back(mesh.volume);
            scene_.meshVolumes = upload(meshVolumes.data(), meshVolumes.size() * sizeof(int));
        }
        if (plan.aovs) {
            std::vector<int> labels;
            for (const auto& mesh : plan.meshes) labels.push_back(mesh.geomLabel);
            if (!labels.empty()) scene_.geomLabels = upload(labels.data(), labels.size() * sizeof(int));
        }
        if (scene_.maps) {
            const std::vector<tex::Maps> none(plan.meshes.size());
            scene_.maps = upload(none.data(), none.size() * sizeof(tex::Maps));
        }
    }
    // The GPU's rate in samples a second, as its launches have found it across frames (realtime's launch sizes).
    double rateHint() const { return rateHint_; }
    // The lane's pinned host and device memory now and at its peak, in MB (gpu::Driver's counts).
    std::string memoryText() const {
        if (!followers_.empty()) {
            std::string all = memoryTextOwn();
            for (const auto& f : followers_) all += "; card " + std::to_string(f->card()) + " " + f->memoryTextOwn();
            return all;
        }
        return memoryTextOwn();
    }
    std::string memoryTextOwn() const {
        char text[260];
        std::snprintf(text, sizeof text, "pinned %zu MB (at most %zu, of %zu), device %zu MB (at most %zu) and %zu MB of the driver's for its programs; structures %zu MB compacted from %zu",
                      driver.pinnedBytes >> 20, driver.peakPinned >> 20, driver.pinnedCap >> 20, driver.deviceBytes >> 20, driver.peakDevice >> 20, driverBytes_ >> 20,
                      compactedBytes_ >> 20, builtBytes_ >> 20);
        return text;
    }
    void noteRate(double rate) {
        if (rate > 0) rateHint_ = rateHint_ > 0 ? 0.8 * rateHint_ + 0.2 * rate : rate;
    }
    double rateHint_ = 0;
    // The threads the card holds at once (a 3090: 125,952; a 4090: 196,608), 0 where it does not say.
    U32 hardwareThreads() const {
        CUdevice dev;
        int sms = 0, perSm = 0;
        if (driver.cuDeviceGet_p(&dev, driver.ordinal) != CUDA_SUCCESS ||
            driver.cuDeviceGetAttribute_p(&sms, CU_DEVICE_ATTRIBUTE_MULTIPROCESSOR_COUNT, dev) != CUDA_SUCCESS ||
            driver.cuDeviceGetAttribute_p(&perSm, CU_DEVICE_ATTRIBUTE_MAX_THREADS_PER_MULTIPROCESSOR, dev) != CUDA_SUCCESS)
            return 0;
        return U32(std::max(0, sms)) * U32(std::max(0, perSm));
    }
    // The samples of a launch that keeps the card full (RenderOptions::fullLaunches): as many as it does in 0.15 s, one to two
    // for each of its threads. A drag begun meanwhile waits for the one out. The user's Cobra: 82,000 samples, 0.18 s each,
    // done in 8.6 s; at 0.3 s 131,000 in 0.25, done 0.3 s sooner; at 0.12 s 66,000 in 0.16, done 0.9 s later, and a new drag
    // showed its first picture only 0.02 s sooner.
    double fullLaunch() const {
        const double threads = double(options_.launchThreads);
        return rateHint_ > 0 ? std::clamp(rateHint_ * 0.15, threads, 2.0 * threads) : threads;
    }

    // Realtime's denoised pictures (the session's RealtimeDenoiser): OptiX's denoiser, its HDR model with albedo and
    // normal guides, on a stream of its own. It is called from the session's denoising thread, where the lane's context
    // is made current, and holds buffers of its own (the lane's are its feeder's): host pictures in, three floats a
    // pixel, and the denoised picture out. Made by the lane, and let go before it.
    class Denoiser {
    public:
        // Its guides (XPU2_SESSION_RT_GUIDES): "clean", the albedo denoised on its own first, as the kit's "Denoiser
        // cleans its guides first" has Open Image Denoise do (a material whose albedo differs from sample to sample,
        // flakes or iridescence, gives a guide as noisy as the picture at realtime's few samples, and the denoiser
        // keeps what its guide shows); "raw", the albedo as rendered; "normal", the normals alone; "none". Unset, as
        // that MoonRay Source Override is set (MOONRAY_MODO_DENOISE_CLEAN_GUIDES, on by default): clean, or raw.
        // upscale: OptiX's model that denoises a picture and makes it twice its size each way (UPSCALE2X), for the pictures
        // realtime shows from a quarter of their pixels (a pixel in each two by two) while the view or the scene moves;
        // off (XPU2_SESSION_RT_UPSCALE=0, the kit's Lower Resolution While Moving off), the HDR model at that size,
        // enlarged after as it is (RealtimeDenoiser::upscale).
        explicit Denoiser(GpuLane& lane, bool upscale = false) : lane_(lane) {
            const char* up = std::getenv("XPU2_SESSION_RT_UPSCALE");
            upscale_ = upscale && !(up && up[0] == '0');
            const char* guides = std::getenv("XPU2_SESSION_RT_GUIDES");
            const char* cleaned = std::getenv("MOONRAY_MODO_DENOISE_CLEAN_GUIDES");
            const std::string g = guides ? guides : cleaned && cleaned[0] == '0' ? "raw" : "clean";
            mode_ = g == "raw" ? Raw : g == "normal" ? NormalOnly : g == "none" ? NoGuides : Clean;
        }
        ~Denoiser() { release(); }
        Denoiser(const Denoiser&) = delete;
        // Whether it makes its pictures twice their size each way: out then holds (2w x 2h) pixels.
        bool upscales() const { return upscale_; }
        bool run(const float* color, const float* albedo, const float* normal, float* out, U32 w, U32 h, std::string& error) {
            auto& d = lane_.driver;
            try {
                gpu::Driver::check(d.cuCtxSetCurrent_p(d.context));
                if (!stream_) {
                    // At the GPU's highest priority, so that its kernels go ahead of the path tracer's queued blocks (off:
                    // XPU2_SESSION_RT_PRIORITY=0).
                    using Create = CUresult(CUDAAPI*)(CUstream*, unsigned int, int);
                    using Range = CUresult(CUDAAPI*)(int*, int*);
                    const auto create = reinterpret_cast<Create>(GetProcAddress(d.library, "cuStreamCreateWithPriority"));
                    const auto range = reinterpret_cast<Range>(GetProcAddress(d.library, "cuCtxGetStreamPriorityRange"));
                    const char* priority = std::getenv("XPU2_SESSION_RT_PRIORITY");
                    int least = 0, greatest = 0;
                    if (create && range && !(priority && priority[0] == '0') && range(&least, &greatest) == CUDA_SUCCESS)
                        gpu::Driver::check(create(&stream_, CU_STREAM_NON_BLOCKING, greatest));
                    else
                        gpu::Driver::check(d.cuStreamCreate_p(&stream_, CU_STREAM_NON_BLOCKING));
                }
                if (!done_) gpu::Driver::check(d.cuEventCreate_p(&done_, CU_EVENT_DISABLE_TIMING));
                const bool withAlbedo = mode_ == Raw || mode_ == Clean, withNormal = mode_ != NoGuides;
                if (!beauty_.handle) beauty_.create(lane_.optix_, withAlbedo, withNormal, upscale_);
                if (mode_ == Clean && !albedo_.handle) albedo_.create(lane_.optix_, false, false, false);
                const size_t bytes = size_t(w) * h * 3 * sizeof(float);
                // The picture out: twice the size each way where it upscales.
                const U32 ow = upscale_ ? 2 * w : w, oh = upscale_ ? 2 * h : h;
                const size_t outBytes = size_t(ow) * oh * 3 * sizeof(float);
                if (w != width_ || h != height_) {
                    buffers();
                    beauty_.setup(d, stream_, w, h, ow, oh);
                    if (albedo_.handle) albedo_.setup(d, stream_, w, h, w, h);
                    for (auto& i : intensity_) gpu::take(d, &i, 16);
                    for (size_t k = 0; k < 5; ++k) gpu::take(d, &images_[k], imageBytes_[k] = k == 3 ? outBytes : bytes);
                    gpu::Driver::check(d.cuMemAllocHost_v2_p(&host_, bytes * 3 + outBytes + 64));
                    width_ = w;
                    height_ = h;
                }
                float* host = static_cast<float*>(host_);
                const size_t n = size_t(w) * h * 3;
                std::copy(color, color + n, host);
                std::copy(albedo, albedo + n, host + n);
                std::copy(normal, normal + n, host + 2 * n);
                for (int i = 0; i < 3; ++i)
                    gpu::Driver::check(d.cuMemcpyHtoDAsync_v2_p(images_[i], host + i * n, bytes, stream_));
                auto image = [&](CUdeviceptr data, U32 iw = 0, U32 ih = 0) {
                    if (!iw) iw = w, ih = h;
                    OptixImage2D v{};
                    v.data = data;
                    v.width = iw;
                    v.height = ih;
                    v.rowStrideInBytes = iw * 3 * sizeof(float);
                    v.pixelStrideInBytes = 3 * sizeof(float);
                    v.format = OPTIX_PIXEL_FORMAT_FLOAT3;
                    return v;
                };
                OptixDenoiserGuideLayer guide{};
                if (withAlbedo) guide.albedo = image(images_[mode_ == Clean ? 4 : 1]);
                if (withNormal) guide.normal = image(images_[2]);
                if (mode_ == Clean) albedo_.invoke(stream_, image(images_[1]), image(images_[4]), OptixDenoiserGuideLayer{}, intensity_[1]);
                beauty_.invoke(stream_, image(images_[0]), image(images_[3], ow, oh), guide, intensity_[0]);
                const size_t outN = size_t(ow) * oh * 3;
                gpu::Driver::check(d.cuMemcpyDtoHAsync_v2_p(host + 3 * n, images_[3], outBytes, stream_));
                gpu::Driver::check(d.cuMemcpyDtoHAsync_v2_p(host + 3 * n + outN, intensity_[0], sizeof(float), stream_));
                gpu::Driver::check(d.cuEventRecord_p(done_, stream_));
                // Waited for by polling, as the lane's own work is: the context is not synchronized.
                for (;;) {
                    const CUresult e = d.cuEventQuery_p(done_);
                    if (e == CUDA_SUCCESS) break;
                    if (e != CUDA_ERROR_NOT_READY) gpu::Driver::check(e);
                    std::this_thread::sleep_for(std::chrono::microseconds(200));
                }
                std::copy(host + 3 * n, host + 3 * n + outN, out);
                if (std::getenv("XPU2_SESSION_RT_DEBUG") && !upscale_) {
                    // A diagnostic: the inputs' values that are not finite, the intensity OptiX found, how much it changed.
                    size_t bad[3] = {}, i = 0;
                    double change = 0;
                    for (const float* in : {color, albedo, normal}) {
                        for (size_t k = 0; k < n; ++k) bad[i] += !std::isfinite(in[k]);
                        ++i;
                    }
                    for (size_t k = 0; k < n; ++k) change += std::fabs(double(out[k]) - double(color[k]));
                    std::printf("XPU2: realtime denoise: not finite %zu %zu %zu, intensity %g, mean change %g\n", bad[0], bad[1], bad[2],
                                double(host[4 * n]), change / double(n));
                    std::fflush(stdout);
                }
                return true;
            } catch (const std::exception& e) {
                error = std::string("OptiX's denoiser: ") + e.what();
                return false;
            }
        }

    private:
        enum Mode { Clean, Raw, NormalOnly, NoGuides };
        // One OptiX denoiser (HDR model) with its state and scratch.
        struct Model {
            OptixDenoiser handle = nullptr;
            CUdeviceptr state = 0, scratch = 0;
            size_t stateBytes = 0, scratchBytes = 0;
            bool upscale = false;  // OptiX's UPSCALE2X (an AOV model): its picture out twice the size each way
            void create(OptixDeviceContext context, bool albedo, bool normal, bool twice) {
                OptixDenoiserOptions options{};
                options.guideAlbedo = albedo ? 1u : 0u;
                options.guideNormal = normal ? 1u : 0u;
                upscale = twice;
                gpu::ox(optixDenoiserCreate(context, twice ? OPTIX_DENOISER_MODEL_KIND_UPSCALE2X : OPTIX_DENOISER_MODEL_KIND_HDR, &options, &handle));
            }
            // w, h: the picture in; ow, oh: out (OptiX's memory sized by what it denoises into, set up by what comes in).
            void setup(gpu::Driver& d, CUstream stream, U32 w, U32 h, U32 ow, U32 oh) {
                OptixDenoiserSizes sizes{};
                gpu::ox(optixDenoiserComputeMemoryResources(handle, ow, oh, &sizes));
                stateBytes = sizes.stateSizeInBytes;
                scratchBytes = std::max({sizes.withoutOverlapScratchSizeInBytes, sizes.computeIntensitySizeInBytes, sizes.computeAverageColorSizeInBytes});
                gpu::take(d, &state, std::max<size_t>(stateBytes, 16));
                gpu::take(d, &scratch, std::max<size_t>(scratchBytes, 16));
                gpu::ox(optixDenoiserSetup(handle, stream, w, h, state, stateBytes, scratch, scratchBytes));
            }
            void invoke(CUstream stream, const OptixImage2D& input, const OptixImage2D& output, const OptixDenoiserGuideLayer& guide,
                        CUdeviceptr intensity) {
                OptixDenoiserLayer layer{};
                layer.input = input;
                layer.output = output;
                OptixDenoiserParams params{};
                if (upscale) {
                    // An AOV model goes by the picture's average colour (three floats) where the HDR one goes by its
                    // intensity.
                    gpu::ox(optixDenoiserComputeAverageColor(handle, stream, &layer.input, intensity, scratch, scratchBytes));
                    params.hdrAverageColor = intensity;
                } else {
                    gpu::ox(optixDenoiserComputeIntensity(handle, stream, &layer.input, intensity, scratch, scratchBytes));
                    params.hdrIntensity = intensity;
                }
                gpu::ox(optixDenoiserInvoke(handle, stream, &params, state, stateBytes, &guide, &layer, 1, 0, 0, scratch, scratchBytes));
            }
            void free(gpu::Driver& d) {
                gpu::give(d, &state, std::max<size_t>(stateBytes, 16));
                gpu::give(d, &scratch, std::max<size_t>(scratchBytes, 16));
            }
            void destroy(gpu::Driver& d) {
                free(d);
                if (handle) optixDenoiserDestroy(handle);
                handle = nullptr;
            }
        };
        void buffers() {
            auto& d = lane_.driver;
            beauty_.free(d);
            albedo_.free(d);
            for (auto& i : intensity_) gpu::give(d, &i, 16);
            for (size_t k = 0; k < 5; ++k) gpu::give(d, &images_[k], imageBytes_[k]);
            if (host_) d.cuMemFreeHost_p(host_);
            host_ = nullptr;
            width_ = height_ = 0;
        }
        void release() {
            auto& d = lane_.driver;
            if (d.context) d.cuCtxSetCurrent_p(d.context);
            if (stream_ && done_) {
                d.cuEventRecord_p(done_, stream_);
                while (d.cuEventQuery_p(done_) == CUDA_ERROR_NOT_READY) std::this_thread::sleep_for(std::chrono::microseconds(200));
            }
            buffers();
            beauty_.destroy(d);
            albedo_.destroy(d);
            if (done_) d.cuEventDestroy_v2_p(done_);
            done_ = nullptr;
            if (stream_) d.cuStreamDestroy_v2_p(stream_);
            stream_ = nullptr;
        }
        GpuLane& lane_;
        Mode mode_ = Clean;
        CUstream stream_ = nullptr;
        CUevent done_ = nullptr;
        Model beauty_, albedo_;
        bool upscale_ = false;
        CUdeviceptr intensity_[2] = {}, images_[5] = {};  // colour, albedo, normal, output, the albedo cleaned
        void* host_ = nullptr;
        size_t imageBytes_[5] = {};
        U32 width_ = 0, height_ = 0;
    };

private:
    struct Program;

public:
    void prepare(const cpu::PlanView& plan) {
        {
            // The scene's pinned buffers on the node nearest the card (multi_device.h).
            multi::OnNode near(options_.node);
            prepareOwn(plan);
        }
        if (followers_.empty()) return;
        forwardOrDrop([&](GpuLane& f) {
            if (multi::simulated("XPU2_SIMULATE_CARD_FAIL") == unsigned(f.options_.lane) && f.options_.lane)
                throw std::runtime_error("failed (simulated, XPU2_SIMULATE_CARD_FAIL)");
            f.prepare(plan);
        });
        // The card's memory as every lane left it: lanes sharing a card (XPU2_SIMULATE_CARDS) did not take it since.
        size_t freeBytes = 0, totalBytes = 0;
        forwardOrDrop([&](GpuLane& f) {
            if (f.freeAfterPrepare_ && f.memoryInfo(freeBytes, totalBytes)) f.freeAfterPrepare_ = freeBytes;
        });
        if (freeAfterPrepare_ && memoryInfo(freeBytes, totalBytes)) freeAfterPrepare_ = freeBytes;
    }
    void prepareOwn(const cpu::PlanView& plan) {
        cpu::need(plan && cpu::isSpatial(plan->domain), "Asynchronous GPU lane requires a spatial plan");
        cpu::need(plan->paths, "The GPU programs carry the path tracer only");
        {const std::string why = cpuOnly(plan); if (!why.empty()) throw cpu::Unsupported("the GPU leaves " + why + " to the CPU");}
        struct FilmsGone {
            std::vector<gpu::B>& held;
            ~FilmsGone() { held.clear(); }
        } filmsGone{hostFilms_};
        // Where the prepare's time goes (prepareLaps_, the session prints them): the scene before let go, meshes, the rest of the
        // records, textures, films.
        prepareLaps_.clear();
        auto prepareBegan = std::chrono::steady_clock::now();
        auto lap = [&](const char* what) {
            const auto now = std::chrono::steady_clock::now();
            prepareLaps_.push_back({what, std::chrono::duration<double>(now - prepareBegan).count()});
            prepareBegan = now;
        };
        if (plan_ && !otherSize(*plan)) holdHostFilms();
        gpu::B scratchBefore = std::move(scene_.scratch);
        plan_ = plan;
        scene_ = {};
        rheaMatter_.on = false;
        placedKeep_.clear();
        tops_.clear();
        lap("the scene before let go");
        // Its stacks before anything of it is on the card, so that what is measured as free there (fineBudget) is; and after its
        // program is made (stacksReady).
        Program& program = programFor(mapsVolumes(*plan), surface::tracesLens(plan->camera));
        program.fitStack(!plan->volumes.empty(), plan->subsurface);
        holdStacks(program);
        lap("its program");
        std::vector<OptixInstance> instances(plan->meshes.size());
        std::vector<mixed::Geometry> geometry;
        std::vector<surface::Lambert> materials;
        std::vector<shade::MaterialRecord> meshMaterials;
        std::vector<shade::MeshAttributes> meshAttributes;
        std::vector<OptixInstance> standIns;
        std::vector<MeshMotion> meshMotion(plan->meshes.size());
        std::map<const cpu::MeshData*, MeshEntry> nextCache;
        meshesReused_ = 0;
        for (unsigned i = 0; i < plan->meshes.size(); ++i) {
            const auto& m = *plan->meshes[i].data;
            if (standIn(plan->meshes[i])) {
                // Its box over every time step (radii too), twelve triangles: out of the surfaces' tree (visibility
                // 0, the index kept) and in the stand-ins', where a ray meeting it defers its sample.
                float lo[3] = {3.4e38f, 3.4e38f, 3.4e38f}, hi[3] = {-3.4e38f, -3.4e38f, -3.4e38f};
                auto grow = [&](float x, float y, float z, float r) {
                    const float p[3] = {x, y, z};
                    for (int a = 0; a < 3; ++a) {
                        lo[a] = std::min(lo[a], p[a] - r);
                        hi[a] = std::max(hi[a], p[a] + r);
                    }
                };
                // A shared instance's data is in its reference's space: its box is made of the placed vertices.
                const cpu::Mesh& entry = plan->meshes[i];
                auto points = [&](const std::vector<surface::V3>& ps) {
                    for (size_t k = 0; k < ps.size(); ++k) {
                        surface::V3 q = ps[k];
                        if (entry.instance) {
                            const float* x = entry.objectToWorld;
                            q = {ps[k].x * x[0] + ps[k].y * x[3] + ps[k].z * x[6] + x[9], ps[k].x * x[1] + ps[k].y * x[4] + ps[k].z * x[7] + x[10],
                                 ps[k].x * x[2] + ps[k].y * x[5] + ps[k].z * x[8] + x[11]};
                        }
                        grow(q.x, q.y, q.z, k < m.pointRadius.size() ? m.pointRadius[k] : 0.0f);
                    }
                };
                points(m.positions);
                for (const auto& s : m.steps) points(s);
                auto curvePoints = [&](const float* c, size_t n) {
                    for (size_t k = 0; 4 * k + 3 < n; ++k) grow(c[4 * k], c[4 * k + 1], c[4 * k + 2], std::fabs(c[4 * k + 3]));
                };
                curvePoints(m.curvePoints.data(), m.curvePoints.size());
                for (const auto& s : m.curveSteps) curvePoints(s.data(), s.size());
                if (lo[0] > hi[0]) lo[0] = lo[1] = lo[2] = hi[0] = hi[1] = hi[2] = 0.0f;
                static const cpu::Tri faces[12] = {{0, 4, 6}, {0, 6, 2}, {1, 3, 7}, {1, 7, 5}, {0, 1, 5}, {0, 5, 4},
                                                   {2, 6, 7}, {2, 7, 3}, {0, 2, 3}, {0, 3, 1}, {4, 5, 7}, {4, 7, 6}};
                std::vector<surface::V3> box;
                std::vector<cpu::Tri> boxFaces;
                auto addBox = [&](const float* l, const float* h) {
                    const unsigned first = unsigned(box.size());
                    for (int k = 0; k < 8; ++k) box.push_back({k & 1 ? h[0] : l[0], k & 2 ? h[1] : l[1], k & 4 ? h[2] : l[2]});
                    for (const auto& f : faces) boxFaces.push_back({first + f.a, first + f.b, first + f.c});
                };
                if (entry.cpuOnly && !m.points && m.steps.empty() && !m.curveBasis && !m.triangles.empty()) {
                    // A still mesh the card's budget left to the CPU lane (cpu::routeMeshes): a box round each run of
                    // ClusterTriangles of its triangles, in their order (a tessellation's come face by face, so a run
                    // is a patch of the surface), in place of one box round the whole: a ray deferred only where it
                    // passes near the mesh. Every triangle is inside its box, so no hit is lost.
                    constexpr size_t ClusterTriangles = 128;
                    auto placedAt = [&](U32 v) {
                        const surface::V3 p = m.positions[v];
                        if (!entry.instance) return p;
                        const float* x = entry.objectToWorld;
                        return surface::V3{p.x * x[0] + p.y * x[3] + p.z * x[6] + x[9], p.x * x[1] + p.y * x[4] + p.z * x[7] + x[10],
                                           p.x * x[2] + p.y * x[5] + p.z * x[8] + x[11]};
                    };
                    box.reserve((m.triangles.size() / ClusterTriangles + 1) * 8);
                    boxFaces.reserve((m.triangles.size() / ClusterTriangles + 1) * 12);
                    for (size_t first = 0; first < m.triangles.size(); first += ClusterTriangles) {
                        float l[3] = {3.4e38f, 3.4e38f, 3.4e38f}, h[3] = {-3.4e38f, -3.4e38f, -3.4e38f};
                        for (size_t k = first; k < std::min(m.triangles.size(), first + ClusterTriangles); ++k) {
                            const cpu::Tri& tr = m.triangles[k];
                            for (const U32 v : {tr.a, tr.b, tr.c}) {
                                const surface::V3 q = placedAt(v);
                                const float c[3] = {q.x, q.y, q.z};
                                for (int a = 0; a < 3; ++a) {
                                    l[a] = std::min(l[a], c[a]);
                                    h[a] = std::max(h[a], c[a]);
                                }
                            }
                        }
                        addBox(l, h);
                    }
                } else {
                    addBox(lo, hi);
                }
                auto vertices = upload(box.data(), box.size() * sizeof(surface::V3));
                auto indices = upload(boxFaces.data(), boxFaces.size() * sizeof(cpu::Tri));
                OptixBuildInput input{};
                unsigned flag = OPTIX_GEOMETRY_FLAG_DISABLE_ANYHIT;
                input.type = OPTIX_BUILD_INPUT_TYPE_TRIANGLES;
                auto& tri = input.triangleArray;
                tri.vertexBuffers = &vertices->pointer;
                tri.numVertices = unsigned(box.size());
                tri.vertexFormat = OPTIX_VERTEX_FORMAT_FLOAT3;
                tri.vertexStrideInBytes = sizeof(surface::V3);
                tri.indexBuffer = indices->pointer;
                tri.numIndexTriplets = unsigned(boxFaces.size());
                tri.indexFormat = OPTIX_INDICES_FORMAT_UNSIGNED_INT3;
                tri.indexStrideInBytes = sizeof(cpu::Tri);
                tri.flags = &flag;
                tri.numSbtRecords = 1;
                auto gas = build(input);
                auto& inst = instances[i];
                inst.transform[0] = inst.transform[5] = inst.transform[10] = 1;
                inst.instanceId = i;
                inst.visibilityMask = 0u;
                inst.flags = OPTIX_INSTANCE_FLAG_DISABLE_TRIANGLE_FACE_CULLING;
                inst.traversableHandle = gas.second;
                OptixInstance stand = inst;
                stand.visibilityMask = 0xffu;
                standIns.push_back(stand);
                geometry.push_back({reinterpret_cast<const surface::V3*>(vertices->pointer), reinterpret_cast<const surface::Triangle*>(indices->pointer),
                                    unsigned(box.size()), unsigned(boxFaces.size())});
                materials.push_back(surface::Lambert{});
                meshMaterials.push_back(shade::MaterialRecord{});
                meshAttributes.push_back(shade::MeshAttributes{});
                scene_.keep.insert(scene_.keep.end(), {vertices, indices, gas.first});
                continue;
            }
            if (m.curveBasis) {
                // Curves: a custom primitive a span, its box as OptixGPUCurve::getPrimitiveAabbs makes it; the curve
                // hit group's program (async_gpu.cu) runs MoonRay XPU's curve programs (curve_core.h).
                const curves::Set host = cpu::curveSet(m);
                // In motion, its boxes and control points at each time step (OptiX's keys, evenly over the shutter).
                std::vector<U64L> boxKeys, pointKeys;
                for (U32 step = 0; step < host.stepCount; ++step) {
                    curves::Set at = host;
                    at.points = step ? m.curveSteps[step - 1].data() : m.curvePoints.data();
                    at.stepCount = 1;
                    std::vector<OptixAabb> boxes(host.spanCount);
                    for (U32 k = 0; k < host.spanCount; ++k) {
                        float lower[3], upper[3];
                        curves::spanBounds(at, k, lower, upper);
                        boxes[k] = {lower[0], lower[1], lower[2], upper[0], upper[1], upper[2]};
                    }
                    auto stepBoxes = upload(boxes.data(), boxes.size() * sizeof(OptixAabb));
                    boxKeys.push_back(stepBoxes->pointer);
                    scene_.keep.push_back(stepBoxes);
                    if (step) {
                        const auto& s = m.curveSteps[step - 1];
                        auto stepPoints = upload(s.data(), s.size() * sizeof(float));
                        pointKeys.push_back(stepPoints->pointer);
                        scene_.keep.push_back(stepPoints);
                    }
                }
                auto points = upload(m.curvePoints.data(), m.curvePoints.size() * sizeof(float));
                auto spans = upload(m.curveSpans.data(), m.curveSpans.size() * sizeof(unsigned));
                auto counts = upload(m.curveSpanCounts.data(), m.curveSpanCounts.size() * sizeof(unsigned));
                OptixBuildInput input{};
                unsigned flag = OPTIX_GEOMETRY_FLAG_DISABLE_ANYHIT;
                input.type = OPTIX_BUILD_INPUT_TYPE_CUSTOM_PRIMITIVES;
                auto& custom = input.customPrimitiveArray;
                custom.aabbBuffers = boxKeys.data();
                custom.numPrimitives = host.spanCount;
                custom.strideInBytes = sizeof(OptixAabb);
                custom.flags = &flag;
                custom.numSbtRecords = 1;
                auto gas = build(input, host.stepCount);
                auto& inst = instances[i];
                inst.transform[0] = inst.transform[5] = inst.transform[10] = 1;
                inst.instanceId = i;
                inst.sbtOffset = 1;  // the curve hit group
                inst.visibilityMask = plan->meshes[i].visibility & 0xffu;  // its visibility (rdl2 VisibilityType)
                inst.traversableHandle = gas.second;
                geometry.push_back({nullptr, nullptr, 0, 0});
                materials.push_back(plan->materials.at(plan->meshes[i].material));
                meshMaterials.push_back(plan->materialRecords.at(plan->meshes[i].material));
                shade::MeshAttributes attributes;
                for (int k = 0; k < 12; ++k) attributes.worldToObject[k] = m.worldToObject[k];
                if (!m.prims.empty()) {
                    auto prims = upload(m.prims.data(), m.prims.size() * sizeof(shade::PrimAttr));
                    auto data = upload(m.primData.data(), std::max<size_t>(m.primData.size(), 1) * sizeof(float));
                    attributes.prims = reinterpret_cast<const shade::PrimAttr*>(prims->pointer);
                    attributes.primData = reinterpret_cast<const float*>(data->pointer);
                    attributes.primCount = U32(m.prims.size());
                    scene_.keep.push_back(prims);
                    scene_.keep.push_back(data);
                }
                attributes.curve = host;
                attributes.curve.points = reinterpret_cast<const float*>(points->pointer);
                attributes.curve.spans = reinterpret_cast<const U32*>(spans->pointer);
                attributes.curve.curveSpans = reinterpret_cast<const U32*>(counts->pointer);
                if (host.stepCount > 1) {
                    auto steps = upload(pointKeys.data(), pointKeys.size() * sizeof(U64L));
                    attributes.curve.steps = reinterpret_cast<const float* const*>(steps->pointer);
                    scene_.keep.push_back(steps);
                    meshMotion[i].steps = host.stepCount;
                    meshMotion[i].kind = MotionCurves;
                } else {
                    attributes.curve.steps = nullptr;
                }
                meshAttributes.push_back(attributes);
                scene_.keep.insert(scene_.keep.end(), {points, spans, counts, gas.first});
                continue;
            }
            if (m.points) {
                // Points: a custom primitive each, its box at each time step; the same hit group as curves, whose program
                // runs MoonRay's sphere test (points_core.h).
                auto centres = upload(m.positions.data(), m.positions.size() * sizeof(surface::V3));
                std::vector<U64L> centreKeys{centres->pointer}, boxKeys;
                scene_.keep.push_back(centres);
                for (const auto& s : m.steps) {
                    auto step = upload(s.data(), s.size() * sizeof(surface::V3));
                    centreKeys.push_back(step->pointer);
                    scene_.keep.push_back(step);
                }
                for (size_t step = 0; step < centreKeys.size(); ++step) {
                    const std::vector<surface::V3>& at = step ? m.steps[step - 1] : m.positions;
                    std::vector<OptixAabb> boxes(m.points);
                    for (unsigned k = 0; k < m.points; ++k) {
                        const float r = m.pointRadius[k];
                        boxes[k] = {at[k].x - r, at[k].y - r, at[k].z - r, at[k].x + r, at[k].y + r, at[k].z + r};
                    }
                    auto stepBoxes = upload(boxes.data(), boxes.size() * sizeof(OptixAabb));
                    boxKeys.push_back(stepBoxes->pointer);
                    scene_.keep.push_back(stepBoxes);
                }
                auto radii = upload(m.pointRadius.data(), m.pointRadius.size() * sizeof(float));
                OptixBuildInput input{};
                unsigned flag = OPTIX_GEOMETRY_FLAG_DISABLE_ANYHIT;
                input.type = OPTIX_BUILD_INPUT_TYPE_CUSTOM_PRIMITIVES;
                auto& custom = input.customPrimitiveArray;
                custom.aabbBuffers = boxKeys.data();
                custom.numPrimitives = m.points;
                custom.strideInBytes = sizeof(OptixAabb);
                custom.flags = &flag;
                custom.numSbtRecords = 1;
                auto gas = build(input, unsigned(boxKeys.size()));
                auto& inst = instances[i];
                inst.transform[0] = inst.transform[5] = inst.transform[10] = 1;
                inst.instanceId = i;
                inst.sbtOffset = 1;  // the curve hit group
                inst.visibilityMask = plan->meshes[i].visibility & 0xffu;
                inst.traversableHandle = gas.second;
                geometry.push_back({reinterpret_cast<const surface::V3*>(centres->pointer), nullptr, unsigned(m.positions.size()), 0});
                materials.push_back(plan->materials.at(plan->meshes[i].material));
                meshMaterials.push_back(plan->materialRecords.at(plan->meshes[i].material));
                shade::MeshAttributes attributes;
                for (int k = 0; k < 12; ++k) attributes.worldToObject[k] = m.worldToObject[k];
                if (!m.prims.empty()) {
                    auto prims = upload(m.prims.data(), m.prims.size() * sizeof(shade::PrimAttr));
                    auto data = upload(m.primData.data(), std::max<size_t>(m.primData.size(), 1) * sizeof(float));
                    attributes.prims = reinterpret_cast<const shade::PrimAttr*>(prims->pointer);
                    attributes.primData = reinterpret_cast<const float*>(data->pointer);
                    attributes.primCount = U32(m.prims.size());
                    scene_.keep.insert(scene_.keep.end(), {prims, data});
                }
                if (!m.steps.empty()) meshMotion[i] = uploadMotion(m, attributes, centreKeys, scene_.keep);
                meshMotion[i].pointRadius = reinterpret_cast<const float*>(radii->pointer);
                meshAttributes.push_back(attributes);
                scene_.keep.insert(scene_.keep.end(), {radii, gas.first});
                continue;
            }
            const bool surface = plan->meshes[i].material != ~0u;
            auto& inst = instances[i];
            inst.transform[0] = inst.transform[5] = inst.transform[10] = 1;
            inst.instanceId = i;
            // Visibility: a surface's (rdl2 VisibilityType, a ray's mask must share it) in the surfaces' tree; a mesh with
            // no material bounds a volume alone, so none there. Back faces are culled for a single-sided surface alone.
            inst.visibilityMask = surface ? (plan->meshes[i].visibility & 0xffu) : 0u;
            inst.flags = plan->meshes[i].singleSided ? OPTIX_INSTANCE_FLAG_NONE : OPTIX_INSTANCE_FLAG_DISABLE_TRIANGLE_FACE_CULLING;
            materials.push_back(surface ? plan->materials.at(plan->meshes[i].material) : surface::Lambert{});
            meshMaterials.push_back(surface ? plan->materialRecords.at(plan->meshes[i].material) : shade::MaterialRecord{});
            // The same mesh as the last plan's, or as an earlier mesh of this one (an instance's): its buffers,
            // structure and records again.
            if (auto here = nextCache.find(&m); here != nextCache.end()) {
                inst.traversableHandle = here->second.handle;
                geometry.push_back(here->second.geometry);
                meshAttributes.push_back(here->second.attributes);
                meshMotion[i] = here->second.motion;
                continue;
            }
            if (auto found = meshCache_.find(&m); found != meshCache_.end()) {
                MeshEntry entry = found->second;
                inst.traversableHandle = entry.handle;
                geometry.push_back(entry.geometry);
                meshAttributes.push_back(entry.attributes);
                meshMotion[i] = entry.motion;
                scene_.keep.insert(scene_.keep.end(), entry.keep.begin(), entry.keep.end());
                nextCache.emplace(&m, std::move(entry));
                ++meshesReused_;
                continue;
            }
            MeshEntry entry = meshOnCard(plan->meshes[i].data);
            inst.traversableHandle = entry.handle;
            geometry.push_back(entry.geometry);
            meshAttributes.push_back(entry.attributes);
            if (!m.steps.empty()) meshMotion[i] = entry.motion;
            scene_.keep.insert(scene_.keep.end(), entry.keep.begin(), entry.keep.end());
            nextCache.emplace(&m, std::move(entry));
        }
        // Shared instances (cpu::Mesh::instance): their data's structure under the instance's transform (OptiX's three rows
        // of four, for column vectors: the plan's rows vx, vy, vz and p are its columns), their records an instance's.
        for (unsigned i = 0; i < plan->meshes.size(); ++i) {
            const auto& e = plan->meshes[i];
            if (!e.instance || standIn(e)) continue;  // a stand-in's box is in world space already
            for (int r = 0; r < 3; ++r) {
                instances[i].transform[4 * r + 0] = e.objectToWorld[0 + r];
                instances[i].transform[4 * r + 1] = e.objectToWorld[3 + r];
                instances[i].transform[4 * r + 2] = e.objectToWorld[6 + r];
                instances[i].transform[4 * r + 3] = e.objectToWorld[9 + r];
            }
            shade::MeshAttributes& a = meshAttributes[i];
            a.instance = e.instance;
            for (int k = 0; k < 12; ++k) a.objectToWorld[k] = e.objectToWorld[k];
            for (int k = 0; k < 9; ++k) a.normalToWorld[k] = e.normalToWorld[k];
            for (int k = 0; k < 12; ++k) a.worldToObject[k] = e.worldToObject[k];
            if (!e.instancePrims.empty()) {
                auto prims = upload(e.instancePrims.data(), e.instancePrims.size() * sizeof(shade::PrimAttr));
                auto data = upload(e.instancePrimData.data(), std::max<size_t>(e.instancePrimData.size(), 1) * sizeof(float));
                a.instancePrims = reinterpret_cast<const shade::PrimAttr*>(prims->pointer);
                a.instancePrimData = reinterpret_cast<const float*>(data->pointer);
                a.instancePrimCount = U32(e.instancePrims.size());
                scene_.keep.insert(scene_.keep.end(), {prims, data});
            }
        }
        // Meshes the new plan no longer has leave the cache (their buffers with them once the scene lets go).
        meshCache_ = std::move(nextCache);
        poseRooms_.clear(), poseTables_.clear(), strandRooms_.clear(), strandTables_.clear();
        instances_ = instances;
        meshAttributesHost_ = meshAttributes;
        geometryHost_ = geometry;
        lap("meshes");
        buildTops(*plan);
        lap("top trees");
        // Volumes the GPU's programs do not render (volume::gpuRenders): their samples are deferred to the CPU lane too.
        {
            const volume::Grids hostGrids{plan->volumeGridViews.data(), U32(plan->volumeGridViews.size()), nullptr, 0.0f};
            for (const auto& v : plan->volumes)
                if (!volume::gpuRenders(v, hostGrids)) scene_.defersVolumes = true;
        }
        if (scene_.defersVolumes && !deferred_) {  // the ring the deferred samples go to (pinned: the host reads it after a launch)
            deferredCapacity_ = 1u << 22;
            deferred_ = pinned(size_t(deferredCapacity_) * sizeof(Parked));
        }
        // The stand-ins' tree, and the ring their deferred samples go to (pinned: the host reads it after a launch).
        if (!standIns.empty()) {
            auto standBuffer = upload(standIns.data(), standIns.size() * sizeof(OptixInstance));
            OptixBuildInput sinput{};
            sinput.type = OPTIX_BUILD_INPUT_TYPE_INSTANCES;
            sinput.instanceArray.instances = standBuffer->pointer;
            sinput.instanceArray.numInstances = unsigned(standIns.size());
            auto stop = build(sinput);
            scene_.standInTraversable = stop.second;
            scene_.keep.insert(scene_.keep.end(), {standBuffer, stop.first});
            if (!deferred_) {
                deferredCapacity_ = 1u << 22;
                deferred_ = pinned(size_t(deferredCapacity_) * sizeof(Parked));
            }
        }
        scene_.geometry = upload(geometry.data(), geometry.size() * sizeof(mixed::Geometry));
        scene_.materials = upload(materials.data(), materials.size() * sizeof(surface::Lambert));
        scene_.meshMotion = nullptr;
        for (const MeshMotion& motion : meshMotion)
            if (motion.steps || motion.pointRadius) {
                scene_.meshMotion = upload(meshMotion.data(), meshMotion.size() * sizeof(MeshMotion));
                break;
            }
        if (plan->paths) {
            // The lights with their textures' tables on the device: each Image's arrays, then the Image itself with
            // device pointers, which the light then points to.
            std::vector<lights::Light> deviceLights = plan->lights;
            lightTables_.clear();
            // The pictures of lights and of their filters that the card has already stay on it (the plan goes on with the same ones): an HDRI's
            // 384 MB went to it again with every scene made ready.
            std::map<const lights::ImageData*, CardPicture> picturesBefore;
            picturesBefore.swap(cardPictures_);
            const auto pictureOnCard = [&](const std::shared_ptr<lights::ImageData>& data) {
                CardPicture& at = cardPictures_[data.get()];
                if (!at.data) {
                    if (const auto had = picturesBefore.find(data.get()); had != picturesBefore.end()) at = std::move(had->second);
                    else {
                        at.data = data;
                        const auto keep = [&](const void* host, size_t bytes) {
                            at.keep.push_back(upload(host, bytes));
                            return at.keep.back()->pointer;
                        };
                        lights::Image view = data->view;
                        view.pixels = reinterpret_cast<const float*>(keep(data->pixels.data(), data->pixels.size() * sizeof(float)));
                        view.cdf = reinterpret_cast<const float*>(keep(data->cdf.data(), data->cdf.size() * sizeof(float)));
                        view.guide = reinterpret_cast<const U32*>(keep(data->guide.data(), data->guide.size() * sizeof(U32)));
                        view.dists = reinterpret_cast<const lights::Dist1D*>(keep(data->dists.data(), data->dists.size() * sizeof(lights::Dist1D)));
                        view.levels = reinterpret_cast<const lights::ImageLevel*>(keep(data->levels.data(), data->levels.size() * sizeof(lights::ImageLevel)));
                        at.image = reinterpret_cast<const lights::Image*>(keep(&view, sizeof(view)));
                    }
                }
                scene_.keep.insert(scene_.keep.end(), at.keep.begin(), at.keep.end());
                return at.image;
            };
            for (auto& l : deviceLights) {
                auto keep = [&](const void* host, size_t bytes) {
                    B b = upload(host, bytes);
                    scene_.keep.push_back(b);
                    return b->pointer;
                };
                // A mesh light's faces and sampling tree, likewise.
                if (l.mesh) {
                    const lights::MeshLightTables* tables = nullptr;
                    for (const auto& e : plan->meshLightTables)
                        if (&e.tables->view == l.mesh) tables = e.tables.get();
                    cpu::need(tables != nullptr, "A mesh light's faces are not the plan's");
                    lights::MeshLightData view = tables->view;
                    view.nodes = reinterpret_cast<const lights::MeshNode*>(keep(tables->nodes.data(), tables->nodes.size() * sizeof(lights::MeshNode)));
                    view.faces = reinterpret_cast<const lights::MeshFace*>(keep(tables->faces.data(), tables->faces.size() * sizeof(lights::MeshFace)));
                    view.vertices = reinterpret_cast<const surface::V3*>(keep(tables->vertices.data(), tables->vertices.size() * sizeof(surface::V3)));
                    const void* host = l.mesh;
                    l.mesh = reinterpret_cast<const lights::MeshLightData*>(keep(&view, sizeof(view)));
                    lightTables_[host] = l.mesh;
                }
                if (!l.image) continue;
                std::shared_ptr<lights::ImageData> data;
                for (const auto& d : plan->lightImages)
                    if (&d->view == l.image) data = d;
                cpu::need(data != nullptr, "A light's texture is not the plan's");
                const void* host = l.image;
                l.image = pictureOnCard(data);
                lightTables_[host] = l.image;
            }
            uploadLights(*plan, deviceLights);
            // The light filters (light_filter_core.h) and their tables, a cookie's texture on the device as a light's
            // (its arrays, then the Image with device pointers; one a light already took is shared).
            scene_.filters = scene_.filterLists = scene_.filterTables = scene_.meshFilterTable = nullptr;
            if (!plan->filterLists.empty()) {
                std::vector<lights::Filter> deviceFilters = plan->filters;
                for (auto& f : deviceFilters) {
                    if (!f.image) continue;
                    const auto known = lightTables_.find(f.image);
                    if (known != lightTables_.end()) {
                        f.image = static_cast<const lights::Image*>(known->second);
                        continue;
                    }
                    std::shared_ptr<lights::ImageData> data;
                    for (const auto& d : plan->filterImages)
                        if (&d->view == f.image) data = d;
                    for (const auto& d : plan->lightImages)
                        if (!data && &d->view == f.image) data = d;
                    cpu::need(data != nullptr, "A light filter's texture is not the plan's");
                    const void* host = f.image;
                    f.image = pictureOnCard(data);
                    lightTables_[host] = f.image;
                }
                scene_.filters = upload(deviceFilters.data(), deviceFilters.size() * sizeof(lights::Filter));
                scene_.filterLists = upload(plan->filterLists.data(), plan->filterLists.size() * sizeof(lights::FilterList));
                const std::vector<unsigned> tables = plan->filterTables.empty() ? std::vector<unsigned>{~0u} : plan->filterTables;
                scene_.filterTables = upload(tables.data(), tables.size() * sizeof(unsigned));
                scene_.meshFilterTable = upload(plan->meshFilterTable.data(), plan->meshFilterTable.size() * sizeof(unsigned));
            }
            uploadBooleans(*plan);
            uploadRounds(*plan);
            if (!plan->volumes.empty()) {
                scene_.volumes = upload(plan->volumes.data(), plan->volumes.size() * sizeof(volume::Shader));
                uploadRainOverlays(*plan);  // the rain curtains drawn as overlays, moved with them
                uploadGrids(*plan);
                uploadRegions(*plan);
                std::vector<int> meshVolumes;
                for (const auto& mesh : plan->meshes) meshVolumes.push_back(mesh.volume);
                scene_.meshVolumes = upload(meshVolumes.data(), meshVolumes.size() * sizeof(int));
            }
            if (plan->walkSequences)
                scene_.walkSequences = upload(plan->walkSequences->data(), plan->walkSequences->size() * sizeof(float));
            scene_.meshMaterials = upload(meshMaterials.data(), meshMaterials.size() * sizeof(shade::MaterialRecord));
            scene_.meshAttributes = upload(meshAttributes.data(), meshAttributes.size() * sizeof(shade::MeshAttributes));
            const std::vector<float> pool = plan->materialPool.empty() ? std::vector<float>{0.0f} : plan->materialPool;
            scene_.materialPool = upload(pool.data(), pool.size() * sizeof(float));
            // The render outputs' AOVs (aov_core.h): the schema's tables on the device, each mesh's geometry label, and
            // a sample's values and closest depths in its thread's scratch.
            aov::Tables t;
            aovChannels_ = aovClosest_ = aovClosestChannels_ = 0;
            aovEntries_.clear();
            aovScratch_ = 0;
            if (plan->aovs) {
                const aov::Plan& a = *plan->aovs;
                t = a.tables();
                t.primKeys = plan->aovPrimKeys.data();
                t.primCount = U32(plan->aovPrimKeys.size());
                auto put = [&](auto& pointer, size_t count) {
                    using T = std::remove_const_t<std::remove_pointer_t<std::remove_reference_t<decltype(pointer)>>>;
                    if (!pointer || !count) {
                        pointer = nullptr;
                        return;
                    }
                    B b = upload(pointer, count * sizeof(T));
                    scene_.keep.push_back(b);
                    pointer = reinterpret_cast<const T*>(b->pointer);
                };
                put(t.entries, t.count);
                put(t.lpe, size_t(t.lpeStates) * t.lpeStride);
                put(t.lpeValid, size_t(t.lpeStates) * t.lpeWords);
                put(t.materials, t.materialCount);
                put(t.labelLists, a.labelLists.size());
                put(t.primKeys, t.primCount);
                std::vector<int> labels;
                for (const auto& mesh : plan->meshes) labels.push_back(mesh.geomLabel);
                if (!labels.empty()) scene_.geomLabels = upload(labels.data(), labels.size() * sizeof(int));
                aovChannels_ = t.channels;
                aovClosest_ = t.closestCount;
                aovClosestChannels_ = 0;
                aovEntries_.assign(a.entries.begin(), a.entries.end());
                for (const aov::Entry& e : aovEntries_)
                    if (e.filter == aov::FilterClosest) aovClosestChannels_ += e.channels;
                if (aovChannels_) aovScratch_ = (size_t(2 * aovChannels_ + aovClosest_) * sizeof(float) + 15) & ~size_t(15);
            }
            scene_.aovTables = upload(&t, sizeof(t));
            // Cryptomatte's events a thread: a camera hit and two a presence layer.
            cryptoEvents_ = 0;
            cryptoScratch_ = 0;
            if (plan->aovs && plan->aovs->cryptomatte) {
                cryptoEvents_ = std::min<U32>(aov::CryptoMaxEvents, 2 * plan->maxPresenceDepth + 3);
                cryptoScratch_ = (size_t(cryptoEvents_) * sizeof(aov::CryptoEvent) + 15) & ~size_t(15);
            }
            movedLightSlots_ = U32(std::min(plan->lightMotion.size(), MovedLightSlots));
            movedLightsScratch_ = (movedLightSlots_ * sizeof(lights::Light) + (movedLightSlots_ + 1) * sizeof(U32) + 15) & ~size_t(15);
            if (!movedLightSlots_) movedLightsScratch_ = 0;
            // Two runs of map registers (a surface's, and its bump's shifted states), a third where the card runs a
            // mapped volume's maps (volume_core.h's GpuVolumeMaps: deviceVolumeMaps).
            const bool volumeMaps = mapsVolumes(*plan);
            volumeMaps_ = volumeMaps;
            registersScratch_ = (size_t((volumeMaps ? 3 : 2) * plan->mapRegisters) * sizeof(shade::Color) + 15) & ~size_t(15);
            const size_t threadScratch = scratchStride(plan->dwaSlots, plan->glitter) + aovScratch_ + cryptoScratch_ + movedLightsScratch_ + registersScratch_;
            // The launch the card has room for: the scratch at most a quarter of what is free, halved until it is.
            options_.launchThreads = cardThreads_;
            {
                size_t freeNow = 0, totalNow = 0;
                picturesBefore.clear();  // (those no light has any more)
                if (memoryInfo(freeNow, totalNow)) {
                    if (scratchBefore) freeNow += scratchBefore->bytes;
                    while (options_.launchThreads > MinLaunchThreads && size_t(options_.launchThreads) * threadScratch > freeNow / 4)
                        options_.launchThreads /= 2;
                }
            }
            if (std::getenv("XPU2_ASYNC_STACKS"))
                std::fprintf(stderr, "scratch: threads %u (card %u) of %zu bytes: %zu MB\n", options_.launchThreads, cardThreads_, threadScratch,
                             (size_t(options_.launchThreads) * threadScratch) >> 20);
            // (The one of the scene before, where it is large enough and not by much too large: realtime needs a little less than a render.)
            const size_t scratchBytes = size_t(options_.launchThreads) * threadScratch;
            if (scratchBefore && scratchBefore->bytes >= scratchBytes && scratchBefore->bytes - scratchBytes <= scratchBytes / 4)
                scene_.scratch = std::move(scratchBefore);
            else {
                scratchBefore.reset();
                gpu::Allocating what("each launch thread's scratch (materials, outputs, Cryptomatte)");
                scene_.scratch = device(scratchBytes);
            }
        }
        scratchBefore.reset();
        lap("lights, volumes, materials, outputs");
        uploadConfig(plan);
        if (cpu::gpuTextures(plan->domain)) prepareTextures(*plan);
        lap("textures");
        makeFilms(*plan);
        driver.drain();  // startup only: everything above has landed
        uploads_.clear();
        lap("films, and everything landed");
        {
            size_t totalBytes = 0;
            if (!memoryInfo(freeAfterPrepare_, totalBytes)) freeAfterPrepare_ = 0;
        }
    }
    std::vector<std::pair<const char*, double>> prepareLaps_;
    // The picture's films and outputs on the card, and the host's buffers they come back into, for a plan's size. What its
    // outputs are is known by now (prepareOwn).
    void makeFilms(const cpu::Plan& held) {
        const cpu::Plan* const plan = &held;
        filmOf_.reset();
        for (B* b : {&scene_.sums, &scene_.odd, &scene_.counts, &scene_.provSums, &scene_.provCounts, &scene_.aovs, &scene_.hostAovs, &scene_.aovClosest,
                     &scene_.hostAovClosest, &scene_.hostAovDepths, &scene_.heat, &scene_.hostHeat, &scene_.cryptoHeads, &scene_.cryptoNodes, &scene_.deepHeads,
                     &scene_.deepNodes, &scene_.hostSums, &scene_.hostOdd, &scene_.hostCounts, &scene_.hostProvSums, &scene_.hostProvCounts, &scene_.errors,
                     &scene_.hostErrors})
            b->reset();
        for (U32 s = 0; s < PassSlots; ++s) scene_.passMask[s].reset(), scene_.passBase[s].reset(), scene_.passStaging[s].reset();
        const size_t pixels = size_t(plan->width) * plan->height;
        gpu::Allocating films("the picture's films and outputs");
        scene_.sums = device(pixels * 4 * sizeof(double));
        scene_.odd = device(pixels * 4 * sizeof(double));
        scene_.counts = device(pixels * sizeof(U32));
        // The provisional film (partial shading): the provisional samples' sums and counts a pixel.
        scene_.provSums = device(pixels * 4 * sizeof(double));
        scene_.provCounts = device(pixels * sizeof(U32));
        // The AOV film (floats, as MoonRay's), the closest filter's words and the depths read from them, and the heat
        // map's seconds.
        if (aovChannels_) {
            scene_.aovs = device(pixels * aovChannels_ * sizeof(float));
            scene_.hostAovs = hostFilm(pixels * aovChannels_ * sizeof(float));
            if (aovClosestChannels_) {
                scene_.aovClosest = device(pixels * aovClosestChannels_ * sizeof(U64L));
                scene_.hostAovClosest = hostFilm(pixels * aovClosestChannels_ * sizeof(U64L));
                scene_.hostAovDepths = hostFilm(pixels * aovClosest_ * sizeof(float));
            }
        }
        if (plan->aovs && plan->aovs->heatMap) {
            scene_.heat = device(pixels * sizeof(double));
            scene_.hostHeat = hostFilm(pixels * sizeof(double));
            CUdevice dev;
            gpu::Driver::check(driver.cuDeviceGet_p(&dev, driver.ordinal));
            int kilohertz = 0;
            gpu::Driver::check(driver.cuDeviceGetAttribute_p(&kilohertz, CU_DEVICE_ATTRIBUTE_CLOCK_RATE, dev));
            secondsPerTick_ = kilohertz > 0 ? 1.0 / (double(kilohertz) * 1000.0) : 0.0;
        }
        scene_.aovInitDone = std::make_shared<gpu::Event>(driver);
        // Cryptomatte's fragment lists: a head a pixel and category, a lock a pixel, and the node pool (four fragments a
        // pixel and category; extras when an output writes positions, normals, beauty and the like).
        if (cryptoEvents_) {
            const aov::Plan& a = *plan->aovs;
            cryptoCategories_ = a.cryptoCategories;
            cryptoMultiPresence_ = a.cryptoMultiPresence ? 1u : 0u;
            cryptoExtras_ = 0;
            for (const aov::Output* o : a.all)
                if (o->result == aov::ResultCryptomatte)
                    for (int k = 0; k < 7; ++k) cryptoExtras_ |= o->cryptoExtra[k] ? 1u : 0u;
            cryptoNodeWords_ = cryptoExtras_ ? 26u : 5u;
            cryptoNodeCapacity_ = U32(std::min<size_t>(pixels * cryptoCategories_ * 4 + (size_t(1) << 20), size_t(0x7fffffff) / cryptoNodeWords_));
            scene_.cryptoHeads = device(pixels * cryptoCategories_ * sizeof(U32));
            gpu::Allocating what("Cryptomatte's fragments");
            scene_.cryptoNodes = device(size_t(cryptoNodeCapacity_) * cryptoNodeWords_ * sizeof(U32));
            scene_.cryptoNodeCount = device(sizeof(U32));
        }
        // Deep output's segment lists (aov_deep.h): a head a pixel, and the node pool (four segments a pixel and a
        // million more).
        deep_ = plan->aovs && plan->aovs->deep && plan->aovs->deepRefused.empty();
        if (deep_) {
            const aov::Plan& a = *plan->aovs;
            deepRes_ = aov::deepSubpixelRes(aov::deepFrameSpp(plan->adaptive, plan->maxSamples, plan->spp, plan->pixelSamples));
            deepCos_ = float(std::cos(double(a.deepCurvature) * 3.14159265358979323846 / 180.0));
            deepZ_ = a.deepZ;
            deepNodeCapacity_ = U32(std::min<size_t>(pixels * 4 + (size_t(1) << 20), size_t(0x7fffffff) / aov::DeepWords));
            scene_.deepHeads = device(pixels * sizeof(U32));
            gpu::Allocating what("deep output's segments");
            scene_.deepNodes = device(size_t(deepNodeCapacity_) * aov::DeepWords * sizeof(U32));
            scene_.deepNodeCount = device(sizeof(U32));
        }
        scene_.hostSums = hostFilm(pixels * 4 * sizeof(double));
        scene_.hostOdd = hostFilm(pixels * 4 * sizeof(double));
        scene_.hostCounts = hostFilm(pixels * sizeof(U32));
        scene_.hostProvSums = hostFilm(pixels * 4 * sizeof(double));
        scene_.hostProvCounts = hostFilm(pixels * sizeof(U32));
        scene_.filmDone = std::make_shared<gpu::Event>(driver);
        scene_.previewDone = std::make_shared<gpu::Event>(driver);
        const U32 tiles = ((plan->width + TileSize - 1) / TileSize) * ((plan->height + TileSize - 1) / TileSize);
        for (U32 s = 0; s < PassSlots; ++s) {
            scene_.passMask[s] = device(size_t(tiles) * sizeof(U64L));
            scene_.passBase[s] = device(pixels * sizeof(U32));
            scene_.passStaging[s] = pinned(size_t(tiles) * sizeof(U64L));
        }
        if (plan->adaptive) {
            scene_.errors = device(pixels * sizeof(float));
            scene_.hostErrors = hostFilm(pixels * sizeof(float));
            scene_.errorsDone = std::make_shared<gpu::Event>(driver);
        }
        passDone_.assign(MaxPasses, 0u);
    }
    // The host's films of the scene before, for the next one's picture where that is as large (prepareOwn holds them so long): over a gigabyte of
    // locked pages at 3840 x 2160, a quarter of a second to be had. What stands in them is an older picture's, as it is from one frame of a scene to
    // the next. (The card's own are given back before the next scene is made: what is free there is what its textures may take.)
    std::vector<gpu::B> hostFilms_;
    void holdHostFilms() {
        for (gpu::B* b : {&scene_.hostAovs, &scene_.hostAovClosest, &scene_.hostAovDepths, &scene_.hostHeat, &scene_.hostSums, &scene_.hostOdd, &scene_.hostCounts,
                     &scene_.hostProvSums, &scene_.hostProvCounts, &scene_.hostErrors})
            if (*b) hostFilms_.push_back(std::move(*b));
    }
    gpu::B hostFilm(size_t bytes) {
        const auto k = std::find_if(hostFilms_.begin(), hostFilms_.end(), [&](const gpu::B& b) { return b->bytes == bytes; });
        if (k == hostFilms_.end()) return pinned(bytes);
        gpu::B held = std::move(*k);
        hostFilms_.erase(k);
        return held;
    }

    // The film's rows a frame writes (a share of a frame, Rhizome: its region's rows): cleared as it begins and downloaded
    // as it ends, the rest left as they are (the next frames' shares clear their own). Unset: every row.
    void filmRows(U32 first, U32 end) {
        if (!followers_.empty()) forwardOrDrop([&](GpuLane& f) { f.filmRows(first, end); });
        rowFirst_ = first, rowEnd_ = end;
    }
    // A band of the film: its first pixel and its pixels.
    size_t bandStart() const { return size_t(std::min<U32>(rowFirst_, plan_->height)) * plan_->width; }
    size_t bandPixels() const {
        const U32 a = std::min<U32>(rowFirst_, plan_->height), e = std::min<U32>(rowEnd_, plan_->height);
        return e > a ? size_t(e - a) * plan_->width : 0;
    }
    void copyBand(const std::shared_ptr<gpu::Buffer>& h, const std::shared_ptr<gpu::Buffer>& d, size_t bytesPerPixel) {
        const size_t at = bandStart() * bytesPerPixel;
        gpu::Driver::check(driver.cuMemcpyDtoHAsync_v2_p(static_cast<char*>(h->host()) + at, d->pointer + at, bandPixels() * bytesPerPixel, stream_));
    }
    void clearBand(const std::shared_ptr<gpu::Buffer>& d, size_t wordsPerPixel) { memset32(d->pointer + bandStart() * wordsPerPixel * 4, 0, bandPixels() * wordsPerPixel); }
    U32 rowFirst_ = 0, rowEnd_ = ~0u;
    std::weak_ptr<const cpu::Plan> filmOf_;  // the plan of the frame whose film the card holds (begin)

    // Whether the film on the card is that of a frame of the plan there is, every launch of it done: the next may go on from it.
    bool filmStands() const { return filmIs(plan_); }
    // And whether it is that of a frame of this one, which may not be the card's any more.
    bool filmIs(const cpu::PlanView& plan) const {
        for (const auto& f : followers_)
            if (!f->filmIs(plan)) return false;
        return plan && filmOf_.lock() == plan && inFlight_.empty();
    }
    // The film there is goes on as that of the plan there is now, of the same picture with the same outputs, but for the tiles told of (not 0), whose
    // pixels are as before a frame's first sample. Between frames only. False: it cannot.
    bool filmGoesOn(const std::vector<std::uint64_t>& without) {
        if (scene_.heat || cryptoEvents_ || deep_ || !scene_.sums) return false;
        for (const auto& f : followers_) {
            f->use();
            const bool goes = f->filmGoesOn(without);
            use();
            if (!goes) return false;
        }
        const size_t wide = plan_->width, high = plan_->height, across = (wide + TileSize - 1) / TileSize;
        const auto set = [&](CUdeviceptr at, size_t pitch, unsigned value, size_t words, size_t rows) {
            gpu::Driver::check(driver.cuMemsetD2D32Async_p(at, pitch, value, words, rows, stream_));
        };
        unsigned most = 0;
        const float infinite = aov::infinity();
        std::memcpy(&most, &infinite, sizeof most);
        for (size_t tile = 0; tile < without.size();) {
            if (!without[tile]) {
                ++tile;
                continue;
            }
            // Those that lie beside each other, together.
            const size_t row = tile / across;
            size_t end = tile;
            while (end < without.size() && end < (row + 1) * across && without[end]) ++end;
            const size_t x = (tile - row * across) * TileSize, y = row * TileSize, pixel = y * wide + x;
            const size_t pixels = std::min(wide, x + (end - tile) * TileSize) - x, rows = std::min<size_t>(high, y + TileSize) - y;
            tile = end;
            const auto empty = [&](const B& film, size_t words, unsigned value) {
                if (film && words) set(film->pointer + pixel * words * 4, wide * words * 4, value, pixels * words, rows);
            };
            empty(scene_.sums, 8, 0), empty(scene_.odd, 8, 0), empty(scene_.counts, 1, 0);
            empty(scene_.aovs, aovChannels_, 0), empty(scene_.aovClosest, 2 * size_t(aovClosestChannels_), ~0u);
            // (A least and a greatest value, in the places that an output has of each pixel.)
            for (const aov::Entry& e : aovEntries_)
                for (size_t r = 0; r < rows && scene_.aovs && (e.filter == aov::FilterMin || e.filter == aov::FilterMax); ++r)
                    set(scene_.aovs->pointer + ((pixel + r * wide) * aovChannels_ + e.offset) * 4, size_t(aovChannels_) * 4,
                        e.filter == aov::FilterMin ? most : most | 0x80000000u, e.channels, pixels);
        }
        filmOf_ = plan_;
        return true;
    }
    // The samples each pixel has on the cards now, added to those given.
    void addCounts(std::vector<U32>& to) {
        for (const auto& f : followers_) f->use(), f->addCounts(to);
        if (!followers_.empty()) use();
        copyOut(scene_.hostCounts, scene_.counts, to.size() * sizeof(U32));
        driver.drain();
        const U32* const here = counts();
        for (size_t i = 0; i < to.size(); ++i) to[i] += here[i];
    }
    // Starts a frame: an empty film and empty queues. partial: texture misses finish from a coarser level as
    // provisional samples (never in the pass chain, which runs on the device alone).
    // halves: a uniform frame that keeps the odd-index samples' sums too, as an adaptive one does. Its ranges of samples are
    // taken as pass 0's (uploadPass: every pixel's, from its first sample on).
    // keep: the film stays as the last frame left it, and this one's samples are added to it (filmStands).
    void begin(U32 samplesPerChunk, bool adaptive = false, bool partial = false, bool halves = false, bool keep = false) {
        if (!followers_.empty()) forwardOrDrop([&](GpuLane& f) { f.begin(samplesPerChunk, adaptive, partial, halves, keep); });
        cpu::need(plan_ && inFlight_.empty(), "GPU frame overlap");
        rheaOutgrown_.clear();  // nothing out: freed at once
        cpu::need(!adaptive || single_ || programs_[1].pipeline, "No adaptive GPU program");
        program_ = &programs_[adaptive && !single_ ? 1 : 0];
        // A scene with volumes whose maps the card runs, or a camera that traces its lens: the program with that module.
        if (program_ == &programs_[0]) program_ = &programFor(volumeMaps_, surface::tracesLens(plan_->camera));
        itemsPerChunk_ = samplesPerChunk * TilePixels;
        adaptive_ = adaptive || halves;
        sizeParked(partial);
        program_->fitStack(!plan_->volumes.empty(), plan_->subsurface);
        holdStacks(*program_);
        if (!keep) clearBand(scene_.sums, 8), clearBand(scene_.odd, 8), clearBand(scene_.counts, 1);
        filmOf_ = plan_;
        std::fill(passDone_.begin(), passDone_.end(), 0u);
        clearBand(scene_.provSums, 8);
        clearBand(scene_.provCounts, 1);
        partial_ = partial;
        std::fill(profile_, profile_ + ProfileStages, 0ull);
        refineHead_ = 0;
        refinesOut_.clear();
        // With the device's state, whose count of deferred samples starts again: its second frame's were never taken for
        // the CPU lane, and a scene with motion blur or a volume only the CPU renders waited on them for good.
        deferredHead_ = 0;
        deferredOut_.clear();
        memset32(state_->pointer, 0, sizeof(DeviceState) / 4);
        if (safeStacks().load() && climbed_ != program_) firstLaunches();
        proveStacks(*program_);
        if (!keep && (aovChannels_ || scene_.heat || cryptoEvents_ || deep_)) {  // mode 4: the AOV film readied
            LaunchParams p = baseParams();
            p.mode = 4;
            auto& slot = takeParams(p);
            gpu::launched("frame start");
            ox(optixLaunch(program_->pipeline, stream_, slot.device->pointer, sizeof(LaunchParams), &program_->sbt, p.pixels, 1, 1));
            gpu::Driver::check(driver.cuEventRecord_p(scene_.aovInitDone->value, stream_));
            slot.done = scene_.aovInitDone;
        }
        published_ = 0;
        parkedTail_ = parkedIssued_ = 0;
        cut_ = false;
        rests_.clear(), aside_ = false;
        // The device's request ring restarts with its state; requested tiles not
        // yet loaded stay pending, and resident ones stay resident across frames.
        fine_.requestHead = 0;
        launches_ = 0;
        completed_ = {};
    }

    // Whether the card runs maps on this scene's volumes, by the program with the mapped volume module.
    static bool mapsVolumes(const cpu::Plan& plan) {
        if constexpr (volume::GpuVolumeMaps)
            for (const auto& v : plan.volumes)
                if (volume::pointMaps(v) && !v.mapsOnHost) return true;
        return false;
    }
    // That program, made the first time (the plain one where this build came without its module).
    Program& mappedReady() {
        if (!programs_[0].modules[VolumeMapsModule]) return programs_[0];
        if (!mapped_.pipeline) {
            OptixModule modules[ModuleCount];
            for (int i = 0; i < ModuleCount; ++i) modules[i] = programs_[0].modules[i];
            modules[VolumeModule] = programs_[0].modules[VolumeMapsModule];
            mapped_.create(*this, modules);
            mapped_.ownsModules = false;  // programs_[0]'s
        }
        return mapped_;
    }
    // The program a scene renders with, made the first time: with the mapped volume module where the card runs maps on its
    // volumes, and with the lens module's camera where its camera traces a lens. The modules but the lens's are the same,
    // compiled already: the pipeline alone is linked anew.
    Program& programFor(bool maps, bool lens) {
        Program& plain = maps ? mappedReady() : programs_[0];
        if (!lens) return plain;
        Program& to = lens_[&plain == &programs_[0] ? 0 : 1];
        if (!to.pipeline) {
            const OptixModule camera = lensReady();
            OptixModule modules[ModuleCount];
            for (int i = 0; i < ModuleCount; ++i) modules[i] = plain.modules[i];
            to.ownsModules = false;  // programs_[0]'s
            to.create(*this, modules, camera);
        }
        return to;
    }
    // The lens module compiled ahead, beside the rest (--compile-shaders). Where it cannot be, the rest are as they were:
    // the processor renders the scenes that ask for it (cpuOnly).
    void lensAhead() {
        if (options_.lensPtx.empty()) return;
        try {
            lensReady();
        } catch (const std::exception& e) {
            std::printf("MoonRay XPU2: a vintage camera's lens is left to the processor (its graphics card program: %s)\n", e.what());
            std::fflush(stdout);
        }
    }
    // The lens module, compiled for the first scene that asks for it, and from OptiX's cache after. It is small: one thread,
    // and no task of its own.
    OptixModule lensReady() {
        if (lensModule_) return lensModule_;
        cpu::need(!options_.lensPtx.empty(), "This XPU2 has no lens program for the graphics card");
        const auto began = std::chrono::steady_clock::now();
        const OptixPipelineCompileOptions po = pipelineOptions();
        OptixModuleCompileOptions mo{};
        mo.maxRegisterCount = OPTIX_COMPILE_DEFAULT_MAX_REGISTER_COUNT;
        mo.optLevel = OPTIX_COMPILE_OPTIMIZATION_DEFAULT;
        mo.debugLevel = OPTIX_COMPILE_DEBUG_LEVEL_NONE;
        char log[8192];
        size_t length = sizeof(log);
        if (optixModuleCreateFromPTX(optix_, &mo, &po, options_.lensPtx.data(), options_.lensPtx.size(), log, &length, &lensModule_) != OPTIX_SUCCESS) {
            lensModule_ = nullptr;
            lensNever() = true;
            throw std::runtime_error("OptiX module (the camera's lens): " + std::string(log, std::min(length, sizeof(log))));
        }
        std::printf("MoonRay XPU2: the program of the camera's lens is ready for the graphics card (%.2f s)\n",
                    std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count());
        std::fflush(stdout);
        return lensModule_;
    }

    // The stacks every scene needs (holdStacks), asked for as the lane is made ready, while the first scene is still being
    // planned, and after the lane's programs: once the driver has made them it takes 0.11 s over each pipeline more, where it took
    // 0.002 (an RTX 3090, driver 591.74). Rhea's light's comes from OptiX's cache in 0.02 s, on a thread of its own, and is
    // waited for so long; one compiled for the first time comes later.
    void stacksReady() {
        for (int i = 0; i < 25 && rheaLight_.state == RheaLight::Compiling; ++i) std::this_thread::sleep_for(std::chrono::milliseconds(4));
        if (rheaLight_.state == RheaLight::Compiled) rheaLightReady();
        programs_[0].fitStack(false, false);
        holdStacks(programs_[0]);
    }
    // The stacks of a program's threads. The driver keeps one for each thread the card runs at once, as large as the program
    // asks: 4 to 5.5 GB of an RTX 3090, more of a 4090. Left to the first launch, a driver refused that memory tells its caller
    // nothing: the launch goes out all the same and ends in CUDA error 719, the context broken (memory_ceiling.h). So they are
    // asked for by CUDA's own stack size, which answers; refused, the scene is given up with the reason, and nothing has failed
    // on the card. They are kept for the lane's life, and grow with what a scene needs (fitStack). Between launches only.
    // Beside the program's own, 12 KB a thread for OptiX: an RTX 3090's first launch took 11.4 KB a thread more than the stacks
    // set for it, whatever their size (driver 591.74, 2026-12-24). Where another card's takes more, proveStacks lets it.
    void holdStacks(const Program& p) {
        const size_t bytes = size_t(p.stackA) + p.stackB + p.stackC;
        if (bytes <= stacksHeld_) return;
        static const size_t besides = [] { const char* v = std::getenv("XPU2_STACK_EXTRA"); return size_t(v ? std::atoi(v) : 12288); }();
        CUresult e = CUDA_SUCCESS;
        size_t took = 0;
        const auto began = std::chrono::steady_clock::now();
        {
            ceiling::Open open;
            // Refused, asked again after a moment: Windows may be making its page file larger.
            for (int tries = 0; tries < 4; ++tries) {
                if (tries) std::this_thread::sleep_for(std::chrono::milliseconds(250));
                e = driver.cuCtxSetLimit_p(CU_LIMIT_STACK_SIZE, bytes + besides);
                if (e != CUDA_ERROR_OUT_OF_MEMORY) break;
            }
            took = open.taken();
        }
        driverBytes_ += took;
        if (e == CUDA_ERROR_OUT_OF_MEMORY) {
            size_t freeBytes = 0, totalBytes = 0;
            memoryInfo(freeBytes, totalBytes);
            const double gb = 1.0 / double(1ull << 30);
            char why[400];
            std::snprintf(why, sizeof why,
                          "the graphics driver has no memory for the stacks of XPU2's GPU programs (%.1f GB for the card's %u threads; the card has "
                          "%.1f of its %.1f GB free, and Windows can commit %.1f GB more, RAM and page file together): close other programs",
                          double(hardwareThreads()) * double(bytes + besides) * gb, hardwareThreads(), double(freeBytes) * gb, double(totalBytes) * gb,
                          double(ceiling::committable()) * gb);
            throw std::runtime_error(why);
        }
        // Any other answer: the launch makes them, as before.
        stacksHeld_ = bytes;
        if (std::getenv("XPU2_ASYNC_STACKS")) {
            std::printf("MoonRay XPU2: stacks held: %zu bytes a thread and %zu besides, the driver took %zu MB in %.0f ms (CUDA %d)\n", bytes, besides, took >> 20,
                        std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count() * 1e3, int(e));
            std::fflush(stdout);
        }
    }
    // The first launch with such stacks: one thread with nothing to do, waited for, with the limit on the session's memory still
    // out of the driver's way, for what OptiX takes with it (on another card, or with another driver, perhaps more of it). As a
    // frame begins, where all a launch is handed is made (parked_ among it: sizeParked), not as a scene is prepared.
    void proveStacks(const Program& p) {
        const size_t bytes = size_t(p.stackA) + p.stackB + p.stackC;
        if (bytes <= stacksProven_) return;
        ceiling::Open open;
        LaunchParams params = baseParams();
        params.mode = 4;
        params.pixels = 0;  // the thread returns at once
        auto& slot = takeParams(params);
        gpu::launched("first launch (one thread, nothing to do)");
        ox(optixLaunch(p.pipeline, stream_, slot.device->pointer, sizeof(LaunchParams), &p.sbt, 1, 1, 1));
        driver.drain();
        const size_t took = open.taken();
        driverBytes_ += took;
        stacksProven_ = bytes;
        if (std::getenv("XPU2_ASYNC_STACKS")) {
            std::printf("MoonRay XPU2: stacks proven: the first launch took %zu MB more\n", took >> 20);
            std::fflush(stdout);
        }
    }

    // The kit's second try after a program failed on this card (safe stacks): the pipeline's first launches one at a time, each
    // waited for, from the one that asks least. Where the second try fails too, the error then names the step: a tester's
    // RTX 4090 failed at "frame start" both times (2026-12-23), a launch that only clears the frame's outputs and fails on no
    // other card, and nothing said whether it was the program, its stacks, their number or what that launch writes.
    void firstLaunches() {
        climbed_ = program_;
        ceiling::Open open;
        const unsigned whole = program_->stackC, small = program_->stackBase ? std::min(whole, program_->stackBase) : whole;
        LaunchParams p = baseParams();
        const U32 all = p.pixels;
        p.mode = 4;
        p.pixels = 0;  // each thread returns at once
        const struct { const char* name; unsigned stack; U32 threads; } steps[] = {
            {"first launch: one thread, nothing to do, the smaller stack", small, 1},
            {"first launch: one thread, nothing to do, the whole stack", whole, 1},
            {"first launch: a thread for every pixel, nothing to do", whole, all}};
        for (const auto& step : steps) {
            if (step.stack != program_->stackC) {
                ox(optixPipelineSetStackSize(program_->pipeline, program_->stackA, program_->stackB, step.stack, 2));
                program_->stackC = step.stack;
            }
            auto& slot = takeParams(p);
            gpu::launched(step.name);
            ox(optixLaunch(program_->pipeline, stream_, slot.device->pointer, sizeof(LaunchParams), &program_->sbt, step.threads, 1, 1));
            driver.drain();
            std::printf("MoonRay XPU2: second try, %s: no error\n", step.name);
            std::fflush(stdout);
        }
        driverBytes_ += open.taken();
    }

    // The card brought up from its idle clocks, and kept from them, ahead of a drag (rhea/DESIGN.md 61). A few seconds with nothing to
    // do and an RTX 3090 runs at a tenth of its speed; whatever it is then given, it stays there for a quarter of a second more, and a
    // drag's first launch took all of it. Plain work: memory cleared, 0.2 ms of it a call at full speed, 5 at rest; waited for, so
    // that nothing has to wait behind it. False: there is no room for it.
    bool stir() {
        if (!stirred_) {
            if (stirless_) return false;
            try {
                stirred_ = device(size_t(16) << 20);
            } catch (const std::exception&) {
                stirless_ = true;
                return false;
            }
        }
        for (int k = 0; k < 8; ++k) gpu::Driver::check(driver.cuMemsetD8Async_p(stirred_->pointer, 0, stirred_->bytes, stream_));
        if (!stirDone_) stirDone_ = std::make_shared<gpu::Event>(driver);
        gpu::Driver::check(driver.cuEventRecord_p(stirDone_->value, stream_));
        while (!stirDone_->ready()) std::this_thread::yield();
        return true;
    }

    // Whether another launch may be queued now (at most two in flight).
    bool ready() const { return inFlight_.size() < 2 && paramsFree(); }
    unsigned inFlight() const { return unsigned(inFlight_.size()); }
    // Whether a frame's launch still runs on the card, or is queued to: anything sent to it now waits for those.
    bool rendering() const {
        for (const Flight& f : inFlight_)
            if (f.readback && f.readback->ended && driver.cuEventQuery_p(f.readback->ended->value) == CUDA_ERROR_NOT_READY) return true;
        return false;
    }
    // What a launch that left off had not begun (leaveOff): its items from begin up to end, their samples (about), and those at the most.
    struct Rest {
        U64 begin, end, samples, most;
    };
    // The samples waiting to be run again, and the items never begun.
    U64 parkedOutstanding() const {
        U64 waiting = parkedTail_ - parkedIssued_;
        for (const Rest& r : rests_) waiting += r.end - r.begin;
        return waiting;
    }
    U64 maxChunksPerLaunch() const { return options_.maxChunksPerLaunch; }

    // Publishes chunks through the mailbox ring and queues a launch that runs
    // them, after any provisional samples to render again in full (refines,
    // refineCount of them) and parked samples whose tiles have landed. Returns
    // false when there is nothing to run. rest: with no chunks, what a launch that left off had not begun (goOn).
    bool launch(const Chunk* chunks, U32 count, const Refine* refines = nullptr, U32 refineCount = 0, U64 samples = 0, const Rest* rest = nullptr) {
        cpu::need(ready() && count <= options_.maxChunksPerLaunch, "GPU launch backpressure");
        cpu::need(refineCount <= RefineInCapacity, "Too many provisional samples for one launch");
        // Tiles asked for so far land first, so every sample parked up to the last
        // readback may run again; one whose tile is still waiting parks again.
        // (Those set aside by a launch that left off wait for no tile.)
        if (tilesAsTheyCome_ && (parkedIssued_ == parkedTail_ || std::exchange(aside_, false))) landHeld();
        else commitTiles();
        const U64 parkedBegin = parkedIssued_, parkedEnd = parkedTail_;
        if (!count && parkedBegin == parkedEnd && !refineCount && !rest) return false;
        const U64 itemBegin = rest ? rest->begin : published_ * itemsPerChunk_, itemEnd = rest ? rest->end : (published_ + count) * itemsPerChunk_;
        // Each sample this launch runs makes at most one provisional sample, on top of those the launches in flight may.
        const U64 mayRefine = partial_ ? (rest ? rest->most : samples ? samples : U64(count) * itemsPerChunk_) + (parkedEnd - parkedBegin) + refineCount : 0;
        cpu::need(refineBound() + mayRefine <= refineCapacity_, "Provisional-sample ring would overflow");
        // The bounded queue: whatever this launch runs could park again, on top of
        // every launch still in flight (the host sizes launches, MEM-05).
        const U64 items = itemEnd - itemBegin + (parkedEnd - parkedBegin);
        cpu::need(!mayPark_ || parkedBound() - parkedBegin + items <= parkedCapacity_, "Parked-sample queue would overflow");
        // The ring may not overwrite chunks a queued launch still reads.
        cpu::need(published_ + count - oldestChunk() <= options_.ringChunks, "Mailbox ring full");
        const unsigned s = U32(launches_ % Slots);
        auto& staging = staging_[launches_ % staging_.size()];
        if (count) std::memcpy(staging->host(), chunks, size_t(count) * sizeof(Chunk));
        for (U32 done = 0; done < count;) {  // the ring wraps
            const U64 at = (published_ + done) % options_.ringChunks;
            const U32 n = U32(std::min<U64>(count - done, options_.ringChunks - at));
            gpu::Driver::check(driver.cuMemcpyHtoDAsync_v2_p(ring_->pointer + at * sizeof(Chunk),
                                                             static_cast<char*>(staging->host()) + size_t(done) * sizeof(Chunk),
                                                             size_t(n) * sizeof(Chunk), stream_));
            done += n;
        }
        memset32(state_->pointer + offsetof(DeviceState, claimed) + s * sizeof(U32), 0, 1);
        memset32(state_->pointer + offsetof(DeviceState, unparked) + s * sizeof(U32), 0, 1);
        memset32(state_->pointer + offsetof(DeviceState, refineClaimed) + s * sizeof(U32), 0, 1);
        // The slot's provisional samples: read by the device from pinned memory, which the launch four later reuses
        // (at most two are in flight).
        if (refineCount) std::memcpy(refineIn_[s]->host(), refines, size_t(refineCount) * sizeof(Refine));

        LaunchParams p = baseParams();
        p.slot = s;
        p.refineIn = reinterpret_cast<const Refine*>(refineIn_[s]->pointer);
        p.refineInCount = refineCount;
        p.itemBegin = itemBegin;
        p.itemEnd = itemEnd;
        p.parkedBegin = parkedBegin;
        p.parkedEnd = parkedEnd;
        p.mode = 0;
        auto& slot = takeParams(p);
        auto& r = readbacks_[launches_ % readbacks_.size()];
        if (!r.begun) {
            r.begun = std::make_shared<TimingEvent>(driver);
            r.ended = std::make_shared<TimingEvent>(driver);
        }
        gpu::Driver::check(driver.cuEventRecord_p(r.begun->value, stream_));
        gpu::launched("path tracing");
        ox(optixLaunch(program_->pipeline, stream_, slot.device->pointer, sizeof(LaunchParams), &program_->sbt,
                       options_.launchThreads, 1, 1));
        gpu::Driver::check(driver.cuEventRecord_p(r.ended->value, stream_));

        readBack(r);
        slot.done = r.done;
        Flight flight{launches_, rest ? rest->begin / itemsPerChunk_ : published_, count, parkedEnd - parkedBegin, items, gpu::StartClock::now(), &r};
        flight.itemBegin = itemBegin, flight.itemEnd = itemEnd, flight.most = rest ? rest->most : samples;
        flight.refines = refineCount;
        flight.mayRefine = mayRefine;
        flight.samples = samples;
        flight.params = static_cast<LaunchParams*>(slot.host->host());
        inFlight_.push_back(flight);
        published_ += count;
        parkedIssued_ = parkedEnd;
        ++launches_;
        return true;
    }

    // Cuts the launches out short, for a frame cancelled whose remaining samples nobody wants (RenderOptions::
    // cutShortOnCancel): each launch's claim counters are pushed past its items from a stream of the cut's own, through
    // the copy engine beside the running launch, so that its threads stop after the samples in hand; a launch queued
    // behind it the same as it begins (its counters are cleared in the lane's stream just before, launch()). Those samples end
    // too at the next surface they come to, set aside in no order and for nobody (async_material.cu, cutShort). What they
    // leave reaches no film: the next frame's begin() clears the device's state, behind the cut in the lane's stream.
    // A heavy dragon's coarse first pass took 11.8 s to finish its two launches out (131K samples each, about 22K a
    // second) after its full geometry was ready (2026-12-13). Not the pass chain's launches (their own counter).
    void cutShort() {
        if (cutLaunches(false)) cut_ = true;
    }

    // Held (Watch::hold: the mouse went down in Modo, or an edit is being read there): the launch out leaves the card to others within
    // milliseconds, and nothing it was given is lost. Windows gives the card to another program between two launches and never within one,
    // and one at rest lasts 0.15 s, up to half a second through a lens: for as long Modo's own viewport stood still at the start of each
    // orbit (rhea/DESIGN.md 70). Cut as a stopped frame's are, but with the counter's highest byte alone written: from then on claims are
    // past its items, and its paths end at the next surface they come to, set aside to be run again (parked), while the counter's other
    // bytes go on telling how far it had come. What it had not begun waits for goOn. A launch of more items than those bytes count, and the
    // pass chain's, run to their end.
    void leaveOff() { cutLaunches(true); }
    // Whether something waits to be gone on with; the first of it launched, its samples returned.
    bool leftOff() const { return !rests_.empty(); }
    U64 goOn() {
        const Rest rest = rests_.front();
        cpu::need(launch(nullptr, 0, nullptr, 0, rest.samples, &rest), "GPU launch lost");
        rests_.pop_front();
        return rest.samples;
    }

private:
    static constexpr U32 Counted = 1u << 24;  // the items that a claim counter's lower three bytes tell apart
    // Each launch out cut; kept: to be gone on with. Whether one was.
    bool cutLaunches(bool kept) {
        if (inFlight_.empty() || !state_ || !stream_) return false;
        if (!cutStream_) {
            gpu::Driver::check(driver.cuStreamCreate_p(&cutStream_, CU_STREAM_NON_BLOCKING));
            cutPast_ = pinned(sizeof(U32));
            *static_cast<U32*>(cutPast_->host()) = 0x80000000u;  // past any launch's items, far from wrapping
            cutDone_ = std::make_shared<TimingEvent>(driver);
        }
        bool cut = false;
        for (Flight& f : inFlight_) {
            if (f.chain || !f.readback || !f.readback->begun) continue;
            if (kept && (f.left || f.itemEnd - f.itemBegin + options_.launchThreads >= Counted)) continue;
            const size_t slot = size_t(f.launch % Slots) * sizeof(U32);
            // One not begun: its parameters, which the card copies from pinned memory only as it comes to them, name nothing
            // to run. (Its counters pushed past alone, its threads each had a sample in hand by the time the write came.)
            if (f.params && driver.cuEventQuery_p(f.readback->begun->value) == CUDA_ERROR_NOT_READY) {
                f.params->itemEnd = f.params->itemBegin;
                if (!kept) f.params->parkedEnd = f.params->parkedBegin, f.params->refineInCount = 0;
            }
            gpu::Driver::check(driver.cuStreamWaitEvent_p(cutStream_, f.readback->begun->value, 0));
            if (kept) {
                // (Those run again first are not its items: each is claimed, ends at its first surface, and is set aside once more.)
                gpu::Driver::check(driver.cuMemcpyHtoDAsync_v2_p(state_->pointer + offsetof(DeviceState, claimed) + slot + 3, static_cast<char*>(cutPast_->host()) + 3, 1, cutStream_));
                f.left = true;
            } else
                for (const size_t at : {offsetof(DeviceState, refineClaimed), offsetof(DeviceState, unparked), offsetof(DeviceState, claimed)})
                    gpu::Driver::check(driver.cuMemcpyHtoDAsync_v2_p(state_->pointer + at + slot, cutPast_->host(), sizeof(U32), cutStream_));
            cut = true;
        }
        if (!cut) return false;
        // What the lane's stream takes next (the next frame's state cleared), after the cut's writes.
        gpu::Driver::check(driver.cuEventRecord_p(cutDone_->value, cutStream_));
        gpu::Driver::check(driver.cuStreamWaitEvent_p(stream_, cutDone_->value, 0));
        // Sent to the card now: Windows' display driver holds a stream's commands in a batch until something asks after
        // them, and the writes waited there till the running launch had ended (8.35 s on the card, as long as one uncut).
        driver.cuEventQuery_p(cutDone_->value);  // not ready yet, as expected
        return true;
    }

public:

    // Collects the oldest launch if it has finished; never waits.
    bool poll(Completion& out) {
        if (inFlight_.empty() || !inFlight_.front().readback->done->ready()) return false;
        const auto f = inFlight_.front();
        inFlight_.pop_front();
        const auto& state = *static_cast<const DeviceState*>(f.readback->state->host());
        out.chunks = f.chunks;
        out.items = U64(f.chunks) * itemsPerChunk_;
        out.parkedRun = f.parked;
        out.refinesRun = f.refines;
        out.samples = f.samples;
        out.left = f.left;
        out.errors = state.errors;
        std::copy(state.profile, state.profile + ProfileStages, profile_);  // the frame's so far
        if (state.exceptionIndex && !exceptionLogged_) {
            exceptionLogged_ = true;
            std::fprintf(stderr, "XPU2: OptiX exception %d at launch index %u\n", int(state.exceptionCode), state.exceptionIndex - 1);
        }
        // The provisional samples this launch made (the ring is pinned: they are here once the launch is done).
        if (state.refineTail > refineHead_) {
            if (state.refineTail - refineHead_ > refineCapacity_) out.errors += 1;  // overflowed: the frame falls back
            const Refine* ring = static_cast<const Refine*>(refines_->host());
            for (U64 k = refineHead_; k < state.refineTail; ++k) refinesOut_.push_back(ring[k % refineCapacity_]);
            refineHead_ = state.refineTail;
        }
        // The samples this launch deferred to the CPU lane (the ring is pinned: they are here once the launch is done).
        if (deferred_ && state.deferredTail > deferredHead_) {
            if (state.deferredTail - deferredHead_ > deferredCapacity_) out.errors += 1;  // overflowed: the frame falls back
            const Parked* ring = static_cast<const Parked*>(deferred_->host());
            for (U64 k = deferredHead_; k < state.deferredTail; ++k) deferredOut_.push_back(ring[k % deferredCapacity_]);
            deferredHead_ = state.deferredTail;
        }
        float ms = 0;
        gpu::Driver::check(driver.cuEventElapsedTime_p(&ms, f.readback->begun->value, f.readback->ended->value));
        out.deviceSeconds = ms / 1000.0;
        parkedTail_ = cut_ ? parkedIssued_ : state.parkedTail;  // (of a launch cut short, none is run again)
        if (f.left && !cut_) {
            // Each thread claimed once in vain before it left (async_gpu.cu, Feed): the others are the items it had come to.
            const U64 claimed = state.claimed[f.launch % Slots] & (Counted - 1u), threads = options_.launchThreads, items = f.itemEnd - f.itemBegin;
            const U64 begun = std::min(items, claimed > threads ? claimed - threads : 0);
            if (begun < items) rests_.push_back({f.itemBegin + begun, f.itemEnd, f.samples * (items - begun) / items, f.most});
            aside_ = parkedTail_ > parkedIssued_;
        }
        // A frame sized not to park (sizeParked) that did: its small queue may have wrapped, so the frame is not trusted.
        cpu::need(mayPark_ || parkedTail_ - parkedIssued_ <= parkedCapacity_, "A sample parked in a frame sized not to park");
        if (adaptive_) std::copy(state.passDone, state.passDone + MaxPasses, passDone_.begin());
        if (f.chain) {
            chainState_ = state;
            ++chainsCollected_;
            // Seconds in each stage of the chain, summed over its steps.
            for (size_t i = 1; i < chain_.marks.size(); ++i) {
                float stage = 0;
                gpu::Driver::check(driver.cuEventElapsedTime_p(&stage, chain_.marks[i - 1]->value, chain_.marks[i]->value));
                chainStages_[(i - 1) % 4] += stage / 1000.0;
                if ((i - 1) % 4 == 3) chainRenders_.push_back(stage / 1000.0);
            }
        }
        // Samples parked by this launch may run once their tiles are committed,
        // which the next launch does before it starts (commitTiles).
        if (fine_.tiles) {
            const auto* requests = static_cast<const U32*>(f.readback->requests->host());
            for (U64 i = fine_.requestHead; i < state.requestTail; ++i)
                fine_.pending.push_back(requests[i % fine_.requestCapacity]);
            fine_.requestHead = state.requestTail;
            const auto* touched = static_cast<const unsigned char*>(f.readback->touched->host());
            for (U32 t = 1; t <= fine_.tiles; ++t)
                if (touched[t]) fine_.lastUse[t] = f.launch + 1;
        }
        completed_ = out;
        return true;
    }

    // Queues the device film's download; filmReady() says when it has landed.
    void downloadFilm() {
        if (!followers_.empty()) forward([&](GpuLane& f) { f.downloadFilm(); });
        filmAdded_ = false;
        cpu::need(inFlight_.empty(), "Film download before the last launch was collected");
        const size_t pixels = size_t(plan_->width) * plan_->height;
        copyBand(scene_.hostSums, scene_.sums, 4 * sizeof(double));
        copyBand(scene_.hostCounts, scene_.counts, sizeof(U32));
        copyBand(scene_.hostProvSums, scene_.provSums, 4 * sizeof(double));
        copyBand(scene_.hostProvCounts, scene_.provCounts, sizeof(U32));
        if (adaptive_) copyBand(scene_.hostOdd, scene_.odd, 4 * sizeof(double));
        if (aovChannels_) copyBand(scene_.hostAovs, scene_.aovs, aovChannels_ * sizeof(float));
        downloadClosest();
        if (scene_.heat) copyBand(scene_.hostHeat, scene_.heat, sizeof(double));
        if (chainsLaunched_) copyOut(chain_.hostPlanned, chain_.planned, pixels * sizeof(U32));
        gpu::Driver::check(driver.cuEventRecord_p(scene_.filmDone->value, stream_));
    }
    bool filmReady() {
        if (!scene_.filmDone->ready()) return false;
        if (followers_.empty() || filmAdded_) return true;
        if (!followersReady([](GpuLane& f) { return f.filmReady(); })) return false;
        addFollowers(true);
        filmAdded_ = true;
        return true;
    }
    // A copy of the device film as it will stand once the launches queued so far have finished, for a progressive
    // picture; previewReady() says when it has landed. Read through sums() and counts(); the frame's own download
    // (downloadFilm) writes the same copy.
    // A frame taken up from a resumable checkpoint (RenderOptions::resumeFrom): the card's film starts with the saved
    // samples' sums, odd-index sums and counts, so its passes' sample indices (passBase, from its counts) and its
    // errors go on from them. On this card's stream ahead of any launch; after begin().
    void seedFilm(const std::vector<double>& sums, const std::vector<double>& odd, const std::vector<U32>& counts) {
        const size_t pixels = size_t(plan_->width) * plan_->height;
        if (sums.size() != pixels * 4 || counts.size() != pixels) return;
        std::memcpy(scene_.hostSums->host(), sums.data(), pixels * 4 * sizeof(double));
        copyIn(scene_.sums, scene_.hostSums->host(), pixels * 4 * sizeof(double));
        if (odd.size() == pixels * 4) {
            std::memcpy(scene_.hostOdd->host(), odd.data(), pixels * 4 * sizeof(double));
            copyIn(scene_.odd, scene_.hostOdd->host(), pixels * 4 * sizeof(double));
        }
        std::memcpy(scene_.hostCounts->host(), counts.data(), pixels * sizeof(U32));
        copyIn(scene_.counts, scene_.hostCounts->host(), pixels * sizeof(U32));
        driver.drain();  // the staging buffers are the downloads' too
    }
    // halves: the odd-index samples' sums with it (a checkpoint's Beauty Aux).
    // provisional: the provisional film too, half as much again as the rest: only where a sample of this frame has been one.
    void downloadPreview(bool aovs = false, bool halves = false, bool provisional = true) {
        if (!followers_.empty()) forward([&](GpuLane& f) { f.downloadPreview(aovs, halves, provisional); });
        previewAdded_ = false, previewHalves_ = halves && adaptive_;
        const size_t pixels = size_t(plan_->width) * plan_->height;
        copyOut(scene_.hostSums, scene_.sums, pixels * 4 * sizeof(double));
        copyOut(scene_.hostCounts, scene_.counts, pixels * sizeof(U32));
        if (provisional) {
            copyOut(scene_.hostProvSums, scene_.provSums, pixels * 4 * sizeof(double));
            copyOut(scene_.hostProvCounts, scene_.provCounts, pixels * sizeof(U32));
        }
        if (previewHalves_) copyOut(scene_.hostOdd, scene_.odd, pixels * 4 * sizeof(double));
        if (aovs) {  // a preview of an AOV: its film too
            if (aovChannels_) copyOut(scene_.hostAovs, scene_.aovs, pixels * aovChannels_ * sizeof(float));
            downloadClosest();
            if (scene_.heat) copyOut(scene_.hostHeat, scene_.heat, pixels * sizeof(double));
        }
        gpu::Driver::check(driver.cuEventRecord_p(scene_.previewDone->value, stream_));
    }
    bool previewReady() {
        if (!scene_.previewDone->ready()) return false;
        if (followers_.empty() || previewAdded_) return true;
        if (!followersReady([](GpuLane& f) { return f.previewReady(); })) return false;
        addFollowers(false, previewHalves_);
        previewAdded_ = true;
        return true;
    }
    template <class F>
    bool followersReady(F&& ready) {
        bool all = true;
        for (const auto& f : followers_) {
            f->use();
            all = ready(*f) && all;
        }
        use();
        return all;
    }
    // The followers' downloaded films added into this lane's host copy: sums, counts, the odd sums where they came with
    // them (a whole film's, a checkpoint's) and a whole film's render times. Their AOVs are merged by the renderer,
    // which holds the outputs' filters (async_render.h, addCardAovs).
    void addFollowers(bool whole, bool halves = false) {
        // The film's band (filmRows): the rows the frame wrote, the others as they were.
        const size_t from = bandStart(), pixels = from + bandPixels();
        double* sums = static_cast<double*>(scene_.hostSums->host());
        U32* counts = static_cast<U32*>(scene_.hostCounts->host());
        for (const auto& f : followers_) {
            const double* s = f->sums();
            const U32* c = f->counts();
            for (size_t i = from * 4; i < pixels * 4; ++i) sums[i] += s[i];
            for (size_t i = from; i < pixels; ++i) counts[i] += c[i];
            if ((whole || halves) && adaptive_ && scene_.hostOdd && f->scene_.hostOdd) {
                double* odd = static_cast<double*>(scene_.hostOdd->host());
                const double* o = f->odd();
                for (size_t i = from * 4; i < pixels * 4; ++i) odd[i] += o[i];
            }
            if (whole && scene_.hostHeat && f->scene_.hostHeat) {
                double* heat = static_cast<double*>(scene_.hostHeat->host());
                const double* h = f->heat();
                for (size_t i = from; i < pixels; ++i) heat[i] += h[i];
            }
        }
    }
    // The closest filter's words downloaded with the AOV film; read apart into its values and depths when the film is
    // next read (landClosest): a word's high half the depth's ordered bits (mergeAovs), its low half the value's.
    void downloadClosest() {
        if (!aovClosestChannels_) return;
        copyBand(scene_.hostAovClosest, scene_.aovClosest, aovClosestChannels_ * sizeof(U64L));
        closestLanded_ = false;
    }
    void landClosest() const {
        if (closestLanded_ || !aovClosestChannels_) return;
        closestLanded_ = true;
        const size_t pixels = bandStart() + bandPixels();
        const U64L* words = static_cast<const U64L*>(scene_.hostAovClosest->host());
        float* values = static_cast<float*>(scene_.hostAovs->host());
        float* depths = static_cast<float*>(scene_.hostAovDepths->host());
        auto f = [](U32 w) {
            float v;
            std::memcpy(&v, &w, sizeof v);
            return v;
        };
        for (size_t p = bandStart(); p < pixels; ++p) {
            const U64L* k = words + p * aovClosestChannels_;
            U32 at = 0;
            for (const aov::Entry& e : aovEntries_) {
                if (e.filter != aov::FilterClosest) continue;
                float depth = aov::infinity();
                for (U32 c = 0; c < e.channels; ++c) {
                    const U64L w = k[at + c];
                    if (w == ~0ull) continue;  // no sample set it: the film's own 0 and +inf
                    const U32 o = U32(w >> 32);
                    depth = f(o & 0x80000000u ? o & 0x7fffffffu : ~o);
                    values[p * aovChannels_ + e.offset + c] = f(U32(w));
                }
                depths[p * aovClosest_ + e.closest] = depth;
                at += e.channels;
            }
        }
    }
    const double* sums() const { return static_cast<const double*>(scene_.hostSums->host()); }
    const double* odd() const { return static_cast<const double*>(scene_.hostOdd->host()); }
    bool halves() const { return adaptive_; }  // the card keeps the odd-index samples' sums
    const U32* counts() const { return static_cast<const U32*>(scene_.hostCounts->host()); }
    // The downloaded provisional film (partial shading): its sums and counts a pixel, before the CPU lane's renders
    // in full of its samples are taken out (HostFilm::settle).
    const double* provSums() const { return static_cast<const double*>(scene_.hostProvSums->host()); }
    const U32* provCounts() const { return static_cast<const U32*>(scene_.hostProvCounts->host()); }
    // The provisional samples made since the last call, for the host's queue (async_render.h).
    void takeRefines(std::vector<Refine>& out) {
        out.insert(out.end(), refinesOut_.begin(), refinesOut_.end());
        refinesOut_.clear();
    }
    // Whether a fine-detail tile is resident (0: not known, never), so a provisional sample needing it may go back
    // to the GPU; landTiles() commits those asked for so far first.
    bool tileResident(U32 tile) const { return tile && tile < fine_.tileSlot.size() && fine_.tileSlot[tile] != NoSlot; }  // flat ones too
    void landTiles() { commitTiles(); }
    // XPU2_SESSION_TILE_LOG=1: each batch of texture tiles is said, and what each second of a frame went to (async_render.h): the
    // seconds the feeder gave to tiles since the lane was made, and the tiles asked for that the card has yet to get.
    static bool tileLog() {
        static const bool on = [] { const char* v = std::getenv("XPU2_SESSION_TILE_LOG"); return v && v[0] == '1'; }();
        return on;
    }
    double tileSeconds() const { return tileSeconds_; }
    size_t tilesAsked() const { return fine_.pending.size() + fine_.away.size(); }
    // The tiles asked for sent up as far as the host holds them; the others read from the disk on threads of their own, the card
    // going on (a level coarser there meanwhile), and sent up by a later call. True: none is still being read. A hard disk busy
    // for another program held a drag's picture 0.65 s, and the feeder 0.5 s between two launches (a stop unseen), for ten
    // tiles (the user's Cobra, 2026-12-23). A frame that ends has them all (commitTiles takes back those being read), and waits
    // as ever for the first frames' tiles, loaded ahead of their asking; a drag's picture (ahead: false) leaves those to it.
    // They are read a part at a time, the oldest asked for first, as many as a quarter of a second or so brings (readPart_), so
    // that they come bit by bit: a large picture asks for 100,000 and more in its first second.
    // XPU2_SESSION_TILES_BESIDE=0: every tile waited for; 1: beside realtime's frames alone; else a render's too.
    static int tilesBeside() {
        static const int beside = [] { const char* v = std::getenv("XPU2_SESSION_TILES_BESIDE"); return v ? std::atoi(v) : 2; }();
        return beside;
    }
    bool landHeld(bool ahead = true) {
        collectRead();
        if (!fine_.tiles) return true;
        if (!tilesBeside() || fine_.awayFailed || (ahead && fine_.prefetchAt < fine_.prefetch.size())) {
            commitTiles();
            return true;
        }
        if (tilesRead_.valid() && !fine_.away.empty() && fine_.pending.size() == leftToRead_) return false;  // nothing came, and nothing more is asked for
        const auto missing = std::stable_partition(fine_.pending.begin(), fine_.pending.end(), [&](U32 tile) {
            const auto& source = fine_.sources[tile];
            return fine_.tileSlot[tile] != NoSlot || !source.mip || !source.mip->load || source.mip->pages[source.page];
        });
        std::vector<U32> rest(missing, fine_.pending.end());
        fine_.pending.erase(missing, fine_.pending.end());
        const bool sent = fine_.pending.empty() || freeParamSlots() >= 2;
        if (sent && !fine_.pending.empty()) sendTiles();
        if (rest.empty()) return fine_.away.empty();
        if (tilesRead_.valid()) {  // one reading at a time: these with the next
            fine_.pending.insert(fine_.pending.end(), rest.begin(), rest.end());
            leftToRead_ = sent ? fine_.pending.size() : ~size_t(0);
            return false;
        }
        if (rest.size() > readPart_) {
            fine_.pending.insert(fine_.pending.end(), rest.begin() + std::ptrdiff_t(readPart_), rest.end());
            rest.resize(readPart_);
        }
        leftToRead_ = sent ? fine_.pending.size() : ~size_t(0);
        // A render's go before the processor's own samples, which keep every core busy: the card, many times as quick, has a sample
        // to render again for each that is late. Behind a realtime picture's threads.
        try {
            tilesRead_ = std::async(std::launch::async, [sources = unread(rest), node = options_.node, soon = tilesSoon_]() -> double {
                multi::OnNode near(node);
                SetThreadPriority(GetCurrentThread(), soon ? THREAD_PRIORITY_ABOVE_NORMAL : THREAD_PRIORITY_BELOW_NORMAL);
                const auto began = std::chrono::steady_clock::now();
                try {
                    decode(sources, node);
                } catch (...) {
                    return -1.0;
                }
                return std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
            });
        } catch (const std::system_error&) {  // no more threads to be had
            fine_.pending.insert(fine_.pending.end(), rest.begin(), rest.end());
            commitTiles();
            return true;
        }
        tilesReadOf_ = plan_;
        fine_.away = std::move(rest);
        return false;
    }
    // Whether a frame's launches go on without the tiles still on the disk (landHeld), and whether those are read before the
    // processor's samples: told by each frame.
    void tilesAsTheyCome(bool on, bool soon = false) { tilesAsTheyCome_ = on, tilesSoon_ = soon; }
    bool partial() const { return partial_; }
    // The GPU profile (XPU2_PROFILE): the frame's clock ticks in each stage (ProfileStage), as of the last launch collected.
    const U64L* profile() const { return profile_; }
    // The chunks a launch with refineCount provisional samples may take without overflowing their ring.
    U32 chunkRoom(U32 refineCount) const {
        if (!partial_) return options_.maxChunksPerLaunch;
        const U64 used = refineBound() + refineCount + (parkedTail_ - parkedIssued_);
        return used >= refineCapacity_ ? 0u : U32(std::min<U64>(options_.maxChunksPerLaunch, (refineCapacity_ - used) / itemsPerChunk_));
    }
    // The samples it may take so, whatever its chunks hold; short of a cell's, which are claimed at once.
    U64 sampleRoom(U32 refineCount) const {
        if (!partial_) return ~0ull;
        const U64 used = refineBound() + refineCount + (parkedTail_ - parkedIssued_) + (1u << 17);
        return used >= refineCapacity_ ? 0 : refineCapacity_ - used;
    }
    static constexpr U32 RefineInCapacity = 1u << 17;  // provisional samples one launch renders again
    U32 launchThreads() const { return options_.launchThreads; }
    // The downloaded AOV film (null: none): the accumulators a pixel, the closest filter's depths, the seconds.
    const float* aovs() const {
        landClosest();
        return scene_.hostAovs ? static_cast<const float*>(scene_.hostAovs->host()) : nullptr;
    }
    const float* aovDepths() const {
        landClosest();
        return scene_.hostAovDepths ? static_cast<const float*>(scene_.hostAovDepths->host()) : nullptr;
    }
    const double* heat() const { return scene_.hostHeat ? static_cast<const double*>(scene_.hostHeat->host()) : nullptr; }
    // The device's Cryptomatte fragments into the host's buffer (after the film has landed; waits for the copies).
    void mergeCrypto(aov::CryptoBuffer& into) {
        if (!followers_.empty()) forward([&](GpuLane& f) { f.mergeCrypto(into); });
        if (!cryptoEvents_ || into.empty()) return;
        const size_t pixels = size_t(plan_->width) * plan_->height;
        B countHost = pinned(sizeof(U32)), headsHost = pinned(pixels * cryptoCategories_ * sizeof(U32));
        copyOut(countHost, scene_.cryptoNodeCount, sizeof(U32));
        copyOut(headsHost, scene_.cryptoHeads, pixels * cryptoCategories_ * sizeof(U32));
        driver.drain();  // the frame's end
        const U32 count = std::min(*static_cast<const U32*>(countHost->host()), cryptoNodeCapacity_);
        const U32* heads = static_cast<const U32*>(headsHost->host());
        B nodesHost;
        if (count) {
            nodesHost = pinned(size_t(count) * cryptoNodeWords_ * sizeof(U32));
            copyOut(nodesHost, scene_.cryptoNodes, size_t(count) * cryptoNodeWords_ * sizeof(U32));
            driver.drain();
        }
        const U32* nodes = count ? static_cast<const U32*>(nodesHost->host()) : nullptr;
        auto f = [](U32 w) {
            float v;
            std::memcpy(&v, &w, sizeof v);
            return v;
        };
        for (size_t p = 0; p < pixels; ++p)
            for (U32 c = 0; c < cryptoCategories_ && c < into.categories(); ++c) {
                // The list holds the newest first: merged oldest first, as the host's would have kept them.
                std::vector<U32> order;
                for (U32 n = heads[p * cryptoCategories_ + c]; n != ~0u && n < count; n = nodes[size_t(n) * cryptoNodeWords_]) order.push_back(n);
                for (auto it = order.rbegin(); it != order.rend(); ++it) {
                    const U32* m = nodes + size_t(*it) * cryptoNodeWords_;
                    aov::CryptoBuffer::Fragment g{f(m[1]), f(m[2]), {0, 0, 0}, {0, 0, 0}, {0, 0, 0}, {0, 0, 0, 0}, {0, 0, 0}, {0, 0, 0}, {0, 0}, m[4], m[3]};
                    if (cryptoExtras_) {
                        const U32* x = m + 5;
                        g.position = V3{f(x[0]), f(x[1]), f(x[2])};
                        g.p0 = V3{f(x[3]), f(x[4]), f(x[5])};
                        g.normal = V3{f(x[6]), f(x[7]), f(x[8])};
                        for (int k = 0; k < 4; ++k) g.beauty[k] = f(x[9 + k]);
                        g.refP = V3{f(x[13]), f(x[14]), f(x[15])};
                        g.refN = V3{f(x[16]), f(x[17]), f(x[18])};
                        g.uv[0] = f(x[19]);
                        g.uv[1] = f(x[20]);
                    }
                    into.merge(p, c, g);
                }
            }
    }

    // Deep output: the card's segments (its lists, oldest first) into the host's film by the merge rule (DeepFilm::merge).
    void mergeDeep(aov::DeepFilm& into) {
        if (!followers_.empty()) forward([&](GpuLane& f) { f.mergeDeep(into); });
        if (!deep_ || into.empty()) return;
        const size_t pixels = size_t(plan_->width) * plan_->height;
        B countHost = pinned(sizeof(U32)), headsHost = pinned(pixels * sizeof(U32));
        copyOut(countHost, scene_.deepNodeCount, sizeof(U32));
        copyOut(headsHost, scene_.deepHeads, pixels * sizeof(U32));
        driver.drain();  // the frame's end
        const U32 count = std::min(*static_cast<const U32*>(countHost->host()), deepNodeCapacity_);
        if (!count) return;
        const U32* heads = static_cast<const U32*>(headsHost->host());
        B nodesHost = pinned(size_t(count) * aov::DeepWords * sizeof(U32));
        copyOut(nodesHost, scene_.deepNodes, size_t(count) * aov::DeepWords * sizeof(U32));
        driver.drain();
        const U32* nodes = static_cast<const U32*>(nodesHost->host());
        auto f = [](U32 w) {
            float v;
            std::memcpy(&v, &w, sizeof v);
            return v;
        };
        std::vector<U32> order;
        for (size_t p = 0; p < pixels; ++p) {
            order.clear();
            for (U32 n = heads[p]; n != ~0u && n < count; n = nodes[size_t(n) * aov::DeepWords + aov::DeepNext]) order.push_back(n);
            for (auto it = order.rbegin(); it != order.rend(); ++it) {
                const U32* m = nodes + size_t(*it) * aov::DeepWords;
                aov::DeepFilm::Segment g;
                for (U32 i = 0; i < aov::DeepMaxIds; ++i) g.ids[i] = f(m[aov::DeepId0 + i]);
                g.first = f(m[aov::DeepFirst]);
                g.rayZ = f(m[aov::DeepRayZ]);
                g.normal = surface::V3{f(m[aov::DeepNx]), f(m[aov::DeepNy]), f(m[aov::DeepNz])};
                g.front = f(m[aov::DeepFront]);
                g.back = f(m[aov::DeepBack]);
                g.maskLo = m[aov::DeepMaskLo];
                g.maskHi = m[aov::DeepMaskHi];
                g.alpha = f(m[aov::DeepAlpha]);
                g.weight = f(m[aov::DeepWeight]);
                for (int c = 0; c < 3; ++c) g.rgb[c] = f(m[aov::DeepR + c]);
                into.merge(p, g);
            }
        }
    }

    // Adaptive frames. Every pixel's error, worked out on the device behind the
    // launches already queued (they finish first, on the same stream); only the
    // errors cross to the host, for its error trees.
    void requestErrors() {
        LaunchParams p = baseParams();
        p.mode = 2;
        auto& slot = takeParams(p);
        gpu::launched("noise estimate");
        ox(optixLaunch(program_->pipeline, stream_, slot.device->pointer, sizeof(LaunchParams), &program_->sbt, p.pixels, 1, 1));
        copyOut(scene_.hostErrors, scene_.errors, size_t(p.pixels) * sizeof(float));
        if (countsWithErrors_) {  // to pool them: the film's sums, odd sums and counts, apart from the pictures' copy
            const size_t pixels = p.pixels;
            if (!errorCounts_ || errorCounts_->bytes != pixels * sizeof(U32)) {
                errorSums_ = pinned(pixels * 4 * sizeof(double));
                errorOdd_ = pinned(pixels * 4 * sizeof(double));
                errorCounts_ = pinned(pixels * sizeof(U32));
            }
            copyOut(errorSums_, scene_.sums, pixels * 4 * sizeof(double));
            copyOut(errorOdd_, scene_.odd, pixels * 4 * sizeof(double));
            copyOut(errorCounts_, scene_.counts, pixels * sizeof(U32));
        }
        gpu::Driver::check(driver.cuEventRecord_p(scene_.errorsDone->value, stream_));
        slot.done = scene_.errorsDone;
        if (!followers_.empty()) {
            forward([&](GpuLane& f) { f.requestErrors(); });
            errorsPooled_ = false;
        }
    }
    // Rhea's launches beside a frame's: while one stands, what Rhea asks of the card (its first hits, its store's copies, its
    // smoothing and lines) goes to a stream, parameter slots and a pipeline of their own, so that it neither waits for
    // XPU2's launches nor is refused by them. At a move of the camera at rest the stopped frame's two launches are still out
    // (0.4 to 1 s on the user's Hyundai, 65,536 threads each with a path in hand): phase one was traced and looked up on the
    // CPU instead, 0.6 to 0.8 s where the card takes hundredths. OptiX runs two launches at once only on separate pipelines
    // (optixLaunch): this one is the same ray generation, miss and hit programs without the callables, which those modes
    // never call, linked anew from the programs compiled, nothing compiled for it. XPU2_RHEA_BESIDE=0: none (the lane's own,
    // with nothing of a frame's out, as before).
    struct Beside {
        GpuLane& lane;
        const bool on;
        explicit Beside(GpuLane& l) : lane(l), on(l.besideReady()) {
            if (on) swap();
        }
        ~Beside() {
            if (on) swap();
        }
        Beside(const Beside&) = delete;
        Beside& operator=(const Beside&) = delete;
        void swap() const {
            std::swap(lane.stream_, lane.besideStream_);
            std::swap(lane.params_, lane.besideParams_);
        }
        bool free() const { return on || lane.inFlight_.empty(); }
        OptixPipeline pipeline() const { return on ? lane.programs_[0].beside : lane.program_->pipeline; }
        const OptixShaderBindingTable* sbt() const { return on ? &lane.programs_[0].sbt : &lane.program_->sbt; }
    };
    // Its pipeline, stream and slots, made once (false: none, or it could not be made). Called ahead by a realtime session.
    bool besideReady() {
        if (besideTried_) return besideStream_ != nullptr;
        besideTried_ = true;
        if (const char* v = std::getenv("XPU2_RHEA_BESIDE"); v && *v == '0') return false;
        const auto began = std::chrono::steady_clock::now();
        try {
            programs_[0].createBeside(*this);
            for (auto& p : besideParams_) {
                p.host = pinned(sizeof(LaunchParams));
                p.device = device(sizeof(LaunchParams));
                p.done = std::make_shared<gpu::Event>(driver);
            }
            gpu::Driver::check(driver.cuStreamCreate_p(&besideStream_, CU_STREAM_NON_BLOCKING));
        } catch (const std::exception& e) {
            std::printf("MoonRay XPU2: Rhea: no launches beside XPU2's: %s\n", e.what());
            for (auto& p : besideParams_) p = {};
            return false;
        }
        std::printf("MoonRay XPU2: Rhea: its launches go beside XPU2's (a pipeline of its own, %u bytes of stack, made in %.3f s)\n",
                    programs_[0].besideStack, std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count());
        std::fflush(stdout);
        return true;
    }
    // Rhea's phase one (rhea/object_warp.h, realtime alone): the first hits of count rays on this card at once, each as the
    // path tracer's own (GpuBackend::trace, launch mode 5), the card's traversal flat in the scene's size where the CPU's
    // grows with it. Beside a frame's launches (Beside), or only with none out where it has no pipeline of its own; and a frame
    // begun on this scene before (its buffers made); false otherwise, the caller's CPU tracing them.
    // looks: each hit's lookup in Rhea's store on the card (rheaStoreSync, rheaStoreView; rhea/DESIGN.md 37), or none.
    bool firstHits(const surface::Ray* rays, size_t count, resume::Hit* out, rheastore::Look* looks = nullptr) {
        if (!count) return true;
        return firstHitsBegin(rays, count, looks != nullptr) && firstHitsEnd(out, looks);
    }
    // Rhea's store on the card (rhea_store_core.h; rhea/DESIGN.md 37): its table's slots sent whole (whole, or another size
    // than the copy's), else only the ranges of slots given (those written since the last sending). The bytes sent.
    // extras: each slot's view-dependent sums (rheastore::Extra), or none. (Pageable host memory: each copy is staged
    // before it returns, so the store may change after.)
    // grads: each slot's slope sums (rheastore::Grad: the sparse cache, rhea/DESIGN.md 43), or none.
    // stop: asked between pieces of it (the kit's next command waits); the slots not sent then are put in left, for a later
    // sending (none where the whole was to go: the next sends it whole).
    size_t rheaStoreSync(const rheastore::Entry* slots, const rheastore::Extra* extras, size_t count, bool whole,
                         const std::vector<std::pair<size_t, size_t>>& ranges, const rheastore::Grad* grads = nullptr,
                         const std::function<bool()>* stop = nullptr, std::vector<std::pair<size_t, size_t>>* left = nullptr, bool patient = true) {
        // (patient: a room the card has yet to copy is waited for; else the rest is left for the next call, as at a stop.)
        if (left) left->clear();
        if (!count) {
            rheaStoreSlots_ = 0, rheaViewReady_ = false;
            return 0;
        }
        const Beside beside(*this);
        const auto began = std::chrono::steady_clock::now();
        size_t sent = 0;
        const bool all = whole || !rheaStoreDevice_ || rheaStoreSlots_ != count || (extras != nullptr) != rheaStoreExtras_ ||
                         (grads != nullptr) != rheaStoreGrads_;
        struct Part {
            B& buffer;
            const char* host;
            size_t size;
        };
        std::vector<Part> parts{{rheaStoreDevice_, reinterpret_cast<const char*>(slots), sizeof(rheastore::Entry)}};
        if (extras) parts.push_back({rheaExtrasDevice_, reinterpret_cast<const char*>(extras), sizeof(rheastore::Extra)});
        if (grads) parts.push_back({rheaGradsDevice_, reinterpret_cast<const char*>(grads), sizeof(rheastore::Grad)});
        if (all)
            for (Part& p : parts) {
                // Room for the store to double in (64 MB at most), and the buffer it outgrew kept till the next frame begins:
                // CUDA's freeing of memory waits for every launch out, here before a camera move's first picture.
                const size_t bytes = count * p.size;
                if (p.buffer && p.buffer->bytes >= bytes) continue;
                if (p.buffer) rheaOutgrown_.push_back(std::move(p.buffer));
                p.buffer = device(bytes + std::min<size_t>(bytes, size_t(64) << 20));
            }
        rheaStoreSlots_ = count, rheaStoreExtras_ = extras != nullptr, rheaStoreGrads_ = grads != nullptr;
        if (all) storePartly_ = true;
        const auto made = std::chrono::steady_clock::now();
        const std::vector<std::pair<size_t, size_t>> everything{{0, count}};
        const std::vector<std::pair<size_t, size_t>>& going = all ? everything : ranges;
        // Through page-locked rooms of the lane's own, each filled on several threads (rheaFills) and left behind as the card copies it:
        // handed over from the store's own memory, half a megabyte at a time, each piece waited for Windows' display driver to have
        // taken the one before, and a store of 300 MB took 0.3 to 0.6 s of a drag's first step.
        size_t slot = 0;
        for (const Part& p : parts) slot += p.size;
        const size_t piece = std::max<size_t>(1, StoreRoom / slot);
        std::vector<StoreCopy> copies;
        size_t filled = 0;
        const auto taken = [&] {
            auto& room = storeRooms_[storeNext_ % storeRooms_.size()];
            return room.host && !room.gone->ready();
        };
        const auto leave = [&] {
            if (copies.empty()) return;
            auto& room = storeRooms_[storeNext_++ % storeRooms_.size()];
            if (!room.host) room.host = pinned(StoreRoom), room.gone = std::make_shared<gpu::Event>(driver);
            else while (!room.gone->ready()) std::this_thread::yield();
            char* const to = static_cast<char*>(room.host->host());
            constexpr size_t Share = size_t(1) << 18;
            const auto fill = [&](size_t k) {   // so much of the room, whatever parts of the store it holds
                for (const StoreCopy& c : copies) {
                    const size_t from = std::max(c.at, k * Share), until = std::min(c.at + c.bytes, (k + 1) * Share);
                    if (from < until) std::memcpy(to + from, c.host + (from - c.at), until - from);
                }
            };
            const size_t shares = (filled + Share - 1) / Share;
            if (rheaFills && shares > 1) rheaFills(shares, fill);
            else for (size_t k = 0; k < shares; ++k) fill(k);
            for (const StoreCopy& c : copies) gpu::Driver::check(driver.cuMemcpyHtoDAsync_v2_p(c.to, to + c.at, c.bytes, stream_));
            gpu::Driver::check(driver.cuEventRecord_p(room.gone->value, stream_));
            room.gone->ready();  // (sent off now, not when something next asks after it)
            sent += filled, filled = 0, copies.clear();
        };
        for (size_t k = 0; k < going.size(); ++k)
            for (size_t from = going[k].first; from < going[k].second;) {
                if (copies.empty() && ((stop && *stop && (*stop)()) || (!patient && left && taken()))) {
                    // The rest goes with the next sending: what has gone stays (a store grown since the last, begun anew each time it was
                    // stopped, was sent whole by the step that had stopped it).
                    if (!left) rheaStoreSlots_ = 0, rheaViewReady_ = false;
                    else {
                        left->emplace_back(from, going[k].second);
                        left->insert(left->end(), going.begin() + std::ptrdiff_t(k) + 1, going.end());
                    }
                    return sent;
                }
                const size_t many = std::min(going[k].second - from, piece - filled / slot);
                for (const Part& p : parts) copies.push_back({p.buffer->pointer + from * p.size, p.host + from * p.size, many * p.size, filled}), filled += many * p.size;
                from += many;
                if (filled / slot >= piece) leave();
            }
        leave();
        if (const double took = std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count(); took > 0.05)
            std::printf("MoonRay XPU2: Rhea: %.0f MB of the light learned sent to the graphics card in %.0f ms%s (room for it made in %.0f ms)\n", double(sent) / 1048576.0, took * 1e3,
                        storePartly_ ? ", all of it" : "", std::chrono::duration<double>(made - began).count() * 1e3);
        storePartly_ = false;
        return sent;
    }
    // Whether the card has a store of light of its own to look things up in, however old: every cell of it, some of them as they were the
    // time before while a sending is under way. Not where that began it anew, as after the store has grown: the rest is no cell's then.
    bool rheaStoreThere() const { return rheaStoreDevice_ && rheaStoreSlots_ && !storePartly_; }
    // So many jobs shared among the session's threads (rheaStoreSync's filling; none: on the caller's own).
    std::function<void(size_t, const std::function<void(size_t)>&)> rheaFills;
    // The store's copy set apart, as the store itself is (Realtime::lampsChanged), for the light that stands while lamps change
    // (rhea/DESIGN.md 60); made: that light's own number. A drag's first step has it here then, and need not send it again.
    void rheaStands(U64 made) {
        RheaLight& r = rheaLight_;
        if (!rheaStoreDevice_ || !rheaStoreSlots_) return;  // (sent when it is asked for: rheaLaunch)
        for (B* b : {&r.stood, &r.stoodGrads})
            if (*b) rheaOutgrown_.push_back(std::move(*b));
        r.stood = std::move(rheaStoreDevice_), r.stoodGrads = rheaStoreGrads_ ? std::move(rheaGradsDevice_) : nullptr;
        rheaStoreDevice_ = nullptr, rheaGradsDevice_ = nullptr;
        rheaStoreSlots_ = 0, rheaViewReady_ = false, r.stoodMade = made;
    }
    // A view's lookup settings (the slots and mask filled in here); false where no store is on the card.
    bool rheaStoreView(const rheastore::View& v) {
        rheaViewReady_ = false;
        if (!rheaStoreDevice_ || !rheaStoreSlots_ || (rheaStoreSlots_ & (rheaStoreSlots_ - 1))) return false;
        const Beside beside(*this);
        rheaViewHost_ = v;
        rheaViewHost_.slots = reinterpret_cast<const rheastore::Entry*>(rheaStoreDevice_->pointer);
        rheaViewHost_.mask = rheaStoreSlots_ - 1;
        rheaViewHost_.extras = rheaStoreExtras_ ? reinterpret_cast<const rheastore::Extra*>(rheaExtrasDevice_->pointer) : nullptr;
        rheaViewHost_.grads = rheaStoreGrads_ ? reinterpret_cast<const rheastore::Grad*>(rheaGradsDevice_->pointer) : nullptr;
        if (!rheaViewDevice_) rheaViewDevice_ = device(sizeof(rheastore::View));
        copyIn(rheaViewDevice_, &rheaViewHost_, sizeof(rheastore::View));
        rheaViewReady_ = true;
        return true;
    }
    // firstHits in two: the launch queued (false: not taken, as firstHits), then its hits waited for and copied out (false:
    // none queued). Between them the caller works on (Rhea's coarse picture while the card traces the fine grid).
    bool firstHitsBegin(const surface::Ray* rays, size_t count, bool looks = false) {
        if (!count || firstPending_) return false;
        const Beside beside(*this);
        if (!beside.free() || !paramsFree() || !program_ || !plan_ || !scene_.config || !scene_.materials || !scene_.aovTables || !scene_.geometry ||
            !ring_ || !state_ || !parked_ || !lowFlags_ || !refines_ || !scene_.provSums || !scene_.provCounts || !scene_.sums ||
            !scene_.counts || !scene_.odd || count > 0xffffffffull)
            return false;
        for (U32 s = 0; s < PassSlots; ++s)
            if (!scene_.passMask[s] || !scene_.passBase[s]) return false;
        const size_t rayBytes = count * sizeof(surface::Ray), hitBytes = count * sizeof(resume::Hit);
        // (With room for a view half as full again: a drag's outlines, more at each step, had 25 MB made anew each time, 6 to
        // 12 ms; and a buffer outgrown is let go when the next frame begins, CUDA's freeing waiting for every launch.)
        auto room = [&](B& b, size_t bytes) {
            if (b && b->bytes >= bytes) return;
            if (b) rheaOutgrown_.push_back(std::move(b));
            b = device(bytes + bytes / 2);
        };
        if (!firstRaysHost_ || firstRaysHost_->bytes < rayBytes) ensure(firstRaysHost_, rayBytes + rayBytes / 2);
        if (!firstHitsHost_ || firstHitsHost_->bytes < hitBytes) ensure(firstHitsHost_, hitBytes + hitBytes / 2);
        room(firstRaysDevice_, rayBytes);
        room(firstHitsDevice_, hitBytes);
        if (!firstHitsDone_) firstHitsDone_ = std::make_shared<gpu::Event>(driver);
        std::memcpy(firstRaysHost_->host(), rays, rayBytes);
        copyIn(firstRaysDevice_, firstRaysHost_->host(), rayBytes);
        LaunchParams p = baseParams();
        p.mode = 5;
        p.firstHitRays = reinterpret_cast<const surface::Ray*>(firstRaysDevice_->pointer);
        p.firstHits = reinterpret_cast<resume::Hit*>(firstHitsDevice_->pointer);
        p.firstHitCount = U32(count);
        firstLooking_ = looks && rheaViewReady_;
        const size_t lookBytes = count * sizeof(rheastore::Look);
        if (firstLooking_) {
            ensure(firstLooksHost_, lookBytes);
            if (!firstLooksDevice_ || firstLooksDevice_->bytes < lookBytes) firstLooksDevice_ = device(lookBytes);
            p.rheaStore = reinterpret_cast<const void*>(rheaViewDevice_->pointer);
            p.firstLooks = reinterpret_cast<void*>(firstLooksDevice_->pointer);
        }
        auto& slot = takeParams(p);
        gpu::launched("first hits (Rhea)");
        ox(optixLaunch(beside.pipeline(), stream_, slot.device->pointer, sizeof(LaunchParams), beside.sbt(), unsigned(count), 1, 1));
        copyOut(firstHitsHost_, firstHitsDevice_, hitBytes);
        if (firstLooking_) copyOut(firstLooksHost_, firstLooksDevice_, lookBytes);
        gpu::Driver::check(driver.cuEventRecord_p(firstHitsDone_->value, stream_));
        slot.done = firstHitsDone_;
        firstPending_ = count;
        firstHitsDone_->ready();  // sent to the card now, the caller working on (as in rheaLaunch)
        return true;
    }
    // looks: the hits' lookups, where they were asked for (firstHitsBegin's looks) and the card had the store; false where
    // asked for and not had (the caller then looks up on the CPU: it calls with none).
    // Rhea's light smoothed on the card (launch mode 6, rhea/DESIGN.md 39): passes a-trous passes over gw x gh nodes, the
    // k-th at step 2^k; light (three floats a node) in and out. Only with nothing of a frame's out, as firstHits; false
    // otherwise (the caller smooths on the CPU).
    bool rheaSmooth(const rheastore::SmoothNode* nodes, float* light, const rheastore::SmoothParams& settings, int passes) {
        const size_t count = size_t(settings.gw) * size_t(settings.gh);
        const Beside beside(*this);
        if (!count || passes <= 0 || firstPending_ || !beside.free() || !paramsFree() || !program_ || !plan_ || !scene_.config) return false;
        const size_t nodeBytes = count * sizeof(rheastore::SmoothNode), lightBytes = count * 3 * sizeof(float);
        if (!smoothNodes_ || smoothNodes_->bytes < nodeBytes) smoothNodes_ = device(nodeBytes);
        for (B* b : {&smoothA_, &smoothB_})
            if (!*b || (*b)->bytes < lightBytes) *b = device(lightBytes);
        ensure(smoothHost_, lightBytes);
        if (smoothSettings_.size() < size_t(passes)) smoothSettings_.resize(size_t(passes));
        copyIn(smoothNodes_, nodes, nodeBytes);
        std::memcpy(smoothHost_->host(), light, lightBytes);
        copyIn(smoothA_, smoothHost_->host(), lightBytes);
        for (int k = 0; k < passes; ++k) {
            rheastore::SmoothParams sp = settings;
            sp.step = 1 << k;
            if (!smoothSettings_[size_t(k)]) smoothSettings_[size_t(k)] = device(sizeof(rheastore::SmoothParams));
            smoothSettingsHost_[k % 8] = sp;
            copyIn(smoothSettings_[size_t(k)], &smoothSettingsHost_[k % 8], sizeof sp);
            LaunchParams p = baseParams();
            p.mode = 6;
            p.smoothNodes = reinterpret_cast<const void*>(smoothNodes_->pointer);
            const B& from = k % 2 ? smoothB_ : smoothA_;
            const B& to = k % 2 ? smoothA_ : smoothB_;
            p.smoothIn = reinterpret_cast<const float*>(from->pointer);
            p.smoothOut = reinterpret_cast<float*>(to->pointer);
            p.smoothParams = reinterpret_cast<const void*>(smoothSettings_[size_t(k)]->pointer);
            auto& slot = takeParams(p);
            gpu::launched("Rhea smoothing");
            ox(optixLaunch(beside.pipeline(), stream_, slot.device->pointer, sizeof(LaunchParams), beside.sbt(), unsigned(settings.gw),
                           unsigned(settings.gh), 1));
            // Each pass's slot held until its launch is done (its pinned copy of the parameters is read by the stream).
            if (smoothEvents_.size() < size_t(passes)) smoothEvents_.resize(size_t(passes));
            if (!smoothEvents_[size_t(k)]) smoothEvents_[size_t(k)] = std::make_shared<gpu::Event>(driver);
            if (k + 1 == passes) copyOut(smoothHost_, to, lightBytes);
            gpu::Driver::check(driver.cuEventRecord_p(smoothEvents_[size_t(k)]->value, stream_));
            slot.done = smoothEvents_[size_t(k)];
        }
        while (!smoothEvents_[size_t(passes - 1)]->ready()) std::this_thread::yield();
        std::memcpy(light, smoothHost_->host(), lightBytes);
        return true;
    }
    // Rhea Draft's lines on the card (launch mode 7, rhea/DESIGN.md 42): each pixel's coverage into out (width x height
    // floats). Only with nothing of a frame's out, as firstHits; false otherwise (the caller finds them on the CPU).
    bool rheaLines(const surface::Camera& camera, const rheastore::LineSettings& settings, float* out) {
        const size_t count = size_t(settings.width) * size_t(settings.height);
        const Beside beside(*this);
        if (!count || firstPending_ || !beside.free() || !paramsFree() || !program_ || !plan_ || !scene_.config) return false;
        const size_t bytes = count * sizeof(float);
        if (!lineCamera_) lineCamera_ = device(sizeof(surface::Camera));
        if (!lineSettings_) lineSettings_ = device(sizeof(rheastore::LineSettings));
        if (!lineOut_ || lineOut_->bytes < bytes) lineOut_ = device(bytes);
        ensure(lineHost_, bytes);
        if (!lineDone_) lineDone_ = std::make_shared<gpu::Event>(driver);
        lineCameraHost_ = camera;
        lineCameraHost_.bokehImage = nullptr, lineCameraHost_.map = nullptr, lineCameraHost_.dof = 0;
        lineSettingsHost_ = settings;
        copyIn(lineCamera_, &lineCameraHost_, sizeof(surface::Camera));
        copyIn(lineSettings_, &lineSettingsHost_, sizeof(rheastore::LineSettings));
        LaunchParams p = baseParams();
        p.mode = 7;
        p.lineCamera = reinterpret_cast<const void*>(lineCamera_->pointer);
        p.lineSettings = reinterpret_cast<const void*>(lineSettings_->pointer);
        p.lineOut = reinterpret_cast<float*>(lineOut_->pointer);
        auto& slot = takeParams(p);
        gpu::launched("Rhea outlines");
        ox(optixLaunch(beside.pipeline(), stream_, slot.device->pointer, sizeof(LaunchParams), beside.sbt(), unsigned(settings.width),
                       unsigned(settings.height), 1));
        copyOut(lineHost_, lineOut_, bytes);
        gpu::Driver::check(driver.cuEventRecord_p(lineDone_->value, stream_));
        slot.done = lineDone_;
        while (!lineDone_->ready()) std::this_thread::yield();
        std::memcpy(out, lineHost_->host(), bytes);
        return true;
    }
    // Rhea's light alone shaded on the card (rhea/DESIGN.md 52): a ray generation program of its own (async_rhea.cu) in a
    // pipeline of its own, linked to the path tracer's hit programs and callables as they were compiled; its module alone
    // compiles, the first time a realtime session asks for it, on threads of its own beside the session's work (OptiX's
    // cache keeps it after).
    // Whether the program is there; asked for the first time, it starts to compile (wait: until it is there or cannot be).
    bool rheaLightReady(bool wait = false) {
        RheaLight& r = rheaLight_;
        if (r.state == RheaLight::Unasked) {
            if (options_.rheaPtx.empty() || !programs_[0].modules[1] || !programs_[0].pipeline) {
                r.state = RheaLight::None;
                return false;
            }
            r.state = RheaLight::Compiling;
            r.compiling = std::thread([this, wait] {
                RheaLight& to = rheaLight_;
                const auto began = std::chrono::steady_clock::now();
                try {
                    rheaCompile(wait);
                    to.seconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
                    to.state = RheaLight::Compiled;
                } catch (const std::exception& e) {
                    to.failure = e.what();
                    to.state = RheaLight::None;
                }
            });
        }
        if (wait && r.compiling.joinable()) r.compiling.join();
        if (r.state == RheaLight::None && !r.failure.empty()) {
            if (r.compiling.joinable()) r.compiling.join();
            std::printf("MoonRay XPU2: Rhea: its light is shaded on the processor (its graphics card program: %s)\n", r.failure.c_str());
            std::fflush(stdout);
            r.failure.clear();
        }
        if (r.state == RheaLight::Compiled) {
            if (r.compiling.joinable()) r.compiling.join();
            const auto began = std::chrono::steady_clock::now();
            try {
                rheaLink();
                r.linkSeconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
                r.state = RheaLight::Ready;
                std::printf("MoonRay XPU2: Rhea: its light is shaded on the graphics card (program made in %.2f s, linked in %.3f s, %u bytes of stack)\n",
                            r.seconds, r.linkSeconds, r.stack);
            } catch (const std::exception& e) {
                r.state = RheaLight::None;
                std::printf("MoonRay XPU2: Rhea: its light is shaded on the processor (its graphics card program: %s)\n", e.what());
            }
            std::fflush(stdout);
        }
        return r.state == RheaLight::Ready;
    }
    bool rheaLightCompiling() const { return rheaLight_.state == RheaLight::Compiling; }
    // Whether it is not to be had: this build came without it, or it would not compile.
    bool rheaLightNever() const { return options_.rheaPtx.empty() || rheaLight_.state == RheaLight::None; }
    size_t rheaLightTiles() const { return rheaLight_.tiles; }
    // Its module compiled (whole: with every thread, for a compile the user waits on; else a few at low priority).
    void rheaCompile(bool whole) {
        RheaLight& r = rheaLight_;
        const OptixPipelineCompileOptions po = pipelineOptions();
        OptixModuleCompileOptions mo{};
        mo.maxRegisterCount = OPTIX_COMPILE_DEFAULT_MAX_REGISTER_COUNT;
        mo.optLevel = OPTIX_COMPILE_OPTIMIZATION_DEFAULT;
        mo.debugLevel = OPTIX_COMPILE_DEBUG_LEVEL_NONE;
        std::vector<char> log(8192);
        size_t length = log.size();
        OptixTask first = nullptr;
        if (optixModuleCreateFromPTXWithTasks(optix_, &mo, &po, options_.rheaPtx.data(), options_.rheaPtx.size(), log.data(), &length, &r.module, &first) != OPTIX_SUCCESS)
            throw std::runtime_error("OptiX module: " + std::string(log.data(), std::min(length, log.size())));
        std::mutex mutex;
        std::condition_variable wake;
        std::deque<OptixTask> tasks;
        if (first) tasks.push_back(first);
        unsigned active = 0;
        bool done = tasks.empty();
        OptixResult error = OPTIX_SUCCESS;
        auto work = [&] {
            if (!whole) SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_LOWEST);
            for (;;) {
                OptixTask task;
                {
                    std::unique_lock<std::mutex> lock(mutex);
                    wake.wait(lock, [&] { return done || !tasks.empty(); });
                    if (done) return;
                    task = tasks.front(), tasks.pop_front(), ++active;
                }
                OptixTask more[16]{};
                unsigned count = 0;
                const OptixResult status = optixTaskExecute(task, more, 16, &count);
                std::lock_guard<std::mutex> lock(mutex);
                --active;
                if (status != OPTIX_SUCCESS && error == OPTIX_SUCCESS) error = status;
                if (error == OPTIX_SUCCESS && !r.stop)
                    for (unsigned i = 0; i < count; ++i) tasks.push_back(more[i]);
                else
                    tasks.clear();
                if (tasks.empty() && active == 0) done = true;
                wake.notify_all();
            }
        };
        const unsigned cores = std::max(1u, std::thread::hardware_concurrency()), threads = whole ? std::min(16u, cores) : std::max(1u, std::min(4u, cores / 3));
        std::vector<std::thread> pool;
        for (unsigned i = 0; i < threads; ++i) pool.emplace_back(work);
        for (auto& t : pool) t.join();
        OptixModuleCompileState state = OPTIX_MODULE_COMPILE_STATE_FAILED;
        if (r.stop) throw std::runtime_error("stopped");
        if (error != OPTIX_SUCCESS || optixModuleGetCompilationState(r.module, &state) != OPTIX_SUCCESS || state != OPTIX_MODULE_COMPILE_STATE_COMPLETED)
            throw std::runtime_error("OptiX module: compile failed (" + std::to_string(int(error)) + "): " + std::string(log.data(), std::min(length, log.size())));
    }
    // Its pipeline: its own ray generation, and the path tracer's miss and hit programs and callables, in their places.
    void rheaLink() {
        RheaLight& r = rheaLight_;
        const Program& p = programs_[0];
        const OptixPipelineCompileOptions po = pipelineOptions();
        char log[8192];
        size_t length = sizeof log;
        OptixProgramGroupDesc desc{};
        desc.kind = OPTIX_PROGRAM_GROUP_KIND_RAYGEN;
        desc.raygen = {r.module, "__raygen__rheaLight"};
        OptixProgramGroupOptions options{};
        ox(optixProgramGroupCreate(optix_, &desc, 1, &options, log, &length, &r.raygen));
        // (And its second, of rays alone ahead of it: the same pipeline, a record of its own.)
        desc.raygen = {r.module, "__raygen__rheaShadows"};
        length = sizeof log;
        ox(optixProgramGroupCreate(optix_, &desc, 1, &options, log, &length, &r.ahead));
        std::vector<OptixProgramGroup> groups{r.raygen};
        const unsigned callables = p.sbt.callablesRecordCount;
        for (unsigned i = 1; i < Program::CallablesFirst + callables; ++i) groups.push_back(p.groups[i]);
        groups.push_back(r.ahead);
        OptixPipelineLinkOptions link{};
        link.maxTraceDepth = 1;
        link.debugLevel = OPTIX_COMPILE_DEBUG_LEVEL_NONE;
        length = sizeof log;
        ox(optixPipelineCreate(optix_, &po, &link, groups.data(), unsigned(groups.size()), log, &length, &r.pipeline));
        OptixStackSizes stacks{};
        for (unsigned i = 0; i < Program::CallablesFirst; ++i) ox(optixUtilAccumulateStackSizes(groups[i], &stacks));
        ox(optixUtilAccumulateStackSizes(r.ahead, &stacks));
        r.stack = (stacks.cssRG + std::max({stacks.cssCH, stacks.cssMS, stacks.cssIS + stacks.cssAH, 512u}) + 15u) & ~15u;
        if (safeStacks().load()) r.stack = (r.stack + r.stack / 2 + 15u) & ~15u;
        ox(optixPipelineSetStackSize(r.pipeline, 0, p.stackB, r.stack, 2));
        auto host = pinned(2 * sizeof(Record));
        ox(optixSbtRecordPackHeader(r.raygen, static_cast<Record*>(host->host())));
        ox(optixSbtRecordPackHeader(r.ahead, static_cast<Record*>(host->host()) + 1));
        r.record = device(2 * sizeof(Record));
        gpu::Driver::check(driver.cuMemcpyHtoDAsync_v2_p(r.record->pointer, host->host(), 2 * sizeof(Record), nullptr));
        driver.drain();
        r.sbt = r.aheadSbt = p.sbt;
        r.sbt.raygenRecord = r.record->pointer, r.aheadSbt.raygenRecord = r.record->pointer + sizeof(Record);
    }
    // A view's points shaded, count of them, into out; false where the card does not take them now (its program still being
    // made): the caller shades them on the CPU. The store's copy and the view's lookups are those of the last rheaStoreView.
    // Its threads shade in the frame's own scratch, so a stopped frame's launches still out end first (the card's own wait),
    // and are collected here. Called on the thread that launches frames, with none being rendered.
    // taking: the caller takes the answers as they come, in the order they are done. It is given where they will lie, which point each is of,
    // and what to ask how many of them are there: asked for more than there are, that waits for them. Any of the caller's threads may ask.
    // Told of fewer than it asked for, there are no more to come (the card failed: this call says so). Not called where the answers come all
    // together, each in its point's place.
    using RheaTaking = std::function<void(const rhealight::Lit*, const U32*, const std::function<size_t(size_t)>&)>;
    const rhealight::Lit* rheaLight(const rhealight::Job& job, const rhealight::Ask* asks, size_t count, const std::function<void()>& meanwhile = {},
                                    const RheaTaking& taking = {}) {
        return static_cast<const rhealight::Lit*>(rheaLaunch(job, asks, count, false, meanwhile, taking));
    }
    // What the rays through raster places meet, and no more: an outline's, by the same program (12 bytes sent a ray and 20
    // back; as firstHits 100 and 68, whose copying took longer than their tracing). There until the next call of either.
    const rhealight::Met* rheaMet(const rhealight::Job& job, const rhealight::Ask* asks, size_t count) {
        return static_cast<const rhealight::Met*>(rheaLaunch(job, asks, count, true, {}, {}));
    }
    // The card's context taken up for a moment by a thread that is not the lane's own, which waits meanwhile.
    struct Borrowed {
        gpu::Driver& d;
        const bool other;
        explicit Borrowed(gpu::Driver& driver) : d(driver), other(std::this_thread::get_id() != driver.owner) {
            if (other) gpu::Driver::check(d.cuCtxSetCurrent_p(d.context));
        }
        ~Borrowed() {
            if (other) d.cuCtxSetCurrent_p(nullptr);
        }
        Borrowed(const Borrowed&) = delete;
        Borrowed& operator=(const Borrowed&) = delete;
    };
    // The stream the light's answers come by while its launch runs, made once. XPU2_SESSION_RHEA_LANDING=0: they come after it.
    bool rheaLanding() {
        static const bool off = [] {
            const char* v = std::getenv("XPU2_SESSION_RHEA_LANDING");
            return v && *v == '0';
        }();
        if (off) return false;
        RheaLight& r = rheaLight_;
        if (!r.landing) {
            r.landingDone = std::make_shared<gpu::Event>(driver);
            gpu::Driver::check(driver.cuStreamCreate_p(&r.landing, CU_STREAM_NON_BLOCKING));
        }
        return true;
    }
    // What landing.h asks of the card for the light's answers: the launch under way counts them, and they come by a stream of their own. Asked
    // by whichever of the caller's threads waits, one at a time.
    struct Fetching {
        GpuLane& lane;
        size_t blocks;
        bool came() {
            const Borrowed here(lane.driver);
            return lane.rheaLight_.landingDone->ready();
        }
        void counts() {
            const Borrowed here(lane.driver);
            const RheaLight& r = lane.rheaLight_;
            bring(r.blocksHost, r.blocks, 0, blocks * sizeof(U32)), send();
        }
        const U32* counted() const { return static_cast<const U32*>(lane.rheaLight_.blocksHost->host()); }
        void answers(size_t first, size_t end) {
            const Borrowed here(lane.driver);
            const RheaLight& r = lane.rheaLight_;
            bring(r.litHost, r.lit, first * sizeof(rhealight::Lit), end * sizeof(rhealight::Lit)), bring(r.whichHost, r.which, first * sizeof(U32), end * sizeof(U32)), send();
        }
        bool over() {
            const Borrowed here(lane.driver);
            return lane.rheaLight_.done->ready();
        }

    private:
        void bring(const gpu::B& to, const gpu::B& from, size_t first, size_t end) {
            gpu::Driver::check(lane.driver.cuMemcpyDtoHAsync_v2_p(static_cast<char*>(to->host()) + first, from->pointer + first, end - first, lane.rheaLight_.landing));
        }
        void send() {
            const RheaLight& r = lane.rheaLight_;
            gpu::Driver::check(lane.driver.cuEventRecord_p(r.landingDone->value, r.landing));
            r.landingDone->ready();  // (to the card now, as the launch was)
        }
    };
    // Where the points asked for and their answers lie on the card already (step_card.h): nothing of either goes over the bus, and what is given
    // back says no more than that the launch is over. soft: the grid's nodes whose smoothed light they take (0: none).
    struct RheaPlace {
        CUdeviceptr asks = 0, out = 0, soft = 0;
        rhealight::Trails trails;  // (on the card)
    };
    const void* rheaLaunch(const rhealight::Job& job, const rhealight::Ask* asks, size_t count, bool hitsAlone, const std::function<void()>& meanwhile,
                           const RheaTaking& taking, const RheaPlace* place = nullptr) {
        if (!count || count > 0x7fffffffull || !job.camera || job.camera->map || !rheaLightReady()) return nullptr;
        const auto entered = std::chrono::steady_clock::now();
        RheaLight& r = rheaLight_;
        const Beside beside(*this);
        if (firstPending_ || !beside.free() || !paramsFree() || !program_ || !plan_ || !scene_.config || !scene_.materials || !scene_.aovTables ||
            !scene_.geometry || !scene_.scratch || !ring_ || !state_ || !parked_ || !lowFlags_ || !refines_ || !scene_.provSums || !scene_.provCounts ||
            !scene_.sums || !scene_.counts || !scene_.odd)
            return nullptr;
        for (U32 s = 0; s < PassSlots; ++s)
            if (!scene_.passMask[s] || !scene_.passBase[s]) return nullptr;
        // Room for this many bytes; a buffer outgrown is let go when the next frame begins (freeing waits for every launch).
        auto room = [&](B& b, size_t bytes) {
            if (b && b->bytes >= bytes) return false;
            if (b) rheaOutgrown_.push_back(std::move(b));
            b = device(bytes + bytes / 4);
            return true;
        };
        if (!beside.on && (!fine_.pending.empty() || !fine_.away.empty())) landHeld(false);  // tiles read since the last call
        rhealight::Launch L;
        L.s = job.s;
        if (job.s.store.slots) {
            if (!rheaViewReady_) return nullptr;
            L.s.store = rheaViewHost_;
        } else
            L.s.store.grads = nullptr, L.s.store.extras = nullptr;
        LaunchParams p = baseParams();
        if (RheaMatter& q = rheaMatter_; q.on) {  // (their last launch has ended: each is waited for)
            room(q.poolOn, q.pool.size() * sizeof(float));
            room(q.recordsOn, q.records.size() * sizeof(shade::MaterialRecord));
            room(q.plainOn, q.plain.size() * sizeof(surface::Lambert));
            if (q.fresh) {
                copyIn(q.poolOn, q.pool.data(), q.pool.size() * sizeof(float));
                copyIn(q.recordsOn, q.records.data(), q.records.size() * sizeof(shade::MaterialRecord));
                copyIn(q.plainOn, q.plain.data(), q.plain.size() * sizeof(surface::Lambert));
                q.fresh = false;
            }
            p.materialPool = reinterpret_cast<const float*>(q.poolOn->pointer);
            p.meshMaterials = reinterpret_cast<const shade::MaterialRecord*>(q.recordsOn->pointer);
            p.materials = reinterpret_cast<const surface::Lambert*>(q.plainOn->pointer);
        }
        const U32 width = U32(std::min<size_t>(count, options_.launchThreads));
        for (const Flight& f : inFlight_)
            if (f.readback && f.readback->done) gpu::Driver::check(driver.cuStreamWaitEvent_p(stream_, f.readback->done->value, 0));
        // The view's tables, each where it is another than the card has.
        const size_t facingBytes = size_t(job.s.facingObjects) * 2 * sizeof(rhealight::Facing);
        if (facingBytes && (room(r.facings, facingBytes) || r.facingsMade != job.facingsMade)) copyIn(r.facings, job.s.facings, facingBytes), r.facingsMade = job.facingsMade;
        L.s.facings = facingBytes ? reinterpret_cast<const rhealight::Facing*>(r.facings->pointer) : nullptr;
        if (job.s.skies) {
            size_t bytes = 0;
            for (int k = 0; k < job.s.skies; ++k) bytes += size_t(job.s.sky[k].w) * job.s.sky[k].h * 3 * sizeof(float);
            const size_t bare = job.s.bare.rgb ? size_t(job.s.bare.w) * job.s.bare.h * 3 * sizeof(float) : 0;
            bytes += bare;
            const bool fresh = room(r.sky, bytes) || r.skyMade != job.skyMade;
            size_t at = 0;
            for (int k = 0; k < job.s.skies; ++k) {
                const size_t own = size_t(job.s.sky[k].w) * job.s.sky[k].h * 3 * sizeof(float);
                if (fresh) gpu::Driver::check(driver.cuMemcpyHtoDAsync_v2_p(r.sky->pointer + at, job.s.sky[k].rgb, own, stream_));
                L.s.sky[k].rgb = reinterpret_cast<const float*>(r.sky->pointer + at);
                at += own;
            }
            if (bare) {
                if (fresh) gpu::Driver::check(driver.cuMemcpyHtoDAsync_v2_p(r.sky->pointer + at, job.s.bare.rgb, bare, stream_));
                L.s.bare.rgb = reinterpret_cast<const float*>(r.sky->pointer + at);
            }
            r.skyMade = job.skyMade;
        }
        if (job.s.angledMeshes) {
            const size_t bytes = size_t(job.s.angleTables) * 2 * rhealight::Angles * sizeof(rhealight::ByAngle), ofBytes = size_t(job.s.angledMeshes) * sizeof(U32);
            const bool more = room(r.angles, bytes), others = room(r.angled, ofBytes);
            if (more || others || r.anglesMade != job.anglesMade)
                copyIn(r.angles, job.s.angles, bytes), copyIn(r.angled, job.s.angled, ofBytes), r.anglesMade = job.anglesMade;
            L.s.angles = reinterpret_cast<const rhealight::ByAngle*>(r.angles->pointer), L.s.angled = reinterpret_cast<const U32*>(r.angled->pointer);
        }
        if (job.s.plains) {  // (twice: those seen in reflections, and those of the view's own hits)
            const size_t bytes = 2 * size_t(job.s.plains) * sizeof(rhealight::Plain);
            if (room(r.plain, bytes) || r.plainMade != job.plainMade) gpu::Driver::check(driver.cuMemsetD8Async_p(r.plain->pointer, 0, bytes, stream_)), r.plainMade = job.plainMade;
            L.s.plain = reinterpret_cast<rhealight::Plain*>(r.plain->pointer);
            L.s.worn = job.s.tolds ? L.s.plain + job.s.plains : nullptr;
        }
        // What a launch counts: the points taken, the patches made, the points taken ahead, the cubes told of, and those of lamps
        // as they were; and the answers given one after another (Launch::said).
        constexpr size_t Counts = 6;
        if (room(r.counts, Counts * sizeof(U32))) gpu::Driver::check(driver.cuMemsetD8Async_p(r.counts->pointer, 0, Counts * sizeof(U32), stream_));
        ensure(r.countsHost, Counts * sizeof(U32));
        if (job.s.guesses) {
            const size_t bytes = size_t(job.s.guesses) * sizeof(rhealight::Guess);
            const bool full = r.done && static_cast<const U32*>(r.countsHost->host())[1] > job.s.guesses / 2;
            if (room(r.guess, bytes) || r.guessMade != job.guessMade || full) {
                gpu::Driver::check(driver.cuMemsetD8Async_p(r.guess->pointer, 0, bytes, stream_));
                gpu::Driver::check(driver.cuMemsetD8Async_p(r.counts->pointer + sizeof(U32), 0, sizeof(U32), stream_));
                r.guessMade = job.guessMade;
            }
            L.s.guess = reinterpret_cast<rhealight::Guess*>(r.guess->pointer);
            L.s.guessesUsed = reinterpret_cast<U32*>(r.counts->pointer) + 1;
        }
        // What the store does not know asked for ahead (rhea/DESIGN.md 59).
        const bool ahead = job.s.tolds && !hitsAlone;
        if (ahead) {
            const size_t bytes = size_t(job.s.tolds) * sizeof(rhealight::Told);
            const bool full = r.done && static_cast<const U32*>(r.countsHost->host())[3] > job.s.tolds / 2;
            bool moved = r.toldMade != job.toldMade, first = false;
            // (What was told as a view was drawn before anything of it moved stays as it is while that goes on: Settings::once.)
            if (!job.here) {
                if (r.once) rheaOutgrown_.push_back(std::move(r.once)), r.once = nullptr;
                r.onceMade = 0;
            } else if (!rhealight::holds(job.s)) r.onceMade = job.toldMade + 1, r.onceThere = false;
            else if (r.onceMade && !r.onceThere) {
                r.onceThere = r.told && r.told->bytes >= bytes && r.toldMade + 1 == r.onceMade;
                if (r.onceThere) std::swap(r.told, r.once), r.toldMade = 0, r.keeps = false;
                else r.onceMade = 0;
                moved = true, first = true;
            }
            const bool kept = moved && !first && !full && job.toldKept && job.s.keep > 0 && r.told && r.told->bytes >= bytes;
            if (kept) std::swap(r.told, r.before);  // (what was told until something moved)
            if (room(r.told, bytes) || moved || full) {
                gpu::Driver::check(driver.cuMemsetD8Async_p(r.told->pointer, 0, bytes, stream_));
                gpu::Driver::check(driver.cuMemsetD8Async_p(r.counts->pointer + 3 * sizeof(U32), 0, sizeof(U32), stream_));
                r.toldMade = job.toldMade, r.keeps = kept;
            }
            L.s.told = reinterpret_cast<rhealight::Told*>(r.told->pointer);
            L.s.before = r.keeps ? reinterpret_cast<const rhealight::Told*>(r.before->pointer) : nullptr;
            L.s.once = job.here && rhealight::holds(job.s) && r.onceMade && r.onceThere ? reinterpret_cast<const rhealight::Told*>(r.once->pointer) : nullptr;
            L.s.toldUsed = reinterpret_cast<U32*>(r.counts->pointer) + 3;
            room(r.own, count * sizeof(rhealight::Own));
            L.own = reinterpret_cast<rhealight::Own*>(r.own->pointer);
            L.nextOwn = reinterpret_cast<U32*>(r.counts->pointer) + 2;
            gpu::Driver::check(driver.cuMemsetD8Async_p(r.counts->pointer + 2 * sizeof(U32), 0, sizeof(U32), stream_));
        } else
            L.s.tolds = 0;
        // The light that stands while lamps change, and those lamps as they were (rhea/DESIGN.md 60).
        L.s.stood.slots = nullptr, L.s.stood.grads = nullptr, L.s.stood.extras = nullptr, L.s.gone = nullptr, L.s.goneTold = nullptr, L.s.goneUsed = nullptr;
        if (ahead && (job.s.stood.slots || (job.here && job.s.lampSeen > 0))) {
            std::vector<lights::Light> gone(job.s.gone, job.s.gone + job.s.goneLamps);
            bool all = true;
            for (lights::Light& l : gone) {  // (their tables are the scene's, on the card already)
                const auto mesh = lightTables_.find(l.mesh), image = lightTables_.find(l.image);
                all = all && (!l.mesh || mesh != lightTables_.end()) && (!l.image || image != lightTables_.end()) && !l.ref;
                if (l.mesh && all) l.mesh = static_cast<const lights::MeshLightData*>(mesh->second);
                if (l.image && all) l.image = static_cast<const lights::Image*>(image->second);
            }
            if (all) {
                // (Where a picture stands it is the store's own, in its place: below.)
                const size_t slots = job.s.stood.slots ? size_t(job.s.stood.mask) + 1 : 0, slopes = job.s.stood.grads ? slots * sizeof(rheastore::Grad) : 0;
                if (slots && (r.stoodMade != job.stoodMade || !r.stood)) {
                    room(r.stood, slots * sizeof(rheastore::Entry));
                    gpu::Driver::check(driver.cuMemcpyHtoDAsync_v2_p(r.stood->pointer, job.s.stood.slots, slots * sizeof(rheastore::Entry), stream_));
                    if (slopes) {
                        room(r.stoodGrads, slopes);
                        gpu::Driver::check(driver.cuMemcpyHtoDAsync_v2_p(r.stoodGrads->pointer, job.s.stood.grads, slopes, stream_));
                    }
                    r.stoodMade = job.stoodMade;
                }
                if (slots) L.s.stood.slots = reinterpret_cast<const rheastore::Entry*>(r.stood->pointer);
                L.s.stood.grads = slopes && r.stoodGrads ? reinterpret_cast<const rheastore::Grad*>(r.stoodGrads->pointer) : nullptr;
                if (!gone.empty()) {
                    room(r.gone, gone.size() * sizeof(lights::Light));
                    copyIn(r.gone, gone.data(), gone.size() * sizeof(lights::Light));
                    L.s.gone = reinterpret_cast<const lights::Light*>(r.gone->pointer);
                }
                const size_t bytes = size_t(job.s.tolds) * sizeof(rhealight::Told);
                const bool full = r.done && static_cast<const U32*>(r.countsHost->host())[4] > job.s.tolds / 2;
                if (room(r.goneTold, bytes) || r.goneMade != job.goneMade || full) {
                    gpu::Driver::check(driver.cuMemsetD8Async_p(r.goneTold->pointer, 0, bytes, stream_));
                    gpu::Driver::check(driver.cuMemsetD8Async_p(r.counts->pointer + 4 * sizeof(U32), 0, sizeof(U32), stream_));
                    r.goneMade = job.goneMade;
                }
                L.s.goneTold = reinterpret_cast<rhealight::Told*>(r.goneTold->pointer);
                L.s.goneUsed = reinterpret_cast<U32*>(r.counts->pointer) + 4;
            }
        } else if (!job.stoodMade)
            for (B* b : {&r.stood, &r.stoodGrads, &r.goneTold})  // (that light let go: 300 MB for the coffee maker)
                if (*b) rheaOutgrown_.push_back(std::move(*b)), *b = nullptr, r.stoodMade = r.goneMade = 0;
        // Or the store's own light as it stands, and what things that moved changed of it, asked of the scene as it was too (rhea/DESIGN.md 73).
        L.s.bounds = nullptr, L.s.moved = nullptr;
        if (job.here) L.s.stood = L.s.store, L.s.store.slots = nullptr, L.s.store.grads = nullptr, L.s.store.extras = nullptr;
        if (job.here && job.s.boundsAll && job.s.boundsAll == things_.all && before_.plan) {
            L.s.bounds = reinterpret_cast<const rhealight::Bounds*>(things_.bounds), L.s.moved = reinterpret_cast<const unsigned char*>(things_.which);
            L.before.top = U64(before_.top), L.before.geometry = reinterpret_cast<const void*>(before_.geometry->pointer);
            L.before.attributes = reinterpret_cast<const void*>(before_.attributes->pointer);
        } else
            L.s.boundsNow = L.s.boundsAll = 0;
        L.s.trails = place ? place->trails : rhealight::Trails{};
        if (place) L.s.soft = reinterpret_cast<const rhealight::Soft*>(place->soft);
        else if (job.s.soft) {
            const size_t bytes = size_t(job.s.softW) * size_t(job.s.softH) * sizeof(rhealight::Soft);
            if (room(r.soft, bytes) || r.softMade != job.softMade) copyIn(r.soft, job.s.soft, bytes), r.softMade = job.softMade;
            L.s.soft = reinterpret_cast<const rhealight::Soft*>(r.soft->pointer);
        }
        surface::Camera camera = *job.camera;
        camera.bokehImage = nullptr, camera.map = nullptr, camera.dof = 0;
        room(r.camera, sizeof camera);
        copyIn(r.camera, &camera, sizeof camera);
        // The points, their places back, and the launch.
        const size_t askBytes = count * sizeof(rhealight::Ask), litBytes = count * (hitsAlone ? sizeof(rhealight::Met) : sizeof(rhealight::Lit));
        // (With half as much again: a view a little fuller than the last had 14 MB pinned anew, 8 to 16 ms.)
        if (!place) {
            if (!r.asksHost || r.asksHost->bytes < askBytes) ensure(r.asksHost, askBytes + askBytes / 2);
            if (!r.litHost || r.litHost->bytes < litBytes) ensure(r.litHost, litBytes + litBytes / 2);
            room(r.asks, askBytes);
            room(r.lit, litBytes);
            std::memcpy(r.asksHost->host(), asks, askBytes);
            copyIn(r.asks, r.asksHost->host(), askBytes);
        }
        L.camera = reinterpret_cast<const surface::Camera*>(r.camera->pointer);
        L.asks = reinterpret_cast<const rhealight::Ask*>(place ? place->asks : r.asks->pointer);
        const CUdeviceptr answersAt = place ? place->out : r.lit->pointer;
        if (hitsAlone) L.met = reinterpret_cast<rhealight::Met*>(answersAt);
        else L.out = reinterpret_cast<rhealight::Lit*>(answersAt);
        L.next = reinterpret_cast<U32*>(r.counts->pointer);
        L.count = U32(count);
        gpu::Driver::check(driver.cuMemsetD8Async_p(r.counts->pointer, 0, sizeof(U32), stream_));
        // (8,192 points a block: 1 MB of answers.)
        constexpr U32 BlockShift = 13;
        const size_t blocks = (count + (size_t(1) << BlockShift) - 1) >> BlockShift;
        const bool landing = taking && !hitsAlone && blocks > 1 && rheaLanding();
        if (landing) {
            // The counts go on from launch to launch, and what they were before this one is known (blocksWere). Set to nought at each, the
            // stream that looks at them had to wait for that, which Windows' driver hands to the card in one packet with the launch: it
            // waited for the launch.
            // (And so after a launch that failed: landing.h.)
            if (room(r.blocks, blocks * sizeof(U32)) || r.blocksWere.empty()) {
                gpu::Driver::check(driver.cuMemsetD8Async_p(r.blocks->pointer, 0, r.blocks->bytes, r.landing));
                gpu::Driver::check(driver.cuEventRecord_p(r.landingDone->value, r.landing));
                while (!r.landingDone->ready()) std::this_thread::yield();
                r.blocksWere.assign(r.blocks->bytes / sizeof(U32), 0u);
            }
            ensure(r.blocksHost, r.blocks->bytes);
            room(r.which, count * sizeof(U32));
            ensure(r.whichHost, r.which->bytes);
            gpu::Driver::check(driver.cuMemsetD8Async_p(r.counts->pointer + 5 * sizeof(U32), 0, sizeof(U32), stream_));
            L.said = reinterpret_cast<U32*>(r.counts->pointer) + 5, L.which = reinterpret_cast<U32*>(r.which->pointer);
            L.blocks = reinterpret_cast<U32*>(r.blocks->pointer), L.blockShift = BlockShift;
        }
        room(r.launch, sizeof L);
        copyIn(r.launch, &L, sizeof L);
        p.mode = 8;
        p.partial = 1;  // a texture's tile not on the card yet: its next level up, and the tile asked for
        p.rheaStore = reinterpret_cast<const void*>(r.launch->pointer);
        auto& slot = takeParams(p);
        if (!r.begun) r.begun = std::make_shared<TimingEvent>(driver), r.between = std::make_shared<TimingEvent>(driver), r.ended = std::make_shared<TimingEvent>(driver);
        gpu::Driver::check(driver.cuEventRecord_p(r.begun->value, stream_));
        if (ahead) {
            gpu::launched("Rhea's light, rays ahead");
            ox(optixLaunch(r.pipeline, stream_, slot.device->pointer, sizeof(LaunchParams), &r.aheadSbt, width, 1, 1));
            gpu::Driver::check(driver.cuEventRecord_p(r.between->value, stream_));
        }
        gpu::launched("Rhea's light");
        ox(optixLaunch(r.pipeline, stream_, slot.device->pointer, sizeof(LaunchParams), &r.sbt, width, 1, 1));
        gpu::Driver::check(driver.cuEventRecord_p(r.ended->value, stream_));
        const auto sent = std::chrono::steady_clock::now();
        const void* out = place ? static_cast<const void*>(place) : r.litHost->host();
        if (!r.done) r.done = std::make_shared<gpu::Event>(driver);
        ensure(r.read.state, sizeof(DeviceState));
        const auto over = [&] { gpu::Driver::check(driver.cuEventRecord_p(r.done->value, stream_)); };
        const auto counted = [&] { copyOut(r.countsHost, r.counts, Counts * sizeof(U32)), readBack(r.read), over(); };
        // (Where its answers come as it goes, nothing is to be copied behind the launch: Windows' driver has one queue for all copies, and one
        // that waits there for the launch holds up every other, whatever its stream. Tried with a kernel of 65 ms: 2,129 small copies came
        // while it ran, and with 64 bytes to be copied behind it, none.)
        if (landing) over();
        else {
            if (!place) copyOut(r.litHost, r.lit, litBytes);
            counted();
        }
        slot.done = r.done;
        if (meanwhile) {
            // Sent to the card now, before the caller's own work: Windows' display driver holds a stream's commands in a batch
            // until something asks after them (as in cutShort), and the launch waited there till that work was over: card
            // and processor took turns, 17 to 19 ms of each step of the user's Cobra (2026-12-25).
            r.done->ready();
            meanwhile();
        }
        if (landing) {
            // The answers given to the caller as they come. After the launch, the 56 MB of a step of the user's car at 1920 x 1080 took 5 ms to
            // come and 8 more to be made into the picture, the card idle.
            r.done->ready();
            Fetching card{*this, blocks};
            Landing<Fetching> answers(card, count, BlockShift, r.blocksWere);
            taking(static_cast<const rhealight::Lit*>(r.litHost->host()), static_cast<const U32*>(r.whichHost->host()), [&](size_t need) { return answers.wait(need); });
            answers.finish();
            while (!r.done->ready()) std::this_thread::yield();
            counted();
        }
        while (!r.done->ready()) std::this_thread::yield();
        const auto back = std::chrono::steady_clock::now();
        // The stopped frame's launches, over by now, collected before what this one asked for.
        for (Completion past; !inFlight_.empty();)
            if (!poll(past)) std::this_thread::yield();
        // The tiles it asked for, loaded for the next.
        if (fine_.tiles) {
            const auto& state = *static_cast<const DeviceState*>(r.read.state->host());
            const auto* requests = static_cast<const U32*>(r.read.requests->host());
            for (U64 i = fine_.requestHead; i < state.requestTail; ++i) fine_.pending.push_back(requests[i % fine_.requestCapacity]), ++r.tiles;
            fine_.requestHead = state.requestTail;
            const auto* touched = static_cast<const unsigned char*>(r.read.touched->host());
            for (U32 tile = 1; tile <= fine_.tiles; ++tile)
                if (touched[tile]) fine_.lastUse[tile] = launches_ + 1;
            if (!fine_.pending.empty() || !fine_.away.empty()) {
                landHeld(false);
                if (beside.on) {  // what a frame launches next, after them
                    if (!r.landed) r.landed = std::make_shared<gpu::Event>(driver);
                    gpu::Driver::check(driver.cuEventRecord_p(r.landed->value, stream_));
                    gpu::Driver::check(driver.cuStreamWaitEvent_p(besideStream_, r.landed->value, 0));
                }
            }
        }
        float ms = 0;
        gpu::Driver::check(driver.cuEventElapsedTime_p(&ms, r.begun->value, r.ended->value));
        float aheadMs = 0;
        if (ahead) gpu::Driver::check(driver.cuEventElapsedTime_p(&aheadMs, r.begun->value, r.between->value));
        const auto since = [](auto from, auto to) { return std::chrono::duration<double, std::milli>(to - from).count(); };
        char text[160], first[32] = "";
        if (ahead) std::snprintf(first, sizeof first, " (%.1f ahead)", double(aheadMs));
        std::snprintf(text, sizeof text, "%s%zu%s: %.1f+%.1f+%.1f%s", r.times.empty() ? "" : ", ", count, hitsAlone ? " hits" : "", since(entered, sent), double(ms),
                      since(sent, back) - double(ms) + since(back, std::chrono::steady_clock::now()), first);
        if (r.times.size() < 200) r.times += text;
        return out;
    }
    // The materials of another plan of the same meshes, for Rhea's light alone (rheaLaunch): one edited is drawn by phase one
    // ahead of the card's own scene, and each value of one pulled with no scene made for it. That scene stays as it was
    // prepared, the stopped frame's launches still reading it. False where they ask for more than the card has (materialsMisfit).
    bool rheaMaterials(const cpu::PlanView& plan) {
        RheaMatter& r = rheaMatter_;
        r.on = false;
        if (!plan_ || !plan) return false;
        const auto same = [](const auto& a, const auto& b) { return a.size() == b.size() && sameBytes(a, b, b.size()); };
        if (plan == plan_ || (same(plan->materialPool, plan_->materialPool) && same(plan->materialRecords, plan_->materialRecords))) return true;
        if (materialsMisfit(*plan)) return false;
        std::vector<shade::MaterialRecord> records;
        std::vector<surface::Lambert> plain;
        wornMaterials(*plan, records, plain);
        if (!same(records, r.records) || !same(plain, r.plain) || !same(plan->materialPool, r.pool))
            r.records = std::move(records), r.plain = std::move(plain), r.pool = plan->materialPool, r.fresh = true;
        return r.on = true;
    }
    // The calls since the last asking, each its points and its ms: sent, on the card, and back (the log's).
    std::string rheaLightTimes() {
        std::string out;
        std::swap(out, rheaLight_.times);
        return out.empty() ? out : " (" + out + ")";
    }
    bool firstHitsEnd(resume::Hit* out, rheastore::Look* looks = nullptr) {
        if (!firstPending_) return false;
        while (!firstHitsDone_->ready()) std::this_thread::yield();
        std::memcpy(out, firstHitsHost_->host(), firstPending_ * sizeof(resume::Hit));
        if (looks) {
            if (!firstLooking_) {
                firstPending_ = 0;
                return false;
            }
            std::memcpy(looks, firstLooksHost_->host(), firstPending_ * sizeof(rheastore::Look));
        }
        firstPending_ = 0;
        return true;
    }

    bool errorsReady() {
        if (!scene_.errorsDone->ready()) return false;
        if (followers_.empty() || errorsPooled_) return true;
        if (!followersReady([](GpuLane& f) { return f.errorsReady(); })) return false;
        if (!filmRead_) poolErrors();
        errorsPooled_ = true;
        return true;
    }
    // The cards' errors as one card's (adaptive::jointError). Pooling each card's error by its count was noisier, and the
    // samples went to the wrong places; three simulated cards came out past the noise.
    void poolErrors() {
        const size_t pixels = size_t(plan_->width) * plan_->height;
        pooled_.resize(pixels);
        std::vector<adaptive::Film> films;
        errorFilms(films);
        for (size_t i = 0; i < pixels; ++i) pooled_[i] = adaptive::jointError(films.data(), films.size(), i);
    }
    const float* errorsOwn() const { return static_cast<const float*>(scene_.hostErrors->host()); }
    const float* errors() const { return followers_.empty() ? errorsOwn() : pooled_.data(); }
    // A pass's tables, ahead of any launch that reads them: its tile masks, and
    // each pixel's sample-index base, made on the device. A pass of the uniform
    // stage gives every pixel the same base (NoSlot: none); a later pass starts
    // from the device's counts, which hold every earlier pass once they have all
    // completed. A slot's staging is reused only once its earlier pass has
    // completed, so its upload has.
    void uploadPass(U32 slot, const std::vector<std::uint64_t>& masks, U32 uniformBase) {
        if (!followers_.empty()) forward([&](GpuLane& f) { f.uploadPass(slot, masks, uniformBase); });
        void* staging = scene_.passStaging[slot]->host();
        const size_t maskBytes = masks.size() * sizeof(U64L), pixels = size_t(plan_->width) * plan_->height;
        std::memcpy(staging, masks.data(), maskBytes);
        copyIn(scene_.passMask[slot], staging, maskBytes);
        if (uniformBase != NoSlot) memset32(scene_.passBase[slot]->pointer, uniformBase, pixels);
        else gpu::Driver::check(driver.cuMemcpyDtoDAsync_v2_p(scene_.passBase[slot]->pointer, scene_.counts->pointer,
                                                               pixels * sizeof(U32), stream_));
    }
    // Launches queued so far, render or otherwise.
    U64 launchCount() const {  // the followers' too (multi_device.h)
        U64 n = launches_;
        for (const auto& f : followers_) n += f->launches_;
        return n;
    }
    // Samples parked on this card and its followers.
    U64 parkedAll() const {
        U64 n = parkedOutstanding();
        for (const auto& f : followers_) n += f->parkedOutstanding();
        return n;
    }

    // The adaptive pass chain (async_adaptive.cu): a frame's passes queued at
    // once, each made on the device from the trees of the passes before it.
    struct ChainStep {
        U32 pass, size;  // the pass's index in the schedule and its samples a pixel
        bool uniform;    // every pixel, no trees: the passes below the minimum sample count
    };
    bool hasChain() const { return chain_.module != nullptr && followers_.empty(); }  // one card's alone
    // Sets up a frame's chain: the region trees' bounds and room, the tiles in the
    // work grid's cell order, and empty planned counts. After begin().
    void beginChain(const adaptive::Regions& regions, const std::vector<std::uint64_t>& inImage,
                    const std::vector<U32>& tileOrder) {
        cpu::need(hasChain() && (single_ || programs_[1].pipeline), "No GPU pass chain");
        const size_t pixels = size_t(plan_->width) * plan_->height, tiles = inImage.size(), n = regions.count();
        std::vector<adaptive::IBox> bounds(n);
        std::vector<U32> nodeOffset(n), nodeCapacity(n);
        std::vector<U64L> satOffset(n);
        U64 nodes = 0, sat = 0;
        for (size_t r = 0; r < n; ++r) {
            const auto b = regions.tree(r).root();
            bounds[r] = b;
            nodeOffset[r] = U32(nodes);
            nodeCapacity[r] = U32(std::max(1, adaptive::maxNodes(b)));
            satOffset[r] = sat;
            nodes += nodeCapacity[r];
            sat += U64(b.x1 - b.x0 + 1) * U64(b.y1 - b.y0 + 1);
        }
        auto fit = [&](B& b, size_t bytes) {
            if (!b || b->bytes < bytes) b = device(std::max<size_t>(bytes, 16));
        };
        fit(chain_.regions, n * sizeof(adaptive::IBox));
        fit(chain_.nodes, nodes * sizeof(adaptive::Node));
        fit(chain_.nodeOffset, n * sizeof(U32));
        fit(chain_.nodeCapacity, n * sizeof(U32));
        fit(chain_.sat, sat * sizeof(double));
        fit(chain_.satOffset, n * sizeof(U64L));
        fit(chain_.regionDone, n * sizeof(U32));
        fit(chain_.tileMask, tiles * sizeof(U64L));
        fit(chain_.inImage, tiles * sizeof(U64L));
        fit(chain_.tileOrder, tiles * sizeof(U32));
        fit(chain_.activeTiles, tiles * sizeof(U32));
        fit(chain_.activeMasks, tiles * sizeof(U64L));
        fit(chain_.planned, pixels * sizeof(U32));
        fit(chain_.base, pixels * sizeof(U32));
        fit(chain_.params, MaxPasses * sizeof(LaunchParams));
        if (!chain_.hostPlanned || chain_.hostPlanned->bytes < pixels * sizeof(U32)) chain_.hostPlanned = pinned(pixels * sizeof(U32));
        if (!chain_.params_staging) chain_.params_staging = pinned(MaxPasses * sizeof(LaunchParams));
        // The frame's small tables, staged together; the last frame's chain has
        // completed, so its staging is free.
        const size_t layout = n * (sizeof(adaptive::IBox) + 2 * sizeof(U32) + sizeof(U64L)) + tiles * (sizeof(U64L) + sizeof(U32));
        if (!chain_.staging || chain_.staging->bytes < layout) chain_.staging = pinned(layout);
        char* at = static_cast<char*>(chain_.staging->host());
        auto stage = [&](const B& to, const void* from, size_t bytes) {
            std::memcpy(at, from, bytes);
            copyIn(to, at, bytes);
            at += bytes;
        };
        stage(chain_.regions, bounds.data(), n * sizeof(adaptive::IBox));
        stage(chain_.nodeOffset, nodeOffset.data(), n * sizeof(U32));
        stage(chain_.nodeCapacity, nodeCapacity.data(), n * sizeof(U32));
        stage(chain_.satOffset, satOffset.data(), n * sizeof(U64L));
        stage(chain_.inImage, inImage.data(), tiles * sizeof(U64L));
        stage(chain_.tileOrder, tileOrder.data(), tiles * sizeof(U32));
        memset32(chain_.planned->pointer, 0, pixels);
        memset32(chain_.regionDone->pointer, 0, n);
        memset32(state_->pointer + offsetof(DeviceState, chainPass), NoPass, 1);

        ChainArgs& a = chain_.args;
        a = {};
        a.state = reinterpret_cast<DeviceState*>(state_->pointer);
        a.sums = reinterpret_cast<const double*>(scene_.sums->pointer);
        a.odd = reinterpret_cast<const double*>(scene_.odd->pointer);
        a.counts = reinterpret_cast<const U32*>(scene_.counts->pointer);
        a.errors = reinterpret_cast<float*>(scene_.errors->pointer);
        a.regions = reinterpret_cast<const adaptive::IBox*>(chain_.regions->pointer);
        a.nodes = reinterpret_cast<adaptive::Node*>(chain_.nodes->pointer);
        a.nodeOffset = reinterpret_cast<const U32*>(chain_.nodeOffset->pointer);
        a.nodeCapacity = reinterpret_cast<const U32*>(chain_.nodeCapacity->pointer);
        a.sat = reinterpret_cast<double*>(chain_.sat->pointer);
        a.satOffset = reinterpret_cast<const U64L*>(chain_.satOffset->pointer);
        a.regionDone = reinterpret_cast<U32*>(chain_.regionDone->pointer);
        a.tileMask = reinterpret_cast<U64L*>(chain_.tileMask->pointer);
        a.inImage = reinterpret_cast<const U64L*>(chain_.inImage->pointer);
        a.tileOrder = reinterpret_cast<const U32*>(chain_.tileOrder->pointer);
        a.activeTiles = reinterpret_cast<U32*>(chain_.activeTiles->pointer);
        a.activeMasks = reinterpret_cast<U64L*>(chain_.activeMasks->pointer);
        a.planned = reinterpret_cast<U32*>(chain_.planned->pointer);
        a.base = reinterpret_cast<U32*>(chain_.base->pointer);
        a.width = plan_->width;
        a.height = plan_->height;
        a.tiles = U32(tiles);
        a.tilesX = (plan_->width + TileSize - 1) / TileSize;
        a.regionCount = U32(n);
        a.target = regions.target();
        a.layout = regions.layout();
        chain_.maxStep = 0;
        for (double& s : chainStages_) s = 0;
        chainRenders_.clear();
        chainsLaunched_ = 0;
        chainsCollected_ = 0;
        chainState_ = {};
    }
    // Queues steps of the chain, then one readback: the whole lot is one flight.
    // A step's render that parks a sample stalls the chain; the host lands the
    // tiles, reruns the parked samples by ordinary launches, then resumes the chain
    // after that step.
    bool launchChain(const std::vector<ChainStep>& steps) {
        cpu::need(ready() && !steps.empty() && steps.size() <= MaxPasses, "GPU chain backpressure");
        commitTiles();  // tiles asked for so far land first
        U64 most = 0;  // the most samples one step could park; a stall stops the chain after it
        for (const auto& s : steps) most = std::max<U64>(most, U64(s.size) * TilePixels * chain_.args.tiles);
        cpu::need(!mayPark_ || parkedBound() - parkedIssued_ + most <= parkedCapacity_, "Parked-sample queue would overflow");
        memset32(state_->pointer + offsetof(DeviceState, chainStall), 0, 1);
        auto* staged = static_cast<LaunchParams*>(chain_.params_staging->host());
        for (size_t k = 0; k < steps.size(); ++k) {
            LaunchParams p = baseParams();
            p.mode = 3;
            p.partial = 0;
            p.chainPass = steps[k].pass;
            p.chainSize = steps[k].size;
            p.activeTiles = reinterpret_cast<const U32*>(chain_.activeTiles->pointer);
            p.activeMasks = reinterpret_cast<const U64L*>(chain_.activeMasks->pointer);
            p.chainBase = reinterpret_cast<const U32*>(chain_.base->pointer);
            staged[k] = p;
        }
        copyIn(chain_.params, staged, steps.size() * sizeof(LaunchParams));
        auto& r = readbacks_[launches_ % readbacks_.size()];
        if (!r.begun) {
            r.begun = std::make_shared<TimingEvent>(driver);
            r.ended = std::make_shared<TimingEvent>(driver);
        }
        const U32 pixels = plan_->width * plan_->height;
        gpu::Driver::check(driver.cuEventRecord_p(r.begun->value, stream_));
        // With profiling, an event after each stage: errors, trees, masks with
        // compaction, render.
        auto mark = [&] {
            if (!options_.profileChain) return;
            chain_.marks.push_back(std::make_shared<TimingEvent>(driver));
            gpu::Driver::check(driver.cuEventRecord_p(chain_.marks.back()->value, stream_));
        };
        chain_.marks.clear();
        mark();
        for (size_t k = 0; k < steps.size(); ++k) {
            const auto& s = steps[k];
            if (!s.uniform) kernel(chain_.errors, (pixels + 255) / 256, 256);
            mark();
            if (!s.uniform) kernel(chain_.trees, chain_.args.regionCount, 512);
            mark();
            U32 uniform = s.uniform ? 1u : 0u, size = s.size, pass = s.pass;
            kernel(chain_.masks, (chain_.args.tiles + 255) / 256, 256, uniform, size);
            kernel(chain_.compact, 1, 1024, pass, size);
            mark();
            gpu::launched("adaptive pass");
            ox(optixLaunch(program_->pipeline, stream_, chain_.params->pointer + k * sizeof(LaunchParams),
                           sizeof(LaunchParams), &program_->sbt, options_.launchThreads, 1, 1));
            mark();
        }
        gpu::Driver::check(driver.cuEventRecord_p(r.ended->value, stream_));
        readBack(r);
        inFlight_.push_back({launches_, published_, 0, 0, most, gpu::StartClock::now(), &r, true});
        ++launches_;
        ++chainsLaunched_;
        return true;
    }
    // With GpuOptions::profileChain: the frame's seconds in the chain's errors,
    // trees, masks (with compaction) and renders.
    const double* chainStages() const { return chainStages_; }
    const std::vector<double>& chainRenders() const { return chainRenders_; }  // each step's render
    // Chains collected so far this frame, and the device's state after the last.
    U64 chainsCollected() const { return chainsCollected_; }
    const DeviceState& chainState() const { return chainState_; }
    // Each pixel's planned samples after the frame's chain, once the film has landed.
    const U32* chainPlanned() const { return static_cast<const U32*>(chain_.hostPlanned->host()); }
    // Samples each pass has completed on the GPU, as of the last collected launch.
    const std::vector<U32>& passDone() const {
        if (followers_.empty()) return passDone_;
        passSum_ = passDone_;
        for (const auto& f : followers_)
            for (size_t i = 0; i < passSum_.size() && i < f->passDone_.size(); ++i) passSum_[i] += f->passDone_[i];
        return passSum_;
    }

    size_t fineTiles() const { return fine_.tiles; }
    // The card's free and total memory (cuMemGetInfo); false where the driver does not say.
    bool memoryInfo(size_t& freeBytes, size_t& totalBytes) {
        using Info = CUresult(CUDAAPI*)(size_t*, size_t*);
        // XPU2_SESSION_CARD_FREE_MB: a card with this much free, of this much, for tests of a full card.
        if (const char* v = std::getenv("XPU2_SESSION_CARD_FREE_MB")) {
            freeBytes = totalBytes = size_t(std::max(1.0, std::atof(v))) << 20;
            return true;
        }
        const auto info = reinterpret_cast<Info>(GetProcAddress(driver.library, "cuMemGetInfo_v2"));
        return info && info(&freeBytes, &totalBytes) == CUDA_SUCCESS && totalBytes > 0;
    }
    // What fineBudget keeps back on the card.
    static size_t cardReserve(size_t totalBytes) { return std::max<size_t>(totalBytes / 5, 3ull << 29); }
    // Whether the card has come to hold much less than the fine-detail cache was sized for (something else took it, Modo's
    // viewport or another application): prepare again makes the cache to fit, meshes and all else kept. Read as a frame starts.
    bool fineCacheTooBig() {
        bool any = false;
        if (!followers_.empty()) forwardOrDrop([&](GpuLane& f) { any = f.fineCacheTooBig() || any; });
        return fineCacheTooBigOwn() || any;
    }
    bool fineCacheTooBigOwn() {
        size_t freeBytes = 0, totalBytes = 0;
        if (std::getenv("XPU2_SESSION_FINE_BUDGET_MB") || options_.fineBudget || !fine_.slots || !memoryInfo(freeBytes, totalBytes)) return false;
        const size_t held = fine_.slabBytes, reserve = cardReserve(totalBytes);
        const size_t room = freeBytes + held > reserve ? freeBytes + held - reserve : 0;
        // Taken since this scene was prepared: the scene's own films, made after the cache was sized, are not that.
        return freeAfterPrepare_ > freeBytes && freeAfterPrepare_ - freeBytes > held / 10 && std::max<size_t>(256ull << 20, room) < held / 10 * 9;
    }
    size_t freeAfterPrepare_ = 0;
    // All that is held of the scene let go, the lane left ready for prepare.
    void dropScene() {
        if (!followers_.empty()) forwardOrDrop([&](GpuLane& f) { f.dropScene(); });
        driver.drain();
        if (tilesRead_.valid()) tilesRead_.wait();  // (the tiles in hand)
        collectRead();
        plan_.reset();
        scene_ = {};
        fine_ = {};
        meshCache_.clear();
        cardPictures_.clear();
        placedKeep_.clear();
        tops_.clear();
        freeAfterPrepare_ = 0;
    }
    // Whether the card is short of even what is kept back.
    bool cardTight() {
        bool any = false;
        if (!followers_.empty()) forwardOrDrop([&](GpuLane& f) { any = f.cardTight() || any; });
        size_t freeBytes = 0, totalBytes = 0;
        return any || (memoryInfo(freeBytes, totalBytes) && freeBytes < cardReserve(totalBytes) / 2);
    }
    // The fine-detail cache's VRAM: what the scene's tiles on demand need, up to what the card has free less a reserve
    // for the rest of the frame and for Modo's own viewport (a fifth of the card, a gigabyte and a half at least), and
    // never below 256 MB. Measured at each scene's preparation, so it follows what else holds the card meanwhile.
    // XPU2_SESSION_FINE_BUDGET_MB, or GpuOptions::fineBudget, fixes it.
    size_t fineBudget(size_t need) {
        if (const char* v = std::getenv("XPU2_SESSION_FINE_BUDGET_MB")) {
            fineBudgetWhy_ = "set by XPU2_SESSION_FINE_BUDGET_MB";
            return size_t(std::max(1.0, std::atof(v))) << 20;
        }
        if (options_.fineBudget) {
            fineBudgetWhy_ = "fixed";
            return options_.fineBudget;
        }
        size_t freeBytes = 0, totalBytes = 0;
        if (!memoryInfo(freeBytes, totalBytes)) {
            fineBudgetWhy_ = "the card's memory unknown";
            return 512ull << 20;
        }
        const size_t reserve = cardReserve(totalBytes);
        const size_t spare = freeBytes > reserve ? freeBytes - reserve : 0;
        char why[160];
        std::snprintf(why, sizeof why, "%.1f GB of the card's %.1f GB free, %.1f GB kept back", double(freeBytes) / (1 << 30),
                      double(totalBytes) / (1 << 30), double(reserve) / (1 << 30));
        fineBudgetWhy_ = why;
        return std::max<size_t>(256ull << 20, std::min(need, spare));
    }
    size_t fineBudget_ = 0;
    std::string fineBudgetWhy_;
    size_t fineLoaded() const { return fine_.loaded; }
    size_t fineEvicted() const { return fine_.evicted; }
    // Where the textures stand on the card, for the session's log: the coarser levels, the fine-detail cache, its slots by
    // their size (each tile in a slot of its format's size), and the flat tiles held as one value outside them.
    std::string textureCardText() const {
        std::string sizes;
        size_t held = 0;
        for (const auto& c : fine_.classes) {
            const size_t in = c.made - std::min<size_t>(c.made, c.freeSlots.size());
            held += in;
            char one[100];
            std::snprintf(one, sizeof one, "%s%zu in %u slots of %zu KB made, of %u", sizes.empty() ? "" : ", ", in, c.made, c.slotBytes >> 10, c.slots);
            sizes += one;
        }
        char text[512];
        std::snprintf(text, sizeof text, "coarser levels %.0f MB, fine-detail cache %.0f MB (%zu tiles in it: %s; %zu sent (%zu of them ahead, by the textures' needs), %zu let go; %zu flat tiles as one value each, %zu tiles past half floats' range in floats)",
                      double(scene_.mipBytes) / (1 << 20), double(fine_.slabBytes) / (1 << 20), held, sizes.c_str(), fine_.loaded, fine_.prefetched, fine_.evicted, fine_.flat, fine_.wide.size());
        return text;
    }
    size_t residentMipBytes() const { return scene_.mipBytes; }

private:
    using B = gpu::B;
    struct alignas(OPTIX_SBT_RECORD_ALIGNMENT) Record { char header[OPTIX_SBT_RECORD_HEADER_SIZE]; };
    static OptixPipelineCompileOptions pipelineOptions() {
        OptixPipelineCompileOptions po{};
        po.traversableGraphFlags = OPTIX_TRAVERSABLE_GRAPH_FLAG_ALLOW_SINGLE_LEVEL_INSTANCING;
        po.usesMotionBlur = 1;  // moving meshes and curves: structures with a key a time step, traced at the sample's time
        po.numPayloadValues = 2;
        po.numAttributeValues = 2;
        po.pipelineLaunchParamsVariableName = "params";
        po.usesPrimitiveTypeFlags = OPTIX_PRIMITIVE_TYPE_FLAGS_TRIANGLE | OPTIX_PRIMITIVE_TYPE_FLAGS_CUSTOM;
        // A diagnostic: OptiX's own checks of the stacks and the trace depth, reported by the exception program.
        if (exceptions()) po.exceptionFlags = OPTIX_EXCEPTION_FLAG_STACK_OVERFLOW | OPTIX_EXCEPTION_FLAG_TRACE_DEPTH;
        return po;
    }
    static bool exceptions() { return std::getenv("XPU2_OPTIX_EXCEPTIONS") != nullptr; }
    // Whether the machine has room for another compile task: free RAM above a reserve, an eighth of the machine's and
    // at least 4 GB (XPU2_COMPILE_RESERVE_GB: another). A task of the largest modules takes GBs of its own; several at
    // once took a 64 GB machine past 25 GB.
    // Whether to compile one module at a time (XPU2_COMPILE_LOW_MEMORY=1; the kit sets it from Preferences).
    static bool compileLowMemory() {
        const char* low = std::getenv("XPU2_COMPILE_LOW_MEMORY");
        return low && low[0] == '1';
    }
    static bool compileMemoryRoom() {
        MEMORYSTATUSEX status{};
        status.dwLength = sizeof status;
        if (!GlobalMemoryStatusEx(&status)) return true;
        double reserve = std::max(4.0, double(status.ullTotalPhys) / double(1ull << 30) / 8.0);
        if (const char* r = std::getenv("XPU2_COMPILE_RESERVE_GB")) reserve = std::max(1.0, std::atof(r));
        return double(status.ullAvailPhys) / double(1ull << 30) > reserve;
    }
    // The program modules (the adaptive one if any), compiled together on a pool of threads through OptiX's
    // compile tasks: one thread compiling the shading library took minutes. OptiX's disk cache still serves
    // a module it has compiled before: it hands out tasks all the same, which then finish at once.
    // The program's modules, compiled together: their tasks run on one pool of threads, in parallel.
    void compileModules(const std::string* const (&given)[ModuleCount], OptixModule (&modules)[ModuleCount]) {
        // XPU2_COMPILE_MODULES ("0,9"): a developer's measurement, only these modules compiled (the others given no
        // program), to time one module's compile alone. Unset: every module, as always.
        static const std::string noProgram;
        const std::string* sources[ModuleCount];
        const char* only = std::getenv("XPU2_COMPILE_MODULES");
        for (int i = 0; i < ModuleCount; ++i) {
            bool listed = !only;
            for (const char* at = only; at && *at;) {
                char* end = nullptr;
                const long m = std::strtol(at, &end, 10);
                if (end == at) break;
                if (m == i) listed = true;
                at = *end == ',' ? end + 1 : end;
            }
            sources[i] = listed ? given[i] : &noProgram;
        }
        OptixModuleCompileOptions mo{};
        mo.maxRegisterCount = OPTIX_COMPILE_DEFAULT_MAX_REGISTER_COUNT;
        mo.optLevel = OPTIX_COMPILE_OPTIMIZATION_DEFAULT;
        // XPU2_OPTIX_LEVEL (0 to 3): a test build's lower optimization, compiled in a fraction of the time.
        if (const char* level = std::getenv("XPU2_OPTIX_LEVEL")) {
            static const OptixCompileOptimizationLevel levels[4] = {OPTIX_COMPILE_OPTIMIZATION_LEVEL_0, OPTIX_COMPILE_OPTIMIZATION_LEVEL_1,
                                                                   OPTIX_COMPILE_OPTIMIZATION_LEVEL_2, OPTIX_COMPILE_OPTIMIZATION_LEVEL_3};
            const int l = std::atoi(level);
            if (l >= 0 && l <= 3) mo.optLevel = levels[l];
        }
        mo.debugLevel = OPTIX_COMPILE_DEBUG_LEVEL_NONE;
        // Each module's own options: XPU2_OPTIX_LEVELS ("module:level,...", e.g. "0:1,5:2") sets some modules' levels, to
        // measure what a lighter level saves in compile memory and costs in speed.
        OptixModuleCompileOptions moduleOptions[ModuleCount];
        for (int i = 0; i < ModuleCount; ++i) moduleOptions[i] = mo;
        if (const char* levels = std::getenv("XPU2_OPTIX_LEVELS")) {
            static const OptixCompileOptimizationLevel named[4] = {OPTIX_COMPILE_OPTIMIZATION_LEVEL_0, OPTIX_COMPILE_OPTIMIZATION_LEVEL_1,
                                                                  OPTIX_COMPILE_OPTIMIZATION_LEVEL_2, OPTIX_COMPILE_OPTIMIZATION_LEVEL_3};
            for (const char* at = levels; *at;) {
                int module = -1, level = -1, used = 0;
                if (std::sscanf(at, "%d:%d%n", &module, &level, &used) != 2) break;
                if (module >= 0 && module < ModuleCount && level >= 0 && level <= 3) moduleOptions[module].optLevel = named[level];
                at += used;
                if (*at == ',') ++at;
            }
        }
        const OptixPipelineCompileOptions po = pipelineOptions();
        // The tasks write their feedback here until the modules complete or fail.
        static thread_local char logs[ModuleCount][8192];
        size_t lengths[ModuleCount];
        for (int i = 0; i < ModuleCount; ++i) lengths[i] = sizeof(logs[i]);
        // When each module completed (seconds from the start; negative: not yet).
        const auto began = std::chrono::steady_clock::now();
        double completedAt[ModuleCount];
        for (double& at : completedAt) at = -1;
        auto noteCompleted = [&] {
            for (int i = 0; i < ModuleCount; ++i) {
                if (!modules[i] || completedAt[i] >= 0) continue;
                OptixModuleCompileState state = OPTIX_MODULE_COMPILE_STATE_NOT_STARTED;
                if (optixModuleGetCompilationState(modules[i], &state) == OPTIX_SUCCESS && state == OPTIX_MODULE_COMPILE_STATE_COMPLETED) {
                    completedAt[i] = std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
                    std::fprintf(stderr, "OptiX module %d compiled at %.1f s\n", i, completedAt[i]);
                    std::fflush(stderr);
                }
            }
        };
        // Low memory (XPU2_COMPILE_LOW_MEMORY=1, from the kit's Preferences): one module at a time, on two threads at
        // most, so the compile's memory is about the largest module's alone rather than every module's at once. OptiX's
        // disk cache keeps each module as it completes, so a compile stopped on the way goes on from there. Progress is
        // then told in thousandths of the whole, each module an equal share (the kit's percent reads it as it reads
        // tasks).
        const bool lowMemory = compileLowMemory();
        int toCompile = 0;
        for (int i = 0; i < ModuleCount; ++i) toCompile += sources[i]->empty() ? 0 : 1;
        int modulesDone = 0;
        OptixResult error = OPTIX_SUCCESS;
        // The modules in only (every one with a source, where only is -1) compiled together on a pool of threads
        // through OptiX's compile tasks.
        auto compileSet = [&](int only) {
            std::mutex mutex;
            std::condition_variable wake;
            std::deque<OptixTask> tasks;
            for (int i = 0; i < ModuleCount; ++i) {
                if (sources[i]->empty() || (only >= 0 && i != only)) continue;
                OptixTask first = nullptr;
                if (optixModuleCreateFromPTXWithTasks(optix_, &moduleOptions[i], &po, sources[i]->data(), sources[i]->size(), logs[i], &lengths[i],
                                                      &modules[i], &first) != OPTIX_SUCCESS)
                    throw std::runtime_error("OptiX module: " + std::string(logs[i], std::min(lengths[i], sizeof(logs[i]))));
                if (first) tasks.push_back(first);
            }
            unsigned finished = 0;
            unsigned active = 0;
            bool done = tasks.empty(), heldNoted = false;
            auto tell = [&] {
                if (!options_.compileProgress) return;
                const unsigned waiting = unsigned(tasks.size()) + active;
                if (!lowMemory) {
                    options_.compileProgress(finished, waiting);
                    return;
                }
                const double share = finished + waiting ? double(finished) / double(finished + waiting) : 0.0;
                const unsigned whole = 1000u * unsigned(std::max(1, toCompile));
                const unsigned at = std::min(whole, unsigned(1000.0 * (double(modulesDone) + share)));
                options_.compileProgress(at, whole - at);
            };
            auto work = [&] {
                for (;;) {
                    OptixTask task;
                    {
                        std::unique_lock<std::mutex> lock(mutex);
                        // A task more only while the machine has room for it (compileMemoryRoom): one task at least
                        // runs, so the compile always moves; the others wait for memory as for work (each task can
                        // take GBs).
                        for (;;) {
                            wake.wait_for(lock, std::chrono::milliseconds(500), [&] { return done || !tasks.empty(); });
                            if (done) return;
                            if (tasks.empty()) continue;
                            if (active == 0 || compileMemoryRoom()) break;
                            if (!heldNoted) {
                                heldNoted = true;
                                std::printf("MoonRay XPU2 shaders: memory is short: compile tasks run fewer at a time\n");
                                std::fflush(stdout);
                            }
                        }
                        task = tasks.front();
                        tasks.pop_front();
                        ++active;
                    }
                    OptixTask additional[16]{};
                    unsigned count = 0;
                    const OptixResult status = optixTaskExecute(task, additional, 16, &count);
                    std::lock_guard<std::mutex> lock(mutex);
                    --active;
                    if (status != OPTIX_SUCCESS && error == OPTIX_SUCCESS) error = status;
                    if (error == OPTIX_SUCCESS)
                        for (unsigned i = 0; i < count; ++i) tasks.push_back(additional[i]);
                    else
                        tasks.clear();
                    ++finished;
                    noteCompleted();
                    tell();
                    if (tasks.empty() && active == 0) done = true;
                    wake.notify_all();
                }
            };
            unsigned threads = std::max(1u, std::min(lowMemory ? 2u : 16u, std::thread::hardware_concurrency()));
            // XPU2_COMPILE_THREADS: that many tasks at once (1: one at a time, each task's memory its own, to measure).
            if (const char* n = std::getenv("XPU2_COMPILE_THREADS")) threads = std::max(1, std::min(64, std::atoi(n)));
            std::vector<std::thread> workers;
            try {
                for (unsigned i = 1; i < threads; ++i) workers.emplace_back(work);
                work();
            } catch (...) {
                {
                    std::lock_guard<std::mutex> lock(mutex);
                    done = true;
                    wake.notify_all();
                }
                for (auto& w : workers) w.join();
                throw;
            }
            for (auto& w : workers) w.join();
            noteCompleted();
        };
        if (!lowMemory) {
            compileSet(-1);
        } else {
            std::printf("MoonRay XPU2 shaders: low memory: %d modules, one at a time\n", toCompile);
            std::fflush(stdout);
            for (int i = 0; i < ModuleCount && error == OPTIX_SUCCESS; ++i) {
                if (sources[i]->empty()) continue;
                compileSet(i);
                ++modulesDone;
                // The memory so far: the process's peak is about the largest module's.
                PROCESS_MEMORY_COUNTERS m{};
                m.cb = sizeof m;
                const bool known = K32GetProcessMemoryInfo(GetCurrentProcess(), &m, sizeof m);
                std::printf("MoonRay XPU2 shaders: module %d (%d of %d) compiled (memory %.1f GB, at most %.1f GB)\n", i, modulesDone, toCompile,
                            known ? double(m.PagefileUsage) / double(1ull << 30) : 0.0,
                            known ? double(m.PeakPagefileUsage) / double(1ull << 30) : 0.0);
                std::fflush(stdout);
            }
        }
        for (int i = 0; i < ModuleCount; ++i)
            if (modules[i] && completedAt[i] >= 0) std::fprintf(stderr, "OptiX module %d: %.1f s\n", i, completedAt[i]);
        // A module the tasks did not complete is compiled again on one thread, for OptiX's log.
        for (int i = 0; i < ModuleCount; ++i) {
            if (!modules[i]) continue;
            OptixModuleCompileState state = OPTIX_MODULE_COMPILE_STATE_FAILED;
            if (optixModuleGetCompilationState(modules[i], &state) == OPTIX_SUCCESS && state == OPTIX_MODULE_COMPILE_STATE_COMPLETED &&
                error == OPTIX_SUCCESS)
                continue;
            std::fprintf(stderr, "OptiX compile tasks: module %d state %x, result %d; compiling on one thread\n%.*s\n", i,
                         unsigned(state), int(error), int(std::min(lengths[i], sizeof(logs[i]))), logs[i]);
            optixModuleDestroy(modules[i]);
            modules[i] = nullptr;
            char log[8192];
            size_t length = sizeof(log);
            if (optixModuleCreateFromPTX(optix_, &moduleOptions[i], &po, sources[i]->data(), sources[i]->size(), log, &length, &modules[i]) !=
                OPTIX_SUCCESS)
                throw std::runtime_error("OptiX module: " + std::string(log, std::min(length, sizeof(log))));
        }
    }
    // One OptiX program: its modules, programs, pipeline and binding table.
    struct Program {
        // The groups: raygen, two misses, four hit groups (triangles, curves; the volume bounds' collecting two), then
        // the callables (async_gpu_device.h's MaterialCall order) and the exception program where it is on.
        static constexpr unsigned CallablesFirst = 7;
        OptixModule modules[ModuleCount]{};
        OptixProgramGroup groups[32]{};  // five, and the callables (async_gpu_device.h's MaterialCall)
        OptixPipeline pipeline = nullptr;
        OptixPipeline beside = nullptr;  // Rhea's launches beside a frame's (GpuLane::Beside)
        unsigned besideStack = 0;
        B records;
        // The stack sizes (create) and the continuation stack's parts: the raygen's and a trace's, the volume module's
        // volume callables', its subsurface callable's; stackC as set (fitStack).
        unsigned stackA = 0, stackB = 0, stackC = 0, stackBase = 0, ccVolume = 0, ccSubsurface = 0;
        bool fitted = false;
        bool ownsModules = true;  // the mapped program's are the first program's
        OptixShaderBindingTable sbt{};

        // Takes the compiled modules (compileModules) and makes their programs and pipeline. lens: the lens module, whose
        // camera then stands at the extras module's place (surface::CameraCallable): the path tracer calls the place.
        void create(GpuLane& lane, OptixModule (&compiled)[ModuleCount], OptixModule lens = nullptr) {
            for (int i = 0; i < ModuleCount; ++i) modules[i] = compiled[i];
            const OptixModule module = modules[0];
            const OptixPipelineCompileOptions po = pipelineOptions();
            char log[8192];
            size_t length = sizeof(log);
            OptixProgramGroupDesc desc[32] = {};
            desc[0].kind = OPTIX_PROGRAM_GROUP_KIND_RAYGEN;
            desc[0].raygen = {module, "__raygen__async"};
            desc[1].kind = OPTIX_PROGRAM_GROUP_KIND_MISS;
            desc[1].miss = {module, "__miss__radiance"};
            desc[2].kind = OPTIX_PROGRAM_GROUP_KIND_MISS;
            desc[2].miss = {module, "__miss__shadow"};
            desc[3].kind = OPTIX_PROGRAM_GROUP_KIND_HITGROUP;
            desc[3].hitgroup.moduleCH = module;
            desc[3].hitgroup.entryFunctionNameCH = "__closesthit__triangle";
            // Render booleans' any-hit: run only by rays that force it (a scene with cuts), the surfaces built without.
            desc[3].hitgroup.moduleAH = module;
            desc[3].hitgroup.entryFunctionNameAH = "__anyhit__boolean";
            // Curves: their spans' own intersection program, the same closest hit.
            desc[4].kind = OPTIX_PROGRAM_GROUP_KIND_HITGROUP;
            desc[4].hitgroup.moduleCH = module;
            desc[4].hitgroup.entryFunctionNameCH = "__closesthit__triangle";
            desc[4].hitgroup.moduleAH = module;
            desc[4].hitgroup.entryFunctionNameAH = "__anyhit__boolean";
            desc[4].hitgroup.moduleIS = module;
            desc[4].hitgroup.entryFunctionNameIS = "__intersection__curve";
            // The volume bounds' traversal (GpuBackend::volumeCrossings): every candidate kept by its any-hit program
            // (hit groups 2 and 3 of the table; the curves' never meet the bounds, but each type has its record).
            desc[5].kind = OPTIX_PROGRAM_GROUP_KIND_HITGROUP;
            desc[5].hitgroup.moduleAH = module;
            desc[5].hitgroup.entryFunctionNameAH = "__anyhit__volumeCrossing";
            desc[6].kind = OPTIX_PROGRAM_GROUP_KIND_HITGROUP;
            desc[6].hitgroup.moduleAH = module;
            desc[6].hitgroup.entryFunctionNameAH = "__anyhit__volumeCrossing";
            desc[6].hitgroup.moduleIS = module;
            desc[6].hitgroup.entryFunctionNameIS = "__intersection__curve";
            // The callables, in async_gpu_device.h's MaterialCall order: all of them in a program built in modules.
            static const struct { int module; const char* entry; bool continuation; } callables[] = {
                {1, "__direct_callable__shade", false},       {1, "__direct_callable__presence", false},
                {2, "__direct_callable__maps", false},        {3, "__direct_callable__lightSample", false},
                {3, "__direct_callable__lightIntersect", false}, {3, "__direct_callable__lightEval", false},
                {4, "__direct_callable__lobeEval", false},    {4, "__direct_callable__lobeSample", false},
                {4, "__direct_callable__lobeAlbedo", false},  {5, "__continuation_callable__volumeRadiance", true},
                {5, "__continuation_callable__subsurfaceRadiance", true}, {5, "__continuation_callable__volumeTransmittance", true},
                {6, "__direct_callable__dwaResolve", false}, {7, "__direct_callable__dwaLobes", false},
                {8, "__direct_callable__camera", false},     {8, "__direct_callable__aovLight", false},
                {8, "__direct_callable__aovVisibility", false}, {8, "__direct_callable__materialAovs", false},
                {5, "__continuation_callable__emissiveVolumeIntegral", true}};
            const bool split = modules[1] != nullptr;
            for (int i = 2; i < ModuleCount; ++i)
                if (i != VolumeMapsModule) cpu::need(!split || modules[i], "The GPU program's modules are incomplete: module " + std::to_string(i) + " is missing");
            const unsigned callableCount = split ? unsigned(sizeof(callables) / sizeof(callables[0])) : 0u;
            const unsigned count = CallablesFirst + callableCount + (exceptions() ? 1u : 0u);
            static_assert(CallablesFirst + sizeof(callables) / sizeof(callables[0]) <= sizeof(desc) / sizeof(desc[0]), "too many program groups");
            for (unsigned k = 0; k < callableCount; ++k) {
                desc[CallablesFirst + k].kind = OPTIX_PROGRAM_GROUP_KIND_CALLABLES;
                if (callables[k].continuation) {
                    desc[CallablesFirst + k].callables.moduleCC = modules[callables[k].module];
                    desc[CallablesFirst + k].callables.entryFunctionNameCC = callables[k].entry;
                } else {
                    const bool lensHere = lens && k == surface::CameraCallable;
                    desc[CallablesFirst + k].callables.moduleDC = lensHere ? lens : modules[callables[k].module];
                    desc[CallablesFirst + k].callables.entryFunctionNameDC = lensHere ? "__direct_callable__lens" : callables[k].entry;
                }
            }
            if (exceptions()) {  // the diagnostic's exception program, after the callables
                desc[count - 1].kind = OPTIX_PROGRAM_GROUP_KIND_EXCEPTION;
                desc[count - 1].exception = {module, "__exception__report"};
            }
            OptixProgramGroupOptions options{};
            length = sizeof(log);
            ox(optixProgramGroupCreate(lane.optix_, desc, count, &options, log, &length, groups));
            OptixPipelineLinkOptions link{};
            link.maxTraceDepth = 1;
            link.debugLevel = OPTIX_COMPILE_DEBUG_LEVEL_NONE;
            length = sizeof(log);
            ox(optixPipelineCreate(lane.optix_, &po, &link, groups, count, log, &length, &pipeline));
            OptixStackSizes stacks{};
            for (unsigned i = 0; i < count; ++i) ox(optixUtilAccumulateStackSizes(groups[i], &stacks));
            if (std::getenv("XPU2_ASYNC_STACKS"))  // a diagnostic: the raygen's stack shows state spilled across traces
                std::fprintf(stderr, "stacks: cssRG %u cssMS %u cssCH %u dssDC %u\n", stacks.cssRG, stacks.cssMS, stacks.cssCH, stacks.dssDC);
            unsigned a, b, c;
            ox(optixUtilComputeStackSizes(&stacks, 1, 0, 0, &a, &b, &c));
            if (split) {
                // The driver reserves a stack for every hardware thread, some 126 KB of the card a byte, and the utility's
                // worst case asks for the largest callable twice and a continuation callable below a closest hit. By the
                // real calls: the raygen calls the callables and the volume module's continuation callables, one level,
                // which call the direct ones; of the direct ones only shade and presence call others; closest hit, miss and
                // intersection call none. OptiX reports 24 bytes for the map callable, whose PTX frames add to some 1.1 KB
                // (mapsAtLeast keeps more than twice that), so what it reports is not taken alone.
                const auto own = [&](unsigned k) {
                    OptixStackSizes one{};
                    ox(optixUtilAccumulateStackSizes(groups[CallablesFirst + k], &one));
                    return one.dssDC;
                };
                constexpr unsigned mapsAtLeast = 4096, traceAtLeast = 512;
                const bool safe = safeStacks().load();
                const unsigned maps = std::max(own(2), safe ? 2 * mapsAtLeast : mapsAtLeast);
                const auto ownCC = [&](unsigned k) {
                    OptixStackSizes one{};
                    ox(optixUtilAccumulateStackSizes(groups[CallablesFirst + k], &one));
                    return one.cssCC;
                };
                a = 0;
                b = std::max({own(0) + std::max({maps, own(12), own(13)}), own(1) + maps, stacks.dssDC});
                c = stacks.cssRG + stacks.cssCC + std::max({stacks.cssCH, stacks.cssMS, stacks.cssIS + stacks.cssAH, safe ? 2 * traceAtLeast : traceAtLeast});
                stackBase = c - stacks.cssCC;
                ccVolume = std::max({ownCC(9), ownCC(11), ownCC(18)});
                ccSubsurface = ownCC(10);
                fitted = !safe && stacks.cssCC == std::max(ccVolume, ccSubsurface);
            }
            // Safe stacks: half as much again on each (the floors above doubled), on a 16-byte step; whole in every scene.
            if (safeStacks().load()) {
                const auto more = [](unsigned v) { return (v + v / 2 + 15u) & ~15u; };
                a = more(a), b = more(b), c = more(c);
                fitted = false;
            }
            // A test of the session's retry: XPU2_TEST_STACK_BYTES, a continuation stack too small, until safe stacks are on.
            if (const char* test = std::getenv("XPU2_TEST_STACK_BYTES"); test && !safeStacks().load()) {
                c = unsigned(std::max(0, std::atoi(test)));
                fitted = false;
            }
            stackA = a;
            stackB = b;
            stackC = c;
            // The stacks in the log once, and again when safe stacks come on: what OptiX measured on this card and what XPU2
            // asks for, so that a problem report from a card that failed says them (Report a Problem's XPU2 lines).
            {
                static std::atomic<int> said{-1};
                const int now = safeStacks().load() ? 1 : 0;
                if (said.exchange(now) != now) {
                    // The driver keeps them for every thread the card holds at once: 3.8 GB on a 3090, 5.9 on a 4090.
                    const double threads = double(lane.hardwareThreads()), gb = 1.0 / double(1ull << 30);
                    std::printf("MoonRay XPU2: GPU stacks%s: continuation %u bytes (%u in a scene without volumes or subsurface), direct "
                                "callables %u; in all %.1f GB of the card (%.1f) for its %.0f threads; OptiX's measure on this card: ray generation %u, "
                                "continuation callables %u, direct callables %u\n",
                                now ? " (safe: half as large again, whole in every scene)" : "", c, fitted ? stackBase : c, b,
                                threads * (double(a) + b + c) * gb, threads * (double(a) + b + (fitted ? stackBase : c)) * gb, threads, stacks.cssRG,
                                stacks.cssCC, stacks.dssDC);
                    std::fflush(stdout);
                }
            }
            if (std::getenv("XPU2_ASYNC_STACKS")) {
                for (unsigned i = 0; i < count; ++i) {
                    OptixStackSizes one{};
                    ox(optixUtilAccumulateStackSizes(groups[i], &one));
                    const char* name = i >= CallablesFirst && i - CallablesFirst < sizeof(callables) / sizeof(callables[0]) ? callables[i - CallablesFirst].entry : "";
                    std::fprintf(stderr, "stack of %u %s: rg %u ms %u ch %u dc %u cc %u is %u ah %u\n", i, name, one.cssRG, one.cssMS, one.cssCH, one.dssDC, one.cssCC, one.cssIS, one.cssAH);
                }
                std::fprintf(stderr, "stacks asked: from traversal %u, from state %u, continuation %u\n", a, b, c);
            }
            ox(optixPipelineSetStackSize(pipeline, a, b, c, 2));
            auto host = lane.pinned(sizeof(Record) * count);
            for (unsigned i = 0; i < count; ++i) ox(optixSbtRecordPackHeader(groups[i], static_cast<Record*>(host->host()) + i));
            records = lane.device(sizeof(Record) * count);
            gpu::Driver::check(lane.driver.cuMemcpyHtoDAsync_v2_p(records->pointer, host->host(), host->bytes, nullptr));
            lane.driver.drain();
            sbt.raygenRecord = records->pointer;
            sbt.missRecordBase = records->pointer + sizeof(Record);
            sbt.missRecordStrideInBytes = sizeof(Record);
            sbt.missRecordCount = 2;
            sbt.hitgroupRecordBase = records->pointer + 3 * sizeof(Record);
            sbt.hitgroupRecordStrideInBytes = sizeof(Record);
            sbt.hitgroupRecordCount = 4;
            if (split) {
                sbt.callablesRecordBase = records->pointer + CallablesFirst * sizeof(Record);
                sbt.callablesRecordStrideInBytes = sizeof(Record);
                sbt.callablesRecordCount = callableCount;
            }
            if (exceptions()) sbt.exceptionRecord = records->pointer + (count - 1) * sizeof(Record);
        }
        // The continuation stack a scene needs: the volume module's callables only where the scene can call them, the
        // volume ones where it has volumes, the subsurface one where a material scatters under its surface (cpu::Plan's
        // subsurface: a DwaBase-family material whose subsurface model is not none; any DwaBase material kept it before, some
        // 3.5 GB of the card on a 24 GB one). The driver keeps a stack for every hardware thread, so the frame left out is saved on each.
        // Between frames only (begin): no launch in flight.
        void fitStack(bool volumes, bool subsurface) {
            if (!fitted) return;
            const unsigned c = stackBase + std::max(volumes ? ccVolume : 0u, subsurface ? ccSubsurface : 0u);
            if (c == stackC) return;
            ox(optixPipelineSetStackSize(pipeline, stackA, stackB, c, 2));
            if (std::getenv("XPU2_ASYNC_STACKS")) std::fprintf(stderr, "continuation stack %u for the scene (volumes %d, subsurface %d)\n", c, int(volumes), int(subsurface));
            stackC = c;
        }
        void createBeside(GpuLane& lane) {
            const OptixPipelineCompileOptions po = pipelineOptions();
            OptixPipelineLinkOptions link{};
            link.maxTraceDepth = 1;
            link.debugLevel = OPTIX_COMPILE_DEBUG_LEVEL_NONE;
            char log[8192];
            size_t length = sizeof(log);
            ox(optixPipelineCreate(lane.optix_, &po, &link, groups, CallablesFirst, log, &length, &beside));
            OptixStackSizes stacks{};
            for (unsigned i = 0; i < CallablesFirst; ++i) ox(optixUtilAccumulateStackSizes(groups[i], &stacks));
            besideStack = (stacks.cssRG + std::max({stacks.cssCH, stacks.cssMS, stacks.cssIS + stacks.cssAH, 512u}) + 15u) & ~15u;
            ox(optixPipelineSetStackSize(beside, 0, 0, besideStack, 2));
        }
        void destroy() noexcept {
            if (beside) optixPipelineDestroy(beside);
            beside = nullptr;
            if (pipeline) optixPipelineDestroy(pipeline);
            for (auto& g : groups)
                if (g) optixProgramGroupDestroy(g);
            if (ownsModules)
                for (auto& m : modules)
                    if (m) optixModuleDestroy(m);
            pipeline = nullptr;
            for (auto& m : modules) m = nullptr;
            for (auto& g : groups) g = nullptr;
            records.reset();
        }
    };
    struct ParamSlot { B host, device; std::shared_ptr<gpu::Event> done; };
    struct Readback { B state, requests, touched; std::shared_ptr<gpu::Event> done; std::shared_ptr<TimingEvent> begun, ended; };
    struct Flight {
        U64 launch, firstChunk;
        U32 chunks;
        U64 parked, mayPark;
        gpu::StartClock::time_point started;
        Readback* readback;
        bool chain = false;
        U64 refines = 0, mayRefine = 0;  // provisional samples it renders again; the most it may make
        U64 samples = 0;                 // its chunks' samples
        LaunchParams* params = nullptr;  // its parameters as the card will copy them (pinned: cutShort)
        U64 itemBegin = 0, itemEnd = 0, most = 0;  // its chunks' items, and the most samples they may be
        bool left = false;                         // it leaves off before its end (leaveOff)
    };
    // The pass chain's kernels and buffers (beginChain).
    struct Chain {
        CUmodule module = nullptr;
        CUfunction errors = nullptr, trees = nullptr, masks = nullptr, compact = nullptr;
        B regions, nodes, nodeOffset, nodeCapacity, sat, satOffset, regionDone, tileMask, inImage, tileOrder,
            activeTiles, activeMasks, planned, base, params, hostPlanned, params_staging, staging;
        ChainArgs args{};
        U32 maxStep = 0;
        std::vector<std::shared_ptr<TimingEvent>> marks;
    };
    // Queues one of the chain's CUDA kernels with the chain's arguments first.
    template <class... A>
    void kernel(CUfunction f, U32 blocks, U32 threads, A&... extra) {
        void* args[] = {&chain_.args, &extra...};
        gpu::launched("adaptive pass bookkeeping");
        gpu::Driver::check(driver.cuLaunchKernel_p(f, blocks, 1, 1, threads, 1, 1, 0, stream_, args, nullptr));
    }
    // Reads back what the host needs after a launch, then clears the touch marks.
    void readBack(Readback& r) {
        copyOut(r.state, state_, sizeof(DeviceState));
        if (fine_.tiles) {
            ensure(r.requests, fine_.requestBytes());
            ensure(r.touched, fine_.tiles + 1);
            copyOut(r.requests, fine_.requests, fine_.requestBytes());
            copyOut(r.touched, fine_.touched, fine_.tiles + 1);
            gpu::Driver::check(driver.cuMemsetD8Async_p(fine_.touched->pointer, 0, fine_.tiles + 1, stream_));
        }
        if (!r.done) r.done = std::make_shared<gpu::Event>(driver);
        gpu::Driver::check(driver.cuEventRecord_p(r.done->value, stream_));
    }
    // A triangle mesh as the GPU holds it (prepare): its buffers and acceleration structure, its geometry and attribute
    // records; kept from one plan to the next while the plan's mesh is the same MeshData.
    struct MeshEntry {
        std::shared_ptr<const cpu::MeshData> data;  // held, so its address names no other mesh while cached
        std::vector<B> keep;
        OptixTraversableHandle handle = 0;
        mixed::Geometry geometry{};
        shade::MeshAttributes attributes{};
        MeshMotion motion{};
        std::vector<std::array<float, 6>> boxes;  // round so many parts of it in its own space, once they were asked for (boxesOf)
        unsigned boxesOf = 0;
    };
    std::map<const cpu::MeshData*, MeshEntry> meshCache_;
    // The scene before a drag (keepBefore), and where what moved since is told of on the card (StepCard::things): the boxes, a byte a mesh.
    struct Before {
        cpu::PlanView plan;
        OptixTraversableHandle top = 0;
        B geometry, attributes;
        std::vector<mixed::Geometry> meshes;
        std::vector<B> keep;
    } before_;
    struct Things {
        CUdeviceptr bounds = 0, which = 0;
        unsigned now = 0, all = 0;
    } things_;
    size_t movedLightsScratch_ = 0;
    U32 movedLightSlots_ = 0;
    // A moving mesh's time steps on the device (MeshMotion): tables of device pointers to arrays there, kept with it.
    MeshMotion uploadMotion(const cpu::MeshData& m, const shade::MeshAttributes& attributes, const std::vector<U64L>& vertexKeys, std::vector<B>& keep) {
        auto table = [&](const std::vector<U64L>& pointers) {
            B b = upload(pointers.data(), pointers.size() * sizeof(U64L));
            keep.push_back(b);
            return reinterpret_cast<const surface::V3* const*>(b->pointer);
        };
        auto steps = [&](const surface::V3* first, const std::vector<std::vector<surface::V3>>& later) {
            std::vector<U64L> pointers{reinterpret_cast<U64L>(first)};
            for (const auto& s : later) {
                B b = upload(s.data(), s.size() * sizeof(surface::V3));
                keep.push_back(b);
                pointers.push_back(b->pointer);
            }
            return table(pointers);
        };
        MeshMotion motion;
        motion.steps = unsigned(vertexKeys.size());
        motion.kind = m.subdSteps ? MotionSubd : m.stepShading ? MotionStepped : MotionPolygon;
        motion.positions = table(vertexKeys);
        if (!m.stepNormals.empty()) motion.normals = steps(attributes.normals, m.stepNormals);
        if (!m.stepDpds.empty()) {
            motion.dpds = steps(attributes.dpds, m.stepDpds);
            motion.dpdt = steps(attributes.dpdt, m.stepDpdt);
        }
        if (!m.normals1.empty()) {
            B b = upload(m.normals1.data(), m.normals1.size() * sizeof(surface::V3));
            keep.push_back(b);
            motion.normals1 = reinterpret_cast<const surface::V3*>(b->pointer);
        }
        if (!m.turns.empty()) {
            B b = upload(m.turns.data(), m.turns.size() * sizeof(float));
            keep.push_back(b);
            motion.turns = reinterpret_cast<const float*>(b->pointer);
        }
        return motion;
    }
    size_t meshesReused_ = 0;
    // A mesh in another pose: what it shares with the one it is a pose of (its triangles, its texture coordinates, its attributes) is on the
    // card already. Its points, normals and derivatives go into buffers of its own, and its tree is built in place: both are used again when
    // the same MeshData comes with the next pose but one (cpu::PosedMeshes), nothing of them asked for or given back meanwhile.
    struct PoseRoom {
        B vertices, normals, dpds, dpdt, tree, temporary;
        size_t treeBytes = 0, temporaryBytes = 0;
    };
    std::map<const cpu::MeshData*, PoseRoom> poseRooms_;
    void sendInto(B& to, const std::vector<surface::V3>& values) {
        const size_t bytes = values.size() * sizeof(surface::V3);
        if (!to || to->bytes < bytes) to = device(bytes);
        sendLarge(to, values.data(), bytes);
    }
    // The poses' own program (async_pose.cu) and what each recipe is on the card, some 70 MB for a dragon: sent once, as its first pose comes.
    struct PoseProgram {
        CUmodule module = nullptr;
        CUfunction points = nullptr, vertices = nullptr, strands = nullptr, boxes = nullptr;
        bool never = false;
    } poseProgram_;
    // Fur in a pose: the memory it has, and where it grows on the card, sent once.
    struct StrandRoom {
        B points, boxes, tree, temporary;
    };
    std::map<const cpu::MeshData*, StrandRoom> strandRooms_;
    struct StrandTables {
        std::shared_ptr<const strand_roots::Roots> of;
        B strand, corners, where, local, rest;
    };
    std::map<const strand_roots::Roots*, StrandTables> strandTables_;
    struct PoseTables {
        std::shared_ptr<const cpu::PoseRecipe> of;
        B mixFirst, mixOf, mixWeight, patches, vertexPatch, vertexRow, rows, ways, lifts, points, cage;
    };
    std::map<const cpu::PoseRecipe*, PoseTables> poseTables_;

public:
    // Whether the card works a pose out itself: its program is there, or made now (some milliseconds).
    bool posesHere() {
        PoseProgram& p = poseProgram_;
        if (p.vertices || p.never) return p.vertices != nullptr;
        p.never = true;
        if (options_.posePtx.empty()) return false;
        if (driver.cuModuleLoadData_p(&p.module, options_.posePtx.c_str()) != CUDA_SUCCESS) return p.module = nullptr, false;
        if (driver.cuModuleGetFunction_p(&p.points, p.module, "posePoints") != CUDA_SUCCESS ||
            driver.cuModuleGetFunction_p(&p.vertices, p.module, "poseVertices") != CUDA_SUCCESS ||
            driver.cuModuleGetFunction_p(&p.strands, p.module, "poseStrands") != CUDA_SUCCESS || driver.cuModuleGetFunction_p(&p.boxes, p.module, "poseBoxes") != CUDA_SUCCESS)
            p.points = p.vertices = p.strands = p.boxes = nullptr;
        return p.vertices != nullptr;
    }

private:
    // A pose worked out on the card, into the room's buffers; false where it cannot be, and nothing is done.
    bool poseHere(const cpu::MeshData& m, PoseRoom& room, const shade::MeshAttributes& a) {
        if (!m.posedBy || !m.cage || m.posedBy->poly || !posesHere()) return false;  // (a polygon mesh's points, and its normals, come as they are)
        const cpu::PoseRecipe& by = *m.posedBy;
        const X2SubdRecipe& r = by.r;
        if (m.cage->size() != r.cageCount || m.positions.size() != r.vertexCount) return false;
        PoseTables& t = poseTables_[&by];
        const auto once = [&](B& to, const void* from, size_t bytes) {
            if (to) return;
            to = device(std::max<size_t>(bytes, 16));
            sendLarge(to, from, bytes);
        };
        gpu::Allocating what("a mesh's poses");
        if (!t.of) {
            const size_t mixed = r.pointCount - r.cageCount, terms = r.mixFirst[mixed];
            once(t.mixFirst, r.mixFirst, (mixed + 1) * sizeof(unsigned)), once(t.mixOf, r.mixOf, terms * sizeof(unsigned)), once(t.mixWeight, r.mixWeight, terms * sizeof(float));
            once(t.patches, r.patches, size_t(r.patchCount) * cpu::PoseRecipe::Points * sizeof(unsigned));
            once(t.vertexPatch, r.vertexPatch, size_t(r.vertexCount) * sizeof(unsigned)), once(t.vertexRow, r.vertexRow, size_t(r.vertexCount) * sizeof(unsigned));
            once(t.rows, r.rows, size_t(r.rowCount) * X2_SUBD_ROW * sizeof(float)), once(t.ways, by.ways.data(), by.ways.size() * sizeof(float));
            if (!by.lifts.empty()) once(t.lifts, by.lifts.data(), by.lifts.size() * sizeof(float));
            t.points = device(size_t(r.pointCount) * 4 * sizeof(float)), t.cage = device(size_t(r.cageCount) * sizeof(surface::V3));
            t.of = m.posedBy;
        }
        // (A vertex that no face has keeps the place it has at rest.)
        const cpu::MeshData& rest = *m.posedFrom;
        const auto standing = [&](B& to, const std::vector<surface::V3>& values) {
            if (!to || to->bytes < values.size() * sizeof(surface::V3)) sendInto(to, values);
        };
        standing(room.vertices, rest.positions);
        if (a.normals) standing(room.normals, rest.normals);
        const bool ways = a.dpds && a.dpdt && !by.ways.empty();
        if (ways) standing(room.dpds, rest.dpds), standing(room.dpdt, rest.dpdt);
        else if (a.dpds && a.dpdt) return false;
        sendLarge(t.cage, m.cage->data(), m.cage->size() * sizeof(surface::V3));
        const auto in = [](const B& b) { return b ? reinterpret_cast<float*>(b->pointer) : nullptr; };
        const auto whole = [](const B& b) { return reinterpret_cast<const unsigned*>(b->pointer); };
        PoseArgs args{};
        args.cage = in(t.cage), args.mixFirst = whole(t.mixFirst), args.mixOf = whole(t.mixOf), args.mixWeight = in(t.mixWeight);
        args.patches = whole(t.patches), args.vertexPatch = whole(t.vertexPatch), args.vertexRow = whole(t.vertexRow), args.rows = in(t.rows), args.ways = in(t.ways);
        args.points = in(t.points), args.positions = in(room.vertices), args.normals = a.normals ? in(room.normals) : nullptr;
        args.dpds = ways ? in(room.dpds) : nullptr, args.dpdt = ways ? in(room.dpdt) : nullptr;
        args.cageCount = r.cageCount, args.pointCount = r.pointCount, args.vertexCount = r.vertexCount, args.side = by.side, args.lifts = in(t.lifts);
        void* given[] = {&args};
        constexpr unsigned Threads = 128;
        gpu::launched("a mesh's pose");
        gpu::Driver::check(driver.cuLaunchKernel_p(poseProgram_.points, (r.pointCount + Threads - 1) / Threads, 1, 1, Threads, 1, 1, 0, stream_, given, nullptr));
        gpu::launched("a mesh's pose");
        gpu::Driver::check(driver.cuLaunchKernel_p(poseProgram_.vertices, (r.vertexCount + Threads - 1) / Threads, 1, 1, Threads, 1, 1, 0, stream_, given, nullptr));
        return true;
    }
    // Fur in the pose of its skin, which is on the card by now (poseOnCard); or as it was prepared, where the skin is so again. Its boxes are the card's in any case.
    void strandsOnCard(unsigned i, const std::shared_ptr<const cpu::MeshData>& data, bool passing) {
        const cpu::MeshData& m = *data;
        StrandRoom& room = strandRooms_[data.get()];
        shade::MeshAttributes& a = meshAttributesHost_[i];
        const size_t count = m.curvePoints.size() / 4, spans = m.curveSpans.size() / 3;
        const auto sized = [&](B& b, size_t bytes) {
            if (!b || b->bytes < bytes) b = device(std::max<size_t>(bytes, 16));
        };
        gpu::Allocating what("fur in another pose");
        sized(room.points, count * 4 * sizeof(float)), sized(room.boxes, spans * sizeof(OptixAabb));
        const auto skin = m.rootedIn ? meshCache_.find(m.rootedIn.get()) : meshCache_.end();
        const bool program = posesHere(), here = program && !m.laidOut && m.rootedBy && skin != meshCache_.end();
        const auto in = [](const B& b) { return reinterpret_cast<float*>(b->pointer); };
        const auto whole = [](const B& b) { return reinterpret_cast<const unsigned*>(b->pointer); };
        StrandArgs args{};
        args.points = in(room.points), args.boxes = in(room.boxes), args.spans = a.curve.spans;
        args.count = unsigned(count), args.spanCount = unsigned(spans), args.perSpan = m.curveBasis == curves::BasisLinear ? 2u : 4u;
        void* given[] = {&args};
        constexpr unsigned Threads = 128;
        if (here) {
            const strand_roots::Roots& r = *m.rootedBy;
            StrandTables& t = strandTables_[&r];
            if (!t.of) {
                const auto once = [&](B& to, const void* from, size_t bytes) { to = device(std::max<size_t>(bytes, 16)), sendLarge(to, from, bytes); };
                once(t.strand, r.strand.data(), r.strand.size() * 4), once(t.corners, r.corners.data(), r.corners.size() * 4);
                once(t.where, r.where.data(), r.where.size() * 4), once(t.local, r.local.data(), r.local.size() * 4);
                once(t.rest, m.posedFrom->curvePoints.data(), m.posedFrom->curvePoints.size() * 4);
                t.of = m.rootedBy;
            }
            args.strand = whole(t.strand), args.corners = whole(t.corners), args.where = in(t.where), args.local = in(t.local), args.rest = in(t.rest);
            args.skin = &skin->second.geometry.vertices->x;
            gpu::launched("fur in another pose");
            gpu::Driver::check(driver.cuLaunchKernel_p(poseProgram_.strands, (args.count + Threads - 1) / Threads, 1, 1, Threads, 1, 1, 0, stream_, given, nullptr));
        } else {
            cpu::PosedMeshes::layOut(const_cast<cpu::MeshData&>(m));
            sendLarge(room.points, m.curvePoints.data(), m.curvePoints.size() * sizeof(float));
        }
        if (program) {
            gpu::launched("fur in another pose");
            gpu::Driver::check(driver.cuLaunchKernel_p(poseProgram_.boxes, (args.spanCount + Threads - 1) / Threads, 1, 1, Threads, 1, 1, 0, stream_, given, nullptr));
        } else {
            const curves::Set host = cpu::curveSet(m);
            std::vector<OptixAabb> boxes(spans);
            for (U32 k = 0; k < host.spanCount; ++k) curves::spanBounds(host, k, &boxes[k].minX, &boxes[k].maxX);
            sendLarge(room.boxes, boxes.data(), boxes.size() * sizeof(OptixAabb));
        }
        OptixBuildInput input{};
        const unsigned flag = OPTIX_GEOMETRY_FLAG_DISABLE_ANYHIT;
        const CUdeviceptr at = room.boxes->pointer;
        input.type = OPTIX_BUILD_INPUT_TYPE_CUSTOM_PRIMITIVES;
        auto& custom = input.customPrimitiveArray;
        custom.aabbBuffers = &at, custom.numPrimitives = unsigned(spans), custom.strideInBytes = sizeof(OptixAabb), custom.flags = &flag, custom.numSbtRecords = 1;
        OptixAccelBuildOptions options{};
        options.buildFlags = passing ? OPTIX_BUILD_FLAG_PREFER_FAST_BUILD : OPTIX_BUILD_FLAG_PREFER_FAST_TRACE;
        options.operation = OPTIX_BUILD_OPERATION_BUILD;
        OptixAccelBufferSizes sizes{};
        ox(optixAccelComputeMemoryUsage(optix_, &options, &input, 1, &sizes));
        sized(room.temporary, sizes.tempSizeInBytes), sized(room.tree, sizes.outputSizeInBytes);
        ox(optixAccelBuild(optix_, stream_, &options, &input, 1, room.temporary->pointer, room.temporary->bytes, room.tree->pointer, room.tree->bytes,
                           &instances_[i].traversableHandle, nullptr, 0));
        a.curve.points = reinterpret_cast<const float*>(room.points->pointer);
        for (int k = 0; k < 12; ++k) a.worldToObject[k] = m.worldToObject[k];
        placedKeep_[i] = {room.points, room.boxes, room.tree};
    }
    void poseOnCard(const std::shared_ptr<const cpu::MeshData>& data, bool passing) {
        const cpu::MeshData& m = *data;
        const MeshEntry& rest = meshCache_.at(m.posedFrom.get());
        PoseRoom& room = poseRooms_[data.get()];
        MeshEntry entry;
        entry.data = data, entry.keep = rest.keep, entry.geometry = rest.geometry, entry.attributes = rest.attributes;
        const bool here = poseHere(m, room, entry.attributes);
        if (!here) {
            // (Worked out by the processor, and sent. One that was left to the card is this step's own: nobody else has it yet.)
            cpu::PosedMeshes::layOut(const_cast<cpu::MeshData&>(m));
            sendInto(room.vertices, m.positions);
        }
        entry.geometry.vertices = reinterpret_cast<const surface::V3*>(room.vertices->pointer);
        shade::MeshAttributes& a = entry.attributes;
        for (int k = 0; k < 12; ++k) a.worldToObject[k] = m.worldToObject[k];
        if (a.positions) a.positions = entry.geometry.vertices;
        const auto own = [&](const surface::V3*& at, B& to, const std::vector<surface::V3>& values) {
            if (!at) return;
            if (!here) sendInto(to, values);
            at = reinterpret_cast<const surface::V3*>(to->pointer);
        };
        own(a.normals, room.normals, m.normals);
        if (a.dpds && a.dpdt) own(a.dpds, room.dpds, m.dpds), own(a.dpdt, room.dpdt, m.dpdt);
        OptixBuildInput input{};
        const unsigned flag = OPTIX_GEOMETRY_FLAG_DISABLE_ANYHIT;
        const CUdeviceptr points = room.vertices->pointer;
        input.type = OPTIX_BUILD_INPUT_TYPE_TRIANGLES;
        auto& tri = input.triangleArray;
        tri.vertexBuffers = &points;
        tri.numVertices = unsigned(m.positions.size());
        tri.vertexFormat = OPTIX_VERTEX_FORMAT_FLOAT3;
        tri.vertexStrideInBytes = sizeof(surface::V3);
        tri.indexBuffer = reinterpret_cast<CUdeviceptr>(entry.geometry.triangles);
        tri.numIndexTriplets = unsigned(m.triangles.size());
        tri.indexFormat = OPTIX_INDICES_FORMAT_UNSIGNED_INT3;
        tri.indexStrideInBytes = sizeof(cpu::Tri);
        tri.flags = &flag;
        tri.numSbtRecords = 1;
        OptixAccelBuildOptions options{};
        options.buildFlags = passing ? OPTIX_BUILD_FLAG_PREFER_FAST_BUILD : OPTIX_BUILD_FLAG_PREFER_FAST_TRACE;
        options.operation = OPTIX_BUILD_OPERATION_BUILD;
        OptixAccelBufferSizes sizes{};
        ox(optixAccelComputeMemoryUsage(optix_, &options, &input, 1, &sizes));
        gpu::Allocating what("a posed mesh's ray-tracing structure");
        if (!room.temporary || room.temporary->bytes < sizes.tempSizeInBytes) room.temporary = device(std::max<size_t>(sizes.tempSizeInBytes, 16));
        if (!room.tree || room.tree->bytes < sizes.outputSizeInBytes) room.tree = device(std::max<size_t>(sizes.outputSizeInBytes, 16));
        ox(optixAccelBuild(optix_, stream_, &options, &input, 1, room.temporary->pointer, room.temporary->bytes, room.tree->pointer, room.tree->bytes, &entry.handle,
                           nullptr, 0));
        // (Waited for by the tree over them all, made next: buildTops. What it stands on stays as long as it does.)
        for (const B& b : {room.vertices, room.normals, room.dpds, room.dpdt, room.tree})
            if (b) entry.keep.push_back(b);
        meshCache_[data.get()] = std::move(entry);
    }
    // A triangle mesh's buffers, structure and records made on the card.
    MeshEntry meshOnCard(const std::shared_ptr<const cpu::MeshData>& data) {
        const cpu::MeshData& m = *data;
        MeshEntry entry;
        entry.data = data;
        auto vertices = upload(m.positions.data(), m.positions.size() * sizeof(surface::V3));
        auto indices = upload(m.triangles.data(), m.triangles.size() * sizeof(cpu::Tri));
        // In motion, its vertices at each time step (OptiX's keys, evenly over the shutter as Embree's).
        std::vector<U64L> vertexKeys{vertices->pointer};
        for (const auto& s : m.steps) {
            auto step = upload(s.data(), s.size() * sizeof(surface::V3));
            vertexKeys.push_back(step->pointer);
            entry.keep.push_back(step);
        }
        OptixBuildInput input{};
        unsigned flag = OPTIX_GEOMETRY_FLAG_DISABLE_ANYHIT;
        input.type = OPTIX_BUILD_INPUT_TYPE_TRIANGLES;
        auto& tri = input.triangleArray;
        tri.vertexBuffers = vertexKeys.data();
        tri.numVertices = unsigned(m.positions.size());
        tri.vertexFormat = OPTIX_VERTEX_FORMAT_FLOAT3;
        tri.vertexStrideInBytes = sizeof(surface::V3);
        tri.indexBuffer = indices->pointer;
        tri.numIndexTriplets = unsigned(m.triangles.size());
        tri.indexFormat = OPTIX_INDICES_FORMAT_UNSIGNED_INT3;
        tri.indexStrideInBytes = sizeof(cpu::Tri);
        tri.flags = &flag;
        tri.numSbtRecords = 1;
        auto gas = build(input, unsigned(vertexKeys.size()));
        entry.handle = gas.second;
        entry.geometry = {reinterpret_cast<const surface::V3*>(vertices->pointer), reinterpret_cast<const surface::Triangle*>(indices->pointer),
                          unsigned(m.positions.size()), unsigned(m.triangles.size())};
        shade::MeshAttributes& attributes = entry.attributes;
        for (int k = 0; k < 12; ++k) attributes.worldToObject[k] = m.worldToObject[k];
        attributes.openSurface = cpu::openSurface(m);
        if (!m.prims.empty()) {
            auto prims = upload(m.prims.data(), m.prims.size() * sizeof(shade::PrimAttr));
            auto values = upload(m.primData.data(), std::max<size_t>(m.primData.size(), 1) * sizeof(float));
            attributes.prims = reinterpret_cast<const shade::PrimAttr*>(prims->pointer);
            attributes.primData = reinterpret_cast<const float*>(values->pointer);
            attributes.primCount = U32(m.prims.size());
            entry.keep.push_back(prims);
            entry.keep.push_back(values);
        }
        if (!m.normals.empty()) {
            auto normals = upload(m.normals.data(), m.normals.size() * sizeof(surface::V3));
            attributes.normals = reinterpret_cast<const surface::V3*>(normals->pointer);
            attributes.normalRate = m.normalRate;
            entry.keep.push_back(normals);
        }
        if (!m.uvs.empty()) {
            auto uvs = upload(m.uvs.data(), m.uvs.size() * sizeof(float));
            attributes.uvs = reinterpret_cast<const float*>(uvs->pointer);
            attributes.uvRate = m.uvRate;
            entry.keep.push_back(uvs);
        }
        if (!m.dpds.empty() && !m.dpdt.empty()) {  // a subdivision surface's limit derivatives
            auto dpds = upload(m.dpds.data(), m.dpds.size() * sizeof(surface::V3));
            auto dpdt = upload(m.dpdt.data(), m.dpdt.size() * sizeof(surface::V3));
            attributes.dpds = reinterpret_cast<const surface::V3*>(dpds->pointer);
            attributes.dpdt = reinterpret_cast<const surface::V3*>(dpdt->pointer);
            entry.keep.push_back(dpds);
            entry.keep.push_back(dpdt);
        }
        // Its triangles' polygon corners, where the wireframe or a polygon map (WireframeMap) reads them, and the
        // first time step's vertices they index: the GPU drew every quad's diagonal without them, where the CPU's
        // tiles (async_cpu.h) had them (the processing soak, 2026-12-02).
        if (!m.polyVertices.empty()) {
            auto poly = upload(m.polyVertices.data(), m.polyVertices.size() * sizeof(U32));
            attributes.polyVertices = reinterpret_cast<const U32*>(poly->pointer);
            attributes.positions = reinterpret_cast<const surface::V3*>(vertices->pointer);
            entry.keep.push_back(poly);
        }
        if (!m.steps.empty()) entry.motion = uploadMotion(m, attributes, vertexKeys, entry.keep);
        entry.keep.insert(entry.keep.end(), {vertices, indices, gas.first});
        return entry;
    }
    // What a placement-only edit changes (updatePlacements): every mesh's instance and attribute record as the card has
    // them, the top trees' buffers (replaced, not kept), each light's tables on the card by their host view, and a moved
    // instance's primitive attributes.
    std::vector<OptixInstance> instances_;
    std::vector<shade::MeshAttributes> meshAttributesHost_;
    std::vector<mixed::Geometry> geometryHost_;
    std::vector<B> tops_;
    std::map<const void*, const void*> lightTables_;
    // A light's picture, or its filter's, on the card: its arrays, then the Image with their places there.
    struct CardPicture {
        std::shared_ptr<const lights::ImageData> data;
        std::vector<gpu::B> keep;
        const lights::Image* image = nullptr;
    };
    std::map<const lights::ImageData*, CardPicture> cardPictures_;
    std::map<unsigned, std::vector<B>> placedKeep_;
    // The surfaces' tree over the instances, and the volumes' bounds' (the same geometry, each bounding mesh with its
    // visibility, both sides).
    void buildTops(const cpu::Plan& plan) {
        std::vector<B> made;
        if (instances_.empty()) {
            // No geometry (an empty scene, or one with only lights and an environment): nothing to build, which OptiX
            // refuses (error 7001); every ray traced against the empty handle misses and sees the environment and
            // lights, as MoonRay renders such a scene.
            scene_.traversable = 0;
            scene_.volumeTraversable = 0;
            tops_ = std::move(made);
            return;
        }
        // The any-hit program (async_gpu.cu __anyhit__boolean) only for the surfaces it may change: one a cutter cuts (a
        // role with cutters or a cut face). The rays leave any-hit to these flags (anyHitFlag), so every other surface
        // keeps the card's own fast traversal; any-hit kept each of its hits anyway. Rounded edges are shading
        // (round_xpu2.h): their meshes' hits are all kept, with no any-hit.
        std::vector<OptixInstance> flagged = instances_;
        for (size_t i = 0; i < flagged.size(); ++i) {
            const bool cut = plan.booleans && i < plan.booleanRoles.size() && (plan.booleanRoles[i].count || plan.booleanRoles[i].cap >= 0);
            if (cut) flagged[i].flags |= OPTIX_INSTANCE_FLAG_ENFORCE_ANYHIT;
        }
        auto instanceBuffer = upload(flagged.data(), flagged.size() * sizeof(OptixInstance));
        OptixBuildInput input{};
        input.type = OPTIX_BUILD_INPUT_TYPE_INSTANCES;
        input.instanceArray.instances = instanceBuffer->pointer;
        input.instanceArray.numInstances = unsigned(instances_.size());
        auto top = build(input);
        scene_.traversable = top.second;
        made.insert(made.end(), {instanceBuffer, top.first});
        if (!plan.volumes.empty()) {
            std::vector<OptixInstance> bounds = instances_;
            for (unsigned i = 0; i < bounds.size(); ++i) {
                bounds[i].visibilityMask = plan.meshes[i].volume >= 0 ? (plan.meshes[i].visibility & 0xffu) : 0u;
                bounds[i].flags = OPTIX_INSTANCE_FLAG_DISABLE_TRIANGLE_FACE_CULLING;
            }
            auto boundsBuffer = upload(bounds.data(), bounds.size() * sizeof(OptixInstance));
            OptixBuildInput vinput{};
            vinput.type = OPTIX_BUILD_INPUT_TYPE_INSTANCES;
            vinput.instanceArray.instances = boundsBuffer->pointer;
            vinput.instanceArray.numInstances = unsigned(bounds.size());
            auto vtop = build(vinput);
            scene_.volumeTraversable = vtop.second;
            made.insert(made.end(), {boundsBuffer, vtop.first});
        }
        tops_ = std::move(made);
    }
    // The lights' records (their tables already on the card: deviceLights point to them), a portal's reference copied as
    // the card has it, the mesh lights, light sets and the lights' trees.
    void uploadLights(const cpu::Plan& plan, std::vector<lights::Light>& deviceLights) {
        lightKeep_.clear();
        for (auto& l : deviceLights) {
            if (l.type != lights::Portal) continue;
            B b = upload(&deviceLights[l.refIndex], sizeof(lights::Light));
            lightKeep_.push_back(b);
            l.ref = reinterpret_cast<const lights::Light*>(b->pointer);
        }
        scene_.lights = upload(deviceLights.data(), deviceLights.size() * sizeof(lights::Light));
        scene_.meshLights = upload(plan.meshLights.data(), plan.meshLights.size() * sizeof(U32));
        scene_.lightSetBits = plan.lightSetBits.empty() ? nullptr : upload(plan.lightSetBits.data(), plan.lightSetBits.size() * sizeof(U32));
        scene_.lightMotion = scene_.lightMoved = nullptr;
        if (!plan.lightMotion.empty()) {
            scene_.lightMotion = upload(plan.lightMotion.data(), plan.lightMotion.size() * sizeof(lights::LightMotion));
            std::vector<U32> movedAt(plan.lights.size(), ~0u);
            for (size_t k = 0; k < plan.lightMotion.size(); ++k) movedAt[plan.lightMotion[k].light] = U32(k);
            scene_.lightMoved = upload(movedAt.data(), movedAt.size() * sizeof(U32));
        }
        scene_.lightTree = scene_.lightTreeRoots = nullptr;
        if (!plan.lightTree.empty()) {
            scene_.lightTree = upload(plan.lightTree.data(), plan.lightTree.size() * sizeof(lights::TreeNode));
            scene_.lightTreeRoots = upload(plan.lightTreeRoots.data(), plan.lightTreeRoots.size() * sizeof(int));
        }
    }
    std::vector<B> lightKeep_;
    // The grids on the device: dense ones (mapped BaseVolumes' baked extinction) and NanoVDB ones (VDB volumes); each grid's
    // host data as sent (a moved volume's baked grid made again is another, updatePlacements).
    std::vector<const void*> gridsSent_;
    // A grid's host data, dense or NanoVDB, by which a grid made again is told from the one sent.
    static const void* gridHeld(const volume::Grid& g) { return g.dense ? static_cast<const void*>(g.dense) : g.data; }
    // The glowing volumes' emissive regions and their distributions' pool (volume_emission.h), for the path tracer's
    // light samples toward them; none without (the integrator then finds no regions).
    void uploadRegions(const cpu::Plan& plan) {
        scene_.emissiveRegions = nullptr;
        scene_.emissionPool = nullptr;
        scene_.emissiveRegionCount = 0;
        if (plan.emissiveRegions.empty() || !volume::GpuEmission) return;
        gpu::Allocating what("the glowing volumes' regions");
        scene_.emissiveRegions = upload(plan.emissiveRegions.data(), plan.emissiveRegions.size() * sizeof(volume::Region));
        const std::vector<float> pool = plan.emissionPool.empty() ? std::vector<float>{0.0f} : plan.emissionPool;
        scene_.emissionPool = upload(pool.data(), pool.size() * sizeof(float));
        scene_.emissiveRegionCount = U32(plan.emissiveRegions.size());
    }
    std::vector<const float*> rainbowsSent_;
    // The rain curtains drawn as overlays (cpu::Plan's rainOverlays, volume_core.h RainOverlay): their curtains, each
    // phase an index among the rainbows uploadGrids sent.
    void uploadRainOverlays(const cpu::Plan& plan) {
        scene_.rainOverlays = nullptr;
        scene_.rainOverlayCount = 0;
        if (plan.rainOverlays.empty()) return;
        scene_.rainOverlays = upload(plan.rainOverlays.data(), plan.rainOverlays.size() * sizeof(volume::RainOverlay));
        scene_.rainOverlayCount = U32(plan.rainOverlays.size());
    }  // the rain tables uploadGrids sent, by their host arrays
    // Render booleans (cpu::Plan's booleans, booleans/sdf_booleans.h): the cutters, with their mesh grids' values, the
    // cutter lists and each mesh's role (with its cut mesh's grid) on the card; none without cuts.
    const sdfb::Scene* booleansSent_ = nullptr;
    // Rounded edges (cpu::Plan's rounds, round_xpu2.h): the grids, each mesh's grid, the edges and the cells' lists.
    const rnde::Scene* roundsSent_ = nullptr;
    // What was uploaded, held while its address is compared with the next plan's (roundsSent_, booleansSent_,
    // rainbowsSent_, gridsSent_): freed, a later plan's could be made at the same address and taken for it, its new
    // data never sent (the CPU lane's Embree scenes had the same trap: the user's animation crashed on frame 24).
    std::shared_ptr<const rnde::Scene> roundsHeld_;
    std::shared_ptr<const sdfb::Scene> booleansHeld_;
    std::vector<sdfb::Role> booleanRolesSent_;  // each mesh's role as last sent (host grid addresses)
    static bool sameRoles(const std::vector<sdfb::Role>& a, const std::vector<sdfb::Role>& b) {
        if (a.size() != b.size()) return false;
        for (size_t i = 0; i < a.size(); ++i) {
            const sdfb::Role &x = a[i], &y = b[i];
            if (x.first != y.first || x.count != y.count || x.cap != y.cap || x.inside.values != y.inside.values) return false;
        }
        return true;
    }
    std::vector<std::shared_ptr<rainbow::Mixer>> rainbowsHeld_;
    std::vector<std::shared_ptr<struct cpu::VdbGridData>> gridsHeld_;
    void uploadRounds(const cpu::Plan& plan) {
        scene_.roundGrids = scene_.roundMeshGrid = scene_.roundEdges = scene_.roundCells = scene_.roundList = scene_.roundCorners = nullptr;
        scene_.roundBlends = nullptr;
        scene_.roundBlendData.clear();
        scene_.roundBlendCount = 0;
        roundsSent_ = plan.rounds.get();
        roundsHeld_ = plan.rounds;
        if (!plan.rounds || plan.roundMeshGrid.empty()) return;
        gpu::Allocating what("the rounded edges' edges");
        const rnde::Scene& r = *plan.rounds;
        const std::vector<unsigned> list = r.list.empty() ? std::vector<unsigned>{0u} : r.list;
        const std::vector<rnde::Grid> grids = r.grids.empty() ? std::vector<rnde::Grid>(1) : r.grids;
        scene_.roundGrids = upload(grids.data(), grids.size() * sizeof(rnde::Grid));
        scene_.roundMeshGrid = upload(plan.roundMeshGrid.data(), plan.roundMeshGrid.size() * sizeof(int));
        const std::vector<rnde::Edge> edges = r.edges.empty() ? std::vector<rnde::Edge>(1) : r.edges;
        const std::vector<unsigned> cells = r.cells.empty() ? std::vector<unsigned>(2, 0u) : r.cells;
        scene_.roundEdges = upload(edges.data(), edges.size() * sizeof(rnde::Edge));
        scene_.roundCells = upload(cells.data(), cells.size() * sizeof(unsigned));
        scene_.roundList = upload(list.data(), list.size() * sizeof(unsigned));
        const std::vector<rnde::Corner> corners = r.corners.empty() ? std::vector<rnde::Corner>(1) : r.corners;
        scene_.roundCorners = upload(corners.data(), corners.size() * sizeof(rnde::Corner));
        // Where two rounding meshes meet (round_blend.h): their fields' values on the card, by their host arrays.
        if (!plan.roundBlends.empty()) {
            std::map<const float*, const float*> sent;
            std::vector<rnde::Blend> blends(plan.roundBlends);
            // Each blend's meshes' rounding on the card: the same places in the tables just sent.
            const auto onCard = [](const auto* host, const auto* hostBase, const B& sent) {
                using T = std::remove_cv_t<std::remove_pointer_t<decltype(host)>>;
                return host ? reinterpret_cast<const T*>(sent->pointer) + (host - hostBase) : nullptr;
            };
            for (auto& bl : blends) {
                bl.roundA = onCard(bl.roundA, r.grids.data(), scene_.roundGrids);
                bl.roundB = onCard(bl.roundB, r.grids.data(), scene_.roundGrids);
                bl.edges = reinterpret_cast<const rnde::Edge*>(scene_.roundEdges->pointer);
                bl.corners = reinterpret_cast<const rnde::Corner*>(scene_.roundCorners->pointer);
                bl.cells = reinterpret_cast<const unsigned*>(scene_.roundCells->pointer);
                bl.list = reinterpret_cast<const unsigned*>(scene_.roundList->pointer);
            }
            for (auto& bl : blends)
                for (sdfb::Grid* g : {&bl.a, &bl.b}) {
                    auto known = sent.find(g->values);
                    if (known == sent.end()) {
                        B values = upload(g->values, size_t(g->n[0]) * g->n[1] * g->n[2] * sizeof(float));
                        known = sent.emplace(g->values, reinterpret_cast<const float*>(values->pointer)).first;
                        scene_.roundBlendData.push_back(values);
                    }
                    g->values = known->second;
                }
            scene_.roundBlends = upload(blends.data(), blends.size() * sizeof(rnde::Blend));
            scene_.roundBlendCount = unsigned(blends.size());
        }
        scene_.roundMeshCount = unsigned(plan.roundMeshGrid.size());
        scene_.roundGridCount = unsigned(r.grids.size());
    }
    void uploadBooleans(const cpu::Plan& plan) {
        scene_.booleanData.clear();
        scene_.cutters = scene_.cutterList = scene_.booleanRoles = nullptr;
        scene_.booleanRoleCount = 0;
        booleansSent_ = plan.booleans.get();
        booleansHeld_ = plan.booleans;
        booleanRolesSent_ = plan.booleanRoles;
        if (!plan.booleans || plan.booleanRoles.empty()) return;
        gpu::Allocating what("the render booleans' cutters");
        std::map<const float*, const float*> sent;  // a grid's values on the card, by its host array
        auto grid = [&](sdfb::Grid& g) {
            if (!g.values) return;
            auto known = sent.find(g.values);
            if (known == sent.end()) {
                B values = upload(g.values, size_t(g.n[0]) * g.n[1] * g.n[2] * sizeof(float));
                known = sent.emplace(g.values, reinterpret_cast<const float*>(values->pointer)).first;
                scene_.booleanData.push_back(values);
            }
            g.values = known->second;
        };
        std::vector<sdfb::Cutter> cutters(plan.booleans->cutters);
        for (auto& c : cutters) grid(c.grid);
        std::vector<sdfb::Role> roles(plan.booleanRoles);
        for (auto& r : roles) grid(r.inside);
        const std::vector<unsigned> list = plan.booleans->cutterList.empty() ? std::vector<unsigned>{0u} : plan.booleans->cutterList;
        if (cutters.empty()) cutters.resize(1);
        scene_.cutters = upload(cutters.data(), cutters.size() * sizeof(sdfb::Cutter));
        scene_.cutterList = upload(list.data(), list.size() * sizeof(unsigned));
        scene_.booleanRoles = upload(roles.data(), roles.size() * sizeof(sdfb::Role));
        scene_.booleanRoleCount = U32(roles.size());
    }
    void uploadGrids(const cpu::Plan& plan) {
        // The rain volumes' tables (Rainbows in rain; cpu_scene.h's admitRainVolume): each one's arrays, and its view
        // on the card's own memory.
        scene_.rainbowData.clear();
        scene_.rainbows = nullptr;
        scene_.rainbowCount = 0;
        rainbowsSent_.clear();
        for (const auto& v : plan.rainbowViews) rainbowsSent_.push_back(v.theta);
        rainbowsHeld_ = plan.rainbowMixers;
        if (!plan.rainbowViews.empty()) {
            gpu::Allocating what("the rain volumes' rainbow tables");
            std::vector<rainbow::View> views(plan.rainbowViews);
            for (auto& v : views) {
                const size_t n = size_t(v.count);
                B theta = upload(v.theta, n * sizeof(float)), rgb = upload(v.rgb, n * 3 * sizeof(float)), cdf = upload(v.cdf, n * sizeof(float));
                v.theta = reinterpret_cast<const float*>(theta->pointer);
                v.rgb = reinterpret_cast<const float*>(rgb->pointer);
                v.cdf = reinterpret_cast<const float*>(cdf->pointer);
                scene_.rainbowData.push_back(theta), scene_.rainbowData.push_back(rgb), scene_.rainbowData.push_back(cdf);
                if (v.oriented) {
                    // Oriented ice crystals' map for the sun (rainbow_phase.h View::oriented).
                    B oriented = upload(v.oriented, size_t(v.orientedE) * size_t(v.orientedZ) * 3 * sizeof(float));
                    v.oriented = reinterpret_cast<const float*>(oriented->pointer);
                    scene_.rainbowData.push_back(oriented);
                }
            }
            scene_.rainbows = upload(views.data(), views.size() * sizeof(rainbow::View));
            scene_.rainbowCount = U32(views.size());
        }
        scene_.gridData.clear();
        scene_.volumeGrids = nullptr;
        scene_.volumeGridCount = 0;
        gridsSent_.clear();
        gridsHeld_ = plan.volumeGrids;
        if (plan.volumeGridViews.empty()) return;
        std::vector<volume::Grid> views(plan.volumeGridViews.begin(), plan.volumeGridViews.end());
        for (auto& g : views) {
            gridsSent_.push_back(gridHeld(g));
            if (!g.dense) {
                // A VDB grid: its NanoVDB buffer whole (it holds its nodes by offsets, so it reads where it lands), for
                // volume_grid.h to sample on the card as the host does.
                const void* host = g.data;
                g.data = nullptr;
                if (!host || !volume::GpuVdb) continue;  // not sent while the card does not render VDB volumes
                const size_t bytes = size_t(static_cast<const nanovdb::GridData*>(host)->mGridSize);
                if (!bytes) continue;
                gpu::Allocating what("a VDB volume's grid");
                B data = upload(host, bytes);
                g.data = reinterpret_cast<const void*>(data->pointer);
                scene_.gridData.push_back(data);
                continue;
            }
            g.data = nullptr;
            const size_t floats = size_t(g.dims[0]) * size_t(g.dims[1]) * size_t(g.dims[2]) * 3;
            if (!floats) {
                g.dense = nullptr;
                continue;
            }
            B data = upload(g.dense, floats * sizeof(float));
            g.dense = reinterpret_cast<const float*>(data->pointer);
            scene_.gridData.push_back(data);
        }
        scene_.volumeGrids = upload(views.data(), views.size() * sizeof(volume::Grid));
        scene_.volumeGridCount = U32(views.size());
    }
    struct Scene {
        std::vector<B> keep;
        U64 traversable = 0, volumeTraversable = 0, standInTraversable = 0;
        bool defersVolumes = false;  // volumes the GPU defers to the CPU lane (standIns)
        B volumeGrids;               // the volumes' grids as the device reads them, and the dense grids' data
        std::vector<B> gridData;
        U32 volumeGridCount = 0;
        B rainbows;                  // the rain volumes' tables (uploadGrids), and their arrays
        B rainOverlays;              // the rain curtains drawn as overlays (uploadRainOverlays)
        U32 rainOverlayCount = 0;
        B cutters, cutterList, booleanRoles;  // render booleans (uploadBooleans), and their grids' values
        B roundGrids, roundMeshGrid, roundEdges, roundCells, roundList, roundCorners;  // rounded edges (uploadRounds)
        B roundBlends;                   // where rounding meshes meet (rnde::Blend)
        std::vector<B> roundBlendData;   // their fields' values
        unsigned roundBlendCount = 0;
        U32 roundMeshCount = 0, roundGridCount = 0;
        std::vector<B> booleanData;
        U32 booleanRoleCount = 0;
        std::vector<B> rainbowData;
        U32 rainbowCount = 0;
        B emissiveRegions, emissionPool;  // the glowing volumes' regions (uploadRegions)
        U32 emissiveRegionCount = 0;
        B provSums, provCounts, hostProvSums, hostProvCounts;
        B geometry, materials, lights, meshLights, lightSetBits, lightTree, lightTreeRoots, lightMotion, lightMoved, volumes, meshVolumes, filters, filterLists, filterTables, meshFilterTable, walkSequences, meshMaterials, meshAttributes, meshMotion, materialPool, scratch, config, maps, textures, sums, odd, counts,
            hostSums,
            hostOdd, hostCounts, aovTables, geomLabels, aovs, hostAovs, aovClosest, hostAovClosest, hostAovDepths, heat, hostHeat, cryptoHeads,
            cryptoNodes, cryptoNodeCount, deepHeads, deepNodes, deepNodeCount;
        B passMask[PassSlots], passBase[PassSlots], passStaging[PassSlots], errors, hostErrors;
        std::shared_ptr<gpu::Event> filmDone, errorsDone, previewDone, aovInitDone;
        size_t mipBytes = 0;
    };
    // The fine-detail cache: every tile of the scene's textures' levels on demand (the finest, and each larger than
    // host_texture.h's residentSide()) has an
    // id; resident ones occupy a slot of the slab.
    struct Fine {
        U32 tiles = 0, slots = 0, requestCapacity = 0;
        U64 requestHead = 0;
        size_t loaded = 0, evicted = 0;
        B tileState, requests, touched, pageEntry, slab;
        // A tile's host level, its page there and its size: its texels decoded on the host when first sent up
        // (tex::Mip::load) where the level is read on demand.
        struct Source { const tex::Mip* mip; U32 page; U32 bytes; U32 kind; };
        std::vector<Source> sources;      // host texels of each tile id
        // The cache's slots by size, one kind for each size the scene's formats have (an 8-bit grey map's tile takes 1 KB, a
        // float one's 12 KB), numbered on from first: its own share of the budget (slots), its free slots and its eviction.
        // Its slots are made as tiles come to need them, a block of 64 MB at a time (made of them so far), so a scene whose
        // tiles are mostly never read, or flat, holds only what it uses.
        struct Kind {
            size_t slotBytes = 0;
            U32 slots = 0, first = 0, tiles = 0, made = 0, blockSlots = 1;
            std::vector<U32> freeSlots;
            std::vector<B> blocks;
        };
        std::vector<Kind> classes;
        size_t slabBytes = 0;             // the slots' bytes made so far
        size_t limitBytes = 0;            // and at most (the budget)
        size_t flat = 0;                  // flat tiles held as one value (flatPool)
        B flatPool;                       // each tile id's 16 bytes: a flat tile's value
        // Wide tiles (tex::widePage: a float file's tile past half floats' range, in floats), each in memory of its own for the
        // session: a sun's few tiles in an HDR.
        std::vector<B> wide;
        std::vector<U32> slotTile, tileSlot;
        std::vector<U64> lastUse;
        std::vector<U32> pending;
        // Asked for and being read from the disk beside the frame (landHeld). A reading failed: read again where a launch waits
        // for them (commitTiles), which says why.
        std::vector<U32> away;
        bool awayFailed = false;
        // The first frames' tiles, loaded ahead of their asking (prefetchTiles): each texture's level its meshes show
        // and the next coarser, by the kit's texture needs. Fed to pending a part at a time, into free slots only.
        std::vector<U32> prefetch;
        size_t prefetchAt = 0, prefetched = 0;
        size_t requestBytes() const { return size_t(requestCapacity) * sizeof(U32); }
    };

    static void ox(OptixResult e) { gpu::ox(e); }
    B device(size_t bytes) { return std::make_shared<gpu::Buffer>(driver, bytes); }
    B pinned(size_t bytes) { return std::make_shared<gpu::Buffer>(driver, bytes, true); }
    void ensure(B& b, size_t bytes) {
        if (!b || b->bytes < bytes) b = pinned(bytes);
    }
    void copyIn(const B& d, const void* host, size_t bytes) {
        gpu::Driver::check(driver.cuMemcpyHtoDAsync_v2_p(d->pointer, host, bytes, stream_));
    }
    void copyOut(const B& h, const B& d, size_t bytes) {
        gpu::Driver::check(driver.cuMemcpyDtoHAsync_v2_p(h->host(), d->pointer, bytes, stream_));
    }
    void memset32(CUdeviceptr p, unsigned value, size_t words) {
        if (words) gpu::Driver::check(driver.cuMemsetD32Async_p(p, value, words, stream_));
    }
    B upload(const void* data, size_t bytes) {
        if (bytes > StagingChunk) return uploadLarge(data, bytes);
        auto h = pinned(std::max<size_t>(bytes, 4)), d = device(std::max<size_t>(bytes, 4));
        std::memcpy(h->host(), data, bytes);
        copyIn(d, h->host(), bytes);
        uploads_.push_back(h);
        return d;
    }
    // A large array (the rounded edges' blend grids where meshes meet, gigabytes in the user's Hyundai, 2026-12-11) sent
    // through two reused pinned buffers of StagingChunk in turn, a piece at a time: pinned RAM (XPU2's budget, 8 GB) never
    // holds the whole array. Every upload staged whole, held until the scene was ready, filled it; XPU2 then took it for
    // too many textures, shrank them four times over and gave the scene to MoonRay. One buffer is filled while the other's
    // piece is on its way, and only that buffer's own copy is waited for (its event on the upload stream), never the card
    // as a whole: an upload during a live preview does not wait for the frame being traced (the user, 2026-12-11).
    static constexpr size_t StagingChunk = size_t(64) << 20;
    static void landed(gpu::Event& e) {
        while (!e.ready()) std::this_thread::yield();
    }
    B uploadLarge(const void* data, size_t bytes) {
        auto d = device(bytes);
        sendLarge(d, data, bytes);
        return d;
    }
    void sendLarge(const B& d, const void* data, size_t bytes) {
        for (int k = 0; k < 2; ++k)
            if (!uploadStaging_[k]) uploadStaging_[k] = pinned(StagingChunk), uploadLanded_[k] = std::make_shared<gpu::Event>(driver);
        const char* from = static_cast<const char*>(data);
        for (size_t at = 0; at < bytes; at += StagingChunk) {
            const int k = uploadNext_;
            uploadNext_ ^= 1;
            const size_t piece = std::min(StagingChunk, bytes - at);
            if (uploadPending_[k]) landed(*uploadLanded_[k]);  // this buffer's last piece is on the card
            std::memcpy(uploadStaging_[k]->host(), from + at, piece);
            gpu::Driver::check(driver.cuMemcpyHtoDAsync_v2_p(d->pointer + at, uploadStaging_[k]->host(), piece, stream_));
            gpu::Driver::check(driver.cuEventRecord_p(uploadLanded_[k]->value, stream_));
            uploadPending_[k] = true;
        }
    }
    // An acceleration structure, compacted (OptiX's compaction), its temporary memory and the uploads it read let go as
    // soon as it is made. Before, every build's temporary memory and every upload's pinned copy were held until the whole
    // scene was ready, so the card's peak was their sum (about 23 bytes of the card a byte of geometry).
    std::pair<B, OptixTraversableHandle> build(const OptixBuildInput& input, unsigned keys = 1) {
        OptixAccelBuildOptions options{};
        options.buildFlags = OPTIX_BUILD_FLAG_PREFER_FAST_TRACE | OPTIX_BUILD_FLAG_ALLOW_COMPACTION;
        options.operation = OPTIX_BUILD_OPERATION_BUILD;
        if (keys > 1) {  // geometry in motion: its keys evenly over the shutter, the samples' times 0 to 1
            options.motionOptions.numKeys = static_cast<unsigned short>(keys);
            options.motionOptions.flags = OPTIX_MOTION_FLAG_NONE;
            options.motionOptions.timeBegin = 0.0f;
            options.motionOptions.timeEnd = 1.0f;
        }
        OptixAccelBufferSizes sizes{};
        ox(optixAccelComputeMemoryUsage(optix_, &options, &input, 1, &sizes));
        gpu::Allocating what("geometry's ray-tracing structures");
        auto temporary = device(std::max<size_t>(sizes.tempSizeInBytes, 16));
        auto output = device(std::max<size_t>(sizes.outputSizeInBytes, 16));
        auto compactedSize = device(8);
        auto sizeHost = pinned(8);
        OptixAccelEmitDesc emit{};
        emit.type = OPTIX_PROPERTY_TYPE_COMPACTED_SIZE;
        emit.result = compactedSize->pointer;
        OptixTraversableHandle handle = 0;
        ox(optixAccelBuild(optix_, stream_, &options, &input, 1, temporary->pointer, temporary->bytes, output->pointer,
                           output->bytes, &handle, &emit, 1));
        copyOut(sizeHost, compactedSize, 8);
        gpu::Driver::check(driver.cuCtxSynchronize_p());
        temporary.reset();
        uploads_.clear();  // every copy so far is done: their pinned staging goes
        uint64_t compacted = 0;
        std::memcpy(&compacted, sizeHost->host(), 8);
        builtBytes_ += output->bytes;
        if (compacted && compacted < output->bytes - output->bytes / 8) {
            auto small = device(size_t(compacted));
            OptixTraversableHandle smallHandle = 0;
            ox(optixAccelCompact(optix_, stream_, handle, small->pointer, small->bytes, &smallHandle));
            gpu::Driver::check(driver.cuCtxSynchronize_p());
            compactedBytes_ += small->bytes;
            return {small, smallHandle};
        }
        compactedBytes_ += output->bytes;
        return {output, handle};
    }
    // The acceleration structures' memory as built and as kept (the lane's memory line).
    size_t builtBytes_ = 0, compactedBytes_ = 0;

    // One more block of a kind's slots, where its budget has room and the card has the memory; false where neither.
    bool growKind(Fine::Kind& c) {
        if (c.made >= c.slots) return false;
        const U32 n = std::min(c.blockSlots, c.slots - c.made);
        try {
            gpu::Allocating what("the fine-detail texture cache");
            c.blocks.push_back(device(size_t(n) * c.slotBytes));
        } catch (const std::exception&) {
            c.slots = c.made;  // the card is full: the kind keeps the slots it has, and evicts
            return false;
        }
        for (U32 s = n; s-- > 0;) c.freeSlots.push_back(c.first + c.made + s);
        c.made += n;
        fine_.slabBytes += size_t(n) * c.slotBytes;
        return true;
    }
    // A slot's place on the card: its block, and its place in it.
    CUdeviceptr slotAddress(const Fine::Kind& c, U32 s) const {
        const U32 local = s - c.first;
        return c.blocks[local / c.blockSlots]->pointer + size_t(local % c.blockSlots) * c.slotBytes;
    }
    // A flat tile's tileSlot: resident, in no slot (its value in the flat pool).
    static constexpr U32 FlatSlot = NoSlot - 1;
    // The slot kind of a tile on demand of this format, made as first met: its whole tile's bytes, at 16-byte steps.
    U32 kindOf(unsigned format) {
        const size_t bytes = (size_t(format == 2 ? tex::tileBytes(2, 0) : tex::Tile * tex::Tile * tex::texelBytes(format)) + 15) / 16 * 16;
        for (size_t k = 0; k < fine_.classes.size(); ++k)
            if (fine_.classes[k].slotBytes == bytes) return U32(k);
        fine_.classes.push_back({bytes});
        return U32(fine_.classes.size() - 1);
    }
    void prepareTextures(const cpu::Plan& plan) {
        std::vector<std::shared_ptr<texture::File>> files;
        for (auto* bindings : {&plan.diffuseMaps, &plan.emissionMaps})
            for (auto& pair : *bindings)
                if (std::find(files.begin(), files.end(), pair.second.file) == files.end()) files.push_back(pair.second.file);
        for (auto& file : plan.textures)
            if (std::find(files.begin(), files.end(), file) == files.end()) files.push_back(file);
        fine_ = {};
        // The card's count of the tiles asked for starts again with the list of them. A frame's begin() does so too, but Rhea's
        // light is launched before it where the scene was made again for an edit: it took as many places as the scene before had
        // asked for out of the new list, not one of them written, and the session ended there (2026-12-26).
        if (state_) memset32(state_->pointer + offsetof(DeviceState, requestTail), 0, sizeof(U64) / 4);
        fine_.sources.push_back({nullptr, 0, 0, 0});  // id 0 is untracked
        singleLevel_ = false;
        std::vector<std::pair<std::shared_ptr<texture::File>, B>> images;
        std::vector<std::pair<B, std::vector<U32>>> demandPages;  // per level on demand: page array and its tile ids
        std::vector<U32> prefetchCoarse, prefetchFine;  // prefetchTiles: the next coarser levels' tiles first, then the finer
        size_t cardFree = 0, cardTotal = 0, mipBytes = 0;
        const bool cardKnown = memoryInfo(cardFree, cardTotal);
        for (auto& file : files) {
            cpu::need(bool(file->pyramid), "Missing host mip pyramid");
            // A realtime plan's from its first level of 1024 pixels or less (Pyramid::view).
            const auto& host = file->pyramid->view(plan.realtime);
            tex::Image descriptor{};
            descriptor.count = host.count;
            if (host.count < 2) singleLevel_ = true;  // no level up for partial shading (sizeParked)
            // Which levels load on demand: the finest, and every one the host reads a tile at a time (host_texture.h's
            // residentSide()). A texture seen from afar reads only its coarser levels' tiles, one not seen none; levels 1 and
            // up were all sent at load, and a scene of large textures went to texture overflow mode for what it never read.
            const auto onDemand = [&](unsigned level) { return level == 0 || host.levels[level].load != nullptr; };
            // The others, the coarsest, resident for the whole session, in their format (tex::Mip::format), each tile at a
            // 16-byte boundary so that a float level's texels are aligned whatever came before.
            std::vector<unsigned char> packed;
            std::vector<std::vector<size_t>> offsets(host.count);
            for (unsigned level = 1; level < host.count; ++level) {
                if (onDemand(level)) continue;
                const auto m = host.levels[level];
                const unsigned nx = (m.width + tex::Tile - 1) / tex::Tile, ny = (m.height + tex::Tile - 1) / tex::Tile;
                for (unsigned i = 0; i < nx * ny; ++i) {
                    const unsigned tx = i % nx, ty = i / nx;
                    const size_t count = size_t(std::min(tex::Tile, m.width - tx * tex::Tile)) *
                                         std::min(tex::Tile, m.height - ty * tex::Tile);
                    packed.resize((packed.size() + 15) / 16 * 16);
                    offsets[level].push_back(packed.size());
                    const auto* from = reinterpret_cast<const unsigned char*>(m.pages[i]);
                    packed.insert(packed.end(), from, from + tex::tileBytes(m.format, U32(count)));
                }
            }
            // Resident levels that would not fit, the rest of the frame besides (the session's texture overflow mode).
            mipBytes += packed.size();
            if (cardKnown && mipBytes + std::max<size_t>(cardTotal / 20, 256ull << 20) > cardFree)
                throw std::runtime_error("the textures do not fit on the card (texture overflow)");
            gpu::Allocating what("a texture's coarser levels");
            B pixels = packed.empty() ? B() : upload(packed.data(), packed.size());
            scene_.mipBytes += packed.size();
            for (unsigned level = 1; level < host.count; ++level) {
                if (onDemand(level)) continue;
                std::vector<const surface::V3*> pages;
                for (size_t o : offsets[level]) pages.push_back(reinterpret_cast<const surface::V3*>(pixels->pointer + o));
                auto table = upload(pages.data(), pages.size() * sizeof(pages[0]));
                descriptor.levels[level] = {host.levels[level].width, host.levels[level].height,
                                            reinterpret_cast<const surface::V3* const*>(table->pointer), 0, host.levels[level].format};
                scene_.keep.push_back(table);
            }
            // The levels on demand start empty; their tiles are numbered for the cache.
            for (unsigned level = 0; level < host.count; ++level) {
                if (!onDemand(level)) continue;
                const auto m = host.levels[level];
                const unsigned nx = (m.width + tex::Tile - 1) / tex::Tile, ny = (m.height + tex::Tile - 1) / tex::Tile;
                std::vector<const surface::V3*> none(size_t(nx) * ny, nullptr);
                auto table = upload(none.data(), none.size() * sizeof(none[0]));
                const U32 base = U32(fine_.sources.size());
                std::vector<U32> ids;
                for (unsigned i = 0; i < nx * ny; ++i) {
                    const unsigned tx = i % nx, ty = i / nx;
                    const U32 count = std::min(tex::Tile, m.width - tx * tex::Tile) * std::min(tex::Tile, m.height - ty * tex::Tile);
                    fine_.sources.push_back({&host.levels[level], i, tex::tileBytes(m.format, count), kindOf(m.format)});
                    ++fine_.classes[fine_.sources.back().kind].tiles;
                    ids.push_back(base + i);
                }
                descriptor.levels[level] = {m.width, m.height, reinterpret_cast<const surface::V3* const*>(table->pointer), base, m.format};
                demandPages.push_back({table, ids});
                scene_.keep.push_back(table);
            }
            // The first frame's tiles of this texture, ahead of it (prefetchTiles). The kit's need (texture_density.py:
            // the texels across its nearest mesh can show, times its margin of two; the most over an animation's frames)
            // names the finest level a frame reads: the finest at least half the need a side. That and every coarser
            // level on demand down to the resident ones (a third more than it alone at most): a mesh's far parts, a slant
            // and the kit's margin read coarser levels, and a need taken over a whole animation or from the mesh's
            // nearest point is often larger than a frame reads. Not for realtime, whose frames may pop (and the kit
            // names it none).
            if (!plan.realtime && prefetchOn())
                if (const unsigned need = texture::needed(file->name.string())) {
                    const unsigned shown = std::max(1u, need / 2);
                    unsigned finest = 0;
                    for (unsigned level = 0; level < host.count; ++level)
                        if (std::max(host.levels[level].width, host.levels[level].height) >= shown) finest = level;
                    for (unsigned level = finest; level < host.count; ++level) {
                        if (!onDemand(level)) continue;
                        const U32 base = descriptor.levels[level].tileBase;
                        const unsigned nx = (host.levels[level].width + tex::Tile - 1) / tex::Tile, ny = (host.levels[level].height + tex::Tile - 1) / tex::Tile;
                        auto& to = level == finest ? prefetchFine : prefetchCoarse;
                        for (unsigned i = 0; i < nx * ny; ++i) to.push_back(base + i);
                    }
                }
            if (pixels) scene_.keep.push_back(pixels);
            images.push_back({file, upload(&descriptor, sizeof(descriptor))});
        }
        fine_.tiles = U32(fine_.sources.size() - 1);
        fine_.requestCapacity = fine_.tiles + 1;
        // Each tile in a slot of its format's size: an 8-bit grey map's in a twelfth of a float one's, so the same budget holds
        // twelve times its tiles. The budget shared by the kinds as their tiles would take it. A scene without textures keeps one
        // unused slot, so the buffers below are never empty.
        if (fine_.classes.empty()) fine_.classes.push_back({size_t(tex::Tile) * tex::Tile * sizeof(surface::V3)});
        size_t need = 0;
        for (const auto& c : fine_.classes) need += size_t(std::max<U32>(c.tiles, 1)) * c.slotBytes;
        fineBudget_ = fineBudget(need);
        const double share = std::min(1.0, double(fineBudget_) / double(need));
        for (auto& c : fine_.classes) {
            c.slots = std::max<U32>(1, std::min<U32>(std::max<U32>(c.tiles, 1), U32(double(std::max<U32>(c.tiles, 1)) * share)));
            c.first = fine_.slots;
            c.blockSlots = U32(std::max<size_t>(1, (64ull << 20) / c.slotBytes));
            fine_.slots += c.slots;
            fine_.limitBytes += size_t(c.slots) * c.slotBytes;
        }
        // What is prefetched takes at most the cache's budget (and only free slots: prefetchTiles), the finest levels
        // first, as a close view reads them most (Grass: 254,000 finest tiles and six coarser).
        {
            size_t bytes = 0;
            for (auto* list : {&prefetchFine, &prefetchCoarse})
                for (U32 tile : *list) {
                    if (bytes + fine_.classes[fine_.sources[tile].kind].slotBytes > fine_.limitBytes) break;
                    bytes += fine_.classes[fine_.sources[tile].kind].slotBytes;
                    fine_.prefetch.push_back(tile);
                }
            if (!fine_.prefetch.empty())
                std::printf("XPU2: %zu texture tiles to be loaded ahead of the first frame, by the textures' needs (%.0f MB at most; %zu wanted)\n",
                            fine_.prefetch.size(), double(bytes) / (1 << 20), prefetchCoarse.size() + prefetchFine.size());
        }
        if (fine_.tiles)
            std::printf("XPU2: fine-detail texture cache up to %.0f MB of the %.0f MB its tiles would take, made as tiles are read (%s)\n",
                        double(fine_.limitBytes) / (1 << 20), double(need) / (1 << 20), fineBudgetWhy_.c_str());
        cpu::need(fine_.slots > 0, "Fine-detail cache budget");
        fine_.tileState = device((fine_.tiles + 1) * sizeof(U32));
        fine_.touched = device(fine_.tiles + 1);
        fine_.requests = device(fine_.requestBytes());
        fine_.flatPool = device(size_t(fine_.tiles + 1) * 16);
        memset32(fine_.tileState->pointer, 0, fine_.tiles + 1);
        gpu::Driver::check(driver.cuMemsetD8Async_p(fine_.touched->pointer, 0, fine_.tiles + 1, stream_));
        std::vector<U64L> entries(fine_.tiles + 1, 0);
        for (auto& [table, ids] : demandPages)
            for (size_t i = 0; i < ids.size(); ++i) entries[ids[i]] = table->pointer + i * sizeof(void*);
        fine_.pageEntry = upload(entries.data(), entries.size() * sizeof(U64L));
        fine_.slotTile.assign(fine_.slots, 0);
        fine_.tileSlot.assign(fine_.tiles + 1, NoSlot);
        fine_.lastUse.assign(fine_.tiles + 1, 0);

        std::vector<tex::Maps> maps;
        for (const auto& mesh : plan.meshes) {
            tex::Maps pair;
            auto fill = [&](tex::Binding& b, const auto& bindings) {
                auto it = bindings.find(mesh.material);
                if (it == bindings.end()) return;
                b = it->second.descriptor();
                for (auto& image : images)
                    if (image.first == it->second.file) {
                        b.image = reinterpret_cast<const tex::Image*>(image.second->pointer);
                        return;
                    }
                throw std::runtime_error("Unmapped texture residency");
            };
            fill(pair.diffuse, plan.diffuseMaps);
            fill(pair.emission, plan.emissionMaps);
            maps.push_back(pair);
        }
        scene_.maps = upload(maps.data(), maps.size() * sizeof(tex::Maps));
        // The maps' texture table, in the plan's order (shade_mapnodes.h).
        if (!plan.textures.empty()) {
            std::vector<const tex::Image*> table;
            for (auto& file : plan.textures) {
                const tex::Image* image = nullptr;
                for (auto& entry : images)
                    if (entry.first == file) image = reinterpret_cast<const tex::Image*>(entry.second->pointer);
                if (!image) throw std::runtime_error("Unmapped texture residency");
                table.push_back(image);
            }
            scene_.textures = upload(table.data(), table.size() * sizeof(table[0]));
        }
        for (auto& image : images) scene_.keep.push_back(image.second);
    }

    // Loads every requested tile from host RAM into a slot of its kind, evicting that kind's least recently used where its
    // slots are full, and queues the page-table updates ahead of the next launch on the same stream. A flat tile (all its
    // texels one value, tex::flatPage) takes no slot: its value goes to its place in the flat pool, for good.
    // XPU2_SESSION_PREFETCH_TEXTURES=1: tiles loaded ahead of the first frame by the kit's texture needs. Off by default:
    // measured 2026-11-14 it made the first picture later and the frame longer on both scenes tried (Grass: first picture
    // 12.2 -> 17.9 s, done 46.7 -> 59.6 s; six 8K planes: 1.3 -> 1.5 s), as a need names whole levels, unseen parts
    // included, and their decoding comes before the launches, where on demand it overlaps them and reads only what is seen.
    static bool prefetchOn() {
        static const bool on = [] {
            const char* v = std::getenv("XPU2_SESSION_PREFETCH_TEXTURES");
            return v && v[0] == '1';
        }();
        return on;
    }
    // Moves up to a part of the prefetch list into pending: tiles neither resident nor already asked for, each into a free
    // (or still to be made) slot of its kind, so that loading ahead never evicts a tile a frame has read.
    void prefetchTiles() {
        if (fine_.prefetchAt >= fine_.prefetch.size()) return;
        constexpr size_t Part = 16384;
        std::vector<size_t> room(fine_.classes.size(), 0);
        for (size_t k = 0; k < fine_.classes.size(); ++k) {
            const auto& c = fine_.classes[k];
            room[k] = c.freeSlots.size() + (c.slots - c.made);
        }
        std::vector<char> queued(fine_.tiles + 1, 0);
        for (U32 tile : fine_.pending) {
            queued[tile] = 1;
            auto& r = room[fine_.sources[tile].kind];
            if (r) --r;
        }
        size_t added = 0;
        while (fine_.prefetchAt < fine_.prefetch.size() && added < Part) {
            const U32 tile = fine_.prefetch[fine_.prefetchAt++];
            if (queued[tile] || fine_.tileSlot[tile] != NoSlot) continue;
            auto& r = room[fine_.sources[tile].kind];
            if (!r) continue;
            --r;
            queued[tile] = 1;
            fine_.pending.push_back(tile);
            ++added;
            ++fine_.prefetched;
        }
        if (fine_.prefetchAt >= fine_.prefetch.size()) std::vector<U32>().swap(fine_.prefetch), fine_.prefetchAt = 0;
    }
    // The most a commit sends up, in bytes of its staging: 1 GB (XPU2_SESSION_COMMIT_MB), and at most a quarter of the pinned
    // memory the budget has left. The tiles asked for past it wait for the next launch's commit, oldest first. Every tile
    // asked for went up at once: Sponza's 1.65 million after its fourth generation were decoded for two minutes with the
    // card idle, then asked for 10 GB of pinned staging, past the budget, and the frame went to MoonRay.
    size_t commitBytes() const {
        static const size_t most = [] {
            const char* v = std::getenv("XPU2_SESSION_COMMIT_MB");
            const long long mb = v ? std::atoll(v) : 0;
            return size_t(mb > 0 ? mb : 1024) << 20;
        }();
        const size_t left = driver.pinnedCap > driver.pinnedBytes ? driver.pinnedCap - driver.pinnedBytes : 0;
        return std::min(most, left / 4);
    }
    // A reading beside the frame (landHeld) that is over: its tiles at hand, and the plan it was for let go. Asked by every launch,
    // whichever frame's, and as a scene goes, so that no scene outlives its last picture for it.
    void collectRead() {
        if (!tilesRead_.valid() || tilesRead_.wait_for(std::chrono::seconds(0)) != std::future_status::ready) return;
        const double took = tilesRead_.get();  // under nothing: it failed
        tilesReadOf_.reset();
        if (fine_.away.empty()) return;  // taken back (commitTiles), or another scene's
        fine_.awayFailed = took < 0;
        if (took > 0.4) readPart_ = std::max<size_t>(readPart_ / 2, 64);
        else if (took >= 0 && took < 0.1 && fine_.away.size() >= readPart_) readPart_ = std::min<size_t>(readPart_ * 2, 65536);
        fine_.pending.insert(fine_.pending.begin(), fine_.away.begin(), fine_.away.end());
        fine_.away.clear();
    }
    // What is to be decoded for tiles the host has yet to hold: one tile of each region (host_texture.h's Pyramid::region: the
    // file's own tile, which the read decodes whole, keeping every tile of ours in it), so that no thread waits on another's
    // read; and the files taken in turn, as OpenImageIO reads one file's tiles one at a time.
    std::vector<Fine::Source> unread(const std::vector<U32>& tiles) const {
        std::set<std::pair<const void*, uint64_t>> seen;
        std::unordered_map<const void*, size_t> fileAt;
        std::vector<std::vector<Fine::Source>> byFile;
        for (U32 tile : tiles) {
            const auto& source = fine_.sources[tile];
            if (!source.mip || !source.mip->load || source.mip->pages[source.page]) continue;
            if (!seen.insert({source.mip->loader, texture::Pyramid::regionOf(source.mip->loader, source.page)}).second) continue;
            const auto at = fileAt.emplace(texture::Pyramid::of(source.mip->loader), byFile.size());
            if (at.second) byFile.emplace_back();
            byFile[at.first->second].push_back(source);
        }
        std::vector<Fine::Source> missing;
        for (size_t round = 0, left = 1; left; ++round) {
            left = 0;
            for (const auto& file : byFile)
                if (round < file.size()) missing.push_back(file[round]), ++left;
        }
        return missing;
    }
    // Decoded on several threads at once, at the caller's priority; back once they are.
    static void decode(const std::vector<Fine::Source>& missing, int node) {
        const unsigned threads = unsigned(std::min<size_t>(missing.size(), std::max(1u, std::thread::hardware_concurrency() / 2)));
        const int priority = GetThreadPriority(GetCurrentThread());
        std::atomic<size_t> next{0};
        // A tile that cannot be read is the frame's failure, said with its reason, once every thread has left: thrown past
        // threads still running, on this thread or theirs, it ended the process with nothing said ("terminate called").
        std::mutex failing;
        std::exception_ptr failed;
        auto work = [&] {
            try {
                for (size_t k; (k = next++) < missing.size();) missing[k].mip->load(missing[k].mip->loader, 0, missing[k].page);
            } catch (...) {
                std::lock_guard<std::mutex> lock(failing);
                if (!failed) failed = std::current_exception();
                next = missing.size();
            }
        };
        std::vector<std::thread> pool;
        try {
            for (unsigned k = 1; k < threads; ++k)
                pool.emplace_back([&] {
                    multi::OnNode near(node);
                    if (priority != THREAD_PRIORITY_ERROR_RETURN) SetThreadPriority(GetCurrentThread(), priority);
                    work();
                });
        } catch (const std::system_error&) {
            // No more threads to be had: those there are, and this one, do the work.
        }
        if (threads) work();
        for (auto& t : pool) t.join();
        if (failed) std::rethrow_exception(failed);
    }
    void commitTiles() {
        // A commit takes a launch parameter slot (its load's launch): one is always left for the next sample launch, or
        // the scheduler, having found the card ready, could find no slot when it queued its launch ("GPU launch
        // backpressure"; an ocean's tiles in a realtime preview, 2026-12-10). The tiles stay asked for until the next.
        collectRead();
        if (freeParamSlots() < 2) return;
        // Those being read beside the frame among them: whoever wants a tile another thread reads waits for that read (loadTile).
        fine_.pending.insert(fine_.pending.begin(), fine_.away.begin(), fine_.away.end());
        fine_.away.clear();
        prefetchTiles();
        sendTiles();
    }
    // The tiles pending decoded where the host has yet to, and sent up.
    void sendTiles() {
        if (fine_.pending.empty()) return;
        // A tile asked for that is resident meanwhile (loaded ahead while a launch already in flight asked for it) is not
        // loaded twice.
        fine_.pending.erase(std::remove_if(fine_.pending.begin(), fine_.pending.end(), [&](U32 tile) { return fine_.tileSlot[tile] != NoSlot; }),
                            fine_.pending.end());
        if (fine_.pending.empty()) return;
        size_t most = 16;
        for (const auto& c : fine_.classes) most = std::max(most, c.slotBytes);
        // This commit's tiles, the oldest asked for; the others stay asked for (the card asks for each once).
        std::vector<U32> later;
        if (const size_t batch = std::max<size_t>(1, commitBytes() / most); fine_.pending.size() > batch) {
            later.assign(fine_.pending.begin() + std::ptrdiff_t(batch), fine_.pending.end());
            fine_.pending.resize(batch);
        }
        std::vector<TileUpdate> updates;
        // Those not yet decoded on the host (a level read on demand) decoded first, at the feeder's priority (async_render.h): the
        // card waits for them.
        const auto began = std::chrono::steady_clock::now();
        const std::vector<Fine::Source> missing = unread(fine_.pending);
        decode(missing, options_.node);
        const auto decoded = std::chrono::steady_clock::now();
        // Each kind's least recently used resident tiles, not the ones asked for now, as many as its slots are short.
        std::vector<size_t> wanted(fine_.classes.size(), 0);
        for (U32 tile : fine_.pending) {
            const auto& source = fine_.sources[tile];
            const void* page = source.mip->pages[source.page];
            if (!tex::flatPage(page) && !tex::widePage(page)) ++wanted[source.kind];  // let go meanwhile: taken as needing a slot
        }
        for (size_t k = 0; k < fine_.classes.size(); ++k) {
            auto& c = fine_.classes[k];
            const size_t room = c.freeSlots.size() + (c.slots - c.made);  // free, or still to be made
            if (wanted[k] <= room) continue;
            std::vector<U32> resident;
            for (U32 s = c.first; s < c.first + c.made; ++s)
                if (fine_.slotTile[s]) resident.push_back(fine_.slotTile[s]);
            std::sort(resident.begin(), resident.end(), [&](U32 a, U32 b) { return fine_.lastUse[a] < fine_.lastUse[b]; });
            const size_t need = wanted[k] - room;
            for (size_t i = 0; i < resident.size() && i < need; ++i) {
                const U32 tile = resident[i], s = fine_.tileSlot[tile];
                fine_.tileSlot[tile] = NoSlot;
                fine_.slotTile[s] = 0;
                c.freeSlots.push_back(s);
                updates.push_back({tile, 0, 0});
                ++fine_.evicted;
            }
        }
        gpu::Allocating what("texture tiles on their way to the card");
        // Each tile's copy to the card, into its slot or (a flat tile's value) its place in the flat pool, staged in the order
        // of those places and sent a run of neighbouring places at a time. One copy a tile filled the driver's queue (43,690
        // a commit on Sponza), and the feeder waited behind the launches in flight to queue the rest.
        struct Copy {
            CUdeviceptr to;
            size_t bytes, size;  // its own bytes, and its place's
            const void* from;
            U64 within;  // the allocation it lands in: copies are joined only within one
        };
        std::vector<Copy> copies;
        copies.reserve(fine_.pending.size());
        size_t n = 0;
        std::vector<U32> deferred;
        std::vector<B> extra;  // wide tiles' staging, kept until their copies are done
        // A tile may be let go under memory pressure, or have been since it was decoded: none is, until it is staged below.
        std::optional<tex::spill::Guard> guard;
        guard.emplace();
        for (U32 tile : fine_.pending) {
            const auto& source = fine_.sources[tile];
            auto& c = fine_.classes[source.kind];
            const surface::V3* texels = source.mip->pages[source.page];
            while (!texels && source.mip->load) {
                source.mip->load(source.mip->loader, 0, source.page);
                texels = source.mip->pages[source.page];
            }
            cpu::need(texels != nullptr, "A fine-detail tile with no texels");
            CUdeviceptr to = 0;
            U32 s = FlatSlot;
            if (tex::flatPage(texels)) {
                to = fine_.flatPool->pointer + size_t(tile) * 16;
                copies.push_back({to, sizeof(surface::V3), 16, tex::flatValue(texels), ~0ull});
                ++fine_.flat;
            } else if (tex::widePage(texels)) {
                const U32 count = source.bytes / tex::texelBytes(source.mip->format);
                const size_t bytes = size_t(count) * tex::texelBytes(tex::wideFormat(source.mip->format));
                auto own = spare(bytes, true);
                std::memcpy(own->host(), tex::pageAddress(texels), bytes);
                fine_.wide.push_back(device(bytes));
                gpu::Driver::check(driver.cuMemcpyHtoDAsync_v2_p(fine_.wide.back()->pointer, own->host(), bytes, stream_));
                extra.push_back(own);
                fine_.tileSlot[tile] = FlatSlot;
                fine_.lastUse[tile] = launches_ + 1;
                updates.push_back({tile, 0, U64L(fine_.wide.back()->pointer) | 2ull});
                ++fine_.loaded;
                continue;
            } else {
                if (c.freeSlots.empty()) growKind(c);
                if (c.freeSlots.empty()) {  // more asked for than its kind's slots hold: next time
                    deferred.push_back(tile);
                    continue;
                }
                s = c.freeSlots.back();
                c.freeSlots.pop_back();
                to = slotAddress(c, s);
                copies.push_back({to, size_t(source.bytes), c.slotBytes, texels, (U64(source.kind) << 32) | ((s - c.first) / c.blockSlots)});
                fine_.slotTile[s] = tile;
            }
            fine_.tileSlot[tile] = s;
            fine_.lastUse[tile] = launches_ + 1;
            updates.push_back({tile, 0, U64L(to) | (s == FlatSlot ? 1ull : 0ull)});
            ++fine_.loaded;
            ++n;
        }
        std::sort(copies.begin(), copies.end(), [](const Copy& a, const Copy& b) { return a.to < b.to; });
        size_t staged = 0;
        for (const Copy& c : copies) staged += c.size;
        auto staging = spare(std::max<size_t>(staged, 16), true);
        char* const host = static_cast<char*>(staging->host());
        for (size_t i = 0, at = 0; i < copies.size();) {
            const size_t from = at;
            size_t j = i;
            do {
                std::memcpy(host + at, copies[j].from, copies[j].bytes);
                if (copies[j].size > copies[j].bytes) std::memset(host + at + copies[j].bytes, 0, copies[j].size - copies[j].bytes);
                at += copies[j].size;
                ++j;
            } while (j < copies.size() && copies[j].within == copies[i].within && copies[j].to == copies[j - 1].to + copies[j - 1].size);
            gpu::Driver::check(driver.cuMemcpyHtoDAsync_v2_p(copies[i].to, host + from, at - from, stream_));
            i = j;
        }
        guard.reset();
        // What kept the card waiting is said where it is long (XPU2_SESSION_TILE_LOG=1: always).
        {
            const auto seconds = [](auto from, auto to) { return std::chrono::duration<double>(to - from).count(); };
            const auto now = std::chrono::steady_clock::now();
            tileSeconds_ += seconds(began, now);
            if (tileLog() || seconds(began, now) > 0.25) {
                size_t bytes = 0;
                for (const Copy& c : copies) bytes += c.bytes;
                std::printf("MoonRay XPU2: texture tiles: %zu sent to the card (%.0f MB) in %.2f s, %.2f of them %zu parts of files read and decoded; %zu more asked for\n",
                            copies.size(), double(bytes) / 1048576.0, seconds(began, now), seconds(began, decoded), missing.size(), later.size() + deferred.size());
                std::fflush(stdout);
            }
        }
        fine_.pending = std::move(deferred);
        fine_.pending.insert(fine_.pending.end(), later.begin(), later.end());
        if (!updates.empty()) {
            const size_t listBytes = updates.size() * sizeof(TileUpdate);
            auto list = spare(listBytes, true);
            std::memcpy(list->host(), updates.data(), listBytes);
            auto deviceList = spare(listBytes, false);
            copyIn(deviceList, list->host(), listBytes);
            LaunchParams p = baseParams();
            p.mode = 1;
            p.updates = reinterpret_cast<const TileUpdate*>(deviceList->pointer);
            p.updateCount = U32(updates.size());
            auto& slot = takeParams(p);
            gpu::launched("texture tiles committed");
            ox(optixLaunch(program_->pipeline, stream_, slot.device->pointer, sizeof(LaunchParams), &program_->sbt,
                           p.updateCount, 1, 1));
            auto done = std::make_shared<gpu::Event>(driver);
            gpu::Driver::check(driver.cuEventRecord_p(done->value, stream_));
            slot.done = done;
            extra.insert(extra.end(), {staging, list, deviceList});
            retire_.push_back({done, std::move(extra)});
        }
        while (!retire_.empty() && retire_.front().first->ready()) {
            for (B& b : retire_.front().second) keepSpare(std::move(b));
            retire_.pop_front();
        }
    }
    // The commits' buffers (each one's staging, its list and the list's copy on the card), kept and used again. CUDA's
    // freeing of memory waits for every launch on the card, and each commit freed the last one's: the thread that feeds the
    // card, and looks for the kit's next command, stood still for as long as the launches out took (up to 0.4 s at a time on
    // the user's Hyundai: a camera moved there was taken that much late, 2026-12-23). The smallest kept that is large enough
    // and not many times too large; at most SpareBytes of each kind and 24 buffers, those over let go as before.
    static constexpr size_t SpareBytes = size_t(96) << 20;
    B spare(size_t bytes, bool host) {
        auto& held = spares_[host ? 1 : 0];
        size_t best = held.size();
        for (size_t k = 0; k < held.size(); ++k)
            if (held[k]->bytes >= bytes && (best == held.size() || held[k]->bytes < held[best]->bytes)) best = k;
        if (best < held.size() && held[best]->bytes <= std::max<size_t>(bytes * 8, size_t(4) << 20)) {
            B b = std::move(held[best]);
            held.erase(held.begin() + std::ptrdiff_t(best));
            return b;
        }
        size_t size = size_t(64) << 10;
        while (size < bytes) size *= 2;
        if (size > SpareBytes) size = bytes;  // too large to be kept: as much as it takes
        return host ? pinned(size) : device(size);
    }
    void keepSpare(B b) {
        if (!b) return;
        auto& held = spares_[b->pinned ? 1 : 0];
        size_t all = b->bytes;
        for (const B& h : held) all += h->bytes;
        if (all <= SpareBytes && held.size() < 24) held.push_back(std::move(b));
    }

    LaunchParams baseParams() const {
        LaunchParams p{};
        p.config = reinterpret_cast<const mixed::Config*>(scene_.config->pointer);
        p.materials = reinterpret_cast<const surface::Lambert*>(scene_.materials->pointer);
        p.lights = scene_.lights ? reinterpret_cast<const lights::Light*>(scene_.lights->pointer) : nullptr;
        p.meshLights = scene_.meshLights ? reinterpret_cast<const U32*>(scene_.meshLights->pointer) : nullptr;
        p.lightSetBits = scene_.lightSetBits ? reinterpret_cast<const U32*>(scene_.lightSetBits->pointer) : nullptr;
        p.lightSetWords = plan_->lightSetWords;
        p.lightTree = scene_.lightTree ? reinterpret_cast<const lights::TreeNode*>(scene_.lightTree->pointer) : nullptr;
        p.lightTreeRoots = scene_.lightTreeRoots ? reinterpret_cast<const int*>(scene_.lightTreeRoots->pointer) : nullptr;
        p.volumes = scene_.volumes ? reinterpret_cast<const volume::Shader*>(scene_.volumes->pointer) : nullptr;
        p.meshVolumes = scene_.meshVolumes ? reinterpret_cast<const int*>(scene_.meshVolumes->pointer) : nullptr;
        p.volumeGrids = scene_.volumeGrids ? reinterpret_cast<const volume::Grid*>(scene_.volumeGrids->pointer) : nullptr;
        p.volumeGridCount = scene_.volumeGrids ? scene_.volumeGridCount : 0u;
        p.rainbows = scene_.rainbows ? reinterpret_cast<const rainbow::View*>(scene_.rainbows->pointer) : nullptr;
        p.rainbowCount = scene_.rainbows ? scene_.rainbowCount : 0u;
        p.rainOverlays = scene_.rainOverlays ? reinterpret_cast<const void*>(scene_.rainOverlays->pointer) : nullptr;
        p.rainOverlayCount = scene_.rainOverlays ? scene_.rainOverlayCount : 0u;
        p.cutters = scene_.cutters ? reinterpret_cast<const sdfb::Cutter*>(scene_.cutters->pointer) : nullptr;
        p.cutterList = scene_.cutterList ? reinterpret_cast<const U32*>(scene_.cutterList->pointer) : nullptr;
        p.booleanRoles = scene_.booleanRoles ? reinterpret_cast<const sdfb::Role*>(scene_.booleanRoles->pointer) : nullptr;
        p.booleanRoleCount = scene_.booleanRoles ? scene_.booleanRoleCount : 0u;
        p.rounds = scene_.roundGrids ? roundedge::Tables{reinterpret_cast<const rnde::Grid*>(scene_.roundGrids->pointer),
                                                        reinterpret_cast<const int*>(scene_.roundMeshGrid->pointer),
                                                        reinterpret_cast<const rnde::Edge*>(scene_.roundEdges->pointer),
                                                        reinterpret_cast<const rnde::Corner*>(scene_.roundCorners->pointer),
                                                        reinterpret_cast<const unsigned*>(scene_.roundCells->pointer),
                                                        reinterpret_cast<const unsigned*>(scene_.roundList->pointer), scene_.roundMeshCount,
                                                        scene_.roundGridCount}
                                     : roundedge::Tables{nullptr, nullptr, nullptr, nullptr, nullptr, nullptr, 0u, 0u};
        p.emissiveRegions = scene_.emissiveRegions ? reinterpret_cast<const volume::Region*>(scene_.emissiveRegions->pointer) : nullptr;
        p.emissionPool = scene_.emissionPool ? reinterpret_cast<const float*>(scene_.emissionPool->pointer) : nullptr;
        p.emissiveRegionCount = scene_.emissiveRegions ? scene_.emissiveRegionCount : 0u;
        p.walkSequences = scene_.walkSequences ? reinterpret_cast<const float*>(scene_.walkSequences->pointer) : nullptr;
        p.filters = scene_.filters ? reinterpret_cast<const lights::Filter*>(scene_.filters->pointer) : nullptr;
        p.filterLists = scene_.filterLists ? reinterpret_cast<const lights::FilterList*>(scene_.filterLists->pointer) : nullptr;
        p.filterTables = scene_.filterTables ? reinterpret_cast<const U32*>(scene_.filterTables->pointer) : nullptr;
        p.meshFilterTable = scene_.meshFilterTable ? reinterpret_cast<const U32*>(scene_.meshFilterTable->pointer) : nullptr;
        p.meshFilterCount = scene_.meshFilterTable ? U32(plan_->meshFilterTable.size()) : 0u;
        p.meshMaterials = scene_.meshMaterials ? reinterpret_cast<const shade::MaterialRecord*>(scene_.meshMaterials->pointer) : nullptr;
        p.meshAttributes = scene_.meshAttributes ? reinterpret_cast<const shade::MeshAttributes*>(scene_.meshAttributes->pointer) : nullptr;
        p.meshMotion = scene_.meshMotion ? reinterpret_cast<const MeshMotion*>(scene_.meshMotion->pointer) : nullptr;
        p.lightMotion = scene_.lightMotion ? reinterpret_cast<const lights::LightMotion*>(scene_.lightMotion->pointer) : nullptr;
        p.lightMoved = scene_.lightMoved ? reinterpret_cast<const U32*>(scene_.lightMoved->pointer) : nullptr;
        p.movedLightSlots = scene_.lightMotion ? movedLightSlots_ : 0u;
        p.materialPool = scene_.materialPool ? reinterpret_cast<const float*>(scene_.materialPool->pointer) : nullptr;
        p.scratch = scene_.scratch ? reinterpret_cast<unsigned char*>(scene_.scratch->pointer) : nullptr;
        p.scratchStride = scratchStride(plan_->dwaSlots, plan_->glitter) + aovScratch_;
        p.aovOffset = scratchStride(plan_->dwaSlots, plan_->glitter);
        p.aovTables = reinterpret_cast<const aov::Tables*>(scene_.aovTables->pointer);
        p.geomLabels = scene_.geomLabels ? reinterpret_cast<const int*>(scene_.geomLabels->pointer) : nullptr;
        p.aovs = scene_.aovs ? reinterpret_cast<float*>(scene_.aovs->pointer) : nullptr;
        p.aovClosest = scene_.aovClosest ? reinterpret_cast<U64L*>(scene_.aovClosest->pointer) : nullptr;
        p.aovClosestChannels = aovClosestChannels_;
        p.heat = scene_.heat ? reinterpret_cast<double*>(scene_.heat->pointer) : nullptr;
        p.secondsPerTick = secondsPerTick_;
        p.movedLightsOffset = p.scratchStride + cryptoScratch_;
        p.scratchStride += cryptoScratch_ + movedLightsScratch_;
        p.registersOffset = p.scratchStride;
        p.mapRegisters = plan_->mapRegisters;
        p.scratchStride += registersScratch_;
        if (cryptoEvents_) {
            p.cryptoOffset = scratchStride(plan_->dwaSlots, plan_->glitter) + aovScratch_;
            p.cryptoEvents = cryptoEvents_;
            p.cryptoHeads = reinterpret_cast<U32*>(scene_.cryptoHeads->pointer);
            p.cryptoNodes = reinterpret_cast<U32*>(scene_.cryptoNodes->pointer);
            p.cryptoNodeCount = reinterpret_cast<U32*>(scene_.cryptoNodeCount->pointer);
            p.cryptoCategories = cryptoCategories_;
            p.cryptoMultiPresence = cryptoMultiPresence_;
            p.cryptoExtras = cryptoExtras_;
            p.cryptoNodeWords = cryptoNodeWords_;
            p.cryptoNodeCapacity = cryptoNodeCapacity_;
        }
        if (deep_) {
            p.deepHeads = reinterpret_cast<U32*>(scene_.deepHeads->pointer);
            p.deepNodes = reinterpret_cast<U32*>(scene_.deepNodes->pointer);
            p.deepNodeCount = reinterpret_cast<U32*>(scene_.deepNodeCount->pointer);
            p.deepNodeCapacity = deepNodeCapacity_;
            p.deepRes = deepRes_;
            p.deepCos = deepCos_;
            p.deepZ = deepZ_;
        }
        p.glitterOffset = plan_->glitter ? glitterOffset(plan_->dwaSlots) : 0;
        p.traversable = scene_.traversable;
        p.volumeTraversable = scene_.volumeTraversable;
        p.standInTraversable = scene_.standInTraversable;
        p.geometry = reinterpret_cast<const mixed::Geometry*>(scene_.geometry->pointer);
        p.maps = scene_.maps ? reinterpret_cast<const tex::Maps*>(scene_.maps->pointer) : nullptr;
        p.textures = scene_.textures ? reinterpret_cast<const tex::Image* const*>(scene_.textures->pointer) : nullptr;
        p.textureCount = scene_.textures ? U32(plan_->textures.size()) : 0;
        p.ring = reinterpret_cast<const Chunk*>(ring_->pointer);
        p.ringCapacity = options_.ringChunks;
        p.itemsPerChunk = itemsPerChunk_;
        p.maxTries = 8;
        p.parked = reinterpret_cast<Parked*>(parked_->pointer);
        p.parkedCapacity = parkedCapacity_;
        p.deferred = deferred_ ? reinterpret_cast<Parked*>(deferred_->pointer) : nullptr;
        p.deferredCapacity = deferredCapacity_ ? deferredCapacity_ : 1u;
        p.state = reinterpret_cast<DeviceState*>(state_->pointer);
        p.partial = partial_ ? 1u : 0u;
        p.profile = std::getenv("XPU2_PROFILE") ? 1u : 0u;
        p.refineCapacity = refineCapacity_;
        p.lowFlags = reinterpret_cast<U32*>(lowFlags_->pointer);
        p.provSums = reinterpret_cast<double*>(scene_.provSums->pointer);
        p.provCounts = reinterpret_cast<U32*>(scene_.provCounts->pointer);
        p.refines = reinterpret_cast<Refine*>(refines_->pointer);
        p.sums = reinterpret_cast<double*>(scene_.sums->pointer);
        p.counts = reinterpret_cast<U32*>(scene_.counts->pointer);
        p.adaptive = adaptive_ ? 1u : 0u;
        p.pixels = plan_->width * plan_->height;
        p.odd = reinterpret_cast<double*>(scene_.odd->pointer);
        p.errors = scene_.errors ? reinterpret_cast<float*>(scene_.errors->pointer) : nullptr;
        for (U32 s = 0; s < PassSlots; ++s) {
            p.passMask[s] = reinterpret_cast<const U64L*>(scene_.passMask[s]->pointer);
            p.passBase[s] = reinterpret_cast<const U32*>(scene_.passBase[s]->pointer);
        }
        if (fine_.tiles) {
            p.tileState = reinterpret_cast<U32*>(fine_.tileState->pointer);
            p.requests = reinterpret_cast<U32*>(fine_.requests->pointer);
            p.requestCapacity = fine_.requestCapacity;
            p.touched = reinterpret_cast<unsigned char*>(fine_.touched->pointer);
            p.pageEntry = reinterpret_cast<const U64L*>(fine_.pageEntry->pointer);
            p.slab = nullptr;  // slots are in blocks; each update carries its address
        }
        return p;
    }
    // The launch parameter slots free now (their last launch done).
    unsigned freeParamSlots() const {
        unsigned free = 0;
        for (auto& p : params_)
            if (!p.done || p.done->ready()) ++free;
        return free;
    }
    bool paramsFree() const {
        for (auto& p : params_)
            if (!p.done || p.done->ready()) return true;
        return false;
    }
    // Every slot busy (an HD frame's many small launches, after the frame's tiles took theirs: the user's animation left
    // XPU2 so on frame 31): waits for the earliest to finish rather than giving up, as each launch ends by itself; only a
    // card that has not finished one in 30 s is given up on.
    ParamSlot& takeParams(const LaunchParams& p) {
        const auto start = std::chrono::steady_clock::now();
        for (;;) {
            for (auto& slot : params_)
                if (!slot.done || slot.done->ready()) {
                    std::memcpy(slot.host->host(), &p, sizeof(p));
                    copyIn(slot.device, slot.host->host(), sizeof(p));
                    slot.done.reset();
                    return slot;
                }
            if (std::chrono::steady_clock::now() - start > std::chrono::seconds(30))
                throw std::runtime_error("No free launch parameter slot");
            std::this_thread::sleep_for(std::chrono::microseconds(200));
        }
    }
    // The parked queue for this frame. Only a texture's missing tile parks a sample, so a scene without textures holds no
    // real queue; with them, each of the frame's samples may wait on the queue and run again, twice over at most, up to
    // 2^26 (1 GB of the card). With partial shading a missing tile is read a level up, always on the card, so nothing parks
    // but where a texture has no level up (one of a single pixel): such a frame keeps the small queue too, and the card its
    // gigabyte. The pass chain, which parks, sizes it as before. A realtime frame has room for what a launch that leaves off sets aside
    // (leaveOff): a sample a thread, and as many again while those are being run.
    void sizeParked(bool partial) {
        mayPark_ = fine_.tiles > 0 && (!partial || singleLevel_);
        const U64 tiles = U64((plan_->width + 7) / 8) * ((plan_->height + 7) / 8);
        const U32 wanted = mayPark_ ? U32(std::min<U64>(2 * tiles * TilePixels * plan_->spp + 1024, 1ull << 26)) : plan_->realtime ? 2u * options_.launchThreads + 1024u : 1024u;
        if (parked_ && parkedCapacity_ >= wanted) return;
        parked_.reset();
        parkedCapacity_ = wanted;
        gpu::Allocating what("samples waiting on texture tiles (parked queue)");
        parked_ = device(size_t(parkedCapacity_) * sizeof(Parked));
    }
    // The highest the parked queue can have reached: the last readback plus
    // everything the launches still in flight could park.
    U64 parkedBound() const {
        U64 bound = parkedTail_;
        for (auto& f : inFlight_) bound += f.mayPark;
        return bound;
    }
    U64 oldestChunk() const {
        const U64 oldest = inFlight_.empty() ? published_ : inFlight_.front().firstChunk;
        return rests_.empty() ? oldest : std::min(oldest, rests_.front().begin / itemsPerChunk_);
    }
    // The most provisional samples the launches in flight may still make (the host reads the ring after each).
    U64 refineBound() const {
        U64 bound = 0;
        for (auto& f : inFlight_) bound += f.mayRefine;
        return bound;
    }

    void cleanup() noexcept {
        try {
            if (driver.context) driver.drain();
        } catch (...) {
        }
        inFlight_.clear();
        retire_.clear();
        for (auto& held : spares_) held.clear();
        uploads_.clear();
        for (int k = 0; k < 2; ++k) uploadStaging_[k].reset(), uploadLanded_[k].reset(), uploadPending_[k] = false;
        scene_ = {};
        tops_.clear();
        lightKeep_.clear();
        placedKeep_.clear();
        fine_ = {};
        for (auto& p : params_) p = {};
        for (auto& r : readbacks_) r = {};
        for (auto& s : staging_) s.reset();
        ring_.reset();
        state_.reset();
        parked_.reset();
        lowFlags_.reset();
        refines_.reset();
        for (auto& r : refineIn_) r.reset();
        if (stream_) driver.cuStreamDestroy_v2_p(stream_);
        stream_ = nullptr;
        ceiling::gone(driverBytes_);
        driverBytes_ = stacksHeld_ = stacksProven_ = 0;
        cutDone_.reset();
        cutPast_.reset();
        if (cutStream_) driver.cuStreamDestroy_v2_p(cutStream_);
        cutStream_ = nullptr;
        for (auto& p : besideParams_) p = {};
        if (besideStream_) driver.cuStreamDestroy_v2_p(besideStream_);
        besideStream_ = nullptr;
        if (chain_.module) driver.cuModuleUnload_p(chain_.module);
        chain_ = {};
        rheaLight_.stop = true;
        if (rheaLight_.compiling.joinable()) rheaLight_.compiling.join();
        if (rheaLight_.landing) driver.cuStreamDestroy_v2_p(rheaLight_.landing);
        if (rheaLight_.pipeline) optixPipelineDestroy(rheaLight_.pipeline);
        if (rheaLight_.raygen) optixProgramGroupDestroy(rheaLight_.raygen);
        if (rheaLight_.ahead) optixProgramGroupDestroy(rheaLight_.ahead);
        if (rheaLight_.module) optixModuleDestroy(rheaLight_.module);
        rheaLight_.pipeline = nullptr, rheaLight_.raygen = nullptr, rheaLight_.ahead = nullptr, rheaLight_.module = nullptr;
        for (B* b : {&rheaLight_.record, &rheaLight_.asksHost, &rheaLight_.asks, &rheaLight_.litHost, &rheaLight_.lit, &rheaLight_.launch, &rheaLight_.camera,
                     &rheaLight_.facings, &rheaLight_.sky, &rheaLight_.angles, &rheaLight_.angled, &rheaLight_.plain, &rheaLight_.guess, &rheaLight_.soft, &rheaLight_.counts, &rheaLight_.countsHost,
                     &rheaLight_.told, &rheaLight_.before, &rheaLight_.own, &rheaLight_.stood, &rheaLight_.stoodGrads, &rheaLight_.gone, &rheaLight_.goneTold})
            b->reset();
        rheaLight_.read = {}, rheaLight_.done.reset(), rheaLight_.landed.reset();
        rheaMatter_ = {};
        step_.reset();
        for (auto& p : lens_) p.destroy();
        if (lensModule_) optixModuleDestroy(lensModule_);
        lensModule_ = nullptr;
        mapped_.destroy();
        for (auto& p : programs_) p.destroy();
        if (optix_) optixDeviceContextDestroy(optix_);
        optix_ = nullptr;
    }

    // Rhea's light alone on the card (rheaLight, above).
    struct RheaLight {
        enum State : int { Unasked = 0, Compiling = 1, Compiled = 2, Ready = 3, None = 4 };
        OptixModule module = nullptr;
        OptixProgramGroup raygen = nullptr, ahead = nullptr;  // its own, and the one of rays alone ahead of it
        OptixPipeline pipeline = nullptr;
        B record;
        OptixShaderBindingTable sbt{}, aheadSbt{};
        unsigned stack = 0;
        std::atomic<int> state{Unasked};
        std::atomic<bool> stop{false};
        std::thread compiling;
        std::string failure;
        double seconds = 0, linkSeconds = 0;
        // A launch's buffers each way, the view's tables on the card and which making each is of; what a launch counts.
        B asksHost, asks, litHost, lit, launch, camera, facings, sky, plain, guess, soft, angles, angled, counts, countsHost, told, before, once, own;
        bool keeps = false;  // before: the table until something moved
        // once: the table of a view drawn before anything of it moved (Settings::once), of which making, counted from one; and whether it lies there.
        U64 onceMade = 0;
        bool onceThere = false;
        // The light that stands while lamps change (rheaStands): its cells, those lamps as they were, what is told of them.
        B stood, stoodGrads, gone, goneTold;
        U64 facingsMade = 0, skyMade = 0, guessMade = 0, plainMade = 0, softMade = 0, anglesMade = 0, toldMade = 0, stoodMade = 0, goneMade = 0;
        Readback read;
        std::shared_ptr<gpu::Event> done, landed;
        // Its answers fetched while it runs (Fetching): which point each is of, how many of each block are there, the stream they come by, and its
        // last fetch.
        B which, whichHost, blocks, blocksHost;
        std::vector<U32> blocksWere;
        CUstream landing = nullptr;
        std::shared_ptr<gpu::Event> landingDone;
        size_t tiles = 0;  // texture tiles its launches asked for
        // Each launch's time on the card, and the host's before and after it (rheaLightTimes, which begins them anew).
        std::shared_ptr<TimingEvent> begun, between, ended;
        std::string times;
    };
    // The materials Rhea's light is given in place of the scene's own (rheaMaterials): as sent, and on the card.
    struct RheaMatter {
        std::vector<shade::MaterialRecord> records;
        std::vector<surface::Lambert> plain;
        std::vector<float> pool;
        B recordsOn, plainOn, poolOn;
        bool on = false, fresh = false;
    };
    RheaMatter rheaMatter_;
    friend class StepCard;
    std::shared_ptr<void> step_;  // a view drawn here whole (StepCard::of)
    B stirred_;  // stir
    std::shared_ptr<gpu::Event> stirDone_;
    bool stirless_ = false;
    GpuOptions options_;
    OptixDeviceContext optix_ = nullptr;
    Program programs_[2];  // uniform, adaptive
    Program mapped_;       // programs_[0] with the mapped volume module (made by begin where a scene needs it)
    Program lens_[2];      // programs_[0] and mapped_ with the lens module's camera (programFor)
    OptixModule lensModule_ = nullptr;
    bool volumeMaps_ = false;  // the scene has volumes whose maps the card runs
    Program* program_ = &programs_[0];
    bool single_ = false;  // one program for every frame
    Chain chain_;
    DeviceState chainState_{};
    double chainStages_[4] = {};
    std::vector<double> chainRenders_;
    U64 chainsLaunched_ = 0, chainsCollected_ = 0;
    CUstream stream_ = nullptr;
    // cutShort's stream, the value it writes past a launch's items (pinned) and its writes' end.
    CUstream cutStream_ = nullptr;
    B cutPast_;
    std::shared_ptr<TimingEvent> cutDone_;
    B ring_, state_, parked_;
    // The deferred samples' ring (pinned), the host's place in it, and those read but not yet taken.
    B deferred_;
    U32 deferredCapacity_ = 0;
    U64 deferredHead_ = 0;
    std::vector<Parked> deferredOut_;
    // Partial shading: on this frame; each launch thread's mark; the provisional samples' ring (pinned), the host's
    // place in it and those read but not yet taken; each launch slot's provisional samples to render again.
    bool partial_ = false;
    // Tiles being read beside the frame (landHeld): the plan their levels belong to, kept while they are, and the reading.
    bool tilesAsTheyCome_ = false, tilesSoon_ = false;
    double tileSeconds_ = 0;
    cpu::PlanView tilesReadOf_;
    std::future<double> tilesRead_;  // the seconds it took
    size_t readPart_ = 2048, leftToRead_ = 0;  // the tiles of one reading at most; those that wait for the next, as last looked at
    bool exceptionLogged_ = false;  // the diagnostic's first exception logged
    U64L profile_[ProfileStages] = {};
    B lowFlags_, refines_;
    // Rhea's first hits (firstHits): the rays and hits each way, and the copy's end.
    B firstRaysHost_, firstRaysDevice_, firstHitsHost_, firstHitsDevice_;
    std::shared_ptr<gpu::Event> firstHitsDone_;
    size_t firstPending_ = 0;  // the rays of a firstHitsBegin not yet ended
    // Rhea's store on the card (rheaStoreSync, rheaStoreView) and its lookups each way (firstHits' looks).
    B rheaStoreDevice_, rheaExtrasDevice_, rheaGradsDevice_, rheaViewDevice_, firstLooksHost_, firstLooksDevice_;
    std::vector<B> rheaOutgrown_;  // the store's buffers it outgrew, let go as the next frame begins (rheaStoreSync)
    // The rooms the store goes through (rheaStoreSync), and what a room holds: from where, to where, how much and its place there.
    static constexpr size_t StoreRoom = size_t(16) << 20;
    struct StoreRoomOf {
        B host;
        std::shared_ptr<gpu::Event> gone;
    };
    std::array<StoreRoomOf, 3> storeRooms_;
    size_t storeNext_ = 0;
    struct StoreCopy {
        CUdeviceptr to;
        const char* host;
        size_t bytes, at;
    };
    RheaLight rheaLight_;          // the light alone's program (rheaLight)
    size_t rheaStoreSlots_ = 0;
    bool rheaStoreExtras_ = false, rheaStoreGrads_ = false;
    bool storePartly_ = false;  // begun anew and not all there yet (rheaStoreThere)
    // Rhea's smoothing on the card (rheaSmooth): the nodes, the light each way, each pass's settings.
    B smoothNodes_, smoothA_, smoothB_, smoothHost_;
    std::vector<B> smoothSettings_;
    rheastore::SmoothParams smoothSettingsHost_[8];
    std::vector<std::shared_ptr<gpu::Event>> smoothEvents_;
    // Rhea Draft's lines on the card (rheaLines).
    B lineCamera_, lineSettings_, lineOut_, lineHost_;
    surface::Camera lineCameraHost_{};
    rheastore::LineSettings lineSettingsHost_{};
    std::shared_ptr<gpu::Event> lineDone_;
    rheastore::View rheaViewHost_{};
    bool rheaViewReady_ = false, firstLooking_ = false;
    U32 refineCapacity_ = 1u << 22;
    U64 refineHead_ = 0;
    std::vector<Refine> refinesOut_;
    std::array<B, Slots> refineIn_;
    std::array<ParamSlot, 8> params_;
    // Rhea's own (Beside): its stream and parameter slots, and whether they were asked for.
    CUstream besideStream_ = nullptr;
    std::array<ParamSlot, 8> besideParams_;
    bool besideTried_ = false;
    std::array<Readback, 4> readbacks_;
    std::array<B, 4> staging_;
    std::vector<B> uploads_;
    // uploadLarge's two reused pinned buffers, each with the event its last piece's copy records, and the next to fill.
    B uploadStaging_[2];
    std::shared_ptr<gpu::Event> uploadLanded_[2];
    bool uploadPending_[2] = {false, false};
    int uploadNext_ = 0;
    std::deque<std::pair<std::shared_ptr<gpu::Event>, std::vector<B>>> retire_;
    std::vector<B> spares_[2];  // the commits' buffers kept to be used again (spare): the card's, and pinned
    std::deque<Flight> inFlight_;
    cpu::PlanView plan_;
    Scene scene_;
    Fine fine_;
    U32 itemsPerChunk_ = 0, parkedCapacity_ = 0;
    bool mayPark_ = false;  // the frame may park samples (sizeParked)
    bool cut_ = false;  // its launches were cut short: what they set aside is nobody's (cutShort)
    std::deque<Rest> rests_;  // what launches that left off had not begun (leaveOff)
    bool aside_ = false;      // the parked samples are what such a one set aside
    bool singleLevel_ = false;  // a texture of one level, which partial shading cannot read a level up
    bool adaptive_ = false;  // the card keeps the odd-index samples' sums and counts its passes (begin)
    // The AOV film's channels and closest depths a pixel, a sample's scratch for them, and the clock's seconds a tick.
    U32 aovChannels_ = 0, aovClosest_ = 0, aovClosestChannels_ = 0;
    std::vector<aov::Entry> aovEntries_;  // the tables' entries, for reading the closest filter's words
    mutable bool closestLanded_ = true;   // the downloaded words read into the AOV film and its depths
    size_t aovScratch_ = 0;
    U32 cardThreads_ = 0;  // the launch width by the card (constructor); prepare's is at most this
    const Program* climbed_ = nullptr;  // the program whose first launches went one at a time (firstLaunches)
    // The stacks held and proven, in bytes a thread (holdStacks, proveStacks), and what the driver took for them.
    size_t stacksHeld_ = 0, stacksProven_ = 0, driverBytes_ = 0;
    size_t registersScratch_ = 0;  // a sample's map registers (X2_MAP_REGISTERS)
    // Cryptomatte: events a thread and their scratch, categories, multi presence, extras, node size and pool.
    bool deep_ = false;
    U32 deepNodeCapacity_ = 0, deepRes_ = 8;
    float deepCos_ = 0.7071f, deepZ_ = 2.0f;
    U32 cryptoEvents_ = 0, cryptoCategories_ = 1, cryptoMultiPresence_ = 0, cryptoExtras_ = 0, cryptoNodeWords_ = 5, cryptoNodeCapacity_ = 0;
    size_t cryptoScratch_ = 0;
    double secondsPerTick_ = 0.0;
    std::vector<U32> passDone_;
    // The multi-device extension (follow).
    std::vector<std::shared_ptr<GpuLane>> followers_;  // shared: a denoiser on one keeps it (xpu2_session.cc)
    mutable std::vector<U32> passSum_;
    std::vector<float> pooled_;
    gpu::B errorSums_, errorOdd_, errorCounts_;  // the film read back with the errors, to pool them (poolErrors)
    bool countsWithErrors_ = false, filmRead_ = false, filmAdded_ = false, previewAdded_ = false, errorsPooled_ = false;
    bool previewHalves_ = false;  // the preview asked for last brings the odd-index samples' sums
    U64 published_ = 0, launches_ = 0;
    U64 parkedTail_ = 0, parkedIssued_ = 0;
    Completion completed_;
};

}  // namespace xpu2::interactive::async
