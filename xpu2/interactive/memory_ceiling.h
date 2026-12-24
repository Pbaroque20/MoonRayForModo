// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The session's memory ceiling: the RAM it may take, and beside it what the graphics cards hold for it.
//
// Windows commits memory (RAM or page file, where it could be moved to) for every byte a program holds on a graphics card,
// the driver's own for it included, and counts it as the program's; so does the limit of a job object. The ceiling was the
// RAM free as the session started, less a reserve, for both together. The driver takes its programs' stacks with the first
// launch: 4 to 5.5 GB of an RTX 3090, more of a 4090. Refused them, OptiX says so in its log alone
// ("cblCudaReconfigureLocalMemory failed with out of memory") and launches all the same, the card turns the launch away
// ("SKEDCHECK05_LOCAL_MEMORY_TOTAL_SIZE failed", in Windows' System log), and CUDA reports error 719, which says nothing of
// memory. A tester's RTX 4090 failed so for two weeks (December 2026): 16 GB of the machine's RAM free made a ceiling of 10
// GB, 5 of them were taken before the first launch, and 20 GB of the card were free. The kit's second try, with stacks half
// as large again, asked for more still. An RTX 3090 fails the same way with the ceiling set to 13 GB.
//
// So the job's limit is the ceiling and what the cards hold: a buffer's bytes before it is asked for (buffers), and what a
// driver takes for itself measured as it takes it, the limit out of its way meanwhile (Open). The limit is not lowered as
// the cards hold less: Windows does not always take back at once what a program gives back.
#pragma once
#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <psapi.h>
#include <algorithm>
#include <cstddef>
#include <mutex>
namespace xpu2::interactive::ceiling {
struct State {
    std::mutex mutex;
    HANDLE job = nullptr;
    size_t ram = 0;      // what the session may commit but for the cards (0: no ceiling)
    size_t lifted = 0;   // and more, while a render's files are written
    size_t buffers = 0;  // what its lanes' buffers hold on the cards
    size_t drivers = 0;  // what the drivers took there for its programs
    size_t cards = 0;    // the most of the two so far, in steps of Step: what the limit is raised by
    size_t open = 0;     // and more, while a driver takes what it needs
};
inline State& state() {
    static State held;
    return held;
}
constexpr size_t Step = size_t(64) << 20;

// The process's committed memory, the cards' part with it.
inline size_t committed() {
    PROCESS_MEMORY_COUNTERS_EX counters{};
    counters.cb = sizeof counters;
    return K32GetProcessMemoryInfo(GetCurrentProcess(), reinterpret_cast<PROCESS_MEMORY_COUNTERS*>(&counters), sizeof counters) ? counters.PrivateUsage : 0;
}
// The next three with the mutex held.
inline size_t limit(const State& s) { return s.ram + s.lifted + s.cards + s.open; }
// The job's limit set as the numbers stand: false where Windows refused it, or there is no ceiling.
inline bool apply(State& s) {
    if (!s.job) return false;
    JOBOBJECT_EXTENDED_LIMIT_INFORMATION info{};
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_PROCESS_MEMORY;
    info.ProcessMemoryLimit = limit(s);
    return SetInformationJobObject(s.job, JobObjectExtendedLimitInformation, &info, sizeof info);
}
inline void change(State& s, size_t State::*part, long long by) {
    if (by < 0) s.*part -= std::min(s.*part, size_t(-by));
    else s.*part += size_t(by);
    const size_t now = s.buffers + s.drivers;
    if (now <= s.cards) return;
    s.cards = (now + Step - 1) / Step * Step;
    apply(s);
}

// The ceiling put on this process: false where Windows refused it (GetLastError says why).
inline bool begin(size_t ram) {
    State& s = state();
    std::lock_guard<std::mutex> lock(s.mutex);
    s.job = CreateJobObjectW(nullptr, nullptr);
    if (!s.job) return false;
    s.ram = ram;
    if (apply(s) && AssignProcessToJobObject(s.job, GetCurrentProcess())) return true;
    const DWORD error = GetLastError();
    CloseHandle(s.job);
    s.job = nullptr;
    s.ram = 0;
    SetLastError(error);
    return false;
}

// Lifted by so many bytes while a render's files are written (0: as it was). False where there is none, or it was refused.
inline bool lift(size_t bytes) {
    State& s = state();
    std::lock_guard<std::mutex> lock(s.mutex);
    const size_t before = s.lifted;
    s.lifted = bytes;
    if (apply(s)) return true;
    s.lifted = before;
    return false;
}

// A lane's buffer on its card: before it is asked for, and (less than 0) once it is given back or was refused.
inline void buffers(long long by) {
    State& s = state();
    std::lock_guard<std::mutex> lock(s.mutex);
    change(s, &State::buffers, by);
}
// What Open measured, given back with its lane.
inline void gone(size_t bytes) {
    State& s = state();
    std::lock_guard<std::mutex> lock(s.mutex);
    change(s, &State::drivers, -static_cast<long long>(bytes));
}

// The limit out of a driver's way, by so many bytes, while it takes what it needs on its card; what the process then has
// committed more, its buffers apart, is the driver's from there on (taken). The rest of the session commits little in the
// tenth of a second it lasts, and what it does is the driver's too: the ceiling so much looser. (Several cards' drivers at
// once: what one was measured to have taken meanwhile is not the other's as well.)
class Open {
public:
    explicit Open(size_t bytes = size_t(64) << 30) : bytes_(bytes) {
        State& s = state();
        std::lock_guard<std::mutex> lock(s.mutex);
        s.open += bytes_;
        apply(s);
        before_ = committed();
        held_ = s.buffers + s.drivers;
    }
    ~Open() { taken(); }
    Open(const Open&) = delete;
    Open& operator=(const Open&) = delete;
    // Ends it, and says what the driver took (the first time asked).
    size_t taken() {
        if (!bytes_) return 0;
        State& s = state();
        std::lock_guard<std::mutex> lock(s.mutex);
        const long long more = static_cast<long long>(committed()) - static_cast<long long>(before_) -
                               (static_cast<long long>(s.buffers + s.drivers) - static_cast<long long>(held_));
        s.open -= std::min(s.open, bytes_);
        bytes_ = 0;
        if (more > 0) change(s, &State::drivers, more);
        apply(s);
        return more > 0 ? size_t(more) : 0;
    }

private:
    size_t bytes_, before_ = 0, held_ = 0;
};

// What the session may still commit under its ceiling, as the cards stand: ~0 where there is none.
inline size_t left() {
    State& s = state();
    std::lock_guard<std::mutex> lock(s.mutex);
    if (!s.job || !s.ram) return ~size_t(0);
    const size_t may = limit(s), has = committed();
    return may > has ? may - has : 0;
}
// What the cards hold of what the session has committed, as counted (buffers) and measured (Open).
inline size_t onCards() {
    State& s = state();
    std::lock_guard<std::mutex> lock(s.mutex);
    return s.buffers + s.drivers;
}
// What Windows can commit now for all programs together, RAM and page file (GlobalMemoryStatusEx says what this one may, its
// job's limit in it).
inline size_t committable() {
    PERFORMANCE_INFORMATION info{};
    info.cb = sizeof info;
    return K32GetPerformanceInfo(&info, sizeof info) && info.CommitLimit > info.CommitTotal ? size_t(info.CommitLimit - info.CommitTotal) * info.PageSize : 0;
}
}  // namespace xpu2::interactive::ceiling
