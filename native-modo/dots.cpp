// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The numbers and colours of the pictures in the preview window's Diagnostics, a dot at a time (moonray_modo/dots.py): how
// noisy a render is and where its samples went (render_noise.py), what part of its light came some way (light_shares.py), and
// the colour each number is shown in (diagnostic_images.py). The same operations in the same order as the Python that stands
// in where there is no adapter: 200 ms for a picture of 480 by 270 dots, under one here. Nothing of Modo's is asked.
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <limits>
#include <vector>

// A picture's numbers with those of the dots beside each mixed in, a quarter of the way both ways, the edge's own standing in
// for what is past it: sixteen times as much as goes in.
static std::vector<double> soft(const std::vector<double>& dots, int across, int up) {
    std::vector<double> beside(dots.size()), found(dots.size());
    for(int y=0;y<up;++y) for(int x=0;x<across;++x) {
        const std::size_t at=std::size_t(y)*across+x;
        beside[at]=dots[at-(x>0)]+2*dots[at]+dots[at+(x<across-1)];
    }
    for(int y=0;y<up;++y) for(int x=0;x<across;++x) {
        const std::size_t at=std::size_t(y)*across+x;
        found[at]=beside[y>0?at-across:at]+2*beside[at]+beside[y<up-1?at+across:at];
    }
    return found;
}

// render_noise.measure. errors, taken: the image tool's two small pictures, three numbers a dot, the bottom row first: a dot's
// errors, how many of its pixels could be compared and the light in the half kept apart; its samples, how many of its pixels
// had any, and that again. fine of these dots stand across a spot, across by up spots. Written: the noise of each spot (not a
// number where it has none to tell) and its samples a pixel; the same for each dot, its noise from its own errors and, less, from
// those of the dots round it, about as many pixels as a spot has; figures: the noise over the spots, that of the worst (not a
// number where it is not known) and the samples a pixel. Returns 1, or 0 for a picture with nothing in the half kept apart, which
// tells its samples alone; -1 for sizes that are none.
extern "C" __declspec(dllexport) int MR_noise_dots(const float* errors, const float* taken, int across, int up, int fine, float* noise,
                                                   float* samples, float* fine_noise, float* fine_samples, double* figures) {
    if(across<1||up<1||fine<1) return -1;
    const double nothing=std::numeric_limits<double>::quiet_NaN();
    const int wide=across*fine,high=up*fine;
    const std::size_t count=std::size_t(wide)*high,spots=std::size_t(across)*up;
    std::vector<double> error(count),compared(count),error_of(spots,0.0),compared_of(spots,0.0),had_of(spots,0.0),pixels_of(spots,0.0);
    bool halves=false;
    double had=0,pixels=0;
    for(std::size_t at=0;at<count;++at) {
        const float* e=errors+3*at;const float* t=taken+3*at;
        const std::size_t spot=(at/wide/fine)*across+(at%wide)/fine;
        halves=halves||e[2]>0;
        if(e[0]==e[0]&&e[1]>0) {error[at]=e[0];compared[at]=e[1];}
        error_of[spot]+=error[at];compared_of[spot]+=compared[at];
        had_of[spot]+=t[0];pixels_of[spot]+=t[1];
        had+=t[0];pixels+=t[1];
        fine_samples[at]=t[1]>0?float(double(t[0])/double(t[1])):0.0f;
    }
    double squares=0,worst=0;
    long long told=0;
    for(std::size_t spot=0;spot<spots;++spot) {
        samples[spot]=pixels_of[spot]>0?float(had_of[spot]/pixels_of[spot]):0.0f;
        const double here=halves&&compared_of[spot]>0?error_of[spot]/compared_of[spot]:nothing;
        noise[spot]=float(here);
        if(here==here) {squares+=here*here;worst=std::max(worst,here);++told;}
    }
    const std::vector<double> round_error=soft(error,wide,high),round_compared=soft(compared,wide,high);
    for(std::size_t at=0;at<count;++at) fine_noise[at]=float(halves&&compared[at]>0?round_error[at]/round_compared[at]:nothing);
    figures[0]=told?std::sqrt(squares/double(told)):nothing;
    figures[1]=told?worst:nothing;
    figures[2]=pixels>0?had/pixels:nothing;
    return halves?1:0;
}

