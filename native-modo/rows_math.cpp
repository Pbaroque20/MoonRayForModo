// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Arithmetic on the rows of numbers the adapter hands over (moonray_modo/rows.py), for the plugin's Python: the same
// operations in the same order as its own code, on whole rows at once, so that the numbers come out the same.
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <system_error>
#include <thread>
#include <vector>
#include "run_mark.h"

// work(from, to) over [0, count), a piece at a time, by up to eight threads, the asking one among them. Of numbers alone: nothing
// of Modo's may be asked on them (crew.h has threads for that).
template <class Work> static void spread(long long count, long long piece, const Work& work) {
    const long long pieces=(count+piece-1)/piece;
    std::atomic<long long> next{0};
    const auto take=[&] {for(long long i;(i=next.fetch_add(1))<pieces;) work(i*piece,std::min(count,(i+1)*piece));};
    std::vector<std::thread> others;
    const long long hands=std::min(pieces,(long long)std::min(8u,std::max(1u,std::thread::hardware_concurrency())));
    try {for(long long i=1;i<hands;++i) others.emplace_back(take);} catch(const std::system_error&) {}      // fewer, then
    take();
    for(std::thread& each:others) each.join();
}

// rdlb.Pieces.write_to: runs of bytes put one after another into the memory a renderer reads. A car's 690 MB held Modo's own
// thread half a second, most of it the memory's pages coming in one at a time.
extern "C" __declspec(dllexport) int MR_join(const void* const* parts, const long long* sizes, long long count, unsigned char* out) {
    std::vector<long long> starts(std::size_t(count)+1,0);
    for(long long i=0;i<count;++i) {if(sizes[i]<0) return -1;starts[std::size_t(i)+1]=starts[std::size_t(i)]+sizes[i];}
    spread(starts.back(),4<<20,[&](long long from,long long to) {
        std::size_t at=std::size_t(std::upper_bound(starts.begin(),starts.end(),from)-starts.begin())-1;
        while(from<to) {
            const long long upto=std::min(to,starts[at+1]);
            if(upto>from) std::memcpy(out+from,static_cast<const unsigned char*>(parts[at])+(from-starts[at]),std::size_t(upto-from));
            from=std::max(from,upto);++at;
        }
    });
    return 0;
}

// coordinates.transform_uv: each corner's UV through a texture layer's UV matrix (a..f), rotation and scale, worked
// in doubles as Python works them and kept as 32-bit floats as the scene file keeps them. m: a, b, c, d, e, f,
// cos(rotation), sin(rotation), scale x, scale y.
extern "C" __declspec(dllexport) int MR_uv_transform(const float* in, float* out, long long count, const double* m) {
    const double a=m[0],b=m[1],c=m[2],d=m[3],e=m[4],f=m[5],cosine=m[6],sine=m[7],sx=m[8],sy=m[9];
    for(long long i=0;i<count;++i) {
        const double u=in[2*i],v=in[2*i+1];
        const double x=a*u+b*v+c,y=d*u+e*v+f;
        out[2*i]=float((x*cosine-y*sine)*sx);
        out[2*i+1]=float((x*sine+y*cosine)*sy);
    }
    return 0;
}

// rdlb.int_list's numbers: each value (0 <= value < 2^27) as scene_rdl2's zigzag variable-length number in a fixed
// four bytes, seven bits to a byte, low first, the top bit of the first three set. -1 where a value is out of range.
extern "C" __declspec(dllexport) int MR_zigzag4(const int32_t* in, unsigned char* out, long long count) {
    for(long long i=0;i<count;++i) {
        if(in[i]<0 || in[i]>=(1<<27)) return -1;
        const uint32_t z=uint32_t(in[i])<<1;
        out[4*i]=(unsigned char)((z&0x7f)|0x80);
        out[4*i+1]=(unsigned char)(((z>>7)&0x7f)|0x80);
        out[4*i+2]=(unsigned char)(((z>>14)&0x7f)|0x80);
        out[4*i+3]=(unsigned char)((z>>21)&0x7f);
    }
    return 0;
}

