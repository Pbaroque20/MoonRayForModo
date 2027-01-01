// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// MR_skin: the points of a mesh that joints bend, worked out beside Modo from where the joints stand (moonray_modo/skins.py). Asked for a bent mesh, Modo
// evaluates it there and then, 50 to 60 ms of its own thread for a dragon of 80,000 points, which its own view never asks of it: a joint pulled beside a
// preview that follows lagged for it. Where the joints stand is 1 ms, and the rest is a sum.
//
// What is taken so is what every imported character is: each joint a General Influence by a weight map of its own, all of them in one normalizing
// folder. A point then goes with the mean of its joints' moves, each from where the joint stood in the setup to where it stands now, by their weights
// (Modo's own points to 0.000003, by joints turned, moved and scaled, up to fifteen a point). Anything else of a mesh's deformers and it is not taken:
// Modo is asked, as before.
//
// Read-only. Runs on Modo's main thread, where Python called it; the weights are read by all of the machine's threads (crew.h).
#include "crew.h"
#include "guard.h"
#include <lx_action.hpp>
#include <lx_item.hpp>
#include <lx_mesh.hpp>
#include <lx_value.hpp>
#include <lxidef.h>
#include <lxvmath.h>
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <initializer_list>
#include <memory>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

namespace {
using Matrix = std::array<double, 12>;  // three rows of its directions, and its place (row vectors)

Matrix matrixOf(const LXtMatrix4& m) {
    Matrix out;
    for (int row = 0; row < 4; ++row)
        for (int k = 0; k < 3; ++k) out[std::size_t(row * 3 + k)] = m[row][k];
    return out;
}
Matrix times(const Matrix& a, const Matrix& b) {
    Matrix out;
    for (int row = 0; row < 4; ++row)
        for (int k = 0; k < 3; ++k)
            out[std::size_t(row * 3 + k)] = a[std::size_t(row * 3)] * b[std::size_t(k)] + a[std::size_t(row * 3 + 1)] * b[std::size_t(3 + k)] + a[std::size_t(row * 3 + 2)] * b[std::size_t(6 + k)] +
                                            (row == 3 ? b[std::size_t(9 + k)] : 0.0);
    return out;
}
Matrix inverse(const Matrix& m) {
    const double *a = m.data(), *b = a + 3, *c = a + 6, *t = a + 9;
    const double bc[3] = {b[1] * c[2] - b[2] * c[1], b[2] * c[0] - b[0] * c[2], b[0] * c[1] - b[1] * c[0]};
    const double ca[3] = {c[1] * a[2] - c[2] * a[1], c[2] * a[0] - c[0] * a[2], c[0] * a[1] - c[1] * a[0]};
    const double ab[3] = {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]};
    const double all = a[0] * bc[0] + a[1] * bc[1] + a[2] * bc[2];
    if (!(std::fabs(all) > 1e-30)) throw std::runtime_error("a joint or the mesh is scaled to nothing");
    Matrix out;
    for (int k = 0; k < 3; ++k) out[std::size_t(k * 3)] = bc[k] / all, out[std::size_t(k * 3 + 1)] = ca[k] / all, out[std::size_t(k * 3 + 2)] = ab[k] / all;
    for (int k = 0; k < 3; ++k) out[std::size_t(9 + k)] = -(t[0] * out[std::size_t(k)] + t[1] * out[std::size_t(3 + k)] + t[2] * out[std::size_t(6 + k)]);
    return out;
}

struct Skin {
    std::string mesh;
    std::vector<std::string> joints;
    std::vector<Matrix> from;             // a joint each: from the mesh's own space, in the setup, into the joint's
    std::vector<float> base;              // the mesh's own points
    std::vector<std::uint32_t> first;     // a point each: where its joints begin (and one more, where the last one's end)
    std::vector<std::uint16_t> of;
    std::vector<float> share;
};

