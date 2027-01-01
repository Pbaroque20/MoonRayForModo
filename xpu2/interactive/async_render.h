// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The asynchronous renderer's coordinator (spec §4, §8, §15 throughput mode).
//
// The CPU lane's workers claim their own chunks from the grid. This thread is
// the GPU lane's feeder and broker: it keeps two launches queued, sizes each
// from the GPU's measured rate (the donation forecast, CA-08), claims the GPU's
// own cells first and then the CPU's hottest (stealing), and near the end
// splits what is left so both devices finish together (the lookahead). It
// never waits on the GPU; it polls. At quiescence (CA-16) the two films merge
// and every pixel's sample count is audited (ACC-07).
#pragma once
#include "async_adaptive.h"
#include "async_cpu.h"
#include "async_gpu.h"
#include "device_suit.h"
#include <atomic>
#include <cstring>
#include <functional>
#include <limits>
#include <map>
#include <numeric>
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <timeapi.h>

namespace xpu2::interactive::async {

// Realtime's first sample in two passes, a pixel in each 2x2 of every tile and then the other three, so that a quarter of
// the samples showed the whole picture (filled between, then denoised at half size and enlarged by OptiX). Off since
// 2026-10-30 (asked): the filled picture flashed as scanlines before it settled, for little gain. A realtime frame starts coarse
// as RenderOptions::coarseFirst has it since. XPU2_SESSION_RT_SPARSE=1 brings this one back (with XPU2_SESSION_STEP_COARSE=0).
inline bool sparseStart(const cpu::Plan& p) {
    static const bool on = [] { const char* v = std::getenv("XPU2_SESSION_RT_SPARSE"); return v && v[0] == '1'; }();
    return on && p.realtime;
}

// The first sample in several passes over the whole view (RenderOptions::coarseFirst; the last two are sparseStart's): which of a
// tile's 64 pixels a pass holds. Of three: a pixel in each 4x4, then the others of one in each 2x2, then the rest.
constexpr std::uint64_t firstLevel(U32 levels, U32 pass) {
    constexpr std::uint64_t quarter = 0x0055005500550055ull, sixteenth = 0x0000001100000011ull;  // rows and columns 0, 2, 4, 6; 0, 4
    const U32 level = pass + 3 - levels;
    return level == 0 ? sixteenth : level == 1 ? quarter & ~(levels == 3 ? sixteenth : 0ull) : ~quarter;
}
static_assert((firstLevel(3, 0) ^ firstLevel(3, 1)) == (firstLevel(3, 0) | firstLevel(3, 1)) && (firstLevel(3, 0) | firstLevel(3, 1)) == ~firstLevel(3, 2) &&
                  firstLevel(2, 0) == ~firstLevel(2, 1),
              "each of a tile's pixels once");

struct ResumeState;  // below
struct PictureRoom;  // below

struct RenderOptions {
    // A frame taken up from a resumable checkpoint's state (null: from its start).
    std::shared_ptr<const ResumeState> resumeFrom;
    unsigned threads = 12;  // CPU lane workers
    int mode = 2;           // 0 CPU only, 1 GPU only, 2 both
    GridOptions grid{};
    double windowMs = 10;   // target duration of one GPU launch (throughput mode, THR-03)
    U32 firstChunks = 2048; // the first launches, before the GPU's rate is known
    // With both devices, one of the threads is the GPU feeder's own core (spec §4
    // reserves cores for the coordinator and feeder): it polls without sleeping.
    bool reserveFeederCore = true;
    unsigned treeThreads = ~0u;  // adaptive frames: pool threads besides the feeder for the error trees (~0u: one per region)
    // Adaptive frames with a GPU: make every pass on the device (the pass chain),
    // or, false, on the host between the GPU's passes.
    bool deviceChain = true;
    // Adaptive frames: cellular generations decide which tiles sample each pass (adaptive::Cellular; the passes are
    // made on the host), or, false, MoonRay's error trees.
    bool cellular = false;
    // Frames by sampling generations (cellular, uniform or adaptive) with a GPU: the CPU lane takes chunks too, by the
    // grid's rights of passage, and its samples join the GPU's errors (Adaptive::judged); false, the GPU takes them all.
    bool generationsCpu = true;
    // A camera move's frame under Rhea's completion fade (rhea/DESIGN.md 29): the seed (the uniform stage of an adaptive
    // frame) rendered region by region rather than pass by pass over the picture - regionalBatch[tile] (8-pixel tiles, the
    // image's tile order; empty: off) the region each tile is in, regions 0 .. regionalCount - 1 in order, each with the
    // seed's samples in one pass, at most two out at once; the adaptive passes after them as ever. A region is finished
    // once Renderer::retiredPasses() passes its index.
    std::vector<std::uint16_t> regionalBatch;
    U32 regionalCount = 0;
    // The seed in so many passes over the whole view (rhea/DESIGN.md 53): every region gets a share of its samples in turn,
    // then the next share; the leading passes' number p is region p % regionalCount's share p / regionalCount
    // (Renderer::seedShares). Fewer where the seed has fewer samples, or the pass tables no room. 1: the whole seed at once.
    U32 regionalRounds = 1;
    // Those passes in full launches (GpuLane::fullLaunch), one out at a time: each takes every sample that waits, and the
    // next pass goes out only once less than a launch waits, so a launch completes whole passes, in their order; the
    // film's copy for the picture of what it completed goes to the card before the next. A launch lasts as long as its
    // slowest path however little it holds: the user's Cobra, 200 launches of 16K samples 17 s, 41 of 80K 7 (2026-12-23).
    // For frames whose stop cuts them short (cutOnAbandon). Not with several graphics cards.
    bool fullLaunches = false;
    // Realtime's pictures with their outputs (Watch::previewResult) made on a thread of their own, the watch told on it, once
    // the film's copy has landed: the feeder goes on launching. On its own thread it made them one after another, half a
    // second each on the user's Cobra, and the card, which had 1.5 s of work, took 12 (2026-12-23). A picture is made once
    // a pass more is whole; past the seed, where passes are long, four times a second too.
    bool picturesAside = false;
    // Pictures of whole passes alone (Rhea's completion fade, rhea/DESIGN.md 29): an adaptive frame's pictures are taken
    // only once every pass sent out has completed (the seed's regions, then each adaptive pass), the next pass held back
    // until that picture is taken, so that none shows a pass part way (its cells, the devices' squares). The watch is
    // told which passes each holds (Renderer::picturedPasses). No pictures between them.
    bool passPictures = false;
    // An adaptive frame's first sample in three passes over the whole view (firstLevel), its first picture that of the first of
    // them: the view whole, a pixel in sixteen of it, filled between. For the realtime frames XPU2 draws itself, first of all the
    // steps of a drag, which the next step soon stops: their pictures were those of the first launches, a few tiles of the view
    // stretched over the rest of it in squares of up to 128 pixels, or black where none was in yet (2026-12-27).
    bool coarseFirst = false;
    // The pictures' memory, kept by the caller (null: the frame's own). One frame's at a time.
    PictureRoom* room = nullptr;
    // A stop (the watch's) returns at once, the GPU's launches out left to finish behind it: the caller wants nothing of a
    // stopped frame (Rhea: the next camera move's picture comes from the CPU's scene, ahead of the GPU) and drains the lane
    // before the GPU takes anything new (GpuLane::inFlight, poll). On the user's car the launches out took 0.25 to 1.3 s.
    bool abandonOnCancel = false;
    // With it: those launches cut short too (GpuLane::cutShort), so that the card is soon the next command's; the samples
    // they finish are whole, and still in the film for whoever takes it from the card.
    bool cutOnAbandon = false;
    // A stop cuts the GPU's launches out short (GpuLane::cutShort): their remaining samples are not rendered, and the stop
    // waits for the samples in hand alone. For a frame whose film nobody takes once it is cancelled (the session's coarse
    // first pass, its pictures already shown; a step of a drag, once the next one waits).
    bool cutShortOnCancel = false;
    // The same for a frame at rest, which keeps two launches out as ever: the one behind the running one begins with a sample a
    // thread in hand, and those end at the next surface they come to (async_material.cu, cutShort).
    bool cutOnCancel = false;
    // A preview session's watch over the frame (none: the frame runs to its end).
    struct Watch* watch = nullptr;
    // Partial shading: a GPU sample whose fine-detail tile is not resident finishes from the texture's next level up
    // and stays provisional (shown in the pictures, kept out of the film) until it is rendered again in full, by the
    // CPU lane or by the GPU once the tile has landed; false parks it until the tile lands, as before. Never in the
    // pass chain, which runs on the device alone.
    bool partial = true;
    // A drain (a preview stopped by hand) first covers the picture: the first pass still out in each cell is rendered,
    // by either device (Grid::cover), so that no cell the frame had not come to is left without a sample; false ends with
    // what is in hand (a staged frame's later stages, whose film covers the picture already).
    bool coverOnDrain = true;
    // Important parts first: the pictures so far score the cells, the important ones stay their owner's and may run a
    // range ahead, the rest are anyone's (async_grid.h).
    bool important = true;
    // The GPU's cellular workers: shares of each launch, each in a cell of its own, moving by the cellular rules.
    unsigned gpuWorkers = 32;
    // A share of the frame (Rhizome, RHIZOME.md: a node's chunk): the pixels of region (min x, min y, max x, max y, half open,
    // within the sub viewport) and the sample indices [sampleFirst, sampleFirst + sampleCount) of the frame's spp,
    // uniform whatever the scene's sampling (sampleCount 0: the whole frame, as the scene asks). The samples are those
    // the whole frame gives each pixel, so the shares of a frame add up to it.
    bool share = false;
    int region[4] = {0, 0, 0, 0};
    U32 sampleFirst = 0, sampleCount = 0;
    // Parts of the picture alone (realtime's frames by sampling generations): each 8-pixel tile's pixels that are rendered, a bit each, in the
    // image's tile order; empty: all. The rest of the film is as it was.
    std::vector<std::uint64_t> only;
    // The frame goes on from the film that the last one of this renderer left, done or stopped (keepsFilm): each pixel from the samples it has. It has
    // no seed: its tiles are judged by what there is from its first pass on. Where no such film stands it begins anew (RenderResult::wentOn).
    bool goesOn = false, keepsFilm = false;
    // The samples it may take, which alone end it but for the noise target (0: as the plan has it), and whether those it goes on from are among them:
    // it has a seed then, by which every pixel comes to as many as a frame begun anew gives it, a sample at a time where it has fewer. And a frame that
    // ends with the first pass to bring every pixel to so many (0: none does).
    double samplesMost = 0;
    bool withThoseBefore = false;
    U32 endsAt = 0;
    // The plan's noise target divided by so much: a part of the picture that is looked at closely is refined further than the whole.
    float finer = 1;
};

// What a preview session asks of a frame, on the feeder's thread: whether to stop it (its samples are dropped,
// the frame is cancelled) or drain it (the work in hand finishes and the frame ends with what it has, every
// pixel the mean of the samples it got), and a picture of it now and then.
struct Watch {
    std::function<bool()> stop, drain;
    // Whether to hold: nothing new begun, neither work nor pictures, until it says no more (the kit reads an edit, which
    // makes this frame out of date, and Modo's thread needs the processor for it).
    std::function<bool()> hold;
    double previewSeconds = 0.1;
    // The picture so far (RGB, the film's pixel order) and the share of the frame's samples in it.
    std::function<void(const std::vector<float>& rgb, U32 width, U32 height, double fraction)> preview;
    // An output to show instead of the beauty (null: the beauty), asked at each picture; its picture comes as the
    // frame so far, its AOVs resolved as the frame's end resolves them.
    std::function<bool()> previewAov;
    std::function<void(const struct RenderResult& sofar, double fraction)> previewResult;
    // Under RenderOptions::picturesAside: called on the pictures' thread every tickSeconds between two pictures (fades), and
    // on the feeder's own thread once a turn of its loop (what needs the graphics card's context).
    std::function<void()> tick, turn;
    double tickSeconds = 0.03;
    // Checkpoints (Safe Denoising): the frame so far, as its end would make it (Cryptomatte too), every
    // checkpointSeconds (0 or no checkpoint: none).
    double checkpointSeconds = 0;
    std::function<void(struct RenderResult&& sofar)> checkpoint;
    // Resumable checkpoints (a frame by sampling generations): every resumableSeconds, at the next boundary between
    // generations, its state (ResumeState) and the frame so far as its end would make it. In place of checkpoint.
    double resumableSeconds = 0;
    std::function<void(std::shared_ptr<ResumeState>, struct RenderResult&& sofar)> resumable;
    // Each sampling generation as it goes out (the MoonRay Terminal): its number, its samples, the tiles still
    // sampling and all the image's tiles, the samples a pixel on average once it is done, and the seconds into the frame.
    std::function<void(unsigned generation, unsigned long long samples, size_t liveTiles, size_t tiles, double perPixel, double seconds)> generationLog;
};

// When things happened in a frame, in seconds from its start (TEL-01).
struct Timeline {
    double firstLaunch = -1, gridEmpty = -1, lastGpuCompletion = -1, cpuDone = -1, filmLanded = -1;
};

// One GPU launch: when it was queued and collected, in seconds from the frame's
// start, its chunks and parked samples, and its own duration on the device.
struct LaunchTrace {
    double queued = -1, collected = -1, deviceSeconds = 0;
    double claimSeconds = 0, accountSeconds = 0, launchSeconds = 0;  // the feeder's time to claim, account and queue it
    U64 chunks = 0, parked = 0;
    U64 samples = 0;
};

// One adaptive pass: its samples, and when it went out, completed, and when the
// errors after it were asked for, arrived and became trees (-1: did not happen).
struct PassTrace {
    U64 samples = 0;
    double generated = -1, launched = -1, completed = -1, asked = -1, errors = -1, trees = -1;
};

// A frame by sampling generations as a resumable checkpoint holds it (Watch::resumable): saved between generations, when
// every generation sent out has completed and been evaluated and nothing is in flight, so the films hold exactly each
// pixel's first planned samples. The films merged (the beauty's sums, odd-index sums and counts; the AOVs' accumulators
// and closest depths; Cryptomatte's fragments as sums), and where the generations stand: those made, the samples spent
// and planned, the passes' samples and times, uniform's time, the time the frame had run, whether it had converged,
// and the cellular tiles' state. A frame taken up from it (RenderOptions::resumeFrom) goes on with the next generation.
struct ResumeState {
    std::vector<double> sums, odd, aovRaw;
    std::vector<U32> counts, planned;
    std::vector<float> aovDepths;
    std::shared_ptr<aov::CryptoBuffer> crypto;
    U32 generated = 0;
    double spent = 0, budgetSeconds = 0, elapsed = 0;
    bool stop = false;
    std::vector<U64> expected;
    std::vector<PassTrace> trace;
    std::vector<char> cells;
};


struct RenderResult {
    // A stopped frame: how long its stop took, the CPU's workers leaving their chunks and the GPU's launches out finishing.
    double stopCpuSeconds = 0, stopGpuSeconds = 0;
    double stopHeardSeconds = 0;  // since the feeder had last looked for it
    std::vector<float> rgba;
    std::vector<U32> counts;  // samples each pixel received
    std::vector<float> odd;   // adaptive frames and aux outputs: odd-index sums over all samples (MoonRay's beauty aux)
    // The AOV schema's values a pixel (aov_core.h), resolved as MoonRay's snapshots resolve them: averages over the
    // pixel's samples, sums, minima, maxima and the closest as they are; and the seconds each pixel took.
    std::vector<float> aov;
    std::vector<float> heat;
    // A share of a frame (RenderOptions::share): its rows' pixels [shareFrom, shareTo), and their AOV accumulators as
    // they stand before resolving (each output's channels, then its closest depths), for the films of a frame's
    // shares to be merged by each output's filter and resolved once (Rhizome's master).
    size_t shareFrom = 0, shareTo = 0;
    std::vector<double> aovRaw;
    std::vector<float> aovRawDepths;
    // Cryptomatte's fragments, finalized (aov_crypto.h), when an output asks for them.
    std::shared_ptr<aov::CryptoBuffer> crypto;
    // Deep output's segments (aov_deep.h), both lanes', when an output is deep.
    std::shared_ptr<aov::DeepFilm> deep;
    // The display filter outputs' pixels by output name (aov_display.h), three floats a pixel, rows from the bottom.
    std::map<std::string, std::vector<float>> displayFilters;
    U64 cpuSamples = 0, gpuSamples = 0, parkedRun = 0, launches = 0, cardLaunches = 0 /* the other graphics cards' (multi_device.h) */, cpuSteals = 0, cpuMoves = 0,
        gpuStolenChunks = 0, fineLoaded = 0, fineEvicted = 0;
    double seconds = 0, gpuItemsPerSecond = 0, cpuSamplesPerSecond = 0;
    // The pictures made (by the feeder or beside it, RenderOptions::picturesAside): how many, the time making them and that with
    // the watch told; and of the feeder's, the film's copy waited for. setUpSeconds: before the frame's first launch could go.
    U32 pictures = 0;
    double pictureSeconds = 0, pictureToldSeconds = 0, pictureCopySeconds = 0, setUpSeconds = 0;
    unsigned cpuWorkers = 0;
    Timeline timeline;
    // Adaptive frames: passes generated, tree updates, and samples a pixel on average.
    U32 adaptivePasses = 0, treeUpdates = 0;
    U64 deferred = 0;  // samples the GPU deferred to the CPU lane (stand-ins)
    // Partial shading: provisional samples the GPU made (one again each time one rendered again still read a coarser
    // level), and those rendered again in full on the GPU and on the CPU.
    U64 provisional = 0, refinedGpu = 0, refinedCpu = 0;
    // The GPU profile (XPU2_PROFILE): clock ticks in each stage (ProfileStage), summed over the GPU's threads.
    U64 gpuProfile[ProfileStages] = {};
    // The cells by suitability of a grid's first frame on both devices (device_suit.h): cells, those the CPU took
    // (of them, those the GPU would mostly defer), the lanes' rate ratio used, the probe's time.
    U32 seededCells = 0, seededCpuCells = 0, seededDeferCells = 0;
    double seededRatio = 0, seedSeconds = 0;
    double meanSamples = 0;
    double treeSeconds = 0, errorSeconds = 0;  // rebuilding the trees; from asking for errors to having them
    U32 chainStalls = 0;  // times the GPU's pass chain waited for texture tiles
    double chainStages[4] = {};  // profiled chains: seconds in errors, trees, masks, renders
    std::vector<double> chainRenders;  // profiled chains: each step's render
    std::vector<PassTrace> passes;
    std::vector<LaunchTrace> launchTrace;
    double cpuBusySeconds = 0, cpuSlowestChunk = 0, cpuFirstClaim = 0, cpuLastClaim = 0;
    bool failed = false;
    bool wentOn = false;  // from the film before (RenderOptions::goesOn)
    bool cancelled = false, drained = false;  // stopped or drained by a Watch
    std::string error;
};

// A picture at a half, a quarter ... of its size: what of it is there (Renderer::fillFrom).
struct PictureLevel {
    U32 w = 0, h = 0;
    std::vector<float> sum, n;
};

// The working arrays of a picture with the frame's outputs (Renderer::snapshotResult).
struct PictureScratch {
    std::vector<double> sums, odd, aov, heat;
    std::vector<U32> counts;
    std::vector<float> depths;
    std::vector<PictureLevel> levels;
    std::vector<unsigned char> colours;  // joinColours'
};

// Room for the pictures of a frame in the making, for a caller to keep from one frame to the next (RenderOptions::room): in a drag's
// step, which shows one picture, the memory's first use took longer than the picture did.
struct PictureRoom {
    std::vector<float> rgb;
    std::vector<unsigned char> covered;
    std::vector<PictureLevel> levels;
    RenderResult result;        // a picture with the frame's outputs, and what it is made with
    PictureScratch scratch;
};

// The kit's low-latency rendering (MoonRay Source Overrides, on by default): it starts the renderer below Modo's
// priority and gives it one processor thread fewer than the machine has. XPU2's threads then keep to their process's
// priority, none raised above it (the GPU's feeder and the error trees' pool give way to Modo, the GPU fed a little less
// promptly), and the CPU lane leaves a thread free besides the feeder's whatever thread count it is given. Known from
// the process's priority class, which the kit lowers as the renderer starts; XPU2_SESSION_LOW_LATENCY=0 or 1 says so.
inline bool lowLatency() {
    if (const char* v = std::getenv("XPU2_SESSION_LOW_LATENCY")) return v[0] == '1';
    const DWORD c = GetPriorityClass(GetCurrentProcess());
    return c == BELOW_NORMAL_PRIORITY_CLASS || c == IDLE_PRIORITY_CLASS;
}

// Persistent threads for the adaptive error trees: run(n, f) calls f(0) .. f(n - 1)
// across them and the calling thread, and returns once every call has.
class Pool {
public:
    explicit Pool(unsigned threads) {
        for (unsigned i = 0; i < threads; ++i) threads_.emplace_back([this] { loop(); });
    }
    ~Pool() {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            stop_ = true;
        }
        wake_.notify_all();
        for (auto& t : threads_) t.join();
    }
    unsigned size() const { return unsigned(threads_.size()); }
    void run(unsigned n, const std::function<void(unsigned)>& f) {
        {
            // A worker still inside the last run would take this one's indices.
            std::unique_lock<std::mutex> lock(mutex_);
            left_.wait(lock, [&] { return active_ == 0; });
            task_ = &f;
            count_ = n;
            next_.store(0);
            ++generation_;
        }
        wake_.notify_all();
        work(f, n);
        std::unique_lock<std::mutex> lock(mutex_);
        left_.wait(lock, [&] { return active_ == 0 && finished_ == n; });
        finished_ = 0;
        task_ = nullptr;
    }

private:
    void work(const std::function<void(unsigned)>& f, unsigned n) {
        unsigned done = 0;
        for (unsigned i; (i = next_.fetch_add(1)) < n; ++done) f(i);
        std::lock_guard<std::mutex> lock(mutex_);
        finished_ += done;
        left_.notify_all();
    }
    void loop() {
        SetThreadPriority(GetCurrentThread(), lowLatency() ? THREAD_PRIORITY_NORMAL : THREAD_PRIORITY_ABOVE_NORMAL);
        unsigned seen = 0;
        for (;;) {
            const std::function<void(unsigned)>* task;
            unsigned n;
            {
                std::unique_lock<std::mutex> lock(mutex_);
                wake_.wait(lock, [&] { return stop_ || (task_ && generation_ != seen); });
                if (stop_) return;
                seen = generation_;
                task = task_;
                n = count_;
                ++active_;
            }
            work(*task, n);
            std::lock_guard<std::mutex> lock(mutex_);
            --active_;
            left_.notify_all();
        }
    }
    std::mutex mutex_;
    std::condition_variable wake_, left_;
    const std::function<void(unsigned)>* task_ = nullptr;
    unsigned count_ = 0, generation_ = 0, active_ = 0, finished_ = 0;
    std::atomic<unsigned> next_{0};
    bool stop_ = false;
    std::vector<std::thread> threads_;
};

