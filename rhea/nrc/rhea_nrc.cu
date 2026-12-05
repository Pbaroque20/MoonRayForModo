// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// rhea_nrc.dll (rhea_nrc.h): tiny-cuda-nn (BSD-3, NVlabs) behind a plain C interface. Host arrays in and out for now:
// a few megabytes a frame, copied on one stream of its own; the session's driver-API context and tiny-cuda-nn's runtime
// one never share pointers.
#define RHEA_NRC_BUILD
#include "rhea_nrc.h"

#include <tiny-cuda-nn/common.h>
#include <tiny-cuda-nn/config.h>

#include <cstring>
#include <exception>
#include <string>

#include <tiny-cuda-nn/rtc_kernel.h>

using tcnn::GPUMatrix;
using tcnn::json;

// Built without runtime compilation (build_nrc.ps1: TCNN_BUILD_WITH_RTC=OFF, so no NVRTC to ship): tiny-cuda-nn's
// stubs for that case (src/rtc_kernel.cu) leave out CudaRtcKernel::set, which its headers still name. Never reached:
// supports_jit_fusion is false, so no such kernel is made.
void tcnn::CudaRtcKernel::set(CUfunction_attribute, int) {
    throw std::runtime_error{"rhea_nrc.dll is built without runtime compilation"};
}

namespace {
// The NRC paper's choices (Mueller et al. 2021), smaller: the position through a multiresolution hash grid, the two
// directions and the roughness one-blob encoded, the albedos as they are; a 64-wide MLP of 4 hidden layers, trained
// with Adam under an exponential moving average of its weights, on luminance-relative L2 (high-dynamic-range targets).
const char* kDefault = R"({
  "loss": {"otype": "RelativeL2Luminance"},
  "optimizer": {"otype": "EMA", "decay": 0.99,
                "nested": {"otype": "Adam", "learning_rate": 1e-2, "beta1": 0.9, "beta2": 0.99, "epsilon": 1e-8, "l2_reg": 1e-6}},
  "encoding": {"otype": "Composite", "nested": [
    {"n_dims_to_encode": 3, "otype": "HashGrid", "n_levels": 16, "n_features_per_level": 2, "log2_hashmap_size": 19,
     "base_resolution": 16, "per_level_scale": 2.0},
    {"n_dims_to_encode": 5, "otype": "OneBlob", "n_bins": 4},
    {"otype": "Identity"}]},
  "network": {"otype": "FullyFusedMLP", "activation": "ReLU", "output_activation": "None", "n_neurons": 64, "n_hidden_layers": 4}
})";

uint32_t padded(unsigned n) {
    const uint32_t g = tcnn::BATCH_SIZE_GRANULARITY;
    return (uint32_t(n) + g - 1) / g * g;
}

void say(char* error, int size, const std::string& what) {
    if (!error || size <= 0) return;
    std::strncpy(error, what.c_str(), size_t(size) - 1);
    error[size - 1] = 0;
}
}  // namespace

struct RheaNrc {
    tcnn::TrainableModel model;
    cudaStream_t stream = nullptr;
    unsigned long long steps = 0;
    std::string error;
    // Column-major batches (one sample a column), as tiny-cuda-nn takes them; grown as needed.
    GPUMatrix<float> in{RHEA_NRC_INPUTS, 0}, target{RHEA_NRC_OUTPUTS, 0}, out{RHEA_NRC_OUTPUTS, 0};

    // Host samples (n of width w) into a device matrix of the padded size, the last columns repeating the first.
    static void upload(GPUMatrix<float>& m, const float* host, unsigned n, uint32_t cols, uint32_t w, cudaStream_t s) {
        if (m.n() != cols) m = GPUMatrix<float>(w, cols);
        uint32_t done = 0;
        while (done < cols) {
            const uint32_t take = std::min<uint32_t>(n, cols - done);
            CUDA_CHECK_THROW(cudaMemcpyAsync(m.data() + size_t(done) * w, host, size_t(take) * w * sizeof(float), cudaMemcpyHostToDevice, s));
            done += take;
        }
    }
};

