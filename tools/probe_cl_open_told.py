# python
# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Raphael Tobar
"""Command line: what the plugin can do while Modo opens a scene. Whether a command listener is told of the open command
before Modo reads the file (lxifc.CmdSysListener's ExecutePre), with the file's name in it, and whether a thread of the
plugin's own gets on meanwhile: PROBE_WORK=none (only counts), read (the file read and hashed on it).
PROBE_SCENE; PROBE_OUT/<PROBE_LABEL>.json."""
import hashlib
import json
import os
import pathlib
import threading
import time
import traceback
import lx
import lxifc

out = pathlib.Path(os.environ.get('PROBE_OUT', r'C:\Users\Raphael Tobar\MoonRayForModo\test-results\open-told'))
out.mkdir(parents=True, exist_ok=True)
work = os.environ.get('PROBE_WORK', 'none')
result = {'work': work, 'commands': [], 'ticks': [], 'read': None}
began = time.perf_counter()
stop = threading.Event()


def now():
    return round(time.perf_counter() - began, 3)


def attributes(cmd):
    """A command's arguments as told, by name; how each reading of them failed where it did."""
    rows = []
    try:
        held = lx.object.Attributes(cmd)
        for index in range(held.Count()):
            row = [held.Name(index)]
            for reader in ('GetString',):
                try:
                    row.append(str(getattr(held, reader)(index))[:200])
                except Exception as exc:
                    row.append('? ' + str(exc)[:40])
            rows.append(row)
    except Exception as exc:
        rows.append(['? ' + str(exc)[:80]])
    return rows


def ticking():
    """How long this thread waits for its turn: a tick every 20 ms where Python is left to it."""
    last = time.perf_counter()
    while not stop.is_set():
        time.sleep(.02)
        moment = time.perf_counter()
        result['ticks'].append((round(last - began, 3), round(moment - last, 3)))
        last = moment


def reading(path):
    started = now()
    digest, size = hashlib.blake2b(digest_size=16), 0
    try:
        with open(path, 'rb') as stream:
            while True:
                block = stream.read(8 * 1024 * 1024)
                if not block:
                    break
                size += len(block)
                digest.update(block)
        result['read'] = {'path': path, 'began': started, 'ended': now(), 'bytes': size, 'digest': digest.hexdigest()}
    except Exception as exc:
        result['read'] = {'path': path, 'began': started, 'error': str(exc)}


class Listener(lxifc.CmdSysListener):
    def _told(self, when, cmd, more):
        try:
            name = lx.object.Command(cmd).Name()
        except Exception as exc:
            name = '? ' + str(exc)[:60]
        if len(result['commands']) < 80:
            result['commands'].append([when, now(), name, more, attributes(cmd) if name.startswith('scene.') else None])
        return name

    def cmdsysevent_ExecutePre(self, cmd, type, isSandboxed, isPostCmd):
        name = self._told('pre', cmd, [type, isSandboxed, isPostCmd])
        if work == 'read' and name == 'scene.open' and not isSandboxed:
            for row in attributes(cmd):
                if row[0] == 'filename' and os.path.isfile(row[1]):
                    threading.Thread(target=reading, args=(row[1],), daemon=True).start()

    def cmdsysevent_ExecutePost(self, cmd, isSandboxed, isPostCmd):
        self._told('post', cmd, [isSandboxed, isPostCmd])


try:
    held = Listener()
    com = lx.object.Unknown(held)
    lx.service.Listener().AddListener(com)
    threading.Thread(target=ticking, daemon=True).start()
    time.sleep(.3)
    result['open_began'] = now()
    lx.eval('!scene.open {%s} normal' % os.environ['PROBE_SCENE'])
    result['open_ended'] = now()
    time.sleep(.3)
    stop.set()
    time.sleep(.1)
    inside = [wait for at, wait in result['ticks'] if result['open_began'] <= at <= result['open_ended']]
    result['ticks_inside'], result['longest_waits'] = len(inside), sorted(inside, reverse=True)[:8]
    result['ticks'] = len(result['ticks'])
    lx.service.Listener().RemoveListener(com)
except Exception:
    result['error'] = traceback.format_exc()
stop.set()
if isinstance(result['ticks'], list):
    result['ticks'] = len(result['ticks'])
(out / (os.environ.get('PROBE_LABEL', 'open') + '.json')).write_text(json.dumps(result, indent=1, default=str), encoding='utf-8')
