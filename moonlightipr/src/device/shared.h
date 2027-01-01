#pragma once
// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 Raphael Tobar. MoonLightIPR is not affiliated with DreamWorks Animation; see moonlightipr/NOTICE.md.
// Layouts shared by the host renderer and the OptiX device programs.
// Device code is compiled by NVRTC without standard headers, so only builtin types appear here.
namespace moonlightipr {

typedef unsigned long long DevicePtr;

// The heavy features a kernel can be made without (ML_FEATURES in kernel.cu): a scene that uses none of them is rendered
// by a kernel without their code, a third faster or more. All of them is FEATURE_ALL, the kernel as it is built.
// Procedural layers (Modo's patterns, modo_patterns.h) are one too: a kernel without them is a quarter quicker to compile.
// So are MoonRay's special paint lobes, iridescence (which every specular and coat reflection would otherwise look up)
// and glitter (metallic flakes): FEATURE_IRIDESCENCE is either or both, so that the kit keeps its 128 kernels.
const unsigned FEATURE_FOG = 1, FEATURE_HAIR = 2, FEATURE_SUBSURFACE = 4, FEATURE_TOON = 8, FEATURE_FUZZ = 16, FEATURE_PROCEDURAL = 32,
               FEATURE_IRIDESCENCE = 64, FEATURE_ALL = 127;

// Material channels a layer can drive; they are the plugin's Shader Tree effects.
const unsigned CHANNEL_COLOR = 0, CHANNEL_COLOR_AMOUNT = 1, CHANNEL_ROUGHNESS = 2, CHANNEL_METALLIC = 3,
               CHANNEL_EMISSION = 4, CHANNEL_EMISSION_AMOUNT = 5, CHANNEL_NORMAL = 6, CHANNEL_TRANSMISSION = 7,
               CHANNEL_TRANSMISSION_COLOR = 8, CHANNEL_TRANSMISSION_ROUGHNESS = 9, CHANNEL_COAT = 10,
               CHANNEL_COAT_ROUGHNESS = 11, CHANNEL_DISSOLVE = 12, CHANNEL_BUMP = 13, CHANNEL_GROUP_MASK = 14,
               CHANNEL_ANISOTROPY = 15, CHANNEL_SUBSURFACE = 16, CHANNEL_SUBSURFACE_COLOR = 17,
               CHANNEL_DRIVER = 18,     // four values that only gradient rows read
               CHANNEL_SPECULAR = 22,   // a stack row's specular amount, as a share of the most its stack has
               CHANNEL_DISPLACE = 23,   // DISPLACE_SLOTS channels the displacement pass alone reads, each a displacement
                                        // node's height or vector; the first is Shader Tree displacement's height
               CHANNEL_STENCIL = 27,    // where Shader Tree stencil layers take the surface away, white taking it all
               CHANNEL_BACK = 28,       // diffuse light passed through to the far side (DwaBase's diffuse transmission
                                        // colour times its amount): the material's back, where a map is wired to it
               CHANNEL_SLOPE = 29,      // a displaced surface's slope, its height's change along texture u and v (red and
                                        // green): what the mesh's vertices are too far apart to show comes back as the
                                        // shading normal's tilt (an Ocean node's tile)
               CHANNEL_COAT_NORMAL = 30,  // the clear coat's own normal map, as CHANNEL_NORMAL's colour (MoonRay's
                                          // independent_clearcoat_normal, with MATERIAL_COAT_NORMAL)
               CHANNEL_COUNT = 31;
const unsigned DISPLACE_SLOTS = 4;
// Rows that are not a channel: the start and end of a group, whose rows are blended as one
// over what was there before it, and a mask written to a register for a later row to use.
// The kinds of ray an instance can be hidden from, as bits of its visibility mask.
const unsigned SEEN_CAMERA = 1, SEEN_DIFFUSE = 2, SEEN_REFLECTED = 4, SEEN_THROUGH = 8, SEEN_SHADOW = 16, SEEN_ALL = 255;
const unsigned LAYER_GROUP_BEGIN = 32, LAYER_GROUP_END = 33, LAYER_MASK_BASE = 40, MASK_REGISTERS = 4, GROUP_DEPTH = 4;
// Thin sheets pass light straight through; the coat of a material stack takes its reflection
// out of the layers beneath; and only materials that can be partly absent need the any-hit test.
const unsigned MATERIAL_THIN = 1, MATERIAL_COAT_DIMS = 2, MATERIAL_HAS_PRESENCE = 4, MATERIAL_HAS_BUMP = 8,
               MATERIAL_BECKMANN = 16,  // the specular lobe is Beckmann, as for material stacks, not GGX
               MATERIAL_CONDUCTOR = 32, // a metal reflects as DwaBaseMaterial's does, not by Schlick's curve
               MATERIAL_HAIR = 64,      // on a curve, the strand scatters light as a hair fibre does
               MATERIAL_VOLUME = 128,   // the surface is only the edge of a fog that fills the shape
               // Two bits: the roughness its layers give is Modo's, of the model 1 Blinn, 2 Ashikhmin, 3 GTR,
               // and is turned into the roughness of the lobe that draws the same highlight.
               MATERIAL_ROUGH_SHIFT = 8, MATERIAL_ROUGH_MASK = 3u << 8,
               // DwaBaseMaterial with its casts_caustics off, as it is unless asked: reached by a path that has left a
               // diffuse lobe, the material has no highlight, coat, metal or glass to it, only what is beneath them.
               MATERIAL_NO_CAUSTICS = 1u << 10,
               // Light beneath the surface is followed step by step through the solid (MoonRay's random walk
               // model), in place of being gathered by a diffusion profile.
               MATERIAL_RANDOM_WALK = 1u << 11,
               // MoonRay's toon material: the diffuse light is banded by a ramp, and so is the highlight.
               MATERIAL_TOON_DIFFUSE = 1u << 12, MATERIAL_TOON_SPECULAR = 1u << 13,
               // MoonRay renders the material through DwaBaseMaterial (or another Dwa material), whose lobes its roughness
               // clamp roughens (LaunchParams::roughnessClamp); UsdPreviewSurface's it leaves alone.
               MATERIAL_ROUGHNESS_CLAMPED = 1u << 14,
               // A layer gives the displaced surface's slope (CHANNEL_SLOPE): the shading normal takes the detail finer
               // than the mesh's vertices.
               MATERIAL_HAS_SLOPE = 1u << 15,
               // MoonRay's iridescence tints the specular or the coat's reflection by angle: this material's entry in
               // LaunchParams::iridescences is DeviceMaterial::iridescence.
               MATERIAL_IRIDESCENT = 1u << 16,
               // DwaBaseMaterial's clearcoat_bending switched off: what is under the coat is seen straight through it,
               // not bent toward the coat's normal (coatBends in kernel.cu).
               MATERIAL_COAT_STRAIGHT = 1u << 17,
               // The kit's shadow catcher, as MoonRay's (tools/port_shadow_catcher.py): seen past the camera, its emission
               // alone, unlit; seen by the camera, (1 - strength) of its emission and the rest as much as its light samples
               // are not shadowed (DeviceMaterial::catcher the strength). As a matte, no colour, and the shadows in alpha.
               MATERIAL_SHADOW_CATCHER = 1u << 18, MATERIAL_CATCHER_MATTE = 1u << 19,
               // MoonRay's DwaTwoSidedMaterial: the back of a face is DeviceMaterial::backMaterial (form 'h').
               MATERIAL_TWO_SIDED = 1u << 21,
               // A metal's edge colour follows its record (form 'i'; the session reads it into DeviceMaterial::edge).
               MATERIAL_EDGE_COLOR = 1u << 22,
               // Its normal channel holds a direction in render space as it is (MoonRay's RgbToNormalMap fed a colour,
               // form 'i'), which becomes the shading normal; otherwise it is a tangent-space normal map's colour.
               MATERIAL_WORLD_NORMAL = 1u << 23,
               // The clear coat reflects about its own normal map (CHANNEL_COAT_NORMAL), not a share of the surface's.
               MATERIAL_COAT_NORMAL = 1u << 24,
               // Modo's Double Sided off (tools/port_sidedness.py): the camera does not see a face's back.
               MATERIAL_SINGLE_SIDED = 1u << 26,
               // On faces that are not rendered (polygons hidden in Modo): every ray passes them by.
               MATERIAL_ABSENT = 1u << 27,
               MATERIAL_MATTE = 1u << 30;
// What MoonRay's glitter adds is known to FEATURE_IRIDESCENCE's kernels alone (and to the host): a constant here is a
// global of every kernel's, and the others are left as they were.
#if !defined(ML_FEATURES) || (ML_FEATURES & 64u)
// MoonRay's glitter (DwaBaseMaterial's metallic flakes, DeviceGlitter): its record is the high half of
// DeviceMaterial::iridescence, a slot of LaunchParams::iridescences.
const unsigned MATERIAL_GLITTER = 1u << 20;
#endif   // set by the kernel alone, where light leaves from beneath a surface
const unsigned LAYER_IMAGE = 1, LAYER_INVERT = 2, LAYER_FLIP_RED = 4, LAYER_FLIP_GREEN = 8, LAYER_FLIP_BLUE = 16,
               LAYER_ALPHA_MASK = 32, LAYER_ALPHA_ONLY = 64, LAYER_COVERAGE_U = 128, LAYER_COVERAGE_V = 256,
               LAYER_PICK_SHIFT = 9,    // two bits: 0 keeps RGB, 1 to 3 spread red, green or blue
               LAYER_MASKED = 1 << 11, LAYER_MASK_SHIFT = 12,  // scaled by the mask in that register
               // Where the row's value comes from when it is not a constant or one image: a gradient
               // looked up by another channel, a checker or noise pattern, or one image per UDIM tile.
               LAYER_RAMP = 1 << 16, LAYER_CHECKER = 1 << 17, LAYER_NOISE = 1 << 18, LAYER_UDIM = 1 << 19,
               LAYER_CURVES = 1 << 20, LAYER_PROCEDURAL = 1 << 21,  // gamma, bias or gain differ from their neutral values
               // Modo's Wireframe: the row's two colours, the first along the polygons' edges, settings[0] wide,
               // softened over settings[1] of that.
               LAYER_WIREFRAME = 1 << 22,
               // An image looked up by where the point is in its object, through the row's rows, in place of its UVs:
               // a map laid out in the object's space, baked over the box its meshes fill (graph_bake.solid).
               LAYER_SOLID = 1 << 23,
               // An image whose coordinates are turned before they are scaled (MoonRay's ImageMap rotation_angle):
               // settings[0] and [1] the angle's cosine and sine.
               LAYER_ROTATED = 1 << 24,
               // An image laid on by Modo's Triplanar (ModoProjectionMap projection 6): the point and its shading normal
               // into the locator's space by the row's rows, three planar lookups, X (z, y), Y (x, z), Z (x, y), weighted
               // by max(|n_i| - 0.5, 0) ^ (1 + 25 x settings[3], its Blending Hardness); settings[4..9] the layer's
               // UV transform, u from (u, v, 1) then v.
               LAYER_TRIPLANAR = 1 << 25,
               // What a look at some channels alone depends on, marked as the layers are packed (layer_use.h): a bump's height, a displaced
               // surface's slope, whether the surface is there at all.
               LAYER_FOR_BUMP = 1 << 26, LAYER_FOR_SLOPE = 1 << 27, LAYER_FOR_PRESENCE = 1 << 28;
// A LAYER_RAMP row's uvSlot for a gradient looked up by the surface's curvature (Modo's Curvature texture), settings[0]
// the scale: 0.5 flat, more where the surface bulges, less where it hollows.
const unsigned RAMP_CURVATURE = 255;
// A LAYER_RAMP row's uvSlot for a gradient on one of Modo's Sample or Surface Parameters, worked out at the hit
// (sampleKey): settings[1] which (SAMPLE_*), settings[2..4] the layer's locator in the world, settings[5] the low end of
// the span the gradient was sampled over and settings[6] one over its width.
const unsigned RAMP_SAMPLE = 254;
const unsigned SAMPLE_INCIDENCE = 0, SAMPLE_LOCATOR_INCIDENCE = 1, SAMPLE_SLOPE = 2, SAMPLE_CAMERA_DISTANCE = 3,
               SAMPLE_SCREEN_X = 4, SAMPLE_SCREEN_Y = 5, SAMPLE_SCREEN_R = 6, SAMPLE_DISTANCE = 7, SAMPLE_DISTANCE_X = 8,
               SAMPLE_DISTANCE_Y = 9, SAMPLE_DISTANCE_Z = 10, SAMPLE_BACK_FACING = 11,
               SAMPLE_TEXTURE_LOCAL = 12,   // settings[7..9] the locator's axis over its length squared, settings[10] 1 to wrap (Planar)
               SAMPLE_INSTANCE_VALUE = 13;  // the hit instance's own number (DeviceInstance::value)
// The scene's coordinate sets a material's layers may read, each a UV map with its own repeat, offset or turn, or a
// projection (the kit's coordinates.key): 64, as a car's Shader Tree has a dozen or more (it was 8, and the Cobra's
// tyre sidewalls went untextured until its chassis was hidden; then 32).
const unsigned UV_SLOTS = 64;

// One row of a material's layer stack: a constant or an image blended over what is below it.
struct DeviceLayer {
    // CUDA texture object for LAYER_IMAGE and LAYER_RAMP. For LAYER_UDIM, a device array of
    // them: the number of tiles, then one object per tile from 1001 on, 0 where a tile is missing.
    unsigned long long texture;
    unsigned channel;
    unsigned blend;                 // the plugin's blend mode numbers; 0 is normal
    unsigned flags;
    unsigned uvSlot;                // for LAYER_RAMP, the channel whose value looks the gradient up
    float value[3];                 // the constant, or a pattern's first colour
    float opacity;
    float gain;                     // contrast and brightness, as value * gain + offset
    float offset;
    float scale[2];                 // multiplies the texture coordinates
    float gamma;                    // 1 leaves the value alone
    float bias;                     // 0.5 leaves the value alone
    float gainCurve;                // 0.5 leaves the value alone
    float color2[3];                // a pattern's second colour
    float alpha1, alpha2;           // how much of the row a pattern's two colours cover
    float octaves, lacunarity, persistence;     // noise
    // 1 + the slot its image's need is noted in (LaunchParams::textureDemand: the Texture Manager's On demand), 0 none.
    unsigned demand;
    // LAYER_PROCEDURAL: Modo's pattern (bits 0-15) and its Type (16-31), its six settings then its bias and gain, and
    // rows that take a point of the world into the texture locator's space (modo_patterns.h, shared with MoonRay).
    unsigned pattern;
    float settings[24];         // up to 22 of the pattern's own, then its bias and gain
    float rows[12];
};

// The fixed uber-shader: starting values for every channel, then the layers that modify them.
struct DeviceMaterial {
    float color[3];
    float colorAmount;
    float emission[3];
    float emissionAmount;
    float roughness;
    float metallic;
    float ior;
    // Roughness MoonRay uses when it dims the diffuse lobe under the specular one: the
    // surface roughness when negative, otherwise this value (0 applies the full Fresnel term).
    float underRoughness;
    float transmissionColor[3];
    float transmission;         // share of the light entering the surface that passes through it
    float transmissionRoughness;
    float transmissionIor;
    float coat;
    float coatRoughness;
    float dissolve;             // 1 - presence
    unsigned flags;
    unsigned layerStart;
    unsigned layerCount;
    float bumpStrength;         // height of a bump map's full range, in scene units
    float coatBump;             // how much of the bump and normal maps the coat takes, 0 to 1
    float anisotropy;           // -1 to 1, as DwaBaseMaterial's
    float tangent[2];           // the direction the lobe is stretched along, as (cos, sin) from texture u
    unsigned tangentSlot;       // the coordinates that give texture u; UV_SLOTS for none
    float subsurface;           // share of the diffuse light that scatters beneath the surface
    float subsurfaceColor[3];   // scales the distance per channel
    float subsurfaceRadius;     // mean distance the light travels beneath the surface
    float absorptionDistance;   // depth of a solid at which light has its transmission colour; 0 for none
    float abbe;                 // Abbe number of a dispersive solid; 0 for none
    float specular;             // weight of the dielectric's reflection
    unsigned hair;              // with MATERIAL_HAIR, this material's entry in LaunchParams::hairs; with MATERIAL_VOLUME, in volumes;
                                // with either MATERIAL_TOON flag, in toons
    float back[3];              // diffuse light that passes through to the other side, as a thin ear lets it
    float frontKeep[3];         // what that leaves of the diffuse light on the lit side
    float fuzz;                 // MoonRay's fuzz lobe over the others: how much of it
    float fuzzColor[3];
    float fuzzRoughness;        // 0.05 to 1
    float fuzzDims;             // how much it takes from the lobes beneath: fuzz, by its colour unless its fibres absorb
    unsigned iridescence;       // with MATERIAL_IRIDESCENT, this material's entry in LaunchParams::iridescences (the low
                                // 16 bits); with MATERIAL_GLITTER, the slot there of its DeviceGlitter (the high 16 bits)
    float catcher;              // with MATERIAL_SHADOW_CATCHER, its strength, 0 to 1
    unsigned backMaterial;      // with MATERIAL_TWO_SIDED, the material the back of a face takes
    float edge[3];              // a metal's edge colour, its conductor Fresnel's at grazing angles (form 'i'); white by default
    int priority;               // overlapping dielectrics (form 'k'): 0 none; where two overlap the lower number is there
};

// A fog: how much light it stops in a unit of distance, how much of what it stops is scattered on rather than
// absorbed, what it gives off, and which way it scatters. It is even all through, as MoonRay's BaseVolume with
// constant values, or as thick at each place as a grid of densities says, as a VDB volume: the grid fills the
// unit cube that rows takes a point of the scene into, and what the fog stops is multiplied by its value there.
// How a fog is lit (DeviceVolume::switches): one that casts no shadow, on itself or anything else (light reaches into
// it as though it were not there), and one the environment does not light. A Modo Sprite's fog is both (particles.py).
const unsigned FOG_NO_SHADOW = 1, FOG_NO_ENVIRONMENT = 2;
struct DeviceVolume {
    float extinction[3];
    float anisotropy;           // -1 back the way the light came, 0 evenly, 1 straight on
    float albedo[3];
    unsigned switches;          // FOG_NO_SHADOW, FOG_NO_ENVIRONMENT
    float emission[3];
    float peak;                 // the grid's largest value
    unsigned long long grid;    // a 3D texture of densities, or 0 for an even fog
    float rows[12];             // scene to the grid's unit cube, three rows of (x, y, z, offset)
    unsigned long long glow;    // a 3D texture of how much light the fog gives off, times emission; or 0
    float glowRows[12];         // scene to that grid's own unit cube
    unsigned rainbow;           // rain (Rainbows in rain): its drops' table in LaunchParams::rainbows, plus one; 0 none
    // An iridescent cloud (rainbow/cloud_depth.h): rainSizes tables from rainbow on, the edge's droplets to the core's,
    // picked by its depth texture (a 3D texture of each place's depth in, or 0) read through depthRows (the scene to its
    // unit cube), coreDepth deep for the core's. 0 sizes: rainbow's one table throughout.
    unsigned rainSizes;
    float coreDepth;
    unsigned long long depth;
    float depthRows[12];
};

// A toon material's ramps, each read from 0 to 1 in TOON_STEPS steps. The diffuse ramp is looked up by how far the
// light is from straight on (1 - cosine, over its input scale) and multiplies the surface's colour; the highlight's
// by how far the reflected light is from the eye (MoonRay's BsdfToon).
const unsigned TOON_STEPS = 256;
struct DeviceToon {
    float diffuse[TOON_STEPS * 3];
    float specular[TOON_STEPS];
    float diffuseScale, specularScale;
    float intensity;            // of the highlight
    float blend;                // how much of the highlight follows the surface's Fresnel reflection
    float tint[3];
    float level;                // MoonRay's normalization of the highlight for this ramp
    // MoonRay's HairToonMaterial has up to three highlights: the first entry says how many more follow it in the
    // table. Each is a surface's toon highlight (TOON_SURFACE) or one read off a hair fibre's reflection (TOON_HAIR,
    // MoonRay's Toon_Hair: its ramp looked up by how bright the fibre's first reflection is).
    unsigned model;
    unsigned more;
    float variance;             // TOON_HAIR: how far the fibre's reflection spreads along it
    unsigned plain;             // the highlight's Fresnel is that of glass (index 1.5), as MoonRay gives a hair toon's,
                                // rather than the surface's own reflection's
    float underBlend;           // with plain: how far what it lets through to the layers under it (the hair colour, the
                                // highlights after it) moves to its value straight on, by its roughness (OneMinusRoughFresnel)
    // Each ramp past its end, which only an input scale under 1 reaches: its last point's value. At its very end a
    // ramp is still its last stretch's, which the last step holds.
    float diffuseBeyond[3];
    float specularBeyond;
};
const unsigned TOON_SURFACE = 0, TOON_HAIR = 1;

// MoonRay's iridescence (IridescenceBsdfLobe): the reflection it wraps multiplied by a colour that depends on the angle
// alone. The index |1 - cos|^exponent * thickness, wrapped into 0 to 1, reads the colour from the table, IRIDESCENCE_STEPS
// colours from index 0 to 1 worked out by the plugin from MoonRay's hue wheel or ramp (iridescence.py); the colour is
// then blended from white by strength times a blend from at90 to at0 by the cosine.
const unsigned IRIDESCENCE_STEPS = 512;
struct DeviceIridescence {
    float strength, exponent, thickness, at0, at90;
    unsigned coat;              // tints the clear coat's reflection (MoonRay's outer specular), not the specular's
    float colors[IRIDESCENCE_STEPS * 3];
};

#if !defined(ML_FEATURES) || (ML_FEATURES & 64u)
// MoonRay's glitter (moonshine Glitter, DwaBaseMaterial's show_glitter): flakes scattered through the material's object
// or reference space by Worley noise, each a small tilted mirror of its own colour. Where the camera sees a few, each is
// a lobe of its own (GlitterGGXCookTorrance); more, the rest are MoonRay's stochastic flakes lobe; many, or seen by a
// bounce, a GGX lobe of their average colour. The lobes lie under the coat and over everything else, which keeps what
// they leave. A record fills one slot of LaunchParams::iridescences (DeviceMaterial::iridescence's high half), so that
// kernels without FEATURE_IRIDESCENCE do not know of it. Its tables (tables, GLITTER_TABLE_FLOATS floats) are Worley's
// permutation (int bits) and feature points, the flakes' normals for its randomness, the colour random table (its seed
// + 100) and Poisson's point-count bounds, as MoonRay's Glitter object makes them.
const unsigned GLITTER_TABLE_SIZE = 16384, GLITTER_RANDOM_SIZE = 10000;
const unsigned GLITTER_PERM = 0, GLITTER_POINTS_X = GLITTER_TABLE_SIZE, GLITTER_POINTS_Y = 2 * GLITTER_TABLE_SIZE,
               GLITTER_POINTS_Z = 3 * GLITTER_TABLE_SIZE, GLITTER_NORMALS_X = 4 * GLITTER_TABLE_SIZE,
               GLITTER_NORMALS_Y = 5 * GLITTER_TABLE_SIZE, GLITTER_NORMALS_Z = 6 * GLITTER_TABLE_SIZE,
               GLITTER_RANDOM = 7 * GLITTER_TABLE_SIZE, GLITTER_PROB_LOW = 7 * GLITTER_TABLE_SIZE + GLITTER_RANDOM_SIZE,
               GLITTER_PROB_HIGH = GLITTER_PROB_LOW + 10, GLITTER_TABLE_FLOATS = GLITTER_PROB_HIGH + 10;
// The most flakes one footprint keeps (MoonRay's NOISE_WORLEY_MAX_SEARCH_POINTS).
const unsigned GLITTER_MAX_FLAKES = 1500;
const unsigned GLITTER_OBJECT_SPACE = 4, GLITTER_REFERENCE_SPACE = 5;
struct DeviceGlitter {
    DevicePtr tables;
    // Keep Metallic Flakes: where the camera's paths add up the light the glitter at their first surface reflects, a
    // float4 a pixel (summed over the samples; Renderer::setKeepFlakes), or 0.
    DevicePtr flakes;
    // A byte an instance (by OptiX's instance id), 1 where it is one of an instancer's placements (the kit's MoonRay
    // RdlInstancerGeometry): MoonRay's object space there is its reference mesh's own (node_xform, the world's for the
    // kit's meshes), not the placement's. 0 for none.
    DevicePtr instancers;
    // Rest positions (MoonRay's ref_P), for glitter in reference space: a DevicePtr a mesh (DeviceInstance::mesh), each
    // float[3] a vertex as the mesh's positions are, or 0 where the mesh is its own rest; 0 for none at all.
    DevicePtr rests;
    float mask;                 // glitter, 0 to 1
    unsigned space;             // GLITTER_OBJECT_SPACE or GLITTER_REFERENCE_SPACE (the mesh's own points as its rest)
    unsigned compensate;        // glitter_compensate_reference_space_deformation
    unsigned approximate;       // glitter_approximate_for_secondary_rays (always, here: a bounce has no footprint)
    unsigned additive;          // glitter_layering_mode 1: the camera's flakes add to what is beneath, leaving it whole
    int seed;                   // glitter_seed modulo GLITTER_TABLE_SIZE
    float randomness;           // 0.6 x glitter_randomness: the flakes' tilt, and the average lobe's roughness
    float density, jitter;
    int blendStart, blendEnd;   // the features a footprint holds where the flakes start and finish blending to the average
    float frequency[2], size[2], roughness[2];  // styles A and B
    float color[6];             // A then B, in the working space
    float variation[3];         // hue, saturation and value variation
    float coverage;             // how much of a footprint the flakes cover on average (computeCoverageFactor)
    float average[3];           // their average colour (computeAverageFlakeColor of computeAverageBaseColor)
};
#endif

// A hair fibre, as MoonRay's HairMaterial: light reflected off it (R), passed through it (TT), reflected once
// inside it (TRT), and everything after that (TRRT). The fibre's colour is the material's own.
const unsigned HAIR_R = 1, HAIR_TT = 2, HAIR_TRT = 4, HAIR_TRRT = 8,
               HAIR_GLINT = 16;     // the two bright streaks an elliptical fibre adds to TRT
struct DeviceHair {
    float variance[4];          // how far each of the four spreads along the fibre
    float sinShift[4];          // and how far the fibre's scales tilt it towards the root
    float cosShift[4];
    float tint[9];              // of R, TT and TRT
    float azimuthal;            // how far TT spreads around the fibre
    float absorption;           // what turns the fibre's colour into what it absorbs, from that spread
    float eta;
    float saturation;           // of light passing straight through
    unsigned lobes;             // which of the four are shown, and the glint
    unsigned fresnel;           // 0 by the angle along the fibre; 1 also by how far off its middle the light struck; 2 layered cuticles
    float glintWidth;           // how far a glint spreads around the fibre
    float glintEccentricity;    // how far from round the fibre is
    float glintSaturation;
    float twists[2];            // fewest and most turns the fibre's cross-section makes from root to tip
    float layers;               // cuticle layers, for the layered Fresnel term
    // The roughnesses those were worked out from (along the fibre for each of the four, around it for TT, and the
    // glint's), which MoonRay's roughness clamp raises on a path that has scattered (LaunchParams::roughnessClamp).
    float roughness[4];
    float azimuthalRoughness, glintRoughness;
};

struct DeviceMesh {
    DevicePtr positions;    // float[3] per vertex; unused for curves, whose control points OptiX hands back
    DevicePtr normals;      // float[3] per vertex, or 0 for faceted shading; for curves, per control point: how far along
                            // its strand it is, its strand's own number from 0 to 1, and nothing
    DevicePtr indices;      // unsigned[3] per triangle; for curves, each segment's first control point
    DevicePtr materialIds;  // unsigned per triangle, or 0 to use the instance material
    DevicePtr uvs;          // float[2] per triangle corner, one run of triangleCount * 3 per set; for curves, one set, per control point
    unsigned triangleCount;
    unsigned curves;        // curves rather than triangles: 1 round cubic B-spline segments, 2 round straight ones;
                            // with 4 added they are lit as flat ribbons facing the ray, MoonRay's default
    // 1: an open mesh (an edge one triangle alone borders), with MOONRAY_MODO_OPEN_MESH_REFRACTION on: it closes no solid,
    // so a hit on its back refracts as thin geometry, not as light leaving glass (tools/port_open_mesh_refraction.py).
    unsigned openSurface;
    DevicePtr motion;       // for a mesh that changes shape during the shutter, float[3] per vertex: how far it moves from
                            // the shutter's opening to its closing, in the mesh's own space (the motion vectors); else 0
    // Which of this mesh's sets serves each scene-wide slot, or -1. Last, as it is long (UV_SLOTS): the fields every hit
    // reads stay together at the front.
    int uvSet[UV_SLOTS];
};

// A vertex of a displaced mesh, as a place on one triangle that has it (OptiX's barycentrics).
struct DeviceDisplacePoint {
    unsigned primitive;
    float b1, b2;
    unsigned pad;
};

struct DeviceInstance {
    unsigned mesh;
    unsigned material;
    int light;              // the mesh light this instance is the surface of, or -1
    unsigned lightSet;      // the lights that reach it (LaunchParams::lightSets), 0 for all of them
    float value;            // its own number, 0 to 1, which a Variation Texture by Particle reads (SAMPLE_INSTANCE_VALUE)
};

// A uniform spherical cap at infinity, as MoonRay's DistantLight.
// How a light's picture is laid across it, as MoonRay lays it (moonlightipr::PictureTransform): the light's own (u, v)
// taken into the picture's by m (u' = u m[0] + v m[2] + m[4], v' = u m[1] + v m[3] + m[5]), past the repeats the border
// colour, and flags (PICTURE_*). Without PICTURE_TRANSFORMED the picture is read once across the light, as before.
struct DevicePicture {
    float m[6];
    float repsU, repsV;
    float border[3];
    unsigned flags;
};
const unsigned PICTURE_TRANSFORMED = 1, PICTURE_MIRROR_U = 2, PICTURE_MIRROR_V = 4;

struct DeviceDistantLight {
    float direction[3];     // unit vector towards the centre of the cap
    float versine;          // 1 - cos(angular radius)
    float radiance[3];
    float visible;          // 1 if the camera sees the disc
    float u[3];             // the light's own x and y axes, which a picture across the disc runs along
    float uvScale;          // what MoonRay's equal-area mapping multiplies a direction's x and y by
    float v[3];
    unsigned hidden;        // the kinds of rays it is hidden from (HIDDEN_FROM_*)
    unsigned long long texture;     // a picture across the disc, or 0
    DevicePtr distribution;         // where that picture is bright, to draw directions from; see DeviceLight
    float seen[3];          // the disc the camera sees, which may differ from the one that lights the scene
    float seenVersine;
    DevicePicture picture;  // how the picture is repeated, turned and moved across the disc
    // Where its shadow ray starts and stops, from the lit point (MoonRay's min/max_shadow_distance; 0 for no limit).
    float shadowNear, shadowFar;
};

// Sphere, rectangle, disc and spot lights, as MoonRay's lights of the same names.
// A cylinder emits from its side; a portal is a rectangle the environment shines through; a
// mesh light emits from the front faces of a list of triangles.
// A local light's pad: LIGHT_SEEN where the camera sees it shining; LIGHT_ALONE for a mesh light that is no surface of
// the scene (a Modo Mesh Light's shape), which a camera ray meeting it from behind passes through. Above them, from
// LIGHT_HIDDEN_SHIFT, the kinds of rays it is hidden from (HIDDEN_FROM_*: MoonRay's visible_diffuse_*, visible_glossy_*
// and visible_mirror_* off), which neither find it nor are lit by it.
const unsigned LIGHT_SEEN = 1, LIGHT_ALONE = 2, LIGHT_HIDDEN_SHIFT = 2;
// Above the hidden bits (scene form 'i'): a two-sided rect or disc, a ray termination light (MoonRay's ray_termination:
// it lights only where a transmission path has run out of bounces, unblocked), and from LIGHT_FALLOFF_SHIFT a spot's
// falloff curve (0 none, 1 linear, 2 ease in, 3 ease out, 4 ease in and out). A distant light's hidden word takes
// LIGHT_TERMINATOR too.
const unsigned LIGHT_TWO_SIDED = 1u << 8, LIGHT_TERMINATOR = 1u << 9, LIGHT_FALLOFF_SHIFT = 10;
// HIDDEN_FROM_REFLECTED is a glossy reflection's (visible_glossy_reflection); a mirror's has its own (visible_mirror_reflection).
// HIDDEN_FROM_THROUGH is a glossy refraction's (visible_glossy_transmission); since scene form 'i' a smooth refraction's
// (visible_mirror_transmission) and diffuse transmission's (visible_diffuse_transmission) are their own.
const unsigned HIDDEN_FROM_DIFFUSE = 1, HIDDEN_FROM_REFLECTED = 2, HIDDEN_FROM_THROUGH = 4, HIDDEN_FROM_MIRROR = 8,
               HIDDEN_FROM_DIFFUSE_THROUGH = 16, HIDDEN_FROM_MIRROR_THROUGH = 32;
const unsigned LIGHT_SPHERE = 0, LIGHT_RECT = 1, LIGHT_DISK = 2, LIGHT_SPOT = 3, LIGHT_CYLINDER = 4,
               LIGHT_PORTAL = 5, LIGHT_MESH = 6;
struct DeviceLight {
    float position[3];
    unsigned type;
    float u[3];             // rect: half extent along its width; disc and spot: unit axis in the plane
    float radius;
    float v[3];             // the other in-plane axis, as u; cylinder: its unit axis
    float area;
    float normal[3];        // unit emission direction of the flat lights
    float focalDistance;    // spot: where its falloff is measured
    float radiance[3];
    float rcpFocalRadius;
    float falloffGradient;
    float pick;             // chance of being the light sampled at a bounce, when one is picked
    float cumulative;       // running total of pick up to and including this light
    float halfHeight;       // cylinder
    DevicePtr triangles;    // mesh: float[10] per triangle, a corner, two edges and the running share of the area
    unsigned triangleCount;
    unsigned filterStart;   // this light's run in LaunchParams::lightFilters
    unsigned long long texture;     // a picture across the light, laid out as MoonRay lays it on each kind; 0 for none
    unsigned filterCount;
    unsigned pad;
    // Rect, disc and cylinder with a picture: where the picture is bright, as a width and a height (floats), a
    // running total over its rows (height + 1), then one over each row's columns (height rows of width + 1), all
    // in the picture's own coordinates. Points on the light are drawn from it. 0 for none.
    DevicePtr distribution;
    DevicePicture picture;  // how the picture is repeated, turned and moved across the light
    // Where its shadow ray starts and stops, from the lit point (MoonRay's min/max_shadow_distance; 0 for no limit), and
    // a spot's lens and focal disc: one over how much taller than wide they are (its aspect_ratio).
    float shadowNear, shadowFar, rcpAspect, lightPad;
};

// What a light filter does to the light arriving at a point, as MoonRay's DecayLightFilter, ColorRampLightFilter,
// RodLightFilter, BarnDoorLightFilter and CookieLightFilter_v2. A plain intensity filter is folded into the light's
// radiance instead.
const unsigned FILTER_DECAY = 0, FILTER_RAMP = 1, FILTER_ROD = 2, FILTER_BARN = 3, FILTER_COOKIE = 4, FILTER_VDB = 5;
// An intensity filter inside a Combine (b holds its colour times its strength; alone, a light takes it in its colour),
// and a Combine: flags hold its mode below and, from bit 8, how many of the filters after it it joins.
const unsigned FILTER_INTENSITY = 6, FILTER_GROUP = 7;
const unsigned FILTER_JOIN_MULTIPLY = 0, FILTER_JOIN_MIN = 1, FILTER_JOIN_MAX = 2, FILTER_JOIN_ADD = 3, FILTER_JOIN_SUBTRACT = 4;
const unsigned FILTER_INVERT = 1;       // rod, barn door, cookie
const unsigned FILTER_ORTHO = 2, FILTER_PHYSICAL = 4;      // barn door: how it projects, and through the light's own ray
const unsigned FILTER_WHITE = 2, FILTER_EDGELESS = 4;      // cookie: lit outside its picture; its picture read past its edge
const unsigned FILTER_ROUND = 8;        // cookie and VDB: blurred over a disc or a ball, not by the camera's own bell
const unsigned FILTER_NEAR = 1, FILTER_FAR = 2;     // decay: which ends fall off
const unsigned FILTER_DIRECTIONAL = 1, FILTER_MIRROR = 2, FILTER_PLACED = 4;    // ramp
struct DeviceFilter {
    unsigned type;
    unsigned flags;
    float a[4];             // decay: near start, near end, far start, far end. Ramp: begin, end, intensity, density
    float rows[12];         // ramp with FILTER_PLACED: world to the filter's own space, three rows of (x, y, z, offset)
    unsigned long long texture;     // ramp: its colours from begin to end, 257 across. Cookie: its picture
    // Rod: a holds half its width, height and depth and its corner radius; b its edge, density and colour; rows take
    // the scene into its own space. Barn door: a holds the opening's low and high corners; b its corner radius, one
    // over the edge at left, bottom, right and top, its focal distance, colour and density; rows take the scene into
    // the projector's space, which looks along +z. Cookie: rows give a point's place across the picture, up it, and
    // what both are divided by, which is below nothing behind the projector; b holds its density. VDB: texture is a
    // grid of densities, rows take the scene into the grid's unit cube, and b holds the colour light takes where the
    // grid is empty.
    float b[12];
    // Rod: how its edge fades, 257 across from the box out to the edge's end. VDB: what its densities are remapped
    // to, 257 across from a[0] to a[1]. 0 for neither. A cookie's b also holds, after its density, the projector's
    // place and its blur: the near, middle and far distances, then the blur at each. A VDB's b holds, after its
    // tint, its blur and how much of the grid's cube a unit of the filter's own space is along each axis.
    unsigned long long ramp;
};

// How much of the light a specular lobe reflects when its Fresnel term is one, tabulated over
// roughness and the cosine of the view angle for GGX and then Beckmann, each followed by its
// average over all angles per roughness. What is missing is light that bounced between facets.
const unsigned ALBEDO_STEPS = 16;
const unsigned ALBEDO_TABLE = ALBEDO_STEPS * ALBEDO_STEPS + ALBEDO_STEPS;

// The side of the square parts of the picture each judged clean on its own, in pixels.
const unsigned CLEAN_TILE = 8;

struct LaunchParams {
    // Running means over the accumulated samples, float[4] per pixel.
    DevicePtr beauty;
    DevicePtr albedo;
    DevicePtr normal;       // camera space, as the OptiX denoiser expects
    // While the render stops once clean: the running mean of the even samples alone, float[4] per pixel, and a byte
    // for each CLEAN_TILE square, doneColumns to a row, set once that square is clean. Both 0 otherwise.
    DevicePtr half;
    DevicePtr done;
    unsigned doneColumns;
    unsigned donePad;
    // Light links: each set lightSetWords words, a bit for the lighting environment, then each distant light, then
    // each other light. An instance names its set (DeviceInstance::lightSet); set 0 is every light.
    DevicePtr lightSets;
    unsigned lightSetWords;
    unsigned lightSetPad;
    // The displacement pass (__raygen__displace): where on the mesh each vertex is looked up, DeviceDisplacePoint per
    // vertex, the heights it writes, float per vertex, the mesh, and the material where the mesh names none per triangle.
    DevicePtr displacePoints;
    DevicePtr displaceHeights;
    unsigned displaceMesh;
    unsigned displaceMaterial;