// The thread a frame's pictures are made on beside the feeder (RenderOptions::picturesAside): one at a time, each once give()
// says so, and tick() every so often between two. What it throws the feeder reads (failure).
class Aside {
public:
    ~Aside() { end(); }
    void begin(double tickSeconds, std::function<void()> tick, std::function<void()> make) {
        tick_ = std::move(tick), make_ = std::move(make), seconds_ = std::max(0.001, tickSeconds);
        thread_ = std::thread([this] { loop(); });
    }
    void give() {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            due_ = true;
            busy_.store(true, std::memory_order_release);
        }
        wake_.notify_one();
    }
    bool busy() const { return busy_.load(std::memory_order_acquire); }
    bool leaving() const { return quit_.load(std::memory_order_acquire); }
    bool failed() const { return failed_.load(std::memory_order_acquire); }
    std::string failure() const { return what_; }  // once failed() says so
    void end() {
        if (!thread_.joinable()) return;
        {
            std::lock_guard<std::mutex> lock(mutex_);
            quit_.store(true, std::memory_order_release);
        }
        wake_.notify_one();
        thread_.join();
    }

private:
    std::thread thread_;
    std::mutex mutex_;
    std::condition_variable wake_;
    std::function<void()> tick_, make_;
    double seconds_ = 0.03;
    bool due_ = false;
    std::atomic<bool> busy_{false}, quit_{false}, failed_{false};
    std::string what_;
    void loop() {
        std::unique_lock<std::mutex> lock(mutex_);
        while (!quit_.load(std::memory_order_acquire)) {
            const bool given = wake_.wait_for(lock, std::chrono::duration<double>(seconds_), [&] { return due_ || quit_.load(std::memory_order_acquire); });
            if (quit_.load(std::memory_order_acquire) || failed()) break;
            const bool make = given && due_;
            due_ = false;
            lock.unlock();
            try {
                if (make) make_();
                else if (tick_) tick_();
            } catch (const std::exception& e) {
                what_ = e.what();
                failed_.store(true, std::memory_order_release);
            }
            if (make) busy_.store(false, std::memory_order_release);
            lock.lock();
        }
        busy_.store(false, std::memory_order_release);
    }
};

class Renderer {
public:
    Renderer(cpu::PlanView plan, const CpuScene& cpuScene, GpuLane* gpu)
        : plan_(std::move(plan)), cpuScene_(cpuScene), gpu_(gpu) {
        timeBeginPeriod(1);  // millisecond sleeps for the feeder's polling
    }
    ~Renderer() { timeEndPeriod(1); }

    // An adaptive frame's passes completed so far (every sample of each in the film), from any thread: a regional
    // frame's regions are finished as it passes them (RenderOptions::regionalBatch).
    U32 retiredPasses() const { return retired_.load(std::memory_order_acquire); }
    // The passes the picture being handed to the watch holds every sample of (it may hold some of later ones'). Read inside
    // Watch::previewResult.
    U32 wholePasses() const { return whole_.load(std::memory_order_acquire); }
    // The samples each pixel had as the frame under way, or the last one, went on from them (RenderOptions::goesOn; empty: it did not).
    const std::vector<U32>& wentOnFrom() const { return wentOnFrom_; }
    // What the last frame left of its film with the processor (RenderOptions::keepsFilm; the card has its own where it lies), for another renderer, of
    // another plan of the same picture, to go on from but for the tiles told of (not 0), whose pixels begin anew. False: it cannot.
    struct Left {
        std::unique_ptr<HostFilm> film;
        bool touched = false;
    };
    Left leaves() { return {std::move(held_), std::exchange(heldTouched_, false)}; }
    bool takes(Left left, const std::vector<std::uint64_t>& without) {
        if (!left.film || left.film->counts().size() != size_t(plan_->width) * plan_->height || !left.film->goesOnAs(cpuScene_.aovTables, without, left.touched) ||
            (gpu_ && !gpu_->filmGoesOn(without)))
            return false;
        held_ = std::move(left.film), heldTouched_ = left.touched;
        return true;
    }
    // The samples a pixel of an adaptive frame's seed, however it is divided (0: no such frame).
    U32 seedSamples(const RenderOptions& o) const {
        return plan_->adaptive ? Adaptive(*plan_, o.grid.samplesPerChunk, o.cellular).seedEnd() : 0;
    }
    // A regional seed's shares: the samples a pixel has once each pass over the view is in (RenderOptions::regionalRounds;
    // one entry: the whole seed at once; empty: no regional seed). What a frame of these options would have.
    std::vector<U32> seedShares(const RenderOptions& o) const {
        if (!plan_->adaptive || o.regionalBatch.empty()) return {};
        Adaptive state(*plan_, o.grid.samplesPerChunk, o.cellular);
        state.regional(o.regionalBatch, o.regionalCount, o.regionalRounds);
        std::vector<U32> after;
        for (U32 p = 0; p < state.regionalPasses; p += state.regionalCount) after.push_back(state.passes[p].end);
        return after;
    }
    // Under RenderOptions::passPictures, the passes the picture being handed to the watch holds, all of each and nothing
    // of any after them; NotPictured for a picture taken mid-pass. Read inside Watch::previewResult or Watch::preview.
    static constexpr U32 NotPictured = ~0u;
    U32 picturedPasses() const { return pictured_.load(std::memory_order_acquire); }
    // An adaptive frame's live tiles, the pass being sampled (cellular frames: its generation's cells). Empty
    // between frames and in uniform frames.
    void liveTiles(std::vector<U32>& tiles) const {
        std::lock_guard<std::mutex> lock(activityMutex_);
        tiles = live_;
    }
    // What the frame's workers are on, for a host's outlines of the work, from any thread: each CPU worker's tile
    // (8 pixels a side), and the work grid's cells that the GPU's queued launches hold. Empty between frames.
    void activity(std::vector<U32>& cpuTiles, std::vector<U32>& gpuCells) const {
        cpuTiles.clear();
        gpuCells.clear();
        std::lock_guard<std::mutex> lock(activityMutex_);
        if (activeLane_)
            for (unsigned w = 0; w < activeLane_->threads(); ++w)
                if (const U32 t = activeLane_->activeTile(w); t != ~0u) cpuTiles.push_back(t);
        for (const auto& flight : gpuFlights_) gpuCells.insert(gpuCells.end(), flight.begin(), flight.end());
        std::sort(gpuCells.begin(), gpuCells.end());
        gpuCells.erase(std::unique(gpuCells.begin(), gpuCells.end()), gpuCells.end());
    }
    // Where the GPU has handed samples on and they still wait (HandoffTiles), 8-pixel tiles in ascending order, from any
    // thread: those it deferred to the CPU lane, and its provisional samples not yet rendered again in full. Empty
    // between frames.
    void handoff(std::vector<U32>& deferred, std::vector<U32>& provisional) const {
        std::lock_guard<std::mutex> lock(activityMutex_);
        deferred.clear();
        provisional.clear();
        if (!activeLane_) return;
        handoff_.tiles(HandoffTiles::Deferred, deferred);
        handoff_.tiles(HandoffTiles::Provisional, provisional);
    }
    U32 cellSize() const { return cellSize_; }
    // The GPU lane's samples a second over the CPU lane's, measured by the last frame on both (0: none yet); a new
    // renderer of the session's next scene starts from its predecessor's.
    double deviceRatio() const { return deviceRatio_; }
    void deviceRatio(double r) { deviceRatio_ = r; }
    // The AOV schema the films accumulate (aov_core.h).
    const aov::Tables& aovTables() const { return cpuScene_.aovTables; }
    // A whole frame's AOV accumulators made from its shares' (Rhizome's master: merged by each output's filter, as cards'
    // films are, mergeAovPixel) resolved as a frame resolves its own: values a pixel, by the counts given.
    void resolveMerged(const std::vector<double>& raw, const std::vector<float>& depths, const std::vector<U32>& counts, std::vector<float>& out) {
        band_ = {0, size_t(plan_->width) * plan_->height};
        resolveAovValues(cpuScene_.aovTables, raw.data(), depths.data(), nullptr, nullptr, counts, false, out);
    }

