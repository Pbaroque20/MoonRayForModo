// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A view drawn by Rhea on the graphics card, whole (rhea/DESIGN.md 71): the light's launches (GpuLane::rheaLaunch) and, between them, the kernels of
// async_step.cu, on what those leave on the card. The processor is given the cells once, makes the list of the details in the order of their
// materials and the environment behind the picture while the card is at the light, and gets the picture ready to draw.
//
// Of one lane, and kept by it: its buffers stay from view to view, grown where one needs more.
#pragma once
#include "async_gpu.h"
#include "step_given.h"

namespace xpu2::interactive::async {

class StepCard {
public:
    explicit StepCard(GpuLane& l) : lane(l) {}
    // The lane's own.
    static StepCard& of(GpuLane& lane) {
        if (!lane.step_) lane.step_ = std::make_shared<StepCard>(lane);
        return *static_cast<StepCard*>(lane.step_.get());
    }

    // Its kernels, made by the graphics driver the first time a machine has them (half a second): with the lane, not with the first drag.
    bool ready() {
        if (tried) return kernel[Home] != nullptr;
        tried = true;
        static const char* const names[Kernels] = {"stepAsks", "stepStays", "stepStood", "stepTaken", "stepStand", "stepNodes", "stepBroad", "stepFade", "stepShares", "stepGuessed", "stepColours",
                                                   "stepCells", "stepNear", "stepDetails", "stepSmooth", "stepLay", "stepSkies", "stepOver", "stepOutlines", "stepOutlineAsks",
                                                   "stepOutlined", "stepLostAsks", "stepLost", "stepLostSky", "stepMixedIn", "stepOutlinesIn", "stepWas", "stepSpread", "stepOnto", "stepBentNone",
                                                   "stepBent", "stepBentSaid", "stepPaint", "stepHome"};
        if (lane.options_.stepPtx.empty()) return false;
        const auto began = std::chrono::steady_clock::now();
        if (lane.driver.cuModuleLoadData_p(&module, lane.options_.stepPtx.c_str()) != CUDA_SUCCESS) return module = nullptr, false;
        for (int k = 0; k < Kernels; ++k)
            if (lane.driver.cuModuleGetFunction_p(&kernel[k], module, names[k]) != CUDA_SUCCESS) return kernel[Home] = nullptr, false;
        std::printf("MoonRay XPU2: Rhea: its drags are drawn on the graphics card (program made in %.2f s)\n", std::chrono::duration<double>(std::chrono::steady_clock::now() - began).count());
        std::fflush(stdout);
        return true;
    }
    // The memory of a view of this size with a node at every so many pixels (ObjectWarp::stride), a quarter of a gigabyte at 1920 x 1080: as the
    // mouse goes down, not at the drag's first step, which took 0.2 s more for it.
    void warm(unsigned w, unsigned h, unsigned stride) {
        if (!w || !h || !stride || noRoom || !ready()) return;
        const size_t gw = (w - 1) / stride + 2, gh = (h - 1) / stride + 2;
        // (And for a view with a ray of its own at every fourth pixel and the environment behind half of it, which is most of them.)
        const size_t pixels = size_t(w) * h, points = pixels / 4, sky = pixels / 2 * 3 * sizeof(float), cells = (gw - 1) * (gh - 1);
        fits([&] {
            memoryFor(gw * gh, cells, pixels);
            room(bare, pixels * sizeof(step::Four)), room(clearOn, pixels);
            room(asks, points * sizeof(rhealight::Ask)), room(lit, points * sizeof(rhealight::Lit)), room(list, points * 4), room(behind, sky), room(behindAt, cells * 4);
            room(edgeAsks, points / 2 * sizeof(rhealight::Ask)), room(met, points / 2 * sizeof(rhealight::Met)), room(mixed, points / 8 * sizeof(step::Four));
            room(lost, points / 2 * 4), room(lostSky, points / 2 * 4), room(detailsOn, cells * sizeof(step::Detail));
            lane.ensure(behindHost, sky), lane.ensure(behindAtHost, cells * 4), lane.ensure(detailsHost, cells * sizeof(step::Detail));
            return true;
        });
    }

