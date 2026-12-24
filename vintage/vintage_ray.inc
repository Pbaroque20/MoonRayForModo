// SPDX-License-Identifier: Apache-2.0
// Included inside moonray::pbr in the isolated copy of the camera implementation.
void VintageCamera::configureLens()
{
    const auto cam=getRdlCamera();
    const auto& cls=cam->getSceneClass();
    const auto& vars=cls.getSceneContext()->getSceneVariables();
    auto value=[&](const char* key){return cam->get(cls.getAttributeKey<rdl2::Float>(key));};
    auto flag=[&](const char* key){return cam->get(cls.getAttributeKey<rdl2::Bool>(key));};
    if (getStereoViewImpl()!=StereoView::CENTER) throw std::runtime_error("VintageCamera currently supports mono only");
    if (!flag("dof") || !vars.get(rdl2::SceneVariables::sEnableDof)) return;
    mmPerUnit=1000.f*vars.get(rdl2::SceneVariables::sSceneScaleKey);
    if (!(mmPerUnit>0) || !std::isfinite(mmPerUnit)) throw std::runtime_error("VintageCamera needs a positive finite scene scale");
    helios::Options options;
    options.model=cam->get(cls.getAttributeKey<rdl2::Int>("lens_model"));
    options.fstop=value("dof_aperture");
    options.focus=mmPerUnit*value("dof_focus_distance");
    options.haze=value("lens_haze")*.01;
    options.dust=value("lens_dust")*.01;
    options.rotation=value("iris_rotation");
    options.exposure=flag("physical_exposure");
    options.dispersion=flag("lens_dispersion");
    options.compensation=.01*value("vignette_compensation");
    options.hoodLength=value("hood_length");
    options.hoodRear=value("hood_rear_diameter");
    options.hoodFront=value("hood_front_diameter");
    constexpr const char* slots[]={"front_filter","front_filter_2","front_filter_3","front_filter_4"};
    static_assert(sizeof(slots)/sizeof(*slots)==helios::maxPlates);
    for(const char* slot:slots){
        const auto* filter=cam->get(cls.getAttributeKey<rdl2::SceneObject*>(slot));
        if(!filter)continue;
        auto& plate=options.plates[options.plateCount++];
        const auto& fc=filter->getSceneClass();
        if(fc.getName()!="VintageFilter")
            throw std::runtime_error("VintageCamera front_filter requires a VintageFilter");
        plate.diameter=filter->get(fc.getAttributeKey<rdl2::Float>("ring_diameter"));
        plate.depth=filter->get(fc.getAttributeKey<rdl2::Float>("mount_depth"));
        plate.diffusion=.01*filter->get(fc.getAttributeKey<rdl2::Float>("diffusion"));
        plate.diffusionProfile=filter->get(fc.getAttributeKey<rdl2::Int>("diffusion_profile"));
        plate.thickness=filter->get(fc.getAttributeKey<rdl2::Float>("glass_thickness"));
        plate.spacing=filter->get(fc.getAttributeKey<rdl2::Float>("glass_spacing"));
        plate.reflection=filter->get(fc.getAttributeKey<rdl2::Float>("reflection_scale"));
        plate.ghosts=filter->get(fc.getAttributeKey<rdl2::Bool>("ghosts"));
        auto t=filter->get(fc.getAttributeKey<rdl2::Rgb>("transmission"));
        plate.transmission[0]=t.r;
        plate.transmission[1]=t.g;
        plate.transmission[2]=t.b;
    }
    if (flag("bokeh") || options.fstop<1.4f || options.fstop>16 || !std::isfinite(options.fstop))
        throw std::runtime_error("VintageCamera requires f/1.4 to f/16 and its own iris (bokeh off)");
    mLens.setup(options);
    // Undo the base camera's disk scaling with the raw requested stop.
    // The optical model clamps the opening to its own physical limit.
    sampleScale=2.f*float(options.fstop)*mmPerUnit/float(mLens.focalLength());
}

void VintageCamera::createDOFRay(mcrt_common::RayDifferential* dst, const Vec3f& raster,
                                 float lx, float ly, float time) const
{
    // ProjectiveCamera already maps the two Sobol dimensions to a disk.
    // Reuse its azimuth and uniform area coordinate for the visible pupil.
    const float x=raster.x,y=raster.y;
    const double lensU=std::atan2(ly,lx)/(2*helios::pi);
    const double lensV=(lx*lx+ly*ly)*sampleScale*sampleScale;
    const Mat4f camToRender=computeCamera2Render(time);
    const Mat4f rasterToCam=computeRaster2Camera(time);
    auto& token=helios::primary;
    auto film=[&](float px,float py){
        const Vec3f q=transformH(rasterToCam,Vec3f(px,py,-1.f));
        return helios::V{mLens.focalLength()*q.x/q.z,mLens.focalLength()*q.y/q.z,0};
    };
    const auto s=film(x,y),sx=film(x+1,y),sy=film(x,y+1);
    const auto main=mLens.sample(s.x,s.y,lensU,lensV,token.pixel,token.index);
    const auto rx=mLens.differential(main,sx.x,sx.y);
    const auto ry=mLens.differential(main,sy.x,sy.y);
    token.red=float(main.rgb[0]);token.green=float(main.rgb[1]);token.blue=float(main.rgb[2]);
    auto vec=[](helios::V v){return Vec3f(float(v.x),float(v.y),float(v.z));};
    auto origin=[&](const helios::Ray& r){return transformPoint(camToRender,vec(r.p)/mmPerUnit);};
    auto direction=[&](const helios::Ray& r){return normalize(transformVector(camToRender,vec(r.d)));};
    const Vec3f p=vec(main.ray.p)/mmPerUnit, d=vec(main.ray.d);
    const float tn=std::max(0.f,getClipPlaneT(getNear(),p,d));
    const float tf=std::max(tn+1.e-6f,getClipPlaneT(getFar(),p,d));
    *dst=mcrt_common::RayDifferential(origin(main.ray),direction(main.ray),origin(rx),direction(rx),
                                      origin(ry),direction(ry),tn,tf,time,0);
}
