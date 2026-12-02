#include <cstdio>
#include <cmath>
#include <algorithm>
#include "modo_patterns.h"
// Each line: pattern type 24 settings. Prints 512 values of the pattern through a 4-unit cube.
int main() {
    int pattern, type;
    while (std::scanf("%d %d", &pattern, &type) == 2) {
        MP_Settings s;
        for (int i = 0; i < 24; ++i) std::scanf("%f", &s.v[i]);
        for (int k = 0; k < 8; ++k) for (int j = 0; j < 8; ++j) for (int i = 0; i < 8; ++i) {
            float x = 0.37f + 0.53f * i, y = 0.11f + 0.47f * j, z = 0.23f + 0.51f * k;
            float v = mp_pattern(pattern, type, x, y, z, s);
            std::printf("%.5f ", std::isfinite(v) ? v : -9.0f);
        }
        std::printf("\n");
    }
}
