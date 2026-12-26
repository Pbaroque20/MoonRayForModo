// SPDX-License-Identifier: Apache-2.0
#include <moonray/rendering/displayfilter/DisplayFilter.h>
#include <moonray/rendering/displayfilter/InputBuffer.h>
#include <cstddef>
#include <cstdint>
#include "VintageAttributes.cc"
#include "VintageFilter_ispc_stubs.h"
#include "film_settings.h"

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
        FilmSettings film;
        film.stock=get(attr_stock);
        film.exposure=get(attr_exposure);
        film.grain=get(attr_grain);
        film.film_width_mm=get(attr_film_width_mm);
        film.grain_size_um=get(attr_grain_size_um);
        film.grain_motion=get(attr_grain_motion);
        film.grain_period=get(attr_grain_period);
        film.halation_um=get(attr_halation_um);
        film.seed=get(attr_seed);
        film.halation=get(attr_halation);
        film.mix=get(attr_mix);

        const auto& vars=getSceneClass().getSceneContext()->getSceneVariables();
        film.frame=vars.get(SceneVariables::sFrameKey);
        const auto aperture=vars.getRezedApertureWindow();
        const auto region=vars.getRezedRegionWindow();
        const auto* cam=vars.getCamera();
        float gate=0.f;
        if(cam){
            const auto& cls=cam->getSceneClass();
            if(cls.getName()=="VintageCamera" || cls.getName()=="PerspectiveCamera" ||
               cls.getName()=="TiltShiftCamera")
                gate=cam->get(cls.getAttributeKey<Float>("film_width_aperture"));
        }
        if(!filmParameters(film,gate,int(aperture.width()),int(region.mMinX)-int(aperture.mMinX),
                           int(region.mMinY)-int(aperture.mMinY),mParams)){fatal("Unknown film stock");return;}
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
