// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
//
// MoonRay's display filters run over pictures already made, with MoonRay's own filter DSOs, as MoonRay runs them
// (rndr/DisplayFilterDriver.cc) and as XPU2 runs them over its buffers (xpu2/interactive/aov_display.h, whose graph and
// tiles this keeps). For what MoonRay's own run cannot do: a film filter's grain laid over the denoised picture, not
// over the noisy one MoonRay renders and the denoiser then takes it for (the user, 2026-12-22: "treat denoiser prior to
// the film grain when vintage filter is applied", "the denoiser shouldn't denoise that grain"), and the display filters
// of MoonLightIPR's pictures, which MoonRay never renders ("make moonlightIPR support the display filters").
//
//   modo_display_filters.exe <filters.rdla> [--input <render output> <picture> <layer>]... [--output <render output> <file>]...
// filters.rdla holds the display filters, the render outputs they read and those that make their pictures (a scene of
// those alone: nothing else is loaded). Each --input gives the picture standing for a render output a filter reads:
// <layer> names the picture's channels ("input2" for input2.R, input2.G, input2.B, or input2 alone), "-" its own
// R, G, B (or its first one to three channels), "@1" or "@2" its first one or two (a depth or motion vectors held in a
// colour picture), "@turn:<nine numbers>" its three as a direction, each new one its product with a row of the nine (normals
// in the world's space given in the camera's, where MoonRay has them). A PFM is read here (OIIO 3.1.17 scrambles large ones), any other file through OIIO. An input with no
// picture given is the scene's fatal colour, as MoonRay has a missing one. Each --output names a display filter's
// render output, and the file its picture is written to: a PFM where its name ends so, else an EXR (R, G, B).
// Either picture may be "memory:<name>" in place of a file: a named file mapping of the caller's (Windows' shared memory),
// large enough, the bytes of a PFM in it.
// The DSOs are looked for in RDL2_DSO_PATH, else beside this program (the runtime). Prints "@@MODO_FILTERS <output>
// <file>" for each picture written; exits 1 with a line on stderr where it cannot.
//
//   modo_display_filters.exe --serve
// Kept running for a preview whose pictures follow one another (live_filters.py: MoonLightIPR's), so that each does not
// wait on the start and the scene. Lines on stdin, their fields apart by tabs:
//   scene  <filters.rdla>
//   run  <n>  [--input  <render output>  <picture>  <layer>]...  --output  <render output>  <file>...
//   quit
// and "@@MODO_FILTERS DONE <n>" or "@@MODO_FILTERS FAILED <n> <why>" for each run (n 0: the scene). It ends with stdin.
//
// A filter's tiles are spread over the processor's threads, as MoonRay spreads them. The picture ends at its own edge:
// MoonRay's is rounded up to whole tiles, and a filter that reads far sees the empty rows and columns past the top and
// right as picture (a blur is darker there where a side is no multiple of 8). Paths and names are UTF-8.
#include <scene_rdl2/scene/rdl2/rdl2.h>
#include <scene_rdl2/scene/rdl2/AsciiReader.h>
#include <scene_rdl2/scene/rdl2/RenderOutput.h>
#include <scene_rdl2/scene/rdl2/DisplayFilter.h>
#include <scene_rdl2/scene/rdl2/SceneVariables.h>
#include <scene_rdl2/common/math/ispc/Typesv.h>
#include <moonray/rendering/displayfilter/DisplayFilter.h>
#include <moonray/rendering/displayfilter/InputBuffer.h>
#include <OpenImageIO/imageio.h>
#include <windows.h>
#include <shellapi.h>
#include <algorithm>
#include <atomic>
#include <cctype>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <functional>
#include <sstream>
#include <iostream>
#include <map>
#include <memory>
#include <string>
#include <thread>
#include <vector>

namespace rdl = scene_rdl2::rdl2;
namespace df = moonray::displayfilter;
using VariablePixelBuffer = scene_rdl2::fb_util::VariablePixelBuffer;
using U32 = unsigned;

