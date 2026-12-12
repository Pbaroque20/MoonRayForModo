// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// MR_shader_stacks: which of a surface's Shader Tree layers apply to it, for every surface of a reading at once
// (evaluated.py, assign_materials), by the rule in shader_stacks.h.
#include "shader_stacks.h"

using namespace mrstacks;

// request: one surface a line, "item\tmaterial\tpart\tlayer;layer;...". The answer: the layers that apply, one surface a
// line in the same order, or a line beginning "!" with what went wrong.
extern "C" __declspec(dllexport) const char* MR_shader_stacks(void* object,double time,const char* request) {
    static thread_local std::string result;
    try {
        CLxUser_Scene scene;
        if(!scene.set(reinterpret_cast<ILxUnknownID>(object))) throw std::runtime_error("No scene");
        Stacks stacks(scene,time);
        std::ostringstream out;
        for(const std::string& line:split(request?request:"",'\n')) {
            const auto fields=split(line,'\t');
            Surface surface;
            surface.item=fields.size()>0?fields[0]:"";surface.material=fields.size()>1?fields[1]:"";surface.part=fields.size()>2?fields[2]:"";
            if(fields.size()>3) for(const auto& layer:split(fields[3],';')) if(!layer.empty()) surface.layers.push_back(layer);
            const auto kept=stacks.applying(surface);
            for(size_t i=0;i<kept.size();++i) out<<(i?";":"")<<kept[i];
            out<<'\n';
        }
        result=out.str();
    } catch(const std::exception& error) {
        result=std::string("!")+error.what();
    }
    return result.c_str();
}
