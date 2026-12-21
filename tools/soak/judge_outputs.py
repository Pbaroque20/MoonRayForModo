# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Soak tests' outputs judge (stage B of tools/soak/suite_outputs.py, outside Modo): the captured scene's outputs
rendered by MoonRay and XPU2 (each its own copy of the RDLA, writing files of its own) and MoonLightIPR's AOVs through
its session, and every output file checked.

    judge_outputs.py <capture folder> --moonray <MoonRay runtime> [--xpu2 <runtime-xpu2>]
                     [--engines moonray,xpu2,moonlightipr] [--samples 256] [--fresh] [--timeout 900]

judge.py judges the beauty; this the outputs beside it. Per engine and output:
  - written:   the file is there, an OpenEXR (its header read here), the output's channels in it, of the precision asked;
  - finite:    no NaN or infinity on the cells (depth may be infinite where the camera sees only sky);
  - not zero:  something in it (motion vectors must be zero: nothing moves; a few passes may be empty, said in notes);
  - ranges:    albedo, alpha, visibility, roughness and wireframe in 0..1; light passes not negative; depth that of the
               camera's height over the floor; normals of unit length; positions on their cell; UVs in 0..1;
  - sums:      the five first-event light path expressions (suite_outputs.PARTITION) add up to the beauty, cell by cell;
               MoonLightIPR's Diffuse, Glossy, Emission and Environment background add up to its beauty;
  - alpha:     0 between the tiles, 1 on opaque cells; the EXR as MoonRay writes it straight (the sky in its colour where
               alpha is 0), and as the kit saves it (image_formats.take_out_environment) with the OpenEXR alpha chosen,
               --premultiplied on (After Effects, Nuke) or off (Straight, the default), as Render Animation and Export AOVs
               choose it for each save;
  - Cryptomatte: its header (name, hash, conversion), its manifest the one the kit made of the scene, each cell one matte
               (the furry cell may have its fibres' too) whose ID is the one most of the cell shows, no ID not in the
               manifest; object_id the same IDs; in its own file with Cryptomatte in Its Own File; each category's in its
               own part of a Multi-Part EXR;
  - deep:      a deep EXR beside the render, flattened within DEEP of the beauty;
  - agrees:    XPU2's and MoonLightIPR's outputs against MoonRay's, cell by cell (judge.LIMITS for light, tolerances for
               geometry, the same IDs for Cryptomatte).
