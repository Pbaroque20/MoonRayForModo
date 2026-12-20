# SPDX-License-Identifier: Apache-2.0
"""Capture native shared-memory preview frames for the kit's RDL examples, without Modo."""
import argparse
from array import array
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'kit/MoonRayForModo/python'))
from moonray_modo import buckets, native, shared_image


def sphere_holes(data, w, h):
    # Interior rectangle well inside the uniformly lit, yellow sphere (bottom-up).
    # Deliberately use neither a luminance threshold nor the black background.
    rgb = array('f', data)
    return sum(not (rgb[i] > 0 and math.isfinite(rgb[i]))
               for y in range(h * 145 // 480, h * 265 // 480)
               for i in range(3 * (w * y + w * 190 // 480), 3 * (w * y + w * 335 // 480), 3))


def sphere_tiles(data, w, h):
    """Mean red of complete 8x8 tiles inside the lit sphere, in film order."""
    red = array('f', data)[::3]
    rows = range((h*145//480+7)//8*8, h*265//480-7, 8)
    cols = range((w*190//480+7)//8*8, w*335//480-7, 8)
    return [sum(sum(red[i:i+8]) for i in range(y*w+x, (y+8)*w+x, w))/64
            for y in rows for x in cols]


def tile_dip(a, b, c):
    # A sustained shading change is allowed. Catch a tile going dark and
    # immediately recovering, even if none of its pixels are absolute black.
    return max((1-mid/min(lo,hi) for lo,mid,hi in zip(a,b,c)
                if 0 < mid < min(lo,hi)), default=0.)


def send(out, generation, mode, delta='-', full='-'):
    temp = out / 'command.tmp'
    temp.write_text('%d\n%s\n%s\n%s\n' % (generation, mode, delta, full), encoding='utf-8')
    temp.replace(out / 'command.txt')


def capture(args, name):
    source = ROOT / 'kit/MoonRayForModo/assets/library/examples' / (name + '.rdla')
    rt = native.find_runtime(args.runtime)
    out = (args.out / (name + '-' + args.mode)).resolve()
    out.mkdir(parents=True, exist_ok=False)
    scene = out / source.name
    text = source.read_text(encoding='utf-8')
    text = re.sub(r'\["image[ _]width"\] = \d+', '["image_width"] = %d' % args.width, text)
    text = re.sub(r'\["image[ _]height"\] = \d+', '["image_height"] = %d' % args.height, text)
    if args.adaptive:
        text += ('\nSceneVariables { ["sampling_mode"] = 2, ["min_adaptive_samples"] = 4, '
                 '["max_adaptive_samples"] = %d }\n' % (args.samples ** 2))
    else:
        text += '\nSceneVariables { ["pixel_samples"] = %d, ["sampling_mode"] = 0 }\n' % args.samples
    timing = getattr(args, 'timing', False)
    if timing:
        text += '\nSceneVariables { ["progressive_tile_order"] = 4, ["fps"] = 24.0 }\n'
    bottom_up = getattr(args, 'bottom_up', False)
    if bottom_up:
        text += '\nSceneVariables { ["progressive_tile_order"] = 1 }\n'
    scene.write_text(text, encoding='utf-8')
    env = native.environment(rt)
    requested = getattr(args, 'scheduling', None)
    if requested:
        env['MOONRAY_MODO_XPU_SCHEDULING'] = requested
    scheduling = env['MOONRAY_MODO_XPU_SCHEDULING']
    confirmed = False
    windows = args.mode == 'xpu' and scheduling == 'windows'
    completed = getattr(args, 'linux_completed_only', False)
    limited = getattr(args, 'linux_limited', False)
    env['MOONRAY_MODO_LINUX_XPU_LIMIT_PREVIEWS'] = '1' if limited else '0'
    env['MOONRAY_MODO_LINUX_XPU_COMPLETED_ONLY'] = '1' if completed else '0'
    policy = 'completed passes only' if completed else 'progressive (2 fps)' if limited else 'periodic'
    confirmed_policy = False
    passes = {}
    if windows or completed:
        env['MOONRAY_MODO_TRACE_PASSES'] = '1'
    first_occupied = None
    first_beauty = None
    measure_buckets = getattr(args, 'buckets', False)
    if measure_buckets:
        env['MOONRAY_MODO_BUCKETS'] = '1'
    if bottom_up:
        # Linux ignores these overrides. Windows groups the traversal into 64px buckets.
        env['MOONRAY_MODO_BUCKET_SIZE'] = '64'
        (out / 'important.txt').write_text('1', encoding='ascii')
    reports = []
    steps = {}
    tile_frame = None
    pending_step = None
    last_rank = -1
    tile = None
    env.update(MOONRAY_MODO_SESSION=str(out), MOONRAY_MODO_GENERATION='1',
               MOONRAY_MODO_SHARED='1', MOONRAY_MODO_HOST=str(os.getpid()))
    cmd = [str(rt / 'moonray.exe')] + native.arguments(scene, out / 'final.exr', args.threads, args.mode)
    print(name, args.mode, rt, out, flush=True)
    proc = subprocess.Popen(cmd, cwd=out, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    frames = moved = 0
    arrivals = []
    changes = 0
    done = False
    gpu = []
    utilization = []
    setup = False
    measures = []
    previous = current = ()
    worst_dip = 0.
    unbalanced = False
    timeout = threading.Timer(900, proc.kill)
    timeout.start()
    start = time.monotonic()
    try:
        with (out / 'session.log').open('wb') as log:
            for raw in proc.stdout:
                log.write(raw)
                line = raw.decode('utf-8', errors='replace').strip()
                if ('MoonRay XPU scheduling: ' + scheduling.title()) in line:
                    confirmed = True
                if 'MoonRay Linux XPU beauty previews: ' + policy in line:
                    confirmed_policy = True
                if 'unbalanced tile work after queue drain' in line:
                    unbalanced = True
                if line.startswith('@@MODO_PASS '):
                    _, gen, revision = line.split()
                    revisions = passes.setdefault(int(gen), [])
                    if int(revision) <= (revisions[-1] if revisions else 0):
                        raise RuntimeError('Repeated or reversed pass snapshot')
                    revisions.append(int(revision))
                    continue
                if measure_buckets and line.startswith('@@MODO_XPU_WORKERS '):
                    packet = buckets.parse(line)
                    if not windows or not packet or packet[1:3] != (args.width, args.height):
                        raise RuntimeError('Unexpected XPU worker packet')
                    gen, w, h, workers, step, side = packet
                    if args.threads > 0 and len(workers) > args.threads:
                        raise RuntimeError('More occupied tiles than workers')
                    if bottom_up and side != 64:
                        raise RuntimeError('Manual Windows bucket size missing')
                    if workers and first_occupied is None:
                        first_occupied = time.perf_counter()
                    groups = {(x//side, y//side) for x,y,_,_ in workers}
                    reports.append((time.perf_counter(), gen, len(groups), len(workers)))
                    continue
                if measure_buckets and line.startswith('@@MODO_XPU_TILES '):
                    if windows:
                        raise RuntimeError('Windows sent history instead of active workers')
                    packet = buckets.parse(line)
                    if not packet or packet[1:3] != (args.width, args.height):
                        raise RuntimeError('Invalid XPU tiles ' + line[:120])
                    generation, w, h, rects, step, side = packet
                    if (not (completed or limited) and tile_frame != generation) or pending_step not in (None, step):
                        raise RuntimeError('Tile snapshot did not follow the corresponding beauty image')
                    if pending_step is None and (generation, step) in steps:
                        raise RuntimeError('Duplicate XPU snapshot')
                    if bottom_up:
                        if pending_step is None:
                            last_rank = -1
                        columns = (w+7)//8
                        for x, y, _, _ in rects:
                            row, column = y//8, x//8
                            rank = row*columns + (columns-1-column if row % 2 else column)
                            if rank <= last_rank:
                                raise RuntimeError('Wrong bottom-up XPU traversal for ' + scheduling)
                            last_rank = rank
                    if len(rects) == 512:
                        pending_step = step
                    else:
                        pending_step = tile_frame = None
                    stamp, tiles = steps.setdefault((generation, step), (time.perf_counter(), set()))
                    prior_count = len(tiles)
                    tiles.update(rects)
                    if len(tiles) != prior_count + len(rects):
                        raise RuntimeError('Tile repeated within an XPU snapshot')
                    continue
                if measure_buckets and line.startswith(('@@MODO_TILES ', '@@MODO_WORKERS ')):
                    packet = buckets.parse(line)
                    if not packet or packet[1:3] != (args.width, args.height):
                        raise RuntimeError('Invalid indicator packet ' + line[:120])
                    if line.startswith('@@MODO_TILES '):
                        if tile is not None:
                            raise RuntimeError('Missing worker report')
                        tile = packet
                    else:
                        if not tile or tile[:3] != packet[:3]:
                            raise RuntimeError('Mismatched worker report')
                        if args.mode == 'xpu':
                            raise RuntimeError('Unexpected CPU report in native XPU mode')
                        reports.append((time.perf_counter(), packet[0], len(tile[3]), len(packet[3])))
                        tile = None
                    continue
                if line.startswith('@@MODO_SHARED '):
                    generation, key, w, h, data = shared_image.receive(line, proc.pid)
                    if pending_step is not None:
                        raise RuntimeError('Incomplete XPU snapshot before the next image')
                    if first_beauty is None:
                        first_beauty = time.perf_counter()
                    tile_frame = generation
                    assert (key, w, h) == ('beauty', args.width, args.height)
                    if args.camera and generation == 2:
                        # The camera has moved entirely off the object. Any re-used beauty is wrong.
                        if any(array('f', data)):
                            raise RuntimeError('Old samples after camera move')
                        if not moved:
                            print('New view after %.3fs' % (time.monotonic() - sent), flush=True)
                        moved += 1
                        continue
                    assert generation == 1
                    if limited and not timing:
                        arrivals.append(time.perf_counter() - first_beauty)
                        if frames and data != last:
                            changes += 1
                    frames += 1
                    if not timing and (frames <= 12 or frames % 10 == 0):
                        (out / ('frame-%03d.pfm' % frames)).write_bytes(('PF\n%d %d\n-1.0\n' % (w,h)).encode() + data)
                    if not timing and name == 'sphere' and w == h:
                        measures.append(sphere_holes(data, w, h))
                        if args.mode == 'xpu':
                            new = sphere_tiles(data, w, h)
                            worst_dip = max(worst_dip, tile_dip(previous, current, new))
                            previous, current = current, new
                    last = data
                if line.startswith('@@MODO_SESSION DONE'):
                    if args.camera and line.endswith(' 1'):
                        (out / 'final.exr').replace(out / 'stationary.exr')
                        camera = re.search(r'Camera\("camera"\) \{[^}]+\}', text).group()
                        away = camera.replace('0.158858,', '20.158858,')
                        assert camera != away
                        delta = out / 'away.rdla'
                        delta.write_text(away, encoding='utf-8')
                        full = out / 'moved.rdla'
                        full.write_text(text.replace(camera, away), encoding='utf-8')
                        sent = time.monotonic()
                        send(out, 2, 'delta', delta, full)
                        continue
                    done = True
                    elapsed = time.monotonic() - start
                    send(out, 3, 'quit')
                if 'GPU: Setup complete' in line:
                    setup = True
                match = re.search(r'GPU bundled intersection ray utilization\s*=\s*([0-9.]+)%', line)
                if match:
                    utilization.append(float(match.group(1)))
                if 'xpu' in line.lower() or 'optix' in line.lower():
                    gpu.append(line[:180])
        if proc.wait(timeout=5) or not done or not frames or not (out/'final.exr').is_file():
            raise RuntimeError('Renderer exit 0x%08X. Check %s' % (proc.returncode & 0xffffffff, out / 'session.log'))
        (out / 'last.pfm').write_bytes(('PF\n%d %d\n-1.0\n' % (w,h)).encode() + last)
        if args.mode == 'xpu':
            if requested and not confirmed:
                raise RuntimeError('No native confirmation of ' + scheduling + ' scheduling')
            if confirmed:
                print('Confirmed XPU scheduling:', scheduling, flush=True)
            if unbalanced:
                raise RuntimeError('XPU tile references remained after all native queues drained')
            if not (setup and any(utilization) and any('Executing an xpu render' in line for line in gpu)):
                raise RuntimeError('Renderer did not confirm GPU intersections')
            print('GPU intersection utilization (%)', utilization, flush=True)
        if (completed or limited or timing) and not confirmed_policy:
            raise RuntimeError('Renderer did not confirm Linux preview policy: ' + policy)
        if windows or completed:
            # The last frame is the complete film. Every earlier beauty must
            # correspond to a distinct revision published after a queue drain.
            if len(passes.get(1, [])) != frames - 1:
                raise RuntimeError('Unexpected intermediate beauty without a completed pass')
            (out / 'passes.json').write_text(json.dumps(passes))
            print('Completed pass revisions:', passes, flush=True)
        if arrivals:
            (out / 'preview-times.json').write_text(json.dumps(arrivals))
            print('%d image changes in %.2f s after first preview' % (changes, arrivals[-1]), flush=True)
            # Short renders may finish before the first limited update is due.
            if args.verify and arrivals[-1] >= 1.5 and changes < 2:
                raise RuntimeError('No changing intermediate image during progressive render')
        if measure_buckets:
            from statistics import median
            if windows and first_occupied is not None and first_beauty is not None:
                print('First occupied workers relative to first beauty: %.1f ms' %
                      (1000*(first_occupied-first_beauty)), flush=True)
            if args.mode == 'xpu' and not windows:
                if pending_step is not None:
                    raise RuntimeError('Missing final XPU tile packet')
                if not steps or reports:
                    raise RuntimeError('Expected native XPU tile history')
                for (gen, step), (stamp, tiles) in steps.items():
                    if step == 1 and 10 * len(tiles) >= ((w+7)//8) * ((h+7)//8):
                        raise RuntimeError('Dense initial XPU outlines')
                    reports.append((stamp, gen, step, len(tiles)))
            times = [t for t, gen, _, _ in reports if gen == 1]
            if tile is not None or len(times) < 2 or not any(workers for _, _, _, workers in reports):
                raise RuntimeError('Expected at least two snapshots and some tile activity')
            gaps = sorted(1000 * (b-a) for a, b in zip(times, times[1:]))
            samples = [(round((t-times[0])*1000, 3), gen, count, workers)
                       for t, gen, count, workers in reports]
            (out/'buckets.json').write_text(json.dumps(samples))
            print('Tile reports %d, median %.1f ms, p95 %.1f ms' %
                  (len(times), median(gaps), gaps[int(.95*len(gaps))]), flush=True)
        if args.camera and not moved:
            raise RuntimeError('No preview for the new camera')
        if measures:
            (out / 'holes.json').write_text(json.dumps(measures))
            print('Black or invalid pixels inside sphere per frame:', measures, flush=True)
            if args.mode == 'xpu':
                print('Largest one-frame interior tile dip: %.2f%%' % (100*worst_dip), flush=True)
                if args.verify and worst_dip > .20:
                    raise RuntimeError('Transient dark tile in lit sphere interior')
            if args.verify and (any(measures) or frames < 2):
                raise RuntimeError('Expected clean intermediate and final previews')
        print('%d frames in %.2fs' % (frames, elapsed), gpu[-4:], flush=True)
        if timing:
            return {'wall_s':round(elapsed, 4), 'frames':frames, 'reports':len(reports)}
    finally:
        timeout.cancel()
        if proc.poll() is None:
            proc.kill()
            proc.wait()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('runtime', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('scenes', nargs='+', choices=[p.stem for p in (ROOT / 'kit/MoonRayForModo/assets/library/examples').glob('*.rdla')])
    parser.add_argument('--width', type=int, default=480)
    parser.add_argument('--height', type=int, default=480)
    parser.add_argument('--samples', type=int, default=6)
    parser.add_argument('--threads', type=int, default=8)
    parser.add_argument('--mode', choices=('scalar','vectorized','xpu'), default='xpu')
    parser.add_argument('--verify', action='store_true', help='Require clean previews inside the square sphere test')
    parser.add_argument('--buckets', action='store_true', help='Check native XPU tile history or paired CPU reports and measure intervals')
    parser.add_argument('--camera', action='store_true', help='Move off the sphere in the same persistent session')
    parser.add_argument('--adaptive', action='store_true', help='Use adaptive sampling with samples squared as the cap')
    parser.add_argument('--scheduling', choices=('windows','linux'), help='Select and verify the native XPU scheduling policy')
    previews = parser.add_mutually_exclusive_group()
    previews.add_argument('--linux-limited', action='store_true', help='Check Linux XPU progressive beauty at up to 2 fps')
    previews.add_argument('--linux-completed-only', action='store_true', help='Check Linux XPU beauty at native queue drains only')
    parser.add_argument('--bottom-up', action='store_true', help='Check XPU bottom-to-top order with kit overrides set')
    options = parser.parse_args()
    if options.linux_completed_only or options.linux_limited:
        if options.scheduling == 'windows':
            parser.error('Linux preview overrides require Linux scheduling')
        options.scheduling = 'linux'
    if options.scheduling and options.mode != 'xpu':
        parser.error('Scheduling selection requires XPU')
    if options.bottom_up:
        if options.mode != 'xpu':
            parser.error('Bottom-to-top order check requires XPU')
        options.buckets = True
    if options.adaptive and options.samples < 2:
        parser.error('Adaptive test needs at least four samples per pixel')
    if (options.camera or options.verify) and ('sphere' not in options.scenes or options.width != options.height):
        parser.error('Camera and hole checks require a square sphere render')
    if options.camera and options.scenes != ['sphere']:
        parser.error('Run the camera check on sphere alone')
    for scene_name in options.scenes:
        capture(options, scene_name)
