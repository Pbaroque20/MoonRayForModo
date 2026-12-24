// SPDX-License-Identifier: Apache-2.0
#include <moonray/rendering/displayfilter/DisplayFilter.isph>

struct VintageFilter {
    int stock;
    float gain,grain;
    unsigned int seed;
    float halation,mix;
    float cells,blend;
    int originX,originY,tapCount;
    int offsets[33];
    float weights[33];
    // The film stock (VintageStocks.h).
    float layers[9];
    float prints[123];
    float densities[123];
    float beside,beyond;
};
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
};
static void haloClear(uniform HaloRows * uniform rows) {
    rows->stamp=0;
    for(uniform int i=0;i<HALO_ROWS;++i)rows->made[i]=0;
}
// Exported so that VintageFilter_ispc_stubs.h has HaloRows, whose memory VintageFilter.cc holds.
export void VintageFilter_haloClear(uniform HaloRows * uniform rows) { haloClear(rows); }
extern "C" uniform HaloRows * uniform VintageFilter_haloRows();

static inline float highlight(const uniform VintageFilter * uniform p,Color v) {
    return max(0.f,(.55f*v.r+.35f*v.g+.10f*v.b)*p->gain-.35f);
}

static inline uniform int reach(const uniform VintageFilter * uniform p,uniform int i) {
    return i<0?-p->offsets[-i]:p->offsets[i];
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
            foreach(c=0 ... 8) {
                float across=0.f;
                for(uniform int i=-taps;i<=taps;++i) {
                    int xx=clamp(x0+c+reach(p,i),0,width-1);
                    across+=p->weights[abs(i)]*highlight(p,InputBuffer_getPixel(input,(unsigned int)xx,(varying unsigned int)row));
                }
                sums[c]=across;
            }
        }
        #pragma ignore warning(perf)
        sum+=p->weights[abs(j)]*sums[column];
    }
    *halo=sum;
    return true;
}

static inline float noise(unsigned int key) {
    key^=key>>16; key*=0x7feb352du; key^=key>>15; key*=0x846ca68bu; key^=key>>16;
    return (float)(key>>8)*(1.f/16777216.f);
}

static inline float tentCDF(float t) {
    float v=max(0.f,1.f-abs(t));
    return select(t<0.f,.5f*v*v,1.f-.5f*v*v);
}

// Integrate a fixed lattice over the pixel footprint. Above 32 cells
// per pixel, group unresolved grains with area-scaled variance.
static inline float filmNoise(int x,int y,uniform float pitch,uniform unsigned int seed) {
    uniform float groupSize=max(1.f,ceil(pitch/32.f));
    uniform float cells=pitch/groupSize;
    float px=(float)x*cells,py=(float)y*cells;
    int ix=(int)floor(px),iy=(int)floor(py);
    float dx=px-(float)ix,dy=py-(float)iy;
    float sum=0.f;
    uniform int n=1+(uniform int)ceil(cells);
    for(uniform int j=0;j<=n;++j){
        float wy=tentCDF(dy+cells-j)-tentCDF(dy-j);
        for(uniform int i=0;i<=n;++i){
            float wx=tentCDF(dx+cells-i)-tentCDF(dx-i);
            unsigned int key=(unsigned int)(ix+i)*0x9e3779b9u+(unsigned int)(iy+j)*0x85ebca6bu+seed;
            sum+=wx*wy*(noise(key)+noise(key+1u)+noise(key+2u)+noise(key+3u)-2.f);
        }
    }
    return sum*(1.7320508f/(groupSize*cells*cells));
}

// Where a layer's exposure lies on its curves: tenths of a decade, 20 at 18% gray.
static inline float exposed(const uniform VintageFilter * uniform p,Color c,uniform int layer){
    uniform int k=3*layer;
    float v=p->layers[k]*c.r+p->layers[k+1]*c.g+p->layers[k+2]*c.b;
    return clamp(20.f+4.342944819f*log(max(1.e-8f,v)/.18f),0.f,40.f);
}

static inline float along(const uniform float * uniform curve,uniform int layer,float u){
    int i=41*layer+min(39,(int)u);
    float a=curve[i],b=curve[i+1];
    return a+(u-floor(min(39.f,u)))*(b-a);
}

