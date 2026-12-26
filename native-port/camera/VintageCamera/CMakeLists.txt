# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
# dwVintageCamera's DSO: OpenMoonRay's PerspectiveCamera DSO with the vintage primes' settings (VintageCamera.cc and
# attributes.cc are made by vintage/generate.py; vintage_profiles.h is the primes' table).
include(MoonrayDso)
moonray_dso_simple(VintageCamera DEPENDENCIES SceneRdl2::scene_rdl2)
target_include_directories(VintageCamera PRIVATE "${ROOT}/vintage")
target_include_directories(VintageCamera_proxy PRIVATE "${ROOT}/vintage")
target_link_libraries(VintageCamera PRIVATE ispc_runtime)
target_link_libraries(VintageCamera_proxy PRIVATE ispc_runtime)
