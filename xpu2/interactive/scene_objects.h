// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A change to a scene told object by object (the kit's scene_objects.py): the text of what is new, after lines that say what no text can say of a
// scene that is loaded. RDLA adds to a set and sets values; it takes nothing away and puts nothing back.
#pragma once
#include <scene_rdl2/scene/rdl2/rdl2.h>
#include <set>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace xpu2::interactive::objects {
namespace rdl = scene_rdl2::rdl2;

constexpr const char* HEAD = "-- scene objects changed\n";
constexpr const char* SAY = "--! ";
inline bool told(const std::string& text) { return text.rfind(HEAD, 0) == 0; }

// The names of a line, each in quotes; a quote or a backslash in one comes after a backslash.
inline std::vector<std::string> quoted(const std::string& line) {
    std::vector<std::string> found;
    bool in = false;
    for (size_t i = 0; i < line.size(); ++i) {
        if (line[i] == '"') {
            if (!in) found.emplace_back();
            in = !in;
        } else if (in)
            found.back() += line[i] == '\\' && i + 1 < line.size() ? line[++i] : line[i];
    }
    return found;
}

// The objects that a change's text is of, by name (SceneVariables by that word), where it is one that the kit writes (scene_delta.difference,
// scene_moves, camera_text): 'Class("/its/name") {', its values a line each, '}' on a line of its own. False: it holds something else.
inline bool named(const std::string& text, std::set<std::string>& names) {
    bool inside = false;
    for (size_t at = 0; at < text.size();) {
        const size_t end = std::min(text.find('\n', at), text.size());
        size_t last = end;
        while (last > at && (text[last - 1] == '\r' || text[last - 1] == ' ')) --last;
        const std::string_view line(text.data() + at, last - at);
        at = end + 1;
        if (inside) {
            inside = line != "}";
            continue;
        }
        if (line.empty() || line.substr(0, 2) == "--") continue;
        if (line.back() != '{') return false;
        const std::vector<std::string> found = quoted(std::string(line));
        if (found.size() == 1) names.insert(found[0]);
        else if (found.empty() && line.substr(0, 14) == "SceneVariables") names.insert("SceneVariables");
        else return false;
        inside = true;
    }
    return !inside;
}

// An attribute at its default, with nothing connected to it.
inline void reset(rdl::SceneObject& o, const rdl::Attribute& attribute) {
    o.resetToDefault(&attribute);
    if (attribute.isBindable()) o.setBinding(attribute, nullptr);
}

// The layer without the rows of these geometries.
inline void takeRows(rdl::Layer& layer, const std::set<const rdl::SceneObject*>& out) {
    struct Row {
        rdl::Geometry* geometry;
        rdl::String part;
        rdl::LayerAssignment to;
    };
    std::vector<Row> rows;
    const int count = int(layer.getAssignmentCount());
    for (int id = 0; id < count; ++id) {
        const auto of = layer.lookupGeomAndPart(id);
        if (out.count(of.first)) continue;
        Row row{const_cast<rdl::Geometry*>(of.first), of.second, rdl::LayerAssignment()};
        row.to.mMaterial = const_cast<rdl::Material*>(layer.lookupMaterial(id));
        row.to.mLightSet = const_cast<rdl::LightSet*>(layer.lookupLightSet(id));
        row.to.mDisplacement = const_cast<rdl::Displacement*>(layer.lookupDisplacement(id));
        row.to.mVolumeShader = const_cast<rdl::VolumeShader*>(layer.lookupVolumeShader(id));
        row.to.mLightFilterSet = const_cast<rdl::LightFilterSet*>(layer.lookupLightFilterSet(id));
        row.to.mShadowSet = const_cast<rdl::ShadowSet*>(layer.lookupShadowSet(id));
        row.to.mShadowReceiverSet = const_cast<rdl::ShadowReceiverSet*>(layer.lookupShadowReceiverSet(id));
        rows.push_back(std::move(row));
    }
    if (int(rows.size()) == count) return;
    rdl::SceneObject::UpdateGuard guard(&layer);
    layer.clear();
    for (const Row& row : rows) layer.assign(row.geometry, row.part, row.to);
}