// moonlightipr_scene._by_corner and simplify._gather: each of count items (width bytes each) picked from rows by
// place, written one after another. Done here, Python's lock is let go meanwhile: joined in Python, a car's meshes held
// Modo's own thread for seconds at a time. -1 where a place is beyond the rows (rows: how many there are).
extern "C" __declspec(dllexport) int MR_gather(const unsigned char* in, long long rows, long long width, const uint32_t* places,
                                               long long count, unsigned char* out) {
    for(long long i=0;i<count;++i) {
        const uint32_t at=places[i];
        if((long long)at>=rows) return -1;
        const unsigned char* from=in+(long long)at*width;
        unsigned char* to=out+i*width;
        for(long long k=0;k<width;++k) to[k]=from[k];
    }
    return 0;
}

// Whether every one of count 32-bit floats is finite (1) or not (0): the sums Python made to tell, over a car's meshes'
// numbers, held Modo's thread as long.
extern "C" __declspec(dllexport) int MR_finite(const float* in, long long count) {
    for(long long i=0;i<count;++i) {
        const uint32_t bits=*reinterpret_cast<const uint32_t*>(in+i);
        if((bits&0x7f800000u)==0x7f800000u) return 0;
    }
    return 1;
}

// rows.repaired_normals: whether every one of count normals is a number and none is of no length (1), or not (0). Python copied
// them all to look for one, and asked for the rest beside.
extern "C" __declspec(dllexport) int MR_sound_normals(const float* in, long long count) {
    const uint32_t* bits=reinterpret_cast<const uint32_t*>(in);
    for(long long i=0;i<count;++i) {
        const uint32_t x=bits[3*i],y=bits[3*i+1],z=bits[3*i+2];
        if(!(x|y|z)) return 0;
        if((x&0x7f800000u)==0x7f800000u || (y&0x7f800000u)==0x7f800000u || (z&0x7f800000u)==0x7f800000u) return 0;
    }
    return 1;
}

// The largest of count whole numbers (0 where there are none): the corners' check against the points, which Python's
// max over a car's mesh made in one call, its lock held.
extern "C" __declspec(dllexport) long long MR_most(const uint32_t* in, long long count) {
    uint32_t most=0;
    for(long long i=0;i<count;++i) if(in[i]>most) most=in[i];
    return (long long)most;
}

// The least of count signed whole numbers (0 where there are none): a mesh's faces' corner counts checked to be at least
// three, which Python's min over a car's meshes made in seconds of a Rhizome export, its lock held.
extern "C" __declspec(dllexport) long long MR_least(const int32_t* in, long long count) {
    if(count<=0) return 0;
    int32_t least=in[0];
    for(long long i=1;i<count;++i) if(in[i]<least) least=in[i];
    return (long long)least;
}

// 0, 1, 2 ... count - 1: a triangle mesh's corners as its triangles' corners, made by Python one number at a time.
extern "C" __declspec(dllexport) int MR_iota(uint32_t* out, long long count) {
    for(long long i=0;i<count;++i) out[i]=uint32_t(i);
    return 0;
}

// host's whole-mesh UVs for a texture some of a mesh's materials have: each corner's values (width floats) kept where its
// polygon's material has the texture (keep[polygon] != 0) and 0 where it has not, as the polygon-at-a-time reading gave
// them. counts: each polygon's corners. Python's loop over a car's corners took seconds. -1 where the counts run past
// the values (total: how many corners the values hold).
extern "C" __declspec(dllexport) int MR_mask_corners(const float* in, long long width, const int32_t* counts, long long faces,
                                                     const unsigned char* keep, float* out, long long total) {
    long long at=0;
    for(long long f=0;f<faces;++f) {
        const long long n=counts[f];
        if(n<0 || at+n>total) return -1;
        const float* from=in+at*width;
        float* to=out+at*width;
        if(keep[f]) for(long long k=0;k<n*width;++k) to[k]=from[k];
        else for(long long k=0;k<n*width;++k) to[k]=0.0f;
        at+=n;
    }
    return at==total?0:-1;
}