Any failure: NOT SHIPPABLE. Writes <capture>/judged-outputs/report.json and index.html."""
import argparse
import html
import json
import math
import os
import queue
import shutil
import struct
import subprocess
import sys
import threading
import time
import types
from array import array
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import judge  # noqa: E402  (also puts tools/, the kit's python and xpu2/interactive on sys.path)

for _name in ('modo', 'lx', 'lxifc', 'lxu'):       # the kit's modules outside Modo (as tools/check_alpha_edges.py does)
    sys.modules.setdefault(_name, types.ModuleType(_name))

SUM = {'moonray': 0.05, 'xpu2': 0.05, 'moonlightipr': 0.02}   # passes against the beauty, of the cell's brightness
DEEP = 0.05
SAME = 0.01
TINY = 1e-4
# The OpenEXR alpha the kit's save is judged with (--premultiplied): False Straight, True Premultiplied.
PREMULTIPLIED = [False]
FILTER_MARGIN = 3          # pixels a tile's edge spreads (the pixel filter), left out of the gaps between tiles
# Absolute tolerances of the geometry outputs against MoonRay's, on each cell's mean.
GEOMETRY = {'depth': 0.5, 'position': 0.05, 'normal': 0.05, 'uv': 0.02, 'alpha': 0.03}
# What each output is checked as: by options.AOVS key, by custom kind, or by MoonLightIPR key.
KIND = {'albedo': 'albedo', 'pbr_validity': 'unit', 'environment_background': 'background', 'alpha': 'alpha', 'depth': 'depth',
        'normal': 'normal', 'geometric_normal': 'normal', 'position': 'position', 'uv': 'uv', 'motion_vectors': 'motion',
        'motion': 'motion', 'wireframe': 'unit', 'sample_count': 'count', 'time_per_pixel': 'time', 'material': 'unit',
        'visibility': 'unit', 'lpe': 'light', 'object_id': 'object_id', 'cryptomatte': 'cryptomatte',
        'moonlightipr_diffuse': 'light', 'moonlightipr_glossy': 'light', 'emission': 'light', 'moonlightipr_shadow': 'unit'}
# A unit output may have two channels: MoonRay's roughness material AOV is a Vec2f (each direction of an anisotropic lobe,
# Aov.cc computeRoughness).
CHANNELS = {'light': (3,), 'albedo': (3,), 'background': (3,), 'unit': (1, 2, 3), 'alpha': (1,), 'depth': (1,), 'normal': (3,),
            'position': (3,), 'uv': (2,), 'motion': (2,), 'count': (1,), 'time': (1,), 'object_id': (1,)}
# Passes that may rightly be empty in this scene (no diffuse transmission; caustics only under the glass ball).
MAY_BE_ZERO = ('subsurface', 'translucency', 'caustics')
PARTITION = ('lp_reflect_diffuse', 'lp_reflect_glossy', 'lp_reflect_mirror', 'lp_transmit', 'lp_seen')
# MoonRay's outputs nearest each MoonLightIPR buffer: kept for reading the two side by side, not judged (MoonLightIPR's
# AOVs are its own set).
MLIPR_REF = {'moonlightipr_diffuse': ['lp_reflect_diffuse'], 'moonlightipr_glossy': ['lp_reflect_glossy', 'lp_reflect_mirror', 'lp_transmit'],
             'emission': ['emission'], 'environment_background': ['environment_background'], 'albedo': ['albedo'], 'depth': ['depth'],
             'normal': ['normal'], 'position': ['position'], 'alpha': ['alpha']}
MLIPR_PASSES = ('moonlightipr_diffuse', 'moonlightipr_glossy', 'emission', 'environment_background')
SUFFIXES = ['R', 'G', 'B', 'A', 'X', 'Y', 'Z', 'U', 'V', 'W']


# -- OpenEXR headers ------------------------------------------------------------------------------------------------
def exr_header(path, limit=1 << 23):
    """An OpenEXR's parts: each its name, type, channels [(name, 'half'|'float'|'uint')] and string attributes; and
    whether it is multi-part and deep. Read here, not by the image tool, so that a Cryptomatte manifest comes whole."""
    with open(path, 'rb') as f:
        data = f.read(limit)
    if data[:4] != b'\x76\x2f\x31\x01':
        raise ValueError('not an OpenEXR file')
    flags = struct.unpack('<I', data[4:8])[0]
    multipart, deep = bool(flags & 0x1000), bool(flags & 0x800)
    parts, pos = [], 8
    while True:
        attrs, channels = {}, []
        while True:
            if pos >= len(data):
                raise ValueError('header longer than %d bytes' % limit)
            if data[pos] == 0:
                pos += 1
                break
            end = data.index(b'\0', pos)
            name = data[pos:end].decode('latin-1')
            pos = end + 1
            end = data.index(b'\0', pos)
            kind = data[pos:end].decode('latin-1')
            pos = end + 1
            size = struct.unpack('<i', data[pos:pos + 4])[0]
            value = data[pos + 4:pos + 4 + size]
            pos += 4 + size
            if kind == 'chlist':
                q = 0
                while q < len(value) and value[q] != 0:
                    e = value.index(b'\0', q)
                    cname = value[q:e].decode('utf-8', 'replace')
                    ptype = struct.unpack('<i', value[e + 1:e + 5])[0]
                    channels.append((cname, {0: 'uint', 1: 'half', 2: 'float'}.get(ptype, '?')))
                    q = e + 17
            elif kind == 'string':
                attrs[name] = value.decode('utf-8', 'replace')
            else:
                attrs[name] = '<%s>' % kind
        parts.append({'name': attrs.get('name', ''), 'type': attrs.get('type', ''), 'channels': channels, 'attrs': attrs})
        if not multipart or pos >= len(data) or data[pos] == 0:
            break
    return {'multipart': multipart, 'deep': deep, 'parts': parts}


def find_channels(header, base):
    """(part index, [channel names] in R,G,B / X,Y,Z order, [types]) of an output, or None."""
    for index, part in enumerate(header['parts']):
        hits = [(n, t) for n, t in part['channels'] if n == base or n.startswith(base + '.')]
        hits = [(n, t) for n, t in hits if n == base or '.' not in n[len(base) + 1:]]
        if hits:
            hits.sort(key=lambda nt: SUFFIXES.index(nt[0].rsplit('.', 1)[-1]) if nt[0].rsplit('.', 1)[-1] in SUFFIXES else 99)
            return index, [n for n, _ in hits], [t for _, t in hits]
    return None


def extract(runtime, exr, header, part, names, pfm, args):
    """Channels of one part as a 3-channel PFM (one channel thrice, two as R, G, R), read top row first."""
    from moonray_modo import native
    if not (pfm.is_file() and not args.fresh and pfm.stat().st_mtime > Path(exr).stat().st_mtime):
        picked = names[:3] if len(names) >= 3 else (names * 3)[:3] if len(names) == 1 else [names[0], names[1], names[0]]
        sub = ['--subimage', str(part)] if header['multipart'] else []
        r = subprocess.run([str(runtime / 'oiiotool.exe'), '--no-autopremult', str(exr)] + sub + ['--ch', ','.join(picked), '-d', 'float', '-o', str(pfm)],
                           env=native.environment(runtime), capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
        if r.returncode:
            raise RuntimeError('oiiotool: ' + (r.stderr or r.stdout)[-300:])
    return judge.read_pfm(pfm)


def flatten(runtime, deep, pfm):
    from moonray_modo import native
    r = subprocess.run([str(runtime / 'oiiotool.exe'), '--no-autopremult', str(deep), '--flatten', '--ch', 'R,G,B', '-d', 'float', '-o', str(pfm)],
                       env=native.environment(runtime), capture_output=True, text=True, creationflags=subprocess.CREATE_NO_WINDOW)
    if r.returncode:
        raise RuntimeError('oiiotool --flatten: ' + (r.stderr or r.stdout)[-300:])
    return judge.read_pfm(pfm)


# -- the picture's regions ------------------------------------------------------------------------------------------
def gap_runs(size, cells):
    """Runs (y, x0, x1) of pixels outside every tile (the sky between them), each tile's edge spread left out."""
    w, h = size
    squares = []
    for c in cells:
        x0, y0, x1, y1 = c['rect']
        half = (x1 - x0) / 2.0 * 0.45 / 0.42 + FILTER_MARGIN      # grid.py: tiles 0.45 of the spacing, rects 0.42
        cx, cy = (x0 + x1) / 2.0, (y0 + y1) / 2.0
        squares.append((cx - half, cy - half, cx + half, cy + half))
    runs = []
    for y in range(h):
        covered = sorted((max(0, int(a)), min(w, int(math.ceil(b)))) for a, top, b, bottom in squares if top <= y <= bottom)
        x = 0
        for a, b in covered:
            if a > x:
                runs.append((y, x, a))
            x = max(x, b)
        if x < w:
            runs.append((y, x, w))
    return runs


def clamp(rect, w, h):
    x0, y0, x1, y1 = rect
    return max(0, x0), max(0, y0), min(w, x1), min(h, y1)


