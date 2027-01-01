// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A view drawn by Rhea on the graphics card from its points' light on (async_step.cu; rhea/DESIGN.md 71): what the two sides hand each
// other. The light itself stays a launch of its own (async_rhea.cu). What lies between two of these launches, and after the last, was the
// processor's (rhea/object_warp.h, lightGrid, ringTogether, coverEdges): the grid's nodes of the points shaded, the smoothing of
// their broad reflections, which cells take a ray a pixel, the picture, its outlines smoothed, and the display's colours.
//
// Plain numbers alone: the host and the card's compiler lay them out alike.
#pragma once
#include "rhea_light_data.h"

namespace xpu2 {
namespace interactive {
namespace step {

struct alignas(16) Four {
    float x = 0, y = 0, z = 0, w = 0;
};

// A node of the grid in short (ObjectWarp::Bare).
struct alignas(16) Node {
    float rgb[3] = {0, 0, 0}, conf = 0;    // its colour, and how far it is trusted (0: not)
    float even[3] = {0, 0, 0}, depth = 0;  // the square roots of that colour without its broad reflections, held to white
    float n[3] = {0, 0, 0}, w = -1;        // the way it faces, one long (or none), and its lifted depth
    unsigned obj = 0;                      // its object plus one
    float share = -1;                      // how much of the store's own light it shows (-1: all of it)
    unsigned short rank = 0;               // its material's place among them (ObjectWarp::rankMeshes)
    unsigned char kind = 0;                // 1 a surface, 2 the environment, 3 the camera has no ray there
    unsigned char sure = 0, seen = 0, guessed = 0, pad[2] = {0, 0};
};
static_assert(sizeof(Four) == 16 && sizeof(Node) == 64);

constexpr unsigned NoRay = 0xfffffffeu;  // rhealight::NoRay (Lit::geom, Met::obj)
// A cell of the grid, as the card tells of it: 0 smooth, or past the picture; else its pixels a ray each, and how those are asked for (3 beside what
// the store has not seen, 5 all about it known, 1 neither). Above that, whether the environment shows at one of its corners, and at all four.
constexpr unsigned CellBits = 7u, CellSky = 16u, CellAllSky = 32u;
// The cells whose pixels a ray each, in the order they are asked for: the cell, and its first point's place in the call.
struct Detail {
    unsigned cell = 0, at = 0;
};
// A pixel about a place in another, and what its distance alone costs (ObjectWarp::coverEdges).
struct Beside {
    float far = 0;
    int dx = 0, dy = 0;
};
constexpr int BesideAll = 25, BesideNear = 9, RaysMost = 16, FadeMost = 64;
// A lamp the camera sees before a surface (rhea/lamps_seen.h): the pixels it may cover, and for each its light and how far it is.
struct Lamp {
    unsigned x0 = 0, y0 = 0, x1 = 0, y1 = 0;
    const Four* seen = nullptr;
};
constexpr int GlassSteps = 24;  // (LensView::Steps)

// What the card counts on its way.
struct Counts {
    unsigned unseen = 0;    // the grid's nodes on a surface that the store has not seen
    unsigned undone = 0;    // points whose material the card does not read
    unsigned noRay = 0;     // places the camera has no ray at
    unsigned unknown = 0;   // points the store knows no light of
    unsigned surfaces = 0;  // points on a surface
    unsigned guesses = 0;   // nodes beside what the store has not seen: their estimated light is asked for
    unsigned skyless = 0;   // pixels that see the environment where no corner of their cell does
    unsigned edges = 0;     // pixels on an outline
    unsigned lost = 0;      // an outline's rays that meet a surface no pixel about them shows
    unsigned lostSky = 0;   // and those that meet nothing where none does
    unsigned asked = 0;     // the grid's points shaded again, of a view whose answers are kept (Given::keeps),
    unsigned askedMore = 0; // and the details'
};
// A pixel whose answer is kept (Args::kept): how it was asked for, whether one in so many of its like is asked for again all the same (0: none),
// whether the store knew its light, and that it is one. Settles, in a point asked for: the same as before, its new answer to go half into the old.
constexpr unsigned KeptHow = 0xffffu, KeptAgain = 16u, KeptSeen = 1u << 20, KeptIs = 1u << 21, Settles = 1u << 30;

struct Args {
    // The view, as the light's own launch has it (rhealight::Eye), and its pixels; the grid's nodes and cells.
    float at[3] = {}, past[3] = {}, axes[3][3] = {}, focal[3] = {}, flat = 0;
    int ortho = 0;
    unsigned w = 0, h = 0, step = 0, gw = 0, gh = 0, cw = 0, ch = 0;
    // The rules (ObjectWarp::Options): jump, creaseCos, lightContrast, edgeCrease, edgeContrast.
    float jump = 0, crease = 0, contrast = 0, edgeCrease = 0, edgeContrast = 0;
    int soft = 0;     // the grid's broad reflections are smoothed, and a pixel takes its own from there
    int guesses = 0;  // light is estimated beside what the store has not seen
    int fades = 0, reach = 0;  // what it has seen fades into that: 0: not; over so many nodes to either side
    float fade[FadeMost + 1] = {};
    int rays = 0;  // an outline's pixel
    float px[RaysMost] = {}, py[RaysMost] = {};
    const Beside* beside = nullptr;  // BesideAll for each ray, the nearest first, BesideNear of them next to it
    const unsigned short* ranks = nullptr;  // by object
    unsigned rankCount = 0, rankLast = 0;
    // A lens before the film: its axis's place, a slope's square from the way there, the largest slope of its table, and the table.
    int glass = 0;
    float axis[2] = {}, per[3] = {}, slopeMost = 1, through[GlassSteps + 1][3] = {};
    const Lamp* lamps = nullptr;
    unsigned lampCount = 0;
    // The display's table (display_lut.h).
    const unsigned* table = nullptr;
    unsigned tableSize = 0;
    float tableK = 0, tableStep = 0;  // the places of the lattice one unit of log2(1 + k v) is

