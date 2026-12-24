// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
#pragma once
#include <condition_variable>
#include <cstddef>
#include <mutex>

namespace xpu2::interactive {
// Room for a piece of work among those done at the same time: as many as fit in most together, and one larger than that
// alone. Held for as long as it stands.
class Room {
public:
    struct Gate {
        const size_t most;
        std::mutex held;
        std::condition_variable left;
        size_t taken = 0;
        explicit Gate(size_t n) : most(n) {}
    };
    Room(Gate& g, size_t n) : gate(g), size(n) {
        std::unique_lock<std::mutex> lock(gate.held);
        gate.left.wait(lock, [&] { return gate.taken == 0 || gate.taken + size <= gate.most; });
        gate.taken += size;
    }
    ~Room() {
        {
            std::lock_guard<std::mutex> lock(gate.held);
            gate.taken -= size;
        }
        gate.left.notify_all();
    }
    Room(const Room&) = delete;
    Room& operator=(const Room&) = delete;

private:
    Gate& gate;
    const size_t size;
};
} // namespace xpu2::interactive