    RenderResult render(const RenderOptions& o) {
        using Clock = std::chrono::steady_clock;
        const auto setUpFrom = Clock::now();
        RenderResult result;
        const auto config = mixed::config(plan_);
        // A share of a frame is uniform: exactly its samples a pixel.
        const bool share = o.share && o.sampleCount > 0;
        fromTheFirst_ = !share || !o.sampleFirst;
        const bool adaptive = plan_->adaptive && !share;
        int shareView[4];
        if (share)
            for (int k = 0; k < 4; ++k) shareView[k] = k < 2 ? std::max(o.region[k], plan_->viewport[k]) : std::min(o.region[k], plan_->viewport[k]);
        const int* frameView = share ? shareView : plan_->viewport;
        // In an adaptive frame with a GPU, the CPU rebuilds the error trees and the
        // GPU takes every sample: the chain of passes, each waiting on the trees,
        // bounds the frame, and a CPU chunk would sit on that chain.
        // A scene with GPU stand-ins needs the CPU lane for the samples the GPU defers, whatever the mode.
        const bool standIns = o.mode != 0 && gpu_ && gpu_->standIns();
        // Sampling generations (cellular rules) make each pass on the host: the CPU lane takes chunks the grid's rights of
        // passage let it finish before the GPU would, and its samples join the GPU's errors (Adaptive::judged).
        // (The kit's render settings may leave the CPU out: plan_->generationsCpu.)
        // Realtime leaves the CPU lane to what the GPU defers: cells the CPU owned filled seconds after the rest.
        const bool cpuInGenerations = adaptive && (o.cellular || plan_->sampleBudget != 0) && plan_->generationsCpu && o.generationsCpu &&
                                      !plan_->realtime;
        const bool useGpu = o.mode != 0, useCpu = standIns || (o.mode != 1 && !(adaptive && useGpu && !cpuInGenerations));
        cpu::need(!useGpu || gpu_, "GPU lane required");
        GridOptions gridOptions = o.grid;
        gridOptions.mode = useCpu ? (useGpu ? 2 : 0) : 1;
        if (share) gridOptions.sampleFirst = o.sampleFirst, gridOptions.sampleCount = o.sampleCount;
        // Ownership carried over from earlier frames of the same grid (GRD-03).
        const U32 cells = ((plan_->width + gridOptions.cellSize - 1) / gridOptions.cellSize) *
                          ((plan_->height + gridOptions.cellSize - 1) / gridOptions.cellSize);
        // A grid's first frame on both devices: its cells start on the device suited to what they see (device_suit.h).
        const std::vector<Device>* owners = ownership_.owners(cells);
        suit::Seeded seeded;
        // Gather tiles (Plan::gather) hold scattered pixels: the indexer's first-hit probe by tile would look at others.
        if (!owners && gridOptions.mode == 2 && plan_->gather.empty()) {
            seeded = suit::seed(config, *plan_, cpuScene_, gridOptions.cellSize, deviceRatio_);
            if (seeded.owners.size() == cells) {
                owners = &seeded.owners;
                result.seededCells = seeded.cells;
                result.seededCpuCells = seeded.cpuCells;
                result.seededDeferCells = seeded.deferCells;
                result.seededRatio = seeded.ratio;
                result.seedSeconds = seeded.seconds;
            }
        }
        // Each tile's samples, where pixels have their own counts or the tiles are gathered: its chunks stop there.
        std::vector<U32> tileSpp;
        if (!adaptive && (!plan_->pixelSamples.empty() || !plan_->gather.empty())) {
            const U32 tilesX = (plan_->width + TileSize - 1) / TileSize, tilesY = (plan_->height + TileSize - 1) / TileSize;
            if (!plan_->gather.empty()) cpu::need(plan_->gather.size() == size_t(tilesX) * tilesY * TilePixels, "Gather tiles");
            tileSpp.assign(size_t(tilesX) * tilesY, 0u);
            for (U32 t = 0; t < tileSpp.size(); ++t)
                for (U32 q = 0; q < TilePixels; ++q) {
                    const U32 px = chunkPixel(plan_->gather.empty() ? nullptr : plan_->gather.data(), t, q, plan_->width, plan_->height, frameView);
                    if (px == ~0u) continue;
                    tileSpp[t] = std::max(tileSpp[t], plan_->pixelSamples.empty() ? plan_->spp : std::min(plan_->spp, plan_->pixelSamples[px]));
                }
            gridOptions.tileSpp = tileSpp.data();
        }
        Grid grid(plan_->width, plan_->height, plan_->spp, gridOptions, owners, adaptive, frameView);
        // The indexer's probabilities, kept for the later frames of the same grid.
        if (seeded.gpuProbability.size() == cells) suitability_ = seeded.gpuProbability;
        grid.setSuitability(suitability_);
        // The film's rows the frame writes: a share's region's (its film kept from share to share, only those rows
        // emptied; the card's film the same, GpuLane::filmRows), else every row.
        const U32 rowFirst = share ? U32(std::max(0, frameView[1])) : 0u,
                  rowEnd = share ? U32(std::min<int>(frameView[3], int(plan_->height))) : plan_->height;
        band_ = {size_t(rowFirst) * plan_->width, size_t(std::max(rowEnd, rowFirst)) * plan_->width};
        if (gpu_) gpu_->filmRows(share ? rowFirst : 0u, share ? rowEnd : ~0u);
        std::unique_ptr<HostFilm> ownFilm;
        // From the film before: the processor's, held for it, and the card's, where no other frame has begun on it since.
        const bool goesOn = o.goesOn && adaptive && plan_->realtime && held_ && (!useGpu || gpu_->filmStands());
        bool touched = goesOn && heldTouched_;  // whether the processor has samples in its film
        result.wentOn = goesOn;
        if (!goesOn) held_.reset();
        if (goesOn) ownFilm = std::move(held_);
        else if (share) {
            if (!shareFilm_) {
                shareFilm_ = std::make_unique<HostFilm>(plan_->width, plan_->height);
                shareFilm_->initAovs(cpuScene_.aovTables, plan_->aovs && plan_->aovs->heatMap);
            }
            shareFilm_->clearRows(rowFirst, rowEnd);
            // Cryptomatte's fragments anew each share: the last share's went out with its result (moved, as sums).
            shareFilm_->initCrypto(plan_->aovs.get());
        } else {
            ownFilm = std::make_unique<HostFilm>(plan_->width, plan_->height);
            ownFilm->initAovs(cpuScene_.aovTables, plan_->aovs && plan_->aovs->heatMap);
            ownFilm->initCrypto(plan_->aovs.get());
            ownFilm->initDeep(plan_->aovs.get(), aov::deepFrameSpp(plan_->adaptive, plan_->maxSamples, plan_->spp, plan_->pixelSamples));
        }
        HostFilm& film = share ? *shareFilm_ : *ownFilm;
        // (Cryptomatte's fragments and deep segments leave with the frame: a film that has them is not gone on from.)
        struct Keeps {
            Renderer& r;
            std::unique_ptr<HostFilm>& film;
            const bool& touched;
            bool on;
            ~Keeps() {
                if (!on || !film) return;
                r.heldTouched_ = touched || (r.cpu_ && (r.cpu_->counters.samples.load() || r.cpu_->counters.refined.load()));
                r.held_ = std::move(film);
            }
        } keeps{*this, ownFilm, touched, o.keepsFilm && adaptive && plan_->realtime && film.crypto().empty() && film.deep().empty()};
        RetryQueue retries;
        RefineQueue refines;
        const U32 itemsPerChunk = gridOptions.samplesPerChunk * TilePixels;
        const bool chainFrame = adaptive && useGpu && o.deviceChain && !o.cellular && !plan_->sampleBudget && !standIns && gpu_->hasChain();
        const bool partial = o.partial && useGpu && !chainFrame && gpu_->followers().empty();  // one card's alone
        if (partial) film.initSettled();
        // The odd-index samples' half of a uniform frame: for the outputs made of it (Beauty Aux and Alpha Aux, from which the
        // kit works out a picture's noise), and of a share of an adaptive frame, whose error whoever adds the shares works out
        // from it (Rhizome's master). A pass's sample indices end where a range's first one has no more room beside its pass.
        const bool halves = !adaptive && ((plan_->aovs && (plan_->aovs->beautyAux || plan_->aovs->alphaAux)) || (share && plan_->adaptive)) &&
                            U64(share ? o.sampleFirst + o.sampleCount : plan_->spp) <= (U64(1) << PassShift);
        // (The samples there are, before the card's film is another frame's: each pixel goes on from as many.)
        std::vector<U32> before;
        if (goesOn) {
            before.assign(film.counts().begin(), film.counts().end());
            if (useGpu) gpu_->addCounts(before);
        }
        if (useGpu) gpu_->begin(gridOptions.samplesPerChunk, adaptive, partial, halves, goesOn);
        if (useGpu && halves)
            gpu_->uploadPass(0, std::vector<std::uint64_t>(size_t((plan_->width + 7) / 8) * ((plan_->height + 7) / 8), ~std::uint64_t(0)), 0);
        Adaptive state(*plan_, gridOptions.samplesPerChunk, o.cellular, o.coarseFirst && !share && !chainFrame && !goesOn && o.regionalBatch.empty() ? 3 : 0);
        if (!o.only.empty()) state.restrictTo(o.only);
        // (The samples there were, where they count: what is left is a sample at the least, for none would be no end.)
        const double samplesBefore = goesOn && o.withThoseBefore ? double(std::accumulate(before.begin(), before.end(), U64(0))) : 0.0;
        if (o.samplesMost > 0) state.budget = std::max(1.0, o.samplesMost - samplesBefore), state.bySamples = true;
        state.noise /= std::max(1.0f, o.finer);
        if (o.endsAt) state.endAt(o.endsAt);
        wentOnFrom_ = before;
        if (goesOn) state.goesOn = !o.withThoseBefore, state.planned = std::move(before);
        if (goesOn && o.withThoseBefore) state.fillUp();
        // Realtime puts its passes out one behind the other; a render puts them out together, and the grid keeps their order.
        if (!plan_->realtime && state.levels > 1) grid.passesInOrder(state.levels);
        state.cpuSamples = adaptive && useGpu && useCpu;
        if (useGpu) gpu_->filmWithErrors(state.readsFilms());
        retired_.store(0, std::memory_order_release);
        whole_.store(0, std::memory_order_release);
        if (adaptive && !goesOn && !o.regionalBatch.empty()) state.regional(o.regionalBatch, o.regionalCount, o.regionalRounds);
        state.onRetired = [this](U32 passes) { retired_.store(passes, std::memory_order_release); };
        state.onGeneration = [this](const std::vector<U32>& tiles) {
            std::lock_guard<std::mutex> lock(activityMutex_);
            live_ = tiles;
        };
        if (o.watch && o.watch->generationLog) {
            const double pixels = double(plan_->width) * plan_->height;
            const auto began = Clock::now();
            Watch* const told = o.watch;
            state.onGenerationLog = [told, pixels, began, &state](U32 generation, U64 samples, size_t live, double spent) {
                told->generationLog(generation + 1, samples, live, state.tiles, pixels > 0 ? spent / pixels : 0.0,
                                    std::chrono::duration<double>(Clock::now() - began).count());
            };
        }
        if (adaptive) {
            const unsigned trees = o.treeThreads != ~0u ? o.treeThreads : std::max(1u, std::min(o.threads, 16u) - 1);
            if (!pool_ || pool_->size() != trees) pool_ = std::make_unique<Pool>(trees);
            state.start = Clock::now();
            // Taken up from a resumable checkpoint: the films begin with its samples (the card's, where a card renders, so
            // its passes' sample indices go on from them; else the host's), the AOVs and Cryptomatte in the host's, and
            // the generations go on from where they stood.
            if (o.resumeFrom && !chainFrame && state.cellular) {
                const ResumeState& s = *o.resumeFrom;
                if (!state.restore(s)) {
                    result.failed = true;
                    result.error = "the saved render is of another frame (its size or sampling differ)";
                    return result;
                }
                if (useGpu) gpu_->seedFilm(s.sums, s.odd, s.counts);
                else film.seedBeauty(s.sums, s.odd, s.counts);
                film.seedAovs(s.aovRaw, s.aovDepths);
                if (s.crypto) film.seedCrypto(*s.crypto);
            }
            if (chainFrame) state.startChain(*gpu_, tileOrder(gridOptions.cellSize));
            else state.generateReady(grid, useGpu ? gpu_ : nullptr);
        }

        // The feeder runs above the CPU lane's workers, so a busy CPU never starves
        // the GPU of work (spec §4: the GPU feeder runs at high priority); with low latency, at its process's own.
        const bool modest = lowLatency();
        struct Priority {
            int old = GetThreadPriority(GetCurrentThread());
            explicit Priority(bool modest) { if (!modest) SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_HIGHEST); }
            ~Priority() { SetThreadPriority(GetCurrentThread(), old); }
        } priority(modest);
        // With a reserved core the feeder is pinned to the last logical processor
        // and the workers to the others (spec §4, CPU-01): a spinning high-priority
        // feeder must never sit on a worker's core.
        DWORD_PTR process = 0, system = 0, workerMask = 0;
        struct Pin {
            DWORD_PTR old = 0;
            void to(DWORD_PTR mask) { old = SetThreadAffinityMask(GetCurrentThread(), mask); }
            ~Pin() { if (old) SetThreadAffinityMask(GetCurrentThread(), old); }
        } pin;
        unsigned workers = !useCpu ? 0 : (useGpu && o.reserveFeederCore && o.threads > 1 ? o.threads - 1 : o.threads);
        // Low latency: a processor thread left free for Modo besides the feeder's.
        if (workers && modest) workers = std::min(workers, std::max(1u, multi::logicalProcessors() - (useGpu ? 2u : 1u)));
        result.cpuWorkers = workers;
        // With more than one processor group the process's mask is none once its workers sit in several: the feeder's
        // own group's processors stand for it (multi_device.h).
        if (multi::spread()) {
            const WORD home = multi::currentGroup();
            for (const auto& g : multi::groups())
                if (g.number == home) system = process |= DWORD_PTR(g.mask);  // several where groups are simulated
        }
        if (useGpu && useCpu && o.reserveFeederCore && (multi::spread() || GetProcessAffinityMask(GetCurrentProcess(), &process, &system)) &&
            process && (process & (process - 1))) {
            // On the first card's node where there are several (multi_device.h): it feeds that card.
            DWORD_PTR near = process;
            if (multi::numa() && gpu_->node() >= 0) {
                DWORD_PTR node = 0;
                for (const auto& p : multi::places())
                    if (int(p.node) == gpu_->node() && p.group == multi::currentGroup()) node |= DWORD_PTR(p.mask);
                if (process & node) near = process & node;
            }
            DWORD_PTR feeder = DWORD_PTR(1) << (8 * sizeof(DWORD_PTR) - 1);  // the highest allowed processor
            while (!(near & feeder)) feeder >>= 1;
            workerMask = process & ~feeder;
            pin.to(feeder);
        }
        if (!cpu_ || cpu_->threads() != workers || cpuAffinity_ != workerMask) {
            cpu_.reset();
            cpu_ = std::make_unique<CpuLane>(cpuScene_, workers, workerMask);
            cpuAffinity_ = workerMask;
        }
        CpuLane& cpuLane = *cpu_;
        const auto start = Clock::now();
        result.setUpSeconds = std::chrono::duration<double>(start - setUpFrom).count();
        auto at = [&] { return std::chrono::duration<double>(Clock::now() - start).count(); };
        {
            std::lock_guard<std::mutex> lock(activityMutex_);
            handoff_.reset(plan_->width, plan_->height);
        }
        // Realtime: a stop leaves the CPU's chunks part way (a camera move waits for no chunk); renders finish theirs.
        cpuLane.begin(config, grid, film, retries, adaptive ? &state.tables : nullptr, partial ? &refines : nullptr, &handoff_, plan_->realtime);
        {
            std::lock_guard<std::mutex> lock(activityMutex_);
            activeLane_ = &cpuLane;
            gpuFlights_.clear();
            cellSize_ = gridOptions.cellSize;
        }
        // Outlines end with the frame, however it ends.
        struct Quiet {
            Renderer& r;
            ~Quiet() {
                std::lock_guard<std::mutex> lock(r.activityMutex_);
                r.activeLane_ = nullptr;
                r.gpuFlights_.clear();
                r.live_.clear();
            }
        } quiet{*this};
        // A failure thrown out of the feeder (a tile that cannot be read, the GPU's): the workers stop before the frame's grid and film go.
        struct Halt {
            CpuLane& lane;
            int uncaught = std::uncaught_exceptions();
            ~Halt() {
                if (std::uncaught_exceptions() > uncaught) {
                    lane.cancel();
                    lane.waitParked();
                }
            }
        } halt{cpuLane};
        // The queued launches' cells: one list a launch, oldest first, as long as the GPU's queue.
        auto flights = [&](const Chunk* chunks, U32 count) {
            std::vector<U32> cells;
            for (U32 i = 0; i < count; ++i) cells.push_back(chunks[i].cell);
            std::sort(cells.begin(), cells.end());
            cells.erase(std::unique(cells.begin(), cells.end()), cells.end());
            std::lock_guard<std::mutex> lock(activityMutex_);
            gpuFlights_.push_back(std::move(cells));
        };
        auto landed = [&] {
            std::lock_guard<std::mutex> lock(activityMutex_);
            while (gpuFlights_.size() > gpu_->inFlight()) gpuFlights_.pop_front();
            while (gpuFlights_.size() < gpu_->inFlight()) gpuFlights_.emplace_back();  // the pass chain's flights
        };
        Watch* const watch = o.watch;
        bool cancelled = false, drained = false;
        // Progressive pictures: the GPU's film is copied behind its queued launches, then merged with the host's.
        enum { PreviewIdle, PreviewCopying, PreviewAside } previewState = PreviewIdle;
        // A drain with provisional samples about: no chunk is handed out any more (the grid closes), the samples are
        // rendered in full first, and then the frame ends with what it has.
        bool draining = false;
        // Without a watch they are made for important parts first alone.
        const bool shown = watch && watch->preview;
        // Pictures of whole passes alone (RenderOptions::passPictures): where they are shown, else no pass would wait.
        state.passPictures = o.passPictures && adaptive && !chainFrame && shown;
        pictured_.store(NotPictured, std::memory_order_release);
        bool passPicture = false;  // the picture under way is of whole passes: passesPictured of them
        U32 passesPictured = 0;
        double nextPreview = shown ? watch->previewSeconds : o.important && !adaptive ? 0.2 : -1;
        PictureRoom ownRoom;
        PictureRoom& room = o.room ? *o.room : ownRoom;
        std::vector<float>& previewRgb = room.rgb;
        std::vector<unsigned char>& covered = room.covered;
        double nextScore = 0;  // important parts first: the pictures score the cells at most once a second
        bool copiesProvisional = false;  // the film's copy under way holds the provisional samples too
        double copyAsked = 0;
        // Checkpoints: the next one's time (-1: none), and whether the copy under way is for one.
        double nextCheckpoint = watch && watch->checkpoint && watch->checkpointSeconds > 0 ? watch->checkpointSeconds : -1;
        bool checkpointNow = false;
        const double plannedSamples = double(plan_->width) * plan_->height * plan_->spp;
        bool previewOfAov = false;
        // Pictures made beside the feeder (RenderOptions::picturesAside).
        const bool picturesAside = o.picturesAside && shown && adaptive && !chainFrame && watch->previewResult && watch->previewAov;
        RenderResult& asidePicture = room.result;
        PictureScratch& asideScratch = room.scratch;
        std::function<bool()> asideStop;
        Aside aside;  // after what its thread uses: it leaves first
        asideStop = [&] { return aside.leaving() || (watch && watch->stop && watch->stop()); };
        U32 asidePasses = 0;    // the passes whole in the last picture made so
        double asideAt = -1;    // when it was asked for
        if (picturesAside)
            aside.begin(watch->tickSeconds, watch->tick, [&] {
                const auto began = Clock::now();
                if (useGpu) addCardAovs(film);
                const U64 seen = snapshotResult(film, asidePicture, adaptive, useGpu ? gpu_ : nullptr, false, &asideStop, &asideScratch,
                                                useGpu && !touched && !cpuLane.counters.samples.load() && !cpuLane.counters.refined.load());
                result.pictureSeconds += std::chrono::duration<double>(Clock::now() - began).count();
                if (asideStop()) return;
                if (!seen && !watch->tick) return;  // no sample in yet: no picture (Rhea, whose frames tick, has its own to show)
                watch->previewResult(asidePicture, std::min(1.0, double(seen) / plannedSamples));
                ++result.pictures;
                result.pictureToldSeconds += std::chrono::duration<double>(Clock::now() - began).count();
            });
        auto preview = [&] {
            if (previewState == PreviewAside) {
                if (aside.busy()) return;
                if (passPicture) state.pictured = std::max(state.pictured, passesPictured), passPicture = false;
                previewState = PreviewIdle;
                nextPreview = at() + watch->previewSeconds;
            }
            const bool checkpointDue = nextCheckpoint >= 0 && at() >= nextCheckpoint && !draining;
            // Pictures of whole passes alone: one as soon as every pass out has completed, none between.
            const bool passDue = state.passPictures && !draining && state.pictureDue();
            // A coarse start's first picture is its first pass, whole (RenderOptions::coarseFirst), but for a pass that takes long (a large
            // render's is two launches of a third of a second or more).
            if (previewState == PreviewIdle && o.coarseFirst && state.levels > 1 && !state.retired && !checkpointDue && !draining &&
                at() < (plan_->realtime ? 0.5 : 2.0)) return;
            if (previewState == PreviewIdle && !checkpointDue && !passDue && (state.passPictures || nextPreview < 0 || at() < nextPreview)) return;
            // The passes a copy of the film asked for now holds: those complete; under full launches, with every sample put out
            // handed to the card, all of them, for it goes behind the running launch (a sample whose fine texture has yet to
            // come is in it as first rendered, a level coarser, where the pass itself waits for it to be rendered again).
            const U32 holds = state.inOrder() && grid.empty() ? state.generated : state.retired;
            // Beside the feeder: nothing to show until it is a pass more. (Where the last picture was made so, or all are: Rhea's.)
            if (previewState == PreviewIdle && picturesAside && (previewOfAov || watch->tick) && !checkpointDue && !passDue && holds <= asidePasses &&
                (state.retired < state.regionalPasses || at() < asideAt + 0.25))
                return;
            if (previewState == PreviewIdle) {
                previewOfAov = shown && watch->previewAov && watch->previewResult && watch->previewAov();
                checkpointNow = checkpointDue;
                passPicture = passDue, passesPictured = state.retired;
                asidePasses = holds, asideAt = at();
                whole_.store(asidePasses, std::memory_order_release);
            }
            if (previewState == PreviewIdle && useGpu) {
                copiesProvisional = partial && result.provisional && !previewOfAov;
                gpu_->downloadPreview(previewOfAov || checkpointNow, checkpointNow, copiesProvisional);
                previewState = PreviewCopying;
                copyAsked = at();
                return;
            }
            if (previewState == PreviewCopying && !gpu_->previewReady()) return;
            const double makingFrom = at();
            if (useGpu) result.pictureCopySeconds += makingFrom - copyAsked;
            // The processor has added no sample to this frame yet: its film, zero, is not read.
            const bool cardAlone = useGpu && !touched && !cpuLane.counters.samples.load() && !cpuLane.counters.refined.load();
            // A stop asked for meanwhile: this picture, a quarter of a second's work with its outputs, is not made.
            if (!checkpointNow && o.abandonOnCancel && watch && watch->stop && watch->stop()) return;
            if (picturesAside && previewOfAov && !checkpointNow) {
                pictured_.store(passPicture ? passesPictured : NotPictured, std::memory_order_release);
                previewState = PreviewAside;
                aside.give();
                return;
            }
            if (previewOfAov || checkpointNow) {
                if (useGpu) addCardAovs(film);
                RenderResult saved;  // a checkpoint's is handed over with all it holds
                RenderResult& sofar = checkpointNow ? saved : room.result;
                const U64 seen = snapshotResult(film, sofar, adaptive, useGpu ? gpu_ : nullptr, checkpointNow,
                                                !checkpointNow && o.abandonOnCancel && watch && watch->stop ? &watch->stop : nullptr,
                                                checkpointNow ? nullptr : &room.scratch, cardAlone && !checkpointNow);
                if (!checkpointNow && o.abandonOnCancel && watch && watch->stop && watch->stop()) return;
                const bool empty = !seen && !passPicture;  // no sample in yet: no picture (it was black, over the one before)
                if (previewOfAov && !empty) {
                    result.pictureSeconds += at() - makingFrom;
                    pictured_.store(passPicture ? passesPictured : NotPictured, std::memory_order_release);
                    watch->previewResult(sofar, std::min(1.0, double(seen) / plannedSamples));
                    pictured_.store(NotPictured, std::memory_order_release);
                    ++result.pictures;
                    result.pictureToldSeconds += at() - makingFrom;
                    if (passPicture) state.pictured = std::max(state.pictured, passesPictured), passPicture = false;
                }
                if (checkpointNow) {
                    watch->checkpoint(std::move(sofar));
                    nextCheckpoint = at() + watch->checkpointSeconds;
                    checkpointNow = false;
                }
                if (previewOfAov) {
                    previewState = PreviewIdle;
                    // An output's pictures are slower to make: at most two a second, but realtime's (denoised) as they come.
                    nextPreview = at() + (empty ? 0.005 : plan_->realtime ? watch->previewSeconds : std::max(watch->previewSeconds, 0.5));
                    return;
                }
            }
            previewRgb.resize(size_t(plan_->width) * plan_->height * 3);
            covered.resize(size_t(plan_->width) * plan_->height);
            const U64 seen = film.preview(previewRgb.data(), useGpu ? gpu_->sums() : nullptr, useGpu ? gpu_->counts() : nullptr,
                                          copiesProvisional ? gpu_->provSums() : nullptr, copiesProvisional ? gpu_->provCounts() : nullptr, covered.data(), cardAlone);
            // No sample in yet: no picture, here either.
            if (shown && !seen && !passPicture) {
                previewState = PreviewIdle;
                nextPreview = at() + 0.005;
                return;
            }
            if (o.important && !adaptive && !draining && at() >= nextScore) {
                grid.setScores(cellScores(previewRgb, covered, gridOptions.cellSize));
                nextScore = at() + 1.0;
            }
            previewState = PreviewIdle;
            if (!shown) {
                nextPreview = at() + 1.0;
                return;
            }
            // An adaptive frame stops short of its most samples: its share is its passes done, where the host knows them.
            double fraction = std::min(1.0, double(seen) / plannedSamples);
            if (adaptive && !state.chain && !state.passes.empty())
                fraction = std::max(fraction, double(state.retired) / double(state.passes.size()));
            // A frame by sampling generations runs for uniform's time: its share of it, once the seed has priced it.
            if (plan_->sampleBudget && plan_->budgetBySamples) fraction = std::min(1.0, double(seen) / double(plan_->sampleBudget));
            else if (plan_->sampleBudget && state.budgetSeconds > 0) fraction = std::min(1.0, state.at() / state.budgetSeconds);
            if (o.samplesMost > 0) fraction = std::min(1.0, (samplesBefore + state.spent) / o.samplesMost);
            if (!joinColours(previewRgb.data(), 3, covered.data(), true, room.levels, room.scratch.colours)) fillUncovered(previewRgb, covered, plan_->width, plan_->height, room.levels);
            result.pictureSeconds += at() - makingFrom;
            pictured_.store(passPicture ? passesPictured : NotPictured, std::memory_order_release);
            watch->preview(previewRgb, plan_->width, plan_->height, fraction);
            pictured_.store(NotPictured, std::memory_order_release);
            ++result.pictures;
            result.pictureToldSeconds += at() - makingFrom;
            if (passPicture) state.pictured = std::max(state.pictured, passesPictured), passPicture = false;
            nextPreview = at() + watch->previewSeconds;
        };