def summarize(image, cells, gaps, tiles=False, unit=False):
    """What the checks need of a picture: its finite values' range and mean, the gaps' mean, and per cell its mean, range,
    non-finite count, luminance tiles (tiles) and share of unit-length vectors (unit)."""
    w, h, v = image
    finite = lambda xs: [x for x in xs if math.isfinite(x)]
    chans = [finite(v[c::3]) for c in range(3)]
    out = {'nonfinite': len(v) - sum(len(c) for c in chans),
           'min': [min(c) if c else 0.0 for c in chans], 'max': [max(c) if c else 0.0 for c in chans],
           'mean': [math.fsum(c) / max(1, len(c)) for c in chans], 'cells': {}}
    gsum, gcount = [0.0, 0.0, 0.0], 0
    for y, x0, x1 in gaps:
        seg = v[(y * w + x0) * 3:(y * w + x1) * 3]
        for c in range(3):
            gsum[c] += math.fsum(finite(seg[c::3]))
        gcount += x1 - x0
    out['gap'] = [s / max(1, gcount) for s in gsum]
    clean = (w, h, [x if math.isfinite(x) else 0.0 for x in v]) if tiles and out['nonfinite'] else image
    for cell in cells:
        x0, y0, x1, y1 = clamp(cell['rect'], w, h)
        cs = [[], [], []]
        bad, units, count = 0, 0, 0
        for y in range(y0, y1):
            seg = v[(y * w + x0) * 3:(y * w + x1) * 3]
            for c in range(3):
                cs[c].extend(seg[c::3])
            if unit:
                for i in range(0, len(seg), 3):
                    length = math.sqrt(seg[i] ** 2 + seg[i + 1] ** 2 + seg[i + 2] ** 2) if all(map(math.isfinite, seg[i:i + 3])) else 0.0
                    units += 0.9 <= length <= 1.1
                    count += 1
        good = [finite(c) for c in cs]
        bad = sum(len(c) for c in cs) - sum(len(c) for c in good)
        out['cells'][cell['name']] = {'mean': [math.fsum(c) / max(1, len(c)) for c in good], 'min': [min(c) if c else 0.0 for c in good],
                                      'max': [max(c) if c else 0.0 for c in good], 'nonfinite': bad,
                                      'unit': units / max(1, count) if unit else None,
                                      'tiles': judge.crop_tiles(clean, cell['rect']) if tiles else None}
    return out


def kind_of(o):
    """How an output (an entry of outputs_expect.json) is checked: MoonRay's light AOVs (result 8) as light."""
    from moonray_modo import options
    found = KIND.get(o['kind']) or KIND.get(o['key'])
    if not found and o['key'] in options.AOVS and options.AOVS[o['key']][1].get('result') == 8:
        found = 'light'
    return found


def lum(rgb):
    return .2126 * rgb[0] + .7152 * rgb[1] + .0722 * rgb[2]


def id_bits(image, cells, ranks=True):
    """Cryptomatte's rank 0 (R the ID, G its coverage) as IDs' bits: every ID with coverage, and each cell's most covered."""
    w, h, v = image
    floats = array('f', v)
    bits = array('I')
    bits.frombytes(floats.tobytes())
    present = {bits[i] for i in range(0, len(v), 3) if v[i + 1] > 0.0 and bits[i] != 0} if ranks else set()
    dominant = {}
    for cell in cells:
        x0, y0, x1, y1 = clamp(cell['rect'], w, h)
        weight = {}
        for y in range(y0, y1):
            for x in range(x0, x1):
                i = (y * w + x) * 3
                weight[bits[i]] = weight.get(bits[i], 0.0) + (v[i + 1] if ranks else 1.0)
        dominant[cell['name']] = max(weight, key=weight.get) if weight else None
    return present, dominant


# -- engines --------------------------------------------------------------------------------------------------------
def engine_files(capture, stem, engine):
    """The RDLA an engine renders and the files its RenderOutputs write. MoonRay renders the RDLA as captured; XPU2 a copy
    whose files are its own (it writes every RenderOutput where the RDLA says, and its -out beauty apart)."""
    token = stem + ('_moonray' if engine == 'moonray' else '__xpu2_aov')
    return {'stem': capture / (stem if engine == 'moonray' else stem + '__xpu2'), 'exr': capture / (token + '.exr'),
            'deep': capture / (token + '.deep.exr'), 'crypto': capture / (token + '.cryptomatte.exr'), 'token': token}


def render(engine, capture, stem, args):
    files = engine_files(capture, stem, engine)
    if engine == 'xpu2':
        text = (capture / (stem + '.rdla')).read_text(encoding='utf-8').replace(stem + '_moonray', files['token'])
        copy = files['stem'].with_suffix('.rdla')
        if not copy.is_file() or copy.read_text(encoding='utf-8') != text:
            copy.write_text(text, encoding='utf-8')
        if args.fresh or not files['exr'].is_file() or files['exr'].stat().st_mtime < copy.stat().st_mtime:
            for stale in (files['exr'], files['stem'].with_name(files['stem'].name + '_xpu2.pfm')):
                if stale.is_file():
                    stale.unlink()
        pfm, took = judge.render_xpu2(files['stem'], args, {})
    else:
        pfm, took = judge.render_moonray(files['stem'], args, {})
    if not files['exr'].is_file():
        raise RuntimeError('%s wrote no %s' % (engine, files['exr'].name))
    return files, pfm, took


class Lipr:
    """MoonLightIPR's session (tools/check_moonlightipr_session.py's), every AOV gathered from the start ('aov' before the
    scene), and each then asked for once the render is done: another picture sent, under its key."""

    def __init__(self, folder):
        import check_moonlightipr_session as fixture
        self.fixture = fixture
        self.s = fixture.Session(folder)
        self.lines = queue.Queue()
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        for raw in self.s.process.stdout:
            self.lines.put(raw.decode('utf-8', errors='replace').strip())
        self.lines.put(None)

    def say(self, text):
        self.s.process.stdin.write((text + '\n').encode())
        self.s.process.stdin.flush()

    def until(self, test, seconds):
        """Lines until test(line, frame) holds; frame (key, width, height, pixels) of a @@MODO_SHARED line, else None."""
        end = time.time() + seconds
        while True:
            try:
                line = self.lines.get(timeout=max(0.1, end - time.time()))
            except queue.Empty:
                raise RuntimeError('MoonLightIPR said nothing for %d s' % seconds)
            if line is None:
                raise RuntimeError('the MoonLightIPR session ended')
            frame = None
            if line.startswith('@@MODO_SHARED '):
                generation, key, width, height, pixels = self.fixture.receive(line, self.s.process.pid)
                frame = (str(generation), key, width, height, pixels) if str(generation) == str(self.s.generation) else None
            if line.startswith('@@MODO_SESSION FAILED %d' % self.s.generation):
                raise RuntimeError('MoonLightIPR rejected the scene')
            if test(line, frame):
                return frame
            if time.time() > end:
                raise RuntimeError('MoonLightIPR: no answer in %d s' % seconds)

    def render(self, scene, size, samples, runtime, out, timeout):
        """{key: pfm path} of the beauty and every AOV."""
        from moonray_modo import moonlightipr_aovs, moonlightipr_scene
        w, h = size
        self.say('view 0 beauty')
        self.say('aov 1 moonlightipr_diffuse')
        payload, keys, _ = moonlightipr_scene.pack(scene, w, h, 0.0, self.s.known, samples, denoise=False, runtime=runtime)
        self.s.send(payload)
        self.until(lambda line, f: line.startswith('@@MODO_SESSION DONE %d' % self.s.generation), timeout)
        self.s.known = keys
        files = {}
        for key, n in sorted(moonlightipr_aovs.AOVS.items(), key=lambda kv: kv[1]) + [('beauty', 0)]:
            self.say('aov %d %s' % (n, key))
            _, got, fw, fh, pixels = self.until(lambda line, f: f is not None and f[1] == key, 60)
            pfm = out / ('frame_1__outputs_moonlightipr_%s.pfm' % key)
            # Frames arrive bottom row first, as a PFM holds them.
            pfm.write_bytes(('PF\n%d %d\n-1.0\n' % (fw, fh)).encode() + pixels)
            files[key] = pfm
        return files

    def close(self):
        try:
            self.say('quit')
            self.s.process.wait(timeout=10)
        except Exception:  # noqa: BLE001
            pass
        if self.s.process.poll() is None:
            self.s.process.kill()


