# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
cmake_minimum_required(VERSION 3.23)
project(MoonLightIPR LANGUAGES CXX)
if(NOT WIN32 OR NOT MINGW)
  message(FATAL_ERROR "MoonLightIPR builds with the project's native Windows MinGW compiler")
endif()
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
get_filename_component(ROOT "${CMAKE_CURRENT_SOURCE_DIR}/.." ABSOLUTE)
set(CMAKE_RUNTIME_OUTPUT_DIRECTORY "${CMAKE_BINARY_DIR}/bin")
add_compile_definitions(NOMINMAX WIN32_LEAN_AND_MEAN)

# Same pinned CUDA runtime and OptiX headers as the XPU renderer build.
include("${ROOT}/native-port/cmake/WindowsXpu.cmake")
set(PYTHON_EXECUTABLE "${ROOT}/toolchain/msys64/ucrt64/bin/python.exe")

# Device code is compiled by NVRTC, so no host CUDA compiler is needed.
set(MOONLIGHTIPR_PTX "${CMAKE_BINARY_DIR}/shaders/MoonLightIPRKernel.ptx")
file(GLOB deviceHeaders CONFIGURE_DEPENDS src/device/*.h)
# OpenQMC, for the samples a path draws (src/device/qmc.h).
file(GLOB openqmcHeaders CONFIGURE_DEPENDS third_party/openqmc/include/oqmc/*.h third_party/nvrtc-std/*)
add_custom_command(OUTPUT "${MOONLIGHTIPR_PTX}"
  COMMAND "${PYTHON_EXECUTABLE}" "${ROOT}/tools/compile_moonlightipr_ptx.py"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/device/kernel.cu" "${MOONLIGHTIPR_PTX}" --openqmc
  # The kernel's headers outside src/device too (a change to one of them alone left the kernels as they were):
  DEPENDS src/device/kernel.cu ${deviceHeaders} ${openqmcHeaders} "${ROOT}/tools/compile_moonlightipr_ptx.py" "${ROOT}/native-port/maps/ModoProcedural/modo_patterns.h"
          "${ROOT}/rainbow/rain_overlay.h" "${ROOT}/booleans/sdf_booleans.h" "${ROOT}/rounding/round_core.h"
  VERBATIM)
add_custom_target(moonlightipr_ptx DEPENDS "${MOONLIGHTIPR_PTX}")

# The compositor's device program: precise arithmetic, so that it matches the processor (composite/ops.h).
set(COMPOSITE_PTX "${CMAKE_BINARY_DIR}/shaders/MoonLightIPRComposite.ptx")
add_custom_command(OUTPUT "${COMPOSITE_PTX}"
  COMMAND "${PYTHON_EXECUTABLE}" "${ROOT}/tools/compile_moonlightipr_ptx.py"
    "${CMAKE_CURRENT_SOURCE_DIR}/composite/kernel.cu" "${COMPOSITE_PTX}" --precise
  DEPENDS composite/kernel.cu composite/ops.h "${ROOT}/tools/compile_moonlightipr_ptx.py"
  VERBATIM)
add_custom_target(composite_ptx DEPENDS "${COMPOSITE_PTX}")

# Textures made ready for the card (src/texture_prep.cpp): ISPC Texture Compressor, its kernels compiled beforehand by
# build_moonlightipr.py into MOONLIGHTIPR_TEXCOMP.
set(MOONLIGHTIPR_TEXCOMP "${CMAKE_BINARY_DIR}/texcomp" CACHE PATH "ISPC Texture Compressor's kernel objects and header")
set(TEXCOMP_SOURCE "${ROOT}/upstream/ISPCTextureCompressor/ispc_texcomp")
file(GLOB texcompObjects "${MOONLIGHTIPR_TEXCOMP}/kernel*.o")
if(NOT texcompObjects)
  message(FATAL_ERROR "No ISPC Texture Compressor kernels in ${MOONLIGHTIPR_TEXCOMP}: build with tools/build_moonlightipr.py")
endif()
# What is done with a picture between the renderer and the screen (src/picture/picture.cu), precise as the compositor's, and held by the
# library itself (src/card_picture.h).
set(PICTURE_PTX "${CMAKE_BINARY_DIR}/shaders/picture/MoonLightIPRPicture.ptx")
set(PICTURE_HEADER "${CMAKE_BINARY_DIR}/generated/card_picture_ptx.h")
add_custom_command(OUTPUT "${PICTURE_HEADER}"
  COMMAND "${PYTHON_EXECUTABLE}" "${ROOT}/tools/compile_moonlightipr_ptx.py"
    "${CMAKE_CURRENT_SOURCE_DIR}/src/picture/picture.cu" "${PICTURE_PTX}" --precise
  COMMAND "${PYTHON_EXECUTABLE}" "${ROOT}/tools/embed_text.py" "${PICTURE_PTX}" "${PICTURE_HEADER}" CardPicturePtx
  DEPENDS src/picture/picture.cu "${ROOT}/tools/compile_moonlightipr_ptx.py" "${ROOT}/tools/embed_text.py"
  VERBATIM)
add_custom_target(picture_ptx DEPENDS "${PICTURE_HEADER}")

add_library(moonlightipr STATIC src/renderer.cpp src/texture_prep.cpp src/texcomp.cpp ${texcompObjects})
set_source_files_properties(${texcompObjects} PROPERTIES EXTERNAL_OBJECT TRUE GENERATED TRUE)
set_source_files_properties(src/texcomp.cpp PROPERTIES INCLUDE_DIRECTORIES "${MOONLIGHTIPR_TEXCOMP};${TEXCOMP_SOURCE}")
set_source_files_properties(src/texture_prep.cpp PROPERTIES INCLUDE_DIRECTORIES "${TEXCOMP_SOURCE}")
target_include_directories(moonlightipr PUBLIC include PRIVATE src "${CMAKE_BINARY_DIR}/generated")
target_link_libraries(moonlightipr PRIVATE CUDA::cudart OptiX::OptiX)
add_dependencies(moonlightipr moonlightipr_ptx picture_ptx)

add_executable(moonlightipr_probe probe/moonlightipr_probe.cpp)
target_link_libraries(moonlightipr_probe PRIVATE moonlightipr)
target_link_options(moonlightipr_probe PRIVATE -static-libgcc -static-libstdc++)

# Where a moving transform stands between the shutter's ends (src/transform_blend.h), checked on its own.
add_executable(transform_blend_test probe/transform_blend_test.cpp)
target_link_options(transform_blend_test PRIVATE -static -static-libgcc -static-libstdc++)

# Publishes frames through the same shared-memory mailbox as the MoonRay session, and through a dwVintageFilter's film
# (native-port/modo_film_image.h), its kernels compiled beforehand by build_moonlightipr.py into MOONLIGHTIPR_FILM.
set(MOONLIGHTIPR_FILM "${CMAKE_BINARY_DIR}/film" CACHE PATH "A dwVintageFilter's film: its kernel objects and header")
file(GLOB filmObjects "${MOONLIGHTIPR_FILM}/film_picture*.o")
if(NOT filmObjects)
  message(FATAL_ERROR "No film kernels in ${MOONLIGHTIPR_FILM}: build with tools/build_moonlightipr.py")
endif()
set_source_files_properties(${filmObjects} PROPERTIES EXTERNAL_OBJECT TRUE GENERATED TRUE)
add_executable(moonlightipr_session session/moonlightipr_session.cpp session/scene_loader.cpp session/subdivide.cpp ${filmObjects})
target_include_directories(moonlightipr_session PRIVATE "${ROOT}/native-port" "${MOONLIGHTIPR_FILM}")
target_link_libraries(moonlightipr_session PRIVATE moonlightipr)
target_link_options(moonlightipr_session PRIVATE -static -static-libgcc -static-libstdc++)

# The scene compositor: the same steps on the graphics card or the processor.
add_executable(modo_composite composite/composite.cpp)
# The display's table four channels at a time (session/display_lut.h). Every processor Modo runs on has these instructions.
target_compile_options(modo_composite PRIVATE -msse4.1)
target_link_libraries(modo_composite PRIVATE CUDA::cudart)
target_link_options(modo_composite PRIVATE -static -static-libgcc -static-libstdc++)
add_dependencies(modo_composite composite_ptx)
