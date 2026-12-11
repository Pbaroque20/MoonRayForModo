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
}  // namespace

RDL2_DSO_CLASS_BEGIN(RainVolume, VolumeShader)

public:
    RainVolume(const SceneClass& sceneClass, const std::string& name) : Parent(sceneClass, name) {}
    ~RainVolume() override
    {
        moonray::shading::modo_rainbow::set(this, nullptr);
        moonray::shading::modo_rainbow::setOverlay(this, nullptr, nullptr);
    }

    finline unsigned getProperties() const override
    {
        // An overlay (Infinite Depth, Hide Drops) is no medium: its rays come through the integrator only to have the
        // bow added (tools/port_rainbow.py, rainbow/rain_overlay.h). Feathered rain thins toward the curtain's edges.
        if (mOverlay) return IS_EXTINCTIVE | HOMOGENOUS_EXTINC;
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
        return sWhite;  // water takes almost none of the light it scatters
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
        moonray::shading::modo_rainbow::set(this, nullptr);
        moonray::shading::modo_rainbow::setOverlay(this, nullptr, nullptr);
        mOverlay = false;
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
        mMixer = std::move(mixer);
        mView = mMixer->view();
        if (overlay) {
            // No medium: the bow added to each ray crossing the curtain, as deep as it is or endless.
            mCurtain.sigma = sigma * (mMixer->keep[0] + mMixer->keep[1] + mMixer->keep[2]) / 3.0f;
            mOverlay = true;
            moonray::shading::modo_rainbow::setOverlay(this, &mCurtain, &mView);
            return;
        }
        // The forward peak goes on as it was: only the rest is taken out of the light, and scattered.
        mExtinction = Color(sigma * mMixer->keep[0], sigma * mMixer->keep[1], sigma * mMixer->keep[2]);
        moonray::shading::modo_rainbow::set(this, &mView);
    }

private:
    rainbow::Curtain mCurtain;
    bool mOverlay = false;
    bool mFeathered = false;
    Color mExtinction = Color(0.0f);
    std::unique_ptr<rainbow::Mixer> mMixer;
    rainbow::View mView;

RDL2_DSO_CLASS_END(RainVolume)
