# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""XPU2 past 256 textures: a scene of 300 tiles in a grid, each with a texture file of its own, rendered by XPU2 on the
CPU lane and on the GPU lane alone (validate.py's session protocol). XPU2 refused scenes with 256 textures or more
("At most 256 textures", the user's attic scene, 2026-12-11) and left them to MoonRay XPU; it must render this one
itself, every tile in its own texture's colour.

many_textures_test.py --runtime <runtime-xpu2> [--out <folder>] [--count 300] (maketx from the runtime beside it, or
runtime/release-0.6.3)"""
import argparse
import colorsys
import json
import struct
import subprocess
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import validate  # noqa: E402

ROOT = HERE.parents[1]
COLUMNS = 20


def png(path, rgb, side=8):
    """A small PNG of one colour (no library needed)."""
    raw = b''.join(b'\x00' + bytes(rgb) * side for _ in range(side))

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    path.write_bytes(b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', side, side, 8, 2, 0, 0, 0)) +
                     chunk(b'IDAT', zlib.compress(raw)) + chunk(b'IEND', b''))


def colour(i, count):
    r, g, b = colorsys.hsv_to_rgb(i / count, 0.8, 0.9)
    return [int(round(v * 255)) for v in (r, g, b)]


def scene(folder, count, maketx):
    """The textures and the scene: tile i at column i % COLUMNS, row i // COLUMNS, facing the camera, lit evenly. XPU2
    reads textures as .tx files (the kit makes them): each PNG is made one by the runtime's maketx."""
    textures = folder / 'textures'
    textures.mkdir(parents=True, exist_ok=True)
    for i in range(count):
        source, made = textures / ('tile%03d.png' % i), textures / ('tile%03d.tx' % i)
        if not made.is_file():
            png(source, colour(i, count))
            subprocess.run([str(maketx), str(source), '-o', str(made)], check=True, capture_output=True)
    rows = (count + COLUMNS - 1) // COLUMNS
    width, height = COLUMNS * 1.0, rows * 1.0
    lines = ['local camera = OrthographicCamera("/camera") {',
             '  ["node_xform"] = Mat4(1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, %g, %g, 10, 1),' % (width / 2, height / 2),
             '  ["near"] = 0.1, ["far"] = 100,',
             '}',
             'local lights = {}',
             'table.insert(lights, EnvLight("/environment") { ["intensity"] = 1 })',
             'local lightSet = LightSet("/lightSet")(lights)',
             'local geometries, assignments = {}, {}',
             'for i = 0, %d do' % (count - 1),
             '  local column, row = i %% %d, math.floor(i / %d)' % (COLUMNS, COLUMNS),
             '  local x, y = column + 0.05, row + 0.05',
             '  local map = ImageMap(string.format("/texture/%03d", i)) {',
             '    ["texture"] = string.format("%s/tile%%03d.tx", i),' % textures.as_posix(),
             '    ["texture_coordinates"] = 0,',
             '  }',
             '  local material = DwaBaseMaterial(string.format("/material/%03d", i)) {',
             '    ["albedo"] = bind(map, Rgb(1, 1, 1)), ["roughness"] = 1, ["specular"] = 0,',
             '  }',
             '  local geometry = RdlMeshGeometry(string.format("/tile/%03d", i)) {',
             '    ["vertex_list_0"] = {Vec3(x, y, 0), Vec3(x + 0.9, y, 0), Vec3(x + 0.9, y + 0.9, 0), Vec3(x, y + 0.9, 0)},',
             '    ["vertices_by_index"] = {0, 1, 2, 3},',
             '    ["face_vertex_count"] = {4},',
             '    ["uv_list"] = {Vec2(0, 0), Vec2(1, 0), Vec2(1, 1), Vec2(0, 1)},',
             '    ["is_subd"] = false,',
             '  }',
             '  table.insert(geometries, geometry)',
             '  table.insert(assignments, {geometry, "", material, lightSet})',
             'end',
             'GeometrySet("/geometrySet")(geometries)',
             'local layer = Layer("/layer")(assignments)',
             'SceneVariables {',
             '  ["camera"] = camera, ["layer"] = layer,',
             '  ["image_width"] = %d, ["image_height"] = %d,' % (COLUMNS * 16, rows * 16),
             '}',
             'RenderOutput("/beauty") { ["file_name"] = "%s", ["result"] = 0 }' % (folder / 'beauty.exr').as_posix()]
    path = folder / 'many_textures.rdla'
    text = '\n'.join(lines) + '\n'
    text = text.replace('["near"] = 0.1, ["far"] = 100,', '["near"] = 0.1, ["far"] = 100, ["film_width_aperture"] = %g,' % width)
    path.write_text(text, encoding='utf-8')
    return path, rows


def tiles_drawn(frame, count, rows):
    """How many tiles show their own texture's colour (the middle of each tile, within a margin for lighting)."""
    w, h, channels, pixels = frame  # validate.read_pfm: rows bottom first, as the grid's rows go up
    right = 0
    for i in range(count):
        column, row = i % COLUMNS, i // COLUMNS
        px, py = int((column + 0.5) * w / COLUMNS), min(int((row + 0.5) * h / rows), h - 1)
        at = (py * w + px) * channels
        r, g, b = pixels[at:at + 3]
        # The texture's 8-bit sRGB colour made linear, as the renderer reads it.
        want = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in (c / 255.0 for c in colour(i, count))]
        total, wanted = r + g + b, sum(want)
        if total <= 0:
            continue
        # The same hue: each channel's share of the pixel as of the texture's, the lighting's scale aside.
        if all(abs(c / total - v / wanted) < 0.06 for c, v in zip((r, g, b), want)):
            right += 1
    return right


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--runtime', type=Path, required=True)
    p.add_argument('--out', type=Path, default=ROOT / 'test-results/many-textures')
    p.add_argument('--count', type=int, default=300)
    a = p.parse_args()
    a.out = a.out.resolve()  # the scene names its textures and output by full path: the session runs elsewhere
    a.out.mkdir(parents=True, exist_ok=True)
    maketx = next(p for p in (a.runtime.parent / 'runtime' / 'maketx.exe', ROOT / 'runtime/release-0.6.3/maketx.exe') if p.is_file())
    path, rows = scene(a.out, a.count, maketx)
    exe = a.runtime / 'moonray_xpu2.exe'
    report, failed = {}, False
    for lane, mode in (('cpu', 0), ('gpu', 1)):
        o = argparse.Namespace(scene=[path], spp=4, size=None, threads=0, env=[], timeout=600)
        frame, info = validate.render(o, a.out / lane, exe, validate.xpu2_env(o, mode))
        drawn = tiles_drawn(frame, a.count, rows) if frame else 0
        report[lane] = {'tiles drawn in their colour': drawn, 'of': a.count, 'info': info}
        ok = frame is not None and drawn == a.count
        failed = failed or not ok
        print('%s: %s, %d of %d tiles in their texture\'s colour' % (lane, 'rendered' if frame else 'NOT rendered', drawn, a.count))
    (a.out / 'report.json').write_text(json.dumps(report, indent=1, default=str), encoding='utf-8')
    print('FAILED' if failed else 'PASSED: XPU2 rendered %d textures on each lane' % a.count)
    sys.exit(1 if failed else 0)


if __name__ == '__main__':
    main()
