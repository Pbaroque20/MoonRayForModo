// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// RainVolume: an even rain of water drops, whose scattering makes rainbows (MoonRay Source Override "Rainbows in rain",
// MOONRAY_MODO_RAINBOW). Lit by the sun (a directional light) it shows the bow at 42 degrees from the point opposite
// the sun, the second bow at 51, and Alexander's dark band between, broken where the rain is in shadow.
//
// Its drops scatter by Mie theory (rainbow/rainbow_phase.h): when its attributes change it mixes the table for its drop
// sizes and sets the mix in the shading library's registry (native-port/modo_rainbow.h), where MoonRay's volume
// integrator (tools/port_rainbow.py) finds it. The table took out the drops' forward diffraction peak, light that
// carries on as it was: the rain's extinction is lowered by that share (per channel), and the rest scatters by the
// table. With the override off, or no table, it is a plain volume scattering by fallback_anisotropy.

#include "attributes.cc"

#include "modo_rainbow.h"

#include <moonray/rendering/shading/MaterialApi.h>

#include <cstdio>
#include <map>
#include <memory>
#include <mutex>

using namespace scene_rdl2::rdl2;
using namespace scene_rdl2::math;

namespace {
// Tables by path, read once a process.
std::shared_ptr<const rainbow::Table> tableAt(const std::string& path)
{
    static std::mutex lock;
    static std::map<std::string, std::shared_ptr<const rainbow::Table>> tables;
    std::lock_guard<std::mutex> guard(lock);
    auto found = tables.find(path);
    if (found != tables.end()) return found->second;
    auto table = std::make_shared<rainbow::Table>();
    std::shared_ptr<const rainbow::Table> held;
    if (table->load(path)) held = table;
    tables[path] = held;
    return held;
}

// Oriented crystals' maps by path, their headers read once a process (the maps themselves as a sun needs them).
std::shared_ptr<const rainbow::HaloMaps> haloMapsAt(const std::string& path)
{
    static std::mutex lock;
    static std::map<std::string, std::shared_ptr<const rainbow::HaloMaps>> found;
    std::lock_guard<std::mutex> guard(lock);
    auto at = found.find(path);
    if (at != found.end()) return at->second;
    auto maps = std::make_shared<rainbow::HaloMaps>();
    std::shared_ptr<const rainbow::HaloMaps> held;
    if (maps->load(path)) held = maps;
    found[path] = held;
    return held;
}
}  // namespace

RDL2_DSO_CLASS_BEGIN(RainVolume, VolumeShader)