namespace {

struct Picture {
    U32 width = 0, height = 0, channels = 0;
    std::vector<float> data;  // rows from the top, channels interleaved
    // Where its pixels lie (an EXR's data window) and its frame (display window): an overscan render's go past the frame.
    int x = 0, y = 0, fullX = 0, fullY = 0, fullWidth = 0, fullHeight = 0;
};

// Memory this program and its caller both see ("memory:<name>"), a picture's bytes in it as a PFM file has them. A preview's
// pictures come and go by it. They went through files, each written, read back and scanned on Modo's own thread or this
// program's, 25 MB each way for a picture of 1920 by 1080: a hard disk stood still for up to two seconds at a time, and Modo
// with it (the user, 2026-12-25: "moonlightIPR seems to hang with vintagefilter AOV active").
const std::string Memory = "memory:";
bool inMemory(const std::string& path) { return path.compare(0, Memory.size(), Memory) == 0; }
class Shared {
public:
    explicit Shared(const std::string& path) {
        const std::string name = path.substr(Memory.size());
        std::wstring wide(size_t(std::max(1, MultiByteToWideChar(CP_UTF8, 0, name.c_str(), -1, nullptr, 0))), L'\0');
        MultiByteToWideChar(CP_UTF8, 0, name.c_str(), -1, &wide[0], int(wide.size()));
        mapping_ = OpenFileMappingW(FILE_MAP_READ | FILE_MAP_WRITE, FALSE, wide.c_str());
        if (mapping_) bytes_ = static_cast<char*>(MapViewOfFile(mapping_, FILE_MAP_READ | FILE_MAP_WRITE, 0, 0, 0));
        MEMORY_BASIC_INFORMATION region{};
        if (!bytes_ || !VirtualQuery(bytes_, &region, sizeof(region))) {
            close();
            throw std::runtime_error("cannot open " + path);
        }
        size_ = region.RegionSize;
    }
    ~Shared() { close(); }
    Shared(const Shared&) = delete;
    Shared& operator=(const Shared&) = delete;
    char* bytes() const { return bytes_; }
    size_t size() const { return size_; }

private:
    void close() {
        if (bytes_) UnmapViewOfFile(bytes_);
        if (mapping_) CloseHandle(mapping_);
        bytes_ = nullptr;
        mapping_ = nullptr;
    }
    HANDLE mapping_ = nullptr;
    char* bytes_ = nullptr;
    size_t size_ = 0;
};

// A PFM's head: "PF" colour or "Pf" grey, its size, its scale (negative: little endian), and the byte that ends it.
Picture pfmHead(std::istream& in, const std::string& path) {
    std::string magic;
    double scale = 0;
    Picture p;
    if (!(in >> magic >> p.width >> p.height >> scale) || (magic != "PF" && magic != "Pf") || !p.width || !p.height)
        throw std::runtime_error("not a PFM: " + path);
    in.get();
    if (scale > 0) throw std::runtime_error("a big-endian PFM: " + path);
    p.channels = magic == "PF" ? 3 : 1;
    return p;
}

// A PFM (the kit's in-memory pictures): its head, then rows of floats from the bottom.
Picture readPfm(const std::string& path) {
    Picture p;
    size_t row = 0;
    auto take = [&](const char* rows) {
        p.data.resize(size_t(p.width) * p.height * p.channels);
        for (U32 y = 0; y < p.height; ++y)
            std::memcpy(reinterpret_cast<char*>(p.data.data()) + size_t(y) * row, rows + size_t(p.height - 1 - y) * row, row);
    };
    if (inMemory(path)) {
        const Shared from(path);
        std::istringstream in(std::string(from.bytes(), std::min<size_t>(from.size(), 64)));
        p = pfmHead(in, path);
        row = size_t(p.width) * p.channels * sizeof(float);
        const size_t start = size_t(in.tellg());
        if (from.size() < start || (from.size() - start) / row < p.height) throw std::runtime_error("a PFM cut short: " + path);
        take(from.bytes() + start);
        return p;
    }
    std::ifstream in(std::filesystem::u8path(path), std::ios::binary);
    p = pfmHead(in, path);
    row = size_t(p.width) * p.channels * sizeof(float);
    std::vector<char> rows(row * p.height);
    if (!in.read(rows.data(), std::streamsize(rows.size()))) throw std::runtime_error("a PFM cut short: " + path);
    take(rows.data());
    return p;
}

// Where a channel's name ends in one of these, its place among the picture's channels: R G B, X Y Z.
int rank(const std::string& name) {
    const size_t dot = name.find_last_of('.');
    const std::string end = dot == std::string::npos ? name : name.substr(dot + 1);
    static const char* order[] = {"R", "G", "B", "X", "Y", "Z", "r", "g", "b", "x", "y", "z"};
    for (int i = 0; i < 12; ++i)
        if (end == order[i]) return i % 3;
    return 3;
}

// The picture with its first one or two channels alone ("@1", "@2"), its directions turned ("@turn:..."), or as it is.
Picture first(Picture p, const std::string& layer) {
    if (layer.rfind("@turn:", 0) == 0) {
        float m[9];
        std::istringstream numbers(layer.substr(6));
        for (float& v : m)
            if (!(numbers >> v)) throw std::runtime_error("nine numbers are wanted: " + layer);
        if (p.channels == 3)
            for (size_t i = 0, n = size_t(p.width) * p.height; i < n; ++i) {
                float* v = p.data.data() + i * 3;
                const float x = v[0], y = v[1], z = v[2];
                for (int r = 0; r < 3; ++r) v[r] = x * m[r * 3] + y * m[r * 3 + 1] + z * m[r * 3 + 2];
            }
        return p;
    }
    if (layer[0] == '@' && layer != "@1" && layer != "@2") throw std::runtime_error("no such channels: " + layer);
    const U32 kept = layer == "@1" ? 1u : layer == "@2" ? 2u : p.channels;
    if (kept >= p.channels) return p;
    for (size_t i = 0, n = size_t(p.width) * p.height; i < n; ++i)
        for (U32 c = 0; c < kept; ++c) p.data[i * kept + c] = p.data[i * p.channels + c];
    p.channels = kept;
    p.data.resize(size_t(p.width) * p.height * kept);
    return p;
}

// The picture's channels named by layer ("-": R, G, B, or its first one to three), in R G B order.
Picture readPicture(const std::string& path, const std::string& layer) {
    const std::string lower = [&] { std::string s = path; for (char& c : s) c = char(std::tolower((unsigned char)c)); return s; }();
    if (inMemory(path) || (lower.size() > 4 && lower.compare(lower.size() - 4, 4, ".pfm") == 0)) {
        if (layer != "-" && layer[0] != '@') throw std::runtime_error("a PFM has no layers: " + path);
        return first(readPfm(path), layer);
    }
    auto in = OIIO::ImageInput::open(path);
    if (!in) throw std::runtime_error("cannot open " + path + ": " + OIIO::geterror());
    const OIIO::ImageSpec& spec = in->spec();
    std::vector<int> chosen;
    const bool plain = layer == "-" || layer[0] == '@';
    for (int c = 0; c < spec.nchannels; ++c) {
        const std::string& name = spec.channelnames[size_t(c)];
        if (plain ? (name == "R" || name == "G" || name == "B") : (name == layer || name.rfind(layer + ".", 0) == 0))
            chosen.push_back(c);
    }
    if (chosen.empty() && plain)
        for (int c = 0; c < std::min(spec.nchannels, 3); ++c) chosen.push_back(c);
    if (chosen.empty()) throw std::runtime_error("no channels " + layer + " in " + path);
    std::stable_sort(chosen.begin(), chosen.end(), [&](int a, int b) { return rank(spec.channelnames[size_t(a)]) < rank(spec.channelnames[size_t(b)]); });
    if (chosen.size() > 3) chosen.resize(3);
    Picture p;
    p.width = U32(spec.width);
    p.height = U32(spec.height);
    p.channels = U32(chosen.size());
    p.x = spec.x;
    p.y = spec.y;
    p.fullX = spec.full_x;
    p.fullY = spec.full_y;
    p.fullWidth = spec.full_width;
    p.fullHeight = spec.full_height;
    std::vector<float> all(size_t(spec.width) * spec.height * spec.nchannels);
    if (!in->read_image(0, 0, 0, spec.nchannels, OIIO::TypeDesc::FLOAT, all.data()))
        throw std::runtime_error("cannot read " + path + ": " + in->geterror());
    p.data.resize(size_t(p.width) * p.height * p.channels);
    for (size_t i = 0, n = size_t(p.width) * p.height; i < n; ++i)
        for (U32 c = 0; c < p.channels; ++c) p.data[i * p.channels + c] = all[i * spec.nchannels + size_t(chosen[c])];
    return first(std::move(p), layer);
}

// Written with the windows of the picture it was made from (where), so that it lies over it pixel for pixel.
void writePicture(const std::string& path, U32 width, U32 height, const std::vector<float>& rgb, const Picture* where) {
    if (inMemory(path)) {
        const Shared to(path);
        std::ostringstream head;
        head << "PF\n" << width << ' ' << height << "\n-1.0\n";
        const std::string first = head.str();
        const size_t row = size_t(width) * 3;
        if (to.size() < first.size() + row * height * sizeof(float)) throw std::runtime_error("no room for the picture in " + path);
        std::memcpy(to.bytes(), first.data(), first.size());
        for (U32 y = 0; y < height; ++y)
            std::memcpy(to.bytes() + first.size() + size_t(y) * row * sizeof(float), rgb.data() + size_t(height - 1 - y) * row, row * sizeof(float));
        return;
    }
    if (path.size() > 4 && path.compare(path.size() - 4, 4, ".pfm") == 0) {
        // Written beside its name and moved there, so that whoever waits for it never reads half of it.
        const auto target = std::filesystem::u8path(path), part = std::filesystem::u8path(path + ".part");
        {
            std::ofstream out(part, std::ios::binary);
            out << "PF\n" << width << ' ' << height << "\n-1.0\n";
            const size_t row = size_t(width) * 3;
            for (U32 y = 0; y < height; ++y)
                out.write(reinterpret_cast<const char*>(rgb.data() + size_t(height - 1 - y) * row), std::streamsize(row * sizeof(float)));
            if (!out) throw std::runtime_error("cannot write " + path);
        }
        std::filesystem::rename(part, target);
        return;
    }
    auto out = OIIO::ImageOutput::create(path);
    if (!out) throw std::runtime_error("cannot write " + path + ": " + OIIO::geterror());
    OIIO::ImageSpec spec(int(width), int(height), 3, OIIO::TypeDesc::FLOAT);
    if (where && where->fullWidth > 0 && where->fullHeight > 0) {
        spec.x = where->x;
        spec.y = where->y;
        spec.full_x = where->fullX;
        spec.full_y = where->fullY;
        spec.full_width = where->fullWidth;
        spec.full_height = where->fullHeight;
    }
    spec.attribute("compression", "zip");
    if (!out->open(path, spec) || !out->write_image(OIIO::TypeDesc::FLOAT, rgb.data()) || !out->close())
        throw std::runtime_error("cannot write " + path + ": " + out->geterror());
}

class Filters {
public:
    // channels: the render outputs there are pictures for, and how many channels each has.
    Filters(rdl::SceneContext& context, std::map<std::string, U32> channels, U32 width, U32 height)
        : context_(context), channels_(std::move(channels)), width_(width), height_(height),
          alignedWidth_((width + 7) & ~7u), alignedHeight_((height + 7) & ~7u),
          threads_(std::max(1u, std::min(64u, std::thread::hardware_concurrency()))) {}
    bool fits(const std::map<std::string, U32>& channels, U32 width, U32 height) const {
        return channels == channels_ && width == width_ && height == height_;
    }

