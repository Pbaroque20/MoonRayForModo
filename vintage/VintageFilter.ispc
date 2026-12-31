// SPDX-License-Identifier: Apache-2.0
#include <moonray/rendering/displayfilter/DisplayFilter.isph>
#include "film.isph"

export const uniform VintageFilter * uniform
VintageFilter_get(const uniform DisplayFilter * uniform obj) {
    return DISPLAYFILTER_GET_ISPC_CPTR(VintageFilter,obj);
}

// The halation's sums over a row of the picture, for the eight columns of a tile: a Gaussian's square of neighbours is a
// row's sum taken over rows, and a tile's eight rows share nearly all of theirs. Each thread has its own (VintageFilter.cc).
// They hold for one pass over one tile alone: the driver takes a tile's rows in order, one after another, on one thread,
// so a row that does not follow the last one served begins them again (another tile, or the same one of a newer picture).
#define HALO_ROWS 2048
struct HaloRows {
    int64 filter,input;         // whose sums they are
    int x0,next;                // the tile's first column, and the row that may follow
    int base,stamp;             // the picture's row that is row 0 here, and this pass
    int made[HALO_ROWS];        // the pass a row was summed in
    float sums[HALO_ROWS*8];
    float about[HALO_ROWS+16];  // one row's highlights, from as far before the tile as the film reaches to as far after it
};
static void haloClear(uniform HaloRows * uniform rows) {
    rows->stamp=0;
    for(uniform int i=0;i<HALO_ROWS;++i)rows->made[i]=0;
}
// Exported so that VintageFilter_ispc_stubs.h has HaloRows, whose memory VintageFilter.cc holds.
export void VintageFilter_haloClear(uniform HaloRows * uniform rows) { haloClear(rows); }
extern "C" uniform HaloRows * uniform VintageFilter_haloRows();

static inline FilmColor pixel(const uniform InputBuffer * uniform input,unsigned int x,unsigned int y) {
    Color c=InputBuffer_getPixel(input,x,y);
    FilmColor f={c.r,c.g,c.b};
    return f;
}

// A pixel's halation from its tile's row sums, or false where they cannot be kept (a kernel taller than HALO_ROWS, a row
// of pixels that is no tile's): the square is then summed whole.
static uniform bool haloFromRows(const uniform VintageFilter * uniform p,const uniform InputBuffer * uniform input,
                                 const varying DisplayFilterState * const uniform state,varying float * uniform halo) {
    uniform int x0=(uniform int)extract(state->mOutputPixelX,0),y=(uniform int)extract(state->mOutputPixelY,0);
    uniform int width=(uniform int)extract(state->mImageWidth,0),height=(uniform int)extract(state->mImageHeight,0);
    int column=(int)state->mOutputPixelX-x0;
    if(!all(column>=0 && column<8 && (int)state->mOutputPixelY==y))return false;
    uniform int taps=p->tapCount;
    uniform int radius=p->offsets[taps];
    uniform int base=max(0,y-radius),last=min(height-1,(y|7)+radius);
    if(last-base>=HALO_ROWS)return false;
    uniform HaloRows * uniform rows=VintageFilter_haloRows();
    uniform int64 filter=(uniform int64)p,from=(uniform int64)input;
    if(rows->filter!=filter || rows->input!=from || rows->x0!=x0 || rows->next!=y || (y&7)==0) {
        if(rows->stamp==0x7fffffff)haloClear(rows);
        ++rows->stamp;
        rows->filter=filter;rows->input=from;rows->x0=x0;rows->base=base;
    }
    rows->next=y+1;
    float sum=0.f;
    for(uniform int j=-taps;j<=taps;++j) {
        uniform int row=clamp(y+reach(p,j),0,height-1);
        uniform int kept=row-rows->base;
        uniform float * uniform sums=rows->sums+8*kept;
        if(rows->made[kept]!=rows->stamp) {
            rows->made[kept]=rows->stamp;
            // What the backing returns of each pixel about the tile, once: its eight columns share nearly all of them, and each was worked out
            // for each of them, some 400 a row, 0.31 of the 0.38 s a Full HD picture took (2026-12-31).
            uniform float * uniform about=rows->about;
            float most=0.f;
            foreach(k=0 ... 8+2*radius) {
                int xx=clamp(x0-radius+k,0,width-1);
                float v=highlight(p,pixel(input,(unsigned int)xx,(varying unsigned int)row));
                about[k]=v;
                most=max(most,v);
            }
            for(uniform int c=0;c<8;++c)sums[c]=0.f;
            // (A row with no highlight in reach adds nothing; most have none. Column by column in the order of the taps, as it was summed before.)
            if(reduce_max(most)>0.f)
                for(uniform int i=-taps;i<=taps;++i) {
                    uniform float weight=p->weights[abs(i)];
                    const uniform float * uniform there=about+radius+reach(p,i);
                    for(uniform int c=0;c<8;++c)sums[c]+=weight*there[c];
                }
        }
        #pragma ignore warning(perf)
        sum+=p->weights[abs(j)]*sums[column];
    }
    *halo=sum;
    return true;
}

static void develop(const uniform DisplayFilter * uniform obj,
                    const uniform InputBuffer * const uniform * const uniform inputs,
                    const varying DisplayFilterState * const uniform state,
                    varying Color * uniform result) {
    const uniform VintageFilter * uniform p=DISPLAYFILTER_GET_ISPC_CPTR(VintageFilter,obj);
    unsigned int x=state->mOutputPixelX,y=state->mOutputPixelY;
    FilmColor src=pixel(inputs[0],x,y);
    if(p->stock==0 || p->mix==0.f){*result=Color_ctor(src.r,src.g,src.b);return;}
    float halo=0.f;
    if(p->halation>0.f) {
        // The driver supplies the halo of pixels around each tile.
        if(!haloFromRows(p,inputs[0],state,&halo)) {
            uniform int taps=p->tapCount;
            for(uniform int j=-taps;j<=taps;++j)for(uniform int i=-taps;i<=taps;++i) {
                uniform float k=p->weights[abs(i)]*p->weights[abs(j)];
                int xx=clamp((int)x+reach(p,i),0,(int)state->mImageWidth-1);
                int yy=clamp((int)y+reach(p,j),0,(int)state->mImageHeight-1);
                halo+=k*highlight(p,pixel(inputs[0],(unsigned int)xx,(unsigned int)yy));
            }
        }
    }
    float grain=0.f;
    if(p->grain>0.f)grain=grainAt(p,(int)x,(int)y);
    FilmColor film=developed(p,src,halo,grain);
    *result=Color_ctor(film.r,film.g,film.b);
}

DEFINE_DISPLAY_FILTER(VintageFilter,develop)
