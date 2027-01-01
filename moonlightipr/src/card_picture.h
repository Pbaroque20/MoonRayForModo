#pragma once
// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 Raphael Tobar. MoonLightIPR is not affiliated with DreamWorks Animation; see moonlightipr/NOTICE.md.
// The arithmetic of a picture between the renderer and the screen (dividing the light from the colour for the denoiser and back, the
// display's table, how noisy each square is) as a small program of the graphics card's own (picture/picture.cu), beside the renderer's
// kernel. It is part of this program (card_picture_ptx.h, made as it is built), so that the two are never of different versions, and the
// driver compiles it in a moment. Where the card will not have it, the processor does the same work, as it always did.
#include "card_picture_ptx.h"

#include <cuda_runtime.h>

#include <cstdlib>
#include <iostream>

namespace moonlightipr {

class CardPicture {
public:
    // (The last four are no picture's: the surface of a mesh that something bends, and the strands on it, Renderer::poseMesh.)
    enum Step { Light, Parted, Spread, Back, Threes, Cells, Drawn, Noise, Flow, PosedRound, PosedFaces, PosedFacing, PosedStrands, PosedLift, Steps };

    CardPicture() = default;
    CardPicture(const CardPicture&) = delete;
    CardPicture& operator=(const CardPicture&) = delete;
    ~CardPicture() {
        if (library_) cudaLibraryUnload(library_);
    }

    // Whether the card does it: its program loaded, the first time this is asked. MOONLIGHTIPR_PICTURES_HOST=1: the processor.
    bool ready() {
        if (tried_) return library_ != nullptr;
        tried_ = true;
        const char* host = std::getenv("MOONLIGHTIPR_PICTURES_HOST");
        if (host && host[0] == '1') return false;
        static const char* const names[Steps] = {"pictureLight", "pictureParted", "pictureSpread", "pictureBack", "pictureThrees", "pictureCells", "pictureDrawn", "pictureNoise",
                                                  "pictureFlow", "posedRound", "posedFaces", "posedFacing", "posedStrands", "posedLift"};
        cudaError_t said = cudaLibraryLoadData(&library_, CardPicturePtx, nullptr, nullptr, 0, nullptr, nullptr, 0);
        if (said != cudaSuccess) library_ = nullptr;
        for (int i = 0; i < Steps && said == cudaSuccess; ++i) said = cudaLibraryGetKernel(&kernels_[i], library_, names[i]);
        if (said != cudaSuccess) {
            std::cerr << "MoonLightIPR: the graphics card did not take the pictures' program (" << cudaGetErrorString(said) << "); the processor makes them"
                      << std::endl;
            if (library_) cudaLibraryUnload(library_);
            library_ = nullptr;
        }
        return library_ != nullptr;
    }

    // One step of it for count pixels (or squares), its arguments as the program lists them.
    template <class... Values> cudaError_t run(Step step, size_t count, Values... values) {
        void* args[] = {static_cast<void*>(&values)...};
        const unsigned block = 256;
        return cudaLaunchKernel(reinterpret_cast<const void*>(kernels_[step]), dim3(unsigned((count + block - 1) / block)), dim3(block), args, 0, nullptr);
    }

private:
    bool tried_ = false;
    cudaLibrary_t library_ = nullptr;
    cudaKernel_t kernels_[Steps] = {};
};

}
