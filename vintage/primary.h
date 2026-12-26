// SPDX-License-Identifier: Apache-2.0
#pragma once
#include <cstdint>
namespace helios {
// Camera::createRay returns void. Both producers and the integrator are
// built into the same DLL. Reset for every primary, including non-Helios.
struct Primary { uint32_t pixel, index; float red,green,blue; };
inline thread_local Primary primary{0,0,1,1,1};
}