    // The view drawn; false: not, and the processor draws it (made.why, where it is for a reason of the scene's).
    bool draw(step::Given& g, step::Made& made) {
        bool drawn = false;
        if (noRoom || !fits([&] { return drawn = drawHere(g, made), true; })) {
            made.why = "the graphics card is short of memory", made.never = true;
            return false;
        }
        return drawn;
    }

private:
    // What asks the card for memory; false: it has none, all of this is given back, and the processor draws from here on (a card that is full has
    // no use for a quarter of a gigabyte more, and XPU2's textures do).
    bool noRoom = false;
    template <class F>
    bool fits(const F& f) {
        try {
            return f();
        } catch (const std::runtime_error& e) {
            if (std::string(e.what()).compare(0, 12, "CUDA error 2") != 0 || std::isdigit((unsigned char)(e.what()[12]))) throw;
        }
        noRoom = true, drawnHere = laid_ = false, gridW = keptW = 0, underIs = wasIs = trailsIs = 0;
        for (B* b : buffers()) b->reset();
        lampsAre.clear();
        return false;
    }
    bool drawHere(step::Given& g, step::Made& made) {
        drawnHere = false;
        if (!ready() || !g.job || !g.rules.gw || !g.rules.gh) return false;
        step::Args& a = g.rules;
        const auto lap = [&](const char* what) {
            if (g.lap) g.lap(what);
        };
        const size_t nodes = size_t(a.gw) * a.gh, cells = size_t(a.cw) * a.ch, pixels = size_t(a.w) * a.h, all = size_t(a.step) * a.step;
        memoryFor(nodes, cells, pixels);
        on([&] {
            if (gridW != a.w || gridH != a.h || gridStep != a.step) {  // (the grid's points: the same for every view of this size)
                a.asks = in<rhealight::Ask>(gridAsks);
                run(Asks, nodes, a);
                gridW = a.w, gridH = a.h, gridStep = a.step;
            }
        });
        const bool stands = g.keeps == 2 && keptW == a.w && keptH == a.h && keptStep == a.step;
        keptW = 0;  // (till this one is whole)
        a.trails = trailsFor(g, a, nodes, pixels), trailed = a.trails != 0;
        a.pulled = g.under.number && !g.under.first && g.job->s.lampSeen > 0 ? 1 : 0;
        if (g.keeps || a.trails) room(kept, pixels * 4);
        if (g.under.number) room(touchedOn, pixels), room(ontoOn, pixels * sizeof(step::Four));
        if (a.trails || marked)
            on([&] {
                given(a), a.asks = in<rhealight::Ask>(gridAsks);
                run(Stays, nodes, a);
                marked = a.trails != 0;
            });
        a.turn = ++turn;
        if (!stands) {
            g.turn(a.step);
            if (!light(*g.job, gridAsks, gridLit, nodes, nullptr, false, g.whileGrid)) return false;
        } else {
            // What each node shows now, by rays alone; those that show something else are shaded, and a few more (ObjectWarp::lightKept).
            room(met, nodes * sizeof(rhealight::Met));
            if (!light(*g.job, gridAsks, met, nodes, nullptr, true, {})) return false;
            given(a);
            on([&] {
                clear(counts, sizeof(step::Counts));
                a.met = in<rhealight::Met>(met), a.asks = in<rhealight::Ask>(asks), a.allAsks = in<rhealight::Ask>(gridAsks);
                run(Stood, nodes, a);
                told();
            });
            if (const size_t others = told_->asked) {
                g.turn(a.step);
                if (!light(*g.job, asks, lit, others, nullptr, false, g.whileGrid)) return false;
                on([&] {
                    a.lit = in<rhealight::Lit>(lit), a.count = unsigned(others);
                    run(Taken, others, a);
                });
            } else if (g.whileGrid) g.whileGrid();
        }
        lap("light 1");
        // The grid: its nodes, their broad light smoothed, what they show of it eased into what the store has not seen, and who is beside that.
        given(a);
        std::vector<step::Given::Seen> lamps;
        if (g.lamps) g.lamps(lamps);
        const bool guesses = a.guesses && a.fades;
        on([&] {
            tables(g, a, lamps);
            clear(counts, sizeof(step::Counts));
            run(Nodes, nodes, a);
            for (int k = 0; k < (a.soft ? g.passes : 0); ++k) a.pass = unsigned(k), run(Broad, nodes, a);
            if (a.fades)
                for (unsigned k = 0; k < 2; ++k) a.pass = k, run(Fade, nodes, a);
            a.asks = in<rhealight::Ask>(asks);
            run(Shares, nodes, a);
            if (guesses) told();
        });
        if (guesses && told_->guesses) {
            const size_t count = told_->guesses;
            g.turn(a.step);
            if (!light(*g.job, asks, lit, count, nullptr, false, {})) return false;
            on([&] {
                a.lit = in<rhealight::Lit>(lit), a.count = unsigned(count);
                run(Guessed, count, a);
            });
        }
        on([&] {
            a.pass = a.soft ? unsigned(g.passes) : 0u;
            run(Colours, nodes, a), run(Cells, cells, a), run(Near, cells, a);
            lane.copyOut(cellsHost, cellsOn, cells), lane.copyOut(ranksHost, cellRanks, cells * 2), lane.copyOut(kindsHost, kinds, nodes);
            told();
        });
        if (refused(made)) return false;
        lap("light grid");
        // The details: their list, and the environment's colours where it shows, made while the card is at their light.
        lane.ensure(behindAtHost, cells * 4);
        size_t blocks = 0;
        details.clear();
        const size_t count = g.cells(as<unsigned char>(cellsHost), as<unsigned short>(ranksHost), as<unsigned char>(kindsHost), details, as<unsigned>(behindAtHost), blocks);
        const size_t behindBytes = blocks * all * 3 * sizeof(float);
        if (blocks) lane.ensure(behindHost, behindBytes + behindBytes / 4);
        lane.ensure(detailsHost, std::max<size_t>(1, details.size()) * sizeof(step::Detail));
        std::memcpy(detailsHost->host(), details.data(), details.size() * sizeof(step::Detail));
        room(behindAt, cells * 4), room(behind, std::max<size_t>(16, behindBytes)), room(detailsOn, detailsHost->bytes);
        room(asks, std::max(count, nodes) * sizeof(rhealight::Ask)), room(lit, std::max<size_t>(count, 1) * sizeof(rhealight::Lit));
        room(list, std::max(count, nodes) * 4);
        lap("chosen");
        if (stands) room(allAsks, std::max<size_t>(count, 1) * sizeof(rhealight::Ask)), room(met, std::max<size_t>(count, 1) * sizeof(rhealight::Met));
        given(a);
        a.kept = g.keeps || a.trails ? in<unsigned>(kept) : nullptr, a.touched = g.under.number ? in<unsigned char>(touchedOn) : nullptr;
        on([&] {
            lane.copyIn(behindAt, behindAtHost->host(), cells * 4), lane.copyIn(detailsOn, detailsHost->host(), details.size() * sizeof(step::Detail));
            a.asks = in<rhealight::Ask>(stands ? allAsks : asks), a.count = unsigned(details.size());
            run(Details, details.size() * all, a);
        });
        size_t fresh = count;  // the points of them that are shaded
        if (stands && count) {
            if (!light(*g.job, allAsks, met, count, nullptr, true, {})) return false;
            on([&] {
                a.met = in<rhealight::Met>(met), a.allAsks = in<rhealight::Ask>(allAsks), a.asks = in<rhealight::Ask>(asks), a.kept = in<unsigned>(kept), a.count = unsigned(count);
                run(Stand, count, a);
                told();
            });
            fresh = told_->askedMore;
        }
        const std::function<void()> meanwhile = [&] {
            if (blocks) g.behind(as<float>(behindHost));
        };
        g.turn(1);
        if (!fresh) meanwhile();
        else
            for (size_t at = 0, piece = g.piece ? g.piece : fresh; at < fresh; at += piece) {
                if (at && g.leaves && g.leaves()) {
                    made.left = true, trailsIs = 0;
                    return false;
                }
                if (!light(*g.job, asks, lit, std::min(piece, fresh - at), &softs, false, at ? std::function<void()>() : meanwhile, at)) return false;
            }
        made.details = count, made.stood = (count - fresh) + (stands ? nodes - told_->asked : 0);
        lap("light 2");
        // (The colours without the lamps and the lens, where there are any or the next step goes on from them, apart from the picture itself.)
        // (And its lone pixels in mirrors and behind glass are seen to on the way from one to the other.)
        constexpr bool apart = true;
        room(bare, pixels * sizeof(step::Four)), room(clearOn, pixels);
        a.clear = in<unsigned char>(clearOn);
        a.bare = in<step::Four>(apart ? bare : picture), a.onto = g.under.number ? in<step::Four>(ontoOn) : nullptr;
        on([&] {
            if (blocks) lane.copyIn(behind, behindHost->host(), behindBytes);
            a.lit = in<rhealight::Lit>(lit), a.asks = in<rhealight::Ask>(asks), a.count = unsigned(fresh);
            run(Smooth, pixels, a), run(Lay, fresh, a);
            told();
        });
        if (refused(made)) return false;
        made.stood += told_->still;
        if (const size_t skyless = told_->skyless) {
            lane.ensure(listHost, skyless * 4), lane.ensure(skiesHost, skyless * 12), room(skies, skyless * 12);
            on([&] { lane.copyOut(listHost, list, skyless * 4), wait(); });
            std::vector<float> places(skyless * 2);
            for (size_t k = 0; k < skyless; ++k) places[2 * k] = float(as<unsigned>(listHost)[k] % a.w) + 0.5f, places[2 * k + 1] = float(as<unsigned>(listHost)[k] / a.w) + 0.5f;
            g.skies(places.data(), skyless, as<float>(skiesHost));
            given(a);
            on([&] {
                lane.copyIn(skies, skiesHost->host(), skyless * 12);
                a.count = unsigned(skyless);
                run(Skies, skyless, a);
            });
        }
        on([&] {
            if (apart) run(Over, pixels, a);
            run(Outlines, pixels, a);
            told();
        });
        lap("details");
        if (const size_t edges = told_->edges) {
            if (!outlines(g, a, edges)) return false;
        }
        lap("outlines");
        if (!under(g, a, pixels, made)) return false;
        on([&] {
            if (g.table.size && !g.under.first) {
                run(Paint, pixels, a);
                lane.copyOut(drawnHost, drawn, pixels * 4);
            }
            told();
        });
        lap("painted");
        if (g.keeps) keptW = a.w, keptH = a.h, keptStep = a.step;
        if (a.trails == 1) {
            lane.ensure(usedHost, 4);
            on([&] { lane.copyOut(usedHost, usedOn, 4), wait(); });
            trailsIs = g.under.number, made.legs = *as<unsigned>(usedHost), made.legsMost = trailsAt.most;
        }
        made.counts = *told_, made.drawn = g.table.size && !g.under.first ? as<std::uint8_t>(drawnHost) : nullptr;
        last = a, drawnHere = true;
        return true;
    }

public:
    // The picture drawn last in numbers, for whoever reads it on the processor: its colours (three a pixel), how far each is trusted, and the
    // lifted depth of what it shows (-1: no surface). False: there is none.
    bool home(const std::function<void(const float* five, size_t pixels)>& take) {
        if (!drawnHere) return false;
        const size_t pixels = size_t(last.w) * last.h;
        room(homeOn, pixels * 20), lane.ensure(homeHost, pixels * 20);
        last.home = in<float>(homeOn);
        on([&] {
            run(Home, pixels, last);
            lane.copyOut(homeHost, homeOn, pixels * 20), wait();
        });
        take(as<float>(homeHost), pixels);
        return true;
    }

