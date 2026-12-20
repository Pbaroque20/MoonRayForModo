# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Bounded active tile protocol decoder, independent of Qt and Modo."""
# XPU2 (xpu2_session.cc Outlines): where the GPU has handed samples on and they still wait, filled over the picture
# until they are rendered (viewer.py): samples it deferred to the CPU, and its provisional samples (textures read a level
# up while their tiles landed), not yet rendered again in full.
HANDOFF={'@@MODO_DEFERRED_TILES':'deferred','@@MODO_PROVISIONAL_TILES':'provisional'}
KINDS=('@@MODO_TILES','@@MODO_WORKERS','@@MODO_GPU_WORKERS')+tuple(HANDOFF)

def parse(line):
    parts=line.strip().split()
    if not parts:return None
    progress=parts[0] in ('@@MODO_XPU_TILES','@@MODO_XPU_WORKERS')
    if not progress and parts[0] not in KINDS:return None
    start=6 if progress else 4
    if not start<=len(parts)<=start+512:return None
    try:
        generation,width,height=map(int,parts[1:4])
        if generation<0 or not 1<=width<=65535 or not 1<=height<=65535:return None
        rectangles=[]
        for value in parts[start:]:
            rect=tuple(map(int,value.split(',')))
            if len(rect)!=4:return None
            x0,y0,x1,y1=rect
            if not (0<=x0<x1<=width and 0<=y0<y1<=height):return None
            if progress and (x1-x0>8 or y1-y0>8 or x0//8!=(x1-1)//8 or y0//8!=(y1-1)//8):return None
            rectangles.append(rect)
        if progress:
            step,side=map(int,parts[4:6])
            if step<1 or side not in (32,64,128,256):return None
            return generation,width,height,rectangles,step,side
        return generation,width,height,rectangles
    except (ValueError,OverflowError):return None

def handoff_kind(line):
    """'deferred' or 'provisional' for XPU2's lines of where the GPU's handed-on samples wait, else None."""
    word=line.split(None,1)[0] if line.strip() else ''
    return HANDOFF.get(word)

def route(line,packet):
    """Which of the renderer's signals a parsed line goes to, and with what: ('buckets', packet) for the tiles, else
    ('workers', ...): the CPU workers' squares as they are, XPU2's GPU cells marked 'gpu', and its handed-on tiles marked
    'deferred' or 'provisional' (viewer.py set_workers)."""
    word=line.split(None,1)[0]
    if word=='@@MODO_XPU_TILES':return 'workers',('xpu_history',)+tuple(packet)
    if word=='@@MODO_XPU_WORKERS':return 'workers',('xpu',)+tuple(packet)
    if word in HANDOFF:return 'workers',(HANDOFF[word],)+tuple(packet)
    if word=='@@MODO_GPU_WORKERS':return 'workers',('gpu',)+tuple(packet)
    if word=='@@MODO_WORKERS':return 'workers',packet
    return 'buckets',packet


class _TimedOutlines:
    """One record per group of tiles that share a fade, independent of film FPS."""

    # Windows worker and bucket edges reach full opacity. Limit the ramp
    # to one sixth per paint so a missed repaint cannot skip the fade.
    MAX_STEP = 1. / 6
    PEAK = 255

    def __init__(self, appear, hold, fade):
        self.appear, self.hold, self.fade = appear, hold, fade
        self.clear()

    def clear(self):
        self.groups = {}
        self.painted = None

    def expire(self, now, hidden=False):
        # A visible outline gets a last paint even after a long GUI stall.
        # Hidden overlays still release their tiles and stop the timer.
        for key in tuple(self.groups):
            _, last, shown = key
            if now - last >= self.hold + self.fade and (not shown or hidden):
                del self.groups[key]

    def touch(self, tiles, now):
        self.expire(now)
        fresh = set(tiles)
        for key, group in tuple(self.groups.items()):
            revisited = group & fresh
            if not revisited:
                continue
            fresh.difference_update(revisited)
            group.difference_update(revisited)
            if not group:
                del self.groups[key]
            first, last, shown = key
            # Resume from what was actually drawn, even after a late paint.
            if now - last > self.hold:
                first = now - self.appear * shown
            self.groups.setdefault((first, max(last, now), shown), set()).update(revisited)
        if fresh:
            # A report can contain thousands of tiles. Offset only new
            # outlines in native report order, never by pipe chunk or location.
            count = min(4, (len(fresh) + 31) // 32)
            ordered = [rect for rect in tiles if rect in fresh]
            for i in range(count):
                start = now + i * .012
                part = ordered[i*len(ordered)//count:(i+1)*len(ordered)//count]
                self.groups.setdefault((start, start, 0.), set()).update(part)

    def outlines(self, now):
        # Only a paint advances the displayed level. Timer ticks and additional
        # reports between paints cannot bypass the bound.
        dt = max(0., now - self.painted) if self.painted is not None else self.appear
        self.painted = now
        up = min(self.MAX_STEP, dt / self.appear)
        down = min(self.MAX_STEP, dt / self.fade)
        updated = {}
        visible = {}
        for (first, last, shown), tiles in self.groups.items():
            target = min(1., (now-first)/self.appear, 1.-(now-last-self.hold)/self.fade)
            level = max(0., shown-down, min(shown+up, target))
            if not level and now >= last + self.hold + self.fade:
                continue
            key = (first, last, level)
            if key in updated:
                updated[key].update(tiles)
            else:
                updated[key] = tiles
            alpha = round(self.PEAK * level * level * (3. - 2. * level))
            if alpha:
                visible.setdefault(alpha, []).extend(tiles)
        self.groups = updated
        return visible.items()


class _SnapshotOutlines:
    """MoonRay GUI's four intensities, advanced once per complete history packet."""

    # RenderGui::showTileProgress uses .2 for the current update and
    # .2 * .6 * (1 - age/4) for the previous three, newest visit wins.
    ALPHA = (51, 23, 15, 8)

    def __init__(self):
        self.clear()

    def clear(self):
        self.groups = []

    def touch(self, tiles, now):
        current = set(tiles)
        self.groups = [current] + [older - current for older in self.groups[:3]]

    def outlines(self, now):
        return ((alpha, group) for alpha, group in zip(self.ALPHA, self.groups) if group)


class XpuTileHistory:
    """Windows reports a whole worker sample. Linux can split one history across chunks."""

    def __init__(self, appear=.120, worker_hold=.160, bucket_hold=.200, fade=.180, discrete=False, occupied=False):
        self.frame = None
        self.step = 0
        self.pending = None
        self.discrete = discrete
        self.occupied = occupied
        self.workers = _SnapshotOutlines() if discrete else _TimedOutlines(appear, worker_hold, fade)
        self.buckets = _SnapshotOutlines() if discrete else _TimedOutlines(appear, bucket_hold, fade)

    def add(self, generation, width, height, rectangles, step, side, now):
        frame = (generation, width, height)
        if frame != self.frame:
            self.frame = frame
            self.step = 0
            self.workers.clear()
            self.buckets.clear()
            self.pending = None
        if step <= self.step or (self.pending and step < self.pending[0]):
            return False
        # Wait for the short final packet. Dict keys preserve the renderer's
        # tile order across chunks while removing duplicate rectangles.
        if not self.pending or self.pending[0] != step:
            self.pending = (step, {})
        tiles = self.pending[1]
        tiles.update(dict.fromkeys(rectangles))
        if len(rectangles) == 512 and not self.occupied:
            return False
        self.pending = None
        self.step = step
        self.workers.touch(tiles, now)
        # Track both views so toggling Show Worker Tiles never restarts a fade.
        origins = dict.fromkeys((x // side * side, y // side * side) for x, y, _, _ in tiles)
        self.buckets.touch([(x, y, min(x+side, width), min(y+side, height)) for x, y in origins], now)
        return True

    def expire(self, now, workers=True, visible=True):
        if self.discrete:
            return
        self.workers.expire(now, hidden=not visible or not workers)
        self.buckets.expire(now, hidden=not visible or workers)

    def active(self):
        if self.discrete:
            return any(self.workers.groups) or any(self.buckets.groups)
        return bool(self.workers.groups or self.buckets.groups)

    def outlines(self, workers, now):
        return (self.workers if workers else self.buckets).outlines(now)
