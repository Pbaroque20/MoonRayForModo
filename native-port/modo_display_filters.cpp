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
//   modo_display_filters.exe <filters.rdla> [--input <render output> <picture> <layer>]... [--output <render output> <exr>]...
// filters.rdla holds the display filters, the render outputs they read and those that make their pictures (a scene of
// those alone: nothing else is loaded). Each --input gives the picture standing for a render output a filter reads:
// <layer> names the picture's channels ("input2" for input2.R, input2.G, input2.B, or input2 alone), "-" its own
// R, G, B (or its first one to three channels). A PFM is read here (OIIO 3.1.17 scrambles large ones), any other
// file through OIIO. An input with no picture given is the scene's fatal colour, as MoonRay has a missing one. Each
// --output names a display filter's render output, and the EXR its picture is written to (R, G, B).
// The DSOs are looked for in RDL2_DSO_PATH, else beside this program (the runtime). Prints "@@MODO_FILTERS <output>
// <file>" for each picture written; exits 1 with a line on stderr where it cannot.
#include <scene_rdl2/scene/rdl2/rdl2.h>
#include <scene_rdl2/scene/rdl2/RenderOutput.h>
#include <scene_rdl2/scene/rdl2/DisplayFilter.h>
#include <scene_rdl2/scene/rdl2/SceneVariables.h>
#include <scene_rdl2/common/math/ispc/Typesv.h>
#include <moonray/rendering/displayfilter/DisplayFilter.h>
#include <moonray/rendering/displayfilter/InputBuffer.h>
#include <OpenImageIO/imageio.h>
#include <windows.h>
#include <algorithm>
#include <cctype>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <functional>
#include <sstream>
#include <iostream>
#include <map>
#include <memory>
#include <string>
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