    DevicePtr meshes;       // DeviceMesh, indexed by DeviceInstance::mesh
    DevicePtr instances;    // DeviceInstance, indexed by the OptiX instance id
    DevicePtr materials;    // DeviceMaterial
    DevicePtr layers;       // DeviceLayer, indexed from DeviceMaterial::layerStart
    DevicePtr albedo2;      // float, two ALBEDO_TABLE runs: GGX, then Beckmann
    DevicePtr hairs;        // DeviceHair, indexed by DeviceMaterial::hair
    DevicePtr volumes;      // DeviceVolume, likewise
    DevicePtr toons;        // DeviceToon, likewise
    DevicePtr iridescences; // DeviceIridescence, indexed by DeviceMaterial::iridescence
    DevicePtr rainbows;     // rainbow::View, the rain fogs' tables (DeviceVolume::rainbow)
    unsigned volumeCount;
    unsigned rainbowCount;
    DevicePtr rainOverlays;  // rainbow::Overlay, the rain curtains drawn as overlays (form 'l'); rainOverlayCount of them
    unsigned rainOverlayCount;
    // Render booleans (booleans/sdf_booleans.h; Renderer::setBooleans): the cutters, their lists and each instance's role
    // (sdfb::Role, by instance id); 0 without cuts.
    DevicePtr cutters, cutterList, booleanRoles;
    // Rounded edges (rounding/round_core.h): the grids, each instance's grid (int, -1 none), the edges, cells and lists.
    DevicePtr roundGrids, roundInstanceGrid, roundEdges, roundCells, roundList, roundCorners;
    unsigned roundInstanceCount, roundGridCount;
    // Where two rounding meshes meet (rounding/round_blend.h): rnde::Blend each, its fields on the device, its two
    // surfaces instance ids; 0 without.
    DevicePtr roundBlends;
    unsigned roundBlendCount;
    unsigned booleanRoleCount;
    unsigned dielectrics;       // overlapping dielectrics: some material has a priority (DeviceMaterial::priority)

