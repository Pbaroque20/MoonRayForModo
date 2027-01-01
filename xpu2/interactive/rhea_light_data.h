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

// A box round something that moved: where it is, or where it was (Settings::bounds). Its least past its most: nothing is in it.
struct Bounds {
    float lo[3] = {0, 0, 0}, hi[3] = {0, 0, 0};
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
// Of a view from where the camera stays while things are pulled (rhea/DESIGN.md 73): the ways its light comes along are to be kept (Trails); what it showed
// last is there, and stays unless what moved comes by one of them; it is one of the grid's.
constexpr unsigned Leaves = 1u << 16, MayStay = 1u << 17, OfGrid = 1u << 18;

// A way that some of a point's light came along before anything moved: from where, to where, what it met there (~0u: nothing, and to is which way), how that
// faces, and whether light falls on it that it shows (a mirror and glass show none).
struct Leg {
    float from[3] = {0, 0, 0};
    unsigned geom = ~0u;
    float to[3] = {0, 0, 0};
    unsigned next = 0;  // the point's leg before it, counted from one (0: it is the first)
    float n[3] = {0, 0, 0};
    float lit = 0;  // how much light that is (1e-20: not known); less than nothing: and lamps show in it
};
static_assert(sizeof(Leg) == 48);
struct Trails {
    unsigned* last = nullptr;  // each point's last leg, counted from one (0: none are kept of it): the picture's pixels, and after those the grid's points as they are asked for
    Leg* legs = nullptr;
    unsigned* used = nullptr;  // how many there are, and room for how many
    unsigned most = 0;
    unsigned wide = 0, first = 0;  // pixels a row, and how many in all
};

// A point shaded.
struct Lit {
    float point[3] = {0, 0, 0};
    unsigned geom = ~0u;  // ~0u: nothing met; NoRay (rhea_light_core.h): the camera has no ray there
    float normal[3] = {0, 0, 0}, backX = 0;  // back: its mirror direction about the face itself (ObjectWarp::Node::back)
    float lit[3] = {0, 0, 0}, conf = 0;     // the light the store gives it
    float fit[3] = {0, 0, 0}, learned = 0;  // the estimated light, or its object's by the way it faces; or what stood there (Stood)
    float mul[3] = {0, 0, 0}, rough = 0;    // its diffuse colour (by its presence)
    float add[3] = {0, 0, 0};               // its glow, its narrow reflections, what is seen through it
    unsigned flags = 0;
    float wide[3] = {0, 0, 0}, backY = 0;   // the light its broad reflections gather
    float tint[3] = {0, 0, 0}, backZ = 0;   // and how much of it they give back
};
constexpr unsigned Seen = 1u, Found = 2u, Guessed = 4u;
constexpr unsigned Stood = 8u;    // in the estimate's place (or, of one that is estimated, in the store's) the light it had before something moved, which changed
                                  // that alone of what is seen here
constexpr unsigned Undone = 16u;  // its material is one the card does not read: the CPU's to shade
constexpr unsigned Kept = 32u;    // its light is the one that stood before lamps were changed, and what they changed of it
constexpr unsigned Touched = 64u;   // something that moved may have changed what is seen here (Settings::bounds): without this, nothing did,
constexpr unsigned Mirrors = 128u;  // and this: in a reflection, or through glass, on whose way it is or was
constexpr unsigned RaysShift = 8u, MatterShift = 16u, ShadowShift = 24u;  // what it took: rays (RaysBits), materials read (MatterBits), shadow rays (8 bits)
constexpr unsigned RaysBits = 127u, MatterBits = 127u;
constexpr unsigned Moving = 1u << 23;  // what is seen here in a mirror or through glass is a thing that moved
constexpr unsigned Same = ~0u;       // (all of the flags) it stays as it was (MayStay): nothing else is said of it
constexpr unsigned Near = 1u << 15;  // something that moved may stand between what is seen here and a lamp, or stood: its shadow may be narrow
// (Both compilers lay these out alike: each goes over the bus as it lies.)
static_assert(sizeof(Lit) == 128 && sizeof(Ask) == 12 && sizeof(Soft) == 36);

// What a ray through a raster place meets and no more (a launch of an outline's rays, Launch::met).
struct Met {
    unsigned obj = 0;  // its object plus one, 0: nothing; NoRay
    float w = 0, n[3] = {0, 0, 0};  // its lifted depth, and the way its face looks, toward the camera, one long
};
static_assert(sizeof(Met) == 20);

}  // namespace xpu2::interactive::rhealight
