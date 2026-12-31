#pragma once
// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 Raphael Tobar. MoonLightIPR is not affiliated with DreamWorks Animation; see moonlightipr/NOTICE.md.
// Where a scene applied and the picture made of it spend their time, by the clock (MOONLIGHTIPR_STEP_LOG=1): each part's since the one
// before it, in milliseconds, one line for each scene and each picture sent. Of one thread, the session's own.
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <string>

namespace moonlightipr {

struct StepLog {
    using Clock = std::chrono::steady_clock;
    const bool on = [] {
        const char* value = std::getenv("MOONLIGHTIPR_STEP_LOG");
        return value && value[0] == '1';
    }();
    Clock::time_point began, at;
    std::string told;

    void begin() {
        if (on) told.clear(), began = at = Clock::now();
    }
    void operator()(const char* what) {
        if (!on) return;
        const auto now = Clock::now();
        char one[96];
        std::snprintf(one, sizeof one, "%s%s %.1f", told.empty() ? "" : ", ", what, std::chrono::duration<double, std::milli>(now - at).count());
        told += one;
        at = now;
    }
    // The line: "MoonLightIPR step <of> (<total> ms): <parts>".
    void say(const std::string& of) {
        if (!on || told.empty()) return;
        std::printf("MoonLightIPR step %s (%.1f ms): %s\n", of.c_str(), std::chrono::duration<double, std::milli>(at - began).count(), told.c_str());
        std::fflush(stdout);
        begin();
    }
};
inline StepLog& stepLog() {
    static StepLog log;
    return log;
}

}
