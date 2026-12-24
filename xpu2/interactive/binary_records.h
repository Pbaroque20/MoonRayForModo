// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
#pragma once
#include "../rdl_scene_index.h"
#include <scene_rdl2/scene/rdl2/BinaryReader.h>
#include <algorithm>
#include <cstdint>
#include <stdexcept>
#include <string>
#include <vector>

namespace xpu2::interactive {
// A binary scene's records read by the machine's threads, each by MoonRay's reader as a scene of its own: a record is an
// object with its values, the kit writes each object once (rdlb.py), and MoonRay makes objects on any thread
// (SceneContext::createSceneObject). A heavy car's half gigabyte took a second on one.
inline void readBinaryRecords(rdlindex::rdl::SceneContext& context, const unsigned char* manifest, size_t manifestSize,
                              const unsigned char* payload, size_t payloadSize) {
    // The manifest: its own length in eight bytes, how many records, and the type and the length of each, numbers of seven
    // bits a byte (BinaryReader::readManifest).
    size_t at = 8;
    const auto number = [&] {
        std::uint64_t v = 0;
        for (int shift = 0;; shift += 7) {
            if (at >= manifestSize || shift > 63) throw std::runtime_error("Binary scene's manifest is truncated");
            const unsigned char byte = manifest[at++];
            v |= std::uint64_t(byte & 0x7F) << shift;
            if (byte < 0x80) return v;
        }
    };
    struct Record { size_t offset, size; std::string manifest; };
    std::vector<Record> records;
    size_t offset = 0;
    for (std::uint64_t left = number(); left; --left) {
        const size_t began = at;
        number();
        const std::uint64_t size = number();
        if (size > payloadSize - offset) throw std::runtime_error("Binary scene is truncated");
        std::string own(8, '\0');
        own += '\1';
        own.append(reinterpret_cast<const char*>(manifest) + began, at - began);
        for (int k = 0; k < 8; ++k) own[size_t(k)] = char((std::uint64_t(own.size()) >> (8 * k)) & 0xFF);
        records.push_back({offset, size_t(size), std::move(own)});
        offset += size_t(size);
    }
    // The heaviest first, so that none is left to the end alone.
    std::stable_sort(records.begin(), records.end(), [](const Record& a, const Record& b) { return a.size > b.size; });
    rdlindex::each(records.size(), [&](size_t i) {
        const Record& r = records[i];
        rdlindex::rdl::BinaryReader(context).fromBytes(r.manifest, std::string(reinterpret_cast<const char*>(payload) + r.offset, r.size));
    }, 2);
}
} // namespace xpu2::interactive
