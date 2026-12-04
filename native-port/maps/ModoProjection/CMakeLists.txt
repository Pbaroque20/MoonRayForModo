# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
include(MoonrayDso)
moonray_ispc_dso(ModoProjectionMap
    DEPENDENCIES Moonray::rendering_shading Moonray::shading_ispc
                 SceneRdl2::render_util SceneRdl2::scene_rdl2)
target_link_libraries(ModoProjectionMap PRIVATE ispc_runtime)
target_link_libraries(ModoProjectionMap_proxy PRIVATE ispc_runtime)