// evaluated._first_uvs: for each polygon whether any of its corners has a UV (width numbers a corner, 0 where a map has none),
// 1 or 0 in out. Told by the bytes, as Python told it a polygon at a time: 2 s of a car's reading, its lock held. counts: each
// polygon's corners. Returns how many have one, or -1 where the counts are not the values' (total: how many corners they hold).
extern "C" __declspec(dllexport) long long MR_worn(const float* in, long long width, const int32_t* counts, long long faces, long long total,
                                                   unsigned char* out) {
    const uint32_t* from=reinterpret_cast<const uint32_t*>(in);
    long long at=0,worn=0;
    for(long long f=0;f<faces;++f) {
        const long long n=counts[f];
        if(n<0 || at+n>total) return -1;
        uint32_t any=0;
        for(long long k=at*width;k<(at+n)*width;++k) any|=from[k];
        out[f]=any?1:0;
        worn+=out[f];
        at+=n;
    }
    return at==total?worn:-1;
}

// host.world_area: a Mesh Light's area where its matrix puts it, as the plugin's Python works it: each point through the
// matrix (rows the basis vectors and the place, a point as a row: p' = x m0 + y m1 + z m2 + m3), each polygon fanned from
// its first corner, each triangle's area half its edges' cross product's length, summed in doubles. Python's loop over
// a Christmas tree's light string (306,176 polygons) held Modo's thread 5.5 s at every whole reading (2026-12-14).
// points: pointCount x 3 floats; corners: each polygon's points, one after another (total of them); counts: each
// polygon's number of corners. Returns 0 with the area in *out, or -1 where a count or a corner is out of range.
extern "C" __declspec(dllexport) int MR_world_area(const float* points, long long pointCount, const int32_t* corners, long long total,
                                                   const int32_t* counts, long long faceCount, const double* m, double* out) {
    double area=0.0;
    long long at=0;
    double a[3], b[3], c[3];
    auto place=[&](int32_t index, double* p) -> bool {
        if(index<0 || (long long)index>=pointCount) return false;
        const float* v=points+(long long)index*3;
        for(int k=0;k<3;++k) p[k]=double(v[0])*m[0+k]+double(v[1])*m[4+k]+double(v[2])*m[8+k]+m[12+k];
        return true;
    };
    for(long long f=0;f<faceCount;++f) {
        const long long n=counts[f];
        if(n<0 || at+n>total) return -1;
        if(n>=3) {
            if(!place(corners[at],a)) return -1;
            if(!place(corners[at+1],c)) return -1;
            for(long long i=1;i+1<n;++i) {
                for(int k=0;k<3;++k) b[k]=c[k];
                if(!place(corners[at+i+1],c)) return -1;
                const double e1[3]={b[0]-a[0],b[1]-a[1],b[2]-a[2]}, e2[3]={c[0]-a[0],c[1]-a[1],c[2]-a[2]};
                const double x=e1[1]*e2[2]-e1[2]*e2[1], y=e1[2]*e2[0]-e1[0]*e2[2], z=e1[0]*e2[1]-e1[1]*e2[0];
                area+=0.5*std::sqrt(x*x+y*y+z*z);
            }
        }
        at+=n;
    }
    *out=area;
    return at==total?0:-1;
}
// moonlightipr_scene.emitter: a mesh light's triangles where its matrix puts them, as MoonLightIPR takes them: each
// polygon fanned from its first corner (as the plugin's Python fans it), each triangle its three corners' world places as
// 32-bit floats (nine to a triangle) in out, and their summed area in *area, worked in doubles as Python works them. The
// Python loop held MoonLightIPR to 50,000 triangles; the Christmas Tree's light string is 612,000 (2026-12-14).
// points, corners, total, counts, faceCount, m: as MR_world_area. room: the floats out can hold. Returns 0 with the
// triangles written in *made, or -1 where a count or a corner is out of range or out is too small.
extern "C" __declspec(dllexport) int MR_world_triangles(const float* points, long long pointCount, const int32_t* corners, long long total,
                                                        const int32_t* counts, long long faceCount, const double* m, float* out,
                                                        long long room, long long* made, double* area) {
    double sum=0.0;
    long long at=0, written=0;
    double a[3], b[3], c[3];
    auto place=[&](int32_t index, double* p) -> bool {
        if(index<0 || (long long)index>=pointCount) return false;
        const float* v=points+(long long)index*3;
        for(int k=0;k<3;++k) p[k]=double(v[0])*m[0+k]+double(v[1])*m[4+k]+double(v[2])*m[8+k]+m[12+k];
        return true;
    };
    for(long long f=0;f<faceCount;++f) {
        const long long n=counts[f];
        if(n<0 || at+n>total) return -1;
        if(n>=3) {
            if(!place(corners[at],a) || !place(corners[at+1],c)) return -1;
            for(long long i=1;i+1<n;++i) {
                for(int k=0;k<3;++k) b[k]=c[k];
                if(!place(corners[at+i+1],c)) return -1;
                if((written+1)*9>room) return -1;
                float* to=out+written*9;
                for(int k=0;k<3;++k) { to[k]=float(a[k]); to[3+k]=float(b[k]); to[6+k]=float(c[k]); }
                const double e1[3]={b[0]-a[0],b[1]-a[1],b[2]-a[2]}, e2[3]={c[0]-a[0],c[1]-a[1],c[2]-a[2]};
                const double x=e1[1]*e2[2]-e1[2]*e2[1], y=e1[2]*e2[0]-e1[0]*e2[2], z=e1[0]*e2[1]-e1[1]*e2[0];
                sum+=0.5*std::sqrt(x*x+y*y+z*z);
                ++written;
            }
        }
        at+=n;
    }
    *made=written;
    *area=sum;
    return at==total?0:-1;
}

