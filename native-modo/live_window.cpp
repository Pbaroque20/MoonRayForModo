// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A window of its own over the preview's picture for as long as a drag goes on, drawn by a thread of its own with a graphics device of its
// own, from memory the renderer writes to (native-port/modo_live_picture.h). Modo's thread puts it up, moves it and takes it down, and has
// no part in any picture shown in it: neither is a picture late because Modo is drawing its view, nor does Modo's view wait for a picture.
//
// It is a child of the window that the preview is in (MR_live_within): what records or shares that window then has the drag's pictures too. Up to
// 2027-01-01 it was one of its own on the screen, above the other, and OBS's window capture showed the preview black for as long as a drag went on
// (the user: "the preview window blacks out, but this only happens when recording the screen"). For the same reason its pictures go into the
// surface that window shares with its children (a swap chain that copies, DXGI calls it), which is read by all that read a window. The other way is
// there still (MR_live_place): right above the window it covers a part of, where a child cannot be.
// A window in another thread's window has the two threads share their input: it is made while nobody pulls (MR_live_within, on 0), is never one that
// input is for (WS_DISABLED), and this thread never asks for any.
//
// It takes no focus, has no frame, and the mouse goes through it to what lies beneath (a second drag begun at once is Modo's, not this
// window's). It is shown with the first picture of the drag. What the preview paints over its picture (an outline, the handles) is handed to it as a
// picture of its own.
#include <windows.h>
#include <d2d1_1.h>
#include <d3d11.h>
#include <dcomp.h>
#include <dxgi1_2.h>

#include <algorithm>
#include <atomic>
#include <cstring>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "../native-port/modo_live_picture.h"