void setScene(CLxUser_Scene& scene, void* object) {
    if (!object || !scene.set(static_cast<ILxUnknownID>(object))) throw std::runtime_error("no scene");
}
Matrix worldOf(CLxUser_ChannelRead& channels, CLxUser_Item& item) {
    unsigned channel = 0;
    LXtObjectID value = nullptr;
    CLxUser_Matrix matrix;
    LXtMatrix4 held;
    if (LXx_FAIL(item.ChannelLookup("worldMatrix", &channel)) || LXx_FAIL(channels.ValueObj(item, channel, &value)) || !matrix.take(value) || LXx_FAIL(matrix.Get4(held)))
        throw std::runtime_error("an item that stands nowhere");
    return matrixOf(held);
}
int numberOf(CLxUser_ChannelRead& channels, CLxUser_Item& item, const char* name) {
    unsigned channel = 0;
    int value = 0;
    if (LXx_FAIL(item.ChannelLookup(name, &channel)) || LXx_FAIL(channels.Integer(item, channel, &value))) throw std::runtime_error(std::string("no channel ") + name);
    return value;
}
double amountOf(CLxUser_ChannelRead& channels, CLxUser_Item& item, const char* name) {
    unsigned channel = 0;
    double value = 0;
    if (LXx_FAIL(item.ChannelLookup(name, &channel)) || LXx_FAIL(channels.Double(item, channel, &value))) throw std::runtime_error(std::string("no channel ") + name);
    return value;
}
// What a skin takes for settled is another at another moment: keyed, or driven. (Modo answers 0 or 1 here, and its LXe_TRUE is 0.)
bool changes(CLxUser_ChannelRead& channels, CLxUser_Item& item, std::initializer_list<const char*> names) {
    for (const char* name : names) {
        unsigned channel = 0;
        if (LXx_OK(item.ChannelLookup(name, &channel)) && channels.IsAnimated(item, int(channel)) != 0) return true;
    }
    return false;
}
// A choice's word, or text: what the channel says as the interface shows it.
std::string wordOf(CLxUser_ChannelRead& channels, CLxUser_Item& item, const char* name) {
    unsigned channel = 0;
    char text[512] = {0};
    if (LXx_FAIL(item.ChannelLookup(name, &channel))) throw std::runtime_error(std::string("no channel ") + name);
    const char* held = nullptr;
    if (LXx_OK(channels.String(item, channel, &held)) && held) return held;
    if (LXx_OK(channels.EncodedInt(item, channel, text, sizeof text))) return text;
    throw std::runtime_error(std::string("no word in ") + name);
}
std::string typeOf(CLxUser_SceneService& service, CLxUser_Item& item) {
    const char* name = nullptr;
    return LXx_OK(service.ItemTypeName(item.Type(), &name)) && name ? name : "";
}
std::string identOf(CLxUser_Item& item) {
    const char* ident = nullptr;
    return LXx_OK(item.Ident(&ident)) && ident ? ident : "";
}

