// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// A VDB grid as a plain block of numbers, for the MoonLightIPR preview, which has no VDB reader of its own.
//
//   modo_vdb_grid <file.vdb> <grid name> <most cells along an edge> <output>
// reads one float grid and writes the box around its active voxels as a dense block no larger than asked along any
// edge: "MLV1", three counts, the largest value, sixteen floats that take a point of the unit cube into the grid's
// own space (basis vectors in rows, as MoonRay and Modo hold a transform), then the values, x fastest. A grid of
// colours, as an emission grid is, is written as "MLV4" with four numbers a cell: red, green, blue and one to spare.
//
//   modo_vdb_grid --blackbody <file.vdb> <grid name> <kelvin at 1> <output.vdb> [nine numbers: a 3x3 matrix, rows]
// copies every grid of the file and adds "modo_blackbody": an RGB grid of the float grid's shape (its topology copied, as
// MoonRay's patched VdbVolume makes a grey one), each value v as the colour a black body glows at v times the kelvin, at a
// luminance of one, times v: hotter is brighter and whiter. The colour is linear Rec.709, or through the matrix (the
// kit's working space). For a VDB's temperature grid, as EmberGen, Houdini and Blender write it.
//
//   modo_vdb_grid --ball <output.vdb>
// writes a small grid named "density" for tests: a ball of fog, thickest in the middle, with a hole off to one side,
// and one named "emission": a smaller ball of orange light inside it, as colours.
//
//   modo_vdb_grid --patches <output.vdb> <width m> <thickness m> <patch size m> <coverage> <softness> <stretch> <seed>
//                 <cells across>
// writes dwIridescentCloud's built-in cloud patches (the user, 2026-12-18: the cloud without a VDB file of one's own) as
// a fog grid named "density", in metres: thin, broken patches of cloud, as altocumulus and lenticular clouds are, in a
// slab width across in X and Y and thickness deep in Z, centred on the origin. Where patches lie is a 2D gradient noise
// (patch size its feature size, stretched along X by stretch); coverage is the share of the slab they cover, exactly (a
// quantile of the noise); each patch is thickest where its noise is highest and thins to nothing at its edges, ragged by
// a finer 3D noise, its edge as soft as softness (0 to 1) asks. The same arguments give the same file.
//
//   modo_vdb_grid --pileus <output.vdb> <width m> <thickness m> <patch size m> <coverage> <softness> <stretch> <seed>
//                 <cells across>
// writes dwIridescentCloud's built-in pileus (the user, 2026-12-18, after a photograph of pileus iridescence): a cap
// cloud, a smooth thin shell draped over a dome (as a pileus over a rising storm tower), width across in X and Z,
// thickness through its shell, its top along Y. Coverage is how far down the dome the cap reaches (from about 25 to 100
// degrees from its top), stretch sweeps it longer along X, patch size is the scale of its edge's raggedness and softness
// how softly the edge fades. Smooth within (a pileus forms all at once, its droplets alike): its colours come in long
// bands, where broken patches give a mottle.
#include <openvdb/openvdb.h>
#include <openvdb/tools/Interpolation.h>

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <numeric>
#include <random>
#include <string>
#include <vector>