namespace {
template <class T>
class Ptr {
    T* held = nullptr;

public:
    Ptr() = default;
    Ptr(const Ptr&) = delete;
    Ptr& operator=(const Ptr&) = delete;
    ~Ptr() { reset(); }
    void reset() {
        if (held) held->Release();
        held = nullptr;
    }
    T** put() {
        reset();
        return &held;
    }
    void** any() { return reinterpret_cast<void**>(put()); }
    T* get() const { return held; }
    T* operator->() const { return held; }
    explicit operator bool() const { return held != nullptr; }
};

struct Place {
    int x = 0, y = 0, width = 0, height = 0;            // the window on the screen
    float left = 0, top = 0, across = 0, down = 0;      // the picture in it
    HWND under = nullptr;                          // the window it goes right above, or within (x and y from its own corner then)
    bool within = false;
    unsigned around = 0;                           // the colour beside the picture, 0xrrggbb
    int on = 0;                                    // up, and the pictures come here in place of the usual way (1) or beside it (2)
    bool sameWindow(const Place& o) const { return x == o.x && y == o.y && width == o.width && height == o.height && under == o.under && within == o.within; }
    bool same(const Place& o) const { return sameWindow(o) && left == o.left && top == o.top && across == o.across && down == o.down && around == o.around && on == o.on; }
};

class Live {
public:
    explicit Live(const char* called) : name(called) {
        control = CreateFileMappingA(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, sizeof(ModoLiveHead), name.c_str());
        fresh = CreateEventA(nullptr, FALSE, FALSE, (name + "_fresh").c_str());
        wake = CreateEventA(nullptr, FALSE, FALSE, nullptr);
        gone = CreateEventA(nullptr, TRUE, FALSE, nullptr);
        if (control) head = static_cast<ModoLiveHead*>(MapViewOfFile(control, FILE_MAP_ALL_ACCESS, 0, 0, sizeof(ModoLiveHead)));
        if (!fresh || !wake || !head) return;
        std::memset(head, 0, sizeof *head);
        head->newest = head->reading = -1;
        MemoryBarrier();
        head->magic = ModoLiveHead::Magic;
        works = true;
        worker = std::thread([this] {
            try {
                run();
            } catch (...) {
                // (No memory for a picture. One that left this thread would end Modo: the kit paints them from here on.)
                works = false, InterlockedExchange(&head->wanted, 0);
                if (window) DestroyWindow(window);
                window = nullptr;
            }
            if (gone) SetEvent(gone);
        });
    }
    ~Live() {
        {
            std::lock_guard<std::mutex> hold(lock);
            ended = true;
        }
        if (head) head->wanted = 0;
        if (wake) SetEvent(wake);
        if (worker.joinable()) {
            // (Should a window that goes say something to the one that it was in, whose thread this is, that is heard meanwhile.)
            for (MSG none; gone && MsgWaitForMultipleObjects(1, &gone, FALSE, 5000, QS_SENDMESSAGE) == WAIT_OBJECT_0 + 1;) PeekMessageW(&none, nullptr, 0, 0, PM_NOREMOVE | (QS_SENDMESSAGE << 16));
            worker.join();
        }
        if (head) UnmapViewOfFile(head);
        for (HANDLE h : {control, fresh, wake, gone})
            if (h) CloseHandle(h);
    }
    bool put(const Place& at) {
        if (!works) return false;
        {
            std::lock_guard<std::mutex> hold(lock);
            if (asked.same(at)) return true;
            if (at.on && !asked.on) shown = 0, last = 0, over.clear(), overWide = overHigh = 0, ++overs, InterlockedExchange(&head->newest, -1);  // (of the last drag)
            asked = at;
        }
        InterlockedExchange(&head->wanted, at.on);
        SetEvent(wake);
        return true;
    }
    // No more pictures asked for; the window stays as it is until it is put off.
    void enough() {
        if (head) InterlockedExchange(&head->wanted, 0);
    }
    long long pictures() const { return works ? shown.load() : -1; }
    // What lies over the picture, as large as the window (32 bits a pixel, its colours multiplied by its alpha: Qt's ARGB32_Premultiplied); none.
    void lay(const unsigned char* pixel, unsigned width, unsigned height, unsigned stride) {
        {
            std::lock_guard<std::mutex> hold(lock);
            const bool had = !over.empty();
            over.clear(), overWide = overHigh = 0;
            if (pixel && width && height) {
                over.resize(size_t(width) * height * 4), overWide = width, overHigh = height;
                for (unsigned y = 0; y < height; ++y) std::memcpy(&over[size_t(y) * width * 4], pixel + size_t(y) * stride, size_t(width) * 4);
            } else if (!had) return;
            ++overs;
        }
        SetEvent(wake);
    }
    // The last picture shown: its number (0: none), its size, and its pixels where there is room for them.
    long long newest(unsigned char* to, unsigned long long most, unsigned* width, unsigned* height) {
        std::lock_guard<std::mutex> hold(lastLock);
        if (width) *width = lastWide;
        if (height) *height = lastHigh;
        if (!last || !lastWide) return 0;
        if (to) {
            const unsigned long long bytes = 4ull * lastWide * lastHigh;
            if (most < bytes || lastPixels.size() != bytes) return 0;
            std::memcpy(to, lastPixels.data(), size_t(bytes));
        }
        return last;
    }

private:
    void run() {
        SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_ABOVE_NORMAL);
        const HINSTANCE module = GetModuleHandleW(nullptr);
        WNDCLASSEXW kind{};
        kind.cbSize = sizeof kind, kind.lpfnWndProc = &answer, kind.hInstance = module, kind.lpszClassName = L"MoonRayLivePicture";
        RegisterClassExW(&kind);
        if (!device()) works = false;
        Place now;
        LONG64 drawn = 0;
        LONG drawnBy = 0;
        unsigned drawnOver = 0;
        bool up = false;
        std::vector<unsigned char> laid;
        const HANDLE both[] = {fresh, wake};
        for (;;) {
            // (No wish to be painted among them: a window without a surface of its own has one that is never met, and this thread did nothing else.)
            constexpr DWORD Some = QS_SENDMESSAGE | QS_POSTMESSAGE | QS_TIMER;
            MsgWaitForMultipleObjects(2, both, FALSE, INFINITE, Some);
            for (MSG message; PeekMessageW(&message, nullptr, 0, 0, PM_REMOVE | (Some << 16));) DispatchMessageW(&message);
            Place at;
            bool otherOver = false;
            unsigned laidWide = 0, laidHigh = 0;
            {
                std::lock_guard<std::mutex> hold(lock);
                if (ended) break;
                at = asked;
                laidWide = overWide, laidHigh = overHigh;
                if (drawnOver != overs) otherOver = true, laid = over, drawnOver = overs;
            }
            if (!works || (!window && !at.on && !at.under)) continue;  // (not told of any place yet)
            // The window that it was in is gone: the next place says where the preview is now. (This one goes with it, but for its name: Windows tells a thread
            // so with its input alone, which this one never asks for.)
            if (at.within && !IsWindow(at.under)) {
                if (const HWND old = window) window = nullptr, DestroyWindow(old);
                up = false, drawn = 0, now = Place{};
                continue;
            }
            // (Not made yet, or the preview is in another window since.)
            if (!window || within != at.within || (within && holder != at.under)) {
                up = false, drawn = 0, now = Place{};
                if (!made(at, module, kind.lpszClassName)) {
                    if (!at.within || IsWindow(at.under)) works = false, InterlockedExchange(&head->wanted, 0);
                    continue;
                }
            }
            if (!at.on || at.width < 1 || at.height < 1) {
                if (up) ShowWindow(window, SW_HIDE);
                up = false, now.on = false, drawn = 0;
                continue;
            }
            const bool elsewhere = !now.sameWindow(at), other = !now.same(at) || otherOver;
            if (otherOver && !overlay(laid, laidWide, laidHigh)) cover.reset();
            const LONG slot = take();
            if (slot < 0 || (!other && head->slot[slot].number == drawn && head->writer == drawnBy)) {
                InterlockedExchange(&head->reading, -1);
                if (elsewhere && up) move(at), now = at;
                if (otherOver) drawn = 0;  // (drawn with the next picture)
                continue;
            }
            // (Sized while it is not seen, or with its new picture. A child is shown before that is drawn: what is drawn into one that is not seen is lost,
            // and till then there is what the preview had there.)
            if (elsewhere || !up) move(at);
            if (within && !up) SetWindowPos(window, HWND_TOP, 0, 0, 0, 0, SWP_NOACTIVATE | SWP_NOMOVE | SWP_NOSIZE | SWP_NOREDRAW | SWP_SHOWWINDOW), ValidateRect(window, nullptr), up = true;
            const LONG64 number = head->slot[slot].number;
            const LONG by = head->writer;
            const unsigned width = unsigned(head->slot[slot].width), height = unsigned(head->slot[slot].height);
            const unsigned char* pixel = pixels + size_t(room) * size_t(slot);
            const bool fresher = number != drawn || by != drawnBy, fine = draw(at, fresher ? pixel : nullptr, width, height);
            if (fine && fresher) {
                // (Kept for the kit, which goes on from it once the window goes: newest.)
                std::lock_guard<std::mutex> hold(lastLock);
                lastPixels.assign(pixel, pixel + size_t(width) * height * 4), lastWide = width, lastHigh = height, ++last;
            }
            InterlockedExchange(&head->reading, -1);
            if (!fine) {
                // The device is gone (a driver's update, or its reset where something held the card too long): another is made, a few times, and
                // the next picture drawn with that. Where none is to be had, the kit paints on as before.
                if (window) ShowWindow(window, SW_HIDE);
                up = false, drawn = 0;
                release();
                if (++broken > 3 || !device() || (window && !surface())) works = false, InterlockedExchange(&head->wanted, 0);
                continue;
            }
            if (!up) {
                HWND before = at.under ? GetWindow(at.under, GW_HWNDPREV) : nullptr;
                if (before == window) before = GetWindow(window, GW_HWNDPREV);
                // (Put behind one that stays on top of all, the taskbar, it would become one of those.)
                const auto onTop = [](HWND w) { return w && (GetWindowLongPtrW(w, GWL_EXSTYLE) & WS_EX_TOPMOST); };
                if (onTop(before) && !onTop(at.under)) before = nullptr;
                SetWindowPos(window, before ? before : HWND_TOP, 0, 0, 0, 0, SWP_NOACTIVATE | SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW);
                up = true;
            }
            now = at, drawn = number, drawnBy = by;
            if (fresher) ++shown;
        }
        if (window) DestroyWindow(window);
        window = nullptr;
        forget();
        release();
    }
    void release() {
        cover.reset(), picture.reset(), target.reset(), context.reset(), visual.reset(), aim.reset(), compositor.reset(), swaps.reset(), windows.reset(), graphics.reset(), card.reset();
    }
    static LRESULT CALLBACK answer(HWND hwnd, UINT message, WPARAM w, LPARAM l) {
        if (message == WM_MOUSEACTIVATE) return MA_NOACTIVATE;
        if (message == WM_ERASEBKGND) return 1;
        if (message == WM_NCHITTEST) return HTTRANSPARENT;
        // (The window that it was in is gone, and this one with it.)
        if (message == WM_NCDESTROY)
            if (Live* const live = reinterpret_cast<Live*>(GetWindowLongPtrW(hwnd, GWLP_USERDATA)); live && live->window == hwnd) live->window = nullptr, live->swaps.reset();
        return DefWindowProcW(hwnd, message, w, l);
    }
    // The window for a place: in the one that holds the preview, or right above it.
    bool made(const Place& at, HINSTANCE module, const wchar_t* kind) {
        if (const HWND old = window) window = nullptr, DestroyWindow(old);
        within = at.within, holder = at.under;
        if (within)
            // (Disabled: for the mouse it is not there. It tells the other window nothing of itself, whose thread may be busy, and waits for nothing of it.)
            window = CreateWindowExW(WS_EX_NOPARENTNOTIFY | WS_EX_NOACTIVATE, kind, L"", WS_CHILD | WS_DISABLED | WS_CLIPSIBLINGS, 0, 0, 16, 16, holder, nullptr, module, nullptr);
        else {
            // (Layered and transparent: for the mouse it is not there. Without a surface of its own: the compositor's picture is all there is in it.)
            window = CreateWindowExW(WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_NOREDIRECTIONBITMAP, kind, L"MoonRay Preview", WS_POPUP, 0, 0, 16, 16,
                                     nullptr, nullptr, module, nullptr);
            if (window) SetLayeredWindowAttributes(window, 0, 255, LWA_ALPHA);
        }
        if (!window) return false;
        SetWindowLongPtrW(window, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(this));
        return surface();
    }
    void forget() {
        if (pixels) UnmapViewOfFile(pixels);
        if (mapping) CloseHandle(mapping);
        pixels = nullptr, mapping = nullptr, room = 0;
    }
    // The newest picture's slot, held for reading; -1 where there is none.
    LONG take() {
        LONG slot;
        do {
            slot = head->newest;
            InterlockedExchange(&head->reading, slot);
        } while (slot != head->newest);
        if (slot < 0 || slot >= ModoLiveHead::Slots) return -1;
        if (!pixels || from != head->writer || serial != head->serial) {
            forget();
            from = head->writer, serial = head->serial;
            const LONG64 each = head->room;
            mapping = OpenFileMappingA(FILE_MAP_READ, FALSE, ModoLiveHead::pictures(name, from, serial).c_str());
            if (mapping) pixels = static_cast<const unsigned char*>(MapViewOfFile(mapping, FILE_MAP_READ, 0, 0, SIZE_T(each * ModoLiveHead::Slots)));
            if (!pixels) return forget(), -1;
            room = each;
        }
        const LONG64 bytes = LONG64(head->slot[slot].width) * head->slot[slot].height * 4;
        return bytes > 0 && bytes <= room ? slot : -1;
    }
    bool device() {
        const HMODULE d3d = LoadLibraryW(L"d3d11.dll"), d2d = LoadLibraryW(L"d2d1.dll"), dcomp = LoadLibraryW(L"dcomp.dll");
        if (!d3d || !d2d || !dcomp) return false;
        const auto make = reinterpret_cast<PFN_D3D11_CREATE_DEVICE>(reinterpret_cast<void*>(GetProcAddress(d3d, "D3D11CreateDevice")));
        using Factory = HRESULT(WINAPI*)(D2D1_FACTORY_TYPE, REFIID, const D2D1_FACTORY_OPTIONS*, void**);
        const auto factoryOf = reinterpret_cast<Factory>(reinterpret_cast<void*>(GetProcAddress(d2d, "D2D1CreateFactory")));
        compositorOf = reinterpret_cast<Compositor>(reinterpret_cast<void*>(GetProcAddress(dcomp, "DCompositionCreateDevice")));
        if (!make || !factoryOf || !compositorOf) return false;
        if (FAILED(make(nullptr, D3D_DRIVER_TYPE_HARDWARE, nullptr, D3D11_CREATE_DEVICE_BGRA_SUPPORT, nullptr, 0, D3D11_SDK_VERSION, card.put(), nullptr, nullptr))) return false;
        Ptr<IDXGIAdapter> adapter;
        Ptr<ID2D1Factory1> factory;
        Ptr<ID2D1Device> drawing;
        if (FAILED(card->QueryInterface(__uuidof(IDXGIDevice1), graphics.any())) || FAILED(graphics->GetAdapter(adapter.put())) ||
            FAILED(adapter->GetParent(__uuidof(IDXGIFactory2), windows.any())) ||
            FAILED(factoryOf(D2D1_FACTORY_TYPE_SINGLE_THREADED, __uuidof(ID2D1Factory1), nullptr, factory.any())) ||
            FAILED(factory->CreateDevice(graphics.get(), drawing.put())) || FAILED(drawing->CreateDeviceContext(D2D1_DEVICE_CONTEXT_OPTIONS_NONE, context.put())))
            return false;
        graphics->SetMaximumFrameLatency(1);
        context->SetAntialiasMode(D2D1_ANTIALIAS_MODE_ALIASED);  // (a picture's edges as the preview draws them)
        return true;
    }
    // What the window's pictures go to, made anew with the next of them (sized).
    bool surface() {
        if (context) context->SetTarget(nullptr);
        target.reset(), swaps.reset(), visual.reset(), aim.reset(), compositor.reset();
        return within || (SUCCEEDED(compositorOf(graphics.get(), __uuidof(IDCompositionDevice), compositor.any())) && SUCCEEDED(compositor->CreateTargetForHwnd(window, TRUE, aim.put())) &&
                          SUCCEEDED(compositor->CreateVisual(visual.put())) && SUCCEEDED(aim->SetRoot(visual.get())));
    }
    void move(const Place& at) {
        SetWindowPos(window, nullptr, at.x, at.y, at.width, at.height, SWP_NOACTIVATE | SWP_NOZORDER | SWP_NOREDRAW);
    }
    bool sized(unsigned width, unsigned height) {
        if (swaps && target && width == wide && height == high) return true;
        context->SetTarget(nullptr);
        target.reset();
        if (!swaps) {
            DXGI_SWAP_CHAIN_DESC1 d{};
            d.Width = width, d.Height = height, d.Format = DXGI_FORMAT_B8G8R8A8_UNORM, d.SampleDesc.Count = 1;
            d.BufferUsage = DXGI_USAGE_RENDER_TARGET_OUTPUT, d.BufferCount = within ? 1 : 2, d.Scaling = DXGI_SCALING_STRETCH;
            d.SwapEffect = within ? DXGI_SWAP_EFFECT_DISCARD : DXGI_SWAP_EFFECT_FLIP_SEQUENTIAL, d.AlphaMode = DXGI_ALPHA_MODE_IGNORE;
            if (within) {
                // (Nor does DXGI look at the window's messages, or at the keyboard.)
                if (FAILED(windows->CreateSwapChainForHwnd(card.get(), window, &d, nullptr, nullptr, swaps.put())) || FAILED(windows->MakeWindowAssociation(window, DXGI_MWA_NO_WINDOW_CHANGES | DXGI_MWA_NO_ALT_ENTER)))
                    return false;
            } else if (FAILED(windows->CreateSwapChainForComposition(card.get(), &d, nullptr, swaps.put())) || FAILED(visual->SetContent(swaps.get())) || FAILED(compositor->Commit()))
                return false;
        } else if (FAILED(swaps->ResizeBuffers(0, width, height, DXGI_FORMAT_UNKNOWN, 0)))
            return false;
        Ptr<IDXGISurface> surface;
        if (FAILED(swaps->GetBuffer(0, __uuidof(IDXGISurface), surface.any()))) return false;
        D2D1_BITMAP_PROPERTIES1 p{};
        p.pixelFormat.format = DXGI_FORMAT_B8G8R8A8_UNORM, p.pixelFormat.alphaMode = D2D1_ALPHA_MODE_IGNORE;
        p.dpiX = p.dpiY = 96.0f, p.bitmapOptions = D2D1_BITMAP_OPTIONS(D2D1_BITMAP_OPTIONS_TARGET | D2D1_BITMAP_OPTIONS_CANNOT_DRAW);
        if (FAILED(context->CreateBitmapFromDxgiSurface(surface.get(), &p, target.put()))) return false;
        context->SetTarget(target.get());
        wide = width, high = height;
        return true;
    }
    // The picture that lies over the others (lay).
    bool overlay(const std::vector<unsigned char>& pixel, unsigned width, unsigned height) {
        cover.reset();
        if (pixel.empty()) return true;
        D2D1_BITMAP_PROPERTIES1 p{};
        p.pixelFormat.format = DXGI_FORMAT_B8G8R8A8_UNORM, p.pixelFormat.alphaMode = D2D1_ALPHA_MODE_PREMULTIPLIED;
        p.dpiX = p.dpiY = 96.0f;
        return SUCCEEDED(context->CreateBitmap(D2D1_SIZE_U{width, height}, pixel.data(), width * 4, &p, cover.put()));
    }
    // pixel: the next picture; null: the last one again, somewhere else or under something else.
    bool draw(const Place& at, const unsigned char* pixel, unsigned width, unsigned height) {
        if (!sized(unsigned(at.width), unsigned(at.height))) return false;
        const D2D1_SIZE_U size{width, height};
        if (!picture || held.width != width || held.height != height) {
            D2D1_BITMAP_PROPERTIES1 p{};
            p.pixelFormat.format = DXGI_FORMAT_R8G8B8A8_UNORM, p.pixelFormat.alphaMode = D2D1_ALPHA_MODE_IGNORE;
            p.dpiX = p.dpiY = 96.0f;
            if (FAILED(context->CreateBitmap(size, nullptr, 0, &p, picture.put()))) return false;
            held = size;
        }
        if (pixel && FAILED(picture->CopyFromMemory(nullptr, pixel, width * 4))) return false;
        context->BeginDraw();
        const D2D1_COLOR_F around{float(at.around >> 16 & 255) / 255.0f, float(at.around >> 8 & 255) / 255.0f, float(at.around & 255) / 255.0f, 1.0f};
        context->Clear(&around);
        const D2D1_RECT_F to{at.left, at.top, at.left + at.across, at.top + at.down};
        context->DrawBitmap(picture.get(), &to, 1.0f, D2D1_INTERPOLATION_MODE_LINEAR, nullptr, nullptr);
        if (cover) context->DrawBitmap(cover.get(), nullptr, 1.0f, D2D1_INTERPOLATION_MODE_NEAREST_NEIGHBOR, nullptr, nullptr);
        if (FAILED(context->EndDraw(nullptr, nullptr))) return false;
        // (Not waited for: Windows shows the newest at its next turn.)
        return SUCCEEDED(swaps->Present(0, 0));
    }