static inline float printed(const uniform VintageFilter * uniform p,uniform int layer,float u,float g){
    float d=along(p->prints,layer,clamp(u,0.f,40.f));
    return clamp(d+g*sqrt(max(0.f,d*(1.f-d))),0.f,1.f);
}

// The three layers of a Kodak stock. Each one's development holds back the others' (interimage): by what they would have
// developed at its own exposure less what they did, so that a grey is as Kodak measured it and a colour is kept apart
// from the grey, as in film. develop() in stocks.py is the same in Python.
static inline Color measured(const uniform VintageFilter * uniform p,Color c,float g){
    float r=exposed(p,c,0),v=exposed(p,c,1),b=exposed(p,c,2);
    const uniform float * uniform d=p->densities;
    uniform float beside=10.f*p->beside,beyond=10.f*p->beyond;
    float r1=r+beside*(along(d,1,r)-along(d,1,v))+beyond*(along(d,2,r)-along(d,2,b));
    float v1=v+beside*(along(d,0,v)-along(d,0,r)+along(d,2,v)-along(d,2,b));
    float b1=b+beside*(along(d,1,b)-along(d,1,v))+beyond*(along(d,0,b)-along(d,0,r));
    return Color_ctor(printed(p,0,r1,g),printed(p,1,v1,g),printed(p,2,b1,g));
}

static inline float response(float v,float grain) {
    // A soft toe and a shoulder, anchored around 18% scene gray.
    float t=pow(clamp(v,0.f,1.e8f)*1.28f,1.18f);
    float d=t/(1.f+t);
    return clamp(d+grain*sqrt(d*(1.f-d)),0.f,1.f);
}

static void develop(const uniform DisplayFilter * uniform obj,
                    const uniform InputBuffer * const uniform * const uniform inputs,
                    const varying DisplayFilterState * const uniform state,
                    varying Color * uniform result) {
    const uniform VintageFilter * uniform p=DISPLAYFILTER_GET_ISPC_CPTR(VintageFilter,obj);
    unsigned int x=state->mOutputPixelX,y=state->mOutputPixelY;
    Color src=InputBuffer_getPixel(inputs[0],x,y);
    if(p->stock==0 || p->mix==0.f){*result=src;return;}
    Color latent=src*p->gain;
    if(p->halation>0.f) {
        // Gaussian return from the backing, applied before the stock curve.
        // The driver supplies the halo of pixels around each tile.
        float halo=0.f;
        if(!haloFromRows(p,inputs[0],state,&halo)) {
            uniform int taps=p->tapCount;
            for(uniform int j=-taps;j<=taps;++j)for(uniform int i=-taps;i<=taps;++i) {
                uniform float k=p->weights[abs(i)]*p->weights[abs(j)];
                int xx=clamp((int)x+reach(p,i),0,(int)state->mImageWidth-1);
                int yy=clamp((int)y+reach(p,j),0,(int)state->mImageHeight-1);
                halo+=k*highlight(p,InputBuffer_getPixel(inputs[0],(unsigned int)xx,(unsigned int)yy));
            }
        }
        latent=latent+Color_ctor(1.f,.24f,.06f)*(p->halation*halo);
    }
    float g=0.f;
    if(p->grain>0.f){
        int gx=(int)x+p->originX,gy=(int)y+p->originY;
        g=filmNoise(gx,gy,p->cells,p->seed);
        if(p->blend>0.f){
            uniform float b=p->blend;
            uniform float a=1.f-b;
            float nextGrain=filmNoise(gx,gy,p->cells,p->seed+0x6d2b79f5u);
            g=(a*g+b*nextGrain)/sqrt(a*a+b*b);
        }
        g*=p->grain;
    }
    Color film;
    if(p->stock>=3) {
        film=measured(p,latent,g);
    } else if(p->stock==2) {
        film=Color_ctor(response(.27f*latent.r+.62f*latent.g+.11f*latent.b,g));
    } else {
        film=Color_ctor(response(latent.r*1.065f,g),response(latent.g,g),response(latent.b*.90f,g));
    }
    *result=lerp(src,film,p->mix);
}

DEFINE_DISPLAY_FILTER(VintageFilter,develop)