// evaluated.flat_normals: whether a mesh's corner normals are only its faces' own, every corner of a face along that face's
// normal (its first three corners' cross product), to a hundredth of a degree or so; the same sums in the same order. Python's
// walk made a list of every face of a car before the first was looked at: 8 s of its reading. 1 where they are, 0 where not,
// -1 where a corner is out of range (then Python's own walk is asked).
extern "C" __declspec(dllexport) int MR_flat_shaded(const float* points, long long pointCount, const int32_t* corners, long long total,
                                                    const int32_t* counts, long long faceCount, const float* normals, long long normalCount) {
    long long at=0;
    for(long long f=0;f<faceCount;++f) {
        const long long n=counts[f];
        if(n<3) return 0;
        if(at+n>total) return -1;
        const float* v[3];
        for(int k=0;k<3;++k) {
            const int32_t i=corners[at+k];
            if(i<0 || (long long)i>=pointCount) return -1;
            v[k]=points+(long long)i*3;
        }
        double e1[3], e2[3];
        for(int k=0;k<3;++k) { e1[k]=double(v[1][k])-double(v[0][k]); e2[k]=double(v[2][k])-double(v[0][k]); }
        const double x=e1[1]*e2[2]-e1[2]*e2[1], y=e1[2]*e2[0]-e1[0]*e2[2], z=e1[0]*e2[1]-e1[1]*e2[0];
        const double length=std::sqrt(x*x+y*y+z*z);
        for(long long c=0;c<n;++c) {
            if(at+c>=normalCount) return 0;
            const float* m=normals+(at+c)*3;
            const double a=m[0], b=m[1], d=m[2];
            if(length>0.0 && std::fabs(x*a+y*b+z*d)<0.9999*length*std::sqrt(a*a+b*b+d*d)) return 0;
        }
        at+=n;
    }
    return at==normalCount?1:0;
}