    // DisplayFilterDriver::createDAG: the outputs' filters, the filters they read, then the render outputs they read.
    void build(const std::vector<const rdl::RenderOutput*>& outputs) {
        const df::InitializeData init(width_, height_);
        std::function<int(const rdl::DisplayFilter*)> filterNode = [&](const rdl::DisplayFilter* f) -> int {
            for (size_t i = 0; i < dag_.size(); ++i)
                if (dag_[i].type == NodeFilter && dag_[i].filter == f) return int(i);
            dag_.push_back(Node{NodeFilter, f});
            const int me = int(dag_.size() - 1);
            dag_[me].buffer = std::make_shared<VariablePixelBuffer>();
            dag_[me].buffer->init(VariablePixelBuffer::FLOAT3, alignedWidth_, alignedHeight_);
            df::InputData d;
            f->getInputData(init, d);
            for (size_t k = 0; k < d.mInputs.size(); ++k) {
                const rdl::SceneObject* in = d.mInputs[k];
                int child = -1;
                if (in && in->isA<rdl::DisplayFilter>()) {
                    child = filterNode(in->asA<rdl::DisplayFilter>());
                } else if (in && in->isA<rdl::RenderOutput>()) {
                    const rdl::RenderOutput* ro = in->asA<rdl::RenderOutput>();
                    if (ro->getResult() == rdl::RenderOutput::RESULT_DISPLAY_FILTER) {
                        if (const rdl::DisplayFilter* g = ro->getDisplayFilter()) child = filterNode(g);
                    } else {
                        child = pictureNode(ro->getName());
                    }
                }
                dag_[me].children.push_back(child);
                dag_[me].windows.push_back(k < d.mWindowWidths.size() ? d.mWindowWidths[k] : 0);
                if (child < 0) dag_[me].bad = true;
            }
            return me;
        };
        for (const rdl::RenderOutput* ro : outputs)
            if (const rdl::DisplayFilter* f = ro->getDisplayFilter()) filterNode(f);
        // The filters in an order that runs each after those it reads.
        std::vector<char> seen(dag_.size(), 0);
        std::function<void(int)> visit = [&](int i) {
            if (i < 0 || seen[size_t(i)] || dag_[size_t(i)].type != NodeFilter) return;
            seen[size_t(i)] = 1;
            for (int c : dag_[size_t(i)].children) visit(c);
            order_.push_back(i);
        };
        for (size_t i = 0; i < dag_.size(); ++i) visit(int(i));
        // The input buffers (createInputBuffers), each thread's own: a window rounded to whole tiles about the tile, or
        // the whole buffer.
        for (Node& n : dag_) {
            if (n.type != NodeFilter) continue;
            n.inputs.resize(threads_);
            for (auto& mine : n.inputs)
                for (size_t k = 0; k < n.children.size(); ++k) {
                    mine.emplace_back();
                    if (n.children[k] < 0) continue;
                    const Node& c = dag_[size_t(n.children[k])];
                    auto in = std::make_unique<df::InputBuffer>();
                    if (n.windows[k] == 0) {
                        in->init(c.buffer);
                        in->setStartPixel(0, 0);
                    } else {
                        const int w = n.windows[k] - 1;
                        const int window = int(std::max(VLEN / 8u, 1u) + 2 * (w / 8 + (w % 8 > 0))) * 8;
                        in->init(c.buffer->getFormat(), unsigned(window), unsigned(window));
                    }
                    mine.back() = std::move(in);
                }
        }
    }

