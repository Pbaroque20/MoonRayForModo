// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A preview's own picture through a dwVintageFilter's film (film.isph), whole, a row at a time: film_picture.h has the rows
// and the threads. The display filter gathers a tile's neighbours for each of its pixels, 160 a pixel; with the whole
// picture at hand its halation is a pass along the rows and one across them, each adding its neighbours in the filter's own
// order, so that the picture is the filter's to the last bit.
// Pixels are three floats, rows from the bottom; what is read may run on by programCount pixels past a row's end.
#include "film.isph"

static inline FilmColor colors(const uniform float * uniform rgb,int x) {
    FilmColor c;
    aos_to_soa3((uniform float * uniform)rgb+3*extract(x,0),&c.r,&c.g,&c.b);
    return c;
}

// The grain along row y, before its strength.
export void film_grain(const uniform VintageFilter * uniform p,uniform int y,uniform int width,uniform float * uniform to) {
    foreach(x=0 ... width)to[x]=grainAt(p,x,(varying int)y);
}

// What the backing returns of a row's light, and where: the first pixel it returns any of, and the one past the last (none:
// the last before the first).
export void film_highlights(const uniform VintageFilter * uniform p,const uniform float * uniform rgb,uniform int width,
                            uniform float * uniform to,uniform int * uniform first,uniform int * uniform last) {
    int from=width,until=0;
    foreach(x=0 ... width) {
        float v=highlight(p,colors(rgb,x));
        to[x]=v;
        if(v>0.f){from=min(from,x);until=max(until,x+1);}
    }
    *first=reduce_min(from);
    *last=reduce_max(until);
}

// The halation's sums along a row of highlights, for the pixels from first to last; the row goes on by its edges' pixels as
// far as the film reaches.
export void film_along(const uniform VintageFilter * uniform p,const uniform float * uniform row,uniform int first,uniform int last,
                       uniform float * uniform to) {
    uniform int taps=p->tapCount;
    foreach(x=first ... last) {
        float across=0.f;
        for(uniform int i=-taps;i<=taps;++i)across+=p->weights[abs(i)]*row[x+reach(p,i)];
        to[x]=across;
    }
}

// Pixels developed: the halation summed over the rows that have any (their sums and weights, count of them), and the grain
// (null: none).
static inline FilmColor film(const uniform VintageFilter * uniform p,const uniform float * uniform rgb,
                             const uniform float * uniform * uniform rows,const uniform float * uniform weights,uniform int count,
                             const uniform float * uniform grain,int x) {
    float halo=0.f;
    for(uniform int j=0;j<count;++j)halo+=weights[j]*rows[j][x];
    float g=0.f;
    if(grain!=NULL)g=grain[x];
    return developed(p,colors(rgb,x),halo,g);
}

// A row developed, as numbers: three floats a pixel.
export void film_numbers(const uniform VintageFilter * uniform p,const uniform float * uniform rgb,
                         const uniform float * uniform * uniform rows,const uniform float * uniform weights,uniform int count,
                         const uniform float * uniform grain,uniform int width,uniform float * uniform to) {
    foreach(x=0 ... width) {
        FilmColor c=film(p,rgb,rows,weights,count,grain,x);
        uniform int at=extract(x,0);
        if(at+programCount<=width)soa_to_aos3(c.r,c.g,c.b,to+3*at);
        else {
            #pragma ignore warning(perf)
            to[3*x]=c.r;
            #pragma ignore warning(perf)
            to[3*x+1]=c.g;
            #pragma ignore warning(perf)
            to[3*x+2]=c.b;
        }
    }
}

static inline float channel(int c,uniform int at) { return (float)((c>>at)&255); }

// A row developed and drawn through the display's table, a lattice of n by n by n colours (DisplayTable in
// moonlightipr/session/display_lut.h, whose row() this is, for many pixels at once): 8-bit RGBA.
export void film_drawn(const uniform VintageFilter * uniform p,const uniform float * uniform rgb,
                       const uniform float * uniform * uniform rows,const uniform float * uniform weights,uniform int count,
                       const uniform float * uniform grain,uniform int width,
                       const uniform int * uniform table,uniform int n,uniform float k,uniform float step,uniform int * uniform to) {
    uniform float most=n-1;
    foreach(x=0 ... width) {
        FilmColor c=film(p,rgb,rows,weights,count,grain,x);
        // (Negatives and no numbers: black.)
        float r=clamp(log(1.f+k*max(c.r,0.f))*step,0.f,most),g=clamp(log(1.f+k*max(c.g,0.f))*step,0.f,most),
              b=clamp(log(1.f+k*max(c.b,0.f))*step,0.f,most);
        int ri=min((int)r,n-2),gi=min((int)g,n-2),bi=min((int)b,n-2);
        r-=ri;g-=gi;b-=bi;
        // The cell's eight corners, two along red read at a time.
        const uniform int * varying at=table+((bi*n+gi)*n+ri);
        int left[4],right[4];
        for(uniform int i=0;i<4;++i) {
            #pragma ignore warning(perf)
            int64 pair=*((const uniform int64 * varying)(at+(i&1)*n+(i>>1)*n*n));
            left[i]=(int)pair;
            right[i]=(int)(pair>>32);
        }
        int drawn=0xff000000;
        for(uniform int s=0;s<24;s+=8) {
            float edge[4];
            for(uniform int i=0;i<4;++i) {
                float v=channel(left[i],s);
                edge[i]=v+(channel(right[i],s)-v)*r;
            }
            float near=edge[0]+(edge[1]-edge[0])*g,far=edge[2]+(edge[3]-edge[2])*g;
            drawn|=((int)(near+(far-near)*b+.5f))<<s;
        }
        to[x]=drawn;
    }
}