        double gpuRate = 0;  // samples a second, timed on the device, smoothed
        double lastLaunchSeconds = 0;  // the last launch collected: its time on the card and its samples (a cut's report)
        U64 lastLaunchSamples = 0;
        U64 queuedSamples = 0, stalls = 0, lastParked = 0;
        // The GPU's cellular workers, each in its cell (async_grid.h choose): a launch's share each.
        const bool full = state.fullLaunches = o.fullLaunches && useGpu && adaptive && plan_->realtime && !chainFrame && gpu_->followers().empty();
        // Texture tiles still on the disk are read beside the frame (GpuLane::landHeld), a level coarser shown meanwhile, and the
        // samples that wanted them rendered again as they come. Waited for before each launch, the first second's of a large
        // picture held the card and the picture until the last of them was there.
        const bool beside = full || (partial && GpuLane::tilesBeside() > 1);
        if (useGpu) gpu_->tilesAsTheyCome(beside, !full);
        std::vector<U32> gpuCells(useGpu ? std::max(1u, o.gpuWorkers) : 0u, ~0u);
        for (U32 w = 0; w < gpuCells.size(); ++w) gpuCells[w] = grid.seed(Device::Gpu, w, U32(gpuCells.size()));
        std::vector<Chunk> claim;
        std::vector<U64> cellSamples(grid.cellCount(), 0);  // the GPU's claims, for the ownership accounting
        // The other graphics cards (multi_device.h): their rates, queued samples and cellular workers' cells.
        struct Card {
            GpuLane* lane;
            double rate = 0;
            U64 queued = 0;
            std::vector<U32> cells;
            U32 salt = 0;
        };
        std::vector<Card> cards;
        if (useGpu)
            for (const auto& f : gpu_->followers()) {
                Card card{f.get()};
                const U32 k = U32(cards.size() + 1), workers = U32(gpuCells.size());
                card.salt = k * workers;
                for (U32 w = 0; w < workers; ++w) card.cells.push_back(grid.seed(Device::Gpu, card.salt + w, (U32(gpu_->followers().size()) + 1) * workers));
                cards.push_back(std::move(card));
            }
        auto cardsQuiet = [&] {
            for (const Card& card : cards)
                if (card.lane->inFlight() || card.lane->parkedOutstanding()) return false;
            return true;
        };
        // Resumable checkpoints (Watch::resumable), in a frame by sampling generations: when the next is due, and the save.
        const bool resumable = adaptive && state.cellular && watch && watch->resumable && watch->resumableSeconds > 0;
        double nextResumable = resumable ? watch->resumableSeconds : -1;
        bool drainAfterSave = false;  // a drain asked for: the save first, at the next boundary
        // A drain ends in a moment, whatever is still out (a stop by hand; the kit gives up on one after 16 s and ends the
        // process): past drainBy, provisional samples are taken as they stand (a coarser texture level's), parked ones
        // dropped, and a save not yet reached let go. The texture tiles a drain waited for could take far longer.
        double drainBy = -1;
        const double drainSeconds = [] {
            const char* v = std::getenv("XPU2_SESSION_DRAIN_SECONDS");
            const double s = v ? std::atof(v) : 0.0;
            return s > 0 ? s : 2.0;
        }();
        auto saveResumable = [&](Adaptive& s) {
            auto keep = std::make_shared<ResumeState>();
            if (useGpu) {
                gpu_->downloadFilm();
                while (!gpu_->filmReady()) std::this_thread::yield();
                addCardAovs(film);
            }
            std::vector<double> heat;
            film.snapshot(keep->sums, keep->counts, keep->odd, keep->aovRaw, keep->aovDepths, heat);
            const aov::Tables& t = film.aovTables();
            const size_t pixels = size_t(plan_->width) * plan_->height;
            if (useGpu)
                for (size_t p = 0; p < pixels; ++p) {
                    keep->counts[p] += gpu_->counts()[p];
                    for (int c = 0; c < 4; ++c) {
                        keep->sums[p * 4 + c] += gpu_->sums()[p * 4 + c];
                        if (gpu_->odd()) keep->odd[p * 4 + c] += gpu_->odd()[p * 4 + c];
                    }
                    if (t.channels && gpu_->aovs())
                        mergeAovPixel(t, keep->aovRaw.data() + p * t.channels, keep->aovDepths.data() + p * t.closestCount,
                                      gpu_->aovs() + p * t.channels, gpu_->aovDepths() ? gpu_->aovDepths() + p * t.closestCount : keep->aovDepths.data() + p * t.closestCount);
                }
            if (!film.crypto().empty()) {
                keep->crypto = std::make_shared<aov::CryptoBuffer>();
                film.snapshotCrypto(*keep->crypto);
                if (useGpu) gpu_->mergeCrypto(*keep->crypto);
            }
            keep->generated = s.generated;
            keep->spent = s.spent;
            keep->budgetSeconds = s.budgetSeconds;
            keep->elapsed = s.at();
            keep->stop = s.stop;
            keep->planned = s.planned;
            keep->expected = s.expected;
            keep->trace = s.trace;
            keep->cells = s.cells.save();
            RenderResult sofar;
            snapshotResult(film, sofar, adaptive, useGpu ? gpu_ : nullptr, true);
            watch->resumable(std::move(keep), std::move(sofar));
        };
        // Partial shading: the provisional samples a launch renders again, and a guard against a cache too small for
        // them (the queue no lower over many launches that took them whether or not their tiles had landed).
        std::vector<Refine> refineBatch(partial ? GpuLane::RefineInCapacity : 0);
        std::vector<Refine> made;
        // The pixels of the provisional samples the GPU's queued launches render again, oldest first: each launch's are
        // counted off where they wait (HandoffTiles) once it completes, as its Completion's refinesRun says.
        std::deque<U32> refinesOut;
        size_t refineLow = ~size_t(0);
        U32 refineStalls = 0;
        std::string failure;
        double looked = at();
        // What each second went to (GpuLane::tileLog): on the card, on texture tiles, and what became of the samples.
        struct { double next = 1, card = 0, tiles = 0; U64 launches = 0, made = 0, again = 0, processor = 0; } told;
        if (useGpu) told.tiles = gpu_->tileSeconds();
        double cardSeconds = 0;
        auto tellSecond = [&] {
            const U64 processor = cpuLane.counters.refined.load();
            std::printf("MoonRay XPU2: %4.0f s: %llu launches, %.2f s on the card, %.2f s for tiles; provisional samples: %.2f M made, %.2f M "
                        "rendered again on the card, %.2f M on the processor, %.2f M waiting; tiles: %zu on the card so far, %zu asked for\n",
                        told.next, (unsigned long long)(result.launches - told.launches), cardSeconds - told.card, gpu_->tileSeconds() - told.tiles,
                        double(result.provisional - told.made) * 1e-6, double(result.refinedGpu - told.again) * 1e-6,
                        double(processor - told.processor) * 1e-6, double(refines.size()) * 1e-6, gpu_->fineLoaded(), gpu_->tilesAsked());
            std::fflush(stdout);
            told = {std::floor(at()) + 1, cardSeconds, gpu_->tileSeconds(), result.launches, result.provisional, result.refinedGpu, processor};
        };
        while (failure.empty()) {
            if (useGpu && GpuLane::tileLog() && at() >= told.next) tellSecond();
            if (watch) {
                if (watch->stop && watch->stop()) {
                    result.stopHeardSeconds = at() - looked;
                    cancelled = true;
                    break;
                }
                looked = at();
                // With resumable checkpoints, a drain first finishes the generations out and saves there (below), so that the
                // render can be taken up from where it was stopped; then it drains.
                if (!draining && !drainAfterSave && watch->drain && watch->drain()) {
                    // Covering the picture first (coverOnDrain): not where the pass chain runs on the device, nor in a
                    // frame taken up from a save, whose film has every pixel sampled already.
                    const bool cover = o.coverOnDrain && !chainFrame && !o.resumeFrom && !goesOn && o.only.empty();
                    if (resumable && !state.chain && !state.finished(useGpu ? gpu_ : nullptr)) {
                        drainAfterSave = true;
                        state.hold = true;
                        drainBy = at() + 3.0 * drainSeconds;  // the save it waits for lets the render be taken up
                    } else if (!partial && !cover) {
                        drained = true;
                        break;
                    } else {
                        draining = true;
                        if (cover) grid.cover();
                        else grid.close();
                        drainBy = at() + drainSeconds;
                    }
                }
                if (drainBy >= 0 && at() >= drainBy) {
                    drained = true;
                    break;
                }
            }
            const bool held = watch && watch->hold && !draining && watch->hold();
            cpuLane.hold(held);
            if (held && useGpu && failure.empty()) {  // the cards left to Modo at once, not at the launch's end
                gpu_->leaveOff();
                for (Card& card : cards) card.lane->use(), card.lane->leaveOff();
                if (!cards.empty()) gpu_->use();
            }
            if (!held) preview();
            if (picturesAside && watch->turn && !held) watch->turn();
            if (picturesAside && aside.failed()) failure = aside.failure();
            if (useGpu) {
                Completion c;
                while (gpu_->poll(c)) {
                    // The samples the launch deferred: the CPU lane renders them whole, before new chunks.
                    {
                        std::vector<Parked> deferred;
                        gpu_->takeDeferred(deferred);
                        if (!deferred.empty()) {
                            std::vector<Retry> moved(deferred.size());
                            const U32 tilesX = (plan_->width + TileSize - 1) / TileSize;
                            for (size_t k = 0; k < deferred.size(); ++k) {
                                moved[k] = Retry{deferred[k].pixel, deferred[k].index, deferred[k].pass};
                                const U32 x = deferred[k].pixel % plan_->width, y = deferred[k].pixel / plan_->width;
                                grid.deferredToCpu((y / TileSize) * tilesX + x / TileSize);
                                handoff_.handed(HandoffTiles::Deferred, deferred[k].pixel);
                            }
                            retries.push(moved.data(), moved.size());
                            result.deferred += deferred.size();
                        }
                    }
                    // The provisional samples it made: for the CPU lane, or the GPU once their tiles have landed.
                    if (partial) {
                        made.clear();
                        gpu_->takeRefines(made);
                        for (const Refine& m : made) handoff_.handed(HandoffTiles::Provisional, m.pixel);
                        refines.push(made.data(), made.size());
                        result.provisional += made.size();
                        result.refinedGpu += c.refinesRun;
                        // Those it rendered again (counted after the ones it made again, so a tile still provisional
                        // never reads as done in between).
                        for (U64 k = 0; k < c.refinesRun && !refinesOut.empty(); ++k) {
                            handoff_.rendered(HandoffTiles::Provisional, refinesOut.front());
                            refinesOut.pop_front();
                        }
                    }
                    queuedSamples -= std::min(queuedSamples, c.samples);
                    lastLaunchSeconds = c.deviceSeconds;
                    lastLaunchSamples = c.samples;
                    cardSeconds += c.deviceSeconds;
                    // Every launch's rate, kept across frames for realtime's launch sizes (launchSize). (None of one that left off.)
                    if (c.deviceSeconds > 0 && c.samples > 0 && !c.left) gpu_->noteRate(double(c.samples + c.parkedRun + c.refinesRun) / c.deviceSeconds);
                    // Launches too small to keep the GPU full understate its rate.
                    if (c.deviceSeconds > 0 && c.samples >= U64(gpu_->launchThreads()) && !c.left) {
                        const double rate = double(c.samples + c.parkedRun + c.refinesRun) / c.deviceSeconds;
                        gpuRate = gpuRate ? 0.7 * gpuRate + 0.3 * rate : rate;
                    }
                    if (c.errors) failure = "GPU sample failure; whole epoch must use fallback";
                    result.timeline.lastGpuCompletion = at();
                    if (result.launches < result.launchTrace.size()) {
                        auto& l = result.launchTrace[result.launches];
                        l.collected = at();
                        l.deviceSeconds = c.deviceSeconds;
                        l.parked = c.parkedRun;
                    }
                    ++result.launches;
                    result.parkedRun += c.parkedRun;
                }
                landed();
                // What a launch left off at a hold goes first.
                while (!held && failure.empty() && gpu_->leftOff() && gpu_->ready()) {
                    const U64 again = gpu_->goOn();
                    queuedSamples += again;
                    result.launchTrace.push_back({at(), -1, 0, 0, 0, 0, 0, 0, again});
                }
                // Full launches: the card free, the passes its last launch completed are told, the copy for their picture goes
                // first, and the next passes open.
                if (full && !held && !draining && failure.empty() && !gpu_->inFlight()) {
                    state.advance(grid, film, gpu_, *pool_);
                    preview();
                    state.open(grid, gpu_, 0.75 * gpu_->fullLaunch());
                }
                // The rights of passage weigh the lanes' rates (async_grid.h passage).
                {
                    const double elapsed = at();
                    const unsigned workers = std::max(1u, cpuLane.threads());
                    double cardsRate = gpuRate;
                    for (const Card& card : cards) cardsRate += card.rate;
                    grid.setRates(cardsRate, elapsed > 0.05 && cpuLane.threads() ? double(cpuLane.counters.samples.load()) / elapsed / workers : 0.0,
                                  workers, o.windowMs / 1000.0);
                }
                // A frame cut short on a stop holds one launch out, not two: a launch queued behind the running one begins
                // before the cut's write reaches its counters (cutShort), its threads each with a sample in hand.
                while (!held && failure.empty() && gpu_->ready() && !((o.cutShortOnCancel || (full && state.inOrder())) && gpu_->inFlight())) {
                    const double claimStart = at();
                    // Provisional samples whose tiles have landed go back to the GPU first; with no chunk left and
                    // nothing in flight, any (their tiles are asked for again), so the frame never waits on the CPU.
                    U32 refineCount = 0;
                    if (partial && refines.size()) {
                        const bool alone = grid.empty() && !gpu_->inFlight();
                        // Never waiting for the disk (beside), so that a stop is seen at once: with nothing else to launch, this
                        // comes back until more tiles are in.
                        bool allIn = true;
                        if (beside) allIn = gpu_->landHeld();
                        else gpu_->landTiles();
                        const bool any = alone && allIn;
                        refineCount = U32(refines.take([&](U32 tile) { return any || gpu_->tileResident(tile); }, refineBatch.data(),
                                                       refineBatch.size(), size_t(4) * refineBatch.size()));
                        if (alone && !refineCount) break;
                        if (any && refineCount) {
                            const size_t left = refines.size() + refineCount;
                            if (left < refineLow) {
                                refineLow = left;
                                refineStalls = 0;
                            } else if (++refineStalls > 512) {
                                failure = "Fine-detail cache cannot hold the provisional samples' working set; use fallback";
                            }
                        }
                    }
                    // The first sample's passes over the whole view (firstLevel): a chunk holds 4 to 48 of a tile's 64 pixel samples,
                    // which the launch is sized by.
                    // A regional seed's passes: a chunk holds what its pass gives a pixel, up to samplesPerChunk. Taken for that many,
                    // launches went out 2.5 to 4 times too small, the card's threads mostly idle (the user's Cobra, 2026-12-23).
                    const double realtimeItems = !adaptive ? 0.0 : state.coarse() ? state.coarseItems() : state.regionalItems(gridOptions.samplesPerChunk);
                    // An adaptive render's launch is counted in samples as its chunks are claimed: one of the first pass holds a
                    // quarter of a later one's, one of a coarse start four (firstLevel). Sized in chunks as though each held as many,
                    // the first pass's launches had half a sample for each of the card's threads.
                    const bool counted = !plan_->realtime && adaptive;
                    const U64 most = !counted ? ~0ull
                                              : std::min<U64>(std::max<U64>(U64(gpuRate * o.windowMs / 1000.0), U64(gpu_->launchThreads()) * launchEach()),
                                                              gpu_->sampleRoom(refineCount));
                    const U32 want = std::min(launchSize(o, grid, gpuRate, cpuLane, queuedSamples, start, realtimeItems, nullptr, full && state.inOrder(), counted),
                                              counted ? (most ? ~0u : 0u) : gpu_->chunkRoom(refineCount));
                    claim.resize(want);
                    U32 got = 0;
                    if (want) {
                        // The GPU's cellular workers take the launch's shares, each from its cell, moving by the cellular
                        // rules where that cell has nothing more it may take now.
                        const U32 share = (want + U32(gpuCells.size()) - 1) / U32(gpuCells.size());
                        const U64 mostEach = counted ? (most + gpuCells.size() - 1) / gpuCells.size() : ~0ull;
                        for (U32 w = 0; w < gpuCells.size() && got < want; ++w) {
                            U64 taken = 0;
                            for (U32 need = std::min(share, want - got), moves = 0; need && moves < (counted ? 1024u : 8u) && taken < mostEach; ++moves) {
                                const U32 cell = grid.choose(Device::Gpu, gpuCells[w], w);
                                if (cell == ~0u) break;
                                gpuCells[w] = cell;
                                const U32 n = grid.claim(cell, counted ? std::min(need, 8u) : need, claim.data() + got, Device::Gpu);
                                if (n && grid.owner(cell) != Device::Gpu) result.gpuStolenChunks += n;
                                if (counted)
                                    for (U32 i = got; i < got + n; ++i)
                                        taken += U64(__builtin_popcountll(state.tables.masks[chunkPass(claim[i]) % PassSlots][claim[i].tile])) * claim[i].count;
                                got += n;
                                need -= n;
                            }
                        }
                        if (got) grid.gpuClaimed();
                    }
                    const double accountStart = at();
                    // Each chunk's samples: its tile's pixels in the image (an adaptive
                    // pass's mask holds only those) times its sample count.
                    U64 launchSamples = 0;
                    for (U32 i = 0; i < got; ++i) {
                        const Chunk& k = claim[i];
                        const U64 pixels = adaptive ? U64(__builtin_popcountll(state.tables.masks[chunkPass(k) % PassSlots][k.tile]))
                                                    : grid.tilePixels(k.tile);
                        cellSamples[k.cell] += pixels * k.count;
                        launchSamples += pixels * k.count;
                    }
                    for (U32 c = 0; c < cellSamples.size(); ++c)
                        if (cellSamples[c]) {
                            grid.rendered(c, Device::Gpu, cellSamples[c]);
                            cellSamples[c] = 0;
                        }
                    const double launchStart = at();
                    if (!gpu_->launch(claim.data(), got, refineBatch.data(), refineCount, launchSamples)) break;
                    for (U32 k = 0; k < refineCount; ++k) refinesOut.push_back(refineBatch[k].pixel);
                    // (A coarse start is everywhere at once: no cell of it is outlined.)
                    flights(claim.data(), counted && state.coarse() ? 0 : got);
                    if (result.timeline.firstLaunch < 0) result.timeline.firstLaunch = at();
                    result.launchTrace.push_back({at(), -1, 0, accountStart - claimStart, launchStart - accountStart,
                                                  at() - launchStart, got, 0, launchSamples});
                    if (adaptive && got && grid.empty()) state.trace[state.generated - 1].launched = state.at();
                    queuedSamples += launchSamples;
                    // A parked queue that does not shrink across many launches means
                    // the cache cannot hold what the samples need.
                    if (!got && !refineCount && gpu_->parkedOutstanding() >= lastParked && ++stalls > 256)
                        failure = "Fine-detail cache cannot hold the working set; use fallback";
                    lastParked = gpu_->parkedOutstanding();
                }

            // The multi-device extension (multi_device.h): each other graphics card is fed as the first is, from the same
            // grid, each in its own context; its deferred samples go to the CPU lane as the first card's do.
            for (Card& card : cards) {
                if (!failure.empty()) break;
                GpuLane& g = *card.lane;
                g.use();
                Completion c;
                while (g.poll(c)) {
                    std::vector<Parked> deferred;
                    g.takeDeferred(deferred);
                    if (!deferred.empty()) {
                        std::vector<Retry> moved(deferred.size());
                        const U32 tilesX = (plan_->width + TileSize - 1) / TileSize;
                        for (size_t k = 0; k < deferred.size(); ++k) {
                            moved[k] = Retry{deferred[k].pixel, deferred[k].index, deferred[k].pass};
                            const U32 x = deferred[k].pixel % plan_->width, y = deferred[k].pixel / plan_->width;
                            grid.deferredToCpu((y / TileSize) * tilesX + x / TileSize);
                            handoff_.handed(HandoffTiles::Deferred, deferred[k].pixel);
                        }
                        retries.push(moved.data(), moved.size());
                        result.deferred += deferred.size();
                    }
                    card.queued -= std::min(card.queued, c.samples);
                    if (c.deviceSeconds > 0 && c.samples > 0 && !c.left) g.noteRate(double(c.samples + c.parkedRun) / c.deviceSeconds);
                    if (c.deviceSeconds > 0 && c.samples >= U64(g.launchThreads()) && !c.left) {
                        const double rate = double(c.samples + c.parkedRun) / c.deviceSeconds;
                        card.rate = card.rate ? 0.7 * card.rate + 0.3 * rate : rate;
                    }
                    if (c.errors) failure = "GPU sample failure on card " + std::to_string(g.card()) + "; whole epoch must use fallback";
                    result.parkedRun += c.parkedRun;
                    ++result.cardLaunches;
                }
                while (!held && failure.empty() && g.leftOff() && g.ready()) card.queued += g.goOn();
                while (!held && failure.empty() && g.ready()) {
                    const double realtimeItems = !adaptive ? 0.0 : state.coarse() ? state.coarseItems() : state.regionalItems(gridOptions.samplesPerChunk);
                    const U32 want = std::min(launchSize(o, grid, card.rate, cpuLane, card.queued, start, realtimeItems, &g), g.chunkRoom(0));
                    claim.resize(want);
                    U32 got = 0;
                    if (want) {
                        const U32 share = (want + U32(card.cells.size()) - 1) / U32(card.cells.size());
                        for (U32 w = 0; w < card.cells.size() && got < want; ++w)
                            for (U32 need = std::min(share, want - got), moves = 0; need && moves < 8; ++moves) {
                                const U32 cell = grid.choose(Device::Gpu, card.cells[w], card.salt + w);
                                if (cell == ~0u) break;
                                card.cells[w] = cell;
                                const U32 n = grid.claim(cell, need, claim.data() + got, Device::Gpu);
                                if (n && grid.owner(cell) != Device::Gpu) result.gpuStolenChunks += n;
                                got += n;
                                need -= n;
                            }
                        if (got) grid.gpuClaimed();
                    }
                    U64 launchSamples = 0;
                    for (U32 i = 0; i < got; ++i) {
                        const Chunk& k = claim[i];
                        const U64 pixels = adaptive ? U64(__builtin_popcountll(state.tables.masks[chunkPass(k) % PassSlots][k.tile]))
                                                    : grid.tilePixels(k.tile);
                        cellSamples[k.cell] += pixels * k.count;
                        launchSamples += pixels * k.count;
                    }
                    for (U32 cell = 0; cell < cellSamples.size(); ++cell)
                        if (cellSamples[cell]) {
                            grid.rendered(cell, Device::Gpu, cellSamples[cell]);
                            cellSamples[cell] = 0;
                        }
                    if (!g.launch(claim.data(), got, nullptr, 0, launchSamples)) break;
                    card.queued += launchSamples;
                }
            }
            if (!cards.empty()) gpu_->use();
            }
            if (cpuLane.counters.failures.load()) {
                failure = cpuLane.failure();
                if (failure.empty()) {
                    // Which sample: its status (1 a texture miss, 2 an error, 4 deferred) and pixel.
                    const U64 first = cpuLane.counters.firstFailure.load();
                    char where[96] = "";
                    if (first != ~0ull)
                        std::snprintf(where, sizeof where, " (status %u at pixel %u, %u)", U32(first >> 32), U32(first) % plan_->width,
                                      U32(first) / plan_->width);
                    failure = std::string("CPU sample failure") + where + "; whole epoch must use fallback";
                }
            }
            if (adaptive && !draining && !held) {
                const U64 before = useGpu ? gpu_->launchCount() : 0;
                state.advance(grid, film, useGpu ? gpu_ : nullptr, *pool_);
                if (useGpu) landed();
                if (state.chain && gpu_->launchCount() > before) {  // the pass chain went out: one flight
                    if (result.timeline.firstLaunch < 0) result.timeline.firstLaunch = at();
                    result.launchTrace.push_back({at(), -1, 0, 0, 0, 0, 0, 0, 0});
                }
            }
            // A resumable checkpoint: once one is due no new generation goes out; when every one out has completed and been
            // evaluated and nothing is in flight, the films are saved as they stand with where the generations stood.
            if (resumable && !draining && !state.chain) {
                if (!state.hold && at() >= nextResumable) state.hold = true;
                if (state.hold && previewState == PreviewIdle && grid.empty() && state.atBoundary() &&
                    cpuLane.idle() == cpuLane.threads() && !retries.size() && !refines.size() &&
                    (!useGpu || (gpu_->inFlight() == 0 && gpu_->parkedOutstanding() == 0 && cardsQuiet()))) {
                    const bool finishing = state.finished(useGpu ? gpu_ : nullptr);
                    if (!finishing) saveResumable(state);
                    if (drainAfterSave && !finishing) {  // a stop: saved where it stands, the frame ends with what it has
                        drained = true;
                        break;
                    }
                    state.hold = false;
                    nextResumable = at() + watch->resumableSeconds;
                }
            }
            const bool empty = grid.empty() && (draining || !adaptive || state.finished(useGpu ? gpu_ : nullptr));
            if (empty && result.timeline.gridEmpty < 0) result.timeline.gridEmpty = at();
            const bool cpuQuiet = cpuLane.idle() == cpuLane.threads() && !retries.size() && !refines.size();
            if (empty && cpuQuiet && result.timeline.cpuDone < 0) result.timeline.cpuDone = at();
            const bool gpuQuiet = !useGpu || (gpu_->inFlight() == 0 && gpu_->parkedOutstanding() == 0 && cardsQuiet());
            if (empty && gpuQuiet && cpuQuiet) {
                drained = draining;
                break;
            }
            // The feeder polls: on its own core it never sleeps; otherwise a short sleep.
            if (useGpu && (o.reserveFeederCore || !useCpu) && !held) std::this_thread::yield();
            else Sleep(1);
        }
        // Stopped or drained: no more work is handed out; the workers' chunks in hand and the GPU's queued
        // launches finish (their parked samples are dropped).
        const double stopBegan = at();
        if (cancelled && failure.empty() && useGpu && (o.abandonOnCancel ? o.cutOnAbandon : o.cutShortOnCancel || o.cutOnCancel)) {
            gpu_->cutShort();
            for (Card& card : cards) {
                card.lane->use();
                card.lane->cutShort();
            }
            if (!cards.empty()) gpu_->use();
        }
        if (!failure.empty() || cancelled || drained) cpuLane.cancel();
        aside.end();  // the picture in hand left: the frame's own comes, or none
        cpuLane.finish();
        cpuLane.waitParked();  // the frame's grid and film outlive every worker's use
        result.stopCpuSeconds = at() - stopBegan;
        if (!failure.empty()) {
            result.failed = true;
            result.error = failure;
            return result;
        }
        if ((cancelled || drained) && useGpu && !(cancelled && o.abandonOnCancel)) {
            Completion c;
            const bool cut = cancelled && o.cutShortOnCancel;
            while (gpu_->inFlight())
                if (!gpu_->poll(c)) std::this_thread::yield();
                else if (cut && !plan_->realtime) {  // (a drag's every step)
                    std::printf("MoonRay XPU2: a launch cut short: %.2f s on the card, out %.2f s after the stop (the one before it: %.2f s for %llu samples)\n",
                                c.deviceSeconds, at() - stopBegan, lastLaunchSeconds, (unsigned long long)lastLaunchSamples);
                    std::fflush(stdout);
                }
            for (Card& card : cards) {
                card.lane->use();
                while (card.lane->inFlight())
                    if (!card.lane->poll(c)) std::this_thread::yield();
            }
            if (!cards.empty()) gpu_->use();
            result.stopGpuSeconds = at() - stopBegan - result.stopCpuSeconds;
        }
        if (cancelled) {
            result.cancelled = true;
            result.seconds = at();
            // The frame's report as far as it went (the session's summary line read 0 samples a second and no tiles).
            result.gpuItemsPerSecond = gpuRate;
            if (useGpu) {
                result.fineLoaded = gpu_->fineLoaded();
                result.fineEvicted = gpu_->fineEvicted();
            }
            return result;
        }
        result.drained = drained;
        if (useGpu) {
            gpu_->downloadFilm();
            while (!gpu_->filmReady()) std::this_thread::yield();
            addCardAovs(film);
            result.timeline.filmLanded = at();
        }
        result.seconds = std::chrono::duration<double>(Clock::now() - start).count();

