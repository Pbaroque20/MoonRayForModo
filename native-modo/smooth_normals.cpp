// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// geometry.prepare's smoothing, for the plugin's Python (moonray_modo/rows.py smooth_normals): each polygon corner's
// normal, the polygons about its point joined across the edges where they bend less than their smoothing limit. The
// same steps as geometry.py's (Newell's normal for each polygon, an edge joining exactly two polygons, the sharper of
// their two limits holding between them, each corner the sum of the joined polygons' unscaled normals, made unit), on
// whole meshes, split over the machine's threads, with Python's lock let go: in Python a car's 6 million corners took
// a minute of every first scene written, on one core. Polygons are only ever joined about a point they share, so each
// point is done by itself; sorting all of a mesh's edges to find the pairs, as it first did, took most of its time, on
// one core.
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <thread>
#include <vector>

namespace {

// Runs work(begin, end) over [0, count) in as many pieces as there are threads, joined before it returns; fewer than
// few are done by this thread alone.
template<class Work> void split(long long count, int threads, long long few, Work work) {
    if(threads<=1 || count<few) { work(0LL,count); return; }
    std::vector<std::thread> pool;
    const long long step=(count+threads-1)/threads;
    for(int t=0;t<threads;++t) {
        const long long begin=t*step, end=std::min(count,begin+step);
        if(begin>=end) break;
        pool.emplace_back([=]{work(begin,end);});
    }
    for(auto& thread:pool) thread.join();
}

// A polygon's corner, listed at its point.
struct Corner {
    uint32_t face, at;
};
// One side of a polygon seen from a point: the point at its other end.
struct Side {
    uint32_t other, face;
    bool operator<(const Side& s) const { return other!=s.other ? other<s.other : face<s.face; }
};

uint32_t root(std::vector<uint32_t>& parent, uint32_t at) {
    while(parent[at]!=at) { parent[at]=parent[parent[at]]; at=parent[at]; }
    return at;
}

}  // namespace