public:
    RainVolume(const SceneClass& sceneClass, const std::string& name) : Parent(sceneClass, name) {}
    ~RainVolume() override
    {
        moonray::shading::modo_rainbow::set(this, nullptr);
        moonray::shading::modo_rainbow::setOverlay(this, nullptr, nullptr);
        moonray::shading::modo_rainbow::setSizes(this, nullptr, 0, rainbow::CloudDepth{});
    }

    finline unsigned getProperties() const override
    {
        // An overlay (Infinite Depth, Hide Drops) is no medium: its rays come through the integrator only to have the
        // bow added (tools/port_rainbow.py, rainbow/rain_overlay.h). Feathered rain thins toward the curtain's edges.
        if (mOverlay) return IS_EXTINCTIVE | HOMOGENOUS_EXTINC;
        // A cloud is as dense as its grid (a VdbGeometry's density): uneven.
        if (mCloud) return IS_EXTINCTIVE | IS_SCATTERING | HOMOGENOUS_ALBEDO;
        return mFeathered ? IS_EXTINCTIVE | IS_SCATTERING | HOMOGENOUS_ALBEDO
                          : IS_EXTINCTIVE | HOMOGENOUS_EXTINC | IS_SCATTERING | HOMOGENOUS_ALBEDO;
    }

    Color extinct(moonray::shading::TLState*, const moonray::shading::State& state, const Color& density,
                  float) const override
    {
        if (mOverlay) return sBlack;
        if (!mFeathered) return max(density * mExtinction, sBlack);
        const Vec3f p = state.getP();
        const float* m = mCurtain.toLocal;
        const float local[3] = {m[0] * p.x + m[1] * p.y + m[2] * p.z + m[3], m[4] * p.x + m[5] * p.y + m[6] * p.z + m[7],
                                m[8] * p.x + m[9] * p.y + m[10] * p.z + m[11]};
        return max(density * mExtinction * rainbow::featherAt(mCurtain, local), sBlack);
    }

    Color albedo(moonray::shading::TLState*, const moonray::shading::State&, const Color&, float) const override
    {
        // Water takes almost none of the light it scatters; a haze's smoke or dust some (its table's albedo).
        return mMixer ? Color(mMixer->albedo[0], mMixer->albedo[1], mMixer->albedo[2]) : sWhite;
    }

    Color emission(moonray::shading::TLState*, const moonray::shading::State&, const Color&) const override
    {
        return sBlack;
    }

    float anisotropy(moonray::shading::TLState*, const moonray::shading::State&) const override
    {
        // With the rainbow the integrator takes the table's phase for this volume's share of the scattering.
        return mMixer ? 0.0f : clamp(get(attrFallbackAnisotropy), -0.99f, 0.99f);
    }

    // Feathered rain is uneven: MoonRay bakes its extinction into a grid (bake_divisions over its widest side) and
    // marches by the grid's cells, as it does a BaseVolume with a map on its attenuation; unbaked it took steps far
    // smaller than the fade (a test curtain took over a quarter of an hour). Baked again when the fade, the curtain or
    // how much rain there is changes.
    bool hasExtinctionMapBinding() const override { return mFeathered && !mOverlay; }
    bool updateBakeRequired() const override
    {
        return hasChanged(attrFeather) || hasChanged(attrCurtainToLocal) || hasChanged(attrCurtainHalf) ||
               hasChanged(attrInfiniteDepth) || hasChanged(attrHideDrops) || hasChanged(attrRainRate) ||
               hasChanged(attrDensity) || hasChanged(attrExtinction) || hasChanged(VolumeShader::sBakeResolutionMode) ||
               hasChanged(VolumeShader::sBakeDivisions) || hasChanged(VolumeShader::sBakeVoxelSize);
    }