    // What moved since the lane was told to hold the scene (GpuLane::keepBefore), put where the light's launches and the pictures find it: how many boxes
    // there are round where things are (now), and with those round where they were (all; 0: nothing moved); which: a byte a mesh, as Args::moved.
    // False: it cannot be told.
    bool things(unsigned& now, unsigned& all, std::vector<unsigned char>& which) {
        now = all = 0;
        GpuLane::Moved m;
        if (!ready() || !lane.movedSince(m, rhealight::MovedMost / 2)) return false;
        // (With something bent among them, whose boxes take half the room, the others lie in fewer.)
        if (!m.bent.empty() && m.now.size() > rhealight::MovedMost / 2 - step::BentRuns) lane.movedSince(m, rhealight::MovedMost / 2 - step::BentRuns);
        const unsigned of = unsigned(m.now.size()), bent = m.bent.empty() ? 0u : step::BentRuns;
        now = of + bent, all = 2 * now;
        std::vector<rhealight::Bounds> boxes(all);
        std::copy(m.now.begin(), m.now.end(), boxes.begin()), std::copy(m.was.begin(), m.was.end(), boxes.begin() + of + bent);
        if (!fits([&] { return room(boundsOn, rhealight::MovedMost * sizeof(rhealight::Bounds)), room(movedOn, m.which.size()), room(leastOn, step::BentRuns * 12 * 4), true; })) return false;
        on([&] {
            lane.copyIn(movedOn, m.which.data(), m.which.size());
            if (all) lane.copyIn(boundsOn, boxes.data(), boxes.size() * sizeof(rhealight::Bounds));
            if (!bent) return;
            step::Bent b;
            b.least = in<int>(leastOn), b.boxNow = in<rhealight::Bounds>(boundsOn) + of, b.boxWas = b.boxNow + of + bent;
            run(BentNone, step::BentRuns * 12, b);
            for (const unsigned k : m.bent) {
                // (Fur has no triangles: it lies as far about its skin, which is bent too, as its strands are long.)
                if (const auto& data = lane.plan_->meshes[k].data; data->curveBasis) {
                    for (const auto& rooted : {data, lane.before_.plan->meshes[k].data})
                        if (rooted->rootedBy) b.reach = std::max(b.reach, rooted->rootedBy->reach);
                    continue;
                }
                const mixed::Geometry &is = lane.geometryHost_[k], &was = lane.before_.meshes[k];
                b.now = &is.vertices->x, b.was = &was.vertices->x, b.triangles = &is.triangles->a, b.count = is.triangleCount;
                run(Bent, std::min(b.count, step::BentThreads), b);
            }
            run(BentSaid, step::BentRuns * 2, b);
        });
        meshes_ = unsigned(m.which.size());
        lane.things_ = {boundsOn->pointer, movedOn->pointer, now, all};
        which = std::move(m.which);
        return true;
    }
    // How far each pixel of the last picture is another than the one it was laid on (Args::other); false: it was laid on none.
    bool others(std::vector<std::uint8_t>& to) {
        if (!laid_) return false;
        const size_t pixels = size_t(last.w) * last.h;
        lane.ensure(otherHost, pixels);
        on([&] { lane.copyOut(otherHost, otherOn, pixels), wait(); });
        to.assign(as<std::uint8_t>(otherHost), as<std::uint8_t>(otherHost) + pixels);
        return true;
    }
    // The picture under the last ones let go of, and the scene it was of.
    void letUnder() {
        underIs = wasIs = trailsIs = 0, laid_ = false, meshes_ = 0;
        lane.letBefore();
    }

