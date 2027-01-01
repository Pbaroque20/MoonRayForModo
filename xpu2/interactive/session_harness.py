# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Drive a preview session as the MoonRay for Modo kit does (its persistent protocol v1), without Modo: for testing
XPU2's session (moonray_xpu2.exe) and comparing it with the kit's own MoonRay.

session_harness.py --exe <moonray.exe or moonray_xpu2.exe> --scene <scene.rdla> [--scene <more>] --output <folder>
                   [--delta <delta.rdla> ...] [--threads n] [--mode xpu] [--env KEY=VALUE ...] [--timeout s]

The first scene files start the session; each delta is sent once the frame before it is done. Every progressive
picture is taken from shared memory as the kit takes it (rows as they come, MoonRay's film order) and the last of
each frame is saved as <output>/frame-<id>.pfm; the protocol lines are kept in <output>/protocol.log and a summary
in <output>/report.json."""
import argparse
import ctypes
import importlib.util
import json
import os
import queue
import re
import struct
import subprocess
import threading
import time
from ctypes import wintypes
from pathlib import Path



def receive(line, pid):
    """The kit's shared_image.receive: maps the publication, copies it, acknowledges it."""
    _, generation, key, width, height, name = line.split()
    generation, width, height = int(generation), int(width), int(height)
    if not re.fullmatch(r'Local\\MoonRayForModo_' + str(int(pid)) + r'_\d+', name):
        raise ValueError('Unexpected image mapping owner ' + name)
    api = ctypes.WinDLL('kernel32', use_last_error=True)
    api.OpenFileMappingW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    api.OpenFileMappingW.restype = wintypes.HANDLE
    api.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    api.OpenEventW.restype = wintypes.HANDLE
    api.MapViewOfFile.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t]
    api.MapViewOfFile.restype = ctypes.c_void_p
    api.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
    api.CloseHandle.argtypes = [wintypes.HANDLE]
    api.SetEvent.argtypes = [wintypes.HANDLE]
    ack = api.OpenEventW(2, False, name + '_ack')
    mapping = view = None
    try:
        size = width * height * (4 if key.startswith('display') else 12)
        mapping = api.OpenFileMappingW(4, False, name)
        if not mapping:
            raise OSError('Image mapping unavailable')
        view = api.MapViewOfFile(mapping, 4, 0, 0, size)
        if not view:
            raise OSError('Cannot map image pixels')
        return generation, key, width, height, ctypes.string_at(view, size)
    finally:
        if view:
            api.UnmapViewOfFile(view)
        if mapping:
            api.CloseHandle(mapping)
        if ack:
            api.SetEvent(ack)
            api.CloseHandle(ack)


def save_ppm(path, width, height, pixels):
    """A picture ready to draw (red, green, blue, 255; rows top to bottom), as a PPM."""
    out = bytearray(width * height * 3)
    for c in range(3):
        out[c::3] = pixels[c::4]
    path.write_bytes(b'P6\n%d %d\n255\n' % (width, height) + bytes(out))


def save_pfm(path, width, height, pixels):
    if len(pixels) == width * height * 4:
        return save_ppm(path.with_suffix('.ppm'), width, height, pixels)
    """MoonRay's film order is PFM's own: the bottom row first."""
    with open(path, 'wb') as f:
        f.write(b'PF\n%d %d\n-1.0\n' % (width, height))
        f.write(pixels)


