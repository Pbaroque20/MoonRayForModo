// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A call into Modo that Modo may leave by a long jump. Where something fails deep inside it, Modo's own code jumps (C's longjmp)
// to where it last said it would take such failures up, over every frame between. Asked by the kit, from Python with Python's
// lock let go, that was far above this plug-in and above Python: Modo then found Python without its lock and ended
// ("PyEval_ReleaseThread: wrong thread state"). One item its render cache cannot be made over was enough, as Alembic curves
// whose file is gone. Modo takes failures up around every command it runs, so the call is made in one.
#pragma once
#include <lxresult.h>
#include <exception>
#include <stdexcept>
#include <string>

namespace modo {
// work(with), and whether it came back; false where Modo left it. No destructor of this plug-in's runs for what stands between
// here and the call that was left: what has to be put right again is held outside of work. By Modo's main thread.
bool came_back(void (*work)(void*), void* with);
// The command it is made in, registered as the plug-in is loaded (geometry_bridge.cpp).
void register_call();

// The same of call(). What it throws itself is thrown on from here: none of this plug-in's exceptions may pass Modo's frames.
template <class Call> bool came_back(const Call& call) {
    struct Held { const Call* call; std::exception_ptr failed; } held{&call, nullptr};
    const bool back = came_back([](void* with) {
        Held& held = *static_cast<Held*>(with);
        try { (*held.call)(); } catch (...) { held.failed = std::current_exception(); }
    }, &held);
    if (held.failed) std::rethrow_exception(held.failed);
    return back;
}
// call(), or a std::runtime_error where Modo left it, named by what was asked of it.
template <class Call> void within(const Call& call, const char* operation) {
    if (!came_back(call)) throw std::runtime_error(std::string(operation) + ": Modo gave up on something in the scene");
}
template <class Call> LxResult tried(const Call& call, const char* operation) {
    LxResult result = LXe_FAILED;
    within([&] { result = call(); }, operation);
    return result;
}
}
