# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Soak tests' judge (stage B of every suite, outside Modo): a suite's captured frames rendered by every engine, each
cell of the grid cropped by the layout tools/soak/grid.py wrote, and judged.

    judge.py <capture folder> --moonray <MoonRay runtime> [--xpu2 <runtime-xpu2>] [--engines moonray,xpu2,moonlightipr]
             [--fresh] [--timeout 900]

Each frame (each path: form, moonshine, converted) is rendered once by each engine, timed. A frame's meta may carry
'env' (environment variables for its render: the Source Overrides suite turns a switch off and on so).

The checks, per cell (or per frame for whole-picture frames):
  - renders:  finite and not black;
  - toggle:   the cell on frame 2 differs from frame 1 (the property took effect): the mean of 8x8 tile luminance
              differences at least RESPOND of the cell's mean;
  - series:   each cell of a series differs from the one before it (a value that changes nothing is redundant);
  - frame:    a whole-picture frame against the frame it names: 'differs' (picture or render time: a value that changes
              neither is redundant), 'same' (the picture within SAME: a switch off renders as MoonRay itself), 'faster'
              or 'slower' (render time, by TIME);
  - agrees:   with MoonRay's same cell (XPU2, MoonLightIPR): brightness within LIMITS, most tiles within tolerance;
  - one way:  the cell through each path within ONE_WAY of the form's.
