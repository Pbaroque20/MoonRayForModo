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
    unsigned char sure = 0, seen = 0, guessed = 0, touched = 0;  // touched: TouchedBits of its light
    unsigned char left = 128;  // how much of its colour what moved has left it, by steps of three parts in a hundred (128: all of it)
    float once[3] = {0, 0, 0}, pad = 0;    // its colour before anything moved, where touched has TouchedStood; else as it is
};
// Whether something that moved may have changed what is seen at a place (1), and by a reflection or through glass (2): rhealight::Touched, Mirrors.
// And whether that may stand, or have stood, before a lamp that shines there (8, rhealight::Near); of a pixel (Args::touched) also whether it is told with it
// what it had before (4, rhealight::Stood).
// Of a pixel drawn between four nodes, whether one of them has 2 or 8: what is narrow may lie between them, and has not been looked for (16).
// What is seen in it, in a mirror or behind glass, is a thing that moved (32, rhealight::Moving).
constexpr unsigned TouchedShift = 6, TouchedBits = 3, TouchedStood = 4, TouchedNear = 8, TouchedMaybe = 16, TouchedMoving = 32;
// With no more nodes than this that what moved may shade, or be seen in, all their cells' pixels are asked for one by one: a wiper's shadow, and its
// reflection in the paint, are narrower than a cell, and fall between the nodes where they lie along them. A large one's shadow is asked for so along its edge.
constexpr unsigned NearMost = 4000;
constexpr float LampHalo = 24.0f;  // about a lamp itself, or its image in a mirror, the picture has its halo as far as this
constexpr int SpreadMost = 24;  // and a thing out of focus is taken to spread over no more pixels than these
static_assert(sizeof(Four) == 16 && sizeof(Node) == 80);

constexpr unsigned NoRay = 0xfffffffeu;  // rhealight::NoRay (Lit::geom, Met::obj)
// A cell of the grid, as the card tells of it: 0 smooth, or past the picture; else its pixels a ray each, and how those are asked for (3 beside what
// the store has not seen, 5 all about it known, 7 where the shadow of something that moved ends or may be, or its reflection, 1 none of these). Above that, whether the environment shows at one of its corners, and at all four.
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
    unsigned others = 0;    // pixels that are to be seen to be another than on the picture they are laid on (Args::under)
    unsigned shifted = 0;   // and those that differ by less than that
    unsigned beside = 0;    // the grid's nodes that what moved may shade, or be seen in (TouchedNear, 2)
    unsigned still = 0;     // the details' points that stayed as they were (Args::trails)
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
    // Depth of field (rhea/DESIGN.md 73): what lies at a lifted depth w is spread over blur x |w - sharp| pixels to every side in the picture under this one
    // (0: none is). wasDeep: each pixel's lifted depth in the view before; spread: two fields, a pixel each (stepSpread).
    float blur = 0, sharp = 0;
    float *wasDeep = nullptr, *spread[2] = {};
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
    // The picture that was on the screen before something in the view was changed, and the view as Rhea drew it then (rhea/DESIGN.md 73): what it
    // draws of it now is laid on that picture where the two of hers differ. Three floats a pixel each; of hers, what a pixel showed, and its
    // facing and depth in one number.
    const float* under = nullptr;
    float* was = nullptr;
    unsigned *wasShows = nullptr, *wasFaces = nullptr;
    float* tones = nullptr;                // an object each (0: the environment): what that picture had of it in all, and what hers had, three floats each
    int trails = 0;                        // 1: its points leave the ways their light came along (rhealight::Trails); 2: those that have stay unless what moved comes by
    const unsigned char* moved = nullptr;  // a mesh each: 0 it stands, 1 it moved, 2 it has another pose
    unsigned meshes = 0;
    unsigned char* touched = nullptr;      // a pixel each: TouchedBits and those after them
    // Lamps were pulled, and no thing (rhea/DESIGN.md 74): a pixel's light may be another anywhere. wasLamp: a pixel each, whether a lamp itself was seen there
    // (1), or near by (2).
    int pulled = 0;
    unsigned char* wasLamp = nullptr;
    unsigned char* clear = nullptr;        // a pixel each: whether its surface has no colour of its own (a mirror, glass): what it shows comes by single rays
    Four* onto = nullptr;                  // (until that is laid: what a pixel had before, where TouchedStood says so)
    unsigned char* other = nullptr;        // a pixel each: 0 it is that picture's, 1 all but, 2 another
};
// How far a pixel may be off the picture it is laid on and count as that: a part in a hundred is not seen.
constexpr float SeenFrom = 0.01f;

// The boxes round a mesh in another pose, of the parts of it that lie otherwise (stepBent): its triangles as they are and as they were, a few runs of
// them in a box each, by threads that take as many one after another.
constexpr unsigned BentRuns = 4, BentThreads = 16384;
struct Bent {
    const float *now = nullptr, *was = nullptr;  // three floats a vertex
    const unsigned* triangles = nullptr;         // three vertices each
    unsigned count = 0;
    float reach = 0;                             // and how far what grows on them stands off them at the most
    int* least = nullptr;                        // twelve numbers a run, in whole numbers that go up as they do: where it is, least and most; where it was
    rhealight::Bounds *boxNow = nullptr, *boxWas = nullptr;
};

}  // namespace step
}  // namespace interactive
}  // namespace xpu2
