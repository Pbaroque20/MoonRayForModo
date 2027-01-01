// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 Raphael Tobar. MoonLightIPR is not affiliated with DreamWorks Animation; see moonlightipr/NOTICE.md.
// MoonLightIPR preview session: a long-lived process the plugin feeds packed scenes.
// Usage: moonlightipr_session <kernel.ptx>
//
// Commands arrive on standard input, one per line:
//   scene <generation> <path>   load a packed scene and restart accumulation
//   step <generation> modo-step-v1 <whole> <bytes>   the scene last loaded whole (its generation) with its camera, some of its objects or
//                               its lights elsewhere: SceneLoader::step's bytes in hexadecimal, so that a drag's steps need no file and
//                               nothing else of the scene is told again. Answered as a scene is; FAILED asks for the scene whole.
//   step <generation> modo-cuts-v1 <whole> <count>   the same, the bytes themselves after the line, so many: Render Booleans may be
//                               among what is elsewhere, and their cut faces are long (StepCuts). For a host that found the word here.
//   wake                        a drag may come (the mouse went down in Modo): the graphics card is kept awake for a moment (Renderer::stir)
//   pause                       stop sampling but keep everything loaded
//   continue <generation>       sample on from where a pause left that scene (a mouse pressed that moved nothing)
//   finish <generation>         stop sampling and send what is rendered so far as the finished picture
//   film modo-film-v1 <film>    a dwVintageFilter's film the beauty goes through from now on, the picture there is as well;
//                               without one, none (ModoFilmImage::look). For a host that found the word in this program.
//   region modo-region-v1 <left> <top> <right> <bottom>   every sample goes into this part of the picture from now on (0 to 1 from its upper
//                               left corner), with what is rendered so far kept, there and about it; without numbers, into the whole picture
//                               again (Renderer::setFocus). It holds for the scenes that come as well. For a host that found the word here.
//   quit
// Events leave on standard output, in the form the MoonRay session already uses:
//   @@MODO_SESSION APPLIED <generation>    the scene is loaded
//   @@MODO_SHARED <generation> beauty ...  a frame is waiting in shared memory (with a film: display8_film, the picture
//                                        through it, and once none has come for a moment the numbers of both)
//   @@MODO_SESSION DONE <generation>       the picture is clean, or the sample target was reached
//   @@MODO_SESSION STEP <generation> <ms>  a drag's step has its first picture out, so long after it was taken up (kit: drag_pace.py)
//   @@MODO_SESSION SAMPLES <generation> <n> the frame about to be sent holds n samples a pixel
//   @@MODO_SESSION DEMAND <generation> <n> ... what the camera read each image at (demandSaid), once a scene has settled
// AOVs ("aov <n> <name>", 0 for the beauty): 1 to 4 a light pass (AovPass), 5 to 10 a geometry AOV (AovSlot n - 5), 11 the
// shadow matte (PASS_SHADOW). All
// of them are gathered beside the beauty, from its own paths, from the start; choosing one is only another picture
// sent, at once, in the middle of a render or after it. Each is sent under its name.
//   @@MODO_SESSION FAILED <generation>     the scene was rejected; the reason is on standard error
//   @@MODO_SESSION COMPILING <generation>  OptiX is compiling a kernel its cache does not hold, for that scene (0: the
//                                        first, as the session starts); nothing comes until
//   @@MODO_SESSION COMPILED <generation>   it is done
#include "moonlightipr/moonlightipr.h"
#include "display_lut.h"
#include "scene_loader.h"
#include "modo_film_image.h"
#include "../src/step_log.h"
#include "../../rhea/lens_glow.h"

#include <algorithm>
#include <chrono>
#include <cstdlib>
#include <condition_variable>
#include <deque>
#include <iostream>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

namespace {

// What the host writes: a line, and after that of a step told in bytes (modo-cuts-v1), these.
struct Command {
    std::string line;
    std::vector<char> bytes;
};

// Standard input blocks, so a reader thread hands commands to the render loop. It takes what has come by the block: by the library's getline,
// a character at a time, a cut face of 10,000 triangles took a fifth of a second to read, ten times what it took to draw.
class Commands {
public:
    Commands() : reader([this] {
        read();
        push({"quit", {}});     // the plugin closed the pipe or exited
    }) { reader.detach(); }

