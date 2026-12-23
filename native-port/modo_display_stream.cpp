// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Private binary pipe display worker. Keep OIIO/OCIO outside Modo's DLL namespace.
#include <OpenImageIO/imagebuf.h>
#include <OpenImageIO/imagebufalgo.h>
#include <OpenImageIO/color.h>
#include <iostream>
#include <sstream>
#include <vector>
#include <cmath>
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <fcntl.h>
#include <thread>
#include <io.h>
#include <windows.h>
using namespace OIIO;
// The shared-memory request (the kit's display_async; it looks for this text in the program before it asks): the
// picture in one named mapping, its 8-bit result written to another, and only a few bytes through the pipes. Through
// the pipes a drag's picture went in Qt's chunks, each when Modo's busy event loop let it: 112 to 172 ms a picture.
static const char sharedRequest[]="modo-display-shared-v1";
// A named mapping of at least bytes, its view, or nullptr.
static void* openShared(const std::string& name,size_t bytes,HANDLE& handle){
 handle=OpenFileMappingA(FILE_MAP_READ|FILE_MAP_WRITE,FALSE,name.c_str());if(!handle)return nullptr;
 void* view=MapViewOfFile(handle,FILE_MAP_READ|FILE_MAP_WRITE,0,0,bytes);if(!view){CloseHandle(handle);handle=nullptr;}
 return view;
}
static bool readBytes(void* p,size_t n){return bool(std::cin.read(static_cast<char*>(p),n));}
// [begin, end) of n items on every core, a share each: a drag's pictures come one after another and the processor is
// free while MoonLightIPR renders on the graphics card.
template<class F> static void parallelRange(size_t n,F f){
 const unsigned t=std::max(1u,std::thread::hardware_concurrency());
 if(n<65536 || t==1){f(size_t(0),n);return;}
 const size_t chunk=(n+t-1)/t;std::vector<std::thread> threads;
 for(unsigned k=0;k<t;++k){const size_t a=k*chunk,b=std::min(n,a+chunk);if(a>=b)break;threads.emplace_back([=]{f(a,b);});}
 for(auto& thread:threads)thread.join();
}
// Ends the image library's threads before the program ends, on every way out of main. Windows stops a program's threads
// where they stand and only then takes its libraries down, and this library can wait there for ever for one of them (its
// documentation of OIIO::shutdown): about one run in three stayed behind once its pipe had closed. The kit ends the
// program itself, but a Modo that has crashed does not.
struct ImageLibraryThreads{~ImageLibraryThreads(){OIIO::shutdown();}};
int main(int argc,char** argv){
 ImageLibraryThreads last;  // before all that uses the library, so that it goes after it
 _setmode(_fileno(stdin),_O_BINARY);_setmode(_fileno(stdout),_O_BINARY);
 if(argc!=12)return 2;
 const std::string kind=argv[1],view=argv[2],space=argv[4],lut=argv[5],placement=argv[6];
 const float gain=std::exp2(std::stof(argv[3]));
 float matrix[9];std::istringstream matrixInput(argv[11]);
 for(float& v:matrix)if(!(matrixInput>>v) || !std::isfinite(v))return 2;
 ColorConfig config(argv[7]);
 attribute("threads",int(std::max(2u,std::thread::hardware_concurrency())));
 for(;;){
  uint32_t header[3];if(!readBytes(header,sizeof(header)))return 0;
  try{
   uint32_t w=header[0],h=header[1],pathBytes=header[2];
   ImageBuf source;std::vector<float> rgb;
   // shared: "<sharedRequest> <input mapping> <output mapping> <width> <height>" after a header of 0, 0 and its length.
   // A request of 0, 0 and a text is a file's path, or the shared request where the text begins with its tag.
   std::string outputName,request;
   if(pathBytes){
    if(pathBytes>32768 || w || h)throw std::runtime_error("Invalid file request");
    request.assign(pathBytes,'\0');if(!readBytes(request.data(),pathBytes))return 3;
   }
   if(request.compare(0,sizeof(sharedRequest)-1,sharedRequest)==0){
    std::istringstream words(request);std::string tag,inputName;words>>tag>>inputName>>outputName>>w>>h;
    if(tag!=sharedRequest || inputName.empty() || outputName.empty() || !w || !h || uint64_t(w)*h>512*1024*1024/12)
     throw std::runtime_error("Invalid shared display request");
    HANDLE handle=nullptr;const size_t bytes=size_t(w)*h*12;
    const float* input=static_cast<const float*>(openShared(inputName,bytes,handle));
    if(!input)throw std::runtime_error("Cannot open the shared picture "+inputName);
    // Rows bottom to top, as through the pipe.
    rgb.resize(size_t(w)*h*3);
    for(unsigned y=0;y<h;++y)std::copy(input+size_t(y)*w*3,input+size_t(y+1)*w*3,rgb.begin()+size_t(h-1-y)*w*3);
    UnmapViewOfFile(input);CloseHandle(handle);
    pathBytes=0;
   }
   else if(pathBytes){
    const std::string& path=request;
    ImageBuf input(path);if(!input.init_spec(path,0,0))throw std::runtime_error(input.geterror());
    const auto spec=input.spec();w=spec.width;h=spec.height;
    if(!w || !h || uint64_t(w)*h>512*1024*1024/12 || spec.deep)throw std::runtime_error("Display image exceeds memory limit or is deep");
    if(uint64_t(w)*h*(kind=="cryptomatte"?spec.nchannels:std::min(3,spec.nchannels))>512*1024*1024/4)throw std::runtime_error("Display channels exceed memory limit");
    if(!input.read(0,0,0,(kind=="cryptomatte"?spec.nchannels:std::min(3,spec.nchannels)),true,TypeDesc::FLOAT))throw std::runtime_error(input.geterror());
    if(uint64_t(w)*h*input.nchannels()>512*1024*1024/4)throw std::runtime_error("Display channels exceed memory limit");
    std::vector<float> raw(size_t(w)*h*input.nchannels());
    if(!input.get_pixels(input.roi(),TypeDesc::FLOAT,raw.data()))throw std::runtime_error(input.geterror());
    rgb.resize(size_t(w)*h*3);
    if(kind=="cryptomatte") {
      std::vector<std::pair<int,int>> pairs;
      const auto& names=input.spec().channelnames;
      for(int c=0;c<input.nchannels();++c) {
        const auto& name=names[c];
        if(name.size()!=15 || name.compare(0,11,"Cryptomatte")!=0 || name[13]!='.')continue;
        if(name[14]!='R' && name[14]!='B')continue;
        std::string coverage=name;coverage[14]=name[14]=='R'?'G':'A';
        auto found=std::find(names.begin(),names.end(),coverage);
        if(found!=names.end())pairs.emplace_back(c,int(found-names.begin()));
      }
      if(pairs.empty())throw std::runtime_error("No Cryptomatte ID/coverage channel pairs found");
      for(size_t i=0;i<size_t(w)*h;++i)for(const auto& pair:pairs) {
        float id=raw[i*input.nchannels()+pair.first],coverage=raw[i*input.nchannels()+pair.second];
        if(id==0 || !std::isfinite(coverage) || coverage<=0)continue;
        uint32_t bits;std::memcpy(&bits,&id,sizeof(bits));
        bits^=bits>>16;bits*=0x7feb352du;bits^=bits>>15;bits*=0x846ca68bu;bits^=bits>>16;
        for(int c=0;c<3;++c)rgb[i*3+c]+=std::clamp(coverage,0.f,1.f)*(.2f+.8f*((bits>>(8*c))&255)/255.f);
      }
    } else {
      for(size_t i=0;i<size_t(w)*h;++i)for(int c=0;c<3;++c)
        rgb[i*3+c]=raw[i*input.nchannels()+std::min(c,input.nchannels()-1)];
    }
   }else if(outputName.empty()){
    // A picture of any size, as the renderers hand it over (modo_shared_image.h).
    if(!w || !h)throw std::runtime_error("Invalid pixel dimensions");
    rgb.resize(size_t(w)*h*3);std::vector<float> row(size_t(w)*3);
    for(unsigned y=0;y<h;++y){if(!readBytes(row.data(),row.size()*4))return 3;
     std::copy(row.begin(),row.end(),rgb.begin()+size_t(h-1-y)*w*3);}
   }
   const bool color=!(kind=="cryptomatte" || kind=="normal" || kind=="geometric_normal" || kind=="alpha" || kind=="wireframe" || kind=="depth" || kind=="sample_count" || kind=="time_per_pixel" || kind=="uv" || kind=="motion" || kind=="position");
   // What each pixel gets, decided once for the picture (it was asked of the kind's name at every pixel).
   const bool grey=kind=="alpha" || kind=="wireframe" || kind=="depth" || kind=="sample_count" || kind=="time_per_pixel";
   const bool flat=kind=="uv" || kind=="motion";
   // ACEScg pixels go to Rec.709 before a view that expects that: every view but raw, and an OCIO view whose source
   // is not ACEScg itself, which the host says by naming the space "acescg-ocio".
   const bool toRec709=color && ((space=="acescg" && view!="raw" && view!="ocio") || space=="acescg-ocio");
   parallelRange(rgb.size()/3,[&](size_t begin,size_t end){
    for(size_t i=begin*3;i<end*3;i+=3){
     float* v=rgb.data()+i;
     for(int c=0;c<3;++c)if(!std::isfinite(v[c]))v[c]=0;
     if(grey)v[1]=v[2]=v[0];
     if(flat)v[2]=0;
     if(color){
      if(toRec709){
       const float a=v[0],b=v[1],c=v[2];
       v[0]=matrix[0]*a+matrix[1]*b+matrix[2]*c;
       v[1]=matrix[3]*a+matrix[4]*b+matrix[5]*c;
       v[2]=matrix[6]*a+matrix[7]*b+matrix[8]*c;
      }
      for(int c=0;c<3;++c)v[c]*=gain;
     }
    }
   });
   if(kind=="time_per_pixel"){
    // MoonRay's time per pixel, in seconds, mostly tiny with a few slow pixels far above the rest: shown with the
    // picture's average pixel at a quarter of white, as the plugin's image tool path shows it.
    double total=0;for(size_t i=0;i<rgb.size();i+=3)total+=std::max(0.f,rgb[i]);
    const double average=total/std::max<size_t>(1,rgb.size()/3);
    const float scale=average>0?float(0.25/average):0.f;
    for(float& v:rgb)v=std::clamp(v*scale,0.f,1.f);
   }
   source=ImageBuf(ImageSpec(w,h,3,TypeDesc::FLOAT),rgb.data());
   auto check=[&](bool ok){if(!ok)throw std::runtime_error(source.geterror());};
   if(kind=="depth" || kind=="sample_count" || kind=="position")check(ImageBufAlgo::rangecompress(source,source));
   if(kind=="normal" || kind=="geometric_normal" || kind=="motion" || kind=="position"){
    check(ImageBufAlgo::mul(source,source,0.5f));check(ImageBufAlgo::add(source,source,0.5f));
   }
   if(color){
    if(!lut.empty() && placement=="linear")check(ImageBufAlgo::ociofiletransform(source,source,lut,false,false,&config));
    if(view=="reinhard"){
     for(ImageBuf::Iterator<float> p(source);!p.done();++p)for(int c=0;c<3;++c){float v=std::max(0.f,float(p[c]));p[c]=v/(1.f+v);}
    }
    if(view=="srgb" || view=="reinhard")check(ImageBufAlgo::colorconvert(source,source,"linear","sRGB",false));
    else if(view=="ocio")check(ImageBufAlgo::ociodisplay(source,source,argv[9],argv[10],argv[8],"",false,false,"","",&config));
    if(!lut.empty() && placement=="display")check(ImageBufAlgo::ociofiletransform(source,source,lut,false,false,&config));
   }
   // The picture to 8 bits, read out of the buffer at once and on every core (an iterator went pixel by pixel).
   std::vector<float> shown(size_t(w)*h*3);
   if(!source.get_pixels(source.roi(),TypeDesc::FLOAT,shown.data()))throw std::runtime_error(source.geterror());
   std::vector<unsigned char> result(size_t(w)*h*4);
   parallelRange(size_t(w)*h,[&](size_t begin,size_t end){
    for(size_t i=begin;i<end;++i){
     for(int c=0;c<3;++c){const float v=shown[i*3+c];result[i*4+c]=static_cast<unsigned char>(std::clamp(std::isfinite(v)?v:0.f,0.f,1.f)*255.f+.5f);}
     result[i*4+3]=255;
    }
   });
   if(!outputName.empty()){
    // Written into the output mapping; the pipe says only that it is there (status 2).
    HANDLE handle=nullptr;void* output=openShared(outputName,result.size(),handle);
    if(!output)throw std::runtime_error("Cannot open the shared result "+outputName);
    std::memcpy(output,result.data(),result.size());UnmapViewOfFile(output);CloseHandle(handle);
    uint32_t response[]={2,w,h};std::cout.write(reinterpret_cast<char*>(response),sizeof(response));std::cout.flush();
    continue;
   }
   uint32_t response[]={1,w,h};std::cout.write(reinterpret_cast<char*>(response),sizeof(response));
   std::cout.write(reinterpret_cast<char*>(result.data()),result.size());std::cout.flush();
  }catch(const std::exception& e){
   std::string error=e.what();if(error.empty())error="Image transform failed";
   if(error.size()>4096)error.resize(4096);
   uint32_t response[]={0,uint32_t(error.size()),0};std::cout.write(reinterpret_cast<char*>(response),sizeof(response));std::cout.write(error.data(),error.size());std::cout.flush();return 4;
  }
 }
}
