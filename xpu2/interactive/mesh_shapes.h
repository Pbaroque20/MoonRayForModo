// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The geometry cache's files by mesh (cpu_scene.h, which includes this in its namespace), for one that takes a new shape
// again and again: a pose, a morph's step and an animation's frame each make another file, tens of megabytes of it.
//
// The newest of each mesh is what the next start on the scene will ask for (the session's note of its files, noteFiles).
// Of the shapes quickly made (MeshData::madeSeconds, under two seconds) this session's last eight of a mesh stay in the
// folder, for an undo to find, and the ones before them go: 71 MB a pose of a dragon would have filled the folder's 20 GB in
// an afternoon, and pushed every other scene's out. What took long to make stays until the folder is full, as ever.
struct MeshShapes {
    static constexpr size_t Most = 8;
    std::mutex lock;
    std::map<std::string, std::filesystem::path> newest;
    std::map<std::string, std::deque<std::filesystem::path>> quick;
    // This mesh's file from now on: made here and quickly (`made`), or read back or long in the making. Which one goes for it (empty: none).
    std::filesystem::path now(const std::string& mesh, const std::filesystem::path& file, bool made) {
        std::lock_guard<std::mutex> g(lock);
        newest[mesh] = file;
        auto& own = quick[mesh];
        const auto at = std::find(own.begin(), own.end(), file);
        if (at != own.end()) own.erase(at);  // a shape returned to: the last one again
        else if (!made) return {};
        own.push_back(file);
        if (own.size() <= Most) return {};
        const std::filesystem::path old = own.front();
        own.pop_front();
        return old;
    }
    bool isNewest(const std::string& mesh, const std::filesystem::path& file) {
        std::lock_guard<std::mutex> g(lock);
        const auto at = newest.find(mesh);
        return at != newest.end() && at->second == file;
    }
    std::set<std::filesystem::path> files() {
        std::lock_guard<std::mutex> g(lock);
        std::set<std::filesystem::path> all;
        for (const auto& [mesh, file] : newest) all.insert(file);
        return all;
    }
};
