// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A click in the preview, for the plugin's Python: the surface under the pointer (MR_pick, moonray_modo/focus.py hit) and
// the outline of the mesh it selects (MR_outline, moonray_modo/selection_outline.py). In Python the first click near a mesh
// sorted all of its faces, tens of seconds of a ship's hull of millions, and a mesh of over 400,000 faces was given no
// outline at all (the user, 2026-12-29). Here every triangle a ray may meet is tried, on all of the machine's threads,
// with nothing worked out beforehand and nothing kept. The same arithmetic as the Python, in doubles.
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <exception>
#include <limits>
#include <memory>
#include <mutex>
#include <thread>
#include <vector>

namespace {
// As focus.py has them (its ctypes structures): change both together.
struct Mesh {
    const float* points;                // 3 each
    const std::int32_t* corners;        // each face's points in turn
    const std::int32_t* counts;         // how many each face has
    const unsigned char* gone;          // a byte a face: not there (null: all are)
    const double* placements;           // 16 each, a point placed as p . R + T
    long long pointCount, cornerCount, faceCount, placementCount;
    double low[3], high[3];             // the box of its points
    double after;                       // what is met no further than this is passed over
};
struct Hit {
    double depth;
    long long mesh, placement, face;
};

// A placement whose box the ray enters: where, and the ray in the mesh's own space.
struct Entered {
    double at, o[3], d[3];
    long long mesh, placement;
};

// Faces are handed to the threads this many at a time.
constexpr long long PIECE = 16384;

// The inverse of the 3 x 3 part of a placement; false where it is flat (focus.inverse).
bool inverse(const double* m, double* out) {
    const double a = m[0], b = m[1], c = m[2], d = m[4], e = m[5], f = m[6], g = m[8], h = m[9], i = m[10];
    const double det = a * (e * i - f * h) - b * (d * i - f * g) + c * (d * h - e * g);
    if (!std::isfinite(det) || std::fabs(det) < 1e-18) return false;
    const double held[9] = {(e * i - f * h) / det, (c * h - b * i) / det, (b * f - c * e) / det,
                            (f * g - d * i) / det, (a * i - c * g) / det, (c * d - a * f) / det,
                            (d * h - e * g) / det, (b * g - a * h) / det, (a * e - b * d) / det};
    std::copy(held, held + 9, out);
    return true;
}

// Where a ray enters a box, 0 where it starts inside; below 0 where it does not (focus.box_entry).
double entry(const double* o, const double* d, const double* low, const double* high) {
    double start = 0.0, end = std::numeric_limits<double>::infinity();
    for (int k = 0; k < 3; ++k) {
        if (std::fabs(d[k]) < 1e-12) {
            if (o[k] < low[k] || o[k] > high[k]) return -1.0;
            continue;
        }
        double one = (low[k] - o[k]) / d[k], two = (high[k] - o[k]) / d[k];
        if (one > two) std::swap(one, two);
        start = std::max(start, one);
        end = std::min(end, two);
        if (start > end) return -1.0;
    }
    return start;
}

bool before(const Hit& a, const Hit& b) {
    if (a.depth != b.depth) return a.depth < b.depth;
    if (a.mesh != b.mesh) return a.mesh < b.mesh;
    if (a.placement != b.placement) return a.placement < b.placement;
    return a.face < b.face;
}

int threadsOf(int asked) { return asked > 0 ? asked : int(std::max(1u, std::thread::hardware_concurrency())); }

// work(which) by that many threads at once, this one among them; fewer where no more can be had.
template <class Work> void together(int threads, const Work& work) {
    std::vector<std::thread> pool;
    try {
        pool.reserve(std::size_t(threads));
        for (int t = 1; t < threads; ++t) pool.emplace_back(work, t);
    } catch (const std::exception&) {}
    work(0);
    for (std::thread& thread : pool) thread.join();
}
}