# -- checks ---------------------------------------------------------------------------------------------------------
class Judged:
    def __init__(self):
        self.fails, self.notes, self.table = [], [], {}

    def fail(self, where, why):
        self.fails.append({'where': where, 'why': why})

    def note(self, where, **values):
        self.notes.append(dict(where=where, **values))

    def mark(self, key, engine, text):
        self.table.setdefault(key, {})[engine] = text


def ranges(j, where, kind, s, cells, opaque, expect, key):
    """The output's own checks, on its summary s."""
    lo, hi = min(s['min']), max(s['max'])
    if kind != 'depth' and s['nonfinite']:
        j.fail(where, '%d values not finite' % s['nonfinite'])
    if kind == 'depth' and any(s['cells'][c]['nonfinite'] for c in opaque):
        j.fail(where, 'not finite on opaque cells')
    if kind == 'motion':
        if max(abs(lo), abs(hi)) > 0.01:
            j.fail(where, 'nothing moves, yet motion vectors reach %.3g' % max(abs(lo), abs(hi)))
        return
    if max(abs(lo), abs(hi)) <= 1e-6:
        if key in MAY_BE_ZERO:
            j.note(where, empty=True)
        else:
            j.fail(where, 'all zero')
        return
    if kind == 'light' and lo < -1e-3:
        j.fail(where, 'negative light: %.3g' % lo)
    if kind in ('albedo', 'unit', 'alpha') and (lo < -TINY or hi > 1 + 1e-3):
        j.fail(where, 'outside 0..1: %.4g..%.4g' % (lo, hi))
    if kind == 'alpha':
        if s['gap'][0] > 0.01:
            j.fail(where, 'alpha %.3f between the tiles, where only sky is' % s['gap'][0])
        low = [c for c in opaque if s['cells'][c]['mean'][0] < 0.99]
        if low:
            j.fail(where, 'alpha under 1 on opaque cells: %s' % ', '.join(low))
    if kind == 'count' and lo <= 0:
        j.fail(where, 'pixels with no samples')
    if kind == 'time' and lo < 0:
        j.fail(where, 'negative time')
    height = expect['camera_height']
    for c in opaque:
        cs = s['cells'][c]
        if kind == 'depth' and not (height - 3.0 <= cs['min'][0] and cs['max'][0] <= height + 0.5):
            j.fail(where + ' ' + c, 'depth %.2f..%.2f, the camera being %.0f over the floor' % (cs['min'][0], cs['max'][0], height))
        if kind == 'normal' and cs['unit'] is not None and cs['unit'] < 0.95:
            j.fail(where + ' ' + c, 'only %d%% of normals of unit length' % (100 * cs['unit']))
        if kind == 'uv' and (min(cs['min'][:2]) < -0.01 or max(cs['max'][:2]) > 1.01):
            j.fail(where + ' ' + c, 'UVs outside 0..1')
        if kind == 'position':
            centre = cells[c]['centre']
            reach = expect['spacing'] * 0.5
            if abs(cs['mean'][0] - centre[0]) > reach or abs(cs['mean'][2] - centre[1]) > reach or cs['min'][1] < -0.05 or cs['max'][1] > 3.0:
                j.fail(where + ' ' + c, 'positions off the cell: mean %s, cell at %s' % (['%.2f' % x for x in cs['mean']], centre))
    if kind == 'background':
        on = [c for c in opaque if lum(s['cells'][c]['mean']) > 0.01]
        if on:
            j.fail(where, 'environment background on opaque cells: %s' % ', '.join(on))


def agree(j, where, kind, mine, ref, opaque, limits, scale=None):
    """mine against MoonRay's (ref), cell by cell: light by judge.py's agrees rule, geometry within GEOMETRY."""
    for c, m in mine['cells'].items():
        r = ref['cells'].get(c)
        if not r:
            continue
        if kind in ('light', 'albedo', 'background', 'unit'):
            a, b = lum(m['mean']), lum(r['mean'])
            floor = 0.01 * (scale['cells'][c] if scale else 1.0)
            if max(a, b) <= max(1e-3, floor):
                continue
            ratio = a / max(1e-6, b)
            share = 1.0
            if m['tiles'] and r['tiles']:
                lit = [(x, y) for x, y in zip(m['tiles'], r['tiles']) if y > 1e-3]
                share = sum(1 for x, y in lit if abs(x / y - 1) <= limits[2]) / max(1, len(lit))
            # Indirect light outputs at 16 samples a pixel are noisy tile by tile: where the cell's brightness agrees to a
            # third of the limit (XPU2's glossy indirect 1.00-1.02, 2026-12-01: 58-78% of tiles within 15%), half its tiles
            # agreeing is agreement.
            needed = 0.5 if abs(ratio - 1) <= limits[0] / 3 else limits[1]
            if abs(ratio - 1) > limits[0] or share < needed:
                j.fail('%s %s' % (where, c), 'differs from MoonRay: brightness %.2f, %d%% of tiles within %d%%' % (ratio, 100 * share, 100 * limits[2]))
        elif kind in GEOMETRY and c in opaque:
            n = 1 if kind in ('depth', 'alpha') else 2 if kind == 'uv' else 3
            off = max(abs(x - y) for x, y in zip(m['mean'][:n], r['mean'][:n]))
            if off > GEOMETRY[kind]:
                j.fail('%s %s' % (where, c), 'differs from MoonRay by %.3g (tolerance %.3g)' % (off, GEOMETRY[kind]))