// What the lines before the text say, done; the text itself is for the scene's reader, after it.
inline void before(rdl::SceneContext& scene, const std::string& text) {
    std::set<const rdl::SceneObject*> gone, out;
    const std::string say = SAY;
    for (size_t at = std::string(HEAD).size(); text.compare(at, say.size(), say) == 0;) {
        const size_t end = std::min(text.find('\n', at), text.size()), word = at + say.size();
        const std::string what = text.substr(word, text.find(' ', word) - word);
        const std::vector<std::string> names = quoted(text.substr(word, end - word));
        at = std::min(end + 1, text.size());
        if (names.empty() || !scene.sceneObjectExists(names[0])) continue;
        rdl::SceneObject* o = scene.getSceneObject(names[0]);
        rdl::SceneObject::UpdateGuard guard(o);
        if (what == "gone") {
            // Its lists let go of with it. What it was in is without it below.
            for (auto a = o->getSceneClass().beginAttributes(); a != o->getSceneClass().endAttributes(); ++a) reset(*o, **a);
            if (o->isA<rdl::RenderOutput>()) o->set(std::string("active"), rdl::Bool(false));
            gone.insert(o);
            out.insert(o);
        } else if (what == "rows")
            out.insert(o);
        else if (what == "unset" && names.size() > 1)
            reset(*o, *o->getSceneClass().getAttribute(names[1]));
        else if (what == "emptied") {
            if (o->isA<rdl::LightSet>()) o->asA<rdl::LightSet>()->clear();
            else if (o->isA<rdl::LightFilterSet>()) o->asA<rdl::LightFilterSet>()->clear();
            else throw std::runtime_error(names[0] + " is no set of lights");
        } else
            throw std::runtime_error("a change that says '" + what + "'");
    }
    if (out.empty()) return;
    for (auto it = scene.beginSceneObject(); it != scene.endSceneObject(); ++it) {
        rdl::SceneObject* o = it->second;
        if (gone.count(o)) continue;
        if (o->isA<rdl::Layer>()) {
            takeRows(*o->asA<rdl::Layer>(), out);
            continue;
        }
        const auto those = [&](const auto& members, const std::set<const rdl::SceneObject*>& wanted) {
            std::vector<rdl::SceneObject*> found;
            for (rdl::SceneObject* member : members)
                if (wanted.count(member)) found.push_back(member);
            return found;
        };
        // (A shadow receiver set is a geometry set too, whose own text names its members: what is gone alone leaves it.)
        if (o->isA<rdl::GeometrySet>()) {
            auto* set = o->asA<rdl::GeometrySet>();
            const auto found = those(set->getGeometries(), o->isA<rdl::ShadowReceiverSet>() ? gone : out);
            if (found.empty()) continue;
            rdl::SceneObject::UpdateGuard guard(o);
            for (rdl::SceneObject* member : found) set->remove(member->asA<rdl::Geometry>());
        } else if (o->isA<rdl::LightSet>()) {
            auto* set = o->asA<rdl::LightSet>();
            const auto found = those(set->getLights(), gone);
            if (found.empty()) continue;
            rdl::SceneObject::UpdateGuard guard(o);
            for (rdl::SceneObject* member : found) set->remove(member->asA<rdl::Light>());
        } else if (o->isA<rdl::LightFilterSet>()) {
            auto* set = o->asA<rdl::LightFilterSet>();
            const auto found = those(set->getLightFilters(), gone);
            if (found.empty()) continue;
            rdl::SceneObject::UpdateGuard guard(o);
            for (rdl::SceneObject* member : found) set->remove(member->asA<rdl::LightFilter>());
        }
    }
}

}
