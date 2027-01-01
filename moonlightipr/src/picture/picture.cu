// SPDX-License-Identifier: Apache-2.0
// Copyright (c) 2026 Raphael Tobar. MoonLightIPR is not affiliated with DreamWorks Animation; see moonlightipr/NOTICE.md.
// What is done with a picture between the renderer and the screen, on the graphics card: a thread a pixel (card_picture.h). The
// processor did it, the picture across the bus six times for it and one thread going through its pixels three times. Compiled with precise
// arithmetic (tools/compile_moonlightipr_ptx.py --precise), so that the numbers are the ones the processor works out.

namespace {

// The larger of a value and nothing as std::max has it, which keeps a value that is no number.
__device__ __forceinline__ float positive(float v) { return v < 0.0f ? 0.0f : v; }
__device__ __forceinline__ unsigned thread() { return blockIdx.x * blockDim.x + threadIdx.x; }

// Where a pixel lies between the middles of the cells it is laid over from (rhea/lens_glow.h's row): the cell before it, and how far to the next.
__device__ __forceinline__ unsigned between(unsigned pixel, unsigned size, unsigned cells, float& way) {
    const float s = (float(pixel) + 0.5f) / float(size) - 0.5f, last = float(cells - 1), at = s < 0.0f ? 0.0f : s > last ? last : s;
    const unsigned most = cells > 1 ? cells - 2 : 0u, cell = unsigned(at) < most ? unsigned(at) : most;
    way = at - float(cell);
    return cell;
}

// How a difference shows on the screen (Renderer::Impl::shown).
__device__ __forceinline__ float shown(float value) {
    const float squeezed = positive(value) / (1.0f + positive(value));
    return squeezed <= 0.0031308f ? 12.92f * squeezed : 1.055f * powf(squeezed, 1.0f / 2.4f) - 0.055f;
}

}

// The light alone: the picture divided by its surfaces' colour, which is never quite nothing (floor).
extern "C" __global__ void pictureLight(const float4* picture, const float4* colour, float4* light, unsigned count, float floor) {
    const unsigned i = thread();
    if (i >= count) return;
    const float4 p = picture[i], c = colour[i];
    light[i] = make_float4(p.x / (positive(c.x) + floor), p.y / (positive(c.y) + floor), p.z / (positive(c.z) + floor), p.w);
}

// The same with the light of a glitter's flakes parted from it (Keep Metallic Flakes): their sum over the samples as a mean (light), the
// picture without it (rest) and that mean alone (own), both divided by the colour where there is one. taken: the samples a square of the
// picture took, where it was judged clean before the rest of it (0: as many as all, or none: no square was).
extern "C" __global__ void pictureParted(const float4* picture, const float4* colour, const float4* flakes, const unsigned* taken, unsigned samples, unsigned width,
                                         unsigned count, unsigned square, unsigned columns, float floor, float4* light, float4* rest, float4* own) {
    const unsigned i = thread();
    if (i >= count) return;
    const unsigned held = taken ? taken[(i / width / square) * columns + (i % width) / square] : 0u;
    const float many = float(held ? held : samples);
    const float4 p = picture[i], f = flakes[i], m = make_float4(f.x / many, f.y / many, f.z / many, f.w);
    float4 r = make_float4(p.x - m.x, p.y - m.y, p.z - m.z, p.w), o = m;
    if (colour) {
        const float4 c = colour[i];
        const float x = positive(c.x) + floor, y = positive(c.y) + floor, z = positive(c.z) + floor;
        r.x /= x, r.y /= y, r.z /= z;
        o.x /= x, o.y /= y, o.z /= z;
    }
    light[i] = m, rest[i] = r, own[i] = o;
}