protected:
    void update() override
    {
        // By rain rate: Marshall-Palmer drops, their extinction per metre; else as set.
        const float rate = get(attrRainRate);
        const float density = max(0.0f, get(attrDensity));
        const float sigma = rate > 0.0f ? float(rainbow::Mixer::marshallPalmerExtinction(rate)) * density
                                        : max(0.0f, get(attrExtinction)) * density;
        mExtinction = Color(sigma);
        mMixer.reset();
        mSizes.clear();
        moonray::shading::modo_rainbow::set(this, nullptr);
        moonray::shading::modo_rainbow::setOverlay(this, nullptr, nullptr);
        moonray::shading::modo_rainbow::setSizes(this, nullptr, 0, rainbow::CloudDepth{});
        mOverlay = false;
        mUp[0] = 0.0f, mUp[1] = 1.0f, mUp[2] = 0.0f;
        mCloud = rate <= 0.0f && get(attrEdgeDropRadius) > 0.0f;
        mDepth.clear();
        // The curtain (set by the plugin): its frame, size and fade, and the sun for an overlay.
        const FloatVector& toLocal = get(attrCurtainToLocal);
        mCurtain = rainbow::Curtain{};
        if (toLocal.size() == 12)
            for (int k = 0; k < 12; ++k) mCurtain.toLocal[k] = toLocal[k];
        const Vec3f half = get(attrCurtainHalf), sun = get(attrSunDirection);
        const Color irradiance = get(attrSunIrradiance);
        for (int k = 0; k < 3; ++k) mCurtain.half[k] = max(1e-6f, half[k]);
        const float sunLength = length(sun);
        if (sunLength > 0.0f)
            mCurtain.sunDirection[0] = sun.x / sunLength, mCurtain.sunDirection[1] = sun.y / sunLength, mCurtain.sunDirection[2] = sun.z / sunLength;
        mCurtain.sun[0] = irradiance.r, mCurtain.sun[1] = irradiance.g, mCurtain.sun[2] = irradiance.b;
        mCurtain.feather = clamp(get(attrFeather), 0.0f, 1.0f);
        mCurtain.infinite = get(attrInfiniteDepth) ? 1 : 0;
        // The plugin gives the curtain and its sun in world space; MoonRay renders in its render space, the camera's
        // (pbr/core/Scene.cc), where the overlay's rays (tools/port_rainbow.py) and extinct()'s points come. Both taken
        // there, as MoonRay's OpenVdbMap reads render to world in update(). Left in world space, the curtain and its bow
        // stood as far to one side as the camera was turned (the user, 2026-12-14: XPU2 and MoonLightIPR disagreed on
        // where the bow stood). Render space moves only when the scene's camera becomes another object.
        const SceneContext* context = getSceneClass().getSceneContext();
        if (const scene_rdl2::math::Mat4d* render2World = context ? context->getRender2World() : nullptr)
            toRenderSpace(*render2World, toLocal.size() == 12);
        mFeathered = mCurtain.feather > 0.0f && toLocal.size() == 12;
        if (!moonray::shading::modo_rainbow::enabled()) return;
        const std::string& path = get(attrRainbowTable);
        if (path.empty()) return;
        std::shared_ptr<const rainbow::Table> table = tableAt(path);
        if (!table) return;
        const bool overlay = get(attrInfiniteDepth) || get(attrHideDrops);
        auto mixer = std::make_unique<rainbow::Mixer>();
        mixer->bands = get(attrRainbowBands);  // which bows: both, the lower only, the higher only
        mixer->bowOnly = get(attrHideDrops);   // the drops unseen: the bows' colours alone
        const bool made = rate > 0.0f ? mixer->makeRain(*table, rate)
                                      : mixer->make(*table, get(attrDropRadius), max(0.0f, get(attrDropSpread)));
        if (!made) return;
        // Oriented ice crystals: their phase for the sun's light, the sun and the world's up in render space.
        const float plates = max(0.0f, get(attrHaloPlates)), columns = max(0.0f, get(attrHaloColumns));
        if (!overlay && plates + columns > 0.0f && sunLength > 0.0f) {
            if (std::shared_ptr<const rainbow::HaloMaps> maps = haloMapsAt(get(attrHaloMaps)))
                mixer->orient(*maps, plates, columns, get(attrHaloWobble), mCurtain.sunDirection, mUp);
        }
        mMixer = std::move(mixer);
        mView = mMixer->view();
        if (overlay) {
            // No medium: the bow added to each ray crossing the curtain, as deep as it is or endless.
            mCurtain.sigma = sigma * (mMixer->keep[0] + mMixer->keep[1] + mMixer->keep[2]) / 3.0f;
            mOverlay = true;
            moonray::shading::modo_rainbow::setOverlay(this, &mCurtain, &mView);
            return;
        }
        // The forward peak goes on as it was: only the rest is taken out of the light, and scattered. A haze takes each
        // colour by its own (its table's extinction over green's: sigma is green's).
        mExtinction = Color(sigma * mMixer->keep[0] * mMixer->extinction[0], sigma * mMixer->keep[1] * mMixer->extinction[1],
                            sigma * mMixer->keep[2] * mMixer->extinction[2]);
        moonray::shading::modo_rainbow::set(this, &mView);
        if (mCloud && !overlay) makeSizes(*table, sigma);
    }

