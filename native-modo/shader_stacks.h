// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Which of a surface's Shader Tree layers apply to it, for every surface of a reading at once (evaluated.py,
// assign_materials). Modo's render cache gives each surface the layers of its host stack; a layer applies where every
// group above it, up to the render item, is enabled and rendered, and every mask above it names this surface's
// material and part (when it names one) and, when it is limited to items, one of them is this surface's item (its
// prototypes' too, with Apply to Instances), or a group holding it: a Group Locator it is under, or a Group of the
// Groups list it is a member of (of a Group inside it too, and under a Group Locator that is a member), as Modo renders
// it. The same rule as Python's (mask_types.covered), a channel read at a time: from Python it was 30,000 channel reads
// and 1.6 s for a car's 334 surfaces at every reading.
// Read-only. Runs on Modo's main thread, where Python called it. Shared by MR_shader_stacks (shader_stacks.cpp) and
// MR_round_edges_transfer (round_transfer.cpp), so that both go by the one rule.
#pragma once
#include <lx_action.hpp>
#include <lx_value.hpp>
#include <lx_item.hpp>
#include <algorithm>
#include <cctype>
#include <cstdint>
#include <map>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <vector>

namespace mrstacks {
struct Types {
    LXtItemType mask=0,polyRender=0,mesh=0,meshInst=0,replicator=0,groupLocator=0,group=0,defaultShader=0,advancedMaterial=0;
    explicit Types(CLxUser_SceneService& service) {
        auto lookup=[&](const char* name){LXtItemType type=0;service.ItemTypeLookup(name,&type);return type;};
        mask=lookup("mask");polyRender=lookup("polyRender");mesh=lookup("mesh");meshInst=lookup("meshInst");
        replicator=lookup("replicator");groupLocator=lookup("groupLocator");group=lookup("group");
        defaultShader=lookup("defaultShader");advancedMaterial=lookup("advancedMaterial");
    }
};

// A channel's value as Python's truth would have it (host.channel: the default where the item has no such channel).
struct Reader {
    CLxUser_ChannelRead chan;
    std::map<std::pair<std::string,std::string>,std::string> texts;
    // ILxItem::ChannelType gives a channel's kind (LXiCHANTYPE_*: a text channel is storage, 4), not a value type
    // (LXi_TYPE_*, where 3 is a string): read as a value type, the masks' Polygon Tag and its type (ptag, ptyp) were never
    // read, and every mask matched every surface (found 2026-12-12 by MR_round_edges_transfer: each mesh took the
    // topmost material of the Shader Tree).
    bool truth(CLxUser_Item& item,const char* name,bool missing) {
        unsigned index=0;
        if(LXx_FAIL(item.ChannelLookup(name,&index))) return missing;
        unsigned type=0;item.ChannelType(index,&type);
        if(type==LXiCHANTYPE_FLOAT) return chan.FValue(item,index)!=0.0;
        if(type==LXiCHANTYPE_STORAGE){std::string value;chan.GetString(item,index,value);return !value.empty();}
        return chan.IValue(item,index)!=0;
    }
    // A string channel, or an integer one given as Python's mask_types.tag_kind reads it.
    std::string text(CLxUser_Item& item,const std::string& ident,const char* name) {
        auto key=std::make_pair(ident,std::string(name));
        auto found=texts.find(key);if(found!=texts.end()) return found->second;
        std::string value;unsigned index=0;
        if(LXx_OK(item.ChannelLookup(name,&index))) {
            unsigned type=0;item.ChannelType(index,&type);
            if(type==LXiCHANTYPE_STORAGE) chan.GetString(item,index,value);
            else if(type==LXiCHANTYPE_INTEGER) value="#"+std::to_string(chan.IValue(item,index));
        }
        return texts[key]=value;
    }
};

inline std::string lower(std::string value) {
    std::transform(value.begin(),value.end(),value.begin(),[](unsigned char c){return char(std::tolower(c));});
    return value;
}

// mask_types.tag_kind: 'material', 'part', or what else it is.
inline std::string tagKind(const std::string& value) {
    if(value.empty() || value=="#0") return "";
    if(value[0]=='#') {
        const long long code=std::stoll(value.substr(1));
        if(code>0 && code<(1LL<<32)) {
            const uint32_t v=uint32_t(code);
            for(int big=1;big>=0;--big) {
                std::string four;
                for(int i=0;i<4;++i) four+=char(big?(v>>(24-8*i))&0xff:(v>>(8*i))&0xff);
                four=lower(four);
                if(four=="matr") return "material";
                if(four=="part") return "part";
            }
        }
        return value.substr(1);
    }
    std::string key=value;
    key.erase(0,key.find_first_not_of(" \t\r\n"));key.erase(key.find_last_not_of(" \t\r\n")+1);
    key=lower(key);
    if(key=="matr" || key=="material") return "material";
    if(key=="part") return "part";
    return key;
}

inline std::string ident(CLxUser_Item& item) {const char* id=nullptr;item.Ident(&id);return id?id:"";}

struct Surface {std::string item,material,part;std::vector<std::string> layers;};

class Stacks {
public:
    Stacks(CLxUser_Scene& scene,double time):scene(scene),types(service) {
        if(!scene.GetChannels(reader.chan,time)) throw std::runtime_error("Scene channels");
        scene.GetGraph("shadeLoc",shadeLoc);scene.GetGraph("source",source);scene.GetGraph("itemGroups",itemGroups);
    }
    std::vector<std::string> applying(const Surface& surface) {
        const std::set<std::string> sources=sourcesOf(surface.item);
        std::vector<std::string> kept;
        for(const std::string& layer:surface.layers) {
            CLxUser_Item item;
            if(!scene.GetItemByIdent(layer.c_str(),item)) continue;
            if(matches(item,surface,sources)) kept.push_back(layer);
        }
        return kept;
    }
    // An item and the prototypes its instances come from (an instance of an instance among them).
    std::set<std::string> sourcesOf(const std::string& itemIdent) {
        std::set<std::string> sources{itemIdent};
        CLxUser_Item at;
        if(scene.GetItemByIdent(itemIdent.c_str(),at)) {
            while(at.Type()==types.meshInst && source.test()) {
                if(source.Forward(at)!=1) break;
                CLxUser_Item next;
                if(!source.Forward(at,0,next)) break;
                const std::string id=ident(next);
                if(sources.count(id)) break;
                sources.insert(id);at=next;
            }
        }
        return sources;
    }

private:
    // The items a mask's item covers, worked out once a reading: itself, the items under a Group Locator (the Group
    // Locators among them followed further), and a Group's members and the groups inside it. A Group holding a plain
    // Locator does not reach what is under the locator, as Modo renders it.
    void cover(CLxUser_Item& target,std::set<std::string>& into) {
        const std::string id=ident(target);
        if(!into.insert(id).second) return;
        const LXtItemType type=target.Type();
        if(type!=types.groupLocator && type!=types.group) return;
        unsigned count=0;target.SubCount(&count);
        for(unsigned i=0;i<count;++i) {
            CLxUser_Item child;
            if(!target.GetSubItem(i,child)) continue;
            // Under a Group, only the groups inside it: its members are linked to it, not parented.
            if(type==types.group && child.Type()!=types.group) continue;
            if(type==types.groupLocator && child.Type()!=types.groupLocator) {into.insert(ident(child));continue;}
            cover(child,into);
        }
        if(type==types.group && itemGroups.test()) {
            const unsigned members=itemGroups.Forward(target);
            for(unsigned i=0;i<members;++i) {
                CLxUser_Item member;
                if(itemGroups.Forward(target,i,member)) cover(member,into);
            }
        }
    }
    bool contains(CLxUser_Item& target,const std::set<std::string>& applicable) {
        const std::string id=ident(target);
        auto found=covers.find(id);
        if(found==covers.end()) {
            found=covers.emplace(id,std::set<std::string>()).first;
            cover(target,found->second);
        }
        for(const auto& item:applicable) if(found->second.count(item)) return true;
        return false;
    }
public:
    // Whether a Shader Tree layer applies to a surface whose item and its prototypes are sources (sourcesOf).
    bool matches(CLxUser_Item& item,const Surface& surface,const std::set<std::string>& sources) {
        CLxUser_Item parent;
        bool has=item.Type()==types.mask?parent.copy(item):item.GetParent(parent);
        while(has && parent.Type()!=types.polyRender) {
            if(!reader.truth(parent,"enable",true) || !reader.truth(parent,"render",true)) return false;
            if(parent.Type()==types.mask) {
                const std::string id=ident(parent);
                const std::string kind=tagKind(reader.text(parent,id,"ptyp")),value=reader.text(parent,id,"ptag");
                if(kind=="material" && !value.empty() && value!=surface.material) return false;
                if(kind=="part" && !value.empty() && value!=surface.part) return false;
                std::vector<CLxUser_Item> targets;
                if(shadeLoc.test()) {
                    const unsigned count=shadeLoc.Forward(parent);
                    for(unsigned i=0;i<count;++i) {
                        CLxUser_Item target;
                        if(!shadeLoc.Forward(parent,i,target)) continue;
                        const LXtItemType type=target.Type();
                        if(type==types.mesh || type==types.meshInst || type==types.replicator || type==types.groupLocator || type==types.group) targets.push_back(target);
                    }
                }
                const std::set<std::string> applicable=reader.truth(parent,"instApply",false)?sources:std::set<std::string>{surface.item};
                if(!targets.empty()) {
                    bool any=false;
                    for(auto& target:targets) if(contains(target,applicable)){any=true;break;}
                    if(!any) return false;
                }
            }
            CLxUser_Item up;
            has=parent.GetParent(up);
            if(has) parent.copy(up);
        }
        return true;
    }
private:
    CLxUser_Scene& scene;
    CLxUser_SceneService service;
public:
    Types types;
    Reader reader;
private:
    CLxUser_ItemGraph shadeLoc,source,itemGroups;
    std::map<std::string,std::set<std::string>> covers;
};

inline std::vector<std::string> split(const std::string& text,char by) {
    std::vector<std::string> parts;std::string part;std::istringstream in(text);
    while(std::getline(in,part,by)) parts.push_back(part);
    return parts;
}
}  // namespace mrstacks