    // Every filter, each after those it reads (one with a missing input: the fatal colour throughout).
    void run(const std::map<std::string, Picture>& pictures) {
        for (Node& n : dag_)
            if (n.type == NodeAov) fill(n, pictures.at(n.name));
        const scene_rdl2::math::Color fatal = context_.getSceneVariables().get(rdl::SceneVariables::sFatalColor);
        for (int i : order_) {
            Node& n = dag_[size_t(i)];
            auto& buf = n.buffer->getFloat3Buffer();
            if (n.bad) {
                buf.clear(scene_rdl2::math::Vec3f(fatal.r, fatal.g, fatal.b));
                continue;
            }
            buf.clear(scene_rdl2::math::Vec3f(0.0f));
            const U32 across = alignedWidth_ / 8, tiles = across * (alignedHeight_ / 8), share = 16;
            std::atomic<U32> next{0};
            auto work = [&](std::vector<std::unique_ptr<df::InputBuffer>>& mine) {
                for (U32 t; (t = next.fetch_add(share)) < tiles;)
                    for (U32 e = std::min(t + share, tiles); t < e; ++t) runTile(n, mine, t % across, t / across);
            };
            std::vector<std::thread> pool;
            for (unsigned k = 0; k < threads_; ++k) pool.emplace_back([&, k] { work(n.inputs[k]); });
            for (std::thread& t : pool) t.join();
        }
    }