private:
    // An iridescent cloud's droplets, from the edge's size to the core's (log-spaced, MaxSizes of them, each spread as
    // drop_spread has it), each a phase the integrator takes where the cloud is that dense (modo_rainbow::at, by the
    // extinction there). The extinction is the core's: the forward peak's share differs little between them.
    void makeSizes(const rainbow::Table& table, float sigma)
    {
        // Its depth (rainbow/cloud_depth.h): the block the plugin made, its unit cube through the curtain's frame (render
        // space, as toRenderSpace took it). Without one, every droplet is the core's.
        rainbow::CloudDepth depth;
        if (loadDepth(get(attrCloudDepthFile), depth)) {
            for (int k = 0; k < 12; ++k) depth.toLocal[k] = mCurtain.toLocal[k];
            depth.coreDepth = max(1e-6f, get(attrCoreDepth));
        }
        const int n = moonray::shading::modo_rainbow::MaxSizes;
        const double edge = max(1e-4f, get(attrEdgeDropRadius)), core = max(1e-4f, get(attrCoreDropRadius));
        const float spread = max(0.0f, get(attrDropSpread));
        mSizes.resize(n);
        std::vector<rainbow::View> views(n);
        for (int k = 0; k < n; ++k) {
            const double radius = edge * std::pow(core / edge, double(k) / double(n - 1));
            if (!mSizes[k].make(table, float(radius), spread)) return;
            views[k] = mSizes[k].view();
        }
        mExtinction = Color(sigma * mSizes[n - 1].keep[0], sigma * mSizes[n - 1].keep[1], sigma * mSizes[n - 1].keep[2]);
        moonray::shading::modo_rainbow::setSizes(this, views.data(), n, depth);
    }

    // An MLV1 block (modo_vdb_grid's: "MLV1", three counts, the largest value, sixteen floats, the values x fastest).
    bool loadDepth(const std::string& path, rainbow::CloudDepth& depth)
    {
        if (path.empty()) return false;
        FILE* f = std::fopen(path.c_str(), "rb");
        if (!f) return false;
        char magic[4];
        unsigned counts[3];
        float largest, rows[16];
        bool ok = std::fread(magic, 1, 4, f) == 4 && std::string(magic, 4) == "MLV1" && std::fread(counts, 4, 3, f) == 3 &&
                  std::fread(&largest, 4, 1, f) == 1 && std::fread(rows, 4, 16, f) == 16 && counts[0] && counts[1] && counts[2];
        if (ok) {
            mDepth.resize(size_t(counts[0]) * counts[1] * counts[2]);
            ok = std::fread(mDepth.data(), 4, mDepth.size(), f) == mDepth.size();
        }
        std::fclose(f);
        if (!ok) {
            mDepth.clear();
            return false;
        }
        depth.cells = mDepth.data();
        for (int k = 0; k < 3; ++k) depth.n[k] = int(counts[k]);
        return true;
    }

    // The curtain's frame (world to its own, column rows) after render to world, when it has one, and its sun's direction
    // by world to render. MoonRay's matrices take row vectors (p' = p M).
    void toRenderSpace(const scene_rdl2::math::Mat4d& r2w, bool framed)
    {
        if (framed) {
            const float* m = mCurtain.toLocal;
            float out[12];
            for (int i = 0; i < 3; ++i) {
                for (int j = 0; j < 3; ++j)
                    out[4 * i + j] = float(m[4 * i] * r2w[j][0] + m[4 * i + 1] * r2w[j][1] + m[4 * i + 2] * r2w[j][2]);
                out[4 * i + 3] = float(m[4 * i] * r2w[3][0] + m[4 * i + 1] * r2w[3][1] + m[4 * i + 2] * r2w[3][2]) + m[4 * i + 3];
            }
            for (int k = 0; k < 12; ++k) mCurtain.toLocal[k] = out[k];
        }
        const scene_rdl2::math::Mat4d w2r = r2w.inverse();
        // The world's up (Modo's y) in render space, for oriented crystals.
        float u[3];
        for (int j = 0; j < 3; ++j) u[j] = float(w2r[1][j]);
        const float ul = sqrtf(u[0] * u[0] + u[1] * u[1] + u[2] * u[2]);
        if (ul > 0.0f)
            for (int j = 0; j < 3; ++j) mUp[j] = u[j] / ul;
        const float* s = mCurtain.sunDirection;
        float d[3];
        for (int j = 0; j < 3; ++j) d[j] = float(s[0] * w2r[0][j] + s[1] * w2r[1][j] + s[2] * w2r[2][j]);
        const float l = sqrtf(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]);
        if (l > 0.0f)
            for (int j = 0; j < 3; ++j) mCurtain.sunDirection[j] = d[j] / l;
    }

    rainbow::Curtain mCurtain;
    float mUp[3] = {0.0f, 1.0f, 0.0f};
    bool mOverlay = false;
    bool mFeathered = false;
    bool mCloud = false;
    std::vector<rainbow::Mixer> mSizes;
    std::vector<float> mDepth;
    Color mExtinction = Color(0.0f);
    std::unique_ptr<rainbow::Mixer> mMixer;
    rainbow::View mView;

RDL2_DSO_CLASS_END(RainVolume)