def sums(j, where, passes, beauty, tolerance, cells):
    whole = sum(lum(p['mean']) for p in passes)
    ref = lum(beauty['mean'])
    j.note(where, passes=round(whole, 5), beauty=round(ref, 5))
    if abs(whole - ref) > tolerance * max(1e-6, ref):
        j.fail(where, 'the passes add up to %.4f, the beauty is %.4f' % (whole, ref))
    for c in cells:
        a, b = sum(lum(p['cells'][c]['mean']) for p in passes), lum(beauty['cells'][c]['mean'])
        if abs(a - b) > tolerance * max(1e-3, b):
            j.fail('%s %s' % (where, c), 'the passes add up to %.4f, the beauty is %.4f' % (a, b))


def crypto(j, where, header, files, part_names, expect, cells, runtime, out, args, engine, wanted):
    """Each Cryptomatte the file holds: header, manifest, IDs; the IDs each cell shows by category (returned)."""
    found = {}
    for index, part in enumerate(header['parts']):
        if not any(n == 'Cryptomatte00.R' for n, _ in part['channels']):
            continue
        attrs = part['attrs']
        category = attrs.get('MoonRayForModo/cryptomatteCategory', wanted[0] if wanted else 'object')
        prefix = next((k[:-len('name')] for k, v in attrs.items() if k.startswith('cryptomatte/') and k.endswith('/name')), None)
        w = '%s %s' % (where, category)
        if prefix is None:
            j.fail(w, 'no Cryptomatte header (cryptomatte/<key>/name)')
            continue
        if attrs.get(prefix + 'name') != 'Cryptomatte' or attrs.get(prefix + 'hash') != 'MurmurHash3_32' or attrs.get(prefix + 'conversion') != 'uint32_to_float32':
            j.fail(w, 'Cryptomatte header: name %r, hash %r, conversion %r' % (attrs.get(prefix + 'name'), attrs.get(prefix + 'hash'), attrs.get(prefix + 'conversion')))
        try:
            manifest = json.loads(attrs.get(prefix + 'manifest', ''))
        except ValueError:
            j.fail(w, 'manifest is not JSON')
            continue
        expected = expect['manifests'].get(category) or {}
        if manifest != expected:
            j.fail(w, 'manifest differs from the kit\'s: %d mattes, %d expected; missing %s; extra %s' % (
                len(manifest), len(expected), sorted(set(expected) - set(manifest))[:4], sorted(set(manifest) - set(expected))[:4]))
        image = extract(runtime, files, header, index, ['Cryptomatte00.R', 'Cryptomatte00.G', 'Cryptomatte00.B'],
                        out / ('%s__crypto_%s.pfm' % (Path(files).stem, category)), args)
        present, dominant = id_bits(image, list(cells.values()))
        known = {int(v, 16) for v in manifest.values()}
        stray = present - known
        if stray:
            j.fail(w, '%d IDs in the picture not in the manifest' % len(stray))
        mattes = (expect.get('cell_mattes') or {}).get(category) or {}
        for c, keys in mattes.items():
            fur = (cells[c].get('meta') or {}).get('fur')
            if category != 'asset' and (not keys or (len(keys) != 1 and not fur)):
                j.fail('%s %s' % (w, c), '%d mattes for the cell (one expected): %s' % (len(keys), keys[:3]))
            if category != 'asset' and keys and dominant.get(c) not in {int(manifest.get(k, expected.get(k, '0')), 16) for k in keys}:
                j.fail('%s %s' % (w, c), 'the ID most of the cell shows (%s) is not its matte\'s' % ('%08x' % dominant[c] if dominant.get(c) is not None else None))
        found[category] = dominant
        j.mark('crypto_' + category, engine, '%d mattes' % len(manifest))
    for category in wanted:
        if category not in found:
            j.fail('%s %s' % (where, category), 'no Cryptomatte of this category in %s' % ', '.join(part_names))
    return found


# -- judging --------------------------------------------------------------------------------------------------------
def judge_engine_file(j, engine, files, outputs, expect, cells, opaque, gaps, runtime, out, args, summaries):
    """Every output of the 'outputs' variant in the engine's EXR: channels, ranges; summaries kept for sums and agrees."""
    exr = files['exr']
    header = exr_header(exr)
    beauty = find_channels(header, 'R')
    if not beauty or not all(any(n == x for n, _ in header['parts'][0]['channels']) for x in 'RGB'):
        j.fail('%s beauty' % engine, 'no R, G, B in %s' % exr.name)
    pic = extract(runtime, exr, header, 0, ['R', 'G', 'B'], out / ('%s__beauty.pfm' % exr.stem), args)
    summaries[(engine, 'beauty')] = summarize(pic, cells.values(), gaps, tiles=True)
    for o in outputs:
        key, kind = o['key'], kind_of(o)
        where = '%s %s' % (engine, key)
        if o['kind'] == 'cryptomatte':
            continue
        found = find_channels(header, o['channel'])
        if not found:
            j.fail(where, 'not written: no channel %s in %s' % (o['channel'], exr.name))
            j.mark(key, engine, 'absent')
            continue
        part, names, kinds = found
        if kind in CHANNELS and len(names) not in CHANNELS[kind]:
            j.fail(where, 'channels %s (%d expected)' % (names, CHANNELS[kind][0]))
        want = 'half' if o.get('precision') == 1 else 'float'
        if any(t != want for t in kinds):
            j.fail(where, 'channels are %s, %s asked for' % ('/'.join(sorted(set(kinds))), want))
        try:
            image = extract(runtime, exr, header, part, names, out / ('%s__%s.pfm' % (exr.stem, key)), args)
        except Exception as e:  # noqa: BLE001
            j.fail(where, 'unreadable: %s' % str(e)[-200:])
            continue
        if kind == 'object_id':
            present, dominant = id_bits(image, list(cells.values()), ranks=False)
            summaries[(engine, key)] = {'dominant': dominant}
            mattes = (expect.get('cell_mattes') or {}).get('object') or {}
            manifest = expect['manifests'].get('object') or {}
            for c, keys in mattes.items():
                if keys and c in opaque:
                    ids = {int(manifest[k], 16) for k in keys if k in manifest}
                    if dominant.get(c) not in ids:
                        j.fail('%s %s' % (where, c), 'object ID not the Cryptomatte matte\'s')
            j.mark(key, engine, 'ok')
            continue
        s = summarize(image, cells.values(), gaps, tiles=kind in ('light', 'albedo', 'background', 'unit'), unit=kind == 'normal')
        summaries[(engine, key)] = s
        before = len(j.fails)
        ranges(j, where, kind, s, cells, opaque, expect, key)
        j.mark(key, engine, 'ok, mean %s' % ', '.join('%.3g' % x for x in s['mean'][:len(names)]) if len(j.fails) == before else 'FAIL')
        judge.thumbnail(normalised(image, out / ('%s__%s__view.pfm' % (exr.stem, key)), kind), out / ('%s__%s.png' % (engine, key)), list(cells.values()))
    return header