// points: 3 floats each (pointCount); corners: each polygon's points in turn (counts gives how many each); limits:
// each polygon's limit as the cosine of its smoothing angle, or null for threshold throughout. out: 3 floats for every
// corner. bend, where given, is set to the most any two polygons sharing an edge bend, in degrees, as geometry.prepare
// works it out for angular tessellation. threads <= 0: all of the machine's. Returns 0, or -1 where a corner names a
// point beyond the points or a polygon's count is below zero.
extern "C" __declspec(dllexport) int MR_smooth_normals(const float* points, long long pointCount, const int32_t* corners,
                                                       const int32_t* counts, long long faceCount, const float* limits,
                                                       double threshold, float* out, double* bend, int threads) {
    if(threads<=0) threads=int(std::max(1u,std::thread::hardware_concurrency()));
    // Where each polygon's corners begin.
    std::vector<long long> start(size_t(faceCount)+1,0);
    for(long long f=0;f<faceCount;++f) {
        if(counts[f]<0) return -1;
        start[size_t(f)+1]=start[size_t(f)]+counts[f];
    }
    const long long cornerCount=start[size_t(faceCount)];
    for(long long c=0;c<cornerCount;++c) if(corners[c]<0 || corners[c]>=pointCount) return -1;
    // Each polygon's normal by Newell's sums (geometry.topology's weighted), and made unit, in doubles.
    std::vector<double> weighted(size_t(faceCount)*3), unit(size_t(faceCount)*3);
    split(faceCount,threads,65536,[&](long long begin,long long end){
        for(long long f=begin;f<end;++f) {
            double n[3]={0,0,0};
            const long long s=start[size_t(f)],k=counts[f];
            for(long long i=0;i<k;++i) {
                const float* p=points+3LL*corners[s+i];
                const float* q=points+3LL*corners[s+(i+1)%k];
                n[0]+=(double(p[1])-q[1])*(double(p[2])+q[2]);
                n[1]+=(double(p[2])-q[2])*(double(p[0])+q[0]);
                n[2]+=(double(p[0])-q[0])*(double(p[1])+q[1]);
            }
            const double length=std::sqrt(n[0]*n[0]+n[1]*n[1]+n[2]*n[2]);
            for(int a=0;a<3;++a) {
                weighted[size_t(f)*3+a]=n[a];
                unit[size_t(f)*3+a]=length>1e-20?n[a]/length:0.0;
            }
        }
    });
    // Each point's corners, in the order of their polygons.
    std::vector<uint32_t> first(size_t(pointCount)+1,0);
    for(long long c=0;c<cornerCount;++c) ++first[size_t(corners[c])+1];
    for(long long p=0;p<pointCount;++p) first[size_t(p)+1]+=first[size_t(p)];
    std::vector<Corner> about(static_cast<size_t>(cornerCount));
    {
        std::vector<uint32_t> next(first.begin(),first.end()-1);
        for(long long f=0;f<faceCount;++f)
            for(long long c=start[size_t(f)];c<start[size_t(f)+1];++c) about[next[size_t(corners[c])]++]={uint32_t(f),uint32_t(c)};
    }
    std::atomic<double> least{1.0};     // the cosine of the most any two polygons sharing an edge bend
    split(pointCount,threads,16384,[&](long long begin,long long end){
        std::vector<Side> sides;
        std::vector<uint32_t> faces,parent;     // the polygons about the point, and which of them are joined
        std::vector<double> sums;
        double sharpest=1.0;
        for(long long p=begin;p<end;++p) {
            const Corner* own=about.data()+first[size_t(p)];
            const size_t count=first[size_t(p)+1]-first[size_t(p)];
            if(!count) continue;
            sides.clear();faces.clear();
            for(size_t i=0;i<count;++i) {
                const uint32_t f=own[i].face;
                const long long s=start[f],k=counts[f],at=own[i].at-s;
                // A polygon passing the point twice has the two corners as one, as geometry.prepare's (point, polygon)
                // keys have them.
                if(faces.empty() || faces.back()!=f) faces.push_back(f);
                // Its side to the next corner, and the one from the corner before, unless that corner is the point too
                // (the side is then listed there).
                sides.push_back({uint32_t(corners[s+(at+1)%k]),f});
                const int32_t before=corners[s+(at+k-1)%k];
                if(before!=p) sides.push_back({uint32_t(before),f});
            }
            std::sort(sides.begin(),sides.end());
            parent.resize(faces.size());
            for(size_t i=0;i<faces.size();++i) parent[i]=uint32_t(i);
            for(size_t i=0;i<sides.size();) {
                size_t j=i;
                while(j<sides.size() && sides[j].other==sides[i].other) ++j;
                // An edge of one polygon, or of more than two, is always sharp.
                if(j-i==2) {
                    const uint32_t a=sides[i].face,b=sides[i+1].face;
                    double dot=0.0;
                    for(int k=0;k<3;++k) dot+=unit[size_t(a)*3+k]*unit[size_t(b)*3+k];
                    dot=std::max(-1.0,std::min(1.0,dot));
                    sharpest=std::min(sharpest,dot);
                    const double limit=limits?std::max(double(limits[a]),double(limits[b])):threshold;
                    if(dot>=limit-1e-10) {
                        uint32_t x=root(parent,uint32_t(std::lower_bound(faces.begin(),faces.end(),a)-faces.begin()));
                        uint32_t y=root(parent,uint32_t(std::lower_bound(faces.begin(),faces.end(),b)-faces.begin()));
                        if(x!=y) { if(x<y) parent[y]=x; else parent[x]=y; }
                    }
                }
                i=j;
            }
            // Each group of joined polygons: the sum of their normals, made unit (geometry.unit: none where it has no
            // length), at each of their corners here.
            sums.assign(faces.size()*3,0.0);
            for(size_t i=0;i<faces.size();++i) {
                double* sum=&sums[size_t(root(parent,uint32_t(i)))*3];
                for(int a=0;a<3;++a) sum[a]+=weighted[size_t(faces[i])*3+a];
            }
            for(size_t i=0,which=0;i<count;++i) {
                if(i && own[i].face!=own[i-1].face) ++which;
                const double* n=&sums[size_t(root(parent,uint32_t(which)))*3];
                const double length=std::sqrt(n[0]*n[0]+n[1]*n[1]+n[2]*n[2]);
                for(int a=0;a<3;++a) out[size_t(own[i].at)*3+a]=length>1e-20?float(n[a]/length):0.0f;
            }
        }
        for(double held=least;sharpest<held && !least.compare_exchange_weak(held,sharpest);) {}
    });
    if(bend) *bend=std::acos(least)*180.0/3.14159265358979323846;
    return 0;
}