    // Latitude-longitude environment with a piecewise-constant sampling distribution.
    DevicePtr envPixels;        // float[4], envWidth * envHeight; what lights the scene
    DevicePtr envBackground;    // same layout; what the camera sees behind the scene
    DevicePtr envMarginal;      // float, envHeight + 1 (CDF over rows)
    DevicePtr envConditional;   // float, envHeight * (envWidth + 1) (CDF within each row)
    unsigned envWidth;
    unsigned envHeight;

    // Rows are the map's axes in world space; a world direction dotted with each gives the
    // direction the map is indexed by.
    float envRotation[9];
    float envBackgroundRotation[9];
    unsigned lightPick;     // sample one light per bounce, chosen by power, instead of all of them
    unsigned envPortal;     // the lighting environment reaches the scene only through portal lights
    // Environments seen by some kinds of rays and not others (Modo's Visible to Indirect Rays, Reflection Rays and
    // Refraction Rays; MoonRay's EnvLight visible_diffuse_*, visible_glossy_* and visible_mirror_*): with envSplit, what
    // reflections and refractions see are maps of their own, envPixels then being what diffuse light sees. Without it all
    // three are envPixels, as before. Same size as envPixels; reflections have their own sampling distribution.
    unsigned envSplit;
    DevicePtr envReflected, envThrough;
    DevicePtr envReflectedMarginal, envReflectedConditional;
    float envReflectedRotation[9];
    float envThroughRotation[9];
    // Material colours are worked out in Rec.709 and then taken to the working space by these rows.
    float workingMatrix[9];
    unsigned working;

