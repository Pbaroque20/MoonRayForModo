// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A preview's pictures on their way to the kit (modo_shared_image.h) through a dwVintageFilter's film, while the kit looks
// at one. It is the last thing done to a picture that is done, after the denoiser, so that the film's grain is neither
// denoised nor carried into the pictures that follow: what the renderer asks back of its last picture (last) is as it gave it.
//
// With no film this is a ModoSharedImage behind locks that nobody else holds: no thread, no picture kept. With one, the
// renderer's beauty is left here and a thread of its own develops the newest as soon as the kit has taken the one before
// (vintage/film_picture.h, a few milliseconds on the processor's threads). The renderer never waits for the film, and a
// picture that a newer one overtook is not developed. Another film, or none, is another picture made of the last one, with
// nothing rendered. A renderer about to say that it is done can wait until its last picture is with the kit (settled).
//
// The kit gets display8_film, the film drawn through the display's table (display_lut.h), ready to be shown; and, once no
// picture has come for a moment, the film's numbers under its buffer's name: what the window reads, compares and saves.
// With no table it gets the numbers alone, at once. The picture's own, where they are wanted, always go before the film's.
//
// It says what it looks at in a line (film_told.py): the film's buffer, what the filter is set to by its own names
// (vintage/film_settings.h), own=1 where the picture's own numbers are wanted beside the film's, and the display table's
// file, which goes on to the line's end. An empty line: no film.
//   displayfilter_filter_12 stock=3 grain=0.025 film_width_mm=36 frame=7 table=C:/.../display-table-1f0c.mlt
#pragma once
#include "modo_shared_image.h"
#include "../vintage/film_picture.h"
#include <chrono>
#include <filesystem>
#include <fstream>
#include <sstream>

class ModoFilmImage {
    using Clock = std::chrono::steady_clock;
    // How long no picture has come before the numbers of the last one are handed over.
    static constexpr std::chrono::milliseconds Rest{300};

    struct Look {
        std::string told, key, table;
        FilmSettings settings;
        bool own = false;
        explicit operator bool() const { return !key.empty(); }
    };
    static Look read(std::string line) {
        Look look;
        while (!line.empty() && (line.back() == '\r' || line.back() == '\n' || line.back() == ' ')) line.pop_back();
        look.told = line;
        const size_t at = line.find(" table=");
        if (at != std::string::npos) look.table = line.substr(at + 7), line.resize(at);
        std::istringstream words(line);
        words >> look.key;
        for (std::string word; words >> word;) {
            const size_t is = word.find('=');
            if (is == std::string::npos) continue;
            const std::string name = word.substr(0, is), value = word.substr(is + 1);
            if (name == "own") look.own = value == "1";
            else look.settings.read(name, value);
        }
        return look;
    }

    struct Picture {
        std::string generation, key;
        unsigned w = 0, h = 0;
        std::vector<float> rgb;  // and FilmPicture::Beyond floats after them
        size_t floats() const { return size_t(w) * h * 3; }
        void* room(const std::string& of, const std::string& name, unsigned width, unsigned height) {
            generation = of, key = name, w = width, h = height;
            rgb.resize(floats() + FilmPicture::Beyond);
            return rgb.data();
        }
    };

    // Where both are taken, the first is taken first. The renderer's calls, the film's thread and whoever tells of a film.
    std::mutex mutex, door;
    // Under door: the mailbox, and what it holds: whether that is the renderer's own beauty, in numbers.
    ModoSharedImage image;
    struct Held {
        std::string generation, key;
        unsigned w = 0, h = 0;
        bool beauty = false;
    } held;
    // Under mutex: what is looked at; the renderer's last picture while it waits (next, waiting) and once it is developed
    // (now, which the film's thread alone changes, and reads outside the lock); and what is still to be done.
    Look film;
    std::atomic<bool> looked{false};
    Picture next, now;
    bool waiting = false, again = false;         // a picture to develop; the last one again, the film being another
    bool making = false;                         // one being developed, not yet handed over
    bool ownDue = false, filmDue = false;        // the numbers of the last one, at rest
    bool returning = false;                      // the film put away: the last picture to be shown as it is
    Clock::time_point rest;
    bool quit = false;
    std::condition_variable stir;
    std::thread worker, watcher;
    HANDLE ended = nullptr;                      // the watcher's

    static bool developed(const std::string& key) { return key == "beauty" || key == "denoised_beauty"; }

    // Whether the kit has taken the last picture. Where it has not, a moment's wait for it, the lock let go.
    bool taken(std::unique_lock<std::mutex>& lock) {
        HANDLE taking = nullptr;
        {
            std::lock_guard<std::mutex> hold(door);
            if (image.ready()) return true;
            DuplicateHandle(GetCurrentProcess(), image.taking(), GetCurrentProcess(), &taking, SYNCHRONIZE, FALSE, 0);
        }
        lock.unlock();
        if (taking) WaitForSingleObject(taking, 8), CloseHandle(taking);
        else Sleep(2);
        lock.lock();
        return false;
    }