    // The picture on the screen put under the view that is kept (Under::number), where that was drawn without it, or it is another by now. False: that view
    // is not there any more.
    bool putUnder(const float* rgba, std::uint64_t number, unsigned w, unsigned h) {
        if (!rgba || !number || wasIs != number || underW != w || underH != h || !underOn) return false;
        on([&] { wait(); });  // (the one before it has gone)
        fillUnder(rgba, w, h);
        on([&] { lane.copyIn(underOn, underHost->host(), size_t(w) * h * 12); });
        underIs = number;
        return true;
    }

private:
    void fillUnder(const float* rgba, unsigned w, unsigned h) {
        lane.ensure(underHost, size_t(w) * h * 12);
        float* to = as<float>(underHost);
        const auto row = [&](size_t y) {
            for (size_t i = y * w; i < (y + 1) * w; ++i)
                for (int c = 0; c < 3; ++c) to[3 * i + c] = std::isfinite(rgba[4 * i + c]) ? rgba[4 * i + c] : 0.0f;
        };
        if (lane.rheaFills) lane.rheaFills(h, row);
        else
            for (size_t y = 0; y < h; ++y) row(y);
    }
    // Whether the view's points leave the ways their light came along (1: the one before anything moves), or stay by them (2: the next ones); 0: neither.
    int trailsFor(const step::Given& g, const step::Args& a, size_t nodes, size_t pixels) {
        if (!g.under.number && !g.keeps) return 0;  // (any other picture: the ways kept of an earlier view are none of its, and stay)
        if (!g.trails || !g.under.number || g.keeps || !g.job->here || !g.job->s.tolds) return trailsIs = 0;
        if (!g.under.first) return trailsIs == g.under.number && trailsAt.wide == a.w && trailsAt.first == pixels ? 2 : 0;
        trailsIs = 0;
        // (The Cobra's view has three a point and a point for every fourth pixel. No more than a quarter of what the card has left: a point whose ways found
        // no room is looked at each time.)
        size_t most = pixels + 4 * nodes, left = 0, all = 0;
        if (const size_t have = legsOn ? legsOn->bytes / sizeof(rhealight::Leg) : 0; have < most && lane.memoryInfo(left, all))
            most = std::max(have, std::min(most, left / 4 / sizeof(rhealight::Leg)));
        if (most < 2 * nodes) return 0;
        try {
            room(lastOn, (pixels + nodes) * 4), room(legsOn, most * sizeof(rhealight::Leg)), room(usedOn, 4);
        } catch (const std::runtime_error&) {
            for (B* b : {&lastOn, &legsOn, &usedOn}) b->reset();
            return 0;
        }
        on([&] { clear(lastOn, (pixels + nodes) * 4), clear(usedOn, 4); });
        trailsAt = {in<unsigned>(lastOn), in<rhealight::Leg>(legsOn), in<unsigned>(usedOn), unsigned(most), a.w, unsigned(pixels)};
        return 1;
    }
    // The view laid on the picture under it (Given::under), or kept as what the next ones are told by; where that is not there, as it is.
    bool under(step::Given& g, step::Args& a, size_t pixels, step::Made& made) {
        laid_ = false;
        if (!g.under.number) return true;
        if (g.under.first) {
            room(wasOn, pixels * 12), room(wasShows, pixels * 4), room(wasFaces, pixels * 4), room(underOn, pixels * 12);
            const bool lies = g.under.rgba && underIs != g.under.number;
            if (lies) fillUnder(g.under.rgba, a.w, a.h);
            const size_t tones = (size_t(g.under.meshes) + 1) * 6 * sizeof(float);
            room(tonesOn, tones);
            if (a.blur > 0) room(wasDeep, pixels * 4), a.wasDeep = in<float>(wasDeep);
            room(wasLampOn, pixels);
            a.was = in<float>(wasOn), a.wasShows = in<unsigned>(wasShows), a.wasFaces = in<unsigned>(wasFaces), a.under = in<float>(underOn);
            a.tones = in<float>(tonesOn), a.meshes = g.under.meshes, a.wasLamp = in<unsigned char>(wasLampOn);
            on([&] {
                if (lies) lane.copyIn(underOn, underHost->host(), pixels * 12);
                clear(tonesOn, tones);
                run(Was, pixels, a);
            });
            underIs = g.under.rgba ? g.under.number : 0, wasIs = g.under.number, underW = a.w, underH = a.h;
            return true;
        }
        if (wasIs != g.under.number || underIs != wasIs || underW != a.w || underH != a.h || !movedOn) return true;
        room(otherOn, pixels);
        a.under = in<float>(underOn), a.was = in<float>(wasOn), a.wasShows = in<unsigned>(wasShows), a.wasFaces = in<unsigned>(wasFaces), a.onto = in<step::Four>(ontoOn);
        a.other = in<unsigned char>(otherOn), a.moved = in<unsigned char>(movedOn), a.meshes = meshes_, a.tones = in<float>(tonesOn);
        a.wasLamp = in<unsigned char>(wasLampOn);
        const bool spreads = a.blur > 0 || a.pulled;
        if (spreads) {
            for (B& b : spreadOn) room(b, pixels * 4);
            a.wasDeep = a.blur > 0 ? in<float>(wasDeep) : nullptr, a.spread[0] = in<float>(spreadOn[0]), a.spread[1] = in<float>(spreadOn[1]);
        }
        on([&] {
            for (a.pass = 0; a.pass < 3 && spreads; ++a.pass) run(Spread, pixels, a);
            run(Onto, pixels, a);
        });
        a.picture = a.onto;  // (what is painted, and what is brought home)
        return laid_ = made.laid = true;
    }
    using B = gpu::B;
    GpuLane& lane;
    enum Kernel { Asks, Stays, Stood, Taken, Stand, Nodes, Broad, Fade, Shares, Guessed, Colours, Cells, Near, Details, Smooth, Lay, Skies, Over, Outlines, OutlineAsks, Outlined, LostAsks, Lost, LostSky,
                  MixedIn, OutlinesIn, Was, Spread, Onto, BentNone, Bent, BentSaid, Paint, Home, Kernels };
    CUmodule module = nullptr;
    CUfunction kernel[Kernels] = {};
    bool tried = false;