    // A filter's picture, three floats a pixel, rows from the top.
    std::vector<float> picture(const rdl::DisplayFilter* f) const {
        std::vector<float> px(size_t(width_) * height_ * 3, 0.0f);
        for (const Node& n : dag_) {
            if (n.type != NodeFilter || n.filter != f) continue;
            for (U32 y = 0; y < height_; ++y)
                for (U32 x = 0; x < width_; ++x) {
                    const auto& p = n.buffer->getFloat3Buffer().getPixel(x, y);
                    float* d = px.data() + (size_t(height_ - 1 - y) * width_ + x) * 3;
                    d[0] = p.x;
                    d[1] = p.y;
                    d[2] = p.z;
                }
        }
        return px;
    }

private:
    enum NodeType { NodeFilter, NodeAov };
    struct Node {
        NodeType type;
        const rdl::DisplayFilter* filter = nullptr;
        std::string name;  // an input's render output
        std::shared_ptr<VariablePixelBuffer> buffer;
        std::vector<int> children;
        std::vector<int> windows;
        std::vector<std::vector<std::unique_ptr<df::InputBuffer>>> inputs;  // by thread, then by input
        bool bad = false;
    };

    // A render output's node, for a picture of its channels in a buffer of the film's aligned size. -1 where there is no
    // picture for it.
    int pictureNode(const std::string& name) {
        for (size_t i = 0; i < dag_.size(); ++i)
            if (dag_[i].type == NodeAov && dag_[i].name == name) return int(i);
        auto found = channels_.find(name);
        if (found == channels_.end()) return -1;
        Node n{NodeAov};
        n.name = name;
        n.buffer = std::make_shared<VariablePixelBuffer>();
        n.buffer->init(found->second == 1 ? VariablePixelBuffer::FLOAT : found->second == 2 ? VariablePixelBuffer::FLOAT2 : VariablePixelBuffer::FLOAT3,
                       alignedWidth_, alignedHeight_);
        dag_.push_back(std::move(n));
        return int(dag_.size() - 1);
    }