    // The film's thread: whatever there is to hand over, a picture at a time, each once the kit has taken the one before.
    void work() {
        FilmThreads::ahead();
        std::unique_ptr<FilmPicture> made;  // with its threads and its grain
        DisplayTable table;
        bool said = false;
        std::unique_lock<std::mutex> lock(mutex);
        while (!quit) {
            const bool develop = film && (waiting || again), numbers = film && !develop && (ownDue || filmDue);
            if (!develop && !(numbers && Clock::now() >= rest) && !(!film && returning)) {
                if (numbers) {
                    stir.wait_until(lock, rest);
                } else {
                    // No film: nothing of it is kept.
                    if (!film) made.reset(), table.clear(), next = now = Picture(), waiting = false;
                    stir.wait(lock);
                }
                continue;
            }
            if (!taken(lock)) continue;
            if (waiting) std::swap(now, next), waiting = false;
            // False: another picture went before it (one that is not developed), and it is still to be handed over. Made with
            // the lock let go, it is not handed over once its film is put away: after the picture as it is, it would be the last.
            auto hand = [&](const std::string& key, size_t bytes, bool beauty, const std::function<void(void*)>& fill) {
                const bool alone = !lock.owns_lock();
                if (alone) lock.lock();
                if (alone && !film) {
                    lock.unlock();
                    return true;
                }
                std::lock_guard<std::mutex> hold(door);
                if (alone) lock.unlock();
                // (Room for it and yet not taken: there was no memory for it. Nor will there be for the same at once again.)
                if (!image.publishBytes(now.generation, key, now.w, now.h, bytes, fill)) return image.ready();
                held = {now.generation, key, now.w, now.h, beauty};
                return true;
            };
            const auto own = [&](void* to) { std::copy_n(now.rgb.data(), now.floats(), static_cast<float*>(to)); };
            if (!film) {
                // (Under both locks, so that no newer picture of the renderer's is shown before it.)
                if (hand(now.key, 3 * sizeof(float), true, own)) returning = false;
                continue;
            }
            if (!develop && ownDue) {
                lock.unlock();
                const bool handed = hand(now.key, 3 * sizeof(float), true, own);
                lock.lock();
                if (handed && film) ownDue = false, filmDue = true;
                continue;
            }
            const Look by = film;
            again = false, filmDue = false, making = develop;
            if (develop) ownDue = by.own;
            lock.unlock();
            bool drawn = false, handed = false;
            try {
                if (!made) made = std::make_unique<FilmPicture>();
                if (develop && !made->take(now.rgb.data(), now.w, now.h, by.settings)) {
                    FilmSettings none = by.settings;  // no film this program knows
                    none.stock = 0;
                    made->take(now.rgb.data(), now.w, now.h, none);
                }
                if (develop && !by.table.empty() && !table.holds(by.table)) {
                    std::ifstream in(std::filesystem::u8path(by.table), std::ios::binary);
                    table.read(in, by.table);
                }
                drawn = develop && table.holds(by.table);
                if (drawn) handed = hand("display8_film", 4, false, [&](void* to) { made->drawn(table, static_cast<std::uint8_t*>(to)); });
                else handed = hand(by.key, 3 * sizeof(float), false, [&](void* to) { made->numbers(static_cast<float*>(to)); });
            } catch (const std::exception& e) {
                // No memory for it: the picture without its film, and why.
                if (!said) modoProtocolLine(std::string("dwVintageFilter's film is not shown: ") + e.what());
                said = true, drawn = false;
                made.reset();
                handed = hand(by.key, 3 * sizeof(float), false, own);
            }
            lock.lock();
            making = false;
            if (film && !handed) again = true;
            else if (film && drawn) filmDue = true;
            rest = Clock::now() + Rest;
        }
    }

public:
    ModoFilmImage() = default;
    ModoFilmImage(const ModoFilmImage&) = delete;
    ~ModoFilmImage() {
        {
            std::lock_guard<std::mutex> lock(mutex);
            quit = true;
        }
        stir.notify_all();
        if (ended) SetEvent(ended);
        if (watcher.joinable()) watcher.join();
        if (worker.joinable()) worker.join();
        if (ended) CloseHandle(ended);
    }