// Where what each pixel shows was in the picture before this one: how far it has come since, in pixels, by how deep it lies (the normals' fourth number; 0: as
// far off as the sky) and by where the camera stood. now, was: each an eye, the half of its picture's width and of its height, and the way it looks, one long.
// moved: for each instance (the albedos' fourth number, from one) which of the ways back is its own, from one, 0 for one that stands; null where all do. A way
// back takes a place on it, as it is now, to where that was (twelve numbers, row by row).
struct Frame {
    float eye[3], u[3], v[3], w[3];
};
extern "C" __global__ void pictureFlow(const float4* normals, const float4* albedos, const unsigned* moved, const float* back, unsigned width, unsigned count, Frame now,
                                       Frame was, float2* flow) {
    const unsigned i = thread();
    if (i >= count) return;
    const unsigned height = count / width, x = i % width, y = i / width;
    const float a = 2.0f * (float(x) + 0.5f) / float(width) - 1.0f, b = 2.0f * (float(y) + 0.5f) / float(height) - 1.0f, deep = normals[i].w;
    const unsigned of = unsigned(albedos[i].w), which = moved && of && deep > 0.0f ? moved[of - 1] : 0u;
    float p[3], q[3], uu = 0, vv = 0, du = 0, dv = 0, dw = 0;
    for (int k = 0; k < 3; ++k) {
        const float way = now.w[k] + a * now.u[k] + b * now.v[k];
        p[k] = now.eye[k] + deep * way, q[k] = deep > 0.0f ? (now.eye[k] - was.eye[k]) + deep * way : way;
    }
    if (which) {
        const float* m = back + 12 * (which - 1);
        for (int k = 0; k < 3; ++k) q[k] = m[4 * k] * p[0] + m[4 * k + 1] * p[1] + m[4 * k + 2] * p[2] + (m[4 * k + 3] - was.eye[k]);
    }
    for (int k = 0; k < 3; ++k) uu += was.u[k] * was.u[k], vv += was.v[k] * was.v[k], du += q[k] * was.u[k], dv += q[k] * was.v[k], dw += q[k] * was.w[k];
    float2 to = make_float2(0.0f, 0.0f);
    if (dw > 1e-6f) to = make_float2(0.5f * float(width) * (a - du / (uu * dw)), 0.5f * float(height) * (b - dv / (vv * dw)));
    flow[i] = to;
}

// The light of a glitter's flakes (pictureParted's own) spread over the surface that shows them, for a picture that passes, a drag's: the denoiser run a
// second time for it took 12 of the 53 ms such a picture took, and half of that light stays as it was rendered all the same (kept, below). Five by
// five places, step apart, those of the same surface: as much facing one way and of one colour as they are. Two runs, at one and at three.
extern "C" __global__ void pictureSpread(const float4* own, const float4* colour, const float4* normal, unsigned width, unsigned count, int step, float4* spread) {
    const unsigned i = thread();
    if (i >= count) return;
    const int x = int(i % width), y = int(i / width), high = int(count / width);
    const float4 c = colour[i], n = normal[i];
    const float share[3] = {6.0f / 16.0f, 4.0f / 16.0f, 1.0f / 16.0f};
    float sum[3] = {0.0f, 0.0f, 0.0f}, all = 0.0f;
    for (int down = -2; down <= 2; ++down)
        for (int across = -2; across <= 2; ++across) {
            const int u = x + across * step, v = y + down * step;
            if (u < 0 || v < 0 || u >= int(width) || v >= high) continue;
            const size_t k = size_t(v) * width + size_t(u);
            const float4 p = own[k], a = colour[k], b = normal[k];
            const float facing = n.x * b.x + n.y * b.y + n.z * b.z, long2 = (n.x * n.x + n.y * n.y + n.z * n.z) * (b.x * b.x + b.y * b.y + b.z * b.z);
            const float other = fabsf(a.x - c.x) + fabsf(a.y - c.y) + fabsf(a.z - c.z);
            if (facing * facing < 0.81f * long2 || facing < 0.0f || other > 0.15f) continue;
            const float w = share[across < 0 ? -across : across] * share[down < 0 ? -down : down];
            sum[0] += w * p.x, sum[1] += w * p.y, sum[2] += w * p.z, all += w;
        }
    // (Its own place is of its own surface.)
    spread[i] = all > 0.0f ? make_float4(sum[0] / all, sum[1] / all, sum[2] / all, own[i].w) : own[i];
}