    // A picture into its node's buffer: padded with zeros, rows from the bottom, as MoonRay's buffers hold them.
    void fill(Node& n, const Picture& p) const {
        uint8_t* data = n.buffer->getData();
        const size_t pixelBytes = n.buffer->getSizeOfPixel(), row = width_ * pixelBytes, whole = alignedWidth_ * pixelBytes;
        for (U32 y = 0; y < alignedHeight_; ++y) {
            uint8_t* to = data + size_t(y) * whole;
            if (y < height_) std::memcpy(to, p.data.data() + size_t(height_ - 1 - y) * width_ * p.channels, row);
            std::memset(to + (y < height_ ? row : 0), 0, y < height_ ? whole - row : whole);
        }
    }

    // runDisplayFilter for one tile: its inputs gathered (grabAovInput, grabDisplayFilterInput), then filterv a row at
    // a time (as aov_display.h's runTile).
    void runTile(Node& n, std::vector<std::unique_ptr<df::InputBuffer>>& mine, U32 tx, U32 ty) {
        const U32 minX = tx * 8, minY = ty * 8, maxX = std::min(minX + 8, width_), maxY = std::min(minY + 8, height_);
        if (minX >= width_ || minY >= height_) return;
        for (size_t k = 0; k < n.children.size(); ++k) {
            df::InputBuffer* in = mine[k].get();
            const Node& c = dag_[size_t(n.children[k])];
            if (in->getPixelBuffer() == c.buffer.get()) continue;
            const VariablePixelBuffer& src = *c.buffer;
            const unsigned pixelBytes = src.getSizeOfPixel();
            const int window = int(in->getWidth());
            if (c.type == NodeAov) {
                const int pad = (window - 8) / 2;
                const int x0 = int(minX) - pad, x1 = int(minX) + 8 + pad, y0 = int(minY) - pad, y1 = int(minY) + 8 + pad;
                const int W = int(src.getWidth()), H = int(src.getHeight());
                unsigned offset = 0;
                for (int iy = y0; iy < y1; ++iy) {
                    const int ry = iy < 0 ? 0 : iy >= H ? H - 1 : iy;
                    int rx = x0;
                    if (rx < 0) {
                        const uint8_t* row = src.getData() + size_t(ry) * W * pixelBytes;
                        for (int i = 0; i < -rx; ++i) in->setData(offset++, 1, row);
                        rx = 0;
                    }
                    const int length = x1 > W ? W - rx : x1 - rx;
                    in->setData(offset, unsigned(length), src.getData() + (size_t(ry) * W + rx) * pixelBytes);
                    offset += unsigned(length);
                    if (x1 > W) {
                        const uint8_t* last = src.getData() + (size_t(ry) * W + W - 1) * pixelBytes;
                        for (int i = 0; i < x1 - W; ++i) in->setData(offset++, 1, last);
                    }
                }
                in->setStartPixel(unsigned(x0), unsigned(y0));
            } else {
                const int tiles = (window - 8) / 16;
                const int lastX = int((width_ + 7) / 8) - 1, lastY = int((height_ + 7) / 8) - 1;
                const int width = int(src.getWidth());
                unsigned offsetY = 0;
                for (int t2 = int(ty) - tiles; t2 <= int(ty) + tiles; ++t2) {
                    const int cy = std::min(std::max(t2, 0), lastY);
                    unsigned offsetX = 0;
                    for (int t1 = int(tx) - tiles; t1 <= int(tx) + tiles; ++t1) {
                        const int cx = std::min(std::max(t1, 0), lastX);
                        const U32 px = U32(cx) * 8, tMaxX = std::min(px + 8, width_), tMinY = U32(cy) * 8, tMaxY = std::min(tMinY + 8, height_);
                        const unsigned length = tMaxX - px;
                        for (U32 py = tMinY; py < tMinY + 8; ++py) {
                            const U32 pyc = py < tMaxY ? py : tMaxY - 1;
                            const uint8_t* data = src.getData() + (size_t(pyc) * width + px) * pixelBytes;
                            unsigned offset = (offsetY + py - tMinY) * unsigned(window) + offsetX;
                            in->setData(offset, length, data);
                            if (length < 8) {
                                offset += length;
                                for (unsigned i = 0; i < 8 - length; ++i) in->setData(offset++, 1, data + length * pixelBytes);
                            }
                        }
                        offsetX += 8;
                    }
                    offsetY += 8;
                }
                in->setStartPixel(unsigned(int(minX) - 8 * tiles), unsigned(int(minY) - 8 * tiles));
            }
        }
        std::vector<const df::InputBuffer*> inputs;
        for (const auto& in : mine) inputs.push_back(in.get());
        auto& out = n.buffer->getFloat3Buffer();
        const U32 columns = maxX - minX;
        for (U32 row = 0; row < maxY - minY; ++row) {
            df::DisplayFilterStatev state;
            for (U32 i = 0; i < VLEN; ++i) {
                state.mOutputPixelX[i] = i < columns ? minX + i : maxX - 1;
                state.mOutputPixelY[i] = minY + row;
                state.mImageWidth[i] = width_;
                state.mImageHeight[i] = height_;
            }
            scene_rdl2::math::Colorv result;
            std::memset(&result, 0, sizeof(result));
            n.filter->filterv(reinterpret_cast<const rdl::DisplayFilterInputBufferv* const*>(inputs.data()),
                              reinterpret_cast<const rdl::DisplayFilterStatev*>(&state), reinterpret_cast<rdl::Colorv*>(&result));
            for (U32 i = 0; i < columns; ++i)
                out.setPixel(minX + i, minY + row, scene_rdl2::math::Vec3f(result.r[i], result.g[i], result.b[i]));
        }
    }

