// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Arithmetic on the rows of numbers the adapter hands over (moonray_modo/rows.py), for the plugin's Python: the same
// operations in the same order as its own code, on whole rows at once, so that the numbers come out the same.
#include <cstdint>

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