// Gradient noise (Perlin's improved noise, 2002), its lattice shuffled by a seed; about -1 to 1.
struct Noise {
    int perm[512];
    explicit Noise(unsigned seed) {
        std::vector<int> p(256);
        std::iota(p.begin(), p.end(), 0);
        std::mt19937 rng(seed);
        for (int i = 255; i > 0; --i) std::swap(p[i], p[std::uniform_int_distribution<int>(0, i)(rng)]);
        for (int i = 0; i < 512; ++i) perm[i] = p[i & 255];
    }
    static double fade(double t) { return t * t * t * (t * (t * 6.0 - 15.0) + 10.0); }
    static double mix(double t, double a, double b) { return a + t * (b - a); }
    static double grad(int h, double x, double y, double z) {
        h &= 15;
        const double u = h < 8 ? x : y, v = h < 4 ? y : (h == 12 || h == 14 ? x : z);
        return ((h & 1) ? -u : u) + ((h & 2) ? -v : v);
    }
    double at(double x, double y, double z) const {
        const double fx = std::floor(x), fy = std::floor(y), fz = std::floor(z);
        const int X = int(fx) & 255, Y = int(fy) & 255, Z = int(fz) & 255;
        x -= fx, y -= fy, z -= fz;
        const double u = fade(x), v = fade(y), w = fade(z);
        const int A = perm[X] + Y, AA = perm[A] + Z, AB = perm[A + 1] + Z, B = perm[X + 1] + Y, BA = perm[B] + Z, BB = perm[B + 1] + Z;
        return mix(w, mix(v, mix(u, grad(perm[AA], x, y, z), grad(perm[BA], x - 1, y, z)),
                             mix(u, grad(perm[AB], x, y - 1, z), grad(perm[BB], x - 1, y - 1, z))),
                      mix(v, mix(u, grad(perm[AA + 1], x, y, z - 1), grad(perm[BA + 1], x - 1, y, z - 1)),
                             mix(u, grad(perm[AB + 1], x, y - 1, z - 1), grad(perm[BB + 1], x - 1, y - 1, z - 1))));
    }
    // Octaves of it, each twice as fine and half as strong, over their sum of strengths.
    double fbm(double x, double y, double z, int octaves) const {
        double sum = 0.0, strength = 1.0, total = 0.0;
        for (int o = 0; o < octaves; ++o) {
            sum += strength * at(x, y, z);
            total += strength;
            x = x * 2.03 + 17.1, y = y * 2.03 + 31.7, z = z * 2.03 + 7.3;
            strength *= 0.5;
        }
        return sum / total;
    }
};

static double smooth(double edge0, double edge1, double x) {
    const double t = std::min(1.0, std::max(0.0, (x - edge0) / (edge1 - edge0)));
    return t * t * (3.0 - 2.0 * t);
}

// dwIridescentCloud's built-in patches (see --patches above). Returns the active voxels written.
static size_t cloud_patches(const std::string& output, double width, double thickness, double patch, double coverage,
                            double softness, double stretch, unsigned seed, int cells) {
    cells = std::max(16, std::min(2048, cells));
    width = std::max(1e-3, width), thickness = std::max(1e-3, thickness), patch = std::max(1e-3, patch);
    coverage = std::min(1.0, std::max(0.0, coverage)), softness = std::min(1.0, std::max(0.0, softness));
    stretch = std::min(20.0, std::max(0.05, stretch));
    const double voxel = width / cells;
    const int half = cells / 2, deep = std::max(2, int(std::ceil(thickness / voxel / 2.0)) + 1);
    const Noise layout(seed), detail(seed * 2654435761u + 97u);
    // Where the patches lie: the layout noise at each column, and the level above which coverage of them is.
    std::vector<double> level(size_t(cells) * cells);
    for (int j = 0; j < cells; ++j)
        for (int i = 0; i < cells; ++i) {
            const double x = (i - half) * voxel, y = (j - half) * voxel;
            level[size_t(j) * cells + i] = layout.fbm(x / (patch * stretch), y / patch, 0.37, 5);
        }
    std::vector<double> sorted(level);
    const size_t at = std::min(sorted.size() - 1, size_t((1.0 - coverage) * (sorted.size() - 1) + 0.5));
    std::nth_element(sorted.begin(), sorted.begin() + at, sorted.end());
    const double threshold = coverage <= 0.0 ? 1e30 : coverage >= 1.0 ? -1e30 : sorted[at];
    double mean = 0.0, square = 0.0;
    for (double v : level) mean += v, square += v * v;
    mean /= level.size();
    const double spread = std::max(1e-6, std::sqrt(std::max(0.0, square / level.size() - mean * mean)));
    const double band = 0.06 + 0.7 * softness, ragged = 0.45, fine = patch * 0.3;
    openvdb::FloatGrid::Ptr grid = openvdb::FloatGrid::create(0.0f);
    grid->setName("density");
    grid->setGridClass(openvdb::GRID_FOG_VOLUME);
    grid->setTransform(openvdb::math::Transform::createLinearTransform(voxel));
    openvdb::FloatGrid::Accessor put = grid->getAccessor();
    size_t written = 0;
    for (int j = 0; j < cells; ++j)
        for (int i = 0; i < cells; ++i) {
            const double x = (i - half) * voxel, y = (j - half) * voxel;
            // Its height over the level, in the noise's own deviations; thinned to nothing toward the slab's sides, so
            // that no patch is cut off by them.
            const double border = std::min(std::min(x + width / 2.0, width / 2.0 - x), std::min(y + width / 2.0, width / 2.0 - y));
            double over = (level[size_t(j) * cells + i] - threshold) / spread;
            over -= 3.0 * (1.0 - smooth(0.0, 0.08 * width, border));
            if (over * 0.9 + ragged < 0.0) continue;
            for (int k = -deep; k <= deep; ++k) {
                const double z = k * voxel, across = 2.0 * std::fabs(z) / thickness;
                if (across > 1.0) continue;
                // Thickest where the patch is highest over the level, thinning to its edges; ragged by the finer noise.
                const double shape = over * 0.9 - across * across + ragged * detail.fbm(x / fine, y / fine, z / fine, 3);
                const double density = smooth(0.0, band, shape);
                if (density > 1e-4) {
                    put.setValue(openvdb::Coord(i - half, j - half, k), float(density));
                    ++written;
                }
            }
        }
    openvdb::io::File out(output);
    out.write(openvdb::GridPtrVec{grid});
    out.close();
    return written;
}