std::unique_ptr<Skin> made(void* sceneObject, const char* meshName, void* meshObject, double time) {
    CLxUser_Scene scene;
    setScene(scene, sceneObject);
    if (scene.SetupMode() == LXe_TRUE) throw std::runtime_error("the setup is being edited");
    CLxUser_SceneService service;
    CLxUser_Item mesh;
    if (!scene.GetItemByIdent(meshName, mesh) && !scene.GetItem(meshName, mesh)) throw std::runtime_error("no such mesh");
    CLxUser_ItemGraph deformers, tree;
    CLxUser_ChannelRead channels, setup;
    if (!scene.GetGraph(LXsGRAPH_DEFORMERS, deformers) || !scene.GetGraph(LXsGRAPH_DEFORMTREE, tree) || !scene.GetChannels(channels, time) || !scene.GetSetupChannels(setup))
        throw std::runtime_error("the scene's deformers");
    auto skin = std::make_unique<Skin>();
    skin->mesh = meshName;
    std::vector<std::string> maps;
    std::string folder;
    const Matrix stood = worldOf(setup, mesh);
    const unsigned count = deformers.Reverse(mesh);
    for (unsigned k = 0; k < count; ++k) {
        CLxUser_Item deformer, joint, above;
        if (!deformers.Reverse(mesh, k, deformer)) throw std::runtime_error("a deformer");
        if (typeOf(service, deformer) != "genInfluence") throw std::runtime_error("bent by a " + typeOf(service, deformer));
        if (changes(channels, deformer, {"enable", "type", "interpolation", "world", "name"})) throw std::runtime_error("an influence that is keyed");
        if (!numberOf(channels, deformer, "enable")) continue;
        if (wordOf(channels, deformer, "type") != "mapWeight" || wordOf(channels, deformer, "interpolation") != "local" || !numberOf(channels, deformer, "world"))
            throw std::runtime_error("an influence by other than a weight map, or not in the world's space");
        if (tree.Forward(deformer) != 1 || !tree.Forward(deformer, 0, above) || typeOf(service, above) != "deformGroup") throw std::runtime_error("an influence outside of a folder");
        if (folder.empty()) {
            folder = identOf(above);
            CLxUser_Item higher;
            if (changes(channels, above, {"enable", "world", "interpolation", "limitEnable", "threshold", "sharpness"})) throw std::runtime_error("a folder that is keyed");
            if (!numberOf(channels, above, "enable") || !numberOf(channels, above, "world") || wordOf(channels, above, "interpolation") != "local" || numberOf(channels, above, "limitEnable") ||
                amountOf(channels, above, "threshold") != 0 || amountOf(channels, above, "sharpness") != 0)
                throw std::runtime_error("a folder that does more than to normalize");
            // (Above it stands the scene, and no other folder.)
            if (tree.Forward(above) && (!tree.Forward(above, 0, higher) || typeOf(service, higher) != "scene")) throw std::runtime_error("a folder in a folder");
        } else if (folder != identOf(above)) throw std::runtime_error("bent by two folders");
        if (deformers.Reverse(deformer) != 1 || !deformers.Reverse(deformer, 0, joint)) throw std::runtime_error("an influence without a joint");
        maps.push_back(wordOf(channels, deformer, "name"));
        skin->joints.push_back(identOf(joint));
        skin->from.push_back(times(stood, inverse(worldOf(setup, joint))));
    }
    if (maps.empty() || maps.size() > 65000) throw std::runtime_error("no joints");

    // The weights, by all threads: each has accessors of its own and a run of the points.
    CLxUser_Mesh own;
    if (!meshObject || !own.set(static_cast<ILxUnknownID>(meshObject))) throw std::runtime_error("no mesh");
    const unsigned points = unsigned(own.NPoints());
    // (Each map is asked for each point, a hundredth of a microsecond of Modo's thread: a second and more of that is no moment to spare.)
    if (std::uint64_t(points) * maps.size() > 100000000u) throw std::runtime_error("too many weights to read beside Modo");
    crew::Crew crew(0);
    const unsigned hands = std::min<unsigned>(crew.count(), std::max(1u, points / 2000u));
    struct Part {
        CLxUser_Point point;
        std::vector<std::uint32_t> counts;
        std::vector<std::uint16_t> of;
        std::vector<float> share;
        bool failed = false;
    };
    std::vector<Part> parts(hands);
    for (Part& part : parts)
        if (!part.point.fromMesh(own)) throw std::runtime_error("the mesh's points");
    std::vector<LXtMeshMapID> ids;
    CLxUser_MeshMap map;
    if (!map.fromMesh(own)) throw std::runtime_error("the mesh's maps");
    for (const std::string& name : maps) {
        if (LXx_FAIL(map.SelectByName(LXi_VMAP_WEIGHT, name.c_str()))) throw std::runtime_error("no weight map " + name);
        ids.push_back(map.ID());
    }
    skin->base.resize(std::size_t(points) * 3);
    const auto read = [&](unsigned hand) {
        Part& part = parts[hand];
        const unsigned begin = unsigned(std::uint64_t(points) * hand / hands), end = unsigned(std::uint64_t(points) * (hand + 1) / hands);
        part.counts.reserve(end - begin);
        for (unsigned p = begin; p < end && !part.failed; ++p) {
            LXtFVector at;
            if (LXx_FAIL(part.point.SelectByIndex(p)) || LXx_FAIL(part.point.Pos(at))) { part.failed = true; return; }
            std::copy(at, at + 3, skin->base.data() + std::size_t(p) * 3);
            const std::size_t had = part.of.size();
            double sum = 0;
            for (std::size_t k = 0; k < ids.size(); ++k) {
                float weight = 0;
                if (part.point.MapValue(ids[k], &weight) != LXe_OK || weight == 0.0f) continue;
                part.of.push_back(std::uint16_t(k)), part.share.push_back(weight), sum += weight;
            }
            // (Weights that come to another sum than one: what a folder makes of those was not tried.)
            if (part.of.size() > had && std::fabs(sum - 1.0) > 2e-3) { part.failed = true; return; }
            for (std::size_t k = had; k < part.share.size(); ++k) part.share[k] = float(part.share[k] / sum);
            part.counts.push_back(std::uint32_t(part.of.size() - had));
        }
    };
    crew.all(hands, read);
    skin->first.reserve(std::size_t(points) + 1);
    skin->first.push_back(0);
    for (Part& part : parts) {
        if (part.failed) throw std::runtime_error("weights that do not come to one");
        for (const std::uint32_t n : part.counts) skin->first.push_back(skin->first.back() + n);
        skin->of.insert(skin->of.end(), part.of.begin(), part.of.end()), skin->share.insert(skin->share.end(), part.share.begin(), part.share.end());
    }
    return skin;
}

// Some of the points, each by the mean of its joints' moves.
void blend(const Skin& skin, const std::vector<Matrix>& moves, std::size_t from, std::size_t to, float* out) {
    for (std::size_t p = from; p < to; ++p) {
        const float* at = skin.base.data() + p * 3;
        const std::uint32_t begin = skin.first[p], end = skin.first[p + 1];
        if (begin == end) {
            std::copy(at, at + 3, out + p * 3);
            continue;
        }
        double m[12] = {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0};
        for (std::uint32_t k = begin; k < end; ++k) {
            const double* move = moves[skin.of[k]].data();
            const double much = skin.share[k];
            for (int i = 0; i < 12; ++i) m[i] += much * move[i];
        }
        for (int k = 0; k < 3; ++k) out[p * 3 + std::size_t(k)] = float(at[0] * m[k] + at[1] * m[3 + k] + at[2] * m[6 + k] + m[9 + k]);
    }
}