    // Everything between two launches of the light goes to the stream those go to (GpuLane::Beside), in turn with them.
    template <class F>
    void on(const F& f) {
        const GpuLane::Beside beside(lane);
        f();
    }
    template <class T>
    void run(Kernel k, size_t threads, const T& a) {
        if (!threads) return;
        constexpr unsigned Block = 256;
        void* given[] = {const_cast<T*>(&a)};
        gpu::launched("Rhea's picture");
        gpu::Driver::check(lane.driver.cuLaunchKernel_p(kernel[k], unsigned((threads + Block - 1) / Block), 1, 1, Block, 1, 1, 0, lane.stream_, given, nullptr));
    }
    std::shared_ptr<gpu::Event> done;
    void wait() {
        if (!done) done = std::make_shared<gpu::Event>(lane.driver);
        gpu::Driver::check(lane.driver.cuEventRecord_p(done->value, lane.stream_));
        while (!done->ready()) std::this_thread::yield();
    }
    // What has been counted so far, here once this is over.
    const step::Counts* told_ = nullptr;
    void told() {
        lane.ensure(countsHost, sizeof(step::Counts));
        lane.copyOut(countsHost, counts, sizeof(step::Counts));
        wait();
        told_ = as<step::Counts>(countsHost);
    }
    bool refused(step::Made& made) const {
        made.why = told_->undone ? "a material the graphics card does not read" : told_->noRay ? "places the camera has no ray at" : nullptr;
        made.never = made.why != nullptr;
        return made.never;
    }
    // at: the first of its points among those there (the details': each goes by its pixel, whatever its place in a launch).
    bool light(const rhealight::Job& job, const B& from, const B& to, size_t count, const B* soft, bool hitsAlone, const std::function<void()>& meanwhile, size_t at = 0) {
        const size_t each = hitsAlone ? sizeof(rhealight::Met) : sizeof(rhealight::Lit);
        const GpuLane::RheaPlace place{from->pointer + at * sizeof(rhealight::Ask), to->pointer + at * each, soft ? (*soft)->pointer : 0, trailed && !hitsAlone ? trailsAt : rhealight::Trails{}};
        return lane.rheaLaunch(job, nullptr, count, hitsAlone, meanwhile, {}, &place) != nullptr;
    }