    rdl::SceneContext& context_;
    std::map<std::string, U32> channels_;
    U32 width_, height_, alignedWidth_, alignedHeight_;
    unsigned threads_;
    std::vector<Node> dag_;
    std::vector<int> order_;
};

std::string programFolder() {
    char path[MAX_PATH * 4];
    const DWORD n = GetModuleFileNameA(nullptr, path, DWORD(sizeof(path)));
    std::string s(path, n);
    const size_t slash = s.find_last_of("\\/");
    return slash == std::string::npos ? std::string(".") : s.substr(0, slash);
}

// A scene of display filters, and the filters of the last run kept for the next: the same outputs of pictures of the
// same size are made with the same buffers.
class Program {
public:
    void load(const std::string& path) {
        filters_.reset();
        outputs_.clear();
        context_ = std::make_unique<rdl::SceneContext>();
        context_->setProxyModeEnabled(false);
        const char* dsoPath = std::getenv("RDL2_DSO_PATH");
        context_->setDsoPath(dsoPath && *dsoPath ? std::string(dsoPath) : programFolder());
        std::ifstream in(std::filesystem::u8path(path), std::ios::binary);
        std::stringstream text;
        text << in.rdbuf();
        if (!in) throw std::runtime_error("cannot read " + path);
        rdl::AsciiReader(*context_).fromString(text.str(), "display filters");
    }

