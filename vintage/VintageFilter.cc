// SPDX-License-Identifier: Apache-2.0
#include <moonray/rendering/displayfilter/DisplayFilter.h>
#include <moonray/rendering/displayfilter/InputBuffer.h>
#include <algorithm>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include "VintageAttributes.cc"
#include "VintageFilter_ispc_stubs.h"
#include "VintageStocks.h"

using namespace moonray;
// Each thread's halation sums (VintageFilter.ispc, HaloRows). Plain memory, with nothing to run when a thread ends: this
// library may have been let go by then. ISPC is told that all memory is aligned (--opt=force-aligned-memory), so that its
// rows of floats have to start on 64 bytes: placed so by hand, as Windows 10 aligns a thread's memory to 16 whatever
// alignas asks for (a crash at some sizes of picture and not at others).
extern "C" ispc::HaloRows* VintageFilter_haloRows() {
    static thread_local char block[sizeof(ispc::HaloRows) + 64];
    const uintptr_t sums = (reinterpret_cast<uintptr_t>(block) + offsetof(ispc::HaloRows, sums) + 63) & ~uintptr_t(63);
    return reinterpret_cast<ispc::HaloRows*>(sums - offsetof(ispc::HaloRows, sums));
}
RDL2_DSO_CLASS_BEGIN(VintageFilter, DisplayFilter)
public:
    VintageFilter(const SceneClass& cls,const std::string& name) : Parent(cls,name) {
        mFilterFuncv=(DisplayFilterFuncv)ispc::VintageFilter_getFilterFunc();
    }
    void update() override {
        if(!get(attr_input)){fatal("VintageFilter needs a linear RGB input");return;}
        mParams.stock=get(attr_stock);
        mParams.gain=std::exp2(std::clamp(get(attr_exposure),-8.f,8.f));
        mParams.grain=std::clamp(get(attr_grain),0.f,.2f);
        mParams.seed=get(attr_seed);
        mParams.halation=std::clamp(get(attr_halation),0.f,1.f);
        mParams.mix=std::clamp(get(attr_mix),0.f,1.f);
        if(mParams.stock<0 || mParams.stock>5){fatal("Unknown film stock");return;}
        if(mParams.stock>=3){
            const FilmStock& film=stocks[mParams.stock-3];
            std::copy_n(film.layers,9,mParams.layers);
            std::copy_n(film.prints,123,mParams.prints);
            std::copy_n(film.densities,123,mParams.densities);
            mParams.beside=film.beside;
            mParams.beyond=film.beyond;
        }

        const auto& vars=getSceneClass().getSceneContext()->getSceneVariables();
        const auto aperture=vars.getRezedApertureWindow();
        const auto region=vars.getRezedRegionWindow();
        mParams.originX=int(region.mMinX)-int(aperture.mMinX);
        mParams.originY=int(region.mMinY)-int(aperture.mMinY);
        const auto* cam=vars.getCamera();
        float gate=get(attr_film_width_mm);
        if(gate<=0 && cam){
            const auto& cls=cam->getSceneClass();
            if(cls.getName()=="VintageCamera" || cls.getName()=="PerspectiveCamera" ||
               cls.getName()=="TiltShiftCamera")
                gate=cam->get(cls.getAttributeKey<Float>("film_width_aperture"));
        }
        if(!(gate>0) || !std::isfinite(gate))gate=36.f;
        const double pitch=1000.*std::clamp(gate,.1f,250.f)/std::max(int(aperture.width()),1);
        mParams.cells=pitch/std::clamp(get(attr_grain_size_um),1.f,500.f);
        const int motion=get(attr_grain_motion);
        const double frame=vars.get(SceneVariables::sFrameKey);
        const double t=motion?frame/std::max(1,get(attr_grain_period)):0.;
        const unsigned step=static_cast<unsigned>(static_cast<int64_t>(std::floor(t)));
        mParams.seed+=step*0x6d2b79f5u;
        mParams.blend=motion==2?float(t-std::floor(t)):0.f;

        // Integrate the Gaussian over pixel extents. For very wide kernels,
        // group symmetric intervals and sample at their weighted centroids.
        const double sigma=std::clamp(get(attr_halation_um),1.f,1000.f)/pitch;
        const int radius=std::max(1,int(std::ceil(3*sigma)));
        const auto cdf=[&](double x){return .5*std::erf(x/(std::sqrt(2.)*sigma));};
        const double mass=2*cdf(radius+.5);
        mParams.tapCount=std::min(32,radius);
        mParams.offsets[0]=0;
        mParams.weights[0]=2*cdf(.5)/mass;
        for(int i=1;i<=mParams.tapCount;++i){
            double a=.5+std::floor(double(i-1)*radius/mParams.tapCount);
            double b=.5+std::floor(double(i)*radius/mParams.tapCount);
            double w=cdf(b)-cdf(a);
            double mean=w>0?sigma*(std::exp(-.5*a*a/(sigma*sigma))-std::exp(-.5*b*b/(sigma*sigma)))
                             /(std::sqrt(2.*3.141592653589793)*w):a;
            mParams.offsets[i]=std::clamp(int(std::round(mean)),int(a+.5),int(b-.5));
            mParams.weights[i]=w/mass;
        }
    }
private:
    void getInputData(const displayfilter::InitializeData&,displayfilter::InputData& data) const override {
        data.mInputs.push_back(get(attr_input));
        const int r=mParams.offsets[mParams.tapCount];
        // A zero window width requests the full image from MoonRay.
        data.mWindowWidths.push_back(mParams.stock && mParams.mix>0 && mParams.halation>0 ?
                                     (r>16?0:2*r+1):1);
    }
    ispc::VintageFilter mParams{};
RDL2_DSO_CLASS_END(VintageFilter)