    bool outlines(step::Given& g, step::Args& a, size_t edges) {
        const size_t rays = edges * size_t(a.rays);
        room(edgeAsks, rays * sizeof(rhealight::Ask)), room(met, rays * sizeof(rhealight::Met)), room(mixed, edges * sizeof(step::Four));
        room(lost, rays * 4), room(lostSky, rays * 4);
        given(a);
        on([&] {
            a.asks = in<rhealight::Ask>(edgeAsks), a.count = unsigned(edges);
            run(OutlineAsks, rays, a);
        });
        if (!light(*g.job, edgeAsks, met, rays, nullptr, true, {})) return false;
        on([&] {
            a.met = in<rhealight::Met>(met);
            run(Outlined, edges, a);
            told();
        });
        size_t others = told_->lost, skyward = told_->lostSky;
        const auto placesOf = [&](size_t count) {
            std::vector<float> places(count * 2);
            for (size_t k = 0; k < count; ++k) {
                const unsigned r = as<unsigned>(listHost)[k], p = as<unsigned>(edgesHost)[r / unsigned(a.rays)], ray = r % unsigned(a.rays);
                places[2 * k] = float(p % a.w) + a.px[ray], places[2 * k + 1] = float(p / a.w) + a.py[ray];
            }
            return places;
        };
        // A few: by the processor, which has nothing else to do now. A launch lasts as long as its longest point's rays, one after another: for
        // fifty of these it took the card 6 ms.
        constexpr size_t Few = 512;
        if (const size_t both = others + skyward; both && others <= Few && g.others) {
            lane.ensure(listHost, both * 4), lane.ensure(edgesHost, edges * 4), lane.ensure(skiesHost, both * 12), room(skies, both * 12), room(lost, both * 4);
            on([&] {
                const auto& d = lane.driver;
                if (others) gpu::Driver::check(d.cuMemcpyDtoHAsync_v2_p(listHost->host(), lost->pointer, others * 4, lane.stream_));
                if (skyward) gpu::Driver::check(d.cuMemcpyDtoHAsync_v2_p(as<unsigned>(listHost) + others, lostSky->pointer, skyward * 4, lane.stream_));
                lane.copyOut(edgesHost, edgesOn, edges * 4), wait();
            });
            const std::vector<float> places = placesOf(both);
            g.others(places.data(), both, as<float>(skiesHost));
            given(a);
            on([&] {
                lane.copyIn(lost, listHost->host(), both * 4), lane.copyIn(skies, skiesHost->host(), both * 12);
                a.count = unsigned(both);
                run(MixedIn, both, a);
            });
            others = skyward = 0;
        }
        if (others) {
            room(asks, others * sizeof(rhealight::Ask)), room(lit, others * sizeof(rhealight::Lit));
            given(a);
            on([&] {
                a.asks = in<rhealight::Ask>(asks), a.count = unsigned(others);
                run(LostAsks, others, a);
            });
            g.turn(1);
            if (!light(*g.job, asks, lit, others, &softs, false, {})) return false;
            on([&] {
                a.lit = in<rhealight::Lit>(lit), a.count = unsigned(others);
                run(Lost, others, a);
            });
        }
        if (skyward) {
            lane.ensure(listHost, skyward * 4), lane.ensure(edgesHost, edges * 4), lane.ensure(skiesHost, skyward * 12), room(skies, skyward * 12);
            on([&] { lane.copyOut(listHost, lostSky, skyward * 4), lane.copyOut(edgesHost, edgesOn, edges * 4), wait(); });
            const std::vector<float> places = placesOf(skyward);
            g.skies(places.data(), skyward, as<float>(skiesHost));
            given(a);
            on([&] {
                lane.copyIn(skies, skiesHost->host(), skyward * 12);
                a.count = unsigned(skyward);
                run(LostSky, skyward, a);
            });
        }
        on([&] {
            a.count = unsigned(edges);
            run(OutlinesIn, edges, a);
        });
        return true;
    }

