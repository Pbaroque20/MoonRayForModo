// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// MR_item_places: where many items of a scene stand at one moment, for the steps of a drag (moonray_modo/places.py). In a scene with mesh instances or
// channel modifiers every mesh is asked at each step, since what follows a move cannot be told there. Python asked for them one by one, each time by a
// reading of the scene of its own: 124 of them took 10 of the 13 ms the kit spent on a step of the AC Cobra's wiper. Here they come by one reading, as
// that has them to the last bit: an item's worldMatrix channel.
// Read-only. Runs on Modo's main thread, where Python called it.
#include "guard.h"
#include <lx_action.hpp>
#include <lx_item.hpp>
#include <lx_value.hpp>
#include <algorithm>
#include <cstring>

// object: the scene. names: count identities, one to a line. places: sixteen numbers for each, row by row; there: whether it has them, 1 or 0. How many do; -1
// where Modo gave up on it.
extern "C" __declspec(dllexport) int MR_item_places(void* object,double time,const char* names,int count,double* places,unsigned char* there) {
    std::fill(there,there+std::max(count,0),static_cast<unsigned char>(0));
    int found=0;
    try {
        CLxUser_Scene scene;
        if(!scene.set(reinterpret_cast<ILxUnknownID>(object))) return -1;
        modo::within([&] {
            CLxUser_ChannelRead channels;
            if(!scene.GetChannels(channels,time)) throw std::runtime_error("the scene's channels");
            const char* at=names;
            for(int i=0;i<count;++i) {
                const char* end=std::strchr(at,'\n');
                const std::string name=end?std::string(at,end):std::string(at);
                at=end?end+1:at+name.size();
                CLxUser_Item item;
                unsigned channel=0;
                LXtObjectID value=nullptr;
                if((!scene.GetItemByIdent(name.c_str(),item) && !scene.GetItem(name.c_str(),item)) || LXx_FAIL(item.ChannelLookup("worldMatrix",&channel)) ||
                   LXx_FAIL(channels.ValueObj(item,channel,&value))) continue;
                CLxUser_Matrix matrix;
                LXtMatrix4 held;
                if(!matrix.take(value) || LXx_FAIL(matrix.Get4(held))) continue;
                for(int row=0;row<4;++row) std::copy(held[row],held[row]+4,places+16*i+4*row);
                there[i]=1,++found;
            }
        },"Where the items stand");
    } catch(const std::exception&) {
        return -1;
    }
    return found;
}