// The points in the pose the joints have at a moment, three numbers each, in the mesh's own order.
void pose(const Skin& skin, void* sceneObject, double time, float* out) {
    CLxUser_Scene scene;
    setScene(scene, sceneObject);
    // (There the joints are being placed in the mesh, which does not go with them, and what they stood by is no longer so.)
    if (scene.SetupMode() == LXe_TRUE) throw std::runtime_error("the setup is being edited");
    CLxUser_ChannelRead channels;
    CLxUser_Item mesh;
    if (!scene.GetChannels(channels, time) || (!scene.GetItemByIdent(skin.mesh.c_str(), mesh) && !scene.GetItem(skin.mesh.c_str(), mesh))) throw std::runtime_error("no such mesh");
    const Matrix home = inverse(worldOf(channels, mesh));
    std::vector<Matrix> moves(skin.joints.size());
    for (std::size_t k = 0; k < moves.size(); ++k) {
        CLxUser_Item joint;
        if (!scene.GetItemByIdent(skin.joints[k].c_str(), joint) && !scene.GetItem(skin.joints[k].c_str(), joint)) throw std::runtime_error("a joint is gone");
        moves[k] = times(times(skin.from[k], worldOf(channels, joint)), home);
    }
    // (By four threads, which ask Modo for nothing: a sum for each point.)
    const std::size_t points = skin.first.size() - 1, hands = std::min<std::size_t>(4, 1 + points / 8000);
    std::vector<std::thread> others;
    std::size_t left = 1;  // (what no thread could be had for is done here)
    try {
        for (; left < hands; ++left)
            others.emplace_back([&, hand = left] { blend(skin, moves, points * hand / hands, points * (hand + 1) / hands, out); });
    } catch (const std::exception&) {}
    blend(skin, moves, 0, points / hands, out);
    if (left < hands) blend(skin, moves, points * left / hands, points, out);
    for (std::thread& other : others) other.join();
}
}  // namespace

// mesh: the mesh item's name; object: its own points (not bent), the address Python holds; points: how many it has. Null, and why (200 letters), where it is
// not bent by weighted joints alone.
extern "C" __declspec(dllexport) void* MR_skin(void* scene, const char* mesh, void* object, double time, long long* points, char* why) {
    std::string said;
    try {
        std::unique_ptr<Skin> skin;
        modo::within([&] { skin = made(scene, mesh, object, time); }, "A mesh's joints");
        *points = (long long)(skin->first.size()) - 1;
        return skin.release();
    } catch (const std::exception& failure) { said = failure.what(); }
      catch (...) { said = "unknown"; }
    std::strncpy(why, said.c_str(), 199), why[199] = 0;
    return nullptr;
}
// How many points were written to out (three numbers each), which is as many as MR_skin said; -1 where a joint or the mesh is gone.
extern "C" __declspec(dllexport) long long MR_skin_points(void* skin, void* scene, double time, float* out) {
    try {
        const Skin& held = *static_cast<const Skin*>(skin);
        modo::within([&] { pose(held, scene, time, out); }, "Where the joints stand");
        return (long long)(held.first.size()) - 1;
    } catch (...) {}
    return -1;
}
// How far Modo's own points of that moment (his, as many) lie off them at the most, in parts of the mesh's size; less than nothing where they cannot be had.
extern "C" __declspec(dllexport) double MR_skin_apart(void* skin, void* scene, double time, const float* his) {
    try {
        const Skin& held = *static_cast<const Skin*>(skin);
        std::vector<float> mine(held.base.size());
        modo::within([&] { pose(held, scene, time, mine.data()); }, "Where the joints stand");
        double least[3] = {1e300, 1e300, 1e300}, most[3] = {-1e300, -1e300, -1e300}, off = 0, size = 0;
        for (std::size_t p = 0; p + 2 < mine.size(); p += 3) {
            double far = 0;
            for (std::size_t k = 0; k < 3; ++k) {
                const double v = his[p + k], d = v - mine[p + k];
                least[k] = std::min(least[k], v), most[k] = std::max(most[k], v), far += d * d;
            }
            if (!(far <= off)) off = far;
        }
        for (int k = 0; k < 3; ++k) size += (most[k] - least[k]) * (most[k] - least[k]);
        return size > 0 && std::isfinite(off) ? std::sqrt(off / size) : -1.0;
    } catch (...) {}
    return -1.0;
}
extern "C" __declspec(dllexport) void MR_skin_free(void* skin) { delete static_cast<Skin*>(skin); }