// The CIE 1931 2-degree colour matching functions, Wyman, Sloan and Shirley's multi-lobe fit (JCGT 2013).
static double lobe(double x, double mu, double below, double above) {
    const double t = (x - mu) / (x < mu ? below : above);
    return std::exp(-0.5 * t * t);
}
// A black body's colour at kelvin, linear Rec.709 at a luminance (Y) of one; none below 1 K. Planck's law over 380 to
// 780 nm, every nanometre.
static openvdb::Vec3d blackbody(double kelvin) {
    if (!(kelvin > 1.0)) return openvdb::Vec3d(0.0);
    const double h = 6.62607015e-34, c = 2.99792458e8, k = 1.380649e-23;
    double X = 0, Y = 0, Z = 0;
    for (int nm = 380; nm <= 780; ++nm) {
        const double l = nm * 1e-9;
        const double radiance = 1.0 / (std::pow(l, 5.0) * (std::exp(h * c / (l * k * kelvin)) - 1.0));
        X += radiance * (1.056 * lobe(nm, 599.8, 37.9, 31.0) + 0.362 * lobe(nm, 442.0, 16.0, 26.7) - 0.065 * lobe(nm, 501.1, 20.4, 26.2));
        Y += radiance * (0.821 * lobe(nm, 568.8, 46.9, 40.5) + 0.286 * lobe(nm, 530.9, 16.3, 31.1));
        Z += radiance * (1.217 * lobe(nm, 437.0, 11.8, 36.0) + 0.681 * lobe(nm, 459.0, 26.0, 13.8));
    }
    if (!(Y > 0.0) || !std::isfinite(Y)) return openvdb::Vec3d(0.0);
    X /= Y, Z /= Y, Y = 1.0;
    const openvdb::Vec3d rgb(3.2404542 * X - 1.5371385 * Y - 0.4985314 * Z, -0.9692660 * X + 1.8760108 * Y + 0.0415560 * Z,
                             0.0556434 * X - 0.2040259 * Y + 1.0572252 * Z);
    return openvdb::Vec3d(std::max(0.0, rgb[0]), std::max(0.0, rgb[1]), std::max(0.0, rgb[2]));
}