A cell's own errors in stage A are failures too. Any failure: NOT SHIPPABLE. Writes <capture>/judged/report.json and
index.html: a section per frame, its picture with each cell outlined green or red, and a table of every failure."""
import argparse
import html
import json
import math
import os
import struct
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / 'tools'), str(ROOT / 'kit/MoonRayForModo/python'), str(ROOT / 'xpu2/interactive')]
TILE = 8
# What a series marked subtle must change by, each value against the one before it.
SUBTLE = 0.002
RESPOND = 0.02
RESPOND_SHARE = 0.03
SAME = 0.01
# A cell this dark in both engines is judged by how far apart they are, not by their ratio.
DIM, DIM_APART = 0.02, 0.004
TIME = 0.10
ONE_WAY = 0.10
LIMITS = {'xpu2': (0.10, 0.80, 0.15), 'moonlightipr': (0.20, 0.60, 0.25)}  # brightness, tile share, tile tolerance
# Each engine against Modo's own render in cells marked 'modo' (Grid.modo_render: a self-lit texture, the same numbers in
# either renderer): Modo's sampling and filtering are its own, so a little looser than XPU2 against MoonRay.
MODO_LIMITS = (0.10, 0.70, 0.20)
# Differences from MoonRay the user accepted (docs/DECISIONS_BACKLOG.md, Option A, 2026-12-03): (suite, cell, engine,
# frame, why). Only "differs from MoonRay" in that cell, engine and frame becomes a note; anything else still fails.
ACCEPTED = (
    ('materials', 'roughness_0p95', 'moonlightipr', 3,
     'decisions backlog 7: very rough strong highlights, MoonLightIPR nearer Modo (0.451) than MoonRay (0.317; Modo 0.411)'),
    ('geometry', 'ocean_plane', 'moonlightipr', 9,
     "decisions backlog 8: the sun's glint on waves MoonLightIPR displaces, which MoonRay is given as a normal map"),
)


# -- images ---------------------------------------------------------------------------------------------------------
def read_pfm(path):
    data = Path(path).read_bytes()
    parts = data.split(b'\n', 3)
    w, h = map(int, parts[1].split())
    n = w * h * 3
    values = struct.unpack(('<' if float(parts[2]) < 0 else '>') + '%df' % n, parts[3][:n * 4])
    # PFM rows run bottom to top: turned so row 0 is the top, as the layout's rectangles are.
    rows = [values[(h - 1 - y) * w * 3:(h - y) * w * 3] for y in range(h)]
    return w, h, [x for row in rows for x in row]


def to_pfm(moonray, exr, pfm):
    """The EXR's RGB as a PFM, and its alpha (where it has one) as <pfm>_alpha.pfm, grey in RGB."""
    # Through a float TIFF (pfm_files): oiiotool's own PFM writer turns each block of rows over, and the grid's frames
    # (2240 x 2560, over its ~5.7 Mpx block) came out with MoonRay's and XPU2's pictures 64 rows off, which judged every
    # cell of theirs against the wrong pixels (MoonLightIPR's PFMs, written by its session, were right).
    from moonray_modo import native, pfm_files

    def oiio(channels, target):
        def write(tiff):
            r = subprocess.run([str(moonray / 'oiiotool.exe'), str(exr), '--ch', channels, '-d', 'float', '--compression', 'none',
                                '-o', str(tiff)], env=native.environment(moonray), capture_output=True, text=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            if r.returncode:
                raise RuntimeError('oiiotool: ' + (r.stderr or r.stdout)[-400:])
        pfm_files.through_tiff(write, target)
    oiio('R,G,B', pfm)
    try:
        oiio('A,A,A', pfm.with_name(pfm.stem + '_alpha.pfm'))
    except RuntimeError:
        pass   # no alpha


def crop_tiles(image, rect):
    """Mean luminance of TILE x TILE tiles within rect (the whole picture with rect None)."""
    w, h, v = image
    x0, y0, x1, y1 = rect or (0, 0, w, h)
    x0, y0, x1, y1 = max(0, x0), max(0, y0), min(w, x1), min(h, y1)
    out = []
    for ty in range(y0, y1 - TILE + 1, TILE):
        for tx in range(x0, x1 - TILE + 1, TILE):
            s = 0.0
            for y in range(ty, ty + TILE):
                row = y * w * 3
                for x in range(tx, tx + TILE):
                    i = row + x * 3
                    s += .2126 * v[i] + .7152 * v[i + 1] + .0722 * v[i + 2]
            out.append(s / (TILE * TILE))
    return out


def mean(values):
    return sum(values) / max(1, len(values))


def change(a, b):
    return mean([abs(x - y) for x, y in zip(a, b)]) / max(1e-6, max(mean(a), mean(b)))


def changed_share(a, b, floor=0.02, by=0.10):
    """The share of tiles that changed by more than a tenth of their own value: what a change confined to a small
    part of a cell shows (an n-gon's gap filled, a pane's shadow lightened), which the mean over the cell hides
    beside a bright glow."""
    moved = sum(1 for x, y in zip(a, b) if abs(x - y) > by * max(x, y, floor))
    return moved / max(1, min(len(a), len(b)))


def scene_text(capture, frame, path):
    """A frame's captured scene without what names the frame (its output files)."""
    import re
    source = capture / ('frame_%d__%s.rdla' % (frame, path))
    if not source.is_file():
        return None
    return re.sub(r'frame_\d+__', 'frame__', source.read_text(encoding='utf-8', errors='replace'))


def redundant_bug(capture, frame, against, path, engine, images, own=0.0, floor=None):
    """Why a setting that changed neither picture nor time is a bug, or None: MoonRay's scene the same as the other
    frame's (the setting not written), or MoonRay's picture answering it where this engine's does not (own, this
    engine's change, under half MoonRay's: XPU2's 1.6% at Mirror depth 8 beside MoonRay's 2.1% answers it, 2026-12-01).
    Each change is taken net of its engine's frame-to-frame noise (floor): MoonRay's own noise, a new seed each frame,
    was read as an answer that MoonLightIPR, the same seed every frame, lacked (Total bounces 2 changed no cell in
    either engine, and the depth frames moved MoonLightIPR's cells as MoonRay's, 2026-12-02)."""
    if engine == 'moonray':
        x, y = scene_text(capture, frame, path), scene_text(capture, against, path)
        return 'the setting is not in the scene' if x is not None and x == y else None
    m, n = images.get((frame, path, 'moonray')), images.get((against, path, 'moonray'))
    if m and n:
        floor = floor or {}
        theirs = max(0.0, change(crop_tiles(m, None), crop_tiles(n, None)) - floor.get('moonray', 0.0))
        own = max(0.0, own - floor.get(engine, 0.0))
        if theirs >= RESPOND and own < 0.5 * theirs:
            return 'MoonRay answers it, this engine does not'
    return None


def responds(a, b):
    return change(a, b) >= RESPOND or changed_share(a, b) >= RESPOND_SHARE


def responds_in_modo(a, b):
    """Whether Modo's own render changed: as responds, but a cell dark in both frames that moved less than DIM_APART
    has not (a black Constant's faint edges, measured against nearly nothing, read as a 44% change, 2026-12-02)."""
    if max(mean(a), mean(b)) < DIM and mean([abs(x - y) for x, y in zip(a, b)]) < DIM_APART:
        return False
    return responds(a, b)


# -- engines --------------------------------------------------------------------------------------------------------
def fresh_enough(result, source, args):
    return result.is_file() and not args.fresh and result.stat().st_mtime > source.stat().st_mtime


def textures_gone(source):
    """The texture files a captured scene names that are no longer on disk: the kit's texture cache lets old files go
    once it is full, and a capture judged days later then renders magenta where they were (2026-12-01: XPU2's
    source overrides and outputs). Raised as a stale capture, to be captured again, not judged."""
    import re
    # Not the scene's own outputs (a RenderOutput's file_name, written by the render), only what it reads.
    text = '\n'.join(line for line in source.read_text(encoding='utf-8', errors='replace').splitlines()
                     if '"file_name"' not in line and 'output' not in line.split('=')[0].lower())
    def present(name):
        path = Path(name.replace('\\', '/'))
        if '<UDIM>' in path.name:
            # A UDIM set: its tiles (tile.1001.tx ...), not a file of that name (geometry, 2026-12-01: every UDIM
            # capture was called stale).
            return any(path.parent.glob(path.name.replace('<UDIM>', '[0-9][0-9][0-9][0-9]')))
        return path.is_file()
    gone = sorted({p for p in re.findall(r'"([A-Za-z]:[^"]+\.(?:tx|exr|png|jpe?g|tiff?|hdr))"', text) if not present(p)})
    if gone:
        raise RuntimeError('stale capture: %d texture file(s) it names are gone (the texture cache let them go), '
                           'capture again: %s' % (len(gone), ', '.join(Path(g.replace('\\', '/')).name for g in gone[:3])))


def render_moonray(stem, args, env_extra):
    from moonray_modo import native
    exr, pfm = stem.with_name(stem.name + '_moonray.exr'), stem.with_name(stem.name + '_moonray.pfm')
    source = stem.with_suffix('.rdla')
    if fresh_enough(pfm, source, args) and stem.with_name(stem.name + '_moonray.time').is_file():
        return pfm, float(stem.with_name(stem.name + '_moonray.time').read_text())
    textures_gone(source)
    env = dict(native.environment(args.moonray), **env_extra)
    began = time.time()
    r = subprocess.run([str(args.moonray / 'moonray.exe')] + native.arguments(source, exr, 0, 'auto'), env=env, cwd=str(stem.parent),
                       capture_output=True, text=True, timeout=args.timeout, creationflags=subprocess.CREATE_NO_WINDOW)
    took = time.time() - began
    if r.returncode or not exr.is_file():
        raise RuntimeError('moonray.exe failed: ' + (r.stdout + r.stderr)[-600:])
    to_pfm(args.moonray, exr, pfm)
    stem.with_name(stem.name + '_moonray.time').write_text('%.3f' % took)
    return pfm, took


def render_xpu2(stem, args, env_extra):
    exr, pfm = stem.with_name(stem.name + '_xpu2.exr'), stem.with_name(stem.name + '_xpu2.pfm')
    source = stem.with_suffix('.rdla')
    if fresh_enough(pfm, source, args) and stem.with_name(stem.name + '_xpu2.time').is_file():
        return pfm, float(stem.with_name(stem.name + '_xpu2.time').read_text())
    # No RDL2_DSO_PATH, as the kit gives none: moonray_xpu2 names its own folder's scene classes, and where it falls back
    # to MoonRay it puts back the caller's, which named the proxies alone (MoonRay could not find PerspectiveCamera).
    env = dict(os.environ, PATH=os.pathsep.join([str(args.xpu2), str(args.moonray), os.environ.get('PATH', '')]), **env_extra)
    env.pop('RDL2_DSO_PATH', None)
    textures_gone(source)
    # The captured scene's outputs name the MoonRay picture: XPU2 renders a copy whose outputs are its own.
    own = stem.with_name(stem.name + '_xpu2.rdla')
    own.write_text(source.read_text(encoding='utf-8').replace('_moonray.exr', '_xpu2.exr'), encoding='utf-8')
    began = time.time()
    r = subprocess.run([str(args.xpu2 / 'moonray_xpu2.exe'), 'render', '-in', str(own), '-out', str(exr)], env=env, cwd=str(stem.parent),
                       capture_output=True, text=True, timeout=args.timeout, creationflags=subprocess.CREATE_NO_WINDOW)
    took = time.time() - began
    if r.returncode or not exr.is_file():
        raise RuntimeError('moonray_xpu2 render failed: ' + (r.stdout + r.stderr)[-600:])
    if 'fallback' in (r.stdout + r.stderr).lower():
        raise RuntimeError('XPU2 fell back to MoonRay: ' + (r.stdout + r.stderr)[-300:])
    to_pfm(args.moonray, exr, pfm)
    stem.with_name(stem.name + '_xpu2.time').write_text('%.3f' % took)
    return pfm, took


class MoonLightIPR:
    """build/moonlightipr's session, given each snapshot as the kit packs it; a session for each set of environment
    variables (it reads them as it starts)."""

    def __init__(self, folder, runtime, samples):
        self.folder, self.runtime, self.samples = folder, runtime, samples
        self.sessions = {}
        # Each frame's Uniform Fill Light by its stem, where its meta sets one (main).
        self.environment = {}

    def session(self, env_extra):
        key = tuple(sorted(env_extra.items()))
        if key not in self.sessions:
            import check_moonlightipr_session as fixture
            saved = {k: os.environ.get(k) for k in env_extra}
            os.environ.update(env_extra)
            try:
                s = fixture.Session(self.folder)
            finally:
                for k, v in saved.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
            s.runtime = self.runtime
            self.sessions[key] = s
        return self.sessions[key]

    def render(self, stem, args, env_extra):
        from moonray_modo import moonlightipr_scene
        pfm = stem.with_name(stem.name + '_moonlightipr.pfm')
        source = stem.with_suffix('.json')
        timing = stem.with_name(stem.name + '_moonlightipr.time')
        if fresh_enough(pfm, source, args) and timing.is_file():
            return pfm, float(timing.read_text())
        s = self.session(env_extra)
        scene = json.loads(source.read_text(encoding='utf-8'))
        # The Uniform Fill Light: the kit hands it to MoonLightIPR beside the snapshot (render.py, the panel's
        # 'environment'), as stage A hands it to rdla.scene_text, so the snapshot does not carry it; the frame's meta does.
        environment = float(scene.get('_environment', self.environment.get(stem.name, 0.0)))
        w, h = args.size
        # The fixture keeps only frames of its own size (WIDTH, HEIGHT): the grid's.
        import check_moonlightipr_session as fixture
        fixture.WIDTH, fixture.HEIGHT = w, h
        began = time.time()
        # The kit's own side of a switch (native._switch outside Modo reads the environment) while the scene is packed.
        saved = {k: os.environ.get(k) for k in env_extra}
        os.environ.update(env_extra)
        try:
            payload, keys, _ = moonlightipr_scene.pack(scene, w, h, environment, s.known, self.samples, denoise=False, runtime=s.runtime)
        finally:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        s.send(payload)
        result = s.wait()
        took = time.time() - began
        if result['event'] != 'DONE':
            raise RuntimeError('MoonLightIPR did not finish the scene')
        s.known = keys
        # The session's frames arrive bottom row first, as a PFM holds them (check_moonlightipr_session.py).
        pfm.write_bytes(('PF\n%d %d\n-1.0\n' % (w, h)).encode() + result['pixels'])
        timing.write_text('%.3f' % took)
        return pfm, took

    def close(self):
        for s in self.sessions.values():
            try:
                s.process.stdin.write(b'quit\n')
                s.process.stdin.flush()
                s.process.wait(timeout=10)
            except Exception:  # noqa: BLE001
                pass
            if s.process.poll() is None:
                s.process.kill()


def thumbnail(pfm, png, cells=None, fails=()):
    """The picture as a PNG with each cell outlined: green judged well, red failed."""
    import validate
    w, h, v = read_pfm(pfm)
    v = list(v)
    for c in cells or ():
        if not c.get('rect'):
            continue
        x0, y0, x1, y1 = c['rect']
        colour = (1.0, 0.0, 0.0) if c['name'] in fails else (0.0, 0.8, 0.0)
        for x in range(max(0, x0), min(w, x1)):
            for y in (max(0, y0), min(h - 1, y1 - 1)):
                v[(y * w + x) * 3:(y * w + x) * 3 + 3] = colour
        for y in range(max(0, y0), min(h, y1)):
            for x in (max(0, x0), min(w - 1, x1 - 1)):
                v[(y * w + x) * 3:(y * w + x) * 3 + 3] = colour
    # validate.preview takes rows bottom first, as a PFM holds them.
    rows = [v[(h - 1 - y) * w * 3:(h - y) * w * 3] for y in range(h)]
    validate.preview((w, h, 3, [x for r in rows for x in r]), png)


# -- judging --------------------------------------------------------------------------------------------------------
def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n\n')[0], formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument('capture', type=Path)
    p.add_argument('--moonray', type=Path, required=True)
    p.add_argument('--xpu2', type=Path)
    p.add_argument('--engines', default='moonray,xpu2,moonlightipr')
    p.add_argument('--samples', type=int, default=256, help="MoonLightIPR's samples a pixel")
    p.add_argument('--timeout', type=float, default=900)
    p.add_argument('--fresh', action='store_true')
    a = p.parse_args(argv)
    a.moonray = a.moonray.resolve()
    # Absolute: each engine runs in the capture's folder, and a relative scene path from there named nothing (XPU2: "Could
    # not open file for reading", every frame FAILED).
    a.capture = a.capture.resolve()
    engines = [e for e in a.engines.split(',') if e]
    if 'xpu2' in engines and not a.xpu2:
        p.error('--xpu2 is needed for the xpu2 engine')
    if a.xpu2:
        a.xpu2 = a.xpu2.resolve()
    os.environ['MOONRAY_MODO_RUNTIME'] = str(a.moonray)
    layout = json.loads((a.capture / 'layout.json').read_text(encoding='utf-8'))
    a.size = tuple(layout.get('resolution') or (640, 480))
    frames = {int(k): v for k, v in layout['frames'].items()}
    cells = layout['cells']
    paths = layout.get('paths') or ['form']
    out = a.capture / 'judged'
    out.mkdir(exist_ok=True)
    mlipr = MoonLightIPR(out, a.moonray, a.samples) if 'moonlightipr' in engines else None
    if mlipr:
        for f, spec in frames.items():
            fill = ((spec.get('meta') or {}).get('settings') or {}).get('environment')
            if fill is not None:
                for path in paths:
                    mlipr.environment['frame_%d__%s' % (f, path)] = float(fill)
    images, alphas, times, fails, notes = {}, {}, {}, [], []
    began = time.time()

    def fail(where, why):
        for suite, cell, engine, frame, reason in ACCEPTED:
            if (layout.get('suite') == suite and why.startswith('differs from MoonRay')
                    and re.fullmatch(r'%s \w+ %s frame %d' % (re.escape(cell), engine, frame), where)):
                notes.append({'where': where, 'accepted': reason, 'why': why})
                return
        fails.append({'where': where, 'why': why})

    try:
        path_env = layout.get('path_env') or {}
        for f in sorted(frames):
            frame_env = {k: str(v) for k, v in (frames[f].get('meta') or {}).get('env', {}).items()}
            for path in paths:
                env_extra = dict(frame_env, **{k: str(v) for k, v in (path_env.get(path) or {}).items()})
                stem = a.capture / ('frame_%d__%s' % (f, path))
                if not stem.with_suffix('.rdla').is_file():
                    continue
                for engine in engines:
                    if (frames[f].get('meta') or {}).get('engines') and engine not in frames[f]['meta']['engines']:
                        continue  # a frame for some engines only (a setting another engine does not have)
                    try:
                        render = {'moonray': render_moonray, 'xpu2': render_xpu2}.get(engine) or mlipr.render
                        pfm, took = render(stem, a, env_extra)
                        images[(f, path, engine)] = read_pfm(pfm)
                        alpha = pfm.with_name(pfm.stem + '_alpha.pfm')
                        if alpha.is_file():
                            alphas[(f, path, engine)] = read_pfm(alpha)
                        times[(f, path, engine)] = took
                    except Exception as e:  # noqa: BLE001
                        fail('frame %d %s %s' % (f, path, engine), 'did not render: %s' % str(e)[-300:])
                    print('frame %-3d %-10s %-13s %s' % (f, path, engine, '%.1f s' % times[(f, path, engine)]
                                                          if (f, path, engine) in times else 'FAILED'), flush=True)
        # Modo's own render of each frame (Grid.modo_render), where the suite asked for it: the reference of cells
        # marked 'modo'.
        for f in sorted(frames):
            exr = a.capture / ('frame_%d__modo.exr' % f)
            if exr.is_file():
                pfm = out / ('frame_%d__modo.pfm' % f)
                try:
                    if a.fresh or not pfm.is_file() or pfm.stat().st_mtime < exr.stat().st_mtime:
                        to_pfm(a.moonray, exr, pfm)
                    images[(f, 'form', 'modo')] = read_pfm(pfm)
                except Exception as e:  # noqa: BLE001
                    fail('frame %d modo' % f, "Modo's render could not be read: %s" % str(e)[-200:])
        per_cell = {}
        blacks = {}
        for c in cells:
            for e in c.get('errors') or []:
                fail(c['name'], 'stage A: ' + e[-300:])
        for (f, path, engine), image in images.items():
            for c in cells:
                if f not in c['frames']:
                    continue
                t = crop_tiles(image, c['rect'])
                per_cell[(c['name'], f, path, engine)] = t
                if not all(math.isfinite(x) for x in t):
                    fail('%s frame %d %s %s' % (c['name'], f, path, engine), 'not finite')
                elif mean(t) <= 1e-4 and engine != 'modo':
                    blacks.setdefault((c['name'], f, path), []).append(engine)
        # Black: a failure unless the cell may go black (a mirror with nothing to reflect) and every engine agrees.
        for (name, f, path), black in blacks.items():
            meta = next(c for c in cells if c['name'] == name)['meta']
            # Every engine black, or dim (below DIM: an engine's faint leak, MoonLightIPR's 1% on a matte ball with the only
            # light's diffuse lobe off, lights frame 39).
            if (meta.get('may_go_black') or (frames.get(f) or {}).get('meta', {}).get('may_go_black')) and all(
                    (name, f, path, e) not in per_cell or e in black or mean(per_cell[(name, f, path, e)]) < DIM for e in engines):
                notes.append({'where': '%s frame %d %s' % (name, f, path), 'black': 'every engine, as it may'})
                continue
            # Black where Modo's own render of the cell is black too (a Vertex Map Texture reading a weight map as colour).
            held = per_cell.get((name, f, 'form', 'modo'))
            if meta.get('modo') and held and mean(held) < DIM and all((name, f, path, e) not in per_cell or e in black for e in engines):
                notes.append({'where': '%s frame %d %s' % (name, f, path), 'black': 'every engine, as Modo'})
                continue
            for engine in black:
                fail('%s frame %d %s %s' % (name, f, path, engine), 'black')
        for c in cells:
            for path in paths:
                for engine in engines:
                    if c['meta'].get('engines') and engine not in c['meta']['engines']:
                        continue  # a cell judged in some engines only (an override another engine does not have)
                    where = '%s %s %s' % (c['name'], path, engine)
                    if c['check'] == 'same':
                        off, on = per_cell.get((c['name'], 1, path, engine)), per_cell.get((c['name'], 2, path, engine))
                        if off and on:
                            d = change(off, on)
                            notes.append({'where': where, 'change': round(d, 4)})
                            if d > c['meta'].get('same_within', SAME):
                                fail(where, 'should not change: %.1f%% change from frame 1 to frame 2' % (100 * d))
                    if c['check'] == 'alpha_toggle':
                        x, y = alphas.get((1, path, engine)), alphas.get((2, path, engine))
                        if x and y:
                            d = change(crop_tiles(x, c['rect']), crop_tiles(y, c['rect']))
                            notes.append({'where': where + ' alpha', 'change': round(d, 4)})
                            if not responds(crop_tiles(x, c['rect']), crop_tiles(y, c['rect'])):
                                fail(where, "alpha ignores the value: %.1f%% change" % (100 * d))
                        else:
                            fail(where, 'no alpha written')
                    # An engine that always does what the override turns on (it has no off: MoonLightIPR's own
                    # mirrored meshes, images without alpha, rough glass) is judged against MoonRay with it on only.
                    always = engine in (c['meta'].get('always') or [])
                    if c['check'] == 'toggle' and not always:
                        off, on = per_cell.get((c['name'], 1, path, engine)), per_cell.get((c['name'], 2, path, engine))
                        if off and on:
                            d = change(off, on)
                            notes.append({'where': where, 'change': round(d, 4), 'share': round(changed_share(off, on), 4)})
                            # A change along a few edges only (meta 'edges_only': hard edges kept sharp) is a line no
                            # tile shows; it responds when it stands clear of the noise the control cells show.
                            noise = max([change(per_cell[(k[0], 1, path, engine)], per_cell[(k[0], 2, path, engine)])
                                         for k in per_cell if k[0].startswith('control_') and k[1] == 1 and k[2] == path and k[3] == engine
                                         and (k[0], 2, path, engine) in per_cell] or [0.0])
                            # Likewise a cell marked 'faint' (a sparse pattern at Modo's defaults: a few drops).
                            edges = (c['meta'].get('edges_only') or c['meta'].get('faint')) and d >= max(0.001, 2 * noise)
                            # Where Modo's own render is there (cells marked 'modo'), a change that does nothing in Modo
                            # too is as it should be: Tension with nothing deformed, Variation on one item.
                            modo_off, modo_on = per_cell.get((c['name'], 1, 'form', 'modo')), per_cell.get((c['name'], 2, 'form', 'modo'))
                            still_in_modo = c['meta'].get('modo') and modo_off and modo_on and not responds_in_modo(modo_off, modo_on)
                            if not responds(off, on) and not edges and not still_in_modo:
                                fail(where, 'ignores the value: %.1f%% change from off to on' % (100 * d))
                            if still_in_modo:
                                notes.append({'where': where, 'still_in_modo': True})
                    if c['check'] == 'against':
                        # A cell against another in the same frame (meta 'against'): a graph that is not keyable.
                        other = c['meta'].get('against')
                        for f in c['frames']:
                            x, y = per_cell.get((c['name'], f, path, engine)), per_cell.get((other, f, path, engine))
                            if x and y:
                                d = change(x, y)
                                notes.append({'where': where, 'change': round(d, 4)})
                                if d < RESPOND:
                                    fail(where, 'ignores the value: %.1f%% change from %s' % (100 * d, other))
                    # Agreement with MoonRay, each frame the cell is on.
                    if engine != 'moonray':
                        for f in c['frames']:
                            if always and c['check'] == 'toggle' and f == 1:
                                continue
                            mine, ref = per_cell.get((c['name'], f, path, engine)), per_cell.get((c['name'], f, path, 'moonray'))
                            if not mine or not ref:
                                continue
                            if mean(mine) <= 1e-4 and mean(ref) <= 1e-4:
                                continue  # both black: they agree (the black check above judges the black itself)
                            shown, shown_ref = mean([min(x, 1.0) for x in mine]), mean([min(y, 1.0) for y in ref])
                            if max(shown, shown_ref) <= DIM and abs(shown - shown_ref) <= DIM_APART:
                                # Both nearly black (a fisheye's rim across a cell, 0.009 against 0.008): a ratio of
                                # such means is noise; they agree as closely as a display can tell. As a display shows
                                # them: a glass ball lit by the sun alone, black but for a few caustic sparks of tens,
                                # read 0.30 against 0.47 unclipped, 0.0059 against 0.0057 shown (render_settings, 2026-12-02).
                                continue
                            lim = LIMITS[engine]
                            # Each tile as a display shows it (above 1 is white): a glint of the sun on a glass ball, a
                            # few tiles at tens, swung the cell's mean by its noise alone (render_settings, 2026-11-30:
                            # glass 0.3 to 1.4 as bright as MoonRay's, 99% of its tiles alike).
                            ratio = mean([min(x, 1.0) for x in mine]) / max(1e-6, mean([min(y, 1.0) for y in ref]))
                            lit = [(x, y) for x, y in zip(mine, ref) if y > 1e-3]
                            share = sum(1 for x, y in lit if abs(x / y - 1) <= lim[2]) / max(1, len(lit))
                            if abs(ratio - 1) > lim[0] or share < lim[1]:
                                fail(where + ' frame %d' % f, 'differs from MoonRay: brightness %.2f, %d%% of tiles within %d%%' % (
                                    ratio, 100 * share, 100 * lim[2]))
                    # Against Modo's own render, each frame the cell is on (cells marked 'modo').
                    # (Not a cell drawn from random numbers of Modo's own: its change is still held to Modo's, above.)
                    if c['meta'].get('modo') and not c['meta'].get('random'):
                        for f in c['frames']:
                            mine, ref = per_cell.get((c['name'], f, path, engine)), per_cell.get((c['name'], f, 'form', 'modo'))
                            if not mine or not ref:
                                continue
                            if max(mean(mine), mean(ref)) <= DIM and abs(mean(mine) - mean(ref)) <= DIM_APART:
                                continue
                            ratio = mean([min(x, 1.0) for x in mine]) / max(1e-6, mean([min(y, 1.0) for y in ref]))
                            lit = [(x, y) for x, y in zip(mine, ref) if y > 1e-3]
                            share = sum(1 for x, y in lit if abs(x / y - 1) <= MODO_LIMITS[2]) / max(1, len(lit))
                            notes.append({'where': where + ' frame %d' % f, 'against_modo': round(ratio, 3), 'share': round(share, 3)})
                            if abs(ratio - 1) > MODO_LIMITS[0] or share < MODO_LIMITS[1]:
                                fail(where + ' frame %d' % f, 'differs from Modo: brightness %.2f, %d%% of tiles within %d%%' % (
                                    ratio, 100 * share, 100 * MODO_LIMITS[2]))
                    if path != 'form':
                        for f in c['frames']:
                            mine, form = per_cell.get((c['name'], f, path, engine)), per_cell.get((c['name'], f, 'form', engine))
                            if mine and form and not (mean(mine) <= 1e-4 and mean(form) <= 1e-4) and abs(mean(mine) / max(1e-6, mean(form)) - 1) > ONE_WAY:
                                fail(where + ' frame %d' % f, 'differs from the form: brightness %.2f' % (mean(mine) / max(1e-6, mean(form))))
        # Series: each value against the one before it.
        series = {}
        for c in cells:
            if c['check'] == 'series':
                series.setdefault(c['meta'].get('series'), []).append(c)
        for name, members in series.items():
            members.sort(key=lambda c: c['meta'].get('order', 0))
            for path in paths:
                for engine in engines:
                    for before, after in zip(members, members[1:]):
                        fb, fa = before['frames'][0], after['frames'][0]
                        x, y = per_cell.get((before['name'], fb, path, engine)), per_cell.get((after['name'], fa, path, engine))
                        if x and y:
                            d = change(x, y)
                            notes.append({'where': '%s %s %s' % (after['name'], path, engine), 'change': round(d, 4)})
                            # A series marked subtle changes by nature a little (a subdivision level: the same limit
                            # surface, finer; 0.3-0.4% in every engine, 2026-12-01): it need only change at all.
                            if not (d >= SUBTLE if after['meta'].get('subtle') else responds(x, y)):
                                fail('%s %s %s' % (after['name'], path, engine), 'redundant: %.1f%% change from %s' % (100 * d, before['meta'].get('value')))
        # Whole-picture frames against the frame they name. A 'same' frame may differ by the engine's own frame-to-frame
        # noise (each frame its own seed): the median change of its 'differs' frames, most of which change little.
        floor = {}
        for f, spec in frames.items():
            if spec.get('against') is None or spec.get('judge', 'differs') != 'differs':
                continue
            for path in paths:
                for engine in engines:
                    x, y = images.get((f, path, engine)), images.get((int(spec['against']), path, engine))
                    if x and y:
                        floor.setdefault(engine, []).append(change(crop_tiles(x, None), crop_tiles(y, None)))
        floor = {e: sorted(v)[len(v) // 2] for e, v in floor.items() if v}
        for f, spec in frames.items():
            against = spec.get('against')
            if against is None:
                continue
            for path in paths:
                for engine in engines:
                    x, y = images.get((f, path, engine)), images.get((int(against), path, engine))
                    if not x or not y:
                        continue
                    d = change(crop_tiles(x, None), crop_tiles(y, None))
                    tx, ty = times[(f, path, engine)], times[(int(against), path, engine)]
                    dt = (tx - ty) / max(1e-3, ty)
                    where = 'frame %d (%s) %s %s' % (f, spec.get('label'), path, engine)
                    notes.append({'where': where, 'change': round(d, 4), 'time': round(dt, 3)})
                    judge = spec.get('judge', 'differs')
                    if judge == 'differs' and d < RESPOND and abs(dt) < TIME:
                        # Many settings change the grid's picture less than its tiles show (a filter, a terminator fix
                        # away from the lit edge, a depth past what the cells need): a failure only where it says a bug.
                        # MoonRay: the setting never reached its scene (the scene text as the other frame's). Another
                        # engine: MoonRay's picture answers the setting and its own does not.
                        why = redundant_bug(a.capture, f, int(against), path, engine, images, d, floor)
                        if why:
                            fail(where, 'redundant: %.1f%% picture change and %+.0f%% time against frame %s: %s' % (100 * d, 100 * dt, against, why))
                        else:
                            notes.append({'where': where, 'redundant': 'too small for the grid to show, MoonRay alike'})
                    elif judge == 'same' and d > max(SAME, 1.5 * floor.get(engine, 0)):
                        fail(where, 'should match frame %s: %.1f%% change (noise %.1f%%)' % (against, 100 * d, 100 * floor.get(engine, 0)))
                    elif judge == 'faster' and dt > -TIME:
                        fail(where, 'not faster than frame %s: %+.0f%%' % (against, 100 * dt))
                    elif judge == 'slower' and dt < TIME:
                        fail(where, 'not slower than frame %s: %+.0f%%' % (against, 100 * dt))
        # Pictures.
        failed_cells = {x['where'].split(' ')[0] for x in fails}
        for (f, path, engine) in images:
            pfm = a.capture / ('frame_%d__%s_%s.pfm' % (f, path, engine))
            if pfm.is_file():
                thumbnail(pfm, out / ('frame_%d__%s__%s.png' % (f, path, engine)), [c for c in cells if f in c['frames']], failed_cells)
    finally:
        if mlipr:
            mlipr.close()
    # A suite whose capture failed has nothing judged: never SHIPPABLE (render_settings once passed with no frame).
    if not frames:
        fail('capture', 'no frame was captured')
    try:
        stage_a = json.loads((a.capture / 'report.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        stage_a = {}
    for error in (stage_a.get('errors') or []):
        fail('capture', 'stage A: ' + str(error).strip().splitlines()[-1][:200])
    verdict = 'SHIPPABLE' if not fails else 'NOT SHIPPABLE'
    summary = {'suite': layout.get('suite'), 'verdict': verdict, 'failures': len(fails), 'cells': len(cells), 'frames': len(frames),
               'engines': engines, 'seconds': round(time.time() - began),
               'times': {'%d|%s|%s' % k: round(v, 2) for k, v in times.items()}}
    (out / 'report.json').write_text(json.dumps({'summary': summary, 'failures': fails, 'notes': notes}, indent=1), encoding='utf-8')
    page(out, layout, frames, paths, engines, summary, fails, images)
    print('%s %s: %d failures (%d s). Report: %s' % (layout.get('suite'), verdict, len(fails), summary['seconds'], out / 'index.html'))
    return 0 if not fails else 1


def page(out, layout, frames, paths, engines, summary, fails, images):
    sections = []
    for f in sorted(frames):
        pics = ''.join('<figure><img src="frame_%d__%s__%s.png" alt=""><figcaption>%s, %s, %s s</figcaption></figure>' % (
            f, p, e, p, e, summary['times'].get('%d|%s|%s' % (f, p, e), '?')) for p in paths for e in engines if (f, p, e) in images)
        names = ', '.join(c['name'] for c in layout['cells'] if f in c['frames'])
        sections.append('<h2>Frame %d: %s</h2><p class="cells">%s</p><div class="row">%s</div>' % (
            f, html.escape(frames[f].get('label', '')), html.escape(names), pics))
    rows = ''.join('<tr><td>%s</td><td>%s</td></tr>' % (html.escape(x['where']), html.escape(x['why'])) for x in fails)
    (out / 'index.html').write_text(
        '<!doctype html><meta charset="utf-8"><title>Soak: %s</title><style>body{font:13px system-ui;margin:20px}'
        'img{max-width:640px;display:block}figure{margin:0 12px 12px 0}.row{display:flex;flex-wrap:wrap}'
        'table{border-collapse:collapse}td{border:1px solid #ccc;padding:4px}.verdict{font-size:20px;font-weight:bold}'
        '.cells{color:#555;font-size:11px}</style><p class="verdict">%s: %s</p><p>%d failures; %d cells; %d frames; engines %s; %d s</p>'
        '<table>%s</table>%s' % (html.escape(str(layout.get('suite'))), html.escape(str(layout.get('suite'))), summary['verdict'],
                                 summary['failures'], summary['cells'], summary['frames'], ', '.join(engines), summary['seconds'], rows,
                                 ''.join(sections)), encoding='utf-8')


if __name__ == '__main__':
    sys.exit(main())
