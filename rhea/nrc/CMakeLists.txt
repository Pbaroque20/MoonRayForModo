# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
# rhea_nrc.dll: tiny-cuda-nn behind rhea_nrc.h. Visual C++ and nvcc (CUDA 12.8); tiny-cuda-nn's source given as
# TCNN_SOURCE (downloads/nrc/tiny-cuda-nn, not in the repository). rhea/nrc/build_nrc.py runs this.
cmake_minimum_required(VERSION 3.24)
project(rhea_nrc LANGUAGES CXX CUDA)

set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CUDA_STANDARD 17)
if(NOT DEFINED TCNN_SOURCE)
  message(FATAL_ERROR "TCNN_SOURCE: tiny-cuda-nn's source folder")
endif()

# The C++ runtime linked in everywhere (tiny-cuda-nn too), so the DLL needs nothing beside it but the driver.
set(CMAKE_MSVC_RUNTIME_LIBRARY "MultiThreaded")
set(TCNN_BUILD_BENCHMARK OFF CACHE BOOL "" FORCE)
set(TCNN_BUILD_EXAMPLES OFF CACHE BOOL "" FORCE)
set(TCNN_BUILD_TESTS OFF CACHE BOOL "" FORCE)
add_subdirectory(${TCNN_SOURCE} tiny-cuda-nn)

add_library(rhea_nrc SHARED rhea_nrc.cu)
target_link_libraries(rhea_nrc PRIVATE tiny-cuda-nn)
target_compile_definitions(rhea_nrc PRIVATE ${TCNN_DEFINITIONS})
set_target_properties(rhea_nrc PROPERTIES CUDA_RUNTIME_LIBRARY Static)