// dwIridescentCloud's built-in pileus (see --pileus above). Returns the active voxels written.
static size_t cloud_pileus(const std::string& output, double width, double thickness, double patch, double coverage,
                           double softness, double stretch, unsigned seed, int cells) {
    cells = std::max(16, std::min(2048, cells));
    width = std::max(1e-3, width), thickness = std::max(1e-3, thickness), patch = std::max(1e-3, patch);
    coverage = std::min(1.0, std::max(0.0, coverage)), softness = std::min(1.0, std::max(0.0, softness));
    stretch = std::min(20.0, std::max(0.05, stretch));
    const double pi = 3.14159265358979323846;
    // The dome's half widths: along X swept by stretch, along Z its width's half, along Y lower (a flattened dome).
    const double rz = width / 2.0, rx = rz * std::sqrt(stretch), ry = rz * 0.7, mean = (rx + ry + rz) / 3.0;
    const double reach = (25.0 + 75.0 * coverage) * pi / 180.0, fade = (0.04 + 0.3 * softness) * reach;
    const double voxel = std::max(rx, rz) * 2.0 / cells;
    // Billows (the user, 2026-12-18: "a bright, iridescent cloud similar to the picture", a heaped young cap): below
    // softness 1, a noise of the patch size lumps the sheet's thickness, its density and its edge, as cumulus puffs;
    // at 1 the smooth cap it was. Lumps may swell the sheet to twice its thickness.
    const double rough = 1.0 - softness, swollen = thickness * (1.0 + rough);
    const Noise edge(seed), within(seed * 2654435761u + 13u);
    openvdb::FloatGrid::Ptr grid = openvdb::FloatGrid::create(0.0f);
    grid->setName("density");
    grid->setGridClass(openvdb::GRID_FOG_VOLUME);
    grid->setTransform(openvdb::math::Transform::createLinearTransform(voxel));
    openvdb::FloatGrid::Accessor put = grid->getAccessor();
    const int nx = int(std::ceil((rx + swollen) / voxel)) + 1, nz = int(std::ceil((rz + swollen) / voxel)) + 1;
    const int top = int(std::ceil((ry + swollen) / voxel)) + 1;
    const int bottom = int(std::floor(std::min(0.0, ry * std::cos(std::min(pi, reach * 1.2 + fade)) - swollen) / voxel)) - 1;
    size_t written = 0;
    for (int k = -nz; k <= nz; ++k)
        for (int i = -nx; i <= nx; ++i)
            for (int j = bottom; j <= top; ++j) {
                const double x = i * voxel, y = j * voxel, z = k * voxel;
                const double rho = std::sqrt((x / rx) * (x / rx) + (y / ry) * (y / ry) + (z / rz) * (z / rz));
                if (rho < 1e-9) continue;
                // Through the shell: how far from its middle surface, against its half thickness.
                const double through = std::fabs(rho - 1.0) * mean / (thickness / 2.0);
                if (through > 1.0 + rough) continue;
                const double lumps = rough > 0.0 ? rough * within.fbm(x / patch, y / patch, z / patch, 4) : 0.0;
                // How far down the dome from its top, and the cap's edge there, ragged by noise along the surface.
                const double down = std::acos(std::min(1.0, std::max(-1.0, (y / ry) / rho)));
                const double ux = x / (rx * rho), uz = z / (rz * rho);
                const double ragged = 0.18 * reach * edge.fbm(ux * mean / patch, uz * mean / patch, 0.61, 4);
                const double inside = (reach + ragged - down) / fade + 3.0 * lumps;
                if (inside <= 0.0) continue;
                // Smooth within: a gentle swell across the cap, the shell rounded through its thickness; lumped by the
                // billows below softness 1 (its surface out and in by up to its half thickness, and its density).
                const double swell = 0.85 + 0.15 * within.fbm(x / (patch * 2.0), y / (patch * 2.0), z / (patch * 2.0), 2);
                const double body = 1.0 - through * through + 2.5 * lumps;
                if (body <= 0.0) continue;
                const double density = smooth(0.0, 1.0, inside) * std::min(1.0, body) * swell * (1.0 + 1.5 * lumps);
                if (density > 1e-4) {
                    put.setValue(openvdb::Coord(i, j, k), float(density));
                    ++written;
                }
            }
    // "rim_depth": how far in from the cap's ragged edge each point is, along the cap, in metres; the droplets grow by it
    // from the edge's size to the core's (the kit's depth block, vdb_preview.depth_block). The user, 2026-12-18: "the
    // iridescence should be able to flood the cloud": measured through the sheet, thinner than a cell of that block,
    // every point of the cap was at the edge, all its droplets alike, and its colours only rings about the sun. In from
    // the edge they follow the cap's outline, as a pileus's do. A coarse grid of its own (the block is coarse), over a band
    // a cell and a half either side of the sheet so that the block's cells, taken at their middles, all find it.
    // 160 across: the droplets' colours follow it so closely that coarser (48), its cells showed as lines across them.
    const double coarse = std::max(rx, rz) * 2.0 / 160.0, band = swollen / 2.0 + 1.5 * coarse;
    openvdb::FloatGrid::Ptr rim = openvdb::FloatGrid::create(0.0f);
    rim->setName("rim_depth");
    rim->setTransform(openvdb::math::Transform::createLinearTransform(coarse));
    openvdb::FloatGrid::Accessor mark = rim->getAccessor();
    const int cx = int(std::ceil((rx + band) / coarse)) + 1, cz = int(std::ceil((rz + band) / coarse)) + 1;
    const int ctop = int(std::ceil((ry + band) / coarse)) + 1;
    const int cbottom = int(std::floor(std::min(0.0, ry * std::cos(std::min(pi, reach * 1.2 + fade)) - band) / coarse)) - 1;
    for (int k = -cz; k <= cz; ++k)
        for (int i = -cx; i <= cx; ++i)
            for (int j = cbottom; j <= ctop; ++j) {
                const double x = i * coarse, y = j * coarse, z = k * coarse;
                const double rho = std::sqrt((x / rx) * (x / rx) + (y / ry) * (y / ry) + (z / rz) * (z / rz));
                if (rho < 1e-9 || std::fabs(rho - 1.0) * mean > band) continue;
                const double down = std::acos(std::min(1.0, std::max(-1.0, (y / ry) / rho)));
                const double ux = x / (rx * rho), uz = z / (rz * rho);
                const double ragged = 0.18 * reach * edge.fbm(ux * mean / patch, uz * mean / patch, 0.61, 4);
                const double in = reach + ragged - down;
                if (in <= -fade) continue;
                // The angle in from the edge times the point's distance from the dome's middle: the arc to the edge.
                mark.setValue(openvdb::Coord(i, j, k), float(std::max(0.0, in) * std::sqrt(x * x + y * y + z * z)));
            }
    openvdb::io::File out(output);
    out.write(openvdb::GridPtrVec{grid, rim});
    out.close();
    return written;
}

