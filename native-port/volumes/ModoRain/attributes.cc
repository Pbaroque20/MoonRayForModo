// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar

#include <scene_rdl2/scene/rdl2/rdl2.h>

RDL2_DSO_ATTR_DECLARE
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Float>  attrRainRate;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Float>  attrDensity;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Float>  attrExtinction;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Float>  attrDropRadius;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Float>  attrDropSpread;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::String> attrRainbowTable;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Float>  attrFallbackAnisotropy;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Int>    attrRainbowBands;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Bool>   attrInfiniteDepth;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Bool>   attrHideDrops;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Float>  attrFeather;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::FloatVector> attrCurtainToLocal;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Vec3f>  attrCurtainHalf;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Vec3f>  attrSunDirection;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Rgb>    attrSunIrradiance;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Float>  attrEdgeDropRadius;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Float>  attrCoreDropRadius;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::String> attrCloudDepthFile;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Float>  attrCoreDepth;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::String> attrHaloMaps;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Float>  attrHaloPlates;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Float>  attrHaloColumns;
    scene_rdl2::rdl2::AttributeKey<scene_rdl2::rdl2::Float>  attrHaloWobble;

RDL2_DSO_ATTR_DEFINE(scene_rdl2::rdl2::VolumeShader)

    attrRainRate = sceneClass.declareAttribute<scene_rdl2::rdl2::Float>("rain_rate", 5.0f);
    sceneClass.setMetadata(attrRainRate, "comment",
        "How hard it rains, in millimetres an hour (1 light, 5 moderate, 25 heavy): the drops' sizes and how many there "
        "are, as rain has them (Marshall and Palmer), give the extinction and the bow. 0: by extinction, drop_radius "
        "and drop_spread instead. Scene units are metres.");
    attrDensity = sceneClass.declareAttribute<scene_rdl2::rdl2::Float>("density", 1.0f);
    sceneClass.setMetadata(attrDensity, "comment",
        "A multiplier on how many drops there are (1: as the rain rate has it).");
    attrExtinction = sceneClass.declareAttribute<scene_rdl2::rdl2::Float>("extinction", 0.001f);
    sceneClass.setMetadata(attrExtinction, "comment",
        "With rain_rate 0: how much of the light passing through the rain its drops take, per unit of distance (each light, colour "
        "alike): the drops' cross-section times how many there are. Meteorological visibility V is about 3.9 / V.");
    attrDropRadius = sceneClass.declareAttribute<scene_rdl2::rdl2::Float>("drop_radius", 0.5f);
    sceneClass.setMetadata(attrDropRadius, "comment",
        "With rain_rate 0: the drops' mean radius, in millimetres (0.001 to 1). Large drops give a bright bow of pure colours; small "
        "ones a wider, paler bow, and fog's drops a white fogbow. Cloud and fog droplets (0.002 to 0.025) also show a glory, coloured "
        "rings about the point opposite the sun (around the camera's shadow on the fog), and a corona, coloured rings about the sun "
        "seen through them.");
    attrDropSpread = sceneClass.declareAttribute<scene_rdl2::rdl2::Float>("drop_spread", 0.3f);
    sceneClass.setMetadata(attrDropSpread, "comment",
        "With rain_rate 0: how much the drops' sizes vary (the deviation of their natural logarithm): 0 for drops all alike, which "
        "shows the fainter bows inside the first (supernumerary bows); real rain is about 0.3.");
    attrRainbowTable = sceneClass.declareAttribute<scene_rdl2::rdl2::String>("rainbow_table", "");
    sceneClass.setMetadata(attrRainbowTable, "comment",
        "The drops' scattering, worked out by Mie theory (rainbow/mie_tables.cpp): rainbow_phase.bin. Without it "
        "the rain scatters by fallback_anisotropy.");
    attrFallbackAnisotropy = sceneClass.declareAttribute<scene_rdl2::rdl2::Float>("fallback_anisotropy", 0.85f);
    sceneClass.setMetadata(attrFallbackAnisotropy, "comment",
        "How forward the rain scatters where it shows no rainbow (MOONRAY_MODO_RAINBOW=0 or no table): MoonRay's "
        "own Henyey-Greenstein phase.");

    attrRainbowBands = sceneClass.declareAttribute<scene_rdl2::rdl2::Int>("rainbow_bands", 0, scene_rdl2::rdl2::FLAGS_ENUMERABLE);
    sceneClass.setEnumValue(attrRainbowBands, 0, "both");
    sceneClass.setEnumValue(attrRainbowBands, 1, "lower only");
    sceneClass.setEnumValue(attrRainbowBands, 2, "higher only");
    sceneClass.setMetadata(attrRainbowBands, "label", "rainbow bands");
    sceneClass.setMetadata(attrRainbowBands, "comment",
        "Which bows the rain shows: both; the lower (the primary, inner and brighter, with the brighter sky inside it) only; "
        "or the higher (the secondary, outer, its colours reversed) only. The other's light is taken out of the rain "
        "(rainbow/rainbow_phase.h Mixer::bands).");

    attrInfiniteDepth = sceneClass.declareAttribute<scene_rdl2::rdl2::Bool>("infinite_depth", false);
    sceneClass.setMetadata(attrInfiniteDepth, "label", "infinite depth");
    sceneClass.setMetadata(attrInfiniteDepth, "comment",
        "The curtain has no back: its rainbow shows as an endless curtain's would, whatever its depth, like part of the "
        "environment. The rain then neither dims nor hazes what is behind it (rainbow/rain_overlay.h).");
    attrHideDrops = sceneClass.declareAttribute<scene_rdl2::rdl2::Bool>("hide_drops", false);
    sceneClass.setMetadata(attrHideDrops, "label", "hide drops");
    sceneClass.setMetadata(attrHideDrops, "comment",
        "The raindrops unseen: only the bows' colours show, with no haze, no white light inside the bow, and nothing "
        "behind dimmed.");
    attrFeather = sceneClass.declareAttribute<scene_rdl2::rdl2::Float>("feather", 0.0f);
    sceneClass.setMetadata(attrFeather, "comment",
        "How softly the rain fades out toward the curtain's sides, top and bottom: the fade's share of the curtain's half "
        "width and half height (0: hard edges, 1: from the middle).");
    attrCurtainToLocal = sceneClass.declareAttribute<scene_rdl2::rdl2::FloatVector>("curtain_to_local", {});
    sceneClass.setMetadata(attrCurtainToLocal, "comment",
        "Set by the plugin: render space to the curtain's own, 12 numbers (3x4 rows), for the feathering and the overlay.");
    attrCurtainHalf = sceneClass.declareAttribute<scene_rdl2::rdl2::Vec3f>("curtain_half", scene_rdl2::rdl2::Vec3f(1.0f, 1.0f, 1.0f));
    sceneClass.setMetadata(attrCurtainHalf, "comment", "Set by the plugin: the curtain box's half sizes in its own space.");
    attrSunDirection = sceneClass.declareAttribute<scene_rdl2::rdl2::Vec3f>("sun_direction", scene_rdl2::rdl2::Vec3f(0.0f, 1.0f, 0.0f));
    sceneClass.setMetadata(attrSunDirection, "comment", "Set by the plugin: toward the rain's sun (render space), for the overlay.");
    attrSunIrradiance = sceneClass.declareAttribute<scene_rdl2::rdl2::Rgb>("sun_irradiance", scene_rdl2::rdl2::Rgb(0.0f));
    sceneClass.setMetadata(attrSunIrradiance, "comment", "Set by the plugin: the rain's sun's irradiance, for the overlay.");

    attrEdgeDropRadius = sceneClass.declareAttribute<scene_rdl2::rdl2::Float>("edge_drop_radius", 0.0f);
    sceneClass.setMetadata(attrEdgeDropRadius, "label", "edge drop radius");
    sceneClass.setMetadata(attrEdgeDropRadius, "comment",
        "An iridescent cloud: its droplets' radius at its thin edges, in millimetres (0.001 to 0.025; 0: every droplet "
        "drop_radius, as rain and fog). The droplets grow with depth into the cloud to core_drop_radius at core_depth, "
        "so the corona's colours change across the cloud: pastel pinks and greens where it is thin, near the sun. On a "
        "VdbGeometry's density, with cloud_depth_file.");
    attrCoreDropRadius = sceneClass.declareAttribute<scene_rdl2::rdl2::Float>("core_drop_radius", 0.012f);
    sceneClass.setMetadata(attrCoreDropRadius, "label", "core drop radius");
    sceneClass.setMetadata(attrCoreDropRadius, "comment",
        "With edge_drop_radius: the droplets' radius core_depth or more into the cloud, in millimetres.");
    attrCloudDepthFile = sceneClass.declareAttribute<scene_rdl2::rdl2::String>("cloud_depth_file", "");
    sceneClass.setMetadata(attrCloudDepthFile, "label", "cloud depth file");
    sceneClass.setMetadata(attrCloudDepthFile, "comment",
        "With edge_drop_radius, set by the plugin: the cloud's depth (rainbow/cloud_depth.h), a block of each place's "
        "distance from the cloud's outside (MLV1, as modo_vdb_grid writes), whose unit cube curtain_to_local takes points to.");
    attrCoreDepth = sceneClass.declareAttribute<scene_rdl2::rdl2::Float>("core_depth", 1.0f);
    sceneClass.setMetadata(attrCoreDepth, "label", "core depth");
    sceneClass.setMetadata(attrCoreDepth, "comment",
        "With edge_drop_radius: how deep into the cloud its droplets reach core_drop_radius, in the depth file's units.");
    sceneClass.setGroup("Cloud", attrEdgeDropRadius);
    sceneClass.setGroup("Cloud", attrCoreDropRadius);
    sceneClass.setGroup("Cloud", attrCloudDepthFile);
    sceneClass.setGroup("Cloud", attrCoreDepth);
    // Oriented ice crystals (dwIceCloud's Crystal Orientation, the user 2026-12-16: sundogs, the circumzenithal arc,
    // tangent arcs): their maps for the sun's height (rainbow/halo_maps.cpp) mixed into the table's phase for the sun's
    // light, by the shares of the crystals settled level.
    attrHaloMaps = sceneClass.declareAttribute<scene_rdl2::rdl2::String>("halo_maps", "");
    sceneClass.setMetadata(attrHaloMaps, "label", "halo maps");
    sceneClass.setMetadata(attrHaloMaps, "comment", "Oriented ice crystals' maps (HALOMAP1, rainbow/halo_maps.cpp). Set by the plugin.");
    attrHaloPlates = sceneClass.declareAttribute<scene_rdl2::rdl2::Float>("halo_plates", 0.0f);
    sceneClass.setMetadata(attrHaloPlates, "label", "halo plates");
    sceneClass.setMetadata(attrHaloPlates, "comment", "The share of the crystals that are plates settled level: sundogs, the circumzenithal arc.");
    attrHaloColumns = sceneClass.declareAttribute<scene_rdl2::rdl2::Float>("halo_columns", 0.0f);
    sceneClass.setMetadata(attrHaloColumns, "label", "halo columns");
    sceneClass.setMetadata(attrHaloColumns, "comment", "The share of the crystals that are columns settled level: tangent arcs.");
    attrHaloWobble = sceneClass.declareAttribute<scene_rdl2::rdl2::Float>("halo_wobble", 2.0f);
    sceneClass.setMetadata(attrHaloWobble, "label", "halo wobble");
    sceneClass.setMetadata(attrHaloWobble, "comment", "How far the settled crystals tilt from level, in degrees.");
    sceneClass.setGroup("Ice", attrHaloMaps);
    sceneClass.setGroup("Ice", attrHaloPlates);
    sceneClass.setGroup("Ice", attrHaloColumns);
    sceneClass.setGroup("Ice", attrHaloWobble);

    sceneClass.setGroup("Rain", attrInfiniteDepth);
    sceneClass.setGroup("Rain", attrHideDrops);
    sceneClass.setGroup("Rain", attrFeather);
    sceneClass.setGroup("Curtain", attrCurtainToLocal);
    sceneClass.setGroup("Curtain", attrCurtainHalf);
    sceneClass.setGroup("Curtain", attrSunDirection);
    sceneClass.setGroup("Curtain", attrSunIrradiance);
    sceneClass.setGroup("Rain", attrRainRate);
    sceneClass.setGroup("Rain", attrDensity);
    sceneClass.setGroup("Rain", attrExtinction);
    sceneClass.setGroup("Rain", attrDropRadius);
    sceneClass.setGroup("Rain", attrDropSpread);
    sceneClass.setGroup("Rain", attrRainbowTable);
    sceneClass.setGroup("Rain", attrFallbackAnisotropy);
    sceneClass.setGroup("Rain", attrRainbowBands);

RDL2_DSO_ATTR_END