    DevicePtr distantLights;    // DeviceDistantLight
    DevicePtr lights;           // DeviceLight
    DevicePtr lightFilters;     // DeviceFilter, indexed from DeviceLight::filterStart
    unsigned distantLightCount;
    unsigned lightCount;

    unsigned width;
    unsigned height;
    unsigned sample;        // index of the sample being added
    unsigned maxDepth;      // bounces after the camera ray
    unsigned maxDiffuseDepth;   // of those, how many may leave a diffuse lobe
    unsigned maxGlossyDepth;    // and how many a specular lobe
    unsigned maxSubsurface;     // how many times one path may scatter beneath a surface; after that, plain diffuse. MoonRay's max_subsurface_per_path
    unsigned maxVolumeDepth;    // how many times light may scatter in fog along one path; MoonRay's max_volume_depth
    unsigned opaqueShadows; // a surface that is partly absent casts a whole shadow all the same: MoonRay with its presence shadows off
    unsigned sampleClampDepth;  // how many rough things: MoonRay's sample_clamping_depth, 1 leaving alone what the camera sees directly
    float sampleClamp;      // largest value of one light sample once the path has scattered off enough rough things; 0 is unlimited
    // MoonRay's roughness_clamping_factor: after each bounce, the surfaces met further on (MATERIAL_ROUGHNESS_CLAMPED)
    // are at least as rough as the lobe bounced off (a diffuse one counting as 1) times this; 0 is off.
    float roughnessClamp;
    // MoonRay's volume_attenuation_factor, volume_contribution_factor and volume_phase_attenuation_factor.
    float volumeAttenuation, volumeContribution, volumePhaseAttenuation;
    unsigned presence;      // some material can be partly absent or is a fog's edge, so rays must run the any-hit test
    // A toon material lit by its smooth normals on a coarse mesh, not cut into steps along its faces: MoonRay patched
    // for it, under the same MOONRAY_MODO_TOON_TERMINATOR (tools/port_toon_terminator.py).
    unsigned toonTerminator;
    // Glass in alpha, as MoonRay patched (tools/port_glass_alpha.py, MOONRAY_MODO_GLASS_ALPHA): a camera path gone through
    // glossy or mirror transmission alone that leaves the scene takes its throughput out of the alpha, and the sky it
    // finds goes to the Environment background pass.
    unsigned glassAlpha;
    // Thin glass lets light through to its shadows, as MoonRay patched (tools/port_thin_glass_shadows.py,
    // MOONRAY_MODO_THIN_GLASS_SHADOWS): a shadow ray keeps a thin glass surface only as far as it does not let light
    // through, 1 - transmission x luminance(transmission colour) x (1 - metallic).
    unsigned thinGlassShadows;
    // Smooth glass past Total bounces, as MoonRay patched (tools/port_mirror_outside_total.py,
    // MOONRAY_MODO_MIRROR_OUTSIDE_TOTAL): a crossing of smooth or thin glass may go on past maxDepth, up to
    // maxMirrorDepth such crossings (MoonRay's max_mirror_depth). MoonLightIPR follows one way at each surface already.
    unsigned mirrorOutsideTotal, maxMirrorDepth;
    // The frame's noise (scene form 'g'), folded into each sample's draws as MoonRay seeds a frame from its number
    // (RenderContext getInitialSeed): an animation's frames have noise of their own.
    unsigned noiseSeed;
    unsigned renderPad;
    // What the camera reads each image at (the Texture Manager's On demand, moonlightipr_textures): in each slot the most
    // texels across the image that a camera ray's footprint asks for (1 / its share of the picture where it lands), a
    // slot for each image by its index, then one for each UDIM set; 0 where it is not read. Read back by the session.
    unsigned long long textureDemand;
    unsigned demandSlots, demandPad;

