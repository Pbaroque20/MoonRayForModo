// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// MoonRayForModo persistent preview protocol v1. Included after the CLI class.
// Scene mutations and start/stop always execute on the driver's owning thread.
#include <filesystem>
#include <fstream>
#include <thread>
#include <atomic>
#include <algorithm>
#include <map>
#include <chrono>
#include <memory>
#include <scene_rdl2/common/fb_util/FbTypes.h>
#include <scene_rdl2/common/fb_util/VariablePixelBuffer.h>
#include <moonray/rendering/rndr/RenderOutputDriver.h>
#include <cctype>
#include <cmath>
#include <limits>
#include <vector>
#include "modo_bucket_output.h"
#include "modo_protocol_line.h"
#include <sstream>
#include "modo_shared_image.h"
#include "modo_output_picture.h"
#include "modo_pass_preview.h"
#include "modo_tile_work.h"
#include "modo_scene_memory.h"

// A normal Windows thread sleep can round a 10 ms wait to a full system
// tick. Use the same local high-resolution timer as the CLI tile reporter.
class ModoSnapshotTimer {
    using Clock = std::chrono::steady_clock;
    HANDLE timer;
public:
    explicit ModoSnapshotTimer(bool enabled)
        : timer(enabled ? CreateWaitableTimerExW(nullptr, nullptr, CREATE_WAITABLE_TIMER_HIGH_RESOLUTION,
                                                 TIMER_MODIFY_STATE | SYNCHRONIZE) : nullptr) {}
    ModoSnapshotTimer(const ModoSnapshotTimer&) = delete;
    ModoSnapshotTimer& operator=(const ModoSnapshotTimer&) = delete;
    ~ModoSnapshotTimer() { if (timer) CloseHandle(timer); }

    void pollUntil(Clock::time_point due) {
        using namespace std::chrono;
        const auto remaining = duration_cast<microseconds>(due - Clock::now());
        // Continue checking for cancellation, view selection and camera input.
        const auto delay = std::min(microseconds(10000), std::max(microseconds(1000), remaining));
        LARGE_INTEGER wait;
        wait.QuadPart = -delay.count() * 10;
        if (timer && SetWaitableTimer(timer, &wait, 0, nullptr, nullptr, FALSE))
            WaitForSingleObject(timer, INFINITE);
        else
            std::this_thread::sleep_for(delay);
    }
};

// Hold the plugins a scene's classes came from in memory for as long as the session lasts. A context lets go of its scene, and
// with it of the plugins, before the structures on the graphics card, which may be the last to hold an instanced mesh: its
// attributes were then taken apart by a plugin no longer there, and the session ended (0xC0000409, where a change came just as
// those structures were done). A scene loaded whole again also finds them there, not to be read from the disk anew.
void modoHoldPlugins(const scene_rdl2::rdl2::SceneContext& scene)
{
    static std::map<std::string, HMODULE> held;
    for (auto entry = scene.beginSceneClass(); entry != scene.endSceneClass(); ++entry) {
        std::string path = entry->second->getSourcePath();
        if (path.empty() || held.count(path)) continue;
        std::string native = path;
        std::replace(native.begin(), native.end(), '/', '\\');
        // (As scene_rdl2 opened it: one more hold on a module that is there already.)
        held[path] = LoadLibraryExA(native.c_str(), nullptr, LOAD_WITH_ALTERED_SEARCH_PATH);
    }
}

