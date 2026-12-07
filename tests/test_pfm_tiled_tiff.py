# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""A float TIFF oiiotool writes in tiles (a tiled .tx source keeps its tiling) is turned into a PFM as one in strips is
(pfm_files.tiff_to_pfm). A report, 2026-12-07: the bedroom of MoonRay's examples would not preview in MoonLightIPR,
"MoonLightIPR cannot preview this scene: 273", tag 273 being the strips the reader alone took."""
import pathlib
import struct
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import pfm_files  # noqa: E402

WIDTH, HEIGHT, CHANNELS = 20, 18, 3


def pixel(x, y):
    return (float(x), float(y), float(x * 100 + y))


def tiff(tiles=None):
    """A little-endian classic TIFF of 32-bit floats, in one strip or in tiles of the size given."""
    entries, blocks = [], []
    if tiles:
        tw, th = tiles
        across, down = (WIDTH + tw - 1) // tw, (HEIGHT + th - 1) // th
        for ty in range(down):
            for tx in range(across):
                block = b''
                for y in range(th):
                    for x in range(tw):
                        gx, gy = tx * tw + x, ty * th + y
                        block += struct.pack('<3f', *(pixel(gx, gy) if gx < WIDTH and gy < HEIGHT else (-1.0, -1.0, -1.0)))
                blocks.append(block)
    else:
        blocks.append(b''.join(struct.pack('<3f', *pixel(x, y)) for y in range(HEIGHT) for x in range(WIDTH)))
    header = 8
    offsets, at = [], header
    for block in blocks:
        offsets.append(at)
        at += len(block)
    count_of = len(blocks)
    arrays_at = at
    # Out-of-line arrays: offsets then byte counts, then the bits-per-sample triple.
    offsets_bytes = struct.pack('<%dI' % count_of, *offsets)
    counts_bytes = struct.pack('<%dI' % count_of, *[len(b) for b in blocks])
    bits_at = arrays_at + len(offsets_bytes) + len(counts_bytes)
    formats_at = bits_at + 6
    ifd_at = formats_at + 6

    def entry(tag, kind, number, value):
        return struct.pack('<HHI', tag, kind, number) + value

    def inline(kind, value):
        return struct.pack('<H', value) + b'\0\0' if kind == 3 else struct.pack('<I', value)

    entries.append(entry(256, 3, 1, inline(3, WIDTH)))
    entries.append(entry(257, 3, 1, inline(3, HEIGHT)))
    entries.append(entry(258, 3, 3, struct.pack('<I', bits_at)))
    entries.append(entry(259, 3, 1, inline(3, 1)))
    entries.append(entry(262, 3, 1, inline(3, 2)))
    entries.append(entry(277, 3, 1, inline(3, CHANNELS)))
    entries.append(entry(284, 3, 1, inline(3, 1)))
    if tiles:
        entries.append(entry(322, 3, 1, inline(3, tiles[0])))
        entries.append(entry(323, 3, 1, inline(3, tiles[1])))
        entries.append(entry(324, 4, count_of, struct.pack('<I', arrays_at) if count_of > 1 else struct.pack('<I', offsets[0])))
        entries.append(entry(325, 4, count_of, struct.pack('<I', arrays_at + len(offsets_bytes)) if count_of > 1
                             else struct.pack('<I', len(blocks[0]))))
    else:
        entries.append(entry(273, 4, 1, struct.pack('<I', offsets[0])))
        entries.append(entry(278, 3, 1, inline(3, HEIGHT)))
        entries.append(entry(279, 4, 1, struct.pack('<I', len(blocks[0]))))
    entries.append(entry(339, 3, 3, struct.pack('<I', formats_at)))
    entries.sort(key=lambda e: struct.unpack('<H', e[:2])[0])
    ifd = struct.pack('<H', len(entries)) + b''.join(entries) + struct.pack('<I', 0)
    return (b'II' + struct.pack('<HI', 42, ifd_at) + b''.join(blocks) + offsets_bytes + counts_bytes
            + struct.pack('<3H', 32, 32, 32) + struct.pack('<3H', 3, 3, 3) + ifd)


def pfm_rows(path):
    data = path.read_bytes()
    lines = data.split(b'\n', 3)
    body = lines[3]
    rows = [body[y * WIDTH * CHANNELS * 4:(y + 1) * WIDTH * CHANNELS * 4] for y in range(HEIGHT)]
    return list(reversed(rows))  # top row first


class TiledTiff(unittest.TestCase):
    def convert(self, data):
        with tempfile.TemporaryDirectory() as folder:
            source, target = pathlib.Path(folder) / 'in.tif', pathlib.Path(folder) / 'out.pfm'
            source.write_bytes(data)
            pfm_files.tiff_to_pfm(source, target)
            return pfm_rows(target)

    def test_tiles_give_the_same_picture_as_strips(self):
        stripped = self.convert(tiff())
        tiled = self.convert(tiff(tiles=(16, 16)))
        self.assertEqual(tiled, stripped)

    def test_every_pixel_in_its_place(self):
        rows = self.convert(tiff(tiles=(16, 16)))
        for y in (0, 15, 16, HEIGHT - 1):
            for x in (0, 15, 16, WIDTH - 1):
                got = struct.unpack('<3f', rows[y][x * 12:(x + 1) * 12])
                self.assertEqual(got, pixel(x, y))


if __name__ == '__main__':
    unittest.main()
