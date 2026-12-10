// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// The rain volumes' rainbow phases (MoonRay Source Override "Rainbows in rain", MOONRAY_MODO_RAINBOW): a RainVolume
// (native-port/volumes/ModoRain) mixes its drops' scattering (rainbow/rainbow_phase.h) when its attributes change and
// sets it here under its own address; the volume integrator (tools/port_rainbow.py) finds it for the volume a ray is
// in. Built into MoonRay's shading library, which both link.
//
// Written only while the scene updates (between frames), read while it renders: a reader takes the slots up to the
// count without a lock, each slot's view written before its key.
#pragma once

#include "rainbow_phase.h"

namespace moonray {
namespace shading {
namespace modo_rainbow {

// The phase a volume shader set (nullptr: none, or it scatters as MoonRay's own volumes do).
const ::rainbow::View* of(const void* shader);
// Set a volume shader's phase (view nullptr: take it away). The view's arrays stay the caller's; it keeps them alive
// until it sets another or takes it away.
void set(const void* shader, const ::rainbow::View* view);
// Whether the override is on: MOONRAY_MODO_RAINBOW unset or anything but 0.
bool enabled();

}  // namespace modo_rainbow
}  // namespace shading
}  // namespace moonray