// A PFM (the kit's in-memory pictures written out): "PF" colour or "Pf" grey, its size, its scale (negative: little
// endian), then rows of floats from the bottom.
Picture readPfm(const std::string& path) {
    std::ifstream in(path, std::ios::binary);
    std::string magic;
    double scale = 0;
    Picture p;
    if (!(in >> magic >> p.width >> p.height >> scale) || (magic != "PF" && magic != "Pf") || !p.width || !p.height)
        throw std::runtime_error("not a PFM: " + path);
    in.get();
    if (scale > 0) throw std::runtime_error("a big-endian PFM: " + path);
    p.channels = magic == "PF" ? 3 : 1;
    std::vector<float> rows(size_t(p.width) * p.height * p.channels);
    if (!in.read(reinterpret_cast<char*>(rows.data()), std::streamsize(rows.size() * sizeof(float))))
        throw std::runtime_error("a PFM cut short: " + path);
    p.data.resize(rows.size());
    const size_t row = size_t(p.width) * p.channels;
    for (U32 y = 0; y < p.height; ++y)
        std::memcpy(p.data.data() + size_t(y) * row, rows.data() + size_t(p.height - 1 - y) * row, row * sizeof(float));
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

// The picture's channels named by layer ("-": R, G, B, or its first one to three), in R G B order.
Picture readPicture(const std::string& path, const std::string& layer) {
    const std::string lower = [&] { std::string s = path; for (char& c : s) c = char(std::tolower((unsigned char)c)); return s; }();
    if (lower.size() > 4 && lower.compare(lower.size() - 4, 4, ".pfm") == 0) {
        if (layer != "-") throw std::runtime_error("a PFM has no layers: " + path);
        return readPfm(path);
    }
    auto in = OIIO::ImageInput::open(path);
    if (!in) throw std::runtime_error("cannot open " + path + ": " + OIIO::geterror());
    const OIIO::ImageSpec& spec = in->spec();
    std::vector<int> chosen;
    for (int c = 0; c < spec.nchannels; ++c) {
        const std::string& name = spec.channelnames[size_t(c)];
        if (layer == "-" ? (name == "R" || name == "G" || name == "B") : (name == layer || name.rfind(layer + ".", 0) == 0))
            chosen.push_back(c);
    }
    if (chosen.empty() && layer == "-")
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
    return p;
}

// Written with the windows of the picture it was made from (where), so that it lies over it pixel for pixel.
void writePicture(const std::string& path, U32 width, U32 height, const std::vector<float>& rgb, const Picture* where) {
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
    Filters(rdl::SceneContext& context, const std::map<std::string, Picture>& pictures, U32 width, U32 height)
        : context_(context), pictures_(pictures), width_(width), height_(height),
          alignedWidth_((width + 7) & ~7u), alignedHeight_((height + 7) & ~7u) {}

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
        // The input buffers (createInputBuffers): a window rounded to whole tiles about the tile, or the whole buffer.
        for (Node& n : dag_) {
            if (n.type != NodeFilter) continue;
            for (size_t k = 0; k < n.children.size(); ++k) {
                n.inputs.emplace_back();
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
                n.inputs.back() = std::move(in);
            }
        }
    }

    // Every filter, each after those it reads (one with a missing input: the fatal colour throughout).
    void run() {
        const scene_rdl2::math::Color fatal = context_.getSceneVariables().get(rdl::SceneVariables::sFatalColor);
        for (int i : order_) {
            Node& n = dag_[size_t(i)];
            auto& buf = n.buffer->getFloat3Buffer();
            if (n.bad) {
                buf.clear(scene_rdl2::math::Vec3f(fatal.r, fatal.g, fatal.b));
                continue;
            }
            buf.clear(scene_rdl2::math::Vec3f(0.0f));
            for (U32 ty = 0; ty < alignedHeight_ / 8; ++ty)
                for (U32 tx = 0; tx < alignedWidth_ / 8; ++tx) runTile(n, tx, ty);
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
        std::shared_ptr<VariablePixelBuffer> buffer;
        std::vector<int> children;
        std::vector<int> windows;
        std::vector<std::unique_ptr<df::InputBuffer>> inputs;
        bool bad = false;
    };

    // A render output's node: its picture, in a buffer of the film's aligned size, padded with zeros, rows from the
    // bottom (as MoonRay's buffers hold them). -1 where the job gives no picture for it.
    int pictureNode(const std::string& name) {
        auto found = pictures_.find(name);
        if (found == pictures_.end()) return -1;
        const Picture& p = found->second;
        if (p.width != width_ || p.height != height_) return -1;
        Node n{NodeAov};
        n.buffer = std::make_shared<VariablePixelBuffer>();
        n.buffer->init(p.channels == 1 ? VariablePixelBuffer::FLOAT : p.channels == 2 ? VariablePixelBuffer::FLOAT2 : VariablePixelBuffer::FLOAT3,
                       alignedWidth_, alignedHeight_);
        uint8_t* data = n.buffer->getData();
        const size_t pixelBytes = n.buffer->getSizeOfPixel();
        std::fill(data, data + size_t(alignedWidth_) * alignedHeight_ * pixelBytes, uint8_t(0));
        for (U32 y = 0; y < height_; ++y)
            for (U32 x = 0; x < width_; ++x)
                std::memcpy(data + (size_t(y) * alignedWidth_ + x) * pixelBytes,
                            p.data.data() + (size_t(height_ - 1 - y) * width_ + x) * p.channels, pixelBytes);
        dag_.push_back(std::move(n));
        return int(dag_.size() - 1);
    }

    // runDisplayFilter for one tile: its inputs gathered (grabAovInput, grabDisplayFilterInput), then filterv a row at
    // a time (as aov_display.h's runTile).
    void runTile(Node& n, U32 tx, U32 ty) {
        const U32 minX = tx * 8, minY = ty * 8, maxX = std::min(minX + 8, width_), maxY = std::min(minY + 8, height_);
        if (minX >= width_ || minY >= height_) return;
        for (size_t k = 0; k < n.children.size(); ++k) {
            df::InputBuffer* in = n.inputs[k].get();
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
        for (const auto& in : n.inputs) inputs.push_back(in.get());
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
    const std::map<std::string, Picture>& pictures_;
    U32 width_, height_, alignedWidth_, alignedHeight_;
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

}  // namespace

int main(int argc, char** argv) {
    std::vector<std::string> args(argv + 1, argv + argc);
    std::vector<std::pair<std::string, std::pair<std::string, std::string>>> inputs;
    std::vector<std::pair<std::string, std::string>> wanted;
    for (size_t i = 1; i < args.size();) {
        if (args[i] == "--input" && i + 3 < args.size()) {
            inputs.push_back({args[i + 1], {args[i + 2], args[i + 3]}});
            i += 4;
        } else if (args[i] == "--output" && i + 2 < args.size()) {
            wanted.push_back({args[i + 1], args[i + 2]});
            i += 3;
        } else {
            args.clear();
            break;
        }
    }
    if (args.empty() || wanted.empty()) {
        std::cerr << "usage: modo_display_filters <filters.rdla> [--input <render output> <picture> <layer>]... "
                     "--output <render output> <exr> [--output ...]" << std::endl;
        return 2;
    }
    try {
        rdl::SceneContext context;
        context.setProxyModeEnabled(false);
        const char* dsoPath = std::getenv("RDL2_DSO_PATH");
        context.setDsoPath(dsoPath && *dsoPath ? std::string(dsoPath) : programFolder());
        rdl::readSceneFromFile(args[0], context);
        std::map<std::string, Picture> pictures;
        U32 width = 0, height = 0;
        std::string first;
        for (const auto& input : inputs) {
            Picture p = readPicture(input.second.first, input.second.second);
            if (!width) {
                width = p.width;
                height = p.height;
                first = input.first;
            } else if (p.width != width || p.height != height) {
                std::ostringstream s;
                s << input.second.first << " is " << p.width << " by " << p.height << ", not " << width << " by " << height;
                throw std::runtime_error(s.str());
            }
            pictures[input.first] = std::move(p);
        }
        if (!width) {
            const rdl::SceneVariables& sv = context.getSceneVariables();
            width = U32(sv.get(rdl::SceneVariables::sImageWidth));
            height = U32(sv.get(rdl::SceneVariables::sImageHeight));
        }
        std::vector<const rdl::RenderOutput*> outputs;
        std::vector<std::string> files;
        for (const auto& w : wanted) {
            const rdl::SceneObject* o = context.getSceneObject(w.first);
            const rdl::RenderOutput* ro = o && o->isA<rdl::RenderOutput>() ? o->asA<rdl::RenderOutput>() : nullptr;
            if (!ro || ro->getResult() != rdl::RenderOutput::RESULT_DISPLAY_FILTER || !ro->getDisplayFilter())
                throw std::runtime_error("no display filter's render output named " + w.first);
            outputs.push_back(ro);
            files.push_back(w.second);
        }
        // Each output, its filter and what that reads brought up to date (update(): a filter reads its settings there).
        for (const rdl::RenderOutput* ro : outputs) const_cast<rdl::RenderOutput*>(ro)->applyUpdates();
        Filters filters(context, pictures, width, height);
        filters.build(outputs);
        filters.run();
        for (size_t i = 0; i < outputs.size(); ++i) {
            writePicture(files[i], width, height, filters.picture(outputs[i]->getDisplayFilter()),
                         first.empty() ? nullptr : &pictures[first]);
            std::cout << "@@MODO_FILTERS " << outputs[i]->getName() << " " << files[i] << std::endl;
        }
    } catch (const std::exception& e) {
        std::cerr << "modo_display_filters: " << e.what() << std::endl;
        return 1;
    }
    return 0;
}
