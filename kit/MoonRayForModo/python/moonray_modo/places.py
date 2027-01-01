# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Where many of a scene's items stand, asked at once (the plug-in's MR_item_places, native-modo/places.cpp): what host.world_matrix says of each, to the last
bit, by one reading of the scene. For the steps of a drag (incremental.refresh_transforms), which asked Modo for them one by one."""
import os
import struct


def read(scene, identities):
    """{identity: its sixteen numbers}, without those that are not in the scene or stand nowhere; {} where the plug-in does not give them (one built before it,
    or MOONRAY_MODO_PLACES=0, to compare): each is asked for by itself then."""
    identities = [str(identity) for identity in identities]
    if not identities or os.environ.get('MOONRAY_MODO_PLACES') == '0' or any('\n' in identity for identity in identities):
        return {}
    try:
        import ctypes
        import lx
        from . import evaluated
        call = evaluated._load().MR_item_places
        call.argtypes = [ctypes.c_void_p, ctypes.c_double, ctypes.c_char_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p]
        call.restype = ctypes.c_int
        count = len(identities)
        places, there = ctypes.create_string_buffer(128 * count), ctypes.create_string_buffer(count)
        held = lx.object.Scene(scene)
        found = call(held.__peekobj__(), float(lx.service.Selection().GetTime()), '\n'.join(identities).encode('utf-8'), count, places, there)
    except (ImportError, AttributeError, RuntimeError, OSError):
        return {}
    if found < 0:
        return {}
    return {identity: list(place) for identity, place, said in zip(identities, struct.iter_unpack('<16d', places.raw), there.raw) if said}
