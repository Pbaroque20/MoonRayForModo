// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A view for the graphics card to draw (step_card.h; rhea/DESIGN.md 71), as rhea/object_warp.h hands it over: its rules, and what the processor does
// on the way, most of it while the card is at the light.
#pragma once
#include <cstddef>
#include <cstdint>
#include <functional>
#include <string>
#include <vector>
#include "rhea_light_core.h"
#include "step_abi.h"

namespace xpu2::interactive::step {

static_assert(NoRay == rhealight::NoRay);

struct Given {
    const rhealight::Job* job = nullptr;          // the view's light
    std::function<void(unsigned grain)> turn;     // its settings for a call of points so many pixels apart
    Args rules;                                   // the view and its rules (the card's memory is filled in there)
    int passes = 0;                               // the smoothing's over the grid
    // Its answers are kept for the next step: 1; 2: and those of the step before stand, the camera where it was (ObjectWarp::keepsAnswers).
    int keeps = 0;
    const std::vector<std::uint16_t>* ranks = nullptr;
    const Beside* beside = nullptr;               // BesideAll for each of an outline's rays
    // The display's table, and which one it is; none: the picture stays on the card, in numbers (Made::drawn null).
    struct Table {
        const std::uint8_t* colours = nullptr;
        unsigned size = 0;
        float k = 0, step = 0;
        std::uint64_t number = 0;
    } table;
    // The lamps the camera sees before a surface, asked for once whileGrid is over: their light as the processor has it, and a number of each.
    struct Seen {
        Lamp at;
        const float* light = nullptr;
        std::uint64_t key = 0;
    };
    std::function<void(std::vector<Seen>&)> lamps;
    std::function<void()> whileGrid;
    // The picture that was on the screen before something in the view was changed, for this one to be laid on (rhea/DESIGN.md 73): its four floats a pixel,
    // and a number of it (0: none). first: nothing has changed yet, and this view is what the next ones are told by: it is not painted.
    // rgba: null where that picture comes later (StepCard::putUnder), as of a view drawn long before anything is pulled.
    struct Under {
        const float* rgba = nullptr;
        std::uint64_t number = 0;
        bool first = false;
        unsigned meshes = 0;  // how many the scene has
        float blur = 0, sharp = 0;  // through a lens with depth of field: its radius, and one over the distance it is sharp at
    } under;
    // For a view that nobody waits for (DESIGN.md 75): its details' light in launches of no more than so many points (0: in one), and whether to leave off between
    // two of them (Made::left). One launch of a car's at 3840 x 2160 had the card for 0.4 s, and Modo's own views and the next step with it.
    size_t piece = 0;
    std::function<bool()> leaves;
    bool trails = true;  // and its points are asked for again only where what moved comes by a way that their light came along (rhealight::Trails)
    // The cells as the card found them (step_abi.h CellBits): the details' list in the order they are to be asked for, and how many points that
    // is; and for each cell where the environment shows at a corner its block of colours, counted from one, and how many blocks.
    std::function<size_t(const unsigned char* cells, const unsigned short* ranks, const unsigned char* kinds, std::vector<Detail>& details, unsigned* behindAt, size_t& blocks)> cells;
    std::function<void(float* rgb)> behind;       // those blocks filled, while the card is at the details
    std::function<void(const float* places, size_t count, float* rgb)> skies;  // the environment's colour at raster places (x, y)
    // A few points shaded by the processor, to the colours they have in the picture: at raster places, whatever a ray there meets.
    std::function<void(const float* places, size_t count, float* rgb)> others;
    std::function<void(const char*)> lap;
};
struct Made {
    const std::uint8_t* drawn = nullptr;  // ready to draw, rows top to bottom, there until the next
    Counts counts;
    size_t details = 0, stood = 0;        // the details' points; how many of all points were not shaded again
    unsigned legs = 0, legsMost = 0;      // the ways kept of this view's light (Given::trails), and room for how many
    bool left = false;                     // given up part way (Given::leaves)
    bool laid = false;                    // it is laid on the picture under it
    const char* why = nullptr;            // not drawn: what of it is the processor's
    bool never = false;                   // and will be for as long as the materials are these
};

}  // namespace xpu2::interactive::step
