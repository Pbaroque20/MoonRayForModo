# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
# dwVintageFilter's DSO: the film filter (vintage/VintageFilter.cc and .ispc), made as moonray_ispc_dso makes a display
# filter (cmake_modules MoonrayDso.cmake) but with its attributes from vintage/VintageAttributes.cc (vintage/generate.py,
# from film.py) in place of a JSON file: it hands its parameters to ISPC in a struct of its own, with no attribute
# accessors there.
include(MoonrayDso)
set(vintage_filter_deps Moonray::rendering_displayfilter SceneRdl2::common_math SceneRdl2::scene_rdl2)

add_library(VintageFilter_objlib OBJECT "${ROOT}/vintage/VintageFilter.ispc")
set_target_properties(VintageFilter_objlib PROPERTIES
    ISPC_HEADER_SUFFIX _ispc_stubs.h
    ISPC_HEADER_DIRECTORY "${CMAKE_CURRENT_BINARY_DIR}"
    ISPC_INSTRUCTION_SETS "${GLOBAL_ISPC_INSTRUCTION_SETS}"
    LINKER_LANGUAGE CXX)
target_link_libraries(VintageFilter_objlib PRIVATE ${vintage_filter_deps})
Moonray_dso_ispc_compile_options(VintageFilter_objlib)

add_library(VintageFilter SHARED "${ROOT}/vintage/VintageFilter.cc" $<TARGET_OBJECTS:VintageFilter_objlib>)
set_target_properties(VintageFilter PROPERTIES PREFIX "" SUFFIX ".so")
target_include_directories(VintageFilter PRIVATE "${ROOT}/vintage" "${CMAKE_CURRENT_BINARY_DIR}")
target_link_libraries(VintageFilter PUBLIC ${vintage_filter_deps})
target_link_libraries(VintageFilter PRIVATE ispc_runtime)
add_dependencies(VintageFilter VintageFilter_objlib)
Moonray_dso_cxx_compile_definitions(VintageFilter)
Moonray_dso_cxx_compile_features(VintageFilter)
Moonray_dso_cxx_compile_options(VintageFilter)
Moonray_dso_link_options(VintageFilter)

add_library(VintageFilter_proxy SHARED "${ROOT}/vintage/VintageAttributes.cc")
set_target_properties(VintageFilter_proxy PROPERTIES
    PREFIX "" OUTPUT_NAME VintageFilter ARCHIVE_OUTPUT_NAME VintageFilter_proxy SUFFIX ".so.proxy")
target_compile_features(VintageFilter_proxy PRIVATE cxx_std_17)
target_link_libraries(VintageFilter_proxy PUBLIC SceneRdl2::scene_rdl2)
target_link_libraries(VintageFilter_proxy PRIVATE ispc_runtime)
Moonray_dso_cxx_compile_options(VintageFilter_proxy)
Moonray_dso_link_options(VintageFilter_proxy)

# Into rdl2dso/ with the other DSOs, as moonray_ispc_dso stages them.
add_dependencies(VintageFilter VintageFilter_proxy)
add_custom_command(TARGET VintageFilter POST_BUILD
    COMMAND ${CMAKE_COMMAND} -E make_directory ${CMAKE_BINARY_DIR}/rdl2dso
    COMMAND ${CMAKE_COMMAND} -E ${MOONRAY_DSO_STAGE_COMMAND} $<TARGET_FILE:VintageFilter> ${CMAKE_BINARY_DIR}/rdl2dso/$<TARGET_FILE_NAME:VintageFilter>
    COMMAND ${CMAKE_COMMAND} -E ${MOONRAY_DSO_STAGE_COMMAND} $<TARGET_FILE:VintageFilter_proxy> ${CMAKE_BINARY_DIR}/rdl2dso/$<TARGET_FILE_NAME:VintageFilter_proxy>
    COMMENT "Staging VintageFilter"
    VERBATIM)
