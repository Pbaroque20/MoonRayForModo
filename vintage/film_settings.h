// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// What a dwVintageFilter is set to (film.py), and the film's parameters (film.isph) worked out from it for a picture: for the
// display filter (VintageFilter.cc) and for a preview's own pictures (film_picture.h) alike.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <string>
#include <utility>
#include "VintageStocks.h"

struct FilmSettings {
    int stock=1;
    float exposure=0.f,grain=.025f,film_width_mm=0.f,grain_size_um=35.f;
    int grain_motion=0,grain_period=1;
    float halation_um=150.f;
    int seed=17;
    float halation=.12f,mix=1.f;
    double frame=0.;
    // One of them by its name, from text; false: none of that name (or no number).
    bool read(const std::string& name,const std::string& text) {
        char* end=nullptr;
        const double v=std::strtod(text.c_str(),&end);
        if(end==text.c_str() || !std::isfinite(v))return false;
        for(const auto& one:{std::pair<const char*,int*>{"stock",&stock},{"grain_motion",&grain_motion},{"grain_period",&grain_period},{"seed",&seed}})
            if(name==one.first){*one.second=int(std::clamp(v,-2147483648.,2147483647.));return true;}
        for(const auto& one:{std::pair<const char*,float*>{"exposure",&exposure},{"grain",&grain},{"film_width_mm",&film_width_mm},
                             {"grain_size_um",&grain_size_um},{"halation_um",&halation_um},{"halation",&halation},{"mix",&mix}})
            if(name==one.first){*one.second=float(v);return true;}
        if(name=="frame"){frame=v;return true;}
        return false;
    }
};

// Film: film.isph's VintageFilter, as ISPC gives it to C++. gate: the camera's film width (mm) where the filter has none of
// its own; width: the pixels across it; originX and originY: where the picture lies in the camera's (a region, overscan).
// False: no such film stock.
template<class Film>
bool filmParameters(const FilmSettings& s,float gate,int width,int originX,int originY,Film& p) {
    p.stock=s.stock;
    p.gain=std::exp2(std::clamp(s.exposure,-8.f,8.f));
    p.grain=std::clamp(s.grain,0.f,.2f);
    p.seed=s.seed;
    p.halation=std::clamp(s.halation,0.f,1.f);
    p.mix=std::clamp(s.mix,0.f,1.f);
    if(p.stock<0 || p.stock>5)return false;
    if(p.stock>=3){
        const FilmStock& film=stocks[p.stock-3];
        std::copy_n(film.layers,9,p.layers);
        std::copy_n(film.prints,123,p.prints);
        std::copy_n(film.densities,123,p.densities);
        p.beside=film.beside;
        p.beyond=film.beyond;
    }
    p.originX=originX;
    p.originY=originY;
    if(s.film_width_mm>0)gate=s.film_width_mm;
    if(!(gate>0) || !std::isfinite(gate))gate=36.f;
    const double pitch=1000.*std::clamp(gate,.1f,250.f)/std::max(width,1);
    p.cells=pitch/std::clamp(s.grain_size_um,1.f,500.f);
    const int motion=s.grain_motion;
    const double t=motion?s.frame/std::max(1,s.grain_period):0.;
    const unsigned step=static_cast<unsigned>(static_cast<int64_t>(std::floor(t)));
    p.seed+=step*0x6d2b79f5u;
    p.blend=motion==2?float(t-std::floor(t)):0.f;

    // Integrate the Gaussian over pixel extents. For very wide kernels,
    // group symmetric intervals and sample at their weighted centroids.
    const double sigma=std::clamp(s.halation_um,1.f,1000.f)/pitch;
    const int radius=std::max(1,int(std::ceil(3*sigma)));
    const auto cdf=[&](double x){return .5*std::erf(x/(std::sqrt(2.)*sigma));};
    const double mass=2*cdf(radius+.5);
    p.tapCount=std::min(32,radius);
    p.offsets[0]=0;
    p.weights[0]=2*cdf(.5)/mass;
    for(int i=1;i<=p.tapCount;++i){
        double a=.5+std::floor(double(i-1)*radius/p.tapCount);
        double b=.5+std::floor(double(i)*radius/p.tapCount);
        double w=cdf(b)-cdf(a);
        double mean=w>0?sigma*(std::exp(-.5*a*a/(sigma*sigma))-std::exp(-.5*b*b/(sigma*sigma)))
                         /(std::sqrt(2.*3.141592653589793)*w):a;
        p.offsets[i]=std::clamp(int(std::round(mean)),int(a+.5),int(b-.5));
        p.weights[i]=w/mass;
    }
    return true;
}
