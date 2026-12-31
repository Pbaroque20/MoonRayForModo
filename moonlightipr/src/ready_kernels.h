#pragma once
// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 Raphael Tobar. MoonLightIPR is not affiliated with DreamWorks Animation; see moonlightipr/NOTICE.md.
// Which kernel renders a scene, where the one made for just its features was never compiled on this computer. OptiX takes a minute and more
// for one, once, and the preview stood still for it: a material given to a mesh, or a light taken away, was seen a minute later. A kernel
// that is compiled and has those features and others besides draws the same picture, up to half as fast.
#include <cstdint>
#include <fstream>
#include <iterator>
#include <map>
#include <string>
#include <utility>
#include <vector>

namespace moonlightipr {

// Kernels go by their features, a bit each; a kernel for a vintage lens has the bit past all of them (lens) as well, and draws no other camera.
inline bool draws(unsigned kernel, unsigned wanted, unsigned lens) { return (kernel & wanted) == wanted && (kernel & lens) == (wanted & lens); }

// The kernel for these features: the one in use where it draws them (running: none is less than 0), then the smallest that is compiled; the one
// made for them where it is compiled, or where nothing else is.
inline unsigned kernelToUse(unsigned wanted, long long running, const std::vector<unsigned>& compiled, unsigned lens) {
    for (const unsigned kernel : compiled)
        if (kernel == wanted) return wanted;
    if (running >= 0 && draws(unsigned(running), wanted, lens)) return unsigned(running);
    const auto count = [](unsigned bits) {
        unsigned set = 0;
        for (; bits; bits &= bits - 1) ++set;
        return set;
    };
    unsigned best = wanted;
    bool any = false;
    for (const unsigned kernel : compiled)
        if (draws(kernel, wanted, lens) && (!any || count(kernel) < count(best))) best = kernel, any = true;
    return best;
}

// The kernels OptiX's cache holds, as they were written down when each was compiled: with a mark of its text and of the driver (driver),
// either of which has it compiled anew when it changes. A list of its own beside the cache: one lost costs no more than a kernel compiled again.
class ReadyKernels {
public:
    ReadyKernels(std::string list, std::string driver) : list_(std::move(list)), driver_(std::move(driver)) {}

    // path(features): the file of a kernel's text.
    template <class Path> std::vector<unsigned> compiled(const Path& path) {
        std::vector<unsigned> found;
        std::ifstream in(list_);
        std::string mark;
        for (unsigned features; in >> features >> mark;)
            if (mark == markOf(path(features))) found.push_back(features);
        return found;
    }
    template <class Path> void add(unsigned features, const Path& path) {
        if (list_.empty()) return;
        for (const unsigned held : compiled(path))
            if (held == features) return;
        const std::string mark = markOf(path(features));
        if (!mark.empty()) std::ofstream(list_, std::ios::app) << features << " " << mark << "\n";
    }

private:
    // Empty for a file that is not there, which no list has.
    std::string markOf(const std::string& path) {
        const auto held = marks_.find(path);
        if (held != marks_.end()) return held->second;
        std::ifstream in(path, std::ios::binary);
        const std::string text((std::istreambuf_iterator<char>(in)), std::istreambuf_iterator<char>());
        std::uint64_t mark = 14695981039346656037ull;
        const auto add = [&mark](const std::string& part) { for (const char c : part) mark = (mark ^ static_cast<unsigned char>(c)) * 1099511628211ull; };
        add(text), add(driver_);
        static const char digits[] = "0123456789abcdef";
        std::string made;
        for (int i = 60; i >= 0 && !text.empty(); i -= 4) made += digits[(mark >> i) & 15];
        return marks_[path] = made;
    }
    std::string list_, driver_;
    std::map<std::string, std::string> marks_;
};

}
