#pragma once
// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 Raphael Tobar. MoonLightIPR is not affiliated with DreamWorks Animation; see moonlightipr/NOTICE.md.
// MoonLightIPR: an approximate GPU preview path tracer for interactive rendering.
// It reads the scene MoonRay renders, flattened to triangle buffers, and shades it with one
// fixed uber-shader. Final frames always come from MoonRay.
#include "surface_recipe.h"

#include <cstddef>
#include <cstdint>
#include <functional>
#include <memory>
#include <string>
#include <vector>

namespace strand_roots { struct Roots; }    // xpu2/interactive/strand_roots.h

namespace moonlightipr {

// Parameters follow MoonRay's UsdPreviewSurface metallic workflow. These are the values each
// channel starts from; the material's layers then modify them.
struct Material {
    float baseColor[3] = {0.8f, 0.8f, 0.8f};
    float metallic = 0.0f;
    float roughness = 0.5f;
    float ior = 1.5f;
    float emission[3] = {0.0f, 0.0f, 0.0f};
    // Roughness used when dimming diffuse under the specular lobe: the surface roughness when
    // negative (UsdPreviewSurface), or a fixed value (DwaBaseMaterial's transmission roughness).
    float underRoughness = -1.0f;
    // The share of the light entering the surface that is refracted through it, its tint, the
    // roughness and index it is refracted with, and whether it is a thin sheet with no inside.
    float transmission = 0.0f;
    float transmissionColor[3] = {1.0f, 1.0f, 1.0f};
    float transmissionRoughness = 0.0f;
    float transmissionIor = 1.5f;
    bool thin = false;
    float clearcoat = 0.0f;
    float clearcoatRoughness = 0.01f;
    bool clearcoatDims = false;     // the coat takes its reflection out of the layers beneath
    bool clearcoatStraight = false; // and with that, those layers are seen straight through it, not bent (clearcoat_bending off)
    float dissolve = 0.0f;          // 1 - presence: how much of the surface is absent
    float bumpStrength = 0.0f;      // height of a bump layer's full range, in scene units
    bool randomWalk = false;        // light beneath the surface is followed through the solid, MoonRay's random walk model
    // MoonRay's toon material: the diffuse light banded by a ramp, the highlight by another. toon holds the diffuse
    // ramp's 256 colours from 0 to 1, the highlight ramp's 256 values, then the diffuse ramp's input scale, the
    // highlight's input scale, intensity and Fresnel blend, its tint, and its normalization.
    bool toonDiffuse = false, toonSpecular = false;
    std::vector<float> toon;
    unsigned toonMore = 0;      // highlights after the first (a hair toon's second and third), each TOON_EXTRA more numbers
    bool noCaustics = false;        // DwaBaseMaterial with casts_caustics off: plain diffuse once a path has left a diffuse lobe
    bool roughnessClamped = false;  // MoonRay renders it through a Dwa material, whose lobes its roughness clamp roughens
    bool conductor = false;         // a metal reflects as DwaBaseMaterial's does (its colour and a white edge), not by Schlick's curve
    int roughnessCurve = 0;         // the roughness the layers give is Modo's: 1 Blinn, 2 Ashikhmin, 3 GTR; 0 as it is
    bool beckmann = false;          // Beckmann specular lobe (DwaBaseMaterial as the plugin sets it up) rather than GGX
    float baseColorAmount = 1.0f;   // multiplies the colour after its layers
    float emissionAmount = 1.0f;
    // Stretches the Beckmann lobe, as DwaBaseMaterial's anisotropy: -1 to 1, along a tangent
    // given as (cos, sin) of its angle from texture u in the coordinates of tangentSlot.
    float anisotropy = 0.0f;
    float tangent[2] = {1.0f, 0.0f};
    uint32_t tangentSlot = 64;      // UV_SLOT_COUNT for none
    // The share of the diffuse light that scatters beneath the surface, and how far it goes:
    // a distance, scaled per channel by a colour.
    float subsurface = 0.0f;
    float subsurfaceColor[3] = {1.0f, 1.0f, 1.0f};
    float subsurfaceRadius = 0.0f;
    // A solid whose inside absorbs light: at this depth what is left is the transmission
    // colour, and the surface itself no longer tints. 0 for none.
    float absorptionDistance = 0.0f;
    float abbe = 0.0f;              // Abbe number of a dispersive solid; 0 for none
    uint32_t layerStart = 0;        // this material's run in the layer list given to setMaterials
    uint32_t layerCount = 0;
    // How much of the dielectric's reflection there is, as DwaBaseMaterial's specular: 1 is all of it.
    // The coat and a metal are not weighted.
    float specularWeight = 1.0f;
    // Diffuse light that passes through to the far side, as DwaBaseMaterial's diffuse transmission lets an ear glow,
    // and what that leaves of the diffuse light on the lit side.
    float diffuseTransmission[3] = {0, 0, 0};
    float diffuseKept[3] = {1, 1, 1};
    // MoonRay's fuzz, the sheen of velvet (DwaVelvetMaterial, and DwaBaseMaterial's fuzz): a lobe over all the others,
    // brightest at grazing angles. How much of it, its colour, its roughness as the lobe takes it (0.05 to 1), and
    // whether its fibres absorb the light they do not reflect (or pass it on in proportion to their colour).
    float fuzz = 0.0f;
    float fuzzColor[3] = {1, 1, 1};
    float fuzzRoughness = 0.3f;
    bool fuzzAbsorbs = false;
    float clearcoatBump = 1.0f;     // how much of the bump and normal maps the coat takes: Modo's Clearcoat Bump Strength
    // On curves, a hair fibre as MoonRay's HairMaterial, in place of all the above but baseColor (the hair's colour),
    // its layers, emission and ior. The four lobes are light reflected off the fibre, passed through it, reflected
    // once inside it, and the rest: each has a roughness along the fibre and an offset in degrees from the tilt of
    // its scales, and the first three a tint. hairLobes has a bit for each that is shown, from 1.
    bool hair = false;
    float hairRoughness[4] = {0.5f, 0.25f, 1.0f, 1.0f};
    float hairOffset[4] = {-3.0f, -1.5f, -4.5f, 0.0f};
    float hairTint[9] = {1, 1, 1, 1, 1, 1, 1, 1, 1};
    float hairAzimuthalRoughness = 1.0f;    // how far light passing through spreads around the fibre
    float hairSaturation = 1.0f;
    uint32_t hairLobes = 15;
    uint32_t hairFresnel = 1;               // 0 by the angle along the fibre alone; 1 as a cylinder; 2 layered cuticles
    float hairCuticle = 0.1f;               // for 2: how thick the cuticle is, 0 to 1
    // An elliptical fibre's glints: two streaks beside its reflection from inside. The fibre's cross-section turns
    // between hairTwists[0] and [1] times from root to tip, a number of its own for each strand.
    bool hairGlint = false;
    float hairGlintRoughness = 0.5f, hairGlintEccentricity = 0.85f, hairGlintSaturation = 0.5f;
    float hairTwists[2] = {1.5f, 2.5f};
    // An even fog filling a closed mesh, as MoonRay's BaseVolume with constant values, in place of a surface: the
    // mesh itself is not seen. How much light the fog stops in a unit of distance, how much of that is scattered
    // on, what it gives off, and which way it scatters (-1 back, 0 evenly, 1 on). Light scatters in it once. A
    // camera inside the fog does not see it.
    bool volume = false;
    float volumeExtinction[3] = {1, 1, 1};
    float volumeAlbedo[3] = {1, 1, 1};
    float volumeEmission[3] = {0, 0, 0};
    float volumeAnisotropy = 0.0f;
    // A fog that is not the same all through, as a VDB volume: a grid from addGrid whose values multiply what the fog
    // stops, and the rows that take a point of the scene into the unit cube the grid fills. -1 for an even fog.
    int32_t volumeGrid = -1;
    float volumeRows[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
    // A grid of how much light such a fog gives off at each place, which volumeEmission multiplies, and the rows
    // into its own unit cube: the grid of a fire need not cover what the grid of its smoke does. -1 for none.
    int32_t volumeGlowGrid = -1;
    float volumeGlowRows[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
    // How such a fog is lit (FOG_NO_SHADOW, FOG_NO_ENVIRONMENT in device/shared.h): a Modo Sprite's casts no shadow,
    // not even on itself, and the environment does not light it.
    uint32_t volumeSwitches = 0;
    // Rain (Rainbows in rain): its drops by rate (Marshall and Palmer; 0: by radius and spread), and the table of their
    // optics (rainbow/rainbow_phase.h), which the fog then scatters by, per colour.
    bool volumeRain = false;
    float volumeRainRate = 0.0f, volumeDropRadius = 0.5f, volumeDropSpread = 0.3f;
    std::string volumeRainbowTable;
    unsigned volumeRainBands = 0;  // rainbow::Mixer::bands: 0 both bows, 1 the lower only, 2 the higher only
    // Its curtain as an overlay (form 'l', rainbow/rain_overlay.h): 1 Infinite Depth, 2 Hide Drops (either: no medium,
    // the bow added along each ray crossing it); its fade, world to its own frame, half sizes, and its sun.
    unsigned volumeRainOverlay = 0;
    float volumeRainFeather = 0.0f;
    float volumeRainToLocal[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
    float volumeRainHalf[3] = {1, 1, 1};
    float volumeRainSunDirection[3] = {0, 1, 0};
    float volumeRainSun[3] = {0, 0, 0};
    // An iridescent cloud (form 'm', rainbow/cloud_depth.h): its droplets' radius at its edges (millimetres; 0: every
    // droplet volumeDropRadius), growing to volumeDropRadius volumeRainCoreDepth into it, by its depth grid (from addGrid,
    // each cell its depth in) read through volumeRainDepthRows (the scene to that grid's unit cube). -1: no depth grid.
    float volumeRainEdgeRadius = 0.0f;
    int32_t volumeRainDepthGrid = -1;
    float volumeRainDepthRows[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
    float volumeRainCoreDepth = 1.0f;
    // Oriented ice crystals (form 'n', dwIceCloud's Crystal Orientation; rainbow/halo_maps.cpp): the shares of the
    // crystals settled level as plates and as columns, how far they tilt (degrees), and their maps. Shares 0: none.
    float volumeHaloPlates = 0.0f, volumeHaloColumns = 0.0f, volumeHaloWobble = 2.0f;
    std::string volumeHaloMaps;
    // MoonRay's iridescence (DwaBaseMaterial's): the specular reflection, or with iridescenceCoat the clear coat's,
    // multiplied by a colour that depends on the angle. Its index, |1 - cos|^exponent * thickness wrapped into 0 to 1,
    // picks the colour from iridescenceColors (IRIDESCENCE_STEPS colours from index 0 to 1, three numbers each), which
    // is then blended from white by strength times a blend from its strength at 90 degrees to that at 0.
    bool iridescent = false;
    bool iridescenceCoat = false;
    float iridescenceStrength = 0.0f, iridescenceExponent = 1.0f, iridescenceThickness = 1.0f;
    float iridescenceAt0 = 1.0f, iridescenceAt90 = 1.0f;
    std::vector<float> iridescenceColors;
    // The kit's shadow catcher, as MoonRay's (tools/port_shadow_catcher.py): its strength, 0 to 1, or -1 for none. Seen
    // past the camera it is its emission alone, unlit; seen by the camera, (1 - strength) of its emission and the rest as
    // much as its light samples are not shadowed. A matte shows no colour and holds the shadows in its alpha.
    float shadowCatcher = -1.0f;
    bool shadowMatte = false;
    // MoonRay's DwaTwoSidedMaterial: the material (an index among the scene's) the back of a face takes, or -1.
    int backMaterial = -1;
    // A metal's edge colour (MoonRay's metallic_edge_color, form 'i'): the edge its Gulbrandsen conductor Fresnel turns
    // to at grazing angles. White is MoonRay's default.
    float edgeColor[3] = {1, 1, 1};
    // Overlapping dielectrics (the kit's Dielectric Priority, MoonRay's material priority): 0 none; where two
    // overlap the lower number is what is there.
    int priority = 0;
    // Its normal channel is a direction in render space as it is (MoonRay's RgbToNormalMap fed a colour, form 'i').
    bool worldNormal = false;
    // The clear coat reflects about its own normal map (form 'i'; MoonRay's independent_clearcoat_normal).
    bool coatNormal = false;
    // Modo's Double Sided off (MATERIAL_SINGLE_SIDED): a face's back is not seen by the camera, its shadow cast as before.
    bool singleSided = false;
    // On faces that are not rendered (MATERIAL_ABSENT; polygons hidden in Modo): every ray passes them by.
    bool absent = false;
    // MoonRay's glitter (DwaBaseMaterial's show_glitter, its metallic flakes), with MoonRay's attributes: the amount
    // (glitter), the space (4 object, 5 reference: the mesh's own points as its rest), the seed, the flakes' orientation
    // randomness, density, jitter and level-of-detail quality, whether a reference space's stretch is compensated, whether
    // bounces see the flakes' average (always, here) and whether the camera's flakes add to what is beneath (layering
    // mode 1), and styles A and B's frequency, size, roughness and colour (in the working space), and the colour variation.
    bool glitter = false;
    float glitterMask = 1.0f;
    uint32_t glitterSpace = 5;
    int32_t glitterSeed = 0;
    bool glitterCompensate = true, glitterApproximate = true, glitterAdditive = false;
    float glitterRandomness = 0.5f, glitterDensity = 1.0f, glitterJitter = 1.0f, glitterLodQuality = 0.5f;
    float glitterFrequency[2] = {1.0f, 0.0f}, glitterSize[2] = {1.0f, 1.0f}, glitterRoughness[2] = {0.14f, 0.14f};
    float glitterColor[6] = {1, 1, 1, 1, 1, 1};
    float glitterVariation[3] = {0, 0, 0};
};

// A block of numbers on the GPU, x fastest, read between its cells.
struct GridDesc {
    const float* values = nullptr;
    uint32_t counts[3] = {0, 0, 0};
    float peak = 0.0f;      // the largest of the values
    uint32_t channels = 1;  // 1 for a grid of numbers, 4 for a grid of colours
};

// An image on the GPU. Pixels are RGBA, top row first: bytes, or floats when floatData is set.
struct TextureDesc {
    enum Wrap : uint32_t { Repeat = 0, Clamp = 1, Mirror = 2, Border = 3 };
    const void* pixels = nullptr;
    uint32_t width = 0;
    uint32_t height = 0;
    bool floatData = false;
    bool srgb = false;              // decode bytes from sRGB when sampling
    Wrap wrapU = Repeat;
    Wrap wrapV = Repeat;
    // The most texels across a side the card is given: a larger picture is halved, each texel the mean of four, until
    // it is no larger. 0 for no limit. A picture of high dynamic range is kept on the card as halves whatever its size.
    uint32_t maxSize = 0;
    // Kept whole in the computer's memory, which the card reads across the bus (out of core), rather than on the card:
    // for a picture that does not fit there. Slower to read; nothing is lost of it.
    bool hostResident = false;
    // Ready for the card already (prepareTexture, or a file of one read back): used in place of pixels, which may then
    // be null. Not with hostResident.
    const struct PreparedTexture* prepared = nullptr;
};

// A picture as the card is given it: each smaller copy of it (mip levels, the whole picture first, each half the one
// before) and in what form, compressed or not. The card reads each point of a surface from the copy nearest the size
// it is seen at, so that a picture far away is read quickly and does not sparkle.
struct PreparedTexture {
    enum Format : uint32_t { Bytes = 0, Halves = 1, BC7 = 2, BC6H = 3 };
    uint32_t width = 0, height = 0;     // of the whole picture
    Format format = Bytes;              // Bytes: four a texel; Halves: four half floats; BC7 and BC6H: 16 bytes a block of 4 x 4
    bool srgb = false;                  // bytes (or BC7) encoded sRGB, decoded as they are read
    std::vector<std::vector<unsigned char>> levels;
    // How bright the picture is, on a grid of at most 64 by 64, top row first: what a light that wears it is sampled by.
    uint32_t gridWidth = 0, gridHeight = 0;
    std::vector<float> brightness;
    size_t bytes() const { size_t total = 0; for (const auto& level : levels) total += level.size(); return total; }
};

// desc's picture made ready for the card (its pixels, halved first to maxSize where that is set): with mips its smaller
// copies, down to a texel; with compress, compressed where it can be, BC7 for bytes (sRGB kept as it is) and BC6H for
// floats that are none of them negative or past a half's range and whose alpha is 1, each level whose sides are
// multiples of four (the chain stops at the first that is not). The work is spread over every core of the processor.
PreparedTexture prepareTexture(const TextureDesc& desc, bool mips, bool compress);
// A prepared texture to a file and back ("MLT1"); false where it cannot be written, or read as one.
bool writePreparedTexture(const std::string& path, const PreparedTexture& texture);
bool readPreparedTexture(const std::string& path, PreparedTexture& texture);
// Whether the one in a file is decoded from sRGB (srgb), by its first bytes; false where there is none.
bool preparedSrgb(const std::string& path, bool& srgb);
// The bytes a picture of this size takes on the card once prepared, without preparing it.
size_t preparedBytes(uint32_t width, uint32_t height, bool floatData, bool mips, bool compress);

// One row of a material's layer stack, blended over the rows before it. The channel, blend and
// flag numbers are those of the plugin's Shader Tree translation (see src/device/shared.h).
struct Layer {
    uint32_t channel = 0;
    uint32_t blend = 0;
    uint32_t flags = 0;
    int32_t texture = -1;           // from addTexture, or -1 for the constant
    uint32_t uvSlot = 0;            // which scene-wide set of texture coordinates the image uses
    float value[3] = {0, 0, 0};
    float opacity = 1.0f;
    float gain = 1.0f;              // applied to the value as value * gain + offset
    float offset = 0.0f;
    float scale[2] = {1.0f, 1.0f};  // multiplies the texture coordinates
    float gamma = 1.0f;             // MoonRay's ColorCorrectGammaMap, before gain and offset
    float bias = 0.5f;              // MoonRay's RemapMap bias, after them
    float gainCurve = 0.5f;         // the plugin's gain curve, after bias
    // For the checker and noise flags: the second colour (value is the first), how much of the
    // row each colour covers, and the noise's shape.
    float color2[3] = {1, 1, 1};
    float alpha1 = 1.0f, alpha2 = 1.0f;
    float octaves = 4.0f, lacunarity = 2.0f, persistence = 0.5f;
    // With the procedural flag: Modo's pattern and its Type, its six settings then its bias and gain, and rows that
    // take a point of the world into the texture locator's space.
    uint32_t pattern = 0;
    float settings[24] = {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0.5f, 0.5f};
    float rows[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
    // With the gradient flag, texture is a 257 x 1 image of the gradient from 0 to 1 and uvSlot
    // the channel whose value looks it up. With the UDIM flag, texture is instead where this
    // row's run starts in the tile list given to setMaterials: a count, then that many textures
    // for tiles 1001 onwards, -1 where a tile is missing.
    // 1 + the slot what the camera reads its image at is noted in (Renderer::textureDemand), in the scene's own numbering
    // (an image's index among the scene's, then a UDIM run after them); 0 for none.
    uint32_t demand = 0;
};

// Buffers are copied; they need not outlive the call.
struct MeshDesc {
    const float* positions = nullptr;       // 3 floats per vertex
    const float* normals = nullptr;         // 3 floats per vertex, or null for faceted shading
    size_t vertexCount = 0;
    const uint32_t* indices = nullptr;      // 3 per triangle
    const uint32_t* materialIds = nullptr;  // 1 per triangle, or null to use the instance material
    size_t triangleCount = 0;
    // Sets of texture coordinates, each 2 floats per triangle corner (6 per triangle).
    const float* const* uvSets = nullptr;
    size_t uvSetCount = 0;
    // Where the vertices are when the shutter closes, for a mesh that changes shape; null if it
    // does not. Shading normals stay as given.
    const float* closePositions = nullptr;
    // Rest positions (MoonRay's ref_P), 3 floats per vertex, for glitter in reference space; null where the vertices
    // are their own rest.
    const float* restPositions = nullptr;
};

// Curves, as round segments: tubes whose middle follows a cubic B-spline, or runs straight from point to point,
// and whose radius is that of the control points, blended the same way. Each segment names its first control
// point; the three after it complete a cubic one and the one after it a straight one, so the segments of one
// strand share their points. Straight pieces meet in a rounded joint. Buffers are copied.
struct CurveDesc {
    const float* positions = nullptr;       // 3 floats per control point
    const float* radii = nullptr;           // 1 per control point
    size_t pointCount = 0;
    const uint32_t* segments = nullptr;     // 1 per segment
    size_t segmentCount = 0;
    const float* uvs = nullptr;             // 2 floats per control point, or null; a segment takes its first point's
    // 3 floats per control point, or null: how far along its strand it is from 0 to 1, a number from 0 to 1 that is
    // its strand's own, and nothing. Hair glints turn with them.
    const float* strands = nullptr;
    // Where the control points are when the shutter closes, for curves that change shape; null if they do not.
    const float* closePositions = nullptr;
    bool ribbon = false;                    // lit as a flat ribbon that faces each ray, as MoonRay's default strand is
    bool linear = false;                    // straight segments rather than cubic ones
};

// The scene's coordinate slots (UV_SLOTS in src/device/shared.h), and the most coordinate sets a mesh may carry.
const uint32_t UV_SLOT_COUNT = 64;

struct Instance {
    uint32_t mesh = 0;
    uint32_t material = 0;
    // Row-major 3x4 object-to-world transform.
    float transform[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
    int32_t light = -1;     // the mesh light whose triangles are this instance's surface
    // Which rays find the instance, a bit for each kind: 1 the camera's, 2 light scattered diffusely, 4 reflections,
    // 8 light passing through a surface, 16 shadows. Above those eight bits, the light set that lights it
    // (setLightSets), 0 for every light.
    uint32_t visibility = 255;
    // Its own number, 0 to 1, which a Variation Texture by Particle reads: one for each replica.
    float value = 0.0f;
    // One of an instancer's placements (the kit's MoonRay RdlInstancerGeometry): MoonRay's object space for it is its
    // reference mesh's, not the placement's (MoonRay's glitter in object space).
    bool instanced = false;
    // Where the instance is when the shutter closes, if it moves.
    bool moves = false;
    float closeTransform[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
    // Where it is at the frame, and when the frame falls in the shutter (0 its opening, 1 its closing), where it is known:
    // the moment held without motion blur shows it there, and each half of the shutter is blended from it.
    bool framed = false;
    float frameMoment = 0.5f;
    float frameTransform[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
    // Motion sub-samples: where those do not tell its way (a propeller three quarters of a turn on, what flies along a
    // curve), its transforms at even moments from the opening to the closing, both included, twelve numbers each; else empty.
    std::vector<float> steps;
};

// Latitude-longitude map, +Y up, first row at the zenith, with the centre column facing -Z.
struct Environment {
    const float* pixels = nullptr;  // 3 floats per pixel; null for a constant colour
    // What the camera sees behind the scene, same size as pixels; null to show the lighting.
    const float* background = nullptr;
    uint32_t width = 0;
    uint32_t height = 0;
    float color[3] = {1.0f, 1.0f, 1.0f};    // multiplies the map, or is the constant colour
    // The map's own axes in world space, as rows, for the lighting and for the background.
    float rotation[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};
    float backgroundRotation[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};
    // What reflections and what refractions see, same size as pixels, where it differs from what diffuse light sees
    // (pixels): environments visible to some kinds of rays only. Null, both see pixels.
    const float* reflected = nullptr;
    const float* through = nullptr;
    float reflectedRotation[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};
    float throughRotation[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};
};

// How a light's picture is laid across it, as MoonRay lays it (ImageDistribution's texture transform): the light's own
// (u, v) taken into the picture's by the first two columns of MoonRay's row-vector matrix (u' = u m[0] + v m[2] + m[4],
// v' = u m[1] + v m[3] + m[5]), the border colour shown past the repeats, and flags: 1 transformed, 2 and 4 mirrored in
// u and in v (the device's PICTURE_*). Untransformed, the picture is read once across the light, as before.
struct PictureTransform {
    float m[6] = {1, 0, 0, 1, 0, 0};
    float repsU = 1.0f, repsV = 1.0f;
    float border[3] = {1, 1, 1};
    uint32_t flags = 0;
};

// A uniform disc at infinity, as MoonRay's DistantLight.
struct DistantLight {
    float direction[3] = {0, 1, 0};     // from the scene towards the light
    float radiance[3] = {1, 1, 1};      // radiance of the disc, after any normalization
    float angularExtentDegrees = 0.5f;  // full angle of the disc
    bool visibleInCamera = false;       // whether the camera sees the disc, as a sun in the sky
    // The kinds of rays it is hidden from: 1 diffuse, 2 reflections, 4 refractions (MoonRay's visible_* lobes off).
    uint32_t hiddenFrom = 0;
    // What the camera then sees: a disc of this radiance and this full angle, which may differ from what lights the
    // scene, as the disc of a physical sky does.
    float seenRadiance[3] = {1, 1, 1};
    float seenExtentDegrees = 0.5f;
    // A picture across the disc, from addTexture, laid out along the light's own x and y axes as MoonRay lays it.
    int32_t texture = -1;
    PictureTransform picture;           // how that picture is repeated, turned and moved across the disc
    float axisX[3] = {1, 0, 0};
    float axisY[3] = {0, 1, 0};
    // A MoonRay light's extras (scene form 'i'): its shadow ray starts no nearer the lit point than shadowNear and goes no
    // farther than shadowFar (min/max_shadow_distance; 0 for no limit); a ray termination light lights nothing but where
    // a transmission path has run out of bounces, and nothing blocks it there (ray_termination); a two-sided rect or
    // disc shines from both faces (sidedness 2-sided); a spot's falloff curve (angle_falloff_type: 0 none, 1 linear,
    // 2 ease in, 3 ease out, 4 ease in and out), its lens and focal disc this much taller than wide (aspect_ratio) and
    // its falloff measured this far down its axis (focal_plane_distance).
    float shadowNear = 0.0f, shadowFar = 0.0f;
    bool terminator = false;
};

// What a light filter does to a light's radiance on its way to a point, as MoonRay's
// DecayLightFilter and ColorRampLightFilter. Scale a light's radiance directly for a plain
// intensity filter.
struct LightFilter {
    // Intensity: inside a Combine, its colour times its strength in more. Group: MoonRay's Combine; flags hold its mode and,
    // from bit 8, how many of the filters after it it joins.
    enum Kind : uint32_t { Decay = 0, Ramp = 1, Rod = 2, BarnDoor = 3, Cookie = 4, Vdb = 5, Intensity = 6, Group = 7 };
    Kind kind = Decay;
    // Decay: 1 falls off near, 2 falls off far. Ramp: 1 measures along the light's direction
    // rather than from it, 2 mirrors behind the light, 4 measures in the filter's own space.
    uint32_t flags = 0;
    // Decay: near start, near end, far start, far end. Ramp: begin and end distance, intensity, density.
    float values[4] = {0, 0, 0, 0};
    // Ramp with flag 4: world to the filter's space, three rows of (x, y, z, offset).
    float rows[12] = {1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0};
    int32_t texture = -1;   // ramp: a 257 x 1 image of its colours from begin to end. Cookie: its picture. VDB: a grid from addGrid
    // Rod, barn door and cookie: the rest of what they are, as shared.h says of DeviceFilter::b.
    float more[12] = {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0};
    int32_t ramp = -1;      // rod: a 257 x 1 image of how its edge fades. VDB: of what its densities are remapped to
};

// A sphere, rectangle, disc, spot, cylinder, portal or mesh light, as MoonRay's lights of the
// same names. The flat kinds emit from one side, along direction. A cylinder stands along axisY
// and emits from its side. A portal is a rectangle that shows the lighting environment, which
// then reaches the scene only through portals; its radiance multiplies the environment's. A
// mesh light emits from both faces of its triangles, which must also be an instance in the
// scene that names this light. Sizes are in world units, after any scale.
struct Light {
    enum Kind : uint32_t { Sphere = 0, Rect = 1, Disk = 2, Spot = 3, Cylinder = 4, Portal = 5, Mesh = 6 };
    Kind kind = Sphere;
    float position[3] = {0, 0, 0};
    float axisX[3] = {1, 0, 0};         // in-plane direction of a rect's width
    float axisY[3] = {0, 1, 0};         // in-plane direction of a rect's height
    float direction[3] = {0, 0, -1};
    float width = 1.0f, height = 1.0f;  // rect and portal; height is also a cylinder's length
    float radius = 1.0f;                // sphere, disc, cylinder, and a spot's lens
    float radiance[3] = {1, 1, 1};      // of the surface, after any normalization
    float outerConeDegrees = 60.0f;     // spot: full angle where the light ends
    float innerConeDegrees = 30.0f;     // spot: full angle where the falloff begins
    const float* triangles = nullptr;   // mesh: three world-space corners, 9 floats per triangle
    size_t triangleCount = 0;
    int32_t texture = -1;               // a picture across the light, from addTexture; not for a portal or a mesh
    PictureTransform picture;           // how that picture is repeated, turned and moved across the light
    bool visibleInCamera = false;       // whether the camera sees it shining where it stands; never a portal
    // The kinds of rays it is hidden from: 1 diffuse, 2 reflections, 4 refractions (MoonRay's visible_* lobes off).
    uint32_t hiddenFrom = 0;
    bool alone = false;                 // mesh: a light that is no surface of the scene, its shape found by camera rays alone
    // A MoonRay light's extras (scene form 'i'): its shadow ray starts no nearer the lit point than shadowNear and goes no
    // farther than shadowFar (min/max_shadow_distance; 0 for no limit); a ray termination light lights nothing but where
    // a transmission path has run out of bounces, and nothing blocks it there (ray_termination); a two-sided rect or
    // disc shines from both faces (sidedness 2-sided); a spot's falloff curve (angle_falloff_type: 0 none, 1 linear,
    // 2 ease in, 3 ease out, 4 ease in and out), its lens and focal disc this much taller than wide (aspect_ratio) and
    // its falloff measured this far down its axis (focal_plane_distance).
    float shadowNear = 0.0f, shadowFar = 0.0f;
    bool terminator = false;
    bool twoSided = false;
    uint32_t falloffType = 4;
    float aspect = 1.0f, focalPlane = 1.0e10f;
    const LightFilter* filters = nullptr;
    size_t filterCount = 0;
};

struct Camera {
    float eye[3] = {0, 0, 5};
    float target[3] = {0, 0, 0};
    float up[3] = {0, 1, 0};
    float verticalFovDegrees = 40.0f;
    // Depth of field, as MoonRay's: rays leave a lens of this radius and meet on the plane at
    // focusDistance in front of the camera. 0 is a pinhole. The lens is a disc, or a polygon of
    // three or more blades turned by bladeAngle radians.
    float lensRadius = 0.0f;
    float focusDistance = 1.0f;
    uint32_t blades = 0;
    float bladeAngle = 0.0f;
    // A bokeh image, as MoonRay's camera takes one: bokehSize x bokehSize brightnesses, top row first, over the square
    // the lens fills; each camera ray leaves the lens at a point drawn by them, turned by bladeAngle. Empty for none.
    uint32_t bokehSize = 0;
    std::vector<float> bokeh;
    // How a point of the picture becomes a direction: 0 through a pinhole or lens, as above;
    // 1 MoonRay's FisheyeCamera, with projectionValues its mapping, format, zoom and half field
    // of view in radians; 2 MoonRay's SphericalCamera, with projectionValues the latitude and
    // then the longitude as scale and offset over the picture's height and width.
    // 3 orthographic, with projectionValues[0] the width of its window in scene units.
    uint32_t projection = 0;
    float projectionValues[4] = {0, 0, 0, 0};
    // The part of the picture to render, as fractions of it: left, top, right, bottom. The rest is black.
    float region[4] = {0, 0, 1, 1};
    // Draft: 0 for none; 1 draws what is outside the region as lines, in place of black; 2 draws the whole picture
    // so. The lines are where one surface ends against another or turns a corner, as the camera sees them: white
    // on black, for whoever shows the picture to ink as it likes.
    uint32_t draft = 0;
    // A perspective camera's film offset: how far the middle of the picture moves, right and up, in halves of the
    // film's width, as MoonRay's window moves it. A stereo eye's convergence is one.
    float filmShift[2] = {0, 0};
    // A tilted lens's plane of focus (a tilt-shift camera, as MoonRay's TiltShiftCamera): its normal is the view
    // direction plus these much of the picture's right and up. {0, 0} is square to the view.
    float focusTilt[2] = {0, 0};
    // A MoonRay camera item's clipping planes: nothing nearer than nearClip or farther than farClip is seen by the
    // camera, measured as MoonRay measures them for its kind of camera; 0 for no plane.
    float nearClip = 0.0f, farClip = 0.0f;
    // A DomeMaster3D camera's stereo eye (projection 2): the eye's signed offset across from the middle (negative the
    // left eye, as MoonRay's computeInterocularOffset), which turns with the ray about the up axis, and its convergence
    // distance. 0 for no eye.
    float domeOffset = 0.0f, domeParallax = 0.0f;
    // A SphericalCamera's Inside Out with an offset radius (form 'i'): each ray starts offsetRadius out along its way and
    // is turned back. And a DomeMaster3D camera's interocular distance map: separationSize x separationSize values, top
    // row first, scaling domeOffset by the pixel's place; empty for none.
    bool insideOut = false;
    float offsetRadius = 0.0f;
    uint32_t separationSize = 0;
    std::vector<float> separation;
};

// What a frame draws apart from others (Renderer::setRenderSettings).
struct RenderSettings {
    // The frame's noise: any other number gives every pixel other draws, as MoonRay seeds each frame of an animation
    // from its number; 0 draws as MoonLightIPR did before frames had noise of their own.
    uint32_t noiseSeed = 0;
};

// Called with true once OptiX has been compiling a kernel for a second and a half, one its cache does not hold (the
// first preview of a kind of scene after an install: a minute or more), and with false once it is done; a kernel the
// cache holds (ready in under a second) calls nothing.
// For whoever shows that the preview is waiting on it. Set before a Renderer is made, to be told of its first kernel.
void setCompileNotice(std::function<void(bool compiling)> notice);

// Called with the features of a kernel that a scene wants and that was never compiled here, another one that has been standing in for it: for
// whoever compiles it meanwhile, in a process of its own (moonlightipr_session --warm). The next scene that wants it finds it ready.
void setCompileBeside(std::function<void(uint32_t features)> compile);

// Every setter restarts accumulation. Errors are reported as std::runtime_error.
// The display's transform as a table (session/display_lut.h): size x size x size RGBA colours, a value v looked up at log2(1 + shaper v) * scale
// of its side. number tells it from every other table: each is sent to the card once.
struct DisplayLattice {
    const uint8_t* colours = nullptr;
    uint32_t size = 0;
    float shaper = 0.0f, scale = 0.0f;
    uint64_t number = 0;
};

// Light laid over a picture as it is drawn: what a hazy lens spreads of the light in it (rhea/lens_glow.h). The picture's cells, size x size
// pixels, across x down of them, are added up on the card; from those sums (three floats a cell) laid makes the light that comes over it, as
// many again; of the picture's own, the share kept stays where it is.
struct SpreadLight {
    uint32_t size = 0, across = 0, down = 0;
    float kept[3] = {1.0f, 1.0f, 1.0f};
    std::function<const float*(const float* sums)> laid;
};

class Renderer {
public:
    // ptxPath is the device program built from src/device/kernel.cu.
    explicit Renderer(const std::string& ptxPath);
    ~Renderer();
    Renderer(const Renderer&) = delete;
    Renderer& operator=(const Renderer&) = delete;

    // Builds one acceleration structure per mesh; returns its index for Instance::mesh.
    uint32_t addMesh(const MeshDesc& mesh);
    // Curves are instanced, moved and removed as meshes are, and take the instance's material.
    uint32_t addCurves(const CurveDesc& curves);
    // Frees a mesh no instance uses; its index may be handed out again.
    void removeMesh(uint32_t mesh);
    // A mesh that one step of a drag has, and the next another (a Render Boolean's cut face): made in the memory of the one before it
    // (mesh; NO_MESH: a new one), its structure built quickly and not made smaller after, so that nothing waits for the graphics card.
    // Returns its index. It is there for the setInstances after it.
    static const uint32_t NO_MESH = 0xffffffffu;
    uint32_t passingMesh(const MeshDesc& desc, uint32_t mesh = NO_MESH);
    // Rebuilds only the instance layer, which is all a transform edit costs.
    void setInstances(const Instance* instances, size_t count);
    // That and setBooleans together, for a step of a drag: laid out for the card once, as the next picture begins.
    void setInstances(const Instance* instances, size_t count, const std::string& booleans);
    // Says which of a mesh's coordinate sets serves each scene-wide slot (-1 for none).
    void setMeshUvSlots(uint32_t mesh, const int32_t slots[UV_SLOT_COUNT]);
    uint32_t addTexture(const TextureDesc& texture);
    // A grid of densities for a fog; returns its index for Material::volumeGrid.
    uint32_t addGrid(const GridDesc& grid);
    // Frees a grid no current material uses; its index may be handed out again.
    void removeGrid(uint32_t grid);
    // Frees a texture no current material layer uses; its index may be handed out again.
    void removeTexture(uint32_t texture);
    void setMaterials(const Material* materials, size_t count, const Layer* layers = nullptr, size_t layerCount = 0,
                      const int32_t* tiles = nullptr, size_t tileCount = 0);
    // Rewrites one entry in place.
    void setMaterial(uint32_t index, const Material& material);
    void setEnvironment(const Environment& environment);
    void setDistantLights(const DistantLight* lights, size_t count);
    void setLights(const Light* lights, size_t count);
    // Which lights reach which instances: count sets of words each, a bit for the lighting environment, then each
    // distant light and each other light in the order they were set. Set 0 is every light, whatever its words say.
    void setLightSets(const uint32_t* sets, uint32_t words, size_t count);
    // Render booleans (booleans/sdf_booleans.h): the kit's description, its surfaces named "i" and an instance's index
    // as setInstances took them; empty for none. A hit a cutter takes away is not there.
    void setBooleans(const std::string& description);
    // Rounded edges (rounding/round_core.h's text: each rounding instance's sharp edges, its name "i" and its index).
    void setRoundEdges(const std::string& description);
    // Displacement. What a mesh's materials' displacement layers give at each of count places on it, each a triangle and
    // a place on it as OptiX's barycentrics (primitive, b1, b2 in turn), by the material of that triangle, or material
    // where the mesh names none per triangle: for each place, its four displacement channels' colours (12 floats). Call
    // once the materials and the mesh's coordinate slots are set.
    void displacementValues(uint32_t mesh, uint32_t material, const uint32_t* primitives, const float* barycentrics,
                            size_t count, float* values);
    // A mesh's vertices moved where they now are, and its normals (or none, for faceted shading), and where they are as
    // the shutter closes for a mesh that changes shape (or null); its structure is rebuilt.
    void reshapeMesh(uint32_t mesh, const float* positions, const float* normals, const float* closePositions = nullptr);
    // A mesh that something bends (a joint, a morph) in another pose: its cage's points, or its own where recipe has no rounds or is none,
    // the surface and, where smooth, its normals worked out on the graphics card; or with normals as given, one a vertex. passing: a drag's
    // step, its structure built quickly (passingMesh). False where the card has no program for that: the caller works it out (reshapeMesh).
    // lifts: of a displaced mesh, how far each of its vertices stands off that surface, along the normal it has there.
    bool poseMesh(uint32_t mesh, const std::shared_ptr<const SurfaceRecipe>& recipe, const float* points, size_t count, const float* normals, bool smooth,
                  bool passing, const std::shared_ptr<const std::vector<float>>& lifts = nullptr);
    // Strands that grow on a mesh that bends (skin), in the pose it has now: roots, where each grows, of the two as they were packed. passing, and what
    // it returns, as poseMesh.
    bool poseCurves(uint32_t curves, const std::shared_ptr<const strand_roots::Roots>& roots, uint32_t skin, bool passing);
    bool posesMeshes();     // whether the card has that program
    // A mesh's vertices and triangles as the card has them now.
    void readMesh(uint32_t mesh, std::vector<float>& positions, std::vector<uint32_t>& indices);
    void setCamera(const Camera& camera);
    // Motion blur: the camera as it is when the shutter closes, or null if it holds still.
    // Each sample renders the whole scene at one moment between open and close, a different
    // moment per sample, so the accumulated image is blurred; moving instances and meshes that
    // change shape say so themselves. Lights hold still.
    void setCameraMotion(const Camera* close);
    // A vintage lens the camera's rays are traced through, glass by glass, in place of the thin lens Camera describes: its
    // block of words (lenstrace::Table, vintage/lens_table.h), null for none. Given before setMaterials, which chooses the
    // kernel by it too. The Camera keeps its thin lens, drawn where the kernels beside ptxPath have none for a vintage one.
    void setLens(std::shared_ptr<const std::vector<uint32_t>> words);
    // The lights where they are when the shutter closes, after setDistantLights and setLights and as many of each;
    // only where they are and which way they face is read. Counts of 0 hold every light still.
    void setLightMotion(const DistantLight* distantClose, size_t distantCount, const Light* close, size_t count);
    // Nine numbers, the rows of the matrix that takes material colours from Rec.709 to the
    // space the scene is lit in; null when they are the same.
    void setWorkingSpace(const float* matrix);
    void resize(uint32_t width, uint32_t height);
    // Total bounces, and of those how many may leave a diffuse and a specular lobe, as
    // MoonRay's max_depth, max_diffuse_depth and max_glossy_depth.
    // The most one light sample may add once the path has scattered off `depth` rough things; 0 is no limit. MoonRay's
    // sample_clamping_value and sample_clamping_depth.
    void setSampleClamp(float value, uint32_t depth = 1);
    // MoonRay's roughness_clamping_factor: surfaces met after a bounce made at least as rough as the lobe left by
    // (diffuse counting as 1) times this, 0 to 1; 0 is off.
    void setRoughnessClamp(float factor);
    // How many times one path may scatter beneath a surface; after that, plain diffuse. MoonRay's max_subsurface_per_path.
    void setMaxSubsurface(uint32_t perPath);
    // How each further bounce of light in fog counts for less, as MoonRay's volume_attenuation_factor,
    // volume_contribution_factor and volume_phase_attenuation_factor: raised to the bounce's number.
    void setVolumeScattering(float attenuation, float contribution, float phaseAttenuation);
    // presenceShadows: whether a surface that is partly absent casts a lighter shadow, or a whole one as MoonRay's does unless asked.
    // mirrorBounces: smooth glass crossings past Total bounces, with MOONRAY_MODO_MIRROR_OUTSIDE_TOTAL on (MoonRay's
    // max_mirror_depth).
    // A step of a followed drag shaded as a material preview: one light a sample (the session also cuts the bounces).
    void setDragShading(bool on);
    // The pictures drawn at half their width and height, a quarter of the rays, and enlarged as they are denoised: for the steps of a drag
    // (readDrawn). resize still says how large they are, and every read gives them so. False where the card cannot: they are drawn whole.
    // Made ready for it (readyQuarter) ahead of time, the first of them does not wait for the denoiser to be made.
    bool setQuarter(bool on);
    bool readyQuarter();
    // The pictures from here on pass, a drag's steps: the light of metallic flakes is spread by a small filter in place of a second run of the
    // denoiser.
    void setPassing(bool on);
    bool quartered() const;
    // Each of those pictures denoised by the help of the one before it (OptiX's temporal denoiser), where that is another view of the same: from place to place
    // it is as it was, and the grain of single samples does not come anew with each. setStood tells of a step what stands elsewhere than in the scene it is
    // laid over, where now and where there; alike, whether nothing else of it is another (its lights, its cuts, a new scene): such a picture begins afresh.
    // readyPassing: what denoises a drag's pictures made ready ahead of time, quartered or whole.
    struct Placed {
        uint32_t instance;
        float now[12], home[12];
    };
    void setTemporal(bool on);
    void setStood(std::vector<Placed> placed, bool alike);
    bool readyPassing(bool quartered);
    void setMaxDepth(uint32_t bounces, uint32_t diffuseBounces = 2, uint32_t glossyBounces = 2, uint32_t volumeBounces = 1, bool presenceShadows = true,
                     uint32_t mirrorBounces = 4);
    // What the camera's rays read each image at, as rendered so far: the most texels across each image (by its index),
    // then each UDIM set (by its run in the tile list), that a ray's footprint asked for; 0 where none read it. For the
    // Texture Manager's On demand.
    std::vector<uint32_t> textureDemand() const;
    // The frame's noise (RenderSettings).
    void setRenderSettings(const RenderSettings& settings);

    // Adds one sample per pixel to the accumulated image, except where the picture is already clean.
    void render();
    // Stop once clean: a part of the picture whose noise, as it shows on the screen, is under this takes no more
    // samples, and converged() says when all of it is. 0 renders every sample everywhere. Read as a render starts.
    void setConvergence(float noise);
    bool converged() const;
    // A region of the picture that takes every sample from here on (left, top, right, bottom from its upper left corner, 0 to 1; whole
    // squares of it), the rest staying as it is; none: the whole picture again, what has the fewest samples first. Nothing is rendered anew:
    // each part goes on from the samples it has. A picture begun since has FOCUS_FROM of them everywhere first.
    static constexpr uint32_t FOCUS_FROM = 1;
    void setFocus(const float* region);
    // (The samples of the part that is being rendered: one that was behind counts up from where it stood.)
    uint32_t sampleCount() const;
    uint32_t width() const;
    uint32_t height() const;

    // Copies width * height linear RGB floats, first row at the bottom of the image.
    void readBeauty(float* rgb);
    // Same, after the OptiX denoiser guided by the albedo and normal buffers.
    void readDenoised(float* rgb);
    // The picture ready to draw, the denoised one (clean) or the beauty: through the display's table, as RGBA bytes, rows top to
    // bottom, all of it done on the card and copied from it once; spread, where there is any, laid over it first. False: the card does not
    // do it, and the caller has to.
    bool readDrawn(const DisplayLattice& table, bool clean, uint8_t* rgba, const SpreadLight* spread = nullptr);
    // Keep Metallic Flakes (the kit's Render Settings > Denoising): the light MoonRay's glitter reflects to the camera is
    // set aside from the picture the denoiser is given, denoised on its own, and put back half as rendered, half
    // denoised, so that flakes of a pixel or less keep their sparkle. Only where a material has glitter; a render begins
    // again when it changes.
    void setKeepFlakes(bool on);
    // The geometry AOVs (AovSlot in the device's shared.h), gathered all at once beside the beauty while on, from the
    // next sample on: a render begins again when they are switched on or off. readAov copies one as readBeauty does.
    void setAovs(bool on);
    bool aovs() const;
    // Whether the geometry AOVs are gathered with each sample (as they are from the start), a ray a pixel of their own: not where a
    // picture is made that nobody looks at them of (a step of a drag). For the samples from here on.
    void setGeometryAovs(bool on);
    void readAov(uint32_t slot, float* rgb);
    // A light pass (1 diffuse, 2 glossy, 3 emission, 4 background), gathered with the AOVs from the beauty's own paths:
    // the four add up to the beauty, fog before the first surface apart; or 5, the shadow matte (0 lit to 1 in shadow).
    void readPass(uint32_t pass, float* rgb);
    // A light pass (AovPass) rendered in place of the beauty, 0 for the beauty; a render begins again with another.
    void setPass(uint32_t pass);
    uint32_t pass() const;
    // Held at one moment of the shutter (0 its opening, 1 its closing) instead of spread over it: no motion blur, the
    // motion of what moves kept for the motion vectors. Off, the samples are spread over the shutter as before.
    void setMotionHeld(bool held, float moment = 0.5f);

    // The card brought up from its idle clocks before a drag, and kept from them between its steps: with a step's work alone it is busy a
    // fraction of the time, and an RTX 3090 then runs at a tenth to a half of its speed. Plain work (memory cleared), a fifth of a
    // millisecond of it a call at full speed, waited for so that nothing has to wait behind it.
    void stir();

    // Blocks until queued GPU work has finished; for timing.
    void synchronize();
    std::string deviceName() const;
    // How much of the graphics card's memory is free, in bytes.
    size_t freeMemory() const;

    // The kernel for these heavy features (FEATURE_* in device/shared.h) made the one in use, compiled into OptiX's
    // disk cache first where it is not there: ahead of a scene that will want it (moonlightipr_session --warm). A number
    // of usedKernels, which says whether it is one for a vintage lens (setLens) as well.
    void prepareKernel(uint32_t features);
    // The kernels this machine's scenes have used, as their features, the plain one (0) first and the one with them all last: each
    // one compiled is written down beside OptiX's cache, so that the next install's warm-up compiles them before they are asked for.
    std::vector<uint32_t> usedKernels() const;

private:
    struct Impl;
    std::unique_ptr<Impl> impl;
};

}
