// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// What goes to Rhea's light on the graphics card and what comes of it (rhea_light_core.h): a point asked for, a point shaded, what a ray
// meets, a node whose smoothed light a pixel takes. Plain numbers, so that a program of the card's that traces nothing reads them as well
// (async_step.cu, a drag's whole picture).
#pragma once

namespace xpu2::interactive::rhealight {

struct Soft {  // a node of the grid whose smoothed broad reflections a pixel takes (ObjectWarp::softAt)
    float w = 0, rough = 0;
    unsigned obj = 0;
    float back[3] = {}, soft[3] = {};
};

// A point asked for: its raster place and how (its phase among sixteen; how many times the rays over a lobe, 1, 2 or 4).
struct Ask {
    float x = 0, y = 0;
    unsigned how = 0;
};
constexpr unsigned PhaseBits = 15u, MoreShift = 4u, MoreBits = 7u;
constexpr unsigned WantGuess = 1u << 8;   // the estimated light too where the store has its own (it is eased into it)
constexpr unsigned GuessOnly = 1u << 9;   // that light alone
constexpr unsigned UseSoft = 1u << 10;    // its broad reflections from the grid's nodes about it, where they have them
constexpr unsigned Sure = 1u << 11;       // the store knows all about it: no rays of its own ahead (ownOf)

// A point shaded.
struct Lit {
    float point[3] = {0, 0, 0};
    unsigned geom = ~0u;  // ~0u: nothing met; NoRay (rhea_light_core.h): the camera has no ray there
    float normal[3] = {0, 0, 0}, backX = 0;  // back: its mirror direction about the face itself (ObjectWarp::Node::back)
    float lit[3] = {0, 0, 0}, conf = 0;     // the light the store gives it
    float fit[3] = {0, 0, 0}, learned = 0;  // the estimated light, or its object's by the way it faces
    float mul[3] = {0, 0, 0}, rough = 0;    // its diffuse colour (by its presence)
    float add[3] = {0, 0, 0};               // its glow, its narrow reflections, what is seen through it
    unsigned flags = 0;
    float wide[3] = {0, 0, 0}, backY = 0;   // the light its broad reflections gather
    float tint[3] = {0, 0, 0}, backZ = 0;   // and how much of it they give back
};
constexpr unsigned Seen = 1u, Found = 2u, Guessed = 4u, HasFit = 8u;
constexpr unsigned Undone = 16u;  // its material is one the card does not read: the CPU's to shade
constexpr unsigned Kept = 32u;    // its light is the one that stood before lamps were changed, and what they changed of it
constexpr unsigned RaysShift = 8u, MatterShift = 16u, ShadowShift = 24u;  // what it took: rays, materials read, shadow rays (8 bits each)
// (Both compilers lay these out alike: each goes over the bus as it lies.)
static_assert(sizeof(Lit) == 128 && sizeof(Ask) == 12 && sizeof(Soft) == 36);

// What a ray through a raster place meets and no more (a launch of an outline's rays, Launch::met).
struct Met {
    unsigned obj = 0;  // its object plus one, 0: nothing; NoRay
    float w = 0, n[3] = {0, 0, 0};  // its lifted depth, and the way its face looks, toward the camera, one long
};
static_assert(sizeof(Met) == 20);

}  // namespace xpu2::interactive::rhealight
