// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The geometry cache's files (cpu_scene.h, which includes this in its namespace, after MeshData, geometryCacheFolder,
// geometryCacheCounts and meshShapes): a tessellated mesh's arrays, written by one thread of the session's and read by several while a
// plan is made. After its magic number a file says in which form it holds them:
//
//   plain    each array's count and its numbers as they are: XPU2 up to MoonRayForModo 0.6.6, and a session that ends as it writes;
//   packed   each array in runs that threads unpack side by side (packed_runs.h), and the magic number once more at the end.
//
// A mesh read from a plain file is written anew, packed, while the session rests (atRest).
constexpr uint32_t GeometryCacheMagic = 0x58324743u;  // "X2GC"
// In each mesh's key: new only where another tessellation comes of the same mesh. A file's form is its own matter.
constexpr uint32_t GeometryCacheVersion = 1u;
constexpr uint32_t GeometryFilePlain = 1u, GeometryFilePacked = 2u;
constexpr std::streamoff KeptHead = 8 + 12 + std::streamoff(sizeof MeshData::worldToObject);

// Each array of a mesh in the order its file has them, until one says no: for the writer and for the reader. The last is its
// displacement's key, which the reader has from the scene and passes over.
template <class Mesh, class Key, class One>
bool eachKept(Mesh& m, Key& displacement, const One& one) {
    return one(m.positions) && one(m.triangles) && one(m.normals) && one(m.uvs) && one(m.prims) && one(m.primData) && one(m.polyVertices) &&
           one(m.dpds) && one(m.dpdt) && one(displacement);
}

// The cache's writer: one thread that takes what is to be written in turn (cacheWrite), started with the first and joined before the
// session ends (finishGeometryCache): a session that left while it wrote left the file unfinished, and the next one tessellated again.
// One thread for them all: a thread for each, and each trimming the folder after it, a car's 334 plain meshes slowed the preparation
// that made them threefold.
struct CacheWriter {
    std::mutex lock;
    std::condition_variable wake;
    std::deque<std::function<void()>> queue;
    std::thread thread;
    bool stopping = false;
};
inline CacheWriter& cacheWriter() {
    static CacheWriter w;
    return w;
}
inline bool cacheEnding() {
    CacheWriter& w = cacheWriter();
    std::lock_guard<std::mutex> g(w.lock);
    return w.stopping;
}
// The folder brought back within its size, the oldest files let go, and what a session that was ended left half written an hour ago or
// more (once the writer has nothing more to write).
inline void trimGeometryCache() {
    namespace sf = std::filesystem;
    std::error_code ec;
    double gb = 20;
    if (const char* v = std::getenv("XPU2_SESSION_GEOMETRY_CACHE_GB")) gb = std::max(0.1, std::atof(v));
    std::vector<std::pair<sf::file_time_type, sf::path>> files, halves;
    uint64_t total = 0;
    for (const auto& e : sf::directory_iterator(geometryCacheFolder(), ec)) {
        if (e.path().extension() == ".x2g") total += uint64_t(e.file_size(ec)), files.push_back({e.last_write_time(ec), e.path()});
        if (e.path().extension() == ".part") halves.push_back({e.last_write_time(ec), e.path()});
    }
    for (const auto& [when, file] : halves)
        if (sf::file_time_type::clock::now() - when > std::chrono::hours(1)) sf::remove(file, ec);
    std::sort(files.begin(), files.end());
    for (const auto& [when, file] : files) {
        if (double(total) <= gb * double(1ull << 30)) break;
        total -= uint64_t(sf::file_size(file, ec));
        sf::remove(file, ec);
    }
}
inline void finishGeometryCache() {
    CacheWriter& w = cacheWriter();
    {
        std::lock_guard<std::mutex> g(w.lock);
        w.stopping = true;
    }
    w.wake.notify_all();
    if (w.thread.joinable()) w.thread.join();
    std::lock_guard<std::mutex> g(w.lock);
    w.stopping = false;
}
// A job for the writer (a file into the cache), done in turn after those before it.
inline void cacheWrite(std::function<void()> job) {
    CacheWriter& w = cacheWriter();
    std::lock_guard<std::mutex> g(w.lock);
    w.queue.push_back(std::move(job));
    if (!w.thread.joinable())
        w.thread = std::thread([&w] {
            for (;;) {
                std::function<void()> next;
                {
                    std::unique_lock<std::mutex> g(w.lock);
                    w.wake.wait(g, [&w] { return !w.queue.empty() || w.stopping; });
                    if (w.queue.empty()) break;
                    next = std::move(w.queue.front());
                    w.queue.pop_front();
                }
                next();
                bool idle = false;
                {
                    std::lock_guard<std::mutex> g(w.lock);
                    idle = w.queue.empty();
                }
                if (idle) trimGeometryCache();
            }
        });
    w.wake.notify_one();
}