def normalised(image, pfm, kind):
    """A PFM of the picture made viewable: depth, positions, counts and times scaled to 0..1, vectors moved to 0..1."""
    w, h, v = image
    v = [x if math.isfinite(x) else 0.0 for x in v]
    if kind in ('depth', 'position', 'count', 'time'):
        top = max(1e-6, max(abs(x) for x in v))
        v = [x / top for x in v]
    elif kind in ('normal', 'motion'):
        v = [0.5 + 0.5 * x for x in v]
    rows = [v[(h - 1 - y) * w * 3:(h - y) * w * 3] for y in range(h)]
    pfm.write_bytes(('PF\n%d %d\n-1.0\n' % (w, h)).encode() + struct.pack('<%df' % (w * h * 3), *[x for r in rows for x in r]))
    return pfm


def alpha_kept(j, engine, files, header, cells, opaque, gaps, runtime, out, args, expect):
    """The EXR straight as the engine writes it (the sky in its colour where alpha is 0), and as the kit saves it."""
    from moonray_modo import image_formats, native
    exr = files['exr']
    raw = summarize(extract(runtime, exr, header, 0, ['R', 'G', 'B'], out / ('%s__beauty.pfm' % exr.stem), args), cells.values(), gaps)
    if lum(raw['gap']) < 0.05:
        j.fail('%s alpha straight' % engine, 'the sky is not in the colour where alpha is 0 (%.4f): not MoonRay\'s straight EXR' % lum(raw['gap']))
    saved = out / ('%s__saved.exr' % exr.stem)
    shutil.copyfile(exr, saved)
    on = PREMULTIPLIED[0]
    try:
        changed = image_formats.take_out_environment(runtime, saved, premultiplied=on)
    except RuntimeError as e:
        j.fail('%s alpha premultiplied' % engine, 'the kit could not save it: %s' % str(e)[-200:])
        return
    j.note('%s alpha' % engine, premultiplied=on, changed=changed, raw_gap=round(lum(raw['gap']), 4))
    if on != changed:
        j.fail('%s alpha premultiplied' % engine, '%s chosen, yet the file was %s' % ('premultiplied' if on else 'straight', 'changed' if changed else 'left as it was'))
    if not changed:
        return
    head = exr_header(saved)
    kept = summarize(extract(runtime, saved, head, 0, ['R', 'G', 'B'], out / ('%s__saved.pfm' % exr.stem), args), cells.values(), gaps)
    if lum(kept['gap']) > 0.005:
        j.fail('%s alpha premultiplied' % engine, 'colour %.4f where alpha is 0 (premultiplied: 0)' % lum(kept['gap']))
    for c in opaque:
        a, b = lum(kept['cells'][c]['mean']), lum(raw['cells'][c]['mean'])
        if abs(a - b) > SAME * max(1e-3, b):
            j.fail('%s alpha premultiplied %s' % (engine, c), 'an opaque cell changed: %.4f from %.4f' % (a, b))