    // ModoSharedImage's own calls, for the renderer. Asked of a generation, whether a picture of it is wanted: it is where one
    // of another still waits to be developed, whose place it takes (a drag's steps).
    bool ready(const std::string& generation = {}) {
        std::lock_guard<std::mutex> lock(mutex);
        if (film) return !waiting || (!generation.empty() && generation != next.generation);
        std::lock_guard<std::mutex> hold(door);
        return image.ready();
    }
    template <class Sample>
    bool publish(const std::string& generation, const std::string& key, unsigned width, unsigned height, Sample sample) {
        return publishBytes(generation, key, width, height, 3 * sizeof(float), [&](void* target) {
            float* to = static_cast<float*>(target);
            for (size_t i = 0, count = size_t(width) * height; i < count; ++i) sample(i, to + i * 3);
        });
    }
    template <class Fill>
    bool publishBytes(const std::string& generation, const std::string& key, unsigned width, unsigned height, size_t bytesPerPixel, Fill fill, size_t beside = 0) {
        const bool beauty = bytesPerPixel == 3 * sizeof(float) && developed(key);
        std::lock_guard<std::mutex> lock(mutex);
        if (film && beauty) {
            if (!width || !height) return false;
            fill(next.room(generation, key, width, height));
            waiting = true;
            stir.notify_one();
            return true;
        }
        std::lock_guard<std::mutex> hold(door);
        if (!image.publishBytes(generation, key, width, height, bytesPerPixel, fill, beside)) return false;
        held = {generation, key, width, height, beauty};
        if (beauty) returning = false;
        return true;
    }
    // The renderer's last picture as it gave it, where that is so many floats: to. False: there is none.
    bool last(std::vector<float>& to, size_t floats) {
        std::lock_guard<std::mutex> lock(mutex);
        if (film || returning) {
            const Picture& p = waiting ? next : now;
            if (!floats || p.floats() != floats) return false;
            to.assign(p.rgb.begin(), p.rgb.begin() + std::ptrdiff_t(floats));
            return true;
        }
        std::lock_guard<std::mutex> hold(door);
        if (!image.picture() || image.pictureBytes() != floats * sizeof(float)) return false;
        to.assign(image.picture(), image.picture() + floats);
        return true;
    }

    // Whether the kit has been handed the last picture as it now looks at it: through the film, or as it is once that is put away.
    bool settled() {
        std::lock_guard<std::mutex> lock(mutex);
        return !(film ? waiting || again || making : returning);
    }

    // Whether a film is looked at: the renderer's pictures are then wanted as numbers, not drawn.
    bool films() const { return looked; }
    // What the kit looks at (its line, above), shown at once over the last picture.
    void look(const std::string& line) {
        Look wanted = read(line);
        std::lock_guard<std::mutex> lock(mutex);
        if (wanted.told == film.told) return;
        const bool was = bool(film);
        film = std::move(wanted);
        looked = bool(film);
        if (film && (was || returning)) {
            returning = false;
            again = now.w != 0;
        } else if (film) {
            // The picture on screen, where it is one to develop.
            std::lock_guard<std::mutex> hold(door);
            if (held.beauty && image.picture()) {
                void* to = next.room(held.generation, held.key, held.w, held.h);
                std::copy_n(image.picture(), next.floats(), static_cast<float*>(to));
                waiting = true;
            }
        } else {
            again = ownDue = filmDue = false;
            returning = waiting || now.w != 0;
        }
        if (film && !worker.joinable()) worker = std::thread([this] { work(); });
        stir.notify_one();
    }
    // The same from a file that the kit writes whole and swaps in: read as it changes, by a thread asleep until something in
    // its folder does.
    void watch(const std::filesystem::path& file) {
        auto line = [file](std::string& to) {
            std::error_code ignored;
            for (int tries = 0; tries < 20; ++tries) {  // (one just put in its place may be held a moment by a virus scanner)
                if (tries) Sleep(5);
                std::ifstream in(file);
                to.clear();
                if (in.is_open()) { std::getline(in, to); return true; }
                if (!std::filesystem::exists(file, ignored)) return true;
            }
            return false;
        };
        std::string first;
        if (line(first)) look(first);
        ended = CreateEventW(nullptr, TRUE, FALSE, nullptr);
        if (!ended) return;
        watcher = std::thread([this, file, line] {
            const HANDLE changes = FindFirstChangeNotificationW(file.parent_path().c_str(), FALSE, FILE_NOTIFY_CHANGE_FILE_NAME | FILE_NOTIFY_CHANGE_LAST_WRITE);
            const bool told = changes != INVALID_HANDLE_VALUE;  // (no folder that tells of its changes: looked at ten times a second)
            const HANDLE both[2] = {ended, changes};
            for (;;) {
                std::string said;
                if (line(said)) look(said);
                const DWORD woke = WaitForMultipleObjects(told ? 2 : 1, both, FALSE, told ? INFINITE : 100);
                if (woke == WAIT_OBJECT_0) break;
                if (told) FindNextChangeNotification(changes);
            }
            if (told) FindCloseChangeNotification(changes);
        });
    }
};