// A mesh into its file, under another name until it is whole: packed, as long as on() says to go on. Where it does not, or there is no
// memory for packing: as it is, which is sooner done, or not at all (orPlain). Whether it is there.
template <class On>
bool writeGeometryFile(const std::string& key, const MeshData& mesh, const On& on, bool orPlain) {
    namespace sf = std::filesystem;
    enum Made { Whole, Stopped, Refused };  // (by the disk)
    std::error_code ec;
    const sf::path folder = geometryCacheFolder(), path = folder / (key + ".x2g"), part = folder / (key + ".part");
    sf::create_directories(folder, ec);
    const auto write = [&](uint32_t form) {
        std::ofstream f(part, std::ios::binary | std::ios::trunc);
        const uint32_t head[2] = {GeometryCacheMagic, form}, rates[3] = {mesh.normalRate, mesh.uvRate, mesh.instanced ? 1u : 0u};
        f.write(reinterpret_cast<const char*>(head), sizeof head);
        f.write(reinterpret_cast<const char*>(rates), sizeof rates);
        f.write(reinterpret_cast<const char*>(mesh.worldToObject), sizeof mesh.worldToObject);
        bool all = true;
        if (form == GeometryFilePacked) {
            packed::Writer to;
            all = eachKept(mesh, mesh.displacementKey, [&](const auto& v) { return !f || to.write(f, v.data(), v.size() * sizeof v[0], on); });
            f.write(reinterpret_cast<const char*>(head), 4);
        } else {
            eachKept(mesh, mesh.displacementKey, [&](const auto& v) {
                const uint64_t n = v.size();
                f.write(reinterpret_cast<const char*>(&n), 8);
                f.write(reinterpret_cast<const char*>(v.data()), std::streamsize(n * sizeof v[0]));
                return bool(f);
            });
        }
        f.close();  // (the last of it reaches the disk, or does not, here)
        return !f ? Refused : all ? Whole : Stopped;
    };
    Made made = Stopped;
    try {
        if (on()) made = write(GeometryFilePacked);
    } catch (const std::exception&) {
    }
    if (made == Stopped && orPlain) made = write(GeometryFilePlain);
    if (made == Whole) {
        sf::rename(part, path, ec);
        if (!ec) return true;
    }
    sf::remove(part, ec);
    return false;
}
// A mesh's prepared data into the cache, by the writer. A mesh's data is never changed once made (a move places it by an instance's
// transform), so the writer reads it while the session goes on. One quickly made that another shape of its mesh has followed before the
// writer came to it is not written (a disk slower than the poses).
inline void saveGeometry(const std::string& key, std::shared_ptr<const MeshData> m) {
    if (!m->steps.empty() || m->points || m->curveBasis || m->gate) return;
    geometryCacheCounts().saved++;
    const bool quick = m->madeSeconds < 2;
    const std::filesystem::path path = geometryCacheFolder() / (key + ".x2g"), old = meshShapes().now(m->name, path, quick);
    cacheWrite([key, path, old, quick, m = std::move(m)] {
        if (!quick || meshShapes().isNewest(m->name, path)) writeGeometryFile(key, *m, [] { return !cacheEnding(); }, true);
        std::error_code ec;
        if (!old.empty()) std::filesystem::remove(old, ec);
    });
}