    // The card's memory.
    rhealight::Ask* asks = nullptr;        // the points of the next launch
    const rhealight::Lit* lit = nullptr;   // and what came of them
    const rhealight::Met* met = nullptr;
    rhealight::Lit* gridLit = nullptr;     // the grid's points shaded, in the order they were asked for
    Node* nodes = nullptr;
    Four *ways = nullptr, *roughs = nullptr, *broad[2] = {};  // of each node: its mirror direction; its roughness, depth, width, object; the light
    float* fadeAt[2] = {};
    unsigned* list = nullptr;              // the nodes whose light is estimated; the pixels that see the environment alone
    rhealight::Soft* softs = nullptr;
    unsigned char *cells = nullptr, *kinds = nullptr, *nearCells = nullptr;
    unsigned short* cellRanks = nullptr;
    const Detail* details = nullptr;
    const unsigned* behindAt = nullptr;    // a cell's block of the environment's colours, counted from one
    const float* behind = nullptr;         // step x step pixels a block, three floats each
    const float* skies = nullptr;          // the colours of the places in list, three floats each
    Four* bare = nullptr;                  // each pixel's colour and trust, before lamps and a lens (the picture itself where there are none)
    Four* picture = nullptr;
    unsigned* kept = nullptr;              // (of a view whose answers are kept)
    const rhealight::Ask* allAsks = nullptr;  // every point of the view, of which those in asks are shaded
    unsigned turn = 0;
    Four* facing = nullptr;                // what a pixel shows: the way it faces, and its lifted depth (-1: no surface)
    unsigned* shows = nullptr;             // and its object plus one (0: the environment)
    unsigned *edges = nullptr, *lost = nullptr, *lostSky = nullptr;
    Four* mixed = nullptr;                 // an outline pixel's colours added up
    unsigned* drawn = nullptr;             // red, green, blue and 255, rows top to bottom
    float* home = nullptr;                 // five floats a pixel: its colour, its trust, its lifted depth
    Counts* counts = nullptr;
    unsigned pass = 0, count = 0;          // the kernel's own: which pass it is, how many there are
};

}  // namespace step
}  // namespace interactive
}  // namespace xpu2
