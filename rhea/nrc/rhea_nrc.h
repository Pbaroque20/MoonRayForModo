// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Rhea's neural radiance cache (rhea/DESIGN.md 52, the plan's 2c): tiny-cuda-nn's fully fused MLP with a hash-grid input
// encoding, trained online from XPU2's path suffixes and queried at Rhea's first hits on glossy surfaces. Built with
// Visual C++ and nvcc into rhea_nrc.dll (rhea/nrc/CMakeLists.txt); this plain C interface is all that crosses into the
// XPU2 session (MinGW), loaded at run time: without the DLL, or on a card without tensor cores, Rhea renders as before.
//
// A sample's inputs, RHEA_NRC_INPUTS floats, each in [0, 1]:
//   0-2   the position, within the scene's bounds (rhea_nrc_bounds maps world positions there for the caller)
//   3-4   the direction towards the viewer, spherical (theta / pi, phi / 2pi)
//   5-6   the shading normal, spherical likewise
//   7     the roughness
//   8-10  the diffuse albedo
//   11-13 the specular albedo
// Its output, RHEA_NRC_OUTPUTS floats: the radiance leaving towards the viewer (the view-dependent, specular part where
// Rhea's store keeps the diffuse).
#ifndef RHEA_NRC_H
#define RHEA_NRC_H

#ifdef _WIN32
#ifdef RHEA_NRC_BUILD
#define RHEA_NRC_API __declspec(dllexport)
#else
#define RHEA_NRC_API __declspec(dllimport)
#endif
#else
#define RHEA_NRC_API __attribute__((visibility("default")))
#endif

#ifdef __cplusplus
extern "C" {
#endif

#define RHEA_NRC_VERSION 1
#define RHEA_NRC_INPUTS 14
#define RHEA_NRC_OUTPUTS 3

typedef struct RheaNrc RheaNrc;

// The interface's version (RHEA_NRC_VERSION): a session refuses a DLL of another.
RHEA_NRC_API int rhea_nrc_version(void);
// A network on the current CUDA device. config: tiny-cuda-nn's JSON (loss, optimizer, encoding, network), or null for
// Rhea's own (rhea_nrc_default_config). Null on failure, its reason in error (errorSize bytes, may be null).
RHEA_NRC_API RheaNrc* rhea_nrc_create(const char* config, char* error, int errorSize);
RHEA_NRC_API void rhea_nrc_destroy(RheaNrc* nrc);
// The JSON rhea_nrc_create uses for a null config.
RHEA_NRC_API const char* rhea_nrc_default_config(void);
// One training step on n samples (host arrays: n * RHEA_NRC_INPUTS inputs, n * RHEA_NRC_OUTPUTS targets). The batch is
// padded to the network's granularity by repeating samples. loss (may be null): the step's loss. 0 on failure.
RHEA_NRC_API int rhea_nrc_train(RheaNrc* nrc, const float* inputs, const float* targets, unsigned n, float* loss);
// The network's radiance for n samples (host arrays: n * RHEA_NRC_INPUTS in, n * RHEA_NRC_OUTPUTS out). 0 on failure.
RHEA_NRC_API int rhea_nrc_infer(RheaNrc* nrc, const float* inputs, float* outputs, unsigned n);
// Forgotten: the weights made afresh (a scene changed past what online training follows).
RHEA_NRC_API void rhea_nrc_reset(RheaNrc* nrc);
// Training steps taken since the network was made or reset.
RHEA_NRC_API unsigned long long rhea_nrc_steps(const RheaNrc* nrc);
// The last error (empty: none).
RHEA_NRC_API const char* rhea_nrc_error(const RheaNrc* nrc);

#ifdef __cplusplus
}
#endif

#endif