// A run's mark (run_mark.h), as the mesh reader gives its own.
extern "C" __declspec(dllexport) void MR_mark(const void* data, long long bytes, unsigned long long* mark) {
    markOf(data,size_t(bytes),mark);
}

// The least and the most of each of a row's width numbers over all rows (out: width of the one, then width of the other),
// as Python's min and max give them. moonlightipr_detail.extent's walk over a car's points took 0.3 s. -1 without rows.
extern "C" __declspec(dllexport) int MR_bounds(const float* in, long long rows, long long width, double* out) {
    if(rows<1 || width<1) return -1;
    for(long long k=0;k<width;++k) {
        float least=in[k], most=in[k];
        for(long long i=1;i<rows;++i) {
            const float v=in[i*width+k];
            if(v<least) least=v;
            if(v>most) most=v;
        }
        out[k]=double(least); out[width+k]=double(most);
    }
    return 0;
}

// The lengths of a mesh's edges, added up (sum), over faces spread evenly over it, one of every step: each face's corners in turn and back to
// its first, as moonlightipr_detail.extent walks them. Its walk was half of what a car's first writing for realtime took, and held Python's lock.
// Returns how many edges those are, -1 where a corner is of no point.
extern "C" __declspec(dllexport) long long MR_edges(const float* points, long long pointCount, const int32_t* corners, long long cornerCount,
                                                    const int32_t* counts, long long faces, long long step, double* sum) {
    long long at=0, edges=0;
    double total=0.0;
    for(long long f=0;f<faces;++f) {
        const long long n=counts[f];
        if(n<0 || at+n>cornerCount) return -1;
        if(n>0 && f%step==0) {
            for(long long k=0;k<=n;++k) {
                const long long corner=corners[at+(k==n?0:k)], before=corners[at+(k?k-1:0)];
                if(corner<0 || corner>=pointCount) return -1;
                if(!k) continue;
                const float *a=points+3*before, *b=points+3*corner;
                const double x=double(b[0])-double(a[0]), y=double(b[1])-double(a[1]), z=double(b[2])-double(a[2]);
                total+=std::sqrt(x*x+y*y+z*z);
            }
            edges+=n;
        }
        at+=n;
    }
    *sum=total;
    return edges;
}

// Faces by kind (their material's place among the mesh's tags; count of them, each under kinds): table (null for none)
// says which kind each counts as. Gives the kinds that occur in the order they first come (order, room for kinds), each
// face's place in that order (out), and where starts and faces are given (room for kinds + 1, and count), the faces of
// the first kind, then of the second...: starts says where each begins. Returns how many kinds occur, or -1 where a
// number is out of range. Python's walks over the names of a car's 1.5 million faces took half a second of each writing.
extern "C" __declspec(dllexport) long long MR_kinds(const uint32_t* in, long long count, const uint32_t* table, long long kinds,
                                                    uint32_t* out, uint32_t* order, uint32_t* starts, uint32_t* faces) {
    const uint32_t none=0xffffffffu;
    std::vector<uint32_t> place(size_t(kinds>0?kinds:0),none), sizes;
    for(long long i=0;i<count;++i) {
        uint32_t k=in[i];
        if((long long)k>=kinds) return -1;
        if(table) { k=table[k]; if((long long)k>=kinds) return -1; }
        uint32_t& at=place[k];
        if(at==none) { at=uint32_t(sizes.size()); order[at]=k; sizes.push_back(0); }
        ++sizes[at];
        out[i]=at;
    }
    if(starts && faces) {
        uint32_t sum=0;
        std::vector<uint32_t> next(sizes.size());
        for(size_t k=0;k<sizes.size();++k) { starts[k]=next[k]=sum; sum+=sizes[k]; }
        starts[sizes.size()]=sum;
        for(long long i=0;i<count;++i) faces[next[out[i]]++]=uint32_t(i);
    }
    return (long long)sizes.size();
}