def variants(j, engine, capture, expect, cells, opaque, gaps, runtime, out, args, summaries, crypto_ids):
    for name, record in expect['variants'].items():
        if name == 'outputs' or record.get('error'):
            continue
        stem = 'frame_%d__%s' % (expect['frame'], name)
        try:
            files, _, _ = render(engine, capture, stem, args)
            header = exr_header(files['exr'])
        except Exception as e:  # noqa: BLE001
            j.fail('%s %s' % (engine, name), 'did not render: %s' % str(e)[-300:])
            continue
        where = '%s %s' % (engine, name)
        pic = extract(runtime, files['exr'], header, 0, ['R', 'G', 'B'], out / ('%s__beauty.pfm' % files['exr'].stem), args)
        mine, ref = summarize(pic, cells.values(), gaps), summaries.get((engine, 'beauty'))
        if ref and judge.change([lum(mine['cells'][c]['mean']) for c in cells], [lum(ref['cells'][c]['mean']) for c in cells]) > SAME:
            j.fail(where, 'its beauty differs from the outputs variant\'s')
        if name == 'multipart':
            if not header['multipart'] or len(header['parts']) < 2:
                j.fail(where, 'not a multi-part EXR (%d parts)' % len(header['parts']))
            first = [n for n, _ in header['parts'][0]['channels']]
            if not all(x in first for x in 'RGBA'):
                j.fail(where, 'the first part lacks R, G, B, A: %s' % first[:8])
            names = [p['name'] for p in header['parts']]
            for o in record.get('outputs') or []:
                if o['kind'] == 'cryptomatte' or o['key'] in ('alpha', 'environment_background'):
                    continue
                found = find_channels(header, o['channel'])
                if not found:
                    j.fail('%s %s' % (where, o['key']), 'not written')
                elif header['parts'][found[0]]['name'] != (o.get('part') or o['key']):
                    j.fail('%s %s' % (where, o['key']), 'in part %r, not a part of its own' % header['parts'][found[0]]['name'])
            ids = crypto(j, where, header, files['exr'], names, expect, cells, runtime, out, args, engine, record['categories'])
            crypto_ids[(engine, name)] = ids
        if name == 'cryptofile':
            if any(n.startswith('Cryptomatte') for p in header['parts'] for n, _ in p['channels']):
                j.fail(where, 'the Cryptomatte is in the picture too')
            if not files['crypto'].is_file():
                j.fail(where, 'no file of its own (%s)' % files['crypto'].name)
                continue
            own = exr_header(files['crypto'])
            ids = crypto(j, where, own, files['crypto'], [files['crypto'].name], expect, cells, runtime, out, args, engine, record['categories'])
            crypto_ids[(engine, name)] = ids
            if not find_channels(own, 'modo_object_id'):
                j.fail(where, 'object_id not beside the Cryptomatte in its own file')


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument('capture', type=Path)
    p.add_argument('--moonray', type=Path, required=True)
    p.add_argument('--xpu2', type=Path)
    p.add_argument('--engines', default='moonray,xpu2,moonlightipr')
    p.add_argument('--samples', type=int, default=256, help="MoonLightIPR's samples a pixel")
    p.add_argument('--premultiplied', choices=('on', 'off'), default='off',
                   help="the OpenEXR alpha of the kit's save: on Premultiplied, off Straight (the default)")
    p.add_argument('--timeout', type=float, default=900)
    p.add_argument('--fresh', action='store_true')
    a = p.parse_args(argv)
    a.capture, a.moonray = a.capture.resolve(), a.moonray.resolve()
    engines = [e for e in a.engines.split(',') if e]
    if 'moonray' not in engines:
        p.error('MoonRay is the reference: --engines must hold moonray')
    if 'xpu2' in engines and not a.xpu2:
        p.error('--xpu2 is needed for the xpu2 engine')
    if a.xpu2:
        a.xpu2 = a.xpu2.resolve()
    PREMULTIPLIED[0] = a.premultiplied == 'on'
    os.environ['MOONRAY_MODO_RUNTIME'] = str(a.moonray)
    layout = json.loads((a.capture / 'layout.json').read_text(encoding='utf-8'))
    expect = json.loads((a.capture / 'outputs_expect.json').read_text(encoding='utf-8'))
    a.size = tuple(layout.get('resolution') or (640, 480))
    cells = {c['name']: c for c in layout['cells'] if c.get('rect')}
    opaque = [n for n, c in cells.items() if not (c.get('meta') or {}).get('see_through') and not (c.get('meta') or {}).get('fur')]
    gaps = gap_runs(a.size, cells.values())
    out = a.capture / 'judged-outputs'
    out.mkdir(exist_ok=True)
    j = Judged()
    summaries, crypto_ids, times = {}, {}, {}
    began = time.time()
    record = expect['variants'].get('outputs') or {}
    outputs = record.get('outputs') or []
    stem = 'frame_%d__outputs' % expect['frame']
    for c in layout['cells']:
        for e in c.get('errors') or []:
            j.fail(c['name'], 'stage A: ' + e[-300:])
    for name, v in expect['variants'].items():
        if v.get('error'):
            j.fail('variant ' + name, 'stage A: ' + v['error'][-300:])
    if expect['switches'].get('pbr_validity'):
        j.fail('pbr_validity', 'the PBR validity diagnostic was on in Modo: it takes every other output\'s place; turn it off and capture again')
    for engine in [e for e in engines if e != 'moonlightipr']:
        runtime = a.moonray
        try:
            files, _, took = render(engine, a.capture, stem, a)
            times[engine] = took
        except Exception as e:  # noqa: BLE001
            j.fail('%s outputs' % engine, 'did not render: %s' % str(e)[-300:])
            continue
        print('%-8s outputs rendered in %.1f s' % (engine, took), flush=True)
        try:
            header = judge_engine_file(j, engine, files, outputs, expect, cells, opaque, gaps, runtime, out, a, summaries)
            crypto_ids[(engine, 'outputs')] = crypto(j, '%s outputs' % engine, header, files['exr'], [files['exr'].name], expect, cells,
                                                     runtime, out, a, engine, record.get('categories') or ['object'])
            parts = [summaries[(engine, k)] for k in PARTITION if (engine, k) in summaries]
            if len(parts) == len(PARTITION):
                sums(j, '%s light paths' % engine, parts, summaries[(engine, 'beauty')], SUM[engine], cells)
            else:
                j.fail('%s light paths' % engine, 'not every first-event pass was written')
            alpha_kept(j, engine, files, header, cells, opaque, gaps, runtime, out, a, expect)
            if record.get('deep'):
                if not files['deep'].is_file():
                    j.fail('%s deep' % engine, 'no deep EXR (%s)' % files['deep'].name)
                else:
                    dh = exr_header(files['deep'])
                    if not dh['deep'] or 'deep' not in dh['parts'][0]['type']:
                        j.fail('%s deep' % engine, 'not a deep EXR (type %r)' % dh['parts'][0]['type'])
                    flat = summarize(flatten(runtime, files['deep'], out / ('%s__flat.pfm' % files['deep'].stem)), cells.values(), gaps)
                    for c in opaque:
                        x, y = lum(flat['cells'][c]['mean']), lum(summaries[(engine, 'beauty')]['cells'][c]['mean'])
                        if abs(x - y) > DEEP * max(1e-3, y):
                            j.fail('%s deep %s' % (engine, c), 'flattened %.4f, the beauty %.4f' % (x, y))
                    j.mark('deep', engine, 'ok' if dh['deep'] else 'FAIL')
            if engine == 'xpu2':
                own = summarize(judge.read_pfm(files['stem'].with_name(files['stem'].name + '_xpu2.pfm')), cells.values(), gaps)
                if judge.change([lum(own['cells'][c]['mean']) for c in cells], [lum(summaries[(engine, 'beauty')]['cells'][c]['mean']) for c in cells]) > SAME:
                    j.fail('xpu2 beauty', 'its -out picture and its RenderOutput beauty differ')
            variants(j, engine, a.capture, expect, cells, opaque, gaps, runtime, out, a, summaries, crypto_ids)
        except Exception as e:  # noqa: BLE001
            import traceback
            j.fail('%s outputs' % engine, 'judging failed: %s' % traceback.format_exc(limit=3)[-400:])
    # XPU2 against MoonRay.
    if 'xpu2' in engines:
        for o in outputs:
            kind = kind_of(o)
            mine, ref = summaries.get(('xpu2', o['key'])), summaries.get(('moonray', o['key']))
            if not mine or not ref or kind in ('count', 'time', 'motion') or o['key'] == 'wireframe':
                continue
            if kind == 'object_id':
                off = [c for c in opaque if mine['dominant'].get(c) != ref['dominant'].get(c)]
                if off:
                    j.fail('xpu2 object_id', 'IDs differ from MoonRay\'s on %s' % ', '.join(off))
                continue
            agree(j, 'xpu2 %s' % o['key'], kind, mine, ref, opaque, judge.LIMITS['xpu2'])
        for (engine, variant), ids in crypto_ids.items():
            if engine != 'xpu2':
                continue
            for category, dominant in ids.items():
                ref = (crypto_ids.get(('moonray', variant)) or {}).get(category) or {}
                off = [c for c in opaque if ref and dominant.get(c) != ref.get(c)]
                if off:
                    j.fail('xpu2 %s crypto_%s' % (variant, category), 'IDs differ from MoonRay\'s on %s' % ', '.join(off))
    # MoonLightIPR's own AOVs, through its session.
    if 'moonlightipr' in engines:
        session = None
        try:
            session = Lipr(out)
            scene = json.loads((a.capture / (stem + '.json')).read_text(encoding='utf-8'))
            t0 = time.time()
            pfms = session.render(scene, a.size, a.samples, a.moonray, out, a.timeout)
            times['moonlightipr'] = time.time() - t0
            print('moonlightipr AOVs rendered in %.1f s' % times['moonlightipr'], flush=True)
            for key, pfm in pfms.items():
                kind = 'light' if key == 'beauty' else KIND.get(key)
                image = judge.read_pfm(pfm)
                s = summarize(image, cells.values(), gaps, tiles=kind in ('light', 'albedo', 'background', 'unit'), unit=kind == 'normal')
                summaries[('moonlightipr', key)] = s
                if key == 'beauty':
                    continue
                before = len(j.fails)
                ranges(j, 'moonlightipr %s' % key, kind, s, cells, opaque, expect, key)
                j.mark('moonlightipr: ' + key, 'moonlightipr', 'ok, mean %.3g' % lum(s['mean']) if len(j.fails) == before else 'FAIL')
                judge.thumbnail(normalised(image, out / ('moonlightipr__%s__view.pfm' % key), kind), out / ('moonlightipr__%s.png' % key), list(cells.values()))
            sums(j, 'moonlightipr light passes', [summaries[('moonlightipr', k)] for k in MLIPR_PASSES], summaries[('moonlightipr', 'beauty')],
                 SUM['moonlightipr'], cells)
            # MoonLightIPR's AOVs are its own set, not MoonRay's (his word, 2026-11-30): each is judged for itself above
            # (written, values in range) and its light passes against its own beauty, never against MoonRay's outputs.
        except Exception as e:  # noqa: BLE001
            j.fail('moonlightipr AOVs', 'did not render: %s' % str(e)[-300:])
        finally:
            if session:
                session.close()
    verdict = 'SHIPPABLE' if not j.fails else 'NOT SHIPPABLE'
    summary = {'suite': 'outputs', 'verdict': verdict, 'failures': len(j.fails), 'outputs': len(outputs), 'cells': len(cells),
               'engines': engines, 'seconds': round(time.time() - began), 'times': {k: round(v, 2) for k, v in times.items()},
               'premultiplied': PREMULTIPLIED[0]}
    (out / 'report.json').write_text(json.dumps({'summary': summary, 'failures': j.fails, 'notes': j.notes, 'outputs': j.table}, indent=1),
                                     encoding='utf-8')
    page(out, summary, j, engines)
    print('outputs %s: %d failures (%d s). Report: %s' % (verdict, len(j.fails), summary['seconds'], out / 'index.html'))
    return 0 if not j.fails else 1