// diagnostic_images.drawn. values: a number a dot, the bottom row first, as floats or, with bytes, as a byte each. out: a byte a dot, the
// top row first: the place of a number over per among so many shades from none to most, which a table has the colours of. The place after
// the last is for what is not a number and, with none_unknown, for nothing.
extern "C" __declspec(dllexport) int MR_dot_shades(const void* values, int bytes, int across, int up, double per, double most, int none_unknown,
                                                   int shades, unsigned char* out) {
    if(across<1||up<1||shades<1||shades>254||!(per>0)||!(most>0)) return -1;
    const double scale=shades/most;
    const float* number=static_cast<const float*>(values);
    const unsigned char* byte=static_cast<const unsigned char*>(values);
    for(int y=0;y<up;++y) {
        unsigned char* row=out+std::size_t(up-1-y)*across;
        for(int x=0;x<across;++x) {
            const std::size_t at=std::size_t(y)*across+x;
            const double held=bytes?double(byte[at]):double(number[at]);
            const double shade=held/per*scale;
            row[x]=(unsigned char)(held!=held||(none_unknown&&!(held>0))?shades+1:shade>=shades?shades:shade>0?int(shade):0);
        }
    }
    return 0;
}

// light_shares._light: the light in each dot of a small picture, three numbers a dot.
extern "C" __declspec(dllexport) int MR_light_dots(const float* in, long long count, double* out) {
    for(long long i=0;i<count;++i) out[i]=0.2126*in[3*i]+0.7152*in[3*i+1]+0.0722*in[3*i+2];
    return 0;
}

// light_shares.shares: what part of the light at each dot some of it is. part, whole: the light in each dot, across by up of them, the
// bottom row first, fine of them across a spot. picture: a byte a dot, 255 for all of the light there, both softened first (soft); a dark
// dot is held to a tenth of the picture's own light. sums: the light of the part, of the whole, and the share at the spot that has the
// most of it but for the fiftieth part of the spots, which a handful of samples makes.
extern "C" __declspec(dllexport) int MR_light_share(const double* part, const double* whole, int across, int up, int fine, unsigned char* picture, double* sums) {
    if(across<1||up<1||fine<1||across%fine||up%fine) return -1;
    const std::size_t count=std::size_t(across)*up;
    const std::vector<double> some(part,part+count),all(whole,whole+count);
    double given=0,total=0;
    for(std::size_t at=0;at<count;++at) {given+=some[at];total+=all[at];}
    const std::vector<double> soft_some=soft(some,across,up),soft_all=soft(all,across,up);
    double soft_total=0;
    for(const double light:soft_all) soft_total+=light/16;
    const double dim=0.1*soft_total/double(count);
    for(std::size_t at=0;at<count;++at) {
        const double shade=dim>0?255*std::max(0.0,soft_some[at]/16)/std::max(soft_all[at]/16,dim)+0.5:0.0;
        picture[at]=(unsigned char)(std::min(255.0,shade));
    }
    const int wide=across/fine,high=up/fine;
    std::vector<double> lost(std::size_t(wide)*high,0.0),light(lost.size(),0.0);
    for(std::size_t at=0;at<count;++at) {
        const std::size_t spot=(at/across/fine)*wide+(at%across)/fine;
        lost[spot]+=some[at];light[spot]+=all[at];
    }
    const double least=0.1*total/double(count),dots=double(fine)*fine;
    for(std::size_t spot=0;spot<lost.size();++spot) {
        const double here=std::max(light[spot]/dots,least);
        lost[spot]=here>0?std::max(0.0,lost[spot]/dots)/here:0.0;
    }
    const std::size_t place=lost.size()-1-lost.size()/50;
    std::nth_element(lost.begin(),lost.begin()+std::ptrdiff_t(place),lost.end());
    sums[0]=given;sums[1]=total;sums[2]=std::min(1.0,lost[place]);
    return 0;
}
