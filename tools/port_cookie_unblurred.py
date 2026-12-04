# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A cookie filter with no blur: no blur offset at all, rather than a random one times nothing.

CookieLightFilter_v2::eval (and its ISPC copy) moves each lookup by a random offset times the blur radius, the random
pair being data.randVar. MoonRay draws that pair only for a filter that asks for samples (needsSamples(): a blur value
above 0), so with no blur (the defaults, and every IES profile the kit writes as a cookie) the pair is whatever the
memory held, and an offset of NaN times 0 is NaN: the whole lit area NaN (the soak tests, lights, 2026-12-01: every IES
light and cookie filter cell not finite in MoonRay; XPU2 and MoonLightIPR fine).

Unless MoonRay is started with MOONRAY_MODO_COOKIE_UNBLURRED=0 (the plugin's preference off; unset is on), the offset is
nothing where the blur radius is nothing, and the pair is not read. Off, as MoonRay has it. Running it again changes
nothing."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FILTERS = ROOT / 'upstream/openmoonray/moonray/moonray/lib/rendering/pbr/lightfilter'

HEADER = FILTERS / 'ModoCookieUnblurred.h'
HEADER_TEXT = '''// Modo: a cookie filter with no blur takes no blur offset (tools/port_cookie_unblurred.py).
#pragma once

#include <cstdlib>

namespace moonray {
namespace pbr {

/// True unless MoonRay was started with MOONRAY_MODO_COOKIE_UNBLURRED=0. Read once.
inline bool modoCookieUnblurred()
{
    static const bool on = [] {
        const char *value = std::getenv("MOONRAY_MODO_COOKIE_UNBLURRED");
        return !value || value[0] != '0';
    }();
    return on;
}

} // namespace pbr
} // namespace moonray
'''

CC_EDITS = [
    ('''#include <moonray/rendering/pbr/lightfilter/CookieLightFilter_v2_ispc_stubs.h>
''', '''#include <moonray/rendering/pbr/lightfilter/CookieLightFilter_v2_ispc_stubs.h>
#include <moonray/rendering/pbr/lightfilter/ModoCookieUnblurred.h>
'''),
    ('''    Vec2f offset;

    switch (mBlurType) {
''', '''    Vec2f offset(0.0f, 0.0f);

    // Modo: no blur, no offset; the random pair is not drawn then (tools/port_cookie_unblurred.py).
    if (!(modoCookieUnblurred() && filterRadius == 0.f))
    switch (mBlurType) {
'''),
]
# The ISPC filter asks the C++ side for the switch, once per call.
CC_ENTRY = '''
// Modo: the cookie filter's no-blur switch for its ISPC copy (tools/port_cookie_unblurred.py).
extern "C" int
CPP_modoCookieUnblurred()
{
    return moonray::pbr::modoCookieUnblurred() ? 1 : 0;
}
'''
ISPC_EDITS = [
    ('''ISPC_UTIL_EXPORT_UNIFORM_STRUCT_TO_HEADER(CookieLightFilter_v2);
''', '''ISPC_UTIL_EXPORT_UNIFORM_STRUCT_TO_HEADER(CookieLightFilter_v2);

// Modo: no blur, no offset (tools/port_cookie_unblurred.py).
extern "C" uniform int
CPP_modoCookieUnblurred();
'''),
    ('''    Vec2f offset;

    switch (lf->mBlurType) {
''', '''    Vec2f offset = {0.0f, 0.0f};

    // Modo: no blur, no offset; the random pair is not drawn then (tools/port_cookie_unblurred.py).
    if (!(CPP_modoCookieUnblurred() != 0 && filterRadius == 0.f))
    switch (lf->mBlurType) {
'''),
]


def patch(path, edits, tail=''):
    raw = path.read_bytes().decode('utf-8')
    ending = '\r\n' if '\r\n' in raw else '\n'  # each file keeps its own line endings
    text = raw.replace('\r\n', '\n')
    before = text
    for old, new in edits:
        if new in text:
            continue
        if text.count(old) != 1:
            raise SystemExit('%s: expected one match for %r' % (path.name, old.splitlines()[0]))
        text = text.replace(old, new, 1)
    if tail and tail not in text:
        text = text.rstrip('\n') + '\n' + tail
    if text != before:
        path.write_bytes(text.replace('\n', ending).encode('utf-8'))
        return True
    return False


def main():
    changed = []
    if not HEADER.is_file() or HEADER.read_text(encoding='utf-8') != HEADER_TEXT:
        HEADER.write_text(HEADER_TEXT, encoding='utf-8', newline='\n')
        changed.append(HEADER.name)
    if patch(FILTERS / 'CookieLightFilter_v2.cc', CC_EDITS, CC_ENTRY):
        changed.append('CookieLightFilter_v2.cc')
    if patch(FILTERS / 'CookieLightFilter_v2.ispc', ISPC_EDITS):
        changed.append('CookieLightFilter_v2.ispc')
    print('changed: ' + (', '.join(changed) if changed else 'nothing (already ported)'))


if __name__ == '__main__':
    main()