    unsigned long long traversable;

    float cameraOrigin[3];
    float cameraU[3];       // half-width of the image plane
    float cameraV[3];       // half-height of the image plane
    float cameraW[3];       // view direction to the image plane
    float lensRadius;       // 0 for a pinhole
    float focusDistance;    // along the view direction
    unsigned lensBlades;    // 0 for a disc
    float lensAngle;
    // A bokeh image (Camera::bokeh) as a table to draw lens points by: bokehSize + 1 sums over its rows (the last 1),
    // then for each row bokehSize + 1 sums across it; 0 for none.
    // Or, with lens set, a vintage lens (Renderer::setLens): the lenstrace::Lens of vintage/lens_trace.h that the kernels made
    // with ML_LENS trace glass by glass. It takes the image's place, having an iris of its own, and no field was added for it:
    // this struct's size is in every kernel's code, and the others were not to be compiled again for a camera they never see.
    DevicePtr bokeh;
    unsigned bokehSize;
    unsigned lens;
    unsigned cameraProjection;      // 0 perspective, 1 fisheye, 2 spherical, 3 orthographic
    float cameraProjectionValues[4];
    float cameraShift[2];           // a perspective camera's film offset, in halves of the picture across and up
    float focusTilt[2];             // a tilted lens's plane of focus: its normal is the view plus these much of right and up
    // A MoonRay camera item's clipping planes (form 'g'): camera rays find nothing nearer than cameraNear or farther than
    // cameraFar, measured along the view for a perspective camera, from the near plane for an orthographic one and along
    // the ray for the others; 0 and 0 clip nothing. And a DomeMaster3D camera's stereo eye: its signed offset across
    // (negative the left eye), which turns with the ray about the up axis, and the convergence (parallax) distance.
    float cameraNear, cameraFar;
    float domeOffset, domeParallax;
    // A SphericalCamera's Inside Out with an offset radius (scene form 'i'): with cameraInsideOut, each camera ray starts
    // cameraOffsetRadius out along its way and is turned back. A DomeMaster3D camera's interocular distance map:
    // separationSize x separationSize floats, top row first, scaling domeOffset where the pixel falls; 0 for none. And how
    // many ray termination lights there are (LIGHT_TERMINATOR), 0 sparing the check.
    float cameraOffsetRadius;
    unsigned cameraInsideOut;
    // 1 + the fog the camera stands in (its entry among the volumes), 0 for none: camera paths start inside it
    // (Renderer's updateCameraMedium).
    unsigned cameraMedium;
    DevicePtr separation;
    unsigned separationSize;
    unsigned terminators;
    unsigned region[4];    // the pixels to render: from column, from row, to column, to row; the rest are black
    unsigned draft;         // 0 none, 1 lines outside the region, 2 lines everywhere
    unsigned mixedVisibility;   // some instance is hidden from one kind of ray and not from another
    // The geometry AOVs, gathered beside the beauty while this is set: AOV_SLOTS float[4] per pixel, pixel after pixel,
    // slot by slot as AovSlot numbers them; 0 gathers none.
    DevicePtr aovs;
    // A light pass rendered in place of the beauty (AovPass); 0 the beauty.
    unsigned aovPass;
    unsigned aovPad;
    // The light passes, gathered beside the beauty from its own paths while the AOVs are: PASS_SLOTS float[4] per
    // pixel, pass after pass (diffuse, glossy, emission, background, then the shadow matte), each a running mean as the
    // beauty is; 0 none.
    DevicePtr passes;
    // For the motion vectors: each instance's transform as the shutter opens and as it closes (OptiX's 3x4 rows, twelve
    // then twelve floats an instance), or 0 where none moves; the moment of the shutter this sample is at (0 to 1); and
    // the camera as the shutter opens and closes: its origin, then cameraU, cameraV and cameraW as they are above.
    DevicePtr instanceMotion;
    float time;
    unsigned timePad;
    float cameraOpen[12];
    float cameraClose[12];
};

// MoonLightIPR's AOVs, for motion graphics. The light in four passes that add up to the beauty (fog's light before the
// first surface apart), each rendered in place of the beauty, as the first surface the camera sees decides: diffuse
// (with subsurface), glossy (with hair, mirror reflections and refraction), emission and the environment seen.
enum AovPass : unsigned { PASS_BEAUTY = 0, PASS_DIFFUSE = 1, PASS_GLOSSY = 2, PASS_EMISSION = 3, PASS_BACKGROUND = 4 };
// Gathered beside the light passes (LaunchParams::passes), from the same paths: a shadow matte, how much of the direct
// light at the camera's first surface its lights' samples found blocked, 0 lit to 1 in full shadow.
const unsigned PASS_SHADOW = 5, PASS_SLOTS = 5;
// And from what the camera sees first, gathered beside the beauty, all at once: its albedo, depth, shading normal,
// world position and alpha, each a running mean as the beauty is.
// And the motion vectors: how far, in pixels across and up, what the camera sees there moves from the shutter's opening
// to its closing, as MoonRay's motion vectors say it.
enum AovSlot : unsigned { AOV_ALBEDO = 0, AOV_DEPTH = 1, AOV_NORMAL = 2, AOV_POSITION = 3, AOV_ALPHA = 4, AOV_MOTION = 5,
                          AOV_SLOTS = 6 };

}
