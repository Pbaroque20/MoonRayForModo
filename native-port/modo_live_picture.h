// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A drag's pictures on their way to a window of their own over the preview's picture (native-modo/live_window.cpp), past Modo's thread.
// Handed to the kit, each was announced in a line that Modo's thread had to come round to read, copied by it, and painted by it: 15 to 25 ms
// of the thread that draws Modo's own view, and as late as that thread was busy (the user, 2026-12-31: "let's also try to decouple the
// viewport drag from the preview window"). Here the renderer writes the picture where the window's own thread finds it, and says so.
//
// The kit makes the head (a mapping, its name in MOONRAY_MODO_LIVE) and the event <name>_fresh, and says when a picture is wanted. The pictures
// lie in a mapping of the renderer's, <name>_<its process>_<serial>, three slots: the newest, the one the window reads, and one to write.
#pragma once
#include <windows.h>
#include <cstdint>
#include <cstdlib>
#include <mutex>
#include <string>

struct ModoLiveHead {
    static constexpr uint32_t Magic = 0x314c524du;
    static constexpr LONG Slots = 3;
    uint32_t magic;
    volatile LONG wanted;          // the kit's: the window is up, or about to be
    volatile LONG newest;          // the renderer's: the slot of the last whole picture; -1: none
    volatile LONG reading;         // the window's: the slot it reads; -1: none
    volatile LONG writer, serial;  // whose pictures they are, and in which of its mappings
    volatile LONG64 room;          // the bytes each slot has there
    struct {
        volatile LONG width, height;
        volatile LONG64 number;
    } slot[Slots];
    static std::string pictures(const std::string& name, LONG writer, LONG serial) { return name + "_" + std::to_string(writer) + "_" + std::to_string(serial); }
};

class ModoLivePicture {
    HANDLE control = nullptr, fresh = nullptr, mapping = nullptr;
    ModoLiveHead* head = nullptr;
    unsigned char* pixels = nullptr;
    std::string name;
    LONG64 number = 0, room = 0;
    LONG serial = 0;
    bool tried = false;
    std::mutex door;  // (a film's thread hands its pictures over as well)
    void forget() {
        if (pixels) UnmapViewOfFile(pixels);
        if (mapping) CloseHandle(mapping);
        pixels = nullptr, mapping = nullptr, room = 0;
    }
    void close() {
        forget();
        if (head) UnmapViewOfFile(head);
        if (control) CloseHandle(control);
        if (fresh) CloseHandle(fresh);
        head = nullptr, control = fresh = nullptr;
    }
    void open() {
        tried = true;
        const char* given = std::getenv("MOONRAY_MODO_LIVE");
        if (!given || !*given) return;
        name = given;
        control = OpenFileMappingA(FILE_MAP_ALL_ACCESS, FALSE, name.c_str());
        fresh = OpenEventA(EVENT_MODIFY_STATE, FALSE, (name + "_fresh").c_str());
        if (control) head = static_cast<ModoLiveHead*>(MapViewOfFile(control, FILE_MAP_ALL_ACCESS, 0, 0, sizeof(ModoLiveHead)));
        if (!fresh || !head || head->magic != ModoLiveHead::Magic) close();
    }
    bool asked() {
        if (!tried) open();
        return head && head->wanted;
    }
    // Room for a picture of so many bytes in each slot, and the head pointing to it. A larger picture than before begins another mapping: the
    // window holds the old one open for as long as it reads it.
    bool roomFor(LONG64 bytes) {
        const LONG own = LONG(GetCurrentProcessId());
        if (pixels && bytes <= room) {
            if (head->writer == own && head->serial == serial) return true;
            InterlockedExchange(&head->newest, -1);  // (another renderer's before it)
        } else {
            InterlockedExchange(&head->newest, -1);
            forget();
            const LONG64 each = (bytes + 0xffff) / 0x10000 * 0x10000;
            mapping = CreateFileMappingA(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, DWORD(uint64_t(each * ModoLiveHead::Slots) >> 32), DWORD(each * ModoLiveHead::Slots),
                                         ModoLiveHead::pictures(name, own, ++serial).c_str());
            if (mapping) pixels = static_cast<unsigned char*>(MapViewOfFile(mapping, FILE_MAP_WRITE, 0, 0, SIZE_T(each * ModoLiveHead::Slots)));
            if (!pixels) return forget(), false;
            room = each;
        }
        head->writer = own, head->serial = serial, head->room = room;
        MemoryBarrier();
        return true;
    }

public:
    ModoLivePicture() = default;
    ModoLivePicture(const ModoLivePicture&) = delete;
    ModoLivePicture& operator=(const ModoLivePicture&) = delete;
    ~ModoLivePicture() { close(); }
    // Wanted in place of the usual way (a drag), which is only told of each; or beside it (2: something new in the scene, and Modo about to draw its
    // own views of it for a second or two, on the thread that takes the pictures).
    bool instead() {
        std::lock_guard<std::mutex> hold(door);
        return asked() && head->wanted == 1;
    }
    bool beside() {
        std::lock_guard<std::mutex> hold(door);
        return asked() && head->wanted == 2;
    }
    // A picture ready to draw (8-bit red, green, blue and one more, rows top to bottom), written whole by fill(its memory) and told of. Where it lies,
    // until the next but one is written; null where nobody wants it.
    template <class Fill>
    const void* write(unsigned width, unsigned height, const Fill& fill) {
        std::lock_guard<std::mutex> hold(door);
        if (!width || !height || !asked() || !roomFor(LONG64(width) * height * 4)) return nullptr;
        const LONG reading = head->reading, newest = head->newest;
        LONG slot = 0;
        while (slot == reading || slot == newest) ++slot;
        void* to = pixels + room * slot;
        fill(to);
        head->slot[slot].width = LONG(width), head->slot[slot].height = LONG(height), head->slot[slot].number = ++number;
        MemoryBarrier();
        InterlockedExchange(&head->newest, slot);
        SetEvent(fresh);
        return to;
    }
    // The process's own: one renderer, one window.
    static ModoLivePicture& own() {
        static ModoLivePicture one;
        return one;
    }
};