    bool waiting() {
        std::lock_guard<std::mutex> lock(mutex);
        return !lines.empty();
    }
    // Whether another scene, or another step of a drag, waits behind the line taken last: that one is not worth rendering any more.
    bool overtaken() {
        std::lock_guard<std::mutex> lock(mutex);
        for (const Command& command : lines)
            if (command.line.compare(0, 5, "step ") == 0 || command.line.compare(0, 6, "scene ") == 0) return true;
        return false;
    }
    // The line that next() would give, without taking it.
    std::string front() {
        std::lock_guard<std::mutex> lock(mutex);
        return lines.empty() ? std::string() : lines.front().line;
    }
    Command next() {
        std::unique_lock<std::mutex> lock(mutex);
        ready.wait(lock, [this] { return !lines.empty(); });
        Command command = std::move(lines.front());
        lines.pop_front();
        return command;
    }

private:
    void push(Command command) {
        { std::lock_guard<std::mutex> lock(mutex); lines.push_back(std::move(command)); }
        ready.notify_one();
    }
    // Until the host has closed its end.
    void read() {
        const HANDLE in = GetStdHandle(STD_INPUT_HANDLE);
        std::vector<char> block(size_t(1) << 20), held;
        size_t at = 0;      // what of held is handed on
        const auto more = [&] {
            DWORD got = 0;
            if (!ReadFile(in, block.data(), DWORD(block.size()), &got, nullptr) || !got) return false;
            if (at) held.erase(held.begin(), held.begin() + std::ptrdiff_t(at)), at = 0;
            held.insert(held.end(), block.begin(), block.begin() + got);
            return true;
        };
        for (;;) {
            size_t looked = at;
            const char* end = nullptr;
            while (!(end = looked < held.size() ? static_cast<const char*>(std::memchr(held.data() + looked, '\n', held.size() - looked)) : nullptr)) {
                const size_t seen = held.size() - at;
                if (!more()) return;
                looked = at + seen;
            }
            Command command;
            command.line.assign(held.data() + at, size_t(end - held.data()) - at);
            at = size_t(end - held.data()) + 1;
            if (!command.line.empty() && command.line.back() == '\r') command.line.pop_back();
            if (command.line.compare(0, 5, "step ") == 0 && command.line.find(" modo-cuts-v1 ") != std::string::npos) {
                const size_t count = size_t(std::strtoull(command.line.c_str() + command.line.rfind(' ') + 1, nullptr, 10));
                while (held.size() - at < count)
                    if (!more()) return;
                command.bytes.assign(held.begin() + std::ptrdiff_t(at), held.begin() + std::ptrdiff_t(at + count));
                at += count;
            }
            push(std::move(command));
        }
    }
    std::mutex mutex;
    std::condition_variable ready;
    std::deque<Command> lines;
    std::thread reader;
};

// The light passes (1 to LIGHT_PASSES, AovPass) and the geometry AOVs after them (AovSlot), as src/device/shared.h has them.
const unsigned LIGHT_PASSES = 4, GEOMETRY_AOVS = 6;
// After the geometry AOVs: the shadow matte, read as the fifth of the passes (PASS_SHADOW).
const unsigned SHADOW_AOV = LIGHT_PASSES + GEOMETRY_AOVS + 1;

// Each event is written whole (modo_protocol_line.h): a film's pictures are announced by a thread of their own.
void event(const char* kind, const std::string& generation) {
    modoProtocolLine("@@MODO_SESSION " + std::string(kind) + " " + generation);
}

// How many samples a pixel the frame just sent holds, for the label under the picture.
// The scene a kernel compiled now is for (setCompileNotice): "0" for the one the session begins with.
std::string compilingFor = "0";

void samplesSent(const std::string& generation, uint32_t samples) {
    modoProtocolLine("@@MODO_SESSION SAMPLES " + generation + " " + std::to_string(samples));
}

// What the camera's rays read each image at (Renderer::textureDemand), for the Texture Manager's On demand: the slots in
// order (each image by its index, then each UDIM set), 0 where none read it. Said once a scene's picture has settled.
//   @@MODO_SESSION DEMAND <generation> <slots> <texels across, a number a slot ...>
void demandSaid(const std::string& generation, const std::vector<uint32_t>& demand) {
    std::string line = "@@MODO_SESSION DEMAND " + generation + " " + std::to_string(demand.size());
    for (uint32_t value : demand) line += " " + std::to_string(value);
    modoProtocolLine(line);
}

// "film modo-film-v1 <film>" by its second word and the rest. The word stands in this program for the host to find
// (moonlightipr_session.py, shows_film), which tells a film to no other; it changes where what is told of one does.
void filmTold(ModoFilmImage& image, const std::string& word, const std::string& film) {
    if (word == "modo-film-v1") image.look(film);
    else std::cerr << "MoonLightIPR ignored a film not told as modo-film-v1" << std::endl;
}

// The part of the picture that takes every sample (region), as many as a picture is asked for and no more (the user, 2026-12-31: "moonlightIPR went
// over the 256 pixel sample limit when region view was turned on").
struct Region {
    bool on = false, changed = false;
    float at[4] = {0, 0, 1, 1};
    bool begun = false;     // the samples go there
    double share() const { return on ? double(at[2] - at[0]) * double(at[3] - at[1]) : 1.0; }
    // "region modo-region-v1 ..." by its second word and the rest; the word stands in this program for the host to find.
    void told(const std::string& word, const std::string& numbers) {
        if (word != "modo-region-v1") return void(std::cerr << "MoonLightIPR ignored a region not told as modo-region-v1" << std::endl);
        float v[4] = {0, 0, 1, 1};
        std::istringstream in(numbers);
        on = bool(in >> v[0] >> v[1] >> v[2] >> v[3]) && v[2] > v[0] && v[3] > v[1];
        for (int k = 0; k < 4; ++k) at[k] = on ? std::clamp(v[k], 0.0f, 1.0f) : float(k > 1);
        begun = false, changed = true;
    }
};

// The bytes of a step, as its command has them after the generation: "modo-step-v1 <whole> <hexadecimal>", or "modo-cuts-v1 <whole> <count>"
// and the bytes beside the line (raw). The first word stands in this program for the host to find (moonlightipr_steps.py), which tells a step
// to no other. whole: the scene loaded last.
std::vector<char> stepBytes(const std::string& told, std::vector<char>& raw, const std::string& whole) {
    const size_t first = told.find(' '), second = first == std::string::npos ? first : told.find(' ', first + 1);
    const bool plain = second != std::string::npos && told.compare(0, first, "modo-cuts-v1") == 0;
    if (second == std::string::npos || !(plain || told.compare(0, first, "modo-step-v1") == 0)) throw std::runtime_error("it is not told as modo-step-v1");
    if (whole.empty() || told.compare(first + 1, second - first - 1, whole) != 0) throw std::runtime_error("the scene it belongs to is not the one loaded");
    if (plain) return std::move(raw);
    const auto digit = [](char c) { return c >= '0' && c <= '9' ? c - '0' : c >= 'a' && c <= 'f' ? c - 'a' + 10 : -1; };
    std::vector<char> bytes;
    bytes.reserve((told.size() - second) / 2);
    for (size_t i = second + 1; i + 1 < told.size(); i += 2) {
        const int high = digit(told[i]), low = digit(told[i + 1]);
        if (high < 0 || low < 0) throw std::runtime_error("its bytes are not hexadecimal");
        bytes.push_back(char(high * 16 + low));
    }
    return bytes;
}

// How large a drag's pictures are drawn: whole, or at half their width and height and enlarged as they are denoised (Renderer::setQuarter), where a
// whole one would take longer than MOST, by how long the last ones took. In a window of three million pixels a CAD scene took 163 ms a picture
// and takes 53, the AC Cobra at Full HD 53 and 21, each as near to the clean picture as before (the user, 2026-12-31: "turning MoonRay into a
// next-gen rendering ecosystem"). Once so, the next drags are too until a whole one takes well under MOST: two drags alike look alike.
// MOONLIGHTIPR_QUARTER: 0, always whole; 1, always so.
class DragSize {
    // In nanoseconds a pixel of the picture: what denoising one takes, and one enlarged; and what tracing it takes, about a car's at first.
    static constexpr double CLEANED = 6.0, ENLARGED = 4.5, MOST = 30e6, FEWEST = 5e5;
    double traced = 18.0;
    bool last = false;
    const char* const chosen = std::getenv("MOONLIGHTIPR_QUARTER");

public:
    bool quarter(uint32_t width, uint32_t height) {
        if (chosen && chosen[0]) return chosen[0] != '0';
        const double pixels = double(width) * height;
        return last = pixels >= FEWEST && pixels * (traced + CLEANED) > (last ? 0.7 : 1.0) * MOST;
    }
    void took(double seconds, uint32_t width, uint32_t height, bool quartered) {
        const double each = 1e9 * seconds / std::max(1.0, double(width) * height);
        const double now = quartered ? 4.0 * (each - ENLARGED) : each - CLEANED;
        if (now > 0.0) traced += 0.25 * (std::min(now, 1000.0) - traced);
    }
};

}

