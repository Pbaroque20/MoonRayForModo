// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Rhea as XPU2's realtime engine: a camera move's first picture drawn from the colours kept on the surfaces (the store,
// object_warp.h: phase one, DESIGN.md 30), or the last picture moved into the new view (mesh_warp.h), and XPU2's frame
// folded in over it as its samples come; XPU2 renders the camera at rest (DESIGN.md 24). The store learns from XPU2's
// samples (learn). Rhea's own frames of persistent probes (persistent.h, planes.h; DESIGN.md 18-25), off since the
// user's 2026-11-22 "probes off is better", left XPU2 on 2026-12-12: they stay in rhea/ for its own tools.
//
// The plan must carry Rhea's outputs (rdla.py writes them for XPU2 RT (Rhea)): the light emitted and the direct light
// at the first hit (LPEs C[<L.>O] and C[DGS][<L.>O]), the first hit's albedo, and the nearest and farthest first-hit
// depths (the state variable depth, math filters min and max).
#pragma once
#include "mesh_warp.h"
#include "phase_two.h"
#include "object_warp.h"
#include "async_render.h"
#include <algorithm>
#include <atomic>
#include <map>
#include <cstdio>
#include <thread>
#include <numeric>
#include <string>
#include <tuple>
#include <utility>

namespace rhea {

namespace async = xpu2::interactive::async;

struct RealtimeOptions {
    // A camera move's first picture (DESIGN.md 26): the last picture shown moved into the new view by its depths (warp),
    // at once, before any of the GPU's work; XPU2's pictures folded into it where their depths hold its points, the warp
    // counting as warpWeight samples (a hole filled from a neighbour, a quarter) and fading as XPU2's frame goes on.
    bool warp = true;
    double warpWeight = 8;
    // How far XPU2's samples' depths may lie from the warp's and still fold into it (mergeWarp): 2 tol + backTol,
    // relative (the depth tolerance and reach the probes and the back plane had, which the warp was measured with).
    double tol = 0.002, backTol = 0.01;
    // The warp as a mesh gradient (mesh_warp.h, DESIGN.md 28): the picture's colour at sparse points (cells of warpCell
    // pixels at 1280 x 720, finer where its depth jumps by warpJump), averaged over each point's surface (fully within
    // warpSoft of its plane, less up to warpJump), drawn as triangles into the new view; the environment moved as
    // directions; what lay behind filled from the farthest around it. Off: pixel by pixel, as DESIGN.md 26.
    bool warpMesh = true;
    double warpCell = 16, warpJump = 0.03, warpSoft = 0.01;
    // The warp's source is the last picture rendered: Rhea's frame, or XPU2's once its samples reach this share of the
    // pixels; a warp (or a picture mostly made of one) is never the next warp's source (warpChain: it was, and a long drag
    // lost more each step, down to black).
    double warpKeepCoverage = 0.95;
    bool warpChain = false;
    // The drag's picture from colours kept on the surfaces (object_warp.h, DESIGN.md 30): every picture kept as the
    // warp's source adds to the store, and a move's picture is the CPU scene's first hits coloured from it, streamed in
    // rings from the centre out. Off: the mesh gradient (warpMesh).
    bool objectSpace = true;
    // The store learns from XPU2's own samples as they come (Realtime::learn, the session's), not from the picture kept at
    // the next move (keepShown, depthsOf). XPU2_SESSION_RHEA_LEARN_RAW=0: from the kept picture, as before.
    bool learnRaw = true;
    double storeScale = 2, storeGrazing = 8;
    size_t objectRays = 60000;
    unsigned objectRings = 3;
    int objectLookupUp = 5;  // ObjectWarp::Options::lookupUp
    double objectFillDepth = 0.06;  // ObjectWarp::Options::fillDepth (0: the plain fill)
    bool objectAdaptive = true;     // ObjectWarp::Options::adaptive, adaptColour
    double objectAdaptColour = 0.06;
    bool objectAntialias = true;  // phase one's finished picture through FXAA (object_warp.h Fxaa)
    bool objectPackets = true;    // its rays four at a time, where the scene is triangles alone (ObjectWarp::Options::packets)
    bool objectFirstLook = true;  // realtime's first frame: the hits' material colours lit from the camera (ObjectWarp)
    // The store's light and albedo apart (ObjectStore::Options::albedo): the albedo in cells half as wide, multiplied by
    // the cells' light (the user's composite from the outputs the pictures carry). Off: the colours as they are.
    bool storeAlbedo = false;
    // An investigation of phase one: each picture drawn from the store (its colour, depth, state) written into this folder
    // as phase1-<n>.bin (objectInto; XPU2_SESSION_RHEA_PHASE1_DUMP). Empty: none.
    bool pictureCheck = false;       // each view drawn by the card and by the processor, and compared (checkCard)
    std::string pictureCheckFolder;  // and both kept there
    std::string phaseOneDump;
    // View-dependent light (DESIGN.md 35; ObjectWarp::Options::specular): the store keeps each surface's specular light
    // beside the light reflected toward the view that saw it (learning traces each pixel's first hit and its mirror ray),
    // and a new view's specular light is made again from what is reflected toward it. Needs the /rhea_diffuse output.
    bool specular = false;
    // The reflectance learned (each learned pixel's reflection) whether or not a new view's specular light is made again
    // (specular). Off: Rhea Draft's vector look needs only the diffuse light the cells keep anyway.
    bool learnSpecular = false;
    double specMax = 1.5, specShare = 0.3, specBlur = 0.15;
    bool specTrace = false;
    bool specDecouple = false;  // ObjectWarp::Options::specDecouple
    double specStrength = 0.25;  // ObjectWarp::Options::specStrength (a quarter: the user, 2026-12-18)
    bool specLights = false;    // ObjectWarp::Options::specLights
    int specLightPick = 4;
    // A first look lit by the scene's lights (ObjectWarp::Options::firstLight).
    bool firstLight = false;
    double storeSmoothSamples = 0;  // ObjectStore::Options::smoothSamples (XPU2_SESSION_RHEA_CACHE_SMOOTH)
    bool storeLearnPartial = false;  // ObjectStore::Options::learnPartial (XPU2_SESSION_RHEA_LEARN_PARTIAL)
    int firstLightSamples = 1, firstLightPick = 4;
    // Edges by object and crease (DESIGN.md 38): ObjectWarp::Options::objectEdges, and cells of one object each
    // (ObjectStore::Options::byObject; learning traces each pixel's first hit for its object).
    bool objectEdges = false, storeObjects = false;
    // The light alone in the store (DESIGN.md 50; the session's rheaSetLook; ObjectStore::Options::lightOnly,
    // ObjectWarp::Options::light): needs the /rhea_diffuse output. lightNoise: ObjectStore::Options'.
    bool light = false;
    // A pixel darker than one beside it by n counts 1 / (1 + this (n n - 1)) (lightClean). 0: whatever lies beside it.
    double lightBeside = 0.04;
    bool learning = true;  // false: the store as it was taken back, nothing more (tests; XPU2_SESSION_RHEA_LEARN)
    double lightNoise = 2.0, lightStrength = 1.0;
    // The sparse radiance cache (DESIGN.md 43): cells with their light's slope, fine ones only where the light changes.
    bool storeSparse = true;
    double storeSparseTolerance = 0.08, storeSparseMinWeight = 2.0;
    double creaseCos = 0.8;
    // The light smoothed over its surfaces (ObjectWarp::Options::smooth, DESIGN.md 39) and its settings.
    bool smooth = false;
    bool draft = false;  // Rhea Draft (ObjectWarp::Options::draft, DESIGN.md 42; the session sets the warp's options)
    int smoothPasses = 3;
    double smoothDepth = 0.02, smoothNormal = 32, smoothLight = 0.25;
    // XPU2's samples filtered before they are stored (Realtime::learn, DESIGN.md 40): each pixel's noise from its odd and
    // even samples' means (the film's odd sums; else its count), its colour merged with its surface's neighbours' within
    // filterRadius pixels by inverse variance (a neighbour whose colour differs by more than filterRange of their noise
    // weighing little: an edge or a texture is kept), and its weight in the store scaled by 1 / (1 + (noise / (filterNoise
    // x its light))^2).
    bool sampleFilter = false;
    int filterRadius = 2;
    double filterRange = 2.0, filterNoise = 0.1;
    // After a move's warp, the next move looked for this long before any of the GPU's work (seconds; the kit sends a
    // drag's steps about 60 ms apart): a drag then goes at the warp's pace, not the GPU frame's stop (0.2 s at 720p).
    // 0.15 s: in Modo the kit makes a step at each of its 60 ms ticks, with its own 18 ms or so, and sends it once the
    // last is applied: steps came 80 to 100 ms apart, past an 80 ms hold (RESULTS.md section 21).
    double dragHold = 0.15;
    // The head start (Realtime::headStart): phase one's colour counted as this many of XPU2's samples where it is sure of
    // it (0: none), and how far apart, relative and over XPU2's noise (1 / sqrt(samples)), the two may be for it to count.
    double headStart = 8.0, headStartPart = 3.0;
    // Realtime::progressive: how far apart, relative and over XPU2's noise, the two may be before phase one is let go.
    double progressivePart = 3.0;
    // The least share of the prior kept where the two part (0.25), and the samples' worth of the sampled neighbours' mean a
    // pixel of few samples shows (4).
    double progressiveKeep = 0.25, progressiveSpread = 4.0;
    // The fade by coverage (the user, 2026-11-28: "the GPU grid doesn't seem to fade in like before"): phase one's samples
    // held up to 1 + progressiveCoverHold times where XPU2 has sampled little of the pixel's neighbourhood (a square
    // progressiveCover pixels from it each way at 1280 wide, scaled with the picture; 0: off), as (1 - its share)^2, so
    // that XPU2's cells fade in across an area instead of each cell's pixels at once; the area covered, as before. The hold
    // 3 (it was 8) with phase one as 2 samples, not 8 (xpu2_session.cc progressivePrior): XPU2's passes show as they come
    // after a release, still fading in across an area (the user, 2026-12-06).
    double progressiveCover = 8.0, progressiveCoverHold = 3.0;
    unsigned threads = 4;     // the CPU's part (the store, the warp)
};

// Where Rhea's outputs lie in a pixel's AOV values (-1: missing).
struct RealtimeOutputs {
    int emission = -1, direct = -1, albedo = -1, depthMin = -1, depthMax = -1;
    int diffuse = -1;  // the light reflected diffusely at the first hit (LPE CD[DSG]*[<L.>O]; optional, DESIGN.md 35)
    bool complete() const { return emission >= 0 && direct >= 0 && albedo >= 0 && depthMin >= 0 && depthMax >= 0; }
};

// An output's first value in a pixel's AOV values, by its name (-1: none).
inline int outputOffset(const cpu::Plan& plan, const std::string& name) {
    if (!plan.aovs) return -1;
    for (const auto* o : plan.aovs->all)
        if (o->name == name && o->entry >= 0) return int(plan.aovs->entries[o->entry].offset);
    return -1;
}

inline RealtimeOutputs outputsOf(const cpu::Plan& plan) {
    RealtimeOutputs o;
    o.emission = outputOffset(plan, "/rhea_emission"), o.direct = outputOffset(plan, "/rhea_direct");
    o.albedo = outputOffset(plan, "/rhea_albedo");
    o.depthMin = outputOffset(plan, "/rhea_depth_min"), o.depthMax = outputOffset(plan, "/rhea_depth_max");
    o.diffuse = outputOffset(plan, "/rhea_diffuse");
    return o;
}

// Why a plan cannot take Rhea's frames (empty: it can). Rhea's lift is a still pinhole perspective camera's (DESIGN.md
// 19, cameras): other cameras, depth of field and motion blur are XPU2's frames as they were. A dwVintageCamera's lens is a
// pinhole's view too, from its pupil and bent (DESIGN.md 62, lens_view.h).
inline std::string unsupported(const cpu::Plan& plan) {
    if (!plan.paths) return "not the path tracer";
    if (!plan.pixelSamples.empty()) return "a pixel sample map";
    const surface::Camera& c = plan.camera;
    if (c.type == surface::CameraBake) return "a bake camera";
    if (c.type == surface::CameraDome && c.k[surface::DomeInterocular] != 0.0f) return "a dome's stereo eyes";
    if (c.type == surface::CameraSpherical && (c.flags & surface::SphInsideOut)) return "an inside-out spherical camera";
    if (!outputsOf(plan).complete()) return "the scene lacks Rhea's outputs";
    View v;
    if (!v.init(c, plan.width, plan.height)) return "the camera's view";
    return "";
}

// The state of one realtime view: the last picture shown and its warp into the camera, and the colours on the surfaces
// (the store) phase one draws a move from.
class Realtime {
public:
    RealtimeOptions op;

