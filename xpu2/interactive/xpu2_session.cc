// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// XPU2's preview session for MoonRay for Modo: the kit's persistent preview protocol v1
// (native-port/persistent_session.inc) rendered by the asynchronous renderer. No Modo API.
//
//   moonray_xpu2 -in <scene> [-in <scene> ...] -out <image> -exec_mode <mode> [-info] [-threads <n>]
//       With MOONRAY_MODO_SESSION set, the preview session; without it, the kit's own MoonRay renders the scene
//       (MOONRAY_XPU2_MOONRAY names its moonray.exe).
//   moonray_xpu2 --compile-shaders
//       Compiles the GPU programs into OptiX's disk cache, printing progress: about an hour the first time, then
//       cached for every session after. A mark of it is left (shaderMark) for this driver and these programs.
//   moonray_xpu2 --shaders-compiled
//   moonray_xpu2 --list-devices   (the processor groups and graphics cards, one a line, for Device Management)
//   moonray_xpu2 rhizome node | master | id | trust | approve | revoke | status   (a frame across machines: rhizome_session.inc, RHIZOME.md)
//       Exits 0 when the mark is there for every kind of card in the machine, 4 when it is out of date (other
//       programs, another driver, or a kind of card it was not compiled for), 3 when there is none.
//
// Where XPU2 does not render a scene (PATH_TRACER.md says what it renders), its GPU programs are not compiled yet,
// or the GPU fails, the session prints "@@MODO_XPU2 FALLBACK <reason>" and ends: the kit then starts MoonRay in its
// place. The picture goes out through shared memory with its rows in MoonRay's film order, and the outlines of
// the work as @@MODO_TILES, the work grid's cells being rendered (its cellular rules move the CPU's workers from cell
// to cell), @@MODO_WORKERS: each CPU worker's 8-pixel tile, and @@MODO_GPU_WORKERS: the cells the GPU's queued
// launches hold (the private kit draws them in a colour of their own). Where the GPU has handed samples on and they
// still wait: @@MODO_DEFERRED_TILES, those it deferred to the CPU lane, and @@MODO_PROVISIONAL_TILES, its provisional
// samples not yet rendered again in full (the kit fills them orange and blue until they are).
// Winsock before windows.h (Rhizome, rhizome_session.inc).
#include <thread>
#include <future>
#include <winsock2.h>
#include <ws2tcpip.h>
#undef near  // windows.h's, which the integrator's names would meet
#undef far
#include <OpenImageDenoise/oidn.h>  // types only: the library is loaded at run time (CpuDenoiser)
#include "async_render.h"
#include "binary_records.h"
#include "visibility_first.h"
#include "outline_blocks.h"
#include "../../native-port/modo_protocol_line.h"
#include "../../native-port/modo_scene_memory.h"
#include "../../moonlightipr/session/display_lut.h"
#include "../../native-port/modo_shared_image.h"
#include "../../native-port/modo_film_image.h"
#include <OpenImageIO/imageio.h>
#include "aov_write.h"
#include "aov_deep_write.h"
#include "entity_classes.h"
#include "scene_objects.h"
#include "aov_display.h"
#include "../../rhea/rhea_realtime.h"
#include "../../rhea/lens_glow.h"
#include "../../rhea/rhea_cache.h"
#include "step_card.h"
#include <scene_rdl2/scene/rdl2/RenderOutput.h>
#include <scene_rdl2/scene/rdl2/rdl2.h>
#include <scene_rdl2/scene/rdl2/BinaryReader.h>
#include <algorithm>
#include <condition_variable>
#include <cstring>
#include <new>
#include <psapi.h>
#include <functional>
#include <dxgi.h>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <mutex>
#include <set>
#include <sstream>
#include <unordered_map>
#include <unordered_set>
using namespace xpu2::interactive;
namespace rdl = scene_rdl2::rdl2;
using Clock = std::chrono::steady_clock;
using async::TileSize;
using U32 = unsigned int;

namespace {

// Whether the scene's routing left objects to the CPU alone (logClasses, at each scene's preparation): a drag's frames
// then keep the CPU lane (rheaFrames).
bool sceneHasCpuAloneObjects = false;

fs::path executableFolder() {
    std::wstring path(32768, L'\0');
    const DWORD n = GetModuleFileNameW(nullptr, path.data(), DWORD(path.size()));
    path.resize(n);
    return fs::path(path).parent_path();
}

std::string fileText(const fs::path& path) {
    std::ifstream file(path, std::ios::binary);
    cpu::need(bool(file), "Cannot read " + path.string());
    return std::string((std::istreambuf_iterator<char>(file)), {});
}

// The session's memory ceiling (memoryCeiling), 0 before it is set.
size_t ceilingBytes = 0;

// A ceiling on the session's memory, its own job object's: past it Windows refuses an allocation, which the session
// reports as a fallback (main), where without it a scene asking for too much took memory the machine could not page
// out and froze it (his Lamborghini with its geometry budget raised to 16 GB). XPU2_SESSION_MEMORY_MB sets it; else the
// RAM free as the session starts, less a reserve for Windows and Modo meanwhile: a tenth of the machine's, 4 GB at least.
// It is on the session's RAM: what the graphics cards hold for it, which Windows counts as the process's memory as well, goes
// on top (memory_ceiling.h). Both were under it until 2026-12-24, and a machine with 16 GB free refused the driver its stacks.
void memoryCeiling() {
    MEMORYSTATUSEX status{};
    status.dwLength = sizeof status;
    if (!GlobalMemoryStatusEx(&status)) return;
    const size_t reserve = std::max<size_t>(size_t(status.ullTotalPhys / 10), 4ull << 30);
    size_t limit = status.ullAvailPhys > reserve + (2ull << 30) ? size_t(status.ullAvailPhys) - reserve : 2ull << 30;
    if (const char* mb = std::getenv("XPU2_SESSION_MEMORY_MB"))
        if (const long long n = std::atoll(mb); n > 0) limit = size_t(n) << 20;
    if (ceiling::begin(limit)) {
        ceilingBytes = limit;
        std::printf("MoonRay XPU2: memory ceiling %zu MB of RAM (%.1f GB of the machine's %.1f GB free), the graphics card's memory besides\n", limit >> 20,
                    double(status.ullAvailPhys) / (1 << 30), double(status.ullTotalPhys) / (1 << 30));
    } else {
        std::printf("MoonRay XPU2: no memory ceiling (the job object was refused: %lu)\n", GetLastError());
    }
}

// The ceiling lifted while a render's files are written, as far as the machine can spare, and set back once the last
// writer is done (a checkpoint is written beside the render). The user, 2026-12-20: "for writing exr the cap should be
// removed", "but there should be a safeguard where the users computer shouldn't run out of memory": raised by the RAM
// free as the files are written less a reserve for Windows and Modo (a 32nd of the machine's, 1 GB at least); with none
// to spare it stays, and a file that cannot be written is an error (aov_write.h), not a corrupt file. A 0.6.3.4 user's
// session, at 21917 MB of its 21918 MB ceiling as it finished, had every one of OpenEXR's compression buffers refused:
// its beauty was written corrupt, and denoising failed on it.
class WritingRoom {
public:
    WritingRoom() {
        std::lock_guard<std::mutex> lock(mutex());
        if (writers()++ || !ceilingBytes) return;
        MEMORYSTATUSEX status{};
        status.dwLength = sizeof status;
        if (!GlobalMemoryStatusEx(&status)) return;
        const size_t keep = std::max<size_t>(size_t(status.ullTotalPhys / 32), 1ull << 30);
        const size_t spare = status.ullAvailPhys > keep ? size_t(status.ullAvailPhys) - keep : 0;
        if (spare >= (64ull << 20)) lifted() = ceiling::lift(spare);
    }
    ~WritingRoom() {
        std::lock_guard<std::mutex> lock(mutex());
        if (--writers() == 0 && lifted()) {
            ceiling::lift(0);
            lifted() = false;
        }
    }
    WritingRoom(const WritingRoom&) = delete;
    WritingRoom& operator=(const WritingRoom&) = delete;

private:
    static std::mutex& mutex() {
        static std::mutex m;
        return m;
    }
    static int& writers() {
        static int n = 0;
        return n;
    }
    static bool& lifted() {
        static bool on = false;
        return on;
    }
};

// The session's committed memory now and at its peak, in MB.
// Where the scene's textures stand, for the MoonRay XPU2 Terminal: at a load (whole) and after each frame (what changes).
void logTextures(const cpu::Plan& plan, const async::GpuLane* card, bool whole) {
    std::vector<std::shared_ptr<texture::File>> files;
    for (auto* bindings : {&plan.diffuseMaps, &plan.emissionMaps})
        for (auto& pair : *bindings)
            if (std::find(files.begin(), files.end(), pair.second.file) == files.end()) files.push_back(pair.second.file);
    for (auto& file : plan.textures)
        if (std::find(files.begin(), files.end(), file) == files.end()) files.push_back(file);
    if (files.empty()) return;
    const texture::TextureReport r = texture::reportTextures(files, plan.realtime);
    const auto mb = [](uint64_t bytes) { return double(bytes) / (1 << 20); };
    if (whole) {
        std::printf("MoonRay XPU2: textures: %zu files (%zu 8-bit, %zu half, %zu float), %zu of them grey, %zu held in one channel, %zu float ones in half floats; at most %u pixels a side%s; finest levels %.0f MB if all read, coarser levels %.0f MB\n",
                    r.files, r.eightBit, r.half, r.floats, r.grey, r.oneChannel, r.rounded, r.largest, plan.realtime ? " in realtime" : "", mb(r.finest), mb(r.coarser));
        std::printf("MoonRay XPU2: textures could save: grey maps held in three channels as one %.0f MB, half-float maps held as floats as 16-bit %.0f MB, flat tiles of levels read whole about %.0f MB (read in %.3f s)\n",
                    mb(r.saveGrey), mb(r.saveHalf), mb(r.saveFlat), r.scanSeconds);
    }
    std::printf("MoonRay XPU2: textures in RAM: coarser levels %.0f MB, %llu of %llu finest tiles decoded (%.0f MB; %llu of them flat, one value each; %llu in floats, past half floats' range)\n", mb(r.coarser),
                (unsigned long long)r.tilesDecoded, (unsigned long long)r.tiles, mb(r.decoded), (unsigned long long)r.flatTiles, (unsigned long long)r.wideTiles);
    if (card) std::printf("MoonRay XPU2: textures on the card: %s\n", card->textureCardText().c_str());
    if (const std::string overflow = texture::overflowWords(); !overflow.empty()) std::printf("MoonRay XPU2: textures %s (texture overflow mode; %zu of %zu files compressed)\n", overflow.c_str(), r.compressed, r.files);
    std::fflush(stdout);
}

std::string memoryText() {
    PROCESS_MEMORY_COUNTERS_EX counters{};
    counters.cb = sizeof counters;
    if (!K32GetProcessMemoryInfo(GetCurrentProcess(), reinterpret_cast<PROCESS_MEMORY_COUNTERS*>(&counters), sizeof counters)) return "unknown";
    char text[200];
    std::snprintf(text, sizeof text, "%zu MB committed, %zu MB of it for the graphics card, %zu MB at most so far%s", counters.PrivateUsage >> 20,
                  ceiling::onCards() >> 20, counters.PeakPagefileUsage >> 20,
                  ceilingBytes ? (", of a " + std::to_string(ceilingBytes >> 20) + " MB ceiling on the rest").c_str() : "");
    return text;
}

// What a byte of prepared positions and triangles costs in all, in bytes of the session's memory: its tessellation's
// buffers, normals, texture coordinates and the CPU's acceleration structure besides (5.7 GB committed for 576 MB on a
// displaced, instanced test scene).
constexpr size_t GeometryFootprint = 11;  // 10.4 measured, and a margin
// The same on the card, compacted acceleration structures and their buffers: 6 measured (3.3 GB for 552 MB), and a margin;
// besides what the card holds whatever the geometry (GpuFixedBytes).
constexpr size_t GeometryVramFootprint = 7;
// What the card holds whatever the geometry: OptiX's stacks for every thread the card runs at once (about 45 KB each),
// the driver's own. About 8 GB on his RTX 3090.
constexpr size_t GpuFixedBytes = 8ull << 30;

// The largest graphics card's own memory (DXGI's dedicated video memory), 0 where it is not known.
size_t cardMemory() {
    static const size_t bytes = [] {
        HMODULE dxgi = LoadLibraryW(L"dxgi.dll");
        if (!dxgi) return size_t(0);
        using Create = HRESULT(WINAPI*)(REFIID, void**);
        const auto create = reinterpret_cast<Create>(GetProcAddress(dxgi, "CreateDXGIFactory1"));
        IDXGIFactory1* factory = nullptr;
        size_t most = 0;
        if (create && SUCCEEDED(create(__uuidof(IDXGIFactory1), reinterpret_cast<void**>(&factory)))) {
            IDXGIAdapter1* adapter = nullptr;
            for (UINT i = 0; factory->EnumAdapters1(i, &adapter) != DXGI_ERROR_NOT_FOUND; ++i) {
                DXGI_ADAPTER_DESC1 desc{};
                if (SUCCEEDED(adapter->GetDesc1(&desc))) most = std::max<size_t>(most, desc.DedicatedVideoMemory);
                adapter->Release();
            }
            factory->Release();
        }
        return most;
    }();
    return bytes;
}

// The prepared geometry a scene may have (cpu::Limits::bytes: its meshes' positions and triangles once tessellated and
// displaced, shared instances' once): XPU2_SESSION_GEOMETRY_MB when set (tests); else what the machine has room for,
// measured as each scene is prepared: the RAM free then, less a reserve for Windows and Modo (a sixteenth of the
// machine's, 2 GB at least) and for the GPU lane's pinned memory (a thirty-second, 1 to 2 GB), over GeometryFootprint, within the
// session's memory ceiling (memoryCeiling), between 256 MB and 64 GB. The card's share is routed, not refused (gpuGeometryBudget). A scene asking more falls back to XPU as it is
// prepared, where a fixed 1 GiB refused scenes the machine held easily, and more than the machine has froze it.
size_t geometryBudget() {
    if (const char* mb = std::getenv("XPU2_SESSION_GEOMETRY_MB"))
        if (const long long n = std::atoll(mb); n > 0) return std::min<size_t>(size_t(n) << 20, cpu::HardGeometryBytes);
    MEMORYSTATUSEX status{};
    status.dwLength = sizeof status;
    if (!GlobalMemoryStatusEx(&status)) return size_t(1) << 30;
    const size_t total = size_t(status.ullTotalPhys), free = size_t(status.ullAvailPhys);
    // The free RAM read already leaves out what Windows, Modo and this session hold. The reserve was a tenth (4 GB at least)
    // and an eighth (2 to 8 GB), 14.4 GB of a 64 GB machine: a 0.6.3.4 user's DeLorean with 12.4 GB free had a budget of
    // nothing, the 256 MB floor, and went to MoonRay XPU for 275 MB (about 3 GB in all) on pressing Render (2026-12-20).
    // The GPU lane pins 0.6 to 1.2 GB in such scenes.
    const size_t reserve = std::max<size_t>(total / 16, 2ull << 30) + std::clamp<size_t>(total / 32, 1ull << 30, 2ull << 30);
    size_t budget = (free > reserve ? free - reserve : 0) / GeometryFootprint;
    if (ceilingBytes) budget = std::min(budget, ceilingBytes / GeometryFootprint);
    return std::clamp<size_t>(budget, 256ull << 20, cpu::HardGeometryBytes);
}

// The geometry the card holds (cpu::Limits::gpuBytes): its memory less a fifth for the rest of the frame and Modo's
// viewport, over GeometryVramFootprint. Past it the largest meshes are left to the CPU lane (cpu::routeMeshes), where
// before the scene fell back whole. XPU2_SESSION_GPU_GEOMETRY_MB sets it (tests).
// The vertices and triangles the scene may have (cpu::Limits::vertices, ::triangles): as many as the card's geometry
// budget holds (gpuGeometryBudget), a position and a triangle each (12 + 12 bytes), never fewer than the fixed 16
// million it had (a smaller card keeps falling back where it did) nor more than OptiX takes. The fixed count sent a
// 24 GB card's replicator of 2,652 small copies to MoonRay XPU (the user, 2026-12-16: "the RTX 3090 has room").
// XPU2_SESSION_GEOMETRY_COUNT sets it (millions).
size_t geometryCountFor(size_t gpuBytes) {
    if (const char* m = std::getenv("XPU2_SESSION_GEOMETRY_COUNT"))
        if (const double n = std::atof(m); n > 0) return std::clamp<size_t>(size_t(n * 1e6), 1, cpu::HardGeometryCount);
    if (gpuBytes == ~size_t(0)) return cpu::DefaultGeometryCount;  // no card read: as before
    return std::clamp<size_t>(gpuBytes / 24, cpu::DefaultGeometryCount, cpu::HardGeometryCount);
}

size_t gpuGeometryBudget() {
    if (const char* mb = std::getenv("XPU2_SESSION_GPU_GEOMETRY_MB"))
        if (const long long n = std::atoll(mb); n > 0) return size_t(n) << 20;
    const size_t card = cardMemory();
    if (!card) return ~size_t(0);
    const size_t spare = card - card / 5;
    return std::max<size_t>(256ull << 20, (spare > GpuFixedBytes ? spare - GpuFixedBytes : 0) / GeometryVramFootprint);
}

// Where the preparation's time went (cpu::prepLaps): its stages and the parts within them, also when it stopped short.
void logPreparation(const char* how, double canonicalSeconds, double cpuSceneSeconds) {
    std::string laps;
    for (const auto& [what, s] : cpu::prepLaps().laps) {
        char text[160];
        std::snprintf(text, sizeof text, "%s%s %.3f s", laps.empty() ? "" : ", ", what.c_str(), s);
        laps += text;
    }
    if (cpuSceneSeconds >= 0)
        std::printf("MoonRay XPU2: %s: canonical %.3f s; plan: %s; CPU scene %.3f s\n", how, canonicalSeconds, laps.c_str(), cpuSceneSeconds);
    else
        std::printf("MoonRay XPU2: %s: canonical %.3f s; plan: %s\n", how, canonicalSeconds, laps.c_str());
    if (!cpu::prepLaps().parts.empty()) {
        std::string parts;
        for (const auto& [what, s] : cpu::prepLaps().parts) {
            char text[160];
            std::snprintf(text, sizeof text, "%s%s %.3f s", parts.empty() ? "" : ", ", what.c_str(), s);
            parts += text;
        }
        std::printf("MoonRay XPU2: within the plan: %s\n", parts.c_str());
    }
    std::printf("MoonRay XPU2: memory: %s\n", memoryText().c_str());
    std::fflush(stdout);
}

std::string oneLine(std::string text) {
    for (char& c : text)
        if (c == '\n' || c == '\r') c = ' ';
    return text.substr(0, 600);
}

// The renderer's files beside the executable (build_session.py lays them out): the program for every frame, its
// material module and the adaptive pass chain.
struct Programs {
    std::string uniform, material, chain, maps, lights, lobes, volumes, dwa, dwaLobes, extras, volumeMaps;
    std::string rhea;  // Rhea's light alone (async_rhea.cu); none in a folder made before it
    std::string lens;  // a vintage camera's lens (async_lens.cu), made ready for the first scene that has one; none before it
    std::string pose;  // a mesh given another pose (async_pose.cu): plain CUDA, no shader to compile; none before it
    std::string step;  // Rhea's drags drawn on the card (async_step.cu): plain CUDA as well; none before it
};
// Those files in the order Programs holds them.
std::vector<fs::path> programFiles(const fs::path& folder) {
    return {folder / "async_gpu.ptx", folder / "material" / "async_material.ptx", folder / "adaptive" / "async_adaptive.ptx",
            folder / "maps" / "async_maps.ptx", folder / "lights" / "async_lights.ptx", folder / "lobes" / "async_lobes.ptx",
            folder / "volumes" / "async_volumes.ptx", folder / "dwa" / "async_dwa.ptx", folder / "dwalobes" / "async_dwalobes.ptx",
            folder / "extras" / "async_extras.ptx", folder / "volumemaps" / "async_volumes.ptx", folder / "rhea" / "async_rhea.ptx",
            folder / "lens" / "async_lens.ptx", folder / "pose" / "async_pose.ptx", folder / "step" / "async_step.ptx"};
}
Programs programs(const fs::path& folder) {
    const std::vector<fs::path> f = programFiles(folder);
    return {fileText(f[0]), fileText(f[1]), fileText(f[2]), fileText(f[3]), fileText(f[4]), fileText(f[5]), fileText(f[6]), fileText(f[7]),
            fileText(f[8]), fileText(f[9]), fileText(f[10]), fs::exists(f[11]) ? fileText(f[11]) : std::string(),
            fs::exists(f[12]) ? fileText(f[12]) : std::string(), fs::exists(f[13]) ? fileText(f[13]) : std::string(),
            fs::exists(f[14]) ? fileText(f[14]) : std::string()};
}

// card: the graphics card, CUDA's numbering (multi_device.h).
// lane: its place among the lanes (0 the first); XPU2_SIMULATE_CARD_THREADS narrows it as a smaller card would be.
std::unique_ptr<async::GpuLane> gpuLane(const Programs& p, std::function<void(unsigned, unsigned)> progress = {}, int card = 0,
                                        int lane = 0) {
    async::GpuOptions options;
    options.device = card;
    options.lane = lane;
    // Made on the node nearest the card, where there are several (multi_device.h).
    options.node = gpu::cardNode(card, lane);
    multi::OnNode near(options.node);
    if (const unsigned threads = multi::simulatedEntry("XPU2_SIMULATE_CARD_THREADS", size_t(lane)))
        options.launchThreads = std::min(options.launchThreads, threads);
    options.compileProgress = std::move(progress);
    options.mapsPtx = p.maps;
    options.lightsPtx = p.lights;
    options.lobesPtx = p.lobes;
    options.volumesPtx = p.volumes;
    options.volumeMapsPtx = p.volumeMaps;
    options.dwaPtx = p.dwa;
    options.dwaLobesPtx = p.dwaLobes;
    options.extrasPtx = p.extras;
    options.rheaPtx = p.rhea;
    options.lensPtx = p.lens;
    options.posePtx = p.pose;
    options.stepPtx = p.step;
    return std::make_unique<async::GpuLane>(p.uniform, p.material, p.chain, options);
}

// OptiX hands out compile tasks whether or not its disk cache holds a program, so whether it does is kept as a mark
// of our own: a file named for the programs' text and the graphics driver (a new driver empties OptiX's cache),
// left once they have compiled.
// It also says, inside, which programs and which driver it was for: a mark that is not this one tells why they are out of
// date (shadersCompiled).
struct ShaderStamp {
    std::uint64_t programs = 0, driver = 0;
    fs::path mark;
};
ShaderStamp shaderStamp(const Programs& p) {
    ShaderStamp stamp;
    std::uint64_t h = 1469598103934665603ull;
    auto mix = [&](const void* data, size_t n) {
        for (size_t i = 0; i < n; ++i) h = (h ^ static_cast<const unsigned char*>(data)[i]) * 1099511628211ull;
    };
    for (const std::string* s : {&p.uniform, &p.material, &p.chain, &p.maps, &p.lights, &p.lobes, &p.volumes, &p.dwa, &p.dwaLobes, &p.extras, &p.volumeMaps}) mix(s->data(), s->size());
    // A test build's lower OptiX optimization (XPU2_OPTIX_LEVEL, async_gpu.h) is another program in OptiX's cache.
    if (const char* level = std::getenv("XPU2_OPTIX_LEVEL")) {
        const std::string l = level;
        mix(l.data(), l.size());
    }
    if (const char* levels = std::getenv("XPU2_OPTIX_LEVELS")) {
        const std::string l = std::string("levels ") + levels;
        mix(l.data(), l.size());
    }
    // So is a diagnostic build's with OptiX's exceptions (XPU2_OPTIX_EXCEPTIONS).
    if (std::getenv("XPU2_OPTIX_EXCEPTIONS")) mix("exceptions", 10);
    // And the cache they are compiled into (async::optixCacheFolder: XPU2's own since 0.6.4, OptiX's shared one before):
    // a mark of programs compiled into another cache says nothing of this one.
    {
        const std::string cache = async::optixCacheFolder();
        mix(cache.data(), cache.size());
    }
    stamp.programs = h;
    wchar_t system[MAX_PATH] = {};
    GetSystemDirectoryW(system, MAX_PATH);
    WIN32_FILE_ATTRIBUTE_DATA driver{};
    if (GetFileAttributesExW((fs::path(system) / "nvcuda.dll").c_str(), GetFileExInfoStandard, &driver))
        mix(&driver.ftLastWriteTime, sizeof(driver.ftLastWriteTime)), mix(&driver.nFileSizeLow, sizeof(driver.nFileSizeLow));
    {
        const std::uint64_t programs = stamp.programs;
        stamp.driver = (std::uint64_t(driver.ftLastWriteTime.dwHighDateTime) << 32 | driver.ftLastWriteTime.dwLowDateTime) ^ driver.nFileSizeLow;
        stamp.programs = programs;
    }
    const char* local = std::getenv("LOCALAPPDATA");
    char name[32];
    std::snprintf(name, sizeof(name), "%016llx.compiled", (unsigned long long)h);
    stamp.mark = fs::u8path(local ? local : ".") / "MoonRayForModo" / "xpu2-shaders" / name;
    // XPU2_SHADER_MARKS: the marks kept in that folder instead (a test of a machine with none compiled, OptiX's own cache
    // left as it is).
    if (const char* marks = std::getenv("XPU2_SHADER_MARKS"); marks && *marks) stamp.mark = fs::u8path(marks) / name;
    return stamp;
}
fs::path shaderMark(const Programs& p) { return shaderStamp(p).mark; }

// A kind of graphics card, by its name: OptiX's cache holds the programs for each kind, cards of one kind sharing them.
// A simulated lane (XPU2_SIMULATE_CARDS) is the first card's kind.
std::string cardKind(int ordinal) {
    static const std::vector<gpu::CardInfo> infos = gpu::cardInfos();
    if (ordinal >= 0 && size_t(ordinal) < infos.size() && !infos[size_t(ordinal)].name.empty()) return infos[size_t(ordinal)].name;
    return infos.empty() || infos[0].name.empty() ? std::string("graphics card") : infos[0].name;
}

// The kinds of card a mark says the programs were compiled for: a line "card <name>" each, after the programs and
// driver. A mark from before the lines (one compile for the first card, and the others with it) is the first card's.
std::set<std::string> compiledKinds(const fs::path& mark) {
    std::set<std::string> kinds;
    std::ifstream file(mark);
    if (!file) return kinds;
    std::string line;
    while (std::getline(file, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        if (line.rfind("card ", 0) == 0 && line.size() > 5) kinds.insert(line.substr(5));
    }
    if (kinds.empty()) kinds.insert(cardKind(0));
    return kinds;
}

void markCompiled(const Programs& p, const std::set<std::string>& kinds) {
    std::error_code ignored;
    const ShaderStamp stamp = shaderStamp(p);
    fs::create_directories(stamp.mark.parent_path(), ignored);
    std::ofstream file(stamp.mark);
    file << "compiled\n" << stamp.programs << ' ' << stamp.driver << '\n';
    for (const std::string& kind : kinds) file << "card " << kind << '\n';
}

// The kinds of the machine's cards, switched on or not, that the mark does not hold: each needs compiling.
std::vector<std::pair<int, std::string>> uncompiledCards(const fs::path& mark, bool every = true) {
    const std::set<std::string> held = fs::exists(mark) ? compiledKinds(mark) : std::set<std::string>{};
    std::vector<std::pair<int, std::string>> out;
    std::set<std::string> listed;
    for (int card : multi::cardOrdinals(gpu::cardCount(), every)) {
        if (!gpu::supported(card)) continue;  // older than XPU2's programs can run on: never compiled for
        const std::string kind = cardKind(card);
        if (!held.count(kind) && listed.insert(kind).second) out.emplace_back(card, kind);
    }
    return out;
}

// --compile-shaders: the GPU programs into OptiX's disk cache, with progress as it goes.
// The shader compile's memory (asked 2026-11-07: "i dont want my computer to crash"). A map callable called from inside
// the volume march took OptiX's compile past 44 GB; with the map program built into the volume module instead, the whole
// compile peaked at 4.2 GB and took 8 minutes (RTX 3090, 2026-11-07). Before it begins: free RAM at least what it needs
// (CompileNeedGB, XPU2_COMPILE_NEED_GB another; XPU2_COMPILE_ANYWAY=1 skips the check), else a message and exit 3. While
// it runs: free RAM looked at each second, and under the floor (a twentieth of the machine's, at least 2 GB) the compile
// stops itself (exit 4) before Windows runs out; OptiX's cache keeps the modules it finished, so compiling again goes on
// from there. (Its tasks also wait while RAM is short: GpuLane::compileMemoryRoom.)
// Twice the measured peak, for drivers and cards that compile larger.
constexpr double CompileNeedGB = 8.0;
// Low memory (XPU2_COMPILE_LOW_MEMORY=1: one module at a time, async_gpu.h): what the largest module alone takes, with
// the same margin.
constexpr double CompileNeedLowGB = 6.0;
// A whole compile's peak (8.5 GB, 2026-11-27, RTX 3090): below it and the floor, a compile run on its own goes one module
// at a time (compileShaders).
constexpr double CompilePeakGB = 9.0;
class CompileGuard {
public:
    CompileGuard() = default;
    ~CompileGuard() {
        stop_ = true;
        if (watch_.joinable()) watch_.join();
    }
    // Whether there is room to begin; the watch started if so.
    bool room() {
        MEMORYSTATUSEX m = status();
        const double freeGB = gb(m.ullAvailPhys), totalGB = gb(m.ullTotalPhys);
        const char* low = std::getenv("XPU2_COMPILE_LOW_MEMORY");
        double need = low && low[0] == '1' ? CompileNeedLowGB : CompileNeedGB;
        if (const char* n = std::getenv("XPU2_COMPILE_NEED_GB")) need = std::max(1.0, std::atof(n));
        const bool anyway = std::getenv("XPU2_COMPILE_ANYWAY") && std::getenv("XPU2_COMPILE_ANYWAY")[0] == '1';
        floor_ = std::max(2.0, totalGB / 20.0);
        least_ = freeGB;
        if (freeGB < need && !anyway) {
            std::printf("MoonRay XPU2 shaders: not compiled: not enough free memory (%.1f GB free of %.1f GB; the compile needs about %.0f GB). "
                        "Close other programs and compile again.\n",
                        freeGB, totalGB, need);
            std::fflush(stdout);
            return false;
        }
        watch_ = std::thread([this] {
            while (!stop_) {
                const double f = gb(status().ullAvailPhys);
                if (f < least_) least_ = f;
                if (f < floor_) {
                    std::printf("MoonRay XPU2 shaders: stopped: memory ran low (%.1f GB free); the modules compiled so far are kept, "
                                "compile again with more memory free\n",
                                f);
                    std::fflush(stdout);
                    std::_Exit(4);
                }
                std::this_thread::sleep_for(std::chrono::seconds(1));
            }
        });
        return true;
    }
    double peakGB() const {
        PROCESS_MEMORY_COUNTERS c{};
        c.cb = sizeof c;
        return K32GetProcessMemoryInfo(GetCurrentProcess(), &c, sizeof c) ? gb(c.PeakPagefileUsage) : 0.0;
    }
    double leastFreeGB() const { return least_; }
private:
    static MEMORYSTATUSEX status() {
        MEMORYSTATUSEX m{};
        m.dwLength = sizeof m;
        GlobalMemoryStatusEx(&m);
        return m;
    }
    static double gb(unsigned long long b) { return double(b) / double(1ull << 30); }
    std::thread watch_;
    std::atomic<bool> stop_{false};
    std::atomic<double> least_{0.0};
    double floor_ = 2.0;
};

// The machine's cards, each named, that are too old for XPU2's programs (gpu::supported); empty where none is.
std::string olderCards() {
    std::string names;
    for (int card = 0; card < gpu::cardCount(); ++card)
        if (!gpu::supported(card)) names += (names.empty() ? "" : ", ") + cardKind(card);
    return names;
}

int compileShaders(const fs::path& folder) {
    const auto began = Clock::now();
    auto seconds = [&] { return std::chrono::duration<double>(Clock::now() - began).count(); };
    // Cards, but none XPU2's programs run on (a GTX 1080 Ti): nothing to compile, and the processor renders.
    if (gpu::cardCount() > 0 && !gpu::anySupported()) {
        std::cout << "MoonRay XPU2 shaders: not needed: " << olderCards()
                  << " is older than XPU2's GPU programs run on (an RTX 20 series card or newer); XPU2 renders on the processor"
                  << std::endl;
        return 0;
    }
    try {
        const Programs p = programs(folder);
        std::cout << "MoonRay XPU2 shaders: compiling (about an hour the first time; at once when OptiX's cache has them)"
                  << std::endl;
        double last = 0;
        auto progress = [&](unsigned done, unsigned waiting) {
            if (seconds() - last < 10) return;
            last = seconds();
            // The compile's memory too (its committed RAM now and at most), after the time: the kit reads the counts and
            // the seconds by their places (moonray_xpu2.py's _counts).
            PROCESS_MEMORY_COUNTERS m{};
            m.cb = sizeof m;
            const bool known = K32GetProcessMemoryInfo(GetCurrentProcess(), &m, sizeof m);
            std::printf("MoonRay XPU2 shaders: %u compile tasks done, %u waiting, %.0f s, memory %.1f GB (at most %.1f GB)\n", done, waiting, last,
                        known ? double(m.PagefileUsage) / double(1ull << 30) : 0.0, known ? double(m.PeakPagefileUsage) / double(1ull << 30) : 0.0);
            std::fflush(stdout);
        };
        // Every kind of graphics card in the machine, switched on or not (multi_device.h), that the mark does not hold
        // yet: OptiX's cache holds the programs for each kind of card, so a card switched on later renders at once, and
        // a kind compiled before is not compiled again. Each kind is added to the mark as it is done.
        const fs::path mark = shaderMark(p);
        std::set<std::string> kinds = fs::exists(mark) ? compiledKinds(mark) : std::set<std::string>{};
        const auto missing = uncompiledCards(mark);
        if (missing.empty() && fs::exists(mark)) {
            std::printf("MoonRay XPU2 shaders: up to date for every graphics card\n");
            return 0;
        }
        // Run on its own (Compile XPU2 Shaders.cmd, or by hand: the kit says which itself): one module at a time where free
        // RAM is short of a whole compile's peak above the guard's floor, as the kit chooses (moonray_xpu2.py).
        if (!std::getenv("XPU2_COMPILE_LOW_MEMORY")) {
            MEMORYSTATUSEX m{};
            m.dwLength = sizeof m;
            if (GlobalMemoryStatusEx(&m)) {
                const double freeGB = double(m.ullAvailPhys) / double(1ull << 30), totalGB = double(m.ullTotalPhys) / double(1ull << 30);
                const bool low = freeGB < CompilePeakGB + std::max(2.0, totalGB / 20.0);
                _putenv_s("XPU2_COMPILE_LOW_MEMORY", low ? "1" : "0");
                std::printf("MoonRay XPU2 shaders: %.1f GB free of %.0f GB: %s\n", freeGB, totalGB,
                            low ? "one module at a time (low memory)" : "every module at once");
                std::fflush(stdout);
            }
        }
        // Memory (CompileGuard): not begun without the RAM it needs, stopped before the machine runs short.
        CompileGuard guard;
        if (!guard.room()) return 3;
        // Rhea's light too (async_rhea.cu, half a minute), which otherwise compiles beside a realtime session's first drags, and
        // a vintage camera's lens (async_lens.cu), which otherwise compiles as the first scene with one is made ready. Neither
        // is in the mark: a machine that has the rest compiled is not told to compile again for it.
        auto compile = [&](int card) {
            const auto lane = gpuLane(p, progress, card);
            lane->rheaLightReady(true);
            lane->lensAhead();
        };
        if (missing.empty()) {
            compile(0);
            kinds.insert(cardKind(0));
        }
        for (const auto& [card, kind] : missing) {
            std::printf("MoonRay XPU2 shaders: graphics card %d (%s)\n", card, kind.c_str());
            std::fflush(stdout);
            compile(card);
            kinds.insert(kind);
            markCompiled(p, kinds);
        }
        markCompiled(p, kinds);
        std::printf("MoonRay XPU2 shaders: compiled in %.0f s (memory at most %.1f GB, the machine's least free %.1f GB)\n", seconds(),
                    guard.peakGB(), guard.leastFreeGB());
        return 0;
    } catch (const std::exception& e) {
        std::cerr << "MoonRay XPU2 shaders: " << e.what() << std::endl;
        return 1;
    }
}

// --list-devices: a line for each processor group (group, its number or simulated place, its processors, the
// processor's name) and each graphics card (card, CUDA's number or simulated lane, its UUID, its memory in bytes, its
// name), tab-separated. Simulated groups and lanes (XPU2_SIMULATE_GROUPS, XPU2_SIMULATE_CARDS) are listed as
// they render, so Device Management can be tried on a machine without them.
int listDevices() {
    const std::string cpu = multi::processorName();
    const bool simulatedGroups = multi::simulated("XPU2_SIMULATE_GROUPS") > 1;
    const auto& groups = multi::allGroups();
    for (size_t i = 0; i < groups.size(); ++i)
        std::printf("group\t%u\t%u\t%s\n", simulatedGroups ? unsigned(i) : unsigned(groups[i].number), groups[i].processors, cpu.c_str());
    const std::vector<gpu::CardInfo> cards = gpu::cardInfos();
    if (const unsigned n = multi::simulated("XPU2_SIMULATE_CARDS"); n > 1 && !cards.empty()) {
        for (unsigned k = 0; k < n; ++k)
            std::printf("card\t%u\t%s-%u\t%zu\t%s (simulated %u)\n", k, cards[0].uuid.c_str(), k, cards[0].bytes, cards[0].name.c_str(), k + 1);
    } else {
        for (size_t k = 0; k < cards.size(); ++k)
            std::printf("card\t%zu\t%s\t%zu\t%s\n", k, cards[k].uuid.c_str(), cards[k].bytes, cards[k].name.c_str());
    }
    std::fflush(stdout);
    return 0;
}

int shadersCompiled(const fs::path& folder) {
    if (gpu::cardCount() > 0 && !gpu::anySupported()) {
        std::cout << "MoonRay XPU2 shaders: not needed: " << olderCards() << " is too old for them; the processor renders" << std::endl;
        return 0;
    }
    try {
        const ShaderStamp stamp = shaderStamp(programs(folder));
        if (fs::exists(stamp.mark)) {
            // These programs and this driver, but a kind of card in the machine not compiled for (one added since):
            // out of date, naming it, and Compile XPU2 Shaders compiles that kind alone.
            const auto missing = uncompiledCards(stamp.mark);
            if (!missing.empty()) {
                std::string names;
                for (const auto& [card, kind] : missing) names += (names.empty() ? "" : ", ") + kind;
                std::cout << "MoonRay XPU2 shaders: out of date: new graphics card " << names << std::endl;
                return 4;
            }
            std::cout << "MoonRay XPU2 shaders: compiled" << std::endl;
            return 0;
        }
        // Not these, but compiled before: out of date (exit 4), and why, by the newest mark that says what it was for.
        std::error_code ignored;
        fs::path newest;
        fs::file_time_type when{};
        for (const auto& entry : fs::directory_iterator(stamp.mark.parent_path(), ignored)) {
            if (entry.path().extension() != ".compiled") continue;
            const auto written = entry.last_write_time(ignored);
            if (newest.empty() || written > when) {
                newest = entry.path();
                when = written;
            }
        }
        if (newest.empty()) {
            std::cout << "MoonRay XPU2 shaders: not compiled" << std::endl;
            return 3;
        }
        std::ifstream file(newest);
        std::string word;
        std::uint64_t oldPrograms = 0, oldDriver = 0;
        const bool said = bool(file >> word >> oldPrograms >> oldDriver);
        const char* why = !said ? "" : oldPrograms == stamp.programs ? ": new graphics driver" : oldDriver == stamp.driver ? ": XPU2 updated" : ": XPU2 and graphics driver updated";
        std::cout << "MoonRay XPU2 shaders: out of date" << why << std::endl;
        return 4;
    } catch (const std::exception& e) {
        std::cerr << "MoonRay XPU2 shaders: " << e.what() << std::endl;
        return 1;
    }
}

// Without a session, the kit's MoonRay renders the scene with the same arguments.
int passThrough(int argc, char** argv) {
    const char* moonray = std::getenv("MOONRAY_XPU2_MOONRAY");
    if (!moonray) {
        std::cerr << "MoonRay XPU2 renders previews only; MOONRAY_XPU2_MOONRAY names the MoonRay for the rest" << std::endl;
        return 2;
    }
    std::wstring command = L"\"" + fs::u8path(moonray).wstring() + L"\"";
    for (int i = 1; i < argc; ++i) command += L" \"" + fs::u8path(argv[i]).wstring() + L"\"";
    STARTUPINFOW si{};
    si.cb = sizeof(si);
    PROCESS_INFORMATION pi{};
    if (!CreateProcessW(nullptr, command.data(), nullptr, nullptr, TRUE, 0, nullptr, nullptr, &si, &pi)) return 2;
    WaitForSingleObject(pi.hProcess, INFINITE);
    DWORD code = 1;
    GetExitCodeProcess(pi.hProcess, &code);
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    return int(code);
}

struct Args {
    std::vector<std::string> scenes;
    unsigned threads = 0;
    std::string out;
};
Args parse(int argc, char** argv) {
    Args a;
    for (int i = 1; i < argc; ++i) {
        const std::string k = argv[i];
        if (k == "-in" && i + 1 < argc) a.scenes.push_back(argv[++i]);
        else if (k == "-threads" && i + 1 < argc) a.threads = unsigned(std::stoul(argv[++i]));
        else if (k == "-out" && i + 1 < argc) a.out = argv[++i];
        else if (k == "-exec_mode" && i + 1 < argc) ++i;
    }
    return a;
}

// The geometry's binary scene (RDLB) as the kit hands it over in shared memory, "modo-memory-rdlb:<length>:<name>":
// read as MoonRay reads the file (BinaryReader), without the gigabyte or so of a heavy scene's geometry going to the
// disk and back.
bool modoBinaryMemory(const std::string& ref) { return ref.rfind("modo-memory-rdlb:", 0) == 0; }
// The view of a mapping, let go with it.
struct MappedView {
    HANDLE mapping;
    const void* data;
    ~MappedView() {
        if (data) UnmapViewOfFile(data);
        CloseHandle(mapping);
    }
};
// A binary scene as it lies in memory: two big-endian lengths, the manifest's and the payload's, then each (rdlb.py;
// BinaryReader::fromStream).
void readBinaryScene(rdl::SceneContext& context, const unsigned char* data, std::uint64_t size) {
    auto length = [&](size_t at) { std::uint64_t v = 0; for (int k = 0; k < 8; ++k) v = (v << 8) | data[at + k]; return v; };
    const std::uint64_t manifest = length(0), payload = length(8);
    if (manifest > size - 16 || payload > size - 16 - manifest) throw std::runtime_error("Shared binary scene is truncated");
    readBinaryRecords(context, data + 16, size_t(manifest), data + 16 + manifest, size_t(payload));
}
// The same in a file (the scene as it was last written, which the kit has a start begin with: head_start.py), mapped: its
// lists go to the scene as from shared memory.
bool modoBinaryFile(const std::string& ref) { return ref.size() > 5 && ref.compare(ref.size() - 5, 5, ".rdlb") == 0; }
void readBinaryFile(rdl::SceneContext& context, const std::string& name) {
    lights::build::bringIn(name);
    HANDLE file = CreateFileW(fs::u8path(name).c_str(), GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_DELETE, nullptr, OPEN_EXISTING, 0, nullptr);
    if (file == INVALID_HANDLE_VALUE) throw std::runtime_error("Cannot open the binary scene " + name);
    LARGE_INTEGER size{};
    HANDLE mapping = GetFileSizeEx(file, &size) && size.QuadPart >= 16 ? CreateFileMappingW(file, nullptr, PAGE_READONLY, 0, 0, nullptr) : nullptr;
    CloseHandle(file);
    if (!mapping) throw std::runtime_error("Cannot map the binary scene " + name);
    const MappedView view{mapping, MapViewOfFile(mapping, FILE_MAP_READ, 0, 0, 0)};
    if (!view.data) throw std::runtime_error("Cannot map the binary scene " + name);
    readBinaryScene(context, static_cast<const unsigned char*>(view.data), std::uint64_t(size.QuadPart));
}
void readBinaryMemory(rdl::SceneContext& context, const std::string& ref) {
    const size_t start = 17, split = ref.find(':', start);
    if (split == std::string::npos) throw std::runtime_error("Invalid shared binary scene reference");
    const std::string count = ref.substr(start, split - start), name = ref.substr(split + 1);
    if (count.empty() || count.size() > 15 || count.find_first_not_of("0123456789") != std::string::npos ||
        name.rfind("Local\\MoonRayForModoScene_", 0) != 0 ||
        name.find_first_not_of("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_\\") != std::string::npos)
        throw std::runtime_error("Invalid shared binary scene name");
    const auto size = std::stoull(count);
    if (size < 16 || size > (64ull << 30)) throw std::runtime_error("Shared binary scene of an invalid size");
    HANDLE mapping = OpenFileMappingA(FILE_MAP_READ, FALSE, name.c_str());
    if (!mapping) throw std::runtime_error("Shared binary scene unavailable");
    const MappedView view{mapping, MapViewOfFile(mapping, FILE_MAP_READ, 0, 0, size_t(size))};
    if (!view.data) throw std::runtime_error("Cannot map shared binary scene");
    readBinaryScene(context, static_cast<const unsigned char*>(view.data), size);
}

// What a start on this scene read from the disk, for the kit to have in the system's memory the next time Modo opens the
// scene (opening.py): the program's own files, its GPU programs, the kept tessellations, the lights' pictures and OptiX's
// cache, a line a file, in the file XPU2_SESSION_FILES_NOTE names. Written once the tessellations made now are in the cache, and
// again where a later plan of the session took others.
void noteFiles(const cpu::Plan& plan) {
    static const std::wstring to = [] {
        const wchar_t* named = _wgetenv(L"XPU2_SESSION_FILES_NOTE");
        return std::wstring(named ? named : L"");
    }();
    if (to.empty()) return;
    static std::mutex lock;
    static std::set<fs::path> pictures, noted;
    std::lock_guard<std::mutex> g(lock);
    for (const auto& image : plan.lightImages) pictures.insert(fs::u8path(image->key.substr(0, image->key.find('|'))));
    std::set<fs::path> now = cpu::meshShapes().files();  // each mesh's as it is now: not every pose it had
    now.insert(pictures.begin(), pictures.end());
    if (now == noted) return;
    noted = std::move(now);
    std::string text;
    const auto line = [&text](const fs::path& file) { text += file.u8string() + "\n"; };
    wchar_t windows[MAX_PATH] = L"";
    const size_t below = GetSystemWindowsDirectoryW(windows, MAX_PATH);
    HMODULE modules[1024];
    DWORD held = 0;
    if (K32EnumProcessModules(GetCurrentProcess(), modules, sizeof modules, &held))
        for (DWORD k = 0; k < std::min<DWORD>(1024, held / sizeof modules[0]); ++k) {
            std::wstring name(32768, L'\0');
            name.resize(GetModuleFileNameW(modules[k], name.data(), DWORD(name.size())));
            // Windows' own are there already; the graphics driver's stand among them.
            if (_wcsnicmp(name.c_str(), windows, below) == 0 && name.find(L"DriverStore") == std::wstring::npos) continue;
            line(name);
        }
    std::wstring self(32768, L'\0');
    self.resize(GetModuleFileNameW(nullptr, self.data(), DWORD(self.size())));
    std::error_code none;
    for (const auto& file : programFiles(fs::path(self).parent_path()))
        if (fs::exists(file, none)) line(file);
    // The small ones of the meshes' in one file of their own (cpu::KeptBundle), named in their place.
    std::vector<std::pair<std::string, std::uint64_t>> small;
    std::uint64_t together = 0;
    for (const auto& file : noted) {
        const std::uint64_t size = file.extension() == ".x2g" ? std::uint64_t(fs::file_size(file, none)) : 0;
        if (size && size != std::uint64_t(-1) && size <= cpu::KeptBundle::Small && together + size <= cpu::KeptBundle::Most) small.emplace_back(file.stem().string(), size), together += size;
    }
    const bool bundled = small.size() >= cpu::KeptBundle::Few && !cpu::KeptBundle::place().empty();
    std::set<std::string> within;
    if (bundled)
        for (const auto& one : small) within.insert(one.first);
    if (bundled) line(cpu::KeptBundle::place());
    for (const auto& file : noted)
        if (file.extension() != ".x2g" || !within.count(file.stem().string())) line(file);
    if (const fs::path cache = fs::path(async::optixCacheFolder()) / "optix7cache.db"; fs::exists(cache, none)) line(cache);
    if (!bundled) small.clear();
    cpu::cacheWrite([text = std::move(text), small = std::move(small)] {
        const fs::path path(to), part(to + L".part");
        std::error_code ignored;
        fs::create_directories(path.parent_path(), ignored);
        cpu::KeptBundle::write(small);
        for (const auto& one : small) fs::last_write_time(cpu::geometryCacheFolder() / (one.first + ".x2g"), fs::file_time_type::clock::now(), ignored);
        {
            std::ofstream out(part, std::ios::binary | std::ios::trunc);
            out << text;
            if (!out) return;
        }
        fs::rename(part, path, ignored);
    });
}

// What the scene's geometry comes to as it is rendered, for the kit's Diagnostics (facts.py), once a plan is made: a line of its own,
// "@@MODO_XPU2 GEOMETRY" with the triangles drawn (each placement's counted) and held, the hairs and curves drawn and held, the points
// drawn, the megabytes held and the meshes left to the processor; then, a bar before each, the geometries with the most in them: how
// much is drawn of it, how much of it is held, and its name.
void tellGeometry(const cpu::Plan& plan) {
    struct Sum {
        size_t drawn = 0, held = 0;
    };
    std::unordered_map<std::string, Sum> by;
    std::unordered_set<const cpu::MeshData*> seen;
    Sum triangles, curves, points;
    const std::string* last = nullptr;
    Sum* own = nullptr;
    const cpu::MeshData* before = nullptr;
    for (const auto& mesh : plan.meshes) {
        if (mesh.volume >= 0 || !mesh.data) continue;  // (a volume's bounds)
        const cpu::MeshData& d = *mesh.data;
        const size_t count = d.points ? d.points : d.curveBasis ? d.curveSpanCounts.size() : d.triangles.size();
        Sum& kind = d.points ? points : d.curveBasis ? curves : triangles;
        // (An instancer's placements come one after another.)
        if (!last || *last != mesh.geometry) own = &by[mesh.geometry], last = &mesh.geometry;
        kind.drawn += count, own->drawn += count;
        if (&d != before && seen.insert(&d).second) kind.held += count, own->held += count;
        before = &d;
    }
    std::vector<std::pair<const std::string*, const Sum*>> most;
    for (const auto& [name, sum] : by) most.push_back({&name, &sum});
    const size_t told = std::min<size_t>(most.size(), 24);
    std::partial_sort(most.begin(), most.begin() + told, most.end(), [](const auto& a, const auto& b) {
        return a.second->drawn != b.second->drawn ? a.second->drawn > b.second->drawn : *a.first < *b.first;
    });
    std::ostringstream line;
    line << "@@MODO_XPU2 GEOMETRY " << triangles.drawn << ' ' << triangles.held << ' ' << curves.drawn << ' ' << curves.held << ' ' << points.drawn << ' '
         << (plan.bytes >> 20) << ' ' << plan.cpuOnlyMeshes;
    for (size_t i = 0; i < told; ++i) line << " | " << most[i].second->drawn << ' ' << most[i].second->held << ' ' << oneLine(*most[i].first);
    modoProtocolLine(line.str());
}

// What the changes since a plan was made are of, where they say so.
struct Told {
    std::set<std::string> names;  // objects, by name, but for render outputs
    bool outputs = false;         // render outputs: a release names each picture's files anew, whatever it ends
    bool lists = false;           // geometries' long lists, which go beside a change's text: a pose
    bool more = false;            // and what does not say what it is of
    bool nothing() const { return names.empty() && !lists && !more; }
};

// One file the kit names: a path, "modo-memory:<length>:<name>", text it holds in shared memory, or
// "modo-memory-rdlb:<length>:<name>", the geometry's binary scene held the same way. Whether it may set a render output.
// told: what it is of is added to it.
bool readInto(rdl::SceneContext& context, const std::string& name, bool* byObjects = nullptr, Told* told = nullptr) {
    if (modoSceneMemory(name)) {
        const std::string text = modoReadSceneMemory(name);
        if (told && (objects::told(text) || !objects::named(text, told->names))) told->more = true;
        if (objects::told(text)) {
            // What a change told object by object says before its text: what is gone, and what goes back to its default.
            if (byObjects) *byObjects = true;
            objects::before(context, text);
        }
        rdl::AsciiReader(context).fromString(text, "@modo-memory");
        return text.find("RenderOutput(") != std::string::npos;
    }
    if (told) told->more = true;
    if (modoBinaryMemory(name)) readBinaryMemory(context, name);
    else if (modoBinaryFile(name)) readBinaryFile(context, name);
    else rdl::readSceneFromFile(name, context);
    return true;
}

// The scene as the kit has handed it over, and what XPU2 makes of it: the canonical copy, the plan, the CPU's
// geometry. A scene is made again only when it has changed.
struct Scene {
    fs::path dso, staging;
    std::unique_ptr<rdl::SceneContext> source;
    std::unique_ptr<CanonicalSession> canonical;
    std::uint64_t epoch = 0, frames = 0;
    fs::path lastFolder;
    cpu::PlanView plan;
    std::unique_ptr<async::CpuScene> cpuScene;
    aov::DisplayFilters displayFilters;  // the scene's display filters, MoonRay's own (aov_display.h)
    std::shared_ptr<const aov::Plan> displayFiltersOf;  // the outputs they were made for, and point into
    bool changed = true;
    // The camera-only fast path (realtime): whether the changes since the last preparation are the camera's alone, and
    // the plan the last camera-only one was made from (the GPU's configuration alone goes again, GpuLane::updateCamera).
    bool cameraOnly = false;
    cpu::PlanView cameraFrom;
    // Whether the last preparation's changes were the camera's alone, even where the plan had to be made again for it
    // (geometry tessellated for the camera: "not the camera alone"): XPU2 RT (Rhea) then keeps its last picture to warp.
    bool cameraEdit = false;
    // XPU2 RT's drag steps (the session's, for each command): a camera move keeps geometry tessellated for the camera as
    // it is (cpu::updateCamera's keepCameraGeometry), the user's sea re-tessellated at every step otherwise (0.7 s each,
    // and phase one's picture stopped at its coarse stage). cameraGeometryStale: kept so since the last full preparation;
    // the next command not a drag's step tessellates it again for its camera (apply, prepare).
    bool keepCameraGeometry = false, cameraGeometryStale = false;
    // A drag's steps (the session's, for each command): a vintage lens's rays carry all three colours together (cpu::lensRays);
    // the next command not a step has them parted again, though it changes nothing else (apply).
    bool plainLens = false;
    // The plan the last placement-only one was made from (the card's instances, mesh records and lights go again,
    // GpuLane::updatePlacements).
    cpu::PlanView placedFrom;
    // This command's preparation was placement-only (items moved by their transforms, lights): Rhea draws it as it draws a
    // camera move (phase one from the store, ahead of the GPU), the user, 2026-11-29: Rhea "sluggish" for mesh transforms
    // against camera moves. Set by prepare, each command.
    bool placementEdit = false;
    // What prepare() found of an edit of materials and their maps alone, the geometry and the lights as they were: the
    // objects that wear a changed one, a flag each by the mesh's number plus one (Rhea's cells are numbered so). Empty: any
    // other edit.
    std::vector<std::uint8_t> materialsGone;
    bool materialsOnly = false;  // the edit applied is of materials and maps alone (apply)
    bool meshesAnew = false;     // and what was pulled before it was made anew with it, in its new place (findMaterialsGone)
    // An edit of Render Booleans alone: where a cutter is and what it cuts, the cut faces the kit made anew for it, and the places of
    // meshes, which take their cuts with them (cutsOnly: apply; cutEdit: the last preparation was of one, and its meshes are those before
    // it but for the cut faces' triangles). All else stands where it stood: Rhea keeps the light it has learned, and the card takes the
    // cuts alone (GpuLane::updateCuts). A cutter let go of was seen 4.3 to 4.9 s later, 3 s of it the light learned from nothing.
    bool cutsOnly = false, cutEdit = false;
    // A placement-only edit's moved volumes whose baked grids are to be made again (cpu::placeVolume, deferred): made on
    // a worker while the frame renders with the old grids moved along, then swapped in (the render loop).
    std::vector<unsigned> pendingBakes;
    // The placement-only fast path (realtime): the plan of the last full preparation (basePlan), the render space its
    // meshes were prepared in (baseW2R), and where each of its geometries stood then (basePlaced); whether the changes
    // since are moves of geometries alone (placementOnly; the camera and the outputs' files besides, placementCamera,
    // outputsRenamed), and those moves (moved: node_xform then and now). The change flags stay up until the next full
    // preparation, as for the camera alone: each placement-only plan is made from the base, with every move since.
    cpu::PlanView basePlan;
    double baseW2R[16] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1};
    std::map<std::string, rdl::Mat4d> basePlaced;
    // The geometries an instancer copies: moving one may move its copies (use_reference_xforms), read again whole.
    std::set<std::string> baseReferenced;
    bool placementOnly = false, placementCamera = false;
    std::map<std::string, std::pair<rdl::Mat4d, rdl::Mat4d>> moved;
    // Those a deformer of Modo's has given another pose since the base plan (a joint pulled), each with its cage as it now is, in world space,
    // and the way back from there: their surfaces come of the cages by the recipes the base plan's tessellations left (pose_recipe.h), with
    // no tessellation again. posing: this command may be taken so (realtime's); passing: it is a drag's step, drawn by the card alone, for
    // which the processor's trees are left as they stand.
    struct Bent {
        std::shared_ptr<const std::vector<surface::V3>> cage, normals;  // (normals: of a polygon mesh that the scene gives some)
        float worldToObject[12];
    };
    std::map<std::string, Bent> posed;
    cpu::PosedMeshes posedMeshes;
    bool posing = false, passing = false, tellsPoses = false, cardPoses = false;  // cardPoses: the card works poses out itself (async_pose.cu)
    // The geometries that a deformer bends, as the kit names them; and the fur that grows on one (rooted: its geometry, and the skin's).
    mutable std::map<std::string, std::string> rooted;
    void readPosed() const {
        std::set<std::string> names;
        rooted.clear();
        if (source && source->sceneObjectExists("/modo/xpu2/rooted")) {
            const auto& pairs = source->getSceneObject("/modo/xpu2/rooted")->get<rdl::StringVector>("string_values");
            for (size_t k = 0; k + 1 < pairs.size(); k += 2) rooted[pairs[k]] = pairs[k + 1];
        }
        if (source && source->sceneObjectExists("/modo/xpu2/posed"))
            for (const auto& name : source->getSceneObject("/modo/xpu2/posed")->get<rdl::StringVector>("string_values")) names.insert(name);
        cpu::posedNames().are(std::move(names));
    }
    // Whether the base plan's meshes of a geometry can be given this cage, which posed then holds.
    bool takesPose(const std::string& name, const rdl::Vec3fVector& cage, const rdl::Vec3fVector& normals, const rdl::Mat4d& now) {
        bool any = false, given = false;
        for (const auto& e : basePlan->meshes) {
            if (e.owner != name) continue;
            any = true;
            given = given || (e.data->poly && e.data->poly->given);
            if (e.instance || e.ownerInstancer || e.volume >= 0 || e.cpuOnly || !e.data->recipe || !e.data->cage || e.data->cage->size() != cage.size() ||
                (e.data->poly && e.data->poly->given != normals.size())) {
                std::printf("MoonRay XPU2: not placements alone: %s has another pose, which its tessellation cannot be given\n", name.c_str());
                return false;
            }
        }
        if (!any) return false;
        Bent& b = posed[name];
        b.cage = cpu::worldCage(cage, now);
        const auto w = now.inverse();
        const double rows[12] = {w[0][0], w[1][0], w[2][0], w[3][0], w[0][1], w[1][1], w[2][1], w[3][1], w[0][2], w[1][2], w[2][2], w[3][2]};
        for (int i = 0; i < 12; ++i) b.worldToObject[i] = float(rows[i]);
        b.normals = nullptr;
        if (given) {  // (as prepare turns them: by the inverse transpose, each one long)
            auto to = std::make_shared<std::vector<surface::V3>>(normals.size());
            cpu::PoseRecipe::inParts(normals.size(), [&](size_t k) {
                const auto& n = normals[k];
                const double x = n.x * rows[0] + n.y * rows[4] + n.z * rows[8], y = n.x * rows[1] + n.y * rows[5] + n.z * rows[9], z = n.x * rows[2] + n.y * rows[6] + n.z * rows[10];
                const double l = std::sqrt(x * x + y * y + z * z);
                (*to)[k] = l > 0 ? surface::V3{float(x / l), float(y / l), float(z / l)} : surface::V3{0, 0, 1};
            });
            b.normals = std::move(to);
        }
        return true;
    }
    // The posed geometries' meshes in a plan made of the base plan; false, with why, where one has no recipe to go by.
    bool poseMeshes(cpu::Plan& next, std::string& why) {
        posedMeshes.idle();
        for (auto& e : next.meshes) {
            const auto found = posed.find(e.owner);
            if (found == posed.end()) continue;
            const auto recipe = cpu::poseRecipes().of(e.data, why);
            if (!recipe) {
                why = e.owner + " has another pose, and " + why;
                return false;
            }
            e.data = posedMeshes.of(e.data, recipe, found->second.cage, found->second.worldToObject, !(passing && cardPoses), found->second.normals);
        }
        // What grows on them turns with them.
        for (auto& e : next.meshes) {
            const auto root = rooted.find(e.owner);
            if (root == rooted.end() || !e.data->curveBasis || !posed.count(root->second)) continue;
            const auto roots = cpu::rootedStrands().of(e.data);
            const auto skin = std::find_if(next.meshes.begin(), next.meshes.end(), [&](const auto& s) { return s.owner == root->second && s.data->posedFrom; });
            if (!roots || skin == next.meshes.end()) {
                why = e.owner + " grows on a mesh that has another pose, and where is not known";
                return false;
            }
            e.data = posedMeshes.strandsOf(e.data, roots, skin->data, !(passing && cardPoses));
        }
        return true;
    }
    // A moved instancer's instances' transforms now (cpu::placeMoved's instancePlaces), and how many it had at the base.
    std::map<std::string, std::vector<rdl::Mat4d>> instancePlaces;
    std::map<std::string, size_t> baseInstances;
    // And the lights edited since the base plan (any of their settings), admitted again (cpu::updateLights).
    std::vector<const rdl::SceneObject*> editedLights;
    // Work for this thread while the next full preparation's plan and CPU scene are made on a worker (the session's first
    // GPU lane, which only the thread that feeds it may make: async::GpuLane): run once by that preparation, which then
    // clears it, and it must not throw. A preparation that makes no plan (no edit, the camera or placements alone) leaves
    // it set for the caller.
    std::function<void()> alongside;
    // All that was made of the scene let go, for it to be made again (texture overflow mode), its edits kept.
    void dropForOverflow() {
        cpuScene.reset();
        plan.reset();
        basePlan.reset();
        cameraFrom.reset();
        placedFrom.reset();
        coarse = coarseCamera = cameraOnly = placementOnly = false;
        changed = true;
    }
    // A full plan the placement-only fast path starts from (after a full preparation, or the full plan after a coarse
    // one): its render space, and where its meshes' geometries stand.
    void keepBase(const cpu::PlanView& full) {
        basePlan = full;
        // How the surfaces that a deformer bends come of their cages, made ahead of the first pose of a drag, beside the frame.
        std::set<unsigned long long> recipes;
        std::set<const cpu::MeshData*> rests;
        for (const auto& e : full->meshes)
            if (e.data && e.data->recipe && full->realtime) {
                recipes.insert(e.data->recipe), rests.insert(e.data.get());
                // (The kit sends a drag's poses of those alone that are told so: persistent.py.)
                cpu::poseRecipes().soon(e.data, [name = e.owner, told = tellsPoses] {
                    if (!told) return;
                    std::printf("@@MODO_XPU2 POSES %s\n", name.c_str());
                    std::fflush(stdout);
                });
            }
        // And where the fur on them grows.
        std::set<const cpu::MeshData*> furs;
        for (const auto& e : full->meshes) {
            const auto root = full->realtime && e.data && e.data->curveBasis ? rooted.find(e.owner) : rooted.end();
            if (root == rooted.end()) continue;
            std::vector<std::shared_ptr<const cpu::MeshData>> skin;
            for (const auto& s : full->meshes)
                if (s.owner == root->second && s.data && s.data->recipe) skin.push_back(s.data);
            if (skin.empty()) continue;
            furs.insert(e.data.get()), rests.insert(e.data.get());
            cpu::rootedStrands().soon(e.data, std::move(skin), [name = e.owner, told = tellsPoses] {
                if (!told) return;
                std::printf("@@MODO_XPU2 POSES %s\n", name.c_str());
                std::fflush(stdout);
            });
        }
        cpu::rootedStrands().keep(furs);
        cpu::poseRecipes().keep(recipes);
        posedMeshes.keep(rests);
        std::memcpy(baseW2R, full->world2render, sizeof baseW2R);
        basePlaced.clear();
        baseReferenced.clear();
        baseInstances.clear();
        for (auto it = source->beginSceneObject(); it != source->endSceneObject(); ++it) {
            if (it->second->getSceneClass().getName() != "InstanceGeometry") continue;
            for (const rdl::SceneObject* r : it->second->get<rdl::SceneObjectVector>("references"))
                if (r) baseReferenced.insert(r->getName());
        }
        for (const auto& e : full->meshes) {
            if (e.owner.empty() || basePlaced.count(e.owner)) continue;
            if (!source->sceneObjectExists(e.owner)) continue;
            const rdl::SceneObject* o = source->getSceneObject(e.owner);
            basePlaced[e.owner] = o->get<rdl::Mat4d>("node_xform", rdl::TIMESTEP_BEGIN);
            if (e.ownerInstancer) baseInstances[e.owner] = o->get<rdl::Mat4dVector>("xform_list").size();
        }
    }
    // A moved instancer's instances' transforms as prepare makes them (InstanceGeometry by its xform_list, its reference's
    // node_xform first where use_reference_xforms, its own after), into instancePlaces; false where that is not how it
    // places them (another method, shutter transforms, velocities) or its count of instances is not the base's.
    bool instancesNow(const rdl::SceneObject& o, const rdl::Mat4d& now) {
        const auto& list = o.get<rdl::Mat4dVector>("xform_list");
        if (o.get<rdl::Int>("method") != 2 || !o.get<rdl::Mat4dVector>("xform_list_close").empty() ||
            !o.get<rdl::Vec3fVector>("velocities").empty() || list.size() != baseInstances[o.getName()]) {
            std::printf("MoonRay XPU2: not placements alone: %s places its instances otherwise\n", o.getName().c_str());
            return false;
        }
        const auto& refs = o.get<rdl::SceneObjectVector>("references");
        const auto& indices = o.get<rdl::IntVector>("ref_indices");
        const bool byReference = o.get<rdl::Bool>("use_reference_xforms");
        auto& places = instancePlaces[o.getName()];
        places.resize(list.size());
        for (size_t i = 0; i < list.size(); ++i) {
            rdl::Mat4d x = list[i];
            if (byReference) {
                int index = indices.size() == list.size() ? indices[i] : 0;
                if (index < 0 || index >= int(refs.size())) index = 0;
                if (refs.empty() || !refs[size_t(index)]) return false;
                x = refs[size_t(index)]->get<rdl::Mat4d>("node_xform", rdl::TIMESTEP_BEGIN) * x;
            }
            places[i] = x * now;
        }
        return true;
    }
    // Whether every change since the base plan is a geometry's node_xform alone or a light's (and the camera's, or
    // outputs' files), each geometry one of the base plan's, still at the shutter's open and close alike.
    bool onlyPlacementsDirty() {
        moved.clear();
        posed.clear();
        editedLights.clear();
        instancePlaces.clear();
        placementCamera = outputsRenamed = false;
        if (!told.nothing()) toldCamera = toldLights = false, toldThings = told.lists;
        const rdl::SceneObject* camera = xpu2::interactive::cpu::sceneCamera(*source);
        const rdl::SceneObject* dicing = idleDicingCamera();
        for (auto it = source->beginSceneObject(); it != source->endSceneObject(); ++it) {
            const rdl::SceneObject* o = it->second;
            if (!o->isDirty() || o == dicing) continue;
            if (o == camera || sizeAlone(*o)) {
                placementCamera = true;
                toldCamera = toldCamera || isTold(*o);
                continue;
            }
            if (o->isA<rdl::RenderOutput>()) {
                outputsRenamed = true;
                continue;
            }
            if (o->isA<rdl::Light>()) {
                editedLights.push_back(o);
                toldLights = toldLights || isTold(*o);
                continue;
            }
            toldThings = toldThings || isTold(*o);
            if (baseReferenced.count(o->getName())) {
                std::printf("MoonRay XPU2: not placements alone: %s is an instancer's reference\n", o->getName().c_str());
                return false;
            }
            const auto held = basePlaced.find(o->getName());
            if (held == basePlaced.end()) {
                std::printf("MoonRay XPU2: not placements alone: %s changed\n", o->getName().c_str());
                return false;
            }
            const auto& cls = o->getSceneClass();
            // An instancer of the base plan's (its shared instances') may have its instances' transforms changed too.
            const bool instancer = baseInstances.count(o->getName()) > 0, bends = posing && cpu::posedNames().has(o->getName());
            bool bent = false;
            for (auto a = cls.beginAttributes(); a != cls.endAttributes(); ++a) {
                if ((*a)->getName() == "node_xform" || (instancer && (*a)->getName() == "xform_list") || !o->isAttributeSet(*a)) continue;
                if (bends && ((*a)->getName() == "vertex_list_0" || (*a)->getName() == "normal_list")) {
                    bent = true;
                    continue;
                }
                std::printf("MoonRay XPU2: not placements alone: %s's %s changed\n", o->getName().c_str(), (*a)->getName().c_str());
                return false;
            }
            const rdl::Mat4d now = o->get<rdl::Mat4d>("node_xform", rdl::TIMESTEP_BEGIN);
            if (!(o->get<rdl::Mat4d>("node_xform", rdl::TIMESTEP_END) == now)) {
                std::printf("MoonRay XPU2: not placements alone: %s moves during the shutter\n", o->getName().c_str());
                return false;
            }
            if (bent) {
                if (!takesPose(o->getName(), o->get<rdl::Vec3fVector>("vertex_list"), o->get<rdl::Vec3fVector>("normal_list"), now)) return false;
                continue;
            }
            moved[o->getName()] = {held->second, now};
            if (instancer && !instancesNow(*o, now)) return false;
        }
        return !moved.empty() || !posed.empty() || !editedLights.empty();
    }
    // The coarse first pass (coarse_geometry.h; XPU2_SESSION_COARSE_FIRST=0 leaves it out): a full preparation is made
    // coarse first, where that makes any mesh lighter (coarse), and the full plan from the same canonical frame
    // (frameHeld) by refine() while the coarse one renders. In realtime for the session's first preparation alone: the kit
    // has cut its geometry already, but a heavy scene's tessellation still kept its first picture back, and after it an
    // edit keeps what it can (a coarse pass again would make every mesh twice).
    bool coarseFirst = true, coarse = false;
    // The camera moved since the coarse plan's frame, before its full plan came: that plan, made from the frame, has the
    // camera as it was (the frame's picture would end there, whatever the view had come to).
    bool coarseCamera = false;
    std::function<void()> beforeFullPreparation;
    CanonicalView frameHeld;
    // Whether the scene's tessellation is heavy enough for a coarse first pass to bring its first picture on: its
    // subdivision surfaces' and displaced meshes' faces times their resolution squared (an adaptive mesh's as 4), two
    // triangles a quad, over two million. A scene whose preparation is its materials, textures and the reading of its
    // meshes would only prepare twice (a car: first picture 28.6 s to 31.0 s, the frame 30.8 s to 43.8 s).
    bool heavyTessellation() const {
        const rdl::SceneVariables& sv = source->getSceneVariables();
        const rdl::SceneObject* held = xpu2::interactive::cpu::sceneLayer(*source);
        const rdl::Layer* layer = held ? held->asA<rdl::Layer>() : nullptr;
        const bool displacement = sv.get<rdl::Bool>("enable_displacement");
        auto displaced = [&](const rdl::Geometry* g, const std::string& part) {
            try {
                const int id = layer->getAssignmentId(g, part);
                return id >= 0 && layer->lookupDisplacement(id) != nullptr;
            } catch (...) {
                return false;
            }
        };
        double triangles = 0;
        for (auto it = source->beginSceneObject(); it != source->endSceneObject(); ++it) {
            const rdl::SceneObject& o = *it->second;
            if (o.getSceneClass().getName() != "RdlMeshGeometry") continue;
            bool heavy = o.get<rdl::Bool>("is_subd");
            if (!heavy && displacement && layer) {
                const rdl::Geometry* g = o.asA<rdl::Geometry>();
                heavy = displaced(g, "");
                for (const auto& part : o.get<rdl::StringVector>("part_list"))
                    if (!heavy) heavy = displaced(g, part);
            }
            if (!heavy) continue;
            const double r = o.get<rdl::Float>("adaptive_error") > 0.0f ? 4.0 : std::max(1.0, double(o.get<rdl::Float>("mesh_resolution")));
            triangles += double(o.get<rdl::IntVector>("face_vertex_count").size()) * r * r * 2.0;
            if (triangles > 2e6) return true;
        }
        return false;
    }
    // The kit's texture needs (texture_density.py: the UserData /modo/xpu2/texture_density, paths and sides), handed to
    // texture overflow mode (host_texture.h setNeeds); none where the scene has none.
    void readTextureNeeds() const {
        std::vector<std::string> paths;
        std::vector<int> sides;
        try {
            if (source && source->sceneObjectExists("/modo/xpu2/texture_density")) {
                const rdl::SceneObject* o = source->getSceneObject("/modo/xpu2/texture_density");
                for (const auto& path : o->get<rdl::StringVector>("string_values")) paths.push_back(path);
                for (const int side : o->get<rdl::IntVector>("int_values")) sides.push_back(side);
            }
        } catch (...) {
            paths.clear();
        }
        texture::setNeeds(paths, sides);
    }
    // Whether the kit asks for realtime (the generations' UserData, its ninth value), read before the plan is made.
    bool realtimeAsked() const {
        if (!source || !source->sceneObjectExists("/modo/xpu2/generations")) return false;
        try {
            const rdl::SceneObject* o = source->getSceneObject("/modo/xpu2/generations");
            const auto& v = o->get<rdl::FloatVector>("float_values_0");
            return v.size() >= 9 && v[8] != 0.0f;
        } catch (...) {
            return false;
        }
    }
    // The scene's dicing camera where no mesh of the plan was cut by it (null: none, or one is). It shapes adaptive
    // tessellation alone, so its move changes nothing drawn then. A realtime preview names it anew when it is turned on and
    // when the view has moved far: the user's Hyundai, which has nothing cut by the view, was prepared whole for it each time
    // realtime was turned off and on again (0.9 s, 2026-12-23). It stays edited until a full preparation takes it.
    const rdl::SceneObject* idleDicingCamera() const {
        if (!plan || plan->dicedByCamera) return nullptr;
        try {
            return source->getSceneVariables().get<rdl::SceneObject*>("dicing_camera");
        } catch (...) {
            return nullptr;
        }
    }
    // Whether an edited object is the scene's variables with nothing of them edited but the picture's size: the camera's own
    // windows, which a kept plan takes with it (cpu::takeSize). The kit's Fit to window with RT on (the user, 2026-12-27):
    // a line of its status coming or going, or its window resized, was a scene loaded and prepared whole.
    bool sizeAlone(const rdl::SceneObject& o) const {
        if (&o != &source->getSceneVariables()) return false;
        const auto& cls = o.getSceneClass();
        for (auto a = cls.beginAttributes(); a != cls.endAttributes(); ++a)
            if (o.isAttributeSet(*a) && (*a)->getName() != "image_width" && (*a)->getName() != "image_height") return false;
        return true;
    }
    // Whether the scene's picture is of another size than this plan's.
    bool resized(const cpu::Plan& p) const {
        const auto window = source->getSceneVariables().getRezedRegionWindow();
        return int(window.width()) != int(p.width) || int(window.height()) != int(p.height);
    }
    // Whether every object edited since the last full preparation is the camera the scene renders through (the source's
    // objects stay dirty until a full preparation has taken them into the canonical copy and commits them).
    // Render outputs may be edited too (outputsRenamed): the kit names each preview's files anew, so every edit of a
    // realtime preview moved the camera and renamed its outputs, none was the camera's alone, and each prepared the whole
    // scene again. Whether only their files changed is told by their plan made again (sameButFiles), not by what rdl
    // says changed: that is since its last update(), which nothing here calls, so every attribute ever set.
    bool onlyCameraDirty() {
        const rdl::SceneObject* camera = xpu2::interactive::cpu::sceneCamera(*source);
        const rdl::SceneObject* dicing = idleDicingCamera();
        bool cameraDirty = false;
        outputsRenamed = false;
        for (auto it = source->beginSceneObject(); it != source->endSceneObject(); ++it) {
            if (!it->second->isDirty()) continue;
            if (it->second->isA<rdl::RenderOutput>()) {
                outputsRenamed = true;
                continue;
            }
            if (!isTold(*it->second)) continue;
            if (it->second == camera || it->second == dicing || sizeAlone(*it->second)) {
                cameraDirty = true;
                continue;
            }
            std::printf("MoonRay XPU2: not the camera alone: %s changed\n", it->second->getName().c_str());
            return false;
        }
        if (told.lists) return false;
        if (told.nothing()) return !placedFrom;  // (a release that says nothing new, or its files' names alone: as what it ends)
        // Outputs renamed alone (a preview sent again as it was) are taken the same way.
        return cameraDirty || outputsRenamed;
    }
    // Whether the edit is of materials and their maps alone. (Outputs too: the session's own, Rhea's among them, stay
    // dirty, and none changes the scene's light. Nor does a camera, which stays dirty from its quick moves until the next
    // whole preparation: the store holds the light of places, not of the view.)
    bool onlyMaterialsDirty() const {
        const rdl::SceneObject* dicing = idleDicingCamera();
        bool any = false;
        for (auto it = source->beginSceneObject(); it != source->endSceneObject(); ++it) {
            const rdl::SceneObject& o = *it->second;
            if (!o.isDirty() || !isTold(o) || &o == dicing || o.isA<rdl::RenderOutput>() || o.isA<rdl::Camera>() || sizeAlone(o)) continue;
            if (!o.isA<rdl::Material>() && !o.isA<rdl::Map>() && !o.isA<rdl::NormalMap>()) {
                std::printf("MoonRay XPU2: not materials alone: %s changed\n", o.getName().c_str());
                return false;
            }
            any = true;
        }
        return any && !told.lists;
    }
    static constexpr const char* cutsTold = "/modo/render_booleans";
    // Whether the edit is of Render Booleans alone (cutsOnly; the camera, the picture's size and the outputs' files besides).
    bool onlyCutsDirty() const {
        if (!source->sceneObjectExists(cutsTold)) return false;
        const std::set<std::string> faces = cpu::cutFaceNames(source->getSceneObject(cutsTold));
        const rdl::SceneObject* dicing = idleDicingCamera();
        bool any = false;
        for (auto it = source->beginSceneObject(); it != source->endSceneObject(); ++it) {
            const rdl::SceneObject& o = *it->second;
            // (Lists that go beside the text are of its cut faces, or the edit is none of these: each object marked counts then.)
            if (!o.isDirty() || (!isTold(o) && !told.lists) || &o == dicing || o.isA<rdl::RenderOutput>() || o.isA<rdl::Camera>() || sizeAlone(o)) continue;
            if (o.getName() == cutsTold || faces.count(o.getName())) {
                any = true;
                continue;
            }
            const auto& cls = o.getSceneClass();
            bool placed = o.isA<rdl::Geometry>();
            for (auto a = cls.beginAttributes(); placed && a != cls.endAttributes(); ++a) placed = (*a)->getName() == "node_xform" || !o.isAttributeSet(*a);
            if (placed) continue;
            std::printf("MoonRay XPU2: not Render Booleans alone: %s changed\n", o.getName().c_str());
            return false;
        }
        return any;
    }
    // Whether the plan's meshes are those before it, each in its number and with its material, whatever their triangles and places.
    bool sameMeshes(const cpu::PlanView& before) const {
        const size_t was = before ? before->meshes.size() : 0, now = plan ? plan->meshes.size() : 0;
        if (!was || was != now) {
            std::printf("MoonRay XPU2: not Render Booleans alone: %zu meshes, %zu before\n", now, was);
            return false;
        }
        for (size_t i = 0; i < now; ++i) {
            const auto &x = before->meshes[i], &y = plan->meshes[i];
            if (x.geometry == y.geometry && x.owner == y.owner && x.ownerIndex == y.ownerIndex && x.material == y.material && x.volume == y.volume) continue;
            std::printf("MoonRay XPU2: not Render Booleans alone: mesh %zu is %s, %s before\n", i, y.geometry.c_str(), x.geometry.c_str());
            return false;
        }
        return true;
    }
    // Something added to the scene or taken from it (byObjects), realtime before it and after: objectEdit where its lights are what they were, and
    // then each mesh's number now plus one, by its number before plus one (objectsNow; 0: gone, or another there), and the ones, by that number
    // too, whose material is another (objectsShaded); lampsEdit where its lights alone are others. What Rhea keeps of the light it learned goes by it.
    bool objectEdit = false, lampsEdit = false;
    std::vector<std::uint32_t> objectsNow;
    std::vector<std::uint8_t> objectsShaded;
    void findObjects(const cpu::PlanView& before) {
        objectEdit = lampsEdit = false;
        objectsNow.clear(), objectsShaded.clear();
        if (!byObjects || !before || !plan || !before->realtime || !plan->realtime || coarse || before->meshes.empty() || plan->meshes.empty()) return;
        // (The volumes', the shutter's and the sky's light is not told apart here.)
        if (before->volumes.size() != plan->volumes.size() || !before->lightMotion.empty() || !plan->lightMotion.empty() || before->motion.on != plan->motion.on) return;
        const auto pieces = [](const cpu::Plan& p) {
            std::vector<std::tuple<std::string, std::string, int, int>> made;
            std::map<std::tuple<std::string, std::string, int>, int> seen;
            for (const cpu::Mesh& e : p.meshes) {
                const int n = seen[{e.geometry, e.owner, e.ownerIndex}]++;
                made.emplace_back(e.geometry, e.owner, e.ownerIndex, n);
            }
            return made;
        };
        const auto was = pieces(*before), now = pieces(*plan);
        std::map<std::tuple<std::string, std::string, int, int>, size_t> at;
        for (size_t i = 0; i < now.size(); ++i) at.emplace(now[i], i);
        std::set<std::string> edited;
        if (plan->source && plan->source->routing && plan->source->routing->scene)
            for (const std::string& id : plan->source->routing->scene->changes.affected) edited.insert(id);
        const auto worn = [](const cpu::Plan& p, unsigned material) { return material < p.materialNames.size() ? p.materialNames[material] : std::string(); };
        const auto lightsOf = [](const cpu::Plan& p, size_t mesh) {  // the lights that light a mesh, by name
            std::vector<std::string> names;
            if (mesh >= p.meshLights.size()) return names;
            for (unsigned i = 0; i < p.lights.size(); ++i)
                if (p.lightSetBits[size_t(p.meshLights[mesh]) * p.lightSetWords + (i >> 5)] >> (i & 31) & 1u) names.push_back(p.lightNames[i]);
            return names;
        };
        if (!rhea::Realtime::namedLights(*before) || !rhea::Realtime::namedLights(*plan)) return;
        bool lamps = before->lights.size() == plan->lights.size();
        for (size_t i = 0; lamps && i < plan->lights.size(); ++i)
            lamps = before->lightNames[i] == plan->lightNames[i] && rhea::Realtime::sameLamp(before->lights[i], plan->lights[i]);
        objectsNow.assign(before->meshes.size() + 1, 0), objectsShaded.assign(before->meshes.size() + 1, 0);
        size_t stand = 0, shaded = 0;
        // (Asked of a few meshes: which lights light one is the same for all where nothing is linked.)
        const bool linked = before->lightSetBits.size() > before->lightSetWords || plan->lightSetBits.size() > plan->lightSetWords;
        for (size_t j = 0; j < was.size(); ++j) {
            const auto it = at.find(was[j]);
            if (it == at.end()) continue;
            const cpu::Mesh &x = before->meshes[j], &y = plan->meshes[it->second];
            if (x.data != y.data || x.visibility != y.visibility || x.volume != y.volume || x.singleSided != y.singleSided || x.instance != y.instance ||
                std::memcmp(x.objectToWorld, y.objectToWorld, sizeof x.objectToWorld) != 0)
                continue;
            if (lamps && linked && lightsOf(*before, j) != lightsOf(*plan, it->second)) continue;
            objectsNow[j + 1] = std::uint32_t(it->second + 1), ++stand;
            const std::string material = worn(*plan, y.material);
            if (worn(*before, x.material) != material || edited.count(ri::objectId(material))) objectsShaded[j + 1] = 1, ++shaded;
        }
        const bool same = stand == before->meshes.size() && stand == plan->meshes.size();
        objectEdit = lamps && stand && (!same || shaded);
        lampsEdit = !lamps && same && !shaded;
        std::printf("MoonRay XPU2: told object by object: %zu of %zu meshes stand, %zu in the scene now, %zu of them in another material%s\n", stand,
                    before->meshes.size(), plan->meshes.size(), shaded, lamps ? "" : lampsEdit ? ", its lights alone others" : ", its lights others too");
    }
    // Whether two plans have the same things, each in its number, though the triangles of some were made anew: one that was pulled before this edit is placed
    // by its transform in the plan before, and this preparation has made it where it now is and for the view there now is, of more triangles or fewer.
    static bool sameThings(const cpu::Plan& a, const cpu::Plan& b) {
        if (a.meshes.size() != b.meshes.size()) return false;
        for (size_t i = 0; i < a.meshes.size(); ++i) {
            const auto &x = a.meshes[i], &y = b.meshes[i];
            if (x.visibility == y.visibility && x.volume == y.volume && x.singleSided == y.singleSided && x.material == y.material && x.geometry == y.geometry &&
                x.owner == y.owner && x.ownerIndex == y.ownerIndex && x.data->points == y.data->points && x.data->curveBasis == y.data->curveBasis)
                continue;
            std::printf("MoonRay XPU2: not materials alone: %s is another mesh\n", y.geometry.c_str());
            return false;
        }
        return true;
    }
    // The meshes that wear a material the edit changed, itself or through its maps (materialsGone); none where it changed a
    // light too, or the meshes are not the ones before.
    void findMaterialsGone(const cpu::PlanView& before) {
        materialsGone.clear();
        if (!before || !plan || !plan->source || !plan->source->routing || !plan->source->routing->scene) return;
        const auto& scene = *plan->source->routing->scene;
        const bool same = async::CpuScene::sameGeometry(*before, *plan);
        if (!same) {
            if (told.more || !sameThings(*before, *plan)) return;
            for (auto it = source->beginSceneObject(); it != source->endSceneObject(); ++it)  // (but where the edit is of a map that shapes one)
                if (it->second->isA<rdl::Displacement>() && scene.changes.affected.count(ri::objectId(it->second->getName()))) return;
        }
        for (const std::string& id : scene.changes.affected) {
            const auto it = scene.entities.find(id);
            if (it == scene.entities.end()) continue;
            const ix::Kind kind = it->second->kind;
            if (kind == ix::Kind::Light || kind == ix::Kind::Environment || kind == ix::Kind::Volume) {
                std::printf("MoonRay XPU2: not materials alone: %s is another for it\n", id.c_str());
                return;
            }
        }
        std::vector<std::uint8_t> changedMaterial(plan->materialNames.size(), 0);
        for (size_t i = 0; i < changedMaterial.size(); ++i)
            changedMaterial[i] = scene.changes.affected.count(ri::objectId(plan->materialNames[i])) ? 1 : 0;
        materialsGone.assign(plan->meshes.size() + 1, 0);
        for (size_t i = 0; i < plan->meshes.size(); ++i)
            if (plan->meshes[i].material < changedMaterial.size()) materialsGone[i + 1] = changedMaterial[plan->meshes[i].material];
        meshesAnew = !same;
    }
    // Two outputs the same but for the files they go to and the scene objects they came from.
    static bool sameOutput(const aov::Output& a, const aov::Output& b) {
        return a.name == b.name && a.result == b.result && a.channels == b.channels && a.schema == b.schema && a.entry == b.entry &&
               a.displayFilter == b.displayFilter && a.lpePrefixFlags == b.lpePrefixFlags && a.stateAov == b.stateAov && a.filter == b.filter &&
               a.half == b.half && a.compression == b.compression && a.compressionLevel == b.compressionLevel && a.part == b.part &&
               a.cryptoCategory == b.cryptoCategory && a.cryptoLayers == b.cryptoLayers &&
               std::equal(std::begin(a.cryptoExtra), std::end(a.cryptoExtra), std::begin(b.cryptoExtra)) &&
               a.cryptoReflected == b.cryptoReflected && a.cryptoRefracted == b.cryptoRefracted && a.metadata == b.metadata &&
               a.metadataName == b.metadataName && a.metadataNames == b.metadataNames && a.metadataTypes == b.metadataTypes &&
               a.metadataValues == b.metadataValues;
    }
    // The same display filters, by class and name: a plan's are those of the scene it was made from, the canonical copy or the
    // source, and no two plans' are the same objects. (Compared as objects, a camera's edit that named the outputs' files, or
    // the picture's size, prepared the whole scene again wherever a display filter was among the outputs; 2026-12-27.)
    static bool sameFilters(const std::vector<const rdl::SceneObject*>& a, const std::vector<const rdl::SceneObject*>& b) {
        return std::equal(a.begin(), a.end(), b.begin(), b.end(), [](const rdl::SceneObject* x, const rdl::SceneObject* y) {
            return x == y || (x && y && x->getName() == y->getName() && x->getSceneClass().getName() == y->getSceneClass().getName());
        });
    }
    // Two plans of the outputs the same but for their files' names: the same files, images, entries, channels, labels
    // and expressions, so that what the scene's plan took of the one holds for the other. anySize: nor need their pictures
    // be of one size.
    static bool sameButFiles(const aov::Plan& a, const aov::Plan& b, bool anySize = false) {
        if (a.files.size() != b.files.size() || a.all.size() != b.all.size() || a.entries.size() != b.entries.size() ||
            a.channels != b.channels || a.closestCount != b.closestCount || a.types != b.types || a.materials.size() != b.materials.size() ||
            a.materialSchemas != b.materialSchemas || a.materialExpressions != b.materialExpressions || a.labelLists != b.labelLists ||
            a.lobeLabels != b.lobeLabels || a.materialLabels != b.materialLabels || a.geomLabels != b.geomLabels || a.prims != b.prims ||
            a.lpeLabelNames != b.lpeLabelNames || a.lpe != b.lpe || a.lpeValid != b.lpeValid || a.lpeStates != b.lpeStates ||
            a.lpeLabels != b.lpeLabels || a.lpeStride != b.lpeStride || a.lpeWords != b.lpeWords || a.lpeCamera != b.lpeCamera ||
            a.wireframe != b.wireframe || a.motion != b.motion || a.weight != b.weight || a.heatMap != b.heatMap || a.beautyAux != b.beautyAux ||
            a.alphaAux != b.alphaAux || a.cryptomatte != b.cryptomatte || a.deep != b.deep || a.resumable != b.resumable ||
            a.checkpoint != b.checkpoint || a.resume != b.resume || !sameFilters(a.displayFilters, b.displayFilters) ||
            (!anySize && (!std::equal(std::begin(a.aperture), std::end(a.aperture), std::begin(b.aperture)) ||
                          !std::equal(std::begin(a.region), std::end(a.region), std::begin(b.region)))))
            return false;
        for (size_t i = 0; i < a.entries.size(); ++i)
            if (std::memcmp(&a.entries[i], &b.entries[i], sizeof a.entries[i]) != 0) return false;
        for (size_t i = 0; i < a.files.size(); ++i) {
            if (a.files[i].images.size() != b.files[i].images.size()) return false;
            for (size_t j = 0; j < a.files[i].images.size(); ++j) {
                const auto &x = a.files[i].images[j], &y = b.files[i].images[j];
                if (x.part != y.part || x.outputs.size() != y.outputs.size()) return false;
                for (size_t k = 0; k < x.outputs.size(); ++k)
                    if (!sameOutput(x.outputs[k], y.outputs[k])) return false;
            }
        }
        return true;
    }
    bool outputsRenamed = false;
    // Whether an edit named a render output since the plan was made. An output once edited stays marked so until a full
    // preparation (onlyCameraDirty), and each step of a drag after the first release worked its outputs' plan out anew: 3 ms.
    bool outputsTold = true;

    // What the changes since the plan was made are of. An object once edited stays marked so until a full preparation has taken it into the canonical
    // copy, so that by the marks alone every move of the camera after an object had been pulled was an edit of that object too, for which Rhea put the
    // light it had learned by (a picture every 0.25 s on the user's Cobra, for 0.08), and every step of an object after the camera had moved was one of
    // the camera, for which all of the picture was drawn anew.
    Told told{{}, false, false, true};
    bool isTold(const rdl::SceneObject& o) const { return told.more || told.names.count(o.getName()) > 0; }
    // Of an edit of places alone (placementOnly): whether the camera is in it, lights, and things. (Nothing told but outputs, a drag's release: as its
    // last step was.)
    bool toldCamera = false, toldLights = false, toldThings = false;
    bool stepLast = false;  // the plan is a drag's step's: the release makes what such a one leaves out, though it tells of nothing

    void load(const std::vector<std::string>& files) {
        cpuScene.reset();
        plan.reset();
        canonical.reset();
        cameraOnly = false;  // a whole scene: no camera-alone edit carried over (cameraEdit)
        source = std::make_unique<rdl::SceneContext>();
        source->setProxyModeEnabled(true);
        source->setDsoPath(dso.string());
        for (const auto& f : files) readInto(*source, f);
        canonical.reset(new CanonicalSession(dso.string(), {3301, 0, 0, 0}));
        // The scene indexer's classification of every object (entity_classes.h).
        canonical->classifier([](const rdl::SceneObject& o) {
            const classes::Class c = classes::classify(o);
            Decision d;
            d.support = c.support;
            d.evidence = c.reason;
            d.families = c.families;
            return d;
        });
        epoch = 0;
        changed = outputsTold = true;
        told = {{}, false, false, true};
    }
    // Whether the last change was told object by object (scene_objects.h): something new in the scene, or gone.
    bool byObjects = false;
    void apply(const std::string& change) {
        // Its text, and beside it, after a bar, the long lists of it as a binary scene, on objects the scene has (the kit's
        // scene_delta.change; session() says that these are taken).
        const size_t bar = change.find('|');
        byObjects = false;
        if (!changed) told = {};
        if (readInto(*source, change.substr(0, bar), &byObjects, &told)) outputsTold = true;
        if (bar != std::string::npos) readInto(*source, change.substr(bar + 1)), told.lists = true;
        if (told.names.erase("SceneVariables")) told.names.insert(source->getSceneVariables().getName());
        for (auto it = told.names.begin(); it != told.names.end();) {
            const rdl::SceneObject* o = source->sceneObjectExists(*it) ? source->getSceneObject(*it) : nullptr;
            const bool output = o && o->isA<rdl::RenderOutput>(), asItWas = o && !o->isDirty();
            told.outputs = told.outputs || (output && !asItWas);
            it = output || asItWas ? told.names.erase(it) : std::next(it);
        }
        if (byObjects) readTextureNeeds();
        readPosed();
        // An edit that changed nothing (the kit telling of the camera again where it stands: a drag's release, Modo telling
        // of a viewport's camera only once the mouse is let go): the scene as it was, prepared as it is, nothing forgotten
        // (Rhea's picture and its colours kept, its phase one finished and XPU2's frame fading in after it).
        bool any = false;
        for (auto it = source->beginSceneObject(); it != source->endSceneObject() && !any; ++it) any = it->second->isDirty();
        if ((!any || (told.nothing() && !told.outputs && !stepLast)) && plan && !changed) {
            // Geometry tessellated for the camera that a drag's steps kept (keepCameraGeometry): tessellated again for the
            // camera where the drag left it, as a camera edit (Rhea's store kept).
            if (cameraGeometryStale && !keepCameraGeometry) {
                std::printf("MoonRay XPU2: the geometry tessellated for the camera made again where the drag left it\n");
                changed = cameraOnly = true;
                return;
            }
            if (plan->lens && plan->plainLens && !plainLens) {
                std::printf("MoonRay XPU2: the colours parted by the camera's lens again after a drag\n");
                changed = cameraOnly = true;
                return;
            }
            std::printf("MoonRay XPU2: an edit that changed nothing: the scene as it was\n");
            return;
        }
        changed = true;
        cameraOnly = plan && onlyCameraDirty();
        placementOnly = !cameraOnly && basePlan && !coarse && onlyPlacementsDirty();
        materialsOnly = !cameraOnly && !placementOnly && plan && !coarse && onlyMaterialsDirty();
        cutsOnly = !cameraOnly && !placementOnly && !materialsOnly && plan && !coarse && onlyCutsDirty();
    }
    // The processor's scene made whole on a thread of its own, while the card takes its own (cpuBeside: the session's, for this preparation): it is
    // there once takeCpu has it, and none is till then. Realtime turned on after a render waited 0.6 s for it, and then for the card. (settleCpu:
    // no one asked for it, a command cut short; before anything edits the scene it is made from.)
    bool cpuBeside = false;
    std::future<std::unique_ptr<async::CpuScene>> cpuComing;
    void takeCpu() {
        if (!cpuComing.valid()) return;
        const auto began = std::chrono::steady_clock::now();
        cpuScene = cpuComing.get();
        std::printf("MoonRay XPU2: the CPU's scene made beside the card's, waited for %.0f ms\n",
                    std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count() * 1000.0);
    }
    void settleCpu() {
        cpuBeside = false;
        try {
            takeCpu();
        } catch (...) {
            cpuScene.reset();
        }
    }
    // The plan for the scene as it stands; refusals throw cpu::Unsupported.
    void prepare() {
        takeCpu();
        placementEdit = cutEdit = objectEdit = lampsEdit = meshesAnew = false;
        materialsGone.clear();
        if (!changed) return;
        const cpu::PlanView before = plan;
        stepLast = passing;
        const bool materialsAlone = materialsOnly, cutsAlone = cutsOnly;
        materialsOnly = cutsOnly = false;
        cameraEdit = cameraOnly;
        cameraFrom.reset();
        placedFrom.reset();
        pendingBakes.clear();
        // A camera-only edit: the plan as it was with its camera, render space and render origin made again
        // (cpu::updateCamera), the CPU's Embree scenes taken over; no canonical copy, no plan, until a full preparation.
        if (cameraOnly && plan && cpuScene) {
            const auto began = std::chrono::steady_clock::now();
            auto next = std::make_shared<cpu::Plan>(*plan);
            bool renamed = true;
            const bool sized = resized(*plan);
            if (((outputsRenamed && outputsTold) || sized) && next->aovs) {
                // The outputs' plan made again for their files' new names, or the picture's new size, taken where it is the
                // same in all else.
                try {
                    auto outputs = aov::buildPlan(*source);
                    renamed = sameButFiles(*outputs, *next->aovs, sized);
                    if (renamed) next->aovs = outputs;
                } catch (...) {
                    renamed = false;
                }
            }
            std::string refused;
            // A drag's step (keepCameraGeometry): geometry tessellated for the camera kept as it is, made again later.
            const bool keep = keepCameraGeometry && next->cameraDependent;
            const bool moved = renamed && cpu::updateCamera(*next, *source, &refused, keep);
            if (!moved)
                std::printf("MoonRay XPU2: not the camera alone: %s\n",
                            renamed ? ("the plan cannot take a camera alone: " + refused).c_str() : "the outputs changed besides their files");
            if (moved) {
                cpu::lensRays(*next, plainLens);
                cameraFrom = plan;
                plan = next;
                cpuScene = std::make_unique<async::CpuScene>(plan, std::move(*cpuScene));
                changed = cameraOnly = outputsTold = false;
                if (keep) cameraGeometryStale = true;
                if (coarse) coarseCamera = true;
                keepDisplayFilters(sized);
                std::printf("MoonRay XPU2: the camera alone changed: prepared in %.1f ms%s%s\n",
                            std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count() * 1000.0,
                            keep ? " (the geometry tessellated for the camera kept for the drag)" : "",
                            sized ? (", its picture now " + std::to_string(plan->width) + " x " + std::to_string(plan->height)).c_str() : "");
                return;
            }
        }
        // A placement-only edit: the base plan with each moved geometry's meshes placed anew (cpu::placeMoved), and the
        // camera and outputs' files as they now are; its CPU scene made again, the card's meshes kept (GpuLane::prepare
        // takes over each mesh's structure by its data).
        if (placementOnly && basePlan && !coarse) {
            const auto began = std::chrono::steady_clock::now();
            auto next = std::make_shared<cpu::Plan>(*basePlan);
            std::string why;
            // (The base plan may be of a size the picture had before.)
            const bool sizedSinceBase = resized(*basePlan), sized = !plan || resized(*plan);
            bool ok = !placementCamera || cpu::updateCamera(*next, *source);
            if (!ok) why = "the plan cannot take the camera";
            if (ok && (outputsRenamed || sizedSinceBase) && next->aovs) {
                try {
                    auto outputs = aov::buildPlan(*source);
                    ok = sameButFiles(*outputs, *next->aovs, sizedSinceBase);
                    if (ok) next->aovs = outputs;
                } catch (...) {
                    ok = false;
                }
                if (!ok) why = "the outputs changed besides their files";
            }
            if (ok) ok = cpu::placeMoved(*next, moved, instancePlaces, baseW2R, why, &pendingBakes);
            rhea::stepLaps()("things placed");
            if (ok) ok = poseMeshes(*next, why);
            if (!posed.empty()) rhea::stepLaps()("meshes posed");
            if (ok) ok = cpu::updateLights(*next, *source, editedLights, why);
            if (ok) {
                cpu::lensRays(*next, plainLens);
                placedFrom = plan;
                plan = next;
                // The CPU's Embree scenes taken over where no mesh is placed otherwise (lights alone, or the moves undone),
                // or with the moved meshes' transforms set (two levels) or their geometries made again.
                const auto planned = std::chrono::steady_clock::now();
                std::vector<unsigned> replaced;
                const char* embree = "made whole";
                unsigned movedAlone = 0, remade = 0;
                if (cpuScene && cpuScene->plan && passing && !posed.empty()) {
                    // (A pose that passes: the card draws it. Its trees made anew took 0.14 s a step of a dragon's. The release makes them.)
                    cpuScene = std::make_unique<async::CpuScene>(plan, std::move(*cpuScene));
                    embree = "kept, the poses left out of it";
                } else if (cpuScene && cpuScene->plan && async::CpuScene::sameGeometry(*cpuScene->plan, *plan)) {
                    cpuScene = std::make_unique<async::CpuScene>(plan, std::move(*cpuScene));
                    embree = "kept";
                } else if (cpuScene && cpuScene->plan && async::CpuScene::replacedMeshes(*cpuScene->plan, *plan, replaced)) {
                    cpuScene = std::make_unique<async::CpuScene>(plan, std::move(*cpuScene), replaced);
                    movedAlone = cpuScene->moved;
                    remade = cpuScene->remade;
                    embree = "taken over";
                } else
                    cpuScene = std::make_unique<async::CpuScene>(plan);
                std::printf("MoonRay XPU2: the CPU's scene %s (%u geometries moved by their transforms, %u made again) in %.1f ms\n", embree,
                            movedAlone, remade, std::chrono::duration<double>(std::chrono::steady_clock::now() - planned).count() * 1000.0);
                changed = placementOnly = cameraOnly = outputsTold = false;
                placementEdit = true;
                keepDisplayFilters(sized);
                std::printf("MoonRay XPU2: placements and lights alone changed (%zu geometries%s, %zu lights): prepared in %.1f ms\n",
                            moved.size(), posed.empty() ? "" : (", " + std::to_string(posed.size()) + " in another pose").c_str(), editedLights.size(),
                            std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count() * 1000.0);
                return;
            }
            std::printf("MoonRay XPU2: not placements alone: %s\n", why.c_str());
        }
        placementOnly = false;
        cameraOnly = false;
        // The full plan being made reads the canonical copy, which this changes: it first, for this to keep what it can.
        if (beforeFullPreparation) beforeFullPreparation();
        coarseCamera = false;
        ++epoch;
        const fs::path folder = staging / ("frame-" + std::to_string(++frames));
        const auto began = std::chrono::steady_clock::now();
        auto seconds = [](std::chrono::steady_clock::time_point from) {
            return std::chrono::duration<double>(std::chrono::steady_clock::now() - from).count();
        };
        auto frame = canonical->prepare(*source, folder, {3301, epoch, epoch, epoch});
        const double canonicalSeconds = seconds(began);
        rhea::stepLaps()("its copy");
        logClasses(*frame->routing);
        // The outputs in the order the scene declared them (the canonical copy holds them by name).
        aov::outputOrder().clear();
        for (const rdl::RenderOutput* ro : source->getAllRenderOutputs()) aov::outputOrder().push_back(ro->getName());
        std::unique_ptr<async::CpuScene> madeAlongside;  // the CPU's scene the worker made (alongside), if it did
        double madeAlongsideSeconds = 0;
        try {
            cpu::Limits limits;
            limits.bytes = geometryBudget();
            limits.gpuBytes = gpuGeometryBudget();
            limits.vertices = limits.triangles = geometryCountFor(limits.gpuBytes);
            // A coarse first pass for realtime and renders alike. Renders waited for the full geometry from 2026-12-11, where
            // their coarse pass rendered nearly to the end and then started again (the user's mosquito: "restarts from coarse
            // to fine"); the full frame's pictures now go on from the coarse pass's, mixed with them till they are as far on
            // (carryOn), so a render shows its first picture as soon as realtime does and never seems to start again (the
            // user, 2026-12-13: "first pixel timing and accumulative updates without restart").
            limits.coarse = coarseFirst && !plan && heavyTessellation();
            limits.plainLens = plainLens;
            if (alongside) {
                // The plan, and the CPU's scene where there is none to take over, on a worker from the canonical replica (as
                // the full plan behind a coarse first pass is: refine), while this thread does its own work. The canonical
                // copy answers on this thread alone (inspectPrepared's check is made here). What the plan leaves in its
                // thread's own state comes back with it: the outputs' order goes in, the scene's shutter times out.
                const std::function<void()> work = std::move(alongside);
                alongside = nullptr;
                const cpu::PlanView previous = plan;
                const bool whole = !cpuScene;
                plan = canonical->inspectPrepared(frame, [&](const rdl::SceneContext& replica, CanonicalView exact) {
                    cpu::PlanView made;
                    std::exception_ptr failed;
                    cpu::TimeRescale shutter;
                    const std::vector<std::string> order = aov::outputOrder();
                    std::thread worker([&] {
                        try {
                            aov::outputOrder() = order;
                            made = cpu::prepare(replica, exact, previous, limits, assetRoot(), cpu::Domain::SurfaceTextures, true, true);
                            shutter = cpu::sceneTimeRescale;
                            if (whole) {
                                const auto sceneBegan = std::chrono::steady_clock::now();
                                madeAlongside = std::make_unique<async::CpuScene>(made);
                                madeAlongsideSeconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - sceneBegan).count();
                            }
                        } catch (...) {
                            failed = std::current_exception();
                        }
                    });
                    try {
                        work();
                    } catch (...) {
                        worker.join();
                        throw;
                    }
                    worker.join();
                    if (failed) std::rethrow_exception(failed);
                    cpu::sceneTimeRescale = shutter;
                    return made;
                });
            } else
                plan = cpu::prepare(*canonical, frame, plan, limits, assetRoot(), cpu::Domain::SurfaceTextures, true, true);
            coarse = limits.coarse && plan->coarsened > 0;
            frameHeld = frame;
        } catch (...) {
            canonical->reject(frame);
            logPreparation("preparation stopped", canonicalSeconds, -1);
            throw;
        }
        cpu::need(canonical->acknowledge(frame) && canonical->publish(frame), "Canonical publish");
        // The source's edits are in the canonical copy now: clean, so that the next preparation reads only what is
        // edited after it (and a camera-only edit is told from the rest).
        source->commitAllChanges();
        const auto planned = std::chrono::steady_clock::now();
        rhea::stepLaps()("its plan");
        // The CPU's Embree scenes kept where no mesh changed (a camera, a light, a material edited), or taken over with
        // the changed meshes alone made again (a mesh edited: in two levels, its own tree alone is built).
        {
            const auto cpuBegan = std::chrono::steady_clock::now();
            std::vector<unsigned> replaced;
            if (madeAlongside) {
                cpuScene = std::move(madeAlongside);
                std::printf("MoonRay XPU2: the CPU's scene made whole in %.2f s (beside the GPU lane)\n", madeAlongsideSeconds);
            } else if (cpuScene && cpuScene->serves(*plan) && async::CpuScene::sameGeometry(*cpuScene->plan, *plan))
                cpuScene = std::make_unique<async::CpuScene>(plan, std::move(*cpuScene));
            else if (cpuScene && cpuScene->serves(*plan) && async::CpuScene::replacedMeshes(*cpuScene->plan, *plan, replaced)) {
                cpuScene = std::make_unique<async::CpuScene>(plan, std::move(*cpuScene), replaced);
                cpuScene->prune();
                std::printf("MoonRay XPU2: the CPU's scene taken over (%u geometries moved by their transforms, %u made again) in %.1f ms\n",
                            cpuScene->moved, cpuScene->remade,
                            std::chrono::duration<double>(std::chrono::steady_clock::now() - cpuBegan).count() * 1000.0);
            } else if (cpuScene && cpuScene->serves(*plan) && cpuScene->takesOthers(*plan)) {
                const size_t were = cpuScene->plan->meshes.size();
                cpuScene = std::make_unique<async::CpuScene>(plan, std::move(*cpuScene), async::CpuScene::Others{});
                cpuScene->prune();
                std::printf("MoonRay XPU2: the CPU's scene taken over (%zu meshes, %zu now, %u trees made) in %.1f ms\n", were, plan->meshes.size(), cpuScene->remade,
                            std::chrono::duration<double>(std::chrono::steady_clock::now() - cpuBegan).count() * 1000.0);
            } else if (cpuBeside) {
                cpuScene.reset();
                cpuComing = std::async(std::launch::async, [p = plan] { return std::make_unique<async::CpuScene>(p); });
            } else {
                cpuScene = std::make_unique<async::CpuScene>(plan);
                std::printf("MoonRay XPU2: the CPU's scene made whole in %.2f s\n",
                            std::chrono::duration<double>(std::chrono::steady_clock::now() - cpuBegan).count());
            }
        }
        rhea::stepLaps()("the processor's scene");
        // Where the preparation's time went: the canonical copy, the plan by its stages (cpu::prepLaps), the CPU's scene.
        logPreparation("prepared", canonicalSeconds, seconds(planned));
        {const auto& c = cpu::geometryCacheCounts();
            if (c.reused || c.saved)
                std::printf("MoonRay XPU2: tessellation cache: %u meshes reused (%zu MB read), %u saved\n", c.reused.load(), c.reusedBytes.load() >> 20, c.saved.load());}
        noteFiles(*plan);
        tellGeometry(*plan);
        std::printf("MoonRay XPU2: geometry: %zu MB of positions and triangles, of a %zu MB budget; the GPU holds %zu MB of a %zu MB budget, %u meshes left to the CPU\n",
                    plan->bytes >> 20, geometryBudget() >> 20, plan->gpuBytes >> 20, gpuGeometryBudget() == ~size_t(0) ? size_t(0) : gpuGeometryBudget() >> 20, plan->cpuOnlyMeshes);
        const auto& subd = cpu::subdTimes();
        if (subd.meshes)
            std::printf("MoonRay XPU2: tessellation: %lld meshes (MoonRay's subdivision and PolyMesh) in %.2f s; displacement %lld vertices, "
                        "%.2f s over %lld threads, spanning %.2f s\n",
                        (long long)subd.meshes, double(subd.tessellateNs) * 1e-9, (long long)subd.displaceCalls, double(subd.displaceNs) * 1e-9,
                        (long long)subd.threads, double(subd.last - subd.first) * 1e-9);
        prepareDisplayFilters();
        std::error_code ignored;
        if (!lastFolder.empty()) fs::remove_all(lastFolder, ignored);
        lastFolder = folder;
        changed = outputsTold = false;
        if (materialsAlone) findMaterialsGone(before);
        cutEdit = cutsAlone && sameMeshes(before);
        findObjects(before);
        cameraGeometryStale = false;  // tessellated for the camera as it now is
        if (!coarse) keepBase(plan);
        else basePlan.reset();
    }
    // The display filters of the plan's outputs (aov_display.h), which they point into: made again with each plan, a
    // coarse first pass's full plan too (its own outputs; the coarse plan's are let go with it), and with a kept plan of another
    // size (the canonical copy they are read from has the size of the last full preparation).
    void prepareDisplayFilters() {
        displayFilters = aov::DisplayFilters();
        displayFiltersOf = plan->aovs;
        if (plan->aovs && !plan->aovs->displayFilters.empty())
            displayFilters.prepare(canonical->replica(), *plan->aovs, dso.string(), plan->width, plan->height, &source->getSceneVariables());
    }
    // The same for a plan made of a kept one: its display filters stand while its outputs and its size do.
    void keepDisplayFilters(bool sized) {
        if (sized || plan->aovs != displayFiltersOf) prepareDisplayFilters();
    }
    // The full plan after a coarse one (the coarse first pass): from the same canonical frame, the coarse plan's
    // materials, textures and lights taken over (its coarse meshes never are), and its CPU scene. On a thread of its own,
    // from the canonical replica (replica, taken on this thread, the canonical copy's own), while the coarse plan renders
    // on this one, where the GPU lane's context is.
    // fullDetail (visibility_first.h): a coarse plan of its own first, those geometries at full detail and the rest the
    // coarse plan's stand-ins, the full plan after it from that one.
    static std::pair<cpu::PlanView, std::unique_ptr<async::CpuScene>> refine(const rdl::SceneContext& replica, CanonicalView frame,
                                                                             cpu::PlanView coarsePlan,
                                                                             std::shared_ptr<const std::set<std::string>> fullDetail = nullptr,
                                                                             std::shared_ptr<const std::atomic<bool>> cancel = nullptr) {
        cpu::Limits limits;
        limits.bytes = geometryBudget();
        limits.gpuBytes = gpuGeometryBudget();
        limits.vertices = limits.triangles = geometryCountFor(limits.gpuBytes);
        limits.cancel = cancel;
        if (fullDetail) {
            limits.coarse = true;
            limits.fullDetail = std::move(fullDetail);
        }
        // The outputs in the order the coarse plan has them in (a thread's own: aov::outputOrder). Without it they came by name,
        // and the first camera move sent whole after loading, a drag's release, had "the outputs changed besides their files":
        // the user's Cobra was prepared again as the mouse was let go (2026-12-23).
        if (coarsePlan && coarsePlan->aovs) aov::outputOrder() = coarsePlan->aovs->order;
        auto full = cpu::prepare(replica, frame, coarsePlan, limits, assetRoot(), cpu::Domain::SurfaceTextures, true, true);
        if (cancel && cancel->load()) throw cpu::Cancelled{};  // its CPU scene not built for nothing
        noteFiles(*full);
        tellGeometry(*full);
        // Where the full geometry's time went, beside the coarse first pass: the plan by its stages, then the CPU's scene.
        const auto sceneBegan = std::chrono::steady_clock::now();
        auto scene = std::make_unique<async::CpuScene>(full);
        logPreparation(limits.coarse ? "the visible geometry prepared beside the coarse first pass" : "the full geometry prepared beside the coarse first pass",
                       0.0, std::chrono::duration<double>(std::chrono::steady_clock::now() - sceneBegan).count());
        return {full, std::move(scene)};
    }
    // The classification's summary for the log: objects by class, the GPU families the scene's objects need on
    // each side, the objects that send the scene to MoonRay.
    static std::string familyNames(uint64_t families) {
        static const std::pair<uint64_t, const char*> names[] = {
            {classes::FamilyStructure, "structure"}, {classes::FamilyCamera, "camera"}, {classes::FamilyTriangles, "triangles"},
            {classes::FamilySubdivision, "subdivision"}, {classes::FamilyDisplacement, "displacement"}, {classes::FamilyCurves, "curves"},
            {classes::FamilyPoints, "points"}, {classes::FamilyInstances, "instances"}, {classes::FamilyMotion, "motion"},
            {classes::FamilyDwaBase, "DwaBase"}, {classes::FamilyLayers, "layers"}, {classes::FamilyHair, "hair"},
            {classes::FamilyGlitter, "glitter"}, {classes::FamilyToon, "toon"}, {classes::FamilySubsurface, "subsurface"},
            {classes::FamilyUsd, "USD"}, {classes::FamilySwitch, "switch"}, {classes::FamilyMapsProcedural, "procedural maps"},
            {classes::FamilyMapsImage, "image maps"}, {classes::FamilyMapsNormal, "normal maps"}, {classes::FamilyMapsProjection, "projections"},
            {classes::FamilyLights, "lights"}, {classes::FamilyLightTextures, "light textures"}, {classes::FamilyMeshLights, "mesh lights"},
            {classes::FamilyLightFilters, "light filters"}, {classes::FamilyVolumes, "volumes"}, {classes::FamilyVolumesMapped, "mapped volumes"},
            {classes::FamilyVdb, "VDB"}, {classes::FamilyVolumeEmission, "volume emission"}, {classes::FamilyCutouts, "cutouts"}};
        std::string out;
        for (const auto& [bit, name] : names)
            if (families & bit) out += (out.empty() ? "" : ", ") + std::string(name);
        return out.empty() ? "none" : out;
    }
    // The scene index and its routing for the log (the MoonRay Terminal): the objects it holds by kind, its
    // dependencies and memory, what the last edit touched; then each object's device, the GPU families the scene's
    // objects need on each side, and the objects that send the scene to MoonRay.
    static void logClasses(const Snapshot& s) {
        if (s.scene) {
            static const std::pair<ix::Kind, const char*> kinds[] = {
                {ix::Kind::Geometry, "geometry"}, {ix::Kind::Instance, "instances"}, {ix::Kind::Material, "materials"},
                {ix::Kind::Texture, "textures"}, {ix::Kind::Light, "lights"}, {ix::Kind::Environment, "environments"},
                {ix::Kind::Camera, "cameras"}, {ix::Kind::Volume, "volumes"}, {ix::Kind::Attribute, "attributes"},
                {ix::Kind::Auxiliary, "other"}};
            std::string held;
            size_t objects = 0;
            for (const auto& [kind, name] : kinds) {
                const size_t n = s.scene->kinds.count(kind) ? s.scene->kinds.at(kind).size() : 0;
                objects += n;
                if (n) held += (held.empty() ? "" : ", ") + std::to_string(n) + " " + name;
            }
            std::printf("MoonRay XPU2 scene index: revision %llu, %zu objects (%s), %zu dependencies, %.1f MB held\n",
                        (unsigned long long)s.scene->revision, objects, held.empty() ? "none" : held.c_str(), s.scene->edgeCount,
                        double(s.scene->residentBytes) / (1 << 20));
            const auto& c = s.scene->changes;
            if (!c.direct.empty() || !c.removed.empty())
                std::printf("MoonRay XPU2 scene index: this edit: %zu objects changed, %zu more affected through them, %zu removed; %zu buffers (%.1f MB) prepared\n",
                            c.direct.size(), c.affected.size(), c.removed.size(), c.preparedBuffers, double(c.preparedBytes) / (1 << 20));
        }
        size_t counts[3] = {0, 0, 0};
        uint64_t gpu = 0, cpuOnly = 0;
        std::vector<std::string> fallbacks;
        for (auto it = s.decisions.begin(); it != s.decisions.end(); ++it) {
            const Decision& d = it->second;
            ++counts[static_cast<unsigned>(d.support)];
            if (d.support == Support::Both) gpu |= d.families;
            if (d.support == Support::Cpu) cpuOnly |= d.families & ~classes::GpuFamilies;
            if (d.support == Support::Fallback && fallbacks.size() < 4) fallbacks.push_back(d.evidence);
        }
        sceneHasCpuAloneObjects = counts[1] > 0;
        std::printf("MoonRay XPU2 routing: %zu objects on either device, %zu on the CPU alone, %zu MoonRay's; %s\n", counts[2], counts[1], counts[0],
                    s.mode == Mode::Fallback ? "the scene goes to MoonRay" : s.mode == Mode::NativeCpu ? "rendered on the CPU" : "rendered on the CPU and GPU");
        std::printf("MoonRay XPU2 routing: the GPU runs %s\n", familyNames(gpu).c_str());
        if (cpuOnly) std::printf("MoonRay XPU2 routing: the CPU alone runs %s\n", familyNames(cpuOnly).c_str());
        for (const auto& f : fallbacks) std::printf("MoonRay XPU2 routing: MoonRay's: %s\n", f.c_str());
        std::fflush(stdout);
    }
    // Textures anywhere on the system drive (the asset root bounds what a texture path may be).
    static fs::path assetRoot() {
        const char* drive = std::getenv("SystemDrive");
        return fs::u8path(std::string(drive ? drive : "C:") + "\\");
    }
};

// What the frame writes when it ends: the scene's render outputs (aov_plan.h, aov_write.h), as MoonRay writes them.
// What XPU2 does not make yet leaves the scene to MoonRay.
void checkOutputs(const aov::Plan& plan, bool gpu, bool volumes) {
    // Deep outputs (aov_deep.h, aov_deep_write.h): hard surfaces' beauty and alpha, up to three deep IDs, files of deep
    // outputs alone; a scene with volumes is left to MoonRay, whose deep volume segments XPU2 does not make.
    if (plan.deep) {
        cpu::need(plan.deepRefused.empty(), plan.deepRefused + " is not rendered by XPU2 yet");
        cpu::need(plan.deepIds.size() <= 3, "Deep output with more than three deep ID attributes is not rendered by XPU2 yet");
        cpu::need(!volumes, "Deep output of a scene with volumes is not rendered by XPU2 yet (deep volume segments)");
        for (const aov::File& f : plan.files) {
            bool mixed = false;
            aov::deepFile(f, mixed);
            cpu::need(!mixed, f.name + " has a mixture of deep and non-deep images");
        }
    }
    // Checkpoints and resume: a frame by sampling generations saves its films and where its generations stood between two
    // of them (async::ResumeState, saveGenerations); a uniform frame goes in stages of samples (stagedFrame). Either is
    // saved beside its checkpoint files and read back by a render taken up. MoonRay's own saves are not read (they say
    // which samples a tile holds, progressCheckpointTileSamples, not XPU2's film): such a render begins anew, and says so.
    (void)plan;
}

// A checkpoint render's saves (Safe Denoising), on a thread of their own so that the render goes on meanwhile: each the
// frame so far, written to its files' checkpoint names, each file reported as MoonRay reports it ("Wrote: <path>"),
// which the kit follows. A save asked for while one is being written is let go: the next one is soon.
class Checkpoints {
public:
    Checkpoints() : thread_([this] { loop(); }) {}
    ~Checkpoints() {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            stop_ = true;
        }
        wake_.notify_all();
        thread_.join();
    }
    // Before a frame: the plan and display filters its saves use. The plan held: a coarse first pass's, given before it,
    // was let go once the full plan took its place, and the saves read its outputs after they were freed (nothing saved,
    // "basic_string::_M_create", or a crash at the first checkpoint, one render in five).
    void frame(std::shared_ptr<const aov::Plan> plan, aov::DisplayFilters* filters, unsigned width, unsigned height) {
        wait();
        std::lock_guard<std::mutex> lock(mutex_);
        plan_ = std::move(plan);
        filters_ = filters;
        width_ = width;
        height_ = height;
    }
    // first: written before the save's files (a resumable checkpoint's state), so that their "Wrote:" lines mean it is whole.
    void save(async::RenderResult&& sofar, std::function<void()> first = {}) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (busy_ || !plan_) return;
        pending_ = std::move(sofar);
        first_ = std::move(first);
        busy_ = true;
        wake_.notify_all();
    }
    // Returns once no save is being written (before a frame's own files, or another scene).
    void wait() {
        std::unique_lock<std::mutex> lock(mutex_);
        done_.wait(lock, [&] { return !busy_; });
    }

private:
    void loop() {
        for (;;) {
            async::RenderResult r;
            std::function<void()> first;
            std::shared_ptr<const aov::Plan> plan;
            aov::DisplayFilters* filters;
            unsigned width, height;
            {
                std::unique_lock<std::mutex> lock(mutex_);
                wake_.wait(lock, [&] { return stop_ || busy_; });
                if (stop_) return;
                r = std::move(pending_);
                first = std::move(first_);
                plan = plan_;
                filters = filters_;
                width = width_;
                height = height_;
            }
            try {
                if (first) first();
                const WritingRoom room;  // room to write in near the memory ceiling
                if (filters && !filters->empty()) {
                    std::vector<std::vector<float>> filtered;
                    filters->run(*plan, r, filtered);
                    size_t k = 0;
                    for (const aov::Output* out : plan->all)
                        if (out->result == aov::ResultDisplayFilter && k < filtered.size()) r.displayFilters[out->name] = std::move(filtered[k++]);
                }
                std::vector<std::string> warnings;
                const std::string error = aov::writeOutputs(*plan, r, width, height, warnings, true, [](const std::string& name) {
                    std::printf("Wrote: %s\n", name.c_str());
                    std::fflush(stdout);
                });
                if (!error.empty()) std::printf("MoonRay XPU2: checkpoint not saved: %s\n", error.c_str());
            } catch (const std::exception& e) {
                std::printf("MoonRay XPU2: checkpoint not saved: %s\n", e.what());
            }
            std::fflush(stdout);
            {
                std::lock_guard<std::mutex> lock(mutex_);
                busy_ = false;
            }
            done_.notify_all();
        }
    }
    std::mutex mutex_;
    std::condition_variable wake_, done_;
    bool stop_ = false, busy_ = false;
    async::RenderResult pending_;
    std::function<void()> first_;
    std::shared_ptr<const aov::Plan> plan_;
    aov::DisplayFilters* filters_ = nullptr;
    unsigned width_ = 0, height_ = 0;
    std::thread thread_;
};

// A checkpoint render's film (checkpoint_active, resume_render): the frame rendered in stages of sample indices, each
// stage every pixel's samples [first, first + count) as Rhizome's shares render them (RenderOptions::share), merged here
// by each output's filter (async::mergeAovPixel). After every stage the film holds exactly the first `done` samples of
// every pixel, so a save says which samples it holds, and a render taken up from it renders the rest: the samples
// are defined by their identity, so the frame is the one an uninterrupted render makes. Saved beside the checkpoint
// files as <checkpoint file>.xpu2resume.
struct StagedFilm {
    aov::Tables tables;
    U32 width = 0, height = 0, spp = 0, done = 0;
    size_t pixels = 0;
    std::vector<double> sums, odd, aovs;
    std::vector<float> depths;
    std::vector<U32> counts;
    std::shared_ptr<aov::CryptoBuffer> crypto;
    bool multiPresence = false;

    static constexpr uint32_t Magic = 0x53523258u;  // "X2RS"
    static constexpr uint32_t Version = 1;

    void init(const async::Renderer& r, const cpu::Plan& plan) {
        tables = r.aovTables();
        width = plan.width, height = plan.height, done = 0;
        spp = plan.spp;
        for (unsigned s : plan.pixelSamples) spp = std::max<U32>(spp, s);
        pixels = size_t(width) * height;
        sums.assign(pixels * 4, 0.0);
        counts.assign(pixels, 0u);
        odd.clear(), aovs.clear(), depths.clear();
        if (plan.aovs && (plan.aovs->beautyAux || plan.aovs->alphaAux)) odd.assign(pixels * 4, 0.0);
        if (tables.channels) {
            aovs.resize(pixels * tables.channels);
            depths.resize(pixels * std::max<U32>(tables.closestCount, 1));
            for (size_t p = 0; p < pixels; ++p) async::initAovPixel(tables, aovs.data() + p * tables.channels, depths.data() + p * tables.closestCount);
        }
        crypto.reset();
        if (plan.aovs && plan.aovs->cryptomatte) {
            crypto = std::make_shared<aov::CryptoBuffer>();
            multiPresence = plan.aovs->cryptoMultiPresence;
            crypto->init(width, height, plan.aovs->cryptoCategories, multiPresence);
        }
    }
    // A stage's result (a share of the whole frame) added in.
    void add(const async::RenderResult& r) {
        for (size_t p = 0; p < pixels && p < r.counts.size(); ++p) {
            const U32 k = r.counts[p];
            if (!k) continue;
            counts[p] += k;
            for (int c = 0; c < 4; ++c) sums[p * 4 + c] += double(r.rgba[p * 4 + c]) * k;
            if (!odd.empty() && r.odd.size() >= (p + 1) * 4)
                for (int c = 0; c < 4; ++c) odd[p * 4 + c] += double(r.odd[p * 4 + c]) * k;
        }
        if (tables.channels && !r.aovRaw.empty())
            for (size_t p = r.shareFrom; p < r.shareTo && p < pixels; ++p) {
                const size_t b = p - r.shareFrom;
                async::mergeAovPixel(tables, aovs.data() + p * tables.channels, depths.data() + p * tables.closestCount,
                                     r.aovRaw.data() + b * tables.channels, r.aovRawDepths.data() + b * tables.closestCount);
            }
        if (crypto && r.crypto && !r.crypto->empty())
            for (size_t p = 0; p < pixels; ++p)
                for (U32 c = 0; c < crypto->categories() && c < r.crypto->categories(); ++c)
                    for (const auto& g : r.crypto->fragments(c, p)) crypto->merge(p, c, g);
    }
    // The frame so far as a frame's end makes it: means, AOVs resolved, Cryptomatte finalized. Statistics from base.
    async::RenderResult result(async::Renderer& renderer, async::RenderResult base = {}) const {
        base.rgba.assign(pixels * 4, 0.0f);
        base.counts = counts;
        base.odd.clear();
        if (!odd.empty()) base.odd.assign(pixels * 4, 0.0f);
        for (size_t p = 0; p < pixels; ++p)
            if (counts[p])
                for (int c = 0; c < 4; ++c) {
                    base.rgba[p * 4 + c] = float(sums[p * 4 + c] / counts[p]);
                    if (!odd.empty()) base.odd[p * 4 + c] = float(odd[p * 4 + c] / counts[p]);
                }
        base.aov.clear();
        if (tables.channels) renderer.resolveMerged(aovs, depths, base.counts, base.aov);
        base.crypto.reset();
        if (crypto) {
            base.crypto = std::make_shared<aov::CryptoBuffer>(*crypto);
            base.crypto->finalize(base.counts);
        }
        base.aovRaw.clear(), base.aovRawDepths.clear();
        return base;
    }
    // The film and how far it is, to path (written whole, then named).
    bool save(const std::string& path, std::string& error) const {
        const std::string part = path + ".part";
        {
            std::ofstream f(part, std::ios::binary | std::ios::trunc);
            if (!f) {
                error = "cannot write " + part;
                return false;
            }
            auto u32 = [&](uint32_t v) { f.write(reinterpret_cast<const char*>(&v), sizeof v); };
            auto u64 = [&](uint64_t v) { f.write(reinterpret_cast<const char*>(&v), sizeof v); };
            auto array = [&](const auto& v) {
                u64(v.size());
                f.write(reinterpret_cast<const char*>(v.data()), std::streamsize(v.size() * sizeof(v[0])));
            };
            u32(Magic), u32(Version), u32(width), u32(height), u32(spp), u32(done), u32(tables.channels), u32(tables.closestCount);
            array(sums), array(counts), array(odd), array(aovs), array(depths);
            const U32 cats = crypto ? crypto->categories() : 0u;
            u32(cats);
            for (size_t p = 0; p < pixels && cats; ++p)
                for (U32 c = 0; c < cats; ++c) {
                    const auto& list = crypto->fragments(c, p);
                    u32(uint32_t(list.size()));
                    f.write(reinterpret_cast<const char*>(list.data()), std::streamsize(list.size() * sizeof(aov::CryptoBuffer::Fragment)));
                }
            if (!f) {
                error = "cannot write " + part;
                return false;
            }
        }
        std::error_code e;
        std::filesystem::rename(part, path, e);
        if (e) {
            error = "cannot name " + path + ": " + e.message();
            return false;
        }
        return true;
    }
    // A save read back into this film (initialised for the same scene); why not, if it does not fit.
    bool load(const std::string& path, std::string& why) {
        std::ifstream f(path, std::ios::binary);
        if (!f) {
            why = "no saved render at " + path;
            return false;
        }
        bool bad = false;
        auto u32 = [&]() {
            uint32_t v = 0;
            if (!f.read(reinterpret_cast<char*>(&v), sizeof v)) bad = true;
            return v;
        };
        auto array = [&](auto& v, size_t expected) {
            uint64_t n = 0;
            if (!f.read(reinterpret_cast<char*>(&n), sizeof n) || n != expected) {
                bad = true;
                return;
            }
            v.resize(size_t(n));
            if (!f.read(reinterpret_cast<char*>(v.data()), std::streamsize(v.size() * sizeof(v[0])))) bad = true;
        };
        if (u32() != Magic || u32() != Version) {
            why = path + " is not an XPU2 save";
            return false;
        }
        const U32 w = u32(), h = u32(), s = u32(), d = u32(), ch = u32(), cl = u32();
        if (bad || w != width || h != height || s != spp || ch != tables.channels || cl != tables.closestCount || d > spp) {
            why = path + " is of another render (its size, samples or outputs differ)";
            return false;
        }
        std::vector<double> sums2, odd2, aovs2;
        std::vector<U32> counts2;
        std::vector<float> depths2;
        array(sums2, sums.size()), array(counts2, counts.size()), array(odd2, odd.size()), array(aovs2, aovs.size()), array(depths2, depths.size());
        const U32 cats = u32();
        if (bad || cats != (crypto ? crypto->categories() : 0u)) {
            why = path + " is of another render (its outputs differ)";
            return false;
        }
        std::shared_ptr<aov::CryptoBuffer> crypto2;
        if (crypto) {
            crypto2 = std::make_shared<aov::CryptoBuffer>();
            crypto2->init(width, height, cats, multiPresence);
            for (size_t p = 0; p < pixels && !bad; ++p)
                for (U32 c = 0; c < cats && !bad; ++c) {
                    const uint32_t n = u32();
                    if (n > 4096) bad = true;
                    for (uint32_t k = 0; k < n && !bad; ++k) {
                        aov::CryptoBuffer::Fragment g;
                        if (!f.read(reinterpret_cast<char*>(&g), sizeof g)) bad = true;
                        else crypto2->merge(p, c, g);
                    }
                }
        }
        if (bad) {
            why = path + " is cut short";
            return false;
        }
        sums.swap(sums2), counts.swap(counts2), odd.swap(odd2), aovs.swap(aovs2), depths.swap(depths2);
        if (crypto) crypto = crypto2;
        done = d;
        return true;
    }
};

// Where a checkpoint render's film is saved, beside its first checkpoint file (or its first file), and where a render to
// be taken up looks for it: beside its resume file, its checkpoint file or its file, the first there.
inline std::string stagedSavePath(const aov::Plan& plan) {
    for (const aov::File& f : plan.files)
        if (!f.checkpoint.empty()) return f.checkpoint + ".xpu2resume";
    return plan.files.empty() ? std::string("checkpoint.exr.xpu2resume") : plan.files[0].name + ".xpu2resume";
}
inline std::string stagedResumePath(const aov::Plan& plan) {
    for (const aov::File& f : plan.files)
        for (const std::string* name : {&f.resume, &f.checkpoint, &f.name})
            if (!name->empty() && std::filesystem::exists(*name + ".xpu2resume")) return *name + ".xpu2resume";
    return stagedSavePath(plan);
}
// The samples a stage takes: about a sixteenth of the frame's (XPU2_SESSION_CHECKPOINT_STAGE sets it).
inline U32 stagedStep(U32 spp) {
    if (const char* v = std::getenv("XPU2_SESSION_CHECKPOINT_STAGE")) {
        const long n = std::strtol(v, nullptr, 10);
        if (n > 0) return U32(n);
    }
    return std::max<U32>(1u, (spp + 15) / 16);
}

// A frame stopped by hand (drained) keeps the picture its previews showed. Its pixels no sample reached yet (cells the
// frame had not come to) were black: in the beauty they are filled as the previews fill them (Renderer::fillGaps: from
// the finest level of a pyramid of averages that covers them), and every other output takes the values of a pixel with
// samples in that same block, so that neither the picture kept nor the files the kit denoises show black squares. Their
// counts stay none: a save taken up later still renders them. Only within the sub viewport (view: min x, min y, max x,
// max y, half open), whose outside takes no samples; a camera that makes no ray for some pixels (a fisheye's corners)
// is left as it is.
void fillDrained(async::RenderResult& r, const cpu::Plan& plan, U32 aovChannels) {
    const U32 w = plan.width, h = plan.height;
    const size_t pixels = size_t(w) * h;
    if (!w || !h || r.counts.size() < pixels || r.rgba.size() < pixels * 4) return;
    if (plan.camera.type == surface::CameraFisheye || plan.camera.type == surface::CameraBake) return;
    const int* view = plan.viewport;
    auto inView = [&](U32 x, U32 y) { return int(x) >= view[0] && int(y) >= view[1] && int(x) < view[2] && int(y) < view[3]; };
    size_t reached = 0, gaps = 0;
    for (U32 y = 0; y < h; ++y)
        for (U32 x = 0; x < w; ++x) {
            const size_t i = size_t(y) * w + x;
            if (r.counts[i]) ++reached;
            else gaps += inView(x, y);
        }
    if (!reached || !gaps) return;
    // Level k holds blocks of 2^(k+1) pixels a side: the beauty's sums over the pixels with samples, their number, and
    // one of them.
    struct Level {
        U32 w, h;
        std::vector<float> sum;
        std::vector<U32> n, one;
    };
    std::vector<Level> levels;
    auto level = [&](U32 lw, U32 lh) {
        Level l{(lw + 1) / 2, (lh + 1) / 2, {}, {}, {}};
        l.sum.assign(size_t(l.w) * l.h * 4, 0.0f);
        l.n.assign(size_t(l.w) * l.h, 0u);
        l.one.assign(size_t(l.w) * l.h, ~0u);
        return l;
    };
    {
        Level l = level(w, h);
        for (U32 y = 0; y < h; ++y)
            for (U32 x = 0; x < w; ++x) {
                const size_t i = size_t(y) * w + x;
                if (!r.counts[i]) continue;
                const size_t to = size_t(y / 2) * l.w + x / 2;
                for (int c = 0; c < 4; ++c) l.sum[to * 4 + c] += std::isfinite(r.rgba[i * 4 + c]) ? r.rgba[i * 4 + c] : 0.0f;
                if (!l.n[to]++) l.one[to] = U32(i);
            }
        levels.push_back(std::move(l));
    }
    while (levels.back().w > 1 || levels.back().h > 1) {
        const Level& f = levels.back();
        Level l = level(f.w, f.h);
        for (U32 y = 0; y < f.h; ++y)
            for (U32 x = 0; x < f.w; ++x) {
                const size_t from = size_t(y) * f.w + x, to = size_t(y / 2) * l.w + x / 2;
                if (!f.n[from]) continue;
                for (int c = 0; c < 4; ++c) l.sum[to * 4 + c] += f.sum[from * 4 + c];
                if (!l.n[to]) l.one[to] = f.one[from];
                l.n[to] += f.n[from];
            }
        levels.push_back(std::move(l));
    }
    const bool odd = r.odd.size() >= pixels * 4, aovs = aovChannels && r.aov.size() >= pixels * aovChannels;
    for (U32 y = 0; y < h; ++y)
        for (U32 x = 0; x < w; ++x) {
            const size_t i = size_t(y) * w + x;
            if (r.counts[i] || !inView(x, y)) continue;
            for (size_t k = 0; k < levels.size(); ++k) {
                const Level& l = levels[k];
                const size_t at = size_t(y >> (k + 1)) * l.w + (x >> (k + 1));
                if (!l.n[at]) continue;
                for (int c = 0; c < 4; ++c) r.rgba[i * 4 + c] = l.sum[at * 4 + c] / float(l.n[at]);
                const size_t from = l.one[at];
                if (odd)
                    for (int c = 0; c < 4; ++c) r.odd[i * 4 + c] = r.odd[from * 4 + c];
                if (aovs) std::copy_n(r.aov.begin() + from * aovChannels, aovChannels, r.aov.begin() + i * aovChannels);
                break;
            }
        }
}

// A checkpoint render: the frame in stages (StagedFilm), its pictures the film so far with the stage under way blended
// in, the film saved every checkpoint_interval (the checkpoint files, and the .xpu2resume beside them), and with
// resume_render taken up from its save. Uniform: a stage samples every pixel alike, whatever the scene's sampling.
async::RenderResult stagedFrame(async::Renderer& renderer, const async::RenderOptions& base, const async::Watch& watch,
                                const cpu::Plan& plan, Checkpoints& checkpoints) {
    using Clock = std::chrono::steady_clock;
    const aov::Plan& outputs = *plan.aovs;
    StagedFilm film;
    film.init(renderer, plan);
    if (outputs.resume) {
        const std::string path = stagedResumePath(outputs);
        std::string why;
        if (film.load(path, why))
            std::printf("MoonRay XPU2: the render taken up from %s: %u of %u samples a pixel done\n", path.c_str(), film.done, film.spp);
        else
            std::printf("MoonRay XPU2: the render begun anew (%s)\n", why.c_str());
        std::fflush(stdout);
    }
    std::printf("MoonRay XPU2: a checkpoint render: every pixel sampled alike, %u samples a pixel in stages of %u\n", film.spp, stagedStep(film.spp));
    std::fflush(stdout);
    const std::string savePath = stagedSavePath(outputs);
    const double interval = std::max(1.0, outputs.checkpointMinutes * 60.0);
    auto lastSave = Clock::now();
    async::RenderResult last, total;
    unsigned long long cpuSamples = 0, gpuSamples = 0, launches = 0;
    double seconds = 0;
    bool drained = false;
    while (film.done < film.spp) {
        const U32 first = film.done, count = std::min(stagedStep(film.spp), film.spp - first);
        const double whole = double(film.spp);
        // The pictures: the film so far, the stage's samples blended in by how far it is.
        async::Watch stage = watch;
        stage.checkpoint = nullptr;
        stage.checkpointSeconds = 0;
        auto blend = [&film, count](const float* stageMean, size_t stride, double fraction, float* out, size_t outStride) {
            const double n = fraction * count;
            for (size_t p = 0; p < film.pixels; ++p) {
                const double k = film.counts[p];
                for (int c = 0; c < 3; ++c) {
                    const double s = std::isfinite(stageMean[p * stride + c]) ? stageMean[p * stride + c] : 0.0;
                    out[p * outStride + c] = k + n > 0 ? float((film.sums[p * 4 + c] + s * n) / (k + n)) : 0.0f;
                }
            }
        };
        if (watch.preview)
            stage.preview = [&, first](const std::vector<float>& rgb, U32 w, U32 h, double fraction) {
                if (!first || rgb.size() < film.pixels * 3) return watch.preview(rgb, w, h, (first + fraction * count) / whole);
                std::vector<float> mixed(rgb.size());
                blend(rgb.data(), 3, fraction, mixed.data(), 3);
                watch.preview(mixed, w, h, (first + fraction * count) / whole);
            };
        if (watch.previewResult)
            stage.previewResult = [&, first](const async::RenderResult& sofar, double fraction) {
                if (!first || sofar.rgba.size() < film.pixels * 4) return watch.previewResult(sofar, (first + fraction * count) / whole);
                async::RenderResult mixed = sofar;
                blend(sofar.rgba.data(), 4, fraction, mixed.rgba.data(), 4);
                for (size_t p = 0; p < film.pixels && p < mixed.counts.size(); ++p) mixed.counts[p] += film.counts[p];
                watch.previewResult(mixed, (first + fraction * count) / whole);
            };
        async::RenderOptions o = base;
        o.watch = &stage;
        o.share = true;
        o.region[0] = 0, o.region[1] = 0, o.region[2] = int(plan.width), o.region[3] = int(plan.height);
        o.sampleFirst = first, o.sampleCount = count;
        o.partial = false;  // every sample whole: the stages must add up to the frame
        o.coverOnDrain = first == 0;  // a stop in a later stage keeps the film so far, which covers every pixel
        o.deviceChain = false;
        last = renderer.render(o);
        if (last.failed || last.cancelled) return last;
        film.add(last);
        cpuSamples += last.cpuSamples, gpuSamples += last.gpuSamples, launches += last.launches, seconds += last.seconds;
        if (last.drained) {
            drained = true;
            break;
        }
        film.done = first + count;
        // A save every checkpoint_interval: the checkpoint files (on their own thread) and the film beside them.
        if (outputs.checkpoint && film.done < film.spp &&
            std::chrono::duration<double>(Clock::now() - lastSave).count() >= interval) {
            lastSave = Clock::now();
            checkpoints.save(film.result(renderer));
            std::string error;
            if (film.save(savePath, error))
                std::printf("MoonRay XPU2: checkpoint: %u of %u samples a pixel, saved to %s\n", film.done, film.spp, savePath.c_str());
            else
                std::printf("MoonRay XPU2: checkpoint not saved: %s\n", error.c_str());
            std::fflush(stdout);
        }
    }
    total = film.result(renderer, std::move(last));
    total.cpuSamples = cpuSamples, total.gpuSamples = gpuSamples, total.launches = launches, total.seconds = seconds;
    total.drained = drained;
    // A finished render's save: the whole frame, so that a render taken up from it again has nothing left to do.
    if (outputs.checkpoint && !drained) {
        std::string error;
        if (!film.save(savePath, error)) std::printf("MoonRay XPU2: checkpoint not saved: %s\n", error.c_str());
    }
    return total;
}

// A frame by sampling generations as its resumable checkpoint saves it (async::ResumeState), beside its checkpoint files
// as <checkpoint file>.xpu2resume, under its own mark ("X2RG"; a uniform frame's staged film is "X2RS"): the frame's
// size and sampling first, to be checked when it is read back, then the films and the generations.
// (2: the generations' own state holds more, adaptive::Cellular::save; one saved before is begun again.)
constexpr uint32_t GenerationsMagic = 0x47523258u, GenerationsVersion = 2;
struct GenerationsHeader {
    uint32_t magic = GenerationsMagic, version = GenerationsVersion, width = 0, height = 0, minSamples = 0, maxSamples = 0;
    unsigned long long budget = 0;
    uint32_t bySamples = 0, channels = 0, closest = 0;
    float noise = 0;
    static GenerationsHeader of(const cpu::Plan& plan, const aov::Tables& t) {
        GenerationsHeader h;
        h.width = plan.width, h.height = plan.height, h.minSamples = plan.minSamples, h.maxSamples = plan.maxSamples;
        h.budget = plan.sampleBudget, h.bySamples = plan.budgetBySamples ? 1u : 0u, h.noise = plan.noiseTarget;
        h.channels = t.channels, h.closest = t.closestCount;
        return h;
    }
    bool same(const GenerationsHeader& o) const {
        return magic == o.magic && version == o.version && width == o.width && height == o.height && minSamples == o.minSamples &&
               maxSamples == o.maxSamples && budget == o.budget && bySamples == o.bySamples && noise == o.noise && channels == o.channels &&
               closest == o.closest;
    }
};
inline bool saveGenerations(const std::string& path, const GenerationsHeader& h, const async::ResumeState& s, std::string& error) {
    const std::string part = path + ".part";
    {
        std::ofstream f(part, std::ios::binary | std::ios::trunc);
        if (!f) {
            error = "cannot write " + part;
            return false;
        }
        auto raw = [&](const void* p, size_t n) { f.write(static_cast<const char*>(p), std::streamsize(n)); };
        auto array = [&](const auto& v) {
            const uint64_t n = v.size();
            raw(&n, sizeof n);
            raw(v.data(), v.size() * sizeof(v[0]));
        };
        raw(&h, sizeof h);
        array(s.sums), array(s.odd), array(s.counts), array(s.planned), array(s.aovRaw), array(s.aovDepths), array(s.expected),
            array(s.trace), array(s.cells);
        const uint32_t generated = s.generated, stop = s.stop ? 1u : 0u;
        raw(&generated, sizeof generated), raw(&stop, sizeof stop);
        raw(&s.spent, sizeof s.spent), raw(&s.budgetSeconds, sizeof s.budgetSeconds), raw(&s.elapsed, sizeof s.elapsed);
        const uint32_t cats = s.crypto && !s.crypto->empty() ? s.crypto->categories() : 0u;
        raw(&cats, sizeof cats);
        const size_t pixels = size_t(h.width) * h.height;
        for (size_t p = 0; p < pixels && cats; ++p)
            for (uint32_t c = 0; c < cats; ++c) {
                const auto& list = s.crypto->fragments(c, p);
                const uint32_t n = uint32_t(list.size());
                raw(&n, sizeof n);
                raw(list.data(), list.size() * sizeof(aov::CryptoBuffer::Fragment));
            }
        if (!f) {
            error = "cannot write " + part;
            return false;
        }
    }
    std::error_code e;
    std::filesystem::rename(part, path, e);
    if (e) {
        error = "cannot name " + path + ": " + e.message();
        return false;
    }
    return true;
}
inline std::shared_ptr<async::ResumeState> loadGenerations(const std::string& path, const GenerationsHeader& want, bool multiPresence,
                                                           std::string& why) {
    std::ifstream f(path, std::ios::binary);
    if (!f) {
        why = "no saved render at " + path;
        return nullptr;
    }
    bool bad = false;
    auto raw = [&](void* p, size_t n) {
        if (n && !f.read(static_cast<char*>(p), std::streamsize(n))) bad = true;
    };
    auto array = [&](auto& v) {
        uint64_t n = 0;
        raw(&n, sizeof n);
        if (bad || n > (uint64_t(1) << 34)) {
            bad = true;
            return;
        }
        v.resize(size_t(n));
        raw(v.data(), v.size() * sizeof(v[0]));
    };
    GenerationsHeader h;
    raw(&h, sizeof h);
    if (bad || h.magic != GenerationsMagic) {
        why = path + " is not a saved render by sampling generations";
        return nullptr;
    }
    if (!h.same(want)) {
        why = path + " is of another render (its size, sampling or outputs differ)";
        return nullptr;
    }
    auto s = std::make_shared<async::ResumeState>();
    array(s->sums), array(s->odd), array(s->counts), array(s->planned), array(s->aovRaw), array(s->aovDepths), array(s->expected),
        array(s->trace), array(s->cells);
    uint32_t generated = 0, stop = 0, cats = 0;
    raw(&generated, sizeof generated), raw(&stop, sizeof stop);
    raw(&s->spent, sizeof s->spent), raw(&s->budgetSeconds, sizeof s->budgetSeconds), raw(&s->elapsed, sizeof s->elapsed);
    raw(&cats, sizeof cats);
    s->generated = generated, s->stop = stop != 0;
    const size_t pixels = size_t(h.width) * h.height;
    if (cats && !bad) {
        s->crypto = std::make_shared<aov::CryptoBuffer>();
        s->crypto->init(h.width, h.height, cats, multiPresence);
        for (size_t p = 0; p < pixels && !bad; ++p)
            for (uint32_t c = 0; c < cats && !bad; ++c) {
                uint32_t n = 0;
                raw(&n, sizeof n);
                if (n > 4096) bad = true;
                for (uint32_t k = 0; k < n && !bad; ++k) {
                    aov::CryptoBuffer::Fragment g;
                    raw(&g, sizeof g);
                    if (!bad) s->crypto->merge(p, c, g);
                }
            }
    }
    if (bad || s->sums.size() != pixels * 4 || s->counts.size() != pixels || s->planned.size() != pixels) {
        why = path + " is cut short";
        return nullptr;
    }
    return s;
}

// The outlines of the work, thirty times a second, from a thread of their own.
class Outlines {
public:
    explicit Outlines(bool on) : on_(on) {
        if (on_) thread_ = std::thread([this] { loop(); });
    }
    ~Outlines() {
        stop_.store(true);
        if (thread_.joinable()) thread_.join();
    }
    void watch(const async::Renderer* renderer, const std::string& id, U32 width, U32 height) {
        std::lock_guard<std::mutex> lock(mutex_);
        renderer_ = renderer;
        id_ = id;
        width_ = width;
        height_ = height;
    }

private:
    void loop() {
        std::vector<U32> tiles, cells, live, deferred, provisional;
        while (!stop_.load()) {
            {
                std::lock_guard<std::mutex> lock(mutex_);
                if (renderer_) {
                    renderer_->activity(tiles, cells);
                    renderer_->liveTiles(live);
                    tell(tiles, cells, renderer_->cellSize(), live);
                    renderer_->handoff(deferred, provisional);
                    handoff(deferred, provisional);
                } else {
                    // Between frames nothing waits: what was shown is taken away.
                    handoffEnded();
                }
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(33));
        }
    }
    // Where the GPU has handed samples on and they still wait (Renderer::handoff, async_cpu.h HandoffTiles), which the kit
    // fills over the picture: @@MODO_DEFERRED_TILES, the samples it deferred to the CPU lane, and
    // @@MODO_PROVISIONAL_TILES, its provisional samples not yet rendered again in full. A line of each when what it holds
    // changes, and again every half second while it holds any (in case the kit missed one); one with none once they
    // are all rendered or the frame has ended.
    void handoff(const std::vector<U32>& deferred, const std::vector<U32>& provisional) {
        const std::vector<U32>* kinds[2] = {&deferred, &provisional};
        const auto now = Clock::now();
        for (int k = 0; k < 2; ++k) {
            std::ostringstream s;
            s << HandoffNames[k] << " " << id_ << " " << width_ << " " << height_;
            const std::string head = s.str();
            for (const auto& r : outline::tileBlocks(*kinds[k], width_, height_))
                s << " " << r.x0 << "," << r.y0 << "," << r.x1 << "," << r.y1;
            const std::string text = s.str();
            const bool any = text.size() > head.size();
            if (text == handoffSent_[k] && (!any || now - handoffAt_[k] < std::chrono::milliseconds(500))) continue;
            modoProtocolLine(text);
            handoffSent_[k] = text;
            handoffHead_[k] = head;
            handoffAt_[k] = now;
        }
    }
    void handoffEnded() {
        for (int k = 0; k < 2; ++k)
            if (handoffSent_[k].size() > handoffHead_[k].size()) {
                modoProtocolLine(handoffHead_[k]);
                handoffSent_[k] = handoffHead_[k];
            }
    }
    static constexpr const char* HandoffNames[2] = {"@@MODO_DEFERRED_TILES", "@@MODO_PROVISIONAL_TILES"};
    std::string handoffSent_[2], handoffHead_[2];
    Clock::time_point handoffAt_[2];
    struct Rect {
        U32 x0, y0, x1, y1;
        bool operator<(const Rect& o) const { return std::tie(x0, y0, x1, y1) < std::tie(o.x0, o.y0, o.x1, o.y1); }
    };
    // In the film's coordinates, which are MoonRay's.
    Rect rect(U32 x0, U32 y0, U32 side) const { return {x0, y0, std::min(x0 + side, width_), std::min(y0 + side, height_)}; }
    void tell(const std::vector<U32>& tiles, const std::vector<U32>& cells, U32 cellSize, const std::vector<U32>& live) {
        const U32 tilesX = (width_ + TileSize - 1) / TileSize, cellsX = (width_ + cellSize - 1) / cellSize;
        std::vector<Rect> workers, gpuWorkers;
        for (U32 t : tiles) workers.push_back(rect(t % tilesX * TileSize, t / tilesX * TileSize, TileSize));
        for (U32 c : cells) {
            if (gpuWorkers.size() >= 512) break;
            gpuWorkers.push_back(rect(c % cellsX * cellSize, c / cellsX * cellSize, cellSize));
        }
        // The buckets are the work grid's cells (the cellular rules move workers between them): those the CPU's
        // workers are in, and those the GPU's queued launches hold.
        std::set<Rect> buckets;
        // An adaptive frame's buckets are its live tiles, the generation being sampled (runs of them along each row
        // of tiles, so a large image's cells fit the line).
        for (size_t i = 0; i < live.size() && buckets.size() < 512;) {
            size_t j = i + 1;
            while (j < live.size() && live[j] == live[j - 1] + 1 && live[j] / tilesX == live[i] / tilesX) ++j;
            const U32 x0 = live[i] % tilesX * TileSize, y0 = live[i] / tilesX * TileSize;
            buckets.insert({x0, y0, std::min((live[j - 1] % tilesX + 1) * TileSize, width_), std::min(y0 + TileSize, height_)});
            i = j;
        }
        if (!live.empty()) {
            auto line = [&](const char* kind, auto begin, auto end) {
                std::ostringstream s;
                s << kind << " " << id_ << " " << width_ << " " << height_;
                for (auto k = begin; k != end; ++k) s << " " << k->x0 << "," << k->y0 << "," << k->x1 << "," << k->y1;
                modoProtocolLine(s.str());
            };
            line("@@MODO_TILES", buckets.begin(), buckets.end());
            line("@@MODO_WORKERS", workers.begin(), workers.end());
            line("@@MODO_GPU_WORKERS", gpuWorkers.begin(), gpuWorkers.end());
            return;
        }
        for (U32 t : tiles) {
            const U32 x = t % tilesX * TileSize / cellSize * cellSize, y = t / tilesX * TileSize / cellSize * cellSize;
            buckets.insert(rect(x, y, cellSize));
        }
        for (U32 c : cells) {
            if (buckets.size() >= 512) break;
            buckets.insert(rect(c % cellsX * cellSize, c / cellsX * cellSize, cellSize));
        }
        auto line = [&](const char* kind, auto begin, auto end) {
            std::ostringstream s;
            s << kind << " " << id_ << " " << width_ << " " << height_;
            for (auto i = begin; i != end; ++i) s << " " << i->x0 << "," << i->y0 << "," << i->x1 << "," << i->y1;
            modoProtocolLine(s.str());
        };
        line("@@MODO_TILES", buckets.begin(), buckets.end());
        line("@@MODO_WORKERS", workers.begin(), workers.end());
        line("@@MODO_GPU_WORKERS", gpuWorkers.begin(), gpuWorkers.end());
    }
    bool on_;
    std::atomic<bool> stop_{false};
    std::mutex mutex_;
    const async::Renderer* renderer_ = nullptr;
    std::string id_;
    U32 width_ = 0, height_ = 0;
    std::thread thread_;
};

// moonray_xpu2 render (standaloneRender): one frame of a scene rendered to its files and the session ended, without Modo;
// what XPU2 gives up is then MoonRay's, as a preview's is.
struct Standalone {
    bool on = false;
    bool fellBack = false;
    std::string beauty;  // -out: the frame's beauty, as an image of its own beside the scene's outputs
};
Standalone& standalone() {
    static Standalone s;
    return s;
}

// -out of moonray_xpu2 render: the frame's beauty and alpha as one image (OpenEXR, or what the name's extension says),
// its rows from the top as images keep them (the film runs from the bottom).
void writeBeauty(const std::string& path, const async::RenderResult& result, unsigned width, unsigned height) {
    std::vector<float> pixels(size_t(width) * height * 4);
    for (unsigned y = 0; y < height; ++y)
        std::copy_n(result.rgba.data() + size_t(height - 1 - y) * width * 4, size_t(width) * 4, pixels.data() + size_t(y) * width * 4);
    auto out = OIIO::ImageOutput::create(path);
    if (!out) throw std::runtime_error("cannot write " + path + ": " + OIIO::geterror());
    const OIIO::ImageSpec spec(int(width), int(height), 4, OIIO::TypeDesc::FLOAT);
    if (!out->open(path, spec) || !out->write_image(OIIO::TypeDesc::FLOAT, pixels.data()))
        throw std::runtime_error("cannot write " + path + ": " + out->geterror());
    out->close();
    std::printf("Wrote: %s\n", path.c_str());
    std::fflush(stdout);
}

void fallback(const std::string& reason) {
    standalone().fellBack = true;
    std::cerr << "MoonRay XPU2: " << reason << std::endl;
    modoProtocolLine("@@MODO_XPU2 FALLBACK " + oneLine(reason));
}

bool envOn(const char* name, bool otherwise) {
    const char* v = std::getenv(name);
    return v ? std::string(v) == "1" : otherwise;
}

// The shared picture with the screen's fade in (rhea/DESIGN.md 33): Rhea's phase one drawn from the radiance cache (or
// any phase one that replaces another picture rather than following the camera) cross-fades from the picture on screen
// over a short time, where it snapped in at once. Every picture published during the fade is the one the session made,
// blended with the picture on screen when the fade began by smoothstep(elapsed / seconds); a ticker publishes the last
// one again as the time goes (pictures come or not) and, at the end, as it is: the screen ends on the session's own
// picture, bit for bit. The session's own state (the warp, shownCopy, the denoised picture kept) is its pictures as
// made, so XPU2's completion fade under it goes on as before. A camera move ends it (end): drags as before. Calls under
// the session's lock (the one given to begin).
// A frame's end waits for a fade under way (settle) before it reports DONE: the ticker published up to the fade's length
// after it, and the kit takes a frame's DONE as its end (render.py _persistent_ready). XPU2_SESSION_SAY_PICTURE_HASH=1:
// the frame's end says the last picture handed over and the session's own last one (hashes; equal when the screen ends
// on the session's picture).
class FadingShared {
public:
    ModoFilmImage image;  // through a dwVintageFilter's film while the kit looks at one: the last thing done to a picture
    ~FadingShared() {
        stop = true;
        if (ticker.joinable()) ticker.join();
        if (waiter.joinable()) waiter.join();
    }
    bool ready() { return image.ready(); }
    // Realtime through a lens with haze, dust or a filter: its rays go as through a clean glass (cpu::lensRays), and what the
    // lens spreads is laid over each picture here, the last thing but a film (rhea/lens_glow.h), so that Rhea's pictures, XPU2's
    // and those between the two have it alike. The plan's, before its first picture; none for any other plan.
    void through(const cpu::Plan* plan) {
        hazy = false;
        if (!plan || !plan->clearLens || !plan->lens) return;
        surface::Camera camera = plan->camera;
        camera.map = plan->lens->rays(false).data();
        hazy = asTheLens.init(camera, plan->width, plan->height) && asTheLens.lensView() && asTheLens.lensView()->spreads;
    }
    // Whether it does: such a picture has to be whole before any pixel of it can go to the screen.
    bool hazes() const { return hazy; }
    // A frame's beauty (rgba) as the lens leaves it, for the files it is written to.
    void finish(std::vector<float>& rgba, unsigned width, unsigned height) {
        if (rgba.size() != size_t(width) * height * 4 || !spreads("beauty", width, height, rgba.data(), 4)) return;
        rhea::parallel(std::max(1u, std::thread::hardware_concurrency()), height, [&](size_t y) {
            static thread_local std::vector<float> line;
            line.resize(size_t(width) * 3);
            float* row = &rgba[y * width * 4];
            glow.row(unsigned(y), row, 4, line.data());
            for (size_t x = 0; x < width; ++x) std::copy_n(&line[x * 3], 3, &row[x * 4]);
        });
    }
    // Whether a picture of this key and size is one of those, and if so its light spread: glow then has its rows.
    bool spreads(const std::string& key, unsigned width, unsigned height, const float* picture, size_t step) {
        if (!hazy || (key != "beauty" && key != "denoised_beauty") || width != asTheLens.width || height != asTheLens.height) return false;
        return glow.of(asTheLens.lensFrame(), picture, step, width, height, [](size_t n, const auto& f) { rhea::parallel(std::max(1u, std::thread::hardware_concurrency()), n, f); });
    }
    template <class Sample>
    bool publish(const std::string& generation, const std::string& key, unsigned width, unsigned height, Sample sample) {
        late.have = false;  // a newer picture than the one that waits (publishSoon)
        if (f.active && (key != f.key || width != f.w || height != f.h)) f.active = false;
        const double s = f.active ? weight() : 1.0;
        const bool ended = f.active && s >= 1.0;
        if (ended) f.active = false;
        bool ok;
        if (!f.active) {
            uint64_t h = 0;
            ok = image.publish(generation, key, width, height, [&](size_t i, float* px) {
                sample(i, px);
                if (sayHash()) h += pixelHash(i, px);
            });
            if (ok && sayHash()) ownHash = lastHash = h;
        } else {
            // The session's picture kept (the ticker's to publish again), and shown blended with the one the fade began on.
            const size_t n = size_t(width) * height;
            f.target.resize(n * 3);
            for (size_t i = 0; i < n; ++i) sample(i, &f.target[i * 3]);
            f.generation = generation, f.haveTarget = true;
            if (sayHash()) {
                uint64_t h = 0;
                for (size_t i = 0; i < n; ++i) h += pixelHash(i, &f.target[i * 3]);
                ownHash = h;
            }
            ok = blended(s);
            if (ok) ++f.pictures;
        }
        if (ok) lastKey = key, lastW = width, lastH = height, lastAt = std::chrono::steady_clock::now();
        if (ended) said("the session's next picture as it is");
        return ok;
    }
    // A picture made a row at a time (row(y, its width * 3 floats)), the rows by several threads at once, straight into the
    // shared memory; a fade under way blends it as any other.
    template <class Row>
    static void rows(unsigned width, unsigned height, float* to, const Row& row) {
        rhea::parallel(std::max(1u, std::thread::hardware_concurrency()), height, [&](size_t y) { row(unsigned(y), to + y * width * 3); });
    }
    template <class Row>
    bool publishRows(const std::string& generation, const std::string& key, unsigned width, unsigned height, const Row& row) {
        if (!hazy) return publishAsIs(generation, key, width, height, row);
        clean.resize(size_t(width) * height * 3);
        rows(width, height, clean.data(), row);
        const bool spread = spreads(key, width, height, clean.data(), 3);
        return publishAsIs(generation, key, width, height, [&](unsigned y, float* to) { cleanRow(spread, width, y, to); });
    }
    template <class Row>
    bool publishAsIs(const std::string& generation, const std::string& key, unsigned width, unsigned height, const Row& row) {
        if (f.active || sayHash()) {
            std::vector<float> rgb(size_t(width) * height * 3);
            rows(width, height, rgb.data(), row);
            return publish(generation, key, width, height, [&](size_t i, float* px) { std::copy_n(&rgb[i * 3], 3, px); });
        }
        late.have = false;  // a newer picture than the one that waits (publishSoon)
        const bool ok = image.publishBytes(generation, key, width, height, 3 * sizeof(float), [&](void* to) { rows(width, height, static_cast<float*>(to), row); });
        if (ok) lastKey = key, lastW = width, lastH = height, lastAt = std::chrono::steady_clock::now();
        return ok;
    }
    // A picture not to be lost where the kit has not taken the last one yet (it takes one at a time, and Modo's thread is
    // held by Modo's own drawing after a camera move: 0.3 s on the user's Hyundai, 2026-12-23, where the move's finished
    // picture was dropped and the screen waited for XPU2's first samples): published now, else kept, the newest alone, and
    // published within 2 ms of there being room. Any picture published meanwhile takes its place.
    template <class Row>
    bool publishSoon(const std::string& generation, const std::string& key, unsigned width, unsigned height, const Row& row, std::mutex& lock) {
        if (publishRows(generation, key, width, height, row)) return true;
        if (f.active) return false;  // the fade's ticker publishes it
        late.rgb.resize(size_t(width) * height * 3), late.drawn.clear();
        if (hazy) {  // (as publishRows made it)
            const bool spread = spreads(key, width, height, clean.data(), 3);
            rows(width, height, late.rgb.data(), [&](unsigned y, float* to) { cleanRow(spread, width, y, to); });
        } else rows(width, height, late.rgb.data(), row);
        waits(generation, key, width, height, lock);
        return false;
    }
    // A picture (rgba, the film's rows) handed over ready to draw (8-bit RGBA through the kit's display transform, rows top to bottom,
    // its key display8_...: the kit shows it as it comes, nothing converted there), its rows by several threads at once; kept as
    // publishSoon keeps one where the kit has no room for it yet. Not while a fade is under way.
    // each: how many floats a pixel has (three where the drawing itself is given). painted: its pixels are through the transform already, each
    // as soon as its colour stood (rows top to bottom), and only copied.
    bool publishDrawn(const std::string& generation, const std::string& beauty, unsigned width, unsigned height, const float* rgba, const DisplayTable& table, std::mutex& lock,
                      unsigned each = 4, const std::uint8_t* painted = nullptr) {
        late.have = false;
        const std::string key = "display8_" + beauty;
        const bool spread = !painted && spreads(beauty, width, height, rgba, each);
        auto all = [&](void* to) {
            rhea::parallel(std::max(1u, std::thread::hardware_concurrency()), height, [&](size_t top) {
                const size_t y = height - 1 - top;
                const float* from = rgba + y * width * each;
                std::uint8_t* drawn = static_cast<std::uint8_t*>(to) + top * width * 4;
                if (painted) {
                    std::memcpy(drawn, painted + top * width * 4, size_t(width) * 4);
                    return;
                }
                if (!spread) return table.row(from, each, width, drawn);
                static thread_local std::vector<float> line;
                line.resize(size_t(width) * 3);
                glow.row(unsigned(y), from, each, line.data());
                table.row(line.data(), 3, width, drawn);
            });
        };
        if (image.publishBytes(generation, key, width, height, 4, all)) {
            lastKey = key, lastW = width, lastH = height, lastAt = std::chrono::steady_clock::now();
            return true;
        }
        late.drawn.resize(size_t(width) * height * 4);
        all(late.drawn.data());
        waits(generation, key, width, height, lock);
        return false;
    }
    // The same picture as publishRows hands over, drawn through the kit's display transform into the kit's window of its own (modo_live_picture.h),
    // for as long as it is asked for beside the usual way: something is new in the scene, and Modo's thread, which takes the others, is drawing it.
    template <class Row>
    void showBeside(const std::string& beauty, unsigned width, unsigned height, const Row& row, const DisplayTable& table) {
        bool spread = false;
        if (hazy) {
            clean.resize(size_t(width) * height * 3);
            rows(width, height, clean.data(), row);
            spread = spreads(beauty, width, height, clean.data(), 3);
        }
        ModoLivePicture::own().write(width, height, [&](void* to) {
            rhea::parallel(std::max(1u, std::thread::hardware_concurrency()), height, [&](size_t top) {
                static thread_local std::vector<float> line;
                line.resize(size_t(width) * 3);
                const unsigned y = height - 1 - unsigned(top);
                if (hazy) cleanRow(spread, width, y, line.data());
                else row(y, line.data());
                table.row(line.data(), 3, width, static_cast<std::uint8_t*>(to) + top * width * 4);
            });
        });
    }
    // The fade begun from the picture on screen (the last handed over, of this key and size), over seconds. False:
    // nothing of that key and size on screen, or no fade (seconds 0).
    bool begin(const std::string& key, unsigned width, unsigned height, double seconds, std::mutex& lock) {
        const size_t n = size_t(width) * height;
        if (!(seconds > 0) || lastKey != key || lastW != width || lastH != height || !image.last(f.from, n * 3)) return false;
        f.key = key, f.w = width, f.h = height, f.seconds = seconds, f.began = std::chrono::steady_clock::now();
        f.haveTarget = false, f.pictures = 0, f.ticks = 0, f.active = true;
        if (!running) {
            if (ticker.joinable()) ticker.join();  // gone by itself (its last act, under the lock: running cleared)
            running = true;
            ticker = std::thread([this, &lock] { tick(lock); });
        }
        return true;
    }
    // Ended where it is: the next picture published as it is (a camera move, a drag's step).
    void end() {
        if (f.active) said("ended by a camera move");
        f.active = false;
    }
    bool fading() const { return f.active; }
    // A frame's end (before its DONE): a fade under way finished first. It ends by itself within its length (the ticker's
    // last act publishes the session's picture as it is); a command come meanwhile (interrupted) ends it at once on that
    // picture, where the kit has taken the one before (image.ready), else where it is. Returns the seconds waited (-1: no
    // fade under way).
    template <class Interrupted>
    double settle(std::mutex& lock, Interrupted interrupted) {
        const auto from = std::chrono::steady_clock::now();
        bool any = false;
        for (;;) {
            {
                std::lock_guard<std::mutex> hold(lock);
                if (!f.active) break;
                any = true;
                const bool late = std::chrono::steady_clock::now() - from > std::chrono::duration<double>(f.seconds + 2.0);
                if (interrupted() || late) {
                    if (f.haveTarget && image.ready() &&
                        image.publish(f.generation, f.key, f.w, f.h, [&](size_t i, float* px) { std::copy_n(&f.target[i * 3], 3, px); })) {
                        lastHash = ownHash;
                        lastAt = std::chrono::steady_clock::now();
                        said(late ? "the session's picture as it is at the frame's end, late" : "the session's picture as it is, a command come");
                    } else {
                        said("ended where it was, a command come");
                    }
                    f.active = false;
                    break;
                }
            }
            std::this_thread::sleep_for(std::chrono::milliseconds(4));
        }
        return any ? std::chrono::duration<double>(std::chrono::steady_clock::now() - from).count() : -1.0;
    }
    // XPU2_SESSION_SAY_PICTURE_HASH=1: the frame's end says both hashes.
    static bool sayHash() {
        static const bool on = [] {
            const char* v = std::getenv("XPU2_SESSION_SAY_PICTURE_HASH");
            return v && v[0] == '1';
        }();
        return on;
    }
    void sayHashes(const std::string& id) const {
        if (!sayHash()) return;
        std::printf("MoonRay XPU2: frame %s ends on the picture %016llx; the session's own last picture %016llx (%s)\n", id.c_str(),
                    (unsigned long long)lastHash, (unsigned long long)ownHash, lastHash == ownHash ? "the same" : "different");
        std::fflush(stdout);
    }

private:
    bool hazy = false;       // through: the plan's lens spreads light
    rhea::View asTheLens;    // the camera through that lens as it is
    rhea::LensGlow glow;
    std::vector<float> clean;  // the picture publishRows was last given
    void cleanRow(bool spread, unsigned width, unsigned y, float* to) const {
        const float* from = &clean[size_t(y) * width * 3];
        if (spread) glow.row(y, from, 3, to);
        else std::copy_n(from, size_t(width) * 3, to);
    }
    uint64_t lastHash = 0, ownHash = 0;  // sayHash: the last picture handed over, and the session's own last one
    // Order-free (summed over pixels): each pixel's bits and place mixed.
    static uint64_t pixelHash(size_t i, const float* px) {
        uint32_t b[3];
        std::memcpy(b, px, sizeof b);
        uint64_t h = (uint64_t(i) + 1) * 0x9E3779B97F4A7C15ull;
        for (uint32_t v : b) {
            h ^= v;
            h *= 0x100000001B3ull;
            h ^= h >> 29;
        }
        return h;
    }
    struct Fade {
        bool active = false, haveTarget = false;
        std::string key, generation;
        unsigned w = 0, h = 0;
        std::vector<float> from, target;
        std::chrono::steady_clock::time_point began;
        double seconds = 0;
        unsigned pictures = 0, ticks = 0;
    } f;
    // The picture that waits for room (publishSoon).
    struct Late {
        bool have = false;
        std::string key, generation;
        unsigned w = 0, h = 0;
        std::vector<float> rgb;
        std::vector<std::uint8_t> drawn;  // in its place: ready to draw (publishDrawn)
    } late;
    std::string lastKey;
    unsigned lastW = 0, lastH = 0;
    std::chrono::steady_clock::time_point lastAt;
    std::thread ticker, waiter;
    std::atomic<bool> stop{false};
    bool running = false, waiting = false;  // under the lock
    void waits(const std::string& generation, const std::string& key, unsigned width, unsigned height, std::mutex& lock) {
        late.generation = generation, late.key = key, late.w = width, late.h = height, late.have = true;
        if (waiting) return;
        if (waiter.joinable()) waiter.join();  // gone by itself (its last act, under the lock: waiting cleared)
        waiting = true;
        waiter = std::thread([this, &lock] { wait(lock); });
    }
    void wait(std::mutex& lock) {
        for (;;) {
            std::this_thread::sleep_for(std::chrono::milliseconds(2));
            std::lock_guard<std::mutex> hold(lock);
            if (!stop && late.have && !image.ready()) continue;
            if (!stop && late.have && !late.drawn.empty()) {
                late.have = false;
                if (image.publishBytes(late.generation, late.key, late.w, late.h, 4, [&](void* to) { std::memcpy(to, late.drawn.data(), late.drawn.size()); }))
                    lastKey = late.key, lastW = late.w, lastH = late.h, lastAt = std::chrono::steady_clock::now();
            } else if (!stop && late.have) {
                const std::vector<float> rgb = std::move(late.rgb);
                publish(late.generation, late.key, late.w, late.h, [&](size_t i, float* px) { std::copy_n(&rgb[i * 3], 3, px); });
            }
            waiting = false;
            return;
        }
    }
    void said(const char* how) const {
        std::printf("MoonRay XPU2: Rhea: faded in over %.3f s (%u pictures of the session's blended, %u again by the fade; %s)\n",
                    std::chrono::duration<double>(std::chrono::steady_clock::now() - f.began).count(), f.pictures, f.ticks, how);
        std::fflush(stdout);
    }
    double weight() const {
        const double t = std::clamp(std::chrono::duration<double>(std::chrono::steady_clock::now() - f.began).count() / f.seconds, 0.0, 1.0);
        return t * t * (3 - 2 * t);
    }
    bool blended(double s) {
        const float a = float(s);
        uint64_t h = 0;
        const bool ok = image.publish(f.generation, f.key, f.w, f.h, [&](size_t i, float* px) {
            for (int c = 0; c < 3; ++c) px[c] = f.from[i * 3 + c] + a * (f.target[i * 3 + c] - f.from[i * 3 + c]);
            if (sayHash()) h += pixelHash(i, px);
        });
        if (ok) lastHash = h;
        return ok;
    }
    // About 60 times a second while the fade lasts: the last picture again, blended as the time has come, where none
    // was published since; at the end the last picture as the session made it.
    void tick(std::mutex& lock) {
        for (;;) {
            std::this_thread::sleep_for(std::chrono::milliseconds(8));
            std::lock_guard<std::mutex> hold(lock);
            if (stop || !f.active) {
                running = false;
                return;
            }
            if (!f.haveTarget || !image.ready()) {
                if (!f.haveTarget && weight() >= 1.0) f.active = false;
                continue;
            }
            const double s = weight();
            if (s >= 1.0) {
                const bool ok = image.publish(f.generation, f.key, f.w, f.h, [&](size_t i, float* px) { std::copy_n(&f.target[i * 3], 3, px); });
                if (!ok) continue;
                lastHash = ownHash;
                lastAt = std::chrono::steady_clock::now();
                said("the last picture as it is");
                f.active = false;
                running = false;
                return;
            }
            if (std::chrono::steady_clock::now() - lastAt < std::chrono::milliseconds(16)) continue;
            if (blended(s)) ++f.ticks, lastAt = std::chrono::steady_clock::now();
        }
    }
};

// Open Image Denoise on the processor, for a machine none of whose graphics cards runs OptiX's denoiser: its RT filter
// at its fast quality, loaded from MoonRay's runtime beside XPU2's (libOpenImageDenoise-2.dll and its CPU device). The
// guides as the GPU's denoiser takes them (XPU2_SESSION_RT_GUIDES; clean: the albedo denoised on its own first).
class CpuDenoiser {
public:
    CpuDenoiser() {
        const char* guides = std::getenv("XPU2_SESSION_RT_GUIDES");
        const char* cleaned = std::getenv("MOONRAY_MODO_DENOISE_CLEAN_GUIDES");
        mode_ = guides ? std::string(guides) : cleaned && cleaned[0] == '0' ? "raw" : "clean";
    }
    ~CpuDenoiser() {
        if (device_ && releaseDevice_) releaseDevice_(device_);
        if (library_) FreeLibrary(library_);
    }
    CpuDenoiser(const CpuDenoiser&) = delete;
    bool run(const float* color, const float* albedo, const float* normal, float* out, U32 w, U32 h, std::string& error) {
        if (!load(error)) return false;
        const size_t n = size_t(w) * h * 3;
        const bool withAlbedo = mode_ == "raw" || mode_ == "clean", withNormal = mode_ != "none";
        std::vector<float> cleanAlbedo;
        if (withAlbedo && mode_ == "clean") {
            cleanAlbedo.resize(n);
            if (!filter(albedo, nullptr, nullptr, cleanAlbedo.data(), w, h, false, error)) return false;
        }
        const float* a = withAlbedo ? (cleanAlbedo.empty() ? albedo : cleanAlbedo.data()) : nullptr;
        return filter(color, a, withNormal ? normal : nullptr, out, w, h, true, error);
    }

private:
    bool filter(const float* color, const float* albedo, const float* normal, float* out, U32 w, U32 h, bool hdr, std::string& error) {
        OIDNFilter f = newFilter_(device_, "RT");
        auto image = [&](const char* name, const float* data) {
            setImage_(f, name, const_cast<float*>(data), OIDN_FORMAT_FLOAT3, w, h, 0, 3 * sizeof(float), size_t(w) * 3 * sizeof(float));
        };
        image("color", color);
        if (albedo) image("albedo", albedo);
        if (normal) image("normal", normal);
        image("output", out);
        setBool_(f, "hdr", hdr);
        if (albedo || normal) setBool_(f, "cleanAux", mode_ == "clean");
        setInt_(f, "quality", OIDN_QUALITY_FAST);
        commitFilter_(f);
        executeFilter_(f);
        releaseFilter_(f);
        const char* message = nullptr;
        if (deviceError_(device_, &message) != OIDN_ERROR_NONE) {
            error = std::string("Open Image Denoise: ") + (message ? message : "failed");
            return false;
        }
        return true;
    }
    bool load(std::string& error) {
        if (device_) return true;
        if (tried_) {
            error = loadError_;
            return false;
        }
        tried_ = true;
        wchar_t exe[MAX_PATH];
        const DWORD n = GetModuleFileNameW(nullptr, exe, MAX_PATH);
        const fs::path here = n && n < MAX_PATH ? fs::path(exe).parent_path() : fs::current_path();
        // Beside XPU2, in MoonRay's runtime beside XPU2's (an installed kit), or where XPU2_SESSION_OIDN_DIR says.
        std::vector<fs::path> places{here / "libOpenImageDenoise-2.dll", here.parent_path() / "runtime" / "libOpenImageDenoise-2.dll"};
        if (const char* dir = std::getenv("XPU2_SESSION_OIDN_DIR")) places.push_back(fs::path(dir) / "libOpenImageDenoise-2.dll");
        for (const fs::path& dll : places)
            if (!library_ && fs::exists(dll)) library_ = LoadLibraryExW(dll.wstring().c_str(), nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
        if (!library_) {
            error = loadError_ = "Open Image Denoise not found beside XPU2 or in MoonRay's runtime";
            return false;
        }
#define OIDN_LOAD(field, name) field = reinterpret_cast<decltype(field)>(GetProcAddress(library_, #name)); if (!field) { error = loadError_ = "Open Image Denoise lacks " #name; return false; }
        OIDN_LOAD(newDevice_, oidnNewDevice)
        OIDN_LOAD(commitDevice_, oidnCommitDevice)
        OIDN_LOAD(releaseDevice_, oidnReleaseDevice)
        OIDN_LOAD(deviceError_, oidnGetDeviceError)
        OIDN_LOAD(newFilter_, oidnNewFilter)
        OIDN_LOAD(setImage_, oidnSetSharedFilterImage)
        OIDN_LOAD(setBool_, oidnSetFilterBool)
        OIDN_LOAD(setInt_, oidnSetFilterInt)
        OIDN_LOAD(commitFilter_, oidnCommitFilter)
        OIDN_LOAD(executeFilter_, oidnExecuteFilter)
        OIDN_LOAD(releaseFilter_, oidnReleaseFilter)
#undef OIDN_LOAD
        device_ = newDevice_(OIDN_DEVICE_TYPE_CPU);
        if (!device_) {
            error = loadError_ = "Open Image Denoise has no processor device";
            return false;
        }
        commitDevice_(device_);
        const char* message = nullptr;
        if (deviceError_(device_, &message) != OIDN_ERROR_NONE) {
            error = loadError_ = std::string("Open Image Denoise: ") + (message ? message : "no device");
            releaseDevice_(device_);
            device_ = nullptr;
            return false;
        }
        return true;
    }
    std::string mode_, loadError_;
    bool tried_ = false;
    HMODULE library_ = nullptr;
    OIDNDevice device_ = nullptr;
    decltype(&oidnNewDevice) newDevice_ = nullptr;
    decltype(&oidnCommitDevice) commitDevice_ = nullptr;
    decltype(&oidnReleaseDevice) releaseDevice_ = nullptr;
    decltype(&oidnGetDeviceError) deviceError_ = nullptr;
    decltype(&oidnNewFilter) newFilter_ = nullptr;
    decltype(&oidnSetSharedFilterImage) setImage_ = nullptr;
    decltype(&oidnSetFilterBool) setBool_ = nullptr;
    decltype(&oidnSetFilterInt) setInt_ = nullptr;
    decltype(&oidnCommitFilter) commitFilter_ = nullptr;
    decltype(&oidnExecuteFilter) executeFilter_ = nullptr;
    decltype(&oidnReleaseFilter) releaseFilter_ = nullptr;
};

// Realtime's denoiser on whichever device can (multi_device.h): OptiX's on the first graphics card that runs it, the
// first card first and then the others, and Open Image Denoise on the processor where none does. A device that fails
// hands its pictures on to the next for the rest of the session, and the Terminal says where they went.
class DenoiseEngine {
public:
    DenoiseEngine(async::GpuLane* first, bool upscale) {
        if (first) {
            cards_.push_back(std::make_unique<async::GpuLane::Denoiser>(*first, upscale));
            names_.push_back(first->lane());
            for (const auto& f : first->followers()) {
                keep_.push_back(f);  // the card's lane outlives its denoiser, should the card be left out meanwhile
                cards_.push_back(std::make_unique<async::GpuLane::Denoiser>(*f, upscale));
                names_.push_back(f->lane());
            }
        }
    }
    // Whether the last picture came out twice its size each way (OptiX's upscaling model).
    bool upscaled() const { return upscaled_; }
    bool run(const float* color, const float* albedo, const float* normal, float* out, U32 w, U32 h, std::string& error) {
        while (at_ < cards_.size()) {
            std::string failed;
            // Simulation: XPU2_SIMULATE_DENOISE_FAIL=N, the first N cards' OptiX denoisers fail (multi_device.h).
            if (at_ < multi::simulated("XPU2_SIMULATE_DENOISE_FAIL")) failed = "failed (simulated, XPU2_SIMULATE_DENOISE_FAIL)";
            else if (cards_[at_]->run(color, albedo, normal, out, w, h, failed)) {
                upscaled_ = cards_[at_]->upscales();
                said("OptiX on lane " + std::to_string(names_[at_]));
                return true;
            }
            ++at_;
            std::printf("MoonRay XPU2: OptiX's denoiser on lane %d: %s; realtime pictures are denoised %s\n", names_[at_ - 1],
                        failed.c_str(), at_ < cards_.size() ? ("on lane " + std::to_string(names_[at_])).c_str()
                                                             : "by Open Image Denoise on the processor");
            std::fflush(stdout);
        }
        upscaled_ = false;
        const bool ok = cpu_.run(color, albedo, normal, out, w, h, error);
        if (ok) said("Open Image Denoise on the processor");
        else if (!cpuFailed_) {
            cpuFailed_ = true;
            std::printf("MoonRay XPU2: Open Image Denoise on the processor: %s; realtime pictures are not denoised\n", error.c_str());
            std::fflush(stdout);
        }
        return ok;
    }

private:
    // Once a device: the Terminal says which denoises realtime's pictures.
    void said(const std::string& where) {
        if (where == saidWhere_) return;
        saidWhere_ = where;
        std::printf("MoonRay XPU2: realtime pictures denoised by %s\n", where.c_str());
        std::fflush(stdout);
    }
    std::string saidWhere_;
    bool cpuFailed_ = false;
    std::vector<std::shared_ptr<async::GpuLane>> keep_;  // before cards_: let go after the denoisers on them
    std::vector<std::unique_ptr<async::GpuLane::Denoiser>> cards_;
    std::vector<int> names_;
    size_t at_ = 0;
    bool upscaled_ = false;
    CpuDenoiser cpu_;
};

// Realtime's pictures denoised in the session, where the kit's Denoised Beauty is chosen with RT on: OptiX's denoiser
// on the GPU (async::GpuLane::Denoiser), with the first hits' albedo and normal (the kit's denoiser guides), on a
// thread of its own so that the GPU is fed meanwhile. The newest picture wins: one asked for while another is being
// denoised takes the place of any waiting. (Open Image Denoise on the CPU took 0.24 s for a 640 by 360 picture at its
// fast quality on a six-core machine, and as long again for each guide it cleans: too slow for realtime.)
class RealtimeDenoiser {
public:
    // f(y) for each of a picture's rows, by several threads at once.
    template <class F>
    static void eachRow(U32 height, const F& f) {
        rhea::parallel(std::max(1u, std::thread::hardware_concurrency()), height, [&](size_t y) { f(U32(y)); });
    }
    struct Picture {
        std::string id;  // the frame it is of
        U32 width = 0, height = 0;
        std::vector<float> color, albedo, normal;  // three floats a pixel each, in the film's order
        // A picture some of whose pixels no sample has reached yet is denoised at half its size (each two by two
        // pixels one) and shown at its own: filled from their neighbours, those pixels read to the denoiser as
        // detail, and it left such a picture all but as it was (a mean change of 0.0001 against 0.03 once every
        // pixel had a sample).
        U32 shownWidth = 0, shownHeight = 0;  // its size shown, where it is denoised at half
        // Where most of those two by two pixels had no sample either (a coarse start's first picture has one in each four by four):
        // denoised at a quarter of its size, that half size made by OptiX's upscaling, and shown enlarged once more.
        U32 halfWidth = 0, halfHeight = 0;
        // The view it is published as: the denoised beauty chosen, or the beauty itself while the view or the scene moves
        // (Lower Resolution While Moving: a picture from a quarter of its pixels, denoised and upscaled by OptiX).
        std::string view = "denoised_beauty";
    };
    using Publish = std::function<void(const Picture&, const std::vector<float>&)>;
    // The half-size pictures denoised by OptiX's upscaling model, made at their own size (Denoiser upscale).
    // lane: the first graphics card's (null: none); the pictures go to whichever device can (DenoiseEngine).
    RealtimeDenoiser(async::GpuLane* lane, Publish publish) : engine_(lane, false), half_(lane, true), quarter_(lane, true), publish_(std::move(publish)) {
        thread_ = std::thread([this] { loop(); });
    }
    ~RealtimeDenoiser() {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            quit_ = true;
        }
        wake_.notify_all();
        thread_.join();
    }
    void submit(Picture&& picture) {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            waiting_ = std::move(picture);
            hasWaiting_ = true;
        }
        wake_.notify_all();
    }
    // The picture waiting let go (its frame is over); the one in hand finishes, and goes out only if its frame is
    // still the one rendering.
    void drop() {
        std::lock_guard<std::mutex> lock(mutex_);
        hasWaiting_ = false;
    }
    // Whether every picture asked for is out.
    bool idle() {
        std::lock_guard<std::mutex> lock(mutex_);
        return !busy_ && !hasWaiting_;
    }
    // The picture waiting let go, and the one in hand finished.
    void flush() {
        std::unique_lock<std::mutex> lock(mutex_);
        hasWaiting_ = false;
        idle_.wait(lock, [&] { return !busy_; });
    }
    // A picture denoised on the caller's thread (a frame's last, after flush).
    bool denoise(const Picture& picture, std::vector<float>& out) {
        std::lock_guard<std::mutex> lock(deviceMutex_);
        return run(picture, out);
    }
    // Why it makes no more pictures, or nothing. Asked at every picture: behind the one in hand (0.05 to 0.2 s, and 4 s the
    // session's first, OptiX's denoiser being made) only once there is something to say.
    std::string error() {
        if (!failed_.load(std::memory_order_acquire)) return {};
        std::lock_guard<std::mutex> lock(deviceMutex_);
        return error_;
    }
    // The last picture's time, and the pictures denoised since asked.
    double milliseconds() const { return ms_.load(); }
    unsigned taken() { return count_.exchange(0); }

private:
    void loop() {
        for (;;) {
            Picture picture;
            {
                std::unique_lock<std::mutex> lock(mutex_);
                wake_.wait(lock, [&] { return quit_ || hasWaiting_; });
                if (quit_) return;
                picture = std::move(waiting_);
                hasWaiting_ = false;
                busy_ = true;
            }
            std::vector<float> out;
            bool ok;
            {
                std::lock_guard<std::mutex> lock(deviceMutex_);
                ok = run(picture, out);
            }
            if (ok) publish_(picture, out);
            {
                std::lock_guard<std::mutex> lock(mutex_);
                busy_ = false;
            }
            idle_.notify_all();
        }
    }
    bool run(const Picture& p, std::vector<float>& out) {
        if (!error_.empty()) return false;
        const size_t n = size_t(p.width) * p.height * 3;
        if (!n || p.color.size() != n || p.albedo.size() != n || p.normal.size() != n) return false;
        const auto began = Clock::now();
        out.resize(n);
        // A diagnostic (XPU2_SESSION_RT_SHOW=color, albedo or normal): the denoiser's input shown in its place.
        if (const char* show = std::getenv("XPU2_SESSION_RT_SHOW")) {
            const std::string which(show);
            out = which == "albedo" ? p.albedo : which == "normal" ? p.normal : p.color;
            if (which == "normal")
                for (float& v : out) v = 0.5f * v + 0.5f;
            enlarge(out, p, false);
            ++count_;
            return true;
        }
        auto& engine = p.halfWidth ? quarter_ : p.shownWidth ? half_ : engine_;  // one for each size: set up anew, one takes 0.5 s
        // Upscaled by the denoiser itself: twice its size each way, cut to the size it was halved from (an odd side's pixel over),
        // where the device that took it has OptiX's upscaling model.
        if (p.shownWidth) out.resize(size_t(p.width) * p.height * 12);
        if (!engine.run(p.color.data(), p.albedo.data(), p.normal.data(), out.data(), p.width, p.height, error_)) {
            failed_.store(!error_.empty(), std::memory_order_release);
            return false;
        }
        // (Until 2026-12-27 every such picture but a session's first was enlarged once more than that: the view's upper part, its
        // left and right halves row by row in turn.)
        const bool twice = p.shownWidth && engine.upscaled();
        if (p.shownWidth && !twice) out.resize(n);
        enlarge(out, p, twice);
        if (p.shownWidth && !said_) {
            // Once a session: how realtime's pictures from a quarter of their pixels are made full size.
            said_ = true;
            std::printf("MoonRay XPU2: realtime pictures while moving: %ux%u denoised %s to %ux%u\n", p.width, p.height,
                        twice ? "and upscaled by OptiX" : "and enlarged", p.shownWidth, p.shownHeight);
            std::fflush(stdout);
        }
        ms_.store(std::chrono::duration<double, std::milli>(Clock::now() - began).count());
        ++count_;
        return true;
    }
    // A picture as denoised, or made twice its size by the denoiser (twice), brought to the size it is shown at.
    static void enlarge(std::vector<float>& v, const Picture& p, bool twice) {
        if (!p.shownWidth) return;
        const U32 w = p.halfWidth ? p.halfWidth : p.shownWidth, h = p.halfWidth ? p.halfHeight : p.shownHeight;
        v = twice ? cut(v, 2 * p.width, w, h) : upscale(v, p.width, p.height, w, h);
        if (p.halfWidth) v = upscale(v, w, h, p.shownWidth, p.shownHeight);
    }
    // A picture's top left width x height (it is wide pixels a row).
    static std::vector<float> cut(const std::vector<float>& in, U32 wide, U32 width, U32 height) {
        std::vector<float> out(size_t(width) * height * 3);
        eachRow(height, [&](U32 y) {
            std::copy(in.begin() + (size_t(y) * wide) * 3, in.begin() + (size_t(y) * wide + width) * 3, out.begin() + size_t(y) * width * 3);
        });
        return out;
    }
    // A half-size picture back at its own size, bilinearly.
    static std::vector<float> upscale(const std::vector<float>& half, U32 w, U32 h, U32 width, U32 height) {
        std::vector<float> out(size_t(width) * height * 3);
        eachRow(height, [&](U32 y) {
            const float fy = std::clamp((y + 0.5f) * 0.5f - 0.5f, 0.0f, float(h - 1));
            const U32 y0 = U32(fy), y1 = std::min(y0 + 1, h - 1);
            const float ty = fy - float(y0);
            for (U32 x = 0; x < width; ++x) {
                const float fx = std::clamp((x + 0.5f) * 0.5f - 0.5f, 0.0f, float(w - 1));
                const U32 x0 = U32(fx), x1 = std::min(x0 + 1, w - 1);
                const float tx = fx - float(x0);
                for (int c = 0; c < 3; ++c) {
                    auto at = [&](U32 xx, U32 yy) { return half[(size_t(yy) * w + xx) * 3 + c]; };
                    const float top = at(x0, y0) + (at(x1, y0) - at(x0, y0)) * tx;
                    const float bottom = at(x0, y1) + (at(x1, y1) - at(x0, y1)) * tx;
                    out[(size_t(y) * width + x) * 3 + c] = top + (bottom - top) * ty;
                }
            }
        });
        return out;
    }

    DenoiseEngine engine_, half_, quarter_;
    bool said_ = false;
    Publish publish_;
    std::thread thread_;
    std::mutex mutex_, deviceMutex_;
    std::condition_variable wake_, idle_;
    Picture waiting_;
    bool hasWaiting_ = false, busy_ = false, quit_ = false;
    std::string error_;
    std::atomic<bool> failed_{false};  // error_ says why
    std::atomic<double> ms_{0.0};
    std::atomic<unsigned> count_{0};
};

int session(const Args& args, const fs::path& directory) {
    // The host may end without telling the renderer to: the renderer then ends itself.
    if (const char* host = std::getenv("MOONRAY_MODO_HOST")) {
        if (HANDLE process = OpenProcess(SYNCHRONIZE, FALSE, DWORD(std::strtoul(host, nullptr, 10)))) {
            std::thread([process] {
                WaitForSingleObject(process, INFINITE);
                TerminateProcess(GetCurrentProcess(), 0);
            }).detach();
        }
    }
    const fs::path folder = executableFolder();
    const fs::path mailbox = directory / "command.txt";
    ModoSceneCommand command(std::getenv("MOONRAY_MODO_COMMAND"));
    auto waiting = [&] { return command.enabled() ? command.ready() : fs::exists(mailbox); };
    // A moment's wait, over as soon as a command comes.
    auto pause = [&](unsigned milliseconds) {
        if (command.enabled()) command.wait(milliseconds);
        else std::this_thread::sleep_for(std::chrono::milliseconds(milliseconds));
    };
    // The kit reads an edit in Modo (from when Modo tells of it until the scene is sent): XPU2's workers wait (Watch::hold).
    // The picture is about to be out of date, and beside them Modo's thread read the user's Hyundai in 0.50 s in place of
    // 0.28 (2026-12-23). XPU2_SESSION_HOLD=0: never.
    const bool holds = envOn("XPU2_SESSION_HOLD", true);
    // The card woken as the mouse goes down in Modo, for the drag that may come. XPU2_SESSION_WAKE=0: never.
    const bool wakes = envOn("XPU2_SESSION_WAKE", true);
    // And kept awake from one of its steps to the next, the processor's cores with it. A step has the card busy a third of the time or
    // less, and them as well, too little for a driver and for Windows: half a second into a drag an RTX 3090's clock went down by a third,
    // up again and down, and what took twelve threads 1.9 ms took them 5; the quicker the steps had become, the more of them were slow.
    // Memory cleared between them (GpuLane::stir) is work to the card, a fifth of a millisecond's turn to each core. For so many seconds
    // after a step (0: never), with so many milliseconds' rest after each round, and turns so long in microseconds (0: none).
    const double stirsFor = std::getenv("XPU2_SESSION_STIR") ? std::atof(std::getenv("XPU2_SESSION_STIR")) : 1.5;
    const unsigned stirRest = std::getenv("XPU2_SESSION_STIR_REST") ? unsigned(std::max(0, std::atoi(std::getenv("XPU2_SESSION_STIR_REST")))) : 0u;
    const unsigned stirCores = std::getenv("XPU2_SESSION_STIR_CORES") ? unsigned(std::max(0, std::atoi(std::getenv("XPU2_SESSION_STIR_CORES")))) : 200u;
    auto turnCores = [&] {
        const unsigned cores = std::max(1u, std::thread::hardware_concurrency());
        if (stirCores)
            rhea::parallel(cores, cores, [&](size_t) {
                const auto until = std::chrono::steady_clock::now() + std::chrono::microseconds(stirCores);
                while (std::chrono::steady_clock::now() < until) {}
            });
    };
    auto event = [](const char* kind, const std::string& id) { modoProtocolLine(std::string("@@MODO_SESSION ") + kind + " " + id); };
    std::string id = std::getenv("MOONRAY_MODO_GENERATION") ? std::getenv("MOONRAY_MODO_GENERATION") : "0";
    const bool useShared = std::getenv("MOONRAY_MODO_SHARED") != nullptr;
    // The investigation switches: CPU only or GPU only (0 or 1, else both), the adaptive pass chain on the GPU
    // (the fastest, its tiles unknown to the host) and the progressive pictures' interval.
    int mode = std::getenv("XPU2_SESSION_MODE") ? std::atoi(std::getenv("XPU2_SESSION_MODE")) : 2;
    // Cards, but none XPU2's programs run on (gpu::supported): both becomes the processor alone; the cards alone cannot be.
    if (mode != 0 && gpu::cardCount() > 0 && !gpu::anySupported()) {
        if (mode == 1) {
            fallback("XPU2 cannot use " + olderCards() + ": it needs an RTX 20 series card or newer. Choose the processor in "
                     "System > Preferences > MoonRay > XPU2 > Device Management");
            return 0;
        }
        std::printf("MoonRay XPU2: %s is older than XPU2's GPU programs run on; the processor renders\n", olderCards().c_str());
        mode = 0;
    }
    const bool deviceChain = envOn("XPU2_SESSION_CHAIN", false);
    // Partial shading (texture misses finished a level up, rendered again in full later; off: they wait for the tile).
    const bool partial = envOn("XPU2_SESSION_PARTIAL", true);
    // Adaptive frames: cellular generations (the default), or MoonRay's error trees (XPU2_SESSION_ADAPTIVE=trees).
    const bool cellular = !(std::getenv("XPU2_SESSION_ADAPTIVE") && std::string(std::getenv("XPU2_SESSION_ADAPTIVE")) == "trees");
    // Frames by sampling generations with a GPU: the CPU lane's workers take chunks too (off: the GPU takes them all).
    const bool generationsCpu = envOn("XPU2_SESSION_ADAPTIVE_CPU", true);
    const double previewSeconds = std::getenv("XPU2_SESSION_PREVIEW_MS") ? std::atof(std::getenv("XPU2_SESSION_PREVIEW_MS")) / 1000.0 : 0.1;
    std::cout << "MoonRay XPU2 preview session: " << (mode == 0 ? "CPU only" : mode == 1 ? "GPU only" : "CPU and GPU")
              << ", adaptive passes " << (deviceChain ? "on the GPU" : "on the host") << std::endl;
    // What a kit may send that an earlier XPU2 could not read: an edit's long lists beside its text (Scene::apply).
    // (cuts: a drag's steps may move Render Booleans' cuts, Scene::cutEdit. objects: what is new in a scene and what is gone, scene_objects.h.)
    if (!standalone().on) std::cout << "@@MODO_XPU2 TAKES lists cuts objects poses region" << std::endl;

    Scene scene;
    scene.tellsPoses = !standalone().on;
    // A render on its own (moonray_xpu2 render) has no one to show a coarse first pass to.
    scene.coarseFirst = envOn("XPU2_SESSION_COARSE_FIRST", true) && !standalone().on;
    scene.dso = folder;
    scene.staging = directory / "xpu2";
    std::error_code ignored;
    fs::remove_all(scene.staging, ignored);
    fs::create_directories(scene.staging);
    cpu::sequenceDirectory() = folder;
    std::unique_ptr<async::GpuLane> gpu;
    std::unique_ptr<async::Renderer> renderer;
    double deviceRatio = 0;  // the lanes' measured rate ratio, from one scene's renderer to the next
    cpu::PlanView gpuPlan;
    bool gpuButLook = false;  // the card's scene is the one being drawn but for materials edited, and the camera moved, since
    bool gpuUsable = true;  // the GPU lane renders the scene (cpuOnly empty)
    // Realtime's denoised pictures (RealtimeDenoiser), made once one is asked for. The shared picture is the session's
    // and the denoiser's both, one at a time; the denoiser's goes out only while its frame is the one rendering. (The
    // lock before the picture: its fade's ticker holds it till the picture is gone.)
    std::mutex sharedMutex;
    FadingShared shared;
    // The film the kit looks at (film.txt in the session's folder: modo_film_image.h's line; none: the pictures as they are).
    if (useShared) shared.image.watch(directory / "film.txt");
    Outlines outlines(envOn("MOONRAY_MODO_BUCKETS", false));
    Checkpoints checkpoints;  // Safe Denoising's saves
    std::string liveId;
    const bool realtimeDenoise = envOn("XPU2_SESSION_RT_DENOISE", true);
    // Rhea's completion fade in Denoised Beauty (rhea/DESIGN.md 29): the last denoised picture published, where a fade
    // starts; the fade cross-fades it into the next, denoised once. (Before the denoiser: its callback writes it.)
    struct DenoisedPicture {
        std::vector<float> rgb;
        U32 w = 0, h = 0;
        std::string id;
        bool ready = false;
    };
    std::mutex denoisedMutex;
    DenoisedPicture lastDenoised;
    std::atomic<unsigned> denoisedOut{0};  // realtime's denoised pictures on screen so far
    std::unique_ptr<RealtimeDenoiser> denoiser;
    std::string denoiserError;
    // XPU2 RT (Rhea) (rhea/rhea_realtime.h, rhea/DESIGN.md 21): realtime by persistent probes where the scene lets it
    // (XPU2_SESSION_RT_ENGINE=rhea, the kit's default), XPU2's own realtime frame elsewhere. Its probes live from frame to
    // frame: a moved camera keeps them (their light fades), any other edit forgets them. Where they do not hold, a pixel
    // is XPU2's samples alone, and at rest XPU2's samples pile up until phase 1 weighs nothing: no restart either way.
    const char* rtEngine = std::getenv("XPU2_SESSION_RT_ENGINE");
    const bool rheaWanted = rtEngine && std::string(rtEngine) == "rhea";
    rhea::Realtime rheaView;
    // Rhea's radiance cache (rhea/rhea_cache.h): what the store learned of a scene kept for realtime turned on again on it,
    // in memory or on disk (XPU2_SESSION_RHEA_CACHE), flushed by the kit (flush.stamp).
    rhea::StoreCache rheaCache;
    // The live store's scene's key while a thread makes it (behind the first picture), and its taking: before the scene it
    // reads is edited, and before anything asks for the key.
    std::future<std::string> rheaKeyJob;
    auto rheaKeyed = [&] {
        if (!rheaKeyJob.valid()) return;
        try {
            rheaCache.liveKey = rheaKeyJob.get();
        } catch (const std::exception&) {
            rheaCache.liveKey.clear();  // the store is not set aside, no more
        }
    };
    // How its cells are made, known before the first scene: a kept store is taken back (StoreCache::restore) before a
    // realtime frame has read its options, and one made another way is not read (ObjectStore::shapeFlags: a cache on disk
    // was never taken back by a session's first scene).
    // Rhea's look (rhea/DESIGN.md 50, 52 and 54): "live", the light alone in its cells and the materials drawn for each view,
    // Preferences' default style since 2026-12-23 (the user: "make the new look the default"), where the card shades it.
    // Elsewhere the hybrid look is drawn in its place: on the user's Cobra the processor took 0.49 s for a step of a drag that
    // takes it 0.07 in that one. Why it is not this scene's look ("": it is).
    // XPU2_SESSION_RHEA_LIGHT, whatever the style: 1 on the processor too, 0 never.
    bool rheaLive = true;  // the style draft.txt tells is "live" (rheaReadDraft); with none told, too
    auto rheaLightNot = [&]() -> std::string {
        if (std::getenv("XPU2_SESSION_RHEA_LIGHT")) return envOn("XPU2_SESSION_RHEA_LIGHT", true) ? "" : "switched off";
        if (!rheaLive) return "another Rhea style is chosen";
        if (mode == 0) return "the processor alone renders";
        if (!envOn("XPU2_SESSION_RHEA_GPU_HITS", true) || !envOn("XPU2_SESSION_RHEA_GPU_STORE", true) || !envOn("XPU2_SESSION_RHEA_LIGHT_CARD", true))
            return "the card's part in it is switched off";
        if (!gpu && gpu::cardCount() == 0) return "no graphics card";
        if (gpu && gpu->rheaLightNever()) return "its program for the card could not be made";
        if (!scene.plan) return "";
        if (scene.plan->cpuOnlyMeshes != 0) return "meshes the card has no room for";
        if (sceneHasCpuAloneObjects) return "something in the scene that the processor alone renders";
        return async::GpuLane::cpuOnly(scene.plan);
    };
    std::string rheaLookSaid = "-";
    // At every command, before anything is drawn for it. All it asks is the scene's, so that it changes with an edit, with the
    // style, or where the card's program turned out not to be had, never from one step of a drag to the next. The cells made
    // for the other look are set aside under their scene's key first (rhea/rhea_cache.h).
    // Rhea is cold: no whole frame of XPU2's has taught the store since it was last emptied (a scene opened, a light changed).
    // The kit says "Warming light cache" then (the user, 2026-12-25: "when Rhea is cold, the status indicator should say" so),
    // not how much of the view is known: the light alone's first picture, traced with the store empty, counts as known by what
    // its rays met, and said 90% of the user's Cobra with not one cell learned. The scenes whose stores were taught whole, by
    // their keys: one taken back (rheaCache) is warm if it was when it was put by.
    bool rheaCold = true;
    std::set<std::string> rheaTaught;
    // (What it was set aside as; stands: wanted with no key either, for its light to stand while lamps change.)
    auto rheaPutBy = [&](bool stands = false) {
        if (rheaCold) rheaTaught.erase(rheaCache.liveKey);
        else rheaTaught.insert(rheaCache.liveKey);
        const auto held = rheaCache.park(rheaView.store, stands);
        rheaCold = true;
        return held;
    };
    auto rheaSetLook = [&] {
        const std::string why = rheaLightNot();
        if (rheaView.op.light != why.empty()) rheaPutBy(), rheaView.look(why.empty());
        if (!scene.plan || !scene.plan->realtime || why == rheaLookSaid) return;
        rheaLookSaid = why;
        if (why.empty()) std::printf("MoonRay XPU2: Rhea: its look: live materials (the light alone kept, each material drawn for the view)\n");
        else std::printf("MoonRay XPU2: Rhea: its look: the style chosen, not live materials: %s\n", why.c_str());
        std::fflush(stdout);
    };
    rheaView.op.storeObjects = envOn("XPU2_SESSION_RHEA_STORE_OBJECTS", true), rheaView.op.storeAlbedo = envOn("XPU2_SESSION_RHEA_STORE_ALBEDO", false);
    if (const char* v = std::getenv("XPU2_SESSION_RHEA_STORE_SCALE")) rheaView.op.storeScale = std::max(0.5, std::atof(v));
    if (const char* v = std::getenv("XPU2_SESSION_RHEA_GRAZING")) rheaView.op.storeGrazing = std::max(1.0, std::atof(v));
    bool rheaCacheSaid = false;
    std::string rheaRefused = "-";  // why the last realtime scene was XPU2's ("": Rhea's), said when it changes
    // A drag (rheaFrames): when the last camera move came.
    std::chrono::steady_clock::time_point rheaLastMove{};
    bool rheaMoveSeen = false;
    // The last frame stopped before XPU2's picture had faded in whole: its warp, or the fade part way, still on screen.
    bool rheaUnfinished = false;
    // The region of the picture that realtime refines alone, the rest as it is (the kit's region.txt: left, top, right, bottom, 0 to 1 from the picture's
    // upper left corner; none: all of it), read as a frame at rest begins. partTold: the command at hand is of it alone, and the frame goes on from
    // what there is.
    struct { bool on = false; double at[4] = {0, 0, 1, 1}; } part;
    bool partTold = false;
    // What of the picture on the screen XPU2 is not done with: its 8-pixel tiles, a bit a pixel, as RenderOptions::only has them. Not known: all of it.
    // rest: nor was it with the picture as a whole, as something in it was pulled; after those tiles it goes on with that from the samples it has.
    struct {
        bool known = false, rest = false;
        std::vector<std::uint64_t> tiles;
        bool any() const { return std::any_of(tiles.begin(), tiles.end(), [](std::uint64_t t) { return t != 0; }); }
    } unfinished;
    // XPU2's film of the frame that a pull has stopped, the processor's, and of which plan that frame was (the card's lies where it lay): for it to go on
    // from once what was pulled is at rest, but for where the picture is another for it.
    struct {
        async::Renderer::Left left;
        cpu::PlanView plan;
    } filmLeft;
    // Let go of on a thread of its own: it is some 0.3 GB at 1920 x 1080, which Windows takes 23 to 63 ms to take back, and a camera's first step waited for that.
    const auto filmGone = [&] {
        if (filmLeft.left.film) std::thread([film = std::move(filmLeft.left.film)]() mutable { film.reset(); }).detach();
        filmLeft = {};
    };
    bool restAlone = false;  // the frame under way is the second of a command's: the picture as a whole, where the first was of what had changed
    // Something pulled, or bent, while the camera stays where it is (rhea/DESIGN.md 73; the user, 2026-12-31: "instead of a radial update from center, it
    // should update only those regions that are actually dirty"). The picture that was on the screen stays there, and so does the light the store has
    // learned. Rhea draws the view once as it was (begins), then at each step, and what differs between the two is laid on that picture; let go,
    // XPU2 refines it where something does (unfinished). number: that picture's, for the card to know it by. rigid: what moved, by its number plus
    // one. refused: not in this drag. XPU2_SESSION_RHEA_STAYS=0: the whole picture is Rhea's at each step, and XPU2's to refine, as before.
    // (lamps: it is lamps that are pulled, and was the scene they were in as it began: DESIGN.md 74.)
    // ahead: the scene that this view was drawn of already, before anything is pulled (stillAhead, DESIGN.md 75). standing, under: what it left for the steps to be
    // held against, put by meanwhile, for other pictures of Rhea's may be drawn. light: which copy of the light the card had then (rheaCardLight). screen: which
    // picture on the screen lies under it on the card (Realtime::screens; 0: none yet). cuts: the last thing pulled was a Render Boolean, or what one cuts.
    struct {
        bool on = false, begins = false, refused = false, lamps = false;
        std::uint64_t number = 0;
        std::vector<std::uint8_t> rigid;
        double seconds = 0;
        std::shared_ptr<const cpu::Plan> was, ahead;
        rhea::ObjectWarp::Standing standing;
        step::Given::Under under;
        std::uint64_t light = 0, screen = 0;
        bool cuts = false;
    } still;
    // XPU2_SESSION_RHEA_VIEW_AHEAD=0: that view is drawn with the first step of each pull, as before.
    const bool rheaViewAhead = envOn("XPU2_SESSION_RHEA_VIEW_AHEAD", true);
    // XPU2_SESSION_RHEA_VIEW_EARLY=0: not before the mouse goes down.
    const bool rheaViewEarly = rheaViewAhead && envOn("XPU2_SESSION_RHEA_VIEW_EARLY", true);
    // The mouse gone down where something may be pulled, and not to turn the view: the kit tells of that beside the press itself (session_channel.Channel.press).
    // Of a Render Boolean, or of what one cuts, it tells apart from anything else: what is to be ready for those is another view (cutsAhead).
    const auto toldBy = [](const char* of) {
        const char* name = std::getenv("MOONRAY_MODO_COMMAND");
        return name ? OpenEventA(SYNCHRONIZE, FALSE, (std::string(name) + of).c_str()) : nullptr;
    };
    const HANDLE pullEvent = toldBy("_pull"), cutEvent = toldBy("_cut");
    enum Pulled : int { NothingPulled, ThingsPulled, CutsPulled };
    const auto pullComes = [&]() -> int {
        const auto there = [](HANDLE event) { return event && WaitForSingleObject(event, 0) == WAIT_OBJECT_0; };
        return !rheaViewAhead ? NothingPulled : there(cutEvent) ? CutsPulled : there(pullEvent) ? ThingsPulled : NothingPulled;
    };
    // Told of in the middle of a frame, which stops for it (pullHeard), where that one does (pullStops).
    std::atomic<int> pullAsked{NothingPulled};
    std::atomic<bool> pullStops{false};
    double frameTeaches = 0;  // what the last frame of a whole view taught the store, from its beginning to its end (viewKnown)
    const std::thread::id sessionThread = std::this_thread::get_id();
    // XPU2_SESSION_RHEA_STAYS_LAMPS=0: a lamp pulled draws all of the view anew at each step, as before.
    const bool rheaStaysLamps = envOn("XPU2_SESSION_RHEA_STAYS_LAMPS", true);
    const bool rheaStays = envOn("XPU2_SESSION_RHEA_STAYS", true);
    // And what one command moves, a value typed in or an Undo: a pull of one step, let go of at once. Every light the store had learned was let go of for it.
    // XPU2_SESSION_RHEA_STAYS_AT_ONCE=0: so, as any other edit has it.
    const bool rheaStaysAtOnce = envOn("XPU2_SESSION_RHEA_STAYS_AT_ONCE", true);
    // And of that view only the points are shaded again that what moved can have to do with. XPU2_SESSION_RHEA_TRAILS=0: all of them, as before.
    const bool rheaTrails = envOn("XPU2_SESSION_RHEA_TRAILS", true);
    // And so through a lens with depth of field; off, such a view is drawn whole.
    const bool rheaStaysBlurred = envOn("XPU2_SESSION_RHEA_STAYS_BLURRED", true);
    // The mouse held still in such a drag for so long: XPU2 refines what has changed so far, and the next step begins it anew. Longer than a hand that
    // looks at what it does: the picture is good as it is meanwhile. XPU2_SESSION_RHEA_STILL_WAIT (1.5 s).
    const double rheaStillWait = [] {
        const char* v = std::getenv("XPU2_SESSION_RHEA_STILL_WAIT");
        return v ? std::max(0.0, std::atof(v)) : 1.5;
    }();
    const auto readPart = [&] {
        std::ifstream f(directory / "region.txt");
        double r[4] = {0, 0, 1, 1};
        part.on = bool(f >> r[0] >> r[1] >> r[2] >> r[3]) && r[2] > r[0] && r[3] > r[1] && !(r[0] <= 0 && r[1] <= 0 && r[2] >= 1 && r[3] >= 1);
        for (int k = 0; k < 4; ++k) part.at[k] = part.on ? std::clamp(r[k], 0.0, 1.0) : double(k > 1);
    };
    // Its pixels, a bit each (RenderOptions::only), and the samples a frame of them may take: as many a pixel as the plan lets one have at the most, or down
    // to a quarter of its noise target. With no region what is not done of the picture, as many as it is asked for: nothing more of one that is.
    const auto askParts = [&](async::RenderOptions& o) {
        const cpu::Plan& p = *scene.plan;
        const U32 tx = (p.width + 7) / 8, ty = (p.height + 7) / 8;
        const double each = p.sampleBudget ? double(p.sampleBudget) / (double(p.width) * p.height) : double(p.spp);
        o.only.clear(), o.samplesMost = each * p.width * p.height, o.withThoseBefore = false, o.finer = part.on ? 4.0f : 1.0f;
        if (!part.on) {
            if (!unfinished.known) return;
            if (unfinished.rest && !unfinished.any()) {
                o.withThoseBefore = true;
                return;
            }
            o.only = unfinished.tiles;
            o.only.resize(size_t(tx) * ty, 0);
            size_t left = 0;
            for (std::uint64_t tile : o.only)
                for (; tile; tile &= tile - 1) ++left;
            // (Half as many again as the picture has on average: what was changed in it is seldom its quietest part. Less where that is most of it.)
            o.samplesMost = std::max(1.0, (1.5 - 0.5 * double(left) / (double(p.width) * p.height)) * each * double(left));
            return;
        }
        // (The film's rows count up from the picture's foot.)
        const int x0 = int(std::floor(part.at[0] * p.width)), x1 = int(std::ceil(part.at[2] * p.width));
        const int y0 = int(std::floor((1 - part.at[3]) * p.height)), y1 = int(std::ceil((1 - part.at[1]) * p.height));
        o.only.assign(size_t(tx) * ty, 0);
        for (int y = y0; y < std::min<int>(y1, int(p.height)); ++y)
            for (int x = x0; x < std::min<int>(x1, int(p.width)); ++x) o.only[size_t(y / 8) * tx + size_t(x / 8)] |= std::uint64_t(1) << ((y % 8) * 8 + x % 8);
        o.samplesMost = std::max(each, double(p.maxSamples)) * std::max(1, x1 - x0) * std::max(1, y1 - y0);
    };
    // Whether the last phase one picture (the drag's, streamed) was drawn to its end, and how many of its pictures were shown.
    bool rheaPhaseOneDone = true;
    unsigned rheaStagesShown = 0;
    // Rhea's phase one shown ahead of the GPU this frame (rheaEarlyPhaseOne): rheaFrames does not make it again.
    bool rheaEarlyDone = false;
    // Phase one's picture faded in over the one on screen (FadingShared, rhea/DESIGN.md 33; the user, 2026-11-26: "have
    // the light cache in rhea fade in as well"): this command's phase one replaces another picture rather than following
    // the camera (the store taken back from the radiance cache, realtime turned on, an edit or its undo), not a camera
    // move nor a drag's step. XPU2_SESSION_RHEA_CACHE_FADE: its seconds (0.4; 0: shown at once, as before).
    bool rheaFadeIn = false;
    const double rheaCacheFade = [] {
        const char* v = std::getenv("XPU2_SESSION_RHEA_CACHE_FADE");
        return v ? std::clamp(std::atof(v), 0.0, 10.0) : 0.4;
    }();
    // A drag's first picture faded in over the one on screen too (the user, 2026-11-28: "the first pixel image should fade
    // in quickly when the user starts dragging"), quicker: XPU2_SESSION_RHEA_DRAG_FADE_IN seconds (0: at once, the default; the user tried 0.15 and 0.3 and found the fade "too intrusive"). The
    // drag's next steps go on with that fade rather than end it.
    const double rheaDragFadeIn = [] {
        const char* v = std::getenv("XPU2_SESSION_RHEA_DRAG_FADE_IN");
        return v ? std::clamp(std::atof(v), 0.0, 10.0) : 0.0;
    }();
    // A material's edit: shown at once (0, the default). With the cache's fade its new look stood on screen 0.9 s after the
    // edit, not 0.4 (the user, 2026-12-26: "fix the delay ... also material updates/changes").
    const double rheaEditFade = [] {
        const char* v = std::getenv("XPU2_SESSION_RHEA_EDIT_FADE");
        return v ? std::clamp(std::atof(v), 0.0, 10.0) : 0.0;
    }();
    double rheaFadeSeconds = rheaCacheFade;  // the fade rheaFadeIn begins: the cache's, or a drag's first step's
    bool rheaWasDragging = false;            // the last command was a drag's step
    std::vector<std::uint8_t> rheaPulled;    // the objects whose materials' values are pulled (materialsGone, step upon step)
    bool rheaCutsPulled = false;             // the last step of a drag moved Render Booleans' cuts (Scene::cutEdit)
    bool rheaPassing = false;                // the store is a pulled light's or object's step's: no key is made for it
    // The GPU's launches out (a stopped frame's, abandoned: RenderOptions::abandonOnCancel) finished, every card's.
    auto drainGpu = [&] {
        if (!gpu) return;
        async::Completion c;
        while (gpu->inFlight())
            if (!gpu->poll(c)) std::this_thread::yield();
        for (const auto& f : gpu->followers()) {
            f->use();
            while (f->inFlight())
                if (!f->poll(c)) std::this_thread::yield();
        }
        if (!gpu->followers().empty()) gpu->use();
    };
    // A drag's step shades every second of the pixels it traces each, the others from those beside them (DESIGN.md 51,
    // ObjectWarp::Options::stepHalf); XPU2_SESSION_RHEA_STEP_HALF=0: each of them, as at rest.
    const bool rheaStepHalf = envOn("XPU2_SESSION_RHEA_STEP_HALF", true);
    // The command now applied is a step of a drag the kit follows (its fifth line "drag": XPU2 RT, the mouse still held). Rhea
    // shows its phase one alone for it and XPU2 waits for the release (the user, 2026-11-22: "if we remove phase 2, and have
    // Rhea phase 1 use both gpu/cpu, i think that's where we need to go": no XPU2 during drags, XPU2 after the release).
    bool rheaDragStep = false;
    // When the command under way was taken up: how long a drag's step took is told to the kit, which looks at the drag again just before the next
    // is done (kit: drag_pace.py).
    std::chrono::steady_clock::time_point appliedAt{};
    double stepWaited = 0;  // how long the picture of a drag's step was done before the next step came, in milliseconds (STEP)
    bool stepOfOwn = false;  // the frame before was such a step, drawn by XPU2 itself, not by Rhea
    async::PictureRoom pictureRoom;  // the pictures' memory of XPU2's own realtime frames, from one to the next
    // A picture for the denoiser at its full size, before it is halved (realtimePicture): its memory, one picture's at a time.
    struct {
        std::mutex mutex;
        std::vector<float> color, albedo, normal;
        std::vector<unsigned char> covered;
        std::vector<async::PictureLevel> levels;
    } fullPicture;
    cpu::PlanView rheaKeepLater;  // a drag's step whose picture is on screen, kept if the next command ends the drag
    // The step whose picture is on screen as a command comes. A camera's move was told by the camera of XPU2's last frame, that
    // from before the drag: a drag let go where it began kept its last step's picture, of another view, until XPU2's frame had
    // covered it (seconds, on the user's Cobra, 2026-12-23: tiles of the car beside the car). See Realtime::see.
    cpu::PlanView rheaStepShown;
    // XPU2_SESSION_RHEA_DRAG_ALONE=0: XPU2's frame after each step as before. XPU2_SESSION_RHEA_DRAG_WAIT: the longest a step
    // holds XPU2 back (5 s): the mouse held still that long is a camera at rest, and XPU2's frame begins.
    const bool rheaDragAlone = envOn("XPU2_SESSION_RHEA_DRAG_ALONE", true);
    // A drag's step draws its phase one to the end (about 30 ms) though the next step has come: stopped at its coarse
    // picture, a step slower to come than the next (the user's sea, re-tessellated) showed only that blur, its silhouettes
    // in steps ("a batch of spikes around the dragon"). XPU2_SESSION_RHEA_DRAG_FINISH=0: stopped where the next comes.
    const bool rheaDragFinish = envOn("XPU2_SESSION_RHEA_DRAG_FINISH", true);
    // A drag's view the store hardly knows (the user, 2026-11-22: "when the user spins the camera towards behind the object,
    // Rhea should detect when it gets blotchy and immediately accumulate the cache"): past this share of phase one's rays
    // unknown to the store, the step does not wait for the next with the card idle: XPU2's frame begins at once, its least
    // known regions first, and the store learns from its samples (Realtime::learn) until the next step stops it.
    // XPU2_SESSION_RHEA_FILL_UNKNOWN (0.3; 1: never).
    const double rheaFillUnknown = [] {
        const char* v = std::getenv("XPU2_SESSION_RHEA_FILL_UNKNOWN");
        return v ? std::clamp(std::atof(v), 0.0, 1.0) : 0.3;
    }();
    bool rheaFilling = false;  // this frame: a drag's step filling the store
    // The plan of the last Rhea frame a command stopped with its GPU launches left out (RenderOptions::abandonOnCancel):
    // they finish behind it and their samples stay in the card's film until its next frame begins. Harvested once the
    // next command's phase one is out and the launches are drained (rheaHarvest): on the user's car a launch outlasted a
    // drag's step, and every fill step's samples were thrown away.
    cpu::PlanView rheaHarvestPlan;
    bool rheaHarvestBurst = false;  // it is a drag's burst's (rheaLearnDrag): of what the drag has just come to see, and wanted for its next picture
    size_t rheaHarvested = 0;  // pixels learned from harvests, since the session began
    const bool rheaHarvestNew = envOn("XPU2_SESSION_RHEA_HARVEST_NEW", true);
    // What a learning pass asks as it goes: the kit's next command waits, and the pass makes way for its picture
    // (Realtime::learn). XPU2_SESSION_RHEA_LEARN_STOPS=0: each pass to its end first, as before 2026-12-23.
    // (Or the mouse goes down where something may be pulled: pullHeard, which a frame under way sets.)
    std::function<bool()> pullStopsIt;
    const std::function<bool()> rheaStops = envOn("XPU2_SESSION_RHEA_LEARN_STOPS", true) ? std::function<bool()>([&] { return waiting() || (pullStopsIt && pullStopsIt()); }) : std::function<bool()>();
    // A drag's steps do not wait for it: the film stays on the card, where no frame begins while they are drawn, and is harvested once the hand
    // has rested so many seconds, or has let go. (The second drag of a view still being refined had 0.6 s between its first picture and the
    // next: 1.8 million pixels learned meanwhile.) XPU2_SESSION_RHEA_HARVEST_LATER=0: at the first step, as before.
    const bool rheaHarvestLater = envOn("XPU2_SESSION_RHEA_HARVEST_LATER", true);
    constexpr double rheaHarvestRest = 0.12;
    // The film of a stopped frame off the card. Learned from at once (rheaHarvest), or beside the next frame (rheaAside, rheaLearnOld): at the
    // release its refining waited 0.7 s for that. plan: its frame's; null: there is nothing to be learned. had: what was learned of it as that
    // frame went. Its memory is kept for the next one, up to half a gigabyte.
    struct OldFilm {
        cpu::PlanView plan;
        async::RenderResult film;
        rhea::Realtime::Learned had;
        void done() {
            plan.reset();
            if (film.aov.capacity() * sizeof(float) > size_t(512) << 20) film = {};
        }
    } rheaOld;
    enum class Film { None, Left, There };
    // Taken off the card into rheaOld.film. It gives way to the next command all through, the film left for another time (rheaHarvestPlan stands).
    auto rheaTakeFilm = [&]() -> Film {
        const cpu::PlanView hp = rheaHarvestPlan;
        const auto left = [&] { return !rheaHarvestBurst && rheaStops && rheaStops(); };
        // (The release has its outputs' files named anew, and they are the same outputs: where the camera alone has moved, for another scene's
        // may be the same too.)
        const auto sameOutputs = [&] {
            return hp->aovs == scene.plan->aovs || (scene.cameraFrom && hp->aovs && scene.plan->aovs && Scene::sameButFiles(*hp->aovs, *scene.plan->aovs, true));
        };
        if (!hp || !gpu || !gpuUsable || !gpu->followers().empty() || gpu->inFlight() || !rheaView.op.learnRaw || !scene.plan ||
            !scene.cpuScene || !sameOutputs() || hp->width != scene.plan->width || hp->height != scene.plan->height)
            return Film::None;
        if (left()) return Film::Left;
        const aov::Tables& t = scene.cpuScene->aovTables;
        const size_t n = size_t(hp->width) * hp->height;
        gpu->use();
        gpu->downloadFilm();
        while (!gpu->filmReady()) std::this_thread::yield();
        const double* sums = gpu->sums();
        const U32* counts = gpu->counts();
        const float* aovs = gpu->aovs();
        if (!sums || !counts || !aovs || !t.channels) return Film::None;
        // Resolved as XPU2's frames resolve it (Renderer::resolveAovValues): the beauty and each output's average over the pixel's samples, the
        // min and max as they are. Its memory asked for in pieces: 240 MB at 1920 x 1080 are 0.1 s that a step would wait for.
        async::RenderResult& h = rheaOld.film;
        const auto room = [&](std::vector<float>& v, size_t size) {
            if (v.size() > size) v.resize(size);
            v.reserve(size);
            while (v.size() < size && !left()) v.resize(std::min(size, v.size() + (size_t(2) << 20)));
            return v.size() == size;
        };
        if (!room(h.rgba, n * 4) || !room(h.aov, n * t.channels)) return Film::Left;
        h.counts.assign(counts, counts + n);
        const unsigned consistent = hp->adaptive ? std::max(2u, hp->minSamples) : hp->spp;
        std::atomic<size_t> any{0};
        std::atomic<bool> leave{false};
        rhea::parallel(std::max(1u, std::thread::hardware_concurrency()), hp->height, [&](size_t y) {
            if (y % 8 == 0 && left()) leave.store(true, std::memory_order_relaxed);
            if (leave.load(std::memory_order_relaxed)) return;
            size_t here = 0;
            for (size_t i = y * hp->width; i < (y + 1) * hp->width; ++i) {
                float* const rgba = &h.rgba[i * 4];
                float* const o = &h.aov[i * t.channels];
                const double w = double(counts[i]);
                if (!(w > 0)) {
                    std::fill_n(rgba, 4, 0.0f), std::fill_n(o, t.channels, 0.0f);
                    continue;
                }
                ++here;
                for (int c = 0; c < 4; ++c) rgba[c] = float(sums[i * 4 + c] / w);
                const float* a = aovs + i * t.channels;
                for (U32 k = 0; k < t.count; ++k) {
                    const aov::Entry& e = t.entries[k];
                    for (U32 c = 0; c < e.channels; ++c) {
                        const double v = a[e.offset + c];
                        double r = v;
                        if (e.type != aov::TypeVisibility && std::isfinite(v)) {
                            if (e.filter == aov::FilterAvg) r = v / w;
                            else if (e.filter == aov::FilterConsistent) r = v / double(consistent);
                        }
                        o[e.offset + c] = float(r);
                    }
                }
            }
            any.fetch_add(here, std::memory_order_relaxed);
        });
        return leave ? Film::Left : any ? Film::There : Film::None;
    };
    // The film taken beside this frame's start learned from, before anything of the frame itself: called where that learns, on its thread.
    auto rheaLearnOld = [&]() -> size_t {
        if (!rheaOld.plan) return 0;
        if (!scene.cpuScene) {
            rheaOld.done();
            return 0;
        }
        const auto began = std::chrono::steady_clock::now();
        const size_t learned = rheaView.learnBeside(*rheaOld.plan, rheaOld.film, rheaOld.had, scene.cpuScene.get(), rheaStops);
        if (!learned && rheaStops && rheaStops()) return 0;  // (left off: at the next learning)
        rheaOld.done();
        rheaHarvested += learned;
        std::printf("MoonRay XPU2: Rhea: the stopped frame's samples from the graphics card learned beside this one: %zu pixels in %.1f ms (%zu since the session "
                    "began)\n", learned, std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count() * 1000.0, rheaHarvested);
        return learned;
    };
    auto rheaHarvest = [&]() -> size_t {
        if (rheaOld.plan && (rheaLearnOld(), rheaOld.plan)) return 0;  // (an older film first)
        const cpu::PlanView hp = rheaHarvestPlan;
        const Film film = rheaTakeFilm();
        if (film == Film::None) rheaHarvestPlan.reset();
        if (film != Film::There) return 0;
        // What its pictures had not taught the store already (learn counts each pixel's samples since the frame began): begun
        // anew, every sample of the frame went in twice. XPU2_SESSION_RHEA_HARVEST_NEW=0: so, as before 2026-12-23.
        if (!rheaHarvestNew) rheaView.learnBegin();
        const size_t learned = rheaView.learn(*hp, rheaOld.film, scene.cpuScene.get(), 0, 0, rheaStops, !rheaHarvestBurst);
        if (!learned && !rheaHarvestBurst && rheaStops && rheaStops()) return 0;
        rheaHarvestPlan.reset();
        rheaOld.done();
        rheaHarvested += learned;
        return learned;
    };
    // And said, with how long it took.
    auto rheaHarvestSaid = [&] {
        const auto began = std::chrono::steady_clock::now();
        const size_t harvested = rheaHarvest();
        if (harvested || rheaHarvestPlan)
            std::printf("MoonRay XPU2: Rhea: the stopped frame's samples from the graphics card %s: %zu pixels in %.1f ms (%zu since the session began)\n",
                        rheaHarvestPlan ? "left for later" : "learned", harvested, std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count() * 1000.0,
                        rheaHarvested);
    };
    // The film taken aside, for the frame that begins now to learn from (rheaLearnOld). Not of a view the store knows well, where a sample
    // more of each pixel tells nothing: in a corner of Sponza seen for the first time, for three seconds, they left a tenth less noise in the
    // next drag's pictures.
    constexpr double rheaKnowsWell = 0.1;
    auto rheaAside = [&] {
        const auto began = std::chrono::steady_clock::now();
        rheaOld.done();
        if (const double doubted = rheaView.doubted(); doubted < rheaKnowsWell) {
            std::printf("MoonRay XPU2: Rhea: the stopped frame's last samples not needed (%.0f%% of the view in doubt)\n", doubted * 100.0);
            rheaHarvestPlan.reset();
            return;
        }
        const cpu::PlanView hp = rheaHarvestPlan;
        const Film film = rheaTakeFilm();
        if (film == Film::Left) return;
        rheaHarvestPlan.reset();
        if (film == Film::None) return;
        rheaOld.plan = hp, rheaOld.had = rheaView.learnedOf();
        std::printf("MoonRay XPU2: Rhea: the stopped frame's samples taken off the graphics card in %.1f ms, to be learned beside the next one (%.0f%% of the view in "
                    "doubt)\n", std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count() * 1000.0, rheaView.doubted() * 100.0);
    };
    double rheaKnown = 0;      // the share of the last phase one's rays the store knew
    // Rhea's state for the kit's status line (native.execution_status, in place of XPU2's): how much of the view the store
    // knew, whether XPU2 is teaching it now, and whether it is cold. "@@MODO_XPU2 RHEA <known percent> <learning 0|1> <cold 0|1>".
    auto rheaStatus = [&](double known, bool learning) {
        char line[64];
        // (Not cold where the light learned before a lamp was changed still stands: phase one draws from it.)
        std::snprintf(line, sizeof line, "@@MODO_XPU2 RHEA %d %d %d", int(std::lround(std::clamp(known, 0.0, 1.0) * 100.0)), learning ? 1 : 0,
                      rheaCold && !rheaView.stood ? 1 : 0);
        modoProtocolLine(line);
    };
    const double rheaDragWait = [] {
        const char* v = std::getenv("XPU2_SESSION_RHEA_DRAG_WAIT");
        return v ? std::max(0.0, std::atof(v)) : 5.0;
    }();
    // And a light's or an object's step (Scene::placementEdit): each empties the store, and the rays ahead light what it does not
    // know (rhea/DESIGN.md 59), so that nothing is gained by teaching it between two steps, whose pictures then wait behind XPU2's
    // launches. XPU2's frame begins once the mouse has rested this long. XPU2_SESSION_RHEA_MOVE_WAIT (0.25 s; 0: at once, as before).
    const double rheaMoveWait = [] {
        const char* v = std::getenv("XPU2_SESSION_RHEA_MOVE_WAIT");
        return v ? std::max(0.0, std::atof(v)) : 0.25;
    }();
    // Lamps alone moved or edited: the light learned before stands, and phase one lays over it what they changed (rhea/DESIGN.md
    // 60; the user, 2026-12-30: "decouple rhea's warming up cache with light drags ... the moving light would screen over the
    // already projected radiance"). XPU2_SESSION_RHEA_LIGHT_STANDS=0: the store emptied by each such step, as by any edit.
    // A step's picture is then as good as a camera's, and XPU2's frame begins once the mouse has rested longer:
    // XPU2_SESSION_RHEA_STAND_WAIT (0.6 s).
    const bool rheaLightStands = envOn("XPU2_SESSION_RHEA_LIGHT_STANDS", true);
    const double rheaStandWait = [] {
        const char* v = std::getenv("XPU2_SESSION_RHEA_STAND_WAIT");
        return v ? std::max(0.0, std::atof(v)) : 0.6;
    }();
    // The store learned since a lamp last changed is the light that stands for the next change once it has as many samples a
    // pixel as this, or a whole frame's; till then the older one is.
    constexpr double rheaStandsFrom = 4.0;
    // Phase one's first hits on the graphics card (async::GpuLane::firstHits, rhea::ObjectWarp::cardTrace): where the card's
    // scene is the CPU's (the same meshes: a camera move), it renders all of it (nothing left to the CPU alone), and it has
    // nothing of a frame's out; else the CPU traces them. XPU2_SESSION_RHEA_GPU_HITS=0: the CPU always.
    const bool rheaCardHits = envOn("XPU2_SESSION_RHEA_GPU_HITS", true);
    // The store on the card too, its lookups beside the first hits (rhea/DESIGN.md 37). XPU2_SESSION_RHEA_GPU_STORE=0: the
    // CPU's lookups (the fallback, and where the card is not used).
    const bool rheaCardStore = envOn("XPU2_SESSION_RHEA_GPU_STORE", true);
    std::vector<std::pair<size_t, size_t>> rheaCardPages;
    size_t rheaCardSent = 0;          // the bytes of the store last sent to the card
    double rheaCardSyncSeconds = 0;   // and the time that took, with the view's settings
    // Rhea Draft (rhea/DESIGN.md 42): on by the environment or by the kit's Draft (draft.txt in the session's folder: "on",
    // and a region's left, top, right and bottom as fractions where one is drawn, or "off"); its line colour, samples a
    // pixel, crease; whether XPU2's picture fades in.
    bool rheaDraftEnv = false, rheaDraftXpu2 = true, rheaDraftOn = false;
    // The settle into the radiance cache: none (the user, 2026-12-03, of the Hyundai after a drag: the picture between the
    // vector look and the unbiased frame "is awful"; the store's colours, learned from another view of a glossy car,
    // came in as blotches and its cell sizes as arcs on the backdrop). The vector look stays until XPU2's picture fades
    // in over it. XPU2_SESSION_RHEA_DRAFT_SETTLE=3: the 3 s settle of 2026-11-29.
    double rheaDraftSettle = 0.0;
    float rheaDraftLine[3] = {0, 0, 0};
    int rheaDraftSamples = 2;  // 2 x 2: thin lines (one pixel) drawn smooth, not stepped
    double rheaDraftCrease = 0.82;
    double rheaDraftRegion[4] = {0, 0, 1, 1};
    bool rheaDraftRegionOn = false;
    std::string rheaDraftText;
    // draft.txt read again; true where it changed.
    // (A drag's step a quarter of a second after the last reading at the most takes the look as it was: twenty steps a second.)
    std::chrono::steady_clock::time_point rheaDraftRead{};
    auto rheaReadDraft = [&]() -> bool {
        const auto asked = std::chrono::steady_clock::now();
        if (rheaDragStep && asked - rheaDraftRead < std::chrono::milliseconds(250)) return false;
        rheaDraftRead = asked;
        std::string text;
        {
            std::ifstream f(directory / "draft.txt");
            std::getline(f, text);
        }
        const bool changed = text != rheaDraftText;
        rheaDraftText = text;
        std::istringstream in(text);
        std::string word;
        in >> word;
        rheaDraftOn = rheaDraftEnv || word == "on";
        // Rhea's style after it (Preferences: Rhea style; the user, 2026-12-03): "vector", its vector gradient with the
        // outlines at full strength, or "vanilla", the radiance cache as it is with the outlines greying with distance.
        // None given: the environment's (XPU2_SESSION_RHEA_DRAFT_VECTOR, on unless 0).
        if (in.peek() == ' ') {
            const std::streampos at = in.tellg();
            std::string style;
            in >> style;
            // "hybrid" (the user, 2026-12-09): the radiance projection where the store knows the view, the vector gradient
            // without outlines where it does not (rhea/object_warp.h, Options::hybrid). "live" (2026-12-23): the light alone
            // kept and the materials drawn for each view (rheaLightNot), the hybrid look where that cannot be.
            if (style == "vector" || style == "vanilla" || style == "hybrid" || style == "live") {
                rheaLive = style == "live";
                rheaView.objectWarp.op.vector = style != "vanilla";
                rheaView.objectWarp.op.hybrid = style == "hybrid" || rheaLive;
                // How many pixels the hybrid look fades the store's light into the gradient toward what it has not seen
                // (Options::hybridFade), for tuning: XPU2_SESSION_RHEA_HYBRID_FADE.
                if (const char* v = std::getenv("XPU2_SESSION_RHEA_HYBRID_FADE")) rheaView.objectWarp.op.hybridFade = float(std::atof(v));
            } else
                in.seekg(at);
        }
        double r[4];
        rheaDraftRegionOn = rheaDraftOn && word == "on" && (in >> r[0] >> r[1] >> r[2] >> r[3]) && r[2] > r[0] && r[3] > r[1] &&
                            !(r[0] <= 0 && r[1] <= 0 && r[2] >= 1 && r[3] >= 1);
        if (rheaDraftRegionOn)
            for (int k = 0; k < 4; ++k) rheaDraftRegion[k] = std::clamp(r[k], 0.0, 1.0);
        rhea::ObjectWarp::Options& wo = rheaView.objectWarp.op;
        wo.draft = rheaDraftOn, wo.lineSamples = rheaDraftSamples, wo.lineCrease = rheaDraftCrease;
        for (int k = 0; k < 3; ++k) wo.lineColour[k] = rheaDraftLine[k];
        rheaView.op.draft = rheaDraftOn;
        return changed;
    };
    // Before the first scene: the card's program is asked for as its lane is made, and a kept store is taken back by its kind.
    rheaReadDraft(), rheaSetLook();
    // Phase one given the card (on, where it may), or not (its view done): its three ways in (rhea::ObjectWarp).
    // The store's copy on the card brought up to date: the pages of cells written since the last sending, or the whole after
    // it grew. Its bytes.
    // stop: asked as it goes; what has not gone then goes with the next sending.
    std::vector<std::pair<size_t, size_t>> rheaCardLeft;
    double rheaCardTaught = 0;   // how much the store had learned (Realtime::taught) as the card last had all of it
    std::uint64_t rheaCardLight = 1;  // another with each sending of anything of it
    bool rheaFirstStep = false;  // this frame is the first step of a drag
    auto rheaSendStore = [&](const std::function<bool()>* stop = nullptr, bool patient = true) -> size_t {
        gpu->use();
        const auto& slots = rheaView.store.cardSlots();
        const auto& extras = rheaView.store.cardExtras();
        const auto& grads = rheaView.store.cardGrads();
        const bool whole = rheaView.store.cardChanges(rheaCardPages);
        const size_t sent = gpu->rheaStoreSync(slots.data(), extras.size() == slots.size() ? extras.data() : nullptr, slots.size(), whole, rheaCardPages,
                                               (rheaView.store.op.sparse || rheaView.store.op.lightOnly) && grads.size() == slots.size() ? grads.data() : nullptr,
                                               stop, &rheaCardLeft, patient);
        rheaView.store.cardAgain(rheaCardLeft);
        if (rheaCardLeft.empty()) rheaCardTaught = rheaView.taught;
        if (sent) ++rheaCardLight;
        return sent;
    };
    // Whether the card has half of what the store has learned, or more: enough for the first step of a drag, which waits for no more of it
    // (the rest goes behind its picture). Also in the middle of a sending: a cell not come to yet is there as it was the time before.
    auto rheaCardMost = [&] {
        return gpu && gpu->rheaStoreThere() && rheaCardTaught > 0 && rheaView.taught >= rheaCardTaught && rheaView.taught <= 2.0 * rheaCardTaught;
    };
    // Sent as it learns, for the next camera move to find it there: a picture's learning writes to most of its pages, and
    // 46 to 92 MB of them went ahead of the move's first picture (81 to 152 ms on the user's Hyundai, 2026-12-23).
    // XPU2_SESSION_RHEA_SEND_AHEAD=0: at the move, as before.
    const bool rheaSendAhead = envOn("XPU2_SESSION_RHEA_SEND_AHEAD", true);
    // Not with every picture: what one teaches is spread over all of the store, 288 MB of the user's coffee maker, which went once a second
    // and kept the card's feeder waiting 0.1 to 0.4 s each time. Once it has learned a quarter more; and whole as the frame ends (all).
    auto rheaStoreAhead = [&](bool patient = true, bool all = false) {
        if (!(rheaSendAhead && rheaCardStore && rheaCardHits && gpu && gpuUsable && gpuPlan) || rheaView.store.empty()) return;
        if (rheaView.taught < rheaCardTaught) rheaCardTaught = 0;  // (another store since)
        // (Where a pull's view is ready, twice as much: it is good for the light that it was drawn with alone, stillThere.)
        if (all || !rheaCardLeft.empty() || !gpu->rheaStoreThere() || !(rheaCardTaught > 0) || rheaView.taught >= (still.ahead ? 2.0 : 1.25) * rheaCardTaught) rheaSendStore(&rheaStops, patient);
    };
    // The card still at the stopped frame's launches (each of their 65,536 threads ends the path it has in hand, up to 0.4 s
    // on the user's Hyundai, 2026-12-23): the picture by the CPU, which draws one in about the card's time, and does not
    // wait. XPU2_SESSION_RHEA_BUSY_CPU=0: by the card, behind them.
    const bool rheaBusyCpu = envOn("XPU2_SESSION_RHEA_BUSY_CPU", true);
    // A camera move's pictures kept for the kit where it is not ready for one (FadingShared::publishSoon).
    // XPU2_SESSION_RHEA_SHOW_LATE=0: the finished one waited 50 ms and was dropped, as before.
    const bool rheaShowLate = envOn("XPU2_SESSION_RHEA_SHOW_LATE", true);
    auto rheaUseCard = [&](bool on) {
        rhea::ObjectWarp& ow = rheaView.objectWarp;
        ow.cardTrace = nullptr, ow.cardBegin = nullptr, ow.cardEnd = nullptr, ow.cardStore = nullptr, ow.cardSmooth = nullptr, ow.cardLines = nullptr;
        ow.cardLight = nullptr, ow.cardMet = nullptr, ow.cardPicture = nullptr;
        if (!on || !rheaCardHits || !gpu || !gpuUsable || !gpuPlan || !scene.plan || !scene.cpuScene || scene.plan->cpuOnlyMeshes != 0 ||
            sceneHasCpuAloneObjects || !async::CpuScene::sameGeometry(*gpuPlan, *scene.plan))
            return;
        if (rheaBusyCpu) {
            gpu->use();
            // (The light alone takes the processor longer than that wait.)
            if (gpu->rendering() && !(rheaView.op.light && gpu->rheaLightReady())) return;
        }
        ow.cardTrace = [&](const surface::Ray* rays, size_t count, resume::Hit* hits, rheastore::Look* looks) {
            gpu->use();
            return gpu->firstHits(rays, count, hits, looks);
        };
        ow.cardBegin = [&](const surface::Ray* rays, size_t count, bool looks) {
            gpu->use();
            return gpu->firstHitsBegin(rays, count, looks);
        };
        ow.cardEnd = [&](resume::Hit* hits, rheastore::Look* looks) { return gpu->firstHitsEnd(hits, looks); };
        // The store's lookups on the card beside its first hits (rhea/DESIGN.md 37): its copy brought up to date (the
        // pages of cells written since the last sending, or the whole after it grew), then this view's settings.
        // Rhea Draft's lines on the card (launch mode 7), where it takes them.
        ow.cardLines = [&](const surface::Camera& camera, const rheastore::LineSettings& ls, float* out) {
            gpu->use();
            return gpu->rheaLines(camera, ls, out);
        };
        // The smoothing on the card too (launch mode 6), where it takes it. XPU2_SESSION_RHEA_SMOOTH_CARD=0: the CPU's.
        if (envOn("XPU2_SESSION_RHEA_SMOOTH_CARD", true))
            ow.cardSmooth = [&](const rheastore::SmoothNode* nodes, float* light, const rheastore::SmoothParams& sp, int passes) {
                gpu->use();
                return gpu->rheaSmooth(nodes, light, sp, passes);
            };
        // The light alone's points shaded there too (rhea/DESIGN.md 52), their colours and reflections by the plan's own
        // materials, where they are others than those the card's scene was made with; it shaded an edit's first pictures by the
        // old ones. XPU2_SESSION_RHEA_LIGHT_CARD=0: on the CPU, as where the card cannot take them.
        if (rheaView.op.light && rheaCardStore && envOn("XPU2_SESSION_RHEA_LIGHT_CARD", true) && gpu->rheaMaterials(scene.plan))
            ow.cardLight = [&](const rhealight::Job& job, const rhealight::Ask* asks, size_t count, const std::function<void()>& meanwhile,
                               const rhea::ObjectWarp::Taking& taking) {
                gpu->use();
                return gpu->rheaLight(job, asks, count, meanwhile, taking);
            };
        if (ow.cardLight)
            ow.cardMet = [&](const rhealight::Job& job, const rhealight::Ask* asks, size_t count) {
                gpu->use();
                return gpu->rheaMet(job, asks, count);
            };
        // And the picture made of them there as well (rhea/DESIGN.md 71). XPU2_SESSION_RHEA_PICTURE_CARD=0: by the processor.
        static const bool pictures = envOn("XPU2_SESSION_RHEA_PICTURE_CARD", true);
        if (ow.cardLight && pictures)
            ow.cardPicture = [&](step::Given& given, step::Made& made) {
                gpu->use();
                return async::StepCard::of(*gpu).draw(given, made);
            };
        if (rheaCardStore)
            ow.cardStore = [&](const rheastore::View& v) {
                const auto began = Clock::now();
                // (Not in a drag that the picture stands through: what differs is to be the scene's, not the store's.)
                rheaCardSent = still.on || ((rheaFirstStep || still.begins) && rheaCardMost()) ? 0 : rheaSendStore();
                const bool ok = gpu->rheaStoreView(v);
                rheaCardSyncSeconds = std::chrono::duration<double>(Clock::now() - began).count();
                return ok;
            };
    };
    // Learning ahead of the camera (rhea/DESIGN.md 36; the user, 2026-11-27: "Rhea only learns what it has shown"; behind
    // the car 55% of a drag's view had never been seen). Once XPU2's frame at rest has ended and no command waits, a few
    // cheap frames of XPU2's (rheaAheadSpp samples a pixel) from views turned about the point the camera looks at, the
    // views the store knows least first (a coarse grid of first hits looked up in it), toward the way the camera last
    // turned, nearer turns before farther; each frame's samples go into the store by Realtime::learn. A command stops one
    // at once (its GPU launches left to finish behind it, as a stopped frame's: drained after the next phase one, their
    // samples harvested); the card's camera is put back before it renders anything else. Once a rest, at most
    // rheaAheadViews frames. XPU2_SESSION_RHEA_LEARN_AHEAD (off), _AHEAD_VIEWS (6), _AHEAD_SPP (1).
    const bool rheaAhead = envOn("XPU2_SESSION_RHEA_LEARN_AHEAD", false);
    const unsigned rheaAheadViews = [] {
        const char* v = std::getenv("XPU2_SESSION_RHEA_AHEAD_VIEWS");
        return v ? unsigned(std::clamp(std::atoi(v), 0, 32)) : 6u;
    }();
    const unsigned rheaAheadSpp = [] {
        const char* v = std::getenv("XPU2_SESSION_RHEA_AHEAD_SPP");
        return v ? unsigned(std::clamp(std::atoi(v), 1, 64)) : 1u;
    }();
    // Its frames' fireflies held to this many times the median luminance about them (Realtime::learn's despeckle;
    // XPU2_SESSION_RHEA_AHEAD_DESPECKLE, 0 none): one sample's on a glossy car made the store's cells thousands of times
    // too bright.
    const double rheaAheadDespeckle = [] {
        const char* v = std::getenv("XPU2_SESSION_RHEA_AHEAD_DESPECKLE");
        return v ? std::max(0.0, std::atof(v)) : 2.0;
    }();
    // And into cells this many sizes coarser than their pixels' (XPU2_SESSION_RHEA_AHEAD_COARSER, 2: four times as wide):
    // a sample a pixel, its noise averaged over sixteen times the pixels a cell.
    const int rheaAheadCoarser = [] {
        const char* v = std::getenv("XPU2_SESSION_RHEA_AHEAD_COARSER");
        return v ? std::clamp(std::atoi(v), 0, 6) : 2;
    }();
    const void* rheaAheadFor = nullptr;   // the plan whose rest was learned ahead of (once a rest)
    bool rheaAheadCard = false;           // the card's camera an ahead frame's: put back (gpuPlan's) once its launches are in
    std::unique_ptr<async::Renderer> rheaAheadRenderer;  // a stopped ahead frame's, kept until its launches are drained
    // The camera's last move (its origins before and after), for the way it turned.
    surface::V3 rheaMoveFrom{}, rheaMoveTo{};
    bool rheaMoved = false;
    // A plan's camera moved to camera-to-world cm (rows, MoonRay's row vectors), as cpu::updateCamera makes it for a still
    // camera (no motion blur): render space the camera's.
    auto rheaCameraAt = [](surface::Camera& camera, const double cm[4][4]) {
        for (int i = 0; i < 4; ++i)
            for (int j = 0; j < 4; ++j) {
                camera.cameraToRender.m[i][j] = float(cm[i][j]);
                camera.render2World.m[i][j] = float(cm[i][j]);
                camera.camera2Render.m[i][j] = camera.render2Camera.m[i][j] = i == j ? 1.0f : 0.0f;
            }
    };
    auto rheaPlaceCamera = [&](cpu::Plan& p, const double cm[4][4]) {
        // The rigid inverse: the rotation's transpose, the translation taken back through it.
        double w[4][4] = {};
        for (int i = 0; i < 3; ++i)
            for (int j = 0; j < 3; ++j) w[i][j] = cm[j][i];
        for (int j = 0; j < 3; ++j) w[3][j] = -(cm[3][0] * w[0][j] + cm[3][1] * w[1][j] + cm[3][2] * w[2][j]);
        w[3][3] = 1;
        const double rows[12] = {w[0][0], w[1][0], w[2][0], w[3][0], w[0][1], w[1][1], w[2][1], w[3][1], w[0][2], w[1][2], w[2][2], w[3][2]};
        for (int i = 0; i < 12; ++i) p.worldToRender[i] = float(rows[i]);
        for (int i = 0; i < 4; ++i)
            for (int j = 0; j < 4; ++j) p.world2render[4 * i + j] = w[i][j];
        rheaCameraAt(p.camera, cm);
        p.renderOrigin = surface::V3{float(cm[3][0]), float(cm[3][1]), float(cm[3][2])};
        // A volume whose settings are mapped holds them as at the render origin (cpu::updateCamera): made again there.
        for (auto& v : p.volumes)
            if (v.mapped) {
                const volume::Mapped m = cpu::mappedAt(p, v, p.renderOrigin);
                v.originAttenuation = (v.flags & volume::MatchAlbedo) ? m.albedoColor : m.attenuationColor;
                v.originIntensity = m.attenuationIntensity, v.originFactor = m.attenuationFactor;
            }
    };
    auto rheaLearnAhead = [&]() {
        if (!rheaAhead || !rheaWanted || !scene.plan || !scene.plan->realtime || !scene.cpuScene || rheaAheadFor == scene.plan.get() ||
            !rheaAheadViews || rheaView.store.empty())
            return;
        rheaAheadFor = scene.plan.get();
        const cpu::Plan& base = *scene.plan;
        // (Geometry tessellated for the camera is kept as it is, as a drag's steps keep it.)
        const char* refused = !rhea::unsupported(base).empty()                 ? "a camera or plan Rhea does not follow"
                              : base.camera.type != surface::CameraPerspective ? "not a perspective camera"
                              : base.motion.on                                 ? "motion blur"
                                                                               : nullptr;
        if (refused) {
            std::printf("MoonRay XPU2: Rhea: no learning ahead of the camera: %s\n", refused);
            std::fflush(stdout);
            return;
        }
        const auto began = Clock::now();
        rhea::View view;
        if (!view.init(base.camera, base.width, base.height) || view.needsDepthScale()) return;
        // The point the camera looks at: the middle ray's first hit (else the nearest of a few about it).
        async::CpuBackend backend{*scene.cpuScene};
        surface::V3 pivot{};
        bool havePivot = false;
        double nearest = 1e300;
        for (int k = 0; k < 9; ++k) {
            surface::Ray ray;
            const double fx = 0.5 + 0.2 * ((k % 3) - 1), fy = 0.5 + 0.2 * ((k / 3) - 1);
            if (!view.ray(fx * base.width, fy * base.height, ray)) continue;
            ray.mask = 1u;
            const resume::Hit h = backend.trace(ray);
            if (h.geom == ~0u) continue;
            const double d = view.depthOf(view.camera(h.point));
            if (k == 4 || d < nearest) pivot = h.point, havePivot = true, nearest = k == 4 ? -1.0 : d;
            if (k == 4) break;
        }
        if (!havePivot) return;
        double cm[4][4];
        for (int i = 0; i < 4; ++i)
            for (int j = 0; j < 4; ++j) cm[i][j] = base.camera.cameraToRender.m[i][j];
        // The way the camera last turned about the pivot (the sign of the turn about the vertical), 0 unknown.
        double turned = 0;
        if (rheaMoved) {
            const double ax = rheaMoveFrom.x - pivot.x, az = rheaMoveFrom.z - pivot.z, bx = rheaMoveTo.x - pivot.x, bz = rheaMoveTo.z - pivot.z;
            const double c = az * bx - ax * bz;
            turned = c > 0 ? 1.0 : c < 0 ? -1.0 : 0.0;
        }
        // A view turned by a about the vertical through the pivot: cm * T(-pivot) * Ry(a) * T(pivot) (row vectors).
        auto turnedBy = [&](double a, double out[4][4]) {
            const double c = std::cos(a), s = std::sin(a);
            const double R[3][3] = {{c, 0, -s}, {0, 1, 0}, {s, 0, c}};
            for (int i = 0; i < 4; ++i) {
                double v[3] = {cm[i][0], cm[i][1], cm[i][2]};
                if (i == 3) v[0] -= pivot.x, v[1] -= pivot.y, v[2] -= pivot.z;
                double r[3];
                for (int j = 0; j < 3; ++j) r[j] = v[0] * R[0][j] + v[1] * R[1][j] + v[2] * R[2][j];
                if (i == 3) r[0] += pivot.x, r[1] += pivot.y, r[2] += pivot.z;
                for (int j = 0; j < 3; ++j) out[i][j] = r[j];
                out[i][3] = cm[i][3];
            }
        };
        // Each turn's share of a coarse grid the store does not know (environment rays known), its score.
        struct Candidate {
            double angle, unknown, score;
        };
        std::vector<Candidate> candidates;
        const double pi = 3.14159265358979323846;
        const rhea::ObjectStore& store = rheaView.store;
        for (const double deg : {25.0, -25.0, 50.0, -50.0, 80.0, -80.0, 115.0, -115.0, 150.0, -150.0, 180.0}) {
            const double a = deg * pi / 180.0;
            double m[4][4];
            turnedBy(a, m);
            surface::Camera probe = base.camera;
            rheaCameraAt(probe, m);
            rhea::View pv;
            if (!pv.init(probe, base.width, base.height)) continue;
            const double angle = rhea::ObjectStore::pixelAngle(pv);
            size_t rays = 0, unknown = 0;
            for (unsigned j = 0; j < 18; ++j)
                for (unsigned i = 0; i < 32; ++i) {
                    surface::Ray ray;
                    if (!pv.ray((i + 0.5) * base.width / 32.0, (j + 0.5) * base.height / 18.0, ray)) continue;
                    ray.mask = 1u;
                    const resume::Hit h = backend.trace(ray);
                    ++rays;
                    if (h.geom == ~0u) continue;
                    const double d = pv.depthOf(pv.camera(h.point));
                    const rhea::D3 nn = pv.toward(rhea::D3{h.normal.x, h.normal.y, h.normal.z}, h.point);
                    float rgb[3], conf = 0;
                    int up = 0;
                    const bool found = store.lookup(h.point, nn, rhea::D3{ray.direction.x, ray.direction.y, ray.direction.z},
                                                    rhea::ObjectStore::footprint(pv, angle, d), rgb, conf, &up, 5, h.geom + 1);
                    if (!(found && (up <= 1 || (up <= 3 && conf >= 0.15)))) ++unknown;
                }
            if (!rays) continue;
            const double u = double(unknown) / double(rays);
            const double toward = turned != 0 && (a > 0) == (turned > 0) ? 1.5 : turned != 0 ? 0.75 : 1.0;
            candidates.push_back({a, u, u * toward / (1.0 + std::fabs(a) / pi)});
        }
        std::sort(candidates.begin(), candidates.end(), [](const Candidate& x, const Candidate& y) { return x.score > y.score; });
        const double chosen = std::chrono::duration<double>(Clock::now() - began).count();
        unsigned frames = 0;
        size_t learnedHere = 0;
        double rendered = 0;
        for (const Candidate& c : candidates) {
            if (frames >= rheaAheadViews || c.unknown < 0.05 || waiting()) break;
            double m[4][4];
            turnedBy(c.angle, m);
            auto p = std::make_shared<cpu::Plan>(base);
            rheaPlaceCamera(*p, m);
            p->spp = rheaAheadSpp, p->adaptive = false, p->sampleBudget = 0;
            renderer.reset();  // the session's renderer is made again for its next frame
            auto aheadScene = std::make_unique<async::CpuScene>(p, std::move(*scene.cpuScene));
            const bool card = gpu && gpuUsable && gpuPlan;
            if (card) gpu->updateCamera(p), rheaAheadCard = true;
            async::RenderResult x;
            {
                auto r = std::make_unique<async::Renderer>(p, *aheadScene, card ? gpu.get() : nullptr);
                async::RenderOptions o;
                o.threads = args.threads ? args.threads : multi::logicalProcessors();
                o.mode = card ? mode : 0;
                o.deviceChain = deviceChain, o.cellular = cellular, o.generationsCpu = generationsCpu, o.partial = partial;
                o.abandonOnCancel = true;
                async::Watch w;
                w.stop = waiting;
                w.previewSeconds = 1e9;
                o.watch = &w;
                const auto t = Clock::now();
                x = r->render(o);
                rendered += std::chrono::duration<double>(Clock::now() - t).count();
                if (x.cancelled && card) {
                    rheaAheadRenderer = std::move(r);    // its launches finish behind it (drained after the next phase one)
                    rheaHarvestPlan = p;                 // and their samples harvested
                    rheaHarvestBurst = false;
                }
            }
            // A frame of its own: its samples all new (learn counts what it learned of each pixel since learnBegin).
            if (!x.failed) {
                rheaView.learnBegin();
                learnedHere += rheaView.learn(*p, x, aheadScene.get(), rheaAheadDespeckle, rheaAheadCoarser);
            }
            scene.cpuScene = std::make_unique<async::CpuScene>(scene.plan, std::move(*aheadScene));
            if (card && !x.cancelled) gpu->updateCamera(gpuPlan), rheaAheadCard = false;
            ++frames;
            std::printf("MoonRay XPU2: Rhea: learned ahead of the camera: turned %.0f degrees (%.0f%% of it unknown), %u samples a pixel%s\n",
                        c.angle * 180.0 / pi, c.unknown * 100.0, rheaAheadSpp, x.cancelled ? ", stopped by a command" : "");
            if (x.cancelled) break;
        }
        if (frames)
            std::printf("MoonRay XPU2: Rhea: learned ahead: %u frames, %zu pixels, rendered in %.2f s, views chosen in %.1f ms (%zu cells now)\n",
                        frames, learnedHere, rendered, chosen * 1e3, rheaView.store.cells());
        std::fflush(stdout);
    };
    // Rhea learning as the user drags (the user, 2026-11-29: "rhea learn as the user drags around the scene"; "xpu2 could
    // still send out radiance bounces only during drag and rhea will pick that up"). A drag's step, its phase one on
    // screen, holds the card idle until the next command: there, a burst of XPU2's samples from the step's own view (as an
    // ahead frame: rheaAheadSpp a pixel, despeckled, into coarser cells), never shown, for at most rheaDragLearnMs or until
    // the next command, whichever is first. Stopped by a command, its launches finish behind it and are harvested after the
    // next step's phase one (as an ahead frame's); stopped by its budget, they are drained and harvested at once. Once a step:
    // its view again would be the same samples. XPU2_SESSION_RHEA_DRAG_LEARN (on), XPU2_SESSION_RHEA_DRAG_LEARN_MS (40).
    // Off by default since 2026-12-06 (the user: its overhead during drags); XPU2_SESSION_RHEA_DRAG_LEARN=1 brings it back.
    const bool rheaDragLearn = envOn("XPU2_SESSION_RHEA_DRAG_LEARN", false);
    const double rheaDragLearnMs = [] {
        const char* v = std::getenv("XPU2_SESSION_RHEA_DRAG_LEARN_MS");
        return v ? std::clamp(std::atof(v), 1.0, 5000.0) : 40.0;
    }();
    size_t rheaDragLearned = 0;
    unsigned rheaDragBursts = 0;
    // The most weight a cell keeps through an edit of materials (ObjectStore::forget): a pixel of 64 samples weighs 1.
    const double rheaKeptWeight = [] {
        const char* v = std::getenv("XPU2_SESSION_RHEA_KEPT_WEIGHT");
        return v ? std::clamp(std::atof(v), 0.0, 1e6) : 0.25;
    }();
    // Items moved by their transforms in this command (Scene::placementEdit), drawn as a camera move is: phase one from the
    // store through the CPU's scene as it now stands, ahead of the GPU, and XPU2 held through a drag. The warp alone would
    // leave the item where it was (it moves the last picture for the camera). XPU2_SESSION_RHEA_ITEM_MOVES=0: an edit, as
    // before (the last picture held until XPU2's frame fades in).
    auto rheaItemMoves = [&]() { return scene.placementEdit && envOn("XPU2_SESSION_RHEA_ITEM_MOVES", true); };
    auto rheaLearnDrag = [&]() {
        if (!rheaDragLearn || !rheaWanted || !scene.plan || !scene.plan->realtime || !scene.cpuScene || waiting() ||
            !rheaView.op.learnRaw || !rhea::unsupported(*scene.plan).empty() || scene.plan->motion.on)
            return;
        // Only what the store does not know (the user: "the learning burst must be in areas that are not learned"): the
        // step's picture's unknown and doubted pixels, as a pixel sample map; none: no burst.
        size_t unknown = 0;
        std::vector<unsigned> map = rheaView.unknownSamples(scene.plan->width, scene.plan->height, rheaAheadSpp, unknown);
        if (map.empty() || !unknown) return;
        // (A frame of its own begins the card's film anew: what the stopped one left there goes, or for a few pixels this waits.)
        if (rheaHarvestPlan && !rheaHarvestBurst && unknown * 100 < size_t(scene.plan->width) * scene.plan->height) return;
        rheaHarvestPlan.reset();
        auto p = std::make_shared<cpu::Plan>(*scene.plan);
        p->spp = rheaAheadSpp, p->adaptive = false, p->sampleBudget = 0;
        p->pixelSamples = std::move(map);
        p->fullSamples.clear();
        renderer.reset();  // the session's renderer is made again for its next frame (the release makes it)
        auto learnScene = std::make_unique<async::CpuScene>(p, std::move(*scene.cpuScene));
        const bool card = gpu && gpuUsable && gpuPlan;
        if (card) gpu->updateCamera(p);
        async::RenderResult x;
        bool byCommand = false;
        {
            auto r = std::make_unique<async::Renderer>(p, *learnScene, card ? gpu.get() : nullptr);
            async::RenderOptions o;
            o.threads = args.threads ? args.threads : multi::logicalProcessors();
            o.mode = card ? mode : 0;
            o.deviceChain = deviceChain, o.cellular = cellular, o.generationsCpu = generationsCpu, o.partial = partial;
            o.abandonOnCancel = true;
            const auto began = Clock::now();
            async::Watch w;
            w.stop = [&] {
                if (waiting()) return byCommand = true;
                return std::chrono::duration<double, std::milli>(Clock::now() - began).count() > rheaDragLearnMs;
            };
            w.previewSeconds = 1e9;
            o.watch = &w;
            x = r->render(o);
            if (x.cancelled && card) {
                rheaHarvestPlan = p;  // the launches' samples, into the store
                rheaHarvestBurst = true;
                if (byCommand) rheaAheadRenderer = std::move(r), rheaAheadCard = true;  // drained after the next phase one
                else drainGpu();                                                       // finished now (r let go below)
            }
        }
        if (!x.failed) {
            rheaView.learnBegin();
            rheaDragLearned += rheaView.learn(*p, x, learnScene.get(), rheaAheadDespeckle, rheaAheadCoarser, rheaStops, false);
        }
        scene.cpuScene = std::make_unique<async::CpuScene>(scene.plan, std::move(*learnScene));
        if (card && !rheaAheadCard) gpu->updateCamera(gpuPlan);
        if (rheaHarvestPlan && !byCommand) rheaHarvest();
        ++rheaDragBursts;
    };
    // A drag's pictures drawn here through the kit's display transform (a table, moonlightipr/session/display_lut.h: display.txt
    // in the session's folder names its file; empty: none, the kit wants the numbers) and handed over ready to draw. Converted
    // by the kit, each was seen 35 ms later, and the converter's threads took the processor from the next step
    // (2026-12-23, the user's Cobra). XPU2_SESSION_DISPLAY=0: as numbers.
    const bool displayHere = envOn("XPU2_SESSION_DISPLAY", true);
    DisplayTable displayTable;
    auto displayDrawn = [&]() -> bool {
        if (!displayHere || shared.image.films()) return false;  // (a film is made of the numbers, and drawn by itself)
        std::string path;
        {
            std::ifstream f(directory / "display.txt");
            std::getline(f, path);
        }
        while (!path.empty() && (path.back() == '\r' || path.back() == ' ')) path.pop_back();
        if (path.empty()) return false;
        if (displayTable.holds(path)) return true;
        std::ifstream in(fs::u8path(path), std::ios::binary);
        return displayTable.read(in, path);
    };
    // Rhea's phase one for a camera move before any of the GPU's work (the user's car, 2026-11-22: "a camera move in that
    // car scene takes about 2-3 seconds to update": the stopped frame's GPU launches, 0.25 to 1.3 s there, had come first,
    // then the GPU's new camera, and only then the picture). From the CPU's scene and the surfaces' colours alone, in the
    // view the kit shows where it is the beauty or the denoised beauty: shown as it is (the surfaces' colours are smooth;
    // the denoiser is the GPU's), and in the denoised view the picture later fades start from. False: not shown here.
    // atOnce: drawn in one go, as a drag's step is (rheaAtOnce).
    std::vector<std::uint8_t> rheaPainted;  // a drag's picture as it goes to the screen, painted while it is drawn
    auto rheaEarlyPhaseOne = [&](bool atOnce) -> bool {
        scene.takeCpu();
        if (!useShared || !scene.plan || !scene.cpuScene) return false;
        rheaReadDraft();
        std::string key = "beauty", selected;
        {
            std::ifstream view(directory / "view.txt");
            if (std::getline(view, selected) && !selected.empty()) key = selected;
        }
        if (key != "beauty" && key != "denoised_beauty") return false;
        {
            std::lock_guard<std::mutex> lock(sharedMutex);
            shared.through(scene.plan.get());
        }
        const U32 w = scene.plan->width, h = scene.plan->height;
        const size_t n = size_t(w) * h;
        double handSeconds = 0;  // the pictures' hand-over
        const bool drawn = rheaDragStep && displayDrawn();
        const auto rowsOf = [w](const async::RenderResult& r) {
            return [&r, w](unsigned y, float* to) {
                const float* from = &r.rgba[size_t(y) * w * 4];
                for (unsigned x = 0; x < w; ++x, from += 4, to += 3)
                    for (int c = 0; c < 3; ++c) to[c] = std::isfinite(from[c]) ? from[c] : 0.0f;
            };
        };
        auto show = [&](const async::RenderResult& r) {
            if (r.rgba.size() != n * 4) return;
            const auto handing = std::chrono::steady_clock::now();
            std::lock_guard<std::mutex> lock(sharedMutex);
            if (rheaFadeIn) {  // from the picture on screen, at phase one's first picture
                rheaFadeIn = false;
                if (shared.begin(key, w, h, rheaFadeSeconds, sharedMutex))
                    std::printf("MoonRay XPU2: Rhea: phase one fades in over the picture on screen (%.2f s)\n", rheaFadeSeconds);
            }
            const bool straight = drawn && !shared.fading();
            if (!straight) rheaView.layDepths();  // (its colours, where only the drawing has them yet)
            const float* colours = rheaView.drawnColours();
            if (straight)
                shared.publishDrawn(id, key, w, h, colours ? colours : r.rgba.data(), displayTable, sharedMutex, colours ? 3 : 4,
                                    rheaView.away ? rheaView.objectWarp.drawnOnCard : colours && rheaView.objectWarp.painted ? rheaPainted.data() : nullptr);
            else if (rheaShowLate) shared.publishSoon(id, key, w, h, rowsOf(r), sharedMutex);
            else shared.publishRows(id, key, w, h, rowsOf(r));
            if (!rheaDragStep && ModoLivePicture::own().beside() && displayDrawn()) shared.showBeside(key, w, h, rowsOf(r), displayTable);
            handSeconds += std::chrono::duration<double>(std::chrono::steady_clock::now() - handing).count();
        };
        auto ready = [&] {
            std::lock_guard<std::mutex> lock(sharedMutex);
            return shared.ready();
        };
        const auto began = std::chrono::steady_clock::now();
        rhea::stepLaps()("its table read");
        rheaView.traceScene = scene.cpuScene.get();
        unsigned stage = 0;
        bool shownStage = false;
        // A drag's step shows its coarse picture and its finished one, not the rings between (each one the kit's to read
        // and draw while the drag goes on). XPU2_SESSION_RHEA_DRAG_RINGS=1: the rings too.
        const bool ringsShown = !(rheaDragStep || atOnce) || envOn("XPU2_SESSION_RHEA_DRAG_RINGS", false);
        rheaView.onStage = [&](const async::RenderResult& picture) {
            ++stage;
            if ((stage == 1 || ringsShown) && ready()) {  // a ring's picture the kit has no room for yet is left out
                show(picture);
                rheaView.publishedWarp();
                shownStage = true;
            }
            return (rheaDragStep && rheaDragFinish) || !waiting();  // the next message come: stopped where it is (not a drag's step)
        };
        rheaUseCard(true);
        // Its rings unseen, a drag's step draws the fine grid as one ring: one fill and one picture pass, not three.
        const unsigned ringsWas = rheaView.op.objectRings;
        if (!ringsShown) rheaView.op.objectRings = 1;
        rheaView.objectWarp.op.stepHalf = rheaDragStep && rheaStepHalf ? 1 : 0;
        rheaView.depthsLater = rheaDragStep;
        // (The denoised view keeps the picture to fade from, below.) XPU2_SESSION_RHEA_COLOURS_LATER=0: laid out at each step.
        static const bool coloursLate = envOn("XPU2_SESSION_RHEA_COLOURS_LATER", true);
        rheaView.coloursLater = coloursLate && drawn && key == "beauty";
        // And its pixels put through the display transform as soon as their colours stand, while the card is at the light of others: 7 ms at
        // 1920 x 1080 once all was done. XPU2_SESSION_RHEA_PAINT=0: then.
        static const bool paints = envOn("XPU2_SESSION_RHEA_PAINT", true);
        if (paints && rheaView.coloursLater && !shared.hazes()) {
            rheaPainted.resize(n * 4);
            rheaView.objectWarp.paint = [&](const float* rgb, unsigned x, unsigned y, unsigned count) {
                displayTable.row(rgb, 3, count, &rheaPainted[((size_t(h) - 1 - y) * w + x) * 4]);
            };
            rheaView.objectWarp.cardTable = {displayTable.colors(), displayTable.size(), displayTable.shaper(), displayTable.across() * float(displayTable.size() - 1), displayTable.number()};
        }
        rhea::stepLaps()("looks read");
        const async::RenderResult* first = rheaView.warpTo(*scene.plan);
        rheaView.depthsLater = rheaView.coloursLater = false;
        rheaView.objectWarp.paint = nullptr, rheaView.objectWarp.cardTable = {};
        rheaView.objectWarp.op.stepHalf = 0;
        rheaView.op.objectRings = ringsWas;
        rheaView.onStage = nullptr, rheaView.traceScene = nullptr;
        rheaUseCard(false);
        if (!first) return false;
        if (shownStage && !rheaShowLate) {
            const auto until = std::chrono::steady_clock::now() + std::chrono::milliseconds(50);
            while (!ready() && std::chrono::steady_clock::now() < until) std::this_thread::sleep_for(std::chrono::milliseconds(1));
        }
        show(*first);
        rheaView.publishedWarp();
        rhea::stepLaps()("handed over");
        if (key == "denoised_beauty" && first->rgba.size() == n * 4) {
            std::lock_guard<std::mutex> lock(denoisedMutex);
            lastDenoised.rgb.resize(n * 3);
            FadingShared::rows(w, h, lastDenoised.rgb.data(), rowsOf(*first));
            lastDenoised.w = w, lastDenoised.h = h, lastDenoised.id = id, lastDenoised.ready = true;
        }
        rheaPhaseOneDone = rheaView.warpComplete();
        rheaStagesShown = rheaPhaseOneDone ? stage + 1 : stage;
        const rhea::ObjectWarp& ow = rheaView.objectWarp;
        std::printf("MoonRay XPU2: Rhea: the camera's picture ahead of the GPU in %.3f s (first picture %.3f s, %u pictures, %zu rays, "
                    "%zu of them on the graphics card in %.1f ms, %.0f%% of them unknown to the store%s; coarse rays %.1f ms, rings' rays %.1f ms; "
                    "rays made %.1f ms, shaded %.1f ms, fills %.1f ms; coarse picture %.1f ms, rings' pictures %.1f ms, FXAA %.1f ms, shown %.1f ms; "
                    "%zu fine nodes interpolated, chosen in %.1f ms)\n",
                    std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count(), ow.firstSeconds, ow.stages, ow.rays,
                    ow.cardRays, ow.cardSeconds * 1e3, ow.unknown * 100.0, rheaDragStep ? "; a drag's step" : "", ow.coarseRaySeconds * 1e3,
                    ow.ringRaySeconds * 1e3, ow.rowsSeconds * 1e3, ow.shadeSeconds * 1e3, ow.fillSeconds * 1e3, ow.coarsePictureSeconds * 1e3,
                    ow.ringPictureSeconds * 1e3, ow.fxaaSeconds * 1e3, ow.stageSeconds * 1e3, ow.interpolated, ow.adaptSeconds * 1e3);
        // What of the view the store knew (the radiance cache's measure, rhea/rhea_cache.h): its own colours, the first look's
        // (the store empty), and none.
        std::printf("MoonRay XPU2: Rhea: phase one's view: %.1f%% from the store, %.1f%% first look, %.1f%% unknown (%zu cells; "
                    "%.1f%% of lookups found only coarse cells, %.1f sizes up)\n",
                    std::max(0.0, 1.0 - ow.unknown - ow.firstLooks) * 100.0, ow.firstLooks * 100.0, ow.unknown * 100.0, rheaView.store.cells(),
                    ow.coarseOnly * 100.0, ow.coarseUp);
        // (Short, the harness keeps 400 characters a line.)
        std::printf("MoonRay XPU2: Rhea: phase one %.1f ms: coarse picture %.1f ms, %zu rays, %zu fine nodes interpolated (chosen in %.1f ms), "
                    "shaded %.1f ms, fills %.1f ms, finished picture %.1f ms, FXAA %.1f ms, shown %.1f ms; converted %.1f ms, handed over %.1f ms\n",
                    ow.seconds * 1e3, ow.coarsePictureSeconds * 1e3, ow.rays, ow.interpolated, ow.adaptSeconds * 1e3, ow.shadeSeconds * 1e3,
                    ow.fillSeconds * 1e3, ow.ringPictureSeconds * 1e3, ow.fxaaSeconds * 1e3, ow.stageSeconds * 1e3, rheaView.convertSeconds * 1e3,
                    handSeconds * 1e3);
        std::printf("MoonRay XPU2: Rhea: phase one's parts: coarse %.1f ms, fine %.1f ms (light put together %.1f ms), detail pixels %zu in %.1f ms "
                    "(chosen in %.1f, the picture beside them in %.1f; %zu shaded, %zu from those beside them), outlines %zu pixels in %.1f ms (found in %.1f, traced in %.1f, %zu rays shaded); every %u pixels\n",
                    (ow.coarseRaySeconds + ow.coarsePictureSeconds) * 1e3, ow.ringRaySeconds * 1e3, ow.lightGridSeconds * 1e3, ow.edgeRays, ow.edgeShadeSeconds * 1e3,
                    ow.chosenSeconds * 1e3, ow.besideSeconds * 1e3, ow.stepShaded, ow.stepTaken, ow.covered, ow.coverSeconds * 1e3, ow.coverFindSeconds * 1e3, ow.coverTraceSeconds * 1e3, ow.coverShaded, ow.stride);
        if (ow.op.light && ow.lightCalls)
            std::printf("MoonRay XPU2: Rhea: phase one's light on the %s: %zu points in %zu calls, %.1f ms%s; a point %.1f rays and %.1f materials, the "
                        "longest %u rays a call (%zu texture tiles asked for so far)\n",
                        ow.op.lightCore ? "processor, by the card's source" : "graphics card", ow.lightPoints, ow.lightCalls, ow.lightSeconds * 1e3,
                        gpu && !ow.op.lightCore ? gpu->rheaLightTimes().c_str() : "", double(ow.lightRays) / double(ow.lightPoints),
                        double(ow.lightMatters) / double(ow.lightPoints), unsigned(ow.lightLongest / ow.lightCalls), gpu ? gpu->rheaLightTiles() : size_t(0));
        if (ow.answersTaken || ow.nearMoved)
            std::printf("MoonRay XPU2: Rhea: phase one's light: %zu points more stand from the step before (%u nodes near what moved)\n", ow.answersTaken, ow.nearMoved);
        if (ow.op.light)
            std::printf("MoonRay XPU2: Rhea: phase one's threads: materials %.0f ms, reflections %.0f ms (%lld rays), lights %.0f ms (%lld rays); "
                        "environment blurred %zu times, last %.0f ms; %u of %u materials without maps looked up by their angle (worked out in %.0f ms)\n",
                        double(ow.matterNs.load()) * 1e-6, double(ow.meetsNs.load()) * 1e-6, ow.meetsRays.load(), double(ow.glintsNs.load()) * 1e-6, ow.glintsRays.load(),
                        ow.roughSky.made, ow.roughSky.seconds * 1e3, ow.angles.count(), ow.angles.asked, ow.angles.seconds * 1e3);
        if (const auto& sun = ow.roughSky.sun(); ow.op.light && sun.half > 0)
            std::printf("MoonRay XPU2: Rhea: a sun in the environment, %.2f degrees across, toward %.3f %.3f %.3f, gives %.3f %.3f %.3f\n",
                        double(sun.half) * 114.592, double(sun.way[0]), double(sun.way[1]), double(sun.way[2]), double(sun.light[0]), double(sun.light[1]), double(sun.light[2]));
        if (rheaCardStore)
            std::printf("MoonRay XPU2: Rhea: phase one's lookups on the card: %zu of %zu rays (store sent %.2f MB, %.1f ms with the view)\n",
                        ow.cardLooked, ow.rays, rheaCardSent / 1048576.0, rheaCardSyncSeconds * 1e3);
        if (ow.op.smooth)
            std::printf("MoonRay XPU2: Rhea: phase one's light smoothed in %.2f ms (%s); samples filtered in %.1f ms since the session began\n",
                        ow.smoothSeconds * 1e3, ow.smoothedOnCard ? "on the graphics card" : "on the CPU", rheaView.filterSeconds * 1e3);
        std::fflush(stdout);
        return true;
    };
    // The full plan being made behind a coarse first pass. It outlives a frame: a camera moved meanwhile is followed on the
    // coarse geometry (Scene's camera path) while it goes on, where the view used to stand still until it was done (8 to 15 s
    // on a heavy scene). Anything else that prepares the scene waits for it first (it reads the canonical copy).
    struct RefineJob {
        std::thread thread;
        std::atomic<bool> ready{false};
        std::pair<cpu::PlanView, std::unique_ptr<async::CpuScene>> full;
        std::exception_ptr failed;
        Clock::time_point began = Clock::now();
        // Visibility first (visibility_first.h): the geometries the camera sees (null: the full plan straight away), a
        // plan with them at full detail and the rest stand-ins (stage, taken by takeStage while the full plan is made),
        // and the stand-ins a moved camera came to see (promote, at full detail in the next such plan). Under lock.
        std::mutex lock;
        std::shared_ptr<const std::set<std::string>> fullDetail;
        std::set<std::string> promote;
        std::pair<cpu::PlanView, std::unique_ptr<async::CpuScene>> stage;
        std::atomic<bool> stageReady{false}, fullBegun{false};
        unsigned stages = 0;
        size_t stageStandIns = 0;
        double stageSeconds = 0;
        // Abandoned (the session's quit, a scene loaded anew, a texture overflow's new start): the preparation ends before
        // its next geometry (cpu::Limits::cancel), a tessellation under way on xpu2_geom's thread let finish, so that no
        // MoonRay call is left in the middle; quitting used to wait for the whole full plan (seconds on a heavy scene).
        // takeRefined joins it without this: the full plan is wanted there.
        std::shared_ptr<std::atomic<bool>> cancel = std::make_shared<std::atomic<bool>>(false);
        ~RefineJob() {
            if (thread.joinable()) {
                const auto from = Clock::now();
                const bool unfinished = !ready.load();
                cancel->store(true);
                thread.join();
                if (unfinished)
                    std::printf("MoonRay XPU2: the full geometry behind the coarse first pass abandoned (%.0f ms to stop)\n",
                                std::chrono::duration<double>(Clock::now() - from).count() * 1e3);
                std::fflush(stdout);
            }
        }
    };
    std::unique_ptr<RefineJob> refining;
    // A visible-first plan taken in (still the coarse pass's: its samples pictures alone), the view as it now is where the
    // camera moved since the coarse plan's frame (the full plan takes that move too: coarseCamera stays). The renderer
    // holding the plan before's CPU scene is gone by now.
    auto takeStage = [&]() -> bool {
        std::pair<cpu::PlanView, std::unique_ptr<async::CpuScene>> st;
        {
            std::lock_guard<std::mutex> hold(refining->lock);
            st = std::move(refining->stage);
            refining->stageReady = false;
        }
        if (!st.first || !st.second) return false;
        if (scene.coarseCamera) {
            auto moved = std::make_shared<cpu::Plan>(*st.first);
            std::string refused;
            if (cpu::updateCamera(*moved, *scene.source, &refused)) {
                cpu::lensRays(*moved, scene.plainLens);
                moved->aovs = scene.plan->aovs;
                st.second = std::make_unique<async::CpuScene>(moved, std::move(*st.second));
                st.first = moved;
            } else {
                std::printf("MoonRay XPU2: the visible-first plan cannot take the camera moved meanwhile: %s\n", refused.c_str());
            }
        }
        scene.plan = st.first;
        scene.cpuScene = std::move(st.second);
        scene.prepareDisplayFilters();
        return true;
    };
    // The full plan taken in, the view as it now is where the camera moved since its frame. The renderer holding the coarse
    // CPU scene is gone by now.
    auto takeRefined = [&] {
        refining->thread.join();
        if (refining->failed) {
            auto failed = refining->failed;
            refining.reset();
            scene.coarse = false;
            std::rethrow_exception(failed);
        }
        auto full = std::move(refining->full);
        if (scene.coarseCamera) {
            scene.coarseCamera = false;
            auto moved = std::make_shared<cpu::Plan>(*full.first);
            std::string refused;
            if (cpu::updateCamera(*moved, *scene.source, &refused)) {
                cpu::lensRays(*moved, scene.plainLens);
                moved->aovs = scene.plan->aovs;  // their files' names as the last edit left them
                full.second = std::make_unique<async::CpuScene>(moved, std::move(*full.second));
                full.first = moved;
            } else {
                std::printf("MoonRay XPU2: the full plan cannot take the camera moved meanwhile: %s\n", refused.c_str());
            }
        }
        refining.reset();
        scene.coarse = false;
        scene.plan = full.first;
        scene.keepBase(scene.plan);
        scene.cpuScene = std::move(full.second);
        scene.prepareDisplayFilters();
    };
    // The full plan begun behind a coarse first pass (RefineJob), as soon as the coarse plan is on screen: its first
    // frame, or a drag's step that holds XPU2 back (the drag used to keep it waiting till the release).
    auto startRefining = [&] {
        refining = std::make_unique<RefineJob>();
        // Visibility first: what the camera sees on the coarse geometry, at full detail before the rest.
        if (visibility::on() && scene.cpuScene && scene.cpuScene->plan) {
            const visibility::Seen seen = visibility::seen(*scene.cpuScene->plan, *scene.cpuScene, &scene.plan->camera);
            std::printf("MoonRay XPU2: visibility first: %zu of %zu stand-in geometries in view (%zu rays, %zu hits, %zu behind see-through surfaces, %.1f ms)%s\n",
                        seen.standInsSeen.size(), seen.standIns.size(), seen.rays, seen.hits, seen.behind, seen.seconds * 1e3,
                        seen.worth() ? "; those at full detail first" : "; the full plan straight away");
            std::fflush(stdout);
            if (seen.worth()) refining->fullDetail = seen.geometries;
        }
        const rdl::SceneContext& replica = scene.canonical->replica();
        refining->thread = std::thread([job = refining.get(), &replica, frame = scene.frameHeld, coarsePlan = scene.plan] {
            try {
                cpu::PlanView from = coarsePlan;
                std::shared_ptr<const std::set<std::string>> detail;
                {
                    std::lock_guard<std::mutex> hold(job->lock);
                    detail = job->fullDetail;
                }
                // The visible geometry's plans (one, and one more for each camera move that came to see more).
                while (detail) {
                    auto made = Scene::refine(replica, frame, from, detail, job->cancel);
                    from = made.first;
                    std::shared_ptr<std::set<std::string>> more;
                    {
                        std::lock_guard<std::mutex> hold(job->lock);
                        job->stageStandIns = made.first->coarsened;
                        job->stageSeconds = std::chrono::duration<double>(Clock::now() - job->began).count();
                        ++job->stages;
                        job->stage = std::move(made);
                        job->stageReady = true;
                        for (const auto& g : job->promote)
                            if (!detail->count(g)) {
                                if (!more) more = std::make_shared<std::set<std::string>>(*detail);
                                more->insert(g);
                            }
                        job->promote.clear();
                    }
                    if (!job->stageStandIns) break;  // nothing left a stand-in: the full plan takes it all over
                    detail = more;
                }
                job->fullBegun = true;
                job->full = Scene::refine(replica, frame, from, nullptr, job->cancel);
            } catch (...) {
                job->failed = std::current_exception();
            }
            job->ready = true;
        });
    };
    // The camera moved since the visible-first plans were begun: the stand-ins it now sees go before the rest (promoted).
    auto promoteSeen = [&] {
        if (!refining || !refining->fullDetail || refining->fullBegun.load() || !scene.coarseCamera || !scene.cpuScene || !scene.cpuScene->plan) return;
        // The camera moved: what it now sees of the stand-ins goes before the rest (promoted).
        const visibility::Seen seen = visibility::seen(*scene.cpuScene->plan, *scene.cpuScene, &scene.plan->camera);
        std::lock_guard<std::mutex> hold(refining->lock);
        size_t added = 0;
        for (const auto& g : seen.standInsSeen)
            if (!refining->fullDetail->count(g) && refining->promote.insert(g).second) ++added;
        if (added)
            std::printf("MoonRay XPU2: visibility first: the moved camera sees %zu more stand-in geometries, next at full detail\n", added);
    };
    scene.beforeFullPreparation = [&] {
        if (refining) takeRefined();
    };
    // The GPU lane, the first chosen graphics card's, then the others' following it (multi_device.h), made by this thread,
    // the one that feeds them. Empty once made; else why it cannot be, nothing made, for the scene to fall back with.
    // Throws where making it failed.
    auto makeLane = [&]() -> std::string {
        const Programs p = programs(folder);
        if (!fs::exists(shaderMark(p)))
            return "XPU2's GPU programs are not compiled yet: System > Preferences > MoonRay > XPU2 > "
                   "Device Management > Compile XPU2 Shaders (about an hour, once)";
        // The chosen cards whose kind the programs were compiled for: one of a kind not compiled for (a card
        // added since) is left out, said, and would otherwise compile for an hour here.
        std::vector<int> cards;
        {
            const std::set<std::string> held = compiledKinds(shaderMark(p));
            std::string left;
            for (int card : multi::cardOrdinals(gpu::cardCount())) {
                if (!gpu::supported(card)) continue;  // too old for XPU2's programs: left out
                if (held.count(cardKind(card))) cards.push_back(card);
                else left += (left.empty() ? "" : ", ") + cardKind(card);
            }
            if (cards.empty())
                return "XPU2's GPU programs are not compiled for " + left + ": System > Preferences > MoonRay > XPU2 > "
                       "Device Management > Compile XPU2 Shaders";
            if (!left.empty())
                std::printf("MoonRay XPU2: left out, its shaders not compiled (Compile XPU2 Shaders): %s\n", left.c_str());
        }
        // Taken from XPU2's shader cache in a second or two. That cache emptied (cleared, or cleaned away), they would
        // compile for an hour here: past a minute the session leaves the scene to MoonRay. (OptiX's shared cache, used
        // before 0.6.4, let them go when other programs filled it: async::optixCacheFolder.)
        const auto made = Clock::now();
        std::mutex loadedMutex;
        std::condition_variable loadedNow;  // told at once: a guard that looked every 0.1 s was waited for as long at every start
        bool loaded = false;
        const auto guardDone = [&] {
            {
                std::lock_guard<std::mutex> lock(loadedMutex);
                loaded = true;
            }
            loadedNow.notify_one();
        };
        std::thread guard([&] {
            std::unique_lock<std::mutex> lock(loadedMutex);
            if (loadedNow.wait_for(lock, std::chrono::seconds(60), [&] { return loaded; })) return;
            std::error_code gone;
            fs::remove(shaderMark(p), gone);
            fallback("XPU2's shader cache no longer holds its GPU programs (" + async::optixCacheFolder() +
                     " cleared?): Compile XPU2 Shaders again");
            std::fflush(stdout);
            TerminateProcess(GetCurrentProcess(), 0);
        });
        try {
            gpu = gpuLane(p, {}, cards[0]);
            if (rheaWanted && rheaView.op.light) gpu->rheaLightReady();  // its light's program, made ready ahead
            if (rheaWanted) gpu->besideReady();  // Rhea's launches beside XPU2's (async_gpu.h Beside), made ready ahead
            if (rheaWanted && rheaView.op.light) async::StepCard::of(*gpu).ready();  // and the kernels that draw its drags
            gpu->rheaFills = [](size_t n, const std::function<void(size_t)>& fill) { rhea::parallel(8, n, fill); };
            rheaView.fetch = [&](const std::function<void(const float*, size_t)>& take) {
                if (!gpu || !gpuUsable) return false;
                gpu->use();
                return async::StepCard::of(*gpu).home(take);
            };
            gpu->stacksReady();  // after every program above
            for (size_t k = 1; k < cards.size(); ++k) {
                try {
                    auto next = gpuLane(p, {}, cards[k], int(k));
                    next->stacksReady();
                    gpu->follow(std::move(next));
                    std::printf("MoonRay XPU2: graphics card %d (lane %zu) renders with the first%s\n", cards[k], k,
                                cards[k] == cards[0] ? " (simulated, XPU2_SIMULATE_CARDS)" : "");
                    if (gpu->followers().back()->node() >= 0)
                        std::printf("MoonRay XPU2: graphics card %d (lane %zu) near node %d\n", cards[k], k, gpu->followers().back()->node());
                } catch (const std::exception& e) {
                    gpu->use();
                    std::printf("MoonRay XPU2: graphics card %d left out: %s\n", cards[k], e.what());
                }
            }
            if (multi::spread())
                std::printf("MoonRay XPU2: %zu processor groups, %u logical processors%s\n", multi::groups().size(),
                            multi::logicalProcessors(), multi::simulated("XPU2_SIMULATE_GROUPS") > 1 ? " (simulated, XPU2_SIMULATE_GROUPS)" : "");
            if (multi::numa())
                std::printf("MoonRay XPU2: %zu NUMA nodes, the first graphics card near node %d%s\n", multi::nodes().size(), gpu->node(),
                            multi::simulated("XPU2_SIMULATE_NODES") > 1 ? " (simulated, XPU2_SIMULATE_NODES)" : "");
        } catch (...) {
            guardDone();
            guard.join();
            throw;
        }
        guardDone();
        guard.join();
        std::printf("MoonRay XPU2: GPU programs loaded from the cache in %.2f s\n", std::chrono::duration<double>(Clock::now() - made).count());
        std::printf("MoonRay XPU2: memory with the GPU lane made: %s\n", memoryText().c_str());
        return {};
    };
    try {
        scene.load(args.scenes);
        scene.readTextureNeeds();
        scene.readPosed();
    } catch (const std::exception& e) {
        fallback(std::string("the scene did not load: ") + e.what());
        return 0;
    }
    rhea::stepLaps().on = envOn("XPU2_SESSION_STEP_LAPS", false);
    // Such a drag is over (still), or none is to be: the light the store has of what moved goes, and the rest counts for less beside what XPU2 finds from
    // here on, as after Render Booleans' edit.
    const auto stillLets = [&] {
        rheaView.objectWarp.standing = rhea::ObjectWarp::Standing{}, rheaView.objectWarp.under = {};
        if (gpu) gpu->use(), async::StepCard::of(*gpu).letUnder();
    };
    const auto stillOver = [&] {
        if (!std::exchange(still.on, false)) return;
        stillLets();
        const auto began = Clock::now();
        if (std::exchange(still.lamps, false)) {
            // (Lamps: the light learned goes apart with the lamps it was learned under, and stands, but for what they changed of it, until XPU2 has been
            // over the view again.)
            const auto was = std::exchange(still.was, nullptr);
            const std::shared_ptr<const rhea::ObjectStore> light = rheaPutBy(true);
            rheaView.learnAnew();
            const bool stands = light && was && scene.plan && rheaView.lampsChanged(light, was, *scene.plan);
            if (stands && gpu && gpuUsable) gpu->use(), gpu->rheaStands(rheaView.objectWarp.standing.made);
            std::printf("MoonRay XPU2: Rhea: the lamp that was pulled is let go: %s (%.1f ms)\n",
                        stands ? "the light learned before stands, but for its own" : "the light is learned anew",
                        std::chrono::duration<double>(Clock::now() - began).count() * 1e3);
            return;
        }
        rheaView.store.forget(still.rigid, rheaKeptWeight, true);
        std::printf("MoonRay XPU2: Rhea: what was pulled is let go: %zu of the store's cells stay (%.1f ms)\n", rheaView.store.cells(),
                    std::chrono::duration<double>(Clock::now() - began).count() * 1e3);
    };
    // Rhea's view of a scene as the card has it, as a drag's step is drawn, for what is kept of it: nobody is shown it. gives: to whatever is asked for
    // meanwhile. (In launches of 50 ms or so, for Modo's own views to be drawn between them: one of a car's whole at 3840 x 2160 took 0.45 s.)
    constexpr size_t ViewPiece = size_t(1) << 18;
    const auto drawnUnseen = [&](const cpu::Plan& p, bool gives) -> bool {
        rhea::ObjectWarp& ow = rheaView.objectWarp;
        rheaView.traceScene = scene.cpuScene.get(), rheaView.onStage = nullptr;
        rheaUseCard(true);
        const unsigned ringsWas = std::exchange(rheaView.op.objectRings, 1u);
        ow.op.stepHalf = rheaStepHalf ? 1 : 0;
        ow.inPieces = ViewPiece, ow.leavesOff = gives ? std::function<bool()>(waiting) : std::function<bool()>();
        const bool drawn = rheaView.viewForCard(p);
        ow.inPieces = 0, ow.leavesOff = nullptr;
        ow.op.stepHalf = 0, rheaView.op.objectRings = ringsWas;
        rheaUseCard(false), rheaView.traceScene = nullptr;
        gpu->use();
        return drawn;
    };
    // Whether the picture may stand through a pull that comes now.
    const auto stillMay = [&]() -> bool {
        const cpu::Plan& p = *scene.plan;
        // (Depth of field: of a lens whose plane of focus stands square to the view, as far as the blur of a thing is told by how deep that lies.)
        const surface::Camera& lens = p.camera;
        const bool blurs = lens.dof != 0, told = (lens.type == surface::CameraPerspective && lens.focusDistance > 0 && lens.focusNormal.z > 0.9999f && rheaStaysBlurred);
        if (!gpu || !gpuUsable || gpuPlan != scene.plan || !rheaView.op.light || !rheaCardStore || !rheaCardHits || rheaView.store.empty() || !scene.cpuScene ||
            (blurs && !told) || p.motion.on || !rhea::unsupported(p).empty() || !gpu->rheaLightReady())
            return false;
        {
            std::string looked;
            std::ifstream view(directory / "view.txt");
            if (std::getline(view, looked) && !looked.empty() && looked != "beauty") return false;
        }
        // (A lamp was pulled before this: the light from before that stands until the store has learned of the lamp where it is.)
        return !(rheaView.stood && (rheaCold || rheaView.taught < rheaStandsFrom));
    };
    // It is on: what is pulled is told of from here on.
    const auto stillIs = [&](bool lamps) {
        const cpu::Plan& p = *scene.plan;
        rheaView.objectWarp.standing = still.standing, rheaView.objectWarp.under = still.under;
        still.on = true, still.rigid.clear(), still.lamps = lamps, still.was = scene.plan, still.ahead = nullptr, still.cuts = false;
        if (!unfinished.known) unfinished.known = unfinished.rest = true, unfinished.tiles.assign(size_t((p.width + 7) / 8) * ((p.height + 7) / 8), 0);
    };
    // The picture on the screen laid under that view, on the card: again where it is another by now. False: it cannot be.
    const auto stillUnder = [&]() -> bool {
        const cpu::Plan& p = *scene.plan;
        const async::RenderResult* const screen = rheaView.onScreen(p);
        if (!screen) return false;
        if (still.screen == rheaView.screens) return true;
        gpu->use();
        if (!async::StepCard::of(*gpu).putUnder(screen->rgba.data(), still.under.number, p.width, p.height)) return false;
        still.screen = rheaView.screens;
        return true;
    };
    // It begins: the scene is still as it was, and the card has it. False: this drag is drawn as others are. ahead: nothing is pulled yet (stillAhead).
    const auto stillBegins = [&](bool lamps, bool ahead = false, bool gives = false) -> bool {
        scene.takeCpu();
        const cpu::Plan& p = *scene.plan;
        if ((!ahead && !rheaView.onScreen(p)) || !stillMay()) return false;
        const surface::Camera& lens = p.camera;
        const bool blurs = lens.dof != 0;
        rheaView.standsNot();
        const auto began = Clock::now();
        drainGpu();
        rhea::ObjectWarp& ow = rheaView.objectWarp;
        ow.standing = rhea::ObjectWarp::Standing{}, ow.standing.here = true;
        ow.under = {}, ow.under.number = ++still.number, ow.under.first = true, ow.trails = rheaTrails;
        ow.under.meshes = unsigned(p.meshes.size());
        ow.under.blur = blurs ? lens.lensRadius : 0.0f, ow.under.sharp = blurs ? 1.0f / lens.focusDistance : 0.0f;
        still.begins = true;
        const bool drawn = drawnUnseen(p, gives);
        still.begins = false;
        if (!drawn || !gpu->keepBefore()) return still.ahead = nullptr, stillLets(), false;
        ow.under.first = false;
        still.standing = ow.standing, still.under = ow.under, still.screen = 0, still.light = rheaCardLight;
        ow.standing = {}, ow.under = {};
        if (ahead) still.ahead = scene.plan;
        else if (!stillUnder()) return stillLets(), false;
        else stillIs(lamps);
        std::printf("MoonRay XPU2: Rhea: the picture stands while %s: the view as it was drawn in %.1f ms (%u ways its light comes, room for %u)\n",
                    ahead ? "something may be pulled" : "this is pulled", std::chrono::duration<double>(Clock::now() - began).count() * 1e3, rheaView.objectWarp.legs,
                    rheaView.objectWarp.legsMost);
        return true;
    };
    // Whether that view is there, and of the light as the card has it: what differs between it and a step is to be the scene's, and not the store's.
    const auto stillThere = [&] { return still.ahead && still.ahead == scene.plan && still.light == rheaCardLight; };
    // The mouse went down where something may be pulled. The view as it is is drawn for that now, while the hand is on its way, and the pull's first step has
    // only its own to draw: that took twice as long as those after it (DESIGN.md 75). Whatever else comes, it is let go of.
    // quiet: nobody has pressed anything yet. It is drawn once something that was pulled is let go of, before XPU2 goes on, and once all is done (readyAtRest).
    const auto stillAhead = [&](bool quiet = false) {
        if (!(quiet ? rheaViewEarly : rheaViewAhead) || !rheaStays || !rheaWanted || still.on || part.on || scene.changed || !scene.plan || !scene.plan->realtime) return;
        if (quiet && !stillThere() && !rheaCardLeft.empty()) rheaSendStore(&rheaStops);  // (what is left of the light to be sent would make it another in a moment)
        if (!stillThere()) stillBegins(false, true, quiet);
        if (!quiet && stillThere()) stillUnder();  // (the picture as it is now, which the first step would have to bring)
        std::fflush(stdout);
    };
    // The same for a Render Boolean, or for what one cuts: its steps take the light of every place that shows what it showed from the step before (DESIGN.md 66),
    // and the first had none to take it from. So the view as it is is drawn with its light kept, which was half of that step.
    const auto cutsAhead = [&](bool quiet = false) {
        rhea::ObjectWarp& ow = rheaView.objectWarp;
        if (!(quiet ? rheaViewEarly : rheaViewAhead) || !rheaWanted || still.on || part.on || scene.changed || !scene.plan || !scene.plan->realtime || ow.answersKept() || rheaView.movedSince(*scene.plan) ||
            !envOn("XPU2_SESSION_RHEA_KEEP_ANSWERS", true) || !stillMay())
            return;
        const auto began = Clock::now();
        scene.takeCpu();
        drainGpu();
        ow.keepsAnswers = 1;
        const bool drawn = drawnUnseen(*scene.plan, quiet);
        if (!drawn) ow.letGoAnswers();
        std::printf("MoonRay XPU2: Rhea: a cut may be pulled: the view as it is %s in %.1f ms\n", drawn ? "drawn, its light kept," : "not drawn,",
                    std::chrono::duration<double>(Clock::now() - began).count() * 1e3);
        std::fflush(stdout);
    };
    const auto stillAheadGone = [&] {
        if (std::exchange(still.ahead, nullptr)) stillLets();
    };
    // All is done, and its picture shown: what the first step of a pull would need is made ready now, of the kind that was pulled last. So a hand
    // that moves at once finds it too, and one of a scene whose view takes half a second.
    const auto readyAtRest = [&] { still.cuts ? cutsAhead(true) : stillAhead(true); };
    // A frame goes on for 15 s, a heavy scene's for 30 to 50, and most pulls come in one that has not ended. Where the store knows more than such a frame teaches
    // it, that view is drawn before the frame begins, for the card's copy of its light will not be another till the end (stillThere, rheaStoreAhead).
    const auto viewKnown = [&] { return frameTeaches > 0 && rheaCardTaught >= frameTeaches; };
    // Whether a pull may come, for which the frame under way leaves off: it is drawn for at once then (pullAwaited), and the frame goes on where none does.
    const auto pullHeard = [&]() -> bool {
        if (pullStops && !pullAsked)
            if (const int comes = pullComes())
                // (What reads the session's own state is for its own thread. Another only takes note: that is looked at before anything is drawn.)
                if (std::this_thread::get_id() != sessionThread || (!still.on && stillMay())) pullAsked = comes;
        return pullAsked != NothingPulled;
    };
    pullStopsIt = [&] { return pullHeard(); };
    const auto pullMayStop = [&] { return rheaViewAhead && rheaStays && rheaWanted && !part.on && !partTold && !rheaDragStep && scene.plan && scene.plan->realtime; };
    // The view drawn for it, until a command is there (true), or the mouse is let go with nothing pulled: what it was drawn for is let go of then.
    const auto pullAwaited = [&]() -> bool {
        const auto from = Clock::now();
        if (pullAsked == CutsPulled) cutsAhead();
        else stillAhead();
        // (The kit holds the work at rest for as long as the mouse is down. The card and the cores kept awake for the first step, for a while.)
        for (double since = 0; !waiting() && (command.held() || since < 0.05); since = std::chrono::duration<double>(Clock::now() - from).count()) {
            const bool stirs = wakes && since < stirsFor && gpu && gpuUsable && gpu->stir();
            if (stirs) turnCores();
            pause(stirs ? 1 : 5);
        }
        if (waiting()) return true;
        if (rheaView.objectWarp.answersKept()) rheaView.objectWarp.letGoAnswers();
        pullAsked = NothingPulled;
        return false;
    };
    // It goes on: what is pulled is where it is now, and the card is told. False: it cannot be.
    const auto stillGoesOn = [&]() -> bool {
        if (!gpu || !gpuUsable || !scene.plan || !gpuPlan || !async::CpuScene::sameGeometry(*gpuPlan, *scene.plan)) return false;
        unsigned now = 0, all = 0;
        std::vector<unsigned char> which;
        gpu->use();
        if (!async::StepCard::of(*gpu).things(now, all, which)) return false;
        rhea::ObjectWarp& ow = rheaView.objectWarp;
        ow.standing.boundsNow = now, ow.standing.boundsAll = all;
        still.rigid.resize(which.size() + 1, 0);
        for (size_t k = 0; k < which.size(); ++k) still.rigid[k + 1] |= which[k] == 1;
        return !still.lamps || (!all && still.was && rheaView.lampsPulled(*still.was, *scene.plan));
    };
    for (;;) {
        event("APPLIED", id);
        appliedAt = std::chrono::steady_clock::now();
        if (rheaDragStep) {
            // (By the clock that the kit has as well, Windows' performance counter: it hears of this when Modo's thread comes to it.)
            char at[48];
            std::snprintf(at, sizeof at, " %.4f", std::chrono::duration<double>(appliedAt.time_since_epoch()).count());
            event("TAKEN", id + at);
        }
        if (rheaDragStep) rhea::stepLaps()("applied");
        else rhea::stepLaps().begin();
        bool complete = false;
        bool loaded = false;  // the scene made ready: past here the lanes are at work, and a failure is not one to go on from
    renderFrame:
        if (!waiting()) {
            async::RenderResult result;
            try {
                const auto began = Clock::now();
                const bool fresh = scene.changed;
                const cpu::PlanView planBefore = scene.plan;
                // The renderer's workers hold the CPU scene that is about to be made again.
                if (fresh) {
                    outlines.watch(nullptr, id, 0, 0);
                    if (renderer && planBefore && planBefore->realtime)
                        if (auto left = renderer->leaves(); left.film) filmLeft.left = std::move(left), filmLeft.plan = planBefore;
                    renderer.reset();
                    rhea::stepLaps()("frame let go of");
                }
                // The first GPU lane is made while the scene's plan is (Scene::alongside): loading its programs from OptiX's
                // cache took 2.5 to 4.4 s of a preview's start in Modo, after the plan's 3 to 5 s. What becomes of it is
                // answered where it was made before, after the plan: the plan's own refusal first. XPU2_SESSION_LANE_AFTER_PLAN=1
                // makes it after the plan as before (measurements).
                bool laneTried = false;
                std::string laneRefused;
                std::exception_ptr laneFailed;
                struct AlongsideCleared {
                    Scene& scene;
                    ~AlongsideCleared() { scene.alongside = nullptr, scene.settleCpu(); }
                } alongsideCleared{scene};
                if (mode != 0 && !gpu && fresh && !envOn("XPU2_SESSION_LANE_AFTER_PLAN", false))
                    scene.alongside = [&] {
                        laneTried = true;
                        try {
                            laneRefused = makeLane();
                        } catch (...) {
                            laneFailed = std::current_exception();
                        }
                    };
                rheaKeyed();
                if (!rheaDragStep) still.refused = false;
                // (What an environment changes is not told by rays: Realtime::lampsApart.)
                const auto lampsTold = [&] {
                    return std::none_of(scene.editedLights.begin(), scene.editedLights.end(), [](const rdl::SceneObject* o) {
                        const std::string& kind = o->getSceneClass().getName();
                        return kind == "EnvLight" || kind == "PortalLight";
                    });
                };
                // (Lamps that are moved at once have a way of their own: lampsAlone.)
                const bool movedAtOnce = !rheaDragStep && rheaStaysAtOnce && scene.toldThings && !scene.toldLights;
                if (rheaStays && rheaWanted && fresh && (rheaDragStep || movedAtOnce) && !still.on && !still.refused && scene.plan && scene.plan->realtime && scene.placementOnly &&
                    !scene.toldCamera && (!scene.toldLights || (rheaStaysLamps && rheaLightStands && !scene.toldThings && lampsTold()))) {
                    if (stillThere() && stillMay() && stillUnder()) {
                        std::printf("MoonRay XPU2: Rhea: the picture stands while this is pulled: the view as it was is there\n");
                        stillIs(scene.toldLights);
                    } else still.refused = !stillBegins(scene.toldLights) && rheaDragStep;  // (to the end of the drag)
                }
                stillAheadGone();
                rhea::stepLaps()("view it stands in");
                scene.cpuBeside = fresh && !rheaDragStep && gpu && gpuUsable && gpuPlan && envOn("XPU2_SESSION_CPU_BESIDE", true);
                scene.prepare();
                scene.cpuBeside = false;
                scene.alongside = nullptr;
                rhea::stepLaps()("scene prepared");
                rheaFirstStep = rheaDragStep && !rheaWasDragging;
                if (fresh) gpuButLook = gpuPlan && (gpuPlan == planBefore || gpuButLook) && (scene.cameraFrom || !scene.materialsGone.empty());
                // XPU2 RT (Rhea): an edit other than the camera alone forgets what Rhea holds (its meshes or light may differ).
                // The camera alone whose plan had to be made again (geometry tessellated for the camera: the user's dragon
                // over a displaced sea, 2026-11-22, "there's no fade") keeps it all: the last picture to warp, the store.
                // The kit's flush first (rhea/rhea_cache.h: Flush / Clear Radiance Cache), then the store forgotten at an edit
                // set aside under its scene's key, and a realtime scene's store taken back where its key was kept.
                if (rheaWanted && rheaCache.on() && rheaCache.flushAsked(rheaView.store)) {
                    rheaCold = true, rheaTaught.clear(), rheaView.standsNot();
                    std::printf("MoonRay XPU2: Rhea: radiance cache flushed\n");
                }
                // Materials alone edited: the light the store holds is still the scene's but where those materials are, so all
                // the rest is kept, and phase one draws the edit from it at once, ahead of the card's new scene; XPU2's samples
                // follow over it. (The user, 2026-12-23: "near immediate feedback like MoonLightIPR". The store was let go
                // with every edit, and an edit's first picture was XPU2's, over a second later.) XPU2_SESSION_RHEA_KEEP_LIGHT=0:
                // as any other edit.
                // (The look first: where it is another than the last command's, the cells made for that one go.)
                if (rheaWanted) rheaReadDraft(), rheaSetLook();
                const bool rheaKeeps = rheaWanted && fresh && !scene.cameraFrom && !scene.cameraEdit && !scene.materialsGone.empty() &&
                                       !rheaView.store.empty() && scene.plan && scene.plan->realtime && envOn("XPU2_SESSION_RHEA_KEEP_LIGHT", true);
                // Render Booleans alone edited, or what they cut moved with them: the light of every other place stands (Realtime::cutsEdited),
                // and phase one draws the new cut from it once the card has it; and so through all of a drag that has begun so, a step
                // that cuts nothing anew among them. XPU2_SESSION_RHEA_KEEP_CUTS=0: as any other edit, the light learned anew.
                const bool rheaCuts = rheaWanted && fresh && (scene.cutEdit || (rheaCutsPulled && rheaDragStep && scene.placementEdit && !scene.toldLights)) &&
                                      (!rheaView.store.empty() || rheaDragStep) && scene.plan && scene.plan->realtime && envOn("XPU2_SESSION_RHEA_KEEP_CUTS", true);
                // Something added to the scene or taken from it, its lights as they were: the light of every other place stands (Realtime::objectsEdited).
                // XPU2_SESSION_RHEA_KEEP_OBJECTS=0: as any other edit, the light learned anew.
                const bool rheaKeepsObjects = envOn("XPU2_SESSION_RHEA_KEEP_OBJECTS", true);
                const bool rheaObjects = rheaWanted && fresh && scene.objectEdit && !rheaKeeps && !rheaCuts && !rheaView.store.empty() && rheaKeepsObjects;
                // Things pulled while the picture stands (still): and so does the light of every place.
                // (Or lamps alone.)
                const bool rheaMoves = still.on && rheaWanted && fresh && !scene.cameraFrom && scene.placementEdit && !scene.toldCamera && scene.toldLights == still.lamps &&
                                       !(still.lamps && scene.toldThings);
                if (fresh && !rheaMoves) stillOver(), unfinished.known = unfinished.rest = false, filmGone();
                rhea::stepLaps()("film let go of");
                // Drawn in one go, as a drag's step is: a material's edit, whose three rings had it whole in half a second, not a quarter;
                // and a drag's release. The picture on screen is all but the same then, and its rings, from the middle out over the
                // coarse picture, had all beside the middle blurred for a moment and took 0.2 s where the step before took 0.05.
                const bool rheaAtOnce = rheaKeeps || rheaCuts || rheaObjects || rheaMoves || scene.lampsEdit || (rheaWasDragging && !rheaDragStep);
                bool rheaKeyLater = rheaKeeps;
                // Realtime turned on again where it stood (the kit lets go of the dicing camera, nothing the picture shows): drawn
                // from the store at once, as a store taken back is; XPU2's first samples took half a second to come.
                const bool rheaAgain = rheaWanted && fresh && scene.cameraFrom && !rheaDragStep && !rheaWasDragging && !rheaView.store.empty() &&
                                       scene.plan && scene.plan->realtime && !rheaView.movedSince(*scene.plan);
                if (rheaAgain) rheaView.forgetSeen();
                // A value of a material pulled in Modo (the kit marks each step, as it does a camera drag's): phase one alone for
                // each step, finished before the next is taken up, and XPU2's frame with the release. Each step stopped the one
                // before it, so that while a colour was pulled nothing of it was seen. The light the store holds stands meanwhile
                // (Realtime::materialsEdited) and is let go of once, at the release, for every material pulled.
                const bool rheaPull = rheaKeeps && rheaDragStep && rheaView.op.light;
                std::vector<std::uint8_t> rheaLetsGo;  // the objects whose light the store lets go of, after this command's first picture
                bool rheaLighter = false;              // or none's, and all of it counts for less beside what XPU2 finds from here on
                if (rheaKeeps && !rheaPulled.empty() && rheaPulled.size() == scene.materialsGone.size())
                    for (size_t g = 0; g < rheaPulled.size(); ++g) rheaPulled[g] |= scene.materialsGone[g];
                else if (rheaKeeps) rheaPulled = scene.materialsGone;
                // The store let go of the light it was drawn with, on the objects whose materials were edited.
                const auto rheaLetGo = [&](const std::vector<std::uint8_t>& of) {
                    const auto keepBegan = Clock::now();
                    const size_t cellsBefore = rheaView.store.cells();
                    rheaView.store.forget(of, rheaKeptWeight);
                    size_t objects = 0;
                    for (const std::uint8_t g : of) objects += g;
                    std::printf("MoonRay XPU2: Rhea: materials alone changed, on %zu objects: %zu of the store's %zu cells kept, in %.1f ms\n", objects,
                                rheaView.store.cells(), cellsBefore, std::chrono::duration<double>(Clock::now() - keepBegan).count() * 1000.0);
                };
                // (Before the picture where that would show their old look: skin's colour as seen, kept in the store.)
                const bool rheaOldLook = rheaKeeps && rheaView.store.showsColourOf(rheaPulled);
                if (rheaOldLook) rheaLetGo(rheaPulled);
                if (rheaPull) {
                    rheaView.materialsEdited();
                    rheaCache.liveKey.clear(), rheaKeyLater = false;  // (its scene's key: made with the release)
                } else if (rheaKeeps) {
                    rheaView.materialsEdited();
                    if (!rheaOldLook) rheaLetsGo = rheaPulled;
                    rheaCache.liveKey.clear();  // its scene's key is made after the first picture (below)
                } else if (!rheaDragStep && (!fresh || scene.cameraFrom) && !rheaPulled.empty() && !rheaView.store.empty()) {
                    // The release of the last value sent: its picture stands, the light it was drawn with lets go.
                    rheaLetsGo = rheaPulled;
                    rheaKeyLater = true;
                }
                if (!rheaDragStep || (fresh && !rheaPull && !scene.cameraFrom)) rheaPulled.clear();
                if (rheaCuts) {
                    // A step of a drag: the light stands till the release, where what a cut lets in or keeps out is XPU2's to find.
                    // (XPU2_SESSION_RHEA_KEEP_ANSWERS=0: every place shaded anew at each step.)
                    rheaView.cutsEdited(*scene.plan, rheaDragStep);
                    if (!envOn("XPU2_SESSION_RHEA_KEEP_ANSWERS", true)) rheaView.objectWarp.keepsAnswers = 0;
                    rheaCache.liveKey.clear();
                    rheaCutsPulled = rheaDragStep, still.cuts = true;
                    if (!rheaDragStep) rheaKeyLater = true, rheaLighter = !rheaView.store.empty();
                } else if (rheaCutsPulled && !rheaDragStep) {
                    rheaCutsPulled = false;
                    rheaKeyLater = true, rheaLighter = !rheaView.store.empty();
                }
                if (rheaObjects) {
                    rheaView.objectsEdited(*scene.plan, scene.objectsNow, scene.objectsShaded);
                    rheaCache.liveKey.clear();
                    rheaKeyLater = true, rheaLighter = true;
                }
                if (rheaMoves) rheaView.thingsMoved(), rheaCache.liveKey.clear();
                if (rheaWanted && fresh && !scene.cameraFrom && !rheaKeeps && !rheaCuts && !rheaObjects && !rheaMoves) {
                    if (!scene.cameraEdit) {
                        const bool lampsAlone = rheaLightStands && ((scene.placementEdit && !scene.toldThings && scene.toldLights) || (scene.lampsEdit && rheaKeepsObjects)) &&
                                                rheaView.op.light && planBefore && scene.plan && scene.plan->realtime;
                        if (lampsAlone) {
                            const bool taught = !rheaView.store.empty() && (!rheaView.stood || !rheaCold || rheaView.taught >= rheaStandsFrom);
                            const bool here = taught && gpu && gpuUsable && rheaCardStore && rheaCardHits;
                            if (here && !(rheaFirstStep && rheaCardMost())) rheaSendStore();
                            const std::shared_ptr<rhea::ObjectStore> was = rheaPutBy(taught);
                            rheaView.startAnew(rheaDragStep);
                            const bool stands = rheaView.lampsChanged(taught ? was : nullptr, planBefore, *scene.plan);
                            if (here && stands) gpu->rheaStands(rheaView.objectWarp.standing.made);
                            if (scene.lampsEdit) rheaView.forgetSeen();  // (drawn by phase one, as a lamp that was moved is)
                            if (taught || !stands)
                                std::printf("MoonRay XPU2: Rhea: lamps alone changed: %s\n", stands ? "the light learned before stands, but for theirs"
                                                                                                   : "in a way that lets go of the light learned");
                        } else {
                            rheaPutBy();
                            rheaView.reset();
                        }
                        rheaCache.liveKey.clear();
                    }
                    // A step of a light or an object pulled: its store is let go of by the next one, so that no key is made for it
                    // nor any looked for (0.15 s a step on the user's Hyundai): both with the release.
                    rheaPassing = rheaDragStep && scene.placementEdit;
                    if (!rheaPassing && rheaCache.on() && scene.plan && scene.plan->realtime && scene.plan->source && scene.plan->source->routing) {
                        if (!rheaCacheSaid) {
                            rheaCacheSaid = true;
                            std::printf("MoonRay XPU2: Rhea: radiance cache %s%s%s\n", rheaCache.modeName(), rheaCache.mode == rhea::StoreCache::Disk ? " in " : "",
                                        rheaCache.mode == rhea::StoreCache::Disk ? rheaCache.folder.u8string().c_str() : "");
                        }
                        // Nothing kept that it could name: made behind the first picture (rheaKeyLater), which waited 0.15 s for it
                        // on the user's Hyundai.
                        rheaKeyLater = rheaCache.mode != rhea::StoreCache::Disk && !rheaCache.keptStores() && envOn("XPU2_SESSION_RHEA_KEY_LATER", true);
                    }
                    if (rheaPassing || rheaKeyLater) rheaView.storeOptions();
                    else if (rheaCache.on() && scene.plan && scene.plan->realtime && scene.plan->source && scene.plan->source->routing) {
                        const auto keyBegan = Clock::now();
                        const double hashedBefore = rheaCache.keys.hashedBytes;
                        // The canonical copy as last published, and the objects the fast paths edited since read from the scene.
                        const std::string key = rheaCache.keys.of(scene.plan->source->routing->scene, scene.source.get());
                        const double keySeconds = std::chrono::duration<double>(Clock::now() - keyBegan).count();
                        rheaView.storeOptions();
                        const std::string from = rheaCache.restore(key, rheaView.store, [&](const rhea::ObjectStore* s) {
                            if (rheaView.stood.get() == s) rheaView.standsNot();
                        });
                        rheaCache.liveKey = key;
                        if (!from.empty()) {
                            // Drawn by phase one from the store at the first frame, the camera where it was or not.
                            rheaView.forgetSeen();
                            rheaCold = from != "disk" && !rheaTaught.count(key);  // (a file is written as a whole frame ends)
                            std::printf("MoonRay XPU2: Rhea: radiance cache taken back from %s: %zu cells (scene key %s in %.3f s, %.0f MB hashed%s)\n",
                                        from.c_str(), rheaView.store.cells(), key.c_str(), keySeconds, (rheaCache.keys.hashedBytes - hashedBefore) / 1048576.0,
                                        from == "disk" ? (", read in " + std::to_string(rheaCache.lastSeconds) + " s").c_str() : "");
                        } else {
                            std::printf("MoonRay XPU2: Rhea: radiance cache has nothing for this scene (scene key %s in %.3f s, %.0f MB hashed)\n", key.c_str(),
                                        keySeconds, (rheaCache.keys.hashedBytes - hashedBefore) / 1048576.0);
                        }
                    }
                } else if ((rheaPassing || still.on) && !rheaDragStep) {
                    rheaPassing = false, rheaKeyLater = true;  // (the release of the last step sent)
                }
                // Cold: said before the first picture, which takes a second or more with the store empty.
                if (rheaWanted && rheaCold && !rheaView.stood && fresh && !scene.cameraFrom && scene.plan && scene.plan->realtime && rhea::unsupported(*scene.plan).empty())
                    rheaStatus(0, false);
                // Rhea's phase one for a camera move ahead of the GPU (rheaEarlyPhaseOne), then the stopped frame's GPU
                // launches finished before the GPU takes the new camera (XPU2_SESSION_RHEA_EARLY=0: phase one after them).
                rheaEarlyDone = false;
                // The screen's fade in (FadingShared): begun by this command's phase one where it replaces another picture
                // (an edit, realtime turned on, the store taken back); a camera move or a drag's step ends one under way.
                rheaFadeIn = false;
                const bool dragBegins = rheaDragStep && !rheaWasDragging;
                rheaWasDragging = rheaDragStep;
                if (dragBegins && rheaWanted && rheaDragFadeIn > 0) {
                    rheaFadeIn = true, rheaFadeSeconds = rheaDragFadeIn;
                } else if (rheaDragStep) {
                    // A drag's later step: its first step's fade goes on (it ends by itself within rheaDragFadeIn).
                } else if (fresh && (scene.cameraFrom || scene.cameraEdit) && !rheaAgain) {
                    std::lock_guard<std::mutex> lock(sharedMutex);
                    shared.end();
                } else if (const double seconds = rheaKeeps || rheaCuts || rheaObjects || rheaMoves || scene.lampsEdit ? rheaEditFade : rheaCacheFade; fresh && rheaWanted && seconds > 0) {
                    rheaFadeIn = true, rheaFadeSeconds = seconds;
                }
                // A step of the view on screen (the mouse held still, or just let go, Modo telling of the camera again): it stands.
                const bool rheaStands = rheaDragStep && rheaUnfinished && rheaStepShown && scene.plan &&
                                        (scene.plan == rheaStepShown || scene.cameraFrom == rheaStepShown) && !rheaView.movedSince(*scene.plan) && !rheaItemMoves();
                rheaStepShown.reset();
                // Materials the card can only take with its scene (GpuLane::rheaMaterials: another texture): phase one after it,
                // on the card and with them as they are, not before it by the processor, four times as long, the card's scene
                // waiting behind it.
                // So too where the card's scene is made again with others in it, or for a render that realtime goes on from: at 3840 x 2160 the
                // processor was 6 s about the picture, and the card's scene, 0.8 s, waited for it.
                const auto rheaCardAsked = [&] {
                    return rheaWanted && fresh && !rheaDragStep && rheaView.op.light && rheaCardStore && rheaCardHits && gpu && gpuUsable && gpuPlan && gpuPlan != scene.plan &&
                           scene.plan && scene.plan->realtime && gpu->rheaLightReady() && async::GpuLane::cpuOnly(scene.plan).empty();
                };
                bool rheaCardFirst = rheaKeeps && rheaCardAsked() && !gpu->rheaMaterials(scene.plan);
                // The card's meshes placed anew, and the lights: a placement-only edit, its meshes, buffers and textures stay.
                const auto placedOnCard = [&] {
                    if (!gpu || !gpuUsable || gpuPlan == scene.plan || !scene.placedFrom || gpuPlan != scene.placedFrom) return false;
                    const auto placedBegan = Clock::now();
                    if (!gpu->updatePlacements(scene.plan, scene.passing)) return false;
                    std::printf("MoonRay XPU2: GPU scene: %zu instances placed anew%s in %.1f ms\n", gpu->placementsMoved_,
                                gpu->posesMade_ ? (", " + std::to_string(gpu->posesMade_) + " meshes in another pose").c_str() : "",
                                std::chrono::duration<double>(Clock::now() - placedBegan).count() * 1000.0);
                    gpuPlan = scene.plan;
                    return true;
                };
                // An object moved: the card's come before phase one, which the processor drew else, as the card's scene still had
                // the object where it was (rheaUseCard): four times as long, and with none of the card's shadows (rhea/DESIGN.md
                // 59). The stopped frame's launches end first, as phase one's own would have to wait behind them.
                // XPU2_SESSION_RHEA_PLACE_FIRST=0: after phase one, as before.
                // Lamps likewise: the first step of one pulled was lit as if it had not moved, and what a lamp changed is told
                // between where it was and where it is.
                // Render Booleans' cuts on the card, its scene otherwise as it was; and the meshes that were pulled before a material's edit and are
                // made anew with it, which are the same to the card.
                const auto cutsOnCard = [&] {
                    if ((!scene.cutEdit && !scene.meshesAnew) || !gpu || !gpuUsable || !gpuPlan || gpuPlan == scene.plan || gpuPlan != planBefore ||
                        !envOn("XPU2_SESSION_CUTS_ALONE", true))
                        return false;
                    const auto cutBegan = Clock::now();
                    const char* why = !async::GpuLane::cpuOnly(scene.plan).empty() ? "something of it is the processor's alone"
                                      : !(gpuPlan->aovs && scene.plan->aovs ? Scene::sameButFiles(*gpuPlan->aovs, *scene.plan->aovs, true)
                                                                            : gpuPlan->aovs == scene.plan->aovs)
                                          ? "other outputs"
                                          : gpu->updateCuts(scene.plan);
                    if (why) {
                        std::printf("MoonRay XPU2: GPU scene: made again for %s edit (%s)\n", scene.cutEdit ? "Render Booleans'" : "a material's", why);
                        return false;
                    }
                    std::printf("MoonRay XPU2: GPU scene: its %s alone sent again in %.1f ms (%zu %s)\n", scene.cutEdit ? "cuts" : "materials and what was pulled",
                                std::chrono::duration<double>(Clock::now() - cutBegan).count() * 1000.0, gpu->cutsMade_, scene.cutEdit ? "cut faces" : "meshes");
                    gpuPlan = scene.plan;
                    return true;
                };
                // Something new in the scene, or gone from it, on the card, which has the rest (GpuLane::updateObjects). XPU2_SESSION_OBJECTS_ALONE=0: its
                // scene made again whole.
                const auto objectsOnCard = [&] {
                    if (!scene.byObjects || !fresh || !gpu || !gpuUsable || !gpuPlan || gpuPlan == scene.plan || gpuPlan != planBefore ||
                        !envOn("XPU2_SESSION_OBJECTS_ALONE", true))
                        return false;
                    const auto sentBegan = Clock::now();
                    const char* why = !async::GpuLane::cpuOnly(scene.plan).empty() ? "something of it is the processor's alone"
                                      : !(gpuPlan->aovs && scene.plan->aovs ? Scene::sameButFiles(*gpuPlan->aovs, *scene.plan->aovs, true)
                                                                            : gpuPlan->aovs == scene.plan->aovs)
                                          ? "other outputs"
                                          : gpu->updateObjects(scene.plan);
                    if (why) {
                        std::printf("MoonRay XPU2: GPU scene: made again for what is new in the scene or gone (%s)\n", why);
                        return false;
                    }
                    std::printf("MoonRay XPU2: GPU scene: what is new and gone sent alone in %.1f ms (%zu meshes made)\n",
                                std::chrono::duration<double>(Clock::now() - sentBegan).count() * 1000.0, gpu->objectsMade_);
                    gpuPlan = scene.plan;
                    return true;
                };
                if ((rheaObjects || scene.lampsEdit) && rheaCardAsked()) {
                    drainGpu();
                    objectsOnCard();
                }
                if (!rheaKeeps && !rheaCuts && !scene.placementEdit && !scene.cameraFrom) rheaCardFirst = rheaCardAsked();
                // (Before phase one, as an object moved is: the processor would draw it else, the card still with the cut before.)
                if (!rheaStands && (rheaCuts || (rheaKeeps && scene.meshesAnew)) && rheaCardHits && gpu && gpuUsable && gpuPlan && gpuPlan == planBefore) {
                    rhea::stepLaps()("looked at");
                    drainGpu();
                    cutsOnCard();
                    rhea::stepLaps()("cut on the card");
                }
                if (!rheaStands && rheaWanted && rheaItemMoves() && scene.plan && scene.plan->realtime && rheaView.op.light && rheaCardStore && rheaCardHits &&
                    gpu && gpuUsable && gpuPlan && gpuPlan == scene.placedFrom && gpu->rheaLightReady() &&
                    (!scene.editedLights.empty() || !async::CpuScene::sameGeometry(*gpuPlan, *scene.plan)) && envOn("XPU2_SESSION_RHEA_PLACE_FIRST", true)) {
                    rhea::stepLaps()("looked at");
                    drainGpu();
                    placedOnCard();
                    rhea::stepLaps()("placed on the card");
                }
                if (rheaMoves) {
                    if (!stillGoesOn()) {
                        // (Drawn as others are from here on, to the drag's end: the light learned anew, all of the picture XPU2's again.)
                        std::printf("MoonRay XPU2: Rhea: the picture does not stand: this is drawn whole\n");
                        const bool lamps = still.lamps;  // (what stands of the light then: stillOver)
                        stillOver(), still.refused = rheaDragStep, unfinished.known = unfinished.rest = false, filmGone();
                        if (!lamps) rheaPutBy(), rheaView.reset();
                        rheaPassing = rheaDragStep;
                    }
                    rhea::stepLaps()("told what moved");
                }
                rhea::stepLaps()("looked at");
                if (rheaStands) rheaEarlyDone = true;
                else if (rheaWanted && !rheaCardFirst && scene.plan && scene.plan->realtime && envOn("XPU2_SESSION_RHEA_EARLY", true) &&
                    (rheaView.movedSince(*scene.plan) || rheaItemMoves()) &&
                    rhea::unsupported(*scene.plan).empty())
                    rheaEarlyDone = rheaEarlyPhaseOne(rheaAtOnce);
                if (rheaKeepLater) {  // the picture before this step: drawn over, or kept now
                    if (!rheaEarlyDone || rheaStands) rheaView.keepLast(*rheaKeepLater);
                    rheaKeepLater = nullptr;
                }
                // The live store's scene, for it to be set aside under and taken back (rhea_cache.h), on a thread beside XPU2's
                // frame: joined before anything edits the scene it reads, or asks for the key (rheaKeyed).
                if (rheaKeyLater && rheaCache.on() && scene.plan && scene.plan->source && scene.plan->source->routing)
                    rheaKeyJob = std::async(std::launch::async, [&rheaCache, index = scene.plan->source->routing->scene, source = scene.source.get()] {
                        return rheaCache.keys.of(index, source);
                    });
                const auto afterPicture = Clock::now();  // (a drag's step: what lies between its picture and the next)
                drainGpu();
                // The stopped frame's samples the card finished behind it, into the store (rheaHarvest): after this
                // command's first picture, before the card takes anything new.
                // (Not where a light or an object moved with this command: what the frame saw is lit as it was before. Each step of
                // Sponza's sun pulled learned 42,000 to 114,000 pixels of the step before it, in 0.2 to 0.3 s.
                // XPU2_SESSION_RHEA_HARVEST_MOVED=1: so, as before.)
                if ((scene.placementEdit || rheaCuts || scene.objectEdit || scene.lampsEdit) && !envOn("XPU2_SESSION_RHEA_HARVEST_MOVED", false)) rheaHarvestPlan.reset();
                // (A step that is held until the next one, below, leaves them for when the hand rests: rheaHarvestLater.)
                const bool rheaHeldStep = rheaEarlyDone && rheaDragStep && rheaDragAlone && rheaView.objectDrawn && rheaView.objectWarp.unknown <= rheaFillUnknown;
                if (!scene.cameraFrom) rheaOld.done();  // (what was seen before anything but the camera changed)
                if (rheaHarvestPlan && !(rheaHeldStep && rheaHarvestLater && !rheaHarvestBurst)) {
                    if (scene.cameraFrom && rheaHarvestLater && !rheaHarvestBurst) rheaAside();
                    else rheaHarvestSaid();
                }
                // The light of the materials edited: 35 ms on a car, that its first picture used to wait for. What the stopped
                // frame had seen of them (just learned) goes with it.
                if (!rheaLetsGo.empty()) rheaLetGo(rheaLetsGo);
                if (rheaLighter) rheaView.store.forget({}, rheaKeptWeight);
                if (!rheaDragStep && rheaView.objectWarp.answersKept()) rheaView.objectWarp.letGoAnswers();  // (a cutter's drag is over)
                // A stopped ahead frame (rheaLearnAhead): its renderer let go, the card's camera put back.
                rheaAheadRenderer.reset();
                if (rheaAheadCard) {
                    if (gpu && gpuUsable && gpuPlan) gpu->updateCamera(gpuPlan);
                    rheaAheadCard = false;
                }
                // The camera's last move, for the way it turned (rheaLearnAhead).
                if (scene.plan && scene.cameraFrom && scene.cameraFrom != scene.plan)
                    rheaMoveFrom = scene.cameraFrom->renderOrigin, rheaMoveTo = scene.plan->renderOrigin, rheaMoved = true;
                // A drag's step (rheaDragStep) with its phase one on screen: nothing of XPU2's made for it. XPU2's renderer,
                // made after phase one and dropped by the next step, took about 20 ms to drop before every step's phase one
                // on the user's car, and more to make after it. The card's camera alone follows (cheap), and the step is
                // held here until the next command, the next step or the release (the renderer made then), or for
                // rheaDragWait: past it, the frame goes on to XPU2's.
                rheaFilling = false;
                // What the store knew of the view: its own colours, not the first look's (the store empty). Counted as known,
                // a cold start said "100% of the view known · learning" while nothing had been learned (a tester's P-51,
                // 2026-12-15), as if Rhea were done and XPU2's picture had failed to come.
                if (rheaEarlyDone && rheaView.objectDrawn)
                    rheaKnown = std::max(0.0, 1.0 - rheaView.objectWarp.unknown - rheaView.objectWarp.firstLooks);
                // A view the store hardly knows: XPU2's frame at once, the store learning from it (rheaFillUnknown).
                if (rheaEarlyDone && rheaDragStep && rheaView.objectDrawn && rheaView.objectWarp.unknown > rheaFillUnknown) rheaFilling = true;
                if (rheaEarlyDone) rheaStatus(rheaKnown, rheaFilling);
                const bool rheaMoveHeld = (rheaFilling || rheaView.stood || still.on) && (scene.placementEdit || rheaCuts) && rheaMoveWait > 0;
                const double rheaHeldFor = !rheaMoveHeld ? rheaDragWait : still.on ? rheaStillWait : rheaView.stood ? rheaStandWait : rheaMoveWait;
                if (rheaEarlyDone && rheaDragStep && rheaDragAlone && (!rheaFilling || rheaMoveHeld)) {
                    // The full geometry goes on being made behind the drag (visibility first: what the step sees first).
                    if (scene.coarse) {
                        if (!refining) startRefining();
                        else promoteSeen();
                    }
                    if (gpu && gpuUsable && gpuPlan != scene.plan && scene.cameraFrom && gpuPlan == scene.cameraFrom) {
                        gpu->updateCamera(scene.plan);
                        gpuPlan = scene.plan;
                    }
                    if (rheaMoveHeld) placedOnCard();
                    // (A material's value pulled: the card's own scene follows with the release, or once the value has rested.)
                    const bool pulled = rheaPull || (rheaStands && !rheaPulled.empty());
                    if (!gpu || !gpuUsable || gpuPlan == scene.plan || pulled) {
                        const auto held = Clock::now();
                        rheaView.store.finish(&rheaStops);
                        if (rheaFirstStep && !still.on && gpu && gpuUsable && rheaCardStore && rheaCardHits && !rheaView.store.empty() && !waiting()) rheaSendStore(&rheaStops);
                        std::printf("MoonRay XPU2: Rhea: a drag's step: %.1f ms after its picture (%.1f of them the store's)\n",
                                    std::chrono::duration<double>(Clock::now() - afterPicture).count() * 1e3,
                                    std::chrono::duration<double>(Clock::now() - held).count() * 1e3);
                        if (!pulled && !rheaMoveHeld && !still.on) rheaLearnDrag();  // the card's idle time: XPU2's samples of this view into the store (once a step)
                        rhea::stepLaps()("after it");
                        if (rheaDragStep) {
                            char took[48];
                            std::snprintf(took, sizeof took, " %.1f %.1f", std::chrono::duration<double, std::milli>(Clock::now() - appliedAt).count(), stepWaited);
                            event("STEP", id + took);
                        }
                        if (!waiting()) rheaView.layAhead();
                        const auto told = Clock::now();
                        for (double since = 0; !waiting() && (since = std::chrono::duration<double>(Clock::now() - held).count()) < rheaHeldFor;)
                            if ((rheaHarvestPlan || rheaOld.plan) && since > rheaHarvestRest) {
                                rheaHarvestSaid();
                                if (!rheaHarvestPlan && !pulled && !rheaMoveHeld && !still.on) rheaLearnDrag();
                            } else if (!(wakes && since < stirsFor && gpu && gpuUsable && gpu->stir())) pause(2);
                            else {
                                turnCores();
                                if (stirRest) pause(stirRest);
                            }
                        stepWaited = std::chrono::duration<double, std::milli>(Clock::now() - told).count();
                        if (rhea::StepLaps& laps = rhea::stepLaps(); laps.on) {  // (in lines the harness and the kit's probes keep whole)
                            laps("waited");
                            for (size_t from = 0; from < laps.told.size();) {
                                size_t to = std::min(laps.told.size(), from + 200);
                                if (to < laps.told.size()) to = laps.told.rfind(", ", to) + 2;
                                std::printf("MoonRay XPU2: step%s: %s\n", from ? " (on)" : "", laps.told.substr(from, to - from).c_str());
                                from = to;
                            }
                            std::fflush(stdout);
                            laps.begin();
                        }
                        if (waiting()) {
                            // What is on screen kept too (before keepLast takes its vectors): a release whose scene is made
                            // again (the dragon's sea, tessellated for the camera) fades in over it, not over the picture at
                            // rest before the drag (another camera: no warp, XPU2's first pictures raw). Kept once the next
                            // command is read and is no step of the drag: a copy of the whole picture, 10 ms of each step.
                            rheaKeepLater = rheaStepShown = scene.plan;
                            rheaView.see(*scene.plan);
                            rheaUnfinished = true;  // the drag's picture on screen: the release fades XPU2's frame in over it
                            goto frameEnd;
                        }
                    }
                }
                rheaView.home(), rheaView.layAhead();  // (XPU2's frame folds the last picture in, which the card alone may have: here, on the thread that draws)
                // Said for every scene sent while it holds, the preview's notices being each scene's.
                if (const std::string overflow = texture::overflowWords(); !overflow.empty())
                    modoProtocolLine("@@MODO_XPU2 NOTICE Texture Overflow: memory ran short, so textures are " + overflow +
                                     ". Free memory, or use fewer or smaller textures, then start the preview again for full detail.");
                if (scene.plan->aovs) checkOutputs(*scene.plan->aovs, mode != 0, !scene.plan->volumes.empty());
                if (laneFailed) std::rethrow_exception(laneFailed);
                if (mode != 0 && !gpu) {
                    const std::string refused = laneTried ? laneRefused : makeLane();
                    if (!refused.empty()) {
                        outlines.watch(nullptr, id, 0, 0);
                        fallback(refused);
                        return 0;
                    }
                }
                // (No renderer: the drag's steps held without one; the release, an edit that changed nothing, makes it.)
                if (fresh || !renderer) {
                    // The card has come to hold less than the fine-detail cache was sized for: made again to fit.
                    if (gpu && gpuUsable && gpuPlan && gpu->fineCacheTooBig()) {
                        std::printf("MoonRay XPU2: the card is fuller than it was: its fine-detail texture cache made again to fit\n");
                        gpuPlan.reset();
                    }
                    // A scene the GPU programs do not render yet (async::GpuLane::cpuOnly) renders on the CPU alone.
                    const auto materialsSent = [&] {
                        const auto sentBegan = Clock::now();
                        const char* why = !gpuButLook ? "more than materials and the camera changed since it was made"
                                          : !envOn("XPU2_SESSION_MATERIALS_ALONE", true) ? "XPU2_SESSION_MATERIALS_ALONE=0"
                                          : !async::GpuLane::cpuOnly(scene.plan).empty() ? "something of it is the processor's alone"
                                          : !(gpuPlan->aovs && scene.plan->aovs ? Scene::sameButFiles(*gpuPlan->aovs, *scene.plan->aovs, true)
                                                                                : gpuPlan->aovs == scene.plan->aovs)
                                              ? "other outputs"
                                              : gpu->updateMaterials(scene.plan);
                        if (!why)
                            std::printf("MoonRay XPU2: GPU scene: its materials alone sent again in %.1f ms\n",
                                        std::chrono::duration<double>(Clock::now() - sentBegan).count() * 1000.0);
                        else if (!scene.materialsGone.empty()) std::printf("MoonRay XPU2: GPU scene: made again for a material's edit (%s)\n", why);
                        return !why;
                    };
                    if (gpu && gpuPlan != scene.plan && scene.cameraFrom && gpuPlan == scene.cameraFrom) {
                        // A camera-only edit: the GPU's scene stays, its configuration (the camera) goes again.
                        if (gpuUsable) gpu->updateCamera(scene.plan);
                        gpuPlan = scene.plan;
                    } else if (placedOnCard() || cutsOnCard() || objectsOnCard()) {
                        // (Where phase one has not had it so already.)
                    } else if (gpu && gpuUsable && gpuPlan && gpuPlan != scene.plan && materialsSent()) {
                        // Materials edited, and the camera's moves among them: the card's meshes, lights, textures and films stay.
                        gpuPlan = scene.plan;
                    } else if (gpu && gpuPlan != scene.plan) {
                        const std::string why = async::GpuLane::cpuOnly(scene.plan);
                        gpuUsable = why.empty();
                        const auto gpuBegan = Clock::now();
                        if (gpuUsable) gpu->prepare(scene.plan);
                        if (gpuUsable) {
                            std::string laps;
                            for (const auto& [what, s] : gpu->prepareLaps_) {
                                char text[120];
                                std::snprintf(text, sizeof text, "%s%s %.2f s", laps.empty() ? "" : ", ", what, s);
                                laps += text;
                            }
                            std::printf("MoonRay XPU2: GPU scene prepared in %.2f s (%s; memory: %s)\n", std::chrono::duration<double>(Clock::now() - gpuBegan).count(),
                                        laps.c_str(), memoryText().c_str());
                        }
                        else std::printf("MoonRay XPU2: the GPU leaves %s to the CPU; rendering on the CPU alone\n", why.c_str());
                        gpuPlan = scene.plan;
                    }
                    scene.takeCpu();
                    renderer = std::make_unique<async::Renderer>(scene.plan, *scene.cpuScene, gpuUsable ? gpu.get() : nullptr);
                    renderer->deviceRatio(deviceRatio);
                    std::printf("MoonRay XPU2: memory with the renderer made: %s\n", memoryText().c_str());
                    logTextures(*scene.plan, gpu && gpuUsable ? gpu.get() : nullptr, true);
                    // Sampling generations: uniform's samples spent where they show, or adaptive's to its target error.
                    std::printf("MoonRay XPU2: scene ready in %.2f s (%ux%u, %s %u)\n", std::chrono::duration<double>(Clock::now() - began).count(),
                                scene.plan->width, scene.plan->height,
                                scene.plan->sampleBudget ? "uniform by sampling generations, on average"
                                : scene.plan->adaptive   ? "adaptive by sampling generations, at most"
                                                         : "uniform,",
                                scene.plan->sampleBudget || !scene.plan->adaptive ? scene.plan->spp : scene.plan->maxSamples);
                    // The kit's low-latency rendering (async::lowLatency): threads at the process's priority, one left free.
                    std::printf("MoonRay XPU2: low-latency rendering %s\n", async::lowLatency() ? "on (threads at the renderer's priority, one free for Modo)" : "off");
                    // The sampling generations' settings (the kit's render settings, cpu_scene.h).
                    if (scene.plan->adaptive)
                        std::printf("MoonRay XPU2: generations: first %u, most %u a pixel; %s; noise target %g; CPU workers %s\n",
                                    scene.plan->minSamples, scene.plan->maxSamples,
                                    !scene.plan->sampleBudget       ? "no budget (the target error ends it)"
                                    : scene.plan->budgetBySamples   ? "exactly the samples"
                                                                    : "as long as uniform would take",
                                    double(scene.plan->sampleBudget ? scene.plan->noiseTarget : scene.plan->targetError) * 10000.0,
                                    scene.plan->generationsCpu ? "on" : "off");
                }
                const U32 width = scene.plan->width, height = scene.plan->height;
                outlines.watch(renderer.get(), id, width, height);
                // The table a drag's pictures are drawn through, read before one begins: 8 MB, 34 ms of a first step.
                if (rheaWanted && scene.plan->realtime && useShared) displayDrawn();
                // The kit's control files: drain.txt and hold.txt name the render they are for.
                auto asked = [&](const char* name, std::vector<std::string>* keys) {
                    std::ifstream f(directory / name);
                    std::string which, key;
                    if (!(f >> which) || which != id) return false;
                    if (keys)
                        while (f >> key && keys->size() < 16) keys->push_back(key);
                    return true;
                };
                std::vector<std::string> holdKeys;
                bool held = false;
                async::Watch watch;
                // (Or for a pull that may come: its view is drawn ahead, and the frame goes on from what it has where none does.)
                pullStops = false, pullAsked = NothingPulled, (void)pullComes();  // (one told of before this is past)
                watch.stop = [&] { return pullHeard() || waiting(); };
                watch.hold = [&] { return holds && command.held(); };
                watch.drain = [&] {
                    if (asked("drain.txt", nullptr)) {
                        fs::remove(directory / "drain.txt", ignored);
                        modoProtocolLine("Modo session: finishing with what is in hand");
                        return true;
                    }
                    if (asked("hold.txt", &holdKeys)) return held = true;
                    return false;
                };
                // Realtime: pictures as they come (the first, a quarter of the pixels, after its pass).
                watch.previewSeconds = scene.plan->realtime ? std::min(previewSeconds, 0.033) : previewSeconds;
                double lastStatus = 0;
                // After a coarse first pass, this frame's pictures are shown from where that pass had come to.
                double hideBelow = 0;
                // The last picture of a pass before this frame's own (the coarse first pass, or the frame before a moved
                // volume's grid), and whether this frame's own have been shown since: a frame stopped while its own are
                // held back keeps that picture, the one shown.
                std::vector<float> heldPicture;
                bool frameShown = false;
                bool coarseStart = false;  // the frame's pictures begin coarse (RenderOptions::coarseFirst)
                std::atomic<bool> handedOut{false};  // a picture of this frame's own was sent, or given to the denoiser to send
                // Pictures that go on from one plan to the next (the coarse first pass, a visible-first plan, the full plan;
                // the frame before a moved volume's grid): the picture on screen when the frame began again on another plan
                // (blendFrom), and how far on it was (blendUntil). The new plan's pictures are shown mixed with it, each by
                // its share of the samples - the earlier one's blendUntil - f, the new one's f - so that the picture on
                // screen never goes back to fewer samples, the earlier plan's let go as the new one comes as far; the frame's
                // film is the new plan's alone. Held back till then instead, as before (hideBelow), it stood still, and
                // renders, which waited for the full geometry to have none of it, were long to show a first picture (the
                // user, 2026-12-13: "the xpu2 first pixel timing and accumulative updates without restart"). onScreen: the
                // picture shown last, kept only where a plan may change (keepOnScreen); blended: it was such a mix.
                std::vector<float> blendFrom, onScreen;
                double blendUntil = 0, onScreenLevel = 0;
                bool blended = false;
                const bool keepOnScreen = scene.coarse || !scene.pendingBakes.empty();
                // The frame began again on another plan: what is on screen goes on into its pictures (reached: how far the
                // plan before came).
                auto carryOn = [&](double reached) {
                    const std::vector<float>& from = onScreen.empty() ? heldPicture : onScreen;
                    if (from.empty()) return;
                    blendFrom = from;
                    blendUntil = std::max(onScreenLevel, reached);
                };
                const auto frameStart = Clock::now();
                // The film's rows are in MoonRay's order.
                {
                    std::lock_guard<std::mutex> lock(sharedMutex);
                    liveId = id;
                    shared.through(scene.plan.get());
                }
                auto sharedReady = [&] {
                    std::lock_guard<std::mutex> lock(sharedMutex);
                    return shared.ready();
                };
                auto publish = [&](const std::vector<float>& rgb, U32 w, U32 h) {
                    std::lock_guard<std::mutex> lock(sharedMutex);
                    return useShared && shared.publishRows(id, "beauty", w, h, [&](unsigned y, float* to) { std::copy_n(&rgb[size_t(y) * w * 3], size_t(w) * 3, to); });
                };
                // An output the kit asks to see (its view.txt, a key of hold.txt): /modo/preview/<key>, of at most three
                // channels, neither Cryptomatte nor deep (as the kit's MoonRay session takes it).
                auto previewOutput = [&](const std::string& key) -> const aov::Output* {
                    if (key == "beauty" || !scene.plan->aovs) return nullptr;
                    for (const aov::Output* out : scene.plan->aovs->all)
                        if (out->name == "/modo/preview/" + key && out->channels.size() <= 3 && out->result != aov::ResultCryptomatte)
                            return out;
                    return nullptr;
                };
                auto viewKey = [&]() {
                    std::string key = "beauty", selected;
                    std::ifstream view(directory / "view.txt");
                    if (std::getline(view, selected) && !selected.empty() && selected.size() <= 64 &&
                        std::all_of(selected.begin(), selected.end(), [](unsigned char c) { return std::isalnum(c) || c == '_'; }))
                        key = selected;
                    return key;
                };
                // An output's values as a picture (one channel shown grey, two with blue black).
                auto publishOutput = [&](const std::string& key, const aov::Output& out, async::RenderResult& r) {
                    if (out.result == aov::ResultDisplayFilter && !scene.displayFilters.empty() && !r.displayFilters.count(out.name)) {
                        std::vector<std::vector<float>> filtered;
                        scene.displayFilters.run(*scene.plan->aovs, r, filtered);
                        size_t k = 0;
                        for (const aov::Output* o : scene.plan->aovs->all)
                            if (o->result == aov::ResultDisplayFilter && k < filtered.size()) r.displayFilters[o->name] = std::move(filtered[k++]);
                    }
                    const size_t n = out.channels.size();
                    // A pixel no sample has reached yet: the one of its 2x2, 4x4 or 8x8 that a coarse start sampled first
                    // (async::firstLevel), as the beauty's are filled.
                    auto sampled = [&](size_t i) {
                        if (i >= r.counts.size() || r.counts[i]) return i;
                        const size_t x = i % width, y = i / width;
                        for (size_t part = 1; part < 8; part = part * 2 + 1)
                            if (const size_t at = (y & ~part) * width + (x & ~part); r.counts[at]) return at;
                        return i;
                    };
                    std::lock_guard<std::mutex> lock(sharedMutex);
                    return useShared && shared.publishRows(id, key, width, height, [&](unsigned y, float* px) {
                        thread_local std::vector<float> v;
                        v.resize(std::max(v.size(), n + 8));
                        for (size_t i = size_t(y) * width, end = i + width; i < end; ++i, px += 3) {
                            aov::outputValues(*scene.plan->aovs, out, r, sampled(i), v.data());
                            px[0] = v[0];
                            px[1] = n > 1 ? v[1] : v[0];
                            px[2] = n > 2 ? v[2] : n == 1 ? v[0] : 0.0f;
                        }
                    });
                };
                // Realtime with the kit's Denoised Beauty chosen: its pictures are denoised here (RealtimeDenoiser), with
                // the kit's denoiser guides, a preview's outputs, for the first hits' albedo and normal.
                auto guide = [&](const char* key) -> const aov::Output* {
                    if (!scene.plan->aovs) return nullptr;
                    for (const aov::Output* out : scene.plan->aovs->all)
                        if (out->name == std::string("/modo/preview/denoise_") + key && out->channels.size() == 3) return out;
                    return nullptr;
                };
                const aov::Output* rtAlbedo = scene.plan->realtime && realtimeDenoise ? guide("albedo") : nullptr;
                const aov::Output* rtNormal = scene.plan->realtime && realtimeDenoise ? guide("normal") : nullptr;
                auto denoising = [&](const std::string& view) {
                    return rtAlbedo && rtNormal && denoiserError.empty() && view == "denoised_beauty";
                };
                // Lower Resolution While Moving (XPU2_SESSION_RT_UPSCALE, the kit's preference; the kit writes the guides
                // for it): with the beauty shown, a picture made from a quarter of its pixels (the first pass after each
                // edit, a pixel in each two by two) is shown denoised and made full size by OptiX's upscaling model; once
                // every pixel has a sample, the beauty as it is.
                const bool upscaleMoving = envOn("XPU2_SESSION_RT_UPSCALE", true);
                auto moving = [&](const std::string& view) {
                    return upscaleMoving && rtAlbedo && rtNormal && denoiserError.empty() && view == "beauty";
                };
                // A picture for the denoiser: the beauty and its guides, the pixels no sample has reached yet filled from
                // the nearest that have (as the progressive pictures are).
                auto realtimePicture = [&](const async::RenderResult& r) {
                    RealtimeDenoiser::Picture p;
                    p.id = id;
                    p.width = width;
                    p.height = height;
                    const size_t pixels = size_t(width) * height;
                    std::lock_guard<std::mutex> one(fullPicture.mutex);
                    p.color.swap(fullPicture.color), p.albedo.swap(fullPicture.albedo), p.normal.swap(fullPicture.normal);
                    p.color.resize(pixels * 3), p.albedo.resize(pixels * 3), p.normal.resize(pixels * 3);
                    auto& covered = fullPicture.covered;
                    covered.resize(pixels);
                    bool gaps = false;
                    // The normals in camera space, as OptiX's denoiser takes them. The normal output (the state variable
                    // N) is in render space, which is the camera's own space at the first motion step (plan.worldToRender
                    // is the camera's inverse, cpu_scene.h): camera space already, turned to the camera at the shutter's
                    // open by render2Camera's rotation (the identity without motion blur). It was once projected onto the
                    // camera's axes in world space, which turned the guide by the camera's rotation a second time.
                    const auto& toCamera = scene.plan->camera.render2Camera.m;
                    float turn[3][3];
                    for (int a = 0; a < 3; ++a) {
                        const float length = std::sqrt(toCamera[a][0] * toCamera[a][0] + toCamera[a][1] * toCamera[a][1] + toCamera[a][2] * toCamera[a][2]);
                        for (int c = 0; c < 3; ++c) turn[a][c] = length > 0 ? toCamera[a][c] / length : float(a == c);
                    }
                    cpu::parallelRange(pixels, [&](size_t begin, size_t end) {
                        std::vector<float> v(16);
                        for (size_t i = begin; i < end; ++i) {
                            covered[i] = i < r.counts.size() && r.counts[i];
                            if (!covered[i]) {
                                for (auto* v : {&p.color, &p.albedo, &p.normal}) std::fill_n(&(*v)[i * 3], 3, 0.0f);
                                continue;
                            }
                            for (int c = 0; c < 3; ++c) {
                                const float x = r.rgba[i * 4 + c];
                                p.color[i * 3 + c] = std::isfinite(x) ? std::max(0.0f, x) : 0.0f;
                            }
                            aov::outputValues(*scene.plan->aovs, *rtAlbedo, r, i, v.data());
                            for (int c = 0; c < 3; ++c) p.albedo[i * 3 + c] = std::isfinite(v[c]) ? std::clamp(v[c], 0.0f, 1.0f) : 0.0f;
                            aov::outputValues(*scene.plan->aovs, *rtNormal, r, i, v.data());
                            for (int c = 0; c < 3; ++c) v[c] = std::isfinite(v[c]) ? v[c] : 0.0f;
                            for (int c = 0; c < 3; ++c)  // row vectors, as surface::vector: n turn
                                p.normal[i * 3 + c] = std::clamp(v[0] * turn[0][c] + v[1] * turn[1][c] + v[2] * turn[2][c], -1.0f, 1.0f);
                        }
                    });
                    for (unsigned char c : covered)
                        if (!c) {
                            gaps = true;
                            break;
                        }
                    if (gaps) {
                        for (auto* v : {&p.color, &p.albedo, &p.normal}) async::Renderer::fillGaps(*v, covered, width, height, &fullPicture.levels);
                        // Denoised at half its size (RealtimeDenoiser::Picture), each two by two pixels averaged; at a quarter while
                        // most of those have no sample: filled in, they read to it as detail too.
                        auto halve = [](std::vector<float>& v, U32 w, U32 h) {
                            const U32 hw = (w + 1) / 2, hh = (h + 1) / 2;
                            std::vector<float> half(size_t(hw) * hh * 3);
                            RealtimeDenoiser::eachRow(hh, [&](U32 y) {
                                for (U32 x = 0; x < hw; ++x) {
                                    float sum[3] = {};
                                    int n = 0;
                                    for (U32 yy = 2 * y; yy < std::min(2 * y + 2, h); ++yy)
                                        for (U32 xx = 2 * x; xx < std::min(2 * x + 2, w); ++xx, ++n)
                                            for (int c = 0; c < 3; ++c) sum[c] += v[(size_t(yy) * w + xx) * 3 + c];
                                    for (int c = 0; c < 3; ++c) half[(size_t(y) * hw + x) * 3 + c] = sum[c] / float(std::max(n, 1));
                                }
                            });
                            v.swap(half);
                            return half;  // what it was made from: its memory is the next picture's
                        };
                        fullPicture.color = halve(p.color, width, height);
                        fullPicture.albedo = halve(p.albedo, width, height);
                        fullPicture.normal = halve(p.normal, width, height);
                        p.shownWidth = width, p.shownHeight = height;
                        p.width = (width + 1) / 2, p.height = (height + 1) / 2;
                        // One pixel in sixteen has a sample after a coarse start's first pass, one in four after its second.
                        size_t sampled = 0;
                        for (unsigned char c : covered) sampled += c;
                        if (coarseStart && sampled < pixels / 6) {
                            p.halfWidth = p.width, p.halfHeight = p.height;
                            for (auto* v : {&p.color, &p.albedo, &p.normal}) halve(*v, p.halfWidth, p.halfHeight);
                            p.width = (p.halfWidth + 1) / 2, p.height = (p.halfHeight + 1) / 2;
                        }
                    }
                    return p;
                };
                // On whichever device can denoise (DenoiseEngine): a scene the graphics cards leave to the processor
                // is denoised on a card all the same, and a machine with none, on the processor.
                if (rtAlbedo && rtNormal && !denoiser)
                    denoiser = std::make_unique<RealtimeDenoiser>(gpu.get(), [&](const RealtimeDenoiser::Picture& p, const std::vector<float>& out) {
                        const U32 w = p.shownWidth ? p.shownWidth : p.width, h = p.shownWidth ? p.shownHeight : p.height;
                        std::lock_guard<std::mutex> lock(sharedMutex);
                        if (p.id != liveId || !useShared) return;
                        shared.publishRows(p.id, p.view, w, h, [&](unsigned y, float* to) { std::copy_n(&out[size_t(y) * w * 3], size_t(w) * 3, to); });
                        ++denoisedOut;
                        if (p.view == "denoised_beauty") {
                            std::lock_guard<std::mutex> held(denoisedMutex);
                            lastDenoised.rgb = out, lastDenoised.w = w, lastDenoised.h = h, lastDenoised.id = p.id, lastDenoised.ready = true;
                        }
                    });
                std::string currentView = "beauty";
                std::mutex viewMutex;  // it is asked for by the thread that feeds the card while a picture is made beside it (picturesAside)
                // Rhea's first pictures in the Beauty view (rheaFrames sets it): its frame and XPU2's first pictures folded
                // into it, denoised as the pictures with gaps are (XPU2_SESSION_RHEA_DENOISE; a picture XPU2's samples
                // have mostly made is shown as it is).
                bool rheaDenoiseNow = false;
                watch.previewAov = [&] {
                    std::string asked = viewKey();
                    std::lock_guard<std::mutex> lock(viewMutex);
                    currentView = std::move(asked);
                    if (denoiser && denoiserError.empty()) denoiserError = denoiser->error();
                    return previewOutput(currentView) != nullptr || denoising(currentView) || (moving(currentView) && denoiser);
                };
                watch.previewResult = [&](const async::RenderResult& sofar, double fraction) {
                    if (fraction < hideBelow) return;
                    frameShown = true;
                    std::string view;
                    bool moves = false, denoises = false;
                    {
                        std::lock_guard<std::mutex> lock(viewMutex);
                        view = currentView, moves = moving(view) && denoiser, denoises = denoising(view) && denoiser;
                    }
                    if (moves) {
                        const U32 w = scene.plan->width, h = scene.plan->height;
                        const size_t pixels = size_t(w) * h;
                        bool gaps = sofar.counts.size() < pixels;
                        for (size_t i = 0; !gaps && i < pixels; ++i) gaps = !sofar.counts[i];
                        if (gaps || rheaDenoiseNow) {
                            auto p = realtimePicture(sofar);
                            p.view = "beauty";
                            denoiser->submit(std::move(p));
                        } else {
                            // Every pixel reached: the beauty as it is.
                            std::lock_guard<std::mutex> lock(sharedMutex);
                            if (useShared)
                                shared.publishRows(id, "beauty", w, h, [&](unsigned y, float* to) {
                                    for (size_t i = size_t(y) * w, end = i + w; i < end; ++i)
                                        for (int c = 0; c < 3; ++c) {
                                            const float x = sofar.rgba[i * 4 + c];
                                            *to++ = std::isfinite(x) ? x : 0.0f;
                                        }
                                });
                        }
                    } else if (denoises) denoiser->submit(realtimePicture(sofar));
                    else if (const aov::Output* out = previewOutput(view)) {
                        // The display filters' pictures are kept in the result they are made from: in a copy of this one, 160 MB at
                        // 1920 x 1080 with the denoiser's guides. Any other output only reads it.
                        if (out->result == aov::ResultDisplayFilter) {
                            async::RenderResult r = sofar;
                            publishOutput(view, *out, r);
                        } else publishOutput(view, *out, const_cast<async::RenderResult&>(sofar));
                    }
                    handedOut = true;
                    std::ostringstream progress;
                    progress << "@@MODO_PROGRESS " << id << " " << fraction;
                    modoProtocolLine(progress.str());
                };
                watch.preview = [&](const std::vector<float>& rgb, U32 w, U32 h, double fraction) {
                    // After a plan before this one (a coarse first pass): mixed with its last picture till this frame's are
                    // as far on (carryOn); where there is none to mix with, its pictures stay till then.
                    const bool mixing = blendUntil > 0 && blendFrom.size() == rgb.size();
                    if (fraction < hideBelow && !mixing) return;
                    frameShown = true;
                    if (mixing && fraction < blendUntil) {
                        // The new plan's share of the samples shown: f of blendUntil; the earlier one's the rest.
                        const float a = float(std::max(0.0, fraction) / blendUntil);
                        std::vector<float> mixed(rgb.size());
                        for (size_t i = 0; i < rgb.size(); ++i) {
                            const float now = std::isfinite(rgb[i]) ? rgb[i] : blendFrom[i];
                            mixed[i] = blendFrom[i] + (now - blendFrom[i]) * a;
                        }
                        blended = true;
                        if (keepOnScreen) onScreen = mixed, onScreenLevel = std::max(onScreenLevel, blendUntil);
                        publish(mixed, w, h);
                    } else {
                        if (blendUntil > 0) blendUntil = 0, blendFrom.clear();
                        blended = false;
                        if (keepOnScreen) onScreen = rgb, onScreenLevel = std::max(onScreenLevel, fraction);
                        publish(rgb, w, h);
                    }
                    handedOut = true;
                    std::ostringstream progress;
                    progress << "@@MODO_PROGRESS " << id << " " << fraction;
                    modoProtocolLine(progress.str());
                    const double t = std::chrono::duration<double>(Clock::now() - frameStart).count();
                    if (t - lastStatus >= 1.0) {
                        lastStatus = t;
                        std::printf("MoonRay XPU2: %.0f%% in %.1f s\n", fraction * 100.0, t);
                        std::fflush(stdout);
                    }
                };
                async::RenderOptions options;
                options.threads = args.threads ? args.threads : multi::logicalProcessors();  // every processor group's (multi_device.h)
                options.mode = gpu && gpuUsable ? mode : 0;  // a scene the GPU leaves to the CPU (cpuOnly): the CPU alone
                options.deviceChain = deviceChain;
                options.cellular = cellular;
                options.keepsFilm = scene.plan->realtime;
                if (scene.plan->realtime && !rheaDragStep) readPart();
                options.generationsCpu = generationsCpu;
                // Each sampling generation in the MoonRay Terminal: its samples, how much of the picture still samples,
                // and the samples a pixel on average so far.
                watch.generationLog = [](unsigned generation, unsigned long long samples, size_t live, size_t tiles, double perPixel,
                                           double seconds) {
                    std::printf("MoonRay XPU2: generation %u: %llu samples over %zu of %zu tiles (%.0f%% of the picture still sampling); "
                                "%.1f samples a pixel on average; %.2f s\n",
                                generation, samples, live, tiles, tiles ? 100.0 * double(live) / double(tiles) : 0.0, perPixel, seconds);
                    std::fflush(stdout);
                };
                options.partial = partial;
                options.watch = &watch;
                // Safe Denoising's checkpoints: the frame so far saved every checkpoint_interval minutes.
                if (scene.plan->aovs && scene.plan->aovs->checkpoint) {
                    checkpoints.frame(scene.plan->aovs, &scene.displayFilters, width, height);
                    watch.checkpointSeconds = std::max(1.0, scene.plan->aovs->checkpointMinutes * 60.0);
                    watch.checkpoint = [&](async::RenderResult&& sofar) { checkpoints.save(std::move(sofar)); };
                }
                // Every tile let go and RAM short still, the card full too (or no card in this render): textures smaller, as
                // for a failed load.
                if (texture::pressureShort().exchange(false) && texture::pressure(ceilingBytes) && texture::canOverflow() &&
                    (mode == 0 || (gpu && gpuUsable && gpu->cardTight())))
                    throw std::runtime_error("memory is short on the machine and the card (texture overflow)");
                loaded = true;
                // The coarse first pass (coarse_geometry.h): the frame's first samples on lighter geometry, in its pictures
                // and never in its film, while the full geometry is prepared on this thread; then the full plan renders the
                // frame from its start, its pictures shown once they are as far on as the coarse pass's were.
                // A stop by hand (a drain) as the coarse pass renders, or once it is done and waits for the full geometry,
                // ends the frame with the coarse pass's picture, the one shown; the full geometry goes on being prepared
                // behind it for the next frame (refining outlives a frame). The stop used to wait for the full geometry (16 s
                // on the dragon, past the kit's patience, which then killed the process), and the full frame then drained at
                // its start: black but for its first tiles.
                bool stoppedEarly = false;
                if (scene.coarse && !waiting()) {
                    double reached = 0;
                    async::Watch first = watch;
                    const auto shown = watch.preview;
                    // Rhea's picture is on the screen already: XPU2's go on from it, and each once every pixel has a sample. Before, blocks of a few
                    // samples' mean colours took the place of a clean picture for two seconds of every scene's start.
                    double wholeFrom = 0;
                    if (rheaWanted && rheaEarlyDone && scene.plan->realtime && scene.plan->sampleBudget && rheaView.drawnPicture(size_t(width) * height, blendFrom))
                        blendUntil = 0.5, wholeFrom = 0.95 * std::min(1.0, double(width) * height / double(scene.plan->sampleBudget));
                    // A visible-first plan's pictures (visibility_first.h) are held back as the full frame's are, till they are as
                    // far on as the pass before theirs (hideBelow, which shown reads too).
                    first.preview = [&reached, &heldPicture, &hideBelow, &blendUntil, &blendFrom, wholeFrom, shown](const std::vector<float>& rgb, U32 w, U32 h,
                                                                                                                    double fraction) {
                        if (fraction < wholeFrom) return;
                        // Held back only where its pictures cannot be mixed with the pass before (shown mixes them: carryOn).
                        if (fraction < hideBelow && !(blendUntil > 0 && blendFrom.size() == rgb.size())) return;
                        reached = std::max(reached, fraction);
                        heldPicture = rgb;
                        shown(rgb, w, h, fraction);
                    };
                    // The renderer made again for the plan now held (a visible-first plan's, or the full plan's): the old one,
                    // holding the CPU scene let go, first, the outlines' watch on it before it.
                    auto renderAnew = [&] {
                        if (gpu) {
                            const std::string why = async::GpuLane::cpuOnly(scene.plan);
                            gpuUsable = why.empty();
                            if (gpuUsable) gpu->prepare(scene.plan);
                            gpuPlan = scene.plan;
                        }
                        renderer = std::make_unique<async::Renderer>(scene.plan, *scene.cpuScene, gpuUsable ? gpu.get() : nullptr);
                        renderer->deviceRatio(deviceRatio);
                        outlines.watch(renderer.get(), id, width, height);
                        options.mode = gpu && gpuUsable ? mode : 0;
                        loaded = true;
                    };
                    if (!refining) startRefining();
                    else promoteSeen();
                    first.stop = [&] { return refining->ready.load() || refining->stageReady.load() || waiting(); };
                    first.drain = watch.drain;
                    first.checkpoint = nullptr;
                    first.checkpointSeconds = 0;
                    async::RenderOptions firstOptions = options;
                    firstOptions.watch = &first;
                    // On the card alone where there is one: the processor is left to the full geometry prepared meanwhile.
                    // Rendered on both, a dragon of 5.6 M subdivided triangles took 73 s to prepare instead of 36, and its full
                    // frame began that much later (2026-12-13). With no card, on half the processor's threads.
                    if (firstOptions.mode == 2) firstOptions.mode = 1;
                    else if (firstOptions.mode == 0) firstOptions.threads = std::max(1u, firstOptions.threads / 2);
                    // Its launches out cut short when it stops (the full geometry ready, an edit): its pictures are shown
                    // already, and the full frame waited behind them (11.8 s on the heavy dragon).
                    firstOptions.cutShortOnCancel = true;
                    bool stopped = false;
                    async::RenderResult coarse;
                    for (;;) {
                        try {
                            coarse = renderer->render(firstOptions);
                        } catch (const std::exception& e) {
                            // The coarse pass is only pictures: the full frame follows whatever became of it.
                            std::printf("MoonRay XPU2: coarse first pass stopped: %s\n", e.what());
                            coarse = {};
                        }
                        // The coarse frame done before the full geometry: its last picture stays meanwhile, unless an edit comes
                        // or the preview is stopped.
                        const bool whole = !coarse.rgba.empty() && !coarse.failed && !coarse.cancelled;
                        stopped = whole && coarse.drained;
                        while (!stopped && !refining->ready.load() && !refining->stageReady.load() && !waiting()) {
                            if (whole && watch.drain && watch.drain()) stopped = true;
                            else std::this_thread::sleep_for(std::chrono::milliseconds(5));
                        }
                        // The visible geometry at full detail (visibility first) before the full plan: rendered as the coarse pass
                        // is, its pictures from where that one came to.
                        if (stopped || waiting() || refining->ready.load() || !refining->stageReady.load()) break;
                        outlines.watch(nullptr, id, 0, 0);
                        renderer.reset();
                        loaded = false;
                        if (!takeStage()) break;
                        renderAnew();
                        hideBelow = std::min(reached, 0.25);
                        carryOn(reached);
                        std::printf("MoonRay XPU2: visibility first: the camera's geometry at full detail in %.2f s (%zu stand-ins left), "
                                    "the coarse pass rendered to %.0f%%\n",
                                    refining->stageSeconds, refining->stageStandIns, reached * 100.0);
                        std::fflush(stdout);
                    }
                    if (stopped) {
                        stoppedEarly = true;
                        result = std::move(coarse);
                        result.drained = true;
                        std::printf("MoonRay XPU2: stopped in the coarse first pass, its picture kept; the full geometry goes on being prepared\n");
                        std::fflush(stdout);
                    } else if (refining->ready.load()) {
                        const unsigned lighter = scene.plan->coarsened;
                        const double fullSeconds = std::chrono::duration<double>(Clock::now() - refining->began).count();
                        // The coarse renderer holds the coarse CPU scene: let go first, the outlines' watch on it before it.
                        outlines.watch(nullptr, id, 0, 0);
                        renderer.reset();
                        loaded = false;  // nothing renders till the full plan is on the card: as a load, it may overflow
                        takeRefined();
                        renderAnew();
                        // The full frame's pictures from where the coarse pass came to, but no later than a quarter of the way: a
                        // coarse frame done before the full geometry was ready would otherwise stand for the whole render.
                        hideBelow = std::min(reached, 0.25);
                        frameShown = false;
                        carryOn(reached);
                        std::printf("MoonRay XPU2: coarse first pass: %u meshes lighter, rendered to %.0f%%, its launches out finished in %.2f s; "
                                    "the full geometry ready in %.2f s; its picture goes on into the full frame's to %.0f%%\n", lighter, reached * 100.0,
                                    coarse.stopGpuSeconds, fullSeconds, blendUntil * 100.0);
                        std::fflush(stdout);
                    }
                }
                // A moved volume's baked grid made again on a worker (cpu::rebakeVolume) while the frame renders with the old
                // one moved along with it; once made, and nothing newer asked for, it is swapped into a copy of the plan (the
                // CPU's scenes and the card's meshes taken over, the grids sent again) and the frame renders anew, its
                // pictures from where they came to. A car turned whole waited 0.6 s on it before its first picture.
                if (!stoppedEarly && !scene.pendingBakes.empty() && !waiting()) {
                    const auto bakeBegan = Clock::now();
                    std::atomic<bool> bakeReady{false}, bakeCancel{false};
                    double reached = 0;
                    async::Watch first = watch;
                    const auto shown = watch.preview;
                    first.preview = [&reached, &heldPicture, &hideBelow, shown](const std::vector<float>& rgb, U32 w, U32 h, double fraction) {
                        reached = std::max(reached, fraction);
                        if (fraction >= hideBelow) heldPicture = rgb;  // shown (below)
                        shown(rgb, w, h, fraction);
                    };
                    first.stop = [&] { return bakeReady.load() || waiting(); };
                    // A stop by hand meanwhile ends the frame with what it has, the grid let go (made again with the next).
                    first.drain = watch.drain;
                    first.checkpoint = nullptr;
                    first.checkpointSeconds = 0;
                    async::RenderOptions firstOptions = options;
                    firstOptions.watch = &first;
                    const std::vector<unsigned> baking = scene.pendingBakes;
                    scene.pendingBakes.clear();
                    std::vector<std::pair<std::shared_ptr<cpu::VdbGridData>, volume::Grid>> made;
                    std::thread bakeThread([&, bakedFor = scene.plan] {
                        for (unsigned v : baking) made.push_back(cpu::rebakeVolume(*bakedFor, v, &bakeCancel));
                        bakeReady = true;
                    });
                    try {
                        async::RenderResult before = renderer->render(firstOptions);
                        if (before.drained && !before.failed && !before.rgba.empty()) {
                            stoppedEarly = true;
                            result = std::move(before);
                        }
                    } catch (const std::exception& e) {
                        std::printf("MoonRay XPU2: the frame before the volume's grid stopped: %s\n", e.what());
                    }
                    if (waiting() || stoppedEarly) bakeCancel = true;
                    bakeThread.join();
                    if (stoppedEarly) scene.pendingBakes = baking;  // made again with the next frame
                    bool whole = !stoppedEarly && !waiting() && made.size() == baking.size();
                    for (const auto& m : made) whole = whole && m.first != nullptr;
                    if (whole) {
                        auto next = std::make_shared<cpu::Plan>(*scene.plan);
                        for (size_t q = 0; q < baking.size(); ++q) {
                            const unsigned k = next->volumes[baking[q]].densityGrid;
                            next->volumeGrids[k] = made[q].first;
                            next->volumeGridViews[k] = made[q].second;
                        }
                        outlines.watch(nullptr, id, 0, 0);
                        renderer.reset();
                        scene.plan = next;
                        scene.cpuScene = std::make_unique<async::CpuScene>(scene.plan, std::move(*scene.cpuScene));
                        if (gpu && gpuUsable && !gpu->updatePlacements(scene.plan)) gpu->prepare(scene.plan);
                        gpuPlan = scene.plan;
                        renderer = std::make_unique<async::Renderer>(scene.plan, *scene.cpuScene, gpuUsable ? gpu.get() : nullptr);
                        renderer->deviceRatio(deviceRatio);
                        outlines.watch(renderer.get(), id, width, height);
                        hideBelow = std::min(reached, 0.25);
                        frameShown = false;
                        carryOn(reached);
                        std::printf("MoonRay XPU2: %zu moved volumes' grids made again in %.2f s on a worker; the frame rendered to %.0f%% meanwhile\n",
                                    baking.size(), std::chrono::duration<double>(Clock::now() - bakeBegan).count(), reached * 100.0);
                        std::fflush(stdout);
                    }
                }
                // XPU2 RT (Rhea): whether this realtime frame is Rhea's (said when it changes), and its frames: short frames of
                // persistent probes, each through XPU2's renderer with Rhea's samples a pixel, its picture published as the
                // frame's previews are, until a command comes (a camera move, an edit), a stop, or phase 2's samples reach
                // the frame's samples a pixel (as XPU2's realtime frame ends).
                // The kit's status reads these lines (native.execution_status): "XPU2 Rhea active" while Rhea renders realtime,
                // "XPU2 active" once a frame is XPU2's alone again.
                auto rheaFits = [&] {
                    const std::string why = !scene.plan->realtime ? std::string("not realtime")
                                            : !rheaWanted         ? std::string("XPU2 RT's engine is XPU2")
                                                                  : rhea::unsupported(*scene.plan);
                    if (why != rheaRefused) {
                        rheaRefused = why;
                        if (why.empty())
                            std::printf("MoonRay XPU2: realtime by Rhea (persistent probes; XPU2's samples where they do not hold)\n");
                        else
                            std::printf("MoonRay XPU2: frames by XPU2 alone, not Rhea's: %s\n", why.c_str());
                        std::fflush(stdout);
                    }
                    return why.empty();
                };
                const bool rheaNow = rheaFits();
                // A drag's step that XPU2 draws itself (a camera Rhea does not follow; XPU2 as XPU2
                // RT's engine): its first picture goes out before the next step is taken up, which is then the newest (the kit
                // writes it over the ones waiting). Each step stopped the one before it, so that where a first pass takes
                // longer than the 60 ms between two, nothing was seen until the mouse was let go (the user's coffee maker
                // through a dwVintageCamera, 2026-12-26: 46 steps and no picture). The release, an edit, any other command
                // stops it at once, as before; two seconds is the longest it keeps a step waiting. XPU2_SESSION_STEP_SHOWN=0:
                // each step stops the one before it.
                // The view whole in it, coarse first (RenderOptions::coarseFirst), and so in the first pictures of every other realtime
                // frame of XPU2's own, the release's, an edit's and at rest (the user, 2026-12-27: "yes do the coarse start for XPU2
                // RT"): its first launches' squares stood in its place. XPU2_SESSION_STEP_COARSE=1: the steps' and their release's
                // alone; =0: none.
                const bool own = !rheaNow && scene.plan->realtime, ownStep = own && rheaDragStep;
                static const int coarseSteps = [] { const char* v = std::getenv("XPU2_SESSION_STEP_COARSE"); return v ? std::atoi(v) : 2; }();
                options.coarseFirst = coarseStart = own && (coarseSteps > 1 || (coarseSteps && (ownStep || stepOfOwn)));
                stepOfOwn = ownStep;
                if (own) options.room = &pictureRoom;
                else pictureRoom = {};
                // A picture of an output, or for the denoiser, is made beside the thread that feeds the card, as Rhea's are: made on
                // it, a frame of 16 samples a pixel at 1920 x 1080 took 40 s with Denoised Beauty chosen, 10 s with the beauty.
                // XPU2_SESSION_RT_ASIDE=0: on it.
                // (A drag's step is stopped once its picture is out: the card's time is the denoiser's meanwhile.)
                options.picturesAside = own && !ownStep && envOn("XPU2_SESSION_RT_ASIDE", true);
                // The next step need not wait for what the card was given behind this one's picture.
                options.cutShortOnCancel = ownStep;
                options.cutOnCancel = own;  // (nor an edit, or the first step of a drag, for what this frame at rest gave it)
                // (A denoised picture of it on screen, or none asked for: the denoiser has the next in hand as it puts one out.)
                if (ownStep && command.enabled() && envOn("XPU2_SESSION_STEP_SHOWN", true))
                    watch.stop = [&, began = Clock::now(), before = denoisedOut.load()] {
                        if (!waiting()) return false;
                        return (handedOut && (!denoiser || denoisedOut != before || denoiser->idle())) || !command.step() ||
                               Clock::now() - began > std::chrono::seconds(2);
                    };
                auto rheaFrames = [&](const async::RenderOptions& base) {
                    async::RenderResult shown;
                    // Rhea's CPU work on XPU2's threads but one of the machine's, left free for Modo as low latency leaves it
                    // (the user, 2026-12-06: "at least one thread could be free"; it was at most 8).
                    {
                        const unsigned machine = std::max(1u, std::thread::hardware_concurrency());
                        rheaView.op.threads = std::max(1u, std::min(unsigned(base.threads), machine > 1 ? machine - 1 : 1u));
                    }
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_DRAG_HOLD")) rheaView.op.dragHold = std::atof(v);
                    rheaView.op.warp = envOn("XPU2_SESSION_RHEA_WARP", true);
                    // The warp as a mesh gradient (rhea/mesh_warp.h), its cells, depth jump and soft share; whether a warp may
                    // be the next warp's source (it was: a long drag went black).
                    rheaView.op.warpMesh = envOn("XPU2_SESSION_RHEA_WARP_MESH", true);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_WARP_CELL")) rheaView.op.warpCell = std::atof(v);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_WARP_JUMP")) rheaView.op.warpJump = std::atof(v);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_WARP_SOFT")) rheaView.op.warpSoft = std::atof(v);
                    rheaView.op.warpChain = envOn("XPU2_SESSION_RHEA_WARP_CHAIN", false);
                    // The drag's picture from colours kept on the surfaces (rhea/object_warp.h, DESIGN.md 30): on by default;
                    // its rays, rings and the store's cells (pixels a side). Off: the mesh gradient.
                    rheaView.op.objectSpace = envOn("XPU2_SESSION_RHEA_OBJECT_SPACE", true);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_RAYS")) rheaView.op.objectRays = size_t(std::max(1000.0, std::atof(v)));
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_RINGS")) rheaView.op.objectRings = unsigned(std::max(1, std::atoi(v)));
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LOOKUP_UP")) rheaView.op.objectLookupUp = std::max(-1, std::atoi(v));
                    rheaView.op.learnRaw = envOn("XPU2_SESSION_RHEA_LEARN_RAW", true);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_DEPTH_FILL")) rheaView.op.objectFillDepth = std::max(0.0, std::atof(v));
                    rheaView.op.objectAdaptive = envOn("XPU2_SESSION_RHEA_ADAPTIVE", true);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_ADAPT_COLOUR")) rheaView.op.objectAdaptColour = std::max(0.0, std::atof(v));
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_STORE_SCALE")) rheaView.op.storeScale = std::max(0.5, std::atof(v));
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_GRAZING")) rheaView.op.storeGrazing = std::max(1.0, std::atof(v));
                    // The user's composite (2026-11-22): light and albedo apart in the store, the albedo finer.
                    rheaView.op.storeAlbedo = envOn("XPU2_SESSION_RHEA_STORE_ALBEDO", false);
                    // An investigation: each phase one's colour, depth and state written into this folder (phase1-<n>.bin).
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_PHASE1_DUMP")) rheaView.op.phaseOneDump = v;
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_PICTURE_CHECK"); v && *v && *v != '0')
                        rheaView.op.pictureCheck = true, rheaView.op.pictureCheckFolder = std::strcmp(v, "1") ? v : "";
                    // View-dependent light (rhea/DESIGN.md 35): a surface's specular light made again for each view from the
                    // light reflected toward it (needs the /rhea_diffuse output). Its reflectance's most and the share of a
                    // cell's samples that must know their reflection.
                    // On by default since 2026-12-16 (rhea/DESIGN.md 49): the error 13% lower on the car, 37 to 88% behind it,
                    // 4% on the dragon, against XPU2's own frames; its time the same.
                    rheaView.op.specular = envOn("XPU2_SESSION_RHEA_SPECULAR", true);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_SPEC_MAX")) rheaView.op.specMax = std::max(0.0, std::atof(v));
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_SPEC_SHARE")) rheaView.op.specShare = std::clamp(std::atof(v), 0.0, 1.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_SPEC_BLUR")) rheaView.op.specBlur = std::clamp(std::atof(v), 0.0, 3.0);
                    rheaView.op.specTrace = envOn("XPU2_SESSION_RHEA_SPEC_TRACE", false);
                    // The specular light seen never shown as it was: the rest of the light plus the reflection made for this view.
                    rheaView.op.specDecouple = envOn("XPU2_SESSION_RHEA_SPEC_DECOUPLE", false);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_SPEC_STRENGTH")) rheaView.op.specStrength = std::clamp(std::atof(v), 0.0, 1.0);
                    // The scene's lights' highlights made again for each view (ObjectWarp::Options::specLights).
                    rheaView.op.specLights = envOn("XPU2_SESSION_RHEA_SPEC_LIGHTS", false);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_SPEC_LIGHT_PICK")) rheaView.op.specLightPick = std::clamp(std::atoi(v), 1, 64);
                    // A first look lit by the scene's lights, shadows by a shadow ray a sample (ObjectWarp::Options::firstLight).
                    rheaView.op.firstLight = envOn("XPU2_SESSION_RHEA_FIRST_LIGHT", false);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_FIRST_LIGHT_SAMPLES")) rheaView.op.firstLightSamples = std::clamp(std::atoi(v), 1, 16);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_FIRST_LIGHT_PICK")) rheaView.op.firstLightPick = std::clamp(std::atoi(v), 1, 64);
                    // Edges by object and crease (rhea/DESIGN.md 38), and cells of one object each.
                    rheaView.op.objectEdges = envOn("XPU2_SESSION_RHEA_OBJECT_EDGES", false);
                    rheaView.op.storeObjects = envOn("XPU2_SESSION_RHEA_STORE_OBJECTS", true);
                    // The cache smoothed by what it has learned: the samples a size must hold about a point to keep its weight.
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_CACHE_SMOOTH")) rheaView.op.storeSmoothSamples = std::clamp(std::atof(v), 0.0, 1e6);
                    // Partly present surfaces learned (a texture's presence under 1): ObjectStore::Options::learnPartial.
                    rheaView.op.storeLearnPartial = envOn("XPU2_SESSION_RHEA_LEARN_PARTIAL", false);
                    // The light alone in the store, a view's colours made from the materials and what they reflect (rhea/DESIGN.md
                    // 50; whether it is this scene's look: rheaSetLook): how much of its noise a cell's difference must pass to be
                    // kept, the reflections' strength, their bounces and the surfaces of glass gone through, the lights in the
                    // broad ones.
                    rheaView.op.learning = envOn("XPU2_SESSION_RHEA_LEARN", true);
                    // Its outlines smoothed by this many more rays a pixel, for what they meet alone (0: FXAA).
                    rheaView.objectWarp.op.edgeRays = rheaView.op.light ? 4 : 0;
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_EDGE_RAYS")) rheaView.objectWarp.op.edgeRays = std::clamp(std::atoi(v), 0, 16);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_EDGE_CONTRAST")) rheaView.objectWarp.op.edgeContrast = std::clamp(std::atof(v), 0.0, 1.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_STEP_AGREE")) rheaView.objectWarp.op.stepAgree = std::clamp(std::atof(v), 0.0, 1.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_NOISE")) rheaView.op.lightNoise = std::clamp(std::atof(v), 0.0, 100.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_STRENGTH")) rheaView.op.lightStrength = std::clamp(std::atof(v), 0.0, 1.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_BOUNCES")) rheaView.objectWarp.op.lightBounces = std::clamp(std::atoi(v), 0, 4);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_PANES")) rheaView.objectWarp.op.lightPanes = std::clamp(std::atoi(v), 0, 12);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_NARROW")) rheaView.objectWarp.op.lightNarrow = std::clamp(std::atof(v), 0.0, 1.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_LOBES")) rheaView.objectWarp.op.lightLobes = std::clamp(std::atoi(v), 1, 16);
                    rheaView.objectWarp.op.lightGlints = envOn("XPU2_SESSION_RHEA_LIGHT_GLINTS", true);
                    rheaView.objectWarp.op.lightAngles = envOn("XPU2_SESSION_RHEA_LIGHT_ANGLES", true);
                    rheaView.objectWarp.op.lightCore = envOn("XPU2_SESSION_RHEA_LIGHT_CORE", false);
                    rheaView.objectWarp.op.lightWhole = envOn("XPU2_SESSION_RHEA_LIGHT_WHOLE", true);
                    rheaView.objectWarp.op.backdrop = envOn("XPU2_SESSION_RHEA_BACKDROP", true);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_SPREAD")) rheaView.objectWarp.op.lightSpread = std::clamp(std::atoi(v), 0, 16);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_CONTRAST")) rheaView.objectWarp.op.lightContrast = std::clamp(std::atof(v), 0.0, 1.0);
                    rheaView.objectWarp.op.lightSorted = envOn("XPU2_SESSION_RHEA_LIGHT_SORT", true);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_GUESS")) rheaView.objectWarp.op.lightGuess = std::clamp(std::atoi(v), 0, 256);
                    rheaView.objectWarp.op.lightFirst = envOn("XPU2_SESSION_RHEA_LIGHT_FIRST", rheaView.objectWarp.op.lightFirst);
                    rheaView.objectWarp.op.lightShadows = envOn("XPU2_SESSION_RHEA_LIGHT_SHADOWS", rheaView.objectWarp.op.lightShadows);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_SHADOW_LAMPS")) rheaView.objectWarp.op.lightShadowLamps = std::clamp(std::atoi(v), 0, 64);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_SHADOW_FAR")) rheaView.objectWarp.op.lightShadowFar = std::clamp(std::atoi(v), 0, 64);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_SHADOW_KEEP")) rheaView.objectWarp.op.lightShadowKeep = std::clamp(std::atof(v), 0.0, 1.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_PLAIN")) rheaView.objectWarp.op.lightPlain = std::clamp(std::atof(v), 0.0, 2.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_WIDE")) rheaView.objectWarp.op.lightWide = std::clamp(std::atoi(v), 0, 6);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_GLINT")) rheaView.objectWarp.op.lightGlint = std::clamp(std::atof(v), 0.0, 1.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_GLINT_LEAST")) rheaView.objectWarp.op.lightGlintLeast = std::clamp(std::atof(v), 0.0, 1.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_SHOW")) rheaView.objectWarp.op.lightShow = std::clamp(std::atoi(v), 0, 3);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_LIGHT_BESIDE")) rheaView.op.lightBeside = std::clamp(std::atof(v), 0.0, 10.0);
                    rheaView.op.storeSparse = envOn("XPU2_SESSION_RHEA_SPARSE", true);  // on by default (the user, 2026-11-28: it works, Rhea faster)
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_SPARSE_TOLERANCE")) rheaView.op.storeSparseTolerance = std::clamp(std::atof(v), 0.0, 10.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_SPARSE_MIN")) rheaView.op.storeSparseMinWeight = std::clamp(std::atof(v), 0.0, 1000.0);
                    // Phase one's light smoothed over its surfaces (rhea/DESIGN.md 39), and its settings.
                    rheaView.op.smooth = envOn("XPU2_SESSION_RHEA_SMOOTH", false);
                    // Rhea Draft (rhea/DESIGN.md 42): black lines over smooth light; on by the kit's Draft (draft.txt) or here.
                    rheaDraftEnv = envOn("XPU2_SESSION_RHEA_DRAFT", false);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_DRAFT_LINE")) {
                        float c[3] = {0, 0, 0};
                        if (std::sscanf(v, "%f,%f,%f", &c[0], &c[1], &c[2]) == 3)
                            for (int k = 0; k < 3; ++k) rheaView.objectWarp.op.lineColour[k] = rheaDraftLine[k] = c[k];
                    }
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_DRAFT_SAMPLES")) rheaDraftSamples = std::clamp(std::atoi(v), 1, 4);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_DRAFT_CREASE")) rheaDraftCrease = std::clamp(std::atof(v), 0.0, 1.0);
                    // The lines' width in pixels (0: one a 1100 pixels of the view's width).
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_DRAFT_WIDTH")) rheaView.objectWarp.op.lineApart = std::clamp(std::atof(v), 0.0, 8.0);
                    // The lines faded with distance: none at this many times the view's median depth (object_warp.h; 0: no fade).
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_DRAFT_FADE")) rheaView.objectWarp.op.lineFade = std::clamp(std::atof(v), 0.0, 100.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_DRAFT_OPACITY")) rheaView.objectWarp.op.lineOpacity = float(std::clamp(std::atof(v), 0.0, 1.0));
                    // Rhea Draft's vector look (object_warp.h Options::vector): on unless 0; its bands (0 smooth), paper's
                    // light, and the share over the gradient a highlight shows from.
                    rheaView.objectWarp.op.vector = envOn("XPU2_SESSION_RHEA_DRAFT_VECTOR", true);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_DRAFT_BANDS")) rheaView.objectWarp.op.vectorBands = std::clamp(std::atoi(v), 0, 16);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_DRAFT_PAPER")) rheaView.objectWarp.op.paper = float(std::clamp(std::atof(v), 0.0, 100.0));
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_DRAFT_HIGHLIGHT")) rheaView.objectWarp.op.highlightFrom = std::clamp(std::atof(v), 0.01, 4.0);
                    // Its contrast, saturation and the far surfaces' lift toward paper (object_warp.h Options).
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_DRAFT_CONTRAST")) rheaView.objectWarp.op.vectorContrast = std::clamp(std::atof(v), 0.25, 4.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_DRAFT_SATURATION")) rheaView.objectWarp.op.vectorSaturation = std::clamp(std::atof(v), 0.0, 3.0);
                    rheaView.objectWarp.op.vectorMaterialAlbedo = envOn("XPU2_SESSION_RHEA_DRAFT_MATERIAL_ALBEDO", true);
                    // Its textures posterized (object_warp.h Options::poster, rhea/posterized.h): on unless 0; the bake's
                    // texels a side and its colours.
                    rheaView.objectWarp.op.poster = envOn("XPU2_SESSION_RHEA_POSTER", true);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_POSTER_SIZE")) rheaView.objectWarp.op.posterSize = std::clamp(std::atoi(v), 8, 512);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_POSTER_LEVELS")) rheaView.objectWarp.op.posterLevels = std::clamp(std::atoi(v), 1, 4);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_DRAFT_LIFT")) rheaView.objectWarp.op.vectorLift = std::clamp(std::atof(v), 0.0, 1.0);
                    // Its shading and highlights softened: a Gaussian's sigma in fine-grid nodes (0: none).
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_VECTOR_BLUR")) rheaView.objectWarp.op.vectorBlur = std::clamp(std::atof(v), 0.0, 32.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_VECTOR_BLUR_CREASE")) rheaView.objectWarp.op.vectorBlurCrease = std::clamp(std::atof(v), -1.0, 1.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_VECTOR_GLASS")) rheaView.objectWarp.op.vectorGlass = std::clamp(std::atof(v), 0.0, 4.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_VECTOR_FLOOR")) rheaView.objectWarp.op.vectorFloor = std::clamp(std::atof(v), 0.0, 1.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_VECTOR_DEBUG")) rheaView.objectWarp.op.vectorDebug = v;
                    rheaView.op.learnSpecular = envOn("XPU2_SESSION_RHEA_LEARN_SPECULAR", false);
                    // The coarse first picture left out of a view the store knows this share of (object_warp.h; 0: always shown).
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_SKIP_COARSE")) rheaView.objectWarp.op.skipCoarseKnown = std::clamp(std::atof(v), 0.0, 1.0);
                    // XPU2's samples in Rhea Draft: 0 the picture stays drawn (they teach the store, its colours redrawn),
                    // 1 XPU2's picture fades in as it converges (progressive).
                    rheaDraftXpu2 = envOn("XPU2_SESSION_RHEA_DRAFT_XPU2", true);
                    // Rhea Draft at rest: the seconds its vector look takes to give way to the radiance cache's colours, XPU2's
                    // samples fading in over them (object_warp.h Options::vectorMix; 0: the vector look stays under XPU2).
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_DRAFT_SETTLE")) rheaDraftSettle = std::clamp(std::atof(v), 0.0, 30.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_SMOOTH_PASSES")) rheaView.op.smoothPasses = std::clamp(std::atoi(v), 0, 6);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_SMOOTH_DEPTH")) rheaView.op.smoothDepth = std::max(1e-4, std::atof(v));
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_SMOOTH_NORMAL")) rheaView.op.smoothNormal = std::max(0.0, std::atof(v));
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_SMOOTH_LIGHT")) rheaView.op.smoothLight = std::max(1e-3, std::atof(v));
                    // XPU2's samples filtered before they are stored (rhea/DESIGN.md 40), and its settings.
                    rheaView.op.sampleFilter = envOn("XPU2_SESSION_RHEA_SAMPLE_FILTER", true);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_FILTER_RADIUS")) rheaView.op.filterRadius = std::clamp(std::atoi(v), 0, 4);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_FILTER_RANGE")) rheaView.op.filterRange = std::max(0.1, std::atof(v));
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_FILTER_NOISE")) rheaView.op.filterNoise = std::max(1e-3, std::atof(v));
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_CREASE_COS")) rheaView.op.creaseCos = std::clamp(std::atof(v), -1.0, 1.0);
                    // Phase one's finished picture through screen-space anti-aliasing (FXAA; the user, 2026-11-22).
                    rheaView.op.objectAntialias = envOn("XPU2_SESSION_RHEA_AA", true);
                    // Its rays four at a time where the scene is triangles alone (Embree's packets).
                    rheaView.op.objectPackets = envOn("XPU2_SESSION_RHEA_PACKETS", true);
                    // Realtime's first frame: a first look from the hits' material colours (the user, 2026-11-22: "when RT
                    // gets turned on first, it doesn't use Rhea, it goes straight to standard RT XPU2").
                    rheaView.op.objectFirstLook = envOn("XPU2_SESSION_RHEA_FIRST_LOOK", true);
                    const auto began = Clock::now();
                    async::GpuLane* lane = gpu && gpuUsable ? gpu.get() : nullptr;
                    // Rhea draws the camera's moves (phase one, from the store), XPU2 the camera at rest (rhea/DESIGN.md 24): a
                    // move is the camera's change since the last frame. (Rhea's own frames of persistent probes, off since the
                    // user's 2026-11-22 "probes off is better", left XPU2 on 2026-12-12.)
                    // An item moved by its transform counts as a move (rheaItemMoves): phase one draws it where it now is.
                    const bool moving = !restAlone && (rheaView.movedSince(*scene.plan) || rheaItemMoves());
                    rheaView.see(*scene.plan);
                    // Rhea's first pictures denoised in the Beauty view (rheaDenoiseNow): its frame, and XPU2's pictures folded
                    // into it or into the warp while XPU2's frame is short of rheaDenoiseBelow; the warp (a mesh gradient,
                    // already smooth) and XPU2's frame at rest as they are.
                    const bool rheaDenoise = envOn("XPU2_SESSION_RHEA_DENOISE", true);
                    double rheaDenoiseBelow = 0.5;
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_DENOISE_BELOW")) rheaDenoiseBelow = std::atof(v);
                    auto publish = [&](const async::RenderResult& r, double fraction, bool denoise) {
                        if (watch.previewAov && watch.previewAov() && watch.previewResult) {
                            rheaDenoiseNow = rheaDenoise && denoise;
                            watch.previewResult(r, fraction);
                            rheaDenoiseNow = false;
                        } else if (watch.preview) {
                            std::vector<float> rgb(size_t(width) * height * 3);
                            for (size_t i = 0; i < size_t(width) * height; ++i)
                                for (int c = 0; c < 3; ++c) {
                                    const float v = r.rgba[i * 4 + c];
                                    rgb[i * 3 + c] = std::isfinite(v) ? v : 0.0f;
                                }
                            watch.preview(rgb, width, height, fraction);
                        }
                    };
                    // A camera move's first picture (rhea/DESIGN.md 26): the last one moved into the new view at once, before
                    // any of the GPU's work, so that a drag follows the mouse step by step whatever a frame costs.
                    bool warpedNow = false;
                    // How long since the last camera move began (each stamped as it begins): a drag's steps come about 60 to
                    // 80 ms apart, the test scene's separate moves 0.33 s.
                    const auto moveBegan = Clock::now();
                    const double sinceLastMove = rheaMoveSeen ? std::chrono::duration<double>(moveBegan - rheaLastMove).count() : 1e9;
                    if (moving) rheaLastMove = moveBegan, rheaMoveSeen = true;
                    // Phase one for the camera: the drag's picture, streamed (the colours on the surfaces, rhea/object_warp.h:
                    // the coarse grid's picture, then ring by ring), each picture shown as it lands, the next move stopping it.
                    // finishing: the stream the last frame did not finish, for the camera where it stopped (the mouse let go),
                    // its pictures shown only past those already on screen.
                    auto phaseOne = [&](bool finishing) {
                        const auto warpBegan = Clock::now();
                        rheaView.traceScene = scene.cpuScene.get();
                        unsigned stage = 0;
                        const unsigned already = finishing ? rheaStagesShown : 0;
                        // The view the kit shows, looked up once (each lookup reads its view.txt): its outputs, or the beauty.
                        const bool viaResult = watch.previewAov && watch.previewAov() && watch.previewResult;
                        std::vector<float> rgb;
                        auto show = [&](const async::RenderResult& r) {
                            if (viaResult) watch.previewResult(r, 0.0);
                            else if (watch.preview) {
                                rgb.resize(size_t(width) * height * 3);
                                for (size_t i = 0; i < size_t(width) * height; ++i)
                                    for (int c = 0; c < 3; ++c) {
                                        const float v = r.rgba[i * 4 + c];
                                        rgb[i * 3 + c] = std::isfinite(v) ? v : 0.0f;
                                    }
                                watch.preview(rgb, width, height, 0.0);
                            }
                        };
                        bool shownStage = false;
                        // A drag's step and its release, a material's edit: its coarse picture and its finished one alone (rheaEarlyPhaseOne's ringsShown).
                        const bool ringsShown = !(rheaDragStep || rheaAtOnce) || envOn("XPU2_SESSION_RHEA_DRAG_RINGS", false);
                        rheaView.onStage = [&](const async::RenderResult& picture) {
                            // A ring's picture the kit has no room for yet (it takes one at a time) is left out, not made.
                            if (++stage > already && (stage == 1 || ringsShown) && !(useShared && !sharedReady())) {
                                show(picture);
                                rheaView.publishedWarp();
                                shownStage = true;
                            }
                            return (rheaDragStep && rheaDragFinish) || !(watch.stop && watch.stop());  // (rheaDragFinish)
                        };
                        rheaUseCard(true);
                        const unsigned ringsWas = rheaView.op.objectRings;
                        if (!ringsShown) rheaView.op.objectRings = 1;  // its rings unseen: one ring (rheaEarlyPhaseOne)
                        rheaView.objectWarp.op.stepHalf = rheaDragStep && rheaStepHalf ? 1 : 0;
                        const async::RenderResult* first = rheaView.warpTo(*scene.plan);
                        rheaView.objectWarp.op.stepHalf = 0;
                        rheaView.op.objectRings = ringsWas;
                        // The CPU scene is the session's, made again on edits; the card's hits are for this view alone.
                        rheaView.onStage = nullptr, rheaView.traceScene = nullptr;
                        rheaUseCard(false);
                        if (!first) return false;
                        // The finished picture shown whatever: the kit takes one picture at a time, and one it had not taken yet
                        // kept the next out (a ring's picture stayed on screen in its place). It waits for the kit, 50 ms at most.
                        if (shownStage) {
                            const auto until = Clock::now() + std::chrono::milliseconds(50);
                            while (useShared && !sharedReady() && Clock::now() < until) std::this_thread::sleep_for(std::chrono::milliseconds(1));
                        }
                        show(*first);
                        rheaView.publishedWarp();
                        rheaPhaseOneDone = rheaView.warpComplete();
                        rheaStagesShown = std::max(already, rheaPhaseOneDone ? stage + 1 : stage);
                        const double took = std::chrono::duration<double>(Clock::now() - warpBegan).count();
                        if (rheaView.objectDrawn) {
                            const rhea::ObjectWarp& ow = rheaView.objectWarp;
                            rheaKnown = std::max(0.0, 1.0 - ow.unknown - ow.firstLooks);  // the store's own, not the first look
                            rheaStatus(rheaKnown, false);
                            std::printf("MoonRay XPU2: Rhea: %s from the surfaces' colours in %.3f s (first picture %.3f s, %u pictures%s; %zu rays, "
                                        "%zu of them at edges, every %u pixels%s, %zu on the graphics card in %.1f ms; %.0f%% of rays unknown to the store, "
                                        "%zu cells in it; coarse rays %.1f ms, "
                                        "coarse picture %.1f ms, rings' rays %.1f ms, rings' pictures %.1f ms, FXAA %.1f ms, shown %.1f ms)\n",
                                        finishing ? "the stopped picture finished" : "the camera's picture", took, ow.firstSeconds, ow.stages,
                                        rheaPhaseOneDone ? "" : ", stopped by the next move", ow.rays, ow.edgeRays, ow.stride,
                                        ow.packetsUsed ? ", four at a time" : "", ow.cardRays, ow.cardSeconds * 1e3, ow.unknown * 100.0, rheaView.store.cells(),
                                        ow.coarseRaySeconds * 1e3, ow.coarsePictureSeconds * 1e3, ow.ringRaySeconds * 1e3, ow.ringPictureSeconds * 1e3,
                                        ow.fxaaSeconds * 1e3, ow.stageSeconds * 1e3);
                            std::printf("MoonRay XPU2: Rhea: phase one's view: %.1f%% from the store, %.1f%% first look, %.1f%% unknown (%zu cells)\n",
                                        std::max(0.0, 1.0 - ow.unknown - ow.firstLooks) * 100.0, ow.firstLooks * 100.0, ow.unknown * 100.0,
                                        rheaView.store.cells());
                        } else {
                            const rhea::MeshWarp& mw = rheaView.warpMeshInfo();
                            std::printf("MoonRay XPU2: Rhea: the last picture moved to the camera in %.3f s (%.0f%% of it landed; mesh %zu points, "
                                        "%zu triangles, cells of %u, built in %.3f s)\n",
                                        took, rheaView.warpShare * 100.0, mw.valid() ? mw.vertexCount : size_t(0),
                                        mw.valid() ? mw.triangleCount : size_t(0), mw.cellSize, mw.buildSeconds);
                        }
                        std::fflush(stdout);
                        return true;
                    };
                    if (moving) {
                        if (rheaEarlyDone) warpedNow = rheaView.hasWarp();  // shown ahead of the GPU
                        else if (phaseOne(false)) warpedNow = true;
                        // In a drag (this move within 0.15 s of the last), the next step looked for a moment before
                        // any of the GPU's work: it comes about 60 ms after this one, and a GPU frame begun takes longer to stop
                        // than the warp takes (0.2 s at 720p). A move on its own goes to the GPU at once: held, the test
                        // scene's moves 0.3 s apart lost a quarter of XPU2's time and doubled their error.
                        // A step of a drag the kit follows (rheaDragStep): phase one alone, XPU2 held until the next command, the
                        // next step or the release (the user, 2026-11-22: no XPU2 during drags), the card left to phase one's
                        // first hits. Held XPU2_SESSION_RHEA_DRAG_WAIT seconds at most (5): the mouse held still that long is a
                        // camera at rest, and XPU2's frame begins.
                        // (Not where the store is filling: XPU2's frame begins at once, rheaFillUnknown.)
                        // (Nor in one that the picture stands through: it has been held as long as it is to be, rheaStillWait.)
                        const bool dragAlone = warpedNow && rheaDragStep && rheaDragAlone && !rheaFilling && !still.on;
                        if (dragAlone || (!rheaFilling && warpedNow && rheaView.op.dragHold > 0 && sinceLastMove < 0.15)) {
                            const double holdFor = dragAlone ? rheaDragWait : rheaView.op.dragHold;
                            const auto held = Clock::now();
                            while (std::chrono::duration<double>(Clock::now() - held).count() < holdFor) {
                                if (watch.stop && watch.stop()) {
                                    if (!still.on) rheaView.keepScreenPublished(*scene.plan);
                                    rheaView.keepLast(*scene.plan);
                                    rheaUnfinished = true;  // the warp on screen
                                    shown.cancelled = true;
                                    return shown;
                                }
                                std::this_thread::sleep_for(std::chrono::milliseconds(2));
                            }
                        }
                    }
                    // No move, while the last frame stopped short with its warp (or its fade) on screen for this camera:
                    // the mouse let go, Modo telling of the camera once more where the drag left it (the user,
                    // 2026-11-22, "the fade should also occur on mouse release as well when XPU2 realtime takes over").
                    // XPU2's frame fades in over what is on screen, as after a move; else it is XPU2's own.
                    if (!moving) {
                        const bool release = rheaUnfinished && rheaView.hasWarp();
                        if (!release) {
                            rheaView.dropWarp();
                            // Nothing to warp (an edit, the scene told again): XPU2's frame fades in over what is on screen
                            // for this camera, as after a move, not its first pictures black where its samples have not
                            // reached (the user, 2026-11-22: "there are moments when black blocks start generating from
                            // xpu2, which shouldn't occur").
                            if (envOn("XPU2_SESSION_RHEA_EDIT_FADE", true)) rheaView.screenWarp(*scene.plan);
                        }
                        // Phase one stopped part way by the release: it finishes first (the user, 2026-11-22: "rhea should
                        // finish its phase one then have xpu2 gracefully follow"), then XPU2's frame fades in over it.
                        else if (!rheaPhaseOneDone && phaseOne(true)) warpedNow = true;
                    }
                    rheaUnfinished = false;
                    // What was pulled has come to rest: where something of the picture is another for it, and the tiles beside those, XPU2 has it to do anew.
                    // What it was not done with before is so still, and the rest of a picture it was not done with goes on from its film after them.
                    bool filmGoesOn = !moving;  // (the film of a frame of this very plan)
                    if (still.on) {
                        std::vector<std::uint8_t> others;
                        gpu->use();
                        const bool told = rheaView.objectWarp.laid && rheaView.hasWarp() && async::StepCard::of(*gpu).others(others) && rheaView.laidOnScreen(*scene.plan, others);
                        size_t many = 0;
                        if (!told) unfinished.known = false;
                        else if (unfinished.known) {
                            const int tx = int(width + 7) / 8, ty = int(height + 7) / 8;
                            unfinished.tiles.resize(size_t(tx) * ty, 0);
                            std::vector<std::uint8_t> touched(unfinished.tiles.size(), 0);
                            for (size_t i = 0; i < others.size(); ++i) touched[i / width / 8 * size_t(tx) + i % width / 8] |= others[i] == 2;
                            for (int y = 0; y < ty; ++y)
                                for (int x = 0; x < tx; ++x)
                                    for (int k = 0; k < 9 && !unfinished.tiles[size_t(y) * tx + x]; ++k) {
                                        const int xx = x + k % 3 - 1, yy = y + k / 3 - 1;
                                        if (xx >= 0 && yy >= 0 && xx < tx && yy < ty && touched[size_t(yy) * tx + xx]) unfinished.tiles[size_t(y) * tx + x] = ~std::uint64_t(0);
                                    }
                            for (const std::uint64_t tile : unfinished.tiles) many += tile != 0;
                            // (Nearly all of it: a frame of the whole picture is sooner done than one of its parts and another of the rest.)
                            if (many * 4 > unfinished.tiles.size() * 3) unfinished.known = unfinished.rest = false;
                        }
                        if (unfinished.known) filmGoesOn = lane && renderer && lane->filmIs(filmLeft.plan) && renderer->takes(std::move(filmLeft.left), unfinished.tiles);
                        if (unfinished.rest && !filmGoesOn) unfinished.known = unfinished.rest = false;  // (nothing that XPU2 had is there any more)
                        filmGone();
                        std::printf("MoonRay XPU2: Rhea: what was pulled has come to rest: %s (%zu of %zu tiles)\n",
                                    !unfinished.known  ? "all of the picture is XPU2's to refine"
                                    : unfinished.rest  ? "XPU2 refines where the picture is another for it, then goes on with the rest"
                                                       : "XPU2 refines where the picture is another for it",
                                    many, unfinished.tiles.size());
                        stillOver();
                        if (!waiting()) stillAhead(true);  // (what was pulled once is pulled again)
                    } else if (restAlone && filmLeft.left.film) {
                        // (Stopped for a pull that did not come: with every sample there is.)
                        filmGoesOn = lane && renderer && lane->filmIs(filmLeft.plan) && renderer->takes(std::move(filmLeft.left), std::vector<std::uint64_t>(unfinished.tiles.size(), 0));
                        if (!filmGoesOn) unfinished.known = unfinished.rest = false;
                        filmGone();
                    } else if (!restAlone && viewKnown() && !waiting()) stillAhead(true);
                    // The pictures of XPU2's frame: the warp folded in where there is one.
                    const bool warpOnly = rheaView.hasWarp();
                    // Parts of the picture alone (rhea/DESIGN.md 72): the region that is set, in each frame at rest; or the whole of it gone on with, the
                    // region taken away.
                    // Or what is not done of it.
                    const bool parts = warpOnly && (part.on || (partTold && !moving) || unfinished.known);
                    const bool whole = parts && !part.on && unfinished.known && unfinished.rest && !unfinished.any();  // the rest of the picture
                    // The completion fade (rhea/DESIGN.md 29, the user's design, 2026-11-22): after a move XPU2's frame
                    // finishes its seed region by region, the regions where the warp is likely worst first
                    // (RenderOptions::regionalBatch, Realtime::warpRegions); a region shows only once finished (every sample of
                    // its seed in), fading in over fadeSeconds, feathered inward from its edges; XPU2's samples short of
                    // that never show (no squares of the devices' progress). The frame ends as XPU2's own picture.
                    // XPU2_SESSION_RHEA_COMPLETION=0: XPU2's samples blended into the warp as they come (mergeWarp).
                    // XPU2's light as it comes (rhea/DESIGN.md 41; the user, 2026-11-27: "Rhea takes too long to show all of
                    // its light samples, the older progressive/incremental way was better"): every picture each pixel's
                    // samples so far over phase one counted as prior samples (Realtime::progressive), no region waiting for
                    // its seed; the frame ends on XPU2's own picture. XPU2_SESSION_RHEA_PROGRESSIVE=0: the regions' fade
                    // below. XPU2_SESSION_RHEA_PROGRESSIVE_PRIOR: phase one's samples (8).
                    rheaReadDraft();
                    // Rhea Draft with no region, XPU2's picture not wanted: the drawing stays, redrawn from the store as XPU2
                    // teaches it (twice a second, and at the frame's end); with a region, XPU2 renders inside it alone
                    // (RenderOptions::share), the drawing outside (Realtime::progressive shows phase one where XPU2 has no
                    // samples).
                    const bool draftDrawn = rheaDraftOn && warpOnly && !rheaDraftRegionOn && !rheaDraftXpu2;
                    const bool draftRegion = rheaDraftOn && warpOnly && rheaDraftRegionOn;
                    auto lastDraftDrawn = Clock::now();
                    std::function<void(async::RenderResult&, double)> showDraft;  // showPicture, once it is made
                    auto redrawDraft = [&](double fraction) {
                        async::RenderResult d;
                        rheaView.traceScene = scene.cpuScene.get();
                        const bool made = rheaView.warpInto(*scene.plan, d);
                        rheaView.traceScene = nullptr;
                        if (made && showDraft) showDraft(d, fraction);
                        lastDraftDrawn = Clock::now();
                    };
                    // The completion fade by default since 2026-12-06 (the user: after a release, each of XPU2's cells should
                    // fade in once it is done, chosen over the progressive blend): XPU2_SESSION_RHEA_PROGRESSIVE=1 for the blend.
                    const bool progressive = warpOnly && !parts && envOn("XPU2_SESSION_RHEA_PROGRESSIVE", false);
                    // Phase one's picture as 2 of XPU2's samples (it was 8): XPU2's first pass already shows, the picture
                    // sharpening pass by pass after a drag's release, so that the user sees XPU2 at work (the user,
                    // 2026-12-06: after releasing a camera drag "it seems like it's doing all at once").
                    double progressivePrior = 2.0;
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_PROGRESSIVE_PRIOR")) progressivePrior = std::max(0.0, std::atof(v));
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_PROGRESSIVE_PART")) rheaView.op.progressivePart = std::max(0.1, std::atof(v));
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_PROGRESSIVE_KEEP")) rheaView.op.progressiveKeep = std::clamp(std::atof(v), 0.0, 1.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_PROGRESSIVE_SPREAD")) rheaView.op.progressiveSpread = std::max(0.0, std::atof(v));
                    // The fade by coverage (rhea_realtime.h progressiveCover): its reach in pixels at 1280 wide (0: off) and hold.
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_PROGRESSIVE_COVER")) rheaView.op.progressiveCover = std::clamp(std::atof(v), 0.0, 128.0);
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_PROGRESSIVE_COVER_HOLD")) rheaView.op.progressiveCoverHold = std::clamp(std::atof(v), 0.0, 1000.0);
                    const bool completion = warpOnly && !parts && !progressive && envOn("XPU2_SESSION_RHEA_COMPLETION", true);
                    const auto lightBegan = Clock::now();
                    double lastLightSaid = -1;
                    // How much of the view shows XPU2's light (a line every 0.25 s; measured, rhea/DESIGN.md 41).
                    auto sayLight = [&](double share) {
                        const double t = std::chrono::duration<double>(Clock::now() - lightBegan).count();
                        if (lastLightSaid >= 0 && t - lastLightSaid < 0.25 && share < 1.0) return;
                        lastLightSaid = t;
                        std::printf("MoonRay XPU2: Rhea: XPU2's light on %.1f%% of the view at %.2f s\n", share * 100.0, t);
                        std::fflush(stdout);
                    };
                    double fadeSeconds = 0.5;  // a finished cell fades in over half a second (the user, 2026-12-06; it was 0.2)
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_FADE_SECONDS")) fadeSeconds = std::max(0.0, std::atof(v));
                    // Each region as it finishes, feathered, blended with phase one by the head start (Realtime::headStart):
                    // the user, 2026-11-22, "the fade in should be smarter, filling in batches of areas instead of waiting
                    // for the buckets to refine" (the car's whole seed took 29 s). XPU2_SESSION_RHEA_FADE_WHOLE=1: the fade
                    // once XPU2's whole grid is in, the picture all at once (earlier: "the fade in should know when XPU2's
                    // grid has been fully loaded so the fade is seamless", when the regions came in raw and noisy).
                    const bool fadeWhole = envOn("XPU2_SESSION_RHEA_FADE_WHOLE", false);
                    struct Fade {
                        std::vector<std::uint16_t> tileBatch;  // each 8-pixel tile's region
                        unsigned regions = 0, tilesX = 0, tilesY = 0;
                        std::vector<double> doneAt;            // when each region was first seen finished (-1: not yet)
                        std::vector<float> tileAlpha, blurred, alpha;
                    } fade;
                    const auto fadeBegan = Clock::now();
                    auto fadeNow = [&] { return std::chrono::duration<double>(Clock::now() - fadeBegan).count(); };
                    // Phase two in passes (rhea/DESIGN.md 53, phase_two.h; the user, 2026-12-23: "from that 30 percent, lets
                    // split this into five smaller passes"): a fifth of XPU2's samples at a time over the whole view, region by
                    // region from the centre out, each region's new pass faded to once whole, Rhea's picture standing in for the
                    // samples still to come. XPU2_SESSION_RHEA_PASSES: how many (5); 1: as before, a region's samples all at once.
                    const unsigned passesWanted = [] {
                        const char* v = std::getenv("XPU2_SESSION_RHEA_PASSES");
                        return v ? unsigned(std::clamp(std::atoi(v), 1, 64)) : 5u;
                    }();
                    bool inPasses = completion && !fadeWhole && !draftDrawn && !draftRegion && passesWanted > 1;
                    const double averageSamples = scene.plan->sampleBudget ? double(scene.plan->sampleBudget) / std::max(1.0, double(width) * height)
                                                                           : double(scene.plan->spp);  // a pixel, over the whole frame
                    if (completion) {
                        const unsigned cells = ((width + 63) / 64) * ((height + 63) / 64);
                        unsigned want = std::clamp(cells / 6, 4u, 16u);
                        // In passes: a region's share of a pass is one full launch of the card (RenderOptions::fullLaunches).
                        if (inPasses && gpu && gpuUsable) {
                            const unsigned share = std::max(1u, renderer->seedSamples(base) / passesWanted);  // a pass's samples a pixel
                            want = unsigned(std::clamp(std::lround(double(width) * height * share / gpu->fullLaunch()), 2l, 16l));
                        }
                        if (const char* v = std::getenv("XPU2_SESSION_RHEA_REGIONS")) want = unsigned(std::max(1, std::atoi(v)));
                        // The centre first (the default), or XPU2_SESSION_RHEA_REGION_ORDER=doubt: where Rhea's picture is least sure.
                        const char* order = std::getenv("XPU2_SESSION_RHEA_REGION_ORDER");
                        const bool centreOut = !(order && std::string(order) == "doubt");
                        if (rheaView.warpRegions(want, 64, fade.tileBatch, centreOut)) {
                            for (std::uint16_t b : fade.tileBatch) fade.regions = std::max<unsigned>(fade.regions, b + 1u);
                            fade.tilesX = (width + 7) / 8, fade.tilesY = (height + 7) / 8;
                            fade.doneAt.assign(fade.regions, -1.0);
                        }
                    }
                    // Each pixel's alpha now: a region finished (XPU2 past its pass, or the frame ended) fades in smoothly
                    // over fadeSeconds; the tiles' alphas blurred twice by [1 2 1] each way and spread bilinearly over the
                    // pixels, an unfinished tile's pixels kept at 0 (the feather goes inward). Whether a fade is under way.
                    auto fadeAlpha = [&](bool ended) -> bool {
                        const double now = fadeNow();
                        const unsigned passed = ended ? fade.regions : std::min<unsigned>(renderer->retiredPasses(), fade.regions);
                        if (fadeWhole) {
                            // Every region finished: one fade over the whole picture, from the moment the last one did.
                            const size_t pixels = size_t(width) * height;
                            fade.alpha.resize(pixels);
                            if (passed < fade.regions) {
                                std::fill(fade.alpha.begin(), fade.alpha.end(), 0.0f);
                                return true;
                            }
                            if (fade.doneAt[0] < 0) std::fill(fade.doneAt.begin(), fade.doneAt.end(), now);
                            const double t = fadeSeconds > 0 ? std::clamp((now - fade.doneAt[0]) / fadeSeconds, 0.0, 1.0) : 1.0;
                            std::fill(fade.alpha.begin(), fade.alpha.end(), float(t * t * (3 - 2 * t)));
                            return t < 1;
                        }
                        bool going = false;
                        std::vector<float> regionAlpha(fade.regions, 0.0f);
                        for (unsigned b = 0; b < fade.regions; ++b) {
                            if (b < passed && fade.doneAt[b] < 0) fade.doneAt[b] = now;
                            if (fade.doneAt[b] < 0) {
                                going = true;
                                continue;
                            }
                            const double t = fadeSeconds > 0 ? std::clamp((now - fade.doneAt[b]) / fadeSeconds, 0.0, 1.0) : 1.0;
                            regionAlpha[b] = float(t * t * (3 - 2 * t));
                            going = going || t < 1;
                        }
                        const unsigned tx = fade.tilesX, ty = fade.tilesY;
                        const size_t tiles = size_t(tx) * ty;
                        fade.tileAlpha.resize(tiles), fade.blurred.resize(tiles);
                        for (size_t t = 0; t < tiles; ++t) fade.tileAlpha[t] = regionAlpha[fade.tileBatch[t]];
                        for (int pass = 0; pass < 2; ++pass) {
                            for (unsigned j = 0; j < ty; ++j)
                                for (unsigned i = 0; i < tx; ++i) {
                                    const size_t c = size_t(j) * tx + i;
                                    fade.blurred[c] = 0.25f * fade.tileAlpha[i > 0 ? c - 1 : c] + 0.5f * fade.tileAlpha[c] + 0.25f * fade.tileAlpha[i + 1 < tx ? c + 1 : c];
                                }
                            for (unsigned j = 0; j < ty; ++j)
                                for (unsigned i = 0; i < tx; ++i) {
                                    const size_t c = size_t(j) * tx + i;
                                    fade.tileAlpha[c] = 0.25f * fade.blurred[j > 0 ? c - tx : c] + 0.5f * fade.blurred[c] + 0.25f * fade.blurred[j + 1 < ty ? c + tx : c];
                                }
                        }
                        const size_t pixels = size_t(width) * height;
                        fade.alpha.resize(pixels);
                        for (U32 y = 0; y < height; ++y) {
                            const double v = (double(y) + 0.5 - 4.0) / 8.0;
                            const int j0 = std::clamp(int(std::floor(v)), 0, int(ty) - 1), j1 = std::min(j0 + 1, int(ty) - 1);
                            const float fy = float(std::clamp(v - j0, 0.0, 1.0));
                            for (U32 x = 0; x < width; ++x) {
                                const size_t own = size_t(y / 8) * tx + x / 8;
                                if (regionAlpha[fade.tileBatch[own]] <= 0) {
                                    fade.alpha[size_t(y) * width + x] = 0;
                                    continue;
                                }
                                const double u = (double(x) + 0.5 - 4.0) / 8.0;
                                const int i0 = std::clamp(int(std::floor(u)), 0, int(tx) - 1), i1 = std::min(i0 + 1, int(tx) - 1);
                                const float fx = float(std::clamp(u - i0, 0.0, 1.0));
                                const float* a = fade.tileAlpha.data();
                                const float top = (1 - fx) * a[size_t(j0) * tx + i0] + fx * a[size_t(j0) * tx + i1];
                                const float bot = (1 - fx) * a[size_t(j1) * tx + i0] + fx * a[size_t(j1) * tx + i1];
                                fade.alpha[size_t(y) * width + x] = (1 - fy) * top + fy * bot;
                            }
                        }
                        return going;
                    };
                    rhea::PhaseTwo two;  // what is shown of phase two in passes
                    inPasses = inPasses && fade.regions;
                    // The camera at rest: XPU2's own frame (its sampling generations, its samples where the noise is),
                    // each of its pictures folded into Rhea's sums as it comes, phase 1 fading out as the frame goes on.
                    async::Watch rest = watch;
                    if (completion && fade.regions) rest.previewSeconds = std::min(rest.previewSeconds, 0.04);  // the fades' pace
                    bool wanted = false;  // the session's previews want the outputs (a denoised or other view)
                    double lastFraction = 0;
                    rest.previewAov = [&] {
                        wanted = watch.previewAov && watch.previewAov();
                        return true;  // the outputs resolved in every picture: Rhea's direct light is among them
                    };
                    // A picture to the view the kit shows (the session's own path: denoised, an output, or the beauty).
                    auto showPicture = [&](async::RenderResult& merged, double fraction) {
                        if (wanted && watch.previewResult) {
                            // Under the completion fade, the Beauty view shows XPU2's finished regions as XPU2 RT does (raw):
                            // denoised while they fade in and raw after, they would pop noisy; Denoised Beauty denoises it all.
                            rheaDenoiseNow = rheaDenoise && !completion && warpOnly && fraction < rheaDenoiseBelow;
                            watch.previewResult(merged, fraction);
                            rheaDenoiseNow = false;
                        } else if (watch.preview) {
                            const size_t pixels = size_t(width) * height;
                            std::vector<float> rgb(pixels * 3);
                            std::vector<unsigned char> covered(pixels, 1);
                            bool gaps = false;
                            for (size_t i = 0; i < pixels; ++i) {
                                for (int c = 0; c < 3; ++c) {
                                    const float x = merged.rgba[i * 4 + c];
                                    rgb[i * 3 + c] = std::isfinite(x) ? x : 0.0f;
                                }
                                if (merged.counts.size() == pixels && !merged.counts[i]) covered[i] = 0, gaps = true;
                            }
                            // Pixels no sample has reached, from those that have (as XPU2 RT's own pictures): never black.
                            if (gaps) async::Renderer::fillGaps(rgb, covered, width, height);
                            watch.preview(rgb, width, height, fraction);
                        }
                    };
                    showDraft = showPicture;
                    constexpr double PartPrior = 4;  // what is on screen counts for so many samples where it is not XPU2's own (partsOver)
                    // Pictures of whole passes alone (async::RenderOptions::passPictures; the user, 2026-11-22: "there
                    // shouldn't be black grid XPU2 iterations, that should be hidden until they're done and there's another
                    // fade"): XPU2 hands over a picture only once every pass sent out has completed (the seed's regions, then
                    // each of its generations), none part way. The first fades in over the warp, each after it over the one
                    // before. The fades run on a thread of their own, a picture every 30 ms: XPU2 hands one over every 0.25
                    // to 0.4 s on a heavy scene (the user's dragon), and a 0.2 s fade on its pictures went from one to the
                    // next in a step ("there's no fade"). XPU2_SESSION_RHEA_PASS_PICTURES=0: its pictures as they come.
                    const bool passMode = completion && fade.regions && fadeWhole && envOn("XPU2_SESSION_RHEA_PASS_PICTURES", true);
                    enum : int { FadeIdle, FadeRunning, FadeDone };
                    std::atomic<int> fadeState{FadeIdle};
                    std::atomic<bool> fadeQuit{false};
                    std::mutex fadeMutex;
                    // A picture to fade to: shown (with the head start, Realtime::headStart), and XPU2's own (raw), which the
                    // store learns from (the same where no head start): phase one's colours never fed back into it.
                    struct FadePicture {
                        std::shared_ptr<const async::RenderResult> shown, raw;
                    };
                    FadePicture fadeNext;                                     // the next picture to fade to (fadeMutex)
                    std::shared_ptr<const async::RenderResult> fadeBase;     // the picture the last fade ended on (null: the warp)
                    std::shared_ptr<const async::RenderResult> fadeBaseRaw;  // and its XPU2's own
                    // XPU2_SESSION_RHEA_HEAD_START: phase one's colour counted as so many samples (8; 0: no head start).
                    if (const char* v = std::getenv("XPU2_SESSION_RHEA_HEAD_START")) rheaView.op.headStart = std::max(0.0, std::atof(v));
                    unsigned headStarted = 0;  // pictures shown with the head start this frame
                    auto withHeadStart = [&](const async::RenderResult& r, bool last) {
                        FadePicture p;
                        p.raw = std::make_shared<const async::RenderResult>(r);
                        p.shown = p.raw;
                        if (!last) {
                            auto h = std::make_shared<async::RenderResult>();
                            if (rheaView.headStart(r, *h)) p.shown = std::move(h), ++headStarted;
                        }
                        return p;
                    };
                    std::thread fadeThread;
                    U32 shownPasses = 0;  // the passes of the last picture handed to the fades
                    unsigned fades = 0;   // the fades this frame
                    struct FadeJoin {
                        std::atomic<bool>& quit;
                        std::thread& thread;
                        ~FadeJoin() {
                            if (thread.joinable()) {
                                quit = true;
                                thread.join();
                            }
                        }
                    } fadeJoin{fadeQuit, fadeThread};
                    // While the fades' thread shows pictures, the view the kit shows is not looked up again (the session's
                    // previewAov writes what its previewResult, on that thread, reads).
                    rest.previewAov = [&] {
                        if (fadeState.load() != FadeRunning) wanted = watch.previewAov && watch.previewAov();
                        return true;  // the outputs resolved in every picture: Rhea's direct light is among them
                    };
                    // One picture faded into another by a: top's pixels where it has samples, else base's (no pixel without one).
                    auto crossFade = [&](const async::RenderResult& from, const async::RenderResult& top, float a, async::RenderResult& out) {
                        out = top;
                        const size_t n = size_t(width) * height;
                        if (from.rgba.size() != n * 4 || top.rgba.size() != n * 4) return;
                        const size_t stride = n ? top.aov.size() / n : 0;
                        const bool aovs = stride && from.aov.size() == top.aov.size();
                        out.counts.resize(n);
                        cpu::parallelRange(n, [&](size_t begin, size_t end) {
                            for (size_t i = begin; i < end; ++i) {
                                const bool sampled = i < top.counts.size() && top.counts[i] > 0;
                                const float k = sampled ? a : 0.0f;
                                if (k >= 1.0f) continue;
                                for (int c = 0; c < 4; ++c) out.rgba[i * 4 + c] = from.rgba[i * 4 + c] + k * (top.rgba[i * 4 + c] - from.rgba[i * 4 + c]);
                                if (k < 0.5f && aovs) std::copy_n(&from.aov[i * stride], stride, &out.aov[i * stride]);
                                out.counts[i] = std::max<std::uint32_t>(sampled ? top.counts[i] : 0u, 1u);
                            }
                        });
                    };
                    // One fade, from the picture the last ended on (or the warp) to top, over fadeSeconds.
                    auto fadeTo = [&](const FadePicture& picture) {
                        const async::RenderResult& top = *picture.shown;
                        const double began = fadeNow();
                        const std::vector<float> ones(size_t(width) * height, 1.0f);
                        // The picture it ends on, raw: kept for the next fade and the next move's warp.
                        async::RenderResult end;
                        double endCoverage = 1.0;
                        if (fadeBase) crossFade(*fadeBase, top, 1.0f, end);
                        else endCoverage = rheaView.completeWarp(top, ones, end);
                        // Denoised Beauty: the picture it ends on denoised once, the denoised picture on screen cross-faded
                        // into it (through the denoiser at each step, a fade got one picture between).
                        std::vector<float> clean;
                        DenoisedPicture from;
                        bool denoised = false;
                        if (wanted && denoiser && denoising(currentView)) {
                            {
                                std::lock_guard<std::mutex> lock(denoisedMutex);
                                from = lastDenoised;
                            }
                            denoised = denoiser->denoise(realtimePicture(end), clean) && clean.size() == size_t(width) * height * 3;
                        }
                        float shownA = 0;  // how far the fade on screen has come
                        for (;;) {
                            const double t = fadeSeconds > 0 ? std::clamp((fadeNow() - began) / fadeSeconds, 0.0, 1.0) : 1.0;
                            const float a = float(t * t * (3 - 2 * t));
                            shownA = t >= 1 ? 1.0f : a;
                            if (denoised) {
                                const bool blend = from.ready && from.w == width && from.h == height && from.rgb.size() == clean.size();
                                std::lock_guard<std::mutex> lock(sharedMutex);
                                if (id == liveId && useShared)
                                    shared.publishRows(id, "denoised_beauty", width, height, [&](unsigned y, float* to) {
                                        for (size_t i = size_t(y) * width * 3, end = i + size_t(width) * 3; i < end; ++i)
                                            *to++ = blend ? from.rgb[i] + a * (clean[i] - from.rgb[i]) : clean[i];
                                    });
                            } else if (t < 1) {
                                async::RenderResult merged;
                                if (fadeBase) crossFade(*fadeBase, top, a, merged);
                                else rheaView.completeWarp(top, std::vector<float>(size_t(width) * height, a), merged);
                                showPicture(merged, lastFraction);
                            } else {
                                showPicture(end, lastFraction);
                            }
                            if (t >= 1 || fadeQuit) break;
                            std::this_thread::sleep_for(std::chrono::milliseconds(30));
                        }
                        if (denoised) {
                            std::lock_guard<std::mutex> lock(denoisedMutex);
                            lastDenoised.rgb = clean, lastDenoised.w = width, lastDenoised.h = height, lastDenoised.id = id, lastDenoised.ready = true;
                        }
                        if (shownA >= 1) {
                            auto kept = std::make_shared<const async::RenderResult>(end);
                            if (picture.raw != picture.shown) {
                                // The store's source: XPU2's own picture as it would have ended the fade.
                                async::RenderResult endRaw;
                                double rawCoverage = 1.0;
                                if (fadeBaseRaw) crossFade(*fadeBaseRaw, *picture.raw, 1.0f, endRaw);
                                else rawCoverage = rheaView.completeWarp(*picture.raw, ones, endRaw);
                                fadeBaseRaw = std::make_shared<const async::RenderResult>(endRaw);
                                rheaView.published(std::move(endRaw), rawCoverage);
                            } else {
                                fadeBaseRaw = kept;
                                rheaView.published(std::move(end), endCoverage);
                            }
                            fadeBase = std::move(kept);
                            return;
                        }
                        // Stopped part way by a move: the picture as on screen, between the two (Realtime::screenAsWarp reads
                        // it). Between two of XPU2's it is XPU2's; from the warp, no source for the next move's warp.
                        async::RenderResult now;
                        if (fadeBase) crossFade(*fadeBase, top, shownA, now);
                        else rheaView.completeWarp(top, std::vector<float>(size_t(width) * height, shownA), now);
                        rheaView.published(std::move(now), fadeBase ? 1.0 : 0.0);
                    };
                    // The fades' thread: each picture handed to it faded to in turn, the newest where several came meanwhile.
                    auto runFades = [&] {
                        for (;;) {
                            FadePicture top;
                            {
                                std::lock_guard<std::mutex> lock(fadeMutex);
                                if (!fadeNext.shown || fadeQuit) {
                                    fadeState = FadeDone;
                                    return;
                                }
                                top = std::move(fadeNext);
                                fadeNext = FadePicture{};
                            }
                            fadeTo(top);
                        }
                    };
                    // A picture to fade to: to the fades' thread, started where it is not running.
                    auto handToFades = [&](FadePicture top) {
                        std::lock_guard<std::mutex> lock(fadeMutex);
                        fadeNext = std::move(top);
                        if (fadeState.load() == FadeRunning) return;
                        if (fadeThread.joinable()) fadeThread.join();  // done: it set FadeDone under this lock and returned
                        fadeState = FadeRunning;
                        fadeThread = std::thread(runFades);
                    };
                    // The store learns from XPU2's samples as they come (Realtime::learn): at each pass's end, twice a second
                    // meanwhile, and as the frame ends or stops (below).
                    U32 learnedPasses = 0;
                    auto lastLearn = Clock::now();
                    size_t learnedPixels = 0;
                    rheaView.learnBegin();
                    // Rhea Draft's vector look settling into the radiance cache's colours as the frame goes (vectorMix),
                    // phase one drawn again at each tenth of the way, XPU2's samples fading in over it (progressive).
                    const auto settleBegan = Clock::now();
                    const bool vectorSettles = rheaView.objectWarp.op.vector && progressive && !draftDrawn && !draftRegion;
                    rheaView.objectWarp.op.vectorMix = 0;
                    // XPU2's picture all at once (the user, 2026-11-29: "since rhea has that 1 second radiance cache
                    // overlay, we can have the unbiased render come all at once instead of progressive"; at its first
                    // whole pass): Rhea's picture is shown, settling, until every pixel has XPU2's samples; then XPU2's
                    // crossfades in over it in one go (XPU2_SESSION_RHEA_WHOLE_FADE seconds, 0.3) and refines in place.
                    // XPU2_SESSION_RHEA_WHOLE=0: XPU2's samples blended in as they come, as before (progressive).
                    // XPU2's picture all at once (rhea/DESIGN.md 46): off by default since 2026-12-06 (the user: "upon release
                    // XPU2 kicks in for progressive updates/fade in"): XPU2's samples blend in pass by pass over Rhea's
                    // picture (section 41, Realtime::progressive), the frame still ending as XPU2's own picture.
                    const bool rheaWhole = progressive && envOn("XPU2_SESSION_RHEA_WHOLE", false);
                    const double rheaWholeFade = [] {
                        const char* v = std::getenv("XPU2_SESSION_RHEA_WHOLE_FADE");
                        return v ? std::clamp(std::atof(v), 0.0, 10.0) : 0.3;
                    }();
                    bool wholeIn = false;
                    auto wholeAt = Clock::now();
                    auto settleVector = [&] {
                        if (!vectorSettles || wholeIn) return;  // XPU2's picture in: Rhea's settle is no longer seen
                        const double since = std::chrono::duration<double>(Clock::now() - settleBegan).count();
                        const float k = rheaDraftSettle > 0 ? float(std::clamp(since / rheaDraftSettle, 0.0, 1.0)) : 0.0f;
                        float& mix = rheaView.objectWarp.op.vectorMix;
                        if (!(k >= 1.0f && mix < 1.0f) && k - mix < 0.1f) return;
                        mix = k;
                        async::RenderResult d;
                        rheaView.traceScene = scene.cpuScene.get();
                        rheaView.warpInto(*scene.plan, d);
                        rheaView.traceScene = nullptr;
                    };
                    // Off XPU2's path after a release (the user, 2026-12-01: XPU2 RT alone reached its last picture
                    // sooner, "the timing into unbiased would be as fast as normal xpu2 rt"): with XPU2's picture all at
                    // once, the store learns once, from what XPU2 rendered when the frame ends or is stopped (below), not
                    // at each pass between XPU2's launches. XPU2_SESSION_RHEA_LEARN_DURING=1: at each pass, as before.
                    const bool learnDuring = envOn("XPU2_SESSION_RHEA_LEARN_DURING", !rheaWhole);
                    // Phase two in passes: what is shown (its colours two's, its outputs the last picture taken's), all of it on
                    // the pictures' own thread while the frame runs (RenderOptions::picturesAside). The store learns there too,
                    // twice a second at most, and goes to the card from the feeder's thread, between launches (storeDue).
                    async::RenderResult twoPicture;
                    std::vector<float> reachedPixels;
                    double viewLooked = -1, learnedAt = 0;
                    bool settled = true;      // the picture on screen is the last one faded to
                    unsigned twoShown = 0;    // pictures shown of it
                    std::mutex storeLock;
                    std::atomic<bool> storeDue{false};
                    std::future<void> older;  // the stopped frame's film being learned beside this one (rheaLearnOld)
                    const auto olderAtWork = [&] { return older.valid() && older.wait_for(std::chrono::seconds(0)) != std::future_status::ready; };
                    auto showTwo = [&](double now) {
                        // The view the kit shows is read from a file: at a picture's coming, and four times a second between.
                        if (viewLooked < 0 || now - viewLooked > 0.25) wanted = watch.previewAov && watch.previewAov(), viewLooked = now;
                        settled = !two.fading(now);
                        two.show(now, twoPicture.rgba.data());
                        ++twoShown;
                        showPicture(twoPicture, lastFraction);
                        sayLight(two.reachedShare(now));
                    };
                    auto takeTwo = [&](const async::RenderResult& sofar) {
                        const double now = fadeNow();
                        if (!two.land(sofar.rgba.data(), sofar.counts.data(), renderer->wholePasses(), now)) return;
                        two.reached(now, reachedPixels);
                        rheaView.completeWarp(sofar, reachedPixels, twoPicture);
                        viewLooked = -1;
                        showTwo(now);
                        // (This frame's samples are learned after the older ones: none is lost, each time all that are new go in.)
                        if (!rheaView.op.learnRaw || !learnDuring || waiting() || fadeNow() - learnedAt < 0.5 || olderAtWork()) return;
                        // Beside the fades: 0.1 to 0.3 s on the user's Cobra, most of a fade gone by in one step of the picture.
                        std::future<size_t> learning = std::async(std::launch::async, [&] {
                            std::lock_guard<std::mutex> lock(storeLock);
                            return rheaView.learn(*scene.plan, sofar, scene.cpuScene.get(), 0, 0, rheaStops);
                        });
                        while (learning.wait_for(std::chrono::milliseconds(30)) != std::future_status::ready)
                            if (!settled && !waiting()) showTwo(fadeNow());
                        learnedPixels += learning.get();
                        learnedAt = fadeNow();
                        storeDue = true;
                    };
                    rest.previewResult = [&](const async::RenderResult& sofar, double fraction) {
                        if (rheaHarvestNew && waiting()) return;  // the kit's next command first; these samples are harvested after it
                        lastFraction = fraction;
                        if (inPasses) return takeTwo(sofar);
                        if (parts) {
                            if (waiting()) return;
                            async::RenderResult merged;
                            const double covered = rheaView.partsOver(sofar, renderer->wentOnFrom(), PartPrior, 0.0, merged);
                            showPicture(merged, fraction);
                            rheaView.published(std::move(merged), covered);
                            return;
                        }
                        if (rheaView.op.learnRaw && learnDuring) {
                            const U32 retired = renderer->retiredPasses();
                            if (retired > learnedPasses || std::chrono::duration<double>(Clock::now() - lastLearn).count() > 0.5) {
                                learnedPasses = retired, lastLearn = Clock::now();
                                rheaLearnOld();
                                learnedPixels += rheaView.learn(*scene.plan, sofar, scene.cpuScene.get(), 0, 0, rheaStops);
                                if (!waiting()) rheaStoreAhead();
                            }
                        }
                        if (waiting()) return;  // the kit's next command: this picture is not made
                        if (passMode) {
                            // Only pictures of whole passes, the seed's first (every region of it in): XPU2's grid whole.
                            const U32 passes = renderer->picturedPasses();
                            if (passes == async::Renderer::NotPictured || passes < fade.regions || passes <= shownPasses) return;
                            shownPasses = passes;
                            if (!fades++) std::fill(fade.doneAt.begin(), fade.doneAt.end(), fadeNow());
                            handToFades(withHeadStart(sofar, false));
                            return;
                        }
                        settleVector();
                        if (draftDrawn) {
                            if (fraction >= 1.0 || std::chrono::duration<double>(Clock::now() - lastDraftDrawn).count() > 0.5) redrawDraft(fraction);
                            return;
                        }
                        async::RenderResult merged, source;
                        bool started = false;   // merged has the head start; source is the same picture without it
                        double coverage = 1.0;  // the share of pixels XPU2's samples reached (a picture mostly a warp is no source)
                        if (completion && fade.regions) {
                            fadeAlpha(false);
                            // The regions finished, with phase one's head start; the store's source without it.
                            async::RenderResult withStart;
                            started = rheaView.headStart(sofar, withStart);
                            if (waiting()) return;
                            if (started) {
                                ++headStarted;
                                rheaView.completeWarp(withStart, fade.alpha, merged);
                                if (waiting()) return;
                                coverage = rheaView.completeWarp(sofar, fade.alpha, source);
                            } else
                                coverage = rheaView.completeWarp(sofar, fade.alpha, merged);  // the share wholly XPU2's
                            size_t lit = 0;
                            for (float a : fade.alpha) lit += a >= 0.5f;
                            sayLight(fade.alpha.empty() ? 0.0 : double(lit) / double(fade.alpha.size()));
                        } else if (rheaWhole && fraction < 1.0) {
                            // Rhea's picture until XPU2's first whole pass, then XPU2's crossfading in over it at once.
                            if (!wholeIn) {
                                size_t reached = 0;
                                for (const auto c : sofar.counts) reached += c > 0;
                                // Whenever XPU2's picture is able, during Rhea's settle into the radiance cache too (the user,
                                // 2026-11-29: "during the 3 seconds when xpu2's picture is able"): XPU2 renders from the
                                // camera's rest on, and a heavy scene's first whole pass may take longer than the settle.
                                if (!sofar.counts.empty() && reached == sofar.counts.size()) wholeIn = true, wholeAt = Clock::now();
                            }
                            const double sinceWhole = wholeIn ? std::chrono::duration<double>(Clock::now() - wholeAt).count() : 0.0;
                            const bool rheaShown = !wholeIn || (rheaWholeFade > 0 && sinceWhole < rheaWholeFade);
                            // Rhea's picture only while it is on screen: past the crossfade, XPU2's alone (not made again
                            // at each of XPU2's pictures, between its launches).
                            async::RenderResult rhea;
                            const bool haveRhea = rheaShown && rheaView.progressive(sofar, rhea, 1e9) && rhea.rgba.size() == sofar.rgba.size();
                            if (!wholeIn) {
                                merged = haveRhea ? rhea : sofar;
                                coverage = haveRhea ? 0.0 : 1.0;
                                sayLight(0.0);
                            } else {
                                const double since = std::chrono::duration<double>(Clock::now() - wholeAt).count();
                                const double t = rheaWholeFade > 0 ? std::clamp(since / rheaWholeFade, 0.0, 1.0) : 1.0;
                                merged = sofar;
                                if (t < 1.0 && haveRhea)
                                    for (size_t i = 0; i < merged.rgba.size(); ++i)
                                        merged.rgba[i] = float(rhea.rgba[i] + t * (double(sofar.rgba[i]) - rhea.rgba[i]));
                                coverage = t;
                                sayLight(t);
                            }
                        } else if (progressive && fraction >= 1.0) {
                            merged = sofar;  // the frame's last picture: XPU2's own, bit for bit
                            sayLight(1.0);
                        } else if (progressive && rheaView.progressive(sofar, merged, progressivePrior)) {
                            // The next move's warp source only once XPU2's samples outweigh phase one almost everywhere.
                            coverage = rheaView.lastShown;
                            sayLight(rheaView.lastShown);
                        } else if (warpOnly) coverage = rheaView.mergeWarp(sofar, fraction, merged);
                        else merged = sofar;
                        struct Kept {
                            rhea::Realtime& view;
                            async::RenderResult& from;
                            double coverage;
                            ~Kept() { view.published(std::move(from), coverage); }  // after it is shown: kept for the next move's warp
                        } kept{rheaView, started ? source : merged, coverage};
                        showPicture(merged, fraction);
                    };
                    async::RenderOptions o = base;
                    o.watch = &rest;
                    if (completion && fade.regions) o.regionalBatch = fade.tileBatch, o.regionalCount = fade.regions;
                    if (inPasses) {
                        o.fullLaunches = envOn("XPU2_SESSION_RHEA_FULL_LAUNCHES", true);
                        o.regionalRounds = passesWanted;
                        two.op.fadeSeconds = fadeSeconds;
                        const std::vector<unsigned> shares = renderer->seedShares(o);
                        inPasses = !shares.empty() && rheaView.beginPhaseTwo(two, fade.tileBatch, fade.regions, shares, averageSamples);
                        if (!inPasses) o.regionalRounds = 1;
                    }
                    if (inPasses) {
                        o.picturesAside = true;
                        rest.previewAov = [] { return true; };  // the outputs in every picture; the kit's view looked up by showTwo
                        rest.tick = [&] {
                            if (!settled && !waiting()) showTwo(fadeNow());
                        };
                        rest.turn = [&] {
                            if (!storeDue.load(std::memory_order_acquire)) return;
                            const std::unique_lock<std::mutex> lock(storeLock, std::try_to_lock);
                            if (!lock.owns_lock()) return;
                            storeDue = false;
                            if (!waiting()) rheaStoreAhead(false);
                            if (!rheaCardLeft.empty()) storeDue = true;  // (a room's worth at a time, between launches)
                        };
                    }
                    o.passPictures = passMode;
                    if (parts) askParts(o), o.goesOn = filmGoesOn, o.picturesAside = true;
                    if (draftRegion) {
                        o.share = true;
                        o.region[0] = int(std::floor(rheaDraftRegion[0] * width)), o.region[1] = int(std::floor(rheaDraftRegion[1] * height));
                        o.region[2] = int(std::ceil(rheaDraftRegion[2] * width)), o.region[3] = int(std::ceil(rheaDraftRegion[3] * height));
                    }
                    // A stop leaves the GPU's launches out behind it: the next move's phase one comes first (drainGpu after).
                    o.abandonOnCancel = envOn("XPU2_SESSION_RHEA_EARLY", true);
                    // And cut short, for the card to trace that phase one's rays at once (XPU2_SESSION_RHEA_CUT=0: they run on).
                    o.cutOnAbandon = envOn("XPU2_SESSION_RHEA_CUT", true);
                    rheaStatus(rheaKnown, true);  // XPU2 teaching the store
                    rheaHarvestPlan.reset();      // (left for later till now: the card's film begins anew)
                    if (rheaOld.plan && inPasses)
                        older = std::async(std::launch::async, [&] {
                            const rhea::BesideWork own;  // (its pictures are made by the others' threads meanwhile)
                            std::lock_guard<std::mutex> lock(storeLock);
                            if (rheaLearnOld()) storeDue = true;
                        });
                    async::RenderResult x = renderer->render(o);
                    if (older.valid()) older.wait();  // (it gives way to a command)
                    rhea::stepLaps()("frame stopped");
                    // Asked to finish with what it had (realtime turned off), and the next command is there by now: nobody takes its picture any
                    // more, and all that would be made of it held a render back by two seconds at 3840 x 2160.
                    const auto unwanted = [&] {
                        if (x.drained && !x.failed && waiting()) x.cancelled = true;
                    };
                    const size_t pixels = size_t(width) * height;
                    // Stopped with its GPU launches left out: their samples harvested by the next command (rheaHarvest).
                    if (x.cancelled && o.abandonOnCancel && lane && envOn("XPU2_SESSION_RHEA_HARVEST", true)) rheaHarvestBurst = false, rheaHarvestPlan = scene.plan;
                    unwanted();
                    // What XPU2 rendered, to its end or its stop (a drag's next step: whatever its samples reached): learned now, or
                    // with the harvest, behind the next command's first picture. (Of parts of the picture once the picture is whole: below.)
                    const auto learnFrame = [&] {
                        if (!rheaView.op.learnRaw || x.failed || (rheaHarvestPlan && rheaHarvestNew)) return;
                        rheaLearnOld();
                        // (Gone on from a film, by the samples that are new: the store has the others.)
                        std::vector<U32> whole;
                        if (const std::vector<U32>& from = renderer->wentOnFrom(); parts && from.size() == x.counts.size()) {
                            whole = x.counts;
                            for (size_t i = 0; i < from.size(); ++i) x.counts[i] -= std::min(x.counts[i], from[i]);
                        }
                        // (All of a part's at once, 2 s of a view of 1920 x 1080: left off where anything is asked for, the film has them still.)
                        learnedPixels += rheaView.learn(*scene.plan, x, scene.cpuScene.get(), 0, 0, rheaStops, parts);
                        if (!whole.empty()) x.counts.swap(whole);
                        if (!waiting()) rheaStoreAhead(true, true);
                    };
                    if (!parts) learnFrame();
                    unwanted();
                    if (!x.cancelled && !x.failed) {
                        size_t reached = 0;
                        for (size_t i = 0; i < x.counts.size(); ++i) reached += x.counts[i] > 0;
                        rheaKnown = std::max(rheaKnown, pixels ? double(reached) / double(pixels) : 0.0);
                        if (!parts || whole) rheaCold = false;  // both phases through, the whole view taught
                        rheaStatus(rheaKnown, false);
                    }
                    if (passMode && !x.cancelled && !x.failed && x.rgba.size() == pixels * 4 && (!fades || shownPasses < renderer->retiredPasses())) {
                        // The frame's end: its picture (its last passes, which ended it before a picture of them) faded to too,
                        // XPU2's own (no head start: the frame ends as XPU2's picture).
                        shownPasses = renderer->retiredPasses();
                        if (!fades++) std::fill(fade.doneAt.begin(), fade.doneAt.end(), fadeNow());
                        handToFades(withHeadStart(x, true));
                    }
                    // The fades' thread: let finish where the frame ended (a fade or two more), stopped by a move.
                    if (fadeThread.joinable()) {
                        if (x.cancelled || x.failed) fadeQuit = true;
                        while (passMode && fadeState.load() == FadeRunning && !fadeQuit) {
                            if (watch.stop && watch.stop()) fadeQuit = true;
                            else std::this_thread::sleep_for(std::chrono::milliseconds(5));
                        }
                        fadeThread.join();
                    }
                    if (x.failed) return x;
                    rhea::stepLaps()("fades over");
                    double coverage = 1.0;
                    // Stopped before XPU2's picture had faded in whole: what is on screen, for a frame with no move after it.
                    const bool cut = (completion || parts) && (x.cancelled || fadeQuit);
                    if (cut && inPasses && twoPicture.rgba.size() == pixels * 4) rheaView.published(std::move(twoPicture), two.complete(fadeNow()));
                    // The first step of a drag has stopped it: neither a frame with no move after it, which goes on from what is on
                    // screen, nor an edit's, which fades in over it. Two copies of the picture with its outputs.
                    const bool stepWaits = cut && x.cancelled && command.enabled() && command.step();
                    if (cut && !stepWaits) rheaView.screenAsWarp();
                    rheaUnfinished = cut;
                    if (parts) {
                        // Done: what is Rhea's lets go over the fade's time (a command stops it). Stopped, the last picture shown stands.
                        const auto letGo = Clock::now();
                        for (double t = 0; !x.cancelled && t < 1;) {
                            t = fadeSeconds > 0 ? std::clamp(std::chrono::duration<double>(Clock::now() - letGo).count() / fadeSeconds, 0.0, 1.0) : 1.0;
                            if (watch.stop && watch.stop()) t = 1;
                            coverage = rheaView.partsOver(x, renderer->wentOnFrom(), PartPrior, t * t * (3 - 2 * t), shown, whole && x.wentOn);
                            async::RenderResult merged = shown;
                            showPicture(merged, 1.0);
                            if (t < 1) std::this_thread::sleep_for(std::chrono::milliseconds(30));
                        }
                        std::printf("MoonRay XPU2: Rhea: %s %s in %.2f s: %llu samples%s\n", part.on ? "the region" : whole ? "the rest of the picture" : unfinished.known ? "what was not done of the picture" : "the whole picture gone on with",
                                    x.cancelled ? "stopped" : "done", x.seconds, (unsigned long long)(x.gpuSamples + x.cpuSamples),
                                    x.wentOn ? ", those it went on from among them" : "");
                        std::fflush(stdout);
                        learnFrame();
                    } else if (inPasses && !x.cancelled && x.rgba.size() == pixels * 4 && x.counts.size() == pixels) {
                        // The frame's end: XPU2's own picture, faded to from what is on screen (a move stops it).
                        const std::vector<float> ones(pixels, 1.0f);
                        coverage = rheaView.completeWarp(x, ones, shown);
                        twoPicture = shown;
                        two.end(x.rgba.data(), x.counts.data(), fadeNow());
                        lastFraction = 1.0, viewLooked = -1, settled = false;
                        while (!settled && !(watch.stop && watch.stop())) {
                            showTwo(fadeNow());
                            if (!settled) std::this_thread::sleep_for(std::chrono::milliseconds(30));
                        }
                        std::string when;
                        for (const double t : two.wholeAt()) {
                            char s[24];
                            std::snprintf(s, sizeof s, " %.2f", t);
                            when += s;
                        }
                        std::printf("MoonRay XPU2: Rhea: phase two in %u passes of %u regions, each over the whole view by%s s; %u pictures of XPU2's film "
                                    "(%.3f s making one, %.3f s with what is done with it), %u shown\n",
                                    two.passes(), two.regions(), when.c_str(), x.pictures, x.pictures ? x.pictureSeconds / x.pictures : 0.0,
                                    x.pictures ? x.pictureToldSeconds / x.pictures : 0.0, twoShown);
                        std::fflush(stdout);
                    } else if (inPasses) shown = x, coverage = two.complete(fadeNow());
                    else if (passMode) {
                        const std::vector<float> ones(pixels, 1.0f);
                        coverage = rheaView.completeWarp(x, ones, shown);
                        std::printf("MoonRay XPU2: Rhea: pass pictures, %u fades (the first at %.2f s), %u of them with phase one's head start%s\n",
                                    fades, fades ? fade.doneAt[0] : -1.0, headStarted, cut ? ", stopped" : "");
                        std::fflush(stdout);
                    } else if (completion && fade.regions && !x.cancelled && x.rgba.size() == size_t(width) * height * 4) {
                        // The regions the frame's end finished, faded in after it (pictures every 30 ms until each is whole,
                        // unless a move comes): the last picture is XPU2's own.
                        // With the head start while they fade in (the store's source without it), then phase one's share let
                        // go over fadeSeconds: the frame's last picture is XPU2's own, reached without a jump.
                        async::RenderResult xs;
                        const bool xStarted = rheaView.headStart(x, xs);
                        auto showEnd = [&](async::RenderResult& merged) {
                            if (wanted && watch.previewResult) watch.previewResult(merged, 1.0);
                            else if (watch.preview) {
                                std::vector<float> rgb(size_t(width) * height * 3);
                                for (size_t i = 0; i < size_t(width) * height; ++i)
                                    for (int c = 0; c < 3; ++c) {
                                        const float v = merged.rgba[i * 4 + c];
                                        rgb[i * 3 + c] = std::isfinite(v) ? v : 0.0f;
                                    }
                                watch.preview(rgb, width, height, 1.0);
                            }
                        };
                        while (fadeAlpha(true) && !(watch.stop && watch.stop())) {
                            async::RenderResult merged, raw;
                            const double whole = rheaView.completeWarp(x, fade.alpha, raw);
                            if (xStarted) rheaView.completeWarp(xs, fade.alpha, merged);
                            showEnd(xStarted ? merged : raw);
                            rheaView.published(std::move(raw), whole);
                            std::this_thread::sleep_for(std::chrono::milliseconds(30));
                        }
                        fadeAlpha(true);
                        if (xStarted) {
                            const auto letGo = Clock::now();
                            while (!(watch.stop && watch.stop())) {
                                const double t = fadeSeconds > 0 ? std::clamp(std::chrono::duration<double>(Clock::now() - letGo).count() / fadeSeconds, 0.0, 1.0) : 1.0;
                                // XPU2's own picture with the head start's share let go by a: its samples' counts kept (an
                                // unsampled pixel stays unsampled, the warp's: crossFade's counts of 1 showed them black).
                                const float a = float(t * t * (3 - 2 * t));
                                async::RenderResult blend = x, merged;
                                for (size_t i = 0; i < pixels && blend.rgba.size() == pixels * 4 && xs.rgba.size() == pixels * 4; ++i)
                                    if (i < x.counts.size() && x.counts[i] > 0)
                                        for (int c = 0; c < 3; ++c) blend.rgba[i * 4 + c] = xs.rgba[i * 4 + c] + a * (x.rgba[i * 4 + c] - xs.rgba[i * 4 + c]);
                                rheaView.completeWarp(blend, fade.alpha, merged);
                                showEnd(merged);
                                if (t >= 1) break;
                                std::this_thread::sleep_for(std::chrono::milliseconds(30));
                            }
                        }
                        coverage = rheaView.completeWarp(x, fade.alpha, shown);
                        // The frame's end is XPU2's own picture (DESIGN.md 29), whatever its fade came to. Where the fade left
                        // most of the view on phase one, XPU2's picture is shown as it is, and the session says so with what it
                        // found, for the Render Log: a tester's P-51 under Radiance projection (2026-12-15) kept its first look
                        // while XPU2's frame finished and the store learned from it (the next move showed it lit), "Rhea seems
                        // to hang where the radiance cache doesn't solve or switch to phase two". Not where a move is coming.
                        if (coverage < 0.5 && !(watch.stop && watch.stop())) {
                            size_t sampled = 0;
                            for (const auto c : x.counts) sampled += c > 0;
                            std::printf("MoonRay XPU2: Rhea: the frame's end shown as XPU2's own picture: its fade had left %.1f%% of the "
                                        "view XPU2's (%zu of %zu pixels sampled, %zu counts, %zu colours; %u of %u regions' passes retired)\n",
                                        coverage * 100.0, sampled, pixels, x.counts.size(), x.rgba.size() / 4, renderer->retiredPasses(),
                                        fade.regions);
                            std::fflush(stdout);
                            async::RenderResult own = x;
                            showEnd(own);
                            shown = x, coverage = 1.0;
                        }
                        std::string when;
                        for (unsigned b = 0; b < fade.regions; ++b) {
                            char s[24];
                            std::snprintf(s, sizeof s, "%s%.2f", b ? " " : "", fade.doneAt[b]);
                            when += s;
                        }
                        std::printf("MoonRay XPU2: Rhea: completion fade, %u regions finished at %s s; %u pictures with phase one's head start\n",
                                    fade.regions, when.c_str(), headStarted);
                        std::fflush(stdout);
                    } else if (completion && fade.regions) coverage = rheaView.completeWarp(x, fade.alpha, shown);
                    else if (draftDrawn && !x.cancelled && !x.drained) {
                        redrawDraft(1.0);
                        shown = x, coverage = 0.0;
                    } else if (draftRegion && rheaView.progressive(x, shown, 0.0)) coverage = 0.0;  // XPU2's own inside, the drawing outside
                    else if (progressive && !x.cancelled && !x.drained) {
                        shown = x, coverage = 1.0;  // the frame's end: XPU2's own picture
                        sayLight(1.0);
                    } else if (progressive && rheaView.progressive(x, shown, progressivePrior)) coverage = rheaView.lastShown;
                    else if (warpOnly) coverage = rheaView.mergeWarp(x, x.cancelled || x.drained ? lastFraction : 1.0, shown);
                    else shown = x;
                    shown.cancelled = x.cancelled, shown.drained = x.drained;
                    rheaView.objectWarp.op.vectorMix = 0;  // the next move's picture: the vector look again
                    // The picture as shown, for the next move's warp: the frame's own, or the last it published (a frame of
                    // whole passes' pictures stopped: the last it showed, not its film part way through a pass).
                    // What is on screen, kept through an edit's reset (Realtime::screenWarp).
                    // (A drag that the picture stands through wants it.)
                    if (stepWaits && rheaStays) rheaView.keepScreenAlone(*scene.plan);
                    else if (stepWaits) rheaView.dropScreen();
                    else if (cut) rheaView.keepScreenPublished(*scene.plan);
                    else if (shown.rgba.size() == size_t(width) * height * 4) rheaView.keepScreen(*scene.plan, shown);
                    // A frame stopped before its film had a picture (a drag's step: phase one on screen): what was published.
                    else rheaView.keepScreenPublished(*scene.plan);
                    // (In passes too: its film has only the regions begun, and is black beside them. A scene's first picture stopped so by a drag was all that
                    // the drag had to go by, and most of its pictures were black till XPU2 had got to each place again.)
                    if ((passMode || inPasses) && cut) rheaView.keepLast(*scene.plan);
                    else if (shown.rgba.size() == size_t(width) * height * 4) rheaView.keepShown(*scene.plan, shown, coverage);
                    else rheaView.keepLast(*scene.plan);
                    rhea::stepLaps()("picture kept");
                    shown.seconds = std::chrono::duration<double>(Clock::now() - began).count();
                    if (x.cancelled)
                        std::printf("MoonRay XPU2: Rhea: XPU2's frame stopped in %.3f s (the CPU's workers %.3f s, the GPU's launches out %.3f s; "
                                    "its last turn before it %.3f s)\n",
                                    x.stopCpuSeconds + x.stopGpuSeconds, x.stopCpuSeconds, x.stopGpuSeconds, x.stopHeardSeconds);
                    std::printf("MoonRay XPU2: realtime by Rhea: %s, then XPU2's frame at rest %s in %.2f s; "
                                "the store learned from %zu pixels' new samples%s (%zu cells, %.3f s learning so far)\n",
                                moving ? (warpedNow ? "a move (the last picture moved)" : "a move (no picture to move)") : "the camera at rest",
                                x.cancelled ? "stopped" : x.drained ? "drained" : "done",
                                shown.seconds, learnedPixels,
                                rheaFilling ? ", a drag's step filling it" : "", rheaView.store.cells(), rheaView.learnSeconds);
                    std::fflush(stdout);
                    return shown;
                };
                // The checkpoints write the outputs of the plan that renders now: the full plan, where a coarse first pass's
                // (given them above) has made way for it.
                if (scene.plan->aovs && scene.plan->aovs->checkpoint) checkpoints.frame(scene.plan->aovs, &scene.displayFilters, width, height);
                // A checkpoint render, or one taken up from a save (Safe Denoising, Continue): every save can be taken up. A
                // frame by sampling generations saves between two of them, its sampling as any frame's (saveGenerations); a
                // uniform frame goes in stages of samples (stagedFrame). A deep render's saves are the frame so far.
                const bool checkpointed = scene.plan->aovs && (scene.plan->aovs->checkpoint || scene.plan->aovs->resume) &&
                                          !scene.plan->realtime && !scene.plan->aovs->deep;
                const bool generations = scene.plan->adaptive && (options.cellular || scene.plan->sampleBudget);
                if (stoppedEarly) {
                    // Stopped in the coarse first pass: its picture is the frame's (above).
                } else if (checkpointed && generations) {
                    const aov::Plan& outputs = *scene.plan->aovs;
                    const GenerationsHeader header = GenerationsHeader::of(*scene.plan, renderer->aovTables());
                    if (outputs.resume) {
                        const std::string path = stagedResumePath(outputs);
                        std::string why;
                        if (auto saved = loadGenerations(path, header, outputs.cryptoMultiPresence, why)) {
                            std::printf("MoonRay XPU2: the render taken up from %s: %u generations done\n", path.c_str(), saved->generated);
                            options.resumeFrom = std::move(saved);
                        } else {
                            std::printf("MoonRay XPU2: the render begun anew (%s)\n", why.c_str());
                        }
                        std::fflush(stdout);
                    }
                    if (outputs.checkpoint) {
                        const std::string savePath = stagedSavePath(outputs);
                        watch.checkpoint = nullptr;
                        watch.resumableSeconds = std::max(1.0, outputs.checkpointMinutes * 60.0);
                        watch.resumable = [&checkpoints, header, savePath](std::shared_ptr<async::ResumeState> state, async::RenderResult&& sofar) {
                            const U32 done = state->generated;
                            checkpoints.wait();  // a save under way first: a stop's save is never let go
                            checkpoints.save(std::move(sofar), [state, header, savePath, done] {
                                std::string error;
                                if (saveGenerations(savePath, header, *state, error))
                                    std::printf("MoonRay XPU2: checkpoint: %u generations, saved to %s\n", done, savePath.c_str());
                                else
                                    std::printf("MoonRay XPU2: checkpoint not saved: %s\n", error.c_str());
                                std::fflush(stdout);
                            });
                        };
                    }
                    result = renderer->render(options);
                    options.resumeFrom.reset();
                } else if (checkpointed)
                    result = stagedFrame(*renderer, options, watch, *scene.plan, checkpoints);
                else if (rheaNow) {
                    const auto framesOf = [&] {
                        pullStops = pullMayStop();
                        const double taughtBefore = rheaView.taught;
                        const bool wholeView = !unfinished.known && !part.on;
                        async::RenderResult r = rheaFrames(options);
                        while (pullAsked && r.cancelled && !r.failed && !waiting()) {
                            if (auto left = renderer->leaves(); left.film) filmLeft.left = std::move(left), filmLeft.plan = scene.plan;
                            drainGpu();
                            if (pullAwaited()) break;
                            rheaUnfinished = false;
                            rheaView.dropWarp();
                            std::printf("MoonRay XPU2: Rhea: nothing was pulled: the picture goes on from the samples it has\n");
                            if (!unfinished.known) unfinished.known = unfinished.rest = true, unfinished.tiles.assign(size_t((width + 7) / 8) * ((height + 7) / 8), 0);
                            const bool second = std::exchange(restAlone, true);
                            const double spent = r.seconds;
                            r = rheaFrames(options);
                            r.seconds += spent;
                            restAlone = second;
                        }
                        pullStops = false;
                        if (wholeView && !r.cancelled && !r.failed && !r.drained && rheaView.taught > taughtBefore) frameTeaches = rheaView.taught - taughtBefore;
                        return r;
                    };
                    result = framesOf();
                    // What had changed is done: then the rest of the picture, from the samples that it had.
                    const auto done = [&] { return !result.cancelled && !result.failed && !result.drained && !part.on; };
                    if (done() && unfinished.known && unfinished.rest && unfinished.any()) {
                        unfinished.tiles.assign(unfinished.tiles.size(), 0);
                        restAlone = true;
                        result = framesOf();
                        restAlone = false;
                    }
                    if (done()) unfinished.rest = false;
                }
                else if (own && !ownStep && (part.on || partTold)) {
                    // XPU2's own realtime frames: the region from the film there is, or, in a new view, from a few samples of all of it.
                    const bool stands = partTold && gpu && gpuUsable && gpu->filmStands();
                    if (!stands && part.on) {
                        options.endsAt = 1;  // (what lies about the region is not seen; there is a picture of it once the region is taken away)
                        result = renderer->render(options);
                        options.endsAt = 0;
                    }
                    if (stands || (part.on && !result.cancelled && !result.failed && !result.drained)) {
                        askParts(options);
                        options.goesOn = true, options.coarseFirst = coarseStart = false;
                        result = renderer->render(options);
                    } else if (!part.on)
                        result = renderer->render(options);
                } else {
                    // A render of a picture so large that one sample a pixel takes the card many launches: coarse first, the view whole in
                    // pixels of 4 x 4 after the first two or three, and sharper from there. Cell by cell it stood in black for as long as
                    // that sample took, 20 s of a car's at 3840 x 2160 (the user, 2026-12-30: "xpu2 performance on larger resolutions").
                    // Not where its state is saved to be taken up again (above). XPU2_SESSION_RENDER_COARSE=0: cell by cell.
                    if (!scene.plan->realtime && generations && size_t(width) * height >= 2000000 && envOn("XPU2_SESSION_RENDER_COARSE", true))
                        options.coarseFirst = coarseStart = true;
                    result = renderer->render(options);
                }
                // Stopped while this frame's own pictures were still held back behind an earlier pass's (the coarse first
                // pass's): that pass's last picture was the one shown, and is the one kept below; the frame's few samples
                // would show as flat blocks in its place.
                const bool keepHeld = result.drained && !stoppedEarly && hideBelow > 0 && !frameShown &&
                                      heldPicture.size() == size_t(width) * height * 3 && result.rgba.size() == size_t(width) * height * 4;
                // Stopped while the picture shown was still mixed with the plan before (carryOn): that picture is kept, as
                // a held one is.
                const bool keepMixed = !keepHeld && result.drained && !stoppedEarly && blended &&
                                       onScreen.size() == size_t(width) * height * 3 && result.rgba.size() == size_t(width) * height * 4;
                hideBelow = 0;
                blendUntil = 0;
                checkpoints.wait();  // a save under way is whole before the frame's own files, or another scene
                if (renderer->deviceRatio() > 0) deviceRatio = renderer->deviceRatio();
                if (result.seededCells)
                    std::printf("MoonRay XPU2: cells by suitability: %u of %u the CPU's (%u the GPU would defer), GPU/CPU rate %.2f, probed in %.1f ms\n",
                                result.seededCpuCells, result.seededCells, result.seededDeferCells, result.seededRatio, result.seedSeconds * 1e3);
                if (result.deferred) std::printf("MoonRay XPU2: %llu samples deferred to the CPU\n", (unsigned long long)result.deferred);
                // Where a frame's time went: when the grid ran out of chunks, the GPU's launches and their rate, the parked
                // samples it ran again, and the fine-detail cache's loads and evictions.
                if (result.launches)
                    std::printf("MoonRay XPU2: grid empty at %.2f s of %.2f s; %llu GPU launches at %.0f samples a second; %llu parked samples run again; "
                                "fine-detail tiles loaded %llu, evicted %llu\n",
                                result.timeline.gridEmpty, result.seconds, (unsigned long long)result.launches, result.gpuItemsPerSecond,
                                (unsigned long long)result.parkedRun, (unsigned long long)result.fineLoaded, (unsigned long long)result.fineEvicted);
                // XPU2_SESSION_LAUNCH_LOG=1: each launch: when it was queued and collected (s), its samples and its time on the card;
                // and what setting the frame up, its pictures and its stop took.
                if (envOn("XPU2_SESSION_LAUNCH_LOG", false)) {
                    const double each = 1e3 / std::max(1u, result.pictures);
                    std::printf("MoonRay XPU2 pictures: the frame set up in %.1f ms; %u pictures, each %.1f ms for its copy, %.1f to make, %.1f to hand on; "
                                "the stop %.1f ms\n",
                                result.setUpSeconds * 1e3, result.pictures, result.pictureCopySeconds * each, result.pictureSeconds * each,
                                (result.pictureToldSeconds - result.pictureSeconds) * each, (result.stopCpuSeconds + result.stopGpuSeconds) * 1e3);
                    std::string row;
                    for (size_t k = 0; k < result.launchTrace.size(); ++k) {
                        const auto& l = result.launchTrace[k];
                        char s[80];
                        std::snprintf(s, sizeof s, " %.3f-%.3f %llu %.1f;", l.queued, l.collected, (unsigned long long)l.samples, l.deviceSeconds * 1e3);
                        row += s;
                        if (k % 10 == 9 || k + 1 == result.launchTrace.size()) std::printf("MoonRay XPU2 launches:%s\n", row.c_str()), row.clear();
                    }
                    std::fflush(stdout);
                }
                if (result.gpuProfile[async::ProfileSample]) {
                    // The GPU profile (XPU2_PROFILE): each stage's share of the samples' time on the GPU.
                    const double all = double(result.gpuProfile[async::ProfileSample]);
                    const unsigned long long inStages = result.gpuProfile[async::ProfileTrace] + result.gpuProfile[async::ProfileShadow] +
                                         result.gpuProfile[async::ProfileShade] + result.gpuProfile[async::ProfilePresence] +
                                         result.gpuProfile[async::ProfileVolumes];
                    std::printf("MoonRay XPU2 profile: rays %.1f%%, shadow rays %.1f%%, materials %.1f%%, presence %.1f%%, volume crossings %.1f%%, "
                                "the rest (lights, lobes, AOVs, the path tracer) %.1f%%\n",
                                100 * result.gpuProfile[async::ProfileTrace] / all, 100 * result.gpuProfile[async::ProfileShadow] / all,
                                100 * result.gpuProfile[async::ProfileShade] / all, 100 * result.gpuProfile[async::ProfilePresence] / all,
                                100 * result.gpuProfile[async::ProfileVolumes] / all, 100 * (all - double(inStages)) / all);
                }
                if (result.gpuProfile[async::ProfileCountTrace] && result.gpuSamples) {
                    // The GPU profile's rays a sample: shadow rays (light samples', BSDF samples', the rest: subsurface,
                    // volumes), those a bounce stood for, and rays traced for hits.
                    const double n = double(result.gpuSamples);
                    const auto& g = result.gpuProfile;
                    std::printf("MoonRay XPU2 profile: a sample's rays: %.2f shadow (%.2f light samples', %.2f BSDF samples', %.2f others), %.2f stood for "
                                "by bounces, %.2f for hits\n",
                                g[async::ProfileCountShadow] / n, g[async::ProfileCountNee] / n, g[async::ProfileCountBsdf] / n,
                                (double(g[async::ProfileCountShadow]) - g[async::ProfileCountNee] - g[async::ProfileCountBsdf]) / n,
                                g[async::ProfileCountHeld] / n, g[async::ProfileCountTrace] / n);
                }
                if (result.provisional)
                    std::printf("MoonRay XPU2: %llu provisional samples (textures read a level up while their tiles landed), rendered again in full: "
                                "%llu on the GPU, %llu on the CPU\n",
                                (unsigned long long)result.provisional, (unsigned long long)result.refinedGpu, (unsigned long long)result.refinedCpu);
                if (result.failed) {
                    outlines.watch(nullptr, id, 0, 0);
                    fallback(result.error);
                    return 0;
                }
                // Realtime's frame ended as the next command came: stopped, as a moment sooner it would have been. Its last
                // picture and its files (0.4 s of writing on the user's Cobra) held a drag's first step back. (One that realtime's end had asked
                // to finish with what it has too: that picture is for as long as nothing else is rendered. A render of a car at 3840 x 2160
                // straight after realtime waited three seconds for it, half of them for the writing of its files. Likewise a render stopped by
                // hand, and whatever comes after it.)
                if (!result.cancelled && !held && !standalone().on && (scene.plan->realtime || result.drained) && waiting()) result.cancelled = true;
                // Realtime's denoised pictures: the one waiting is of this frame, which is over; the frame's last is
                // denoised below, once the one in hand is out.
                if (denoiser) {
                    if (result.cancelled) denoiser->drop();
                    else denoiser->flush();
                    if (const unsigned n = denoiser->taken())
                        std::printf("MoonRay XPU2: realtime: %u pictures denoised, the last in %.1f ms (OptiX)\n", n,
                                    denoiser->milliseconds());
                    const std::string error = denoiser->error();
                    if (!error.empty() && denoiserError.empty()) {
                        denoiserError = error;
                        std::printf("MoonRay XPU2: realtime pictures are not denoised: %s\n", error.c_str());
                    }
                }
                // Stopped by hand: the picture as its previews showed it, no black where the frame had not come to yet.
                if (result.drained && !result.cancelled) fillDrained(result, *scene.plan, renderer->aovTables().channels);
                if (keepHeld || keepMixed) {
                    const std::vector<float>& kept = keepHeld ? heldPicture : onScreen;
                    for (size_t i = 0; i < size_t(width) * height; ++i)
                        for (int c = 0; c < 3; ++c) result.rgba[i * 4 + c] = kept[i * 3 + c];
                    std::printf(keepHeld ? "MoonRay XPU2: stopped before this frame's pictures came as far as the coarse first pass's: its picture kept\n"
                                         : "MoonRay XPU2: stopped while this frame's pictures were mixed with the coarse first pass's: the picture shown kept\n");
                }
                if (!result.cancelled) {
                    std::vector<float> rgb(size_t(width) * height * 3);
                    for (size_t i = 0; i < size_t(width) * height; ++i)
                        for (int c = 0; c < 3; ++c) rgb[i * 3 + c] = result.rgba[i * 4 + c];
                    // The last picture waits a moment for the host to have taken the one before it.
                    const auto until = Clock::now() + std::chrono::milliseconds(held ? 3000 : 300);
                    while (useShared && !sharedReady() && Clock::now() < until) std::this_thread::sleep_for(std::chrono::milliseconds(5));
                    if (held) {
                        // The keys asked for at a stop, each when the host has taken the one before.
                        for (const auto& key : holdKeys) {
                            const auto wait = Clock::now() + std::chrono::milliseconds(3000);
                            while (useShared && !sharedReady() && Clock::now() < wait) std::this_thread::sleep_for(std::chrono::milliseconds(5));
                            if (key == "beauty") publish(rgb, width, height);
                            else if (const aov::Output* out = previewOutput(key)) publishOutput(key, *out, result);
                        }
                        fs::remove(directory / "hold.txt", ignored);
                    } else {
                        const std::string view = viewKey();
                        std::vector<float> clean;
                        if (const aov::Output* out = previewOutput(view)) publishOutput(view, *out, result);
                        else if (denoising(view) && denoiser && denoiser->denoise(realtimePicture(result), clean)) {
                            std::lock_guard<std::mutex> lock(sharedMutex);
                            if (useShared)
                                shared.publishRows(id, "denoised_beauty", width, height, [&](unsigned y, float* to) { std::copy_n(&clean[size_t(y) * width * 3], size_t(width) * 3, to); });
                        } else publish(rgb, width, height);
                        // (Before the files, which are the processor's work for half a second and more: the card had gone down to a quarter of its speed by then.)
                        if (!standalone().on && scene.plan->realtime && !result.drained && !waiting()) readyAtRest();
                        bool filesLeft = false;  // (a command has come, and the files of this picture are not all there)
                        if (scene.plan->aovs) {
                            {
                                std::lock_guard<std::mutex> lock(sharedMutex);
                                shared.finish(result.rgba, width, height);
                            }
                            const auto writing = Clock::now();
                            const WritingRoom room;  // room to write in near the memory ceiling, deep files too
                            std::vector<std::string> warnings;
                            if (!scene.displayFilters.empty()) {
                                std::vector<std::vector<float>> filtered;
                                scene.displayFilters.run(*scene.plan->aovs, result, filtered);
                                size_t k = 0;
                                for (const aov::Output* out : scene.plan->aovs->all)
                                    if (out->result == aov::ResultDisplayFilter && k < filtered.size())
                                        result.displayFilters[out->name] = std::move(filtered[k++]);
                            }
                            // (Those of a frame stopped by hand for as long as nothing else is asked for: seven of a car's at 3840 x 2160 took 2.5 s.)
                            // (And realtime's, for a step or for a pull that may come: a picture done just before had the first step of one wait for its files, 0.6 s at
                            // 1280 x 720. They are written again once the mouse is let go, or with the next picture.)
                            std::atomic<bool> givenUp{false};
                            std::function<bool()> unwanted;
                            if (!standalone().on && scene.plan->realtime)
                                pullStops = !result.drained && pullMayStop(), unwanted = [&] { return (pullHeard() || waiting()) && (givenUp = true); };
                            else if (result.drained && !standalone().on) unwanted = waiting;
                            std::string error;
                            for (;;) {
                                givenUp = false;
                                error = aov::writeOutputs(*scene.plan->aovs, result, width, height, warnings, false, {}, unwanted);
                                if (!givenUp || waiting() || pullAwaited()) break;
                                warnings.clear();
                            }
                            pullStops = false, filesLeft = givenUp;
                            for (const auto& w : warnings) std::puts(("MoonRay XPU2: " + w).c_str());
                            cpu::need(error.empty(), error);
                            // What a stop or a frame's end waits on before the kit has its files.
                            const double wrote = std::chrono::duration<double>(Clock::now() - writing).count();
                            if (filesLeft) std::printf("MoonRay XPU2: a command came: this picture's output files left after %.2f s\n", wrote);
                            else std::printf("MoonRay XPU2: %zu output files written in %.2f s\n", scene.plan->aovs->files.size(), wrote);
                            // Deep files (aov_deep_write.h), "Wrote deep:" as MoonRay says it.
                            if (scene.plan->aovs->deep && result.deep && !filesLeft)
                                for (const aov::File& f : scene.plan->aovs->files) {
                                    bool mixed = false;
                                    if (!aov::deepFile(f, mixed)) continue;
                                    const std::string deepError = aov::writeDeepFile(f.name, f, *scene.plan->aovs, *result.deep, result.counts);
                                    cpu::need(deepError.empty(), deepError);
                                    std::printf("Wrote deep: %s\n", f.name.c_str());
                                }
                        }
                        if (standalone().on && !standalone().beauty.empty()) writeBeauty(standalone().beauty, result, width, height);
                        complete = !(result.drained && !standalone().on && waiting()) && !filesLeft;
                        if ((complete || filesLeft) && scene.plan->realtime && !part.on) unfinished.known = true, unfinished.tiles.assign(size_t((width + 7) / 8) * ((height + 7) / 8), 0);
                        std::printf("MoonRay XPU2: %s in %.2f s (CPU %llu samples, GPU %llu)\n", result.drained ? "drained" : "finished",
                                    result.seconds, (unsigned long long)result.cpuSamples, (unsigned long long)result.gpuSamples);
                        std::printf("MoonRay XPU2: memory: %s; GPU lane %s\n", memoryText().c_str(), gpu ? gpu->memoryText().c_str() : "none");
                        logTextures(*scene.plan, gpu && gpuUsable ? gpu.get() : nullptr, false);
                    }
                }
                outlines.watch(nullptr, id, 0, 0);
            } catch (const std::exception& e) {
                outlines.watch(nullptr, id, 0, 0);
                // Out of memory on the machine or the card as the scene is made ready, with textures that could be smaller:
                // texture overflow mode, the frame again with them halved, before the scene is given up to MoonRay XPU.
                const std::string why = e.what();
                const bool memory = dynamic_cast<const std::bad_alloc*>(&e) || why.find("texture overflow") != std::string::npos ||
                                    why.find("Decoded texture budget") != std::string::npos || why.find("Aggregate host texture budget") != std::string::npos ||
                                    // A budget run out counts where the textures are its cause (gpu_lane.h Buffer): else it is
                                    // said as it is, and the scene goes to MoonRay with it, its textures left as they are.
                                    (why.find("residency budget") != std::string::npos &&
                                     (why.find("textures the cause") != std::string::npos || why.find("Texture residency budget") != std::string::npos)) ||
                                    why == "CUDA error 2" ||  // CUDA_ERROR_OUT_OF_MEMORY
                                    why.rfind("OptiX error 7002", 0) == 0;  // OPTIX_ERROR_HOST_OUT_OF_MEMORY, then what OptiX wrote of it
                if (memory && !loaded && texture::nextOverflowSide()) {
                    std::printf("MoonRay XPU2: %s: textures %s\n", why.c_str(), texture::overflowWords().c_str());
                    std::fflush(stdout);
                    denoiser.reset();
                    renderer.reset();
                    refining.reset();
                    scene.dropForOverflow();
                    gpuPlan.reset();
                    if (gpu) gpu->dropScene();  // what it holds of the scene gone before the scene is made again, not after
                    // Where realtime's textures are capped (Pyramid::realtimeSide), steps above the cap would free nothing there.
                    while (scene.realtimeAsked() && texture::Pyramid::realtimeSide() &&
                           texture::overflowSide().load() > texture::Pyramid::realtimeSide() && texture::nextOverflowSide()) {}
                    goto renderFrame;
                }
                fallback(e.what());
                return 0;
            }
        }
    frameEnd:
        // Rhea's fade in (FadingShared) finished before the frame says it is done: the kit ends the frame on DONE, and the
        // fade's ticker published up to its length after it. A command come meanwhile ends the fade at once.
        if (complete) {
            const double waited = shared.settle(sharedMutex, [&] { return waiting(); });
            if (waited >= 0) {
                std::printf("MoonRay XPU2: Rhea: the frame's end waited %.0f ms for the fade in to end\n", waited * 1e3);
                std::fflush(stdout);
            }
        }
        shared.sayHashes(id);
        event(complete ? "DONE" : "CANCELED", id);
        rhea::stepLaps()("frame over");
        // Rhea's radiance cache on disk: the store written as a realtime frame ends, at most every 30 s while it learns.
        if (complete && rheaWanted) rheaKeyed(), rheaCache.saveLive(rheaView.store, 30.0);
        // The camera at rest, the frame ended: views about it learned ahead (rheaLearnAhead) while no command waits.
        // (Not with a region set: the card's film is what it goes on from.)
        if (complete && rheaWanted && !standalone().on && !part.on) rheaLearnAhead();
        // A render on its own ends with its frame.
        if (standalone().on) return complete ? 0 : 1;
        if (complete && !waiting()) readyAtRest();  // (where it gave way before the files were written)
    nextCommand:
        for (int tick = 0; !waiting(); ++tick) {
            // A second at rest: meshes that an older XPU2 kept as they were are packed, until a command comes (kept_meshes.h).
            if (tick == 50) cpu::atRest(true);
            if (!command.enabled()) pause(20);
            else if (command.waitOrPress(20) == 2 && wakes && gpu && gpuUsable && scene.plan && scene.plan->realtime) {
                // The mouse went down in Modo: a drag may come, and the card is woken for it (GpuLane::stir) until it does, or until
                // three tenths of a second after the kit last told of the mouse. The processor's cores too: those that Windows had
                // put to rest took 40 ms of a drag's first step to come back.
                const auto from = Clock::now();
                auto told = from;
                unsigned rounds = 0;
                // (And a drag's picture has its memory on the card: step_card.h.)
                if (rheaView.op.light && scene.plan && scene.plan->realtime && envOn("XPU2_SESSION_RHEA_PICTURE_CARD", true)) {
                    gpu->use();
                    async::StepCard::of(*gpu).warm(scene.plan->width, scene.plan->height, rhea::ObjectWarp::strideFor(size_t(scene.plan->width) * scene.plan->height, rheaView.op.objectRays));
                }
                // (Asked at each round: this may still be the last press, and the next one comes meanwhile.)
                const auto readyFor = [&] {
                    if (const int comes = pullComes(), asked = pullAsked.exchange(NothingPulled); comes || asked) std::max(comes, asked) == CutsPulled ? cutsAhead() : stillAhead();
                };
                readyFor();
                while (!waiting() && std::chrono::duration<double>(Clock::now() - told).count() < 0.3 && gpu->stir()) {
                    ++rounds;
                    turnCores();
                    if (command.waitOrPress(1) == 2) told = Clock::now();
                    readyFor();
                }
                std::printf("MoonRay XPU2: the mouse went down in Modo: graphics card and processor kept awake for %.0f ms (%u rounds)%s\n",
                            std::chrono::duration<double>(Clock::now() - from).count() * 1e3, rounds, waiting() ? ", a command came" : "");
                std::fflush(stdout);
            }
            // The kit's Draft switched (draft.txt) with nothing else changed: phase one drawn again, with or without its
            // lines (XPU2's picture comes again with the next command).
            if (rheaWanted && tick % 5 == 0 && scene.plan && scene.plan->realtime && rheaReadDraft() && rheaView.op.light == rheaLightNot().empty()) {
                rheaFadeIn = false;
                rheaEarlyPhaseOne(false);
            }
        }
        cpu::atRest(false);
        std::string mode_, delta, full;
        {
            std::ifstream file;
            std::istringstream memory;
            if (command.enabled()) memory.str(command.receive());
            else  // (a file just put in its place may be held a moment by something that looks at new files: a second at most)
                for (int tries = 0; tries < 100 && !file.is_open(); ++tries) {
                    if (tries) pause(10);
                    file.clear(), file.open(mailbox);
                }
            std::istream& input = command.enabled() ? static_cast<std::istream&>(memory) : static_cast<std::istream&>(file);
            if (!std::getline(input, id) || !std::getline(input, mode_) || !std::getline(input, delta) || !std::getline(input, full)) {
                fallback("an incomplete Modo session command");
                return 1;
            }
            // A fifth line, "drag": a step of a drag the kit follows (rheaDragStep); none (older kits, the release): not one.
            std::string more;
            rheaDragStep = std::getline(input, more) && (more == "drag" || more == "drag\r");
            if (!rheaDragStep) stepWaited = 0;
            partTold = mode_ == "region";
        }
        rhea::stepLaps()("command read");
        // (Not at a drag's next step, which Rhea draws over it and takes nothing of it: Realtime::drawsOverLast. It is kept after
        // all where that step is not drawn so. XPU2_SESSION_RHEA_KEEP_EACH=1: at every step, as before.)
        if (rheaKeepLater && !(rheaDragStep && rheaView.drawsOverLast() && !envOn("XPU2_SESSION_RHEA_KEEP_EACH", false))) {
            if (!rheaDragStep && !still.on) rheaView.keepScreenPublished(*rheaKeepLater);  // (that drag's: Realtime::laidOnScreen)
            rheaView.keepLast(*rheaKeepLater);
            rheaKeepLater = nullptr;
        }
        rhea::stepLaps()("last kept");
        // A drag's step under Rhea keeps geometry tessellated for the camera (Scene::keepCameraGeometry); the release, any
        // other command, tessellates it again. XPU2_SESSION_RHEA_DRAG_KEEP_TESSELLATION=0: each step tessellates it.
        scene.keepCameraGeometry = rheaDragStep && rheaWanted && envOn("XPU2_SESSION_RHEA_DRAG_KEEP_TESSELLATION", true);
        // XPU2_SESSION_STEP_PLAIN_LENS=0: a vintage lens parts the colours in a drag's steps too, a ray each.
        scene.plainLens = rheaDragStep && envOn("XPU2_SESSION_STEP_PLAIN_LENS", true);
        // XPU2_SESSION_POSES=0: a mesh a deformer gives another pose is tessellated anew at each, as any other edited.
        scene.posing = scene.plan && scene.plan->realtime && envOn("XPU2_SESSION_POSES", true);
        scene.passing = rheaDragStep && rheaWanted;
        // (Where Rhea's light is the processor's to work out, its rays go through the points here.)
        scene.cardPoses = scene.posing && gpu && gpuUsable && gpu->posesHere() && rheaView.op.light && gpu->rheaLightReady();
        if (!command.enabled()) fs::remove(mailbox, ignored);
        if (mode_ == "quit") {
            // Rhea's radiance cache: a flush the kit asked for first (Clear Radiance Cache leaves nothing to write), then
            // on disk what is not written yet (rhea/rhea_cache.h).
            rheaKeyed();
            if (rheaWanted && rheaCache.on()) {
                if (rheaCache.flushAsked(rheaView.store)) std::printf("MoonRay XPU2: Rhea: radiance cache flushed\n");
                rheaCache.saveAll(rheaView.store);
                std::fflush(stdout);
            }
            return 0;
        }
        try {
            rheaKeyed();  // its thread reads the scene
            if (mode_ == "full") {
                std::vector<std::string> list;
                for (size_t at = 0;;) {
                    const size_t bar = full.find('|', at);
                    list.push_back(full.substr(at, bar == std::string::npos ? std::string::npos : bar - at));
                    if (bar == std::string::npos) break;
                    at = bar + 1;
                }
                refining.reset();
                stillOver();
                scene.coarse = scene.coarseCamera = false;
                texture::resetOverflow();  // a scene loaded anew may fit: it steps down again if not
                if (gpu) gpu->dropScene();
                gpuPlan.reset();
                scene.load(list);
                scene.readTextureNeeds();
                scene.readPosed();
                event("RELOADED", id);
            } else if (mode_ == "delta") {
                try {
                    scene.apply(delta);
                } catch (const std::exception& e) {
                    // One told object by object may name what is not there: the scene whole, which the kit has, before it is given up. What
                    // was told of it so far goes with this one.
                    if (!scene.byObjects) throw;
                    std::printf("MoonRay XPU2: a change could not be made (%s): the whole scene is asked for\n", e.what());
                    std::fflush(stdout);
                    event("WHOLE", id);
                    goto nextCommand;
                }
            } else if (mode_ != "region") {  // (that one is of region.txt alone: partTold)
                fallback("an unknown Modo session command");
                return 1;
            }
        } catch (const std::exception& e) {
            fallback(std::string("the scene did not load: ") + e.what());
            return 0;
        }
    }
}

// moonray_xpu2 render -in <scene> [-in <more>] [-out <beauty>] [-threads <n>] [--mode 0|1|2]: the scene rendered by XPU2
// on this machine without Modo, as one frame of a preview session started with Render (its full samples, no coarse first
// pass), its render outputs written as the scene names them, and the beauty to -out where given. What XPU2 gives up is
// rendered by MoonRay from the same files, as a preview's is (MOONRAY_XPU2_MOONRAY, else runtime\moonray.exe beside
// runtime-xpu2). Exit code 0 when the picture is written, 1 otherwise.
int standaloneRender(int argc, char** argv, const fs::path& folder) {
    std::vector<char*> rest{argv[0]};
    std::string mode;
    for (int i = 2; i < argc; ++i) {
        const std::string k = argv[i];
        if (k == "--help" || k == "-h") {
            std::puts("moonray_xpu2 render -in <scene.rdla|.rdlb> [-in <more>] [-out <beauty.exr>] [-threads <n>] [--mode 0|1|2]\n"
                      "  Renders the scene with XPU2 on this machine, without Modo, and writes its render outputs as the scene\n"
                      "  names them; -out writes the beauty (with alpha) too. --mode: 0 the processor alone, 1 the graphics\n"
                      "  cards alone, 2 both (the default). A scene XPU2 cannot render is rendered by MoonRay instead.");
            return 0;
        }
        if (k == "--mode" && i + 1 < argc) {
            mode = argv[++i];
            continue;
        }
        rest.push_back(argv[i]);
    }
    Args args = parse(int(rest.size()), rest.data());
    if (args.scenes.empty()) {
        std::fprintf(stderr, "MoonRay XPU2 render: give the scene with -in (moonray_xpu2 render --help)\n");
        return 1;
    }
    // What the kit gives XPU2 when it starts it, where the shell has not: its own libraries and scene classes.
    auto setDefault = [](const char* name, const std::string& value) {
        if (!std::getenv(name)) _putenv_s(name, value.c_str());
    };
    const char* dso = std::getenv("RDL2_DSO_PATH");
    const char* root = std::getenv("REZ_MOONRAY_ROOT");
    const std::string heldDso = dso ? dso : "", heldRoot = root ? root : "";
    setDefault("RDL2_DSO_PATH", folder.u8string());
    setDefault("REZ_MOONRAY_ROOT", folder.u8string());
    const fs::path moonray = folder.parent_path() / "runtime" / "moonray.exe";
    if (fs::exists(moonray)) setDefault("MOONRAY_XPU2_MOONRAY", moonray.u8string());
    if (!mode.empty()) _putenv_s("XPU2_SESSION_MODE", mode.c_str());
    standalone().on = true;
    standalone().beauty = args.out;
    // A folder of its own for what the session stages, gone when it ends.
    const fs::path work = fs::temp_directory_path() / ("moonray_xpu2_render_" + std::to_string(GetCurrentProcessId()));
    std::error_code ignored;
    fs::remove_all(work, ignored);
    fs::create_directories(work);
    setDefault("TMPDIR", work.u8string());
    memoryCeiling();
    if (ceilingBytes) texture::textureBudget().store(std::max<uint64_t>(4ull << 30, uint64_t(ceilingBytes) / 2));
    texture::watchPressure(ceilingBytes);
    int code = 1;
    try {
        code = session(args, work);
        cpu::finishGeometryCache();
    } catch (const std::bad_alloc&) {
        fallback("MoonRay XPU2 ran out of the memory it may use (" + memoryText() + ")");
    } catch (const std::exception& e) {
        fallback(e.what());
    }
    fs::remove_all(work, ignored);
    if (!standalone().fellBack) return code;
    // MoonRay finds its own libraries beside it unless these name others: back as the shell had them.
    _putenv_s("RDL2_DSO_PATH", heldDso.c_str());
    _putenv_s("REZ_MOONRAY_ROOT", heldRoot.c_str());
    std::fprintf(stderr, "MoonRay XPU2 render: MoonRay renders the scene instead\n");
    return passThrough(int(rest.size()), rest.data());
}

// A crash said in the Render Log as the process ends (0xC0000005 alone said nothing of where): the exception and the
// faulting thread's stack, each frame as module+offset (for this program, addr2line -f -C -e moonray_xpu2.exe with
// 0x140000000 + the offset names the function). Written straight to the handle: a thread holding stdout's lock as
// another crashed would leave the report waiting for ever.
LONG WINAPI reportCrash(EXCEPTION_POINTERS* e) {
    static std::atomic<bool> once{false};
    if (once.exchange(true)) return EXCEPTION_CONTINUE_SEARCH;
    char text[6144];
    size_t n = 0;
    auto say = [&](const char* format, auto... values) {
        if (n >= sizeof text) return;
        const int k = std::snprintf(text + n, sizeof text - n, format, values...);
        if (k > 0) n = std::min(sizeof text, n + size_t(k));
    };
    const EXCEPTION_RECORD& r = *e->ExceptionRecord;
    say("\nMoonRay XPU2: ended by exception 0x%08lX", (unsigned long)r.ExceptionCode);
    if (r.ExceptionCode == EXCEPTION_ACCESS_VIOLATION && r.NumberParameters >= 2)
        say(" (%s 0x%llx)", r.ExceptionInformation[0] == 1 ? "writing" : r.ExceptionInformation[0] == 8 ? "running" : "reading",
            (unsigned long long)r.ExceptionInformation[1]);
    say(" on thread %lu, at:\n", (unsigned long)GetCurrentThreadId());
    CONTEXT c = *e->ContextRecord;
    for (int depth = 0; depth < 48 && c.Rsp; ++depth) {
        HMODULE m = nullptr;
        char path[MAX_PATH] = "?";
        if (c.Rip && GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
                                        reinterpret_cast<LPCSTR>(c.Rip), &m))
            GetModuleFileNameA(m, path, MAX_PATH);
        const char* leaf = std::strrchr(path, '\\');
        say("  %s+0x%llx\n", leaf ? leaf + 1 : path, (unsigned long long)(c.Rip - reinterpret_cast<DWORD64>(m)));
        DWORD64 base = 0;
        PRUNTIME_FUNCTION f = c.Rip ? RtlLookupFunctionEntry(c.Rip, &base, nullptr) : nullptr;
        if (!f) {
            // A leaf function, or a call to nowhere: the return address is where the stack points.
            if (depth && !m) break;
            c.Rip = *reinterpret_cast<const DWORD64*>(c.Rsp);
            c.Rsp += 8;
        } else {
            void* data = nullptr;
            DWORD64 frame = 0;
            RtlVirtualUnwind(UNW_FLAG_NHANDLER, base, c.Rip, f, &c, &data, &frame, nullptr);
        }
        if (!c.Rip) break;
    }
    DWORD wrote = 0;
    WriteFile(GetStdHandle(STD_OUTPUT_HANDLE), text, DWORD(n), &wrote, nullptr);
    return EXCEPTION_CONTINUE_SEARCH;
}

}  // namespace

#include "rhizome_session.inc"

int main(int argc, char** argv) {
    SetUnhandledExceptionFilter(reportCrash);
    const fs::path folder = executableFolder();
    if (argc >= 2 && (std::string(argv[1]) == "rhizome" || std::string(argv[1]) == "--rhizome-master" || std::string(argv[1]) == "--rhizome-node")) {
        // A node or master renders: its memory ceiling and the texture watch, as a session's. The identity verbs print
        // their answer alone (a script reads the hash rhizome id prints).
        const std::string verb = argc >= 3 ? argv[2] : "";
        if (std::string(argv[1]) != "rhizome" || verb == "node" || verb == "master") {
            memoryCeiling();
            texture::watchPressure(ceilingBytes);
        }
        try {
            return rhizomesession::run(argc, argv);
        } catch (const std::exception& e) {
            std::fprintf(stderr, "MoonRay XPU2 Rhizome: %s\n", e.what());
            return 1;
        }
    }
    if (argc >= 2 && std::string(argv[1]) == "render") return standaloneRender(argc, argv, folder);
    if (argc == 2 && std::string(argv[1]) == "--compile-shaders") return compileShaders(folder);
    if (argc == 2 && std::string(argv[1]) == "--shaders-compiled") return shadersCompiled(folder);
    if (argc == 2 && std::string(argv[1]) == "--list-devices") return listDevices();
    const char* directory = std::getenv("MOONRAY_MODO_SESSION");
    if (!directory) return passThrough(argc, argv);
    memoryCeiling();
    // Textures as decoded may take half of it (texture::textureBudget), 4 GB at least.
    if (ceilingBytes) texture::textureBudget().store(std::max<uint64_t>(4ull << 30, uint64_t(ceilingBytes) / 2));
    texture::watchPressure(ceilingBytes);
    try {
        const int code = session(parse(argc, argv), fs::u8path(directory));
        cpu::finishGeometryCache();  // the tessellations being written to the cache, whole
        return code;
    } catch (const std::bad_alloc&) {
        // Its memory ceiling (memoryCeiling) refused it more: the scene goes to XPU, the machine is left alone.
        fallback("MoonRay XPU2 ran out of the memory it may use (" + memoryText() + ")");
        return 0;
    } catch (const std::exception& e) {
        fallback(e.what());
        return 0;
    }
}