// moonlightipr_session --warm <kernel.ptx> [features ...]: compiles kernels into OptiX's disk cache and exits, so that a
// preview started later finds them there (the plugin runs it as Modo opens). Those named, or else the plain one and
// every one this machine's scenes have used (Renderer::usedKernels); each is a moment where the cache already holds it.
// In the background: on half the processor's threads, so that the other half stay free for Modo, one kernel at a time,
// and one warm-up at once; it stops where free memory falls under 6 GB. At normal priority: below it, a render or
// anything else that kept every processor busy left it nothing, and it was not done when the preview wanted it. Says
// "@@MODO_SESSION WARMED <features> <seconds>" of each.
int warm(int argc, char** argv) {
    HANDLE alone = CreateMutexA(nullptr, FALSE, "Local\\MoonLightIPRWarm");
    if (alone && GetLastError() == ERROR_ALREADY_EXISTS) {
        std::cout << "MoonLightIPR warm-up already running" << std::endl;
        return 0;
    }
    if (!std::getenv("MOONLIGHTIPR_COMPILE_THREADS")) {
        const std::string threads = std::to_string(std::max(1u, std::thread::hardware_concurrency() / 2));
        _putenv_s("MOONLIGHTIPR_COMPILE_THREADS", threads.c_str());
    }
    try {
        moonlightipr::Renderer warming(argv[2]);
        std::vector<uint32_t> wanted;
        for (int i = 3; i < argc; ++i) wanted.push_back(uint32_t(std::strtoul(argv[i], nullptr, 10)));
        if (wanted.empty()) wanted = warming.usedKernels();
        for (const uint32_t features : wanted) {
            MEMORYSTATUSEX memory = {};
            memory.dwLength = sizeof(memory);
            if (GlobalMemoryStatusEx(&memory) && memory.ullAvailPhys < (6ull << 30)) {
                std::cout << "MoonLightIPR warm-up stopped: under 6 GB of memory free" << std::endl;
                break;
            }
            const auto began = std::chrono::steady_clock::now();
            warming.prepareKernel(features);
            std::cout << "\n@@MODO_SESSION WARMED " << features << " "
                      << std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count() << std::endl;
        }
    } catch (const std::exception& error) {
        std::cerr << "MoonLightIPR warm-up failed: " << error.what() << std::endl;
        return 1;
    }
    return 0;
}