// The nearest surface a ray meets: meshes (Mesh), the ray's start and direction in the scene's space, out what it met, its depth
// in lengths of the direction. A face of more than three corners is a fan from its first, as focus.hit has them. 1 where
// there is one, 0 for none, -1 where it cannot be told. threads <= 0: all of the machine's.
extern "C" __declspec(dllexport) int MR_pick(const Mesh* meshes, long long count, const double* eye, const double* direction, int threads,
                                             Hit* out) {
    try {
        std::vector<Entered> entered;
        for (long long index = 0; index < count; ++index) {
            const Mesh& mesh = meshes[index];
            if (!mesh.faceCount || !mesh.pointCount) continue;
            for (long long number = 0; number < mesh.placementCount; ++number) {
                const double* m = mesh.placements + 16 * number;
                double back[9];
                if (!inverse(m, back)) continue;
                Entered held;
                const double moved[3] = {eye[0] - m[12], eye[1] - m[13], eye[2] - m[14]};
                for (int k = 0; k < 3; ++k) {
                    held.o[k] = moved[0] * back[k] + moved[1] * back[3 + k] + moved[2] * back[6 + k];
                    held.d[k] = direction[0] * back[k] + direction[1] * back[3 + k] + direction[2] * back[6 + k];
                }
                held.at = entry(held.o, held.d, mesh.low, mesh.high);
                if (!(held.at >= 0.0)) continue;
                held.mesh = index;
                held.placement = number;
                entered.push_back(held);
            }
        }
        // Nearest first: what a box beyond a surface already met holds is not looked at.
        std::stable_sort(entered.begin(), entered.end(), [](const Entered& a, const Entered& b) { return a.at < b.at; });
        struct Task { std::size_t entered; long long from, to; };
        std::vector<Task> tasks;
        for (std::size_t i = 0; i < entered.size(); ++i) {
            const long long faces = meshes[entered[i].mesh].faceCount;
            for (long long from = 0; from < faces; from += PIECE) tasks.push_back({i, from, std::min(faces, from + PIECE)});
        }
        // Where each piece of a mesh's faces starts among its corners, worked out by the first thread that needs it.
        std::unique_ptr<std::once_flag[]> once(new std::once_flag[std::size_t(std::max(1LL, count))]);
        std::vector<std::vector<long long>> starts(static_cast<std::size_t>(count));
        std::atomic<std::size_t> next{0};
        std::atomic<double> nearest{std::numeric_limits<double>::infinity()};
        std::atomic<bool> wrong{false};
        std::mutex telling;
        Hit best{std::numeric_limits<double>::infinity(), -1, -1, -1};
        const auto search = [&](int) {
            Hit own{std::numeric_limits<double>::infinity(), -1, -1, -1};
            try {
                for (std::size_t at; !wrong && (at = next.fetch_add(1)) < tasks.size();) {
                    const Task& task = tasks[at];
                    const Entered& ray = entered[task.entered];
                    if (ray.at > nearest.load(std::memory_order_relaxed)) break;       // and so all after it
                    const Mesh& mesh = meshes[ray.mesh];
                    std::vector<long long>& begin = starts[std::size_t(ray.mesh)];
                    std::call_once(once[std::size_t(ray.mesh)], [&] {
                        long long sum = 0;
                        for (long long f = 0; f < mesh.faceCount; ++f) {
                            if (f % PIECE == 0) begin.push_back(sum);
                            if (mesh.counts[f] < 0) { wrong = true; return; }
                            sum += mesh.counts[f];
                        }
                        if (sum > mesh.cornerCount) wrong = true;
                    });
                    if (wrong) break;
                    const double ox = ray.o[0], oy = ray.o[1], oz = ray.o[2], dx = ray.d[0], dy = ray.d[1], dz = ray.d[2];
                    const std::uint32_t points = std::uint32_t(std::min(mesh.pointCount, 0x7fffffffLL));
                    const std::int32_t* corner = mesh.corners + begin[std::size_t(task.from / PIECE)];
                    double limit = std::min(own.depth, nearest.load(std::memory_order_relaxed));
                    for (long long f = task.from; f < task.to; corner += mesh.counts[f], ++f) {
                        const std::int32_t sides = mesh.counts[f];
                        if (sides < 3 || (mesh.gone && mesh.gone[f])) continue;
                        if (std::uint32_t(corner[0]) >= points || std::uint32_t(corner[1]) >= points) { wrong = true; break; }
                        const float* a = mesh.points + 3LL * corner[0];
                        const double ax = a[0], ay = a[1], az = a[2];
                        const float* b = mesh.points + 3LL * corner[1];
                        for (std::int32_t n = 2; n < sides; ++n) {
                            if (std::uint32_t(corner[n]) >= points) { wrong = true; break; }
                            const float* c = mesh.points + 3LL * corner[n];
                            const double e1x = b[0] - ax, e1y = b[1] - ay, e1z = b[2] - az;
                            const double e2x = c[0] - ax, e2y = c[1] - ay, e2z = c[2] - az;
                            b = c;
                            const double px = dy * e2z - dz * e2y, py = dz * e2x - dx * e2z, pz = dx * e2y - dy * e2x;
                            const double det = e1x * px + e1y * py + e1z * pz;
                            if (det > -1e-14 && det < 1e-14) continue;
                            const double tx = ox - ax, ty = oy - ay, tz = oz - az;
                            const double s = (tx * px + ty * py + tz * pz) / det;
                            if (!(s >= 0.0 && s <= 1.0)) continue;
                            const double qx = ty * e1z - tz * e1y, qy = tz * e1x - tx * e1z, qz = tx * e1y - ty * e1x;
                            const double w = (dx * qx + dy * qy + dz * qz) / det;
                            if (!(w >= 0.0 && s + w <= 1.0)) continue;
                            const double t = (e2x * qx + e2y * qy + e2z * qz) / det;
                            if (t > 1e-6 && t > mesh.after && t <= limit) {
                                const Hit found{t, ray.mesh, ray.placement, f};
                                if (before(found, own)) own = found;
                                limit = std::min(limit, t);
                            }
                        }
                        if (wrong) break;
                    }
                    for (double held = nearest; own.depth < held && !nearest.compare_exchange_weak(held, own.depth);) {}
                }
            } catch (const std::exception&) { wrong = true; }
            std::lock_guard<std::mutex> held(telling);
            if (own.mesh >= 0 && before(own, best)) best = own;
        };
        together(int(std::min<std::size_t>(std::size_t(threadsOf(threads)), tasks.size())), search);
        if (wrong) return -1;
        if (best.mesh < 0) return 0;
        *out = best;
        return 1;
    } catch (const std::exception&) { return -1; }
}