// The small files of a scene's meshes once more, in one: a scene of hundreds of them had a hard disk go to as many places after a restart, 14 ms for
// each. Written beside what is noted of the scene's files (xpu2_session.cc noteFiles, in XPU2_SESSION_FILES_NOTE's folder), read whole as the first
// mesh is asked for, and let go of once the session rests. After its magic number how many there are and how long the list of them is; the list, a
// line for each: its key and its length; then the files, one after another, as they are. A key says what the file holds, so that one is never out of
// date.
class KeptBundle {
    std::mutex lock;
    bool opened = false;
    std::vector<char> held;
    std::map<std::string, std::pair<size_t, size_t>> parts;  // where each begins in held, and how long it is

public:
    static constexpr uint32_t Magic = 0x42324758u;
    // The files that go into it, by their length; no fewer than Few, no more than Most of them all.
    static constexpr uint64_t Small = uint64_t(1) << 20, Most = uint64_t(256) << 20;
    static constexpr size_t Few = 24;
    static std::filesystem::path place() {
        const wchar_t* note = _wgetenv(L"XPU2_SESSION_FILES_NOTE");
        return note && *note ? std::filesystem::path(std::wstring(note) + L".meshes") : std::filesystem::path();
    }
    // The list at the head of one; false where it is not whole.
    static bool list(std::istream& f, uint64_t size, std::vector<std::pair<std::string, uint64_t>>& to) {
        uint32_t head[3] = {0, 0, 0};
        f.read(reinterpret_cast<char*>(head), sizeof head);
        if (!f || head[0] != Magic || head[2] > size || head[1] > head[2]) return false;
        std::string text(head[2], '\0');
        f.read(text.data(), std::streamsize(text.size()));
        if (!f) return false;
        uint64_t all = sizeof head + text.size();
        std::istringstream lines(text);
        std::string key;
        for (uint64_t length; lines >> key >> length;) all += length, to.emplace_back(key, length);
        return to.size() == head[1] && all == size;
    }
    // A mesh's file in it, as (its bytes, how many); null: not there.
    std::pair<const char*, size_t> find(const std::string& key) {
        std::lock_guard<std::mutex> g(lock);
        if (!opened) {
            opened = true;
            const auto path = place();
            std::ifstream f;
            if (!path.empty()) f.open(path, std::ios::binary | std::ios::ate);
            const uint64_t size = f ? uint64_t(f.tellg()) : 0;
            if (size > 12 && size <= 2 * Most) {
                std::vector<std::pair<std::string, uint64_t>> in;
                f.seekg(0);
                if (list(f, size, in)) {
                    size_t all = 0;
                    for (const auto& one : in) all += size_t(one.second);
                    held.resize(all);
                    f.read(held.data(), std::streamsize(all));
                    size_t at = 0;
                    if (f)
                        for (const auto& one : in) parts[one.first] = {at, size_t(one.second)}, at += size_t(one.second);
                }
            }
        }
        const auto found = parts.find(key);
        return found == parts.end() ? std::pair<const char*, size_t>{nullptr, 0} : std::pair<const char*, size_t>{held.data() + found->second.first, found->second.second};
    }
    // One that does not hold what it should: read from its own file from now on, and the bundle made anew (noteFiles).
    void drop(const std::string& key) {
        std::error_code ec;
        std::filesystem::remove(place(), ec);
        std::lock_guard<std::mutex> g(lock);
        parts.erase(key);
    }
    // Its memory given back; a mesh asked for later has its own file.
    void letGo() {
        std::lock_guard<std::mutex> g(lock);
        opened = true, parts.clear(), std::vector<char>().swap(held);
    }
    // Made of these files (keys, each with its length), where it is not already; by the cache's writer.
    static void write(const std::vector<std::pair<std::string, uint64_t>>& of) {
        namespace sf = std::filesystem;
        const sf::path path = place(), part(path.wstring() + L".part"), folder = geometryCacheFolder();
        std::error_code ec;
        if (path.empty()) return;
        if (of.size() < Few) {
            sf::remove(path, ec);
            return;
        }
        {
            std::ifstream f(path, std::ios::binary | std::ios::ate);
            std::vector<std::pair<std::string, uint64_t>> in;
            const uint64_t size = f ? uint64_t(f.tellg()) : 0;
            f.seekg(0);
            if (f && list(f, size, in) && in == of) return;
        }
        std::string text;
        for (const auto& one : of) text += one.first + " " + std::to_string(one.second) + "\n";
        const uint32_t head[3] = {Magic, uint32_t(of.size()), uint32_t(text.size())};
        bool whole = true;
        {
            std::ofstream out(part, std::ios::binary | std::ios::trunc);
            out.write(reinterpret_cast<const char*>(head), sizeof head);
            out << text;
            std::vector<char> bytes;
            for (const auto& one : of) {
                std::ifstream in(folder / (one.first + ".x2g"), std::ios::binary | std::ios::ate);
                if (!in || uint64_t(in.tellg()) != one.second || cacheEnding()) {  // (gone, or written anew since)
                    whole = false;
                    break;
                }
                bytes.resize(size_t(one.second));
                in.seekg(0);
                in.read(bytes.data(), std::streamsize(bytes.size()));
                out.write(bytes.data(), std::streamsize(bytes.size()));
                whole = whole && in && out;
            }
            out.close();
            whole = whole && out;
        }
        if (whole) sf::rename(part, path, ec);
        if (!whole || ec) sf::remove(part, ec);
    }
};
inline KeptBundle& keptBundle() {
    static KeptBundle b;
    return b;
}

