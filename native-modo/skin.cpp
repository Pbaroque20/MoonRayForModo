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
//
// MR_skins_points gives those of several meshes at once: a dragon's body and its teeth and claws hang on the same joints, and each was asked for once for
// either. Of the 5.5 ms that a step of its shoulder took here, 2.1 went on asking, and 2.2 on waiting for threads that had begun late, beside a renderer
// that had the processor (2027-01-01): now whoever is free helps, and nobody is waited for who has not begun (shared). And the steps of one pull, whose
// number they come with, ask for the joints that it moves alone.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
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
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <initializer_list>
#include <memory>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>
#include <immintrin.h>

namespace {
using Matrix = std::array<double, 12>;  // three rows of its directions, and its place (row vectors)
using Move = std::array<double, 16>;    // a joint's move as the sums take it: the same four rows, each with a nothing at its end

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
    std::vector<Move> moves;              // its joints' moves at the last step of the pull of that number
    long long pull = 0;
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

Move moveOf(const Matrix& m) {
    Move out;
    for (std::size_t row = 0; row < 4; ++row)
        for (std::size_t k = 0; k < 4; ++k) out[row * 4 + k] = k < 3 ? m[row * 3 + k] : 0.0;
    return out;
}

// Some of the points, each by the mean of its joints' moves.
void blend(const Skin& skin, const std::vector<Move>& moves, std::size_t from, std::size_t to, float* out) {
    for (std::size_t p = from; p < to; ++p) {
        const float* at = skin.base.data() + p * 3;
        const std::uint32_t begin = skin.first[p], end = skin.first[p + 1];
        if (begin == end) {
            std::copy(at, at + 3, out + p * 3);
            continue;
        }
        double m[16] = {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0};
        for (std::uint32_t k = begin; k < end; ++k) {
            const double* move = moves[skin.of[k]].data();
            const double much = skin.share[k];
            for (int i = 0; i < 16; ++i) m[i] += much * move[i];
        }
        for (int k = 0; k < 3; ++k) out[p * 3 + std::size_t(k)] = float(at[0] * m[k] + at[1] * m[4 + k] + at[2] * m[8 + k] + m[12 + k]);
    }
}
// The same sums in the same order, and so the same points to the last bit, four numbers at once (tests/test_skins.py holds both against one another). Nothing
// of it is kept on the stack, which this compiler does not align for such numbers on Windows.
__attribute__((target("avx"))) void blendByFours(const Skin& skin, const std::vector<Move>& moves, std::size_t from, std::size_t to, float* out) {
    for (std::size_t p = from; p < to; ++p) {
        const float* at = skin.base.data() + p * 3;
        const std::uint32_t begin = skin.first[p], end = skin.first[p + 1];
        if (begin == end) {
            std::copy(at, at + 3, out + p * 3);
            continue;
        }
        __m256d a = _mm256_setzero_pd(), b = a, c = a, d = a;
        for (std::uint32_t k = begin; k < end; ++k) {
            const double* move = moves[skin.of[k]].data();
            const __m256d much = _mm256_set1_pd(double(skin.share[k]));
            a = _mm256_add_pd(a, _mm256_mul_pd(much, _mm256_loadu_pd(move)));
            b = _mm256_add_pd(b, _mm256_mul_pd(much, _mm256_loadu_pd(move + 4)));
            c = _mm256_add_pd(c, _mm256_mul_pd(much, _mm256_loadu_pd(move + 8)));
            d = _mm256_add_pd(d, _mm256_mul_pd(much, _mm256_loadu_pd(move + 12)));
        }
        __m256d sum = _mm256_mul_pd(_mm256_set1_pd(double(at[0])), a);
        sum = _mm256_add_pd(sum, _mm256_mul_pd(_mm256_set1_pd(double(at[1])), b));
        sum = _mm256_add_pd(sum, _mm256_mul_pd(_mm256_set1_pd(double(at[2])), c));
        const __m128 said = _mm256_cvtpd_ps(_mm256_add_pd(sum, d));
        _mm_storel_pi(reinterpret_cast<__m64*>(out + p * 3), said);
        _mm_store_ss(out + p * 3 + 2, _mm_movehl_ps(said, said));
    }
}
void bend(const Skin& skin, const std::vector<Move>& moves, std::size_t from, std::size_t to, float* out) {
    static const bool fours = __builtin_cpu_supports("avx") != 0;
    (fours ? blendByFours : blend)(skin, moves, from, to, out);
}

// work(from, to) over [0, count), a piece at a time, by this thread and by whichever of the system's own threads come to it: one that has not begun when
// nothing is left is not waited for. It asks Modo for nothing.
struct Share {
    const std::function<void(std::size_t, std::size_t)>* work;
    std::size_t count, piece;
    std::atomic<std::size_t> next{0};
    void take() {
        for (std::size_t from; (from = next.fetch_add(piece)) < count;) (*work)(from, std::min(count, from + piece));
    }
};
void CALLBACK helps(PTP_CALLBACK_INSTANCE, void* with, PTP_WORK) { static_cast<Share*>(with)->take(); }
void shared(std::size_t count, std::size_t piece, const std::function<void(std::size_t, std::size_t)>& work) {
    Share share{&work, count, piece};
    PTP_WORK help = count > piece ? CreateThreadpoolWork(helps, &share, nullptr) : nullptr;
    if (help)
        for (std::size_t hand = std::min<std::size_t>(3, (count - 1) / piece); hand; --hand) SubmitThreadpoolWork(help);
    share.take();
    if (help) WaitForThreadpoolWorkCallbacks(help, TRUE), CloseThreadpoolWork(help);
}

// Where a scene's items stand at a moment, each asked for once.
class Standing {
    CLxUser_Scene scene;
    CLxUser_ChannelRead channels;
    std::unordered_map<std::string, Matrix> known;

public:
    Standing(void* sceneObject, double time) {
        setScene(scene, sceneObject);
        // (There the joints are being placed in the mesh, which does not go with them, and what they stood by is no longer so.)
        if (scene.SetupMode() == LXe_TRUE) throw std::runtime_error("the setup is being edited");
        if (!scene.GetChannels(channels, time)) throw std::runtime_error("the scene's channels");
    }
    const Matrix& of(const std::string& name, const char* gone) {
        const auto held = known.find(name);
        if (held != known.end()) return held->second;
        CLxUser_Item item;
        if (!scene.GetItemByIdent(name.c_str(), item) && !scene.GetItem(name.c_str(), item)) throw std::runtime_error(gone);
        return known.emplace(name, worldOf(channels, item)).first->second;
    }
};

// What a pull moves, and its number; number 0: nothing is known of it.
struct Pull {
    long long number = 0;
    std::unordered_set<std::string> moves;
};

// A skin's moves, a joint each: from where it stood in the setup to where it stands now. At the steps of a pull after its first, those that it moves.
void look(Skin& skin, Standing& standing, const Pull& pull) {
    const bool on = pull.number && skin.pull == pull.number && skin.moves.size() == skin.joints.size() && !pull.moves.count(skin.mesh);
    skin.pull = 0;          // (whatever fails below, the next one asks for all)
    const Matrix home = inverse(standing.of(skin.mesh, "no such mesh"));
    skin.moves.resize(skin.joints.size());
    for (std::size_t k = 0; k < skin.joints.size(); ++k)
        if (!on || pull.moves.count(skin.joints[k])) skin.moves[k] = moveOf(times(times(skin.from[k], standing.of(skin.joints[k], "a joint is gone")), home));
    skin.pull = pull.number;
}

// Several skins' points in the pose the joints have at a moment, three numbers each, in each mesh's own order.
void pose(const std::vector<Skin*>& skins, void* sceneObject, double time, float* const* outs, const Pull& pull = {}) {
    {
        Standing standing(sceneObject, time);
        for (Skin* skin : skins) look(*skin, standing, pull);
    }
    for (std::size_t n = 0; n < skins.size(); ++n)
        shared(skins[n]->first.size() - 1, 8000, [&](std::size_t from, std::size_t to) { bend(*skins[n], skins[n]->moves, from, to, outs[n]); });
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
        Skin& held = *static_cast<Skin*>(skin);
        modo::within([&] { pose({&held}, scene, time, &out); }, "Where the joints stand");
        return (long long)(held.first.size()) - 1;
    } catch (...) {}
    return -1;
}
// The same of several of them at one moment (outs: a place for each), a joint that bends more than one asked for once. pull, moved: the number of the pull
// that this is a step of, and the items that it moves, one to a line; 0, and every joint is asked for. How many there were; -1 where one cannot be had.
extern "C" __declspec(dllexport) int MR_skins_points(int count, void* const* skins, void* scene, double time, float* const* outs, long long pull, const char* moved) {
    try {
        std::vector<Skin*> held;
        for (int n = 0; n < count; ++n) held.push_back(static_cast<Skin*>(skins[n]));
        Pull by;
        by.number = pull;
        for (const char* at = pull && moved ? moved : ""; *at;) {
            const char* end = std::strchr(at, '\n');
            by.moves.emplace(at, end ? std::size_t(end - at) : std::strlen(at));
            at = end ? end + 1 : "";
        }
        modo::within([&] { pose(held, scene, time, outs, by); }, "Where the joints stand");
        return count;
    } catch (...) {}
    return -1;
}
// For the test that both ways of bending give the same: count points of a skin made up of joints moves (sixteen numbers each) by plain sums (0) or by fours (1;
// 0 comes back where the processor has none).
extern "C" __declspec(dllexport) int MR_skin_try(int fours, int count, const float* base, const unsigned* first, const unsigned short* of, const float* share, int joints, const double* moves, float* out) {
    if (fours && !__builtin_cpu_supports("avx")) return 0;
    Skin skin;
    skin.base.assign(base, base + 3 * std::size_t(count));
    skin.first.assign(first, first + count + 1);
    skin.of.assign(of, of + skin.first.back()), skin.share.assign(share, share + skin.first.back());
    std::vector<Move> held(static_cast<std::size_t>(joints));
    for (std::size_t k = 0; k < held.size(); ++k) std::copy(moves + 16 * k, moves + 16 * k + 16, held[k].data());
    if (fours == 2) shared(std::size_t(count), 500, [&](std::size_t from, std::size_t to) { bend(skin, held, from, to, out); });
    else (fours ? blendByFours : blend)(skin, held, 0, std::size_t(count), out);
    return 1;
}
// How far Modo's own points of that moment (his, as many) lie off them at the most, in parts of the mesh's size; less than nothing where they cannot be had.
extern "C" __declspec(dllexport) double MR_skin_apart(void* skin, void* scene, double time, const float* his) {
    try {
        Skin& held = *static_cast<Skin*>(skin);
        std::vector<float> mine(held.base.size());
        float* const out = mine.data();
        modo::within([&] { pose({&held}, scene, time, &out); }, "Where the joints stand");
        double least[3] = {1e300, 1e300, 1e300}, most[3] = {-1e300, -1e300, -1e300}, off = 0, size = 0;
        for (std::size_t p = 0; p + 2 < mine.size(); p += 3) {
            double away = 0;
            for (std::size_t k = 0; k < 3; ++k) {
                const double v = his[p + k], d = v - mine[p + k];
                least[k] = std::min(least[k], v), most[k] = std::max(most[k], v), away += d * d;
            }
            if (!(away <= off)) off = away;
        }
        for (int k = 0; k < 3; ++k) size += (most[k] - least[k]) * (most[k] - least[k]);
        return size > 0 && std::isfinite(off) ? std::sqrt(off / size) : -1.0;
    } catch (...) {}
    return -1.0;
}
extern "C" __declspec(dllexport) void MR_skin_free(void* skin) { delete static_cast<Skin*>(skin); }
