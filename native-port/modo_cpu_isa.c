// SPDX-License-Identifier: Apache-2.0
// Standalone render.bat has no Python interpreter. Keep this probe at the x64
// baseline even when cross-compiling the AVX2 runtime that ships it.
#include <windows.h>

int main(void)
{
    return IsProcessorFeaturePresent(PF_AVX2_INSTRUCTIONS_AVAILABLE) ? 0 : 1;
}
