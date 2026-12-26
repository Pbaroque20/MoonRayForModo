// SPDX-License-Identifier: Apache-2.0
// Research build. See NOTES.md before interpreting a profile as calibrated.
#pragma once
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <stdexcept>
#include "mie_data.inc"
#include "vintage_profiles.h"

namespace lenstrace { struct Table; } // lens_table.h
namespace helios {
constexpr double pi=3.14159265358979323846;
struct V {
    double x,y,z;
    V operator+(V b)const{return {x+b.x,y+b.y,z+b.z};}
    V operator-(V b)const{return {x-b.x,y-b.y,z-b.z};}
    V operator*(double k)const{return {x*k,y*k,z*k};}
    double dot(V b)const{return x*b.x+y*b.y+z*b.z;}
    V unit()const{return *this*(1/std::sqrt(dot(*this)));}
    V cross(V b)const{return {y*b.z-z*b.y,z*b.x-x*b.z,x*b.y-y*b.x};}
};
struct Ray {V p,d;};
constexpr int maxPlates=4;
struct PlateDraw {
    V direction{0,0,1};
    int path=0; // -1 returns off the preceding surface, 1 and 2 are internal round trips
};
struct Result {
    Ray ray;
    double rgb[3];
    double pupil;
    // Hold these fixed when tracing the neighboring raster positions.
    double rearX=0,rearY=0;
    int band=3;
    V scatterDirection{0,0,1};
    PlateDraw draws[maxPlates]{};
};
struct Transfer {
    const Profile* design=&profiles[0];
    double index[maxSurfaces];
    // Two-term Cauchy interpolation through nd and the Abbe spread.
    void setup(double nm,const Profile& p=profiles[0]){
        design=&p;
        const double fraction=(1/(nm*nm)-1/(587.56*587.56))/(1/(486.13*486.13)-1/(656.27*656.27));
        for(int i=0;i<design->count;++i){
            const auto& s=design->surfaces[i];
            index[i]=s.vd?s.nd+fraction*(s.nd-1)/s.vd:1.;
        }
    }
    bool surface(Ray& ray,int i,bool reverse,bool clip=true)const{
        const auto& s=design->surfaces[i];
        const double k=1/s.r;
        V p=ray.p; p.z-=s.z;
        V normal;
        if(s.quartic==0){
            const double h=ray.d.z-k*p.dot(ray.d);
            const double f=k*p.dot(p)-2*p.z;
            const double det=h*h-k*f;
            if(det<=0)return false;
            const double t=f/(h+(reverse?-1.:1.)*std::sqrt(det));
            if(!(t>=-1.e-7))return false;
            ray.p=ray.p+ray.d*t;
            normal={-ray.p.x*k,-ray.p.y*k,1-k*(ray.p.z-s.z)};
        }else{
            // The polynomial specifies the full sag. Start on the vertex
            // plane and use the analytic normal for Newton and Snell.
            if(std::abs(ray.d.z)<1.e-10)return false;
            double t=-p.z/ray.d.z;
            for(int iteration=0;;++iteration){
                const V q=p+ray.d*t;
                const double h2=q.x*q.x+q.y*q.y;
                const double residual=q.z-h2*(.5*k+s.quartic*h2);
                const double slope=k+4*s.quartic*h2;
                normal={-q.x*slope,-q.y*slope,1};
                if(std::abs(residual)<1.e-10)break;
                const double deriv=normal.dot(ray.d);
                if(iteration>=8 || !(std::abs(deriv)>1.e-10))return false;
                t-=residual/deriv;
            }
            if(!(t>=-1.e-7))return false;
            ray.p=ray.p+ray.d*t;
            normal=normal.unit();
        }
        const double clear=design->clearRadius[i];
        if(clip && ray.p.x*ray.p.x+ray.p.y*ray.p.y>clear*clear)return false;
        normal=normal*(reverse?1.:-1.);
        const double ci=-normal.dot(ray.d);
        const double q=(i?index[i-1]:1.)/index[i];
        const double eta=reverse?1/q:q;
        const double ct=1-eta*eta*(1-ci*ci);
        if(!(ci>0 && ct>0))return false;
        ray.d=ray.d*eta+normal*(eta*ci-std::sqrt(ct));
        return true;
    }
    // Object-side height and slope to image-side height and slope.
    void paraxial(double& x,double& slope)const{
        double n=1,z=0;
        for(int i=0;i<design->count;++i){
            const auto& s=design->surfaces[i];
            x+=(s.z-z)*slope;
            slope=(n*slope-(index[i]-n)*x/s.r)/index[i];
            n=index[i];z=s.z;
        }
    }
};

inline uint32_t mix(uint32_t x){
    x^=x>>16; x*=0x7feb352dU; x^=x>>15; x*=0x846ca68bU; return x^(x>>16);
}
inline double uniform(uint32_t key){return (mix(key)+.5)/4294967296.;}
inline double fraction(double v){return v-std::floor(v);}
struct Plate {
    double diffusion=0;
    double transmission[3]={1,1,1};
    int diffusionProfile=0;
    double thickness=0,spacing=5,reflection=1;
    bool ghosts=true;
    double diameter=0,depth=0; // Clear bore and lip extension, mm
};
struct Options {
    double fstop=2, focus=2000, rotation=0, haze=0,dust=0;
    bool dispersion=false, exposure=false;
    int model=0;
    double compensation=0;
    double hoodLength=0,hoodRear=52,hoodFront=0;
    int plateCount=0;
    Plate plates[maxPlates]{};
};

class Lens {
    // Writes a set-up lens as lens_trace.h has it for graphics cards.
    friend struct lenstrace::Table;
    Transfer glass[4];
    Options opt;
    const Profile* design=&profiles[0];
    double sensor, barrel, apothem;
    double bladeX[8],bladeY[8];
    static constexpr int fields=96;
    double chief[4][fields+1];
    double correction[4][fields+1];
    double rearZ[maxPlates],lipZ[maxPlates],hoodZ;
    static bool inside(V p,double diameter){
        return diameter==0 || p.x*p.x+p.y*p.y<=.25*diameter*diameter;
    }
    // The interior of a circular cylinder or truncated cone is convex.
    // Testing both ends bounds the entire straight segment.
    bool hoodPasses(const Ray& r)const{
        if(opt.hoodLength==0)return true;
        return inside(at(r,hoodZ),opt.hoodRear) &&
               inside(at(r,hoodZ-opt.hoodLength),opt.hoodFront);
    }
    static V at(const Ray& r,double z){return r.p+r.d*((z-r.p.z)/r.d.z);}
    Ray launch(double sx,double sy,double x,double y)const{
        return {{sx,sy,design->length()+sensor},V{x-sx,y-sy,-sensor}.unit()};
    }
    // Height on the iris of an axial, parallel ray entering the front group.
    double stopHeight(double radius)const{
        Ray r={{radius,0,-1},{0,0,1}};
        for(int i=0;i<design->split;++i)
            if(!glass[3].surface(r,i,false))throw std::runtime_error("VintageCamera aperture calibration failed");
        return at(r,design->stopZ).x;
    }
    void calibrateIris(){
        const double wide=design->focal/(2*design->wide);
        barrel=apothem=stopHeight(wide);
        if(opt.fstop<=design->wide)return;
        // Set the blade distance for an equal-area entrance pupil. The
        // front group distorts the iris, so solve in object space. Only
        // one half-blade sector is needed by symmetry. Near full aperture the
        // circular barrel still clips the corners.
        constexpr int slices=48;
        double cosine[slices];
        for(int i=0;i<slices;++i)cosine[i]=std::cos((i+.5)*pi/(design->blades*slices));
        const double target=design->focal/(2*opt.fstop);
        double low=0,high=barrel;
        for(int j=0;j<24;++j){
            const double side=(low+high)*.5;
            double area=0;
            for(double c:cosine){
                const double limit=side/c;
                double a=0,b=wide;
                if(limit<barrel){
                    for(int k=0;k<22;++k){
                        const double mid=(a+b)*.5;
                        if(stopHeight(mid)<limit)a=mid;else b=mid;
                    }
                }
                area+=b*b;
            }
            if(area<slices*target*target)low=side;else high=side;
        }
        apothem=(low+high)*.5;
    }
    bool aperture(const V& p)const{
        if(p.x*p.x+p.y*p.y>barrel*barrel)return false;
        if(opt.fstop<=design->wide)return true;
        for(int i=0;i<design->blades/2;++i)
            if(std::abs(p.x*bladeX[i]+p.y*bladeY[i])>apothem)return false;
        return true;
    }
    double intercept(double sx,double x,int band)const{
        Ray r=launch(sx,0,x,0);
        for(int i=design->count-1;i>=design->split;--i)
            if(!glass[band].surface(r,i,true,false))throw std::runtime_error("VintageCamera chief ray missed rear group");
        return at(r,design->stopZ).x;
    }
    static V deflect(V dir,V local){
        if(local.z==1)return dir;
        const V x=dir.cross({0,1,0}).unit(),y=dir.cross(x);
        return (dir*local.z+x*local.x+y*local.y).unit();
    }
    // Snell transmission through a parallel plate. The table gives
    // internal scattering angles. A trapped ray contributes no light.
    static V enterPlate(V dir){
        return {dir.x/1.5,dir.y/1.5,-std::sqrt(1-(1-dir.z*dir.z)/2.25)};
    }
    static V exitPlate(V dir){
        double z2=1-2.25*(dir.x*dir.x+dir.y*dir.y);
        if(dir.z>=0 || z2<=1.e-10)return {0,0,1};
        return {dir.x*1.5,dir.y*1.5,-std::sqrt(z2)};
    }
    // Unpolarized Fresnel reflectance on the air side of an interface.
    static double fresnel(double cosine,double n){
        const double c=std::clamp(cosine,0.,1.);
        const double t=std::sqrt(1-(1-c*c)/(n*n));
        const double s=(c-n*t)/(c+n*t),p=(n*c-t)/(n*c+t);
        return .5*(s*s+p*p);
    }
    // Oversample faint ghosts independently of the Mie draw.
    int choosePath(int i,uint32_t seed,double* rgb)const{
        const auto& p=opt.plates[i];
        if(!p.ghosts || p.thickness==0 || p.reflection==0)return 0;
        const bool returns=i==0 || (opt.plates[i-1].thickness>0 && opt.plates[i-1].reflection>0);
        const double u=uniform(seed);
        const int path=u<.025?(returns?-1:0):(u<.05?1:(u<.052?2:0));
        const double probability=path==0?(returns?.948:.973):(path==2?.002:.025);
        for(int c=0;c<3;++c)rgb[c]/=probability;
        return path;
    }
    bool approach(Ray& r,int i,int path,int band,double* rgb)const{
        const auto& p=opt.plates[i];
        // Preserve the original thin-sheet launch point for old scenes.
        if(!p.thickness && !p.diameter && opt.plateCount==1 && !opt.hoodLength)return true;
        if(r.d.z>=-1.e-5)return false;
        r.p=at(r,rearZ[i]);
        if(rgb && !inside(r.p,p.diameter))return false;
        if(path==-1){
            const double bounce=p.reflection*fresnel(-r.d.z,1.5);
            r.d.z=-r.d.z;
            double power;
            if(i>0){
                // A single return from the previous glass-air interface.
                const auto& prev=opt.plates[i-1];
                if(rgb && !inside(at(r,lipZ[i-1]),prev.diameter))return false;
                r.p=at(r,rearZ[i-1]-prev.thickness);
                if(rgb && !inside(r.p,prev.diameter))return false;
                power=bounce*prev.reflection*fresnel(r.d.z,1.5);
                r.d.z=-r.d.z;
                if(rgb && !inside(at(r,lipZ[i-1]),prev.diameter))return false;
            }else{
                const auto incident=r.d;
                if(!glass[band].surface(r,0,false,rgb!=nullptr))return false;
                const auto& front=design->surfaces[0];
                const V normal={-r.p.x/front.r,-r.p.y/front.r,1-(r.p.z-front.z)/front.r};
                const double ci=incident.dot(normal);
                r.d=incident-normal*(2*ci);
                if(r.d.z>=-1.e-5)return false;
                power=bounce*fresnel(ci,glass[band].index[0]);
            }
            if(rgb)for(int c=0;c<3;++c)rgb[c]*=power;
            r.p=at(r,rearZ[i]);
            if(rgb && !inside(r.p,p.diameter))return false;
        }
        return true;
    }
    bool throughPlate(Ray& r,int i,const PlateDraw& draw,double* rgb)const{
        if(r.d.z>=-1.e-5)return false;
        const auto& p=opt.plates[i];
        if(p.thickness==0){
            if(draw.direction.z!=1)r.d=exitPlate(deflect(enterPlate(r.d),draw.direction));
            if(rgb)for(int c=0;c<3;++c)rgb[c]*=p.transmission[c];
        }else{
            // Unfold internal round trips in the transverse plane. Each
            // half of the scattering path must fit inside the clear bore.
            const V in=enterPlate(r.d),out=deflect(in,draw.direction);
            const V exit=exitPlate(out);
            if(exit.z>=-1.e-5)return false;
            const int bounces=2*std::max(0,draw.path);
            const double before=.5/(-in.z),after=(.5+bounces)/(-out.z);
            if(rgb && !inside(r.p+in*(before*p.thickness),p.diameter))return false;
            r.p=r.p+(in*before+out*after)*p.thickness;
            r.p.z=rearZ[i]-p.thickness;
            if(rgb){
                if(!inside(r.p,p.diameter))return false;
                const double ri=p.reflection*fresnel(-r.d.z,1.5);
                const double ro=p.reflection*fresnel(-exit.z,1.5);
                double power=(1-ri)*(1-ro);
                for(int j=0;j<bounces;++j)power*=ro;
                for(int c=0;c<3;++c){
                    const double ext=diffuserMie[p.diffusionProfile*3+c][0];
                    const double extra=bounces?std::exp(-p.diffusion*ext*bounces/(-out.z)):1.;
                    rgb[c]*=power*extra*std::pow(p.transmission[c],before+after);
                }
            }
            r.d=exit;
        }
        return r.d.z<-1.e-5 && (!rgb || !p.diameter || inside(at(r,lipZ[i]),p.diameter));
    }
    void scatter(Result& result,uint32_t seed,int slot=-1)const {
        const Plate* plate=slot<0?nullptr:&opt.plates[slot];
        if(!plate && opt.haze==0 && opt.dust==0)return;
        const V incident=plate?enterPlate(result.ray.d):result.ray.d;
        const auto* first=plate?diffuserMie+3*plate->diffusionProfile:mie;
        // A thin effective sheet just outside the front element. Values are
        // projected area fractions. Single interaction, with Beer extinction.
        double power[3][3]={},prob[3]={};
        for(int c=0;c<3;++c){
            const double h=(plate?plate->diffusion:opt.haze)/(-incident.z);
            const double d=plate?0:opt.dust/(-incident.z);
            const double tau=h*first[c][0]+d*mie[c+3][0];
            const double common=tau>0?-std::expm1(-tau)/tau:1;
            power[0][c]=std::exp(-tau);
            power[1][c]=h*first[c][1]*common;
            power[2][c]=d*mie[c+3][1]*common;
            for(int j=0;j<3;++j)prob[j]+=power[j][c]/3;
        }
        const double total=prob[0]+prob[1]+prob[2];
        const double u=uniform(seed)*total;
        const int j=u<prob[0]?0:(!prob[2] || u<prob[0]+prob[1]?1:2);
        for(int c=0;c<3;++c)result.rgb[c]*=power[j][c]*total/prob[j];
        if(!j)return;
        // Sample a mixture of the three normalized RGB phases. The CDF
        // contains bin integrals in solid angle, including the forward peak.
        const auto* rows=j==1?first:mie+3;
        const double target=uniform(seed+1);
        int lo=0,hi=4096;
        auto cdf=[&](int i){return i?(rows[0][i+1]+rows[1][i+1]+rows[2][i+1])/3.:0.;};
        while(hi-lo>1){int mid=(hi+lo)/2;if(cdf(mid)<target)lo=mid;else hi=mid;}
        const double mass=cdf(hi)-cdf(lo);
        for(int c=0;c<3;++c)result.rgb[c]*=(rows[c][hi+1]-(lo?rows[c][lo+1]:0.))/mass;
        auto mu=[](int i){return std::cos(pi*i*i/(4096.*4096.));};
        const double z=mu(lo)+(mu(hi)-mu(lo))*(target-cdf(lo))/mass;
        const double a=2*pi*uniform(seed+2);
        const double radius=std::sqrt(std::max(0.,1-z*z));
        V& dir=result.ray.d;
        V& local=plate?result.draws[slot].direction:result.scatterDirection;
        local={radius*std::cos(a),radius*std::sin(a),z};
        if(plate)return; // throughPlate replays the draw for all differentials.
        dir=deflect(incident,local);
        // Backscatter is a loss for this front-facing, single-pass model.
        if(dir.z>=-1.e-5){dir={0,0,-1};for(double& v: result.rgb)v=0;}
    }
public:
    double back()const{return sensor;}
    double stop()const{return std::min(barrel,apothem/std::cos(pi/design->blades));}
    double focalLength()const{return design->focal;}
    double focusDistance()const{return opt.focus;}
    void setup(Options options){
        opt=options;
        design=&profile(opt.model);
        opt.fstop=std::clamp(opt.fstop,design->wide,16.);
        opt.focus=std::max(design->minFocus,opt.focus);
        opt.haze=std::clamp(opt.haze,0.,.1);
        opt.dust=std::clamp(opt.dust,0.,.1);
        opt.compensation=std::clamp(opt.compensation,0.,1.);
        opt.hoodLength=std::clamp(opt.hoodLength,0.,300.);
        opt.hoodRear=std::clamp(opt.hoodRear,.1,500.);
        opt.hoodFront=opt.hoodFront>0?std::clamp(opt.hoodFront,.1,500.):opt.hoodRear;
        if(opt.plateCount<0 || opt.plateCount>maxPlates)
            throw std::runtime_error("Invalid vintage filter count");
        hoodZ=0;
        for(int i=0;i<opt.plateCount;++i){
            auto& p=opt.plates[i];
            p.diffusion=std::clamp(p.diffusion,0.,.1);
            if(p.diffusionProfile<0 || p.diffusionProfile>=3)
                throw std::runtime_error("Unknown diffuser profile");
            p.thickness=std::clamp(p.thickness,0.,12.);
            p.spacing=std::clamp(p.spacing,.1,100.);
            p.reflection=std::clamp(p.reflection,0.,1.);
            p.diameter=std::clamp(p.diameter,0.,500.);
            p.depth=std::clamp(p.depth,0.,100.);
            for(double& t:p.transmission)t=std::clamp(t,0.,1.);
            rearZ[i]=hoodZ-p.spacing;
            lipZ[i]=rearZ[i]-p.thickness-p.depth;
            hoodZ=lipZ[i];
        }
        for(int i=0;i<design->blades/2;++i){
            double angle=opt.rotation*pi/180+2*pi*i/design->blades;
            bladeX[i]=std::cos(angle);bladeY[i]=std::sin(angle);
        }
        glass[0].setup(610,*design);glass[1].setup(545,*design);
        glass[2].setup(455,*design);glass[3].setup(587.56,*design);
        // Solve for film position for the specified distance from film to
        // subject. Unit focusing moves the entire optical block.
        double A=1,C=0,B=0,D=1;
        glass[3].paraxial(A,C);glass[3].paraxial(B,D);
        // Newton's conjugate equation xx'=f^2, with x+x' fixed by the
        // film-to-subject distance. Use the smaller, stable extension root.
        // The 135 mm telephoto cannot reach 0.5 m by translating the block.
        const double focal=-1/C,back=-A/C,front=-D/C;
        const double fixed=design->length()+front+back;
        opt.focus=std::max(opt.focus,fixed+2*focal);
        const double span=opt.focus-fixed;
        sensor=back+2*focal*focal/(span+std::sqrt(std::max(0.,span*span-4*focal*focal)));
        calibrateIris();
        for(int b=0;b<4;++b)for(int i=0;i<=fields;++i){
            const double sx=i*design->fieldRadius/fields;
            // Extend the previous field's solution. A fixed fraction of
            // field height can miss a small triplet's rear group entirely.
            double x=i>=2?2*chief[b][i-1]-chief[b][i-2]:sx*.28;
            for(int s=0;s<6;++s){
                double e=intercept(sx,x,b);
                x-=.001*e/(intercept(sx,x+.001,b)-e);
            }
            chief[b][i]=x;
        }
        if(opt.compensation>0)calibrateFalloff();
    }
private:
    // Film to object, sampling a polar slice of the visible exit pupil.
    // The radius depends on azimuth and field, so use its Jacobian.
    Result pupilSample(double sx,double sy,double u,double v,int band)const{
        const double field=std::sqrt(sx*sx+sy*sy);
        const double f=std::min(double(fields),field*fields/design->fieldRadius);
        const int i=std::min(fields-1,int(f));
        const double a=(chief[band][i]+(chief[band][i+1]-chief[band][i])*(f-i))/std::max(1.e-12,field);
        const double dx=std::cos(2*pi*u),dy=std::sin(2*pi*u);
        auto trace=[&](double rho,Ray& ray){
            ray=launch(sx,sy,sx*a+rho*dx,sy*a+rho*dy);
            for(int k=design->count-1;k>=0;--k){
                if(k==design->split-1 && !aperture(at(ray,design->stopZ)))return false;
                if(!glass[band].surface(ray,k,true))return false;
            }
            return true;
        };
        Ray ray;
        double lo=0,hi=25;
        for(int j=0;j<15;++j){
            const double mid=(lo+hi)*.5;
            if(trace(mid,ray))lo=mid;else hi=mid;
        }
        const double r=lo*std::sqrt(std::clamp(v,0.,1.));
        if(lo==0 || !trace(r,ray))return {{{0,0,0},{0,0,-1}},{0,0,0},0};
        const double cx=sx*(a-1)+r*dx,cy=sy*(a-1)+r*dy;
        const double cos2=1/(1+(cx*cx+cy*cy)/(sensor*sensor));
        const double ref=opt.exposure?2.:opt.fstop;
        const double gain=design->transmission*4*ref*ref*lo*lo*cos2*cos2/(sensor*sensor);
        return {ray,{gain,gain,gain},lo,sx*a+r*dx,sy*a+r*dy,band};
    }
    // Only the clean lens contributes to this radial flat field. Recompute
    // at camera setup for the current focus, iris and spectral bands.
    void calibrateFalloff(){
        constexpr int samples=256;
        const int first=opt.dispersion?0:3,last=opt.dispersion?2:3;
        for(int band=first;band<=last;++band){
            double center=0;
            for(int k=0;k<=fields;++k){
                double radius=design->fieldRadius*k/fields,sum=0;
                for(int j=0;j<samples;++j){
                    // Average across a blade sector when stopped down.
                    const double angle=opt.fstop<=design->wide?0:
                        2*pi*fraction(j*.41421356237)/design->blades;
                    sum+=pupilSample(radius*std::cos(angle),radius*std::sin(angle),
                                     (j+.5)/samples,fraction(j*.61803398875+.5),band).rgb[0];
                }
                if(k==0)center=sum;
                // Limit noise amplification in almost fully occluded fields.
                const double ratio=sum>0?std::clamp(center/sum,1.,32.):32.;
                correction[band][k]=std::pow(ratio,opt.compensation);
            }
        }
    }
public:
    Result sample(double sx,double sy,double u,double v,uint32_t pixel,uint32_t sampleNo)const{
        const int band=opt.dispersion?int((sampleNo+mix(pixel)%3)%3):3;
        auto out=pupilSample(sx,sy,u,v,band);
        if(!out.pupil)return out;
        if(opt.compensation>0){
            const double f=std::min(double(fields),std::sqrt(sx*sx+sy*sy)*fields/design->fieldRadius);
            const int k=std::min(fields-1,int(f));
            const auto& lut=correction[band];
            const double factor=lut[k]+(lut[k+1]-lut[k])*(f-k);
            for(double& c:out.rgb)c*=factor;
        }
        if(band!=3)for(int c=0;c<3;++c)out.rgb[c]*=c==band?3:0;
        const auto seed=mix(pixel^mix(sampleNo+137));
        const Ray clean=out.ray;
        scatter(out,seed);
        bool ok=true;
        for(int i=0;i<opt.plateCount && ok;++i){
            auto& draw=out.draws[i];
            const uint32_t key=seed^(0x9e3779b9u*uint32_t(i));
            draw.path=choosePath(i,mix(key^0x699a42efu),out.rgb);
            ok=approach(out.ray,i,draw.path,band,out.rgb);
            if(ok && opt.plates[i].diffusion>0)scatter(out,mix(key^0xc28e31a9u),i);
            if(ok)ok=throughPlate(out.ray,i,draw,out.rgb);
        }
        if(!ok || !hoodPasses(out.ray)){
            out.ray=clean;
            for(double& v:out.rgb)v=0;
        }
        // Coordinates relative to the film. The scene looks along -Z.
        out.ray.p.z-=design->length()+sensor;
        return out;
    }
    // Differentiate the optical mapping at the main ray's rear-plane
    // point. Aperture clipping is a visibility decision for the main
    // sample only. A neighboring ray crossing a blade must not jump to
    // another pupil position or choose another scattering event.
    Ray differential(const Result& main,double sx,double sy)const{
        if(!main.pupil || !(main.rgb[0]+main.rgb[1]+main.rgb[2]>0))return main.ray;
        Ray r=launch(sx,sy,main.rearX,main.rearY);
        for(int k=design->count-1;k>=0;--k)
            if(!glass[main.band].surface(r,k,true,false))return main.ray;
        r.d=deflect(r.d,main.scatterDirection);
        if(r.d.z>=-1.e-5)return main.ray;
        for(int i=0;i<opt.plateCount;++i){
            const auto& draw=main.draws[i];
            if(!approach(r,i,draw.path,main.band,nullptr) ||
               !throughPlate(r,i,draw,nullptr))return main.ray;
        }
        r.p.z-=design->length()+sensor;
        return r;
    }
};
} // namespace helios