def page(out, summary, j, engines):
    columns = [e for e in engines]
    rows = ''.join('<tr><td>%s</td><td>%s</td></tr>' % (html.escape(x['where']), html.escape(x['why'])) for x in j.fails)
    table = ''.join('<tr><td>%s</td>%s</tr>' % (html.escape(key), ''.join('<td class="%s">%s</td>' % (
        'bad' if 'FAIL' in v.get(e, '') or v.get(e) == 'absent' else '', html.escape(v.get(e, '')))
        for e in columns)) for key, v in sorted(j.table.items()))
    pics = ''.join('<figure><img src="%s" alt=""><figcaption>%s</figcaption></figure>' % (html.escape(f.name), html.escape(f.stem.replace('__', ' ')))
                   for f in sorted(out.glob('*.png')))
    (out / 'index.html').write_text(
        '<!doctype html><meta charset="utf-8"><title>Soak: outputs</title><style>body{font:13px system-ui;margin:20px}'
        'img{max-width:420px;display:block}figure{margin:0 12px 12px 0}.row{display:flex;flex-wrap:wrap}'
        'table{border-collapse:collapse;margin-bottom:16px}td,th{border:1px solid #ccc;padding:4px}.verdict{font-size:20px;font-weight:bold}'
        '.bad{background:#fdd}</style><p class="verdict">outputs: %s</p><p>%d failures; %d outputs; %d cells; engines %s; %d s; '
        'OpenEXR alpha %s</p><h2>Failures</h2><table>%s</table><h2>Outputs</h2><table><tr><th>output</th>%s</tr>%s</table>'
        '<h2>Pictures</h2><div class="row">%s</div>' % (
            summary['verdict'], summary['failures'], summary['outputs'], summary['cells'], ', '.join(engines), summary['seconds'],
            'premultiplied' if summary['premultiplied'] else 'straight', rows, ''.join('<th>%s</th>' % html.escape(e) for e in columns), table, pics),
        encoding='utf-8')


if __name__ == '__main__':
    sys.exit(main())
