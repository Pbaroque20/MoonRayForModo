// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
#include <moonray/rendering/rndr/TileScheduler.h>
#include <scene_rdl2/render/util/Arena.h>
#include <set>
#include "modo_cpu_tiles.h"
#include "modo_xpu_scheduling.h"
#include "modo_tile_work.h"
#include <vector>
#include <iostream>
#include <stdexcept>
using moonray::rndr::TileScheduler;
void check(bool ok,const char* message){if(!ok)throw std::runtime_error(message);}
void checkPreviewWork() {
    ModoTileWork work;
    work.reset(17, 9);
    ModoTileWork::Snapshot stamps;
    const uint32_t pixel = (8u<<16) | 16u;
    {
        ModoTileWork::Producer producer(work, 16, 8);
        work.submit(pixel);
    }
    // An indirect ray spawns a shadow query before it retires.
    work.submit(pixel);
    work.finish(pixel);
    for (int i=0; i<12; ++i) {
        work.before(stamps);
        work.after(stamps);
        check(!work.ready(stamps,16,8), "Pending lighting exposed by timeout");
        check(work.ready(stamps,15,8), "Adjacent tile stalled");
    }
    work.before(stamps);
    work.finish(pixel);
    work.after(stamps);
    check(!work.ready(stamps,16,8), "Film changed during snapshot");
    work.before(stamps);
    { ModoTileWork::Producer producer(work, 16, 8); }
    work.after(stamps);
    check(!work.ready(stamps,16,8), "Whole pass raced the snapshot");
    work.before(stamps);
    work.after(stamps);
    check(work.drained() && work.ready(stamps,16,8), "Settled tile never released");
    work.submit(pixel);
    work.reset(8, 8);
    check(work.drained(), "Canceled work leaked into next frame");
}
int main() try {
    checkPreviewWork();
    using moonray::rndr::modoGroupedTiles;
    using moonray::rndr::modoWindowsScheduling;
    check(modoWindowsScheduling(nullptr) && modoWindowsScheduling("bad") &&
          modoWindowsScheduling("windows") && !modoWindowsScheduling("linux"), "XPU policy default");
    const bool windows = modoWindowsScheduling(std::getenv("MOONRAY_MODO_XPU_SCHEDULING"));
    check(modoGroupedTiles(false) && modoGroupedTiles(true)==windows, "Wrong native schedule");
    std::cout << "XPU scheduling: " << (windows ? "Windows" : "Linux") << '\n';
    scene_rdl2::util::Ref<scene_rdl2::alloc::ArenaBlockPool> pool=scene_rdl2::util::alignedMallocCtorArgs<scene_rdl2::alloc::ArenaBlockPool>(CACHE_LINE_SIZE);
    scene_rdl2::alloc::Arena arena;arena.init(pool.get());
    unsigned cases=0;
    std::vector<std::vector<uint32_t>> nativeOrders;
    _putenv_s("MOONRAY_MODO_BUCKET_SIZE","0");
    check(modoBucketSize(240,240)==32,"Tiny preview size");
    check(modoBucketSize(256,384)==64,"Small preview size");
    check(modoBucketSize(512,960)==128,"Medium preview size");
    check(modoBucketSize(1024,2048)==256,"Large render size");
    for(const char* setting:{"0","32","64","128","256"}) {
    _putenv_s("MOONRAY_MODO_BUCKET_SIZE",setting);
    size_t region=0;
    for(unsigned mode=0;mode<TileScheduler::NUM_TILE_SCHEDULER_TYPES;++mode)
    for(auto view:std::vector<scene_rdl2::math::Viewport>{{0,0,0,0},{0,0,255,255},{0,0,383,383},{0,0,511,511},{0,0,1023,1023},{0,0,519,280},{13,17,788,517},{259,270,802,602}}) {
        unsigned width=view.mMaxX+1,height=view.mMaxY+1;
        moonray::rndr::FrameState frame{};
        frame.mWidth=width;
        frame.mHeight=height;
        frame.mViewport=view;
        const auto type=static_cast<TileScheduler::Type>(mode);
        const unsigned side=modoBucketSize(width,height);
        for (bool xpu : {true, false}) {
            const bool grouped = modoGroupedTiles(xpu);
            auto scheduler=grouped ? moonray::rndr::modoCpuScheduler(type,frame) : TileScheduler::create(type);
            scheduler->generateTiles(&arena,width,height,view);
            if (!grouped) {
                const auto* indices=scheduler->getTileIndices();
                std::vector<uint32_t> current(indices, indices+scheduler->getTiles().size());
                if (*setting=='0') nativeOrders.push_back(current);
                check(current==nativeOrders.at(region++),"Bucket size changed native traversal");
            }
            std::set<std::pair<unsigned,unsigned>> completed;
            std::pair<unsigned,unsigned> previous{~0u,~0u};
            std::vector<unsigned> coverage(width*height,0);
            for(const auto& tile:scheduler->getTiles()) {
                check(tile.mMaxX-tile.mMinX<=8 && tile.mMaxY-tile.mMinY<=8,"Changed native tile size");
                auto bucket=std::make_pair(tile.mMinX/side,tile.mMinY/side);
                if(grouped && bucket!=previous){check(!completed.count(bucket),"Bucket revisited before pass ended");completed.insert(bucket);previous=bucket;}
                for(unsigned y=tile.mMinY;y<tile.mMaxY;++y)for(unsigned x=tile.mMinX;x<tile.mMaxX;++x)++coverage[y*width+x];
            }
            for(unsigned y=0;y<height;++y)for(unsigned x=0;x<width;++x)
                check(coverage[y*width+x]==unsigned(x>=unsigned(view.mMinX)&&y>=unsigned(view.mMinY)),"Missing, duplicate, or outside-region pixel");
            ++cases;
        }
    }
    }
    _putenv_s("MOONRAY_MODO_BUCKET_SIZE","0");
    std::cout<<cases<<" scheduler/region cases passed; traversal checked, grouped buckets contiguous; pixels covered exactly once\n";
    return 0;
} catch(const std::exception& e){std::cerr<<e.what()<<'\n';return 1;}
