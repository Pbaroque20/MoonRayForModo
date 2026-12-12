// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// MoonRay > Transfer Modo Rounded Edges Values to MoonRay Meshes... (kit round_transfer.py), natively (the user,
// 2026-12-12: "make this transfer native into a c++ code"). Modo's own Rounded Edge Width, Rounded Edge Angle and Round
// Same Surface Only are set on materials; the plugin's rounded edges come from each mesh's MoonRay tab alone since
// 0.6.3.2. This writes the materials' values to the MoonRay tab of each mesh they are on, or takes the tab's rounded
// edges off again.
//
// For each mesh, its polygons' material and part tags are walked, and for each tag the topmost material of the Shader
// Tree that applies to those polygons is found as Modo renders it (shader_stacks.h: every group above it enabled, its
// polygon tag and part, items it is limited to, instances), as the kit's own reading of materials does (host.py: the
// topmost wins); its channels are read. A mesh takes the widest of its materials' widths, with that material's angle and
// Same Surface Only: the MoonRay tab has one of each for the whole object, as the kit read materials until 0.6.3.2
// (round_edges.width_of). The tab (the item's MRAY tag, kit properties.py) keeps every other setting as it was
// (tag_settings.h).
//
// Runs on Modo's main thread, where Python called it. The tags are written inside the kit's undoable command
// (moonray.roundEdges.transfer), and are undone with it.
#include "shader_stacks.h"
#include "tag_settings.h"
#include <lxidef.h>
#include <lx_mesh.hpp>
#include <lx_visitor.hpp>
#include <cmath>
#include <functional>
#include <set>
#include <sstream>
#include <string>
#include <utility>
#include <vector>

using namespace mrstacks;

namespace {

const LXtID4 SETTINGS_TAG = LXxID4('M', 'R', 'A', 'Y');
constexpr double PI = 3.14159265358979323846;

struct Visit : public CLxImpl_AbstractVisitor {
    std::function<void()> step;
    explicit Visit(std::function<void()> f) : step(std::move(f)) {}
    LxResult Evaluate() override { step(); return LXe_OK; }
};

// A material's rounding as Modo has it: width in metres (0: none), angle in degrees, Same Surface Only.
struct Rounding {
    double width = 0.0, angle = 40.0;
    bool same = false;
    std::string material;
};

// The Shader Tree's layers top to bottom, each group before what is in it (kit layers.ordered_items; an item's children
// run bottom first). At the top, what sits above the topmost Base Shader is left out: Modo applies it to no surface
// (kit layers.above_shader).
void ordered(CLxUser_Item& parent, std::vector<CLxUser_Item>& into) {
    unsigned count = 0;
    parent.SubCount(&count);
    for (unsigned i = count; i-- > 0;) {
        CLxUser_Item child;
        if (!parent.GetSubItem(i, child)) continue;
        into.push_back(child);
        ordered(child, into);
    }
}

std::vector<CLxUser_Item> materialLayers(CLxUser_Scene& scene, Stacks& stacks) {
    std::vector<CLxUser_Item> found;
    const Types& types = stacks.types;
    for (int r = 0, renders = scene.NItems(types.polyRender); r < renders; ++r) {
        CLxUser_Item render;
        if (!scene.GetItem(types.polyRender, unsigned(r), render)) continue;
        unsigned count = 0;
        render.SubCount(&count);
        int topShader = -1;
        for (unsigned i = 0; i < count; ++i) {
            CLxUser_Item child;
            if (render.GetSubItem(i, child) && child.Type() == types.defaultShader) topShader = int(i);
        }
        std::vector<CLxUser_Item> layers;
        for (unsigned i = count; i-- > 0;) {
            if (topShader >= 0 && int(i) > topShader) continue;
            CLxUser_Item child;
            if (!render.GetSubItem(i, child)) continue;
            layers.push_back(child);
            ordered(child, layers);
        }
        for (auto& layer : layers)
            if (types.advancedMaterial && layer.IsA(types.advancedMaterial) && stacks.reader.truth(layer, "enable", true)) found.push_back(layer);
    }
    return found;
}

double floatChannel(Stacks& stacks, CLxUser_Item& item, const char* name, double fallback) {
    unsigned index = 0;
    if (LXx_FAIL(item.ChannelLookup(name, &index))) return fallback;
    return stacks.reader.chan.FValue(item, index);
}

int intChannel(Stacks& stacks, CLxUser_Item& item, const char* name, int fallback) {
    unsigned index = 0;
    if (LXx_FAIL(item.ChannelLookup(name, &index))) return fallback;
    return stacks.reader.chan.IValue(item, index);
}

std::string clean(std::string text) {
    for (char& c : text) if (c == '\t' || c == '\n' || c == '\r') c = ' ';
    return text;
}

std::string number(double v) {
    std::ostringstream out;
    out.precision(9);
    out << v;
    return out.str();
}

// The distinct (material tag, part tag) pairs of a mesh's polygons; subdivision: whether any is a subdivision surface
// (the plugin's rounded edges leave those as they are).
std::set<std::pair<std::string, std::string>> tagsOf(Stacks& stacks, CLxUser_Item& item, bool& subdivision) {
    std::set<std::pair<std::string, std::string>> found;
    CLxUser_MeshFilter filter;
    CLxUser_Mesh mesh;
    if (!stacks.reader.chan.Object(item, LXsICHAN_MESH_MESH, filter) || !filter.GetMesh(mesh)) return found;
    CLxUser_Polygon polygons;
    if (!mesh.GetPolygons(polygons)) return found;
    CLxLoc_StringTag tags;
    Visit visit([&]() {
        LXtID4 type = 0;
        polygons.Type(&type);
        if (type == LXiPTYP_SUBD || type == LXiPTYP_PSUB) subdivision = true;
        tags.set(polygons);
        const char* material = nullptr;
        const char* part = nullptr;
        if (!tags.test() || LXx_FAIL(tags.Get(LXi_POLYTAG_MATERIAL, &material))) material = nullptr;
        if (!tags.test() || LXx_FAIL(tags.Get(LXi_POLYTAG_PART, &part))) part = nullptr;
        found.emplace(material ? material : "", part ? part : "");
    });
    polygons.Enum(&visit);
    return found;
}

}  // namespace

