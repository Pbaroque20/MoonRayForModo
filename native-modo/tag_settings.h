// SPDX-License-Identifier: Apache-2.0
// Copyright 2026 Raphael Tobar
// The plugin's settings an item keeps in its MRAY tag (kit properties.py: json.dumps(values, sort_keys=True,
// separators=(',', ':'))), read and written from C++ as Python writes them: each setting's value kept as its own JSON
// text, so that what is not changed comes back byte for byte, the keys in order, numbers as Python's repr gives them
// (40.0, 0.002, 1e-05), so that Python reads a float back as a float (options.object_values checks). No Modo SDK here:
// tests build it alone (tests/test_round_transfer.py).
#pragma once
#include <charconv>
#include <cmath>
#include <cstdlib>
#include <map>
#include <string>

namespace mrtag {

// The end of the JSON value that starts at i (a string, number, literal, array or object), or npos.
inline size_t valueEnd(const std::string& s, size_t i) {
    if (i >= s.size()) return std::string::npos;
    const char c = s[i];
    if (c == '"') {
        for (++i; i < s.size(); ++i) {
            if (s[i] == '\\') { ++i; continue; }
            if (s[i] == '"') return i + 1;
        }
        return std::string::npos;
    }
    if (c == '{' || c == '[') {
        int depth = 0;
        for (; i < s.size(); ++i) {
            const char d = s[i];
            if (d == '"') {
                const size_t end = valueEnd(s, i);
                if (end == std::string::npos) return end;
                i = end - 1;
            } else if (d == '{' || d == '[') {
                ++depth;
            } else if (d == '}' || d == ']') {
                if (--depth == 0) return i + 1;
            }
        }
        return std::string::npos;
    }
    size_t j = i;
    while (j < s.size() && s[j] != ',' && s[j] != '}' && s[j] != ']' && s[j] != ' ' && s[j] != '\t' && s[j] != '\r' && s[j] != '\n') ++j;
    return j > i ? j : std::string::npos;
}

inline size_t skipSpace(const std::string& s, size_t i) {
    while (i < s.size() && (s[i] == ' ' || s[i] == '\t' || s[i] == '\r' || s[i] == '\n')) ++i;
    return i;
}

// A float as Python's repr writes it: the shortest digits that read back the same, fixed from 1e-4 up to below 1e16,
// else with an exponent of at least two digits; always with a point or an exponent (so it reads back as a float).
inline std::string pyFloat(double v) {
    if (!std::isfinite(v)) v = 0.0;
    if (v == 0.0) return std::signbit(v) ? "-0.0" : "0.0";
    char buffer[64];
    const auto made = std::to_chars(buffer, buffer + sizeof buffer, v, std::chars_format::scientific);
    std::string sci(buffer, made.ptr);
    const size_t e = sci.find('e');
    std::string mantissa = sci.substr(0, e);
    const int exponent = std::atoi(sci.c_str() + e + 1);
    const bool negative = mantissa[0] == '-';
    if (negative) mantissa.erase(0, 1);
    std::string digits;
    for (char c : mantissa) if (c != '.') digits += c;
    while (digits.size() > 1 && digits.back() == '0') digits.pop_back();
    std::string out;
    if (exponent >= -4 && exponent < 16) {
        if (exponent >= 0) {
            if (int(digits.size()) <= exponent + 1) out = digits + std::string(size_t(exponent + 1) - digits.size(), '0') + ".0";
            else out = digits.substr(0, size_t(exponent + 1)) + "." + digits.substr(size_t(exponent + 1));
        } else {
            out = "0." + std::string(size_t(-exponent - 1), '0') + digits;
        }
    } else {
        out = digits.substr(0, 1) + (digits.size() > 1 ? "." + digits.substr(1) : std::string()) + "e" + (exponent < 0 ? "-" : "+") +
              (std::abs(exponent) < 10 ? "0" : "") + std::to_string(std::abs(exponent));
    }
    return negative ? "-" + out : out;
}

// The settings of one tag: each key (its text between the quotes) with its value's JSON text.
struct Settings {
    std::map<std::string, std::string> values;

    // false where the text is not a JSON object (the tag is then left as it is).
    bool parse(const std::string& text) {
        values.clear();
        size_t i = skipSpace(text, 0);
        if (i >= text.size() || text[i] != '{') return false;
        i = skipSpace(text, i + 1);
        if (i < text.size() && text[i] == '}') return true;
        while (i < text.size()) {
            if (text[i] != '"') return false;
            const size_t keyEnd = valueEnd(text, i);
            if (keyEnd == std::string::npos) return false;
            const std::string key = text.substr(i + 1, keyEnd - i - 2);
            i = skipSpace(text, keyEnd);
            if (i >= text.size() || text[i] != ':') return false;
            i = skipSpace(text, i + 1);
            const size_t end = valueEnd(text, i);
            if (end == std::string::npos) return false;
            values[key] = text.substr(i, end - i);
            i = skipSpace(text, end);
            if (i < text.size() && text[i] == ',') {
                i = skipSpace(text, i + 1);
                continue;
            }
            return i < text.size() && text[i] == '}';
        }
        return false;
    }

    // As Python writes it: compact, the keys in order.
    std::string text() const {
        std::string out = "{";
        for (const auto& entry : values) {
            if (out.size() > 1) out += ',';
            out += '"' + entry.first + "\":" + entry.second;
        }
        return out + "}";
    }

    double number(const std::string& key, double fallback) const {
        const auto found = values.find(key);
        if (found == values.end()) return fallback;
        char* end = nullptr;
        const double v = std::strtod(found->second.c_str(), &end);
        return end != found->second.c_str() && std::isfinite(v) ? v : fallback;
    }

    bool truth(const std::string& key, bool fallback) const {
        const auto found = values.find(key);
        if (found == values.end()) return fallback;
        return found->second == "true" ? true : found->second == "false" ? false : fallback;
    }
};

}  // namespace mrtag