// And back: the denoised light by the colour again (none: it was denoised as it is), a share of the flakes' light as rendered and the rest
// of it denoised (light, cleaned: pictureParted's; none), and the picture's own detail where its noise there allows
// (Renderer::Impl::keepDetail: noise a number for each square of the picture, none where nothing is kept).
extern "C" __global__ void pictureBack(float4* denoised, const float4* colour, const float4* picture, const float* noise, unsigned width, unsigned count,
                                       unsigned square, unsigned columns, float floor, float most, float step, const float4* light, const float4* cleaned, float kept) {
    const unsigned i = thread();
    if (i >= count) return;
    float4 v = denoised[i];
    float by[3] = {1.0f, 1.0f, 1.0f};
    if (colour) {
        const float4 c = colour[i];
        by[0] = positive(c.x) + floor, by[1] = positive(c.y) + floor, by[2] = positive(c.z) + floor;
        v.x *= by[0], v.y *= by[1], v.z *= by[2];
    }
    if (light) {
        const float4 m = light[i], q = cleaned[i];
        v.x += kept * m.x + (1.0f - kept) * q.x * by[0], v.y += kept * m.y + (1.0f - kept) * q.y * by[1], v.z += kept * m.z + (1.0f - kept) * q.z * by[2];
    }
    if (noise) {
        const float held = noise[(i / width / square) * columns + (i % width) / square];
        if (!(held < 0.0f)) {
            const float least = held < 1e-6f ? 1e-6f : held, allowed = step / least, share = allowed < most ? allowed : most;
            if (share > 0.0f) {
                const float4 p = picture[i];
                v.x += share * (p.x - v.x), v.y += share * (p.y - v.y), v.z += share * (p.z - v.z);
            }
        }
    }
    denoised[i] = v;
}

// Three floats a pixel, as the kit takes a picture it converts itself.
extern "C" __global__ void pictureThrees(const float4* picture, float* out, unsigned count) {
    const unsigned i = thread();
    if (i >= count) return;
    const float4 p = picture[i];
    out[3 * size_t(i)] = p.x, out[3 * size_t(i) + 1] = p.y, out[3 * size_t(i) + 2] = p.z;
}

// The light of a picture's cells, size x size pixels each and across of them in a row, added up over their pixels: a thread a cell, three
// floats each (rhea/lens_glow.h's of, whose sums these are).
extern "C" __global__ void pictureCells(const float4* picture, unsigned width, unsigned height, unsigned wide, unsigned size, unsigned across, unsigned count,
                                        float* sums) {
    const unsigned i = thread();
    if (i >= count) return;
    const unsigned x0 = (i % across) * size, y0 = (i / across) * size;
    const unsigned x1 = x0 + size < width ? x0 + size : width, y1 = y0 + size < height ? y0 + size : height;
    float r = 0.0f, g = 0.0f, b = 0.0f;
    for (unsigned y = y0; y < y1; ++y)
        for (unsigned x = x0; x < x1; ++x) {
            const float4 p = picture[size_t(y) * wide + x];
            const float all = p.x + p.y + p.z;
            if (all > 0.0f && all < 1e30f) r += p.x, g += p.y, b += p.z;
        }
    sums[3 * i] = r, sums[3 * i + 1] = g, sums[3 * i + 2] = b;
}