// The meshes read from plain files. None is kept alive for being packed: one that the scene has let go of stays as it is on the disk.
struct PlainMeshes {
    std::mutex lock;
    std::deque<std::pair<std::string, std::weak_ptr<const MeshData>>> left;
    std::set<std::string> packed;
    std::atomic<bool> rest{false};
};
inline PlainMeshes& plainMeshes() {
    static PlainMeshes p;
    return p;
}
// The session rests, its picture done and no command waiting, or it does no more: while it does, the writer packs one after another. A
// command that comes stops it in the middle of one, which is begun again at the next rest.
inline void atRest(bool rest) {
    PlainMeshes& p = plainMeshes();
    if (p.rest.exchange(rest) == rest || !rest) return;
    keptBundle().letGo();
    {
        std::lock_guard<std::mutex> g(p.lock);
        if (p.left.empty()) return;
    }
    cacheWrite([&p] {
        while (p.rest) {
            std::pair<std::string, std::weak_ptr<const MeshData>> next;
            {
                std::lock_guard<std::mutex> g(p.lock);
                if (p.left.empty()) return;
                next = std::move(p.left.front());
                p.left.pop_front();
                if (p.packed.count(next.first)) continue;  // (two of a scene's meshes may be one file)
            }
            const auto mesh = next.second.lock();
            if (!mesh) continue;
            const bool made = writeGeometryFile(next.first, *mesh, [&p] { return p.rest.load(); }, false);
            std::lock_guard<std::mutex> g(p.lock);
            if (made) p.packed.insert(next.first);
            else if (!p.rest) p.left.push_front(std::move(next));
        }
    });
}

// Bytes in memory read as a file is.
class BytesIn : std::streambuf, public std::istream {
    std::streampos seekpos(std::streampos to, std::ios_base::openmode) override {
        if (std::streamoff(to) < 0 || std::streamoff(to) > egptr() - eback()) return std::streampos(std::streamoff(-1));
        setg(eback(), eback() + std::streamoff(to), egptr());
        return to;
    }
    std::streampos seekoff(std::streamoff by, std::ios_base::seekdir from, std::ios_base::openmode way) override {
        return seekpos((from == std::ios_base::beg ? 0 : from == std::ios_base::cur ? gptr() - eback() : egptr() - eback()) + by, way);
    }

public:
    BytesIn(const char* bytes, size_t count) : std::istream(static_cast<std::streambuf*>(this)) {
        char* p = const_cast<char*>(bytes);
        setg(p, p, p + count);
    }
};