        result.refinedCpu = cpuLane.counters.refined.load();
        // Merge and audit: every pixel has exactly the samples planned for it, spp
        // in a uniform frame (ACC-07), and no provisional sample is left.
        const size_t pixels = size_t(plan_->width) * plan_->height;
        result.rgba.resize(pixels * 4);
        result.counts.resize(pixels);
        if (adaptive || halves) result.odd.resize(pixels * 4);
        const auto& hs = film.sums();
        const auto& hc = film.counts();
        U64 planned = 0;
        // A camera that may make no ray for a sample (camera_core.h's CameraResult::None: a fisheye's corners, a bake
        // camera's texels no face covers) leaves a pixel fewer samples than planned, none at all where it never makes
        // one; pixels outside the sub viewport take none.
        const bool dropsRays = plan_->camera.type == surface::CameraFisheye || plan_->camera.type == surface::CameraBake;
        const int* view = frameView;
        // A stopped frame's odd half (the kit works a picture's noise out from it). A pixel's samples after its first go out in
        // ranges of an even number, so that every second one that landed is in it, whichever ranges the stop let go of. A pixel
        // that lacks single samples (dropped where they waited for a texture's tile) or has provisional ones is given halves that
        // agree, and a picture with more than one such in ten none at all, as if the half had not been asked for.
        size_t halved = 0, unknown = 0;
        result.shareFrom = band_.first, result.shareTo = band_.second;
        for (size_t i = band_.first; i < band_.second; ++i) {
            double provisional[4] = {0, 0, 0, 0};
            const U32 left = partial ? film.provisional(i, gpu_->provSums(), gpu_->provCounts(), provisional) : 0u;
            if (left && !drained) {
                result.failed = true;
                result.error = "Provisional samples left at pixel " + std::to_string(i) + ": " + std::to_string(left);
                return result;
            }
            const U32 gc = (useGpu ? gpu_->counts()[i] : 0) + left, count = hc[i] + gc;
            const int px = int(i % plan_->width), py = int(i / plan_->width);
            const bool inView = px >= view[0] && py >= view[1] && px < view[2] && py < view[3];
            const U32 pixelSpp = plan_->pixelSamples.empty() ? plan_->spp : plan_->pixelSamples[i];
            const U32 shareSpp = !share ? pixelSpp
                                 : pixelSpp <= o.sampleFirst ? 0u
                                                             : std::min(o.sampleCount, pixelSpp - o.sampleFirst);
            const U32 expected = !inView ? 0u : !adaptive ? shareSpp : state.chain ? gpu_->chainPlanned()[i] : state.planned[i];
            result.counts[i] = count;
            planned += expected;
            // A drained frame has what it got: the mean of its samples, black where none landed.
            if (drained) {
                for (int c = 0; c < 4; ++c)
                    result.rgba[i * 4 + c] = count ? float((hs[i * 4 + c] + (useGpu ? gpu_->sums()[i * 4 + c] : 0.0) + provisional[c]) / count) : 0.0f;
                if (count > 1 && !result.odd.empty()) {
                    const bool known = !left && count % 2 == expected % 2;
                    ++halved, unknown += known ? 0 : 1;
                    for (int c = 0; c < 4; ++c)
                        result.odd[i * 4 + c] = known ? float((film.odd()[i * 4 + c] + (useGpu ? gpu_->odd()[i * 4 + c] : 0.0)) / count)
                                                      : result.rgba[i * 4 + c] * (float(count / 2) / float(count));
                }
                result.cpuSamples += hc[i];
                result.gpuSamples += gc;
                continue;
            }
            // A pixel planned no sample (a per-pixel count of 0, which no plan of XPU2's own makes: the pixel sample map
            // gives every pixel one at least) may take none: the Bregman engine's probe frames (bregman/DESIGN.md).
            if (dropsRays ? count > expected : count != expected || (inView && !count && expected)) {
                result.failed = true;
                result.error = "Sample audit failure at pixel " + std::to_string(i) + ": " + std::to_string(count);
                return result;
            }
            for (int c = 0; c < 4; ++c) {
                const double sum = hs[i * 4 + c] + (useGpu ? gpu_->sums()[i * 4 + c] : 0.0);
                result.rgba[i * 4 + c] = count ? float(sum / count) : 0.0f;
                if (adaptive || halves)
                    result.odd[i * 4 + c] = count ? float((film.odd()[i * 4 + c] + (useGpu ? gpu_->odd()[i * 4 + c] : 0.0)) / count) : 0.0f;
            }
            result.cpuSamples += hc[i];
            result.gpuSamples += gc;
        }
        if (unknown * 10 > halved) std::fill(result.odd.begin(), result.odd.end(), 0.0f);
        if (plan_->realtime) {
            std::vector<PictureLevel> levels;
            std::vector<unsigned char> there;
            joinColours(result.rgba.data(), 4, result.counts.data(), false, levels, there);
        }
        resolveAovs(film, result, adaptive, useGpu ? gpu_ : nullptr);
        result.cpuSteals = cpuLane.counters.steals.load();
        result.cpuBusySeconds = cpuLane.counters.busyMicros.load() * 1e-6;
        result.cpuSlowestChunk = cpuLane.counters.slowestChunkMicros.load() * 1e-6;
        result.cpuFirstClaim = cpuLane.counters.firstClaimMicros.load() == ~0ull ? -1 : cpuLane.counters.firstClaimMicros.load() * 1e-6;
        result.cpuLastClaim = cpuLane.counters.lastClaimMicros.load() * 1e-6;
        result.cpuMoves = cpuLane.counters.moves.load();
        result.gpuItemsPerSecond = gpuRate;
        result.cpuSamplesPerSecond = result.seconds > 0 ? double(result.cpuSamples) / result.seconds : 0;
        // The lanes' rate ratio for the next grid's seeding.
        if (useGpu && useCpu && !drained && gpuRate > 0 && result.cpuSamplesPerSecond > 0) deviceRatio_ = gpuRate / result.cpuSamplesPerSecond;
        if (useGpu) {
            std::copy(gpu_->profile(), gpu_->profile() + ProfileStages, result.gpuProfile);
            result.fineLoaded = gpu_->fineLoaded();
            result.fineEvicted = gpu_->fineEvicted();
        }
        result.adaptivePasses = state.generated;
        result.treeUpdates = state.treeUpdates;
        if (state.chain) {
            const auto& s = gpu_->chainState();
            result.adaptivePasses = state.uniformEnd + (s.chainPasses ? s.chainPasses - 1 : 0);
            result.treeUpdates = s.treeUpdates;
            result.chainStalls = state.stalls;
            std::copy(gpu_->chainStages(), gpu_->chainStages() + 4, result.chainStages);
            result.chainRenders = gpu_->chainRenders();
        }
        result.treeSeconds = state.treeSeconds;
        result.passes = state.trace;
        result.errorSeconds = state.errorSeconds;
        result.meanSamples = double(planned) / double(std::max<size_t>(1, band_.second - band_.first));
        if (!drained) ownership_.finished(grid);
        return result;
    }
    // A picture's pixels no sample has reached filled from the nearest that have (fillUncovered), for the session's
    // own pictures: realtime's, denoised.
    static void fillGaps(std::vector<float>& rgb, const std::vector<unsigned char>& covered, U32 w, U32 h, std::vector<PictureLevel>* kept = nullptr) {
        std::vector<PictureLevel> levels;
        fillUncovered(rgb, covered, w, h, kept ? *kept : levels);
    }

