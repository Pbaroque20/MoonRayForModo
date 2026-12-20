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

#include "rain_overlay.h"
#include "cloud_depth.h"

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

// A cloud whose droplets grow with depth into it (RainVolume's edge_drop_radius: iridescent clouds, the user
// 2026-12-16): its phases from the edge's droplet size to the core's (count of them, at most MaxSizes), and its depth
// (rainbow/cloud_depth.h, render space). Copied; the views' and the depth's arrays stay the caller's, as for set().
// count 0 takes them away.
constexpr int MaxSizes = 16;
void setSizes(const void* shader, const ::rainbow::View* views, int count, const ::rainbow::CloudDepth& depth);
// The phase at a point p (render space): a cloud's for its droplets there, else given (what of() gave).
const ::rainbow::View* at(const void* shader, const ::rainbow::View* given, const float p[3]);

// A rain volume drawn as an overlay (rainbow/rain_overlay.h: Infinite Depth or Hide Drops): its curtain and phase under
// its address (curtain nullptr: none). Kept as set, copies, the view's arrays the caller's as for set().
void setOverlay(const void* shader, const ::rainbow::Curtain* curtain, const ::rainbow::View* view);
// Every overlay's light along a ray (o, d unit) before tHit, added to out (rgb). false where there are none. sky: the
// ray met nothing (an infinite curtain lights no other ray: rain_overlay.h).
bool addOverlays(const float o[3], const float d[3], float tHit, bool sky, float out[3]);

}  // namespace modo_rainbow
}  // namespace shading
}  // namespace moonray