// A kept mesh whose arrays are still to be read.
struct KeptMesh {
    std::shared_ptr<MeshData> mesh;
    std::filesystem::path path;
    std::string key;
    std::pair<const char*, size_t> bytes{nullptr, 0};  // the file, where the scene's bundle has it
    std::vector<char> displacement;  // (its displacement's key as written: the caller's is taken)
    bool plain = false;
    std::atomic<int> left{1};  // the runs not unpacked yet, and one for the file while it is read
    std::atomic<bool> sound{true};
};
// A plan's kept meshes read by a few threads beside its loop, which goes on with the next mesh meanwhile and asks nothing of their
// arrays: one after another, a car's 213 (519 MB) took 0.7 s of its first picture's 3.6. A packed file is read by one thread and unpacked
// by whichever has nothing else to do, a run at a time. finish: all of them there.
struct KeptBroken : std::runtime_error {
    using std::runtime_error::runtime_error;
};
class KeptReads {
    using Kept = std::shared_ptr<KeptMesh>;
    std::mutex lock;
    std::condition_variable wake;
    std::deque<Kept> queue;
    std::deque<std::pair<Kept, packed::Packed>> runs;
    std::vector<std::thread> pool;
    bool over = false;
    unsigned reading = 0;  // the files being read, whose runs are still to come
    std::exception_ptr failed;
    std::string broken;
    std::vector<Kept> plain;