def environment(exe, extra):
    runtime = Path(exe).resolve().parent
    env = dict(os.environ)
    env['PATH'] = str(runtime) + os.pathsep + env.get('PATH', '')
    env['RDL2_DSO_PATH'] = str(runtime / 'rdl2dso') if (runtime / 'rdl2dso').is_dir() else str(runtime)
    env['REZ_MOONRAY_ROOT'] = str(runtime)
    env.update(extra)
    return env


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--exe', type=Path, required=True)
    p.add_argument('--scene', type=Path, action='append', required=True)
    p.add_argument('--delta', action='append', default=[], help="an edit, its text; with <lists>.rdlb after a bar, the edit's long "
                   "lists as a binary scene beside it, as the kit sends them to XPU2 (scene_delta.change)")
    p.add_argument('--reload', action='append', default=[], help="a whole scene sent after the deltas (the kit's 'full' command): "
                   "its files joined by |, as the kit names a text and its binary geometry")
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--threads', type=int, default=0)
    p.add_argument('--mode', default='xpu')
    p.add_argument('--env', action='append', default=[])
    p.add_argument('--timeout', type=float, default=600)
    p.add_argument('--stop-after', type=float, default=0, help='send the next delta this many seconds into a frame')
    p.add_argument('--first-done', action='store_true',
                   help="with --stop-after: let the scene's first frame end before the first delta (a drag begun from a picture at rest)")
    p.add_argument('--rest-after', type=float, default=0, help='with --first-done: wait this many seconds after the first frame ends')
    p.add_argument('--drain-after', type=float, default=0, help='ask the last frame to finish with what it has after this many seconds')
    p.add_argument('--keep-pictures', type=int, nargs='?', const=1, default=0, metavar='FRAME',
                   help='save every progressive picture, as frame-<id>-<seconds>.pfm (from this frame on); written beside, so that the disk holds nothing up')
    p.add_argument('--keep-most', type=int, default=0, metavar='N', help="with --keep-pictures: of each frame its first N alone (a frame at rest makes "
                   "200, 25 MB each at 1920 x 1080); its last is always saved, as frame-<id>.pfm")
    p.add_argument('--memory-binary', action='store_true', help="hand a .rdlb scene over in shared memory, as the kit does for XPU2 "
                   "(modo-memory-rdlb:<length>:<name>)")
    p.add_argument('--drag', action='store_true', help="send the deltas as the steps of a drag the kit follows (XPU2 RT): the "
                   "command's fifth line 'drag', XPU2 held until the next command")
    p.add_argument('--channel', action='store_true', help="send the commands through shared memory, as the kit does "
                   "(session_channel.py), not by the file command.txt: a drag's step not taken yet is then written over by the next, "
                   "and XPU2 shows a step it draws itself before it takes the next")
    p.add_argument('--release', type=Path, default=None, help="with --drag: a delta sent after the steps as the mouse's release (no "
                   "fifth line), --stop-after seconds after the last step")
    p.add_argument('--memory-steps', action='store_true', help="the deltas handed over in shared memory, as the kit's are")
    p.add_argument('--pull', choices=('things', 'cut'),
                   help='with --press: something may be pulled by it, or a Render Boolean (the view that its first step needs is drawn ahead)')
    p.add_argument('--press', type=float, default=0.0, metavar='SECONDS', help="with --drag: the mouse pressed so long before the first "
                   "step, as the kit tells of it (session_channel.Channel.press, hold)")
    p.add_argument('--let-go', default='', metavar='N:SECONDS', help="with --drag: the delta of this number is the mouse's release, and the "
                   "next comes this long after it, a drag of its own")
    p.add_argument('--view', default='', help="the buffer the kit shows (its view.txt), e.g. denoised_beauty for realtime's denoised pictures")
    p.add_argument('--film', default='', help="the film the kit looks through (its film.txt, film_told.line), e.g. 'displayfilter_film stock=3'")
    p.add_argument('--display', type=Path, default=None, help="the kit's display transform as a table (display_table.py): a drag's pictures come "
                   "ready to draw, as the kit has them, and are kept as PPM files")
    p.add_argument('--draft', default='', help="Rhea's outlines and style as the kit writes them (its draft.txt, persistent.write_outlines), "
                   "e.g. 'on live', the default look")
    a = p.parse_args()
    out = a.output.resolve()
    session = out / 'session'
    session.mkdir(parents=True, exist_ok=False)
    if a.view:
        (session / 'view.txt').write_text(a.view, encoding='ascii')
    if a.film:
        (session / 'film.txt').write_text(a.film, encoding='utf-8')
    if a.draft:
        (session / 'draft.txt').write_text(a.draft, encoding='ascii')
    if a.display:
        (session / 'display.txt').write_text(str(a.display.resolve()), encoding='utf-8')
    extra = dict(v.split('=', 1) for v in a.env)
    env = environment(a.exe, extra)
    # MoonRay's two-stage EXR writer reads TMPDIR (as the kit sets it).
    env.update(TMPDIR=str(session), MOONRAY_MODO_SESSION=str(session), MOONRAY_MODO_GENERATION='1', MOONRAY_MODO_HOST=str(os.getpid()),
               MOONRAY_MODO_SHARED='1', MOONRAY_MODO_BUCKETS='1', MOONRAY_MODO_BUCKET_SIZE=extra.get('MOONRAY_MODO_BUCKET_SIZE', '32'))
    channel = None
    if a.channel:
        spec = importlib.util.spec_from_file_location('session_channel', Path(__file__).resolve().parents[2] / 'kit/MoonRayForModo/python/moonray_modo/session_channel.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        channel = module.Channel()
        env['MOONRAY_MODO_COMMAND'] = channel.name
    args = [str(a.exe.resolve())]
    held = []

    def named(path):
        """A scene file as the program is given it: its path, or the shared memory a .rdlb is handed over in (--memory-binary), and a
        drag's step (--memory-steps), as the kit does."""
        path = Path(path)
        step = a.memory_steps and path.suffix == '.rdla' and path.stat().st_size < 65536
        if not step and (not a.memory_binary or path.suffix != '.rdlb'):
            return str(path.resolve())
        import mmap
        import uuid
        data = path.read_bytes()
        name = 'Local\\MoonRayForModoScene_%d_%s' % (os.getpid(), uuid.uuid4().hex)
        mapping = mmap.mmap(-1, len(data), tagname=name, access=mmap.ACCESS_WRITE)
        mapping.write(data)
        held.append(mapping)
        return '%s:%d:%s' % ('modo-memory' if step else 'modo-memory-rdlb', len(data), name)

    for s in a.scene:
        args += ['-in', named(s)]
    args += ['-out', str(session / 'main.exr'), '-exec_mode', a.mode, '-info']
    if a.threads:
        args += ['-threads', str(a.threads)]
    if os.environ.get('XPU2_HARNESS_GDB'):
        # Debugging: the session under gdb, its backtrace on a fault in the log.
        args = [os.environ['XPU2_HARNESS_GDB'], '-batch', '-ex', 'set pagination off', '-ex', 'run', '-ex', 'bt 40', '-ex', 'info registers rip', '--args'] + args
    if os.environ.get('XPU2_HARNESS_WRAP'):
        # Checking: the session run under another program, a JSON list put before it (NVIDIA's Compute Sanitizer:
        # ["compute-sanitizer.exe", "--check-optix", "--log-file", "..."]); its words go to its log or into this one.
        args = [str(part) for part in json.loads(os.environ['XPU2_HARNESS_WRAP'])] + args
    began = time.monotonic()
    proc = subprocess.Popen(args, cwd=session, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    report = {'frames': {}, 'events': [], 'fallback': None, 'tiles': 0, 'workers': 0, 'worker_rects_max': 0}
    lines = []
    state = {'applied': None, 'sent': 1, 'done': None, 'last': {}}
    lock = threading.Lock()
    pictures = queue.Queue()

    def writer():
        for path, w, h, pixels in iter(pictures.get, None):
            save_pfm(path, w, h, pixels)

    def reader():
        for raw in proc.stdout:
            line = raw.decode('utf-8', errors='replace').rstrip('\r\n')
            t = time.monotonic() - began
            with lock:
                lines.append('%8.3f %s' % (t, line if line.startswith('@@MODO_') else line[:400]))
                if os.environ.get('XPU2_HARNESS_TEE'):  # each line as it comes too, for a session that hangs
                    with open(os.environ['XPU2_HARNESS_TEE'], 'a', encoding='utf-8') as tee:
                        tee.write(lines[-1] + '\n')
                if line.startswith('@@MODO_SHARED '):
                    try:
                        g, key, w, h, pixels = receive(line, proc.pid)
                        f = report['frames'].setdefault(str(g), {'pictures': 0, 'first_picture': t})
                        f['pictures'] += 1
                        f.setdefault('keys', {}).setdefault(key, 0)
                        f['keys'][key] += 1
                        f['last_picture'] = t
                        state['last'][g] = (w, h, pixels)
                        if a.keep_pictures and g >= a.keep_pictures and (not a.keep_most or f['pictures'] <= a.keep_most):
                            pictures.put((out / ('frame-%d-%07.3f.pfm' % (g, t)), w, h, pixels))
                    except (OSError, ValueError) as e:
                        lines.append('         picture skipped: %s' % e)
                elif line.startswith('@@MODO_SESSION '):
                    _, kind, g = line.split()[:3]  # (a drag's step says how long it took after them)
                    report['events'].append([round(t, 3), kind, int(g)])
                    if kind == 'APPLIED':
                        state['applied'] = int(g)
                    if kind in ('DONE', 'CANCELED'):
                        state['done'] = (kind, int(g))
                elif line.startswith('@@MODO_TILES '):
                    report['tiles'] += 1
                elif line.startswith('@@MODO_WORKERS '):
                    report['workers'] += 1
                    report['worker_rects_max'] = max(report['worker_rects_max'], len(line.split()) - 4)
                elif line.startswith('@@MODO_XPU2 FALLBACK'):
                    report['fallback'] = line[len('@@MODO_XPU2 FALLBACK '):]

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    saving = threading.Thread(target=writer)
    saving.start()

    def wait(pred, timeout):
        end = time.monotonic() + timeout
        while time.monotonic() < end and proc.poll() is None:
            with lock:
                if pred():
                    return True
            time.sleep(0.01)
        with lock:
            return pred()

    def send(identity, mode, delta='', full='', drag=False):
        text = '%d\n%s\n%s\n%s\n%s' % (identity, mode, delta, full, 'drag\n' if drag else '')
        if channel:
            # A step of a drag in the place of the one before it, where that is not taken yet (persistent.Session.step).
            if not (drag and state['applied'] != state['sent'] and channel.replace(text)):
                wait(lambda: state['applied'] == state['sent'], a.timeout)
                channel.send(text)
        else:
            staged = session / 'command.tmp'
            staged.write_text(text, encoding='utf-8')
            staged.replace(session / 'command.txt')
        state['sent'] = identity
        # When each command went (each step's first picture measured from it).
        report['events'].append([round(time.monotonic() - began, 3), 'SENT', identity])

    identity = 1
    let_go, rests = (int(a.let_go.split(':')[0]), float(a.let_go.split(':')[1])) if a.let_go else (0, 0.0)
    try:
        for number, delta in enumerate(a.delta, 1):
            if a.stop_after and not (a.first_done and identity == 1):
                time.sleep(a.stop_after)
            else:
                wait(lambda: state['done'] and state['done'][1] == identity, a.timeout)
                if identity == 1 and a.rest_after:
                    time.sleep(a.rest_after)  # the camera at rest a while after the first frame's end
            if a.press and channel and number == 1:
                channel.hold(True)
                channel.press({'things': True, 'cut': 'cut'}.get(a.pull, False))
                end = time.monotonic() + a.press
                while time.monotonic() < end:
                    channel.press()
                    time.sleep(max(0.0, min(0.1, end - time.monotonic())))
            identity += 1
            with lock:
                state['done'] = None
            parts = [named(part) for part in delta.split('|')]
            send(identity, 'delta', '|'.join(part if part.startswith('modo-memory') else part.replace('\\', '/') for part in parts),
                 str(a.scene[0].resolve()).replace('\\', '/'), drag=a.drag and number != let_go)
            if not (a.drag and channel) or number == let_go:
                wait(lambda: state['applied'] == identity, a.timeout)
            if number == let_go:
                time.sleep(rests)
        if a.release:
            # The mouse let go: the release's delta, no fifth line.
            time.sleep(a.stop_after or 0.5)
            identity += 1
            with lock:
                state['done'] = None
            send(identity, 'delta', str(a.release.resolve()).replace('\\', '/'), str(a.scene[0].resolve()).replace('\\', '/'))
            wait(lambda: state['applied'] == identity, a.timeout)
        for whole in a.reload:
            wait(lambda: state['done'] and state['done'][1] == identity, a.timeout)
            identity += 1
            with lock:
                state['done'] = None
            files = '|'.join(str(Path(f).resolve()).replace('\\', '/') for f in whole.split('|'))
            send(identity, 'full', files.split('|')[0], files)
            wait(lambda: state['applied'] == identity, a.timeout)
        if a.drain_after:
            time.sleep(a.drain_after)
            (session / 'drain.tmp').write_text(str(identity), encoding='ascii')
            (session / 'drain.tmp').replace(session / 'drain.txt')
        wait(lambda: state['done'] and state['done'][1] == identity, a.timeout)
        send(identity + 1, 'quit')
        try:
            proc.wait(30)
        except subprocess.TimeoutExpired:
            # A frame that never ended: its lines are what is wanted.
            report['stuck'] = True
    finally:
        if proc.poll() is None:
            proc.kill()
        thread.join(5)
        pictures.put(None)
        saving.join()
    report['exit_code'] = proc.returncode
    report['seconds'] = round(time.monotonic() - began, 3)
    for g, (w, h, pixels) in state['last'].items():
        save_pfm(out / ('frame-%d.pfm' % g), w, h, pixels)
        report['frames'][str(g)].update(width=w, height=h)
    (out / 'protocol.log').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    (out / 'report.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({k: report[k] for k in ('events', 'fallback', 'tiles', 'workers', 'worker_rects_max', 'exit_code', 'seconds')}))


if __name__ == '__main__':
    main()