// moonlightipr_session --prepare <srgb, 0 or 1> <file> [<srgb> <file> ...]: images of the packer's made ready for the card (compressed, with their
// smaller copies) and kept beside their files, without a card. A finer version of an image the preview goes on without is made so: made as a scene
// brought it, it held the picture still for half a second and more, three of them at 4096 pixels for 1.6 s (2026-12-31).
int prepare(int argc, char** argv) {
    bool all = true;
    for (int i = 2; i + 1 < argc; i += 2) {
        try {
            all = moonlightipr::prepareImage(argv[i + 1], argv[i][0] == '1') && all;
        } catch (const std::exception& error) {
            std::cerr << "MoonLightIPR image not made ready: " << error.what() << std::endl;
            all = false;
        }
    }
    return all ? 0 : 1;
}

// A kernel compiled in a process of its own (warm), below the rest of the machine's work, while another draws the scene. Not where the kit
// has warm-ups switched off (MOONRAY_MODO_MOONLIGHTIPR_WARM=0: test runs), and each once.
void compileBeside(const std::string& kernel, uint32_t features) {
    static std::vector<uint32_t> asked;
    const char* off = std::getenv("MOONRAY_MODO_MOONLIGHTIPR_WARM");
    if ((off && off[0] == '0') || std::find(asked.begin(), asked.end(), features) != asked.end()) return;
    asked.push_back(features);
    char self[MAX_PATH] = "";
    if (!GetModuleFileNameA(nullptr, self, MAX_PATH)) return;
    std::string line = "\"" + std::string(self) + "\" --warm \"" + kernel + "\" " + std::to_string(features);
    STARTUPINFOA start = {};
    start.cb = sizeof(start);
    PROCESS_INFORMATION made = {};
    if (!CreateProcessA(nullptr, line.data(), nullptr, nullptr, FALSE, CREATE_NO_WINDOW | BELOW_NORMAL_PRIORITY_CLASS, nullptr, nullptr, &start, &made)) return;
    CloseHandle(made.hThread);
    CloseHandle(made.hProcess);
    std::cout << "MoonLightIPR draws this scene with a program that has more in it than it needs; its own is compiled meanwhile (" << features << ")" << std::endl;
}