extern "C" {

int rhea_nrc_version(void) { return RHEA_NRC_VERSION; }

const char* rhea_nrc_default_config(void) { return kDefault; }

RheaNrc* rhea_nrc_create(const char* config, char* error, int errorSize) {
    try {
        int major = 0;
        CUDA_CHECK_THROW(cudaDeviceGetAttribute(&major, cudaDevAttrComputeCapabilityMajor, tcnn::cuda_device()));
        if (major < 7) {  // tensor cores: RTX 20 (Turing, 7.5) and up; the fully fused MLP needs them
            say(error, errorSize, "the graphics card has no tensor cores (compute capability below 7)");
            return nullptr;
        }
        auto* nrc = new RheaNrc;
        CUDA_CHECK_THROW(cudaStreamCreate(&nrc->stream));
        nrc->model = tcnn::create_from_config(RHEA_NRC_INPUTS, RHEA_NRC_OUTPUTS, json::parse(config ? config : kDefault));
        return nrc;
    } catch (const std::exception& e) {
        say(error, errorSize, e.what());
        return nullptr;
    }
}

void rhea_nrc_destroy(RheaNrc* nrc) {
    if (!nrc) return;
    try {
        if (nrc->stream) cudaStreamSynchronize(nrc->stream);
        nrc->model = {};
        nrc->in = GPUMatrix<float>(), nrc->target = GPUMatrix<float>(), nrc->out = GPUMatrix<float>();
        if (nrc->stream) cudaStreamDestroy(nrc->stream);
    } catch (...) {
    }
    delete nrc;
}

int rhea_nrc_train(RheaNrc* nrc, const float* inputs, const float* targets, unsigned n, float* loss) {
    if (!nrc || !inputs || !targets || !n) return 0;
    try {
        const uint32_t cols = padded(n);
        RheaNrc::upload(nrc->in, inputs, n, cols, RHEA_NRC_INPUTS, nrc->stream);
        RheaNrc::upload(nrc->target, targets, n, cols, RHEA_NRC_OUTPUTS, nrc->stream);
        auto ctx = nrc->model.trainer->training_step(nrc->stream, nrc->in, nrc->target);
        if (loss) *loss = nrc->model.trainer->loss(nrc->stream, *ctx);
        ++nrc->steps;
        nrc->error.clear();
        return 1;
    } catch (const std::exception& e) {
        nrc->error = e.what();
        return 0;
    }
}

int rhea_nrc_infer(RheaNrc* nrc, const float* inputs, float* outputs, unsigned n) {
    if (!nrc || !inputs || !outputs || !n) return 0;
    try {
        const uint32_t cols = padded(n);
        RheaNrc::upload(nrc->in, inputs, n, cols, RHEA_NRC_INPUTS, nrc->stream);
        if (nrc->out.n() != cols) nrc->out = GPUMatrix<float>(RHEA_NRC_OUTPUTS, cols);
        nrc->model.network->inference(nrc->stream, nrc->in, nrc->out);
        CUDA_CHECK_THROW(cudaMemcpyAsync(outputs, nrc->out.data(), size_t(n) * RHEA_NRC_OUTPUTS * sizeof(float), cudaMemcpyDeviceToHost, nrc->stream));
        CUDA_CHECK_THROW(cudaStreamSynchronize(nrc->stream));
        nrc->error.clear();
        return 1;
    } catch (const std::exception& e) {
        nrc->error = e.what();
        return 0;
    }
}

void rhea_nrc_reset(RheaNrc* nrc) {
    if (!nrc) return;
    try {
        nrc->model.trainer->initialize_params();
        nrc->steps = 0;
    } catch (const std::exception& e) {
        nrc->error = e.what();
    }
}

unsigned long long rhea_nrc_steps(const RheaNrc* nrc) { return nrc ? nrc->steps : 0; }

const char* rhea_nrc_error(const RheaNrc* nrc) { return nrc ? nrc->error.c_str() : "no network"; }

}  // extern "C"