int main(int argc, char** argv) {
    try {
        openvdb::initialize();
        if ((argc == 6 || argc == 15) && std::string(argv[1]) == "--blackbody") {
            const std::string wanted = argv[3];
            const double kelvin = std::atof(argv[4]);
            double matrix[9] = {1, 0, 0, 0, 1, 0, 0, 0, 1};
            if (argc == 15)
                for (int i = 0; i < 9; ++i) matrix[i] = std::atof(argv[6 + i]);
            openvdb::io::File file(argv[2]);
            file.open();
            openvdb::GridPtrVecPtr grids = file.getGrids();
            file.close();
            openvdb::FloatGrid::Ptr temperature;
            for (const auto& grid : *grids)
                if (grid->getName() == wanted) temperature = openvdb::gridPtrCast<openvdb::FloatGrid>(grid);
            if (!temperature) throw std::runtime_error("the file has no float grid named " + wanted);
            // The colour of each temperature, from a table every 5 K to the hottest voxel's, read between its entries.
            float hottest = 0.0f;
            for (auto it = temperature->cbeginValueOn(); it; ++it) hottest = std::max(hottest, *it);
            const double step = 5.0, top = std::max(800.0, double(hottest) * kelvin) + step;
            std::vector<openvdb::Vec3d> table(size_t(top / step) + 2);
            for (size_t i = 0; i < table.size(); ++i) {
                const openvdb::Vec3d rgb = blackbody(i * step);
                table[i] = openvdb::Vec3d(matrix[0] * rgb[0] + matrix[1] * rgb[1] + matrix[2] * rgb[2],
                                          matrix[3] * rgb[0] + matrix[4] * rgb[1] + matrix[5] * rgb[2],
                                          matrix[6] * rgb[0] + matrix[7] * rgb[1] + matrix[8] * rgb[2]);
            }
            auto glow = [&](float v) {
                if (!(v > 0.0f) || !std::isfinite(v)) return openvdb::Vec3f(0.0f);
                // Below the Draper point (about 800 K) a body gives off no light one sees, and the colour matching fit
                // turns green there: such a voxel takes 800 K's deep red, dimmed by its own value.
                const double at = std::min(std::max(double(v) * kelvin, 800.0) / step, double(table.size() - 2));
                const size_t i = size_t(at);
                const openvdb::Vec3d rgb = table[i] * (1.0 - (at - i)) + table[i + 1] * (at - i);
                return openvdb::Vec3f(float(rgb[0] * v), float(rgb[1] * v), float(rgb[2] * v));
            };
            const float background = temperature->background();
            openvdb::Vec3SGrid::Ptr colours = openvdb::Vec3SGrid::create(glow(background));
            colours->setTransform(temperature->transform().copy());
            colours->setName("modo_blackbody");
            colours->tree().topologyUnion(temperature->tree());
            const openvdb::FloatGrid::ConstAccessor values = temperature->getConstAccessor();
            for (auto it = colours->beginValueAll(); it; ++it) it.setValue(glow(values.getValue(it.getCoord())));
            openvdb::GridPtrVec written;
            for (const auto& grid : *grids)
                if (grid->getName() != "modo_blackbody") written.push_back(grid);
            written.push_back(colours);
            openvdb::io::File out(argv[5]);
            out.write(written);
            out.close();
            std::cout << "blackbody " << hottest << " " << hottest * kelvin << " K" << std::endl;
            return 0;
        }
        if (argc == 11 && (std::string(argv[1]) == "--patches" || std::string(argv[1]) == "--pileus")) {
            const bool cap = std::string(argv[1]) == "--pileus";
            const size_t written = (cap ? cloud_pileus : cloud_patches)(argv[2], std::atof(argv[3]), std::atof(argv[4]), std::atof(argv[5]), std::atof(argv[6]),
                                                 std::atof(argv[7]), std::atof(argv[8]), unsigned(std::strtoul(argv[9], nullptr, 10)),
                                                 std::atoi(argv[10]));
            std::cout << (cap ? "pileus " : "patches ") << written << " voxels" << std::endl;
            return written ? 0 : 3;
        }
        if (argc == 3 && std::string(argv[1]) == "--ball") {
            openvdb::FloatGrid::Ptr grid = openvdb::FloatGrid::create(0.0f);
            grid->setName("density");
            grid->setTransform(openvdb::math::Transform::createLinearTransform(0.05));
            openvdb::FloatGrid::Accessor at = grid->getAccessor();
            for (int z = -24; z <= 24; ++z)
                for (int y = -24; y <= 24; ++y)
                    for (int x = -24; x <= 24; ++x) {
                        const float r = std::sqrt(float(x * x + y * y + z * z)) / 24.0f;
                        const float hole = std::sqrt(float((x - 12) * (x - 12) + (y - 6) * (y - 6) + z * z)) / 9.0f;
                        if (r < 1.0f && hole > 1.0f) at.setValue(openvdb::Coord(x, y, z), (1.0f - r * r) * std::min(1.0f, (hole - 1.0f) * 3.0f));
                    }
            // And a grid named "emission": a glowing core, smaller than the fog, so the two grids have boxes of their own.
            openvdb::Vec3SGrid::Ptr glow = openvdb::Vec3SGrid::create(openvdb::Vec3f(0.0f));
            glow->setName("emission");
            glow->setTransform(openvdb::math::Transform::createLinearTransform(0.05));
            openvdb::Vec3SGrid::Accessor lit = glow->getAccessor();
            for (int z = -10; z <= 10; ++z)
                for (int y = -10; y <= 10; ++y)
                    for (int x = -10; x <= 10; ++x) {
                        const float r = std::sqrt(float(x * x + y * y + z * z)) / 10.0f;
                        if (r < 1.0f) lit.setValue(openvdb::Coord(x - 6, y, z), openvdb::Vec3f(1.0f, 0.45f, 0.1f) * (1.0f - r * r));
                    }
            openvdb::io::File out(argv[2]);
            out.write(openvdb::GridPtrVec{grid, glow});
            out.close();
            return 0;
        }
        if (argc != 5) {
            std::cerr << "usage: modo_vdb_grid <file.vdb> <grid name> <most cells along an edge> <output>" << std::endl;
            return 2;
        }
        const int most = std::max(8, std::atoi(argv[3]));
        openvdb::io::File file(argv[1]);
        file.open();
        openvdb::GridBase::Ptr base;
        const std::string wanted = argv[2];
        for (openvdb::io::File::NameIterator name = file.beginName(); name != file.endName(); ++name)
            if (wanted.empty() || name.gridName() == wanted) { base = file.readGrid(name.gridName()); break; }
        file.close();
        if (!base) throw std::runtime_error("the file has no grid named " + wanted);
        openvdb::FloatGrid::Ptr grid = openvdb::gridPtrCast<openvdb::FloatGrid>(base);
        openvdb::Vec3SGrid::Ptr colours = openvdb::gridPtrCast<openvdb::Vec3SGrid>(base);
        if (!grid && !colours) throw std::runtime_error("grid " + base->getName() + " holds neither single numbers nor colours");
        const openvdb::CoordBBox box = base->evalActiveVoxelBoundingBox();
        if (box.empty()) throw std::runtime_error("grid " + base->getName() + " is empty");
        const openvdb::Coord size = box.dim();
        const double step = std::max(1.0, double(std::max(size.x(), std::max(size.y(), size.z()))) / most);
        const uint32_t counts[3] = {uint32_t(std::max(1.0, std::ceil(size.x() / step))), uint32_t(std::max(1.0, std::ceil(size.y() / step))),
                                    uint32_t(std::max(1.0, std::ceil(size.z() / step)))};
        // A number a cell for a grid of numbers; four for a grid of colours: red, green, blue and one to spare.
        const size_t width = grid ? 1 : 4;
        std::vector<float> values(size_t(counts[0]) * counts[1] * counts[2] * width);
        float largest = 0.0f;
        for (uint32_t z = 0; z < counts[2]; ++z)
            for (uint32_t y = 0; y < counts[1]; ++y)
                for (uint32_t x = 0; x < counts[0]; ++x) {
                    // The middle of this cell, in the grid's own voxels. A voxel i covers i - 1/2 to i + 1/2.
                    const openvdb::Vec3d at(box.min().x() - 0.5 + (x + 0.5) * size.x() / counts[0], box.min().y() - 0.5 + (y + 0.5) * size.y() / counts[1],
                                            box.min().z() - 0.5 + (z + 0.5) * size.z() / counts[2]);
                    float* cell = &values[((size_t(z) * counts[1] + y) * counts[0] + x) * width];
                    if (grid) {
                        const float value = std::max(0.0f, openvdb::tools::BoxSampler::sample(grid->tree(), at));
                        cell[0] = std::isfinite(value) ? value : 0.0f;
                        largest = std::max(largest, cell[0]);
                    } else {
                        const openvdb::Vec3f value = openvdb::tools::BoxSampler::sample(colours->tree(), at);
                        for (int k = 0; k < 3; ++k) {
                            cell[k] = std::isfinite(value[k]) ? std::max(0.0f, value[k]) : 0.0f;
                            largest = std::max(largest, cell[k]);
                        }
                    }
                }
        // The unit cube to the box of voxels, then the grid's own transform to its space.
        const openvdb::math::Transform& placed = base->transform();
        const openvdb::Vec3d origin = placed.indexToWorld(openvdb::Vec3d(box.min().x() - 0.5, box.min().y() - 0.5, box.min().z() - 0.5));
        float matrix[16] = {0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 1};
        for (int axis = 0; axis < 3; ++axis) {
            openvdb::Vec3d far(box.min().x() - 0.5, box.min().y() - 0.5, box.min().z() - 0.5);
            far[axis] += size[axis];
            const openvdb::Vec3d edge = placed.indexToWorld(far) - origin;
            for (int k = 0; k < 3; ++k) matrix[axis * 4 + k] = float(edge[k]);
        }
        for (int k = 0; k < 3; ++k) matrix[12 + k] = float(origin[k]);
        std::ofstream out(argv[4], std::ios::binary);
        out.write(grid ? "MLV1" : "MLV4", 4);
        out.write(reinterpret_cast<const char*>(counts), sizeof(counts));
        out.write(reinterpret_cast<const char*>(&largest), sizeof(largest));
        out.write(reinterpret_cast<const char*>(matrix), sizeof(matrix));
        out.write(reinterpret_cast<const char*>(values.data()), values.size() * sizeof(float));
        if (!out) throw std::runtime_error("cannot write the output");
        std::cout << counts[0] << " " << counts[1] << " " << counts[2] << " " << largest << std::endl;
        return 0;
    } catch (const std::exception& problem) {
        std::cerr << "modo_vdb_grid: " << problem.what() << std::endl;
        return 1;
    }
}
