# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
include(MoonrayDso)
moonray_dso_simple(RainVolume
    DEPENDENCIES Moonray::rendering_shading SceneRdl2::scene_rdl2)
target_include_directories(RainVolume PRIVATE "${ROOT}/rainbow" "${ROOT}/native-port")
target_include_directories(RainVolume_proxy PRIVATE "${ROOT}/rainbow" "${ROOT}/native-port")
target_link_libraries(RainVolume PRIVATE ispc_runtime)
target_link_libraries(RainVolume_proxy PRIVATE ispc_runtime)