    // The arguments after the scene: --input <render output> <picture> <layer>, --output <render output> <file>.
    void run(const std::vector<std::string>& args, size_t at) {
        if (!context_) throw std::runtime_error("no scene of display filters");
        std::map<std::string, Picture> pictures;
        std::vector<std::pair<std::string, std::string>> wanted;
        std::string first;
        U32 width = 0, height = 0;
        while (at < args.size()) {
            if (args[at] == "--input" && at + 3 < args.size()) {
                Picture p = readPicture(args[at + 2], args[at + 3]);
                if (!width) {
                    width = p.width;
                    height = p.height;
                    first = args[at + 1];
                } else if (p.width != width || p.height != height) {
                    std::ostringstream s;
                    s << args[at + 2] << " is " << p.width << " by " << p.height << ", not " << width << " by " << height;
                    throw std::runtime_error(s.str());
                }
                pictures[args[at + 1]] = std::move(p);
                at += 4;
            } else if (args[at] == "--output" && at + 2 < args.size()) {
                wanted.push_back({args[at + 1], args[at + 2]});
                at += 3;
            } else throw std::runtime_error("cannot make sense of " + args[at]);
        }
        if (wanted.empty()) throw std::runtime_error("no --output");
        if (!width) {
            const rdl::SceneVariables& sv = context_->getSceneVariables();
            width = U32(sv.get(rdl::SceneVariables::sImageWidth));
            height = U32(sv.get(rdl::SceneVariables::sImageHeight));
        }
        std::vector<const rdl::RenderOutput*> outputs;
        for (const auto& w : wanted) {
            const rdl::SceneObject* o = context_->getSceneObject(w.first);
            const rdl::RenderOutput* ro = o && o->isA<rdl::RenderOutput>() ? o->asA<rdl::RenderOutput>() : nullptr;
            if (!ro || ro->getResult() != rdl::RenderOutput::RESULT_DISPLAY_FILTER || !ro->getDisplayFilter())
                throw std::runtime_error("no display filter's render output named " + w.first);
            outputs.push_back(ro);
        }
        std::map<std::string, U32> channels;
        for (const auto& p : pictures) channels[p.first] = p.second.channels;
        if (!filters_ || outputs != outputs_ || !filters_->fits(channels, width, height)) {
            // Each output, its filter and what that reads brought up to date (update(): a filter reads its settings there).
            for (const rdl::RenderOutput* ro : outputs) const_cast<rdl::RenderOutput*>(ro)->applyUpdates();
            filters_ = std::make_unique<Filters>(*context_, channels, width, height);
            filters_->build(outputs);
            outputs_ = outputs;
        }
        filters_->run(pictures);
        for (size_t i = 0; i < outputs.size(); ++i) {
            writePicture(wanted[i].second, width, height, filters_->picture(outputs[i]->getDisplayFilter()),
                         first.empty() ? nullptr : &pictures[first]);
            std::cout << "@@MODO_FILTERS " << outputs[i]->getName() << " " << wanted[i].second << std::endl;
        }
    }

private:
    std::unique_ptr<rdl::SceneContext> context_;
    std::vector<const rdl::RenderOutput*> outputs_;
    std::unique_ptr<Filters> filters_;
};

// The program's arguments in UTF-8, whatever the code page.
std::vector<std::string> arguments() {
    std::vector<std::string> args;
    int n = 0;
    LPWSTR* wide = CommandLineToArgvW(GetCommandLineW(), &n);
    for (int i = 1; wide && i < n; ++i) {
        std::string s(size_t(std::max(0, WideCharToMultiByte(CP_UTF8, 0, wide[i], -1, nullptr, 0, nullptr, nullptr))), '\0');
        if (!s.empty()) {
            WideCharToMultiByte(CP_UTF8, 0, wide[i], -1, &s[0], int(s.size()), nullptr, nullptr);
            s.pop_back();
        }
        args.push_back(std::move(s));
    }
    if (wide) LocalFree(wide);
    return args;
}

// Ends the program where it stands, its files written and closed. Nothing is waited for as Windows takes the libraries
// down, which can last for ever where it stopped one of their threads first (the documentation of OIIO::shutdown; about
// one run in three of modo_display_stream.exe, until it called it), and a render saved to a file waits for this end.
[[noreturn]] void end(int code) {
    std::cout.flush();
    std::cerr.flush();
    std::fflush(nullptr);
    TerminateProcess(GetCurrentProcess(), UINT(code));
    std::abort();  // never reached
}

int serve() {
    // Beside a preview being worked in: Modo and the renderer come first.
    SetPriorityClass(GetCurrentProcess(), BELOW_NORMAL_PRIORITY_CLASS);
    Program program;
    std::string line;
    while (std::getline(std::cin, line)) {
        if (!line.empty() && line.back() == '\r') line.pop_back();
        std::vector<std::string> fields;
        std::stringstream words(line);
        for (std::string field; std::getline(words, field, '\t');) fields.push_back(field);
        if (fields.empty()) continue;
        if (fields[0] == "quit") break;
        const std::string n = fields[0] == "run" && fields.size() > 1 ? fields[1] : "0";
        try {
            if (fields[0] == "scene" && fields.size() == 2) program.load(fields[1]);
            else if (fields[0] == "run" && fields.size() > 2) program.run(fields, 2);
            else throw std::runtime_error("an unknown command");
            std::cout << "@@MODO_FILTERS DONE " << n << std::endl;
        } catch (const std::exception& e) {
            std::string why = e.what();
            std::replace(why.begin(), why.end(), '\n', ' ');
            std::cout << "@@MODO_FILTERS FAILED " << n << " " << why << std::endl;
        }
    }
    return 0;
}

}  // namespace

int main() {
    const std::vector<std::string> args = arguments();
    if (args.size() == 1 && args[0] == "--serve") end(serve());
    if (args.size() < 4) {
        std::cerr << "usage: modo_display_filters <filters.rdla> [--input <render output> <picture> <layer>]... "
                     "--output <render output> <file> [--output ...]" << std::endl
                  << "       modo_display_filters --serve" << std::endl;
        return 2;
    }
    try {
        Program program;
        program.load(args[0]);
        program.run(args, 1);
    } catch (const std::exception& e) {
        std::cerr << "modo_display_filters: " << e.what() << std::endl;
        end(1);
    }
    end(0);
}