// mode 0: survey, nothing written; 1: transfer (the materials' rounding written to the MoonRay tab of each mesh they are
// on); 2: remove (the MoonRay tab's rounded edges taken off). only: the meshes to do (idents, one a line), or empty for
// every mesh. The answer, one mesh a line:
//   ident, name, the materials' width (0: none), angle, same (0/1), the tab's width, angle, same (as they were), what was
//   done (survey, set, same, none, removed, unset, skipped), flags (subd: subdivision surface polygons; mixed: its
//   rounding materials differ; badtag: its tab could not be read, left as it is) and the rounding materials
//   (name=width/angle/same;...)
// tab-separated; or a line beginning "!" with what went wrong.
extern "C" __declspec(dllexport) const char* MR_round_edges_transfer(void* object, double time, int mode, const char* only) {
    static thread_local std::string result;
    try {
        CLxUser_Scene scene;
        if (!scene.set(reinterpret_cast<ILxUnknownID>(object))) throw std::runtime_error("No scene");
        Stacks stacks(scene, time);
        const Types& types = stacks.types;
        std::set<std::string> wanted;
        for (const std::string& line : split(only ? only : "", '\n'))
            if (!line.empty()) wanted.insert(line);
        const std::vector<CLxUser_Item> materials = materialLayers(scene, stacks);
        std::ostringstream out;
        for (int m = 0, meshes = scene.NItems(types.mesh); m < meshes; ++m) {
            CLxUser_Item item;
            if (!scene.GetItem(types.mesh, unsigned(m), item) || item.Type() != types.mesh) continue;
            const std::string id = ident(item);
            if (!wanted.empty() && !wanted.count(id)) continue;
            std::string name;
            item.GetUniqueName(name);
            // Its materials' rounding: for each of its tags, the topmost material that applies.
            bool subdivision = false;
            const auto tags = tagsOf(stacks, item, subdivision);
            const std::set<std::string> sources = stacks.sourcesOf(id);
            std::vector<Rounding> rounding;
            for (const auto& tag : tags) {
                Surface surface;
                surface.item = id;
                surface.material = tag.first;
                surface.part = tag.second;
                for (const auto& layer : materials) {
                    CLxUser_Item material(layer);
                    if (!stacks.matches(material, surface, sources)) continue;
                    Rounding r;
                    r.width = floatChannel(stacks, material, "rndWidth", 0.0);
                    r.angle = floatChannel(stacks, material, "rndAngle", 40.0 * PI / 180.0) * 180.0 / PI;
                    r.angle = std::round(r.angle * 1e6) / 1e6;
                    r.same = intChannel(stacks, material, "rndSame", 0) != 0;
                    material.GetUniqueName(r.material);
                    if (r.width > 0.0 && std::isfinite(r.width)) rounding.push_back(r);
                    break;  // the topmost decides
                }
            }
            Rounding chosen;
            bool mixed = false;
            for (const Rounding& r : rounding) {
                if (r.width > chosen.width) chosen = r;
            }
            for (const Rounding& r : rounding)
                if (std::fabs(r.width - chosen.width) > 1e-12 || std::fabs(r.angle - chosen.angle) > 1e-9 || r.same != chosen.same) mixed = true;
            // The MoonRay tab as it is.
            CLxUser_StringTag tag;
            tag.set(item);
            const char* held = tag.test() ? tag.Value(SETTINGS_TAG) : nullptr;
            mrtag::Settings settings;
            const bool readable = !held || settings.parse(held);
            const double tabWidth = readable ? settings.number("round_width", 0.0) : 0.0;
            const double tabAngle = readable ? settings.number("round_angle", 40.0) : 40.0;
            const bool tabSame = readable ? settings.truth("round_same_surface", false) : false;
            std::string done = "survey";
            if (mode == 1) {
                if (chosen.width <= 0.0) {
                    done = "none";
                } else if (!readable || !tag.test()) {
                    done = "skipped";
                } else if (settings.values.count("round_width") && std::fabs(tabWidth - chosen.width) <= 1e-12 * std::max(1.0, chosen.width) &&
                           std::fabs(tabAngle - chosen.angle) <= 1e-9 && tabSame == chosen.same) {
                    done = "same";
                } else {
                    settings.values["round_width"] = mrtag::pyFloat(chosen.width);
                    settings.values["round_angle"] = mrtag::pyFloat(chosen.angle);
                    settings.values["round_same_surface"] = chosen.same ? "true" : "false";
                    done = LXx_OK(tag.Set(SETTINGS_TAG, settings.text().c_str())) ? "set" : "skipped";
                }
            } else if (mode == 2) {
                const bool any = settings.values.count("round_width") || settings.values.count("round_angle") || settings.values.count("round_same_surface");
                if (!readable || !tag.test()) {
                    done = "skipped";
                } else if (!any) {
                    done = "unset";
                } else {
                    settings.values.erase("round_width");
                    settings.values.erase("round_angle");
                    settings.values.erase("round_same_surface");
                    done = LXx_OK(tag.Set(SETTINGS_TAG, settings.text().c_str())) ? "removed" : "skipped";
                }
            }
            std::string flags;
            auto flag = [&](const char* word) { flags += (flags.empty() ? "" : ",") + std::string(word); };
            if (subdivision) flag("subd");
            if (mixed) flag("mixed");
            if (!readable) flag("badtag");
            std::string named;
            for (const Rounding& r : rounding)
                named += (named.empty() ? "" : ";") + clean(r.material) + "=" + number(r.width) + "/" + number(r.angle) + "/" + (r.same ? "1" : "0");
            out << clean(id) << '\t' << clean(name) << '\t' << number(chosen.width) << '\t' << number(chosen.angle) << '\t' << (chosen.same ? 1 : 0)
                << '\t' << number(tabWidth) << '\t' << number(tabAngle) << '\t' << (tabSame ? 1 : 0) << '\t' << done << '\t' << flags << '\t' << named
                << '\n';
        }
        result = out.str();
    } catch (const std::exception& error) {
        result = std::string("!") + error.what();
    }
    return result.c_str();
}
