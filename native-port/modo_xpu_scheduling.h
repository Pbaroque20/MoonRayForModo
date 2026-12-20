// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
#pragma once
#include <cstdlib>
#include <cstring>

namespace moonray {
namespace rndr {

// The kit restarts the XPU process when its system preference changes.
// Older callers and unknown values use the Windows port's grouped order.
inline bool modoWindowsScheduling(const char* value)
{
    return !value || std::strcmp(value, "linux") != 0;
}

inline bool modoGroupedTiles(bool xpu)
{
    if (!xpu) return true;
    static const bool grouped = modoWindowsScheduling(std::getenv("MOONRAY_MODO_XPU_SCHEDULING"));
    return grouped;
}

} // namespace rndr
} // namespace moonray
