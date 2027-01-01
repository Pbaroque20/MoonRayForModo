// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// MR_folded: the maps of a Shader Tree material that come to one colour everywhere, given way to it (moonray_modo/constant_maps.py, which says why, and which
// does the same where this cannot be asked). A material's lines of the scene's text go in, its lines with such maps worked out come back: the same text to the
// letter, by the same rules in the same order and the same sums in doubles. In Python it was the largest part of a car's materials being written, a third of a
// second under its profiler for 24 of them (2027-01-01).
//
// What it does not read exactly as Python's expressions do (a number of another form, a letter that is not ASCII) it leaves to Python, whole. Touches nothing
// of Modo's.
#include <algorithm>
#include <array>
#include <charconv>
#include <cmath>
#include <cstring>
#include <optional>
#include <string>
#include <string_view>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

namespace {
using Text = std::string_view;
using Colour = std::array<double, 3>;
using Entries = std::vector<std::pair<Text, std::string>>;
struct Left {};     // thrown: Python's to do

// The maps of the Shader Tree's making, by how their names begin (constant_maps.OWN).
constexpr Text OWN[] = {"/modo/graph/", "/modo/roughness/", "/modo/refraction/", "/modo/strength/", "/modo/transmission/", "/modo/fresnel/", "/modo/anisotropy/",
                        "/modo/normal/", "/modo/material/", "/modo/absorption/working/", "/modo/absorption/map/"};
bool begins(Text text, Text with) { return text.substr(0, with.size()) == with; }
bool ends(Text text, Text with) { return text.size() >= with.size() && text.substr(text.size() - with.size()) == with; }
bool own(Text name) { return std::any_of(std::begin(OWN), std::end(OWN), [&](Text with) { return begins(name, with); }); }
bool digit(char c) { return c >= '0' && c <= '9'; }
bool word(char c) { return digit(c) || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_'; }
Text stripped(Text text, Text of = " \t\r\f\v") {
    const std::size_t from = text.find_first_not_of(of);
    return from == Text::npos ? Text() : text.substr(from, text.find_last_not_of(of) - from + 1);
}

// Kind("name") at a place, the name without a quote or a backslash in it.
struct Named { Text kind, name; std::size_t end = 0; };
bool named(Text text, std::size_t at, Named& found) {
    std::size_t k = at;
    while (k < text.size() && word(text[k])) ++k;
    if (k == at || k + 1 >= text.size() || text[k] != '(' || text[k + 1] != '"') return false;
    const std::size_t stop = text.find_first_of("\"\\", k + 2);
    if (stop == Text::npos || text[stop] != '"' || stop + 1 >= text.size() || text[stop + 1] != ')') return false;
    found = {text.substr(at, k - at), text.substr(k + 2, stop - k - 2), stop + 2};
    return true;
}
template <class Tell> void eachNamed(Text text, const Tell& tell) {
    for (std::size_t at = 0; at < text.size();) {
        if (!word(text[at])) { ++at; continue; }
        Named found;
        if (named(text, at, found)) { tell(found.name); at = found.end; continue; }
        while (at < text.size() && word(text[at])) ++at;
    }
}

// bind(Kind("name")) or bind(Kind("name"), unit) at a place, the unit with one pair of brackets in it at most.
struct Bound { Named map; Text unit; std::size_t end = 0; };
bool bound(Text text, std::size_t at, Bound& found) {
    if (!begins(text.substr(at), "bind(") || !named(text, at + 5, found.map)) return false;
    std::size_t k = found.map.end;
    found.unit = Text();
    if (k < text.size() && text[k] == ',') {
        if (++k < text.size() && text[k] == ' ') ++k;
        const std::size_t from = k;
        k = text.find_first_of("()", k);
        if (k == Text::npos) return false;
        if (text[k] == '(') {
            k = text.find_first_of("()", k + 1);
            if (k == Text::npos || text[k] != ')') return false;
            ++k;
        }
        found.unit = text.substr(from, k - from);
    }
    if (k >= text.size() || text[k] != ')') return false;
    found.end = k + 1;
    return true;
}

// A number as Python's expression for one has it: a sign, digits with a point somewhere, an exponent.
bool isNumber(Text text) {
    std::size_t at = 0, before = 0, after = 0;
    if (at < text.size() && (text[at] == '-' || text[at] == '+')) ++at;
    while (at < text.size() && digit(text[at])) ++at, ++before;
    if (at < text.size() && text[at] == '.') {
        ++at;
        while (at < text.size() && digit(text[at])) ++at, ++after;
    }
    if (!before && !after) return false;
    if (at < text.size() && (text[at] == 'e' || text[at] == 'E')) {
        ++at;
        if (at < text.size() && (text[at] == '-' || text[at] == '+')) ++at;
        const std::size_t from = at;
        while (at < text.size() && digit(text[at])) ++at;
        if (at == from) return false;
    }
    return at == text.size();
}
double numberOf(Text text) {
    text = stripped(text);
    if (!isNumber(text)) throw Left{};
    if (text[0] == '+') text.remove_prefix(1);
    double value = 0;
    const auto read = std::from_chars(text.data(), text.data() + text.size(), value);
    if (read.ec != std::errc() || read.ptr != text.data() + text.size()) throw Left{};
    return value;
}
std::vector<double> numbersOf(Text text) {
    std::vector<double> out;
    for (std::size_t from = 0;;) {
        const std::size_t comma = text.find(',', from);
        out.push_back(numberOf(text.substr(from, comma == Text::npos ? comma : comma - from)));
        if (comma == Text::npos) return out;
        from = comma + 1;
    }
}
// A plain value as a colour (constant_maps._colour).
std::optional<Colour> colourOf(Text text) {
    text = stripped(text);
    if (isNumber(text)) { const double v = numberOf(text); return Colour{v, v, v}; }
    const std::size_t head = begins(text, "Rgb(") ? 4 : begins(text, "Vec3(") ? 5 : 0;
    if (!head || text.back() != ')') return {};
    const Text inside = text.substr(head, text.size() - head - 1);
    if (inside.find_first_of("()") != Text::npos) return {};
    const std::vector<double> held = numbersOf(inside);
    if (held.size() == 1) return Colour{held[0], held[0], held[0]};
    if (held.size() == 3) return Colour{held[0], held[1], held[2]};
    return {};
}
// (The very number where all three are the same: their mean may be a hair off it.)
double mean(const Colour& c) { return c[0] == c[1] && c[1] == c[2] ? c[0] : (c[0] + c[1] + c[2]) / 3.0; }
// Python's own: the first of two that are equal.
double least(double a, double b) { return b < a ? b : a; }
double most(double a, double b) { return b > a ? b : a; }

// rdla.number: twelve digits, and nothing that is not finite.
void put(std::string& out, double value) {
    if (!std::isfinite(value)) throw Left{};
    char held[40];
    const auto made = std::to_chars(held, held + sizeof held, value, std::chars_format::general, 12);
    if (made.ec != std::errc()) throw Left{};
    out.append(held, made.ptr);
}
std::string vectorOf(const char* kind, const Colour& c) {
    std::string out = kind;
    out += '(';
    for (int k = 0; k < 3; ++k) { if (k) out += ", "; put(out, c[std::size_t(k)]); }
    return out += ')';
}

// shader_tree_transfer._blend, of one channel; false for a mode it has not.
bool blended(int mode, double x, double y, double& out) {
    switch (mode) {
    case 0: out = y; return true;
    case 1: out = x * y; return true;
    case 2: out = x + y; return true;
    case 3: out = x - y; return true;
    case 4: out = 1 - (1 - x) * (1 - y); return true;
    case 5: out = x / most(1e-6, y); return true;
    case 6: out = std::fabs(x - y); return true;
    case 7: out = least(x, y); return true;
    case 8: out = most(x, y); return true;
    case 9: out = x < .5 ? 2 * x * y : 1 - 2 * (1 - x) * (1 - y); return true;
    case 10: out = y < .5 ? 2 * x * y : 1 - 2 * (1 - x) * (1 - y); return true;
    case 11: out = x + y - 2 * x * y; return true;
    case 12: out = y <= .5 ? x - (1 - 2 * y) * x * (1 - x) : x + (2 * y - 1) * ((x <= .25 ? ((16 * x - 12) * x + 4) * x : std::sqrt(most(0.0, x))) - x); return true;
    case 13: out = y >= 1 ? 1.0 : least(1.0, x / most(1e-6, 1 - y)); return true;
    case 14: out = y <= 0 ? 0.0 : 1 - least(1.0, (1 - x) / most(1e-6, y)); return true;
    default: return false;
    }
}

// A map's attributes, each once (the last of several), as Python's dict has them.
struct Held {
    std::vector<std::pair<Text, Text>> all;
    std::vector<std::pair<Text, Colour>> plain;
    explicit Held(const Entries& entries) {
        for (const auto& [key, value] : entries) {
            const auto had = std::find_if(all.begin(), all.end(), [&](const auto& one) { return one.first == key; });
            if (had == all.end()) all.emplace_back(key, value);
            else had->second = value;
        }
    }
    const Text* text(Text key) const {
        for (const auto& one : all) if (one.first == key) return &one.second;
        return nullptr;
    }
    const Colour* colour(Text key) const {
        for (const auto& one : plain) if (one.first == key) return &one.second;
        return nullptr;
    }
    Colour colour(Text key, double otherwise) const { const Colour* held = colour(key); return held ? *held : Colour{otherwise, otherwise, otherwise}; }
    // Whether it has none but these; and whether it has them all besides.
    bool among(std::initializer_list<Text> keys) const {
        return std::all_of(all.begin(), all.end(), [&](const auto& one) { return std::find(keys.begin(), keys.end(), one.first) != keys.end(); });
    }
    bool just(std::initializer_list<Text> keys) const { return all.size() == keys.size() && among(keys); }
};

// What a map with these attributes comes to everywhere (constant_maps._worked_out); nothing where it varies or is not one known here.
std::optional<Colour> workedOut(Text kind, Held& held) {
    for (const auto& [key, value] : held.all) {
        if (key == "positions" || key == "colors" || key == "interpolations") continue;
        const auto colour = colourOf(value);
        if (!colour) return {};
        held.plain.emplace_back(key, *colour);
    }
    const auto stops = [](double v) { return -std::log(most(1e-6, least(1.0, v))); };
    Colour out;
    if (kind == "ModoTextureMap") {
        const double mode = held.colour("mode", 0.0)[0];
        if (mode == 0 && held.among({"mode", "background", "foreground", "blend", "opacity", "mask"})) {
            const Colour below = held.colour("background", 0.0), over = held.colour("foreground", 1.0);
            const double alpha = most(0.0, least(1.0, mean(held.colour("opacity", 1.0)) * mean(held.colour("mask", 1.0))));
            const int blend = int(held.colour("blend", 0.0)[0]);
            for (std::size_t k = 0; k < 3; ++k) {
                double mixed;
                if (!blended(blend, below[k], over[k], mixed)) return {};
                out[k] = alpha == 1.0 ? mixed : below[k] * (1 - alpha) + mixed * alpha;
            }
            return out;
        }
        if (mode == 10 && held.among({"mode", "background", "foreground", "normal", "coordinates"})) {
            // The working space's matrix, a row in each.
            const Colour* const rows[3] = {held.colour("background"), held.colour("normal"), held.colour("coordinates")};
            const Colour* const over = held.colour("foreground");
            if (!over || !rows[0] || !rows[1] || !rows[2]) return {};
            for (std::size_t k = 0; k < 3; ++k) out[k] = (*rows[k])[0] * (*over)[0] + (*rows[k])[1] * (*over)[1] + (*rows[k])[2] * (*over)[2];
            return out;
        }
        if (mode == 11 && held.just({"mode", "foreground", "background"})) {
            // How much a filled solid stops, by the colour that comes through it and how dense it is; and by a distance.
            const double dense = most(0.0, (*held.colour("background"))[0]);
            for (std::size_t k = 0; k < 3; ++k) out[k] = stops((*held.colour("foreground"))[k]) * dense;
            return out;
        }
        if (mode == 4 && held.just({"mode", "foreground", "distance"})) {
            for (std::size_t k = 0; k < 3; ++k) out[k] = stops((*held.colour("foreground"))[k]) / most(1e-9, (*held.colour("distance"))[0]);
            return out;
        }
        return {};
    }
    if (kind == "RampMap" && held.just({"ramp_type", "input", "positions", "colors", "interpolations"}) && (*held.colour("ramp_type"))[0] == 8) {
        std::vector<Colour> colours;
        const Text listed = *held.text("colors");
        for (std::size_t at = listed.find("Rgb("); at != Text::npos;) {
            const std::size_t stop = listed.find_first_of("()", at + 4);
            if (stop == Text::npos || listed[stop] != ')') { at = listed.find("Rgb(", at + 1); continue; }
            const auto colour = colourOf(listed.substr(at, stop + 1 - at));
            if (!colour) return {};
            colours.push_back(*colour);
            at = listed.find("Rgb(", stop + 1);
        }
        const std::vector<double> places = numbersOf(stripped(*held.text("positions"), "{} "));
        if (places.size() != colours.size()) return {};
        for (const double v : numbersOf(stripped(*held.text("interpolations"), "{} "))) if (v != 1) return {};
        if (!std::is_sorted(places.begin(), places.end())) return {};
        const double at = mean(*held.colour("input"));
        if (at <= places[0]) return colours[0];
        for (std::size_t n = 0; n + 1 < places.size(); ++n)
            if (at <= places[n + 1]) {
                const double t = places[n + 1] <= places[n] ? 0.0 : (at - places[n]) / (places[n + 1] - places[n]);
                for (std::size_t k = 0; k < 3; ++k) out[k] = colours[n][k] + (colours[n + 1][k] - colours[n][k]) * t;
                return out;
            }
        return colours.back();
    }
    if (kind == "ColorCorrectGammaMap" && held.just({"input", "gamma"}) && mean(*held.colour("gamma")) > 0) {
        const double by = 1.0 / mean(*held.colour("gamma"));
        for (std::size_t k = 0; k < 3; ++k) {
            const double v = (*held.colour("input"))[k];
            out[k] = v > 0 ? std::pow(v, by) : v;
            if (!std::isfinite(out[k])) throw Left{};       // (too large, which Python says)
        }
        return out;
    }
    return {};
}
// Whether a map is a normal that leans nowhere (constant_maps._flat).
bool leansNowhere(Text kind, const Held& held) {
    const Text* const mode = held.text("mode");
    if (kind != "ModoTextureMap" || !mode || *mode != "1") return false;
    const Text* const normal = held.text("normal");
    const auto way = normal ? colourOf(*normal) : Colour{.5, .5, 1.0};
    if (!way || *way != Colour{.5, .5, 1.0}) return false;
    const Text* const height = held.text("height");
    return !height || colourOf(*height);
}

// One of a multi-line map's lines: the attribute and its value.
bool entryOf(Text line, Entries& out) {
    if (!begins(line, "  [\"")) return false;
    std::size_t at = 4;
    while (at < line.size() && word(line[at])) ++at;
    const Text key = line.substr(4, at - 4), after = "\"] = ";
    if (key.empty() || !begins(line.substr(at), after) || line.size() <= at + after.size() || line.back() != ',') return false;
    at += after.size();
    out.emplace_back(key, std::string(line.substr(at, line.size() - 1 - at)));
    return true;
}
// A map's attributes all on one line, commas between them; false where that is not all there is to it.
bool entriesOf(Text text, Entries& out) {
    for (std::size_t at = 0; at < text.size();) {
        if (!begins(text.substr(at), "[\"")) return false;
        std::size_t k = at + 2;
        while (k < text.size() && word(text[k])) ++k;
        const Text key = text.substr(at + 2, k - at - 2);
        if (key.empty() || !begins(text.substr(k), "\"] = ")) return false;
        const std::size_t from = k += 5;
        while (k < text.size() && text[k] != ',' && text[k] != ')') {
            if (text[k] != '(') { ++k; continue; }
            // Brackets, with others in them but none in those.
            for (++k;;) {
                k = text.find_first_of("()", k);
                if (k == Text::npos) return false;
                if (text[k++] == ')') break;
                k = text.find_first_of("()", k);
                if (k == Text::npos || text[k++] != ')') return false;
            }
        }
        out.emplace_back(key, std::string(text.substr(from, k - from)));
        if (k == text.size()) return true;
        if (!begins(text.substr(k), ", ") || k + 2 == text.size()) return false;
        at = k + 2;
    }
    return true;
}

struct Folding {
    std::unordered_map<std::string, Colour> known;
    std::unordered_set<std::string> flat, needed;

    void need(Text text) { eachNamed(text, [&](Text name) { needed.emplace(name); }); }

    // A value with what is known in it.
    std::string with(Text text) const {
        std::string out;
        std::size_t last = 0;
        for (std::size_t at = text.find("bind("); at != Text::npos;) {
            Bound found;
            if (!bound(text, at, found)) { at = text.find("bind(", at + 1); continue; }
            const auto held = known.find(std::string(found.map.name));
            if (held != known.end() && !found.unit.empty()) {
                if (found.unit.front() == ' ') throw Left{};
                const auto by = colourOf(found.unit);
                if (by && !begins(found.unit, "Vec")) {
                    out.append(text.substr(last, at - last));
                    last = found.end;
                    const Colour& c = held->second;
                    if (begins(found.unit, "Rgb")) out += vectorOf("Rgb", {c[0] * (*by)[0] + 0.0, c[1] * (*by)[1] + 0.0, c[2] * (*by)[2] + 0.0});
                    else put(out, mean(c) * (*by)[0] + 0.0);
                }
            }
            at = text.find("bind(", found.end);
        }
        return out.append(text.substr(last));
    }

    std::string all(Text text, Text asked) {
        std::vector<Text> lines;
        for (std::size_t from = 0;;) {
            const std::size_t stop = text.find('\0', from);
            lines.push_back(text.substr(from, stop == Text::npos ? stop : stop - from));
            if (stop == Text::npos) break;
            from = stop + 1;
        }
        need(asked);
        struct Piece { bool ours = false; std::string name; std::vector<std::string> written; Entries entries; };
        std::vector<Piece> pieces;
        for (std::size_t at = 0; at < lines.size();) {
            const Text line = lines[at];
            Named head;
            const bool headed = named(line, 0, head);
            const Text rest = headed ? line.substr(head.end) : Text();
            const bool opened = headed && rest == " {", whole = headed && !opened && rest.size() >= 5 && begins(rest, " { ") && ends(rest, " }");
            std::size_t end = at;
            Piece piece;
            if (opened) {
                while (end < lines.size() && lines[end] != "}") ++end;
                piece.ours = end < lines.size() && own(head.name);
                for (std::size_t k = at + 1; piece.ours && k < end; ++k) piece.ours = entryOf(lines[k], piece.entries);
            } else if (whole && own(head.name)) piece.ours = entriesOf(rest.substr(3, rest.size() - 5), piece.entries);
            if (!piece.ours) {
                piece.entries.clear();
                for (std::size_t k = at; k < std::min(end + 1, lines.size()); ++k) {
                    // (A line that names nothing is as it was.)
                    piece.written.push_back(lines[k].find("(\"") == Text::npos ? std::string(lines[k]) : with(lines[k]));
                    if (lines[k].find("(\"") != Text::npos) need(piece.written.back());
                }
                pieces.push_back(std::move(piece));
                at = end + 1;
                continue;
            }
            piece.name = head.name;
            Entries& entries = piece.entries;
            if (head.kind == "ModoNormalMap" && entries.size() == 1) {
                const std::string read = entries[0].second;
                Bound found;
                if (bound(read, 0, found) && found.end == read.size() && flat.count(std::string(found.map.name))) entries = {{"input", "Vec3(0, 0, 1)"}};
            }
            for (auto& entry : entries) if (entry.second.find("bind(") != std::string::npos) entry.second = with(entry.second);
            Held held(entries);
            if (const auto comesTo = workedOut(head.kind, held)) known[piece.name] = *comesTo;
            else if (leansNowhere(head.kind, held)) flat.insert(piece.name);
            std::string first(head.kind);
            first.append("(\"").append(head.name).append(opened ? "\") {" : "\") { ");
            if (opened) {
                piece.written.push_back(std::move(first));
                for (const auto& [key, value] : entries) piece.written.push_back(std::string("  [\"").append(key).append("\"] = ").append(value).append(","));
                piece.written.emplace_back("}");
            } else {
                for (std::size_t k = 0; k < entries.size(); ++k)
                    first.append(k ? ", [\"" : "[\"").append(entries[k].first).append("\"] = ").append(entries[k].second);
                piece.written.push_back(first.append(" }"));
            }
            pieces.push_back(std::move(piece));
            at = end + 1;
        }
        // From the last to the first, what is left out needing nothing itself: a map is written where something that is written names it.
        std::vector<const Piece*> kept;
        for (auto piece = pieces.rbegin(); piece != pieces.rend(); ++piece) {
            if (piece->ours && !needed.count(piece->name) && (known.count(piece->name) || flat.count(piece->name))) continue;
            kept.push_back(&*piece);
            if (piece->ours) for (const auto& entry : piece->entries) need(entry.second);
        }
        std::string out;
        bool any = false;
        for (auto piece = kept.rbegin(); piece != kept.rend(); ++piece)
            for (const std::string& line : (*piece)->written) {
                if (any) out += '\0';
                any = true;
                out += line;
            }
        if (!any) throw Left{};
        return out;
    }
};
}  // namespace

// lines: a material's, a nothing (\0) between each and the next; asked: what else names maps of theirs, the same way. What they come to, made its length, good
// until this thread asks again; null where it is Python's to do.
extern "C" __declspec(dllexport) const char* MR_folded(const char* lines, long long size, const char* asked, long long askedSize, long long* made) {
    static thread_local std::string held;
    try {
        if (!lines || size <= 0 || !made) return nullptr;
        const Text text(lines, std::size_t(size)), other(asked ? asked : "", asked ? std::size_t(askedSize) : 0);
        for (const Text one : {text, other})
            for (const char c : one) if (static_cast<unsigned char>(c) >= 128 || c == '\n') return nullptr;
        held = Folding().all(text, other);
        *made = static_cast<long long>(held.size());
        return held.data();
    } catch (...) {}
    return nullptr;
}