int main(int argc, char** argv) {
    if (argc >= 3 && std::string(argv[1]) == "--warm") return warm(argc, argv);
    if (argc >= 4 && std::string(argv[1]) == "--prepare") return prepare(argc, argv);
    if (argc < 2) {
        std::cerr << "Usage: moonlightipr_session <kernel.ptx>  |  moonlightipr_session --warm <kernel.ptx> [features ...]"
                     "  |  moonlightipr_session --prepare <srgb> <file> [...]" << std::endl;
        return 2;
    }
    try {
        // A kernel compiled for the first time keeps the preview waiting for a minute or more: said, so that the host
        // can say why nothing is shown.
        moonlightipr::setCompileNotice([](bool compiling) { event(compiling ? "COMPILING" : "COMPILED", compilingFor); });
        moonlightipr::setCompileBeside([kernel = std::string(argv[1])](uint32_t features) { compileBeside(kernel, features); });
        moonlightipr::Renderer renderer(argv[1]);
        // Every AOV gathered beside the beauty from the first sample, so that choosing one, or exporting them, renders
        // nothing again.
        renderer.setAovs(true);
        moonlightipr::SceneLoader loader(renderer);
        std::cout << "MoonLightIPR GPU preview on " << renderer.deviceName() << std::endl;
        // Kept for the life of the process, never destroyed: its reader thread is detached and still blocked on standard
        // input when the session ends, and a failure's return used to destroy its lock under it, the thread then
        // throwing std::system_error ("Invalid argument") and the process ending 0xC0000409 with the failure unsaid.
        Commands& commands = *new Commands;
        ModoFilmImage sharedImage;
        std::vector<float> pixels;
        // A followed drag's pictures sent ready to draw (display_lut.h), in a mapping of their own (another size).
        ModoSharedImage displayImage;
        DisplayTable displayTable;
        // And whether they are drawn at a quarter (DragSize): settled as a drag begins, for all of it.
        DragSize dragSize;
        bool dragQuartered = false;
        // When the scene or the step under way was taken up, and whether how long a drag's step took has been told since (STEP).
        std::chrono::steady_clock::time_point takenUp{}, stepDone{};
        bool stepTold = true;
        double stepWaited = 0;      // how long the step before it was done when this one came, in milliseconds

        // How long a render is spread over at least (see the render loop). MOONLIGHTIPR_PACE, in seconds, chooses for
        // experiments; 0 renders as fast as the graphics card can.
        const char* paced = std::getenv("MOONLIGHTIPR_PACE");
        const std::chrono::duration<double> pace(paced ? std::max(0.0, std::atof(paced)) : 8.0);

        // The scene last applied, for a finish to send as it stands.
        moonlightipr::SceneSettings lastSettings;
        std::string lastGeneration;
        // The scene last loaded whole, which a drag's steps are laid over (step).
        std::string wholeGeneration;
        rhea::LensGlow lensGlow;
        // Which picture is sent of a scene that is denoised: the denoised one, or the beauty as it is rendered.
        // Both are there all the while; the host says which it is looking at, and may change its mind at any time.
        bool showDenoised = true, viewChanged = false;
        // A render taken up again after a pause (continue): its pace counted from where it stood, not from nothing.
        bool resumed = false;
        Region region;
        const auto regionTold = [&](const std::string& line) {
            std::istringstream words(line);
            std::string word, numbers;
            std::getline(words >> word >> std::ws, numbers);
            region.told(word, numbers);
            renderer.setFocus(region.on ? region.at : nullptr);
        };
        bool afterDrag = false;     // the scene that comes is what a drag's steps led to
        // Whether a drag's pictures go by the one before them as they are denoised (the preferences' Temporal denoiser): MOONLIGHTIPR_TEMPORAL=1 as this
        // starts, and "temporal modo-temporal-v1 <0 or 1>" from then on. The kit looks for that word in this program before it says so.
        const char* goesBy = std::getenv("MOONLIGHTIPR_TEMPORAL");
        renderer.setTemporal(goesBy && goesBy[0] == '1');
        const auto temporalTold = [&](const std::string& line) {
            std::istringstream words(line);
            std::string word, on;
            words >> word >> on;
            if (word == "modo-temporal-v1") renderer.setTemporal(on == "1");
        };
        // The AOV looked at (its AovSlot, or -1 for the beauty), or the light pass (1 to 4, else 0), by the host's name for
        // it, which its frames are sent under.
        int aovShown = -1;
        unsigned passShown = 0;
        std::string aovName;
        // The picture sent: the AOV looked at, else the denoised picture or the beauty. Its name, and its numbers, three floats a pixel.
        auto pictureName = [&]() -> std::string { return (aovShown >= 0 || passShown) && renderer.aovs() ? aovName : std::string("beauty"); };
        const auto several = [](size_t n, const auto& f) { rhea::LensView::several(int(n), [&](int k) { f(size_t(k)); }); };
        auto readPicture = [&](const moonlightipr::SceneSettings& settings, float* to) {
            if (aovShown >= 0 && renderer.aovs()) return renderer.readAov(uint32_t(aovShown), to);
            // A light pass: not denoised.
            if (passShown && renderer.aovs()) return renderer.readPass(passShown, to);
            // The denoised picture whenever it is looked at: a render made without denoising (a Render, its denoised
            // beauty chosen once it is done) is denoised as it stands, not rendered again; the denoiser's albedo and
            // normal are gathered with every sample.
            if (showDenoised) renderer.readDenoised(to); else renderer.readBeauty(to);
            moonlightipr::stepLog()("read back");
            // Realtime through a hazy lens: what it spreads, laid over the picture.
            const size_t across = size_t(settings.width) * 3;
            if (settings.glow && lensGlow.of(*settings.glow, to, 3, settings.width, settings.height, several))
                several(settings.height, [&](size_t y) { lensGlow.row(unsigned(y), &to[y * across], 3, &to[y * across]); });
        };
        // Takes what the host says about that as it comes, in the middle of a render or between two. True where
        // something else is waiting, which is for the render to give way to.
        auto interrupted = [&]() {
            while (commands.waiting()) {
                const std::string line = commands.front();
                if (line.rfind("aov ", 0) == 0) {
                    // Another AOV while they are gathered (or the beauty): only another picture to send.
                    std::istringstream words(line.substr(4));
                    unsigned n = 0;
                    std::string name;
                    words >> n >> name;
                    // The first AOV asked for: the render begins again, gathering them all.
                    if (n && !renderer.aovs()) return true;
                    commands.next();
                    aovShown = n > LIGHT_PASSES && n < SHADOW_AOV ? int(n - LIGHT_PASSES - 1) : -1;
                    passShown = n <= LIGHT_PASSES ? n : n == SHADOW_AOV ? 5u : 0u;
                    aovName = n ? name : std::string();
                    viewChanged = true;
                    continue;
                }
                if (line.rfind("film ", 0) == 0) {
                    // Another film, or none: made of the last picture there, which need not be sent again.
                    std::istringstream words(line.substr(5));
                    std::string word, film;
                    std::getline(words >> word >> std::ws, film);
                    commands.next();
                    filmTold(sharedImage, word, film);
                    continue;
                }
                if (line.rfind("region ", 0) == 0) {
                    // Another part of the picture to render, with all there is: the loop goes on with that.
                    commands.next();
                    regionTold(line.substr(7));
                    continue;
                }
                if (line.rfind("temporal ", 0) == 0) {
                    commands.next();
                    temporalTold(line.substr(9));
                    continue;
                }
                if (line.rfind("view ", 0) != 0) return true;
                commands.next();
                const bool denoised = line.find(" beauty") == std::string::npos;
                if (denoised != showDenoised) { showDenoised = denoised; viewChanged = true; }
            }
            return false;
        };
        // Whether a drag's picture goes out ready to draw: its beauty looked at, and no film before it.
        const auto drawsItself = [&] { return displayTable.ready() && aovShown < 0 && !passShown && !sharedImage.films(); };
        // The last picture there drawn whole, where it is a drag's at a quarter: before anything else is made of it.
        const auto whole = [&] {
            if (renderer.quartered()) renderer.setQuarter(false), renderer.render();
        };
        auto send = [&](const moonlightipr::SceneSettings& settings, const std::string& generation) {
            if (!sharedImage.ready(generation)) return false;
            whole();
            // Said before the frame, so that the frame is shown with its own count.
            samplesSent(generation, renderer.sampleCount());
            // Read straight to where the kit takes it from.
            return sharedImage.publishBytes(generation, pictureName(), settings.width, settings.height, 3 * sizeof(float),
                [&](void* to) { readPicture(settings, static_cast<float*>(to)); });
        };

        // The graphics card kept awake until then (Renderer::stir): from one step of a drag to the next, and for the first of one as the
        // mouse goes down. MOONLIGHTIPR_STIR=0: never.
        const char* stirs = std::getenv("MOONLIGHTIPR_STIR");
        const bool wakes = !stirs || stirs[0] != '0';
        auto awake = std::chrono::steady_clock::now();
        for (;;) {
            while (wakes && !commands.waiting() && std::chrono::steady_clock::now() < awake) renderer.stir();
            Command said = commands.next();
            std::istringstream command(said.line);
            std::string verb, generation, path;
            command >> verb >> generation;
            std::getline(command >> std::ws, path);     // a path may contain spaces
            moonlightipr::SceneSettings settings;
            if (verb == "quit") return 0;
            if (verb == "display") {
                // "display <n> <path>": the display table a drag's pictures are drawn through; no path, none.
                if (path.empty()) displayTable.clear();
                else if (!displayTable.load(path)) std::cerr << "MoonLightIPR display table not read: " << path << std::endl;
                continue;
            }
            if (verb == "film") {
                filmTold(sharedImage, generation, path);
                continue;
            }
            if (verb == "region") {
                regionTold(generation + " " + path);
                // Sampled on from what there is, unless another scene is there already.
                if (lastGeneration.empty() || lastSettings.drag || !renderer.sampleCount() || commands.waiting()) continue;
                settings = lastSettings;
                generation = lastGeneration;
                resumed = true;
                goto render;
            }
            if (verb == "temporal") {
                temporalTold(generation + " " + path);
                continue;
            }
            if (verb == "vectors") {
                // "vectors <0|1> <moment>": the scene held at that moment of its shutter, for motion vectors without
                // motion blur; 0, spread over the shutter as before. Read as the next scene is.
                const bool held = generation == "1";
                renderer.setMotionHeld(held, held ? float(std::atof(path.c_str())) : 0.5f);
                continue;
            }
            if (verb == "aov") {
                const unsigned n = unsigned(std::strtoul(generation.c_str(), nullptr, 10));
                if (n > SHADOW_AOV) continue;
                aovShown = n > LIGHT_PASSES && n < SHADOW_AOV ? int(n - LIGHT_PASSES - 1) : -1;
                passShown = n <= LIGHT_PASSES ? n : n == SHADOW_AOV ? 5u : 0u;
                aovName = n ? path : std::string();
                // The first AOV asked for: rendered again, gathering them all, a render already finished as well, unless
                // the host has more to say first (a new scene).
                const bool again = n && !renderer.aovs();
                if (again) {
                    renderer.setAovs(true);
                    if (lastGeneration.empty() || commands.waiting()) continue;
                    settings = lastSettings;
                    generation = lastGeneration;
                    goto render;
                }
                // Between renders: the picture there is, sent as the one now looked at.
                if (!lastGeneration.empty() && renderer.sampleCount() > 0)
                    while (!interrupted() && !send(lastSettings, lastGeneration))
                        std::this_thread::sleep_for(std::chrono::milliseconds(2));
                continue;
            }
            if (verb == "wake") {
                awake = std::chrono::steady_clock::now() + std::chrono::milliseconds(300);
                // (The drag's first picture need not wait for the denoiser that enlarges it.)
                if (!lastGeneration.empty() && !lastSettings.drag) renderer.readyPassing(dragSize.quarter(lastSettings.width, lastSettings.height));
                continue;
            }
            if (verb == "pause") continue;      // stop sampling; the loaded scene stays for the next one
            if (verb == "continue") {
                // The mouse pressed for a drag stopped the render (pause) and was let go having moved nothing: the
                // scene is sampled on from the samples it has, unless another has come since.
                if (lastGeneration.empty() || generation != lastGeneration || commands.waiting()) continue;
                settings = lastSettings;
                resumed = true;
                goto render;
            }
            if (verb == "view") {
                // Between renders: the picture there is, sent again as the one now looked at.
                const bool denoised = path != "beauty";
                if (denoised != showDenoised) {
                    showDenoised = denoised;
                    if (!lastGeneration.empty() && renderer.sampleCount() > 0)
                        while (!interrupted() && !send(lastSettings, lastGeneration))
                            std::this_thread::sleep_for(std::chrono::milliseconds(2));
                    viewChanged = false;
                }
                continue;
            }
            if (verb == "finish") {
                // Stopped by the user, who wants what there is: sent whole, and reported as done once it is there (through
                // its film as well). What is looked at may change meanwhile: then that is sent.
                if (!lastGeneration.empty() && generation == lastGeneration && renderer.sampleCount() > 0) {
                    for (bool sent = false; !interrupted(); std::this_thread::sleep_for(std::chrono::milliseconds(2))) {
                        if (viewChanged) viewChanged = sent = false;
                        if (!sent) sent = send(lastSettings, generation);
                        if (sent && sharedImage.settled()) break;
                    }
                    if (!interrupted()) event("DONE", generation);
                }
                continue;
            }
            if ((verb != "scene" && verb != "step") || generation.empty() || path.empty()) {
                std::cerr << "MoonLightIPR ignored an unknown command" << std::endl;
                continue;
            }
            // A step of a drag with a newer one behind it: passed over, so that each picture is of where the mouse was a moment ago and not
            // of where it was as the picture before it began. Answered all the same.
            if (verb == "step" && commands.overtaken()) {
                event("APPLIED", generation);
                continue;
            }
            takenUp = std::chrono::steady_clock::now(), stepTold = false;
            stepWaited = verb == "step" && lastSettings.drag && stepDone.time_since_epoch().count() ? std::chrono::duration<double, std::milli>(takenUp - stepDone).count() : 0.0;
            try {
                compilingFor = generation;
                moonlightipr::stepLog().begin();
                if (verb == "step") {
                    const std::vector<char> bytes = stepBytes(path, said.bytes, wholeGeneration);
                    settings = loader.step(bytes.data(), bytes.size());
                } else {
                    wholeGeneration.clear();
                    settings = loader.apply(path);
                    wholeGeneration = generation;
                }
                moonlightipr::stepLog().say(generation + " applied");
            } catch (const std::exception& error) {
                std::cerr << (verb == "step" ? "MoonLightIPR step not taken: " : "MoonLightIPR scene rejected: ") + std::string(error.what()) + "\n" << std::flush;
                event("FAILED", generation);
                continue;
            }
            event("APPLIED", generation);
            if (settings.drag) {
                // (By the clock that the kit has as well, Windows' performance counter: it hears of this when Modo's thread comes to it.)
                char at[48];
                std::snprintf(at, sizeof at, " %.4f", std::chrono::duration<double>(takenUp.time_since_epoch()).count());
                event("TAKEN", generation + at);
            }
            if (settings.drag && !lastSettings.drag) dragQuartered = dragSize.quarter(settings.width, settings.height);
            renderer.setQuarter(settings.drag && dragQuartered && showDenoised && drawsItself());
            renderer.setPassing(settings.drag);
            afterDrag = lastSettings.drag && !settings.drag;
            lastSettings = settings;
            lastGeneration = generation;

        render:
            // How long so many samples take at the pace. (A region's are as much work as it is of the picture.)
            const auto atPace = [&](double samples) {
                return std::chrono::duration_cast<std::chrono::steady_clock::duration>(
                    (settings.flatOut ? std::chrono::duration<double>(0.0) : pace) *
                    ((region.begun ? std::max(region.share(), 0.0625) : 1.0) * samples / double(std::max<uint32_t>(1u, settings.targetSamples))));
            };
            const auto regionBegins = [&] {
                return region.on && !region.begun && !settings.drag && renderer.sampleCount() >= std::min(settings.targetSamples, moonlightipr::Renderer::FOCUS_FROM);
            };
            region.begun = false;
            region.begun = regionBegins(), region.changed = false;
            // Taken up again (continue): begun as long ago as its samples took at the pace, so that it goes on at that pace.
            auto began = std::chrono::steady_clock::now() - (resumed ? atPace(renderer.sampleCount()) : std::chrono::steady_clock::duration::zero());
            resumed = false;
            // Through a lens that parts the colours a pixel has all three in as many samples (settings.colours; one before them
            // is red, green or blue alone): these are not paced, and after a drag, whose last picture is of this very view, the
            // first picture waits for them, a quarter of a second at most.
            const uint32_t awaited = afterDrag ? settings.colours : 1u;
            afterDrag = false;
            auto lastFrame = began;
            uint32_t published = 0;
            auto rendered = began;      // when the last sample was asked for
            // The Texture Manager's On demand: what the camera read each image at, once 16 samples are in (or at the end).
            bool demandSent = false;
            auto sendDemand = [&]() {
                if (demandSent) return;
                demandSent = true;
                try {
                    demandSaid(generation, renderer.textureDemand());
                } catch (const std::exception& error) {
                    std::cerr << "MoonLightIPR texture demand not read: " << error.what() << std::endl;
                }
            };
            // The picture through the kit's display table, 8 bits a channel.
            const auto drawnInto = [&](void* target) {
                uint8_t* rgba = static_cast<uint8_t*>(target);
                // All of it on the card, and across once, what a hazy lens spreads laid over it there; but where the card will not.
                const moonlightipr::DisplayLattice table{displayTable.colors(), displayTable.size(), displayTable.shaper(), displayTable.across(),
                                                         displayTable.number()};
                moonlightipr::SpreadLight spread;
                if (settings.glow && lensGlow.ready(*settings.glow, settings.width, settings.height)) {
                    spread.size = lensGlow.cell(), spread.across = lensGlow.across(), spread.down = lensGlow.down();
                    std::copy_n(lensGlow.stays(), 3, spread.kept);
                    // (Some hundreds of cells: done before other threads would have begun.)
                    spread.laid = [&](const float* sums) {
                        return lensGlow.laid(sums, [](size_t n, const auto& f) {
                            for (size_t k = 0; k < n; ++k) f(k);
                        });
                    };
                }
                if (renderer.readDrawn(table, showDenoised, rgba, &spread)) return;
                pixels.resize(size_t(settings.width) * settings.height * 3);
                readPicture(settings, pixels.data());
                displayTable.apply(pixels.data(), settings.width, settings.height, rgba);
            };
            unsigned shownBeside = 0;       // of so many samples was the last one drawn into the kit's window of its own at rest
            auto publish = [&]() {
                // A drag's step, its beauty looked at, the display table loaded: sent ready to draw. (Through a film, that
                // is made of its numbers and draws it.)
                if (settings.drag && drawsItself()) {
                    if (!displayImage.ready()) return false;
                    if (!showDenoised) whole();     // (looked at as it is rendered since)
                    samplesSent(generation, renderer.sampleCount());
                    const bool sent = displayImage.publishBytes(generation, "display8_beauty", settings.width, settings.height, 4, drawnInto);
                    if (sent) published = renderer.sampleCount();
                    if (sent) dragSize.took(std::chrono::duration<double>(std::chrono::steady_clock::now() - rendered).count(), settings.width, settings.height, renderer.quartered());
                    if (sent && !stepTold) {
                        stepTold = true;
                        stepDone = std::chrono::steady_clock::now();
                        char took[48];
                        std::snprintf(took, sizeof took, " %.1f %.1f", std::chrono::duration<double, std::milli>(stepDone - takenUp).count(), stepWaited);
                        event("STEP", generation + took);
                    }
                    moonlightipr::stepLog()("made ready to draw");
                    moonlightipr::stepLog().say(generation + " drawn");
                    return sent;
                }
                // Something new in the scene, and Modo's thread, which takes the pictures, busy drawing it: seen meanwhile in that window.
                if (shownBeside != renderer.sampleCount() && ModoLivePicture::own().beside() && drawsItself()) {
                    shownBeside = renderer.sampleCount();
                    ModoLivePicture::own().write(settings.width, settings.height, drawnInto);
                }
                const bool sent = send(settings, generation);
                if (sent) published = renderer.sampleCount();
                moonlightipr::stepLog()("handed over");
                moonlightipr::stepLog().say(generation + " sent, " + std::to_string(renderer.sampleCount()) + " samples");
                return sent;
            };
            moonlightipr::stepLog().begin();
            while (!interrupted()) {
                // A region told of, or taken away, or a new picture with one that has enough everywhere: gone on with at its own pace.
                if (region.changed || regionBegins()) {
                    region.begun = region.changed = false;
                    region.begun = regionBegins();
                    began = std::chrono::steady_clock::now() - atPace(renderer.sampleCount());
                    published = 0;
                }
                if (renderer.sampleCount() >= settings.targetSamples || renderer.converged()) break;
                // (A drag's picture is drawn alone: its geometry AOVs are gathered again once it is let go.)
                renderer.setGeometryAovs(!settings.drag || aovShown >= 0);
                rendered = std::chrono::steady_clock::now();
                renderer.render();
                if (renderer.sampleCount() >= 16) sendDemand();
                // A step of a drag is shown though the next is there already: given way to, a quick drag showed none of its pictures.
                if (settings.drag && publish()) lastFrame = std::chrono::steady_clock::now();
                // Paced: the samples are spread over about PACE, however quickly the graphics card could gather
                // them, so that it is left room between them and an edit (a step of a drag) has it at once. The
                // first is shown as soon as it is rendered, with no wait; a scene the card cannot render that quickly is not slowed.
                // A scene that asks for it flat out (a playblast's frame) has no edit to leave room for.
                const auto due = began + atPace(renderer.sampleCount() - std::min(renderer.sampleCount(), settings.colours));
                while (std::chrono::steady_clock::now() < due && !interrupted() && !region.changed)
                    std::this_thread::sleep_for(std::min<std::chrono::steady_clock::duration>(due - std::chrono::steady_clock::now(), std::chrono::milliseconds(5)));
                if (interrupted()) break;
                // The other picture was asked for: it is sent at once, not at the next thirtieth of a second.
                if (viewChanged) { viewChanged = false; published = 0; }
                // Show the first sample at once, then at most 30 frames a second while an edit is fresh, and fewer as
                // the picture settles (each frame shown is denoised and copied): 10 a second after the first one,
                // 4 after four.
                const auto now = std::chrono::steady_clock::now();
                const auto settled = now - began;
                const auto interval = std::chrono::milliseconds(settled < std::chrono::seconds(1) ? 33 : settled < std::chrono::seconds(4) ? 100 : 250);
                if ((renderer.sampleCount() >= awaited || settled >= std::chrono::milliseconds(250)) && (!published || now - lastFrame >= interval)) {
                    if (publish()) lastFrame = std::chrono::steady_clock::now();
                }
            }
            if (interrupted()) continue;   // a newer scene replaces this one

            // The viewer may still hold the previous frame; wait for it before the final one, and for that one to be there
            // through its film.
            for (; !interrupted(); std::this_thread::sleep_for(std::chrono::milliseconds(2))) {
                if (region.changed) break;
                if (viewChanged) { viewChanged = false; published = 0; }
                if ((published == renderer.sampleCount() || publish()) && sharedImage.settled()) break;
            }
            // (Told of a region while the last picture went out.)
            if (region.changed && !interrupted()) {
                resumed = true;
                goto render;
            }
            if (renderer.converged() && !interrupted())
                std::cout << "MoonLightIPR clean at " << renderer.sampleCount() << " samples a pixel" << std::endl;
            if (!interrupted()) sendDemand();
            if (!interrupted()) event("DONE", generation);
            if (settings.drag) awake = std::chrono::steady_clock::now() + std::chrono::milliseconds(1500);
        }
    } catch (const std::exception& error) {
        std::cerr << "MoonLightIPR session failed: " << error.what() << std::endl;
        return 1;
    }
}
