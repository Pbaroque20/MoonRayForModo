// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// Answers taken while the others are still being worked out (rhea/DESIGN.md 69). A card gives them one after another as they are done and counts
// how many of each block are written; the blocks that are whole are fetched while it is at the rest, and whichever thread waits for one does
// the fetching, one at a time.
#pragma once

#include <algorithm>
#include <atomic>
#include <cstddef>
#include <exception>
#include <mutex>
#include <thread>
#include <utility>
#include <vector>

namespace xpu2::interactive::async {

// What it asks of the card, a Card:
//     bool came();                                  what was sent for last is there
//     void counts();                                sends for the blocks' counts
//     const unsigned* counted();                    those that came
//     void answers(size_t first, size_t end);       sends for the answers from first up to end
//     bool over();                                  the card is done with all of them
// Any of them may throw: nobody waits then, and finish says why.
template <class Card>
class Landing {
public:
    // count answers in blocks of 2^shift. were: where the counts stood before (they go on from one launch to the next), brought up to date here. Empty once the
    // card has failed: what it has counted since is not known, and the next launch's counts are to begin anew. (Gone on from, they stood as the next launch's would
    // once it is done, and its answers were taken for there before the first of them was.)
    Landing(Card& card, size_t count, unsigned shift, std::vector<unsigned>& were)
        : card_(card), count_(count), blocks_((count + (size_t(1) << shift) - 1) >> shift), shift_(shift), were_(were) {}
    Landing(const Landing&) = delete;
    Landing& operator=(const Landing&) = delete;

    // How many answers are there, from the first on: as many as asked for, or fewer where no more come (the card failed). Any thread's.
    size_t wait(size_t need) {
        need = std::min(need, count_);
        for (;;) {
            const size_t now = there_.load(std::memory_order_acquire);
            if (now >= need || failed_.load(std::memory_order_acquire)) return now;
            if (!turn_.try_lock()) {
                std::this_thread::yield();
                continue;
            }
            const std::lock_guard<std::mutex> hold(turn_, std::adopt_lock);
            if (failed_.load(std::memory_order_relaxed)) continue;
            try {
                fetch();
            } catch (...) {
                why_ = std::current_exception();
                were_.clear();
                failed_.store(true, std::memory_order_release);
            }
        }
    }
    // All of them there, or what went wrong thrown.
    void finish() {
        wait(count_);
        if (failed_.load(std::memory_order_acquire)) std::rethrow_exception(why_);
    }

private:
    size_t endOf(size_t block) const { return std::min(count_, block << shift_); }
    void fetch() {
        if ((coming_ || counting_) && !card_.came()) return;
        if (coming_) {
            brought_ = std::exchange(coming_, size_t(0));
            there_.store(endOf(brought_), std::memory_order_release);
        }
        if (std::exchange(counting_, false)) {
            const unsigned* now = card_.counted();
            size_t to = brought_;
            // (Over, and a count short: a thread the card gave up. What it has is what there is, as where all are fetched after it.)
            for (; to < blocks_; ++to) {
                if (now[to] != were_[to] + unsigned(endOf(to + 1) - endOf(to)) && !last_) break;
                were_[to] = now[to];
            }
            if (to > brought_) {
                card_.answers(endOf(brought_), endOf(to));
                coming_ = to;
            }
        }
        if (!coming_ && brought_ < blocks_) {
            last_ = card_.over();
            card_.counts();
            counting_ = true;
        }
    }

    Card& card_;
    const size_t count_, blocks_;
    const unsigned shift_;
    std::vector<unsigned>& were_;
    std::atomic<size_t> there_{0};
    std::atomic<bool> failed_{false};
    std::exception_ptr why_;
    std::mutex turn_;
    size_t brought_ = 0, coming_ = 0;       // the blocks that are there, and that will be once what is under way is
    bool counting_ = false, last_ = false;  // the counts are under way; the card was done before they were sent for
};

}  // namespace xpu2::interactive::async