    // --- The card's memory ---
    B gridAsks, gridLit, nodesOn, ways, roughs, broad[2], fadeAt[2], list, softs, cellsOn, kinds, nearCells, cellRanks, detailsOn, behindAt, behind, skies, asks, lit, edgeAsks, met,
        picture, bare, kept, allAsks, facing, shows, edgesOn, lost, lostSky, mixed, drawn, homeOn, counts, ranks, beside, table, lampsOn;
    B underOn, wasOn, wasShows, wasFaces, touchedOn, ontoOn, otherOn, movedOn, boundsOn, leastOn, lastOn, legsOn, usedOn, tonesOn, clearOn, wasDeep, spreadOn[2], wasLampOn;
    B cellsHost, ranksHost, kindsHost, detailsHost, behindAtHost, behindHost, listHost, edgesHost, skiesHost, countsHost, drawnHost, homeHost, underHost, otherHost, usedHost;
    std::vector<step::Detail> details;
    unsigned gridW = 0, gridH = 0, gridStep = 0;
    unsigned keptW = 0, keptH = 0, keptStep = 0, turn = 0;  // the view whose answers are kept (0: none)
    step::Args last;
    bool drawnHere = false;
    std::uint64_t underIs = 0, wasIs = 0;    // the picture under this one that is on the card, and whose view was drawn for it (0: none)
    unsigned underW = 0, underH = 0, meshes_ = 0;
    bool laid_ = false;
    // The ways that view's light came along, where they were kept; whether the view drawn now has to do with them, and the grid's points say so.
    std::uint64_t trailsIs = 0;
    rhealight::Trails trailsAt;
    bool trailed = false, marked = false;
    std::vector<std::uint16_t> ranksAre;
    std::vector<step::Beside> besideAre;
    std::uint64_t tableIs = 0;
    struct LampOn {
        std::uint64_t key = 0;
        B light;
    };
    std::vector<LampOn> lampsAre;
    std::vector<step::Lamp> lampList;

