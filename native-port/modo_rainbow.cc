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