// Ready to draw: through the display's table (session/display_lut.h's apply), RGBA bytes, rows top to bottom. wide: how long the picture's own
// rows are, of which width are shown. laid: light laid over it first, three floats for each of its cells (pictureCells; none), of its own light
// the share keptR, keptG, keptB staying where it is.
extern "C" __global__ void pictureDrawn(const float4* picture, const uchar4* lattice, unsigned n, float k, float scale, unsigned width, unsigned height, unsigned wide,
                                        uchar4* out, const float* laid, unsigned size, unsigned across, unsigned down, float keptR, float keptG, float keptB) {
    const unsigned i = thread();
    if (i >= width * height) return;
    const float4 p = picture[size_t(i / width) * wide + i % width];
    float value[3] = {p.x, p.y, p.z};
    if (laid) {
        const float kept[3] = {keptR, keptG, keptB};
        float f, g;
        const unsigned row = between(i / width, size, down, f), column = between(i % width, size, across, g);
        const float *a = laid + (size_t(row) * across + column) * 3, *b = a + (down > 1 ? size_t(across) * 3 : 0);
        const unsigned next = across > 1 ? 3 : 0;
        for (int c = 0; c < 3; ++c) {
            const float here = a[c] + f * (b[c] - a[c]), there = a[next + c] + f * (b[next + c] - a[next + c]);
            value[c] = value[c] * kept[c] + here + g * (there - here);
        }
    }
    unsigned at[3];
    float part[3];
    for (int c = 0; c < 3; ++c) {
        const float v = value[c], way = v > 0.0f ? log2f(1.0f + k * v) * scale : 0.0f;  // negatives and what is no number: black
        const float s = (way < 1.0f ? way : 1.0f) * float(n - 1);
        at[c] = unsigned(s) < n - 2 ? unsigned(s) : n - 2;
        part[c] = s - float(at[c]);
    }
    const uchar4* from = lattice + (size_t(at[2]) * n + at[1]) * n + at[0];
    float drawn[3];
    for (int c = 0; c < 3; ++c) {
        const auto held = [&](unsigned r, unsigned g, unsigned b) {
            const uchar4 q = from[(size_t(b) * n + g) * n + r];
            return float(c == 0 ? q.x : c == 1 ? q.y : q.z);
        };
        const float c00 = held(0, 0, 0) + (held(1, 0, 0) - held(0, 0, 0)) * part[0], c10 = held(0, 1, 0) + (held(1, 1, 0) - held(0, 1, 0)) * part[0];
        const float c01 = held(0, 0, 1) + (held(1, 0, 1) - held(0, 0, 1)) * part[0], c11 = held(0, 1, 1) + (held(1, 1, 1) - held(0, 1, 1)) * part[0];
        const float c0 = c00 + (c10 - c00) * part[1], c1 = c01 + (c11 - c01) * part[1];
        const float whole = c0 + (c1 - c0) * part[2] + 0.5f;
        drawn[c] = whole < 0.0f ? 0.0f : whole > 255.0f ? 255.0f : whole;
    }
    out[size_t(height - 1 - i / width) * width + i % width] =
        make_uchar4((unsigned char)drawn[0], (unsigned char)drawn[1], (unsigned char)drawn[2], 255);
}

