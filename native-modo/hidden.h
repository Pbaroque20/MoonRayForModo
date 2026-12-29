// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The polygons Modo leaves out of a render: those hidden (Hide Selected, by which the mesh marks them) and those render hidden
// (Render Hide Selected, a tag of theirs, which is saved with the scene). It leaves out nothing else for them: the normals and
// the subdivided shape of the polygons beside them stay as they were (tools/probe_cl_surface_list.py, hidden polygons).
#pragma once
#include <lx_mesh.hpp>
#include <lx_wrap.hpp>

class Hidden {
    static constexpr LXtID4 TAG = LXxID4('H', 'I', 'D', 'E');   // (not among those the SDK names now)
    LXtMarkMode marked = 0;
    bool tagged = false;

public:
    explicit Hidden(CLxUser_Mesh& mesh) {
        CLxUser_MeshService service;
        service.ModeCompose(LXsMARK_HIDE, nullptr, &marked);
        tagged = mesh.PTagCount(TAG) > 0;       // its polygons may have had it once
    }
    // The polygon an accessor is at, and the tags of the polygons it is at.
    bool operator()(CLxUser_Polygon& polygon, CLxLoc_StringTag& tags) const {
        if (marked && polygon.TestMarks(marked) == LXe_TRUE) return true;
        const char* tag = nullptr;
        return tagged && tags.test() && LXx_OK(tags.Get(TAG, &tag)) && tag && *tag;
    }
};