// The outline around a mesh in the picture: a band of colour, that many pixels wide, around the shape its faces fill, all else
// clear (out: width x height pixels). view: a point of the mesh to the camera's own axes (3 rows of 4: x, y, z and what is
// added), what those are multiplied by and moved by in the picture (kx, bx, ky, by), the film's offsets (ox, oy), the pixels'
// aspect, and the focal length, 0 for an orthographic camera (selection_outline._view). A face with a corner behind the camera
// is left out. A pixel is in the shape where its middle is, as Qt fills; a mesh too thin or too far away to hold the middle of
// any is marked by its points. How many pixels the shape has, or -1 where it cannot be told.
extern "C" __declspec(dllexport) long long MR_outline(const float* points, long long pointCount, const std::int32_t* corners, long long cornerCount,
                                                      const std::int32_t* counts, long long faceCount, const unsigned char* gone,
                                                      const double* view, int width, int height, int band, std::uint32_t colour,
                                                      std::uint32_t* out, int threads) {
    if (width <= 0 || height <= 0 || band < 0) return -1;
    try {
        const std::size_t pixels = std::size_t(width) * std::size_t(height);
        std::vector<long long> starts;
        long long sum = 0;
        for (long long f = 0; f < faceCount; ++f) {
            if (f % PIECE == 0) starts.push_back(sum);
            if (counts[f] < 0) return -1;
            sum += counts[f];
        }
        if (sum > cornerCount) return -1;
        const double *x = view, *y = view + 4, *z = view + 8;
        const double kx = view[12], bx = view[13], ky = view[14], by = view[15], ox = view[16], oy = view[17], aspect = view[18], focal = view[19];
        // A point of the mesh in the picture, in pixels; false behind the camera.
        const auto place = [&](std::int32_t index, double& u, double& v) {
            const float* p = points + 3LL * index;
            const double px = p[0], py = p[1], pz = p[2];
            double lx = px * x[0] + py * x[1] + pz * x[2] + x[3], ly = px * y[0] + py * y[1] + pz * y[2] + y[3];
            if (focal > 0.0) {
                const double lz = px * z[0] + py * z[1] + pz * z[2] + z[3];
                if (!(lz <= -1e-6)) return false;
                const double scale = focal / -lz;
                lx *= scale;
                ly *= scale;
            }
            u = kx * (lx - ox) + bx;
            v = ky * (ly * aspect - oy) + by;
            return std::isfinite(u) && std::isfinite(v);
        };
        // Each thread fills a mask of its own, a byte a pixel, and they are laid together eight at a time.
        std::vector<std::uint64_t> whole((pixels + 7) / 8, 0);
        unsigned char* const mask = reinterpret_cast<unsigned char*>(whole.data());
        std::atomic<std::size_t> next{0};
        std::atomic<bool> wrong{false};
        std::mutex telling;
        const auto fill = [&](int) {
            try {
                std::vector<std::uint64_t> held((pixels + 7) / 8, 0);
                unsigned char* const own = reinterpret_cast<unsigned char*>(held.data());
                std::vector<double> us, vs, crossed;
                for (std::size_t piece; !wrong && (piece = next.fetch_add(1)) < starts.size();) {
                    const long long from = (long long)piece * PIECE, to = std::min(faceCount, from + PIECE);
                    const std::int32_t* corner = corners + starts[piece];
                    for (long long f = from; f < to; corner += counts[f], ++f) {
                        const std::size_t sides = std::size_t(counts[f]);
                        if (sides < 3 || (gone && gone[f])) continue;
                        us.resize(sides);
                        vs.resize(sides);
                        bool seen = true;
                        for (std::size_t i = 0; i < sides && seen; ++i) {
                            if (corner[i] < 0 || corner[i] >= pointCount) { wrong = true; return; }
                            seen = place(corner[i], us[i], vs[i]);
                        }
                        if (!seen) continue;
                        const double top = *std::min_element(vs.begin(), vs.end()), bottom = *std::max_element(vs.begin(), vs.end());
                        // The rows whose middles are in its height.
                        const int first = int(std::min(double(height), std::max(0.0, std::ceil(top - 0.5))));
                        const int last = int(std::max(-1.0, std::min(double(height), std::ceil(bottom - 0.5)) - 1.0));
                        for (int row = first; row <= last; ++row) {
                            const double middle = row + 0.5;
                            crossed.clear();
                            for (std::size_t i = 0, j = sides - 1; i < sides; j = i++)
                                if ((vs[i] <= middle) != (vs[j] <= middle)) crossed.push_back(us[i] + (middle - vs[i]) * (us[j] - us[i]) / (vs[j] - vs[i]));
                            if (crossed.size() == 2) { if (crossed[0] > crossed[1]) std::swap(crossed[0], crossed[1]); }
                            else std::sort(crossed.begin(), crossed.end());
                            for (std::size_t i = 0; i + 1 < crossed.size(); i += 2) {
                                const int left = int(std::min(double(width), std::max(0.0, std::ceil(crossed[i] - 0.5))));
                                const int right = int(std::max(0.0, std::min(double(width), std::ceil(crossed[i + 1] - 0.5))));
                                if (right > left) std::fill_n(own + (std::ptrdiff_t(row) * width + left), right - left, (unsigned char)1);
                            }
                        }
                    }
                }
                std::lock_guard<std::mutex> one(telling);
                for (std::size_t i = 0; i < whole.size(); ++i) whole[i] |= held[i];
            } catch (const std::exception&) { wrong = true; }
        };
        together(int(std::min<std::size_t>(std::size_t(threadsOf(threads)), std::max<std::size_t>(1, starts.size()))), fill);
        if (wrong) return -1;
        long long filled = std::count(mask, mask + pixels, (unsigned char)1);
        if (!filled) {
            // Those of the faces that are there, not every point the mesh has.
            const std::int32_t* corner = corners;
            for (long long f = 0; f < faceCount; corner += counts[f], ++f) {
                if (counts[f] < 3 || (gone && gone[f])) continue;
                for (std::int32_t i = 0; i < counts[f]; ++i) {
                    double u, v;
                    if (corner[i] < 0 || corner[i] >= pointCount) return -1;
                    if (place(corner[i], u, v) && u >= 0.0 && u < width && v >= 0.0 && v < height)
                        mask[std::size_t(v) * std::size_t(width) + std::size_t(u)] = 1;
                }
            }
            filled = std::count(mask, mask + pixels, (unsigned char)1);
        }
        std::fill_n(out, pixels, 0u);
        // The shape grown by a disc, less itself: laid about each pixel at its edge.
        std::vector<int> reach;
        for (int dy = -band; dy <= band; ++dy) {
            int across = 0;
            while ((across + 1) * (across + 1) + dy * dy <= band * band + 1 && across < band) ++across;
            reach.push_back(across);
        }
        for (int row = 0; row < height; ++row) {
            const unsigned char* line = mask + std::size_t(row) * std::size_t(width);
            for (int column = 0; column < width; ++column) {
                if (!line[column]) continue;
                if ((column == 0 || line[column - 1]) && (column + 1 == width || line[column + 1]) && (row == 0 || line[column - width]) &&
                    (row + 1 == height || line[column + width])) continue;
                for (int dy = std::max(-band, -row); dy <= std::min(band, height - 1 - row); ++dy) {
                    const int across = reach[std::size_t(dy + band)];
                    const std::size_t start = std::size_t(row + dy) * std::size_t(width);
                    for (int to = std::max(0, column - across); to <= std::min(width - 1, column + across); ++to)
                        if (!mask[start + std::size_t(to)]) out[start + std::size_t(to)] = colour;
                }
            }
        }
        return filled;
    } catch (const std::exception&) { return -1; }
}
