// SPDX-License-Identifier: Apache-2.0
#ifdef VINTAGE_KIT
#include "../../vintage/helios.h"
#else
#include "helios.h"
#endif
#include <cstdio>

using namespace helios;
// Fixed reference checks below describe profile zero only.
constexpr auto& surfaces=profiles[0].surfaces;
constexpr auto& clearRadius=profiles[0].clearRadius;
constexpr double length=profiles[0].length(),focal=profiles[0].focal,stopZ=profiles[0].stopZ;
static void require(bool ok,const char* failure){
    if(!ok) throw std::runtime_error(failure);
}
static void checkRay(const Result& r) {
    require(r.pupil>0 && std::isfinite(r.ray.p.x+r.ray.p.y+r.ray.p.z),"Missed pupil");
    require(r.ray.d.z<0 && std::abs(r.ray.d.dot(r.ray.d)-1)<1.e-9,"Invalid direction");
    for(double c:r.rgb)require(std::isfinite(c) && c>=0,"Invalid throughput");
}
static void cardinal(){
    Transfer glass;
    glass.setup(587.56);
    double a=1,b=0,c=0,d=1;
    glass.paraxial(a,c);glass.paraxial(b,d);
    std::printf("EFL %.7f, BFL %.7f, FFL %.7f mm\n",-1/c,-a/c,d/c);
    require(std::abs(-1/c-58.60)<.003 && std::abs(-a/c-38.05)<.003
            && std::abs(d/c+34.25)<.003,"Paraxial constraints");
    require(std::abs(a*d-b*c-1)<1.e-10,"Optical invariant");
    // Independent forward/reverse round trip through every glass surface.
    for(double x:{0.,4.,9.,14.5}){
        Ray r={{x,0,-1},{0,0,1}};
        for(int i=0;i<10;++i)require(glass.surface(r,i,false),"Forward trace");
        r.p=r.p+r.d*30;
        r.d=r.d*(-1.);
        for(int i=9;i>=0;--i)require(glass.surface(r,i,true),"Reverse trace");
        require(std::abs(r.p.x-x)<1.e-8 && std::abs(r.d.x)<1.e-9,"Snell reversibility");
    }
    // Check for surface overlaps at every shared aperture.
    for(int i=1;i<10;++i)for(int k=0;k<=200;++k){
        const double y=std::min(clearRadius[i-1],clearRadius[i])*k/200;
        auto sag=[&](int j){auto s=surfaces[j];return s.z+y*y/(s.r*(1+std::sqrt(1-y*y/(s.r*s.r))));};
        require(sag(i)>sag(i-1),"Crossing caps");
        if(i==5) require(sag(4)<stopZ && sag(5)>stopZ,"Stop collision");
    }
}
static void focusing(){
    Lens lens;
    double previous=100;
    for(double target:{500.,850.,2000.,10000.,1.e10}){
        lens.setup({2.,target});
        require(lens.back()<previous,"Unit focusing");
        previous=lens.back();
        auto r=lens.sample(0,0,.0,.0001,1,1);
        checkRay(r);
        const double slope=r.ray.d.x/r.ray.d.z;
        require(std::abs((r.ray.p.x+(-target-r.ray.p.z)*slope)/target)<1.e-7,"Paraxial focus");
    }
    lens.setup({4.,850.});
    auto side=lens.sample(0,0,0,.99,1,0);
    auto corner=lens.sample(0,0,1./16,.99,1,0);
    lens.setup({4.,850.,22.5});
    auto rotated=lens.sample(0,0,0,.99,1,0);
    require(corner.pupil>side.pupil*1.05 && std::abs(corner.pupil-rotated.pupil)<.001,"Octagonal iris");
    Options rgb;
    rgb.dispersion=true;
    lens.setup(rgb);
    int pass[3]={};
    for(int j=0;j<3;++j){
        auto r=lens.sample(18,12,.15,.65,5,j);
        checkRay(r);
        for(int c=0;c<3;++c)pass[c]+=r.rgb[c]>0;
    }
    for(auto count:pass)require(count==1,"Dispersion stratification");
}
static void apertureSeries(){
    // Recover the pupil boundary from the actual film-to-object rays.
    // Project onto the front vertex plane at infinity focus. Spherical
    // aberration and the finite radial search allow a small area error.
    Lens lens;
    for(double f:{2.,2.01,2.1,2.8,4.,5.6,8.,11.,16.}){
        lens.setup({f,1.e10,13.});
        constexpr int n=1024;
        double area=0,energy=0;
        for(int j=0;j<n;++j){
            const double u=(j+.5)/n;
            auto edge=lens.sample(0,0,u,1.,0,0);
            checkRay(edge);
            const auto& ray=edge.ray;
            const V p=ray.p+ray.d*((-length-lens.back()-ray.p.z)/ray.d.z);
            area+=p.x*p.x+p.y*p.y;
            energy+=lens.sample(0,0,u,fraction(j*.618033989),0,0).rgb[0];
        }
        const double relativeArea=area/n/std::pow(focal/(2*f),2);
        std::printf("f/%g projected area / nominal %.6f, compensated %.6f\n",f,relativeArea,energy/n);
        require(std::abs(relativeArea-1)<.005,"Incorrect entrance pupil area");
        require(std::abs(energy/n-.82)<.006,"Aperture-dependent exposure error");
    }
}
static void differentials(){
    Lens lens;
    Transfer glass;
    glass.setup(587.56);
    for(double f:{2.,4.,16.}){
        lens.setup({f,850.,13.});
        // A nearly clipped main ray and a neighbor one pixel away on
        // the 144-wide chart. Retrace the neighbor from object to film.
        for(int j=0;j<64;++j){
            const auto s=lens.sample(18,12,j/64.,.99999,45,j);
            checkRay(s);
            for(V film:{V{18.25,12,0},V{18,12.25,0}}){
                Ray r=lens.differential(s,film.x,film.y);
                r.p.z+=length+lens.back();
                r.d=r.d*(-1.);
                for(int k=0;k<10;++k)
                    require(glass.surface(r,k,false,false),"Differential reverse trace");
                const V rear=r.p+r.d*((length-r.p.z)/r.d.z);
                require(std::hypot(rear.x-s.rearX,rear.y-s.rearY)<1.e-7,"Differential changed pupil");
                const V sensor=rear+r.d*(lens.back()/r.d.z);
                require(std::hypot(sensor.x-film.x,sensor.y-film.y)<1.e-7,"Differential missed film");
            }
        }
    }
    lens.setup({2.,850.,0.,.1,.1,true});
    int events=0;
    for(int j=0;j<1024;++j){
        const auto s=lens.sample(14,7,.25,.9,71,j);
        checkRay(s);
        if(s.scatterDirection.z==1 || s.rgb[s.band]==0)continue;
        ++events;
        auto same=lens.differential(s,14,7);
        V dp=same.p-s.ray.p,dd=same.d-s.ray.d;
        require(dp.dot(dp)+dd.dot(dd)<1.e-18,"Differential changed wavelength or scattering");
        V offset=lens.differential(s,14.01,7).d-s.ray.d;
        require(offset.dot(offset)<1.e-6,"Discontinuous scatter direction");
    }
    require(events>100,"Insufficient scattered differentials");
    std::printf("Differential round trips passed, %d scatter events checked\n",events);
}
static void contamination(){
    for(int kind=0;kind<2;++kind){
        Options o;
        (kind?o.dust:o.haze)=.05;
        Lens lens;
        lens.setup(o);
        int scattered=0,narrow=0;
        double power=0;
        constexpr int count=20000;
        for(int j=0;j<count;++j){
            auto r=lens.sample(0,0,0,0,123,j);
            checkRay(r);
            power+=r.rgb[1];
            if(r.ray.d.z>-1.+1.e-12 || !r.rgb[1]){
                ++scattered;
                if(r.ray.d.z<-std::cos(pi/720) && r.rgb[1]>0)++narrow;
            }
        }
        const double ratio=double(narrow)/std::max(scattered,1);
        std::printf("%s events %d, within 0.25 degrees %.5f, green mean %.6g\n",
                    kind?"dust":"haze",scattered,ratio,power/count);
        require(scattered>500 && scattered<4000 && power/count>0 && power/count<1,"Scatter energy");
        require(kind?(ratio>.05 && ratio<.14):ratio<.01,"Separate Mie lobes");
    }
}
static void plateOptics(){
    Lens lens;
    Options o;
    o.plateCount=1;
    lens.setup(o);
    auto clean=lens.sample(0,0,0,0,2,0);
    auto angle=lens.sample(10,0,0,0,2,0);
    o.plates[0].thickness=2;o.plates[0].ghosts=false;
    lens.setup(o);
    auto axial=lens.sample(0,0,0,0,2,0);
    require(std::abs(axial.rgb[0]/clean.rgb[0]-.96*.96)<1.e-10,"Uncoated Fresnel transmission");
    const auto tilted=lens.sample(10,0,0,0,2,0);
    auto da=tilted.ray.d-angle.ray.d;
    require(da.dot(da)<1.e-18,"Plane parallel plate changed direction");
    const V d=angle.ray.d;
    const double si=d.x/1.5,expected=2*(si/std::sqrt(1-si*si)-d.x/(-d.z));
    const V shift=tilted.ray.p-angle.ray.p;
    require(std::abs(shift.x-shift.z*d.x/d.z-expected)<1.e-8,"Incorrect plate displacement");
    o.plates[0].ghosts=true;
    lens.setup(o);
    int seen[4]={};
    double reflected=0;
    for(int j=0;j<16000;++j){
        auto r=lens.sample(0,0,0,0,31,j);
        checkRay(r);
        ++seen[1+r.draws[0].path];
        double probability=r.draws[0].path==0?.948:(r.draws[0].path==2?.002:.025);
        const double n=surfaces[0].nd;
        double factor=r.draws[0].path<0?.04*std::pow((n-1)/(n+1),2):std::pow(.04,2*r.draws[0].path);
        require(std::abs(probability*r.rgb[0]/axial.rgb[0]-factor)<1.e-9,"Incorrect reflected power");
        if(r.draws[0].path==0)continue;
        reflected+=probability*r.rgb[0];
        auto off=lens.sample(10,0,0,0,31,j);
        checkRay(off);
        require(off.rgb[0]>0 && off.draws[0].path==r.draws[0].path,"Ghost unexpectedly clipped");
        if(off.draws[0].path>0)
            require(std::abs(off.ray.p.x-tilted.ray.p.x-4*off.draws[0].path*si/std::sqrt(1-si*si))<1.e-8,
                    "Ghost missed internal round trip");
        else require(std::abs(off.ray.d.x-d.x)>1.e-3,"Missing front surface return");
        auto same=lens.differential(off,10,0);
        V dp=same.p-off.ray.p,dd=same.d-off.ray.d;
        require(dp.dot(dp)+dd.dot(dd)<1.e-15,"Ghost differential mismatch");
    }
    for(int n:seen)require(n>5,"Missing ghost path");
    require(reflected>0,"No ghost energy");
    o.plates[0].reflection=0; lens.setup(o);
    auto coated=lens.sample(0,0,0,0,31,7);
    require(!coated.draws[0].path && coated.rgb[0]==clean.rgb[0],"Zero reflectivity changed throughput");
    double cone[3]={};
    o.plates[0].diffusion=.04;
    for(int profile=0;profile<3;++profile){
        o.plates[0].diffusionProfile=profile;
        lens.setup(o);
        int total=0,tight=0;
        for(int j=0;j<28000;++j){
            auto r=lens.sample(0,0,0,0,33,j);
            if(r.draws[0].direction.z==1)continue;
            ++total;
            if(r.rgb[0]>0 && r.ray.d.z<-std::cos(pi/180))++tight;
        }
        require(total>400,"Missing diffusion");
        cone[profile]=double(tight)/total;
    }
    std::printf("Within 1 degree, standard %.5f broad %.5f tight %.5f\n",cone[0],cone[1],cone[2]);
    require(cone[1]<cone[0] && cone[0]<cone[2],"Indistinguishable diffuser profiles");
}
static void accessories(){
    auto gain=[](const Lens& lens,double x,double y){
        double sum=0;
        constexpr int n=1536;
        for(int j=0;j<n;++j){
            auto r=lens.sample(x,y,(j+.5)/n,fraction(j*.61803398875+.5),31,j);
            checkRay(r);
            sum+=(r.rgb[0]+r.rgb[1]+r.rgb[2])/3;
        }
        return sum/n;
    };
    Lens bare,modified;
    Options o;
    o.focus=605;
    for(int i=0;i<int(sizeof(profiles)/sizeof(*profiles));++i){
        Options test=o;
        test.model=i;
        test.fstop=profiles[i].wide;
        bare.setup(test);
        test.compensation=1;
        modified.setup(test);
        double center=gain(bare,0,0),corner=gain(bare,18,12);
        double fixed=gain(modified,18,12);
        std::printf("Flat field %d corner %.5f corrected %.5f\n",i,corner/center,fixed/center);
        require(gain(modified,0,0)==center,"Compensation changed axial exposure");
        require(std::abs(fixed/center-1)<.04,"Uncorrected corner");
        if(i==18 || i==19){
            for(double f:{3.5,11.}){
                test.fstop=f;
                test.focus=1219.2;
                test.compensation=0;
                bare.setup(test);
                test.compensation=1;
                modified.setup(test);
                center=gain(bare,0,0);
                const double edge=gain(bare,28,0)/center;
                const double diagonal=gain(bare,28,28)/center;
                const double corrected=gain(modified,28,28)/center;
                std::printf("TLR %d f/%g edge %.5f diagonal %.5f corrected %.5f\n",
                            i,f,edge,diagonal,corrected);
                require(diagonal>0 && diagonal<edge && edge<1,"6x6 lens shading");
                require(std::abs(corrected-1)<.025,"6x6 corner compensation");
            }
        }
    }
    o.dispersion=true;o.fstop=11;o.rotation=15;
    bare.setup(o);
    o.compensation=.5;
    modified.setup(o);
    double mid=gain(modified,18,12);
    require(std::abs(mid/std::sqrt(gain(bare,0,0)*gain(bare,18,12))-1)<.03,"Half correction in stops");

    o=Options{};
    o.focus=605;
    bare.setup(o);
    const double center=gain(bare,0,0),corner=gain(bare,18,12);
    o.plateCount=1;
    o.plates[0].diameter=32;
    modified.setup(o);
    double thin=gain(modified,18,12);
    o.plates[0].depth=20;
    modified.setup(o);
    double deep=gain(modified,18,12);
    require(gain(modified,0,0)==center && deep<thin && deep>0,"Recessed mount clipping");
    for(int j=0;j<1024;++j){
        const double u=j/1024.,v=fraction(j*.618033989);
        auto r=bare.sample(18,12,u,v,4,j);
        auto m=modified.sample(18,12,u,v,4,j);
        auto clears=[&](double distance){
            const V p=r.ray.p+r.ray.d*((-length-bare.back()-distance-r.ray.p.z)/r.ray.d.z);
            return p.x*p.x+p.y*p.y<=16*16;
        };
        require(m.rgb[0]==(clears(5)&&clears(25)?r.rgb[0]:0.),"Incorrect mount intersection");
    }
    o.compensation=1;
    modified.setup(o);
    require(std::abs(gain(modified,18,12)/center-deep/corner)<.02,"Correction lifted a ring shadow");
    o.compensation=0;
    o.plateCount=2;
    o.plates[1]=o.plates[0];
    modified.setup(o);
    double stack=gain(modified,18,12);
    require(stack<deep,"Missing outer ring");
    // A clear spacer ahead of the ring leaves its position unchanged.
    // Behind the ring it moves the aperture toward the scene.
    o.plates[1].diameter=0;
    modified.setup(o);
    require(gain(modified,18,12)==deep,"Clear outer spacer obstructed rays");
    std::swap(o.plates[0],o.plates[1]);
    modified.setup(o);
    require(gain(modified,18,12)<deep,"Reversing spacer and ring had no effect");
    o.plateCount=1;
    o.hoodRear=40;o.hoodLength=35;
    modified.setup(o);
    double extended=gain(modified,18,12);
    o.plateCount=0;o.hoodRear=40;o.hoodLength=60;
    modified.setup(o);
    double tube=gain(modified,18,12);
    require(extended==tube,"Hood did not start at the outer lip");
    require(tube<corner*.7 && gain(modified,0,0)==center,"Straight hood clipping");
    o.hoodFront=80;
    modified.setup(o);
    double flare=gain(modified,18,12);
    require(flare>tube && flare>.9*corner,"Flared hood clipping");
    std::printf("Edge transmission thin %.4f deep %.4f stack %.4f hood %.4f flared %.4f\n",
                thin/corner,deep/corner,stack/corner,tube/corner,flare/corner);
    o.hoodFront=0;o.haze=.1;o.dust=.04;
    modified.setup(o);
    o.hoodLength=0;
    bare.setup(o);
    int blocked=0;
    for(int j=0;j<10000;++j){
        auto a=bare.sample(0,0,0,0,41,j),b=modified.sample(0,0,0,0,41,j);
        if(a.rgb[0]>0 && !b.rgb[0]){
            require(a.scatterDirection.z!=1,"Hood blocked axial direct light");
            ++blocked;
        }else require(a.rgb[0]==b.rgb[0],"Hood changed transmitted energy");
    }
    require(blocked>10,"Hood failed to reject stray light");

    o=Options{};
    bare.setup(o);
    o.plateCount=maxPlates;
    for(auto& p:o.plates)p.transmission[1]=.8;
    modified.setup(o);
    auto clean=bare.sample(0,0,0,0,41,1);
    auto tinted=modified.sample(0,0,0,0,41,1);
    require(std::abs(tinted.rgb[1]/clean.rgb[1]-std::pow(.8,maxPlates))<1.e-10,"Stack transmission");
    o.plateCount=2;
    for(int i=0;i<2;++i)o.plates[i].thickness=2;
    o.plates[0].ghosts=false;
    modified.setup(o);
    int returns=0;
    for(int j=0;j<4096;++j){
        auto m=modified.sample(0,0,0,0,31,j);
        if(m.draws[1].path!=-1)continue;
        ++returns;
        require(std::abs(m.rgb[0]*.025/clean.rgb[0]-std::pow(.96,4)*.04*.04)<1.e-10,
                "Wrong reflection between plates");
        auto off=modified.sample(12,0,0,0,31,j);
        auto same=modified.differential(off,12,0);
        V dp=same.p-off.ray.p,dd=same.d-off.ray.d;
        require(off.rgb[0]>0 && dp.dot(dp)+dd.dot(dd)<1.e-15,"Stack differential mismatch");
    }
    require(returns>10,"Missing inter-plate reflection");

    // Replay both scattering events in a dispersed two-glass stack.
    o.dispersion=true;
    for(int i=0;i<2;++i){
        auto& p=o.plates[i];
        p.diffusion=.1;p.diffusionProfile=i+1;p.diameter=48;p.depth=3;
    }
    o.hoodLength=15;o.hoodRear=48;o.hoodFront=64;
    modified.setup(o);
    int both=0;
    for(int j=0;j<4096;++j){
        auto r=modified.sample(10,5,j/4096.,fraction(j*.618033989),47,j);
        checkRay(r);
        if(!r.rgb[r.band] || r.draws[0].direction.z==1 || r.draws[1].direction.z==1)continue;
        ++both;
        auto same=modified.differential(r,10,5);
        V dp=same.p-r.ray.p,dd=same.d-r.ray.d;
        require(dp.dot(dp)+dd.dot(dd)<1.e-13,"Stack resampled diffusion");
    }
    require(both>20,"Missing independent stack diffusion");
}
static void frontFilter(){
    Lens lens;
    Options o;
    o.plateCount=1;
    lens.setup(o);
    auto clear=lens.sample(0,0,0,0,101,0);
    o.plates[0].transmission[1]=.75;
    o.plates[0].transmission[2]=.25;
    lens.setup(o);
    auto tinted=lens.sample(0,0,0,0,101,0);
    for(int c=0;c<3;++c)
        require(tinted.rgb[c]==clear.rgb[c]*o.plates[0].transmission[c],"Glass transmission");
    o.plates[0].diffusion=.02;
    lens.setup(o);
    int events=0,tight=0;
    constexpr int count=24000;
    for(int i=0;i<count;++i){
        auto r=lens.sample(0,0,0,0,101,i);
        checkRay(r);
        if(r.draws[0].direction.z==1)continue;
        ++events;
        if(r.rgb[0]>0 && r.ray.d.z<-std::cos(pi/36))++tight;
    }
    std::printf("Plate %d events, %d within 5 degrees in air\n",events,tight);
    require(events>count*.045 && events<count*.07,"Diffuser extinction");
    require(tight>events*.65 && tight<events*.82,"Diffuser angular spread");
    o.dispersion=true;
    o.haze=o.dust=o.plates[0].diffusion=.08;
    int combined=0;
    for(int model=0;model<int(sizeof(profiles)/sizeof(*profiles));++model){
        o.model=model;
        lens.setup(o);
        for(int j=0;j<1024;++j){
            auto r=lens.sample(17,11,j/1024.,.7,81,j);
            checkRay(r);
            if(!r.rgb[r.band] || r.draws[0].direction.z==1)continue;
            if(r.scatterDirection.z!=1)++combined;
            auto same=lens.differential(r,17,11);
            auto delta=same.d-r.ray.d;
            require(delta.dot(delta)<1.e-16,"Plate differential resampled");
        }
    }
    require(combined>50,"Missing simultaneous plate and contamination scattering");
}
static void asphericSurface(){
    // US3958864, example 20. Use the normalized prescription directly
    // to independently check the scaling, intersection and Snell tangent.
    const auto& lens=profiles[14];
    constexpr int i=13;
    const auto& surface=lens.surfaces[i];
    const double scale=surface.r/(-3.57110);
    require(std::abs(scale-28)<.001 && surface.quartic<0,"Wrong aspheric surface");
    Transfer g;
    g.setup(587.56,lens);
    for(double h:{0.,.12,.28,.39}){
        const double sag=h*h/(-2*3.57110)-.2853254*std::pow(h,4);
        const double slope=h/(-3.57110)-4*.2853254*h*h*h;
        Ray r={{h*scale,0,surface.z-3},{0,0,1}};
        require(g.surface(r,i,false),"Asphere axial intersection");
        require(std::abs(r.p.z-surface.z-scale*sag)<1.e-8,"Asphere sag");
        require(std::abs(g.index[i]*(r.d.x+slope*r.d.z)-slope)<1.e-9,"Asphere normal");
        r.p=r.p+r.d*2;
        r.d=r.d*(-1.);
        require(g.surface(r,i,true) && std::abs(r.d.x)<1.e-9,"Asphere reverse trace");
    }
    Ray outside={{lens.clearRadius[i]+.01,0,surface.z-3},{0,0,1}};
    require(!g.surface(outside,i,false),"Asphere aperture clipping");
}
// Regression bounds for the 85 mm fit, not measurements of a historic lens.
static void ciroTriplet(){
    Lens lens;
    Options o{3.5,1219.2};
    o.model=18;
    lens.setup(o);
    // Reverse trace to the focus plane and measure spread about the
    // weighted centroid, so distortion isn't counted as defocus.
    auto rms=[&](double field){
        double sum=0;
        V mean{};
        double second=0;
        for(int i=0;i<2048;++i){
            auto s=lens.sample(field,0,(i+.5)/2048,fraction(i*.618033989+.5),11,i);
            checkRay(s);
            const auto& ray=s.ray;
            V hit=ray.p+ray.d*((-o.focus-ray.p.z)/ray.d.z);
            hit.z=0;
            sum+=s.rgb[0];
            mean=mean+hit*s.rgb[0];
            second+=hit.dot(hit)*s.rgb[0];
        }
        return std::sqrt(second/sum-mean.dot(mean)/(sum*sum));
    };
    const double center=rms(0),edge=rms(21.6);
    require(center<.4 && edge>2.4*center && edge<1.35,"85 mm focus falloff");
    // At a background plane the outer cone compresses towards the rim
    // of the highlight without folding back over the disk.
    auto radius=[&](double u){
        const auto r=lens.sample(0,0,0,u*u,11,0).ray;
        return std::abs(r.p.x+r.d.x*(-2500.-r.p.z)/r.d.z);
    };
    const double half=radius(.5),outer=radius(.9),rim=radius(.9999);
    require(half<outer && outer<rim && rim-outer<.15*(outer-half),"85 mm highlight rim");
    std::printf("85 mm subject-plane RMS %.4f mm center, %.4f mm at 21.6 mm field\n",center,edge);
}
static void otherModels(){
    Lens lens;
    int id=0;
    for(const auto& p:profiles){
        std::printf("Model %d, %g mm f/%g, %d surfaces\n",id,p.focal,p.wide,p.count);
        Transfer g;
        g.setup(587.56,p);
        double a=1,c=0;
        g.paraxial(a,c);
        require(std::abs(-1/c-p.focal)<.003,"Wrong model focal length");
        // Normalization alone can hide an incorrect radius or gap. Track
        // the back focus of the Japanese, German and TLR prescriptions independently.
        if(id>=10 && id<=19){
            constexpr double backFocus[]={37.2320,35.1293,39.4659,42.2558,
                                          38.0845,37.3310,35.4976,56.0011,
                                          67.2203,94.1589};
            require(std::abs(-a/c-backFocus[id-10])<.003,"Profile back focus");
            for(double fill:{.25,.75,.999}){
                const double x=fill*p.focal/(2*p.wide);
                Ray r={{x,0,-1},{0,0,1}};
                for(int j=0;j<p.count;++j)require(g.surface(r,j,false),"Clipped axial entrance ray");
                r.p=r.p+r.d*10;
                r.d=r.d*(-1.);
                for(int j=p.count-1;j>=0;--j)require(g.surface(r,j,true),"Reverse entrance ray");
                require(std::abs(r.p.x-x)<1.e-8 && std::abs(r.d.x)<1.e-9,"Profile reversibility");
            }
        }
        for(int i=1;i<p.count;++i)for(int j=0;j<=100;++j){
            const double h=std::min(p.clearRadius[i-1],p.clearRadius[i])*j/100;
            auto sag=[&](int s){
                auto cap=p.surfaces[s];
                if(cap.quartic)return cap.z+h*h*(.5/cap.r+cap.quartic*h*h);
                return cap.z+h*h/(cap.r*(1+std::sqrt(1-h*h/(cap.r*cap.r))));
            };
            require(sag(i-1)<sag(i),"Model surface collision");
            if(i==p.split)require(sag(i-1)<p.stopZ && p.stopZ<sag(i),"Model stop collision");
        }
        for(double focus:{500.,605.,850.,1.e10})for(double stop:{p.wide,11.,16.}){
            Options o{stop,focus,17.};
            o.model=id;
            lens.setup(o);
            const auto center=lens.sample(0,0,0,.00001,0,0);
            checkRay(center);
            const double actual=lens.focusDistance();
            const double expected=id==8?std::max(focus,574.898158):
                                  (id==18 || id==19)?std::max(focus,914.4):focus;
            require(std::abs(actual-expected)<.001,"Unexpected focus limit");
            V hit=center.ray.p+center.ray.d*((-actual-center.ray.p.z)/center.ray.d.z);
            require(std::abs(hit.x/actual)<1.e-7,"Incorrect model focus");
            double energy=0,corner=0;
            for(int j=0;j<512;++j){
                const double u=j/512.,v=fraction(j*.618033989);
                auto s=lens.sample(0,0,u,v,10,j);
                auto edge=lens.sample(18,12,u,v,10,j);
                checkRay(s);checkRay(edge);
                energy+=s.rgb[0];corner+=edge.rgb[0];
            }
            std::printf("  focus %g  f/%g  center %.5f  corner %.5f\n",actual,std::max(stop,p.wide),energy/512,corner/512);
            require(energy>0 && corner>0 && corner<energy,"Model field falloff");
            if(focus>1.e9)require(std::abs(energy/512-p.transmission)<.04,"Model transmission");
            o.dispersion=true;o.dust=.02;o.haze=.02;
            o.plateCount=1;
            o.plates[0].thickness=2;o.plates[0].diffusion=.03;o.plates[0].diffusionProfile=id%3;
            lens.setup(o);
            for(int j=0;j<120;++j){
                auto s=lens.sample(18,12,j/120.,.998,37,j);
                checkRay(s);
                auto d=lens.differential(s,18.05,12);
                require(s.band<3 && std::abs(d.d.dot(d.d)-1)<1.e-8,"Model differential");
            }
        }
        ++id;
    }
    bool rejected=false;
    try{Options bad;bad.model=id;lens.setup(bad);}catch(const std::runtime_error&){rejected=true;}
    require(rejected,"Unknown model accepted");
}
int main(){
    std::setvbuf(stdout,nullptr,_IONBF,0);
    asphericSurface();
    otherModels();
    ciroTriplet();
    cardinal();
    focusing();
    apertureSeries();
    differentials();
    contamination();
    frontFilter();
    plateOptics();
    accessories();
    Lens lens;
    for(double f : {2.,2.8,4.,8.,16.}){
        lens.setup({f,1.e10});
        std::printf("f/%g  back %g  stop radius %g\n",f,lens.back(),lens.stop());
        double previous=1.;
        for(double x:{0.,10.,18.,21.63}){
            double g=0,xx=0,yy=0,m=0,m2=0;
            for(int i=0;i<4096;++i){
                auto r=lens.sample(x,0,i/4096.,fraction(i*.618033989),7,i);
                checkRay(r);
                g+=r.rgb[0];
                auto p=r.ray.p;
                xx+=p.x*p.x;yy+=p.y*p.y;m+=p.x;
                m2+=std::pow(r.ray.d.x/r.ray.d.z-x/focal,2)+std::pow(r.ray.d.y/r.ray.d.z,2);
            }
            const double sx=std::sqrt(xx/4096-std::pow(m/4096,2)),sy=std::sqrt(yy/4096);
            require(g/4096<previous && g>0,"Illumination falloff");
            previous=g/4096;
            if(f==2 && x>21)require(sx<sy*.8,"Corner clipping");
            if(f==2 && x==0)require(std::abs(sx-sy)<.01 && std::abs(previous-.82)<.02,"On-axis pupil");
            std::printf("  %5.2f gain %.5f pupil std %.3f x %.3f rms vs rectilinear %.4f mm\n",
                x,g/4096,sx,sy,std::sqrt(m2/4096)*focal);
        }
    }
    return 0;
}