private:
    // The frame so far, as its end would make it: the mean of each pixel's samples, the host's and the GPU's films
    // merged and their AOVs resolved. The samples in it.
    // crypto: Cryptomatte's fragments too (a checkpoint's), the host's and the GPU's, finalized.
    // stop: asked as it goes (0.13 s with Rhea's outputs at 976x549, which a camera move waited out); once it says so the
    // result is left part way, for a caller that asks too.
    // kept: the working arrays, held from one picture to the next. cardAlone: the processor has added no sample to this
    // frame yet, so the host's film, a copy of 200 MB with Rhea's outputs at 1080x608, is left out.
    // whole: a picture to be saved (a checkpoint, a pause), with what a picture shown does without: Cryptomatte's lists
    // and the card's odd half, which came back with its film.
    U64 snapshotResult(HostFilm& film, RenderResult& r, bool adaptive, const GpuLane* gpu, bool whole = false,
                       const std::function<bool()>* stop = nullptr, PictureScratch* kept = nullptr, bool cardAlone = false) const {
        PictureScratch own;
        PictureScratch& s = kept ? *kept : own;
        const bool host = !(cardAlone && gpu && film.heat().empty());
        std::vector<double>&sums = s.sums, &odd = s.odd, &aov = s.aov, &heat = s.heat;
        std::vector<U32>& counts = s.counts;
        std::vector<float>& depths = s.depths;
        if (host) film.snapshot(sums, counts, odd, aov, depths, heat, stop);
        else heat.clear();
        if (stop && (*stop)()) return 0;
        const size_t pixels = size_t(plan_->width) * plan_->height;
        r.rgba.resize(pixels * 4);
        r.counts.resize(pixels);
        r.odd.resize(pixels * 4);
        const double* cardSums = gpu ? gpu->sums() : nullptr;
        const U32* cardCounts = gpu ? gpu->counts() : nullptr;
        const double* cardOdd = whole && gpu && gpu->halves() ? gpu->odd() : nullptr;
        std::atomic<U64> all{0};
        cpu::parallelRange(pixels, [&](size_t from, size_t to) {
            U64 mine = 0;
            for (size_t i = from; i < to; ++i) {
                const U32 count = (host ? counts[i] : 0u) + (gpu ? cardCounts[i] : 0u);
                r.counts[i] = count;
                mine += count;
                for (int c = 0; c < 4; ++c) {
                    r.rgba[i * 4 + c] = count ? float(((host ? sums[i * 4 + c] : 0.0) + (gpu ? cardSums[i * 4 + c] : 0.0)) / count) : 0.0f;
                    r.odd[i * 4 + c] = count ? float(((host ? odd[i * 4 + c] : 0.0) + (cardOdd ? cardOdd[i * 4 + c] : 0.0)) / count) : 0.0f;
                }
            }
            all.fetch_add(mine, std::memory_order_relaxed);
        });
        const U64 seen = all.load();
        if (stop && (*stop)()) return 0;
        if (!whole) joinColours(r.rgba.data(), 4, r.counts.data(), false, s.levels, s.colours);
        resolveAovValues(film.aovTables(), host ? aov.data() : nullptr, host ? depths.data() : nullptr, gpu ? gpu->aovs() : nullptr,
                         gpu ? gpu->aovDepths() : nullptr, r.counts, adaptive, r.aov, nullptr, stop);
        if (!heat.empty()) {
            r.heat.resize(pixels);
            for (size_t p = 0; p < pixels; ++p) r.heat[p] = float(heat[p] + (gpu && gpu->heat() ? gpu->heat()[p] : 0.0));
        }
        if (whole && !film.crypto().empty()) {
            r.crypto = std::make_shared<aov::CryptoBuffer>();
            film.snapshotCrypto(*r.crypto);
            if (gpu) const_cast<GpuLane*>(gpu)->mergeCrypto(*r.crypto);  // the device's lists, read without being changed
            r.crypto->finalize(r.counts);
        }
        return seen;
    }
    // The AOV accumulators (the host's, or none where it has no sample, and the GPU's merged in) resolved as MoonRay's
    // snapshots resolve them.
    void resolveAovValues(const aov::Tables& t, const double* hostAov, const float* hostDepths, const float* gpuAovs,
                          const float* gpuDepths, const std::vector<U32>& counts, bool adaptive, std::vector<float>& out,
                          RenderResult* raw = nullptr, const std::function<bool()>* stop = nullptr) const {
        const size_t pixels = size_t(plan_->width) * plan_->height;
        if (!t.channels) {
            out.clear();
            return;
        }
        // Every value of the band is written below; outside it, where there is any, they are zero.
        if (band_.first > 0 || band_.second < pixels || out.size() != pixels * t.channels) out.assign(pixels * t.channels, 0.0f);
        if (raw) {
            raw->aovRaw.assign((band_.second - band_.first) * t.channels, 0.0);
            raw->aovRawDepths.assign((band_.second - band_.first) * t.closestCount, 0.0f);
        }
        const unsigned consistent = adaptive ? std::max(2u, plan_->minSamples) : plan_->spp;
        cpu::parallelRange(band_.second - band_.first, [&](size_t first, size_t end) {
            std::vector<double> merged(t.channels);
            std::vector<float> depths(std::max<U32>(t.closestCount, 1));
            for (size_t p = band_.first + first; p < band_.first + end; ++p) {
                if (stop && p % 8192 == 0 && (*stop)()) return;
                const double* a = hostAov + p * t.channels;
                const float* d = hostDepths + p * t.closestCount;
                if (!hostAov) initAovPixel(t, merged.data(), depths.data()), a = merged.data(), d = depths.data();
                if (gpuAovs) {
                    if (hostAov) {
                        std::copy(a, a + t.channels, merged.begin());
                        for (U32 k = 0; k < t.closestCount; ++k) depths[k] = hostDepths[p * t.closestCount + k];
                    }
                    mergeAovPixel(t, merged.data(), depths.data(), gpuAovs + p * t.channels, gpuDepths ? gpuDepths + p * t.closestCount : depths.data());
                    a = merged.data();
                    d = depths.data();
                }
                if (raw) {
                    std::copy(a, a + t.channels, raw->aovRaw.begin() + (p - band_.first) * t.channels);
                    std::copy(d, d + t.closestCount, raw->aovRawDepths.begin() + (p - band_.first) * t.closestCount);
                }
                float* o = out.data() + p * t.channels;
                const double w = double(counts[p]);
                for (U32 i = 0; i < t.count; ++i) {
                    const aov::Entry& e = t.entries[i];
                    for (U32 c = 0; c < e.channels; ++c) {
                        const double v = a[e.offset + c];
                        const bool data = std::isfinite(v);
                        double r = v;
                        if (e.type == aov::TypeVisibility) r = v;
                        // MoonRay's frame buffers sum in floats: a sum past the largest float is infinite.
                        else if (data && (e.filter == aov::FilterAvg || e.filter == aov::FilterSum) && std::fabs(v) > 3.402823466e38)
                            r = v > 0 ? std::numeric_limits<double>::infinity() : -std::numeric_limits<double>::infinity();
                        else if (e.filter == aov::FilterAvg && w > 0 && data) r = v / w;
                        else if (e.filter == aov::FilterConsistent && data) r = v / double(consistent);
                        o[e.offset + c] = float(r);
                    }
                }
            }
        });
    }
    // The film's AOV accumulators as MoonRay's snapshots resolve them (snapshotAovBuffer): an average over the pixel's
    // samples (its weight), the force-consistent filter over the frame's consistent sample count (getNumConsistentSamples),
    // the rest as they are (an untouched min or max infinite, as MoonRay leaves it).
    // The other graphics cards' AOV films merged into the first card's host copy, by each output's filter, once their
    // films have landed (GpuLane::filmReady and previewReady add their sums and counts).
    void addCardAovs(const HostFilm& film) const {
        if (!gpu_ || gpu_->followers().empty()) return;
        const aov::Tables& t = film.aovTables();
        float* values = const_cast<float*>(gpu_->aovs());
        if (!t.channels || !values) return;
        float* depths = const_cast<float*>(gpu_->aovDepths());
        const size_t pixels = size_t(plan_->width) * plan_->height;
        std::vector<double> acc(t.channels);
        std::vector<float> near(std::max<U32>(t.closestCount, 1));
        for (const auto& f : gpu_->followers()) {
            const float* v = f->aovs();
            const float* d = f->aovDepths();
            if (!v) continue;
            for (size_t p = band_.first; p < std::min(band_.second, pixels); ++p) {
                for (U32 c = 0; c < t.channels; ++c) acc[c] = values[p * t.channels + c];
                for (U32 k = 0; k < t.closestCount; ++k) near[k] = depths ? depths[p * t.closestCount + k] : 0.0f;
                mergeAovPixel(t, acc.data(), near.data(), v + p * t.channels, d ? d + p * t.closestCount : near.data());
                for (U32 c = 0; c < t.channels; ++c) values[p * t.channels + c] = float(acc[c]);
                for (U32 k = 0; k < t.closestCount && depths; ++k) depths[p * t.closestCount + k] = near[k];
            }
        }
    }
    void resolveAovs(HostFilm& film, RenderResult& result, bool adaptive, const GpuLane* gpu) const {
        const aov::Tables& t = film.aovTables();
        const size_t pixels = size_t(plan_->width) * plan_->height;
        resolveAovValues(t, film.aovs().data(), film.aovDepths().data(), gpu ? gpu->aovs() : nullptr, gpu ? gpu->aovDepths() : nullptr,
                         result.counts, adaptive, result.aov, shareFilm_.get() == &film ? &result : nullptr);
        if (!film.crypto().empty()) {
            if (gpu) const_cast<GpuLane*>(gpu)->mergeCrypto(film.crypto());
            result.crypto = std::make_shared<aov::CryptoBuffer>(std::move(film.crypto()));
            // A share's fragments stay sums: the shares of a frame are merged (Rhizome's master), then finalized once.
            if (shareFilm_.get() != &film) result.crypto->finalize(result.counts);
        }
        if (!film.deep().empty()) {
            if (gpu) const_cast<GpuLane*>(gpu)->mergeDeep(film.deep());
            result.deep = std::make_shared<aov::DeepFilm>(std::move(film.deep()));
        }
        if (!film.heat().empty()) {
            result.heat.resize(pixels);
            const double* gpuHeat = gpu ? gpu->heat() : nullptr;
            for (size_t p = band_.first; p < band_.second; ++p) result.heat[p] = float(film.heat()[p] + (gpuHeat ? gpuHeat[p] : 0.0));
        }
    }
    // An adaptive frame's passes (async_adaptive.h). Passes below the minimum sample
    // count render every pixel and go out together, as table slots free. Each
    // later pass goes out once the trees have seen every pass before it, as each of
    // MoonRay's tiles reads trees its region rebuilt on finishing the pass before.
    // With a GPU, the errors are worked out on the device behind its last launch
    // and only they cross to the host; without one, the host works them out from
    // its film. The region trees then rebuild at once on the pool.
    struct Adaptive {
        using Clock = std::chrono::steady_clock;
        const cpu::Plan& plan;
        U32 samplesPerChunk, tiles, tilesX;
        std::vector<adaptive::Pass> passes;
        adaptive::Regions regions;
        bool cellular;
        adaptive::Cellular cells;
        // Each generated pass's live tiles (cellular frames: the cells; trees: the tiles with samples).
        std::function<void(const std::vector<U32>&)> onGeneration;
        // The passes completed so far, as they complete (Renderer::retiredPasses).
        std::function<void(U32)> onRetired;
        // A regional seed (RenderOptions::regionalBatch): each tile's region, and how many regions lead the passes.
        std::vector<std::uint16_t> regionalBatch;
        U32 regionalCount = 0;
        U32 regionalPasses = 0;  // those passes: regionalCount, or as many again for each share of the seed
        // The first sample's passes over the whole view (firstLevel; 1: it goes out as one), whether one of them is out, and the
        // samples a chunk of it holds.
        U32 levels = 1;
        bool coarse() const { return levels > 1 && retired < levels; }
        double coarseItems() const { return double(__builtin_popcountll(firstLevel(levels, retired))); }
        // The pixel samples a chunk of the regional pass going out holds, on average (0: no regional pass is).
        double regionalItems(U32 samplesPerChunk) const {
            if (retired >= regionalPasses) return 0;
            const U32 samples = passes[retired].end - passes[retired].start, chunks = (samples + samplesPerChunk - 1) / std::max(1u, samplesPerChunk);
            return chunks ? double(TilePixels) * samples / chunks : 0;
        }
        // Pictures of whole passes (RenderOptions::passPictures): an adaptive pass goes out only once the picture of every
        // pass before it has been taken; pictured: the passes the last such picture held.
        bool passPictures = false;
        U32 pictured = 0;
        // Every pass sent out completed, none after them out, and no picture of them yet: one is due.
        bool pictureDue() const {
            return passPictures && retired == generated && retired > pictured && retired >= std::max(1u, regionalPasses) &&
                   (retired >= passes.size() || !uniformStage(retired));
        }
        // The same pass in numbers, for the log (Watch::generationLog): its index, its samples, its live tiles and
        // the samples generated in all, so far.
        std::function<void(U32 generation, U64 samples, size_t live, double spent)> onGenerationLog;
        U64 shareSamples = 0;  // of the share of a regional seed going out: its samples and live tiles so far (that log's)
        size_t shareLive = 0;
        PassTables tables;
        std::vector<U32> planned;    // samples each pixel will have once generated passes finish
        std::vector<U64> expected;   // samples of each generated pass
        std::vector<std::uint64_t> inImage;  // the tile positions inside the image
        // generated: passes sent out; retired: leading passes completed (their table
        // slots are free); evaluated: passes the trees have seen.
        U32 generated = 0, retired = 0, evaluated = 0, treeUpdates = 0;
        bool asked = false;  // errors asked of the GPU for every pass generated
        U64 askedLaunch = 0;  // the GPU's launch count when they were
        bool stop = false;   // the trees have converged: no more adaptive passes
        bool hold = false;   // a resumable checkpoint is due: no new pass goes out
        // Between generations: every pass sent out completed, and evaluated where the next one needs it.
        bool atBoundary() const {
            return retired == generated && (stop || generated >= passes.size() || uniformStage(generated) || evaluated == generated);
        }
        // Where a saved frame's generations stood (ResumeState), the frame's clock set back by the time it had run.
        bool restore(const ResumeState& s) {
            if (!cellular || s.planned.size() != planned.size() || s.generated > passes.size() || s.expected.size() != s.generated ||
                s.trace.size() != s.generated || !cells.load(s.cells))
                return false;
            generated = retired = evaluated = s.generated;
            expected = s.expected;
            trace = s.trace;
            spent = s.spent;
            budgetSeconds = s.budgetSeconds;
            stop = s.stop;
            planned = s.planned;
            start -= std::chrono::duration_cast<Clock::duration>(std::chrono::duration<double>(s.elapsed));
            return true;
        }
        bool goesOn = false;  // from a film there is (RenderOptions::goesOn): no seed, every tile judged by what it has
        double budget;        // the frame's samples, the plan's or its own (RenderOptions::samplesMost), and whether they alone end it
        bool bySamples;
        float noise;          // the error that no tile need go below (RenderOptions::finer)
        double spent = 0;    // a frame by sampling generations: the samples of the passes generated
        double budgetSeconds = 0;  // and the time it has: uniform's, priced at the seed's rate (0: the seed not done)
        bool cpuSamples = false;  // the CPU lane renders samples beside the GPU: its samples join the GPU's errors
        Clock::time_point start, askedAt;
        double treeSeconds = 0, errorSeconds = 0;
        std::vector<PassTrace> trace;
        double at() const { return std::chrono::duration<double>(Clock::now() - start).count(); }
        std::vector<float> errors;             // each pixel's, and each tile's halves, from the films (judged)
        std::vector<adaptive::Halves> halves;
        // Whether a frame on the cards takes them from the films, and not the pixels' errors as the card works them out.
        bool readsFilms() const { return cpuSamples || cellular; }

        Adaptive(const cpu::Plan& p, U32 spc, bool cellularRules = false, U32 firstPasses = 0)
            : plan(p), samplesPerChunk(spc), tiles(((p.width + 7) / 8) * ((p.height + 7) / 8)), tilesX((p.width + 7) / 8),
              passes(p.adaptive ? adaptive::schedule(p.maxSamples) : std::vector<adaptive::Pass>{}),
              regions(int(p.width), int(p.height), p.adaptive ? p.targetError : 1.f),
              cellular((cellularRules || p.sampleBudget) && p.adaptive),
              cells(p.adaptive ? int(p.width) : 1, p.adaptive ? int(p.height) : 1, p.adaptive ? p.targetError : 1.f),
              planned(p.adaptive ? size_t(p.width) * p.height : 0, 0u), budget(double(p.sampleBudget)), bySamples(p.budgetBySamples), noise(p.noiseTarget) {
            if (!p.adaptive) return;
            // The first sample in several passes over the whole view (firstLevel), so that a share of the picture's samples shows
            // the whole of it (filled between, fillUncovered); a view under a tile's size could have a pass with no pixel in it.
            if (!firstPasses && sparseStart(p)) firstPasses = 2;
            if (firstPasses > 1 && !passes.empty() && passes[0].start == 0 && passes[0].end == 1 && passes.size() + firstPasses <= MaxPasses &&
                std::min(p.viewport[2], int(p.width)) - std::max(p.viewport[0], 0) >= 8 &&
                std::min(p.viewport[3], int(p.height)) - std::max(p.viewport[1], 0) >= 8) {
                passes.insert(passes.begin(), firstPasses - 1, adaptive::Pass{0, 1});
                levels = firstPasses;
            }
            cpu::need(passes.size() <= MaxPasses, "Adaptive pass budget");
            inImage.assign(tiles, 0);
            // A tile inside the view whole, as most are, without asking for each of its pixels.
            const int whole[4] = {std::max(p.viewport[0], 0), std::max(p.viewport[1], 0), std::min(p.viewport[2], int(p.width)), std::min(p.viewport[3], int(p.height))};
            for (U32 tile = 0; tile < tiles; ++tile) {
                const int x = int(tile % tilesX) * 8, y = int(tile / tilesX) * 8;
                if (x >= whole[0] && y >= whole[1] && x + 8 <= whole[2] && y + 8 <= whole[3]) {
                    inImage[tile] = ~std::uint64_t(0);
                    continue;
                }
                for (U32 q = 0; q < TilePixels; ++q)
                    if (tilePixel(tile, q, p.width, p.height, p.viewport) != ~0u) inImage[tile] |= 1ull << q;
            }
            if (cellular) cells.deadForever(inImage);
            for (U32 s = 0; s < PassSlots; ++s) {
                tables.masks[s].assign(tiles, 0);
                tables.bases[s] = Zeroed<U32>(planned.size());
            }
        }
        U64 done(U32 pass, GpuLane* gpu) const {
            return tables.cpuDone[pass].load(std::memory_order_relaxed) + (gpu ? gpu->passDone()[pass] : 0);
        }
        bool complete(U32 pass, GpuLane* gpu) const { return done(pass, gpu) == expected[pass]; }

        bool uniformStage(U32 j) const { return !goesOn && (j < regionalPasses || passes[j].start < plan.minSamples); }
        // The seed: the passes every pixel takes alike, and the samples a pixel they come to.
        size_t seedPasses() const {
            size_t k = 0;
            while (k < passes.size() && uniformStage(U32(k))) ++k;
            return k;
        }
        U32 seedEnd() const {
            const size_t k = seedPasses();
            return k < passes.size() ? passes[k].start : passes.empty() ? 0 : passes.back().end;
        }
        // The seed region by region (RenderOptions::regionalBatch): the uniform stage's passes become one pass a region,
        // each the whole seed (its samples [0, the first adaptive pass's start)) over that region's tiles alone; or in
        // rounds, a pass a region for each share of the seed, every region's first share before any region's second.
        void regional(const std::vector<std::uint16_t>& batch, U32 count, U32 rounds = 1) {
            if (!plan.adaptive || batch.size() != tiles || count == 0 || passes.empty()) return;
            const size_t k = seedPasses();
            if (k == 0) return;
            const U32 seed = seedEnd();
            const size_t after = passes.size() - k;
            if (count + after > MaxPasses) return;
            rounds = std::min({std::max(1u, rounds), std::max(1u, seed), U32((MaxPasses - after) / count)});
            std::vector<adaptive::Pass> regional;
            for (U32 r = 0; r < rounds; ++r)
                regional.insert(regional.end(), count, adaptive::Pass{U32(U64(seed) * r / rounds), U32(U64(seed) * (r + 1) / rounds)});
            regional.insert(regional.end(), passes.begin() + std::ptrdiff_t(k), passes.end());
            passes.swap(regional);
            regionalBatch = batch;
            regionalCount = count;
            regionalPasses = count * rounds;
        }
        // The seed a sample at a time over the whole view, each pass of it for the pixels alone that have fewer (RenderOptions::withThoseBefore).
        bool fills = false;
        void fillUp() {
            regional(std::vector<std::uint16_t>(tiles, 0), 1, seedEnd());
            fills = regionalPasses > 0;
        }
        // A frame by sampling generations ends once uniform's time is up (at most twice uniform's samples).
        bool budgetSpent() const {
            if (!budget) return false;
            if (bySamples) return spent >= budget;  // the kit's "exactly the samples"
            return spent >= 2.0 * budget || (budgetSeconds > 0 && at() >= budgetSeconds);
        }
        // No pass past the one that brings every pixel to so many samples (RenderOptions::endsAt).
        void endAt(U32 samples) {
            size_t k = 0;
            while (k < passes.size() && passes[k].end < samples) ++k;
            if (k + 1 < passes.size()) passes.resize(k + 1);
        }
        // Those tiles' pixels alone (RenderOptions::only).
        void restrictTo(const std::vector<std::uint64_t>& only) {
            for (size_t t = 0; t < inImage.size(); ++t) inImage[t] &= t < only.size() ? only[t] : 0;
            if (cellular) cells.deadForever(inImage);
        }
        // Whether pass j's end came well after the one before it (at most half way through the time to it).
        bool firstEndedEarly(U32 j) const { return j > 0 && trace[j - 1].completed < 0.5 * trace[j].completed; }
        // The time a frame by sampling generations has: the seed samples every pixel alike, so its rate is uniform's,
        // and uniform's samples at that rate are uniform's time. Known once the seed's passes have all completed.
        void priceBudget() {
            if (!budget || bySamples || budgetSeconds > 0) return;
            U32 seed = 0;
            while (seed < passes.size() && uniformStage(seed)) ++seed;
            if (!seed || retired < seed) return;
            double samples = 0;
            for (U32 j = 0; j < seed; ++j) samples += double(expected[j]);
            const double seconds = trace[seed - 1].completed;
            if (samples <= 0 || seconds <= 0) return;
            // Uniform would go on at the seed's steady rate: its passes after the first (whose launches, the first,
            // are slower), which go out together, over the time from the first's end to the seed's end; then the time
            // so far, and the rest of uniform's samples at that rate. Where the first ended about when the seed did (its
            // texture tiles still loading, a car's: 33 s of 34) that time says nothing, and priced uniform at a few
            // seconds more than the seed: all the seed's samples over all its time.
            // (The first sample's passes over the whole view, firstLevel, count as one, the first.)
            double rate = samples / seconds;
            if (seed > levels && firstEndedEarly(seed - 1)) {
                double first = 0;
                for (U32 j = 0; j < levels; ++j) first += double(expected[j]);
                rate = (samples - first) / (trace[seed - 1].completed - trace[levels - 1].completed);
            }
            budgetSeconds = seconds + std::max(0.0, budget - samples) / rate;
        }
        // The samples the time left buys, at the rate the last generation ran (its samples over the time since the
        // one before it completed): dear samples, the dragon's, buy fewer than the walls'.
        double samplesLeft() const {
            if (bySamples) return std::max(0.0, budget - spent);
            double left = 2.0 * budget - spent;
            if (budgetSeconds > 0) {
                const U32 g = generated - 1;
                double rate = budget / budgetSeconds;  // uniform's
                // The seed's last pass ends with those before it where they went out together: its time says nothing of its rate.
                if (g > 0 && trace[g].completed > trace[g - 1].completed && (!uniformStage(g) || firstEndedEarly(g)))
                    rate = double(expected[g]) / (trace[g].completed - trace[g - 1].completed);
                left = std::min(left, (budgetSeconds - at()) * rate);
            }
            return std::max(0.0, left);
        }
        // Whether pass j may go out: a free table slot, and either the uniform stage
        // or trees that have seen every pass before it.
        bool ready(U32 j) const {
            if (hold) return false;  // a resumable checkpoint waits for the generations out to finish
            // Realtime: the seed's passes one at a time, each over the whole picture before the next (gone out together,
            // a GPU worker finished its cell's four passes while the next cells waited).
            // A region's whole seed: two regions at once; its shares, small: as many as there are table slots.
            const U32 ahead = j >= regionalPasses ? 0u : regionalPasses > regionalCount ? PassSlots - 1 : 1u;
            if (plan.realtime && uniformStage(j) && j > retired + ahead) return false;
            if (passPictures && j < passes.size() && !uniformStage(j) && j > pictured) return false;  // its picture first
            return j < passes.size() && j < retired + PassSlots && (uniformStage(j) || (!stop && !budgetSpent() && evaluated == j));
        }
        // One pass at a time, so the feeder launches each as soon as it exists (under full launches a regional one once open
        // asks for it).
        void generateReady(Grid& grid, GpuLane* gpu) {
            if (fullLaunches && generated < regionalPasses) return;
            if (ready(generated)) generate(grid, gpu);
        }
        // Full launches (RenderOptions::fullLaunches): whether the regional passes are still going out; and the next of them
        // put out while fewer than that many samples wait to be claimed.
        bool fullLaunches = false;
        bool inOrder() const { return fullLaunches && retired < regionalPasses; }
        void open(Grid& grid, GpuLane* gpu, double samples) {
            while (generated < regionalPasses && ready(generated)) {
                U64 chunks = 0;
                for (U32 c = 0; c < grid.cellCount(); ++c) chunks += grid.remaining(c);
                if (double(chunks) * regionalItems(samplesPerChunk) >= samples) return;
                generate(grid, gpu);
            }
        }
        void generate(Grid& grid, GpuLane* gpu) {
            const U32 j = generated, slot = j % PassSlots, size = passes[j].end - passes[j].start;
            const bool uniform = uniformStage(j);
            auto& masks = tables.masks[slot];
            auto& bases = tables.bases[slot];
            if (!gpu || cpuSamples) std::copy(planned.begin(), planned.end(), bases.begin());  // the CPU lane's; the GPU makes its own
            U64 samples = 0;
            std::vector<std::vector<Chunk>> perCell(grid.cellCount());
            // A frame by sampling generations: a pass no larger than the time left buys, the tiles furthest above the
            // target first, so that the last one does not run on past uniform's time.
            std::vector<char> dropped;
            if (!uniform && cellular && budget && (budgetSeconds > 0 || bySamples)) {
                std::vector<std::pair<float, U32>> live;
                double wanted = 0;
                for (U32 tile = 0; tile < tiles; ++tile)
                    if (inImage[tile] && cells.alive(tile)) {
                        live.push_back({cells.ratio(tile), tile});
                        wanted += double(__builtin_popcountll(inImage[tile])) * size;
                    }
                const double left = samplesLeft();
                if (wanted > left) {
                    std::sort(live.begin(), live.end(), [](const auto& x, const auto& y) { return x.first > y.first; });
                    dropped.assign(tiles, 1);
                    double taken = 0;
                    for (const auto& [r, tile] : live) {
                        const double cost = double(__builtin_popcountll(inImage[tile])) * size;
                        if (taken + cost > left) break;
                        taken += cost;
                        dropped[tile] = 0;
                    }
                }
            }
            for (U32 tile = 0; tile < tiles; ++tile) {
                std::uint64_t active = inImage[tile];
                // A regional seed's pass: its region's tiles alone.
                if (j < regionalPasses) active = regionalBatch[tile] == j % regionalCount ? active : 0;
                // The first sample's passes over the whole view.
                else if (levels > 1 && j < levels) active &= firstLevel(levels, j);
                if (!uniform && passes[j].start < plan.maxSamples)
                    active &= cellular ? (cells.alive(tile) && (dropped.empty() || !dropped[tile]) ? ~std::uint64_t(0) : 0)
                                       : regions.sampleArea(int(tile % tilesX) * 8, int(tile / tilesX) * 8);
                else if (!uniform)
                    active = 0;
                U32* const from = planned.data() + size_t(tile / tilesX) * 8 * plan.width + size_t(tile % tilesX) * 8;
                if (fills && j < regionalPasses)
                    for (std::uint64_t left = active; left; left &= left - 1)
                        if (const U32 q = U32(__builtin_ctzll(left)); from[size_t(q / 8) * plan.width + q % 8] >= passes[j].end) active &= ~(1ull << q);
                masks[tile] = active;
                if (!active) continue;
                for (std::uint64_t left = active; left; left &= left - 1) {
                    const U32 q = U32(__builtin_ctzll(left));
                    from[size_t(q / 8) * plan.width + q % 8] += size;
                }
                samples += U64(size) * U64(__builtin_popcountll(active));
                auto& list = perCell[grid.cellOf(tile)];
                for (U32 off = 0; off < size; off += samplesPerChunk)
                    list.push_back({tile, (j << PassShift) | off, std::min(samplesPerChunk, size - off), grid.cellOf(tile)});
            }
            expected.push_back(samples);
            spent += double(samples);
            if (onGeneration || onGenerationLog) {
                std::vector<U32> live;
                for (U32 tile = 0; tile < tiles; ++tile)
                    if (masks[tile]) live.push_back(tile);
                // A seed in shares: a line for each, once its last region goes out.
                const U32 shares = regionalPasses > regionalCount ? regionalPasses / regionalCount : 0;
                if (shares && j < regionalPasses) shareSamples += samples, shareLive += live.size();
                // (The first sample's passes over the whole view, firstLevel, are one generation, told of with their last.)
                if (levels > 1 && j + 1 < levels) shareSamples += samples;
                else if (levels > 1) {
                    if (onGenerationLog) onGenerationLog(j + 1 - levels, samples + (j + 1 == levels ? shareSamples : 0), live.size(), spent);
                } else if (onGenerationLog && (!shares || j >= regionalPasses)) onGenerationLog(shares ? shares + (j - regionalPasses) : j, samples, live.size(), spent);
                else if (onGenerationLog && (j + 1) % regionalCount == 0) onGenerationLog(j / regionalCount, shareSamples, shareLive, spent);
                if (shares && j < regionalPasses && (j + 1) % regionalCount == 0) shareSamples = 0, shareLive = 0;
                if (onGeneration) onGeneration(live);
            }
            tables.cpuDone[j].store(0, std::memory_order_relaxed);
            trace.push_back({samples, at()});
            ++generated;
            // A pass with no samples leaves the film, so the trees and every later
            // pass's masks, as they are: the frame has converged. (Not one that had nothing to fill: the next may have.)
            if (!samples && !(fills && j < regionalPasses)) {
                stop = true;
                return;
            }
            // On the stream ahead of any launch that reads it; an adaptive pass goes
            // out only once every earlier one has completed.
            if (gpu) gpu->uploadPass(slot, masks, uniform ? passes[j].start : NoSlot);
            for (U32 c = 0; c < perCell.size(); ++c)
                if (!perCell[c].empty()) grid.append(c, perCell[c].data(), U32(perCell[c].size()));
            grid.passOut(j);
        }

        // The GPU's pass chain (GpuLane::launchChain): the frame's steps, the uniform
        // stage as one, then each adaptive pass; the first step still to queue; and
        // whether the frame is done.
        bool chain = false, chainOut = false, chainDone = false;
        std::vector<GpuLane::ChainStep> steps;
        size_t resume = 0;
        U64 chainsOut = 0;
        U32 uniformEnd = 0, stalls = 0;

        void startChain(GpuLane& gpu, const std::vector<U32>& tileOrder) {
            chain = true;
            while (uniformEnd < passes.size() && uniformStage(uniformEnd)) ++uniformEnd;
            steps.push_back({0, uniformEnd < passes.size() ? passes[uniformEnd].start : passes.back().end, true});
            for (U32 j = uniformEnd; j < passes.size(); ++j) steps.push_back({j, passes[j].end - passes[j].start, false});
            gpu.beginChain(regions, inImage, tileOrder);
        }
        // Queues the chain, and once it has come back either ends the frame or, if
        // a render parked samples, waits for the feeder to rerun them and resumes
        // the chain after that step.
        void advanceChain(GpuLane& gpu) {
            if (chainDone) return;
            if (!chainOut) {
                if (!gpu.ready()) return;
                gpu.launchChain({steps.begin() + std::ptrdiff_t(resume), steps.end()});
                chainOut = true;
                ++chainsOut;
                return;
            }
            if (gpu.chainsCollected() < chainsOut) return;
            const DeviceState& s = gpu.chainState();
            if (!s.chainStall) {
                chainDone = true;
                return;
            }
            if (gpu.inFlight() || gpu.parkedOutstanding()) return;
            size_t k = resume;
            while (k < steps.size() && steps[k].pass != s.chainPass) ++k;
            cpu::need(k < steps.size(), "GPU pass chain stalled outside its steps");
            resume = k + 1;
            ++stalls;
            chainOut = false;
            if (resume == steps.size()) chainDone = true;
        }

        // Moves the frame on: once the next pass needs the trees, gets the errors
        // after every pass sent out and rebuilds the trees, then sends out what that
        // allows. Waits only for the trees, which nothing else needs.
        //
        // The GPU is asked as soon as the last chunk has gone out, so its error
        // launch queues behind the passes. They count only if no launch went out
        // after them (a parked sample's rerun) and every pass has completed;
        // otherwise they are asked for again.
        void advance(Grid& grid, HostFilm& film, GpuLane* gpu, Pool& pool) {
            if (chain) {
                advanceChain(*gpu);
                return;
            }
            while (retired < generated && complete(retired, gpu)) trace[retired++].completed = at();
            if (onRetired) onRetired(retired);
            priceBudget();
            const bool needTrees = !stop && generated < passes.size() && !uniformStage(generated) && evaluated < generated;
            if (needTrees && gpu) {
                if (!asked && grid.empty() && !gpu->parkedAll() && gpu->canAsk()) {
                    gpu->requestErrors();
                    asked = true;
                    askedLaunch = gpu->launchCount();
                    askedAt = Clock::now();
                    trace[generated - 1].asked = at();
                } else if (asked && gpu->errorsReady()) {
                    if (gpu->launchCount() != askedLaunch) {
                        asked = false;
                    } else if (retired == generated) {  // else its launches are still to be collected
                        errorSeconds += std::chrono::duration<double>(Clock::now() - askedAt).count();
                        trace[generated - 1].errors = at();
                        asked = false;
                        rebuild(readsFilms() ? judged(gpu, film, pool) : gpu->errors(), pool);
                    }
                }
            } else if (needTrees && retired == generated) {  // no GPU: the host film
                rebuild(judged(nullptr, film, pool), pool);
            }
            generateReady(grid, gpu);
        }
        // Each pixel's error from all its samples, the host film's and the cards' together (adaptive::jointError), so that the
        // samples go where they would with one device, and each tile's halves. The host film is read where it lies, a tile at a
        // time: a worker may still be adding a sample it took over from the card, counted in its pass before it is rendered.
        const float* judged(const GpuLane* gpu, HostFilm& film, Pool& pool) {
            std::vector<adaptive::Film> films;
            if (!gpu || cpuSamples) films.push_back({film.sums().data(), film.odd().data(), film.counts().data()});
            if (gpu) gpu->errorFilms(films);
            errors.resize(size_t(plan.width) * plan.height);
            halves.resize(tiles);
            const unsigned parts = pool.size() + 1;
            pool.run(parts, [&](unsigned part) {
                for (U32 tile = U32(U64(tiles) * part / parts), end = U32(U64(tiles) * (part + 1) / parts); tile < end; ++tile) {
                    adaptive::Halves of;
                    film.still(tile, [&] {
                        for (U32 p = 0; p < TilePixels; ++p)
                            if (const U32 i = tilePixel(tile, p, plan.width, plan.height); i != ~0u)
                                errors[i] = adaptive::jointError(films.data(), films.size(), i, of);
                    });
                    halves[tile] = of;
                }
            });
            return errors.data();
        }
        void rebuild(const float* e, Pool& pool) {
            const auto began = Clock::now();
            if (cellular) {
                // A frame by sampling generations: the target the samples still to spend would bring every tile to.
                const adaptive::Budget left{&planned, samplesLeft(), plan.maxSamples, noise};
                const auto spread = [&](unsigned parts, const std::function<void(unsigned)>& f) { pool.run(parts, f); };
                stop = cells.update(e, budget ? &left : nullptr, &planned, spread, halves.data()) == 0;
            } else {
                pool.run(unsigned(regions.count()), [&](unsigned i) { regions.update(i, e); });
                stop = regions.done();
            }
            treeSeconds += std::chrono::duration<double>(Clock::now() - began).count();
            trace[generated - 1].trees = at();
            evaluated = generated;
            ++treeUpdates;
        }
        // Every pass that will run has gone out and completed.
        bool finished(GpuLane* gpu) const {
            if (chain) return chainDone;
            for (U32 j = retired; j < generated; ++j)
                if (!complete(j, gpu)) return false;
            return generated == passes.size() || (!uniformStage(generated) && (stop || budgetSpent()));
        }
    };

    // Important parts first (MoonRay's, tools/port_important.py): each cell's score from the picture so far, the mean
    // difference of its sampled pixels' tones from their left and upper neighbours' (light / (1 + light): bright and
    // dark weighed alike); -1 where none of its pixels has a sample yet.
    std::vector<float> cellScores(const std::vector<float>& rgb, const std::vector<unsigned char>& covered, U32 cellSize) const {
        const U32 w = plan_->width, h = plan_->height, cellsX = (w + cellSize - 1) / cellSize, cellsY = (h + cellSize - 1) / cellSize;
        std::vector<double> sum(size_t(cellsX) * cellsY, 0.0);
        std::vector<U32> n(sum.size(), 0);
        auto tone = [&](size_t i) {
            const float l = 0.2126f * rgb[i * 3] + 0.7152f * rgb[i * 3 + 1] + 0.0722f * rgb[i * 3 + 2];
            return std::isfinite(l) && l > 0 ? l / (1 + l) : 0.0f;
        };
        for (U32 y = 0; y < h; ++y)
            for (U32 x = 0; x < w; ++x) {
                const size_t i = size_t(y) * w + x;
                if (!covered[i]) continue;
                const size_t c = size_t(y / cellSize) * cellsX + x / cellSize;
                const float t = tone(i);
                double d = 0;
                if (x > 0 && covered[i - 1]) d += std::fabs(t - tone(i - 1));
                if (y > 0 && covered[i - w]) d += std::fabs(t - tone(i - w));
                sum[c] += d;
                ++n[c];
            }
        std::vector<float> scores(sum.size(), -1.0f);
        for (size_t c = 0; c < sum.size(); ++c)
            if (n[c]) scores[c] = float(sum[c] / n[c]);
        return scores;
    }
    // A picture's pixels no sample has reached yet, filled from the nearest ones that have samples (the finest level
    // of a pyramid of averages that covers them), so the whole frame shows from its first samples on, as MoonRay's
    // coarse passes show it. The picture alone: the film is untouched.
    static void fillUncovered(std::vector<float>& rgb, const std::vector<unsigned char>& covered, U32 w, U32 h, std::vector<PictureLevel>& levels) {
        if (!std::memchr(covered.data(), 0, covered.size())) return;
        fillFrom<1>(rgb.data(), 3, w, h, levels, true, [&](size_t i) { return covered[i] ? 7u : 0u; });
    }
    // The lens the frame is seen through, if it parts the colours (each ray has one of the three, at three times its light) and
    // a pixel's samples are its first: none otherwise.
    const lenstrace::Lens* partingLens() const {
        const auto* const lens = plan_->lens ? static_cast<const lenstrace::Lens*>(plan_->camera.map) : nullptr;
        return lens && lens->bands > 1 && plan_->sampleBase.empty() && fromTheFirst_ ? lens : nullptr;
    }
    // How many of a pixel's first n samples have each colour (lenstrace::bandOf, one after another; pairPlace swaps within pairs).
    static void coloursOf(const lenstrace::Lens& lens, U32 pixel, U32 n, U32* of) {
        const U32 first = U32(lenstrace::bandOf(lens, pixel, 0)), paired = n & ~1u;
        for (U32 c = 0; c < 3; ++c) of[c] = paired / 3 + ((c + 3 - first) % 3 < paired % 3);
        if (n & 1) ++of[lenstrace::bandOf(lens, pixel, pairPlace(pixel, n - 1))];
    }
    // A picture through such a lens where pixels have few samples: red, green and blue dots. What a pixel has is brought to its
    // own light, and a colour none of its samples has is taken from the nearest pixels that have it, as fillUncovered takes a
    // pixel's. Of four samples one colour has two, of five one has a single one: grain on a plain wall. In realtime, whose
    // frames end about there and which nothing is added to or saved from, every pixel's colours are weighed by their samples;
    // in other frames only the pictures on the way are touched, where a pixel has fewer than four. The film never is. values:
    // stride numbers a pixel, the first three its colour. counts: each pixel's samples. gaps: fill the pixels without a sample
    // as well. there: room for the colours each pixel has, a bit each. Returns whether any pixel lacked some.
    template <class Count>
    bool joinColours(float* values, U32 stride, const Count* counts, bool gaps, std::vector<PictureLevel>& levels, std::vector<unsigned char>& there) const {
        const auto* const lens = partingLens();
        if (!lens) return false;
        constexpr U32 Few = 4;  // from the fourth sample on a pixel has all three, whichever place pairPlace gives each
        there.resize(size_t(plan_->width) * plan_->height);
        std::atomic<bool> few{false};
        cpu::parallelRange(there.size(), [&](size_t from, size_t to) {
            bool mine = false;
            for (size_t i = from; i < to; ++i) {
                const U32 count = U32(counts[i]);
                there[i] = count ? 7 : 0;
                if (!count || (count >= Few && !plan_->realtime)) continue;
                U32 of[3];
                coloursOf(*lens, U32(i), count, of);
                for (int c = 0; c < 3; ++c)
                    if (of[c]) values[i * stride + c] *= float(count) / float(3 * of[c]);
                    else there[i] ^= 1 << c;
                mine = mine || count < Few;
            }
            if (mine) few = true;
        });
        if (!few) return false;
        fillFrom<3>(values, stride, plan_->width, plan_->height, levels, gaps, [&](size_t i) { return unsigned(there[i]); });
        return true;
    }
    // The colours a picture's pixels lack, from the nearest that have them: the finest level of a pyramid of averages with any.
    // has(i): the colours of pixel i, a bit each. N: 3 where a pixel may have some of them, 1 where it has all or none. gaps: also
    // of the pixels with none.
    template <U32 N, class Has>
    static void fillFrom(float* values, U32 stride, U32 w, U32 h, std::vector<PictureLevel>& levels, bool gaps, const Has& has) {
        // Rows y of a picture w wide, split over the processor's threads where it is large.
        const auto rows = [](U32 w, U32 h, const auto& f) {
            cpu::parallelRange(size_t(w) * h, [&](size_t from, size_t to) {
                for (U32 y = U32((from + w - 1) / w); y < U32((to + w - 1) / w); ++y) f(y);
            });
        };
        // Level 1, 2 ...: a picture half as large each way, each of its pixels the sum of the up to four below it that have samples
        // and their count; none past the first that has no hole, which no pixel looks beyond.
        using Level = PictureLevel;
        size_t made = 0;
        for (std::atomic<bool> holes{true}; holes.load(); ++made) {
            if (levels.size() <= made) levels.emplace_back();
            const Level* const below = made ? &levels[made - 1] : nullptr;
            const U32 fw = below ? below->w : w, fh = below ? below->h : h;
            if (fw <= 1 && fh <= 1) break;
            Level& next = levels[made];
            next.w = (fw + 1) / 2, next.h = (fh + 1) / 2;
            next.sum.resize(size_t(next.w) * next.h * 3);
            next.n.resize(size_t(next.w) * next.h * N);
            holes = false;
            rows(next.w, next.h, [&](U32 y) {
                bool hole = false;
                for (U32 x = 0; x < next.w; ++x) {
                    float sum[3] = {}, n[N] = {};
                    for (U32 yy = 2 * y; yy < std::min(2 * y + 2, fh); ++yy)
                        for (U32 xx = 2 * x; xx < std::min(2 * x + 2, fw); ++xx) {
                            const size_t from = size_t(yy) * fw + xx;
                            const unsigned there = below ? 7u : has(from);
                            if (!there) continue;
                            const float* const v = below ? &below->sum[from * 3] : &values[from * stride];
                            for (int c = 0; c < 3; ++c)
                                if (there >> c & 1) sum[c] += v[c];
                            for (U32 c = 0; c < N; ++c) n[c] += below ? below->n[from * N + c] : float(there >> c & 1);
                        }
                    const size_t to = size_t(y) * next.w + x;
                    std::copy_n(sum, 3, &next.sum[to * 3]);
                    std::copy_n(n, N, &next.n[to * N]);
                    for (U32 c = 0; c < N; ++c) hole = hole || !(n[c] > 0);
                }
                if (hole) holes = true;
            });
        }
        rows(w, h, [&](U32 y) {
            for (U32 x = 0; x < w; ++x) {
                const size_t i = size_t(y) * w + x;
                unsigned lacks = 7u & ~has(i);
                if (lacks == 7 && !gaps) continue;
                for (size_t l = 1; lacks && l <= made; ++l) {
                    const Level& L = levels[l - 1];
                    const size_t at = size_t(y >> l) * L.w + (x >> l);
                    for (U32 c = 0; c < 3; ++c)
                        if (lacks >> c & 1 && L.n[at * N + c % N] > 0) {
                            values[i * stride + c] = L.sum[at * 3 + c] / L.n[at * N + c % N];
                            lacks &= ~(1u << c);
                        }
                }
            }
        });
    }

    // The image's tiles cell by cell, each cell's row by row, as the work grid holds them.
    std::vector<U32> tileOrder(U32 cellSize) const {
        const U32 tilesX = (plan_->width + TileSize - 1) / TileSize, tilesY = (plan_->height + TileSize - 1) / TileSize;
        const U32 per = cellSize / TileSize;
        std::vector<U32> order;
        order.reserve(size_t(tilesX) * tilesY);
        for (U32 cy = 0; cy * per < tilesY; ++cy)
            for (U32 cx = 0; cx * per < tilesX; ++cx)
                for (U32 ty = cy * per; ty < std::min(tilesY, (cy + 1) * per); ++ty)
                    for (U32 tx = cx * per; tx < std::min(tilesX, (cx + 1) * per); ++tx) order.push_back(ty * tilesX + tx);
        return order;
    }

    // The samples a launch of a render gives each of its threads at the least (XPU2_SESSION_LAUNCH_SAMPLES).
    static U64 launchEach() {
        static const U64 each = [] { const char* v = std::getenv("XPU2_SESSION_LAUNCH_SAMPLES"); return U64(v && std::atoi(v) > 0 ? std::atoi(v) : 2); }();
        return each;
    }
    // How many chunks the next GPU launch takes: about one window of the GPU's
    // measured work; near the end, the share that lets both devices finish at
    // the same moment, given what the GPU already has queued. gpuRate and
    // queuedSamples in samples; a chunk of the range at the frontier holds a
    // tile's pixels times its samples.
    U32 launchSize(const RenderOptions& o, const Grid& grid, double gpuRate, const CpuLane& cpuLane, U64 queuedSamples,
                   std::chrono::steady_clock::time_point start, double realtimeItems = 0, const GpuLane* lane = nullptr, bool full = false,
                   bool counted = false) const {
        const GpuLane* const card = lane ? lane : gpu_;  // another graphics card's (multi_device.h), else the first
        U64 remainingChunks = 0;
        for (U32 i = 0; i < grid.cellCount(); ++i) remainingChunks += grid.remaining(i);
        if (!remainingChunks) return 0;
        const auto& ranges = grid.ranges();
        const U32 front = grid.frontier(Device::Gpu);
        const U32 itemsPerChunk = TilePixels * (ranges.empty() || front >= ranges.size() ? o.grid.samplesPerChunk : ranges[front].count);
        const U64 cap = card->maxChunksPerLaunch();
        // An adaptive pass is on the frame's critical path, but goes out in launches of about windowMs (the first
        // ones firstChunks) as a uniform frame's do: the progressive pictures are copied behind the queued launches,
        // so a pass sent whole showed nothing until it ended (a whole first pass of a large frame takes many seconds).
        // Never below two samples a launch thread: a launch with fewer leaves most of the GPU's threads idle, its time
        // the slowest path's, and its rate (which sizes the next ones) far under the GPU's.
        const U64 least = (U64(card->launchThreads()) * launchEach() + itemsPerChunk - 1) / itemsPerChunk;
        // Realtime: launches of about 15 ms at the GPU's rate (this frame's, else as earlier frames found it), so that an
        // edit cancels the frame within a launch or two and pictures go out between them: the GPU less full, the
        // answer sooner. Between one sample a launch thread and 128K samples (or the threads, where more): a launch with
        // fewer leaves most of the GPU idle, and its rate, which sizes the next ones, is never the GPU's (a heavy scene's
        // launches stayed at 8K samples, the GPU at a third of its rate, 570 launches for a frame).
        if (plan_->realtime) {
            const double rate = gpuRate ? gpuRate : card->rateHint();
            const double threads = double(card->launchThreads());
            const double samples = full ? 2.0 * card->fullLaunch()
                                        : std::clamp(rate > 0 ? rate * 0.015 : 32768.0, threads, std::max(131072.0, threads));
            const U64 chunks = std::max<U64>(1, U64(samples / (realtimeItems > 0 ? realtimeItems : double(itemsPerChunk))));
            return U32(std::min<U64>({chunks, cap, remainingChunks}));
        }
        if (counted) return U32(std::min<U64>(cap, remainingChunks));  // (by their samples, as they are claimed)
        if (plan_->adaptive) {
            const U64 want = gpuRate ? std::max<U64>(U64(gpuRate * o.windowMs / 1000.0 / itemsPerChunk), least) : U64(o.firstChunks);
            return U32(std::min<U64>({want, cap, remainingChunks}));
        }
        if (!gpuRate) return U32(std::min<U64>({cap, remainingChunks, std::max<U64>(o.firstChunks, least)}));
        U64 want = U64(gpuRate * o.windowMs / 1000.0 / itemsPerChunk);
        want = std::max<U64>(want, least);
        if (cpuLane.threads()) {
            const double elapsed = std::chrono::duration<double>(std::chrono::steady_clock::now() - start).count();
            const double cpuRate = elapsed > 0.01 ? double(cpuLane.counters.samples.load()) / elapsed : 0;
            const double remainingItems = double(remainingChunks) * itemsPerChunk;
            // GPU share L so that (queued + L) / gpuRate == (remaining - L) / cpuRate.
            const double share = (remainingItems * gpuRate - double(queuedSamples) * cpuRate) / (gpuRate + cpuRate);
            if (share <= 0) return 0;
            want = std::min<U64>(want, U64(share / itemsPerChunk) + 1);
        }
        return U32(std::min<U64>({want, cap, remainingChunks}));
    }

    cpu::PlanView plan_;
    const CpuScene& cpuScene_;
    GpuLane* gpu_;
    Ownership ownership_;
    // A frame's film rows (pixels [first, second)): a share's region's, else every pixel. And a share's film, kept.
    std::pair<size_t, size_t> band_{0, 0};
    std::unique_ptr<HostFilm> shareFilm_;
    std::unique_ptr<HostFilm> held_;  // the last frame's, for one that goes on from it (RenderOptions::keepsFilm), and whether the processor
    bool heldTouched_ = false;        // has samples in it
    std::vector<U32> wentOnFrom_;
    std::vector<float> suitability_;  // the indexer's probabilities of the grid's cells (device_suit.h), from its first frame
    double deviceRatio_ = 0;
    std::unique_ptr<CpuLane> cpu_;  // persistent workers (spec §4)
    DWORD_PTR cpuAffinity_ = 0;
    std::unique_ptr<Pool> pool_;  // the adaptive error trees
    // activity(): the frame's CPU lane and the GPU's queued launches' cells.
    mutable std::mutex activityMutex_;
    const CpuLane* activeLane_ = nullptr;
    std::deque<std::vector<U32>> gpuFlights_;
    std::vector<U32> live_;  // liveTiles()
    std::atomic<U32> retired_{0};  // retiredPasses()
    std::atomic<U32> pictured_{NotPictured};  // picturedPasses()
    bool fromTheFirst_ = true;  // whether the frame's samples begin at each pixel's first (RenderOptions::sampleFirst)
    std::atomic<U32> whole_{0};               // wholePasses()
    U32 cellSize_ = 64;
    HandoffTiles handoff_;  // handoff(): where the GPU's deferred and provisional samples wait
};

}  // namespace xpu2::interactive::async