// The surface of a mesh that something bends, from its cage's points (moonlightipr/surface_recipe.h; Renderer::poseMesh). A round of it, a row a
// thread: a mix of the points before (from) and of this round's faces' middles, which are laid first (to, from own on).
extern "C" __global__ void posedRound(const unsigned* first, const unsigned* of, const unsigned* shareAt, const float* share, const float* from, float* to,
                                      unsigned before, unsigned own, unsigned faces, unsigned begin, unsigned count) {
    const unsigned i = thread();
    if (i >= count) return;
    const unsigned row = begin + i, start = first[row], end = first[row + 1];
    const float* much = share + shareAt[row];
    float x = 0.0f, y = 0.0f, z = 0.0f;
    for (unsigned k = start; k < end; ++k) {
        const unsigned at = of[k];
        const float *p = at < before ? from + size_t(at) * 3 : to + (size_t(own) + (at - before)) * 3, w = much[k - start];
        x += p[0] * w, y += p[1] * w, z += p[2] * w;
    }
    float* sum = to + (row < faces ? size_t(own) + row : size_t(row - faces)) * 3;
    sum[0] = x, sum[1] = y, sum[2] = z;
}
// Its normals, as smooth as scene_loader.cpp's smoothNormals has them: a thread a triangle, which adds its own, as long as it is large, to its three
// corners'; and a thread a vertex, which has that made one long.
extern "C" __global__ void posedFaces(const unsigned* indices, const float* points, float* normals, unsigned count) {
    const unsigned i = thread();
    if (i >= count) return;
    const unsigned* v = indices + size_t(i) * 3;
    const float *p = points + size_t(v[0]) * 3, *q = points + size_t(v[1]) * 3, *r = points + size_t(v[2]) * 3;
    const float a[3] = {q[0] - p[0], q[1] - p[1], q[2] - p[2]}, b[3] = {r[0] - p[0], r[1] - p[1], r[2] - p[2]};
    const float n[3] = {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]};
    for (int corner = 0; corner < 3; ++corner)
        for (int axis = 0; axis < 3; ++axis) atomicAdd(normals + size_t(v[corner]) * 3 + axis, n[axis]);
}
extern "C" __global__ void posedFacing(float* normals, unsigned count) {
    const unsigned i = thread();
    if (i >= count) return;
    float* n = normals + size_t(i) * 3;
    const float length = sqrtf(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
    if (length > 0.0f) n[0] /= length, n[1] /= length, n[2] /= length;
    else n[1] = 1.0f;
}

// Of a displaced one: each vertex off the smooth surface by as much as it was, along the normal that has there now.
extern "C" __global__ void posedLift(const float* lifts, const float* normals, float* points, unsigned count) {
    const unsigned i = thread();
    if (i >= count) return;
    for (int axis = 0; axis < 3; ++axis) points[size_t(i) * 3 + axis] += lifts[i] * normals[size_t(i) * 3 + axis];
}

// A point of a strand that grows on it, where that is now (xpu2/interactive/strand_roots.h, posed): the three vertices its strand's root lies between, how
// much of the last two, and its own place from there along that triangle's directions.
extern "C" __global__ void posedStrands(const unsigned* strand, const unsigned* corners, const float* where, const float* local, const float* skin, float* points, unsigned count) {
    const unsigned i = thread();
    if (i >= count) return;
    const size_t s = strand[i];
    const unsigned* v = corners + s * 3;
    const float *p = skin + size_t(v[0]) * 3, *q = skin + size_t(v[1]) * 3, *r = skin + size_t(v[2]) * 3, *w = where + s * 2, *l = local + size_t(i) * 3;
    const float a[3] = {q[0] - p[0], q[1] - p[1], q[2] - p[2]}, b[3] = {r[0] - p[0], r[1] - p[1], r[2] - p[2]};
    float n[3] = {a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]}, t[3] = {a[0], a[1], a[2]};
    const float side = sqrtf(t[0] * t[0] + t[1] * t[1] + t[2] * t[2]), out = sqrtf(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]);
    if (side > 0.0f && out > 0.0f) for (int k = 0; k < 3; ++k) t[k] /= side, n[k] /= out;
    else t[0] = 1.0f, t[1] = t[2] = 0.0f, n[0] = n[1] = 0.0f, n[2] = 1.0f;
    const float c[3] = {n[1] * t[2] - n[2] * t[1], n[2] * t[0] - n[0] * t[2], n[0] * t[1] - n[1] * t[0]};
    for (int k = 0; k < 3; ++k) points[size_t(i) * 3 + k] = p[k] + a[k] * w[0] + b[k] * w[1] + t[k] * l[0] + c[k] * l[1] + n[k] * l[2];
}

// How far the mean of a square's even samples lies from the mean of them all, summed over its pixels (Renderer::Impl::converge): a
// thread a square, those done left as they are.
extern "C" __global__ void pictureNoise(const float4* all, const float4* even, const unsigned char* done, unsigned width, unsigned height, unsigned square,
                                        unsigned columns, unsigned count, float* noise) {
    const unsigned i = thread();
    if (i >= count || (done && done[i])) return;
    const unsigned x0 = (i % columns) * square, y0 = (i / columns) * square;
    const unsigned x1 = x0 + square < width ? x0 + square : width, y1 = y0 + square < height ? y0 + square : height;
    float sum = 0.0f;
    for (unsigned y = y0; y < y1; ++y)
        for (unsigned x = x0; x < x1; ++x) {
            const size_t at = size_t(y) * width + x;
            const float4 a = all[at], e = even[at];
            float apart = 0.0f;
            const float d[3] = {fabsf(shown(a.x) - shown(e.x)), fabsf(shown(a.y) - shown(e.y)), fabsf(shown(a.z) - shown(e.z))};
            for (int c = 0; c < 3; ++c) apart = apart < d[c] ? d[c] : apart;
            sum += apart;
        }
    noise[i] = sum;
}