void moonray::RaasCommandLineApplication::renderPersistent(const std::string& directory)
{
    namespace fs = std::filesystem;
    // The host that started this renderer may end without telling it to quit, as when it crashes. A renderer left
    // behind would hold its memory and the graphics card for good: so it ends itself the moment its host is gone.
    if (const char* host = std::getenv("MOONRAY_MODO_HOST")) {
        if (HANDLE process = OpenProcess(SYNCHRONIZE, FALSE, static_cast<DWORD>(std::strtoul(host, nullptr, 10)))) {
            std::thread([process]() {
                WaitForSingleObject(process, INFINITE);
                TerminateProcess(GetCurrentProcess(), 0);
            }).detach();
        }
    }
    const auto mailbox = fs::u8path(directory) / "command.txt";
    ModoSceneCommand command(std::getenv("MOONRAY_MODO_COMMAND"));
    auto waiting = [&]() { return command.enabled()?command.ready():fs::exists(mailbox); };
    // What a frame's preparation is broken off for: a scene to be loaded whole, or the end. A change to the scene there is
    // waits until the frame has begun: broken off, a preparation can leave half a geometry behind, and the change then had
    // the scene loaded whole. A value pulled did so at every other step (3.5 s of preparing on a car), and showed nothing.
    auto breaksOff = [&]() {
        if (!waiting()) return false;
        if (command.enabled()) return !command.change();
        std::ifstream file(mailbox);
        std::string number, kind;
        return !(std::getline(file, number) && std::getline(file, kind) && modoCommandChanges(number + '\n' + kind + '\n'));
    };
    auto event = [](const char* kind, const std::string& id) {
        modoProtocolLine(std::string("@@MODO_SESSION ") + kind + " " + id);
    };
    std::string id = std::getenv("MOONRAY_MODO_GENERATION") ? std::getenv("MOONRAY_MODO_GENERATION") : "0";
    std::unique_ptr<rndr::RenderContext> context;
    auto load = [&]() {
        if (context) modoHoldPlugins(context->getSceneContext());
        context.reset();
        context.reset(new rndr::RenderContext(mOptions, &mInitMessages));
        context->initialize(mInitMessages, rndr::RenderContext::LoggingConfiguration::ATHENA_DISABLED);
        context->setRenderMode(rndr::RenderMode::PROGRESSIVE);
        std::cout << "Modo native progressive preview / worker tiles" << std::endl;
        context->setRenderPrepCallBack({}, breaksOff);
    };
    load();
    ModoSharedImage sharedImage;
    const bool useShared=std::getenv("MOONRAY_MODO_SHARED")!=nullptr;
    for (;;) {
        event("APPLIED", id);
        bool complete = false;
        bool requireReload = false;
        if (!waiting()) {
            {
                // A scene that asks for its picture to be saved as it renders, or to be taken up from a
                // save, is rendered the way that does so. Its picture is shown as it comes on all the same.
                const auto& vars = context->getSceneContext().getSceneVariables();
                const bool saves = vars.get(scene_rdl2::rdl2::SceneVariables::sCheckpointActive) ||
                                   vars.get(scene_rdl2::rdl2::SceneVariables::sResumeRender);
                context->setRenderMode(saves ? rndr::RenderMode::PROGRESS_CHECKPOINT : rndr::RenderMode::PROGRESSIVE);
                if (saves) std::cout << "Modo session: saving the picture as it renders" << std::endl;
            }
            {
                // Whether this render takes the tiles with the most in them first: "1" in important.txt.
                std::ifstream important(fs::u8path(directory)/"important.txt");
                std::string asked;
                rndr::getRenderDriver()->setModoImportant(bool(important>>asked) && asked=="1");
            }
            // The view the host shows: the beauty, or another of the render's outputs, by its name.
            auto selectedView=[&]() {
                std::string key="beauty",selected;
                std::ifstream view(fs::u8path(directory)/"view.txt");
                if(std::getline(view,selected) && !selected.empty() && selected.size()<=64 &&
                   std::all_of(selected.begin(),selected.end(),[](unsigned char c){return std::isalnum(c)||c=='_';}))key=selected;
                return key;
            };
            auto& passView = *modoPassPreview();
            passView.reset();
            passView.show(selectedView());
            unsigned seenPass = 0, seenOutput = 0;
            const auto prep = context->startFrame();
            if (prep == rndr::RenderContext::RP_RESULT::FINISHED) {
                auto driver = rndr::getRenderDriver();
                const char* tileNames[]={"Top to bottom","Bottom to top","Left to right","Right to left","Morton","Random","Spiral square","Spiral rectangle","Morton shift / flip"};
                const unsigned tileOrder=driver->getFrameState().mTileSchedulerType;
                std::cout << "MoonRay tile dispatch order: " << (tileOrder<9?tileNames[tileOrder]:"Unknown")
                          << "; adaptive skipping and parallel completion can appear scattered." << std::endl;
                using Clock = std::chrono::steady_clock;
                const bool xpu = context->getCurrentExecutionMode() == mcrt_common::ExecutionMode::XPU;
                const char* show = std::getenv("MOONRAY_MODO_BUCKETS");
                const bool windowsXpu = xpu && rndr::modoGroupedTiles(true);
                // Linux preview policies change only the reader. Never clamp
                // the native work queue to obtain extra preview images.
                const char* completed = std::getenv("MOONRAY_MODO_LINUX_XPU_COMPLETED_ONLY");
                const bool linuxCompleted = xpu && !windowsXpu && completed && std::string(completed) == "1";
                const char* limited = std::getenv("MOONRAY_MODO_LINUX_XPU_LIMIT_PREVIEWS");
                const bool linuxLimited = xpu && !windowsXpu && !linuxCompleted && limited && std::string(limited) == "1";
                const bool passOnly = windowsXpu || linuxCompleted;
                const bool tracePasses = passOnly && std::getenv("MOONRAY_MODO_TRACE_PASSES");
                const bool showXpuTiles = xpu && !windowsXpu && show && show[0] == '1';
                if (xpu && !windowsXpu) {
                    std::cout << "MoonRay Linux XPU beauty previews: "
                              << (linuxCompleted ? "completed passes only" :
                                  linuxLimited ? "progressive (2 fps)" : "periodic") << std::endl;
                }
                XpuTileProgress tileProgress(*context);
                // RenderGui::updateProgressiveRendering uses the scene FPS with 1 ms slop.
                const auto interval = xpu ? tileProgress.period() - std::chrono::milliseconds(1)
                                          : std::chrono::microseconds(100000);
                ModoSnapshotTimer snapshotTimer(xpu);
                // The activity clock keeps the original scene FPS. In limited
                // mode only successful beauty transfers advance the second clock.
                auto lastSnapshot = Clock::time_point{};
                auto lastBeauty = Clock::time_point{};
                const auto beautyInterval = std::chrono::milliseconds(500);
                bool beautyPending = false;
                auto lastStatus = Clock::time_point{};
                unsigned lastFilmActivity=0;
                bool published=false;
                std::string lastView;
                // What the host asks to be handed at one asking, as the render goes on: its number, then the
                // views. Asked for when a render is stopped part way and its picture is to be kept.
                auto heldRequest=[&]() {
                    std::vector<std::string> keys;
                    std::ifstream hold(fs::u8path(directory)/"hold.txt");
                    std::string asked,key;
                    if(!(hold>>asked) || asked!=id)return keys;
                    while(hold>>key && keys.size()<16)
                        if(key.size()<=64 && std::all_of(key.begin(),key.end(),[](unsigned char c){return std::isalnum(c)||c=='_';}))keys.push_back(key);
                    return keys;
                };
                // Asked to finish with what it has in hand: the tiles the workers are on are rendered to the end,
                // the light of their samples comes in, and the frame ends there as a finished one, with every
                // file of it written. Asked for when a render is stopped part way and its picture is to be kept:
                // stopped at once, the tiles then in hand were left dark and coarse.
                auto drainRequest=[&]() {
                    std::ifstream drain(fs::u8path(directory)/"drain.txt");
                    std::string asked;
                    return bool(drain>>asked) && asked==id;
                };
                bool draining=false;
                std::vector<std::string> holdKeys;
                bool reportedMissingSamples=false;
                // The last value shown for each pixel of a view. A pixel a worker was adding to
                // while its picture was taken can be caught part way, lighter or darker than it
                // is; such a pixel keeps the value it last had when it was at rest.
                // Kept for each view that has been looked at, so that coming back to one (as when the beauty
                // and the denoiser's guides are asked for in turn at a stop) finds what it had.
                struct HeldView {
                    std::vector<float> steady, sampledBefore;
                };
                std::map<std::string,HeldView> heldViews;
                ModoTileWork::Snapshot tileStamps;
                bool finished=false;
                bool partView=false; // The view was last taken in the middle of a pass (XPU), of the tiles at rest.

                auto snapshot = [&](const std::string& key) -> bool {
                    if(useShared && !sharedImage.ready())return false;
                    const auto preview=fs::u8path(directory)/("preview_"+id+"_"+key+".pfm");
                    if (fs::exists(preview) || !context->isFrameReadyForDisplay()) return false;
                    scene_rdl2::fb_util::FloatBuffer sampleWeights;
                    scene_rdl2::fb_util::RenderBuffer pixels;
                    ModoOutputPicture output;
                    const bool isBeauty = key == "beauty";
                    const bool repeat = !heldViews.count(key) || (passOnly && (!holdKeys.empty() || key != lastView));
                    // XPU: a picture of a pass's end, all of its light in it, and nothing before the first. Of the film
                    // as it stands are periodic Linux previews alone, a view changed to in the middle of a pass, and
                    // the buffers handed over at a stop.
                    const bool ofPass = xpu && !finished && (isBeauty ? passView.read(pixels, seenPass, repeat)
                                                                      : passView.read(key, output, seenOutput, repeat));
                    if (xpu && !finished && !ofPass && (isBeauty || holdKeys.empty()) &&
                        (!passView.newerThan(0) || (passOnly && (isBeauty || passView.current(key))))) return false;
                    auto& tileWork = *modoTileWork();
                    // A denominator can be unchanged for many frames while lighting is in
                    // flight, in XPU mode and in vector mode. Only advance an entire 8x8
                    // tile if it was idle throughout this particular film copy.
                    const bool byTiles = !ofPass && !finished && tileWork.enabled();
                    // In scalar mode, and of a finished frame: snapshot sample coverage BEFORE color. Coverage alpha
                    // is unrelated: the environment can have zero alpha and valid, sampled RGB.
                    const bool byWeights = !ofPass && !byTiles;
                    bool filtered = false;
                    if (byTiles) tileWork.before(tileStamps);
                    if (byWeights) driver->snapshotWeightBuffer(&sampleWeights, true, false);
                    if (!ofPass) {
                        context->snapshotRenderBuffer(&pixels, true, false, false);
                        if (!isBeauty && !modoOutputPicture(*context, key, pixels, output, &filtered)) return false;
                    }
                    if (byTiles) tileWork.after(tileStamps);
                    // What a display filter has made of tiles at rest is whole at any time.
                    filtered = filtered && modoSettledFilters();
                    const unsigned wide=isBeauty?pixels.getWidth():output.pixels.getWidth();
                    const unsigned high=isBeauty?pixels.getHeight():output.pixels.getHeight();
                    if (!wide || !high) return false;
                    if(byWeights && (sampleWeights.getWidth()!=wide || sampleWeights.getHeight()!=high))return false;
                    // Coverage again, after the colours: where it differs from before, a worker
                    // touched the pixel in between.
                    scene_rdl2::fb_util::FloatBuffer weightsAfter;
                    if(byWeights)driver->snapshotWeightBuffer(&weightsAfter, true, false);
                    const bool compare=weightsAfter.getWidth()==wide && weightsAfter.getHeight()==high;
                    const size_t count=size_t(wide)*high;
                    if(!heldViews.count(key) && heldViews.size()>=6)heldViews.clear();
                    HeldView& held=heldViews[key];
                    std::vector<float>& steady=held.steady;
                    std::vector<float>& sampledBefore=held.sampledBefore;
                    if(steady.size()!=count*3){
                        steady.assign(count*3,std::numeric_limits<float>::quiet_NaN());
                    }
                    if(byWeights && sampledBefore.size()!=count)
                        sampledBefore.assign(count,std::numeric_limits<float>::quiet_NaN());
                    size_t missingSamples=0;
                    auto valueAt=[&](unsigned x,unsigned y,float* rgb) {
                        if(isBeauty){const auto& pixel=pixels.getRow(y)[x];rgb[0]=pixel[0];rgb[1]=pixel[1];rgb[2]=pixel[2];return;}
                        const unsigned channels=output.channels;
                        const float* value=reinterpret_cast<const float*>(output.pixels.getData())+(size_t(y)*wide+x)*channels;
                        rgb[0]=value[0];rgb[1]=channels>1?value[1]:value[0];rgb[2]=channels>2?value[2]:(channels==1?value[0]:0);
                    };
                    auto readPixel=[&](size_t i,float* rgb) {
                        const unsigned x=i%wide,y=i/wide;
                        float* kept=&steady[i*3];
                        if(!byWeights) {
                            if (ofPass || filtered || tileWork.ready(tileStamps, x, y)) {
                                valueAt(x,y,rgb);std::copy_n(rgb, 3, kept);return;
                            }
                            if (!std::isnan(kept[0])) {std::copy_n(kept, 3, rgb);return;}
                            // A tile not yet seen at rest in this view is drawn from one beside it that is, for as long
                            // as that lasts, rather than dark. (Under 0 these are past the picture's end.) What is
                            // handed over at a stop is the denoiser's guides, first hits that need no light: as they stand.
                            const unsigned beside[4][2]={{x-8,y},{x+8,y},{x,y-8},{x,y+8}};
                            if (holdKeys.empty()) for (const auto& at : beside)
                                if (at[0]<wide && at[1]<high && tileWork.ready(tileStamps, at[0], at[1])) {valueAt(at[0],at[1],rgb);return;}
                            valueAt(x,y,rgb);return;
                        }
                        valueAt(x,y,rgb);
                        // Preserve MoonRay's coarse-pass reconstruction; do not replace
                        // it using a weight snapshot captured at a different instant.
                        if(!(sampleWeights.getRow(y)[x]>0.f))++missingSamples;
                        const float sampled=sampleWeights.getRow(y)[x];
                        // What a pixel lacks while it is being added to is at most the light of the samples
                        // counted since its picture was last taken. Where those are a small share of all it
                        // has, it is as good as right and is shown as it is: held back, a pixel that is
                        // added to a little at every picture, as all are when the picture is being saved as
                        // it renders, would stay at what it was long before. Where they are a large share
                        // (a pass that doubles a tile's samples leaves it half as bright for a moment) it is
                        // held at what it last showed. One given its first samples since the last picture is
                        // held at the stand-in MoonRay drew for it while it had none, where there was one.
                        const float before=sampledBefore[i];
                        const float after=compare?weightsAfter.getRow(y)[x]:sampled;
                        const bool known=before>=0.f;   // not so for the first picture of a view
                        const float added=std::max(after-sampled,0.f)+(known?std::max(sampled-before,0.f):0.f);
                        const bool moving=!finished && known && added>0.03f*std::max(after,sampled);
                        sampledBefore[i]=sampled;
                        if (moving && !std::isnan(kept[0]) && (before>0.f || kept[0]+kept[1]+kept[2]>0.f)) {
                            std::copy_n(kept, 3, rgb);
                            return;
                        }
                        std::copy_n(rgb, 3, kept);
                    };
                    auto reportMissing=[&]() {
                        if(missingSamples && !reportedMissingSamples){
                            std::cerr << "MoonRay preview: coarse pixels use native reconstruction; worker outlines indicate sampled tile activity." << std::endl;
                            reportedMissingSamples=true;
                        }
                    };
                    partView = xpu && byTiles && !filtered;
                    if(useShared && sharedImage.publish(id,key,wide,high,readPixel)){reportMissing();return true;}
                    const auto temporary = fs::u8path(directory) / ("preview_" + id + ".tmp");
                    std::ofstream file(temporary, std::ios::binary);
                    file << "PF\n" << wide << " " << high << "\n-1.0\n";
                    for (size_t i=0; i<count; ++i) {
                        float rgb[3];readPixel(i,rgb);
                        file.write(reinterpret_cast<const char*>(rgb), sizeof(rgb));
                    }
                    reportMissing();
                    file.close();
                    if (!file) { fs::remove(temporary); return false; }
                    fs::rename(temporary, preview);
                    event(("FRAME_"+key).c_str(), id);
                    return true;
                };
                ModoBucketReporter tiles(id,driver->getWidth(),driver->getHeight(),*context,true);
                // A change waits for this frame's first picture, a second at most: each of a value pulled is seen then.
                const auto begun = Clock::now();
                auto stops = [&]() {
                    return waiting() && (published || breaksOff() || Clock::now() - begun >= std::chrono::seconds(1));
                };
                while (!context->isFrameComplete() && !stops()) {
                    if (windowsXpu) snapshotTimer.pollUntil(Clock::now() + std::chrono::milliseconds(10));
                    else if (xpu) snapshotTimer.pollUntil(lastSnapshot + interval);
                    else std::this_thread::sleep_for(std::chrono::milliseconds(20));
                    if(stops())break;
                    if(!draining && drainRequest()) {
                        draining=true;
                        context->requestDrain();
                        std::error_code ignored;fs::remove(fs::u8path(directory)/"drain.txt",ignored);
                        modoProtocolLine("Modo session: finishing with what is in hand");
                    }
                    holdKeys=heldRequest();
                    if(!holdKeys.empty()) {
                        // Handed over while the render still runs, and the render ended after: ended first, the
                        // light of the samples then in hand would never come, and their pixels be left dark. A
                        // view waits for the host to have taken the one before it.
                        // Asked for more than once, the views are taken in rounds, a moment apart: a pixel caught
                        // part way in one round is at rest in another, and the host takes the middle of them.
                        for(size_t n=0;n<holdKeys.size();++n) {
                            const std::string& key=holdKeys[n];
                            if(n && key==holdKeys[0])std::this_thread::sleep_for(std::chrono::milliseconds(80));
                            const auto until=std::chrono::steady_clock::now()+std::chrono::seconds(3);
                            bool handed=false;
                            while(!handed && std::chrono::steady_clock::now()<until) {
                                try { handed=snapshot(key); }
                                catch(const std::exception& e){std::cerr << "Modo held snapshot: " << e.what() << std::endl;break;}
                                if(!handed)std::this_thread::sleep_for(std::chrono::milliseconds(10));
                            }
                        }
                        std::error_code ignored;fs::remove(fs::u8path(directory)/"hold.txt",ignored);
                        break;
                    }
                    if (xpu && useShared && !sharedImage.ready()) continue;
                    const auto now=Clock::now();
                    const auto filmActivity=context->getFilmActivity();
                    const auto key=selectedView();
                    const bool snapshotIntervalElapsed = (now - lastSnapshot) >= interval;
                    const bool renderSamplesPending = filmActivity != lastFilmActivity;
                    const bool roChanged = key != lastView;
                    if (roChanged) passView.show(key);
                    const bool readyForDisplay = context->isFrameReadyForDisplay();
                    const bool newPass = xpu && (key == "beauty" ? passOnly && passView.newerThan(seenPass)
                                                                 : passView.newerThan(key, seenOutput));
                    const bool limitedBeauty = linuxLimited && key == "beauty";
                    const bool beautyDue = limitedBeauty && now - lastBeauty >= beautyInterval;
                    // Windows XPU shows its passes, of every buffer; one first asked for in the middle of a pass is
                    // taken again as its tiles come to rest, until that pass is done.
                    const bool refresh = windowsXpu && !partView
                        ? (roChanged || newPass)
                        : xpu ? ((snapshotIntervalElapsed && (renderSamplesPending || (beautyDue && beautyPending))) ||
                                 roChanged || newPass)
                              : ((!published || snapshotIntervalElapsed) &&
                                 (renderSamplesPending || roChanged || !published));
                    if (readyForDisplay && refresh) {
                        if (!xpu || now-lastStatus >= std::chrono::milliseconds(100)) {
                            lastStatus = now;
                            printStatusLine(*context, driver->getLastFrameMcrtStartTime(), false);
                            // How far the frame is, for the host's time estimate.
                            std::size_t submitted=0,total=0;
                            const float fraction=context->getFrameProgressFraction(&submitted,&total);
                            std::ostringstream progress;
                            progress << "@@MODO_PROGRESS " << id << " " << fraction;
                            modoProtocolLine(progress.str());
                        }
                        try {
                            // The first image and view changes are immediate. Skips
                            // update only progress and tile history. The final image
                            // and explicit hold requests bypass this loop's limiter.
                            const bool activityOnly = !roChanged &&
                                ((linuxCompleted && key == "beauty" && !newPass) ||
                                 (limitedBeauty && !beautyDue));
                            if (activityOnly || snapshot(key)) {
                                if (!activityOnly) published=true;
                                if (limitedBeauty) {
                                    beautyPending = activityOnly;
                                    if (!activityOnly) lastBeauty = now;
                                }
                                lastFilmActivity=filmActivity;
                                lastView=key;
                                if (xpu) lastSnapshot = now;
                                if (tracePasses && !activityOnly && key == "beauty")
                                    modoProtocolLine("@@MODO_PASS " + id + " " + std::to_string(seenPass));
                                if (showXpuTiles && !context->isFrameComplete())
                                    tileProgress.snapshot(id, driver->getWidth(), driver->getHeight());
                            }
                        } catch (const std::exception& e) {
                            std::cerr << "Modo progressive snapshot: " << e.what() << std::endl;
                        }
                        if (!xpu) lastSnapshot = Clock::now();
                    }
                }
                tiles.stop();
                complete = context->isFrameComplete() && !waiting();
                // Show a finished short pass before the output writer performs disk I/O. (One a change waits behind is shown
                // too, where its frame has shown nothing yet; its files are not written.)
                const bool unseen = context->isFrameComplete() && !published && !breaksOff();
                if(complete || unseen) {
                    finished=true;
                    // The previous pass may still occupy the single shared slot. Give its
                    // reader a bounded chance to acknowledge it before publishing the final.
                    if (useShared && passView.enabled.load()) {
                        const auto deadline=std::chrono::steady_clock::now()+std::chrono::milliseconds(500);
                        while(!sharedImage.ready() && (unseen || !waiting()) && std::chrono::steady_clock::now()<deadline)
                            std::this_thread::sleep_for(std::chrono::milliseconds(2));
                    }
                    try { snapshot(selectedView()); }
                    catch(const std::exception& e){std::cerr << "Modo final snapshot: " << e.what() << std::endl;}
                }
                context->stopFrame();
            } else {
                // Render preparation can leave partial geometry. Recover from the full snapshot.
                requireReload = true;
            }
        }
        if (complete) {
            renderOutput(*context);
            event("DONE", id);
        } else {
            event("CANCELED", id);
        }
        while (!waiting()) {
            if (command.enabled()) command.wait(50);
            else std::this_thread::sleep_for(std::chrono::milliseconds(50));
        }
        std::string mode, delta, full;
        {
            std::ifstream file;std::istringstream memory;
            if(command.enabled())memory.str(command.receive());else file.open(mailbox);
            std::istream& input=command.enabled()?static_cast<std::istream&>(memory):static_cast<std::istream&>(file);
            if (!std::getline(input,id) || !std::getline(input,mode) ||
                !std::getline(input,delta) || !std::getline(input,full))
                throw std::runtime_error("Incomplete Modo session command");
        }
        if(!command.enabled())fs::remove(mailbox);
        if (mode == "quit") return;
        if (mode == "full" || (mode == "delta" && requireReload)) {
            // A scene may come as several files, read in turn: its text, then the binary file holding its
            // geometry's long lists (the plugin's rdlb.py). They are named one after another, split by |, which no
            // Windows path holds.
            std::vector<std::string> files;
            for (size_t at = 0;;) {
                const size_t bar = full.find('|', at);
                files.push_back(full.substr(at, bar == std::string::npos ? std::string::npos : bar - at));
                if (bar == std::string::npos) break;
                at = bar + 1;
            }
            if (files.size() > 1) std::cout << "Modo session: scene files " << files.size() << std::endl;
            mOptions.setSceneFiles(files);
            load();
            event("RELOADED", id);
        } else if (mode == "delta") {
            // Use the same update -> startFrame path as the upstream CLI's -deltas.
            // startFrame regenerates changed geometry and rebuilds acceleration as needed.
            context->updateScene(delta);
        } else throw std::runtime_error("Unknown Modo session command");
    }
}