    const std::string name;
    HANDLE control = nullptr, fresh = nullptr, wake = nullptr, gone = nullptr, mapping = nullptr;
    ModoLiveHead* head = nullptr;
    const unsigned char* pixels = nullptr;
    LONG64 room = 0;
    LONG from = 0, serial = 0;
    HWND window = nullptr, holder = nullptr;  // within: the one it is a child of
    bool within = false;
    std::thread worker;
    std::mutex lock, lastLock;
    Place asked;
    std::vector<unsigned char> over, lastPixels;
    unsigned overWide = 0, overHigh = 0, overs = 0, lastWide = 0, lastHigh = 0;
    std::atomic<long long> last{0};
    bool ended = false;
    std::atomic<bool> works{false};
    std::atomic<long long> shown{0};
    using Compositor = HRESULT(WINAPI*)(IDXGIDevice*, REFIID, void**);
    Compositor compositorOf = nullptr;
    Ptr<ID3D11Device> card;
    Ptr<IDXGIDevice1> graphics;
    Ptr<IDXGIFactory2> windows;
    Ptr<IDXGISwapChain1> swaps;
    Ptr<IDCompositionDevice> compositor;
    Ptr<IDCompositionTarget> aim;
    Ptr<IDCompositionVisual> visual;
    Ptr<ID2D1DeviceContext> context;
    Ptr<ID2D1Bitmap1> target, picture, cover;
    unsigned wide = 0, high = 0, broken = 0;
    D2D1_SIZE_U held{0, 0};
};
}  // namespace

