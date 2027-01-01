#pragma once
// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 Raphael Tobar. MoonLightIPR is not affiliated with DreamWorks Animation; see moonlightipr/NOTICE.md.
// Applies packed scene files (written by moonray_modo/moonlightipr_scene.py) to a Renderer.
#include "moonlightipr/moonlightipr.h"

#include <cstdint>
#include <memory>
#include <string>
#include <unordered_map>
#include <vector>

namespace lenstrace { struct Table; }   // vintage/lens_table.h
namespace rhea { struct LensFrame; }     // rhea/lens_view.h

namespace moonlightipr {

struct SceneHead;

struct SceneSettings {
    uint32_t width = 0;
    uint32_t height = 0;
    uint32_t targetSamples = 0;
    bool denoise = false;
    bool drag = false;      // a step of a followed drag (SCENE_DRAG): sent ready to draw where the display table is loaded
    bool flatOut = false;   // every sample everywhere, as fast as the graphics card can: not paced, no rest once clean
    uint32_t colours = 1;   // the samples in which a pixel has all its colours: three through a lens that parts them
    // Realtime through a dwVintageCamera with haze, dust or a filter (SCENE_GLOW): its rays go as through a clean glass, and what
    // the lens spreads is laid over each picture as it is read (rhea/lens_glow.h), from where the lens lies over it. None: ray by ray.
    std::shared_ptr<const rhea::LensFrame> glow;
};

// An image of the packer's made ready for the card and kept beside its file, as the first scene that shows it would have it made: for a
// process of its own (moonlightipr_session --prepare). False where it is one that is taken as it is, or cannot be read or kept.
bool prepareImage(const std::string& file, bool srgb);

class SceneLoader {
public:
    explicit SceneLoader(Renderer& renderer);
    ~SceneLoader();

    // Meshes are keyed by content, so a file may omit the data of one already loaded and
    // an unchanged mesh keeps its acceleration structure. Images are named by path and
    // read once. Throws std::runtime_error.
    SceneSettings apply(const std::string& path);
    // A step of a drag, laid over the scene applied last: where its camera, its objects and its lights now stand, and nothing else of it. Read
    // from its bytes as they came (moonlightipr_steps.py). Throws std::runtime_error where it cannot be laid over that scene.
    SceneSettings step(const char* data, size_t size);

private:
    struct Whole;
    std::unique_ptr<Whole> whole;
    void begin(const SceneHead& head);
    void fitLens(SceneHead& head);
    void finish(SceneHead& head);
    struct Bent;
    struct CachedMesh {
        uint32_t index;
        uint64_t lastUsed;
        std::shared_ptr<Bent> bent = nullptr;  // (of a mesh that something in Modo bends, or of strands that grow on one: MESH_BENT)
    };
    struct Rooted;
    void growOn(Rooted& rooted, bool passing);
    void pose(Bent& bent, const std::vector<float>& points, const std::vector<float>& normals, bool passing);
    Renderer& renderer;
    // The cut faces of a drag's last step (Renderer::passingMesh), each made again by the next in the memory it has. key: which it is.
    struct Passing {
        uint32_t index;
        uint64_t key;
    };
    std::vector<Passing> passing;
    std::unordered_map<uint64_t, CachedMesh> meshes;
    std::unordered_map<uint64_t, CachedMesh> textures;  // the same bookkeeping, for images
    std::unordered_map<uint64_t, CachedMesh> grids;     // and for the grids of densities fogs have
    // The environment is rebuilt only when its part of the scene changes; its image is kept
    // decoded because an intensity or rotation edit reuses it.
    uint64_t environmentHash = 0;
    // An image for what diffuse light sees, what the camera sees behind the scene, what reflections see and what
    // refractions see; parts showing the same image share it.
    static const int ENVIRONMENT_PARTS = 4;
    uint64_t environmentImageKey[ENVIRONMENT_PARTS] = {};
    uint32_t environmentImageWidth[ENVIRONMENT_PARTS] = {}, environmentImageHeight[ENVIRONMENT_PARTS] = {};
    std::shared_ptr<std::vector<float>> environmentImage[ENVIRONMENT_PARTS];   // RGB, top row first, centre column facing -Z
    uint64_t generation = 0;
    // The dwVintageCamera's lens as it was last set up, for a scene that has it again: while the camera moves nothing of it
    // is worked out or sent to the graphics card.
    std::shared_ptr<const lenstrace::Table> lens;
};

}