    template <class T>
    static T* in(const B& b) { return b ? reinterpret_cast<T*>(b->pointer) : nullptr; }
    template <class T>
    static T* as(const B& b) { return static_cast<T*>(b->host()); }
    // Room for so many bytes; a buffer outgrown is let go when the next frame begins, freeing being a wait for every launch.
    void room(B& b, size_t bytes) {
        if (b && b->bytes >= bytes) return;
        if (b) lane.rheaOutgrown_.push_back(std::move(b));
        gpu::Allocating what("Rhea's picture");
        b = lane.device(std::max<size_t>(64, bytes + bytes / 4));
    }
    void clear(const B& b, size_t bytes) { gpu::Driver::check(lane.driver.cuMemsetD8Async_p(b->pointer, 0, bytes, lane.stream_)); }
    void memoryFor(size_t nodes, size_t cells, size_t pixels) {
        if (!gridAsks || gridAsks->bytes < nodes * sizeof(rhealight::Ask)) gridW = 0;
        room(gridAsks, nodes * sizeof(rhealight::Ask)), room(gridLit, nodes * sizeof(rhealight::Lit)), room(nodesOn, nodes * sizeof(step::Node));
        for (B* b : {&ways, &roughs, &broad[0], &broad[1]}) room(*b, nodes * sizeof(step::Four));
        for (B* b : {&fadeAt[0], &fadeAt[1]}) room(*b, nodes * 4);
        room(asks, nodes * sizeof(rhealight::Ask)), room(lit, nodes * sizeof(rhealight::Lit)), room(list, nodes * 4);
        room(softs, nodes * sizeof(rhealight::Soft)), room(kinds, nodes), room(cellsOn, cells), room(nearCells, cells), room(cellRanks, cells * 2);
        room(picture, pixels * sizeof(step::Four)), room(facing, pixels * sizeof(step::Four)), room(shows, pixels * 4), room(edgesOn, pixels * 4), room(drawn, pixels * 4);
        room(counts, sizeof(step::Counts));
        lane.ensure(cellsHost, cells), lane.ensure(ranksHost, cells * 2), lane.ensure(kindsHost, nodes), lane.ensure(drawnHost, pixels * 4);
    }
    std::vector<B*> buffers() {
        return {&gridAsks, &gridLit, &nodesOn, &ways, &roughs, &broad[0], &broad[1], &fadeAt[0], &fadeAt[1], &list, &softs, &cellsOn, &kinds, &nearCells, &cellRanks, &detailsOn, &behindAt, &behind, &skies,
                &asks, &lit, &edgeAsks, &met, &picture, &bare, &kept, &allAsks, &facing, &shows, &edgesOn, &lost, &lostSky, &mixed, &drawn, &homeOn, &counts, &ranks, &beside, &table, &lampsOn,
                &underOn, &wasOn, &wasShows, &wasFaces, &touchedOn, &ontoOn, &otherOn, &movedOn, &boundsOn, &leastOn, &lastOn, &legsOn, &usedOn, &tonesOn, &clearOn, &wasDeep, &spreadOn[0], &spreadOn[1], &wasLampOn};
    }
    // Where all of it lies now.
    void given(step::Args& a) {
        a.gridLit = in<rhealight::Lit>(gridLit), a.nodes = in<step::Node>(nodesOn), a.ways = in<step::Four>(ways), a.roughs = in<step::Four>(roughs);
        for (int k = 0; k < 2; ++k) a.broad[k] = in<step::Four>(broad[k]), a.fadeAt[k] = in<float>(fadeAt[k]);
        a.list = in<unsigned>(list), a.softs = in<rhealight::Soft>(softs), a.cells = in<unsigned char>(cellsOn), a.kinds = in<unsigned char>(kinds);
        a.nearCells = in<unsigned char>(nearCells), a.cellRanks = in<unsigned short>(cellRanks), a.details = in<step::Detail>(detailsOn);
        a.behindAt = in<unsigned>(behindAt), a.behind = in<float>(behind), a.skies = in<float>(skies), a.picture = in<step::Four>(picture);
        a.facing = in<step::Four>(facing), a.shows = in<unsigned>(shows), a.edges = in<unsigned>(edgesOn), a.lost = in<unsigned>(lost), a.lostSky = in<unsigned>(lostSky);
        a.mixed = in<step::Four>(mixed), a.drawn = in<unsigned>(drawn), a.counts = in<step::Counts>(counts);
    }
    // What a view brings with it, each sent where it is another than the card has.
    void tables(const step::Given& g, step::Args& a, const std::vector<step::Given::Seen>& lamps) {
        if (ranksAre != *g.ranks || !ranks) ranksAre = *g.ranks, room(ranks, ranksAre.size() * 2), lane.copyIn(ranks, ranksAre.data(), ranksAre.size() * 2);
        a.ranks = in<unsigned short>(ranks), a.rankCount = unsigned(ranksAre.size());
        const size_t besides = size_t(a.rays) * step::BesideAll;
        if (!beside || besideAre.size() != besides || std::memcmp(besideAre.data(), g.beside, besides * sizeof(step::Beside)))
            besideAre.assign(g.beside, g.beside + besides), room(beside, besides * sizeof(step::Beside)), lane.copyIn(beside, besideAre.data(), besides * sizeof(step::Beside));
        a.beside = in<step::Beside>(beside);
        if (g.table.size) {
            const size_t bytes = size_t(g.table.size) * g.table.size * g.table.size * 4;
            if (tableIs != g.table.number || !table) room(table, bytes), lane.copyIn(table, g.table.colours, bytes), tableIs = g.table.number;
            a.table = in<unsigned>(table), a.tableSize = g.table.size, a.tableK = g.table.k, a.tableStep = g.table.step;
        }
        std::vector<LampOn> now(lamps.size());
        lampList.resize(lamps.size());
        for (size_t k = 0; k < lamps.size(); ++k)
            for (LampOn& o : lampsAre)
                if (o.key && o.key == lamps[k].key) now[k] = std::move(o), o.key = 0;
        for (size_t k = 0; k < lamps.size(); ++k) {
            const step::Lamp& at = lamps[k].at;
            if (!now[k].light) {
                const size_t bytes = size_t(at.x1 - at.x0) * (at.y1 - at.y0) * sizeof(step::Four);
                for (LampOn& o : lampsAre)  // (the room of one that is another now)
                    if (!now[k].light && o.light && o.light->bytes >= bytes) now[k].light = std::move(o.light), o.key = 0;
                room(now[k].light, bytes), lane.copyIn(now[k].light, lamps[k].light, bytes), now[k].key = lamps[k].key;
            }
            lampList[k] = at, lampList[k].seen = in<step::Four>(now[k].light);
        }
        for (LampOn& o : lampsAre)
            if (o.light) lane.rheaOutgrown_.push_back(std::move(o.light));
        lampsAre = std::move(now);
        a.lampCount = unsigned(lampList.size());
        if (a.lampCount) room(lampsOn, lampList.size() * sizeof(step::Lamp)), lane.copyIn(lampsOn, lampList.data(), lampList.size() * sizeof(step::Lamp));
        a.lamps = in<step::Lamp>(lampsOn);
    }
};

}  // namespace xpu2::interactive::async