    template <class T>
    static bool readPlain(std::istream& f, std::vector<T>& v, uint64_t size) {
        uint64_t n = 0;
        f.read(reinterpret_cast<char*>(&n), 8);
        if (!f || n > size / sizeof(T)) return false;
        v.resize(size_t(n));
        if (n) f.read(reinterpret_cast<char*>(v.data()), std::streamsize(n * sizeof(T)));
        return bool(f);
    }
    // A file's arrays, in the form it has now: another session may have written it anew since its head was read (loadGeometry). False for
    // one that does not hold them (cut short); a packed one's runs say so for themselves as they are unpacked.
    bool file(const Kept& k) {
        if (k->bytes.first) {
            BytesIn f(k->bytes.first, k->bytes.second);
            return from(f, uint64_t(k->bytes.second), k);
        }
        std::ifstream f(k->path, std::ios::binary | std::ios::ate);
        return from(f, f ? uint64_t(f.tellg()) : 0, k);
    }
    bool from(std::istream& f, const uint64_t size, const Kept& k) {
        uint32_t head[2] = {0, 0}, end = 0;
        f.seekg(0);
        f.read(reinterpret_cast<char*>(head), sizeof head);
        f.seekg(KeptHead);
        if (!f || head[0] != GeometryCacheMagic || (head[1] != GeometryFilePlain && head[1] != GeometryFilePacked)) return false;
        k->plain = head[1] == GeometryFilePlain;
        if (k->plain) return eachKept(*k->mesh, k->displacement, [&](auto& v) { return readPlain(f, v, size); });
        const auto take = [&](packed::Packed run) {
            ++k->left;
            {
                std::lock_guard<std::mutex> g(lock);
                runs.emplace_back(k, std::move(run));
            }
            wake.notify_one();
        };
        if (!eachKept(*k->mesh, k->displacement, [&](auto& v) { return packed::read(f, size, v, take); })) return false;
        f.read(reinterpret_cast<char*>(&end), 4);
        return f && end == GeometryCacheMagic;
    }
    // One part of a mesh done, and the mesh with its last: looked over, then the most recently used, last to be let go.
    void done(const Kept& k, bool well) {
        if (!well) k->sound = false;
        if (--k->left) return;
        const MeshData& m = *k->mesh;
        const size_t vertices = m.positions.size();
        if (k->sound)
            for (const auto& t : m.triangles)
                if (t.a >= vertices || t.b >= vertices || t.c >= vertices) {
                    k->sound = false;
                    break;
                }
        std::error_code ec;
        if (k->sound) {
            // (One of the bundle: with the others, once the scene is there: noteFiles.)
            if (!k->bytes.first) std::filesystem::last_write_time(k->path, std::filesystem::file_time_type::clock::now(), ec);
            if (!k->plain) return;
            std::lock_guard<std::mutex> g(lock);
            plain.push_back(k);
            return;
        }
        if (k->bytes.first) {
            keptBundle().drop(k->key);
            std::lock_guard<std::mutex> g(lock);
            broken = k->path.filename().string();
            return;
        }
        {
            auto& c = geometryCacheCounts();
            std::lock_guard<std::mutex> g(c.lock);
            c.broken.insert(k->path);
        }
        std::filesystem::remove(k->path, ec);
        std::lock_guard<std::mutex> g(lock);
        broken = k->path.filename().string();
    }
    void read() {
        for (;;) {
            Kept k;
            packed::Packed run;
            bool whole = false, well = false;
            {
                std::unique_lock<std::mutex> g(lock);
                wake.wait(g, [this] { return !runs.empty() || !queue.empty() || (over && !reading); });
                if (!runs.empty()) {
                    k = std::move(runs.front().first), run = std::move(runs.front().second);
                    runs.pop_front();
                } else if (!queue.empty()) {
                    k = std::move(queue.front());
                    queue.pop_front();
                    whole = true, ++reading;
                } else {
                    return;
                }
            }
            bool threw = false;
            try {
                well = whole ? file(k) : packed::unpack(run);
            } catch (...) {
                threw = true;
                std::lock_guard<std::mutex> g(lock);
                if (!failed) failed = std::current_exception();
            }
            if (whole) {
                {
                    std::lock_guard<std::mutex> g(lock);
                    --reading;
                }
                wake.notify_all();
            }
            if (!threw) done(k, well);
        }
    }
    void end() {
        {
            std::lock_guard<std::mutex> g(lock);
            over = true;
        }
        wake.notify_all();
    }

public:
    std::vector<std::shared_ptr<const MeshData>> meshes;
    void add(std::shared_ptr<KeptMesh> k) {
        meshes.push_back(k->mesh);
        {
            std::lock_guard<std::mutex> g(lock);
            queue.push_back(std::move(k));
        }
        wake.notify_one();
        if (pool.size() < std::min(8u, std::max(1u, std::thread::hardware_concurrency()))) try {
                pool.emplace_back([this] { read(); });
            } catch (const std::system_error&) {
            }
    }
    void finish() {
        end();
        read();
        for (auto& t : pool) t.join();
        pool.clear();
        if (failed) std::rethrow_exception(failed);
        if (!broken.empty()) throw KeptBroken("a kept tessellation was cut short (" + broken + ")");
        PlainMeshes& p = plainMeshes();
        std::lock_guard<std::mutex> g(p.lock);
        for (const auto& k : plain) p.left.emplace_back(k->key, k->mesh);
        plain.clear();
    }
    ~KeptReads() {
        {
            std::lock_guard<std::mutex> g(lock);
            queue.clear(), runs.clear();
        }
        end();
        for (auto& t : pool) t.join();
    }
};
// A mesh's prepared data from the cache, its arrays to be read by reads, or null.
inline std::shared_ptr<MeshData> loadGeometry(const std::string& key, const std::string& mesh, KeptReads& reads) {
    namespace sf = std::filesystem;
    const sf::path path = geometryCacheFolder() / (key + ".x2g");
    auto& c = geometryCacheCounts();
    {
        std::lock_guard<std::mutex> g(c.lock);
        if (c.broken.count(path)) return nullptr;
    }
    const std::pair<const char*, size_t> bytes = keptBundle().find(key);
    std::error_code ec;
    if (!bytes.first && !sf::exists(path, ec)) return nullptr;
    const uint64_t size = bytes.first ? uint64_t(bytes.second) : uint64_t(sf::file_size(path, ec));
    if (ec || size < uint64_t(KeptHead)) return nullptr;
    auto m = std::make_shared<MeshData>();
    uint32_t head[2] = {0, 0}, rates[3] = {0, 0, 0};
    const auto begun = [&](std::istream& f) {
        f.read(reinterpret_cast<char*>(head), sizeof head);
        if (!f || head[0] != GeometryCacheMagic || (head[1] != GeometryFilePlain && head[1] != GeometryFilePacked)) return false;
        f.read(reinterpret_cast<char*>(rates), sizeof rates);
        f.read(reinterpret_cast<char*>(m->worldToObject), sizeof m->worldToObject);
        return bool(f);
    };
    if (bytes.first) {
        BytesIn f(bytes.first, bytes.second);
        if (!begun(f)) return nullptr;
    } else {
        std::ifstream f(path, std::ios::binary);
        if (!begun(f)) return nullptr;
    }
    m->normalRate = rates[0], m->uvRate = rates[1], m->instanced = rates[2] != 0;
    c.reused++, c.reusedBytes += size_t(size);
    meshShapes().now(mesh, path, false);
    auto kept = std::make_shared<KeptMesh>();
    kept->mesh = m, kept->path = path, kept->key = key, kept->bytes = bytes;
    reads.add(std::move(kept));
    return m;
}
