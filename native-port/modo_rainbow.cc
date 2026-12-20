// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
#include "modo_rainbow.h"

#include <atomic>
#include <cstdlib>
#include <mutex>

namespace moonray {
namespace shading {
namespace modo_rainbow {

namespace {
constexpr int Slots = 64;
std::atomic<const void*> sKeys[Slots];
::rainbow::View sViews[Slots];
std::atomic<int> sUsed{0};
std::mutex sWrite;
}  // namespace

const ::rainbow::View* of(const void* shader)
{
    if (!shader) return nullptr;
    const int used = sUsed.load(std::memory_order_acquire);
    for (int i = 0; i < used; ++i)
        if (sKeys[i].load(std::memory_order_acquire) == shader) return sViews[i].valid() ? &sViews[i] : nullptr;
    return nullptr;
}

void set(const void* shader, const ::rainbow::View* view)
{
    if (!shader) return;
    std::lock_guard<std::mutex> lock(sWrite);
    const int used = sUsed.load(std::memory_order_relaxed);
    int slot = -1, free = -1;
    for (int i = 0; i < used; ++i) {
        const void* key = sKeys[i].load(std::memory_order_relaxed);
        if (key == shader) slot = i;
        else if (!key && free < 0) free = i;
    }
    if (slot < 0) {
        if (!view) return;
        slot = free >= 0 ? free : used;
        if (slot >= Slots) return;  // more rain volumes than slots: the rest scatter as MoonRay's own volumes do
    }
    // Hidden from readers while it changes, then shown again.
    sKeys[slot].store(nullptr, std::memory_order_release);
    if (view) {
        sViews[slot] = *view;
        sKeys[slot].store(shader, std::memory_order_release);
    } else {
        sViews[slot] = ::rainbow::View{};
    }
    if (slot >= used) sUsed.store(slot + 1, std::memory_order_release);
}

namespace {
std::atomic<const void*> sOverlayKeys[Slots];
::rainbow::Curtain sCurtains[Slots];
::rainbow::View sOverlayViews[Slots];
std::atomic<int> sOverlaysUsed{0};
}  // namespace

void setOverlay(const void* shader, const ::rainbow::Curtain* curtain, const ::rainbow::View* view)
{
    if (!shader) return;
    std::lock_guard<std::mutex> lock(sWrite);
    const int used = sOverlaysUsed.load(std::memory_order_relaxed);
    int slot = -1, free = -1;
    for (int i = 0; i < used; ++i) {
        const void* key = sOverlayKeys[i].load(std::memory_order_relaxed);
        if (key == shader) slot = i;
        else if (!key && free < 0) free = i;
    }
    const bool shown = curtain && view && view->valid();
    if (slot < 0) {
        if (!shown) return;
        slot = free >= 0 ? free : used;
        if (slot >= Slots) return;
    }
    sOverlayKeys[slot].store(nullptr, std::memory_order_release);
    if (shown) {
        sCurtains[slot] = *curtain;
        sOverlayViews[slot] = *view;
        sOverlayKeys[slot].store(shader, std::memory_order_release);
    }
    if (slot >= used) sOverlaysUsed.store(slot + 1, std::memory_order_release);
}

bool addOverlays(const float o[3], const float d[3], float tHit, bool sky, float out[3])
{
    const int used = sOverlaysUsed.load(std::memory_order_acquire);
    bool any = false;
    for (int i = 0; i < used; ++i)
        if (sOverlayKeys[i].load(std::memory_order_acquire)) any = ::rainbow::overlay(sCurtains[i], sOverlayViews[i], o, d, tHit, sky, out) || any;
    return any;
}

namespace {
std::atomic<const void*> sSizeKeys[Slots];
::rainbow::View sSizeViews[Slots][MaxSizes];
int sSizeCounts[Slots];
::rainbow::CloudDepth sDepths[Slots];
std::atomic<int> sSizesUsed{0};
}  // namespace

void setSizes(const void* shader, const ::rainbow::View* views, int count, const ::rainbow::CloudDepth& depth)
{
    if (!shader) return;
    std::lock_guard<std::mutex> lock(sWrite);
    const int used = sSizesUsed.load(std::memory_order_relaxed);
    int slot = -1, free = -1;
    for (int i = 0; i < used; ++i) {
        const void* key = sSizeKeys[i].load(std::memory_order_relaxed);
        if (key == shader) slot = i;
        else if (!key && free < 0) free = i;
    }
    const bool shown = views && count > 0;
    if (slot < 0) {
        if (!shown) return;
        slot = free >= 0 ? free : used;
        if (slot >= Slots) return;  // more clouds than slots: the rest take their core's phase throughout
    }
    sSizeKeys[slot].store(nullptr, std::memory_order_release);
    if (shown) {
        const int n = count < MaxSizes ? count : MaxSizes;
        for (int k = 0; k < n; ++k) sSizeViews[slot][k] = views[k];
        sSizeCounts[slot] = n;
        sDepths[slot] = depth;
        sSizeKeys[slot].store(shader, std::memory_order_release);
    }
    if (slot >= used) sSizesUsed.store(slot + 1, std::memory_order_release);
}

const ::rainbow::View* at(const void* shader, const ::rainbow::View* given, const float p[3])
{
    if (!given) return given;
    const int used = sSizesUsed.load(std::memory_order_acquire);
    for (int i = 0; i < used; ++i) {
        if (sSizeKeys[i].load(std::memory_order_acquire) != shader) continue;
        const int k = ::rainbow::cloudSize(::rainbow::cloudShare(sDepths[i], p), sSizeCounts[i]);
        return sSizeViews[i][k].valid() ? &sSizeViews[i][k] : given;
    }
    return given;
}

bool enabled()
{
    static const bool on = [] {
        const char* value = std::getenv("MOONRAY_MODO_RAINBOW");
        return !value || value[0] != '0';
    }();
    return on;
}

}  // namespace modo_rainbow
}  // namespace shading
}  // namespace moonray