// name: what the renderers are told of it (MOONRAY_MODO_LIVE). The window is there from then on, unseen.
extern "C" __declspec(dllexport) void* MR_live_open(const char* name) {
    try {
        return name && *name ? new Live(name) : nullptr;
    } catch (...) {}
    return nullptr;
}
// place: the window on the screen (x, y, width, height) and the picture in it (the same four), in the screen's own pixels. under: the window it
// goes right above; around: the colour beside the picture, 0xrrggbb. on: it is up from the next picture on, which come here in place of the usual
// way (1: a drag) or beside it (2); 0: it goes. 0 where it cannot draw.
extern "C" __declspec(dllexport) int MR_live_place(void* live, const double* place, void* under, unsigned around, int on) {
    if (!live || !place) return 0;
    Place at;
    at.x = int(place[0]), at.y = int(place[1]), at.width = int(place[2]), at.height = int(place[3]);
    at.left = float(place[4]), at.top = float(place[5]), at.across = float(place[6]), at.down = float(place[7]);
    at.under = static_cast<HWND>(under), at.around = around, at.on = on < 0 ? 0 : on > 2 ? 1 : on;
    return static_cast<Live*>(live)->put(at) ? 1 : 0;
}
// The same as a child of the window that holds the preview, x and y from that one's own corner; with on 0 it is made there, unseen, if it is not yet. 0 where
// it cannot draw, or where that window paints over its children.
extern "C" __declspec(dllexport) int MR_live_within(void* live, const double* place, void* holder, unsigned around, int on) {
    if (!live || !place || !holder || !(GetWindowLongPtrW(static_cast<HWND>(holder), GWL_STYLE) & WS_CLIPCHILDREN)) return 0;
    Place at;
    at.x = int(place[0]), at.y = int(place[1]), at.width = int(place[2]), at.height = int(place[3]);
    at.left = float(place[4]), at.top = float(place[5]), at.across = float(place[6]), at.down = float(place[7]);
    at.under = static_cast<HWND>(holder), at.within = true, at.around = around, at.on = on < 0 ? 0 : on > 2 ? 1 : on;
    return static_cast<Live*>(live)->put(at) ? 1 : 0;
}
// How many pictures it has shown since it was last put on; -1: it cannot draw here, and the kit paints them.
extern "C" __declspec(dllexport) long long MR_live_shown(void* live) { return live ? static_cast<Live*>(live)->pictures() : -1; }
// No more pictures asked of the renderer; what is shown stays until it is put off.
extern "C" __declspec(dllexport) void MR_live_enough(void* live) {
    if (live) static_cast<Live*>(live)->enough();
}
// What lies over the picture, as large as the window, 32 bits a pixel, its colours multiplied by its alpha (null: nothing).
extern "C" __declspec(dllexport) void MR_live_over(void* live, const unsigned char* pixels, unsigned width, unsigned height, unsigned stride) {
    try {
        if (live) static_cast<Live*>(live)->lay(pixels, width, height, stride);
    } catch (...) {}
}
// The last picture shown (red, green, blue and one more, rows top to bottom), where to has room for it: its number since the window was last put
// on, 0 where there is none; its size.
extern "C" __declspec(dllexport) long long MR_live_last(void* live, unsigned char* to, unsigned long long most, unsigned* width, unsigned* height) {
    return live ? static_cast<Live*>(live)->newest(to, most, width, height) : 0;
}
extern "C" __declspec(dllexport) void MR_live_close(void* live) { delete static_cast<Live*>(live); }
