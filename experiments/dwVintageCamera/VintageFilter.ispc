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
    float curves[132];
};
export const uniform VintageFilter * uniform
VintageFilter_get(const uniform DisplayFilter * uniform obj) {
    return DISPLAYFILTER_GET_ISPC_CPTR(VintageFilter,obj);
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

static inline float measured(const uniform VintageFilter * uniform p,Color c,
                             uniform int channel,float g){
    uniform int k=3*channel;
    float v=p->curves[k]*c.r+p->curves[k+1]*c.g+p->curves[k+2]*c.b;
    float u=clamp(20.f+4.342944819f*log(max(1.e-8f,v)/.18f),0.f,40.f);
    int i=min(39,(int)u);
    int idx=9+channel*41+i;
    float d=p->curves[idx]+(u-(float)i)*(p->curves[idx+1]-p->curves[idx]);
    return clamp(d+g*sqrt(max(0.f,d*(1.f-d))),0.f,1.f);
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
        uniform int taps=p->tapCount;
        for(uniform int j=-taps;j<=taps;++j)for(uniform int i=-taps;i<=taps;++i) {
            uniform float k=p->weights[abs(i)]*p->weights[abs(j)];
            uniform int ox=i<0?-p->offsets[-i]:p->offsets[i];
            uniform int oy=j<0?-p->offsets[-j]:p->offsets[j];
            int xx=clamp((int)x+ox,0,(int)state->mImageWidth-1);
            int yy=clamp((int)y+oy,0,(int)state->mImageHeight-1);
            Color v=InputBuffer_getPixel(inputs[0],(unsigned int)xx,(unsigned int)yy);
            halo+=k*max(0.f,(.55f*v.r+.35f*v.g+.10f*v.b)*p->gain-.35f);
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
        film=Color_ctor(measured(p,latent,0,g),measured(p,latent,1,g),measured(p,latent,2,g));
    } else if(p->stock==2) {
        film=Color_ctor(response(.27f*latent.r+.62f*latent.g+.11f*latent.b,g));
    } else {
        film=Color_ctor(response(latent.r*1.065f,g),response(latent.g,g),response(latent.b*.90f,g));
    }
    *result=lerp(src,film,p->mix);
}

DEFINE_DISPLAY_FILTER(VintageFilter,develop)
