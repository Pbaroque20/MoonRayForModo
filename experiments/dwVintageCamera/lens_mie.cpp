// SPDX-License-Identifier: Apache-2.0
// Dedicated transmission scatter for the dwVintageCamera research build.
// Reuse only the sphere solver. In particular, do not apply rain delta-M.
#define main atmosphericTableMain
#include "../../rainbow/mie_tables.cpp"
#undef main
#include <fstream>
#include <stdexcept>
#include <iomanip>
#include <array>

int main(int argc, char** argv) {
    if (argc!=2 && argc!=3) return 2;
    const bool diffuser=argc==3 && std::string(argv[2])=="--diffuser";
    if(argc==3 && !diffuser)return 2;
    constexpr int bins=4096, sizes=13, waves=41;
    std::vector<double> mu(bins+1);
    for(int k=0;k<=bins;++k) mu[k]=std::cos(PI*k*k/(double(bins)*bins));
    struct Part { double qext=0,qsca=0,area=0; std::vector<double> mass; };
    std::ofstream out(argv[1],std::ios::binary);
    out.write(diffuser?"VDFMIE02":"H44MIE01",8);
    uint32_t count=bins;
    out.write(reinterpret_cast<const char*>(&count),4);
    double worst=0;
    // Keep these IDs in step with film.py. Angles are inside n=1.5 glass.
    struct Population {const char* name; double median,spread,index;};
    constexpr Population profiles[]={{"standard",3.,.25,1.55},
                                     {"broad",1.2,.36,1.55},
                                     {"tight",9.,.22,1.515}};
    for (int kind=0;kind<(diffuser?3:2);++kind) {
        // Number-weighted lognormal populations in air. Haze is a proxy
        // for microdroplets. Dust is a spherical mineral approximation.
        std::vector<Part> parts(sizes*waves);
        #pragma omp parallel for schedule(dynamic)
        for(int j=0;j<sizes*waves;++j) {
            const double u=(j%sizes-6)*.5;
            // Transparent inclusions in glass, angles measured inside the plate.
            const auto& profile=profiles[kind];
            const double radius=diffuser?profile.median*std::exp(profile.spread*u):(kind?6.:.42)*std::exp((kind?.55:.36)*u);
            const double um=.38+.01*(j/sizes);
            const double x=2*PI*radius*(diffuser?1.5:1.)/um;
            std::vector<cd> a,b;
            mieCoefficients(x,diffuser?cd(profile.index/1.5,0.):kind?cd(1.53,.008):cd(waterIndex(um),1e-9),a,b);
            auto& p=parts[j];
            p.area=std::exp(-.5*u*u)*radius*radius;
            for(size_t n=1;n<a.size();++n) {
                p.qext+=2*(2*n+1)*(a[n]+b[n]).real()/(x*x);
                p.qsca+=2*(2*n+1)*(std::norm(a[n])+std::norm(b[n]))/(x*x);
            }
            std::vector<double> intensity;
            mieIntensity(a,b,mu,intensity);
            p.mass.resize(bins);
            for(int i=0;i<bins;++i)
                p.mass[i]=(intensity[i]+intensity[i+1])*(mu[i]-mu[i+1])/(x*x);
        }
        for (int band=0;band<3;++band) {
            double sca=0,ext=0,area=0;
            std::vector<double> sums(bins,0.);
            for(int j=0;j<sizes*waves;++j) {
                auto& p=parts[j];
                const double nm=380+10*(j/sizes);
                const double center=band==0?610:(band==1?545:455);
                const double w=p.area*planck(nm,6504)*std::exp(-.5*std::pow((nm-center)/(band==2?23:32),2));
                sca+=w*p.qsca; ext+=w*p.qext; area+=w;
                for(int i=0;i<bins;++i) sums[i]+=w*p.mass[i];
            }
            for(int i=1;i<bins;++i)sums[i]+=sums[i-1];
            worst=std::max(worst,std::abs(sums.back()/sca-1));
            if(!(sca>0 && sca<=ext*(1+1e-12) && worst<.002)) throw std::runtime_error("Mie energy check failed");
            if(diffuser){
                if(std::abs(ext/sca-1)>1.e-10)throw std::runtime_error("Nonabsorbing diffuser lost energy");
                ext=sca;
            }
            std::vector<double> row={ext/area,sca/area};
            for(double v:sums)row.push_back(v/sums.back());
            out.write(reinterpret_cast<const char*>(row.data()),row.size()*sizeof(double));
            std::printf("%s %c Qext %.6f Qsca %.6f within 0.25 deg %.6f\n",
                        diffuser?profiles[kind].name:kind?"dust":"haze","RGB"[band],row[0],row[1],row[2+152-1]);
        }
    }
    out.close();
    std::printf("Maximum phase integral relative error %.8g\n",worst);
    return out?0:1;
}