    // Everything forgotten: a new scene, an edit.
    void reset() {
        standsNot();
        startAnew();
    }
    // step: of a drag that pulls lamps, nothing else of the scene another. The last warp's memory is kept for the next one's (given
    // back and asked for again at every step, 23 MB of it took 5 ms), and the lamps that stand still are seen where they were
    // (LampsSeen): 18 ms more with the user's three softboxes (rhea/DESIGN.md 61).
    void startAnew(bool step = false) {
        picturesGone(step);
        mesh.clear();
        store.clear(), taught = 0;
        objectWarp.guessStale = objectWarp.plainStale = true;
        objectWarp.lampsStale = objectWarp.lampsStale || !step;
    }
    // The store alone begun anew, the picture on screen as it is.
    void learnAnew() { store.clear(), taught = 0, objectWarp.guessStale = objectWarp.plainStale = objectWarp.lampsStale = true; }
    // Lamps alone moved or edited (DESIGN.md 60): the light the store learned before stands but for what they changed of it, and
    // that phase one tells by rays. So a lamp pulled is laid over the light there is: no cold cache at each step, nor after it.
    // light: the store as it was set aside (StoreCache::park), and the scene it learned in; none: what stood already stays. False
    // where rays cannot tell the change (the environment's, a portal's, more lamps than ChangedMost): let go, as at any edit.
    // A lamp added is told as one that was dark, one taken away as one that is dark now: each is known by its name.
    std::shared_ptr<const ObjectStore> stood;
    double taught = 0;  // the samples a pixel the store has learned from since it was empty, over the view
    bool lampsChanged(const std::shared_ptr<const ObjectStore>& light, const std::shared_ptr<const cpu::Plan>& before, const cpu::Plan& now) {
        namespace L = xpu2::interactive::lights;
        ObjectWarp::Standing& st = objectWarp.standing;
        if (light) stood = light, stoodPlan = before, st.store = light.get(), st.made = ++standings, st.seen = true;
        std::vector<L::Light> gone;
        std::vector<unsigned> goneAs, fresh;
        if (!stood || !stoodPlan || !lampsApart(*stoodPlan, now, gone, goneAs, fresh)) {
            standsNot();
            return false;
        }
        // (What is told of the lamps as they were stays from step to step, as long as they are the same ones.)
        if (light || goneAs != st.goneAs) st.told = ++standings;
        st.gone = std::move(gone), st.goneAs = std::move(goneAs), st.fresh = std::move(fresh);
        return true;
    }
    // The lamps that are others in one scene than in another before it, in places or settings alone: those as they were (gone; goneAs: which of the scene's
    // they are now) and as they are (fresh). False: it cannot be told, or there are too many.
    static bool lampsApart(const cpu::Plan& before, const cpu::Plan& now, std::vector<xpu2::interactive::lights::Light>& gone, std::vector<unsigned>& goneAs, std::vector<unsigned>& fresh) {
        namespace L = xpu2::interactive::lights;
        gone.clear(), goneAs.clear(), fresh.clear();
        const auto alone = [](const L::Light& l) { return l.type != L::Env && l.type != L::Portal && !l.ref && !l.hasPortal && !l.rayTerminator; };
        bool told = now.lightMotion.empty() && namedLights(before) && namedLights(now);
        std::map<std::string, unsigned> are;
        for (unsigned i = 0; told && i < now.lights.size(); ++i) are.emplace(now.lightNames[i], i);
        for (unsigned i = 0; told && i < before.lights.size(); ++i) {
            const L::Light& a = before.lights[i];
            const auto it = are.find(before.lightNames[i]);
            if (it == are.end()) {  // (it lit what every light lights: which objects a lamp that is no more lit cannot be asked)
                const int as = everywhere(now);
                told = alone(a) && inEverySet(before, i) && as >= 0;
                gone.push_back(a), goneAs.push_back(unsigned(std::max(as, 0)));
                continue;
            }
            const unsigned j = it->second;
            are.erase(it);
            if (sameLamp(a, now.lights[j])) continue;
            told = alone(a) && alone(now.lights[j]);
            gone.push_back(a), goneAs.push_back(j), fresh.push_back(j);
        }
        for (const auto& [name, i] : are) told = told && alone(now.lights[i]), fresh.push_back(i);
        return told && std::max(gone.size(), fresh.size()) <= xpu2::interactive::rhealight::ChangedMost;
    }
    // Lamps alone pulled while the picture stands (DESIGN.md 74): what of them is another than as the drag began. The store's light stays where it is.
    bool lampsPulled(const cpu::Plan& before, const cpu::Plan& now) {
        ObjectWarp::Standing& st = objectWarp.standing;
        std::vector<unsigned> goneAs;
        const std::vector<unsigned> had = st.goneAs;
        const bool first = st.gone.empty();
        if (!st.here || !lampsApart(before, now, st.gone, goneAs, st.fresh)) return false;
        if (first || goneAs != had) st.told = ++standings;
        st.goneAs = std::move(goneAs), st.seen = true;
        return true;
    }
    static bool namedLights(const cpu::Plan& p) { return p.lightNames.size() == p.lights.size(); }
    // The same lamp, whatever its number among the lights.
    static bool sameLamp(xpu2::interactive::lights::Light a, const xpu2::interactive::lights::Light& b) {
        a.index = b.index;
        return std::memcmp(&a, &b, sizeof a) == 0;
    }
    // Whether every set of lights has this one; the first that every set has (-1: none).
    static bool inEverySet(const cpu::Plan& p, unsigned i) {
        const size_t words = p.lightSetWords;
        bool all = words && !p.lightSetBits.empty();
        for (size_t at = 0; all && at + words <= p.lightSetBits.size(); at += words) all = p.lightSetBits[at + (i >> 5)] >> (i & 31) & 1u;
        return all;
    }
    static int everywhere(const cpu::Plan& p) {
        for (unsigned i = 0; i < p.lights.size(); ++i)
            if (inEverySet(p, i)) return int(i);
        return -1;
    }
    void standsNot() { stood.reset(), stoodPlan.reset(), objectWarp.standing = ObjectWarp::Standing{}; }
    std::shared_ptr<const cpu::Plan> stoodPlan;  // the scene that light was learned in: its lamps as they were
    std::uint64_t standings = 0;
    // The look a scene is drawn in (op.light). Another than before, with the scene, an edit or the style chosen: the cells hold
    // the other one's colours, and learning, which takes the store's kind from op.light, would read them as its own. Let go.
    void look(bool light) {
        if (op.light == light) return;
        op.light = light;
        reset();
    }
    // Materials alone edited: the pictures of them let go, and the next frame drawn by phase one from the store, as one of a
    // store taken back is. The light the store holds is of places, not of the material: what of it goes (store.forget) goes
    // after that picture, or where a value is pulled once for all its steps; before it where the store holds the old look
    // itself (store.showsColourOf).
    void materialsEdited() {
        picturesGone(true);
        mesh.clear();
        objectWarp.plainStale = true, objectWarp.standing.seen = false;
        forgetSeen();
    }
    // Render Booleans alone edited (DESIGN.md 66): the pictures go, as at any edit, and what was worked out from the surfaces, but not
    // the light. The store holds the light of places, and all the surfaces stand where they stood but for what a cutter takes away
    // and the cut faces: those have none where they come to be, and are lit by rays, as all is that the store does not know
    // (DESIGN.md 59). b: the plan with the cuts. step: of a drag, through which what else was told of the surfaces stands too.
    void cutsEdited(const cpu::Plan& b, bool step = false) {
        objectWarp.keepsAnswers = !op.light ? 0 : objectWarp.answersKept() && !movedSince(b) ? 2 : step ? 1 : 0;
        picturesGone(true);
        mesh.clear();
        forgetSeen();
        if (!step) objectWarp.guessStale = objectWarp.plainStale = objectWarp.lampsStale = true, objectWarp.standing.seen = false;
    }
    // Something added to the scene or taken from it, its lights as they were (DESIGN.md 68): the light of every other place stands, each object's
    // under the number it has now (ObjectStore::renumber). What is new has none, and is lit by rays, as all is that the store does not know.
    void objectsEdited(const cpu::Plan& b, const std::vector<std::uint32_t>& now, const std::vector<std::uint8_t>& shaded) {
        bool same = std::none_of(shaded.begin(), shaded.end(), [](std::uint8_t s) { return s != 0; });
        for (size_t k = 1; same && k < now.size(); ++k) same = now[k] == k;
        if (!same) store.renumber(now, shaded);
        cutsEdited(b);
        objectWarp.keepsAnswers = 0;
    }
    // Things in the view pulled, or bent, the camera where it is and the lamps as they were (DESIGN.md 73): the light of every place stands, and what
    // these change of it is told by rays, in the scene as it is and as it was (ObjectWarp::standing, here). What was worked out for places that had
    // no light goes: some are elsewhere at each step.
    void thingsMoved() {
        objectWarp.keepsAnswers = 0, objectWarp.guessStale = true;
        picturesGone(true);
        mesh.clear();
        forgetSeen();
    }
    // What is on the screen for this view, where it is known (keepScreen); null: it is not.
    const async::RenderResult* onScreen(const cpu::Plan& b) const {
        return keptScreen.valid && keptScreen.w == b.width && keptScreen.h == b.height && sameCamera(keptScreen.camera, b.camera) &&
                       keptScreen.picture.rgba.size() == size_t(b.width) * b.height * 4
                   ? &keptScreen.picture
                   : nullptr;
    }
    // The last step's picture, which was laid on that (ObjectWarp::laid), as what is on the screen now: with the samples each pixel had where nothing
    // is to be seen to have changed, and none of XPU2's where something did (others: a pixel each, 2 there).
    bool laidOnScreen(const cpu::Plan& b, const std::vector<std::uint8_t>& others) {
        layDepths(), home();
        const size_t n = size_t(b.width) * b.height;
        if (!onScreen(b) || !warped.valid || others.size() != n || warped.color.size() != n * 3 || warped.depth.size() != n) return false;
        async::RenderResult& to = keptScreen.picture;
        if (to.counts.size() != n) to.counts.assign(n, 1u);
        const size_t stride = to.aov.size() / n;
        const RealtimeOutputs o = outputsOf(b);
        parallel(std::max(1u, op.threads), b.height, [&](size_t y) {
            for (size_t i = y * b.width; i < (y + 1) * b.width; ++i) {
                std::copy_n(&warped.color[i * 3], 3, &to.rgba[i * 4]);
                if (others[i] < 2) continue;
                to.counts[i] = 1, to.rgba[i * 4 + 3] = warped.depth[i] > 0 ? 1.0f : 0.0f;
                if (!stride) continue;
                std::fill_n(&to.aov[i * stride], stride, 0.0f);
                if (o.depthMin >= 0) to.aov[i * stride + size_t(o.depthMin)] = warped.depth[i];
                if (o.depthMax >= 0) to.aov[i * stride + size_t(o.depthMax)] = warped.depth[i];
            }
        });
        copied(to, warped.screen), ++screens;
        return true;
    }
    // XPU2 at rest (DESIGN.md 24): Rhea draws the camera's moves, XPU2 the camera at rest. Whether the plan's camera, or
    // the picture's size, is another than the one last seen (see): a camera move.
    bool movedSince(const cpu::Plan& b) const {
        return !haveSeen || !sameCamera(seenCamera, b.camera) || seenW != b.width || seenH != b.height;
    }
    // The camera as last seen forgotten: the next frame counts as a camera move, so that phase one draws it from the store
    // (rhea_cache.h: a store taken back for realtime turned on again, the camera where it was).
    void forgetSeen() { haveSeen = false; }
    // The camera and the picture's size, as seen now.
    void see(const cpu::Plan& b) {
        seenCamera = b.camera, haveSeen = true, seenW = b.width, seenH = b.height;
        W = b.width, H = b.height, N = size_t(W) * H;
    }
    // A camera move's first picture (DESIGN.md 26, 28): the last picture rendered (keepShown) moved into the plan's
    // camera - as a mesh gradient (warpMesh: mesh_warp.h), else each pixel lifted by its depth and the nearest kept, the
    // holes a move opens filled from the farthest neighbour, three passes; its outputs moved with it (each pixel's from
    // the picture's pixel nearest its place in the mesh). False where there is no picture to move (a new scene,
    // an edit, another size), the camera is a lens camera's (spherical, fisheye, dome: each pixel's lift a search), or the
    // warp is off.
    const async::RenderResult* warpTo(const cpu::Plan& b) { return warpInto(b, warpPicture) ? &warpPicture : nullptr; }
    bool warpInto(const cpu::Plan& b, async::RenderResult& out) {
        warped.valid = false, objectDrawn = false;
        // The warp's picture is another warp's from here on, unless objectInto lays it again: laidBefore, its outputs still
        // such a picture's (zeroed at every step before, the note of it cleared here and read below).
        laidBefore = &out == &warpPicture ? objectLaid : Laid{};
        if (&out == &warpPicture) objectLaid = Laid{}, depthsDue = coloursDue = outputsDue = false;
        else layDepths();
        warped.screen.rgba.clear(), warped.screen.aov.clear(), warped.screen.counts.clear();
        // No picture kept yet (realtime's first frame): the surfaces' colours (store) or, the store empty, the first look.
        if (op.warp && !last.valid && op.objectSpace && op.objectFirstLook && traceScene) {
            View nv;
            if (!nv.init(b.camera, b.width, b.height) || nv.kind == View::Directional) return false;
            if (nv.needsDepthScale()) nv.setDepthScale(1e7);
            const size_t stride = traceScene->aovTables.channels;
            return objectInto(b, nv, out, stride);
        }
        if (!op.warp || !last.valid || last.W != b.width || last.H != b.height || last.view.kind == View::Directional) return false;
        View nv;
        if (!nv.init(b.camera, b.width, b.height) || nv.kind == View::Directional) return false;
        if (nv.needsDepthScale()) nv.setDepthScale(last.view.depthScale());
        const unsigned w = b.width, h = b.height, threads = std::max(1u, op.threads);
        const size_t n = size_t(w) * h;
        const size_t stride = last.result.aov.size() / n;
        if (op.objectSpace && traceScene && !store.empty() && nv.kind != View::Directional) return objectInto(b, nv, out, stride);
        // The mesh gradient (mesh_warp.h), built from the picture when it was kept; else pixel by pixel.
        bool meshed = false;
        fromNone = false;
        if (op.warpMesh && mesh.valid()) {
            if (!mesh.warp(nv, warped.color, warped.w, warped.depth, warped.from, warped.state, &warped.doubt)) return false;
            meshed = true;
        }
        warped.meshed = meshed;
        if (!meshed) {
            std::vector<long long>& at = warped.scratchAt;
            std::vector<double>& lw = warped.scratchW;
            std::vector<float>& ld = warped.scratchD;
            at.assign(n, -1), lw.resize(n), ld.resize(n);
            // (The environment has no depth: its pixels go by the direction they were seen in, as of a point far past the scene, behind every surface.)
            double far = 1;
            for (const float d : last.depth) far = std::max(far, double(d));
            far *= 1e4;
            parallel(threads, h, [&](size_t y) {
                for (unsigned x = 0; x < w; ++x) {
                    const size_t i = y * w + x;
                    const float d = last.depth[i];
                    const bool sky = !(d > 0);
                    if (sky && !(i < last.result.counts.size() && last.result.counts[i] > 0)) continue;
                    surface::V3 p;
                    if (!last.view.pointAt(x + 0.5, y + 0.5, sky ? far : double(d), p)) continue;
                    double px, py, ww;
                    if (!nv.lift(p, px, py, ww) || !(px >= 0 && py >= 0 && px < w && py < h) || !(ww > 0)) continue;
                    at[i] = (long long)(size_t(py) * w + size_t(px)), lw[i] = sky ? 0.0 : ww, ld[i] = sky ? 0.0f : float(nv.depthOf(nv.camera(p)));
                }
            });
            warped.w.assign(n, -1.0), warped.depth.assign(n, 0.0f), warped.state.assign(n, 0), warped.from.assign(n, -1);
            for (size_t i = 0; i < n; ++i) {
                if (at[i] < 0) continue;
                const size_t t = size_t(at[i]);
                if (lw[i] <= warped.w[t]) continue;
                warped.w[t] = lw[i], warped.depth[t] = ld[i], warped.state[t] = 1, warped.from[t] = (long long)i;
            }
            // The holes: a pixel's farthest landed (or filled) neighbour, three passes; a pass reads only what the passes
            // before it set (their state), so that it writes in place.
            std::vector<uint8_t>& before = warped.scratchState;
            for (int pass = 0; pass < 3; ++pass) {
                before = warped.state;
                parallel(threads, h, [&](size_t y) {
                    for (unsigned x = 0; x < w; ++x) {
                        const size_t i = y * w + x;
                        if (before[i]) continue;
                        long long best = -1;
                        for (int dy = -1; dy <= 1; ++dy)
                            for (int dx = -1; dx <= 1; ++dx) {
                                const int xx = int(x) + dx, yy = int(y) + dy;
                                if ((!dx && !dy) || xx < 0 || yy < 0 || xx >= int(w) || yy >= int(h)) continue;
                                const size_t j = size_t(yy) * w + size_t(xx);
                                if (before[j] && (best < 0 || warped.w[j] < warped.w[size_t(best)])) best = (long long)j;
                            }
                        if (best < 0) continue;
                        const size_t j = size_t(best);
                        warped.state[i] = 2, warped.w[i] = warped.w[j], warped.depth[i] = warped.depth[j], warped.from[i] = warped.from[j];
                    }
                });
            }
            warped.color.assign(n * 3, 0.0f);
            std::vector<unsigned char> covered(n, 1);
            bool gaps = false;
            for (size_t i = 0; i < n; ++i) {
                if (warped.from[i] < 0) covered[i] = 0, gaps = true;
                else
                    for (int c = 0; c < 3; ++c) warped.color[i * 3 + c] = last.result.rgba[size_t(warped.from[i]) * 4 + c];
            }
            // What nothing came to, at the new view's edges for the most part: as what lies beside it, never black.
            if (gaps) async::Renderer::fillGaps(warped.color, covered, w, h);
        }
        // The picture: the last one's pixels where they came to, its outputs with them, its depth outputs the new view's
        // (the warped points', so that a picture made of it can be moved again). Only what a picture shows: its colour,
        // samples and outputs.
        const RealtimeOutputs o = outputsOf(b);
        // Its vectors kept from move to move (no allocation, no page faults: at 720p a picture and its outputs are 70 MB).
        out.cancelled = out.drained = out.failed = false;
        out.rgba.resize(n * 4), out.aov.resize(n * stride), out.counts.resize(n);
        parallel(threads, h, [&](size_t y) {
            for (unsigned x = 0; x < w; ++x) {
                const size_t i = y * w + x;
                const long long s = warped.from[i];
                if (s < 0) {
                    std::fill_n(&out.rgba[i * 4], 4, 0.0f);
                    if (!meshed) std::copy_n(&warped.color[i * 3], 3, &out.rgba[i * 4]);
                    if (stride) std::fill_n(&out.aov[i * stride], stride, 0.0f);
                    out.counts[i] = meshed ? 0 : 1;
                    continue;
                }
                std::copy_n(&warped.color[i * 3], 3, &out.rgba[i * 4]);
                out.rgba[i * 4 + 3] = last.result.rgba[size_t(s) * 4 + 3];
                if (stride) {
                    std::copy_n(&last.result.aov[size_t(s) * stride], stride, &out.aov[i * stride]);
                    if (warped.w[i] > 0) {
                        if (o.depthMin >= 0) out.aov[i * stride + size_t(o.depthMin)] = warped.depth[i];
                        if (o.depthMax >= 0) out.aov[i * stride + size_t(o.depthMax)] = warped.depth[i];
                    }
                }
                out.counts[i] = 1;
            }
        });
        size_t landed = 0;
        for (size_t i = 0; i < n; ++i) landed += warped.state[i] == 1;
        warped.stride = stride, warped.view = nv, warped.outputs = o;
        warped.valid = true;
        warpShare = n ? double(landed) / double(n) : 0;
        return true;
    }
    // phaseOneDump's file: "RHEAP1" w h, then the colour (3 floats a pixel), the depth (a float), the state (a byte: 1 drawn,
    // 2 filled), in the film's row order; and a line on stdout naming it with the store's size.
    size_t phaseOneDumps = 0;
    void dumpPhaseOne(unsigned w, unsigned h) {
        const size_t n = size_t(w) * h;
        home();
        if (warped.color.size() != n * 3 || warped.depth.size() != n || warped.state.size() != n) return;
        const std::string path = op.phaseOneDump + "/phase1-" + std::to_string(++phaseOneDumps) + ".bin";
        std::FILE* f = std::fopen(path.c_str(), "wb");
        if (!f) return;
        const std::uint32_t size[2] = {w, h};
        std::fwrite("RHEAP1", 1, 6, f), std::fwrite(size, 4, 2, f);
        std::fwrite(warped.color.data(), sizeof(float), n * 3, f), std::fwrite(warped.depth.data(), sizeof(float), n, f);
        std::fwrite(warped.state.data(), 1, n, f);
        std::fclose(f);
        std::printf("MoonRay XPU2: Rhea: phase one dumped %s (cube store: %zu cells, %.1f MB, last add %.1f ms; specular made again at %zu nodes; "
                    "learning traced %.1f ms in all, %zu reflections, %zu off their depth; the light alone: %d, its cells shown in %.1f ms, taken apart in %.1f ms in all; outlines %zu pixels in %.1f ms, %zu rays shaded)\n", path.c_str(),
                    store.cells(), store.bytes() / 1048576.0, store.addSeconds * 1e3, objectWarp.specularRebuilt, learnTraceSeconds * 1e3, learnReflections, learnMisses,
                    int(store.op.lightOnly), store.publishSeconds * 1e3, lightSeconds * 1e3, objectWarp.covered, objectWarp.coverSeconds * 1e3, objectWarp.coverShaded);
        std::printf("MoonRay XPU2: Rhea: threads' time: materials %.0f ms (every one's shading, reflections' too: %.0f ms), reflections %.0f ms (%lld rays), lights in broad ones %.0f ms (%lld rays); the environment blurred %zu times, in %.1f ms; broad light smoothed in %.1f ms\n",
                    double(objectWarp.matterNs.load()) * 1e-6, double(matterShadeNs().exchange(0)) * 1e-6, double(objectWarp.meetsNs.load()) * 1e-6, objectWarp.meetsRays.load(),
                    double(objectWarp.glintsNs.load()) * 1e-6, objectWarp.glintsRays.load(), objectWarp.roughSky.made, objectWarp.roughSky.seconds * 1e3, objectWarp.wideSeconds * 1e3);
        std::fflush(stdout);
    }
    // The last picture drawn so for a view of so many pixels, three colours each; false: there is none.
    bool drawnPicture(size_t pixels, std::vector<float>& rgb) {
        home();
        if (!warped.valid || !objectDrawn || warped.color.size() != pixels * 3) return false;
        rgb = warped.color;
        return true;
    }
    // How the surfaces' colours are drawn, as this is set (op).
    void warpOptions(const RealtimeOutputs& o, unsigned threads) {
        ObjectWarp::Options& wo = objectWarp.op;
        wo.rays = op.objectRays, wo.jump = op.warpJump;
        // Every processor: phase one comes before XPU2's frame (Rhea's own cap, 8, is the probes' beside XPU2's frame).
        wo.rings = op.objectRings, wo.antialias = op.objectAntialias, wo.packets = op.objectPackets, wo.firstLook = op.objectFirstLook;
        wo.lookupUp = op.objectLookupUp, wo.fillDepth = op.objectFillDepth;
        wo.adaptive = op.objectAdaptive, wo.adaptColour = op.objectAdaptColour;
        wo.specular = op.specular && o.diffuse >= 0, wo.specMax = op.specMax, wo.specShare = op.specShare, wo.specBlur = op.specBlur, wo.specTrace = op.specTrace, wo.specDecouple = op.specDecouple, wo.specStrength = op.specStrength, wo.specLights = op.specLights, wo.specLightPick = op.specLightPick;
        wo.firstLight = op.firstLight, wo.firstLightSamples = op.firstLightSamples, wo.firstLightPick = op.firstLightPick;
        wo.objectEdges = op.objectEdges, wo.creaseCos = op.creaseCos;
        wo.smooth = op.smooth, wo.smoothPasses = op.smoothPasses, wo.smoothDepth = op.smoothDepth, wo.smoothNormal = op.smoothNormal,
        wo.smoothLight = op.smoothLight;
        wo.threads = std::max(threads, std::thread::hardware_concurrency());
        wo.light = lightAlone(o), wo.lightStrength = op.lightStrength;
    }
    // This view drawn for what the card keeps of it, and nobody is shown (the session's, that a pull is held against: DESIGN.md 75): by the card, or not at all.
    // The picture there is, and all that is told of it, stays: a frame may be going on from it.
    bool viewForCard(const cpu::Plan& b) {
        View nv;
        if (!op.warp || !op.objectSpace || !traceScene || store.empty() || !nv.init(b.camera, b.width, b.height) || nv.kind == View::Directional) return false;
        if (nv.needsDepthScale()) nv.setDepthScale(last.valid ? last.view.depthScale() : 1e7);
        home();  // (the last picture, where the card alone has it: its room there is this one's)
        ObjectWarp& ow = objectWarp;
        warpOptions(outputsOf(b), std::max(1u, op.threads));
        const auto told = [&] { return std::tie(ow.laid, ow.onCard, ow.drawnOnCard, ow.unknown, ow.coarseOnly, ow.coarseUp, ow.firstLooks, ow.stages, ow.covered, ow.rays, ow.edgeRays); };
        const auto was = std::apply([](const auto&... each) { return std::make_tuple(each...); }, told());
        ow.cardAlone = true;
        Warped none;
        const bool drawn = ow.draw(nv, *traceScene, store, b.width, b.height, none.color, none.w, none.depth, none.state, none.doubt) && ow.onCard;
        ow.cardAlone = false;
        told() = was;
        return drawn;
    }
    // A move's picture from the colours on the surfaces (objectSpace, object_warp.h): the CPU scene's first hits through
    // the new camera, coloured from the store, streamed to onStage (the coarse grid's picture, then each ring's). Its
    // outputs: none but its depths (the warp's), its alpha whole where a surface is.
    bool objectInto(const cpu::Plan& b, const View& nv, async::RenderResult& out, size_t stride) {
        const unsigned w = b.width, h = b.height, threads = std::max(1u, op.threads);
        const size_t n = size_t(w) * h;
        const RealtimeOutputs o = outputsOf(b);
        warpOptions(o, threads);
        ObjectWarp::Options& wo = objectWarp.op;
        out.cancelled = out.drained = out.failed = false;
        // Its outputs are none but the depths (written below each time): zeroed only where something else wrote them since
        // the last such picture (18 MB a step at 640 x 360). And a drag's step has none of that to wait for (layAhead).
        const auto laying = std::chrono::steady_clock::now();
        out.rgba.resize(n * 4);
        const Laid mine{true, o.depthMin, o.depthMax};
        outputsDue = depthsLater && &out == &warpPicture && !(laidBefore == mine && clean(out, n, stride));
        if (!outputsDue) layOutputs(out, w, h, stride, laidBefore == mine, wo.threads);
        convertSeconds = std::chrono::duration<double>(std::chrono::steady_clock::now() - laying).count();
        stepLaps()("laid");
        // The picture from the drawing: its colour and alpha; its depth outputs once it is finished (a ring's picture is on
        // screen for a moment, as the beauty: writing them was half its cost, strided through 18 MB).
        std::atomic<size_t> landed{0};
        // (By the threads that drew it, which are still awake: parallel keeps a pool for each number of them.)
        const unsigned drew = wo.threads;
        auto fill = [&](bool outputs) {
            landed = 0;
            parallel(drew, h, [&](size_t y) {
                size_t here = 0;
                for (size_t i = y * w; i < (y + 1) * w; ++i) {
                    std::copy_n(&warped.color[i * 3], 3, &out.rgba[i * 4]);
                    const float d = warped.depth[i];
                    out.rgba[i * 4 + 3] = d > 0 ? 1.0f : 0.0f;
                    here += warped.state[i] == 1;
                    if (outputs && stride) {
                        if (o.depthMin >= 0) out.aov[i * stride + size_t(o.depthMin)] = d;
                        if (o.depthMax >= 0) out.aov[i * stride + size_t(o.depthMax)] = d;
                    }
                }
                landed.fetch_add(here, std::memory_order_relaxed);
            });
        };
        warped.stride = stride, warped.view = nv, warped.outputs = o, warped.meshed = false;
        std::function<bool()> stage;
        if (onStage) stage = [&] {
            fill(false);
            return onStage(out);
        };
        away = false;
        if (op.pictureCheck && objectWarp.cardPicture && checkCard(nv, w, h, stage)) objectWarp.onCard = false;
        else if (!objectWarp.draw(nv, *traceScene, store, w, h, warped.color, warped.w, warped.depth, warped.state, warped.doubt, stage)) return false;
        objectDrawn = true;
        // (Drawn on the card, it is there alone: brought here now, but where it goes to the screen from there and nobody has asked for more.)
        away = objectWarp.onCard;
        if (away && !(coloursLater && &out == &warpPicture && objectWarp.drawnOnCard)) home();
        if (!op.phaseOneDump.empty()) dumpPhaseOne(w, h);
        const auto converting = std::chrono::steady_clock::now();
        if (&out == &warpPicture && !outputsDue) objectLaid = mine;
        coloursDue = coloursLater && &out == &warpPicture, depthsDue = coloursDue || (depthsLater && &out == &warpPicture);
        if (away) landed = n - size_t(std::min(1.0, objectWarp.unknown) * double(n));
        else if (coloursDue)
            parallel(drew, h, [&](size_t y) { landed.fetch_add(size_t(std::count(warped.state.begin() + y * w, warped.state.begin() + (y + 1) * w, 1)), std::memory_order_relaxed); });
        else fill(!depthsDue);
        convertSeconds += std::chrono::duration<double>(std::chrono::steady_clock::now() - converting).count();
        stepLaps()("copied");
        warped.valid = true;
        warpShare = n ? double(landed.load()) / double(n) : 0;
        return true;
    }
    // A picture's outputs as an objectInto's are, and its pixels from none of another picture's. (On every thread: 12 to 16 ms on one at 1280 x 720, three times
    // that at 1920 x 1080.)
    bool clean(const async::RenderResult& out, size_t n, size_t stride) const { return out.aov.size() == n * stride && out.counts.size() == n && warped.from.size() == n && fromNone; }
    void layOutputs(async::RenderResult& out, unsigned w, unsigned h, size_t stride, bool laid, unsigned threads) {
        const size_t n = size_t(w) * h;
        const bool layAll = !laid || out.aov.size() != n * stride || out.counts.size() != n, layFrom = warped.from.size() != n || !fromNone;
        if (layAll) out.aov.resize(n * stride), out.counts.resize(n), ++laidAnew;
        if (layFrom) warped.from.resize(n);
        if (layAll || layFrom)
            parallel(threads, h, [&](size_t y) {
                if (layAll) std::fill_n(&out.aov[y * w * stride], w * stride, 0.0f), std::fill_n(&out.counts[y * w], w, 1u);
                if (layFrom) std::fill_n(&warped.from[y * w], w, -1ll);
            });
        fromNone = true;
    }
    // The first step of a drag has the outputs of XPU2's picture before it: 0.2 GB at 1920 x 1080, 18 ms to make noughts of on every thread, which nobody looks
    // at while it goes on. That is done once the step is on the screen, before the next is asked for, or as soon as somebody reads them (layDepths).
    bool outputsDue = false;
    void layAhead() {
        if (!std::exchange(outputsDue, false)) return;
        layOutputs(warpPicture, warped.view.width, warped.view.height, warped.stride, false, std::max(1u, objectWarp.op.threads));
        objectLaid = Laid{true, warped.outputs.depthMin, warped.outputs.depthMax};
    }
    // A drag's step shows the beauty alone: its picture's depth outputs, a pixel's outputs apart from the next one's (each
    // its own piece of memory: 5 ms at 1080 x 608), are written once something reads them (depthsLater: put off, layDepths).
    // And its colours, where it goes to the screen straight from the drawing (coloursLater, drawnColours): laid out by fours for
    // whoever may read them later, they were 33 MB of a step at 1920 x 1080, 3 ms.
    bool depthsLater = false, depthsDue = false, coloursLater = false, coloursDue = false;
    double convertSeconds = 0;  // the last picture laid out and copied from the drawing
    // The colours of the last picture drawn, three a pixel, while they are nowhere else (coloursLater); null: its picture has them.
    const float* drawnColours() const { return coloursDue && !away && !warped.color.empty() ? warped.color.data() : nullptr; }
    // A picture drawn on the graphics card and there alone (ObjectWarp::onCard), brought to where the processor's own are. Whoever reads the last
    // picture past a drag's steps asks for this first, on the thread that draws (XPU2's frame folds it in, the next move's warp starts from it).
    // fetch: the session's, from the card's lane: five numbers a pixel (StepCard::home); false: it has none any more.
    std::function<bool(const std::function<void(const float*, size_t)>&)> fetch;
    void home() {
        if (!std::exchange(away, false)) return;
        const View& v = warped.view;
        const size_t w = v.width, h = v.height, n = w * h;
        const double flat = v.flatBy();
        bool came = false;
        const auto take = [&](const float* five, size_t pixels) {
            if (pixels != n) return;
            warped.color.resize(n * 3), warped.w.resize(n), warped.depth.resize(n), warped.state.resize(n), warped.doubt.resize(n);
            parallel(std::max(1u, objectWarp.op.threads), h, [&](size_t y) {
                const float* from = five + y * w * 5;
                for (size_t i = y * w; i < (y + 1) * w; ++i, from += 5) {
                    for (int c = 0; c < 3; ++c) warped.color[i * 3 + c] = from[c];
                    const bool there = from[4] > 0;
                    warped.w[i] = there ? double(from[4]) : -1.0, warped.depth[i] = !there ? 0.0f : flat > 0 ? float((1.0 - from[4]) * flat) : 1.0f / from[4];
                    warped.state[i] = from[3] > 0 ? 1 : 2, warped.doubt[i] = std::clamp(1.0f - from[3], 0.0f, 1.0f);
                }
            });
            came = true;
        };
        if (fetch && fetch(take) && came) return;
        warped.valid = false, warped.color.clear(), warped.state.clear(), warped.doubt.clear(), warped.depth.clear();
    }
    bool away = false;  // it is to be brought here yet
    // The view drawn on the card and by the processor, one after the other, and how far they are apart, in words; the processor's is the one that
    // is shown then (XPU2_SESSION_RHEA_PICTURE_CHECK=1; a folder: both of each view in it, as PFM files).
    bool checkCard(const View& nv, unsigned w, unsigned h, const std::function<bool()>& stage) {
        const size_t n = size_t(w) * h;
        const int keeps = objectWarp.keepsAnswers;
        if (!objectWarp.draw(nv, *traceScene, store, w, h, warped.color, warped.w, warped.depth, warped.state, warped.doubt, stage)) return false;
        if (!objectWarp.onCard) return true;  // (the processor's alone)
        const double cardSeconds = objectWarp.seconds;
        const size_t stood = objectWarp.answersTaken;
        away = true, home();
        const std::vector<float> card = warped.color, depths = warped.depth;
        const std::vector<std::uint8_t> states = warped.state;
        const size_t cardEdges = objectWarp.covered, cardDetails = objectWarp.edgeRays;
        const double cardUnknown = objectWarp.unknown;
        objectWarp.cardPicture = nullptr, objectWarp.keepsAnswers = keeps ? 1 : 0;
        if (!objectWarp.draw(nv, *traceScene, store, w, h, warped.color, warped.w, warped.depth, warped.state, warped.doubt, stage)) return false;
        if (keeps) objectWarp.answersAreOnCard();  // (where its own lie still, for the next step)
        if (card.size() != n * 3 || warped.color.size() != n * 3) return true;
        const auto shown = [](float v) { return std::pow(std::clamp(v, 0.0f, 1.0f), 1.0f / 2.2f) * 255.0f; };
        size_t far[4] = {0, 0, 0, 0}, deep = 0, other = 0;
        double sum = 0;
        for (size_t i = 0; i < n; ++i) {
            float most = 0;
            for (int c = 0; c < 3; ++c) most = std::max(most, std::fabs(shown(card[i * 3 + c]) - shown(warped.color[i * 3 + c])));
            sum += most, far[0] += most > 1, far[1] += most > 4, far[2] += most > 16, far[3] += most > 64;
            deep += std::fabs(depths[i] - warped.depth[i]) > 1e-3f * std::max(depths[i], warped.depth[i]), other += states[i] != warped.state[i];
        }
        std::printf("MoonRay XPU2: Rhea: the card's picture against the processor's: %.3f of 255 apart on average; %zu pixels by more than 1, %zu than 4, %zu than 16, %zu than 64 of %zu; "
                    "%zu of another depth, %zu of another trust\n", sum / double(n), far[0], far[1], far[2], far[3], n, deep, other);
        std::printf("MoonRay XPU2: Rhea: details %zu and %zu, outlines %zu and %zu, unknown %.4f and %.4f; %.1f ms and %.1f; %zu points stood\n", cardDetails, objectWarp.edgeRays, cardEdges,
                    objectWarp.covered, cardUnknown, objectWarp.unknown, cardSeconds * 1e3, objectWarp.seconds * 1e3, stood);
        std::fflush(stdout);
        ++checks;
        if (op.pictureCheckFolder.empty()) return true;
        const auto write = [&](const char* what, const std::vector<float>& rgb) {
            std::FILE* f = std::fopen((op.pictureCheckFolder + "/" + what + "-" + std::to_string(checks) + ".pfm").c_str(), "wb");
            if (!f) return;
            std::fprintf(f, "PF\n%u %u\n-1.0\n", w, h), std::fwrite(rgb.data(), sizeof(float), n * 3, f), std::fclose(f);
        };
        write("card", card), write("processor", warped.color);
        return true;
    }
    size_t checks = 0;
    void layDepths() {
        const bool colours = std::exchange(coloursDue, false);
        layAhead();
        if (!std::exchange(depthsDue, false)) return;
        home();
        const RealtimeOutputs& o = warped.outputs;
        const size_t stride = warped.stride, n = warped.depth.size();
        const bool deep = stride && warpPicture.aov.size() == n * stride, coloured = colours && warpPicture.rgba.size() == n * 4 && warped.color.size() == n * 3;
        if (!deep && !coloured) return;
        const size_t rows = 64, each = (n + rows - 1) / rows;
        parallel(std::max(1u, op.threads), rows, [&](size_t r) {
            for (size_t i = r * each; i < std::min(n, (r + 1) * each); ++i) {
                if (coloured) std::copy_n(&warped.color[i * 3], 3, &warpPicture.rgba[i * 4]), warpPicture.rgba[i * 4 + 3] = warped.depth[i] > 0 ? 1.0f : 0.0f;
                if (!deep) continue;
                if (o.depthMin >= 0) warpPicture.aov[i * stride + size_t(o.depthMin)] = warped.depth[i];
                if (o.depthMax >= 0) warpPicture.aov[i * stride + size_t(o.depthMax)] = warped.depth[i];
            }
        });
    }
    // XPU2's picture of the camera's move (x, fraction: how far its frame has come) with the warp folded in: where its
    // samples' depths hold the warped point (the nearest within the reach), the warp counts as warpWeight samples (a
    // filled hole a quarter) fading as (1 - fraction)^2; where it has no samples yet, the warp alone; elsewhere XPU2's.
    // Returns the share of the pixels XPU2's samples have reached (1 where there is no warp to fold in).
    double mergeWarp(const async::RenderResult& x, double fraction, async::RenderResult& out) const {
        out = x;
        const size_t n = size_t(W) * H;
        if (!warped.valid || !last.valid || x.rgba.size() != n * 4 || warped.state.size() != n || last.result.rgba.size() != n * 4 ||
            warped.color.size() != n * 3)
            return 1.0;
        std::vector<size_t> reached(H, 0);
        const size_t stride = n ? x.aov.size() / n : 0;
        const int dmin = warped.outputs.depthMin, dmax = warped.outputs.depthMax;
        const double fade = std::pow(std::max(0.0, 1.0 - fraction), 2.0);
        // A mesh's depths are its cells' planes, not the surface's own (a wave, a dragon's scales): XPU2's samples agree
        // with it within three depth jumps (it took XPU2's lone samples for another surface: dark specks on the sea).
        const double reach = warped.meshed ? std::max(2 * op.tol + op.backTol, 3 * op.warpJump) : 2 * op.tol + op.backTol;
        const bool sameAovs = stride == warped.stride && last.result.aov.size() == n * stride;
        parallel(std::max(1u, op.threads), H, [&](size_t y) {
            for (unsigned px = 0; px < W; ++px) {
                const size_t i = y * W + px;
                const uint8_t st = warped.state[i];
                if (!st) {
                    if (i < x.counts.size() && x.counts[i] > 0) ++reached[y];
                    continue;
                }
                const size_t s = size_t(warped.from[i]);
                const float* wc = &warped.color[i * 3];
                const double c = i < x.counts.size() ? double(x.counts[i]) : 0.0;
                if (c <= 0) {
                    std::copy_n(wc, 3, &out.rgba[i * 4]);
                    out.rgba[i * 4 + 3] = last.result.rgba[s * 4 + 3];
                    // A pixel the warp shows: no gap (the session's denoiser filled "gaps" from XPU2's few samples around,
                    // the warp thrown away: the blocks in the user's video).
                    if (i < out.counts.size()) out.counts[i] = 1;
                    if (sameAovs && stride) {
                        std::copy_n(&last.result.aov[s * stride], stride, &out.aov[i * stride]);
                        if (warped.w[i] > 0) {
                            if (dmin >= 0) out.aov[i * stride + size_t(dmin)] = warped.depth[i];
                            if (dmax >= 0) out.aov[i * stride + size_t(dmax)] = warped.depth[i];
                        }
                    }
                    continue;
                }
                ++reached[y];
                if (dmin < 0 || stride == 0) continue;
                const double d = x.aov[i * stride + size_t(dmin)];
                if (!(std::isfinite(d) && d > 0)) continue;
                const double wx = warped.view.wOf(d);
                if (!(std::fabs(warped.w[i] - wx) <= reach * wx)) continue;
                const double m = op.warpWeight * (st == 1 ? 1.0 : 0.25) * fade, k = m / (m + c);
                for (int ch = 0; ch < 3; ++ch) out.rgba[i * 4 + ch] = float(x.rgba[i * 4 + ch] + k * (wc[ch] - x.rgba[i * 4 + ch]));
            }
        });
        size_t all = 0;
        for (size_t r : reached) all += r;
        return n ? double(all) / double(n) : 1.0;
    }
    bool hasWarp() const { return warped.valid; }
    // The completion fade (DESIGN.md 29): XPU2's frame after a move finishes its seed region by region, the regions where
    // the warp is likely worst first. The regions: the picture's cells (cellSize pixels a side, the work grid's), ranked by
    // the warp's doubt over them (a pixel the fill made counts 1; an edge or detail averaged away, up to 1), split into
    // count regions of as many cells each; each 8-pixel tile given its cell's region (tileBatch, the image's tile order).
    // False where there is no warp. centreOut (the default since 2026-12-06, the user: the cells came in "non-
    // discriminately"; the doubt is nearly the same everywhere once Rhea knows most of the view, and its ties fell back to
    // reading order): the cells ranked by their distance from the picture's centre instead (relative to its half width and
    // half height), the centre first, where the eye goes.
    bool warpRegions(unsigned count, unsigned cellSize, std::vector<std::uint16_t>& tileBatch, bool centreOut = true) const {
        const size_t n = size_t(W) * H;
        if (!warped.valid || !count || !cellSize || warped.state.size() != n) return false;
        const unsigned cx = (W + cellSize - 1) / cellSize, cy = (H + cellSize - 1) / cellSize;
        std::vector<std::pair<double, unsigned>> cells(size_t(cx) * cy);
        for (unsigned j = 0; j < cy; ++j)
            for (unsigned i = 0; i < cx; ++i) {
                double sum = 0;
                size_t m = 0;
                for (unsigned y = j * cellSize; y < std::min(H, (j + 1) * cellSize); ++y)
                    for (unsigned x = i * cellSize; x < std::min(W, (i + 1) * cellSize); ++x, ++m) {
                        const size_t p = size_t(y) * W + x;
                        sum += warped.state[p] != 1 ? 1.0 : (warped.doubt.size() == n ? double(warped.doubt[p]) : 0.0);
                    }
                if (centreOut) {
                    const double mx = (std::min(W, (i + 1) * cellSize) + i * cellSize) * 0.5, my = (std::min(H, (j + 1) * cellSize) + j * cellSize) * 0.5;
                    const double ux = (mx - W * 0.5) / std::max(1.0, W * 0.5), uy = (my - H * 0.5) / std::max(1.0, H * 0.5);
                    cells[size_t(j) * cx + i] = {-std::sqrt(ux * ux + uy * uy), j * cx + i};  // nearer the centre, higher
                } else {
                    cells[size_t(j) * cx + i] = {m ? sum / double(m) : 0.0, j * cx + i};
                }
            }
        std::stable_sort(cells.begin(), cells.end(), [](const auto& a, const auto& b) { return a.first > b.first; });
        std::vector<std::uint16_t> cellBatch(cells.size());
        const unsigned regionsWanted = std::min<unsigned>(count, unsigned(cells.size()));
        for (size_t r = 0; r < cells.size(); ++r) cellBatch[cells[r].second] = std::uint16_t(r * regionsWanted / cells.size());
        const unsigned tx = (W + 7) / 8, ty = (H + 7) / 8, per = cellSize / 8;
        tileBatch.assign(size_t(tx) * ty, 0);
        for (unsigned j = 0; j < ty; ++j)
            for (unsigned i = 0; i < tx; ++i) tileBatch[size_t(j) * tx + i] = cellBatch[size_t(j / per) * cx + i / per];
        return true;
    }
    // XPU2's picture (x) over the warp by each pixel's alpha (its finished region's fade, feathered: 0 the warp, 1 XPU2's
    // own): the warp's colour and outputs where alpha is 0 (no gap there), XPU2's where it is 1, the colours blended
    // between. Returns the share of pixels wholly XPU2's.
    double completeWarp(const async::RenderResult& x, const std::vector<float>& alpha, async::RenderResult& out) const {
        out = x;
        const size_t n = size_t(W) * H;
        // From what was on screen (screenAsWarp, screenWarp): its alpha and outputs, pixel for pixel; else the warp's, from
        // the last picture kept.
        const async::RenderResult& screen = warped.screen;
        const bool fromScreen = screen.rgba.size() == n * 4;
        if (!warped.valid || x.rgba.size() != n * 4 || alpha.size() != n || warped.color.size() != n * 3) return 1.0;
        if (!fromScreen && !objectDrawn && (!last.valid || last.result.rgba.size() != n * 4)) return 1.0;
        const size_t stride = n ? x.aov.size() / n : 0;
        const int dmin = warped.outputs.depthMin, dmax = warped.outputs.depthMax;
        const bool sameAovs = last.valid && stride == warped.stride && last.result.aov.size() == n * stride;
        const bool screenAovs = fromScreen && stride && screen.aov.size() == n * stride;
        if (out.counts.size() != n) out.counts.assign(n, 0);
        std::vector<size_t> whole(H, 0);
        parallel(std::max(1u, op.threads), H, [&](size_t y) {
            for (unsigned px = 0; px < W; ++px) {
                const size_t i = y * W + px;
                const bool sampled = i < x.counts.size() && x.counts[i] > 0;
                const double a = sampled ? std::clamp(double(alpha[i]), 0.0, 1.0) : 0.0;
                if (a >= 1.0) {
                    ++whole[y];
                    continue;
                }
                const long long s = warped.from[i];
                const float* wc = &warped.color[i * 3];
                for (int ch = 0; ch < 3; ++ch) out.rgba[i * 4 + ch] = float(wc[ch] + a * (double(x.rgba[i * 4 + ch]) - wc[ch]));
                if (fromScreen) {
                    if (a < 0.5) {
                        out.rgba[i * 4 + 3] = screen.rgba[i * 4 + 3];
                        if (screenAovs) std::copy_n(&screen.aov[i * stride], stride, &out.aov[i * stride]);
                    }
                } else if (a < 0.5 && s >= 0) {
                    out.rgba[i * 4 + 3] = last.result.rgba[size_t(s) * 4 + 3];
                    if (sameAovs && stride) {
                        std::copy_n(&last.result.aov[size_t(s) * stride], stride, &out.aov[i * stride]);
                        if (warped.w[i] > 0) {
                            if (dmin >= 0) out.aov[i * stride + size_t(dmin)] = warped.depth[i];
                            if (dmax >= 0) out.aov[i * stride + size_t(dmax)] = warped.depth[i];
                        }
                    }
                } else if (a < 0.5 && objectDrawn && stride && warped.depth[i] > 0) {
                    // (Drawn from the surfaces themselves: how far they are, without which the next move took the pixel for the sky's.)
                    out.rgba[i * 4 + 3] = 1.0f;
                    if (dmin >= 0) out.aov[i * stride + size_t(dmin)] = warped.depth[i];
                    if (dmax >= 0) out.aov[i * stride + size_t(dmax)] = warped.depth[i];
                }
                out.counts[i] = std::max<std::uint32_t>(out.counts[i], 1u);
            }
        });
        size_t all = 0;
        for (size_t r : whole) all += r;
        return n ? double(all) / double(n) : 1.0;
    }
    // A frame of parts of the picture (the session's region; DESIGN.md 72): XPU2's samples x over what was on screen as it began (the warp). A pixel
    // goes over to them as new ones come, those past what it had as the frame went on from a film (from; empty: all of them are new). What was
    // there counts as prior of them, or as many as it has of XPU2's own where it is a finished picture of its. whole, 0 to 1: how far what is
    // Rhea's lets go, at the frame's end; all: that of the pixels too that took no new samples, where x has any of them (a film gone on with to its
    // end, which is what the picture is then). Returns the share of the pixels that are wholly x's.
    double partsOver(const async::RenderResult& x, const std::vector<std::uint32_t>& from, double prior, double whole, async::RenderResult& out, bool all = false) {
        const size_t n = size_t(W) * H;
        if (!warped.valid || x.rgba.size() != n * 4 || x.counts.size() != n) return out = x, 1.0;
        const async::RenderResult& screen = warped.screen;
        const bool counted = from.size() != n && screen.rgba.size() == n * 4 && screen.counts.size() == n;
        constexpr unsigned Own = 5;  // (a picture of Rhea's says one)
        const auto had = [&](size_t i) { return counted && screen.counts[i] >= Own ? screen.counts[i] : 0u; };
        const auto fresh = [&](size_t i) { return x.counts[i] - std::min(x.counts[i], from.size() == n ? from[i] : 0u); };
        partsAlpha.resize(n);
        parallel(std::max(1u, op.threads), H, [&](size_t y) {
            for (size_t i = y * W; i < (y + 1) * W; ++i) {
                const double more = fresh(i), own = had(i), a = more > 0 ? more / (more + std::max(prior, own)) : 0.0;
                partsAlpha[i] = float((more > 0 || all) && !own ? a + whole * (1 - a) : a);
            }
        });
        const double share = completeWarp(x, partsAlpha, out);
        if (counted)
            parallel(std::max(1u, op.threads), H, [&](size_t y) {
                for (size_t i = y * W; i < (y + 1) * W; ++i) out.counts[i] = std::max(1u, had(i) + fresh(i));
            });
        return share;
    }
    std::vector<float> partsAlpha;
    // The head start (the user, 2026-11-22: "yes, build the head start"): XPU2's picture x with phase one's colour R
    // counted as samples of its own. Each sampled pixel (m R + n X) / (m + n): X XPU2's colour, n its samples there, m
    // op.headStart times phase one's confidence there (1 - doubt; none where nothing landed). No head start where XPU2 and
    // phase one part by more than XPU2's noise allows (op.headStartPart / sqrt(n), relative, over 3 x 3 pixels): a
    // reflection or highlight the store holds as seen from elsewhere. As n grows phase one's share falls; the frame's last
    // picture is XPU2's own (the session's). False: no warp to start from (out untouched).
    // XPU2's light as it comes, over phase one (DESIGN.md 41; the user, 2026-11-27: "Rhea takes too long to show all of
    // its light samples, the older progressive/incremental way was better"): each pixel XPU2's samples so far with phase
    // one counted as prior samples of its own, prior x its confidence (1 - doubt), let go fast where the two part by more
    // than XPU2's noise allows (its 3 x 3 luminance against phase one's, relative, over progressivePart / sqrt(samples):
    // exp(-(part / allowed)^2)); a pixel XPU2 has not reached yet phase one's. No region waits for its seed. The frame's
    // end is XPU2's own picture (the session's). shown: the share of pixels where XPU2's samples weigh at least as much
    // as phase one's (lastShown). False: no warp (out untouched).
    double lastShown = 0;
    bool progressive(const async::RenderResult& x, async::RenderResult& out, double prior) {
        const size_t n = size_t(W) * H;
        if (!warped.valid || x.rgba.size() != n * 4 || warped.color.size() != n * 3) return false;
        const unsigned threads = std::max(1u, op.threads);
        const bool doubts = warped.doubt.size() == n;
        // Where there is no state (what was on screen taken as the warp across a scene made again: the release on the
        // dragon's sea, tessellated for the camera), every pixel the warp's.
        const bool states = warped.state.size() == n;
        auto stateOf = [&](size_t i) -> std::uint8_t { return states ? warped.state[i] : std::uint8_t(1); };
        auto lum = [](const float* c) { return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
        std::vector<float> lx(n), lr(n), sampled(n), sx(n), sr(n), ss(n);
        parallel(threads, H, [&](size_t y) {
            for (size_t i = y * W; i < (y + 1) * W; ++i) {
                const bool s = i < x.counts.size() && x.counts[i] > 0;
                lx[i] = s ? float(lum(&x.rgba[i * 4])) : 0.0f, lr[i] = float(lum(&warped.color[i * 3])), sampled[i] = s ? 1.0f : 0.0f;
            }
        });
        auto box = [&](const std::vector<float>& from, std::vector<float>& to) {
            std::vector<float> across(n);
            parallel(threads, H, [&](size_t y) {
                for (unsigned px = 0; px < W; ++px) {
                    const size_t i = y * W + px;
                    across[i] = from[i] + (px > 0 ? from[i - 1] : 0.0f) + (px + 1 < W ? from[i + 1] : 0.0f);
                }
            });
            parallel(threads, H, [&](size_t y) {
                for (unsigned px = 0; px < W; ++px) {
                    const size_t i = y * W + px;
                    to[i] = across[i] + (y > 0 ? across[i - W] : 0.0f) + (y + 1 < H ? across[i + W] : 0.0f);
                }
            });
        };
        box(lx, sx), box(lr, sr), box(sampled, ss);
        // The share of each pixel's neighbourhood XPU2 has sampled (op.progressiveCover; a summed-area table).
        std::vector<float> cover;
        const int reach = op.progressiveCover > 0 ? std::max(1, int(std::lround(op.progressiveCover * double(W) / 1280.0))) : 0;
        if (reach > 0) {
            std::vector<double> sum(size_t(W + 1) * (H + 1), 0.0);
            for (unsigned y = 0; y < H; ++y) {
                double row = 0;
                for (unsigned px = 0; px < W; ++px) {
                    row += sampled[size_t(y) * W + px];
                    sum[size_t(y + 1) * (W + 1) + px + 1] = sum[size_t(y) * (W + 1) + px + 1] + row;
                }
            }
            cover.resize(n);
            parallel(threads, H, [&](size_t y) {
                const int y0 = std::max(0, int(y) - reach), y1 = std::min(int(H), int(y) + reach + 1);
                for (unsigned px = 0; px < W; ++px) {
                    const int x0 = std::max(0, int(px) - reach), x1 = std::min(int(W), int(px) + reach + 1);
                    const double s = sum[size_t(y1) * (W + 1) + x1] - sum[size_t(y0) * (W + 1) + x1] - sum[size_t(y1) * (W + 1) + x0] +
                                     sum[size_t(y0) * (W + 1) + x0];
                    cover[y * W + px] = float(s / double((y1 - y0) * (x1 - x0)));
                }
            });
        }
        // XPU2's colour summed over each pixel's sampled 3 x 3, each channel.
        std::vector<float> cs(n * 3), chan(n), cbox(n);
        for (int ch = 0; ch < 3; ++ch) {
            parallel(threads, H, [&](size_t y) {
                for (size_t i = y * W; i < (y + 1) * W; ++i) chan[i] = sampled[i] > 0 ? x.rgba[i * 4 + ch] : 0.0f;
            });
            box(chan, cbox);
            for (size_t i = 0; i < n; ++i) cs[i * 3 + ch] = cbox[i];
        }
        out = x;
        std::vector<size_t> xpu2(H, 0);
        parallel(threads, H, [&](size_t y) {
            for (size_t i = y * W; i < (y + 1) * W; ++i) {
                const std::uint32_t c = i < x.counts.size() ? x.counts[i] : 0u;
                if (!stateOf(i)) {
                    if (c) ++xpu2[y];
                    continue;
                }
                if (!c) {  // not reached yet: phase one's (no gap for the denoiser)
                    std::copy_n(&warped.color[i * 3], 3, &out.rgba[i * 4]);
                    out.rgba[i * 4 + 3] = warped.screen.rgba.size() == n * 4 ? warped.screen.rgba[i * 4 + 3]
                                          : i < warped.depth.size() && warped.depth[i] > 0 ? 1.0f : 0.0f;
                    if (i < out.counts.size()) out.counts[i] = 1;
                    continue;
                }
                const double confidence = doubts ? std::clamp(1.0 - double(warped.doubt[i]), 0.0, 1.0) : (stateOf(i) == 1 ? 1.0 : 0.5);
                const double meanX = ss[i] > 0 ? sx[i] / ss[i] : lx[i], meanR = sr[i] / 9.0;
                const double part = std::fabs(meanX - meanR) / std::max(0.02, 0.5 * (meanX + meanR));
                const double allowed = op.progressivePart / std::sqrt(double(c) * std::max(1.0, double(ss[i])));
                // Let go faster where the two part, but never all at once: a sample or two that disagree were the
                // first pictures' speckles (progressiveKeep of the prior stays).
                double m = prior * std::max(0.25, confidence) *
                           std::max(op.progressiveKeep, std::exp(-(part / allowed) * (part / allowed)));
                if (!cover.empty()) {
                    const double open = 1.0 - double(cover[i]);
                    m *= 1.0 + op.progressiveCoverHold * open * open;
                }
                if (m <= double(c)) ++xpu2[y];
                // A pixel of few samples shows its sampled neighbours' mean as much as its own (progressiveSpread samples'
                // worth): the first samples' noise spread, not shown as specks; whole once its count is well past it.
                const double own = prior > 0 ? double(c) / (double(c) + op.progressiveSpread) : 1.0;  // prior 0: XPU2's own
                double xs[3];
                for (int ch = 0; ch < 3; ++ch) {
                    const double local = cs[i * 3 + ch] > 0 || ss[i] > 0 ? cs[i * 3 + ch] / std::max(1.0f, ss[i]) : x.rgba[i * 4 + ch];
                    xs[ch] = local + own * (double(x.rgba[i * 4 + ch]) - local);
                }
                const double k = m / (m + double(c));
                for (int ch = 0; ch < 3; ++ch) out.rgba[i * 4 + ch] = float(xs[ch] + k * (double(warped.color[i * 3 + ch]) - xs[ch]));
            }
        });
        size_t all = 0;
        for (size_t r : xpu2) all += r;
        lastShown = n ? double(all) / double(n) : 0.0;
        return true;
    }
    bool headStart(const async::RenderResult& x, async::RenderResult& out) const {
        const size_t n = size_t(W) * H;
        if (!(op.headStart > 0) || !warped.valid || x.rgba.size() != n * 4 || warped.color.size() != n * 3 || warped.state.size() != n)
            return false;
        const unsigned threads = std::max(1u, op.threads);
        const bool doubts = warped.doubt.size() == n;
        auto lum = [](const float* c) { return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
        // The two pictures' luminance summed over each pixel's 3 x 3 (XPU2's over its sampled pixels alone).
        std::vector<float> lx(n), lr(n), sampled(n), sx(n), sr(n), ss(n);
        parallel(threads, H, [&](size_t y) {
            for (size_t i = y * W; i < (y + 1) * W; ++i) {
                const bool s = i < x.counts.size() && x.counts[i] > 0;
                lx[i] = s ? float(lum(&x.rgba[i * 4])) : 0.0f, lr[i] = float(lum(&warped.color[i * 3])), sampled[i] = s ? 1.0f : 0.0f;
            }
        });
        auto box = [&](const std::vector<float>& from, std::vector<float>& to) {
            std::vector<float> across(n);
            parallel(threads, H, [&](size_t y) {
                for (unsigned px = 0; px < W; ++px) {
                    const size_t i = y * W + px;
                    across[i] = from[i] + (px > 0 ? from[i - 1] : 0.0f) + (px + 1 < W ? from[i + 1] : 0.0f);
                }
            });
            parallel(threads, H, [&](size_t y) {
                for (unsigned px = 0; px < W; ++px) {
                    const size_t i = y * W + px;
                    to[i] = across[i] + (y > 0 ? across[i - W] : 0.0f) + (y + 1 < H ? across[i + W] : 0.0f);
                }
            });
        };
        box(lx, sx), box(lr, sr), box(sampled, ss);
        out = x;
        parallel(threads, H, [&](size_t y) {
            for (size_t i = y * W; i < (y + 1) * W; ++i) {
                const std::uint32_t c = i < x.counts.size() ? x.counts[i] : 0u;
                if (!c || !warped.state[i]) continue;
                const double confidence = doubts ? std::clamp(1.0 - double(warped.doubt[i]), 0.0, 1.0) : (warped.state[i] == 1 ? 1.0 : 0.5);
                double m = op.headStart * confidence;
                if (!(m > 0)) continue;
                // Over the 3 x 3: XPU2's mean over its sampled pixels against phase one's mean over the same nine.
                const double meanX = ss[i] > 0 ? sx[i] / ss[i] : lx[i], meanR = sr[i] / 9.0;
                const double part = std::fabs(meanX - meanR) / std::max(0.02, 0.5 * (meanX + meanR));
                if (part > op.headStartPart / std::sqrt(double(c) * std::max(1.0, double(ss[i])))) continue;
                const double k = m / (m + double(c));
                for (int ch = 0; ch < 3; ++ch) out.rgba[i * 4 + ch] = float(x.rgba[i * 4 + ch] + k * (double(warped.color[i * 3 + ch]) - x.rgba[i * 4 + ch]));
            }
        });
        return true;
    }
    // Phase two in passes begun from what is on screen (phase_two.h, DESIGN.md 53): this warp's colours, and as confidence
    // what the head start above takes. after: the samples a pixel once each pass is in; average: the frame's. False: no warp.
    bool beginPhaseTwo(PhaseTwo& two, const std::vector<std::uint16_t>& tileBatch, unsigned regions, const std::vector<unsigned>& after, double average) const {
        const size_t n = size_t(W) * H;
        two.stop();
        if (!warped.valid || warped.color.size() != n * 3 || warped.state.size() != n) return false;
        const unsigned threads = std::max(1u, op.threads);
        const bool doubts = warped.doubt.size() == n;
        std::vector<float> sure(n);
        parallel(threads, H, [&](size_t y) {
            for (size_t i = y * W; i < (y + 1) * W; ++i)
                sure[i] = !warped.state[i] ? 0.0f : doubts ? float(std::clamp(1.0 - double(warped.doubt[i]), 0.0, 1.0)) : warped.state[i] == 1 ? 1.0f : 0.5f;
        });
        two.op.headStart = op.headStart, two.op.part = op.headStartPart;
        two.op.over = [threads](size_t count, const std::function<void(size_t)>& f) { parallel(threads, count, f); };
        two.begin(W, H, tileBatch, regions, after, average, warped.color.data(), std::move(sure));
        return two.active();
    }
    // XPU2's own samples into the store as they come (the user, 2026-11-22: "it learns but it does it slowly after a few
    // drag refreshes"; "the learning should also be in realtime during drag"): each pixel's samples new since this frame
    // was last learned from, whatever share of the picture they cover. The store had learned only from the picture on
    // screen at the next move, and not at all where XPU2 covered less than 95% of it (keepShown), as a drag's frames
    // never do; phase one's own colours went in with it (now never: an unsampled pixel adds nothing). learnBegin at each
    // frame's start. Returns the pixels learned from.
    void learnBegin() { learned.clear(), lightMatter.clear(); }
    // What was learned of a frame: how many samples of each pixel, and their mean light then. Handed over, its film is learned from later.
    struct Learned {
        std::vector<std::uint32_t> samples;
        std::vector<float> light;
    };
    Learned learnedOf() { return {std::exchange(learned, {}), std::exchange(lightHad, {})}; }
    // An older frame's film learned from while another is under way, whose own learning goes on where it was. had: the older one's learnedOf,
    // brought up to date.
    size_t learnBeside(const cpu::Plan& b, const async::RenderResult& film, Learned& had, const async::CpuScene* scene, const std::function<bool()>& stop) {
        std::vector<LightMatter> matter;
        const auto trade = [&] { learned.swap(had.samples), lightHad.swap(had.light), lightMatter.swap(matter); };
        trade();
        const size_t fresh = learn(b, film, scene, 0, 0, stop);
        trade();
        return fresh;
    }
    // How little the store knows of the view it drew last, from 0 (as much as full samples tell) to 1.
    double doubted() {
        home();
        const size_t n = warped.doubt.size();
        if (!n || warped.state.size() != n) return 1.0;
        const size_t rows = 64, each = (n + rows - 1) / rows;
        std::vector<double> sums(rows, 0.0);
        parallel(std::max(1u, op.threads), rows, [&](size_t r) {
            for (size_t i = r * each; i < std::min(n, (r + 1) * each); ++i) sums[r] += warped.state[i] == 1 ? double(warped.doubt[i]) : warped.depth[i] > 0 ? 1.0 : 0.0;
        });
        return std::accumulate(sums.begin(), sums.end(), 0.0) / double(n);
    }
    // Whether the store keeps the light alone (op.light), which the plan's outputs must allow.
    bool lightAlone(const RealtimeOutputs& o) const { return op.light && o.diffuse >= 0; }
    // The store's options as learning sets them (the radiance cache reads a kept store only where they agree).
    void storeOptions() {
        store.op.scale = op.storeScale, store.op.jump = op.warpJump, store.op.threads = std::max(1u, op.threads);
        store.op.grazing = op.storeGrazing, store.op.albedo = op.storeAlbedo;
        store.op.byObject = op.storeObjects;
        store.op.lightOnly = op.light, store.op.lightNoise = op.lightNoise;  // (op.light without its output: learn undoes it)
        store.op.sparse = op.storeSparse, store.op.sparseTolerance = op.storeSparseTolerance, store.op.sparseMinWeight = op.storeSparseMinWeight;
        store.op.smoothSamples = op.storeSmoothSamples, store.op.learnPartial = op.storeLearnPartial;
    }
    // scene: the CPU lane's scene, for each learned pixel's own first hit (its object, the light reflected toward it:
    // op.storeObjects, op.specular); none: neither.
    // despeckle (a frame of a sample or two a pixel, rheaLearnAhead's): each pixel's colour held to despeckle times the
    // brightest of its eight neighbours' median luminance (one sample's fireflies on a glossy car were thousands of times
    // the surface's light, and a cell kept them).
    // coarser: into cells so many sizes coarser than the pixels' (ObjectStore::Outputs::coarser).
    // stop: whether the kit's next command waits, asked as it goes: the pixels not in the cells yet go in at a later learn (or
    // store.finish), and where the film stays to be learned from again (kept), it leaves off before it has begun with them.
    size_t learn(const cpu::Plan& b, const async::RenderResult& film, const async::CpuScene* scene = nullptr, double despeckle = 0,
                 int coarser = 0, const std::function<bool()>& stop = {}, bool kept = true) {
        const size_t n = size_t(b.width) * b.height;
        if (!op.objectSpace || !op.warp || film.rgba.size() != n * 4 || film.counts.size() != n) return 0;
        const RealtimeOutputs o = outputsOf(b);
        const size_t stride = n ? film.aov.size() / n : 0;
        if (o.depthMin < 0 || !stride || film.aov.size() != n * stride) return 0;
        View v;
        if (!v.init(b.camera, b.width, b.height) || v.needsDepthScale()) return 0;
        if (learned.size() != n) learned.assign(n, 0u);
        const auto began = std::chrono::steady_clock::now();
        learnCounts.resize(n), learnDepth.resize(n), learnFar.resize(n);
        std::atomic<size_t> fresh{0}, samples{0};
        parallel(std::max(1u, op.threads), b.height, [&](size_t y) {
            size_t here = 0, many = 0;
            for (size_t i = y * b.width; i < (y + 1) * b.width; ++i) {
                const std::uint32_t c = film.counts[i];
                learnCounts[i] = c > learned[i] ? c - learned[i] : 0u;
                if (learnCounts[i]) ++here, many += learnCounts[i], learned[i] = c;
                const float d = film.aov[i * stride + size_t(o.depthMin)];
                learnDepth[i] = std::isfinite(d) && d > 0 ? d : 0.0f;
                const float f = o.depthMax >= 0 ? film.aov[i * stride + size_t(o.depthMax)] : 0.0f;
                learnFar[i] = std::isfinite(f) && f > 0 ? f : 0.0f;
            }
            fresh.fetch_add(here, std::memory_order_relaxed), samples.fetch_add(many, std::memory_order_relaxed);
        });
        if (!fresh.load() || !op.learning) return 0;
        storeOptions();
        const bool lightOnly = lightAlone(o) && scene && scene->plan;
        if (lightOnly != store.op.lightOnly) store.clear();
        store.op.lightOnly = lightOnly, store.op.lightNoise = op.lightNoise;
        ObjectStore::Outputs outs;
        outs.aov = &film.aov, outs.stride = stride, outs.albedo = o.albedo, outs.emission = o.emission, outs.diffuse = o.diffuse;
        outs.coarser = coarser;
        outs.stop = stop ? &stop : nullptr;
        // Left off (stop): these samples as new as they were.
        std::atomic<bool> leave{false};
        auto left = [&](size_t y) {
            if (stop && kept && y % 8 == 0 && !leave.load(std::memory_order_relaxed) && stop()) leave = true;
            return leave.load(std::memory_order_relaxed);
        };
        auto unlearn = [&] {
            for (size_t i = 0; i < n; ++i) learned[i] -= learnCounts[i];
            learnSeconds += std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
            return size_t(0);
        };
        // Each learned pixel's own first hit (the chief ray's): its object, and the light reflected toward it now.
        const bool wantSpecular = !lightOnly && (op.specular || op.learnSpecular) && o.diffuse >= 0 && o.albedo >= 0;
        if (lightOnly) {
            lightMatterOf(b, *scene, v, left);
            outs.extra = &learnExtra;
        } else if (scene && scene->plan && (wantSpecular || op.storeObjects)) {
            const auto traced = std::chrono::steady_clock::now();
            learnExtra.assign(n, ObjectStore::PixelExtra{});
            const double angle = ObjectStore::pixelAngle(v);
            std::atomic<size_t> reflections{0}, missed{0};
            parallel(std::max(1u, op.threads), b.height, [&](size_t y) {
                if (left(y)) return;
                async::CpuBackend backend{*scene};
                size_t here = 0, misses = 0;
                for (unsigned x = 0; x < b.width; ++x) {
                    const size_t i = y * b.width + x;
                    if (!learnCounts[i] || !(learnDepth[i] > 0)) continue;
                    surface::Ray ray;
                    if (!v.ray(x + 0.5, y + 0.5, ray)) continue;
                    ray.mask = 1u;
                    const resume::Hit hit = backend.trace(ray);
                    if (hit.geom == ~0u) continue;
                    const double d = v.depthOf(v.camera(hit.point));
                    ObjectStore::PixelExtra& e = learnExtra[i];
                    e.obj = hit.geom + 1;
                    // The chief ray's hit not at the samples' depth (they are the pixel's spread, a lens's): its object
                    // all the same (else its colour went to cells no lookup asks for), but not its reflection.
                    if (!(std::fabs(d - learnDepth[i]) <= op.warpJump * learnDepth[i])) {
                        ++misses;
                        continue;
                    }
                    if (!wantSpecular) continue;
                    const float* c = &film.rgba[i * 4];
                    const float* av = &film.aov[i * stride];
                    double spec = 0, all = 0;
                    for (int k = 0; k < 3; ++k) {
                        spec += std::max(0.0f, c[k] - av[o.diffuse + k] - (o.emission >= 0 ? av[o.emission + k] : 0.0f));
                        all += std::max(0.0f, c[k]);
                    }
                    if (!(spec > 0.02 * all + 1e-4)) continue;
                    e.reflectedKnown = store.reflectedAt(backend, *scene->plan, ray, hit, ObjectStore::footprint(v, angle, d), op.specBlur, op.specTrace, e.reflected);
                    here += e.reflectedKnown;
                }
                reflections.fetch_add(here, std::memory_order_relaxed), missed.fetch_add(misses, std::memory_order_relaxed);
            });
            outs.extra = &learnExtra;
            learnTraceSeconds += std::chrono::duration<double>(std::chrono::steady_clock::now() - traced).count();
            learnReflections += reflections.load(), learnMisses += missed.load();
        }
        if (left(0)) return unlearn();
        const std::vector<float>* colours = &film.rgba;
        if (lightOnly) {
            lightOf(b, film, o, stride, v);
            outs.pixels = &learnLight;
        } else if (despeckle > 0) {
            learnRgba = film.rgba;
            const unsigned w = b.width, h = b.height;
            auto lum = [&](size_t i) {
                const float* c = &film.rgba[i * 4];
                return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
            };
            // And never past twice the picture's 99th percentile of luminance: a sample's fireflies come in clusters
            // (34 where the reference's brightest was 4.8, behind the car), which their neighbours' median lets through.
            double ceiling = 1e30;
            {
                std::vector<double> all;
                all.reserve(size_t(w) * h);
                for (size_t i = 0; i < size_t(w) * h; ++i)
                    if (film.counts[i] && std::isfinite(lum(i))) all.push_back(lum(i));
                if (!all.empty()) {
                    const size_t at = std::min(all.size() - 1, size_t(0.99 * double(all.size())));
                    std::nth_element(all.begin(), all.begin() + std::ptrdiff_t(at), all.end());
                    ceiling = 2.0 * std::max(all[at], 0.01);
                }
            }
            parallel(std::max(1u, op.threads), h, [&](size_t y) {
                for (unsigned x = 0; x < w; ++x) {
                    const size_t i = y * w + x;
                    double around[8];
                    int k = 0;
                    for (int dy = -1; dy <= 1; ++dy)
                        for (int dx = -1; dx <= 1; ++dx) {
                            const int xx = int(x) + dx, yy = int(y) + dy;
                            if ((dx || dy) && xx >= 0 && yy >= 0 && xx < int(w) && yy < int(h)) around[k++] = lum(size_t(yy) * w + size_t(xx));
                        }
                    if (!k) continue;
                    std::nth_element(around, around + k / 2, around + k);
                    const double most = std::min(ceiling, despeckle * std::max(around[k / 2], 0.01)), l = lum(i);
                    if (l > most && l > 0)
                        for (int c = 0; c < 3; ++c) learnRgba[i * 4 + c] = float(film.rgba[i * 4 + c] * most / l);
                }
            });
            colours = &learnRgba;
        }
        if (op.sampleFilter && !lightOnly) {
            filterSamples(b, film, *colours, outs.extra);
            colours = &filterRgba, outs.scale = &filterScale;
        }
        store.add(v, b.width, b.height, *colours, learnCounts, learnDepth, learnFar, &outs);
        taught += double(samples.load()) / double(n);
        learnSeconds += std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
        ++learnings;
        return fresh.load();
    }
    // What each pixel's samples, those new since it was last learned from, say of the light its surface gets (op.light,
    // DESIGN.md 50): its diffuse light over its diffuse colour (lightMatterOf's), so that a texture's colour goes out of it.
    // Light from under a surface with no diffuse colour (skin, Matter::under): its colour as it is, in cells of its own. Any
    // other without one (metal, glass, a mirror) teaches nothing: what diffuse light its pixel has is of what lies beside it.
    // (Taken for its own, the red and white rim of a badge on the user's Cobra was all its blue paint, a metal's, had to go
    // by: the car turned purple, 2026-12-24.)
    // Its noise from how its light differs from the mean of the two pixels beside it on its surface, across and down, the
    // median over tiles of LightTile pixels a side as a sample's variance over the light squared (an edge or a texture is
    // the lesser part of a tile, and a median does not see it); and a pixel far brighter than its neighbours' second
    // brightest by that noise (a firefly) held to it.
    static constexpr unsigned LightTile = 16;
    std::vector<ObjectStore::PixelLight> learnLight;
    // Each pixel's own first hit and what it is made of (the chief ray's: matterOf, as a view asks it), once a frame, the
    // camera standing still while it is learned from: its object, and its diffuse colour as much as it is there (presence).
    // known 2: a surface at its samples' depth; 1: none there, or another surface than most of its samples met (an edge).
    struct LightMatter {
        float diffuse[3] = {0, 0, 0};
        std::uint32_t obj = 0;
        std::uint8_t known = 0;
        bool hair = false;   // its light is all of its colour, not the diffuse part (Matter::hair)
        bool under = false;  // light comes from under it (Matter::under)
        float most() const { return std::max({diffuse[0], diffuse[1], diffuse[2]}); }
        bool none() const { return !(most() > float(MatterDiffuse)); }
    };
    std::vector<LightMatter> lightMatter;
    // How much a pixel's light counts for the colours beside it on its surface. A pixel with an edge of a texture in it has some
    // of the other side's light, but its middle's colour alone to divide it by: on the dark side forty times too much, and
    // all along the edge no neighbour to be held to. So one far darker than one beside it counts for next to nothing.
    float lightClean(unsigned w, unsigned h, unsigned x, unsigned y) const {
        if (!(op.lightBeside > 0)) return 1.0f;
        const size_t i = size_t(y) * w + x;
        const LightMatter& own = lightMatter[i];
        float most = 0;
        for (unsigned yy = y ? y - 1 : 0; yy <= std::min(y + 1, h - 1); ++yy)
            for (unsigned xx = x ? x - 1 : 0; xx <= std::min(x + 1, w - 1); ++xx) {
                const size_t j = size_t(yy) * w + xx;
                const LightMatter& m = lightMatter[j];
                // (Past a jump in depth the film tells the two apart: no pixel of both is learned from.)
                if (!m.known || (m.hair && !own.hair) || std::fabs(learnDepth[j] - learnDepth[i]) > op.warpJump * learnDepth[i]) continue;
                most = std::max(most, m.under && m.none() ? 0.5f : m.most());
            }
        const float times = most / own.most();
        return times > 1.0f ? 1.0f / (1.0f + float(op.lightBeside) * (times * times - 1.0f)) : 1.0f;
    }
    // left: asked row by row whether to leave off (the next command there); a row not come to is asked for with the next picture.
    template <class Left> void lightMatterOf(const cpu::Plan& b, const async::CpuScene& scene, const View& v, const Left& left) {
        const auto began = std::chrono::steady_clock::now();
        const size_t n = size_t(b.width) * b.height;
        if (lightMatter.size() != n) lightMatter.assign(n, LightMatter{});
        learnExtra.assign(n, ObjectStore::PixelExtra{});
        parallel(std::max(1u, op.threads), b.height, [&](size_t y) {
            if (left(y)) return;
            async::CpuBackend backend{scene};
            for (unsigned x = 0; x < b.width; ++x) {
                const size_t i = y * b.width + x;
                if (!learnCounts[i] || !(learnDepth[i] > 0)) continue;
                LightMatter& m = lightMatter[i];
                if (!m.known) {
                    m.known = 1;
                    surface::Ray ray;
                    if (!v.ray(x + 0.5, y + 0.5, ray)) continue;
                    ray.mask = 1u;
                    const resume::Hit hit = backend.trace(ray);
                    if (hit.geom == ~0u) continue;
                    m.obj = hit.geom + 1;
                    const double d = v.depthOf(v.camera(hit.point));
                    Matter made;  // (at an edge too: those beside it go by its colour)
                    matterOf(backend, ray, hit, made);
                    for (int c = 0; c < 3; ++c) m.diffuse[c] = float(made.diffuse[c] * made.presence);
                    m.hair = made.hair, m.under = made.under;
                    if (std::fabs(d - learnDepth[i]) <= op.warpJump * learnDepth[i]) m.known = 2;
                }
                learnExtra[i].obj = m.obj;
            }
        });
        learnTraceSeconds += std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
    }
    std::vector<float> lightHad;                 // each pixel's diffuse light, its samples' mean, when it was last learned from
    std::vector<float> lightTiles;               // a tile's noise
    double lightSeconds = 0;
    void lightOf(const cpu::Plan& b, const async::RenderResult& film, const RealtimeOutputs& o, size_t stride, const View& v) {
        const auto began = std::chrono::steady_clock::now();
        const unsigned w = b.width, h = b.height, threads = std::max(1u, op.threads);
        const size_t n = size_t(w) * h;
        learnLight.assign(n, ObjectStore::PixelLight{});
        if (lightHad.size() != n * 3) lightHad.assign(n * 3, 0.0f);
        const bool objects = learnExtra.size() == n;
        auto lum = [](const float* c) { return 0.2126f * c[0] + 0.7152f * c[1] + 0.0722f * c[2]; };
        parallel(threads, h, [&](size_t y) {
            for (size_t i = y * w; i < (y + 1) * w; ++i) {
                const double now = film.counts[i], fresh = learnCounts[i];
                if (!(fresh > 0)) continue;
                const float* av = &film.aov[i * stride];
                float light[3], much[3] = {1, 1, 1};
                // (Through a lens: the light there is before it.)
                const bool dark = v.dims(double(i - y * w) + 0.5, double(y) + 0.5, much, true) && !(std::min({much[0], much[1], much[2]}) > ObjectStore::LensLeast);
                for (int c = 0; c < 3; ++c) {
                    const float mean = dark ? 0.0f : (!lightMatter[i].hair ? av[o.diffuse + c] : film.rgba[i * 4 + c] - (o.emission >= 0 ? av[o.emission + c] : 0.0f)) / much[c];
                    const double all = std::isfinite(mean) ? std::max(0.0f, mean) : 0.0;
                    light[c] = float(std::max(0.0, (all * now - double(lightHad[i * 3 + c]) * (now - fresh)) / fresh));
                    lightHad[i * 3 + c] = float(all);
                }
                if (dark || !(learnDepth[i] > 0) || lightMatter[i].known != 2) continue;
                ObjectStore::PixelLight& q = learnLight[i];
                const float weight = float(std::min(fresh, 64.0) / 64.0);
                if (!lightMatter[i].none()) {
                    const float* albedo = lightMatter[i].diffuse;
                    const float most = lightMatter[i].most();
                    // A channel it all but lacks takes the others' light (their brightest's).
                    float have = 0;
                    for (int c = 0; c < 3; ++c)
                        if (albedo[c] > 0.02f * most) q.light[c] = light[c] / albedo[c], have = std::max(have, q.light[c]);
                    for (int c = 0; c < 3; ++c)
                        if (!(albedo[c] > 0.02f * most)) q.light[c] = have;
                    q.weight = weight * std::clamp(most / 0.05f, 0.0f, 1.0f) * lightClean(w, h, unsigned(i - y * w), unsigned(y));
                } else if (lightMatter[i].under && lum(&lightHad[i * 3]) > 0.002f) {
                    for (int c = 0; c < 3; ++c) q.light[c] = light[c];
                    q.weight = weight, q.seen = ObjectStore::SeenAs;
                }
            }
        });
        auto beside = [&](size_t i, unsigned x, unsigned y, int dx, int dy) -> long long {
            const int xx = int(x) + dx, yy = int(y) + dy;
            if (xx < 0 || yy < 0 || xx >= int(w) || yy >= int(h)) return -1;
            const size_t j = size_t(yy) * w + size_t(xx);
            if (!(learnLight[j].weight > 0) || learnLight[j].seen != learnLight[i].seen) return -1;
            if (std::fabs(learnDepth[j] - learnDepth[i]) > op.warpJump * learnDepth[i]) return -1;
            if (objects && learnExtra[j].obj != learnExtra[i].obj) return -1;
            return (long long)j;
        };
        const unsigned tw = (w + LightTile - 1) / LightTile, th = (h + LightTile - 1) / LightTile;
        lightTiles.assign(size_t(tw) * th, -1.0f);
        parallel(threads, th, [&](size_t ty) {
            std::vector<float> all;
            for (unsigned tx = 0; tx < tw; ++tx) {
                all.clear();
                for (unsigned y = unsigned(ty) * LightTile; y < std::min(h, unsigned(ty + 1) * LightTile); ++y)
                    for (unsigned x = tx * LightTile; x < std::min(w, (tx + 1) * LightTile); ++x) {
                        const size_t i = size_t(y) * w + x;
                        if (!(learnLight[i].weight > 0)) continue;
                        const double l = lum(learnLight[i].light);
                        for (int down = 0; down < 2; ++down) {
                            const long long j = beside(i, x, y, down ? 0 : -1, down ? -1 : 0), k = beside(i, x, y, down ? 0 : 1, down ? 1 : 0);
                            if (j < 0 || k < 0) continue;
                            const double lj = lum(learnLight[size_t(j)].light), lk = lum(learnLight[size_t(k)].light), off = l - 0.5 * (lj + lk);
                            const double part = 1.0 / learnCounts[i] + 0.25 / learnCounts[size_t(j)] + 0.25 / learnCounts[size_t(k)];
                            const double mean = (l + lj + lk) / 3.0;
                            if (mean > 1e-5) all.push_back(float(off * off / (part * mean * mean)));
                        }
                    }
                if (all.size() < 12) continue;
                std::nth_element(all.begin(), all.begin() + std::ptrdiff_t(all.size() / 2), all.end());
                lightTiles[ty * tw + tx] = all[all.size() / 2] / 0.455f;  // (a normal's square: its median 0.455 of its mean)
            }
        });
        std::vector<float> known;
        for (const float t : lightTiles)
            if (t >= 0) known.push_back(t);
        float common = 1.0f;
        if (!known.empty()) {
            std::nth_element(known.begin(), known.begin() + std::ptrdiff_t(known.size() / 2), known.end());
            common = known[known.size() / 2];
        }
        lightHeld.assign(n, 1.0f);
        parallel(threads, h, [&](size_t y) {
            for (unsigned x = 0; x < w; ++x) {
                const size_t i = y * w + x;
                ObjectStore::PixelLight& q = learnLight[i];
                if (!(q.weight > 0)) continue;
                float around[8];
                int k = 0;
                for (int dy = -1; dy <= 1; ++dy)
                    for (int dx = -1; dx <= 1; ++dx) {
                        if (!dx && !dy) continue;
                        const long long j = beside(i, x, unsigned(y), dx, dy);
                        if (j >= 0) around[k++] = lum(learnLight[size_t(j)].light);
                    }
                const float l = lum(q.light);
                float mean = l;
                if (k >= 3) {
                    std::sort(around, around + k);
                    mean = around[k / 2];
                }
                const float t = lightTiles[(y / LightTile) * tw + x / LightTile];
                const float variance = std::max(0.0f, (t >= 0 ? t : common)) * mean * mean / float(learnCounts[i]) + 1e-8f;
                if (k >= 3) {
                    const float most = around[k - 2] + 4.0f * std::sqrt(variance) + 0.02f * mean;
                    if (l > most && l > 0) lightHeld[i] = most / l;
                }
                q.variance = variance;
            }
        });
        for (size_t i = 0; i < n; ++i)
            if (lightHeld[i] < 1.0f)
                for (int c = 0; c < 3; ++c) learnLight[i].light[c] *= lightHeld[i];
        lightSeconds += std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
    }
    std::vector<float> lightHeld;  // a pixel's light held to its neighbours' (a firefly's): by how much
    std::vector<ObjectStore::PixelExtra> learnExtra;
    std::vector<float> learnRgba;  // a despeckled picture's colours (learn's despeckle)
    // The sample filter (op.sampleFilter, DESIGN.md 40): the learned picture's colours merged by inverse variance over each
    // pixel's surface (filterRgba), and each pixel's weight scale (filterScale).
    std::vector<float> filterRgba, filterScale, filterVar;
    double filterSeconds = 0;
    void filterSamples(const cpu::Plan& b, const async::RenderResult& film, const std::vector<float>& colours,
                       const std::vector<ObjectStore::PixelExtra>* extra) {
        const auto began = std::chrono::steady_clock::now();
        const unsigned w = b.width, h = b.height;
        const size_t n = size_t(w) * h;
        filterRgba = colours, filterScale.assign(n, 1.0f), filterVar.assign(n, 0.0f);
        const bool odd = film.odd.size() == n * 4;
        auto lum = [&](const float* c) { return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]; };
        const double noise = std::max(1e-3, op.filterNoise);
        // Each pixel's variance of its mean: from its odd and even samples' means (half their difference is about the
        // mean's standard deviation), else a sample's spread taken as its light over its count.
        parallel(std::max(1u, op.threads), h, [&](size_t y) {
            for (size_t i = y * w; i < (y + 1) * w; ++i) {
                const double c = film.counts[i];
                const double l = std::max(0.0, lum(&colours[i * 4]));
                double sd = l / std::sqrt(std::max(1.0, c));
                if (odd && c >= 2) {
                    const double nOdd = std::floor(c / 2), nEven = c - nOdd;
                    double om[3], em[3];
                    for (int k = 0; k < 3; ++k) {
                        om[k] = film.odd[i * 4 + k] * c / nOdd;
                        em[k] = (film.rgba[i * 4 + k] * c - film.odd[i * 4 + k] * c) / nEven;
                    }
                    sd = 0.5 * std::fabs(0.2126 * (om[0] - em[0]) + 0.7152 * (om[1] - em[1]) + 0.0722 * (om[2] - em[2]));
                }
                if (!std::isfinite(sd)) sd = l;
                filterVar[i] = float(sd * sd + 1e-8);
                const double rel = sd / (noise * std::max(l, 0.01));
                filterScale[i] = float(1.0 / (1.0 + rel * rel));
            }
        });
        // Merged with the neighbours on its surface (its depth's plane within the jump; its object, where known).
        const int R = std::clamp(op.filterRadius, 0, 4);
        const double range = std::max(0.1, op.filterRange);
        const bool objects = extra && extra->size() == n;
        if (R > 0)
            parallel(std::max(1u, op.threads), h, [&](size_t y) {
                for (unsigned x = 0; x < w; ++x) {
                    const size_t i = size_t(y) * w + x;
                    const float d = learnDepth[i];
                    if (!film.counts[i] || !(d > 0)) continue;
                    const double li = lum(&colours[i * 4]);
                    double sum[3] = {0, 0, 0}, ws = 0;
                    for (int dy = -R; dy <= R; ++dy)
                        for (int dx = -R; dx <= R; ++dx) {
                            const int xx = int(x) + dx, yy = int(y) + dy;
                            if (xx < 0 || yy < 0 || xx >= int(w) || yy >= int(h)) continue;
                            const size_t j = size_t(yy) * w + size_t(xx);
                            const float dj = learnDepth[j];
                            if (!film.counts[j] || !(dj > 0) || std::fabs(dj - d) > op.warpJump * d) continue;
                            if (objects && (*extra)[j].obj != (*extra)[i].obj) continue;
                            const double dl = lum(&colours[j * 4]) - li, v = double(filterVar[i]) + filterVar[j];
                            const double wt = std::exp(-0.5 * dl * dl / (range * range * v) - 0.5 * (dx * dx + dy * dy) / double(R * R)) / filterVar[j];
                            for (int k = 0; k < 3; ++k) sum[k] += wt * colours[j * 4 + k];
                            ws += wt;
                        }
                    if (ws > 0)
                        for (int k = 0; k < 3; ++k) filterRgba[i * 4 + k] = float(sum[k] / ws);
                }
            });
        filterSeconds += std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count();
    }
    double learnTraceSeconds = 0;  // of learnSeconds: tracing the learned pixels' first hits and reflections
    size_t learnReflections = 0;   // learned pixels whose reflected light was known
    size_t learnMisses = 0;        // learned pixels whose chief ray met another depth than their samples
    double learnSeconds = 0;  // the time learning took, and how many times it did, since the session began
    size_t learnings = 0;
    // The pictures the session publishes, the last kept for the next move's warp (keepLast): the warp's own (it is
    // Realtime's), or another taken by swapping its vectors (the session's merged pictures, which it no longer needs).
    void publishedWarp() { lastKind = 1; }
    // coverage: the share of its pixels XPU2's (or Rhea's) samples reached (mergeWarp's).
    void published(async::RenderResult&& r, double coverage = 1.0) {
        shownCopy.rgba.swap(r.rgba), shownCopy.counts.swap(r.counts), shownCopy.aov.swap(r.aov);
        lastKind = 2, shownCoverage = coverage;
    }
    void publishedCopy(const async::RenderResult& r) {
        shownCopy.rgba = r.rgba, shownCopy.counts = r.counts, shownCopy.aov = r.aov;
        lastKind = 2, shownCoverage = 1.0;
    }
    // The last picture published becomes the next move's source (its vectors swapped in, the old ones kept for reuse).
    void keepLast(const cpu::Plan& b) {
        async::RenderResult& from = lastKind == 1 ? warpPicture : shownCopy;
        if (!lastKind) {
            last.valid = false;
            return;
        }
        // A warp, or a picture XPU2's samples had not yet covered: the source stays the last picture rendered.
        if (!op.warpChain && last.valid && (lastKind == 1 || shownCoverage < op.warpKeepCoverage)) {
            lastKind = 0;
            return;
        }
        if (&from == &warpPicture) layDepths();
        last.result.rgba.swap(from.rgba), last.result.counts.swap(from.counts), last.result.aov.swap(from.aov);
        // Whose outputs are clean goes with them.
        if (&from == &warpPicture) std::swap(objectLaid, lastLaid);
        else lastLaid = Laid{};
        lastKind = 0;
        depthsOf(b);
    }
    // Whether the last picture published is one drawn from the store: a drag's next step draws over it, and takes nothing of
    // it (warpInto), so that a drag's pictures need not be kept one by one (its outputs written out, swapped and read back,
    // 100 MB a step at 800 x 1000), the last of them alone. (Not under a camera whose pictures need a depth scale: it is taken
    // from the one before.)
    bool drawsOverLast() const { return lastKind == 1 && objectDrawn && !last.view.needsDepthScale(); }
    void dropWarp() { warped.valid = false; }
    // What a frame left on screen (the session's last picture of it, for its camera), kept through an edit's reset: a frame
    // with nothing to warp (an edit, the kit telling of the scene again) fades XPU2's frame in over it (screenWarp) rather
    // than showing XPU2's first pictures, black where its samples have not reached (the user's video, 2026-11-22).
    void keepScreen(const cpu::Plan& b, const async::RenderResult& r) {
        const size_t n = size_t(b.width) * b.height;
        if (r.rgba.size() != n * 4) return;
        copied(r, keptScreen.picture), ++screens;
        keptScreen.camera = b.camera, keptScreen.w = b.width, keptScreen.h = b.height, keptScreen.valid = true;
    }
    // None kept (the first step of a drag has stopped the frame: what it draws is kept in its turn).
    void dropScreen() { keptScreen.valid = false, ++screens; }
    std::uint64_t screens = 1;  // another with each picture kept so
    // The last picture published as what is on screen (a frame stopped): the warp's, or the last other one.
    void keepScreenPublished(const cpu::Plan& b) {
        if (lastKind == 1) layDepths(), keepScreen(b, warpPicture);
        else if (lastKind == 2) keepScreen(b, shownCopy);
    }
    // The same without its outputs, for a drag that begins: 4 ms of 1920 x 1080, where they took it ten.
    void keepScreenAlone(const cpu::Plan& b) {
        if (lastKind == 1) layDepths();
        async::RenderResult& from = lastKind == 1 ? warpPicture : shownCopy;
        std::vector<float> outputs;
        outputs.swap(from.aov);
        keepScreenPublished(b);
        outputs.swap(from.aov);
    }
    // The kept screen as this frame's warp, where it is of this camera and size: true where it is.
    bool screenWarp(const cpu::Plan& b) {
        const size_t n = size_t(b.width) * b.height;
        if (!keptScreen.valid || keptScreen.w != b.width || keptScreen.h != b.height || !sameCamera(keptScreen.camera, b.camera) || keptScreen.picture.rgba.size() != n * 4) return false;
        View nv;
        if (!nv.init(b.camera, b.width, b.height)) return false;
        layDepths();  // (from the warp this one takes the place of)
        W = b.width, H = b.height, N = n;
        const RealtimeOutputs o = outputsOf(b);
        const size_t stride = keptScreen.picture.aov.size() / n;
        warped.color.resize(n * 3), warped.w.assign(n, -1.0), warped.depth.assign(n, 0.0f), warped.state.assign(n, 1);
        warped.from.assign(n, -1), warped.doubt.assign(n, 0.5f);
        for (size_t i = 0; i < n; ++i) {
            for (int c = 0; c < 3; ++c) warped.color[i * 3 + c] = keptScreen.picture.rgba[i * 4 + c];
            const float d = stride && o.depthMin >= 0 ? keptScreen.picture.aov[i * stride + size_t(o.depthMin)] : 0.0f;
            if (d > 0 && std::isfinite(d)) warped.depth[i] = d, warped.w[i] = nv.wOf(d);
        }
        copied(keptScreen.picture, warped.screen);
        warped.stride = stride, warped.view = nv, warped.outputs = o, warped.meshed = false;
        objectDrawn = false;
        warped.valid = true;
        return true;
    }
    // A frame stopped with more than the warp on screen (XPU2's pictures faded in over it): that picture, for the same
    // camera, becomes the next frame's starting point (the mouse let go: Modo tells of the camera where the drag left it,
    // a frame with no move, whose fade starts from what is on screen). Before keepLast, which may take shownCopy's vectors.
    void screenAsWarp() {
        const size_t n = size_t(W) * H;
        if (!warped.valid || lastKind != 2 || shownCopy.rgba.size() != n * 4 || warped.color.size() != n * 3) return;
        copied(shownCopy, warped.screen);
        parallel(std::max(1u, op.threads), H, [&](size_t y) {
            for (size_t i = y * W; i < (y + 1) * W; ++i)
                for (int c = 0; c < 3; ++c) warped.color[i * 3 + c] = shownCopy.rgba[i * 4 + c];
        });
    }
    double warpShare = 0;  // the last warp's pixels that landed (not filled)
    // The last picture shown, kept for the next camera move's warp, its depths its own nearest first-hit depth output
    // (XPU2's where its samples reached, Rhea's frame's, or the warp's own: warpTo writes the new view's). A frame a move
    // stops gives no picture of its own: the session keeps the last it published.
    void keepShown(const cpu::Plan& b, const async::RenderResult& shown, double coverage = 1.0) {
        // Mostly a warp (XPU2's samples short of warpKeepCoverage of it): the source stays the last picture rendered.
        if (!op.warpChain && last.valid && warped.valid && coverage < op.warpKeepCoverage) {
            lastKind = 0;
            return;
        }
        last.valid = false;
        const size_t n = size_t(b.width) * b.height;
        if (!op.warp || shown.rgba.size() != n * 4) return;
        // Only what a picture shows (its colour, samples and outputs), into the vectors it had (no allocation a move).
        copied(shown, last.result);
        lastKind = 0, lastLaid = Laid{};
        depthsOf(b);
    }
    // The kept picture's depths (its nearest first-hit depth output) and view.
    void depthsOf(const cpu::Plan& b) {
        last.valid = false;
        const size_t n = size_t(b.width) * b.height;
        const RealtimeOutputs o = outputsOf(b);
        const size_t stride = n ? last.result.aov.size() / n : 0;
        if (!op.warp || last.result.rgba.size() != n * 4 || o.depthMin < 0 || !stride || !last.view.init(b.camera, b.width, b.height)) return;
        // The store learns from XPU2's samples as they come (learn) where the view allows it (perspective cameras); then
        // not from the kept picture besides (the same samples twice, and phase one's colours with them).
        const bool learnedRaw = op.learnRaw && !last.view.needsDepthScale();
        if (last.view.needsDepthScale()) {
            // Twice the picture's farthest depth.
            double farthest = 0;
            for (size_t i = 0; i < n; ++i) {
                const float d = last.result.aov[i * stride + size_t(o.depthMin)];
                if (std::isfinite(d) && d > farthest) farthest = d;
            }
            last.view.setDepthScale(2.0 * std::max(1.0, farthest));
        }
        last.W = b.width, last.H = b.height;
        last.depth.resize(n);
        // The farthest first-hit depth too (the mesh's silhouette pixels: nearest and farthest a jump apart).
        if (o.depthMax >= 0) last.depthFar.resize(n);
        else last.depthFar.clear();
        parallel(std::max(1u, op.threads), b.height, [&](size_t y) {
            for (size_t i = y * b.width; i < (y + 1) * b.width; ++i) {
                const float d = last.result.aov[i * stride + size_t(o.depthMin)];
                last.depth[i] = std::isfinite(d) && d > 0 ? d : 0.0f;
                if (o.depthMax >= 0) {
                    const float f = last.result.aov[i * stride + size_t(o.depthMax)];
                    last.depthFar[i] = std::isfinite(f) && f > 0 ? f : 0.0f;
                }
            }
        });
        last.valid = true;
        mesh.clear();
        if (op.objectSpace) {
            if (learnedRaw) return;  // the store learned from XPU2's own samples (learn)
            store.op.scale = op.storeScale, store.op.jump = op.warpJump, store.op.threads = std::max(1u, op.threads);
            store.op.grazing = op.storeGrazing, store.op.albedo = op.storeAlbedo;
            ObjectStore::Outputs outs;
            outs.aov = &last.result.aov, outs.stride = stride, outs.albedo = o.albedo, outs.emission = o.emission;
            store.add(last.view, b.width, b.height, last.result.rgba, last.result.counts, last.depth, last.depthFar, &outs);
        } else if (op.warpMesh) {
            mesh.op.cell = op.warpCell, mesh.op.jump = op.warpJump, mesh.op.soft = op.warpSoft, mesh.op.threads = std::max(1u, op.threads);
            mesh.build(last.view, b.width, b.height, last.result.rgba, last.result.counts, last.depth, last.depthFar);
        }
    }
    // The warp's mesh (vertices, triangles, seconds to build and to draw, the share its triangles drew).
    const MeshWarp& warpMeshInfo() const { return mesh; }

    // The last picture's pixels the store did not know (no colour landed, a hole filled from a neighbour, or doubted past
    // doubtOver), as a pixel sample map: spp each of them, 0 the rest (a drag's learning burst renders those alone: the
    // user, 2026-11-29, "the learning burst must be in areas that are not learned"). unknown: how many. Empty where the
    // last picture is not this size.
    std::vector<unsigned> unknownSamples(unsigned width, unsigned height, unsigned spp, size_t& unknown, double doubtOver = 0.5) {
        unknown = 0;
        home();
        const size_t n = size_t(width) * height;
        if (!warped.valid || warped.state.size() != n) return {};
        const bool doubts = warped.doubt.size() == n;
        std::vector<unsigned> map(n, 0u);
        for (size_t i = 0; i < n; ++i)
            if (warped.state[i] != 1 || (doubts && warped.doubt[i] > doubtOver)) map[i] = spp, ++unknown;
        return map;
    }

private:
    // The last picture and its warp let go of: the scene shows something else now. kept: their memory stays for the next ones. Given back and asked for anew,
    // the warp's 23 MB took 5 ms of each step of a drag (15 of a larger one), and what a frame at rest leaves, the last picture with its outputs and the one
    // that was on screen, 8 to 26 ms of a pull's first step at 1280 x 720 (DESIGN.md 75).
    void picturesGone(bool kept) {
        away = outputsDue = false;  // (and with it a picture that the card alone has)
        lastKind = 0, lastLaid = Laid{};
        if (!kept) {
            last = Shown{}, warped = Warped{};
            return;
        }
        const auto emptied = [](async::RenderResult& r) { r.rgba.clear(), r.counts.clear(), r.aov.clear(); };
        last.valid = false, last.W = last.H = 0, last.view = View{}, last.depth.clear(), last.depthFar.clear();
        warped.valid = warped.meshed = false, warped.view = View{}, warped.stride = 0, warped.outputs = RealtimeOutputs{};
        emptied(last.result), emptied(warped.screen);
    }
    // A picture with its samples and outputs, copied on every thread: 50 MB at 800 x 1000, 130 at 1920 x 1080, two or three times over
    // before the next command was read, 30 ms and more on one.
    void copied(const async::RenderResult& from, async::RenderResult& to) const {
        to.rgba.resize(from.rgba.size()), to.counts.resize(from.counts.size()), to.aov.resize(from.aov.size());
        constexpr size_t Block = size_t(1) << 18;
        const auto each = [&](const auto& a, auto& b) {
            parallel(std::max(1u, op.threads), (a.size() + Block - 1) / Block, [&](size_t k) {
                std::copy(a.begin() + std::ptrdiff_t(k * Block), a.begin() + std::ptrdiff_t(std::min(a.size(), (k + 1) * Block)), b.begin() + std::ptrdiff_t(k * Block));
            });
        };
        each(from.rgba, to.rgba), each(from.counts, to.counts), each(from.aov, to.aov);
    }
    // The last picture shown (keepShown) and its warp into the current camera (warpTo).
    struct Shown {
        View view;
        unsigned W = 0, H = 0;
        async::RenderResult result;
        std::vector<float> depth;     // a pixel's nearest first-hit depth (0 none)
        std::vector<float> depthFar;  // its farthest (empty: no such output)
        bool valid = false;
    };
    struct Warped {
        View view;
        std::vector<double> w;          // the warped point's lifted depth (-1 none)
        std::vector<float> depth;       // its depth (the depth outputs' measure)
        std::vector<uint8_t> state;     // 0 none, 1 landed, 2 a hole filled from a neighbour
        std::vector<long long> from;    // the last picture's pixel its outputs are read from
        std::vector<float> color;       // its colour (rgb)
        bool meshed = false;            // drawn from the mesh (mesh_warp.h)
        std::vector<float> doubt;       // how far the mesh is likely off (0 to 1; what the fill made, 1; empty: pixel by pixel)
        // What was on screen for this camera when a frame stopped past the warp (screenAsWarp): the next frame's fade
        // starts from it (colour above, alpha and outputs here) instead of the warp. Empty: the warp's own.
        async::RenderResult screen;
        size_t stride = 0;
        RealtimeOutputs outputs;
        bool valid = false;
        std::vector<long long> scratchAt;  // kept between moves: no allocation a move
        std::vector<double> scratchW;
        std::vector<float> scratchD;
        std::vector<uint8_t> scratchState;
    };
    Shown last;
    Warped warped;
    async::RenderResult warpPicture, shownCopy;  // the warp's picture and the last other one published, kept for reuse
    // learn's: each pixel's samples the store has from this frame, and the counts, depths it adds (kept: no allocation).
    std::vector<std::uint32_t> learned, learnCounts;
    std::vector<float> learnDepth, learnFar;
    int lastKind = 0;                            // the last published: 0 none kept, 1 the warp's, 2 shownCopy
    double shownCoverage = 1.0;                  // shownCopy's share of pixels XPU2's samples reached
    MeshWarp mesh;                               // the kept picture's mesh (warpMesh)
public:
    // The colours on the surfaces (objectSpace), and the drawing of a view from them; the scene its rays meet (the
    // session's CPU scene for the plan the move renders: null, no such picture), and what to do with each of its streamed
    // pictures (false: stop, the next move has come).
    ObjectStore store;
    ObjectWarp objectWarp;
    const async::CpuScene* traceScene = nullptr;
    std::function<bool(const async::RenderResult&)> onStage;
    bool objectDrawn = false;  // the last warp was drawn from the store
    // Whether a picture's outputs are an objectInto's: zero but the depths, in these two places, each of its samples one.
    // Made so once, and not at every step of a drag: 40 to 60 MB written, 10 to 15 ms (rhea/DESIGN.md 61).
    struct Laid {
        bool is = false;
        int depthMin = -1, depthMax = -1;
        bool operator==(const Laid& o) const { return is == o.is && depthMin == o.depthMin && depthMax == o.depthMax; }
    };
    Laid objectLaid, lastLaid;  // warpPicture's, and last's
    Laid laidBefore;            // warpPicture's when this warp began
    size_t laidAnew = 0;        // how often outputs were made so
    bool fromNone = false;      // warped.from is none (-1) throughout, as an objectInto's is
    struct KeptScreen {
        async::RenderResult picture;
        surface::Camera camera{};
        unsigned w = 0, h = 0;
        bool valid = false;
    } keptScreen;  // keepScreen
    // Whether the last warp was drawn to its end (a stream the next move stopped was not).
    bool warpComplete() const { return !objectDrawn || objectWarp.stages > objectWarp.op.rings; }
private:
    surface::Camera seenCamera{};
    bool haveSeen = false;
    unsigned seenW = 0, seenH = 0, W = 0, H = 0;
    size_t N = 0;

    // The same picture's camera: its place, projection, lens and the settings of its kind (a focus or a fisheye's field of
    // view changed is a moved camera: the sums start again).
    static bool sameCamera(const surface::Camera& a, const surface::Camera& b) {
        for (int i = 0; i < 4; ++i)
            for (int j = 0; j < 4; ++j)
                if (a.cameraToRender.m[i][j] != b.cameraToRender.m[i][j] || a.rasterToCamera.m[i][j] != b.rasterToCamera.m[i][j]) return false;
        if (a.type != b.type || a.dof != b.dof || a.lensRadius != b.lensRadius || a.focusDistance != b.focusDistance || a.bokeh != b.bokeh ||
            a.bokehSides != b.bokehSides || a.bokehAngle != b.bokehAngle || a.flags != b.flags || a.mode != b.mode || a.motion != b.motion ||
            a.regionX != b.regionX || a.regionY != b.regionY || a.nearClip != b.nearClip || a.farClip != b.farClip)
            return false;
        for (int k = 0; k < 12; ++k)
            if (a.k[k] != b.k[k]) return false;
        return true;
    }
};

}  // namespace rhea
