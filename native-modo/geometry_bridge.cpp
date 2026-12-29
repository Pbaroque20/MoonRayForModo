// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// SDK lifecycle only. Geometry exports live in render_cache.cpp.
// Deliberately registers no ExternalRender server and starts no PView worker: a command of its own alone (guard.h).
#include "guard.h"
#include <lx_plugin.hpp>
extern "C" void MR_geometry_live_stop();
void initialize() {modo::register_call();}
// The live render cache let go before Modo's services are (render_cache.cpp).
void cleanup() {MR_geometry_live_stop();}
